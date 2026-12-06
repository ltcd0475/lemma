"""Tier 1 Opaque-Box E2E Feature Coverage Tests for Lemma Stage 1 (F1–F7).

Tests all 7 Stage 1 features against the real isolated FastAPI + LearningApplication
+ RuntimeEngine + MultiAgentRuntime + Neo4jManager + QdrantVectorStore stack
using opaque-box HTTP, WebSocket, and contract interfaces.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterator, List, Optional, Tuple
import uuid

import pytest
from pydantic import ValidationError

from application.contracts import IngestDocumentRequest
from application.events import ApplicationEvent, EventKind
from application.mappers import map_runtime_event
from core.extension_contracts import (
    ChapterProjectLink,
    CodeFileBuffer,
    CodeReviewVerdict,
    CodeWorkbenchSession,
    DisciplineCategory,
    DisciplineProfile,
    ICodeWorkbenchEvaluator,
    IProjectStudioService,
    IngestDepthChoice,
    IngestionModeConfig,
    InlinePRReview,
    LosslessModeSwitchRequest,
    LosslessModeSwitchResult,
    PRReviewComment,
    PRReviewSeverity,
    ProjectDeliverable,
    ProjectMilestone,
    ProjectMilestoneStatus,
    ProjectStudioWorkspace,
    SupportedCodeLanguage,
    SymbolicDryRunTrace,
    SymbolicTraceStep,
)
from core.interfaces import (
    ICodeWorkbenchEvaluator as InterfacesCodeWorkbenchEvaluator,
    IProjectStudioService as InterfacesProjectStudioService,
)

pytestmark = [pytest.mark.e2e, pytest.mark.stage1]

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = REPO_ROOT / "frontend" / "src"


def _make_telemetry(
    *,
    user_id: str = "guest_01",
    language: str = "vi",
    studio_theme: str = "swiss",
    course_id: str = "",
    document_name: str = "e2e_sample.pdf",
    section_name: str = "Section 1: Eigenvalues",
    depth_mode: str = "deep",
    active_tab: str = "scratchpad",
    reader_open: bool = True,
    reader_mode: str = "pdf",
    page_number: int = 1,
    highlighted_text: str = "",
    dwell_seconds: float = 10.0,
    selected_node_id: str = "",
    selected_node_label: str = "",
    has_misconception: bool = False,
    misconception_detail: str = "",
    current_question_text: str = "",
    answered_count: int = 0,
    answer_change_count: int = 0,
    has_active_session: bool = False,
) -> Dict[str, Any]:
    return {
        "captured_at_ms": 1733130000000,
        "user_id": user_id,
        "language": language,
        "studio_theme": studio_theme,
        "course_id": course_id,
        "document_name": document_name,
        "section_name": section_name,
        "subsection_idx": 0,
        "course_view_mode": "section",
        "depth_mode": depth_mode,
        "active_tab": active_tab,
        "quiz_sub_mode": "quiz",
        "stage_lock": "auto",
        "is_tutor_collapsed": False,
        "reader": {
            "is_open": reader_open,
            "mode": reader_mode,
            "page_number": page_number,
            "source_file": document_name,
            "section": section_name,
            "highlighted_text": highlighted_text,
            "crop_box": None,
            "zoom_pct": 100,
            "dwell_seconds": dwell_seconds,
        },
        "board": {
            "active_sheet_id": "sheet_1",
            "active_sheet_kind": "teacher",
            "active_item_id": "",
            "sheets_count": 1,
            "items_count": 1,
            "drawing_mode": False,
        },
        "graph": {
            "selected_node_id": selected_node_id,
            "selected_node_label": selected_node_label,
            "has_misconception": has_misconception,
            "misconception_detail": misconception_detail,
            "scope": "section",
        },
        "quiz": {
            "total_questions": 3,
            "answered_count": answered_count,
            "current_question_idx": 0,
            "current_question_text": current_question_text,
            "answer_change_count": answer_change_count,
            "is_graded": False,
            "score": None,
            "due_fsrs_count": 1,
            "active_fsrs_concept_id": "",
            "is_fsrs_revealed": False,
        },
        "simulation": {
            "active_simulation_id": "",
            "title": "",
            "widget_values": {},
        },
        "lesson": {
            "has_active_session": has_active_session,
            "status": "paused" if has_active_session else "",
            "current_step_idx": 0,
            "total_steps": 2 if has_active_session else 0,
            "paused_concept": "Eigenvalue" if has_active_session else "",
        },
    }


@contextmanager
def _ws_connect(ws_url: str, session_id: str) -> Iterator[Any]:
    ws_sync = pytest.importorskip("websockets.sync.client")
    with ws_sync.connect(f"{ws_url}/api/ws/session/{session_id}", open_timeout=10, close_timeout=5) as ws:
        hello = json.loads(ws.recv(timeout=5))
        assert hello["type"] == "CONNECTED"
        yield ws


def _collect_stream_events(
    ws: Any,
    *,
    event_type: str = "CHAT_STREAM_EVENT",
    stop_kinds: Tuple[str, ...] = ("final", "error", "socratic_checkpoint"),
    max_frames: int = 80,
) -> List[Dict[str, Any]]:
    collected: List[Dict[str, Any]] = []
    for _ in range(max_frames):
        frame = json.loads(ws.recv(timeout=12))
        if frame.get("type") == "ERROR":
            raise AssertionError(f"Unexpected WS ERROR frame: {frame}")
        if frame.get("type") == event_type:
            ev_payload = frame.get("payload") or {}
            collected.append(ev_payload)
            if ev_payload.get("kind") in stop_kinds:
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


def _recv_until_type(ws: Any, target_type: str, max_frames: int = 20) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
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
# F1: Live Workspace Telemetry Contracts & Attachment (5 tests)
# ==============================================================================


def test_f1_ws_chat_stream_attaches_workspace_telemetry_to_prompt(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    telemetry = _make_telemetry(
        course_id=seed["course_id"],
        document_name=seed["doc_id"],
        section_name=seed["sections"][0],
        depth_mode="express",
        active_tab="graph",
        page_number=47,
        highlighted_text="Av = lambda v nonzero eigenvector",
        selected_node_id="Eigenvalue",
        selected_node_label="Trị riêng",
        has_misconception=True,
        misconception_detail="Confuses eigenvalue with determinant",
        current_question_text="Which polynomial finds eigenvalues?",
    )

    with _ws_connect(ws_url, f"t1_f1_chat_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Giải thích chỗ em vừa bôi đen trên trang đang mở",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                        "language": "vi",
                        "workspace_telemetry": telemetry,
                    },
                }
            )
        )
        events = _collect_stream_events(ws, event_type="CHAT_STREAM_EVENT")
        assert events[-1]["kind"] == "final"

    prompts = e2e_backend.get_recorded_prompts()
    assert prompts, "Expected FakeChatModel to record at least one prompt"
    joined = "\n".join(prompts)
    assert "Av = lambda v nonzero eigenvector" in joined
    assert "47" in joined
    assert "graph" in joined.lower()
    assert "eigenvalue" in joined.lower()
    assert "which polynomial finds eigenvalues?" in joined.lower()
    assert "express" in joined.lower()


def test_f1_rest_post_chat_attaches_workspace_telemetry(api_client: Any, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    telemetry = _make_telemetry(
        course_id=seed["course_id"],
        document_name=seed["doc_id"],
        section_name=seed["sections"][0],
        depth_mode="deep",
        studio_theme="dark",
        active_tab="quiz",
        page_number=1,
        highlighted_text="characteristic equation det(A - lambda I) = 0",
        current_question_text="What defines characteristic polynomial?",
    )

    resp = api_client.post(
        "/api/chat",
        json={
            "user_id": "guest_01",
            "query": "Tại sao cần giải det(A - lambda I) = 0?",
            "mode": "LOCAL_QA",
            "target_file": seed["doc_id"],
            "target_section": seed["sections"][0],
            "course_id": seed["course_id"],
            "language": "vi",
            "workspace_telemetry": telemetry,
        },
    )
    assert resp.status_code == 200
    assert resp.json().get("content")

    joined = "\n".join(e2e_backend.get_recorded_prompts())
    assert "characteristic equation det(A - lambda I) = 0" in joined
    assert "quiz" in joined.lower()
    assert "what defines characteristic polynomial?" in joined.lower()


def test_f1_ws_stream_lesson_attaches_workspace_telemetry(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    telemetry = _make_telemetry(
        course_id=seed["course_id"],
        document_name=seed["doc_id"],
        section_name=seed["sections"][0],
        depth_mode="express",
        active_tab="scratchpad",
        page_number=2,
        highlighted_text="UniqueTelemetrySnippet_LessonStream_99",
    )

    with _ws_connect(ws_url, f"t1_f1_lesson_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "STREAM_LESSON",
                    "payload": {
                        "user_id": "guest_01",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "prerequisite_mode": "skip",
                        "depth_mode": "express",
                        "language": "vi",
                        "interactive": False,
                        "workspace_telemetry": telemetry,
                    },
                }
            )
        )
        events = _collect_stream_events(ws, event_type="LESSON_EVENT")
        assert events and events[-1]["kind"] == "final"

    joined = "\n".join(e2e_backend.get_recorded_prompts())
    assert "UniqueTelemetrySnippet_LessonStream_99" in joined
    assert "express" in joined.lower()


def test_f1_ws_resume_lesson_attaches_workspace_telemetry(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        'Hãy kiểm tra bước đầu. [[CHECKPOINT:{"concept":"Eigenvalue","question":"Tìm trị riêng từ Av = lambda v?"}]]'
    )

    with _ws_connect(ws_url, f"t1_f1_resume_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "STREAM_LESSON",
                    "payload": {
                        "user_id": "guest_01",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "prerequisite_mode": "skip",
                        "depth_mode": "deep",
                        "language": "vi",
                        "interactive": True,
                    },
                }
            )
        )
        first_events = _collect_stream_events(ws, event_type="LESSON_EVENT")
        assert any(ev.get("kind") == "socratic_checkpoint" for ev in first_events)

        e2e_backend.reset_llm()
        resume_telemetry = _make_telemetry(
            course_id=seed["course_id"],
            document_name=seed["doc_id"],
            section_name=seed["sections"][0],
            active_tab="graph",
            page_number=2,
            highlighted_text="ResumeLessonTelemetryToken_77",
            selected_node_id="Eigenvalue",
            has_misconception=True,
            has_active_session=True,
        )
        ws.send(
            json.dumps(
                {
                    "type": "RESUME_LESSON",
                    "payload": {
                        "user_id": "guest_01",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "action": "continue",
                        "student_reply": "",
                        "language": "vi",
                        "workspace_telemetry": resume_telemetry,
                    },
                }
            )
        )
        resume_events = _collect_stream_events(ws, event_type="LESSON_EVENT")
        assert resume_events and resume_events[-1]["kind"] in {"final", "socratic_checkpoint"}

    joined = "\n".join(e2e_backend.get_recorded_prompts())
    assert "ResumeLessonTelemetryToken_77" in joined


def test_f1_ws_telemetry_sync_caches_snapshot_for_subsequent_chat(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    cached_snapshot = _make_telemetry(
        course_id=seed["course_id"],
        document_name=seed["doc_id"],
        section_name=seed["sections"][0],
        depth_mode="express",
        active_tab="simulation",
        page_number=2,
        highlighted_text="CachedSyncHighlight_42",
        selected_node_id="Eigenvector",
    )

    with _ws_connect(ws_url, f"t1_f1_sync_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "guest_01",
                        "workspace_telemetry": cached_snapshot,
                    },
                }
            )
        )
        # Deterministic ordering barrier via VIDEO_SEEK -> SYNC_ACK
        ws.send(json.dumps({"type": "VIDEO_SEEK", "payload": {"currentTime": 1.0}}))
        ack, _ = _recv_until_type(ws, "SYNC_ACK")
        assert ack is not None

        # Now send CHAT_STREAM without inline workspace_telemetry
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Em đang mở gì trên màn hình?",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                        "language": "vi",
                    },
                }
            )
        )
        events = _collect_stream_events(ws, event_type="CHAT_STREAM_EVENT")
        assert events[-1]["kind"] == "final"

    joined = "\n".join(e2e_backend.get_recorded_prompts())
    assert "CachedSyncHighlight_42" in joined
    assert "simulation" in joined.lower()


# ==============================================================================
# F2: Implicit Observation ("Quan sát ngầm") + Anti-Spam Lock (5 tests)
# ==============================================================================


def test_f2_quiz_answer_hesitation_emits_implicit_observation(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    tel = _make_telemetry(
        course_id=seed["course_id"],
        document_name=seed["doc_id"],
        section_name=seed["sections"][0],
        active_tab="quiz",
        current_question_text="Which polynomial finds eigenvalues?",
        answer_change_count=3,
    )
    with _ws_connect(ws_url, f"t1_f2_quiz_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "guest_01",
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": f"quiz_answer_hesitation:{seed['doc_id']}:0",
                        "target_id": "q_0",
                        "metrics": {"answer_change_count": 3, "flips": 3, "question_idx": 0},
                        "workspace_telemetry": tel,
                    },
                }
            )
        )
        frame, _ = _recv_until_type(ws, "IMPLICIT_OBSERVATION")
        assert frame is not None, "Expected IMPLICIT_OBSERVATION on quiz_answer_hesitation >= 2 flips"
        payload = frame["payload"]
        assert payload["observation_id"]
        assert payload["kind"] == "quiz_answer_hesitation"
        assert payload["fingerprint"] == f"quiz_answer_hesitation:{seed['doc_id']}:0"
        assert payload["target_id"] == "q_0"
        assert payload["title"]
        assert payload["message"]
        assert payload["suggested_prompt"]
        assert int(payload["cooldown_until_ms"]) > 0


def test_f2_misconception_node_click_emits_implicit_observation(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    tel = _make_telemetry(
        course_id=seed["course_id"],
        document_name=seed["doc_id"],
        section_name=seed["sections"][0],
        active_tab="graph",
        selected_node_id="Eigenvalue",
        selected_node_label="Trị riêng",
        has_misconception=True,
        misconception_detail="Confuses eigenvalue with determinant",
    )
    with _ws_connect(ws_url, f"t1_f2_node_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "guest_01",
                        "kind": "misconception_node_click",
                        "fingerprint": "misconception_node_click:Eigenvalue",
                        "target_id": "Eigenvalue",
                        "metrics": {
                            "has_misconception": True,
                            "misconception_detail": "Confuses eigenvalue with determinant",
                        },
                        "workspace_telemetry": tel,
                    },
                }
            )
        )
        frame, _ = _recv_until_type(ws, "IMPLICIT_OBSERVATION")
        assert frame is not None, "Expected IMPLICIT_OBSERVATION on misconception_node_click"
        payload = frame["payload"]
        assert payload["kind"] == "misconception_node_click"
        assert payload["target_id"] == "Eigenvalue"
        assert payload["message"]
        assert payload["suggested_prompt"]


def test_f2_difficult_page_dwell_emits_implicit_observation(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    tel = _make_telemetry(
        course_id=seed["course_id"],
        document_name=seed["doc_id"],
        section_name=seed["sections"][0],
        reader_open=True,
        page_number=1,
        dwell_seconds=50.0,
    )
    with _ws_connect(ws_url, f"t1_f2_dwell_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "guest_01",
                        "kind": "difficult_page_dwell",
                        "fingerprint": f"difficult_page_dwell:{seed['doc_id']}:1",
                        "target_id": f"{seed['doc_id']}:p1",
                        "metrics": {
                            "dwell_seconds": 50,
                            "page_number": 1,
                            "is_non_trivial": True,
                            "has_misconception": True,
                        },
                        "workspace_telemetry": tel,
                    },
                }
            )
        )
        frame, _ = _recv_until_type(ws, "IMPLICIT_OBSERVATION")
        assert frame is not None, "Expected IMPLICIT_OBSERVATION on difficult_page_dwell >= 45s"
        payload = frame["payload"]
        assert payload["kind"] == "difficult_page_dwell"
        assert payload["observation_id"]
        assert payload["suggested_prompt"]


def test_f2_duplicate_signal_inside_cooldown_is_suppressed(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    sig = {
        "type": "TELEMETRY_SIGNAL",
        "payload": {
            "user_id": "guest_01",
            "kind": "quiz_answer_hesitation",
            "fingerprint": f"quiz_answer_hesitation:{seed['doc_id']}:0",
            "target_id": "q_0",
            "metrics": {"answer_change_count": 3, "flips": 3},
        },
    }
    with _ws_connect(ws_url, f"t1_f2_spam_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(json.dumps(sig))
        first, _ = _recv_until_type(ws, "IMPLICIT_OBSERVATION")
        assert first is not None

        # Duplicate immediately inside cooldown + marker frame
        ws.send(json.dumps(sig))
        ws.send(json.dumps({"type": "VIDEO_SEEK", "payload": {"currentTime": 9.0}}))
        ack, between = _recv_until_type(ws, "SYNC_ACK")
        assert ack is not None
        assert not any(f.get("type") == "IMPLICIT_OBSERVATION" for f in between), (
            f"Duplicate IMPLICIT_OBSERVATION should have been suppressed inside cooldown: {between}"
        )


def test_f2_implicit_observation_does_not_pollute_chat_history(
    ws_url: str, api_client: Any, e2e_backend: Any
) -> None:
    before = api_client.get("/api/chat/history", params={"user_id": "guest_01"}).json()["turns"]
    with _ws_connect(ws_url, f"t1_f2_hist_{uuid.uuid4().hex[:8]}") as ws:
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

    after = api_client.get("/api/chat/history", params={"user_id": "guest_01"}).json()["turns"]
    assert after == before


# ==============================================================================
# F3: EventKind.UI_ACTION & Full-UI Action Bus (5 tests)
# ==============================================================================


def test_f3_event_kind_ui_action_and_mapper() -> None:
    assert EventKind.UI_ACTION == "ui_action"
    assert EventKind.UI_ACTION.value == "ui_action"
    mapped = map_runtime_event(
        {
            "type": "ui_action",
            "agent_name": "professor",
            "message": "Switch tab",
            "action_id": "uia_map_1",
            "op": "switch_omni_tab",
            "params": {"tab": "graph"},
            "autonomy_tier": "auto_undo",
            "requires_confirmation": False,
            "reversible": True,
        }
    )
    assert isinstance(mapped, ApplicationEvent)
    assert mapped.kind is EventKind.UI_ACTION
    assert mapped.payload["op"] == "switch_omni_tab"
    assert mapped.payload["params"] == {"tab": "graph"}


def test_f3_chat_stream_emits_ui_action_event_payload(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        'Thầy mở tab Đồ thị cho em nhé. [[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"graph"},"label":"Mở Đồ thị","reason":"Xem node Trị riêng"}]]'
    )
    with _ws_connect(ws_url, f"t1_f3_emit_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Mở giúp em đồ thị kiến thức",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                    },
                }
            )
        )
        events = _collect_stream_events(ws, event_type="CHAT_STREAM_EVENT")
        assert events[-1]["kind"] == "final"

    ui_events = [ev for ev in events if ev.get("kind") == "ui_action"]
    assert ui_events, f"Expected kind='ui_action' event in stream, got kinds={[e.get('kind') for e in events]}"
    act = _extract_ui_action(ui_events[0])
    assert act["action_id"]
    assert act["op"] == "switch_omni_tab"
    assert act["params"] == {"tab": "graph"}
    assert act["autonomy_tier"] == "auto_undo"
    assert act["requires_confirmation"] is False
    assert act["reversible"] is True
    assert act["label"]
    assert act["reason"]


def test_f3_ui_action_covers_reader_workspace_and_mode_ops(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    actions_spec = [
        {"op": "open_reader", "params": {"mode": "pdf"}, "label": "Open Reader", "reason": "View textbook"},
        {"op": "reader_navigate", "params": {"mode": "pdf", "page_number": 2}, "label": "Page 2", "reason": "See proof"},
        {"op": "close_reader", "params": {}, "label": "Close Reader", "reason": "Focus board"},
        {"op": "switch_omni_tab", "params": {"tab": "graph"}, "label": "Graph", "reason": "Inspect concept"},
        {"op": "select_graph_node", "params": {"node_id": "Eigenvalue"}, "label": "Select Eigenvalue", "reason": "Misconception"},
        {"op": "generate_quiz", "params": {"target_section": seed["sections"][0]}, "label": "Quiz", "reason": "Check understanding"},
        {"op": "open_fsrs_review", "params": {}, "label": "FSRS", "reason": "Review due cards"},
        {"op": "set_depth_mode", "params": {"depth_mode": "express"}, "label": "Express", "reason": "Faster recap"},
        {"op": "set_studio_theme", "params": {"theme": "dark"}, "label": "Dark theme", "reason": "Comfort"},
        {"op": "set_language", "params": {"language": "en"}, "label": "English", "reason": "Switch UI lang"},
        {"op": "create_student_sheet", "params": {"title": "My Proof"}, "label": "New sheet", "reason": "Practice"},
    ]
    reply = " ".join(f'[[UI_ACTION:{json.dumps(item)}]]' for item in actions_spec) + " Hoàn tất."
    e2e_backend.queue_llm_response(reply)

    with _ws_connect(ws_url, f"t1_f3_cov_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Thực hiện chuỗi thao tác UI",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                    },
                }
            )
        )
        events = _collect_stream_events(ws, event_type="CHAT_STREAM_EVENT")

    emitted = [_extract_ui_action(ev) for ev in events if ev.get("kind") == "ui_action"]
    emitted_ops = [a.get("op") for a in emitted]
    assert emitted_ops == [item["op"] for item in actions_spec]


def test_f3_ws_accepts_ui_action_result_audit_applied_and_undone(ws_url: str) -> None:
    with _ws_connect(ws_url, f"t1_f3_audit_{uuid.uuid4().hex[:8]}") as ws:
        for status in ("applied", "undone"):
            ws.send(
                json.dumps(
                    {
                        "type": "UI_ACTION_RESULT",
                        "payload": {
                            "user_id": "guest_01",
                            "action_id": f"uia_audit_{status}",
                            "op": "switch_omni_tab",
                            "status": status,
                        },
                    }
                )
            )
        ws.send(json.dumps({"type": "VIDEO_SEEK", "payload": {"currentTime": 2.0}}))
        ack, seen = _recv_until_type(ws, "SYNC_ACK")
        assert ack is not None
        assert not any(f.get("type") == "ERROR" for f in seen)


def test_f3_multiple_ui_actions_in_one_turn_preserve_order_and_prose(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        "Mở sách trước nhé. "
        '[[UI_ACTION:{"op":"open_reader","params":{"mode":"pdf"},"label":"Mở sách","reason":"Xem tài liệu"}]] '
        "Sau đó lật trang 2. "
        '[[UI_ACTION:{"op":"reader_navigate","params":{"mode":"pdf","page_number":2},"label":"Trang 2","reason":"Xem công thức"}]] '
        "Em xem kỹ định nghĩa nhé."
    )
    with _ws_connect(ws_url, f"t1_f3_order_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Mở sách trang 2 cho em",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                    },
                }
            )
        )
        events = _collect_stream_events(ws, event_type="CHAT_STREAM_EVENT")

    ui_actions = [_extract_ui_action(ev) for ev in events if ev.get("kind") == "ui_action"]
    assert [a["op"] for a in ui_actions] == ["open_reader", "reader_navigate"]
    assert ui_actions[0]["action_id"] != ui_actions[1]["action_id"]

    spoken = _extract_chat_text(events)
    assert "Mở sách trước nhé." in spoken
    assert "Sau đó lật trang 2." in spoken
    assert "Em xem kỹ định nghĩa nhé." in spoken
    assert "[[UI_ACTION:" not in spoken


# ==============================================================================
# F4: 2-Tier Autonomy + Undo + Confirmation Gate (5 tests)
# ==============================================================================


def test_f4_tier1_safe_ops_emit_auto_undo_and_no_confirmation(ws_url: str, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    tier1_ops = [
        {"op": "switch_omni_tab", "params": {"tab": "graph"}},
        {"op": "reader_navigate", "params": {"mode": "pdf", "page_number": 2}},
        {"op": "set_depth_mode", "params": {"depth_mode": "express"}},
        {"op": "set_studio_theme", "params": {"theme": "dark"}},
        {"op": "select_graph_node", "params": {"node_id": "Matrix"}},
    ]
    e2e_backend.queue_llm_response(" ".join(f'[[UI_ACTION:{json.dumps(x)}]]' for x in tier1_ops) + " Xong.")
    with _ws_connect(ws_url, f"t1_f4_t1_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Chuyển tab và theme",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                    },
                }
            )
        )
        events = _collect_stream_events(ws, event_type="CHAT_STREAM_EVENT")

    actions = [_extract_ui_action(ev) for ev in events if ev.get("kind") == "ui_action"]
    assert len(actions) == len(tier1_ops)
    for act in actions:
        assert act["autonomy_tier"] == "auto_undo"
        assert act["requires_confirmation"] is False
        assert act["reversible"] is True


def test_f4_tier2_destructive_ops_require_confirmation_and_defer_mutation(
    ws_url: str, api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    before = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()["turns"]
    assert len(before) >= 1

    e2e_backend.reset_llm()
    tier2_ops = [
        {"op": "delete_course", "params": {"course_id": seed["course_id"]}},
        {"op": "delete_document", "params": {"file_name": seed["doc_id"]}},
        {
            "op": "clear_chat_history",
            "params": {"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
        },
        {"op": "reset_user_profile", "params": {"user_id": "guest_01"}},
        {"op": "delete_student_sheet", "params": {"sheet_id": "sheet_student_1"}},
    ]
    e2e_backend.queue_llm_response(
        " ".join(f'[[UI_ACTION:{json.dumps(x)}]]' for x in tier2_ops) + " Em xác nhận trước khi xóa nhé."
    )

    with _ws_connect(ws_url, f"t1_f4_t2_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Dọn hết dữ liệu giúp em",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                    },
                }
            )
        )
        events = _collect_stream_events(ws, event_type="CHAT_STREAM_EVENT")

    actions = [_extract_ui_action(ev) for ev in events if ev.get("kind") == "ui_action"]
    assert [a["op"] for a in actions] == [x["op"] for x in tier2_ops]
    for act in actions:
        assert act["autonomy_tier"] == "confirm_required"
        assert act["requires_confirmation"] is True

    # Nothing mutated before confirmation (only the triggering CHAT_STREAM turn was appended)
    after = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()["turns"]
    before_ids = {t["id"] for t in before}
    after_ids = {t["id"] for t in after}
    assert before_ids.issubset(after_ids)
    assert len(after) == len(before) + 1

    courses = api_client.get("/api/courses", params={"user_id": "guest_01"}).json()["courses"]
    assert any(c["course_id"] == seed["course_id"] for c in courses)
    documents = api_client.get("/api/documents").json()["documents"]
    assert any(d["file_name"] == seed["doc_id"] for d in documents)
    users = api_client.get("/api/users").json()["users"]
    assert any(u["user_id"] == "guest_01" for u in users)


def test_f4_ui_action_confirm_approved_executes_backend_mutation(
    ws_url: str, api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    before = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()["turns"]
    assert len(before) >= 1

    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        f'[[UI_ACTION:{json.dumps({"op": "clear_chat_history", "params": {"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]}, "label": "Xóa lịch sử chat", "reason": "Theo yêu cầu"})}]]'
    )
    with _ws_connect(ws_url, f"t1_f4_ok_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Xóa lịch sử chat mục này",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                    },
                }
            )
        )
        events = _collect_stream_events(ws, event_type="CHAT_STREAM_EVENT")
        act = _extract_ui_action(next(ev for ev in events if ev.get("kind") == "ui_action"))

        ws.send(
            json.dumps(
                {
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {
                        "user_id": "guest_01",
                        "action_id": act["action_id"],
                        "approved": True,
                    },
                }
            )
        )
        confirmed, _ = _recv_until_type(ws, "UI_ACTION_CONFIRMED")
        assert confirmed is not None
        assert confirmed["payload"]["action_id"] == act["action_id"]

    after = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()["turns"]
    assert len(after) == 0


def test_f4_ui_action_confirm_rejected_cancels_and_preserves_data(
    ws_url: str, api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    before = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()["turns"]
    assert len(before) >= 1

    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        f'[[UI_ACTION:{json.dumps({"op": "clear_chat_history", "params": {"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]}, "label": "Xóa chat", "reason": "Test cancel"})}]]'
    )
    with _ws_connect(ws_url, f"t1_f4_rej_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Xóa lịch sử chat giúp em",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                    },
                }
            )
        )
        events = _collect_stream_events(ws, event_type="CHAT_STREAM_EVENT")
        act = _extract_ui_action(next(ev for ev in events if ev.get("kind") == "ui_action"))

        ws.send(
            json.dumps(
                {
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {
                        "user_id": "guest_01",
                        "action_id": act["action_id"],
                        "approved": False,
                    },
                }
            )
        )
        cancelled, _ = _recv_until_type(ws, "UI_ACTION_CANCELLED")
        assert cancelled is not None
        assert cancelled["payload"]["action_id"] == act["action_id"]

    after = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()["turns"]
    assert len(after) >= len(before)


def test_f4_dynamic_overwrite_guard_escalates_generate_quiz_and_start_lesson(
    ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        '[[UI_ACTION:{"op":"generate_quiz","params":{"target_section":"Section 1: Eigenvalues"},"label":"Tạo quiz mới","reason":"Luyện lại"}]] '
        '[[UI_ACTION:{"op":"start_lesson","params":{"target_section":"Section 1: Eigenvalues"},"label":"Giảng lại","reason":"Ôn tập"}]]'
    )
    busy_tel = _make_telemetry(
        course_id=seed["course_id"],
        document_name=seed["doc_id"],
        section_name=seed["sections"][0],
        active_tab="quiz",
        answered_count=2,
        has_active_session=True,
    )
    with _ws_connect(ws_url, f"t1_f4_dyn_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Tạo đề mới và giảng lại từ đầu",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                        "workspace_telemetry": busy_tel,
                    },
                }
            )
        )
        events = _collect_stream_events(ws, event_type="CHAT_STREAM_EVENT")

    actions = [_extract_ui_action(ev) for ev in events if ev.get("kind") == "ui_action"]
    by_op = {a["op"]: a for a in actions}
    assert by_op["generate_quiz"]["autonomy_tier"] == "confirm_required"
    assert by_op["generate_quiz"]["requires_confirmation"] is True
    assert by_op["start_lesson"]["autonomy_tier"] == "confirm_required"
    assert by_op["start_lesson"]["requires_confirmation"] is True


# ==============================================================================
# F5: Stage 2 Extension Contracts (5 tests)
# ==============================================================================


def test_f5_stage2_python_contracts_defined() -> None:
    profile = DisciplineProfile(
        category="stem_theoretical",
        sub_discipline="Linear Algebra",
        confidence=0.95,
        math_density=0.9,
        code_density=0.1,
        diagram_density=0.3,
        recommended_depth="deep",
        supports_symbolic_math=True,
    )
    cfg = IngestionModeConfig(depth_choice="deep", discipline_profile=profile)
    req = LosslessModeSwitchRequest(
        user_id="guest_01",
        course_id="c1",
        document_name="e2e_sample.pdf",
        from_mode="express",
        to_mode="deep",
    )
    res = LosslessModeSwitchResult(
        document_name="e2e_sample.pdf",
        from_mode="express",
        to_mode="deep",
        active_mode="deep",
        discipline_profile=profile,
        preserved_mastery_count=3,
        preserved_fsrs_count=2,
        preserved_board_sheets_count=1,
        preserved_chat_turns_count=4,
        preserved_handovers_count=1,
    )
    assert IngestDepthChoice is not None
    assert DisciplineCategory is not None
    assert cfg.model_dump()["discipline_profile"]["category"] == "stem_theoretical"
    assert req.to_mode == "deep"
    assert res.active_mode == "deep"


def test_f5_stage2_typescript_contracts_and_no_enum() -> None:
    ts_path = FRONTEND_DIR / "types" / "futureStages.ts"
    assert ts_path.exists()
    ts_text = ts_path.read_text(encoding="utf-8")
    assert not re.search(r"\benum\b", ts_text), "futureStages.ts must comply with erasableSyntaxOnly (no enum)"
    for symbol in (
        "DisciplineCategory",
        "DisciplineProfile",
        "IngestDepthChoice",
        "IngestionModeConfig",
        "LosslessModeSwitchRequest",
        "LosslessModeSwitchResult",
    ):
        assert symbol in ts_text

    idx_text = (FRONTEND_DIR / "types" / "index.ts").read_text(encoding="utf-8")
    assert "futureStages" in idx_text


def test_f5_ingest_document_request_and_post_ingest_support_optional_config(
    api_client: Any, e2e_backend: Any
) -> None:
    req = IngestDocumentRequest(
        content="# Linear Algebra\n\n## Section 1\nMatrix basics.",
        file_name="stage2_contract_check.md",
        ingestion_config={"depth_choice": "express", "auto_detect_discipline": True},
    )
    assert req.ingestion_config is not None
    assert req.ingestion_config["depth_choice"] == "express"

    resp = api_client.post(
        "/api/ingest",
        json={
            "user_id": "guest_01",
            "file_name": "stage2_ingest_e2e.md",
            "content": "# Optimization\n\n## Gradient Descent\nMinimize loss L(theta).",
            "async_mode": True,
            "ingestion_config": {
                "depth_choice": "express",
                "auto_detect_discipline": True,
                "preserve_raw_chunks": True,
            },
        },
    )
    assert resp.status_code == 200
    assert resp.json()["file_name"] == "stage2_ingest_e2e.md"


def test_f5_lossless_mode_switch_enforces_preservation_flags() -> None:
    req = LosslessModeSwitchRequest(
        document_name="e2e_sample.pdf",
        from_mode="express",
        to_mode="deep",
    )
    assert req.preserve_mastery is True
    assert req.preserve_fsrs_cards is True
    assert req.preserve_board_sheets is True
    assert req.preserve_chat_turns is True
    assert req.preserve_handovers is True

    res = LosslessModeSwitchResult(
        document_name="e2e_sample.pdf",
        from_mode="express",
        to_mode="deep",
        active_mode="deep",
        preserved_mastery_count=5,
        preserved_fsrs_count=3,
        preserved_board_sheets_count=2,
        preserved_chat_turns_count=7,
        preserved_handovers_count=1,
    )
    dumped = res.model_dump()
    for key in (
        "preserved_mastery_count",
        "preserved_fsrs_count",
        "preserved_board_sheets_count",
        "preserved_chat_turns_count",
        "preserved_handovers_count",
    ):
        assert dumped[key] >= 1


def test_f5_stage2_ui_and_stage3_studio_integrated_with_stage4_isolated(
    api_client: Any, e2e_backend: Any
) -> None:
    course_id = e2e_backend.seeded_data["course_id"]
    panel_files = list((FRONTEND_DIR / "components").rglob("CourseProjectPanel.tsx"))
    assert len(panel_files) == 1, f"Expected CourseProjectPanel.tsx under components/, got {panel_files}"
    project_studio_ui = [
        p.name for p in (FRONTEND_DIR / "components").rglob("*.tsx") if "projectstudio" in p.name.lower()
    ]
    assert project_studio_ui == ["ProjectStudioPanel.tsx"]
    code_workbench_ui = [
        p.name for p in (FRONTEND_DIR / "components").rglob("*.tsx") if "codeworkbench" in p.name.lower()
    ]
    assert code_workbench_ui == [], f"Stage 4 *CodeWorkbench*.tsx forbidden: {code_workbench_ui}"

    panel_text = panel_files[0].read_text(encoding="utf-8")
    main_canvas_text = (FRONTEND_DIR / "components" / "canvas" / "MainCanvas.tsx").read_text(encoding="utf-8")
    upload_modal_text = (FRONTEND_DIR / "components" / "canvas" / "CourseUploadModal.tsx").read_text(encoding="utf-8")
    app_header_text = (FRONTEND_DIR / "components" / "layout" / "AppHeader.tsx").read_text(encoding="utf-8")
    assert "course-project-panel" in panel_text
    assert "ProjectStudioPanel" in main_canvas_text
    assert 'displayedTab === "project"' in main_canvas_text
    assert "upload-depth-deep" in upload_modal_text
    assert "course-discipline-badge" in app_header_text

    assert api_client.get(f"/api/courses/{course_id}/mode", params={"user_id": "guest_01"}).status_code == 200
    assert api_client.get(f"/api/courses/{course_id}/project", params={"user_id": "guest_01"}).status_code == 200
    assert api_client.get("/api/project-studio/workspaces").status_code == 400
    assert (
        api_client.get(
            "/api/project-studio/workspaces",
            params={"course_id": course_id, "user_id": "guest_01"},
        ).status_code
        == 200
    )
    assert (
        api_client.get(
            "/api/project-studio/workspaces",
            params={"course_id": "unknown_stage3_course_xyz", "user_id": "guest_01"},
        ).status_code
        == 404
    )
    assert api_client.get("/api/code-workbench/sessions").status_code == 404


# ==============================================================================
# F6: Stage 3 Extension Contracts (5 tests)
# ==============================================================================


def test_f6_stage3_python_contracts_defined() -> None:
    d = ProjectDeliverable(deliverable_id="d1", title="Solver", artifact_type="code")
    m = ProjectMilestone(milestone_id="m1", title="Step 1", status="available", deliverables=[d])
    link = ChapterProjectLink(
        link_id="l1",
        chapter_name="Chapter 1",
        project_id="p1",
        milestone_ids=["m1"],
    )
    ws = ProjectStudioWorkspace(
        project_id="p1",
        title="Matrix Lab",
        milestones=[m],
        chapter_links=[link],
    )
    assert ProjectMilestoneStatus is not None
    assert ws.milestones[0].status == "available"


def test_f6_stage3_typescript_contracts_exported() -> None:
    ts_text = (FRONTEND_DIR / "types" / "futureStages.ts").read_text(encoding="utf-8")
    for symbol in (
        "ProjectMilestoneStatus",
        "ProjectMilestone",
        "ProjectDeliverable",
        "ChapterProjectLink",
        "ProjectStudioWorkspace",
    ):
        assert symbol in ts_text


def test_f6_project_studio_workspace_and_chapter_link_roundtrip() -> None:
    ws = ProjectStudioWorkspace(
        project_id="proj_lin_alg",
        course_id="c1",
        user_id="guest_01",
        title="Eigenvalue Power Iteration",
        discipline="computer_science",
        milestones=[
            ProjectMilestone(
                milestone_id="ms_1",
                title="Power Method",
                status="in_progress",
                linked_chapter="Chapter 1: Foundations",
                linked_sections=["Section 1: Eigenvalues"],
                required_concept_ids=["Matrix", "Eigenvalue"],
                deliverables=[
                    ProjectDeliverable(
                        deliverable_id="del_1",
                        title="power_iter.py",
                        artifact_type="code",
                        acceptance_criteria=["Converges to dominant eigenvalue"],
                    )
                ],
            )
        ],
        chapter_links=[
            ChapterProjectLink(
                link_id="lnk_1",
                course_id="c1",
                document_name="e2e_sample.pdf",
                chapter_name="Chapter 1: Foundations",
                section_names=["Section 1: Eigenvalues"],
                project_id="proj_lin_alg",
                milestone_ids=["ms_1"],
                unlocked_by_concepts=["Matrix"],
                sync_status="synced",
            )
        ],
        active_milestone_id="ms_1",
        completion_percent=50.0,
    )
    raw_json = ws.model_dump_json()
    restored = ProjectStudioWorkspace.model_validate_json(raw_json)
    assert restored == ws
    assert restored.chapter_links[0].milestone_ids == ["ms_1"]


def test_f6_iproject_studio_service_protocol_contract() -> None:
    assert InterfacesProjectStudioService is IProjectStudioService
    for method_name in (
        "create_or_sync_workspace",
        "get_workspace",
        "sync_chapter_progress",
        "submit_deliverable",
    ):
        assert callable(getattr(IProjectStudioService, method_name))

    class _ValidService:
        def create_or_sync_workspace(self, user_id: str, course_id: str, chapters: List[str]) -> ProjectStudioWorkspace:
            return ProjectStudioWorkspace(project_id="p", course_id=course_id, user_id=user_id, title="T")

        def get_workspace(self, user_id: str, course_id: str) -> Optional[ProjectStudioWorkspace]:
            return None

        def sync_chapter_progress(
            self, user_id: str, course_id: str, chapter_name: str, learned_concepts: List[str]
        ) -> ProjectStudioWorkspace:
            return ProjectStudioWorkspace(project_id="p", course_id=course_id, user_id=user_id, title="T")

        def submit_deliverable(
            self, user_id: str, project_id: str, milestone_id: str, deliverable: ProjectDeliverable
        ) -> ProjectMilestone:
            return ProjectMilestone(milestone_id=milestone_id, title="M")

    class _IncompleteService:
        pass

    assert isinstance(_ValidService(), IProjectStudioService)
    assert not isinstance(_IncompleteService(), IProjectStudioService)


def test_f6_stage3_studio_mounted_anti_ghostwriting_and_stage4_boundary(
    api_client: Any, e2e_backend: Any
) -> None:
    course_id = e2e_backend.seeded_data["course_id"]
    stage3_files = list((FRONTEND_DIR / "components").rglob("ProjectStudioPanel.tsx"))
    assert len(stage3_files) == 1
    studio_text = stage3_files[0].read_text(encoding="utf-8")
    for testid in (
        "project-studio-panel",
        "project-milestone-rail",
        "project-deliverable-workspace",
        "project-building-blocks-tray",
        "project-rubric-review",
    ):
        assert testid in studio_text

    assert api_client.get("/api/project-studio/workspaces").status_code == 400
    assert (
        api_client.get(
            "/api/project-studio/workspaces",
            params={"course_id": "unknown_s3_course_xyz", "user_id": "guest_01"},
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

    # Anti-Ghostwriting: tutor actor must be rejected with 403 on draft/submit/sync routes
    assert (
        api_client.put(
            "/api/project-studio/draft",
            json={
                "user_id": "guest_01",
                "course_id": course_id,
                "milestone_id": "ms_1",
                "deliverable_id": "del_1",
                "draft_content": "Tutor ghostwritten draft",
                "actor": "professor",
            },
        ).status_code
        == 403
    )
    assert (
        api_client.post(
            "/api/project-studio/deliverables",
            json={
                "user_id": "guest_01",
                "course_id": course_id,
                "milestone_id": "ms_1",
                "deliverable_id": "del_1",
                "draft_content": "Tutor ghostwritten submission",
                "actor": "professor",
            },
        ).status_code
        == 403
    )

    # Stage 4 Code Workbench boundary strictly preserved
    stage4_ui = [
        p.name for p in (FRONTEND_DIR / "components").rglob("*.tsx") if "codeworkbench" in p.name.lower()
    ]
    assert stage4_ui == []
    assert api_client.get("/api/code-workbench/sessions").status_code == 404


# ==============================================================================
# F7: Stage 4 Extension Contracts (5 tests)
# ==============================================================================


def test_f7_stage4_python_contracts_defined() -> None:
    for sym in (
        SupportedCodeLanguage,
        CodeFileBuffer,
        SymbolicTraceStep,
        SymbolicDryRunTrace,
        PRReviewSeverity,
        PRReviewComment,
        CodeReviewVerdict,
        InlinePRReview,
        CodeWorkbenchSession,
        ICodeWorkbenchEvaluator,
    ):
        assert sym is not None


def test_f7_stage4_typescript_contracts_exported() -> None:
    ts_text = (FRONTEND_DIR / "types" / "futureStages.ts").read_text(encoding="utf-8")
    for symbol in (
        "SupportedCodeLanguage",
        "CodeFileBuffer",
        "SymbolicTraceStep",
        "SymbolicDryRunTrace",
        "PRReviewSeverity",
        "PRReviewComment",
        "CodeReviewVerdict",
        "InlinePRReview",
        "CodeWorkbenchSession",
    ):
        assert symbol in ts_text


def test_f7_multilanguage_code_buffer_and_symbolic_trace_validation() -> None:
    samples = [
        ("python", "solver.py", "def eig(a): return a"),
        ("typescript", "solver.ts", "export const eig = (a: number) => a;"),
        ("cpp", "solver.cpp", "double eig(double a) { return a; }"),
        ("rust", "solver.rs", "pub fn eig(a: f64) -> f64 { a }"),
    ]
    for lang, path, code in samples:
        buf = CodeFileBuffer(file_id=f"f_{lang}", path=path, language=lang, content=code, is_entrypoint=True)  # type: ignore[arg-type]
        trace = SymbolicDryRunTrace(
            trace_id=f"tr_{lang}",
            language=lang,  # type: ignore[arg-type]
            entry_symbol="eig",
            steps=[
                SymbolicTraceStep(
                    step_index=0,
                    file_path=path,
                    line_number=1,
                    expression="a > 0",
                    variable_bindings={"a": "sym_a"},
                    path_condition="a > 0",
                    condition_outcome=True,
                )
            ],
            invariants_checked=["non_zero_eigenvector"],
            passed=True,
        )
        restored = SymbolicDryRunTrace.model_validate_json(trace.model_dump_json())
        assert restored.language == lang
        assert buf.language == lang


def test_f7_inline_pr_review_and_comment_validation() -> None:
    comment = PRReviewComment(
        comment_id="c1",
        file_path="solver.py",
        start_line=12,
        end_line=15,
        severity="warning",
        category="numerical_stability",
        title="Normalize vector at each step",
        body="Divide v_{k+1} by ||v_{k+1}|| to avoid overflow.",
        concept_id="Eigenvalue",
        suggested_patch="v = v / np.linalg.norm(v)",
    )
    review = InlinePRReview(
        review_id="rev_1",
        session_id="wb_1",
        verdict="changes_requested",
        summary="Good structure; add normalization.",
        comments=[comment],
        strengths=["Clean loop condition"],
        next_concept_ids=["Eigenvector"],
    )
    session = CodeWorkbenchSession(
        session_id="wb_1",
        language="python",
        files=[CodeFileBuffer(file_id="f1", path="solver.py", language="python", is_entrypoint=True)],
        active_file_path="solver.py",
        latest_review=review,
        status="reviewed",
    )
    assert session.latest_review is not None
    assert session.latest_review.comments[0].severity == "warning"


def test_f7_icode_workbench_evaluator_and_negative_boundary(api_client: Any) -> None:
    assert InterfacesCodeWorkbenchEvaluator is ICodeWorkbenchEvaluator
    assert callable(getattr(ICodeWorkbenchEvaluator, "run_symbolic_dry_run"))
    assert callable(getattr(ICodeWorkbenchEvaluator, "generate_inline_pr_review"))

    stage4_ui = [
        p.name for p in (FRONTEND_DIR / "components").rglob("*.tsx") if "codeworkbench" in p.name.lower()
    ]
    assert stage4_ui == []
    assert api_client.get("/api/code-workbench/sessions").status_code == 404
