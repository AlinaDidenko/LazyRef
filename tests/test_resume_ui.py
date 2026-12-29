"""Resume through visible controls, without a real search or model call."""

from threading import get_ident
from time import monotonic

import pytest
import shiboken6
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from lazyref import ui
from lazyref.library import image_record
from lazyref.models import Asset, Candidate
from test_review_condition_reuse import RecordingClient, create_session, rating_for
from test_visual_reference import guide_file


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    window = ui.MainWindow()
    window.show()
    yield window
    if window.worker and window.worker.isRunning():
        window.worker.cancel.set()
        assert window.worker.wait(3000)
    app.processEvents()
    window.close()
    shiboken6.delete(window)


def finish(window):
    deadline = monotonic() + 5
    while not window.worker.wait(20) and monotonic() < deadline:
        QApplication.processEvents()
    assert window.worker.wait(100)
    QApplication.processEvents()


def test_restart_resumes_saved_candidates_via_visible_action(window, tmp_path, monkeypatch):
    session = create_session(tmp_path)
    session.data["statistics"] = {"partial_search": True, "warnings": ["Partial search", "Old warning"]}
    session.save()
    window.settings["output_dir"] = str(session.request().output_dir)
    window.close()
    scans, labels, model = [], [], RecordingClient()
    original = ui.list_pending

    def scan(*args):
        scans.append(get_ident())
        return original(*args)

    monkeypatch.setattr(ui, "list_pending", scan)
    monkeypatch.setattr("lazyref.retry_analysis.CodexClient", lambda *a, **k: model)
    reopened = ui.MainWindow()
    reopened.show()
    try:
        assert not scans and reopened.pending_reviews_button.isVisible() and not reopened.retry_button.isVisible()
        reopened.choose_library_image(image_record(guide_file(tmp_path), tmp_path, "reference"))
        deadline = monotonic() + 4

        def resume():
            dialog = QApplication.activeModalWidget()
            if isinstance(dialog, ui.PendingReviewsDialog) and dialog.items.count():
                labels.append(dialog.items.item(0).text())
                dialog.items.setCurrentRow(0)
                dialog.resume.click()
            elif monotonic() < deadline:
                QTimer.singleShot(20, resume)
            elif dialog:
                dialog.reject()

        QTimer.singleShot(0, resume)
        reopened.pending_reviews_button.click()
        assert len(scans) == 1 and scans[0] != get_ident()
        assert "Оцінено 0 із 1" in labels[0] and "fixture-model" in labels[0]
        assert reopened.selected_library_image is None and not reopened.input_image_row.isVisible()
        assert reopened.worker and not reopened.pending_reviews_button.isEnabled()
        finish(reopened)
        assert reopened.pending_reviews_button.isEnabled()
        assert [call[1] for call in model.calls] == [["photo"]]
        assert "Partial search" in reopened.details.toPlainText()
        assert "Old warning" not in reopened.details.toPlainText()
        assert "Неповний пошук" in reopened.info_button.text()
    finally:
        if reopened.worker and reopened.worker.isRunning():
            reopened.worker.cancel.set()
            assert reopened.worker.wait(3000)
        reopened.close()
        shiboken6.delete(reopened)


def partially_reviewed(tmp_path):
    session = create_session(tmp_path)
    saved = session.request(model="gpt-6.3-astra", reasoning_effort="low")
    session.prepare_analysis(saved)
    session.complete(session.assets(request=saved), {"photo": rating_for(session.data["plan"]["criteria"])},
                     saved.search_profile, context=session.context(saved))
    image = tmp_path / "photo.jpg"
    session.add(Asset(Candidate("second", "Second", page_url="https://photos.invalid/second"),
                      image, image, 200, 200), 2)
    return session


@pytest.mark.parametrize("model, label", [("gpt-6.3-astra", "Astra 6.3"), ("", "Use Codex default")])
def test_pending_list_uses_effective_model_and_saved_counts(window, tmp_path, model, label):
    session = partially_reviewed(tmp_path)
    session.prepare_analysis(session.request(model=model, reasoning_effort="low"))
    window.apply_settings({"language": "en"})
    dialog = ui.PendingReviewsDialog(tmp_path / "results", window)
    try:
        assert dialog.worker.wait(3000)
        QApplication.processEvents()
        text = dialog.items.item(0).text()
        assert label in text and "fixture-model" not in text
        assert "Reviewed 1 of 2" in text and "1 awaiting review" in text
    finally:
        dialog.close()
        shiboken6.delete(dialog)


@pytest.mark.parametrize("selection", ["saved", "current", "cancel", "more"])
def test_retry_discloses_counts_before_spending_and_preserves_saved_model(
        window, tmp_path, monkeypatch, selection):
    session = partially_reviewed(tmp_path)
    if selection == "more":
        session.data["request"]["description"] = "Updated task description"
        session.save()
    before = session.path.read_bytes()
    window.apply_settings({"language": "en", "reasoning_effort": "low" if selection == "more" else "high"})
    window.set_retry(session.path, 1)
    model, clients, prompts = RecordingClient(), [], []

    def client(path, model_id, *, reasoning_effort):
        clients.append((model_id, reasoning_effort))
        return model

    def answer(dialog):
        buttons = {button.text(): button for button in dialog.buttons()}
        prompts.append((dialog.text(), dialog.defaultButton().text(), list(buttons), list(clients)))
        button = {"saved": dialog.defaultButton(), "current": buttons.get("Current High · 2 to review")}
        (button.get(selection) or dialog.escapeButton()).click()

    monkeypatch.setattr("lazyref.retry_analysis.CodexClient", client)
    monkeypatch.setattr(QMessageBox, "exec", answer)
    window.retry_button.click()
    finish(window)
    assert len(prompts) == 1
    text, default, buttons, calls_before_choice = prompts[0]
    assert "Astra 6.3" in text and not calls_before_choice
    assert default == ("Saved Low · 2 to review" if selection == "more" else "Saved Low · 1 to review")
    assert ("Current High · 2 to review" in buttons) == (selection != "more")
    if selection in {"cancel", "more"}:
        assert not clients and session.path.read_bytes() == before
        assert window.retry_button.isEnabled()
    else:
        assert clients == [("gpt-6.3-astra", "low" if selection == "saved" else "high")]
        assert [call[1] for call in model.calls] == ([["second"]] if selection == "saved" else [["photo", "second"]])
        assert window.reasoning.value() == "high"


def test_image_input_is_visible_until_cleared_or_mode_changes(window, tmp_path):
    item = image_record(guide_file(tmp_path), tmp_path, "reference", description="A seated person")
    window.choose_library_image(item)
    window.info_button.setChecked(False)
    assert window.input_image_row.isVisible() and item.path.name in window.input_name.text()
    assert not window.input_thumbnail.pixmap().isNull()
    assert window.current_search_request().reference_image == item.path
    window.clear_image_button.click()
    assert item.path.exists() and not window.input_image_row.isVisible()
    assert window.current_search_request().reference_image is None
    window.choose_library_image(item)
    window.provider.setCurrentIndex(window.provider.findData("agent"))
    assert not window.input_image_row.isVisible() and window.guide_banner.isHidden()
    assert "Зображення готове" not in window.empty_title.text()
    window.provider.setCurrentIndex(window.provider.findData("image_reference"))
    assert window.selected_library_image is None and window.current_search_request().reference_image is None
