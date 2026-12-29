"""Synthetic Openverse clients, with no writes to the user's credential store."""

from io import BytesIO
import json
from threading import Event
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import parse_qs

import pytest

from lazyref import openverse_auth as auth, openverse_credentials as vault
from lazyref.access import SourceBlocked
from lazyref.i18n import message_language
from lazyref.models import Cancelled
from lazyref.network import Network
from lazyref.public_photos import COMMONS, discover_public_photos
from test_download_transport import Response
from test_public_photo_pipeline import catalogues
from test_search_quality import PLAN
from test_wide_search import request
from tools import setup_openverse


CLIENT = vault.Client("synthetic-client", "synthetic-secret+&=/")
TOKEN = {"access_token": "temporary-token", "token_type": "Bearer", "expires_in": 600}


@pytest.fixture
def net(monkeypatch):
    monkeypatch.setattr(vault, "load_client", lambda: CLIENT)
    monkeypatch.setattr(vault, "save_client", lambda *_: pytest.fail("Unexpected credential write"))
    network = Network(Event(), local_transport=True)
    network.search_trace = []
    yield network
    network.close()


def test_token_is_form_encoded_and_bearer_only_reaches_openverse_api(net, monkeypatch):
    calls = []

    def respond(req, **kwargs):
        calls.append(req.full_url)
        assert CLIENT.client_id not in req.full_url and CLIENT.client_secret not in req.full_url
        assert TOKEN["access_token"] not in req.full_url
        bearer = req.get_header("Authorization")
        if req.full_url == auth.TOKEN:
            assert req.get_method() == "POST" and not bearer
            assert req.get_header("Content-type") == "application/x-www-form-urlencoded"
            assert parse_qs(req.data.decode("ascii")) == {
                "grant_type": ["client_credentials"], "client_id": [CLIENT.client_id],
                "client_secret": [CLIENT.client_secret]}
            return Response(json.dumps(TOKEN).encode())
        assert req.get_method() == "GET"
        if req.full_url in (auth.IMAGES + "?q=pose", auth.RATE_LIMIT):
            assert bearer == "Bearer temporary-token"
            return Response(b'{"verified":true,"rate_limit_model":"standard","extra":"private"}')
        assert not bearer
        return Response(b"{}")

    monkeypatch.setattr(net.client, "open", respond)
    assert auth.check_access(net) == {"verified": True, "rate_limit_model": "standard"}
    auth.search_images(net, {"q": "pose"})
    net.json(COMMONS)
    net.get("https://api.openverse.org/v1/images/123/thumb/")
    net.get("https://example.org/photo.jpg")
    assert calls.count(auth.TOKEN) == 1 and len(calls) == 6
    assert CLIENT.client_id not in repr(CLIENT) and CLIENT.client_secret not in repr(CLIENT)


def test_expiry_rotation_and_removing_a_key_drop_the_old_token(net, monkeypatch):
    now = [0]
    monkeypatch.setattr(auth, "time", SimpleNamespace(monotonic=lambda: now[0]))
    issued, used = [], []

    def issue(url, form):
        issued.append(form["client_id"])
        return dict(TOKEN, access_token=f"ticket-{len(issued)}")

    net.post_form = issue
    net.json = lambda url, **kw: used.append(kw["headers"].get("Authorization"))
    for now[0] in (0, 539, 540):
        auth.search_images(net, {})
    monkeypatch.setattr(vault, "load_client", lambda: vault.Client("new-client", "new-secret"))
    auth.search_images(net, {})
    monkeypatch.setattr(vault, "load_client", lambda: None)
    auth.search_images(net, {})
    assert auth.check_access(net) is None and auth._token is None
    assert issued == [CLIENT.client_id, CLIENT.client_id, "new-client"]
    assert used == ["Bearer ticket-1", "Bearer ticket-1", "Bearer ticket-2", "Bearer ticket-3", None]


@pytest.mark.parametrize("data", [[], {}, {"access_token": True}, {"access_token": "key\r\nHost: invalid"},
                                  {"access_token": "k" * 4097}, dict(TOKEN, token_type="Basic")])
