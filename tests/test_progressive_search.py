"""Deterministic offline checks for overlapping downloads and early results."""

from dataclasses import replace
from threading import Event, get_ident

import pytest

from lazyref.download_budget import request_budget
from lazyref.images import download, screening_preview
from lazyref.models import Candidate, Cancelled, check_cancel
from lazyref.network import Network
from lazyref.pipeline import SearchPipeline
from lazyref.search_cache import SearchCache
from lazyref.wide_agent import SCREEN_SCHEMA
from lazyref.wide_search import WideSearchPipeline, PREVIEW_BATCH_SIZE
from test_search_quality import rating
from test_wide_search import Agent, full_loader, manifest, photo_bytes, preview_loader, request


@pytest.mark.parametrize("cached", [False, True])
def test_one_batch_overlaps_screening_in_order_without_cross_thread_cache(tmp_path, monkeypatch, cached):
    owner = get_ident()
    started, screening, downloaded = Event(), Event(), Event()
    loads, screened, workers, cache_threads = [], [], set(), set()
    for name in ("asset", "get", "put_many", "store_asset"):
        original = getattr(SearchCache, name)

        def traced(*args, original=original, **kwargs):
            cache_threads.add(get_ident())
            return original(*args, **kwargs)
        monkeypatch.setattr(SearchCache, name, traced)

    def load(candidate, directory, network):
        number = int(candidate.title.split()[-1])
        loads.append(candidate.id)
        if number == PREVIEW_BATCH_SIZE:
            started.set()
            assert screening.wait(4), "The next batch blocked the start of screening"
        if get_ident() != owner:
            workers.add(get_ident())
        pair = preview_loader(candidate, directory, network)
        if number == 2 * PREVIEW_BATCH_SIZE - 1:
            downloaded.set()
        return pair

    class Overlap(Agent):
        def request(self, prompt, schema, cancel, **kwargs):
            response = super().request(prompt, schema, cancel, **kwargs)
            assert get_ident() == owner
            if schema is SCREEN_SCHEMA:
                if not screened:
                    screening.set()
                    assert started.wait(4) and downloaded.wait(4)
                    assert len(loads) == 2 * PREVIEW_BATCH_SIZE
                screened.append([r["id"] for r in response["images"]])
            return response

    req = replace(request(tmp_path, reuse_cache=cached), discovery_limit=40)
    result = WideSearchPipeline(Overlap(), full_loader, preview_loader=load).run(req, Event())
    assert not result.error, result.error
    assert len(workers) == 1 and cache_threads == {owner}
    assert [len(batch) for batch in screened] == [12, 12, 12, 4]
    assert [key for batch in screened for key in batch] == loads
    assert len(set(loads)) == result.screened == 40
    assert manifest(result)["statistics"]["metrics"]["preview_downloads"] == 40
    if cached:
        assert (tmp_path / "_search_cache").is_dir()
    else:
        assert not (tmp_path / "_search_cache").exists()


@pytest.mark.parametrize("user_cancel", [True, False])
def test_stop_prefetch_on_cancel_or_model_timeout_and_drain_before_review(tmp_path, user_cancel):
    waiting, stopped = Event(), Event()
    cancel = Event()
    calls = []

    def load(candidate, directory, network):
        n = int(candidate.title.split()[-1])
        calls.append(n)
        if n == 24:
            with request_budget(network) as budget:
                waiting.set()
                try:
                    for _ in range(500):
                        check_cancel(network.cancel)
                        budget.check_direct()
                        stopped.wait(.01)
                    raise AssertionError("The speculative download was left running")
                except Cancelled:
                    stopped.set()
                    raise
        return preview_loader(candidate, directory, network)

    class Stop(Agent):
        def request(self, prompt, schema, cancel, **kwargs):
            data = super().request(prompt, schema, cancel, **kwargs)
            if schema is SCREEN_SCHEMA and sum(k == "screen" for k, _ in self.calls) == 2:
                assert waiting.wait(4)
                if user_cancel:
                    cancel.set()
                raise TimeoutError("screening interrupted")
            return data

        def assess(self, *args, **kwargs):
            assert stopped.is_set()
            return super().assess(*args, **kwargs)

    req = replace(request(tmp_path, reuse_cache=False), discovery_limit=40)
    result = WideSearchPipeline(Stop(), full_loader, preview_loader=load).run(req, cancel)
    assert not result.error, result.error
    assert stopped.is_set() and calls == list(range(25))
    assert cancel.is_set() == result.cancelled == user_cancel
    if user_cancel:
        assert not result.assets and not result.examined
    else:
        assert result.partial_search and result.screened == 12 and len(result.assets) == 2


def test_prefetched_timeout_only_skips_its_candidate(tmp_path):
    def load(candidate, directory, network):
        if candidate.title == "Photo 13":
            raise TimeoutError("slow thumbnail")
        return preview_loader(candidate, directory, network)

    result = WideSearchPipeline(Agent(), full_loader, preview_loader=load).run(request(tmp_path), Event())
    assert not result.error and not result.partial_search and result.screened == 19
    assert len(result.assets) == 2


