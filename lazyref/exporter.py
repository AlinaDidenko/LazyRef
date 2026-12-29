"""Запис результатів і походження у нову папку кожного пошуку."""

import csv
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import datetime
import json
import hashlib
from pathlib import Path
import shutil

from .i18n import translate
from .models import Asset, MUSEUM_PHOTOS, SearchRequest
from .museums import record_url
from .urls import manual_link_details
from .priorities import profile_details
from .pose_selection import refine_selection
from .photo_history import NOT_SAVED, PhotoHistory
from .selection_modes import preview_selection, select_photos
from .photo_filters import filter_export, MIN_LONG_SIDE, MIN_SHORT_SIDE


class IncompleteExport(OSError):
    def __init__(self, folder, assets):
        super().__init__(translate("Не всі оцінені фото вдалося скопіювати. Повтори збереження добірки."))
        self.folder, self.assets = folder, assets


def ranked_results(request, eligible):
    return sorted(eligible,
        key=lambda a: (not a.is_close, -a.assessment.coverage,
                       -a.assessment.preference_coverage if request.search_profile == "custom" else 0,
                       -a.assessment.score, -min(a.width, a.height)))


class LiveResults:
    """Publish changed selections from saved reviews without exporting early."""

    def __init__(self, request, on_preview):
        self.request, self.on_preview = request, on_preview
        self.previous = ()

    def update(self, accepted):
        if self.on_preview is None:
            return
        # The pipeline already applied resolution and duplicate checks. Share
        # no mutable objects with the UI and never expose temporary downloads.
        eligible = (a for a in accepted if a.review_owned and a.eligible_for(self.request))
        top = preview_selection(self.request, ranked_results(self.request, eligible))
        paths = tuple(a.path for a in top)
        if paths != self.previous:
            self.previous = paths
            self.on_preview(deepcopy(top))


def selection_summary(request, result, stats):
    """Report the actual mode, including when a review was resumed in a later process."""
    if not request.tracks_photos:
        return
    result.requested = request.result_limit
    result.selection = stats.get("selection", {})
    result.previously_shown = stats.get("metrics", {}).get("previously_shown", result.previously_shown)
    result.duplicates = stats.get("duplicates", result.duplicates)
    if not result.folder:
        # Never pass the complete set of review-owned files to editable cards.
        result.assets = []


def export_results(request: SearchRequest, assets: list[Asset], plan: dict, stats: dict, *,
                   history=None) -> tuple[Path, list[Asset]]:
    request.output_dir.mkdir(parents=True, exist_ok=True)
    if not request.tracks_photos:
        return _write_results(request, assets, plan, stats)
    history = history or PhotoHistory(request)
    owner = (stats.get("review_session") or {}).get("id", "")
    metrics = stats.setdefault("metrics", {})
    stats.pop("history_excluded_ids", None)
    collection = incomplete = None
    opened = False
    try:
        # No model or network work inside this transaction. Recheck new winners
        # from other windows before copying anything. Also remember opt-out runs.
        retry = stats.get("search_mode") == "assessment_retry"
        with history.publication(owner if retry else "") as db:
            opened = True
            if history.pixels:
                excluded = {a.candidate.id for a in assets if a.eligible_for(request)
                            and (history.seen(history.describe(a)) or history.seen_crop(a))}
                if excluded:
                    stats["history_excluded_ids"] = sorted(excluded)
                    metrics["previously_shown"] = metrics.get("previously_shown", 0) + len(excluded)
                    stats["duplicates"] = stats.get("duplicates", 0) + len(excluded)
                    assets = [a for a in assets if a.candidate.id not in excluded]
            try:
                collection = _write_results(request, assets, plan, stats, prepared=history.selection)
            except IncompleteExport as exc:
                incomplete = exc
                collection = (exc.folder, exc.assets)
            history.remember(db, collection[1], owner, {a.candidate.id: a for a in assets})
    except OSError:
        if collection is None and (opened or request.only_new):
            raise
        stats.setdefault("warnings", []).append(NOT_SAVED)
        if collection is None:
            collection = _write_results(request, assets, plan, stats)
    if incomplete:
        raise incomplete
    return collection


