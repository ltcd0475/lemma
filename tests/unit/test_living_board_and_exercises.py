"""Unit tests for Phase 11 Living Line-by-Line Chalkboard & Interactive Board Exercises."""

from unittest.mock import MagicMock

from agents.professor_agent import ProfessorAgent
from core.schemas import AgentTask, BlackboardState
from runtime.engine import SupportAgent
from runtime.protocols import (
    apply_board_actions,
    extract_professor_directives,
    has_exercise_intent,
    summarize_board_state_for_prompt,
)


class _Chunk:
    def __init__(self, content: str):
        self.content = content


def test_has_exercise_intent_detection():
    assert has_exercise_intent("Cho em 1 bài tập ngắn về trị riêng nhé") is True
    assert has_exercise_intent("Bài tập ngắn kiểm chứng lại") is True
    assert has_exercise_intent("Give me a practice problem on SVD") is True
    assert has_exercise_intent("Thầy giải thích giúp em giá trị riêng là gì?") is False
    assert has_exercise_intent("Tại sao cần phân rã ma trận?") is False


def test_extract_directives_pairs_trailing_prose_into_narration_and_assigns_steps():
    raw = (
        'Em nhìn lên bảng nhé.\n'
        '[[BOARD:{"op":"write_eq","id":"eq_1","latex":"A v = \\\\lambda v","note":"Phương trình trị riêng"}]]\n'
        'Ở bước này, ma trận $A$ tác động lên $v$ chỉ co giãn $v$ đúng bằng hệ số $\\lambda$.\n'
        '[[BOARD:{"op":"transform_eq","from_id":"eq_1","id":"eq_2","latex":"(A - \\\\lambda I)v = 0","reason":"Chuyển vế","narration":"Lời giảng sẵn từ LLM"}]]\n'
        '[[BOARD:{"op":"trace_step","table_id":"t1","headers":["step","lambda"],"row_values":["1","3"]}]]\n'
        'Khởi tạo giá trị thử đầu tiên trên bảng.'
    )
    directives = extract_professor_directives(raw)
    actions = directives["board_actions"]
    assert len(actions) == 3
    assert "ma trận $A$" in actions[0]["narration"]
    assert actions[1]["narration"] == "Lời giảng sẵn từ LLM"
    assert "Khởi tạo giá trị thử" in actions[2]["narration"]

    # Applying actions twice must preserve step numbers cleanly & never duplicate trace rows
    state = apply_board_actions(None, actions, default_title="SVD")
    items = state["sheets"][0]["items"]
    assert [it["step_no"] for it in items] == [1, 2, 3]
    assert len(items[2]["rows"]) == 1

    # Re-applying the same trace row is idempotent
    state2 = apply_board_actions(state, actions, default_title="SVD")
    assert len(state2["sheets"][0]["items"][2]["rows"]) == 1


def test_fill_blank_retry_grade_and_prompt_summary():
    state = apply_board_actions(
        None,
        [
            {
                "op": "fill_blank",
                "id": "ex_1",
                "title": "Bài tập tìm trị riêng",
                "question": "Cho ma trận chéo $\\text{diag}(2, 5)$, trị riêng lớn nhất là bao nhiêu?",
                "prompt_latex": "\\lambda_{\\max} = [?]",
                "expected": "5",
                "choices": ["2", "5"],
            }
        ],
    )
    item = state["sheets"][0]["items"][0]
    assert item["step_no"] == 1
    assert "diag}(2, 5)" in item["markdown"]

    # Wrong answer strikes out and allows retry
    state = apply_board_actions(
        state,
        [{"op": "strike_out", "target_id": "ex_1", "reason": "Hãy kiểm tra phần tử lớn hơn trên đường chéo"}],
    )
    assert state["sheets"][0]["items"][0]["struck_out"] is True
    assert state["sheets"][0]["items"][0]["filled_correct"] is False

    # Repeat same strike_out does not append duplicate annotation
    state = apply_board_actions(
        state,
        [{"op": "strike_out", "target_id": "ex_1", "reason": "Hãy kiểm tra phần tử lớn hơn trên đường chéo"}],
    )
    assert len(state["sheets"][0]["items"][0]["annotations"]) == 1

    # Correct answer turns green and clears strike_out
    state = apply_board_actions(
        state,
        [{"op": "emphasize", "target_id": "ex_1", "color": "emerald", "label": "5"}],
    )
    solved = state["sheets"][0]["items"][0]
    assert solved["struck_out"] is False
    assert solved["filled_correct"] is True
    assert solved["filled_value"] == "5"

    summary = summarize_board_state_for_prompt(state)
    assert '"fill_blank"' in summary
    assert '"expected": "5"' in summary
    assert '"filled_correct": true' in summary


