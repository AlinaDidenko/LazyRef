"""Regressions for recall-safe speed and catalogue improvements."""

from dataclasses import replace
import json
from threading import Barrier, Event, get_ident

import pytest

from lazyref.custom_priorities import approved_plan
from lazyref.images import screening_preview
from lazyref.models import Candidate
from lazyref.network import Network
from lazyref.public_photos import COMMONS, OPENVERSE, discover_public_photos
from lazyref.search_cache import SearchCache, task_key
from lazyref.usage import UsageLedger
from lazyref.wide_agent import DISCOVER_SCHEMA, SCREEN_SCHEMA
from lazyref.wide_search import WideSearchPipeline
from test_public_photo_pipeline import catalogues
from test_search_quality import PLAN, rating
from test_wide_search import Agent, candidate_row, full_loader, manifest, photo_bytes, request


def _hq_preview_loader(size_map):
    def load(candidate, directory, network):
        url_size = size_map[candidate.id]
        net = Network(network.cancel)
        net.high_quality_only = network.high_quality_only
        net.verify_sources = network.verify_sources

        def fake_get(url, **kwargs):
            if url == candidate.thumbnail_url and url in url_size:
                return photo_bytes(int(candidate.title.split()[-1]), url_size[url])
            if url == candidate.image_url and url in url_size:
                return photo_bytes(int(candidate.title.split()[-1]), url_size[url])
            return photo_bytes(int(candidate.title.split()[-1]), url_size["default"])

        net.get = fake_get
        try:
            return screening_preview(candidate, directory, net)
        finally:
            net.close()

    return load


def test_low_res_original_skipped_before_screen_and_never_redownloaded(tmp_path):
    class NoThumbAgent(Agent):
        def request(self, prompt, schema, cancel, **kwargs):
            data = super().request(prompt, schema, cancel, **kwargs)
            if schema is DISCOVER_SCHEMA:
                for row in data["candidates"]:
                    row["thumbnail_url"] = ""
            return data

    # Even indices are low-res originals (626x939), odd indices are valid HD (1200x800).
    def preview(candidate, directory, network):
        idx = int(candidate.title.split()[-1])
        size = (626, 939) if idx % 2 == 0 else (1200, 800)
        net = Network(network.cancel)
        net.high_quality_only = network.high_quality_only
        net.verify_sources = network.verify_sources
        net.get = lambda url, **kw: photo_bytes(idx, size)
        try:
            return screening_preview(candidate, directory, net)
        finally:
            net.close()

    client = NoThumbAgent()
    req = replace(request(tmp_path, high_quality_only=True, reuse_cache=False), discovery_limit=20)
    result = WideSearchPipeline(client, full_loader, preview_loader=preview).run(req, Event())
    assert not result.error
    stats = manifest(result)["statistics"]
    assert result.low_resolution_rejected == 10
    assert stats["metrics"]["skipped_low_res_before_screen"] == 10
    assert stats["metrics"]["full_download_attempts"] == 0
    assert stats["screened"] == 10
    assert sum(len(d["attachments"]) for kind, d in client.calls if kind == "screen") == 10
    assert len(result.assets) == 2


def test_small_separate_thumbnail_is_still_screened_and_downloads_full_hd(tmp_path):
    def preview(candidate, directory, network):
        net = Network(network.cancel)
        net.high_quality_only = network.high_quality_only
        net.verify_sources = network.verify_sources
        net.get = lambda url, **kw: photo_bytes(
            int(candidate.title.split()[-1]),
            (400, 300) if url == candidate.thumbnail_url else (1600, 1200),
        )
        try:
            return screening_preview(candidate, directory, net)
        finally:
            net.close()

    def full(candidate, directory, network):
        from lazyref.images import prepare
        return prepare(photo_bytes(int(candidate.title.split()[-1]), (1600, 1200)), candidate, directory, "download")

    client = Agent()
    req = replace(request(tmp_path, high_quality_only=True, reuse_cache=False), discovery_limit=6, detail_limit=8)
    req = replace(req, discovery_limit=20)
    result = WideSearchPipeline(client, full, preview_loader=preview).run(req, Event())
    assert not result.error
    stats = manifest(result)["statistics"]
    assert stats["metrics"]["skipped_low_res_before_screen"] == 0
    assert result.screened == 20 and result.low_resolution_rejected == 0
    assert len(result.assets) == 2
    assert all((a.width, a.height) == (1600, 1200) for a in result.assets)


