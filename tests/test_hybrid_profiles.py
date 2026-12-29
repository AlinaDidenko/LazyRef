"""Regression checks for the two Hybrid choices, without real photos or network."""
from dataclasses import replace
import json
from threading import Event

import pytest

from lazyref.custom_priorities import approved_plan
from lazyref.hybrid_policy import early_slots, flush_early
from lazyref.review_identity import context_key
from lazyref.review_session import ReviewSession
from lazyref.retry_analysis import retry_review
from lazyref.search_cache import task_key
from lazyref.settings import normalize_settings
from lazyref.wide_agent import DISCOVER_SCHEMA, SCREEN_SCHEMA
from test_custom_priorities import CustomAgent, choices
from test_wide_search import manifest, photo_bytes, request, run


def test_separate_assessment_and_thumbnail_caches(tmp_path):
    req = request(tmp_path, search_schedule="classic", search_profile="custom",
                  custom_criteria=choices(), model="local")
    req.validate()
    other = replace(req, search_schedule="pipeline")
    plan = approved_plan(req.custom_criteria)
    assert req.execution_mode == other.execution_mode == "pipeline"
    assert task_key(req) != task_key(other)
    assert context_key(req, plan, None) != context_key(other, plan, None)
    # A legacy search does not use either wide-search scheduling policy.
    assert not replace(req, search_strategy="legacy").classic_assessment
    saved, invalid = normalize_settings({"search_schedule": "classic"}, tmp_path)
    assert saved["search_schedule"] == "classic" and not invalid


@pytest.mark.parametrize("mode,first", [("classic", 8), ("pipeline", 5)])
def test_early_review_respects_selected_threshold(tmp_path, mode, first):
    req = replace(request(tmp_path), search_schedule=mode, search_rounds=6,
                  detail_limit=40, verify_sources=False)
    m = dict(early_batches=0, early_preview_examined=0, newly_examined=0)
    assert not flush_early(req, m, 0, first - 1, 2, 0)
    assert flush_early(req, m, 0, first, 2, 0)
    assert not early_slots(req, m, first - 1, True)
    assert early_slots(req, m, first, True) == 3
    m.update(early_batches=1, last_early_screened=first, newly_examined=3, early_preview_examined=3)
    assert not early_slots(req, m, 2 * first - 1, True)
    assert early_slots(req, m, 2 * first, True) == 3
    assert not early_slots(replace(req, detail_limit=8), m, 100, True)


class Recorded(CustomAgent):
    def __init__(self, mode, **kwargs):
        super().__init__(**kwargs)
        self.classic = mode == "classic"
        self.checked = []

    def request(self, prompt, schema, cancel, **kw):
        if schema is DISCOVER_SCHEMA:
            assert not kw.get("images")
            assert ("Use four varied compact image queries." in prompt) != self.classic
        if schema is SCREEN_SCHEMA:
            data = json.loads(prompt.split("Task data: ")[1])
            rows = data["attachments"]
            start = 1 if self.classic else 2
            assert [r["position"] for r in rows] == list(range(start, start + len(rows)))
            assert len(kw["images"]) == len(rows) + start - 1
            assert ("Attachments are ONLY candidates" in prompt) == self.classic
        return super().request(prompt, schema, cancel, **kw)

    def assess(self, description, batch, cancel, **kw):
        assert kw.get("classic", False) is self.classic
        assert kw["reference_mode"] == "visual" and kw["reference_image"].is_file()
        self.checked.extend(a.candidate.id for a in batch)
        return super().assess(description, batch, cancel, **kw)


def guided(tmp_path, mode, cache):
    guide = tmp_path / "guide.jpg"
    guide.write_bytes(photo_bytes(42))
    return request(tmp_path, search_profile="custom", search_schedule=mode, verify_sources=False,
                   custom_criteria=choices(), reference_mode="visual", reference_image=guide,
                   reuse_cache=cache, model="local")


@pytest.mark.parametrize("mode", ["classic", "pipeline"])
def test_mode_saved_in_export_and_reused_on_interrupted_detail(tmp_path, mode):
    req = guided(tmp_path, mode, False)
    first = run(req, Recorded(mode, batch_size=8, fail_assess=2))
    assert first.pending_review > 0 and first.error == "Test timeout"
    session = ReviewSession.load_metadata(first.retry_path)
    assert session.request().search_schedule == mode
    client = Recorded(mode)
    finished = retry_review(first.retry_path, Event(), client=client)
    assert not finished.error and client.checked and not client.searches
    assert manifest(finished)["search_schedule"] == mode
    assert finished.assets


def test_switching_modes_does_not_relabel_an_old_assessment(tmp_path):
    for mode, cached in [("pipeline", False), ("classic", False), ("pipeline", True), ("classic", True)]:
        client = Recorded(mode, batch_size=8)
        result = run(guided(tmp_path, mode, True), client)
        assert not result.error and len(result.assets) == 2
        assert manifest(result)["search_schedule"] == mode
        assert bool(client.checked) is not cached
        assert bool(result.reused_assessments) is cached
