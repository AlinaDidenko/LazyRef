"""Web rate limits: invented results, simulated time, no real requests or pauses."""

from copy import copy
from dataclasses import replace
from threading import Barrier, Event

import pytest

from lazyref import search_schedule
from lazyref.codex import InvalidModelResponse
from lazyref.models import Cancelled
from lazyref.model_concurrency import ModelPair
from lazyref.network import Network
from lazyref.search_pacing import DiscoveryPacing, reported_limit
from lazyref.wide_agent import DISCOVER_SCHEMA, discover_wide
from test_search_quality import PLAN
from test_wide_search import Agent, candidate_row, manifest, request, run


@pytest.mark.parametrize("line", [
    "Після тимчасового обмеження 429 знайдені фото.",
    "Три запити отримали HTTP 429, решта спрацювали.",
    "Пошук зображень недоступний. HTTP/2 429: Too Many Requests.",
    "HTTPError 429", "HTTP:429", "status: 429", "429", "429 Too Many Requests",
    "Два пошуки повернули 429", "rate-limit exceeded", "Rate limited.",
    "rate_limit_exceeded", "No images found. Image search returned HTTP 429.",
    "На сайті прикладу 403. Запит повернув HTTP 429.",
])
def test_positive_signals(line):
    assert reported_limit(line)


@pytest.mark.parametrize("line", [
    "429 фотографій", "Розмір 640×429", "всього 429", "код 4291",
    "без HTTP 429", "Більше не було HTTP 429", "HTTP 429 не було",
    "No HTTP 429", "No more rate limits", "Not rate limited.",
    "HTTP 403", "https://img.example.com/429", "example.com: HTTP 429",
    "Окреме джерело повернуло HTTP 429.", "model quota", None, {}, 429,
])
def test_ignored_signals(line):
    assert not reported_limit(line)


class Stop:
    def __init__(self):
        self.waits, self.stop = [], False

    def wait(self, delay):
        self.waits.append(delay)
        return self.stop

    def is_set(self):
        return self.stop


def controller():
    now, notices, token = [0.0], [], Stop()
    obj = DiscoveryPacing(dict(rate_limit_retries=0), token, notices.append, clock=lambda: now[0])
    return obj, now, token, notices


def observe(pacing, number, text=""):
    pacing.begin()
    report = {"limitation": text}
    pacing.observe(number, report)
    pacing.end(True)
    return report


def test_isolated_signal_no_sleep_and_old_signals_expire():
    pacing, _, stop, _ = controller()
    assert observe(pacing, 1, "HTTP 429, потім HTTP 429")["web_429"] == "partial"
    assert pacing.metrics["web_429_partial_rounds"] == 1
    assert not pacing.guarded and pacing.metrics["web_429_state"] == "watch"
    assert not pacing.allow_pair(2) and pacing.allow_pair(12)
    observe(pacing, 2)
    assert pacing.allow_pair(0)
    observe(pacing, 3)
    observe(pacing, 4, "HTTP 429")
    assert not pacing.guarded and not stop.waits


@pytest.mark.parametrize("gap", [1, 2])
def test_repeated_signals_require_two_independent_clean_rounds(gap):
    pacing, _, token, _ = controller()
    observe(pacing, 1, "HTTP 429")
    if gap == 2:
        observe(pacing, 2)
    pacing.begin()
    pacing.observe(1 + gap, {"limitation": "HTTP 429"})
    pacing.observe(2 + gap, {"limitation": ""})  # sibling was already running
    pacing.end(True)
    assert pacing.guarded and not pacing.allow_pair(120)
    observe(pacing, 3 + gap)
    assert pacing.metrics["web_429_state"] == "recovering" and not pacing.allow_pair(120)
    observe(pacing, 4 + gap, "HTTP 429")
    observe(pacing, 5 + gap)
    assert pacing.guarded and not token.waits
    observe(pacing, 6 + gap)
    assert not pacing.guarded and pacing.allow_pair(0)
    assert pacing.metrics["web_429_recoveries"] == 1
    assert pacing.metrics["web_429_guarded_rounds"] == 4


def test_blocked_round_uses_time_since_completion_and_existing_work():
    pacing, now, token, _ = controller()
    err = InvalidModelResponse("HTTP 429")
    report, warnings = {}, []
    pacing.begin()
    now[0] = 4
    assert pacing.observe(1, report, err) and report["web_429"] == "blocked"
    assert pacing.pause(err, 1, 6, 0, warnings, lambda: now.__setitem__(0, 7.3))
    assert token.waits == [3]
    assert pacing.metrics["web_429_work_seconds"] == 7
    pacing.begin()
    now[0] = 50
    assert pacing.observe(2, {}, err)
    assert pacing.pause(err, 2, 6, 15, warnings, lambda: pytest.fail("No time left"))
    assert token.waits == [3] and len(warnings) == 2
    assert pacing.metrics["web_429_work_seconds"] == 37
    assert pacing.metrics["web_429_wait_seconds"] == 3
    pacing.begin()
    assert pacing.observe(3, {}, err)
    assert not pacing.pause(err, 3, 6, 50, warnings, None)
    assert pacing.metrics["rate_limit_retries"] == 2
    assert pacing.metrics["web_429_blocked_rounds"] == 3


