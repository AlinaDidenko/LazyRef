"""Public photo catalogs require a deliberate opt-in for wide search."""

import json

import pytest
import shiboken6
from PySide6.QtWidgets import QApplication, QLabel

from lazyref import ui, openverse_credentials, pexafy_credentials
from lazyref.settings import normalize_settings
from test_core import make_asset
from test_wide_search import photo_bytes


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    window = ui.MainWindow()
    window.description.setPlainText("A seated person")
    yield window
    window.close()
    shiboken6.delete(window)
    app.processEvents()


def test_catalogs_opt_in_persists_and_repeat_respects_current_choice(window):
    dialog = ui.SettingsDialog(window.settings, window)
    assert not dialog.public_photo_search.isChecked()
    window.last_search_request = window.current_search_request()
    assert not window.last_search_request.public_photo_search
    calls = []
    window.launch_search = calls.append
    dialog.public_photo_search.click()
    window.apply_settings(dialog.values())
    assert window.current_search_request().public_photo_search
    assert "Openverse" in window.source_hint.text()
    saved = json.loads(ui.SETTINGS.read_text(encoding="utf-8"))
    assert ui.SettingsDialog(saved, window).public_photo_search.isChecked()
    window.repeat_last_search()
    assert calls[-1].public_photo_search

    window.last_search_request = calls[-1]
    dialog.public_photo_search.setChecked(False)
    assert not hasattr(dialog, "strategy")
    window.apply_settings(dialog.values())
    assert not window.current_search_request().public_photo_search
    assert "Openverse" not in window.source_hint.text()
    window.repeat_last_search()
    assert not calls[-1].public_photo_search
    # Repeating a pre-wide search never transmits data to a newly enabled source.
    from dataclasses import replace
    window.last_search_request = replace(calls[-1], search_strategy="legacy")
    dialog.public_photo_search.setChecked(True)
    window.apply_settings(dialog.values())
    window.repeat_last_search()
    assert not calls[-1].public_photo_search


@pytest.mark.parametrize("language, title, notice", [
    ("uk", "Відкриті фотокаталоги", "Openverse не схвалював і не сертифікував LazyRef"),
    ("en", "Open photo catalogs", "Openverse has not endorsed or certified LazyRef"),
])
def test_catalogs_notice_and_invalid_opt_in(window, language, title, notice):
    values, invalid = normalize_settings({"language": language, "public_photo_search": "true"}, ui.ROOT)
    assert invalid == ["public_photo_search"] and values["public_photo_search"] is False
    dialog = ui.SettingsDialog(values, window)
    assert dialog.public_photo_search.text() == title
    assert any(not item.isHidden() and "Wikimedia Commons" in item.text() and notice in item.text()
               for item in dialog.findChildren(QLabel))


@pytest.mark.parametrize("language, saved, anonymous, unavailable", [
    ("uk", "збережено у Windows", "без ключа", "Не вдалося прочитати"),
    ("en", "saved in Windows", "without a key", "Could not read"),
])
def test_settings_show_local_key_status_without_storing_secrets(
        window, monkeypatch, language, saved, anonymous, unavailable):
    settings = {"language": language, "public_photo_search": True}
    vault = openverse_credentials
    assert anonymous in ui.SettingsDialog(settings, window).openverse_status.text()
    monkeypatch.setattr(vault, "load_client", lambda: vault.Client("test-id", "test-secret"))
    dialog = ui.SettingsDialog(settings, window)
    assert saved in dialog.openverse_status.text() and saved in dialog.public_photo_search.accessibleDescription()
    for value in ("test-id", "test-secret"):
        assert value not in str(dialog.values()) and value not in dialog.openverse_status.text()
    assert dialog.openverse_status.isEnabled() and not hasattr(dialog, "strategy")

    def failed():
        raise OSError("test-secret")

    monkeypatch.setattr(vault, "load_client", failed)
    message = ui.SettingsDialog(settings, window).openverse_status.text()
    assert unavailable in message and "test-secret" not in message


