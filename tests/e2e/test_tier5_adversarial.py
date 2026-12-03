"""Tier 5 White-Box Adversarial Coverage & Regression Tests (GAP-01 through GAP-12).

Tests run against the genuine isolated FastAPI + WebSocket + LearningApplication +
RuntimeEngine + MultiAgentRuntime + Neo4jManager + SimulationAgent stack.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import sys
import threading
import uuid
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, Tuple

import pytest

from agents.simulation_agent import SimulationAgent
from core.schemas import (
    AgentMessage,
    AgentResult,
    AgentTask,
    BlackboardState,
    CriticReport,
    PlanStep,
)
from database.semantic_dag import Neo4jManager
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import _parse_concept_list
from runtime.protocols import StreamingBeatExtractor
from runtime.ui_action_bus import normalize_ui_action
from tests.e2e.harness import FakeChatModel

pytestmark = [pytest.mark.e2e, pytest.mark.stage1]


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


def _recv_until_type(ws: Any, target_types: Tuple[str, ...], max_frames: int = 40) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    seen: List[Dict[str, Any]] = []
    for _ in range(max_frames):
        frame = json.loads(ws.recv(timeout=10))
        seen.append(frame)
        if frame.get("type") in target_types:
            return frame, seen
    raise AssertionError(f"Did not receive any of {target_types}; got {[f.get('type') for f in seen]}")


def test_tier5_gap01_dirty_reader_telemetry_still_escalates_generate_quiz_on_ws(
    ws_url: str, e2e_backend: Any
) -> None:
    """GAP-01: Dirty reader subfield in WS telemetry must NOT suppress dynamic Tier-2 escalation for generate_quiz."""
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        'Mình tạo đề mới nhé! [[UI_ACTION:{"op":"generate_quiz","params":{"section_name":"'
        + seed["sections"][0]
        + '"},"label":"Tạo đề mới"}]]'
    )

    with _ws_connect(ws_url, f"t5_gap01_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Tạo bài quiz mới giúp em",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "workspace_telemetry": {
                            "reader": {"page_number": "NOT_AN_INT", "zoom_pct": "BAD"},
                            "graph": {"scope": "invalid_scope"},
                            "quiz": {
                                "total_questions": 5,
                                "answered_count": 3,
                                "is_graded": False,
                            },
                        },
                    },
                }
            )
        )
        events = _collect_stream_events(ws)
        ui_events = [e for e in events if e.get("kind") == "ui_action"]
        assert ui_events, f"Expected ui_action event, got {events}"
        act = ui_events[0]["payload"]
        assert act["op"] == "generate_quiz"
        assert act["autonomy_tier"] == "confirm_required"
        assert act["requires_confirmation"] is True


def test_tier5_gap02_ws_rejects_cross_user_clear_override_and_leaves_victim_intact(
    ws_url: str, api_client: Any, e2e_backend: Any
) -> None:
    """GAP-02: Confirming clear_chat_history with params['user_id']='guest_01' as 'attacker_user' fails and preserves victim data."""
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()

    # Seed victim history via REST chat first so guest_01 definitely has turns
    before_hist = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()
    before_count = len(before_hist.get("turns") or [])
    assert before_count >= 1

    action_id = f"uia_cross_{uuid.uuid4().hex[:8]}"
    e2e_backend.queue_llm_response(
        f'Clearing history [[UI_ACTION:{{"action_id":"{action_id}","op":"clear_chat_history","params":{{"scope":"all","user_id":"guest_01"}},"label":"Clear all"}}]]'
    )

    with _ws_connect(ws_url, f"t5_gap02_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "attacker_user",
                        "query": "Clear chat history",
                        "mode": "GLOBAL_QA",
                        "target_file": seed["doc_id"],
                    },
                }
            )
        )
        events = _collect_stream_events(ws)
        ui_events = [e for e in events if e.get("kind") == "ui_action"]
        assert ui_events and ui_events[0]["payload"]["action_id"] == action_id

        # Attacker confirms; backend MUST reject cross-user override with ERROR containing action_id
        ws.send(
            json.dumps(
                {
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {
                        "user_id": "attacker_user",
                        "action_id": action_id,
                        "approved": True,
                    },
                }
            )
        )
        err_frame, _ = _recv_until_type(ws, ("ERROR", "UI_ACTION_CONFIRMED"))
        assert err_frame["type"] == "ERROR"
        assert err_frame["payload"]["action_id"] == action_id
        assert "mismatch" in str(err_frame["payload"]["error"]).lower()

    after_hist = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
    ).json()
    assert len(after_hist.get("turns") or []) == before_count

    # Also verify target_summary population on delete_user_profile / reset_user_profile
    del_norm = normalize_ui_action({"op": "delete_user_profile", "params": {"target_user_id": "guest_01"}})
    assert del_norm is not None and del_norm["target_summary"] == "profile:guest_01"


def test_tier5_gap03_semantic_dag_delete_source_concurrent_snapshot_safety(
    tmp_path: Any, monkeypatch: Any
) -> None:
    """GAP-03: Concurrent delete_source + _save_local_snapshot produces zero errors and valid JSON."""
    monkeypatch.setattr(
        Neo4jManager,
        "_open_driver",
        staticmethod(lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("offline"))),
    )
    mgr = Neo4jManager(uri="bolt://127.0.0.1:1", user="neo4j", password="pw")
    snap_path = tmp_path / "e2e_graph_local.json"
    mgr._local_snapshot_path = str(snap_path)
    mgr.local_persist_enabled = True

    errors: List[BaseException] = []
    old_interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        for i in range(40):
            doc = f"doc_{i % 5}.pdf"
            mgr._sessions_store()[f"u1::{doc}::s{i}"] = {"file": doc, "section": f"s{i}", "status": "ACTIVE"}
            mgr._bridges_store()[("u1", doc, f"s{i}")] = {"note": "x"}
            mgr._handovers_store()[f"u1::{doc}::s{i}"] = [{"from_section": f"s{i}"}]
            mgr._concepts_store()[f"k_{i}"] = {"id": f"k_{i}", "source_locators": [f"{doc}::s{i}"]}
            mgr._edges_store().append({"source": f"k_{i}", "target": f"k_{(i+1)%40}", "relation": "RELATES_TO", "locator": f"{doc}::s{i}"})

        def _deleter() -> None:
            try:
                for i in range(25):
                    mgr.delete_source(f"doc_{i % 5}.pdf")
            except BaseException as exc:
                errors.append(exc)

        def _saver() -> None:
            try:
                for _ in range(30):
                    mgr._save_local_snapshot()
            except BaseException as exc:
                errors.append(exc)

        threads = [
            threading.Thread(target=_deleter),
            threading.Thread(target=_deleter),
            threading.Thread(target=_saver),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15.0)
            assert not t.is_alive()

        assert errors == []
        assert json.loads(snap_path.read_text(encoding="utf-8"))["version"] == 1
    finally:
        sys.setswitchinterval(old_interval)


def test_tier5_gap04_gap08_ws_partial_telemetry_merge_null_copilot_lang_and_safe_bool(
    ws_url: str, e2e_backend: Any
) -> None:
    """GAP-04 & GAP-08: Partial telemetry deep-merge, null ambient_copilot_enabled, en language, and stringified bools."""
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()

    with _ws_connect(ws_url, f"t5_gap04_{uuid.uuid4().hex[:8]}") as ws:
        # 1. Seed full telemetry with English language and open PDF page 2
        ws.send(
            json.dumps(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "guest_01",
                        "ambient_copilot_enabled": True,
                        "workspace_telemetry": {
                            "user_id": "guest_01",
                            "language": "en",
                            "document_name": seed["doc_id"],
                            "section_name": seed["sections"][0],
                            "active_tab": "scratchpad",
                            "reader": {
                                "is_open": True,
                                "mode": "pdf",
                                "page_number": 2,
                                "highlighted_text": "EigenvalueKeep_77",
                            },
                        },
                    },
                }
            )
        )
        # 2. Partial update with ambient_copilot_enabled: None and only active_tab
        ws.send(
            json.dumps(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "guest_01",
                        "ambient_copilot_enabled": None,
                        "workspace_telemetry": {"active_tab": "quiz"},
                    },
                }
            )
        )
        # 3. Chat turn with partial reader patch -> prompt must still contain preserved highlight & doc
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Continue explaining",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "workspace_telemetry": {"reader": {"page_number": 4}},
                    },
                }
            )
        )
        events = _collect_stream_events(ws)
        assert events[-1]["kind"] == "final"
        prompts = e2e_backend.get_recorded_prompts()
        assert any("EigenvalueKeep_77" in p and "p.4" in p and "tab=quiz" in p for p in prompts)

        # 4. Stringified false metrics ("is_graded": "false", "is_thinking": "0") must NOT invert gates;
        #    English top-level language without workspace_telemetry.language must emit English hint.
        ws.send(
            json.dumps(
                {
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "guest_01",
                        "language": "en",
                        "ambient_copilot_enabled": None,
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": f"fp_t5_en_{uuid.uuid4().hex[:6]}",
                        "target_id": "q_0",
                        "metrics": {
                            "option_flips": 3,
                            "total_changes": 3,
                            "is_graded": "false",
                            "is_thinking": "0",
                        },
                        "workspace_telemetry": {"active_tab": "quiz"},
                    },
                }
            )
        )
        obs_frame, _ = _recv_until_type(ws, ("IMPLICIT_OBSERVATION",))
        assert obs_frame["payload"]["title"] == "Quick quiz hint"


def test_tier5_gap05_gap06_gap07_gap11_gap12_runtime_protocol_and_simulation_schema(
    ws_url: str, api_client: Any, e2e_backend: Any
) -> None:
    """GAP-05, GAP-06, GAP-07, GAP-11, GAP-12: Runtime ui_actions, WS CHAT_RESPONSE & REST /api/chat ui_actions,
    chunked >2400-char [[UI_ACTION:...]], _parse_concept_list, and SimulationAgent non-fallback schema."""
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()

    # GAP-06a: WS USER_QUESTION (CHAT_RESPONSE) carries metadata.ui_actions
    e2e_backend.queue_llm_response(
        'Open graph tab [[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"graph"},"label":"Open Graph"}]]'
    )
    with _ws_connect(ws_url, f"t5_gap06_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "USER_QUESTION",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Show me the graph",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                    },
                }
            )
        )
        chat_resp, _ = _recv_until_type(ws, ("CHAT_RESPONSE",))
        meta_ui = chat_resp["payload"]["metadata"].get("ui_actions") or []
        assert len(meta_ui) == 1
        assert meta_ui[0]["op"] == "switch_omni_tab"

    # GAP-06b: REST POST /api/chat carries metadata.ui_actions
    e2e_backend.queue_llm_response(
        'Open quiz tab [[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"quiz"},"label":"Open Quiz"}]]'
    )
    rest_resp = api_client.post(
        "/api/chat",
        json={
            "user_id": "guest_01",
            "query": "Open quiz",
            "mode": "LOCAL_QA",
            "target_file": seed["doc_id"],
            "target_section": seed["sections"][0],
        },
    )
    assert rest_resp.status_code == 200
    rest_ui = rest_resp.json().get("metadata", {}).get("ui_actions") or []
    assert len(rest_ui) == 1
    assert rest_ui[0]["op"] == "switch_omni_tab"
    assert rest_ui[0]["params"]["tab"] == "quiz"

    # GAP-07: Chunked >= 2600-char [[UI_ACTION:...]] via StreamingBeatExtractor
    long_tag = json.dumps(
        {
            "op": "reader_navigate",
            "params": {"page_number": 2, "highlight_text": "H" * 2500},
            "label": "Open page 2",
            "reason": "Big payload test",
        }
    )
    stream_txt = f"Before [[UI_ACTION:{long_tag}]] after"
    ext = StreamingBeatExtractor()
    stream_evs = []
    for i in range(0, len(stream_txt), 200):
        stream_evs.extend(ext.feed(stream_txt[i : i + 200]))
    stream_evs.extend(ext.flush())
    parsed_ui = [e for e in stream_evs if e.get("type") == "ui_action"]
    assert len(parsed_ui) == 1
    assert parsed_ui[0]["ui_action"]["op"] == "reader_navigate"

    # GAP-11: _parse_concept_list JSON array & None filtering
    assert _parse_concept_list('["Matrix", "Eigenvalue"]') == ["Matrix", "Eigenvalue"]
    assert _parse_concept_list([None, "", "Eigenvalue"]) == ["Eigenvalue"]

    # GAP-12: FakeChatModel + SimulationAgent produces non-fallback Eigenvalue Scaling Sandbox
    fake_llm = FakeChatModel()
    sim_agent = SimulationAgent(llm_service=SimpleNamespace(chat_llm=fake_llm))
    sim_bb = BlackboardState(target_file="e2e.pdf", target_section="Eigenvalues", lesson_goal="Eigenvalues")
    sim_res = sim_agent.run(
        AgentTask(task_id="t5_sim", agent_name="simulation", instruction="Build eigenvalue sandbox"),
        sim_bb,
    )
    assert sim_res.success is True
    sim_payload = sim_res.message.metadata["simulation"]
    assert sim_payload["title"] == "Eigenvalue Scaling Sandbox"
    assert [p["name"] for p in sim_payload["parameters"]] == ["lambda"]
    assert "<canvas" in sim_payload["html_code"].lower()
    assert "<script" in sim_payload["html_code"].lower()

    # Also verify via live REST /api/documents/{doc_id}/simulation endpoint
    sim_http = api_client.post(
        f"/api/documents/{seed['doc_id']}/simulation",
        json={"user_id": "guest_01", "section": seed["sections"][0], "language": "en"},
    )
    assert sim_http.status_code == 200
    http_sim = sim_http.json().get("simulation") or {}
    assert http_sim.get("title") == "Eigenvalue Scaling Sandbox"
    assert [p["name"] for p in (http_sim.get("parameters") or [])] == ["lambda"]

    # GAP-05: Runtime Critic replace & _execute_professor_beat active_session escalation
    from unittest.mock import MagicMock

    rt = MultiAgentRuntime(llm_service=fake_llm, vector_db=MagicMock(), graph_db=MagicMock())
    critic_bb = BlackboardState(target_file="doc.pdf", target_section="Sec 1", lesson_goal="Learn")
    critic_bb.agent_messages.append(AgentMessage(agent_name="professor", role="assistant", content="draft"))
    prof_mock = MagicMock()
    prof_mock.run.return_value = AgentResult(
        task_id="t5_rep",
        agent_name="professor",
        success=True,
        message=AgentMessage(
            agent_name="professor",
            role="assistant",
            content="Revised",
            metadata={"ui_actions": [{"op": "start_lesson", "params": {"section": "Sec 2"}}]},
        ),
    )
    rt.agents["professor"] = prof_mock
    critic_bb.artifacts["active_session"] = {"status": "WAITING_SOCRATIC"}
    step = PlanStep(step_id="s1", agent_name="professor", instruction="i")
    report = CriticReport(status="needs_revision", action="replace", revised_instruction="fix", issues=["x"])
    rep_evs = [
        e
        for e in rt._handle_critic_action(
            step=step,
            original_message_idx=0,
            report=report,
            blackboard=critic_bb,
        )
        if e.get("type") == "ui_action"
    ]
    assert len(rep_evs) == 1
    assert rep_evs[0]["op"] == "start_lesson"
    assert rep_evs[0]["autonomy_tier"] == "confirm_required"