def test_no_retry_after_retry_after_last_round_or_operational_failure():
    for error, number in [(InvalidModelResponse("HTTP 429 Retry-After: 60"), 1),
                          (InvalidModelResponse("HTTP 429"), 6),
                          (TimeoutError("HTTP 429"), 1), (RuntimeError("rate limit"), 1)]:
        pacing, _, token, _ = controller()
        pacing.begin()
        pacing.observe(number, {}, error)
        assert not pacing.pause(error, number, 6, 0, [], None)
        assert not token.waits


def test_cancel_before_or_during_pause():
    for early in (True, False):
        pacing, _, token, _ = controller()
        token.stop = early
        err = InvalidModelResponse("HTTP 429")
        pacing.begin()
        pacing.observe(1, {}, err)
        with pytest.raises(Cancelled):
            pacing.pause(err, 1, 6, 0, [], lambda: setattr(token, "stop", True))
        assert not token.waits


@pytest.mark.parametrize("hard,remaining", [(True, 4), (False, 6)])
def test_end_of_search_keeps_valid_photos(tmp_path, hard, remaining):
    class Service(Agent):
        def request(self, prompt, schema, cancel, **kw):
            data = super().request(prompt, schema, cancel, **kw)
            if schema is DISCOVER_SCHEMA and self.searches == 3:
                data.update(image_search_available=not hard,
                            limitation="HTTP 429" if hard else "HTTP 429 Retry-After: 180")
            return data
    req = replace(request(tmp_path, reuse_cache=False), search_rounds=3 if hard else 5,
                  search_schedule="sequential")
    agent = Service(batch_size=2)
    result = run(req, agent)
    assert not result.error and result.partial_search and result.assets
    assert agent.searches == 3 and result.discovered == result.screened == remaining
    stats = manifest(result)["statistics"]
    trace = stats["retrieval"][-1]
    assert trace["round"] == 3 and trace["web_429"] == ("blocked" if hard else "partial")
    assert "429" in trace["limitation"] and stats["metrics"]["rate_limit_retries"] == 0


def test_paired_search_recovers_and_keeps_all_candidates(tmp_path):
    # First two signals -> no pairs. After two healthy rounds the user-selected
    # paired mode can start a pair again. Both calls see the same history.
    stop, pool, queries, seen, checked = Event(), {}, [], [], []
    net = Network(stop)
    net.search_trace = []
    barrier = Barrier(2, timeout=5)
    req = replace(request(tmp_path), discovery_limit=200, search_rounds=7, search_schedule="paired")
    metrics = dict(early_batches=0, rate_limit_retries=0, breadth_recovery=0, paired_rounds=0,
                   overlapped_searches=0, overlapped_discoveries=0, adaptive_pair=False)

    class Client(Agent):
        wait_changed = usage_ledger = None

        def fork_for_search(self):
            return copy(self)

        def request(self, prompt, schema, cancel, **kwargs):
            assert schema is DISCOVER_SCHEMA
            n = len(queries) + 1
            if n == 5:
                n += int(prompt.startswith("Use different real-life"))
                barrier.wait()
            seen.append(n)
            kwargs["trace"].append({"action": "search"})
            return {"image_search_available": True, "queries": [f"q{n}"], "candidates": [candidate_row(n)],
                    "strategy": "", "limitation": "HTTP 429" if n in (1, 2) else "", "blocked_sources": []}

    def commit(n, found, report):
        queries.extend(report["queries"])
        pool.update((c.id, c) for c in found)

    client = Client()
    try:
        with ModelPair(client, stop, lambda *_: None, "paired") as jobs:
            search_schedule.collect_rounds(client, req, PLAN, pool, queries, [], net, jobs, metrics,
                discover=discover_wide, commit=commit, flush_previews=lambda: None,
                screen_candidates=lambda rows, **kw: checked.extend(c.title for c in rows),
                progress=lambda *_: None, quality_ready=lambda: False, warnings=[])
    finally:
        net.close()
    assert sorted(seen) == list(range(1, 8))
    assert queries == [f"q{n}" for n in range(1, 8)]
    assert checked == [f"Photo {n}" for n in range(1, 8)]
    assert metrics["web_429_partial_rounds"] == metrics["web_429_guarded_rounds"] == 2
    assert metrics["web_429_recoveries"] == 1 and metrics["paired_rounds"] == 2
    assert metrics["web_429_pair_deferrals"] == 3
