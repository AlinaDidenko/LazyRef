"""Optional photo catalogues for a user-initiated wide search."""

from contextlib import nullcontext
from html import unescape
import re
from urllib.parse import urlsplit

from .access import SourceBlocked
from .download_budget import DownloadBudget
from .i18n import translate
from .images import MAX_BYTES
from .models import MUSEUM_ART, MUSEUM_PHOTOS, check_cancel
from . import museums, openverse_auth, pexafy
from .photo_filters import high_resolution
from .urls import remote_url
from .wide_agent import candidate_from


COMMONS = "https://commons.wikimedia.org/w/api.php"
OPENVERSE = openverse_auth.IMAGES
PROVIDERS = ("wikimedia", "openverse", "pexafy") + MUSEUM_PHOTOS + MUSEUM_ART
_COMMONS_STOPWORDS = frozenset({"a", "an", "the", "in", "on", "at", "of", "to", "for", "with", "by", "from", "and", "or"})
_OPENVERSE_VIEW_WORDS = frozenset({
    "side", "front", "back", "rear", "profile", "view", "angle", "framing",
    "frame", "shot", "waist-up", "full-body", "half-body", "close-up", "medium",
})


def _openverse_short_query(query):
    words = [w for w in re.findall(r"[^\W_]+(?:[-’'][^\W_]+)*", query)
             if w.lower() not in _COMMONS_STOPWORDS and w.lower() not in _OPENVERSE_VIEW_WORDS]
    short = " ".join(words[:3])
    return short if short and short.lower() != query.lower() else ""


class CatalogueBusy(RuntimeError):
    """The service explicitly asked us to wait before searching again."""


def _queries(plan, *, semantic=False, max_queries=2):
    # Never fall back to the full description, reference filename or image.
    # The first natural-language phrase keeps the pose and camera angle. The
    # compact discovery queries are for keyword catalogues such as Commons.
    fields = ("queries", "discovery_queries") if semantic else ("discovery_queries", "queries")
    chars, word_count = (240, 32) if semantic else (100, 6)
    result, seen = [], set()
    for key in fields:
        phrases = plan.get(key)
        if not isinstance(phrases, list):
            continue
        for phrase in phrases:
            if not isinstance(phrase, str) or re.search(r"[@/\\:]|\.(?:jpe?g|png|webp|heic|gif)\b", phrase, re.I):
                continue
            words = re.findall(r"[^\W_]+(?:[-’'][^\W_]+)*", phrase[:chars])
            if words:
                cleaned = " ".join(words[:word_count])
                folded = cleaned.lower()
                if folded not in seen:
                    seen.add(folded)
                    result.append(cleaned)
                    if len(result) >= max_queries:
                        return result
    return result


def _query(plan, *, semantic=False):
    found = _queries(plan, semantic=semantic, max_queries=1)
    return found[0] if found else ""


def _custom_phrases(plan):
    """Two concise alternatives for keyword-only catalogues, never the old draft.

    The editor removes keywords on any wording change. Keep the approved label
    as the fallback for edited or new rows. Pexafy retains the full phrase.
    """
    parts = {}
    for criterion in plan.get("criteria", []):
        if criterion.get("priority") != "required":
            continue
        phrases = [*criterion.get("keywords", []), criterion.get("label", "")]
        words = _query({"queries": phrases}).split()
        if words:
            parts.setdefault(criterion.get("kind"), []).append(words)

    subjects = parts.get("subject", [])
    poses = parts.get("pose", [])
    views = parts.get("view", [])
    contexts = parts.get("scene", []) + parts.get("detail", [])
    if not any((subjects, poses, views, contexts)):
        return []

    def compact(phrases):
        # Keep whole phrases when possible. A long first criterion should not
        # consume every slot before the action, object or angle is considered.
        words = []
        for phrase in phrases:
            tokens = [t for t in phrase if t.casefold() not in {"a", "an", "the", "of", "one"}]
            if not tokens:
                tokens = phrase
            if len(words) + len(tokens) > 6:
                shorter = [w for w in words + tokens if w.casefold() not in {"on", "in", "at", "with"}]
                if shorter and len(shorter) <= 6:
                    words = shorter
            else:
                words.extend(tokens)
        return " ".join(words)[:100].strip()

    head = subjects[:1]
    if (head and (poses or views or contexts) and len(head[0]) > 2
            and head[0][1].casefold() in {"in", "with", "wearing"}):
        head = [head[0][:1]]
    # Alternate action and interaction/view across already enabled services.
    primary = head + poses[:2] + contexts[:1]
    if len(poses) < 2:
        primary += views[:1]
    variants = [primary + subjects[1:], head + poses[-1:] + views[:1] + contexts[:1] + subjects[1:]]
    return list(dict.fromkeys(filter(None, (compact(group) for group in variants))))


