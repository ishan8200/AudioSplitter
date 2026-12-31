from __future__ import annotations

from app.ratelimit import SlidingWindowLimiter


class FakeClock:
    def __init__(self, start: float = 100.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_allows_up_to_limit_then_rejects_with_retry_after():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(limit=2, window_seconds=10, clock=clock)

    assert limiter.check("1.2.3.4") == (True, 0)
    clock.advance(1)
    assert limiter.check("1.2.3.4") == (True, 0)
    clock.advance(1)

    allowed, retry_after = limiter.check("1.2.3.4")
    assert allowed is False
    assert retry_after == 8


def test_allows_again_after_oldest_request_leaves_window():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(limit=1, window_seconds=5, clock=clock)

    assert limiter.check("key") == (True, 0)
    assert limiter.check("key")[0] is False

    clock.advance(5)
    assert limiter.check("key") == (True, 0)
    assert limiter.check("key")[0] is False


def test_retry_after_is_rounded_up_to_whole_seconds():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(limit=1, window_seconds=1.2, clock=clock)

    assert limiter.check("key") == (True, 0)
    clock.advance(0.1)
    allowed, retry_after = limiter.check("key")
    assert allowed is False
    assert retry_after == 2


def test_keys_are_independent_and_rejected_calls_do_not_extend_window():
    clock = FakeClock()
    limiter = SlidingWindowLimiter(limit=1, window_seconds=10, clock=clock)

    assert limiter.check("a") == (True, 0)
    assert limiter.check("b") == (True, 0)
    clock.advance(3)
    assert limiter.check("a") == (False, 7)
    assert limiter.check("a") == (False, 7)

    clock.advance(7)
    assert limiter.check("a") == (True, 0)
