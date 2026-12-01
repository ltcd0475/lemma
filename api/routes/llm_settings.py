"""REST endpoints for multi-provider LLM model selection and API key pool rotation."""

from typing import Any, Dict, Optional, Union, List
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from orchestrator.key_pool import get_global_key_pool, normalize_provider

router = APIRouter(prefix="/api/settings/llm", tags=["llm_settings"])


class LLMPreferencesUpdatePayload(BaseModel):
    active_provider: Optional[str] = None
    active_model: Optional[str] = None
    split_roles_enabled: Optional[bool] = None
    ingestion_provider: Optional[str] = None
    ingestion_model: Optional[str] = None
    vision_fallback_enabled: Optional[bool] = None
    per_key_rpm: Optional[int] = Field(default=-1, description="-1=unchanged, None=auto, 0=unlimited, >0=cap")
    per_key_rpm_provider: Optional[str] = None
    max_parallel_workers: Optional[int] = Field(default=-1, description="-1=unchanged, 0/None=auto, 1..16=explicit")


class AddKeysPayload(BaseModel):
    provider: str
    api_keys: Union[str, List[str]]
    label: str = Field(default="")


class PatchKeyPayload(BaseModel):
    enabled: Optional[bool] = None
    reset_health: bool = False


class TestConnectionPayload(BaseModel):
    provider: Optional[str] = None
    model: Optional[str] = None
    raw_api_key: Optional[str] = None
    key_id: Optional[str] = None


@router.get("")
def get_llm_settings() -> Dict[str, Any]:
    """Return provider catalog, 2026 preset models, active config, and masked key pool telemetry."""
    return get_global_key_pool().get_public_state()


@router.put("")
def update_llm_settings(payload: LLMPreferencesUpdatePayload) -> Dict[str, Any]:
    """Hot-update active provider/model, role split, Vision borrowing, RPM, and parallel workers."""
    pool = get_global_key_pool()
    updated = pool.update_preferences(
        active_provider=payload.active_provider,
        active_model=payload.active_model,
        split_roles_enabled=payload.split_roles_enabled,
        ingestion_provider=payload.ingestion_provider,
        ingestion_model=payload.ingestion_model,
        vision_fallback_enabled=payload.vision_fallback_enabled,
        per_key_rpm=payload.per_key_rpm,
        per_key_rpm_provider=payload.per_key_rpm_provider,
        max_parallel_workers=payload.max_parallel_workers,
    )
    return {"status": "success", **updated}


@router.post("/keys")
def add_provider_keys(payload: AddKeysPayload) -> Dict[str, Any]:
    """Add one or multiple API keys (newline or comma separated) to a provider's rotation pool."""
    pool = get_global_key_pool()
    prov = normalize_provider(payload.provider)
    added = pool.add_keys(prov, payload.api_keys, label_prefix=payload.label)
    if not added:
        raise HTTPException(status_code=400, detail="Không tìm thấy API Key hợp lệ trong dữ liệu nhập vào.")
    return {
        "status": "success",
        "added_count": len(added),
        "added": added,
        "state": pool.get_public_state(),
    }


@router.patch("/keys/{provider}/{key_id}")
def patch_provider_key(provider: str, key_id: str, payload: PatchKeyPayload) -> Dict[str, Any]:
    """Enable/disable a specific API key or reset its cooldown/quota error state."""
    pool = get_global_key_pool()
    prov = normalize_provider(provider)
    ok = True
    if payload.enabled is not None:
        ok = pool.toggle_key(prov, key_id, payload.enabled)
    if ok and payload.reset_health:
        ok = pool.reset_key_health(prov, key_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy API Key tương ứng.")
    return {"status": "success", "state": pool.get_public_state()}


@router.delete("/keys/{provider}/{key_id}")
def delete_provider_key(provider: str, key_id: str) -> Dict[str, Any]:
    """Remove an API key from a provider's rotation pool."""
    pool = get_global_key_pool()
    prov = normalize_provider(provider)
    if not pool.remove_key(prov, key_id):
        raise HTTPException(status_code=404, detail="Không tìm thấy API Key tương ứng.")
    return {"status": "success", "state": pool.get_public_state()}


@router.post("/test")
def test_llm_key_or_pool(payload: TestConnectionPayload) -> Dict[str, Any]:
    """Verify connectivity and latency for a raw key, saved key_id, or active rotation pool."""
    pool = get_global_key_pool()
    result = pool.test_connection(
        provider=payload.provider,
        model_name=payload.model,
        raw_api_key=payload.raw_api_key,
        key_id=payload.key_id,
    )
    return {**result, "state": pool.get_public_state()}
