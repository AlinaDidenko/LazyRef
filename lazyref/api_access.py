"""Opt-in OpenAI API access, with a separate confirmation per foreground action.

The Responses API cannot promise a grant-only debit on a paid organization.
Only the local user can choose to remember a particular key. This preference
is separate from ordinary settings, search requests and saved reviews.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from threading import Lock
from time import monotonic

from .i18n import translate
from .paths import PROGRAM_DIR, data_directory

_KEY_FILE = data_directory(PROGRAM_DIR) / ".env.local"
_KEY = re.compile(r"sk-[A-Za-z0-9_-]{20,1024}\Z")
_RUN = ContextVar("lazyref_api_run", default=None)
CONFIRM_SECONDS = 15 * 60
DEFAULT_MODEL = "gpt-6.2-astra"
MODELS = frozenset({"gpt-6-sol", "gpt-6.1-sol", "gpt-6.2-sol", "gpt-6-astra",
                    DEFAULT_MODEL, "gpt-6.3-astra", "gpt-6.1-terra", "gpt-6-luna"})


def _local_key():
    """Read one literal key. Never source the file or export an environment."""
    try:
        path = Path(_KEY_FILE)
        if path.is_symlink() or not path.is_file() or path.resolve() != path.absolute():
            return ""
        with path.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            return ""
        keys = []
        for line in raw.decode("utf-8-sig").splitlines():
            name, sep, value = line.partition("=")
            if not sep or name.strip() != "OPENAI_API_KEY":
                continue
            value = value.strip()
            if len(value) > 1 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            keys.append(value)
        if len(keys) == 1 and _KEY.fullmatch(keys[0]):
            return keys[0]
    except (OSError, ValueError, RuntimeError):
        pass
    return ""


def configured():
    return bool(_local_key())


def _digest(key):
    return sha256(key.encode("ascii")).digest() if key else None


def _binding(digest):
    if digest:
        return sha256(b"LazyRefHybrid/api-first/v1:" + digest).hexdigest()
    return None


def current_binding():
    return _binding(_digest(_local_key()))


class GrantConfirmation:
    """One action only. Keep this object out of search requests and settings."""

    __slots__ = ("_lock", "_digest", "_expires")

    def __init__(self, *, grant_only_confirmed):
        self._lock = Lock()
        self._digest = _digest(_local_key()) if grant_only_confirmed is True else None
        self._expires = monotonic() + CONFIRM_SECONDS

    @property
    def ready(self):
        with self._lock:
            return bool(self._digest and monotonic() < self._expires
                        and self._digest == _digest(_local_key()))

    @property
    def binding(self):
        """A fingerprint, never the API key or a reusable authorization."""
        with self._lock:
            if monotonic() < self._expires:
                return _binding(self._digest)
        return None

    def revoke(self):
        with self._lock:
            self._digest = None

    def consume(self, report):
        with self._lock:
            digest, self._digest = self._digest, None
            if (digest and monotonic() < self._expires and digest == _digest(_local_key())):
                return _RunAccess(digest, report)
        return None

    def __reduce__(self):
        raise TypeError("An API confirmation cannot be saved")


class ApiPreference:
    """Keep the opt-in out of automatic settings saves by other open windows."""

    def __init__(self, path):
        self.path = Path(path)
        self._binding = self._read()

    def _read(self):
        try:
            if self.path.is_symlink() or not self.path.is_file():
                return None
            with self.path.open("r", encoding="ascii") as stream:
                value = stream.read(65)
            return value if re.fullmatch(r"[a-f0-9]{64}", value) else None
        except (OSError, UnicodeError):
            return None

    @property
    def saved(self):
        return self._binding is not None

    @property
    def active(self):
        return self.saved and self._read() == self._binding and current_binding() == self._binding

    def confirmation(self):
        # A second window can revoke this preference, never activate it here.
        if not self.saved or self._read() != self._binding:
            return None
        grant = GrantConfirmation(grant_only_confirmed=True)
        return grant if grant.binding == self._binding else None

    def remember(self, grant):
        binding = grant.binding
        if not binding or not grant.ready:
            raise ValueError("API key changed before confirmation")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        stream = NamedTemporaryFile(dir=self.path.parent, delete=False)
        temporary = Path(stream.name)
        try:
            with stream:
                stream.write(binding.encode("ascii"))
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)
        self._binding = binding

    def forget(self):
        self._binding = None
        self.path.unlink(missing_ok=True)


class _RunAccess:
    """A single latch shared by concurrent search, screening and ranking calls."""

    def __init__(self, digest, report):
        self._lock = Lock()
        self._digest = digest
        self._report = report
        self._reason = ""
        self._closed = False

    def close(self):
        with self._lock:
            self._closed = True
            self._digest = None
            self._report = None

    def disable(self, reason):
        with self._lock:
            if self._closed or self._reason:
                return
            self._reason = reason
            self._digest = None
            report = self._report
        if report:
            if reason == "quota":
                report(translate("API повідомив про вичерпання балансу. Продовжую через Codex."))
            elif reason == "model":
                report(translate("Модель із налаштувань Codex доступна тільки через Codex."))
            else:
                report(translate("Ключ API змінився або недоступний. Продовжую через Codex."))

    def key_for(self, model):
        with self._lock:
            if self._closed or self._reason:
                return ""
            key = _local_key()
            if _digest(key) == self._digest and model in MODELS:
                return key
        self.disable("key" if model in MODELS else "model")
        return ""

    @property
    def reason(self):
        with self._lock:
            return self._reason

    def __reduce__(self):
        raise TypeError("A running API authorization cannot be saved")


def current():
    return _RUN.get()


@contextmanager
def for_action(confirmation=None, report=None):
    """The UI worker consumes its confirmation before entering the pipeline."""
    route = (confirmation.consume(report) if type(confirmation) is GrantConfirmation else None)
    token = _RUN.set(route)
    try:
        if report and confirmation is not None:
            report(translate("Спочатку OpenAI API. Якщо баланс вичерпано, пошук продовжить Codex.")
                   if route else translate("Дозвіл на API недійсний. Використовую Codex."))
        yield route
    finally:
        if route:
            route.close()
        _RUN.reset(token)
