"""Unit tests for proactive global RPM rate limiting and smart 429/503 retries."""

from types import SimpleNamespace
from unittest.mock import MagicMock
import threading
import time
import pytest

from application.ingestion_service import IngestionService
from core.schemas import DocumentType
from database.gemini_extractor import GeminiStructureExtractor
from orchestrator.llm_factory import LLMFactory
from orchestrator.rate_limiter import (
    RateLimitedLLMProxy,
    SlidingWindowRateLimiter,
    execute_with_rate_limit_and_retry,
    is_transient_llm_error,
    parse_retry_delay_seconds,
    resolve_effective_max_rpm,
)


class _FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = float(start)
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, dt: float) -> None:
        self.sleeps.append(float(dt))
        self.now += float(dt)


def test_resolve_effective_max_rpm_defaults_and_overrides():
    assert resolve_effective_max_rpm("gemini", None) == 12
    assert resolve_effective_max_rpm("groq", None) == 28
    assert resolve_effective_max_rpm("ollama", None) == 0
    assert resolve_effective_max_rpm("openai", None) == 0
    assert resolve_effective_max_rpm("gemini", 0) == 0
    assert resolve_effective_max_rpm("gemini", 60) == 60
    assert resolve_effective_max_rpm("ollama", 10) == 10


def test_sliding_window_burst_pacing_and_rolling_window():
    clock = _FakeClock()
    limiter = SlidingWindowRateLimiter(
        max_rpm=12,
        window_seconds=60.0,
        burst_allowance=3,
        clock_fn=clock.time,
        sleep_fn=clock.sleep,
    )

    acquired_at: list[float] = []
    for _ in range(13):
        limiter.acquire()
        acquired_at.append(clock.time())

    # First 3 interactive calls acquire immediately (0s sleep)
    assert acquired_at[:3] == [0.0, 0.0, 0.0]
    # Calls 4..12 pace cleanly at 60/12 = 5.0s spacing
    assert acquired_at[3:12] == [5.0, 10.0, 15.0, 20.0, 25.0, 30.0, 35.0, 40.0, 45.0]
    # Call 13 waits until oldest timestamp (0.0) exits rolling 60.0s window
    assert acquired_at[12] == pytest.approx(60.02, abs=1e-6)
    snap = limiter.snapshot()
    assert snap["total_acquired"] == 13
    assert snap["recent_requests_60s"] <= 12


def test_shared_cooldown_blocks_all_concurrent_threads():
    limiter = SlidingWindowRateLimiter(max_rpm=0)
    limiter.notify_rate_limited(0.15)
    t0 = time.monotonic()
    finish_offsets: list[float] = []
    lock = threading.Lock()

    def _worker() -> None:
        limiter.acquire()
        with lock:
            finish_offsets.append(time.monotonic() - t0)

    threads = [threading.Thread(target=_worker) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5.0)

    assert len(finish_offsets) == 3
    assert min(finish_offsets) >= 0.12
    assert limiter.snapshot()["total_rate_limit_waits"] == 1


def test_parse_retry_delay_seconds_and_classification():
    err_gemini = RuntimeError(
        "429 RESOURCE_EXHAUSTED. Quota exceeded for metric: generativelanguage.googleapis.com/"
        "generate_content_free_tier_requests, limit: 15, model: gemini-3.5-flash-lite\n"
        "Please retry in 58.209856689s. 'retryDelay': '58s'"
    )
    assert parse_retry_delay_seconds(err_gemini) == pytest.approx(58.209856689)
    assert is_transient_llm_error(err_gemini) == (True, True)

    err_ms = RuntimeError("429 RESOURCE_EXHAUSTED Please retry in 839.86ms.")
    assert parse_retry_delay_seconds(err_ms) == pytest.approx(0.83986)
    assert is_transient_llm_error(err_ms) == (True, True)

    err_retry_field = RuntimeError("{'retryDelay': '42s'} 429")
    assert parse_retry_delay_seconds(err_retry_field) == pytest.approx(42.0)

    err_header = RuntimeError("Too many requests")
    err_header.status_code = 429
    err_header.response = SimpleNamespace(headers={"Retry-After": "19"})
    assert parse_retry_delay_seconds(err_header) == pytest.approx(19.0)
    assert is_transient_llm_error(err_header) == (True, True)

    err_503 = RuntimeError(
        "503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experiencing high demand.'}}"
    )
    assert is_transient_llm_error(err_503) == (True, False)

    err_daily = RuntimeError(
        "429 RESOURCE_EXHAUSTED Quota exceeded for GenerateRequestsPerDayPerProjectPerModel-FreeTier"
    )
    assert is_transient_llm_error(err_daily) == (False, True)

    err_bad_req = RuntimeError("400 INVALID_ARGUMENT")
    assert is_transient_llm_error(err_bad_req) == (False, False)
    assert is_transient_llm_error(ValueError("bad schema")) == (False, False)


