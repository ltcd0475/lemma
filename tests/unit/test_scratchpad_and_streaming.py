"""Unit tests for Phase 5: Omni-Board Chalkboard DSL, StreamingBeatExtractor, Barge-In Interrupt, Co-Solving Blank, and Unfold Q&A."""

import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

from starlette.testclient import TestClient

from agents.base import BaseAgent
from agents.professor_agent import ProfessorAgent
from api.app import create_app
from api.dependencies import get_learning_app
from application.events import ApplicationEvent, EventKind
from core.schemas import AgentTask, BlackboardState
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import SupportAgent
from runtime.protocols import (
    StreamingBeatExtractor,
    apply_board_actions,
    extract_board_and_visual_beats,
    summarize_board_state_for_prompt,
    visual_action_to_board_action,
)


def test_streaming_beat_extractor_chunked_without_leakage():
    raw_text = (
        "Xin chào! "
        '[[BOARD:{"op":"write_eq","id":"e1","latex":"\\\\frac{a}{b}","note":"Tỉ số"}]]'
        "Hãy nhìn phân số bên phải nhé. "
        '[[VISUAL:{"action":"spotlight","figure_id":"fig1","box_2d":[10,20,30,40],"label":"Focus"}]]'
        "Đây là điểm nhấn quan trọng."
    )

    extractor = StreamingBeatExtractor()
    events = []
    for idx in range(0, len(raw_text), 3):
        events.extend(extractor.feed(raw_text[idx : idx + 3]))
    events.extend(extractor.flush())

    spoken = "".join(ev["content"] for ev in events if ev["type"] == "token_delta")
    board_evts = [ev["board_action"] for ev in events if ev["type"] == "board_action"]
    visual_evts = [ev["visual_action"] for ev in events if ev["type"] == "visual_action"]

    assert "[[" not in spoken
    assert "BOARD" not in spoken
    assert "VISUAL" not in spoken
    assert spoken == "Xin chào! Hãy nhìn phân số bên phải nhé. Đây là điểm nhấn quan trọng."

    assert len(board_evts) == 1
    assert board_evts[0]["op"] == "write_eq"
    assert board_evts[0]["id"] == "e1"
    assert "\\frac{a}{b}" in board_evts[0]["latex"]

    assert len(visual_evts) == 1
    assert visual_evts[0]["action"] == "spotlight"
    assert visual_evts[0]["figure_id"] == "fig1"

    clean_md, v_beats, b_acts = extract_board_and_visual_beats(raw_text)
    assert "[[" not in clean_md
    assert len(v_beats) == 1
    assert len(b_acts) == 1


def test_apply_board_actions_all_operations():
    state = apply_board_actions(
        None,
        [
            {"op": "write_eq", "id": "e1", "latex": "L(w)=(w-3)^2"},
            {"op": "write_eq", "id": "e2", "latex": "w^*=3"},
            {"op": "transform_eq", "id": "e1_step", "insert_after": "e1", "latex": "L'(w)=2(w-3)", "reason": "Đạo hàm"},
            {"op": "add_node", "id": "n1", "label": "Loss", "concept_id": "Loss"},
            {"op": "connect", "id": "c1", "from_id": "n1", "to_id": "n2", "label": "Gradient"},
            {"op": "trace_step", "table_id": "t1", "headers": ["t", "w"], "row_values": ["0", "0.0"]},
            {"op": "trace_step", "table_id": "t1", "row_values": ["1", "0.6"]},
            {"op": "emphasize", "target_id": "e1", "style": "circle", "color": "amber", "label": "Mấu chốt"},
            {"op": "strike_out", "target_id": "e2", "reason": "Chưa chứng minh"},
            {"op": "fill_blank", "id": "b1", "prompt_latex": "\\eta = ?", "expected": "0.1"},
        ],
        default_title="Gradient Descent",
    )

    sheet1 = state["sheets"][0]
    ids = [it["id"] for it in sheet1["items"]]
    assert ids[:3] == ["e1", "e1_step", "e2"]
    assert sheet1["items"][0]["annotations"][0]["label"] == "Mấu chốt"
    assert sheet1["items"][2]["struck_out"] is True
    assert sheet1["items"][2]["strike_reason"] == "Chưa chứng minh"

    table_item = next(it for it in sheet1["items"] if it["op"] == "trace_table")
    assert table_item["headers"] == ["t", "w"]
    assert table_item["rows"] == [["0", "0.0"], ["1", "0.6"]]

    state2 = apply_board_actions(state, [{"op": "new_sheet", "sheet_id": "sheet_2", "title": "Ví dụ số"}])
    assert state2["active_sheet_id"] == "sheet_2"
    assert len(state2["sheets"]) == 2
    assert len(state["sheets"]) == 1  # Original snapshot must stay immutable


