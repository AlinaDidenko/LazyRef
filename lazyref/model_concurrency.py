"""Bounded model overlap. The pipeline thread owns downloads, cache and review state."""

from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from copy import copy
from contextvars import copy_context
from queue import Empty, SimpleQueue
from threading import Event, Lock
from time import monotonic

from .codex import InvalidModelResponse
from .models import check_cancel


class _CallStop:
    """Let a failed foreground stage stop its peer without cancelling the search."""

    def __init__(self, cancel):
        self.parent = cancel
        self.local = Event()

    def is_set(self):
        return self.local.is_set() or self.parent.is_set()

    def wait(self, timeout=None):
        deadline = None if timeout is None else monotonic() + timeout
        while not self.is_set():
            remaining = .1 if deadline is None else deadline - monotonic()
            if remaining <= 0:
                return False
            self.local.wait(min(.1, remaining))
        return True


class ModelPair:
    """One foreground client and at most one independent, cancellable CLI call.

    Custom clients remain sequential unless they supply fork_for_search().
    Neither a worker nor a future callback ever publishes assets or uses SQLite.
    """

    def __init__(self, client, cancel, status, mode):
        self.client, self.cancel, self.status = client, cancel, status
        factory = getattr(client, "fork_for_search", None)
        self.peer = factory() if mode != "sequential" and factory else None
        if self.peer is client:
            self.peer = None
        self.legacy_factory = (getattr(client, "spawn_sibling", None)
                               if not factory and mode == "pipeline" else None)
        self.executor = None
        self.mode = mode if self.peer is not None else "sequential"
        self.wait_changed = client.wait_changed
        self.waiting = set()
        self.lock = Lock()
        self.messages = SimpleQueue()
        self.active = None

    def _waiting(self, slot, slow):
        # The fast call's final False must not dismiss a slower call's warning.
        with self.lock:
            previous = bool(self.waiting)
            if slow:
                self.waiting.add(slot)
            else:
                self.waiting.discard(slot)
            if previous != bool(self.waiting):
                self.wait_changed(bool(self.waiting))

    def _open_worker(self):
        if self.peer is not None:
            self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="LazyRef model")
            self.peer.usage_ledger = self.client.usage_ledger
            if self.wait_changed:
                self.client.wait_changed = lambda value: self._waiting(0, value)
                self.peer.wait_changed = lambda value: self._waiting(1, value)

    def __enter__(self):
        self._open_worker()
        return self

    def start_legacy_peer(self, waiting):
        """Adapt older opt-in search clients. Avoid a worker for tiny batches."""
        if self.legacy_factory and self.executor is None and len(waiting) >= 4:
            sibling = self.legacy_factory()
            self.legacy_factory = None
            self.peer = copy(sibling) if sibling is self.client else sibling
            if self.peer is not None and self.peer is not self.client:
                self.mode = "pipeline"
                self._open_worker()
            else:
                self.peer = None

    def __exit__(self, *_):
        if self.executor is not None:
            self.executor.shutdown(wait=True, cancel_futures=True)
            self.client.wait_changed = self.wait_changed
            if self.wait_changed and self.waiting:
                self.wait_changed(False)

    @contextmanager
    def background(self, operation, *args):
        """Always join before returning control to review, export or cleanup."""
        check_cancel(self.cancel)
        stop = _CallStop(self.cancel)
        future = self.executor.submit(copy_context().run, operation, self.peer, stop, *args)
        self.active = future
        try:
            yield future
        finally:
            stop.local.set()
            future.cancel()
            wait([future])
            self.active = None
            self.publish_status()

    def check_peer(self):
        if self.active is None:
            return
        self.publish_status()
        if self.active.done():
            problem = self.active.exception()
            # A bad discovery answer can still use the previous round's tail.
            # An operational failure (account, transport) must stop new calls.
            if problem and not isinstance(problem, (InvalidModelResponse, TimeoutError)):
                self.active.result()

    def publish_status(self):
        while True:
            try:
                message = self.messages.get_nowait()
            except Empty:
                return
            self.status(message)

    def result(self, future):
        # Propagate the original exception, including a CLI TimeoutError.
        while not future.done():
            wait([future], timeout=.15)
            self.publish_status()
            check_cancel(self.cancel)
        self.publish_status()
        check_cancel(self.cancel)
        return future.result()
