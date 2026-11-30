"""Proactive global RPM rate limiting and smart 429/503 retry utilities for outbound LLM calls."""

from __future__ import annotations

import logging
import random
import re
import threading
import time
from collections import deque
from typing import Any, Callable, Optional, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

_DEFAULT_RPM_BY_PROVIDER: dict[str, int] = {
    "gemini": 12,
    "groq": 28,
}

_PLEASE_RETRY_RE = re.compile(
    r"Please\s+retry\s+in\s+([0-9]+(?:\.[0-9]+)?)\s*(ms|s|sec|seconds?)?\b",
    re.IGNORECASE,
)
_RETRY_DELAY_FIELD_RE = re.compile(
    r"""['"]retryDelay['"]\s*:\s*['"]([0-9]+(?:\.[0-9]+)?)\s*(ms|s)?['"]""",
    re.IGNORECASE,
)
_RETRY_AFTER_TEXT_RE = re.compile(
    r"retry[_\-\s]?after\s*[=:]\s*([0-9]+(?:\.[0-9]+)?)\s*(ms|s)?\b",
    re.IGNORECASE,
)
_QUOTA_429_RE = re.compile(
    r"\b429\b|resource_exhausted|rate[\s_-]?limit|too many requests",
    re.IGNORECASE,
)
_HARD_DAILY_QUOTA_RE = re.compile(
    r"per[\s_-]?day|requestsperday|daily\s+limit|generate_content_free_tier_requests.*day|"
    r"billing_not_active|insufficient_quota|exceeded\s+your\s+current\s+quota.*plan",
    re.IGNORECASE,
)
_TRANSIENT_SERVER_RE = re.compile(
    r"\b502\b|\b503\b|\b504\b|\bunavailable\b|experiencing high demand|"
    r"overloaded|bad gateway|gateway timeout|deadline[\s_-]?exceeded|"
    r"connection reset|connection aborted|temporarily unavailable|timed?\s*out",
    re.IGNORECASE,
)


def resolve_effective_max_rpm(provider: str, configured_rpm: Optional[int] = None) -> int:
    """Resolve the active RPM ceiling for a provider (0 means unlimited)."""
    if configured_rpm is not None:
        return max(0, int(configured_rpm))
    norm = str(provider or "").strip().lower()
    return _DEFAULT_RPM_BY_PROVIDER.get(norm, 0)


