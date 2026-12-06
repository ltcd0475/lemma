"""Multi-provider API key pool, least-loaded rotation, parallel dispatch, and Vision fallback."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple, TypeVar

from config.settings import settings
from orchestrator.rate_limiter import (
    SlidingWindowRateLimiter,
    is_transient_llm_error,
    parse_retry_delay_seconds,
)

logger = logging.getLogger(__name__)
T = TypeVar("T")

PROVIDER_ALIASES: Dict[str, str] = {
    "anthropic": "claude",
    "chatgpt": "openai",
    "google": "gemini",
}

LEGACY_MODEL_UPGRADES: Dict[str, str] = {
    "gemini-2.5-flash": "gemini-4-hydrogen",
    "gemini-2.5-pro": "gemini-4-carbon",
    "gemini-2.5-flash-lite": "gemini-3.5-flash-lite",
    "gemini-2.0-flash": "gemini-3.8-flash",
    "gpt-4o": "gpt-6.2-sol",
    "gpt-4o-mini": "gpt-6-luna",
    "gpt-4-turbo": "gpt-6.2-astra",
    "claude-3-5-sonnet-latest": "claude-sonnet-5-5",
    "claude-3-7-sonnet-latest": "claude-sonnet-5-5",
    "claude-sonnet-4-20250514": "claude-sonnet-5-5",
    "deepseek-chat": "deepseek-flash",
    "deepseek-reasoner": "deepseek-v4-pro",
}

PROVIDER_CATALOG: Dict[str, Dict[str, Any]] = {
    "gemini": {
        "id": "gemini",
        "label": "Google Gemini",
        "supports_vision": True,
        "supports_pdf_vision": True,
        "requires_key": True,
        "default_per_key_rpm": 12,
        "default_model": "gemini-4-hydrogen",
        "models": [
            "gemini-4-hydrogen",
            "gemini-3.8-flash",
            "gemini-4-neon",
            "gemini-4-argon",
            "gemini-4-carbon",
            "gemini-3.5-flash-lite",
            "gemini-3.5-flash",
        ],
    },
    "openai": {
        "id": "openai",
        "label": "ChatGPT (OpenAI)",
        "supports_vision": True,
        "supports_pdf_vision": True,
        "requires_key": True,
        "default_per_key_rpm": 0,
        "default_model": "gpt-6.2-sol",
        "models": [
            "gpt-6.2-sol",
            "gpt-6.2-astra",
            "gpt-6.1-terra",
            "gpt-6-luna",
            "gpt-5.6-sol",
            "o3",
            "o4-mini",
        ],
    },
    "claude": {
        "id": "claude",
        "label": "Claude (Anthropic)",
        "supports_vision": True,
        "supports_pdf_vision": True,
        "requires_key": True,
        "default_per_key_rpm": 0,
        "default_model": "claude-sonnet-5-5",
        "models": [
            "claude-sonnet-5-5",
            "claude-opus-5-5",
            "claude-haiku-5-5",
            "claude-fable-5-2",
        ],
    },
    "deepseek": {
        "id": "deepseek",
        "label": "DeepSeek",
        "supports_vision": True,
        "supports_pdf_vision": False,
        "requires_key": True,
        "base_url": "https://api.deepseek.com/v1",
        "default_per_key_rpm": 0,
        "default_model": "deepseek-flash",
        "models": [
            "deepseek-flash",
            "deepseek-v4-pro",
        ],
    },
    "groq": {
        "id": "groq",
        "label": "Groq",
        "supports_vision": False,
        "supports_pdf_vision": False,
        "requires_key": True,
        "default_per_key_rpm": 28,
        "default_model": "llama-3.3-70b-versatile",
        "models": [
            "llama-3.3-70b-versatile",
            "qwen-qwq-32b",
        ],
    },
    "ollama": {
        "id": "ollama",
        "label": "Ollama (Local)",
        "supports_vision": False,
        "supports_pdf_vision": False,
        "requires_key": False,
        "default_per_key_rpm": 0,
        "default_model": "qwen2.5:7b",
        "models": [
            "qwen2.5:7b",
            "llama3.1:8b",
        ],
    },
}

VISION_FALLBACK_ORDER: Tuple[str, ...] = ("gemini", "openai", "claude")

_AUTH_ERR_RE = re.compile(
    r"\b401\b|\b403\b|api[_\s-]?key[_\s-]?invalid|invalid[_\s-]?api[_\s-]?key|"
    r"authentication[_\s-]?error|unauthenticated|incorrect\s+api\s+key|invalid\s+x-api-key",
    re.IGNORECASE,
)
_BILLING_OR_DAILY_RE = re.compile(
    r"per[\s_-]?day|requestsperday|daily\s+limit|insufficient_quota|"
    r"billing_not_active|credit\s+balance\s+is\s+too\s+low|exceeded\s+your\s+current\s+quota",
    re.IGNORECASE,
)


def normalize_provider(provider: str) -> str:
    clean = str(provider or "").strip().lower()
    clean = PROVIDER_ALIASES.get(clean, clean)
    return clean if clean in PROVIDER_CATALOG else "gemini"


def make_key_id(raw_key: str) -> str:
    digest = hashlib.sha256(raw_key.strip().encode("utf-8")).hexdigest()[:10]
    return f"k_{digest}"


def mask_api_key(raw_key: str) -> str:
    s = str(raw_key or "").strip()
    if not s:
        return ""
    if len(s) <= 10:
        return f"••••{s[-2:]}" if len(s) >= 2 else "••••"
    return f"{s[:6]}••••{s[-4:]}"


def parse_raw_keys_input(raw_input: Any) -> List[str]:
    """Parse newline, comma, or semicolon separated API keys cleanly without duplicates."""
    if isinstance(raw_input, list):
        chunks: List[str] = []
        for item in raw_input:
            chunks.extend(re.split(r"[\r\n,;]+", str(item or "")))
    else:
        chunks = re.split(r"[\r\n,;]+", str(raw_input or ""))

    seen: set[str] = set()
    out: List[str] = []
    for raw in chunks:
        cleaned = raw.strip().strip("'").strip('"').strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        out.append(cleaned)
    return out


def is_auth_key_error(exc: BaseException) -> bool:
    for attr in ("status_code", "code"):
        val = getattr(exc, attr, None)
        if val in {401, 403} or str(val).strip() in {"401", "403"}:
            return True
    return bool(_AUTH_ERR_RE.search(str(exc or "")))


def is_daily_or_billing_error(exc: BaseException) -> bool:
    msg = str(exc or "")
    if "Please retry in" in msg or "retryDelay" in msg:
        if not re.search(r"RequestsPerDay|PerDay", msg, re.IGNORECASE):
            return False
    return bool(_BILLING_OR_DAILY_RE.search(msg))


def has_multimodal_payload(messages: Any) -> bool:
    """Detect whether LangChain input contains image_url or binary media content blocks."""
    if not isinstance(messages, list):
        return False
    for msg in messages:
        content = None
        if isinstance(msg, (tuple, list)) and len(msg) >= 2:
            content = msg[1]
        elif isinstance(msg, dict):
            content = msg.get("content")
        else:
            content = getattr(msg, "content", None)

        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") in {"image_url", "image", "media"}:
                    return True
    return False


def strip_multimodal_blocks(messages: Any) -> Any:
    """Fallback sanitizer when a text-only model is used with zero Vision keys configured."""
    if not isinstance(messages, list):
        return messages
    cleaned_msgs: List[Any] = []
    for msg in messages:
        if isinstance(msg, (tuple, list)) and len(msg) >= 2 and isinstance(msg[1], list):
            text_parts = [
                str(p.get("text") or "")
                for p in msg[1]
                if isinstance(p, dict) and p.get("type") == "text"
            ]
            joined = "\n".join(t for t in text_parts if t).strip()
            cleaned_msgs.append((msg[0], joined))
        elif isinstance(msg, dict) and isinstance(msg.get("content"), list):
            text_parts = [
                str(p.get("text") or "")
                for p in msg["content"]
                if isinstance(p, dict) and p.get("type") == "text"
            ]
            cleaned_msgs.append({**msg, "content": "\n".join(t for t in text_parts if t).strip()})
        else:
            cleaned_msgs.append(msg)
    return cleaned_msgs


class KeyRuntimeSlot:
    """Per-key rate limiter, in-flight tracker, health state, and cached SDK clients."""

    def __init__(
        self,
        *,
        key_id: str,
        provider: str,
        api_key: str,
        label: str = "",
        source: str = "ui",
        enabled: bool = True,
        max_rpm: int = 0,
        clock_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.key_id = key_id
        self.provider = provider
        self.api_key = api_key
        self.masked_key = mask_api_key(api_key)
        self.label = label
        self.source = source
        self.enabled = bool(enabled)
        self._clock = clock_fn
        self.limiter = SlidingWindowRateLimiter(
            max_rpm=max_rpm,
            clock_fn=clock_fn,
            sleep_fn=sleep_fn,
        )
        self.in_flight: int = 0
        self.total_calls: int = 0
        self.total_errors: int = 0
        self.status: str = "healthy"  # healthy | cooldown | daily_exhausted | invalid
        self.disabled_until: float = 0.0
        self.last_error: str = ""
        self.last_used_at: float = 0.0
        self._model_cache: Dict[Tuple[Any, ...], Any] = {}
        self._genai_client: Any = None

    def is_usable_now(self, now: float) -> Tuple[bool, float]:
        """Return (can_use, wait_seconds_before_ready)."""
        if not self.enabled or self.status == "invalid":
            return (False, float("inf"))
        if self.status == "daily_exhausted":
            if now < self.disabled_until:
                return (False, float("inf"))
            self.status = "healthy"
            self.last_error = ""

        snap = self.limiter.snapshot()
        cd_rem = float(snap.get("cooldown_remaining_s") or 0.0)
        if cd_rem <= 0.0 and self.status == "cooldown":
            self.status = "healthy"
        return (True, cd_rem)

    def mark_success(self, now: float) -> None:
        self.status = "healthy"
        self.last_error = ""
        self.last_used_at = now

    def mark_cooldown(self, wait_s: float, err_msg: str) -> None:
        self.status = "cooldown"
        self.last_error = err_msg[:220]
        self.total_errors += 1
        self.limiter.notify_rate_limited(wait_s)

    def mark_daily_exhausted(self, now: float, err_msg: str) -> None:
        self.status = "daily_exhausted"
        self.disabled_until = now + 3600.0
        self.last_error = err_msg[:220]
        self.total_errors += 1

    def mark_invalid(self, err_msg: str) -> None:
        self.status = "invalid"
        self.last_error = err_msg[:220]
        self.total_errors += 1

    def reset_health(self) -> None:
        self.status = "healthy"
        self.disabled_until = 0.0
        self.last_error = ""
        self.limiter.notify_rate_limited(0.0)

    def to_public_dict(self, now: float) -> Dict[str, Any]:
        snap = self.limiter.snapshot()
        cd_rem = float(snap.get("cooldown_remaining_s") or 0.0)
        effective_status = self.status
        if effective_status == "daily_exhausted" and now >= self.disabled_until:
            effective_status = "healthy"
        elif cd_rem > 0.0 and effective_status == "healthy":
            effective_status = "cooldown"
        elif cd_rem <= 0.0 and effective_status == "cooldown":
            effective_status = "healthy"
        if not self.enabled:
            effective_status = "disabled"

        return {
            "key_id": self.key_id,
            "provider": self.provider,
            "masked_key": self.masked_key,
            "label": self.label,
            "source": self.source,
            "enabled": self.enabled,
            "status": effective_status,
            "cooldown_remaining_s": round(cd_rem, 1),
            "in_flight": self.in_flight,
            "recent_requests_60s": snap.get("recent_requests_60s", 0),
            "max_rpm": snap.get("max_rpm", 0),
            "total_calls": self.total_calls,
            "total_errors": self.total_errors,
            "last_error": self.last_error,
        }


def build_raw_langchain_model(
    *,
    provider: str,
    model_name: str,
    api_key: str,
    base_url: str = "",
    temperature: float = 0.2,
    max_tokens: int = 2048,
    top_p: float = 0.7,
    json_mode: bool = False,
) -> Any:
    """Instantiate an unwrapped single-attempt LangChain chat model for a specific key."""
    prov = normalize_provider(provider)
    if prov == "ollama":
        from langchain_openai import ChatOpenAI

        extra: Dict[str, Any] = {}
        if json_mode:
            extra["model_kwargs"] = {"response_format": {"type": "json_object"}}
        return ChatOpenAI(
            base_url=base_url or getattr(settings, "llm_base_url", "http://localhost:11434/v1"),
            api_key="not-needed",
            model=model_name,
            temperature=temperature,
            top_p=top_p,
            max_tokens=max_tokens,
            max_retries=0,
            **extra,
        )

    if prov == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        extra_g: Dict[str, Any] = {}
        if json_mode:
            extra_g["response_mime_type"] = "application/json"
        return ChatGoogleGenerativeAI(
            google_api_key=api_key,
            model=model_name,
            temperature=temperature,
            max_output_tokens=max_tokens,
            max_retries=0,
            timeout=25,
            **extra_g,
        )

    if prov == "openai":
        from langchain_openai import ChatOpenAI

        extra_o: Dict[str, Any] = {}
        if json_mode:
            extra_o["model_kwargs"] = {"response_format": {"type": "json_object"}}
        # Reasoning o-series models reject non-default temperature/top_p in some endpoints
        is_reasoning = model_name.strip().lower().startswith(("o1", "o3", "o4"))
        if is_reasoning:
            return ChatOpenAI(
                api_key=api_key,
                model=model_name,
                max_completion_tokens=max_tokens,
                max_retries=0,
                **extra_o,
            )
        return ChatOpenAI(
            api_key=api_key,
            model=model_name,
            temperature=temperature,
            max_tokens=max_tokens,
            max_retries=0,
            **extra_o,
        )

    if prov == "deepseek":
        from langchain_openai import ChatOpenAI

        ds_base = PROVIDER_CATALOG["deepseek"]["base_url"]
        extra_ds: Dict[str, Any] = {}
        if json_mode and "reasoner" not in model_name.lower():
            extra_ds["model_kwargs"] = {"response_format": {"type": "json_object"}}
        return ChatOpenAI(
            base_url=ds_base,
            api_key=api_key,
            model=model_name,
            temperature=temperature,
            max_tokens=max_tokens,
            max_retries=0,
            **extra_ds,
        )

    if prov == "claude":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            anthropic_api_key=api_key,
            model_name=model_name,
            temperature=temperature,
            max_tokens=max_tokens,
            max_retries=0,
        )

    if prov == "groq":
        from langchain_groq import ChatGroq

        extra_gr: Dict[str, Any] = {}
        if json_mode:
            extra_gr["model_kwargs"] = {"response_format": {"type": "json_object"}}
        return ChatGroq(
            groq_api_key=api_key,
            model_name=model_name,
            temperature=temperature,
            max_tokens=max_tokens,
            max_retries=0,
            **extra_gr,
        )

    raise ValueError(f"Unsupported LLM provider: {provider}")


class KeyPoolManager:
    """Thread-safe multi-provider API key pool with persistent local storage and parallel dispatch."""

    def __init__(
        self,
        *,
        storage_path: Optional[Path] = None,
        load_env: bool = True,
        clock_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._lock = threading.RLock()
        self._clock = clock_fn
        self._sleep = sleep_fn
        data_dir = Path(getattr(settings, "local_data_dir", "data") or "data")
        self._storage_path = storage_path or (data_dir / "llm_settings.json")
        self._rr_cursor: Dict[str, int] = {}

        default_prov = normalize_provider(getattr(settings, "llm_provider", "gemini") or "gemini")
        raw_env_mod = str(getattr(settings, "llm_model_name", "") or "").strip()
        upgraded_mod = LEGACY_MODEL_UPGRADES.get(raw_env_mod, raw_env_mod)
        default_mod = upgraded_mod or PROVIDER_CATALOG[default_prov]["default_model"]

        self.active_provider: str = default_prov
        self.active_model: str = default_mod
        self.split_roles_enabled: bool = False
        self.ingestion_provider: str = default_prov
        self.ingestion_model: str = default_mod
        self.vision_fallback_enabled: bool = True
        self.per_key_rpm_overrides: Dict[str, Optional[int]] = {}
        self.max_parallel_workers: Optional[int] = None
        self._disabled_env_key_ids: set[str] = set()
        self._removed_env_key_ids: set[str] = set()
        self._slots: Dict[str, List[KeyRuntimeSlot]] = {p: [] for p in PROVIDER_CATALOG}

        if getattr(settings, "llm_max_rpm", None) is not None:
            self.per_key_rpm_overrides[default_prov] = int(settings.llm_max_rpm)

        if load_env:
            self._bootstrap_from_env()
        self._load_persisted_file()
        self._sync_slot_rpms()

    def _effective_per_key_rpm(self, provider: str) -> int:
        prov = normalize_provider(provider)
        override = self.per_key_rpm_overrides.get(prov)
        if override is not None:
            return max(0, int(override))
        return int(PROVIDER_CATALOG[prov].get("default_per_key_rpm", 0))

    def _sync_slot_rpms(self) -> None:
        for prov, slots in self._slots.items():
            rpm = self._effective_per_key_rpm(prov)
            for s in slots:
                s.limiter.configure(max_rpm=rpm)

    def _bootstrap_from_env(self) -> None:
        env_sources = {
            "gemini": [
                getattr(settings, "google_api_key", ""),
                os.environ.get("GOOGLE_API_KEYS", ""),
                os.environ.get("GEMINI_API_KEY", ""),
            ],
            "openai": [
                getattr(settings, "openai_api_key", ""),
                os.environ.get("OPENAI_API_KEYS", ""),
            ],
            "claude": [
                getattr(settings, "anthropic_api_key", ""),
                os.environ.get("ANTHROPIC_API_KEY", ""),
                os.environ.get("ANTHROPIC_API_KEYS", ""),
                os.environ.get("CLAUDE_API_KEY", ""),
            ],
            "deepseek": [
                getattr(settings, "deepseek_api_key", ""),
                os.environ.get("DEEPSEEK_API_KEY", ""),
                os.environ.get("DEEPSEEK_API_KEYS", ""),
            ],
            "groq": [
                getattr(settings, "groq_api_key", ""),
                os.environ.get("GROQ_API_KEYS", ""),
            ],
        }
        for prov, raw_list in env_sources.items():
            keys = parse_raw_keys_input(raw_list)
            for idx, k in enumerate(keys):
                if k == "not-needed":
                    continue
                self._upsert_slot_locked(
                    provider=prov,
                    api_key=k,
                    label=f".env #{idx + 1}" if len(keys) > 1 else ".env",
                    source="env",
                    enabled=True,
                )

    def _upsert_slot_locked(
        self,
        *,
        provider: str,
        api_key: str,
        label: str = "",
        source: str = "ui",
        enabled: bool = True,
    ) -> KeyRuntimeSlot:
        prov = normalize_provider(provider)
        clean_key = api_key.strip()
        kid = make_key_id(clean_key)
        existing = next((s for s in self._slots[prov] if s.key_id == kid), None)
        if existing is not None:
            if label and (not existing.label or existing.source == "env"):
                existing.label = label
            existing.enabled = bool(enabled)
            return existing

        slot = KeyRuntimeSlot(
            key_id=kid,
            provider=prov,
            api_key=clean_key,
            label=label,
            source=source,
            enabled=enabled,
            max_rpm=self._effective_per_key_rpm(prov),
            clock_fn=self._clock,
            sleep_fn=self._sleep,
        )
        self._slots[prov].append(slot)
        return slot

    def _load_persisted_file(self) -> None:
        if not self._storage_path.exists():
            return
        try:
            data = json.loads(self._storage_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return
            if data.get("active_provider"):
                self.active_provider = normalize_provider(data["active_provider"])
            if data.get("active_model"):
                self.active_model = str(data["active_model"]).strip()
            if "split_roles_enabled" in data:
                self.split_roles_enabled = bool(data["split_roles_enabled"])
            if data.get("ingestion_provider"):
                self.ingestion_provider = normalize_provider(data["ingestion_provider"])
            if data.get("ingestion_model"):
                self.ingestion_model = str(data["ingestion_model"]).strip()
            if "vision_fallback_enabled" in data:
                self.vision_fallback_enabled = bool(data["vision_fallback_enabled"])
            if isinstance(data.get("per_key_rpm_overrides"), dict):
                for k, v in data["per_key_rpm_overrides"].items():
                    pk = normalize_provider(k)
                    self.per_key_rpm_overrides[pk] = None if v is None else max(0, int(v))
            if "max_parallel_workers" in data:
                mpw = data["max_parallel_workers"]
                self.max_parallel_workers = None if mpw in (None, "", 0) else max(1, min(16, int(mpw)))

            self._disabled_env_key_ids = set(data.get("disabled_env_key_ids") or [])
            self._removed_env_key_ids = set(data.get("removed_env_key_ids") or [])

            for prov in list(self._slots.keys()):
                self._slots[prov] = [
                    s for s in self._slots[prov] if s.key_id not in self._removed_env_key_ids
                ]
                for s in self._slots[prov]:
                    if s.key_id in self._disabled_env_key_ids:
                        s.enabled = False

            saved_keys = data.get("keys") or {}
            if isinstance(saved_keys, dict):
                for prov_raw, items in saved_keys.items():
                    prov = normalize_provider(prov_raw)
                    if not isinstance(items, list):
                        continue
                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        raw_k = str(item.get("api_key") or "").strip()
                        if not raw_k:
                            continue
                        self._upsert_slot_locked(
                            provider=prov,
                            api_key=raw_k,
                            label=str(item.get("label") or "").strip(),
                            source=str(item.get("source") or "ui"),
                            enabled=bool(item.get("enabled", True)),
                        )
        except Exception as exc:
            logger.warning("[KeyPoolManager] Failed to load %s: %s", self._storage_path, exc)

    def _save_persisted_file_locked(self) -> None:
        try:
            self._storage_path.parent.mkdir(parents=True, exist_ok=True)
            ui_keys: Dict[str, List[Dict[str, Any]]] = {}
            for prov, slots in self._slots.items():
                ui_items = [
                    {
                        "key_id": s.key_id,
                        "api_key": s.api_key,
                        "label": s.label,
                        "source": s.source,
                        "enabled": s.enabled,
                    }
                    for s in slots
                    if s.source != "env"
                ]
                if ui_items:
                    ui_keys[prov] = ui_items

            payload = {
                "active_provider": self.active_provider,
                "active_model": self.active_model,
                "split_roles_enabled": self.split_roles_enabled,
                "ingestion_provider": self.ingestion_provider,
                "ingestion_model": self.ingestion_model,
                "vision_fallback_enabled": self.vision_fallback_enabled,
                "per_key_rpm_overrides": self.per_key_rpm_overrides,
                "max_parallel_workers": self.max_parallel_workers,
                "disabled_env_key_ids": sorted(self._disabled_env_key_ids),
                "removed_env_key_ids": sorted(self._removed_env_key_ids),
                "keys": ui_keys,
            }
            tmp_path = self._storage_path.with_suffix(".tmp")
            tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp_path.replace(self._storage_path)
        except Exception as exc:
            logger.warning("[KeyPoolManager] Failed to save %s: %s", self._storage_path, exc)

    def resolve_role_target(self, role: str = "learning") -> Tuple[str, str]:
        with self._lock:
            if role == "ingestion" and self.split_roles_enabled and self.ingestion_provider and self.ingestion_model:
                return (self.ingestion_provider, self.ingestion_model)
            return (self.active_provider, self.active_model)

    def count_usable_keys(self, provider: Optional[str] = None) -> int:
        with self._lock:
            prov = normalize_provider(provider or self.active_provider)
            if not PROVIDER_CATALOG[prov]["requires_key"]:
                return 1
            now = float(self._clock())
            return sum(1 for s in self._slots[prov] if s.is_usable_now(now)[0])

    def aggregate_effective_rpm(self, provider: Optional[str] = None) -> int:
        """Total pooled RPM across all usable keys for ``provider`` (0 means unlimited)."""
        with self._lock:
            prov = normalize_provider(provider or self.active_provider)
            per_key = self._effective_per_key_rpm(prov)
            if per_key <= 0:
                return 0
            usable = max(1, self.count_usable_keys(prov))
            return per_key * usable

    def resolve_parallel_workers(self, window_count: int) -> Optional[int]:
        """Return explicit or multi-key scaled worker count, or None to use single-key baseline."""
        if window_count <= 1:
            return 1
        with self._lock:
            if self.max_parallel_workers is not None and self.max_parallel_workers > 0:
                return min(self.max_parallel_workers, window_count)
            prov, _ = self.resolve_role_target("ingestion")
            usable = self.count_usable_keys(prov)
            if usable <= 1:
                return None
            per_key = self._effective_per_key_rpm(prov)
            if per_key <= 0:
                return min(max(4, usable * 2), 8, window_count)
            pooled_rpm = per_key * usable
            scaled = max(usable, pooled_rpm // 10)
            return min(max(2, scaled), 8, window_count)

    def add_keys(self, provider: str, raw_keys: Any, label_prefix: str = "") -> List[Dict[str, Any]]:
        prov = normalize_provider(provider)
        parsed = parse_raw_keys_input(raw_keys)
        if not parsed:
            return []
        with self._lock:
            now = float(self._clock())
            added: List[KeyRuntimeSlot] = []
            base_idx = len(self._slots[prov]) + 1
            for offset, k in enumerate(parsed):
                kid = make_key_id(k)
                self._removed_env_key_ids.discard(kid)
                self._disabled_env_key_ids.discard(kid)
                lbl = (
                    f"{label_prefix.strip()} #{offset + 1}"
                    if label_prefix.strip() and len(parsed) > 1
                    else (label_prefix.strip() or f"Key #{base_idx + offset}")
                )
                slot = self._upsert_slot_locked(
                    provider=prov,
                    api_key=k,
                    label=lbl,
                    source="ui",
                    enabled=True,
                )
                slot.reset_health()
                added.append(slot)
            self._save_persisted_file_locked()
            return [s.to_public_dict(now) for s in added]

    def toggle_key(self, provider: str, key_id: str, enabled: bool) -> bool:
        prov = normalize_provider(provider)
        with self._lock:
            target = next((s for s in self._slots[prov] if s.key_id == key_id), None)
            if target is None:
                return False
            target.enabled = bool(enabled)
            if enabled:
                target.reset_health()
            if target.source == "env":
                if enabled:
                    self._disabled_env_key_ids.discard(key_id)
                else:
                    self._disabled_env_key_ids.add(key_id)
            self._save_persisted_file_locked()
            return True

    def remove_key(self, provider: str, key_id: str) -> bool:
        prov = normalize_provider(provider)
        with self._lock:
            target = next((s for s in self._slots[prov] if s.key_id == key_id), None)
            if target is None:
                return False
            self._slots[prov] = [s for s in self._slots[prov] if s.key_id != key_id]
            if target.source == "env":
                self._removed_env_key_ids.add(key_id)
            self._disabled_env_key_ids.discard(key_id)
            self._save_persisted_file_locked()
            return True

    def reset_key_health(self, provider: str, key_id: str) -> bool:
        prov = normalize_provider(provider)
        with self._lock:
            target = next((s for s in self._slots[prov] if s.key_id == key_id), None)
            if target is None:
                return False
            target.reset_health()
            return True

    def update_preferences(
        self,
        *,
        active_provider: Optional[str] = None,
        active_model: Optional[str] = None,
        split_roles_enabled: Optional[bool] = None,
        ingestion_provider: Optional[str] = None,
        ingestion_model: Optional[str] = None,
        vision_fallback_enabled: Optional[bool] = None,
        per_key_rpm: Optional[int] = -1,
        per_key_rpm_provider: Optional[str] = None,
        max_parallel_workers: Optional[int] = -1,
    ) -> Dict[str, Any]:
        with self._lock:
            if active_provider is not None:
                self.active_provider = normalize_provider(active_provider)
                if not active_model:
                    cat_models = PROVIDER_CATALOG[self.active_provider]["models"]
                    if self.active_model not in cat_models:
                        self.active_model = PROVIDER_CATALOG[self.active_provider]["default_model"]
            if active_model is not None and str(active_model).strip():
                self.active_model = str(active_model).strip()
            if split_roles_enabled is not None:
                self.split_roles_enabled = bool(split_roles_enabled)
            if ingestion_provider is not None:
                self.ingestion_provider = normalize_provider(ingestion_provider)
            if ingestion_model is not None and str(ingestion_model).strip():
                self.ingestion_model = str(ingestion_model).strip()
            if vision_fallback_enabled is not None:
                self.vision_fallback_enabled = bool(vision_fallback_enabled)
            if per_key_rpm != -1:
                target_p = normalize_provider(per_key_rpm_provider or self.active_provider)
                self.per_key_rpm_overrides[target_p] = (
                    None if per_key_rpm is None or per_key_rpm < 0 else int(per_key_rpm)
                )
                self._sync_slot_rpms()
            if max_parallel_workers != -1:
                self.max_parallel_workers = (
                    None
                    if max_parallel_workers is None or max_parallel_workers <= 0
                    else max(1, min(16, int(max_parallel_workers)))
                )
            self._save_persisted_file_locked()
            return self.get_public_state()

    def _select_slot_locked(
        self,
        provider: str,
        excluded_ids: set[str],
    ) -> Optional[KeyRuntimeSlot]:
        """Pick the least-loaded ready key (or soonest cooldown recovery) with round-robin tie-breaking."""
        prov = normalize_provider(provider)
        slots = self._slots.get(prov) or []
        if not slots:
            return None

        now = float(self._clock())
        n = len(slots)
        start_cursor = self._rr_cursor.get(prov, 0) % n

        candidates: List[Tuple[Tuple[float, int, int, int], int, KeyRuntimeSlot]] = []
        fallback_cd: List[Tuple[float, int, KeyRuntimeSlot]] = []

        for offset in range(n):
            idx = (start_cursor + offset) % n
            slot = slots[idx]
            if slot.key_id in excluded_ids:
                continue
            usable, cd_wait = slot.is_usable_now(now)
            if not usable:
                continue
            snap = slot.limiter.snapshot()
            recent_60s = int(snap.get("recent_requests_60s") or 0)
            max_rpm = int(snap.get("max_rpm") or 0)
            at_window_cap = 1 if (max_rpm > 0 and recent_60s >= max_rpm) else 0
            if cd_wait > 0.0:
                fallback_cd.append((cd_wait, offset, slot))
            else:
                score = (float(at_window_cap), slot.in_flight, recent_60s, offset)
                candidates.append((score, idx, slot))

        if candidates:
            candidates.sort(key=lambda item: item[0])
            _, chosen_idx, chosen = candidates[0]
            self._rr_cursor[prov] = (chosen_idx + 1) % n
            return chosen

        if fallback_cd:
            fallback_cd.sort(key=lambda item: (item[0], item[1]))
            chosen = fallback_cd[0][2]
            return chosen

        return None

    def pick_vision_fallback_provider(self) -> Optional[Tuple[str, str]]:
        """Return (provider, default_vision_model) with at least one usable key, or None."""
        with self._lock:
            if not self.vision_fallback_enabled:
                return None
            for v_prov in VISION_FALLBACK_ORDER:
                if self.count_usable_keys(v_prov) > 0:
                    return (v_prov, PROVIDER_CATALOG[v_prov]["default_model"])
            return None

    def execute_with_pool(
        self,
        provider: str,
        call_with_slot: Callable[[KeyRuntimeSlot], T],
        *,
        op_name: str = "pooled_llm",
        max_retries: Optional[int] = None,
        jitter_fn: Optional[Callable[[], float]] = None,
    ) -> T:
        """Execute ``call_with_slot`` rotating across healthy keys immediately on 429/401."""
        prov = normalize_provider(provider)
        retries = int(getattr(settings, "llm_max_retries", 3)) if max_retries is None else max(0, int(max_retries))
        jitter_source = jitter_fn or (lambda: random.uniform(0.15, 0.55))

        if not PROVIDER_CATALOG[prov]["requires_key"]:
            dummy_slot = KeyRuntimeSlot(
                key_id="k_local_ollama",
                provider=prov,
                api_key="not-needed",
                label="Local",
                source="local",
                max_rpm=self._effective_per_key_rpm(prov),
                clock_fn=self._clock,
                sleep_fn=self._sleep,
            )
            return call_with_slot(dummy_slot)

        tried_failed_keys: set[str] = set()
        with self._lock:
            total_slots = len(self._slots.get(prov) or [])
        if total_slots == 0:
            raise ValueError(
                f"Chưa có API Key cho {PROVIDER_CATALOG[prov]['label']}. "
                f"Hãy mở mục AI Model & Keys trên thanh công cụ để thêm key."
            )

        max_attempts = max(retries + 1, min(total_slots + retries, 10))
        last_exc: Optional[BaseException] = None

        for attempt in range(max_attempts):
            with self._lock:
                slot = self._select_slot_locked(prov, tried_failed_keys)
                if slot is None and tried_failed_keys:
                    # All distinct keys were tried once; allow retrying cooldown keys if attempts remain
                    tried_failed_keys.clear()
                    slot = self._select_slot_locked(prov, set())
                if slot is None:
                    break
                slot.in_flight += 1
                slot.total_calls += 1

            try:
                slot.limiter.acquire()
                result = call_with_slot(slot)
                with self._lock:
                    slot.mark_success(float(self._clock()))
                return result
            except Exception as exc:
                last_exc = exc
                now = float(self._clock())
                if is_auth_key_error(exc):
                    with self._lock:
                        slot.mark_invalid(str(exc))
                        tried_failed_keys.add(slot.key_id)
                    logger.warning("[KeyPool] Key %s (%s) invalid (401/403); rotating immediately.", slot.masked_key, prov)
                    continue

                if is_daily_or_billing_error(exc):
                    with self._lock:
                        slot.mark_daily_exhausted(now, str(exc))
                        tried_failed_keys.add(slot.key_id)
                    logger.warning("[KeyPool] Key %s (%s) hit daily/billing quota; rotating immediately.", slot.masked_key, prov)
                    continue

                retryable, is_quota_429 = is_transient_llm_error(exc)
                if not retryable:
                    with self._lock:
                        slot.total_errors += 1
                        slot.last_error = str(exc)[:220]
                    raise

                slot.limiter.record_retry()
                jitter = max(0.0, float(jitter_source()))
                if is_quota_429:
                    parsed = parse_retry_delay_seconds(exc)
                    wait_s = min(90.0, max(2.0, (parsed + 1.0) if parsed is not None else 15.0)) + jitter
                    with self._lock:
                        slot.mark_cooldown(wait_s, str(exc))
                        tried_failed_keys.add(slot.key_id)
                        other_ready = self._select_slot_locked(prov, tried_failed_keys)
                    if other_ready is not None:
                        logger.info(
                            "[KeyPool] %s hit 429 on %s; failing over immediately to %s",
                            op_name,
                            slot.masked_key,
                            other_ready.masked_key,
                        )
                        continue
                    if attempt >= max_attempts - 1:
                        raise
                else:
                    wait_s = min(20.0, 1.5 * (2 ** min(attempt, 3))) + jitter
                    with self._lock:
                        slot.mark_cooldown(max(15.0, wait_s), str(exc))
                        tried_failed_keys.add(slot.key_id)
                        other_ready = self._select_slot_locked(prov, tried_failed_keys)
                    if other_ready is not None:
                        logger.info(
                            "[KeyPool] %s hit transient error on %s; failing over immediately to %s",
                            op_name,
                            slot.masked_key,
                            other_ready.masked_key,
                        )
                        continue
                    if attempt >= max_attempts - 1:
                        raise
                    slot.limiter.sleep(wait_s)
            finally:
                with self._lock:
                    slot.in_flight = max(0, slot.in_flight - 1)

        if last_exc is not None:
            raise last_exc
        raise ValueError(
            f"Không còn API Key khả dụng cho {PROVIDER_CATALOG[prov]['label']} (các key đang tắt, hết hạn mức ngày hoặc không hợp lệ)."
        )

    def execute_gemini_genai(
        self,
        fn_with_client_and_model: Callable[[Any, str], T],
        *,
        preferred_model: Optional[str] = None,
        allow_when_not_active: bool = True,
        op_name: str = "gemini_vision",
    ) -> Optional[T]:
        """Execute a ``google.genai`` SDK call using the rotating Gemini key pool."""
        with self._lock:
            if self.active_provider != "gemini" and not (allow_when_not_active and self.vision_fallback_enabled):
                return None
            if self.count_usable_keys("gemini") <= 0:
                return None
            model_name = (
                preferred_model
                or (self.active_model if self.active_provider == "gemini" else "")
                or PROVIDER_CATALOG["gemini"]["default_model"]
            )

        def _invoke_slot(slot: KeyRuntimeSlot) -> T:
            if slot._genai_client is None:
                from google import genai
                from google.genai import types

                try:
                    slot._genai_client = genai.Client(
                        api_key=slot.api_key,
                        http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)),
                    )
                except TypeError:
                    slot._genai_client = genai.Client(api_key=slot.api_key)
            return fn_with_client_and_model(slot._genai_client, model_name)

        return self.execute_with_pool("gemini", _invoke_slot, op_name=op_name)

    def test_connection(
        self,
        *,
        provider: Optional[str] = None,
        model_name: Optional[str] = None,
        raw_api_key: Optional[str] = None,
        key_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Run a lightweight live connectivity ping for a specific key or active pool."""
        prov = normalize_provider(provider or self.active_provider)
        mod = (model_name or "").strip() or (
            self.active_model if prov == self.active_provider else PROVIDER_CATALOG[prov]["default_model"]
        )
        t0 = time.perf_counter()

        try:
            if raw_api_key and raw_api_key.strip():
                llm = build_raw_langchain_model(
                    provider=prov,
                    model_name=mod,
                    api_key=raw_api_key.strip(),
                    temperature=0.0,
                    max_tokens=16,
                )
                res = llm.invoke("Reply with OK")
                ms = round((time.perf_counter() - t0) * 1000)
                return {
                    "ok": True,
                    "provider": prov,
                    "model": mod,
                    "latency_ms": ms,
                    "reply": str(getattr(res, "content", res))[:80],
                }

            if key_id:
                with self._lock:
                    slot = next((s for s in self._slots.get(prov, []) if s.key_id == key_id), None)
                if slot is None:
                    return {"ok": False, "provider": prov, "model": mod, "error": "Không tìm thấy key_id."}
                llm = build_raw_langchain_model(
                    provider=prov,
                    model_name=mod,
                    api_key=slot.api_key,
                    temperature=0.0,
                    max_tokens=16,
                )
                try:
                    res = llm.invoke("Reply with OK")
                    with self._lock:
                        slot.mark_success(float(self._clock()))
                    ms = round((time.perf_counter() - t0) * 1000)
                    return {
                        "ok": True,
                        "provider": prov,
                        "model": mod,
                        "key_id": key_id,
                        "latency_ms": ms,
                        "reply": str(getattr(res, "content", res))[:80],
                    }
                except Exception as exc:
                    with self._lock:
                        if is_auth_key_error(exc):
                            slot.mark_invalid(str(exc))
                        elif is_daily_or_billing_error(exc):
                            slot.mark_daily_exhausted(float(self._clock()), str(exc))
                        else:
                            slot.total_errors += 1
                            slot.last_error = str(exc)[:220]
                    raise

            def _ping_pool(slot: KeyRuntimeSlot) -> Tuple[str, str]:
                llm = build_raw_langchain_model(
                    provider=prov,
                    model_name=mod,
                    api_key=slot.api_key,
                    temperature=0.0,
                    max_tokens=16,
                )
                res = llm.invoke("Reply with OK")
                return slot.masked_key, str(getattr(res, "content", res))[:80]

            used_mask, reply = self.execute_with_pool(prov, _ping_pool, op_name="test_connection")
            ms = round((time.perf_counter() - t0) * 1000)
            return {
                "ok": True,
                "provider": prov,
                "model": mod,
                "masked_key": used_mask,
                "latency_ms": ms,
                "reply": reply,
            }
        except Exception as exc:
            ms = round((time.perf_counter() - t0) * 1000)
            return {
                "ok": False,
                "provider": prov,
                "model": mod,
                "latency_ms": ms,
                "error": str(exc)[:300],
            }

    def snapshot_telemetry(self) -> Dict[str, Any]:
        """Return aggregate rate-limiter telemetry compatible with /api/health."""
        with self._lock:
            now = float(self._clock())
            prov = self.active_provider
            slots = self._slots.get(prov) or []
            usable_slots = [s for s in slots if s.is_usable_now(now)[0]]
            per_key_rpm = self._effective_per_key_rpm(prov)
            pooled_rpm = per_key_rpm * len(usable_slots) if per_key_rpm > 0 else 0
            recent_60s = sum(int(s.limiter.snapshot().get("recent_requests_60s") or 0) for s in slots)
            total_acquired = sum(int(s.limiter.snapshot().get("total_acquired") or 0) for s in slots)
            total_retries = sum(int(s.limiter.snapshot().get("total_retries") or 0) for s in slots)
            total_waits = sum(int(s.limiter.snapshot().get("total_rate_limit_waits") or 0) for s in slots)
            in_flight = sum(s.in_flight for s in slots)
            min_cd = (
                min((float(s.limiter.snapshot().get("cooldown_remaining_s") or 0.0) for s in usable_slots), default=0.0)
                if usable_slots
                else 0.0
            )
            return {
                "provider": prov,
                "model": self.active_model,
                "total_keys": len(slots),
                "usable_keys": len(usable_slots),
                "in_flight": in_flight,
                "per_key_rpm": per_key_rpm,
                "max_rpm": pooled_rpm,
                "burst_allowance": min(max(3, len(usable_slots) * 3), pooled_rpm) if pooled_rpm > 0 else 0,
                "recent_requests_60s": recent_60s,
                "cooldown_remaining_s": round(min_cd, 2),
                "total_acquired": total_acquired,
                "total_retries": total_retries,
                "total_rate_limit_waits": total_waits,
            }

    def get_public_state(self) -> Dict[str, Any]:
        with self._lock:
            now = float(self._clock())
            providers_out: List[Dict[str, Any]] = []
            keys_by_provider: Dict[str, List[Dict[str, Any]]] = {}
            for prov, meta in PROVIDER_CATALOG.items():
                p_slots = self._slots.get(prov) or []
                pub_slots = [s.to_public_dict(now) for s in p_slots]
                keys_by_provider[prov] = pub_slots
                usable_cnt = sum(1 for s in p_slots if s.is_usable_now(now)[0])
                providers_out.append({
                    **meta,
                    "effective_per_key_rpm": self._effective_per_key_rpm(prov),
                    "custom_per_key_rpm": self.per_key_rpm_overrides.get(prov),
                    "total_keys": len(p_slots),
                    "usable_keys": usable_cnt if meta["requires_key"] else 1,
                })

            return {
                "active_provider": self.active_provider,
                "active_model": self.active_model,
                "split_roles_enabled": self.split_roles_enabled,
                "ingestion_provider": self.ingestion_provider,
                "ingestion_model": self.ingestion_model,
                "vision_fallback_enabled": self.vision_fallback_enabled,
                "max_parallel_workers": self.max_parallel_workers,
                "effective_parallel_workers": self.resolve_parallel_workers(8) or 1,
                "telemetry": self.snapshot_telemetry(),
                "providers": providers_out,
                "keys": keys_by_provider,
            }


