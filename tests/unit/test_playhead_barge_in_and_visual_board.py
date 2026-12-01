"""Unit tests for SVG visual board ops, [[BOARD_START]]/[[BOARD_END]], [[STAGE:]], playhead truncation, and adaptive inline barge-in."""

from types import SimpleNamespace

from agents.critic_agent import CriticAgent
from api.routes.ws import _CancelToken
from core.schemas import AgentMessage, AgentTask, BlackboardState, CriticReport, PedagogicalStackFrame, PlanStep
from database.semantic_dag import Neo4jManager
from runtime.agent_runtime import MultiAgentRuntime
from runtime.protocols import (
    StreamingBeatExtractor,
    _strip_board_tags,
    apply_board_actions,
    extract_professor_directives,
    normalize_board_action,
    parse_json_object,
    validate_and_repair_katex,
    wrap_bare_latex_in_prose,
)


class _Chunk:
    def __init__(self, content: str):
        self.content = content


class _FakeVDB:
    def search_semantic_memory(self, user_id, query, limit=5):
        return []

    def probe_candidate_sections(self, query, target_file=None, limit=4):
        return []

    def get_section_exact(self, target_file, target_section):
        return []

    def search_candidates_and_fetch_parent(self, *args, **kwargs):
        return []

    def upsert_user_memory(self, *args, **kwargs):
        pass


def _make_offline_graph(monkeypatch, tmp_path) -> Neo4jManager:
    monkeypatch.setattr(
        Neo4jManager,
        "_open_driver",
        staticmethod(lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("offline test mode"))),
    )
    return Neo4jManager(
        uri="bolt://127.0.0.1:19999",
        user="neo4j",
        password="unused",
        local_data_dir=str(tmp_path),
    )


def test_visual_board_ops_normalize_and_apply():
    raw_ops = [
        {
            "op": "plot_math",
            "id": "pm_1",
            "title": "Quadratic Scaling",
            "x_domain": [-2, 2],
            "y_domain": [0, 4],
            "functions": [{"expr": "a*x^2", "label": "ax^2", "color": "#2563EB"}],
            "points": [{"x": 1, "y": 1, "label": "P"}],
            "slider": {"name": "a", "min": 0.5, "max": 2.0, "step": 0.5, "default": 1.0},
        },
        {
            "op": "vector_space",
            "id": "vs_1",
            "title": "Query-Key Angle",
            "vectors": [
                {"x": 2, "y": 1, "label": "q", "color": "#1D4ED8"},
                {"x": 1, "y": 2, "label": "k", "color": "#059669"},
            ],
            "angle_arc": {"from_idx": 0, "to_idx": 1, "label": "theta"},
        },
        {
            "op": "diagram_flow",
            "id": "df_1",
            "title": "Attention Pipeline",
            "layout": "lr",
            "nodes": [{"id": "q", "label": "Q"}, {"id": "s", "label": "Score"}],
            "edges": [{"from": "q", "to": "s", "label": "matmul"}],
        },
        {
            "op": "matrix_op",
            "id": "mo_1",
            "title": "QK^T Product",
            "operator": "*",
            "matrices": [
                {"label": "Q", "rows": [[1, 0], [0, 1]]},
                {"label": "K^T", "rows": [[2, 1], [1, 2]]},
            ],
            "result_matrix": {"label": "S", "rows": [[2, 1], [1, 2]]},
        },
    ]

    normalized = [normalize_board_action(op, idx=i) for i, op in enumerate(raw_ops, 1)]
    assert all(act is not None for act in normalized)
    assert [act["op"] for act in normalized] == ["plot_math", "vector_space", "diagram_flow", "matrix_op"]

    state = apply_board_actions(None, raw_ops, default_title="Attention Visuals")
    items = state["sheets"][0]["items"]
    assert len(items) == 4
    assert [it["step_no"] for it in items] == [1, 2, 3, 4]
    assert items[0]["functions"][0]["expr"] == "a*x^2"
    assert items[0]["slider"]["name"] == "a"
    assert items[1]["angle_arc"]["label"] == "theta"
    assert items[2]["edges"][0]["from"] == "q"
    assert items[3]["result_matrix"]["rows"] == [[2, 1], [1, 2]]


