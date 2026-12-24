"""Rate limiting and retry helpers for provider calls.

The retry policy distinguishes:

* **rate-limit errors** (AKShare raises classes whose name contains
  ``RateLimit`` and explains an IP cooldown) — retried with a longer delay and
  fewer attempts so we do not prolong the cooldown;
* **transient network errors** (SSL EOF, timeouts, connection resets, HTTP
  5xx) — retried with exponential backoff;
* **logical errors** (e.g. ``ValueError`` for dates outside retention) — not
  retried.
"""

from __future__ import annotations

import socket
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import polars as pl

from quantlab.providers.base import RawFrame, SourceCall
from quantlab.timeutil import now_iso


@dataclass
class RetryConfig:
    max_attempts: int = 3
    base_delay: float = 1.0
    max_delay: float = 30.0
    rate_limit_max_attempts: int = 2
    rate_limit_base_delay: float = 15.0


class RateLimiter:
    """Global minimum-interval limiter shared by all worker threads.

    ``wait`` holds a lock while sleeping so concurrent workers enforce a single
    process-wide request-start rate (attempt starts are spaced by
    ``min_interval_s`` across all threads).
    """

    def __init__(self, min_interval_s: float = 0.0) -> None:
        self.min_interval_s = max(0.0, float(min_interval_s))
        self._last: float | None = None
        self._clock = time.monotonic
        self._sleep = time.sleep
        self._lock = threading.Lock()

    def wait(self) -> None:
        if self.min_interval_s <= 0:
            return
        with self._lock:
            now = self._clock()
            if self._last is not None:
                remaining = self.min_interval_s - (now - self._last)
                if remaining > 0:
                    self._sleep(remaining)
                    now = self._clock()
            self._last = now


def is_rate_limit_error(exc: BaseException) -> bool:
    return "ratelimit" in type(exc).__name__.lower()


def is_retryable(exc: BaseException) -> bool:
    if is_rate_limit_error(exc):
        return True
    if isinstance(exc, ssl.SSLError | TimeoutError | ConnectionError | socket.timeout):
        return True
    name = type(exc).__name__.lower()
    if any(tok in name for tok in ("sslerror", "connectionerror", "timeout", "chunkedencoding")):
        return True
    module = type(exc).__module__.lower()
    if "requests" in module or "urllib3" in module or "httpx" in module:
        return True
    try:
        import requests

        if isinstance(exc, requests.exceptions.RequestException):
            return True
    except Exception:  # pragma: no cover - requests is a transitive dependency
        pass
    return False


@dataclass
class CallResult:
    call: SourceCall
    raw: RawFrame | None = None
    error: BaseException | None = None
    attempts: int = 0
    attempts_log: list[str] = field(default_factory=list)


def execute_call(
    *,
    dataset: str,
    function: str,
    params: dict[str, Any],
    fn: Callable[[], pl.DataFrame],
    retry: RetryConfig,
    limiter: RateLimiter | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
    now_fn: Callable[[], str] = now_iso,
    url: str | None = None,
    note: str | None = None,
) -> CallResult:
    """Run ``fn`` with rate limiting and retries, returning a recorded call."""
    started = clock_fn()
    attempts_log: list[str] = []
    attempt = 0
    while True:
        attempt += 1
        if limiter is not None:
            limiter.wait()
        try:
            frame = fn()
            latency = clock_fn() - started
            rows = frame.height if frame is not None else 0
            if frame is None or frame.width == 0 or rows == 0:
                call = SourceCall(
                    dataset=dataset,
                    function=function,
                    params=params,
                    fetched_at=now_fn(),
                    status="empty",
                    rows=0,
                    latency_s=round(latency, 3),
                    note=note,
                    url=url,
                )
                return CallResult(call=call, raw=None, attempts=attempt, attempts_log=attempts_log)
            call = SourceCall(
                dataset=dataset,
                function=function,
                params=params,
                fetched_at=now_fn(),
                status="ok",
                rows=rows,
                latency_s=round(latency, 3),
                note=note,
                url=url,
            )
            raw = RawFrame(function=function, params=params, frame=frame)
            return CallResult(call=call, raw=raw, attempts=attempt, attempts_log=attempts_log)
        except BaseException as exc:  # noqa: BLE001 - recorded and classified below
            attempts_log.append(f"attempt {attempt}: {type(exc).__name__}: {exc}")
            rate_limited = is_rate_limit_error(exc)
            max_attempts = retry.rate_limit_max_attempts if rate_limited else retry.max_attempts
            if not is_retryable(exc) or attempt >= max(1, max_attempts):
                latency = clock_fn() - started
                call = SourceCall(
                    dataset=dataset,
                    function=function,
                    params=params,
                    fetched_at=now_fn(),
                    status="error",
                    rows=0,
                    latency_s=round(latency, 3),
                    error=f"{type(exc).__name__}: {exc}"[:500],
                    note=note,
                    url=url,
                )
                return CallResult(
                    call=call, raw=None, error=exc, attempts=attempt, attempts_log=attempts_log
                )
            delay = (retry.rate_limit_base_delay if rate_limited else retry.base_delay) * (
                2 ** (attempt - 1)
            )
            delay = min(delay, retry.max_delay)
            if delay > 0:
                sleep_fn(delay)
