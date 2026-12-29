"""Preserve thumbnail batch boundaries, cache identity and result order under overlap."""

from dataclasses import dataclass

from .codex import InvalidModelResponse
from .i18n import translate
from .models import check_cancel
from .wide_agent import screen


@dataclass
class _Batch:
    items: list
    representatives: list
    owners: dict


class ThumbnailBatches:
    def __init__(self, client, request, plan, jobs, cache, metrics, screening):
        self.client, self.request, self.plan = client, request, plan
        self.jobs, self.cache = jobs, cache
        self.metrics, self.screening = metrics, screening
        self.pending = []

    def queue(self, asset, key):
        decision = self.cache.get("screen", key)
        if (isinstance(decision, dict) and decision.get("decision") in ("keep", "uncertain", "reject")
                and type(decision.get("priority")) is int and 0 <= decision["priority"] <= 100):
            candidate_id = asset.candidate.id
            self.screening[candidate_id] = {**decision, "id": candidate_id}
            self.metrics["cached_screenings"] += 1
        else:
            self.pending.append((asset, key))

    def _take(self):
        check_cancel(self.jobs.cancel)
        self.jobs.check_peer()
        items, self.pending = self.pending, []
        representatives, owners = {}, {}
        # Identical thumbnails can still have different sources and originals.
        # Only the coarse decision can be shared.
        share = self.request.enhanced_dedup or self.request.verify_sources
        for asset, key in items:
            owner = representatives.setdefault(key if share else asset.candidate.id, asset)
            owners[asset.candidate.id] = owner.candidate.id
        self.jobs.status(translate("Швидкий відбір: {count} мініатюр · уже переглянуто {screened}",
                                   count=len(representatives), screened=len(self.screening)))
        return _Batch(items, list(representatives.values()), owners)

    def _screen(self, client, cancel, batch):
        return screen(client, self.request, self.plan, batch.representatives, cancel)

    def _publish(self, batch, decisions):
        self.metrics["newly_screened"] += len(batch.representatives)
        updates = {}
        for asset, key in batch.items:
            candidate_id = asset.candidate.id
            decision = {**decisions[batch.owners[candidate_id]], "id": candidate_id}
            self.screening[candidate_id] = decision
            updates[key] = decision
        self.cache.put_many("screen", updates.items())

    def flush(self):
        if self.pending:
            batch = self._take()
            self._publish(batch, self._screen(self.client, self.jobs.cancel, batch))

    def last_pair(self, load_tail):
        """Use the idle discovery slot for the final full batch and its tail."""
        first = self._take()
        with self.jobs.background(self._screen, first) as future:
            load_tail()
            # A matching key could now be a hit. Recheck only after committing
            # the earlier batch, just as a sequential search would.
            previous_keys = {key for _, key in first.items}
            if self.cache.db is not None and any(key in previous_keys for _, key in self.pending):
                self._publish(first, self.jobs.result(future))
                tail, self.pending = self.pending, []
                for asset, key in tail:
                    self.queue(asset, key)
                return
            if not self.pending or future.done():
                self._publish(first, self.jobs.result(future))
                return
            second = self._take()
            self.metrics["overlapped_screenings"] += 1
            try:
                tail_decisions = self._screen(self.client, self.jobs.cancel, second)
            except (TimeoutError, InvalidModelResponse):
                self._publish(first, self.jobs.result(future))
                raise
            try:
                decisions = self.jobs.result(future)
            except (TimeoutError, InvalidModelResponse):
                self._publish(second, tail_decisions)
                raise
            self._publish(first, decisions)
            self._publish(second, tail_decisions)