def test_cached_original_size_skips_low_res_only_in_hq_mode(tmp_path):
    def preview(candidate, directory, network):
        idx = int(candidate.title.split()[-1])
        net = Network(network.cancel)
        net.high_quality_only = network.high_quality_only
        net.verify_sources = network.verify_sources
        net.get = lambda url, **kw: photo_bytes(idx, (626, 939))
        try:
            return screening_preview(candidate, directory, net)
        finally:
            net.close()

    class NoThumbAgent(Agent):
        def request(self, prompt, schema, cancel, **kwargs):
            data = super().request(prompt, schema, cancel, **kwargs)
            if schema is DISCOVER_SCHEMA:
                for row in data["candidates"]:
                    row["thumbnail_url"] = ""
            return data

    # First run with HQ=False populates preview cache including original_size=(626, 939).
    req_off = request(tmp_path, high_quality_only=False, reuse_cache=True)
    first = WideSearchPipeline(NoThumbAgent(), full_loader, preview_loader=preview).run(req_off, Event())
    assert not first.error and first.screened == 20

    # Second run with HQ=True reuses cached original_size and skips screening without re-downloading.
    client_hq = NoThumbAgent()
    req_hq = request(tmp_path, high_quality_only=True, reuse_cache=True)
    second = WideSearchPipeline(client_hq, full_loader, preview_loader=lambda *a: pytest.fail("Should hit cache")).run(
        req_hq, Event())
    assert not second.error
    stats = manifest(second)["statistics"]
    assert stats["metrics"]["skipped_low_res_before_screen"] == 20
    assert stats["screened"] == 0 and stats["metrics"]["newly_screened"] == 0
    assert not second.assets


def test_custom_approved_plan_builds_compact_discovery_queries_without_ignored():
    choices = [
        {"id": "c1", "label": "Чоловік у діловому костюмі", "kind": "subject", "priority": "required",
         "keywords": ["man in suit", "businessman"]},
        {"id": "c2", "label": "сидить зі схрещеними ногами", "kind": "pose", "priority": "required",
         "keywords": ["seated legs crossed"]},
        {"id": "c3", "label": "підборіддя спирається на руку", "kind": "pose", "priority": "required",
         "keywords": ["chin resting on hand"]},
        {"id": "c4", "label": "фронтальний ракурс", "kind": "view", "priority": "required",
         "keywords": ["front view"]},
        {"id": "c5", "label": "біля столика", "kind": "scene", "priority": "preferred",
         "keywords": ["side table"]},
        {"id": "c6", "label": "секретна оголеність", "kind": "detail", "priority": "ignored",
         "keywords": ["ignored_token"]},
    ]
    plan = approved_plan(choices)
    dumped = json.dumps(plan, ensure_ascii=False)
    all_queries = " ".join(plan["queries"] + plan["discovery_queries"])
    assert "side table" not in all_queries and "біля столика" not in all_queries
    assert "ignored_token" not in dumped and "секретна" not in dumped
    assert len(plan["discovery_queries"]) >= 2
    first_words = plan["discovery_queries"][0].split()
    assert len(first_words) <= 5
    # View angle must be preserved in the primary compact catalog query.
    assert "front" in first_words and "view" in first_words and "man" in first_words
    assert any("chin" in q for q in plan["discovery_queries"])


def test_openverse_hq_falls_back_when_wordpress_returns_empty(tmp_path):
    net = Network(Event())
    net.search_trace = []
    seen_params = []

    def lookup(url, *, params, headers):
        if url == COMMONS:
            return {"batchcomplete": True}
        seen_params.append(dict(params))
        if params.get("source") == "wordpress":
            return {"results": []}
        row = catalogues(net, url)["results"][0]
        return {"results": [{**row, "url": "https://open.example.org/hd.jpg", "width": 1600, "height": 1200}]}

    net.json = lookup
    try:
        req = request(tmp_path, public_photo_search=True, high_quality_only=True)
        photos, warnings = discover_public_photos(req, PLAN, {}, net, lambda _: None)
    finally:
        net.close()
    assert not warnings
    assert len(seen_params) == 2
    assert seen_params[0]["source"] == "wordpress" and seen_params[0]["size"] == "large"
    assert "source" not in seen_params[1] and seen_params[1]["size"] == "large"
    assert seen_params[1]["category"] == "photograph"
    assert [c.provider for c in photos] == ["openverse"]


