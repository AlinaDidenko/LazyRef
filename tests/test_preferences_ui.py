"""Exercise the 0.17 interface with temporary preferences and no external requests."""
from copy import deepcopy
import json
import re

import pytest
import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QLabel

from lazyref import ui, settings_ui
from lazyref.settings import normalize_settings
from lazyref.search_cache import task_key
from test_ui import qt_app


def settle():
    QApplication.processEvents()
    QTest.qWait(8)
    QApplication.processEvents()


@pytest.fixture
def window(qt_app, tmp_path):
    ui.configure_app(qt_app)
    w = ui.MainWindow()
    w.settings["output_dir"] = str(tmp_path / "references")
    w.description.setPlainText("Man seated at a bar seen from the side")
    w.show()
    settle()
    yield w
    w.close()
    shiboken6.delete(w)
    settle()


@pytest.mark.parametrize("language", ["uk", "en"])
@pytest.mark.parametrize("verify", [False, True])
def test_two_pages_advanced_and_live_source_verification(window, language, verify):
    w = window
    # Change verification on the main screen before opening preferences. The
    # persistent value is deliberately different from the current button.
    w.settings["verify_sources"] = not verify
    w.verify_sources.setChecked(verify)
    w.apply_settings({"language": language, "screenshots": True})
    d = ui.SettingsDialog(w.settings, w)
    d.resize(550, 418)
    d.show()
    settle()
    assert [d.tabs.tabText(i) for i in range(d.tabs.count())] == (
        ["Основне", "Джерела"] if language == "uk" else ["General", "Sources"])
    assert not d.findChildren(ui.ModelPicker) and not d.findChildren(ui.ReasoningPicker)
    assert d.output.isVisible() and d.high_quality_only.isVisible()
    assert not d.advanced.isVisible() and not d.schedule.isVisible()
    assert not d.enhanced_dedup.isVisible() and not d.path.isVisible()
    assert d.advanced_button.isVisible() and not d.advanced_button.isChecked()
    d.advanced_button.click()
    settle()
    assert d.schedule.isVisible() and d.enhanced_dedup.isVisible() and d.reuse_cache.isVisible()
    assert d.screenshots.isVisible() is verify and d.screenshots.isChecked()
    assert [d.schedule.itemData(i) for i in range(d.schedule.count())] == ["pipeline", "classic", "sequential"]
    assert d.tabs.widget(0).verticalScrollBar().value() > 0
    d.detail_limit.setValue(49)
    for index in (0, 1):
        d.tabs.setCurrentIndex(index)
        settle()
        assert d.tabs.currentWidget().horizontalScrollBar().maximum() == 0
        widgets = [w for w in d.findChildren(QAbstractButton) + d.findChildren(QLabel) if w.isVisible()]
        texts = [w.text() for w in widgets]
        texts += [combo.itemText(i) for combo in d.findChildren(QComboBox) for i in range(combo.count())
                  if combo is not d.language]
        assert not any(re.search("0[.]3[.]4|Hybrid 1|Парні раунди|Paired rounds|72 —", t) for t in texts)
        if language == "en":
            assert not any(re.search("[А-Яа-яІіЇїЄє]", t) for t in texts)
    d.tabs.setCurrentIndex(0)
    d.advanced_button.click()
    assert d.advanced.isHidden() and d.values()["detail_limit"] == 49
    assert d.values()["screenshots"] is True
    assert "model" not in d.values() and "candidate_limit" not in d.values()
    d.reject()


@pytest.mark.parametrize("schedule", ["pipeline", "classic", "sequential"])
@pytest.mark.parametrize("profile", ["strict", "pose", "custom"])
def test_open_and_save_preserves_the_request_and_cache_identity(window, schedule, profile):
    w = window
    w.apply_settings(dict(search_schedule=schedule, model="custom-model", generation_model="other-model",
                          discovery_limit=241, detail_limit=43, search_rounds=7, enhanced_dedup=True,
                          high_quality_only=True, screenshots=False, reuse_cache=True, reasoning_effort="high",
                          public_photo_search=True, pexafy_search=True, museum_photos=True, museum_art=False))
    w.search_profile.setCurrentIndex(w.search_profile.findData(profile))
    w.verify_sources.setChecked(False)
    for mode in ("more", "precise"):
        getattr(w.selection_mode, mode).click()
        w.only_new.setChecked(mode == "more")
        before = w.current_search_request()
        assert before.search_profile == profile and before.selection_mode == mode
        key = task_key(before)
        d = ui.SettingsDialog(w.settings, w)
        w.apply_settings(d.values())
        after = w.current_search_request()
        assert after == before and key == task_key(after)
        assert not d.values()["screenshots"]
        assert w.api_permission is None
        assert w.generation_model.value() == "other-model"
        d.reject()
    stored = json.loads(ui.SETTINGS.read_bytes())
    assert stored["model"] == "custom-model" and stored["generation_model"] == "other-model"
    assert stored["output_dir"] == str(before.output_dir) and stored["search_schedule"] == schedule


