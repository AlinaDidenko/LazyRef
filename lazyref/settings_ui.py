"""Two preference pages for new searches. Saved reviews use their own request data."""

from dataclasses import replace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLineEdit, QPushButton, QScrollArea, QSpinBox, QStyle,
    QStyleOptionFrame, QTabWidget, QVBoxLayout, QWidget)

from . import openverse_credentials, pexafy_credentials
from .guide_ui import GuideDialog
from .i18n import DEFAULT_LANGUAGE, LANGUAGES
from .paths import PROGRAM_DIR, data_directory
from .photo_filters import QUALITY_DESCRIPTION
from .settings import normalize_settings
from .studio_art import decorate
from .ui_text import UiText


class FolderLine(QLineEdit):
    """Show both ends of a long path while preserving ordinary editing and copy."""
    def paintEvent(self, event):
        if self.hasFocus() or not self.text() or self.hasSelectedText():
            return super().paintEvent(event)
        option = QStyleOptionFrame()
        self.initStyleOption(option)
        painter = QPainter(self)
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_PanelLineEdit, option, painter, self)
        area = self.rect().adjusted(11, 0, -11, 0)
        visible = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideMiddle, area.width())
        painter.setPen(QColor("#cfded7" if self.isEnabled() else "#8da29b"))
        painter.drawText(area, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, visible)
        painter.end()


class ReferenceCount(QSpinBox):
    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Qt 6.12 зі стилем NoButtons іноді лишає редактор завширшки 1 px.
        # Явна область зберігає введення й доступність стандартного QSpinBox.
        self.lineEdit().setGeometry(11, 1, max(1, self.width() - 22), max(1, self.height() - 2))


class SearchLimit(ReferenceCount):
    """Use keys or the step buttons. Scrolling the page never edits a budget."""

    def wheelEvent(self, event):
        event.ignore()


class SettingsChoice(QComboBox):
    """Let the scroll area handle the wheel until the choices are open."""

    def wheelEvent(self, event):
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()


