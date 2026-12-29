"""Local read-only picker for eligible photos outside the exported selection."""
from dataclasses import dataclass, field, replace
import json
from pathlib import Path
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QGridLayout, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from .exporter import IncompleteExport, export_results, ranked_results
from .photo_history import PhotoHistory, NOT_SAVED
from .importing import import_reference
from .library import is_link
from .library_ui import show_error
from .photo_filters import high_resolution
from .review_session import ReviewSession
from .pose_review import check_saved_comparison
from .pose_viewer import CompareDialog
from .studio_art import decorate
from .ui_text import text_for


@dataclass
class OtherPhotos:
    path: Path
    result: Path
    candidates: frozenset[str]
    saved: dict = field(default_factory=dict)

    @classmethod
    def from_export(cls, folder):
        """Use only the completed export's metadata. Do not read image files here."""
        if not folder:
            return None
        try:
            folder = Path(folder).absolute()
            if str(folder).startswith(("\\\\", "//")):
                return None
            manifest = folder / "manifest.json"
            if (is_link(folder) or is_link(manifest) or not manifest.is_file()
                    or manifest.stat().st_size > 20_000_000):
                return None
            doc = json.loads(manifest.read_text(encoding="utf-8-sig"))
            switching = doc.get("selection_mode") == "precise" and doc.get("statistics", {}).get("selection", {}).get("more")
            if not switching and (doc.get("search_strategy") != "wide" or not doc.get("results")):
                return None
            session_id = (doc.get("review_session") or {}).get("id", "")
            if not re.fullmatch(r"[a-f0-9]{32}", session_id):
                return None
            # Only the sibling session under this output directory. Never follow
            # paths supplied in a manifest or trust them as a file picker.
            root = folder.parent / "_sessions"
            session = root / session_id
            path = session / "review.json"
            if any(is_link(p) for p in (root, session, path)) or not path.is_file():
                return None
            st = doc["statistics"]
            excluded = {item["source"]["id"] for item in doc["results"]}
            excluded.update(st.get("enhanced_duplicate_ids", ()))
            excluded.update(st.get("low_resolution_ids", ()))
            excluded.update(st.get("history_excluded_ids", ()))
            allowed = frozenset(item["id"] for item in st["evaluations"]
                                if item.get("accepted") is True and item["id"] not in excluded)
            return cls(path, folder, allowed) if allowed else None
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            return None

    def load(self):
        """Revalidate the session and the same checks as the original search."""
        if any(is_link(p) for p in (self.result, self.path, self.path.parent, self.path.parent.parent)):
            raise ValueError("Недоступна папка перевірених фото.")
        session = ReviewSession.load_metadata(self.path)
        if (session.data["id"] != self.path.parent.name or session.export_pending
                or Path(session.data.get("last_result") or "") != self.result):
            raise ValueError("Набір перевірених фото змінився.")
        request = session.saved_analysis_request()
        rows = {r["candidate"]["id"]: r for r in session.data["assets"]}
        files = [a for a in session.assets(request) if a.candidate.id in self.candidates
                 and a.review_owned and a.eligible_for(request)
                 and (not request.high_quality_only or high_resolution(a.width, a.height))]
        return session, rows, ranked_results(request, files)

    def expand(self):
        """Materialize missing results on explicit local switch, never on a new search."""
        session, _, files = self.load()
        source = session.saved_analysis_request()
        saved = session.data["statistics"].get("selection", {})
        allowed = set(saved.get("more", ())) - set(saved.get("precise", ()))
        if (source.selection_mode != "precise" or self.result.parent != source.output_dir
                or self.candidates != allowed or not files):
            raise ValueError("Набір перевірених фото змінився.")
        # A nested, separately catalogued collection preserves the original
        # exact export and protects session-owned files from card actions.
        request = replace(source, output_dir=self.result, selection_mode="more")
        history = PhotoHistory(source)
        stats = {"search_mode": "local_expansion", "review_session": session.descriptor(),
                 "warnings": [], "evaluations": [], "examined": 0}
        try:
            _, additions = export_results(request, files, session.data["plan"], stats, history=history)
        except IncompleteExport as exc:
            additions = exc.assets
            stats["warnings"].append(str(exc))
        return additions, tuple(history.describe(a) for a in additions), stats["warnings"]


def save_copy(session, row, workspace):
    """Export a new, independent library copy only upon a user's click."""
    src = session.owned_file(row["file"], row["sha256"])
    source = row["candidate"]
    parts = [session.data["request"]["description"][:950], source.get("creator", ""),
             source.get("license", ""), source.get("page_url") or source.get("image_url", "")]
    return import_reference(src, workspace, "\n".join(filter(None, parts))[:2000])


@dataclass(frozen=True)
class _Reviewed:
    # Only the current four cards have widgets. Allow browsing the whole
    # selection without decoding every full-size photo at once.
    asset: object


def _pose_order(session):
    """Use completed measurements from this exact session, without more inference."""
    try:
        req = session.saved_analysis_request()
        stats = {"pose_comparison": session.data["statistics"].get("pose_comparison")}
        check_saved_comparison(stats, req, session)
        saved = stats.get("pose_comparison") or {}
        signals = {k: v["pose"]["similarity"] for k, v in saved.get("items", {}).items()
                   if v.get("pose") and v["pose"]["support"] >= 62}
        return req.reference_image, signals
    except (ValueError, KeyError, TypeError, OSError, AttributeError, RuntimeError):
        return None, {}


