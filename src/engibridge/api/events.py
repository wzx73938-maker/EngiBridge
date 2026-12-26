"""Thread-safe EventBus with progress throttling and WebSocket broadcast."""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from typing import Any


class EventBus:
    PROGRESS_THROTTLE_S = 0.1

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._last_progress_ts: dict[str, float] = {}
        self._last_batch_meta: dict[str, tuple[float, str, int]] = {}

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        with self._lock:
            self._loop = loop

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers.discard(q)

    def emit(self, event_type: str, payload: Any) -> None:
        now = time.time()
        if event_type == "job.progress" and isinstance(payload, dict):
            job_id = str(payload.get("id", ""))
            progress_val = float(payload.get("progress", 0.0))
            is_milestone = progress_val <= 0.06 or progress_val >= 0.95
            with self._lock:
                prev = self._last_progress_ts.get(job_id, 0.0)
                if not is_milestone and now - prev < self.PROGRESS_THROTTLE_S:
                    return
                self._last_progress_ts[job_id] = now
        elif event_type in {"job.succeeded", "job.failed", "job.cancelled"} and isinstance(
            payload, dict
        ):
            job_id = str(payload.get("id", ""))
            with self._lock:
                self._last_progress_ts.pop(job_id, None)
        elif event_type == "batch.updated" and isinstance(payload, dict):
            batch_id = str(payload.get("batch_id", ""))
            state = str(payload.get("state", ""))
            completed = int(payload.get("completed", 0))
            is_terminal = state in {"completed", "partial", "failed", "cancelled"}
            with self._lock:
                if is_terminal:
                    self._last_batch_meta.pop(batch_id, None)
                else:
                    prev_meta = self._last_batch_meta.get(batch_id)
                    if (
                        prev_meta is not None
                        and prev_meta[1] == state
                        and prev_meta[2] == completed
                        and now - prev_meta[0] < self.PROGRESS_THROTTLE_S
                    ):
                        return
                    self._last_batch_meta[batch_id] = (now, state, completed)

        envelope = {"type": event_type, "ts": now, "payload": payload}
        with self._lock:
            loop = self._loop
            subs = list(self._subscribers)

        if not subs:
            return
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(self._dispatch_on_loop, subs, envelope)
        else:
            self._dispatch_on_loop(subs, envelope)

    @staticmethod
    def _dispatch_on_loop(
        subs: list[asyncio.Queue[dict[str, Any]]],
        envelope: dict[str, Any],
    ) -> None:
        for q in subs:
            if q.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    q.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                q.put_nowait(envelope)