def _compact_commons_query(query):
    words = re.findall(r"[^\W_]+(?:[-’'][^\W_]+)*", query)
    if len(words) <= 4:
        return query
    filtered = [w for w in words if w.lower() not in _COMMONS_STOPWORDS]
    return " ".join((filtered or words)[:5])


def _text(value):
    # Wikimedia credits often contain links, language wrappers and HTML entities.
    if not isinstance(value, str):
        return ""
    plain = re.sub(r"<[^>]*>", " ", unescape(value[:4096])).encode("utf-8", "replace").decode()
    return " ".join(plain.split())[:200]


def _url(value):
    url = remote_url(value)
    url.encode("utf-8")  # Reject lone surrogates before writing the session or cache.
    return url


def _https(value, hosts=()):
    url = _url(value)
    parts = urlsplit(url)
    if parts.scheme != "https" or (hosts and parts.hostname not in hosts):
        raise ValueError("Invalid catalogue URL")
    return url


def _usable(info, high_quality):
    size = info.get("filesize", info.get("size"))
    if type(size) is int and size > MAX_BYTES:
        return False
    w, h = info.get("width"), info.get("height")
    if type(w) is int and type(h) is int:
        return (min(w, h) >= 180 and w * h <= 40_000_000
                and (not high_quality or high_resolution(w, h)))
    return True  # Dimensions can be missing. The normal download checks still apply.


def _commons_row(page, high_quality):
    images = page.get("imageinfo")
    if not isinstance(images, list) or not images or not isinstance(images[0], dict):
        return
    info = images[0]
    if info.get("mime") not in ("image/jpeg", "image/png", "image/webp") or not _usable(info, high_quality):
        return
    metadata = info.get("extmetadata")

    def field(name):
        item = metadata.get(name) if isinstance(metadata, dict) else None
        return item.get("value") if isinstance(item, dict) else None

    return {"title": _text(page.get("title")).removeprefix("File:"),
            "image_url": _https(info.get("url"), ("upload.wikimedia.org",)),
            "page_url": _https(info.get("descriptionurl"), ("commons.wikimedia.org",)),
            "thumbnail_url": _https(info["thumburl"], ("upload.wikimedia.org", "thumb.wikimedia.org"))
                             if info.get("thumburl") else "",
            "creator": field("Attribution") or field("Artist"), "license": field("LicenseShortName"),
            "license_url": field("LicenseUrl")}


def _openverse_row(item, high_quality):
    # WordPress Photo Directory entries are usually uncategorized in Openverse.
    photo = item.get("category") == "photograph" or (item.get("source") == "wordpress" and not item.get("category"))
    if (item.get("mature") or not photo
            or item.get("filetype") not in (None, "jpg", "jpeg", "png", "webp")
            or not _usable(item, high_quality)):
        return
    code = _text(item.get("license")).upper()
    if code.startswith("BY"):
        code = "CC " + code
    return {"title": _text(item.get("title")) or "Openverse",
            "image_url": _https(item.get("url")), "page_url": _https(item.get("foreign_landing_url")),
            "thumbnail_url": _https(item["thumbnail"]) if item.get("thumbnail") else "",
            "creator": item.get("creator"), "license": (code + " " + _text(item.get("license_version"))).strip(),
            "license_url": item.get("license_url")}


