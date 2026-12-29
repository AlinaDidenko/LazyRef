"""Guide-aware post-ranking. No network, private photos or stored benchmark labels."""

from copy import deepcopy
from dataclasses import asdict, replace
import hashlib
from pathlib import Path
import json
from threading import Event
from types import SimpleNamespace

import pytest
from PIL import Image

from lazyref import pose_geometry
from lazyref.custom_priorities import approved_plan
from lazyref.exporter import LiveResults, export_results, ranked_results
from lazyref.pose_review import PoseReview, check_saved_comparison
from lazyref.pose_selection import VERSION, comparison_criterion, refine_selection
from lazyref.retry_analysis import retry_review
from lazyref.review_session import ReviewSession
from lazyref.wide_agent import SCREEN_SCHEMA
from lazyref.wide_search import WideSearchPipeline
from test_core import make_asset, picture
from test_custom_priorities import evaluate
from test_wide_search import Agent, full_loader, manifest, preview_loader, request


def options(tmp_path):
    labels = [("subject", "a person"), ("pose", "sitting"), ("pose", "crossed legs"),
              ("detail", "hand open"), ("view", "front"), ("scene", "park")]
    rows = [dict(id=f"c{i}", kind=kind, label=label, priority="preferred" if kind == "scene" else "required")
            for i, (kind, label) in enumerate(labels, 1)]
    guide = tmp_path / "guide.png"
    Image.new("RGB", (192, 256), "black").save(guide)
    return request(tmp_path, search_profile="custom", reference_image=guide, reference_mode="visual",
                   custom_criteria=rows, verify_sources=False)


def checked(tmp_path, name, plan, score, *, missing=(), uncertain=(), seed=0):
    a = make_asset(tmp_path, name, seed=seed)
    rating = evaluate(plan["criteria"], a, missing=missing)
    for check in rating.criterion_checks:
        if check["id"] in uncertain:
            check["status"] = "uncertain"
    a.assessment = replace(rating, score=score)
    return a


def fixture(tmp_path):
    req = options(tmp_path)
    plan = approved_plan(req.custom_criteria)
    a = checked(tmp_path, "aaaa", plan, 95, seed=1)
    b = checked(tmp_path, "bbbb", plan, 92, seed=2)
    c = checked(tmp_path, "cccc", plan, 74, uncertain=("c4",), seed=3)
    d = checked(tmp_path, "dddd", plan, 68, missing=("c4",), seed=4)
    items = {x.candidate.id: dict(gap=gap, keep=96, preview_sha256="a" * 64)
             for x, gap in zip([a, b, c, d], ["near", "wide", "near", "near"])}
    stats = {"pose_comparison": dict(version=VERSION, status="ready", guide_gap="near",
                                      guide_sha256="b" * 64, criterion="c3", items=items)}
    return req, plan, [a, b, c, d], stats


@pytest.mark.parametrize("text", ["схрещені ноги", "ноги схрещені", "Нога на ногу", "Коліно на коліні",
                                   "нога закинута на іншу ногу", "legs crossed", "cross-legged",
                                   "Seated, knee over knee", "Leg over the other"])
def test_accept_explicit_relationship(tmp_path, text):
    req = options(tmp_path)
    req.custom_criteria[2]["label"] = text
    assert comparison_criterion(req, approved_plan(req.custom_criteria)) == "c3"


@pytest.mark.parametrize("text", ["crossed arms", "knees to the left", "legs not crossed", "not cross-legged",
                                  "legs crossed at the ankles", "схрещені руки", "ноги схрещені у щиколотках",
                                  "ноги не схрещені", "схрещені ноги, поза лотоса", "side view"])
def test_do_not_use_irrelevant_or_negated_cue_even_with_stale_keywords(tmp_path, text):
    req = options(tmp_path)
    req.custom_criteria[2].update(label=text, keywords=["crossed legs"])
    assert comparison_criterion(req, approved_plan(req.custom_criteria)) is None


@pytest.mark.parametrize("changes", [dict(search_schedule="classic"), dict(search_schedule="paired"),
                                     dict(search_schedule="sequential"), dict(search_strategy="legacy"),
                                     dict(search_profile="pose"), dict(search_profile="strict"),
                                     dict(reference_mode="pose"), dict(reference_image=None)])
def test_other_modes_never_load_or_reorder(tmp_path, changes):
    req, plan, ranked, stats = fixture(tmp_path)
    req = replace(req, **changes)
    assert PoseReview.start(req, plan, None, {}) is None
    assert refine_selection(req, plan, ranked, stats) is ranked


@pytest.mark.parametrize("priority", ["preferred", "ignored"])
def test_optional_or_ignored_pose_is_never_required(tmp_path, priority):
    req = options(tmp_path)
    req.custom_criteria[2]["priority"] = priority
    assert comparison_criterion(req, approved_plan(req.custom_criteria)) is None