def test_openverse_hq_does_not_fallback_on_rate_limit(tmp_path):
    net = Network(Event())
    net.search_trace = []
    calls = []

    def lookup(url, *, params, headers):
        if url == COMMONS:
            return {"batchcomplete": True}
        calls.append(dict(params))
        net.access.block(url, "ліміт запитів HTTP 429")

    net.json = lookup
    try:
        req = request(tmp_path, public_photo_search=True, high_quality_only=True)
        photos, warnings = discover_public_photos(req, PLAN, {}, net, lambda _: None)
    finally:
        net.close()
    assert not photos and len(calls) == 1 and any("429" in w for w in warnings)


def test_commons_retries_once_on_catalogue_busy_and_compacts_query(tmp_path):
    net = Network(Event())
    net.search_trace = []
    commons_calls = []

    def lookup(url, *, params, headers):
        if url == OPENVERSE:
            return {"results": []}
        commons_calls.append(dict(params))
        if len(commons_calls) == 1:
            return {"error": {"code": "cirrussearch-too-busy-error"}}
        return catalogues(net, url)

    net.json = lookup
    plan = {**PLAN, "discovery_queries": ["man in suit seated front view", "man seated front"]}
    try:
        req = request(tmp_path, public_photo_search=True)
        photos, warnings = discover_public_photos(req, plan, {}, net, lambda _: None)
    finally:
        net.close()
    assert not warnings
    assert len(commons_calls) == 2
    assert commons_calls[0]["gsrsearch"] == "man suit seated front view filetype:bitmap"
    assert [c.provider for c in photos] == ["wikimedia"]


def test_early_preview_assesses_two_ready_hd_keeps_without_double_eval(tmp_path):
    seen_previews = []

    def preview(candidate, directory, network):
        idx = int(candidate.title.split()[-1])
        net = Network(network.cancel)
        net.high_quality_only = network.high_quality_only
        net.verify_sources = network.verify_sources
        net.get = lambda url, **kw: photo_bytes(idx, (1200, 900))
        try:
            return screening_preview(candidate, directory, net)
        finally:
            net.close()

    def show(assets):
        seen_previews.append([a.candidate.id for a in assets])

    class MultiRound(Agent):
        def request(self, prompt, schema, cancel, **kwargs):
            data = super().request(prompt, schema, cancel, **kwargs)
            if schema is DISCOVER_SCHEMA:
                for row in data["candidates"]:
                    row["thumbnail_url"] = ""
            return data

        def assess(self, description, batch, cancel, **kwargs):
            scores = super().assess(description, batch, cancel, **kwargs)
            if self.assess_calls == 1:
                assert self.searches == 2, "Early preview should run after round 2 (24 thumbnails)"
                for a in batch:
                    scores[a.candidate.id] = replace(
                        rating(72, failed=("c3",)),
                        media="unverified", confidence="not_checked", verify_sources=False,
                    )
            else:
                for a in batch:
                    scores[a.candidate.id] = replace(
                        rating(95),
                        media="unverified", confidence="not_checked", verify_sources=False,
                    )
            return scores

    client = MultiRound(batch_size=12)
    req = replace(request(tmp_path, high_quality_only=True, reuse_cache=False, verify_sources=False),
                  discovery_limit=48, detail_limit=10, count=5, search_rounds=4)
    result = WideSearchPipeline(client, full_loader, preview_loader=preview, on_preview=show).run(req, Event())
    assert not result.error
    stats = manifest(result)["statistics"]
    assert client.searches == 4, "Early preview must not stop later search rounds"
    assert stats["metrics"]["early_preview_examined"] == 2
    assert len(seen_previews) >= 2 and len(seen_previews[0]) == 2
    assessed_ids = [cid for kind, ids in client.calls if kind == "assess" for cid in ids]
    assert len(assessed_ids) == len(set(assessed_ids)), "No candidate may be assessed twice"
    assert len(result.assets) == 5 and all(a.assessment.score == 95 for a in result.assets)