def _pexafy_row(item, high_quality):
    if item.get("license_type") != "free" or item.get("mature") or item.get("nsfw"):
        return
    sizes = item.get("urls")
    if not isinstance(sizes, dict):
        return
    width, height = item.get("width"), item.get("height")
    if type(width) is int and type(height) is int:
        if min(width, height) < 180 or high_quality and not high_resolution(width, height):
            return
    # Use the provider's resized file. The actual downloaded size is checked separately.
    photo = sizes.get("full") or sizes.get("large") or item.get("image_url") or sizes.get("regular")
    preview = sizes.get("small") or sizes.get("thumb")
    source = _text(item.get("source")) or "Pexafy"
    license_url = {"pexels": "https://www.pexels.com/license/", "pixabay": "https://pixabay.com/service/license-summary/",
                   "unsplash": "https://unsplash.com/license"}.get(source.lower(), "https://pexafy.com/legal/licenses/")
    title = _text(item.get("alt_description") or item.get("source_description") or item.get("description"))
    return {"title": title or source, "image_url": _https(photo),
            "page_url": _https(item.get("source_image_url")),
            "thumbnail_url": _https(preview) if preview else "",
            "creator": item.get("photographer_full_name") or item.get("photographer_username"),
            "license": source + " · free", "license_url": license_url}


def with_catalogue_credit(candidate, row, provider):
    """Keep attribution separate from the independent source verification result."""
    candidate.provider = provider
    candidate.creator = _text(row.get("creator"))
    candidate.license = _text(row.get("license")) or candidate.license
    if provider in museums.MUSEUMS:
        if not museums.matches_source(candidate):
            raise ValueError("Invalid museum source")
        candidate.source = museums.MUSEUMS[provider]
        candidate.description = _text(row.get("description"))
        candidate.title = _text(row.get("title")) or candidate.source
    if row.get("license_url"):
        try:
            candidate.license_url = _url(row["license_url"])
        except ValueError:
            pass
    return candidate


def _lookup(network, url, params):
    if url == pexafy.SEARCH:
        with network.use_budget(DownloadBudget(max_seconds=15)):
            return pexafy.search(network, **params)
    budget_seconds = 12 if url == COMMONS else 8
    with network.use_budget(DownloadBudget(max_seconds=budget_seconds)):
        if url == OPENVERSE:
            data = openverse_auth.search_images(network, params)
        else:
            for attempt in range(2):
                data = network.json(url, params=params, headers={"Accept": "application/json"})
                if (url == COMMONS and isinstance(data, dict) and isinstance(data.get("error"), dict)
                        and data["error"].get("code") in ("maxlag", "cirrussearch-too-busy-error")
                        and attempt == 0):
                    network.cancel.wait(0.8)
                    check_cancel(network.cancel)
                    continue
                break
    if not isinstance(data, dict):
        raise ValueError("Invalid catalogue response")
    if "error" in data:
        error = data["error"]
        if isinstance(error, dict) and error.get("code") in ("maxlag", "cirrussearch-too-busy-error"):
            raise CatalogueBusy()
        raise ValueError("Catalogue search failed")
    if url == COMMONS:
        query = data.get("query", {} if data.get("batchcomplete") else None)
        rows = query.get("pages", []) if isinstance(query, dict) else None
    else:
        rows = data.get("results")
    if not isinstance(rows, list):
        raise ValueError("Invalid catalogue results")
    rows = [r for r in rows[:20] if isinstance(r, dict)]
    if url == COMMONS:
        # Generator pages come in page ID order. 'index' is the search ranking.
        rows.sort(key=lambda r: r["index"] if type(r.get("index")) is int else 100)
    return rows


