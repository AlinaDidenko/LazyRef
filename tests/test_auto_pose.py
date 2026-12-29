"""Pose-guided final selection, using invented coordinates and generated test cards."""

from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import json

import pytest
from PIL import Image

from lazyref.custom_priorities import approved_plan
from lazyref.exporter import export_results, ranked_results
from lazyref import pose_geometry, pose_landmarks as lm
from lazyref.models import SearchResult
from lazyref.pose_review import PoseReview, check_saved_comparison, describe_comparison
from lazyref.pose_scope import AUTO, PARTS, focus_for
from lazyref.pose_selection import POSE_VERSION, refine_selection
from lazyref.pose_similarity import compare, mirror, signature
from lazyref.review_session import ReviewSession
from lazyref.retry_analysis import retry_review
from lazyref.ui import format_result_summary
from lazyref.ui_text import UiText
from lazyref.wide_search import WideSearchPipeline
from test_pose_selection import checked, options
from test_wide_search import Agent, full_loader, manifest, preview_loader
from test_custom_priorities import evaluate


BASE = ((120, 45), (136, 44), (104, 44), (149, 73), (91, 73),
        (150, 115), (90, 115), (151, 152), (89, 152), (139, 158),
        (101, 158), (139, 222), (101, 222), (139, 281), (101, 281),
        (127, 40), (113, 40))


def move(body=BASE, **joints):
    changed = list(body)
    for i, p in joints.items():
        changed[int(i[1:])] = p
    return tuple(changed)


HIGH = move(p5=(170, 35), p6=(70, 35), p7=(168, 0), p8=(72, 0))
EXTEND = move(p5=(198, 71), p6=(42, 71), p7=(237, 72), p8=(3, 72))
ONE = move(p5=(182, 38), p7=(145, 12))
FOLD = move(p5=(159, 115), p6=(81, 115), p7=(92, 82), p8=(145, 83))
STEP = move(p11=(176, 113), p12=(128, 222), p13=(234, 130), p14=(145, 275))
SIDE = tuple((y, 250-x) for x, y in BASE)
BEND = tuple((x+(158-y)*.9, y) if i<9 or i>=15 else (x, y) for i,(x,y) in enumerate(BASE))
SQUAT = move(p11=(193, 165), p12=(47, 165), p13=(155, 218), p14=(85, 218))
STANCES = [BASE, HIGH, EXTEND, ONE, FOLD, STEP, SIDE, BEND, SQUAT]


@pytest.mark.parametrize("view", STANCES)
def test_independent_of_translation_distance_and_unspecified_side(view):
    guide = signature(view, PARTS)
    candidate = tuple((2.3*x+204, 2.3*y+34) for x, y in view)
    for other in (candidate, mirror(candidate)):
        answer = compare(guide, other, True)
        assert answer["similarity"] == 100
        assert answer["support"] == 100
    assert all(compare(guide, other, True)["similarity"] < 100
               for other in STANCES if other != view)


@pytest.mark.parametrize("view,other,parts", [
    (HIGH, BASE, ("arms",)), (EXTEND, BASE, ("arms",)), (FOLD, EXTEND, ("arms",)),
    (STEP, BASE, ("legs",)), (SQUAT, BASE, ("legs",)), (SIDE, BASE, ("torso",)),
    (BEND, BASE, ("torso",)), (SIDE, BASE, PARTS), (HIGH, BASE, PARTS)])
def test_different_poses_do_not_tie(view, other, parts):
    guide = signature(view, parts)
    close = compare(guide, move(view, p0=(view[0][0]+3, view[0][1]-2)), True)
    different = compare(guide, other, True)
    assert close["similarity"] >= 96
    assert close["similarity"] - different["similarity"] > 15


def test_single_alignment_and_named_side():
    guide = signature(ONE, ("arms",))
    assert compare(guide, mirror(ONE), True)["similarity"] == 100
    assert compare(guide, mirror(ONE), False)["similarity"] < 85
    # Can't mirror just the arm on a person whose legs face the opposite way.
    combined = ONE[:9]+STEP[9:]
    mixed = mirror(ONE)[:9]+STEP[9:]
    assert compare(signature(combined, PARTS), mixed, True)["similarity"] < 94


