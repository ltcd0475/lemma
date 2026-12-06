import copy
import json
import re
import time
import uuid
from typing import Any, Dict, Iterable, List, Optional

from core.evidence_guard import persist_verified_misconception, verify_literal_evidence
from core.i18n import normalize_lang, resolve_qa_response_lang, tr, tutor_language_rule
from application.discipline_profiler import format_discipline_pedagogy_block
from application.syllabus_merger import CourseSyllabusBuilder
from runtime.protocols import (
    StreamingBeatExtractor,
    apply_board_actions,
    build_project_studio_context,
    clean_think_tags,
    coerce_text_content,
    extract_professor_directives,
    format_project_context_for_prompt,
    has_course_nav_intent,
    has_cross_course_intent,
    has_cross_doc_intent,
    has_exercise_intent,
    has_remediation_intent,
    has_whole_doc_intent,
    has_workspace_wide_intent,
    normalize_board_action,
    parse_json_list,
    parse_json_object,
    scope_telemetry_for_course as _scope_telemetry_for_course,
    strip_markdown_fences,
    summarize_board_state_for_prompt,
    visual_action_to_board_action,
)


from runtime.react_tools import (
    ReActToolExecutor,
    check_math_equivalence,
)
from runtime.telemetry_observer import summarize_telemetry_for_prompt
from runtime.ui_action_bus import normalize_ui_action


def _parse_concept_list(raw: Any) -> List[str]:
    """Normalize either a list or comma-separated/JSON-array string of concept names."""
    if not raw:
        return []
    if isinstance(raw, (list, tuple, set)):
        items: Iterable[Any] = raw
    else:
        raw_str = str(raw).strip()
        if raw_str.startswith("["):
            try:
                parsed = json.loads(raw_str)
                items = parsed if isinstance(parsed, list) else raw_str.split(",")
            except Exception:
                items = raw_str.split(",")
        else:
            items = raw_str.split(",")
    result: List[str] = []
    seen = set()
    for item in items:
        if item is None:
            continue
        clean = str(item).strip()
        if clean and clean not in seen:
            seen.add(clean)
            result.append(clean)
    return result


