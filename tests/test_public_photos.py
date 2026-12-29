"""Provider-specific checks without requests to the public internet."""

from dataclasses import replace
from threading import Event

import pytest

from lazyref.i18n import message_language
from lazyref.network import Network
from lazyref.public_photos import COMMONS, OPENVERSE, discover_public_photos
from lazyref.review_session import ReviewSession
from test_public_photo_pipeline import catalogues
from test_search_quality import PLAN
from test_wide_search import request


@pytest.fixture
def network():
    net = Network(Event())
    net.search_trace = []
    yield net
    net.close()


def test_catalogue_uses_short_plan_query_and_only_public_photo_candidates(tmp_path, network):
    req = request(tmp_path, public_photo_search=True)
    calls = {}

    def lookup(url, *, params, headers):
        assert headers == {"Accept": "application/json"}
        calls[url] = params
        data = catalogues(network, url)
        if url == COMMONS:
            page = data["query"]["pages"][0]
            info = page["imageinfo"][0]
            info["extmetadata"]["Attribution"] = {"value": '<a href="x">A &amp; B</a>'}
            page["index"] = 2
            data["query"]["pages"] += [
                {**page, "index": 1, "imageinfo": [{**info, "url": info["url"] + "?first"}]},
                {**page, "index": 0, "imageinfo": [{**info, "url": "https://example.org/a.jpg"}]}]
        else:
            row = data["results"][0]
            data["results"] = [None, {}, {**row, "url": "http://example.org/1.jpg"},
                               {**row, "url": "https://127.0.0.1/2.jpg"},
                               {**row, "foreign_landing_url": "https://example.org/\ud800"},
                               {**row, "category": "illustration"}, {**row, "mature": True},
                               {**row, "foreign_landing_url": "file:///private"},
                               {**row, "thumbnail": "https://localhost/a.jpg"},
                               {**row, "license_url": "javascript:alert(1)"}, row]
        return data

    network.json = lookup
    plan = {**PLAN, "discovery_queries": [r"C:\personal\photo.jpg", "private_shot.jpeg", "woman sitting"]}
    photos, warnings = discover_public_photos(req, plan, {}, network, lambda _: None)
    assert not warnings
    assert calls[COMMONS]["gsrsearch"] == "woman sitting filetype:bitmap"
    assert calls[OPENVERSE]["q"] == "woman sitting" and calls[OPENVERSE]["mature"] == "false"
    assert req.description not in str(calls) and "personal" not in str(calls)
    assert [c.provider for c in photos] == ["wikimedia", "wikimedia", "openverse"]
    assert photos[0].image_url.endswith("?first") and photos[0].creator == "A & B"
    assert not photos[2].license_url and not any(c.source_checked for c in photos)
    network.json = lambda *a, **k: pytest.fail("Query already represented in the task cache")
    pool = {c.id: c for c in photos}
    assert discover_public_photos(req, plan, pool, network, lambda _: None) == ([], [])
    assert all(r["status"] == "cached" for r in network.search_trace[-2:])


def test_small_images_and_blocked_pages_do_not_use_slots(tmp_path, network):
    network.access.blocked["example.org"] = "CAPTCHA"

    def lookup(url, **kwargs):
        data = catalogues(network, url)
        if url == COMMONS:
            data["query"]["pages"][0]["imageinfo"][0].update(width=1000, height=800)
        return data

    network.json = lookup
    req = request(tmp_path, public_photo_search=True, high_quality_only=True)
    assert discover_public_photos(req, PLAN, {}, network, lambda _: None) == ([], [])
    assert [report["discarded"] for report in network.search_trace] == [1, 1]


def test_high_quality_mode_finds_uncategorized_wordpress_photos_and_keeps_limits(tmp_path, network):
    def lookup(url, *, params, **kwargs):
        if url == COMMONS:
            return {"batchcomplete": True}
        assert params["size"] == "large" and params["source"] == "wordpress" and "category" not in params
        row = catalogues(network, url)["results"][0]
        return {"results": [{**row, "url": f"https://pd.w.org/{i}.jpg",
                             "category": None, "source": "wordpress"} for i in range(20)]}

    network.json = lookup
    req = request(tmp_path, public_photo_search=True, high_quality_only=True)
    photos, warnings = discover_public_photos(req, PLAN, {}, network, lambda _: None)
    assert not warnings and len(photos) == 2
    assert all(c.provider == "openverse" and c.search_query == "man bar counter" for c in photos)


def test_bad_catalogue_envelopes_do_not_break_search(tmp_path, network):
    network.json = lambda url, **kw: {"error": {"code": "invalid"}} if url == COMMONS else {"results": {}}
    req = request(tmp_path, public_photo_search=True)
    with message_language("en"):
        photos, warnings = discover_public_photos(req, PLAN, {}, network, lambda _: None)
    assert not photos and len(warnings) == 2 and all("unavailable" in w for w in warnings)
    assert [report["status"] for report in network.search_trace] == ["error", "error"]


def test_busy_and_rate_limit_explain_why_catalogues_were_skipped(tmp_path, network):
    def lookup(url, **kwargs):
        if url == COMMONS:
            return {"error": {"code": "cirrussearch-too-busy-error"}}
        network.access.block(url, "ліміт запитів HTTP 429")

    network.json = lookup
    with message_language("en"):
        photos, warnings = discover_public_photos(request(tmp_path, public_photo_search=True), PLAN, {}, network, print)
    assert not photos and "Wikimedia Commons is busy" in warnings[0]
    assert "Openverse" in warnings[1] and "HTTP 429" in warnings[1]


def test_public_search_setting_is_strict_and_older_sessions_default_to_off(tmp_path):
    req = request(tmp_path, public_photo_search=True)
    with pytest.raises(ValueError):
        replace(req, public_photo_search="false").validate()
    session = ReviewSession.create(req, PLAN)
    assert ReviewSession.load(session.path).request().public_photo_search
    del session.data["request"]["public_photo_search"]
    session.save()
    assert not ReviewSession.load(session.path).request().public_photo_search
