"""Вікно LazyRef. Тривалий пошук працює в QThread, не блокуючи кнопки."""

import json
import os
from copy import deepcopy
from dataclasses import replace
from functools import partial
from pathlib import Path
from threading import Event

from PySide6.QtCore import QElapsedTimer, Qt, QThread, Signal, Slot, QUrl, QTimer, QSignalBlocker, QSize
from PySide6.QtGui import QKeySequence, QShortcut, QDesktopServices, QFontDatabase, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
    QStackedWidget, QVBoxLayout, QWidget)

from .models import MUSEUM_PHOTOS, Asset, Cancelled, SearchRequest, check_cancel
from . import __version__
from .pipeline import SearchPipeline
from .photo_history import AUTO_DESCRIPTION
from .selection_ui import CollectionView, ModePicker, describe_selection
from .generation import GenerationRequest, GenerationResult, ReferenceGenerator, load_generation
from .guide_ui import GuideDialog
from .i18n import DEFAULT_LANGUAGE, message_language
from .usage import format_usage_report
from .review_session import ReviewSession, list_pending
from .retry_analysis import retry_review
from .reasoning import DEFAULT_REASONING_EFFORT, REASONING_CHOICES, REASONING_LABELS, reasoning_group, selected_reasoning
from .urls import manual_link_details, remote_url
from .library_ui import LibraryDialog, ThumbnailCache, attach_image_actions, show_error
from .library import image_record
from .paths import PROGRAM_DIR, data_directory
from . import api_access
from .api_ui import CreditDialog
from .result_board import ResultBoard, SearchActivity
from .studio_art import CardText, EmptyArt, Photo, decorate, icon
from .studio_theme import STYLE
from .organization_ui import FavoriteButton, OrganizationController
from .settings import load_settings
from .settings_ui import ReferenceCount, SettingsDialog
from .ui_text import UiText, plain_label as label, text_for

ROOT = data_directory(PROGRAM_DIR)
SETTINGS = ROOT / ".lazyref" / "settings.json"

# Display only. The profile metadata in priorities.py is part of the existing
# model prompts and review records. Renaming a control must not change either.
PROFILE_TITLES = {"strict": "Усі деталі", "pose": "Поза й ракурс", "custom": "Власні пріоритети"}

MODEL_CHOICES = (
    ("З налаштувань Codex", ""),
    ("Sol 6", "gpt-6-sol"),
    ("Sol 6.1", "gpt-6.1-sol"),
    ("Sol 6.2", "gpt-6.2-sol"),
    ("Astra 6", "gpt-6-astra"),
    ("Astra 6.2", "gpt-6.2-astra"),
    ("Astra 6.3", "gpt-6.3-astra"),
    ("Terra 6.1", "gpt-6.1-terra"),
    ("Luna 6", "gpt-6-luna"),
)


def model_label(value):
    return next((title for title, model in MODEL_CHOICES if model == value), value)

def open_source_url(url):
    """Зовнішні дані ніколи не запускають локальні/спеціальні URI handlers."""
    try:
        return QDesktopServices.openUrl(QUrl(remote_url(url)))
    except ValueError:
        return False


def app_icon() -> QIcon:
    return QIcon(str(PROGRAM_DIR / "LazyRef.ico"))


class ModelPicker(QComboBox):
    """Людські назви в списку, точні ідентифікатори у виклику Codex."""
    def __init__(self, value="", parent=None, *, text=None):
        super().__init__(parent)
        self.ui_text = text or text_for(self)
        for title, model in MODEL_CHOICES:
            self.ui_text.add_item(self, title, model)
        self.set_value(value)
        self.setMinimumWidth(160)
        self.currentIndexChanged.connect(self.update_tooltip)
        self.update_tooltip()

    def value(self):
        return self.currentData() or ""

    def set_value(self, value):
        value = (value or "").strip()
        index = self.findData(value)
        if index < 0:
            # Не підміняємо власну модель зі старих налаштувань.
            self.addItem(value, value)
            index = self.count() - 1
        self.setCurrentIndex(index)

    def update_tooltip(self):
        model = self.value()
        self.ui_text.set(self, "setToolTip", "{model}" if model else "LazyRef використовує модель із налаштувань Codex.",
                         model=model)


class ReasoningPicker(QComboBox):
    def __init__(self, search_model, settings, parent=None, *, text=None):
        super().__init__(parent)
        tr = text or text_for(self)
        for title, effort in REASONING_CHOICES:
            self.addItem(title, effort)
        self.search_model = search_model
        self._group = reasoning_group(search_model.value())
        self._levels = dict(settings.get("reasoning_by_model", {}))
        self.set_value(settings.get("reasoning_effort", self._levels.get(self._group)))
        search_model.currentIndexChanged.connect(self.select_model)
        tr.set(self, "setAccessibleName", "Рівень міркування")
        self.setMinimumWidth(120)
        tr.set(self, "setToolTip", "Рівень для пошуку й генерації. Sol 6.2 та Astra 6.3 починають із Medium і запам’ятовують вибір окремо.")

    def select_model(self):
        group = reasoning_group(self.search_model.value())
        if group != self._group:
            self._levels[self._group] = self.value()
            self._group = group
            # The search model signal already saves both controls together.
            with QSignalBlocker(self):
                self.set_value(self._levels.get(group, DEFAULT_REASONING_EFFORT))

    def preferences(self):
        return {"reasoning_effort": self.value(),
                "reasoning_by_model": {**self._levels, self._group: self.value()}}

    def apply_preferences(self, values):
        self.select_model()
        if "reasoning_by_model" in values:
            self._levels = dict(values["reasoning_by_model"])
        if "reasoning_effort" in values:
            self.set_value(values["reasoning_effort"])

    def value(self):
        return self.currentData()

    def set_value(self, value):
        self.setCurrentIndex(self.findData(selected_reasoning(value)))


class SearchWorker(QThread):
    status = Signal(str)
    progress = Signal(int)
    preview_ready = Signal(object)
    activity = Signal(str, object)
    completed = Signal(object)
    long_wait = Signal(bool)
    plan_ready = Signal(object)

    def __init__(self, request, *, language=DEFAULT_LANGUAGE):
        super().__init__()
        self.request = request
        self.language = language
        self.cancel = Event()
        self.plan_answer = Event()
        self.plan_choice = None

    def edit_plan(self, draft, cancel):
        self.plan_answer.clear()
        self.plan_choice = None
        self.plan_ready.emit(draft)
        while not self.plan_answer.wait(0.1):
            check_cancel(cancel)
        check_cancel(cancel)
        return self.plan_choice

    def submit_plan(self, choices):
        self.plan_choice = deepcopy(choices)
        self.plan_answer.set()

    def run(self):
        try:
            with message_language(self.language), \
                    api_access.for_action(getattr(self, "api_permission", None), self.status.emit):
                result = SearchPipeline(wait_changed=self.long_wait.emit, plan_editor=self.edit_plan,
                                        on_preview=self.preview_ready.emit, on_activity=self.activity.emit).run(
                    self.request, self.cancel, self.status.emit, self.progress.emit)
        except Exception as exc:
            from .models import SearchResult
            result = SearchResult(None, [], self.request.count, error=str(exc),
                search_profile=self.request.search_profile, search_strategy=self.request.search_strategy,
                verify_sources=self.request.verify_sources)
        self.completed.emit(result)


class ReviewWorker(QThread):
    status = Signal(str)
    progress = Signal(int)
    completed = Signal(object)
    long_wait = Signal(bool)
    prepared = Signal(object, int, bool)
    choice_requested = Signal(object, int, object)

    def __init__(self, path, codex_path="", reasoning_effort=DEFAULT_REASONING_EFFORT, *,
                 save_only=False, expected_pending=None, language=DEFAULT_LANGUAGE):
        super().__init__()
        self.path, self.codex_path = path, codex_path
        self.reasoning_effort = reasoning_effort
        self.save_only = save_only
        self.expected_pending = expected_pending
        self.language = language
        self.cancel = Event()
        self.answered = Event()
        self.use_current = None

    def choose_effort(self, saved, remaining, other_count):
        self.choice_requested.emit(saved, remaining, other_count)
        while not self.answered.wait(0.1):
            check_cancel(self.cancel)
        return self.use_current

    def run(self):
        try:
            with message_language(self.language), \
                    api_access.for_action(getattr(self, "api_permission", None), self.status.emit):
                result = retry_review(self.path, self.cancel, self.status.emit, self.progress.emit,
                                      codex_path=self.codex_path, reasoning_effort=self.reasoning_effort,
                                      wait_changed=self.long_wait.emit, save_only=self.save_only,
                                      prepared=self.prepared.emit, choose_effort=self.choose_effort,
                                      expected_pending=self.expected_pending)
        except Exception as exc:
            from .models import SearchResult
            result = SearchResult(None, [], 0, error=str(exc), cancelled=isinstance(exc, Cancelled))
            try:
                session = ReviewSession.load_metadata(self.path)
                result.requested = session.data["request"]["count"]
                result.search_profile = session.data["request"]["search_profile"]
                result.verify_sources = session.data["request"].get("verify_sources", True)
                result.retry_path, result.pending_review = session.path, session.pending_count
                result.export_pending = session.export_pending
            except (OSError, ValueError, KeyError, TypeError):
                pass
        self.completed.emit(result)


class PendingReviewsWorker(QThread):
    def __init__(self, output_dir, parent):
        super().__init__(parent)
        self.output_dir = output_dir
        self.cancel = Event()
        self.sessions = []

    def run(self):
        self.sessions = list_pending(self.output_dir, self.cancel)


class PendingReviewsDialog(QDialog):
    def __init__(self, output_dir, parent=None):
        super().__init__(parent)
        tr = text_for(self)
        self.selected_path = None
        self.selected_save_only = None
        self.selected_count = None
        self.setWindowTitle(tr("Збережені кандидати та добірки"))
        self.resize(750, 470)
        layout = QVBoxLayout(self)
        layout.addWidget(tr.label("Продовжити аналіз фото", "title"))
        layout.addWidget(tr.label("Збережений опис, пріоритети й зразок залишаються тими самими. "
            "Спочатку перевіримо фото й відновимо готові оцінки у фоні. "
            "Якщо всі оцінки готові, повторюється лише збереження файлів.", "muted", True))
        self.items = QListWidget()
        layout.addWidget(self.items, 1)
        self.status = tr.label("Шукаю незавершені добірки…", "muted", True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.browse = tr.button("Відкрити review.json…")
        self.browse.setEnabled(False)
        self.browse.clicked.connect(lambda: self.choose_file(output_dir))
        buttons.addWidget(self.browse)
        buttons.addStretch()
        cancel = tr.button("Закрити")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.resume = tr.button("Продовжити")
        self.resume.setObjectName("primary")
        self.resume.setEnabled(False)
        self.resume.clicked.connect(self.choose_current)
        self.items.currentItemChanged.connect(lambda item, previous: self.resume.setEnabled(item is not None))
        buttons.addWidget(self.resume)
        layout.addLayout(buttons)
        self.worker = PendingReviewsWorker(output_dir, self)
        self.worker.finished.connect(self.list_ready)
        self.worker.start()

    def list_ready(self):
        from datetime import datetime
        if self.worker.cancel.is_set():
            super().reject()
            return
        tr = text_for(self)
        for session in self.worker.sessions:
            request = session.data["request"]
            date = datetime.fromisoformat(session.data["created_at"]).astimezone().strftime("%d.%m %H:%M")
            pending = session.pending_count
            state = tr("очікує перевірки: {count}", count=pending) if pending else tr("очікує збереження")
            profile = tr(PROFILE_TITLES[request["search_profile"]])
            settings = session.data.get("analysis_settings", request)
            model = tr(model_label(settings["model"] if isinstance(settings["model"], str) else ""))
            total = len(session.data["assets"])
            reviewed = tr("Оцінено {count} із {total}", count=total - pending, total=total)
            item = QListWidgetItem(f"{date} · {profile} · {model}\n{reviewed} · {state}\n" + request["description"][:150])
            item.setData(Qt.ItemDataRole.UserRole, str(session.path))
            item.setData(Qt.ItemDataRole.UserRole + 1, pending)
            self.items.addItem(item)
        self.worker.sessions.clear()
        self.browse.setEnabled(True)
        self.status.setText(tr("У цій папці немає незавершених оцінок або добірок, що очікують збереження."))
        self.status.setVisible(not self.items.count())

    def reject(self):
        if self.worker.isRunning():
            self.worker.cancel.set()
        else:
            super().reject()

    def choose_current(self):
        if self.items.currentItem():
            self.selected_path = Path(self.items.currentItem().data(Qt.ItemDataRole.UserRole))
            self.selected_count = self.items.currentItem().data(Qt.ItemDataRole.UserRole + 1)
            self.selected_save_only = True if self.selected_count == 0 else None
            self.accept()

    def choose_file(self, output_dir):
        tr = text_for(self)
        path, _ = QFileDialog.getOpenFileName(self, tr("Обери збережений аналіз"),
            str(Path(output_dir) / "_sessions"), tr("Аналіз LazyRef (review.json)"))
        if path:
            self.selected_path = Path(path)
            self.selected_save_only = None
            self.accept()


class UsageDialog(QDialog):
    def __init__(self, data, path=None, parent=None):
        super().__init__(parent)
        tr = text_for(self)
        self.setWindowTitle(tr("Токени"))
        self.resize(740, 580)
        self.setMinimumSize(550, 380)
        layout = QVBoxLayout(self)
        layout.addWidget(tr.label("Облік токенів", "title"))
        self.report = QPlainTextEdit(format_usage_report(data, language=tr.language))
        self.report.setReadOnly(True)
        layout.addWidget(self.report, 1)
        row = QHBoxLayout()
        if path:
            open_report = tr.button("Відкрити файл звіту")
            open_report.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))))
            row.addWidget(open_report)
        row.addStretch()
        close = tr.button("Закрити")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        layout.addLayout(row)


