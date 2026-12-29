"""Restart, stale cache, migration and disclosure boundaries for local photo history."""

from dataclasses import replace
from threading import Event
import json
import sqlite3

import pytest

from lazyref.exporter import export_results
from lazyref.images import DuplicateIndex, prepare
from lazyref.photo_history import AUTO_DESCRIPTION, PhotoHistory, scope_key
from lazyref.i18n import translate
from lazyref.search_history import clear_search_history
from lazyref.wide_search import WideSearchPipeline
from test_core import make_asset, picture
from test_wide_search import Agent, full_loader, manifest, photo_bytes, preview_loader, request, run


def _req(root, **kwargs):
    return request(root, selection_mode="precise", only_new=True, **kwargs)


def _paths(result):
    assert not result.error, result.error
    return {a.path.read_bytes() for a in result.assets}


def test_two_fresh_pipelines_without_continuation_use_stored_runners_up(tmp_path):
    req = _req(tmp_path)
    a = run(req)
    client = Agent()
    b = run(replace(req), client)
    assert a.folder != b.folder
    assert len(_paths(a)) == len(_paths(b)) == 2 and not (_paths(a) & _paths(b))
    assert b.previously_shown == 2 and not client.calls and not client.plan_calls
    assert manifest(b)["statistics"]["metrics"]["previously_shown"] == 2
    assert manifest(b)["only_new"]
    allowed = run(replace(req, only_new=False))
    # The cache promotes the most recent accepted candidates when scores tie.
    assert len(allowed.assets) == 2 and _paths(allowed) <= (_paths(a) | _paths(b))
    assert not allowed.previously_shown
    c = run(replace(req, selection_mode="more"))
    assert not _paths(c) & (_paths(a) | _paths(b))
    assert len(c.assets) >= 1


def test_fresh_no_cache_all_duplicates_do_not_consume_details(tmp_path):
    req = _req(tmp_path, reuse_cache=False, search_rounds=1)
    first = run(req, Agent(batch_size=2))
    before = _paths(first)
    req = replace(req, description="  " + req.description.upper().replace(" ", "   "),
                  model="another", count=5, selection_mode="more")
    client = Agent(batch_size=2)
    result = run(req, client)
    assert not result.error and not result.assets
    assert result.previously_shown == 2 and not result.continuation
    assert result.examined == 0 and not client.assess_calls
    assert not any(kind in ("assess", "source", "screen") for kind, _ in client.calls)
    assert before == _paths(first)
    assert not (tmp_path / "_search_cache").exists()


def test_only_published_files_are_remembered_even_when_opted_out(tmp_path):
    req = _req(tmp_path, reuse_cache=False)
    first = run(replace(req, only_new=False))
    again = run(req)
    assert len(first.selection["more"]) > len(first.assets)
    assert len(again.assets) == 2 and not (_paths(first) & _paths(again))
    assert all(a.candidate.id in first.selection["more"] for a in again.assets)
    db = tmp_path / "_photo_history/photos.sqlite3"
    raw = db.read_bytes()
    assert req.description.encode() not in raw and b"https://" not in raw
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT COUNT(*) FROM photos").fetchone()[0] == 4
    con.close()


def test_different_text_reference_or_folder_is_independent(tmp_path):
    root = tmp_path / "out"
    a = make_asset(tmp_path)
    g = tmp_path / "guide.png"
    copy = tmp_path / "copy.png"
    picture(1).save(g)
    copy.write_bytes(g.read_bytes())
    req = _req(root, reference_image=g, reference_mode="visual")

    def save(r):
        return export_results(r, [a], {}, {})[1]

    assert save(req)
    assert not save(replace(req, count=10, reference_image=copy, selection_mode="more"))
    assert save(replace(req, description="Another pose"))
    assert save(replace(req, output_dir=tmp_path / "another folder"))
    picture(8).save(g)
    assert save(req)
    assert scope_key(AUTO_DESCRIPTION, "guide") == scope_key(translate(AUTO_DESCRIPTION, "en"), "guide")


def test_migration_of_older_exports_and_reset_do_not_delete_originals(tmp_path):
    original_request = request(tmp_path / "results")
    old = run(original_request)
    before = _paths(old)
    doc = manifest(old)
    for k in ("selection_mode", "only_new", "search_target"):
        doc.pop(k, None)
    path = old.folder / "manifest.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    untouched = path.read_bytes()
    req = replace(original_request, only_new=True, selection_mode="precise")
    result = run(req)
    assert not _paths(result) & before and result.previously_shown == 2
    clear_search_history(req.output_dir)
    history = PhotoHistory(req)
    history.start()
    assert len(history.pixels) == 4
    clear_search_history(req.output_dir, forget=True)
    again = PhotoHistory(req)
    again.start()
    assert not again.pixels
    assert before == _paths(old) and untouched == path.read_bytes()


