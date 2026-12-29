"""Pexafy API, credentials and images, with no live network or Windows access."""

from dataclasses import replace
from io import BytesIO
import json
from threading import Event
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image, PngImagePlugin

from lazyref import pexafy, pexafy_credentials as vault, windows_credentials
from lazyref.access import SourceBlocked
from lazyref.i18n import message_language
from lazyref.models import Cancelled
from lazyref.network import Network
from lazyref.public_photos import COMMONS, OPENVERSE, discover_public_photos
from lazyref.review_session import ReviewSession
from lazyref.search_cache import SearchCache, SOURCE_TTL, task_key
from lazyref.wide_search import WideSearchPipeline
from test_download_transport import Response
from test_public_photo_pipeline import catalogues
from test_search_quality import PLAN
from test_verification import SwitchAgent
from test_wide_search import candidate_row, manifest, photo_bytes, request
from tools.setup_pexafy import check_usage


KEY = "synthetic-pexafy-only-123"
PHRASE = "a woman sitting on a wooden bench seen from behind"
QUERIES = {**PLAN, "queries": [r"C:\personal\image.png", "me@example.org", PHRASE],
           "discovery_queries": ["woman on bench"]}


def row(i=0):
    photo = candidate_row(i)
    return {"image_url": photo["image_url"], "source_image_url": photo["page_url"],
            "urls": {"small": photo["thumbnail_url"], "full": photo["image_url"]},
            "alt_description": photo["title"], "width": 2400, "height": 1600,
            "photographer_full_name": "A <b>Creator</b>", "photographer_username": "a",
            "source": "Pexels", "license_type": "free"}


@pytest.fixture
def net(monkeypatch):
    monkeypatch.setattr(vault, "load_key", lambda: KEY)
    network = Network(Event(), local_transport=True)
    network.search_trace = []
    yield network
    network.close()


@pytest.fixture
def reference(tmp_path):
    path = tmp_path / "private-filename.png"
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Description", "confidential metadata")
    exif = Image.Exif()
    exif[0x010f] = "private device"
    exif[0x0112] = 6
    Image.new("RGBA", (1350, 900), (40, 100, 120, 80)).save(path, pnginfo=meta, exif=exif)
    return path


@pytest.mark.parametrize("mode", ["text", "image", "combined"])
def test_real_transport_shape_and_metadata_stripping(net, reference, tmp_path, monkeypatch, mode):
    calls = []

    def respond(req, **kw):
        calls.append(req.full_url)
        assert KEY not in req.full_url and "private" not in req.full_url
        if req.full_url.startswith(pexafy.SEARCH + "?"):
            assert req.get_header("X-api-key") == KEY
            params = parse_qs(urlsplit(req.full_url).query)
            assert params.get("q") == (None if mode == "image" else [PHRASE])
            assert params["per_page"] == ["4"] and params["license_type"] == ["free"]
            if mode == "text":
                assert req.get_method() == "GET" and req.data is None
            else:
                assert req.get_method() == "POST"
                assert req.get_header("Content-type").startswith("multipart/form-data; boundary=")
                assert b'name="image"; filename="reference.jpg"' in req.data
                assert b"private" not in req.data and b"confidential" not in req.data
                jpeg = req.data.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n--", 1)[0]
                with Image.open(BytesIO(jpeg)) as image:
                    assert not image.getexif() and not image.info.get("icc_profile")
                    assert image.size == (512, 768) and image.format == "JPEG"
            return Response(json.dumps({"success": True, "data": [row()]}).encode())
        assert not req.get_header("X-api-key")
        return Response(b"{}")

    monkeypatch.setattr(net.client, "open", respond)
    req = request(tmp_path, pexafy_mode=mode, reference_image=reference)
    found, warnings = discover_public_photos(req, QUERIES, {}, net, lambda _: None)
    assert not warnings and len(found) == 1
    assert found[0].provider == "pexafy" and found[0].creator == "A Creator"
    assert found[0].license_url == "https://www.pexels.com/license/" and not found[0].source_checked
    assert net.search_trace[0]["mode"] == mode and "private" not in str(net.search_trace)
    assert KEY not in str(net.search_trace)
    net.get(found[0].image_url)
    net.get(found[0].thumbnail_url)
    net.json(COMMONS)
    net.json(OPENVERSE)
    assert len(calls) == 5