def test_stage_directive_extraction_and_streaming_without_leakage():
    raw = (
        '[[STAGE:{"mode":"board","pin_takeaway":"Scale keeps variance = 1"}]]'
        '[[BOARD:{"op":"plot_math","id":"pm1","title":"Softmax","functions":[{"expr":"exp(x)","label":"e^x"}]}]]'
        "Hàm mũ khuếch đại điểm chú ý rất mạnh khi giá trị đầu vào lớn."
    )

    ext = StreamingBeatExtractor()
    events = []
    for i in range(0, len(raw), 7):
        events.extend(ext.feed(raw[i : i + 7]))
    events.extend(ext.flush())

    spoken = "".join(ev["content"] for ev in events if ev.get("type") == "token_delta")
    assert "[[STAGE" not in spoken
    assert "[[BOARD" not in spoken
    assert "Hàm mũ khuếch đại" in spoken

    stage_events = [ev["stage"] for ev in events if ev.get("type") == "stage_directive"]
    assert stage_events == [{"mode": "board", "pin_takeaway": "Scale keeps variance = 1"}]

    parsed = extract_professor_directives(raw)
    assert parsed["stage_directives"] == [{"mode": "board", "pin_takeaway": "Scale keeps variance = 1"}]
    assert "[[STAGE" not in parsed["clean_markdown"]
    assert "[[BOARD" not in parsed["clean_markdown"]
    assert parsed["board_actions"][0]["op"] == "plot_math"
    assert "Hàm mũ khuếch đại" in parsed["board_actions"][0]["narration"]
    assert "[[STAGE" not in _strip_board_tags(raw)
    assert "[[BOARD" not in _strip_board_tags(raw)


def test_playhead_truncation_preserves_student_items_and_records_unspoken_tail():
    rt = MultiAgentRuntime(critic_enabled=False)
    bb = BlackboardState(
        user_id="u1",
        target_file="attn.pdf",
        target_section="Scaled Dot-Product",
        call_stack=[
            PedagogicalStackFrame(
                frame_id="frame_main",
                depth=0,
                frame_type="main",
                topic="Scaled Dot-Product",
                messages=[{"role": "assistant", "content": "Bước A. Bước B. Bước C."}],
            )
        ],
        artifacts={
            "board_state": {
                "active_sheet_id": "sheet_1",
                "sheets": [
                    {
                        "sheet_id": "sheet_1",
                        "title": "Main",
                        "sheet_kind": "teacher",
                        "items": [
                            {"op": "write_eq", "id": "step_a", "latex": "q \\cdot k"},
                            {"op": "write_eq", "id": "step_b", "latex": "QK^T"},
                            {"op": "write_eq", "id": "step_c", "latex": "/ \\sqrt{d_k}"},
                            {"op": "note", "id": "stu_1", "source_kind": "student", "text": "my note"},
                        ],
                    }
                ],
            },
            "_last_beat_meta": {"lesson_complete": True},
        },
    )

    applied = rt._apply_playhead_truncation(
        bb,
        {
            "truncated": True,
            "committed_text": "Bước A.",
            "committed_board_ids": ["step_a"],
            "unspoken_tail": [
                {"id": "step_b", "summary": "Biến đổi ma trận B"},
                {"id": "step_c", "summary": "Chuẩn hóa phương sai C"},
            ],
        },
    )

    assert applied is True
    assert bb.call_stack[0].messages[-1]["content"] == "Bước A."
    remaining_ids = [it["id"] for it in bb.artifacts["board_state"]["sheets"][0]["items"]]
    assert remaining_ids == ["step_a", "stu_1"]
    assert [it["id"] for it in bb.artifacts["unspoken_tail"]] == ["step_b", "step_c"]
    assert bb.artifacts["_last_beat_meta"]["lesson_complete"] is False