def test_old_export_cannot_redirect_history_to_a_different_file(tmp_path):
    old = tmp_path / "LazyRef_2026-03-03_09-20-20_123456"
    old.mkdir()
    asset = make_asset(tmp_path)
    req = _req(tmp_path)
    names = [str(asset.path), "../" + asset.path.name, "partial/../../x.jpg", "file:///test.jpg", "01_close.jpg:stream"]
    (old / "manifest.json").write_text(json.dumps({"description": req.description, "reference_guide": None,
        "results": [{"file": name} for name in names]}), encoding="utf-8")
    book = PhotoHistory(req)
    book.start()
    assert not book.pixels


def test_resizes_and_reencoding_match_but_other_photos_do_not(tmp_path):
    original = make_asset(tmp_path)
    picture(0).save(original.path, quality=95)
    req = _req(tmp_path)
    export_results(req, [original], {}, {})
    resized = tmp_path / "different_address.jpg"
    picture(0).resize((360, 270)).save(resized, quality=68)
    book = PhotoHistory(req)
    book.start()
    assert book.seen(DuplicateIndex.describe(resized))
    assert not book.seen(DuplicateIndex.describe(make_asset(tmp_path, "fresh", 6).path))
    assert not export_results(req, [replace(original, path=resized)], {}, {})[1]


def test_changed_url_content_is_not_suppressed(tmp_path):
    req = _req(tmp_path, reuse_cache=False)
    first = run(req)

    def changed(c, directory, network):
        number = int(c.title.split()[-1])
        seed = {0: 100, 2: 0}.get(number, number)
        asset = prepare(photo_bytes(seed), c, directory, "download")
        return replace(asset, method="screening_thumbnail"), asset

    second = WideSearchPipeline(Agent(), full_loader, preview_loader=changed).run(req, Event())
    assert first.assets[0].candidate.id == second.assets[0].candidate.id
    assert not (_paths(first) & _paths(second))
    assert second.previously_shown == 2


def test_racing_search_rechecks_winners_at_export(tmp_path):
    req = _req(tmp_path)
    a, b = PhotoHistory(req), PhotoHistory(req)
    a.start()
    b.start()
    files = [make_asset(tmp_path, f"a{i}", i) for i in range(5)]
    stats = {}
    _, first = export_results(req, files, {}, {}, history=a)
    _, second = export_results(req, files, {}, stats, history=b)
    assert len(first) == len(second) == 2
    assert set(stats["history_excluded_ids"]) == {a.candidate.id for a in first}
    assert not {a.candidate.id for a in first} & {a.candidate.id for a in second}


def test_corrupt_storage_fails_before_network_and_no_silent_repeats(tmp_path):
    (tmp_path / "_photo_history").mkdir()
    db = tmp_path / "_photo_history/photos.sqlite3"
    db.write_bytes(b"not a database")
    client = Agent()
    result = run(_req(tmp_path), client)
    assert not client.plan_calls and not client.calls
    assert "Історія фото" in result.error and not result.assets
    assert db.read_bytes() == b"not a database"
    allowed = run(replace(_req(tmp_path), only_new=False))
    assert _paths(allowed) and any("історію фото" in w for w in allowed.warnings)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("rect", [(120, 90, 1080, 810), (120, 0, 1080, 900), (0, 0, 1080, 810)])
def test_enhanced_history_matches_cropped_reposts_in_either_order(tmp_path, rect, reverse):
    from test_photo_filters import asset
    im = picture(size=(1200, 900))
    photos = [asset(tmp_path, "original", im), asset(tmp_path, "crop", im.crop(rect))]
    if reverse:
        photos.reverse()
    req = _req(tmp_path, enhanced_dedup=True)
    assert export_results(req, photos[:1], {}, {})[1]
    stats = {}
    assert not export_results(req, photos[1:], {}, stats)[1]
    assert stats["metrics"]["previously_shown"] == 1
    assert export_results(req, [asset(tmp_path, "new", picture(4, (1200, 900)))], {}, {})[1]


