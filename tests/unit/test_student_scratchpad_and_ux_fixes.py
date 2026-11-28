"""Unit tests for Phase 12 bare LaTeX wrapping, inline board step refs, and auto-sheet separation."""

from runtime.engine import RuntimeEngine
from runtime.protocols import (
    _strip_board_tags,
    apply_board_actions,
    has_remediation_intent,
    normalize_board_action,
    summarize_board_state_for_prompt,
    wrap_bare_latex_in_prose,
)


def test_wrap_bare_latex_in_prose_fixes_unwrapped_tex_without_double_wrapping():
    raw = "Tính định thức của ma trận (A - \\lambda I) với \\lambda_1 và giữ nguyên $A v = \\lambda v$."
    wrapped = wrap_bare_latex_in_prose(raw)
    assert "$(A - \\lambda I)$" in wrapped
    assert "$\\lambda_1$" in wrapped
    assert "$A v = \\lambda v$" in wrapped
    assert "$$" not in wrapped


def test_normalize_board_action_wraps_bare_latex_in_narration_and_hint():
    act = normalize_board_action(
        {
            "op": "write_eq",
            "id": "eq_det",
            "latex": "\\det(A - \\lambda I) = 0",
            "narration": "Tìm nghiệm từ (A - \\lambda I) và \\lambda_1.",
            "hint": "Thay \\lambda vào đường chéo.",
        }
    )
    assert act is not None
    assert "$(A - \\lambda I)$" in act["narration"]
    assert "$\\lambda_1$" in act["narration"]
    assert "$\\lambda$" in act["hint"]


def test_strip_board_tags_inserts_inline_ref_without_double_brackets():
    raw = (
        "Đặt nhân tử chung với ma trận đơn vị $I$:\n"
        '[[BOARD:{"op":"transform_eq","id":"eq_5","latex":"(A - \\\\lambda I)v = 0"}]]\n'
        '[[BOARD:{"op":"emphasize","target_id":"eq_5","color":"amber","label":"Mấu chốt"}]]\n'
        "Tiếp theo xét định thức."
    )
    cleaned = _strip_board_tags(raw)
    assert "[[" not in cleaned
    assert "[↗ #eq_5](board:eq_5)" in cleaned
    assert "Tiếp theo xét định thức." in cleaned


def test_auto_topic_sheet_separation_and_student_scratchpad_protection():
    assert has_remediation_intent("Thầy giảng bù trực quan phần vừa làm sai nhé!") is True

    teacher_board = apply_board_actions(
        None,
        [{"op": "write_eq", "id": "eq_1", "latex": "A v = \\lambda v"}],
        default_title="Tờ nháp 1",
    )
    ex_sheet = RuntimeEngine._prepare_auto_topic_sheet(
        teacher_board, "Cho em 1 câu bài tập ngắn trên bảng", ""
    )
    assert ex_sheet is not None
    assert ex_sheet["op"] == "new_sheet"
    assert ex_sheet["title"] == "Bài tập thực hành"

    rem_sheet = RuntimeEngine._prepare_auto_topic_sheet(
        teacher_board, "Thầy giảng bù giúp em Định thức đặc trưng nhé!", ""
    )
    assert rem_sheet is not None
    assert rem_sheet["op"] == "new_sheet"
    assert rem_sheet["title"] == "Giảng bù & Gỡ rối"

    # Focused click stays on same sheet
    assert RuntimeEngine._prepare_auto_topic_sheet(teacher_board, "Bung bước #eq_1", "eq_1") is None

    # Student scratchpad stays active when asking Thầy to check nháp, and opens new sheet for unrelated Q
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
                "latex": "(2 - \\lambda)(3 - \\lambda) = 0",
                "source_kind": "student",
            },
        ],
    )
    assert stu_board["sheets"][0]["sheet_kind"] == "student"
    summary = summarize_board_state_for_prompt(stu_board)
    assert '"sheet_kind": "student"' in summary
    assert '"by": "student"' in summary

    assert (
        RuntimeEngine._prepare_auto_topic_sheet(
            stu_board, "Thầy kiểm tra giúp em từng dòng nháp trên tờ này nhé!", ""
        )
        is None
    )
    protect_sheet = RuntimeEngine._prepare_auto_topic_sheet(
        stu_board, "Phân rã SVD là gì vậy thầy?", ""
    )
    assert protect_sheet is not None
    assert protect_sheet["op"] == "new_sheet"
    assert protect_sheet["sheet_kind"] == "teacher"