def test_inline_barge_in_confusion_vs_continue_vs_side_pad_and_resume_weaving(monkeypatch, tmp_path):
    gdb = _make_offline_graph(monkeypatch, tmp_path)
    recorded_prompts: list[str] = []
    phase = {"step": "initial"}

    class _ScriptedLLM:
        def _respond(self, prompt_txt: str) -> str:
            recorded_prompts.append(prompt_txt)
            p = phase["step"]
            if p == "initial":
                return (
                    '[[BOARD:{"op":"write_eq","id":"step_a","latex":"s = q \\cdot k"}]]'
                    "Bước A tính tích vô hướng. "
                    '[[BOARD:{"op":"write_eq","id":"step_b","latex":"S = QK^T"}]]'
                    "Bước B gộp thành ma trận. "
                    '[[BOARD:{"op":"write_eq","id":"step_c","latex":"S / \\sqrt{d_k}"}]]'
                    "Bước C chia căn d_k. "
                    '[[CHECKPOINT:{"question":"Em hiểu bước A chứ?","concept":"Scaled Dot-Product"}]]'
                )
            if p == "confusion":
                return (
                    '[[BOARD:{"op":"note","id":"clarify_a","insert_after":"step_a","tone":"tip","title":"Vì sao chia căn d_k","text":"Giữ phương sai không nổ theo chiều d_k."}]]'
                    "Chia cho căn d_k giúp phương sai tích vô hướng luôn ổn định quanh 1. Em sẵn sàng sang bước tiếp theo chưa?"
                )
            if p == "continue":
                return (
                    '[[BOARD:{"op":"write_eq","id":"step_b","latex":"S = QK^T"}]]'
                    "Tuyệt vời, giờ ta nhân ma trận QK^T rồi chuẩn hóa ở bước C.[[LESSON_COMPLETE]]"
                )
            if p == "side_pad":
                return (
                    '[[BOARD:{"op":"note","id":"side_dot","title":"Ôn tích vô hướng","text":"a·b = sum(a_i * b_i)"}]]'
                    "Nháp phụ: tích vô hướng đo mức độ cùng hướng giữa hai vector."
                )
            # resume
            return (
                '[[BOARD:{"op":"write_eq","id":"step_b","latex":"S = QK^T"}]]'
                'Quay lại mạch chính, ta nối ngay sang bước B và C.[[CHECKPOINT:{"question":"Em nắm rõ mạch chính chưa?","concept":"Scaled Dot-Product"}]]'
            )

        def invoke(self, messages):
            prompt_txt = "\n".join(str(m[1]) for m in messages if isinstance(m, tuple) and len(m) > 1)
            return _Chunk(self._respond(prompt_txt))

        def stream(self, messages):
            prompt_txt = "\n".join(str(m[1]) for m in messages if isinstance(m, tuple) and len(m) > 1)
            reply = self._respond(prompt_txt)
            for i in range(0, len(reply), 24):
                yield _Chunk(reply[i : i + 24])

    rt = MultiAgentRuntime(
        llm_service=SimpleNamespace(chat_llm=_ScriptedLLM(), llm=None),
        vector_db=_FakeVDB(),
        graph_db=gdb,
        critic_enabled=False,
    )

    init_events = list(
        rt.execute_learning(
            user_id="u1",
            target_file="attn.pdf",
            target_section="Scaled Dot-Product",
            step_data={"step_title": "Scaled Dot-Product", "main_entities": ["Scaled Dot-Product"]},
            macro_context="Scaled Dot-Product Attention computes softmax(QK^T / sqrt(d_k)) V.",
            interactive_checkpoints=True,
        )
    )
    assert any(ev.get("type") == "socratic_checkpoint" for ev in init_events)

    # Case A: Inline confusion question mid-step -> Frame 0 inline barge-in, keeps unspoken_tail
    phase["step"] = "confusion"
    res_a = rt.ask_in_side_frame(
        user_id="u1",
        target_file="attn.pdf",
        target_section="Scaled Dot-Product",
        query="Tại sao cần chia cho căn d_k?",
        playhead_commit={
            "truncated": True,
            "committed_text": "Bước A tính tích vô hướng.",
            "committed_board_ids": ["step_a"],
            "unspoken_tail": [
                {"id": "step_b", "summary": "Phép nhân QK^T"},
                {"id": "step_c", "summary": "Softmax chuẩn hóa"},
            ],
        },
    )
    assert res_a["frame_type"] == "main"
    assert len(res_a["call_stack"]) == 1
    assert "[UNSPOKEN TAIL (PLANNED NEXT BUT NOT YET SHOWN)]" in recorded_prompts[-1]

    sess_after_a = rt.get_active_session(
        user_id="u1",
        target_file="attn.pdf",
        target_section="Scaled Dot-Product",
    )
    bb_after_a = BlackboardState.model_validate_json(sess_after_a["blackboard_json"])
    main_msgs_a = [m["content"] for m in bb_after_a.call_stack[0].messages]
    assert "Bước A tính tích vô hướng." in main_msgs_a
    assert not any("Bước B gộp thành ma trận." in m for m in main_msgs_a)
    assert main_msgs_a[-2] == "Tại sao cần chia cho căn d_k?"
    assert "phương sai tích vô hướng" in main_msgs_a[-1]
    assert [it["id"] for it in bb_after_a.artifacts["unspoken_tail"]] == ["step_b", "step_c"]

    # Case B: Inline continuation confirmation -> stays Frame 0 and clears unspoken_tail
    phase["step"] = "continue"
    events_b = list(
        rt.stream_ask_in_side_frame(
            user_id="u1",
            target_file="attn.pdf",
            target_section="Scaled Dot-Product",
            query="Em hiểu rồi, thầy giảng tiếp đi",
            playhead_commit={"truncated": False, "inline_barge_in": True},
        )
    )
    final_b = next(ev for ev in events_b if ev.get("type") == "final")
    assert final_b["frame_type"] == "main"
    assert len(final_b["call_stack"]) == 1

    sess_after_b = rt.get_active_session(
        user_id="u1",
        target_file="attn.pdf",
        target_section="Scaled Dot-Product",
    )
    bb_after_b = BlackboardState.model_validate_json(sess_after_b["blackboard_json"])
    assert bb_after_b.artifacts["unspoken_tail"] == []

    # Case C: Explicit side-branch detour -> pushes Frame 1, then resume_learning pops & weaves unspoken_tail
    phase["step"] = "side_pad"
    res_c = rt.ask_in_side_frame(
        user_id="u1",
        target_file="attn.pdf",
        target_section="Scaled Dot-Product",
        query="Mở nháp phụ ôn lại kiến thức nền về tích vô hướng giúp em",
        playhead_commit={
            "truncated": True,
            "committed_text": "Bước A tính tích vô hướng.",
            "committed_board_ids": ["step_a"],
            "unspoken_tail": [
                {"id": "step_b", "summary": "Phép nhân QK^T"},
                {"id": "step_c", "summary": "Softmax chuẩn hóa"},
            ],
        },
    )
    assert res_c["frame_type"] == "side"
    assert len(res_c["call_stack"]) == 2

    phase["step"] = "resume"
    resume_events = list(
        rt.resume_learning(
            user_id="u1",
            target_file="attn.pdf",
            target_section="Scaled Dot-Product",
            action="continue",
            interactive_checkpoints=True,
        )
    )
    assert any(ev.get("type") == "socratic_checkpoint" for ev in resume_events)
    resume_prompt = recorded_prompts[-1]
    assert (
        "[UNSPOKEN TAIL (PLANNED NEXT BUT NOT YET SHOWN)]" in resume_prompt
        or "Phép nhân QK^T" in resume_prompt
    )

    sess_after_c = rt.get_active_session(
        user_id="u1",
        target_file="attn.pdf",
        target_section="Scaled Dot-Product",
    )
    bb_after_c = BlackboardState.model_validate_json(sess_after_c["blackboard_json"])
    assert len(bb_after_c.call_stack) == 1
    assert bb_after_c.call_stack[0].frame_type == "main"
    assert bb_after_c.artifacts["unspoken_tail"] == []


