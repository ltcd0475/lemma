"""WebSocket endpoint for real-time telemetry, HITL prerequisite checks, and streaming."""

import asyncio
import json
import logging
import threading
import time
from typing import Any, Callable, Dict, Iterable, Optional, Tuple
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from api.dependencies import get_learning_app
from application.contracts import LessonRequest, QuestionRequest, ResumeLessonRequest
from application.facade import LearningApplication
from core.i18n import normalize_lang, tr
from runtime.protocols import coerce_text_content, parse_json_object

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


async def _stream_application_events(
    websocket: WebSocket,
    session_id: str,
    stream_factory: Callable[[], Iterable[Any]],
    error_prefix: str,
    send_lock: Optional[asyncio.Lock] = None,
    event_type: str = "LESSON_EVENT",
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
            await _send_json_locked(websocket, lock, {
                "type": event_type,
                "session_id": session_id,
                "payload": {
                    "kind": value.kind.value,
                    "content": value.content,
                    "message": value.message,
                    "agent_name": value.agent_name,
                    "payload": value.payload,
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
            payload = data.get("payload", {})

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
                    req = QuestionRequest(
                        user_id=payload.get("user_id", "guest_01"),
                        query=query,
                        mode=payload.get("mode", "AUTO_QA"),
                        target_file=payload.get("target_file", ""),
                        target_section=target_sec_str,
                        course_id=str(payload.get("course_id") or "").strip(),
                        annotated_image_b64=str(payload.get("annotated_image_b64") or ""),
                        figure_id=str(payload.get("figure_id") or ""),
                        widget_state=merged_widget_state,
                        board_context=board_ctx,
                        focused_element_id=focused_elem,
                        language=str(payload.get("language") or "").strip(),
                        playhead_commit=playhead_commit,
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
                    req = QuestionRequest(
                        user_id=payload.get("user_id", "guest_01"),
                        query=query,
                        mode=payload.get("mode", "AUTO_QA"),
                        target_file=payload.get("target_file", ""),
                        target_section=target_sec_str,
                        course_id=str(payload.get("course_id") or "").strip(),
                        annotated_image_b64=str(payload.get("annotated_image_b64") or ""),
                        figure_id=str(payload.get("figure_id") or ""),
                        widget_state=merged_widget_state,
                        board_context=board_ctx,
                        focused_element_id=focused_elem,
                        language=str(payload.get("language") or "").strip(),
                        playhead_commit=playhead_commit,
                    )
                    if req.target_file or req.course_id:
                        _SESSION_CONTEXTS[session_id] = {
                            "user_id": str(req.user_id),
                            "target_file": str(req.target_file),
                            "target_section": str(req.target_section),
                            "course_id": str(req.course_id),
                        }
                    answer = await run_in_threadpool(facade.ask, req)
                    await _send_json_locked(websocket, send_lock, {
                        "type": "CHAT_RESPONSE",
                        "session_id": session_id,
                        "payload": {
                            "content": answer.content,
                            "metadata": answer.metadata,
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
                    if target_file:
                        _SESSION_CONTEXTS[session_id] = {
                            "user_id": str(user_id),
                            "target_file": str(target_file),
                            "target_section": str(target_section),
                        }
                    step_data = dict(payload.get("step_data") or {"step_title": target_section or "Introduction"})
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
                    raw_depth = str(payload.get("depth_mode") or step_data.get("depth_mode") or "deep").strip().lower()
                    step_data["depth_mode"] = "express" if raw_depth == "express" else "deep"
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
                    )
                    active_stream_task = asyncio.create_task(
                        _stream_application_events(
                            websocket,
                            session_id,
                            lambda req=req: facade.stream_lesson(req),
                            "Failed to stream lesson",
                            send_lock=send_lock,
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
                    if r_file:
                        _SESSION_CONTEXTS[session_id] = {
                            "user_id": r_user,
                            "target_file": r_file,
                            "target_section": r_sec,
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
                    )
                    active_stream_task = asyncio.create_task(
                        _stream_application_events(
                            websocket,
                            session_id,
                            lambda resume_req=resume_req: facade.resume_lesson(resume_req),
                            "Failed to resume lesson",
                            send_lock=send_lock,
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
                        )
                    )
                except Exception as pop_err:
                    await _send_json_locked(websocket, send_lock, {
                        "type": "ERROR",
                        "session_id": session_id,
                        "payload": {"error": f"Failed to pop stack frame: {str(pop_err)}"},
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
        _ACTIVE_LESSON_CANCELS.pop(session_id, None)
        for tk in [k for k in _SIM_COACHING_TRACKER if k[0] == session_id]:
            _SIM_COACHING_TRACKER.pop(tk, None)
        manager.disconnect(session_id)
        logger.info(f"WebSocket session disconnected: {session_id}")
    except Exception as exc:
        await stop_active_stream()
        _SESSION_CONTEXTS.pop(session_id, None)
        _SESSION_WIDGET_STATES.pop(session_id, None)
        _SESSION_BOARD_STATES.pop(session_id, None)
        _ACTIVE_LESSON_CANCELS.pop(session_id, None)
        for tk in [k for k in _SIM_COACHING_TRACKER if k[0] == session_id]:
            _SIM_COACHING_TRACKER.pop(tk, None)
        manager.disconnect(session_id)
        logger.error(f"WebSocket error in session {session_id}: {exc}")
