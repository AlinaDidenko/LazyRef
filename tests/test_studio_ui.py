"""Exercise the actual widgets, layouts and actions without access to the Internet."""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"

import re

import pytest
import shiboken6
from PySide6.QtCore import QMimeData, QPointF, QUrl, Qt
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QScrollArea

from lazyref import api_access, ui
from lazyref.models import SearchResult
from lazyref.pose_viewer import CompareDialog
from lazyref.studio_art import CardText
from test_core import make_asset, picture
from test_ui import qt_app


def settle(ms=0):
    QApplication.processEvents()
    if ms:
        QTest.qWait(ms)
    QApplication.processEvents()


@pytest.fixture
def window(qt_app, tmp_path, monkeypatch):
    monkeypatch.setattr(api_access, "_KEY_FILE", tmp_path / "no-key")
    ui.configure_app(qt_app)
    w = ui.MainWindow()
    w.settings["output_dir"] = str(tmp_path / "references")
    w.resize(1310, 805)
    w.show()
    settle()
    yield w
    w.close()
    shiboken6.delete(w)
    settle()


def sample(tmp_path):
    p = tmp_path / "Guide user photo.png"
    picture(1, (380, 720)).save(p)
    return p


def show_grid(window, tmp_path, count=7, with_guide=False):
    if with_guide:
        window.import_file(sample(tmp_path))
    window.last_search_request = window.current_search_request()
    assets = [make_asset(tmp_path, "id"+str(i), i, score=90 if i%2 == 0 else 64)
              for i in range(count)]
    for i, asset in enumerate(assets):
        asset.candidate.source = "photo" + "verylongname" * 30 + ".example"
        asset.assessment.reason = "Зразок великого тексту без обрізання фото. " * 22
        asset.assessment.verify_sources = False
        asset.assessment.media = "unverified"
        asset.assessment.confidence = "not_checked"
        if not i%3:
            asset.candidate.creator = "Artist " * 35
    result = SearchResult(tmp_path, assets, count, examined=count, elapsed_seconds=249.6,
                          first_result_seconds=63.4, pose_compared=5, pose_status="ready", pose_changes=1)
    window.show_results(result)
    settle(75)
    return assets


@pytest.mark.parametrize("language", ["uk", "en"])
@pytest.mark.parametrize("width", [980, 1024, 1128, 1180, 1320, 1600, 1920])
def test_sidebar_and_results_fit_without_horizontal_scrolling(window, tmp_path, language, width):
    window.apply_settings({"language": language})
    show_grid(window, tmp_path, with_guide=True)
    window.resize(width, 667)
    settle(90)
    board = window.board
    assert board.columns == board._count()
    assert window.scroll.horizontalScrollBar().maximum() == 0
    assert window.form_scroll.horizontalScrollBar().maximum() == 0
    for card in board.cards:
        assert card.isVisible()
        assert card.picture.height() == 213
        labels = card.findChildren(CardText)
        assert labels
        for line in labels:
            assert line.geometry().top() > card.picture.geometry().bottom()
            assert line.height() >= line.fontMetrics().height() * line.lines
        last = max(w.geometry().bottom() for w in labels)
        assert all(w.geometry().top() > last for w in card.findChildren(QPushButton)
                   if getattr(card, 'favorite_button', None) is not w)
    assert window.elapsed.text() == "04:09"
    assert board.view.text() == ("Compare" if language == "en" else "Порівняти")
    assert len(board.showing) == 7
    assert not board.filter.isHidden()


@pytest.mark.parametrize("lang", ["uk", "en"])
def test_mode_switch_and_settings_tabs_are_reachable(window, lang):
    window.resize(1024, 690)
    window.apply_settings({"language": lang})
    for i in range(window.provider.count()):
        window.provider.setCurrentIndex(i)
        settle()
        assert window.form_scroll.horizontalScrollBar().maximum() == 0, window.provider.currentText()
        assert window.search.isVisible() and window.api_button.isVisible()
        assert window.search.geometry().height() > 25
    dialog = ui.SettingsDialog(window.settings, window)
    dialog.show()
    assert dialog.tabs.count() == 2
    for i in range(2):
        dialog.tabs.setCurrentIndex(i)
        settle()
        scroll = dialog.tabs.currentWidget()
        assert isinstance(scroll, QScrollArea)
        assert scroll.horizontalScrollBar().maximum() == 0, dialog.tabs.tabText(i)
        assert not re.search("[А-Яа-яІі]", dialog.tabs.tabText(i)) if lang == "en" else dialog.tabs.tabText(i)
    dialog.reject()


