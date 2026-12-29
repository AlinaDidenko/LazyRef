"""Responsive local result filters. Never re-run a search or change exported order."""

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, QTimer, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout,
                               QSizePolicy, QVBoxLayout, QWidget)

from .pose_viewer import CompareDialog
from .studio_art import Photo, decorate
from .ui_text import plain_label


class SearchActivity(QWidget):
    """A user-owned guide and aggregate counts, separate from approved photos."""
    def __init__(self, tr):
        super().__init__()
        self.points = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 2)
        outer.setSpacing(10)
        self.guide = QWidget()
        column = QVBoxLayout(self.guide)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        tools = QHBoxLayout()
        tools.addWidget(tr.label("ЗРАЗОК", "eyebrow"))
        tools.addStretch()
        self.toggle = QCheckBox()
        tr.set(self.toggle, "setText", "Показати позу")
        tr.set(self.toggle, "setToolTip", "Показує орієнтовне положення тіла на зразку. На порядок фото не впливає.")
        self.toggle.toggled.connect(self._display)
        tools.addWidget(self.toggle)
        column.addLayout(tools)
        self.photo = Photo(target=(1040, 740))
        self.photo.setMinimumHeight(38)
        column.addWidget(self.photo, 1)
        outer.addWidget(self.guide, 1)
        self.counts = QFrame()
        self.counts.setObjectName("scanStats")
        self.counts.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        grid = QGridLayout(self.counts)
        grid.setContentsMargins(9, 8, 9, 10)
        grid.setVerticalSpacing(1)
        self.values = []
        for i, caption in enumerate(("Кандидати", "Оцінені мініатюри", "Перспективні")):
            value = plain_label("", "scanNumber")
            text = tr.label(caption, "fieldLabel", True)
            for row, widget in enumerate((value, text)):
                widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
                grid.addWidget(widget, row, i)
            grid.setColumnStretch(i, 1)
            self.values.append(value)
        tr.set(self.counts, "setToolTip", "Перспективні кадри пройшли попередній відбір. Остаточна оцінка може змінитися.")
        outer.addWidget(self.counts)
        self.clear()

    def clear(self):
        self.hide()
        self.guide.hide()
        self.counts.hide()
        self.points = None
        self.screened = 0
        self.photo.load(None)
        self.toggle.hide()
        self.toggle.setChecked(True)
        for label in self.values:
            label.clear()

    def start(self, path):
        if self.photo.load(path):
            self.guide.show()
            self.show()
        return self.photo.thumbnail(65)

    def report(self, event, data):
        if event == "counts":
            self.screened = data[1]
            for label, value in zip(self.values, data, strict=True):
                label.setText(str(value))
            self.counts.show()
            self.show()
        elif event == "guide" and self.photo.available:
            self.points = data
            self.toggle.show()
            self._display()

    def _display(self):
        self.photo.overlay(self.points if self.toggle.isChecked() else None)


