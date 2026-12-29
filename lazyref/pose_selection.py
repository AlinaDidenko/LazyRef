"""Conservative, guide-aware selection of already eligible Hybrid photos.

Nothing in this module participates in discovery, early stopping or assessment.
Text checks stay authoritative. A disagreement changes only the exported order.
"""

import re

from .pose_scope import AUTO, focus_for

# Match an explicit relationship in the current label. An old keyword, an
# ignored preference or the mere presence of a person in the guide does not
# activate ranking by leg position.
_CROSSED = re.compile(
    r"\b(?:legs? (?:are )?crossed|crossed legs?|cross legged|"
    r"(?:leg|knee) (?:on|over|across) (?:the )?(?:other )?(?:leg|knee)|"
    r"(?:one )?leg (?:crossed )?over the other|"
    r"ног[аи] (?:на|поверх) ног[уи]|коліно (?:на|поверх) колін[іао]|"
    r"(?:схрещен\w*|перехрещен\w*) ног\w*|ног\w* (?:схрещен\w*|перехрещен\w*)|"
    r"ног\w* (?:закин\w*|перекин\w*) на (?:іншу )?ног\w*)\b")
_OTHER = re.compile(
    r"\b(?:not|no|without|uncrossed|ankles?|shins?|lotus|figure (?:four|4)|"
    r"не|без|щиколот\w*|кісточ\w*|гоміл\w*|лотос\w*|по турецьки)\b")
_GROUP = re.compile(r"\b(?:couple|group|two people|several|пара|двоє|група|кілька людей)\b")


def comparison_criterion(request, plan):
    if (request.search_strategy != "wide" or request.search_schedule != "pipeline"
            or request.search_profile != "custom" or request.reference_mode != "visual"
            or not request.reference_image):
        return None
    target = None
    for criterion in plan.get("criteria", []):
        if criterion.get("priority") != "required":
            continue
        label = " ".join(re.findall(r"\w+", criterion["label"].casefold()))
        if criterion.get("kind") == "subject" and _GROUP.search(label):
            return None
        if criterion.get("kind") in ("pose", "detail") and _CROSSED.search(label):
            if _OTHER.search(label):
                return None
            target = criterion["id"]
    return target


VERSION = 1  # Retain saved local comparisons from the previous release.
POSE_VERSION = 2


def _percent(n):
    return type(n) is int and 0 <= n <= 100


def _valid_signal(item):
    if (not isinstance(item, dict) or item.get("gap") not in ("near", "wide", "unknown", "group")
            or not _percent(item.get("keep"))):
        return False
    body = item.get("pose")
    if item["gap"] == "group":
        return body is None
    return body is None or (isinstance(body, dict)
        and _percent(body.get("similarity")) and _percent(body.get("support"))
        and type(body.get("mirrored")) is bool)


def valid_comparison(data, criterion, focus=None):
    if (not criterion or not isinstance(data, dict) or data.get("criterion") != criterion
            or data.get("status") != "ready" or not isinstance(data.get("items"), dict)
            or not all(_valid_signal(s) for s in data["items"].values())):
        return False
    if data.get("version") == VERSION:
        return criterion != AUTO and data.get("guide_gap") == "near"
    if (data.get("version") != POSE_VERSION or not focus or data.get("focus") != focus.key
            or data.get("guide_gap") not in ("near", "wide", "unknown")
            or not isinstance(data.get("parts"), list)
            or any(p not in focus.parts for p in data["parts"])):
        return False
    if not focus.mirror and any((v.get("pose") or {}).get("mirrored") for v in data["items"].values()):
        return False
    return bool(data["parts"]) or (criterion != AUTO and data["guide_gap"] == "near")


def _alternative(asset, signal, criterion):
    if signal["gap"] in ("wide", "group"):
        return False
    rating = asset.assessment
    if not any(c["id"] == criterion and c.get("status") == "met" for c in rating.required_checks):
        return False
    # Inconclusive geometry is never evidence for promoting a partial.
    # An otherwise fully confirmed, strongly screened close match can still
    # replace a clear conflict even if its own knees are partly occluded.
    if asset.is_close:
        return signal["gap"] == "near" or (rating.score >= 80 and signal["keep"] >= 90)
    missing = [c for c in rating.required_checks if c.get("status") != "met"]
    return (signal["gap"] == "near" and signal["keep"] >= 90 and rating.score >= 70
            and rating.coverage >= .80 and len(missing) == 1
            and missing[0].get("kind") in ("pose", "detail")
            and missing[0].get("status") == "uncertain")


