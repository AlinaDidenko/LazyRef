"""Scheduling regressions. Real CLI client and files, synthetic model responses, no network."""

from copy import copy, deepcopy
from dataclasses import asdict, replace
import json
import sys
from threading import Barrier, Event, get_ident
from uuid import uuid4

import pytest

from lazyref.codex import ASSESS_SCHEMA, PLAN_SCHEMA, CodexClient
from lazyref.models import check_cancel
from lazyref.review_session import ReviewSession
from lazyref.search_cache import SearchCache
from lazyref.wide_agent import DISCOVER_SCHEMA, SCREEN_SCHEMA, SOURCE_SCHEMA
from lazyref.wide_search import WideSearchPipeline
from test_search_quality import PLAN, rating
from test_wide_search import Agent, candidate_row, full_loader, manifest, preview_loader, request


def run(client, req, *, cancel=None, loader=preview_loader, **callbacks):
    return WideSearchPipeline(client, full_loader, preview_loader=loader).run(req, cancel or Event(), **callbacks)


def test_cli_overlap_matches_sequential_batches_history_results_usage_and_warm_cache(tmp_path, monkeypatch):
    owner = get_ident()
    meet_screen = Barrier(2, timeout=5)
    meet_detail = Barrier(2, timeout=5)
    owner_calls, statuses, workers, prompts = set(), [], set(), []
    for name in ("asset", "get", "put_many", "store_asset", "close"):
        original = getattr(SearchCache, name)

        def traced(*args, original=original, **kwargs):
            owner_calls.add(get_ident())
            return original(*args, **kwargs)
        monkeypatch.setattr(SearchCache, name, traced)

    def cli(self, prompt, schema, cancel, images, *, usage_call, trace, status, **kwargs):
        check_cancel(cancel)
        thread = str(uuid4())
        self.last_thread_id = thread
        usage_call.observe({"type": "thread.started", "thread_id": thread})
        usage_call.observe({"type": "turn.started"})
        if self is not client:
            workers.add(get_ident())
            assert get_ident() != owner
        if schema is PLAN_SCHEMA:
            data = deepcopy(PLAN)
        elif schema is ASSESS_SCHEMA:
            order = json.loads(prompt.split("Attachment IDs: ")[1])
            if parallel and len(order) == 3:
                meet_detail.wait()
            data = {"images": [{"id": a["id"], **asdict(rating())} for a in order]}
        else:
            task = json.loads(prompt.split("Task data: ")[1])
            if schema is DISCOVER_SCHEMA:
                prompts.append(task)
                n = len(task["recent_queries"])
                assert task["already_collected"] == 13 * n
                if parallel and n:
                    assert self is not client
                    status("background discovery")
                    meet_screen.wait()
            elif schema is SCREEN_SCHEMA and parallel and len(probes.calls) == 1:
                assert self is client
                meet_screen.wait()
            else:
                assert schema in (SCREEN_SCHEMA, SOURCE_SCHEMA)
            data = probes.request(prompt, schema, cancel, trace=trace)
        assert thread == self.last_thread_id
        usage_call.observe({"type": "turn.completed", "usage": {"input_tokens": 12, "output_tokens": 7}})
        return data

    monkeypatch.setattr(CodexClient, "_request", cli)
    snapshots, bodies = [], []
    for parallel in (False, True):
        client = CodexClient(sys.executable, "synthetic", reasoning_effort="high")
        req = replace(request(tmp_path / str(parallel)), discovery_limit=40, search_rounds=2,
                      search_schedule="pipeline" if parallel else "sequential")
        probes = Agent(batch_size=13)
        result = run(client, req, status=lambda text: statuses.append((get_ident(), text)))
        assert not result.error, result.error
        assert result.discovered == result.screened == 26 and result.examined == 8
        report = manifest(result)
        stats = report["statistics"]
        assert stats["metrics"]["overlapped_searches"] == int(parallel)
        assert stats["metrics"]["overlapped_assessments"] == int(parallel)
        assert stats["metrics"]["first_result_seconds"] <= stats["metrics"]["seconds_before_export"]
        snapshots.append({k: stats[k] for k in ("rounds", "screening", "candidates", "evaluations", "retrieval")})
        bodies.append([(a.candidate.id, a.path.read_bytes()) for a in result.assets])
        summary = result.usage["summary"]
        assert summary["calls"] == summary["complete_calls"] == 10
        assert summary["reported_tokens"]["total_tokens"] == 190
        assert len({call["thread_id"] for call in result.usage["calls"]}) == 10
        assert all(call["requested_reasoning_effort"] == "high" for call in result.usage["calls"])
        assert json.loads(client.usage_ledger.mirror_path.read_bytes())["summary"] == summary
        assert json.loads(client.usage_ledger.path.read_bytes())["summary"] == summary
        warmed = run(client, req)
        assert not warmed.error and warmed.usage["summary"]["calls"] == 0
    assert prompts[:2] == prompts[2:]
    assert snapshots[0] == snapshots[1] and bodies[0] == bodies[1]
    assert owner_calls == {owner} and len(workers) == 1
    assert {t for t, _ in statuses} == {owner} and (owner, "background discovery") in statuses


