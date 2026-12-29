"""Museum searches stay opt-in, type-specific and within the normal search budget."""

import csv
from dataclasses import replace
import json
from threading import Event

import pytest

from lazyref import museums, pexafy, pexafy_credentials
from lazyref.codex import CodexClient
from lazyref.i18n import message_language
from lazyref.library import scan_library
from lazyref.models import Cancelled, MUSEUM_ART, MUSEUM_PHOTOS
from lazyref.network import Network, USER_AGENT
from lazyref.public_photos import COMMONS, OPENVERSE, discover_public_photos
from lazyref.review_session import ReviewSession
from lazyref.retry_analysis import retry_review
from lazyref.search_cache import task_key
from lazyref.wide_agent import screen
from lazyref.wide_search import WideSearchPipeline
from test_core import make_asset
from test_pexafy import KEY, row as pexafy_row
from test_public_photo_pipeline import catalogues
from test_search_quality import PLAN
from test_verification import SwitchAgent
from test_wide_search import manifest, photo_bytes, request


def chicago(art=False, number=1, **fields):
    return {"id": number, "image_id": f"01234567-89ab-cdef-0123-{number:012x}",
            "title": "<i>Chicago</i> &amp; artist", "artist_title": "A. Maker",
            "date_display": "1885", "artwork_type_title": "Painting" if art else "Photograph",
            "is_public_domain": True, "thumbnail": {"width": 1920, "height": 1250}, **fields}


def met(art=False, number=2, **fields):
    base = "https://images.metmuseum.org/CRDImages/ph/"
    return {"objectID": number, "title": "Seated", "artistDisplayName": "B. Artist",
            "objectDate": "1870", "classification": "Drawings" if art else "Photographs",
            "primaryImage": base + f"original/{number}.jpg",
            "primaryImageSmall": base + f"web-large/{number}.jpg", "isPublicDomain": True, **fields}


def respond(url, *, params=None, headers=None):
    if url == museums.ARTIC:
        body = json.loads(params["params"])
        filters = body["query"]["bool"]["filter"]
        assert {"term": {"is_public_domain": True}} in filters
        assert {"exists": {"field": "image_id"}} in filters
        types = filters[1]["terms"]["artwork_type_title.keyword"]
        art = types != ["Photograph"]
        assert headers["AIC-User-Agent"] == USER_AGENT
        assert not art or set(types) == {"Painting", "Drawing", "Sculpture"}
        return {"data": [chicago(art, 3 if art else 1)]}
    assert headers == {"Accept": "application/json"}
    if url == museums.MET:
        assert params["hasImages"] == "true" and params["limit"] <= 6
        return {"total": 1, "objectIDs": [2 if params.get("medium") == "Photographs" else 4]}
    assert url.startswith(museums.MET_OBJECT)
    number = int(url.split("/")[-1])
    return met(number == 4, number)


@pytest.fixture
def net():
    network = Network(Event())
    network.search_trace = []
    yield network
    network.close()


@pytest.mark.parametrize("photos, art", [(False, False), (True, False), (False, True), (True, True)])
def test_independent_filters_and_query_privacy(net, tmp_path, photos, art):
    req = request(tmp_path, museum_photos=photos, museum_art=art, high_quality_only=True)
    req.reference_image = tmp_path / "confidential-name.jpg"
    calls = []

    def api(url, **kw):
        calls.append((url, kw))
        return respond(url, **kw)

    net.json = api
    plan = dict(PLAN, discovery_queries=[r"C:\personal\image.png", "local.jpg", "seated woman"])
    results, warnings = discover_public_photos(req, plan, {}, net, lambda _: None)
    assert not warnings
    expected = set(MUSEUM_PHOTOS if photos else ()) | set(MUSEUM_ART if art else ())
    assert {c.provider for c in results} == expected
    assert len(calls) == 3 * (photos + art)
    assert all(c.search_query == "seated woman" and c.license and c.creator and not c.source_checked for c in results)
    assert all(museums.matches_source(c) for c in results)
    assert all("/1686,/" in c.image_url and "/843,/" in c.thumbnail_url
               and c.title == "Chicago & artist" for c in results if c.provider.startswith("artic"))
    assert all(s not in str(calls) for s in ("personal", "local.jpg", "confidential", req.description))
    for _, options in calls:
        if options.get("params"):
            assert "seated woman" in str(options) and "image_data" not in str(options)
    net.json = lambda *a, **k: pytest.fail("No network calls for a fully cached query")
    assert discover_public_photos(req, plan, {c.id: c for c in results}, net, print) == ([], [])
    assert discover_public_photos(replace(req, search_strategy="legacy"), plan, {}, net, print) == ([], [])
    assert discover_public_photos(req, {"queries": ["email@example.org"]}, {}, net, print) == ([], [])