def test_board_start_end_envelope_live_narration_and_auto_close():
    raw = (
        "Trước hết, xét hai vector truy vấn và khóa.\n\n"
        '[[BOARD_START:{"title":"Scaled Dot-Product"}]]\n'
        '[[STEP:{"op":"write_eq","id":"eq_dot","latex":"s = q \\cdot k","pointer_label":"Dot score"}]]\n'
        "Tích vô hướng đo độ tương đồng hai vector.\n"
        '[[STEP:{"op":"transform_eq","id":"eq_scale","from_id":"eq_dot","latex":"s / \\sqrt{d_k}"}]]\n'
        "Chia cho căn d_k giữ phương sai ổn định.\n"
        '[[BOARD_END:{"takeaway":"Chia căn d_k chống bão hòa Softmax"}]]\n\n'
        "Nhờ phép chuẩn hóa này, gradient đi qua Softmax mượt hơn nhiều."
    )

    ext = StreamingBeatExtractor()
    events = []
    for i in range(0, len(raw), 5):
        events.extend(ext.feed(raw[i : i + 5]))
    events.extend(ext.flush())

    spoken_chunks = [ev["content"] for ev in events if ev.get("type") == "token_delta"]
    joined_spoken = "".join(spoken_chunks)
    assert "Tích vô hướng đo độ tương đồng" not in joined_spoken
    assert "Chia cho căn d_k giữ phương sai" not in joined_spoken
    assert "Trước hết, xét hai vector truy vấn và khóa." in joined_spoken
    assert "Nhờ phép chuẩn hóa này" in joined_spoken
    assert "[BOARD_SESSION] Scaled Dot-Product |" in joined_spoken
    assert "[↗ #eq_dot](board:eq_dot)" in joined_spoken
    assert "[↗ #eq_scale](board:eq_scale)" in joined_spoken
    assert "|| Chia căn d_k chống bão hòa Softmax" in joined_spoken

    narr_events = [ev for ev in events if ev.get("type") == "board_narration_delta"]
    assert "".join(ev["content"] for ev in narr_events if ev.get("target_id") == "eq_dot").strip() == (
        "Tích vô hướng đo độ tương đồng hai vector."
    )
    assert "".join(ev["content"] for ev in narr_events if ev.get("target_id") == "eq_scale").strip() == (
        "Chia cho căn d_k giữ phương sai ổn định."
    )

    stage_events = [ev["stage"] for ev in events if ev.get("type") == "stage_directive"]
    assert [s.get("board_event") for s in stage_events] == ["start", "end"]
    assert stage_events[0]["mode"] == "board"
    assert stage_events[1]["mode"] == "board_end"
    assert stage_events[1]["pin_takeaway"] == "Chia căn d_k chống bão hòa Softmax"

    parsed = extract_professor_directives(raw)
    assert len(parsed["board_actions"]) == 2
    assert "Tích vô hướng đo độ tương đồng" in parsed["board_actions"][0]["narration"]
    assert "Chia cho căn d_k" in parsed["board_actions"][1]["narration"]
    assert "[[BOARD_START" not in parsed["clean_markdown"]
    assert "[[STEP:" not in parsed["clean_markdown"]
    assert parsed["clean_markdown"].count("[BOARD_SESSION]") == 1

    # Auto-close safety when [[BOARD_END]] is omitted before end of stream
    unclosed = (
        '[[BOARD_START:{"title":"Open Block"}]]'
        '[[STEP:{"op":"write_eq","id":"eq_open","latex":"y = Wx"}]]'
        "Phép chiếu tuyến tính."
    )
    ext2 = StreamingBeatExtractor()
    ev2 = ext2.feed(unclosed) + ext2.flush()
    assert any(
        e.get("type") == "token_delta" and "[BOARD_SESSION] Open Block | [↗ #eq_open](board:eq_open)" in e.get("content", "")
        for e in ev2
    )
    assert any(
        e.get("type") == "stage_directive" and e.get("stage", {}).get("board_event") == "end"
        for e in ev2
    )


