from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable


class SlidingWindowLimiter:
    """In-memory per-key sliding-window limiter.

    ``check`` returns ``(allowed, retry_after_seconds)`` where the retry value
    is rounded up to whole seconds and is 0 when the request is allowed.
    Rejected requests are not recorded, so they never extend the window.
    """

    def __init__(
        self,
        limit: int,
        window_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.limit = max(1, int(limit))
        self.window_seconds = float(window_seconds)
        self._clock = clock
        self._events: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> tuple[bool, int]:
        with self._lock:
            now = self._clock()
            cutoff = now - self.window_seconds
            events = [stamp for stamp in self._events.get(key, []) if stamp > cutoff]
            if len(events) >= self.limit:
                self._events[key] = events
                retry = self.window_seconds - (now - events[0])
                return False, max(1, math.ceil(retry))
            events.append(now)
            self._events[key] = events
            return True, 0