@pytest.mark.parametrize("language, status, title", [
    ("uk", "збережено у Windows", "Pexafy · лише фото"),
    ("en", "saved in Windows", "Pexafy · image only"),
])
def test_pexafy_is_optional_and_visual_consent_is_bound_to_input(window, tmp_path, monkeypatch, language, status, title):
    assert window.current_search_request().pexafy_mode == "off" and window.pexafy_mode.isHidden()
    monkeypatch.setattr(pexafy_credentials, "load_key", lambda: "synthetic-pexafy-only")
    values, invalid = normalize_settings({"language": language, "pexafy_search": "on"}, ui.ROOT)
    assert invalid == ["pexafy_search"] and values["pexafy_search"] is False
    dialog = ui.SettingsDialog(values, window)
    assert status in dialog.pexafy_status.text() and not dialog.pexafy_search.isChecked()
    dialog.pexafy_search.setChecked(True)
    window.apply_settings(dialog.values())
    assert window.current_search_request().pexafy_mode == "text"
    assert not window.current_search_request().public_photo_search
    assert "Pexafy" in window.source_hint.text()
    path = tmp_path / "guide.jpg"
    path.write_bytes(photo_bytes(1))
    item = ui.image_record(path, tmp_path, "reference", description="")
    window.choose_library_image(item)
    assert not window.pexafy_mode.isHidden() and window.pexafy_notice.isHidden()
    window.pexafy_mode.setCurrentIndex(window.pexafy_mode.findData("image"))
    assert window.pexafy_mode.currentText() == title
    assert not window.pexafy_notice.isHidden()
    req = window.current_search_request()
    assert req.pexafy_mode == "image" and req.reference_image == path and req.description
    req.validate()
    window.set_input_image(item)
    assert window.current_search_request().pexafy_mode == "text"
    window.description.setPlainText("Same chair, side view")
    window.pexafy_mode.setCurrentIndex(window.pexafy_mode.findData("combined"))
    request = window.current_search_request()
    request.validate()
    assert request.pexafy_mode == "combined"
    window.save_settings()
    raw = ui.SETTINGS.read_text(encoding="utf-8")
    assert json.loads(raw)["pexafy_search"] is True
    assert "synthetic-pexafy" not in raw and "pexafy_mode" not in raw
    calls = []
    window.last_search_request = request
    window.launch_search = calls.append
    window.repeat_last_search()
    assert calls[-1].pexafy_mode == "text"
    window.clear_input_image()
    assert window.pexafy_mode.isHidden() and window.pexafy_notice.isHidden()
    dialog.pexafy_search.setChecked(False)
    assert dialog.pexafy_search.isEnabled()
    window.apply_settings(dialog.values())
    assert window.current_search_request().pexafy_mode == "off" and "Pexafy" not in window.source_hint.text()


@pytest.mark.parametrize("language, photos, art, label", [
    ("uk", "Архівні фотографії", "Твори мистецтва", "Твір мистецтва · Рисунок · 1717"),
    ("en", "Archival photographs", "Artworks", "Artwork · Drawing · 1717"),
])
def test_museum_settings_independent_repeat_and_art_card(window, tmp_path, language, photos, art, label):
    settings, invalid = normalize_settings({"language": language, "museum_art": "yes", "museum_photos": 1}, ui.ROOT)
    assert set(invalid) == {"museum_photos", "museum_art"}
    dialog = ui.SettingsDialog(settings, window)
    assert dialog.museum_photos.text() == photos and dialog.museum_art.text() == art
    for box in (dialog.museum_photos, dialog.museum_art):
        assert not box.isChecked() and "The Met" in box.accessibleDescription()
    dialog.museum_photos.click()
    window.apply_settings(dialog.values())
    req = window.current_search_request()
    assert req.museum_photos and not req.museum_art and not req.public_photo_search and req.pexafy_mode == "off"
    assert photos in window.source_hint.text() and art not in window.source_hint.text()
    window.last_search_request = req
    calls = []
    window.launch_search = calls.append
    dialog.museum_photos.click()
    dialog.museum_art.click()
    window.apply_settings(dialog.values())
    window.repeat_last_search()
    assert calls[-1].museum_art and not calls[-1].museum_photos
    assert art in window.source_hint.text() and photos not in window.source_hint.text()
    saved = json.loads(ui.SETTINGS.read_text(encoding="utf-8"))
    assert saved["museum_art"] and not saved["museum_photos"]
    restored = ui.SettingsDialog(saved, window)
    assert restored.museum_art.isChecked() and not restored.museum_photos.isChecked()
    restored.museum_photos.click()
    restored.museum_photos.setChecked(False)
    restored.museum_art.setChecked(False)
    window.apply_settings(restored.values())
    window.repeat_last_search()
    assert not calls[-1].museum_photos and not calls[-1].museum_art
    assert photos not in window.source_hint.text() and art not in window.source_hint.text()
    restored.museum_photos.setChecked(True)
    restored.museum_art.setChecked(True)
    window.apply_settings(restored.values())
    assert window.current_search_request().museum_art and window.current_search_request().museum_photos

    image = make_asset(tmp_path, "Drawing", medium="illustration")
    image.candidate.provider = "met_art"
    image.candidate.creator = "Artist"
    image.candidate.description = "Drawing · 1717"
    image.candidate.source = "The Met"
    card = ui.ImageCard(image, 1, parent=window)
    labels = [w.text() for w in card.findChildren(QLabel)]
    assert label in labels and "The Met" in labels
    assert "Photo by Artist" not in labels and "Фото: Artist" not in labels
