"""Network-free tests of one-time and remembered consent, API routing and UI."""

import base64
from io import BytesIO
import json
import os
from pathlib import Path
import pickle
from threading import Event, Thread
from types import SimpleNamespace
import pytest
from PIL import Image

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication, QDialog
from lazyref import api_access as access, api_http as http, api_responses as responses, codex, ui
from lazyref.api_ui import CreditDialog
from lazyref.generation import GenerationRequest, ReferenceGenerator, load_generation
from lazyref.models import Cancelled, SearchRequest
from lazyref.search_cache import task_key
from lazyref.usage import UsageLedger, format_usage_report
from lazyref.wide_agent import DISCOVER_SCHEMA, SOURCE_SCHEMA
from test_process_security import FakeProcessTree

PLACEHOLDER = "sk-" + "test-only-" * 5


def message(value):
    return {"type":"message","content":[{"type":"output_text","text":json.dumps(value)}]}


def response(*output):
    return {"status":"completed","output":list(output),
        "usage":{"input_tokens":1250,"output_tokens":220,"input_tokens_details":{"cached_tokens":768},
                 "output_tokens_details":{"reasoning_tokens":21},"secret":"never-keep"}}


@pytest.fixture
def local(tmp_path, monkeypatch):
    file = tmp_path/".env.local"
    file.write_text('OPENAI_API_KEY="'+PLACEHOLDER+'"\n', encoding="utf-8-sig")
    monkeypatch.setattr(access,"_KEY_FILE",file)
    monkeypatch.setattr(codex,"find_codex",lambda *_:"fake.exe")
    monkeypatch.setattr(codex,"ProcessTree", FakeProcessTree)
    monkeypatch.setenv("OPENAI_API_KEY","an-unrelated-key")
    monkeypatch.setenv("CODEX_API_KEY","an-unrelated-key")
    monkeypatch.setenv("OPENAI_BASE_URL","https://other.invalid")
    calls=[]
    class Process:
        def __init__(self,args,**kw):
            calls.append("cli")
            assert 'forced_login_method="chatgpt"' in args
            assert 'model_provider="openai"' in args
            assert not set(k.upper() for k in kw["env"]) & {"CODEX_API_KEY","OPENAI_API_KEY","OPENAI_BASE_URL"}
            assert PLACEHOLDER not in str(args) and PLACEHOLDER.encode() not in kw["stdin"].read()
            Path(args[args.index("-o")+1]).write_text('{"source":"subscription"}',encoding="utf-8")
            kw["stdout"].write(b'{"type":"turn.completed","usage":{"input_tokens":91,"output_tokens":9}}\n')
        returncode=0
        def poll(self):
            return 0
    monkeypatch.setattr(codex.subprocess, "Popen", Process)
    def denied(*a,**kw):
        pytest.fail("No real API calls in this suite")
    monkeypatch.setattr(http.http.client,"HTTPSConnection",denied)
    return SimpleNamespace(file=file,calls=calls,ledger=UsageLedger(tmp_path/"usage.json","search"))


def client(local,model=access.DEFAULT_MODEL):
    c=codex.CodexClient(model=model,reasoning_effort="medium")
    c.usage_ledger=local.ledger
    return c


def permission():
    return access.GrantConfirmation(grant_only_confirmed=True)


def ask(c,**options):
    return c.request("sample prompt",codex.PLAN_SCHEMA,Event(),**options)


@pytest.mark.parametrize("confirmation",[False,1,"yes",None,{},[]])
def test_local_key_alone_never_enables_api(local,confirmation):
    assert access.configured()
    token=access.GrantConfirmation(grant_only_confirmed=confirmation)
    assert not token.ready
    for v in (None, token, {"api_required":True}):
        with access.for_action(v) as active:
            assert active is None
            assert ask(client(local))=={"source":"subscription"}
    assert local.calls==["cli"]*3


@pytest.mark.parametrize("raw",["", "x", "OPENAI_API_KEY=xxx", "OPENAI_API_KEY=$(echo wrong)",
    "OPENAI_API_KEY="+PLACEHOLDER+"\nOPENAI_API_KEY="+PLACEHOLDER, "X"*65537, None])
def test_local_config_fails_closed_even_with_environment_key(local,raw):
    if raw is None:
        local.file.unlink()
    else:
        local.file.write_text(raw)
    assert not access.configured()
    assert not permission().ready