@pytest.mark.parametrize("mode", ["text", "image"])
@pytest.mark.parametrize("destination", ["https://other.invalid/x", "http://api.pexafy.com/x", "/other/"])
def test_never_redirect_an_api_key_or_photo(net, reference, monkeypatch, mode, destination):
    calls = []

    def redirect(req, **kwargs):
        calls.append(req.full_url)
        raise HTTPError(req.full_url, 302, "Redirect", {"location": destination}, BytesIO())

    monkeypatch.setattr(net.client, "open", redirect)
    with pytest.raises(SourceBlocked):
        pexafy.search(net, query="bench" if mode == "text" else "", reference=reference if mode == "image" else None)
    assert len(calls) == 1


@pytest.mark.parametrize("code", [401, 403, 429])
def test_error_preserves_other_sources_and_never_retries_or_reveals_key(net, tmp_path, code):
    calls = []

    def lookup(url, **kw):
        calls.append(url)
        if url == pexafy.SEARCH:
            raise SourceBlocked(url, f"HTTP {code} {KEY}")
        assert "X-API-Key" not in kw["headers"]
        return catalogues(net, url)

    net.json = lookup
    messages = []
    req = request(tmp_path, public_photo_search=True, pexafy_mode="text")
    with message_language("en"):
        photos, warnings = discover_public_photos(req, QUERIES, {}, net, messages.append)
    assert calls == [COMMONS, OPENVERSE, pexafy.SEARCH]
    assert [c.provider for c in photos] == ["wikimedia", "openverse"]
    assert len(warnings) == 1 and "Pexafy" in warnings[0]
    assert ("HTTP 429" if code == 429 else "authenticate") in warnings[0]
    assert KEY not in str((messages, warnings, net.search_trace))


def test_unavailable_key_disabled_mode_and_cancel_do_not_upload(net, tmp_path, reference, monkeypatch):
    net.post_jpeg = lambda *a, **k: pytest.fail("No upload allowed")
    net.json = lambda *a, **k: pytest.fail("No search allowed")
    monkeypatch.setattr(vault, "load_key", lambda: pytest.fail("No credential needed"))
    off = request(tmp_path, reference_image=reference)
    assert discover_public_photos(off, PLAN, {}, net, print) == ([], [])
    monkeypatch.setattr(vault, "load_key", lambda: None)
    with pytest.raises(pexafy.KeyUnavailable):
        pexafy.search(net, reference=reference)
    net.cancel.set()
    with pytest.raises(Cancelled):
        pexafy.search(net, reference=reference)


def test_skip_invalid_private_or_nonfree_images_and_respect_budget(net, tmp_path):
    net.json = lambda *a, **kw: {"success": True, "data": [
        {**row(1), "source_image_url": "file:///private"},
        {**row(2), "license_type": "paid"}, {**row(3), "height": 700},
        {**row(4), "image_url": "https://example.org/" + KEY},
        {**row(5), "urls": {"full": "https://127.0.0.1/secret.jpg"}},
        row(6), row(6), row(7), row(8), row(9), row(10), row(11), row(12)]}
    req = replace(request(tmp_path, pexafy_mode="text", high_quality_only=True), discovery_limit=200)
    found, warnings = discover_public_photos(req, QUERIES, {}, net, print)
    assert not warnings and len(found) == 6 and len({c.id for c in found}) == 6
    assert [c.title for c in found] == [f"Photo {i}" for i in range(6, 12)]
    assert KEY not in str(found)


def test_search_session_modes_and_cache_are_separate(tmp_path, reference):
    keys = set()
    base = request(tmp_path, reference_image=reference)
    for mode in ("off", "text", "image", "combined"):
        req = replace(base, pexafy_mode=mode)
        req.validate()
        keys.add(task_key(req))
        keys.add(task_key(replace(req, public_photo_search=True)))
        session = ReviewSession.create(req, PLAN)
        assert ReviewSession.load(session.path).request().pexafy_mode == mode
    assert len(keys) == 8
    del session.data["request"]["pexafy_mode"]
    session.save()
    assert ReviewSession.load(session.path).request().pexafy_mode == "off"
    with pytest.raises(ValueError):
        replace(base, pexafy_mode=True).validate()
    with pytest.raises(ValueError):
        request(tmp_path, pexafy_mode="combined").validate()