def test_crop_only_compares_visible_regions():
    upper = HIGH[:9]+(None,)*6+HIGH[15:]
    ref = signature(upper, PARTS)
    assert ref and "arms" in ref.parts and "legs" not in ref.parts
    assert compare(ref, HIGH, True)["similarity"] == 100
    assert compare(ref, None, True) is None
    assert compare(ref, "group", True) is None
    assert signature(upper, ("legs",)) is None
    assert signature((None,)*17, PARTS) is None
    assert signature(((4, 4),)*17, PARTS) is None
    assert signature(BASE[:3]+(None,)*14, PARTS) is None
    assert compare(signature(EXTEND, ("arms",)), STEP, True) == compare(
        signature(EXTEND, ("arms",)), BASE, True)


def guided(tmp_path, label="Поза як на зразку", *, kind="pose", priority="required"):
    req = options(tmp_path)
    rows = req.custom_criteria
    rows[1].update(label=label, kind=kind, priority=priority)
    for r in rows[2:4]:
        r.update(label="grey background", kind="scene", priority="preferred")
    return req, approved_plan(rows)


@pytest.mark.parametrize("label,parts", [
    ("обидві руки підняті", ("arms",)), ("Рука витягнута до вікна", ("arms",)),
    ("torso leaning", ("torso",)), ("Розворот голови", ("head",)),
    ("Крок з опорою на ногу", ("legs",)), ("bent knees", ("legs",)),
    ("chin resting on one hand", ("arms",)), ("jump in mid-air", PARTS),
    ("людина робить сальто", PARTS), ("stance A17", PARTS), ("走る", PARTS),
    ("положення тіла", PARTS)])
def test_guide_drives_unknown_pose_without_magic_phrase(tmp_path, label, parts):
    req, plan = guided(tmp_path, label)
    assert focus_for(req, plan).parts == parts


@pytest.mark.parametrize("label", ["права рука", "лівою рукою", "рухи праворуч", "right arm", "turn left"])
def test_direction_protects_laterality(tmp_path, label):
    req, plan = guided(tmp_path, label)
    assert not focus_for(req, plan).mirror


@pytest.mark.parametrize("profile", ["custom", "pose", "strict"])
@pytest.mark.parametrize("mode", ["visual", "pose"])
def test_visual_and_pose_guides_work_across_priority_profiles(tmp_path, profile, mode):
    req, plan = guided(tmp_path)
    req = replace(req, reference_mode=mode, search_profile=profile,
                  custom_criteria=req.custom_criteria if profile == "custom" else None)
    if profile != "custom":
        for row in plan["criteria"]:
            row.pop("priority")
    assert focus_for(req, plan).parts == PARTS


def test_ignored_priorities_and_stale_keywords_are_not_reintroduced(tmp_path):
    req, _ = guided(tmp_path)
    rows = req.custom_criteria
    rows[2].update(kind="pose", label="положення ніг", priority="ignored", keywords=["left arm"])
    active = focus_for(req, approved_plan(rows))
    assert active.mirror and "legs" not in active.parts
    rows[1]["priority"] = "ignored"
    assert focus_for(req, approved_plan(rows)) is None
    rows[2].update(kind="detail", label="Поза як на фото", priority="preferred")
    rows[1].update(label="електрогітара", kind="subject")
    active = focus_for(req, approved_plan(rows))
    assert active.parts == PARTS and not active.mandatory


@pytest.mark.parametrize("caption", ["група людей", "двоє танцюристів", "two people", "couple"])
def test_groups_are_not_a_single_pose(tmp_path, caption):
    req, _ = guided(tmp_path)
    req.custom_criteria[0]["label"] = caption
    assert focus_for(req, approved_plan(req.custom_criteria)) is None


@pytest.mark.parametrize("label,kind", [("тінь на стіні","scene"), ("лише зелена куртка","detail"),
    ("усмішка", "pose"), ("без урахування пози", "pose"), ("no arm requirements", "pose")])
def test_unrelated_or_negated_request_has_no_pose_filter(tmp_path, label, kind):
    req, plan = guided(tmp_path,label,kind=kind)
    assert focus_for(req, plan) is None


