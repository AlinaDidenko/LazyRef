"""Local side-by-side photo viewer. Reads only the selected guide and result files."""

from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from .organization_ui import star_icon
from .studio_art import CardText, Photo, decorate
from .ui_text import plain_label, text_for


class CompareDialog(QDialog):
    def __init__(self, cards, index, guide, parent, *, open_source, save_copy=None, is_saved=None):
        super().__init__(parent)
        if not 0 <= index < len(cards):
            raise ValueError("Invalid photo index")
        self.cards = list(cards)
        self.index = index
        self.guide = guide
        self._open_source = open_source
        self._save_copy = save_copy
        self._is_saved = is_saved
        self._points = {}
        self._jobs = {}
        self._engine = None
        self._worker = None
        self._timer = QTimer(self)
        self._timer.setInterval(65)
        self._timer.timeout.connect(self._display_points)
        self.finished.connect(self._stop)
        tr = self.ui_text = text_for(parent)
        self.setWindowTitle(tr("Порівняння зі зразком" if guide else "Перегляд фото"))
        screen = parent.screen().availableGeometry()
        self.resize(min(1290 if guide else 935, screen.width()-46), min(860, screen.height()-64))
        self.setMinimumSize(720, 465)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(21, 17, 21, 19)
        outer.setSpacing(11)
        tools = QHBoxLayout()
        self.previous = decorate(QPushButton(), "left")
        self.next = decorate(QPushButton(), "right")
        self.counter = plain_label("", "section")
        self.counter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.counter.setMinimumWidth(75)
        for btn,step,caption in ((self.previous,-1,"Попереднє фото"),(self.next,1,"Наступне фото")):
            btn.setFixedSize(38,36)
            btn.setStyleSheet("padding: 4px;")
            btn.setAutoDefault(False)
            btn.setAccessibleName(tr(caption))
            btn.setToolTip(tr(caption))
            btn.clicked.connect(lambda checked=False, delta=step: self.move_by(delta))
        tools.addWidget(self.previous)
        tools.addWidget(self.counter)
        tools.addWidget(self.next)
        tools.addSpacing(15)
        self.show_guide = QCheckBox(tr("Зразок поруч"))
        self.show_guide.setChecked(bool(guide))
        self.show_guide.setVisible(bool(guide))
        self.show_guide.toggled.connect(self._toggle_guide)
        tools.addWidget(self.show_guide)
        tools.addSpacing(10)
        self.overlay = QCheckBox(tr("Показати позу"))
        self.overlay.setToolTip(tr("Орієнтовні опорні точки на фото. Обчислення локальне, без викликів API й Codex."))
        self.overlay.toggled.connect(self._layers)
        tools.addWidget(self.overlay)
        tools.addStretch()
        close = tr.button("Закрити")
        close.clicked.connect(self.reject)
        tools.addWidget(close)
        outer.addLayout(tools)
        panes = QHBoxLayout()
        panes.setSpacing(14)
        self.left = QWidget()
        left = QVBoxLayout(self.left)
        left.setContentsMargins(0,0,0,0)
        left.addWidget(tr.label("ЗРАЗОК", "eyebrow"))
        self.sample = Photo(guide, self.left, target=(1720,1440))
        left.addWidget(self.sample,1)
        self.left.setVisible(bool(guide))
        panes.addWidget(self.left,1)
        actual = QVBoxLayout()
        self.heading = plain_label("", "eyebrow")
        actual.addWidget(self.heading)
        self.photo = Photo(parent=self, target=(1820,1500))
        actual.addWidget(self.photo,1)
        panes.addLayout(actual,1)
        outer.addLayout(panes,1)
        self.pose_note = plain_label("", "muted", True)
        outer.addWidget(self.pose_note)
        footer = QHBoxLayout()
        meta = QVBoxLayout()
        self.title = plain_label("", "section", True)
        meta.addWidget(self.title)
        self.provenance = CardText()
        meta.addWidget(self.provenance)
        footer.addLayout(meta,1)
        self.source = decorate(tr.button("Джерело"), "link")
        self.source.clicked.connect(self.open_page)
        footer.addWidget(self.source)
        self.favorite = tr.button("Обране")
        self.favorite.setIconSize(QSize(21,21))
        self.favorite.clicked.connect(self.toggle_favorite)
        footer.addWidget(self.favorite)
        self.keep = decorate(tr.button("До галереї"), "library")
        self.keep.setAutoDefault(False)
        self.keep.clicked.connect(self.save_current)
        self.keep.setVisible(save_copy is not None)
        footer.addWidget(self.keep)
        outer.addLayout(footer)
        details = QScrollArea()
        details.setWidgetResizable(True)
        details.setMaximumHeight(92)
        details.setMinimumHeight(50)
        self.reason = plain_label("", "muted", True)
        self.reason.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.reason.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        details.setWidget(self.reason)
        self.details = details
        outer.addWidget(details)
        QShortcut(QKeySequence(Qt.Key.Key_Left), self, activated=self.previous.click)
        QShortcut(QKeySequence(Qt.Key.Key_Right), self, activated=self.next.click)
        self.display()

    def move_by(self, delta):
        if 0 <= self.index + delta < len(self.cards):
            self.index += delta
            self.display()

    def display(self):
        tr = self.ui_text
        i = self.index
        self.previous.setEnabled(i>0)
        self.next.setEnabled(i+1<len(self.cards))
        self.counter.setText(f"{i+1} / {len(self.cards)}")
        asset = self.cards[i].asset
        self.heading.setText(tr("ЗНАЙДЕНЕ ФОТО") if not asset.candidate.is_museum_art else tr("ТВІР МИСТЕЦТВА"))
        self.photo.load(asset.path)
        self.photo.setText("" if self.photo.available else tr("Зображення недоступне"))
        self.sample.setText("" if self.sample.available else tr("Зразок недоступний"))
        a = asset.assessment
        tag = tr("Близький збіг" if asset.is_close else "Часткова альтернатива")
        self.title.setText(f"{tag}   ·   {asset.width} × {asset.height} px   ·   " +
                           tr("Оцінка ШІ {score}/100", score=a.score))
        self.provenance.setText("   ·   ".join(filter(None, (asset.candidate.source,
            asset.candidate.creator, "" if a.verify_sources else tr("Походження не перевірено")))))
        self.provenance.setToolTip(self.provenance.text())
        if self._save_copy is not None:
            self.refresh_save()
        lines = [a.reason]
        if a.unmet_criteria:
            lines.append(tr("Не підтверджено: {criteria}", criteria=", ".join(a.unmet_criteria)))
        if a.unmet_preferences:
            lines.append(tr("Відмінності в деталях: {details}", details=", ".join(a.unmet_preferences)))
        self.reason.setText("\n".join(filter(None, lines)))
        self.details.verticalScrollBar().setValue(0)
        self.source.setVisible(bool(asset.candidate.page_url))
        self.refresh_favorite()
        self._layers()

    def refresh_save(self):
        key = self.cards[self.index].asset.candidate.id
        saved = self._is_saved(key) if self._is_saved else False
        self.keep.setEnabled(not saved and self.photo.available)
        self.keep.setText(self.ui_text("Збережено в галереї" if saved else "До галереї"))

    def save_current(self):
        if self._save_copy and self.keep.isEnabled():
            self._save_copy(self.cards[self.index].asset.candidate.id, self.keep)
            self.refresh_save()

    def open_page(self):
        self._open_source(self.cards[self.index].asset.candidate.page_url)

    def toggle_favorite(self):
        button = getattr(self.cards[self.index], "favorite_button", None)
        if button and button.isEnabled():
            button.click()
            self.refresh_favorite()

    def refresh_favorite(self):
        button = getattr(self.cards[self.index], "favorite_button", None)
        self.favorite.setVisible(button is not None)
        if button:
            self.favorite.setEnabled(button.isEnabled())
            self.favorite.setIcon(star_icon(button.isChecked()))
            self.favorite.setText(self.ui_text("В обраному" if button.isChecked() else "В обране"))

    def _toggle_guide(self, checked):
        self.left.setVisible(checked)
        self._layers()

    def _estimate(self, path):
        # Serialized per viewer. No Qt objects, network or file writes on this thread.
        if self._engine is None:
            from .pose_landmarks import BodyEstimator
            self._engine = BodyEstimator()
        return self._engine.measure(path, for_display=True)

    def _visible(self):
        data = [(self.photo, self.cards[self.index].asset.path)]
        if self.guide and self.show_guide.isChecked():
            data.insert(0,(self.sample,self.guide))
        return data

    def _layers(self):
        self._timer.stop()
        self.photo.overlay(None)
        self.sample.overlay(None)
        active = self.overlay.isChecked()
        self.pose_note.setVisible(active)
        wanted = {p for _,p in self._visible()} if active else set()
        for path,work in list(self._jobs.items()):
            if path not in wanted and work.cancel():
                del self._jobs[path]
        if not active:
            return
        if self._worker is None:
            self._worker = ThreadPoolExecutor(max_workers=1,thread_name_prefix="lazyref-viewer")
        for path in wanted:
            if path not in self._points and path not in self._jobs:
                self._jobs[path] = self._worker.submit(self._estimate, path)
        self._display_points()

    def _display_points(self):
        for path, work in list(self._jobs.items()):
            if work.done():
                try:
                    self._points[path] = work.result()
                except Exception:
                    self._points[path] = None
                del self._jobs[path]
        loading = missing = group = False
        for photo, path in self._visible():
            value = self._points.get(path)
            loading |= path in self._jobs
            group |= value == "group"
            missing |= value is None
            photo.overlay(value if isinstance(value, tuple) else None)
        if loading:
            self.pose_note.setText(self.ui_text("Визначаю положення тіла на цьому комп’ютері…"))
            self._timer.start()
            return
        self._timer.stop()
        message = ("Кілька людей у кадрі. Для точнішого порівняння обери фрагмент з однією людиною."
                   if group else "На одному із зображень замало видимих опорних точок."
                   if missing else "Лінії показують приблизну позу. Стрілки на клавіатурі перемикають фото.")
        self.pose_note.setText(self.ui_text(message))

    def _stop(self, *args):
        self._timer.stop()
        if self._worker is not None:
            self._worker.shutdown(wait=False, cancel_futures=True)
        self._points.clear()
        self._jobs.clear()