def test_professor_agent_stream_run_emits_token_delta_and_updates_board_state():
    class _StreamingChatLLM:
        def stream(self, messages):
            chunks = [
                '[[BOARD:{"op":"write_eq","id":"eq_a","latex":"f(x)=x^2"}]]',
                "Nhìn hàm số ",
                "bên phải nhé.",
            ]
            for ch in chunks:
                yield SimpleNamespace(content=ch)

    agent = ProfessorAgent(llm_service=SimpleNamespace(chat_llm=_StreamingChatLLM()))
    bb = BlackboardState(user_id="u1", target_file="calc.md", target_section="Đạo hàm")
    task = AgentTask(task_id="prof_1", agent_name="professor", instruction="Viết công thức đạo hàm.")

    events = list(agent.stream_run(task, bb))
    deltas = "".join(ev["content"] for ev in events if ev["type"] == "token_delta")
    board_evts = [ev for ev in events if ev["type"] == "board_action"]
    final_res = next(ev["result"] for ev in events if ev["type"] == "_professor_result")

    assert deltas == "Nhìn hàm số bên phải nhé."
    assert len(board_evts) == 1
    assert board_evts[0]["board_action"]["id"] == "eq_a"
    assert bb.artifacts["board_state"]["sheets"][0]["items"][0]["latex"] == "f(x)=x^2"
    assert "[[" not in final_res.message.content


class _InMemoryBoardGraphDB:
    def __init__(self):
        self.sessions = {}
        self.learned = []
        self.misconceptions = {}

    def get_concepts_by_section(self, *args, **kwargs):
        return []

    def get_section_prerequisites(self, *args, **kwargs):
        return []

    def get_learned_concepts(self, *args, **kwargs):
        return [c for c, _ in self.learned]

    def get_learner_misconceptions(self, *args, **kwargs):
        return []

    def get_chat_history(self, *args, **kwargs):
        return []

    def mark_concept_as_learned(self, concept, user_id="guest_01"):
        self.misconceptions.pop((user_id, concept), None)
        self.learned.append((concept, user_id))

    def mark_concept_misconception(self, concept, detail, user_id="guest_01"):
        self.misconceptions[(user_id, concept)] = detail

    def save_lesson_session(self, user_id, file_name, section_title, session_data, paused_concept=""):
        self.sessions[(user_id, file_name, section_title)] = {**session_data, "paused_concept": paused_concept}

    def get_lesson_session(self, user_id, file_name, section_title):
        return self.sessions.get((user_id, file_name, section_title))

    def clear_lesson_session(self, user_id, file_name, section_title):
        self.sessions.pop((user_id, file_name, section_title), None)

    def save_chat_turn(self, **kwargs):
        pass


class _StubProfessorTwoBeat(BaseAgent):
    name = "professor"
    role = "Socratic Professor"

    def run(self, task, blackboard):
        beat_idx = int((task.metadata or {}).get("beat_idx", 0) or 0)
        if beat_idx == 0:
            return self._build_result(task, "Backpropagation propagates error gradients backward.", confidence=0.95)
        return self._build_result(
            task,
            "Example: 2-layer chain rule calculation.",
            confidence=0.9,
            metadata={"lesson_complete": True},
        )