@pytest.mark.parametrize("size,hd,keep", [
    ((1199, 800), True, False), ((799, 1200), True, False),
    ((800, 1200), True, True), ((1200, 800), True, True), ((900, 600), False, True),
])
def test_no_wasted_full_writes_but_keep_same_screen_and_retry(tmp_path, size, hd, keep):
    candidate = Candidate("img", "Sample", image_url="https://example.org/c.jpg")
    data = photo_bytes(1, size)
    network = Network(Event())
    network.get = lambda *args, **kwargs: data
    other = tmp_path / "comparison"
    other.mkdir()
    try:
        baseline, _ = screening_preview(candidate, other, network)
        network.high_quality_only = hd
        screen, full = screening_preview(candidate, tmp_path, network)
        assert screen.path.read_bytes() == baseline.path.read_bytes()
        assert bool(full) == keep
        assert (tmp_path / "img.jpg").exists() == (tmp_path / "img-preview.jpg").exists() == keep
        if not keep:
            network.get = lambda *args, **kwargs: photo_bytes(1, (1200, 800))
            retried = download(candidate, tmp_path, network)
            assert (retried.width, retried.height) == (1200, 800)
    finally:
        network.close()


def test_early_results_are_saved_ranked_and_isolated_from_ui_changes(tmp_path):
    seen = []

    def show(assets):
        assert all(a.review_owned and a.path.is_file() and a.preview.is_file() for a in assets)
        assert all(a.assessment and a.candidate.source_checked for a in assets)
        assert not list(tmp_path.glob("LazyRef_*"))
        seen.append([a.candidate.id for a in assets])
        assets[0].candidate.title = "UI only"
        assets[0].assessment.criterion_checks.clear()
        assets.clear()

    class Progressive(Agent):
        def assess(self, description, batch, cancel, **kwargs):
            scores = super().assess(description, batch, cancel, **kwargs)
            if self.assess_calls == 1:
                # Only one eligible partial in this batch.
                for a in batch:
                    scores[a.candidate.id] = rating(25, failed=("c2", "c4"))
                scores[batch[0].candidate.id] = rating(70, failed=("c3",))
            elif self.assess_calls == 2:
                assert len(seen) == 1 and len(seen[0]) == 1
                scores[batch[-1].candidate.id] = rating(98)
            return scores

    client = Progressive()
    result = WideSearchPipeline(client, full_loader, preview_loader=preview_loader,
                                on_preview=show).run(request(tmp_path, reuse_cache=False), Event())
    assert not result.error, result.error
    assert len(seen) == 2 and len(seen[-1]) == 2
    assert seen[-1] == [a.candidate.id for a in result.assets]
    assert seen[0][0] not in seen[1] and result.assets[0].assessment.score == 98
    assert all(a.candidate.title != "UI only" and a.assessment.criterion_checks for a in result.assets)
    assert all(not a.review_owned and a.path.is_file() for a in result.assets)


def test_cache_hit_and_failed_assessment_only_publish_completed_eligible_files(tmp_path):
    req = request(tmp_path)
    seen = []
    first = WideSearchPipeline(Agent(fail_assess=2), full_loader, preview_loader=preview_loader,
                               on_preview=seen.append).run(req, Event())
    assert first.error and first.pending_review and len(seen) == 1
    assert [a.candidate.id for a in first.assets] == [a.candidate.id for a in seen[0]]
    seen.clear()
    agent = Agent()
    second = WideSearchPipeline(agent, full_loader, preview_loader=preview_loader,
                                on_preview=seen.append).run(req, Event())
    assert not second.error and not agent.assess_calls and seen
    assert [a.candidate.id for a in second.assets] == [a.candidate.id for a in seen[-1]]
    seen.clear()
    failed = WideSearchPipeline(Agent(fail_assess=1), full_loader, preview_loader=preview_loader,
                                on_preview=seen.append).run(replace(req, reuse_cache=False), Event())
    assert failed.error and not seen


def test_legacy_search_publishes_saved_batch_before_cancellation(tmp_path):
    from test_core import FakeClient, make_asset
    client = FakeClient(cancel_second=True)
    candidates = [Candidate(str(i), str(i)) for i in range(8)]
    seen = []

    def load(candidate, directory, network):
        return make_asset(directory, candidate.id, int(candidate.id))

    def show(assets):
        assert client.calls == 1
        seen.append(assets)

    pipeline = SearchPipeline(client, lambda *args: (candidates, []), load, on_preview=show)
    req = replace(request(tmp_path), search_strategy="legacy", count=8, candidate_limit=8)
    result = pipeline.run(req, Event())
    assert result.cancelled and len(seen) == 1 and len(seen[0]) == 6
    assert all(a.review_owned and a.path.is_file() for a in seen[0])
    assert [a.candidate.id for a in seen[0]] == [a.candidate.id for a in result.assets]
