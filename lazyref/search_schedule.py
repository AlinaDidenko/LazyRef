"""Scheduling for wide search. All selection and side effects stay on the owner thread."""

from time import monotonic

from .codex import InvalidModelResponse
from .i18n import translate
from .models import check_cancel
from .search_pacing import DiscoveryPacing
from .wide_agent import fetch_discovery, finish_discovery, prepare_discovery


_RECOVERABLE = (InvalidModelResponse, TimeoutError)
_DIRECTIONS = (
    "Use precise alternative terms for the required action, body support or object and viewpoint.",
    "Use different real-life or editorial photo contexts and natural synonyms. Try a local-language "
    "query if appropriate. Avoid generic pose synonyms that lose the requested interaction.",
)


def collect_rounds(client, request, plan, pool, queries, evaluations, network, jobs, metrics, *,
                   discover, screen_candidates, flush_previews, commit, progress, quality_ready, warnings,
                   during_pause=None):
    """Start the next image query while processing the preceding round's images.

    Slow pipelines may overlap one middle pair with independent query briefs.
    Both adaptive and manual pairs are merged by the owner in launch order.
    """
    cancel, status = jobs.cancel, jobs.status
    pair_allowed = jobs.mode == "paired"
    index = idle = 0
    elapsed = []
    waiting = list(pool.values())

    def announce(number):
        status(translate("Широкий пошук {round}/{total} · кандидатів {count}/{limit}",
                         round=number, total=request.search_rounds, count=len(pool),
                         limit=request.discovery_limit))

    pacing = DiscoveryPacing(metrics, cancel, status, clock=monotonic)

    def timed_fetch(model, stop, prepared, publish, ended):
        # The foreground may still be screening when a background call ends.
        # Each worker owns its own timestamp, read only after the join.
        try:
            return fetch_discovery(model, stop, prepared, publish)
        finally:
            ended.append(monotonic())

    while index < request.search_rounds and len(pool) < request.discovery_limit:
        if idle >= 2:
            # One remaining in-budget attempt with a different context after a dry spell.
            if (not pool or metrics["breadth_recovery"] or request.execution_mode != "pipeline"
                    or quality_ready() or metrics["rate_limit_retries"]):
                break
            metrics["breadth_recovery"] = 1
        check_cancel(cancel)
        jobs.start_legacy_peer(waiting)
        if (request.execution_mode == "pipeline" and metrics["early_batches"]
                and index >= max(3, (2 * request.search_rounds + 2) // 3) and quality_ready()):
            # Finish screening already returned candidates below, never discard an in-flight batch.
            metrics["adaptive_stop"] = True
            break
        pacing.begin()
        slots = request.discovery_limit - len(pool)
        limit = min(40, slots)
        # Keep the first and last rounds adaptive. Do not divide a scarce budget,
        # or launch a speculative call that a second empty round could eliminate.
        pair = (pair_allowed and index > 0 and not idle and slots >= 80
                and request.search_rounds - index >= 3 and pacing.allow_pair(0))
        # Legacy siblings may share a transport with the foreground. Modern
        # clients can safely keep reviewing photos during a single discovery.
        if jobs.mode == "sequential" or (pacing.guarded and not hasattr(client, "fork_for_search")):
            screen_candidates(waiting)
            waiting = []
        check_cancel(cancel)
        announce(index + 1)
        began = monotonic()
        if not waiting and not pair:
            try:
                found, report = discover(client, request, plan, pool, queries, evaluations,
                                         limit, network, cancel, status)
            except _RECOVERABLE as error:
                check_cancel(cancel)
                finished = monotonic()
                report = network.search_trace[-1] if network.search_trace else None
                if report is not None and report.get("status") == "running":
                    report.update(status="error", round=index + 1)
                else:
                    report = None
                if (pacing.observe(index + 1, report, error)
                        and pacing.pause(error, index + 1, request.search_rounds,
                                         finished, warnings, during_pause)):
                    index += 1
                    continue
                flush_previews()
                raise
            pacing.observe(index + 1, report)
            commit(index + 1, found, report)
            waiting = found
            index += 1
            idle = idle + 1 if not found else 0
        else:
            first = prepare_discovery(request, plan, pool, queries, evaluations, limit, network,
                                      direction=_DIRECTIONS[0] if pair else "")
            first[1]["round"] = index + 1
            tasks = [first]
            responses = [None]
            ends = [[]]
            overlapped = bool(waiting)
            if overlapped:
                metrics["overlapped_searches"] += 1
            # A screening error must not trigger a retry of the invalid batch.
            # Only a discovery failure can flush the previous valid tail.
            try:
                with jobs.background(timed_fetch, first, jobs.messages.put, ends[0]) as future:
                    screen_candidates(waiting)
                    waiting = []
                    check_cancel(cancel)
                    # Screening has released the foreground slot. Only share a
                    # snapshot if the previous rounds were slow and this web
                    # call probably still has at least 15 seconds of work left.
                    adaptive = (jobs.mode == "pipeline" and request.search_schedule == "pipeline"
                                and not idle and slots >= 80
                                and request.search_rounds - index >= 3 and len(elapsed) >= 2
                                and not metrics.get("adaptive_pair")
                                and min(elapsed[-2:]) >= 35 and not future.done()
                                and monotonic() - began + 15 < min(elapsed[-2:]) and not quality_ready()
                                and pacing.allow_pair(monotonic() - began))
                    if (pair or adaptive) and not future.done():
                        if adaptive:
                            metrics["adaptive_pair"] = True
                        announce(index + 2)
                        other = prepare_discovery(request, plan, pool, queries, evaluations, limit, network,
                                                  direction=_DIRECTIONS[1] if pair else "")
                        other[1]["round"] = index + 2
                        tasks.append(other)
                        metrics["paired_rounds"] += 2
                        try:
                            ends.append([])
                            responses.append(timed_fetch(client, cancel, other, status, ends[1]))
                        except _RECOVERABLE as error:
                            responses.append(error)
                    try:
                        responses[0] = jobs.result(future)
                    except _RECOVERABLE as error:
                        responses[0] = error
            except BaseException:
                for _, report in tasks:
                    report["status"] = "cancelled" if cancel.is_set() else "interrupted"
                raise
            failures = []
            for prepared, data, ended in zip(tasks, responses, ends, strict=True):
                check_cancel(cancel)
                index += 1
                try:
                    if isinstance(data, Exception):
                        raise data
                    found, report = finish_discovery(data, prepared, request, pool, limit, network, cancel)
                except _RECOVERABLE as error:
                    prepared[1]["status"] = "error"
                    limited = pacing.observe(index, prepared[1], error)
                    failures.append((error, limited, ended[0]))
                    continue
                if overlapped:
                    metrics["overlapped_discoveries"] += 1
                    overlapped = False
                pacing.observe(index, report)
                commit(index, found, report)
                waiting.extend(found)
                idle = idle + 1 if not found else 0
            if failures:
                # A concurrent rate limit never hides a different error.
                failure = next((e for e, limited, _ in failures if not limited), None)
                if failure is None:
                    failure = failures[-1][0]
                    if (len(pool) < request.discovery_limit and
                            pacing.pause(failure, index, request.search_rounds,
                                         max(end for _, _, end in failures), warnings, during_pause)):
                        continue
                screen_candidates(waiting)
                flush_previews()
                raise failure
            if pair and len(waiting) < max(12, 3 * request.count):
                pair_allowed = False
                metrics["pair_low_yield_fallback"] = 1
        pacing.end(True)
        if pacing.explicit_hold and index < request.search_rounds and len(pool) < request.discovery_limit:
            screen_candidates(waiting, final=True)
            flush_previews()
            raise InvalidModelResponse(translate(
                "Сервіс надіслав Retry-After. Завершую пошук із доступними фото."))
        elapsed.append(monotonic() - began)
        progress(10 + int(50 * index / request.search_rounds))
    screen_candidates(waiting, final=True)
    flush_previews()


def assess_groups(pending, client, jobs, session, request, plan, options, metrics, record, progress):
    """Review already shortlisted batches of three, preserving their exact order and budget."""
    cancel, status = jobs.cancel, jobs.status

    def assess(model, stop, batch):
        check_cancel(stop)
        return model.assess(request.search_description, batch, stop, criteria=plan["criteria"], **options)

    def publish(batch, ratings, context):
        record(batch, ratings, context=context)
        progress(65 + int(30 * metrics["newly_examined"] / request.detail_limit))

    batches = [pending[i:i+3] for i in range(0, len(pending), 3)]
    while batches:
        check_cancel(cancel)
        first = batches.pop(0)
        second = batches.pop(0) if jobs.peer is not None and batches else None
        status(translate("Детальний аналіз зображень · у групі {count} · нових оцінок {examined}/{limit}",
                         count=len(first) + len(second or []), examined=metrics["newly_examined"],
                         limit=request.detail_limit))
        context = session.context(request)
        if not second:
            publish(first, assess(client, cancel, first), context)
            continue
        # Both sets of files have already been saved to the review session. A
        # failed call leaves just its unassessed files available for retry.
        metrics["overlapped_assessments"] += 1
        with jobs.background(assess, second) as future:
            try:
                ratings = assess(client, cancel, first)
            except Exception:
                if not cancel.is_set() and future.done() and future.exception() is None:
                    publish(second, future.result(), context)
                raise
            publish(first, ratings, context)
            publish(second, jobs.result(future), context)
