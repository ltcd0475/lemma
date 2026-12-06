"""Deterministic live workspace telemetry prompt summarizer and anti-spam implicit observer."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import re
import threading
import time
from typing import Any, Callable, Dict, List, Mapping, Optional
import uuid

from core.i18n import normalize_lang, tr
from core.schemas import (
    BoardTelemetry,
    GraphTelemetry,
    ImplicitObservationPayload,
    ImplicitSignalKind,
    LessonTelemetry,
    ProjectStudioTelemetry,
    QuizTelemetry,
    ReaderTelemetry,
    SimulationTelemetry,
    TelemetrySignal,
    UIAction,
    WorkspaceTelemetrySnapshot,
)

QUIZ_HESITATION_MIN_FLIPS = 2
QUIZ_HESITATION_MIN_CHANGES = 3
DIFFICULT_PAGE_DWELL_SECONDS = 45.0
PER_FINGERPRINT_COOLDOWN_SECONDS = 180.0
GLOBAL_SESSION_COOLDOWN_SECONDS = 90.0
DEFAULT_MAX_OBSERVATIONS_PER_SESSION = 6


def _collapse_ws(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _safe_int(val: Any, default: int = 0) -> int:
    if isinstance(val, bool) or val is None:
        return default
    try:
        if isinstance(val, float):
            if not math.isfinite(val):
                return default
            return int(val)
        if isinstance(val, str):
            stripped = val.strip()
            if not stripped:
                return default
            fval = float(stripped)
            if not math.isfinite(fval):
                return default
            return int(fval) if any(c in stripped for c in ".eE") else int(stripped)
        return int(val)
    except (TypeError, ValueError, OverflowError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    if isinstance(val, bool) or val is None:
        return default
    try:
        num = float(val)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError, OverflowError):
        return default


def _safe_bool(val: Any, default: bool = False) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        if isinstance(val, float) and not math.isfinite(val):
            return default
        return bool(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in {"false", "0", "no", "n", "off", ""}:
            return False
        if low in {"true", "1", "yes", "y", "on"}:
            return True
        return default
    return bool(val)


_TELEMETRY_SUBMODELS: Dict[str, Any] = {
    "reader": ReaderTelemetry,
    "board": BoardTelemetry,
    "graph": GraphTelemetry,
    "quiz": QuizTelemetry,
    "simulation": SimulationTelemetry,
    "lesson": LessonTelemetry,
    "project_studio": ProjectStudioTelemetry,
}


def _validate_model_per_field(model_cls: Any, raw: Mapping[str, Any]) -> Any:
    """Validate a Pydantic telemetry model, sanitizing only offending fields on failure."""
    try:
        return model_cls.model_validate(raw)
    except Exception:
        clean_fields: Dict[str, Any] = {}
        for field_name in model_cls.model_fields:
            if field_name not in raw or raw[field_name] is None:
                continue
            val = raw[field_name]
            try:
                model_cls.model_validate({field_name: val})
                clean_fields[field_name] = val
            except Exception:
                continue
        return model_cls.model_validate(clean_fields)


def _coerce_snapshot(
    snapshot: WorkspaceTelemetrySnapshot | Mapping[str, Any] | None,
) -> Optional[WorkspaceTelemetrySnapshot]:
    if snapshot is None:
        return None
    if isinstance(snapshot, WorkspaceTelemetrySnapshot):
        return snapshot
    if isinstance(snapshot, Mapping):
        if not snapshot:
            return None
        try:
            return WorkspaceTelemetrySnapshot.model_validate(snapshot)
        except Exception:
            # Per-field and per-submodel sanitization so one invalid sub-field
            # never wipes valid sibling telemetry sections.
            safe: Dict[str, Any] = {}
            for key in (
                "captured_at_ms",
                "user_id",
                "language",
                "studio_theme",
                "course_id",
                "document_name",
                "section_name",
                "subsection_idx",
                "course_view_mode",
                "depth_mode",
                "active_tab",
                "quiz_sub_mode",
                "stage_lock",
                "is_tutor_collapsed",
                "discipline_category",
                "project_enabled",
                "project_frozen",
                "project_title",
            ):
                if key in snapshot and snapshot[key] is not None:
                    val = snapshot[key]
                    try:
                        WorkspaceTelemetrySnapshot.model_validate({key: val})
                        safe[key] = val
                    except Exception:
                        continue
            for sub_key, sub_cls in _TELEMETRY_SUBMODELS.items():
                raw_sub = snapshot.get(sub_key)
                if isinstance(raw_sub, Mapping):
                    safe[sub_key] = _validate_model_per_field(sub_cls, raw_sub)
            try:
                return WorkspaceTelemetrySnapshot.model_validate(safe)
            except Exception:
                return WorkspaceTelemetrySnapshot(
                    course_id=str(safe.get("course_id") or ""),
                    document_name=str(safe.get("document_name") or ""),
                    section_name=str(safe.get("section_name") or ""),
                )
    return None


def summarize_telemetry_for_prompt(
    snapshot: WorkspaceTelemetrySnapshot | Mapping[str, Any] | None,
    *,
    max_chars: int = 1000,
) -> str:
    """Serialize live workspace telemetry into a compact, empty-field-omitting prompt summary."""
    if max_chars <= 0:
        return ""
    snap = _coerce_snapshot(snapshot)
    if snap is None:
        return ""

    raw_dict = dict(snapshot) if isinstance(snapshot, Mapping) else None
    segments: List[str] = []

    # 1. Core active mode & tab (+ quiz_sub_mode when relevant)
    if snap.depth_mode:
        segments.append(f"depth={snap.depth_mode}")

    if snap.active_tab:
        has_fsrs = bool(
            snap.active_tab == "quiz"
            or snap.quiz.due_fsrs_count > 0
            or snap.quiz.active_fsrs_concept_id
            or (raw_dict is not None and "quiz_sub_mode" in raw_dict)
        )
        tab_str = f"tab={snap.active_tab}/{snap.quiz_sub_mode}" if has_fsrs and snap.quiz_sub_mode else f"tab={snap.active_tab}"
        segments.append(tab_str)

    # 2. Reader (PDF/Markdown/Figures page + highlighted text)
    r = snap.reader
    has_reader_explicit = bool(raw_dict is not None and isinstance(raw_dict.get("reader"), Mapping) and raw_dict.get("reader"))
    if (
        r.is_open
        or r.highlighted_text
        or r.source_file
        or r.section
        or r.page_number > 1
        or r.dwell_seconds >= 1
        or (has_reader_explicit and r.page_number >= 1)
    ):
        r_parts = [f"reader={r.mode} p.{r.page_number}"]
        if not r.is_open:
            r_parts.append("open=false")
        if r.dwell_seconds >= 5:
            r_parts.append(f"dwell={int(r.dwell_seconds)}s")
        if r.section and r.section != snap.section_name:
            r_parts.append(f'rsec="{_collapse_ws(r.section)[:60]}"')
        if r.source_file and r.source_file != snap.document_name:
            r_parts.append(f'rfile="{_collapse_ws(r.source_file)[:60]}"')
        hl = _collapse_ws(r.highlighted_text)
        if hl:
            r_parts.append(f'highlight="{hl[:180]}"')
        segments.append(" ".join(r_parts))

    # 3. Knowledge Graph selected node + misconception flag
    g = snap.graph
    if g.selected_node_id or g.selected_node_label or g.has_misconception or g.misconception_detail:
        label = _collapse_ws(g.selected_node_label or g.selected_node_id)[:70]
        g_parts = [f'graph_node="{label}"']
        if g.selected_node_id and g.selected_node_label and g.selected_node_id != g.selected_node_label:
            g_parts.append(f"id={g.selected_node_id[:48]}")
        g_parts.append(f"scope={g.scope}")
        if g.has_misconception:
            g_parts.append("MISCONCEPTION=true")
        detail = _collapse_ws(g.misconception_detail)
        if detail:
            g_parts.append(f'detail="{detail[:90]}"')
        segments.append(" ".join(g_parts))

    # 4. Quiz / FSRS state
    q = snap.quiz
    if (
        q.total_questions > 0
        or q.current_question_text
        or q.answered_count > 0
        or q.answer_change_count > 0
        or q.is_graded
        or q.due_fsrs_count > 0
        or q.active_fsrs_concept_id
    ):
        q_idx = q.current_question_idx + 1 if q.total_questions > 0 or q.current_question_text else q.current_question_idx
        q_head = f"quiz=q{q_idx}/{q.total_questions}" if q.total_questions > 0 else f"quiz=q{q_idx}"
        q_parts = [q_head]
        if q.answered_count > 0 or q.total_questions > 0:
            q_parts.append(f"ans={q.answered_count}")
        if q.answer_change_count > 0:
            q_parts.append(f"flips={q.answer_change_count}")
        if q.is_graded:
            q_parts.append(f"graded score={q.score}" if q.score is not None else "graded")
        q_txt = _collapse_ws(q.current_question_text)
        if q_txt:
            q_parts.append(f'q="{q_txt[:140]}"')
        if q.due_fsrs_count > 0:
            q_parts.append(f"fsrs_due={q.due_fsrs_count}")
        if q.active_fsrs_concept_id:
            q_parts.append(f"fsrs_card={_collapse_ws(q.active_fsrs_concept_id)[:50]}")
            if q.is_fsrs_revealed:
                q_parts.append("revealed=true")
        segments.append(" ".join(q_parts))

    # 5. Course / document / section / theme / layout
    ctx_parts: List[str] = []
    if snap.course_id:
        ctx_parts.append(f"course={_collapse_ws(snap.course_id)[:50]}")
    if snap.document_name:
        ctx_parts.append(f"doc={_collapse_ws(snap.document_name)[:60]}")
    if snap.section_name:
        sec_val = _collapse_ws(snap.section_name)[:60]
        if snap.subsection_idx > 0:
            sec_val = f"{sec_val}#sub{snap.subsection_idx}"
        ctx_parts.append(f"sec={sec_val}")
    if snap.course_view_mode == "course":
        ctx_parts.append("view=course")
    if snap.studio_theme:
        ctx_parts.append(f"theme={snap.studio_theme}")
    if snap.language:
        ctx_parts.append(f"lang={snap.language}")
    if snap.stage_lock and snap.stage_lock != "auto":
        ctx_parts.append(f"stage={snap.stage_lock}")
    if snap.is_tutor_collapsed:
        ctx_parts.append("tutor_collapsed=true")
    disc = _collapse_ws(snap.discipline_category) if snap.discipline_category else ""
    if disc:
        ctx_parts.append(f"discipline={disc[:40]}")
    ptitle = _collapse_ws(snap.project_title) if snap.project_title else ""
    if snap.project_enabled or snap.project_frozen or ptitle:
        if snap.project_frozen:
            ctx_parts.append("project=frozen")
        elif snap.project_enabled:
            ctx_parts.append("project=on")
        if ptitle:
            ctx_parts.append(f'project_title="{ptitle[:60]}"')
    if ctx_parts:
        segments.append(" ".join(ctx_parts))

    # 5b. Stage 3 Project Studio pane state
    ps = snap.project_studio
    if ps is not None and not snap.project_frozen and (
        ps.active_milestone_id
        or ps.active_milestone_status
        or ps.active_deliverable_id
        or ps.linked_chapter
        or ps.draft_char_count > 0
        or ps.submission_count > 0
        or ps.pinned_blocks_count > 0
        or ps.unmet_criteria_count > 0
    ):
        ps_parts: List[str] = []
        if ps.active_milestone_id:
            ms_st = f"({ps.active_milestone_status})" if ps.active_milestone_status else ""
            ps_parts.append(f"project_ms={_collapse_ws(ps.active_milestone_id)[:40]}{ms_st}")
        elif ps.active_milestone_status:
            ps_parts.append(f"project_ms_status={_collapse_ws(ps.active_milestone_status)[:24]}")
        if ps.active_deliverable_id:
            ps_parts.append(f"deliv={_collapse_ws(ps.active_deliverable_id)[:40]}")
        if ps.linked_chapter:
            ps_parts.append(f'ms_chap="{_collapse_ws(ps.linked_chapter)[:50]}"')
        ps_parts.append(f"draft_chars={int(ps.draft_char_count)}")
        if ps.submission_count > 0:
            ps_parts.append(f"subs={int(ps.submission_count)}")
        if ps.pinned_blocks_count > 0:
            ps_parts.append(f"blocks={int(ps.pinned_blocks_count)}")
        if ps.unmet_criteria_count > 0:
            ps_parts.append(f"unmet={int(ps.unmet_criteria_count)}")
        segments.append(" ".join(ps_parts))

    # 6. Active lesson state
    les = snap.lesson
    if les.has_active_session or les.status or les.paused_concept:
        l_parts = [f"lesson={_collapse_ws(les.status) or 'active'}"]
        if les.total_steps > 0 or les.current_step_idx > 0:
            l_parts.append(f"step={les.current_step_idx}/{les.total_steps}")
        if les.paused_concept:
            l_parts.append(f'paused="{_collapse_ws(les.paused_concept)[:50]}"')
        segments.append(" ".join(l_parts))

    # 7. Chalkboard state
    b = snap.board
    if b.active_sheet_id or b.items_count > 0 or b.drawing_mode or b.active_item_id:
        b_parts = [f"board={b.active_sheet_id or b.active_sheet_kind}({b.active_sheet_kind})"]
        if b.items_count > 0:
            b_parts.append(f"items={b.items_count}")
        if b.active_item_id:
            b_parts.append(f"focus={b.active_item_id[:40]}")
        if b.drawing_mode:
            b_parts.append("draw=true")
        segments.append(" ".join(b_parts))

    # 8. Simulation state
    sim = snap.simulation
    if sim.active_simulation_id or sim.title or sim.widget_values:
        s_label = _collapse_ws(sim.title or sim.active_simulation_id or "active")[:50]
        s_parts = [f'sim="{s_label}"']
        if sim.widget_values:
            try:
                vals_json = json.dumps(sim.widget_values, ensure_ascii=False, separators=(",", ":"))
            except Exception:
                vals_json = str(sim.widget_values)
            if len(vals_json) > 90:
                vals_json = vals_json[:87] + "..."
            s_parts.append(f"vals={vals_json}")
        segments.append(" ".join(s_parts))

    if not segments:
        return ""

    # Assemble strictly within max_chars, prioritizing earlier segments.
    chosen: List[str] = []
    cur_len = 0
    for seg in segments:
        sep = " | " if chosen else ""
        projected = cur_len + len(sep) + len(seg)
        if projected <= max_chars:
            chosen.append(seg)
            cur_len = projected
        else:
            remaining = max_chars - cur_len - len(sep)
            if not chosen and max_chars >= 4:
                chosen.append(seg[: max_chars - 3] + "...")
            elif remaining >= 24:
                chosen.append(seg[: remaining - 3] + "...")
            break

    result = " | ".join(chosen)
    if len(result) > max_chars:
        result = result[: max(0, max_chars - 3)] + ("..." if max_chars >= 3 else "")
    return result


@dataclass
class _ObserverSessionState:
    ambient_copilot_enabled: bool = True
    last_global_emit_ts: Optional[float] = None
    fingerprint_last_emit_ts: Dict[str, float] = field(default_factory=dict)
    observation_count: int = 0
    emitted_signatures: set[str] = field(default_factory=set)
    last_emitted_observation_id: str = ""


class TelemetryObserver:
    """Deterministic, zero-LLM implicit bottleneck detector with anti-spam token lock."""

    def __init__(
        self,
        *,
        time_fn: Callable[[], float] = time.time,
        per_fingerprint_cooldown_s: float = PER_FINGERPRINT_COOLDOWN_SECONDS,
        global_cooldown_s: float = GLOBAL_SESSION_COOLDOWN_SECONDS,
        max_observations_per_session: int = DEFAULT_MAX_OBSERVATIONS_PER_SESSION,
        quiz_min_flips: int = QUIZ_HESITATION_MIN_FLIPS,
        quiz_min_changes: int = QUIZ_HESITATION_MIN_CHANGES,
        dwell_threshold_s: float = DIFFICULT_PAGE_DWELL_SECONDS,
    ) -> None:
        self._time_fn = time_fn
        self.per_fingerprint_cooldown_s = max(0.0, float(per_fingerprint_cooldown_s))
        self.global_cooldown_s = max(0.0, float(global_cooldown_s))
        self.max_observations_per_session = max(0, int(max_observations_per_session))
        self.quiz_min_flips = max(1, int(quiz_min_flips))
        self.quiz_min_changes = max(1, int(quiz_min_changes))
        self.dwell_threshold_s = max(1.0, float(dwell_threshold_s))
        self._sessions: Dict[str, _ObserverSessionState] = {}
        self._lock = threading.RLock()

    def _get_state(self, session_id: str) -> _ObserverSessionState:
        sid = str(session_id or "default").strip() or "default"
        state = self._sessions.get(sid)
        if state is None:
            state = _ObserverSessionState()
            self._sessions[sid] = state
        return state

    def reset_session(self, session_id: str) -> None:
        sid = str(session_id or "default").strip() or "default"
        with self._lock:
            self._sessions.pop(sid, None)

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()

    def set_ambient_copilot(self, session_id: str, enabled: bool) -> None:
        with self._lock:
            state = self._get_state(session_id)
            state.ambient_copilot_enabled = bool(enabled)

    def is_ambient_copilot_enabled(self, session_id: str) -> bool:
        with self._lock:
            state = self._sessions.get(str(session_id or "default").strip() or "default")
            return True if state is None else bool(state.ambient_copilot_enabled)

    def get_session_stats(self, session_id: str) -> Dict[str, Any]:
        sid = str(session_id or "default").strip() or "default"
        with self._lock:
            state = self._sessions.get(sid)
            if state is None:
                return {
                    "session_id": sid,
                    "ambient_copilot_enabled": True,
                    "observation_count": 0,
                    "last_global_emit_ts": None,
                    "active_fingerprints": 0,
                    "emitted_signatures_count": 0,
                }
            return {
                "session_id": sid,
                "ambient_copilot_enabled": state.ambient_copilot_enabled,
                "observation_count": state.observation_count,
                "last_global_emit_ts": state.last_global_emit_ts,
                "active_fingerprints": len(state.fingerprint_last_emit_ts),
                "emitted_signatures_count": len(state.emitted_signatures),
            }

    @staticmethod
    def _build_payload(
        *,
        kind: ImplicitSignalKind,
        fingerprint: str,
        target_id: str,
        lang: str,
        cooldown_until_ms: int,
        context_meta: Dict[str, Any],
    ) -> ImplicitObservationPayload:
        obs_id = f"obs_{uuid.uuid4().hex[:10]}"
        action_id = f"uia_{uuid.uuid4().hex[:10]}"

        if kind == "quiz_answer_hesitation":
            q_idx = _safe_int(context_meta.get("question_idx"), 0)
            q_num = q_idx + 1
            title = tr(lang, "Gợi ý nhẹ cho câu trắc nghiệm", "Quick quiz hint")
            message = tr(
                lang,
                f"Thầy thấy em đang cân nhắc khá kỹ ở câu {q_num}. Em có muốn Thầy gợi ý hướng loại trừ mà không lộ đáp án không?",
                f"You seem to be weighing options on question {q_num}. Want a gentle elimination hint without spoiling the answer?",
            )
            suggested_prompt = tr(
                lang,
                f"Thầy gợi ý hướng tư duy cho câu trắc nghiệm số {q_num} giúp em nhé (đừng cho đáp án ngay).",
                f"Can you give me a gentle hint for quiz question {q_num} without revealing the answer?",
            )
            ui_actions = [
                UIAction(
                    action_id=action_id,
                    op="focus_quiz_question",
                    params={"question_idx": q_idx},
                    label=tr(lang, f"Xem lại câu {q_num}", f"Focus question {q_num}"),
                    reason=tr(lang, "Học viên đổi đáp án nhiều lần trước khi nộp", "Learner hesitated across multiple answer changes"),
                )
            ]
        elif kind == "misconception_node_click":
            node_label = str(context_meta.get("node_label") or target_id or tr(lang, "khái niệm này", "this concept")).strip()
            detail = str(context_meta.get("misconception_detail") or "").strip()
            title = tr(lang, "Gỡ rối điểm dễ hiểu nhầm", "Clarify a tricky concept")
            if detail:
                message = tr(
                    lang,
                    f"Ở khái niệm **{node_label}**, em từng gặp vướng mắc ({detail[:90]}). Em có muốn Thầy giải thích lại trực giác cốt lõi không?",
                    f"For **{node_label}**, there was a prior misconception ({detail[:90]}). Would you like a quick visual refresher?",
                )
            else:
                message = tr(
                    lang,
                    f"Khái niệm **{node_label}** từng có điểm dễ hiểu nhầm. Em có muốn Thầy kiểm tra nhanh lại phần này cùng em không?",
                    f"You clicked **{node_label}**, which has a flagged misconception. Want a quick intuitive clarification?",
                )
            suggested_prompt = tr(
                lang,
                f"Giải thích lại trực giác và điểm dễ hiểu nhầm của khái niệm '{node_label}' giúp em với.",
                f"Please clarify the intuition and common pitfall behind '{node_label}'.",
            )
            ui_actions = [
                UIAction(
                    action_id=action_id,
                    op="select_graph_node",
                    params={"node_id": target_id or node_label},
                    label=tr(lang, f"Khoanh nút {node_label}", f"Highlight {node_label}"),
                    reason=tr(lang, "Nút đồ thị có cờ hiểu nhầm", "Graph node flagged with misconception"),
                )
            ]
        else:  # difficult_page_dwell
            page_no = max(1, _safe_int(context_meta.get("page_number"), 1))
            sec_name = str(context_meta.get("section") or "").strip()
            title = tr(lang, f"Hỗ trợ đọc trang {page_no}", f"Reading support on page {page_no}")
            where_vi = f"trang {page_no}" + (f" ({sec_name})" if sec_name else "")
            where_en = f"page {page_no}" + (f" ({sec_name})" if sec_name else "")
            message = tr(
                lang,
                f"Em đã dừng khá lâu ở {where_vi}. Em có muốn Thầy tóm tắt nhanh ý chính hoặc giải thích đoạn khó nhất ở trang này không?",
                f"You've spent a while on {where_en}. Would you like a concise breakdown of the toughest part on this page?",
            )
            suggested_prompt = tr(
                lang,
                f"Tóm tắt ngắn gọn và giải thích trực quan nội dung khó ở trang {page_no} giúp em.",
                f"Break down the hardest concept on page {page_no} with a clear intuition.",
            )
            ui_actions = [
                UIAction(
                    action_id=action_id,
                    op="reader_navigate",
                    params={"page_number": page_no},
                    label=tr(lang, f"Mở trang {page_no}", f"Focus page {page_no}"),
                    reason=tr(lang, "Dừng lâu trên trang tài liệu khó", "Extended dwell on difficult page"),
                )
            ]

        return ImplicitObservationPayload(
            observation_id=obs_id,
            kind=kind,
            fingerprint=fingerprint,
            target_id=target_id,
            title=title,
            message=message,
            suggested_prompt=suggested_prompt,
            suggested_ui_actions=ui_actions,
            cooldown_until_ms=cooldown_until_ms,
        )

    def _try_emit(
        self,
        *,
        session_id: str,
        kind: ImplicitSignalKind,
        fingerprint: str,
        target_id: str,
        lang: str,
        dedup_signature: Optional[str],
        context_meta: Dict[str, Any],
        ambient_override: Optional[bool],
        is_stream_active: bool,
    ) -> Optional[ImplicitObservationPayload]:
        with self._lock:
            state = self._get_state(session_id)
            effective_enabled = state.ambient_copilot_enabled if ambient_override is None else bool(ambient_override)
            if not effective_enabled or is_stream_active:
                return None

            if state.observation_count >= self.max_observations_per_session:
                return None

            if dedup_signature and dedup_signature in state.emitted_signatures:
                return None

            now = float(self._time_fn())
            if state.last_global_emit_ts is not None and (now - state.last_global_emit_ts) < self.global_cooldown_s:
                return None

            last_fp_ts = state.fingerprint_last_emit_ts.get(fingerprint)
            if last_fp_ts is not None and (now - last_fp_ts) < self.per_fingerprint_cooldown_s:
                return None

            cooldown_until_ms = max(0, int((now + self.per_fingerprint_cooldown_s) * 1000))
            payload = self._build_payload(
                kind=kind,
                fingerprint=fingerprint,
                target_id=target_id,
                lang=lang,
                cooldown_until_ms=cooldown_until_ms,
                context_meta=context_meta,
            )

            state.last_global_emit_ts = now
            state.fingerprint_last_emit_ts[fingerprint] = now
            state.observation_count += 1
            state.last_emitted_observation_id = payload.observation_id
            if dedup_signature:
                state.emitted_signatures.add(dedup_signature)
            return payload

    def evaluate_signal(
        self,
        session_id: str,
        signal: TelemetrySignal | Mapping[str, Any],
        *,
        is_stream_active: bool = False,
        ambient_copilot_enabled: Optional[bool] = None,
        language: Optional[str] = None,
    ) -> Optional[ImplicitObservationPayload]:
        """Evaluate an explicit TELEMETRY_SIGNAL against threshold & anti-spam gates."""
        if isinstance(signal, TelemetrySignal):
            sig = signal
        elif isinstance(signal, Mapping):
            sig = TelemetrySignal.model_validate(signal)
        else:
            return None

        snap = sig.workspace_telemetry
        metrics = dict(sig.metrics or {})
        effective_ambient = ambient_copilot_enabled
        if (
            "ambient_copilot_enabled" in metrics
            and metrics["ambient_copilot_enabled"] is not None
            and not _safe_bool(metrics["ambient_copilot_enabled"], default=True)
        ):
            effective_ambient = False

        effective_stream_active = bool(
            is_stream_active
            or _safe_bool(metrics.get("is_thinking"), default=False)
            or _safe_bool(metrics.get("is_lesson_streaming"), default=False)
            or _safe_bool(metrics.get("is_stream_active"), default=False)
        )
        resolved_lang = normalize_lang(language or (snap.language if snap is not None else "vi"))
        doc = str(metrics.get("document_name") or (snap.document_name if snap is not None else "") or "").strip()

        dedup_token = str(metrics.get("event_id") or metrics.get("signature") or metrics.get("dedup_key") or "").strip()
        dedup_sig = f"sig:{dedup_token}" if dedup_token else None
        if not dedup_sig and _safe_bool(metrics.get("stationary"), default=False):
            try:
                metrics_hash = json.dumps(metrics, sort_keys=True, ensure_ascii=False, default=str)
            except Exception:
                metrics_hash = str(metrics)
            dedup_sig = f"stationary:{sig.kind}:{sig.fingerprint}:{sig.target_id}:{metrics_hash}"

        if sig.kind == "quiz_answer_hesitation":
            q_snap = snap.quiz if snap is not None else None
            q_idx = _safe_int(metrics.get("question_idx", q_snap.current_question_idx if q_snap else 0), 0)
            is_graded = _safe_bool(metrics.get("is_graded", q_snap.is_graded if q_snap else False), default=False)
            flips = _safe_int(metrics.get("option_flips", metrics.get("flips", metrics.get("answer_change_count", q_snap.answer_change_count if q_snap else 0))), 0)
            changes = _safe_int(metrics.get("total_changes", metrics.get("changes", metrics.get("answer_change_count", q_snap.answer_change_count if q_snap else 0))), 0)
            if is_graded or (flips < self.quiz_min_flips and changes < self.quiz_min_changes):
                return None
            fp = str(sig.fingerprint or "").strip() or f"quiz_answer_hesitation:{doc}:{q_idx}"
            target_id = str(sig.target_id or f"q_{q_idx}").strip()
            return self._try_emit(
                session_id=session_id,
                kind="quiz_answer_hesitation",
                fingerprint=fp,
                target_id=target_id,
                lang=resolved_lang,
                dedup_signature=dedup_sig,
                context_meta={"question_idx": q_idx, "flips": flips, "changes": changes},
                ambient_override=effective_ambient,
                is_stream_active=effective_stream_active,
            )

        if sig.kind == "misconception_node_click":
            g_snap = snap.graph if snap is not None else None
            node_id = str(sig.target_id or metrics.get("node_id") or (g_snap.selected_node_id if g_snap else "") or "").strip()
            node_label = str(metrics.get("node_label") or (g_snap.selected_node_label if g_snap else "") or node_id).strip()
            has_misc = _safe_bool(metrics.get("has_misconception", g_snap.has_misconception if g_snap else False), default=False)
            detail = str(metrics.get("misconception_detail") or (g_snap.misconception_detail if g_snap else "") or "").strip()
            if not has_misc or not (node_id or node_label):
                return None
            fp = str(sig.fingerprint or "").strip() or f"misconception_node_click:{node_id or node_label}"
            return self._try_emit(
                session_id=session_id,
                kind="misconception_node_click",
                fingerprint=fp,
                target_id=node_id or node_label,
                lang=resolved_lang,
                dedup_signature=dedup_sig,
                context_meta={"node_label": node_label, "misconception_detail": detail},
                ambient_override=effective_ambient,
                is_stream_active=effective_stream_active,
            )

        if sig.kind == "difficult_page_dwell":
            r_snap = snap.reader if snap is not None else None
            dwell = _safe_float(metrics.get("dwell_seconds", r_snap.dwell_seconds if r_snap else 0.0), 0.0)
            reader_open = _safe_bool(metrics.get("reader_open", metrics.get("is_open", r_snap.is_open if r_snap else True)), default=True)
            is_paused = bool(
                _safe_bool(metrics.get("is_paused"), default=False)
                or _safe_bool(metrics.get("page_hidden"), default=False)
                or _safe_bool(metrics.get("hidden"), default=False)
            )
            is_difficult = _safe_bool(metrics.get("is_difficult", True), default=True)
            mode = str(metrics.get("mode", r_snap.mode if r_snap else "pdf")).strip().lower()
            page_no = max(1, _safe_int(metrics.get("page_number", r_snap.page_number if r_snap else 1), 1))
            r_file = str(metrics.get("source_file") or (r_snap.source_file if r_snap else "") or doc).strip()
            r_sec = str(metrics.get("section") or (r_snap.section if r_snap else "") or (snap.section_name if snap else "")).strip()
            if not reader_open or is_paused or not is_difficult or mode not in {"pdf", "markdown"} or dwell < self.dwell_threshold_s:
                return None
            fp = str(sig.fingerprint or "").strip() or f"difficult_page_dwell:{r_file}:{page_no}"
            target_id = str(sig.target_id or f"page_{page_no}").strip()
            return self._try_emit(
                session_id=session_id,
                kind="difficult_page_dwell",
                fingerprint=fp,
                target_id=target_id,
                lang=resolved_lang,
                dedup_signature=dedup_sig,
                context_meta={"page_number": page_no, "section": r_sec, "dwell_seconds": dwell},
                ambient_override=effective_ambient,
                is_stream_active=effective_stream_active,
            )

        return None

    def evaluate_snapshot(
        self,
        session_id: str,
        snapshot: WorkspaceTelemetrySnapshot | Mapping[str, Any],
        *,
        is_stream_active: bool = False,
        ambient_copilot_enabled: Optional[bool] = None,
        is_difficult_section: bool = True,
    ) -> Optional[ImplicitObservationPayload]:
        """Evaluate a WorkspaceTelemetrySnapshot heartbeat against bottleneck thresholds & stationary dedup."""
        snap = _coerce_snapshot(snapshot)
        if snap is None:
            return None

        lang = normalize_lang(snap.language)
        doc = str(snap.document_name or snap.reader.source_file or "").strip()

        # Candidate 1: Quiz hesitation
        q = snap.quiz
        if not q.is_graded and q.answer_change_count >= self.quiz_min_flips:
            fp = f"quiz_answer_hesitation:{doc}:{q.current_question_idx}"
            sig = f"snap:quiz:{fp}:{q.answer_change_count}"
            obs = self._try_emit(
                session_id=session_id,
                kind="quiz_answer_hesitation",
                fingerprint=fp,
                target_id=f"q_{q.current_question_idx}",
                lang=lang,
                dedup_signature=sig,
                context_meta={"question_idx": q.current_question_idx, "flips": q.answer_change_count},
                ambient_override=ambient_copilot_enabled,
                is_stream_active=is_stream_active,
            )
            if obs is not None:
                return obs

        # Candidate 2: Misconception graph node click/selection
        g = snap.graph
        node_id = str(g.selected_node_id or g.selected_node_label or "").strip()
        if g.has_misconception and node_id:
            fp = f"misconception_node_click:{node_id}"
            sig = f"snap:graph:{fp}:{g.misconception_detail[:60]}"
            obs = self._try_emit(
                session_id=session_id,
                kind="misconception_node_click",
                fingerprint=fp,
                target_id=node_id,
                lang=lang,
                dedup_signature=sig,
                context_meta={
                    "node_label": g.selected_node_label or node_id,
                    "misconception_detail": g.misconception_detail,
                },
                ambient_override=ambient_copilot_enabled,
                is_stream_active=is_stream_active,
            )
            if obs is not None:
                return obs

        # Candidate 3: Difficult page dwell
        r = snap.reader
        difficult_flag = bool(is_difficult_section or g.has_misconception or q.due_fsrs_count > 0)
        if r.is_open and difficult_flag and r.mode in {"pdf", "markdown"} and r.dwell_seconds >= self.dwell_threshold_s:
            r_file = str(r.source_file or doc).strip()
            fp = f"difficult_page_dwell:{r_file}:{r.page_number}"
            dwell_bucket = int(r.dwell_seconds // self.dwell_threshold_s)
            sig = f"snap:dwell:{fp}:{dwell_bucket}"
            obs = self._try_emit(
                session_id=session_id,
                kind="difficult_page_dwell",
                fingerprint=fp,
                target_id=f"page_{r.page_number}",
                lang=lang,
                dedup_signature=sig,
                context_meta={
                    "page_number": r.page_number,
                    "section": r.section or snap.section_name,
                    "dwell_seconds": r.dwell_seconds,
                },
                ambient_override=ambient_copilot_enabled,
                is_stream_active=is_stream_active,
            )
            if obs is not None:
                return obs

        return None


def evaluate_proactive_gate(
    *,
    dwell_ms: float = 0.0,
    interaction_count: int = 0,
    draft_velocity_cpm: float = 0.0,
    draft_delta_60s: int = 0,
    tab_switches_60s: int = 0,
    submission_count: int = 0,
    unmet_criteria_count: int = 0,
    quiz_flips: int = 0,
    is_drawing: bool = False,
    is_chat_composing: bool = False,
    lesson_active: bool = False,
    cold_start_already_emitted: bool = False,
    cold_start_threshold_ms: float = 12_000.0,
) -> Dict[str, Any]:
    """Deterministic <1ms CPU 0-token 3-regime proactive timing gate.

    Regime 1 (FLOW_PROTECTED): Always SILENT when learner is actively typing, drawing, or in an active lesson.
    Regime 2 (COLD_START_STALL): Fires once per visit at >=12s idle with zero interactions (never dead-coded).
    Regime 3 (WHEEL_SPINNING): Fires on tab thrashing without draft progress, repeated failed submissions, or quiz hesitation.
    """
    safe_dwell = max(0.0, _safe_float(dwell_ms, 0.0))
    safe_velocity = max(0.0, _safe_float(draft_velocity_cpm, 0.0))
    safe_tabs = max(0, _safe_int(tab_switches_60s, 0))
    safe_subs = max(0, _safe_int(submission_count, 0))
    safe_unmet = max(0, _safe_int(unmet_criteria_count, 0))
    safe_flips = max(0, _safe_int(quiz_flips, 0))

    # Regime 1: Flow Protection (anti-Clippy)
    if safe_velocity > 15.0 or is_drawing or is_chat_composing or lesson_active:
        return {
            "decision": "SILENT",
            "regime": "FLOW_PROTECTED",
            "score": 0.0,
            "reason": "learner_in_flow",
        }

    # Regime 2: Cold-Start Stall (12s once per course/lobby entry)
    if (
        not cold_start_already_emitted
        and safe_dwell >= max(1000.0, float(cold_start_threshold_ms))
        and max(0, _safe_int(interaction_count, 0)) == 0
        and safe_velocity == 0.0
    ):
        return {
            "decision": "TRIGGER_COLD_START",
            "regime": "COLD_START_STALL",
            "score": 1.0,
            "reason": "cold_start_stall",
        }

    # Regime 3: Wheel-Spinning / Confusion Detection
    tab_thrash = safe_tabs >= 5 and _safe_int(draft_delta_60s, 0) <= 0
    repeated_unmet = safe_subs >= 2 and safe_unmet > 0
    quiz_hesitation = safe_flips >= QUIZ_HESITATION_MIN_FLIPS

    if tab_thrash or repeated_unmet or quiz_hesitation:
        s_thrash = min(1.0, safe_tabs / 6.0)
        p_ws = 0.85 if repeated_unmet else (0.75 if quiz_hesitation else 0.0)
        score = round(max(0.65, 0.45 * s_thrash + 0.55 * p_ws), 3)
        reason = (
            "repeated_unmet_criteria"
            if repeated_unmet
            else ("tab_thrashing" if tab_thrash else "quiz_hesitation")
        )
        return {
            "decision": "TRIGGER_WHEEL_SPINNING",
            "regime": "WHEEL_SPINNING",
            "score": score,
            "reason": reason,
        }

    return {
        "decision": "SILENT",
        "regime": "QUIET_OBSERVING",
        "score": 0.0,
        "reason": "below_threshold",
    }


ImplicitObservationEngine = TelemetryObserver
