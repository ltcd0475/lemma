"""UI Action Bus: canonical 2-tier normalization, dynamic overwrite escalation, pending confirmation store, and confirmed execution."""

from __future__ import annotations

from dataclasses import dataclass
import threading
import time
from typing import Any, Callable, Dict, Mapping, Optional, Tuple
import uuid

from core.schemas import (
    DYNAMIC_OVERWRITE_ESCALATION_OPS,
    TIER1_AUTO_UNDO_OPS,
    TIER2_CONFIRM_REQUIRED_OPS,
    UIAction,
    WorkspaceTelemetrySnapshot,
)

ALL_UI_ACTION_OPS: frozenset[str] = TIER1_AUTO_UNDO_OPS | TIER2_CONFIRM_REQUIRED_OPS

STAGE3_PROJECT_OPS: frozenset[str] = frozenset({
    "focus_project_milestone",
    "pin_project_building_block",
    "highlight_project_criterion",
})

FORBIDDEN_GHOSTWRITING_OPS: frozenset[str] = frozenset({
    "write_project_draft",
    "edit_project_draft",
    "edit_deliverable_draft",
    "update_deliverable_draft",
    "overwrite_draft",
    "overwrite_project_draft",
    "edit_draft_content",
    "submit_deliverable",
    "submit_project_deliverable",
    "complete_project_milestone",
    "force_complete_milestone",
    "set_milestone_completed",
})

STAGE3_FORBIDDEN_PARAM_KEYS: frozenset[str] = frozenset({
    "draft_content",
    "force_complete",
    "status",
    "is_verified",
    "passed",
    "evidence_guard_passed",
})

_GLOBAL_FORBIDDEN_PARAM_KEYS: frozenset[str] = frozenset({
    "draft_content",
    "force_complete",
})

BACKEND_MUTATING_TIER2_OPS: frozenset[str] = frozenset({
    "delete_course",
    "delete_document",
    "remove_course_doc",
    "clear_chat_history",
    "clear_active_session",
    "delete_user_profile",
    "reset_user_profile",
    "delete_llm_key",
    "restart_lesson",
})


def _coerce_telemetry(raw: Any) -> Optional[WorkspaceTelemetrySnapshot]:
    from runtime.telemetry_observer import _coerce_snapshot

    return _coerce_snapshot(raw)


def _default_confirmation_prompt(action: UIAction) -> str:
    label = action.label or action.op.replace("_", " ")
    target = f" ({action.target_summary})" if action.target_summary else ""
    return f"Xác nhận thực hiện thao tác: {label}{target}?"


def _board_blank_is_filled(board_context: Optional[Mapping[str, Any]], blank_id: str) -> bool:
    if not isinstance(board_context, Mapping):
        return False
    sheets = board_context.get("sheets")
    if not isinstance(sheets, list):
        return False
    for sheet in sheets:
        if not isinstance(sheet, Mapping):
            continue
        items = sheet.get("items")
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, Mapping):
                continue
            if item.get("op") != "fill_blank":
                continue
            item_id = str(item.get("id") or "").strip()
            if blank_id and item_id != blank_id:
                continue
            if str(item.get("filled_value") or "").strip() or item.get("filled_correct") is True:
                return True
    return False