def test_reorder_only_the_cutoff_preserve_reasons_and_live_order(tmp_path):
    req, plan, ranked, stats = fixture(tmp_path)
    a, b, c, d = ranked
    before = deepcopy(ranked)
    assert ranked_results(req, ranked) == [a, b, c, d]
    assert refine_selection(req, plan, ranked, stats) == [a, c, b, d]
    assert ranked == before and not c.is_close and b.is_close
    assert stats["pose_changes"][0]["out"] == "bbbb"
    assert stats["pose_changes"][0]["in"] == "cccc"
    calls = []
    LiveResults(req, calls.append).update([replace(x, review_owned=True) for x in ranked])
    assert [a.candidate.id for a in calls[0]] == ["aaaa", "bbbb"]
    folder, saved = export_results(req, ranked, plan, stats)
    assert [a.candidate.id for a in saved] == ["aaaa", "cccc"]
    manifest_data = json.loads((folder / "manifest.json").read_bytes())
    assert manifest_data["partial_matches"] == 1
    assert saved[1].path.parent.name == "partial"
    assert manifest_data["results"][1]["assessment"] == asdict(c.assessment)
    assert [a.candidate.id for a in ranked_results(req, ranked)] == ["aaaa", "bbbb", "cccc", "dddd"]


@pytest.mark.parametrize("bad", ["no_guide", "wide_guide", "incomplete", "bad_keep", "unexpected_gap", "low",
                                 "not_met", "subject", "view", "target", "two", "no_conflict",
                                 "weak_screen", "occluded", "pending", "wrong_rule", "wrong_version"])
def test_uncertainty_or_inconsistent_metadata_protect_existing_winners(tmp_path, bad):
    req, plan, ranked, stats = fixture(tmp_path)
    a, b, c, d = ranked
    data = stats["pose_comparison"]
    items = data["items"]
    checks = c.assessment.criterion_checks
    stats["pose_changes"] = [{"out": "stale"}]
    if bad == "no_guide":
        data.pop("guide_gap")
    if bad == "wide_guide":
        data["guide_gap"] = "wide"
    if bad == "incomplete":
        items.pop("aaaa")
    if bad == "bad_keep":
        items["cccc"]["keep"] = "95"
    if bad == "unexpected_gap":
        items["cccc"]["gap"] = "something"
    if bad == "low":
        c.assessment.score = 69
    if bad == "not_met":
        checks[3]["status"] = "not_met"
    if bad in ("subject", "view", "target", "two"):
        if bad != "two":
            checks[3]["status"] = "met"
        checks[dict(subject=0, view=4, target=2, two=0)[bad]]["status"] = "uncertain"
    if bad == "no_conflict":
        items["bbbb"]["gap"] = "unknown"
    if bad == "weak_screen":
        items["cccc"]["keep"] = 89
    if bad == "occluded":
        items["cccc"]["gap"] = "unknown"
    if bad == "pending":
        data["status"] = "pending"
    if bad == "wrong_rule":
        data["criterion"] = "c1"
    if bad == "wrong_version":
        data["version"] = -1
    assert refine_selection(req, plan, ranked, stats) == ranked
    assert "pose_changes" not in stats


def test_close_with_fewer_preferences_can_replace_conflict_but_not_good_winner(tmp_path):
    req, plan, ranked, stats = fixture(tmp_path)
    a, b, _, d = ranked
    c = checked(tmp_path, "cccc", plan, 87, missing=("c6",), seed=3)
    items = stats["pose_comparison"]["items"]
    items["cccc"]["gap"] = "unknown"
    assert refine_selection(req, plan, [a, b, c, d], stats) == [a, c, b, d]
    items["cccc"]["keep"] = 0
    assert refine_selection(req, plan, [a, b, c, d], stats) == [a, b, c, d]
    items["cccc"]["gap"] = "near"
    items["bbbb"]["gap"] = "near"
    assert refine_selection(req, plan, [a, b, c, d], stats) == [a, b, c, d]


def test_media_resolution_and_duplicate_filters_cannot_be_bypassed(tmp_path):
    req, plan, ranked, stats = fixture(tmp_path)
    a, b, c, d = ranked
    for i, x in enumerate((a, b, d)):
        picture(i * 5, size=(1280, 960)).save(x.path)
    c.width, c.height = 1600, 1200  # Spoofed metadata must not override the small file.
    _, saved = export_results(replace(req, high_quality_only=True), ranked, plan, stats)
    assert [x.candidate.id for x in saved] == ["aaaa", "bbbb"]
    c.assessment.media = "generated"
    _, saved = export_results(req, ranked, plan, stats)
    assert [x.candidate.id for x in saved] == ["aaaa", "bbbb"]
    c.assessment.media = "unverified"
    c.path = a.path
    _, saved = export_results(replace(req, enhanced_dedup=True), ranked, plan, stats)
    assert [x.candidate.id for x in saved] == ["aaaa", "bbbb"]


