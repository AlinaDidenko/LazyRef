"""Public first-run defaults and localized outputs. Never use a real model or account."""

import csv
import json
from pathlib import Path
import re
from string import Formatter
from threading import Event

import pytest
import shiboken6
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QRadioButton

from lazyref import custom_priorities, guide_ui, i18n, review_identity, search_cache, ui
from lazyref.codex import CodexClient
from lazyref.exporter import export_results
from lazyref.models import Asset, Assessment, Candidate, SearchRequest
from lazyref.settings import normalize_settings


@pytest.fixture(scope="module")
def application():
    app = QApplication.instance() or QApplication([])
    ui.configure_app(app)
    return app


def test_translations_have_matching_placeholders_and_no_leftover_ui_labels():
    def fields(value):
        return sorted(field for _, field, _, _ in Formatter().parse(value) if field is not None)

    for original, translated in i18n.ENGLISH.items():
        assert translated and not re.search("[А-Яа-яіІїЇєЄґҐ]", translated), original
        assert fields(original) == fields(translated), original


def test_public_copy_starts_with_optional_services_off(application, tmp_path):
    window = ui.MainWindow()
    settings = ui.SettingsDialog({}, window)
    try:
        assert not window.api_first_active and window.api_permission is None
        assert not window.current_search_request().artistic_nudity
        for box in (settings.public_photo_search, settings.pexafy_search,
                    settings.museum_photos, settings.museum_art, settings.artistic_nudity):
            assert not box.isChecked()
        clean, _ = normalize_settings({"artistic_nudity": "yes"}, tmp_path)
        assert clean["artistic_nudity"] is False
        opted_in, _ = normalize_settings({"artistic_nudity": True}, tmp_path)
        assert opted_in["artistic_nudity"] is True
    finally:
        shiboken6.delete(settings)
        shiboken6.delete(window)


def test_english_guide_matches_all_three_actual_modes_and_works_after_restart(application):
    window = ui.MainWindow()
    guide = guide_ui.GuideDialog("uk", window, startup=True)
    guide.language_changed.connect(lambda language: window.apply_settings({"language": language}))
    try:
        next(b for b in guide.findChildren(QRadioButton) if b.text() == "English").click()
        text = "\n".join(label.text() for label in guide.tabs.widget(0).findChildren(QLabel))
        assert not re.search("[А-Яа-яіІїЇєЄґҐ]", text)
        for label in ("codex --version", "codex login", "Ctrl+Enter", "sources.csv", "Pending reviews"):
            assert label in text
        for index in range(window.provider.count()):
            window.provider.setCurrentIndex(index)
            assert window.provider.currentText() in text
            assert window.search.text().rstrip(" →") in text
        assert guide.cli_button.toolTip() == "https://developers.openai.com/codex/cli/"
        assert window.api_button.text() == "Codex · API off"
        window.save_settings()
    finally:
        shiboken6.delete(window)
    reopened = ui.MainWindow()
    try:
        assert reopened.ui_text.language == "en"
        assert reopened.provider.itemText(0) == "By description"
    finally:
        shiboken6.delete(reopened)


@pytest.mark.parametrize("profile", ["strict", "pose", "custom"])
@pytest.mark.parametrize("guide", ["none", "pose", "visual"])
@pytest.mark.parametrize("verify", [False, True])
def test_output_language_applies_only_to_instructions(profile, guide, verify):
    client = CodexClient.__new__(CodexClient)
    text = "A chair with a Ukrainian pattern"
    pic = None if guide == "none" else Path("sample.png")
    mode = "visual" if guide == "visual" else "pose"
    criterion = {"id": "c1", "label": "Chair", "kind": "subject", "priority": "required", "keywords": ["chair"]}
    prompts = []

    class Collected(Exception):
        pass

    def capture(prompt, *args, **kwargs):
        prompts.append(prompt)
        raise Collected

    client.request = capture
    for language, target, avoid in (("en", "English", "Ukrainian"), ("uk", "Ukrainian", None)):
        with i18n.message_language(language):
            with pytest.raises(Collected):
                client.plan(text, Event(), pic, profile, mode)
            with pytest.raises(Collected):
                client.assess(text, [], Event(), [criterion], pic, profile, verify, mode)
            for prompt in prompts[-2:]:
                assert text in prompt
                instructions = prompt.replace(text, "")
                assert target in instructions
                if avoid:
                    assert avoid not in instructions
                    assert " a English" not in instructions
    assert i18n.current_language() == "uk"