class GenerationWorker(SearchWorker):
    def run(self):
        try:
            with message_language(self.language), \
                    api_access.for_action(getattr(self, "api_permission", None), self.status.emit):
                self.result = ReferenceGenerator().run(self.request, self.cancel, self.status.emit, self.progress.emit)
        except Exception as exc:
            self.result = GenerationResult(None, requested=self.request.count, error=str(exc))
        # Показуємо вибір після finished: попередній QThread уже безпечно завершений.


class GeneratedCard(QFrame):
    def __init__(self, path, index, choose, parent=None, *, on_deleted=None, can_delete=lambda: True,
                 on_search=None, on_created=None, description="", organizer=None):
        super().__init__(parent)
        tr = text_for(self)
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        header = QHBoxLayout()
        header.addWidget(tr.label("ШІ-ЗРАЗОК ПОЗИ · ВАРІАНТ {index}", "approx", index=index), 1)
        layout.addLayout(header)
        preview = QLabel()
        preview.setFixedHeight(240)
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview.setPixmap(QPixmap(str(path)).scaled(320, 240, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
        layout.addWidget(preview)
        enlarge = tr.button("Відкрити зразок")
        enlarge.setObjectName("ghost")
        enlarge.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))))
        layout.addWidget(enlarge)
        self.choose = tr.button("Шукати фото з цією позою  →")
        tr.set(self.choose, "setAccessibleName", "Обрати ШІ-варіант {index}", index=index)
        self.choose.clicked.connect(lambda: choose(path))
        layout.addWidget(self.choose)
        self.file_path = Path(path)
        self.file_actions = attach_image_actions(self, preview, path, on_deleted, can_delete,
            kind="generated", description=description, on_search=on_search, on_created=on_created, workspace=ROOT, organizer=organizer)
        if self.file_actions:
            self.favorite_button = FavoriteButton(self.file_actions.item, self.file_actions.organizer, self, can_delete)
            header.addWidget(self.favorite_button)


class AccessLinksDialog(QDialog):
    def __init__(self, links, parent):
        super().__init__(parent)
        tr = text_for(self)
        self.setWindowTitle(tr("Посилання для ручного перегляду"))
        self.resize(720, 600)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addWidget(tr.label("Роботи з обмеженим доступом", "title"))
        layout.addWidget(tr.label("Ці зображення не завантажені й не оцінені. Відкрий сторінку джерела у своєму браузері. Сайт може попросити увійти.", "muted", True))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        rows = QVBoxLayout(content)
        for link in links:
            card = QFrame()
            card.setObjectName("card")
            row = QVBoxLayout(card)
            title, _, reason = manual_link_details(link)
            row.addWidget(label(title, "section", True))
            row.addWidget(tr.label(reason, "muted", True))
            host = QUrl(link["url"]).host().lower().removeprefix("www.")
            button = tr.button("Відкрити на DeviantArt" if host == "deviantart.com" else "Відкрити сторінку джерела")
            button.setToolTip(link["url"])
            button.clicked.connect(lambda checked=False, url=link["url"]: open_source_url(url))
            row.addWidget(button)
            rows.addWidget(card)
        rows.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.button(QDialogButtonBox.StandardButton.Close).setText(tr("Закрити"))
        close.rejected.connect(self.reject)
        layout.addWidget(close)


class ImageCard(QFrame):
    def __init__(self, asset: Asset, index: int, *, on_deleted=None, can_delete=lambda: True,
                 on_search=None, on_created=None, description="", organizer=None, preliminary=False, parent=None):
        super().__init__(parent)
        tr = text_for(self)
        self.setObjectName("card")
        self.asset = asset
        self.setMinimumWidth(225)
        self.setMaximumWidth(490)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(11, 10, 11, 12)
        layout.setSpacing(6)
        picture_path = asset.preview if preliminary else asset.path
        self.picture = picture = Photo(picture_path, self)
        picture.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        picture.setFixedHeight(182 if preliminary else 213)
        tr.set(picture, "setToolTip", "Зображення можна відкрити кнопкою нижче.")
        row = QHBoxLayout()
        row.setSpacing(7)
        self.number = label(f"{index:02d}", "muted")
        row.addWidget(self.number)
        close = asset.is_close
        badge = tr.label("Близький збіг" if close else "Часткова альтернатива", "badge" if close else "approx")
        row.addWidget(badge, alignment=Qt.AlignmentFlag.AlignVCenter)
        row.addStretch()
        layout.addLayout(row)
        layout.addWidget(picture)
        self.file_path = asset.path
        self.file_actions = None
        if not preliminary:
            self.file_actions = attach_image_actions(self, picture, asset.path, on_deleted, can_delete,
                description=description, on_search=on_search, on_created=on_created, workspace=ROOT, organizer=organizer,
                review_owned=asset.review_owned)
        if self.file_actions:
            self.favorite_button = FavoriteButton(self.file_actions.item, self.file_actions.organizer, self, can_delete)
            row.addWidget(self.favorite_button)
        details = QHBoxLayout()
        details.addWidget(label(f"{asset.width} × {asset.height}", "dimensions"))
        details.setSpacing(12)
        if not asset.assessment.verify_sources:
            check = CardText(name="unverified")
            tr.set(check, "setText", "Походження не перевірено")
            tr.set(check, "setToolTip", "Походження не перевірено")
            details.addWidget(check, 1)
        layout.addLayout(details)
        if asset.candidate.is_museum_art or asset.candidate.provider in MUSEUM_PHOTOS:
            category = "Твір мистецтва" if asset.candidate.is_museum_art else "Архівне фото"
            kind, _, date = asset.candidate.description.partition(" · ")
            medium = {"Painting": "Живопис", "Drawing": "Рисунок", "Sculpture": "Скульптура"}.get(kind)
            layout.addWidget(tr.label(lambda t: " · ".join(filter(None, (t(category), t(medium) if medium else "", date))),
                                      "badge", True))
            artwork = CardText(asset.candidate.title)
            artwork.setToolTip(asset.candidate.title)
            layout.addWidget(artwork)
        title = CardText(asset.candidate.source, "section")
        title.setToolTip(asset.candidate.source)
        layout.addWidget(title)
        if asset.candidate.creator:
            author = CardText()
            tr.set(author, "setText", "Автор · {creator}" if asset.candidate.is_museum_art else "Фото: {creator}",
                   creator=asset.candidate.creator)
            author.setToolTip(asset.candidate.license)
            layout.addWidget(author)
        reason = CardText(asset.assessment.reason, lines=3)
        reason.setStyleSheet("font-size: 13px;")
        tr.set(reason, "setToolTip", "{reason}\n\nВідмінності: {misses}", reason=asset.assessment.reason,
               misses="; ".join(asset.assessment.misses))
        layout.addWidget(reason)
        if asset.assessment.unmet_criteria:
            missing = CardText(name="unverified", lines=2)
            for setter in ("setText", "setToolTip"):
                tr.set(missing, setter, "Не підтверджено: {criteria}",
                       criteria="; ".join(asset.assessment.unmet_criteria))
            layout.addWidget(missing)
        if asset.assessment.unmet_preferences:
            different = CardText(lines=2)
            different.setStyleSheet("font-size: 12px;")
            for setter in ("setText", "setToolTip"):
                tr.set(different, setter, "Відмінності в деталях: {details}",
                       details="; ".join(asset.assessment.unmet_preferences))
            layout.addWidget(different)
        row = QHBoxLayout()
        row.setSpacing(5)
        open_file = tr.button("Відкрити зображення" if asset.candidate.is_museum_art else "Відкрити фото")
        open_file.setStyleSheet("padding: 7px 8px; font-size: 13px;")
        open_file.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(asset.path))))
        row.addWidget(open_file)
        if asset.candidate.page_url:
            source = tr.button("Джерело")
            source.setObjectName("ghost")
            decorate(source, "link", size=14)
            source.setStyleSheet("padding: 6px 3px; font-size: 13px;")
            if asset.candidate.source_notes:
                tr.set(source, "setToolTip", "{notes}\nВідомості джерела не гарантують автентичність.",
                       notes=asset.candidate.source_notes)
            source.clicked.connect(lambda: open_source_url(asset.candidate.page_url))
            row.addWidget(source)
        if preliminary:
            # Keep both buttons directly below the photo even for long notes.
            layout.insertLayout(2, row)
            layout.addStretch(1)
        else:
            layout.addStretch(1)
            layout.addLayout(row)


def _search_time(tr, seconds):
    if seconds < 1:
        return tr("менш як 1 с")
    minutes, seconds = divmod(round(seconds), 60)
    if minutes:
        return tr("{minutes} хв {seconds} с", minutes=minutes, seconds=seconds)
    return tr("{seconds} с", seconds=seconds)