def test_output_and_advanced_edits_can_be_cancelled_or_committed(window, tmp_path, monkeypatch):
    w = window
    new_folder = tmp_path / "second output"
    w.save_settings()
    saved = ui.SETTINGS.read_bytes()
    old = w.current_search_request()
    monkeypatch.setattr(settings_ui.QFileDialog, "getExistingDirectory", lambda *args: str(new_folder))
    d = ui.SettingsDialog(w.settings, w)
    assert d.history_button.isEnabled()
    d.output.clear()
    assert not d.save.isEnabled() and not d.history_button.isEnabled()
    d.browse.click()
    assert d.save.isEnabled() and not d.history_button.isEnabled()
    d.advanced_button.click()
    d.search_rounds.setValue(3)
    d.reject()
    assert w.current_search_request() == old and ui.SETTINGS.read_bytes() == saved
    assert not new_folder.exists()
    d = ui.SettingsDialog(w.settings, w)
    d.browse.click()
    d.advanced_button.click()
    d.search_rounds.setValue(3)
    d.discovery_limit.setValue(88)
    d.detail_limit.setValue(28)
    d.schedule.setCurrentIndex(d.schedule.findData("sequential"))
    d.path.setText(" D:/tools/codex.exe ")
    w.apply_settings(d.values())
    req = w.current_search_request()
    assert req.output_dir == new_folder and req.search_rounds == 3 and req.search_schedule == "sequential"
    assert req.discovery_limit == 88 and req.detail_limit == 28 and req.codex_path == "D:/tools/codex.exe"
    assert not new_folder.exists()
    restored = ui.MainWindow()
    try:
        assert restored.current_search_request().output_dir == new_folder
        assert set(restored.settings["library_roots"]) == {str(old.output_dir), str(new_folder)}
        redrawn = ui.SettingsDialog(restored.settings, restored)
        assert redrawn.history_button.isEnabled() and redrawn.advanced.isHidden()
        assert redrawn.search_rounds.value() == 3 and redrawn.schedule.currentData() == "sequential"
    finally:
        restored.close()
        shiboken6.delete(restored)


def test_model_summary_keyboard_busy_and_language(window):
    w = window
    assert w.model_button.isVisible() and not w.model_panel.isVisible()
    w.model_button.click()
    assert w.search_model.isVisible() and w.reasoning.isVisible()
    w.search_model.set_value("gpt-6.3-astra")
    w.reasoning.set_value("high")
    assert "Astra 6.3" in w.model_button.text() and "High" in w.model_button.text()
    assert "Модель пошуку" in w.model_button.accessibleName()
    QTest.keyClick(w.search_model, Qt.Key.Key_Escape)
    settle()
    assert not w.model_panel.isVisible() and not w.model_button.isChecked()
    w.apply_settings({"language": "en"})
    assert "Search model" in w.model_button.accessibleName()
    assert w.current_search_request().reasoning_effort == "high"
    w.model_button.click()
    w.set_busy(True)
    assert not w.model_button.isEnabled() and not w.model_panel.isVisible()
    w.set_busy(False)
    assert w.model_button.isEnabled()
    w.resize(980, 600)
    w.search_model.set_value("local-" + "custom model " * 45)
    settle()
    assert w.width() == 980 and "custom model" in w.model_button.toolTip()
    assert w.current_search_request().model == w.search_model.value()


@pytest.mark.parametrize("legacy", [False, True])
def test_retired_controls_do_not_grant_fresh_catalog_consent(tmp_path, legacy):
    sources = {"public_photo_search": True, "pexafy_search": True, "museum_photos": True, "museum_art": True}
    inputs = {**sources, "search_schedule": "paired", "search_strategy": "legacy" if legacy else "wide",
              "reasoning_effort": "high", "unknown": {"a": 42}, "candidate_limit": 35}
    previous = deepcopy(inputs)
    values, invalid = normalize_settings(inputs, tmp_path)
    assert not invalid and inputs == previous and values["search_strategy"] == "wide"
    assert values["search_schedule"] == "pipeline" and values["candidate_limit"] == 35
    assert all(values[key] is (not legacy) for key in sources)
    assert values["unknown"] == inputs["unknown"] and values["reasoning_effort"] == "high"
    assert normalize_settings(values, tmp_path) == (values, [])


def test_scrolling_preferences_never_changes_selection_or_limits(window):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    d = ui.SettingsDialog(window.settings, window)
    d.resize(550, 418)
    d.show()
    d.advanced_button.click()
    settle()
    before = d.values()
    for control in (d.discovery_limit, d.search_rounds, d.detail_limit, d.schedule, d.language):
        control.setFocus()
        at = control.rect().center()
        event = QWheelEvent(QPointF(at), QPointF(control.mapToGlobal(at)), QPoint(), QPoint(0, -120),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.ScrollUpdate, False)
        QApplication.sendEvent(control, event)
        assert not event.isAccepted() and d.values() == before
    d.discovery_limit.setFocus()
    QTest.keyClick(d.discovery_limit, Qt.Key.Key_Down)
    assert d.discovery_limit.value() == 180
    d.reject()
