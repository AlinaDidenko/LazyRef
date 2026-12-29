"""Власний тимчасовий каталог уникає конфліктів Windows sandbox/звичайного запуску."""

from pathlib import Path
import tempfile

import pytest


def pytest_configure(config):
    if not config.option.basetemp:
        root = Path(__file__).resolve().parent.parent / ".lazyref"
        root.mkdir(exist_ok=True)
        config.option.basetemp = tempfile.mkdtemp(prefix="test-run-", dir=root)


@pytest.fixture(autouse=True)
def isolated_ui_storage(request, monkeypatch):
    """Every UI test gets disposable settings, galleries and collection storage."""
    if request.node.get_closest_marker("native_browser"):
        return
    from lazyref import openverse_auth, openverse_credentials, pexafy_credentials, ui, windows_credentials
    # Never use or replace real credentials during an offline test.
    monkeypatch.setattr(openverse_credentials, "load_client", lambda: None)
    monkeypatch.setattr(pexafy_credentials, "load_key", lambda: None)
    monkeypatch.setattr(windows_credentials, "_api", lambda: pytest.fail("Unexpected Windows vault access"))
    monkeypatch.setattr(openverse_auth, "_token", None)
    workspace = request.getfixturevalue("tmp_path") / "ui-workspace"
    from lazyref import api_access
    monkeypatch.setattr(api_access, "_KEY_FILE", workspace / ".env.local")
    # Keep automatic model selection independent of live Codex config updates.
    monkeypatch.setenv("CODEX_HOME", str(workspace / "codex"))
    monkeypatch.setattr(ui, "ROOT", workspace)
    monkeypatch.setattr(ui, "SETTINGS", workspace / ".lazyref" / "settings.json")
