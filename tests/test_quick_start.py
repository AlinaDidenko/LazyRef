"""Exercise the onboarding guide without touching Windows, the clipboard, or the network."""

from pathlib import Path
import re
from types import SimpleNamespace

import pytest
import shiboken6
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QRadioButton

from lazyref import guide_ui, ui
from tools import build_windows_installer


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    ui.configure_app(application)
    return application


def _page_text(guide, index):
    return "\n".join(label.text() for label in guide.tabs.widget(index).findChildren(QLabel))


@pytest.mark.parametrize("installed", [False, True])
def test_commands_match_the_running_copy_and_the_bilingual_handout(app, tmp_path, monkeypatch, installed):
    root = tmp_path / "Program Files" / ("LongFolderName" * 4) / "LazyRef"
    root.mkdir(parents=True)
    build_windows_installer.stage_sources(root)
    assert {p.name for p in (root / "tools").iterdir()} == {"setup_openverse.py", "setup_pexafy.py"}
    assert not (root / ".lazyref").exists()
    handout = (root / "API_KEYS.md").read_text(encoding="utf-8")
    manual = (root / "README.md").read_text(encoding="utf-8")
    assert (root / "START_HERE.md").is_file() and "## Development" not in manual
    assert "THIRD_PARTY_NOTICES.txt" in manual and (root / "THIRD_PARTY_NOTICES.txt").is_file()
    python = root / ("runtime/python.exe" if installed else ".venv/Scripts/python.exe")
    python.parent.mkdir(parents=True)
    python.touch()
    monkeypatch.setattr(guide_ui, "PROGRAM_DIR", root)
    opened, copied = [], []
    monkeypatch.setattr(guide_ui, "QDesktopServices", SimpleNamespace(openUrl=lambda url: opened.append(url) or True))
    monkeypatch.setattr(guide_ui, "QApplication", SimpleNamespace(
        clipboard=lambda: SimpleNamespace(setText=copied.append)))
    guide = guide_ui.GuideDialog("uk", startup=True)
    try:
        assert guide.tabs.tabText(0) == "Перший пошук" and guide.tabs.tabText(1) == "Джерела й ключі API"
        assert "ключі фотокаталогів не потрібні" in _page_text(guide, 0)
        assert "Для Pexafy ключ обов’язковий" in _page_text(guide, 1)
        assert guide.location.isReadOnly() and guide.location.text() == str(root)
        assert not opened and not copied
        guide.resize(470, 375)
        guide.show()
        guide.tabs.setCurrentIndex(1)
        app.processEvents()
        assert guide.tabs.currentWidget().horizontalScrollBar().maximum() == 0
        guide.dont_show_again.setChecked(True)
        choices = {b.text(): b for b in guide.findChildren(QRadioButton)}
        choices["English"].click()
        assert guide.tabs.currentIndex() == 1 and guide.dont_show_again.isChecked()
        assert guide.tabs.tabText(0) == "First search" and guide.tabs.tabText(1) == "Sources and API keys"
        assert "without photo catalog keys" in _page_text(guide, 0)
        page = _page_text(guide, 1)
        assert "Pexafy requires a key" in page and "Openverse email verified" in page
        assert "Wikimedia Commons" in page and "The Met" in page and "Windows Credential Manager" in page
        assert not re.search("[А-Яа-яіІїЇєЄ]", _page_text(guide, 0) + page)
        prefix = r".\runtime\python.exe" if installed else r".\.venv\Scripts\python.exe"
        commands = [prefix + r" tools\setup_" + option for option in
                    ("openverse.py --register", "openverse.py", "pexafy.py --save", "pexafy.py")]
        assert [label.text() for label in guide.findChildren(QLabel, "command")] == commands
        for button in guide.findChildren(QPushButton, "chip"):
            assert button.text() == "Copy"
            button.click()
            assert button.text() == "Copied" and button.accessibleName().endswith(copied[-1])
        assert copied == commands
        for command in commands:
            assert handout.count("`" + command + "`") == 2
        guide.folder_button.click()
        guide.pexafy_button.click()
        assert len(opened) == 2 and Path(opened[0].toLocalFile()) == root
        assert opened[1].toString() == "https://pexafy.com/dashboard/api-keys/create/"
        choices["Українська"].click()
        assert guide.folder_button.text() == "Відкрити папку програми"
        assert guide.tabs.tabText(1) == "Джерела й ключі API"
    finally:
        shiboken6.delete(guide)


def test_guide_does_not_offer_commands_when_setup_scripts_are_missing(app, tmp_path, monkeypatch):
    monkeypatch.setattr(guide_ui, "PROGRAM_DIR", tmp_path)
    (tmp_path / "runtime").mkdir()
    (tmp_path / "runtime" / "python.exe").touch()
    guide = guide_ui.GuideDialog("en")
    try:
        assert "missing key setup files" in _page_text(guide, 1)
        assert not guide.findChildren(QLabel, "command")
        assert not guide.findChildren(QPushButton, "chip")
    finally:
        shiboken6.delete(guide)


def test_settings_opens_the_right_tab_without_opt_in(app, monkeypatch):
    visited = []

    def show(guide):
        visited.append((guide.tabs.currentIndex(), guide.tabs.tabText(1)))
        guide.reject()

    monkeypatch.setattr(guide_ui.GuideDialog, "exec", show)
    settings = ui.SettingsDialog({"language": "uk", "search_strategy": "legacy"}, None)
    try:
        settings.guide_button.click()
        settings.language.setCurrentIndex(settings.language.findData("en"))
        settings.api_guide_button.click()
        assert visited == [(0, "Джерела й ключі API"), (1, "Sources and API keys")]
        assert not settings.public_photo_search.isChecked() and not settings.pexafy_search.isChecked()
        assert "search_strategy" not in settings.values() and not hasattr(settings, "strategy")
    finally:
        shiboken6.delete(settings)