@pytest.mark.parametrize("action",["expire","revoke","change_key","remove_key","retry","saved_file"])
def test_permission_is_one_shot_ephemeral_and_bound_to_local_key(local,monkeypatch,action):
    p=permission()
    assert p.ready and PLACEHOLDER not in repr(p)
    with pytest.raises(TypeError):pickle.dumps(p)
    before=access.monotonic()
    if action=="expire":
        monkeypatch.setattr(access,"monotonic",lambda: before+access.CONFIRM_SECONDS+1)
    if action=="revoke":
        p.revoke()
    if action=="change_key":
        local.file.write_text("OPENAI_API_KEY="+PLACEHOLDER+"a")
    if action=="remove_key":
        local.file.unlink()
    if action=="retry":
        with access.for_action(p) as route:
            assert route and not p.ready
            with pytest.raises(TypeError):pickle.dumps(route)
            prior=client(local)
        assert not route.key_for(access.DEFAULT_MODEL)
        assert ask(prior)["source"]=="subscription"
    if action=="saved_file":
        p=SimpleNamespace(consume=lambda _:pytest.fail("Not a UI confirmation"))
    with access.for_action(p) as route:
        assert route is None
        assert ask(client(local))["source"]=="subscription"


def test_api_is_scoped_and_cli_cache_does_not_change(local,tmp_path,monkeypatch):
    from lazyref import search_cache
    req=SearchRequest("test", 4, tmp_path, model=access.DEFAULT_MODEL)
    original=task_key(req)
    sent=[]
    def post(route,model,body,cancel,timeout,**options):
        sent.append(body)
        return response(message({"source":"api"}))
    monkeypatch.setattr(http,"post",post)
    with access.for_action(permission()):
        assert task_key(req)!=original
        c=client(local)
        assert ask(c)["source"]=="api"
        assert ask(c.fork_for_search())["source"]=="api"
        assert not local.calls and len(sent)==2
        assert sent[0]["text"]["format"]=={"type":"json_schema","name":"lazyref","schema":codex.PLAN_SCHEMA,"strict":True}
        assert not sent[0]["store"] and sent[0]["service_tier"]=="default"
        assert sent[0]["reasoning"]=={"effort":"medium"} and "tools" not in sent[0]
    assert task_key(req)==original
    assert ask(client(local))["source"]=="subscription"
    snapshot=local.ledger.snapshot()
    assert snapshot["source"]=="lazyref_mixed"
    a=snapshot["by_provider"]["openai_api"]["reported_tokens"]
    assert a["total_tokens"]==2940 and a["cached_input_tokens"]==1536 and a["reasoning_output_tokens"]==42
    assert snapshot["by_provider"]["codex"]["reported_tokens"]["total_tokens"]==100
    assert snapshot["summary"]["reported_tokens"]["total_tokens"]==3040
    raw=local.ledger.path.read_text(encoding="utf-8")
    assert all(v not in raw for v in (PLACEHOLDER,"never-keep","sample prompt",".env.local"))
    assert "OpenAI API" in format_usage_report(snapshot)
    assert "Codex" in format_usage_report(snapshot,language="en")


@pytest.mark.parametrize("code",["credit_balance_exhausted","insufficient_quota","billing_hard_limit_reached","key"])
def test_depleted_before_service_falls_back_once_and_latches_all_workers(local,monkeypatch,code):
    notices=[]
    def post(*a,**kw):
        local.calls.append("api")
        return http._decode(401 if code=="key" else 429,json.dumps({"error":{"code":code}}).encode())
    monkeypatch.setattr(http,"post",post)
    with access.for_action(permission(),notices.append) as route:
        c=client(local)
        peer=c.fork_for_search()
        assert peer.api_route is route
        assert ask(c)["source"]=="subscription"
        assert ask(peer)["source"]=="subscription"
        assert ask(c)["source"]=="subscription"
        assert local.calls==["api","cli","cli","cli"]
        assert len(notices)==2
        assert route.reason==("key" if code=="key" else "quota")
        assert all(r["api_fallback"]==route.reason for r in local.ledger.calls)
        assert local.ledger.snapshot()["summary"]["reported_tokens"]["total_tokens"]==300
    with access.for_action(permission()):
        ask(client(local))
        assert local.calls[-2:]==["api","cli"]