class SupportAgent:
    _MAX_REACT_STEPS = 3

    def __init__(
        self,
        llm: Any,
        stream_llm: Any = None,
        tool_executor: Optional[ReActToolExecutor] = None,
    ):
        """Handle out-of-band user queries during LOCAL_QA or GLOBAL_QA (sync & streaming)."""
        self.llm = llm
        self.stream_llm = stream_llm or llm
        self.tool_executor = tool_executor

    @staticmethod
    def _find_target_blank(
        board_context: Optional[Dict[str, Any]],
        focused_element_id: str = "",
        wants_new_exercise: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Locate the active `fill_blank` card being answered/graded on the right chalkboard."""
        if not isinstance(board_context, dict):
            return None
        sheets = board_context.get("sheets")
        if not isinstance(sheets, list) or not sheets:
            return None
        active_sid = board_context.get("active_sheet_id")
        active_sheet = next((s for s in sheets if isinstance(s, dict) and s.get("sheet_id") == active_sid), None)
        if active_sheet is None:
            active_sheet = next((s for s in sheets if isinstance(s, dict)), None)
        if not isinstance(active_sheet, dict):
            return None
        items = [it for it in (active_sheet.get("items") or []) if isinstance(it, dict)]
        if focused_element_id:
            focused = next(
                (it for it in items if it.get("id") == focused_element_id and it.get("op") == "fill_blank"),
                None,
            )
            if focused is not None:
                return focused
        if wants_new_exercise:
            return None
        return next(
            (it for it in reversed(items) if it.get("op") == "fill_blank" and not it.get("filled_correct")),
            None,
        )

    @staticmethod
    def _build_exercise_safety_net(prompt_md: str) -> Optional[Dict[str, Any]]:
        """Synthesize an interactive board `fill_blank` card when an exercise request had prose only."""
        text = str(prompt_md or "").strip()
        if not text:
            return None
        return normalize_board_action(
            {
                "op": "fill_blank",
                "id": f"ex_{int(time.time() * 1000) % 100000}",
                "title": "Bài tập thực hành trên bảng",
                "markdown": text,
                "blank_placeholder": "Nhập đáp án hoặc lời giải ngắn của em...",
                "hint": "Điền kết quả trực tiếp tại đây hoặc trao đổi thêm với Thầy ở cột chat bên trái.",
            },
            idx=1,
        )

    @staticmethod
    def _active_sheet_item_count(board_context: Optional[Dict[str, Any]]) -> int:
        if not isinstance(board_context, dict) or not isinstance(board_context.get("sheets"), list):
            return 0
        active_sid = board_context.get("active_sheet_id")
        sheet = next(
            (s for s in board_context["sheets"] if isinstance(s, dict) and s.get("sheet_id") == active_sid),
            board_context["sheets"][0] if board_context["sheets"] else None,
        )
        return len(sheet.get("items") or []) if isinstance(sheet, dict) else 0

    @staticmethod
    def _find_student_sheet_items(
        board_context: Optional[Dict[str, Any]],
    ) -> tuple[str, List[Dict[str, Any]]]:
        """Return ``(student_sheet_id, items)`` when the learner is viewing a populated student scratch sheet."""
        if not isinstance(board_context, dict) or not isinstance(board_context.get("sheets"), list):
            return "", []
        active_sid = board_context.get("active_sheet_id")
        active_sheet = next(
            (s for s in board_context["sheets"] if isinstance(s, dict) and s.get("sheet_id") == active_sid),
            None,
        )
        if not isinstance(active_sheet, dict):
            return "", []
        sid = str(active_sheet.get("sheet_id") or "")
        skind = str(active_sheet.get("sheet_kind") or "")
        if skind != "student" and not sid.startswith("stu_sheet_"):
            return "", []
        items = [it for it in (active_sheet.get("items") or []) if isinstance(it, dict)]
        return (sid, items) if items else ("", [])

    @staticmethod
    def _is_student_scratch_review(query: str, focused_element_id: str = "") -> bool:
        if focused_element_id.startswith("stu_"):
            return True
        low_q = str(query or "").lower()
        return any(
            kw in low_q
            for kw in ("nháp", "chấm nháp", "kiểm tra", "xem giúp", "sửa giúp", "đúng chưa", "sai chỗ nào")
        )

    @staticmethod
    def _build_student_scratch_rule(
        student_sheet_id: str,
        student_items: List[Dict[str, Any]],
        lang: str = "vi",
    ) -> str:
        item_lines = [
            f"- {it.get('id')}: {it.get('latex') or it.get('text') or it.get('markdown') or ''}"
            for it in student_items[-10:]
        ]
        ok_lbl = tr(lang, "Đúng", "Valid")
        reason_ph = tr(lang, "<ngắn gọn lỗi gì>", "<brief error reason>")
        narr_ph = tr(lang, "<giải thích lỗi và cách sửa>", "<explain the mistake and how to fix>")
        lang_desc = "English" if normalize_lang(lang) == "en" else "Vietnamese"
        return (
            "\n- [STUDENT SCRATCHPAD RED/GREEN CHALK GRADING MODE]: The student submitted personal scratch work "
            f'on sheet_id="{student_sheet_id}":\n'
            + "\n".join(item_lines)
            + "\nGrade EVERY student step using Red/Green Chalk directly on their sheet:\n"
            f'  * For each correct student step `<stu_id>`, emit [[BOARD:{{"op":"emphasize","sheet_id":"{student_sheet_id}","target_id":"<stu_id>","color":"emerald","label":"{ok_lbl}"}}]].\n'
            f'  * For each incorrect/incomplete step `<stu_id>`, emit [[BOARD:{{"op":"strike_out","sheet_id":"{student_sheet_id}","target_id":"<stu_id>","reason":"{reason_ph}"}}]] '
            f'AND emit the corrected `write_eq` or `note` directly beneath it with `"insert_after":"<stu_id>","sheet_id":"{student_sheet_id}","narration":"{narr_ph}"`.\n'
            f"  * Keep LEFT chat concise (2-3 encouraging {lang_desc} coaching sentences referencing those steps)."
        )

    @staticmethod
    def _build_qa_human_prompt(
        *,
        query: str,
        semantic_memory: list,
        recent_history: list,
        graph_context: list = None,
        macro_context: str = "",
        micro_context: str = "",
        raw_details: list = None,
        figure_id: str = "",
        widget_state: Optional[Dict[str, Any]] = None,
        visual_figures: Optional[List[Dict[str, Any]]] = None,
        board_context: Optional[Dict[str, Any]] = None,
        focused_element_id: str = "",
        workspace_telemetry: Optional[Dict[str, Any]] = None,
        project_context: Optional[Dict[str, Any]] = None,
    ) -> str:
        safe_macro = (macro_context[:3000] + "...[truncated]") if macro_context and len(macro_context) > 3000 else (macro_context or "EMPTY")
        safe_micro = (micro_context[:1000] + "...[truncated]") if micro_context and len(micro_context) > 1000 else (micro_context or "EMPTY")
        safe_semantic = json.dumps(semantic_memory[:5], ensure_ascii=False) if semantic_memory else "EMPTY"
        safe_recent = json.dumps(recent_history[:5], ensure_ascii=False) if recent_history else "EMPTY"
        safe_graph = json.dumps(graph_context[:5], ensure_ascii=False) if graph_context else "EMPTY"
        safe_raw = json.dumps(raw_details[:3], ensure_ascii=False) if raw_details else "NONE"
        safe_widget = json.dumps(widget_state, ensure_ascii=False) if widget_state else ""
        safe_board = summarize_board_state_for_prompt(board_context) if board_context else ""
        safe_telemetry = summarize_telemetry_for_prompt(workspace_telemetry)
        safe_project = format_project_context_for_prompt(project_context)
        safe_figures = (
            json.dumps(
                [
                    {
                        "figure_id": f.get("figure_id"),
                        "title": f.get("title"),
                        "caption": f.get("caption", ""),
                        "hotspots": f.get("hotspots", []),
                    }
                    for f in (visual_figures or [])[:3]
                    if isinstance(f, dict)
                ],
                ensure_ascii=False,
            )
            if visual_figures
            else ""
        )

        extra_sections = ""
        if safe_board:
            extra_sections += f"\n\n[CURRENT BOARD STATE (focused_element={focused_element_id or 'none'})]:\n{safe_board}"
        if safe_figures:
            extra_sections += f"\n\n[ACTIVE VISUAL FIGURES (active={figure_id or 'auto'})]:\n{safe_figures}"
        if safe_widget:
            extra_sections += f"\n\n[LIVE SIMULATION WIDGET STATE]:\n{safe_widget}"
        if safe_telemetry:
            extra_sections += f"\n\n[LIVE WORKSPACE TELEMETRY]:\n{safe_telemetry}"
        if safe_project:
            extra_sections += f"\n\n{safe_project}"

        return f"""
        [SEMANTIC MEMORY (Qdrant)]:
        {safe_semantic}

        [RECENT HISTORY (Neo4j)]:
        {safe_recent}

        [RAW DETAILS FETCHED]:
        {safe_raw}

        [GRAPH CONTEXT]:
        {safe_graph}

        [MICRO CONTEXT (Targeted Answer)]:
        {safe_micro}

        [MACRO TEXT CONTEXT (Broad Background)]:
        {safe_macro}{extra_sections}

        [STUDENT QUESTION]:
        {query}
        """

    def stream_answer(
        self,
        *,
        query: str,
        semantic_memory: list,
        recent_history: list,
        graph_context: list = None,
        macro_context: str = "",
        micro_context: str = "",
        annotated_image_b64: str = "",
        figure_id: str = "",
        widget_state: Optional[Dict[str, Any]] = None,
        visual_figures: Optional[List[Dict[str, Any]]] = None,
        board_context: Optional[Dict[str, Any]] = None,
        focused_element_id: str = "",
        cancel_event: Any = None,
        allow_escalate: bool = False,
        current_scope_tier: str = "section",
        is_course_trunk: bool = False,
        target_file: str = "",
        target_section: str = "",
        user_id: str = "guest_01",
        language: str = "vi",
        workspace_telemetry: Optional[Dict[str, Any]] = None,
        discipline_profile: Optional[Dict[str, Any]] = None,
        course_id: str = "",
        project_context: Optional[Dict[str, Any]] = None,
    ) -> Iterable[Dict[str, Any]]:
        """Stream Q&A prose token-by-token while extracting [[TOOL_CALL:{...}]], [[BOARD:{...}]], [[VISUAL:{...}]], and [[VERIFIED:{...}]]."""
        ui_lang = normalize_lang(language)
        eff_lang = resolve_qa_response_lang(query, ui_lang)
        lang_rule = tutor_language_rule(ui_lang, allow_query_override=True, effective_lang=eff_lang)
        eff_cid = str(
            course_id
            or (target_file[len("course::"):] if str(target_file or "").startswith("course::") else "")
            or ""
        ).strip()
        if isinstance(workspace_telemetry, dict) and workspace_telemetry:
            workspace_telemetry = _scope_telemetry_for_course(workspace_telemetry, eff_cid)
        wt_cid = str(workspace_telemetry.get("course_id") or "").strip() if isinstance(workspace_telemetry, dict) else ""
        eff_disc_prof = discipline_profile or (
            {"category": str(workspace_telemetry["discipline_category"]).strip().lower()}
            if isinstance(workspace_telemetry, dict)
            and workspace_telemetry.get("discipline_category")
            and (not wt_cid or not eff_cid or wt_cid == eff_cid)
            else None
        )
        eff_proj_ctx = project_context if isinstance(project_context, dict) else None
        if eff_proj_ctx and eff_cid:
            pc_cid = str(eff_proj_ctx.get("course_id") or "").strip()
            if pc_cid and pc_cid != eff_cid:
                eff_proj_ctx = None
        if eff_proj_ctx is None and isinstance(workspace_telemetry, dict):
            eff_proj_ctx = build_project_studio_context(
                None,
                user_id=user_id,
                course_id=eff_cid,
                target_file=target_file,
                target_section=target_section,
                workspace_telemetry=workspace_telemetry,
            )
        pedagogy_block = (
            format_discipline_pedagogy_block(eff_disc_prof, lang=eff_lang)
            if not is_course_trunk
            else ""
        )
        project_pedagogy_rule = (
            "\n- [PROJECT STUDIO PEDAGOGY & ANTI-GHOSTWRITING RULE]: Connect chapter theory directly to the active Project Studio milestone, "
            "proactively teach missing/due concepts and :HAS_MISCONCEPTION gaps listed in [PROJECT STUDIO CONTEXT], "
            "and NEVER write, edit, or overwrite the learner's deliverable draft_content or force status='completed' outside rubric evaluation."
            if eff_proj_ctx
            else ""
        )

        if is_course_trunk:
            board_context = None
            focused_element_id = ""
        wants_exercise = False if is_course_trunk else has_exercise_intent(query)
        student_sheet_id, student_items = self._find_student_sheet_items(board_context)
        is_scratch_review = bool(student_sheet_id) and self._is_student_scratch_review(query, focused_element_id)
        target_blank = (
            None
            if is_course_trunk
            else self._find_target_blank(
                board_context,
                focused_element_id=focused_element_id,
                wants_new_exercise=wants_exercise,
            )
        )
        next_scope = "all_docs" if current_scope_tier == "document" else "file"
        escalate_rule = (
            '\n- [AUTO-SCOPE ESCALATION]: [MACRO TEXT CONTEXT] covers ONLY the active scope '
            f'("{current_scope_tier}"). If the student asks about another chapter/section, '
            "whole-document synthesis, or concepts missing from [MACRO TEXT CONTEXT]/[CURRENT BOARD STATE], "
            f'DO NOT answer from memory — emit ONLY [[ESCALATE_GLOBAL:{{"query":"<concise keywords>","scope":"{next_scope}"}}]] '
            "as your VERY FIRST token and stop immediately."
            if allow_escalate
            else ""
        )
        trunk_lang_word = "English" if eff_lang == "en" else "Vietnamese"
        course_trunk_rule = (
            f"\n- [COURSE TRUNK MODE — {tr(eff_lang, 'MẠCH CHÍNH TOÀN MÔN', 'COURSE TRUNK OVERVIEW')} (FRAME 0)]:\n"
            f"  * The learner is currently chatting on the high-level Course Trunk (`{tr(eff_lang, 'Mạch chính', 'Course Trunk')}`), NOT inside any section's Chalkboard Pop.\n"
            "  * NEVER start teaching a section lecture here, NEVER emit `[[BOARD:...]]` actions, and NEVER mention `#blank_step_...`, `sheet_...`, or ask the learner to fill blanks on the board.\n"
            f"  * If the learner sends a greeting (e.g., 'hello', 'chào thầy') or general check-in: reply warmly and ultra-concisely (2-3 short {trunk_lang_word} sentences), briefly note any completed sections or parked Pop from [MACRO TEXT CONTEXT], and invite them either to ask a cross-chapter question right here or reopen the Section Pop to continue studying.\n"
            f"  * If the learner asks a cross-chapter / whole-course conceptual question: synthesize a clear, insightful {trunk_lang_word} answer connecting the relevant sections."
            if is_course_trunk
            else ""
        )
        exercise_rule = ""
        if is_scratch_review:
            exercise_rule = self._build_student_scratch_rule(student_sheet_id, student_items, lang=eff_lang)
        elif wants_exercise:
            open_sheet_hint = (
                f'First emit [[BOARD:{{"op":"new_sheet","title":"{tr(eff_lang, "Bài tập thực hành", "Practice Sheet")}"}}]] before the exercise card. '
                if self._active_sheet_item_count(board_context) >= 3
                else ""
            )
            exercise_rule = (
                "\n- [MANDATORY BOARD EXERCISE MODE]: The student asked for an exercise/practice problem. "
                + open_sheet_hint
                + 'You MUST put the exercise onto the RIGHT Chalkboard via inline '
                f'[[BOARD:{{"op":"fill_blank","id":"ex_1","title":"{tr(eff_lang, "Bài tập áp dụng", "Applied Exercise")}","markdown":"<Problem + KaTeX data>","prompt_latex":"<Expression to fill = [?]>","expected":"<short answer>","choices":["<A>","<B>","<C>"],"hint":"<1-sentence hint>"}}]]. '
                "Do NOT write the full exercise or answer in LEFT chat — keep LEFT chat to 1-2 short welcoming sentences inviting the learner to solve right on the board or reply in chat."
            )
        elif target_blank is not None:
            blank_id = str(target_blank.get("id") or "ex_1")
            expected_val = str(target_blank.get("expected") or "")
            exercise_rule = (
                f'\n- [BOARD EXERCISE GRADING MODE]: The student is answering interactive board exercise `#{blank_id}` '
                f'(expected="{expected_val}"). Grade their reasoning clearly in {trunk_lang_word}:\n'
                f'  * If correct (including mathematically equivalent forms), emit [[BOARD:{{"op":"emphasize","target_id":"{blank_id}","color":"emerald","label":"<student_answer>"}}]] '
                f'AND emit 1-3 step-by-step derivation lines (`write_eq`/`transform_eq`) with `"insert_after":"{blank_id}"` and `"narration":"..."` explaining each line on the board.\n'
                f'  * If wrong or incomplete, emit [[BOARD:{{"op":"strike_out","target_id":"{blank_id}","reason":"<brief mistake>"}}]] '
                f'AND a guiding `note` or intermediate step with `"insert_after":"{blank_id}"` so they can retry on the board (or show full solution if they asked for a hint/solution).'
            )

        narr_ph = tr(eff_lang, "1-2 câu giải thích ngay dưới dòng công thức", "1-2 concise sentences explaining this line")
        board_cue = tr(eff_lang, "Em xem Bước trên bảng nhé...", "Take a look at the Step on the board...")
        board_rule_line = (
            ""
            if is_course_trunk
            else (
                "- Whenever writing an equation, plot, diagram, citation excerpt, simulation, table row, or note onto the RIGHT Chalkboard, "
                'emit inline [[BOARD:{"op":"write_eq"|"transform_eq"|"plot_math"|"diagram_flow"|"pin_excerpt"|"pin_simulation"|"fill_blank"|"note"|"emphasize"|"strike_out"|"add_node"|"connect"|"trace_step","id":"...",'
                f'"latex":"...","narration":"{narr_ph}","text":"..."}}]]'
                + (
                    f' (prefer "insert_after":"{focused_element_id}")' if focused_element_id else ""
                )
                + f" and point the learner to it in LEFT chat (e.g., '{board_cue}').\n"
            )
        )
        react_tool_rule = (
            "\n- [STREAMING REACT TOOL PROTOCOL — MAX 3 STEPS]: When checking student math, eigenvalues, determinants, derivatives, or verifying an algebraic/numeric answer, "
            'emit inline [[TOOL_CALL:{"tool":"verify_math","args":{"expr":"..."}|"args":{"lhs":"...","rhs":"..."}}]] '
            '(or {"tool":"diagnose_gap","args":{"concept":"..."}}) and STOP immediately so [TOOL OBSERVATION] returns BEFORE you emit [[BOARD:...]].'
            if not is_course_trunk and self.tool_executor is not None
            else ""
        )
        mentor_persona = (
            "You are an Expert Academic Socratic Mentor sharing a split-screen classroom."
            if eff_lang == "en"
            else "You are an Expert Vietnamese Socratic Academic Mentor sharing a split-screen classroom."
        )
        system_prompt = (
            f"{mentor_persona}\n"
            "LEFT chat is your spoken dialogue; RIGHT Chalkboard holds equations, diagrams, and interactive exercises.\n"
            + lang_rule
            + "Answer clearly, concisely, and pedagogically in Markdown + KaTeX math ($...$ / $$...$$) grounded in context.\n"
            "- Never wrap the full reply in triple backticks or JSON.\n"
            "- Never expose raw internal element/sheet IDs like `#blank_step_1` or `sheet_side_...` in spoken text.\n"
            + board_rule_line
            + "- If pointing inside a diagram helps, optionally emit "
            '[[VISUAL:{"action":"spotlight"|"draw_arrow","figure_id":"<figure_id>","box_2d":[ymin,xmin,ymax,xmax],"label":"..."}]].\n'
            "- ONLY if the learner clearly proves mastery of an unlearned concept from [GRAPH CONTEXT]/[MICRO CONTEXT], "
            'emit [[VERIFIED:{"concepts":["Exact Concept Name"]}]] at the very end.'
            "\n- [UI ACTION BUS PROTOCOL]: To control Lemma's workspace UI (tabs: scratchpad|simulation|graph|quiz|project, PDF/reader navigation & highlight, graph node focus, quiz/FSRS/simulation, depth/theme/language, course discipline/project, or Stage 3 Project Studio), "
            'emit inline [[UI_ACTION:{"op":"<op>","params":{...},"label":"<short label>","reason":"<why>"}]]. '
            "Course & Project Studio Tier-1 auto-undo ops (execute immediately with 1-tap UIActionUndoBar rollback): "
            'switch_omni_tab ({"tab":"scratchpad"|"simulation"|"graph"|"quiz"|"project"}), select_section, open_reader, '
            'set_depth_mode ({"depth_mode":"deep"|"express","course_id"?:...}), '
            'set_course_discipline ({"category":"stem_theoretical"|"computer_science"|"engineering_applied"|"natural_sciences"|"medicine_biology"|"economics_finance"|"social_sciences"|"humanities_law"|"general"|null,"course_id"?:...}), '
            'set_course_project ({"enabled":true|false,"selection_mode"?:"suggested"|"custom"|"none","suggestion_id"?:...,"custom_title"?:...,"custom_summary"?:...,"course_id"?:...} — NEVER emit enabled=true with selection_mode="none"), '
            'focus_project_milestone ({"milestone_id":"...","switch_tab"?:true}), '
            'pin_project_building_block ({"milestone_id"?:...,"kind":"formula"|"diagram"|"excerpt"|"note"|"figure","title":"...","content":"...","latex"?:...,"section_ref"?:...,"page_number"?:...,"source_file"?:...}), '
            'highlight_project_criterion ({"milestone_id":"...","criterion_index"?:0,"criterion_text"?:...,"socratic_question":"..."}). '
            "[ANTI-GHOSTWRITING RULE]: NEVER write, edit, or overwrite the learner's deliverable draft_content and NEVER force or claim status='completed' outside 2-stage rubric evaluation. "
            "Safe navigation/view ops auto-execute with 1-tap Undo; destructive/overwrite ops ALWAYS require learner confirmation."
            + pedagogy_block
            + project_pedagogy_rule
            + course_trunk_rule
            + exercise_rule
            + react_tool_rule
            + escalate_rule
        )
        human_prompt = self._build_qa_human_prompt(
            query=query,
            semantic_memory=semantic_memory,
            recent_history=recent_history,
            graph_context=graph_context,
            macro_context=macro_context,
            micro_context=micro_context,
            figure_id=figure_id,
            widget_state=widget_state,
            visual_figures=visual_figures,
            board_context=board_context,
            focused_element_id=focused_element_id,
            workspace_telemetry=workspace_telemetry,
            project_context=eff_proj_ctx,
        )

        clean_img = str(annotated_image_b64 or "").strip()
        if clean_img:
            img_url = clean_img if clean_img.startswith("data:image/") else f"data:image/png;base64,{clean_img}"
            conv_messages: List[Any] = [
                ("system", system_prompt),
                (
                    "human",
                    [
                        {"type": "text", "text": human_prompt},
                        {"type": "image_url", "image_url": {"url": img_url}},
                    ],
                ),
            ]
        else:
            conv_messages = [("system", system_prompt), ("human", human_prompt)]

        def _delta_stream(turn_messages: List[Any], is_first_step: bool) -> Iterable[str]:
            model = self.stream_llm
            if callable(getattr(model, "stream", None)):
                emitted = False
                try:
                    for chunk in model.stream(list(turn_messages)):
                        if cancel_event is not None and cancel_event.is_set():
                            break
                        text_piece = coerce_text_content(chunk)
                        if text_piece:
                            emitted = True
                            yield text_piece
                    return
                except Exception:
                    if emitted:
                        return
                    if clean_img and is_first_step and len(turn_messages) == 2 and isinstance(turn_messages[1][1], list):
                        turn_messages[1] = ("human", human_prompt)
                        try:
                            for chunk in model.stream(list(turn_messages)):
                                if cancel_event is not None and cancel_event.is_set():
                                    break
                                text_piece = coerce_text_content(chunk)
                                if text_piece:
                                    yield text_piece
                            return
                        except Exception:
                            pass
            if clean_img and is_first_step and len(turn_messages) == 2 and isinstance(turn_messages[1][1], list):
                try:
                    resp = model.invoke(list(turn_messages))
                except Exception:
                    turn_messages[1] = ("human", human_prompt)
                    resp = model.invoke(list(turn_messages))
            else:
                resp = model.invoke(list(turn_messages))
            full = clean_think_tags(coerce_text_content(resp))
            if full:
                yield full

        raw_parts: List[str] = []
        board_actions: List[Dict[str, Any]] = []
        visual_actions: List[Dict[str, Any]] = []
        ui_actions: List[Dict[str, Any]] = []
        pending_ui_actions: List[Dict[str, Any]] = []
        verified_concepts: List[str] = []
        emitted_prose_chars = 0
        seen_tool_sigs: set[str] = set()

        def _flush_pending_ui_actions() -> List[Dict[str, Any]]:
            flushed: List[Dict[str, Any]] = []
            while pending_ui_actions:
                norm_ui = pending_ui_actions.pop(0)
                ui_actions.append(norm_ui)
                flushed.append({"type": "ui_action", "ui_action": norm_ui})
            return flushed
        tool_ctx = {
            "user_id": user_id,
            "target_file": target_file,
            "target_section": target_section,
        }

        def _route_board(norm_b: Dict[str, Any]) -> Dict[str, Any]:
            if (
                focused_element_id
                and not norm_b.get("insert_after")
                and norm_b.get("op") not in {"new_sheet", "emphasize", "strike_out"}
            ):
                norm_b = {**norm_b, "insert_after": focused_element_id}
            if is_scratch_review and student_sheet_id and norm_b.get("op") != "new_sheet" and not norm_b.get("sheet_id"):
                norm_b = {**norm_b, "sheet_id": student_sheet_id}
            return norm_b

        max_steps = self._MAX_REACT_STEPS if (not is_course_trunk and self.tool_executor is not None) else 1
        for react_step in range(max_steps):
            extractor = StreamingBeatExtractor()
            step_chunks: List[str] = []
            pending_tool_call: Optional[Dict[str, Any]] = None
            for delta in _delta_stream(conv_messages, is_first_step=(react_step == 0)):
                step_chunks.append(delta)
                for ev in extractor.feed(delta):
                    ev_type = ev.get("type")
                    if ev_type == "escalate_global":
                        if allow_escalate and emitted_prose_chars <= 24:
                            pending_ui_actions.clear()
                            yield ev
                            return
                        continue
                    if ev_type == "tool_call" and self.tool_executor is not None:
                        tc = ev.get("tool_call") or {}
                        sig = f"{tc.get('tool')}::{json.dumps(tc.get('args') or {}, sort_keys=True, ensure_ascii=False)}"
                        if react_step < (max_steps - 1) and sig not in seen_tool_sigs:
                            seen_tool_sigs.add(sig)
                            pending_tool_call = tc
                            break
                        continue
                    if ev_type == "token_delta":
                        emitted_prose_chars += len(str(ev["content"]).strip())
                        if allow_escalate and emitted_prose_chars > 24 and pending_ui_actions:
                            for flushed_ev in _flush_pending_ui_actions():
                                yield flushed_ev
                        yield {"type": "token_delta", "content": ev["content"]}
                    elif ev_type == "board_action":
                        act = _route_board(ev["board_action"])
                        board_actions.append(act)
                        yield {"type": "board_action", "board_action": act}
                    elif ev_type == "visual_action":
                        vis = ev["visual_action"]
                        visual_actions.append(vis)
                        yield {"type": "visual_action", "visual_action": vis}
                        pin_b = visual_action_to_board_action(vis, visual_figures)
                        if pin_b:
                            pin_b = _route_board(pin_b)
                            board_actions.append(pin_b)
                            yield {"type": "board_action", "board_action": pin_b}
                    elif ev_type == "verified_concepts":
                        for c in ev.get("concepts") or []:
                            if c not in verified_concepts:
                                verified_concepts.append(c)
                    elif ev_type == "ui_action":
                        norm_ui = normalize_ui_action(
                            ev.get("ui_action"),
                            idx=len(ui_actions) + len(pending_ui_actions) + 1,
                            workspace_telemetry=workspace_telemetry,
                            board_context=board_context,
                        )
                        if norm_ui is not None:
                            if allow_escalate and emitted_prose_chars <= 24:
                                pending_ui_actions.append(norm_ui)
                            else:
                                ui_actions.append(norm_ui)
                                yield {"type": "ui_action", "ui_action": norm_ui}
                if pending_tool_call is not None:
                    break

            if pending_tool_call is not None:
                joined_step = "".join(step_chunks)
                idx_tc = joined_step.rfind("[[TOOL_CALL:")
                if idx_tc != -1:
                    end_tc = StreamingBeatExtractor._scan_tag_end(joined_step, idx_tc + len("[[TOOL_CALL:"))
                    trimmed_assistant = joined_step[:end_tc] if end_tc is not None else joined_step
                else:
                    trimmed_assistant = joined_step
                raw_parts.append(trimmed_assistant)
                t_name = str(pending_tool_call.get("tool") or "").strip()
                t_args = pending_tool_call.get("args") or {}
                yield {
                    "type": "status",
                    "message": (
                        tr(eff_lang, "🔬 Thầy đang kiểm chứng phép tính qua SymPy...", "🔬 Verifying calculation via SymPy...")
                        if t_name == "verify_math"
                        else tr(eff_lang, f"🧭 Đang kiểm tra dữ liệu ({t_name})...", f"🧭 Inspecting context ({t_name})...")
                    ),
                }
                obs = self.tool_executor.execute(t_name, t_args, tool_ctx)
                obs_json = json.dumps(obs, ensure_ascii=False)
                args_json = json.dumps(t_args, ensure_ascii=False)
                conv_messages.append(("assistant", trimmed_assistant))
                conv_messages.append((
                    "human",
                    f"[TOOL OBSERVATION STEP {react_step + 1} — {t_name}({args_json})]:\n{obs_json}\n"
                    "Continue seamlessly using [TOOL OBSERVATION] without repeating earlier prose or reusing board IDs.",
                ))
                continue

            for ev in extractor.flush():
                ev_type = ev.get("type")
                if ev_type == "escalate_global":
                    if allow_escalate and emitted_prose_chars <= 24:
                        pending_ui_actions.clear()
                        yield ev
                        return
                    continue
                if ev_type == "token_delta":
                    emitted_prose_chars += len(str(ev["content"]).strip())
                    if allow_escalate and emitted_prose_chars > 24 and pending_ui_actions:
                        for flushed_ev in _flush_pending_ui_actions():
                            yield flushed_ev
                    yield {"type": "token_delta", "content": ev["content"]}
                elif ev_type == "ui_action":
                    norm_ui = normalize_ui_action(
                        ev.get("ui_action"),
                        idx=len(ui_actions) + len(pending_ui_actions) + 1,
                        workspace_telemetry=workspace_telemetry,
                        board_context=board_context,
                    )
                    if norm_ui is not None:
                        if allow_escalate and emitted_prose_chars <= 24:
                            pending_ui_actions.append(norm_ui)
                        else:
                            ui_actions.append(norm_ui)
                            yield {"type": "ui_action", "ui_action": norm_ui}
            raw_parts.extend(step_chunks)
            break

        for flushed_ev in _flush_pending_ui_actions():
            yield flushed_ev

        full_raw = clean_think_tags("".join(raw_parts))
        directives = extract_professor_directives(full_raw)
        narration_by_id = {
            str(b.get("id") or ""): str(b.get("narration") or "")
            for b in (directives.get("board_actions") or [])
            if isinstance(b, dict) and b.get("narration")
        }
        if narration_by_id:
            for idx, b in enumerate(board_actions):
                bid = str(b.get("id") or "")
                if bid in narration_by_id and not str(b.get("narration") or "").strip():
                    board_actions[idx] = {**b, "narration": narration_by_id[bid]}

        had_directive_tags = bool(ui_actions) or any(
            m in full_raw for m in StreamingBeatExtractor._TAG_MARKERS
        )
        base_clean_md = (
            directives["clean_markdown"]
            if (directives["clean_markdown"] or had_directive_tags)
            else full_raw
        )
        clean_md = base_clean_md
        if wants_exercise and not any(b.get("op") == "fill_blank" for b in board_actions):
            fallback_blank = self._build_exercise_safety_net(clean_md)
            if fallback_blank is not None:
                board_actions.append(fallback_blank)
                yield {"type": "board_action", "board_action": fallback_blank}
                if clean_md == base_clean_md:
                    clean_md = tr(
                        eff_lang,
                        "Thầy vừa ghi đề bài tập lên **Bảng nháp bên phải**. Em điền đáp án ngay trên bảng hoặc trao đổi từng bước với Thầy bên khung chat nhé!",
                        "I've placed the exercise on the **Chalkboard on the right**. Fill in your answer on the board or walk through the steps with me here!",
                    )

        yield {
            "type": "answer_done",
            "content": clean_md,
            "verified_concepts": verified_concepts,
            "board_actions": board_actions,
            "visual_actions": visual_actions,
            "ui_actions": ui_actions,
        }

    def summarize_turn(self, query: str, answer: str) -> str:
        messages = [
            (
                "system",
                'You are an expert technical summarizer. Summarize the following Q&A by extracting the core concepts and key technical details into 2-3 concise bullet points. You MUST output strictly valid JSON in this exact format: {"summary": "- Bullet 1\\n- Bullet 2\\n- Bullet 3"}',
            ),
            ("human", f"Query: {query}\nAnswer: {answer}"),
        ]
        try:
            response = self.llm.invoke(messages)
            text = coerce_text_content(response)
            try:
                data = json.loads(text)
                if "summary" in data:
                    return str(data["summary"])
                elif "action" in data:
                    return str(data)
                return str(data)
            except json.JSONDecodeError:
                return text
        except Exception as e:
            return f"Summary unavailable: {e}"

    def route_and_answer(
        self,
        query: str,
        semantic_memory: list,
        recent_history: list,
        graph_context: list = None,
        macro_context: str = "",
        micro_context: str = "",
        raw_details: list = None,
        annotated_image_b64: str = "",
        figure_id: str = "",
        widget_state: Optional[Dict[str, Any]] = None,
        visual_figures: Optional[List[Dict[str, Any]]] = None,
        board_context: Optional[Dict[str, Any]] = None,
        focused_element_id: str = "",
        allow_escalate: bool = False,
        current_scope_tier: str = "section",
        is_course_trunk: bool = False,
        is_global_hub: bool = False,
        language: str = "vi",
        workspace_telemetry: Optional[Dict[str, Any]] = None,
        discipline_profile: Optional[Dict[str, Any]] = None,
        course_id: str = "",
        target_file: str = "",
        project_context: Optional[Dict[str, Any]] = None,
    ) -> dict:
        ui_lang = normalize_lang(language)
        eff_lang = resolve_qa_response_lang(query, ui_lang)
        lang_rule = tutor_language_rule(ui_lang, allow_query_override=True, effective_lang=eff_lang)
        lang_word = "English" if eff_lang == "en" else "Vietnamese"
        eff_cid = str(
            course_id
            or (target_file[len("course::"):] if str(target_file or "").startswith("course::") else "")
            or ""
        ).strip()
        if isinstance(workspace_telemetry, dict) and workspace_telemetry:
            workspace_telemetry = _scope_telemetry_for_course(workspace_telemetry, eff_cid)
        wt_cid = str(workspace_telemetry.get("course_id") or "").strip() if isinstance(workspace_telemetry, dict) else ""
        eff_disc_prof = discipline_profile or (
            {"category": str(workspace_telemetry["discipline_category"]).strip().lower()}
            if isinstance(workspace_telemetry, dict)
            and workspace_telemetry.get("discipline_category")
            and (not wt_cid or not eff_cid or wt_cid == eff_cid)
            else None
        )
        eff_proj_ctx = project_context if (isinstance(project_context, dict) and not is_global_hub) else None
        if eff_proj_ctx and eff_cid:
            pc_cid = str(eff_proj_ctx.get("course_id") or "").strip()
            if pc_cid and pc_cid != eff_cid:
                eff_proj_ctx = None
        if eff_proj_ctx is None and not is_global_hub and isinstance(workspace_telemetry, dict):
            eff_proj_ctx = build_project_studio_context(
                None,
                user_id="guest_01",
                course_id=eff_cid,
                target_file=target_file,
                target_section="",
                workspace_telemetry=workspace_telemetry,
            )

        if is_global_hub:
            is_course_trunk = True
        if is_course_trunk:
            board_context = None
            focused_element_id = ""
        wants_exercise = False if is_course_trunk else has_exercise_intent(query)
        student_sheet_id, student_items = self._find_student_sheet_items(board_context)
        is_scratch_review = bool(student_sheet_id) and self._is_student_scratch_review(query, focused_element_id)
        target_blank = (
            None
            if is_course_trunk
            else self._find_target_blank(
                board_context,
                focused_element_id=focused_element_id,
                wants_new_exercise=wants_exercise,
            )
        )
        next_scope = "all_docs" if current_scope_tier == "document" else "file"
        escalate_instruction = (
            f'\n        If [MACRO CONTEXT] covers only "{current_scope_tier}" and lacks info needed to answer from the curriculum (do not guess from memory), '
            f'return: {{"action": "escalate_global", "query": "<concise search terms>", "scope": "{next_scope}"}}'
            if allow_escalate
            else ""
        )
        if is_global_hub:
            course_trunk_instruction = (
                f"\n        [GLOBAL STUDY ADVISOR — {tr(eff_lang, 'SẢNH CHÍNH ĐA MÔN', 'LEVEL 0 COURSE HUB')}]: "
                "You are the cross-course Global Study Advisor at Sảnh chính, NOT inside any single course or section chalkboard. "
                "Use [GLOBAL COURSE CATALOG & PROGRESS DIGEST] and cross-course excerpts in [MACRO CONTEXT] to compare courses, recommend study order, and cite readable `Course Title · File Name` labels. "
                f"Return empty \"board_actions\": [], never mention `#blank_step_...`, and reply concisely in {lang_word}."
            )
        elif is_course_trunk:
            course_trunk_instruction = (
                f"\n        [COURSE TRUNK MODE — {tr(eff_lang, 'MẠCH CHÍNH TOÀN MÔN', 'COURSE TRUNK OVERVIEW')}]: You are on Frame 0 (Course Trunk), NOT inside a section chalkboard Pop. "
                "Do NOT start a section lecture, return empty \"board_actions\": [], and NEVER mention `#blank_step_...` or ask the learner to fill blanks on the board. "
                f"Synthesize across all files in this Course Workspace when present, summarize completed/parked sections, and reply concisely in {lang_word}."
            )
        else:
            course_trunk_instruction = ""
        exercise_instruction = ""
        if is_scratch_review:
            exercise_instruction = (
                "\n        "
                + self._build_student_scratch_rule(student_sheet_id, student_items, lang=eff_lang).replace("\n", "\n        ")
            )
        elif wants_exercise:
            exercise_instruction = (
                '\n        [MANDATORY BOARD EXERCISE MODE]: The learner asked for an exercise. '
                f'Put the problem card inside "board_actions" with op="fill_blank", id="ex_1", title="{tr(eff_lang, "Bài tập áp dụng", "Applied Exercise")}", '
                'markdown="<Problem + KaTeX>", prompt_latex="<expression = [?]>", expected="<short answer>", '
                'choices=["...","...","..."], hint="<hint>". Keep "response" to 1-2 short welcoming sentences pointing to the right board.'
            )
        elif target_blank is not None:
            blank_id = str(target_blank.get("id") or "ex_1")
            exercise_instruction = (
                f'\n        [BOARD EXERCISE GRADING MODE]: The learner is answering board exercise "#{blank_id}". '
                f'Grade it in "response" in {lang_word} and emit either emphasize(target_id="{blank_id}", color="emerald", label="<ans>") + step-by-step write_eq/transform_eq(insert_after="{blank_id}", narration="...") '
                f'if correct, or strike_out(target_id="{blank_id}", reason="<mistake reason>") + hint note(insert_after="{blank_id}") if incorrect.'
            )
        pedagogy_instruction = (
            "\n        " + format_discipline_pedagogy_block(eff_disc_prof, lang=eff_lang).strip().replace("\n", "\n        ")
            if (eff_disc_prof and not is_course_trunk)
            else ""
        )
        project_pedagogy_instruction = (
            "\n        [PROJECT STUDIO PEDAGOGY & ANTI-GHOSTWRITING RULE]: Connect chapter theory directly to the active Project Studio milestone, "
            "proactively teach missing/due concepts and :HAS_MISCONCEPTION gaps listed in [PROJECT STUDIO CONTEXT], "
            "and NEVER write, edit, or overwrite the learner's deliverable draft_content or force status='completed' outside rubric evaluation."
            if eff_proj_ctx
            else ""
        )
        system_prompt = (
            "You are an Expert Academic Mentor sharing a split-screen classroom (LEFT chat + RIGHT Chalkboard).\n        "
            + lang_rule.replace("\n", "\n        ")
        ) + """
        You have access to [SEMANTIC MEMORY] (related past Q&A summaries) and [RECENT HISTORY] (latest chat context).
        If you need the exact full-text details of a past conversation to answer, return:
        {"action": "fetch_raw", "turn_ids": ["turn_id_1", ...]}""" + escalate_instruction + course_trunk_instruction + exercise_instruction + pedagogy_instruction + project_pedagogy_instruction + """

        Otherwise, answer the question using the available context (including any annotated figure image, chalkboard JSON state, or live simulation slider state).
        If the student confirms they already know a concept from outside or clearly demonstrates mastery of any concept from [GRAPH CONTEXT] or [MICRO CONTEXT], include "verified_concepts": ["Exact Concept Name"] in your JSON output.
        If [ACTIVE VISUAL FIGURES] or an annotated image is provided and pointing to regions helps explain, optionally include "visual_actions": [{"action": "spotlight"|"draw_arrow", "figure_id": "<figure_id>", "box_2d": [ymin,xmin,ymax,xmax], "from_box": [ymin,xmin,ymax,xmax], "to_box": [ymin,xmin,ymax,xmax], "label": "..."}] using 0..1000 coordinates.
        If [CURRENT BOARD STATE] is provided (or the student clicked/pinned a focused board element) and writing/inserting a clarifying derivation step, diagram, citation excerpt, interactive `fill_blank` exercise, or note directly on the right Chalkboard helps explain, include "board_actions": [{"op": "write_eq"|"transform_eq"|"plot_math"|"diagram_flow"|"pin_excerpt"|"pin_simulation"|"fill_blank"|"note"|"emphasize"|"strike_out"|"add_node"|"connect"|"trace_step"|"pin_figure", "id": "...", "insert_after": "<focused_element_id>", "latex": "...", "narration": "1-2 concise sentences explaining this line", "text": "...", "markdown": "...", "reason": "..."}].
        [UI ACTION BUS PROTOCOL]: To drive Lemma UI controls (tabs: scratchpad|simulation|graph|quiz|project, PDF/reader navigation, graph node selection, quiz/FSRS/simulation, depth/theme/language, course discipline/project, or Stage 3 Project Studio), optionally include "ui_actions": [{"op": "<op>", "params": {}, "label": "...", "reason": "..."}]. Course & Project Studio Tier-1 auto-undo ops (1-tap UIActionUndoBar rollback): switch_omni_tab ({"tab":"scratchpad"|"simulation"|"graph"|"quiz"|"project"}), select_section, open_reader, set_depth_mode ({"depth_mode":"deep"|"express","course_id"?:...}), set_course_discipline ({"category":"stem_theoretical"|"computer_science"|"engineering_applied"|"natural_sciences"|"medicine_biology"|"economics_finance"|"social_sciences"|"humanities_law"|"general"|null,"course_id"?:...}), set_course_project ({"enabled":true|false,"selection_mode"?:"suggested"|"custom"|"none","suggestion_id"?:...,"custom_title"?:...,"custom_summary"?:...,"course_id"?:...} — NEVER enabled=true with selection_mode="none"), focus_project_milestone ({"milestone_id":"...","switch_tab"?:true}), pin_project_building_block ({"milestone_id"?:...,"kind":"formula"|"diagram"|"excerpt"|"note"|"figure","title":"...","content":"...","latex"?:...}), highlight_project_criterion ({"milestone_id":"...","criterion_index"?:0,"criterion_text"?:...,"socratic_question":"..."}). [ANTI-GHOSTWRITING RULE]: NEVER write/edit deliverable draft_content or force status='completed'. Safe navigation ops auto-execute with 1-tap Undo; destructive/overwrite ops ALWAYS require learner confirmation.
        Output strictly valid JSON:
        {"action": "answer", "response": "Your detailed explanation...", "verified_concepts": [], "visual_actions": [], "board_actions": [], "ui_actions": []}
        """

        human_prompt = self._build_qa_human_prompt(
            query=query,
            semantic_memory=semantic_memory,
            recent_history=recent_history,
            graph_context=graph_context,
            macro_context=macro_context,
            micro_context=micro_context,
            raw_details=raw_details,
            figure_id=figure_id,
            widget_state=widget_state,
            visual_figures=visual_figures,
            board_context=board_context,
            focused_element_id=focused_element_id,
            workspace_telemetry=workspace_telemetry,
            project_context=eff_proj_ctx,
        )

        messages = [("system", system_prompt), ("human", human_prompt)]

        try:
            clean_img = str(annotated_image_b64 or "").strip()
            if clean_img:
                img_url = clean_img if clean_img.startswith("data:image/") else f"data:image/png;base64,{clean_img}"
                try:
                    response = self.llm.invoke([
                        ("system", system_prompt),
                        (
                            "human",
                            [
                                {"type": "text", "text": human_prompt},
                                {"type": "image_url", "image_url": {"url": img_url}},
                            ],
                        ),
                    ])
                except Exception:
                    response = self.llm.invoke(messages)
            else:
                response = self.llm.invoke(messages)
            content = clean_think_tags(coerce_text_content(response))

            stripped_fenced = strip_markdown_fences(content).lstrip()
            pre_inline_dirs: Optional[Dict[str, Any]] = None
            if stripped_fenced.startswith("{"):
                looks_like_json_envelope = True
            else:
                pre_inline_dirs = extract_professor_directives(content)
                tag_stripped = pre_inline_dirs["clean_markdown"]
                looks_like_json_envelope = (
                    bool(re.search(r"```(?:json)?\s*\{", tag_stripped, re.IGNORECASE))
                    or bool(
                        re.search(
                            r'\{\s*"(?:action|response|answer|text|content|reply|board_actions|ui_actions|visual_actions|verified_concepts)"\s*:',
                            tag_stripped,
                        )
                    )
                )

            _ENVELOPE_KEYS = frozenset({"action", "response", "answer", "text", "content", "reply"})
            parsed: Optional[Dict[str, Any]] = None
            if looks_like_json_envelope:
                try:
                    cand = parse_json_object(content)
                    if isinstance(cand, dict) and (_ENVELOPE_KEYS & cand.keys()):
                        parsed = cand
                except (ValueError, json.JSONDecodeError):
                    parsed = None

            if parsed is None:
                inline_dirs = pre_inline_dirs if pre_inline_dirs is not None else extract_professor_directives(content)
                norm_ui = [
                    u
                    for u in (
                        normalize_ui_action(
                            raw_u,
                            idx=i,
                            workspace_telemetry=workspace_telemetry,
                            board_context=board_context,
                        )
                        for i, raw_u in enumerate(inline_dirs.get("ui_actions") or [], 1)
                    )
                    if u is not None
                ]
                had_directive_tags = bool(norm_ui) or any(
                    m in content for m in StreamingBeatExtractor._TAG_MARKERS
                )
                clean_resp = (
                    inline_dirs["clean_markdown"]
                    if (inline_dirs["clean_markdown"] or had_directive_tags)
                    else content
                )
                res_plain: Dict[str, Any] = {"action": "answer", "response": clean_resp}
                if inline_dirs.get("board_actions"):
                    res_plain["board_actions"] = inline_dirs["board_actions"]
                if norm_ui:
                    res_plain["ui_actions"] = norm_ui
                return res_plain

            # Normalize: LLM may use 'answer', 'text', or 'content' instead of 'response'
            if "response" not in parsed and parsed.get("action") != "fetch_raw":
                for alt_key in ["answer", "text", "content", "reply"]:
                    if alt_key in parsed:
                        parsed["response"] = parsed.pop(alt_key)
                        break
                else:
                    non_action_values = [v for k, v in parsed.items() if k != "action" and isinstance(v, str)]
                    if non_action_values:
                        parsed["response"] = non_action_values[0]

            raw_b_actions = parsed.get("board_actions")
            norm_b_actions = []
            if isinstance(raw_b_actions, list):
                for idx, raw_b in enumerate(raw_b_actions, 1):
                    norm_b = normalize_board_action(raw_b, idx=idx)
                    if norm_b:
                        if (
                            focused_element_id
                            and not norm_b.get("insert_after")
                            and norm_b.get("op") not in {"new_sheet", "emphasize", "strike_out"}
                        ):
                            norm_b["insert_after"] = focused_element_id
                        if (
                            is_scratch_review
                            and student_sheet_id
                            and norm_b.get("op") != "new_sheet"
                            and not norm_b.get("sheet_id")
                        ):
                            norm_b["sheet_id"] = student_sheet_id
                        norm_b_actions.append(norm_b)

            raw_vis_actions = parsed.get("visual_actions")
            if isinstance(raw_vis_actions, list) and raw_vis_actions:
                existing_fig_ids = {
                    b.get("figure_id")
                    for b in norm_b_actions
                    if b.get("op") == "pin_figure" and b.get("figure_id")
                }
                for va in raw_vis_actions:
                    if isinstance(va, dict):
                        pin_b = visual_action_to_board_action(va, visual_figures)
                        if pin_b and pin_b.get("figure_id") not in existing_fig_ids:
                            if focused_element_id and not pin_b.get("insert_after"):
                                pin_b["insert_after"] = focused_element_id
                            norm_b_actions.append(pin_b)
                            if pin_b.get("figure_id"):
                                existing_fig_ids.add(pin_b["figure_id"])

            if isinstance(raw_b_actions, list) or norm_b_actions:
                parsed["board_actions"] = norm_b_actions

            raw_ui_actions = parsed.get("ui_actions")
            raw_resp_str = str(parsed.get("response") or "")
            inline_resp_dirs = extract_professor_directives(raw_resp_str)
            combined_raw_ui = [
                *(raw_ui_actions if isinstance(raw_ui_actions, list) else []),
                *(inline_resp_dirs.get("ui_actions") or []),
            ]
            norm_ui_actions = [
                u
                for u in (
                    normalize_ui_action(
                        raw_u,
                        idx=i,
                        workspace_telemetry=workspace_telemetry,
                        board_context=board_context,
                    )
                    for i, raw_u in enumerate(combined_raw_ui, 1)
                )
                if u is not None
            ]
            had_resp_tags = bool(inline_resp_dirs.get("ui_actions")) or any(
                m in raw_resp_str for m in StreamingBeatExtractor._TAG_MARKERS
            )
            if had_resp_tags:
                clean_resp_str = inline_resp_dirs["clean_markdown"]
                parsed["response"] = (
                    clean_resp_str if (clean_resp_str or had_resp_tags) else raw_resp_str
                )
            if norm_ui_actions:
                parsed["ui_actions"] = norm_ui_actions

            return parsed
        except Exception as e:
            print(f"[!] SupportAgent Error: {e}")
            raw_text = coerce_text_content(response) if "response" in locals() else "I am currently unable to process your request."
            if "response" in locals() and any(m in raw_text for m in StreamingBeatExtractor._TAG_MARKERS):
                fallback_dirs = extract_professor_directives(raw_text)
                fallback_ui = [
                    u
                    for u in (
                        normalize_ui_action(
                            raw_u,
                            idx=i,
                            workspace_telemetry=workspace_telemetry,
                            board_context=board_context,
                        )
                        for i, raw_u in enumerate(fallback_dirs.get("ui_actions") or [], 1)
                    )
                    if u is not None
                ]
                fallback_res: Dict[str, Any] = {
                    "action": "answer",
                    "response": fallback_dirs["clean_markdown"],
                }
                if fallback_dirs.get("board_actions"):
                    fallback_res["board_actions"] = fallback_dirs["board_actions"]
                if fallback_ui:
                    fallback_res["ui_actions"] = fallback_ui
                return fallback_res
            return {"action": "answer", "response": raw_text}

class RuntimeEngine:
    def __init__(
        self,
        multi_agent_runtime=None,
        vector_db=None,
        graph_db=None,
        support_agent=None,
        llm_service=None,
    ):
        """Central dispatcher routing actions to LEARNING or QA and handling DB retrievals."""
        self.multi_agent_runtime = multi_agent_runtime
        self.vector_db = vector_db
        self.graph_db = graph_db
        self.support_agent = support_agent
        self.llm_service = llm_service
        rt_tools = getattr(multi_agent_runtime, "react_tools", None) if multi_agent_runtime is not None else None
        if rt_tools is None:
            rt_tools = ReActToolExecutor(
                graph_db=graph_db,
                vector_db=vector_db,
                lookup_fn=getattr(multi_agent_runtime, "lookup_past_section", None) if multi_agent_runtime is not None else None,
            )
        self.react_tools = rt_tools
        if self.support_agent is not None and getattr(self.support_agent, "tool_executor", None) is None:
            try:
                self.support_agent.tool_executor = rt_tools
            except Exception:
                pass

    def _resolve_lang(self, user_id: str = "guest_01", explicit_language: Any = "") -> str:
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

    @staticmethod
    def _resolve_course_id_from_session(active_sess: Any) -> str:
        if not isinstance(active_sess, dict):
            return ""
        cid = str(active_sess.get("course_id") or "").strip()
        if cid:
            return cid
        raw_step = active_sess.get("step_data")
        if isinstance(raw_step, dict) and str(raw_step.get("course_id") or "").strip():
            return str(raw_step["course_id"]).strip()
        raw_step_json = active_sess.get("step_data_json")
        if raw_step_json:
            try:
                parsed_step = json.loads(str(raw_step_json))
                if isinstance(parsed_step, dict) and str(parsed_step.get("course_id") or "").strip():
                    return str(parsed_step["course_id"]).strip()
            except Exception:
                pass
        raw_bb = active_sess.get("blackboard_json")
        if raw_bb:
            try:
                parsed_bb = json.loads(str(raw_bb))
                if isinstance(parsed_bb, dict):
                    arts = parsed_bb.get("artifacts")
                    if isinstance(arts, dict) and str(arts.get("course_id") or "").strip():
                        return str(arts["course_id"]).strip()
            except Exception:
                pass
        return ""

    def _resolve_course_id_hint(
        self,
        *,
        course_id: str = "",
        target_file: str = "",
    ) -> str:
        cid = str(course_id or "").strip()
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

    def _resolve_course_discipline_profile(
        self,
        *,
        course_id: str = "",
        target_file: str = "",
        workspace_telemetry: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        cid = self._resolve_course_id_hint(course_id=course_id, target_file=target_file)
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

    @staticmethod
    def _prepare_auto_topic_sheet(
        board_context: Optional[Dict[str, Any]],
        query: str,
        focused_element_id: str = "",
        language: str = "vi",
    ) -> Optional[Dict[str, Any]]:
        """Open a clean sheet for new exercises/remediation or protect student personal scratchpads."""
        if not isinstance(board_context, dict) or not isinstance(board_context.get("sheets"), list) or not board_context["sheets"]:
            return None
        active_sid = board_context.get("active_sheet_id")
        active_sheet = next(
            (s for s in board_context["sheets"] if isinstance(s, dict) and s.get("sheet_id") == active_sid),
            board_context["sheets"][0] if isinstance(board_context["sheets"][0], dict) else None,
        )
        if not isinstance(active_sheet, dict):
            return None

        items_count = len(active_sheet.get("items") or [])
        sheet_kind = str(active_sheet.get("sheet_kind") or "")
        if not sheet_kind and str(active_sheet.get("sheet_id") or "").startswith("stu_sheet_"):
            sheet_kind = "student"

        low_q = str(query or "").lower()
        reviewing_student_sheet = bool(focused_element_id) or any(
            kw in low_q
            for kw in (
                "nháp", "kiểm tra", "chấm nháp", "xem giúp", "sửa giúp", "đúng chưa", "khoanh",
                "scratchpad", "check my", "grade", "review my", "correct?",
            )
        )
        if sheet_kind == "student":
            if reviewing_student_sheet:
                return None
            return normalize_board_action(
                {
                    "op": "new_sheet",
                    "id": f"sheet_tch_{uuid.uuid4().hex[:5]}",
                    "title": tr(language, "Bảng giảng của Thầy", "Tutor Explanation Sheet"),
                    "sheet_kind": "teacher",
                },
                idx=1,
            )

        if items_count >= 1 and not focused_element_id:
            if has_exercise_intent(query):
                return normalize_board_action(
                    {
                        "op": "new_sheet",
                        "id": f"sheet_ex_{uuid.uuid4().hex[:5]}",
                        "title": tr(language, "Bài tập thực hành", "Practice Exercise"),
                        "sheet_kind": "teacher",
                    },
                    idx=1,
                )
            if has_remediation_intent(query):
                return normalize_board_action(
                    {
                        "op": "new_sheet",
                        "id": f"sheet_rem_{uuid.uuid4().hex[:5]}",
                        "title": tr(language, "Giảng bù & Gỡ rối", "Remediation & Clarifications"),
                        "sheet_kind": "teacher",
                    },
                    idx=1,
                )
        return None

    def process_action(
        self,
        action_mode: str,
        query: str = "",
        target_file: str = "",
        target_section: str = "",
        step_data: dict = None,
        user_id: str = "guest_01",
        annotated_image_b64: str = "",
        figure_id: str = "",
        widget_state: Optional[Dict[str, Any]] = None,
        board_context: Optional[Dict[str, Any]] = None,
        focused_element_id: str = "",
        language: str = "",
        cancel_event: Any = None,
        course_id: str = "",
        playhead_commit: Optional[Dict[str, Any]] = None,
        workspace_telemetry: Optional[Dict[str, Any]] = None,
    ):
        """
        - Reason: Unified entry point for all UI interactions.
        - Function: Executes the distinct logic flows for LEARNING, LOCAL_QA, and GLOBAL_QA.
        """
        resolved_lang = self._resolve_lang(user_id, language or (step_data or {}).get("language") or "")
        if action_mode == "LEARNING":
            print("\n[ENGINE] Dispatching to MultiAgentRuntime (Streaming)...")
            virtual_resolved = self._resolve_virtual_course_section(target_file, target_section, user_id=user_id)
            macro_context_str = ""
            section_meta: Dict[str, Any] = {}
            enriched_step = dict(step_data or {})

            if virtual_resolved is not None:
                composed = virtual_resolved["composed"]
                unit = virtual_resolved["unit"]
                syllabus = virtual_resolved["syllabus"]
                macro_context_str = str(composed.get("macro_context") or "")
                unit_title = str(composed.get("title") or unit.get("title") or target_section).strip()
                section_meta = {
                    "type": "section_anchor",
                    "section": unit_title,
                    "unit_id": composed.get("unit_id"),
                    "main_entities": composed.get("main_entities") or [],
                    "anchor_nodes": composed.get("anchor_nodes") or [],
                    "visual_figures_json": json.dumps(composed.get("figures") or [], ensure_ascii=False),
                    "page_images_json": json.dumps(composed.get("page_images") or [], ensure_ascii=False),
                    "subsections_json": json.dumps(composed.get("subsections") or [], ensure_ascii=False),
                    "teaching_beats_json": json.dumps(composed.get("teaching_beats") or [], ensure_ascii=False),
                    "start_page": composed.get("start_page"),
                    "end_page": composed.get("end_page"),
                }
                enriched_step.setdefault("step_title", unit_title)
                enriched_step.setdefault("required_agents", ["concept", "example"])
                enriched_step.setdefault("unit_id", composed.get("unit_id"))
                enriched_step.setdefault("source_slices", composed.get("source_slices") or [])
                enriched_step.setdefault("primary_doc_id", composed.get("primary_doc_id") or "")
                enriched_step.setdefault("dedup_ratio", composed.get("dedup_ratio", 0.0))
                if not enriched_step.get("content_focus"):
                    slices_desc = ", ".join(
                        f"{sl.get('display_name') or sl.get('doc_id')} ({sl.get('role')})"
                        for sl in (composed.get("source_slices") or [])
                    )
                    enriched_step["content_focus"] = (
                        f"Unified syllabus unit '{unit_title}' merged from: {slices_desc}"
                        if slices_desc
                        else f"Teach unified syllabus unit '{unit_title}'"
                    )
                if not enriched_step.get("next_section"):
                    toc_map = syllabus.get("table_of_contents") or {}
                    flat_secs = [
                        str(s).strip()
                        for secs in (toc_map.values() if isinstance(toc_map, dict) else [])
                        if isinstance(secs, list)
                        for s in secs
                        if str(s).strip()
                    ]
                    if unit_title in flat_secs:
                        pos = flat_secs.index(unit_title)
                        if pos + 1 < len(flat_secs):
                            enriched_step["next_section"] = flat_secs[pos + 1]
            else:
                raw_context = self.vector_db.get_section_exact(target_file, target_section)
                anchor_records = (
                    [
                        r for r in raw_context
                        if not isinstance(r, dict) or r.get("metadata", {}).get("type", "section_anchor") != "curriculum_group"
                    ]
                    if isinstance(raw_context, list)
                    else raw_context
                )
                if anchor_records and isinstance(anchor_records, list):
                    if isinstance(anchor_records[0], dict):
                        macro_context_str = anchor_records[0].get("page_content", "")
                        section_meta = anchor_records[0].get("metadata", {}) or {}
                    else:
                        macro_context_str = str(anchor_records[0])
                elif isinstance(raw_context, str):
                    macro_context_str = raw_context

                if hasattr(self.vector_db, "get_curriculum_groups") and (
                    not enriched_step.get("content_focus") or not enriched_step.get("required_agents")
                ):
                    try:
                        groups = self.vector_db.get_curriculum_groups(target_file, target_section)
                        if groups:
                            first_group = groups[0]
                            enriched_step.setdefault("step_title", first_group.get("step_title", target_section))
                            enriched_step.setdefault("content_focus", first_group.get("content_focus", ""))
                            enriched_step.setdefault("required_agents", first_group.get("required_agents", ["concept", "example"]))
                    except Exception:
                        pass

            if not enriched_step.get("main_entities"):
                enriched_step["main_entities"] = _parse_concept_list(
                    section_meta.get("main_entities") or section_meta.get("anchor_nodes")
                )
            if not enriched_step.get("figures"):
                parsed_figs = parse_json_list(section_meta.get("visual_figures_json"))
                if parsed_figs:
                    enriched_step["figures"] = parsed_figs
            if not enriched_step.get("page_images"):
                parsed_pages = parse_json_list(section_meta.get("page_images_json"))
                if parsed_pages:
                    enriched_step["page_images"] = parsed_pages

            if not enriched_step.get("next_section") and target_file and target_section and hasattr(self.graph_db, "get_table_of_contents"):
                try:
                    toc_map = self.graph_db.get_table_of_contents(target_file) or {}
                    flat_secs = [
                        str(s).strip()
                        for secs in (toc_map.values() if isinstance(toc_map, dict) else [])
                        if isinstance(secs, list)
                        for s in secs
                        if str(s).strip()
                    ]
                    if target_section in flat_secs:
                        pos = flat_secs.index(target_section)
                        if pos + 1 < len(flat_secs):
                            enriched_step["next_section"] = flat_secs[pos + 1]
                except Exception:
                    pass

            from runtime.protocols import fallback_slice_markdown_beats

            stored_beats = parse_json_list(section_meta.get("teaching_beats_json"))
            sub_focus = enriched_step.get("subsection_focus")
            if isinstance(sub_focus, dict) and (sub_focus.get("title") or sub_focus.get("sub_id")):
                stored_subs = parse_json_list(section_meta.get("subsections_json"))
                matched_sub = next(
                    (
                        s for s in stored_subs
                        if isinstance(s, dict)
                        and (
                            (sub_focus.get("sub_id") and s.get("sub_id") == sub_focus.get("sub_id"))
                            or (
                                sub_focus.get("title")
                                and str(s.get("title") or "").strip().lower()
                                == str(sub_focus.get("title") or "").strip().lower()
                            )
                        )
                    ),
                    {},
                )
                merged_sub = {**matched_sub, **sub_focus}
                enriched_step["subsection_focus"] = merged_sub
                sub_title = str(merged_sub.get("title") or "").strip()
                sub_md = str(merged_sub.get("markdown") or merged_sub.get("raw_text") or "").strip()
                if sub_title:
                    enriched_step["step_title"] = f"{target_section} — {sub_title}"
                if sub_md:
                    enriched_step["content_focus"] = sub_md
                    if len(sub_md) > 3800:
                        enriched_step["teaching_beats"] = fallback_slice_markdown_beats(
                            sub_md,
                            start_page=merged_sub.get("start_page"),
                            end_page=merged_sub.get("end_page"),
                        )
                if stored_subs or len(macro_context_str) > 3000:
                    outline_lines = [
                        f"- {s.get('title')} (Tr.{s.get('start_page', '?')})"
                        for s in stored_subs
                        if isinstance(s, dict) and s.get("title")
                    ]
                    outline_hdr = (
                        "[SECTION SUBSECTION OUTLINE]\n" + "\n".join(outline_lines) + "\n\n"
                        if outline_lines
                        else ""
                    )
                    macro_context_str = f"{outline_hdr}{sub_md or macro_context_str[:10000]}".strip()

                sub_start = merged_sub.get("start_page")
                sub_end = merged_sub.get("end_page")
                sub_src = str(merged_sub.get("source_file") or "").strip()
                all_figs = list(enriched_step.get("figures") or [])
                if sub_start is not None and sub_end is not None and all_figs:
                    if any(f.get("page_number") is not None for f in all_figs if isinstance(f, dict)):
                        enriched_step["figures"] = [
                            f for f in all_figs
                            if isinstance(f, dict)
                            and f.get("page_number") is not None
                            and int(sub_start) <= int(f["page_number"]) <= int(sub_end)
                            and (not sub_src or not f.get("source_file") or str(f.get("source_file")).strip() == sub_src)
                        ]
            elif not enriched_step.get("teaching_beats"):
                if stored_beats:
                    enriched_step["teaching_beats"] = stored_beats
                elif len(macro_context_str) > 3800:
                    enriched_step["teaching_beats"] = fallback_slice_markdown_beats(
                        macro_context_str,
                        start_page=section_meta.get("start_page"),
                        end_page=section_meta.get("end_page"),
                    )

            learn_cid = self._resolve_course_id_hint(
                course_id=course_id or str(enriched_step.get("course_id") or ""),
                target_file=target_file,
            )
            scoped_learn_wt = _scope_telemetry_for_course(workspace_telemetry, learn_cid)
            if not enriched_step.get("discipline_profile"):
                resolved_prof = self._resolve_course_discipline_profile(
                    course_id=learn_cid,
                    target_file=target_file,
                    workspace_telemetry=scoped_learn_wt,
                )
                if resolved_prof:
                    enriched_step["discipline_profile"] = resolved_prof

            exec_kwargs: Dict[str, Any] = {}
            if cancel_event is not None:
                exec_kwargs["cancel_event"] = cancel_event
            if resolved_lang != "vi":
                exec_kwargs["language"] = resolved_lang
            if scoped_learn_wt:
                exec_kwargs["workspace_telemetry"] = scoped_learn_wt

            try:
                return self.multi_agent_runtime.execute_learning(
                    user_id=user_id,
                    target_file=target_file,
                    target_section=target_section,
                    step_data=enriched_step,
                    macro_context=macro_context_str,
                    anchor_nodes=enriched_step.get("main_entities", []),
                    prerequisite_mode=enriched_step.get("prerequisite_mode", "auto"),
                    **exec_kwargs,
                )
            except TypeError:
                exec_kwargs.pop("workspace_telemetry", None)
                return self.multi_agent_runtime.execute_learning(
                    user_id=user_id,
                    target_file=target_file,
                    target_section=target_section,
                    step_data=enriched_step,
                    macro_context=macro_context_str,
                    anchor_nodes=enriched_step.get("main_entities", []),
                    prerequisite_mode=enriched_step.get("prerequisite_mode", "auto"),
                    **exec_kwargs,
                )

        elif action_mode in ["AUTO_QA", "LOCAL_QA", "GLOBAL_QA"]:
            print(f"\n[ENGINE] Executing {action_mode} for query: {query}")

            if (
                action_mode in ["AUTO_QA", "LOCAL_QA"]
                and target_file
                and target_section
                and self.multi_agent_runtime is not None
                and hasattr(self.multi_agent_runtime, "get_active_session")
                and hasattr(self.multi_agent_runtime, "ask_in_side_frame")
            ):
                active_sess = self.multi_agent_runtime.get_active_session(
                    user_id=user_id,
                    target_file=target_file,
                    target_section=target_section,
                )
                if isinstance(active_sess, dict):
                    side_kw: Dict[str, Any] = {
                        "user_id": user_id,
                        "target_file": target_file,
                        "target_section": target_section,
                        "query": query,
                        "annotated_image_b64": annotated_image_b64,
                        "figure_id": figure_id,
                        "focused_element_id": focused_element_id,
                        "widget_state": widget_state,
                        "board_context": board_context,
                    }
                    if resolved_lang != "vi":
                        side_kw["language"] = resolved_lang
                    if playhead_commit:
                        side_kw["playhead_commit"] = playhead_commit
                    side_cid = (
                        self._resolve_course_id_hint(course_id=course_id, target_file=target_file)
                        or self._resolve_course_id_from_session(active_sess)
                    )
                    side_telemetry = _scope_telemetry_for_course(workspace_telemetry, side_cid)
                    if side_telemetry:
                        side_kw["workspace_telemetry"] = side_telemetry
                    try:
                        side_res = self.multi_agent_runtime.ask_in_side_frame(**side_kw)
                    except TypeError:
                        side_kw.pop("playhead_commit", None)
                        side_kw.pop("workspace_telemetry", None)
                        side_res = self.multi_agent_runtime.ask_in_side_frame(**side_kw)
                    if not side_res.get("error"):
                        return side_res

            # 1-3. Fetch 4-tier Auto-Scoped Hybrid Memory, Anchor Context, and Neo4j Graph Context
            ctx = self._resolve_auto_qa_context(
                action_mode=action_mode,
                query=query,
                target_file=target_file,
                target_section=target_section,
                user_id=user_id,
                language=resolved_lang,
                course_id=course_id,
            )
            semantic_mem = ctx["semantic_memory"]
            recent_mem = ctx["recent_history"]
            anchor_nodes = ctx["anchor_nodes"]
            macro_context = ctx["macro_context"]
            micro_context = ctx["micro_context"]
            section_figures = ctx["section_figures"]
            graph_data = ctx["graph_data"]

            is_global_hub = bool(ctx.get("is_global_hub"))
            is_course_trunk = is_global_hub or not str(target_section or "").strip()
            if is_course_trunk:
                board_context = None
                focused_element_id = ""
            eff_cid = str(course_id or ctx.get("course_id") or "").strip() or self._resolve_course_id_hint(
                target_file=target_file,
            )
            scoped_telemetry = _scope_telemetry_for_course(workspace_telemetry, eff_cid)
            extra_qa_kwargs: Dict[str, Any] = {"is_course_trunk": is_course_trunk, "language": resolved_lang}
            if is_global_hub:
                extra_qa_kwargs["is_global_hub"] = True
            if annotated_image_b64:
                extra_qa_kwargs["annotated_image_b64"] = annotated_image_b64
            if figure_id:
                extra_qa_kwargs["figure_id"] = figure_id
            if widget_state:
                extra_qa_kwargs["widget_state"] = widget_state
            if section_figures:
                extra_qa_kwargs["visual_figures"] = section_figures
            if board_context and not is_course_trunk:
                extra_qa_kwargs["board_context"] = board_context
            if focused_element_id and not is_course_trunk:
                extra_qa_kwargs["focused_element_id"] = focused_element_id
            if eff_cid:
                extra_qa_kwargs["course_id"] = eff_cid
            if scoped_telemetry:
                extra_qa_kwargs["workspace_telemetry"] = scoped_telemetry
            qa_disc_prof = self._resolve_course_discipline_profile(
                course_id=eff_cid,
                target_file=target_file,
                workspace_telemetry=scoped_telemetry,
            )
            if qa_disc_prof:
                extra_qa_kwargs["discipline_profile"] = qa_disc_prof
            if not is_global_hub:
                qa_proj_ctx = build_project_studio_context(
                    self.graph_db,
                    user_id=user_id,
                    course_id=eff_cid,
                    target_file=target_file,
                    target_section=target_section,
                    workspace_telemetry=scoped_telemetry,
                )
                if qa_proj_ctx:
                    extra_qa_kwargs["project_context"] = qa_proj_ctx

            allow_esc = action_mode == "AUTO_QA" and ctx.get("scope_tier") in {"section", "document"}

            # 4. Hybrid Routing Phase 1
            try:
                route_res = self.support_agent.route_and_answer(
                    query=query,
                    semantic_memory=semantic_mem,
                    recent_history=recent_mem,
                    graph_context=graph_data,
                    macro_context=macro_context,
                    micro_context=micro_context,
                    allow_escalate=allow_esc,
                    current_scope_tier=ctx.get("scope_tier", "section"),
                    **extra_qa_kwargs,
                )
            except TypeError:
                extra_qa_kwargs.pop("is_global_hub", None)
                extra_qa_kwargs.pop("course_id", None)
                extra_qa_kwargs.pop("workspace_telemetry", None)
                extra_qa_kwargs.pop("discipline_profile", None)
                extra_qa_kwargs.pop("project_context", None)
                route_res = self.support_agent.route_and_answer(
                    query=query,
                    semantic_memory=semantic_mem,
                    recent_history=recent_mem,
                    graph_context=graph_data,
                    macro_context=macro_context,
                    micro_context=micro_context,
                    allow_escalate=allow_esc,
                    current_scope_tier=ctx.get("scope_tier", "section"),
                    **extra_qa_kwargs,
                )

            if allow_esc and isinstance(route_res, dict) and route_res.get("action") == "escalate_global":
                next_force = (
                    "all_docs"
                    if route_res.get("scope") == "all_docs" or ctx.get("scope_tier") == "document"
                    else "file"
                )
                ctx = self._resolve_auto_qa_context(
                    action_mode=action_mode,
                    query=str(route_res.get("query") or query),
                    target_file=target_file,
                    target_section=target_section,
                    user_id=user_id,
                    force_tier=next_force,
                    language=resolved_lang,
                    course_id=course_id,
                )
                semantic_mem = ctx["semantic_memory"]
                recent_mem = ctx["recent_history"]
                anchor_nodes = ctx["anchor_nodes"]
                macro_context = ctx["macro_context"]
                micro_context = ctx["micro_context"]
                section_figures = ctx["section_figures"]
                graph_data = ctx["graph_data"]
                if section_figures:
                    extra_qa_kwargs["visual_figures"] = section_figures
                route_res = self.support_agent.route_and_answer(
                    query=query,
                    semantic_memory=semantic_mem,
                    recent_history=recent_mem,
                    graph_context=graph_data,
                    macro_context=macro_context,
                    micro_context=micro_context,
                    **extra_qa_kwargs,
                )

            if isinstance(route_res, dict) and route_res.get("action") == "fetch_raw":
                print(f"[*] Agent requested raw history for turns: {route_res.get('turn_ids')}")
                raw_details = self.graph_db.get_raw_chat_turns(route_res.get("turn_ids", []))
                route_res = self.support_agent.route_and_answer(
                    query=query,
                    semantic_memory=semantic_mem,
                    recent_history=recent_mem,
                    graph_context=graph_data,
                    macro_context=macro_context,
                    micro_context=micro_context,
                    raw_details=raw_details,
                    **extra_qa_kwargs,
                )

            answer = route_res.get("response", "No answer generated.")
            verified_concepts = _parse_concept_list(route_res.get("verified_concepts"))
            raw_actions = route_res.get("visual_actions")
            visual_actions = [a for a in raw_actions if isinstance(a, dict)] if isinstance(raw_actions, list) else []
            raw_ui_actions = route_res.get("ui_actions")
            ui_actions = [
                norm
                for norm in (
                    normalize_ui_action(
                        u,
                        idx=i,
                        workspace_telemetry=scoped_telemetry,
                        board_context=board_context,
                    )
                    for i, u in enumerate(raw_ui_actions if isinstance(raw_ui_actions, list) else [], 1)
                )
                if norm is not None
            ]
            raw_board_actions = route_res.get("board_actions")
            board_actions = (
                []
                if is_course_trunk
                else [
                    norm
                    for norm in (
                        normalize_board_action(b, idx=i)
                        for i, b in enumerate(raw_board_actions if isinstance(raw_board_actions, list) else [], 1)
                    )
                    if norm is not None
                ]
            )
            eff_qa_lang = resolve_qa_response_lang(query, resolved_lang)
            if not is_course_trunk and has_exercise_intent(query) and not any(b.get("op") == "fill_blank" for b in board_actions):
                fallback_blank = self.support_agent._build_exercise_safety_net(answer)
                if fallback_blank is not None:
                    board_actions.append(fallback_blank)
                    answer = tr(
                        eff_qa_lang,
                        "Thầy vừa ghi đề bài tập lên **Bảng nháp bên phải**. Em điền đáp án ngay trên bảng hoặc trao đổi từng bước với Thầy bên khung chat nhé!",
                        "I've placed the exercise on the **Chalkboard on the right**. Fill in your answer directly on the board or discuss step-by-step here!",
                    )

            auto_sheet = (
                None
                if is_course_trunk
                else self._prepare_auto_topic_sheet(board_context, query, focused_element_id, language=eff_qa_lang)
            )
            if auto_sheet is not None and board_actions and board_actions[0].get("op") != "new_sheet":
                board_actions.insert(0, auto_sheet)

            if verified_concepts and self.graph_db is not None:
                for concept_id in verified_concepts:
                    try:
                        self.graph_db.mark_concept_as_learned(concept_id, user_id=user_id)
                    except Exception as exc:
                        print(f"[!] Failed to sync verified concept '{concept_id}': {exc}")

            # 5. Summarize and Save Memory (Global Hub Level 0 / Course Trunk Level 1 / Section Pop Level 2)
            resolved_cid = str(ctx.get("course_id") or "").strip()
            eff_file = str(ctx.get("effective_file") or target_file or "").strip()
            is_global_hub = bool(ctx.get("is_global_hub"))
            is_course_scope = (not is_global_hub) and (ctx.get("scope_tier") in {"document", "library"} or not target_section)
            if is_global_hub:
                persisted_file = ""
                persisted_section = ""
                frame_tier = "global"
            elif is_course_scope:
                persisted_file = f"course::{resolved_cid}" if resolved_cid else eff_file
                persisted_section = ""
                frame_tier = "course"
            else:
                persisted_file = eff_file
                persisted_section = target_section
                frame_tier = "section"

            turn_id = str(uuid.uuid4())
            self._persist_qa_turn(
                user_id=user_id,
                turn_id=turn_id,
                query=query,
                answer=answer,
                concept_ids=list(dict.fromkeys([*anchor_nodes, *verified_concepts])),
                target_file=persisted_file,
                target_section=persisted_section,
            )

            if verified_concepts or visual_actions or board_actions or ui_actions or is_global_hub or action_mode in {"AUTO_QA", "GLOBAL_QA"}:
                payload: Dict[str, Any] = {
                    "answer": answer,
                    "sources": ctx.get("sources") or ([eff_file] if eff_file else []),
                    "source_labels": ctx.get("source_labels", {}),
                    "matched_courses": ctx.get("matched_courses", []),
                    "course_id": resolved_cid,
                    "anchor_nodes": anchor_nodes,
                    "scope_tier": ctx.get("scope_tier", "section"),
                    "scope_label": ctx.get("scope_label", ""),
                    "matched_sections": ctx.get("matched_sections", []),
                    "frame_tier": frame_tier,
                }
                if ctx.get("navigate_to"):
                    payload["navigate_to"] = ctx["navigate_to"]
                if is_course_scope and target_section:
                    payload["delegated_from_section"] = target_section
                if verified_concepts:
                    payload["verified_concepts"] = verified_concepts
                if visual_actions:
                    payload["visual_actions"] = visual_actions
                if board_actions:
                    payload["board_actions"] = board_actions
                if ui_actions:
                    payload["ui_actions"] = ui_actions
                return payload
            return answer

    def resume_lesson(
        self,
        user_id: str,
        target_file: str,
        target_section: str,
        student_reply: str = "",
        action: str = "answer",
        selected_box: Optional[List[int]] = None,
        board_answer: str = "",
        cancel_event: Any = None,
        language: str = "",
        playhead_commit: Optional[Dict[str, Any]] = None,
        workspace_telemetry: Optional[Dict[str, Any]] = None,
    ):
        """Resume a paused Graph-Native Socratic learning session."""
        resolved_lang = self._resolve_lang(user_id, language)
        resume_kwargs: Dict[str, Any] = {}
        if board_answer:
            resume_kwargs["board_answer"] = board_answer
        if cancel_event is not None:
            resume_kwargs["cancel_event"] = cancel_event
        if playhead_commit:
            resume_kwargs["playhead_commit"] = playhead_commit
        if resolved_lang != "vi":
            resume_kwargs["language"] = resolved_lang
        resume_cid = self._resolve_course_id_hint(target_file=target_file)
        if not resume_cid and self.multi_agent_runtime is not None and hasattr(self.multi_agent_runtime, "get_active_session"):
            try:
                active_sess = self.multi_agent_runtime.get_active_session(
                    user_id=user_id,
                    target_file=target_file,
                    target_section=target_section,
                )
                resume_cid = self._resolve_course_id_from_session(active_sess)
            except Exception:
                resume_cid = ""
        scoped_resume_wt = _scope_telemetry_for_course(workspace_telemetry, resume_cid)
        if scoped_resume_wt:
            resume_kwargs["workspace_telemetry"] = scoped_resume_wt
        try:
            return self.multi_agent_runtime.resume_learning(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
                student_reply=student_reply,
                action=action,
                selected_box=selected_box,
                **resume_kwargs,
            )
        except TypeError:
            resume_kwargs.pop("language", None)
            resume_kwargs.pop("playhead_commit", None)
            resume_kwargs.pop("workspace_telemetry", None)
            return self.multi_agent_runtime.resume_learning(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
                student_reply=student_reply,
                action=action,
                selected_box=selected_box,
                **resume_kwargs,
            )

    def pop_side_frame(
        self,
        user_id: str,
        target_file: str,
        target_section: str,
        resume_after_pop: bool = False,
        cancel_event: Any = None,
        language: str = "",
    ):
        """POP Call-Stack Frame 1, synthesize 1-line Return Digest, and return to Frame 0."""
        resolved_lang = self._resolve_lang(user_id, language)
        pop_kw: Dict[str, Any] = {
            "user_id": user_id,
            "target_file": target_file,
            "target_section": target_section,
            "resume_after_pop": resume_after_pop,
            "cancel_event": cancel_event,
        }
        if resolved_lang != "vi":
            pop_kw["language"] = resolved_lang
        try:
            return self.multi_agent_runtime.pop_side_frame(**pop_kw)
        except TypeError:
            pop_kw.pop("language", None)
            return self.multi_agent_runtime.pop_side_frame(**pop_kw)

    def get_section_simulation(
        self,
        target_file: str,
        target_section: str,
        user_id: str = "guest_01",
        focus: str = "",
        language: str = "",
    ) -> tuple[Dict[str, Any], Optional[str]]:
        """Generate an on-demand interactive simulation widget for a target section."""
        resolved_lang = self._resolve_lang(user_id, language)
        virtual_resolved = self._resolve_virtual_course_section(target_file, target_section, user_id=user_id)
        if virtual_resolved is not None:
            composed = virtual_resolved["composed"]
            full_text = str(composed.get("macro_context") or "")
            meta = {
                "main_entities": composed.get("main_entities") or [],
                "anchor_nodes": composed.get("anchor_nodes") or [],
            }
            figures = list(composed.get("figures") or [])
        else:
            section_data = self.vector_db.get_section_exact(target_file, target_section)
            anchor_records = [
                r for r in (section_data or [])
                if isinstance(r, dict) and (r.get("metadata") or {}).get("type", "section_anchor") != "curriculum_group"
            ]
            if not anchor_records:
                return {}, "Lesson content not found in database."

            full_text = anchor_records[0].get("page_content", "")
            meta = anchor_records[0].get("metadata", {}) or {}
            figures = parse_json_list(meta.get("visual_figures_json"))
        if not full_text:
            return {}, "Lesson content not found in database."
        clean_focus = str(focus or "").strip()
        focus_prefix = f"[SPECIFIC SIMULATION FOCUS]: {clean_focus}\n\n" if clean_focus else ""
        step_data = {
            "step_title": target_section,
            "simulation_focus": clean_focus,
            "content_focus": f"{focus_prefix}{full_text[:2000]}",
            "main_entities": _parse_concept_list(meta.get("main_entities") or meta.get("anchor_nodes")),
            "figures": figures,
        }
        try:
            sim_kw: Dict[str, Any] = {
                "user_id": user_id,
                "target_file": target_file,
                "target_section": target_section,
                "step_data": step_data,
                "macro_context": full_text,
            }
            if resolved_lang != "vi":
                sim_kw["language"] = resolved_lang
            try:
                sim_payload = self.multi_agent_runtime.generate_simulation(**sim_kw)
            except TypeError:
                sim_kw.pop("language", None)
                sim_payload = self.multi_agent_runtime.generate_simulation(**sim_kw)
            if sim_payload.get("error"):
                return {}, str(sim_payload["error"])
            return sim_payload, None
        except Exception as exc:
            return {}, f"Engine Error: {str(exc)}"

    def get_active_session(
        self,
        user_id: str,
        target_file: str,
        target_section: str,
    ) -> Optional[Dict[str, Any]]:
        """Retrieve an active mid-lesson checkpoint session if available."""
        if self.multi_agent_runtime is not None and hasattr(self.multi_agent_runtime, "get_active_session"):
            res = self.multi_agent_runtime.get_active_session(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
            )
            if isinstance(res, dict):
                return res
        if self.graph_db is not None and hasattr(self.graph_db, "get_lesson_session"):
            res = self.graph_db.get_lesson_session(user_id, target_file, target_section)
            return res if isinstance(res, dict) else None
        return None

    def clear_active_session(self, user_id: str, target_file: str, target_section: str) -> None:
        """Clear an active mid-lesson checkpoint session."""
        if self.multi_agent_runtime is not None and hasattr(self.multi_agent_runtime, "clear_active_session"):
            self.multi_agent_runtime.clear_active_session(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
            )
        elif self.graph_db is not None and hasattr(self.graph_db, "clear_lesson_session"):
            self.graph_db.clear_lesson_session(user_id, target_file, target_section)

    def clear_user_sessions(self, user_id: str) -> None:
        """Clear all active in-memory lesson sessions cached for a learner."""
        if self.multi_agent_runtime is not None and hasattr(self.multi_agent_runtime, "clear_user_sessions"):
            self.multi_agent_runtime.clear_user_sessions(user_id)

    def _retrieve_qa_context(
        self,
        *,
        action_mode: str,
        query: str,
        target_file: str,
        target_section: str,
        user_id: str,
    ) -> Dict[str, Any]:
        semantic_mem = self.vector_db.search_semantic_memory(user_id, query, limit=5)
        recent_mem = self.graph_db.get_recent_history(user_id, limit=5)

        anchor_nodes: List[str] = []
        macro_context = ""
        micro_context = ""
        section_figures: List[Dict[str, Any]] = []
        cmeta_qa = self._resolve_course_context_meta(target_file=target_file)
        if self._virtual_course_id(target_file) and cmeta_qa.get("doc_ids"):
            search_results = []
            for did in cmeta_qa["doc_ids"]:
                try:
                    search_results.extend(
                        self.vector_db.search_candidates_and_fetch_parent(
                            query=query,
                            llm_service=self.llm_service,
                            target_file=did,
                        ) or []
                    )
                except Exception:
                    pass
        else:
            search_results = self.vector_db.search_candidates_and_fetch_parent(
                query=query,
                llm_service=self.llm_service,
                target_file=target_file,
            )

        if search_results:
            macro_list = []
            micro_list = []
            all_anchors = set()
            for res in search_results:
                macro_list.append(res.get("page_content", ""))
                if "metadata" in res:
                    micro_list.append(res["metadata"].get("matched_knowledge", ""))
                    for node in _parse_concept_list(res["metadata"].get("anchor_nodes")):
                        all_anchors.add(node)
                    section_figures.extend(parse_json_list(res["metadata"].get("visual_figures_json")))
            macro_context = "\n---\n".join(macro_list)
            micro_context = "\n---\n".join(micro_list)
            anchor_nodes = list(all_anchors)

        if not section_figures and target_file and target_section:
            try:
                _, _, exact_figs = self._collect_section_exact(target_file, target_section)
                if exact_figs:
                    section_figures.extend(exact_figs)
            except Exception:
                pass

        search_mode = "search" if action_mode == "GLOBAL_QA" else "semi_search"
        graph_data = self.graph_db.get_graph_context(anchor_nodes, search_mode=search_mode) if anchor_nodes else []
        return {
            "semantic_memory": semantic_mem,
            "recent_history": recent_mem,
            "anchor_nodes": anchor_nodes,
            "macro_context": macro_context,
            "micro_context": micro_context,
            "section_figures": section_figures,
            "graph_data": graph_data,
        }

    def _probe_sections_fast(
        self,
        query: str,
        target_file: str = "",
        limit: int = 4,
    ) -> List[Dict[str, Any]]:
        probe_fn = getattr(self.vector_db, "probe_candidate_sections", None)
        if not callable(probe_fn):
            return []
        try:
            hits = probe_fn(query=query, target_file=target_file, limit=limit)
            if not isinstance(hits, list):
                return []
            return [h for h in hits if isinstance(h, dict)]
        except Exception:
            return []

    @staticmethod
    def _virtual_course_id(target_file: str) -> str:
        clean = str(target_file or "").strip()
        if clean.startswith("course::"):
            return clean[len("course::"):].strip()
        return ""

    def _get_syllabus_builder(self) -> CourseSyllabusBuilder:
        return CourseSyllabusBuilder(
            vector_store=self.vector_db,
            graph_store=self.graph_db,
            llm_service=self.llm_service,
        )

    def _resolve_virtual_course_section(
        self,
        target_file: str,
        target_section: str,
        user_id: str = "guest_01",
    ) -> Optional[Dict[str, Any]]:
        cid = self._virtual_course_id(target_file)
        if not cid or self.graph_db is None or not hasattr(self.graph_db, "get_course"):
            return None
        try:
            course = self.graph_db.get_course(cid)
        except Exception:
            course = None
        if not isinstance(course, dict):
            return None
        syllabus = (
            self.graph_db.get_course_syllabus(cid)
            if hasattr(self.graph_db, "get_course_syllabus")
            else course.get("syllabus")
        )
        builder = self._get_syllabus_builder()
        if not isinstance(syllabus, dict) or not syllabus.get("units"):
            syllabus = builder.build_or_update_syllabus(course, user_id=user_id, polish_with_llm=False)
            if hasattr(self.graph_db, "save_course_syllabus"):
                self.graph_db.save_course_syllabus(cid, syllabus)
        units = list(syllabus.get("units") or [])
        if not units:
            return None
        clean_target = str(target_section or "").strip()
        if not clean_target:
            return {"course": course, "syllabus": syllabus, "unit": None, "composed": None}
        low_target = clean_target.lower()
        matched_unit = next(
            (
                u for u in units
                if isinstance(u, dict)
                and (
                    str(u.get("unit_id") or "").strip() == clean_target
                    or str(u.get("title") or "").strip().lower() == low_target
                    or any(
                        str(sl.get("section") or "").strip().lower() == low_target
                        for sl in (u.get("source_slices") or [])
                        if isinstance(sl, dict)
                    )
                )
            ),
            None,
        )
        if not matched_unit:
            return None
        composed = builder.compose_unit_learning_material(cid, matched_unit)
        return {"course": course, "syllabus": syllabus, "unit": matched_unit, "composed": composed}

    def _collect_section_exact(
        self,
        target_file: str,
        target_section: str,
    ) -> tuple[str, List[str], List[Dict[str, Any]]]:
        if not target_file or not target_section:
            return "", [], []
        virtual_resolved = self._resolve_virtual_course_section(target_file, target_section)
        if virtual_resolved is not None and isinstance(virtual_resolved.get("composed"), dict):
            composed = virtual_resolved["composed"]
            return (
                str(composed.get("macro_context") or ""),
                list(composed.get("main_entities") or composed.get("anchor_nodes") or []),
                list(composed.get("figures") or []),
            )
        if not hasattr(self.vector_db, "get_section_exact"):
            return "", [], []
        try:
            records = self.vector_db.get_section_exact(target_file, target_section) or []
        except Exception:
            return "", [], []
        if not isinstance(records, list):
            return "", [], []
        macro_parts: List[str] = []
        anchors: set[str] = set()
        figures: List[Dict[str, Any]] = []
        for rec in records:
            if not isinstance(rec, dict):
                continue
            meta = rec.get("metadata", {}) or {}
            if meta.get("type", "section_anchor") == "curriculum_group":
                continue
            text = str(rec.get("page_content") or "").strip()
            if text:
                macro_parts.append(text)
            for anc in _parse_concept_list(meta.get("main_entities") or meta.get("anchor_nodes")):
                anchors.add(anc)
            figures.extend(parse_json_list(meta.get("visual_figures_json")))
        return "\n---\n".join(macro_parts), sorted(anchors), figures

    def _resolve_course_context_meta(self, *, course_id: str = "", target_file: str = "") -> Dict[str, Any]:
        clean_cid = str(course_id or "").strip()
        clean_file = str(target_file or "").strip()
        if not clean_cid and clean_file.startswith("course::"):
            clean_cid = clean_file[len("course::"):].strip()
        course_obj: Optional[Dict[str, Any]] = None
        if clean_cid and self.graph_db is not None and hasattr(self.graph_db, "get_course"):
            try:
                course_obj = self.graph_db.get_course(clean_cid)
            except Exception:
                course_obj = None
        elif clean_file and self.graph_db is not None and hasattr(self.graph_db, "find_course_by_doc"):
            try:
                course_obj = self.graph_db.find_course_by_doc(clean_file)
            except Exception:
                course_obj = None

        doc_names: Dict[str, str] = {}
        if isinstance(course_obj, dict) and course_obj.get("course_id"):
            cid = str(course_obj.get("course_id") or "")
            c_title = str(course_obj.get("title") or "").strip()
            raw_docs = [d for d in (course_obj.get("documents") or []) if isinstance(d, dict) and d.get("doc_id")]
            doc_ids = [str(d["doc_id"]) for d in raw_docs]
            for d in raw_docs:
                did = str(d["doc_id"])
                doc_names[did] = str(d.get("display_name") or did).strip()
            return {
                "course_id": cid,
                "course_title": c_title,
                "doc_ids": doc_ids,
                "doc_names": doc_names,
            }

        fallback_docs = [clean_file] if clean_file else []
        return {
            "course_id": clean_cid,
            "course_title": "",
            "doc_ids": fallback_docs,
            "doc_names": ({clean_file: clean_file} if clean_file else {}),
        }

    def _format_source_label(self, doc_id: str) -> str:
        clean = str(doc_id or "").strip()
        if not clean:
            return ""
        if self.graph_db is not None and hasattr(self.graph_db, "format_source_label"):
            try:
                lbl = str(self.graph_db.format_source_label(clean) or "").strip()
                if lbl:
                    return lbl
            except Exception:
                pass
        return clean

    def _collect_course_badges(self, doc_ids: List[str]) -> tuple[Dict[str, str], List[Dict[str, str]]]:
        source_labels: Dict[str, str] = {}
        matched_courses: List[Dict[str, str]] = []
        seen_cids = set()
        for did in doc_ids:
            clean = str(did or "").strip()
            if not clean:
                continue
            source_labels[clean] = self._format_source_label(clean)
            if self.graph_db is not None and hasattr(self.graph_db, "find_course_by_doc"):
                try:
                    c = self.graph_db.find_course_by_doc(clean)
                except Exception:
                    c = None
                if isinstance(c, dict) and c.get("course_id"):
                    cid = str(c["course_id"])
                    if cid not in seen_cids:
                        seen_cids.add(cid)
                        doc_entry = next(
                            (d for d in (c.get("documents") or []) if isinstance(d, dict) and d.get("doc_id") == clean),
                            {},
                        )
                        matched_courses.append({
                            "course_id": cid,
                            "title": str(c.get("title") or clean),
                            "doc_id": clean,
                            "display_name": str(doc_entry.get("display_name") or source_labels[clean]),
                        })
        return source_labels, matched_courses

    def _probe_across_files(self, query: str, doc_ids: List[str], *, limit: int = 5) -> List[Dict[str, Any]]:
        clean_docs = [str(d or "").strip() for d in (doc_ids or []) if str(d or "").strip()]
        if not clean_docs:
            return []
        if len(clean_docs) == 1:
            did = clean_docs[0]
            hits = self._probe_sections_fast(query, target_file=did, limit=limit)
            if not hits and self.vector_db is not None and hasattr(self.vector_db, "search_candidates_and_fetch_parent"):
                try:
                    hits = self.vector_db.search_candidates_and_fetch_parent(
                        query=query,
                        llm_service=self.llm_service,
                        target_file=did,
                    ) or []
                except Exception:
                    hits = []
            out: List[Dict[str, Any]] = []
            for h in (hits or []):
                if not isinstance(h, dict):
                    continue
                hc = dict(h)
                if not str(hc.get("source") or (hc.get("metadata") or {}).get("source") or "").strip():
                    hc["source"] = did
                out.append(hc)
            return out

        collected: List[Dict[str, Any]] = []
        seen = set()
        per_file = max(2, min(4, limit))
        for did in clean_docs:
            f_hits = self._probe_sections_fast(query, target_file=did, limit=per_file)
            if not f_hits and self.vector_db is not None and hasattr(self.vector_db, "search_candidates_and_fetch_parent"):
                try:
                    f_hits = self.vector_db.search_candidates_and_fetch_parent(
                        query=query,
                        llm_service=self.llm_service,
                        target_file=did,
                    ) or []
                except Exception:
                    f_hits = []
            for h in (f_hits or []):
                if not isinstance(h, dict):
                    continue
                hc = dict(h)
                meta = hc.get("metadata") or {}
                src = str(hc.get("source") or meta.get("source") or did).strip() or did
                sec = str(hc.get("section") or meta.get("section") or "").strip()
                txt = str(hc.get("page_content") or "").strip()
                sig = (src, sec, txt[:80])
                if sig in seen:
                    continue
                seen.add(sig)
                hc["source"] = src
                collected.append(hc)
        collected.sort(key=lambda item: float(item.get("score", 0.0) or 0.0), reverse=True)
        return collected[:limit]

    @staticmethod
    def _detect_course_navigation(query: str, courses: List[Dict[str, Any]]) -> Optional[Dict[str, str]]:
        if not has_course_nav_intent(query) or not courses:
            return None
        q_norm = re.sub(r"[^\w\s]", " ", str(query or "").lower()).strip()
        stop_words = {
            "vào", "mở", "chọn", "chuyển", "sang", "học", "bắt", "đầu", "lớp", "môn", "nhé", "đi", "thầy", "giúp", "em",
            "open", "enter", "switch", "to", "go", "study", "course", "the", "a",
        }
        q_tokens = {tok for tok in q_norm.split() if tok and tok not in stop_words}

        best_score = 0.0
        best_course: Optional[Dict[str, Any]] = None
        for c in courses:
            if not isinstance(c, dict):
                continue
            title = str(c.get("title") or "").strip()
            if not title:
                continue
            t_norm = re.sub(r"[^\w\s]", " ", title.lower()).strip()
            if not t_norm:
                continue
            if t_norm in q_norm:
                score = 10.0 + len(t_norm) * 0.01
            else:
                t_tokens = {tok for tok in t_norm.split() if tok and tok not in {"môn", "course"}}
                if not t_tokens or not q_tokens:
                    continue
                overlap = len(q_tokens & t_tokens) / max(len(t_tokens), 1)
                score = overlap if overlap >= 0.6 else 0.0
            if score > best_score:
                best_score = score
                best_course = c
        if best_course is None:
            return None
        docs = [d for d in (best_course.get("documents") or []) if isinstance(d, dict) and d.get("doc_id")]
        first_doc = str(docs[0]["doc_id"]) if docs else ""
        return {
            "course_id": str(best_course.get("course_id") or ""),
            "title": str(best_course.get("title") or ""),
            "doc_id": first_doc,
        }

    def _build_global_hub_digest(self, user_id: str, language: str = "vi") -> tuple[str, List[Dict[str, Any]]]:
        lang = normalize_lang(language)
        if self.graph_db is None or not hasattr(self.graph_db, "list_courses"):
            return "", []
        try:
            courses = list(self.graph_db.list_courses() or [])
        except Exception:
            courses = []
        if not courses:
            return (
                tr(
                    lang,
                    "[GLOBAL COURSE CATALOG & PROGRESS DIGEST]\nHiện tại kho học liệu chưa có môn học nào. Học viên có thể nhấn '+ Tạo môn học' ở bảng bên phải.",
                    "[GLOBAL COURSE CATALOG & PROGRESS DIGEST]\nNo Course Workspaces exist yet. Encourage the learner to click '+ Create course' on the right.",
                ),
                [],
            )

        lines: List[str] = [
            tr(
                lang,
                "[GLOBAL COURSE CATALOG & PROGRESS DIGEST — Danh sách Môn học hiện có]",
                "[GLOBAL COURSE CATALOG & PROGRESS DIGEST — Active Course Workspaces]",
            )
        ]
        for idx, c in enumerate(courses[:20], 1):
            cid = str(c.get("course_id") or "")
            title = str(c.get("title") or cid or "Môn học")
            docs = [d for d in (c.get("documents") or []) if isinstance(d, dict) and d.get("doc_id")]
            doc_ids = [str(d["doc_id"]) for d in docs]
            doc_labels = [str(d.get("display_name") or self._format_source_label(str(d["doc_id"]))) for d in docs]
            pct = 0.0
            learned = 0
            total = 0
            if doc_ids and hasattr(self.graph_db, "get_multi_file_learning_progress"):
                try:
                    p = self.graph_db.get_multi_file_learning_progress(user_id, doc_ids) or {}
                    pct = float(p.get("percent", 0.0) or 0.0)
                    learned = int(p.get("learned", 0) or 0)
                    total = int(p.get("total", 0) or 0)
                except Exception:
                    pass
            due_cnt = 0
            if doc_ids and hasattr(self.graph_db, "get_due_fsrs_cards"):
                try:
                    due_cnt = len(self.graph_db.get_due_fsrs_cards(user_id, allowed_files=doc_ids, limit=100) or [])
                except Exception:
                    due_cnt = 0
            files_str = ", ".join(doc_labels[:4]) if doc_labels else tr(lang, "Chưa có file", "Empty workspace")
            if len(doc_labels) > 4:
                files_str += f" (+{len(doc_labels) - 4})"
            proj_suffix = ""
            raw_pstates = c.get("project_states")
            raw_ps = (
                raw_pstates.get(user_id)
                if isinstance(raw_pstates, dict) and isinstance(raw_pstates.get(user_id), dict)
                else (c.get("project_state") if isinstance(c.get("project_state"), dict) else None)
            )
            if isinstance(raw_ps, dict) and isinstance(raw_ps.get("workspace"), dict):
                pws = raw_ps["workspace"]
                ptitle = str(pws.get("title") or "").strip()
                pms = [m for m in (pws.get("milestones") or []) if isinstance(m, dict)]
                p_done = sum(1 for m in pms if str(m.get("status") or "") == "completed")
                p_pct = float(pws.get("completion_percent", 0.0) or 0.0)
                p_state_lbl = (
                    tr(lang, "Đang mở", "Active")
                    if raw_ps.get("enabled")
                    else (tr(lang, "Đóng băng", "Frozen") if raw_ps.get("frozen") else tr(lang, "Tắt", "Off"))
                )
                if ptitle:
                    proj_suffix = tr(
                        lang,
                        f" | Project: \"{ptitle}\" ({p_state_lbl}, {p_done}/{len(pms)} mốc · {p_pct:.0f}%)",
                        f" | Project: \"{ptitle}\" ({p_state_lbl}, {p_done}/{len(pms)} milestones · {p_pct:.0f}%)",
                    )
            lines.append(
                f"{idx}. **{title}** (ID: `{cid}`, {len(doc_ids)} file: {files_str}) — "
                + tr(
                    lang,
                    f"Tiến độ: {learned}/{total} khái niệm ({pct:.0f}%), Thẻ FSRS cần ôn: {due_cnt}",
                    f"Mastery: {learned}/{total} concepts ({pct:.0f}%), FSRS due: {due_cnt}",
                )
                + proj_suffix
            )
        return "\n".join(lines), courses

    def _build_course_trunk_digest(
        self,
        user_id: str,
        target_file: str,
        language: str = "vi",
        course_id: str = "",
    ) -> str:
        if (not target_file and not course_id) or self.graph_db is None:
            return ""
        lang = normalize_lang(language)
        cmeta = self._resolve_course_context_meta(course_id=course_id, target_file=target_file)
        doc_ids = cmeta["doc_ids"]
        c_title = cmeta["course_title"]
        doc_names = cmeta["doc_names"]
        parts: List[str] = []

        if c_title:
            if not doc_ids:
                return tr(
                    lang,
                    f"[Môn học Workspace: {c_title}]\nMôn học này vừa được tạo và hiện chưa có file tài liệu nào. Hãy nhắc học viên nhấn '+ Thêm file' ở bảng bên phải để nạp bài giảng/giáo trình vào môn.",
                    f"[Course Workspace: {c_title}]\nThis workspace has no files yet. Invite the learner to click '+ Add files' on the right panel.",
                )
            file_lines: List[str] = []
            for did in doc_ids:
                disp = doc_names.get(did) or self._format_source_label(did)
                toc_str = ""
                if hasattr(self.graph_db, "get_table_of_contents"):
                    try:
                        toc = self.graph_db.get_table_of_contents(did) or {}
                        chaps = [str(k) for k in list(toc.keys())[:4]]
                        if chaps:
                            toc_str = " · " + ", ".join(chaps)
                    except Exception:
                        pass
                file_lines.append(f"- {disp}{toc_str}")
            parts.append(
                f"[{tr(lang, 'Workspace Môn học', 'Course Workspace')}: {c_title} ({len(doc_ids)} file)]\n"
                + "\n".join(file_lines)
            )
            if hasattr(self.graph_db, "get_multi_file_learning_progress"):
                try:
                    prog = self.graph_db.get_multi_file_learning_progress(user_id, doc_ids) or {}
                    due_n = (
                        len(self.graph_db.get_due_fsrs_cards(user_id, allowed_files=doc_ids, limit=100) or [])
                        if hasattr(self.graph_db, "get_due_fsrs_cards")
                        else 0
                    )
                    parts.append(
                        tr(
                            lang,
                            f"[Tổng quan tiến độ Môn học]: {prog.get('learned', 0)}/{prog.get('total', 0)} khái niệm ({float(prog.get('percent', 0.0) or 0.0):.0f}%), Thẻ FSRS cần ôn: {due_n}",
                            f"[Course Progress Summary]: {prog.get('learned', 0)}/{prog.get('total', 0)} concepts ({float(prog.get('percent', 0.0) or 0.0):.0f}%), FSRS due: {due_n}",
                        )
                    )
                except Exception:
                    pass

        state_docs: List[str] = []
        if cmeta.get("course_id"):
            state_docs.append(f"course::{cmeta['course_id']}")
        for d in doc_ids:
            if d not in state_docs:
                state_docs.append(d)

        if hasattr(self.graph_db, "list_lesson_sessions"):
            p_lines: List[str] = []
            for did in state_docs:
                disp = "Giáo án hợp nhất" if did.startswith("course::") else (doc_names.get(did) or self._format_source_label(did))
                try:
                    parked = self.graph_db.list_lesson_sessions(user_id, did) or []
                    if isinstance(parked, list):
                        for p in parked[:3]:
                            if isinstance(p, dict) and p.get("section"):
                                prefix = f"{disp} · " if len(state_docs) > 1 else ""
                                p_lines.append(
                                    tr(
                                        lang,
                                        f"- Pop đang mở/tạm dừng: {prefix}{p.get('section')} (Chặng {p.get('current_step_idx', 1)}/{p.get('total_steps', 2)})",
                                        f"- Open/paused Pop: {prefix}{p.get('section')} (Beat {p.get('current_step_idx', 1)}/{p.get('total_steps', 2)})",
                                    )
                                )
                except Exception:
                    pass
            if p_lines:
                hdr = tr(lang, "[Trạng thái Pop mục đang học dở]", "[Active/Paused Section Pop State]")
                parts.append(f"{hdr}\n" + "\n".join(p_lines[:6]))

        if hasattr(self.graph_db, "list_section_handovers"):
            ho_lines: List[str] = []
            for did in state_docs:
                disp = "Giáo án hợp nhất" if did.startswith("course::") else (doc_names.get(did) or self._format_source_label(did))
                try:
                    handovers = self.graph_db.list_section_handovers(user_id, did) or []
                    if isinstance(handovers, list):
                        for h in handovers[-5:]:
                            if isinstance(h, dict) and h.get("from_section"):
                                prefix = f"{disp} · " if len(state_docs) > 1 else ""
                                ho_lines.append(f"- {prefix}{h.get('from_section')}: {str(h.get('summary_text') or '')[:200]}")
                except Exception:
                    pass
            if ho_lines:
                hdr = tr(
                    lang,
                    "[Tóm tắt các mục đã hoàn thành trên Mạch chính]",
                    "[Completed Sections Handover on Course Trunk]",
                )
                parts.append(f"{hdr}\n" + "\n".join(ho_lines[-8:]))

        return "\n\n".join(parts)

    def _resolve_auto_qa_context(
        self,
        *,
        action_mode: str,
        query: str,
        target_file: str,
        target_section: str,
        user_id: str,
        force_tier: Optional[str] = None,
        language: str = "vi",
        course_id: str = "",
    ) -> Dict[str, Any]:
        """Resolve context along a 4-tier ladder: section -> course workspace (multi-file) -> full library / Level 0 hub."""
        lang = normalize_lang(language)
        course_meta = self._resolve_course_context_meta(course_id=course_id, target_file=target_file)
        resolved_cid = course_meta["course_id"]
        course_title = course_meta["course_title"]
        course_doc_ids = list(course_meta["doc_ids"])
        eff_file = str(target_file or (course_doc_ids[0] if course_doc_ids else "") or "").strip()
        is_global_hub = (not resolved_cid and not eff_file and not str(target_section or "").strip())

        def _fetch_scoped_history() -> List[Dict[str, Any]]:
            if self.graph_db is None or not hasattr(self.graph_db, "get_recent_history"):
                return []
            try:
                if is_global_hub:
                    return list(self.graph_db.get_recent_history(user_id, limit=5, global_only=True) or [])
                if resolved_cid:
                    allowed = [f"course::{resolved_cid}", *course_doc_ids]
                    return list(self.graph_db.get_recent_history(user_id, limit=5, allowed_files=allowed) or [])
                if eff_file:
                    return list(self.graph_db.get_recent_history(user_id, limit=5, allowed_files=[eff_file]) or [])
                return list(self.graph_db.get_recent_history(user_id, limit=5) or [])
            except TypeError:
                return list(self.graph_db.get_recent_history(user_id, limit=5) or [])

        cross_course = has_cross_doc_intent(query) or has_cross_course_intent(query)
        workspace_wide = has_whole_doc_intent(query) or has_workspace_wide_intent(query)

        if action_mode == "GLOBAL_QA" and force_tier is None and not is_global_hub and len(course_doc_ids) <= 1 and eff_file and not cross_course:
            ctx = self._retrieve_qa_context(
                action_mode="GLOBAL_QA",
                query=query,
                target_file=eff_file,
                target_section=target_section,
                user_id=user_id,
            )
            ctx["recent_history"] = _fetch_scoped_history()
            trunk_digest = self._build_course_trunk_digest(user_id, eff_file, language=lang, course_id=resolved_cid)
            if trunk_digest:
                ctx["macro_context"] = (
                    f"{trunk_digest}\n---\n{ctx['macro_context']}"
                    if ctx.get("macro_context")
                    else trunk_digest
                )
            display_scope = course_title or self._format_source_label(eff_file) or eff_file
            ctx["scope_tier"] = "document"
            ctx["scope_label"] = tr(lang, f"Toàn môn: {display_scope}", f"Whole course: {display_scope}")
            ctx["sources"] = course_doc_ids or [eff_file]
            src_labels, matched_courses = self._collect_course_badges(ctx["sources"])
            ctx["source_labels"] = src_labels
            ctx["matched_courses"] = matched_courses
            ctx["matched_sections"] = []
            ctx["course_id"] = resolved_cid
            ctx["effective_file"] = eff_file
            ctx["is_global_hub"] = False
            ctx["navigate_to"] = None
            return ctx

        semantic_mem = self.vector_db.search_semantic_memory(user_id, query, limit=5)
        recent_mem = _fetch_scoped_history()

        if force_tier == "all_docs" or is_global_hub or (force_tier is None and action_mode != "LOCAL_QA" and cross_course):
            tier = "library"
        elif force_tier == "file" or not str(target_section or "").strip():
            tier = "document"
        else:
            tier = "section"

        virtual_slice_keys: set[tuple[str, str]] = set()
        virtual_unit_docs: List[str] = []
        is_virtual_eff = bool(self._virtual_course_id(eff_file))
        if is_virtual_eff and target_section:
            vres = self._resolve_virtual_course_section(eff_file, target_section, user_id=user_id)
            if isinstance(vres, dict) and isinstance(vres.get("unit"), dict):
                for sl in (vres["unit"].get("source_slices") or []):
                    if isinstance(sl, dict) and sl.get("doc_id"):
                        did_s = str(sl["doc_id"]).strip()
                        sec_s = str(sl.get("section") or "").strip()
                        virtual_slice_keys.add((did_s, sec_s))
                        if did_s not in virtual_unit_docs:
                            virtual_unit_docs.append(did_s)

        def _is_in_active_unit(hit: Dict[str, Any]) -> bool:
            h_src = str(hit.get("source") or (hit.get("metadata") or {}).get("source") or eff_file).strip()
            h_sec = str(hit.get("section") or (hit.get("metadata") or {}).get("section") or "").strip()
            if virtual_slice_keys:
                return (h_src, h_sec) in virtual_slice_keys or any(
                    d == h_src and (not s or not h_sec or s == h_sec)
                    for d, s in virtual_slice_keys
                )
            if h_src != eff_file:
                return False
            return not h_sec or h_sec == target_section

        base_unit_sources = virtual_unit_docs if is_virtual_eff else ([eff_file] if eff_file else [])
        macro_parts: List[str] = []
        micro_parts: List[str] = []
        anchors: set[str] = set()
        section_figures: List[Dict[str, Any]] = []
        matched_sections: List[str] = []
        sources: List[str] = list(course_doc_ids) if tier == "document" else list(base_unit_sources or course_doc_ids)
        scope_label = ""
        navigate_to: Optional[Dict[str, str]] = None
        matched_courses_extra: List[Dict[str, str]] = []

        if tier == "section":
            sec_text, sec_anchors, sec_figs = self._collect_section_exact(eff_file, target_section)
            if action_mode == "LOCAL_QA" and not sec_text:
                ctx = self._retrieve_qa_context(
                    action_mode="LOCAL_QA",
                    query=query,
                    target_file=eff_file,
                    target_section=target_section,
                    user_id=user_id,
                )
                ctx["recent_history"] = recent_mem
                ctx["scope_tier"] = "section"
                ctx["scope_label"] = (
                    tr(lang, f"Mục hiện tại: {target_section}", f"Current section: {target_section}")
                    if target_section
                    else tr(lang, "Mục hiện tại", "Current section")
                )
                ctx["sources"] = list(base_unit_sources or course_doc_ids)
                src_labels, matched_courses = self._collect_course_badges(ctx["sources"])
                ctx["source_labels"] = src_labels
                ctx["matched_courses"] = matched_courses
                ctx["matched_sections"] = []
                ctx["course_id"] = resolved_cid
                ctx["effective_file"] = eff_file
                ctx["is_global_hub"] = False
                ctx["navigate_to"] = None
                return ctx

            if sec_text:
                macro_parts.append(f"[Mục đang học: {target_section}]\n{sec_text}")
            anchors.update(sec_anchors)
            section_figures.extend(sec_figs)
            scope_label = (
                tr(lang, f"Mục hiện tại: {target_section}", f"Current section: {target_section}")
                if target_section
                else tr(lang, "Mục hiện tại", "Current section")
            )

            if action_mode == "AUTO_QA":
                hits = self._probe_across_files(query, course_doc_ids or [eff_file], limit=5)
                foreign_hits = [h for h in hits if not _is_in_active_unit(h)]
                threshold = 0.45 if workspace_wide else 0.72
                strong_foreign = [h for h in foreign_hits if float(h.get("score", 0.0) or 0.0) >= threshold][:2]
                if strong_foreign:
                    tier = "document"
                    hit_sources: List[str] = list(base_unit_sources)
                    for fh in strong_foreign:
                        fmeta = fh.get("metadata") or {}
                        fsrc = str(fh.get("source") or fmeta.get("source") or eff_file).strip()
                        fsec = str(fh.get("section") or "").strip()
                        ftext = str(fh.get("page_content") or "").strip()
                        disp_lbl = self._format_source_label(fsrc)
                        if ftext:
                            hdr = f"{disp_lbl} · {fsec}" if fsrc != eff_file and disp_lbl else (fsec or disp_lbl)
                            macro_parts.append(f"[Mở rộng trong môn — {hdr}]\n{ftext[:2500]}")
                        mk = str(fmeta.get("matched_knowledge") or "").strip()
                        if mk:
                            micro_parts.append(mk)
                        anchors.update(_parse_concept_list(fmeta.get("main_entities") or fmeta.get("anchor_nodes")))
                        if fsec and fsec not in matched_sections:
                            matched_sections.append(fsec)
                        if fsrc and fsrc not in hit_sources:
                            hit_sources.append(fsrc)
                    sources = hit_sources
                    scope_label = tr(
                        lang,
                        f"Mở rộng trong môn: {', '.join(matched_sections[:2])}",
                        f"Course expanded: {', '.join(matched_sections[:2])}",
                    )
                elif not sec_text:
                    max_ws_score = max((float(h.get("score", 0.0) or 0.0) for h in hits), default=0.0)
                    if max_ws_score < 0.45:
                        lib_probe = self._probe_sections_fast(query, target_file="", limit=4)
                        course_set = set(course_doc_ids)
                        ext = [
                            h for h in lib_probe
                            if isinstance(h, dict)
                            and str(h.get("source") or (h.get("metadata") or {}).get("source") or "").strip() not in course_set
                            and float(h.get("score", 0.0) or 0.0) >= 0.58
                        ]
                        if ext:
                            tier = "library"

        if tier == "document":
            if target_section and not macro_parts and eff_file:
                sec_text, sec_anchors, sec_figs = self._collect_section_exact(eff_file, target_section)
                if sec_text:
                    macro_parts.append(f"[Mục đang học: {target_section}]\n{sec_text[:2000]}")
                anchors.update(sec_anchors)
                section_figures.extend(sec_figs)

            hits = self._probe_across_files(query, course_doc_ids, limit=5) if course_doc_ids else []
            extra_hits = [h for h in hits if not target_section or not _is_in_active_unit(h)]
            chosen = extra_hits[:3] if extra_hits else hits[:3]
            in_course_max = max((float(h.get("score", 0.0) or 0.0) for h in chosen), default=0.0)

            escalated_to_library = False
            if action_mode == "AUTO_QA":
                if force_tier == "file" and not extra_hits:
                    escalated_to_library = True
                elif not chosen or in_course_max < 0.45:
                    lib_probe = self._probe_sections_fast(query, target_file="", limit=4)
                    course_set = set(course_doc_ids)
                    ext = [
                        h for h in lib_probe
                        if isinstance(h, dict)
                        and str(h.get("source") or (h.get("metadata") or {}).get("source") or "").strip() not in course_set
                        and float(h.get("score", 0.0) or 0.0) >= 0.58
                    ]
                    if ext:
                        escalated_to_library = True

            if escalated_to_library:
                tier = "library"
            else:
                doc_sources: List[str] = []
                for dh in chosen:
                    dmeta = dh.get("metadata") or {}
                    dsrc = str(dh.get("source") or dmeta.get("source") or eff_file).strip()
                    dsec = str(dh.get("section") or dmeta.get("section") or "").strip()
                    dtext = str(dh.get("page_content") or "").strip()
                    disp_lbl = self._format_source_label(dsrc) if dsrc else ""
                    if dtext:
                        hdr = f"{disp_lbl} · {dsec}" if (disp_lbl and dsec and disp_lbl != dsec) else (dsec or disp_lbl or course_title or eff_file)
                        macro_parts.append(f"[{hdr}]\n{dtext[:2500]}")
                    mk = str(dmeta.get("matched_knowledge") or "").strip()
                    if mk:
                        micro_parts.append(mk)
                    anchors.update(_parse_concept_list(dmeta.get("main_entities") or dmeta.get("anchor_nodes")))
                    section_figures.extend(parse_json_list(dmeta.get("visual_figures_json")))
                    if dsec and dsec not in matched_sections:
                        matched_sections.append(dsec)
                    if dsrc and dsrc not in doc_sources:
                        doc_sources.append(dsrc)
                if doc_sources:
                    sources = doc_sources
                elif course_doc_ids:
                    sources = list(course_doc_ids)
                base_title = course_title or self._format_source_label(eff_file) or eff_file
                if matched_sections and target_section:
                    scope_label = tr(
                        lang,
                        f"Mở rộng trong môn: {', '.join(matched_sections[:2])}",
                        f"Course expanded: {', '.join(matched_sections[:2])}",
                    )
                else:
                    scope_label = tr(lang, f"Workspace môn: {base_title}", f"Course workspace: {base_title}")

        if tier == "library":
            catalog_digest = ""
            catalog_courses: List[Dict[str, Any]] = []
            if is_global_hub:
                catalog_digest, catalog_courses = self._build_global_hub_digest(user_id, language=lang)
                navigate_to = self._detect_course_navigation(query, catalog_courses)
                if navigate_to and navigate_to.get("course_id"):
                    matched_courses_extra.append({
                        "course_id": navigate_to["course_id"],
                        "title": navigate_to["title"],
                        "doc_id": navigate_to.get("doc_id", ""),
                        "display_name": navigate_to["title"],
                    })

            lib_hits = self._probe_sections_fast(query, target_file="", limit=5)
            if not lib_hits and hasattr(self.vector_db, "search_candidates_and_fetch_parent"):
                lib_hits = self.vector_db.search_candidates_and_fetch_parent(
                    query=query,
                    llm_service=self.llm_service,
                    target_file="",
                ) or []
            lib_hits = [h for h in lib_hits if isinstance(h, dict)]
            lib_sources: List[str] = []
            lib_labels: List[str] = []
            for lh in lib_hits[:4]:
                lmeta = lh.get("metadata") or {}
                lsrc = str(lh.get("source") or lmeta.get("source") or "").strip()
                lsec = str(lh.get("section") or lmeta.get("section") or "").strip()
                ltext = str(lh.get("page_content") or "").strip()
                readable = self._format_source_label(lsrc) if lsrc else ""
                if ltext:
                    hdr = f"{readable} · {lsec}" if readable and lsec else (readable or lsec or tr(lang, "Kho học liệu", "Library"))
                    macro_parts.append(f"[{hdr}]\n{ltext[:2200]}")
                mk = str(lmeta.get("matched_knowledge") or "").strip()
                if mk:
                    micro_parts.append(mk)
                anchors.update(_parse_concept_list(lmeta.get("main_entities") or lmeta.get("anchor_nodes")))
                if lsrc and lsrc not in lib_sources:
                    lib_sources.append(lsrc)
                if readable and readable not in lib_labels:
                    lib_labels.append(readable)
                if lsec and lsec not in matched_sections:
                    matched_sections.append(lsec)
            if is_global_hub and catalog_digest:
                macro_parts.insert(0, catalog_digest)
            if lib_sources:
                sources = lib_sources
                prefix_lbl = tr(lang, "Sảnh chính · Liên môn", "Course Hub · Cross-course") if is_global_hub else tr(lang, "Liên môn · Mở rộng", "Cross-course · Expanded")
                scope_label = f"{prefix_lbl}: {', '.join(lib_labels[:2])}"
            else:
                scope_label = tr(lang, "Sảnh chính · Cố vấn đa môn", "Level 0 · Global Study Advisor") if is_global_hub else tr(lang, "Liên môn · Toàn kho", "All courses")

        anchor_list = sorted(anchors)
        search_mode = "semi_search" if tier == "section" else "search"
        graph_data = self.graph_db.get_graph_context(anchor_list, search_mode=search_mode) if anchor_list else []
        if tier in {"document", "library"} and not is_global_hub and (eff_file or resolved_cid):
            trunk_digest = self._build_course_trunk_digest(user_id, eff_file, language=lang, course_id=resolved_cid)
            if trunk_digest:
                macro_parts.insert(0, trunk_digest)

        source_labels, matched_courses = self._collect_course_badges(sources)
        seen_mc = {m["course_id"] for m in matched_courses if m.get("course_id")}
        for extra_mc in matched_courses_extra:
            if extra_mc.get("course_id") and extra_mc["course_id"] not in seen_mc:
                seen_mc.add(extra_mc["course_id"])
                matched_courses.append(extra_mc)

        return {
            "semantic_memory": semantic_mem,
            "recent_history": recent_mem,
            "anchor_nodes": anchor_list,
            "macro_context": "\n---\n".join(macro_parts),
            "micro_context": "\n---\n".join(micro_parts),
            "section_figures": section_figures,
            "graph_data": graph_data,
            "scope_tier": tier,
            "scope_label": scope_label,
            "sources": sources,
            "source_labels": source_labels,
            "matched_courses": matched_courses,
            "matched_sections": matched_sections,
            "course_id": resolved_cid,
            "effective_file": eff_file,
            "is_global_hub": is_global_hub,
            "navigate_to": navigate_to,
        }

    def _persist_qa_turn(
        self,
        *,
        user_id: str,
        turn_id: str,
        query: str,
        answer: str,
        concept_ids: List[str],
        target_file: str,
        target_section: str,
    ) -> None:
        try:
            summary = self.support_agent.summarize_turn(query, answer)
            self.vector_db.upsert_user_memory(user_id, turn_id, query, answer, summary)
            self.graph_db.save_chat_turn(
                user_id=user_id,
                turn_id=turn_id,
                query=query,
                raw_answer=answer,
                summary=summary,
                concept_ids=concept_ids,
                target_file=target_file,
                target_section=target_section,
            )
        except Exception as exc:
            print(f"[!] Background memory persistence warning: {exc}")

    def stream_qa_action(
        self,
        *,
        action_mode: str,
        query: str,
        target_file: str = "",
        target_section: str = "",
        user_id: str = "guest_01",
        annotated_image_b64: str = "",
        figure_id: str = "",
        widget_state: Optional[Dict[str, Any]] = None,
        board_context: Optional[Dict[str, Any]] = None,
        focused_element_id: str = "",
        cancel_event: Any = None,
        language: str = "",
        course_id: str = "",
        playhead_commit: Optional[Dict[str, Any]] = None,
        workspace_telemetry: Optional[Dict[str, Any]] = None,
    ) -> Iterable[Dict[str, Any]]:
        """Stream Q&A across AUTO_QA, GLOBAL_QA, LOCAL_QA, and Call-Stack side frame, then persist memory in background."""
        resolved_lang = self._resolve_lang(user_id, language)
        eff_qa_lang = resolve_qa_response_lang(query, resolved_lang)
        if (
            action_mode in ["AUTO_QA", "LOCAL_QA"]
            and target_file
            and target_section
            and self.multi_agent_runtime is not None
            and hasattr(self.multi_agent_runtime, "get_active_session")
            and hasattr(self.multi_agent_runtime, "stream_ask_in_side_frame")
        ):
            active_sess = self.multi_agent_runtime.get_active_session(
                user_id=user_id,
                target_file=target_file,
                target_section=target_section,
            )
            if isinstance(active_sess, dict):
                side_kw: Dict[str, Any] = {
                    "user_id": user_id,
                    "target_file": target_file,
                    "target_section": target_section,
                    "query": query,
                    "annotated_image_b64": annotated_image_b64,
                    "figure_id": figure_id,
                    "focused_element_id": focused_element_id,
                    "widget_state": widget_state,
                    "board_context": board_context,
                    "cancel_event": cancel_event,
                }
                if resolved_lang != "vi":
                    side_kw["language"] = resolved_lang
                if playhead_commit:
                    side_kw["playhead_commit"] = playhead_commit
                side_cid = (
                    self._resolve_course_id_hint(course_id=course_id, target_file=target_file)
                    or self._resolve_course_id_from_session(active_sess)
                )
                side_telemetry = _scope_telemetry_for_course(workspace_telemetry, side_cid)
                if side_telemetry:
                    side_kw["workspace_telemetry"] = side_telemetry
                try:
                    yield from self.multi_agent_runtime.stream_ask_in_side_frame(**side_kw)
                except TypeError:
                    side_kw.pop("language", None)
                    side_kw.pop("playhead_commit", None)
                    side_kw.pop("workspace_telemetry", None)
                    yield from self.multi_agent_runtime.stream_ask_in_side_frame(**side_kw)
                return

        yield {
            "type": "status",
            "agent": "support",
            "message": tr(
                eff_qa_lang,
                "Thầy đang tổng hợp ngữ cảnh & trả lời...",
                "Synthesizing context & preparing answer...",
            ),
        }
        ctx = self._resolve_auto_qa_context(
            action_mode=action_mode,
            query=query,
            target_file=target_file,
            target_section=target_section,
            user_id=user_id,
            language=resolved_lang,
            course_id=course_id,
        )

        is_global_hub = bool(ctx.get("is_global_hub"))
        is_course_trunk = is_global_hub or not str(target_section or "").strip()
        if is_course_trunk:
            board_context = None
            focused_element_id = ""
        initial_board = (
            copy.deepcopy(board_context)
            if not is_course_trunk and isinstance(board_context, dict) and board_context.get("sheets")
            else None
        )
        current_board = copy.deepcopy(initial_board)
        pending_auto_sheet = (
            None
            if is_course_trunk
            else self._prepare_auto_topic_sheet(current_board, query, focused_element_id, language=eff_qa_lang)
        )
        emitted_auto_sheet: Optional[Dict[str, Any]] = None
        final_answer = ""
        verified_concepts: List[str] = []
        board_actions: List[Dict[str, Any]] = []
        visual_actions: List[Dict[str, Any]] = []
        ui_actions: List[Dict[str, Any]] = []
        default_sheet_title = target_section or tr(eff_qa_lang, "Tờ nháp 1", "Sheet 1")

        def _consume_stream(active_ctx: Dict[str, Any], allow_esc: bool):
            nonlocal current_board, final_answer, verified_concepts, board_actions, pending_auto_sheet, emitted_auto_sheet
            escalate_req: Optional[Dict[str, Any]] = None
            pass1_prose_chars = 0
            pending_pass1_ui: List[Dict[str, Any]] = []
            eff_cid = str(course_id or active_ctx.get("course_id") or "").strip() or self._resolve_course_id_hint(
                target_file=target_file,
            )
            scoped_telemetry = _scope_telemetry_for_course(workspace_telemetry, eff_cid)

            def _flush_qa_pending_ui():
                flushed: List[Dict[str, Any]] = []
                while pending_pass1_ui:
                    raw_ev = pending_pass1_ui.pop(0)
                    raw_ui = raw_ev.get("ui_action") if isinstance(raw_ev.get("ui_action"), dict) else raw_ev
                    norm_ui = normalize_ui_action(
                        raw_ui,
                        idx=len(ui_actions) + 1,
                        workspace_telemetry=scoped_telemetry,
                        board_context=current_board,
                    )
                    if norm_ui is not None:
                        ui_actions.append(norm_ui)
                        flushed.append({"type": "ui_action", "agent": "professor", **norm_ui})
                return flushed

            stream_kw: Dict[str, Any] = {
                "query": query,
                "semantic_memory": active_ctx["semantic_memory"],
                "recent_history": active_ctx["recent_history"],
                "graph_context": active_ctx["graph_data"],
                "macro_context": active_ctx["macro_context"],
                "micro_context": active_ctx["micro_context"],
                "annotated_image_b64": annotated_image_b64,
                "figure_id": figure_id,
                "widget_state": widget_state,
                "visual_figures": active_ctx["section_figures"],
                "board_context": current_board,
                "focused_element_id": focused_element_id,
                "cancel_event": cancel_event,
                "allow_escalate": allow_esc,
                "current_scope_tier": active_ctx.get("scope_tier", "section"),
                "is_course_trunk": is_course_trunk,
                "target_file": target_file,
                "target_section": target_section,
                "user_id": user_id,
            }
            if resolved_lang != "vi":
                stream_kw["language"] = resolved_lang
            if eff_cid:
                stream_kw["course_id"] = eff_cid
            if scoped_telemetry:
                stream_kw["workspace_telemetry"] = scoped_telemetry
            stream_disc_prof = self._resolve_course_discipline_profile(
                course_id=eff_cid,
                target_file=target_file,
                workspace_telemetry=scoped_telemetry,
            )
            if stream_disc_prof:
                stream_kw["discipline_profile"] = stream_disc_prof
            if not active_ctx.get("is_global_hub"):
                stream_proj_ctx = build_project_studio_context(
                    self.graph_db,
                    user_id=user_id,
                    course_id=eff_cid,
                    target_file=target_file,
                    target_section=target_section,
                    workspace_telemetry=scoped_telemetry,
                )
                if stream_proj_ctx:
                    stream_kw["project_context"] = stream_proj_ctx
            try:
                stream_iter = self.support_agent.stream_answer(**stream_kw)
            except TypeError:
                stream_kw.pop("language", None)
                stream_kw.pop("course_id", None)
                stream_kw.pop("workspace_telemetry", None)
                stream_kw.pop("discipline_profile", None)
                stream_kw.pop("project_context", None)
                stream_iter = self.support_agent.stream_answer(**stream_kw)
            for ev in stream_iter:
                ev_type = ev.get("type")
                if ev_type == "escalate_global":
                    pending_pass1_ui.clear()
                    ui_actions.clear()
                    escalate_req = ev.get("escalate_global") or {"query": query, "scope": "file"}
                    break
                if ev_type == "status" and ev.get("message"):
                    yield {"type": "status", "agent": "professor", "message": ev["message"]}
                elif ev_type == "token_delta":
                    pass1_prose_chars += len(str(ev.get("content") or "").strip())
                    if allow_esc and pass1_prose_chars > 24 and pending_pass1_ui:
                        yield from _flush_qa_pending_ui()
                    yield {"type": "token_delta", "agent": "professor", "content": ev["content"]}
                elif ev_type == "board_action":
                    act = ev["board_action"]
                    if pending_auto_sheet is not None:
                        if act.get("op") != "new_sheet":
                            emitted_auto_sheet = pending_auto_sheet
                            board_actions.append(emitted_auto_sheet)
                            current_board = apply_board_actions(
                                current_board,
                                [emitted_auto_sheet],
                                default_title=default_sheet_title,
                            )
                            yield {
                                "type": "board_action",
                                "agent": "professor",
                                "board_action": emitted_auto_sheet,
                                "board_state": current_board,
                            }
                        pending_auto_sheet = None
                    board_actions.append(act)
                    current_board = apply_board_actions(
                        current_board,
                        [act],
                        default_title=default_sheet_title,
                    )
                    yield {
                        "type": "board_action",
                        "agent": "professor",
                        "board_action": act,
                        "board_state": current_board,
                    }
                elif ev_type == "visual_action":
                    visual_actions.append(ev["visual_action"])
                    yield {"type": "visual_action", "agent": "professor", "visual_action": ev["visual_action"]}
                elif ev_type == "ui_action":
                    if allow_esc and pass1_prose_chars <= 24:
                        pending_pass1_ui.append(ev)
                    else:
                        raw_ui = ev.get("ui_action") if isinstance(ev.get("ui_action"), dict) else ev
                        norm_ui = normalize_ui_action(
                            raw_ui,
                            idx=len(ui_actions) + 1,
                            workspace_telemetry=scoped_telemetry,
                            board_context=current_board,
                        )
                        if norm_ui is not None:
                            ui_actions.append(norm_ui)
                            yield {"type": "ui_action", "agent": "professor", **norm_ui}
                elif ev_type == "answer_done":
                    if pending_pass1_ui:
                        yield from _flush_qa_pending_ui()
                    final_answer = str(ev.get("content") or "")
                    verified_concepts = _parse_concept_list(ev.get("verified_concepts"))
                    done_actions = ev.get("board_actions")
                    if isinstance(done_actions, list) and done_actions:
                        reconciled = list(done_actions)
                        if emitted_auto_sheet is not None and reconciled[0].get("op") != "new_sheet":
                            reconciled.insert(0, emitted_auto_sheet)
                        board_actions = reconciled
                        current_board = apply_board_actions(
                            initial_board,
                            board_actions,
                            default_title=default_sheet_title,
                        )
            if escalate_req is None and pending_pass1_ui:
                yield from _flush_qa_pending_ui()
            return escalate_req

        active_ctx = ctx
        if hasattr(self.support_agent, "stream_answer"):
            allow_esc = action_mode == "AUTO_QA" and ctx.get("scope_tier") in {"section", "document"}
            gen = _consume_stream(active_ctx, allow_esc)
            try:
                while True:
                    yield next(gen)
            except StopIteration as stop:
                esc_req = stop.value
            if esc_req:
                next_force = (
                    "all_docs"
                    if esc_req.get("scope") == "all_docs" or active_ctx.get("scope_tier") == "document"
                    else "file"
                )
                status_msg = (
                    tr(eff_qa_lang, "Đang mở rộng tra cứu toàn tài liệu...", "Expanding lookup across whole document...")
                    if next_force == "file"
                    else tr(eff_qa_lang, "Đang tra cứu mở rộng xuyên kho học liệu...", "Expanding lookup across all study materials...")
                )
                yield {"type": "status", "agent": "professor", "message": status_msg}
                active_ctx = self._resolve_auto_qa_context(
                    action_mode=action_mode,
                    query=str(esc_req.get("query") or query),
                    target_file=target_file,
                    target_section=target_section,
                    user_id=user_id,
                    force_tier=next_force,
                    language=resolved_lang,
                    course_id=course_id,
                )
                yield from _consume_stream(active_ctx, False)
        else:
            eff_cid = str(course_id or active_ctx.get("course_id") or "").strip() or self._resolve_course_id_hint(
                target_file=target_file,
            )
            scoped_telemetry = _scope_telemetry_for_course(workspace_telemetry, eff_cid)
            route_kw: Dict[str, Any] = {
                "query": query,
                "semantic_memory": active_ctx["semantic_memory"],
                "recent_history": active_ctx["recent_history"],
                "graph_context": active_ctx["graph_data"],
                "macro_context": active_ctx["macro_context"],
                "micro_context": active_ctx["micro_context"],
                "is_course_trunk": is_course_trunk,
            }
            if active_ctx.get("is_global_hub"):
                route_kw["is_global_hub"] = True
            if resolved_lang != "vi":
                route_kw["language"] = resolved_lang
            if eff_cid:
                route_kw["course_id"] = eff_cid
            if scoped_telemetry:
                route_kw["workspace_telemetry"] = scoped_telemetry
            route_disc_prof = self._resolve_course_discipline_profile(
                course_id=eff_cid,
                target_file=target_file,
                workspace_telemetry=scoped_telemetry,
            )
            if route_disc_prof:
                route_kw["discipline_profile"] = route_disc_prof
            if not active_ctx.get("is_global_hub"):
                route_proj_ctx = build_project_studio_context(
                    self.graph_db,
                    user_id=user_id,
                    course_id=eff_cid,
                    target_file=target_file,
                    target_section=target_section,
                    workspace_telemetry=scoped_telemetry,
                )
                if route_proj_ctx:
                    route_kw["project_context"] = route_proj_ctx
            try:
                res = self.support_agent.route_and_answer(**route_kw)
            except TypeError:
                route_kw.pop("language", None)
                route_kw.pop("is_global_hub", None)
                route_kw.pop("is_course_trunk", None)
                route_kw.pop("course_id", None)
                route_kw.pop("workspace_telemetry", None)
                route_kw.pop("discipline_profile", None)
                route_kw.pop("project_context", None)
                res = self.support_agent.route_and_answer(**route_kw)
            final_answer = str(res.get("response") or "")
            verified_concepts = _parse_concept_list(res.get("verified_concepts"))
            for raw_ui in (res.get("ui_actions") or []):
                norm_ui = normalize_ui_action(
                    raw_ui,
                    idx=len(ui_actions) + 1,
                    workspace_telemetry=scoped_telemetry,
                    board_context=current_board,
                )
                if norm_ui is not None:
                    ui_actions.append(norm_ui)
                    yield {"type": "ui_action", "agent": "professor", **norm_ui}
            if final_answer:
                yield {"type": "token_delta", "agent": "professor", "content": final_answer}

        anchor_nodes = active_ctx["anchor_nodes"]
        if verified_concepts and self.graph_db is not None:
            for cid in verified_concepts:
                try:
                    self.graph_db.mark_concept_as_learned(cid, user_id=user_id)
                except Exception as exc:
                    print(f"[!] Failed to sync verified concept '{cid}': {exc}")

        resolved_cid = str(active_ctx.get("course_id") or "").strip()
        eff_file = str(active_ctx.get("effective_file") or target_file or "").strip()
        final_global_hub = bool(active_ctx.get("is_global_hub"))
        is_course_scope = (not final_global_hub) and (active_ctx.get("scope_tier") in {"document", "library"} or not target_section)
        if final_global_hub:
            persisted_file = ""
            persisted_section = ""
            frame_tier = "global"
        elif is_course_scope:
            persisted_file = f"course::{resolved_cid}" if resolved_cid else eff_file
            persisted_section = ""
            frame_tier = "course"
        else:
            persisted_file = eff_file
            persisted_section = target_section
            frame_tier = "section"

        payload: Dict[str, Any] = {
            "type": "final",
            "agent": "professor",
            "content": final_answer,
            "sources": active_ctx.get("sources") or ([eff_file] if eff_file else []),
            "source_labels": active_ctx.get("source_labels", {}),
            "matched_courses": active_ctx.get("matched_courses", []),
            "course_id": resolved_cid,
            "anchor_nodes": anchor_nodes,
            "scope_tier": active_ctx.get("scope_tier", "section"),
            "scope_label": active_ctx.get("scope_label", ""),
            "matched_sections": active_ctx.get("matched_sections", []),
            "frame_tier": frame_tier,
        }
        if active_ctx.get("navigate_to"):
            payload["navigate_to"] = active_ctx["navigate_to"]
        if is_course_scope and target_section:
            payload["delegated_from_section"] = target_section
        if verified_concepts:
            payload["verified_concepts"] = verified_concepts
        if visual_actions:
            payload["visual_actions"] = visual_actions
        if board_actions:
            payload["board_actions"] = board_actions
        if ui_actions:
            payload["ui_actions"] = ui_actions
        if current_board is not None:
            payload["board_state"] = current_board

        turn_id = str(uuid.uuid4())
        concept_ids = list(dict.fromkeys([*anchor_nodes, *verified_concepts]))
        self._persist_qa_turn(
            user_id=user_id,
            turn_id=turn_id,
            query=query,
            answer=final_answer,
            concept_ids=concept_ids,
            target_file=persisted_file,
            target_section=persisted_section,
        )
        yield payload

    def inspect_section_prerequisites(
        self,
        user_id: str,
        target_file: str,
        target_section: str,
    ) -> Dict[str, Any]:
        """Inspect learned vs. unlearned prerequisites in Neo4j for a target section."""
        concepts: List[str] = []
        if target_file:
            if self._virtual_course_id(target_file):
                virtual_resolved = self._resolve_virtual_course_section(target_file, target_section, user_id=user_id)
                if virtual_resolved and isinstance(virtual_resolved.get("composed"), dict):
                    comp = virtual_resolved["composed"]
                    concepts.extend(comp.get("main_entities") or [])
                    concepts.extend(comp.get("anchor_nodes") or [])
            elif self.vector_db is not None:
                try:
                    records = self.vector_db.get_section_exact(target_file, target_section) or []
                    for rec in records:
                        meta = rec.get("metadata", {}) if isinstance(rec, dict) else {}
                        if meta.get("type") == "curriculum_group":
                            continue
                        concepts.extend(_parse_concept_list(meta.get("main_entities")))
                        concepts.extend(_parse_concept_list(meta.get("anchor_nodes")))
                except Exception as exc:
                    print(f"[!] Prerequisite section lookup failed: {exc}")

        unique_concepts = list(dict.fromkeys(concepts))
        learned: List[str] = []
        unlearned: List[str] = []

        if self.graph_db is not None and unique_concepts:
            if hasattr(self.graph_db, "get_batch_prerequisites"):
                try:
                    batch_map = self.graph_db.get_batch_prerequisites(unique_concepts, user_id=user_id)
                    for concept in unique_concepts:
                        entry = batch_map.get(concept) or {}
                        learned.extend(entry.get("learned") or [])
                        unlearned.extend(entry.get("unlearned") or [])
                except Exception as exc:
                    print(f"[!] Batch prerequisite check failed: {exc}")
            else:
                for concept in unique_concepts:
                    try:
                        learned.extend(self.graph_db.get_learned_prerequisites(concept, user_id=user_id))
                        unlearned.extend(self.graph_db.get_unlearned_prerequisites(concept, user_id=user_id))
                    except Exception as exc:
                        print(f"[!] Prerequisite graph check failed for '{concept}': {exc}")

        learned_set = sorted(set(learned))
        raw_unlearned = sorted(set(unlearned) - set(learned_set))

        # Filter out concepts taught inside the target section itself or first introduced in LATER sections
        own_lower = {str(c or "").strip().lower() for c in unique_concepts if str(c or "").strip()}
        concept_first_pos: Dict[str, int] = {}
        target_pos: Optional[int] = None
        clean_target_sec = str(target_section or "").strip()

        if target_file and clean_target_sec:
            cid = self._virtual_course_id(target_file)
            if cid and self.graph_db is not None and hasattr(self.graph_db, "get_course_syllabus"):
                try:
                    syl = self.graph_db.get_course_syllabus(cid) or {}
                    units = [u for u in (syl.get("units") or []) if isinstance(u, dict)]
                    for u_idx, u in enumerate(units):
                        u_title = str(u.get("title") or "").strip()
                        slice_secs = {
                            str(sl.get("section") or "").strip()
                            for sl in (u.get("source_slices") or [])
                            if isinstance(sl, dict)
                        }
                        if target_pos is None and (u_title == clean_target_sec or clean_target_sec in slice_secs):
                            target_pos = u_idx
                        for sl in (u.get("source_slices") or []):
                            if not isinstance(sl, dict):
                                continue
                            for ent in (sl.get("main_entities") or []):
                                ek = str(ent or "").strip().lower()
                                if ek and ek not in concept_first_pos:
                                    concept_first_pos[ek] = u_idx
                except Exception:
                    pass
            elif self.vector_db is not None and hasattr(self.vector_db, "get_section_exact"):
                try:
                    all_recs = self.vector_db.get_section_exact(target_file, "") or []
                    ordered_recs = sorted(
                        [r for r in all_recs if isinstance(r, dict) and (r.get("metadata") or {}).get("type") != "curriculum_group"],
                        key=lambda r: int(((r.get("metadata") or {}).get("seq_id", 0) or 0)),
                    )
                    for r_idx, rec in enumerate(ordered_recs):
                        meta = rec.get("metadata") or {}
                        r_sec = str(meta.get("section") or meta.get("Section") or "").strip()
                        if target_pos is None and r_sec == clean_target_sec:
                            target_pos = r_idx
                        for ent in [*_parse_concept_list(meta.get("main_entities")), *_parse_concept_list(meta.get("anchor_nodes"))]:
                            ek = str(ent or "").strip().lower()
                            if ek and ek not in concept_first_pos:
                                concept_first_pos[ek] = r_idx
                except Exception:
                    pass

        unlearned_set = [
            p for p in raw_unlearned
            if str(p or "").strip().lower() not in own_lower
            and not (
                target_pos is not None
                and str(p or "").strip().lower() in concept_first_pos
                and concept_first_pos[str(p or "").strip().lower()] >= target_pos
            )
        ]

        return {
            "target_file": target_file,
            "target_section": target_section,
            "concepts": unique_concepts,
            "learned_prerequisites": learned_set,
            "unlearned_prerequisites": unlearned_set,
        }

    def get_lesson_quiz(
        self,
        target_file: str,
        target_section: str,
        user_id: str = "guest_01",
        language: str = "",
    ) -> tuple[List[Dict], Optional[str]]:
        """
        - Logic: Fetches exact section text and generates MCQ quiz.
        - Returns: (Quiz List, Error Message)
        """
        resolved_lang = self._resolve_lang(user_id, language)
        virtual_resolved = self._resolve_virtual_course_section(target_file, target_section, user_id=user_id)
        if virtual_resolved is not None and isinstance(virtual_resolved.get("composed"), dict):
            composed = virtual_resolved["composed"]
            full_text = str(composed.get("macro_context") or "")
            if not full_text:
                return [], "Lesson content not found in database."
            meta = {
                "main_entities": composed.get("main_entities") or [],
                "anchor_nodes": composed.get("anchor_nodes") or [],
            }
            parsed_figures = list(composed.get("figures") or [])
            parsed_pages = list(composed.get("page_images") or [])
        else:
            section_data = self.vector_db.get_section_exact(target_file, target_section)
            anchor_records = [
                r for r in (section_data or [])
                if r.get("metadata", {}).get("type", "section_anchor") != "curriculum_group"
            ]
            if not anchor_records:
                return [], "Lesson content not found in database."

            full_text = anchor_records[0]["page_content"]
            meta = anchor_records[0].get("metadata", {})
            parsed_figures = meta.get("figures")
            if not parsed_figures and meta.get("visual_figures_json"):
                parsed_figures = parse_json_list(meta.get("visual_figures_json"))
            parsed_pages = meta.get("page_images")
            if not parsed_pages and meta.get("page_images_json"):
                parsed_pages = parse_json_list(meta.get("page_images_json"))
        try:
            step_data = {
                "step_title": target_section,
                "content_focus": full_text[:2000],
                "main_entities": _parse_concept_list(meta.get("main_entities") or meta.get("anchor_nodes")),
                "figures": list(parsed_figures or []),
                "page_images": list(parsed_pages or []),
            }
            quiz_kw: Dict[str, Any] = {
                "user_id": user_id or "guest_01",
                "target_file": target_file,
                "target_section": target_section,
                "step_data": step_data,
                "macro_context": full_text,
                "question_count": 5,
            }
            if resolved_lang != "vi":
                quiz_kw["language"] = resolved_lang
            try:
                quiz_payload = self.multi_agent_runtime.generate_assessment(**quiz_kw)
            except TypeError:
                quiz_kw.pop("language", None)
                quiz_payload = self.multi_agent_runtime.generate_assessment(**quiz_kw)
            if quiz_payload.get("error"):
                return [], quiz_payload["error"]
            return quiz_payload.get("questions", []), None
        except Exception as e:
            return [], f"Engine Error: {str(e)}"

    def grade_lesson_quiz(
        self,
        quiz: List[Dict],
        answers: Dict[str, int],
        user_id: str = "guest_01",
        language: str = "",
    ) -> Dict[str, Any]:
        """Grade a generated quiz and return feedback plus remediation guidance."""
        resolved_lang = self._resolve_lang(user_id, language)
        quiz_payload = {
            "quiz_id": str(uuid.uuid4()),
            "title": "Lesson Assessment",
            "questions": quiz,
            "target_concepts": sorted({q.get("concept_id") for q in quiz if q.get("concept_id")}),
        }
        grade_kw: Dict[str, Any] = {
            "quiz": quiz_payload,
            "answers": answers,
            "user_id": user_id,
        }
        if resolved_lang != "vi":
            grade_kw["language"] = resolved_lang
        try:
            return self.multi_agent_runtime.grade_assessment(**grade_kw)
        except TypeError:
            grade_kw.pop("language", None)
            return self.multi_agent_runtime.grade_assessment(**grade_kw)

    def get_source_briefing(self, target_file: str, language: str = "vi") -> tuple[Dict, Optional[str]]:
        """
        - Logic: Fetches all sections, concatenates them, and generates a global briefing.
        - Returns: (Briefing Dict, Error Message)
        """
        resolved_lang = normalize_lang(language)
        full_content = ""
        cid = self._virtual_course_id(target_file)
        if cid:
            virtual_root = self._resolve_virtual_course_section(target_file, "")
            if virtual_root and isinstance(virtual_root.get("syllabus"), dict):
                builder = self._get_syllabus_builder()
                units = [u for u in (virtual_root["syllabus"].get("units") or []) if isinstance(u, dict)]
                unit_parts: List[str] = []
                for u in units:
                    comp = builder.compose_unit_learning_material(cid, u)
                    body = str(comp.get("macro_context") or "").strip()
                    if body:
                        unit_parts.append(f"## {u.get('title') or 'Unit'}\n{body}")
                full_content = "\n\n".join(unit_parts)
            if not full_content:
                cmeta = self._resolve_course_context_meta(course_id=cid, target_file=target_file)
                fallback_records: List[Dict[str, Any]] = []
                for did in cmeta.get("doc_ids") or []:
                    try:
                        fallback_records.extend(self.vector_db.get_section_exact(did, "") or [])
                    except Exception:
                        pass
                if fallback_records:
                    fallback_records.sort(key=lambda x: (x.get("metadata") or {}).get("seq_id", 0))
                    full_content = "\n\n".join([str(r.get("page_content") or "") for r in fallback_records if r.get("page_content")])
            if not full_content:
                return {}, "No content found for this course."
        else:
            section_records = self.vector_db.get_section_exact(target_file, "")
            if not section_records:
                return {}, "No content found for this file."

            section_records.sort(key=lambda x: x["metadata"].get("seq_id", 0))
            full_content = "\n\n".join([r["page_content"] for r in section_records])
        try:
            if resolved_lang != "vi":
                try:
                    briefing, err = self.llm_service.generate_source_briefing(
                        target_file, full_content, language=resolved_lang
                    )
                except TypeError:
                    briefing, err = self.llm_service.generate_source_briefing(target_file, full_content)
            else:
                briefing, err = self.llm_service.generate_source_briefing(target_file, full_content)
            if err:
                return {}, err
            return briefing, None
        except Exception as e:
            return {}, f"Engine Error: {str(e)}"

    @staticmethod
    def _is_unannotated_student_item(item: Dict[str, Any]) -> bool:
        if not isinstance(item, dict):
            return False
        if item.get("source_kind") != "student" and not str(item.get("id") or "").startswith("stu_"):
            return False
        if item.get("struck_out"):
            return False
        anns = item.get("annotations") or []
        for a in anns:
            if isinstance(a, dict) and a.get("op") in {"emphasize", "strike_out"}:
                return False
        return True

    def observe_student_scratchpad(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        sheet_id: str,
        items: Optional[List[Dict[str, Any]]] = None,
        annotated_image_b64: str = "",
        board_context: Optional[Dict[str, Any]] = None,
        language: str = "",
    ) -> Dict[str, Any]:
        """Silently evaluate newly finished steps/ink on `Nháp của em` / `My Scratchpad` without polluting Left Chat."""
        lang = self._resolve_lang(user_id, language)
        board = copy.deepcopy(board_context) if isinstance(board_context, dict) else {"active_sheet_id": sheet_id, "sheets": []}
        sheet_items: List[Dict[str, Any]] = [dict(it) for it in (items or []) if isinstance(it, dict)]
        if not sheet_items and isinstance(board.get("sheets"), list):
            tgt_sheet = next((s for s in board["sheets"] if isinstance(s, dict) and s.get("sheet_id") == sheet_id), None)
            if isinstance(tgt_sheet, dict):
                sheet_items = [dict(it) for it in (tgt_sheet.get("items") or []) if isinstance(it, dict)]

        unreviewed = [it for it in sheet_items if self._is_unannotated_student_item(it)]
        clean_img = str(annotated_image_b64 or "").strip()
        if not unreviewed and not clean_img:
            return {"board_actions": [], "board_state": board, "has_error": False, "summary_hint": ""}

        verdicts: List[Dict[str, Any]] = []
        ink_hint = ""
        llm = getattr(self.support_agent, "llm", None) if self.support_agent is not None else None
        if llm is None and self.llm_service is not None:
            llm = getattr(self.llm_service, "chat_llm", None) or getattr(self.llm_service, "llm", None)

        sec_text, _, _ = self._collect_section_exact(target_file, target_section)
        target_lang_name = "English" if lang == "en" else "Vietnamese"
        if llm is not None and callable(getattr(llm, "invoke", None)):
            lines_desc = [
                f"- id={it.get('id')}: {it.get('latex') or it.get('text') or it.get('markdown') or ''}"
                for it in unreviewed[-8:]
            ]
            prompt = (
                "You are silently observing a student's personal math scratchpad.\n"
                f"Response Language: {target_lang_name}\n"
                f"Section: {target_section}\n"
                f"Reference Context:\n{(sec_text or '')[:1800]}\n\n"
                "Unreviewed Student Steps:\n"
                + ("\n".join(lines_desc) if lines_desc else "(Pure freehand ink snapshot attached)")
                + "\n\nEvaluate correctness mathematically & conceptually. Output strictly valid JSON:\n"
                f'{{"verdicts":[{{"id":"<item_id>","valid":true|false,"reason":"<6-10 {target_lang_name} words if invalid>","hint":"<1 gentle Socratic {target_lang_name} hint without spoiling answer>","evidence_quote":"<exact verbatim expression substring from the student step if valid=false, else empty string>","concept":"<optional target concept name>"}}],"ink_hint":"<only if pure freehand drawing shows a mistake ({target_lang_name})>"}}'
            )
            try:
                if clean_img:
                    img_url = clean_img if clean_img.startswith("data:image/") else f"data:image/png;base64,{clean_img}"
                    resp = llm.invoke([
                        ("system", f"Quietly grade student scratchpad work in {target_lang_name}. JSON only."),
                        ("human", [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": img_url}}]),
                    ])
                else:
                    resp = llm.invoke(prompt)
                parsed = parse_json_object(clean_think_tags(coerce_text_content(resp)))
                if isinstance(parsed.get("verdicts"), list):
                    verdicts = [v for v in parsed["verdicts"] if isinstance(v, dict)]
                ink_hint = str(parsed.get("ink_hint") or "").strip()
            except Exception:
                verdicts = []

        if not verdicts and unreviewed:
            for it in unreviewed:
                sid = str(it.get("id") or "")
                raw_expr = str(it.get("latex") or it.get("text") or "").strip()
                is_valid = True
                reason = ""
                hint = ""
                chain_parts: List[str] = []
                if "=>" in raw_expr or "\\implies" in raw_expr or "\\iff" in raw_expr:
                    chain_parts = [p.strip() for p in re.split(r"<=>|=>|\\implies|\\iff", raw_expr) if p.strip()]
                elif "=" in raw_expr and raw_expr.count("=") == 1:
                    lhs, rhs = [p.strip() for p in raw_expr.split("=", 1)]
                    # Check pure numeric/constant equality like "2+3=6"
                    if lhs and rhs and not re.search(r"[a-zA-Z\\]", lhs) and not re.search(r"[a-zA-Z\\]", rhs):
                        is_valid = check_math_equivalence(lhs, rhs)
                        if not is_valid:
                            reason = tr(lang, "Tính toán hai vế chưa khớp", "Both sides do not match")
                            hint = tr(
                                lang,
                                f"Kiểm tra lại phép tính `{lhs}` và `{rhs}` xem đã cân bằng chưa nhé.",
                                f"Double-check whether `{lhs}` equals `{rhs}`.",
                            )
                if len(chain_parts) >= 2:
                    # Check numeric contradiction like "x=2 => 2+3=6" or numeric chain
                    for cp in chain_parts:
                        if cp.count("=") == 1:
                            l0, r0 = [p.strip() for p in cp.split("=", 1)]
                            if not re.search(r"[a-zA-Z\\]", l0) and not re.search(r"[a-zA-Z\\]", r0):
                                if not check_math_equivalence(l0, r0):
                                    is_valid = False
                                    reason = tr(lang, "Biến đổi suy ra chưa khớp số học", "Implication step has an arithmetic mismatch")
                                    hint = tr(
                                        lang,
                                        f"Kiểm tra lại bước `{cp}` trên nháp nhé.",
                                        f"Re-check step `{cp}` on your scratchpad.",
                                    )
                                    break
                verdicts.append({
                    "id": sid,
                    "valid": is_valid,
                    "reason": reason,
                    "hint": hint,
                    "evidence_quote": "" if is_valid else raw_expr,
                })

        board_actions: List[Dict[str, Any]] = []
        has_error = False
        unrev_by_id = {
            str(it.get("id") or ""): str(it.get("latex") or it.get("text") or it.get("markdown") or "").strip()
            for it in unreviewed
        }
        unrev_ids = set(unrev_by_id.keys())
        hint_messages: List[str] = []
        seq = 1
        for v in verdicts:
            tid = str(v.get("id") or "").strip()
            if not tid or tid not in unrev_ids:
                continue
            step_expr = unrev_by_id.get(tid, "")
            is_step_valid = bool(v.get("valid", True))
            ev_quote = str(v.get("evidence_quote") or "").strip()
            has_verified_quote = False
            if not is_step_valid:
                if "evidence_quote" in v:
                    has_verified_quote = bool(ev_quote) and verify_literal_evidence(ev_quote, [step_expr], min_len=1)
                    if not has_verified_quote:
                        # Reject hallucinated / ungrounded scratchpad error claims
                        is_step_valid = True

            if is_step_valid:
                ok_act = normalize_board_action(
                    {
                        "op": "emphasize",
                        "id": f"amb_ok_{tid}",
                        "sheet_id": sheet_id,
                        "target_id": tid,
                        "style": "circle",
                        "color": "emerald",
                        "label": tr(lang, "✓ Hợp lệ", "✓ Valid"),
                    },
                    idx=seq,
                )
                if ok_act:
                    board_actions.append(ok_act)
                    seq += 1
            else:
                has_error = True
                reason = str(
                    v.get("reason")
                    or tr(lang, "Bước biến đổi cần kiểm tra lại", "Step needs verification")
                ).strip()
                hint_txt = str(
                    v.get("hint")
                    or tr(
                        lang,
                        "Em rà soát lại dấu và hệ số ở bước này nhé.",
                        "Double-check the signs and coefficients in this step.",
                    )
                ).strip()
                hint_messages.append(hint_txt)
                concept_name = str(v.get("concept") or "").strip()
                if has_verified_quote and concept_name and self.graph_db is not None:
                    persist_verified_misconception(
                        self.graph_db,
                        concept_name,
                        reason,
                        user_id=user_id,
                        evidence_quote=ev_quote,
                        source="scratchpad",
                    )
                bad_act = normalize_board_action(
                    {
                        "op": "strike_out",
                        "id": f"amb_err_{tid}",
                        "sheet_id": sheet_id,
                        "target_id": tid,
                        "reason": reason,
                    },
                    idx=seq,
                )
                seq += 1
                note_act = normalize_board_action(
                    {
                        "op": "note",
                        "id": f"amb_hint_{tid}",
                        "sheet_id": sheet_id,
                        "insert_after": tid,
                        "tone": "bridge",
                        "title": tr(lang, "Gợi ý trên nháp", "Scratchpad Hint"),
                        "text": f"💡 {hint_txt}",
                    },
                    idx=seq,
                )
                seq += 1
                if bad_act:
                    board_actions.append(bad_act)
                if note_act:
                    board_actions.append(note_act)

        if ink_hint:
            has_error = True
            hint_messages.append(ink_hint)
            ink_note = normalize_board_action(
                {
                    "op": "note",
                    "id": f"amb_ink_{uuid.uuid4().hex[:5]}",
                    "sheet_id": sheet_id,
                    "tone": "bridge",
                    "title": tr(lang, "Góp ý nét vẽ nháp", "Ink Annotation Hint"),
                    "text": f"💡 {ink_hint}",
                },
                idx=seq,
            )
            if ink_note:
                board_actions.append(ink_note)

        updated_board = (
            apply_board_actions(
                board,
                board_actions,
                default_title=target_section or tr(lang, "Tờ nháp 1", "Sheet 1"),
            )
            if board_actions
            else board
        )
        return {
            "board_actions": board_actions,
            "board_state": updated_board,
            "has_error": has_error,
            "summary_hint": hint_messages[0] if has_error and hint_messages else "",
        }

    @staticmethod
    def _is_critical_simulation_state(
        values: Dict[str, Any],
        sim_meta: Optional[Dict[str, Any]] = None,
        language: str = "vi",
    ) -> tuple[bool, str]:
        if not isinstance(values, dict) or not values:
            return False, ""
        lang = normalize_lang(language)
        meta = sim_meta if isinstance(sim_meta, dict) else {}
        t_param = str(meta.get("target_param") or "").strip()
        t_val = meta.get("target_value")
        t_tol = max(0.05, float(meta.get("target_tolerance", 0.2) or 0.2))
        if t_param and t_param in values and isinstance(t_val, (int, float)):
            try:
                cur_v = float(values[t_param])
                if abs(cur_v - float(t_val)) <= t_tol:
                    return True, tr(lang, f"Mốc mục tiêu {t_param} ≈ {cur_v}", f"Target milestone {t_param} ≈ {cur_v}")
            except (TypeError, ValueError):
                pass

        params = [p for p in (meta.get("parameters") or []) if isinstance(p, dict)]
        param_by_name = {str(p.get("name") or ""): p for p in params if p.get("name")}
        for k, raw_v in values.items():
            try:
                v = float(raw_v)
            except (TypeError, ValueError):
                continue
            p_def = param_by_name.get(k)
            if p_def:
                p_min = float(p_def.get("min_val", 0.0) or 0.0)
                p_max = float(p_def.get("max_val", 1.0) or 1.0)
                span = max(1e-6, abs(p_max - p_min))
                if (p_min < 0 < p_max or p_min == 0) and abs(v) <= max(1e-6, 0.02 * span):
                    return True, tr(lang, f"Điểm 0 / suy biến tại {k} = 0", f"Zero / singular point at {k} = 0")
                if v <= p_min + 1e-6:
                    return True, tr(lang, f"Biên cực tiểu {k} = {v}", f"Minimum boundary {k} = {v}")
                if v >= p_max - 1e-6:
                    return True, tr(lang, f"Biên cực đại {k} = {v}", f"Maximum boundary {k} = {v}")
            elif abs(v) <= 1e-6:
                return True, tr(lang, f"Điểm tới hạn {k} = 0", f"Critical point {k} = 0")
        return False, ""

    def evaluate_simulation_critical_point(
        self,
        *,
        user_id: str,
        target_file: str,
        target_section: str,
        widget_id: str,
        values: Dict[str, Any],
        sim_meta: Optional[Dict[str, Any]] = None,
        sim_card_id: str = "",
        board_context: Optional[Dict[str, Any]] = None,
        language: str = "",
    ) -> Optional[Dict[str, Any]]:
        """Pin a 1-2 sentence observation note below the simulation card ONLY at critical boundaries."""
        lang = self._resolve_lang(user_id, language)
        is_crit, regime_label = self._is_critical_simulation_state(values, sim_meta, language=lang)
        if not is_crit:
            return None

        sim_title = str((sim_meta or {}).get("title") or widget_id).strip()
        insight = tr(
            lang,
            f"Tại **{regime_label}**, hãy quan sát độ biến dạng và ghi nhận hành vi hệ thống của *{sim_title}* nhé!",
            f"At **{regime_label}**, observe how *{sim_title}* transforms and note the key boundary behavior.",
        )
        llm = getattr(self.llm_service, "chat_llm", None) if self.llm_service is not None else None
        if llm is not None and callable(getattr(llm, "invoke", None)):
            target_lang_name = "English" if lang == "en" else "Vietnamese"
            try:
                prompt = (
                    f"Simulation '{sim_title}' in section '{target_section}' settled at critical point ({regime_label}), params={json.dumps(values, ensure_ascii=False)}. "
                    f"Write ONLY 1 concise, insightful {target_lang_name} sentence explaining what mathematically happens at this boundary."
                )
                txt = clean_think_tags(coerce_text_content(llm.invoke(prompt))).strip()
                if txt:
                    insight = txt[:260]
            except Exception:
                pass

        note_id = f"sim_obs_{widget_id}"
        note_payload: Dict[str, Any] = {
            "op": "note",
            "id": note_id,
            "tone": "tip",
            "title": tr(lang, f"Quan sát tại {regime_label}", f"Observation at {regime_label}"),
            "text": insight,
        }
        if sim_card_id:
            note_payload["insert_after"] = sim_card_id
        note_act = normalize_board_action(note_payload, idx=1)
        if note_act is None:
            return None
        board = copy.deepcopy(board_context) if isinstance(board_context, dict) else {"active_sheet_id": "sheet_1", "sheets": []}
        updated_board = (
            apply_board_actions(
                board,
                [note_act],
                default_title=target_section or tr(lang, "Tờ nháp 1", "Sheet 1"),
            )
            if board.get("sheets")
            else board
        )
        return {
            "board_actions": [note_act],
            "board_state": updated_board,
            "regime_label": regime_label,
            "hint": insight,
        }

    def reset_all_user_data(self, user_id: str = "guest_01"):
        self.vector_db.delete_user_history(user_id)
        self.graph_db.reset_user_data(user_id)
