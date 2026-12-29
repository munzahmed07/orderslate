"""Spending guard for the public demo: strangers trigger model calls, so every call must be affordable.

``GuardedLLM`` sits in front of ``LLMClient`` for one message. If the shared allowance is used up,
or the model fails for any reason, it raises ``ModelUnavailable``; the demo then reruns the whole
message with the offline rules and says so on the page. It never shows a provider error to a visitor.

Counters live in memory, so they are per server process and reset when the host restarts it. They
slow abuse down; the hard stop is a Gemini key on the free tier with no billing attached.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any

from orderslate.llm import LLMClient, LLMError


class ModelUnavailable(RuntimeError):
    """Deliberately not an LLMError: the pipeline turns those into questions for the customer."""


class Window:
    """At most ``limit`` events per ``seconds``, per key."""

    def __init__(self, limit: int, seconds: float, max_keys: int = 5000) -> None:
        self.limit, self.seconds, self.max_keys = limit, seconds, max_keys
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def take(self, key: str = "", now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            if key not in self._hits and len(self._hits) >= self.max_keys:
                self._hits = {k: q for k, q in self._hits.items() if q and q[-1] > now - self.seconds}
                if len(self._hits) >= self.max_keys:
                    return False
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= now - self.seconds:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True


class CircuitBreaker:
    """After a failure, skip the model for a while so visitors don't each wait for a timeout."""

    def __init__(self, cooldown_s: float = 60.0) -> None:
        self.cooldown_s, self._open_until = cooldown_s, 0.0

    def trip(self) -> None:
        self._open_until = time.monotonic() + self.cooldown_s

    @property
    def open(self) -> bool:
        return time.monotonic() < self._open_until


class GuardedLLM:
    def __init__(self, inner: LLMClient, calls: Window | None = None, breaker: CircuitBreaker | None = None) -> None:
        self.inner, self.calls, self.breaker = inner, calls, breaker
        self.steps: list[dict[str, Any]] = []  # what the model (or the rules) returned, shown to the visitor

    def structured(self, task: str, *args: Any, **kwargs: Any):
        if self.calls and not self.calls.take():
            raise ModelUnavailable("daily allowance used")
        try:
            res = self.inner.structured(task, *args, **kwargs)
        except LLMError as exc:
            if self.breaker:
                self.breaker.trip()
            raise ModelUnavailable("model call failed") from exc
        self.steps.append({"task": task, "output": res.value.model_dump(exclude_none=True), "ms": res.latency_ms})
        return res