@pytest.mark.parametrize("art", [False, True])
def test_rights_types_missing_objects_and_unsafe_links_are_skipped(net, tmp_path, art):
    def api(url, **kw):
        if url == museums.ARTIC:
            return {"data": [chicago(art, is_public_domain="true"), chicago(not art),
                             chicago(art, image_id="../test"), chicago(art, thumbnail={"width": 700, "height": 800}),
                             chicago(art, image_id=None), chicago(art)]}
        if url == museums.MET:
            return {"objectIDs": [10, 11, 12, 13, 14, 15, 16]}
        index = int(url.split("/")[-1])
        if index == 10:
            raise RuntimeError("HTTP 404")
        return {11: met(art, 11, isPublicDomain=False), 12: met(not art, 12),
                13: met(art, 13, primaryImage="https://images.metmuseum.org.evil.invalid/test.jpg"),
                14: met(art, 88), 15: met(art, 15, primaryImageSmall="file:///tmp/a")}[index]

    net.json = api
    req = replace(request(tmp_path, museum_photos=not art, museum_art=art, high_quality_only=True),
                  discovery_limit=200)
    found, warnings = discover_public_photos(req, PLAN, {}, net, print)
    assert not warnings
    assert {c.provider for c in found} == set(MUSEUM_ART if art else MUSEUM_PHOTOS)
    assert found[1].page_url.endswith("/15") and found[1].thumbnail_url == ""
    assert [r["discarded"] for r in net.search_trace] == [5, 5]


def test_partial_results_survive_rate_limit_and_cancellation_stops_requests(tmp_path, net):
    calls = []

    def api(url, **kw):
        calls.append(url)
        if url == museums.ARTIC:
            return {"data": [chicago()]}
        if url == museums.MET:
            return {"objectIDs": [2, 3, 4]}
        if url.endswith("/3"):
            net.access.block(url, "HTTP 429")
        return met()

    req = request(tmp_path, museum_photos=True)
    net.json = api
    with message_language("en"):
        found, warnings = discover_public_photos(req, PLAN, {}, net, print)
    assert len(found) == 2 and len(warnings) == 1 and "429" in warnings[0]
    assert len(calls) == 4 and net._budget.get() is None

    def cancelled(*args, **kwargs):
        net.cancel.set()
        return {"data": []}

    net.json = cancelled
    with pytest.raises(Cancelled):
        discover_public_photos(req, PLAN, {}, net, print)


def test_mixed_catalogues_isolate_credentials_and_share_discovery_budget(tmp_path, net, monkeypatch):
    monkeypatch.setattr(pexafy_credentials, "load_key", lambda: KEY)

    def lookup(url, **kw):
        if url == pexafy.SEARCH:
            assert kw["headers"]["X-API-Key"] == KEY
            return {"success": True, "data": [pexafy_row(12)]}
        assert KEY not in str(kw)
        if url in (COMMONS, OPENVERSE):
            return catalogues(net, url)
        return respond(url, **kw)

    net.json = lookup
    req = replace(request(tmp_path, public_photo_search=True, pexafy_mode="text",
                          museum_photos=True, museum_art=True), discovery_limit=20)
    found, warnings = discover_public_photos(req, PLAN, {}, net, print)
    assert not warnings and len(found) == 7
    assert {c.provider for c in found} == {"openverse", "wikimedia", "pexafy", *museums.MUSEUMS}
    assert KEY not in str((net.search_trace, found))
    assert sum(bool(museums.record_url(c)) for c in found) == 4
    net.json = lambda *a, **k: pytest.fail("No catalogue requests beyond the budget")
    assert discover_public_photos(req, PLAN, dict.fromkeys(range(20)), net, print) == ([], [])


