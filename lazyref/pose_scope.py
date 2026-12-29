"""Select the visible anatomy that the approved search may compare.

The image, never a list of posture names, defines the target joint layout.
Labels can narrow the comparison or prevent mirroring. Keywords may be stale
after editing and are deliberately not consulted.
"""

from dataclasses import dataclass
import hashlib
import json
import re

from .priorities import required

PARTS = ("head", "torso", "arms", "legs")
AUTO = "auto_pose"
_GROUP = re.compile(r"\b(?:couple|group|two (?:people|persons|women|men|children|dancers)|several|"
                    r"пара|двоє|дві (?:жінки|людини|дівчини)|два чоловіки|група|кілька людей)\b")
_SIDE = re.compile(r"\b(?:left|right|leftward\w*|rightward\w*|ліво\w*|право\w*|"
                   r"(?:на|в|у)?лів(?:ий|ій|а|е|і|у|им|ою|ого|оруч|ому|о)|"
                   r"(?:на|в|у)?прав(?:ий|ій|а|е|і|у|им|ою|ого|оруч|ому|о)|"
                   r"вліво|вправо|зліва|справа|ліворуч|праворуч)\b")
_REGIONS = {
    "arms": re.compile(r"\b(?:arm\w*|hands?|elbows?|wrists?|forearms?|palms?|finger\w*|pointing|"
                       r"рук\w*|руц\w*|лікт\w*|лікоть|передпліч\w*|долон\w*|кист\w*|пальц\w*|палець|зап яст\w*)\b"),
    "legs": re.compile(r"\b(?:legs?|knees?|ankles?|feet|foot|shins?|thighs?|toes?|"
                       r"ног\w*|нозі|ніг|колін\w*|стоп\w*|щиколот\w*|гоміл\w*|стегн\w*|ступн\w*)\b"),
    "torso": re.compile(r"\b(?:torso|trunk|shoulders?|chest|lean\w*|"
                        r"тулуб\w*|плеч\w*|корпус\w*|спин\w*|нахил\w*)\b"),
    "head": re.compile(r"\b(?:head|neck|chin|голов\w*|ши[яїю]|підборід\w*)\b"),
}
_BODY = re.compile(r"\b(?:pose|posture|stance|position of the body|поз[аиуі]|постав\w*|положення тіла)\b")
_EXCLUDE = re.compile(r"\b(?:not|no|ignore|without|irrelevant|не|без|байдуже|ігнор\w*)\b")
_EXPRESSION = re.compile(r"\b(?:smil\w*|mouth|shout\w*|scream\w*|expression|eyes?|"
                         r"крич\w*|крик\w*|усмі\w*|посмі\w*|рот\w*|мімік\w*|очі)\b")


@dataclass(frozen=True)
class Focus:
    parts: tuple
    mirror: bool
    mandatory: bool
    key: str


def _text(row):
    return " ".join(re.findall(r"\w+", row.get("label", "").casefold()))


def _regions(row):
    label = _text(row)
    named = {k for k, pattern in _REGIONS.items() if pattern.search(label)}
    if "arms" in named:
        # A hand resting on the hip/chin doesn't specify the whole leg/head.
        if not re.search(r"\b(?:legs?|knees?|ног\w*|колін\w*)\b", label):
            named.discard("legs")
        if not re.search(r"\b(?:head|голов\w*)\b", label):
            named.discard("head")
    if row.get("kind") == "pose" or (row.get("kind") == "detail" and (named or _BODY.search(label))):
        if not named and _EXPRESSION.search(label):
            return set()
        return named or set(PARTS)
    return set()


def focus_for(request, plan):
    if (request.search_strategy != "wide" or request.search_schedule != "pipeline"
            or request.reference_mode not in ("pose", "visual") or not request.reference_image):
        return None
    active = [r for r in plan.get("criteria", []) if r.get("priority") != "ignored"]
    if any(_GROUP.search(_text(r)) for r in active if r.get("kind") == "subject"):
        return None
    hard, soft, excluded = set(), set(), set()
    for r in active:
        parts = _regions(r)
        if _EXCLUDE.search(_text(r)):
            excluded.update(parts)
        elif required(r, request.search_profile):
            hard.update(parts)
        else:
            soft.update(parts)
    # The approved plan drops ignored rows. Respect them even alongside a
    # broader "same pose" request. Don't infer intent from a discarded row.
    original = request.custom_criteria if request.search_profile == "custom" else None
    for r in original or plan.get("criteria", []):
        if r.get("priority") == "ignored":
            excluded.update(_regions(r))
    if (request.reference_mode == "pose" and request.search_profile != "custom"
            and not any(r.get("kind") == "pose" for r in active) and not hard and not soft):
        # The user selected an AI pose as a guide even if the planner supplied
        # only a subject/scene. Never resurrect ignored or negated anatomy.
        hard.update(PARTS)
    hard -= excluded
    soft -= excluded
    regions = tuple(k for k in PARTS if k in (hard or soft))
    if not regions:
        return None
    mirror = not any(_SIDE.search(_text(r)) for r in active)
    payload = (request.search_profile, request.reference_mode, regions, mirror, bool(hard),
               [(r.get("id"), r.get("kind"), r.get("priority"), _text(r)) for r in active])
    key = hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()
    return Focus(regions, mirror, bool(hard), key)