class SettingsDialog(QDialog):
    def __init__(self, settings, parent):
        super().__init__(parent)
        workspace = data_directory(PROGRAM_DIR)
        settings, _ = normalize_settings(settings, workspace)
        tr = self.ui_text = UiText(settings.get("language", DEFAULT_LANGUAGE))
        self.setWindowTitle(tr("Налаштування LazyRef"))
        self.setMinimumSize(550, 418)
        self.resize(654, min(675, self.screen().availableGeometry().height() - 70))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(23, 18, 23, 18)
        layout.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(tr.label("Налаштування", "title"), 1)
        self.guide_button = tr.button("Відкрити інструкцію")
        self.guide_button.setObjectName("ghost")
        decorate(self.guide_button, "book")
        self.guide_button.clicked.connect(self.open_guide)
        top.addWidget(self.guide_button)
        layout.addLayout(top)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        main = self._page("Основне")
        self._general(main, settings, workspace)
        self._advanced(main, settings)
        main.addStretch()
        sources = self._page("Джерела")
        self._sources(sources, settings)
        sources.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.save = buttons.button(QDialogButtonBox.StandardButton.Save)
        self.save.setText(tr("Зберегти"))
        self.save.setObjectName("primary")
        self.save.setDefault(True)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Скасувати"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.output.textChanged.connect(self._folder_changed)
        self._folder_changed(self.output.text())
        for widget_type in (QLineEdit, QComboBox, QSpinBox):
            for field in self.findChildren(widget_type):
                if not isinstance(field.parentWidget(), QSpinBox):
                    field.setMinimumHeight(38)

    def _page(self, title):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        box = QVBoxLayout(content)
        box.setContentsMargins(2, 15, 11, 6)
        box.setSpacing(11)
        scroll.setWidget(content)
        self.tabs.addTab(scroll, self.ui_text(title))
        return box

    def _general(self, main, settings, workspace):
        tr = self.ui_text
        language = QHBoxLayout()
        language.addWidget(tr.label("Мова інтерфейсу", "section"), 1)
        self.language = SettingsChoice()
        for code, name in LANGUAGES.items():
            self.language.addItem(name, code)
        self.language.setCurrentIndex(self.language.findData(tr.language))
        self.language.setAccessibleName(tr("Мова інтерфейсу"))
        self.language.setMinimumWidth(164)
        language.addWidget(self.language)
        main.addLayout(language)
        main.addWidget(tr.label("Фото", "subheading"))
        self.high_quality_only = QCheckBox(tr("Висока роздільність"))
        self.high_quality_only.setChecked(settings.get("high_quality_only", False))
        self.high_quality_only.setAccessibleDescription(tr(QUALITY_DESCRIPTION))
        main.addWidget(self.high_quality_only)
        resolution = tr.label(QUALITY_DESCRIPTION, "muted", True)
        resolution.setIndent(27)
        main.addWidget(resolution)
        self.artistic_nudity = QCheckBox(tr("Дозволяти художню натуру дорослих (18+)"))
        self.artistic_nudity.setChecked(settings.get("artistic_nudity", False))
        self.artistic_nudity.setToolTip(tr("Дозволяє нееротичні анатомічні референси дорослих в обох режимах перевірки."))
        main.addWidget(self.artistic_nudity)
        main.addSpacing(6)
        main.addWidget(tr.label("Папка збереження", "subheading"))
        row = QHBoxLayout()
        self.output = FolderLine(settings.get("output_dir", str(workspace / "references")))
        self.output.setAccessibleName(tr("Папка збереження"))
        self.output.setPlaceholderText(tr("Обери папку для результатів."))
        self.output.setAcceptDrops(False)
        row.addWidget(self.output, 1)
        self.browse = tr.button("Обрати папку")
        decorate(self.browse, "folder")
        self.browse.clicked.connect(self.choose_output)
        row.addWidget(self.browse)
        main.addLayout(row)
        main.addWidget(tr.label("У кожної папки своя історія для «Тільки нові фото».", "muted", True))
        self.history_button = tr.button("Очистити історію пошуків…")
        self.history_button.setObjectName("ghost")
        self.history_button.clicked.connect(self.open_history)
        decorate(self.history_button, "history")
        main.addWidget(self.history_button, alignment=Qt.AlignmentFlag.AlignLeft)
        main.addSpacing(4)

    def _folder_changed(self, path):
        self.output.setToolTip(path)
        # Cleanup is immediate. Only offer it for the currently saved destination.
        active = getattr(self.parentWidget(), "settings", {}).get("output_dir")
        self.history_button.setEnabled(bool(path.strip()) and path == active)
        self.history_button.setToolTip("" if path == active else self.ui_text("Спочатку збережи вибір папки."))
        self.save.setEnabled(bool(path.strip()))

    def choose_output(self):
        folder = QFileDialog.getExistingDirectory(self, self.ui_text("Куди зберігати референси"), self.output.text())
        if folder:
            self.output.setText(folder)

    def _advanced(self, main, settings):
        tr = self.ui_text
        self.advanced_button = QPushButton()
        self.advanced_button.setCheckable(True)
        self.advanced_button.setAutoDefault(False)
        self.advanced_button.setObjectName("disclosure")
        self.advanced_button.setAccessibleName(tr("Додаткові налаштування"))
        main.addWidget(self.advanced_button)
        self.advanced = QWidget()
        box = QVBoxLayout(self.advanced)
        box.setContentsMargins(2, 4, 2, 7)
        box.setSpacing(10)
        main.addWidget(self.advanced)
        self.advanced_button.toggled.connect(self._toggle_advanced)
        self._toggle_advanced(False)
        box.addWidget(tr.label("Глибина пошуку", "subheading"))
        limits = QHBoxLayout()
        for name, title, low, high, default in (
            ("discovery_limit", "Кандидатів", 20, 300, 200),
            ("detail_limit", "Детальних оцінок", 8, 120, 40),
            ("search_rounds", "Раундів", 1, 8, 6),
        ):
            column = QVBoxLayout()
            column.addWidget(tr.label(title, "fieldLabel"))
            control = SearchLimit()
            control.setAccessibleName(tr(title))
            control.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            control.setRange(low, high)
            control.setValue(settings.get(name, default))
            control.setSingleStep(20 if name == "discovery_limit" else 1)
            setattr(self, name, control)
            control.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            control.setAlignment(Qt.AlignmentFlag.AlignCenter)
            buttons = QHBoxLayout()
            buttons.setSpacing(5)
            for symbol, step in (("−", control.stepDown), ("+", control.stepUp)):
                button = QPushButton(symbol)
                button.setAutoDefault(False)
                button.setAccessibleName(tr(title) + " " + symbol)
                button.setFixedWidth(34)
                button.clicked.connect(step)
                buttons.addWidget(button)
            buttons.insertWidget(1, control, 1)
            column.addLayout(buttons)
            limits.addLayout(column, 1)
        box.addLayout(limits)
        box.addWidget(tr.label("Ліміти визначають максимум перевірок. Коли точних збігів достатньо, Hybrid може зупинитися раніше.", "muted", True))
        self.enhanced_dedup = QCheckBox(tr("Посилений відсів повторів"))
        self.enhanced_dedup.setChecked(settings.get("enhanced_dedup", False))
        self.enhanced_dedup.setToolTip(tr("Додатково порівнює перевірені фото з помірним обрізанням або водяним знаком. Локально, без окремих викликів Codex."))
        box.addWidget(self.enhanced_dedup)
        self.reuse_cache = QCheckBox(tr("Кеш фото й оцінок"))
        self.reuse_cache.setChecked(settings.get("reuse_cache", True))
        box.addWidget(self.reuse_cache)
        box.addWidget(tr.label("Кеш пришвидшує повторні пошуки. «Тільки нові фото» й далі приховує видані кадри.", "muted", True))
        self.screenshots = QCheckBox(tr("Скріншот, якщо фото не завантажується"))
        self.screenshots.setChecked(settings.get("screenshots", True))
        verification = getattr(self.parentWidget(), "verify_sources", None)
        self.screenshots.setVisible(verification.isChecked() if verification is not None
                                    else settings.get("verify_sources", True))
        box.addWidget(self.screenshots)
        box.addWidget(tr.label("Виконання пошуку", "subheading"))
        self.schedule = SettingsChoice()
        self.schedule.setAccessibleName(tr("Виконання пошуку"))
        self.schedule.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        schedules = {
            "pipeline": ("Пошук і відбір разом",
                         "Перші фото видно ще під час пошуку. За наявності зразка Hybrid у фоні порівнює "
                         "позу за видимими частинами тіла. За слабких ознак зберігається звичайний відбір."),
            "classic": ("Класичний відбір",
                        "Вебпошук і відбір ідуть разом. Спершу накопичується більша група фото. "
                        "Вебраунди йдуть по одному, зразок використовується під час детальної перевірки."),
            "sequential": ("Послідовно",
                           "Один запит до Codex за раз. Обери цей режим, якщо сервіс обмежує одночасні запити."),
        }
        for key, (title, _) in schedules.items():
            self.schedule.addItem(tr(title), key)
        self.schedule.setCurrentIndex(max(0, self.schedule.findData(settings.get("search_schedule", "pipeline"))))
        box.addWidget(self.schedule)
        hint = tr.label("", "muted", True)
        box.addWidget(hint)

        def schedule_changed():
            description = tr(schedules[self.schedule.currentData()][1])
            hint.setText(description)
            self.schedule.setAccessibleDescription(description)

        self.schedule.currentIndexChanged.connect(schedule_changed)
        schedule_changed()
        box.addWidget(tr.label("Codex CLI", "fieldLabel"))
        self.path = QLineEdit(settings.get("codex_path", ""))
        self.path.setAccessibleName("Codex CLI")
        self.path.setPlaceholderText(tr("Знайти codex.exe автоматично"))
        box.addWidget(self.path)

    def _toggle_advanced(self, expanded):
        caption = self.ui_text("Додаткові налаштування")
        self.advanced_button.setText(caption)
        decorate(self.advanced_button, "down" if expanded else "right", size=16)
        self.advanced.setVisible(expanded)
        if expanded:
            QTimer.singleShot(0, self, self._reveal_advanced)

    def _reveal_advanced(self):
        if self.advanced_button.isChecked():
            scroll = self.tabs.widget(0)
            scroll.verticalScrollBar().setValue(self.advanced_button.y() - 5)

    def _sources(self, box, settings):
        tr = self.ui_text
        box.addWidget(tr.label("Фотокаталоги", "subheading"))
        form = QFormLayout()
        form.setVerticalSpacing(12)
        form.setHorizontalSpacing(18)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        box.addLayout(form)
        self.public_photo_search = QCheckBox(tr("Відкриті фотокаталоги"))
        self.public_photo_search.setChecked(settings.get("public_photo_search", False))
        try:
            has_key = openverse_credentials.load_client() is not None
            key_status = ("Ключ Openverse збережено у Windows." if has_key else
                          "Openverse без ключа має нижчий ліміт запитів.")
        except (OSError, ValueError):
            key_status = "Не вдалося прочитати ключ Openverse у Windows."
        self.openverse_status = tr.label(key_status, "muted", True)
        catalog_hint = tr.label("У широкому пошуку LazyRef використовує Wikimedia Commons та Openverse. "
                                "Обидва сервіси отримають короткий текстовий запит із плану пошуку без зображення. "
                                "Openverse не схвалював і не сертифікував LazyRef.", "muted", True)
        self.public_photo_search.setAccessibleDescription(self.openverse_status.text() + " " + catalog_hint.text())
        form.addRow(self.public_photo_search, self.openverse_status)
        form.addRow(catalog_hint)
        self.pexafy_search = QCheckBox(tr("Пошук у Pexafy"))
        self.pexafy_search.setChecked(settings.get("pexafy_search") is True)
        try:
            status = ("Ключ Pexafy збережено у Windows." if pexafy_credentials.load_key() else
                      "Потрібен ключ Pexafy.")
        except (OSError, ValueError):
            status = "Не вдалося прочитати ключ Pexafy у Windows."
        self.pexafy_status = tr.label(status, "muted", True)
        pexafy_hint = tr.label("Pexafy отримує текст із плану пошуку. Передавання зменшеного фото можна "
                               "вибрати окремо для кожного пошуку зі зразком.", "muted", True)
        self.pexafy_search.setAccessibleDescription(self.pexafy_status.text() + " " + pexafy_hint.text())
        form.addRow(self.pexafy_search, self.pexafy_status)
        form.addRow(pexafy_hint)
        self.api_guide_button = tr.button("Як підключити фотокаталоги")
        self.api_guide_button.clicked.connect(lambda: self.open_guide(sources=True))
        form.addRow(self.api_guide_button)
        museums = tr.label("Музейні колекції", "section")
        form.addRow(museums)
        museum_hint = tr.label("Art Institute of Chicago та The Met отримують лише короткий текстовий запит. "
                               "LazyRef добирає зображення з відкритим доступом.", "muted", True)
        form.addRow(museum_hint)
        self.museum_photos = QCheckBox(tr("Архівні фотографії"))
        self.museum_art = QCheckBox(tr("Твори мистецтва"))
        for box, key, note in (
            (self.museum_photos, "museum_photos", "Пози, рух та історичний одяг."),
            (self.museum_art, "museum_art", "Живопис, рисунки та скульптури."),
        ):
            box.setChecked(settings.get(key) is True)
            detail = tr.label(note, "muted", True)
            box.setAccessibleDescription(detail.text() + " " + museum_hint.text())
            form.addRow(box, detail)

    def values(self):
        return {
            "language": self.language.currentData(), "output_dir": self.output.text().strip(),
            "high_quality_only": self.high_quality_only.isChecked(),
            "artistic_nudity": self.artistic_nudity.isChecked(),
            "search_schedule": self.schedule.currentData(),
            "discovery_limit": self.discovery_limit.value(), "detail_limit": self.detail_limit.value(),
            "search_rounds": self.search_rounds.value(), "codex_path": self.path.text().strip(),
            "reuse_cache": self.reuse_cache.isChecked(), "enhanced_dedup": self.enhanced_dedup.isChecked(),
            "screenshots": self.screenshots.isChecked(),
            "public_photo_search": self.public_photo_search.isChecked(),
            "pexafy_search": self.pexafy_search.isChecked(),
            "museum_photos": self.museum_photos.isChecked(), "museum_art": self.museum_art.isChecked(),
        }

    def open_guide(self, *, sources=False):
        guide = GuideDialog(self.language.currentData(), self)
        if sources:
            guide.tabs.setCurrentIndex(1)
        guide.exec()
        guide.deleteLater()

    def open_history(self):
        from .history_ui import HistoryDialog
        window = self.parentWidget()
        if not window or not window.can_delete_image():
            return
        dialog = HistoryDialog(window.settings["output_dir"], self.language.currentData(), self)
        dialog.exec()
        if dialog.worker.report and dialog.worker.report.sessions:
            window.last_continuation = None
            window.more_search_button.hide()
            if window.reviewed and not window.reviewed.path.is_file():
                window.reviewed = None
                window.reviewed_button.hide()
            if window.last_search_request:
                window.last_search_request = replace(window.last_search_request, continuation=None)
            # A resumed search can refer to a service copy of its guide.
            request = window.last_search_request
            if request and request.reference_image and not request.reference_image.exists():
                window.last_search_request = None
                window.repeat_search_button.hide()
                window.repeat_hint.hide()
                window.guide_banner.hide()
            if window.selected_library_image and not window.selected_library_image.path.exists():
                window.clear_input_image()
        dialog.deleteLater()
