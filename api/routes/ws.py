"""WebSocket endpoint for real-time telemetry, HITL prerequisite checks, and streaming."""

import asyncio
import copy
import json
import logging
import threading
import time
import uuid
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from api.demo_guard import BLOCKED_UI_OPS, is_demo_active
from api.dependencies import get_learning_app
from application.contracts import LessonRequest, QuestionRequest, ResumeLessonRequest
from application.events import EventKind
from application.facade import LearningApplication
from config.settings import settings
from core.i18n import normalize_lang, tr
from core.schemas import (
    TelemetrySignal,
    UIAction,
    UIActionConfirmPayload,
    UIActionResultPayload,
    WorkspaceTelemetrySnapshot,
)
from runtime.protocols import coerce_text_content, parse_json_object
from runtime.telemetry_observer import TelemetryObserver, _coerce_snapshot, evaluate_proactive_gate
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
_SESSION_COLD_START_EMITTED: Dict[str, set[str]] = {}
_SESSION_LAST_PROACTIVE_OFFER: Dict[str, Dict[str, Any]] = {}
_SESSION_CONTINUATION_STATE: Dict[str, Dict[str, Any]] = {}

_AFFIRMATIVE_PROACTIVE_REPLIES = frozenset({
    "ok", "okay", "oke", "okie", "ừ", "ừm", "uh", "um", "vâng", "dạ", "được", "đồng ý",
    "dạy đi", "dạy luôn", "dạy luôn đi", "giảng đi", "giảng luôn", "giảng luôn đi",
    "mở đi", "mở luôn", "mở project đi", "xem project", "học tiếp", "bắt đầu đi", "bắt đầu luôn",
    "yes", "yep", "yeah", "sure", "go ahead", "let's go", "lets go", "teach me", "start", "start lesson", "open it",
})


def _is_affirmative_proactive_reply(text: str) -> bool:
    clean = " ".join(str(text or "").strip().lower().rstrip(".!~").split())
    if not clean or "?" in clean or len(clean) > 48:
        return False
    return clean in _AFFIRMATIVE_PROACTIVE_REPLIES


