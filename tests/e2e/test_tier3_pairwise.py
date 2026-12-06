"""Tier 3 Pairwise Cross-Feature Combinatorial E2E Tests for Lemma Stage 1.

Exercises non-trivial interactions across pairs of Stage 1 features (F1–F7):
F1+F2, F1+F3, F2+F3, F3+F4, F1+F4, F1+F5, F3+F6/F7, and F2+F4.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
from typing import Any, Dict, Iterator, List, Optional, Tuple, get_args
import uuid

import pytest

from core.extension_contracts import (
    ChapterProjectLink,
    CodeFileBuffer,
    CodeWorkbenchSession,
    ProjectMilestone,
    ProjectStudioWorkspace,
    SymbolicDryRunTrace,
)
from core.schemas import (
    ProjectStudioTelemetry,
    TIER1_AUTO_UNDO_OPS,
    TIER2_CONFIRM_REQUIRED_OPS,
    UIAction,
    UIActionOp,
    WorkspaceTelemetrySnapshot,
)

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


def test_pairwise_f1_f2_telemetry_sync_drives_observation_and_followup_chat(
    ws_url: str, e2e_backend: Any
) -> None:
    """F1 + F2: WORKSPACE_TELEMETRY sync -> difficult_page_dwell -> follow-up chat keeps telemetry."""
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    synced_tel = {
        "user_id": "guest_01",
        "language": "vi",
        "course_id": seed["course_id"],
        "document_name": seed["doc_id"],
        "section_name": seed["sections"][0],
        "depth_mode": "deep",
        "active_tab": "scratchpad",
        "reader": {
            "is_open": True,
            "mode": "pdf",
            "page_number": 2,
            "highlighted_text": "PairwiseDwellHighlight_101",
            "dwell_seconds": 48,
        },
    }

    with _ws_connect(ws_url, f"t3_f1f2_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(json.dumps({"type": "WORKSPACE_TELEMETRY", "payload": {"user_id": "guest_01", "workspace_telemetry": synced_tel}}))
        ws.send(
            json.dumps(
                {
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "guest_01",
                        "kind": "difficult_page_dwell",
                        "fingerprint": f"difficult_page_dwell:{seed['doc_id']}:2",
                        "target_id": f"{seed['doc_id']}:p2",
                        "metrics": {"dwell_seconds": 48, "page_number": 2, "is_non_trivial": True},
                        "workspace_telemetry": synced_tel,
                    },
                }
            )
        )
        obs, _ = _recv_until_type(ws, "IMPLICIT_OBSERVATION")
        assert obs is not None
        suggested_prompt = obs["payload"]["suggested_prompt"]
        assert suggested_prompt

        # Learner accepts suggested_prompt without manually resending telemetry
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": suggested_prompt,
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        assert events[-1]["kind"] == "final"

    assert "PairwiseDwellHighlight_101" in "\n".join(e2e_backend.get_recorded_prompts())


def test_pairwise_f1_f3_telemetry_drives_ui_action_and_resync_updates_next_turn(
    ws_url: str, e2e_backend: Any
) -> None:
    """F1 + F3: Tutor receives initial telemetry, emits UI_ACTIONs, client audits & resyncs."""
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        'Thầy chuyển sang Đồ thị và chọn Trị riêng nhé. '
        '[[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"graph"},"label":"Mở Đồ thị","reason":"Xem node"}]] '
        '[[UI_ACTION:{"op":"select_graph_node","params":{"node_id":"Eigenvalue"},"label":"Chọn Trị riêng","reason":"Gỡ rối"}]]'
    )

    with _ws_connect(ws_url, f"t3_f1f3_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Chỉ giúp em khái niệm đang bị hiểu sai",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "workspace_telemetry": {"active_tab": "scratchpad", "depth_mode": "deep"},
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        ui_actions = [_extract_ui_action(e) for e in events if e.get("kind") == "ui_action"]
        assert [a["op"] for a in ui_actions] == ["switch_omni_tab", "select_graph_node"]

        for act in ui_actions:
            ws.send(
                json.dumps(
                    {
                        "type": "UI_ACTION_RESULT",
                        "payload": {
                            "user_id": "guest_01",
                            "action_id": act["action_id"],
                            "op": act["op"],
                            "status": "applied",
                        },
                    }
                )
            )

        e2e_backend.reset_llm()
        ws.send(
            json.dumps(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "guest_01",
                        "workspace_telemetry": {
                            "active_tab": "graph",
                            "graph": {
                                "selected_node_id": "Eigenvalue",
                                "selected_node_label": "Trị riêng",
                                "has_misconception": True,
                            },
                        },
                    },
                }
            )
        )
        ws.send(json.dumps({"type": "VIDEO_SEEK", "payload": {"currentTime": 1.0}}))
        _recv_until_type(ws, "SYNC_ACK")

        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Em đã mở node đó rồi, giải thích giúp em",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                    },
                }
            )
        )
        events2 = _collect_chat_events(ws)
        assert events2[-1]["kind"] == "final"

    joined = "\n".join(e2e_backend.get_recorded_prompts()).lower()
    assert "graph" in joined
    assert "eigenvalue" in joined


def test_pairwise_f2_f3_misconception_observation_leads_to_tutor_ui_action(
    ws_url: str, api_client: Any, e2e_backend: Any
) -> None:
    """F2 + F3: Misconception signal emits observation cleanly; accepting prompt triggers UI_ACTION."""
    seed = e2e_backend.seeded_data
    hist_before = api_client.get("/api/chat/history", params={"user_id": "guest_01"}).json()["turns"]

    with _ws_connect(ws_url, f"t3_f2f3_{uuid.uuid4().hex[:8]}") as ws:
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
        obs, _ = _recv_until_type(ws, "IMPLICIT_OBSERVATION")
        assert obs is not None

        # Before learner clicks Accept, chat history is untouched
        hist_mid = api_client.get("/api/chat/history", params={"user_id": "guest_01"}).json()["turns"]
        assert hist_mid == hist_before

        e2e_backend.reset_llm()
        e2e_backend.queue_llm_response(
            'Mình ôn nhanh thẻ FSRS về Trị riêng nhé. [[UI_ACTION:{"op":"open_fsrs_review","params":{"concept_id":"Eigenvalue"},"label":"Mở thẻ FSRS","reason":"Ôn lại khái niệm hay nhầm"}]]'
        )
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": obs["payload"]["suggested_prompt"],
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        actions = [_extract_ui_action(e) for e in events if e.get("kind") == "ui_action"]
        assert len(actions) == 1
        assert actions[0]["op"] == "open_fsrs_review"


def test_pairwise_f3_f4_mixed_tier1_and_tier2_ui_actions_in_single_turn(
    ws_url: str, api_client: Any, e2e_backend: Any
) -> None:
    """F3 + F4: Single turn emits Tier 1 auto_undo + Tier 2 confirm_required; only confirm mutates."""
    seed = e2e_backend.seeded_data
    before = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()["turns"]
    assert len(before) >= 1

    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        'Mở tab Quiz trước nhé. [[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"quiz"},"label":"Mở Quiz","reason":"Làm bài"}]] '
        f'Và xác nhận xóa chat cũ: [[UI_ACTION:{json.dumps({"op": "clear_chat_history", "params": {"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]}, "label": "Xóa chat", "reason": "Bắt đầu mới"})}]]'
    )
    with _ws_connect(ws_url, f"t3_f3f4_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Mở quiz và xóa chat cũ",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        actions = [_extract_ui_action(e) for e in events if e.get("kind") == "ui_action"]
        assert [a["op"] for a in actions] == ["switch_omni_tab", "clear_chat_history"]
        assert actions[0]["autonomy_tier"] == "auto_undo"
        assert actions[0]["requires_confirmation"] is False
        assert actions[1]["autonomy_tier"] == "confirm_required"
        assert actions[1]["requires_confirmation"] is True

        # Before confirmation, history is untouched
        mid = api_client.get(
            "/api/chat/history",
            params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
        ).json()["turns"]
        assert len(mid) >= len(before)

        # Confirm Tier 2 action -> now cleared
        ws.send(
            json.dumps(
                {
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "guest_01", "action_id": actions[1]["action_id"], "approved": True},
                }
            )
        )
        conf, _ = _recv_until_type(ws, "UI_ACTION_CONFIRMED")
        assert conf is not None

    after = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()["turns"]
    assert len(after) == 0


def test_pairwise_f1_f4_quiz_telemetry_triggers_dynamic_overwrite_escalation(
    ws_url: str, e2e_backend: Any
) -> None:
    """F1 + F4: Same generate_quiz op flips from auto_undo to confirm_required when quiz telemetry shows unsaved answers."""
    seed = e2e_backend.seeded_data
    with _ws_connect(ws_url, f"t3_f1f4_{uuid.uuid4().hex[:8]}") as ws:
        # Turn 1: clean quiz telemetry -> auto_undo
        e2e_backend.reset_llm()
        e2e_backend.queue_llm_response('[[UI_ACTION:{"op":"generate_quiz","params":{"target_section":"Section 1: Eigenvalues"}}]]')
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Tạo bài quiz",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "workspace_telemetry": {"active_tab": "quiz", "quiz": {"total_questions": 0, "answered_count": 0, "is_graded": False}},
                    },
                }
            )
        )
        ev1 = _collect_chat_events(ws)
        act1 = _extract_ui_action(next(e for e in ev1 if e.get("kind") == "ui_action"))
        assert act1["autonomy_tier"] == "auto_undo"
        assert act1["requires_confirmation"] is False

        # Turn 2: learner answered 3 questions (ungraded) -> dynamic overwrite escalation!
        e2e_backend.reset_llm()
        e2e_backend.queue_llm_response('[[UI_ACTION:{"op":"generate_quiz","params":{"target_section":"Section 1: Eigenvalues"}}]]')
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Tạo bài quiz khác",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "workspace_telemetry": {"active_tab": "quiz", "quiz": {"total_questions": 3, "answered_count": 3, "is_graded": False}},
                    },
                }
            )
        )
        ev2 = _collect_chat_events(ws)
        act2 = _extract_ui_action(next(e for e in ev2 if e.get("kind") == "ui_action"))
        assert act2["autonomy_tier"] == "confirm_required"
        assert act2["requires_confirmation"] is True


def test_pairwise_f1_f5_stage2_ingest_config_and_telemetry_chat_interoperate(
    api_client: Any, e2e_backend: Any
) -> None:
    """F1 + F5: Ingest with Stage 2 optional ingestion_config, then chat with live telemetry cleanly."""
    ingest_resp = api_client.post(
        "/api/ingest",
        json={
            "user_id": "guest_01",
            "file_name": "pairwise_stage2_cs.md",
            "content": "# Algorithms\n\n## Dynamic Programming\nMemoize overlapping subproblems.",
            "async_mode": True,
            "ingestion_config": {
                "depth_choice": "express",
                "discipline_override": "computer_science",
                "auto_detect_discipline": True,
            },
        },
    )
    assert ingest_resp.status_code == 200

    e2e_backend.reset_llm()
    chat_resp = api_client.post(
        "/api/chat",
        json={
            "user_id": "guest_01",
            "query": "Giải thích ý chính của Dynamic Programming",
            "mode": "GLOBAL_QA",
            "workspace_telemetry": {
                "document_name": "pairwise_stage2_cs.md",
                "depth_mode": "express",
                "active_tab": "scratchpad",
                "reader": {"is_open": True, "mode": "markdown", "highlighted_text": "Memoize overlapping subproblems"},
            },
        },
    )
    assert chat_resp.status_code == 200
    assert "Memoize overlapping subproblems" in "\n".join(e2e_backend.get_recorded_prompts())


def test_pairwise_f3_f6_f7_stage1_ui_action_ops_strictly_scoped_from_stage3_4() -> None:
    """F3 + F6 + F7: Stage 3 safe tutor ops coexist with Stage 1 ops while ghostwriting & Stage 4 ops remain excluded."""
    all_ops = set(get_args(UIActionOp))
    assert len(TIER1_AUTO_UNDO_OPS) == 53
    assert len(TIER2_CONFIRM_REQUIRED_OPS) == 13
    assert len(all_ops) == 66
    for safe_stage3_op in (
        "focus_project_milestone",
        "pin_project_building_block",
        "highlight_project_criterion",
    ):
        assert safe_stage3_op in all_ops
        assert safe_stage3_op in TIER1_AUTO_UNDO_OPS

    for forbidden in (
        "open_project_studio",
        "submit_deliverable",
        "write_project_draft",
        "complete_project_milestone",
        "run_symbolic_dry_run",
        "post_pr_review",
    ):
        assert forbidden not in all_ops

    stage1_act = UIAction(action_id="uia_1", op="switch_omni_tab", params={"tab": "project"})
    snap = WorkspaceTelemetrySnapshot(
        active_tab="project",
        project_studio=ProjectStudioTelemetry(active_milestone_id="m1", active_milestone_status="available"),
    )
    assert snap.active_tab == "project"
    assert snap.project_studio is not None
    proj_ws = ProjectStudioWorkspace(
        project_id="proj_1",
        title="Matrix Lab",
        milestones=[ProjectMilestone(milestone_id="m1", title="Eigenvector Solver", status="available")],
        chapter_links=[ChapterProjectLink(link_id="l1", chapter_name="Ch 1", project_id="proj_1", milestone_ids=["m1"])],
    )
    code_sess = CodeWorkbenchSession(
        session_id="wb_1",
        language="python",
        files=[CodeFileBuffer(file_id="f1", path="eig.py", language="python", is_entrypoint=True)],
        latest_trace=SymbolicDryRunTrace(trace_id="tr_1", language="python", entry_symbol="eig", passed=True),
    )
    bundle = json.loads(
        json.dumps(
            {
                "ui_action": stage1_act.model_dump(),
                "project_studio": proj_ws.model_dump(),
                "code_workbench": code_sess.model_dump(),
            }
        )
    )
    assert bundle["ui_action"]["op"] == "switch_omni_tab"
    assert bundle["project_studio"]["milestones"][0]["status"] == "available"
    assert bundle["code_workbench"]["latest_trace"]["passed"] is True


def test_pairwise_f2_f4_hesitation_observation_with_rejected_clear_preserves_state_and_lock(
    ws_url: str, api_client: Any, e2e_backend: Any
) -> None:
    """F2 + F4: Quiz hesitation triggers observation -> rejected Tier 2 clear preserves history & cooldown stays active."""
    seed = e2e_backend.seeded_data
    before = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()["turns"]

    with _ws_connect(ws_url, f"t3_f2f4_{uuid.uuid4().hex[:8]}") as ws:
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
        obs, _ = _recv_until_type(ws, "IMPLICIT_OBSERVATION")
        assert obs is not None

        e2e_backend.reset_llm()
        e2e_backend.queue_llm_response(
            f'[[UI_ACTION:{json.dumps({"op": "clear_chat_history", "params": {"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]}})}]]'
        )
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Dọn lịch sử chat rồi làm lại",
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
        cancelled, _ = _recv_until_type(ws, "UI_ACTION_CANCELLED")
        assert cancelled is not None

        # Duplicate signal still blocked by anti-spam cooldown
        ws.send(
            json.dumps(
                {
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "guest_01",
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": f"quiz_answer_hesitation:{seed['doc_id']}:0",
                        "target_id": "q_0",
                        "metrics": {"answer_change_count": 4, "flips": 4},
                    },
                }
            )
        )
        ws.send(json.dumps({"type": "VIDEO_SEEK", "payload": {"currentTime": 1.0}}))
        ack, seen = _recv_until_type(ws, "SYNC_ACK")
        assert ack is not None
        assert not any(f.get("type") == "IMPLICIT_OBSERVATION" for f in seen)

    after = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()["turns"]
    assert len(after) >= len(before)