def example(tmp_path):
    req, plan = guided(tmp_path, "положення обох рук")
    ranked = [checked(tmp_path, key, plan, score, seed=i) for i,(key,score) in
              enumerate([("aaaa",94),("bbbb",91),("cccc",88),("dddd",86)])]
    focus = focus_for(req, plan)
    guide = signature(HIGH, focus.parts)
    items = {a.candidate.id: dict(gap="unknown", keep=96, preview_sha256="b"*64,
             pose=compare(guide, body, True)) for a,body in zip(ranked,(HIGH, BASE, HIGH, EXTEND))}
    data = {"version":POSE_VERSION, "focus":focus.key, "parts":list(focus.parts), "criterion":AUTO,
            "guide_gap":"unknown", "status":"ready", "guide_sha256":"a"*64, "items":items}
    return req,plan,ranked,dict(pose_comparison=data)


def test_selects_an_eligible_match_and_retains_all_metadata(tmp_path):
    req,plan,ranked,stats = example(tmp_path)
    original = deepcopy(ranked)
    assert ranked_results(req, ranked) == ranked
    folder,saved = export_results(req,ranked,plan,stats)
    assert [a.candidate.id for a in saved] == ["aaaa","cccc"]
    manifest = json.loads((folder/"manifest.json").read_bytes())
    assert manifest["statistics"]["pose_changes"][0]["reason"] == "visible_pose"
    assert ranked == original
    assert [a.assessment for a in saved] == [ranked[0].assessment, ranked[2].assessment]


@pytest.mark.parametrize("reason", ["wrong_side","stale_focus","weak","only_partial","disallowed",
     "preference","small_gain","unseen","late","group","non_integer","repeated_id","bad_key",
     "empty","poor_evidence","corrupt","wrong_version","ignored","reference_removed","no_cutoff"])
def test_evidence_and_existing_search_rules_take_precedence(tmp_path,reason):
    req,plan,ranked,stats = example(tmp_path)
    data = stats["pose_comparison"]
    answer = data["items"]["cccc"]
    stats["pose_changes"] = [{"out":"stale"}]
    if reason == "wrong_side":
        plan["criteria"][1]["label"] = "right arm"
        data["focus"] = focus_for(req,plan).key
        answer["pose"]["mirrored"] = True
    if reason == "stale_focus": data["focus"] = "stale"
    if reason == "weak": ranked[2].assessment.score = 78
    if reason == "only_partial": ranked[2].assessment.criterion_checks[1]["status"] = "uncertain"
    if reason == "disallowed": ranked[2].assessment.criterion_checks[1]["status"] = "not_met"
    if reason == "preference": ranked[2].assessment.criterion_checks[2]["status"] = "not_met"
    if reason == "small_gain": data["items"]["bbbb"]["pose"]["similarity"] = 91
    if reason == "unseen": data["items"].pop("aaaa")
    if reason == "late": data["status"] = "pending"
    if reason == "group": answer.pop("pose")
    if reason == "non_integer": answer["pose"]["similarity"] = True
    if reason == "repeated_id": ranked[2].candidate.id = ranked[0].candidate.id
    if reason == "bad_key": data["criterion"] = "c1"
    if reason == "empty": data["parts"] = []
    if reason == "poor_evidence": answer["pose"]["support"] = 39
    if reason == "corrupt": answer["pose"] = 1
    if reason == "wrong_version": data["version"] = -1
    if reason == "ignored": plan["criteria"][1]["priority"] = "ignored"
    if reason == "reference_removed": req = replace(req, reference_image=None)
    if reason == "no_cutoff": req.count = len(ranked)
    assert refine_selection(req,plan,ranked,stats) == ranked
    assert "pose_changes" not in stats


def session(req,plan):
    return SimpleNamespace(path=req.reference_image.parent/"review.json",
                           data={"plan":plan,"guide":{"sha256":sha256(req.reference_image.read_bytes()).hexdigest(),
                                                        "file":req.reference_image.name},"assets":[]})


def ready_review(req,plan,assets,history=None):
    task=PoseReview.start(req,plan,session(req,plan),history or {})
    for a in assets:
        task.add(replace(a,review_owned=True),sha256(a.preview.read_bytes()).hexdigest())
    task.pool.shutdown(wait=True)
    data=task.snapshot({})
    task.close()
    return data


