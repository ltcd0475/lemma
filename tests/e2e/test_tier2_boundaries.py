"""Tier 2 Boundary & Corner-Case Opaque-Box E2E Tests for Lemma Stage 1 (F1–F7).

Covers Boundary Value Analysis (BVA), clamping, cooldown anti-spam windows,
malformed/spoofed directives, authorization/lifecycle edge cases, and
negative/validation boundaries for Stage 2–4 extension contracts.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
from typing import Any, Dict, Iterator, List, Optional, Tuple
import uuid

import pytest
from pydantic import ValidationError

from core.extension_contracts import (
    ChapterProjectLink,
    CodeFileBuffer,
    CodeWorkbenchSession,
    DisciplineProfile,
    IngestionModeConfig,
    InlinePRReview,
    LosslessModeSwitchRequest,
    LosslessModeSwitchResult,
    PRReviewComment,
    ProjectDeliverable,
    ProjectMilestone,
    ProjectStudioWorkspace,
    SymbolicDryRunTrace,
    SymbolicTraceStep,
)
from core.schemas import QuizTelemetry, ReaderTelemetry, WorkspaceTelemetrySnapshot

pytestmark = [pytest.mark.e2e, pytest.mark.stage1]


@contextmanager
def _ws_connect(ws_url: str, session_id: str) -> Iterator[Any]:
    ws_sync = pytest.importorskip("websockets.sync.client")
    with ws_sync.connect(f"{ws_url}/api/ws/session/{session_id}", open_timeout=10, close_timeout=5) as ws:
        hello = json.loads(ws.recv(timeout=5))
        assert hello["type"] == "CONNECTED"
        yield ws


def _collect_chat_events(ws: Any, max_frames: int = 80) -> List[Dict[str, Any]]:
    collected: List[Dict[str, Any]] = []
    for _ in range(max_frames):
        frame = json.loads(ws.recv(timeout=12))
        if frame.get("type") == "ERROR":
            raise AssertionError(f"Unexpected WS ERROR frame: {frame}")
        if frame.get("type") == "CHAT_STREAM_EVENT":
            ev_payload = frame.get("payload") or {}
            collected.append(ev_payload)
            if ev_payload.get("kind") in {"final", "error"}:
                break
        elif frame.get("type") == "UI_ACTION":
            collected.append({"kind": "ui_action", "payload": frame.get("payload") or {}})
    return collected


def _extract_ui_action(ev_payload: Dict[str, Any]) -> Dict[str, Any]:
    inner = ev_payload.get("payload") or {}
    if isinstance(inner, dict) and isinstance(inner.get("ui_action"), dict):
        return inner["ui_action"]
    if isinstance(inner, dict):
        return inner
    return {}


def _recv_until_type(ws: Any, target_type: str, max_frames: int = 25) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    seen: List[Dict[str, Any]] = []
    for _ in range(max_frames):
        frame = json.loads(ws.recv(timeout=8))
        seen.append(frame)
        if frame.get("type") == target_type:
            return frame, seen
    return None, seen


def _extract_chat_text(events: List[Dict[str, Any]]) -> str:
    deltas = [
        str(ev.get("content") or "")
        for ev in events
        if ev.get("kind") in {"token_delta", "chunk"} and ev.get("content")
    ]
    if deltas:
        return "".join(deltas)
    for ev in reversed(events):
        if ev.get("kind") == "final" and ev.get("content"):
            return str(ev["content"])
    return ""


# ==============================================================================
# F1 Boundaries: Telemetry Clamping, Budget, Malformed & Fallback (5 tests)
# ==============================================================================


def test_f1_boundary_empty_minimal_telemetry_snapshot(api_client: Any, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    resp = api_client.post(
        "/api/chat",
        json={
            "user_id": "guest_01",
            "query": "Trị riêng là gì?",
            "mode": "LOCAL_QA",
            "target_file": seed["doc_id"],
            "target_section": seed["sections"][0],
            "course_id": seed["course_id"],
            "workspace_telemetry": {},
        },
    )
    assert resp.status_code == 200
    assert resp.json().get("content")
    assert len(e2e_backend.get_recorded_prompts()) >= 1


def test_f1_boundary_oversized_highlight_and_question_clamped(api_client: Any, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    long_highlight = ("HIGHLIGHT_HEAD_" + "A" * 585) + "TAIL_SHOULD_BE_CLAMPED_XYZ"
    long_question = ("QUESTION_HEAD_" + "B" * 286) + "Q_TAIL_CLAMPED_UVW"

    snap = WorkspaceTelemetrySnapshot(
        reader=ReaderTelemetry(is_open=True, highlighted_text=long_highlight),
        quiz=QuizTelemetry(current_question_text=long_question),
    )
    assert len(snap.reader.highlighted_text) == 600
    assert len(snap.quiz.current_question_text) == 300

    e2e_backend.reset_llm()
    resp = api_client.post(
        "/api/chat",
        json={
            "user_id": "guest_01",
            "query": "Kiểm tra giới hạn độ dài telemetry",
            "mode": "LOCAL_QA",
            "target_file": seed["doc_id"],
            "target_section": seed["sections"][0],
            "course_id": seed["course_id"],
            "workspace_telemetry": {
                "active_tab": "quiz",
                "reader": {"is_open": True, "page_number": 1, "highlighted_text": long_highlight},
                "quiz": {"current_question_text": long_question},
            },
        },
    )
    assert resp.status_code == 200
    joined = "\n".join(e2e_backend.get_recorded_prompts())
    assert "HIGHLIGHT_HEAD_" in joined
    assert "TAIL_SHOULD_BE_CLAMPED_XYZ" not in joined
    assert "Q_TAIL_CLAMPED_UVW" not in joined


def test_f1_boundary_telemetry_prompt_summary_strictly_bounded(api_client: Any, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    uid_suffix = uuid.uuid4().hex[:8]
    base_uid = f"t2_f1_base_{uid_suffix}"
    rich_uid = f"t2_f1_rich_{uid_suffix}"

    # Baseline prompt with no telemetry (isolated user_id so chat history does not drift)
    e2e_backend.reset_llm()
    r1 = api_client.post(
        "/api/chat",
        json={
            "user_id": base_uid,
            "query": "What is an eigenvalue?",
            "mode": "LOCAL_QA",
            "target_file": seed["doc_id"],
            "target_section": seed["sections"][0],
            "course_id": seed["course_id"],
        },
    )
    assert r1.status_code == 200
    baseline_prompts = e2e_backend.get_recorded_prompts()
    assert baseline_prompts
    baseline_len = max(len(p) for p in baseline_prompts)

    # Maximal telemetry across all nested sub-models
    max_tel = {
        "captured_at_ms": 1733130000000,
        "user_id": rich_uid,
        "language": "en",
        "studio_theme": "dark",
        "course_id": seed["course_id"],
        "document_name": seed["doc_id"],
        "section_name": "Section 1: Eigenvalues and Characteristic Polynomials Extended",
        "subsection_idx": 1,
        "course_view_mode": "section",
        "depth_mode": "deep",
        "active_tab": "graph",
        "quiz_sub_mode": "quiz",
        "stage_lock": "split",
        "is_tutor_collapsed": False,
        "reader": {
            "is_open": True,
            "mode": "pdf",
            "page_number": 2,
            "source_file": seed["doc_id"],
            "section": seed["sections"][0],
            "highlighted_text": "BOUNDARY_HL_" + ("H" * 1188),
            "crop_box": [10, 20, 300, 400],
            "zoom_pct": 125,
            "dwell_seconds": 65,
        },
        "board": {
            "active_sheet_id": "sheet_max",
            "active_sheet_kind": "student",
            "active_item_id": "item_99",
            "sheets_count": 4,
            "items_count": 12,
            "drawing_mode": True,
        },
        "graph": {
            "selected_node_id": "Eigenvalue",
            "selected_node_label": "Trị riêng",
            "has_misconception": True,
            "misconception_detail": "Confuses eigenvalue with determinant across square matrices " * 6,
            "scope": "all",
        },
        "quiz": {
            "total_questions": 5,
            "answered_count": 3,
            "current_question_idx": 2,
            "current_question_text": "BOUNDARY_Q_" + ("Q" * 589),
            "answer_change_count": 4,
            "is_graded": False,
            "score": None,
            "due_fsrs_count": 2,
            "active_fsrs_concept_id": "Eigenvalue",
            "is_fsrs_revealed": True,
        },
        "simulation": {
            "active_simulation_id": "sim_eigen_1",
            "title": "Eigenvalue 2D Scaling Matrix Explorer",
            "widget_values": {f"param_{i}": i * 0.5 for i in range(20)},
        },
        "lesson": {
            "has_active_session": True,
            "status": "paused",
            "current_step_idx": 1,
            "total_steps": 4,
            "paused_concept": "Eigenvalue",
        },
    }
    e2e_backend.reset_llm()
    r2 = api_client.post(
        "/api/chat",
        json={
            "user_id": rich_uid,
            "query": "What is an eigenvalue?",
            "mode": "LOCAL_QA",
            "target_file": seed["doc_id"],
            "target_section": seed["sections"][0],
            "course_id": seed["course_id"],
            "workspace_telemetry": max_tel,
        },
    )
    assert r2.status_code == 200
    rich_prompts = e2e_backend.get_recorded_prompts()
    assert rich_prompts, "Expected FakeChatModel to record at least one prompt for rich telemetry"
    rich_len = max(len(p) for p in rich_prompts)
    rich_joined = "\n".join(rich_prompts)
    telemetry_delta = rich_len - baseline_len
    assert telemetry_delta > 0, (
        f"Expected telemetry summary to expand prompt beyond baseline, got delta={telemetry_delta}"
    )
    assert telemetry_delta <= 1050, f"Telemetry prompt injection exceeded budget: delta={telemetry_delta}"
    assert "BOUNDARY_HL_" in rich_joined
    assert "eigenvalue" in rich_joined.lower()
    assert "graph" in rich_joined.lower()


def test_f1_boundary_partial_and_extra_telemetry_fields_no_500(api_client: Any, ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    resp = api_client.post(
        "/api/chat",
        json={
            "user_id": "guest_01",
            "query": "Giải thích ngắn gọn",
            "mode": "LOCAL_QA",
            "target_file": seed["doc_id"],
            "target_section": seed["sections"][0],
            "workspace_telemetry": {
                "active_tab": "graph",
                "unexpected_future_field": {"nested": [1, 2, 3]},
                "reader": {"page_number": 2, "highlighted_text": None},
            },
        },
    )
    assert resp.status_code == 200

    with _ws_connect(ws_url, f"t2_f1_mal_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Tiếp tục giúp em",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "workspace_telemetry": {"active_tab": "not_a_real_tab"},
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        assert events and events[-1]["kind"] == "final"


def test_f1_boundary_workspace_telemetry_fallback_when_omitted(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    with _ws_connect(ws_url, f"t2_f1_fb_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "guest_01",
                        "workspace_telemetry": {
                            "user_id": "guest_01",
                            "active_tab": "graph",
                            "depth_mode": "express",
                            "reader": {"is_open": True, "page_number": 2, "highlighted_text": "BoundaryFallbackSnippet_55"},
                        },
                    },
                }
            )
        )
        ws.send(json.dumps({"type": "VIDEO_SEEK", "payload": {"currentTime": 1.0}}))
        ack, _ = _recv_until_type(ws, "SYNC_ACK")
        assert ack is not None

        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Kiểm tra ngữ cảnh đã lưu",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        assert events[-1]["kind"] == "final"

    assert "BoundaryFallbackSnippet_55" in "\n".join(e2e_backend.get_recorded_prompts())


# ==============================================================================
# F2 Boundaries: Thresholds, Cooldowns & Suppression (5 tests)
# ==============================================================================


def test_f2_boundary_below_threshold_hesitation_does_not_trigger(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    with _ws_connect(ws_url, f"t2_f2_hes1_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "guest_01",
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": f"quiz_answer_hesitation:{seed['doc_id']}:0",
                        "target_id": "q_0",
                        "metrics": {"answer_change_count": 1, "flips": 1},
                    },
                }
            )
        )
        ws.send(json.dumps({"type": "VIDEO_SEEK", "payload": {"currentTime": 3.0}}))
        ack, seen = _recv_until_type(ws, "SYNC_ACK")
        assert ack is not None
        assert not any(f.get("type") == "IMPLICIT_OBSERVATION" for f in seen)


def test_f2_boundary_below_threshold_dwell_44s_does_not_trigger(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    with _ws_connect(ws_url, f"t2_f2_dwell44_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "guest_01",
                        "kind": "difficult_page_dwell",
                        "fingerprint": f"difficult_page_dwell:{seed['doc_id']}:1",
                        "target_id": f"{seed['doc_id']}:p1",
                        "metrics": {"dwell_seconds": 44, "is_non_trivial": True},
                    },
                }
            )
        )
        ws.send(json.dumps({"type": "VIDEO_SEEK", "payload": {"currentTime": 4.0}}))
        ack, seen = _recv_until_type(ws, "SYNC_ACK")
        assert ack is not None
        assert not any(f.get("type") == "IMPLICIT_OBSERVATION" for f in seen)


def test_f2_boundary_per_fingerprint_cooldown_180s_blocks_duplicate(ws_url: str) -> None:
    sig = {
        "type": "TELEMETRY_SIGNAL",
        "payload": {
            "user_id": "guest_01",
            "kind": "misconception_node_click",
            "fingerprint": "misconception_node_click:Eigenvalue",
            "target_id": "Eigenvalue",
            "metrics": {"has_misconception": True},
        },
    }
    with _ws_connect(ws_url, f"t2_f2_fp_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(json.dumps(sig))
        first, _ = _recv_until_type(ws, "IMPLICIT_OBSERVATION")
        assert first is not None
        assert int(first["payload"]["cooldown_until_ms"]) > 0

        ws.send(json.dumps(sig))
        ws.send(json.dumps({"type": "VIDEO_SEEK", "payload": {"currentTime": 5.0}}))
        ack, seen = _recv_until_type(ws, "SYNC_ACK")
        assert ack is not None
        assert not any(f.get("type") == "IMPLICIT_OBSERVATION" for f in seen)


def test_f2_boundary_global_session_cooldown_blocks_different_signal(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    with _ws_connect(ws_url, f"t2_f2_glob_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "guest_01",
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": f"quiz_answer_hesitation:{seed['doc_id']}:0",
                        "target_id": "q_0",
                        "metrics": {"answer_change_count": 3, "flips": 3},
                    },
                }
            )
        )
        first, _ = _recv_until_type(ws, "IMPLICIT_OBSERVATION")
        assert first is not None

        # Different signal kind & fingerprint immediately inside 90s global cooldown
        ws.send(
            json.dumps(
                {
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "guest_01",
                        "kind": "misconception_node_click",
                        "fingerprint": "misconception_node_click:Eigenvalue",
                        "target_id": "Eigenvalue",
                        "metrics": {"has_misconception": True},
                    },
                }
            )
        )
        ws.send(json.dumps({"type": "VIDEO_SEEK", "payload": {"currentTime": 6.0}}))
        ack, seen = _recv_until_type(ws, "SYNC_ACK")
        assert ack is not None
        assert not any(f.get("type") == "IMPLICIT_OBSERVATION" for f in seen)


def test_f2_boundary_suppressed_when_copilot_disabled_or_thinking(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    with _ws_connect(ws_url, f"t2_f2_sup_{uuid.uuid4().hex[:8]}") as ws:
        # 1. ambient_copilot_enabled = False
        ws.send(
            json.dumps(
                {
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "guest_01",
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": f"quiz_answer_hesitation:{seed['doc_id']}:1",
                        "target_id": "q_1",
                        "metrics": {"answer_change_count": 5, "ambient_copilot_enabled": False},
                    },
                }
            )
        )
        # 2. is_thinking = True
        ws.send(
            json.dumps(
                {
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "guest_01",
                        "kind": "misconception_node_click",
                        "fingerprint": "misconception_node_click:Eigenvalue",
                        "target_id": "Eigenvalue",
                        "metrics": {"has_misconception": True, "is_thinking": True},
                    },
                }
            )
        )
        ws.send(json.dumps({"type": "VIDEO_SEEK", "payload": {"currentTime": 7.0}}))
        ack, seen = _recv_until_type(ws, "SYNC_ACK")
        assert ack is not None
        assert not any(f.get("type") == "IMPLICIT_OBSERVATION" for f in seen)


# ==============================================================================
# F3 Boundaries: Malformed Tags, Unknown Ops, Tier Spoofing & Unicode (5 tests)
# ==============================================================================


def test_f3_boundary_malformed_ui_action_tag_does_not_crash_stream(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        "Xin chào em. [[UI_ACTION:{invalid_json_not_closed]] Tiếp tục giải bài nhé."
    )
    with _ws_connect(ws_url, f"t2_f3_badjson_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Thử directive lỗi",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        assert events and events[-1]["kind"] == "final"

    assert [e for e in events if e.get("kind") == "ui_action"] == []
    spoken = _extract_chat_text(events)
    assert "Xin chào em." in spoken


def test_f3_boundary_unknown_op_dropped_safely(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        '[[UI_ACTION:{"op":"nuke_entire_system","params":{},"label":"bad","reason":"bad"}]] Em tiếp tục học nhé.'
    )
    with _ws_connect(ws_url, f"t2_f3_unkop_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Kiểm tra op lạ",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        assert events and events[-1]["kind"] == "final"

    assert [e for e in events if e.get("kind") == "ui_action"] == []
    spoken = _extract_chat_text(events)
    assert "Em tiếp tục học nhé." in spoken
    assert "[[UI_ACTION:" not in spoken
    assert "nuke_entire_system" not in spoken


def test_f3_boundary_spoofed_tier1_on_tier2_op_overridden_by_server(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        '[[UI_ACTION:{"op":"delete_course","params":{"course_id":"'
        + seed["course_id"]
        + '"},"autonomy_tier":"auto_undo","requires_confirmation":false,"reversible":true,"label":"Xóa môn","reason":"Test spoof"}]]'
    )
    with _ws_connect(ws_url, f"t2_f3_spoof_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Thử giả mạo autonomy tier",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                    },
                }
            )
        )
        events = _collect_chat_events(ws)

    ui_events = [_extract_ui_action(e) for e in events if e.get("kind") == "ui_action"]
    assert len(ui_events) == 1
    assert ui_events[0]["op"] == "delete_course"
    assert ui_events[0]["autonomy_tier"] == "confirm_required"
    assert ui_events[0]["requires_confirmation"] is True
    assert ui_events[0]["reversible"] is False


def test_f3_boundary_missing_optional_params_normalized(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response('[[UI_ACTION:{"op":"open_reader"}]] Đã mở sách.')
    with _ws_connect(ws_url, f"t2_f3_min_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Mở sách",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                    },
                }
            )
        )
        events = _collect_chat_events(ws)

    ui_events = [_extract_ui_action(e) for e in events if e.get("kind") == "ui_action"]
    assert len(ui_events) == 1
    act = ui_events[0]
    assert act["action_id"]
    assert act["op"] == "open_reader"
    assert act["params"] == {}
    assert act["autonomy_tier"] == "auto_undo"
    assert act["requires_confirmation"] is False


def test_f3_boundary_unicode_vietnamese_roundtrip(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    vn_title = "Nháp Đại số Tuyến tính: Trị riêng λ & δ ≠ 0"
    vn_label = "Tạo tờ nháp mới — Đại số"
    vn_highlight = "Định thức det(A - λI) = 0 — kiểm tra dấu λ"
    e2e_backend.queue_llm_response(
        f'[[UI_ACTION:{json.dumps({"op": "create_student_sheet", "params": {"title": vn_title}, "label": vn_label, "reason": "Thực hành"}, ensure_ascii=False)}]]'
    )
    with _ws_connect(ws_url, f"t2_f3_uni_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Tạo tờ nháp tiếng Việt",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "workspace_telemetry": {
                            "language": "vi",
                            "reader": {"is_open": True, "page_number": 1, "highlighted_text": vn_highlight},
                        },
                    },
                },
                ensure_ascii=False,
            )
        )
        events = _collect_chat_events(ws)

    act = _extract_ui_action(next(e for e in events if e.get("kind") == "ui_action"))
    assert act["params"]["title"] == vn_title
    assert act["label"] == vn_label
    assert vn_highlight in "\n".join(e2e_backend.get_recorded_prompts())


# ==============================================================================
# F4 Boundaries: Confirm Nonexistent / Double / Cross-User / Post-Cancel / Clean Overwrite (5 tests)
# ==============================================================================


def test_f4_boundary_confirm_nonexistent_action_id_safe(ws_url: str, api_client: Any, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    before = api_client.get("/api/chat/history", params={"user_id": "guest_01"}).json()["turns"]
    with _ws_connect(ws_url, f"t2_f4_noact_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "guest_01", "action_id": "uia_nonexistent_999", "approved": True},
                }
            )
        )
        ws.send(json.dumps({"type": "VIDEO_SEEK", "payload": {"currentTime": 1.0}}))
        ack, seen = _recv_until_type(ws, "SYNC_ACK")
        assert ack is not None
        assert not any(f.get("type") == "UI_ACTION_CONFIRMED" for f in seen)

    after = api_client.get("/api/chat/history", params={"user_id": "guest_01"}).json()["turns"]
    assert len(after) == len(before)
    assert seed["course_id"]


def test_f4_boundary_double_confirm_does_not_reexecute(ws_url: str, api_client: Any, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        f'[[UI_ACTION:{json.dumps({"op": "clear_chat_history", "params": {"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]}})}]]'
    )
    with _ws_connect(ws_url, f"t2_f4_dbl_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Xóa lịch sử",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        act_id = _extract_ui_action(next(e for e in events if e.get("kind") == "ui_action"))["action_id"]

        # First confirm -> clears history
        ws.send(json.dumps({"type": "UI_ACTION_CONFIRM", "payload": {"user_id": "guest_01", "action_id": act_id, "approved": True}}))
        conf, _ = _recv_until_type(ws, "UI_ACTION_CONFIRMED")
        assert conf is not None

        # Create a fresh chat turn
        r_new = api_client.post(
            "/api/chat",
            json={
                "user_id": "guest_01",
                "query": "New turn after clear",
                "mode": "LOCAL_QA",
                "target_file": seed["doc_id"],
                "target_section": seed["sections"][0],
            },
        )
        assert r_new.status_code == 200
        mid = api_client.get(
            "/api/chat/history",
            params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
        ).json()["turns"]
        assert len(mid) >= 1

        # Replay confirm for same action_id -> must NOT re-execute!
        ws.send(json.dumps({"type": "UI_ACTION_CONFIRM", "payload": {"user_id": "guest_01", "action_id": act_id, "approved": True}}))
        ws.send(json.dumps({"type": "VIDEO_SEEK", "payload": {"currentTime": 2.0}}))
        ack, seen = _recv_until_type(ws, "SYNC_ACK")
        assert ack is not None
        assert not any(f.get("type") == "UI_ACTION_CONFIRMED" for f in seen)

    after = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()["turns"]
    assert len(after) == len(mid)


def test_f4_boundary_wrong_user_cannot_confirm_pending_action(ws_url: str, api_client: Any, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    before = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()["turns"]
    assert len(before) >= 1

    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        f'[[UI_ACTION:{json.dumps({"op": "clear_chat_history", "params": {"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]}})}]]'
    )
    with _ws_connect(ws_url, f"t2_f4_usr_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Xóa chat của guest_01",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        act_id = _extract_ui_action(next(e for e in events if e.get("kind") == "ui_action"))["action_id"]

        # Different user attempts to approve
        ws.send(json.dumps({"type": "UI_ACTION_CONFIRM", "payload": {"user_id": "e2e_en", "action_id": act_id, "approved": True}}))
        ws.send(json.dumps({"type": "VIDEO_SEEK", "payload": {"currentTime": 3.0}}))
        ack, seen = _recv_until_type(ws, "SYNC_ACK")
        assert ack is not None
        assert not any(f.get("type") == "UI_ACTION_CONFIRMED" for f in seen)

    after = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()["turns"]
    assert len(after) >= len(before)


def test_f4_boundary_confirm_after_cancel_fails_cleanly(ws_url: str, api_client: Any, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    before = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()["turns"]
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        f'[[UI_ACTION:{json.dumps({"op": "clear_chat_history", "params": {"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]}})}]]'
    )
    with _ws_connect(ws_url, f"t2_f4_postcan_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Xóa chat",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        act_id = _extract_ui_action(next(e for e in events if e.get("kind") == "ui_action"))["action_id"]

        ws.send(json.dumps({"type": "UI_ACTION_CONFIRM", "payload": {"user_id": "guest_01", "action_id": act_id, "approved": False}}))
        can, _ = _recv_until_type(ws, "UI_ACTION_CANCELLED")
        assert can is not None

        # Late approve after cancel must NOT execute
        ws.send(json.dumps({"type": "UI_ACTION_CONFIRM", "payload": {"user_id": "guest_01", "action_id": act_id, "approved": True}}))
        ws.send(json.dumps({"type": "VIDEO_SEEK", "payload": {"currentTime": 4.0}}))
        ack, seen = _recv_until_type(ws, "SYNC_ACK")
        assert ack is not None
        assert not any(f.get("type") == "UI_ACTION_CONFIRMED" for f in seen)

    after = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()["turns"]
    assert len(after) >= len(before)


def test_f4_boundary_dynamic_overwrite_stays_auto_undo_when_clean(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        '[[UI_ACTION:{"op":"generate_quiz","params":{"target_section":"Section 1: Eigenvalues"}}]] '
        '[[UI_ACTION:{"op":"start_lesson","params":{"target_section":"Section 1: Eigenvalues"}}]]'
    )
    clean_tel = {
        "user_id": "guest_01",
        "active_tab": "scratchpad",
        "quiz": {"total_questions": 0, "answered_count": 0, "is_graded": False},
        "lesson": {"has_active_session": False},
        "board": {"items_count": 0},
    }
    with _ws_connect(ws_url, f"t2_f4_clean_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Bắt đầu quiz và bài giảng",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "workspace_telemetry": clean_tel,
                    },
                }
            )
        )
        events = _collect_chat_events(ws)

    actions = [_extract_ui_action(e) for e in events if e.get("kind") == "ui_action"]
    assert len(actions) == 2
    for act in actions:
        assert act["autonomy_tier"] == "auto_undo"
        assert act["requires_confirmation"] is False


# ==============================================================================
# F5 Boundaries: Stage 2 Extension Contract Validation (5 tests)
# ==============================================================================


def test_f5_boundary_invalid_depth_mode_rejected() -> None:
    with pytest.raises(ValidationError):
        IngestionModeConfig(depth_choice="turbo")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        LosslessModeSwitchRequest(document_name="doc.pdf", from_mode="fast", to_mode="deep")  # type: ignore[arg-type]


def test_f5_boundary_invalid_discipline_category_and_density_bounds_rejected() -> None:
    with pytest.raises(ValidationError):
        DisciplineProfile(category="alchemy")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        DisciplineProfile(confidence=1.01)
    with pytest.raises(ValidationError):
        DisciplineProfile(math_density=-0.01)


def test_f5_boundary_lossless_switch_missing_required_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        LosslessModeSwitchRequest(from_mode="express", to_mode="deep")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        LosslessModeSwitchResult(
            document_name="doc.pdf",
            from_mode="express",
            to_mode="deep",
            active_mode="shallow",  # type: ignore[arg-type]
        )


def test_f5_boundary_post_ingest_without_ingestion_config_backward_compatible(api_client: Any) -> None:
    resp = api_client.post(
        "/api/ingest",
        json={
            "user_id": "guest_01",
            "file_name": "legacy_ingest_compat.md",
            "content": "# Legacy\n\n## Section A\nNo ingestion_config provided.",
            "async_mode": True,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["file_name"] == "legacy_ingest_compat.md"


def test_f5_boundary_stage2_course_routes_registered_and_invalid_course_404(
    api_client: Any, e2e_backend: Any
) -> None:
    course_id = e2e_backend.seeded_data["course_id"]
    assert api_client.get(f"/api/courses/{course_id}/mode", params={"user_id": "guest_01"}).status_code == 200
    assert api_client.get(f"/api/courses/{course_id}/project", params={"user_id": "guest_01"}).status_code == 200
    assert api_client.get("/api/courses/nonexistent_course_stage2_xyz/mode").status_code == 404
    assert api_client.get("/api/courses/nonexistent_course_stage2_xyz/project").status_code == 404
    assert api_client.get("/api/stage2/status").status_code == 404
    assert api_client.post("/api/stage2/switch-mode", json={}).status_code == 404
    assert api_client.get("/api/project-studio/workspaces").status_code == 400
    assert (
        api_client.get(
            "/api/project-studio/workspaces",
            params={"course_id": "nonexistent_course_stage2_xyz", "user_id": "guest_01"},
        ).status_code
        == 404
    )
    assert (
        api_client.get(
            "/api/project-studio/workspaces",
            params={"course_id": course_id, "user_id": "guest_01"},
        ).status_code
        == 200
    )
    assert api_client.get("/api/code-workbench/sessions").status_code == 404


# ==============================================================================
# F6 Boundaries: Stage 3 Extension Contract Validation (5 tests)
# ==============================================================================


def test_f6_boundary_invalid_project_milestone_status_rejected() -> None:
    with pytest.raises(ValidationError):
        ProjectMilestone(milestone_id="m1", title="T", status="archived")  # type: ignore[arg-type]


def test_f6_boundary_invalid_chapter_project_link_rejected() -> None:
    with pytest.raises(ValidationError):
        ChapterProjectLink(
            link_id="l1",
            chapter_name="Ch 1",
            project_id="p1",
            sync_status="broken",  # type: ignore[arg-type]
        )
    with pytest.raises(ValidationError):
        ChapterProjectLink(link_id="l1", project_id="p1")  # type: ignore[call-arg]


def test_f6_boundary_completion_percent_bounds_and_invalid_deliverable_type() -> None:
    with pytest.raises(ValidationError):
        ProjectStudioWorkspace(project_id="p1", title="Lab", completion_percent=-1.0)
    with pytest.raises(ValidationError):
        ProjectStudioWorkspace(project_id="p1", title="Lab", completion_percent=100.5)
    with pytest.raises(ValidationError):
        ProjectDeliverable(deliverable_id="d1", title="D", artifact_type="binary_exe")  # type: ignore[arg-type]


def test_f6_boundary_empty_milestones_workspace_roundtrip() -> None:
    empty_ws = ProjectStudioWorkspace(
        project_id="p_empty",
        course_id="c1",
        user_id="guest_01",
        title="Empty Project",
        milestones=[],
        chapter_links=[],
        completion_percent=0.0,
    )
    restored = ProjectStudioWorkspace.model_validate_json(empty_ws.model_dump_json())
    assert restored.milestones == []
    assert restored.chapter_links == []


def test_f6_boundary_project_studio_routes_validated_and_anti_ghostwriting(api_client: Any) -> None:
    assert api_client.get("/api/project-studio/workspaces").status_code == 400
    assert (
        api_client.get(
            "/api/project-studio/workspaces",
            params={"course_id": "unknown_course_xyz", "user_id": "guest_01"},
        ).status_code
        == 404
    )
    assert api_client.post("/api/project-studio/sync", json={}).status_code == 422
    assert api_client.post("/api/project-studio/sync", json={"course_id": "   "}).status_code == 400
    assert api_client.post("/api/project-studio/sync", json={"course_id": "unknown_course_xyz"}).status_code == 404
    assert (
        api_client.post(
            "/api/project-studio/sync",
            json={"course_id": "unknown_course_xyz", "actor": "professor"},
        ).status_code
        == 403
    )
    assert api_client.post("/api/project-studio/deliverables", json={}).status_code == 422
    assert (
        api_client.post(
            "/api/project-studio/deliverables",
            json={
                "course_id": "unknown_course_xyz",
                "milestone_id": "m1",
                "deliverable_id": "d1",
                "draft_content": "Tutor attempt",
                "actor": "tutor",
            },
        ).status_code
        == 403
    )
    assert api_client.get("/api/code-workbench/sessions").status_code == 404


# ==============================================================================
# F7 Boundaries: Stage 4 Extension Contract Validation (5 tests)
# ==============================================================================


def test_f7_boundary_unsupported_code_language_rejected() -> None:
    with pytest.raises(ValidationError):
        CodeFileBuffer(file_id="f1", path="a.bf", language="brainfuck")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        SymbolicDryRunTrace(trace_id="t1", language="cobol")  # type: ignore[arg-type]


def test_f7_boundary_invalid_trace_step_and_pr_comment_types_rejected() -> None:
    with pytest.raises(ValidationError):
        SymbolicTraceStep(step_index="first", line_number=1)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        PRReviewComment(
            comment_id="c1",
            file_path="main.py",
            start_line="ten",  # type: ignore[arg-type]
            body="Invalid line type",
        )
    with pytest.raises(ValidationError):
        PRReviewComment(
            comment_id="c1",
            file_path="main.py",
            start_line=1,
            severity="blocker",  # type: ignore[arg-type]
            body="Invalid severity",
        )


def test_f7_boundary_invalid_code_review_verdict_rejected() -> None:
    with pytest.raises(ValidationError):
        InlinePRReview(review_id="r1", session_id="s1", verdict="lgtm")  # type: ignore[arg-type]


def test_f7_boundary_empty_code_workbench_session_and_status_validation() -> None:
    empty_sess = CodeWorkbenchSession(session_id="wb_empty", language="python", files=[])
    assert empty_sess.files == []
    assert empty_sess.status == "editing"
    with pytest.raises(ValidationError):
        CodeWorkbenchSession(session_id="wb_bad", status="compiling")  # type: ignore[arg-type]


def test_f7_boundary_no_code_workbench_routes_registered(api_client: Any) -> None:
    assert api_client.get("/api/code-workbench/sessions").status_code == 404
    assert api_client.post("/api/code-workbench/dry-run", json={}).status_code == 404