def test_midstream_barge_in_interrupt_saves_interrupted_session_and_resumes():
    cancel_ev = threading.Event()

    class _CancelDuringStreamLLM:
        def stream(self, messages):
            yield SimpleNamespace(content='[[BOARD:{"op":"write_eq","id":"e_int","latex":"df/dx"}]]Chặng đầu ')
            cancel_ev.set()
            yield SimpleNamespace(content="Phần sau lẽ ra không nên đọc hết.")

    graph_db = _InMemoryBoardGraphDB()
    rt = MultiAgentRuntime(critic_enabled=False, stream_agent_outputs=True, graph_db=graph_db)
    rt.agents["professor"] = ProfessorAgent(llm_service=SimpleNamespace(chat_llm=_CancelDuringStreamLLM()))

    events = list(
        rt.execute_learning(
            user_id="u1",
            target_file="calc.md",
            target_section="Chain Rule",
            step_data={"step_title": "Chain Rule", "main_entities": ["Chain Rule"]},
            macro_context="Chain rule multiplies local derivatives.",
            interactive_checkpoints=False,
            cancel_event=cancel_ev,
        )
    )

    deltas = [ev for ev in events if ev.get("type") == "token_delta"]
    ckpts = [ev for ev in events if ev.get("type") == "socratic_checkpoint"]
    assert len(deltas) >= 1
    assert "không nên đọc" not in "".join(d["content"] for d in deltas)
    assert len(ckpts) == 1
    assert ckpts[0]["session"]["status"] == "INTERRUPTED"
    assert ckpts[0]["session"]["board_state"]["sheets"][0]["items"][0]["id"] == "e_int"
    assert ckpts[0]["session"]["active_frame"]["frame_type"] == "side"
    assert not any(ev.get("type") == "final" for ev in events)

    rt.agents["professor"] = _StubProfessorTwoBeat()
    resumed = list(
        rt.resume_learning(
            user_id="u1",
            target_file="calc.md",
            target_section="Chain Rule",
            action="continue",
            interactive_checkpoints=False,
        )
    )
    assert any(ev.get("type") == "final" for ev in resumed)


def test_cosolving_fill_blank_checkpoint_wrong_and_right_answers():
    # 1. Wrong answer -> strike_out + note + HAS_MISCONCEPTION
    gdb_wrong = _InMemoryBoardGraphDB()
    rt1 = MultiAgentRuntime(critic_enabled=False, stream_agent_outputs=True, graph_db=gdb_wrong)
    rt1.agents["professor"] = _StubProfessorTwoBeat()

    pause_evts = list(
        rt1.execute_learning(
            user_id="u1",
            target_file="dl.md",
            target_section="Backprop",
            step_data={"step_title": "Backprop", "main_entities": ["Backprop"]},
            macro_context="Backprop applies chain rule.",
            interactive_checkpoints=True,
        )
    )
    blank_ev = next(ev for ev in pause_evts if ev.get("type") == "board_action")
    assert blank_ev["board_action"]["op"] == "fill_blank"
    ckpt = next(ev for ev in pause_evts if ev.get("type") == "socratic_checkpoint")
    assert ckpt["session"]["pending_blank"]["expected"] == "Backprop"

    wrong_res = list(
        rt1.resume_learning(
            user_id="u1",
            target_file="dl.md",
            target_section="Backprop",
            action="answer",
            board_answer="Hằng số độc lập",
        )
    )
    wrong_board = [ev["board_action"] for ev in wrong_res if ev.get("type") == "board_action"]
    assert any(a["op"] == "strike_out" for a in wrong_board)
    assert any(a["op"] == "note" and a["tone"] == "warning" for a in wrong_board)
    assert ("u1", "Backprop") in gdb_wrong.misconceptions

    # 2. Right answer -> emphasize(emerald) + HAS_LEARNED
    gdb_right = _InMemoryBoardGraphDB()
    rt2 = MultiAgentRuntime(critic_enabled=False, stream_agent_outputs=True, graph_db=gdb_right)
    rt2.agents["professor"] = _StubProfessorTwoBeat()
    list(
        rt2.execute_learning(
            user_id="u1",
            target_file="dl.md",
            target_section="Backprop",
            step_data={"step_title": "Backprop", "main_entities": ["Backprop"]},
            macro_context="Backprop applies chain rule.",
            interactive_checkpoints=True,
        )
    )
    right_res = list(
        rt2.resume_learning(
            user_id="u1",
            target_file="dl.md",
            target_section="Backprop",
            action="answer",
            board_answer="Backprop",
        )
    )
    right_board = [ev["board_action"] for ev in right_res if ev.get("type") == "board_action"]
    assert any(a["op"] == "emphasize" and a["color"] == "emerald" for a in right_board)
    assert ("Backprop", "u1") in gdb_right.learned