def test_quiet_barge_in_cancel_and_server_tail_harvest(monkeypatch, tmp_path):
    gdb = _make_offline_graph(monkeypatch, tmp_path)
    cancel_tok = _CancelToken()
    prompts: list[str] = []

    class _CancelLLM:
        def stream(self, messages):
            prompts.append("\n".join(str(m[1]) for m in messages if isinstance(m, tuple) and len(m) > 1))
            chunks = [
                '[[BOARD_START:{"title":"Attention"}]]',
                '[[STEP:{"op":"write_eq","id":"step_a","latex":"s = q \\cdot k"}]]Độ tương đồng q và k. ',
                '[[STEP:{"op":"write_eq","id":"step_b","latex":"S = QK^T"}]]Gộp ma trận QK^T. ',
                '[[STEP:{"op":"write_eq","id":"step_c","latex":"S / \\sqrt{d_k}"}]]Chia căn d_k.',
            ]
            for ch in chunks:
                yield _Chunk(ch)
            # Simulate learner submitting a barge-in interrupt while lesson stream is still finishing
            cancel_tok.set("barge_in")
            yield _Chunk('[[BOARD_END:{"takeaway":"Scale keeps variance 1"}]]')

        def invoke(self, messages):
            prompts.append("\n".join(str(m[1]) for m in messages if isinstance(m, tuple) and len(m) > 1))
            return _Chunk(
                '[[BOARD:{"op":"note","id":"clarify_a","insert_after":"step_a","title":"Ý nghĩa q·k","text":"Đo độ cùng hướng giữa Query và Key."}]]'
                "Tích vô hướng q·k lớn khi hai vector cùng hướng. Em nắm ý này chưa?"
            )

    rt = MultiAgentRuntime(
        llm_service=SimpleNamespace(chat_llm=_CancelLLM(), llm=None),
        vector_db=_FakeVDB(),
        graph_db=gdb,
        critic_enabled=False,
    )

    events = list(
        rt.execute_learning(
            user_id="u1",
            target_file="attn.pdf",
            target_section="Scaled Dot-Product",
            step_data={"step_title": "Scaled Dot-Product", "main_entities": ["Scaled Dot-Product"]},
            macro_context="Scaled Dot-Product Attention.",
            interactive_checkpoints=True,
            cancel_event=cancel_tok,
        )
    )
    assert not any(ev.get("type") == "socratic_checkpoint" for ev in events)

    sess_paused = rt.get_active_session(
        user_id="u1",
        target_file="attn.pdf",
        target_section="Scaled Dot-Product",
    )
    assert sess_paused is not None
    assert sess_paused["status"] == "WAITING_SOCRATIC"
    bb_paused = BlackboardState.model_validate_json(sess_paused["blackboard_json"])
    assert len(bb_paused.call_stack) == 1
    assert bb_paused.call_stack[0].frame_type == "main"

    # Client truncated with empty unspoken_tail -> backend harvests step_b & step_c from server buffer
    res = rt.ask_in_side_frame(
        user_id="u1",
        target_file="attn.pdf",
        target_section="Scaled Dot-Product",
        query="Tại sao bước A lại nhân q với k?",
        playhead_commit={
            "truncated": True,
            "committed_text": "Độ tương đồng q và k.",
            "committed_board_ids": ["step_a"],
            "unspoken_tail": [],
        },
    )
    assert res["frame_type"] == "main"
    assert len(res["call_stack"]) == 1
    assert "[UNSPOKEN TAIL (PLANNED NEXT BUT NOT YET SHOWN)]" in prompts[-1]
    assert "step_b" in prompts[-1]
    assert "step_c" in prompts[-1]

    sess_after = rt.get_active_session(
        user_id="u1",
        target_file="attn.pdf",
        target_section="Scaled Dot-Product",
    )
    bb_after = BlackboardState.model_validate_json(sess_after["blackboard_json"])
    assert [it["id"] for it in bb_after.artifacts["unspoken_tail"]] == ["step_b", "step_c"]


