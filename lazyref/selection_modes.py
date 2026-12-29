"""Two local views of the same assessed pool. No discovery, scoring or new inference."""

from .models import selection_limit
from .pose_scope import AUTO, focus_for
from .pose_selection import comparison_criterion, valid_comparison


def confirmed(asset):
    """Enforce all required checks, even for custom requests with optional poses."""
    if not asset.is_close:
        return False
    poses = [c for c in asset.assessment.criterion_checks
             if c.get("kind") == "pose" and c.get("priority") != "ignored"]
    # No pose criteria is legitimate, e.g. for an object or detail reference.
    return not poses or any(c.get("status") == "met" for c in poses)


def _conflicts(request, plan, stats):
    comparison = stats.get("pose_comparison")
    if not comparison:
        return set()
    focus = focus_for(request, plan)
    criterion = comparison_criterion(request, plan) or AUTO
    if not focus or not valid_comparison(comparison, criterion, focus):
        return set()
    specific = criterion != AUTO and comparison["guide_gap"] == "near"
    conflicts = set()
    for key, item in comparison["items"].items():
        pose = item.get("pose") or {}
        # A weak, missing or ambiguous landmark fit is not a negative vote.
        if (specific and item["gap"] == "wide" or
                focus.mandatory and comparison.get("parts") and pose.get("support", 0) >= 85
                and pose["similarity"] < 50):
            conflicts.add(key)
    return conflicts


def preview_selection(request, ranked):
    if request.selection_mode == "precise":
        ranked = [a for a in ranked if confirmed(a)]
    return ranked[:request.result_limit]


def select_photos(request, plan, ranked, stats):
    """Take only eligible, de-duplicated assets after the existing pose re-rank."""
    stats.pop("selection", None)
    if request.selection_mode == "standard":
        return ranked
    conflicts = _conflicts(request, plan, stats)
    strong = [a for a in ranked if confirmed(a) and a.candidate.id not in conflicts]
    precise = strong[:request.count]
    limit = selection_limit(request.count, "more")
    # Keep both views nested even when late pose signals promoted an alternative.
    precise_ids = {a.candidate.id for a in precise}
    more = ranked[:limit]
    if not precise_ids.issubset(a.candidate.id for a in more):
        remaining = (a for a in ranked if a.candidate.id not in precise_ids)
        extra = {a.candidate.id for _, a in zip(range(limit - len(precise)), remaining)}
        included = precise_ids | extra
        more = [a for a in ranked if a.candidate.id in included]
    stats["selection"] = {
        "mode": request.selection_mode, "target": request.count, "more_limit": limit,
        "precise": [a.candidate.id for a in precise], "more": [a.candidate.id for a in more],
        "conflicts": sorted(conflicts.intersection(a.candidate.id for a in ranked)),
    }
    # Retain acceptable replacements on a failed file copy, never fill a
    # precise result with a partial match.
    if request.selection_mode == "precise":
        return strong
    included = {a.candidate.id for a in more}
    return more + [a for a in ranked if a.candidate.id not in included]