def test_overlap_discovery_runs_concurrently_and_merges_trace_and_blocks(tmp_path, monkeypatch):
    owner = get_ident()
    cache_threads = set()
    for name in ("asset", "get", "put_many", "store_asset"):
        original = getattr(SearchCache, name)

        def traced(*args, original=original, **kwargs):
            cache_threads.add(get_ident())
            return original(*args, **kwargs)

        monkeypatch.setattr(SearchCache, name, traced)

    barrier = Barrier(2, timeout=4)
    discover_threads = []
    seen_recent = []
    first_screen_seen = Event()

    class OverlapClient(Agent):
        def spawn_sibling(self):
            return self

        def assess(self, description, batch, cancel, **kwargs):
            ratings = super().assess(description, batch, cancel, **kwargs)
            return {cid: replace(r, media="unverified", confidence="not_checked", verify_sources=False)
                    for cid, r in ratings.items()}

        def request(self, prompt, schema, cancel, **kwargs):
            data = json.loads(prompt.split("Task data: ", 1)[1])
            if schema is DISCOVER_SCHEMA:
                discover_threads.append(get_ident())
                seen_recent.append(list(data["recent_queries"]))
                if len(discover_threads) == 2:
                    barrier.wait()
                    kwargs["trace"].append({"type": "web_search", "action": "search"})
                    return {
                        "image_search_available": True, "queries": ["query 2"], "strategy": "test",
                        "limitation": "",
                        "blocked_sources": [{"url": "https://blocked-in-overlap.example/img.jpg", "reason": "http_403"}],
                        "candidates": [{**candidate_row(i), "thumbnail_url": ""} for i in range(12, 24)],
                    }
                res = super().request(prompt, schema, cancel, **kwargs)
                for row in res["candidates"]:
                    row["thumbnail_url"] = ""
                return res
            if schema is SCREEN_SCHEMA and get_ident() == owner and not first_screen_seen.is_set():
                first_screen_seen.set()
                barrier.wait()
            return super().request(prompt, schema, cancel, **kwargs)

    def preview(candidate, directory, network):
        idx = int(candidate.title.split()[-1])
        net = Network(network.cancel)
        net.high_quality_only = network.high_quality_only
        net.verify_sources = network.verify_sources
        net.get = lambda url, **kw: photo_bytes(idx, (1200, 900))
        try:
            return screening_preview(candidate, directory, net)
        finally:
            net.close()

    client = OverlapClient(batch_size=12)
    req = replace(request(tmp_path, reuse_cache=True, verify_sources=False),
                  discovery_limit=24, detail_limit=8, search_rounds=2)
    result = WideSearchPipeline(client, full_loader, preview_loader=preview).run(req, Event())
    assert not result.error
    stats = manifest(result)["statistics"]
    assert stats["metrics"]["overlapped_discoveries"] == 1
    assert discover_threads[1] != owner
    assert seen_recent[1] == ["query 1"]
    assert "blocked-in-overlap.example" in stats["blocked_hosts"]
    assert cache_threads == {owner}
    assert result.discovered == result.screened == 24
    # UsageLedger concurrent writes must remain valid JSON with no leftover .tmp files.
    assert not list((tmp_path / "_usage").glob("*.tmp"))


def test_usage_ledger_is_thread_safe_and_leaves_no_temp_files(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    ledger = UsageLedger(tmp_path / "usage.json", "search")

    def worker(idx):
        call = ledger.begin("search", "test-model", 0)
        call.observe({"type": "thread.started", "thread_id": f"t-{idx}"})
        call.observe({"type": "turn.started"})
        call.observe({"type": "turn.completed", "usage": {"input_tokens": 100, "output_tokens": 10}})
        call.finish("completed")

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(worker, range(12)))
    snap = ledger.snapshot()
    assert snap["summary"]["calls"] == 12
    assert snap["summary"]["reported_tokens"]["total_tokens"] == 12 * 110
    assert not list(tmp_path.glob("*.tmp"))


def test_round_429_disables_overlap_and_continues_remaining_rounds(tmp_path, monkeypatch):
    import threading
    from lazyref import search_schedule
    # Zero simulated screening time keeps the full 10 s wait deterministic.
    # test_search_pacing covers partial and fully overlapped waits.
    monkeypatch.setattr(search_schedule, "monotonic", lambda: 0.0)
    waits = []
    orig_wait = threading.Event.wait

    def fast_wait(self, timeout=None):
        if timeout and timeout >= 10:
            waits.append(timeout)
            return False
        return orig_wait(self, timeout)

    monkeypatch.setattr(threading.Event, "wait", fast_wait)
    discover_calls = []

    class RateLimitRound2(Agent):
        def spawn_sibling(self):
            return self

        def assess(self, description, batch, cancel, **kwargs):
            ratings = super().assess(description, batch, cancel, **kwargs)
            return {cid: replace(r, media="unverified", confidence="not_checked", verify_sources=False)
                    for cid, r in ratings.items()}

        def request(self, prompt, schema, cancel, **kwargs):
            if schema is DISCOVER_SCHEMA:
                discover_calls.append(len(discover_calls) + 1)
                n = discover_calls[-1]
                kwargs["trace"].append({"type": "web_search", "action": "search"})
                if n == 2:
                    return {
                        "image_search_available": False, "queries": [], "strategy": "",
                        "limitation": "Пошук зображень повернув HTTP 429 для кожного запиту.",
                        "blocked_sources": [], "candidates": [],
                    }
                start = (n - 1) * 12
                return {
                    "image_search_available": True, "queries": [f"query {n}"], "strategy": "test",
                    "limitation": "", "blocked_sources": [],
                    "candidates": [{**candidate_row(i), "thumbnail_url": ""} for i in range(start, start + 12)],
                }
            return super().request(prompt, schema, cancel, **kwargs)

    def preview(candidate, directory, network):
        idx = int(candidate.title.split()[-1])
        net = Network(network.cancel)
        net.high_quality_only = network.high_quality_only
        net.verify_sources = network.verify_sources
        net.get = lambda url, **kw: photo_bytes(idx, (1200, 900))
        try:
            return screening_preview(candidate, directory, net)
        finally:
            net.close()

    req = replace(request(tmp_path, reuse_cache=False, verify_sources=False),
                  discovery_limit=48, detail_limit=8, search_rounds=4)
    result = WideSearchPipeline(RateLimitRound2(batch_size=12), full_loader, preview_loader=preview).run(req, Event())
    assert not result.error
    assert not result.partial_search
    assert discover_calls == [1, 2, 3, 4]
    assert waits == [10]
    stats = manifest(result)["statistics"]
    assert stats["metrics"]["rate_limit_retries"] == 1
    assert stats["metrics"]["overlapped_discoveries"] == 0
    assert any("HTTP 429" in w for w in result.warnings)
    assert result.discovered == 36