def test_met_skips_uncertain_classification_and_stops_on_server_error(tmp_path, net):
    calls = []

    def lookup(url, **kw):
        if url == museums.ARTIC:
            return {"data": [chicago()]}
        if url == museums.MET:
            return {"objectIDs": [2, 3, 4, 5]}
        number = int(url.split("/")[-1])
        calls.append(number)
        if number == 2:
            return met(number=2, classification="Textiles", objectName="Photograph")
        if number == 3:
            return met(number=3, classification="", objectName="Photograph")
        raise RuntimeError("HTTP 503")

    net.json = lookup
    req = request(tmp_path, museum_photos=True)
    found, warnings = discover_public_photos(req, PLAN, {}, net, print)
    assert calls == [2, 3, 4] and len(warnings) == 1 and "The Met" in warnings[0]
    assert [c.provider for c in found] == ["artic_photo", "met_photo"]
    assert museums.record_url(found[1]) == museums.MET_OBJECT + "3"


def test_museum_settings_default_off_and_separate_cache_keys(tmp_path):
    req = request(tmp_path)
    assert len({task_key(replace(req, museum_art=a, museum_photos=p))
                for a in (False, True) for p in (False, True)}) == 4
    for key in ("museum_art", "museum_photos"):
        with pytest.raises(ValueError):
            replace(req, **{key: 1}).validate()
    session = ReviewSession.create(replace(req, museum_art=True), PLAN)
    assert ReviewSession.load(session.path).request().museum_art
    for key in ("museum_art", "museum_photos"):
        del session.data["request"][key]
    session.save()
    old = ReviewSession.load(session.path).request()
    assert not old.museum_art and not old.museum_photos


def test_scoped_aic_header_and_cancellation(net, monkeypatch):
    calls = []
    monkeypatch.setattr(net, "_get", lambda u, **kw: calls.append((u, kw.get("headers"))))
    target = museums.IIIF + "abc/full/843,/0/default.jpg"
    net.get(target)
    net.get("https://images.metmuseum.org/CRDImages/ph/original/x.jpg")
    net.get("https://www.artic.edu.example.org/iiif/2/x")
    assert [h for _, h in calls] == [{"AIC-User-Agent": USER_AGENT}, None, None]
    net.cancel.set()
    with pytest.raises(Cancelled):
        net.get(target)
    assert len(calls) == 3


class MuseumAgent(SwitchAgent):
    def assess(self, description, batch, cancel, **kw):
        ratings = super().assess(description, batch, cancel, **kw)
        if kw.get("verify_sources", True):
            for item in batch:
                if item.candidate.is_museum_art:
                    ratings[item.candidate.id].media = "illustration"
        return ratings


@pytest.mark.parametrize("verify", [True, False])
def test_full_search_caches_categories_with_credits_and_keeps_photo_only_clean(tmp_path, monkeypatch, verify):
    calls = []

    def lookup(self, url, **kw):
        calls.append(url)
        return respond(url, **kw)

    monkeypatch.setattr(Network, "json", lookup)
    monkeypatch.setattr(Network, "get", lambda self, url, **kw: photo_bytes(url))
    both = replace(request(tmp_path, museum_photos=True, museum_art=True, search_rounds=1,
                           verify_sources=verify), count=4)
    client = MuseumAgent(batch_size=0)
    first = WideSearchPipeline(client).run(both, Event())
    assert not first.error and first.screened == first.examined == first.discovered == 4
    assert len(calls) == 6 and len(first.assets) == 4
    assert any("catalogued museum artwork IDs" in p for p in client.prompts)
    cached = WideSearchPipeline(MuseumAgent(batch_size=0)).run(both, Event())
    assert not cached.error and cached.reused_assessments == 4 and len(calls) == 6
    for result in (first, cached):
        report = manifest(result)
        assert report["museum_photos"] and report["museum_art"] and report["close_matches"] == 4
        assert {r["museum_record_url"] for r in report["results"]} == {
            "https://api.artic.edu/api/v1/artworks/1", "https://api.artic.edu/api/v1/artworks/3",
            museums.MET_OBJECT + "2", museums.MET_OBJECT + "4"}
        assert all(asset.is_close for asset in result.assets)
        assert {a.candidate.provider for a in result.assets} == set(MUSEUM_PHOTOS + MUSEUM_ART)
        for asset in result.assets:
            assert asset.candidate.creator in {"A. Maker", "B. Artist"}
            assert asset.candidate.source in {"The Met", "Art Institute of Chicago"}
            assert asset.candidate.source_checked is verify
            assert asset.assessment.media == (("illustration" if asset.candidate.is_museum_art else "photo")
                                              if verify else "unverified")
        with (result.folder / "sources.csv").open(encoding="utf-8-sig", newline="") as file:
            records = list(csv.DictReader(file))
        assert {r["Музейна колекція"] for r in records} == {"Твір мистецтва", "Архівне фото"}
        assert all(r["Назва"] and r["Вид і дата"] and r["Ліцензія"] for r in records)
        assert {r["Запис музею (API)"] for r in records} == {r["museum_record_url"] for r in report["results"]}

    photos = WideSearchPipeline(MuseumAgent(batch_size=0)).run(replace(both, museum_art=False), Event())
    assert not photos.error and not photos.reused_assessments
    assert {a.candidate.provider for a in photos.assets} == set(MUSEUM_PHOTOS)
    art = WideSearchPipeline(MuseumAgent(batch_size=0)).run(replace(both, museum_photos=False), Event())
    assert not art.error and {a.candidate.provider for a in art.assets} == set(MUSEUM_ART)


