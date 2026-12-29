"""Use disposable search results for all history and settings checks."""

import json
import os
from threading import Event

import pytest
import shiboken6

from lazyref import ui
from lazyref.history_ui import HistoryDialog
from lazyref.library import scan_library
from lazyref.models import SearchResult
from lazyref.retry_analysis import ReviewLock, retry_review
from lazyref.review_session import ReviewSession
from lazyref.search_cache import SearchCache
from lazyref.search_history import clear_search_history
from test_review_condition_reuse import create_session, retain_rating
from test_ui import qt_app
from test_wide_search import Agent, request, run


def snapshot(folder):
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_clear_search_history_keeps_exports_and_pending_work(tmp_path):
    root = tmp_path / "references"
    finished = run(request(root))
    interrupted = run(request(root, model="other"), Agent(fail_assess=2))
    pending = ReviewSession.load(interrupted.retry_path)
    assert pending.pending_count == 5
    before = [snapshot(path) for path in (finished.folder, interrupted.folder, pending.path.parent)]
    images = scan_library(tmp_path).images
    assert images
    assert len(list((root / "_usage").glob("search_*.json"))) == 2
    cache = root / "_search_cache"
    stored = snapshot(cache / "images")
    assert stored
    report = clear_search_history(root)
    assert (report.sessions, report.logs, report.pending, report.skipped) == (1, 1, 1, 0)
    assert report.cache_entries > 0
    assert [snapshot(path) for path in (finished.folder, interrupted.folder, pending.path.parent)] == before
    assert scan_library(tmp_path).images == images
    assert snapshot(cache / "images") == stored
    db = SearchCache(cache)
    try:
        kinds = {row[0] for row in db.db.execute("SELECT DISTINCT kind FROM entries")}
        assert kinds == {"full", "preview"}
    finally:
        db.close()
    logs = list((root / "_usage").glob("search_*.json"))
    assert len(logs) == 1 and json.loads(logs[0].read_bytes())["run_id"] == interrupted.usage["run_id"]
    assert clear_search_history(root).sessions == 0
    retry = retry_review(pending.path, Event(), client=Agent())
    assert not retry.error and retry.pending_review == 0
    assert clear_search_history(root).sessions == 1
    assert retry.folder.is_dir()


def test_history_preserves_unsaved_exports_and_recovered_guide(tmp_path):
    session = create_session(tmp_path, guide=True)
    retain_rating(session, "committed")
    root = session.request().output_dir
    before = snapshot(session.path.parent)
    assert clear_search_history(root).pending == 1
    assert snapshot(session.path.parent) == before
    export = retry_review(session.path, Event(), save_only=True)
    expected = snapshot(export.folder)
    assert clear_search_history(root).sessions == 1
    assert snapshot(export.folder) == expected
    assert (tmp_path / "guide.png").exists() and (tmp_path / "photo.jpg").exists()


@pytest.mark.parametrize("problem", ["busy", "extra", "modified", "recovery", "broken"])
def test_skip_unrecognized_or_busy_sessions(tmp_path, problem):
    from contextlib import nullcontext
    root = tmp_path / "results"
    run(request(root))
    folder, = (root / "_sessions").iterdir()
    if problem == "extra":
        (folder / "images" / "personal.jpg").write_bytes(b"private")
    elif problem == "modified":
        next((folder / "images").iterdir()).write_bytes(b"modified")
    elif problem == "recovery":
        (folder / "assessment-recovery.json").write_bytes(b"pending")
    elif problem == "broken":
        (folder / "review.json").write_text("?", encoding="utf-8")
    before = snapshot(folder)
    with ReviewLock(folder / "review.lock") if problem == "busy" else nullcontext():
        report = clear_search_history(root)
        assert report.skipped == 1 and report.logs == report.sessions == 0
    assert before == snapshot(folder)


def test_history_does_not_follow_redirected_folders_or_interrupt_cache(tmp_path):
    root = tmp_path / "results"
    run(request(root))
    before = snapshot(root / "_sessions")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    linked = elsewhere / "_sessions"
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(root / "_sessions"), str(linked))
    else:
        linked.symlink_to(root / "_sessions", target_is_directory=True)
    assert clear_search_history(elsewhere).skipped == 1
    assert before == snapshot(root / "_sessions")
    cache = SearchCache(elsewhere / "_search_cache")
    try:
        cache.put("task", "active", {"queries": ["example"]})
        report = clear_search_history(elsewhere)
        assert report.skipped == 2
        assert cache.get("task", "active") == {"queries": ["example"]}
    finally:
        cache.close()


def test_history_action_scoped_to_current_output_and_requires_confirmation(qt_app, tmp_path, monkeypatch):
    window = ui.MainWindow()
    root = tmp_path / "selected"
    window.settings["output_dir"] = str(root)
    run(request(root))
    expected = snapshot(root)
    settings = ui.SettingsDialog(window.settings, window)
    opened = []
    def cancel(dialog):
        opened.append(dialog.folder.text())
        assert dialog.cancel.isDefault()
        dialog.cancel.click()
    monkeypatch.setattr(HistoryDialog, "exec", cancel)
    settings.history_button.click()
    assert opened == [str(root)] and snapshot(root) == expected
    dialog = HistoryDialog(root, "en", settings)
    assert dialog.clear.text() == "Clear history"
    dialog.clear.click()
    assert dialog.worker.wait(5000)
    qt_app.processEvents()
    assert "Removed 1 searches" in dialog.status.text()
    assert not list((root / "_sessions").iterdir())
    assert list(root.glob("LazyRef_*/manifest.json"))
    window.close()
    shiboken6.delete(window)


def test_incomplete_search_is_visible_when_summary_collapsed(qt_app):
    window = ui.MainWindow()
    window.show_results(SearchResult(None, [], 2, partial_search=True, warnings=["reason"]))
    assert "Неповний пошук" in window.info_button.text()
    assert not window.details.isHidden() and "reason" in window.details.toPlainText()
    window.apply_settings({"language": "en"})
    assert "Partial search" in window.info_button.text()
    window.close()
    shiboken6.delete(window)