def format_result_summary(tr, result, close_count, request):
    count = len(result.assets)
    if count:
        text = tr("Близьких: {close} · часткових: {partial} · запитано: {requested} · оцінено: {examined}",
                  close=close_count, partial=count - close_count, requested=result.requested, examined=result.examined)
    else:
        text = tr("Збережено {count} із {requested} · оцінено {examined} · повторів {duplicates}",
                  count=count, requested=result.requested, examined=result.examined, duplicates=result.duplicates)
    if result.access_links:
        text += tr(" · посилань без фото: {count}", count=len(result.access_links))
    if result.cancelled:
        text = tr("Пошук зупинено.") + " " + text
    if result.error:
        text = tr("Пошук не завершено.") + " " + text
    elif result.partial_search:
        text = tr("Пошук неповний.") + " " + text
    lines = [text]
    if result.elapsed_seconds is not None:
        total = _search_time(tr, result.elapsed_seconds)
        if result.first_result_seconds is not None:
            lines.append(tr("До першого результату — {first} · увесь пошук — {total}",
                            first=_search_time(tr, result.first_result_seconds), total=total))
        else:
            lines.append(tr("Тривалість пошуку — {total}", total=total))
    if result.pose_compared:
        lines.append(tr("Порівняно позу зразка з {count} фото. Замін у добірці — {changed}.",
                        count=result.pose_compared, changed=result.pose_changes))
    elif result.pose_changes:
        lines.append(tr("За позою на зразку уточнено вибір {count} фото.", count=result.pose_changes))
    elif result.pose_status == "guide_inconclusive":
        lines.append(tr("На зразку замало надійних орієнтирів для порівняння пози. Застосовано звичайний відбір."))
    elif result.pose_status == "ready" and result.examined:
        lines.append(tr("На знайдених фото замало видимих орієнтирів для порівняння пози."))
    elif result.pose_status == "pending":
        lines.append(tr("Щоб не затримувати пошук, добірку збережено до завершення порівняння поз."))
    elif result.pose_status == "unavailable":
        lines.append(tr("Локальне порівняння поз недоступне. Застосовано звичайний відбір."))
    if request and request.only_new:
        lines.append(tr("Тільки нові фото · пропущено з попередніх добірок — {count}.", count=result.previously_shown))
    elif request and request.continuation:
        lines.append(tr("Пропущено фото з попередніх добірок цієї серії — {count}.", count=result.previously_shown))
    if result.search_strategy == "wide":
        lines.append(tr("Кандидатів: {discovered} · відбір мініатюр: {screened} · оцінок із кешу: {reused}",
                        discovered=result.discovered, screened=result.screened, reused=result.reused_assessments))
    lines.append(tr("Перевірка джерела: {state}",
                    state="ON" if result.verify_sources else tr("OFF · Походження не перевірено")))
    if result.enhanced_dedup or result.high_quality_only:
        filters = tr("Посилений відсів повторів: {dedup} · повторів: {duplicates} · Висока роздільність: {quality}",
                     dedup="ON" if result.enhanced_dedup else "OFF", duplicates=result.duplicates,
                     quality="ON" if result.high_quality_only else "OFF")
        if result.high_quality_only:
            filters += tr(" · замалих фото відсіяно: {count}", count=result.low_resolution_rejected)
        lines.append(filters)
    profile = tr("Пріоритети: {profile}", profile=tr(PROFILE_TITLES[result.search_profile]))
    if request is not None:
        model = tr("Модель цієї спроби: {model} · {effort}", model=tr(model_label(request.model)),
                   effort=REASONING_LABELS[request.reasoning_effort])
        profile = model + " · " + profile
    lines.append(profile)
    return "\n".join(lines)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowIcon(app_icon())
        available = self.screen().availableGeometry()
        self.resize(min(1320, available.width()-30), min(882, available.height()-50))
        self.setMinimumSize(980, 600)
        self.setAcceptDrops(True)
        self.worker = None
        self._busy = False
        self.api_permission = None
        self.api_preference = api_access.ApiPreference(SETTINGS.with_name("api-first"))
        self.api_timer = QTimer(self)
        self.api_timer.setSingleShot(True)
        self.api_timer.timeout.connect(self.clear_api_permission)
        self.organizer = OrganizationController(ROOT, self)
        self.generation_result = None
        self.selected_library_image = None
        self.usage_data = {}
        self.usage_path = None
        self.retry_path = None
        self.pending_review = 0
        self.export_pending = False
        self.generation_search_request = None
        self.last_search_request = None
        self.last_continuation = None
        self.last_folder = None
        self.priorities_dialog = None
        self.access_links = []
        self.close_when_done = False
        self.loaded_settings = load_settings(SETTINGS, ROOT)
        self.settings = self.loaded_settings.data
        tr = self.ui_text = UiText(self.settings.get("language", DEFAULT_LANGUAGE))
        tr.set(self, "setWindowTitle", "LazyRef Hybrid — фотореференси для художників")
        # Оновлюємо тільки старий типовий ліміт; інші свідомо вибрані значення зберігаємо.
        if self.settings.get("search_revision", 1) < 2:
            if self.settings.get("candidate_limit", 24) == 24:
                self.settings["candidate_limit"] = 72
            self.settings["search_revision"] = 2
        self.settings.setdefault("artistic_nudity", False)
        self.settings.setdefault("search_strategy", "wide")
        self.settings.setdefault("output_dir", str(ROOT / "references"))
        # До 0.6.0 одна модель керувала обома етапами. Зберігаємо цей вибір при міграції.
        self.settings.setdefault("generation_model", self.settings.get("model", ""))
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(22, 14, 22, 16)
        outer.setSpacing(16)
        header = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(QSize(35, 35), self.devicePixelRatioF()))
        header.addWidget(logo)
        header.addSpacing(7)
        header.addWidget(label("LazyRef Hybrid", "brand"))
        header.addSpacing(9)
        self.api_button = tr.button("Codex · API вимкнено")
        self.api_button.setObjectName("creditRoute")
        decorate(self.api_button, "lock", "#acd0bd", 14)
        self.api_button.clicked.connect(self.choose_credit_route)
        self.update_credit_route()
        header.addWidget(self.api_button)
        header.addStretch()
        self.library_button = tr.button("Галереї")
        self.library_button.setObjectName("navigation")
        decorate(self.library_button, "library")
        tr.set(self.library_button, "setToolTip", "Усі збережені референси й ШІ-зображення, включно з архівами")
        self.library_button.clicked.connect(self.open_library)
        header.addWidget(self.library_button)
        self.pending_reviews_button = tr.button("Незавершені добірки")
        self.pending_reviews_button.setObjectName("navigation")
        decorate(self.pending_reviews_button, "history")
        tr.set(self.pending_reviews_button, "setToolTip", "Продовжити аналіз або збереження фото без нового пошуку.")
        self.pending_reviews_button.clicked.connect(self.open_pending_reviews)
        header.addWidget(self.pending_reviews_button)
        self.folder_button = tr.button("Відкрити папку")
        self.folder_button.setObjectName("navigation")
        decorate(self.folder_button, "folder")
        tr.set(self.folder_button, "setToolTip", "Відкрити папку поточної добірки; до першого пошуку — папку збереження")
        self.folder_button.clicked.connect(self.open_folder)
        header.addWidget(self.folder_button)
        settings = tr.button("Налаштування")
        settings.setObjectName("navigation")
        decorate(settings, "settings")
        settings.clicked.connect(self.edit_settings)
        self.settings_button = settings
        header.addWidget(settings)
        outer.addLayout(header)
        body = QHBoxLayout()
        body.setSpacing(21)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        self.sidebar = sidebar
        sidebar.setFixedWidth(342)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        fields = QWidget()
        fields.setObjectName("sidebarFields")
        left = QVBoxLayout(fields)
        left.setContentsMargins(18, 17, 15, 10)
        left.setSpacing(8)
        left.addWidget(tr.label("Новий пошук", "panelTitle", True))
        left.addSpacing(3)
        left.addWidget(tr.label("За чим шукати", "fieldLabel"))
        self.provider = QComboBox()
        self.provider.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        tr.add_item(self.provider, "За описом", "agent")
        tr.add_item(self.provider, "За ШІ-зразком", "agent_reference")
        tr.add_item(self.provider, "За зображенням", "image_reference")
        for i, symbol in enumerate(("search", "image", "import")):
            self.provider.setItemIcon(i, icon(symbol))
        self.provider.currentIndexChanged.connect(self.source_changed)
        tr.set(self.provider, "setAccessibleName", "За чим шукати")
        left.addWidget(self.provider)
        import_row = QHBoxLayout()
        self.pick_image_button = tr.button("З галереї")
        decorate(self.pick_image_button, "library")
        tr.set(self.pick_image_button, "setToolTip", "Обрати зображення з галереї")
        self.pick_image_button.clicked.connect(self.open_library)
        import_row.addWidget(self.pick_image_button)
        self.import_image_button = tr.button("З комп’ютера")
        decorate(self.import_image_button, "import")
        tr.set(self.import_image_button, "setToolTip", "Обрати фото з комп’ютера")
        self.import_image_button.clicked.connect(self.import_image)
        import_row.addWidget(self.import_image_button)
        left.addLayout(import_row)
        self.prompt_label = tr.label("Опис референсу", "fieldLabel")
        left.addWidget(self.prompt_label)
        self.description = QPlainTextEdit()
        tr.set(self.description, "setAccessibleName", "Опис референсу")
        tr.set(self.description, "setPlaceholderText", "Чоловік навпочіпки, корпус у ¾, руки витягнуті до камери біля підлоги…")
        self.description.setMinimumHeight(89)
        self.description.setMaximumHeight(99)
        self.description.setTabChangesFocus(True)
        left.addWidget(self.description)
        self.description.setAcceptDrops(False)
        left.addWidget(tr.label("Добірка", "fieldLabel"))
        self.selection_mode = ModePicker(tr, self.settings.get("selection_mode", "more"))
        tr.set(self.selection_mode, "setAccessibleName", "Режим добірки")
        left.addWidget(self.selection_mode)
        self.count = ReferenceCount()
        self.count.setRange(1, 40)
        self.count.setValue(6)
        self.count.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tr.set(self.count, "setAccessibleName", "Кількість референсів")
        count_row = QHBoxLayout()
        count_label = tr.label("Кількість фото", "fieldLabel")
        tr.set(count_label, "setToolTip", "Скільки близьких збігів шукати. Ширша добірка доповнюється вже оціненими фото.")
        count_row.addWidget(count_label, 1)
        self.count.setFixedWidth(56)
        minus = QPushButton("−")
        plus = QPushButton("+")
        minus.setFixedWidth(36)
        plus.setFixedWidth(36)
        tr.set(minus, "setAccessibleName", "Менше референсів")
        tr.set(plus, "setAccessibleName", "Більше референсів")
        minus.clicked.connect(self.count.stepDown)
        plus.clicked.connect(self.count.stepUp)
        count_row.addWidget(minus)
        count_row.addWidget(self.count)
        count_row.addWidget(plus)
        self.count_buttons = (minus, plus)
        left.addLayout(count_row)
        self.selection_hint = tr.label("", "muted", True)
        self.selection_hint.setStyleSheet("font-size:12px;")
        left.addWidget(self.selection_hint)
        self.selection_mode.changed.connect(lambda: describe_selection(self))
        self.count.valueChanged.connect(lambda: describe_selection(self))
        describe_selection(self)
        self.only_new = QCheckBox()
        tr.set(self.only_new, "setText", "Тільки нові фото")
        tr.set(self.only_new, "setToolTip",
               "Пропускати видані фото для того самого опису та зразка в цій папці, навіть після перезапуску. "
               "Якщо вимкнути, повтори дозволено. Нові добірки теж запам’ятовуються.")
        self.only_new.setChecked(self.settings.get("only_new", True))
        left.addWidget(self.only_new)
        self.generation_model_row = QWidget()
        self.generation_model_row.setObjectName("generationRow")
        generation_model_layout = QVBoxLayout(self.generation_model_row)
        generation_model_layout.setContentsMargins(0, 0, 0, 0)
        generation_model_layout.addWidget(tr.label("Модель генерації ШІ-зразків"))
        self.generation_model = ModelPicker(self.settings["generation_model"], text=tr)
        tr.set(self.generation_model, "setAccessibleName", "Модель генерації ШІ-зразків")
        generation_model_layout.addWidget(self.generation_model)
        generation_model_hint = tr.label("Модель для створення зразків. Модель пошуку обирай над галереєю.", "muted", True)
        generation_model_hint.setStyleSheet("font-size:12px;")
        generation_model_layout.addWidget(generation_model_hint)
        left.addWidget(self.generation_model_row)
        self.generation_row = QWidget()
        self.generation_row.setObjectName("generationRow")
        generation_layout = QHBoxLayout(self.generation_row)
        generation_layout.setContentsMargins(0, 0, 0, 0)
        generation_layout.addWidget(tr.label("ШІ-варіантів", wrap=True), 1)
        self.generation_count = ReferenceCount()
        self.generation_count.setRange(1, 8)
        self.generation_count.setValue(max(1, min(8, self.settings.get("generation_count", 3))))
        tr.set(self.generation_count, "setAccessibleName", "Кількість ШІ-варіантів")
        self.generation_count.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.generation_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.generation_count.setFixedWidth(58)
        fewer = QPushButton("−")
        more = QPushButton("+")
        fewer.setFixedWidth(38)
        more.setFixedWidth(38)
        tr.set(fewer, "setAccessibleName", "Менше ШІ-варіантів")
        tr.set(more, "setAccessibleName", "Більше ШІ-варіантів")
        fewer.clicked.connect(self.generation_count.stepDown)
        more.clicked.connect(self.generation_count.stepUp)
        generation_layout.addWidget(fewer)
        generation_layout.addWidget(self.generation_count)
        generation_layout.addWidget(more)
        left.addWidget(self.generation_row)
        self.open_generation_button = tr.button("Відкрити ШІ-зразки")
        tr.set(self.open_generation_button, "setToolTip", "Відкрити збережену добірку без повторної генерації")
        self.open_generation_button.clicked.connect(self.open_saved_generation)
        left.addWidget(tr.label("Що обов’язково має збігатися", "fieldLabel"))
        self.search_profile = QComboBox()
        for key, title in PROFILE_TITLES.items():
            tr.add_item(self.search_profile, title, key)
        tr.set(self.search_profile, "setAccessibleName", "Що обов’язково має збігатися")
        self.search_profile.setCurrentIndex(max(0, self.search_profile.findData(self.settings.get("search_profile", "strict"))))
        left.addWidget(self.search_profile)
        self.profile_hint = label("", "muted", True)
        self.profile_hint.setStyleSheet("font-size:12px;")
        left.addWidget(self.profile_hint)
        self.search_profile.currentIndexChanged.connect(self.profile_changed)
        self.profile_changed()
        self.verify_sources = QPushButton()
        self.verify_sources.setCheckable(True)
        self.verify_sources.setObjectName("verify")
        self.verify_sources.setChecked(self.settings.get("verify_sources", True) is not False)
        tr.set(self.verify_sources, "setAccessibleName", "Перевірка джерела ON OFF")
        tr.set(self.verify_sources, "setToolTip", "ON: перевіряти походження й ознаки генерації. OFF: оцінювати позу; джерело необов’язкове, результати неперевірені.")
        self.verification_hint = label("", "muted", True)
        self.verification_hint.setStyleSheet("font-size:12px;")
        self.verify_sources.toggled.connect(self.verification_changed)
        self.verification_changed()
        left.addWidget(self.verify_sources)
        left.addWidget(self.verification_hint)
        self.source_hint = label("", "muted", True)
        self.source_hint.setStyleSheet("font-size:12px;")
        left.addWidget(self.source_hint)
        left.addStretch()
        form_scroll = QScrollArea()
        self.form_scroll = form_scroll
        form_scroll.setWidgetResizable(True)
        form_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        form_scroll.setWidget(fields)
        sidebar_layout.addWidget(form_scroll, 1)
        actions = QVBoxLayout()
        actions.setContentsMargins(18, 3, 18, 15)
        actions.setSpacing(8)
        # Keep the next input visible even when the form or result details are scrolled away.
        self.input_image_row = QWidget()
        self.input_image_row.setObjectName("inputImage")
        input_layout = QHBoxLayout(self.input_image_row)
        input_layout.setContentsMargins(0, 0, 0, 0)
        self.input_thumbnail = QLabel()
        self.input_thumbnail.setFixedSize(54, 54)
        input_layout.addWidget(self.input_thumbnail)
        self.input_name = label("", "muted", True)
        self.input_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        input_layout.addWidget(self.input_name, 1)
        self.clear_image_button = tr.button("Прибрати")
        self.clear_image_button.setObjectName("chip")
        tr.set(self.clear_image_button, "setToolTip", "Зняти вибір зображення. Файл залишиться в галереї.")
        self.clear_image_button.clicked.connect(self.clear_input_image)
        input_layout.addWidget(self.clear_image_button)
        self.input_image_row.hide()
        actions.addWidget(self.input_image_row)
        self.pexafy_mode = QComboBox()
        tr.set(self.pexafy_mode, "setAccessibleName", "Що надіслати в Pexafy")
        tr.add_item(self.pexafy_mode, "Pexafy · лише опис", "text")
        tr.add_item(self.pexafy_mode, "Pexafy · лише фото", "image")
        tr.add_item(self.pexafy_mode, "Pexafy · фото й опис", "combined")
        self.pexafy_notice = tr.label("У Pexafy буде надіслано зменшену копію зразка без метаданих.", "muted", True)
        self.pexafy_notice.setStyleSheet("font-size:12px;")
        self.pexafy_mode.currentIndexChanged.connect(self.update_pexafy_notice)
        actions.addWidget(self.pexafy_mode)
        actions.addWidget(self.pexafy_notice)
        self.search = tr.button("Знайти референси  →")
        self.search.setObjectName("primary")
        self.search.clicked.connect(self.start_search)
        tr.set(self.search, "setToolTip", "Почати пошук · Ctrl+Enter")
        actions.addWidget(self.search)
        actions.addWidget(self.open_generation_button)
        self.stop = tr.button("Зупинити пошук")
        self.stop.setObjectName("stop")
        decorate(self.stop, "stop", "#ffcab9")
        self.stop.clicked.connect(self.cancel_search)
        self.stop.hide()
        actions.addWidget(self.stop)
        cloud_note = tr.label("Описи й зображення обробляються у хмарі.", "muted", True)
        cloud_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cloud_note.setStyleSheet("font-size:12px;")
        actions.addWidget(cloud_note)
        sidebar_layout.addLayout(actions)
        left_column = QVBoxLayout()
        left_column.setSpacing(7)
        left_column.addWidget(sidebar, 1)
        logo.setToolTip("LazyRef Hybrid  ·  " + __version__)
        body.addLayout(left_column)
        right = QVBoxLayout()
        right.setSpacing(9)
        model_row = QHBoxLayout()
        self.gallery_title = tr.label("Референси", "title")
        model_row.addWidget(self.gallery_title, 1)
        self.model_button = QPushButton()
        self.model_button.setObjectName("modelSummary")
        self.model_button.setCheckable(True)
        model_row.addWidget(self.model_button)
        right.addLayout(model_row)
        self.model_panel = QFrame()
        self.model_panel.setObjectName("modelPanel")
        chooser = QGridLayout(self.model_panel)
        chooser.setContentsMargins(14, 10, 14, 14)
        chooser.setVerticalSpacing(4)
        chooser.setHorizontalSpacing(12)
        chooser.addWidget(tr.label("Модель пошуку", "fieldLabel"), 0, 0)
        chooser.addWidget(tr.label("Рівень міркування", "fieldLabel"), 0, 1)
        self.search_model = ModelPicker(self.settings.get("model", ""), text=tr)
        tr.set(self.search_model, "setAccessibleName", "Модель пошуку")
        chooser.addWidget(self.search_model, 1, 0)
        self.reasoning = ReasoningPicker(self.search_model, self.settings, text=tr)
        self.settings["reasoning_effort"] = self.reasoning.value()
        chooser.addWidget(self.reasoning, 1, 1)
        chooser.setColumnStretch(0, 2)
        chooser.setColumnStretch(1, 1)
        self.model_panel.hide()
        right.addWidget(self.model_panel)
        self.model_button.toggled.connect(self.toggle_models)
        escape = QShortcut(QKeySequence("Esc"), self.model_panel)
        escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        escape.activated.connect(lambda: self.model_button.setChecked(False))
        self.update_model_button()
        self.more_search_button = tr.button("Знайти ще")
        tr.set(self.more_search_button, "setToolTip", "Інші фото за тими ж умовами. Уже показані в цій серії кадри не займають місць у новій добірці.")
        self.more_search_button.clicked.connect(self.find_more)
        self.repeat_search_button = tr.button("Повторити пошук")
        tr.set(self.repeat_search_button, "setToolTip", "Новий пошук обраною моделлю й рівнем міркування за попереднім описом і зразком. Попередня добірка залишається у своїй папці.")
        self.repeat_search_button.clicked.connect(self.repeat_last_search)
        self.repeat_search_button.hide()
        self.more_search_button.hide()
        decorate(self.repeat_search_button, "refresh")
        decorate(self.more_search_button, "more")
        self.repeat_search_button.setObjectName("ghost")
        self.info_title = "Інформація про пошук"
        self.info_button = QPushButton()
        self.info_button.setObjectName("ghost")
        self.info_button.setCheckable(True)
        tr.set(self.info_button, "setAccessibleName", "Розгорнути або згорнути інформацію про пошук")
        self.info_button.toggled.connect(self.toggle_search_info)
        self.info_button.hide()
        info_bar = QHBoxLayout()
        info_bar.addWidget(self.info_button)
        info_bar.addStretch()
        info_bar.addWidget(self.repeat_search_button)
        info_bar.addWidget(self.more_search_button)
        right.addLayout(info_bar)
        self.info_content = QWidget()
        self.info_content.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        info_layout = QVBoxLayout(self.info_content)
        info_layout.setContentsMargins(0, 0, 0, 0)
        info_layout.setSpacing(10)
        self.info_content.hide()
        self.toggle_search_info(False)
        right.addWidget(self.info_content)
        self.repeat_hint = tr.label("«Повторити пошук» використовує попередній опис і зразок. Режим та «Тільки нові фото» обери ліворуч.", "muted", True)
        self.repeat_hint.setStyleSheet("font-size:12px;")
        self.repeat_hint.hide()
        info_layout.addWidget(self.repeat_hint)
        self.subtitle = label("", "muted", True)
        self.subtitle.hide()
        info_layout.addWidget(self.subtitle)
        self.long_wait_panel = QFrame()
        self.long_wait_panel.setObjectName("longWait")
        self.long_wait_panel.setStyleSheet("QFrame#longWait { border: 1px solid #9d854c; border-radius: 10px; background: #283027; }")
        wait_layout = QHBoxLayout(self.long_wait_panel)
        wait_text = QVBoxLayout()
        wait_text.addWidget(tr.label("Це займе більше часу. Хочете перервати пошук?", "section", True))
        wait_text.addWidget(tr.label("Очікування триває. Автоматична зупинка — після 500 секунд поточного виклику.", "muted", True))
        wait_layout.addLayout(wait_text, 1)
        self.long_wait_stop = tr.button("Перервати пошук")
        self.long_wait_stop.clicked.connect(self.cancel_search)
        wait_layout.addWidget(self.long_wait_stop)
        self.long_wait_panel.hide()
        right.addWidget(self.long_wait_panel)
        self.retry_row = QWidget()
        retry_layout = QHBoxLayout(self.retry_row)
        retry_layout.setContentsMargins(0, 0, 0, 0)
        self.retry_button = tr.button("Повторити аналіз")
        self.retry_button.setObjectName("primary")
        self.retry_button.clicked.connect(self.retry_current_review)
        retry_layout.addWidget(self.retry_button)
        self.retry_hint = label("", "muted", True)
        retry_layout.addWidget(self.retry_hint, 1)
        self.retry_row.hide()
        right.addWidget(self.retry_row)
        self.guide_banner = QWidget()
        guide_layout = QHBoxLayout(self.guide_banner)
        guide_layout.setContentsMargins(0, 0, 0, 0)
        self.guide_thumbnail = QLabel()
        self.guide_thumbnail.setFixedSize(65, 65)
        guide_layout.addWidget(self.guide_thumbnail)
        self.guide_caption = tr.label("Обраний зразок\nУ добірці нижче — знайдені референси.", "muted", True)
        guide_layout.addWidget(self.guide_caption, 1)
        self.variants_button = tr.button("Обрати інший зразок")
        self.variants_button.clicked.connect(lambda: self.show_generated(self.generation_result))
        guide_layout.addWidget(self.variants_button)
        self.guide_banner.hide()
        info_layout.addWidget(self.guide_banner)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.gallery = QWidget()
        self.grid = QGridLayout(self.gallery)
        self.grid.setContentsMargins(0, 10, 5, 10)
        self.grid.setSpacing(12)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(self.gallery)
        # Лише одна сторінка видима: підказка, очікування або результати.
        self.content = QStackedWidget()
        self.content.addWidget(self.scroll)
        self.blank = QWidget()
        waiting = QVBoxLayout(self.blank)
        waiting.setSpacing(9)
        waiting.addStretch(1)
        self.activity = SearchActivity(tr)
        waiting.addWidget(self.activity, 7)
        self.waiting_title = tr.label("Триває пошук…", "panelTitle", True)
        self.waiting_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        waiting.addWidget(self.waiting_title)
        self.waiting_caption = tr.label("Перші результати з’являться тут.", "muted", True)
        self.waiting_caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        waiting.addWidget(self.waiting_caption)
        waiting.addStretch(1)
        self.content.addWidget(self.blank)
        self.empty = QFrame()
        self.empty.setObjectName("home")
        empty_layout = QVBoxLayout(self.empty)
        empty_layout.setContentsMargins(15, 16, 15, 16)
        empty_layout.setSpacing(9)
        empty_layout.addStretch(1)
        self.empty_art = EmptyArt()
        self.empty_art.setObjectName("emptyArt")
        empty_layout.addWidget(self.empty_art, 2)
        self.sample_photo = Photo(parent=self.empty, target=(1040, 740))
        self.sample_photo.setMinimumHeight(90)
        self.sample_photo.hide()
        empty_layout.addWidget(self.sample_photo, 5)
        empty_title = tr.label("З чого почнемо?", "title", True)
        self.empty_title = empty_title
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(empty_title)
        caption = tr.label("Опиши позу ліворуч або перетягни сюди фото.\nКопія фото збережеться в галереї.", "muted", True)
        self.empty_caption = caption
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(caption)
        self.home_actions = QWidget()
        self.home_actions.setObjectName("emptyActions")
        intro = QHBoxLayout(self.home_actions)
        intro.setContentsMargins(0, 9, 0, 6)
        intro.setSpacing(9)
        intro.addStretch()
        self.home_import = tr.button("Обрати фото")
        self.home_import.setObjectName("upload")
        decorate(self.home_import, "import", "#c5eeb3")
        self.home_import.clicked.connect(self.import_image)
        tr.set(self.home_import, "setToolTip", "Обрати фото з комп’ютера · Ctrl+O")
        self.home_library = tr.button("З галереї")
        decorate(self.home_library, "library")
        self.home_library.clicked.connect(self.open_library)
        intro.addWidget(self.home_import)
        intro.addWidget(self.home_library)
        intro.addStretch()
        empty_layout.addWidget(self.home_actions)
        self.empty_examples = QWidget()
        self.empty_examples.setObjectName("emptyExamples")
        examples = QHBoxLayout(self.empty_examples)
        examples.setContentsMargins(0, 0, 0, 0)
        examples.addStretch()
        for text, prompt in [("Поза навпочіпки", "Людина сидить навпочіпки, видно все тіло, ракурс збоку"), ("Руки в перспективі", "Людина простягає руку до камери, кисть на передньому плані")]:
            button = tr.button(text)
            button.setObjectName("chip")
            button.clicked.connect(lambda checked=False, p=prompt: self.description.setPlainText(tr(p)))
            examples.addWidget(button)
        examples.addStretch()
        empty_layout.addWidget(self.empty_examples)
        empty_layout.addStretch(1)
        self.content.addWidget(self.empty)
        self.content.setCurrentWidget(self.empty)
        self.preview_worker = None
        self.preview_banner = tr.label("", "previewBanner", True)
        self.preview_banner.hide()
        right.addWidget(self.preview_banner)
        self.reviewed = None
        self.reviewed_button = tr.button("Інші перевірені фото")
        self.reviewed_button.setObjectName("ghost")
        tr.set(self.reviewed_button, "setToolTip", "Переглянути більше відібраних кадрів без повторного пошуку або звернення до Codex.")
        self.reviewed_button.clicked.connect(self.open_reviewed)
        self.reviewed_button.hide()
        self.collection_view = CollectionView(self)
        right.addWidget(self.collection_view)
        self.board = ResultBoard(self, right, open_source_url)
        right.addWidget(self.content, 1)
        self.status = tr.label("Готова до пошуку", "muted", True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status.setMaximumHeight(42)
        status_line = QHBoxLayout()
        status_line.addWidget(self.status, 1)
        self.elapsed = label("", "time")
        status_line.addWidget(self.elapsed)
        self.search_clock = QElapsedTimer()
        self.clock_timer = QTimer(self)
        self.clock_timer.setInterval(500)
        self.clock_timer.timeout.connect(self.update_elapsed)
        right.addLayout(status_line)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setValue(0)
        right.addWidget(self.progress)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(115)
        self.details.hide()
        right.addWidget(self.details)
        self.details_button = tr.button("Показати перебіг пошуку")
        self.details_button.setObjectName("ghost")
        decorate(self.details_button, "log")
        self.details_button.clicked.connect(self.toggle_details)
        report_buttons = QHBoxLayout()
        report_buttons.addWidget(self.details_button)
        self.usage_button = tr.button("Токени")
        self.usage_button.setObjectName("ghost")
        self.usage_button.setEnabled(False)
        decorate(self.usage_button, "token")
        self.usage_button.clicked.connect(self.show_usage)
        report_buttons.addWidget(self.usage_button)
        provenance_note = tr.label("Оцінка ШІ не є підтвердженням походження фото.", "muted", True)
        provenance_note.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        provenance_note.setStyleSheet("font-size:12px;")
        report_buttons.addWidget(provenance_note, 1)
        right.addLayout(report_buttons)
        self.access_links_button = tr.button("Посилання для ручного перегляду")
        self.access_links_button.setObjectName("ghost")
        self.access_links_button.clicked.connect(self.show_access_links)
        self.access_links_button.hide()
        right.addWidget(self.access_links_button, alignment=Qt.AlignmentFlag.AlignLeft)
        body.addLayout(right, 1)
        outer.addLayout(body, 1)
        self.source_changed()
        for shortcut, button in (("Ctrl+O", self.import_image_button), ("Ctrl+G", self.library_button),
                                 ("Ctrl+,", self.settings_button), ("Ctrl+Return", self.search),
                                 ("Ctrl+Enter", self.search)):
            QShortcut(QKeySequence(shortcut), self, activated=button.click)
        self.search_model.currentIndexChanged.connect(self.execution_settings_changed)
        self.generation_model.currentIndexChanged.connect(self.execution_settings_changed)
        self.reasoning.currentIndexChanged.connect(self.execution_settings_changed)
        if self.loaded_settings.warning:
            self.log(self.loaded_settings.warning)
            self.show_details()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "settings_button"):
            compact = self.width() < 1130
            if compact != getattr(self, "_small_header", None):
                self._small_header = compact
                tr = self.ui_text
                tr.set(self.folder_button, "setText", "Папка" if compact else "Відкрити папку")
                tr.set(self.pending_reviews_button, "setText", "Незавершені" if compact else "Незавершені добірки")
                self.sidebar.setFixedWidth(340 if compact else 350)
                for btn in (self.library_button, self.pending_reviews_button, self.folder_button, self.settings_button):
                    btn.setStyleSheet("padding: 7px 5px;" if compact else "")

    def source_changed(self):
        tr = self.ui_text
        provider = self.provider.currentData()
        if provider != "image_reference" and self.selected_library_image:
            self.clear_input_image()
        self.generation_row.setVisible(provider == "agent_reference")
        self.generation_model_row.setVisible(provider == "agent_reference")
        self.open_generation_button.setVisible(provider == "agent_reference")
        self.pick_image_button.setVisible(provider == "image_reference")
        self.import_image_button.setVisible(provider == "image_reference")
        tr.set(self.search, "setText",
               "Створити ШІ-варіанти  →" if provider == "agent_reference" else "Знайти референси  →")
        hint = ("Створи ШІ-варіанти, обери позу й шукай референси через Codex." if provider == "agent_reference" else
                "Обери фото з комп’ютера або галереї та опиши, що потрібно знайти. Власне фото збережеться в галереї як копія." if provider == "image_reference" else
                "Codex шукає зображення у вебі за описом." if self.pexafy_enabled() else
                "Codex шукає зображення у вебі за описом. Окремі бібліотеки й API-ключі не потрібні.")
        active = []
        if self.public_photo_search_enabled():
            active.extend(("Wikimedia Commons", "Openverse"))
        if self.pexafy_enabled():
            active.append("Pexafy")
        collections = self.museum_choices()
        for key, name in (("museum_photos", "Архівні фотографії"), ("museum_art", "Твори мистецтва")):
            if collections[key]:
                active.append(tr(name))
        sources = " · ".join(active)
        self.source_hint.setVisible(bool(sources))
        self.reset_pexafy_mode()
        hint = (tr(hint) + " " + sources).strip()
        self.provider.setToolTip(hint)
        self.source_hint.setToolTip(hint)
        self.source_hint.setText(sources)
        tr.set(self.prompt_label, "setText", "Опис за бажанням"
               if provider == "image_reference" else "Опис референсу")

    def verification_changed(self):
        enabled = self.verify_sources.isChecked()
        self.ui_text.set(self.verify_sources, "setText", "Перевірка джерела: {state}", state="ON" if enabled else "OFF")
        decorate(self.verify_sources, "security", "#bceba0" if enabled else "#eac28c")
        self.ui_text.set(self.verification_hint, "setText",
                         "Перевірка походження та фотографічності." if enabled else
                         "Лише відповідність пози. Походження не перевірено.")

    def profile_changed(self):
        self.ui_text.set(self.profile_hint, "setToolTip",
            "Перед пошуком з’явиться список умов: обери обов’язкові, бажані й ті, що можна не враховувати."
            if self.search_profile.currentData() == "custom" else
            "Важливі людина, поза, опора й ракурс. Одяг та оточення можуть відрізнятися."
            if self.search_profile.currentData() == "pose" else
            "Поза, ракурс, одяг і сцена з опису обов’язкові.")

        self.ui_text.set(self.profile_hint, "setText",
            "Перед пошуком обери, які умови обов’язкові."
            if self.search_profile.currentData() == "custom" else
            "Головне — поза, ракурс і точки опори."
            if self.search_profile.currentData() == "pose" else
            "Усі деталі з опису обов’язкові.")

    def show_access_links(self):
        AccessLinksDialog(self.access_links, self).exec()

    def toggle_models(self, visible):
        self.model_panel.setVisible(visible)
        self.update_model_button()
        if visible:
            self.search_model.setFocus()
        elif self.model_button.isEnabled():
            self.model_button.setFocus()

    def update_model_button(self):
        tr = self.ui_text
        name = self.search_model.currentText() if self.search_model.value() else tr("Модель Codex")
        effort = self.reasoning.currentText()
        brief = self.model_button.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, 170)
        arrow = "▴" if self.model_button.isChecked() else "▾"
        self.model_button.setText(f"{brief.replace('&', '&&')}  ·  {effort}    {arrow}")
        caption = tr("Модель пошуку й рівень міркування")
        self.model_button.setAccessibleName(f"{caption} · {name} · {effort}")
        self.model_button.setToolTip(f"{caption}\n{name} · {effort}")

    def update_credit_route(self):
        tr = self.ui_text
        once = self.api_permission is not None and self.api_permission.ready
        self.api_first_active = self.api_preference.active
        if self.api_first_active:
            title = "API → Codex · завжди"
            hint = "Кожен запуск починається з API. Натисни, щоб повернутися до Codex."
        elif once:
            title = "API → Codex · 1 запуск"
            hint = "Наступний запуск почнеться з API. Натисни, щоб вимкнути."
        elif self.api_preference.saved:
            title = "Codex · API вимкнено"
            hint = "Збережений вибір недоступний. Натисни, щоб перевірити ключ і вибрати режим."
        else:
            title = "Codex · API вимкнено"
            hint = "Захист увімкнено. Ключ API не використовується. Натисни, щоб переглянути умови."
        tr.set(self.api_button, "setText", title)
        tr.set(self.api_button, "setToolTip", hint)
        self.api_button.setProperty("armed", self.api_first_active or once)
        self.api_button.style().unpolish(self.api_button)
        self.api_button.style().polish(self.api_button)

    def choose_credit_route(self):
        if self._busy:
            return
        if self.api_permission is not None:
            self.clear_api_permission()
            return
        if self.api_first_active:
            self.forget_api_preference()
            self.update_credit_route()
            return
        dialog = CreditDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if dialog.permission is not None and dialog.remember.isChecked():
                try:
                    self.api_preference.remember(dialog.permission)
                except (OSError, ValueError):
                    QMessageBox.warning(self, self.ui_text("Використання API"), self.ui_text(
                        "Не вдалося зберегти режим API. Перевір ключ і доступ до папки налаштувань."))
            else:
                self.forget_api_preference()
                if dialog.permission is not None:
                    self.api_permission = dialog.permission
                    self.api_timer.start(api_access.CONFIRM_SECONDS * 1000)
        self.update_credit_route()
        dialog.deleteLater()

    def forget_api_preference(self):
        if self.api_preference.saved:
            try:
                self.api_preference.forget()
            except OSError:
                QMessageBox.warning(self, self.ui_text("Використання API"), self.ui_text(
                    "API вимкнено у цьому вікні. Не вдалося видалити збережений вибір. "
                    "Перевір режим після перезапуску."))

    def clear_api_permission(self):
        if self.api_permission is not None:
            self.api_permission.revoke()
        self.api_permission = None
        self.api_timer.stop()
        self.update_credit_route()

    def take_api_permission(self, *, save_only=False):
        if save_only:
            return None
        if self.api_permission is not None:
            permission, self.api_permission = self.api_permission, None
            self.api_timer.stop()
            self.ui_text.set(self.api_button, "setText", "API → Codex · 1 запуск")
            self.ui_text.set(self.api_button, "setToolTip", "Одноразовий режим API. Подробиці в обліку токенів.")
            return permission
        if not self.api_first_active:
            return None
        permission = self.api_preference.confirmation()
        if permission is None:
            self.update_credit_route()
        return permission

    def edit_settings(self):
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.apply_settings(dialog.values())
        dialog.deleteLater()

    def show_startup_guide(self):
        if self.settings.get("hide_startup_guide", False):
            return
        guide = GuideDialog(self.ui_text.language, self, startup=True)
        guide.language_changed.connect(lambda language: self.apply_settings({"language": language}))
        guide.exec()
        if guide.dont_show_again.isChecked():
            self.settings["hide_startup_guide"] = True
            self.save_settings()
        guide.deleteLater()

    def apply_settings(self, values):
        self.settings.update(values)
        with QSignalBlocker(self.search_model), QSignalBlocker(self.generation_model), QSignalBlocker(self.reasoning):
            self.search_model.set_value(self.settings.get("model", ""))
            self.generation_model.set_value(self.settings.get("generation_model", ""))
            self.reasoning.apply_preferences(values)
        self.settings.update(self.reasoning.preferences())
        self.ui_text.apply_language(self.settings.get("language", DEFAULT_LANGUAGE), self)
        self.board.refresh_favorites()
        self.search_model.update_tooltip()
        self.generation_model.update_tooltip()
        self.update_model_button()
        self.save_settings()
        self.source_changed()

    def execution_settings_changed(self):
        self.settings.update(model=self.search_model.value(), generation_model=self.generation_model.value(),
                             **self.reasoning.preferences())
        self.update_model_button()
        self.save_settings()

    def save_settings(self):
        data = {k: v for k, v in self.settings.items() if not k.endswith("_key") and k != "remember_api_keys"}
        data["generation_count"] = self.generation_count.value()
        data["search_profile"] = self.search_profile.currentData()
        data["selection_mode"] = self.selection_mode.currentData()
        data["only_new"] = self.only_new.isChecked()
        data["verify_sources"] = self.verify_sources.isChecked()
        roots = self.settings.get("library_roots", [])
        roots = [p for p in roots if isinstance(p, str) and p.strip()] if isinstance(roots, list) else []
        if self.settings["output_dir"].strip():
            roots.append(str(Path(self.settings["output_dir"]).expanduser().absolute()))
        data["library_roots"] = list(dict.fromkeys(roots))
        self.settings["library_roots"] = data["library_roots"]
        try:
            SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            previous_backup = self.loaded_settings.backup_path
            self.loaded_settings.preserve_original(SETTINGS)
            temporary = SETTINGS.with_suffix(".tmp")
            temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(SETTINGS)
            if self.loaded_settings.backup_path and previous_backup is None:
                self.log("Початкові налаштування збережено: {path}", path=self.loaded_settings.backup_path)
        except (OSError, UnicodeError):
            self.log("Не вдалося зберегти налаштування; поточний пошук доступний.")

    def public_photo_search_enabled(self):
        return (self.settings.get("search_strategy", "wide") == "wide"
                and self.settings.get("public_photo_search") is True)

    def pexafy_enabled(self):
        return (self.settings.get("search_strategy", "wide") == "wide"
                and self.settings.get("pexafy_search") is True)

    def museum_choices(self, strategy="wide"):
        wide = strategy == "wide" and self.settings.get("search_strategy", "wide") == "wide"
        return {key: wide and self.settings.get(key) is True for key in ("museum_photos", "museum_art")}

    def reset_pexafy_mode(self):
        self.pexafy_mode.setCurrentIndex(0)
        self.pexafy_mode.setVisible(self.pexafy_enabled() and (
            self.provider.currentData() == "agent_reference" or
            self.provider.currentData() == "image_reference" and self.selected_library_image is not None))
        self.update_pexafy_notice()

    def update_pexafy_notice(self):
        self.pexafy_notice.setVisible(not self.pexafy_mode.isHidden() and self.pexafy_mode.currentData() != "text")

    def pexafy_choice(self, has_image):
        if not self.pexafy_enabled():
            return "off"
        return self.pexafy_mode.currentData() if has_image and not self.pexafy_mode.isHidden() else "text"

    def current_search_request(self):
        chosen = self.selected_library_image if self.provider.currentData() == "image_reference" else None
        mode = self.pexafy_choice(chosen is not None)
        description = self.description.toPlainText().strip()
        if chosen and not description:
            description = self.ui_text(AUTO_DESCRIPTION)
        return SearchRequest(description=description, count=self.count.value(),
            selection_mode=self.selection_mode.currentData(), only_new=self.only_new.isChecked(),
            output_dir=Path(self.settings["output_dir"]).expanduser().resolve(),
            provider="agent",
            reference_image=chosen.path if chosen else None,
            reference_mode="visual" if chosen else "pose",
            candidate_limit=self.settings.get("candidate_limit", 72), screenshots=self.settings.get("screenshots", True),
            codex_path=self.settings.get("codex_path", ""), model=self.settings.get("model", ""),
            reasoning_effort=self.settings["reasoning_effort"],
            artistic_nudity=self.settings.get("artistic_nudity", False),
            search_rounds=self.settings.get("search_rounds", 6), search_profile=self.search_profile.currentData(),
            search_strategy=self.settings.get("search_strategy", "wide"),
            search_schedule=self.settings.get("search_schedule", "pipeline"),
            public_photo_search=self.public_photo_search_enabled(),
            **self.museum_choices(),
            pexafy_mode=mode,
            discovery_limit=self.settings.get("discovery_limit", 200), detail_limit=self.settings.get("detail_limit", 40),
            enhanced_dedup=self.settings.get("enhanced_dedup", False), high_quality_only=self.settings.get("high_quality_only", False),
            reuse_cache=self.settings.get("reuse_cache", True), verify_sources=self.verify_sources.isChecked())

    def start_search(self):
        if self.worker and self.worker.isRunning():
            return
        tr = self.ui_text
        if not self.settings["output_dir"].strip():
            QMessageBox.information(self, tr("Папка збереження"), tr("Обери папку для результатів."))
            return
        if self.provider.currentData() == "image_reference":
            if not self.selected_library_image:
                self.open_library()
                return
            try:
                self.selected_library_image.checked()
            except (OSError, ValueError) as exc:
                QMessageBox.information(self, tr("Обери зображення повторно"), tr(str(exc)))
                return
        request = self.current_search_request()
        try:
            request.validate()
        except ValueError as exc:
            QMessageBox.information(self, tr("Перевір параметри"), tr(str(exc)))
            return
        self.save_settings()
        if self.provider.currentData() == "agent_reference":
            self.start_generation(request)
            return
        self.launch_search(request)

    def launch_search(self, request):
        if self.worker and self.worker.isRunning():
            return
        tr = self.ui_text
        permission = self.take_api_permission()
        if permission is not None and permission.ready and not request.model:
            request = replace(request, model=api_access.DEFAULT_MODEL)
        self.last_search_request = replace(request)
        self.reset_pexafy_mode()
        self.last_folder = request.output_dir
        self.repeat_search_button.hide()
        self.more_search_button.hide()
        self.repeat_hint.hide()
        self.set_retry(None, 0)
        self.set_usage({}, None)
        self.clear_gallery()
        self.guide_banner.setVisible(bool(request.reference_image))
        tr.set(self.guide_caption, "setText", "Обраний зразок\nУ добірці нижче — знайдені референси.")
        if request.reference_image:
            self.guide_thumbnail.setPixmap(self.activity.start(request.reference_image))
        self.variants_button.setVisible(bool(self.generation_result and request.reference_image in self.generation_result.images))
        self.access_links = []
        self.access_links_button.hide()
        self.details.clear()
        self.progress.setValue(0)
        self.set_subtitle("Пошук триває. Складні пози можуть потребувати кількох хвилин.",
                          collapsed=bool(request.reference_image))
        self.set_busy(True)
        if self.activity.photo.available:
            self.waiting_title.hide()
            self.blank.layout().setStretch(0, 0)
            self.blank.layout().setStretch(4, 0)
        tr.set(self.search, "setText", "Шукаю референси…")
        self.worker = SearchWorker(request, language=tr.language)
        self.worker.api_permission = permission
        self.preview_worker = self.worker
        self.worker.preview_ready.connect(self.show_preliminary)
        self.worker.activity.connect(self.show_activity)
        self.worker.plan_ready.connect(self.edit_custom_priorities)
        self.worker.long_wait.connect(self.show_long_wait)
        self.worker.status.connect(self.log)
        self.worker.progress.connect(self.progress.setValue)
        self.worker.completed.connect(self.show_results)
        self.worker.finished.connect(self.worker_finished)
        self.worker.start()
        self.log("Модель Codex: {model}", model=request.model or tr("з налаштувань Codex; у LazyRef не вказана"))
        self.log("Рівень міркування: {effort}", effort=REASONING_LABELS[request.reasoning_effort])
        self.log("Пріоритети: {profile}", profile=tr(PROFILE_TITLES[request.search_profile]))
        self.log("Перевірка джерела: {state}", state="ON" if request.verify_sources else tr("OFF — походження не перевірено"))

    def find_more(self):
        if self.last_continuation and self.last_search_request and self.last_search_request.search_strategy == "wide":
            self._related_search(self.last_continuation)

    def repeat_last_search(self):
        self._related_search(None)

    def _related_search(self, continuation):
        if not self.last_search_request or self.worker and self.worker.isRunning():
            return
        # Окремий запит: історичну спробу та її результати не переписуємо.
        request = replace(self.last_search_request, model=self.settings.get("model", ""),
            selection_mode=self.selection_mode.currentData(), only_new=self.only_new.isChecked(),
            search_schedule=self.settings.get("search_schedule", "pipeline"),
            public_photo_search=self.last_search_request.search_strategy == "wide" and self.public_photo_search_enabled(),
            **self.museum_choices(self.last_search_request.search_strategy),
            pexafy_mode=self.pexafy_choice(False) if self.last_search_request.search_strategy == "wide" else "off",
            enhanced_dedup=self.settings.get("enhanced_dedup", False), high_quality_only=self.settings.get("high_quality_only", False),
            codex_path=self.settings.get("codex_path", ""), reasoning_effort=self.settings["reasoning_effort"],
            continuation=continuation, reuse_cache=bool(continuation) and self.settings.get("reuse_cache", True))
        try:
            request.validate()
        except ValueError as exc:
            QMessageBox.information(self, self.ui_text("Не вдалося повторити пошук"), self.ui_text(str(exc)))
            return
        self.description.setPlainText(request.description)
        self.count.setValue(request.count)
        self.settings["output_dir"] = str(request.output_dir)
        mode = "image_reference" if request.reference_mode == "visual" else "agent_reference"
        self.provider.setCurrentIndex(self.provider.findData(mode if request.reference_image else "agent"))
        if request.reference_image and request.reference_mode == "visual":
            self.set_input_image(image_record(request.reference_image, request.reference_image.parent,
                                              "reference", description=request.description))
        self.search_profile.setCurrentIndex(self.search_profile.findData(request.search_profile))
        self.verify_sources.setChecked(request.verify_sources)
        self.save_settings()
        self.launch_search(request)
        self.log("Шукаю додаткові фото. Кадри з попередніх добірок цієї серії буде пропущено." if continuation else
                 "Повторний пошук за тим самим описом і зразком. Видані фото буде пропущено." if request.only_new else
                 "Повторний пошук за тим самим описом і зразком. Повтори дозволено.")

    def edit_custom_priorities(self, draft):
        from .priorities_ui import PrioritiesDialog
        worker = self.sender()
        if not isinstance(worker, SearchWorker) or worker is not self.worker or worker.cancel.is_set():
            if isinstance(worker, SearchWorker):
                worker.submit_plan(None)
            return
        choices = None
        try:
            self.log("Уточни умови пошуку. Поки вікно відкрите, Codex не працює.")
            dialog = PrioritiesDialog(draft, worker.request.reference_image, self)
            self.priorities_dialog = dialog
            if dialog.exec() == QDialog.DialogCode.Accepted:
                choices = dialog.selected_criteria
                if self.last_search_request:
                    self.last_search_request = replace(self.last_search_request, custom_criteria=deepcopy(choices))
            dialog.deleteLater()
        finally:
            self.priorities_dialog = None
            worker.submit_plan(choices)

    def start_generation(self, search_request):
        self.last_search_request = None
        self.last_continuation = None
        self.repeat_search_button.hide()
        self.more_search_button.hide()
        self.repeat_hint.hide()
        self.set_retry(None, 0)
        self.set_usage({}, None)
        self.generation_search_request = search_request
        self.generation_result = None
        self.guide_banner.hide()
        self.clear_gallery()
        self.set_subtitle("ШІ-варіантів: {variants} · реальних фото після вибору: {photos}",
                          variants=self.generation_count.value(), photos=search_request.result_limit)
        self.details.clear()
        self.progress.setValue(0)
        self.access_links_button.hide()
        self.last_folder = None
        request = GenerationRequest(search_request.description, self.generation_count.value(),
            ROOT / "generated_references", search_request.codex_path, self.settings.get("generation_model", ""),
            reasoning_effort=search_request.reasoning_effort)
        permission = self.take_api_permission()
        if permission is not None and permission.ready and not request.model:
            request = replace(request, model=api_access.DEFAULT_MODEL)
        self.worker = GenerationWorker(request, language=self.ui_text.language)
        self.worker.api_permission = permission
        self.worker.status.connect(self.log)
        self.worker.progress.connect(self.progress.setValue)
        self.worker.finished.connect(self.worker_finished)
        self.set_busy(True)
        self.ui_text.set(self.waiting_title, "setText", "Створюю ШІ-варіанти…")
        self.ui_text.set(self.waiting_caption, "setText", "Після генерації обери зразок для пошуку фото.")
        self.ui_text.set(self.search, "setText", "Створюю ШІ-варіанти…")
        self.worker.start()
        self.log("Модель генерації ШІ-зразків: {model} · {effort}",
                 model=self.ui_text(model_label(request.model)), effort=REASONING_LABELS[request.reasoning_effort])

    def open_saved_generation(self):
        if self.worker and self.worker.isRunning():
            return
        tr = self.ui_text
        path, _ = QFileDialog.getOpenFileName(self, tr("Обери збережені ШІ-зразки"),
            str(ROOT / "generated_references"), tr("ШІ-зразки LazyRef (generation.json)"))
        if not path:
            return
        try:
            with message_language(self.ui_text.language):
                result, description = load_generation(Path(path))
        except (OSError, ValueError) as exc:
            QMessageBox.information(self, tr("Не вдалося відкрити зразки"), tr(str(exc)))
            return
        self.provider.setCurrentIndex(self.provider.findData("agent_reference"))
        self.description.setPlainText(description)
        self.generation_count.setValue(result.requested)
        self.generation_search_request = self.current_search_request()
        self.last_search_request = None
        self.last_continuation = None
        self.set_retry(None, 0)
        self.access_links_button.hide()
        self.details.clear()
        self.progress.setValue(min(100, int(100 * len(result.images) / result.requested)))
        self.show_generated(result)
        self.log("Відкрито збережені ШІ-зразки. Нових викликів генератора немає.")

    def show_generated(self, result):
        if result is None or self.worker and self.worker.isRunning():
            return
        self.generation_result = result
        self.repeat_search_button.hide()
        self.more_search_button.hide()
        self.repeat_hint.hide()
        self.set_usage(result.usage, result.usage_path)
        self.guide_banner.hide()
        self.clear_gallery()
        self.last_folder = result.folder
        self.show_content(self.scroll if result.images else self.empty)
        count_text = ("ШІ-варіантів доступно: {count} · запитано: {requested}. Обери зразок для пошуку фото."
            if len(result.images) > result.requested else
            "ШІ-варіантів створено: {count} із {requested}. Обери зразок для пошуку фото.")
        self.set_subtitle(count_text, count=len(result.images), requested=result.requested)
        tr = self.ui_text
        self.grid.addWidget(tr.label("Згенеровані зразки · це не справжні фотографії", "section", True), 0, 0, 1, 2)
        for index, path in enumerate(result.images):
            self.grid.addWidget(GeneratedCard(path, index+1, self.select_generated,
                on_deleted=self.image_deleted, can_delete=self.can_delete_image,
                on_search=self.choose_library_image, on_created=self.crop_created,
                description=self.description.toPlainText(), organizer=self.organizer, parent=self.gallery),
                1 + index // 2, index % 2)
        if not result.images:
            tr.set(self.empty_title, "setText", "ШІ-зразки поки не створено")
            tr.set(self.empty_caption, "setText", "Можна повторити генерацію або перейти до пошуку за описом.")
        for note in result.warnings:
            self.log(note)
        if result.error:
            self.log(result.error)
            self.show_details()
        elif result.cancelled:
            self.log("Генерацію зупинено. Уже створені варіанти збережено; можна обрати будь-який із них.")
        else:
            self.log("Обери найточнішу позу. ШІ-зразок не буде включено до знайдених фото.")

    def select_generated(self, path):
        if self.worker and self.worker.isRunning():
            return
        if not self.generation_search_request or not self.generation_result or path not in self.generation_result.images:
            return
        tr = self.ui_text
        if not self.settings["output_dir"].strip():
            QMessageBox.information(self, tr("Папка збереження"), tr("Обери папку для результатів."))
            return
        # Зразок можна використовувати повторно після зміни або очищення моделі.
        # Параметри нового пошуку беремо з поточних налаштувань, не зі старого запиту.
        request = replace(self.current_search_request(), provider="agent", reference_image=path, reference_mode="pose",
                          pexafy_mode=self.pexafy_choice(True))
        try:
            request.validate()
        except ValueError as exc:
            QMessageBox.information(self, tr("Перевір зразок"), tr(str(exc)))
            return
        self.save_settings()
        self.launch_search(request)
        self.log("ШІ-зразок: {path} · опис: {description}", path=path, description=request.description)

    def set_busy(self, busy):
        self._busy = busy
        if not busy:
            self.activity.clear()
        if busy:
            self.waiting_title.show()
            self.blank.layout().setStretch(0, 1)
            self.blank.layout().setStretch(4, 1)
            self.search_clock.start()
            self.clock_timer.start()
            self.update_elapsed()
            self.ui_text.set(self.waiting_title, "setText", "Триває пошук…")
            self.ui_text.set(self.waiting_caption, "setText", "Перші результати з’являться тут.")
        else:
            self.clock_timer.stop()
            self.search_clock.invalidate()
            self.update_credit_route()
        if busy and self.content.currentWidget() is self.empty:
            self.show_content(self.blank)
        self.long_wait_panel.hide()
        self.search.setEnabled(not busy)
        self.ui_text.set(self.search, "setText", "Шукаю референси…" if busy else
            "Створити ШІ-варіанти  →" if self.provider.currentData() == "agent_reference" else "Знайти референси  →")
        self.settings_button.setEnabled(not busy)
        self.api_button.setEnabled(not busy)
        self.model_button.setEnabled(not busy)
        if busy:
            self.model_button.setChecked(False)
        self.search_model.setEnabled(not busy)
        self.generation_model.setEnabled(not busy)
        self.reasoning.setEnabled(not busy)
        self.repeat_search_button.setEnabled(not busy and self.last_search_request is not None)
        self.more_search_button.setEnabled(not busy and self.last_continuation is not None)
        self.reviewed_button.setEnabled(not busy)
        self.collection_view.setEnabled(not busy)
        self.selection_mode.setEnabled(not busy)
        self.only_new.setEnabled(not busy)
        self.board.view.setEnabled(not busy and bool(self.board.showing))
        self.variants_button.setEnabled(not busy)
        self.usage_button.setEnabled(not busy and bool(self.usage_data))
        self.retry_button.setEnabled(not busy and bool(self.retry_path) and (self.pending_review > 0 or self.export_pending))
        self.library_button.setEnabled(not busy)
        self.pending_reviews_button.setEnabled(not busy)
        self.pick_image_button.setEnabled(not busy)
        self.import_image_button.setEnabled(not busy)
        self.clear_image_button.setEnabled(not busy)
        self.pexafy_mode.setEnabled(not busy)
        self.generation_row.setEnabled(not busy)
        self.open_generation_button.setEnabled(not busy)
        for control in (self.description, self.count, self.provider, self.generation_count, self.search_profile, self.verify_sources):
            control.setEnabled(not busy)
        for button in self.count_buttons:
            button.setEnabled(not busy)
        self.stop.setVisible(busy)
        self.stop.setEnabled(busy)
        for button in self.gallery.findChildren(FavoriteButton):
            button.refresh()

    def cancel_search(self):
        if self.worker:
            self.worker.cancel.set()
            if self.priorities_dialog is not None:
                self.priorities_dialog.reject()
            self.long_wait_panel.hide()
            self.long_wait_stop.setEnabled(False)
            self.stop.setEnabled(False)
            self.log("Зупиняю… Уже завершені результати буде збережено.")

    def show_long_wait(self, waiting):
        if self.sender() is not None and self.sender() is not self.worker:
            return
        active = bool(self.worker and self.worker.isRunning() and not self.worker.cancel.is_set())
        self.long_wait_panel.setVisible(waiting and active)
        self.long_wait_stop.setEnabled(waiting and active)

    def worker_finished(self):
        self.set_busy(False)
        if self.close_when_done:
            self.close()
        elif isinstance(self.worker, GenerationWorker):
            self.show_generated(self.worker.result)

    def show_content(self, page):
        # Стартові приклади й малюнок не використовуються як фон після початку роботи.
        # Якщо фото немає, залишаємо тільки повідомлення про стан/помилку.
        self.empty_art.hide()
        self.home_actions.hide()
        self.sample_photo.hide()
        self.empty_examples.hide()
        self.content.setCurrentWidget(page)

    def clear_gallery(self):
        self.preview_worker = None
        self.activity.clear()
        self.preview_banner.hide()
        self.reviewed = None
        self.reviewed_button.hide()
        self.collection_view.clear()
        self.show_content(self.blank)
        self.board.clear()
        self._take_cards()

    def _take_cards(self, keep=()):
        cards = {}
        while self.grid.count():
            widget = self.grid.takeAt(0).widget()
            if isinstance(widget, ImageCard) and widget.file_path in keep:
                cards[widget.file_path] = widget
            elif widget is not None:
                widget.hide()
                widget.deleteLater()
        return cards

    @Slot(str, object)
    def show_activity(self, event, data):
        worker = self.sender()
        if (worker is not None and worker is self.preview_worker and worker is self.worker
                and self._busy and not worker.cancel.is_set() and self.content.currentWidget() is self.blank):
            previous = self.activity.screened
            self.activity.report(event, data)
            if event == "counts":
                self.ui_text.set(self.waiting_caption, "setText", "Перші фото з’являться після детальної перевірки.")
                if self.activity.screened > previous:
                    # The prior status described the state before this batch.
                    self.log("Є один перспективний кадр. Пошук триває." if data[2] == 1
                             else "Групу мініатюр оцінено. Пошук триває.")

    @Slot(object)
    def show_preliminary(self, assets):
        worker = self.sender()
        if (worker is None or worker is not self.preview_worker or worker is not self.worker
                or not self._busy or worker.cancel.is_set()):
            return
        self.activity.clear()
        # On short windows leave space for the first row and its open buttons.
        # The guide can still be expanded, and later updates respect that choice.
        if assets and self.preview_banner.isHidden() and self.content.height() < 365:
            self.info_button.setChecked(False)
        # Reuse unchanged cards even when a better match moves them down.
        cards = self._take_cards({a.path for a in assets})
        self._render_results(assets, worker.request.search_profile, preliminary=True, cards=cards)
        self.ui_text.set(self.preview_banner, "setText",
                         "Попередні результати ({count}) · Під час пошуку добірка й порядок фото можуть змінитися.",
                         count=len(assets))
        self.preview_banner.setVisible(bool(assets))
        self.show_content(self.scroll if assets else self.blank)

    def _render_results(self, assets, profile, *, preliminary=False, cards=None):
        close_assets = [a for a in assets if a.is_close]
        partial_assets = [a for a in assets if not a.is_close]
        index, grid_row, finished = 0, 0, []
        for group in (close_assets, partial_assets):
            for offset, asset in enumerate(group):
                index += 1
                card = cards.get(asset.path) if cards else None
                if card is None:
                    card = ImageCard(asset, index, preliminary=preliminary, on_deleted=self.image_deleted,
                        can_delete=self.can_delete_image, on_search=self.choose_library_image,
                        on_created=self.crop_created, description=self.description.toPlainText(),
                        organizer=self.organizer, parent=self.gallery)
                else:
                    card.number.setText(f"{index:02d}")
                if preliminary:
                    self.grid.addWidget(card, grid_row + offset // 2, offset % 2)
                else:
                    card.picture.enable_viewer()
                    self.ui_text.set(card.picture, "setToolTip", "Відкрити перегляд · права кнопка для дій з фото")
                    self.ui_text.set(card.picture, "setAccessibleName", "Переглянути фото {number}", number=index)
                    card.picture.activated.connect(partial(self.board.open, card))
                    finished.append(card)
            grid_row += (len(group)+1)//2
        if not preliminary:
            guide = self.last_search_request.reference_image if self.last_search_request else None
            self.board.setup(finished, profile, guide)
        return close_assets, partial_assets

    def show_results(self, result):
        tr = self.ui_text
        self.clock_timer.stop()
        if result.elapsed_seconds is not None:
            self.show_elapsed(result.elapsed_seconds)
        self.last_continuation = (result.continuation or self.last_search_request.continuation
                                  if self.last_search_request else None)
        self.more_search_button.setVisible(self.last_continuation is not None)
        self.more_search_button.setEnabled(self.last_continuation is not None and not self._busy)
        self.repeat_search_button.setVisible(self.last_search_request is not None)
        self.repeat_hint.setVisible(self.last_search_request is not None)
        self.set_retry(result.retry_path, result.pending_review, result.export_pending)
        self.set_usage(result.usage, result.usage_path)
        self.clear_gallery()
        self.last_folder = result.folder
        self.access_links = result.access_links
        self.access_links_button.setVisible(bool(self.access_links))
        tr.set(self.access_links_button, "setText", "Переглянути збережені посилання ({count})",
               count=len(self.access_links))
        self.show_content(self.scroll if result.assets else self.empty)
        if not result.assets:
            tr.set(self.empty_title, "setText", "Відповідних референсів поки не знайдено")
            tr.set(self.empty_caption, "setText",
                   "Переглянута вибірка не дала достатніх збігів.\nСлабкі результати не додано до добірки; подробиці — у звіті пошуку.")
            if result.pending_review:
                tr.set(self.empty_title, "setText", "Кандидати збережені, аналіз не завершено")
                tr.set(self.empty_caption, "setText",
                       "Фото вже є на комп’ютері. Натисни «Повторити аналіз»,\nщоб оцінити їх без нового пошуку.")
            elif result.export_pending:
                tr.set(self.empty_title, "setText", "Оцінки збережені, добірка очікує експорту")
                tr.set(self.empty_caption, "setText",
                       "Натисни «Повторити збереження», щоб створити добірку\nз уже оцінених фото без нового виклику Codex.")
        close_assets, partial_assets = self._render_results(result.assets, result.search_profile)
        if (result.folder and result.assets and result.examined > len(result.assets)
                and not (result.error or result.cancelled or result.export_pending or result.pending_review)):
            from .other_photos import OtherPhotos
            self.reviewed = OtherPhotos.from_export(result.folder)
            if self.reviewed:
                tr.set(self.reviewed_button, "setText", "Інші перевірені · {count}",
                       count=len(self.reviewed.candidates))
                self.reviewed_button.show()
        self.collection_view.bind(result)
        count = len(result.assets)
        requested = result.requested
        summary = partial(format_result_summary, result=result, close_count=len(close_assets),
                          request=self.last_search_request)
        heading = "Неповний пошук · результати: {count} із {requested}" if result.partial_search else "Результати: {count} із {requested}"
        if result.selection:
            heading = "Неповна добірка · {count}" if result.partial_search else "Основна добірка · {count}"
        self.set_subtitle(summary, collapsed=True,
                          summary=lambda tr: tr(heading, count=count, requested=requested))
        for warning in result.warnings:
            self.details.appendPlainText("• " + tr(warning))
        if result.partial_search:
            self.show_details()
        if result.error:
            self.log(result.error)
            self.show_details()
        elif result.cancelled:
            self.log("Зупинено. Уже оцінені фото й звіт збережено." if result.folder else "Пошук зупинено.")
        elif close_assets:
            message = ("Знайдено близьких збігів: {count}. Часткові альтернативи — окремо в partial." if partial_assets
                       else "Знайдено близьких збігів: {count}. Посилання й пояснення — у звіті.")
            self.log(message, count=len(close_assets))
        elif partial_assets:
            self.log("Близьких збігів не знайдено. Нижче лише часткові альтернативи; файли — у папці partial.")
        elif not self.collection_view.isHidden() and result.selection.get("more"):
            self.log("Точних збігів немає. Відкрий «Більше варіантів» без нового пошуку.")
        elif result.previously_shown and not result.pending_review and not result.export_pending:
            tr.set(self.empty_title, "setText", "Нових збігів немає")
            tr.set(self.empty_caption, "setText",
                   "Пропущено попередніх фото · {count}. Щоб дозволити повтори, вимкни «Тільки нові фото» й повтори пошук.",
                   count=result.previously_shown)
            self.log("Нових збігів немає. Пропущено попередніх фото · {count}", count=result.previously_shown)
        elif self.access_links:
            self.log("Фото не завантажені. Збережено посилання на роботи для ручного перегляду.")
        else:
            self.log("Збігів недостатньо. Спробуй ширший опис або інше джерело.")

    def open_reviewed(self):
        if not self.reviewed or self._busy:
            return
        from .other_photos import OtherPhotosDialog
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            loaded = self.reviewed.load()
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, RecursionError):
            loaded = None
        finally:
            QApplication.restoreOverrideCursor()
        if not loaded or not loaded[2]:
            self.reviewed = None
            self.reviewed_button.hide()
            self.log("Додаткові фото недоступні. Перевір, чи збереглася історія пошуку.")
            return
        dialog = OtherPhotosDialog(self.reviewed, loaded, ROOT, ImageCard, self)
        dialog.exec()
        dialog.deleteLater()

    def set_retry(self, path, count, export_pending=False):
        self.retry_path, self.pending_review = path, count
        self.export_pending = export_pending
        available = bool(path) and (count > 0 or export_pending)
        self.retry_row.setVisible(available)
        tr = self.ui_text
        tr.set(self.retry_button, "setText", "Повторити аналіз ({count})" if count else "Повторити збереження",
               count=count)
        self.retry_button.setEnabled(available and not (self.worker and self.worker.isRunning()))
        tr.set(self.retry_hint, "setText", "Відновимо готові оцінки. Якщо потрібно оцінити більше фото, спершу запитаємо." if count
               else "Зберегти вже оцінені фото та звіт. Новий виклик Codex не потрібен.")

    def open_pending_reviews(self):
        if self.worker and self.worker.isRunning():
            return
        dialog = PendingReviewsDialog(Path(self.settings["output_dir"].strip() or ROOT / "references").expanduser(), self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selected_path:
            self.launch_review(dialog.selected_path, save_only=dialog.selected_save_only,
                               expected_pending=dialog.selected_count)
        dialog.deleteLater()

    def retry_current_review(self):
        if self.retry_path and not (self.worker and self.worker.isRunning()):
            self.launch_review(self.retry_path, save_only=self.pending_review == 0 and self.export_pending)

    def launch_review(self, path, *, save_only=None, expected_pending=None):
        if self.worker and self.worker.isRunning():
            return
        self.last_search_request = None
        self.last_continuation = None
        self.last_folder = None
        self.repeat_search_button.hide()
        self.more_search_button.hide()
        self.repeat_hint.hide()
        tr = self.ui_text
        try:
            session = ReviewSession.load_metadata(path)
            saved_request = session.data["request"]
            if expected_pending is None:
                expected_pending = self.pending_review if path == self.retry_path else session.pending_count
            if save_only is None and session.pending_count == 0 and session.export_pending:
                save_only = True
            # Restore only display metadata here. Guide validation, receipt
            # recovery and the effective request belong to ReviewWorker.
            if type(saved_request["count"]) is not int or not 1 <= saved_request["count"] <= 40:
                raise ValueError("Кількість у збереженому запиті має бути від 1 до 40.")
            if type(saved_request.get("verify_sources", True)) is not bool:
                raise ValueError("Некоректний режим перевірки джерел у збереженому запиті.")
            if self.selected_library_image:
                self.clear_input_image()
            self.description.setPlainText(saved_request["description"])
            self.count.setValue(saved_request["count"])
            self.verify_sources.setChecked(saved_request.get("verify_sources", True))
            self.search_profile.setCurrentIndex(self.search_profile.findData(saved_request["search_profile"]))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            QMessageBox.warning(self, tr("Не вдалося відкрити збережений аналіз"), tr(str(exc)))
            return
        self.set_usage({}, None)
        self.guide_banner.hide()
        self.guide_thumbnail.clear()
        self.progress.setValue(0)
        self.set_busy(True)
        tr.set(self.waiting_title, "setText", "Перевіряю збережені фото…")
        tr.set(self.search, "setText", "Перевіряю збережені фото…")
        self.set_subtitle("Перевіряю збережені фото й відновлюю готові оцінки у фоні.")
        self.worker = ReviewWorker(path, self.settings.get("codex_path", ""), self.settings["reasoning_effort"],
                                   save_only=save_only, expected_pending=expected_pending, language=tr.language)
        self.worker.api_permission = self.take_api_permission(save_only=save_only)
        self.worker.choice_requested.connect(self.choose_review_effort)
        self.worker.prepared.connect(self.review_prepared)
        self.worker.long_wait.connect(self.show_long_wait)
        self.worker.status.connect(self.log)
        self.worker.progress.connect(self.progress.setValue)
        self.worker.completed.connect(self.show_results)
        self.worker.finished.connect(self.worker_finished)
        self.worker.start()

    @Slot(object, int, object)
    def choose_review_effort(self, saved, remaining, other_count):
        worker = self.sender()
        if not isinstance(worker, ReviewWorker):
            return
        try:
            if worker is not self.worker or worker.cancel.is_set():
                return
            tr = self.ui_text
            dialog = QMessageBox(self)
            dialog.setWindowTitle(tr("Продовжити аналіз фото"))
            dialog.setTextFormat(Qt.TextFormat.PlainText)
            dialog.setText(tr("Скільки фото передати Codex для аналізу? Модель — {model}.",
                              model=tr(model_label(saved.model))))
            dialog.setInformativeText(tr(
                "Інший рівень міркування може вимагати повторної оцінки фото й додаткових токенів."
                if other_count is not None else
                "Для аналізу потрібно більше фото, ніж очікувалося. Це використає додаткові токени."))
            keep = dialog.addButton(tr("Збережений {level} · {count} фото",
                                       level=REASONING_LABELS[saved.reasoning_effort], count=remaining),
                                    QMessageBox.ButtonRole.AcceptRole)
            current = None
            if other_count is not None:
                current = dialog.addButton(tr("Поточний {level} · {count} фото",
                                              level=REASONING_LABELS[worker.reasoning_effort], count=other_count),
                                           QMessageBox.ButtonRole.ActionRole)
            cancel = dialog.addButton(tr("Скасувати"), QMessageBox.ButtonRole.RejectRole)
            dialog.setDefaultButton(keep)
            dialog.setEscapeButton(cancel)
            dialog.exec()
            if dialog.clickedButton() is keep:
                worker.use_current = False
            elif current is not None and dialog.clickedButton() is current:
                worker.use_current = True
            dialog.deleteLater()
        finally:
            worker.answered.set()

    @Slot(object, int, bool)
    def review_prepared(self, request, pending_review, save_only):
        # This slot runs in the UI thread and receives a request whose files
        # and assessment conditions have already passed worker validation.
        self.last_search_request = request
        self.last_folder = request.output_dir
        self.description.setPlainText(request.description)
        self.count.setValue(request.count)
        if request.selection_mode != "standard":
            self.selection_mode.set_mode(request.selection_mode)
            self.only_new.setChecked(request.only_new)
            describe_selection(self)
        self.verify_sources.setChecked(request.verify_sources)
        self.search_profile.setCurrentIndex(self.search_profile.findData(request.search_profile))
        self.ui_text.set(self.search, "setText", "Аналізую збережені фото…" if pending_review else "Зберігаю добірку…")
        self.set_subtitle("Продовжую аналіз за збереженим описом, пріоритетами й зразком." if pending_review
                         else "Повторюю збереження вже оцінених фото без виклику Codex.")

    def set_usage(self, data, path):
        self.usage_data, self.usage_path = data, path
        self.usage_button.setEnabled(bool(data) and not (self.worker and self.worker.isRunning()))
        if data:
            summary = data["summary"]
            total = summary["reported_tokens"]["total_tokens"]
            def usage_caption(tr):
                amount = f"{total:,}".replace(",", " ") if total is not None else tr("немає даних")
                return tr("Токени") + " · " + amount + (tr(" · неповні") if summary["incomplete_calls"] else "")
            self.ui_text.set(self.usage_button, "setText", usage_caption)
        else:
            self.ui_text.set(self.usage_button, "setText", "Токени")

    def show_usage(self):
        UsageDialog(self.usage_data, self.usage_path, self).exec()

    def toggle_search_info(self, expanded):
        self.info_content.setVisible(expanded)
        title = self.info_title
        suffix = " · Згорнути" if expanded else " · Розгорнути"
        self.ui_text.set(self.info_button, "setText", lambda tr: tr(title) + tr(suffix))

    def set_subtitle(self, text, *, collapsed=False, summary="Інформація про пошук", **fields):
        self.ui_text.set(self.subtitle, "setText", text, **fields)
        self.subtitle.setVisible(bool(text))
        self.info_title = summary
        self.info_button.setVisible(bool(text))
        self.info_button.setChecked(bool(text) and not collapsed)
        self.toggle_search_info(self.info_button.isChecked())

    def log(self, text, **fields):
        self.ui_text.set(self.status, "setText", text, **fields)
        self.status.setToolTip(self.status.text())
        self.details.appendPlainText(self.status.text())

    def open_folder(self):
        try:
            folder = self.last_folder
            if folder is None:
                if self.provider.currentData() == "agent_reference":
                    folder = ROOT / "generated_references"
                else:
                    output = self.settings["output_dir"].strip()
                    folder = Path(output).expanduser() if output else ROOT / "references"
            folder = Path(folder).resolve()
            folder.mkdir(parents=True, exist_ok=True)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                raise OSError(self.ui_text("Windows не вдалося відкрити папку: {path}", path=folder))
        except (OSError, ValueError) as exc:
            show_error(self, exc)

    def can_delete_image(self):
        return not self._busy and not (self.worker and self.worker.isRunning())

    def open_library(self):
        if not self.can_delete_image():
            return
        self.save_settings()
        dialog = LibraryDialog(ROOT, self.settings.get("library_roots", []), self, organizer=self.organizer)
        dialog.file_deleted.connect(self.image_deleted)
        dialog.exec()
        selected = dialog.selected_image
        dialog.deleteLater()
        if selected:
            self.choose_library_image(selected)

    def toggle_details(self):
        self.show_details(self.details.isHidden())

    def show_details(self, show=True):
        self.details.setVisible(show)
        self.ui_text.set(self.details_button, "setText",
                         "Сховати перебіг пошуку" if show else "Показати перебіг пошуку")

    def update_elapsed(self):
        if self.search_clock.isValid():
            self.show_elapsed(self.search_clock.elapsed()/1000)

    def show_elapsed(self, seconds):
        minutes, sec = divmod(max(0, int(seconds)), 60)
        self.elapsed.setText(f"{minutes:02d}:{sec:02d}")

    def show_start(self):
        tr = self.ui_text
        self.empty_art.show()
        self.home_actions.show()
        self.empty_examples.show()
        self.sample_photo.hide()
        self.sample_photo.load(None)
        tr.set(self.empty_title, "setText", "З чого почнемо?")
        tr.set(self.empty_caption, "setText",
               "Опиши позу ліворуч або перетягни сюди фото.\nКопія фото збережеться в галереї.")
        self.content.setCurrentWidget(self.empty)
        self.elapsed.clear()
        self.progress.setValue(0)

    def drop_path(self, mime):
        if not self.can_delete_image() or not mime.hasUrls():
            return None
        urls = mime.urls()
        if len(urls) != 1 or not urls[0].isLocalFile() or urls[0].host():
            return None
        filename = urls[0].toLocalFile()
        path = Path(filename)
        if (not path.is_absolute() or filename.startswith(("//", "\\\\"))
                or path.suffix.casefold() not in (".png", ".jpg", ".jpeg", ".webp")):
            return None
        return path

    def drop_hint(self, active):
        self.empty.setProperty("hovered", active)
        self.empty.style().unpolish(self.empty)
        self.empty.style().polish(self.empty)
        self.empty.update()

    def dragEnterEvent(self, event):
        if self.drop_path(event.mimeData()):
            self.drop_hint(True)
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.drop_hint(False)
        event.accept()

    def dropEvent(self, event):
        self.drop_hint(False)
        path = self.drop_path(event.mimeData())
        if path is None:
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.import_file(path)

    def import_image(self):
        if not self.can_delete_image():
            return
        tr = self.ui_text
        filename, _ = QFileDialog.getOpenFileName(self, tr("Обери фото для пошуку референсів"), "",
            tr("Зображення (*.png *.jpg *.jpeg *.webp)"))
        if filename:
            self.import_file(Path(filename))

    def import_file(self, filename):
        if not self.can_delete_image():
            return
        tr = self.ui_text
        try:
            from .importing import import_reference
            item = import_reference(Path(filename), ROOT, self.description.toPlainText().strip())
        except (OSError, ValueError) as exc:
            show_error(self, tr("Не вдалося імпортувати фото: {error}", error=tr(str(exc))))
            return
        self.choose_library_image(item)
        self.log("Фото скопійовано в галерею. Оригінал залишився на місці.")

    def set_input_image(self, item):
        self.selected_library_image = item
        self.reset_pexafy_mode()
        try:
            pixmap = ThumbnailCache().pixmap(item)
            self.input_thumbnail.setPixmap(pixmap.scaled(self.input_thumbnail.size(),
                Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        except (OSError, ValueError):
            self.input_thumbnail.clear()
        short_name = self.input_name.fontMetrics().elidedText(item.path.name, Qt.TextElideMode.ElideMiddle, 135)
        self.ui_text.set(self.input_name, "setText", "Для пошуку\n{filename}", filename=short_name)
        self.input_name.setToolTip(str(item.path))
        self.input_image_row.show()

    def clear_input_image(self):
        self.selected_library_image = None
        self.reset_pexafy_mode()
        self.input_image_row.hide()
        self.input_thumbnail.clear()
        self.input_name.setToolTip("")
        tr = self.ui_text
        tr.set(self.input_name, "setText", "")
        tr.set(self.description, "setPlaceholderText", "Чоловік навпочіпки, корпус у ¾, руки витягнуті до камери біля підлоги…")
        if self.last_search_request and self.last_search_request.reference_mode == "visual":
            self.guide_banner.hide()
        if self.last_search_request is None and self.content.currentWidget() is self.empty:
            self.last_folder = None
            self.set_subtitle("")
            self.show_start()
        self.log("Вибір зображення знято.")

    def choose_library_image(self, item):
        if not self.can_delete_image():
            return
        tr = self.ui_text
        try:
            item.checked()
            from .generation import validate_reference
            validate_reference(item.path, min_side=32)
        except (OSError, ValueError) as exc:
            QMessageBox.information(self, tr("Не вдалося обрати зразок"), tr(str(exc)))
            return
        self.last_search_request = None
        self.last_continuation = None
        self.set_retry(None, 0)
        self.clear_gallery()
        self.show_content(self.empty)
        tr.set(self.empty_title, "setText", "Зображення готове до пошуку")
        self.sample_photo.setVisible(self.sample_photo.load(item.path))
        self.elapsed.clear()
        self.progress.setValue(0)
        tr.set(self.empty_caption, "setText", "Можна шукати без опису. Щоб зосередитися на окремій деталі, уточни її ліворуч.")
        self.set_subtitle("Новий пошук за обраним зображенням або фрагментом.", collapsed=True,
                          summary="Пошук за зразком")
        self.last_folder = item.path.parent
        self.provider.setCurrentIndex(self.provider.findData("image_reference"))
        self.set_input_image(item)
        self.description.setPlainText(item.description)
        tr.set(self.description, "setPlaceholderText", "Без опису порівняю позу й ракурс. Або вкажи, що важливо саме тобі.")
        self.description.setFocus()
        self.guide_banner.hide()
        self.variants_button.hide()
        self.repeat_search_button.hide()
        self.more_search_button.hide()
        self.repeat_hint.hide()
        self.log("Зразок обрано з галереї. Генерація не потрібна; пошук почнеться після натискання кнопки.")

    def crop_created(self, item):
        self.log("Обрізану копію збережено в галереї: {path}", path=item.path)

    def image_deleted(self, filename):
        path = Path(filename)
        self.board.remove(path)
        self.collection_view.remove(path)
        for index in reversed(range(self.grid.count())):
            card = self.grid.itemAt(index).widget()
            if getattr(card, "file_path", None) == path:
                self.grid.takeAt(index)
                card.hide()
                card.deleteLater()
        if self.generation_result:
            self.generation_result.images = [p for p in self.generation_result.images if p != path]
        if self.selected_library_image and self.selected_library_image.path == path:
            self.clear_input_image()
        if self.last_search_request and self.last_search_request.reference_image == path:
            self.guide_banner.hide()
        self.log("Зображення переміщено до Кошика: {filename}", filename=path.name)

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.close_when_done = True
            self.cancel_search()
            event.ignore()
        else:
            self.save_settings()
            event.accept()


def configure_app(app):
    # Доступний у Windows шрифт також працює під час offscreen-перевірок Qt.
    font_dir = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for name in ("segoeui.ttf", "segoeuib.ttf", "segoeuisl.ttf", "seguisym.ttf"):
        font = font_dir / name
        if font.exists():
            QFontDatabase.addApplicationFont(str(font))
    app.setApplicationName("LazyRef")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)


def run():
    app = QApplication.instance() or QApplication([])
    configure_app(app)
    window = MainWindow()
    window.show()
    QTimer.singleShot(0, window, window.show_startup_guide)
    return app.exec()

