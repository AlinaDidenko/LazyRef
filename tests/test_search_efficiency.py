"""Preserve original quality gates when compacting queries and avoiding wasted I/O."""

from threading import Event

import pytest

from lazyref.custom_priorities import approved_plan
from lazyref.images import download, screening_preview
from lazyref.models import Candidate
from lazyref.network import Network
from lazyref.photo_filters import LowResolution
from lazyref.public_photos import COMMONS, OPENVERSE, _custom_phrases, _query, discover_public_photos
from test_wide_search import photo_bytes, request


def criteria(*labels):
    return [{"id": f"c{i}", "kind": kind, "label": label, "keywords": [label], "priority": "required"}
            for i, (kind, label) in enumerate(labels, 1)]


def test_catalogue_keywords_use_different_approved_features_without_extra_queries(tmp_path):
    choices = criteria(("subject", "man in suit"), ("pose", "seated"), ("pose", "legs crossed"),
                       ("pose", "chin resting on one hand"), ("view", "front view"),
                       ("detail", "incidental"), ("scene", "ignored"))
    choices[-1]["priority"] = "ignored"
    choices[-2]["priority"] = "preferred"
    plan = approved_plan(choices)
    assert _query(plan, semantic=True) == "man in suit seated legs crossed chin resting on one hand front view"
    req = request(tmp_path, search_profile="custom", custom_criteria=choices, public_photo_search=True)
    net = Network(Event())
    calls = []

    net.search_trace = []

    def catalogue(url, params, **kwargs):
        calls.append((url, params))
        return {"query": {"pages": []}} if url == COMMONS else {"results": []}

    net.json = catalogue
    try:
        assert discover_public_photos(req, plan, {}, net, lambda _: None) == ([], [])
    finally:
        net.close()
    assert [url for url, _ in calls] == [COMMONS, OPENVERSE]
    assert calls[0][1]["gsrsearch"] == "man seated legs crossed filetype:bitmap"
    assert calls[1][1]["q"] == "man chin resting hand front view"
    assert not any(word in str(calls) for word in ("incidental", "ignored", req.description))


def test_short_phrases_fall_back_to_edited_label_and_filter_private_data():
    rows = criteria(("subject", "жінка"), ("pose", "біжить"), ("view", "rear view"),
                    ("scene", "private.png"), ("detail", "me@example.org"))
    rows[0]["keywords"] = ["woman"]
    rows[1]["keywords"] = []  # Edited in the dialog.
    rows[2]["keywords"] = [r"C:\secret\file.jpg", "from behind"]
    plan = approved_plan(rows)
    assert _custom_phrases(plan) == ["woman біжить from behind"]
    assert _custom_phrases(approved_plan(criteria(("detail", "left hand")))) == ["left hand"]


@pytest.mark.parametrize("size", [(1199, 800), (799, 1200), (6000, 900)])
def test_hd_rejection_skips_jpeg_writes_after_real_retry(tmp_path, size):
    c = Candidate("img", "title", image_url="https://example.org/a.jpg")
    net = Network(Event())
    net.high_quality_only = True
    payload = photo_bytes(1, size)
    calls = []
    net.get = lambda url, **kwargs: calls.append(url) or payload
    try:
        if max(size) <= 4096:
            screen, full = screening_preview(c, tmp_path, net)
            assert full is None and screen.path.is_file()
        with pytest.raises(LowResolution):
            download(c, tmp_path, net)
        assert not (tmp_path / "img.jpg").exists()
        assert not (tmp_path / "img-preview.jpg").exists()
        assert calls == [c.image_url] * (1 if max(size) > 4096 else 2)
    finally:
        net.close()


def test_low_resolution_full_url_does_not_hide_an_alternate_hd_file(tmp_path):
    c = Candidate("img", "title", image_url="https://example.org/a.jpg",
                  thumbnail_url="https://example.org/b.jpg")
    net = Network(Event())
    net.high_quality_only = True
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        return photo_bytes(1, (1100, 800) if url == c.image_url else (800, 1200))

    net.get = fetch
    try:
        full = download(c, tmp_path, net)
        assert full.path.exists() and full.preview.exists() and full.height == 1200
        assert calls == [c.image_url, c.thumbnail_url]
    finally:
        net.close()


def test_timing_includes_search_but_excludes_manual_confirmation(tmp_path, monkeypatch):
    from lazyref import wide_search
    from lazyref.ui import format_result_summary
    from lazyref.ui_text import UiText
    from test_custom_priorities import CustomAgent, choices
    from test_wide_search import full_loader, preview_loader

    clock = [10.0]
    monkeypatch.setattr(wide_search, "monotonic", lambda: clock[0])

    class Timed(CustomAgent):
        def plan(self, *args, **kwargs):
            clock[0] += 5
            return super().plan(*args, **kwargs)

        def assess(self, *args, **kwargs):
            clock[0] += 35
            return super().assess(*args, **kwargs)

    def edit(draft, cancel):
        clock[0] += 900
        return choices()

    req = request(tmp_path, search_rounds=1, search_profile="custom", verify_sources=False, reuse_cache=False)
    pipeline = wide_search.WideSearchPipeline(Timed(batch_size=6), full_loader, preview_loader=preview_loader,
                                              plan_editor=edit)
    result = pipeline.run(req, Event())
    assert not result.error and result.assets
    assert result.first_result_seconds == 40 and result.elapsed_seconds == 75
    summary = format_result_summary(UiText("uk"), result, len(result.assets), req)
    assert "До першого результату — 40 с · увесь пошук — 1 хв 15 с" in summary
    summary = format_result_summary(UiText("en"), result, len(result.assets), req)
    assert "First result in 40 s · total search time 1 min 15 s" in summary


def test_visual_detail_suggestion_is_optional_and_disappears_when_ignored():
    from lazyref.custom_priorities import draft_choices, plan_prompt

    assert "kind=detail preference" in plan_prompt("legs crossed", True)
    assert "kind=detail preference" not in plan_prompt("legs crossed", False)
    rows = draft_choices({"criteria": criteria(("pose", "legs crossed"), ("detail", "at the knees"))})
    assert [row["priority"] for row in rows] == ["required", "preferred"]
    assert _custom_phrases(approved_plan(rows)) == ["legs crossed"]
    rows[1]["priority"] = "ignored"
    assert "at the knees" not in str(approved_plan(rows))