def test_export_reuses_live_views_and_invalidates_changed_files(tmp_path, monkeypatch):
    from lazyref import photo_filters
    from test_photo_filters import asset
    seen = []
    orig = photo_filters._views

    def counted(path):
        seen.append(path)
        return orig(path)

    monkeypatch.setattr(photo_filters, "_views", counted)
    req = _req(tmp_path, enhanced_dedup=True)
    selector = photo_filters.ResultSelection(True)
    photos = [asset(tmp_path, f"p{i}", picture(i)) for i in range(3)]
    live = []
    for item in photos:
        selector.add(item, live)
    assert len(live) == len(seen) == 3
    book = PhotoHistory(req, selector)
    assert len(export_results(req, live, {}, {}, history=book)[1]) == 2
    assert len(seen) == 3
    picture(7, (800, 600)).save(photos[0].path)
    photo_filters.filter_export(req, photos, {}, prepared=selector)
    assert len(seen) == 4 and seen[-1] == photos[0].path


def test_removing_stale_cache_candidates_frees_slots_before_discovery(tmp_path):
    broad = request(tmp_path, selection_mode="more", only_new=True)
    first = run(broad)
    assert len(first.assets) == 6 and first.examined == 8
    client = Agent()
    second = run(replace(broad, selection_mode="precise"), client)
    assert len(second.assets) == 2 and second.reused_assessments == 2
    assert not client.calls and second.previously_shown == 6
    assert not _paths(first) & _paths(second)


def test_same_session_retry_keeps_first_batch_but_new_search_excludes_collection(tmp_path):
    from lazyref.retry_analysis import retry_review

    req = request(tmp_path, selection_mode="more", only_new=True)
    partial = run(req, Agent(fail_assess=2))
    assert partial.error == "Test timeout" and len(partial.assets) == 3
    finished = retry_review(partial.retry_path, Event(), client=Agent())
    assert len(finished.assets) == 6 and not finished.export_pending and not finished.error
    assert finished.selection["mode"] == "more" and finished.requested == 6
    assert {a.path.read_bytes() for a in partial.assets} <= _paths(finished)
    next_result = run(req)
    assert not _paths(finished) & _paths(next_result)


def test_legacy_search_reuses_fingerprints_and_obeys_strict_filter(tmp_path):
    from lazyref.models import Candidate, SearchRequest
    from lazyref.pipeline import SearchPipeline
    from test_core import FakeClient

    def execute(req):
        candidates = [Candidate(str(i), str(i)) for i in range(8)]
        def load(candidate, directory, network):
            return make_asset(directory, candidate.id, int(candidate.id))
        return SearchPipeline(FakeClient(), lambda *args: (candidates, []), load).run(req, Event())

    req = SearchRequest("Людина сидить", 2, tmp_path / "out", candidate_limit=8, only_new=True,
                        selection_mode="precise")
    result = execute(req)
    assert not result.error and not result.assets
    a = execute(replace(req, selection_mode="more"))
    b = execute(replace(req, selection_mode="more"))
    assert len(_paths(a)) == 6 and len(_paths(b)) == 2 and b.previously_shown == 6
    assert not _paths(a) & _paths(b)


def test_different_poses_on_similar_backgrounds_are_not_crops(tmp_path):
    from PIL import Image, ImageDraw
    from test_photo_filters import asset
    req = _req(tmp_path, enhanced_dedup=True)
    for i, arm in enumerate(((420, 170), (420, 300), (370, 380))):
        photo = Image.new("RGB", (600, 450), "#dddddd")
        draw = ImageDraw.Draw(photo)
        draw.ellipse((270, 40, 330, 100), fill="#654321")
        draw.line([(300, 100), (300, 280), (230, 420)], fill="#543210", width=22)
        draw.line([(300, 280), (380, 420)], fill="#543210", width=22)
        draw.line([(230, 220), (300, 150), arm], fill="#543210", width=18)
        assert export_results(req, [asset(tmp_path, str(i), photo)], {}, {})[1]


def test_deleting_a_collection_does_not_forget_and_other_folder_is_independent(tmp_path):
    req = _req(tmp_path)
    a = run(req)
    previous = _paths(a)
    for p in (a.folder / "manifest.json", *(asset.path for asset in a.assets)):
        p.unlink()
    b = run(req)
    assert b.previously_shown == 2 and not (_paths(b) & previous)
    c = run(replace(req, output_dir=tmp_path / "separate"))
    assert _paths(c) == previous