def _build_lobby_proactive_nudge(
    facade: LearningApplication,
    user_id: str,
    lang: str,
) -> Dict[str, Any]:
    """0-token deterministic CPU ranker for proactive Main Lobby recommendations."""
    courses: List[Dict[str, Any]] = []
    if hasattr(facade, "list_courses"):
        try:
            courses = list(facade.list_courses(user_id=user_id, language=lang) or [])
        except TypeError:
            try:
                courses = list(facade.list_courses(user_id=user_id) or [])
            except Exception:
                courses = []
        except Exception:
            courses = []

    if not courses:
        return {
            "message": tr(
                lang,
                "Chào em! Sảnh học tập đang sẵn sàng — em muốn tải lên tài liệu đầu tiên để tạo môn học mới không?",
                "Welcome! Your workspace is ready — would you like to upload your first study material to create a course?",
            ),
            "suggestions": [
                tr(lang, "Tạo môn học đầu tiên", "Create my first course"),
            ],
            "action_chips": [
                {
                    "id": "lobby_upload",
                    "label": tr(lang, "+ Tạo môn học mới", "+ New Course"),
                    "ui_actions": [
                        {
                            "op": "open_upload_modal",
                            "params": {"mode": "create_course"},
                            "label": tr(lang, "Mở hộp thoại tạo môn học", "Open upload modal"),
                            "reason": "lobby_empty_onboarding",
                        }
                    ],
                }
            ],
            "regime": "COLD_START_STALL",
        }

    # Priority 1: Active Project with uncompleted milestone (prioritize unmet criteria or in-progress)
    best_proj_course: Optional[Dict[str, Any]] = None
    best_proj_ms: Optional[Dict[str, Any]] = None
    best_proj_score = -1
    for c in courses:
        ps = c.get("project_state") if isinstance(c.get("project_state"), dict) else None
        ws = ps.get("workspace") if isinstance(ps, dict) and isinstance(ps.get("workspace"), dict) else None
        if not ps or not ps.get("enabled") or not ws:
            continue
        milestones = [m for m in (ws.get("milestones") or []) if isinstance(m, dict)]
        pending_ms = [m for m in milestones if str(m.get("status") or "") != "completed"]
        if not pending_ms:
            continue
        active_ms = next(
            (m for m in pending_ms if str(m.get("milestone_id") or "") == str(ws.get("active_milestone_id") or "")),
            pending_ms[0],
        )
        revs = [r for r in (active_ms.get("revisions") or []) if isinstance(r, dict)]
        has_unmet = bool(revs and not revs[-1].get("passed", False))
        score = 100 if has_unmet else (70 if str(active_ms.get("status") or "") == "in_progress" else 40)
        if score > best_proj_score:
            best_proj_score = score
            best_proj_course = c
            best_proj_ms = active_ms

    if best_proj_course is not None and best_proj_ms is not None:
        cid = str(best_proj_course.get("course_id") or "")
        ctitle = str(best_proj_course.get("title") or cid)
        pws = best_proj_course["project_state"]["workspace"]
        ptitle = str(pws.get("title") or "Project")
        ms_title = str(best_proj_ms.get("title") or "Milestone 1")
        msg = tr(
            lang,
            f'Dự án "{ptitle}" (môn {ctitle}) đang dở ở cột mốc "{ms_title}" — mình mở thẳng vào Project Studio hoàn thiện nốt nhé?',
            f'Your project "{ptitle}" ({ctitle}) has an active milestone "{ms_title}" — want to jump straight into Project Studio to continue?',
        )
        return {
            "message": msg,
            "suggestions": [
                tr(lang, f"Mở tiếp Project môn {ctitle}", f"Continue {ctitle} Project"),
                tr(lang, "Xem tổng quan tất cả Dự án", "View all Projects"),
            ],
            "action_chips": [
                {
                    "id": f"lobby_proj_{cid}",
                    "label": tr(lang, f"📂 Mở tiếp Project: {ctitle}", f"📂 Continue Project: {ctitle}"),
                    "ui_actions": [
                        {
                            "op": "select_course",
                            "params": {"course_id": cid, "open_tab": "project"},
                            "label": tr(lang, f"Mở Project môn {ctitle}", f"Open {ctitle} Project"),
                            "reason": "lobby_proactive_project",
                        }
                    ],
                },
                {
                    "id": "lobby_all_projects",
                    "label": tr(lang, "📋 Xem tất cả Dự án", "📋 View All Projects"),
                    "ui_actions": [
                        {
                            "op": "switch_hub_view",
                            "params": {"view": "projects"},
                            "label": tr(lang, "Mở danh sách Dự án", "Open Projects Portfolio"),
                            "reason": "lobby_proactive_portfolio",
                        }
                    ],
                },
            ],
            "regime": "COLD_START_STALL",
        }

    # Priority 2: Parked lesson or FSRS due cards
    parked_course = next((c for c in courses if isinstance(c.get("active_parked"), dict) and c["active_parked"].get("section")), None)
    due_course = max(courses, key=lambda c: int(c.get("due_count", 0) or 0), default=None)
    if parked_course is not None:
        cid = str(parked_course.get("course_id") or "")
        ctitle = str(parked_course.get("title") or cid)
        psec = str(parked_course["active_parked"].get("section") or "")
        msg = tr(
            lang,
            f'Môn "{ctitle}" đang tạm dừng ở mục "{psec}" — mình vào học tiếp luôn nhé?',
            f'Your course "{ctitle}" has a paused lesson on "{psec}" — ready to pick up right where you left off?',
        )
        return {
            "message": msg,
            "suggestions": [tr(lang, f"Học tiếp {ctitle}", f"Resume {ctitle}")],
            "action_chips": [
                {
                    "id": f"lobby_resume_{cid}",
                    "label": tr(lang, f"▶ Học tiếp: {ctitle}", f"▶ Resume: {ctitle}"),
                    "ui_actions": [
                        {
                            "op": "select_course",
                            "params": {"course_id": cid},
                            "label": tr(lang, f"Mở môn {ctitle}", f"Open {ctitle}"),
                            "reason": "lobby_proactive_parked",
                        }
                    ],
                }
            ],
            "regime": "COLD_START_STALL",
        }

    if due_course is not None and int(due_course.get("due_count", 0) or 0) > 0:
        cid = str(due_course.get("course_id") or "")
        ctitle = str(due_course.get("title") or cid)
        due_n = int(due_course.get("due_count", 0) or 0)
        msg = tr(
            lang,
            f'Môn "{ctitle}" đang có {due_n} thẻ ghi nhớ FSRS đến hạn ôn — mình ôn nhanh vài phút cho chắc kiến thức nhé?',
            f'"{ctitle}" has {due_n} FSRS review cards due — want a quick refresher before diving into new material?',
        )
        return {
            "message": msg,
            "suggestions": [tr(lang, f"Ôn {due_n} thẻ môn {ctitle}", f"Review {due_n} due cards in {ctitle}")],
            "action_chips": [
                {
                    "id": f"lobby_fsrs_{cid}",
                    "label": tr(lang, f"🧠 Ôn {due_n} thẻ: {ctitle}", f"🧠 Review {due_n} cards: {ctitle}"),
                    "ui_actions": [
                        {
                            "op": "open_fsrs_review",
                            "params": {"course_id": cid},
                            "label": tr(lang, f"Mở ôn tập FSRS môn {ctitle}", f"Open FSRS review for {ctitle}"),
                            "reason": "lobby_proactive_fsrs",
                        }
                    ],
                }
            ],
            "regime": "COLD_START_STALL",
        }

    # Priority 3: Lowest mastery course
    target_c = min(courses, key=lambda c: float((c.get("progress") or {}).get("percent", 0.0) or 0.0))
    cid = str(target_c.get("course_id") or "")
    ctitle = str(target_c.get("title") or cid)
    pct = int(round(float((target_c.get("progress") or {}).get("percent", 0.0) or 0.0)))
    msg = tr(
        lang,
        f'Môn "{ctitle}" hiện đạt {pct}% — hôm nay mình bắt đầu học tiếp môn này hoặc mở Dự án thực hành nhé?',
        f'"{ctitle}" is currently at {pct}% — would you like to jump into this course or check its Project today?',
    )
    return {
        "message": msg,
        "suggestions": [tr(lang, f"Vào học môn {ctitle}", f"Open {ctitle}")],
        "action_chips": [
            {
                "id": f"lobby_open_{cid}",
                "label": tr(lang, f"▶ Vào môn: {ctitle}", f"▶ Open: {ctitle}"),
                "ui_actions": [
                    {
                        "op": "select_course",
                        "params": {"course_id": cid},
                        "label": tr(lang, f"Mở môn {ctitle}", f"Open {ctitle}"),
                        "reason": "lobby_proactive_course",
                    }
                ],
            }
        ],
        "regime": "COLD_START_STALL",
    }