class Dual(Agent):
    def fork_for_search(self):
        return copy(self)


@pytest.mark.parametrize("scenario", ["timeout", "cancel", "bad_screen", "denied"])
def test_failed_stages_are_drained_and_invalid_responses_are_never_assessed(tmp_path, scenario):
    cancel = Event()
    started, stopped = Event(), Event()

    class Client(Dual):
        def request(self, prompt, schema, stop, **kwargs):
            task = json.loads(prompt.split("Task data: ")[1])
            if schema is DISCOVER_SCHEMA and task["recent_queries"]:
                started.set()
                try:
                    if scenario == "timeout":
                        raise TimeoutError("late discovery")
                    if scenario == "denied":
                        raise RuntimeError("Account limit reached")
                    assert stop.wait(5)
                    check_cancel(stop)
                finally:
                    stopped.set()
            if schema is SCREEN_SCHEMA:
                assert started.wait(5)
                if scenario == "cancel":
                    cancel.set()
                    check_cancel(stop)
                if scenario == "bad_screen":
                    return {"images": []}
            return super().request(prompt, schema, stop, **kwargs)

        def assess(self, *args, **kwargs):
            assert stopped.is_set()
            return super().assess(*args, **kwargs)

    client = Client(batch_size=13)
    result = run(client, request(tmp_path), cancel=cancel)
    assert stopped.is_set()
    assert result.cancelled == cancel.is_set() == (scenario == "cancel")
    if scenario == "timeout":
        assert not result.error and result.partial_search and result.screened == 13
        assert len(result.assets) == 2 and result.examined == 8
        assert manifest(result)["statistics"]["retrieval"][-1]["status"] == "error"
    else:
        assert not result.examined and not result.assets
        assert bool(result.error) == (scenario != "cancel")
        if scenario == "denied":
            assert "Account limit" in result.error
        if scenario == "bad_screen":
            assert "мініатюр" in result.error


@pytest.mark.parametrize("fail_foreground", [False, True])
def test_finished_sibling_is_retained_and_unfinished_detail_recovers(tmp_path, fail_foreground):
    paired = Barrier(2, timeout=5)
    done = Event()
    owner = get_ident()

    class Client(Dual):
        def assess(self, *args, **kwargs):
            paired.wait()
            if (get_ident() == owner) == fail_foreground:
                assert done.wait(5)
                raise TimeoutError("detail timed out")
            return super().assess(*args, **kwargs)

    # Signal only after a fully returned job (or a published owner batch).
    from lazyref.model_concurrency import ModelPair
    from contextlib import contextmanager
    original = ModelPair.background

    @contextmanager
    def mark_finished(self, *args):
        with original(self, *args) as future:
            if fail_foreground:
                future.add_done_callback(lambda _: done.set())
            yield future

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ModelPair, "background", mark_finished)
        result = WideSearchPipeline(Client(), full_loader, preview_loader=preview_loader,
                                    on_preview=lambda _: done.set()).run(request(tmp_path), Event())
    assert result.error == "detail timed out"
    assert result.examined == 3 and result.pending_review == 5
    session = ReviewSession.load(result.retry_path)
    assert len(session.assets()) == 8 and session.pending_count == 5
    assert session.request().search_schedule == "pipeline"


