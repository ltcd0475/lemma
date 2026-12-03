"""WebSocket endpoint for real-time telemetry, HITL prerequisite checks, and streaming."""

import asyncio
import copy
import json
import logging
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from api.dependencies import get_learning_app
from application.contracts import LessonRequest, QuestionRequest, ResumeLessonRequest
from application.events import EventKind
from application.facade import LearningApplication
from core.i18n import normalize_lang, tr
from core.schemas import (
    TelemetrySignal,
    UIAction,
    UIActionConfirmPayload,
    UIActionResultPayload,
    WorkspaceTelemetrySnapshot,
)
from runtime.protocols import coerce_text_content, parse_json_object
from runtime.telemetry_observer import TelemetryObserver, _coerce_snapshot
from runtime.ui_action_bus import (
    BACKEND_MUTATING_TIER2_OPS,
    PendingUIActionStore,
    execute_confirmed_ui_action,
    normalize_ui_action,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["websocket"])

_PROACTIVE_CACHE: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
_SESSION_WIDGET_STATES: Dict[str, Dict[str, Any]] = {}
_SESSION_BOARD_STATES: Dict[str, Dict[str, Any]] = {}


class _CancelToken:
    """Thread-safe cancellation token distinguishing quiet inline barge-in from manual interrupts."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self.reason: str = ""

    def is_set(self) -> bool:
        return self._event.is_set()

    def set(self, reason: str = "manual_interrupt") -> None:
        if not self.reason:
            self.reason = reason
        self._event.set()

    def wait(self, timeout: Optional[float] = None) -> bool:
        return self._event.wait(timeout=timeout)


_ACTIVE_LESSON_CANCELS: Dict[str, _CancelToken] = {}
_SESSION_CONTEXTS: Dict[str, Dict[str, str]] = {}
_SIM_COACHING_TRACKER: Dict[Tuple[str, str], Tuple[float, str]] = {}
_SIM_COACHING_COOLDOWN_SEC = 45.0
_SESSION_TELEMETRY: Dict[str, Dict[str, Any]] = {}
_SESSION_AMBIENT_COPILOT: Dict[str, bool] = {}
telemetry_observer = TelemetryObserver()
_PENDING_UI_ACTIONS = PendingUIActionStore(ttl_seconds=300.0)
_UI_ACTION_AUDIT: Dict[str, List[Dict[str, Any]]] = {}


class ConnectionManager:
    """Manages active WebSocket sessions."""

    def __init__(self) -> None:
        self.active_connections: Dict[str, WebSocket] = {}
        self._locks: Dict[str, asyncio.Lock] = {}
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, session_id: str, websocket: WebSocket) -> None:
        self._loop = asyncio.get_running_loop()
        await websocket.accept()
        self.active_connections[session_id] = websocket
        self._locks.setdefault(session_id, asyncio.Lock())

    def disconnect(self, session_id: str) -> None:
        self.active_connections.pop(session_id, None)
        self._locks.pop(session_id, None)

    def get_lock(self, session_id: str) -> asyncio.Lock:
        return self._locks.setdefault(session_id, asyncio.Lock())

    async def send_json(self, session_id: str, data: Dict[str, Any]) -> None:
        ws = self.active_connections.get(session_id)
        if ws:
            async with self.get_lock(session_id):
                await ws.send_json(data)

    async def broadcast_json(self, data: Dict[str, Any]) -> None:
        for sid, ws in list(self.active_connections.items()):
            try:
                async with self.get_lock(sid):
                    await ws.send_json(data)
            except Exception:
                self.disconnect(sid)

    def broadcast_from_thread(self, data: Dict[str, Any]) -> None:
        loop = self._loop
        if loop is not None and not loop.is_closed() and self.active_connections:
            try:
                asyncio.run_coroutine_threadsafe(self.broadcast_json(data), loop)
            except Exception:
                pass


manager = ConnectionManager()


def _build_proactive_nudge(facade: LearningApplication, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Build dynamic context-aware Socratic suggestions for idle learners."""
    target_file = str(payload.get("target_file", "") or "").strip()
    target_section = str(payload.get("target_section", "") or "").strip()
    user_id = str(payload.get("user_id", "guest_01") or "guest_01").strip()
    explicit_lang = str(payload.get("language") or "").strip()
    lang = normalize_lang(
        explicit_lang
        or (facade.get_user_language(user_id) if hasattr(facade, "get_user_language") else "vi")
    )
    cache_key = (user_id, target_file, f"{target_section}::{lang}")

    if target_file and target_section and cache_key in _PROACTIVE_CACHE:
        return _PROACTIVE_CACHE[cache_key]

    questions: list[str] = []
    unlearned: list[str] = []
    entities: list[str] = []
    excerpt = ""

    if target_file and hasattr(facade, "get_section_details"):
        try:
            details = facade.get_section_details(user_id=user_id, file_name=target_file, section_name=target_section)
            if isinstance(details, list) and details and isinstance(details[0], dict):
                sec = details[0]
                questions = [str(q) for q in (sec.get("questions") or []) if str(q).strip()]
                unlearned = [str(u) for u in (sec.get("unlearned_prerequisites") or []) if str(u).strip()]
                entities = [str(e) for e in (sec.get("main_entities") or []) if str(e).strip()]
                excerpt = str(sec.get("page_content") or "")[:1200]
        except Exception:
            pass

    # Try contextual LLM Socratic generation when real LLM + section context exist
    runtime_engine = getattr(facade, "runtime_engine", None)
    llm_service = getattr(runtime_engine, "llm_service", None)
    chat_llm = getattr(llm_service, "chat_llm", None) if llm_service is not None else None
    if chat_llm is not None and excerpt and callable(getattr(chat_llm, "invoke", None)):
        try:
            tutor_lang_desc = "Academic English" if lang == "en" else "Vietnamese"
            prompt = (
                f"You are a concise {tutor_lang_desc} Socratic tutor. The student paused while studying.\n"
                f"Section: {target_section or target_file}\n"
                f"Key concepts: {entities[:5]}\n"
                f"Unlearned prerequisites: {unlearned[:4]}\n"
                f"Excerpt: {excerpt}\n"
                f'Return strictly valid JSON in {tutor_lang_desc}: {{"message": "1 short encouraging sentence", "suggestions": ["3 concise follow-up questions"]}}'
            )
            raw = chat_llm.invoke(prompt)
            raw_text = coerce_text_content(raw)
            if "{" in raw_text:
                parsed = parse_json_object(raw_text)
                msg = str(parsed.get("message") or "").strip()
                sugs = [str(s).strip() for s in (parsed.get("suggestions") or []) if str(s).strip()]
                if msg and sugs:
                    result = {"message": msg, "suggestions": sugs[:3]}
                    _PROACTIVE_CACHE[cache_key] = result
                    return result
        except Exception:
            pass

    if target_section:
        message = tr(
            lang,
            f'Thầy thấy em đang dừng lại ở mục "{target_section}". Em muốn Thầy gợi mở hay kiểm tra nhanh phần nào?',
            f'I noticed you paused on "{target_section}". Would you like a quick hint or conceptual check?',
        )
        suggestions = [
            q for q in questions
            if (
                q.lower().startswith(("what ", "how ", "why ", "which ", "when ", "where ", "explain ", "define ", "describe "))
                if lang == "en"
                else not q.lower().startswith(("what ", "how ", "why ", "which ", "when ", "where ", "explain ", "define ", "describe "))
            )
        ][:2]
        if unlearned:
            suggestions.append(
                tr(lang, f"Ôn nhanh kiến thức nền: {unlearned[0]}", f"Quick prerequisite refresher: {unlearned[0]}")
            )
        elif entities:
            suggestions.append(
                tr(lang, f"Giải thích trực quan về {entities[0]}", f"Visual intuition for {entities[0]}")
            )
        if len(suggestions) < 3:
            suggestions.append(
                tr(lang, f"Tóm tắt ý cốt lõi của mục {target_section}", f"Summarize key ideas of {target_section}")
            )
        if len(suggestions) < 3:
            suggestions.append(
                tr(lang, f"Cho em 1 ví dụ thực tế về {target_section}", f"Show a concrete example for {target_section}")
            )
        result = {"message": message, "suggestions": suggestions[:3]}
        if target_file:
            _PROACTIVE_CACHE[cache_key] = result
        return result

    return {
        "message": tr(
            lang,
            "Thầy thấy em đang suy nghĩ về bài học hiện tại. Em có muốn Thầy gợi ý hoặc đặt câu hỏi dẫn dắt không?",
            "Looks like you're thinking through the current section. Want a gentle hint or guiding question?",
        ),
        "suggestions": (
            [
                "Summarize the key takeaways here",
                "Explain the core concept with an intuitive example",
                "Give me a quick check question",
            ]
            if lang == "en"
            else [
                "Tóm tắt ý chính của phần đang xem",
                "Giải thích khái niệm trọng tâm bằng ví dụ trực quan",
                "Cho em 1 câu hỏi kiểm tra nhanh",
            ]
        ),
    }


