"""One optional CPU worker per search. The export path never waits for it."""

from concurrent.futures import ThreadPoolExecutor
from time import perf_counter

from . import pose_geometry, pose_landmarks, pose_similarity
from .pose_scope import AUTO, focus_for
from .pose_selection import VERSION, POSE_VERSION, comparison_criterion, valid_comparison


class PoseReview:
    """Compare review-owned previews to one guide. Keep landmarks in memory only."""

    @classmethod
    def start(cls, request, plan, session, history):
        if session is None or not (guide := session.data.get("guide")):
            return None
        focus = focus_for(request, plan)
        if focus:
            rule = comparison_criterion(request, plan) or AUTO
            return cls(rule, session.path.parent / guide["file"], guide["sha256"],
                       history.get("pose_comparison"), focus=focus)

    def __init__(self, criterion, path, digest, previous=None, *, focus=None):
        self.criterion, self.path, self.digest = criterion, path, digest
        self.focus = focus
        self.cached = {}
        self.jobs = {}
        self.pool = self.model = self.estimator = self.guide = None
        self.seconds = 0.0
        self.guide_points = None
        self.disabled = False
        self.gap = "unknown"
        self.parts = []
        self.version = POSE_VERSION if focus else VERSION
        if (valid_comparison(previous, criterion, focus)
                and previous["version"] == self.version and previous.get("guide_sha256") == digest):
            self.cached = previous["items"]
            self.gap = previous["guide_gap"]
            self.parts = previous.get("parts", [])
        try:
            self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="lazyref-pose")
            if not self.cached:
                self.guide = self.pool.submit(self._measure, path, guide=True)
        except Exception:
            self.disabled = True

    def _body(self, path):
        if not self.focus:
            return None
        if self.estimator is None:
            self.estimator = pose_landmarks.BodyEstimator()
        return self.estimator.measure(path)

    def _measure(self, path, *, guide=False):
        # Runs serially, never reads mutable search state or writes to the cache.
        # The guide is queued first. The caller only inspects completed futures.
        if not guide:
            if self.guide is None:
                reference_gap, reference = self.gap, None
            else:
                baseline = self._ready(self.guide)
                if not baseline:
                    return None
                reference_gap, reference = baseline
                if reference is None and reference_gap != "near":
                    return None
        started = perf_counter()
        try:
            gap = "unknown"
            if self.criterion != AUTO and (guide or reference_gap == "near"):
                if self.model is None:
                    self.model = pose_geometry.load_model()
                gap = pose_geometry.classify(self.model, path)
            body = None
            if self.focus and (guide or reference is not None):
                try:
                    body = self._body(path)
                except Exception:
                    if self.criterion == AUTO:
                        return None
            if body == "group":
                return ("unknown" if guide else "group"), None
            if guide:
                signature = pose_similarity.signature(body, self.focus.parts) if self.focus else None
                if signature:
                    self.guide_points = getattr(self.estimator, "overlay", None)
                return gap, signature
            pose = pose_similarity.compare(reference, body, self.focus.mirror) if reference else None
            return gap, pose
        except Exception:
            return None  # Missing runtime, damaged model or unreadable image.
        finally:
            self.seconds += perf_counter() - started

    @staticmethod
    def _ready(job):
        if job.done() and not job.cancelled() and job.exception() is None:
            return job.result()

    def watch_guide(self, notify):
        """Share only visible reference joints. Never wait for the detector."""
        if self.guide is None or notify is None:
            return

        def ready(future):
            if self.guide_points and self._ready(future):
                try:
                    notify("guide", self.guide_points)
                except Exception:
                    pass  # The receiving window may already be gone.

        self.guide.add_done_callback(ready)

    def add(self, asset, preview_sha256):
        if self.disabled or not asset.review_owned:
            return
        key = asset.candidate.id
        old = self.cached.get(key)
        if old and old.get("preview_sha256") == preview_sha256:
            self.jobs[key] = (preview_sha256, None)
        else:
            try:
                # A fully cached search does not import the runtime. Rebuild the
                # in-memory guide lazily when the first new preview arrives.
                if self.focus and self.guide is None:
                    self.guide = self.pool.submit(self._measure, self.path, guide=True)
                self.jobs[key] = (preview_sha256, self.pool.submit(self._measure, asset.preview))
            except Exception:
                self.disabled = True

    def snapshot(self, screening):
        data = {"version": self.version, "criterion": self.criterion, "guide_sha256": self.digest,
                "status": "unavailable", "items": {}}
        if self.focus:
            data["focus"] = self.focus.key
        if self.disabled:
            return data
        gap, parts = self.gap, self.parts
        if self.guide is not None:
            if not self.guide.done():
                return {**data, "status": "pending"}
            baseline = self._ready(self.guide)
            if baseline is None:
                return data
            gap, signature = baseline
            parts = list(signature.parts) if signature else []
            if not parts and gap != "near":
                return {**data, "status": "guide_inconclusive", "guide_gap": gap}
            if self.cached and (gap != self.gap or parts != self.parts):
                return data
        data.update(guide_gap=gap, parts=parts, status="ready", reused=0)
        for key, (digest, job) in self.jobs.items():
            priority = 0
            if job is None:
                old = self.cached[key]
                gap, pose, priority = old["gap"], old.get("pose"), old["keep"]
                data["reused"] += 1
            elif not job.done():
                data["status"] = "pending"
                continue
            elif (result := self._ready(job)) is None:
                data["status"] = "unavailable"
                continue
            else:
                gap, pose = result
            if key in screening:
                decision = screening[key]
                priority = decision["priority"] if decision.get("decision") == "keep" else 0
            item = {"preview_sha256": digest, "gap": gap, "keep": priority}
            if pose is not None:
                item["pose"] = pose
            data["items"][key] = item
        data["worker_seconds"] = round(self.seconds, 4)
        return data

    def close(self):
        if self.pool is not None:
            self.pool.shutdown(wait=False, cancel_futures=True)


def check_saved_comparison(stats, request, session):
    """Retry can reuse a finished comparison for the same verified review files."""
    data = stats.get("pose_comparison")
    if data is None:
        return
    plan = session.data["plan"]
    criterion = comparison_criterion(request, plan) or AUTO
    focus = focus_for(request, plan)
    guide = session.data.get("guide") or {}
    if (not focus or not valid_comparison(data, criterion, focus)
            or data.get("guide_sha256") != guide.get("sha256")
            or any(data["items"].get(row["candidate"]["id"], {}).get("preview_sha256")
                   != row["preview_sha256"] for row in session.data["assets"])):
        stats.pop("pose_comparison", None)


def describe_comparison(result, stats):
    """Report how many saved previews had usable evidence. No extra disk reads."""
    result.pose_changes = len(stats.get("pose_changes", []))
    data = stats.get("pose_comparison")
    if not data:
        return
    result.pose_status = data.get("status", "")
    if result.pose_status == "ready":
        specific = data.get("guide_gap") == "near"
        result.pose_compared = sum(
            bool(row.get("pose")) or (specific and row.get("gap") in ("near", "wide"))
            for row in data["items"].values())