def test_support_agent_stream_answer_exercise_safety_net_and_explicit_board_card():
    # Case 1: LLM forgets [[BOARD:...]] when student asks for an exercise -> safety net promotes it to Board
    class _PlainExerciseLLM:
        def stream(self, messages):
            sys_msg = messages[0][1]
            assert "MANDATORY BOARD EXERCISE MODE" in sys_msg
            yield _Chunk("Cho ma trận A = [[1, 0], [0, 4]]. Em hãy tìm định thức của A?")

    support_fallback = SupportAgent(llm=_PlainExerciseLLM(), stream_llm=_PlainExerciseLLM())
    events = list(
        support_fallback.stream_answer(
            query="Cho em 1 bài tập ngắn về ma trận nhé!",
            semantic_memory=[],
            recent_history=[],
            macro_context="Định thức ma trận chéo bằng tích đường chéo chính.",
        )
    )
    board_evs = [e for e in events if e.get("type") == "board_action"]
    assert any(e["board_action"]["op"] == "fill_blank" for e in board_evs)
    done_ev = next(e for e in events if e.get("type") == "answer_done")
    assert any(b["op"] == "fill_blank" for b in done_ev["board_actions"])
    assert "Bảng nháp bên phải" in done_ev["content"]

    # Case 2: LLM emits explicit [[BOARD:{"op":"fill_blank",...}]] -> preserved as-is without duplicate card
    class _ExplicitBoardExerciseLLM:
        def stream(self, messages):
            yield _Chunk(
                'Thầy ghi bài tập lên bảng nha.\n'
                '[[BOARD:{"op":"fill_blank","id":"ex_eigen","title":"Tính nhanh","markdown":"Tính $\\\\det(2I_2)$",'
                '"prompt_latex":"\\\\det(2I_2) = [?]","expected":"4","choices":["2","4"],"hint":"Nhân hai phần tử chéo"}]]'
            )

    support_explicit = SupportAgent(llm=_ExplicitBoardExerciseLLM(), stream_llm=_ExplicitBoardExerciseLLM())
    events2 = list(
        support_explicit.stream_answer(
            query="Cho em 1 câu bài tập ngắn",
            semantic_memory=[],
            recent_history=[],
        )
    )
    fill_cards = [
        e["board_action"]
        for e in events2
        if e.get("type") == "board_action" and e["board_action"]["op"] == "fill_blank"
    ]
    assert len(fill_cards) == 1
    assert fill_cards[0]["id"] == "ex_eigen"
    assert fill_cards[0]["expected"] == "4"


def test_support_agent_grading_mode_prompt_when_answering_board_exercise():
    seen_prompts = []

    class _GradingLLM:
        def stream(self, messages):
            seen_prompts.append(messages[0][1])
            yield _Chunk(
                'Chính xác!\n'
                '[[BOARD:{"op":"emphasize","target_id":"ex_9","color":"emerald","label":"5"}]]\n'
                '[[BOARD:{"op":"write_eq","id":"sol_1","insert_after":"ex_9","latex":"\\\\det(A)=2\\\\cdot 5=10","narration":"Ma trận chéo có định thức bằng tích các phần tử trên đường chéo."}]]'
            )

    board_ctx = apply_board_actions(
        None,
        [{"op": "fill_blank", "id": "ex_9", "markdown": "Tìm trị riêng lớn nhất", "expected": "5"}],
    )
    support = SupportAgent(llm=_GradingLLM(), stream_llm=_GradingLLM())
    events = list(
        support.stream_answer(
            query="Đáp án của em là 5",
            semantic_memory=[],
            recent_history=[],
            board_context=board_ctx,
            focused_element_id="ex_9",
        )
    )
    assert seen_prompts and "BOARD EXERCISE GRADING MODE" in seen_prompts[0]
    done_ev = next(e for e in events if e.get("type") == "answer_done")
    assert len(done_ev["board_actions"]) == 2
    assert done_ev["board_actions"][1]["insert_after"] == "ex_9"
    assert "đường chéo" in done_ev["board_actions"][1]["narration"]


def test_professor_agent_stream_run_preserves_narration_and_no_duplicate_trace():
    class _FakeProfLLM:
        def stream(self, messages):
            yield _Chunk(
                'Em xem Bước 1 trên bảng nhé.\n'
                '[[BOARD:{"op":"write_eq","id":"eq_svd","latex":"M = U \\\\Sigma V^T"}]]\n'
                'Phân rã SVD tách bất kỳ ma trận thực nào thành tích ba ma trận chuẩn tắc.\n'
                '[[BOARD:{"op":"trace_step","table_id":"t_svd","headers":["k","sigma"],"row_values":["1","9.2"]}]]\n'
                'Giá trị kỳ dị đầu tiên mang nhiều phương sai nhất.'
            )

    llm_svc = MagicMock()
    llm_svc.stream_llm = _FakeProfLLM()
    llm_svc.chat_llm = _FakeProfLLM()
    prof = ProfessorAgent(llm_service=llm_svc)
    bb = BlackboardState(target_file="doc.md", target_section="SVD")
    task = AgentTask(task_id="t1", agent_name="professor", instruction="Giảng SVD")

    events = list(prof.stream_run(task, bb))
    final_res = next(e["result"] for e in events if e.get("type") == "_professor_result")
    board_items = bb.artifacts["board_state"]["sheets"][0]["items"]
    assert len(board_items) == 2
    assert "ba ma trận" in board_items[0]["narration"]
    assert board_items[0]["step_no"] == 1
    assert board_items[1]["step_no"] == 2
    assert len(board_items[1]["rows"]) == 1
    assert len(final_res.message.metadata["board_actions"]) == 2