def test_paired_rounds_merge_order_dedup_alternates_and_fall_back(tmp_path):
    rendezvous = Barrier(2, timeout=5)
    traces = []

    class Client(Dual):
        def request(self, prompt, schema, cancel, **kwargs):
            if schema is not DISCOVER_SCHEMA:
                return super().request(prompt, schema, cancel, **kwargs)
            data = json.loads(prompt.split("Task data: ")[1])
            n = len(data["recent_queries"]) + 1
            if prompt.startswith("Use different real-life"):
                n += 1
            traces.append((n, data))
            if n in (2, 3):
                rendezvous.wait()
            rows = [candidate_row(n)]
            if n == 3:
                rows.append({**candidate_row(2), "page_url": "https://backup.example.net/picture"})
            kwargs["trace"].append({"action": "search"})
            return {"image_search_available": True, "queries": [f"q{n}"], "candidates": rows,
                    "strategy": "test", "limitation": "", "blocked_sources": []}

    req = replace(request(tmp_path), search_schedule="paired", discovery_limit=200, search_rounds=6)
    result = run(Client(), req)
    assert not result.error, result.error
    stats = manifest(result)["statistics"]
    assert stats["metrics"]["paired_rounds"] == 2 and stats["metrics"]["pair_low_yield_fallback"]
    assert [r["title"] for r in stats["candidates"]] == [f"Photo {n}" for n in range(1, 7)]
    assert [r["new_candidates"] for r in stats["rounds"]] == [1] * 6
    assert stats["retrieval"][2]["alternate_pages"] == {
        stats["candidates"][1]["id"]: ["https://backup.example.net/picture"]}
    assert [d["recent_queries"] for _, d in sorted(traces)] == [
        [], ["q1"], ["q1"], ["q1", "q2", "q3"], ["q1", "q2", "q3", "q4"], ["q1", "q2", "q3", "q4", "q5"]]
    assert result.screened == result.examined == 6


def test_new_blocks_during_overlap_are_applied_before_accepting_later_urls(tmp_path):
    started = Event()

    class Client(Dual):
        def request(self, prompt, schema, cancel, **kwargs):
            if schema is DISCOVER_SCHEMA and json.loads(prompt.split("Task data: ")[1])["recent_queries"]:
                started.set()
                kwargs["trace"].append({"action": "search"})
                return {"image_search_available": True, "queries": ["second"], "blocked_sources": [],
                        "candidates": [{**candidate_row(10), "image_url": "https://blocked.example.org/a.jpg"},
                                       candidate_row(11)]}
            return super().request(prompt, schema, cancel, **kwargs)

    def load(candidate, directory, network):
        assert started.wait(5)
        network.access.blocked["blocked.example.org"] = "HTTP 429"
        assert "blocked.example.org" not in candidate.image_url
        return preview_loader(candidate, directory, network)

    req = replace(request(tmp_path), search_rounds=2)
    result = run(Client(batch_size=1), req, loader=load)
    assert not result.error, result.error
    assert result.discovered == result.screened == 2
    assert manifest(result)["statistics"]["retrieval"][-1]["discarded"] == 1


def test_overlapping_long_wait_stays_visible_until_both_calls_finish(tmp_path):
    from lazyref.model_concurrency import ModelPair
    signals = []
    client = Dual()
    client.wait_changed = signals.append
    client.usage_ledger = None
    with ModelPair(client, Event(), lambda _: None, "pipeline") as jobs:
        jobs.peer.wait_changed(True)
        client.wait_changed(False)
        client.wait_changed(True)
        jobs.peer.wait_changed(False)
        assert signals == [True]
        client.wait_changed(False)
    assert signals == [True, False]