class RotatingLLMProxy:
    """Dynamic role-aware LangChain proxy dispatching across KeyPoolManager with Vision fallback."""

    def __init__(
        self,
        pool: KeyPoolManager,
        *,
        role: str = "learning",
        temperature: float = 0.3,
        max_tokens: int = 2048,
        top_p: float = 0.7,
        json_mode: bool = False,
        transform_fn: Optional[Callable[[Any], Any]] = None,
    ) -> None:
        self._pool = pool
        self._role = role
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._top_p = top_p
        self._json_mode = json_mode
        self._transform_fn = transform_fn

    def _get_or_build_slot_model(
        self,
        slot: KeyRuntimeSlot,
        provider: str,
        model_name: str,
    ) -> Any:
        cache_key = (provider, model_name, self._temperature, self._max_tokens, self._top_p, self._json_mode)
        cached = slot._model_cache.get(cache_key)
        if cached is None:
            cached = build_raw_langchain_model(
                provider=provider,
                model_name=model_name,
                api_key=slot.api_key,
                temperature=self._temperature,
                max_tokens=self._max_tokens,
                top_p=self._top_p,
                json_mode=self._json_mode,
            )
            slot._model_cache[cache_key] = cached
        return self._transform_fn(cached) if self._transform_fn is not None else cached

    def _resolve_execution_target(self, input_payload: Any) -> Tuple[str, str, Any]:
        prov, mod = self._pool.resolve_role_target(self._role)
        model_supports_vision = bool(PROVIDER_CATALOG[prov]["supports_vision"]) and not (
            prov == "deepseek" and "pro" in mod.lower()
        )
        if has_multimodal_payload(input_payload) and not model_supports_vision:
            if prov == "deepseek" and self._pool.count_usable_keys("deepseek") > 0:
                return ("deepseek", "deepseek-flash", input_payload)
            fb = self._pool.pick_vision_fallback_provider()
            if fb is not None:
                return (fb[0], fb[1], input_payload)
            return (prov, mod, strip_multimodal_blocks(input_payload))
        return (prov, mod, input_payload)

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        prov, mod, effective_input = self._resolve_execution_target(input)

        def _call(slot: KeyRuntimeSlot) -> Any:
            model = self._get_or_build_slot_model(slot, prov, mod)
            if config is not None:
                return model.invoke(effective_input, config=config, **kwargs)
            return model.invoke(effective_input, **kwargs)

        return self._pool.execute_with_pool(
            prov,
            _call,
            op_name=f"{prov}:{mod}.{self._role}.invoke",
        )

    def stream(self, input: Any, config: Any = None, **kwargs: Any) -> Iterable[Any]:
        prov, mod, effective_input = self._resolve_execution_target(input)

        def _open_and_prime(slot: KeyRuntimeSlot) -> Tuple[Optional[Any], Any, bool]:
            model = self._get_or_build_slot_model(slot, prov, mod)
            iterator = iter(
                model.stream(effective_input, config=config, **kwargs)
                if config is not None
                else model.stream(effective_input, **kwargs)
            )
            try:
                first_chunk = next(iterator)
                return first_chunk, iterator, True
            except StopIteration:
                return None, iterator, False

        first_chunk, iterator, has_first = self._pool.execute_with_pool(
            prov,
            _open_and_prime,
            op_name=f"{prov}:{mod}.{self._role}.stream",
        )
        if not has_first:
            return
        yield first_chunk
        for chunk in iterator:
            yield chunk

    def bind_tools(self, *args: Any, **kwargs: Any) -> RotatingLLMProxy:
        prev_tf = self._transform_fn
        return RotatingLLMProxy(
            self._pool,
            role=self._role,
            temperature=self._temperature,
            max_tokens=self._max_tokens,
            top_p=self._top_p,
            json_mode=self._json_mode,
            transform_fn=lambda m: (prev_tf(m) if prev_tf else m).bind_tools(*args, **kwargs),
        )

    def with_structured_output(self, *args: Any, **kwargs: Any) -> RotatingLLMProxy:
        prev_tf = self._transform_fn
        return RotatingLLMProxy(
            self._pool,
            role=self._role,
            temperature=self._temperature,
            max_tokens=self._max_tokens,
            top_p=self._top_p,
            json_mode=self._json_mode,
            transform_fn=lambda m: (prev_tf(m) if prev_tf else m).with_structured_output(*args, **kwargs),
        )


_GLOBAL_POOL_LOCK = threading.Lock()
_GLOBAL_KEY_POOL: Optional[KeyPoolManager] = None


def get_global_key_pool() -> KeyPoolManager:
    global _GLOBAL_KEY_POOL
    with _GLOBAL_POOL_LOCK:
        if _GLOBAL_KEY_POOL is None:
            _GLOBAL_KEY_POOL = KeyPoolManager()
        return _GLOBAL_KEY_POOL


def set_global_key_pool(pool: Optional[KeyPoolManager]) -> None:
    global _GLOBAL_KEY_POOL
    with _GLOBAL_POOL_LOCK:
        _GLOBAL_KEY_POOL = pool
