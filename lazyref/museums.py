"""Small, text-only Open Access searches in the two museum collections."""

import json
import re
from contextlib import contextmanager

from .access import SourceBlocked
from .download_budget import DownloadBudget
from .models import MUSEUM_ART, MUSEUM_PHOTOS, check_cancel
from .network import USER_AGENT
from .photo_filters import high_resolution


ARTIC = "https://api.artic.edu/api/v1/artworks/search"
IIIF = "https://www.artic.edu/iiif/2/"
MET = "https://collectionapi.metmuseum.org/public/collection/v1.1/search"
MET_OBJECT = "https://collectionapi.metmuseum.org/public/collection/v1/objects/"
MUSEUMS = {"artic_photo": "Art Institute of Chicago", "artic_art": "Art Institute of Chicago",
           "met_photo": "The Met", "met_art": "The Met"}
_IMAGE_ID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", re.I)
_AIC_TYPES = {False: ["Photograph"], True: ["Painting", "Drawing", "Sculpture"]}
_JSON = {"Accept": "application/json"}


def _id(value):
    return type(value) is int and 0 < value < 2**53


def _description(kind, date):
    return kind + (" · " + date.strip()[:80] if isinstance(date, str) and date.strip() else "")


def _chicago(network, query, artwork, limit, high_quality):
    # A query with filters alone can rank completely unrelated objects. Require
    # a text match too, then check type and rights again on the returned record.
    types = _AIC_TYPES[artwork]
    search = {"query": {"bool": {
        "filter": [{"term": {"is_public_domain": True}}, {"terms": {"artwork_type_title.keyword": types}},
                   {"exists": {"field": "image_id"}}],
        "must": [{"multi_match": {"query": query, "minimum_should_match": "2<70%",
                                  "fields": ["title^5", "artist_title^3", "subject_titles^2",
                                             "thumbnail.alt_text", "description"]}}],
        "should": [{"match_phrase": {"title": {"query": query, "boost": 4}}}]
    }}, "limit": 2 * limit, "fields": ["id", "title", "artwork_type_title", "artist_title",
                                        "date_display", "is_public_domain", "image_id", "thumbnail"]}
    data = network.json(ARTIC, params={"params": json.dumps(search, separators=(",", ":"))},
                        headers={**_JSON, "AIC-User-Agent": USER_AGENT})
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        raise ValueError("Invalid Art Institute search response")
    for row in data["data"][:2 * limit]:
        check_cancel(network.cancel)
        if (not isinstance(row, dict) or not _id(row.get("id")) or row.get("is_public_domain") is not True
                or row.get("artwork_type_title") not in types or not isinstance(row.get("image_id"), str)
                or not _IMAGE_ID.fullmatch(row["image_id"])):
            yield None
            continue
        sizes = row.get("thumbnail")
        if isinstance(sizes, dict) and high_quality:
            w, h = sizes.get("width"), sizes.get("height")
            if type(w) is int and type(h) is int and not high_resolution(w, h):
                yield None
                continue
        base = IIIF + row["image_id"] + "/full/"
        # 1200 can resolve to the 843px preview. HQ uses the documented
        # 1686px size for public domain works and checks actual pixels later.
        yield {"title": row.get("title"), "creator": row.get("artist_title"),
               "description": _description(row["artwork_type_title"], row.get("date_display")),
               "image_url": base + ("1686" if high_quality else "843") + ",/0/default.jpg",
               "thumbnail_url": base + ("843" if high_quality else "400") + ",/0/default.jpg",
               "page_url": f"https://www.artic.edu/artworks/{row['id']}",
               "license": "Public domain", "license_url": "https://www.artic.edu/open-access"}


def _met_image(value):
    if not isinstance(value, str) or not value.startswith("https://images.metmuseum.org/CRDImages/"):
        return ""
    if re.search(r"[\s\\?#]", value) or not value.lower().endswith((".jpg", ".jpeg")):
        return ""
    return value