def _resolve_burst_allowance(max_rpm: int, burst_allowance: Optional[int]) -> int:
    if max_rpm <= 0:
        return 0
    if burst_allowance is not None:
        return max(1, min(max_rpm, int(burst_allowance)))
    return min(3, max(1, max_rpm // 4))


class SlidingWindowRateLimiter:
    """Thread-safe rolling 60s window limiter with smooth pacing after an interactive burst."""

    def __init__(
        self,
        max_rpm: int = 0,
        window_seconds: float = 60.0,
        burst_allowance: Optional[int] = None,
        clock_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._lock = threading.Lock()
        self._window_seconds = max(1.0, float(window_seconds))
        self._clock = clock_fn
        self._sleep = sleep_fn
        self._timestamps: deque[float] = deque()
        self._cooldown_until: float = 0.0
        self._total_acquired: int = 0
        self._total_retries: int = 0
        self._total_rate_limit_waits: int = 0
        self._explicit_burst = burst_allowance
        self._max_rpm = max(0, int(max_rpm))
        self._burst_allowance = _resolve_burst_allowance(self._max_rpm, burst_allowance)

    @property
    def max_rpm(self) -> int:
        with self._lock:
            return self._max_rpm

    def configure(self, max_rpm: int, burst_allowance: Optional[int] = None) -> None:
        """Update the active RPM ceiling safely at runtime."""
        with self._lock:
            new_rpm = max(0, int(max_rpm))
            self._max_rpm = new_rpm
            effective_burst = self._explicit_burst if burst_allowance is None else burst_allowance
            self._burst_allowance = _resolve_burst_allowance(new_rpm, effective_burst)

    def notify_rate_limited(self, wait_seconds: float) -> None:
        """Broadcast a shared cooldown window across all caller threads after a 429."""
        delay = max(0.0, float(wait_seconds))
        with self._lock:
            target = float(self._clock()) + delay
            if target > self._cooldown_until:
                self._cooldown_until = target
            self._total_rate_limit_waits += 1

    def record_retry(self) -> None:
        with self._lock:
            self._total_retries += 1

    def sleep(self, seconds: float) -> None:
        delay = max(0.0, float(seconds))
        if delay > 0.0:
            self._sleep(delay)

    def acquire(self) -> float:
        """Wait until an outbound request slot is free within cooldown, window, and pacing."""
        total_slept = 0.0
        while True:
            wait_s = 0.0
            with self._lock:
                now = float(self._clock())
                if now < self._cooldown_until:
                    wait_s = max(wait_s, self._cooldown_until - now)

                if self._max_rpm > 0:
                    cutoff = now - self._window_seconds
                    while self._timestamps and self._timestamps[0] <= cutoff:
                        self._timestamps.popleft()

                    if len(self._timestamps) >= self._max_rpm:
                        window_wait = (self._timestamps[0] + self._window_seconds) - now + 0.02
                        wait_s = max(wait_s, window_wait)
                    elif (
                        self._burst_allowance > 0
                        and len(self._timestamps) >= self._burst_allowance
                        and self._timestamps
                    ):
                        min_gap = self._window_seconds / float(self._max_rpm)
                        gap_wait = (self._timestamps[-1] + min_gap) - now
                        wait_s = max(wait_s, gap_wait)

                if wait_s <= 1e-6:
                    if self._max_rpm > 0:
                        self._timestamps.append(now)
                    self._total_acquired += 1
                    return total_slept

            self._sleep(wait_s)
            total_slept += wait_s

    def snapshot(self) -> dict[str, Any]:
        """Return diagnostic metrics for /api/health and benchmarks."""
        with self._lock:
            now = float(self._clock())
            cutoff = now - self._window_seconds
            while self._timestamps and self._timestamps[0] <= cutoff:
                self._timestamps.popleft()
            return {
                "max_rpm": self._max_rpm,
                "burst_allowance": self._burst_allowance,
                "recent_requests_60s": len(self._timestamps),
                "cooldown_remaining_s": round(max(0.0, self._cooldown_until - now), 2),
                "total_acquired": self._total_acquired,
                "total_retries": self._total_retries,
                "total_rate_limit_waits": self._total_rate_limit_waits,
            }


_GLOBAL_LIMITER_LOCK = threading.Lock()
_GLOBAL_LIMITER: Optional[SlidingWindowRateLimiter] = None


def get_global_rate_limiter() -> SlidingWindowRateLimiter:
    """Return the process-wide rate limiter synced to active application settings."""
    from config.settings import settings

    effective_rpm = resolve_effective_max_rpm(
        getattr(settings, "llm_provider", "ollama"),
        getattr(settings, "llm_max_rpm", None),
    )
    with _GLOBAL_LIMITER_LOCK:
        global _GLOBAL_LIMITER
        if _GLOBAL_LIMITER is None:
            _GLOBAL_LIMITER = SlidingWindowRateLimiter(max_rpm=effective_rpm)
        elif _GLOBAL_LIMITER.max_rpm != effective_rpm:
            _GLOBAL_LIMITER.configure(max_rpm=effective_rpm)
        return _GLOBAL_LIMITER


def _unit_to_seconds(value: float, unit: Optional[str]) -> float:
    if unit and unit.strip().lower() == "ms":
        return value / 1000.0
    return value


def parse_retry_delay_seconds(exc: BaseException) -> Optional[float]:
    """Extract server-advised retry delay in seconds from exception message or headers."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers and hasattr(headers, "get"):
        raw_hdr = headers.get("Retry-After") or headers.get("retry-after")
        if raw_hdr is not None:
            try:
                return max(0.0, float(str(raw_hdr).strip()))
            except ValueError:
                pass

    msg = str(exc or "")
    for pattern in (_PLEASE_RETRY_RE, _RETRY_DELAY_FIELD_RE, _RETRY_AFTER_TEXT_RE):
        match = pattern.search(msg)
        if match:
            try:
                val = float(match.group(1))
                return max(0.0, _unit_to_seconds(val, match.group(2)))
            except (TypeError, ValueError):
                continue
    return None


def _extract_status_code(exc: BaseException) -> Optional[int]:
    for attr in ("status_code", "code"):
        raw = getattr(exc, attr, None)
        if isinstance(raw, int):
            return raw
        if isinstance(raw, str) and raw.strip().isdigit():
            return int(raw.strip())
    return None


def is_transient_llm_error(exc: BaseException) -> tuple[bool, bool]:
    """Classify an exception as (is_retryable, is_quota_429)."""
    status_code = _extract_status_code(exc)
    if status_code in {400, 401, 403, 404}:
        return (False, False)

    msg = str(exc or "")
    is_quota_429 = status_code == 429 or bool(_QUOTA_429_RE.search(msg))
    if is_quota_429:
        if _HARD_DAILY_QUOTA_RE.search(msg) and "Please retry in" not in msg and "retryDelay" not in msg:
            return (False, True)
        # Note: Gemini Free Tier per-minute errors include "RequestsPerMinute" AND "Please retry in ...".
        # If the error explicitly names RequestsPerDay / PerDay, do not sleep/retry.
        if re.search(r"RequestsPerDay|PerDay", msg, re.IGNORECASE):
            return (False, True)
        parsed_delay = parse_retry_delay_seconds(exc)
        if parsed_delay is not None and parsed_delay > 120.0:
            return (False, True)
        return (True, True)

    if isinstance(exc, (TimeoutError, ConnectionError)):
        return (True, False)
    if status_code in {502, 503, 504}:
        return (True, False)
    if _TRANSIENT_SERVER_RE.search(msg):
        return (True, False)
    return (False, False)


def execute_with_rate_limit_and_retry(
    fn: Callable[[], T],
    *,
    limiter: Optional[SlidingWindowRateLimiter] = None,
    max_retries: Optional[int] = None,
    op_name: str = "llm_call",
    jitter_fn: Optional[Callable[[], float]] = None,
) -> T:
    """Acquire a rate-limit slot and retry transient 429/503/timeout failures safely."""
    from config.settings import settings

    active_limiter = limiter or get_global_rate_limiter()
    retries = int(getattr(settings, "llm_max_retries", 3)) if max_retries is None else max(0, int(max_retries))
    jitter_source = jitter_fn or (lambda: random.uniform(0.2, 0.8))

    for attempt in range(retries + 1):
        active_limiter.acquire()
        try:
            return fn()
        except Exception as exc:
            retryable, is_quota_429 = is_transient_llm_error(exc)
            if not retryable or attempt >= retries:
                raise

            active_limiter.record_retry()
            jitter = max(0.0, float(jitter_source()))
            if is_quota_429:
                parsed = parse_retry_delay_seconds(exc)
                base_wait = (parsed + 1.0) if parsed is not None else float(15 * (attempt + 1))
                wait_s = min(90.0, max(1.0, base_wait)) + jitter
                logger.warning(
                    "[RateLimiter] %s hit 429 quota (attempt %d/%d); shared cooldown %.1fs",
                    op_name,
                    attempt + 1,
                    retries,
                    wait_s,
                )
                active_limiter.notify_rate_limited(wait_s)
            else:
                wait_s = min(30.0, 2.0 * (2**attempt)) + jitter
                logger.warning(
                    "[RateLimiter] %s hit transient error (%s, attempt %d/%d); retrying in %.1fs",
                    op_name,
                    type(exc).__name__,
                    attempt + 1,
                    retries,
                    wait_s,
                )
                active_limiter.sleep(wait_s)

    raise RuntimeError(f"Unreachable retry loop exit in {op_name}")


class RateLimitedLLMProxy:
    """Transparent proxy wrapping LangChain chat models with shared RPM pacing and smart retry."""

    def __init__(
        self,
        wrapped: Any,
        *,
        limiter: Optional[SlidingWindowRateLimiter] = None,
        max_retries: Optional[int] = None,
        op_prefix: str = "chat_llm",
    ) -> None:
        self._wrapped = wrapped
        self._limiter = limiter
        self._max_retries = max_retries
        self._op_prefix = op_prefix

    def __getattr__(self, name: str) -> Any:
        return getattr(self._wrapped, name)

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        def _call() -> Any:
            if config is not None:
                return self._wrapped.invoke(input, config=config, **kwargs)
            return self._wrapped.invoke(input, **kwargs)

        return execute_with_rate_limit_and_retry(
            _call,
            limiter=self._limiter,
            max_retries=self._max_retries,
            op_name=f"{self._op_prefix}.invoke",
        )

    def stream(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        """Acquire slot and retry stream opening/first chunk on 429/503; never retry mid-stream."""

        def _open_and_prime() -> tuple[Optional[Any], Any, bool]:
            iterator = iter(
                self._wrapped.stream(input, config=config, **kwargs)
                if config is not None
                else self._wrapped.stream(input, **kwargs)
            )
            try:
                first_chunk = next(iterator)
                return first_chunk, iterator, True
            except StopIteration:
                return None, iterator, False

        first_chunk, iterator, has_first = execute_with_rate_limit_and_retry(
            _open_and_prime,
            limiter=self._limiter,
            max_retries=self._max_retries,
            op_name=f"{self._op_prefix}.stream",
        )
        if not has_first:
            return
        yield first_chunk
        for chunk in iterator:
            yield chunk

    def bind_tools(self, *args: Any, **kwargs: Any) -> Any:
        bound = self._wrapped.bind_tools(*args, **kwargs)
        return RateLimitedLLMProxy(
            bound,
            limiter=self._limiter,
            max_retries=self._max_retries,
            op_prefix=f"{self._op_prefix}.bind_tools",
        )

    def with_structured_output(self, *args: Any, **kwargs: Any) -> Any:
        structured = self._wrapped.with_structured_output(*args, **kwargs)
        return RateLimitedLLMProxy(
            structured,
            limiter=self._limiter,
            max_retries=self._max_retries,
            op_prefix=f"{self._op_prefix}.structured",
        )
