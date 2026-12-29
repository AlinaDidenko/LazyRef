"""Decisions about work, never about whether to accept a photograph."""

from .exporter import ranked_results
from .images import DuplicateIndex
from .priorities import required


class EarlyReviewFailed(Exception):
    """Early detail failure must use the normal review-recovery path."""


def _early_budget(request, parallel):
    # At most a quarter of the total detail budget. Save eight slots for the
    # final pass even when few early candidates will ultimately qualify.
    budget = min(6 if parallel else 2, request.detail_limit // 4, request.detail_limit - 8)
    return min(3, budget) if request.verify_sources else budget


def flush_early(request, metrics, screened, pending, available, ready):
    """Use idle time inside a live discovery call, never add a discovery round."""
    if request.search_schedule == "classic":
        return (request.detail_limit >= 10 and not metrics["early_batches"]
                and screened < 8 and pending >= 8)
    if request.search_schedule != "pipeline" or request.search_rounds < 3 or available < 2:
        return False
    if _early_budget(request, True) - metrics["early_preview_examined"] < 2:
        return False
    if metrics.get("early_flushes", 0) >= 2:
        return False
    since = screened - metrics.get("last_early_screened", 0)
    # A full screening group is already available. Try its outputs first.
    return pending >= 5 and (since < 5 or ready < 2)


def early_slots(request, metrics, screened, parallel):
    """Spend only a small fraction of detail slots before seeing the full pool."""
    if request.execution_mode != "pipeline" or request.search_rounds < 3:
        return 0
    used = metrics["early_preview_examined"]
    budget = _early_budget(request, parallel)
    threshold = 8 if request.search_schedule == "classic" else 5
    if budget - used < 2 or screened < (threshold if parallel else 24):
        return 0
    if used and screened - metrics.get("last_early_screened", 0) < threshold:
        return 0
    return min(3, budget - used, request.detail_limit - metrics["newly_examined"])


def strong_selection(request, plan, accepted, signatures):
    """Early completion needs confirmed criteria AND genuinely distinct assets.

    Re-use descriptors measured on the full files. A separate conservative
    index treats different sizes of the same view as one for stopping purposes.
    """
    if len(accepted) < request.count:
        return False
    mandatory = {c["id"] for c in plan.get("criteria", ()) if required(c, request.search_profile)}
    if not mandatory:
        return False
    distinct = DuplicateIndex()
    sources = set()
    # Check the selection the user will actually see. A lower-ranked candidate
    # cannot justify stopping if it is displaced by a less certain favourite.
    for asset in ranked_results(request, accepted)[:request.count]:
        if not asset.is_close or asset.assessment.score < 88:
            continue
        evidence = {c["id"] for c in asset.assessment.required_checks if c.get("status") == "met"}
        if not mandatory.issubset(evidence):
            continue
        desc = signatures.get(asset.candidate.id)
        if desc is None or not distinct.add_description(desc)[1]:
            continue
        if asset.candidate.source:
            sources.add(asset.candidate.source.lower())
    return len(distinct.records) >= request.count and len(sources) >= min(2, request.count)


def defer_uncertain_tail(request, accepted, screening, evaluations, remaining):
    """Do not start a whole new detail wave for only low-priority guesses.

    These candidates retain their screening result. This never filters a
    'keep', a strong uncertain image, or a candidate for an incomplete set.
    """
    if (request.search_schedule != "pipeline" or not request.enhanced_dedup
            or request.count < 3 or len(accepted) < request.count
            or len(evaluations) < max(10, request.count * 2) or not remaining):
        return False
    if not all(screening[c.id]["decision"] == "uncertain" and screening[c.id]["priority"] < 70
               for c in remaining):
        return False
    # Let multiple uncertain previews prove themselves on the original first.
    if sum(screening.get(e["id"], {}).get("decision") == "uncertain" for e in evaluations) < 2:
        return False
    best = ranked_results(request, accepted)[:request.count]
    sources = {a.candidate.source.lower() for a in best if a.candidate.source}
    return (len(sources) >= 2 and sum(a.is_close for a in best) >= 2
            and all(a.assessment.required_checks and a.assessment.coverage >= .8 for a in best))


def shortlist(pool, processed, screening):
    """Keep the original uncertainty reserve within a priority-ordered shortlist."""
    groups = {"keep": [], "uncertain": []}
    for c in pool.values():
        label = screening.get(c.id, {}).get("decision")
        if c.id not in processed and label in groups:
            groups[label].append(c)
    for group in groups.values():
        group.sort(key=lambda c: -screening[c.id]["priority"])
    ordered = []
    while groups["keep"] or groups["uncertain"]:
        label = "uncertain" if groups["uncertain"] and (len(ordered) % 5 == 4 or not groups["keep"]) else "keep"
        ordered.append(groups[label].pop(0))
    return ordered
