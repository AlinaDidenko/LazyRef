"""Exercise sidebar persistence and the local gallery switch without external calls."""
import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import pytest
import shiboken6
from PySide6.QtWidgets import QApplication

from lazyref import ui
from lazyref.library import scan_library
from lazyref.photo_history import PhotoHistory
from lazyref.history_ui import HistoryDialog
from test_selection_modes import mixed_search
from test_ui import qt_app
from test_wide_search import request


@pytest.fixture
def window(qt_app, tmp_path):
    ui.configure_app(qt_app)
    w = ui.MainWindow()
    w.settings["output_dir"] = str(tmp_path / "out")
    w.description.setPlainText("Man seated at a bar seen from behind")
    w.show()
    QApplication.processEvents()
    yield w
    w.close()
    shiboken6.delete(w)
    QApplication.processEvents()


def ready(w, mode="precise", strong=1):
    req = request(ui.ROOT / "references", only_new=True, selection_mode=mode, search_rounds=1)
    w.last_search_request = req
    result, _, client = mixed_search(req, strong)
    w.show_results(result)
    QApplication.processEvents()
    return req, result, client


def test_defaults_and_reopen_window(window):
    w = window
    assert w.selection_mode.currentData() == "more" and w.only_new.isChecked()
    assert w.current_search_request().result_limit == 18 and "18" in w.selection_hint.text()
    w.selection_mode.precise.click()
    w.only_new.click()
    w.count.setValue(5)
    assert w.current_search_request().result_limit == 5 and "5" in w.selection_hint.text()
    w.set_busy(True)
    assert not w.selection_mode.isEnabled() and not w.only_new.isEnabled()
    w.set_busy(False)
    w.save_settings()
    second = ui.MainWindow()
    try:
        assert second.current_search_request().selection_mode == "precise"
        assert not second.only_new.isChecked()
        second.ui_text.apply_language("en", second)
        assert second.only_new.text() == "New photos only"
        assert second.selection_mode.precise.text() == "Exact pose"
    finally:
        second.close()
        shiboken6.delete(second)


@pytest.mark.parametrize("strong", [0, 1, 3])
def test_expand_and_return_never_make_new_calls_or_rewrite_primary(window, strong):
    w = window
    req, result, client = ready(w, strong=strong)
    calls = len(client.calls)
    original = (result.folder / "manifest.json").read_bytes()
    view = w.collection_view
    assert view.isVisible() and view.reserve is not None
    assert len(w.board.cards) == min(strong, req.count)
    if not strong:
        assert w.content.currentWidget() == w.empty and "Точних" in w.empty_title.text()
    assert not set(view.ids["more"]) & set(w.reviewed.candidates)
    view.picker.more.click()
    QApplication.processEvents()
    assert view.mode == "more", w.status.text()
    assert w.content.currentWidget() == w.scroll and len(w.board.cards) == 6
    assert all(not c.asset.review_owned and c.asset.path.is_file() for c in w.board.cards)
    assert w.last_continuation and len(w.last_continuation.signatures) == 6
    assert len(list(result.folder.rglob("manifest.json"))) == 2
    assert len(list(result.folder.rglob("*.jpg"))) == 6
    shown = [c.file_path for c in w.board.cards]
    assert len(set(shown)) == 6
    assert set(shown).issubset({item.path for item in scan_library(ui.ROOT).images})
    view.picker.precise.click()
    QApplication.processEvents()
    assert len(w.board.cards) == min(strong, req.count)
    assert all(c.asset.is_close for c in w.board.cards)
    view.picker.more.click()
    assert [c.file_path for c in w.board.cards] == shown
    assert len(client.calls) == calls
    assert (result.folder / "manifest.json").read_bytes() == original
    assert len(list(result.folder.rglob("*.jpg"))) == 6
    book = PhotoHistory(req)
    book.start()
    assert len(book.pixels) == 6
    w.clear_gallery()
    assert view.isHidden() and not view.assets


def test_broad_to_precise_keeps_local_copies_and_deletions(window):
    w = window
    _, result, _ = ready(w, "more")
    picker = w.collection_view.picker
    assert len(w.board.cards) == 6
    discarded = w.board.cards[-1].file_path
    w.image_deleted(str(discarded))
    picker.precise.click()
    assert len(w.board.cards) == 1
    picker.more.click()
    assert len(w.board.cards) == 5
    assert not any(c.file_path == discarded for c in w.board.cards)
    assert len(list(result.folder.rglob("manifest.json"))) == 1


def test_missing_reserve_does_not_destroy_exact_collection(window):
    req, result, _ = ready(window)
    view = window.collection_view
    view.reserve.path.rename(view.reserve.path.with_suffix(".missing"))
    view.picker.more.click()
    assert view.picker.precise.isChecked() and len(window.board.cards) == 1
    assert (result.folder / "manifest.json").is_file()
    assert not list(result.folder.glob("LazyRef_*"))


def test_repeat_and_find_more_apply_current_controls(window):
    w = window
    req, result, _ = ready(w, "more")
    called = []
    w.launch_search = called.append
    w.selection_mode.precise.click()
    w.repeat_search_button.click()
    first = called[-1]
    assert first.only_new and first.selection_mode == "precise"
    assert first.continuation is None and not first.reuse_cache
    w.only_new.click()
    w.selection_mode.more.click()
    w.more_search_button.click()
    again = called[-1]
    assert not again.only_new and again.selection_mode == "more"
    assert again.continuation == result.continuation
    assert req.only_new and req.selection_mode == "more"


def test_forget_is_a_separate_explicit_choice(window):
    dialog = HistoryDialog(ui.ROOT / "references", "uk", window)
    try:
        assert not dialog.forget_photos.isChecked()
        assert not dialog.worker.forget_photos
    finally:
        shiboken6.delete(dialog)


def test_known_photos_exhausted_message_and_opt_out(window):
    from test_wide_search import Agent, run
    w = window
    req = request(ui.ROOT / "references", only_new=True, reuse_cache=False, selection_mode="more",
                  search_rounds=1)
    first = run(req, Agent(batch_size=3))
    assert len(first.assets) == 3
    no_more = run(req, Agent(batch_size=3))
    w.last_search_request = req
    w.show_results(no_more)
    assert w.empty_title.text() == "Нових збігів немає"
    assert "3" in w.empty_caption.text() and "Тільки нові фото" in w.empty_caption.text()
    assert w.collection_view.isHidden()
    w.ui_text.apply_language("en", w)
    assert w.empty_title.text() == "No new matches"


def test_minimum_width_accommodates_local_modes_in_both_languages(window):
    ready(window, "more")
    window.resize(980, 600)
    for lang in ("uk", "en"):
        window.ui_text.apply_language(lang, window)
        controls = window.collection_view.picker
        for button in (controls.more, controls.precise):
            button.click()
            QApplication.processEvents()
            assert button.width() >= button.fontMetrics().horizontalAdvance(button.text()) + 24
            head = window.info_button
            assert head.width() >= head.fontMetrics().horizontalAdvance(head.text()) + 12