def test_json_latex_escape_protection_and_step3_nested_brace_healing():
    # Single-backslash LaTeX commands inside JSON strings (\t, \f, \b, \r, \n) must not turn into control chars
    raw_json = (
        '{"op":"note","id":"note_dim","text":"Dimensions: W_i^Q \\in \\mathbb{R}^{d_{\\text{model}} \\times d_k}, '
        'W^O \\in \\mathbb{R}^{hd_v \\times d_{\\text{model}}}."}'
    )
    # Wait: test single-backslash raw JSON string from LLM (r-string, NOT doubled backslashes)
    llm_raw_json = (
        r'{"op":"note","id":"note_dim","text":"Dimensions: W_i^Q \in \mathbb{R}^{d_{\text{model}} \times d_k}, '
        r'W^O \in \mathbb{R}^{hd_v \times d_{\text{model}}} with \frac{\beta}{2} and \nabla f."}'
    )
    parsed = parse_json_object(llm_raw_json)
    assert "\t" not in parsed["text"]
    assert "\x0c" not in parsed["text"]
    assert "\x08" not in parsed["text"]
    assert r"\text{model}" in parsed["text"]
    assert r"\frac{\beta}{2}" in parsed["text"]
    assert r"\nabla f" in parsed["text"]

    norm = normalize_board_action(parsed, idx=3)
    assert norm is not None
    assert r"$W_i^Q \in \mathbb{R}^{d_{\text{model}} \times d_k}$" in norm["text"]
    assert r"$W^O \in \mathbb{R}^{hd_v \times d_{\text{model}}}$" in norm["text"]

    # Already-saved corrupted Step 3 string ({ ext{model}} or literal \t) also heals deterministically
    already_corrupted = "Dimensions: W_i^Q \\in \\mathbb{R}^{d_{ ext{model}} \\times d_k}, scale = \x0crac{1}{2}"
    healed = wrap_bare_latex_in_prose(already_corrupted)
    assert r"\text{model}" in healed
    assert r"$W_i^Q \in \mathbb{R}^{d_{\text{model}} \times d_k}$" in healed
    assert r"$\frac{1}{2}$" in healed

    # Unbalanced brace / delimiter repair in KaTeX formulas
    fixed_tex, issues = validate_and_repair_katex(r"$$\frac{QK^T}{\sqrt{d_k$$")
    assert fixed_tex == r"\frac{QK^T}{\sqrt{d_k}}"
    assert issues


def test_critic_agent_verifies_board_and_avoids_junk_correction_sheet():
    seen_critic_prompts: list[str] = []

    class _MockCriticLLM:
        def invoke(self, messages):
            seen_critic_prompts.append("\n".join(str(m[1]) for m in messages if isinstance(m, tuple) and len(m) > 1))
            return _Chunk('{"status":"pass","action":"none","issues":[],"revised_instruction":""}')

    bb = BlackboardState(
        user_id="u1",
        target_file="attn.pdf",
        target_section="Embeddings and Softmax",
        macro_context="Learned embeddings map tokens to R^{d_model}.",
        artifacts={
            "board_state": {
                "active_sheet_id": "sheet_1",
                "sheets": [
                    {
                        "sheet_id": "sheet_1",
                        "title": "Main",
                        "sheet_kind": "teacher",
                        "items": [
                            {"op": "write_eq", "id": "eq1", "latex": r"E(x) \in \mathbb{R}^{d_{\text{model}"},
                            {"op": "note", "id": "note3", "text": r"Dimensions: W_i^Q \in \mathbb{R}^{d_{ ext{model}} \times d_k}"},
                        ],
                    }
                ],
            }
        },
        agent_messages=[
            AgentMessage(
                agent_name="professor",
                role="Professor",
                content="Embeddings map discrete tokens to vectors.",
            )
        ],
    )

    critic = CriticAgent(llm_service=SimpleNamespace(chat_llm=_MockCriticLLM(), llm=None))
    res = critic.run(AgentTask(task_id="c1", agent_name="critic", instruction="Check"), bb)
    assert res.success is True
    assert seen_critic_prompts
    assert "[CURRENT CHALKBOARD STEPS]" in seen_critic_prompts[0]
    assert "eq1" in seen_critic_prompts[0]
    # Deterministically repaired on board in place
    repaired_items = bb.artifacts["board_state"]["sheets"][0]["items"]
    assert repaired_items[0]["latex"].endswith("}}")
    assert r"$W_i^Q \in \mathbb{R}^{d_{\text{model}} \times d_k}$" in repaired_items[1]["text"]

    # When replace action triggers, _handle_critic_action must NOT create sheet_fix_* junk sheets
    class _ReplaceProf:
        def run(self, task, blackboard):
            return SimpleNamespace(
                agent_name="professor",
                success=True,
                error=None,
                message=AgentMessage(
                    agent_name="professor",
                    role="Professor",
                    content="Corrected formula: divide by sqrt(d_k).",
                    metadata={},
                ),
            )

    rt = MultiAgentRuntime(critic_enabled=True)
    rt.agents["professor"] = _ReplaceProf()
    step = PlanStep(step_id="beat_1", agent_name="professor", instruction="Teach attention", requires_critic=True)
    report = CriticReport(
        status="needs_revision",
        action="replace",
        reviewed_agent="professor",
        issues=["Missing sqrt in denominator"],
        revised_instruction="Fix denominator to sqrt(d_k).",
        confidence=0.9,
    )
    events = list(rt._handle_critic_action(step=step, original_message_idx=0, report=report, blackboard=bb))
    sheets_after = bb.artifacts["board_state"]["sheets"]
    assert len(sheets_after) == 1
    assert not any(str(sh.get("sheet_id") or "").startswith("sheet_fix_") for sh in sheets_after)
    assert any(it.get("id") == "fix_beat_1" and it.get("op") == "note" for it in sheets_after[0]["items"])
    assert any(ev.get("type") == "board_action" and ev["board_action"]["id"] == "fix_beat_1" for ev in events)


