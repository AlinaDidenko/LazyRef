"""Пошук 0.4: широка вибірка → мініатюри → джерела → детальний аналіз.

Попередній алгоритм залишається в pipeline.py і search_agent.py.
"""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from contextvars import copy_context
from dataclasses import asdict, replace
from pathlib import Path
import tempfile
from threading import Event
from time import monotonic
from uuid import uuid4

from .access import SourceBlocked, hostname
from .authenticity import GeneratedImage
from .capture import BrowserCapture
from .codex import CodexClient, InvalidModelResponse
from .photo_history import PhotoHistory, file_digest
from .selection_modes import confirmed
from .exporter import selection_summary
from .exporter import IncompleteExport, LiveResults, export_results
from .i18n import translate
from .images import DuplicateIndex, download, prepare, screening_preview
from .models import MUSEUM_ART, MUSEUM_PHOTOS, Cancelled, SearchContinuation, SearchResult, check_cancel
from .network import Network
from .model_concurrency import ModelPair
from .hybrid_policy import (EarlyReviewFailed, defer_uncertain_tail, early_slots, flush_early,
                            shortlist, strong_selection)
from .search_schedule import assess_groups, collect_rounds
from .pose_review import PoseReview, describe_comparison
from .priorities import profile_details
from .review_session import ReviewSession
from .retry_analysis import ReviewLock
from .search_cache import SearchCache, task_key, key_for, file_hash, assessment_key, cached_rating, SOURCE_TTL
from .usage import UsageLedger, related_generation_usage
from .wide_agent import candidate_from, discover_wide, check_sources
from .screening import ThumbnailBatches
from .custom_priorities import make_plan
from .photo_filters import LowResolution, check_resolution, high_resolution, ResultSelection
from .public_photos import PROVIDERS, discover_public_photos, with_catalogue_credit
from .download_budget import request_budget
from .result_cleanup import cleanup_result, temporary_directory
from .urls import remote_url


PREVIEW_BATCH_SIZE = 12


class _PreviewQueue:
    """Overlap one known batch with screening. Only the search thread uses SQLite."""

    def __init__(self, loader, directory, network, cache, kind):
        self.loader, self.directory, self.network = loader, directory, network
        self.cache, self.kind = cache, kind
        self.pending = {}
        self.stop = Event()

    def __enter__(self):
        # A single downloader preserves HTTP ordering, rate limits and cookies.
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="LazyRef previews")
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.worker.shutdown(wait=True, cancel_futures=True)

    def load(self, candidate):
        check_cancel(self.stop)
        check_cancel(self.network.cancel)
        # Start the budget here, never while waiting for an earlier thumbnail
        # or for the model. The HTTP watchdog also observes this local stop.
        with request_budget(self.network) as budget:
            budget.interrupt = self.stop
            pair = self.loader(candidate, self.directory, self.network)
            check_cancel(self.network.cancel)
            return pair

    def prefetch(self, candidates, processed):
        for candidate in candidates:
            check_cancel(self.network.cancel)
            if candidate.id in processed or candidate.id in self.pending:
                continue
            cached = self.cache.asset(self.kind, candidate)
            future = None if cached else self.worker.submit(copy_context().run, self.load, candidate)
            self.pending[candidate.id] = (cached, future)

    def take(self, candidate):
        if candidate.id in self.pending:
            return self.pending.pop(candidate.id)
        return self.cache.asset(self.kind, candidate), None


class _SourcePages:
    """Keep distinct source pages under one image ID, without sharing evidence."""

    def __init__(self, access):
        self.access = access
        self.pages = {}

    def remember(self, candidate, pages):
        if not isinstance(pages, list) or not pages:
            return
        known = self.pages.setdefault(candidate.id, [candidate.page_url])
        for value in pages:
            try:
                page = remote_url(value)
            except ValueError:
                continue
            if page not in known:
                known.append(page)

    def history_row(self, candidate):
        row = asdict(candidate)
        other = [page for page in self.pages.get(candidate.id, ()) if page != candidate.page_url]
        if other:
            row["alternate_pages"] = other
        return row

    def available(self, candidate, *, screenshot=False):
        if not candidate.page_url:
            return candidate
        try:
            self.access.check(candidate.page_url)
            return candidate
        except SourceBlocked:
            if screenshot or candidate.provider in MUSEUM_ART + MUSEUM_PHOTOS:
                # Museum category, attribution and access rights belong to one record.
                raise
            for page in self.pages.get(candidate.id, ()):
                try:
                    self.access.check(page)
                except SourceBlocked:
                    continue
                # Attribution and license belong to the original page only.
                return replace(candidate, page_url=page, source=hostname(page), creator="",
                               provider="agent", license=translate("Умови джерела — див. сторінку фото"), license_url="",
                               source_kind="unknown", source_checked=False, source_notes="")
            raise


