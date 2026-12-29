"""Compare poses as visible relationships, independent of subject size and location.

Build one small dictionary of features per view. A feature is a directed
segment, relative reach, distance between two joints or amount of flexion.
No pose classes or training set are involved. A missing joint provides no
evidence; enough of the reference has to be observable for a decision.
"""

from dataclasses import dataclass
from math import hypot

from .pose_landmarks import MIRROR


@dataclass(frozen=True)
class Signature:
    features: dict
    weight: float
    parts: tuple


def _delta(a, b):
    return b[0]-a[0], b[1]-a[1]


def _middle(a, b):
    if a is not None and b is not None:
        return (a[0]+b[0])/2, (a[1]+b[1])/2
    return a if b is None else b


def mirror(points):
    return tuple((-points[i][0], points[i][1]) if points[i] is not None else None
                 for i in MIRROR)


def signature(points, parts):
    """Use only the requested parts. The torso provides scale when visible."""
    if not isinstance(points, (tuple, list)) or len(points) != len(MIRROR):
        return None
    neck = _middle(points[3], points[4])
    pelvis = _middle(points[9], points[10])
    length = hypot(*_delta(neck, pelvis)) if neck and pelvis else 0
    width = hypot(*_delta(points[3], points[4])) if points[3] and points[4] else 0
    size = max(length, width * .95)
    if size < 12:
        # Profile crops may show a reliable chain with overlapping shoulders.
        spans = [hypot(*_delta(points[i], points[i+2])) for i in range(3, 13)
                 if i not in (7, 8) and points[i] and points[i+2]]
        if len(spans) < 2 or max(spans) < 16:
            return None
        size = max(spans)
    scaled = length >= width * .6 and length >= 12
    features = {}

    def bone(part, name, a, b, weight):
        if not a or not b:
            return
        dx, dy = _delta(a, b)
        d = hypot(dx, dy)
        if d < max(3, size*.09):
            return  # foreshortened segment has unreliable direction
        features[part, name] = (weight, dx/d, dy/d, min(d/size, 2.) if scaled else None)

    def distance(part, name, a, b, weight):
        if scaled and a and b:
            d = min(1.6, hypot(*_delta(a, b))/size)
            features[part, name] = (weight, d, None, None)

    def bend(part, name, a, b, c):
        if not (a and b and c):
            return
        x, y = _delta(a, b)
        u, v = _delta(b, c)
        first, second = hypot(x, y), hypot(u, v)
        if min(first, second) >= max(4, size*.12):
            cosine = (x*u + y*v) / (first*second)
            features[part, name] = (.72, (cosine+1)/2, None, None)

    if "torso" in parts:
        bone("torso", "axis", neck, pelvis, 3.2)
        bone("torso", "shoulders", points[4], points[3], .68)
        bone("torso", "hips", points[10], points[9], .54)
    if "head" in parts:
        bone("head", "inclination", neck, points[0], 1.15)
        bone("head", "profile", _middle(points[1], points[2]), points[0], .65)
        # Use the eye line when the ears are hidden, without face analysis.
        axis = (points[2], points[1]) if points[2] and points[1] else (points[16], points[15])
        bone("head", "tilt", *axis, .45)
    for part, start in (("arms", 3), ("legs", 9)):
        if part not in parts:
            continue
        for i in (0, 1):
            a, b, c = (points[start+i+j] for j in (0, 2, 4))
            bone(part, ("upper", i), a, b, .95)
            bone(part, ("lower", i), b, c, 1.12)
            bone(part, ("reach", i), a, c, 1.16)
            bend(part, ("bend", i), a, b, c)
            if part == "arms":
                distance(part, ("face", i), points[0], c, .52)
                distance(part, ("hip", i), points[9+i], c, .36)
        distance(part, "inner", points[start+2], points[start+3], .77)
        distance(part, "ends", points[start+4], points[start+5], .66)

    groups = tuple(p for p in parts if any(k[0] == p for k in features))
    total = sum(v[0] for v in features.values())
    if ("arms" in parts or "legs" in parts) and not any(g in groups for g in ("arms", "legs")):
        return None
    if total < 2 or len(features) < 3:
        return None
    return Signature(features, total, groups)


def _cost(a, b):
    if a[2] is None:  # distance or flexion
        return min(1., abs(a[1]-b[1]))
    angle = hypot(a[1]-b[1], a[2]-b[2]) / 2
    if a[3] is None or b[3] is None:
        return angle
    return .70*angle + .30*min(1., abs(a[3]-b[3]))


def _compare(reference, other):
    if not other:
        return None
    terms = [(a[0], _cost(a, other.features[k])) for k, a in reference.features.items()
             if k in other.features]
    weight = sum(w for w, _ in terms)
    if len(terms) < 3 or weight < 2:
        return None
    if weight < .45 * reference.weight:
        if len(reference.parts) != 1 or weight < .32 * reference.weight or len(terms) < 4:
            return None
    average = sum(w*d for w, d in terms) / weight
    # Retain evidence of one very different limb even in a full-body pose.
    rms = (sum(w*d*d for w, d in terms) / weight)**.5
    error = .55*average + .45*rms
    return error, weight / reference.weight


def compare(reference, candidate, allow_mirror):
    """Return coarse similarity, observed coverage and one global alignment."""
    if not reference or not isinstance(candidate, (tuple, list)):
        return None
    choices = []
    trials = [(False, candidate)]
    if allow_mirror:
        trials.append((True, mirror(candidate)))
        # A profile may hide which shoulder is nearer. Compare the opposite
        # anatomical assignment too, using a single transform for the photo.
        swapped = tuple(candidate[i] for i in MIRROR)
        trials.extend(((False, swapped), (True, mirror(swapped))))
    for mirrored, view in trials:
        result = _compare(reference, signature(view, reference.parts))
        if result is not None:
            loss, coverage = result
            choices.append((loss + .15*(1-coverage), -coverage, mirrored, loss))
    if not choices:
        return None
    _, neg_coverage, mirrored, loss = min(choices)
    return {"similarity": round(100*(1-loss)), "support": round(-neg_coverage*100),
            "mirrored": mirrored}