def test_invalid_token_never_starts_an_image_request(net, data):
    net.post_form = lambda *a: data
    net.json = lambda *a, **k: pytest.fail("Unusable bearer sent to search")
    with pytest.raises(auth.AuthenticationError):
        auth.search_images(net, {})
    assert auth._token is None


@pytest.mark.parametrize("target", ["https://example.org/x", "http://api.openverse.org/x", "/other/"])
@pytest.mark.parametrize("endpoint", [auth.TOKEN, auth.IMAGES])
def test_no_redirect_for_client_secret_or_bearer(net, monkeypatch, endpoint, target):
    calls = []

    def redirect(req, **kwargs):
        calls.append(req.full_url)
        if req.full_url == auth.TOKEN and endpoint != auth.TOKEN:
            return Response(json.dumps(TOKEN).encode())
        raise HTTPError(req.full_url, 307, "Redirect", {"location": target}, BytesIO())

    monkeypatch.setattr(net.client, "open", redirect)
    with pytest.raises(SourceBlocked):
        auth.search_images(net, {})
    assert calls == ([auth.TOKEN] if endpoint == auth.TOKEN else [auth.TOKEN, auth.IMAGES])


@pytest.mark.parametrize("status", [401, 429])
def test_refused_token_or_limit_does_not_repeat_as_anonymous(net, monkeypatch, status):
    calls = []

    def refused(req, **kwargs):
        calls.append(req.full_url)
        if req.full_url == auth.TOKEN:
            return Response(json.dumps(TOKEN).encode())
        raise HTTPError(req.full_url, status, "Refused", {}, BytesIO())

    monkeypatch.setattr(net.client, "open", refused)
    with pytest.raises(auth.AuthenticationError if status == 401 else SourceBlocked):
        auth.search_images(net, {})
    assert calls == [auth.TOKEN, auth.IMAGES]
    if status == 401:
        assert auth._token is None


@pytest.mark.parametrize("stage", ["vault", "exchange"])
def test_authentication_failures_keep_commons_and_hide_sensitive_errors(net, tmp_path, monkeypatch, stage):
    def failure(*args):
        raise OSError(CLIENT.client_secret)

    if stage == "vault":
        monkeypatch.setattr(vault, "load_client", failure)
    net.post_form = failure
    net.json = lambda url, **kwargs: catalogues(net, url)
    messages = []
    with message_language("en"):
        photos, warnings = discover_public_photos(request(tmp_path, public_photo_search=True),
                                                  PLAN, {}, net, messages.append)
    assert [p.provider for p in photos] == ["wikimedia"]
    assert len(warnings) == 1 and "Openverse" in warnings[0] and "authenticat" in warnings[0]
    assert net.search_trace[-1]["error"] == "AuthenticationError"
    assert CLIENT.client_secret not in str((messages, warnings, net.search_trace))


def test_cancel_before_authentication_does_not_read_key(net, monkeypatch):
    monkeypatch.setattr(vault, "load_client", lambda: pytest.fail("Must check cancellation first"))
    net.cancel.set()
    with pytest.raises(Cancelled):
        auth.search_images(net, {})


def test_setup_does_not_overwrite_stored_client(net, monkeypatch):
    monkeypatch.setattr(setup_openverse, "os", SimpleNamespace(name="nt"))
    net.post_json = lambda *args: pytest.fail("Duplicate registration")
    with pytest.raises(FileExistsError):
        setup_openverse.register(net, "address@example.org")


def test_registration_only_saves_the_credential_pair(net, monkeypatch, capsys):
    monkeypatch.setattr(setup_openverse, "os", SimpleNamespace(name="nt"))
    saved = []
    monkeypatch.setattr(vault, "load_client", lambda: None)
    monkeypatch.setattr(vault, "save_client", saved.append)

    def register(url, data):
        assert url == "https://api.openverse.org/v1/auth_tokens/register/"
        assert data["email"] == "address@example.org" and "LazyRef" in data["name"]
        return {"client_id": CLIENT.client_id, "client_secret": CLIENT.client_secret, "other": "ignore"}

    net.post_json = register
    setup_openverse.register(net, "address@example.org")
    assert saved == [CLIENT]
    assert capsys.readouterr() == ("", "")
