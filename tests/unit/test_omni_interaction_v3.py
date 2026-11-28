"""Unit tests for Phase 13 Omni-Interaction v3.0 (Lab-on-Board, Red/Green Chalk, Focus Routing)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from agents.base import AgentResult
from agents.simulation_agent import SimulationAgent
from api.app import create_app
from api.dependencies import get_learning_app
from core.schemas import AgentMessage, AgentTask, BlackboardState
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import SupportAgent
from runtime.protocols import (
    _strip_board_tags,
    apply_board_actions,
    normalize_board_action,
    summarize_board_state_for_prompt,
)


def test_pin_simulation_protocol_normalization_dedup_and_inline_ref():
    act = normalize_board_action(
        {
            "op": "pin_simulation",
            "id": "sim_card_1",
            "simulation_id": "sim_eigen_1",
            "title": "Biến đổi tuyến tính 2×2",
            "narration": "Quan sát hướng của v khi kéo góc theta.",
            "simulation": {"simulation_id": "sim_eigen_1", "title": "Lab", "html_code": "<canvas></canvas>"},
            "preset_params": {"rate": 1.8},
        }
    )
    assert act is not None
    assert act["op"] == "pin_simulation"
    assert act["simulation_id"] == "sim_eigen_1"
    assert act["preset_params"] == {"rate": 1.8}

    board = apply_board_actions(None, [act])
    updated_act = {**act, "narration": "Cập nhật góc mới."}
    board2 = apply_board_actions(board, [updated_act])
    assert len(board2["sheets"][0]["items"]) == 1
    assert board2["sheets"][0]["items"][0]["narration"] == "Cập nhật góc mới."

    summary = summarize_board_state_for_prompt(board2)
    assert "sim_eigen_1" in summary

    raw = 'Em xem mô phỏng trực tiếp nhé:\n[[BOARD:{"op":"pin_simulation","id":"sim_card_1","simulation_id":"sim_eigen_1"}]]'
    cleaned = _strip_board_tags(raw)
    assert "[[" not in cleaned
    assert "[↗ #sim_card_1](board:sim_card_1)" in cleaned


def test_light_studio_simulation_agent_and_optional_focus_route():
    agent = SimulationAgent(llm_service=None)
    task = AgentTask(
        task_id="sim_light_test",
        agent_name="simulation",
        instruction="Eigenvalue intuition",
        requires_critic=False,
    )
    bb = BlackboardState(user_id="u1", target_file="la.pdf", target_section="1.1 Eigen")
    res = agent.run(task, bb)
    assert res.success is True
    sim = res.message.metadata["simulation"]
    assert len(sim["parameters"]) == 3
    assert "#F8FAFC" in sim["html_code"]
    assert "OMNI_SIMULATION_CHANGE" in sim["html_code"]
    assert "OMNI_SET_PARAMS" in sim["html_code"]
    assert sim["target_param"] == "rate"
    assert sim["teacher_preset"]["rate"] == 1.8

    fake_facade = MagicMock()
    fake_facade.generate_simulation.return_value = sim
    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: fake_facade

    with TestClient(app) as client:
        resp = client.post(
            "/api/documents/la.pdf/simulation",
            json={"user_id": "u1", "section": "1.1 Eigen", "focus": "Ma trận tam giác trên 2x2"},
        )
    assert resp.status_code == 200
    fake_facade.generate_simulation.assert_called_once_with(
        user_id="u1",
        file_name="la.pdf",
        section_name="1.1 Eigen",
        focus="Ma trận tam giác trên 2x2",
    )


def test_runtime_spawn_simulation_folds_pin_simulation_onto_board():
    class FakeProf:
        def run(self, task, blackboard):
            return AgentResult(
                task_id=task.task_id,
                agent_name="professor",
                success=True,
                confidence=0.95,
                message=AgentMessage(
                    agent_name="professor",
                    role="Socratic Professor",
                    content="Cùng thử trực giác qua mô phỏng bên phải.",
                    metadata={
                        "board_actions": [],
                        "spawn_simulation": {"focus": "Gradient convergence rate"},
                    },
                ),
            )

    runtime = MultiAgentRuntime.__new__(MultiAgentRuntime)
    runtime.critic_enabled = False
    runtime.stream_agent_outputs = True
    runtime.agents = {
        "professor": FakeProf(),
        "simulation": SimulationAgent(llm_service=None),
    }

    bb = BlackboardState(user_id="u1", target_file="opt.pdf", target_section="1.1 GD")
    events = list(
        runtime._execute_professor_beat(
            beat_idx=0,
            instruction="Explain convergence",
            blackboard=bb,
            interactive=False,
        )
    )
    board_evs = [e for e in events if e.get("type") == "board_action"]
    assert len(board_evs) == 1
    assert board_evs[0]["board_action"]["op"] == "pin_simulation"
    items = bb.artifacts["board_state"]["sheets"][0]["items"]
    assert any(it.get("op") == "pin_simulation" for it in items)


def test_support_agent_student_scratchpad_red_green_chalk_grading():
    class FakeStreamLLM:
        def invoke(self, _messages):
            return SimpleNamespace(
                content=(
                    'Em làm bước 1 rất chuẩn, còn bước 2 chú ý điều kiện vector khác không nhé!\n'
                    '[[BOARD:{"op":"emphasize","target_id":"stu_step_1","color":"emerald","label":"Đúng"}]]'
                    '[[BOARD:{"op":"strike_out","target_id":"stu_step_2","reason":"Thiếu điều kiện v != 0"}]]'
                    '[[BOARD:{"op":"write_eq","id":"fix_2","insert_after":"stu_step_2","latex":"(A-2I)v=0, v \\neq 0","narration":"Vector riêng bắt buộc phải khác vector không."}]]'
                )
            )

    stu_board = apply_board_actions(
        None,
        [
            {
                "op": "new_sheet",
                "id": "stu_sheet_1",
                "sheet_id": "stu_sheet_1",
                "sheet_kind": "student",
                "source_kind": "student",
                "title": "Nháp của em 1",
            },
            {
                "op": "write_eq",
                "id": "stu_step_1",
                "latex": "(2-\\lambda)(3-\\lambda)=0",
                "source_kind": "student",
            },
            {
                "op": "write_eq",
                "id": "stu_step_2",
                "latex": "v = 0",
                "source_kind": "student",
            },
        ],
    )

    support = SupportAgent(llm=FakeStreamLLM())
    events = list(
        support.stream_answer(
            query="Thầy chấm giúp em tờ nháp này xem đúng chưa!",
            semantic_memory=[],
            recent_history=[],
            board_context=stu_board,
        )
    )
    done = next(ev for ev in events if ev.get("type") == "answer_done")
    ops = [a["op"] for a in done["board_actions"]]
    assert "emphasize" in ops
    assert "strike_out" in ops
    assert "write_eq" in ops
    assert all(a.get("sheet_id") == "stu_sheet_1" for a in done["board_actions"])

    graded_board = apply_board_actions(stu_board, done["board_actions"])
    stu_items = graded_board["sheets"][0]["items"]
    assert stu_items[0]["filled_correct"] is True
    assert stu_items[1]["struck_out"] is True
    assert stu_items[2]["id"] == "fix_2"