def test_critic_supplement_streams_board_envelope_and_narration_via_professor():
    recorded_prompts: list[str] = []

    class _StreamSupplementLLM:
        def stream(self, messages):
            sys_txt = "\n".join(str(m[1]) for m in messages if isinstance(m, tuple) and m[0] == "system")
            hum_txt = "\n".join(str(m[1]) for m in messages if isinstance(m, tuple) and m[0] != "system")
            recorded_prompts.append(f"{sys_txt}\n---\n{hum_txt}")
            if "[SUPPLEMENT INSTRUCTION]" in hum_txt:
                reply = (
                    "### 💡 Bổ trợ & Bắc cầu kiến thức\n"
                    "Ta ôn nhanh tích vô hướng trước khi ghép ma trận.\n"
                    '[[BOARD_START:{"title":"Ôn nhanh Tích vô hướng"}]]\n'
                    '[[STEP:{"op":"write_eq","id":"supp_eq_1","latex":"q \\cdot k = \\sum_{i=1}^{d_k} q_i k_i","pointer_label":"Tích từng chiều"}]]\n'
                    "Mỗi phần tử trong S là tổng tích từng chiều giữa q và k.\n"
                    '[[BOARD_END:{"takeaway":"Tích vô hướng đo độ cùng hướng hai vector"}]]'
                )
            else:
                reply = (
                    "Xét phép tính chú ý tổng quát trên chuỗi truy vấn.\n"
                    '[[BOARD_START:{"title":"Attention Matrix"}]]\n'
                    '[[STEP:{"op":"write_eq","id":"eq_score","latex":"\\text{Attn}(Q,K,V)=\\text{softmax}(S)V","pointer_label":"Attention weights"}]]\n'
                    "Softmax chuẩn hóa từng hàng thành xác suất.\n"
                    '[[BOARD_END:{"takeaway":"Softmax chuẩn hóa trọng số chú ý"}]]\n'
                    "Nhờ vậy mô hình tập trung vào vị trí liên quan nhất.[[LESSON_COMPLETE]]"
                )
            for i in range(0, len(reply), 22):
                yield _Chunk(reply[i : i + 22])

        def invoke(self, messages):
            return _Chunk("".join(c.content for c in self.stream(messages)))

    class _StubGraphWithPrereq:
        def __init__(self):
            self.marked: list[tuple[str, str]] = []

        def get_learned_prerequisites(self, concept, user_id="guest_01"):
            return []

        def get_unlearned_prerequisites(self, concept, user_id="guest_01"):
            return ["Dot Product"]

        def mark_concept_as_learned(self, concept, user_id="guest_01"):
            self.marked.append((concept, user_id))

    rt = MultiAgentRuntime(
        llm_service=SimpleNamespace(chat_llm=_StreamSupplementLLM(), llm=None),
        vector_db=_FakeVDB(),
        graph_db=_StubGraphWithPrereq(),
        critic_enabled=True,
        stream_agent_outputs=True,
    )
    events = list(
        rt.execute_learning(
            user_id="u1",
            target_file="attn.pdf",
            target_section="Self-Attention",
            step_data={"step_title": "Self-Attention", "main_entities": ["Self-Attention"]},
            macro_context="Self-Attention computes pairwise dot products q·k scaled before softmax.",
            interactive_checkpoints=False,
        )
    )

    assert len(recorded_prompts) == 2
    assert "[ALREADY TAUGHT DRAFT (DO NOT REPEAT)]" in recorded_prompts[1]
    assert "eq_score" in recorded_prompts[1]

    critic_evs = [ev for ev in events if ev.get("type") == "critic_report"]
    assert critic_evs and critic_evs[0]["action"] == "supplement"
    assert "[[BOARD_START" in (critic_evs[0].get("revised_instruction") or "")

    supp_status_idx = next(
        idx
        for idx, ev in enumerate(events)
        if ev.get("type") == "status" and "bổ trợ" in str(ev.get("message") or "").lower()
    )
    supp_token_deltas = [
        str(ev.get("content") or "")
        for ev in events[supp_status_idx + 1 :]
        if ev.get("type") == "token_delta"
    ]
    assert supp_token_deltas and supp_token_deltas[0].startswith("\n\n###")
    assert "Bổ trợ & Bắc cầu kiến thức" in "".join(supp_token_deltas)

    supp_board_evs = [
        ev for ev in events
        if ev.get("type") == "board_action" and (ev.get("board_action") or {}).get("id") == "supp_eq_1"
    ]
    assert supp_board_evs and supp_board_evs[0].get("in_board_block") is True

    supp_narr_evs = [
        ev for ev in events
        if ev.get("type") == "board_narration_delta" and ev.get("target_id") == "supp_eq_1"
    ]
    assert "Mỗi phần tử trong S là tổng tích từng chiều giữa q và k." in "".join(
        str(ev.get("content") or "") for ev in supp_narr_evs
    )

    stage_evs = [ev["stage_directive"] for ev in events if ev.get("type") == "stage_directive"]
    assert [s.get("mode") for s in stage_evs] == ["board", "board_end", "board", "board_end"]

    supp_chunks = [
        ev for ev in events
        if ev.get("type") == "chunk" and "ôn nhanh tích vô hướng" in str(ev.get("content") or "").lower()
    ]
    assert supp_chunks and supp_chunks[0].get("already_streamed") is True

    final_ev = next(ev for ev in events if ev.get("type") == "final")
    board_items = final_ev["board_state"]["sheets"][0]["items"]
    item_ids = [it["id"] for it in board_items]
    assert "eq_score" in item_ids
    assert "supp_eq_1" in item_ids
    assert not any(str(cid).startswith("bridge_") for cid in item_ids)
    supp_item = next(it for it in board_items if it["id"] == "supp_eq_1")
    assert "tổng tích từng chiều" in str(supp_item.get("narration") or "")
    assert "Nhờ vậy mô hình tập trung" in final_ev["content"]
    assert "Bổ trợ & Bắc cầu kiến thức" in final_ev["content"]

    # Guardrail check: Call-Stack Frame 0 merges supplement onto assistant message, and
    # mode='supplement' ignores accidental new_sheet / CHECKPOINT directives.
    class _GuardrailSuppLLM:
        def stream(self, messages):
            reply = (
                "### 💡 Bổ trợ thêm\n"
                '[[BOARD:{"op":"new_sheet","id":"junk_sh","title":"Should Ignore"}]]'
                '[[BOARD_START:{"title":"Bridge"}]]'
                '[[STEP:{"op":"write_eq","id":"supp_eq_2","latex":"a \\cdot b"}]]'
                "Tích hai vector.\n"
                '[[BOARD_END:{"takeaway":"Dot product"}]]'
                '[[CHECKPOINT:{"question":"Should Ignore?"}]]'
            )
            yield _Chunk(reply)

        def invoke(self, messages):
            return _Chunk("".join(c.content for c in self.stream(messages)))

    rt2 = MultiAgentRuntime(
        llm_service=SimpleNamespace(chat_llm=_GuardrailSuppLLM(), llm=None),
        vector_db=_FakeVDB(),
        graph_db=_StubGraphWithPrereq(),
        critic_enabled=True,
        stream_agent_outputs=True,
    )
    bb2 = BlackboardState(
        user_id="u1",
        target_file="attn.pdf",
        target_section="Self-Attention",
        artifacts={
            "board_state": {
                "active_sheet_id": "sheet_1",
                "sheets": [{"sheet_id": "sheet_1", "title": "Main", "sheet_kind": "teacher", "items": []}],
            }
        },
        call_stack=[
            PedagogicalStackFrame(
                frame_id="main_0",
                frame_type="main",
                topic="Self-Attention",
                messages=[{"role": "assistant", "content": "Phần giảng chính."}],
            )
        ],
        agent_messages=[
            AgentMessage(agent_name="professor", role="Professor", content="Phần giảng chính."),
        ],
    )
    supp_report = CriticReport(
        status="needs_revision",
        action="supplement",
        reviewed_agent="professor",
        issues=["Missing dot product"],
        revised_instruction="Add dot product formula supp_eq_2.",
        confidence=0.9,
    )
    g_events = list(
        rt2._handle_critic_action(
            step=PlanStep(step_id="beat_1", agent_name="professor", instruction="Teach", requires_critic=True),
            original_message_idx=0,
            report=supp_report,
            blackboard=bb2,
        )
    )
    assert not any((ev.get("board_action") or {}).get("op") == "new_sheet" for ev in g_events if ev.get("type") == "board_action")
    assert len(bb2.artifacts["board_state"]["sheets"]) == 1
    assert [it["id"] for it in bb2.artifacts["board_state"]["sheets"][0]["items"]] == ["supp_eq_2"]
    assert "checkpoint" not in (bb2.agent_messages[-1].metadata or {})
    assert len(bb2.call_stack[0].messages) == 1
    assert "Phần giảng chính." in bb2.call_stack[0].messages[0]["content"]
    assert "Bổ trợ thêm" in bb2.call_stack[0].messages[0]["content"]