def test_schedule_validated_and_selectable_in_both_languages(tmp_path):
    from PySide6.QtWidgets import QApplication
    from lazyref.settings import normalize_settings
    from lazyref.ui import SettingsDialog
    import shiboken6

    settings, invalid = normalize_settings({"search_schedule": 10}, tmp_path)
    assert settings["search_schedule"] == "pipeline" and "search_schedule" in invalid
    with pytest.raises(ValueError):
        replace(request(tmp_path), search_schedule="unbounded").validate()
    app = QApplication.instance() or QApplication([])
    for language, text in (("uk", "Пошук і відбір разом"), ("en", "Search while screening")):
        dialog = SettingsDialog({"language": language}, None)
        assert dialog.schedule.currentText() == text
        assert dialog.schedule.findData("paired") == -1
        for key in ("sequential", "pipeline", "classic"):
            dialog.schedule.setCurrentIndex(dialog.schedule.findData(key))
            assert dialog.values()["search_schedule"] == key
            assert dialog.schedule.accessibleDescription()
            if key == "classic":
                assert dialog.schedule.currentText() == ("Класичний відбір" if language == "uk"
                                                         else "Classic selection")
        assert not hasattr(dialog, "strategy")
        assert dialog.schedule.isEnabled() and dialog.advanced.isHidden()
        shiboken6.delete(dialog)
    app.processEvents()


@pytest.mark.parametrize("bad,expected", [(0, 20), (12, 8), (8, 12)])
def test_last_two_screening_batches_overlap_and_only_valid_ids_are_used(tmp_path, bad, expected):
    together = Barrier(2, timeout=5)

    class Client(Dual):
        def request(self, prompt, schema, cancel, **kwargs):
            result = super().request(prompt, schema, cancel, **kwargs)
            if schema is SCREEN_SCHEMA:
                together.wait()
                if len(result["images"]) == bad:
                    result["images"].pop()
            return result

    client = Client()
    result = run(client, request(tmp_path))
    assert not result.error, result.error
    stats = manifest(result)["statistics"]
    assert stats["metrics"]["overlapped_screenings"] == 1
    assert result.screened == expected and result.partial_search == bool(bad)
    assert sorted(len(d["attachments"]) for key, d in client.calls if key == "screen") == [8, 12]
    passed = {x["id"] for x in stats["screening"]}
    assert result.examined == 8 and all(x["id"] in passed for x in stats["evaluations"])
    assert [x["id"] for x in stats["screening"]] == [
        x["id"] for x in stats["candidates"] if x["id"] in passed]


def test_cross_batch_equal_thumbnail_reuses_screening_but_keeps_both_originals(tmp_path):
    copies = {}
    ready = Event()

    def load(candidate, directory, network):
        preview, full = preview_loader(candidate, directory, network)
        if candidate.title == "Photo 0":
            copies["preview"] = preview.preview
        if candidate.title == "Photo 12":
            preview.path = preview.preview = copies["preview"]
            ready.set()
        return preview, full

    class Client(Dual):
        def request(self, prompt, schema, cancel, **kwargs):
            if schema is SCREEN_SCHEMA:
                assert ready.wait(5)
            return super().request(prompt, schema, cancel, **kwargs)

    client = Client(outcome="reject")
    req = replace(request(tmp_path), detail_limit=20)
    result = run(client, req, loader=load)
    assert not result.error, result.error
    stats = manifest(result)["statistics"]
    assert stats["metrics"]["cached_screenings"] == 1
    assert stats["metrics"]["newly_screened"] == 19
    assert result.screened == result.examined == 20
    assert [len(d["attachments"]) for key, d in client.calls if key == "screen"] == [12, 7]
    assert [r["title"] for r in stats["evaluations"]] == [f"Photo {i}" for i in range(20)]


def test_cancellation_between_overlapping_screening_batches_stops_both(tmp_path):
    cancel = Event()
    waiting = Event()
    stopped = Event()

    class Client(Dual):
        def request(self, prompt, schema, token, **kwargs):
            if schema is SCREEN_SCHEMA:
                if token is cancel:
                    assert waiting.wait(5)
                    cancel.set()
                else:
                    waiting.set()
                    assert token.wait(5)
                    stopped.set()
                check_cancel(token)
            return super().request(prompt, schema, token, **kwargs)

    client = Client()
    result = run(client, request(tmp_path), cancel=cancel)
    assert stopped.is_set() and result.cancelled and not result.error
    assert not result.examined and not result.assets