def test_support_agent_board_context_and_focused_element_unfold():
    captured = {}

    class _BoardUnfoldLLM:
        def invoke(self, messages, **kwargs):
            captured["messages"] = messages
            return MagicMock(
                content=(
                    '{"action": "answer", '
                    '"response": "Thầy đã chèn thêm bước trung gian e1_mid ngay dưới e1 trên bảng.", '
                    '"verified_concepts": [], '
                    '"board_actions": [{"op": "transform_eq", "id": "e1_mid", "latex": "L\'(w)=2(w-3)", "reason": "Hạ số mũ 2"}]}'
                )
            )

    agent = SupportAgent(llm=_BoardUnfoldLLM())
    board_ctx = {
        "active_sheet_id": "sheet_1",
        "sheets": [{"sheet_id": "sheet_1", "title": "Tờ 1", "items": [{"id": "e1", "op": "write_eq", "latex": "L(w)=(w-3)^2"}]}],
    }
    res = agent.route_and_answer(
        query="Bung chi tiết bước này giúp em!",
        semantic_memory=[],
        recent_history=[],
        board_context=board_ctx,
        focused_element_id="e1",
    )

    human_prompt = captured["messages"][1][1]
    assert "focused_element=e1" in human_prompt
    assert "L(w)=(w-3)^2" in human_prompt
    assert res["board_actions"][0]["id"] == "e1_mid"
    assert res["board_actions"][0]["insert_after"] == "e1"


def test_websocket_interrupt_lesson_endpoint():
    fake_facade = MagicMock()

    def _cancellable_stream(req):
        yield ApplicationEvent(kind=EventKind.TOKEN_DELTA, content="Đang giảng... ", agent_name="concept")
        if req.cancel_event is not None:
            req.cancel_event.wait(timeout=1.5)
        if req.cancel_event is not None and req.cancel_event.is_set():
            yield ApplicationEvent(
                kind=EventKind.SOCRATIC_CHECKPOINT,
                content="Đã dừng theo yêu cầu.",
                agent_name="concept",
                payload={"session": {"status": "INTERRUPTED", "current_step_idx": 1, "total_steps": 2}},
            )
            return
        yield ApplicationEvent(kind=EventKind.FINAL, content="Done")

    fake_facade.stream_lesson.side_effect = _cancellable_stream
    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: fake_facade

    with TestClient(app) as client:
        with client.websocket_connect("/api/ws/session/ws_barge_test") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "CONNECTED"

            # Idle interrupt returns INTERRUPT_ACK immediately
            ws.send_json({"type": "INTERRUPT_LESSON", "payload": {"user_id": "u1"}})
            ack = ws.receive_json()
            assert ack["type"] == "INTERRUPT_ACK"
            assert ack["payload"]["interrupted"] is False

            # Live stream followed by INTERRUPT_LESSON triggers INTERRUPTED checkpoint
            ws.send_json({
                "type": "STREAM_LESSON",
                "payload": {"target_file": "doc.md", "target_section": "Sec 1", "prerequisite_mode": "skip"},
            })
            first_ev = ws.receive_json()
            assert first_ev["type"] == "LESSON_EVENT"
            assert first_ev["payload"]["kind"] == "token_delta"

            ws.send_json({"type": "INTERRUPT_LESSON", "payload": {"user_id": "u1"}})
            deadline = time.time() + 2.0
            stop_ev = ws.receive_json()
            while time.time() < deadline and stop_ev.get("payload", {}).get("kind") != "socratic_checkpoint":
                stop_ev = ws.receive_json()
            assert stop_ev["payload"]["kind"] == "socratic_checkpoint"
            assert stop_ev["payload"]["payload"]["session"]["status"] == "INTERRUPTED"