async def _send_json_locked(
    websocket: WebSocket,
    send_lock: asyncio.Lock,
    data: Dict[str, Any],
) -> None:
    async with send_lock:
        await websocket.send_json(data)


def _is_session_streaming(session_id: str, active_stream_task: Optional[asyncio.Task[Any]]) -> bool:
    return (active_stream_task is not None and not active_stream_task.done()) or (
        session_id in _ACTIVE_LESSON_CANCELS
    )


_TELEMETRY_SUBMODEL_KEYS = frozenset({"reader", "board", "graph", "quiz", "simulation", "lesson"})


def _deep_merge_telemetry_dict(existing: Mapping[str, Any], patch: Mapping[str, Any]) -> Dict[str, Any]:
    merged: Dict[str, Any] = copy.deepcopy(dict(existing)) if isinstance(existing, Mapping) else {}
    for key, val in patch.items():
        if key in _TELEMETRY_SUBMODEL_KEYS and isinstance(val, Mapping):
            base_sub = merged.get(key)
            sub_merged = copy.deepcopy(dict(base_sub)) if isinstance(base_sub, Mapping) else {}
            for sub_k, sub_v in val.items():
                if sub_v is not None or sub_k in {"score", "crop_box"}:
                    sub_merged[sub_k] = copy.deepcopy(sub_v)
            merged[key] = sub_merged
        elif val is not None or key in {"discipline_category", "project_title"}:
            merged[key] = copy.deepcopy(val)
    return merged


def _normalize_telemetry_dict(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, Mapping) or not raw:
        return {}
    snap = _coerce_snapshot(raw)
    if snap is not None:
        return snap.model_dump()
    return copy.deepcopy(dict(raw))


def _reset_course_scoped_telemetry_on_switch(
    cached: Mapping[str, Any],
    incoming_cid: str,
    *,
    require_prior_cid: bool = True,
) -> Dict[str, Any]:
    """Clear stale course-scoped telemetry fields when active course_id switches."""
    out = copy.deepcopy(dict(cached)) if isinstance(cached, Mapping) else {}
    clean_incoming = str(incoming_cid or "").strip()
    cached_cid = str(out.get("course_id") or "").strip()
    if clean_incoming and clean_incoming != cached_cid and (cached_cid or not require_prior_cid):
        out["course_id"] = clean_incoming
        out["discipline_category"] = None
        out["project_enabled"] = False
        out["project_frozen"] = False
        out["project_title"] = None
    return out


def _resolve_ws_course_id(facade: Any, payload: Mapping[str, Any]) -> str:
    step_data = payload.get("step_data")
    sd_cid = step_data.get("course_id") if isinstance(step_data, Mapping) else ""
    cid = (
        str(payload.get("course_id") or "").strip()
        or str(sd_cid or "").strip()
    )
    target_file = str(payload.get("target_file") or "").strip()
    if not cid and target_file.startswith("course::"):
        cid = target_file[len("course::"):].strip()
    if not cid and target_file:
        gs = getattr(facade, "graph_store", None)
        if gs is not None and hasattr(gs, "find_course_by_doc"):
            try:
                found_c = gs.find_course_by_doc(target_file)
                if isinstance(found_c, dict) and isinstance(found_c.get("course_id"), str):
                    cid = found_c["course_id"].strip()
            except Exception:
                cid = ""
    return cid


def _merge_session_telemetry(
    session_id: str,
    payload: Any,
    *,
    resolved_course_id: str = "",
) -> Dict[str, Any]:
    if isinstance(payload, dict) and isinstance(payload.get("workspace_telemetry"), dict) and payload["workspace_telemetry"]:
        incoming_wt = payload["workspace_telemetry"]
        cached = _SESSION_TELEMETRY.get(session_id, {})
        payload_cid = (
            str(payload.get("course_id") or "").strip()
            or str(resolved_course_id or "").strip()
        )
        wt_cid = str(incoming_wt.get("course_id") or "").strip()
        incoming_cid = payload_cid or wt_cid
        cached = _reset_course_scoped_telemetry_on_switch(cached, incoming_cid, require_prior_cid=False)
        if incoming_cid:
            effective_wt = {
                k: v
                for k, v in incoming_wt.items()
                if not (k == "course_id" and not str(v or "").strip())
            }
            if payload_cid and wt_cid and wt_cid != payload_cid:
                effective_wt["course_id"] = payload_cid
                effective_wt["discipline_category"] = None
                effective_wt["project_enabled"] = False
                effective_wt["project_frozen"] = False
                effective_wt["project_title"] = None
        else:
            effective_wt = {
                k: (str(v or "").strip() if k == "course_id" else v)
                for k, v in incoming_wt.items()
            }
        merged_raw = _deep_merge_telemetry_dict(cached, effective_wt)
        if incoming_cid:
            merged_raw["course_id"] = incoming_cid
        elif "course_id" in merged_raw:
            merged_raw["course_id"] = str(merged_raw.get("course_id") or "").strip()
        norm = _normalize_telemetry_dict(merged_raw)
        _SESSION_TELEMETRY[session_id] = copy.deepcopy(norm)
        return norm
    cached = copy.deepcopy(_SESSION_TELEMETRY.get(session_id, {}))
    if isinstance(payload, dict) and cached:
        payload_cid = (
            str(payload.get("course_id") or "").strip()
            or str(resolved_course_id or "").strip()
        )
        if payload_cid:
            reset = _reset_course_scoped_telemetry_on_switch(cached, payload_cid, require_prior_cid=False)
            if reset != cached:
                _SESSION_TELEMETRY[session_id] = copy.deepcopy(reset)
            return reset
    return cached


def _record_ui_action_audit(session_id: str, entry: Dict[str, Any]) -> None:
    bucket = _UI_ACTION_AUDIT.setdefault(session_id, [])
    bucket.append(entry)
    if len(bucket) > 100:
        del bucket[:-100]


def _invalidate_proactive_cache_for_chat_clear(
    facade: LearningApplication,
    user_id: str,
    file_name: str,
    section_name: str,
    course_id: str,
) -> None:
    try:
        scoped_files = {file_name}
        if course_id and hasattr(facade, "graph_store") and hasattr(facade.graph_store, "get_course_doc_ids"):
            scoped_files.update(facade.graph_store.get_course_doc_ids(course_id) or [])
            scoped_files.add(f"course::{course_id}")
        for key in [
            k
            for k in list(_PROACTIVE_CACHE.keys())
            if k[0] == user_id
            and (k[1] in scoped_files or (not file_name and not course_id and k[1] == ""))
            and (not section_name or k[2].startswith(f"{section_name}::") or k[2] == section_name)
        ]:
            _PROACTIVE_CACHE.pop(key, None)
    except Exception:
        pass


