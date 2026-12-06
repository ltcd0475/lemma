from concurrent.futures import ThreadPoolExecutor
import json
import re
from typing import Any, Dict, Iterable, List, Literal, Optional, Sequence, Tuple
import uuid

from agents import (
    CriticAgent,
    GraderAgent,
    GraphAgent,
    MemoryAgent,
    ProfessorAgent,
    QuizAgent,
    SimulationAgent,
    SupervisorAgent,
)
from core.evidence_guard import (
    evaluate_misconception_evidence,
    is_uncertainty_reply,
    persist_verified_misconception,
)
from core.i18n import has_vietnamese_diacritics, normalize_lang, resolve_qa_response_lang, tr
from core.visual_practice import resolve_visual_exercise_source
from core.schemas import (
    AgentMessage,
    AgentTask,
    BlackboardState,
    PedagogicalStackFrame,
    PlanStep,
    SectionHandoverDigest,
)
from runtime.protocols import (
    _ARCHETYPE_EN_TITLES,
    agent_result_to_event,
    apply_board_actions,
    build_project_studio_context,
    clean_think_tags,
    coerce_text_content,
    critic_report_to_event,
    has_cross_course_intent,
    has_cross_doc_intent,
    has_whole_doc_intent,
    has_workspace_wide_intent,
    normalize_board_action,
    parse_json_object,
    scope_telemetry_for_course as _scope_telemetry_for_course,
    visual_action_to_board_action,
)
from runtime.ui_action_bus import normalize_ui_action
from runtime.tracing import RuntimeTracer
from runtime.react_tools import ReActToolExecutor, check_math_equivalence


_ORCHESTRATION_AGENTS = {"supervisor", "planner", "critic", "composer", "memory", "graph"}