@pytest.mark.parametrize("views,answer", [
    ([.2, .4, .3, None], "near"), ([.65, .71, None, .93], "wide"),
    ([.45, .45, .45, .45], "near"), ([.60, .60, .60, .60], "wide"),
    ([.3, .7, .3, .3], "unknown"), ([None, .4, .1, .2], "unknown"),
    ([.35, .35, None, None], "unknown"), ([.53, .54, .52, .48], "unknown")])
def test_multiview_consensus(views, answer):
    assert pose_geometry.consensus(views) == answer
    assert pose_geometry.consensus([views[1], views[0], views[3], views[2]]) == answer


def test_slow_reader_does_not_hold_export_or_shutdown(tmp_path, monkeypatch):
    begun, release = Event(), Event()
    def load():
        begun.set()
        release.wait(timeout=10)
        return object()
    monkeypatch.setattr(pose_geometry, "load_model", load)
    monkeypatch.setattr(pose_geometry, "classify", lambda *args: "near")
    req, plan, ranked, stats = fixture(tmp_path)
    pose = PoseReview("c3", req.reference_image, "digest")
    try:
        assert begun.wait(5)
        for a in ranked:
            pose.add(replace(a, review_owned=True), "sha")
        data = pose.snapshot({})
        assert data["status"] == "pending"
        stats["pose_comparison"] = data
        assert refine_selection(req, plan, ranked, stats) is ranked
        pose.close()
        assert not pose.guide.done() and all(job.cancelled() for _, job in pose.jobs.values())
    finally:
        release.set()
        pose.pool.shutdown(wait=True)


@pytest.mark.parametrize("fault", ["absent", "damaged", "inconclusive", "read_error"])
def test_local_fault_never_fabricates_pose_or_changes_eligibility(tmp_path, monkeypatch, fault):
    req, plan, ranked, stats = fixture(tmp_path)
    if fault in ("absent", "damaged"):
        path = tmp_path / "model.onnx"
        if fault == "damaged":
            path.write_bytes(b"not the model")
        monkeypatch.setattr(pose_geometry, "_WEIGHTS", path)
    else:
        monkeypatch.setattr(pose_geometry, "load_model", object)
        def classify(net, path):
            if fault == "inconclusive":
                return "unknown"
            if path == req.reference_image:
                return "near"
            raise OSError("file unavailable")
        monkeypatch.setattr(pose_geometry, "classify", classify)
    pose = PoseReview("c3", req.reference_image, "digest")
    for a in ranked:
        pose.add(replace(a, review_owned=True), "sha")
    pose.pool.shutdown(wait=True)
    stats["pose_comparison"] = pose.snapshot({})
    assert stats["pose_comparison"]["status"] in ("guide_inconclusive", "unavailable")
    assert refine_selection(req, plan, ranked, stats) is ranked


def test_recovery_checks_preview_and_reference_bindings(tmp_path):
    req, plan, _, stats = fixture(tmp_path)
    session = SimpleNamespace(data={"plan": plan, "guide": {"sha256": "b" * 64},
        "assets": [{"candidate": {"id": "aaaa"}, "preview_sha256": "a" * 64}]})
    check_saved_comparison(stats, req, session)
    assert "pose_comparison" in stats
    for target in [session.data["guide"], session.data["assets"][0]]:
        changed = deepcopy(session)
        candidate = changed.data["guide"] if "sha256" in target else changed.data["assets"][0]
        candidate["sha256" if "sha256" in target else "preview_sha256"] = "other"
        stored = deepcopy(stats)
        check_saved_comparison(stored, req, changed)
        assert "pose_comparison" not in stored


