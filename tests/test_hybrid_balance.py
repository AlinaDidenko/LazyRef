"""Synthetic scheduling and shortlist tests, with no external calls or real delays."""

from copy import copy
from dataclasses import replace
import json
from threading import Barrier, Event

import pytest

from lazyref import search_schedule
from lazyref.hybrid_policy import defer_uncertain_tail
from lazyref.model_concurrency import ModelPair
from lazyref.models import Candidate
from lazyref.network import Network
from lazyref.wide_agent import DISCOVER_SCHEMA, discover_wide
from test_search_quality import PLAN, rating
from test_wide_search import Agent, candidate_row, preview_loader, request


@pytest.mark.parametrize("delay,schedule,capacity,strong,expect", [
    (60, "pipeline", 200, False, True),
    (60, "classic", 200, False, False),
    (20, "pipeline", 200, False, False),
    (75, "sequential", 200, False, False),
    (60, "pipeline", 80, False, False),
    (60, "pipeline", 200, True, False),
])
def test_one_slow_middle_pair_uses_complementary_lenses_and_keeps_launch_order(
        monkeypatch, tmp_path, delay, schedule, capacity, strong, expect):
    clock = [0]
    monkeypatch.setattr(search_schedule, "monotonic", lambda: clock[0])
    rendezvous = Barrier(2, timeout=5)
    req = replace(request(tmp_path), search_rounds=6, discovery_limit=capacity, search_schedule=schedule)
    stop, collected, queries, checked, prompts = Event(), {}, [], [], {}
    network = Network(stop)
    network.search_trace = []
    metrics = dict(early_batches=0, rate_limit_retries=0, breadth_recovery=0, paired_rounds=0,
                   overlapped_searches=0, overlapped_discoveries=0, adaptive_pair=False)

    class Client(Agent):
        wait_changed = usage_ledger = None

        def fork_for_search(self):
            return copy(self)

        def request(self, prompt, schema, cancel, **kw):
            assert schema is DISCOVER_SCHEMA
            task = json.loads(prompt.split("Task data: ")[1])
            n = len(task["recent_queries"]) + 1
            if expect and n == 3:
                # The foreground and worker have the same committed history.
                n = 3 if "international photography" in task["angle_if_applicable"] else 4
                rendezvous.wait()
            assert n not in prompts
            prompts[n] = task
            kw["trace"].append({"type": "web_search", "action": "search"})
            return {"image_search_available": True, "queries": [f"q{n}"], "strategy": "test",
                    "limitation": "", "blocked_sources": [],
                    "candidates": [candidate_row(10*n+i) for i in range(5)]}

    def commit(number, found, result):
        assert result["queries"] == [f"q{number}"]
        queries.extend(result["queries"])
        collected.update({c.id: c for c in found})
        clock[0] += delay

    def screen(batch, **kw):
        checked.extend(c.id for c in batch)

    client = Client()
    try:
        with ModelPair(client, stop, lambda _: None, req.execution_mode) as jobs:
            search_schedule.collect_rounds(client, req, PLAN, collected, queries, [], network, jobs, metrics,
                discover=discover_wide, screen_candidates=screen, flush_previews=lambda: None,
                commit=commit, progress=lambda _: None, quality_ready=lambda: strong, warnings=[])
    finally:
        network.close()
    assert metrics["adaptive_pair"] is expect
    assert metrics["paired_rounds"] == (2 if expect else 0)
    assert queries == [f"q{i}" for i in range(1, 7)]
    assert len(checked) == 30 and checked == list(collected)
    if schedule == "classic":
        assert all("angle_if_applicable" not in p for p in prompts.values())
    else:
        assert len({prompts[n]["angle_if_applicable"] for n in range(2, 7)}) == 5
    assert all(prompts[n]["criteria"] == prompts[1]["criteria"] for n in range(2, 7))
    assert prompts[6]["already_collected"] == 25


def test_tail_requires_full_useful_set_and_keeps_priority_or_untested_uncertainty(tmp_path):
    req = replace(request(tmp_path), search_rounds=6, search_schedule="pipeline", count=3, detail_limit=30, enhanced_dedup=True)
    remaining = [Candidate("last", "photo 99")]
    screening = {k: {"decision": "uncertain", "priority": 69} for k in ("0", "1", "last")}
    evaluations = [{"id": str(i)} for i in range(10)]
    net = Network(Event())
    try:
        batch = [preview_loader(Candidate(str(i), f"photo {i}", source=f"{i}.example.org"), tmp_path, net)[1] for i in range(3)]
        for asset in batch:
            asset.assessment = rating()
        def allowed(r=req, selected=batch, scores=screening, checked=evaluations):
            return defer_uncertain_tail(r, selected, scores, checked, remaining)
        assert allowed()
        assert not allowed(r=replace(req, enhanced_dedup=False))
        assert not allowed(selected=batch[:2])
        assert not allowed(checked=evaluations[:9])
        assert not allowed(r=replace(req, search_schedule="sequential"))
        assert not allowed(r=replace(req, search_schedule="classic"))
        assert not allowed(scores={**screening, "0": {"decision": "keep"}})
        assert not allowed(scores={**screening, "last": {"decision": "keep", "priority": 30}})
        assert not allowed(scores={**screening, "last": {"decision": "uncertain", "priority": 70}})
        for asset in batch:
            asset.candidate.source = "same.example.org"
        assert not allowed()
        batch[2].candidate.source = "other.example.org"
        batch[2].assessment = rating(70, failed=("c3",))
        assert not allowed()
    finally:
        net.close()


@pytest.mark.parametrize("schedule,expected", [("pipeline", 16), ("sequential", 20)])
def test_detail_tail_only_skips_weak_final_wave_and_preserves_every_screening(tmp_path, schedule, expected):
    from lazyref.wide_agent import SCREEN_SCHEMA
    from test_wide_search import manifest, run

    class Mixed(Agent):
        seen = 0

        def request(self, prompt, schema, cancel, **kw):
            answer = super().request(prompt, schema, cancel, **kw)
            if schema is DISCOVER_SCHEMA:
                for i, row in enumerate(answer["candidates"]):
                    row["page_url"] = f"https://source{i % 3}.example.org/photo/{i}"
            if schema is SCREEN_SCHEMA:
                for row in answer["images"]:
                    self.seen += 1
                    if self.seen > 10:
                        row.update(decision="uncertain", priority=44)
            return answer

        def assess(self, description, batch, cancel, **kw):
            return {a.candidate.id: rating(90 if a.candidate.title in {"Photo 0", "Photo 1"} else 70)
                    for a in batch}

    req = replace(request(tmp_path, reuse_cache=False), count=5, enhanced_dedup=True, search_schedule=schedule,
                  search_rounds=1, detail_limit=20)
    result = run(req, Mixed())
    assert not result.error and not result.partial_search
    stats = manifest(result)["statistics"]
    assert result.examined == expected
    assert len(result.assets) == 5
    assert result.discovered == result.screened == len(stats["screening"]) == 20
    assert stats["metrics"]["deferred_uncertain"] == 20-expected
    if schedule == "pipeline":
        assert stats["stop_reason"] == "quality_plateau"
        assessed = {e["id"] for e in stats["evaluations"]}
        assert all(s["decision"] == "uncertain" for s in stats["screening"] if s["id"] not in assessed)