class MultiAgentRuntime:
    """Executes GraphRAG-grounded cognitive tutoring with ProfessorAgent, Call-Stack, Compaction & Sleep-Time."""

    def __init__(
        self,
        llm_service: Any = None,
        vector_db: Any = None,
        graph_db: Any = None,
        agents: Optional[Dict[str, Any]] = None,
        critic_enabled: bool = False,
        stream_agent_outputs: bool = True,
        tracer: Optional[RuntimeTracer] = None,
        sleep_consolidator: Optional[Any] = None,
        asset_store: Optional[Any] = None,
    ):
        self.llm_service = llm_service
        self.vector_db = vector_db
        self.graph_db = graph_db
        self.critic_enabled = critic_enabled
        self.stream_agent_outputs = stream_agent_outputs
        self.tracer = tracer or RuntimeTracer()
        self.sleep_consolidator = sleep_consolidator
        self.asset_store = asset_store
        self.react_tools = ReActToolExecutor(
            graph_db=self.graph_db,
            vector_db=self.vector_db,
            lookup_fn=self.lookup_past_section,
            project_inspector_fn=self._inspect_project_studio_readonly,
        )
        self.agents = agents or self._build_default_agents()
        self._local_sessions: Dict[str, Dict[str, Any]] = {}

    def _get_asset_store(self) -> Any:
        if self.asset_store is None:
            from database.asset_store import AssetStore

            self.asset_store = AssetStore()
        return self.asset_store

    def _inspect_project_studio_readonly(
        self,
        *,
        user_id: str = "guest_01",
        course_id: str = "",
        milestone_id: str = "",
        language: str = "vi",
    ) -> Optional[Dict[str, Any]]:
        if not course_id or self.graph_db is None:
            return None
        try:
            from application.project_studio_service import ProjectStudioService

            svc = ProjectStudioService(
                graph_store=self.graph_db,
                vector_store=self.vector_db,
            )
            return svc.get_project_state(user_id, course_id, language=language).model_dump()
        except Exception:
            return None

    def _build_default_agents(self) -> Dict[str, Any]:
        tools = {
            "vector_db": self.vector_db,
            "graph_db": self.graph_db,
            "react_tools": self.react_tools,
            "asset_store": self.asset_store,
        }
        return {
            "supervisor": SupervisorAgent(self.llm_service, tools=tools),
            "graph": GraphAgent(self.llm_service, tools=tools),
            "memory": MemoryAgent(self.llm_service, tools=tools),
            "professor": ProfessorAgent(self.llm_service, tools=tools),
            "simulation": SimulationAgent(self.llm_service, tools=tools),
            "critic": CriticAgent(self.llm_service, tools=tools),
            "quiz": QuizAgent(self.llm_service, tools=tools),
            "grader": GraderAgent(self.llm_service, tools=tools),
        }

    def _resolve_lang(self, user_id: str, explicit_language: Any = "") -> str:
        raw = str(explicit_language or "").strip()
        if raw:
            return normalize_lang(raw)
        if self.graph_db is not None and hasattr(self.graph_db, "get_user_language"):
            try:
                return normalize_lang(self.graph_db.get_user_language(user_id))
            except Exception:
                pass
        return "vi"

    _scope_telemetry_for_course = staticmethod(_scope_telemetry_for_course)

    def _resolve_course_id(
        self,
        *,
        course_id: Optional[str] = "",
        target_file: str = "",
        step_data: Optional[Dict[str, Any]] = None,
    ) -> str:
        sd = step_data if isinstance(step_data, dict) else {}
        cid = str(course_id or sd.get("course_id") or "").strip()
        clean_file = str(target_file or "").strip()
        if not cid and clean_file.startswith("course::"):
            cid = clean_file[len("course::"):].strip()
        if not cid and clean_file and self.graph_db is not None and hasattr(self.graph_db, "find_course_by_doc"):
            try:
                found = self.graph_db.find_course_by_doc(clean_file)
                if isinstance(found, dict) and isinstance(found.get("course_id"), str):
                    cid = found["course_id"].strip()
            except Exception:
                cid = ""
        return cid

    def _resolve_session_course_id(
        self,
        *,
        session: Optional[Dict[str, Any]] = None,
        blackboard: Optional[BlackboardState] = None,
        target_file: str = "",
    ) -> str:
        sess = session if isinstance(session, dict) else {}
        bb_cid = blackboard.artifacts.get("course_id") if blackboard is not None else ""
        step_data: Dict[str, Any] = {}
        if isinstance(sess.get("step_data"), dict):
            step_data = sess["step_data"]
        elif sess.get("step_data_json"):
            try:
                parsed = json.loads(str(sess["step_data_json"]))
                if isinstance(parsed, dict):
                    step_data = parsed
            except Exception:
                step_data = {}
        return self._resolve_course_id(
            course_id=bb_cid or sess.get("course_id") or "",
            target_file=target_file,
            step_data=step_data,
        )

    def _resolve_discipline_profile(
        self,
        *,
        course_id: Optional[str] = "",
        target_file: str = "",
        step_data: Optional[Dict[str, Any]] = None,
        workspace_telemetry: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        sd = step_data if isinstance(step_data, dict) else {}
        explicit = sd.get("discipline_profile")
        if hasattr(explicit, "model_dump"):
            return explicit.model_dump()
        if isinstance(explicit, dict) and explicit.get("category"):
            return dict(explicit)

        cid = self._resolve_course_id(course_id=course_id, target_file=target_file, step_data=sd)

        if cid and self.graph_db is not None:
            mode_state = None
            if hasattr(self.graph_db, "get_course_mode_state"):
                try:
                    raw_ms = self.graph_db.get_course_mode_state(cid)
                    if isinstance(raw_ms, dict):
                        mode_state = raw_ms
                except Exception:
                    mode_state = None
            if mode_state is None and hasattr(self.graph_db, "get_course"):
                try:
                    c_obj = self.graph_db.get_course(cid)
                    if isinstance(c_obj, dict) and isinstance(c_obj.get("mode_state"), dict):
                        mode_state = c_obj["mode_state"]
                except Exception:
                    mode_state = None
            if isinstance(mode_state, dict):
                ovr = mode_state.get("discipline_override")
                ovr_cat = ovr.strip().lower() if isinstance(ovr, str) and ovr.strip() else ""
                prof = mode_state.get("discipline_profile")
                prof_dict: Optional[Dict[str, Any]] = None
                if hasattr(prof, "model_dump"):
                    prof_dict = prof.model_dump()
                elif isinstance(prof, dict) and prof.get("category"):
                    prof_dict = dict(prof)
                if ovr_cat:
                    if prof_dict and str(prof_dict.get("category") or "").strip().lower() == ovr_cat:
                        return prof_dict
                    return {"category": ovr_cat}
                if prof_dict:
                    return prof_dict

        if isinstance(workspace_telemetry, dict):
            wt_cid = str(workspace_telemetry.get("course_id") or "").strip()
            if not wt_cid or not cid or wt_cid == cid:
                wt_cat = workspace_telemetry.get("discipline_category")
                if isinstance(wt_cat, str) and wt_cat.strip():
                    return {"category": wt_cat.strip().lower()}
        return None

    def _refresh_project_context(
        self,
        *,
        user_id: str,
        course_id: str = "",
        target_file: str = "",
        target_section: str = "",
        workspace_telemetry: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        try:
            return build_project_studio_context(
                self.graph_db,
                user_id=user_id,
                course_id=course_id,
                target_file=target_file,
                target_section=target_section,
                workspace_telemetry=workspace_telemetry,
            )
        except Exception:
            return None

    def build_blackboard(
        self,
        *,
        user_id: str = "guest_01",
        target_file: str = "",
        target_section: str = "",
        step_data: Optional[Dict[str, Any]] = None,
        macro_context: str = "",
        micro_context: str = "",
        language: str = "",
        workspace_telemetry: Optional[Dict[str, Any]] = None,
        course_id: Optional[str] = "",
    ) -> BlackboardState:
        step_data = step_data or {}
        lang = self._resolve_lang(user_id, language or step_data.get("language") or "")
        cid = self._resolve_course_id(course_id=course_id, target_file=target_file, step_data=step_data)
        bb = BlackboardState(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            language=lang,
            lesson_goal=step_data.get("step_title", "") or step_data.get("content_focus", ""),
            macro_context=macro_context,
            micro_context=micro_context or step_data.get("content_focus", ""),
        )
        if cid:
            bb.artifacts["course_id"] = cid
        scoped_wt = self._scope_telemetry_for_course(workspace_telemetry, cid)
        if scoped_wt:
            bb.artifacts["workspace_telemetry"] = scoped_wt
        disc_prof = self._resolve_discipline_profile(
            course_id=cid or None,
            target_file=target_file,
            step_data=step_data,
            workspace_telemetry=scoped_wt,
        )
        if disc_prof:
            bb.artifacts["discipline_profile"] = disc_prof
        proj_ctx = self._refresh_project_context(
            user_id=user_id,
            course_id=cid,
            target_file=target_file,
            target_section=target_section,
            workspace_telemetry=scoped_wt,
        )
        if proj_ctx:
            bb.artifacts["project_context"] = proj_ctx
        return bb

    @staticmethod
    def _session_key(user_id: str, target_file: str, target_section: str) -> str:
        return f"{user_id}::{target_file}::{target_section}"

    def get_active_session(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
    ) -> Optional[Dict[str, Any]]:
        key = self._session_key(user_id, target_file, target_section)
        if self.graph_db is not None and hasattr(self.graph_db, "get_lesson_session"):
            try:
                remote = self.graph_db.get_lesson_session(user_id, target_file, target_section)
                if isinstance(remote, dict):
                    return dict(remote)
            except Exception as exc:
                print(f"[!] Failed to load lesson session from graph_db: {exc}")
        local = self._local_sessions.get(key)
        return dict(local) if local is not None else None

    def clear_active_session(self, *, user_id: str, target_file: str, target_section: str) -> None:
        key = self._session_key(user_id, target_file, target_section)
        self._local_sessions.pop(key, None)
        if self.graph_db is not None and hasattr(self.graph_db, "clear_lesson_session"):
            try:
                self.graph_db.clear_lesson_session(user_id, target_file, target_section)
            except Exception as exc:
                print(f"[!] Failed to clear lesson session from graph_db: {exc}")

    def clear_user_sessions(self, user_id: str) -> None:
        """Evict all in-memory sessions and pending sleep timers for a user."""
        clean_uid = str(user_id or "").strip()
        if not clean_uid:
            return
        prefix = f"{clean_uid}::"
        for key in [k for k in list(self._local_sessions.keys()) if k.startswith(prefix)]:
            self._local_sessions.pop(key, None)
        if self.sleep_consolidator is not None and hasattr(self.sleep_consolidator, "cancel_user_timers"):
            self.sleep_consolidator.cancel_user_timers(clean_uid)

    def _save_session(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        session_data: Dict[str, Any],
        paused_concept: str = "",
    ) -> None:
        key = self._session_key(user_id, target_file, target_section)
        self._local_sessions[key] = dict(session_data)
        if self.graph_db is not None and hasattr(self.graph_db, "save_lesson_session"):
            try:
                self.graph_db.save_lesson_session(
                    user_id,
                    target_file,
                    target_section,
                    session_data,
                    paused_concept=paused_concept,
                )
            except Exception as exc:
                print(f"[!] Failed to persist lesson session to graph_db: {exc}")

    @staticmethod
    def _ensure_main_frame(blackboard: BlackboardState) -> PedagogicalStackFrame:
        if not blackboard.call_stack:
            board_state = blackboard.artifacts.get("board_state")
            sheet_id = (
                str(board_state.get("active_sheet_id") or "sheet_1")
                if isinstance(board_state, dict)
                else "sheet_1"
            )
            blackboard.call_stack.append(
                PedagogicalStackFrame(
                    frame_id="frame_main",
                    depth=0,
                    frame_type="main",
                    topic=blackboard.lesson_goal or blackboard.target_section or "Bài học chính",
                    board_sheet_id=sheet_id,
                    status="active",
                )
            )
        return blackboard.call_stack[0]

    @staticmethod
    def _serialize_public_stack(blackboard: BlackboardState) -> List[Dict[str, Any]]:
        return [
            frame.model_dump(exclude={"messages"})
            for frame in (blackboard.call_stack or [])
            if frame.status == "active"
        ]

    @staticmethod
    def _synthesize_lesson_notes(blackboard: BlackboardState) -> str:
        """Compile clean pedagogical notes excluding orchestration logs and popped side-thread turns."""
        parts: List[str] = []
        for msg in blackboard.agent_messages:
            if msg.agent_name in _ORCHESTRATION_AGENTS:
                continue
            meta = msg.metadata or {}
            if meta.get("success") is False or meta.get("error"):
                continue
            if meta.get("frame_type") == "side":
                continue
            text = str(msg.content or "").strip()
            if text:
                parts.append(text)
        compiled = "\n\n---\n\n".join(parts)
        blackboard.final_output = compiled
        return compiled

    def compact_frame_if_needed(
        self,
        frame: PedagogicalStackFrame,
        blackboard: BlackboardState,
        max_turns: int = 14,
        max_chars: int = 24000,
    ) -> bool:
        """Compact middle conversation turns inside a stack frame while keeping section text, board_state & last 4 turns."""
        msgs = list(frame.messages or [])
        total_chars = sum(len(str(m.get("content") or "")) for m in msgs)
        if len(msgs) <= max_turns and total_chars <= max_chars:
            return False

        keep_tail = min(4, len(msgs))
        middle = msgs[:-keep_tail] if keep_tail < len(msgs) else []
        tail = msgs[-keep_tail:]
        if not middle:
            return False

        middle_text = "\n".join(
            f"{m.get('role', 'user')}: {str(m.get('content') or '')[:360]}"
            for m in middle
        )
        new_summary = ""
        chat_llm = getattr(self.llm_service, "chat_llm", None) if self.llm_service is not None else None
        if chat_llm is not None and callable(getattr(chat_llm, "invoke", None)):
            try:
                prompt = (
                    "Nén các lượt hội thoại giữa sau thành tối đa 3 gạch đầu dòng tiếng Việt ngắn (< 180 từ), "
                    "giữ lại khái niệm/công thức/lỗi vừa xử lý:\n"
                    + (f"Tóm tắt trước đó: {frame.compacted_summary}\n" if frame.compacted_summary else "")
                    + middle_text[:3000]
                )
                raw = chat_llm.invoke(prompt)
                new_summary = clean_think_tags(coerce_text_content(raw)).strip()
            except Exception:
                new_summary = ""

        if not new_summary:
            snippets = [f"- {m.get('role', 'turn')}: {str(m.get('content') or '')[:140]}" for m in middle[-6:]]
            merged_lines = ([frame.compacted_summary] if frame.compacted_summary else []) + snippets
            new_summary = "\n".join(merged_lines)[-1200:]

        frame.compacted_summary = new_summary[:1200]
        frame.messages = tail
        return True

    def push_side_frame(
        self,
        blackboard: BlackboardState,
        *,
        topic: str,
        focused_element_id: str = "",
    ) -> PedagogicalStackFrame:
        """PUSH Frame 1 onto Call-Stack while preserving Frame 0's main chalkboard sheet."""
        main_frame = self._ensure_main_frame(blackboard)
        board_state = blackboard.artifacts.get("board_state")
        current_sheet = (
            str(board_state.get("active_sheet_id") or main_frame.board_sheet_id or "sheet_1")
            if isinstance(board_state, dict)
            else "sheet_1"
        )

        if len(blackboard.call_stack) > 1 and blackboard.call_stack[-1].frame_type == "side" and blackboard.call_stack[-1].status == "active":
            side = blackboard.call_stack[-1]
            if topic:
                side.topic = topic[:80]
            if focused_element_id:
                side.focused_element_id = focused_element_id
            return side

        side_sheet_id = f"sheet_side_{uuid.uuid4().hex[:4]}"
        side = PedagogicalStackFrame(
            frame_id=f"side_{uuid.uuid4().hex[:6]}",
            depth=1,
            frame_type="side",
            topic=(topic or "Giải đáp phụ")[:80],
            focused_element_id=focused_element_id,
            parent_sheet_id=current_sheet,
            board_sheet_id=side_sheet_id,
            status="active",
        )
        blackboard.call_stack.append(side)
        return side

    def _synthesize_return_digest(
        self, side_frame: PedagogicalStackFrame, language: str = "vi"
    ) -> str:
        lang = normalize_lang(language)
        turns = list(side_frame.messages or [])
        chat_llm = getattr(self.llm_service, "chat_llm", None) if self.llm_service is not None else None
        if chat_llm is not None and callable(getattr(chat_llm, "invoke", None)) and turns:
            try:
                transcript = "\n".join(
                    f"{m.get('role', 'user')}: {str(m.get('content') or '')[:260]}"
                    for m in turns[-4:]
                )
                prompt = (
                    f"Summarize the clarification side-branch outcome below into EXACTLY 1 concise {tr(lang, 'Vietnamese', 'English')} sentence (25-40 words) bridging back into the main lesson:\n"
                    f"Topic asked: {side_frame.topic}\n{transcript}"
                )
                raw = chat_llm.invoke(prompt)
                digest = clean_think_tags(coerce_text_content(raw)).strip()
                if digest:
                    return digest[:260]
            except Exception:
                pass

        last_asst = next(
            (str(m.get("content") or "").strip() for m in reversed(turns) if m.get("role") == "assistant"),
            "",
        )
        preview = last_asst.replace("\n", " ")[:120]
        if preview:
            return tr(
                lang,
                f"Đã làm rõ nhánh phụ về '{side_frame.topic}': {preview}",
                f"Clarified side topic '{side_frame.topic}': {preview}",
            )
        return tr(
            lang,
            f"Đã giải đáp xong thắc mắc phụ về '{side_frame.topic}' và quay lại mạch bài chính.",
            f"Resolved clarification on '{side_frame.topic}' and returned to the main lesson.",
        )

    def _build_public_session(self, raw_session: Dict[str, Any], blackboard: BlackboardState) -> Dict[str, Any]:
        call_stack_public = self._serialize_public_stack(blackboard)
        active_frame = call_stack_public[-1] if call_stack_public else None
        out = {
            k: v
            for k, v in raw_session.items()
            if k not in {"blackboard_json", "step_data_json"}
        }
        out["board_state"] = blackboard.artifacts.get("board_state")
        out["call_stack"] = call_stack_public
        out["active_frame"] = active_frame
        out["section_agenda"] = list(blackboard.artifacts.get("section_agenda") or [])
        return out

    def pop_side_frame(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        resume_after_pop: bool = False,
        language: str = "",
        cancel_event: Any = None,
    ) -> Iterable[Dict[str, Any]]:
        """POP Frame 1, evict raw side messages, inject 1-sentence Return Digest into Frame 0, and restore main sheet."""
        session = self.get_active_session(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
        )
        lang = self._resolve_lang(
            user_id,
            language or (session.get("language") if isinstance(session, dict) else "") or "",
        )
        if not isinstance(session, dict) or not session.get("blackboard_json"):
            yield {
                "type": "status",
                "message": tr(lang, "Hiện đang ở luồng bài chính (Frame 0).", "Already on the main lesson stream (Frame 0)."),
            }
            return

        blackboard = BlackboardState.model_validate_json(session["blackboard_json"])
        blackboard.language = lang
        main_frame = self._ensure_main_frame(blackboard)

        side_frame: Optional[PedagogicalStackFrame] = None
        if len(blackboard.call_stack) > 1 and blackboard.call_stack[-1].frame_type == "side":
            side_frame = blackboard.call_stack.pop()
            side_frame.status = "popped"

        return_digest = (
            self._synthesize_return_digest(side_frame, language=lang)
            if side_frame is not None
            else tr(lang, "Đã quay lại luồng bài giảng chính.", "Returned to main lesson stream.")
        )
        main_frame.return_digest = return_digest
        main_frame.messages.append({"role": "system", "content": f"[Return Digest]: {return_digest}"})
        self.compact_frame_if_needed(main_frame, blackboard)

        # Restore Frame 0's active board sheet
        board_state = blackboard.artifacts.get("board_state")
        if isinstance(board_state, dict) and side_frame is not None and side_frame.parent_sheet_id:
            if any(s.get("sheet_id") == side_frame.parent_sheet_id for s in (board_state.get("sheets") or [])):
                board_state["active_sheet_id"] = side_frame.parent_sheet_id

        updated_session = dict(session)
        updated_session["language"] = lang
        updated_session["board_state"] = board_state
        updated_session["blackboard_json"] = blackboard.model_dump_json()
        self._save_session(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            session_data=updated_session,
            paused_concept=str(updated_session.get("paused_concept") or ""),
        )
        public_session = self._build_public_session(updated_session, blackboard)
        yield {
            "type": "status",
            "agent": "professor",
            "message": tr(lang, f"Đã quay lại bài chính · {return_digest}", f"Returned to main lesson · {return_digest}"),
            "stack_event": "popped",
            "return_digest": return_digest,
            "board_state": board_state,
            "session": public_session,
        }

        if resume_after_pop:
            yield from self.resume_learning(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
                action="continue",
                interactive_checkpoints=True,
                language=lang,
                cancel_event=cancel_event,
            )

    @staticmethod
    def _is_pop_confirmation(text: str) -> bool:
        low = str(text or "").strip().lower()
        phrases = (
            "đã hiểu, quay lại bài chính",
            "quay lại bài chính",
            "em hiểu rồi, quay lại",
            "em hiểu rồi quay lại",
            "ok thầy giảng tiếp bài chính",
            "pop frame",
            "got it, back to main",
            "back to main lesson",
            "return to main lesson",
        )
        return any(p in low for p in phrases)

    def _apply_playhead_truncation(
        self,
        blackboard: BlackboardState,
        playhead_commit: Optional[Dict[str, Any]],
    ) -> bool:
        """Truncate Frame 0 assistant history & board_state strictly to the learner's playhead A."""
        if not isinstance(playhead_commit, dict) or not playhead_commit.get("truncated"):
            return False

        main_frame = self._ensure_main_frame(blackboard)
        committed_text = str(playhead_commit.get("committed_text") or "").strip()
        committed_ids = {
            str(x).strip()
            for x in (playhead_commit.get("committed_board_ids") or [])
            if str(x).strip()
        }
        visible_bs = playhead_commit.get("visible_board_state")
        incoming_tail = [
            dict(item) if isinstance(item, dict) else {"summary": str(item)}
            for item in (playhead_commit.get("unspoken_tail") or [])
            if item
        ]

        if main_frame.messages and main_frame.messages[-1].get("role") == "assistant":
            if committed_text:
                main_frame.messages[-1]["content"] = committed_text
            else:
                main_frame.messages.pop()

        if blackboard.agent_messages and getattr(blackboard.agent_messages[-1], "agent_name", "") == "professor":
            if committed_text:
                blackboard.agent_messages[-1].content = committed_text
            else:
                blackboard.agent_messages.pop()

        cur_board = blackboard.artifacts.get("board_state")
        server_tail_items: List[Dict[str, Any]] = []
        keep_ids = set(committed_ids)
        if not keep_ids and isinstance(visible_bs, dict):
            vis_active = str(visible_bs.get("active_sheet_id") or "")
            for vsh in visible_bs.get("sheets") or []:
                if vis_active and str(vsh.get("sheet_id") or "") != vis_active:
                    continue
                for vit in vsh.get("items") or []:
                    if vit.get("id"):
                        keep_ids.add(str(vit["id"]).strip())
        if isinstance(cur_board, dict) and isinstance(cur_board.get("sheets"), list):
            active_cur_sid = str(cur_board.get("active_sheet_id") or "")
            for csh in cur_board.get("sheets") or []:
                if active_cur_sid and str(csh.get("sheet_id") or "") != active_cur_sid:
                    continue
                for cit in csh.get("items") or []:
                    if cit.get("source_kind") == "student":
                        continue
                    cid = str(cit.get("id") or "").strip()
                    if cid and cid not in keep_ids and not cid.startswith("blank_step_"):
                        c_title = str(cit.get("title") or cit.get("latex") or cit.get("op") or "").strip()[:70]
                        c_narr = str(cit.get("narration") or "").strip()[:80]
                        server_tail_items.append(
                            {
                                "id": cid,
                                "op": str(cit.get("op") or ""),
                                "title": c_title,
                                "summary": f"[{cit.get('op')}] {c_title}" + (f" — {c_narr}" if c_narr else ""),
                            }
                        )

        if isinstance(visible_bs, dict) and isinstance(visible_bs.get("sheets"), list) and visible_bs["sheets"]:
            student_items_by_sheet: Dict[str, List[Dict[str, Any]]] = {}
            if isinstance(cur_board, dict):
                for sh in cur_board.get("sheets") or []:
                    sid = str(sh.get("sheet_id") or "")
                    st_items = [it for it in (sh.get("items") or []) if it.get("source_kind") == "student"]
                    if sid and st_items:
                        student_items_by_sheet[sid] = st_items
            adopted = json.loads(json.dumps(visible_bs, ensure_ascii=False))
            for sh in adopted.get("sheets") or []:
                sid = str(sh.get("sheet_id") or "")
                existing_ids = {str(it.get("id") or "") for it in (sh.get("items") or [])}
                for st_it in student_items_by_sheet.get(sid, []):
                    if str(st_it.get("id") or "") not in existing_ids:
                        sh.setdefault("items", []).append(st_it)
            blackboard.artifacts["board_state"] = adopted
        elif isinstance(cur_board, dict) and isinstance(cur_board.get("sheets"), list):
            active_sid = str(cur_board.get("active_sheet_id") or "")
            for sh in cur_board.get("sheets") or []:
                if active_sid and str(sh.get("sheet_id") or "") != active_sid:
                    continue
                sh["items"] = [
                    it for it in (sh.get("items") or [])
                    if it.get("source_kind") == "student" or str(it.get("id") or "") in committed_ids
                ]
            blackboard.artifacts["board_state"] = cur_board

        if incoming_tail or server_tail_items:
            existing_tail = [
                dict(t) if isinstance(t, dict) else {"summary": str(t)}
                for t in (blackboard.artifacts.get("unspoken_tail") or [])
            ]
            merged: List[Dict[str, Any]] = []
            seen_keys: set[str] = set()
            for item in incoming_tail + server_tail_items + existing_tail:
                key = str(item.get("id") or item.get("summary") or item.get("title") or "").strip()
                if not key or key in seen_keys:
                    continue
                seen_keys.add(key)
                merged.append(item)
                if len(merged) >= 8:
                    break
            blackboard.artifacts["unspoken_tail"] = merged

        last_meta = blackboard.artifacts.get("_last_beat_meta")
        if isinstance(last_meta, dict) and last_meta.get("lesson_complete") and (incoming_tail or server_tail_items):
            last_meta["lesson_complete"] = False
            blackboard.artifacts["_last_beat_meta"] = last_meta
        return True

    @staticmethod
    def _classify_barge_in_route(
        query: str,
        blackboard: BlackboardState,
    ) -> Literal["inline_main", "side_pad"]:
        if len(blackboard.call_stack) > 1 and blackboard.call_stack[-1].frame_type == "side":
            return "side_pad"
        if has_cross_doc_intent(query) or has_cross_course_intent(query):
            return "side_pad"
        low = str(query or "").strip().lower()
        side_cues = (
            "nháp phụ",
            "nhánh phụ",
            "side pad",
            "side branch",
            "ôn lại kiến thức nền",
            "review prerequisites",
            "chương trước",
            "mục trước",
            "previous chapter",
            "earlier section",
        )
        if any(cue in low for cue in side_cues):
            return "side_pad"
        return "inline_main"

    def _seed_section_agenda(
        self,
        blackboard: BlackboardState,
        raw_beats: List[Dict[str, Any]],
        anchor_nodes: List[str],
        lang: str,
    ) -> None:
        if blackboard.artifacts.get("section_agenda"):
            return
        agenda: List[Dict[str, Any]] = []
        if raw_beats:
            for idx, b in enumerate(raw_beats):
                title = self._resolve_beat_title(b, lang, idx + 1)
                if title:
                    agenda.append({"id": f"beat_{idx + 1}", "topic": title, "covered": idx == 0})
        else:
            for idx, node in enumerate(anchor_nodes[:8]):
                clean_n = str(node or "").strip()
                if clean_n:
                    agenda.append({"id": f"node_{idx + 1}", "topic": clean_n, "covered": False})
        if agenda:
            blackboard.artifacts["section_agenda"] = agenda

    @staticmethod
    def _format_unspoken_tail_hint(blackboard: BlackboardState, lang: str) -> str:
        tail = list(blackboard.artifacts.get("unspoken_tail") or [])
        if not tail:
            return ""
        items_desc = "; ".join(
            str(t.get("summary") or t.get("title") or t.get("id") or "").strip()
            for t in tail[:5]
            if isinstance(t, dict)
        ).strip("; ")
        if not items_desc:
            return ""
        return tr(
            lang,
            f" Hãy nối tiếp mượt mà ngay từ phần kế hoạch chưa giảng ({items_desc}) mà không lặp lại bước đã chiếu.",
            f" Seamlessly continue directly from the unshown planned steps ({items_desc}) without repeating already shown lines.",
        )

    @staticmethod
    def _is_continue_confirmation(query: str) -> bool:
        low = str(query or "").strip().lower()
        cues = (
            "hiểu rồi",
            "rõ rồi",
            "tiếp đi",
            "đi tiếp",
            "tiếp tục",
            "ok thầy",
            "got it",
            "makes sense",
            "continue",
            "go on",
            "keep going",
            "next step",
            "ready",
        )
        return len(low) <= 90 and any(c in low for c in cues)

    @staticmethod
    def _is_confusion_question(query: str) -> bool:
        low = str(query or "").strip().lower()
        if "?" in low:
            return True
        cues = (
            "tại sao",
            "vì sao",
            "chưa hiểu",
            "không hiểu",
            "làm sao",
            "nghĩa là gì",
            "why ",
            "how come",
            "what does",
            "confused",
            "don't get",
            "dont get",
            "wait",
        )
        return any(c in low for c in cues)

    def _reconcile_unspoken_tail_after_turn(
        self,
        blackboard: BlackboardState,
        query: str,
        result_meta: Dict[str, Any],
        content: str,
    ) -> None:
        tail = list(blackboard.artifacts.get("unspoken_tail") or [])
        board_actions = list(result_meta.get("board_actions") or [])
        primary_ops = {
            "write_eq",
            "transform_eq",
            "plot_math",
            "vector_space",
            "diagram_flow",
            "matrix_op",
            "trace_step",
            "fill_blank",
        }
        has_new_steps = any(
            isinstance(act, dict)
            and act.get("op") in primary_ops
            and not str(act.get("insert_after") or "").strip()
            for act in board_actions
        )
        emitted_ids = {
            str(act.get("id") or "").strip()
            for act in board_actions
            if isinstance(act, dict) and act.get("id")
        }

        if result_meta.get("lesson_complete"):
            blackboard.artifacts["unspoken_tail"] = []
        elif tail:
            if self._is_continue_confirmation(query) and not self._is_confusion_question(query):
                blackboard.artifacts["unspoken_tail"] = []
            elif has_new_steps:
                remaining: List[Dict[str, Any]] = []
                low_all = f"{content} " + " ".join(
                    str(a.get("title") or a.get("latex") or a.get("narration") or "")
                    for a in board_actions if isinstance(a, dict)
                )
                low_all = low_all.lower()
                for t in tail:
                    if not isinstance(t, dict):
                        continue
                    tid = str(t.get("id") or "").strip()
                    t_sum = str(t.get("summary") or t.get("title") or "").strip().lower()
                    if tid and tid in emitted_ids:
                        continue
                    tokens = [w for w in t_sum.replace("$", "").split() if len(w) >= 4]
                    overlap = sum(1 for w in tokens if w in low_all)
                    if tokens and overlap >= max(1, len(tokens) // 2):
                        continue
                    remaining.append(t)
                blackboard.artifacts["unspoken_tail"] = remaining if len(board_actions) < 2 else []

        agenda = list(blackboard.artifacts.get("section_agenda") or [])
        if agenda:
            if result_meta.get("lesson_complete"):
                for item in agenda:
                    if isinstance(item, dict):
                        item["covered"] = True
            else:
                low_txt = content.lower()
                for item in agenda:
                    if isinstance(item, dict) and not item.get("covered"):
                        topic_words = [w for w in str(item.get("topic") or "").lower().split() if len(w) >= 4]
                        if topic_words and sum(1 for w in topic_words if w in low_txt) >= max(1, len(topic_words) // 2):
                            item["covered"] = True
            blackboard.artifacts["section_agenda"] = agenda

    def _prepare_inline_barge_in_task(
        self,
        *,
        session: Dict[str, Any],
        blackboard: BlackboardState,
        query: str,
        annotated_image_b64: str = "",
        figure_id: str = "",
        focused_element_id: str = "",
        widget_state: Optional[Dict[str, Any]] = None,
    ) -> Tuple[PedagogicalStackFrame, AgentTask]:
        main_frame = self._ensure_main_frame(blackboard)
        main_frame.messages.append({"role": "user", "content": query})
        extra_inst = ""
        if widget_state:
            extra_inst += f"\n[LIVE SIMULATION STATE]: {json.dumps(widget_state, ensure_ascii=False)[:600]}"
        if figure_id:
            extra_inst += f"\n[ACTIVE FIGURE]: {figure_id}"
        task = AgentTask(
            task_id=f"inline_barge_{uuid.uuid4().hex[:6]}",
            agent_name="professor",
            instruction=f"{query}{extra_inst}",
            requires_critic=False,
            metadata={
                "mode": "inline_barge_in",
                "focused_element_id": focused_element_id,
                "annotated_image_b64": annotated_image_b64,
                "figure_id": figure_id,
                "interactive": True,
                "language": blackboard.language,
            },
        )
        return main_frame, task

    def _finalize_inline_barge_in_turn(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        session: Dict[str, Any],
        blackboard: BlackboardState,
        main_frame: PedagogicalStackFrame,
        query: str,
        result: Any,
    ) -> Dict[str, Any]:
        meta = dict(result.message.metadata or {})
        meta["frame_type"] = "main"
        content = str(result.message.content or "")
        if content.strip():
            main_frame.messages.append({"role": "assistant", "content": content})
            self.compact_frame_if_needed(main_frame, blackboard)

        self._reconcile_unspoken_tail_after_turn(blackboard, query, meta, content)
        board_actions = list(meta.get("board_actions") or [])
        pending_blank = session.get("pending_blank")
        if isinstance(pending_blank, dict) and pending_blank.get("id"):
            pb_id = str(pending_blank["id"])
            cur_bs = blackboard.artifacts.get("board_state") or {}
            still_visible = any(
                str(it.get("id") or "") == pb_id
                for sh in (cur_bs.get("sheets") or [])
                for it in (sh.get("items") or [])
            )
            if not still_visible:
                pending_blank = None
        for act in reversed(board_actions):
            if isinstance(act, dict) and act.get("op") == "fill_blank":
                pending_blank = act
                break
        ckpt_dir = meta.get("checkpoint")
        if isinstance(ckpt_dir, dict) and isinstance(ckpt_dir.get("blank"), dict):
            pending_blank = normalize_board_action({"op": "fill_blank", **ckpt_dir["blank"]}, idx=95) or pending_blank

        updated_session = dict(session)
        updated_session["status"] = "WAITING_SOCRATIC"
        updated_session["board_state"] = blackboard.artifacts.get("board_state")
        updated_session["pending_blank"] = pending_blank
        if isinstance(ckpt_dir, dict) and ckpt_dir.get("question"):
            updated_session["pending_question"] = str(ckpt_dir["question"])
        updated_session["blackboard_json"] = blackboard.model_dump_json()
        self._save_session(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            session_data=updated_session,
            paused_concept=str(updated_session.get("paused_concept") or ""),
        )
        public_session = self._build_public_session(updated_session, blackboard)
        visual_actions = [
            b["visual_action"]
            for b in (meta.get("visual_beats") or [])
            if isinstance(b, dict) and b.get("visual_action")
        ]
        return {
            "answer": content,
            "sources": [target_file] if target_file else [],
            "board_actions": board_actions,
            "board_state": blackboard.artifacts.get("board_state"),
            "visual_actions": visual_actions,
            **({"ui_actions": list(meta["ui_actions"])} if meta.get("ui_actions") else {}),
            "stage_directives": list(meta.get("stage_directives") or []),
            "section_agenda": list(blackboard.artifacts.get("section_agenda") or []),
            "unspoken_tail_count": len(blackboard.artifacts.get("unspoken_tail") or []),
            "call_stack": public_session.get("call_stack", []),
            "active_frame": public_session.get("active_frame"),
            "session": public_session,
            "frame_type": "main",
            "frame_tier": "section",
            "scope_tier": "section",
            "scope_label": tr(
                blackboard.language,
                f"Bài giảng 1-1 · {target_section or 'Mục hiện tại'}",
                f"1-on-1 Lesson · {target_section or 'Current Section'}",
            ),
        }

    def _prepare_side_frame_task(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        query: str,
        annotated_image_b64: str = "",
        figure_id: str = "",
        focused_element_id: str = "",
        widget_state: Optional[Dict[str, Any]] = None,
        board_context: Optional[Dict[str, Any]] = None,
        language: str = "",
        workspace_telemetry: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[BlackboardState], Optional[PedagogicalStackFrame], Optional[AgentTask]]:
        session = self.get_active_session(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
        )
        if not isinstance(session, dict) or not session.get("blackboard_json"):
            return None, None, None, None

        blackboard = BlackboardState.model_validate_json(session["blackboard_json"])
        lang = self._resolve_lang(
            user_id,
            language or session.get("language") or getattr(blackboard, "language", "") or "",
        )
        blackboard.language = lang
        cid = self._resolve_session_course_id(
            session=session,
            blackboard=blackboard,
            target_file=target_file,
        )
        if cid:
            blackboard.artifacts["course_id"] = cid
        scoped_wt = self._scope_telemetry_for_course(workspace_telemetry, cid)
        if scoped_wt:
            blackboard.artifacts["workspace_telemetry"] = scoped_wt
        elif isinstance(blackboard.artifacts.get("workspace_telemetry"), dict) and blackboard.artifacts["workspace_telemetry"]:
            rescoped = self._scope_telemetry_for_course(blackboard.artifacts["workspace_telemetry"], cid)
            if rescoped:
                blackboard.artifacts["workspace_telemetry"] = rescoped
        latest_prof = self._resolve_discipline_profile(
            course_id=cid or None,
            target_file=target_file,
            workspace_telemetry=blackboard.artifacts.get("workspace_telemetry") if isinstance(blackboard.artifacts.get("workspace_telemetry"), dict) else None,
        )
        if latest_prof:
            blackboard.artifacts["discipline_profile"] = latest_prof
        latest_proj = self._refresh_project_context(
            user_id=user_id,
            course_id=cid,
            target_file=target_file,
            target_section=target_section,
            workspace_telemetry=blackboard.artifacts.get("workspace_telemetry") if isinstance(blackboard.artifacts.get("workspace_telemetry"), dict) else None,
        )
        if latest_proj:
            blackboard.artifacts["project_context"] = latest_proj
        else:
            blackboard.artifacts.pop("project_context", None)
        if isinstance(board_context, dict) and board_context.get("sheets") and not isinstance(blackboard.artifacts.get("board_state"), dict):
            blackboard.artifacts["board_state"] = board_context

        if len(blackboard.call_stack) > 1 and self._is_pop_confirmation(query):
            return session, blackboard, None, None

        side_frame = self.push_side_frame(
            blackboard,
            topic=query[:60],
            focused_element_id=focused_element_id,
        )
        side_frame.messages.append({"role": "user", "content": query})

        board_state = blackboard.artifacts.get("board_state")
        if not focused_element_id.startswith("stu_"):
            if not isinstance(board_state, dict):
                board_state = apply_board_actions(None, [], default_title=target_section or tr(lang, "Tờ nháp 1", "Sheet 1"))
            if not any(s.get("sheet_id") == side_frame.board_sheet_id for s in (board_state.get("sheets") or [])):
                new_side_sheet = normalize_board_action({
                    "op": "new_sheet",
                    "id": side_frame.board_sheet_id,
                    "sheet_id": side_frame.board_sheet_id,
                    "title": f"{tr(lang, 'Nháp phụ', 'Side Pad')}: {side_frame.topic[:24]}",
                })
                if new_side_sheet:
                    board_state = apply_board_actions(board_state, [new_side_sheet])
            blackboard.artifacts["board_state"] = board_state

        extra_inst = ""
        if widget_state:
            extra_inst += f"\n[LIVE SIMULATION STATE]: {json.dumps(widget_state, ensure_ascii=False)[:600]}"
        if figure_id:
            extra_inst += f"\n[ACTIVE FIGURE]: {figure_id}"

        scope_tier = "section"
        scope_label = f"Nháp phụ · {target_section or 'Mục hiện tại'}"
        lookup_ctx = ""
        resolved_sources = [target_file] if target_file else []

        def _fmt_src(src_id: str) -> str:
            if src_id and self.graph_db is not None and hasattr(self.graph_db, "format_source_label"):
                try:
                    lbl = str(self.graph_db.format_source_label(src_id) or "").strip()
                    if lbl:
                        return lbl
                except Exception:
                    pass
            return src_id

        course_doc_ids = [target_file] if target_file else []
        if target_file and self.graph_db is not None:
            try:
                clean_tf = str(target_file).strip()
                if clean_tf.startswith("course::") and hasattr(self.graph_db, "get_course_doc_ids"):
                    cid = clean_tf[len("course::"):].strip()
                    c_docs = list(self.graph_db.get_course_doc_ids(cid) or []) if cid else []
                    if c_docs:
                        course_doc_ids = c_docs
                elif hasattr(self.graph_db, "find_course_by_doc"):
                    parent_course = self.graph_db.find_course_by_doc(clean_tf)
                    if isinstance(parent_course, dict) and parent_course.get("course_id") and hasattr(self.graph_db, "get_course_doc_ids"):
                        c_docs = list(self.graph_db.get_course_doc_ids(str(parent_course["course_id"])) or [])
                        if c_docs:
                            course_doc_ids = c_docs
            except Exception:
                pass

        probe_fn = getattr(self.vector_db, "probe_candidate_sections", None)
        if callable(probe_fn):
            try:
                if has_cross_doc_intent(query) or has_cross_course_intent(query):
                    lib_hits = probe_fn(query=query, target_file="", limit=4)
                    if isinstance(lib_hits, list):
                        snippets = []
                        lib_srcs: List[str] = []
                        lib_labels: List[str] = []
                        for lh in lib_hits[:3]:
                            if not isinstance(lh, dict):
                                continue
                            lsrc = str(lh.get("source") or "").strip()
                            lsec = str(lh.get("section") or "").strip()
                            ltxt = str(lh.get("page_content") or "").strip()[:900]
                            disp = _fmt_src(lsrc)
                            if ltxt:
                                snippets.append(f"[{disp} · {lsec}]\n{ltxt}")
                            if lsrc and lsrc not in lib_srcs:
                                lib_srcs.append(lsrc)
                            if disp and disp not in lib_labels:
                                lib_labels.append(disp)
                        if snippets:
                            lookup_ctx = "\n\n---\n\n".join(snippets)
                            scope_tier = "library"
                            scope_label = f"Nháp phụ · Đa môn: {', '.join(lib_labels[:2])}" if lib_labels else "Nháp phụ · Đa môn"
                            if lib_srcs:
                                resolved_sources = lib_srcs
                else:
                    course_hits: List[Dict[str, Any]] = []
                    for cid_doc in (course_doc_ids or [target_file]):
                        doc_hits = probe_fn(query=query, target_file=cid_doc, limit=3)
                        if isinstance(doc_hits, list):
                            for dh in doc_hits:
                                if isinstance(dh, dict):
                                    hit_copy = dict(dh)
                                    hit_copy.setdefault("source", cid_doc)
                                    if not str(hit_copy.get("source") or "").strip():
                                        hit_copy["source"] = cid_doc
                                    course_hits.append(hit_copy)
                    course_hits.sort(key=lambda h: float(h.get("score", 0.0) or 0.0), reverse=True)
                    threshold = 0.45 if (has_whole_doc_intent(query) or has_workspace_wide_intent(query)) else 0.68
                    foreign_hits = [
                        dh for dh in course_hits
                        if (
                            str(dh.get("source") or "").strip() != target_file
                            or (
                                str(dh.get("section") or "").strip()
                                and str(dh.get("section") or "").strip() != target_section
                            )
                        )
                        and float(dh.get("score", 0.0) or 0.0) >= threshold
                    ][:2]
                    if foreign_hits:
                        lbls: List[str] = []
                        ext_srcs: List[str] = []
                        snips: List[str] = []
                        for fh in foreign_hits:
                            fsrc = str(fh.get("source") or target_file).strip()
                            fsec = str(fh.get("section") or "").strip()
                            disp = _fmt_src(fsrc)
                            if fh.get("page_content"):
                                hdr = f"{disp} · {fsec}" if fsec and disp != fsrc else (f"{fsec}" if fsec else disp)
                                snips.append(f"[{hdr}]\n{str(fh.get('page_content') or '')[:900]}")
                            if fsec and fsec not in lbls:
                                lbls.append(fsec)
                            elif disp and disp not in lbls:
                                lbls.append(disp)
                            if fsrc and fsrc not in ext_srcs:
                                ext_srcs.append(fsrc)
                        if snips:
                            lookup_ctx = "\n\n---\n\n".join(snips)
                            scope_tier = "document"
                            scope_label = f"Nháp phụ · Trong môn: {', '.join(lbls[:2])}" if lbls else "Nháp phụ · Trong môn"
                            for s in ext_srcs:
                                if s not in resolved_sources:
                                    resolved_sources.append(s)
                    else:
                        max_course_score = max(
                            (float(dh.get("score", 0.0) or 0.0) for dh in course_hits),
                            default=0.0,
                        )
                        if max_course_score < 0.45:
                            lib_hits = probe_fn(query=query, target_file="", limit=4)
                            if isinstance(lib_hits, list):
                                course_doc_set = set(course_doc_ids)
                                ext_hits = [
                                    lh for lh in lib_hits
                                    if isinstance(lh, dict)
                                    and str(lh.get("source") or "").strip() not in course_doc_set
                                    and float(lh.get("score", 0.0) or 0.0) >= 0.58
                                ][:2]
                                if ext_hits:
                                    snips = []
                                    ext_srcs = []
                                    ext_labels = []
                                    for lh in ext_hits:
                                        lsrc = str(lh.get("source") or "").strip()
                                        lsec = str(lh.get("section") or "").strip()
                                        disp = _fmt_src(lsrc)
                                        if lh.get("page_content"):
                                            snips.append(f"[{disp} · {lsec}]\n{str(lh.get('page_content') or '')[:900]}")
                                        if lsrc and lsrc not in ext_srcs:
                                            ext_srcs.append(lsrc)
                                        if disp and disp not in ext_labels:
                                            ext_labels.append(disp)
                                    if snips:
                                        lookup_ctx = "\n\n---\n\n".join(snips)
                                        scope_tier = "library"
                                        scope_label = (
                                            f"Nháp phụ · Liên môn: {', '.join(ext_labels[:2])}"
                                            if ext_labels
                                            else "Nháp phụ · Liên môn"
                                        )
                                        if ext_srcs:
                                            resolved_sources = ext_srcs
            except Exception:
                pass

        task_meta: Dict[str, Any] = {
            "mode": "side_qa",
            "target_sheet_id": side_frame.board_sheet_id,
            "focused_element_id": focused_element_id,
            "annotated_image_b64": annotated_image_b64,
            "figure_id": figure_id,
            "lookup_section_context": lookup_ctx,
            "scope_tier": scope_tier,
            "scope_label": scope_label,
            "sources": resolved_sources,
        }
        if isinstance(blackboard.artifacts.get("workspace_telemetry"), dict) and blackboard.artifacts["workspace_telemetry"]:
            task_meta["workspace_telemetry"] = dict(blackboard.artifacts["workspace_telemetry"])
        task = AgentTask(
            task_id=f"side_qa_{uuid.uuid4().hex[:6]}",
            agent_name="professor",
            instruction=f"{query}{extra_inst}",
            requires_critic=False,
            metadata=task_meta,
        )
        return session, blackboard, side_frame, task

    def _finalize_side_frame_turn(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        session: Dict[str, Any],
        blackboard: BlackboardState,
        side_frame: PedagogicalStackFrame,
        result: Any,
        task_meta: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        task_meta = task_meta or {}
        result.message.metadata["frame_type"] = "side"
        side_frame.messages.append({"role": "assistant", "content": result.message.content})
        self.compact_frame_if_needed(side_frame, blackboard)

        updated_session = dict(session)
        updated_session["board_state"] = blackboard.artifacts.get("board_state")
        updated_session["blackboard_json"] = blackboard.model_dump_json()
        self._save_session(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            session_data=updated_session,
            paused_concept=str(updated_session.get("paused_concept") or ""),
        )
        public_session = self._build_public_session(updated_session, blackboard)
        meta = result.message.metadata or {}
        visual_actions = [
            b["visual_action"]
            for b in (meta.get("visual_beats") or [])
            if isinstance(b, dict) and b.get("visual_action")
        ]
        return {
            "answer": result.message.content,
            "sources": list(task_meta.get("sources") or ([target_file] if target_file else [])),
            "board_actions": list(meta.get("board_actions") or []),
            "board_state": blackboard.artifacts.get("board_state"),
            "visual_actions": visual_actions,
            **({"ui_actions": list(meta["ui_actions"])} if meta.get("ui_actions") else {}),
            "call_stack": public_session.get("call_stack", []),
            "active_frame": public_session.get("active_frame"),
            "session": public_session,
            "frame_type": "side",
            "scope_tier": str(task_meta.get("scope_tier") or "section"),
            "scope_label": str(task_meta.get("scope_label") or ""),
        }

    def _build_course_handovers_context(self, user_id: str, target_file: str) -> str:
        if self.graph_db is None or not target_file or not hasattr(self.graph_db, "list_section_handovers"):
            return ""
        try:
            items = self.graph_db.list_section_handovers(user_id, target_file) or []
            if not items:
                return ""
            lines = [
                f"- {h.get('from_section')}: {str(h.get('summary_text') or '')[:220]}"
                for h in items[-6:]
                if isinstance(h, dict) and h.get("from_section")
            ]
            return ("[COURSE COMPLETED SECTIONS DIGEST]\n" + "\n".join(lines)) if lines else ""
        except Exception:
            return ""

    def _persist_course_trunk_turn(
        self,
        *,
        user_id: str,
        target_file: str,
        query: str,
        answer: str,
        concept_ids: Optional[List[str]] = None,
    ) -> None:
        turn_id = str(uuid.uuid4())
        summary = f"[COURSE_QA] {query[:80]} -> {answer[:140]}"
        if self.vector_db is not None and hasattr(self.vector_db, "upsert_user_memory"):
            try:
                self.vector_db.upsert_user_memory(user_id, turn_id, query, answer, summary)
            except Exception:
                pass
        if self.graph_db is not None and hasattr(self.graph_db, "save_chat_turn"):
            try:
                self.graph_db.save_chat_turn(
                    user_id=user_id,
                    turn_id=turn_id,
                    query=query,
                    raw_answer=answer,
                    summary=summary,
                    concept_ids=list(concept_ids or []),
                    target_file=target_file,
                    target_section="",
                )
            except Exception:
                pass

    def _load_session_and_truncate(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        language: str,
        board_context: Optional[Dict[str, Any]],
        playhead_commit: Optional[Dict[str, Any]],
    ) -> Tuple[Optional[Dict[str, Any]], Optional[BlackboardState], bool]:
        """Load active LessonSession + BlackboardState and apply playhead prefix truncation if requested."""
        session = self.get_active_session(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
        )
        if not isinstance(session, dict) or not session.get("blackboard_json"):
            return None, None, False
        blackboard = BlackboardState.model_validate_json(session["blackboard_json"])
        lang = self._resolve_lang(
            user_id,
            language or session.get("language") or getattr(blackboard, "language", "") or "",
        )
        blackboard.language = lang
        blackboard.artifacts["language"] = lang
        cid = self._resolve_session_course_id(
            session=session,
            blackboard=blackboard,
            target_file=target_file,
        )
        if cid:
            blackboard.artifacts["course_id"] = cid
        if isinstance(blackboard.artifacts.get("workspace_telemetry"), dict) and blackboard.artifacts["workspace_telemetry"]:
            rescoped = self._scope_telemetry_for_course(blackboard.artifacts["workspace_telemetry"], cid)
            if rescoped:
                blackboard.artifacts["workspace_telemetry"] = rescoped
        latest_prof = self._resolve_discipline_profile(
            course_id=cid or None,
            target_file=target_file,
            workspace_telemetry=blackboard.artifacts.get("workspace_telemetry") if isinstance(blackboard.artifacts.get("workspace_telemetry"), dict) else None,
        )
        if latest_prof:
            blackboard.artifacts["discipline_profile"] = latest_prof
        latest_proj = self._refresh_project_context(
            user_id=user_id,
            course_id=cid,
            target_file=target_file,
            target_section=target_section,
            workspace_telemetry=blackboard.artifacts.get("workspace_telemetry") if isinstance(blackboard.artifacts.get("workspace_telemetry"), dict) else None,
        )
        if latest_proj:
            blackboard.artifacts["project_context"] = latest_proj
        else:
            blackboard.artifacts.pop("project_context", None)
        if isinstance(board_context, dict) and board_context.get("sheets") and not isinstance(blackboard.artifacts.get("board_state"), dict):
            blackboard.artifacts["board_state"] = board_context

        truncated = self._apply_playhead_truncation(blackboard, playhead_commit)
        if truncated:
            session = dict(session)
            session["board_state"] = blackboard.artifacts.get("board_state")
            session["blackboard_json"] = blackboard.model_dump_json()
            self._save_session(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
                session_data=session,
                paused_concept=str(session.get("paused_concept") or ""),
            )
        return session, blackboard, truncated

    def ask_in_side_frame(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        query: str,
        annotated_image_b64: str = "",
        figure_id: str = "",
        focused_element_id: str = "",
        widget_state: Optional[Dict[str, Any]] = None,
        board_context: Optional[Dict[str, Any]] = None,
        language: str = "",
        playhead_commit: Optional[Dict[str, Any]] = None,
        workspace_telemetry: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Handle mid-lesson questions: adaptive inline Frame 0 barge-in OR Call-Stack Frame 1 side pad."""
        session_0, bb_0, _ = self._load_session_and_truncate(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            language=language,
            board_context=board_context,
            playhead_commit=playhead_commit,
        )
        if session_0 is None or bb_0 is None:
            return {"error": "No active lesson session."}
        cid_0 = self._resolve_session_course_id(
            session=session_0,
            blackboard=bb_0,
            target_file=target_file,
        )
        if cid_0:
            bb_0.artifacts["course_id"] = cid_0
        scoped_wt_0 = self._scope_telemetry_for_course(workspace_telemetry, cid_0)
        if scoped_wt_0:
            bb_0.artifacts["workspace_telemetry"] = dict(scoped_wt_0)
            inline_prof = self._resolve_discipline_profile(
                course_id=cid_0 or None,
                target_file=target_file,
                workspace_telemetry=bb_0.artifacts["workspace_telemetry"],
            )
            if inline_prof:
                bb_0.artifacts["discipline_profile"] = inline_prof
            inline_proj = self._refresh_project_context(
                user_id=user_id,
                course_id=cid_0,
                target_file=target_file,
                target_section=target_section,
                workspace_telemetry=bb_0.artifacts["workspace_telemetry"],
            )
            if inline_proj:
                bb_0.artifacts["project_context"] = inline_proj
            else:
                bb_0.artifacts.pop("project_context", None)

        wants_inline = bool(
            (playhead_commit and (playhead_commit.get("truncated") or playhead_commit.get("inline_barge_in")))
            or bb_0.artifacts.get("unspoken_tail")
        )
        if wants_inline and self._classify_barge_in_route(query, bb_0) == "inline_main":
            main_frame, inline_task = self._prepare_inline_barge_in_task(
                session=session_0,
                blackboard=bb_0,
                query=query,
                annotated_image_b64=annotated_image_b64,
                figure_id=figure_id,
                focused_element_id=focused_element_id,
                widget_state=widget_state,
            )
            if scoped_wt_0:
                inline_task.metadata["workspace_telemetry"] = dict(scoped_wt_0)
            elif isinstance(bb_0.artifacts.get("workspace_telemetry"), dict) and bb_0.artifacts["workspace_telemetry"]:
                inline_task.metadata["workspace_telemetry"] = dict(bb_0.artifacts["workspace_telemetry"])
            inline_res = self.agents["professor"].run(inline_task, bb_0)
            return self._finalize_inline_barge_in_turn(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
                session=session_0,
                blackboard=bb_0,
                main_frame=main_frame,
                query=query,
                result=inline_res,
            )

        pre_blackboard = BlackboardState.model_validate_json(session_0["blackboard_json"]) if session_0.get("blackboard_json") else None
        session, blackboard, side_frame, task = self._prepare_side_frame_task(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            query=query,
            annotated_image_b64=annotated_image_b64,
            figure_id=figure_id,
            focused_element_id=focused_element_id,
            widget_state=widget_state,
            board_context=board_context,
            language=language,
            workspace_telemetry=scoped_wt_0,
        )
        if session is None or blackboard is None:
            return {"error": "No active lesson session."}
        lang = blackboard.language
        scoped_side_wt = blackboard.artifacts.get("workspace_telemetry")
        if isinstance(scoped_side_wt, dict) and scoped_side_wt and task is not None:
            task.metadata["workspace_telemetry"] = dict(scoped_side_wt)

        if side_frame is None or task is None:
            popped_events = list(
                self.pop_side_frame(
                    user_id=user_id,
                    target_file=target_file,
                    target_section=target_section,
                    resume_after_pop=False,
                    language=lang,
                )
            )
            pop_ev = popped_events[-1] if popped_events else {}
            return {
                "answer": str(pop_ev.get("return_digest") or tr(lang, "Đã quay lại mạch bài chính.", "Returned to main lesson stream.")),
                "stack_event": "popped",
                "return_digest": pop_ev.get("return_digest", ""),
                "board_state": pop_ev.get("board_state"),
                "session": pop_ev.get("session"),
                "call_stack": (pop_ev.get("session") or {}).get("call_stack", []),
                "active_frame": (pop_ev.get("session") or {}).get("active_frame"),
            }

        result = self.agents["professor"].run(task, blackboard)
        if str(task.metadata.get("scope_tier") or "section") in {"document", "library"} and pre_blackboard is not None:
            # Delegate upward to Course Trunk (Frame 0) so Section Pop remains unpolluted
            self._persist_course_trunk_turn(
                user_id=user_id,
                target_file=target_file,
                query=query,
                answer=result.message.content,
            )
            pub_sess = self._build_public_session(session, pre_blackboard)
            raw_ui_actions = list((result.message.metadata or {}).get("ui_actions") or [])
            norm_ui_actions: List[Dict[str, Any]] = []
            for idx, ua in enumerate(raw_ui_actions, start=1):
                norm_ui = normalize_ui_action(
                    ua,
                    idx=idx,
                    workspace_telemetry=blackboard.artifacts.get("workspace_telemetry"),
                    board_context=pre_blackboard.artifacts.get("board_state"),
                    active_session=session,
                )
                if norm_ui is not None:
                    norm_ui_actions.append(norm_ui)
            return {
                "answer": result.message.content,
                "sources": list(task.metadata.get("sources") or ([target_file] if target_file else [])),
                "board_actions": list((result.message.metadata or {}).get("board_actions") or []),
                "ui_actions": norm_ui_actions,
                "board_state": pre_blackboard.artifacts.get("board_state"),
                "session": pub_sess,
                "call_stack": pub_sess.get("call_stack", []),
                "active_frame": pub_sess.get("active_frame"),
                "frame_type": "course",
                "frame_tier": "course",
                "delegated_from_section": target_section,
                "scope_tier": str(task.metadata.get("scope_tier") or "document"),
                "scope_label": str(task.metadata.get("scope_label") or "").replace("Nháp phụ · ", "Mạch chính · "),
            }

        return self._finalize_side_frame_turn(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            session=session,
            blackboard=blackboard,
            side_frame=side_frame,
            result=result,
            task_meta=task.metadata,
        )

    def stream_ask_in_side_frame(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        query: str,
        annotated_image_b64: str = "",
        figure_id: str = "",
        focused_element_id: str = "",
        widget_state: Optional[Dict[str, Any]] = None,
        board_context: Optional[Dict[str, Any]] = None,
        language: str = "",
        cancel_event: Any = None,
        playhead_commit: Optional[Dict[str, Any]] = None,
        workspace_telemetry: Optional[Dict[str, Any]] = None,
    ) -> Iterable[Dict[str, Any]]:
        """Stream inline Frame 0 1-on-1 barge-in OR Call-Stack side Q&A / Course Trunk delegation."""
        session_0, bb_0, _ = self._load_session_and_truncate(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            language=language,
            board_context=board_context,
            playhead_commit=playhead_commit,
        )
        if session_0 is None or bb_0 is None:
            yield {"type": "error", "message": "No active lesson session."}
            return
        cid_0 = self._resolve_session_course_id(
            session=session_0,
            blackboard=bb_0,
            target_file=target_file,
        )
        if cid_0:
            bb_0.artifacts["course_id"] = cid_0
        scoped_wt_0 = self._scope_telemetry_for_course(workspace_telemetry, cid_0)
        if scoped_wt_0:
            bb_0.artifacts["workspace_telemetry"] = dict(scoped_wt_0)
            inline_prof = self._resolve_discipline_profile(
                course_id=cid_0 or None,
                target_file=target_file,
                workspace_telemetry=bb_0.artifacts["workspace_telemetry"],
            )
            if inline_prof:
                bb_0.artifacts["discipline_profile"] = inline_prof
            inline_proj = self._refresh_project_context(
                user_id=user_id,
                course_id=cid_0,
                target_file=target_file,
                target_section=target_section,
                workspace_telemetry=bb_0.artifacts["workspace_telemetry"],
            )
            if inline_proj:
                bb_0.artifacts["project_context"] = inline_proj
            else:
                bb_0.artifacts.pop("project_context", None)

        wants_inline = bool(
            (playhead_commit and (playhead_commit.get("truncated") or playhead_commit.get("inline_barge_in")))
            or bb_0.artifacts.get("unspoken_tail")
        )
        if wants_inline and self._classify_barge_in_route(query, bb_0) == "inline_main":
            main_frame, inline_task = self._prepare_inline_barge_in_task(
                session=session_0,
                blackboard=bb_0,
                query=query,
                annotated_image_b64=annotated_image_b64,
                figure_id=figure_id,
                focused_element_id=focused_element_id,
                widget_state=widget_state,
            )
            if scoped_wt_0:
                inline_task.metadata["workspace_telemetry"] = dict(scoped_wt_0)
            elif isinstance(bb_0.artifacts.get("workspace_telemetry"), dict) and bb_0.artifacts["workspace_telemetry"]:
                inline_task.metadata["workspace_telemetry"] = dict(bb_0.artifacts["workspace_telemetry"])
            yield {
                "type": "status",
                "agent": "professor",
                "message": tr(
                    bb_0.language,
                    "Thầy đang phản hồi trực tiếp trên mạch bài chính...",
                    "Adapting lesson response right on the main track...",
                ),
            }
            agent = self.agents["professor"]
            can_stream = (
                isinstance(agent, ProfessorAgent)
                and type(agent).run is ProfessorAgent.run
                and hasattr(agent, "stream_run")
            )
            inline_res = None
            streamed_ui_actions: List[Dict[str, Any]] = []
            if can_stream:
                for sev in agent.stream_run(inline_task, bb_0, cancel_event=cancel_event):
                    ev_type = sev.get("type")
                    if ev_type in {"_professor_result", "_specialist_result"}:
                        inline_res = sev.get("result")
                    elif ev_type == "ui_action":
                        raw_ui = sev.get("ui_action") if isinstance(sev.get("ui_action"), dict) else sev
                        norm_ui = normalize_ui_action(
                            raw_ui,
                            workspace_telemetry=bb_0.artifacts.get("workspace_telemetry"),
                            board_context=bb_0.artifacts.get("board_state"),
                            active_session=session_0,
                        )
                        if norm_ui is not None:
                            streamed_ui_actions.append(norm_ui)
                            yield {"type": "ui_action", "agent": "professor", **norm_ui}
                    elif ev_type in {"token_delta", "board_action", "visual_action", "stage_directive", "board_narration_delta"}:
                        yield sev
            if inline_res is None:
                inline_res = agent.run(inline_task, bb_0)
                if inline_res.message.content:
                    yield {"type": "token_delta", "agent": "professor", "content": inline_res.message.content}
                for ua in ((inline_res.message.metadata or {}).get("ui_actions") or []):
                    norm_ui = normalize_ui_action(
                        ua,
                        workspace_telemetry=bb_0.artifacts.get("workspace_telemetry"),
                        board_context=bb_0.artifacts.get("board_state"),
                        active_session=session_0,
                    )
                    if norm_ui is not None:
                        streamed_ui_actions.append(norm_ui)
                        yield {"type": "ui_action", "agent": "professor", **norm_ui}
            if inline_res is not None and streamed_ui_actions:
                inline_res.message.metadata["ui_actions"] = list(streamed_ui_actions)

            payload = self._finalize_inline_barge_in_turn(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
                session=session_0,
                blackboard=bb_0,
                main_frame=main_frame,
                query=query,
                result=inline_res,
            )
            answer_text = str(payload.pop("answer", inline_res.message.content))
            yield {
                "type": "final",
                "agent": "professor",
                "content": answer_text,
                **payload,
            }
            return

        pre_blackboard = BlackboardState.model_validate_json(session_0["blackboard_json"]) if session_0.get("blackboard_json") else None
        session, blackboard, side_frame, task = self._prepare_side_frame_task(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            query=query,
            annotated_image_b64=annotated_image_b64,
            figure_id=figure_id,
            focused_element_id=focused_element_id,
            widget_state=widget_state,
            board_context=board_context,
            language=language,
            workspace_telemetry=scoped_wt_0,
        )
        if session is None or blackboard is None:
            yield {"type": "error", "message": "No active lesson session."}
            return
        lang = blackboard.language
        scoped_side_wt = blackboard.artifacts.get("workspace_telemetry")
        if isinstance(scoped_side_wt, dict) and scoped_side_wt and task is not None:
            task.metadata["workspace_telemetry"] = dict(scoped_side_wt)

        if side_frame is None or task is None:
            popped_events = list(
                self.pop_side_frame(
                    user_id=user_id,
                    target_file=target_file,
                    target_section=target_section,
                    resume_after_pop=False,
                    language=lang,
                    cancel_event=cancel_event,
                )
            )
            pop_ev = popped_events[-1] if popped_events else {}
            answer_text = str(pop_ev.get("return_digest") or tr(lang, "Đã quay lại mạch bài chính.", "Returned to main lesson stream."))
            yield {
                "type": "final",
                "agent": "professor",
                "content": answer_text,
                "stack_event": "popped",
                "return_digest": pop_ev.get("return_digest", ""),
                "board_state": pop_ev.get("board_state"),
                "session": pop_ev.get("session"),
                "call_stack": (pop_ev.get("session") or {}).get("call_stack", []),
                "active_frame": (pop_ev.get("session") or {}).get("active_frame"),
            }
            return

        delegated_to_course = str(task.metadata.get("scope_tier") or "section") in {"document", "library"}
        if delegated_to_course:
            handovers_ctx = self._build_course_handovers_context(user_id, target_file)
            if handovers_ctx:
                cur_lookup = str(task.metadata.get("lookup_section_context") or "")
                task.metadata["lookup_section_context"] = f"{handovers_ctx}\n\n{cur_lookup}".strip()
            yield {
                "type": "status",
                "agent": "professor",
                "message": tr(
                    lang,
                    "🌐 Ủy quyền câu hỏi tổng quát lên Mạch chính toàn môn (giữ sạch ngữ cảnh mục đang học)...",
                    "🌐 Delegating broader question to Course Trunk (keeping current section context clean)...",
                ),
            }
        else:
            yield {
                "type": "status",
                "agent": "professor",
                "message": tr(lang, "Thầy đang giải đáp trong nhánh phụ...", "Answering in clarification branch..."),
            }

        agent = self.agents["professor"]
        can_stream = (
            isinstance(agent, ProfessorAgent)
            and type(agent).run is ProfessorAgent.run
            and hasattr(agent, "stream_run")
        )
        result = None
        streamed_ui_actions: List[Dict[str, Any]] = []
        pending_pass1_ui: List[Dict[str, Any]] = []
        pass1_spoken_chars = 0
        if can_stream:
            esc_req: Optional[Dict[str, Any]] = None
            esc_kind = ""
            for sev in agent.stream_run(task, blackboard, cancel_event=cancel_event):
                ev_type = sev.get("type")
                if ev_type in {"escalate_global", "lookup_section"}:
                    esc_kind = str(ev_type)
                    payload_req = sev.get("escalate_global") or sev.get("lookup_section") or {}
                    esc_req = payload_req if isinstance(payload_req, dict) else {"query": query}
                    pending_pass1_ui.clear()
                    streamed_ui_actions = []
                    break
                if ev_type in {"_professor_result", "_specialist_result"}:
                    result = sev.get("result")
                elif ev_type == "ui_action":
                    raw_ui = sev.get("ui_action") if isinstance(sev.get("ui_action"), dict) else sev
                    norm_ui = normalize_ui_action(
                        raw_ui,
                        workspace_telemetry=blackboard.artifacts.get("workspace_telemetry"),
                        board_context=blackboard.artifacts.get("board_state"),
                        active_session=session,
                    )
                    if norm_ui is not None:
                        if pass1_spoken_chars <= 24:
                            pending_pass1_ui.append(norm_ui)
                        else:
                            streamed_ui_actions.append(norm_ui)
                            yield {"type": "ui_action", "agent": "professor", **norm_ui}
                elif ev_type in {"token_delta", "board_action", "visual_action", "stage_directive", "board_narration_delta"}:
                    if ev_type == "token_delta":
                        pass1_spoken_chars += len(str(sev.get("content") or "").strip())
                        if pass1_spoken_chars > 24 and pending_pass1_ui:
                            for p_ui in pending_pass1_ui:
                                streamed_ui_actions.append(p_ui)
                                yield {"type": "ui_action", "agent": "professor", **p_ui}
                            pending_pass1_ui.clear()
                    yield sev
            if esc_req is None and pending_pass1_ui:
                for p_ui in pending_pass1_ui:
                    streamed_ui_actions.append(p_ui)
                    yield {"type": "ui_action", "agent": "professor", **p_ui}
                pending_pass1_ui.clear()
            if esc_req and result is None:
                streamed_ui_actions = []
                if esc_kind == "escalate_global":
                    delegated_to_course = True
                esc_q = str(esc_req.get("query") or query).strip()
                esc_scope = str(esc_req.get("scope") or "file").strip().lower()
                yield {
                    "type": "status",
                    "agent": "professor",
                    "message": (
                        tr(
                            lang,
                            "🌐 Ủy quyền câu hỏi lên Mạch chính toàn môn...",
                            "🌐 Delegating question to Course Trunk...",
                        )
                        if delegated_to_course
                        else tr(
                            lang,
                            "Đang mở rộng tra cứu cho nhánh phụ...",
                            "Expanding lookup for clarification branch...",
                        )
                    ),
                }
                extra_txt = ""
                probe_fn = getattr(self.vector_db, "probe_candidate_sections", None)
                if esc_scope != "all_docs":
                    extra_txt = self.lookup_past_section(query=esc_q, target_file=target_file, exclude_section=target_section)
                    if extra_txt:
                        task.metadata["scope_tier"] = "document"
                        task.metadata["scope_label"] = (
                            "Mạch chính · Mở rộng trong tài liệu"
                            if delegated_to_course
                            else "Nháp phụ · Mở rộng trong tài liệu"
                        )
                if not extra_txt and callable(probe_fn):
                    lib_hits = probe_fn(query=esc_q, target_file="", limit=3)
                    if isinstance(lib_hits, list):
                        snippets = []
                        lib_srcs: List[str] = []
                        for lh in lib_hits[:2]:
                            if isinstance(lh, dict) and lh.get("page_content"):
                                lsrc = str(lh.get("source") or "").strip()
                                snippets.append(f"[{lsrc} · {lh.get('section')}]\n{str(lh.get('page_content'))[:900]}")
                                if lsrc and lsrc not in lib_srcs:
                                    lib_srcs.append(lsrc)
                        if snippets:
                            extra_txt = "\n\n---\n\n".join(snippets)
                            task.metadata["scope_tier"] = "library"
                            prefix_lbl = "Mạch chính" if delegated_to_course else "Nháp phụ"
                            task.metadata["scope_label"] = f"{prefix_lbl} · Đa tài liệu: {', '.join(lib_srcs[:2])}" if lib_srcs else f"{prefix_lbl} · Đa tài liệu"
                            if lib_srcs:
                                task.metadata["sources"] = lib_srcs
                handovers_ctx = self._build_course_handovers_context(user_id, target_file) if delegated_to_course else ""
                combined_lookup = "\n\n".join(p for p in (handovers_ctx, extra_txt) if p).strip()
                task.metadata["lookup_section_context"] = combined_lookup or "Không tìm thấy thông tin bổ sung ngoài mục hiện tại."
                for sev in agent.stream_run(task, blackboard, cancel_event=cancel_event):
                    ev_type = sev.get("type")
                    if ev_type in {"_professor_result", "_specialist_result"}:
                        result = sev.get("result")
                    elif ev_type == "ui_action":
                        raw_ui = sev.get("ui_action") if isinstance(sev.get("ui_action"), dict) else sev
                        norm_ui = normalize_ui_action(
                            raw_ui,
                            workspace_telemetry=blackboard.artifacts.get("workspace_telemetry"),
                            board_context=blackboard.artifacts.get("board_state"),
                            active_session=session,
                        )
                        if norm_ui is not None:
                            streamed_ui_actions.append(norm_ui)
                            yield {"type": "ui_action", "agent": "professor", **norm_ui}
                    elif ev_type in {"token_delta", "board_action", "visual_action", "stage_directive", "board_narration_delta"}:
                        yield sev
        if result is None:
            result = agent.run(task, blackboard)
            if result.message.content:
                yield {"type": "token_delta", "agent": "professor", "content": result.message.content}
            for ua in ((result.message.metadata or {}).get("ui_actions") or []):
                norm_ui = normalize_ui_action(
                    ua,
                    workspace_telemetry=blackboard.artifacts.get("workspace_telemetry"),
                    board_context=blackboard.artifacts.get("board_state"),
                    active_session=session,
                )
                if norm_ui is not None:
                    streamed_ui_actions.append(norm_ui)
                    yield {"type": "ui_action", "agent": "professor", **norm_ui}
        if result is not None and streamed_ui_actions:
            result.message.metadata["ui_actions"] = list(streamed_ui_actions)

        if delegated_to_course and pre_blackboard is not None:
            answer_text = str(result.message.content or "")
            self._persist_course_trunk_turn(
                user_id=user_id,
                target_file=target_file,
                query=query,
                answer=answer_text,
            )
            pub_sess = self._build_public_session(session, pre_blackboard)
            meta = result.message.metadata or {}
            visual_actions = [
                b["visual_action"]
                for b in (meta.get("visual_beats") or [])
                if isinstance(b, dict) and b.get("visual_action")
            ]
            yield {
                "type": "final",
                "agent": "professor",
                "content": answer_text,
                "sources": list(task.metadata.get("sources") or ([target_file] if target_file else [])),
                "board_actions": list(meta.get("board_actions") or []),
                "board_state": pre_blackboard.artifacts.get("board_state"),
                "visual_actions": visual_actions,
                **({"ui_actions": list(meta["ui_actions"])} if meta.get("ui_actions") else {}),
                "call_stack": pub_sess.get("call_stack", []),
                "active_frame": pub_sess.get("active_frame"),
                "session": pub_sess,
                "frame_type": "course",
                "frame_tier": "course",
                "delegated_from_section": target_section,
                "scope_tier": str(task.metadata.get("scope_tier") or "document"),
                "scope_label": str(task.metadata.get("scope_label") or "").replace("Nháp phụ · ", "Mạch chính · "),
            }
            return

        payload = self._finalize_side_frame_turn(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            session=session,
            blackboard=blackboard,
            side_frame=side_frame,
            result=result,
            task_meta=task.metadata,
        )
        answer_text = str(payload.pop("answer", result.message.content))
        yield {
            "type": "final",
            "agent": "professor",
            "content": answer_text,
            **payload,
        }

    def lookup_past_section(
        self,
        *,
        query: str,
        target_file: str,
        exclude_section: str = "",
    ) -> str:
        """Bounded 1-hop cross-chapter verbatim lookup over Qdrant/TOC."""
        if self.vector_db is None:
            return ""
        search_files = [target_file] if target_file else []
        clean_tf = str(target_file or "").strip()
        if clean_tf.startswith("course::") and self.graph_db is not None and hasattr(self.graph_db, "get_course_doc_ids"):
            cid = clean_tf[len("course::"):].strip()
            c_docs = list(self.graph_db.get_course_doc_ids(cid) or []) if cid else []
            if c_docs:
                search_files = c_docs

        passages: List[str] = []
        try:
            if (
                self.llm_service is not None
                and hasattr(self.vector_db, "search_candidates_and_fetch_parent")
            ):
                results: List[Dict[str, Any]] = []
                for sf in search_files or [""]:
                    results.extend(
                        self.vector_db.search_candidates_and_fetch_parent(
                            query=query,
                            llm_service=self.llm_service,
                            target_file=sf,
                        ) or []
                    )
                for res in results:
                    meta = res.get("metadata") or {}
                    sec = str(meta.get("section") or "").strip()
                    if exclude_section and sec == exclude_section:
                        continue
                    body = str(res.get("page_content") or "").strip()[:900]
                    if body:
                        passages.append(f"[{sec or 'Tài liệu cũ'}]\n{body}")
        except Exception:
            pass

        if not passages and hasattr(self.vector_db, "get_section_exact"):
            try:
                rows: List[Dict[str, Any]] = []
                for sf in search_files or [""]:
                    rows.extend(self.vector_db.get_section_exact(sf, "") or [])
                q_terms = {w.lower() for w in query.split() if len(w) >= 3}
                scored: List[Tuple[int, str, str]] = []
                for r in rows:
                    meta = (r.get("metadata") or {}) if isinstance(r, dict) else {}
                    if meta.get("type", "section_anchor") == "curriculum_group":
                        continue
                    sec = str(meta.get("section") or "").strip()
                    if exclude_section and sec == exclude_section:
                        continue
                    body = str(r.get("page_content") or "").strip()
                    low = f"{sec} {body}".lower()
                    score = sum(1 for t in q_terms if t in low)
                    if score > 0 and body:
                        scored.append((score, sec, body[:900]))
                scored.sort(key=lambda item: item[0], reverse=True)
                for _, sec, snippet in scored[:2]:
                    passages.append(f"[{sec or 'Mục trước'}]\n{snippet}")
            except Exception:
                pass

        return "\n\n---\n\n".join(passages[:2])[:1800]

    def build_section_handover(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        blackboard: BlackboardState,
        mastered_concepts: List[str],
        unresolved: List[str],
    ) -> SectionHandoverDigest:
        """Create and persist a ~350-token SectionHandoverDigest on section completion."""
        board_state = blackboard.artifacts.get("board_state")
        formulas: List[str] = []
        if isinstance(board_state, dict):
            for sheet in board_state.get("sheets") or []:
                for it in sheet.get("items") or []:
                    tex = str(it.get("latex") or "").strip()
                    if tex and tex not in formulas:
                        formulas.append(tex)
                    if len(formulas) >= 5:
                        break
                if len(formulas) >= 5:
                    break

        lang = normalize_lang(getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi")
        insights: List[str] = []
        if blackboard.call_stack and blackboard.call_stack[0].return_digest:
            insights.append(blackboard.call_stack[0].return_digest)
        if mastered_concepts:
            insights.append(tr(lang, f"Đã nắm: {', '.join(mastered_concepts[:5])}", f"Mastered: {', '.join(mastered_concepts[:5])}"))

        summary_parts = [tr(lang, f"Hoàn thành '{target_section}'.", f"Completed '{target_section}'.")]
        if formulas:
            wrapped_formulas = [f"${f}$" if not f.startswith("$") else f for f in formulas[:4]]
            summary_parts.append(tr(lang, f"Công thức chốt: {'; '.join(wrapped_formulas)}.", f"Key formulas: {'; '.join(wrapped_formulas)}."))
        if mastered_concepts:
            summary_parts.append(tr(lang, f"Khái niệm đã vững: {', '.join(mastered_concepts[:5])}.", f"Solid concepts: {', '.join(mastered_concepts[:5])}."))
        if unresolved:
            summary_parts.append(tr(lang, f"Cần lưu ý ôn: {', '.join(unresolved[:3])}.", f"Needs review: {', '.join(unresolved[:3])}."))
        summary_text = " ".join(summary_parts)[:1400]

        handover = SectionHandoverDigest(
            from_section=target_section,
            key_formulas=formulas[:5],
            student_insights=insights[:4],
            unresolved_notes=list(unresolved[:4]),
            summary_text=summary_text,
        )
        if self.graph_db is not None and hasattr(self.graph_db, "save_section_handover"):
            try:
                self.graph_db.save_section_handover(
                    user_id, target_file, target_section, handover.model_dump()
                )
            except Exception as exc:
                print(f"[!] Failed to save SectionHandoverDigest: {exc}")
        return handover

    def _prefetch_context_parallel(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        blackboard: BlackboardState,
        anchor_nodes: List[str],
        resolved_mode: str,
    ) -> Iterable[Dict[str, Any]]:
        """Run GraphAgent & MemoryAgent concurrently and load cognitive profile, handover, and 0ms sleep bridge."""
        futures: List[Tuple[str, Any]] = []
        run_graph = self.graph_db is not None and bool(anchor_nodes)
        run_memory = self.vector_db is not None or self.graph_db is not None

        if run_graph or run_memory:
            with ThreadPoolExecutor(max_workers=2) as pool:
                if run_graph:
                    graph_task = AgentTask(
                        task_id="graph_context",
                        agent_name="graph",
                        instruction="Retrieve graph context for the current learning concepts.",
                        requires_critic=False,
                        metadata={"anchor_nodes": anchor_nodes},
                    )
                    futures.append(("graph", pool.submit(self.agents["graph"].run, graph_task, blackboard)))
                if run_memory:
                    memory_task = AgentTask(
                        task_id="memory_retrieval",
                        agent_name="memory",
                        instruction="Retrieve learner memory relevant to this learning step.",
                        requires_critic=False,
                        metadata={"query": blackboard.lesson_goal, "limit": 50},
                    )
                    futures.append(("memory", pool.submit(self.agents["memory"].run, memory_task, blackboard)))

                for kind, fut in futures:
                    res = fut.result()
                    blackboard.agent_messages.append(res.message)
                    yield agent_result_to_event(res)
                    if kind == "graph" and resolved_mode == "skip" and blackboard.graph_context.get("unlearned"):
                        skipped = list(blackboard.graph_context["unlearned"])
                        for node in skipped:
                            try:
                                self.graph_db.mark_concept_as_learned(node, user_id=user_id)
                            except Exception as exc:
                                print(f"[!] Failed to sync skipped prerequisite '{node}': {exc}")
                        existing_learned = set(blackboard.graph_context.get("learned", []))
                        blackboard.graph_context["learned"] = sorted(existing_learned | set(skipped))
                        blackboard.graph_context["unlearned"] = []
                        blackboard.artifacts["skipped_prerequisites"] = skipped
                        yield {
                            "type": "status",
                            "message": f"Synced external prerequisite mastery into Neo4j: {', '.join(skipped)}",
                        }

        if self.graph_db is not None:
            if hasattr(self.graph_db, "get_latest_section_handover"):
                try:
                    raw_ho = self.graph_db.get_latest_section_handover(
                        user_id, target_file, exclude_section=target_section
                    )
                    if isinstance(raw_ho, dict) and raw_ho.get("summary_text"):
                        blackboard.section_handover = SectionHandoverDigest(**raw_ho)
                except Exception:
                    pass
            if hasattr(self.graph_db, "get_anticipatory_bridge"):
                try:
                    bridge = self.graph_db.get_anticipatory_bridge(user_id, target_file, target_section)
                    if isinstance(bridge, dict) and bridge.get("bridge_note"):
                        blackboard.artifacts["anticipatory_bridge"] = bridge
                except Exception:
                    pass
            if hasattr(self.graph_db, "get_learner_profile"):
                try:
                    prof = self.graph_db.get_learner_profile(user_id)
                    if isinstance(prof, dict) and prof:
                        blackboard.artifacts["learner_profile"] = prof
                except Exception:
                    pass
            if hasattr(self.graph_db, "get_cross_chapter_recall"):
                try:
                    recall = self.graph_db.get_cross_chapter_recall(
                        user_id, anchor_nodes, file_name=target_file
                    )
                    if isinstance(recall, dict):
                        if recall.get("prerequisites"):
                            blackboard.graph_context["cross_chapter_prerequisites"] = recall["prerequisites"]
                        if recall.get("misconceptions"):
                            blackboard.graph_context["misconceptions"] = recall["misconceptions"]
                except Exception:
                    pass

    def _execute_professor_beat(
        self,
        *,
        beat_idx: int,
        instruction: str,
        blackboard: BlackboardState,
        interactive: bool,
        cancel_event: Any = None,
        metadata_extra: Optional[Dict[str, Any]] = None,
    ) -> Iterable[Dict[str, Any]]:
        b_lang = normalize_lang(getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi")
        yield {
            "type": "status",
            "message": tr(
                b_lang,
                f"ProfessorAgent đang giảng nhịp {beat_idx + 1}...",
                f"ProfessorAgent teaching beat {beat_idx + 1}...",
            ),
        }
        yield {"type": "agent_start", "agent": "professor"}

        if not isinstance(blackboard.artifacts.get("board_state"), dict):
            blackboard.artifacts["board_state"] = apply_board_actions(
                None,
                [],
                default_title=blackboard.target_section or tr(b_lang, "Tờ nháp 1", "Sheet 1"),
            )

        meta_in = {"interactive": interactive, "beat_idx": beat_idx, **(metadata_extra or {})}
        task = AgentTask(
            task_id=f"professor_beat_{beat_idx + 1}",
            agent_name="professor",
            instruction=instruction,
            requires_critic=self.critic_enabled,
            metadata=meta_in,
        )
        agent = self.agents["professor"]
        can_live_stream = (
            isinstance(agent, ProfessorAgent)
            and type(agent).run is ProfessorAgent.run
            and hasattr(agent, "stream_run")
        )

        result = None
        if can_live_stream:
            for sev in agent.stream_run(task, blackboard, cancel_event=cancel_event):
                ev_type = sev.get("type")
                if ev_type in {"_professor_result", "_specialist_result"}:
                    result = sev.get("result")
                elif ev_type == "token_delta" and self.stream_agent_outputs:
                    yield sev
                elif ev_type == "ui_action":
                    raw_ui = sev.get("ui_action") if isinstance(sev.get("ui_action"), dict) else sev
                    norm_ui = normalize_ui_action(
                        raw_ui,
                        workspace_telemetry=blackboard.artifacts.get("workspace_telemetry"),
                        board_context=blackboard.artifacts.get("board_state"),
                        active_session=blackboard.artifacts.get("active_session"),
                    )
                    if norm_ui is not None:
                        yield {"type": "ui_action", "agent": "professor", **norm_ui}
                elif ev_type in {"board_action", "visual_action", "stage_directive", "board_narration_delta"}:
                    yield sev
        if result is None:
            result = agent.run(task, blackboard)

        blackboard.agent_messages.append(result.message)
        main_frame = self._ensure_main_frame(blackboard)
        if result.message.content.strip():
            main_frame.messages.append({"role": "assistant", "content": result.message.content})
            self.compact_frame_if_needed(main_frame, blackboard)

        meta = result.message.metadata or {}
        beats = list(meta.get("visual_beats") or [])
        board_actions = list(meta.get("board_actions") or [])
        sim = meta.get("simulation")

        # Handle bounded 1-hop [[LOOKUP_SECTION]] tool directive
        lookup_dir = meta.get("lookup_section")
        if (
            isinstance(lookup_dir, dict)
            and not meta_in.get("_lookup_used")
            and not (cancel_event and cancel_event.is_set())
        ):
            lookup_query = str(lookup_dir.get("query") or blackboard.lesson_goal or blackboard.target_section)
            yield {
                "type": "status",
                "message": tr(
                    b_lang,
                    f"Đang tra cứu nguyên văn phần liên quan ({lookup_query[:40]})...",
                    f"Looking up verbatim source section ({lookup_query[:40]})...",
                ),
            }
            lookup_ctx = self.lookup_past_section(
                query=lookup_query,
                target_file=blackboard.target_file,
                exclude_section=blackboard.target_section,
            )
            if lookup_ctx:
                yield from self._execute_professor_beat(
                    beat_idx=beat_idx,
                    instruction=f"Đối chiếu nguyên văn từ mục trước để trả lời/giảng tiếp rõ ràng:\n{instruction}",
                    blackboard=blackboard,
                    interactive=interactive,
                    cancel_event=cancel_event,
                    metadata_extra={"_lookup_used": True, "lookup_section_context": lookup_ctx},
                )
                return

        if not can_live_stream and board_actions:
            updated_board = apply_board_actions(
                blackboard.artifacts.get("board_state"),
                board_actions,
                default_title=blackboard.target_section or tr(b_lang, "Tờ nháp 1", "Sheet 1"),
            )
            blackboard.artifacts["board_state"] = updated_board
            for act in board_actions:
                yield {
                    "type": "board_action",
                    "agent": "professor",
                    "board_action": act,
                    "board_state": updated_board,
                }
        if not can_live_stream and meta.get("ui_actions"):
            for ua in (meta.get("ui_actions") or []):
                norm_ui = normalize_ui_action(
                    ua,
                    workspace_telemetry=blackboard.artifacts.get("workspace_telemetry"),
                    board_context=blackboard.artifacts.get("board_state"),
                    active_session=blackboard.artifacts.get("active_session"),
                )
                if norm_ui is not None:
                    yield {"type": "ui_action", "agent": "professor", **norm_ui}

        # Handle [[SPAWN_SIMULATION]] autonomous subagent call
        if meta.get("spawn_simulation") and not sim and "simulation" in self.agents:
            sim_task = AgentTask(
                task_id=f"sim_spawn_{beat_idx + 1}",
                agent_name="simulation",
                instruction=str(meta["spawn_simulation"].get("focus") or blackboard.lesson_goal or "Interactive simulation"),
                requires_critic=False,
            )
            sim_res = self.agents["simulation"].run(sim_task, blackboard)
            if sim_res.success and isinstance(sim_res.message.metadata.get("simulation"), dict):
                sim = sim_res.message.metadata["simulation"]
                blackboard.artifacts["simulation"] = sim
                sim_card_id = f"sim_card_{sim.get('simulation_id') or (beat_idx + 1)}"
                pin_sim_act = normalize_board_action(
                    {
                        "op": "pin_simulation",
                        "id": sim_card_id,
                        "simulation_id": str(sim.get("simulation_id") or ""),
                        "title": str(sim.get("title") or tr(b_lang, "Phòng thí nghiệm tương tác", "Interactive Lab")),
                        "narration": str(sim.get("description") or ""),
                        "simulation": sim,
                        "preset_params": sim.get("teacher_preset") if isinstance(sim.get("teacher_preset"), dict) else None,
                    },
                    idx=len(board_actions) + 1,
                )
                if pin_sim_act is not None:
                    updated_board = apply_board_actions(
                        blackboard.artifacts.get("board_state"),
                        [pin_sim_act],
                        default_title=blackboard.target_section or tr(b_lang, "Tờ nháp 1", "Sheet 1"),
                    )
                    blackboard.artifacts["board_state"] = updated_board
                    board_actions.append(pin_sim_act)
                    yield {
                        "type": "board_action",
                        "agent": "professor",
                        "board_action": pin_sim_act,
                        "board_state": updated_board,
                    }

        if self.stream_agent_outputs:
            chunk_ev: Dict[str, Any] = {
                "type": "chunk",
                "agent": "professor",
                "content": result.message.content,
            }
            if can_live_stream:
                chunk_ev["already_streamed"] = True
            if beats:
                chunk_ev["visual_beats"] = beats
            if board_actions:
                chunk_ev["board_actions"] = board_actions
            if blackboard.artifacts.get("board_state"):
                chunk_ev["board_state"] = blackboard.artifacts["board_state"]
            if sim:
                chunk_ev["simulation"] = sim
            yield chunk_ev

        if not can_live_stream and beats and any(isinstance(b, dict) and b.get("visual_action") for b in beats):
            first_act = next(b["visual_action"] for b in beats if isinstance(b, dict) and b.get("visual_action"))
            yield {
                "type": "visual_action",
                "agent": "professor",
                "visual_action": first_act,
                "beats": beats,
            }
        elif can_live_stream and beats and any(isinstance(b, dict) and b.get("visual_action") for b in beats):
            yield {
                "type": "visual_action",
                "agent": "professor",
                "beats": beats,
            }
        if sim:
            yield {
                "type": "visual_action",
                "agent": "simulation",
                "simulation": sim,
            }

        yield {"type": "agent_end", "agent": "professor"}
        yield agent_result_to_event(result)
        blackboard.artifacts["_last_beat_meta"] = meta

        if cancel_event is not None and cancel_event.is_set():
            return

        if self.critic_enabled and task.requires_critic:
            yield from self._run_critic("professor", blackboard)
            if cancel_event is not None and cancel_event.is_set():
                return
            if blackboard.critic_reports:
                step_proxy = PlanStep(
                    step_id=task.task_id,
                    agent_name="professor",
                    instruction=instruction,
                    requires_critic=True,
                )
                yield from self._handle_critic_action(
                    step=step_proxy,
                    original_message_idx=len(blackboard.agent_messages) - 2,
                    report=blackboard.critic_reports[-1],
                    blackboard=blackboard,
                    cancel_event=cancel_event,
                )

    def _finalize_learning(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        step_data: Dict[str, Any],
        anchor_nodes: list[str],
        blackboard: BlackboardState,
    ) -> Iterable[Dict[str, Any]]:
        compiled_notes = self._synthesize_lesson_notes(blackboard)

        unresolved = {
            str(x).strip()
            for x in blackboard.artifacts.get("unresolved_misconceptions", [])
            if str(x).strip()
        }
        mastered_concepts = [node for node in anchor_nodes if node not in unresolved]

        handover = self.build_section_handover(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            blackboard=blackboard,
            mastered_concepts=mastered_concepts,
            unresolved=sorted(unresolved),
        )

        board_state = blackboard.artifacts.get("board_state")
        sheets_count = len(board_state.get("sheets", [])) if isinstance(board_state, dict) else 0
        depth_mode = str(
            blackboard.artifacts.get("depth_mode")
            or step_data.get("depth_mode")
            or "deep"
        ).strip().lower()
        summary_card: Dict[str, Any] = {
            "section": target_section,
            "mastered_concepts": mastered_concepts,
            "unresolved_concepts": sorted(unresolved),
            "sheets_count": sheets_count,
            "handover_digest": handover.model_dump(),
            "depth_mode": "express" if depth_mode == "express" else "deep",
            "next_section": str(step_data.get("next_section") or ""),
        }
        sub_focus = step_data.get("subsection_focus")
        if isinstance(sub_focus, dict) and (sub_focus.get("title") or sub_focus.get("sub_id")):
            summary_card["sub_id"] = str(sub_focus.get("sub_id") or "")
            summary_card["sub_title"] = str(sub_focus.get("title") or "")
            summary_card["stage_idx"] = int(sub_focus.get("stage_idx", 0) or 0)
            summary_card["total_stages"] = int(sub_focus.get("total_stages", 1) or 1)
            summary_card["next_sub_title"] = str(sub_focus.get("next_sub_title") or "")
        if self.vector_db is not None or self.graph_db is not None:
            yield {"type": "status", "message": "MemoryAgent is persisting the final learning turn..."}
            persist_task = AgentTask(
                task_id="memory_persist_learning",
                agent_name="memory",
                instruction="Persist the final learning turn.",
                requires_critic=False,
                metadata={
                    "action": "persist",
                    "query": f"Learn {target_section}_{step_data.get('seq_id', 0)}",
                    "answer": blackboard.final_output,
                    "summary": f"[LECTURE] ProfessorAgent lesson completed: {target_section}",
                    "anchor_nodes": anchor_nodes,
                },
            )
            persist_result = self.agents["memory"].run(persist_task, blackboard)
            blackboard.agent_messages.append(persist_result.message)
            yield agent_result_to_event(persist_result)

        if self.graph_db is not None and anchor_nodes:
            yield {"type": "status", "message": "Marking learning progress in User Profile..."}
            for node in anchor_nodes:
                if node in unresolved:
                    continue
                try:
                    self.graph_db.mark_concept_as_learned(node, user_id=user_id)
                except Exception as exc:
                    print(f"[!] Failed to mark concept '{node}' as learned: {exc}")

        self.clear_active_session(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
        )

        yield {
            "type": "final",
            "agent": "professor",
            "content": compiled_notes,
            "board_state": board_state,
            "summary_card": summary_card,
            "stack_event": "section_popped",
            "frame_tier": "section",
        }

        if self.sleep_consolidator is not None and target_file:
            self.sleep_consolidator.schedule(
                user_id=user_id,
                target_file=target_file,
                current_section=target_section,
                reason="lesson_complete",
            )

        self.tracer.record("runtime_status", message="ProfessorAgent learning completed.")
        self.tracer.finish_trace(blackboard=blackboard, success=True)
        yield {"type": "trace", "trace": self.tracer.as_dict()}
        yield {"type": "status", "message": "Multi-Agent learning step completed."}

    def _generate_socratic_question(
        self,
        *,
        paused_concept: str,
        blackboard: BlackboardState,
        next_focus: str = "",
    ) -> str:
        lang = normalize_lang(getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi")
        chat_llm = getattr(self.llm_service, "chat_llm", None) if self.llm_service is not None else None
        latest_text = blackboard.agent_messages[-1].content[:1500] if blackboard.agent_messages else ""
        if chat_llm is not None and callable(getattr(chat_llm, "invoke", None)):
            try:
                if lang == "en":
                    prompt = (
                        "You are a warm, rigorous Socratic AI professor.\n"
                        f"The learner just finished a teaching beat on '{paused_concept}' (section '{blackboard.target_section}').\n"
                        f"Recent teaching snippet:\n{latest_text}\n\n"
                        f"Upcoming focus: {next_focus or 'worked examples and deeper derivation'}.\n"
                        "Write EXACTLY 1 concise Socratic check question in Academic English (1-2 sentences) verifying core understanding before continuing."
                    )
                else:
                    prompt = (
                        "Bạn là gia sư Socratic AI nghiêm túc nhưng tận tâm.\n"
                        f"Học sinh vừa học xong một nhịp về '{paused_concept}' (mục '{blackboard.target_section}').\n"
                        f"Nội dung vừa giảng:\n{latest_text}\n\n"
                        f"Phần tiếp theo: {next_focus or 'ví dụ & chứng minh sâu hơn'}.\n"
                        "Hãy đặt ĐÚNG 1 câu hỏi Socratic ngắn gọn bằng tiếng Việt (1-2 câu) kiểm tra xem học sinh có hiểu bản chất trước khi đi tiếp không."
                    )
                raw = chat_llm.invoke(prompt)
                text = clean_think_tags(coerce_text_content(raw)).strip()
                if text:
                    return text
            except Exception as exc:
                print(f"[!] Socratic question generation fallback: {exc}")

        return tr(
            lang,
            f"Trước khi chuyển sang phần tiếp theo ({next_focus or 'ví dụ & chứng minh'}), "
            f"theo em bản chất cốt lõi của **{paused_concept or blackboard.target_section}** hoạt động như thế nào?",
            f"Before moving on ({next_focus or 'worked examples & deeper proof'}), "
            f"in your own words, what is the core intuition behind **{paused_concept or blackboard.target_section}**?",
        )

    def _evaluate_socratic_reply_grounded(
        self,
        *,
        student_reply: str,
        pending_question: str,
        paused_concept: str,
        blackboard: BlackboardState,
        source_kind: Literal["chat", "blank"] = "chat",
    ) -> Tuple[bool, str, str, Dict[str, Any]]:
        """Evaluate a Socratic/blank reply and return (understood, feedback, misconception, evidence_info)."""
        cleaned = student_reply.strip()
        lang = normalize_lang(getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi")
        if is_uncertainty_reply(cleaned):
            return (
                False,
                tr(
                    lang,
                    f"Không sao cả, mình cùng bóc tách từng bước để tìm câu trả lời cho **{paused_concept}** nhé.",
                    f"No worries at all — let's break down **{paused_concept}** step by step.",
                ),
                "",
                {
                    "verified": False,
                    "basis": "tentative",
                    "is_uncertainty": True,
                    "evidence_quote": "",
                    "source": source_kind,
                },
            )
        chat_llm = getattr(self.llm_service, "chat_llm", None) if self.llm_service is not None else None
        if chat_llm is not None and callable(getattr(chat_llm, "invoke", None)):
            try:
                if source_kind == "blank":
                    fb_desc = (
                        "1-2 sentence hint in English guiding the student toward the missing blank symbol/expression without spoiling it (do NOT ask for a long essay)"
                        if lang == "en"
                        else "gợi ý ngắn 1-2 câu bằng tiếng Việt dẫn tới ký hiệu/biểu thức cần điền vào ô trống mà không lộ đáp án (không yêu cầu viết đoạn văn dài)"
                    )
                    prompt = (
                        "Evaluate the student's short fill-in-the-blank entry on the chalkboard.\n"
                        f"Target blank value: {paused_concept}\n"
                        f"Blank exercise prompt: {pending_question}\n"
                        f"Lesson context: {(blackboard.micro_context or blackboard.macro_context)[:1000]}\n"
                        f"Student answer: {cleaned}\n\n"
                        "Set understood=true ONLY if Student answer is mathematically or conceptually equivalent to Target blank value "
                        "(do NOT pass unrelated letters, partial guesses, or 'I don't know').\n"
                        f'Return strictly valid JSON: {{"understood": true/false, "feedback": "{fb_desc}", "misconception": "brief error description if understood=false else empty string", "evidence_quote": "exact verbatim substring copied from Student answer proving the misconception if understood=false, else empty string"}}'
                    )
                else:
                    fb_desc = (
                        "concise constructive feedback in English (if incorrect, explain intuitively)"
                        if lang == "en"
                        else "nhận xét ngắn bằng tiếng Việt (nếu sai giải thích trực quan giúp gỡ rối)"
                    )
                    prompt = (
                        "Evaluate the student's Socratic reply.\n"
                        f"Concept: {paused_concept}\n"
                        f"Question asked: {pending_question}\n"
                        f"Lesson context: {(blackboard.micro_context or blackboard.macro_context)[:1000]}\n"
                        f"Student answer: {cleaned}\n\n"
                        f'Return strictly valid JSON: {{"understood": true/false, "feedback": "{fb_desc}", "misconception": "brief error description if understood=false else empty string", "evidence_quote": "exact verbatim substring copied from Student answer proving the misconception if understood=false, else empty string"}}'
                    )
                raw = chat_llm.invoke(prompt)
                raw_text = clean_think_tags(coerce_text_content(raw))
                if "{" in raw_text:
                    parsed = parse_json_object(raw_text)
                    if "understood" in parsed:
                        understood = bool(parsed["understood"])
                        feedback = str(parsed.get("feedback") or "").strip() or (
                            tr(lang, "Chính xác! Em đã nắm được ý cốt lõi.", "Spot on! You've captured the core idea.")
                            if understood
                            else tr(
                                lang,
                                f"Mình cùng làm rõ lại bản chất của {paused_concept} nhé.",
                                f"Let's clarify the core idea of {paused_concept} together.",
                            )
                        )
                        misconception = str(parsed.get("misconception") or "").strip()
                        if not understood and not misconception:
                            misconception = tr(
                                lang,
                                f"Cần củng cố lại {paused_concept}: '{cleaned[:80]}'",
                                f"Needs reinforcement on {paused_concept}: '{cleaned[:80]}'",
                            )
                        if understood:
                            ev = {"verified": False, "basis": "verified", "is_uncertainty": False, "evidence_quote": "", "source": source_kind}
                        else:
                            ev = evaluate_misconception_evidence(
                                misconception=misconception,
                                evidence_quote=str(parsed.get("evidence_quote") or ""),
                                source_kind=source_kind,
                                candidate_sources=[cleaned],
                            )
                        return understood, feedback, misconception, ev
            except Exception as exc:
                print(f"[!] Socratic evaluation fallback: {exc}")

        lowered = cleaned.lower()
        confusion_markers = (
            "không biết", "chưa hiểu", "không hiểu", "quên", "sai", "nhầm",
            "ngược lại", "chưa rõ", "bối rối", "i don't know", "dont know",
            "confused", "wrong", "not sure",
        )
        if len(cleaned) < 6 or any(marker in lowered for marker in confusion_markers):
            if is_uncertainty_reply(cleaned):
                misconception = tr(
                    lang,
                    f"Chưa nhớ rõ hoặc cần gợi ý lại '{paused_concept}'",
                    f"Needs intuitive review/scaffolding for '{paused_concept}'",
                )
                ev = {
                    "verified": False,
                    "basis": "tentative",
                    "is_uncertainty": True,
                    "evidence_quote": "",
                    "source": source_kind,
                }
            else:
                misconception = tr(
                    lang,
                    f"Học sinh còn lúng túng/hiểu nhầm về '{paused_concept}': {cleaned[:100]}",
                    f"Learner is uncertain/misconceiving '{paused_concept}': {cleaned[:100]}",
                )
                ev = evaluate_misconception_evidence(
                    misconception=misconception,
                    evidence_quote=cleaned,
                    source_kind=source_kind,
                    candidate_sources=[cleaned],
                )
            feedback = tr(
                lang,
                f"Không sao cả! Ghi nhận điểm vướng ở **{paused_concept}** (`{cleaned}`). Thầy sẽ gỡ rối trực quan ngay trước khi đi tiếp vào phần sau.",
                f"No worries at all! Noted a sticking point on **{paused_concept}** (`{cleaned}`). Let's clear that up step by step first.",
            )
            return False, feedback, misconception, ev

        return (
            True,
            tr(
                lang,
                f"Rất tốt! Cách hiểu của em về **{paused_concept}** đã nắm đúng trọng tâm để đi tiếp.",
                f"Great! Your understanding of **{paused_concept}** is right on target.",
            ),
            "",
            {"verified": False, "basis": "verified", "is_uncertainty": False, "evidence_quote": "", "source": source_kind},
        )

    def _evaluate_socratic_reply(
        self,
        *,
        student_reply: str,
        pending_question: str,
        paused_concept: str,
        blackboard: BlackboardState,
    ) -> Tuple[bool, str, str]:
        understood, feedback, misconception, _ = self._evaluate_socratic_reply_grounded(
            student_reply=student_reply,
            pending_question=pending_question,
            paused_concept=paused_concept,
            blackboard=blackboard,
            source_kind="chat",
        )
        return understood, feedback, misconception

    @staticmethod
    def _is_direct_blank_match(ans_clean: str, expected: str, prompt_latex: str = "") -> bool:
        """Strictly match a student's fill_blank answer against expected without substring false positives."""
        ans_raw = (ans_clean or "").strip()
        exp_raw = (expected or "").strip()
        if not ans_raw or not exp_raw or is_uncertainty_reply(ans_raw):
            return False

        def _norm_blank_token(s: str) -> str:
            t = s.strip().strip("$").strip()
            t = t.replace("\\left", "").replace("\\right", "").strip()
            if len(t) >= 2 and t.startswith("{") and t.endswith("}"):
                depth = 0
                balanced_outer = True
                for i, ch in enumerate(t):
                    if ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0 and i < len(t) - 1:
                            balanced_outer = False
                            break
                if balanced_outer and depth == 0:
                    t = t[1:-1].strip()
            return re.sub(r"\s+", " ", t).strip()

        norm_ans = _norm_blank_token(ans_raw)
        norm_exp = _norm_blank_token(exp_raw)
        if not norm_ans or not norm_exp:
            return False
        if norm_ans.casefold() == norm_exp.casefold():
            return True

        # Allow answering e.g. O(T) when prompt_latex has O([?]) and expected is T
        m_wrap = re.search(
            r"(\\?[A-Za-z]+(?:\{[A-Za-z]+\})?)\s*\(\s*(?:\[\?\]|\\text\{\[\?\]\})\s*\)",
            prompt_latex or "",
        )
        if m_wrap:
            m_ans = re.match(r"^(\\?[A-Za-z]+(?:\{[A-Za-z]+\})?)\s*\((.+)\)$", norm_ans)
            if m_ans:
                def _clean_wrapper(w: str) -> str:
                    w = re.sub(r"\\(?:mathcal|mathrm|mathbf|text)\{([^{}]+)\}", r"\1", w)
                    return w.replace("\\", "").strip().casefold()

                if _clean_wrapper(m_ans.group(1)) == _clean_wrapper(m_wrap.group(1)):
                    inner_ans = _norm_blank_token(m_ans.group(2))
                    if inner_ans and (
                        inner_ans.casefold() == norm_exp.casefold()
                        or check_math_equivalence(inner_ans, exp_raw)
                    ):
                        return True

        return bool(check_math_equivalence(ans_raw, exp_raw))

    @staticmethod
    def _boxes_match(selected_box: Sequence[int | float], target_box: Sequence[int | float]) -> bool:
        """Return whether a learner-selected region matches a target figure hotspot box."""
        if len(selected_box) != 4 or len(target_box) != 4:
            return False
        sy1, sx1, sy2, sx2 = (float(v) for v in selected_box)
        ty1, tx1, ty2, tx2 = (float(v) for v in target_box)
        if sy1 > sy2:
            sy1, sy2 = sy2, sy1
        if sx1 > sx2:
            sx1, sx2 = sx2, sx1
        if ty1 > ty2:
            ty1, ty2 = ty2, ty1
        if tx1 > tx2:
            tx1, tx2 = tx2, tx1

        cy = (sy1 + sy2) / 2.0
        cx = (sx1 + sx2) / 2.0
        if (ty1 - 40.0) <= cy <= (ty2 + 40.0) and (tx1 - 40.0) <= cx <= (tx2 + 40.0):
            return True

        inter_y1 = max(sy1, ty1)
        inter_x1 = max(sx1, tx1)
        inter_y2 = min(sy2, ty2)
        inter_x2 = min(sx2, tx2)
        if inter_y2 <= inter_y1 or inter_x2 <= inter_x1:
            return False
        inter_area = (inter_y2 - inter_y1) * (inter_x2 - inter_x1)
        union_area = max(1.0, (sy2 - sy1) * (sx2 - sx1) + (ty2 - ty1) * (tx2 - tx1) - inter_area)
        return (inter_area / union_area) >= 0.15

    def _persist_checkpoint(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        step_data: Dict[str, Any],
        anchor_nodes: list[str],
        status: str,
        paused_agent: str,
        next_agent: str,
        paused_concept: str,
        question: str,
        next_step_idx: int,
        total_steps: int,
        blackboard: BlackboardState,
        target_figure_id: str = "",
        target_hotspot_label: str = "",
        target_box: Optional[List[int]] = None,
        pending_blank: Optional[Dict[str, Any]] = None,
        session_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        resolved_session_id = session_id or f"socratic_{uuid.uuid4().hex[:12]}"
        persisted_step_data = {**step_data, "main_entities": anchor_nodes}
        board_state = blackboard.artifacts.get("board_state")
        call_stack_public = self._serialize_public_stack(blackboard)
        depth_mode_val = str(
            blackboard.artifacts.get("depth_mode")
            or step_data.get("depth_mode")
            or "deep"
        ).strip().lower()
        lang_val = normalize_lang(getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi")
        session_payload = {
            "session_id": resolved_session_id,
            "file": target_file,
            "section": target_section,
            "status": status,
            "language": lang_val,
            "depth_mode": "express" if depth_mode_val == "express" else "deep",
            "current_step_idx": next_step_idx,
            "total_steps": total_steps,
            "paused_agent": paused_agent,
            "next_agent": next_agent,
            "paused_concept": paused_concept,
            "pending_question": question,
            "target_figure_id": target_figure_id,
            "target_hotspot_label": target_hotspot_label,
            "target_box": target_box,
            "board_state": board_state,
            "pending_blank": pending_blank,
            "call_stack": call_stack_public,
            "active_frame": call_stack_public[-1] if call_stack_public else None,
            "blackboard_json": blackboard.model_dump_json(),
            "step_data_json": json.dumps(persisted_step_data, ensure_ascii=False),
        }
        self._save_session(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            session_data=session_payload,
            paused_concept=paused_concept,
        )
        public_session = self._build_public_session(session_payload, blackboard)
        self.tracer.record(
            "socratic_checkpoint",
            agent_name=paused_agent,
            task_id=f"{status.lower()}_{next_step_idx}",
            message=question,
            success=True,
            payload=public_session,
        )
        self.tracer.finish_trace(blackboard=blackboard, success=True)
        return {
            "type": "socratic_checkpoint",
            "agent": paused_agent,
            "message": "Paused at interactive checkpoint.",
            "content": question,
            "session": public_session,
        }

    def _emit_socratic_checkpoint(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        step_data: Dict[str, Any],
        anchor_nodes: list[str],
        next_beat_idx: int,
        total_beats: int,
        blackboard: BlackboardState,
        checkpoint_directive: Optional[Dict[str, Any]] = None,
        session_id: Optional[str] = None,
    ) -> Iterable[Dict[str, Any]]:
        lang = normalize_lang(getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi")
        cdir = checkpoint_directive if isinstance(checkpoint_directive, dict) else {}
        paused_concept = str(
            cdir.get("concept")
            or (anchor_nodes[min(next_beat_idx - 1, len(anchor_nodes) - 1)] if anchor_nodes else target_section)
        ).strip()
        question = str(cdir.get("question") or "").strip() or self._generate_socratic_question(
            paused_concept=paused_concept,
            blackboard=blackboard,
        )

        target_figure_id = str(cdir.get("figure_id") or "").strip()
        target_hotspot_label = ""
        target_box: Optional[List[int]] = None

        raw_vis_source = cdir.get("visual_source")
        if isinstance(raw_vis_source, dict):
            resolved_src = resolve_visual_exercise_source(
                asset_store=self._get_asset_store(),
                file_name=target_file,
                visual_spec=raw_vis_source,
                section_figures=blackboard.artifacts.get("visual_figures") or [],
                page_images=blackboard.artifacts.get("page_images") or [],
                section_markdown=blackboard.macro_context or blackboard.micro_context,
                crop_prefix=f"ckpt_{next_beat_idx}",
                mask_caption_leaks=False,
            )
            if resolved_src:
                existing_figs = list(blackboard.artifacts.get("visual_figures") or [])
                if not any(
                    isinstance(f, dict) and f.get("figure_id") == resolved_src["figure_id"]
                    for f in existing_figs
                ):
                    existing_figs.append(resolved_src)
                    blackboard.artifacts["visual_figures"] = existing_figs
                target_figure_id = target_figure_id or str(resolved_src.get("figure_id") or "")
                crop_pin = normalize_board_action(
                    {
                        "op": "pin_figure",
                        "id": f"fig_{resolved_src['figure_id']}",
                        "figure_id": resolved_src["figure_id"],
                        "title": resolved_src.get("title") or resolved_src["figure_id"],
                        "caption": resolved_src.get("reference_quote") or resolved_src.get("caption") or "",
                        "image_url": resolved_src["image_url"],
                        "page_number": resolved_src.get("page_number"),
                        "crop_box": resolved_src.get("box_2d"),
                        "label": tr(lang, "📌 Tình huống từ tài liệu", "📌 Source Exercise Figure"),
                    },
                    idx=90,
                )
                if crop_pin:
                    updated_board = apply_board_actions(
                        blackboard.artifacts.get("board_state"),
                        [crop_pin],
                        default_title=target_section or tr(lang, "Tờ nháp 1", "Sheet 1"),
                    )
                    blackboard.artifacts["board_state"] = updated_board
                    yield {
                        "type": "board_action",
                        "agent": "professor",
                        "board_action": crop_pin,
                        "board_state": updated_board,
                    }

        for fig in blackboard.artifacts.get("visual_figures") or []:
            if not isinstance(fig, dict):
                continue
            if target_figure_id and fig.get("figure_id") != target_figure_id:
                continue
            hotspots = fig.get("hotspots") or []
            if hotspots:
                hs = hotspots[min(next_beat_idx - 1, len(hotspots) - 1)]
                box = hs.get("box_2d") if isinstance(hs, dict) else None
                if isinstance(box, list) and len(box) == 4:
                    target_figure_id = str(fig.get("figure_id") or "")
                    target_hotspot_label = str(hs.get("label") or paused_concept)
                    target_box = [int(v) for v in box]
                    fig_title = str(fig.get("title") or target_figure_id)
                    question = (
                        f"{question}\n\n"
                        + tr(
                            lang,
                            f"*(🎯 Gợi ý tương tác: Em hãy **bấm chọn vị trí của `{target_hotspot_label}` ngay trên thẻ {fig_title} ở Bảng Nháp bên phải** kèm lời giải thích ngắn nhé!)*",
                            f"*(🎯 Interactive hint: Click the location of `{target_hotspot_label}` directly on {fig_title} in the right Chalkboard with a short explanation!)*",
                        )
                    )
                    pin_act = visual_action_to_board_action(
                        {
                            "action": "open_figure",
                            "figure_id": target_figure_id,
                            "label": tr(lang, f"🎯 Chọn vùng: {target_hotspot_label}", f"🎯 Select region: {target_hotspot_label}"),
                        },
                        blackboard.artifacts.get("visual_figures"),
                    )
                    if pin_act:
                        updated_board = apply_board_actions(
                            blackboard.artifacts.get("board_state"),
                            [pin_act],
                            default_title=target_section or tr(lang, "Tờ nháp 1", "Sheet 1"),
                        )
                        blackboard.artifacts["board_state"] = updated_board
                        yield {
                            "type": "board_action",
                            "agent": "professor",
                            "board_action": pin_act,
                            "board_state": updated_board,
                        }
                    break

        pending_blank: Optional[Dict[str, Any]] = None
        if target_box is None:
            raw_blank = cdir.get("blank") if isinstance(cdir.get("blank"), dict) else None
            cur_board = blackboard.artifacts.get("board_state")
            existing_unsolved_blank: Optional[Dict[str, Any]] = None
            if raw_blank is None and isinstance(cur_board, dict) and isinstance(cur_board.get("sheets"), list):
                act_sid = cur_board.get("active_sheet_id")
                act_sheet = next(
                    (s for s in cur_board["sheets"] if s.get("sheet_id") == act_sid),
                    cur_board["sheets"][0] if cur_board["sheets"] else None,
                )
                if isinstance(act_sheet, dict):
                    existing_unsolved_blank = next(
                        (
                            dict(it)
                            for it in reversed(act_sheet.get("items") or [])
                            if isinstance(it, dict) and it.get("op") == "fill_blank" and not it.get("filled_correct")
                        ),
                        None,
                    )
            if existing_unsolved_blank is not None:
                pending_blank = existing_unsolved_blank
            else:
                rb = raw_blank or {}
                default_choices = (
                    [paused_concept, "Independent constant", "Vanishes to 0"]
                    if lang == "en"
                    else [paused_concept, "Hằng số độc lập", "Triệt tiêu về 0"]
                )
                pending_blank = normalize_board_action(
                    {
                        "op": "fill_blank",
                        "id": f"blank_step_{next_beat_idx}",
                        "markdown": str(rb.get("markdown") or rb.get("text") or rb.get("question") or "").strip(),
                        "prompt_latex": str(rb.get("prompt_latex") or f"\\text{{{paused_concept[:36]}: }} \\; [?]"),
                        "blank_placeholder": str(rb.get("blank_placeholder") or "[?]"),
                        "expected": str(rb.get("expected") or paused_concept),
                        "choices": list(rb.get("choices") or default_choices),
                        "hint": str(
                            rb.get("hint")
                            or tr(
                                lang,
                                "Chọn hoặc điền khái niệm cốt lõi để mở khóa nhịp giảng tiếp theo",
                                "Select or type the core concept to unlock the next teaching beat",
                            )
                        ),
                    },
                    idx=next_beat_idx,
                )
                if pending_blank is not None:
                    updated_board = apply_board_actions(
                        blackboard.artifacts.get("board_state"),
                        [pending_blank],
                        default_title=target_section or tr(lang, "Tờ nháp 1", "Sheet 1"),
                    )
                    blackboard.artifacts["board_state"] = updated_board
                    yield {
                        "type": "board_action",
                        "agent": "professor",
                        "board_action": pending_blank,
                        "board_state": updated_board,
                    }

        checkpoint_event = self._persist_checkpoint(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            step_data=step_data,
            anchor_nodes=anchor_nodes,
            status="WAITING_SOCRATIC",
            paused_agent="professor",
            next_agent="professor",
            paused_concept=paused_concept,
            question=question,
            next_step_idx=next_beat_idx,
            total_steps=total_beats,
            blackboard=blackboard,
            target_figure_id=target_figure_id,
            target_hotspot_label=target_hotspot_label,
            target_box=target_box,
            pending_blank=pending_blank,
            session_id=session_id,
        )
        yield {"type": "trace", "trace": self.tracer.as_dict()}
        yield checkpoint_event

    def _emit_interrupted_checkpoint(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        step_data: Dict[str, Any],
        anchor_nodes: list[str],
        resume_step_idx: int,
        total_steps: int,
        blackboard: BlackboardState,
        session_id: Optional[str] = None,
        cancel_event: Any = None,
    ) -> Iterable[Dict[str, Any]]:
        paused_concept = (
            anchor_nodes[min(resume_step_idx, max(0, len(anchor_nodes) - 1))]
            if anchor_nodes
            else target_section
        )
        if getattr(cancel_event, "reason", "") == "barge_in":
            self._ensure_main_frame(blackboard)
            self._persist_checkpoint(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
                step_data=step_data,
                anchor_nodes=anchor_nodes,
                status="WAITING_SOCRATIC",
                paused_agent="professor",
                next_agent="professor",
                paused_concept=paused_concept,
                question="",
                next_step_idx=resume_step_idx,
                total_steps=total_steps,
                blackboard=blackboard,
                session_id=session_id,
            )
            return

        lang = normalize_lang(getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi")
        side_frame = self.push_side_frame(
            blackboard,
            topic=tr(lang, f"Tạm dừng tại {paused_concept[:36]}", f"Paused at {paused_concept[:36]}"),
        )
        question = tr(
            lang,
            f"✋ Thầy đã dừng bút và mở **Nhánh giải đáp phụ (Frame 1)** cho **{paused_concept}**. "
            "Em cứ đặt câu hỏi, bấm công thức trên bảng hoặc khoanh bút hỏi ngang (tờ nháp chính vẫn được giữ nguyên), xong bấm **Đã hiểu, quay lại bài chính** nhé!",
            f"✋ Lesson paused on **Clarification Branch (Frame 1)** for **{paused_concept}**. "
            "Ask anything, click a board step, or draw your question while your main sheet stays intact, then click **Got it, back to main lesson**!",
        )
        checkpoint_event = self._persist_checkpoint(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            step_data=step_data,
            anchor_nodes=anchor_nodes,
            status="INTERRUPTED",
            paused_agent="professor",
            next_agent="professor",
            paused_concept=paused_concept,
            question=question,
            next_step_idx=resume_step_idx,
            total_steps=total_steps,
            blackboard=blackboard,
            session_id=session_id,
        )
        yield {"type": "trace", "trace": self.tracer.as_dict()}
        yield checkpoint_event

    @staticmethod
    def _resolve_beat_title(beat: Dict[str, Any], lang: str, beat_num: int) -> str:
        norm = normalize_lang(lang)
        vi_title = str(beat.get("title") or "").strip()
        if norm == "en":
            en_title = str(beat.get("title_en") or "").strip()
            if en_title:
                return en_title
            if vi_title and not has_vietnamese_diacritics(vi_title):
                return vi_title
            arch = str(beat.get("archetype") or "").strip()
            return _ARCHETYPE_EN_TITLES.get(arch, f"Beat {beat_num}")
        return vi_title or str(beat.get("title_en") or "").strip() or f"Chặng {beat_num}"

    @staticmethod
    def _activate_beat_on_blackboard(
        blackboard: BlackboardState,
        beats: List[Dict[str, Any]],
        beat_idx: int,
        target_section: str,
    ) -> Dict[str, Any]:
        lang = normalize_lang(getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi")
        total = len(beats)
        clamped = max(0, min(beat_idx, total - 1))
        beat = beats[clamped]
        beat_word = tr(lang, "Chặng", "Beat")
        outline = "\n".join(
            f"{'👉 ' if i == clamped else '   '}{beat_word} {i + 1}/{total}: "
            f"{MultiAgentRuntime._resolve_beat_title(b, lang, i + 1)} [{b.get('archetype', 'definition_formula')}]"
            for i, b in enumerate(beats)
        )
        beat_md = str(beat.get("markdown") or "").strip()
        beat_title = MultiAgentRuntime._resolve_beat_title(beat, lang, clamped + 1)
        blackboard.micro_context = beat_md
        blackboard.macro_context = f"[SECTION BEAT ROADMAP]\n{outline}\n\n[ACTIVE BEAT VERBATIM SLICE]\n{beat_md}".strip()
        blackboard.lesson_goal = f"{target_section} — {beat_word} {clamped + 1}/{total}: {beat_title}"
        active_meta = {
            "beat_id": str(beat.get("beat_id") or f"beat_{clamped + 1}"),
            "title": beat_title,
            "title_en": str(beat.get("title_en") or "").strip(),
            "archetype": str(beat.get("archetype") or "definition_formula"),
            "needs_simulation": bool(beat.get("needs_simulation", False)),
            "beat_idx": clamped,
            "total_beats": total,
        }
        blackboard.artifacts["active_beat"] = active_meta
        return active_meta

    def execute_learning(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        step_data: Dict[str, Any],
        macro_context: str,
        anchor_nodes: Optional[list[str]] = None,
        prerequisite_mode: Optional[str] = None,
        interactive_checkpoints: Optional[bool] = None,
        cancel_event: Optional[Any] = None,
        language: str = "",
        workspace_telemetry: Optional[Dict[str, Any]] = None,
    ) -> Iterable[Dict[str, Any]]:
        """Run unified ProfessorAgent Socratic tutoring flow with Adaptive Beats, Dual-Depth & Course Call-Stack."""
        blackboard = self.build_blackboard(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            step_data=step_data,
            macro_context=macro_context,
            language=language,
            workspace_telemetry=workspace_telemetry,
        )
        lang = normalize_lang(blackboard.language)
        resolved_mode = prerequisite_mode or step_data.get("prerequisite_mode", "auto")
        depth_mode = "express" if str(step_data.get("depth_mode") or "deep").strip().lower() == "express" else "deep"
        raw_beats = [
            dict(b)
            for b in (step_data.get("teaching_beats") or [])
            if isinstance(b, dict) and str(b.get("markdown") or "").strip()
        ]
        blackboard.artifacts["prerequisite_mode"] = resolved_mode
        blackboard.artifacts["depth_mode"] = depth_mode
        blackboard.artifacts["visual_figures"] = list(step_data.get("figures") or [])
        blackboard.artifacts["page_images"] = list(step_data.get("page_images") or [])
        if raw_beats:
            blackboard.artifacts["teaching_beats"] = raw_beats

        sub_focus = step_data.get("subsection_focus")
        init_board = step_data.get("initial_board_state")
        stage_idx = int(sub_focus.get("stage_idx", 0) or 0) if isinstance(sub_focus, dict) else 0
        if depth_mode == "express":
            sheet_title = tr(
                lang,
                f"Tờ tổng hợp: {target_section or 'Bài học'}",
                f"Summary Sheet: {target_section or 'Lesson'}",
            )
        elif isinstance(sub_focus, dict) and sub_focus.get("title"):
            sheet_title = tr(
                lang,
                f"Tiểu mục {stage_idx + 1}: {sub_focus['title']}",
                f"Subsection {stage_idx + 1}: {sub_focus['title']}",
            )
        elif len(raw_beats) >= 2:
            first_title = self._resolve_beat_title(raw_beats[0], lang, 1)
            sheet_title = tr(
                lang,
                f"Chặng 1/{len(raw_beats)}: {first_title or target_section}",
                f"Beat 1/{len(raw_beats)}: {first_title or target_section}",
            )
        else:
            sheet_title = target_section or tr(lang, "Tờ nháp 1", "Sheet 1")

        relay_new_sheet_action: Optional[Dict[str, Any]] = None
        if isinstance(init_board, dict) and isinstance(init_board.get("sheets"), list) and len(init_board["sheets"]) > 0:
            from runtime.protocols import summarize_board_state_for_prompt

            blackboard.artifacts["previous_sheets_summary"] = summarize_board_state_for_prompt(init_board)
            relay_new_sheet_action = normalize_board_action({
                "op": "new_sheet",
                "id": f"sheet_stage_{stage_idx + 1}_{uuid.uuid4().hex[:4]}",
                "title": sheet_title,
            })
            blackboard.artifacts["board_state"] = apply_board_actions(
                init_board,
                [relay_new_sheet_action] if relay_new_sheet_action else [],
                default_title=sheet_title,
            )
        else:
            blackboard.artifacts["board_state"] = apply_board_actions(None, [], default_title=sheet_title)

        anchor_nodes = anchor_nodes or step_data.get("main_entities", []) or []
        self._seed_section_agenda(blackboard, raw_beats, anchor_nodes, lang)
        interactive = (
            interactive_checkpoints
            if interactive_checkpoints is not None
            else bool(step_data.get("interactive_checkpoints", False))
        )

        self._ensure_main_frame(blackboard)
        self.tracer.start_trace(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            workflow_mode="LEARNING",
        )
        self.tracer.record("runtime_status", message="Initializing Omni-Tutor v3.1 Runtime...")
        yield {"type": "trace", "trace": self.tracer.as_dict()}
        yield {"type": "status", "message": "Initializing Omni-Tutor v3.1 Runtime..."}
        if relay_new_sheet_action is not None:
            yield {
                "type": "board_action",
                "agent": "supervisor",
                "board_action": relay_new_sheet_action,
                "board_state": blackboard.artifacts["board_state"],
            }

        supervisor_task = AgentTask(
            task_id="supervisor_learning",
            agent_name="supervisor",
            instruction="Select the workflow mode for this learning step.",
            requires_critic=False,
            metadata={"action_mode": "LEARNING", "depth_mode": depth_mode, "language": lang},
        )
        supervisor_result = self.agents["supervisor"].run(supervisor_task, blackboard)
        blackboard.agent_messages.append(supervisor_result.message)
        yield agent_result_to_event(supervisor_result)

        yield {
            "type": "status",
            "message": tr(
                lang,
                "GraphAgent & MemoryAgent đang tải ngữ cảnh song song...",
                "GraphAgent & MemoryAgent prefetching context in parallel...",
            ),
        }
        yield from self._prefetch_context_parallel(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            blackboard=blackboard,
            anchor_nodes=anchor_nodes,
            resolved_mode=resolved_mode,
        )

        if depth_mode == "express":
            if raw_beats:
                beat_word = tr(lang, "Chặng", "Beat")
                outline = "\n".join(
                    f"- {beat_word} {i + 1}: {self._resolve_beat_title(b, lang, i + 1)} [{b.get('archetype', '')}]"
                    for i, b in enumerate(raw_beats)
                )
                combined_md = "\n\n".join(str(b.get("markdown") or "") for b in raw_beats)[:11000]
                blackboard.macro_context = f"[EXPRESS BEAT OUTLINE]\n{outline}\n\n{combined_md}".strip()
                blackboard.micro_context = outline
            beat_instruction = tr(
                lang,
                f"Chế độ CẤP TỐC cho mục '{target_section}': tổng hợp tinh gọn trực giác cốt lõi, "
                "đóng khung các công thức quan trọng nhất lên bảng kèm giải nghĩa ký hiệu và đặt 1 bài tập điền khuyết nhanh để chốt mục.",
                f"EXPRESS mode for '{target_section}': distill core intuition concisely, "
                "write the essential formulas with clear symbol definitions on the board, and end with 1 crisp [[CHECKPOINT:{{...}}]] exercise.",
            )
            yield from self._execute_professor_beat(
                beat_idx=0,
                instruction=beat_instruction,
                blackboard=blackboard,
                interactive=interactive,
                cancel_event=cancel_event,
                metadata_extra={"depth_mode": "express", "language": lang},
            )
            if cancel_event is not None and cancel_event.is_set():
                yield from self._emit_interrupted_checkpoint(
                    user_id=user_id,
                    target_file=target_file,
                    target_section=target_section,
                    step_data=step_data,
                    anchor_nodes=anchor_nodes,
                    resume_step_idx=1,
                    total_steps=2,
                    blackboard=blackboard,
                    cancel_event=cancel_event,
                )
                return
            last_meta = blackboard.artifacts.get("_last_beat_meta") or {}
            ckpt_dir = last_meta.get("checkpoint")
            if interactive and ckpt_dir is not None and not last_meta.get("lesson_complete"):
                yield from self._emit_socratic_checkpoint(
                    user_id=user_id,
                    target_file=target_file,
                    target_section=target_section,
                    step_data=step_data,
                    anchor_nodes=anchor_nodes,
                    next_beat_idx=1,
                    total_beats=2,
                    blackboard=blackboard,
                    checkpoint_directive=ckpt_dir,
                )
                return
            yield from self._finalize_learning(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
                step_data=step_data,
                anchor_nodes=anchor_nodes,
                blackboard=blackboard,
            )
            return

        if len(raw_beats) >= 2:
            total_beats = len(raw_beats)
            if interactive:
                active_meta = self._activate_beat_on_blackboard(blackboard, raw_beats, 0, target_section)
                beat_instruction = tr(
                    lang,
                    f"Giảng CHUYÊN SÂU Chặng 1/{total_beats} ('{active_meta['title']}', kiểu '{active_meta['archetype']}') của mục '{target_section}'. "
                    "Đi từng bước chi tiết trên bảng nháp, tuyệt đối không rút gọn và kết thúc chặng bằng [[CHECKPOINT:{...}]] trước khi sang Chặng 2.",
                    f"Teach DEEP Beat 1/{total_beats} ('{active_meta['title']}', archetype '{active_meta['archetype']}') of '{target_section}'. "
                    "Walk through every derivation step thoroughly on the board without skipping, and close Beat 1 with [[CHECKPOINT:{...}]] before moving to Beat 2.",
                )
                yield from self._execute_professor_beat(
                    beat_idx=0,
                    instruction=beat_instruction,
                    blackboard=blackboard,
                    interactive=True,
                    cancel_event=cancel_event,
                    metadata_extra={"depth_mode": "deep", "language": lang},
                )
                if cancel_event is not None and cancel_event.is_set():
                    yield from self._emit_interrupted_checkpoint(
                        user_id=user_id,
                        target_file=target_file,
                        target_section=target_section,
                        step_data=step_data,
                        anchor_nodes=anchor_nodes,
                        resume_step_idx=0,
                        total_steps=total_beats,
                        blackboard=blackboard,
                        cancel_event=cancel_event,
                    )
                    return
                last_meta = blackboard.artifacts.get("_last_beat_meta") or {}
                yield from self._emit_socratic_checkpoint(
                    user_id=user_id,
                    target_file=target_file,
                    target_section=target_section,
                    step_data=step_data,
                    anchor_nodes=anchor_nodes,
                    next_beat_idx=1,
                    total_beats=total_beats,
                    blackboard=blackboard,
                    checkpoint_directive=last_meta.get("checkpoint"),
                )
                return

            # Non-interactive deep mode iterates across all beats without dropping tail slices
            from runtime.protocols import summarize_board_state_for_prompt

            for b_idx in range(total_beats):
                if b_idx > 0:
                    cur_board = blackboard.artifacts.get("board_state")
                    blackboard.artifacts["previous_sheets_summary"] = summarize_board_state_for_prompt(cur_board)
                    b_title = self._resolve_beat_title(raw_beats[b_idx], lang, b_idx + 1)
                    next_sheet = normalize_board_action({
                        "op": "new_sheet",
                        "id": f"sheet_beat_{b_idx + 1}_{uuid.uuid4().hex[:4]}",
                        "title": tr(
                            lang,
                            f"Chặng {b_idx + 1}/{total_beats}: {b_title}",
                            f"Beat {b_idx + 1}/{total_beats}: {b_title}",
                        ),
                    })
                    if next_sheet:
                        blackboard.artifacts["board_state"] = apply_board_actions(cur_board, [next_sheet])
                        yield {
                            "type": "board_action",
                            "agent": "supervisor",
                            "board_action": next_sheet,
                            "board_state": blackboard.artifacts["board_state"],
                        }
                active_meta = self._activate_beat_on_blackboard(blackboard, raw_beats, b_idx, target_section)
                yield from self._execute_professor_beat(
                    beat_idx=b_idx,
                    instruction=tr(
                        lang,
                        f"Giảng CHUYÊN SÂU Chặng {b_idx + 1}/{total_beats} ('{active_meta['title']}') của mục '{target_section}'.",
                        f"Teach DEEP Beat {b_idx + 1}/{total_beats} ('{active_meta['title']}') of '{target_section}'.",
                    ),
                    blackboard=blackboard,
                    interactive=False,
                    cancel_event=cancel_event,
                    metadata_extra={"depth_mode": "deep", "language": lang},
                )
                if cancel_event is not None and cancel_event.is_set():
                    yield from self._emit_interrupted_checkpoint(
                        user_id=user_id,
                        target_file=target_file,
                        target_section=target_section,
                        step_data=step_data,
                        anchor_nodes=anchor_nodes,
                        resume_step_idx=b_idx,
                        total_steps=total_beats,
                        blackboard=blackboard,
                        cancel_event=cancel_event,
                    )
                    return
            yield from self._finalize_learning(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
                step_data=step_data,
                anchor_nodes=anchor_nodes,
                blackboard=blackboard,
            )
            return

        beat_instruction = tr(
            lang,
            f"Giảng bài cho mục '{target_section}' theo nhịp Socratic tự chủ. "
            f"Trọng tâm: {blackboard.lesson_goal or step_data.get('content_focus', target_section)}",
            f"Teach '{target_section}' in autonomous Socratic pacing. "
            f"Focus: {blackboard.lesson_goal or step_data.get('content_focus', target_section)}",
        )
        yield from self._execute_professor_beat(
            beat_idx=0,
            instruction=beat_instruction,
            blackboard=blackboard,
            interactive=interactive,
            cancel_event=cancel_event,
            metadata_extra={"depth_mode": depth_mode, "language": lang},
        )

        if cancel_event is not None and cancel_event.is_set():
            yield from self._emit_interrupted_checkpoint(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
                step_data=step_data,
                anchor_nodes=anchor_nodes,
                resume_step_idx=1,
                total_steps=2,
                blackboard=blackboard,
                cancel_event=cancel_event,
            )
            return

        last_meta = blackboard.artifacts.get("_last_beat_meta") or {}
        ckpt_dir = last_meta.get("checkpoint")
        lesson_complete = bool(last_meta.get("lesson_complete"))
        if interactive and (ckpt_dir is not None or not lesson_complete):
            yield from self._emit_socratic_checkpoint(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
                step_data=step_data,
                anchor_nodes=anchor_nodes,
                next_beat_idx=1,
                total_beats=2,
                blackboard=blackboard,
                checkpoint_directive=ckpt_dir,
            )
            return

        if "simulation" in (step_data.get("required_agents") or []) and not blackboard.artifacts.get("simulation") and "simulation" in self.agents:
            sim_kw: Dict[str, Any] = {
                "user_id": user_id,
                "target_file": target_file,
                "target_section": target_section,
                "step_data": step_data,
                "macro_context": macro_context,
            }
            if lang != "vi":
                sim_kw["language"] = lang
            sim = self.generate_simulation(**sim_kw)
            if isinstance(sim, dict) and not sim.get("error"):
                yield {"type": "visual_action", "agent": "simulation", "simulation": sim}

        yield from self._finalize_learning(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            step_data=step_data,
            anchor_nodes=anchor_nodes,
            blackboard=blackboard,
        )

    def resume_learning(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        student_reply: str = "",
        action: str = "answer",
        selected_box: Optional[List[int]] = None,
        board_answer: str = "",
        interactive_checkpoints: bool = True,
        cancel_event: Optional[Any] = None,
        language: str = "",
        playhead_commit: Optional[Dict[str, Any]] = None,
        workspace_telemetry: Optional[Dict[str, Any]] = None,
    ) -> Iterable[Dict[str, Any]]:
        """Restore Neo4j LessonSession + Call-Stack, evaluate reply/click/blank, and advance ProfessorAgent."""
        session = self.get_active_session(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
        )
        if not isinstance(session, dict) or not session.get("blackboard_json"):
            yield {"type": "error", "message": "No active Socratic lesson session found to resume."}
            return

        blackboard = BlackboardState.model_validate_json(session["blackboard_json"])
        cid = self._resolve_session_course_id(
            session=session,
            blackboard=blackboard,
            target_file=target_file,
        )
        if cid:
            blackboard.artifacts["course_id"] = cid
        scoped_wt = self._scope_telemetry_for_course(workspace_telemetry, cid)
        if scoped_wt:
            blackboard.artifacts["workspace_telemetry"] = scoped_wt
        elif isinstance(blackboard.artifacts.get("workspace_telemetry"), dict) and blackboard.artifacts["workspace_telemetry"]:
            rescoped = self._scope_telemetry_for_course(blackboard.artifacts["workspace_telemetry"], cid)
            if rescoped:
                blackboard.artifacts["workspace_telemetry"] = rescoped
        latest_prof = self._resolve_discipline_profile(
            course_id=cid or None,
            target_file=target_file,
            workspace_telemetry=blackboard.artifacts.get("workspace_telemetry") if isinstance(blackboard.artifacts.get("workspace_telemetry"), dict) else None,
        )
        if latest_prof:
            blackboard.artifacts["discipline_profile"] = latest_prof
        latest_proj = self._refresh_project_context(
            user_id=user_id,
            course_id=cid,
            target_file=target_file,
            target_section=target_section,
            workspace_telemetry=blackboard.artifacts.get("workspace_telemetry") if isinstance(blackboard.artifacts.get("workspace_telemetry"), dict) else None,
        )
        if latest_proj:
            blackboard.artifacts["project_context"] = latest_proj
        else:
            blackboard.artifacts.pop("project_context", None)
        if isinstance(session.get("depth_mode"), str) and session["depth_mode"].strip().lower() in {"deep", "express"}:
            blackboard.artifacts["depth_mode"] = session["depth_mode"].strip().lower()
        explicit_lang = str(language or "").strip()
        if not explicit_lang:
            db_lang = self._resolve_lang(user_id, "")
            explicit_lang = (
                db_lang
                if db_lang != "vi"
                else (session.get("language") or getattr(blackboard, "language", "") or "vi")
            )
        lang = normalize_lang(explicit_lang)
        blackboard.language = lang
        blackboard.artifacts["language"] = lang
        self._apply_playhead_truncation(blackboard, playhead_commit)

        if not isinstance(blackboard.artifacts.get("board_state"), dict):
            raw_board = session.get("board_state")
            if raw_board is None and session.get("board_state_json"):
                try:
                    raw_board = json.loads(str(session["board_state_json"]))
                except Exception:
                    raw_board = None
            blackboard.artifacts["board_state"] = (
                raw_board
                if isinstance(raw_board, dict)
                else apply_board_actions(None, [], default_title=target_section or tr(lang, "Tờ nháp 1", "Sheet 1"))
            )

        # Automatically POP active side frame if resuming main stream
        if len(blackboard.call_stack) > 1 and blackboard.call_stack[-1].frame_type == "side":
            side_f = blackboard.call_stack.pop()
            digest = self._synthesize_return_digest(side_f, language=lang)
            main_f = self._ensure_main_frame(blackboard)
            main_f.return_digest = digest
            main_f.messages.append({"role": "system", "content": f"[Return Digest]: {digest}"})
            bs = blackboard.artifacts.get("board_state")
            if isinstance(bs, dict) and side_f.parent_sheet_id:
                if any(s.get("sheet_id") == side_f.parent_sheet_id for s in (bs.get("sheets") or [])):
                    bs["active_sheet_id"] = side_f.parent_sheet_id

        step_data = json.loads(session.get("step_data_json") or "{}")
        anchor_nodes = list(step_data.get("main_entities") or [])
        current_idx = int(session.get("current_step_idx", 1) or 1)
        total_steps = max(2, int(session.get("total_steps", 2) or 2))
        paused_concept = str(session.get("paused_concept") or (anchor_nodes[0] if anchor_nodes else target_section))
        target_figure_id = str(session.get("target_figure_id") or "")
        target_hotspot_label = str(session.get("target_hotspot_label") or paused_concept)

        raw_target_box = session.get("target_box")
        if raw_target_box is None and session.get("target_box_json"):
            try:
                raw_target_box = json.loads(str(session["target_box_json"]))
            except Exception:
                raw_target_box = None
        target_box = list(raw_target_box) if isinstance(raw_target_box, list) and len(raw_target_box) == 4 else None

        pending_blank = session.get("pending_blank")
        if pending_blank is None and session.get("pending_blank_json"):
            try:
                raw_blank = json.loads(str(session["pending_blank_json"]))
                pending_blank = raw_blank if isinstance(raw_blank, dict) else None
            except Exception:
                pending_blank = None

        self.tracer.start_trace(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            workflow_mode="LEARNING_RESUME",
        )
        self.tracer.record("runtime_status", message=f"Resuming Socratic session at beat {current_idx + 1}.")
        yield {"type": "trace", "trace": self.tracer.as_dict()}
        yield {"type": "status", "message": "Restoring paused lesson state from Neo4j..."}

        if action == "continue":
            blackboard.artifacts["checkpoint_wrong_attempts"] = 0
        follow_up_hint = ""
        if action == "answer" and (student_reply.strip() or selected_box or board_answer.strip()):
            eval_evidence: Dict[str, Any] = {
                "verified": False,
                "basis": "tentative",
                "is_uncertainty": False,
                "evidence_quote": "",
                "source": "chat",
            }
            visual_match: Optional[bool] = None
            if target_box and selected_box and len(selected_box) == 4:
                visual_match = self._boxes_match(selected_box, target_box)

            if visual_match is False:
                understood = False
                misconception = tr(
                    lang,
                    f"Chọn nhầm vùng trên {target_figure_id or 'hình minh họa'} khi xác định '{target_hotspot_label}'",
                    f"Selected the wrong region on {target_figure_id or 'figure'} for '{target_hotspot_label}'",
                )
                eval_evidence = {
                    "verified": True,
                    "basis": "verified_evidence",
                    "is_uncertainty": False,
                    "evidence_quote": f"hotspot_click:{selected_box}",
                    "source": "hotspot",
                }
                feedback = tr(
                    lang,
                    f"Vùng em vừa chọn (khung màu đỏ) chưa phải vị trí của **{target_hotspot_label}**. "
                    "Hãy đối chiếu với khung xanh ngọc Thầy vừa rọi trực tiếp trên hình để thấy điểm khác biệt nhé!",
                    f"The selected region (red frame) is not **{target_hotspot_label}**. "
                    "Compare it against the emerald spotlight on the figure!",
                )
                cmp_vis = {
                    "action": "compare_regions",
                    "figure_id": target_figure_id,
                    "student_box": [int(v) for v in selected_box],
                    "correct_box": [int(v) for v in target_box],
                    "label": target_hotspot_label,
                }
                yield {"type": "visual_action", "agent": "professor", "visual_action": cmp_vis}
                pin_cmp = visual_action_to_board_action(cmp_vis, blackboard.artifacts.get("visual_figures"))
                if pin_cmp:
                    updated_board = apply_board_actions(blackboard.artifacts.get("board_state"), [pin_cmp])
                    blackboard.artifacts["board_state"] = updated_board
                    yield {"type": "board_action", "agent": "professor", "board_action": pin_cmp, "board_state": updated_board}
            elif board_answer.strip() and isinstance(pending_blank, dict):
                ans_clean = board_answer.strip()
                expected = str(pending_blank.get("expected") or paused_concept).strip()
                choices = [str(c) for c in (pending_blank.get("choices") or [])]
                prompt_latex = str(pending_blank.get("prompt_latex") or "").strip()
                blank_id = str(pending_blank.get("id") or f"blank_step_{current_idx}")
                is_uncertain_blank = is_uncertainty_reply(ans_clean)
                if is_uncertain_blank:
                    understood = False
                    misconception = ""
                    eval_evidence = {
                        "verified": False,
                        "basis": "tentative",
                        "is_uncertainty": True,
                        "evidence_quote": "",
                        "source": "blank",
                    }
                    hint_seed = str(pending_blank.get("hint") or "").strip()
                    feedback = hint_seed or tr(
                        lang,
                        f"Mình tách nhỏ công thức ngay trước ô trống để tìm đại lượng liên quan tới **{paused_concept}** nhé.",
                        f"Let's inspect the step right above the blank to isolate the missing term for **{paused_concept}**.",
                    )
                elif self._is_direct_blank_match(ans_clean, expected, prompt_latex):
                    understood = True
                    misconception = ""
                    feedback = tr(
                        lang,
                        f"Chính xác! Em đã điền đúng **{expected}** ngay trên bảng nháp.",
                        f"Spot on! You filled **{expected}** correctly right on the board.",
                    )
                else:
                    chat_llm = getattr(self.llm_service, "chat_llm", None) if self.llm_service is not None else None
                    if ans_clean in choices or chat_llm is None:
                        understood = False
                        misconception = tr(
                            lang,
                            f"Điền nhầm ô trên bảng nháp: chọn '{ans_clean}' thay vì đúng khái niệm.",
                            f"Incorrect blank entry: entered '{ans_clean}' instead of the target concept.",
                        )
                        eval_evidence = evaluate_misconception_evidence(
                            misconception=misconception,
                            evidence_quote=ans_clean,
                            source_kind="blank",
                            candidate_sources=[ans_clean],
                        )
                        feedback = str(
                            pending_blank.get("hint")
                            or tr(
                                lang,
                                "Em kiểm tra lại định nghĩa hoặc dấu phép tính ngay bước trước nhé!",
                                "Check the definition or operation sign from the step right above!",
                            )
                        )
                    else:
                        blank_stem = " | ".join(
                            part
                            for part in (
                                str(pending_blank.get("markdown") or pending_blank.get("text") or "").strip(),
                                prompt_latex,
                            )
                            if part
                        )
                        blank_question_ctx = (
                            f"{blank_stem} (Expected value for [?]: {expected})"
                            if blank_stem
                            else str(session.get("pending_question", ""))
                        )
                        understood, feedback, misconception, eval_evidence = self._evaluate_socratic_reply_grounded(
                            student_reply=ans_clean,
                            pending_question=blank_question_ctx,
                            paused_concept=expected,
                            blackboard=blackboard,
                            source_kind="blank",
                        )

                if understood:
                    blackboard.artifacts["checkpoint_wrong_attempts"] = 0
                    ok_act = normalize_board_action(
                        {
                            "op": "emphasize",
                            "id": f"ok_{blank_id}",
                            "target_id": blank_id,
                            "style": "circle",
                            "color": "emerald",
                            "label": expected or ans_clean,
                        },
                        idx=91,
                    )
                    if ok_act:
                        updated_board = apply_board_actions(blackboard.artifacts.get("board_state"), [ok_act])
                        blackboard.artifacts["board_state"] = updated_board
                        yield {"type": "board_action", "agent": "professor", "board_action": ok_act, "board_state": updated_board}
                else:
                    prev_wrong = int(blackboard.artifacts.get("checkpoint_wrong_attempts", 0) or 0)
                    is_uncertain_ev = bool(eval_evidence.get("is_uncertainty"))
                    wrong_attempts = (2 if prev_wrong < 2 else prev_wrong + 1) if is_uncertain_ev else (prev_wrong + 1)
                    blackboard.artifacts["checkpoint_wrong_attempts"] = wrong_attempts
                    if not is_uncertain_ev:
                        if paused_concept and self.graph_db is not None and eval_evidence.get("verified"):
                            persist_verified_misconception(
                                self.graph_db,
                                paused_concept,
                                misconception,
                                user_id=user_id,
                                evidence_quote=str(eval_evidence.get("evidence_quote") or ""),
                                source=str(eval_evidence.get("source") or "blank"),
                            )

                        unresolved = [
                            str(x).strip()
                            for x in blackboard.artifacts.get("unresolved_misconceptions", [])
                            if str(x).strip()
                        ]
                        if paused_concept and paused_concept not in unresolved:
                            unresolved.append(paused_concept)
                        blackboard.artifacts["unresolved_misconceptions"] = unresolved

                    if wrong_attempts < 3 and interactive_checkpoints:
                        if is_uncertain_ev:
                            strike_reason = tr(
                                lang,
                                "Đang mở gợi ý từng bước ngay bên dưới",
                                "Opening step-by-step guidance below",
                            )
                        else:
                            strike_reason = (
                                tr(
                                    lang,
                                    f"Thử lần {wrong_attempts} — chưa chính xác, xem gợi ý bên dưới rồi điền lại nhé",
                                    f"Attempt {wrong_attempts} — not quite right, check the hint below and try again",
                                )
                                if wrong_attempts == 1
                                else tr(
                                    lang,
                                    "Chưa chính xác — Thầy đang mở phần bổ trợ ngay giúp em",
                                    "Not quite yet — opening a prerequisite side bridge to help",
                                )
                            )
                        strike_act = normalize_board_action(
                            {
                                "op": "strike_out",
                                "id": f"err_{blank_id}_{wrong_attempts}",
                                "target_id": blank_id,
                                "reason": strike_reason,
                            },
                            idx=92,
                        )
                        if strike_act is not None:
                            updated_board = apply_board_actions(blackboard.artifacts.get("board_state"), [strike_act])
                            blackboard.artifacts["board_state"] = updated_board
                            yield {
                                "type": "board_action",
                                "agent": "remediation",
                                "board_action": strike_act,
                                "board_state": updated_board,
                            }

                        if wrong_attempts == 1:
                            hint_note = normalize_board_action(
                                {
                                    "op": "note",
                                    "id": f"remedy_{blank_id}",
                                    "insert_after": blank_id,
                                    "tone": "warning",
                                    "title": tr(lang, "Gợi ý lần 1", "Hint 1"),
                                    "text": feedback,
                                },
                                idx=93,
                            )
                            if hint_note is not None:
                                updated_board = apply_board_actions(blackboard.artifacts.get("board_state"), [hint_note])
                                blackboard.artifacts["board_state"] = updated_board
                                yield {
                                    "type": "board_action",
                                    "agent": "remediation",
                                    "board_action": hint_note,
                                    "board_state": updated_board,
                                }
                            if self.stream_agent_outputs:
                                yield {
                                    "type": "chunk",
                                    "agent": "remediation",
                                    "content": tr(
                                        lang,
                                        f"Chưa đúng hẳn rồi — em xem gợi ý ngay dưới ô trống trên bảng và thử lại lần nữa nhé! ({feedback})",
                                        f"Not quite there — look at the hint pinned beneath the blank on the board and try again! ({feedback})",
                                    ),
                                }
                            ckpt_event = self._persist_checkpoint(
                                user_id=user_id,
                                target_file=target_file,
                                target_section=target_section,
                                step_data=step_data,
                                anchor_nodes=anchor_nodes,
                                status="WAITING_SOCRATIC",
                                paused_agent="professor",
                                next_agent="professor",
                                paused_concept=paused_concept,
                                question=str(session.get("pending_question") or ""),
                                next_step_idx=current_idx,
                                total_steps=total_steps,
                                blackboard=blackboard,
                                target_figure_id=target_figure_id,
                                target_hotspot_label=target_hotspot_label,
                                target_box=target_box,
                                pending_blank=pending_blank,
                                session_id=str(session.get("session_id") or "") or None,
                            )
                            yield ckpt_event
                            return

                        yield from self._run_auto_gap_scaffold(
                            user_id=user_id,
                            target_file=target_file,
                            target_section=target_section,
                            step_data=step_data,
                            anchor_nodes=anchor_nodes,
                            paused_concept=paused_concept,
                            blank_id=blank_id,
                            blackboard=blackboard,
                            current_idx=current_idx,
                            total_steps=total_steps,
                            pending_blank=pending_blank,
                            session_id=str(session.get("session_id") or "") or None,
                            is_timer_trigger=False,
                            guiding_hint=feedback,
                        )
                        return

                    blackboard.artifacts["checkpoint_wrong_attempts"] = 0
                    err_acts = [
                        act
                        for act in (
                            normalize_board_action(
                                {
                                    "op": "strike_out",
                                    "id": f"err_{blank_id}",
                                    "target_id": blank_id,
                                    "reason": tr(lang, f"Đáp án chuẩn: {expected}", f"Expected answer: {expected}"),
                                },
                                idx=92,
                            ),
                            normalize_board_action(
                                {
                                    "op": "note",
                                    "id": f"remedy_{blank_id}",
                                    "insert_after": blank_id,
                                    "tone": "warning",
                                    "text": tr(
                                        lang,
                                        f"Đáp án chuẩn là **{expected}**. {feedback}",
                                        f"The expected answer is **{expected}**. {feedback}",
                                    ),
                                },
                                idx=93,
                            ),
                        )
                        if act is not None
                    ]
                    if err_acts:
                        updated_board = apply_board_actions(blackboard.artifacts.get("board_state"), err_acts)
                        blackboard.artifacts["board_state"] = updated_board
                        for err_act in err_acts:
                            yield {
                                "type": "board_action",
                                "agent": "remediation",
                                "board_action": err_act,
                                "board_state": updated_board,
                            }
            elif student_reply.strip():
                understood, feedback, misconception, eval_evidence = self._evaluate_socratic_reply_grounded(
                    student_reply=student_reply,
                    pending_question=str(session.get("pending_question", "")),
                    paused_concept=paused_concept,
                    blackboard=blackboard,
                    source_kind="chat",
                )
                if not understood and eval_evidence.get("is_uncertainty") and interactive_checkpoints:
                    prev_wrong = int(blackboard.artifacts.get("checkpoint_wrong_attempts", 0) or 0)
                    if prev_wrong < 2:
                        blackboard.artifacts["checkpoint_wrong_attempts"] = 2
                        blank_id_chat = (
                            str(pending_blank.get("id") or f"blank_step_{current_idx}")
                            if isinstance(pending_blank, dict)
                            else ""
                        )
                        hint_chat = (
                            str(pending_blank.get("hint") or "").strip()
                            if isinstance(pending_blank, dict)
                            else ""
                        ) or feedback
                        yield from self._run_auto_gap_scaffold(
                            user_id=user_id,
                            target_file=target_file,
                            target_section=target_section,
                            step_data=step_data,
                            anchor_nodes=anchor_nodes,
                            paused_concept=paused_concept,
                            blank_id=blank_id_chat,
                            blackboard=blackboard,
                            current_idx=current_idx,
                            total_steps=total_steps,
                            pending_blank=pending_blank if isinstance(pending_blank, dict) else None,
                            session_id=str(session.get("session_id") or "") or None,
                            is_timer_trigger=False,
                            guiding_hint=hint_chat,
                        )
                        return
                    blackboard.artifacts["checkpoint_wrong_attempts"] = 0
                if understood and visual_match is True and target_figure_id and target_box:
                    ok_vis = {
                        "action": "spotlight",
                        "figure_id": target_figure_id,
                        "box_2d": [int(v) for v in target_box],
                        "label": f"✅ {target_hotspot_label}",
                    }
                    yield {"type": "visual_action", "agent": "professor", "visual_action": ok_vis}
                    pin_ok = visual_action_to_board_action(ok_vis, blackboard.artifacts.get("visual_figures"))
                    if pin_ok:
                        updated_board = apply_board_actions(blackboard.artifacts.get("board_state"), [pin_ok])
                        blackboard.artifacts["board_state"] = updated_board
                        yield {"type": "board_action", "agent": "professor", "board_action": pin_ok, "board_state": updated_board}
            else:
                understood = True
                misconception = ""
                feedback = tr(
                    lang,
                    f"Chính xác! Em đã chọn đúng vị trí của **{target_hotspot_label}** ngay trên hình.",
                    f"Correct! You pinpointed **{target_hotspot_label}** on the figure.",
                )
                if target_figure_id and target_box:
                    ok_vis = {
                        "action": "spotlight",
                        "figure_id": target_figure_id,
                        "box_2d": [int(v) for v in target_box],
                        "label": f"✅ {target_hotspot_label}",
                    }
                    yield {"type": "visual_action", "agent": "professor", "visual_action": ok_vis}
                    pin_ok = visual_action_to_board_action(ok_vis, blackboard.artifacts.get("visual_figures"))
                    if pin_ok:
                        updated_board = apply_board_actions(blackboard.artifacts.get("board_state"), [pin_ok])
                        blackboard.artifacts["board_state"] = updated_board
                        yield {"type": "board_action", "agent": "professor", "board_action": pin_ok, "board_state": updated_board}

            unresolved = [
                str(x).strip()
                for x in blackboard.artifacts.get("unresolved_misconceptions", [])
                if str(x).strip()
            ]
            if understood:
                blackboard.artifacts["unresolved_misconceptions"] = [x for x in unresolved if x != paused_concept]
                if paused_concept and self.graph_db is not None and hasattr(self.graph_db, "mark_concept_as_learned"):
                    try:
                        self.graph_db.mark_concept_as_learned(paused_concept, user_id=user_id)
                        if hasattr(self.graph_db, "record_fsrs_review"):
                            self.graph_db.record_fsrs_review(user_id, paused_concept, rating=3)
                    except Exception as exc:
                        print(f"[!] Failed to mark checkpoint concept '{paused_concept}' learned: {exc}")
                if self.stream_agent_outputs:
                    yield {
                        "type": "chunk",
                        "agent": "professor",
                        "content": tr(
                            lang,
                            f"### ✅ Xác nhận hiểu bài ({paused_concept})\n\n{feedback}",
                            f"### ✅ Concept Verified ({paused_concept})\n\n{feedback}",
                        ),
                    }
            else:
                is_uncertain_final = bool(eval_evidence.get("is_uncertainty"))
                if not is_uncertain_final:
                    if paused_concept and paused_concept not in unresolved:
                        unresolved.append(paused_concept)
                    blackboard.artifacts["unresolved_misconceptions"] = unresolved
                    if paused_concept and self.graph_db is not None and eval_evidence.get("verified"):
                        persist_verified_misconception(
                            self.graph_db,
                            paused_concept,
                            misconception,
                            user_id=user_id,
                            evidence_quote=str(eval_evidence.get("evidence_quote") or ""),
                            source=str(eval_evidence.get("source") or "chat"),
                        )

                revealed_expected = (
                    str(pending_blank.get("expected") or "").strip()
                    if isinstance(pending_blank, dict)
                    else ""
                )
                if is_uncertain_final and revealed_expected:
                    remediation_md = tr(
                        lang,
                        f"### 💡 Giải thích đáp án ({paused_concept})\n\nĐáp án cần điền là **{revealed_expected}**. {feedback}",
                        f"### 💡 Guided Solution ({paused_concept})\n\nThe expected answer is **{revealed_expected}**. {feedback}",
                    )
                    follow_up_hint = f" Briefly connect why '{revealed_expected}' completes the previous checkpoint on '{paused_concept}' before continuing."
                else:
                    remediation_md = tr(
                        lang,
                        f"### 🎯 Gỡ rối tư duy ({paused_concept})\n\n{feedback}",
                        f"### 🎯 Socratic Remediation ({paused_concept})\n\n{feedback}",
                    )
                    follow_up_hint = (
                        f" Briefly clarify '{paused_concept}' with a concrete intuition before continuing."
                        if is_uncertain_final
                        else f" Address learner misconception on '{paused_concept}': {misconception} (provide a clearer concrete example if helpful)."
                    )
                blackboard.agent_messages.append(
                    AgentMessage(
                        agent_name="remediation",
                        role="Socratic Remediation",
                        content=remediation_md,
                        confidence=0.9,
                        metadata={
                            "mode": "supplement",
                            "concept": paused_concept,
                            "misconception": misconception,
                            "basis": eval_evidence.get("basis", "tentative"),
                            "evidence_quote": eval_evidence.get("evidence_quote", ""),
                        },
                    )
                )
                if self.stream_agent_outputs:
                    yield {"type": "chunk", "agent": "remediation", "content": remediation_md}

        tail_hint = self._format_unspoken_tail_hint(blackboard, lang)
        if tail_hint:
            follow_up_hint = f"{follow_up_hint}{tail_hint}"

        depth_mode = str(
            blackboard.artifacts.get("depth_mode")
            or step_data.get("depth_mode")
            or session.get("depth_mode")
            or "deep"
        ).strip().lower()
        raw_beats = [
            dict(b)
            for b in (blackboard.artifacts.get("teaching_beats") or step_data.get("teaching_beats") or [])
            if isinstance(b, dict) and str(b.get("markdown") or "").strip()
        ]
        if depth_mode != "express" and len(raw_beats) >= 2 and current_idx < len(raw_beats):
            total_beats = len(raw_beats)
            from runtime.protocols import summarize_board_state_for_prompt

            cur_board = blackboard.artifacts.get("board_state")
            if isinstance(cur_board, dict) and cur_board.get("sheets") and current_idx > 0:
                blackboard.artifacts["previous_sheets_summary"] = summarize_board_state_for_prompt(cur_board)
                beat_sheet_id = f"sheet_beat_{current_idx + 1}"
                if not any(s.get("sheet_id") == beat_sheet_id for s in (cur_board.get("sheets") or [])):
                    b_title = self._resolve_beat_title(raw_beats[current_idx], lang, current_idx + 1)
                    next_sheet = normalize_board_action({
                        "op": "new_sheet",
                        "id": beat_sheet_id,
                        "sheet_id": beat_sheet_id,
                        "title": tr(
                            lang,
                            f"Chặng {current_idx + 1}/{total_beats}: {b_title}",
                            f"Beat {current_idx + 1}/{total_beats}: {b_title}",
                        ),
                    })
                    if next_sheet:
                        blackboard.artifacts["board_state"] = apply_board_actions(cur_board, [next_sheet])
                        yield {
                            "type": "board_action",
                            "agent": "supervisor",
                            "board_action": next_sheet,
                            "board_state": blackboard.artifacts["board_state"],
                        }

            active_meta = self._activate_beat_on_blackboard(blackboard, raw_beats, current_idx, target_section)
            is_last_beat = current_idx >= (total_beats - 1)
            resume_instruction = (
                tr(
                    lang,
                    f"Giảng CHUYÊN SÂU Chặng cuối {current_idx + 1}/{total_beats} ('{active_meta['title']}') của mục '{target_section}' và chốt lại bằng [[LESSON_COMPLETE]].{follow_up_hint}",
                    f"Teach DEEP final Beat {current_idx + 1}/{total_beats} ('{active_meta['title']}') of '{target_section}' and conclude cleanly with [[LESSON_COMPLETE]].{follow_up_hint}",
                )
                if is_last_beat
                else tr(
                    lang,
                    f"Giảng CHUYÊN SÂU Chặng {current_idx + 1}/{total_beats} ('{active_meta['title']}', kiểu '{active_meta['archetype']}') của mục '{target_section}' và kết thúc bằng [[CHECKPOINT:{{...}}]].{follow_up_hint}",
                    f"Teach DEEP Beat {current_idx + 1}/{total_beats} ('{active_meta['title']}', archetype '{active_meta['archetype']}') of '{target_section}' and close with [[CHECKPOINT:{{...}}]].{follow_up_hint}",
                )
            )
            yield from self._execute_professor_beat(
                beat_idx=current_idx,
                instruction=resume_instruction,
                blackboard=blackboard,
                interactive=interactive_checkpoints,
                cancel_event=cancel_event,
                metadata_extra={"depth_mode": "deep", "language": lang},
            )

            if cancel_event is not None and cancel_event.is_set():
                yield from self._emit_interrupted_checkpoint(
                    user_id=user_id,
                    target_file=target_file,
                    target_section=target_section,
                    step_data=step_data,
                    anchor_nodes=anchor_nodes,
                    resume_step_idx=current_idx,
                    total_steps=total_beats,
                    blackboard=blackboard,
                    session_id=str(session.get("session_id") or "") or None,
                    cancel_event=cancel_event,
                )
                return

            blackboard.artifacts["unspoken_tail"] = []
            if interactive_checkpoints and not is_last_beat:
                last_meta = blackboard.artifacts.get("_last_beat_meta") or {}
                yield from self._emit_socratic_checkpoint(
                    user_id=user_id,
                    target_file=target_file,
                    target_section=target_section,
                    step_data=step_data,
                    anchor_nodes=anchor_nodes,
                    next_beat_idx=current_idx + 1,
                    total_beats=total_beats,
                    blackboard=blackboard,
                    checkpoint_directive=last_meta.get("checkpoint"),
                    session_id=str(session.get("session_id") or "") or None,
                )
                return

            yield from self._finalize_learning(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
                step_data=step_data,
                anchor_nodes=anchor_nodes,
                blackboard=blackboard,
            )
            return

        resume_instruction = tr(
            lang,
            f"Giảng tiếp mục '{target_section}' với ví dụ/chứng minh tiếp nối và chốt lại bằng [[LESSON_COMPLETE]] khi học sinh đã vững.{follow_up_hint}",
            f"Continue '{target_section}' with a follow-up derivation or worked example, and close with [[LESSON_COMPLETE]] once mastered.{follow_up_hint}",
        )
        yield from self._execute_professor_beat(
            beat_idx=current_idx,
            instruction=resume_instruction,
            blackboard=blackboard,
            interactive=interactive_checkpoints,
            cancel_event=cancel_event,
            metadata_extra={"depth_mode": depth_mode, "language": lang},
        )

        if cancel_event is not None and cancel_event.is_set():
            yield from self._emit_interrupted_checkpoint(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
                step_data=step_data,
                anchor_nodes=anchor_nodes,
                resume_step_idx=min(current_idx + 1, 3),
                total_steps=max(total_steps, current_idx + 2),
                blackboard=blackboard,
                session_id=str(session.get("session_id") or "") or None,
                cancel_event=cancel_event,
            )
            return

        last_meta = blackboard.artifacts.get("_last_beat_meta") or {}
        blackboard.artifacts["unspoken_tail"] = []
        ckpt_dir = last_meta.get("checkpoint")
        if interactive_checkpoints and ckpt_dir is not None and not last_meta.get("lesson_complete") and current_idx < 4:
            yield from self._emit_socratic_checkpoint(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
                step_data=step_data,
                anchor_nodes=anchor_nodes,
                next_beat_idx=current_idx + 1,
                total_beats=max(total_steps, current_idx + 2),
                blackboard=blackboard,
                checkpoint_directive=ckpt_dir,
                session_id=str(session.get("session_id") or "") or None,
            )
            return

        yield from self._finalize_learning(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            step_data=step_data,
            anchor_nodes=anchor_nodes,
            blackboard=blackboard,
        )

    def _run_auto_gap_scaffold(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        step_data: Dict[str, Any],
        anchor_nodes: list[str],
        paused_concept: str,
        blank_id: str,
        blackboard: BlackboardState,
        current_idx: int,
        total_steps: int,
        pending_blank: Optional[Dict[str, Any]],
        session_id: Optional[str] = None,
        is_timer_trigger: bool = False,
        guiding_hint: str = "",
    ) -> Iterable[Dict[str, Any]]:
        """Auto-diagnose prerequisite gap on 2nd failure or 35s idle and push side bridge or inline scaffold."""
        lang = normalize_lang(getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi")
        yield {
            "type": "status",
            "agent": "professor",
            "message": tr(
                lang,
                "🧭 Thầy đang chẩn đoán lỗ hổng kiến thức trên đồ thị...",
                "🧭 Diagnosing prerequisite knowledge gap on the graph...",
            ),
        }
        gap = self.react_tools.execute(
            "diagnose_gap",
            {"concept": paused_concept},
            {
                "user_id": user_id,
                "target_file": target_file,
                "anchor_nodes": anchor_nodes,
                "skipped_prerequisites": list(blackboard.artifacts.get("skipped_prerequisites") or []),
            },
        )
        root_concept = str(gap.get("root_concept") or paused_concept or target_section).strip()

        if gap.get("has_prerequisite_gap"):
            side_frame = self.push_side_frame(
                blackboard,
                topic=tr(lang, f"Ôn nhanh: {root_concept}", f"Quick Review: {root_concept}"),
                focused_element_id=blank_id,
            )
            bs = blackboard.artifacts.get("board_state")
            if not isinstance(bs, dict):
                bs = apply_board_actions(None, [], default_title=target_section or tr(lang, "Tờ nháp 1", "Sheet 1"))
            if not any(s.get("sheet_id") == side_frame.board_sheet_id for s in (bs.get("sheets") or [])):
                new_side = normalize_board_action({
                    "op": "new_sheet",
                    "id": side_frame.board_sheet_id,
                    "sheet_id": side_frame.board_sheet_id,
                    "sheet_kind": "side",
                    "title": tr(lang, f"Nháp phụ: {root_concept[:26]}", f"Side Pad: {root_concept[:26]}"),
                })
                if new_side:
                    bs = apply_board_actions(bs, [new_side])
                    blackboard.artifacts["board_state"] = bs
                    yield {
                        "type": "board_action",
                        "agent": "remediation",
                        "board_action": new_side,
                        "board_state": bs,
                    }

            bridge_text = tr(
                lang,
                f"🧭 **Nháp phụ tự động — Ôn nhanh `{root_concept}`**: "
                f"Để giải quyết trôi chảy câu hỏi về **{paused_concept}**, em nhớ lại định nghĩa và tính chất cốt lõi của `{root_concept}`, sau đó bấm **Quay lại bài chính** để điền tiếp nhé!",
                f"🧭 **Auto Side Bridge — Quick Review of `{root_concept}`**: "
                f"To solve the question on **{paused_concept}** smoothly, review the core definition and property of `{root_concept}`, then click **Back to main lesson** to continue.",
            )
            prof_agent = self.agents.get("professor")
            llm_svc = getattr(prof_agent, "llm_service", None)
            has_live_llm = bool(llm_svc and (getattr(llm_svc, "chat_llm", None) or getattr(llm_svc, "llm", None)))
            if isinstance(prof_agent, ProfessorAgent) and has_live_llm:
                try:
                    side_task = AgentTask(
                        task_id=f"auto_side_{uuid.uuid4().hex[:6]}",
                        agent_name="professor",
                        instruction=tr(
                            lang,
                            f"Học sinh đang vướng câu kiểm chứng về '{paused_concept}' "
                            f"({'dừng khá lâu' if is_timer_trigger else 'nhập sai 2 lần'}) do hổng kiến thức nền '{root_concept}'. "
                            f"Hãy viết 1-2 dòng công thức/ghi chú cực kỳ ngắn gọn lên sheet '{side_frame.board_sheet_id}' để nhắc lại '{root_concept}' mà KHÔNG giải hộ đáp án cuối.",
                            f"The student is stuck on the checkpoint for '{paused_concept}' "
                            f"({'idle stall' if is_timer_trigger else '2 incorrect attempts'}) due to a prerequisite gap in '{root_concept}'. "
                            f"Write 1-2 crisp refresher formulas/notes on sheet '{side_frame.board_sheet_id}' for '{root_concept}' WITHOUT revealing the final answer.",
                        ),
                        requires_critic=False,
                        metadata={
                            "mode": "side_qa",
                            "language": lang,
                            "target_sheet_id": side_frame.board_sheet_id,
                            "focused_element_id": blank_id,
                        },
                    )
                    res = prof_agent.run(side_task, blackboard)
                    if res.success:
                        side_actions = list((res.message.metadata or {}).get("board_actions") or [])
                        for sa in side_actions:
                            sa_routed = {**sa, "sheet_id": side_frame.board_sheet_id}
                            bs = apply_board_actions(blackboard.artifacts.get("board_state"), [sa_routed])
                            blackboard.artifacts["board_state"] = bs
                            yield {
                                "type": "board_action",
                                "agent": "remediation",
                                "board_action": sa_routed,
                                "board_state": bs,
                            }
                        if res.message.content.strip():
                            bridge_text = res.message.content.strip()
                except Exception:
                    pass
            else:
                bridge_note = normalize_board_action(
                    {
                        "op": "note",
                        "id": f"bridge_{uuid.uuid4().hex[:5]}",
                        "sheet_id": side_frame.board_sheet_id,
                        "tone": "bridge",
                        "title": tr(lang, f"Kiến thức nền: {root_concept}", f"Prerequisite: {root_concept}"),
                        "text": tr(
                            lang,
                            f"Trước khi chốt **{paused_concept}**, kiểm tra nhanh lại vai trò của **{root_concept}**.",
                            f"Before finalizing **{paused_concept}**, quickly review the role of **{root_concept}**.",
                        ),
                    },
                    idx=95,
                )
                if bridge_note:
                    bs = apply_board_actions(blackboard.artifacts.get("board_state"), [bridge_note])
                    blackboard.artifacts["board_state"] = bs
                    yield {
                        "type": "board_action",
                        "agent": "remediation",
                        "board_action": bridge_note,
                        "board_state": bs,
                    }

            side_frame.messages.append({"role": "assistant", "content": bridge_text})
            question = tr(
                lang,
                f"🧭 Thầy tự động mở **Nhánh phụ ôn nền ({root_concept})** để gỡ nút thắt trước khi quay lại bài chính.",
                f"🧭 Opened a **Side Refresher ({root_concept})** to clear this prerequisite before returning to the main lesson.",
            )
            ckpt_ev = self._persist_checkpoint(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
                step_data=step_data,
                anchor_nodes=anchor_nodes,
                status="WAITING_SOCRATIC",
                paused_agent="professor",
                next_agent="professor",
                paused_concept=paused_concept,
                question=question,
                next_step_idx=current_idx,
                total_steps=total_steps,
                blackboard=blackboard,
                pending_blank=pending_blank,
                session_id=session_id,
            )
            yield {
                "type": "chunk",
                "agent": "remediation",
                "content": bridge_text,
                "board_state": blackboard.artifacts.get("board_state"),
            }
            yield ckpt_ev
            return

        # Subcase 2B: Procedural inline scaffolding beneath the blank without spoiling expected answer
        blank_hint = str((pending_blank or {}).get("hint") or "").strip() if isinstance(pending_blank, dict) else ""
        detail_hint = str(guiding_hint or "").strip() or blank_hint
        base_scaffold = tr(
            lang,
            f"Tách nhỏ bước giải cho **{paused_concept}**: đối chiếu lại biểu thức ngay trước ô trống và thay từng đại lượng đã biết.",
            f"Break down **{paused_concept}**: look at the expression right above the blank and match each known quantity.",
        )
        scaffold_text = f"{detail_hint} {base_scaffold}".strip() if detail_hint and detail_hint != base_scaffold else base_scaffold
        scaffold_note = normalize_board_action(
            {
                "op": "note",
                "id": f"scaffold_{blank_id or current_idx}",
                "insert_after": blank_id,
                "tone": "bridge",
                "title": tr(lang, "Bước gợi mở trung gian", "Intermediate Step Hint"),
                "text": scaffold_text,
            },
            idx=96,
        )
        if scaffold_note:
            bs = apply_board_actions(blackboard.artifacts.get("board_state"), [scaffold_note])
            blackboard.artifacts["board_state"] = bs
            yield {
                "type": "board_action",
                "agent": "remediation",
                "board_action": scaffold_note,
                "board_state": bs,
            }
        if self.stream_agent_outputs:
            yield {
                "type": "chunk",
                "agent": "remediation",
                "content": tr(
                    lang,
                    f"Không sao cả — Thầy vừa ghim **Bước gợi mở trung gian** ngay dưới ô trống trên bảng: {scaffold_text} Em thử điền lại nhé (hoặc nhắn thêm một lần nữa nếu muốn Thầy giải thích đáp án luôn).",
                    f"No worries — I've pinned an **Intermediate Step Hint** right beneath the blank on the board: {scaffold_text} Give it a try (or reply 'I don't know' once more if you'd like me to walk through the answer).",
                ),
            }
        ckpt_ev = self._persist_checkpoint(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            step_data=step_data,
            anchor_nodes=anchor_nodes,
            status="WAITING_SOCRATIC",
            paused_agent="professor",
            next_agent="professor",
            paused_concept=paused_concept,
            question=tr(
                lang,
                f"Thầy vừa thêm bước gợi mở trung gian ngay dưới câu hỏi về **{paused_concept}**, em thử điền lại nhé!",
                f"Added an intermediate guiding step right below the **{paused_concept}** prompt — give it another try!",
            ),
            next_step_idx=current_idx,
            total_steps=total_steps,
            blackboard=blackboard,
            pending_blank=pending_blank,
            session_id=session_id,
        )
        yield ckpt_ev

    def trigger_checkpoint_struggle(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        language: str = "",
    ) -> Iterable[Dict[str, Any]]:
        """Auto-diagnose & scaffold when a focused learner stalls >=35s at an unsolved checkpoint."""
        session = self.get_active_session(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
        )
        if not isinstance(session, dict) or not session.get("blackboard_json"):
            return
        blackboard = BlackboardState.model_validate_json(session["blackboard_json"])
        explicit_lang = str(language or "").strip()
        if not explicit_lang:
            db_lang = self._resolve_lang(user_id, "")
            explicit_lang = (
                db_lang
                if db_lang != "vi"
                else (session.get("language") or getattr(blackboard, "language", "") or "vi")
            )
        norm_lang = normalize_lang(explicit_lang)
        blackboard.language = norm_lang
        blackboard.artifacts["language"] = norm_lang
        if len(blackboard.call_stack) > 1 and blackboard.call_stack[-1].frame_type == "side":
            return
        current_idx = int(session.get("current_step_idx", 1) or 1)
        if blackboard.artifacts.get("struggle_scaffolded_step") == current_idx:
            return
        blackboard.artifacts["struggle_scaffolded_step"] = current_idx

        if not isinstance(blackboard.artifacts.get("board_state"), dict) and isinstance(session.get("board_state"), dict):
            blackboard.artifacts["board_state"] = session["board_state"]
        step_data = json.loads(session.get("step_data_json") or "{}")
        anchor_nodes = list(step_data.get("main_entities") or [])
        paused_concept = str(session.get("paused_concept") or (anchor_nodes[0] if anchor_nodes else target_section))
        total_steps = max(2, int(session.get("total_steps", 2) or 2))
        pending_blank = session.get("pending_blank")
        blank_id = str(pending_blank.get("id") or f"blank_step_{current_idx}") if isinstance(pending_blank, dict) else ""

        yield from self._run_auto_gap_scaffold(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            step_data=step_data,
            anchor_nodes=anchor_nodes,
            paused_concept=paused_concept,
            blank_id=blank_id,
            blackboard=blackboard,
            current_idx=current_idx,
            total_steps=total_steps,
            pending_blank=pending_blank if isinstance(pending_blank, dict) else None,
            session_id=str(session.get("session_id") or "") or None,
            is_timer_trigger=True,
        )

    def generate_simulation(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        step_data: Dict[str, Any],
        macro_context: str,
        language: str = "",
    ) -> Dict[str, Any]:
        """Run SimulationAgent on demand for a document section."""
        blackboard = self.build_blackboard(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            step_data=step_data,
            macro_context=macro_context,
            language=language,
        )
        lang = normalize_lang(blackboard.language)
        blackboard.artifacts["visual_figures"] = list(step_data.get("figures") or [])
        task = AgentTask(
            task_id="simulation_on_demand",
            agent_name="simulation",
            instruction=str(
                step_data.get("simulation_focus")
                or "Create an interactive parameter sandbox micro-lab for the current topic."
            ),
            requires_critic=False,
            metadata={"language": lang},
        )
        result = self.agents["simulation"].run(task, blackboard)
        return result.message.metadata.get("simulation", {}) if result.success else {"error": result.error or result.message.content}

    def generate_assessment(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        step_data: Dict[str, Any],
        macro_context: str,
        question_count: int = 5,
        language: str = "",
    ) -> Dict[str, Any]:
        blackboard = self.build_blackboard(
            user_id=user_id,
            target_file=target_file,
            target_section=target_section,
            step_data=step_data,
            macro_context=macro_context,
            language=language,
        )
        lang = normalize_lang(blackboard.language)
        concepts = step_data.get("main_entities", [])
        blackboard.artifacts["target_concepts"] = concepts
        blackboard.artifacts["visual_figures"] = list(step_data.get("figures") or [])
        blackboard.artifacts["page_images"] = list(step_data.get("page_images") or [])
        quiz_agent = self.agents["quiz"]
        if hasattr(quiz_agent, "tools") and isinstance(quiz_agent.tools, dict) and self.asset_store is not None:
            quiz_agent.tools.setdefault("asset_store", self.asset_store)
        task = AgentTask(
            task_id="quiz_generation",
            agent_name="quiz",
            instruction="Generate a diagnostic multiple-choice quiz for the current lesson.",
            requires_critic=False,
            metadata={
                "concepts": concepts,
                "question_count": question_count,
                "language": lang,
                "visual_figures": blackboard.artifacts["visual_figures"],
                "page_images": blackboard.artifacts["page_images"],
            },
        )
        result = quiz_agent.run(task, blackboard)
        return result.message.metadata.get("quiz", {}) if result.success else {"error": result.error or result.message.content}

    def grade_assessment(
        self,
        *,
        quiz: Dict[str, Any],
        answers: Dict[str, int],
        user_id: str = "guest_01",
        pass_threshold: float = 0.75,
        language: str = "",
    ) -> Dict[str, Any]:
        lang = self._resolve_lang(user_id, language)
        blackboard = BlackboardState(user_id=user_id, language=lang)
        blackboard.artifacts["language"] = lang
        blackboard.artifacts["quiz"] = quiz
        task = AgentTask(
            task_id="quiz_grading",
            agent_name="grader",
            instruction="Grade the submitted quiz and produce remediation guidance.",
            requires_critic=False,
            metadata={"quiz": quiz, "answers": answers, "pass_threshold": pass_threshold, "language": lang},
        )
        result = self.agents["grader"].run(task, blackboard)
        return result.message.metadata

    def _run_critic(self, reviewed_agent: str, blackboard: BlackboardState):
        critic_task = AgentTask(
            task_id=f"critic_review_{reviewed_agent}",
            agent_name="critic",
            instruction=f"Review the output from {reviewed_agent}.",
            requires_critic=False,
        )
        critic_result = self.agents["critic"].run(critic_task, blackboard)
        blackboard.agent_messages.append(critic_result.message)
        report = blackboard.critic_reports[-1]
        self.tracer.record(
            "critic_review",
            agent_name="critic",
            task_id=critic_task.task_id,
            message=critic_result.message.content,
            success=report.status == "pass",
            payload=report.model_dump(),
        )
        yield critic_report_to_event(report)
        yield agent_result_to_event(critic_result)

    def _handle_critic_action(
        self,
        *,
        step: PlanStep,
        original_message_idx: int,
        report: Any,
        blackboard: BlackboardState,
        cancel_event: Any = None,
    ):
        """Execute 1-step Critic follow-up: supplement bridge, replace hallucination, or retry failure."""
        if report.status == "pass" or report.action == "none":
            return

        agent = self.agents.get(step.agent_name) or self.agents.get("professor")
        if agent is None:
            return
        lang = normalize_lang(getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi")

        if report.status == "needs_revision" and report.action == "supplement":
            yield {
                "type": "status",
                "message": tr(
                    lang,
                    "ProfessorAgent đang bổ trợ bắc cầu kiến thức nền...",
                    "ProfessorAgent supplementing prerequisite bridge...",
                ),
            }
            supp_task = AgentTask(
                task_id=f"{step.step_id}_supplement",
                agent_name=step.agent_name,
                instruction=report.revised_instruction or "Provide a concise prerequisite bridge supplement.",
                requires_critic=False,
                metadata={
                    **step.metadata,
                    "mode": "supplement",
                    "language": lang,
                    "revised_instruction": report.revised_instruction,
                    "issues": report.issues,
                },
            )
            can_live_stream = (
                isinstance(agent, ProfessorAgent)
                and type(agent).run is ProfessorAgent.run
                and hasattr(agent, "stream_run")
            )
            supp_result = None
            emitted_first_prose = False
            if can_live_stream:
                for sev in agent.stream_run(supp_task, blackboard, cancel_event=cancel_event):
                    ev_type = sev.get("type")
                    if ev_type in {"_professor_result", "_specialist_result"}:
                        supp_result = sev.get("result")
                    elif ev_type == "token_delta":
                        if self.stream_agent_outputs:
                            delta_txt = str(sev.get("content") or "")
                            if delta_txt:
                                if not emitted_first_prose:
                                    emitted_first_prose = True
                                    if not delta_txt.startswith("\n"):
                                        sev = {**sev, "content": f"\n\n{delta_txt}"}
                                yield sev
                    elif ev_type == "board_action":
                        b_act = sev.get("board_action") or {}
                        if isinstance(b_act, dict) and b_act.get("op") == "new_sheet":
                            continue
                        yield sev
                    elif ev_type == "ui_action":
                        raw_ui = sev.get("ui_action") if isinstance(sev.get("ui_action"), dict) else sev
                        norm_ui = normalize_ui_action(
                            raw_ui,
                            workspace_telemetry=blackboard.artifacts.get("workspace_telemetry"),
                            board_context=blackboard.artifacts.get("board_state"),
                            active_session=blackboard.artifacts.get("active_session"),
                        )
                        if norm_ui is not None:
                            yield {"type": "ui_action", "agent": "professor", **norm_ui}
                    elif ev_type in {"board_narration_delta", "stage_directive", "visual_action"}:
                        yield sev

            if supp_result is None:
                supp_result = agent.run(supp_task, blackboard)
                if not can_live_stream and supp_result.success:
                    non_stream_actions = list((supp_result.message.metadata or {}).get("board_actions") or [])
                    if non_stream_actions:
                        cur_board_state = blackboard.artifacts.get("board_state")
                        for act in non_stream_actions:
                            if isinstance(act, dict) and act.get("op") == "new_sheet":
                                continue
                            yield {
                                "type": "board_action",
                                "agent": step.agent_name,
                                "board_action": act,
                                "board_state": cur_board_state,
                            }
                    non_stream_ui = list((supp_result.message.metadata or {}).get("ui_actions") or [])
                    for ua in non_stream_ui:
                        norm_ui = normalize_ui_action(
                            ua,
                            workspace_telemetry=blackboard.artifacts.get("workspace_telemetry"),
                            board_context=blackboard.artifacts.get("board_state"),
                            active_session=blackboard.artifacts.get("active_session"),
                        )
                        if norm_ui is not None:
                            yield {"type": "ui_action", "agent": "professor", **norm_ui}

            CriticAgent._repair_board_state_in_place(blackboard)
            supp_result.message.metadata.setdefault("mode", "supplement")
            blackboard.agent_messages.append(supp_result.message)
            supp_text = str(supp_result.message.content or "").strip()
            if supp_result.success and supp_text:
                main_frame = self._ensure_main_frame(blackboard)
                if main_frame.messages and main_frame.messages[-1].get("role") == "assistant":
                    prev_content = str(main_frame.messages[-1].get("content") or "").rstrip()
                    main_frame.messages[-1] = {
                        **main_frame.messages[-1],
                        "content": f"{prev_content}\n\n{supp_text}" if prev_content else supp_text,
                    }
                else:
                    main_frame.messages.append({"role": "assistant", "content": supp_text})
                self.compact_frame_if_needed(main_frame, blackboard)

            self.tracer.record(
                "critic_supplement",
                agent_name=step.agent_name,
                task_id=supp_task.task_id,
                message=supp_result.message.content[:200],
                success=supp_result.success,
            )
            supp_meta = supp_result.message.metadata or {}
            supp_board_actions = [
                a for a in (supp_meta.get("board_actions") or [])
                if isinstance(a, dict) and a.get("op") != "new_sheet"
            ]
            if self.stream_agent_outputs and supp_result.success:
                raw_supp_content = str(supp_result.message.content or "")
                chunk_content = (
                    raw_supp_content
                    if can_live_stream or not raw_supp_content or raw_supp_content.startswith("\n")
                    else f"\n\n{raw_supp_content}"
                )
                chunk_ev: Dict[str, Any] = {
                    "type": "chunk",
                    "agent": step.agent_name,
                    "content": chunk_content,
                }
                if can_live_stream:
                    chunk_ev["already_streamed"] = True
                if supp_board_actions:
                    chunk_ev["board_actions"] = supp_board_actions
                if blackboard.artifacts.get("board_state"):
                    chunk_ev["board_state"] = blackboard.artifacts["board_state"]
                yield chunk_ev
            if not supp_board_actions and supp_result.success and supp_text:
                bridge_act = normalize_board_action(
                    {
                        "op": "note",
                        "id": f"bridge_{step.step_id}",
                        "tone": "bridge",
                        "title": tr(lang, "Bổ trợ & Bắc cầu (Critic)", "Bridge Supplement (Critic)"),
                        "text": supp_text[:320],
                    },
                    idx=88,
                )
                if bridge_act:
                    updated_board = apply_board_actions(blackboard.artifacts.get("board_state"), [bridge_act])
                    blackboard.artifacts["board_state"] = updated_board
                    yield {
                        "type": "board_action",
                        "agent": "critic",
                        "board_action": bridge_act,
                        "board_state": updated_board,
                    }
            yield agent_result_to_event(supp_result)

        elif report.status == "needs_revision" and report.action == "replace":
            yield {
                "type": "status",
                "message": tr(
                    lang,
                    "ProfessorAgent đang đính chính nội dung chuẩn xác...",
                    "ProfessorAgent issuing accuracy correction...",
                ),
            }
            rep_task = AgentTask(
                task_id=f"{step.step_id}_replace",
                agent_name=step.agent_name,
                instruction=report.revised_instruction or step.instruction,
                requires_critic=False,
                metadata={
                    **step.metadata,
                    "mode": "replace",
                    "language": lang,
                    "revised_instruction": report.revised_instruction,
                    "issues": report.issues,
                },
            )
            rep_result = agent.run(rep_task, blackboard)
            if rep_result.success and 0 <= original_message_idx < len(blackboard.agent_messages):
                blackboard.agent_messages[original_message_idx] = rep_result.message
            else:
                blackboard.agent_messages.append(rep_result.message)
            self.tracer.record(
                "critic_replace",
                agent_name=step.agent_name,
                task_id=rep_task.task_id,
                message="Replaced output after critic feedback.",
                success=rep_result.success,
            )
            if self.stream_agent_outputs and rep_result.success:
                yield {"type": "chunk", "content": rep_result.message.content}
            if rep_result.success:
                for ua in ((rep_result.message.metadata or {}).get("ui_actions") or []):
                    norm_ui = normalize_ui_action(
                        ua,
                        workspace_telemetry=blackboard.artifacts.get("workspace_telemetry"),
                        board_context=blackboard.artifacts.get("board_state"),
                        active_session=blackboard.artifacts.get("active_session"),
                    )
                    if norm_ui is not None:
                        yield {"type": "ui_action", "agent": "professor", **norm_ui}
            if rep_result.success and rep_result.message.content.strip():
                fix_note_act = normalize_board_action(
                    {
                        "op": "note",
                        "id": f"fix_{step.step_id}",
                        "tone": "warning",
                        "title": tr(lang, "Đính chính chuẩn xác", "Accuracy Note"),
                        "text": rep_result.message.content.strip()[:360],
                    },
                    idx=89,
                )
                if fix_note_act:
                    updated_board = apply_board_actions(blackboard.artifacts.get("board_state"), [fix_note_act])
                    blackboard.artifacts["board_state"] = updated_board
                    yield {
                        "type": "board_action",
                        "agent": "critic",
                        "board_action": fix_note_act,
                        "board_state": updated_board,
                    }
            yield agent_result_to_event(rep_result)

        elif report.status == "fail" and report.action == "retry":
            yield {
                "type": "status",
                "message": tr(lang, "Đang thử giảng lại nhịp vừa rồi...", "Retrying the previous beat..."),
            }
            retry_task = AgentTask(
                task_id=f"{step.step_id}_retry",
                agent_name=step.agent_name,
                instruction=step.instruction,
                requires_critic=False,
                metadata={**step.metadata, "mode": "retry", "language": lang},
            )
            retry_result = agent.run(retry_task, blackboard)
            if retry_result.success and 0 <= original_message_idx < len(blackboard.agent_messages):
                blackboard.agent_messages[original_message_idx] = retry_result.message
            self.tracer.record(
                "critic_retry",
                agent_name=step.agent_name,
                task_id=retry_task.task_id,
                message="Retried failed beat.",
                success=retry_result.success,
            )
            if self.stream_agent_outputs and retry_result.success:
                yield {"type": "chunk", "content": retry_result.message.content}
            if retry_result.success:
                for ua in ((retry_result.message.metadata or {}).get("ui_actions") or []):
                    norm_ui = normalize_ui_action(
                        ua,
                        workspace_telemetry=blackboard.artifacts.get("workspace_telemetry"),
                        board_context=blackboard.artifacts.get("board_state"),
                        active_session=blackboard.artifacts.get("active_session"),
                    )
                    if norm_ui is not None:
                        yield {"type": "ui_action", "agent": "professor", **norm_ui}
            yield agent_result_to_event(retry_result)