def test_star_filter_and_viewer_keep_real_photo_identity(window, tmp_path, monkeypatch):
    assets = show_grid(window, tmp_path, 5)
    b = window.board
    assert len(b.showing) == 5
    b.filter.setCurrentIndex(b.filter.findData("partial"))
    assert [c.asset for c in b.showing] == [assets[1], assets[3]]
    selected = b.showing[-1]
    selected.favorite_button.click()
    b.filter.setCurrentIndex(b.filter.findData("favorites"))
    assert b.showing == [selected]
    paths = []
    def visit(dialog):
        paths.append(dialog.cards[dialog.index].asset.path)
        assert not dialog.show_guide.isChecked()
        assert not dialog.next.isEnabled()
        assert not dialog.previous.isEnabled()
        dialog.favorite.click()
        dialog.reject()
    monkeypatch.setattr(CompareDialog, 'exec', visit)
    b.view.click()
    assert paths == [assets[3].path]
    assert not b.showing and not b.view.isEnabled() and b.headings
    b.filter.setCurrentIndex(b.filter.findData("all"))
    assert len(b.showing) == 5
    b.filter.setCurrentIndex(b.filter.findData("close"))
    assert len(b.showing) == 3
    window.apply_settings({"language":"en"})
    assert b.filter.currentData() == "close" and b.filter.currentText().startswith("Close")
    assert b.view.text() == "View"
    window.image_deleted(assets[0].path)
    assert len(b.showing) == 2 and len(b.cards) == 4
    for asset in assets[1:]:
        window.image_deleted(asset.path)
    assert not b.cards and not b.showing and b.view.isHidden() and b.filter.isHidden()
    assert window.content.currentWidget() == window.empty


def test_photo_click_opens_right_index_and_reuses_pixmaps_on_resize(window, tmp_path, monkeypatch):
    show_grid(window, tmp_path, 4, with_guide=True)
    b = window.board
    target = b.showing[1]
    key = target.picture._image.cacheKey()
    window.resize(1020, 710)
    settle(80)
    assert target.picture._image.cacheKey() == key
    opened = []
    def visit(dialog):
        opened.append(dialog.index)
        assert dialog.show_guide.isChecked()
        assert dialog.photo.available and dialog.sample.available
        assert dialog.index == 1
        dialog.next.click()
        assert dialog.index == 2
        dialog.show_guide.click()
        assert dialog.left.isHidden()
        dialog.previous.click()
        assert dialog.index == 1
        dialog.reject()
    monkeypatch.setattr(CompareDialog, 'exec', visit)
    QTest.mouseClick(target.picture, Qt.MouseButton.LeftButton)
    QTest.keyClick(target.picture, Qt.Key.Key_Return)
    assert opened == [1, 1]
    window.set_busy(True)
    assert not b.view.isEnabled()
    b.open(target)
    assert opened == [1, 1]
    window.set_busy(False)
    assert b.view.isEnabled()


@pytest.mark.parametrize("prediction, expected", [
    (None, "замало"), ("group", "Кілька людей"), ((None,) * 17, "приблизну позу")])
def test_overlay_is_opt_in_and_discarded_on_navigation(window, tmp_path, monkeypatch, prediction, expected):
    show_grid(window, tmp_path, 3, with_guide=True)
    b = window.board
    calls = []
    def predict(_, path):
        calls.append(path)
        return prediction
    monkeypatch.setattr(CompareDialog, "_estimate", predict)
    dialog = CompareDialog(b.showing, 0, b.guide, window, open_source=None)
    dialog.show()
    assert not calls and not dialog.overlay.isChecked()
    dialog.overlay.click()
    for _ in range(100):
        if not dialog._jobs:
            break
        settle(12)
    assert set(calls) == {b.guide, b.showing[0].file_path}
    assert expected in dialog.pose_note.text()
    assert dialog.photo.points == (prediction if isinstance(prediction, tuple) else None)
    dialog.overlay.click()
    dialog.next.click()
    settle()
    assert dialog.photo.points is None and dialog.sample.points is None
    assert len(calls) == 2
    dialog.reject()
    assert not dialog._jobs and not dialog._timer.isActive()