def discover_public_photos(request, plan, pool, network, status):
    """Use bounded alternative phrases on empty catalogues. Never expand the user budget."""
    queries = _queries(plan, max_queries=2)
    query = queries[0] if queries else ""
    alt_query = queries[1] if len(queries) > 1 else ""
    phrases = _custom_phrases(plan) if request.search_profile == "custom" else []
    # Spread short, approved phrases across providers. HD mode keeps an alternate
    # only for genuinely empty responses. No retries for refusal or rate limits.
    split = bool(phrases and not request.high_quality_only)
    if split:
        query, alt_query = phrases[0], ""
    alternate = phrases[-1] if split else query
    catalogs = []
    collections = [provider for provider in museums.MUSEUMS if query and request.allows_museum(provider)]
    count = 2 * int(request.public_photo_search) + int(request.pexafy_mode != "off") + len(collections)
    limit = min(6, request.discovery_limit // 8, (request.discovery_limit - len(pool)) // max(count, 1))
    if limit <= 0:
        return [], []
    commons_query = query if split else _compact_commons_query(query)
    commons = {"action": "query", "format": "json", "formatversion": 2, "generator": "search",
               "gsrnamespace": 6, "gsrsearch": commons_query + " filetype:bitmap", "gsrlimit": limit * 2,
               "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 500,
               "iiextmetadatafilter": "Attribution|Artist|LicenseShortName|LicenseUrl"}
    openverse = {"q": alternate, "mature": "false", "page_size": limit * 2}
    if request.high_quality_only:
        # Stock providers often advertise the original size but link to a 960/1024 px preview.
        openverse.update(size="large", source="wordpress")
    else:
        openverse["category"] = "photograph"
    if request.public_photo_search and query:
        catalogs.extend((("Wikimedia Commons", "wikimedia", COMMONS, commons, _commons_row, query),
                         ("Openverse", "openverse", OPENVERSE, openverse, _openverse_row, alternate)))
    if request.pexafy_mode != "off":
        visual = request.pexafy_mode in ("image", "combined")
        words = _query(plan, semantic=True) if request.pexafy_mode != "image" else ""
        if words or visual:
            criteria = {"query": words, "reference": request.reference_image if visual else None, "per_page": limit * 2}
            catalogs.append(("Pexafy", "pexafy", pexafy.SEARCH, criteria, _pexafy_row, words))
    for provider in collections:
        phrase = alternate if provider.startswith("artic_") else query
        catalogs.append((museums.MUSEUMS[provider], provider, None, None, None, phrase))
    if not catalogs:
        return [], []
    found, warnings, seen = [], [], set(pool)
    if request.public_photo_search and query:
        status(translate("Шукаю додаткові фото у Wikimedia Commons та Openverse…"))

    def consume(rows, provider, parse, museum, used_query, report, slots):
        raw_count = 0
        for item in rows:
            raw_count += 1
            check_cancel(network.cancel)
            try:
                row = item if museum else parse(item, request.high_quality_only)
                candidate = candidate_from(row, network, [used_query]) if row else None
                if candidate and candidate.id not in seen:
                    found.append(with_catalogue_credit(candidate, row, provider))
                    seen.add(candidate.id)
                    report["returned"] += 1
                    if report["returned"] == slots:
                        return raw_count
                    continue
            except (ValueError, SourceBlocked):
                pass
            report["discarded"] += 1
        return raw_count

    for name, provider, url, params, parse, query in catalogs:
        check_cancel(network.cancel)
        museum = provider in museums.MUSEUMS
        slots = min(limit, 3) if museum else limit
        report = {"source": name, "queries": [query] if query else [], "returned": 0, "discarded": 0, "status": "running"}
        if museum:
            report["mode"] = "art" if provider in MUSEUM_ART else "photo"
        if provider == "pexafy":
            report["mode"] = request.pexafy_mode
        network.search_trace.append(report)
        known_queries = {q for q in (query, alt_query if provider != "pexafy" else "") if q}
        if provider == "openverse" and not split:
            known_queries.add(_openverse_short_query(query) or query)
        if any(c.provider == provider and c.search_query in known_queries for c in pool.values()):
            # The first page is already in this task's candidate cache. A fresh
            # search bypasses that cache and still makes a new request.
            report["status"] = "cached"
            continue
        if provider == "pexafy":
            status(translate({"text": "Pexafy шукає за описом…", "image": "Pexafy шукає за зразком…",
                              "combined": "Pexafy шукає за зразком і описом…"}[request.pexafy_mode]))
        if museum:
            status(translate("Шукаю твори мистецтва в {catalogue}…" if provider in MUSEUM_ART else
                             "Шукаю архівні фото в {catalogue}…", catalogue=name))
        try:
            lookup = (museums.search(network, provider, query, slots, request.high_quality_only)
                      if museum else nullcontext(_lookup(network, url, params)))
            with lookup as rows:
                raw_hits = consume(rows, provider, parse, museum, query, report, slots)
            # In HQ mode WordPress Photo Directory often returns 0 hits for pose phrases.
            # Retry once across all Openverse photographs (real downloaded pixels are still verified).
            if provider == "openverse" and request.high_quality_only and raw_hits == 0:
                fallback_params = {"q": query, "mature": "false", "page_size": limit * 2,
                                   "size": "large", "category": "photograph"}
                fallback_rows = _lookup(network, url, fallback_params)
                raw_hits += consume(fallback_rows, provider, parse, museum, query, report, slots)
            # If the primary phrase returned no records at all, try one compact alternate phrase.
            if (provider != "pexafy" and alt_query and alt_query != query and raw_hits == 0):
                report["queries"].append(alt_query)
                if museum:
                    alt_lookup = museums.search(network, provider, alt_query, slots, request.high_quality_only)
                elif provider == "wikimedia":
                    alt_params = {**params, "gsrsearch": _compact_commons_query(alt_query) + " filetype:bitmap"}
                    alt_lookup = nullcontext(_lookup(network, url, alt_params))
                else:
                    alt_params = ({"q": alt_query, "mature": "false", "page_size": limit * 2,
                                   "size": "large", "category": "photograph"}
                                  if request.high_quality_only else {**params, "q": alt_query})
                    alt_lookup = nullcontext(_lookup(network, url, alt_params))
                with alt_lookup as alt_rows:
                    raw_hits += consume(alt_rows, provider, parse, museum, alt_query, report, slots)
            # Openverse often returns 0 hits for 4-5 word queries containing camera-view terms.
            # Retry once with a compact 2-3 word query keeping category="photograph".
            if provider == "openverse" and raw_hits == 0 and not split:
                short_query = _openverse_short_query(query)
                if short_query and short_query.lower() not in {q.lower() for q in report["queries"]}:
                    report["queries"].append(short_query)
                    short_params = ({"q": short_query, "mature": "false", "page_size": limit * 2,
                                     "size": "large", "category": "photograph"}
                                    if request.high_quality_only else {**params, "q": short_query})
                    consume(_lookup(network, url, short_params), provider, parse, museum, short_query, report, slots)
        except (OSError, ValueError, RuntimeError) as exc:
            check_cancel(network.cancel)
            report.update(status="error", error=type(exc).__name__)
            if isinstance(exc, SourceBlocked) and "429" in exc.reason:
                message = "{catalogue} досяг ліміту запитів (HTTP 429). Продовжую пошук в інших джерелах."
            elif isinstance(exc, (openverse_auth.AuthenticationError, pexafy.KeyUnavailable)):
                message = "Не вдалося авторизуватися в {catalogue}. Продовжую пошук в інших джерелах."
            elif isinstance(exc, CatalogueBusy):
                message = "Каталог {catalogue} перевантажений. Продовжую пошук в інших джерелах."
            else:
                message = "Каталог {catalogue} недоступний. Продовжую пошук в інших джерелах."
            warnings.append(translate(message, catalogue=name))
            status(warnings[-1])
            continue
        report["status"] = "ok"
    check_cancel(network.cancel)
    status(translate("Відкриті каталоги додали {count} кандидатів." if collections else
                     "Відкриті фотокаталоги додали {count} кандидатів.", count=len(found)))
    return found, warnings
