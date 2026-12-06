"""Health and connectivity diagnostics route."""

from typing import Any, Dict
from fastapi import APIRouter, Depends, Request

from api.demo_guard import is_demo_active
from api.dependencies import get_runtime_engine
from database.semantic_dag import Neo4jManager
from database.structural_db import QdrantVectorStore
from orchestrator.key_pool import get_global_key_pool
from runtime.engine import RuntimeEngine

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def check_health(
    request: Request,
    engine: RuntimeEngine = Depends(get_runtime_engine),
) -> Dict[str, Any]:
    """Check connectivity to Neo4j, Qdrant Vector Store (with Local Disk status), and LLM."""
    components: Dict[str, Any] = {}
    demo = is_demo_active(request.headers)

    # 1. Check Qdrant Vector Store
    if isinstance(engine.vector_db, QdrantVectorStore):
        try:
            q_status = engine.vector_db.check_or_reconnect()
            q_details = (
                "Qdrant Docker connected & synced"
                if q_status == "connected"
                else (
                    "Durable local disk store (data/qdrant_local)"
                    if q_status == "local_disk"
                    else "Qdrant unreachable"
                )
            )
            components["qdrant"] = {"status": q_status, "details": q_details}
        except Exception as exc:
            components["qdrant"] = {"status": "error", "error": str(exc)}
    else:
        try:
            engine.vector_db.client.get_collections()
            components["qdrant"] = {"status": "connected", "details": "Qdrant collections accessible"}
        except Exception as exc:
            components["qdrant"] = {"status": "error", "error": str(exc)}

    # 2. Check Neo4j Graph DB
    if isinstance(engine.graph_db, Neo4jManager):
        try:
            n_status = engine.graph_db.check_or_reconnect()
            n_details = (
                "Neo4j connected & synced"
                if n_status == "connected"
                else (
                    "Durable local graph snapshot (data/graph_local.json)"
                    if n_status == "local_disk"
                    else "Neo4j unreachable"
                )
            )
            components["neo4j"] = {"status": n_status, "details": n_details}
        except Exception as exc:
            components["neo4j"] = {"status": "error", "error": str(exc)}
    else:
        try:
            with engine.graph_db.driver.session() as session:
                session.run("RETURN 1")
            components["neo4j"] = {"status": "connected", "details": "Neo4j session active"}
        except Exception as exc:
            components["neo4j"] = {"status": "error", "error": str(exc)}

    # 3. Check LLM Service (the public demo skips the live probe so page loads do not spend quota)
    if demo:
        telemetry = get_global_key_pool().snapshot_telemetry()
        has_key = telemetry.get("usable_keys", 0) > 0 or telemetry.get("provider") == "ollama"
        components["llm"] = {
            "status": "connected" if has_key else "error",
            "details": "Live probe skipped in demo mode",
            "rate_limiter": telemetry,
        }
    else:
        try:
            res = engine.llm_service.chat_llm.invoke("Say 'OK'")
            components["llm"] = {
                "status": "connected",
                "response": getattr(res, "content", str(res)),
                "rate_limiter": get_global_key_pool().snapshot_telemetry(),
            }
        except Exception as exc:
            components["llm"] = {
                "status": "error",
                "error": str(exc),
                "rate_limiter": get_global_key_pool().snapshot_telemetry(),
            }

    ok_count = sum(1 for c in components.values() if c.get("status") in {"connected", "local_disk"})
    if ok_count == len(components):
        overall_status = "healthy"
    elif ok_count > 0:
        overall_status = "degraded"
    else:
        overall_status = "unhealthy"

    return {
        "status": overall_status,
        "demo_mode": demo,
        "components": components,
    }