def test_key_rotation_during_run_and_cli_controlled_model_never_use_another_project(local):
    with access.for_action(permission()) as route:
        local.file.write_text("OPENAI_API_KEY="+PLACEHOLDER+"a")
        assert ask(client(local))["source"]=="subscription"
        assert route.reason=="key"
    with access.for_action(permission()) as route:
        assert ask(client(local,""))["source"]=="subscription"
        assert route.reason=="model"


@pytest.mark.parametrize("status,code",[(429,"rate_limit_exceeded"),(429,None),(403,"policy"),
     (500,"transient"),(400,"bad"),(408,"timeout"),(307,"redirect"),(402,"payment_required")])
def test_other_failures_never_bypass_service_or_repeat_a_request(local,monkeypatch,status,code):
    def post(*args,**kw):
        local.calls.append("api")
        return http._decode(status,json.dumps({"error":{"code":code,"message":PLACEHOLDER}}).encode())
    monkeypatch.setattr(http,"post",post)
    with access.for_action(permission()):
        with pytest.raises(http.ApiError) as err:
            ask(client(local))
    assert local.calls==["api"]
    assert PLACEHOLDER not in str(err.value)
    assert PLACEHOLDER not in local.ledger.path.read_text(encoding="utf-8")


@pytest.mark.parametrize("problem",['refusal','invalid','wrong_type','failed','no_output','large','timeout','cancel'])
def test_nonreplayable_results_fail_closed(local,monkeypatch,problem):
    def post(*args,**kw):
        local.calls.append("api")
        result=response(message({"ok":True}))
        if problem=='refusal':result["output"][0]["content"]=[{"type":"refusal","refusal":PLACEHOLDER}]
        if problem=='invalid':result["output"][0]["content"][0]["text"]=PLACEHOLDER
        if problem=='wrong_type':result=response(message([]))
        if problem=='failed':result['status']='failed'
        if problem=='no_output':result['output']=[]
        if problem=='timeout':raise TimeoutError()
        if problem=='cancel':args[3].set()
        if problem=='large':
            monkeypatch.setattr(http,"_MAX_REPLY",100)
            http._decode(200,b'a'*102)
        return result
    monkeypatch.setattr(http,"post",post)
    with access.for_action(permission()):
        with pytest.raises((http.ApiError,TimeoutError,Cancelled)) as err:
            ask(client(local))
    assert PLACEHOLDER not in str(err.value) and local.calls==["api"]


def test_send_only_to_official_host_and_never_redirect(local,monkeypatch):
    requests=[]
    class Conn:
        def __init__(self,host,timeout):
            self.sock=self
            requests.append(host)
        def connect(self):pass
        def settimeout(self,*args):pass
        def request(self,method,path,body,headers):
            requests.append((method,path,headers["Authorization"]=="Bearer "+PLACEHOLDER))
            if PLACEHOLDER.encode() in body:requests.append("leak")
        def getresponse(self):
            return SimpleNamespace(status=302,read=lambda n:b'{"location":"elsewhere"}')
        def close(self):pass
    monkeypatch.setattr(http.http.client,"HTTPSConnection", Conn)
    with access.for_action(permission()):
        with pytest.raises(http.ApiError):ask(client(local))
    assert requests==["api.openai.com",("POST","/v1/responses",True)]


def test_cancel_before_connect_and_no_late_transmission(local,monkeypatch):
    start,release,done,cancel=Event(),Event(),Event(),Event()
    class Conn:
        def __init__(self,*args,**kw):self.sock=None
        def connect(self):
            start.set()
            release.wait(5)
            self.sock=self
        def request(self,*a):local.calls.append("api")
        def settimeout(self,*a):pass
        def close(self):done.set()
    monkeypatch.setattr(http.http.client,"HTTPSConnection",Conn)
    def stop():
        if start.wait(2):cancel.set()
    worker=Thread(target=stop)
    worker.start()
    try:
        with access.for_action(permission()):
            with pytest.raises(Cancelled):
                client(local).request("test",codex.PLAN_SCHEMA,cancel)
    finally:
        release.set()
        worker.join(timeout=3)
    assert done.wait(timeout=3) and not local.calls