def test_execute_with_retry_recovers_429_and_503_and_aborts_fatal():
    clock = _FakeClock()
    limiter = SlidingWindowRateLimiter(
        max_rpm=12,
        burst_allowance=3,
        clock_fn=clock.time,
        sleep_fn=clock.sleep,
    )

    attempts_429 = 0

    def _flaky_429() -> str:
        nonlocal attempts_429
        attempts_429 += 1
        if attempts_429 == 1:
            raise RuntimeError("429 RESOURCE_EXHAUSTED Please retry in 14.5s.")
        return "recovered_429"

    res_429 = execute_with_rate_limit_and_retry(
        _flaky_429,
        limiter=limiter,
        max_retries=2,
        op_name="test_429",
        jitter_fn=lambda: 0.0,
    )
    assert res_429 == "recovered_429"
    assert attempts_429 == 2
    assert any(s >= 15.5 for s in clock.sleeps)

    clock_503 = _FakeClock()
    limiter_503 = SlidingWindowRateLimiter(
        max_rpm=0,
        clock_fn=clock_503.time,
        sleep_fn=clock_503.sleep,
    )
    attempts_503 = 0

    def _flaky_503() -> str:
        nonlocal attempts_503
        attempts_503 += 1
        if attempts_503 <= 2:
            raise RuntimeError("503 UNAVAILABLE experiencing high demand")
        return "recovered_503"

    res_503 = execute_with_rate_limit_and_retry(
        _flaky_503,
        limiter=limiter_503,
        max_retries=3,
        op_name="test_503",
        jitter_fn=lambda: 0.0,
    )
    assert res_503 == "recovered_503"
    assert clock_503.sleeps == [2.0, 4.0]

    clock_fatal = _FakeClock()
    limiter_fatal = SlidingWindowRateLimiter(
        max_rpm=0,
        clock_fn=clock_fatal.time,
        sleep_fn=clock_fatal.sleep,
    )
    attempts_fatal = 0

    def _fatal() -> str:
        nonlocal attempts_fatal
        attempts_fatal += 1
        raise ValueError("invalid argument")

    with pytest.raises(ValueError):
        execute_with_rate_limit_and_retry(
            _fatal,
            limiter=limiter_fatal,
            max_retries=3,
            op_name="test_fatal",
        )
    assert attempts_fatal == 1
    assert clock_fatal.sleeps == []


def test_rate_limited_llm_proxy_invoke_stream_and_binding():
    clock = _FakeClock()
    limiter = SlidingWindowRateLimiter(
        max_rpm=12,
        clock_fn=clock.time,
        sleep_fn=clock.sleep,
    )

    invoke_calls = 0
    stream_open_calls = 0

    class _DummyModel:
        custom_tag = "preserved-attr"

        def invoke(self, prompt, config=None, **kwargs):
            nonlocal invoke_calls
            invoke_calls += 1
            if invoke_calls == 1:
                raise RuntimeError("503 UNAVAILABLE")
            return f"reply:{prompt}"

        def stream(self, prompt, config=None, **kwargs):
            nonlocal stream_open_calls
            stream_open_calls += 1
            if stream_open_calls == 1:
                raise RuntimeError("429 RESOURCE_EXHAUSTED Please retry in 1.0s")

            def _gen():
                yield "hello"
                yield " world"

            return _gen()

        def bind_tools(self, tools):
            return self

    proxy = RateLimitedLLMProxy(_DummyModel(), limiter=limiter, max_retries=2, op_prefix="dummy")
    assert proxy.custom_tag == "preserved-attr"
    assert proxy.invoke("ping") == "reply:ping"
    assert invoke_calls == 2

    chunks = list(proxy.stream("ping"))
    assert chunks == ["hello", " world"]
    assert stream_open_calls == 2

    bound = proxy.bind_tools([])
    assert isinstance(bound, RateLimitedLLMProxy)
    assert bound._limiter is limiter

    # Mid-stream failure after chunk 1 must NOT replay/retry from start
    class _MidStreamFailModel:
        def stream(self, prompt, **kwargs):
            yield "part1"
            raise RuntimeError("503 UNAVAILABLE")

    mid_proxy = RateLimitedLLMProxy(_MidStreamFailModel(), limiter=limiter, max_retries=2)
    received = []
    with pytest.raises(RuntimeError):
        for piece in mid_proxy.stream("ping"):
            received.append(piece)
    assert received == ["part1"]


