import copy
import json
from typing import Any, Dict, Iterable, List, Optional, Tuple

from agents.base import BaseAgent
from application.discipline_profiler import format_discipline_pedagogy_block
from core.i18n import normalize_lang, resolve_qa_response_lang, tr, tutor_language_rule
from core.schemas import AgentTask, BlackboardState
from runtime.protocols import (
    StreamingBeatExtractor,
    _strip_board_tags,
    apply_board_actions,
    extract_professor_directives,
    format_project_context_for_prompt,
    has_exercise_intent,
    scope_telemetry_for_course,
    summarize_board_state_for_prompt,
    visual_action_to_board_action,
)
from runtime.react_tools import ReActToolExecutor
from runtime.telemetry_observer import summarize_telemetry_for_prompt
from runtime.ui_action_bus import normalize_ui_action


class ProfessorAgent(BaseAgent):
    """Unified autonomous Socratic professor streaming beat-by-beat onto the dual-pane workspace."""

    name = "professor"
    role = "Socratic Professor"
    goal = (
        "Guide the learner beat-by-beat with live Omni-Board derivations, dynamic examples, "
        "Socratic checkpoints, and side-thread clarifications."
    )
    teaching_style = (
        "Warm, Socratic, mathematically rigorous yet adaptive: weave intuition, notation, "
        "step-by-step derivations, dry-run tables, and concrete examples seamlessly based on learner needs."
    )

    _MAX_REACT_STEPS = 3

    def _get_tool_executor(self) -> ReActToolExecutor:
        tools_dict = self.tools if isinstance(self.tools, dict) else {}
        existing = tools_dict.get("react_tools")
        if isinstance(existing, ReActToolExecutor):
            return existing
        return ReActToolExecutor(
            graph_db=tools_dict.get("graph_db"),
            vector_db=tools_dict.get("vector_db"),
        )

    @staticmethod
    def _tool_status_message(tool_name: str, lang: str = "vi") -> str:
        t = str(tool_name or "").strip().lower()
        if t == "verify_math":
            return tr(lang, "🔬 Thầy đang kiểm chứng phép tính qua SymPy...", "🔬 Verifying calculation via SymPy...")
        if t == "diagnose_gap":
            return tr(lang, "🧭 Thầy đang chẩn đoán lỗ hổng trên đồ thị kiến thức...", "🧭 Diagnosing prerequisite gaps on the knowledge graph...")
        if t == "lookup_section":
            return tr(lang, "📖 Thầy đang tra cứu nguyên văn mục liên quan...", "📖 Looking up related textbook section verbatim...")
        if t == "inspect_project_studio":
            return tr(lang, "📂 Thầy đang đọc bài nháp & tiêu chí Project Studio...", "📂 Inspecting your Project Studio draft & rubric...")
        return tr(lang, f"⚙️ Đang chạy công cụ {t}...", f"⚙️ Running tool {t}...")

    @staticmethod
    def _trim_raw_after_tool_call(raw_text: str) -> str:
        idx = raw_text.rfind("[[TOOL_CALL:")
        if idx == -1:
            return raw_text
        end_pos = StreamingBeatExtractor._scan_tag_end(raw_text, idx + len("[[TOOL_CALL:"))
        return raw_text[:end_pos] if end_pos is not None else raw_text

    @staticmethod
    def _format_image_inputs(task: AgentTask, figures: List[Dict[str, Any]], mode: str) -> List[str]:
        image_paths: List[str] = []
        annotated = str(task.metadata.get("annotated_image_b64") or "").strip()
        if annotated:
            img_url = annotated if annotated.startswith("data:image/") else f"data:image/png;base64,{annotated}"
            image_paths.append(img_url)
        if mode != "supplement":
            for fig in figures[:2]:
                if isinstance(fig, dict) and fig.get("local_path"):
                    image_paths.append(str(fig["local_path"]))
        return image_paths[:2]

    @staticmethod
    def _format_call_stack_block(blackboard: BlackboardState, mode: str) -> str:
        frames = list(getattr(blackboard, "call_stack", None) or [])
        if not frames:
            return ""
        active = frames[-1]
        lines = [f"Active Frame Depth={active.depth} ({active.frame_type}) | Topic={active.topic or blackboard.target_section}"]
        if active.compacted_summary:
            lines.append(f"Compacted Prior Turns Summary:\n{active.compacted_summary}")
        if active.return_digest:
            lines.append(f"Return Digest from Side Branch:\n{active.return_digest}")
        recent_turns = list(active.messages or [])[-6:]
        if recent_turns:
            turn_strs = [f"- {m.get('role', 'user')}: {str(m.get('content', ''))[:320]}" for m in recent_turns]
            lines.append("Recent Frame Messages:\n" + "\n".join(turn_strs))
        if mode == "side_qa" and len(frames) > 1:
            main_f = frames[0]
            lines.append(f"Parent Frame 0 Goal: {main_f.topic or blackboard.lesson_goal or blackboard.target_section}")
        return "\n".join(lines)

    @staticmethod
    def _omni_board_protocol_block(section_label: str) -> str:
        return (
            '[OMNI-BOARD CHALKBOARD SCRATCHPAD PROTOCOL]\n'
            '- New sheet: [[BOARD:{"op":"new_sheet","title":"Tờ nháp: ..."}]]\n'
            '- Equation + line explanation on board: [[BOARD:{"op":"write_eq","id":"eq_1","latex":"L(w)=(w-3)^2","note":"Hàm mất mát","narration":"Hàm mất mát bình phương đo độ lệch giữa dự đoán w và đích 3."}]]\n'
            '- Step derivation + line explanation: [[BOARD:{"op":"transform_eq","from_id":"eq_1","id":"eq_2","latex":"L\'(w)=2(w-3)","focus":"2(w-3)","reason":"Đạo hàm bậc 2","narration":"Lấy đạo hàm theo quy tắc hàm hợp để tìm độ dốc tại w."}]]\n'
            '- Live SVG Function Plot (+ optional slider): [[BOARD:{"op":"plot_math","id":"plt_1","title":"Softmax Temperature","x_domain":[-4,4],"y_domain":[0,1],"functions":[{"expr":"1/(1+exp(-a*x))","label":"sigmoid(a*x)","color":"#1D4ED8"}],"slider":{"param":"a","label":"Scale a","min":0.5,"max":4,"step":0.5,"default":1},"narration":"Drag parameter a to watch sharpness respond."}]]\n'
            '- Live 2D Vectors / Flow / Matrix Ops: '
            '[[BOARD:{"op":"vector_space","id":"vec_1","x_domain":[-3,4],"y_domain":[-3,4],"vectors":[{"dx":3,"dy":1,"label":"Q","color":"#1D4ED8"},{"dx":2,"dy":2,"label":"K","color":"#15803D"}],"angle_arc":{"label":"\\theta"},"narration":"Alignment between Q and K vectors."}]] '
            'or [[BOARD:{"op":"diagram_flow","id":"flow_1","layout":"lr","nodes":[{"id":"q","label":"Q (n×d_k)"},{"id":"s","label":"QK^T/√d_k"}],"edges":[{"from":"q","to":"s","label":"Scale"}],"narration":"Step-by-step tensor flow."}]] '
            'or [[BOARD:{"op":"matrix_op","id":"mat_1","matrices":[{"label":"Q","rows":[[1,0],[0,2]]},{"label":"K^T","rows":[[1,1],[0,1]]}],"operator":"×","result_matrix":{"label":"QK^T","rows":[[1,1],[0,2]]},"highlight_row":0,"highlight_col":1,"highlight_cell":[0,1],"narration":"Row 0 dotted with Col 1 gives cell (0,1)."}]]\n'
            '- Flowchart: [[BOARD:{"op":"add_node","id":"n1","label":"Input","concept_id":"Input"}]] '
            '[[BOARD:{"op":"connect","from_id":"n1","to_id":"n2","label":"Linear"}]]\n'
            '- Dry-run table: [[BOARD:{"op":"trace_step","table_id":"t1","title":"Bảng chạy thử","headers":["t","w_t"],"row_values":["0","0.0"],"narration":"Khởi tạo ở t=0 với trọng số w_0=0."}]]\n'
            '- Interactive Exercise on board: [[BOARD:{"op":"fill_blank","id":"ex_1","title":"Bài tập áp dụng","markdown":"Cho $A = \\\\begin{pmatrix}2&0\\\\\\\\0&5\\\\end{pmatrix}$, tìm trị riêng lớn nhất?","prompt_latex":"\\\\det(A-\\\\lambda I)=0 \\\\Rightarrow \\\\lambda_{max} = [?]","expected":"5","choices":["2","3","5"],"hint":"Định thức ma trận chéo bằng tích đường chéo."}]] (Put prose context in `"markdown"`; keep `"prompt_latex"` strictly a compact math expression containing `[?]`, NEVER a full prose sentence.)\n'
            '- Chalk emphasis / callout / strike: [[BOARD:{"op":"emphasize","target_id":"eq_2","style":"circle","color":"amber","label":"Mấu chốt"}]] '
            'or [[BOARD:{"op":"strike_out","target_id":"bad_1","reason":"Cần kiểm tra lại dấu"}]] '
            'or [[BOARD:{"op":"note","id":"tip_1","tone":"tip","text":"Ghi chú ngắn..."}]]\n'
            '- Pin excerpt: [[BOARD:{"op":"pin_excerpt","id":"ex_1","title":"Trích đoạn","page_number":1,"section_ref":"'
            + section_label
            + '","markdown":"Short quote from [MACRO CONTEXT]"}]] '
            'or pin simulation: [[BOARD:{"op":"pin_simulation","id":"sim_1","title":"Mô phỏng","focus":"<topic>"}]]\n'
        )

    @staticmethod
    def _ui_action_protocol_block() -> str:
        return (
            "\n[UI ACTION BUS PROTOCOL]\n"
            '- Optionally trigger workspace UI controls via inline [[UI_ACTION:{"op":"<op>","params":{...},"label":"<short label>","reason":"<why>"}]]:\n'
            "  * Safe navigation/view ops (auto-execute with 1-tap Undo): switch_omni_tab (scratchpad|simulation|graph|quiz|project), switch_quiz_submode (quiz|fsrs), "
            "open_reader, close_reader, reader_navigate (mode, page_number, highlight_text, section), select_course, select_document, select_section, select_subsection, "
            "select_graph_node, set_graph_scope, set_depth_mode ({\"depth_mode\":\"deep\"|\"express\",\"course_id\"?:...}), "
            "set_course_discipline ({\"category\":\"stem_theoretical\"|\"computer_science\"|\"engineering_applied\"|\"natural_sciences\"|\"medicine_biology\"|\"economics_finance\"|\"social_sciences\"|\"humanities_law\"|\"general\"|null,\"course_id\"?:...}), "
            "set_course_project ({\"enabled\":true|false,\"selection_mode\"?:\"suggested\"|\"custom\"|\"none\",\"suggestion_id\"?:...,\"custom_title\"?:...,\"custom_summary\"?:...,\"course_id\"?:...} — NEVER emit enabled=true with selection_mode=\"none\"), "
            "focus_project_milestone ({\"milestone_id\":\"...\",\"switch_tab\"?:true}), "
            "pin_project_building_block ({\"milestone_id\"?:...,\"kind\":\"formula\"|\"diagram\"|\"excerpt\"|\"note\"|\"figure\",\"title\":\"...\",\"content\":\"...\",\"latex\"?:...,\"section_ref\"?:...,\"page_number\"?:...,\"source_file\"?:...}), "
            "highlight_project_criterion ({\"milestone_id\":\"...\",\"criterion_index\"?:0,\"criterion_text\"?:...,\"socratic_question\":\"...\"}), "
            "switch_hub_view ({\"view\":\"courses\"|\"projects\"}), start_lesson, resume_lesson, "
            "set_studio_theme, set_language, set_stage_lock, toggle_tutor_panel, focus_quiz_question, "
            "open_fsrs_review, reveal_fsrs_card, generate_quiz, generate_simulation, set_simulation_params.\n"
            "  * [CLOSED-LOOP UI & READ-ONLY PROJECT INSPECTION]: When the learner asks you to open and inspect their Project from another tab, emit "
            '[[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"project"},"await_continuation":true,"label":"Mở Project Studio"}]] '
            'and/or call [[TOOL_CALL:{"tool":"inspect_project_studio","args":{}}]] to read their live draft & rubric (max 3 hops). '
            "When the learner agrees to start/continue a Step-by-Step lesson (e.g., replying 'ok'/'dạy đi'/'yes' to a course check-in), emit start_lesson (or resume_lesson if a session is paused) with await_continuation=false.\n"
            "  * [ANTI-GHOSTWRITING & HARD SOCRATIC STOPPING POINT]: NEVER write, edit, or overwrite the learner's deliverable draft_content, NEVER emit any draft-writing or force-complete op, "
            "and NEVER mark or claim a milestone as completed outside 2-stage rubric evaluation. Only guide via Socratic hints, pin reference blocks, focus milestones, and highlight unmet criteria — always end Project reviews with 1 specific Socratic question.\n"
            "  * Destructive/overwrite ops ALWAYS require learner confirmation (server enforces confirm_required — never assume auto-execution): "
            "delete_course, delete_document, remove_course_doc, clear_chat_history, clear_active_session, delete_user_profile, reset_user_profile, "
            "delete_student_sheet, delete_student_scratch_item, clear_board_ink, overwrite_board_item, restart_lesson, delete_llm_key.\n"
        )

    def _prepare_prompts(
        self, task: AgentTask, blackboard: BlackboardState
    ) -> Tuple[str, str, List[str], str]:
        mode = str(task.metadata.get("mode", "standard") or "standard")
        revised_instruction = str(task.metadata.get("revised_instruction", "") or "")
        figures = list(blackboard.artifacts.get("visual_figures") or [])
        image_paths = self._format_image_inputs(task, figures, mode)
        ui_lang = normalize_lang(getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi")
        is_qa_turn = mode in {"side_qa", "inline_barge_in"}
        eff_lang = resolve_qa_response_lang(task.instruction, ui_lang) if is_qa_turn else ui_lang
        lang_rule = tutor_language_rule(
            ui_lang,
            allow_query_override=is_qa_turn,
            effective_lang=eff_lang,
        )
        tf = str(getattr(blackboard, "target_file", "") or "").strip()
        active_cid = str(
            task.metadata.get("course_id")
            or blackboard.artifacts.get("course_id")
            or (tf[len("course::"):] if tf.startswith("course::") else "")
            or ""
        ).strip()
        raw_telemetry = task.metadata.get("workspace_telemetry") or blackboard.artifacts.get("workspace_telemetry")
        if isinstance(raw_telemetry, dict) and active_cid:
            raw_telemetry = scope_telemetry_for_course(raw_telemetry, active_cid)
        telemetry_summary = summarize_telemetry_for_prompt(raw_telemetry)
        telemetry_block = (
            f"\n[LIVE WORKSPACE TELEMETRY]\n{telemetry_summary}\n"
            if telemetry_summary
            else ""
        )
        raw_project_context = task.metadata.get("project_context") or blackboard.artifacts.get("project_context")
        if isinstance(raw_project_context, dict) and active_cid:
            pc_cid = str(raw_project_context.get("course_id") or "").strip()
            if pc_cid and pc_cid != active_cid:
                raw_project_context = None
        project_prompt_text = format_project_context_for_prompt(
            raw_project_context if isinstance(raw_project_context, dict) else None
        )
        project_block = f"\n{project_prompt_text}\n" if project_prompt_text else ""
        project_pedagogy_rule = (
            "\n[PROJECT STUDIO PEDAGOGY & ANTI-GHOSTWRITING RULE]\n"
            "- Connect the current chapter/section theory directly to the learner's active Project Studio milestone and deliverable.\n"
            "- Proactively teach any Missing/Due Concepts and directly address any Detected :HAS_MISCONCEPTION listed in [PROJECT STUDIO CONTEXT].\n"
            "- STRICT ANTI-GHOSTWRITING: NEVER write, generate, or edit the learner's deliverable draft_content, and NEVER force or claim status='completed' outside 2-stage rubric evaluation. "
            "Guide with Socratic questions (`highlight_project_criterion`), pin reusable reference blocks (`pin_project_building_block`), or focus the relevant milestone (`focus_project_milestone`).\n"
            if project_prompt_text
            else ""
        )
        raw_discipline_profile = (
            blackboard.artifacts.get("discipline_profile")
            or task.metadata.get("discipline_profile")
        )
        if not raw_discipline_profile and isinstance(raw_telemetry, dict) and raw_telemetry.get("discipline_category"):
            wt_cid = str(raw_telemetry.get("course_id") or "").strip()
            if not wt_cid or not active_cid or wt_cid == active_cid:
                raw_discipline_profile = {"category": str(raw_telemetry["discipline_category"]).strip().lower()}
        pedagogy_block = format_discipline_pedagogy_block(raw_discipline_profile, lang=eff_lang)

        if mode == "supplement":
            supp_heading = tr(eff_lang, "### 💡 Bổ trợ & Bắc cầu kiến thức", "### 💡 Conceptual Bridge & Supplement")
            voice_desc = "Academic English" if eff_lang == "en" else "Vietnamese"
            prev_draft = ""
            for msg in reversed(blackboard.agent_messages or []):
                if getattr(msg, "agent_name", "") != "critic" and str(getattr(msg, "content", "") or "").strip():
                    prev_draft = str(msg.content).strip()[:1800]
                    break
            board_summary = summarize_board_state_for_prompt(blackboard.artifacts.get("board_state"))[:1800]
            system_prompt = (
                f"You are {self.name}, a {self.role} delivering a Critic-requested supplement beat in {voice_desc}.\n"
                f"Start LEFT chat prose with '{supp_heading}' followed by a brief 1-3 sentence conceptual bridge. "
                "Do NOT repeat anything already taught in [ALREADY TAUGHT DRAFT] or duplicate card IDs in [CURRENT BOARD STATE].\n"
                + lang_rule
                + "SYNCHRONIZED CLASSROOM BOARD & DIALOGUE:\n"
                "- Whenever this supplement adds a missing formula, intermediate derivation, tensor shape breakdown, concrete micro-example, or visual intuition "
                "(`write_eq`, `transform_eq`, `plot_math`, `vector_space`, `diagram_flow`, `matrix_op`, `trace_step`, `emphasize`, `note`), "
                "open ONE board envelope with `[[BOARD_START:{\"title\":\"<short supplement title>\"}]]`, emit 1-3 `[[STEP:{...}]]` JSON directives "
                "(ALWAYS use fresh `\"id\":\"supp_...\"` identifiers such as `supp_eq_1`, `supp_plot_1`, `supp_flow_1`; add `\"pointer_label\":\"<short cue>\"` on key steps), "
                "write 1-2 natural spoken sentences directly beneath EACH `[[STEP:...]]`, and close with `[[BOARD_END:{\"takeaway\":\"<1-line takeaway>\"}]]`.\n"
                "- Use Markdown/KaTeX math ($...$ / $$...$$). Never wrap the full reply in triple backticks.\n"
                "[STREAMING REACT TOOL PROTOCOL — MAX 3 STEPS]\n"
                '- Invoke [[TOOL_CALL:{"tool":"verify_math","args":{"expr":"<python_sympy_expr>"}}]] (or `diagnose_gap`) BEFORE writing non-trivial numerical/symbolic math when helpful.\n'
                "[STRICT SUPPLEMENT CONSTRAINTS]\n"
                "- NEVER emit `[[CHECKPOINT:...]]`, `[[LESSON_COMPLETE]]`, `[[ESCALATE_GLOBAL:...]]`, or `\"op\":\"new_sheet\"` inside supplement mode; append cleanly onto the active sheet.\n"
                + pedagogy_block
                + project_pedagogy_rule
            )
            human_prompt = (
                f"[CURRENT SECTION]\n{blackboard.target_section or 'EMPTY'}\n\n"
                f"[UNLEARNED PREREQUISITES]\n{(blackboard.graph_context or {}).get('unlearned', [])}\n\n"
                f"[ALREADY TAUGHT DRAFT (DO NOT REPEAT)]\n{prev_draft or 'NONE'}\n\n"
                f"[CURRENT BOARD STATE]\n{board_summary or 'EMPTY'}\n"
                + telemetry_block
                + project_block
                + self._omni_board_protocol_block(blackboard.target_section or tr(eff_lang, "Mục hiện tại", "Current Section"))
                + f"\n[SUPPLEMENT INSTRUCTION]\n{revised_instruction or task.instruction}\n\n"
                f"[MACRO CONTEXT]\n{(blackboard.macro_context or 'EMPTY')[:6000]}"
            )
            return system_prompt, human_prompt, [], mode

        target_sheet_id = str(task.metadata.get("target_sheet_id") or "").strip()
        focused_element_id = str(task.metadata.get("focused_element_id") or "").strip()
        interactive = bool(task.metadata.get("interactive", True))

        if mode == "side_qa":
            wants_ex = has_exercise_intent(task.instruction)
            ex_title = tr(eff_lang, "Bài tập áp dụng", "Applied Exercise")
            exercise_side_rule = (
                "- [BOARD EXERCISE REQUEST]: Emit an interactive exercise directly on the RIGHT board via "
                f'[[BOARD:{{"op":"fill_blank","id":"ex_1","title":"{ex_title}","markdown":"<1-2 sentence problem stem with $...$ math>",'
                '"prompt_latex":"<PURE compact math formula ONLY with [?], NO prose sentences>","expected":"<short answer>","choices":["...","...","..."],"hint":"<hint>"}]]. '
                "Do NOT dump the answer yet; in LEFT chat, write 1-2 encouraging sentences inviting the student to solve right on the board or reply in chat.\n"
                if wants_ex
                else ""
            )
            return_btn_lbl = tr(eff_lang, "Đã hiểu, quay lại bài chính", "Got it, back to main lesson")
            board_ref_example = tr(eff_lang, "Em nhìn lên bảng (#eq_1)...", "Look at Step (#eq_1) on the board...")
            narr_lang_phrase = "English" if eff_lang == "en" else "Vietnamese"
            system_prompt = (
                f"You are {self.name}, a {self.role} answering inside Call-Stack Frame 1 ({tr(eff_lang, 'Nhánh giải đáp phụ', 'Clarification Side Branch')}).\n"
                f"Explain clearly in {narr_lang_phrase}, resolve the student's question, exercise attempt, or circled/pinned region directly, "
                f"and keep the explanation focused so the student can smoothly click '{return_btn_lbl}'.\n"
                + lang_rule
                + "SYNCHRONIZED CLASSROOM BOARD & DIALOGUE:\n"
                f"- Left chat carries concise conversational coaching (1-3 short sentences) while conceptual intuition flows cleanly outside board blocks.\n"
                "- Whenever you write formulas, derivations, visual graphs (`plot_math`, `vector_space`, `diagram_flow`, `matrix_op`), dry-run tables, or exercises on the RIGHT Chalkboard, wrap that board segment inside `[[BOARD_START:{\"title\":\"<short topic>\"}]]` ... `[[BOARD_END:{\"takeaway\":\"<1-line key equation/rule>\"}]]` and place `[[STEP:{...}]]` followed by 1-2 natural spoken sentences directly below each step (you may also include `\"pointer_label\":\"<short focus cue>\"` on key steps instead of stuffing long LaTeX explanations inside JSON).\n"
                + exercise_side_rule
                + (
                    f"- Put board items on side sheet_id=\"{target_sheet_id}\" so Frame 0's main sheet stays clean.\n"
                    if target_sheet_id and not focused_element_id.startswith("stu_")
                    else (
                        f"- Insert clarifying board steps right after focused element '{focused_element_id}' via insert_after. "
                        f"If '{focused_element_id}' is an exercise blank (`fill_blank`) the student just answered, mark it right with emphasize(color='emerald', label='<ans>') or strike_out(reason='<hint>') and write step-by-step derivation lines via insert_after.\n"
                        if focused_element_id
                        else ""
                    )
                )
                + (
                    '- If the question requires another chapter/section or another document not in [MACRO CONTEXT], '
                    'emit ONLY [[ESCALATE_GLOBAL:{"query":"<topic>","scope":"file"|"all_docs"}]] as your VERY FIRST token and stop.\n'
                    if not task.metadata.get("lookup_section_context")
                    else ""
                )
                + "[STREAMING REACT TOOL PROTOCOL — MAX 3 STEPS]\n"
                + '- Invoke deterministic tools inline via [[TOOL_CALL:{"tool":"verify_math"|"diagnose_gap"|"lookup_section","args":{...}}]] whenever exact verification helps:\n'
                + '  * verify_math: {"expr":"Matrix([[4,1],[2,3]]).eigenvals()"} or {"lhs":"<expr1>","rhs":"<expr2>"} — call BEFORE writing non-trivial numerical/symbolic results on the board.\n'
                + '  * diagnose_gap: {"concept":"<Concept Name>"} — check unlearned prerequisites or misconceptions in Neo4j.\n'
                + "- Use KaTeX math ($...$ / $$...$$). Never wrap the entire response in code fences."
                + pedagogy_block
                + project_pedagogy_rule
                + self._ui_action_protocol_block()
            )
        else:
            depth_mode = str(
                task.metadata.get("depth_mode")
                or blackboard.artifacts.get("depth_mode")
                or "deep"
            ).strip().lower()
            active_beat = blackboard.artifacts.get("active_beat")
            beat_idx_val = int(active_beat.get("beat_idx", 0)) if isinstance(active_beat, dict) else 0
            total_beats_val = int(active_beat.get("total_beats", 1)) if isinstance(active_beat, dict) else 1
            beat_arch = str(active_beat.get("archetype") or "") if isinstance(active_beat, dict) else ""
            is_intermediate_beat = depth_mode != "express" and total_beats_val > 1 and beat_idx_val < (total_beats_val - 1)

            if depth_mode == "express":
                rigor_rules = (
                    "[DEPTH MODE: EXPRESS OVERVIEW]\n"
                    "- Synthesize the entire section cleanly onto ONE executive summary sheet: capture core intuition, write the 2-4 most essential boxed equations via `write_eq` (with clear symbol meaning inside `narration`), and end with 1 concise interactive `fill_blank` check.\n"
                    "- Skip lengthy intermediate algebraic expansions unless the student asks.\n"
                )
            else:
                arch_guidance = {
                    "intuition": "- Focus on physical/geometric/practical intuition first, then anchor the motivating problem on the board.\n",
                    "definition_formula": "- Unpack EVERY symbol, subscript, domain, and assumption immediately via `write_eq` + `narration`.\n",
                    "derivation_proof": "- NEVER skip intermediate algebraic steps: chain `write_eq` -> `transform_eq` line-by-line with explicit `reason` and `narration`.\n",
                    "worked_example": "- Walk through a concrete step-by-step worked numerical/structural example on the board before asking the student.\n",
                    "algorithm_trace": "- Build a concrete dry-run table (`trace_step`) showing state variables changing iteration-by-iteration.\n",
                    "comparison": "- Contrast sibling methods/cases side-by-side (`add_node`/`connect` or structured table) highlighting when each fails or succeeds.\n",
                    "synthesis": "- Connect the derived results into a unified takeaway and verify mastery with a practical `fill_blank` problem.\n",
                }.get(beat_arch, "")
                sim_hint = (
                    "- This beat involves dynamic behavior: emit `[[SPAWN_SIMULATION:{\"focus\":\"...\"}]]` so the learner can test parameter sensitivity live.\n"
                    if isinstance(active_beat, dict) and active_beat.get("needs_simulation") and not blackboard.artifacts.get("simulation")
                    else ""
                )
                rigor_rules = (
                    "[DEPTH MODE: DEEP RIGOR — NO COMPRESSION]\n"
                    "- Teach the active beat exhaustively without summarizing away intermediate derivations or edge conditions.\n"
                    "- Whenever a formula or algorithm appears without a concrete numerical example in the source text, invent 1 small, crystal-clear numerical dry-run (`write_eq`/`trace_step`) so the learner sees how the math works in action.\n"
                    + arch_guidance
                    + sim_hint
                )

            completion_rule = (
                f"- You are teaching Beat {beat_idx_val + 1}/{total_beats_val} of this section. Do NOT emit [[LESSON_COMPLETE]] yet; end this beat with an inline [[CHECKPOINT:{{...}}]] to verify understanding before Beat {beat_idx_val + 2}.\n"
                if is_intermediate_beat
                else "- Conclude the section/subsection cleanly with [[LESSON_COMPLETE]] once all beats/objectives are mastered and questions are resolved.\n"
            )

            ckpt_lang_label = "English" if eff_lang == "en" else "Vietnamese"
            directive_rules = (
                rigor_rules
                + "[AUTONOMOUS BEAT & CONTROL DIRECTIVES]\n"
                "- Teach like a real classroom professor at the board: introduce intuition briefly, write each formula/step onto the RIGHT board with inline `\"narration\"` explaining THAT exact line, "
                "walk through derivations or dry-run tables one line at a time, and give a relatable example whenever helpful.\n"
                + (
                    '- Pause once after a digestible milestone with an inline Socratic checkpoint cue: '
                    f'[[CHECKPOINT:{{"question":"<1-2 sentence {ckpt_lang_label} check question>","concept":"<target concept>","blank":{{"markdown":"<1-sentence exercise stem with $...$ math>","prompt_latex":"<PURE compact math formula ONLY, e.g. O([?]) — NEVER a prose sentence>","expected":"...","choices":["..."],"hint":"..."}}}}]] '
                    '(when asking about a diagram/table region in a source page, you may also add `"visual_source":{"figure_id":"<optional>","page_number":1,"box_2d":[ymin,xmin,ymax,xmax],"reference_quote":"<exact quote from lesson>"}` inside CHECKPOINT)\n'
                    if interactive or is_intermediate_beat
                    else ""
                )
                + '- Request an interactive HTML5 canvas micro-lab if parameters/dynamics help understanding: [[SPAWN_SIMULATION:{"focus":"<topic>"}]]\n'
                + "[STREAMING REACT TOOL PROTOCOL — MAX 3 STEPS]\n"
                + '- Whenever computing non-trivial arithmetic, determinants/eigenvalues/SVD, derivatives/integrals, `trace_step` dry-run values, or checking formula equivalence, emit [[TOOL_CALL:{"tool":"verify_math","args":{"expr":"<python_sympy_expr>"}}]] and STOP immediately so [TOOL OBSERVATION] returns BEFORE you write [[BOARD:...]].\n'
                + '- You may also call [[TOOL_CALL:{"tool":"diagnose_gap","args":{"concept":"<Concept Name>"}}]] to inspect prerequisite weaknesses or '
                + (
                    '[[TOOL_CALL:{"tool":"lookup_section","args":{"query":"<topic>"}}]] (max 1 hop) to retrieve earlier chapter text.\n'
                    if not task.metadata.get("lookup_section_context")
                    else "focus on verified steps.\n"
                )
                + completion_rule
            )
            voice_desc = "Academic English" if eff_lang == "en" else "Vietnamese"
            board_cue = tr(eff_lang, "Em xem Bước #eq_1 vừa viết trên bảng nhé", "Look at Step #eq_1 just written on the board")
            narr_placeholder = tr(eff_lang, "1-2 câu giải thích ngay dưới dòng này", "1-2 concise sentences explaining this line")
            system_prompt = (
                f"You are {self.name}, a {self.role}. Goal: {self.goal}\n"
                f"Split-screen classroom workspace: LEFT pane is your warm spoken {voice_desc} voice; "
                "RIGHT pane is the shared Living Omni-Board Chalkboard where every formula line carries your line-by-line narration.\n"
                + lang_rule
                + "SYNCHRONIZED CLASSROOM BOARD & DIALOGUE:\n"
                f"- Plain prose OUTSIDE `[[BOARD_START]]...[[BOARD_END]]` streams to the LEFT chat pane. Keep each spoken intro/transition warm and brisk (1-3 short sentences) before handing focus to the RIGHT Chalkboard (e.g., '{board_cue}').\n"
                "- Whenever teaching formulas, step-by-step derivations, flowcharts, dry-run tables, native SVG visuals (`plot_math`, `vector_space`, `diagram_flow`, `matrix_op`), interactive exercises (`fill_blank`), or circles on the RIGHT Chalkboard, open ONE board envelope with `[[BOARD_START:{\"title\":\"<short board title>\"}]]`, emit 2-4 `[[STEP:{...}]]` JSON directives (add `\"pointer_label\":\"<short spotlight cue>\"` on key lines), write the 1-2 natural sentences explaining THAT step directly as plain lines right beneath each `[[STEP:...]]`, and close with `[[BOARD_END:{\"takeaway\":\"<1-line takeaway>\"}]]` so the UI automatically zooms the Chalkboard in at `BOARD_START` and zooms back to Chat if you continue explaining conceptual intuition after `BOARD_END` (inline `[[BOARD:{...}]]` with `\"narration\":\"...\"` is also supported if needed for a single quick callout).\n"
                "- Use Markdown/KaTeX math ($...$ / $$...$$). Never wrap the full reply in triple backticks.\n"
                "- CURRENT SECTION and LESSON GOAL are authoritative.\n"
                + (
                    "[ADAPTIVE 1-ON-1 BARGE-IN CONTINUATION]\n"
                    "- The student paused mid-step during your explanation on Frame 0 (they have ONLY seen [CALL-STACK FRAME CONTEXT] and [CURRENT BOARD STATE], NEVER treat [UNSPOKEN TAIL] as already shown!).\n"
                    "- If the student guessed the next step right or asked to continue: briefly validate their intuition and weave smoothly into teaching [UNSPOKEN TAIL] on the board.\n"
                    "- If the student asked a clarifying question or seems unsure about the step just shown: resolve ONLY that question clearly right at the focused element (add at most 1-2 short clarifying steps via `insert_after` if needed), hold [UNSPOKEN TAIL] back for the next turn, and end with a warm 1-sentence check-in asking if they're ready to go on.\n"
                    "- Only emit [[LESSON_COMPLETE]] once every milestone in [SECTION AGENDA CHECKLIST] and [UNSPOKEN TAIL] has been taught.\n"
                    if mode == "inline_barge_in"
                    else ""
                )
                + directive_rules
                + pedagogy_block
                + project_pedagogy_rule
                + self._ui_action_protocol_block()
            )

        revision_block = (
            f"\n[CRITIC REVISION REQUIREMENT]\n{revised_instruction}\n"
            if mode == "replace" and revised_instruction
            else ""
        )

        prev_sheets = str(blackboard.artifacts.get("previous_sheets_summary") or "").strip()
        prev_sheets_block = (
            f"\n[PREVIOUS SUBSECTION SHEETS MEMORY]\n{prev_sheets}\n" if prev_sheets else ""
        )

        handover = getattr(blackboard, "section_handover", None)
        handover_text = ""
        if handover is not None:
            handover_text = getattr(handover, "summary_text", "") or json.dumps(
                handover.model_dump(), ensure_ascii=False
            )
        handover_block = (
            f"\n[PREVIOUS SECTION HANDOVER DIGEST (~350 tokens)]\n{handover_text[:1500]}\n"
            if handover_text
            else ""
        )

        bridge_note = blackboard.artifacts.get("anticipatory_bridge")
        bridge_text = (
            bridge_note.get("bridge_note") if isinstance(bridge_note, dict) else str(bridge_note or "")
        ).strip()
        bridge_block = (
            f"\n[SLEEP-TIME ANTICIPATORY BRIDGE NOTE (0ms Ready)]\n{bridge_text}\n"
            if bridge_text
            else ""
        )

        profile = blackboard.artifacts.get("learner_profile")
        profile_block = (
            f"\n[LEARNER COGNITIVE PROFILE]\n{json.dumps(profile, ensure_ascii=False)[:800]}\n"
            if profile
            else ""
        )

        stack_str = self._format_call_stack_block(blackboard, mode)
        stack_block = f"\n[CALL-STACK FRAME CONTEXT]\n{stack_str}\n" if stack_str else ""

        lookup_ctx = str(task.metadata.get("lookup_section_context") or "").strip()
        lookup_block = (
            f"\n[LOOKUP_SECTION VERBATIM EXCERPT]\n{lookup_ctx[:2000]}\n" if lookup_ctx else ""
        )

        board_summary = summarize_board_state_for_prompt(blackboard.artifacts.get("board_state"))
        board_block = (
            prev_sheets_block
            + f"\n[CURRENT BOARD STATE (focused_element={focused_element_id or 'none'})]\n"
            + f"{board_summary}\n"
            + self._omni_board_protocol_block(blackboard.target_section or "Mục hiện tại")
        )

        visual_block = ""
        if figures:
            compact_figs = [
                {
                    "figure_id": f.get("figure_id"),
                    "title": f.get("title"),
                    "caption": f.get("caption", ""),
                    "hotspots": f.get("hotspots", []),
                }
                for f in figures[:3]
                if isinstance(f, dict)
            ]
            visual_block = (
                "\n[VISUAL STAGE FIGURES & HOTSPOTS]\n"
                f"{json.dumps(compact_figs, ensure_ascii=False)}\n"
                'Point inside figures via [[VISUAL:{"action":"spotlight","figure_id":"<figure_id>","box_2d":[ymin,xmin,ymax,xmax],"label":"..."}]] '
                'or [[VISUAL:{"action":"draw_arrow","figure_id":"<figure_id>","from_box":[...],"to_box":[...],"label":"..."}]] (0..1000 coords).\n'
            )

        page_imgs = list(blackboard.artifacts.get("page_images") or [])
        if page_imgs:
            page_nums = [pg.get("page_number") for pg in page_imgs if isinstance(pg, dict) and pg.get("page_number")]
            if page_nums:
                visual_block += f"\n[SECTION PAGES]\nPhysical page numbers: {page_nums}\n"

        unspoken_tail = list(blackboard.artifacts.get("unspoken_tail") or [])
        agenda_list = list(blackboard.artifacts.get("section_agenda") or [])
        tail_block = (
            "\n[UNSPOKEN TAIL (PLANNED NEXT BUT NOT YET SHOWN)]\n"
            + json.dumps(unspoken_tail[:6], ensure_ascii=False)
            + "\n"
            if unspoken_tail
            else ""
        )
        agenda_block = (
            "\n[SECTION AGENDA CHECKLIST]\n"
            + json.dumps(agenda_list[:10], ensure_ascii=False)
            + "\n"
            if agenda_list
            else ""
        )

        safe_macro = (blackboard.macro_context or "EMPTY")[:12000]
        safe_micro = (blackboard.micro_context or "EMPTY")[:10000]
        human_prompt = f"""[CURRENT SECTION]
{blackboard.target_section or 'EMPTY'}

[TEACHING STYLE]
{self.teaching_style}

[LESSON GOAL]
{blackboard.lesson_goal or task.instruction}

[MACRO CONTEXT]
{safe_macro}

[MICRO CONTEXT]
{safe_micro}

[GRAPH CONTEXT & CROSS-CHAPTER RECALL]
{json.dumps(blackboard.graph_context, ensure_ascii=False) if blackboard.graph_context else 'EMPTY'}

[SEMANTIC MEMORY]
{json.dumps(blackboard.semantic_memory[:3], ensure_ascii=False) if blackboard.semantic_memory else 'EMPTY'}

[RECENT HISTORY]
{json.dumps(blackboard.recent_history[:3], ensure_ascii=False) if blackboard.recent_history else 'EMPTY'}{handover_block}{bridge_block}{profile_block}{stack_block}{tail_block}{agenda_block}{lookup_block}{telemetry_block}{project_block}{board_block}{visual_block}
[PROFESSOR TASK]
{task.instruction}
{revision_block}"""
        return system_prompt, human_prompt, image_paths, mode

    @staticmethod
    def _route_board_action(act: Dict[str, Any], task: AgentTask) -> Dict[str, Any]:
        routed = dict(act)
        mode = str(task.metadata.get("mode", "standard") or "standard")
        target_sheet_id = str(task.metadata.get("target_sheet_id") or "").strip()
        focused_id = str(task.metadata.get("focused_element_id") or "").strip()
        if mode == "side_qa":
            if focused_id and not routed.get("insert_after") and routed.get("op") not in {"new_sheet", "emphasize", "strike_out"}:
                routed["insert_after"] = focused_id
            if target_sheet_id and not focused_id.startswith("stu_"):
                routed["sheet_id"] = target_sheet_id
        return routed

    @staticmethod
    def _append_board_narration_in_place(
        blackboard: BlackboardState,
        target_id: str,
        chunk: str,
    ) -> None:
        bs = blackboard.artifacts.get("board_state")
        if not isinstance(bs, dict) or not target_id or not chunk:
            return
        active_sid = str(bs.get("active_sheet_id") or "")
        sheets = list(bs.get("sheets") or [])
        ordered = sorted(
            sheets,
            key=lambda s: 0 if str(s.get("sheet_id") or "") == active_sid else 1,
        )
        for sh in ordered:
            for it in sh.get("items") or []:
                if str(it.get("id") or "") == target_id:
                    cur = str(it.get("narration") or "")
                    it["narration"] = f"{cur}{chunk}"
                    return

    def _finalize_metadata(
        self,
        raw_content: str,
        blackboard: BlackboardState,
        task: AgentTask,
        mode: str,
        interrupted: bool = False,
        pre_extracted_ui_actions: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[str, Dict[str, Any]]:
        directives = extract_professor_directives(raw_content)
        content = directives["clean_markdown"]
        visual_beats = directives["visual_beats"]
        board_actions = [self._route_board_action(a, task) for a in (directives["board_actions"] or [])]
        if mode == "supplement":
            board_actions = [a for a in board_actions if a.get("op") != "new_sheet"]

        if (
            mode == "side_qa"
            and has_exercise_intent(task.instruction)
            and not any(isinstance(b, dict) and b.get("op") == "fill_blank" for b in board_actions)
            and content.strip()
        ):
            from runtime.protocols import normalize_board_action

            fallback_blank = normalize_board_action(
                {
                    "op": "fill_blank",
                    "id": f"ex_{task.task_id[-6:]}",
                    "title": "Bài tập áp dụng trên bảng",
                    "markdown": content.strip(),
                    "blank_placeholder": "Nhập đáp án hoặc lời giải ngắn của em...",
                    "hint": "Điền kết quả trực tiếp tại đây hoặc trao đổi thêm với Thầy ở khung chat.",
                },
                idx=len(board_actions) + 1,
            )
            if fallback_blank is not None:
                board_actions.append(self._route_board_action(fallback_blank, task))
                content = "Thầy đã đưa bài tập lên **Bảng nháp bên phải**. Em thử giải trực tiếp trên bảng hoặc trao đổi với Thầy ở đây nhé!"

        figures = list(blackboard.artifacts.get("visual_figures") or [])
        folded_actions: List[Dict[str, Any]] = list(board_actions)
        for beat in visual_beats or []:
            if isinstance(beat, dict) and beat.get("visual_action"):
                pin_act = visual_action_to_board_action(beat["visual_action"], figures)
                if pin_act:
                    folded_actions.append(self._route_board_action(pin_act, task))

        if folded_actions:
            blackboard.artifacts["board_state"] = apply_board_actions(
                blackboard.artifacts.get("board_state"),
                folded_actions,
                default_title=blackboard.target_section or "Tờ nháp 1",
            )

        raw_telemetry = task.metadata.get("workspace_telemetry") or blackboard.artifacts.get("workspace_telemetry")
        ui_actions: List[Dict[str, Any]] = []
        source_ui_actions = (
            pre_extracted_ui_actions
            if pre_extracted_ui_actions is not None
            else (directives.get("ui_actions") or [])
        )
        for idx_ua, raw_ua in enumerate(source_ui_actions, 1):
            norm_ua = normalize_ui_action(
                raw_ua,
                idx=idx_ua,
                workspace_telemetry=raw_telemetry,
                board_context=blackboard.artifacts.get("board_state"),
            )
            if norm_ua is not None:
                ui_actions.append(norm_ua)

        meta: Dict[str, Any] = {"mode": mode}
        if visual_beats:
            meta["visual_beats"] = visual_beats
        if board_actions:
            meta["board_actions"] = board_actions
        if ui_actions:
            meta["ui_actions"] = ui_actions
        if directives.get("stage_directives"):
            meta["stage_directives"] = directives["stage_directives"]
        if mode != "supplement" and directives.get("checkpoint") is not None:
            meta["checkpoint"] = directives["checkpoint"]
        if directives.get("spawn_simulation") is not None:
            meta["spawn_simulation"] = directives["spawn_simulation"]
        if directives.get("lookup_section") is not None:
            meta["lookup_section"] = directives["lookup_section"]
        if directives.get("tool_calls"):
            meta["tool_calls"] = directives["tool_calls"]
        if mode != "supplement" and directives.get("escalate_global") is not None:
            meta["escalate_global"] = directives["escalate_global"]
        if mode != "supplement" and directives.get("lesson_complete"):
            meta["lesson_complete"] = True
        if interrupted:
            meta["interrupted"] = True
        had_directive_tags = bool(ui_actions) or any(
            m in raw_content for m in StreamingBeatExtractor._TAG_MARKERS
        )
        final_content = content if (content or had_directive_tags) else raw_content
        return final_content, meta

    def stream_run(
        self,
        task: AgentTask,
        blackboard: BlackboardState,
        cancel_event: Any = None,
    ) -> Iterable[Dict[str, Any]]:
        """Stream token deltas plus live Omni-Board, visual, and Socratic directives."""
        system_prompt, human_prompt, image_paths, mode = self._prepare_prompts(task, blackboard)

        accumulated_raw_parts: List[str] = []
        emitted_spoken_chars = 0
        initial_board = copy.deepcopy(blackboard.artifacts.get("board_state"))
        tool_executor = self._get_tool_executor()
        seen_tool_sigs: set[str] = set()
        react_traces: List[str] = []
        bb_lang = normalize_lang(getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi")
        raw_telemetry = task.metadata.get("workspace_telemetry") or blackboard.artifacts.get("workspace_telemetry")
        ui_action_seq = 0
        streamed_ui_actions: List[Dict[str, Any]] = []
        pending_side_qa_ui: List[Dict[str, Any]] = []
        can_escalate_side_qa = mode == "side_qa"

        def _flush_pending_side_qa_ui() -> List[Dict[str, Any]]:
            flushed: List[Dict[str, Any]] = []
            while pending_side_qa_ui:
                norm_ui = pending_side_qa_ui.pop(0)
                streamed_ui_actions.append(norm_ui)
                flushed.append({"type": "ui_action", "agent": self.name, "ui_action": norm_ui})
            return flushed
        tool_ctx = {
            "user_id": blackboard.user_id,
            "target_file": blackboard.target_file,
            "target_section": blackboard.target_section,
            "language": bb_lang,
            "anchor_nodes": list((blackboard.graph_context or {}).get("learned") or [])
            + list((blackboard.graph_context or {}).get("unlearned") or []),
        }

        try:
            messages = self._build_initial_messages(system_prompt, human_prompt, image_paths=image_paths)
            for react_step in range(self._MAX_REACT_STEPS):
                extractor = StreamingBeatExtractor()
                step_chunks: List[str] = []
                pending_tool_call: Optional[Dict[str, Any]] = None

                stream_iter = self._stream_conversation_turn(
                    messages,
                    fallback_text_human=human_prompt if react_step == 0 else None,
                    cancel_event=cancel_event,
                )
                for raw_delta in stream_iter:
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    step_chunks.append(raw_delta)
                    for ev in extractor.feed(raw_delta):
                        ev_type = ev.get("type")
                        if can_escalate_side_qa and ev_type in {"escalate_global", "lookup_section"} and emitted_spoken_chars <= 24:
                            pending_side_qa_ui.clear()
                            yield ev
                            return
                        if ev_type == "tool_call":
                            tc = ev.get("tool_call") or {}
                            sig = f"{tc.get('tool')}::{json.dumps(tc.get('args') or {}, sort_keys=True, ensure_ascii=False)}"
                            if react_step < (self._MAX_REACT_STEPS - 1) and sig not in seen_tool_sigs:
                                seen_tool_sigs.add(sig)
                                pending_tool_call = tc
                                break
                            continue
                        if ev_type == "token_delta":
                            emitted_spoken_chars += len(str(ev["content"]).strip())
                            if can_escalate_side_qa and emitted_spoken_chars > 24 and pending_side_qa_ui:
                                for flushed_ev in _flush_pending_side_qa_ui():
                                    yield flushed_ev
                            yield {"type": "token_delta", "agent": self.name, "content": ev["content"]}
                        elif ev_type == "board_action":
                            act = self._route_board_action(ev["board_action"], task)
                            if mode == "supplement" and act.get("op") == "new_sheet":
                                continue
                            updated_state = apply_board_actions(
                                blackboard.artifacts.get("board_state"),
                                [act],
                                default_title=blackboard.target_section or "Tờ nháp 1",
                            )
                            blackboard.artifacts["board_state"] = updated_state
                            board_ev: Dict[str, Any] = {
                                "type": "board_action",
                                "agent": self.name,
                                "board_action": act,
                                "board_state": updated_state,
                            }
                            if ev.get("in_board_block"):
                                board_ev["in_board_block"] = True
                            if ev.get("board_session_id"):
                                board_ev["board_session_id"] = ev["board_session_id"]
                            yield board_ev
                        elif ev_type == "board_narration_delta":
                            t_id = str(ev.get("target_id") or "")
                            n_chunk = str(ev.get("content") or "")
                            if t_id and n_chunk:
                                self._append_board_narration_in_place(blackboard, t_id, n_chunk)
                                yield {
                                    "type": "board_narration_delta",
                                    "agent": self.name,
                                    "narration_delta": True,
                                    "target_id": t_id,
                                    "content": n_chunk,
                                }
                        elif ev_type == "stage_directive":
                            yield {
                                "type": "stage_directive",
                                "agent": self.name,
                                "stage_directive": ev["stage"],
                            }
                        elif ev_type == "visual_action":
                            yield {"type": "visual_action", "agent": self.name, "visual_action": ev["visual_action"]}
                            pin_act = visual_action_to_board_action(
                                ev["visual_action"],
                                blackboard.artifacts.get("visual_figures"),
                            )
                            if pin_act:
                                routed_pin = self._route_board_action(pin_act, task)
                                updated_state = apply_board_actions(
                                    blackboard.artifacts.get("board_state"),
                                    [routed_pin],
                                    default_title=blackboard.target_section or "Tờ nháp 1",
                                )
                                blackboard.artifacts["board_state"] = updated_state
                                yield {
                                    "type": "board_action",
                                    "agent": self.name,
                                    "board_action": routed_pin,
                                    "board_state": updated_state,
                                }
                        elif ev_type == "ui_action":
                            ui_action_seq += 1
                            norm_ui = normalize_ui_action(
                                ev.get("ui_action"),
                                idx=ui_action_seq,
                                workspace_telemetry=raw_telemetry,
                                board_context=blackboard.artifacts.get("board_state"),
                            )
                            if norm_ui is not None:
                                if can_escalate_side_qa and emitted_spoken_chars <= 24:
                                    pending_side_qa_ui.append(norm_ui)
                                else:
                                    streamed_ui_actions.append(norm_ui)
                                    yield {"type": "ui_action", "agent": self.name, "ui_action": norm_ui}
                    if pending_tool_call is not None:
                        break

                if pending_tool_call is not None:
                    trimmed_step = self._trim_raw_after_tool_call("".join(step_chunks))
                    if trimmed_step:
                        accumulated_raw_parts.append(trimmed_step)
                    t_name = str(pending_tool_call.get("tool") or "").strip()
                    t_args = pending_tool_call.get("args") or {}
                    yield {"type": "status", "agent": self.name, "message": self._tool_status_message(t_name, bb_lang)}
                    obs = tool_executor.execute(t_name, t_args, tool_ctx)
                    obs_json = json.dumps(obs, ensure_ascii=False)
                    args_json = json.dumps(t_args, ensure_ascii=False)
                    react_traces.append(
                        f"[TOOL CALL STEP {react_step + 1}]: {t_name}({args_json})\n"
                        f"[TOOL OBSERVATION]: {obs_json}"
                    )
                    messages.append(("assistant", trimmed_step))
                    messages.append((
                        "human",
                        f"[TOOL OBSERVATION STEP {react_step + 1} — {t_name}({args_json})]:\n{obs_json}\n"
                        "Continue seamlessly right where your assistant turn paused: use the exact verified values from [TOOL OBSERVATION] to emit [[BOARD:...]] and narration. Do NOT repeat earlier text or reuse earlier board IDs.",
                    ))
                    continue

                for ev in extractor.flush():
                    ev_t = ev.get("type")
                    if can_escalate_side_qa and ev_t in {"escalate_global", "lookup_section"} and emitted_spoken_chars <= 24:
                        pending_side_qa_ui.clear()
                        yield ev
                        return
                    if ev_t == "token_delta":
                        emitted_spoken_chars += len(str(ev["content"]).strip())
                        if can_escalate_side_qa and emitted_spoken_chars > 24 and pending_side_qa_ui:
                            for flushed_ev in _flush_pending_side_qa_ui():
                                yield flushed_ev
                        yield {"type": "token_delta", "agent": self.name, "content": ev["content"]}
                    elif ev_t == "board_narration_delta":
                        t_id = str(ev.get("target_id") or "")
                        n_chunk = str(ev.get("content") or "")
                        if t_id and n_chunk:
                            self._append_board_narration_in_place(blackboard, t_id, n_chunk)
                            yield {
                                "type": "board_narration_delta",
                                "agent": self.name,
                                "narration_delta": True,
                                "target_id": t_id,
                                "content": n_chunk,
                            }
                    elif ev_t == "stage_directive":
                        yield {
                            "type": "stage_directive",
                            "agent": self.name,
                            "stage_directive": ev["stage"],
                        }
                    elif ev_t == "ui_action":
                        ui_action_seq += 1
                        norm_ui = normalize_ui_action(
                            ev.get("ui_action"),
                            idx=ui_action_seq,
                            workspace_telemetry=raw_telemetry,
                            board_context=blackboard.artifacts.get("board_state"),
                        )
                        if norm_ui is not None:
                            if can_escalate_side_qa and emitted_spoken_chars <= 24:
                                pending_side_qa_ui.append(norm_ui)
                            else:
                                streamed_ui_actions.append(norm_ui)
                                yield {"type": "ui_action", "agent": self.name, "ui_action": norm_ui}
                accumulated_raw_parts.extend(step_chunks)
                break

            for flushed_ev in _flush_pending_side_qa_ui():
                yield flushed_ev

            full_raw = "".join(accumulated_raw_parts)
            is_interrupted = bool(cancel_event is not None and cancel_event.is_set())
            # Reset to initial board before final fold so trace rows/step numbers & paired narrations apply once cleanly
            blackboard.artifacts["board_state"] = initial_board
            final_text, meta = self._finalize_metadata(
                full_raw,
                blackboard,
                task,
                mode,
                interrupted=is_interrupted,
                pre_extracted_ui_actions=streamed_ui_actions,
            )
            if react_traces:
                meta["react_steps"] = len(react_traces) + 1
            res = self._build_result(task, final_text, confidence=0.88, metadata=meta)
            yield {"type": "_professor_result", "result": res}
        except Exception as exc:
            res = self._build_result(
                task,
                f"Agent {self.name} failed: {exc}",
                success=False,
                error=str(exc),
            )
            yield {"type": "_professor_result", "result": res}

    def run(self, task: AgentTask, blackboard: BlackboardState):
        system_prompt, human_prompt, image_paths, mode = self._prepare_prompts(task, blackboard)

        try:
            tool_executor = self._get_tool_executor()
            seen_sigs: set[str] = set()
            react_traces: List[str] = []
            raw_parts: List[str] = []
            bb_lang = normalize_lang(getattr(blackboard, "language", None) or blackboard.artifacts.get("language") or "vi")
            tool_ctx = {
                "user_id": blackboard.user_id,
                "target_file": blackboard.target_file,
                "target_section": blackboard.target_section,
                "language": bb_lang,
                "anchor_nodes": list((blackboard.graph_context or {}).get("learned") or [])
                + list((blackboard.graph_context or {}).get("unlearned") or []),
            }
            messages = self._build_initial_messages(system_prompt, human_prompt, image_paths=image_paths)
            for react_step in range(self._MAX_REACT_STEPS):
                step_raw = self._invoke_messages(
                    messages,
                    fallback_text_human=human_prompt if react_step == 0 else None,
                )
                dirs = extract_professor_directives(step_raw)
                tcs = dirs.get("tool_calls") or []
                ran_tool = False
                if tcs and react_step < (self._MAX_REACT_STEPS - 1):
                    tc = tcs[0]
                    t_name = str(tc.get("tool") or "").strip()
                    t_args = tc.get("args") or {}
                    sig = f"{t_name}::{json.dumps(t_args, sort_keys=True, ensure_ascii=False)}"
                    if sig not in seen_sigs:
                        seen_sigs.add(sig)
                        trimmed_step = self._trim_raw_after_tool_call(step_raw)
                        raw_parts.append(trimmed_step)
                        obs = tool_executor.execute(t_name, t_args, tool_ctx)
                        obs_json = json.dumps(obs, ensure_ascii=False)
                        args_json = json.dumps(t_args, ensure_ascii=False)
                        react_traces.append(
                            f"[TOOL CALL STEP {react_step + 1}]: {t_name}({args_json})\n"
                            f"[TOOL OBSERVATION]: {obs_json}"
                        )
                        messages.append(("assistant", trimmed_step))
                        messages.append((
                            "human",
                            f"[TOOL OBSERVATION STEP {react_step + 1} — {t_name}({args_json})]:\n{obs_json}\n"
                            "Continue seamlessly using [TOOL OBSERVATION] to write verified steps on the board without repeating earlier text or reusing board IDs.",
                        ))
                        ran_tool = True
                if not ran_tool:
                    raw_parts.append(step_raw)
                    break

            final_text, meta = self._finalize_metadata("\n".join(raw_parts), blackboard, task, mode)
            if react_traces:
                meta["react_steps"] = len(react_traces) + 1
            return self._build_result(
                task,
                final_text,
                confidence=0.85,
                metadata=meta,
            )
        except Exception as exc:
            return self._build_result(
                task,
                f"Agent {self.name} failed: {exc}",
                success=False,
                error=str(exc),
            )