def test_web_actions_and_thumbnail_provenance(local,monkeypatch):
    done=[]
    url="https://photos.invalid/a.jpg"
    page="https://example.invalid/photo"
    thumb="https://example.invalid/thumbnail"
    hit={"type":"image_result","image_url":url,"source_website_url":page,"thumbnail_url":thumb}
    found={"type":"web_search_call","status":"completed","results":[hit]}
    def post(route,model,body,*args,**kw):
        done.append(body)
        result={"queries":["pose"],"image_search_available":True,
                "candidates":[{"title":"photo","image_url":url,"page_url":"guessed","thumbnail_url":"guessed"},
                              {"title":"fake","image_url":"invented"}]}
        if "include" not in body:
            return response({"type":"web_search_call","status":"completed",
                             "action":{"type":"open_page","url":page}},message({"images":[]}))
        return response(found,message(result))
    monkeypatch.setattr(http,"post",post)
    trace=[]
    with access.for_action(permission()):
        c=client(local)
        data=c.request("find it",DISCOVER_SCHEMA,Event(),trace=trace,web_search=True)
        assert trace==[dict(type="web_search",action="search",query="",url="")]
        assert data["candidates"]==[dict(title="photo",image_url=url,page_url=page,thumbnail_url=thumb)]
        assert done[0]["include"]==["web_search_call.results"]
        assert done[0]["tools"][0]["search_content_types"]==["image","text"]
        assert done[0]["tool_choice"]=="required"
        c.request("check",SOURCE_SCHEMA,Event(),trace=trace,web_search=True,usage_stage="source_check")
        assert trace[-1]["action"]=="open_page" and trace[-1]["url"]==page
        assert done[1]["tools"]==[{"type":"web_search"}]
        assert local.ledger.calls[-1]["stage"]=="source_check"


def test_reject_invented_urls_including_failed_tools(local,monkeypatch):
    def post(*args,**kw):
        return response({"type":"web_search_call","status":"failed","action":{"type":"search"},
                         "results":[{"type":"image_result","image_url":"fake"}]},
                        message({"image_search_available":True,"candidates":[{"image_url":"fake"}]}))
    monkeypatch.setattr(http,"post",post)
    with access.for_action(permission()):
        trace=[]
        with pytest.raises(http.ApiError):
            client(local).request("find",DISCOVER_SCHEMA,Event(),web_search=True,trace=trace)
        assert not trace and not local.calls


def test_image_input_order_and_content_without_local_paths(local,monkeypatch,tmp_path):
    a=tmp_path/"a.png"
    b=tmp_path/"b.jpg"
    Image.new("RGB",(196,212),"red").save(a)
    Image.new("RGB",(292,203),"green").save(b)
    sent=[]
    def post(route,model,body,*args,**kw):
        sent.append(body)
        return response(message({"images":[]}))
    monkeypatch.setattr(http,"post",post)
    with access.for_action(permission()):
        c=client(local)
        c.request("check",codex.ASSESS_SCHEMA,Event(),images=[a,b])
        with pytest.raises(http.ApiError):ask(c,images=[local.file])
    assert len(sent)==1
    items=sent[0]["input"][0]["content"]
    assert str(tmp_path) not in str(sent)
    assert len(items)==3 and items[0]["type"]=="input_text"
    for item, path in zip(items[1:],[a,b]):
        assert item["type"]=="input_image" and item["detail"]=="high"
        assert base64.b64decode(item["image_url"].split(",")[1])==path.read_bytes()
    assert "tools" not in sent[0] and not local.calls


def test_generated_bytes_stay_separate_and_model_path_is_never_used(local,tmp_path,monkeypatch):
    buf=BytesIO()
    Image.new("RGB",(312,312),"green").save(buf,format="PNG")
    encoded=base64.b64encode(buf.getvalue()).decode()
    def post(route,model,body,*args,**kw):
        assert body["tools"][0]["type"]=="image_generation"
        assert body["max_tool_calls"]==1 and body["tool_choice"]=={"type":"image_generation"}
        return response({"type":"image_generation_call","status":"completed","result":encoded},
                       message({"generation_available":True,"image_paths":[str(local.file)]}))
    monkeypatch.setattr(http,"post",post)
    with access.for_action(permission()):
        c=client(local)
        req=GenerationRequest("Illustrated test card",1,tmp_path/"variants",model=c.model)
        out=ReferenceGenerator(c,tmp_path/"empty").run(req,Event())
    assert not out.error and len(out.images)==1
    assert out.images[0].read_bytes()==buf.getvalue() and not local.calls
    manifest=out.folder/"generation.json"
    raw=manifest.read_text(encoding="utf-8")
    assert PLACEHOLDER not in raw and encoded not in raw and ".env.local" not in raw
    info=json.loads(raw)
    assert info["images"][0]["path_source"]=="openai_image_generation"
    assert out.usage["source"]=="openai_responses" and c.last_api_image is None
    saved,_=load_generation(manifest)
    assert len(saved.images)==1 and saved.images[0]==out.images[0].resolve()