def _extract_ui_action_id(raw_action: Any) -> str:
    if isinstance(raw_action, UIAction):
        return str(raw_action.action_id or "").strip()
    if isinstance(raw_action, Mapping):
        return str(raw_action.get("action_id") or "").strip()
    return ""


def _normalize_ws_ui_action(session_id: str, raw_action: Any) -> Optional[Dict[str, Any]]:
    norm = normalize_ui_action(
        raw_action,
        workspace_telemetry=_SESSION_TELEMETRY.get(session_id),
        board_context=_SESSION_BOARD_STATES.get(session_id),
    )
    if norm is None:
        return None
    return UIAction.model_validate(norm).model_dump()


def _register_ui_action_if_confirm_required(session_id: str, user_id: str, raw_action: Any) -> Optional[Dict[str, Any]]:
    norm = _normalize_ws_ui_action(session_id, raw_action)
    if norm is None:
        return None
    action = UIAction.model_validate(norm)
    if (action.requires_confirmation or action.autonomy_tier == "confirm_required") and str(action.action_id or "").strip():
        _PENDING_UI_ACTIONS.register(session_id, user_id, action)
    return norm


async def _stream_application_events(
    websocket: WebSocket,
    session_id: str,
    stream_factory: Callable[[], Iterable[Any]],
    error_prefix: str,
    send_lock: Optional[asyncio.Lock] = None,
    event_type: str = "LESSON_EVENT",
    session_user_id: str = "guest_01",
) -> None:
    """Stream ApplicationEvents over WebSocket incrementally using an asyncio Queue."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[Any] = asyncio.Queue()
    done_sentinel = object()
    lock = send_lock or asyncio.Lock()

    def producer() -> None:
        try:
            for event in stream_factory():
                loop.call_soon_threadsafe(queue.put_nowait, ("event", event))
        except Exception as exc:
            loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, done_sentinel)

    task = asyncio.create_task(asyncio.to_thread(producer))
    streamed_action_ids: set[str] = set()
    try:
        while True:
            item = await queue.get()
            if item is done_sentinel:
                break
            kind, value = item
            if kind == "error":
                await _send_json_locked(websocket, lock, {
                    "type": "ERROR",
                    "session_id": session_id,
                    "payload": {"error": f"{error_prefix}: {str(value)}"},
                })
                break
            if isinstance(value.payload, dict) and isinstance(value.payload.get("board_state"), dict):
                _SESSION_BOARD_STATES[session_id] = value.payload["board_state"]

            resolved_uid = str(
                session_user_id or _SESSION_CONTEXTS.get(session_id, {}).get("user_id") or "guest_01"
            ).strip() or "guest_01"
            out_payload = value.payload
            if value.kind == EventKind.UI_ACTION:
                raw_ui = (
                    value.payload.get("ui_action")
                    if isinstance(value.payload, Mapping) and isinstance(value.payload.get("ui_action"), (Mapping, UIAction))
                    else (value.payload if isinstance(value.payload, (Mapping, UIAction)) else {})
                )
                aid = _extract_ui_action_id(raw_ui)
                if aid and aid in streamed_action_ids:
                    out_payload = _normalize_ws_ui_action(session_id, raw_ui)
                    if out_payload is None:
                        continue
                else:
                    registered = _register_ui_action_if_confirm_required(session_id, resolved_uid, raw_ui)
                    if registered is None:
                        continue
                    reg_aid = str(registered.get("action_id") or aid).strip()
                    if reg_aid:
                        streamed_action_ids.add(reg_aid)
                    out_payload = registered
            elif value.kind == EventKind.FINAL and isinstance(value.payload, Mapping) and isinstance(value.payload.get("ui_actions"), list):
                registered_list: List[Dict[str, Any]] = []
                for raw_ua in value.payload["ui_actions"]:
                    aid = _extract_ui_action_id(raw_ua)
                    if aid and aid in streamed_action_ids:
                        norm_ua = _normalize_ws_ui_action(session_id, raw_ua)
                        if norm_ua is not None:
                            registered_list.append(norm_ua)
                        continue
                    reg = _register_ui_action_if_confirm_required(session_id, resolved_uid, raw_ua)
                    if reg is not None:
                        reg_aid = str(reg.get("action_id") or "").strip()
                        if reg_aid:
                            streamed_action_ids.add(reg_aid)
                        registered_list.append(reg)
                out_payload = {**value.payload, "ui_actions": registered_list}

            await _send_json_locked(websocket, lock, {
                "type": event_type,
                "session_id": session_id,
                "payload": {
                    "kind": value.kind.value,
                    "content": value.content,
                    "message": value.message,
                    "agent_name": value.agent_name,
                    "payload": out_payload,
                },
            })
    except asyncio.CancelledError:
        raise
    finally:
        if not task.done():
            await task
        _ACTIVE_LESSON_CANCELS.pop(session_id, None)


@router.websocket("/ws/session/{session_id}")
async def websocket_session_endpoint(
    websocket: WebSocket,
    session_id: str,
    facade: LearningApplication = Depends(get_learning_app),
):
    """Bi-directional WebSocket channel for telemetry, HITL checks, barge-in interrupts, and live streaming."""
    await manager.connect(session_id, websocket)
    send_lock = manager.get_lock(session_id)
    active_stream_task: Optional[asyncio.Task[Any]] = None
    pending_confirm_tasks: set[asyncio.Task[Any]] = set()
    confirm_exec_lock = asyncio.Lock()
    session_user_id: str = "guest_01"
    ingestion_svc = getattr(facade, "ingestion", None)
    if ingestion_svc is not None and getattr(ingestion_svc, "progress_callback", None) is None:
        try:
            ingestion_svc.progress_callback = manager.broadcast_from_thread
        except Exception:
            pass

    async def stop_active_stream() -> None:
        nonlocal active_stream_task
        cancel_ev = _ACTIVE_LESSON_CANCELS.get(session_id)
        if cancel_ev is not None:
            cancel_ev.set("barge_in")
        if active_stream_task is not None and not active_stream_task.done():
            try:
                await asyncio.wait_for(asyncio.shield(active_stream_task), timeout=0.55)
            except asyncio.TimeoutError:
                active_stream_task.cancel()
                try:
                    await active_stream_task
                except BaseException:
                    pass
            except BaseException:
                pass
        active_stream_task = None

    async def _execute_confirmed_task(
        entry_action: UIAction,
        confirm_user_id: str,
        stream_to_wait: Optional[asyncio.Task[Any]],
    ) -> None:
        if stream_to_wait is not None and not stream_to_wait.done():
            await asyncio.wait({stream_to_wait})
        async with confirm_exec_lock:
            try:
                exec_res = await run_in_threadpool(
                    execute_confirmed_ui_action,
                    entry_action,
                    facade=facade,
                    user_id=confirm_user_id,
                    session_context=_SESSION_CONTEXTS.get(session_id),
                    on_chat_cleared=lambda u, f, s, c: _invalidate_proactive_cache_for_chat_clear(
                        facade, u, f, s, c
                    ),
                )
                _record_ui_action_audit(
                    session_id,
                    {
                        "action_id": entry_action.action_id,
                        "op": entry_action.op,
                        "user_id": confirm_user_id,
                        "status": "confirmed",
                        "execution_result": exec_res,
                        "timestamp": time.time(),
                    },
                )
            except Exception as exec_err:
                _record_ui_action_audit(
                    session_id,
                    {
                        "action_id": entry_action.action_id,
                        "op": entry_action.op,
                        "user_id": confirm_user_id,
                        "status": "failed",
                        "error": str(exec_err),
                        "timestamp": time.time(),
                    },
                )
                try:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "ERROR",
                        "session_id": session_id,
                        "payload": {
                            "error": f"UI action execution failed: {str(exec_err)}",
                            "action_id": entry_action.action_id,
                            "op": entry_action.op,
                        },
                    })
                except Exception:
                    pass
                return

            try:
                await _send_json_locked(websocket, send_lock, {
                    "type": "UI_ACTION_CONFIRMED",
                    "session_id": session_id,
                    "payload": {
                        **entry_action.model_dump(),
                        "execution_result": exec_res,
                    },
                })
            except Exception:
                pass

    await _send_json_locked(websocket, send_lock, {
        "type": "CONNECTED",
        "session_id": session_id,
        "payload": {
            "status": "ready",
            "timestamp": time.time(),
            "message": "AI Cognitive Tutor session connected",
        },
    })

    try:
        while True:
            raw_data = await websocket.receive_text()
            try:
                data = json.loads(raw_data)
            except Exception:
                data = {"type": "RAW_TEXT", "payload": {"text": raw_data}}

            msg_type = data.get("type", "UNKNOWN")
            raw_payload = data.get("payload", {})
            payload = raw_payload if isinstance(raw_payload, dict) else {}
            if str(payload.get("user_id") or "").strip():
                session_user_id = str(payload["user_id"]).strip()

            # 1. Telemetry: Learner is idle -> dynamic context-aware Socratic nudge (+ >=90s Sleep-Time trigger)
            if msg_type == "PING_IDLE":
                idle_seconds = int(payload.get("idleSeconds", 20) or 20)
                idle_file = str(payload.get("target_file") or "").strip()
                idle_sec = str(payload.get("target_section") or "").strip()
                idle_user = str(payload.get("user_id") or "guest_01").strip()
                if idle_file:
                    _SESSION_CONTEXTS[session_id] = {
                        "user_id": idle_user,
                        "target_file": idle_file,
                        "target_section": idle_sec,
                    }
                if idle_seconds >= 90 and idle_file and hasattr(facade, "trigger_sleep_consolidation"):
                    facade.trigger_sleep_consolidation(idle_user, idle_file, idle_sec, reason="idle_90s")
                nudge = await run_in_threadpool(_build_proactive_nudge, facade, payload)
                await _send_json_locked(websocket, send_lock, {
                    "type": "PROACTIVE_NUDGE",
                    "session_id": session_id,
                    "payload": {
                        "message": nudge["message"],
                        "idleSeconds": idle_seconds,
                        "suggestions": nudge["suggestions"],
                    },
                })

            # 2. Telemetry: Canvas / Graph / Simulation Widget interaction (+ settled critical-point coaching)
            elif msg_type == "WIDGET_CHANGE":
                widget_id = str(payload.get("widget_id", "canvas"))
                values = payload.get("values", {})
                if isinstance(values, dict):
                    state_bucket = _SESSION_WIDGET_STATES.setdefault(session_id, {})
                    state_bucket[widget_id] = values
                section_label = values.get("section") or values.get("concept") or widget_id if isinstance(values, dict) else widget_id
                w_lang_req = str(payload.get("language") or "").strip()
                w_uid_hint = str(payload.get("user_id") or _SESSION_CONTEXTS.get(session_id, {}).get("user_id") or "guest_01").strip()
                w_lang = normalize_lang(
                    w_lang_req
                    or (facade.get_user_language(w_uid_hint) if hasattr(facade, "get_user_language") else "vi")
                )
                await _send_json_locked(websocket, send_lock, {
                    "type": "WIDGET_FEEDBACK",
                    "session_id": session_id,
                    "payload": {
                        "status": "acknowledged",
                        "widget_id": widget_id,
                        "echo": values,
                        "hint": tr(
                            w_lang,
                            f"Đã đồng bộ ngữ cảnh tương tác: {section_label}.",
                            f"Synced interactive widget context: {section_label}.",
                        ),
                    },
                })
                if (
                    bool(payload.get("settled"))
                    and isinstance(values, dict)
                    and values
                    and hasattr(facade, "evaluate_simulation_settled")
                ):
                    s_file = str(payload.get("target_file") or _SESSION_CONTEXTS.get(session_id, {}).get("target_file") or "").strip()
                    s_sec = str(payload.get("target_section") or _SESSION_CONTEXTS.get(session_id, {}).get("target_section") or "").strip()
                    s_uid = str(payload.get("user_id") or _SESSION_CONTEXTS.get(session_id, {}).get("user_id") or "guest_01").strip()
                    if s_file and s_sec:
                        state_hash = json.dumps(values, sort_keys=True, ensure_ascii=False)
                        tracker_key = (session_id, widget_id)
                        last_ts, last_hash = _SIM_COACHING_TRACKER.get(tracker_key, (0.0, ""))
                        now_ts = time.monotonic()
                        if state_hash != last_hash and (now_ts - last_ts) >= _SIM_COACHING_COOLDOWN_SEC:
                            b_ctx = payload.get("board_context")
                            if not isinstance(b_ctx, dict):
                                b_ctx = dict(_SESSION_BOARD_STATES.get(session_id, {}))
                            sim_res = await run_in_threadpool(
                                facade.evaluate_simulation_settled,
                                user_id=s_uid,
                                target_file=s_file,
                                target_section=s_sec,
                                widget_id=widget_id,
                                values=values,
                                sim_meta=payload.get("sim_meta") if isinstance(payload.get("sim_meta"), dict) else None,
                                sim_card_id=str(payload.get("sim_card_id") or ""),
                                board_context=b_ctx,
                                language=w_lang_req or w_lang,
                            )
                            if isinstance(sim_res, dict) and sim_res.get("board_actions"):
                                _SIM_COACHING_TRACKER[tracker_key] = (now_ts, state_hash)
                                if isinstance(sim_res.get("board_state"), dict):
                                    _SESSION_BOARD_STATES[session_id] = sim_res["board_state"]
                                await _send_json_locked(websocket, send_lock, {
                                    "type": "AMBIENT_BOARD_FEEDBACK",
                                    "session_id": session_id,
                                    "payload": {
                                        "source": "simulation",
                                        "board_actions": sim_res["board_actions"],
                                        "board_state": sim_res.get("board_state"),
                                        "has_error": False,
                                        "hint": str(sim_res.get("hint") or ""),
                                    },
                                })

            # 2.5 Ambient Co-Pilot: Silent 10s observation on `Nháp của em`
            elif msg_type == "SCRATCHPAD_WATCH":
                try:
                    w_uid = str(payload.get("user_id") or "guest_01").strip()
                    w_file = str(payload.get("target_file") or "").strip()
                    w_sec = str(payload.get("target_section") or "").strip()
                    w_sheet = str(payload.get("sheet_id") or "").strip()
                    w_items = payload.get("items") if isinstance(payload.get("items"), list) else []
                    w_img = str(payload.get("annotated_image_b64") or "").strip()
                    w_board = payload.get("board_context") if isinstance(payload.get("board_context"), dict) else None
                    w_lang = str(payload.get("language") or "").strip()
                    if w_sheet and hasattr(facade, "observe_scratchpad"):
                        obs_res = await run_in_threadpool(
                            facade.observe_scratchpad,
                            user_id=w_uid,
                            target_file=w_file,
                            target_section=w_sec,
                            sheet_id=w_sheet,
                            items=w_items,
                            annotated_image_b64=w_img,
                            board_context=w_board,
                            language=w_lang,
                        )
                        if isinstance(obs_res.get("board_state"), dict):
                            _SESSION_BOARD_STATES[session_id] = obs_res["board_state"]
                        await _send_json_locked(websocket, send_lock, {
                            "type": "AMBIENT_BOARD_FEEDBACK",
                            "session_id": session_id,
                            "payload": {
                                "source": "scratchpad",
                                "sheet_id": w_sheet,
                                "board_actions": obs_res.get("board_actions") or [],
                                "board_state": obs_res.get("board_state"),
                                "has_error": bool(obs_res.get("has_error")),
                                "hint": str(obs_res.get("summary_hint") or ""),
                            },
                        })
                except Exception as watch_err:
                    logger.debug(f"Ambient scratchpad watch skipped: {watch_err}")
                    await _send_json_locked(websocket, send_lock, {
                        "type": "AMBIENT_BOARD_FEEDBACK",
                        "session_id": session_id,
                        "payload": {"source": "scratchpad", "board_actions": [], "has_error": False, "hint": ""},
                    })

            # 2.6 Proactive 35s Checkpoint Struggle Diagnosis & Scaffolding
            elif msg_type == "CHECKPOINT_STRUGGLE":
                try:
                    c_uid = str(payload.get("user_id") or "guest_01").strip()
                    c_file = str(payload.get("target_file") or "").strip()
                    c_sec = str(payload.get("target_section") or "").strip()
                    c_lang = str(payload.get("language") or "").strip()
                    if c_file and c_sec and hasattr(facade, "trigger_checkpoint_struggle"):
                        await stop_active_stream()
                        active_stream_task = asyncio.create_task(
                            _stream_application_events(
                                websocket,
                                session_id,
                                lambda: facade.trigger_checkpoint_struggle(c_uid, c_file, c_sec, language=c_lang),
                                "Failed to scaffold checkpoint",
                                send_lock=send_lock,
                                session_user_id=str(c_uid or session_user_id),
                            )
                        )
                except Exception as c_err:
                    logger.debug(f"Checkpoint struggle trigger failed: {c_err}")

            # 3. Telemetry: Video / timeline seek
            elif msg_type == "VIDEO_SEEK":
                current_time = payload.get("currentTime", 0.0)
                await _send_json_locked(websocket, send_lock, {
                    "type": "SYNC_ACK",
                    "session_id": session_id,
                    "payload": {
                        "currentTime": current_time,
                        "synced": True,
                    },
                })

            # 4. User question through WebSocket (sync CHAT_RESPONSE & unified streaming CHAT_STREAM)
            elif msg_type == "CHAT_STREAM":
                query = str(payload.get("query", "") or "").strip()
                if not query:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "ERROR",
                        "session_id": session_id,
                        "payload": {"error": "Query cannot be empty"},
                    })
                    continue

                try:
                    await stop_active_stream()
                    merged_widget_state = dict(_SESSION_WIDGET_STATES.get(session_id, {}))
                    if isinstance(payload.get("widget_state"), dict):
                        merged_widget_state.update(payload["widget_state"])
                    target_sec_str = str(payload.get("target_section") or "").strip()
                    raw_board_ctx = payload.get("board_context")
                    if not target_sec_str:
                        board_ctx = {}
                        focused_elem = ""
                    else:
                        board_ctx = (
                            raw_board_ctx
                            if isinstance(raw_board_ctx, dict) and raw_board_ctx
                            else dict(_SESSION_BOARD_STATES.get(session_id, {}))
                        )
                        focused_elem = str(payload.get("focused_element_id") or "")
                    raw_commit = payload.get("playhead_commit")
                    playhead_commit = dict(raw_commit) if isinstance(raw_commit, dict) else {}
                    chat_cid = _resolve_ws_course_id(facade, payload)
                    merged_telemetry = _merge_session_telemetry(
                        session_id,
                        payload,
                        resolved_course_id=chat_cid,
                    )
                    req_uid = str(payload.get("user_id") or session_user_id).strip() or "guest_01"
                    req = QuestionRequest(
                        user_id=req_uid,
                        query=query,
                        mode=payload.get("mode", "AUTO_QA"),
                        target_file=payload.get("target_file", ""),
                        target_section=target_sec_str,
                        course_id=(
                            str(payload.get("course_id") or "").strip()
                            or str(chat_cid or "").strip()
                        ),
                        annotated_image_b64=str(payload.get("annotated_image_b64") or ""),
                        figure_id=str(payload.get("figure_id") or ""),
                        widget_state=merged_widget_state,
                        board_context=board_ctx,
                        focused_element_id=focused_elem,
                        language=str(payload.get("language") or "").strip(),
                        playhead_commit=playhead_commit,
                        workspace_telemetry=merged_telemetry,
                    )
                    if req.target_file or req.course_id:
                        _SESSION_CONTEXTS[session_id] = {
                            "user_id": str(req.user_id),
                            "target_file": str(req.target_file),
                            "target_section": str(req.target_section),
                            "course_id": str(req.course_id),
                        }
                    cancel_ev = _CancelToken()
                    _ACTIVE_LESSON_CANCELS[session_id] = cancel_ev
                    active_stream_task = asyncio.create_task(
                        _stream_application_events(
                            websocket,
                            session_id,
                            lambda req=req, cancel_ev=cancel_ev: facade.stream_ask(req, cancel_event=cancel_ev),
                            "Failed to stream answer",
                            send_lock=send_lock,
                            event_type="CHAT_STREAM_EVENT",
                            session_user_id=str(req.user_id or session_user_id),
                        )
                    )
                except Exception as stream_err:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "ERROR",
                        "session_id": session_id,
                        "payload": {"error": f"Failed to stream question: {str(stream_err)}"},
                    })

            elif msg_type in ("USER_QUESTION", "CHAT_QUERY"):
                query = payload.get("query", "").strip()
                if not query:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "ERROR",
                        "session_id": session_id,
                        "payload": {"error": "Query cannot be empty"},
                    })
                    continue

                try:
                    merged_widget_state = dict(_SESSION_WIDGET_STATES.get(session_id, {}))
                    if isinstance(payload.get("widget_state"), dict):
                        merged_widget_state.update(payload["widget_state"])
                    target_sec_str = str(payload.get("target_section") or "").strip()
                    raw_board_ctx = payload.get("board_context")
                    if not target_sec_str:
                        board_ctx = {}
                        focused_elem = ""
                    else:
                        board_ctx = (
                            raw_board_ctx
                            if isinstance(raw_board_ctx, dict) and raw_board_ctx
                            else dict(_SESSION_BOARD_STATES.get(session_id, {}))
                        )
                        focused_elem = str(payload.get("focused_element_id") or "")
                    raw_commit = payload.get("playhead_commit")
                    playhead_commit = dict(raw_commit) if isinstance(raw_commit, dict) else {}
                    chat_cid = _resolve_ws_course_id(facade, payload)
                    merged_telemetry = _merge_session_telemetry(
                        session_id,
                        payload,
                        resolved_course_id=chat_cid,
                    )
                    req_uid = str(payload.get("user_id") or session_user_id).strip() or "guest_01"
                    req = QuestionRequest(
                        user_id=req_uid,
                        query=query,
                        mode=payload.get("mode", "AUTO_QA"),
                        target_file=payload.get("target_file", ""),
                        target_section=target_sec_str,
                        course_id=(
                            str(payload.get("course_id") or "").strip()
                            or str(chat_cid or "").strip()
                        ),
                        annotated_image_b64=str(payload.get("annotated_image_b64") or ""),
                        figure_id=str(payload.get("figure_id") or ""),
                        widget_state=merged_widget_state,
                        board_context=board_ctx,
                        focused_element_id=focused_elem,
                        language=str(payload.get("language") or "").strip(),
                        playhead_commit=playhead_commit,
                        workspace_telemetry=merged_telemetry,
                    )
                    if req.target_file or req.course_id:
                        _SESSION_CONTEXTS[session_id] = {
                            "user_id": str(req.user_id),
                            "target_file": str(req.target_file),
                            "target_section": str(req.target_section),
                            "course_id": str(req.course_id),
                        }
                    answer = await run_in_threadpool(facade.ask, req)
                    resp_meta = dict(answer.metadata or {}) if isinstance(answer.metadata, dict) else {}
                    if isinstance(resp_meta.get("ui_actions"), list) and resp_meta["ui_actions"]:
                        reg_actions = []
                        for raw_ua in resp_meta["ui_actions"]:
                            reg = _register_ui_action_if_confirm_required(
                                session_id,
                                str(req.user_id or session_user_id),
                                raw_ua,
                            )
                            if reg is not None:
                                reg_actions.append(reg)
                        resp_meta["ui_actions"] = reg_actions
                    await _send_json_locked(websocket, send_lock, {
                        "type": "CHAT_RESPONSE",
                        "session_id": session_id,
                        "payload": {
                            "content": answer.content,
                            "metadata": resp_meta,
                        },
                    })
                except Exception as ask_err:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "ERROR",
                        "session_id": session_id,
                        "payload": {"error": f"Failed to process question: {str(ask_err)}"},
                    })

            # 5. Barge-in interrupt ("✋ Khoan đã Thầy!")
            elif msg_type == "INTERRUPT_LESSON":
                cancel_ev = _ACTIVE_LESSON_CANCELS.get(session_id)
                if cancel_ev is not None:
                    cancel_ev.set("manual_interrupt")
                else:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "INTERRUPT_ACK",
                        "session_id": session_id,
                        "payload": {"interrupted": False, "message": "No active stream running."},
                    })

            # 5.5 VIP Priority Jump for background progressive ingestion
            elif msg_type == "PRIORITIZE_SECTION":
                target_file = str(payload.get("target_file") or payload.get("file_name") or "").strip()
                target_section = str(payload.get("target_section") or payload.get("section") or "").strip()
                if target_file and target_section and hasattr(facade, "prioritize_section"):
                    status_info = await run_in_threadpool(facade.prioritize_section, target_file, target_section, 0.0)
                    if isinstance(status_info, dict):
                        await _send_json_locked(websocket, send_lock, {
                            "type": "INGESTION_PROGRESS",
                            "session_id": session_id,
                            "payload": status_info,
                        })

            # 6. Stream Lesson (with Priority Jump + Open-World HITL Prerequisite Check)
            elif msg_type == "STREAM_LESSON":
                try:
                    user_id = payload.get("user_id", "guest_01")
                    target_file = payload.get("target_file", "")
                    target_section = payload.get("target_section", "")
                    step_data = dict(payload.get("step_data") or {"step_title": target_section or "Introduction"})
                    resolved_cid = _resolve_ws_course_id(facade, {**payload, "step_data": step_data})
                    if target_file or resolved_cid:
                        _SESSION_CONTEXTS[session_id] = {
                            "user_id": str(user_id),
                            "target_file": str(target_file),
                            "target_section": str(target_section),
                            "course_id": resolved_cid,
                        }
                    prerequisite_mode = payload.get("prerequisite_mode") or step_data.get("prerequisite_mode", "auto")
                    l_lang_req = str(payload.get("language") or step_data.get("language") or "").strip()
                    l_lang = normalize_lang(
                        l_lang_req
                        or (facade.get_user_language(str(user_id)) if hasattr(facade, "get_user_language") else "vi")
                    )

                    if (
                        target_file
                        and target_section
                        and hasattr(facade, "get_ingestion_status")
                        and hasattr(facade, "prioritize_section")
                    ):
                        ing_status = await run_in_threadpool(facade.get_ingestion_status, target_file)
                        if isinstance(ing_status, dict) and ing_status.get("status") == "processing":
                            sec_state = (ing_status.get("sections") or {}).get(target_section)
                            if sec_state in {"pending", "processing"}:
                                await _send_json_locked(websocket, send_lock, {
                                    "type": "LESSON_EVENT",
                                    "session_id": session_id,
                                    "payload": {
                                        "kind": "status",
                                        "content": "",
                                        "message": tr(
                                            l_lang,
                                            f"⚡ Đang ưu tiên phân tích sâu mục '{target_section}' trước khi giảng...",
                                            f"⚡ Prioritizing deep section analysis for '{target_section}' before teaching...",
                                        ),
                                        "agent_name": "supervisor",
                                        "payload": {"section": target_section, "priority_jump": True},
                                    },
                                })
                                await run_in_threadpool(facade.prioritize_section, target_file, target_section, 20.0)

                    if prerequisite_mode == "auto" and target_file and target_section and hasattr(facade, "inspect_prerequisites"):
                        prereq_info = await run_in_threadpool(
                            facade.inspect_prerequisites,
                            user_id,
                            target_file,
                            target_section,
                        )
                        if isinstance(prereq_info, dict) and prereq_info.get("unlearned_prerequisites"):
                            await _send_json_locked(websocket, send_lock, {
                                "type": "PREREQUISITE_CHECK",
                                "session_id": session_id,
                                "payload": prereq_info,
                            })
                            continue

                    await stop_active_stream()
                    step_data["prerequisite_mode"] = prerequisite_mode
                    merged_telemetry = _merge_session_telemetry(
                        session_id,
                        payload,
                        resolved_course_id=resolved_cid,
                    )
                    course_mode_state: Dict[str, Any] = {}
                    if resolved_cid and hasattr(facade, "get_course_mode_state"):
                        try:
                            raw_ms = await run_in_threadpool(facade.get_course_mode_state, resolved_cid, str(user_id))
                            if isinstance(raw_ms, dict):
                                course_mode_state = raw_ms
                        except Exception:
                            course_mode_state = {}
                    raw_depth = str(
                        payload.get("depth_mode")
                        or step_data.get("depth_mode")
                        or course_mode_state.get("depth_mode")
                        or merged_telemetry.get("depth_mode")
                        or "deep"
                    ).strip().lower()
                    step_data["depth_mode"] = "express" if raw_depth == "express" else "deep"
                    if resolved_cid and not str(step_data.get("course_id") or "").strip():
                        step_data["course_id"] = resolved_cid
                    if not step_data.get("discipline_profile") and isinstance(course_mode_state.get("discipline_profile"), dict):
                        step_data["discipline_profile"] = dict(course_mode_state["discipline_profile"])
                    step_data["language"] = l_lang
                    if "interactive" in payload:
                        step_data["interactive_checkpoints"] = bool(payload["interactive"])
                    cancel_ev = _CancelToken()
                    _ACTIVE_LESSON_CANCELS[session_id] = cancel_ev
                    req = LessonRequest(
                        user_id=user_id,
                        target_file=target_file,
                        target_section=target_section,
                        step_data=step_data,
                        language=l_lang,
                        cancel_event=cancel_ev,
                        workspace_telemetry=merged_telemetry,
                        course_id=resolved_cid,
                    )
                    active_stream_task = asyncio.create_task(
                        _stream_application_events(
                            websocket,
                            session_id,
                            lambda req=req: facade.stream_lesson(req),
                            "Failed to stream lesson",
                            send_lock=send_lock,
                            session_user_id=str(user_id or session_user_id),
                        )
                    )
                except Exception as lesson_err:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "ERROR",
                        "session_id": session_id,
                        "payload": {"error": f"Failed to stream lesson: {str(lesson_err)}"},
                    })

            # 7. Resume paused Graph-Native Socratic / Interrupted / Co-Solving lesson session
            elif msg_type == "RESUME_LESSON":
                try:
                    await stop_active_stream()
                    r_user = str(payload.get("user_id", "guest_01"))
                    r_file = str(payload.get("target_file", ""))
                    r_sec = str(payload.get("target_section", ""))
                    r_lang = str(payload.get("language") or "").strip()
                    r_cid = _resolve_ws_course_id(facade, payload)
                    if r_file or r_cid:
                        _SESSION_CONTEXTS[session_id] = {
                            "user_id": r_user,
                            "target_file": r_file,
                            "target_section": r_sec,
                            "course_id": r_cid,
                        }
                    raw_box = payload.get("selected_box")
                    selected_box = (
                        [int(v) for v in raw_box]
                        if isinstance(raw_box, list) and len(raw_box) == 4
                        else None
                    )
                    cancel_ev = _CancelToken()
                    _ACTIVE_LESSON_CANCELS[session_id] = cancel_ev
                    raw_resume_commit = payload.get("playhead_commit")
                    resume_playhead_commit = dict(raw_resume_commit) if isinstance(raw_resume_commit, dict) else {}
                    merged_telemetry = _merge_session_telemetry(
                        session_id,
                        payload,
                        resolved_course_id=r_cid,
                    )
                    resume_req = ResumeLessonRequest(
                        user_id=r_user,
                        target_file=r_file,
                        target_section=r_sec,
                        student_reply=str(payload.get("student_reply", "")),
                        action=str(payload.get("action", "answer")),
                        selected_box=selected_box,
                        board_answer=str(payload.get("board_answer", "")),
                        language=r_lang,
                        cancel_event=cancel_ev,
                        playhead_commit=resume_playhead_commit,
                        workspace_telemetry=merged_telemetry,
                    )
                    active_stream_task = asyncio.create_task(
                        _stream_application_events(
                            websocket,
                            session_id,
                            lambda resume_req=resume_req: facade.resume_lesson(resume_req),
                            "Failed to resume lesson",
                            send_lock=send_lock,
                            session_user_id=str(r_user or session_user_id),
                        )
                    )
                except Exception as resume_err:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "ERROR",
                        "session_id": session_id,
                        "payload": {"error": f"Failed to resume lesson: {str(resume_err)}"},
                    })

            # 7.5 Explicit Call-Stack POP ("Đã hiểu, quay lại bài chính")
            elif msg_type == "POP_STACK_FRAME":
                try:
                    await stop_active_stream()
                    p_user = str(payload.get("user_id", "guest_01"))
                    p_file = str(payload.get("target_file", ""))
                    p_sec = str(payload.get("target_section", ""))
                    p_lang = str(payload.get("language") or "").strip()
                    resume_flag = bool(payload.get("resume_lesson", False))
                    cancel_ev = _CancelToken()
                    _ACTIVE_LESSON_CANCELS[session_id] = cancel_ev
                    active_stream_task = asyncio.create_task(
                        _stream_application_events(
                            websocket,
                            session_id,
                            lambda: facade.pop_lesson_frame(
                                p_user,
                                p_file,
                                p_sec,
                                resume_after_pop=resume_flag,
                                language=p_lang,
                                cancel_event=cancel_ev,
                            ),
                            "Failed to pop call-stack frame",
                            send_lock=send_lock,
                            session_user_id=str(p_user or session_user_id),
                        )
                    )
                except Exception as pop_err:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "ERROR",
                        "session_id": session_id,
                        "payload": {"error": f"Failed to pop stack frame: {str(pop_err)}"},
                    })

            # 7.6 Live Workspace Telemetry Snapshot Cache + Implicit Observation Evaluation
            elif msg_type == "WORKSPACE_TELEMETRY":
                try:
                    raw_snap = (
                        payload.get("workspace_telemetry")
                        if isinstance(payload.get("workspace_telemetry"), dict)
                        else (
                            payload
                            if isinstance(payload, dict)
                            and any(
                                k in payload
                                for k in (
                                    "course_id",
                                    "reader",
                                    "board",
                                    "graph",
                                    "quiz",
                                    "simulation",
                                    "lesson",
                                    "active_tab",
                                    "depth_mode",
                                    "discipline_category",
                                    "project_enabled",
                                    "project_frozen",
                                    "project_title",
                                )
                            )
                            else None
                        )
                    )
                    if not isinstance(raw_snap, dict):
                        await _send_json_locked(websocket, send_lock, {
                            "type": "ERROR",
                            "session_id": session_id,
                            "payload": {"error": "Invalid WORKSPACE_TELEMETRY payload"},
                        })
                        continue
                    WorkspaceTelemetrySnapshot.model_validate(raw_snap)
                    top_cid = _resolve_ws_course_id(facade, payload) if isinstance(payload, dict) else ""
                    if raw_snap or top_cid:
                        snap_dict = _merge_session_telemetry(
                            session_id,
                            {
                                "course_id": top_cid or str(raw_snap.get("course_id") or "").strip(),
                                "workspace_telemetry": raw_snap,
                            },
                            resolved_course_id=top_cid,
                        )
                        if top_cid and not str(snap_dict.get("course_id") or "").strip():
                            snap_dict["course_id"] = top_cid
                    else:
                        merged_raw = _deep_merge_telemetry_dict(_SESSION_TELEMETRY.get(session_id, {}), raw_snap)
                        snap_dict = _normalize_telemetry_dict(merged_raw)
                    snap = WorkspaceTelemetrySnapshot.model_validate(snap_dict)
                    _SESSION_TELEMETRY[session_id] = snap.model_dump()
                    if snap.user_id:
                        session_user_id = str(snap.user_id).strip() or session_user_id
                    if payload.get("ambient_copilot_enabled") is not None:
                        enabled = bool(payload["ambient_copilot_enabled"])
                        _SESSION_AMBIENT_COPILOT[session_id] = enabled
                        telemetry_observer.set_ambient_copilot(session_id, enabled)

                    stream_busy = bool(
                        _is_session_streaming(session_id, active_stream_task)
                        or payload.get("is_thinking")
                        or payload.get("is_lesson_streaming")
                        or payload.get("is_stream_active")
                    )
                    obs = telemetry_observer.evaluate_snapshot(
                        session_id,
                        snap,
                        is_stream_active=stream_busy,
                        ambient_copilot_enabled=_SESSION_AMBIENT_COPILOT.get(session_id),
                    )
                    if obs is not None:
                        await _send_json_locked(websocket, send_lock, {
                            "type": "IMPLICIT_OBSERVATION",
                            "session_id": session_id,
                            "payload": obs.model_dump(),
                        })
                except Exception as tel_err:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "ERROR",
                        "session_id": session_id,
                        "payload": {"error": f"Invalid WORKSPACE_TELEMETRY: {str(tel_err)}"},
                    })

            # 7.7 Explicit Implicit Bottleneck Signal Evaluation
            elif msg_type == "TELEMETRY_SIGNAL":
                try:
                    signal = TelemetrySignal.model_validate(payload)
                except Exception as sig_err:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "ERROR",
                        "session_id": session_id,
                        "payload": {"error": f"Invalid TELEMETRY_SIGNAL: {str(sig_err)}"},
                    })
                    continue

                if signal.user_id:
                    session_user_id = str(signal.user_id).strip() or session_user_id
                raw_wt = payload.get("workspace_telemetry") if isinstance(payload.get("workspace_telemetry"), dict) else {}
                sig_cid = _resolve_ws_course_id(facade, payload) if isinstance(payload, dict) else ""
                if signal.workspace_telemetry is not None:
                    if raw_wt:
                        _merge_session_telemetry(session_id, payload, resolved_course_id=sig_cid)
                    elif sig_cid:
                        merged_sig = _merge_session_telemetry(session_id, payload, resolved_course_id=sig_cid)
                        if not merged_sig:
                            sig_snap = signal.workspace_telemetry.model_dump()
                            sig_snap["course_id"] = sig_cid
                            _SESSION_TELEMETRY[session_id] = sig_snap
                    else:
                        sig_snap = signal.workspace_telemetry.model_dump()
                        sig_snap["course_id"] = str(sig_snap.get("course_id") or "").strip()
                        _SESSION_TELEMETRY[session_id] = sig_snap
                elif sig_cid:
                    _merge_session_telemetry(session_id, payload, resolved_course_id=sig_cid)
                if payload.get("ambient_copilot_enabled") is not None:
                    enabled = bool(payload["ambient_copilot_enabled"])
                    _SESSION_AMBIENT_COPILOT[session_id] = enabled
                    telemetry_observer.set_ambient_copilot(session_id, enabled)

                explicit_wt_lang = (
                    str(raw_wt.get("language") or "").strip()
                    if isinstance(raw_wt, dict) and "language" in raw_wt
                    else ""
                )
                sig_lang = (
                    explicit_wt_lang
                    or str(payload.get("language") or "").strip()
                    or str(_SESSION_TELEMETRY.get(session_id, {}).get("language") or "").strip()
                    or (facade.get_user_language(signal.user_id) if hasattr(facade, "get_user_language") else "vi")
                )
                stream_busy = bool(
                    _is_session_streaming(session_id, active_stream_task)
                    or payload.get("is_thinking")
                    or payload.get("is_lesson_streaming")
                    or payload.get("is_stream_active")
                )
                obs = telemetry_observer.evaluate_signal(
                    session_id,
                    signal,
                    is_stream_active=stream_busy,
                    ambient_copilot_enabled=_SESSION_AMBIENT_COPILOT.get(session_id),
                    language=sig_lang,
                )
                if obs is not None:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "IMPLICIT_OBSERVATION",
                        "session_id": session_id,
                        "payload": obs.model_dump(),
                    })

            # 7.8 Toggle Ambient Co-Pilot / Implicit Observer
            elif msg_type == "AMBIENT_COPILOT_TOGGLE":
                enabled = bool(payload.get("enabled", True))
                _SESSION_AMBIENT_COPILOT[session_id] = enabled
                telemetry_observer.set_ambient_copilot(session_id, enabled)
                await _send_json_locked(websocket, send_lock, {
                    "type": "AMBIENT_COPILOT_STATUS",
                    "session_id": session_id,
                    "payload": {"enabled": enabled},
                })

            # 7.9 Server-Enforced Tier-2 UI Action Confirmation Gate
            elif msg_type == "UI_ACTION_CONFIRM":
                try:
                    confirm = UIActionConfirmPayload.model_validate(payload)
                except Exception as conf_err:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "ERROR",
                        "session_id": session_id,
                        "payload": {"error": f"Invalid UI_ACTION_CONFIRM: {str(conf_err)}"},
                    })
                    continue

                if confirm.session_id and confirm.session_id != session_id:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "ERROR",
                        "session_id": session_id,
                        "payload": {
                            "error": "Session mismatch for UI_ACTION_CONFIRM",
                            "action_id": confirm.action_id,
                            "reason": "forbidden",
                        },
                    })
                    continue

                entry, err = _PENDING_UI_ACTIONS.consume(
                    session_id=session_id,
                    user_id=confirm.user_id,
                    action_id=confirm.action_id,
                )
                if err is not None or entry is None:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "ERROR",
                        "session_id": session_id,
                        "payload": {
                            "error": f"Pending UI action cannot be confirmed ({err or 'not_found'})",
                            "action_id": confirm.action_id,
                            "reason": err or "not_found",
                        },
                    })
                    continue

                if not confirm.approved:
                    _record_ui_action_audit(
                        session_id,
                        {
                            "action_id": entry.action.action_id,
                            "op": entry.action.op,
                            "user_id": confirm.user_id,
                            "status": "cancelled",
                            "timestamp": time.time(),
                        },
                    )
                    await _send_json_locked(websocket, send_lock, {
                        "type": "UI_ACTION_CANCELLED",
                        "session_id": session_id,
                        "payload": entry.action.model_dump(),
                    })
                    continue

                stream_to_wait = active_stream_task
                wait_target = (
                    stream_to_wait
                    if (stream_to_wait is not None and not stream_to_wait.done())
                    else None
                )
                should_defer = (
                    wait_target is not None and entry.action.op in BACKEND_MUTATING_TIER2_OPS
                ) or confirm_exec_lock.locked()
                if should_defer:
                    confirm_task = asyncio.create_task(
                        _execute_confirmed_task(entry.action, confirm.user_id, wait_target)
                    )
                    pending_confirm_tasks.add(confirm_task)
                    confirm_task.add_done_callback(pending_confirm_tasks.discard)
                else:
                    await _execute_confirmed_task(entry.action, confirm.user_id, None)

            # 7.10 UI Action Execution / Undo Audit Event
            elif msg_type == "UI_ACTION_RESULT":
                try:
                    result = UIActionResultPayload.model_validate(payload)
                except Exception as res_err:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "ERROR",
                        "session_id": session_id,
                        "payload": {"error": f"Invalid UI_ACTION_RESULT: {str(res_err)}"},
                    })
                    continue

                audit_entry = {**result.model_dump(), "timestamp": time.time()}
                _record_ui_action_audit(session_id, audit_entry)
                logger.info(
                    "UI_ACTION_RESULT session=%s user=%s action=%s op=%s status=%s",
                    session_id,
                    result.user_id,
                    result.action_id,
                    result.op,
                    result.status,
                )
                await _send_json_locked(websocket, send_lock, {
                    "type": "UI_ACTION_RESULT_ACK",
                    "session_id": session_id,
                    "payload": result.model_dump(),
                })

            # 8. Default ACK
            else:
                await _send_json_locked(websocket, send_lock, {
                    "type": "ACK",
                    "session_id": session_id,
                    "payload": {
                        "received_type": msg_type,
                        "timestamp": time.time(),
                    },
                })

    except WebSocketDisconnect:
        await stop_active_stream()
        for ct in list(pending_confirm_tasks):
            ct.cancel()
        if pending_confirm_tasks:
            await asyncio.gather(*pending_confirm_tasks, return_exceptions=True)
        ctx = _SESSION_CONTEXTS.pop(session_id, None)
        if ctx and ctx.get("target_file") and hasattr(facade, "trigger_sleep_consolidation"):
            facade.trigger_sleep_consolidation(
                ctx.get("user_id", "guest_01"),
                ctx["target_file"],
                ctx.get("target_section", ""),
                reason="ws_disconnect",
            )
        _SESSION_WIDGET_STATES.pop(session_id, None)
        _SESSION_BOARD_STATES.pop(session_id, None)
        _SESSION_TELEMETRY.pop(session_id, None)
        _SESSION_AMBIENT_COPILOT.pop(session_id, None)
        _ACTIVE_LESSON_CANCELS.pop(session_id, None)
        telemetry_observer.reset_session(session_id)
        _PENDING_UI_ACTIONS.clear_session(session_id)
        _UI_ACTION_AUDIT.pop(session_id, None)
        for tk in [k for k in _SIM_COACHING_TRACKER if k[0] == session_id]:
            _SIM_COACHING_TRACKER.pop(tk, None)
        manager.disconnect(session_id)
        logger.info(f"WebSocket session disconnected: {session_id}")
    except Exception as exc:
        await stop_active_stream()
        for ct in list(pending_confirm_tasks):
            ct.cancel()
        if pending_confirm_tasks:
            await asyncio.gather(*pending_confirm_tasks, return_exceptions=True)
        _SESSION_CONTEXTS.pop(session_id, None)
        _SESSION_WIDGET_STATES.pop(session_id, None)
        _SESSION_BOARD_STATES.pop(session_id, None)
        _SESSION_TELEMETRY.pop(session_id, None)
        _SESSION_AMBIENT_COPILOT.pop(session_id, None)
        _ACTIVE_LESSON_CANCELS.pop(session_id, None)
        telemetry_observer.reset_session(session_id)
        _PENDING_UI_ACTIONS.clear_session(session_id)
        _UI_ACTION_AUDIT.pop(session_id, None)
        for tk in [k for k in _SIM_COACHING_TRACKER if k[0] == session_id]:
            _SIM_COACHING_TRACKER.pop(tk, None)
        manager.disconnect(session_id)
        logger.error(f"WebSocket error in session {session_id}: {exc}")
