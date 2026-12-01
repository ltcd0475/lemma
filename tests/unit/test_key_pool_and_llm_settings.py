"""Unit tests for multi-provider 2026 model catalog, API key rotation, parallel dispatch, and REST endpoints."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import threading
import time

from fastapi.testclient import TestClient
import pytest

from api.app import create_app
from orchestrator.key_pool import (
    KeyPoolManager,
    PROVIDER_CATALOG,
    RotatingLLMProxy,
    mask_api_key,
    parse_raw_keys_input,
    set_global_key_pool,
)


class _ManualClock:
    def __init__(self, t0: float = 100.0) -> None:
        self.now = t0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, dt: float) -> None:
        self.sleeps.append(dt)
        self.now += dt


def test_2026_model_catalog_and_key_masking():
    assert "gemini-4-hydrogen" in PROVIDER_CATALOG["gemini"]["models"]
    assert "gemini-3.8-flash" in PROVIDER_CATALOG["gemini"]["models"]
    assert "gpt-6.2-sol" in PROVIDER_CATALOG["openai"]["models"]
    assert "claude-sonnet-5-5" in PROVIDER_CATALOG["claude"]["models"]
    assert "deepseek-flash" in PROVIDER_CATALOG["deepseek"]["models"]
    assert "deepseek-v4-pro" in PROVIDER_CATALOG["deepseek"]["models"]

    raw = "AIzaSyD1234567890XYZ99"
    masked = mask_api_key(raw)
    assert masked == "AIzaSy••••YZ99"
    assert "1234567890" not in masked

    parsed = parse_raw_keys_input("key_one\n key_two , key_three; key_one\n")
    assert parsed == ["key_one", "key_two", "key_three"]


def test_instant_429_and_401_failover_across_multiple_keys(tmp_path: Path):
    clock = _ManualClock()
    pool = KeyPoolManager(
        storage_path=tmp_path / "llm_settings.json",
        load_env=False,
        clock_fn=clock.time,
        sleep_fn=clock.sleep,
    )
    pool.add_keys("gemini", "AIzaKeyBadAuth0001\nAIzaKeyRateLimited2\nAIzaKeyHealthy00003")

    used_keys: list[str] = []

    def _call_slot(slot):
        used_keys.append(slot.api_key)
        if slot.api_key == "AIzaKeyBadAuth0001":
            raise RuntimeError("401 UNAUTHENTICATED API_KEY_INVALID")
        if slot.api_key == "AIzaKeyRateLimited2":
            raise RuntimeError("429 RESOURCE_EXHAUSTED Please retry in 45s.")
        return f"ok_from_{slot.api_key}"

    res = pool.execute_with_pool("gemini", _call_slot, jitter_fn=lambda: 0.0)
    assert res == "ok_from_AIzaKeyHealthy00003"
    assert used_keys == ["AIzaKeyBadAuth0001", "AIzaKeyRateLimited2", "AIzaKeyHealthy00003"]
    # Zero sleep occurred because Key 3 was immediately healthy!
    assert clock.sleeps == []

    pub = pool.get_public_state()
    statuses = {k["masked_key"]: k["status"] for k in pub["keys"]["gemini"]}
    assert statuses[mask_api_key("AIzaKeyBadAuth0001")] == "invalid"
    assert statuses[mask_api_key("AIzaKeyRateLimited2")] == "cooldown"
    assert statuses[mask_api_key("AIzaKeyHealthy00003")] == "healthy"


def test_parallel_least_loaded_distribution_and_worker_scaling(tmp_path: Path):
    pool = KeyPoolManager(
        storage_path=tmp_path / "llm_settings.json",
        load_env=False,
    )
    pool.add_keys("gemini", ["AIzaParallelKey_A001", "AIzaParallelKey_B002", "AIzaParallelKey_C003"])
    pool.update_preferences(active_provider="gemini", active_model="gemini-4-hydrogen")

    assert pool.count_usable_keys("gemini") == 3
    assert pool.aggregate_effective_rpm("gemini") == 36
    assert pool.resolve_parallel_workers(6) == 3

    barrier = threading.Barrier(3, timeout=5.0)
    assigned: list[str] = []
    lock = threading.Lock()

    def _concurrent_task(_idx: int) -> str:
        def _work(slot):
            barrier.wait()
            with lock:
                assigned.append(slot.api_key)
            return slot.api_key

        return pool.execute_with_pool("gemini", _work)

    with ThreadPoolExecutor(max_workers=3) as ex:
        results = list(ex.map(_concurrent_task, range(3)))

    # All 3 concurrent workers must land on distinct keys simultaneously
    assert set(results) == {"AIzaParallelKey_A001", "AIzaParallelKey_B002", "AIzaParallelKey_C003"}


def test_vision_fallback_for_text_only_model_and_role_split(monkeypatch, tmp_path: Path):
    pool = KeyPoolManager(storage_path=tmp_path / "llm_settings.json", load_env=False)
    pool.add_keys("deepseek", "sk-deepseek-prod-11111111")
    pool.add_keys("openai", "sk-openai-vision-22222222")
    pool.update_preferences(
        active_provider="deepseek",
        active_model="deepseek-v4-pro",
        vision_fallback_enabled=True,
        split_roles_enabled=True,
        ingestion_provider="openai",
        ingestion_model="gpt-6.1-terra",
    )

    captured_calls: list[tuple[str, str]] = []

    def _fake_builder(*, provider, model_name, api_key, **kwargs):
        return SimpleNamespace(
            invoke=lambda inp, **kw: (captured_calls.append((provider, model_name)) or SimpleNamespace(content="OK"))
        )

    monkeypatch.setattr("orchestrator.key_pool.build_raw_langchain_model", _fake_builder)

    learning_proxy = RotatingLLMProxy(pool, role="learning")
    ingestion_proxy = RotatingLLMProxy(pool, role="ingestion")

    # 1. Pure text learning call uses DeepSeek V4 Pro
    learning_proxy.invoke([("human", "Explain self-attention")])
    assert captured_calls[-1] == ("deepseek", "deepseek-v4-pro")

    # 2. Multimodal image call on deepseek-v4-pro automatically upgrades to deepseek-flash (native vision)
    mm_msg = [("human", [{"type": "text", "text": "Grade ink"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}])]
    learning_proxy.invoke(mm_msg)
    assert captured_calls[-1] == ("deepseek", "deepseek-flash")

    # 3. Ingestion call uses split-role OpenAI gpt-6.1-terra
    ingestion_proxy.invoke([("human", "Extract graph")])
    assert captured_calls[-1] == ("openai", "gpt-6.1-terra")


def test_llm_settings_rest_api_masks_keys_and_persists(monkeypatch, tmp_path: Path):
    pool = KeyPoolManager(storage_path=tmp_path / "llm_settings.json", load_env=False)
    set_global_key_pool(pool)
    try:
        app = create_app()
        with TestClient(app) as client:
            r0 = client.get("/api/settings/llm")
            assert r0.status_code == 200
            assert any(p["id"] == "claude" for p in r0.json()["providers"])

            r_add = client.post(
                "/api/settings/llm/keys",
                json={
                    "provider": "claude",
                    "api_keys": "sk-ant-secret111111111\nsk-ant-secret222222222",
                    "label": "Team",
                },
            )
            assert r_add.status_code == 200
            body = r_add.json()
            assert body["added_count"] == 2
            raw_dump = str(body)
            assert "secret111111111" not in raw_dump
            assert "secret222222222" not in raw_dump

            r_put = client.put(
                "/api/settings/llm",
                json={
                    "active_provider": "claude",
                    "active_model": "claude-sonnet-5-5",
                    "max_parallel_workers": 6,
                },
            )
            assert r_put.status_code == 200
            assert r_put.json()["active_provider"] == "claude"
            assert r_put.json()["active_model"] == "claude-sonnet-5-5"
            assert r_put.json()["max_parallel_workers"] == 6

        # Reload from disk and verify persistence
        reloaded = KeyPoolManager(storage_path=tmp_path / "llm_settings.json", load_env=False)
        assert reloaded.active_provider == "claude"
        assert reloaded.active_model == "claude-sonnet-5-5"
        assert reloaded.count_usable_keys("claude") == 2
    finally:
        set_global_key_pool(None)