def test_pin_excerpt_and_pin_figure_inplace_vs_student_crop():
    state = apply_board_actions(
        None,
        [
            {
                "op": "pin_excerpt",
                "id": "ex_1",
                "title": "Định lý Lagrange",
                "page_number": 14,
                "section_ref": "Mục 3.2",
                "markdown": "$L(x, \\lambda) = f(x) + \\lambda g(x)$",
            },
            visual_action_to_board_action(
                {"action": "open_figure", "figure_id": "fig_1", "label": "Tổng quan"},
                [{"figure_id": "fig_1", "title": "Hình 1", "image_url": "/api/assets/d/f1.png", "page_number": 14}],
            ),
            visual_action_to_board_action(
                {"action": "spotlight", "figure_id": "fig_1", "box_2d": [100, 120, 300, 400], "label": "Nút thắt"},
                [{"figure_id": "fig_1", "title": "Hình 1", "image_url": "/api/assets/d/f1.png", "page_number": 14}],
            ),
            {
                "op": "pin_figure",
                "id": "stu_crop_1",
                "figure_id": "stu_crop_1",
                "title": "Vùng cắt Trang 14",
                "page_number": 14,
                "image_url": "/api/assets/d/page_14.png",
                "crop_box": [120, 80, 420, 620],
                "source_kind": "student",
            },
            {
                "op": "pin_figure",
                "id": "stu_crop_2",
                "figure_id": "stu_crop_2",
                "title": "Vùng cắt Trang 15",
                "page_number": 15,
                "image_url": "/api/assets/d/page_15.png",
                "crop_box": [200, 100, 500, 700],
                "source_kind": "student",
            },
        ],
    )

    items = state["sheets"][0]["items"]
    excerpts = [it for it in items if it["op"] == "pin_excerpt"]
    figs = [it for it in items if it["op"] == "pin_figure"]
    assert len(excerpts) == 1
    assert excerpts[0]["page_number"] == 14
    assert len(figs) == 3  # 1 merged AI fig_1 + 2 distinct student crops
    ai_fig = next(f for f in figs if f["figure_id"] == "fig_1")
    assert ai_fig["visual_action"]["action"] == "spotlight"
    assert ai_fig["visual_action"]["label"] == "Nút thắt"

    summary = summarize_board_state_for_prompt(state)
    assert "Định lý Lagrange" not in summary or "pin_excerpt" in summary
    assert "page_number" in summary
    assert "stu_crop_2" in summary


def test_professor_stream_run_auto_folds_visual_action_into_board_state():
    class _StreamingPinLLM:
        def stream(self, messages):
            chunks = [
                '[[BOARD:{"op":"pin_excerpt","id":"ex_s","title":"Giả thiết","page_number":3,"markdown":"$y = Wx + b$"}]]',
                "Hãy đối chiếu trích đoạn sách bên phải. ",
                '[[VISUAL:{"action":"spotlight","figure_id":"fig_1","box_2d":[50,60,300,320],"label":"Lớp tuyến tính"}]]',
                "Đèn spotlight đã rọi thẳng lên thẻ hình ngay trên Bảng Nháp.",
            ]
            for ch in chunks:
                yield SimpleNamespace(content=ch)

    agent = ProfessorAgent(llm_service=SimpleNamespace(chat_llm=_StreamingPinLLM()))
    bb = BlackboardState(user_id="u1", target_file="nn.pdf", target_section="Linear Layer")
    bb.artifacts["visual_figures"] = [
        {
            "figure_id": "fig_1",
            "title": "Hình 1: Linear Block",
            "image_url": "/api/assets/nn/fig_1.png",
            "page_number": 3,
            "hotspots": [],
        }
    ]
    task = AgentTask(task_id="prof_pin", agent_name="professor", instruction="Giảng về lớp tuyến tính.")

    events = list(agent.stream_run(task, bb))
    board_evts = [ev["board_action"] for ev in events if ev["type"] == "board_action"]
    visual_evts = [ev["visual_action"] for ev in events if ev["type"] == "visual_action"]

    assert len(visual_evts) == 1
    assert len(board_evts) == 2
    assert board_evts[0]["op"] == "pin_excerpt"
    assert board_evts[1]["op"] == "pin_figure"
    assert board_evts[1]["image_url"] == "/api/assets/nn/fig_1.png"

    items = bb.artifacts["board_state"]["sheets"][0]["items"]
    assert [it["op"] for it in items] == ["pin_excerpt", "pin_figure"]


class _StubProfessorVisualBoard(BaseAgent):
    name = "professor"
    role = "Socratic Professor"

    def run(self, task, blackboard):
        beat_idx = int((task.metadata or {}).get("beat_idx", 0) or 0)
        if beat_idx == 0:
            return self._build_result(task, "Khối Attention tính trọng số ngữ cảnh.", confidence=0.95)
        return self._build_result(
            task,
            "Ví dụ minh họa trọng số QKV.",
            confidence=0.9,
            metadata={"lesson_complete": True},
        )