class ResultBoard(QObject):
    def __init__(self, window, layout, open_source):
        super().__init__(window)
        self.window = window
        self.open_source = open_source
        self.cards = []
        self.showing = []
        self.headings = []
        self.columns = 0
        self.guide = None
        self.profile = ""
        tr = window.ui_text
        row = QHBoxLayout()
        row.setSpacing(8)
        self.filter = QComboBox()
        self.filter.setMinimumWidth(146)
        self.filter.setMaximumWidth(195)
        self.filter.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        tr.set(self.filter, "setAccessibleName", "Показати результати")
        self.filter.currentIndexChanged.connect(self._filtered)
        self.filter.hide()
        row.addWidget(self.filter)
        self.view = tr.button("Переглянути")
        decorate(self.view, "expand", size=16)
        self.view.clicked.connect(lambda: self.open())
        self.view.hide()
        row.addWidget(self.view)
        row.addStretch()
        row.addWidget(window.reviewed_button)
        layout.addLayout(row)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self._resize)
        window.scroll.viewport().installEventFilter(self)
        window.organizer.changed.connect(self.refresh_favorites)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize and self.cards:
            self.timer.start()
        return False

    def _resize(self):
        if self.cards and self._count() != self.columns:
            self.render()

    def _count(self):
        available = self.window.scroll.viewport().width() - 12
        return max(1, min(5, (available+12)//293))

    def clear(self):
        self.timer.stop()
        self.filter.hide()
        self.view.hide()
        self.guide = None
        if not self.cards and not self.headings:
            return
        for card in self.cards:
            card.hide()
            card.deleteLater()
        self.cards = []
        self.showing = []
        self._empty_grid()

    def _empty_grid(self):
        grid = self.window.grid
        while grid.count():
            grid.takeAt(0)
        for label in self.headings:
            label.hide()
            label.deleteLater()
        self.headings = []
        for c in range(self.columns):
            grid.setColumnStretch(c, 0)
        self.columns = 0

    @staticmethod
    def _favorite(card):
        return hasattr(card, "favorite_button") and card.file_actions.organizer.state.favorite(card.file_actions.item)

    def setup(self, cards, profile, guide):
        self.profile = profile
        self.cards = cards
        self.guide = guide
        if not cards:
            return
        tr = self.window.ui_text
        tr.set(self.view, "setText", "Порівняти" if guide else "Переглянути")
        tr.set(self.view, "setToolTip", "Порівняти зі зразком поруч" if guide else "Переглянути фото по одному")
        decorate(self.view, "compare" if guide else "expand", size=16)
        self.filter.show()
        self.view.show()
        self._options("all")
        self.render()
        self.window.scroll.verticalScrollBar().setValue(0)

    def _options(self, selected):
        if not self.cards:
            return
        n = len(self.cards)
        close = sum(card.asset.is_close for card in self.cards)
        saved = sum(bool(self._favorite(card)) for card in self.cards)
        tr = self.window.ui_text
        with QSignalBlocker(self.filter):
            self.filter.clear()
            for title, k, number in (("Усі", "all", n), ("Близькі", "close", close),
                                     ("Часткові", "partial", n-close), ("Обрані", "favorites", saved)):
                self.filter.addItem(f"{tr(title)}  ·  {number}", k)
            self.filter.setCurrentIndex(max(0, self.filter.findData(selected)))

    def refresh_favorites(self):
        if self.cards:
            selection = self.filter.currentData()
            self._options(selection)
            if selection == "favorites":
                self.render()

    def _filtered(self):
        if self.cards:
            self.render()
            self.window.scroll.verticalScrollBar().setValue(0)

    def _heading(self, text, row):
        label = self.window.ui_text.label(text, "section", True)
        self.headings.append(label)
        self.window.grid.addWidget(label, row, 0, 1, self.columns)

    def render(self):
        self._empty_grid()
        self.columns = self._count()
        grid = self.window.grid
        for c in range(self.columns):
            grid.setColumnStretch(c, 1)
        key = self.filter.currentData()
        self.showing = []
        for card in self.cards:
            match = (key == "all" or (key == "favorites" and self._favorite(card))
                     or (key == "close" and card.asset.is_close)
                     or (key == "partial" and not card.asset.is_close))
            if match:
                self.showing.append(card)
            else:
                card.hide()
        self.view.setEnabled(bool(self.showing) and not self.window._busy)
        if not self.showing:
            self._heading("Натисни зірочку на фото, щоб додати його в обране."
                          if key == "favorites" else "У цій добірці немає таких фото.", 0)
            return
        close = "Близькі пози — оточення й одяг можуть відрізнятися" if self.profile == "pose" else "Близькі збіги — усі ключові ознаки"
        row = 0
        for title, selected in ((close, True), ("Часткові збіги — підтверджено не всі умови", False)):
            group = [c for c in self.showing if bool(c.asset.is_close) == selected]
            if not group:
                continue
            self._heading(title, row)
            row += 1
            for i, card in enumerate(group):
                grid.addWidget(card, row+i//self.columns, i%self.columns)
                card.show()
            row += (len(group)+self.columns-1)//self.columns

    def remove(self, path):
        changed = False
        for card in self.cards[:]:
            if card.file_path == path:
                card.hide()
                card.deleteLater()
                self.cards.remove(card)
                changed = True
        if self.guide == path:
            self.guide = None
            self.window.ui_text.set(self.view, "setText", "Переглянути")
            decorate(self.view, "expand")
        if changed:
            if self.cards:
                self._options(self.filter.currentData())
                self.render()
            else:
                self.clear()
                self.window.show_content(self.window.empty)
                tr = self.window.ui_text
                tr.set(self.window.empty_title,"setText","У добірці не залишилося фото")
                tr.set(self.window.empty_caption,"setText","Можна почати новий пошук або відкрити галерею.")

    def open(self, card=None):
        if not self.showing or not self.window.can_delete_image():
            return
        index = self.showing.index(card) if card in self.showing else 0
        dialog = CompareDialog(self.showing, index, self.guide, self.window, open_source=self.open_source)
        dialog.exec()
        dialog.deleteLater()