def test_locale_separates_new_cache_entries_and_preserves_saved_reviews(tmp_path):
    request = SearchRequest("A simple chair", 2, tmp_path, model="test-model")
    plan = {"criteria": []}
    uk = search_cache.task_key(request)
    review = review_identity.context_key(request, plan, None)
    with i18n.message_language("en"):
        assert search_cache.task_key(request) != uk
        assert review_identity.context_key(request, plan, None) == review
        with i18n.message_language("uk"):
            assert search_cache.task_key(request) == uk
        assert i18n.current_language() == "en"
    assert search_cache.task_key(request) == uk


def test_english_manifest_and_csv_keep_source_text_unchanged(tmp_path):
    path = tmp_path / "input.jpg"
    path.write_bytes(b"synthetic photo copy")
    source = Candidate("img", "Стілець", page_url="https://example.org/picture",
                       creator="=example", license="CC0")
    assessment = Assessment("photo", "high", 93, "Side view", [], [])
    asset = Asset(source, path, path, 1400, 900, assessment=assessment)
    request = SearchRequest("Ukrainian design", 1, tmp_path)
    stats = {"access_links": [{"title": "Стілець", "url": "https://example.org/picture",
                               "source": "example.org", "reason": "sign-in required"}]}
    with i18n.message_language("en"):
        folder, saved = export_results(request, [asset], {}, stats)
    assert len(saved) == 1
    with (folder / "sources.csv").open("r", encoding="utf-8-sig", newline="") as stream:
        headers, row = list(csv.reader(stream))
    assert headers[:4] == ["File", "Source", "Creator", "License"]
    assert row[2] == "'=example" and row[10] == source.title
    assert "Authenticity" in row[8]
    with (folder / "access_links.csv").open("r", encoding="utf-8-sig", newline="") as stream:
        assert next(csv.reader(stream)) == ["Title", "Link", "Source", "Status"]
    doc = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert doc["description"] == request.description
    for text in (doc["authenticity_note"], doc["license_note"], doc["search_profile"]["label"]):
        assert not re.search("[А-Яа-яіІїЇєЄґҐ]", text)
    folder, _ = export_results(request, [asset], {}, {})
    assert (folder / "sources.csv").read_text(encoding="utf-8-sig").startswith("Файл,Джерело,")


def test_custom_priority_label_and_combined_error_are_localized():
    with i18n.message_language("en"):
        plan = custom_priorities.approved_plan([
            {"id": "c1", "kind": "subject", "priority": "required", "label": "Стілець", "keywords": ["chair"]}
        ])
        assert plan["summary"] == "Custom priorities: Стілець"
        assert i18n.translate("Фото завелике.\nUnexpected detail\nНекоректна збережена оцінка.") == (
            "The photo is too large.\nUnexpected detail\nInvalid saved assessment.")


def test_incomplete_manual_links_can_be_opened_and_exported(application, tmp_path, monkeypatch):
    links = [{"url": "https://example.org/study"},
             {"url": "https://example.org/two", "title": "Second", "source": None,
              "reason": "потрібен вхід або перевірка доступу"}]
    window = ui.MainWindow()
    window.apply_settings({"language": "en"})
    opened = []
    monkeypatch.setattr(ui, "open_source_url", opened.append)
    dialog = ui.AccessLinksDialog(links, window)
    try:
        buttons = [b for b in dialog.findChildren(QPushButton) if b.text() == "Open source page"]
        assert len(buttons) == 2
        buttons[0].click()
        assert opened == [links[0]["url"]]
        text = [w.text() for w in dialog.findChildren(QLabel)]
        assert "example.org" in text and "Photo unavailable." in text
        assert "sign-in or access check required" in text
        with i18n.message_language("en"):
            folder, _ = export_results(SearchRequest("A photo", 1, tmp_path), [], {}, {"access_links": links})
        with (folder / "access_links.csv").open("r", encoding="utf-8-sig", newline="") as stream:
            _, first, second = list(csv.reader(stream))
        assert first == ["example.org", links[0]["url"], "example.org", "Photo unavailable."]
        assert second[0] == "Second" and second[-1] == "sign-in or access check required"
    finally:
        shiboken6.delete(window)