def apply_dynamic_overwrite_policy(
    action: UIAction,
    *,
    workspace_telemetry: Any = None,
    board_context: Optional[Mapping[str, Any]] = None,
    active_session: Optional[Mapping[str, Any]] = None,
) -> UIAction:
    """Escalate DYNAMIC_OVERWRITE_ESCALATION_OPS to confirm_required when active learner work would be overwritten."""
    if action.op not in DYNAMIC_OVERWRITE_ESCALATION_OPS:
        return action

    snap = _coerce_telemetry(workspace_telemetry)
    params = action.params or {}
    should_escalate = bool(params.get("would_overwrite"))
    reason_hint = ""

    if action.op == "start_lesson":
        sess_status = str((active_session or {}).get("status") or "").strip().upper()
        tel_status = str(snap.lesson.status if snap else "").strip().upper()
        if (
            (snap is not None and snap.lesson.has_active_session)
            or tel_status in {"WAITING_SOCRATIC", "INTERRUPTED", "ACTIVE", "PAUSED"}
            or sess_status in {"WAITING_SOCRATIC", "INTERRUPTED"}
        ):
            should_escalate = True
            reason_hint = "Đang có phiên bài giảng dở dang; bắt đầu bài mới sẽ ghi đè tiến trình hiện tại."
    elif action.op == "generate_quiz":
        if snap is not None and snap.quiz.answered_count > 0 and not snap.quiz.is_graded:
            should_escalate = True
            reason_hint = f"Em đã trả lời {snap.quiz.answered_count} câu chưa chấm; tạo đề mới sẽ ghi đè bài làm hiện tại."
    elif action.op == "generate_simulation":
        if snap is not None and bool(snap.simulation.active_simulation_id) and bool(snap.simulation.widget_values):
            should_escalate = True
            reason_hint = "Mô phỏng hiện tại đang có thông số người học đã chỉnh; tạo mô phỏng mới sẽ thay thế trạng thái này."
    elif action.op == "submit_board_blank":
        blank_id = str(params.get("blank_id") or params.get("target_id") or params.get("id") or "").strip()
        if _board_blank_is_filled(board_context, blank_id):
            should_escalate = True
            reason_hint = "Ô bài tập trên bảng đã có đáp án; gửi đáp án mới sẽ ghi đè bài làm trước đó."

    if not should_escalate:
        return action

    return action.model_copy(
        update={
            "autonomy_tier": "confirm_required",
            "requires_confirmation": True,
            "confirmation_prompt": action.confirmation_prompt or reason_hint or _default_confirmation_prompt(action),
        }
    )


