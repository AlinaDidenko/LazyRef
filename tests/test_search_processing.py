"""Keep search results unchanged while avoiding repeated processing of the same pixels."""

from contextlib import closing
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image, ImageOps

from lazyref.images import DuplicateIndex, screening_preview
from lazyref.models import Asset, Candidate
from lazyref.search_cache import SearchCache, file_hash, key_for
from test_core import picture
from test_wide_search import Agent, request, run


def test_original_is_decoded_once_and_produces_the_same_three_jpegs(tmp_path):
    source = BytesIO()
    exif = Image.Exif()
    exif[274] = 6  # Rotate 90 degrees clockwise.
    picture(size=(4253, 761)).save(source, "JPEG", exif=exif)
    candidate = Candidate("full", "sample", image_url="https://example.org/full.jpg")
    network = SimpleNamespace(cancel=Event(), get=lambda *a, **k: source.getvalue())

    with patch.object(Image, "open", wraps=Image.open) as open_image:
        screen, full = screening_preview(candidate, tmp_path, network)
    assert open_image.call_count == 1
    with Image.open(BytesIO(source.getvalue())) as original:
        frame = ImageOps.exif_transpose(original).convert("RGB")
    # Screening starts from the original, detail preview from the full-size output.
    for image, limit, quality, path in [(frame.copy(), 448, 80, screen.path),
                                        (frame, 4096, 94, full.path),
                                        (frame, 1100, 88, full.preview)]:
        image.thumbnail((limit, limit))
        expected = BytesIO()
        image.save(expected, "JPEG", quality=quality)
        assert path.read_bytes() == expected.getvalue()
    assert screen.height == 448 and full.height == 4096


def test_wide_search_reuses_descriptions_and_batches_only_completed_screens(tmp_path, monkeypatch):
    descriptions, batches = [], []
    describe, put_many = DuplicateIndex.describe, SearchCache.put_many

    def count_description(path):
        descriptions.append(path)
        return describe(path)

    def count_batch(cache, kind, entries):
        entries = list(entries)
        if kind == "screen":
            batches.append(len(entries))
        return put_many(cache, kind, entries)

    monkeypatch.setattr(DuplicateIndex, "describe", staticmethod(count_description))
    monkeypatch.setattr(SearchCache, "put_many", count_batch)
    client = Agent(outcome="reject")
    result = run(replace(request(tmp_path, enhanced_dedup=True), detail_limit=16), client)
    assert not result.error
    assert result.discovered == result.screened == 20
    assert result.examined == len(descriptions) == len(set(descriptions)) == 16
    assert batches == [len(data["attachments"]) for kind, data in client.calls if kind == "screen"] == [12, 8]


def test_batch_has_one_commit_and_failed_batch_leaves_no_partial_decisions(tmp_path):
    with closing(SearchCache(tmp_path / "cache")) as cache:
        statements = []
        cache.db.set_trace_callback(statements.append)
        values = [(str(i), {"priority": i}) for i in range(12)]
        cache.put_many("screen", values)
        assert statements.count("COMMIT") == 1
        assert all(cache.get("screen", key) == value for key, value in values)
        # A binding error after the first write rolls back the entire batch.
        cache.put_many("screen", [("0", {"priority": 99}), (object(), {})])
        assert cache.warning and not cache.db.in_transaction
        assert cache.get("screen", "0") == {"priority": 0}
        cache.put("screen", "next", {"priority": 50})
        assert cache.get("screen", "next") == {"priority": 50}


def test_shared_thumbnail_is_read_once_per_cache_operation_and_checked_on_reuse(tmp_path, monkeypatch):
    path = tmp_path / "screen.jpg"
    picture().save(path)
    digest = file_hash(path)
    candidate = Candidate("thumb", "sample", image_url="https://example.org/p.jpg")
    asset = Asset(candidate, path, path, 600, 450, "screening_thumbnail")
    reads = []
    read_bytes = Path.read_bytes

    def counted_read(file):
        reads.append(file)
        return read_bytes(file)

    with closing(SearchCache(tmp_path / "cache")) as cache:
        monkeypatch.setattr(Path, "read_bytes", counted_read)
        assert cache.store_asset("preview", asset) == digest
        assert reads == [path]
        cached = cache.asset("preview", candidate)
        assert cached.path == cached.preview and reads == [path, cached.path]
        cached.path.write_bytes(b"changed")
        assert cache.asset("preview", candidate) is None


def test_screenshot_cache_is_specific_to_its_page_but_downloads_can_be_shared(tmp_path):
    path = tmp_path / "sample.jpg"
    picture().save(path)
    first = Candidate("a", "sample", image_url="https://example.org/p.jpg", page_url="https://example.org/a")
    other = replace(first, page_url="https://example.org/b")
    asset = Asset(first, path, path, 600, 450, "screenshot")
    with closing(SearchCache(tmp_path / "cache")) as cache:
        cache.store_asset("full", asset)
        assert cache.asset("full", first).method == "screenshot"
        assert cache.asset("full", other) is None
        key = key_for([first.image_url, first.thumbnail_url])
        legacy = cache.get("full", key)
        assert first.page_url not in str(legacy)
        del legacy["page_key"]
        cache.put("full", key, legacy)
        assert cache.asset("full", first) is None
        cache.store_asset("full", replace(asset, method="download"))
        assert cache.asset("full", other).candidate == other
