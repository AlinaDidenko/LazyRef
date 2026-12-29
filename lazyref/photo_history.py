"""Local, per-search photo fingerprints. Independent of the expiring search cache."""
from contextlib import closing, contextmanager
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata

from PIL import Image

from .i18n import translate
from .images import DuplicateIndex
from .library import is_link
from .models import check_cancel
from .photo_filters import ResultSelection


AUTO_DESCRIPTION = (
    "Знайди фото з такою самою позою й ракурсом. Порівняй видиме положення тіла, "
    "кінцівки й точки опори. Для фрагмента або предмета враховуй лише те, що видно.")
UNAVAILABLE = "Історія фото недоступна. Перевір папку результатів або вимкни «Тільки нові фото»."
NOT_SAVED = "Не вдалося записати історію фото. У наступній добірці можливі повтори."
_OLD_FOLDER = re.compile(r"LazyRef_\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d_\d{6}")
_OLD_FILE = re.compile(r"(?:partial/)?\d{2}_(?:close|partial)\.jpg")


def file_digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def scope_key(description, guide=""):
    # The same reference under a new filename and changes to count, model,
    # filtering and priorities should not resurrect the previous winners.
    if guide and description in (AUTO_DESCRIPTION, translate(AUTO_DESCRIPTION, "en")):
        description = AUTO_DESCRIPTION
    text = " ".join(unicodedata.normalize("NFC", description).casefold().split())
    return hashlib.sha256(json.dumps([text, guide], ensure_ascii=False).encode()).hexdigest()


def _database(output_dir):
    root = Path(output_dir).absolute()
    if str(root).startswith(("\\\\", "//")) or any(is_link(p) for p in (root, *root.parents)):
        raise OSError(UNAVAILABLE)
    folder = root / "_photo_history"
    folder.mkdir(exist_ok=True)
    if is_link(folder) or not folder.is_dir():
        raise OSError(UNAVAILABLE)
    path = folder / "photos.sqlite3"
    for suffix in ("", "-journal", "-wal", "-shm"):
        entry = folder / (path.name + suffix)
        try:
            if is_link(entry) or not entry.is_file() or entry.stat().st_nlink > 1:
                raise OSError(UNAVAILABLE)
        except FileNotFoundError:
            continue
    return path