def test_drop_one_local_copy_preserves_prompt_and_never_starts_search(window, tmp_path, monkeypatch):
    path = sample(tmp_path)
    original = path.read_bytes()
    calls = []
    monkeypatch.setattr(window, "launch_search", calls.append)
    prompt = "Руки над головою"
    window.description.setPlainText(prompt)
    mime = QMimeData()
    url = QUrl.fromLocalFile(str(path))
    mime.setUrls([url])
    mouse = Qt.MouseButton.LeftButton
    mods = Qt.KeyboardModifier.NoModifier
    drag = QDragEnterEvent(QPointF(2, 2), Qt.DropAction.CopyAction, mime, mouse, mods)
    window.dragEnterEvent(drag)
    assert drag.isAccepted()
    event = QDropEvent(QPointF(2, 2), Qt.DropAction.CopyAction, mime, mouse, mods)
    window.dropEvent(event)
    assert event.isAccepted()
    assert not calls
    assert path.read_bytes() == original
    assert window.provider.currentData() == "image_reference"
    assert window.description.toPlainText() == prompt
    assert window.selected_library_image.path != path
    assert window.selected_library_image.path.is_file()
    assert window.sample_photo.available and window.home_actions.isHidden()
    window.description.clear()
    r = window.current_search_request()
    assert "позою" in r.description and r.reference_mode == "visual"
    assert r.reference_image == window.selected_library_image.path
    window.start_search()
    assert len(calls) == 1 and calls[0].reference_image == r.reference_image
    assert window.api_permission is None
    window.clear_input_image()
    assert window.home_actions.isVisible() and not window.sample_photo.available


def test_drop_rejects_non_local_or_ambiguous_requests_and_busy_state(window, tmp_path):
    p = sample(tmp_path)
    url = QUrl.fromLocalFile(str(p))
    mime = QMimeData()
    for urls in ([], [url, url], [QUrl("https://example.org/a.png")],
                 [QUrl("file://remote.example/photo.png")], [QUrl("file:relative.webp")],
                 [QUrl.fromLocalFile(str(p.with_suffix(".exe")))]):
        mime.setUrls(urls)
        assert window.drop_path(mime) is None
    mime.setUrls([url])
    assert window.drop_path(mime) == p
    window.set_busy(True)
    assert window.drop_path(mime) is None
    assert not window.api_button.isEnabled() and window.clock_timer.isActive()
    window.set_busy(False)
    assert not window.clock_timer.isActive()


def test_progress_toggle_and_safe_plain_text(window, tmp_path):
    window.show_details(False)
    assert window.details.isHidden()
    window.details_button.click()
    assert window.details.isVisible()
    window.details_button.click()
    assert window.details.isHidden()
    window.show_elapsed(3792.1)
    assert window.elapsed.text() == "63:12"
    item = make_asset(tmp_path)
    item.assessment.reason = '<img src="https://invalid.example/photo"> ' + 'abc '*900
    item.candidate.source = "<b>source</b>"
    window.show_results(SearchResult(tmp_path, [item], 1))
    settle()
    card = window.board.cards[0]
    assert all(w.textFormat() == Qt.TextFormat.PlainText for w in card.findChildren(CardText))
    assert {item.assessment.reason, item.candidate.source} <= {w.text() for w in card.findChildren(CardText)}
    assert card.picture.available


def test_extra_viewer_can_browse_and_save_across_pages_without_mutating_sources(window, tmp_path, monkeypatch):
    from lazyref import other_photos
    from test_other_photos import result_for
    result = result_for(tmp_path)
    selection = other_photos.OtherPhotos.from_export(result.folder)
    session, rows, others = selection.load()
    assert len(others) > other_photos.OtherPhotosDialog.PAGE
    originals = [a.candidate.id for a in others]
    last = originals[-1]
    manifest = (result.folder / 'manifest.json').read_bytes()
    data = selection.path.read_bytes()
    guide = sample(tmp_path)
    monkeypatch.setattr(other_photos, '_pose_order', lambda s: (guide, {last:91, originals[3]:72}))
    window.apply_settings({'language':'en'})
    dialog = other_photos.OtherPhotosDialog(selection, (session, rows, others), ui.ROOT, ui.ImageCard, window)
    dialog.show()
    settle()
    assert dialog.by_pose.isVisible() and dialog.by_pose.text()=='Similar poses first'
    dialog.by_pose.click()
    after = [a.candidate.id for a in dialog.assets]
    assert after[:2] == [last, originals[3]]
    assert sorted(after) == sorted(originals)
    visits=[]
    def visit(view):
        visits.append(view.index)
        assert not view.favorite.isVisible() and view.favorite.isHidden()
        assert view.keep.isEnabled() and not view.keep.isHidden()
        assert view.guide == guide and len(view.cards) == len(others)
        view.keep.click()
        assert not view.keep.isEnabled()
        view.next.click()
        assert view.keep.isEnabled()
        view.previous.click()
        assert not view.keep.isEnabled()
        while view.next.isEnabled():
            view.next.click()
        assert view.index == len(others)-1
        view.keep.click()
        view.reject()
    monkeypatch.setattr(CompareDialog, 'exec', visit)
    dialog.viewer.click()
    assert visits == [0] and list(selection.saved)==[last, after[-1]]
    assert not dialog._buttons[last].isEnabled()
    assert all(p.is_file() for p in selection.saved.values())
    assert selection.saved[last].read_bytes()==others[-1].path.read_bytes()
    dialog.next.click()
    assert not dialog._buttons[after[-1]].isEnabled()
    dialog.by_pose.click()
    assert dialog.start == 0 and [a.candidate.id for a in dialog.assets]==originals
    assert manifest == (result.folder/'manifest.json').read_bytes()
    assert data == selection.path.read_bytes()
    assert all(a.path.is_file() for a in others)
    dialog.reject()