def _build_course_cold_start_nudge(
    facade: LearningApplication,
    payload: Dict[str, Any],
    lang: str,
    telemetry: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """0-token course-wide proactive check-in (Course Main Trunk & Section Pop).

    Mirrors the Main Lobby Advisor's priority order at the course level:
      1. Parked Section Pop (paused lesson in this course)
      2. Active uncompleted Project Milestone in this course
      3. Due FSRS flashcards in this course
      4. Next uncompleted section in the course syllabus (or current section)
    """
    user_id = str(payload.get("user_id") or "guest_01").strip() or "guest_01"
    course_id = _resolve_ws_course_id(facade, payload)
    target_section = str(payload.get("target_section") or (telemetry or {}).get("section_name") or "").strip()
    course_view_mode = str(payload.get("course_view_mode") or (telemetry or {}).get("course_view_mode") or "").strip().lower()
    lesson_tel = (telemetry or {}).get("lesson") if isinstance((telemetry or {}).get("lesson"), Mapping) else {}
    has_parked = bool(lesson_tel.get("has_active_session"))
    proj_enabled = bool((telemetry or {}).get("project_enabled"))
    proj_title = str((telemetry or {}).get("project_title") or "").strip()

    parked_sec = ""
    parked_step_label = ""
    active_ms: Optional[Dict[str, Any]] = None
    done_ms_count = 0
    total_ms_count = 0
    next_unlearned_sec = ""
    due_count = 0

    if course_id and hasattr(facade, "get_course_syllabus_view"):
        try:
            syl = facade.get_course_syllabus_view(
                course_id,
                user_id=user_id,
                polish_with_llm=False,
                language=lang,
            )
            if isinstance(syl, dict):
                parked_list = [p for p in (syl.get("parked_sessions") or []) if isinstance(p, dict) and p.get("section")]
                if parked_list:
                    p0 = parked_list[0]
                    parked_sec = str(p0.get("section") or "").strip()
                    cur_s = int(p0.get("current_step_idx", 0) or 0) + 1
                    tot_s = int(p0.get("total_steps", 0) or 0)
                    if tot_s > 0:
                        parked_step_label = f"{min(cur_s, tot_s)}/{tot_s}"
                    has_parked = True

                completed_secs = {
                    str(h.get("from_section") or "").strip()
                    for h in (syl.get("handovers") or [])
                    if isinstance(h, dict) and str(h.get("from_section") or "").strip()
                }
                for sec_item in (syl.get("sections") or []):
                    if not isinstance(sec_item, dict):
                        continue
                    sname = str(sec_item.get("section") or "").strip()
                    if sname and sname not in completed_secs:
                        next_unlearned_sec = sname
                        break

                p_state = syl.get("project_state") if isinstance(syl.get("project_state"), dict) else {}
                ws_obj = p_state.get("workspace") if isinstance(p_state.get("workspace"), dict) else {}
                if p_state.get("enabled") and not p_state.get("frozen") and ws_obj:
                    proj_enabled = True
                    proj_title = str(ws_obj.get("title") or proj_title).strip()
                    ms_list = [m for m in (ws_obj.get("milestones") or []) if isinstance(m, dict)]
                    total_ms_count = len(ms_list)
                    done_ms_count = sum(1 for m in ms_list if str(m.get("status") or "") == "completed")
                    uncompleted = [m for m in ms_list if str(m.get("status") or "") != "completed"]
                    if uncompleted:
                        act_id = str(ws_obj.get("active_milestone_id") or "")
                        active_ms = next((m for m in uncompleted if str(m.get("milestone_id") or "") == act_id), uncompleted[0])
        except Exception:
            pass

    if course_id and hasattr(facade, "get_due_flashcards"):
        try:
            due_cards = facade.get_due_flashcards(user_id=user_id, limit=20, course_id=course_id) or []
            due_count = len(due_cards)
        except Exception:
            due_count = 0

    recommended_sec = parked_sec or next_unlearned_sec or target_section
    sec_label = recommended_sec or tr(lang, "mục hiện tại", "this section")

    def _project_chip() -> Optional[Dict[str, Any]]:
        if active_ms and active_ms.get("milestone_id"):
            ms_idx = int(active_ms.get("order_index", 0) or 0) + 1
            ms_title = str(active_ms.get("title") or f"M{ms_idx}").strip()
            return {
                "id": f"course_focus_ms_{active_ms['milestone_id']}",
                "label": tr(lang, f"📂 Làm tiếp M{ms_idx}", f"📂 Continue M{ms_idx}"),
                "ui_actions": [
                    {
                        "op": "focus_project_milestone",
                        "params": {"milestone_id": str(active_ms["milestone_id"]), "switch_tab": True},
                        "label": tr(lang, f"Mở cột mốc {ms_title}", f"Open milestone {ms_title}"),
                        "reason": "course_cold_start_project_milestone",
                    }
                ],
            }
        if proj_enabled or proj_title:
            return {
                "id": "course_open_project",
                "label": tr(lang, "📂 Xem Project", "📂 Open Project"),
                "ui_actions": [
                    {
                        "op": "switch_omni_tab",
                        "params": {"tab": "project"},
                        "label": tr(lang, "Mở tab Project Studio", "Open Project Studio"),
                        "reason": "course_cold_start_project",
                    }
                ],
            }
        return None

    # Priority 1: Parked lesson Pop in this course
    if has_parked and (parked_sec or target_section):
        p_sec = parked_sec or target_section
        step_suffix = f" ({parked_step_label})" if parked_step_label else ""
        msg = tr(
            lang,
            f'Chào mừng em quay lại! Trong môn này mục "{p_sec}"{step_suffix} đang học dở — em muốn Thầy mở Bảng giảng tiếp từng bước luôn không?',
            f'Welcome back! Your lesson on "{p_sec}"{step_suffix} is paused — want me to resume Step-by-Step on the Board now?',
        )
        primary_action = (
            {
                "op": "start_lesson",
                "params": {"section": p_sec},
                "label": tr(lang, f"Tiếp tục bài giảng: {p_sec}", f"Resume lesson: {p_sec}"),
                "reason": "course_cold_start_resume_parked",
            }
            if (parked_sec and course_view_mode == "course")
            else {
                "op": "resume_lesson",
                "params": {"action": "continue"},
                "label": tr(lang, f"Tiếp tục bài giảng: {p_sec}", f"Resume lesson: {p_sec}"),
                "reason": "course_cold_start_resume",
            }
        )
        chips: List[Dict[str, Any]] = [
            {
                "id": "course_start_lesson",
                "label": tr(lang, f"▶ Học tiếp: {p_sec}", f"▶ Resume: {p_sec}"),
                "ui_actions": [primary_action],
            }
        ]
        p_chip = _project_chip()
        if p_chip:
            chips.append(p_chip)
        return {
            "message": msg,
            "suggestions": [c["label"] for c in chips],
            "action_chips": chips,
            "regime": "COLD_START_STALL",
        }

    # Priority 2 (on Course Main Trunk): Active uncompleted Project Milestone
    if course_view_mode == "course" and active_ms and total_ms_count > 0 and done_ms_count < total_ms_count:
        ms_idx = int(active_ms.get("order_index", 0) or 0) + 1
        ms_title = str(active_ms.get("title") or f"M{ms_idx}").strip()
        msg = tr(
            lang,
            f'Ở môn này, cột mốc Project M{ms_idx} ("{ms_title}") đang chờ hoàn thiện ({done_ms_count}/{total_ms_count} mốc) — em muốn vào Project làm tiếp hay học mục "{sec_label}" trên Bảng?',
            f'In this course, Project Milestone M{ms_idx} ("{ms_title}") is ready to work on ({done_ms_count}/{total_ms_count} done) — want to open Project Studio or start "{sec_label}" on the Board?',
        )
        chips = []
        p_chip = _project_chip()
        if p_chip:
            chips.append(p_chip)
        chips.append(
            {
                "id": "course_start_lesson",
                "label": tr(lang, f"▶ Dạy từng bước: {sec_label}", f"▶ Teach: {sec_label}"),
                "ui_actions": [
                    {
                        "op": "start_lesson",
                        "params": {"section": recommended_sec} if recommended_sec else {},
                        "label": tr(lang, f"Bắt đầu giảng: {sec_label}", f"Start lesson: {sec_label}"),
                        "reason": "course_cold_start_teach",
                    }
                ],
            }
        )
        return {
            "message": msg,
            "suggestions": [c["label"] for c in chips],
            "action_chips": chips,
            "regime": "COLD_START_STALL",
        }

    # Priority 3 (on Course Main Trunk): Course FSRS due cards
    if course_view_mode == "course" and due_count > 0:
        msg = tr(
            lang,
            f'Môn này đang có {due_count} thẻ FSRS đến hạn ôn — mình ôn nhanh vài phút cho chắc kiến thức, hoặc vào thẳng mục "{sec_label}" nhé?',
            f'This course has {due_count} FSRS cards due for review — want a quick refresher or jump into "{sec_label}"?',
        )
        chips = [
            {
                "id": "course_fsrs_review",
                "label": tr(lang, f"🧠 Ôn {due_count} thẻ FSRS", f"🧠 Review {due_count} cards"),
                "ui_actions": [
                    {
                        "op": "open_fsrs_review",
                        "params": {"course_id": course_id},
                        "label": tr(lang, "Mở ôn tập FSRS", "Open FSRS review"),
                        "reason": "course_cold_start_fsrs",
                    }
                ],
            },
            {
                "id": "course_start_lesson",
                "label": tr(lang, f"▶ Dạy từng bước: {sec_label}", f"▶ Teach: {sec_label}"),
                "ui_actions": [
                    {
                        "op": "start_lesson",
                        "params": {"section": recommended_sec} if recommended_sec else {},
                        "label": tr(lang, f"Bắt đầu giảng: {sec_label}", f"Start lesson: {sec_label}"),
                        "reason": "course_cold_start_teach",
                    }
                ],
            },
        ]
        return {
            "message": msg,
            "suggestions": [c["label"] for c in chips],
            "action_chips": chips,
            "regime": "COLD_START_STALL",
        }

    # Priority 4: Next uncompleted section in syllabus / current section
    msg = tr(
        lang,
        f'Chào em! Mình bắt đầu bài giảng từng bước cho mục "{sec_label}" trên Bảng luôn nhé, hay em muốn ghé qua Project trước?',
        f'Hi there! Shall we start a Step-by-Step lesson on "{sec_label}" on the Board, or check your Project first?',
    )
    primary_action = {
        "op": "start_lesson",
        "params": {"section": recommended_sec} if recommended_sec else {},
        "label": tr(lang, f"Bắt đầu giảng: {sec_label}", f"Start lesson: {sec_label}"),
        "reason": "course_cold_start_teach",
    }
    primary_chip_label = tr(lang, "▶ Dạy từng bước mục này", "▶ Teach Step-by-Step")

    chips = [
        {
            "id": "course_start_lesson",
            "label": primary_chip_label,
            "ui_actions": [primary_action],
        }
    ]
    p_chip = _project_chip()
    if p_chip:
        chips.append(p_chip)
    return {
        "message": msg,
        "suggestions": [
            primary_chip_label.replace("▶ ", ""),
            tr(lang, "Xem Project của môn này", "Open this course's Project"),
        ],
        "action_chips": chips,
        "regime": "COLD_START_STALL",
    }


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


_TELEMETRY_SUBMODEL_KEYS = frozenset({"reader", "board", "graph", "quiz", "simulation", "lesson", "project_studio"})


def _deep_merge_telemetry_dict(existing: Mapping[str, Any], patch: Mapping[str, Any]) -> Dict[str, Any]:
    merged: Dict[str, Any] = copy.deepcopy(dict(existing)) if isinstance(existing, Mapping) else {}
    for key, val in patch.items():
        if key in _TELEMETRY_SUBMODEL_KEYS and isinstance(val, Mapping):
            base_sub = merged.get(key)
            sub_merged = copy.deepcopy(dict(base_sub)) if isinstance(base_sub, Mapping) else {}
            for sub_k, sub_v in val.items():
                if sub_v is not None or sub_k in {
                    "score",
                    "crop_box",
                    "active_milestone_id",
                    "active_milestone_status",
                    "active_deliverable_id",
                }:
                    sub_merged[sub_k] = copy.deepcopy(sub_v)
            merged[key] = sub_merged
        elif val is not None or key in {"discipline_category", "project_title", "project_studio"}:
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
        out["project_studio"] = None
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
                effective_wt["project_studio"] = None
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
    continuation_context: Optional[Dict[str, Any]] = None,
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
                if (
                    event_type == "CHAT_STREAM_EVENT"
                    and isinstance(out_payload, dict)
                    and out_payload.get("await_continuation") is True
                    and isinstance(continuation_context, dict)
                ):
                    cur_hop = int(continuation_context.get("hop_count", 0) or 0)
                    max_hops = min(3, max(1, int(continuation_context.get("max_hops", 3) or 3)))
                    op_name = str(out_payload.get("op") or "").strip().lower()
                    target_sig = f"{op_name}::{json.dumps(out_payload.get('params') or {}, sort_keys=True, ensure_ascii=False)}"
                    seen_ops = set(continuation_context.get("seen_ops") or set())
                    if (
                        cur_hop < max_hops
                        and op_name not in {"start_lesson", "resume_lesson", "restart_lesson"}
                        and target_sig not in seen_ops
                    ):
                        turn_id = str(continuation_context.get("turn_id") or f"turn_{uuid.uuid4().hex[:8]}")
                        out_payload["continuation_turn_id"] = turn_id
                        out_payload["hop_index"] = cur_hop + 1
                        out_payload["max_hops"] = max_hops
                        seen_ops.add(target_sig)
                        _SESSION_CONTINUATION_STATE[session_id] = {
                            "turn_id": turn_id,
                            "action_id": str(out_payload.get("action_id") or ""),
                            "hop_count": cur_hop + 1,
                            "max_hops": max_hops,
                            "seen_ops": seen_ops,
                            "original_query": str(continuation_context.get("original_query") or ""),
                            "user_id": resolved_uid,
                            "target_file": str(continuation_context.get("target_file") or ""),
                            "target_section": str(continuation_context.get("target_section") or ""),
                            "course_id": str(continuation_context.get("course_id") or ""),
                            "language": str(continuation_context.get("language") or ""),
                            "cancelled": False,
                        }
                    else:
                        out_payload["await_continuation"] = False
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
                if is_demo_active(websocket.headers) and entry_action.op in BLOCKED_UI_OPS:
                    raise PermissionError(f"'{entry_action.op}' is disabled in the public demo")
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

            # 1. Telemetry: Learner is idle -> 0-token 3-regime gate + Lobby/Course cold-start + >=90s Sleep-Time
            if msg_type == "PING_IDLE":
                idle_seconds = int(payload.get("idleSeconds", 20) or 20)
                idle_file = str(payload.get("target_file") or "").strip()
                idle_sec = str(payload.get("target_section") or "").strip()
                idle_cid = _resolve_ws_course_id(facade, payload)
                idle_user = str(payload.get("user_id") or session_user_id or "guest_01").strip() or "guest_01"
                idle_reason = str(payload.get("reason") or "").strip().lower()
                idle_lang = normalize_lang(
                    str(payload.get("language") or "").strip()
                    or (facade.get_user_language(idle_user) if hasattr(facade, "get_user_language") else "vi")
                )
                if idle_file or idle_cid:
                    _SESSION_CONTEXTS[session_id] = {
                        "user_id": idle_user,
                        "target_file": idle_file,
                        "target_section": idle_sec,
                        "course_id": idle_cid,
                    }
                if idle_seconds >= 90 and idle_file and hasattr(facade, "trigger_sleep_consolidation"):
                    facade.trigger_sleep_consolidation(idle_user, idle_file, idle_sec, reason="idle_90s")

                # Reconsider-Before-Execute: suppress proactive nudge if currently streaming or learner is in flow
                if _is_session_streaming(session_id, active_stream_task) and idle_reason in {"lobby_cold_start", "course_cold_start", "wheel_spinning"}:
                    continue

                latest_tel = _SESSION_TELEMETRY.get(session_id) or {}
                scope_key = f"course:{idle_cid or idle_file}" if (idle_cid or idle_file) else "lobby"
                emitted_scopes = _SESSION_COLD_START_EMITTED.setdefault(session_id, set())

                # Reset opposite scope so returning to lobby or entering another course gets 1 fresh welcome
                if scope_key == "lobby":
                    emitted_scopes.difference_update({s for s in emitted_scopes if s.startswith("course:")})
                else:
                    emitted_scopes.discard("lobby")

                if idle_reason in {"lobby_cold_start", "course_cold_start", "wheel_spinning"}:
                    gate = evaluate_proactive_gate(
                        dwell_ms=float(idle_seconds) * 1000.0,
                        interaction_count=int(payload.get("interaction_count", 0) or 0),
                        draft_velocity_cpm=float(payload.get("draft_velocity_cpm", 0.0) or 0.0),
                        draft_delta_60s=int(payload.get("draft_delta_60s", 0) or 0),
                        tab_switches_60s=int(payload.get("tab_switches_60s", 0) or 0),
                        submission_count=int((latest_tel.get("project_studio") or {}).get("submission_count", 0) or 0),
                        unmet_criteria_count=int((latest_tel.get("project_studio") or {}).get("unmet_criteria_count", 0) or 0),
                        is_drawing=bool((latest_tel.get("board") or {}).get("drawing_mode", False)),
                        is_chat_composing=bool(payload.get("is_chat_composing", False)),
                        lesson_active=bool((latest_tel.get("lesson") or {}).get("has_active_session", False) and str((latest_tel.get("lesson") or {}).get("status", "")).upper() == "ACTIVE"),
                        cold_start_already_emitted=(scope_key in emitted_scopes),
                    )
                    if gate["decision"] == "SILENT":
                        continue
                    if gate["decision"] == "TRIGGER_COLD_START":
                        emitted_scopes.add(scope_key)
                        if scope_key == "lobby":
                            nudge = await run_in_threadpool(_build_lobby_proactive_nudge, facade, idle_user, idle_lang)
                        else:
                            nudge = await run_in_threadpool(_build_course_cold_start_nudge, facade, payload, idle_lang, latest_tel)
                    else:
                        nudge = await run_in_threadpool(_build_proactive_nudge, facade, payload)
                        nudge["regime"] = gate["regime"]
                elif scope_key == "lobby":
                    if scope_key in emitted_scopes:
                        continue
                    emitted_scopes.add(scope_key)
                    nudge = await run_in_threadpool(_build_lobby_proactive_nudge, facade, idle_user, idle_lang)
                else:
                    nudge = await run_in_threadpool(_build_proactive_nudge, facade, payload)

                raw_chips = nudge.get("action_chips") if isinstance(nudge.get("action_chips"), list) else []
                norm_chips: List[Dict[str, Any]] = []
                first_offer_actions: List[Dict[str, Any]] = []
                for ch in raw_chips:
                    if not isinstance(ch, dict):
                        continue
                    ch_actions: List[Dict[str, Any]] = []
                    for ua in (ch.get("ui_actions") or []):
                        norm_ua = _normalize_ws_ui_action(session_id, ua)
                        if norm_ua is not None:
                            ch_actions.append(norm_ua)
                    if ch_actions and not first_offer_actions:
                        first_offer_actions = list(ch_actions)
                    norm_chips.append({**ch, "ui_actions": ch_actions})

                if first_offer_actions:
                    _SESSION_LAST_PROACTIVE_OFFER[session_id] = {
                        "ui_actions": first_offer_actions,
                        "scope": scope_key,
                        "created_at": time.time(),
                    }

                await _send_json_locked(websocket, send_lock, {
                    "type": "PROACTIVE_NUDGE",
                    "session_id": session_id,
                    "payload": {
                        "message": nudge["message"],
                        "idleSeconds": idle_seconds,
                        "suggestions": nudge.get("suggestions") or [],
                        "action_chips": norm_chips,
                        "regime": nudge.get("regime", "IDLE_NUDGE"),
                        "scope": scope_key,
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
                    _SESSION_CONTINUATION_STATE.pop(session_id, None)
                    # Fast conversational consent for a recent proactive offer (e.g. "ok" / "dạy đi" / "mở đi")
                    last_offer = _SESSION_LAST_PROACTIVE_OFFER.get(session_id)
                    if (
                        isinstance(last_offer, dict)
                        and (time.time() - float(last_offer.get("created_at", 0.0) or 0.0)) <= 180.0
                        and _is_affirmative_proactive_reply(query)
                        and isinstance(last_offer.get("ui_actions"), list)
                        and last_offer["ui_actions"]
                    ):
                        _SESSION_LAST_PROACTIVE_OFFER.pop(session_id, None)
                        offer_lang = normalize_lang(
                            str(payload.get("language") or "").strip()
                            or (facade.get_user_language(session_user_id) if hasattr(facade, "get_user_language") else "vi")
                        )
                        offer_actions = list(last_offer["ui_actions"])
                        for oa in offer_actions:
                            await _send_json_locked(websocket, send_lock, {
                                "type": "UI_ACTION",
                                "session_id": session_id,
                                "payload": oa,
                            })
                        ack_text = tr(
                            offer_lang,
                            "Tuyệt vời, Thầy mở ngay cho em nhé!",
                            "Great, launching that for you right now!",
                        )
                        await _send_json_locked(websocket, send_lock, {
                            "type": "CHAT_STREAM_EVENT",
                            "session_id": session_id,
                            "payload": {
                                "kind": "final",
                                "content": ack_text,
                                "message": "",
                                "agent_name": "professor",
                                "payload": {"ui_actions": offer_actions},
                            },
                        })
                        continue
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
                            continuation_context={
                                "turn_id": f"turn_{uuid.uuid4().hex[:8]}",
                                "hop_count": 0,
                                "max_hops": 3,
                                "seen_ops": set(),
                                "original_query": query,
                                "target_file": str(req.target_file),
                                "target_section": str(req.target_section),
                                "course_id": str(req.course_id),
                                "language": str(req.language),
                            },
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
                                    "project_studio",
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

            # 7.9.5 Instant Human Barge-In (abort active autonomous UI continuation loop)
            elif msg_type == "HUMAN_BARGE_IN":
                barge_reason = str(payload.get("reason") or "human_barge_in").strip()
                had_loop = session_id in _SESSION_CONTINUATION_STATE
                _SESSION_CONTINUATION_STATE.pop(session_id, None)
                await stop_active_stream()
                await _send_json_locked(websocket, send_lock, {
                    "type": "BARGE_IN_ACK",
                    "session_id": session_id,
                    "payload": {
                        "cancelled": True,
                        "had_active_loop": had_loop,
                        "reason": barge_reason,
                        "timestamp": time.time(),
                    },
                })

            # 7.10 UI Action Execution / Undo Audit Event + Bounded Closed-Loop Continuation (K_max = 3)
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

                if isinstance(result.workspace_telemetry, dict) and result.workspace_telemetry:
                    _merge_session_telemetry(
                        session_id,
                        {"workspace_telemetry": result.workspace_telemetry},
                        resolved_course_id=str(result.workspace_telemetry.get("course_id") or ""),
                    )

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

                cont_state = _SESSION_CONTINUATION_STATE.get(session_id)
                if result.status != "applied" or result.barge_in:
                    _SESSION_CONTINUATION_STATE.pop(session_id, None)
                    continue

                if (
                    isinstance(cont_state, dict)
                    and not cont_state.get("cancelled")
                    and str(cont_state.get("action_id") or "") == str(result.action_id)
                    and int(cont_state.get("hop_count", 0) or 0) <= int(cont_state.get("max_hops", 3) or 3)
                    and not _is_session_streaming(session_id, active_stream_task)
                ):
                    cur_hop = int(cont_state.get("hop_count", 1) or 1)
                    max_hops = min(3, max(1, int(cont_state.get("max_hops", 3) or 3)))
                    _SESSION_CONTINUATION_STATE.pop(session_id, None)
                    settled_tel = copy.deepcopy(_SESSION_TELEMETRY.get(session_id, {}))
                    cont_cid = str(settled_tel.get("course_id") or cont_state.get("course_id") or "").strip()
                    cont_uid = str(result.user_id or cont_state.get("user_id") or session_user_id or "guest_01").strip()
                    cont_lang = str(cont_state.get("language") or "").strip()

                    project_inspect_block = ""
                    if settled_tel.get("active_tab") == "project" and cont_cid and hasattr(facade, "get_project_studio_workspace"):
                        try:
                            p_res = await run_in_threadpool(
                                facade.get_project_studio_workspace,
                                cont_uid,
                                cont_cid,
                                language=cont_lang,
                            )
                            p_ws = p_res.get("workspace") if isinstance(p_res, dict) else None
                            if isinstance(p_ws, dict):
                                pms = [m for m in (p_ws.get("milestones") or []) if isinstance(m, dict)]
                                ams = next(
                                    (m for m in pms if str(m.get("milestone_id") or "") == str(p_ws.get("active_milestone_id") or "")),
                                    pms[0] if pms else None,
                                )
                                if isinstance(ams, dict):
                                    delivs = [d for d in (ams.get("deliverables") or []) if isinstance(d, dict)]
                                    d0 = delivs[0] if delivs else {}
                                    draft_snip = str(d0.get("draft_content") or "")[:1500]
                                    revs = [r for r in (ams.get("revisions") or []) if isinstance(r, dict)]
                                    lrev = revs[-1] if revs else {}
                                    unmet_list = [
                                        str(c.get("criterion_text") or "")[:160]
                                        for c in (lrev.get("criteria_results") or [])
                                        if isinstance(c, dict) and str(c.get("status") or "") != "met"
                                    ]
                                    project_inspect_block = (
                                        f"\n[LIVE PROJECT STUDIO STATE — READ ONLY]\n"
                                        f"Project: {p_ws.get('title', '')} | Milestone: {ams.get('title', '')} ({ams.get('status', '')})\n"
                                        f"Acceptance Criteria: {json.dumps(ams.get('acceptance_criteria') or [], ensure_ascii=False)}\n"
                                        f"Learner Draft ({len(draft_snip)} chars): {draft_snip or '(empty)'}\n"
                                        f"Latest Revision Passed: {lrev.get('passed') if lrev else 'not_submitted'} | Unmet: {json.dumps(unmet_list, ensure_ascii=False)}\n"
                                    )
                        except Exception:
                            project_inspect_block = ""

                    stop_clause = (
                        "This is the FINAL hop (hop 3/3): do NOT emit any further await_continuation UI_ACTION. Conclude with a concise Socratic stopping point."
                        if cur_hop >= max_hops
                        else f"Hop {cur_hop}/{max_hops}: You may emit at most one non-repeating scaffolding UI_ACTION (e.g., pin_project_building_block or highlight_project_criterion) and conclude with 1 Socratic question."
                    )
                    cont_query = (
                        f"[CLOSED_LOOP_CONTINUATION hop={cur_hop}/{max_hops} after UI_ACTION '{result.op}' applied]\n"
                        f"Original learner request: {cont_state.get('original_query', '')}\n"
                        f"Settled active_tab={settled_tel.get('active_tab', '')} course_id={cont_cid}"
                        f"{project_inspect_block}\n"
                        f"{stop_clause} NEVER write or modify learner draft_content."
                    )
                    cont_req = QuestionRequest(
                        user_id=cont_uid,
                        query=cont_query,
                        mode="AUTO_QA",
                        target_file=str(cont_state.get("target_file") or ""),
                        target_section=str(cont_state.get("target_section") or ""),
                        course_id=cont_cid,
                        language=cont_lang,
                        workspace_telemetry=settled_tel,
                    )
                    cancel_ev = _CancelToken()
                    _ACTIVE_LESSON_CANCELS[session_id] = cancel_ev
                    active_stream_task = asyncio.create_task(
                        _stream_application_events(
                            websocket,
                            session_id,
                            lambda req=cont_req, cancel_ev=cancel_ev: facade.stream_ask(req, cancel_event=cancel_ev),
                            "Failed to stream closed-loop continuation",
                            send_lock=send_lock,
                            event_type="CHAT_STREAM_EVENT",
                            session_user_id=cont_uid,
                            continuation_context={
                                **cont_state,
                                "hop_count": cur_hop,
                                "max_hops": max_hops,
                                "course_id": cont_cid,
                            },
                        )
                    )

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
        _SESSION_COLD_START_EMITTED.pop(session_id, None)
        _SESSION_LAST_PROACTIVE_OFFER.pop(session_id, None)
        _SESSION_CONTINUATION_STATE.pop(session_id, None)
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
        _SESSION_COLD_START_EMITTED.pop(session_id, None)
        _SESSION_LAST_PROACTIVE_OFFER.pop(session_id, None)
        _SESSION_CONTINUATION_STATE.pop(session_id, None)
        for tk in [k for k in _SIM_COACHING_TRACKER if k[0] == session_id]:
            _SIM_COACHING_TRACKER.pop(tk, None)
        manager.disconnect(session_id)
        logger.error(f"WebSocket error in session {session_id}: {exc}")
