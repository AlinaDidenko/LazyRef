"""Exercise catalogue discovery, screening and export with synthetic HTTP responses."""

from dataclasses import replace
from threading import Event
from urllib.parse import urlsplit

from lazyref import openverse_auth, openverse_credentials
from lazyref.network import Network
from lazyref.wide_search import WideSearchPipeline
from test_verification import SwitchAgent
from test_wide_search import Agent, candidate_row, manifest, photo_bytes, request, run


LICENSE = "https://creativecommons.org/licenses/by/4.0/"


def catalogues(network, url, **kwargs):
    if urlsplit(url).hostname == "commons.wikimedia.org":
        info = {"url": "https://upload.wikimedia.org/wikipedia/commons/a/a0/Seated.jpg",
                "thumburl": "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a0/Seated.jpg/500px-Seated.jpg",
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Seated.jpg",
                "mime": "image/jpeg", "size": 500000, "width": 1600, "height": 1200,
                "extmetadata": {"Artist": {"value": "Ana"}, "LicenseShortName": {"value": "CC BY 4.0"},
                                "LicenseUrl": {"value": LICENSE}}}
        return {"query": {"pages": [{"ns": 6, "index": 1, "title": "File:Seated.jpg", "imageinfo": [info]}]}}
    assert urlsplit(url).hostname == "api.openverse.org"
    # The first Codex result will have this same image URL.
    row = candidate_row(0)
    return {"results": [{"title": row["title"], "url": row["image_url"], "thumbnail": row["thumbnail_url"],
                         "foreign_landing_url": row["page_url"], "creator": "Lee", "category": "photograph",
                         "license": "by", "license_version": "4.0", "license_url": LICENSE, "mature": False,
                         "filetype": "jpg", "width": 1600, "height": 1200}]}


def test_catalogue_photos_share_budget_and_keep_credits_across_cache_and_export(tmp_path, monkeypatch):
    calls = []

    def lookup(network, url, **kwargs):
        calls.append(urlsplit(url).hostname)
        return catalogues(network, url, **kwargs)

    monkeypatch.setattr(Network, "json", lookup)
    monkeypatch.setattr(Network, "get", lambda self, url, **kw: photo_bytes(url))
    default = request(tmp_path, search_rounds=1, verify_sources=False)
    enabled = replace(default, public_photo_search=True)
    client = SwitchAgent(batch_size=2)
    first = WideSearchPipeline(client).run(enabled, Event())
    assert not first.error and first.discovered == first.screened == 3
    discovery, = [data for kind, data in client.calls if kind == "discover"]
    assert discovery["already_collected"] == 2 and discovery["candidate_limit"] == enabled.discovery_limit - 2
    cached = WideSearchPipeline(SwitchAgent()).run(enabled, Event())
    assert not cached.error and cached.reused_assessments >= 2
    for result in (first, cached):
        sources = [row["source"] for row in manifest(result)["results"]]
        assert {(s["provider"], s["creator"]) for s in sources} == {("wikimedia", "Ana"), ("openverse", "Lee")}
        assert all(not s["source_checked"] and s["license_url"] == LICENSE
                   and "by" in s["license"].lower() for s in sources)
        assert (result.folder / "sources.csv").read_text(encoding="utf-8-sig").count(LICENSE) == 2

    disabled = WideSearchPipeline(SwitchAgent(batch_size=1)).run(default, Event())
    assert not disabled.error and not disabled.reused_assessments
    assert [a.candidate.provider for a in disabled.assets] == ["agent"]
    assert sorted(calls) == ["api.openverse.org", "commons.wikimedia.org"]


def test_catalogue_timeout_does_not_skip_other_source_or_bypass_verification(tmp_path, monkeypatch):
    def lookup(network, url, **kwargs):
        if urlsplit(url).hostname == "commons.wikimedia.org":
            raise TimeoutError("slow catalogue")
        return catalogues(network, url, **kwargs)

    monkeypatch.setattr(Network, "json", lookup)
    client = Agent(batch_size=2, generated=(0,))
    result = run(request(tmp_path, public_photo_search=True, search_rounds=1), client)
    assert not result.error and client.searches == 1
    assert result.discovered == result.screened == 2 and result.examined == 1
    candidates = manifest(result)["statistics"]["candidates"]
    assert any(c["provider"] == "openverse" and c["source_kind"] == "generated_label" for c in candidates)
    assert [a.candidate.image_url for a in result.assets] == [candidate_row(1)["image_url"]]


def test_cancellation_during_catalogue_query_stops_discovery(tmp_path, monkeypatch):
    calls = []

    def cancel(network, url, **kwargs):
        calls.append(url)
        network.cancel.set()
        raise TimeoutError("cancelled")

    monkeypatch.setattr(Network, "json", cancel)
    client = Agent()
    result = run(request(tmp_path, public_photo_search=True), client)
    assert result.cancelled and not result.error and not client.calls
    assert len(calls) == 1


def test_authenticated_search_does_not_save_credentials_in_reports_or_cache(tmp_path, monkeypatch):
    client = openverse_credentials.Client("test-openverse-id", "test-openverse-secret")
    bearer = "test-openverse-token"
    monkeypatch.setattr(openverse_credentials, "load_client", lambda: client)
    calls = []

    def token(network, url, fields):
        assert url == openverse_auth.TOKEN and fields["client_secret"] == client.client_secret
        calls.append("token")
        return {"access_token": bearer, "expires_in": 600}

    def lookup(network, url, **kwargs):
        header = kwargs["headers"].get("Authorization")
        if url == openverse_auth.IMAGES:
            assert header == "Bearer " + bearer
            calls.append("authenticated")
        else:
            assert not header
        return catalogues(network, url, **kwargs)

    def photo(network, url, **kwargs):
        assert "Authorization" not in (kwargs.get("headers") or {})
        return photo_bytes(url)

    monkeypatch.setattr(Network, "post_form", token)
    monkeypatch.setattr(Network, "json", lookup)
    monkeypatch.setattr(Network, "get", photo)
    req = request(tmp_path, public_photo_search=True, search_rounds=1, verify_sources=False)
    agent = SwitchAgent(batch_size=2)
    result = WideSearchPipeline(agent).run(req, Event())
    assert not result.error and calls == ["token", "authenticated"]
    assert any(a.candidate.provider == "openverse" for a in result.assets)
    assert (result.folder / "sources.csv").is_file() and (result.folder / "manifest.json").is_file()
    secrets = (client.client_id, client.client_secret, bearer)
    assert not any(value in str(agent.calls) for value in secrets)
    for path in tmp_path.rglob("*"):
        if path.is_file():
            contents = path.read_bytes()
            assert not any(value.encode() in contents for value in secrets), path.name
