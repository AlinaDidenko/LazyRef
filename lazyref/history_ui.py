"""One explicit confirmation for clearing private history in the selected folder."""

from pathlib import Path

from PySide6.QtCore import QThread, Qt, Slot
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QVBoxLayout

from .search_history import clear_search_history
from .ui_text import UiText, plain_label


class HistoryWorker(QThread):
    def __init__(self, folder, parent):
        super().__init__(parent)
        self.folder = folder
        self.report = None
        self.forget_photos = False

    def run(self):
        try:
            self.report = clear_search_history(self.folder, forget=self.forget_photos)
        except (OSError, ValueError, RuntimeError):
            self.report = None


class HistoryDialog(QDialog):
    def __init__(self, folder, language, parent=None):
        super().__init__(parent)
        tr = self.tr_text = UiText(language)
        self.setWindowTitle(tr("Історія пошуків"))
        self.setFixedWidth(540)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)
        layout.addWidget(tr.label("Очистити історію пошуків?", "section", True))
        layout.addWidget(tr.label("Лише в цій папці результатів", "muted"))
        try:
            path = Path(folder).expanduser().absolute() if str(folder).strip() else None
        except (OSError, RuntimeError, ValueError):
            path = None
        self.folder = plain_label(str(path) if path else tr("Обери папку для результатів."), wrap=True)
        self.folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.folder)
        layout.addWidget(tr.label(
            "LazyRef видалить службові копії завершених пошуків, їхні журнали витрат і текстові записи кешу. "
            "Наступний пошук може потребувати нових оцінок Codex.", wrap=True))
        layout.addWidget(tr.label(
            "Збережені референси, звіти з описами й джерелами, обране, колекції, ШІ-зразки та незавершені добірки залишаться. "
            "Кешовані фото зберігаються до звичайного очищення кешу.", "muted", True))
        self.forget_photos = QCheckBox(tr("Також забути фото з попередніх добірок"))
        self.forget_photos.setToolTip(tr("Після цього ті самі кадри можуть з’явитися в пошуку знову. Файли залишаться."))
        layout.addWidget(self.forget_photos)
        self.status = tr.label("Цю дію неможливо скасувати.", wrap=True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        self.cancel = tr.button("Скасувати")
        self.cancel.setDefault(True)
        self.cancel.clicked.connect(self.reject)
        self.clear = tr.button("Очистити історію")
        self.clear.setAutoDefault(False)
        self.clear.setEnabled(path is not None)
        self.clear.clicked.connect(self.start_cleanup)
        buttons.addWidget(self.cancel)
        buttons.addStretch()
        buttons.addWidget(self.clear)
        self.worker = HistoryWorker(path, self)
        self.worker.finished.connect(self.finished_cleanup)

    def start_cleanup(self):
        self.clear.setEnabled(False)
        self.worker.forget_photos = self.forget_photos.isChecked()
        self.forget_photos.setEnabled(False)
        self.cancel.setEnabled(False)
        self.status.setText(self.tr_text("Очищаю історію…"))
        self.worker.start()

    @Slot()
    def finished_cleanup(self):
        tr = self.tr_text
        self.cancel.setText(tr("Закрити"))
        self.cancel.setEnabled(True)
        self.clear.hide()
        report = self.worker.report
        if report is None:
            self.status.setText(tr("Не вдалося очистити історію. Перевір папку результатів і права доступу."))
        else:
            text = tr("Видалено пошуків: {sessions} · журналів: {logs} · записів кешу: {entries}. "
                      "Залишено незавершених добірок: {pending}.",
                      sessions=report.sessions, logs=report.logs, entries=report.cache_entries, pending=report.pending)
            if report.skipped:
                text += " " + tr("Пропущено зайнятих або недоступних записів: {count}.", count=report.skipped)
            self.status.setText(text)

    def reject(self):
        if not self.worker.isRunning():
            super().reject()