def test_reuse_scores_only_for_the_identical_guide_and_preview(tmp_path,monkeypatch):
    req,plan,assets,_=example(tmp_path)
    calls=[]
    def compute(self,path):
        calls.append(path)
        return HIGH if path!=assets[1].preview else BASE
    monkeypatch.setattr(PoseReview,"_body",compute)
    data=ready_review(req,plan,assets)
    assert data["status"]=="ready" and data["parts"]==["arms"]
    assert len(calls)==len(assets)+1
    assert data["items"]["aaaa"]["pose"]["similarity"]==100
    assert set(data["items"]["aaaa"]["pose"])=={"support","similarity","mirrored"}
    assert "points" not in json.dumps(data)
    calls.clear()
    history={"pose_comparison":data}
    cached=ready_review(req,plan,assets,history)
    assert cached["reused"]==len(assets) and cached["items"]==data["items"]
    assert not calls
    Image.new("RGB",(160,250),"red").save(assets[0].preview)
    cached=ready_review(req,plan,assets,history)
    assert cached["reused"]==3 and calls==[req.reference_image,assets[0].preview]
    calls.clear()
    Image.new("RGB",(156,250),"green").save(req.reference_image)
    cached=ready_review(req,plan,assets,history)
    assert cached["reused"]==0 and len(calls)==5
    check_saved_comparison(history,req,session(req,plan))
    assert "pose_comparison" not in history


@pytest.mark.parametrize("reason",["unavailable","group","nothing","late","corrupt","changed","fault"])
def test_fail_safe_no_wait_no_fabricated_scores(tmp_path,monkeypatch,reason):
    req,plan,assets,_=example(tmp_path)
    gate=Event()
    entered=Event()
    def compute(self,path):
        if reason=="late":
            entered.set()
            gate.wait(8)
        if reason=="unavailable" or reason=="fault" and path==assets[2].preview:
            raise OSError("no measurement")
        if reason=="group":
            return "group"
        if reason=="nothing":
            return None
        return HIGH
    monkeypatch.setattr(PoseReview,"_body",compute)
    t=PoseReview.start(req,plan,session(req,plan),{})
    try:
        for a in assets:
            t.add(replace(a,review_owned=True),"c"*64)
        if reason=="late":
            assert entered.wait(4)
            assert not t.guide.done()
        else:
            t.pool.shutdown(wait=True)
        data=t.snapshot({})
        if reason=="late":
            assert data["status"]=="pending"
            t.close()
            assert not t.guide.done()
            assert all(job.cancelled() for _,job in t.jobs.values())
        elif reason=="corrupt":
            data["items"]["aaaa"]["pose"]["support"]=101
        elif reason=="changed":
            plan["criteria"][1]["label"]="Точне положення ніг"
        else:
            assert data["status"] in ("guide_inconclusive","unavailable")
        stats={"pose_comparison":data}
        assert refine_selection(req,plan,assets,stats) is assets
        check_saved_comparison(stats,req,session(req,plan))
        assert not stats
    finally:
        gate.set()
        t.pool.shutdown(wait=True)


@pytest.mark.parametrize("attr,loader",[("_LANDMARKS",lm.load_landmarks),("_DETECTOR",lm.load_detector)])
def test_wrong_weights_cannot_be_loaded(tmp_path,monkeypatch,attr,loader):
    p=tmp_path/"model.onnx"
    p.write_bytes(b"corrupt")
    monkeypatch.setattr(lm,attr,p)
    with pytest.raises(ValueError):
        loader()


def test_detector_suppresses_duplicate_proposals_and_abstains_for_a_group(monkeypatch):
    np=pytest.importorskip("numpy")
    class Proposal:
        def __init__(self,indices):self.indices=indices
        def run(self,outputs,inputs):
            logits=np.full((1,2254,1),-10.0)
            marks=np.zeros((1,2254,12))
            for i in self.indices:
                logits[0,i,0]=4.0
                marks[0,i,:8]=[0.,0.,32.,32.,0.,0.,0.,-80.]
            return logits,marks
    im=Image.new("RGB",(224,224))
    assert lm.locate(Proposal([]),im) is None
    assert isinstance(lm.locate(Proposal([800,801]),im),lm.Region)
    assert lm.locate(Proposal([800,825]),im)=="group"
    assert lm.observe(None,Proposal([800,825]),im)=="group"
    assert lm._anchor(0)==lm._anchor(1)
    assert lm._anchor(1568)==lm._anchor(1569)
    assert lm._anchor(2253)==lm._anchor(2248)
    with pytest.raises(ValueError):lm._anchor(2254)


