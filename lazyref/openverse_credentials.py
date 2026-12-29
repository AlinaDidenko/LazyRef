"""Store one Openverse client for the current Windows user on this PC."""

from dataclasses import dataclass, field
import json

from . import windows_credentials


TARGET = "LazyRef/Openverse"


@dataclass(frozen=True)
class Client:
    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)

    def __post_init__(self):
        if not all(isinstance(s, str) and s.strip() and s.isascii() and s.isprintable()
                   for s in (self.client_id, self.client_secret)):
            raise ValueError("Invalid Openverse credentials")


def load_client() -> Client | None:
    raw = windows_credentials.read(TARGET)
    if raw is None:
        return None
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError("Invalid Openverse credential in Windows") from None
    if not isinstance(data, dict):
        raise ValueError("Invalid Openverse credential in Windows")
    return Client(data.get("client_id"), data.get("client_secret"))


def save_client(client: Client):
    """Only invoked during setup. Never replace an existing client."""
    raw = json.dumps({"client_id": client.client_id, "client_secret": client.client_secret}).encode("utf-8")
    windows_credentials.create(TARGET, raw)