def normalize_ui_action(
    raw: Any,
    *,
    idx: int = 1,
    workspace_telemetry: Any = None,
    board_context: Optional[Mapping[str, Any]] = None,
    active_session: Optional[Mapping[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Validate and normalize a raw UI action payload against the canonical 2-tier UIAction schema."""
    if isinstance(raw, UIAction):
        data: Dict[str, Any] = raw.model_dump()
    elif isinstance(raw, Mapping):
        data = dict(raw)
    else:
        return None

    op = str(data.get("op") or "").strip().lower()
    if op in FORBIDDEN_GHOSTWRITING_OPS or op not in ALL_UI_ACTION_OPS:
        return None

    action_id = str(data.get("action_id") or "").strip() or f"uia_{idx}_{uuid.uuid4().hex[:8]}"
    raw_params = data.get("params")
    params = dict(raw_params) if isinstance(raw_params, Mapping) else {}
    forbidden_keys = (
        STAGE3_FORBIDDEN_PARAM_KEYS if op in STAGE3_PROJECT_OPS else _GLOBAL_FORBIDDEN_PARAM_KEYS
    )
    for k in list(params.keys()):
        if str(k).strip().lower() in forbidden_keys:
            params.pop(k, None)

    if op == "set_course_discipline":
        if "course_id" in params and isinstance(params["course_id"], str):
            params["course_id"] = params["course_id"].strip()
        if "category" in params and isinstance(params["category"], str):
            cleaned_cat = params["category"].strip().lower()
            params["category"] = cleaned_cat if cleaned_cat else None
    elif op == "set_course_project":
        if "course_id" in params and isinstance(params["course_id"], str):
            params["course_id"] = params["course_id"].strip()
        if "selection_mode" in params and isinstance(params["selection_mode"], str):
            params["selection_mode"] = params["selection_mode"].strip().lower()
        if "suggestion_id" in params and isinstance(params["suggestion_id"], str):
            params["suggestion_id"] = params["suggestion_id"].strip()
    elif op == "switch_omni_tab":
        raw_tab = params.get("tab") if isinstance(params.get("tab"), str) else params.get("active_tab")
        if isinstance(raw_tab, str):
            cleaned_tab = raw_tab.strip().lower()
            if cleaned_tab:
                params["tab"] = cleaned_tab
    elif op == "focus_project_milestone":
        if "milestone_id" in params and isinstance(params["milestone_id"], str):
            params["milestone_id"] = params["milestone_id"].strip()
    elif op == "pin_project_building_block":
        for str_key in ("milestone_id", "title", "content", "latex", "diagram_spec", "section_ref", "source_file"):
            if str_key in params and isinstance(params[str_key], str):
                params[str_key] = params[str_key].strip()
        if "kind" in params and isinstance(params["kind"], str):
            cleaned_kind = params["kind"].strip().lower()
            if cleaned_kind:
                params["kind"] = cleaned_kind
    elif op == "highlight_project_criterion":
        for str_key in ("milestone_id", "criterion_text", "socratic_question"):
            if str_key in params and isinstance(params[str_key], str):
                params[str_key] = params[str_key].strip()
    elif op == "switch_hub_view":
        raw_view = str(params.get("view") or params.get("mode") or "projects").strip().lower()
        params["view"] = "projects" if raw_view in {"project", "projects", "portfolio"} else "courses"
    elif op == "select_course":
        if "course_id" in params and isinstance(params["course_id"], str):
            params["course_id"] = params["course_id"].strip()
        raw_open_tab = params.get("open_tab")
        if isinstance(raw_open_tab, str):
            cleaned_ot = raw_open_tab.strip().lower()
            if cleaned_ot in {"scratchpad", "simulation", "graph", "quiz", "project"}:
                params["open_tab"] = cleaned_ot
            else:
                params.pop("open_tab", None)

    raw_tier = str(data.get("autonomy_tier") or "auto_undo").strip().lower()
    autonomy_tier = "confirm_required" if raw_tier == "confirm_required" else "auto_undo"
    requires_confirmation = bool(data.get("requires_confirmation", False))
    reversible = bool(data.get("reversible", True))
    label = str(data.get("label") or "").strip() or op.replace("_", " ").title()
    reason = str(data.get("reason") or "").strip()
    confirmation_prompt = str(data["confirmation_prompt"]).strip() if data.get("confirmation_prompt") else None
    target_summary = str(data["target_summary"]).strip() if data.get("target_summary") else None
    if not target_summary and op in {"delete_user_profile", "reset_user_profile"}:
        target_profile = str(params.get("target_user_id") or params.get("user_id") or "").strip()
        if target_profile:
            target_summary = f"profile:{target_profile}"

    cont_turn_id = str(data.get("continuation_turn_id") or "").strip() or None
    try:
        hop_index = max(0, min(3, int(data.get("hop_index", 0) or 0)))
    except (TypeError, ValueError):
        hop_index = 0
    try:
        max_hops = max(1, min(3, int(data.get("max_hops", 3) or 3)))
    except (TypeError, ValueError):
        max_hops = 3
    _NON_CONTINUATION_OPS = {"start_lesson", "resume_lesson", "restart_lesson"}
    await_continuation = bool(data.get("await_continuation", False)) and (op not in _NON_CONTINUATION_OPS) and (hop_index < max_hops)

    try:
        action = UIAction(
            action_id=action_id,
            op=op,  # type: ignore[arg-type]
            params=params,
            autonomy_tier=autonomy_tier,  # type: ignore[arg-type]
            requires_confirmation=requires_confirmation,
            reversible=reversible,
            label=label,
            reason=reason,
            confirmation_prompt=confirmation_prompt,
            target_summary=target_summary,
            continuation_turn_id=cont_turn_id,
            hop_index=hop_index,
            max_hops=max_hops,
            await_continuation=await_continuation,
        )
    except Exception:
        return None

    action = apply_dynamic_overwrite_policy(
        action,
        workspace_telemetry=workspace_telemetry,
        board_context=board_context,
        active_session=active_session,
    )
    if (action.requires_confirmation or action.autonomy_tier == "confirm_required") and not action.confirmation_prompt:
        action = action.model_copy(update={"confirmation_prompt": _default_confirmation_prompt(action)})
    return action.model_dump()


@dataclass(frozen=True)
class PendingUIAction:
    session_id: str
    user_id: str
    action: UIAction
    created_at: float
    expires_at: float


class PendingUIActionStore:
    """Thread-safe, TTL-bounded pending confirmation store bound to (session_id, user_id, action_id)."""

    def __init__(
        self,
        *,
        ttl_seconds: float = 300.0,
        max_per_session: int = 64,
        time_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ttl_seconds = max(0.01, float(ttl_seconds))
        self.max_per_session = max(1, int(max_per_session))
        self._time_fn = time_fn
        self._entries: Dict[Tuple[str, str, str], PendingUIAction] = {}
        self._lock = threading.RLock()

    def purge_expired(self) -> int:
        now = float(self._time_fn())
        with self._lock:
            expired_keys = [k for k, v in self._entries.items() if now >= v.expires_at]
            for key in expired_keys:
                self._entries.pop(key, None)
            return len(expired_keys)

    def register(
        self,
        session_id: str,
        user_id: str,
        action: UIAction | Mapping[str, Any],
    ) -> PendingUIAction:
        sid = str(session_id or "").strip()
        uid = str(user_id or "guest_01").strip() or "guest_01"
        if not sid:
            raise ValueError("session_id is required to register a pending UI action")

        validated = action if isinstance(action, UIAction) else UIAction.model_validate(action)
        if not (validated.requires_confirmation or validated.autonomy_tier == "confirm_required"):
            raise ValueError(f"Action '{validated.op}' does not require confirmation")
        if not validated.action_id.strip():
            validated = validated.model_copy(update={"action_id": f"uia_{uuid.uuid4().hex[:10]}"})

        now = float(self._time_fn())
        entry = PendingUIAction(
            session_id=sid,
            user_id=uid,
            action=validated,
            created_at=now,
            expires_at=now + self.ttl_seconds,
        )
        with self._lock:
            self.purge_expired()
            session_keys = [k for k in self._entries if k[0] == sid]
            while len(session_keys) >= self.max_per_session:
                oldest_key = min(session_keys, key=lambda k: self._entries[k].created_at)
                self._entries.pop(oldest_key, None)
                session_keys.remove(oldest_key)
            self._entries[(sid, uid, validated.action_id)] = entry
        return entry

    def consume(
        self,
        session_id: str,
        user_id: str,
        action_id: str,
    ) -> Tuple[Optional[PendingUIAction], Optional[str]]:
        sid = str(session_id or "").strip()
        uid = str(user_id or "guest_01").strip() or "guest_01"
        aid = str(action_id or "").strip()
        if not sid or not aid:
            return None, "not_found"

        now = float(self._time_fn())
        with self._lock:
            exact_key = (sid, uid, aid)
            entry = self._entries.get(exact_key)
            if entry is not None:
                self._entries.pop(exact_key, None)
                if now >= entry.expires_at:
                    self.purge_expired()
                    return None, "expired"
                self.purge_expired()
                return entry, None

            # Check if action_id exists under a different session or user without deleting owner's entry.
            for (other_sid, other_uid, other_aid), other_entry in list(self._entries.items()):
                if other_aid == aid:
                    if now >= other_entry.expires_at:
                        self._entries.pop((other_sid, other_uid, other_aid), None)
                        continue
                    return None, "forbidden"

            self.purge_expired()
            return None, "not_found"

    def clear_session(self, session_id: str) -> int:
        sid = str(session_id or "").strip()
        with self._lock:
            keys = [k for k in self._entries if k[0] == sid]
            for k in keys:
                self._entries.pop(k, None)
            return len(keys)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def count_session(self, session_id: str) -> int:
        sid = str(session_id or "").strip()
        with self._lock:
            self.purge_expired()
            return sum(1 for k in self._entries if k[0] == sid)


def execute_confirmed_ui_action(
    action: UIAction,
    *,
    facade: Any,
    user_id: str,
    session_context: Optional[Mapping[str, str]] = None,
    on_chat_cleared: Optional[Callable[[str, str, str, str], None]] = None,
) -> Dict[str, Any]:
    """Execute a learner-confirmed Tier-2 backend mutation (or acknowledge frontend-owned Tier-2 action)."""
    op = action.op
    params = dict(action.params or {})
    ctx = dict(session_context or {})
    auth_uid = str(user_id or "guest_01").strip() or "guest_01"
    uid = auth_uid

    if op == "delete_course":
        course_id = str(params.get("course_id") or params.get("id") or "").strip()
        if not course_id:
            raise ValueError("course_id is required for delete_course")
        res = facade.delete_course(course_id)
        return {"backend_executed": True, "op": op, "result": res}

    if op == "delete_document":
        file_name = str(params.get("file_name") or params.get("doc_id") or params.get("document_name") or "").strip()
        if not file_name:
            raise ValueError("file_name is required for delete_document")
        facade.delete_document(file_name)
        return {"backend_executed": True, "op": op, "file_name": file_name}

    if op == "remove_course_doc":
        doc_id = str(params.get("doc_id") or params.get("file_name") or params.get("document_name") or "").strip()
        course_id = str(params.get("course_id") or "").strip()
        if not doc_id:
            raise ValueError("doc_id is required for remove_course_doc")
        if bool(params.get("detach_only")) and hasattr(facade, "remove_course_doc"):
            res = facade.remove_course_doc(doc_id, course_id=course_id)
            return {"backend_executed": True, "op": op, "doc_id": doc_id, "result": res}
        facade.delete_document(doc_id)
        return {"backend_executed": True, "op": op, "doc_id": doc_id}

    if op == "clear_chat_history":
        param_uid = str(params.get("user_id") or "").strip()
        if param_uid and param_uid != auth_uid:
            raise ValueError(f"user_id mismatch for clear_chat_history: '{param_uid}' != '{auth_uid}'")
        scope = str(params.get("scope") or "").strip().lower()
        if scope == "all":
            fn, sec, cid = "", "", ""
        else:
            has_explicit_target = any(
                k in params for k in ("file_name", "target_file", "section_name", "target_section", "course_id")
            )
            fn = str(params.get("file_name") or params.get("target_file") or ("" if has_explicit_target else ctx.get("target_file", "")) or "").strip()
            sec = str(params.get("section_name") or params.get("target_section") or ("" if has_explicit_target else ctx.get("target_section", "")) or "").strip()
            cid = str(params.get("course_id") or ("" if (has_explicit_target or fn) else ctx.get("course_id", "")) or "").strip()
        deleted_turns = facade.clear_chat_history(
            user_id=uid,
            file_name=fn,
            section_name=sec,
            course_id=cid,
        )
        if callable(on_chat_cleared):
            try:
                on_chat_cleared(uid, fn, sec, cid)
            except Exception:
                pass
        return {
            "backend_executed": True,
            "op": op,
            "deleted_turns": deleted_turns,
            "user_id": uid,
            "file_name": fn,
            "section_name": sec,
            "course_id": cid,
        }

    if op == "clear_active_session":
        param_uid = str(params.get("user_id") or "").strip()
        if param_uid and param_uid != auth_uid:
            raise ValueError(f"user_id mismatch for clear_active_session: '{param_uid}' != '{auth_uid}'")
        fn = str(params.get("file_name") or params.get("target_file") or ctx.get("target_file") or "").strip()
        sec = str(params.get("section_name") or params.get("target_section") or ctx.get("target_section") or "").strip()
        if not fn or not sec:
            raise ValueError("file_name and section_name are required for clear_active_session")
        facade.clear_active_session(uid, fn, sec)
        return {"backend_executed": True, "op": op, "user_id": uid, "file_name": fn, "section_name": sec}

    if op == "delete_user_profile":
        target_uid = str(params.get("target_user_id") or params.get("user_id") or user_id or "").strip()
        if not target_uid:
            raise ValueError("user_id is required for delete_user_profile")
        deleted = bool(facade.delete_user(target_uid))
        if not deleted:
            raise ValueError(f"User profile '{target_uid}' could not be deleted")
        return {"backend_executed": True, "op": op, "user_id": target_uid, "deleted": deleted}

    if op == "reset_user_profile":
        target_uid = str(params.get("target_user_id") or params.get("user_id") or user_id or "").strip()
        if not target_uid:
            raise ValueError("user_id is required for reset_user_profile")
        facade.reset_user(target_uid)
        return {"backend_executed": True, "op": op, "user_id": target_uid, "reset": True}

    if op == "delete_llm_key":
        provider = str(params.get("provider") or "").strip()
        key_id = str(params.get("key_id") or "").strip()
        if not provider or not key_id:
            raise ValueError("provider and key_id are required for delete_llm_key")
        if hasattr(facade, "delete_llm_key"):
            removed = bool(facade.delete_llm_key(provider, key_id))
        else:
            from orchestrator.key_pool import get_global_key_pool, normalize_provider

            removed = bool(get_global_key_pool().remove_key(normalize_provider(provider), key_id))
        if not removed:
            raise ValueError(f"LLM key '{key_id}' not found for provider '{provider}'")
        return {"backend_executed": True, "op": op, "provider": provider, "key_id": key_id, "deleted": True}

    if op == "restart_lesson":
        param_uid = str(params.get("user_id") or "").strip()
        if param_uid and param_uid != auth_uid:
            raise ValueError(f"user_id mismatch for restart_lesson: '{param_uid}' != '{auth_uid}'")
        fn = str(params.get("file_name") or params.get("target_file") or ctx.get("target_file") or "").strip()
        sec = str(params.get("section_name") or params.get("target_section") or ctx.get("target_section") or "").strip()
        cleared = False
        if fn and sec and hasattr(facade, "clear_active_session"):
            facade.clear_active_session(uid, fn, sec)
            cleared = True
        return {
            "client_action": True,
            "backend_executed": cleared,
            "session_cleared": cleared,
            "op": op,
            "file_name": fn,
            "section_name": sec,
        }

    # Frontend-owned Tier-2 ops (delete_student_sheet, delete_student_scratch_item,
    # clear_board_ink, overwrite_board_item) and dynamically escalated Tier-1 ops.
    return {
        "client_action": True,
        "backend_executed": False,
        "op": op,
        "params": params,
    }