def test_low_confidence_unstable_and_off_photo_joints_do_not_vote():
    np=pytest.importorskip("numpy")
    pts=np.asarray(BASE,dtype=float)
    changed=pts.copy()
    changed[7]+=(80,100)
    scores=np.ones(17)
    scores[8]=.01
    stable=lm._stable((pts,np.ones(17)),(changed,scores),lm.Region(0,0,350))
    assert stable[7] is None and stable[8] is None
    assert stable[9]==BASE[9]
    assert lm._stable(None,(changed,scores),lm.Region(0,0,350)) is None


def test_real_models_run_locally_and_reject_a_blank_guide(tmp_path):
    pytest.importorskip("onnxruntime")
    det,net=lm.load_detector(),lm.load_landmarks()
    for model in (det,net):
        assert model.get_providers()==["CPUExecutionProvider"]
    assert lm.observe(net,det,Image.new("RGB",(256,256))) is None
    req,plan,assets,_=example(tmp_path)
    data=ready_review(req,plan,assets)
    assert data["status"]=="guide_inconclusive" and not data["items"]


@pytest.mark.parametrize("language",["uk","en"])
@pytest.mark.parametrize("status",["unavailable","pending","guide_inconclusive","ready"])
def test_ui_feedback_uses_general_pose_copy(language,status):
    tr=UiText(language)
    result=SearchResult(None,[],3,examined=6)
    d=dict(status=status,items={"a":{"pose":{"support":82}}})
    describe_comparison(result,{"pose_comparison":d})
    msg=format_result_summary(tr,result,0,None)
    assert ("поз" if language=="uk" else "pose") in msg.lower()
    assert "колін" not in msg and "knee" not in msg.lower()
    if status=="ready":
        assert result.pose_compared==1


def test_automatic_pipeline_reuses_results_and_save_only_retry(tmp_path,monkeypatch):
    req,plan=guided(tmp_path,"Обидві руки простягнуті в боки")
    req.search_rounds=1
    phases=[]
    seen={}
    ready=Event()
    def loader(c,directory,network):
        thumb,asset=preview_loader(c,directory,network)
        seen[sha256(asset.preview.read_bytes()).hexdigest()]=c.title
        return thumb,asset
    def body(self,path):
        if path.suffix==".png":
            return EXTEND
        name=seen[sha256(path.read_bytes()).hexdigest()]
        phases.append(name)
        if len(phases)==3:
            ready.set()
        return BASE if name=="Photo 1" else EXTEND
    class Client(Agent):
        def assess(self,description,batch,cancel,**kwargs):
            self.assess_calls+=1
            self.calls.append(("assess",[a.candidate.id for a in batch]))
            out={}
            for a in batch:
                i=int(a.candidate.title.split()[-1])
                rating=evaluate(kwargs["criteria"],a)
                rating.score=93-i
                out[a.candidate.id]=rating
            assert ready.wait(3)
            return out
    monkeypatch.setattr(PoseReview,"_body",body)
    def run(agent):
        return WideSearchPipeline(agent,full_loader,preview_loader=loader).run(req,Event())
    first=Client(batch_size=3)
    result=run(first)
    assert not result.error,result.error
    assert first.assess_calls==first.searches==1
    assert result.pose_compared==3 and result.pose_changes==1
    assert [a.candidate.title for a in result.assets]==["Photo 0","Photo 2"]
    stats=manifest(result)["statistics"]
    assert stats["pose_comparison"]["parts"]==["arms"]
    assert stats["pose_changes"][0]["reason"]=="visible_pose"
    cached=Client(batch_size=3)
    replay=run(cached)
    assert not replay.error and not cached.calls
    assert replay.reused_assessments==replay.pose_compared==3 and replay.pose_changes==1
    assert len(phases)==3
    path=Path(manifest(result)["review_session"]["path"])
    review=ReviewSession.load_metadata(path)
    review.data["export_pending"]=True
    review.save()
    retry=retry_review(path,Event(),client=cached,save_only=True)
    assert not retry.error and retry.pose_changes==1 and not cached.calls
    assert [a.candidate.title for a in retry.assets]==["Photo 0","Photo 2"]
    assert len(phases)==3


