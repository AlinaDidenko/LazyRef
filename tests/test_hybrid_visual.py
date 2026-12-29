"""Regression tests for the guide, small HD batches and quality gating."""
from dataclasses import replace
from threading import Event
import json

import pytest

from lazyref.custom_priorities import approved_plan
from lazyref.hybrid_policy import early_slots, flush_early, strong_selection
from lazyref.images import DuplicateIndex
from lazyref.models import Candidate
from lazyref.network import Network
from lazyref.wide_agent import prepare_discovery, screen, SCREEN_SCHEMA
from test_search_quality import PLAN, rating
from test_wide_search import Agent, preview_loader, request, photo_bytes


def custom():
    return approved_plan([dict(c, priority="preferred" if c["kind"] == "scene" else "required")
                          for c in PLAN["criteria"]])


@pytest.mark.parametrize("with_guide", [False, True])
def test_visual_guide_cannot_receive_an_id_or_reach_discovery(tmp_path, with_guide):
    guide = tmp_path / "guide.png"
    guide.write_bytes(photo_bytes(15))
    req = replace(request(tmp_path), search_profile="custom", search_schedule="pipeline",
                  reference_mode="visual" if with_guide else "pose",
                  reference_image=guide if with_guide else None)
    plan = custom()
    class Recorder(Agent):
        def request(self, prompt, schema, cancel, **kw):
            assert schema is SCREEN_SCHEMA and not kw.get("web_search")
            assert str(guide) not in prompt
            rows = json.loads(prompt.split("Task data: ")[1])["attachments"]
            assert [r["position"] for r in rows] == ([2, 3] if with_guide else [1, 2])
            assert kw["images"] == ([guide] if with_guide else []) + [a.preview for a in assets]
            return super().request(prompt, schema, cancel, **kw)
    network = Network(Event())
    network.search_trace = []
    try:
        assets = [preview_loader(Candidate(str(i), f"photo {i}"), tmp_path, network)[0] for i in range(2)]
        answers = screen(Recorder(), req, plan, assets, Event())
        assert set(answers) == {"0", "1"}
        prompt, _ = prepare_discovery(req, plan, {}, [], [], 40, network)
        assert str(guide) not in prompt and "guide.png" not in prompt
    finally:
        network.close()


def test_sparse_search_hints_are_bounded_and_do_not_include_links_or_titles(tmp_path):
    req = replace(request(tmp_path), search_schedule="pipeline")
    pool = {str(i): Candidate(str(i), "private-title", source=f"pub{i}.example.org",
             image_url=f"https://pub{i}.example.org/file?param=private-value", provider="agent") for i in range(60)}
    pool["bad"] = Candidate("bad", "not a host", source="exam.ple/user", provider="agent")
    pool["cat"] = Candidate("cat", "catalogue", source="images.example.com", provider="pexafy")
    network = Network(Event())
    network.search_trace = [{"status": "ok", "source": "Codex wide image search", "returned": 3, "discarded": 12}]
    try:
        prompt, _ = prepare_discovery(req, PLAN, pool, ["earlier"], [], 40, network)
        task = json.loads(prompt.split("Task data: ")[1])
        assert task["low_yield"] and task["last_new"] == 3 and task["last_discarded"] == 12
        assert len(task["recent_publishers"]) == 40
        assert all(w not in prompt for w in ("private-title", "private-value", "exam.ple/user", "images.example.com"))
        assert task["candidate_limit"] == 40
    finally:
        network.close()