@pytest.mark.parametrize("data", [[],["bad"],["a","b"],[12345]])
def test_generation_rejects_bad_bytes_and_never_uses_text(local,monkeypatch,data):
    def post(*args,**kw):
        return response(*[{"type":"image_generation_call","status":"completed","result":raw}
                         for raw in data],message({"image_paths":[str(local.file)]}))
    monkeypatch.setattr(http,"post",post)
    with access.for_action(permission()):
        with pytest.raises(http.ApiError):ask(client(local),image_generation=True)
    assert not local.calls


@pytest.fixture
def app():
    obj=QApplication.instance() or QApplication([])
    ui.configure_app(obj)
    return obj


def test_one_run_is_never_preselected_or_persisted(app,local,monkeypatch):
    win=ui.MainWindow()
    d=CreditDialog(win)
    assert not win.api_permission and not d.confirm.isChecked() and not d.arm.isEnabled()
    assert not d.remember.isChecked()
    assert d.lock.isDefault() and not d.arm.isDefault()
    d._allow()
    assert d.permission is None
    d.confirm.setChecked(True)
    d.arm.click()
    assert d.result()==QDialog.DialogCode.Accepted and d.permission.ready
    win.api_permission=d.permission
    win.update_credit_route()
    win.save_settings()
    raw=ui.SETTINGS.read_text(encoding="utf-8")
    assert PLACEHOLDER not in raw and "api_permission" not in raw and "grant_only" not in raw
    assert win.take_api_permission(save_only=True) is None
    assert win.api_permission is d.permission
    assert win.take_api_permission() is d.permission and win.api_permission is None
    restored=ui.MainWindow()
    assert not restored.api_permission and not restored.api_preference.saved
    d.close()
    win.close()
    restored.close()


def remember_mode(win, monkeypatch):
    def choose(dialog):
        dialog.remember.setChecked(True)
        assert not dialog.arm.isEnabled()
        assert dialog.arm.text() == dialog.ui_text("Зберегти режим")
        dialog.confirm.setChecked(True)
        dialog.arm.click()
        return dialog.result()
    monkeypatch.setattr(CreditDialog, "exec", choose)
    win.choose_credit_route()
    assert not win.api_timer.isActive()
    assert win.api_button.text() == win.ui_text("API → Codex · завжди")


def test_remember_across_restarts_until_disabled(app, local, monkeypatch):
    win = ui.MainWindow()
    remember_mode(win, monkeypatch)
    saved = win.api_preference.path
    assert PLACEHOLDER not in saved.read_text(encoding="ascii")
    win.close()
    assert PLACEHOLDER not in ui.SETTINGS.read_text(encoding="utf-8")
    monkeypatch.setattr(access, "monotonic", lambda: 10**12)
    restored = ui.MainWindow()
    assert restored.api_button.property("armed")
    restored.apply_settings({"language": "en"})
    assert restored.api_button.text() == "API → Codex · always"
    assert restored.take_api_permission(save_only=True) is None
    first, second = restored.take_api_permission(), restored.take_api_permission()
    assert first.ready and second.ready and first is not second
    with access.for_action(first) as route:
        assert route and not first.ready
    assert second.ready
    restored.api_button.click()
    assert not saved.exists() and restored.take_api_permission() is None
    assert not restored.api_button.property("armed")
    restored.close()
    again = ui.MainWindow()
    assert not again.api_button.property("armed") and again.take_api_permission() is None
    again.close()