def test_visual_checkpoint_pins_figure_and_updates_comparison_on_board():
    step_data = {
        "step_title": "Self-Attention",
        "main_entities": ["Attention"],
        "figures": [
            {
                "figure_id": "sec_0_fig_1",
                "title": "Hình 1: Softmax Gate",
                "image_url": "/api/assets/doc/sec_0_fig_1.png",
                "page_number": 7,
                "hotspots": [{"id": "hs_1", "label": "Softmax Gate", "box_2d": [200, 200, 400, 400]}],
            }
        ],
    }

    gdb = _InMemoryBoardGraphDB()
    rt = MultiAgentRuntime(critic_enabled=False, stream_agent_outputs=True, graph_db=gdb)
    rt.agents["professor"] = _StubProfessorVisualBoard()

    pause_events = list(
        rt.execute_learning(
            user_id="u1",
            target_file="attn.pdf",
            target_section="Sec 1",
            step_data=step_data,
            macro_context="Self-attention uses softmax weights.",
            interactive_checkpoints=True,
        )
    )
    ckpt = next(ev for ev in pause_events if ev.get("type") == "socratic_checkpoint")
    board_items = ckpt["session"]["board_state"]["sheets"][0]["items"]
    pinned = [it for it in board_items if it["op"] == "pin_figure"]
    assert len(pinned) == 1
    assert pinned[0]["figure_id"] == "sec_0_fig_1"

    wrong_resume = list(
        rt.resume_learning(
            user_id="u1",
            target_file="attn.pdf",
            target_section="Sec 1",
            action="answer",
            selected_box=[800, 800, 900, 900],
        )
    )
    wrong_pin_ev = next(
        ev["board_action"]
        for ev in wrong_resume
        if ev.get("type") == "board_action" and ev["board_action"]["op"] == "pin_figure"
    )
    assert wrong_pin_ev["visual_action"]["action"] == "compare_regions"
    assert wrong_pin_ev["visual_action"]["student_box"] == [800, 800, 900, 900]


def test_support_agent_unfolds_below_student_pinned_excerpt_and_folds_visual():
    class _StudentPinLLM:
        def invoke(self, messages, **kwargs):
            return MagicMock(
                content=(
                    '{"action": "answer", '
                    '"response": "Thầy đã giải thích chi tiết ngay bên dưới đoạn em vừa ghim.", '
                    '"verified_concepts": [], '
                    '"visual_actions": [{"action": "spotlight", "figure_id": "fig_s", "box_2d": [10, 20, 300, 400], "label": "Định nghĩa"}], '
                    '"board_actions": [{"op": "note", "id": "note_stu_1", "text": "Số hạng thứ hai giúp chuẩn hóa phương sai."}]}'
                )
            )

    agent = SupportAgent(llm=_StudentPinLLM())
    board_ctx = {
        "active_sheet_id": "sheet_1",
        "sheets": [
            {
                "sheet_id": "sheet_1",
                "title": "Tờ 1",
                "items": [
                    {
                        "id": "stu_ex_1",
                        "op": "pin_excerpt",
                        "title": "Đoạn em ghim từ giáo trình",
                        "markdown": "Var(X) = E[X^2] - (E[X])^2",
                        "page_number": 9,
                        "source_kind": "student",
                    }
                ],
            }
        ],
    }
    res = agent.route_and_answer(
        query="Thầy giải thích công thức phương sai em vừa ghim nhé!",
        semantic_memory=[],
        recent_history=[],
        board_context=board_ctx,
        focused_element_id="stu_ex_1",
        visual_figures=[{"figure_id": "fig_s", "title": "Hình S", "image_url": "/api/assets/d/fs.png", "page_number": 9}],
    )

    ops = [b["op"] for b in res["board_actions"]]
    assert ops == ["note", "pin_figure"]
    assert res["board_actions"][0]["insert_after"] == "stu_ex_1"
    assert res["board_actions"][1]["insert_after"] == "stu_ex_1"
    assert res["board_actions"][1]["image_url"] == "/api/assets/d/fs.png"
