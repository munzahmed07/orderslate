"""Spending guard for the public demo: strangers trigger model calls, so every call must be affordable.

``GuardedLLM`` sits in front of ``LLMClient`` for one message. If the shared allowance is used up,
or the model fails for any reason, it raises ``ModelUnavailable``; the demo then reruns the whole
message with the offline rules and says so on the page. It never shows a provider error to a visitor.

Counters live in memory, so they are per server process and reset when the host restarts it. They
slow abuse down; the hard stop is a Gemini key on the free tier with no billing attached.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import Any

from orderslate.budget import Budget
from orderslate.llm import LLMClient

log = logging.getLogger("uvicorn.error")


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
    """After repeated failures, skip the model for a while so visitors don't each wait for a timeout."""

    def __init__(self, threshold: int = 2, cooldown_s: float = 20.0) -> None:
        self.threshold, self.cooldown_s = threshold, cooldown_s
        self._failures, self._open_until = 0, 0.0

    def failed(self) -> None:
        self._failures += 1
        if self._failures >= self.threshold:
            self._failures, self._open_until = 0, time.monotonic() + self.cooldown_s

    def worked(self) -> None:
        self._failures = 0

    @property
    def open(self) -> bool:
        return time.monotonic() < self._open_until


RETRY_WAIT_S = 0.8
_POOL = ThreadPoolExecutor(max_workers=24)


class GuardedLLM:
    """Asks ``models[0]``. If it fails, or hasn't answered after ``hedge_s``, also asks the next one, and
    uses whichever answers first. Each model gets two tries. Free models are often busy for a moment, but
    rarely all at once, and each has its own quota."""

    def __init__(self, models: list[LLMClient], calls: Window | None = None, breaker: CircuitBreaker | None = None,
                 hedge_s: float = 2.5, deadline_s: float = 12.0) -> None:
        self.models, self.calls, self.breaker = models, calls, breaker
        self.hedge_s, self.deadline_s = hedge_s, deadline_s
        self.used: list[str] = []  # names of the models that answered
        self.steps: list[dict[str, Any]] = []  # what the model (or the rules) returned, shown to the visitor

    def structured(self, task: str, *args: Any, budget: Budget | None = None, **kwargs: Any):
        if budget is not None:
            budget.charge_llm()  # once per question, however many tries it takes
        try:
            name, res = self._first_answer(task, args, kwargs)
        except ModelUnavailable:
            if self.breaker:
                self.breaker.failed()
            raise
        if self.breaker:
            self.breaker.worked()
        if name not in self.used:
            self.used.append(name)
        self.steps.append({"task": task, "output": res.value.model_dump(exclude_none=True), "ms": res.latency_ms})
        return res

    def _first_answer(self, task: str, args: tuple, kwargs: dict[str, Any]):
        todo = [(m, 0.0) for m in self.models] + [(m, RETRY_WAIT_S) for m in self.models]
        running: dict[Future, LLMClient] = {}
        end = time.monotonic() + self.deadline_s

        def attempt(model: LLMClient, delay: float):
            time.sleep(delay)
            return model.structured(task, *args, **kwargs)

        while time.monotonic() < end:
            if todo and (self.calls is None or self.calls.take()):
                model, delay = todo.pop(0)
                running[_POOL.submit(attempt, model, delay)] = model
            if not running:
                break
            left = max(0.0, end - time.monotonic())
            done, _ = wait(running, timeout=min(self.hedge_s, left) if todo else left, return_when=FIRST_COMPLETED)
            for fut in done:
                model, exc = running.pop(fut), fut.exception()
                if exc is None:
                    return model.model, fut.result()
                # Only the status code: the full error can quote the visitor's message.
                code = re.search(r"\b([45]\d\d) [A-Z_]{3,}", str(exc))
                log.warning("model call failed: task=%s model=%s status=%s", task, model.model,
                            code.group(1) if code else "other")
        raise ModelUnavailable("no model answered")
