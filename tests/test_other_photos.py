"""Verify the post-export picker without access to the network or a real library."""
from dataclasses import replace
import json
import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import pytest
import shiboken6
from PySide6.QtWidgets import QPushButton

from lazyref import ui
from lazyref.other_photos import OtherPhotos, OtherPhotosDialog, save_copy
from test_ui import qt_app
from test_wide_search import Agent, request, run


def result_for(tmp_path):
    return run(replace(request(tmp_path/"results", reuse_cache=False), search_rounds=1), Agent(batch_size=10))


def test_picker_is_local_does_not_change_results_or_reread_user_settings(tmp_path):
    result = result_for(tmp_path)
    assert not result.error and len(result.assets) == 2 and result.examined == 8
    manifest = result.folder/"manifest.json"
    before = manifest.read_bytes()
    selection = OtherPhotos.from_export(result.folder)
    session_before = selection.path.read_bytes()
    session, rows, others = selection.load()
    assert len(others) == 6 and all(a.review_owned for a in others)
    assert selection.candidates.isdisjoint(a.candidate.id for a in result.assets)
    item = save_copy(session, rows[others[0].candidate.id], tmp_path/"local")
    assert item.path.is_relative_to(tmp_path/"local"/"references")
    assert item.path.read_bytes() == others[0].path.read_bytes()
    assert item.path != others[0].path and "example.org" in item.description
    assert manifest.read_bytes() == before and selection.path.read_bytes() == session_before
    assert len(result.assets) == 2


def test_previously_rejected_removed_or_too_small_files_never_appear(tmp_path):
    result = result_for(tmp_path)
    path = result.folder/"manifest.json"
    data = json.loads(path.read_bytes())
    selection = OtherPhotos.from_export(result.folder)
    keys = sorted(selection.candidates)
    stats = data["statistics"]
    stats["enhanced_duplicate_ids"] = [keys[0]]
    stats["low_resolution_ids"] = [keys[1]]
    for e in stats["evaluations"]:
        if e["id"] == keys[2]:
            e["accepted"] = False
    path.write_text(json.dumps(data),encoding="utf-8")
    new = OtherPhotos.from_export(result.folder)
    assert {a.candidate.id for a in new.load()[2]} == set(keys[3:])
    for e in stats["evaluations"]:
        e["accepted"] = False
    path.write_text(json.dumps(data),encoding="utf-8")
    assert OtherPhotos.from_export(result.folder) is None


def test_manifest_cannot_point_to_an_outside_session_and_changed_files_are_not_saved(tmp_path):
    result = result_for(tmp_path)
    path = result.folder/"manifest.json"
    data = json.loads(path.read_bytes())
    data["review_session"]["path"] = str(tmp_path/"unrelated.json")
    path.write_text(json.dumps(data),encoding="utf-8")
    selection = OtherPhotos.from_export(result.folder)
    session, rows, others = selection.load()
    assert selection.path.parent.parent == result.folder.parent/"_sessions"
    other = others[0]
    other.path.write_bytes(b"changed")
    with pytest.raises(ValueError):
        save_copy(session, rows[other.candidate.id], tmp_path/"verify")
    assert not (tmp_path/"verify").exists()
    data["review_session"]["id"] = "../elsewhere"
    path.write_text(json.dumps(data),encoding="utf-8")
    assert OtherPhotos.from_export(result.folder) is None
    path.write_bytes(b"{broken")
    assert OtherPhotos.from_export(result.folder) is None


@pytest.mark.parametrize("language", ["en","uk"])
def test_dialog_pages_button_visibility_save_and_missing_session(qt_app, tmp_path, monkeypatch, language):
    result = result_for(tmp_path)
    window = ui.MainWindow()
    window.apply_settings({"language": language})
    window.show_results(result)
    assert not window.reviewed_button.isHidden()
    assert ("More reviewed" if language=="en" else "Інші перевірені") in window.reviewed_button.text()
    window.set_busy(True)
    assert not window.reviewed_button.isEnabled()
    window.set_busy(False)
    selection = window.reviewed
    dialog = OtherPhotosDialog(selection, selection.load(), ui.ROOT, ui.ImageCard, window)
    dialog.show()
    qt_app.processEvents()
    assert not dialog.prev.isEnabled() and dialog.next.isEnabled()
    assert len(dialog.scroll.widget().findChildren(ui.ImageCard)) == 4
    first = dialog.scroll.widget().findChildren(QPushButton, "saveReviewed")[0]
    assert first.text()==("Save to gallery" if language=="en" else "До галереї")
    first.click()
    assert not first.isEnabled() and len(selection.saved)==1
    assert next(iter(selection.saved.values())).is_file()
    dialog.next.click()
    assert not dialog.next.isEnabled() and len(dialog.scroll.widget().findChildren(ui.ImageCard)) == 2
    dialog.prev.click()
    assert not dialog.scroll.widget().findChildren(QPushButton, "saveReviewed")[0].isEnabled()
    dialog.reject()
    shiboken6.delete(dialog)
    selection.path.unlink()
    window.reviewed_button.click()
    assert window.reviewed is None and window.reviewed_button.isHidden()
    assert len(result.assets)==2 and all(a.path.is_file() for a in result.assets)
    window.clear_gallery()
    window.close()
    shiboken6.delete(window)