def test_pending_art_can_be_resumed_without_downloading_again(tmp_path, monkeypatch):
    monkeypatch.setattr(Network, "json", lambda self, url, **kw: respond(url, **kw))
    monkeypatch.setattr(Network, "get", lambda self, url, **kw: photo_bytes(url))
    req = request(tmp_path, museum_art=True, search_rounds=1)
    partial = WideSearchPipeline(MuseumAgent(batch_size=0, fail_assess=1)).run(req, Event())
    assert partial.error and partial.pending_review == 2 and partial.retry_path
    monkeypatch.setattr(Network, "json", lambda *args, **kw: pytest.fail("No catalogue calls on resume"))
    result = retry_review(partial.retry_path, Event(), client=MuseumAgent())
    assert not result.error and len(result.assets) == 2
    assert all(a.is_close and a.candidate.is_museum_art for a in result.assets)
    assert manifest(result)["museum_art"] and not manifest(result)["museum_photos"]
    library = scan_library(tmp_path, extra_roots=[result.folder])
    assert not library.warnings and len(library.images) == 2
    assert all(item.museum_label == "Твір мистецтва" and item.description == req.description
               for item in library.images)
    assert any("b. artist" in item.search_text and "the met" in item.search_text for item in library.images)


def test_verified_art_never_opens_an_exception_for_an_ordinary_candidate(tmp_path):
    req = request(tmp_path, museum_art=True, museum_photos=True)
    art = make_asset(tmp_path, "picture", medium="illustration")
    art.candidate.provider = "met_art"
    assert art.is_close and art.eligible_for(req)
    assert not art.eligible_for(replace(req, museum_art=False))
    assert not art.eligible_for(replace(req, search_strategy="legacy"))
    for change in (dict(media="render"), dict(media="ai_generated"), dict(confidence="low"),
                   dict(score=35), dict(reference_type="sexual"), dict(reference_type="unsafe_or_uncertain_nudity")):
        assert not replace(art, assessment=replace(art.assessment, **change)).eligible_for(req)
    for other in ("agent", "met_photo", "artic_photo", "pexafy", "openverse"):
        copy = replace(art, candidate=replace(art.candidate, provider=other))
        assert not copy.is_close and not copy.eligible_for(req)


def test_model_exceptions_name_only_the_artwork_in_a_mixed_batch(tmp_path):
    req = request(tmp_path, museum_art=True)
    art = make_asset(tmp_path, "painting", medium="illustration")
    art.candidate.provider = "artic_art"
    photo = make_asset(tmp_path, "webphoto", seed=3)
    probe = MuseumAgent()
    screen(probe, req, PLAN, [art, photo], Event())
    assert '["painting"]' in probe.prompts[-1].split("Task data:")[0]
    client = CodexClient.__new__(CodexClient)

    def model(prompt, *args):
        exception = prompt.split("Museum reference exception")[1]
        assert '["painting"]' in exception and "webphoto" not in exception
        return {"images": [{"id": a.candidate.id, "media": "illustration", "confidence": "high",
                "score": 96, "reason": "test", "matches": [], "misses": [], "reference_type": "ordinary",
                "criterion_checks": [{"id": c["id"], "status": "met", "evidence": "test"} for c in PLAN["criteria"]]}
                for a in (art, photo)]}

    client.request = model
    ratings = client.assess(req.description, [art, photo], Event(), PLAN["criteria"])
    assert replace(art, assessment=ratings["painting"]).eligible_for(req)
    assert not replace(photo, assessment=ratings["webphoto"]).eligible_for(req)