def test_pexafy_key_is_a_separate_non_overwriting_windows_credential(monkeypatch):
    saved = []
    monkeypatch.setattr(windows_credentials, "create", lambda target, raw: saved.append((target, raw)))
    vault.save_key(KEY)
    assert saved == [("LazyRef/Pexafy", KEY.encode())]
    with pytest.raises(ValueError):
        vault.save_key(KEY + "\r\nHost: invalid")
    with pytest.raises(ValueError):
        vault.save_key("")


def test_usage_tool_returns_only_request_count(net):
    def usage(url, *, headers):
        assert url == "https://api.pexafy.com/api/v1/usage/by-key"
        assert headers["X-API-Key"] == KEY
        return {"success": True, "data": {"keys": [{"key_id": "private", "requests_this_month": 3}]}}

    net.json = usage
    assert check_usage(net, KEY) == 3
    net.json = lambda *a, **k: {"success": True, "data": {"keys": [{"requests_this_month": KEY}]}}
    with pytest.raises(ValueError) as err:
        check_usage(net, KEY)
    assert KEY not in str(err.value)


def test_visual_search_does_not_return_the_reference_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(vault, "load_key", lambda: KEY)
    path = tmp_path / "seed.jpg"
    path.write_bytes(photo_bytes(0))
    monkeypatch.setattr(Network, "post_jpeg", lambda *a, **k: {"success": True, "data": [row(0), row(1)]})
    monkeypatch.setattr(Network, "get", lambda self, url, **kw: photo_bytes(0 if url.endswith("/0.jpg") else 1))
    req = request(tmp_path, pexafy_mode="image", reference_image=path, reference_mode="visual",
                  enhanced_dedup=True, search_rounds=1, verify_sources=False)
    result = WideSearchPipeline(SwitchAgent(batch_size=0)).run(req, Event())
    assert not result.error and result.duplicates == 1
    assert [a.candidate.title for a in result.assets] == ["Photo 1"]


def test_pipeline_only_reuses_fresh_results_and_keeps_secrets_out_of_exports(tmp_path, monkeypatch):
    requests = []
    monkeypatch.setattr(vault, "load_key", lambda: KEY)

    def lookup(self, url, **kw):
        assert url == pexafy.SEARCH and kw["headers"]["X-API-Key"] == KEY
        requests.append(url)
        return {"success": True, "data": [row(0), row(1)]}

    monkeypatch.setattr(Network, "json", lookup)
    monkeypatch.setattr(Network, "get", lambda self, url, **kw: photo_bytes(url))
    req = request(tmp_path, pexafy_mode="text", search_rounds=1, verify_sources=False)

    def run_search():
        client = SwitchAgent(batch_size=0)
        result = WideSearchPipeline(client).run(req, Event())
        assert not result.error and len(result.assets) == 2 and KEY not in str(client.calls)
        assert manifest(result)["pexafy_mode"] == "text"
        assert all(a.candidate.provider == "pexafy" for a in result.assets)
        assert (result.folder / "sources.csv").read_text(encoding="utf-8-sig").count("A Creator") == 2
        return result

    run_search()
    assert run_search().reused_assessments == 2 and len(requests) == 1
    cache = SearchCache(tmp_path / "_search_cache")
    try:
        assert not cache.get("task", task_key(req))["candidates"]
        assert len(cache.get("pexafy", task_key(req))) == 2
        with cache.db:
            cache.db.execute("UPDATE entries SET updated=updated-? WHERE kind='pexafy'", (SOURCE_TTL + 5,))
        assert cache.get("pexafy", task_key(req)) is None
    finally:
        cache.close()
    run_search()
    assert len(requests) == 2
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert KEY.encode() not in path.read_bytes()
