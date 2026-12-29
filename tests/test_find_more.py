"""An explicit continuation excludes exported images, not other photos in a search."""

from dataclasses import replace
from threading import Event

import pytest

from lazyref.images import prepare
from lazyref.wide_search import WideSearchPipeline
from test_wide_search import Agent, full_loader, manifest, photo_bytes, preview_loader, request


def run(req, client, loader=preview_loader):
    result = WideSearchPipeline(client, full_loader, preview_loader=loader).run(req, Event())
    assert not result.error and not result.partial_search, result.error
    return result


def ids(result):
    return [a.candidate.id for a in result.assets]


def test_continuation_can_return_cached_runners_up_without_repeating_the_winners(tmp_path):
    req = request(tmp_path)
    first = run(req, Agent())
    original = [a.path.read_bytes() for a in first.assets]
    report = (first.folder / "manifest.json").read_bytes()
    assert len(first.continuation.signatures) == 2
    cached = Agent()
    second = run(replace(req, continuation=first.continuation), cached)
    assert not cached.calls and cached.plan_calls == 0
    assert len(second.assets) == 2 and second.previously_shown == 2
    assert not set(ids(first)) & set(ids(second))
    assert manifest(second)["statistics"]["metrics"]["find_more"]
    assert len(second.continuation.signatures) == 4
    third = run(replace(req, continuation=second.continuation), Agent())
    assert len(third.assets) == 2 and third.previously_shown == 4
    assert not (set(ids(first)) | set(ids(second))) & set(ids(third))
    assert len({first.folder, second.folder, third.folder}) == 3
    assert [a.path.read_bytes() for a in first.assets] == original
    assert (first.folder / "manifest.json").read_bytes() == report
    independent = run(replace(req, reuse_cache=False), Agent())
    assert ids(independent) == ids(first) and not independent.previously_shown


def test_new_urls_reencoded_repeats_and_changed_files_at_old_urls(tmp_path):
    req = request(tmp_path, reuse_cache=False)
    first = run(req, Agent())
    req = replace(req, continuation=first.continuation)
    # First URL now hosts a new photograph. URL 2 is a copy of the old photo 0.
    def changed(c, directory, network):
        number = int(c.title.split()[-1])
        seed = {0: 100, 2: 0}.get(number, number)
        asset = prepare(photo_bytes(seed), c, directory, "download")
        return replace(asset, method="screening_thumbnail"), asset

    client = Agent()
    result = run(req, client, changed)
    assert result.previously_shown == 2 and len(result.assets) == 2
    assert ids(result)[0] == ids(first)[0]
    assert not {a.path.read_bytes() for a in result.assets} & {a.path.read_bytes() for a in first.assets}
    assert [data for kind, data in client.calls if kind == "discover"][0]["recent_queries"] == ["query 1"]
    assert [a.candidate.title for a in result.assets] == ["Photo 0", "Photo 3"]
    assert result.examined == 8  # Repeats did not spend the assessment budget.


def test_repeat_only_search_does_not_spend_an_assessment_or_lose_the_series(tmp_path):
    req = request(tmp_path, reuse_cache=False, search_rounds=1)
    first = run(req, Agent(batch_size=2))
    client = Agent(batch_size=2)
    result = run(replace(req, continuation=first.continuation), client)
    assert not result.assets and not client.assess_calls
    assert result.previously_shown == 2 and len(result.continuation.signatures) == 2
    assert not any(kind == "source" for kind, _ in client.calls)
    with pytest.raises(ValueError):
        replace(req, search_strategy="legacy", continuation=first.continuation).validate()


def test_find_more_button_keeps_criteria_and_treats_repeat_as_independent(tmp_path):
    import shiboken6
    from PySide6.QtWidgets import QApplication
    from lazyref.ui import MainWindow

    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    try:
        req = request(tmp_path)
        result = run(req, Agent())
        window.last_search_request = req
        window.show_results(result)
        assert not window.more_search_button.isHidden() and window.more_search_button.isEnabled()
        window.set_busy(True)
        assert not window.more_search_button.isEnabled()
        window.set_busy(False)
        calls = []
        window.launch_search = calls.append
        window.description.setPlainText("unrelated new description")
        window.more_search_button.click()
        assert calls[-1].description == req.description
        assert calls[-1].continuation is result.continuation and calls[-1].reuse_cache
        window.last_search_request = calls[-1]
        window.repeat_search_button.click()
        assert calls[-1].continuation is None and not calls[-1].reuse_cache
        window.settings["reuse_cache"] = False
        window.more_search_button.click()
        assert calls[-1].continuation is result.continuation and not calls[-1].reuse_cache
    finally:
        window.close()
        shiboken6.delete(window)
        app.processEvents()