def test_overlap_skipped_for_tiny_screening_batch(tmp_path):
    spawn_calls = []

    class TinyRounds(Agent):
        def spawn_sibling(self):
            spawn_calls.append(1)
            return self

        def assess(self, description, batch, cancel, **kwargs):
            ratings = super().assess(description, batch, cancel, **kwargs)
            return {cid: replace(r, media="unverified", confidence="not_checked", verify_sources=False)
                    for cid, r in ratings.items()}

        def request(self, prompt, schema, cancel, **kwargs):
            if schema is DISCOVER_SCHEMA:
                n = self.searches + 1
                self.searches = n
                kwargs["trace"].append({"type": "web_search", "action": "search"})
                start = (n - 1) * 2
                return {
                    "image_search_available": True, "queries": [f"q {n}"], "strategy": "test",
                    "limitation": "", "blocked_sources": [],
                    "candidates": [{**candidate_row(i), "thumbnail_url": ""} for i in range(start, start + 2)],
                }
            return super().request(prompt, schema, cancel, **kwargs)

    def preview(candidate, directory, network):
        idx = int(candidate.title.split()[-1])
        net = Network(network.cancel)
        net.high_quality_only = network.high_quality_only
        net.verify_sources = network.verify_sources
        net.get = lambda url, **kw: photo_bytes(idx, (1200, 900))
        try:
            return screening_preview(candidate, directory, net)
        finally:
            net.close()

    client = TinyRounds(batch_size=2)
    req = replace(request(tmp_path, reuse_cache=False, verify_sources=False),
                  discovery_limit=20, detail_limit=8, search_rounds=2)
    result = WideSearchPipeline(client, full_loader, preview_loader=preview).run(req, Event())
    assert not result.error
    stats = manifest(result)["statistics"]
    assert not spawn_calls
    assert stats["metrics"]["overlapped_discoveries"] == 0
    assert sum(1 for kind, _ in client.calls if kind == "screen") == 1
    assert result.screened == 4


def test_openverse_short_query_strips_view_words_on_zero_hits(tmp_path):
    net = Network(Event())
    net.search_trace = []
    seen = []

    def lookup(url, *, params, headers):
        if url == COMMONS:
            return {"batchcomplete": True}
        seen.append(dict(params))
        if params["q"] == "woman shouting":
            row = catalogues(net, url)["results"][0]
            return {"results": [{**row, "url": "https://open.example.org/shouting.jpg",
                                 "width": 1800, "height": 1200, "category": "photograph"}]}
        return {"results": []}

    net.json = lookup
    plan = {**PLAN, "discovery_queries": ["woman side profile shouting", "woman pointing finger side profile"]}
    try:
        req = request(tmp_path, public_photo_search=True, high_quality_only=True)
        photos, warnings = discover_public_photos(req, plan, {}, net, lambda _: None)
    finally:
        net.close()
    assert not warnings
    assert [p["q"] for p in seen] == [
        "woman side profile shouting",
        "woman side profile shouting",
        "woman pointing finger side profile",
        "woman shouting",
    ]
    assert seen[-1]["category"] == "photograph" and seen[-1]["size"] == "large"
    assert [c.provider for c in photos] == ["openverse"]