class OtherPhotosDialog(QDialog):
    PAGE = 4

    def __init__(self, selection, loaded, workspace, card_type, parent):
        super().__init__(parent)
        self.selection, self.workspace, self.card_type = selection, workspace, card_type
        self.session, self.rows, self.assets = loaded
        self.original = tuple(self.assets)
        self.guide, self.scores = _pose_order(self.session)
        self._buttons = {}
        self.start = 0
        self.ui_text = tr = text_for(parent)
        self.setWindowTitle(tr("Інші перевірені фото"))
        bounds = self.screen().availableGeometry()
        self.resize(min(910, max(340, bounds.width()-80)), min(830, max(370, bounds.height()-80)))
        self.columns = 1 if self.width() < 660 else 2
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 15, 18, 15)
        outer.setSpacing(10)
        tools = QHBoxLayout()
        tools.addWidget(tr.label("Інші перевірені фото", "section", True))
        tools.addStretch()
        self.by_pose = QCheckBox(tr("Спершу схожі пози"))
        self.by_pose.setVisible(bool(self.guide and any(a.candidate.id in self.scores for a in self.assets)))
        self.by_pose.setToolTip(tr("Спочатку фото з найбільш схожим положенням тіла. Решта лишаються в списку."))
        self.by_pose.toggled.connect(self.reorder)
        tools.addWidget(self.by_pose)
        self.viewer = decorate(tr.button("Порівняти" if self.guide else "Переглянути"),
                               "compare" if self.guide else "expand", size=16)
        self.viewer.setAutoDefault(False)
        self.viewer.clicked.connect(lambda: self.compare(self.start))
        tools.addWidget(self.viewer)
        outer.addLayout(tools)
        outer.addWidget(tr.label("Ці кадри не ввійшли до основної добірки. Збережи потрібні в галерею до очищення історії пошуку.",
                                 "muted", True))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        outer.addWidget(self.scroll, 1)
        footer = QHBoxLayout()
        self.prev = tr.button("← Назад")
        self.next = tr.button("Далі →")
        close = tr.button("Закрити")
        self.counter = tr.label("", "muted")
        self.prev.clicked.connect(lambda: self.render(self.start-self.PAGE))
        self.next.clicked.connect(lambda: self.render(self.start+self.PAGE))
        close.clicked.connect(self.accept)
        for button in (self.prev, self.next, close):
            button.setAutoDefault(False)
        footer.addWidget(self.prev)
        footer.addWidget(self.counter)
        footer.addWidget(self.next)
        footer.addStretch(1)
        footer.addWidget(close)
        outer.addLayout(footer)
        self.render(0)

    def is_saved(self, key):
        return key in self.selection.saved and self.selection.saved[key].is_file()

    def reorder(self, checked):
        self.assets = list(self.original)
        if checked:
            self.assets.sort(key=lambda a: self.scores.get(a.candidate.id, -1), reverse=True)
        self.render(0)

    def compare(self, index):
        from .ui import open_source_url
        if not 0 <= index < len(self.assets):
            return
        dialog = CompareDialog([_Reviewed(a) for a in self.assets], index, self.guide, self,
                               open_source=open_source_url, save_copy=self.keep, is_saved=self.is_saved)
        dialog.exec()
        dialog.deleteLater()
        for key, button in self._buttons.items():
            if self.is_saved(key):
                self.mark_saved(button)

    def render(self, start):
        if not 0 <= start < len(self.assets):
            return
        self.start = start
        self._buttons.clear()
        end = min(start+self.PAGE, len(self.assets))
        tr = self.ui_text
        panel = QWidget(self.scroll)
        layout = QGridLayout(panel)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(11)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        for offset, asset in enumerate(self.assets[start:end]):
            # Only local preview/open actions. The session itself cannot be
            # deleted or marked as a permanent favourite from this dialog.
            card = self.card_type(asset, start+offset+1, preliminary=True, parent=panel)
            key = asset.candidate.id
            card.picture.enable_viewer()
            card.picture.setToolTip(tr("Порівняти зі зразком поруч" if self.guide else "Переглянути фото по одному"))
            card.picture.setAccessibleName(tr("Переглянути фото {number}", number=start+offset+1))
            card.picture.activated.connect(lambda i=start+offset: self.compare(i))
            button = tr.button("До галереї")
            self._buttons[key] = button
            button.setAutoDefault(False)
            button.setObjectName("saveReviewed")
            if self.is_saved(key):
                self.mark_saved(button)
            else:
                button.clicked.connect(lambda checked=False, k=key, b=button: self.keep(k, b))
            card.layout().insertWidget(3, button)
            layout.addWidget(card, offset//self.columns, offset%self.columns)
        self.scroll.setWidget(panel)
        self.scroll.verticalScrollBar().setValue(0)
        self.prev.setEnabled(start > 0)
        self.next.setEnabled(end < len(self.assets))
        tr.set(self.counter, "setText", "{first}–{last} із {count}", first=start+1, last=end, count=len(self.assets))

    def mark_saved(self, button):
        button.setEnabled(False)
        self.ui_text.set(button, "setText", "Збережено в галереї")

    def keep(self, key, button):
        if not button.isEnabled():
            return
        try:
            item = save_copy(self.session, self.rows[key], self.workspace)
        except (OSError, ValueError) as error:
            show_error(self, self.ui_text(str(error)))
            return
        self.selection.saved[key] = item.path
        self.mark_saved(button)
        try:
            request = self.session.saved_analysis_request()
            if request.tracks_photos:
                asset = next(a for a in self.assets if a.candidate.id == key)
                history = PhotoHistory(request)
                owner = self.session.data["id"]
                with history.publication(owner) as db:
                    history.remember(db, [asset], owner)
        except (ValueError, KeyError, OSError, StopIteration):
            show_error(self, self.ui_text(NOT_SAVED))