@pytest.mark.parametrize("view", [HIGH, EXTEND, ONE, FOLD, STEP, SIDE, BEND, SQUAT])
def test_sample_alone_can_select_a_closer_pose_without_a_name(tmp_path, view):
    req, plan = guided(tmp_path, "same silhouette")
    req.count = 1
    ranked = [checked(tmp_path, key, plan, score, seed=i) for i,(key,score) in
              enumerate([("aaaa",94),("bbbb",91)])]
    focus = focus_for(req, plan)
    guide = signature(view, focus.parts)
    items = {a.candidate.id: dict(gap="unknown", keep=96,
             pose=compare(guide, body, True)) for a,body in zip(ranked,(BASE, view))}
    stats = dict(pose_comparison=dict(version=POSE_VERSION, focus=focus.key,
         parts=list(focus.parts), criterion=AUTO, guide_gap="unknown", status="ready", items=items))
    assert refine_selection(req, plan, ranked, stats)[0] is ranked[1]
    assert stats["pose_changes"][0]["reason"] == "visible_pose"


def test_reject_ambiguous_group_even_when_old_leg_rule_strong(tmp_path, monkeypatch):
    from test_pose_selection import fixture
    req, plan, ranked, stats = fixture(tmp_path)
    ranked[2] = checked(tmp_path, "cccc", plan, 92, seed=3)
    focus = focus_for(req, plan)
    comparison = stats["pose_comparison"]
    comparison.update(version=POSE_VERSION, focus=focus.key, parts=["legs"])
    comparison["items"]["cccc"]["gap"] = "group"
    assert refine_selection(req, plan, ranked, stats) == ranked
    monkeypatch.setattr(pose_geometry, "load_model", lambda: None)
    monkeypatch.setattr(pose_geometry, "classify", lambda *args: "near")
    monkeypatch.setattr(PoseReview, "_body", lambda self, path:
                        BASE if path == req.reference_image else "group")
    data = ready_review(req, plan, ranked)
    assert data["status"] == "ready"
    assert all(v["gap"] == "group" and "pose" not in v for v in data["items"].values())


def test_generated_pose_with_no_named_pose_still_compares_visible_body(tmp_path):
    req, plan = guided(tmp_path, "blue sky", kind="scene")
    req = replace(req, reference_mode="pose", search_profile="pose", custom_criteria=None)
    assert focus_for(req, plan).parts == PARTS
    plan["criteria"][1].update(kind="pose", label="без урахування пози")
    assert focus_for(req, plan) is None


def test_multi_person_detector_and_small_bystanders(tmp_path, monkeypatch):
    from lazyref import pose_people
    pytest.importorskip("numpy")
    large = (20, 10, 160, 340, .75)
    second = (172, 20, 305, 312, .7)
    bystander = (360, 20, 390, 82, .6)
    assert pose_people.prominent([large, bystander]) == large
    assert pose_people.prominent([large, second]) == "group"
    assert pose_people.prominent([]) is None
    assert pose_people._overlap(large, large) == 1.
    assert pose_people._overlap(large, second) == 0.
    if pytest.importorskip("onnxruntime"):
        model = pose_people.load()
        assert pose_people.people(model, Image.new("RGB",(512,256))) == []
    monkeypatch.setattr(pose_people, "people", lambda *_: [large, second])
    assert lm.observe(None, None, Image.new("RGB",(512,352)), "detector") == "group"
    p = tmp_path/"bad.onnx"
    p.write_bytes(b"bad")
    monkeypatch.setattr(pose_people, "_MODEL", p)
    with pytest.raises(ValueError):
        pose_people.load()