def test_sparse_pools_allow_two_bounded_detail_waves_but_never_consume_final_reserve(tmp_path):
    req = replace(request(tmp_path), search_schedule="pipeline", search_rounds=6,
                  detail_limit=40, verify_sources=False)
    m = {"early_preview_examined": 0, "newly_examined": 0, "early_flushes": 0}
    assert flush_early(req, m, 0, 5, 2, 0)
    assert not flush_early(req, m, 0, 4, 2, 0)
    assert not flush_early(req, m, 0, 5, 1, 0)
    assert not flush_early(req, m, 12, 5, 8, 3)
    assert not flush_early(replace(req, detail_limit=9), m, 0, 8, 3, 0)
    assert early_slots(req, m, 5, True) == 3
    m.update(early_preview_examined=3, newly_examined=3, last_early_screened=5, early_flushes=1)
    assert early_slots(req, m, 9, True) == 0
    assert early_slots(req, m, 10, True) == 3
    assert early_slots(replace(req, verify_sources=True), m, 10, True) == 0
    assert flush_early(req, m, 5, 5, 4, 1)
    m.update(early_flushes=2)
    assert not flush_early(req, m, 5, 5, 4, 1)
    m.update(early_preview_examined=6, newly_examined=6)
    assert early_slots(req, m, 32, True) == 0


def test_only_the_displayed_set_can_justify_early_stop(tmp_path):
    req = replace(request(tmp_path), count=2, search_profile="custom")
    plan = custom()
    net = Network(Event())
    try:
        photos = [preview_loader(Candidate(str(i), f"photo {i}", source=f"s{i}.org"), tmp_path, net)[1]
                  for i in range(3)]
        descriptions = {p.candidate.id: DuplicateIndex.describe(p.path) for p in photos}
        for i, asset in enumerate(photos):
            score = rating(80 if i == 2 else 98, failed=() if i == 2 else ("c3",))
            checks = [{**c, "priority": f["priority"]} for c, f in zip(score.criterion_checks, plan["criteria"])]
            asset.assessment = replace(score, criterion_checks=checks, search_profile="custom")
        assert strong_selection(req, plan, photos[:2], descriptions)
        # Third photo outranks the others on the user's preferred criterion.
        assert not strong_selection(req, plan, photos, descriptions)
    finally:
        net.close()


@pytest.mark.parametrize("palette", [True, False])
def test_hidden_transparent_pixels_do_not_surface_as_coloured_stripes(palette):
    from io import BytesIO
    from PIL import Image
    from lazyref.images import _decode_rgb
    out = BytesIO()
    if palette:
        im = Image.new("P", (3, 1))
        im.putpalette([255, 0, 0, 0, 96, 32, 0, 0, 0] + [0] * (256*3-9))
        im.putdata([0, 1, 2])
        im.save(out, "PNG", transparency=bytes([0, 255, 128]))
    else:
        im = Image.new("RGBA", (3, 1))
        im.putdata([(255, 0, 0, 0), (0, 96, 32, 255), (0, 0, 0, 128)])
        im.save(out, "PNG")
    frame = _decode_rgb(out.getvalue(), verify_sources=False)
    assert frame.mode == "RGB"
    assert frame.getpixel((0, 0)) == (255, 255, 255)
    assert frame.getpixel((1, 0)) == (0, 96, 32)
    assert frame.getpixel((2, 0)) == (127, 127, 127)


def test_a_future_packaged_hybrid_has_its_own_data_and_installer_identity(monkeypatch, tmp_path):
    from pathlib import Path
    from lazyref.paths import data_directory
    local = tmp_path / "local"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    assert data_directory(tmp_path) == tmp_path
    (tmp_path/"runtime").mkdir()
    (tmp_path/"runtime"/"python.exe").touch()
    assert data_directory(tmp_path) == local / "LazyRefHybrid"
    root = Path(__file__).resolve().parents[1]
    iss = (root / "installer/LazyRef.iss").read_text(encoding="utf-8-sig")
    assert "3A431192-873E-48C8-B6B5-060DB4639141" not in iss
    assert "AppName=LazyRef Hybrid" in iss
    assert r"DefaultDirName={localappdata}\Programs\LazyRefHybrid" in iss
    assert "OutputBaseFilename=LazyRefHybrid-" in iss
    assert 'LazyRefHybrid-{version}-Windows-x64-Setup.exe' in (root / "tools/build_windows_installer.py").read_text(encoding="utf-8")
