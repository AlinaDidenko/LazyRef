"""Cross-version regressions. Use real local files and synthetic model responses."""
from copy import copy
from dataclasses import replace
import json
from threading import Event

import pytest

from lazyref.hybrid_policy import early_slots, strong_selection
from lazyref.wide_agent import DISCOVER_SCHEMA
from lazyref.wide_search import WideSearchPipeline
from test_search_quality import PLAN, rating
from test_wide_search import Agent, full_loader, manifest, preview_loader, request


class HybridAgent(Agent):
    """Deterministic independent clients. Use query history to number web rounds."""

    def __init__(self, *, sparse=False, weak=False, fail_first=False):
        super().__init__(batch_size=12)
        self.sparse, self.weak, self.fail_first = sparse, weak, fail_first
        self.assessed = []
        self.feedback = []
        self.wait_for_detail = Event()

    def fork_for_search(self):
        return copy(self)

    def request(self, prompt, schema, cancel, **kw):
        if schema is DISCOVER_SCHEMA:
            task = json.loads(prompt.split("Task data: ")[1])
            n = len(task["recent_queries"])
            self.searches = n
            self.feedback.append(task["missing"])
            if n == 1 and not self.sparse:
                assert self.wait_for_detail.wait(6)
        answer = super().request(prompt, schema, cancel, **kw)
        if schema is DISCOVER_SCHEMA:
            if self.sparse and n in (1, 2):
                answer["candidates"] = []
            for index, row in enumerate(answer["candidates"]):
                row.update(page_url=f"https://source{index % 3}.example.org/real-photo-{n}-{index}")
        return answer

    def assess(self, description, batch, cancel, **kw):
        self.wait_for_detail.set()
        if self.fail_first and not self.assessed:
            raise TimeoutError("early rating failed")
        self.assessed.extend(a.candidate.id for a in batch)
        r = rating(72, uncertain=("c2",)) if self.weak else rating(94)
        return {a.candidate.id: replace(r, media="unverified", confidence="not_checked",
                                      verify_sources=False) for a in batch}


def run_case(tmp_path, client, **params):
    req = replace(request(tmp_path, reuse_cache=False, verify_sources=False),
                  **dict(dict(count=3, search_rounds=6, discovery_limit=120, detail_limit=24), **params))
    seen = []
    result = WideSearchPipeline(client, full_loader, preview_loader=preview_loader,
        on_preview=lambda assets: seen.append([a.candidate.id for a in assets])).run(req, Event())
    return result, manifest(result)["statistics"], seen


def test_strong_diverse_selection_stops_only_after_enough_rounds(tmp_path):
    client = HybridAgent()
    result, stats, seen = run_case(tmp_path, client)
    assert not result.error and not result.partial_search
    assert len(stats["rounds"]) == 4 and stats["metrics"]["adaptive_stop"]
    assert stats["metrics"]["early_preview_examined"] == 3 and len(seen[0]) == 3
    assert result.screened == result.discovered == 48
    assert result.examined == len(client.assessed) == len(set(client.assessed))
    assert 8 <= result.examined <= 24 and len(result.assets) == 3
    assert stats["metrics"]["first_result_seconds"] <= stats["metrics"]["collection_seconds"]


def test_uncertain_checks_drive_later_queries_and_preserve_budget(tmp_path):
    client = HybridAgent(weak=True)
    result, stats, _ = run_case(tmp_path, client)
    assert not result.error and not result.partial_search
    assert len(stats["rounds"]) == 6 and not stats["metrics"]["adaptive_stop"]
    assert any("Сидить" in labels for labels in client.feedback[2:])
    assert result.examined == len(set(client.assessed)) == len(client.assessed) == 24
    assert all(not a.is_close for a in result.assets)


def test_failed_early_rating_is_recoverable_not_a_skipped_thumbnail(tmp_path):
    client = HybridAgent(fail_first=True)
    result, stats, _ = run_case(tmp_path, client)
    assert "early rating failed" in result.error and result.pending_review == 3
    assert result.examined == 0 and not result.assets
    assert stats["stop_reason"] == "error" and not result.partial_search


def test_dry_spell_does_not_spend_unbounded_queries(tmp_path):
    client = HybridAgent(sparse=True, weak=True)
    result, stats, _ = run_case(tmp_path, client)
    assert not result.error and stats["metrics"]["breadth_recovery"] == 1
    assert [r["new_candidates"] for r in stats["rounds"]] == [12, 0, 0, 12, 12, 12]
    assert len(client.feedback) == 6 and result.examined <= 24


def test_quality_requires_independent_sources_and_distinct_files(tmp_path):
    from lazyref.images import DuplicateIndex
    from lazyref.models import Candidate
    from lazyref.network import Network
    req = request(tmp_path)
    assert early_slots(req, {"early_preview_examined": 0, "newly_examined": 0}, 24, True) == 0
    net = Network(Event())
    try:
        assets = [preview_loader(Candidate(str(i), f"photo {i}", source="one.example"), tmp_path, net)[1]
                  for i in range(2)]
        sigs = {a.candidate.id: DuplicateIndex.describe(a.path) for a in assets}
        for a in assets:
            a.assessment = rating(98)
        assert not strong_selection(req, PLAN, assets, sigs)
        assets[1].candidate.source = "another.example"
        assert strong_selection(req, PLAN, assets, sigs)
        assert not strong_selection(req, PLAN, assets, {"0": sigs["0"], "1": sigs["0"]})
        assets[1].assessment = rating(100, uncertain=("c1",))
        assert not strong_selection(req, PLAN, assets, sigs)
    finally:
        net.close()
