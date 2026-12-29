"""The two views use a common budget and preserve all admission criteria."""

from dataclasses import replace
from threading import Event

import pytest

from lazyref.exporter import export_results
from lazyref.models import selection_limit
from lazyref.review_session import ReviewSession
from lazyref.search_cache import task_key
from lazyref.selection_modes import confirmed
from lazyref.settings import normalize_settings
from lazyref.wide_search import WideSearchPipeline
from test_core import make_asset
from test_search_quality import PLAN, rating
from test_wide_search import Agent, full_loader, manifest, preview_loader, request


class Mixed(Agent):
    def __init__(self, strong=1):
        super().__init__(batch_size=12)
        self.strong = strong

    def assess(self, description, batch, cancel, **kw):
        super().assess(description, batch, cancel, **kw)
        return {a.candidate.id: rating(90) if int(a.candidate.title.split()[-1]) < self.strong
                else rating(70, uncertain=("c2",)) for a in batch}


def mixed_search(req, strong=1):
    client = Mixed(strong)
    frames = []
    result = WideSearchPipeline(client, full_loader, preview_loader=preview_loader,
                                on_preview=frames.append).run(req, Event())
    assert not result.error, result.error
    return result, frames, client


def test_same_cost_and_strict_previews_even_when_too_few_matches(tmp_path):
    req = request(tmp_path / "precise", selection_mode="precise", search_rounds=1)
    strict, frames, c1 = mixed_search(req)
    broad, previews, c2 = mixed_search(replace(req, output_dir=tmp_path / "more", selection_mode="more"))
    assert len(strict.assets) == 1 and len(broad.assets) == 6
    assert all(a.is_close for frame in frames for a in frame) and frames
    assert any(not a.is_close for frame in previews for a in frame)
    assert strict.examined == broad.examined == 8
    assert [k for k, _ in c1.calls] == [k for k, _ in c2.calls]
    assert strict.selection["more"] == broad.selection["more"]
    assert strict.selection["precise"] == [a.candidate.id for a in strict.assets]
    assert strict.requested == req.count and broad.requested == 6
    assert manifest(broad)["partial_matches"] == 5
    assert manifest(broad)["search_target"] == req.count
    assert not (strict.folder / "partial").exists()
    assert all(a.path.parent.name == "partial" for a in broad.assets if not a.is_close)


@pytest.mark.parametrize("count,wide", [(1, 3), (2, 6), (5, 15), (6, 18), (7, 20), (10, 20), (34, 34), (40, 40)])
def test_limits(count, wide):
    assert selection_limit(count, "more") == wide
    assert selection_limit(count, "precise") == selection_limit(count, "standard") == count


def test_strict_can_be_empty_without_leaking_partials(tmp_path):
    req = request(tmp_path, selection_mode="precise", only_new=True, search_rounds=1)
    result, frames, _ = mixed_search(req, 0)
    assert not result.assets and not frames
    assert not result.selection["precise"] and len(result.selection["more"]) == 6
    assert not list(result.folder.rglob("*.jpg"))
    assert not manifest(result)["results"]
    again, _, _ = mixed_search(replace(req, selection_mode="more"), 0)
    assert len(again.assets) == 6 and not again.previously_shown


@pytest.mark.parametrize("mode", ["precise", "more"])
def test_wide_does_not_override_source_or_quality(mode, tmp_path):
    req = request(tmp_path, selection_mode=mode, high_quality_only=True)
    bad = [make_asset(tmp_path, "small", 1), make_asset(tmp_path, "bad", 2, medium="drawing")]
    assert not export_results(req, bad, PLAN, {})[1]
    req = replace(req, high_quality_only=False)
    assert [a.candidate.id for a in export_results(req, bad, PLAN, {})[1]] == ["small"]


def test_unmet_optional_pose_alone_is_not_an_exact_pose(tmp_path):
    a = make_asset(tmp_path)
    a.assessment = replace(rating(95, uncertain=("c2",)), search_profile="custom")
    for item in a.assessment.criterion_checks:
        item["priority"] = "preferred" if item["kind"] == "pose" else "required"
    assert a.is_close and not confirmed(a)
    a.assessment.criterion_checks[1]["status"] = "met"
    assert confirmed(a)


def test_modes_do_not_change_assessment_cache_identity_and_resume(tmp_path):
    old = request(tmp_path)
    req = replace(old, selection_mode="more", only_new=True)
    assert task_key(old) == task_key(req) == task_key(replace(req, selection_mode="precise"))
    original = ReviewSession.create(req, PLAN)
    assert ReviewSession.load_metadata(original.path).saved_analysis_request() == req
    for name in ("only_new", "selection_mode"):
        original.data["request"].pop(name)
    original.save()
    assert ReviewSession.load_metadata(original.path).saved_analysis_request() == old


def test_invalid_preferences_and_values(tmp_path):
    values, invalid = normalize_settings({"selection_mode": [], "only_new": "false"}, tmp_path)
    assert set(invalid) == {"only_new", "selection_mode"}
    assert values == {"selection_mode": "more", "only_new": True}
    with pytest.raises(ValueError):
        request(tmp_path, selection_mode="everything").validate()
    with pytest.raises(ValueError):
        request(tmp_path, only_new=1).validate()


def test_strict_checks_an_explicit_pose_conflict_while_more_preserves_alternatives(tmp_path):
    from test_pose_selection import fixture
    req, plan, assets, stats = fixture(tmp_path)
    _, precise = export_results(replace(req, selection_mode="precise"), assets, plan, stats)
    assert [a.candidate.id for a in precise] == ["aaaa"]
    assert stats["selection"]["conflicts"] == ["bbbb"]
    _, more = export_results(replace(req, selection_mode="more"), assets, plan, stats)
    assert {a.candidate.id for a in more} == {"aaaa", "bbbb", "cccc", "dddd"}


@pytest.mark.parametrize("support,expected", [(99, ["bbbb"]), (55, [])])
def test_general_pose_conflict_requires_strong_support(tmp_path, support, expected):
    from test_auto_pose import example
    req, plan, assets, stats = example(tmp_path)
    items = stats["pose_comparison"]["items"]
    for row in items.values():
        row["pose"].update(similarity=80, support=90)
    items["bbbb"]["pose"].update(similarity=25, support=support)
    _, precise = export_results(replace(req, selection_mode="precise"), assets, plan, stats)
    assert stats["selection"]["conflicts"] == expected
    assert [a.candidate.id for a in precise] == (["aaaa", "cccc"] if expected else ["aaaa", "bbbb"])
    assert "bbbb" in stats["selection"]["more"]


def test_no_history_for_a_failed_file_copy_and_no_fallback_to_partials(tmp_path, monkeypatch):
    from lazyref import exporter
    from lazyref.photo_history import PhotoHistory
    req = request(tmp_path, selection_mode="precise", only_new=True)
    good = make_asset(tmp_path, "one", 1)
    broken = make_asset(tmp_path, "two", 2)
    partial = make_asset(tmp_path, "partial", 3, score=70)
    real = exporter.shutil.copyfile

    def fail(source, target):
        if source == broken.path:
            raise OSError("test")
        return real(source, target)

    monkeypatch.setattr(exporter.shutil, "copyfile", fail)
    with pytest.raises(exporter.IncompleteExport) as err:
        export_results(req, [good, broken, partial], {}, {})
    assert [a.candidate.id for a in err.value.assets] == ["one"]
    history = PhotoHistory(req)
    history.start()
    assert history.seen(history.describe(good))
    assert not history.seen(history.describe(broken)) and not history.seen(history.describe(partial))