class WideSearchPipeline:
    def __init__(self, client=None, loader=download, *, preview_loader=screening_preview, wait_changed=None,
                 plan_editor=None, on_preview=None, on_activity=None):
        self.client, self.loader, self.preview_loader = client, loader, preview_loader
        self.wait_changed = wait_changed
        self.plan_editor = plan_editor
        self.on_preview = on_preview
        self.on_activity = on_activity

    def run(self, request, cancel, status=lambda text: None, progress=lambda value: None):
        started = monotonic()

        def edit_plan(draft, stop):
            # Comparing searches is useful only if time in the editor is excluded.
            nonlocal started
            opened = monotonic()
            try:
                return self.plan_editor(draft, stop)
            finally:
                started += monotonic() - opened

        request.validate()
        request.output_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=request.output_dir):
            pass
        result = SearchResult(None, [], request.count, search_profile=request.search_profile, search_strategy="wide",
                              verify_sources=request.verify_sources, enhanced_dedup=request.enhanced_dedup,
                              high_quality_only=request.high_quality_only)
        ledger = UsageLedger(request.output_dir / "_usage" / f"search_{uuid4().hex}.json", "search",
                             related_generation_usage(request.reference_image))
        result.usage_path = ledger.path
        cache = SearchCache(request.output_dir / "_search_cache", request.reuse_cache)
        network = Network(cancel)
        source_pages = _SourcePages(network.access)
        network.verify_sources = request.verify_sources
        network.high_quality_only = request.high_quality_only
        selection = ResultSelection(request.enhanced_dedup)
        live = LiveResults(request, self.on_preview)
        photo_history = PhotoHistory(request, selection)
        low_resolution_ids = set()
        full_kind = "full" if request.verify_sources else "full_unverified"
        preview_kind = "preview" if request.verify_sources else "preview_unverified"
        network.search_trace, network.source_trace = [], []
        capture = BrowserCapture(cancel, network.access)
        pool, full_images, screening, processed, origin_round = {}, {}, {}, set(), {}
        accepted, evaluations, rounds, precheck, errors = [], [], [], [], []
        pose = comparison = None
        plan, session, lock, task, history = {}, None, None, None, {}
        queries, cached_candidates = [], []
        preview_unique = DuplicateIndex()
        full_unique = DuplicateIndex(allow_larger=request.enhanced_dedup)
        settled_full = set()
        earlier = request.continuation or SearchContinuation()
        shown = DuplicateIndex()
        shown.records.extend(earlier.signatures)
        signatures = photo_history.signatures

        def skip_previous(key):
            processed.add(key)
            result.previously_shown += 1
            result.duplicates += 1

        def new_photo(asset):
            # Reuse the full-file descriptor we already need for deduplication.
            # A matching URL, title or thumbnail alone never excludes an image.
            description = full_unique.describe(asset.path)
            key = asset.candidate.id
            if (photo_history.seen(description)
                    or shown.records and shown.find_description(description) is not None):
                skip_previous(key)
                return None
            signatures[key] = description
            return description

        metrics = {"preview_downloads": 0, "full_download_attempts": 0, "screenshots": 0,
                   "cached_candidates": 0, "cached_previews": 0, "cached_files": 0,
                   "cached_plan": 0, "cached_screenings": 0, "cached_sources": 0,
                   "newly_screened": 0, "newly_examined": 0, "reused_assessments": 0,
                   "skipped_low_res_before_screen": 0, "early_preview_examined": 0,
                   "early_batches": 0, "early_flushes": 0, "adaptive_stop": False, "quality_extra_examined": 0,
                   "rate_limit_retries": 0, "overlapped_discoveries": 0, "breadth_recovery": 0,
                   "source_checks": 0, "overlapped_searches": 0, "paired_rounds": 0,
                   "adaptive_pair": False, "deferred_uncertain": 0, "web_429_examined": 0,
                   "pair_low_yield_fallback": 0, "overlapped_assessments": 0, "overlapped_screenings": 0}
        stop = "error"
        try:
            with temporary_directory(result, prefix="lazyref-wide-") as temporary, ExitStack() as tasks:
                directory = Path(temporary)
                try:
                    check_cancel(cancel)
                    photo_history.start(cancel)
                    client = self.client or CodexClient(request.codex_path, request.model,
                        reasoning_effort=request.reasoning_effort)
                    if request.pexafy_mode in ("image", "combined"):
                        # A visual search can find another size of its own seed.
                        # Reserve its group even when enlarged duplicates are preferred.
                        group, _ = full_unique.add_with_index(request.reference_image)
                        settled_full.add(group)
                    client.usage_ledger, client.wait_changed = ledger, self.wait_changed
                    if request.search_profile == "custom" and request.custom_criteria is None:
                        status(translate("Codex пропонує умови. Потім ти зможеш уточнити їх перед пошуком…"))
                    custom_plan = (make_plan(client, request, cancel, edit_plan if self.plan_editor else None)
                                   if request.search_profile == "custom" else None)
                    task = task_key(request)
                    history = cache.get("task", task) or {}
                    if not isinstance(history, dict):
                        history = {}
                    cached_candidates = history.get("candidates", [])
                    if not isinstance(cached_candidates, list):
                        cached_candidates = []
                    # Keep the Pexafy page on its own fixed 24-hour clock. Saving
                    # other search progress must never renew this provider's cache.
                    cached_candidates = [r for r in cached_candidates
                                         if isinstance(r, dict) and r.get("provider") != "pexafy"]
                    if request.pexafy_mode != "off":
                        page = cache.get("pexafy", task, SOURCE_TTL)
                        if isinstance(page, list):
                            cached_candidates = [r for r in page[:6] if isinstance(r, dict)
                                                 and r.get("provider") == "pexafy"] + cached_candidates
                    queries = [q for q in history.get("queries", []) if isinstance(q, str)][-32:]
                    if earlier.queries:
                        queries = list(dict.fromkeys([*queries, *earlier.queries]))[-32:]
                    plan = custom_plan or history.get("plan") or {}
                    if not (isinstance(plan, dict) and plan.get("criteria") and plan.get("queries") and plan.get("summary")):
                        status(translate("Codex складає план і описує позу для пошуку…"))
                        plan = make_plan(client, request, cancel, self.plan_editor)
                    elif custom_plan is None:
                        metrics["cached_plan"] = 1
                        status(translate("Використовую збережений план того самого запиту й зразка."))
                    plan = {**plan, "search_profile": profile_details(request.search_profile)}
                    result.summary = plan["summary"]
                    session = ReviewSession.create(request, plan, ledger.related_generation)
                    lock = ReviewLock(session.path.parent / "review.lock")
                    lock.__enter__()
                    pose = PoseReview.start(request, plan, session, history)
                    if pose:
                        tasks.callback(pose.close)
                        if self.on_activity is not None:
                            pose.watch_guide(self.on_activity)
                    ledger.mirror_path = session.path.parent / "attempts" / f"search_{ledger.run_id}.json"
                    ledger.save(strict=True)
                    reference_args = request.reference_args
                    profile_args = {"search_profile": request.search_profile} if request.search_profile != "strict" else {}
                    if request.classic_assessment:
                        profile_args["classic"] = True
                    if not request.verify_sources:
                        profile_args["verify_sources"] = False

                    # Only publish aggregate counts. No downloaded photos or unverified links
                    # are shared with the window before the normal LiveResults checks.
                    last_counts = None

                    def report_activity():
                        nonlocal last_counts
                        if self.on_activity is None or live.previous or cancel.is_set():
                            return
                        counts = (len(pool), len(screening),
                                  sum(d.get("decision") == "keep" for d in screening.values()))
                        if counts != last_counts:
                            last_counts = counts
                            try:
                                self.on_activity("counts", counts)
                            except Exception:
                                pass  # Progress reporting cannot interrupt a search.

                    def save_history():
                        if not request.reuse_cache:
                            return
                        # Кеш не замінює новий пошук: відхилені раніше фото йдуть у кінець.
                        scores = {e["id"]: (0 if e["close"] else 1 if e["accepted"] else 4) for e in evaluations}
                        current = sorted(pool.values(), key=lambda c: scores.get(c.id,
                            3 if screening.get(c.id, {}).get("decision") == "reject" else 2))
                        merged = {c.image_url: source_pages.history_row(c) for c in current if c.provider != "pexafy"}
                        for row in cached_candidates:
                            if row.get("provider") != "pexafy" and row.get("image_url") and len(merged) < 600:
                                merged.setdefault(row["image_url"], row)
                        saved_task = {"plan": plan, "queries": list(dict.fromkeys(queries))[-32:],
                                      "candidates": list(merged.values())}
                        if pose:
                            signals = comparison or history.get("pose_comparison")
                            if signals and isinstance(signals, dict) and signals.get("status") == "ready":
                                saved_task["pose_comparison"] = signals
                        cache.put("task", task, saved_task)

                    def source_key(c):
                        return key_for([c.page_url, c.image_url])

                    def apply_source(asset, evidence):
                        if isinstance(evidence, dict) and evidence.get("source_kind") in {"unknown", "photo_credit", "generated_label"}:
                            candidate = asset.candidate
                            credit = candidate.creator if candidate.provider in PROVIDERS else ""
                            asset.candidate = replace(candidate, creator=credit or evidence["creator"],
                                **{k: evidence[k] for k in ("source_kind", "source_notes", "source_checked")})
                            pool[asset.candidate.id] = asset.candidate

                    def record(batch, ratings, reused=False, context=None):
                        if context is None:
                            context = session.context(request)
                        session.complete(batch, ratings, request.search_profile, context=context)
                        for asset in batch:
                            a = replace(ratings[asset.candidate.id], search_profile=request.search_profile)
                            asset.assessment = a
                            processed.add(asset.candidate.id)
                            result.examined += 1
                            metrics["reused_assessments" if reused else "newly_examined"] += 1
                            evaluations.append({"id": asset.candidate.id, "title": asset.candidate.title,
                                "source_url": asset.candidate.page_url, "media": a.media, "confidence": a.confidence,
                                "score": a.score, "reference_type": a.reference_type, "accepted": asset.eligible_for(request),
                                "close": asset.is_close, "reason": a.reason, "matches": a.matches, "misses": a.misses,
                                "criterion_checks": a.criterion_checks, "round": origin_round.get(asset.candidate.id, 0), "from_cache": reused})
                            if asset.eligible_for(request):
                                if photo_history.seen_crop(asset):
                                    result.previously_shown += 1
                                    result.duplicates += 1
                                    selection.removed_ids.add(asset.candidate.id)
                                else:
                                    previous = len(selection.removed_ids)
                                    selection.add(asset, accepted)
                                    result.duplicates += len(selection.removed_ids) - previous
                            else:
                                result.rejected += 1
                            if not reused and request.reuse_cache:
                                cache.put("assessment", assessment_key(task, plan, asset), asdict(a))
                        save_history()
                        if session.persistence_error:
                            raise OSError(session.persistence_error)
                        if not cancel.is_set():
                            visible = (sum(confirmed(a) for a in accepted)
                                       if request.selection_mode == "precise" else len(accepted))
                            if visible and "first_result_seconds" not in metrics:
                                metrics["first_result_seconds"] = round(monotonic() - started, 3)
                            if visible >= request.count and "first_set_seconds" not in metrics:
                                metrics["first_set_seconds"] = round(monotonic() - started, 3)
                            live.update(accepted)

                    def reject(candidate, reason):
                        processed.add(candidate.id)
                        result.rejected += 1
                        precheck.append({"id": candidate.id, "title": candidate.title, "reason": str(reason)[:500]})

                    def restore_rating(c):
                        asset = cache.asset(full_kind, c)
                        evidence = cache.get("source", source_key(c), SOURCE_TTL) if request.verify_sources else {
                            "source_kind": "unknown", "source_notes": translate("Походження не перевірено"), "source_checked": False, "creator": ""}
                        if asset is None or not isinstance(evidence, dict):
                            return False
                        try:
                            check_resolution(asset, request.high_quality_only)
                        except LowResolution:
                            # A cached thumbnail must not hide a now-accessible original.
                            return False
                        apply_source(asset, evidence)
                        if request.verify_sources and asset.candidate.source_kind == "generated_label":
                            reject(c, asset.candidate.source_notes)
                            return True
                        rating = cached_rating(cache.get("assessment", assessment_key(task, plan, asset)),
                                               plan["criteria"], request.search_profile, request.verify_sources)
                        if rating is None:
                            return False
                        description = new_photo(asset)
                        if description is None:
                            return True
                        duplicate_group, is_new = full_unique.add_description(description, preferred=settled_full)
                        if not is_new:
                            processed.add(c.id)
                            result.duplicates += 1
                            return True
                        settled_full.add(duplicate_group)
                        metrics["cached_files"] += 1
                        metrics["cached_sources"] += int(request.verify_sources)
                        saved = session.add(asset, 0)
                        if pose:
                            pose.add(saved, session.data["assets"][-1]["preview_sha256"])
                        record([saved], {c.id: rating}, reused=True)
                        return True

                    def review_candidates(ordered, *, early=0):
                        offset = 0
                        extra = False
                        quality_mode = (request.execution_mode == "pipeline" and request.detail_limit >= 12
                                        and request.count >= 3)
                        def finished():
                            if early or not enough():
                                return False
                            if not quality_mode:
                                return True
                            # Do not let an early group displace a promising later wave.
                            if metrics["newly_examined"] < 8:
                                return False
                            return strong_selection(request, plan, accepted, signatures) or extra

                        while offset < len(ordered) and metrics["newly_examined"] < request.detail_limit and not finished():
                            check_cancel(cancel)
                            source_groups, descriptions = {}, {}
                            # A weak or repetitive full set earns one small extra review.
                            # Only spend it on plausible, previously screened candidates.
                            before = metrics["newly_examined"]
                            if (not early and quality_mode and before >= max(10, request.count * 2)
                                    and defer_uncertain_tail(request, accepted, screening, evaluations, ordered[offset:])):
                                metrics["deferred_uncertain"] = len(ordered) - offset
                                break
                            improve = not early and enough() and before >= 8
                            if improve:
                                ordered = [c for c in ordered[offset:] if screening[c.id]["decision"] == "keep"
                                           or screening[c.id]["priority"] >= 65]
                                offset = 0
                            span = 6 if metrics["early_preview_examined"] and jobs.peer is not None else 8
                            capacity = min(early or (3 if improve else span), request.detail_limit - before)
                            while offset < len(ordered) and len(source_groups) < capacity:
                                c = ordered[offset]
                                offset += 1
                                try:
                                    check_cancel(cancel)
                                    c = source_pages.available(c)
                                    asset = full_images.get(c.id) or cache.asset(full_kind, c)
                                    if asset:
                                        try:
                                            check_resolution(asset, request.high_quality_only)
                                        except LowResolution:
                                            asset = None
                                    if asset:
                                        metrics["cached_files"] += int(c.id not in full_images)
                                        asset.candidate = c
                                    else:
                                        metrics["full_download_attempts"] += 1
                                        status(translate("Завантажую зображення «{title}»", title=c.title[:80]))
                                        with request_budget(network) as budget:
                                            try:
                                                asset = self.loader(c, directory, network)
                                                check_cancel(cancel)
                                            except (Cancelled, GeneratedImage, SourceBlocked, LowResolution):
                                                raise
                                            except Exception:
                                                check_cancel(cancel)
                                                if (c.provider in MUSEUM_ART + MUSEUM_PHOTOS or not request.verify_sources
                                                        or not request.screenshots or not c.page_url or metrics["screenshots"] >= 3):
                                                    raise
                                                budget.check_total()
                                                metrics["screenshots"] += 1
                                                asset = prepare(capture.capture(c, deadline=budget.total_deadline),
                                                                c, directory, "screenshot")
                                                check_cancel(cancel)
                                        cache.store_asset(full_kind, asset)
                                    check_resolution(asset, request.high_quality_only)
                                    description = new_photo(asset)
                                    if description is None:
                                        continue
                                    duplicate_group, _ = full_unique.add_description(description, preferred=settled_full)
                                    if duplicate_group in settled_full:
                                        processed.add(c.id)
                                        result.duplicates += 1
                                        continue
                                    descriptions[c.id] = description
                                    source_groups.setdefault(duplicate_group, deque()).append(asset)
                                except Cancelled:
                                    raise
                                except GeneratedImage as exc:
                                    reject(c, exc)
                                except LowResolution as exc:
                                    low_resolution_ids.add(c.id)
                                    result.low_resolution_rejected = len(low_resolution_ids)
                                    reject(c, exc)
                                except Exception as exc:
                                    errors.append(f"Фото недоступне: {c.title[:80]} ({str(exc)[:100]})")
                            if request.enhanced_dedup:
                                # The first (larger) file may be inaccessible.
                                # Prefer the best remaining loaded copy rather
                                # than sealing its group with a smaller fallback.
                                source_groups = {key: deque(sorted(alternatives,
                                    key=lambda a: (min(a.width, a.height), a.width * a.height), reverse=True))
                                    for key, alternatives in source_groups.items()}
                            # Keep loaded alternatives until a source succeeds.
                            # Each wave checks one representative per group;
                            # source evidence and ratings remain candidate-owned.
                            while source_groups and metrics["newly_examined"] < request.detail_limit and not finished():
                                check_cancel(cancel)
                                group = []
                                for duplicate_group, alternatives in list(source_groups.items()):
                                    while alternatives:
                                        check_cancel(cancel)
                                        asset = alternatives.popleft()
                                        if settled_full:
                                            # Another group may have accepted a
                                            # larger copy in the preceding wave.
                                            match, _ = full_unique.add_description(
                                                descriptions[asset.candidate.id], preferred=settled_full)
                                            if match in settled_full:
                                                processed.add(asset.candidate.id)
                                                result.duplicates += 1
                                                continue
                                        try:
                                            asset.candidate = source_pages.available(
                                                asset.candidate, screenshot=asset.method == "screenshot")
                                        except SourceBlocked as exc:
                                            errors.append(str(exc))
                                            continue
                                        group.append((duplicate_group, asset))
                                        break
                                    else:
                                        del source_groups[duplicate_group]
                                to_check = []
                                for _, asset in group:
                                    if not request.verify_sources:
                                        apply_source(asset, {"source_kind": "unknown", "source_notes": translate("Походження не перевірено"),
                                                            "source_checked": False, "creator": ""})
                                        continue
                                    evidence = cache.get("source", source_key(asset.candidate), SOURCE_TTL)
                                    if isinstance(evidence, dict):
                                        apply_source(asset, evidence)
                                        metrics["cached_sources"] += 1
                                    else:
                                        to_check.append(asset)
                                if to_check:
                                    status(translate("Перевіряю джерела відібраних зображень · {count}", count=len(to_check)))
                                    evidence = check_sources(client, to_check, network, cancel, status)
                                    metrics["source_checks"] += len(to_check)
                                    for asset in to_check:
                                        apply_source(asset, evidence[asset.candidate.id])
                                        try:
                                            if asset.candidate.page_url:
                                                network.access.check(asset.candidate.page_url)
                                        except SourceBlocked:
                                            # An inaccessible page is not reusable
                                            # evidence of an available unknown source.
                                            continue
                                        cache.put("source", source_key(asset.candidate), evidence[asset.candidate.id])
                                check_cancel(cancel)
                                pending = []
                                for duplicate_group, asset in group:
                                    c = asset.candidate
                                    if c.source_kind != "generated_label":
                                        try:
                                            available = source_pages.available(c, screenshot=asset.method == "screenshot")
                                        except SourceBlocked as exc:
                                            errors.append(str(exc))
                                            continue
                                        if available is not c:
                                            # Same file, different page. Check its own evidence in
                                            # the next wave, without repeating download or screening.
                                            asset.candidate = available
                                            source_groups[duplicate_group].appendleft(asset)
                                            continue
                                    # A checked generated label is a rejection,
                                    # not a reason to seek a more permissive source.
                                    if request.enhanced_dedup:
                                        # Later candidates must compare against
                                        # the usable copy, not the blocked original.
                                        full_unique.replace_description(duplicate_group, descriptions[c.id])
                                    settled_full.add(duplicate_group)
                                    alternatives = source_groups.pop(duplicate_group)
                                    result.duplicates += len(alternatives)
                                    processed.update(a.candidate.id for a in alternatives)
                                    if request.verify_sources and c.source_kind == "generated_label":
                                        reject(c, c.source_notes)
                                        continue
                                    asset = session.add(asset, origin_round.get(c.id, 0))
                                    if pose:
                                        pose.add(asset, session.data["assets"][-1]["preview_sha256"])
                                    rating = None
                                    if request.reuse_cache:
                                        rating = cached_rating(cache.get("assessment", assessment_key(task, plan, asset)),
                                                               plan["criteria"], request.search_profile, request.verify_sources)
                                    if rating:
                                        record([asset], {c.id: rating}, reused=True)
                                    else:
                                        pending.append(asset)
                                assess_groups(pending, client, jobs, session, request, plan,
                                              {**reference_args, **profile_args}, metrics, record,
                                              (lambda _: None) if early else progress)
                            if early:
                                break
                            if improve:
                                metrics["quality_extra_examined"] += metrics["newly_examined"] - before
                                extra = True

                    def flush_and_report():
                        batches.flush()
                        report_activity()

                    def try_early_review(*, cooling=False):
                        # The peer, if present, only fetches the next web response.
                        # This thread exclusively owns files, cache, source and session state.
                        parallel = jobs.active is not None
                        if cooling:
                            # Only already screened, downloaded originals. No new web calls or
                            # speculative thumbnail batches while image search is cooling down.
                            if request.verify_sources or request.search_schedule != "pipeline":
                                return
                        elif not parallel and (self.on_preview is None or jobs.peer is not None):
                            return
                        if (parallel and request.verify_sources
                                and metrics.get("web_429_state") in ("limited", "recovering")):
                            return
                        if len(pool) >= request.discovery_limit or len(rounds) >= request.search_rounds:
                            return
                        if enough() or (parallel and jobs.active.done() and metrics["early_batches"]):
                            return
                        if (parallel and not jobs.active.done() and batches.pending
                                and flush_early(request, metrics, len(screening), len(batches.pending),
                                                sum(key not in processed for key in full_images),
                                                sum(key not in processed and screening.get(key, {}).get("decision") == "keep"
                                                    for key in full_images))):
                            flush_and_report()
                            metrics["early_flushes"] += 1
                            jobs.check_peer()
                            if jobs.active.done() and metrics["early_batches"]:
                                return
                        slots = early_slots(request, metrics, len(screening), parallel or cooling)
                        if slots < 2:
                            return
                        ready = [c for c in pool.values() if c.id not in processed and c.id in full_images
                                 and screening.get(c.id, {}).get("decision") == "keep"
                                 and (not request.high_quality_only or high_resolution(
                                     full_images[c.id].width, full_images[c.id].height))]
                        if len(ready) < 2 or (cooling and (slots < 3 or len(ready) < 3)):
                            return
                        ready.sort(key=lambda c: -screening[c.id]["priority"])
                        jobs.check_peer()
                        before = metrics["newly_examined"]
                        try:
                            # At most one assessment call. No nested model pair.
                            review_candidates(ready, early=slots)
                        except (TimeoutError, InvalidModelResponse) as exc:
                            raise EarlyReviewFailed(str(exc)) from exc
                        if cooling:
                            metrics["web_429_examined"] += metrics["newly_examined"] - before
                        metrics["early_preview_examined"] += metrics["newly_examined"] - before
                        metrics["early_batches"] += 1
                        metrics["last_early_screened"] = len(screening)

                    def screen_candidates(candidates, *, final=False, hold=False):
                        for index, c in enumerate(candidates):
                            check_cancel(cancel)
                            jobs.check_peer()
                            if c.id in processed:
                                continue
                            try:
                                checksum = None
                                asset, future = previews.take(c)
                                if asset:
                                    metrics["cached_previews"] += 1
                                else:
                                    metrics["preview_downloads"] += 1
                                    asset, full = future.result() if future else previews.load(c)
                                    check_cancel(cancel)
                                    checksum = cache.store_asset(preview_kind, asset)
                                    if full:
                                        # Never decide on a thumbnail or URL alone.
                                        if photo_history.encoded and file_digest(full.path) in photo_history.encoded:
                                            skip_previous(c.id)
                                            continue
                                        full_images[c.id] = full
                                        cache.store_asset(full_kind, full)
                                # When screening downloaded candidate.image_url itself (not a separate
                                # thumbnail), its pixels already proved whether it can pass HD mode.
                                if (request.high_quality_only and asset.original_size
                                        and not high_resolution(*asset.original_size)):
                                    low_resolution_ids.add(c.id)
                                    result.low_resolution_rejected = len(low_resolution_ids)
                                    metrics["skipped_low_res_before_screen"] += 1
                                    reject(c, LowResolution(*asset.original_size))
                                    continue
                                # Identical thumbnails can lead to originals of different sizes.
                                # Verified search also needs alternate sources
                                # if the first page turns out to be inaccessible.
                                if not (request.high_quality_only or request.enhanced_dedup or request.verify_sources) and not preview_unique.add(asset.path):
                                    processed.add(c.id)
                                    result.duplicates += 1
                                    continue
                                screen_key = key_for([task, plan["criteria"], c.is_museum_art,
                                                      checksum or file_hash(asset.preview)])
                                batches.queue(asset, screen_key)
                            except Cancelled:
                                raise
                            except GeneratedImage as exc:
                                reject(c, exc)
                            except SourceBlocked as exc:
                                errors.append(str(exc))
                            except (OSError, ValueError, RuntimeError) as exc:
                                errors.append(f"Мініатюра недоступна: {c.title[:80]} ({str(exc)[:100]})")
                            # Keep model failures outside the per-image handler:
                            # a download timeout skips only its candidate, while
                            # a model timeout must preserve the pending review.
                            if not hold and len(batches.pending) >= PREVIEW_BATCH_SIZE:
                                following = candidates[index+1:index+1+PREVIEW_BATCH_SIZE]
                                previews.prefetch(following, processed)
                                if (final and jobs.peer is not None and following
                                        and index + 1 + len(following) == len(candidates)):
                                    batches.last_pair(lambda: screen_candidates(following, hold=True))
                                    report_activity()
                                    return
                                flush_and_report()
                        if candidates and not hold:
                            report_activity()
                            if not final:
                                try_early_review()

                    # До третини вибірки — з попереднього пошуку; лишається місце для нових фото.
                    for row in cached_candidates:
                        check_cancel(cancel)
                        if len(pool) >= min(60, request.discovery_limit // 3):
                            break
                        try:
                            if not isinstance(row, dict):
                                continue
                            c = candidate_from(row, network, verify_sources=request.verify_sources)
                            if row.get("provider") in PROVIDERS:
                                if row["provider"] in MUSEUM_ART + MUSEUM_PHOTOS:
                                    if not request.allows_museum(row["provider"]):
                                        continue
                                elif row["provider"] != "pexafy" and not request.public_photo_search:
                                    continue
                                c = with_catalogue_credit(c, row, row["provider"])
                                c.search_query = str(row.get("search_query", ""))[:240]
                            if request.verify_sources:
                                source_pages.remember(c, row.get("alternate_pages"))
                            if c.id not in pool and c.id not in processed:
                                # Keep the limited cache slice for unseen alternatives.
                                # The filename is trusted only after cache.asset
                                # validates the original bytes and source context.
                                if photo_history.encoded:
                                    meta = cache.get(full_kind, key_for([c.image_url, c.thumbnail_url]))
                                    if (isinstance(meta, dict) and isinstance(meta.get("file"), str)
                                            and meta["file"] in photo_history.encoded
                                            and (saved := cache.asset(full_kind, c)) is not None
                                            and saved.path.stem in photo_history.encoded):
                                        skip_previous(c.id)
                                        continue
                                pool[c.id] = c
                                metrics["cached_candidates"] += 1
                        except (ValueError, TypeError, KeyError, SourceBlocked):
                            continue
                    save_history()
                    for c in list(pool.values()):
                        check_cancel(cancel)
                        restore_rating(c)

                    def collect_candidates():
                        if request.public_photo_search or request.pexafy_mode != "off" or request.museum_photos or request.museum_art:
                            extra, warnings = discover_public_photos(request, plan, pool, network, status)
                            errors.extend(warnings)
                            pool.update({c.id: c for c in extra})
                            fresh_page = [asdict(c) for c in extra if c.provider == "pexafy"]
                            if fresh_page:
                                cache.put("pexafy", task, fresh_page)
                            if extra:
                                save_history()
                        def commit(number, found, report):
                            report["round"] = number
                            queries.extend(report["queries"])
                            pool.update({c.id: c for c in found})
                            report_activity()
                            for candidate_id, pages in report.get("alternate_pages", {}).items():
                                source_pages.remember(pool[candidate_id], pages)
                            origin_round.update({c.id: number for c in found})
                            rounds.append({"round": number, "queries": report["queries"], "new_candidates": len(found),
                                           "pool_total": len(pool), "examined": 0, "strategy": report["strategy"]})
                            if report["limitation"]:
                                errors.append(report["limitation"])
                            save_history()

                        collect_rounds(client, request, plan, pool, queries, evaluations, network, jobs, metrics,
                            discover=discover_wide, screen_candidates=screen_candidates, flush_previews=flush_and_report,
                            commit=commit, progress=progress,
                            quality_ready=lambda: strong_selection(request, plan, accepted, signatures),
                            warnings=errors, during_pause=lambda: try_early_review(cooling=True))

                    enough = lambda: sum(a.is_close for a in accepted) >= request.count
                    if enough():
                        stop = "enough_cached_close_matches"
                    else:
                        jobs = tasks.enter_context(ModelPair(client, cancel, status, request.execution_mode))
                        batches = ThumbnailBatches(client, request, plan, jobs, cache, metrics, screening)
                        metrics["search_schedule"] = jobs.mode
                        collecting = monotonic()
                        try:
                            with _PreviewQueue(self.preview_loader, directory, network, cache, preview_kind) as previews:
                                collect_candidates()
                        except EarlyReviewFailed as exc:
                            raise exc.__cause__
                        except (InvalidModelResponse, TimeoutError) as exc:
                            check_cancel(cancel)
                            if not screening and not accepted:
                                raise
                            result.partial_search = True
                            warning = translate("Пошук неповний. Використовую лише успішно перевірені мініатюри. Причина: {reason}",
                                                reason=translate(str(exc)))
                            errors.insert(0, warning)
                            status(warning)
                        metrics["collection_seconds"] = round(monotonic() - collecting, 3)
                        ordered = shortlist(pool, processed, screening)
                        review_candidates(ordered)
                        metrics["strong_selection"] = strong_selection(request, plan, accepted, signatures)
                        stop = ("enough_close_matches" if enough() else "detail_limit" if metrics["newly_examined"] >= request.detail_limit
                                else "quality_plateau" if metrics["deferred_uncertain"] else "shortlist_exhausted")
                    save_history()
                except Cancelled:
                    result.cancelled, stop = True, "cancelled"
                except Exception as exc:
                    result.error, stop = str(exc), "error"
                finally:
                    if pose:
                        comparison = pose.snapshot(screening)
                    if task and plan:
                        # Збереження відбувається і після тайм-ауту, без нових хмарних викликів.
                        try:
                            save_history()
                        except (NameError, UnboundLocalError):
                            pass
                metrics["seconds_before_export"] = round(monotonic() - started, 3)
                metrics["previously_shown"] = result.previously_shown
                metrics["find_more"] = request.continuation is not None
                result.discovered, result.screened = len(pool), len(screening)
                result.reused_assessments = metrics["reused_assessments"]
                result.warnings = list(dict.fromkeys(errors))[:50]
                if cache.warning:
                    result.warnings.append(cache.warning)
                if not accepted:
                    result.warnings.append("Серед перевірених зображень немає достатніх збігів.")
                elif request.selection_mode != "precise" and not any(a.is_close for a in accepted):
                    result.warnings.append("Збережено часткові альтернативи; близьких збігів не знайдено.")
                result.usage = ledger.snapshot()
                if ledger.write_error:
                    result.warnings.append(ledger.write_error)
                result.access_links = list(network.access_links)
                if plan:
                    for r in rounds:
                        r["examined"] = sum(e["round"] == r["round"] for e in evaluations)
                        r["screened"] = sum(origin_round.get(i) == r["round"] for i in screening)
                    stats = {"search_mode": "codex_wide_agent", "stop_reason": stop, "examined": result.examined,
                        "enhanced_duplicate_ids": sorted(selection.removed_ids), "low_resolution_ids": sorted(low_resolution_ids),
                        "verify_sources": request.verify_sources,
                        "retrieved_unique": len(pool), "screened": len(screening), "screening": [screening[k] for k in pool if k in screening],
                        "screen_rejected": sum(s["decision"] == "reject" for s in screening.values()),
                        "metrics": metrics, "evaluations": evaluations, "precheck_rejections": precheck,
                        "retrieval": network.search_trace, "source_verification": network.source_trace,
                        "rounds": rounds, "candidates": [asdict(c) for c in pool.values()],
                        "duplicates": result.duplicates, "rejected": result.rejected, "cancelled": result.cancelled,
                        "partial_search": result.partial_search,
                        "error": result.error, "warnings": result.warnings, "access_links": result.access_links,
                        "usage": result.usage, "blocked_hosts": network.access.blocked,
                        "download_attempts": metrics["preview_downloads"] + metrics["full_download_attempts"]}
                    if comparison:
                        stats["pose_comparison"] = comparison
                    if session:
                        stats["review_session"] = session.descriptor()
                        result.pending_review = session.pending_count
                    status(translate("Зберігаю референси та звіт про пошук…"))
                    result.assets = list(accepted)
                    try:
                        if session:
                            session.finish(stats, result.usage)
                        result.folder, result.assets = export_results(request, accepted, plan, stats,
                            **({"history": photo_history} if request.tracks_photos else {}))
                        describe_comparison(result, stats)
                        result.usage_path = result.folder / "usage.json"
                        if session:
                            session.finish(stats, result.usage, result.folder)
                    except OSError as exc:
                        result.error = "\n".join(filter(None, (result.error, str(exc))))
                        if isinstance(exc, IncompleteExport):
                            result.folder, result.assets = exc.folder, exc.assets
                            result.usage_path = result.folder / "usage.json"
                    selection_summary(request, result, stats)
                    if session:
                        result.export_pending = session.export_pending
                        result.retry_path = session.path if result.pending_review or result.export_pending else None
                # Only exported winners count as seen. An eligible runner-up
                # is still available for the next collection, including from cache.
                if result.folder and (result.assets or request.continuation):
                    additions = tuple(signatures[a.candidate.id] for a in result.assets)
                    result.continuation = SearchContinuation(earlier.signatures + additions,
                                                             tuple(dict.fromkeys(queries))[-32:])
                progress(100)
        finally:
            cleanup_result(result,
                ("звільнити блокування сесії", (lambda: lock.__exit__(None, None, None)) if lock else None),
                ("закрити кеш", cache.close),
                ("завершити фоновий браузер", capture.close),
                ("завершити мережевий процес", network.close))
        result.elapsed_seconds = round(monotonic() - started, 3)
        result.first_result_seconds = metrics.get("first_result_seconds")
        return result
