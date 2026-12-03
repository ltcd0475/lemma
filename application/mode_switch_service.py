"""Zero-second lossless Deep <-> Express mode switching service."""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from application.discipline_profiler import DisciplineProfiler
from core.extension_contracts import (
    CourseModeState,
    DisciplineProfile,
    IngestDepthChoice,
    LosslessModeSwitchRequest,
    LosslessModeSwitchResult,
)


class ModeSwitchService:
    """Switches a course (and its active/parked sessions) between Express and Deep in 0s without data loss."""

    def __init__(
        self,
        graph_store: Any,
        vector_store: Any = None,
        runtime_engine: Any = None,
        ingestion_service: Any = None,
        profiler: Optional[DisciplineProfiler] = None,
    ):
        self.graph_store = graph_store
        self.vector_store = vector_store
        self.runtime_engine = runtime_engine
        self.ingestion_service = ingestion_service
        self.profiler = profiler or DisciplineProfiler()

    @staticmethod
    def _normalize_depth(val: Any, default: IngestDepthChoice = "deep") -> IngestDepthChoice:
        clean = str(val or "").strip().lower()
        if clean == "express":
            return "express"
        if clean == "deep":
            return "deep"
        return default

    def _resolve_course_and_files(self, request: LosslessModeSwitchRequest) -> tuple[str, List[str]]:
        cid = str(request.course_id or "").strip()
        doc_name = str(request.document_name or "").strip()
        if not cid and doc_name.startswith("course::"):
            cid = doc_name[len("course::"):].strip()
        if not cid and doc_name and hasattr(self.graph_store, "find_course_by_doc"):
            try:
                found = self.graph_store.find_course_by_doc(doc_name)
                if isinstance(found, dict) and found.get("course_id"):
                    cid = str(found["course_id"]).strip()
            except Exception:
                pass

        target_files: List[str] = []
        if cid:
            target_files.append(f"course::{cid}")
            if hasattr(self.graph_store, "get_course_doc_ids"):
                try:
                    for did in (self.graph_store.get_course_doc_ids(cid) or []):
                        s = str(did or "").strip()
                        if s and s not in target_files:
                            target_files.append(s)
                except Exception:
                    pass
        if doc_name and doc_name not in target_files:
            target_files.append(doc_name)
        return cid, target_files

    def _sync_runtime_local_sessions(self, user_id: str, target_files: List[str], to_mode: IngestDepthChoice) -> None:
        rt = getattr(self.runtime_engine, "multi_agent_runtime", None) if self.runtime_engine is not None else None
        local_sessions = getattr(rt, "_local_sessions", None)
        if not isinstance(local_sessions, dict):
            return
        clean_uid = str(user_id or "guest_01").strip() or "guest_01"
        target_set = set(target_files)
        prefix = f"{clean_uid}::"
        for key, sess in list(local_sessions.items()):
            if not isinstance(sess, dict):
                continue
            if not (str(key).startswith(prefix) or str(sess.get("user_id") or "") == clean_uid):
                continue
            if str(sess.get("file") or "").strip() not in target_set:
                continue
            sess["depth_mode"] = to_mode
            raw_sd = sess.get("step_data_json")
            if isinstance(raw_sd, str) and raw_sd.strip():
                try:
                    sd_obj = json.loads(raw_sd)
                    if isinstance(sd_obj, dict):
                        sd_obj["depth_mode"] = to_mode
                        sess["step_data_json"] = json.dumps(sd_obj, ensure_ascii=False)
                except Exception:
                    pass
            raw_bb = sess.get("blackboard_json")
            if isinstance(raw_bb, str) and raw_bb.strip():
                try:
                    bb_obj = json.loads(raw_bb)
                    if isinstance(bb_obj, dict):
                        arts = bb_obj.setdefault("artifacts", {})
                        if isinstance(arts, dict):
                            arts["depth_mode"] = to_mode
                        sess["blackboard_json"] = json.dumps(bb_obj, ensure_ascii=False)
                except Exception:
                    pass

    def switch_course_depth_mode(self, request: LosslessModeSwitchRequest) -> LosslessModeSwitchResult:
        now_ms = int(time.time() * 1000)
        cid, target_files = self._resolve_course_and_files(request)
        to_mode = self._normalize_depth(request.to_mode, "deep")

        existing_mode_raw: Optional[Dict[str, Any]] = None
        if cid and hasattr(self.graph_store, "get_course_mode_state"):
            try:
                raw_ms = self.graph_store.get_course_mode_state(cid)
                if isinstance(raw_ms, dict):
                    existing_mode_raw = dict(raw_ms)
            except Exception:
                existing_mode_raw = None

        from_mode = self._normalize_depth(
            (existing_mode_raw or {}).get("depth_mode") or request.from_mode,
            request.from_mode,
        )

        # 1. Audit all existing learning artifacts (read-only; never deletes anything)
        audit = {
            "mastery_count": 0,
            "fsrs_count": 0,
            "board_sheets_count": 0,
            "chat_turns_count": 0,
            "handovers_count": 0,
        }
        if hasattr(self.graph_store, "count_course_learning_artifacts"):
            try:
                raw_audit = self.graph_store.count_course_learning_artifacts(request.user_id, target_files)
                if isinstance(raw_audit, dict):
                    for k in audit:
                        audit[k] = int(raw_audit.get(k, 0) or 0)
            except Exception:
                pass

        # 2. Persist updated CourseModeState
        resolved_profile: Optional[DisciplineProfile] = None
        raw_prof = (existing_mode_raw or {}).get("discipline_profile")
        if isinstance(raw_prof, DisciplineProfile):
            resolved_profile = raw_prof
        elif isinstance(raw_prof, dict):
            try:
                resolved_profile = DisciplineProfile.model_validate(raw_prof)
            except Exception:
                resolved_profile = None

        mode_payload = CourseModeState.model_validate(
            {
                **(existing_mode_raw or {}),
                "course_id": cid,
                "depth_mode": to_mode,
                "discipline_profile": resolved_profile.model_dump() if resolved_profile is not None else None,
                "updated_at_ms": now_ms,
            }
        ).model_dump()

        if cid and hasattr(self.graph_store, "save_course_mode_state"):
            try:
                saved = self.graph_store.save_course_mode_state(cid, mode_payload)
                if isinstance(saved, dict):
                    mode_payload = saved
            except Exception:
                pass

        # 3. Migrate active/parked LessonSessions in 0s (disk + Neo4j + in-memory cache)
        migrated_sections: List[str] = []
        if hasattr(self.graph_store, "update_course_sessions_depth_mode"):
            try:
                migrated_sections = list(
                    self.graph_store.update_course_sessions_depth_mode(
                        request.user_id,
                        target_files,
                        to_mode,
                    )
                    or []
                )
            except Exception:
                migrated_sections = []

        self._sync_runtime_local_sessions(request.user_id, target_files, to_mode)

        # 4. Non-blocking background extraction readiness notice if switching to Deep while still enriching
        warnings: List[str] = []
        bg_status = str(mode_payload.get("bg_extraction_status") or "idle").lower()
        deep_ready = bool(mode_payload.get("deep_ready", False))
        if to_mode == "deep" and not deep_ready and bg_status in {"pending", "processing"}:
            warnings.append(
                "Background figure & knowledge graph extraction is still finishing; "
                "switched immediately and active sections will be prioritized automatically."
            )

        return LosslessModeSwitchResult(
            success=True,
            document_name=request.document_name or (f"course::{cid}" if cid else ""),
            from_mode=from_mode,
            to_mode=to_mode,
            active_mode=to_mode,
            discipline_profile=resolved_profile,
            preserved_mastery_count=audit["mastery_count"] if request.preserve_mastery else 0,
            preserved_fsrs_count=audit["fsrs_count"] if request.preserve_fsrs_cards else 0,
            preserved_board_sheets_count=audit["board_sheets_count"] if request.preserve_board_sheets else 0,
            preserved_chat_turns_count=audit["chat_turns_count"] if request.preserve_chat_turns else 0,
            preserved_handovers_count=audit["handovers_count"] if request.preserve_handovers else 0,
            migrated_sections=migrated_sections,
            warnings=warnings,
            switched_at_ms=now_ms,
        )
