"""Collection controls. The sidebar prepares a search. The gallery stays local."""
from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QApplication, QButtonGroup, QHBoxLayout, QWidget

from .i18n import message_language
from .models import SearchContinuation, selection_limit
from .other_photos import OtherPhotos


class ModePicker(QWidget):
    changed = Signal(str)

    def __init__(self, tr, mode):
        super().__init__()
        self.tr = tr
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.group = QButtonGroup(self)
        self.more = tr.button("Більше варіантів")
        self.precise = tr.button("Точна поза")
        for value, button in (("more", self.more), ("precise", self.precise)):
            button.setCheckable(True)
            button.setObjectName("segment")
            self.group.addButton(button)
            row.addWidget(button)
            button.clicked.connect(lambda checked, key=value: self.changed.emit(key))
        tr.set(self.more, "setToolTip", "Додає придатні часткові збіги з уже перевірених фото.")
        tr.set(self.precise, "setToolTip", "Лише близькі збіги з усіма підтвердженими обов’язковими умовами.")
        self.set_mode(mode)

    def currentData(self):
        return "precise" if self.precise.isChecked() else "more"

    def set_mode(self, mode):
        (self.precise if mode == "precise" else self.more).setChecked(True)


def describe_selection(window):
    mode = window.selection_mode.currentData()
    limit = selection_limit(window.count.value(), mode)
    window.ui_text.set(window.selection_hint, "setText",
                       "До {limit} фото, включно з частковими збігами." if mode == "more" else
                       "До {limit} фото без часткових збігів.", limit=limit)


class CollectionView(QWidget):
    """Reuse the reviewed pool. A second click never creates another export."""

    def __init__(self, window):
        super().__init__()
        self.host = window
        self.tr = tr = window.ui_text
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self.picker = ModePicker(tr, "more")
        # A checked segment uses a wider semibold label. Leave room for two
        # digits and both languages before Qt measures the unchecked text.
        self.picker.more.setMinimumWidth(172)
        self.picker.precise.setMinimumWidth(140)
        self.picker.changed.connect(self.select)
        row.addWidget(self.picker)
        row.addWidget(tr.label("Без нового пошуку", "muted", True), 1)
        tr.set(self.picker.more, "setToolTip",
               "Показати всі варіанти. Додаткові фото збережуться в окремій підпапці цієї добірки.")
        self.clear()

    def clear(self):
        self.hide()
        self.reserve = None
        self.assets = {}
        self.ids = {}
        self.mode = ""
        self.profile = ""

    def bind(self, result):
        self.clear()
        w = self.host
        info = result.selection
        if not result.folder or result.export_pending or result.error or not info.get("more"):
            return
        self.mode = info["mode"]
        self.profile = result.search_profile
        self.picker.set_mode(self.mode)
        self.assets = {a.candidate.id: a for a in result.assets}
        self.ids = {mode: list(info[mode]) for mode in ("more", "precise")}
        if self.mode == "precise":
            missing = set(self.ids["more"]) - self.assets.keys()
            if missing:
                available = w.reviewed or OtherPhotos.from_export(result.folder)
                if (not available or result.pending_review or result.cancelled
                        or not missing.issubset(available.candidates)):
                    self.clear()
                    return
                self.reserve = replace(available, candidates=frozenset(missing))
                w.reviewed = replace(available, candidates=available.candidates - missing)
                if w.reviewed.candidates:
                    self.tr.set(w.reviewed_button, "setText", "Інші перевірені · {count}",
                                count=len(w.reviewed.candidates))
                else:
                    w.reviewed = None
                    w.reviewed_button.hide()
        self._counts()
        self.show()
        if not result.assets:
            self._empty()

    def _counts(self):
        self.tr.set(self.picker.more, "setText", "Більше варіантів · {count}", count=len(self.ids["more"]))
        self.tr.set(self.picker.precise, "setText", "Точна поза · {count}", count=len(self.ids["precise"]))

    def remove(self, path):
        for key in [k for k, a in self.assets.items() if a.path == path]:
            del self.assets[key]
            for ids in self.ids.values():
                if key in ids:
                    ids.remove(key)
            self._counts()
            if not self.ids["more"]:
                self.clear()

    def _empty(self):
        w = self.host
        self.tr.set(w.empty_title, "setText", "Точних збігів немає")
        self.tr.set(w.empty_caption, "setText",
                    "Відкрий «Більше варіантів», щоб переглянути вже перевірені фото.")

    def select(self, mode):
        w = self.host
        if not self.mode or mode == self.mode or w._busy:
            self.picker.set_mode(self.mode)
            return
        warnings = []
        if mode == "more" and self.reserve:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                with message_language(self.tr.language):
                    additions, signatures, warnings = self.reserve.expand()
            except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, RecursionError):
                self.picker.set_mode(self.mode)
                w.log("Додаткові фото недоступні. Перевір, чи збереглася історія пошуку.")
                return
            finally:
                QApplication.restoreOverrideCursor()
            self.reserve = None
            self.assets.update((a.candidate.id, a) for a in additions)
            if additions and w.last_search_request and w.last_search_request.search_strategy == "wide":
                previous = w.last_continuation or SearchContinuation()
                w.last_continuation = SearchContinuation(previous.signatures + signatures, previous.queries)
                w.more_search_button.show()
                w.more_search_button.setEnabled(True)
        self.mode = mode
        self.picker.set_mode(mode)
        self.assets = {key: a for key, a in self.assets.items() if a.path.is_file()}
        for name in self.ids:
            if name != "more" or not self.reserve:
                self.ids[name] = [key for key in self.ids[name] if key in self.assets]
        self._counts()
        assets = [self.assets[key] for key in self.ids[mode]]
        w.board.clear()
        w._take_cards()
        w._render_results(assets, self.profile)
        w.show_content(w.scroll if assets else w.empty)
        if not assets:
            if self.ids["more"]:
                self._empty()
            else:
                self.clear()
                self.tr.set(w.empty_title, "setText", "У добірці не залишилося фото")
                self.tr.set(w.empty_caption, "setText", "Можна почати новий пошук або відкрити галерею.")
        w.log("Показано фото без нового пошуку · {count}", count=len(assets))
        for warning in warnings:
            w.log(warning)