@pytest.mark.parametrize("loss,similarity,support,expected", [
    (0, 85, 82, True),     # equal grades with a large, clear discrepancy
    (1, 85, 95, True),     # adjacent grades, similar coverage
    (1, 85, 94, False),    # fewer joints visible in the lower-rated photo
    (2, 85, 100, False),   # preserve a better-rated photo
    (3, 93, 100, False),   # the larger gap needs exceptional evidence
    (3, 94, 88, True),
    (3, 96, 87, False),
    (4, 100, 100, False),
])
def test_prefer_stronger_visual_ratings_unless_geometry_is_exceptional(tmp_path,loss,similarity,support,expected):
    req,plan,ranked,stats=example(tmp_path)
    signals=stats['pose_comparison']['items']
    signals['bbbb']['pose'].update(similarity=55,support=100)
    signals['cccc']['pose'].update(similarity=similarity,support=support)
    signals['dddd']['pose']=None
    ranked[2].assessment.score=ranked[1].assessment.score-loss
    answer=refine_selection(req,plan,ranked,stats)
    assert (answer[1] is ranked[2]) is expected
    assert len(answer)==len(ranked) and set(map(id,answer))==set(map(id,ranked))


@pytest.mark.parametrize("border", [0, 7])
def test_scan_overlay_maps_points_back_to_actual_guide(tmp_path, monkeypatch, border):
    # The scorer trims a uniform border. The GUI shows the untrimmed photo.
    image = Image.new("RGB", (240, 160), "white")
    image.paste((50, 20, 10), (border, border, 240-border, 160-border))
    path = tmp_path / "guide.png"
    image.save(path)
    views = []
    def observe(net, detector, source, people):
        views.append(source.size)
        return tuple((source.width*.25, source.height*.75) if i == 3 else None for i in range(17))
    monkeypatch.setattr(lm, "observe", observe)
    engine = lm.BodyEstimator.__new__(lm.BodyEstimator)
    engine.detector = engine.landmarks = engine.people = None
    raw = engine.measure(path)
    x, y = 240-2*border, 160-2*border
    assert views == [(x, y)]
    assert raw[3] == (x*.25, y*.75)
    assert engine.overlay[3] == pytest.approx(((border+x*.25)/240, (border+y*.75)/160))
    assert engine.overlay[4] is None
    assert engine.measure(path, for_display=True)[3] == (.25, .75)


@pytest.mark.parametrize("measured", [BASE, None, "group"])
def test_live_pose_uses_guide_worker_only_once(tmp_path, monkeypatch, measured):
    req, plan = guided(tmp_path)
    started, release = Event(), Event()
    calls, messages = [], []
    expected = tuple((pt[0]/300, pt[1]/300) if pt else None for pt in measured) if measured is BASE else None
    class Engine:
        overlay = expected
        def measure(self, path):
            calls.append(path)
            started.set()
            assert release.wait(5)
            return measured
    monkeypatch.setattr(lm, 'BodyEstimator', Engine)
    task = PoseReview.start(req, plan, session(req, plan), {})
    try:
        assert started.wait(3)
        task.watch_guide(lambda event, data: messages.append((event,data)))
        assert not messages and not task.guide.done()
        release.set()
        task.pool.shutdown(wait=True)
        assert calls == [req.reference_image]
        assert messages == ([("guide", expected)] if measured is BASE else [])
        assert "guide_points" not in task.snapshot({})
    finally:
        release.set()
        task.close()


def test_progress_does_not_add_requests_or_reveal_candidates(tmp_path):
    from test_wide_search import request
    snapshots = []
    def run(folder, report):
        agent = Agent()
        pipe = WideSearchPipeline(agent, full_loader, preview_loader=preview_loader, on_activity=report)
        result = pipe.run(request(folder, reuse_cache=False), Event())
        assert not result.error and result.assets
        return ([x.candidate.id for x in result.assets], agent.searches, agent.assess_calls,
                [kind for kind,_ in agent.calls], result.examined, result.screened)
    def observe(event, values):
        assert event == "counts"
        snapshots.append(values)
    baseline = run(tmp_path / "previous", None)
    assert run(tmp_path / "current", observe) == baseline
    assert snapshots[0] == (20, 0, 0)
    assert snapshots[-1] == (20, 20, 20)
    assert all(type(v) is int for row in snapshots for v in row)
    def failed(*_):
        raise RuntimeError("Progress window is gone")
    assert run(tmp_path / "failed", failed) == baseline