def _met_kind(row, artwork):
    # The search filter refers to a medium and can return a different class
    # (including negatives, textiles and photographs of works of art).
    classification = row.get("classification")
    if not isinstance(classification, str) or not classification.strip():
        classification = row.get("objectName")
    if not isinstance(classification, str):
        return ""
    kind = re.split("[-,]", classification, maxsplit=1)[0].strip().lower()
    if not artwork:
        return "Photograph" if kind in {"photograph", "photographs", "daguerreotype"} else ""
    if kind in {"painting", "paintings", "watercolor", "watercolors"}:
        return "Painting"
    if kind in {"drawing", "drawings"}:
        return "Drawing"
    if kind in {"sculpture", "sculptures", "statue", "statuette", "bust", "figurine"}:
        return "Sculpture"
    return ""


def _met(network, query, artwork, limit):
    params = {"q": query, "hasImages": "true", "limit": 2 * limit}
    if not artwork:
        params["medium"] = "Photographs"
    # The Met's combined medium filter can miss works in a single medium.
    # For art, request one ranked page and accept only known classes below.
    data = network.json(MET, params=params, headers=_JSON)
    if not isinstance(data, dict):
        raise ValueError("Invalid Met search response")
    ids = data.get("objectIDs")
    if ids is None and data.get("total") == 0:
        return
    if not isinstance(ids, list):
        raise ValueError("Invalid Met object IDs")
    seen = set()
    for number in ids[:2 * limit]:
        check_cancel(network.cancel)
        if not _id(number) or number in seen:
            yield None
            continue
        seen.add(number)
        try:
            row = network.json(MET_OBJECT + str(number), headers=_JSON)
        except (SourceBlocked, TimeoutError):
            raise
        except RuntimeError as exc:
            # A search can include withdrawn objects whose detail URL is 404.
            check_cancel(network.cancel)
            if not any(code in str(exc) for code in ("HTTP 404", "HTTP 410")):
                raise
            yield None
            continue
        except ValueError:
            check_cancel(network.cancel)
            yield None
            continue
        if (not isinstance(row, dict) or not _id(row.get("objectID")) or row["objectID"] != number
                or row.get("isPublicDomain") is not True):
            yield None
            continue
        kind = _met_kind(row, artwork)
        photo = _met_image(row.get("primaryImage"))
        if not kind or not photo:
            yield None
            continue
        yield {"title": row.get("title"), "creator": row.get("artistDisplayName"),
               "description": _description(kind, row.get("objectDate")),
               "image_url": photo, "thumbnail_url": _met_image(row.get("primaryImageSmall")),
               "page_url": f"https://www.metmuseum.org/art/collection/search/{number}",
               "license": "CC0", "license_url": "https://creativecommons.org/publicdomain/zero/1.0/"}


@contextmanager
def search(network, provider, query, limit, high_quality):
    """Keep earlier hits on partial failure, and bound all detail requests together."""
    artwork = provider in MUSEUM_ART
    if provider in ("artic_photo", "artic_art"):
        with network.use_budget(DownloadBudget(max_seconds=10)):
            yield _chicago(network, query, artwork, limit, high_quality)
    elif provider in ("met_photo", "met_art"):
        with network.use_budget(DownloadBudget(max_seconds=16)):
            yield _met(network, query, artwork, limit)
    else:
        raise ValueError("Unknown museum")


def matches_source(candidate):
    """Only restore museum labels on records from the expected collection."""
    if candidate.provider not in MUSEUM_PHOTOS + MUSEUM_ART:
        return False
    if candidate.provider.startswith("artic_"):
        page = "https://www.artic.edu/artworks/"
        valid = all(url.startswith(IIIF) for url in (candidate.image_url, candidate.thumbnail_url))
    else:
        page = "https://www.metmuseum.org/art/collection/search/"
        valid = _met_image(candidate.image_url) and (not candidate.thumbnail_url or _met_image(candidate.thumbnail_url))
    return bool(valid and candidate.page_url.startswith(page) and candidate.page_url[len(page):].isdigit())


def record_url(candidate):
    """Include the official object metadata alongside the human-facing collection page."""
    if not matches_source(candidate):
        return ""
    base = "https://api.artic.edu/api/v1/artworks/" if candidate.provider.startswith("artic_") else MET_OBJECT
    return base + candidate.page_url.rsplit("/", 1)[-1]