@contextmanager
def _connect(root):
    try:
        path = _database(root)
    except (OSError, ValueError):
        raise OSError(UNAVAILABLE) from None
    try:
        with closing(sqlite3.connect(path, timeout=4)) as db:
            db.execute("PRAGMA trusted_schema = OFF")
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE IF NOT EXISTS photos(
                        scope TEXT NOT NULL, pixels TEXT NOT NULL, ph TEXT, dh TEXT,
                        r REAL, g REAL, b REAL, ratio REAL, encoded TEXT, owner TEXT, frames TEXT,
                        PRIMARY KEY(scope,pixels)) WITHOUT ROWID;
                    CREATE TABLE IF NOT EXISTS imported(scope TEXT PRIMARY KEY) WITHOUT ROWID;
                    PRAGMA user_version = 1;
                    COMMIT;
                """)
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise OSError(UNAVAILABLE)
            with db:
                yield db
    except sqlite3.Error:
        raise OSError(UNAVAILABLE) from None


def forget_photos(output_dir):
    """Only on explicit request. Do not rediscover the forgotten exports."""
    with _connect(output_dir) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM photos")
        db.execute("DELETE FROM imported")
        db.execute("INSERT INTO imported VALUES ('*')")


def _row(scope, description, encoded, owner, frames=()):
    pixels, ph, dh, color, ratio, _ = description
    return (scope, pixels, str(ph), str(dh), *color, ratio, encoded, owner,
            json.dumps(frames, separators=(",", ":")) if frames else None)


def _same_framing(a, b):
    # Compare one full view against one crop. Never two arbitrary fragments.
    p, d, ratio, r, g, blue = a
    op, od, aspect, x, y, z = b
    return ((p ^ op).bit_count() <= 4 and (d ^ od).bit_count() <= 5
            and abs(ratio - aspect) < .02 * aspect
            and abs(r - x) + abs(g - y) + abs(blue - z) < 15)


def _frames(raw):
    if not raw or len(raw) > 16000:
        return []
    try:
        values = json.loads(raw)
        if (len(values) == 46 and all(type(p) is int and type(d) is int and
                isinstance(ratio, (int, float)) and 0 < ratio < 100 and
                all(type(c) is int and 0 <= c <= 255 for c in (r, g, b))
                for p, d, ratio, r, g, b in values)):
            return values
    except (ValueError, RecursionError, TypeError):
        pass
    return []


def _previous_exports(root, scope, cancel):
    """Bootstrap once per search, from local copies, never manifest URLs or guide paths."""
    for folder in root.glob("LazyRef_*"):
        if cancel is not None:
            check_cancel(cancel)
        if not _OLD_FOLDER.fullmatch(folder.name):
            continue
        manifest = folder / "manifest.json"
        try:
            if (is_link(folder) or is_link(manifest) or not manifest.is_file()
                    or manifest.stat().st_size > 20_000_000):
                continue
            doc = json.loads(manifest.read_bytes())
            guide = (doc.get("reference_guide") or {}).get("sha256", "")
            if (not isinstance(doc.get("description"), str) or not isinstance(guide, str)
                    or scope_key(doc["description"], guide) != scope):
                continue
            results = doc.get("results")
            if not isinstance(results, list):
                continue
            owner = (doc.get("review_session") or {}).get("id", "")
        except (OSError, ValueError, TypeError, RecursionError, AttributeError):
            continue
        for item in results[:40]:
            name = item.get("file") if isinstance(item, dict) else None
            if not isinstance(name, str) or not _OLD_FILE.fullmatch(name):
                continue
            if cancel is not None:
                check_cancel(cancel)
            path = folder / name
            try:
                if (is_link(path.parent) or is_link(path) or not path.is_file()
                        or path.stat().st_size > 20_000_000):
                    continue
                with Image.open(path) as image:
                    if image.format != "JPEG" or max(image.size) > 4096:
                        continue
                yield _row(scope, DuplicateIndex.describe(path), file_digest(path),
                           owner if isinstance(owner, str) and re.fullmatch("[a-f0-9]{32}", owner) else "")
            except (OSError, ValueError, TypeError, Image.DecompressionBombError):
                continue


class PhotoHistory:
    """Short transactions only. Do not hold a database lock during a search."""
    def __init__(self, request, prepared=None):
        self.selection = prepared if prepared is not None else ResultSelection(request.enhanced_dedup)
        self.previous_frames = []
        self.current_frames = {}
        self.root = Path(request.output_dir)
        self.enabled = request.tracks_photos
        self.filtering = request.only_new
        self.guide = request.reference_image
        self.description = request.description
        self.scope = ""
        self.signatures = {}
        self.encoded = set()
        self.pixels = set()
        self.similar = []
        self.ready = False

    def _read(self, db, owner=""):
        self.encoded.clear()
        self.pixels.clear()
        self.similar.clear()
        self.previous_frames.clear()
        # A retry finishes a partially exported collection, not a new search.
        rows = db.execute("SELECT pixels, ph, dh, r, g, b, ratio, encoded, frames FROM photos "
                          "WHERE scope = ? AND (? = '' OR owner != ?)", (self.scope, owner, owner))
        try:
            for pixels, ph, dh, r, g, b, ratio, encoded, frames in rows:
                if self.selection.enabled and (old := _frames(frames)):
                    self.previous_frames.append(old)
                self.pixels.add(pixels)
                self.encoded.add(encoded)
                self.similar.append((int(ph, 16), int(dh, 16), float(r), float(g), float(b), float(ratio)))
        except (ValueError, TypeError, OverflowError):
            raise OSError(UNAVAILABLE) from None

    def start(self, cancel=None, *, owner=""):
        if not self.enabled or self.ready:
            return
        self.scope = scope_key(self.description, file_digest(self.guide) if self.guide else "")
        if self.filtering:
            with _connect(self.root) as db:
                if not db.execute("SELECT 1 FROM imported WHERE scope IN (?, '*')", (self.scope,)).fetchone():
                    previous = list(_previous_exports(self.root, self.scope, cancel))
                    db.execute("BEGIN IMMEDIATE")
                    if not db.execute("SELECT 1 FROM imported WHERE scope IN (?, '*')", (self.scope,)).fetchone():
                        db.executemany("INSERT OR IGNORE INTO photos VALUES (?,?,?,?,?,?,?,?,?,?,?)", previous)
                        db.execute("INSERT INTO imported VALUES (?)", (self.scope,))
                    db.commit()
                self._read(db, owner)
        self.ready = True

    def seen(self, description):
        """Use DuplicateIndex thresholds with two compact 64-bit comparisons."""
        if not self.pixels:
            return False
        pixels, ph, dh, color, ratio, _ = description
        if pixels in self.pixels:
            return True
        p, d = int(str(ph), 16), int(str(dh), 16)
        r, g, b = color
        return any((p ^ op).bit_count() <= 4 and (d ^ od).bit_count() <= 6
                   and abs(ratio - aspect) < .12 and abs(r - x) + abs(g - y) + abs(b - z) < 66
                   for op, od, x, y, z, aspect in self.similar)

    def frames(self, asset):
        key = asset.candidate.id
        if key not in self.current_frames:
            self.current_frames[key] = self.selection.fingerprints(asset)
        return self.current_frames[key]

    def seen_crop(self, asset):
        if not self.previous_frames:
            return False
        current = self.frames(asset)
        return any(any(_same_framing(current[0], old) for old in previous)
                   or any(_same_framing(previous[0], new) for new in current[1:])
                   for previous in self.previous_frames)

    def describe(self, asset):
        key = asset.candidate.id
        if key not in self.signatures:
            self.signatures[key] = DuplicateIndex.describe(asset.path)
        return self.signatures[key]

    @contextmanager
    def publication(self, owner):
        self.start(owner=owner)
        with _connect(self.root) as db:
            db.execute("BEGIN IMMEDIATE")
            if self.filtering:
                # A second window might have finished since we last checked.
                self._read(db, owner)
            yield db

    def remember(self, db, assets, owner, originals=None):
        rows = []
        for asset in assets:
            source = originals[asset.candidate.id] if originals is not None else asset
            frames = self.frames(source) if self.selection.enabled else ()
            rows.append(_row(self.scope, self.describe(source), file_digest(asset.path), owner, frames))
        db.executemany("INSERT INTO photos VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(scope,pixels) "
                       "DO UPDATE SET frames=excluded.frames WHERE photos.frames IS NULL AND excluded.frames IS NOT NULL", rows)
