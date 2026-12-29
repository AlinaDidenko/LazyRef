"""Use a per-user Windows credential, isolated from other catalogues."""

from . import windows_credentials

TARGET = "LazyRef/Pexafy"


def validate_key(key):
    if not isinstance(key, str) or not 16 <= len(key) <= 1024 or not all("!" <= c <= "~" for c in key):
        raise ValueError("Invalid Pexafy key")
    return key


def load_key() -> str | None:
    raw = windows_credentials.read(TARGET)
    if raw is None:
        return None
    try:
        return validate_key(raw.decode("ascii"))
    except UnicodeError:
        raise ValueError("Invalid Pexafy key in Windows") from None


def save_key(key: str):
    windows_credentials.create(TARGET, validate_key(key).encode("ascii"))