def _same_grade(a, b):
    # The general comparison is a tie-breaker, not a way around an unmet
    # requirement. A partial can only replace a similarly uncertain partial.
    if a.is_close != b.is_close:
        return False
    if a.is_close:
        return True
    def unresolved(asset):
        return {(r["id"], r["status"]) for r in asset.assessment.required_checks
                if r.get("status") != "met"}
    unknown = unresolved(b)
    return (len(unknown) <= 1 and all(s == "uncertain" for _, s in unknown)
            and unresolved(a) == unknown)


def _better_pose(old, new, signals, focus):
    """Allow only substantial, well-observed improvements within a grade."""
    a, b = old.assessment, new.assessment
    if b.score < a.score - (3 if focus.mandatory else 2) or not _same_grade(old, new):
        return False
    x = signals[old.candidate.id].get("pose")
    y = signals[new.candidate.id].get("pose")
    if not x or not y or min(x["support"], y["support"]) < 62:
        return False
    if y["support"] < x["support"] - 22:
        return False
    # Similar geometry can be misleading on a crop. Preserve a higher visual
    # grade unless the scores are adjacent and the same joints can be seen.
    # Only an exceptionally well-observed pose may override a larger gap.
    high_confidence = y["similarity"] >= 94 and min(x["support"], y["support"]) >= 88
    if b.score < a.score and not high_confidence:
        if b.score < a.score - 1 or y["support"] < x["support"] - 5:
            return False
    advantage = y["similarity"] - x["similarity"]
    conflict = x["similarity"] <= 65 and y["similarity"] >= 79 and advantage >= 18
    tied = (x["similarity"] <= 73 and y["similarity"] >= 83 and advantage >= 14
            and b.score >= a.score-2)
    if b.preference_coverage < a.preference_coverage:
        return focus.mandatory and conflict and advantage >= 25 and b.score >= a.score-2
    # A single arm can be the only large difference in a full-body pose.
    # Require excellent coverage of both views for such a subtle distinction.
    close = high_confidence and advantage >= 15
    return conflict or tied or close


def refine_selection(request, plan, ranked, stats):
    """Stable partition only. Keep the original ranking as the export fallback."""
    stats.pop("pose_changes", None)
    comparison = stats.get("pose_comparison")
    if len(ranked) <= request.count or not comparison:
        return ranked
    focus = focus_for(request, plan)
    if not focus:
        return ranked
    criterion = comparison_criterion(request, plan) or AUTO
    if not valid_comparison(comparison, criterion, focus):
        return ranked
    signals = comparison["items"]
    keys = [a.candidate.id for a in ranked]
    if len(keys) != len(set(keys)) or not signals.keys() >= set(keys):
        return ranked  # Never penalize a photo because its check was slow.
    top = set(keys[:request.count])
    changes = []
    specific = criterion != AUTO and comparison["guide_gap"] == "near"
    if specific:
        conflicts = [a.candidate.id for a in ranked[:request.count]
                     if a.is_close and signals[a.candidate.id]["gap"] == "wide"]
        backups = [a.candidate.id for a in ranked[request.count:]
                   if _alternative(a, signals[a.candidate.id], criterion)]
        for old, new in zip(reversed(conflicts), backups):
            top.remove(old)
            top.add(new)
            changes.append({"out": old, "in": new, "criterion": criterion,
                            "reason": "knee_separation", "incoming_gap": signals[new]["gap"]})

    if comparison["version"] == POSE_VERSION and comparison["parts"]:
        # Compare only original winners to original runners-up. Never overturn
        # a specific joint correction or use a displaced photo as a replacement.
        def score(asset):
            p = signals[asset.candidate.id].get("pose") or {}
            return p.get("similarity", 0)

        winners = [a for a in reversed(ranked[:request.count])
                   if a.candidate.id in top and signals[a.candidate.id].get("pose")]
        reserves = [a for a in ranked[request.count:]
                    if a.candidate.id not in top and signals[a.candidate.id].get("pose")
                    and not (specific and signals[a.candidate.id]["gap"] == "wide")]
        reserves.sort(key=score, reverse=True)
        for out in sorted(winners, key=score):
            better = next((a for a in reserves if _better_pose(out, a, signals, focus)), None)
            if better is None:
                continue
            old, new = out.candidate.id, better.candidate.id
            top.remove(old)
            top.add(new)
            reserves.remove(better)
            changes.append({"out": old, "in": new, "reason": "visible_pose",
                            "parts": comparison["parts"], "from": score(out), "to": score(better)})
    if not changes:
        return ranked
    stats["pose_changes"] = changes
    return sorted(ranked, key=lambda a: a.candidate.id not in top)