def _write_results(request, assets, plan, stats, *, prepared=None):
    folder = request.output_dir / datetime.now().strftime("LazyRef_%Y-%m-%d_%H-%M-%S_%f")
    folder.mkdir(exist_ok=False)
    exported, records = [], []
    eligible = [a for a in assets if a.eligible_for(request)]
    if request.enhanced_dedup or request.high_quality_only:
        eligible = filter_export(request, eligible, stats, prepared=prepared)
    ranked = ranked_results(request, eligible)
    # Live ordering and the stopping policy must not depend on these late signals.
    ranked = refine_selection(request, plan, ranked, stats)
    ranked = select_photos(request, plan, ranked, stats)
    for asset in ranked:
        if len(exported) >= request.result_limit:
            break
        index = len(exported) + 1
        label = "close" if asset.is_close else "partial"
        destination = folder if asset.is_close else folder / "partial"
        destination.mkdir(exist_ok=True)
        target = destination / f"{index:02d}_{label}.jpg"
        try:
            shutil.copyfile(asset.path, target)
        except OSError:
            target.unlink(missing_ok=True)
            stats.setdefault("warnings", []).append(translate("Не вдалося зберегти: {title}", title=asset.candidate.title))
            continue
        # The independent exported copy can be removed without breaking review.
        exported.append(replace(asset, path=target, preview=target, review_owned=False))
        records.append({"file": target.relative_to(folder).as_posix(), "match": label, "capture_method": asset.method,
            "width": asset.width, "height": asset.height, "source": asdict(asset.candidate),
            "assessment": asdict(asset.assessment)})
        if record := record_url(asset.candidate):
            records[-1]["museum_record_url"] = record
    guide = None
    incomplete = IncompleteExport(folder, exported) if len(exported) < min(request.result_limit, len(ranked)) else None
    if incomplete:
        stats["error"] = "\n".join(filter(None, (stats.get("error", ""), str(incomplete))))
    if request.reference_image:
        guide = {"kind": "visual_reference" if request.reference_mode == "visual" else "ai_generated_pose_guide", "path": str(request.reference_image.resolve()),
                 "sha256": hashlib.sha256(request.reference_image.read_bytes()).hexdigest(),
                 "included_in_results": False}
    manifest = {"version": 8, "created": datetime.now().astimezone().isoformat(),
        "verify_sources": request.verify_sources,
        "photo_filters": {"enhanced_dedup": request.enhanced_dedup, "high_quality_only": request.high_quality_only,
                          "min_long_side": MIN_LONG_SIDE, "min_short_side": MIN_SHORT_SIDE},
        "provenance_status": "assessment_enabled" if request.verify_sources else "unverified",
        "description": request.description, "requested": request.result_limit, "saved": len(exported),
        "selection_mode": request.selection_mode, "search_target": request.count, "only_new": request.only_new,
        "requested_model": request.model,
        "requested_reasoning_effort": request.reasoning_effort,
        "reference_mode": request.reference_mode,
        "custom_criteria": request.custom_criteria,
        "close_matches": sum(a.is_close for a in exported),
        "partial_matches": sum(not a.is_close for a in exported),
        "provider": request.provider, "candidate_limit": request.candidate_limit,
        "search_rounds": request.search_rounds,
        "search_strategy": request.search_strategy,
        "search_schedule": request.search_schedule if request.search_strategy == "wide" else "sequential",
        "public_photo_search": request.search_strategy == "wide" and request.public_photo_search,
        "pexafy_mode": request.pexafy_mode if request.search_strategy == "wide" else "off",
        "museum_photos": request.search_strategy == "wide" and request.museum_photos,
        "museum_art": request.search_strategy == "wide" and request.museum_art,
        "search_budgets": {"discovery": request.discovery_limit, "detail": request.detail_limit,
                           "reuse_cache": request.reuse_cache} if request.search_strategy == "wide" else None,
        "search_profile": profile_details(request.search_profile),
        "reference_guide": guide,
        "usage": stats.get("usage"),
        "review_session": stats.get("review_session"),
        "artistic_nudity": request.allows_artistic_nudity,
        "plan": plan, "statistics": stats, "results": records,
        "authenticity_note": (translate("Оцінка моделі не підтверджує походження фото. Перевіряй джерело.") if request.verify_sources
                              else translate("Походження не перевірено. Оцінено відповідність пози; зображення може бути згенерованим або намальованим.")),
        "license_note": translate("Ліцензія вказана джерелом; перед використанням перевір її на оригінальній сторінці.")}
    (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    if stats.get("usage"):
        (folder / "usage.json").write_text(json.dumps(stats["usage"], ensure_ascii=False, indent=2), encoding="utf-8")
    if stats.get("access_links"):
        with (folder / "access_links.csv").open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(map(translate, ("Назва", "Посилання", "Джерело", "Статус")))
            for link in stats["access_links"]:
                title, source, reason = manual_link_details(link)
                row = [title, link["url"], source, translate(reason)]
                writer.writerow(["'" + str(x) if str(x).startswith(("=", "+", "-", "@")) else x for x in row])
    with (folder / "sources.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(map(translate, ("Файл", "Джерело", "Автор", "Ліцензія", "Посилання на ліцензію", "Відповідність", "Пояснення", "Спосіб збереження", "Перевірка походження",
                         "Музейна колекція", "Назва", "Вид і дата", "Запис музею (API)")))
        for asset in exported:
            c = asset.candidate
            collection = (translate("Твір мистецтва") if c.is_museum_art else
                          translate("Архівне фото") if c.provider in MUSEUM_PHOTOS else "")
            row = [asset.path.relative_to(folder).as_posix(), asset.candidate.page_url or asset.candidate.local_path,
                asset.candidate.creator, asset.candidate.license, asset.candidate.license_url,
                asset.assessment.score, asset.assessment.reason, asset.method,
                translate("Увімкнена; автентичність не гарантована") if request.verify_sources else translate("Походження не перевірено"),
                collection, c.title, c.description if collection else "", record_url(c)]
            # Зовнішні назви не мають стати формулами, якщо CSV відкриють в Excel.
            writer.writerow(["'" + str(x) if str(x).startswith(("=", "+", "-", "@")) else x for x in row])
    if incomplete:
        raise incomplete
    return folder, exported