def test_pipeline_guards_cache_retry_and_same_number_of_model_calls(tmp_path, monkeypatch):
    labels, calls, ready = {}, [], Event()
    def loader(c, directory, network):
        thumb, asset = preview_loader(c, directory, network)
        labels[hashlib.sha256(asset.preview.read_bytes()).digest()] = c.title
        return thumb, asset

    def classify(net, path):
        if path.suffix == ".png":
            return "near"
        title = labels[hashlib.sha256(path.read_bytes()).digest()]
        calls.append(title)
        if len(calls) >= 3:
            ready.set()
        return "wide" if title == "Photo 1" else "near"

    class Client(Agent):
        def request(self, prompt, schema, cancel, **kw):
            reply = super().request(prompt, schema, cancel, **kw)
            if schema is SCREEN_SCHEMA:
                for i, row in enumerate(reply["images"]):
                    row.update(priority=98-i)
            return reply

        def assess(self, description, batch, cancel, **kwargs):
            self.assess_calls += 1
            self.calls.append(("assess", [a.candidate.id for a in batch]))
            out = {}
            for asset in batch:
                i = int(asset.candidate.title.split()[-1])
                rating = evaluate(kwargs["criteria"], asset)
                rating.score = 95-i if i < 2 else 74
                if i >= 2:
                    rating.criterion_checks[3]["status"] = "uncertain"
                out[asset.candidate.id] = rating
            if len(batch) == 3 and not ready.wait(2):
                raise AssertionError("Previews did not run in parallel")
            return out

    monkeypatch.setattr(pose_geometry, "load_model", object)
    monkeypatch.setattr(pose_geometry, "classify", classify)
    req = replace(options(tmp_path), search_rounds=1)
    def run(agent):
        return WideSearchPipeline(agent, full_loader, preview_loader=loader).run(req, Event())

    client = Client(batch_size=3)
    result = run(client)
    assert not result.error, result.error
    assert [a.candidate.title for a in result.assets] == ["Photo 0", "Photo 2"]
    assert client.assess_calls == 1 and client.searches == 1 and result.pose_changes == 1
    assert result.assets[1].assessment.criterion_checks[3]["status"] == "uncertain"
    assert result.examined == len(calls) == 3 and manifest(result)["statistics"]["pose_changes"]
    cache_client = Client(batch_size=3)
    cached = run(cache_client)
    assert not cached.error and [a.candidate.title for a in cached.assets] == ["Photo 0", "Photo 2"]
    assert cached.reused_assessments == 3 and cached.pose_changes == 1
    assert manifest(cached)["statistics"]["pose_comparison"]["reused"] == 3
    assert not cache_client.calls and len(calls) == 3

    path = Path(manifest(result)["review_session"]["path"])
    session = ReviewSession.load_metadata(path)
    session.data["export_pending"] = True
    session.save()
    retry = retry_review(path, Event(), client=cache_client, save_only=True)
    assert not retry.error and [a.candidate.title for a in retry.assets] == ["Photo 0", "Photo 2"]
    assert retry.pose_changes == 1 and not cache_client.calls and len(calls) == 3


def test_installed_model_uses_local_cpu_and_rejects_empty_image(tmp_path):
    pytest.importorskip("onnxruntime")
    net = pose_geometry.load_model()
    assert net.get_providers() == ["CPUExecutionProvider"]
    assert pose_geometry.classify(net, options(tmp_path).reference_image) == "unknown"


def test_reviewer_does_not_reuse_changed_preview(tmp_path, monkeypatch):
    req, plan, ranked, stats = fixture(tmp_path)
    called = []
    monkeypatch.setattr(pose_geometry, "load_model", object)
    monkeypatch.setattr(pose_geometry, "classify", lambda net, path: called.append(path) or "near")
    pose = PoseReview("c3", req.reference_image, "b" * 64, stats["pose_comparison"])
    pose.add(replace(ranked[0], review_owned=True), "a" * 64)
    pose.add(replace(ranked[1], review_owned=True), "d" * 64)
    pose.pool.shutdown(wait=True)
    data = pose.snapshot({})
    assert data["reused"] == 1 and called == [ranked[1].preview]
    assert data["items"]["bbbb"]["keep"] == 0
    assert data["items"]["bbbb"]["gap"] == "near"


@pytest.mark.parametrize("views,answer", [
    ({1.0: [.85, .96], 1.1: [.74, .94], 1.2: [.30, .45]}, "unknown"),
    ({1.0: [.85, .96], 1.1: [.74, .94], 1.2: [None, .85]}, "unknown"),
    ({1.0: [None, .40]}, "unknown"),
    ({1.0: [None, .80], 1.05: [.4, .75]}, "unknown"),
    ({1.0: [None, .80], 1.05: [.69, .79], 1.1: [.71, .90], 1.2: [.77, .70]}, "wide"),
    ({1.0: [.10, .20], 1.1: [.50, .20]}, "near"),
    ({1.0: [.20, .79]}, "unknown")])
def test_conflicting_views_or_unconfirmed_width_are_not_ground_for_demotion(views, answer):
    assert pose_geometry.classify_views(views.__getitem__) == answer
    assert pose_geometry.classify_views(lambda pad: views[pad][::-1]) == answer


@pytest.mark.parametrize("color", ["white", "black"])
def test_frame_normalization_is_lossless_and_requires_symmetry(color):
    from PIL import ImageOps
    photo = picture(2, size=(600, 450))
    framed = ImageOps.expand(photo, border=20, fill=color)
    assert pose_geometry.without_frame(framed).tobytes() == photo.tobytes()
    assert framed.size == (640, 490)
    off_center = ImageOps.expand(photo, border=(5, 6, 8, 10), fill=color)
    assert pose_geometry.without_frame(off_center) is off_center
    framed.putpixel((8, 20), (17, 18, 19))
    assert pose_geometry.without_frame(framed) is framed