def test_saved_preference_retries_quota_step_then_starts_next_search_with_api(
        app, local, tmp_path, monkeypatch):
    win = ui.MainWindow()
    remember_mode(win, monkeypatch)
    monkeypatch.setattr(ui.SearchWorker, "start", lambda self: None)
    def post(*args, **kwargs):
        local.calls.append("api")
        if local.calls.count("api") == 1:
            return http._decode(429, json.dumps({"error": {"code": "credit_balance_exhausted"}}).encode())
        return response(message({"source": "api"}))
    monkeypatch.setattr(http, "post", post)
    request = SearchRequest("sample", 4, tmp_path, model="")
    win.launch_search(request)
    assert win.worker.request.model == access.DEFAULT_MODEL
    with access.for_action(win.worker.api_permission) as route:
        c = client(local, win.worker.request.model)
        peer = c.fork_for_search()
        assert ask(c)["source"] == "subscription"
        assert route.reason == "quota"
        assert ask(peer)["source"] == "subscription"
    win.worker_finished()
    assert win.api_button.property("armed")
    win.launch_search(request)
    with access.for_action(win.worker.api_permission) as route:
        assert route and not route.reason
        assert ask(client(local, win.worker.request.model))["source"] == "api"
    assert local.calls == ["api", "cli", "cli", "api"]
    win.worker_finished()
    monkeypatch.setattr(ui.GenerationWorker, "start", lambda self: None)
    win.settings["generation_model"] = ""
    win.start_generation(request)
    assert win.worker.request.model == access.DEFAULT_MODEL and win.worker.api_permission.ready
    win.close()


@pytest.mark.parametrize("change", ["rotated", "missing", "corrupt", "revoked"])
def test_persistent_choice_requires_same_key_and_valid_record(app, local, monkeypatch, change):
    win = ui.MainWindow()
    remember_mode(win, monkeypatch)
    if change == "rotated":
        local.file.write_text("OPENAI_API_KEY=" + PLACEHOLDER + "b")
    elif change == "missing":
        local.file.unlink()
    elif change == "corrupt":
        win.api_preference.path.write_bytes(b"true")
    else:
        second = ui.MainWindow()
        second.api_button.click()
        second.close()
    assert win.take_api_permission() is None
    assert not win.api_button.property("armed")
    win.close()
    reopened = ui.MainWindow()
    assert reopened.take_api_permission() is None
    reopened.close()


def test_dialog_does_not_approve_replaced_key(app, local):
    win = ui.MainWindow()
    dialog = CreditDialog(win)
    dialog.confirm.setChecked(True)
    dialog.remember.setChecked(True)
    local.file.write_text("OPENAI_API_KEY=" + PLACEHOLDER + "b")
    dialog.arm.click()
    assert dialog.permission is None and not dialog.arm.isEnabled()
    assert not win.api_preference.path.exists()
    dialog.close()
    win.close()


def test_failed_persistence_never_enables_api_or_keeps_it_active(app, local, monkeypatch):
    win = ui.MainWindow()
    warnings = []
    monkeypatch.setattr(ui.QMessageBox, "warning", lambda *args: warnings.append(args[-1]))
    def choose(dialog):
        dialog.confirm.setChecked(True)
        dialog.remember.setChecked(True)
        dialog.arm.click()
        return dialog.result()
    monkeypatch.setattr(CreditDialog, "exec", choose)
    def denied(*a, **k):
        raise PermissionError
    with monkeypatch.context() as patch:
        patch.setattr(access, "NamedTemporaryFile", denied)
        win.choose_credit_route()
    assert len(warnings) == 1 and win.take_api_permission() is None
    assert not win.api_preference.path.exists()
    win.choose_credit_route()
    assert win.api_first_active
    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", denied)
        win.choose_credit_route()
    assert len(warnings) == 2 and win.take_api_permission() is None
    assert not win.api_button.property("armed")
    win.close()


@pytest.mark.parametrize("mode",["search","generation","review"])
def test_worker_context_consumes_once(app,local,tmp_path,monkeypatch,mode):
    routes=[]
    def run(*a,**kw):
        routes.append(access.current())
        return SimpleNamespace()
    if mode=="search":
        monkeypatch.setattr(ui.SearchPipeline,"run",run)
        worker=ui.SearchWorker(SearchRequest("description",5,tmp_path))
    elif mode=="review":
        monkeypatch.setattr(ui,"retry_review",run)
        worker=ui.ReviewWorker(tmp_path/"review.json")
    else:
        monkeypatch.setattr(ui.ReferenceGenerator,"run",run)
        worker=ui.GenerationWorker(GenerationRequest("sample",1,tmp_path))
    worker.api_permission=permission()
    worker.run()
    worker.run()
    assert routes[0] and routes[1] is None
    assert access.current() is None and not worker.api_permission.ready