def test_extra_picker_without_guide_or_measurements(window,tmp_path,monkeypatch):
    from lazyref import other_photos
    from test_other_photos import result_for
    result=result_for(tmp_path)
    selection=other_photos.OtherPhotos.from_export(result.folder)
    loaded=selection.load()
    dialog=other_photos.OtherPhotosDialog(selection,loaded,ui.ROOT,ui.ImageCard,window)
    dialog.show()
    settle()
    assert dialog.by_pose.isHidden()
    assert dialog.viewer.text()=='Переглянути'
    visits=[]
    def view(v):
        visits.append(v.index)
        assert v.guide is None
        assert v.show_guide.isHidden()
        v.reject()
    monkeypatch.setattr(CompareDialog,'exec',view)
    dialog.next.click()
    settle()
    cards=dialog.scroll.widget().findChildren(ui.ImageCard)
    assert len(cards)==2
    cards[1].picture.activated.emit()
    assert visits==[5]
    assert not selection.saved
    dialog.reject()


@pytest.mark.parametrize("size", [(1010,657),(1320,882)])
@pytest.mark.parametrize("with_guide", [True,False])
def test_waiting_counts_pose_and_late_worker(window,tmp_path,monkeypatch,size,with_guide):
    monkeypatch.setattr(ui.SearchWorker, "start", lambda self: None)
    if with_guide:
        window.import_file(sample(tmp_path))
    else:
        window.description.setPlainText("jumping over a fence")
    window.resize(*size)
    req = window.current_search_request()
    window.launch_search(req)
    worker = window.worker
    panel = window.activity
    settle()
    assert window.content.currentWidget() is window.blank
    worker.activity.emit("counts",(23,6,1))
    points = tuple((.1+.04*i, .4) for i in range(17))
    worker.activity.emit("guide",points)
    settle()
    assert panel.isVisible() and panel.counts.isVisible()
    assert "один перспективний кадр" in window.status.text()
    assert [v.text() for v in panel.values] == ["23","6","1"]
    assert panel.counts.height() <= 94
    assert panel.toggle.isVisible() is with_guide
    assert window.grid.count()==0 and window.preview_banner.isHidden()
    if with_guide:
        assert panel.photo.height() > 115 and panel.photo.points == points
        panel.toggle.click()
        assert panel.photo.points is None
        panel.toggle.click()
        assert panel.photo.points == points
    window.cancel_search()
    worker.activity.emit("counts",(50,48,20))
    assert [v.text() for v in panel.values] == ["23","6","1"]
    window.worker_finished()
    assert panel.isHidden() and panel.points is None and not panel.photo.available
    window.launch_search(req)
    worker.activity.emit("counts",(41,22,10))
    assert panel.counts.isHidden()
    window.worker.activity.emit("counts",(20,10,3))
    assert [v.text() for v in panel.values] == ["20","10","3"]
    card = make_asset(tmp_path,"shown",1,score=95)
    card.review_owned = True
    window.worker.preview_ready.emit([card])
    window.worker.activity.emit("counts",(90,45,20))
    settle()
    assert window.content.currentWidget() is window.scroll
    assert panel.isHidden() and panel.points is None and not panel.photo.available
    window.worker_finished()