def test_gemini_structure_extractor_retries_503_and_aborts_on_401(monkeypatch):
    clock = _FakeClock()
    fast_limiter = SlidingWindowRateLimiter(max_rpm=12, clock_fn=clock.time, sleep_fn=clock.sleep)
    monkeypatch.setattr("orchestrator.rate_limiter.get_global_rate_limiter", lambda: fast_limiter)

    valid_payload = {
        "document_type": "PAPER",
        "document_title": "Recovered Paper",
        "total_pages": 2,
        "summary": "Summary.",
        "hierarchy": [{"name": "1. Intro", "start_page": 1, "end_page": 2, "sections": []}],
    }

    calls = 0

    def _gen_retry(*, model, contents, config):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("503 UNAVAILABLE experiencing high demand")
        return SimpleNamespace(parsed=valid_payload, text="")

    mock_client = SimpleNamespace(models=SimpleNamespace(generate_content=_gen_retry))
    extractor = GeminiStructureExtractor(api_key="test-key", model_name="gemini-3.5-flash-lite", client=mock_client)
    res = extractor.extract_structure(b"%PDF-1.4 mock", total_pages=2)
    assert res is not None
    assert res.document_type == DocumentType.PAPER
    assert calls == 2

    # Hard 401 should abort without attempting fallback gemini-2.5-flash
    auth_calls = 0

    def _gen_401(*, model, contents, config):
        nonlocal auth_calls
        auth_calls += 1
        raise RuntimeError("401 UNAUTHENTICATED API_KEY_INVALID")

    auth_client = SimpleNamespace(models=SimpleNamespace(generate_content=_gen_401))
    auth_extractor = GeminiStructureExtractor(api_key="bad-key", model_name="gemini-3.5-flash-lite", client=auth_client)
    assert auth_extractor.extract_structure(b"%PDF-1.4 mock", total_pages=2) is None
    assert auth_calls == 1


def test_llm_factory_wraps_proxy_and_sets_single_internal_attempt():
    gemini_llm = LLMFactory.create_llm(
        provider="gemini",
        model_name="gemini-2.5-flash",
        base_url="",
        temperature=0.0,
        google_api_key="test-google-key",
        llm_max_rpm=12,
    )
    assert isinstance(gemini_llm, RateLimitedLLMProxy)
    assert gemini_llm._wrapped.max_retries == 1
    assert gemini_llm._limiter.max_rpm == 12

    ollama_llm = LLMFactory.create_llm(
        provider="ollama",
        model_name="qwen2.5:7b",
        base_url="http://localhost:11434/v1",
        temperature=0.0,
        llm_max_rpm=0,
    )
    assert isinstance(ollama_llm, RateLimitedLLMProxy)
    assert ollama_llm._wrapped.max_retries == 0
    assert ollama_llm._limiter.max_rpm == 0


def test_ingestion_service_adaptive_window_workers(monkeypatch):
    monkeypatch.setattr(
        "application.ingestion_service.get_global_rate_limiter",
        lambda: SlidingWindowRateLimiter(max_rpm=12),
    )
    assert IngestionService._resolve_window_max_workers(6) == 1

    monkeypatch.setattr(
        "application.ingestion_service.get_global_rate_limiter",
        lambda: SlidingWindowRateLimiter(max_rpm=28),
    )
    assert IngestionService._resolve_window_max_workers(6) == 2

    monkeypatch.setattr(
        "application.ingestion_service.get_global_rate_limiter",
        lambda: SlidingWindowRateLimiter(max_rpm=0),
    )
    assert IngestionService._resolve_window_max_workers(6) == 4
    assert IngestionService._resolve_window_max_workers(2) == 2
