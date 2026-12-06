"""Unit tests for 0-token 3-regime proactive gate, Lobby/Course proactive rankers,
read-only inspect_project_studio tool, and bounded closed-loop UI_ACTION_RESULT continuation.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.dependencies import get_learning_app
from api.routes.ws import (
    _SESSION_COLD_START_EMITTED,
    _SESSION_CONTINUATION_STATE,
    _SESSION_LAST_PROACTIVE_OFFER,
    _build_course_cold_start_nudge,
    _build_lobby_proactive_nudge,
    _is_affirmative_proactive_reply,
    router as ws_router,
)
from application.events import ApplicationEvent, EventKind
from runtime.react_tools import ReActToolExecutor
from runtime.telemetry_observer import evaluate_proactive_gate
from runtime.ui_action_bus import normalize_ui_action


def test_evaluate_proactive_gate_three_regimes_no_dead_code():
    # Regime 1: Flow protection suppresses everything
    flow = evaluate_proactive_gate(
        dwell_ms=65_000,
        interaction_count=0,
        draft_velocity_cpm=40.0,
    )
    assert flow["decision"] == "SILENT"
    assert flow["regime"] == "FLOW_PROTECTED"

    # Regime 2: Cold-start stall triggers at 12s (NOT dead-coded!)
    cold = evaluate_proactive_gate(
        dwell_ms=12_000,
        interaction_count=0,
        draft_velocity_cpm=0.0,
        cold_start_already_emitted=False,
    )
    assert cold["decision"] == "TRIGGER_COLD_START"
    assert cold["regime"] == "COLD_START_STALL"

    # Once emitted for this visit, cold-start does not spam
    cold_repeat = evaluate_proactive_gate(
        dwell_ms=30_000,
        interaction_count=0,
        draft_velocity_cpm=0.0,
        cold_start_already_emitted=True,
    )
    assert cold_repeat["decision"] == "SILENT"

    # Regime 3: Wheel-spinning on tab thrashing without draft progress
    thrash = evaluate_proactive_gate(
        dwell_ms=15_000,
        interaction_count=5,
        tab_switches_60s=5,
        draft_delta_60s=0,
        cold_start_already_emitted=True,
    )
    assert thrash["decision"] == "TRIGGER_WHEEL_SPINNING"
    assert thrash["reason"] == "tab_thrashing"

    # Regime 3: Wheel-spinning on repeated unmet criteria
    unmet = evaluate_proactive_gate(
        dwell_ms=15_000,
        interaction_count=3,
        submission_count=2,
        unmet_criteria_count=1,
        cold_start_already_emitted=True,
    )
    assert unmet["decision"] == "TRIGGER_WHEEL_SPINNING"
    assert unmet["reason"] == "repeated_unmet_criteria"


def test_lobby_proactive_ranker_prioritizes_active_project_then_parked_then_fsrs():
    class FakeFacade:
        def __init__(self, courses):
            self._courses = courses

        def list_courses(self, user_id="guest_01", language="vi"):
            return self._courses

    # Priority 1: Active uncompleted Project
    f1 = FakeFacade([
        {
            "course_id": "c_math",
            "title": "Linear Algebra",
            "due_count": 5,
            "progress": {"percent": 40.0},
            "project_state": {
                "enabled": True,
                "workspace": {
                    "title": "SVD Compendium",
                    "active_milestone_id": "ms_1",
                    "milestones": [{"milestone_id": "ms_1", "title": "Eigenvalues", "status": "in_progress"}],
                },
            },
        }
    ])
    n1 = _build_lobby_proactive_nudge(f1, "guest_01", "en")
    assert "SVD Compendium" in n1["message"]
    assert n1["action_chips"][0]["ui_actions"][0]["op"] == "select_course"
    assert n1["action_chips"][0]["ui_actions"][0]["params"]["open_tab"] == "project"

    # Priority 2: FSRS due cards when no active uncompleted project
    f2 = FakeFacade([
        {
            "course_id": "c_econ",
            "title": "Macroeconomics",
            "due_count": 4,
            "progress": {"percent": 75.0},
            "project_state": {"enabled": False, "workspace": None},
        }
    ])
    n2 = _build_lobby_proactive_nudge(f2, "guest_01", "en")
    assert "4 FSRS" in n2["message"]
    assert n2["action_chips"][0]["ui_actions"][0]["op"] == "open_fsrs_review"


def test_course_cold_start_nudge_and_affirmative_consent():
    n = _build_course_cold_start_nudge(
        None,
        {"target_section": "Chapter 1: Eigenvalues"},
        "vi",
        {"project_enabled": True, "project_title": "SVD Project", "lesson": {"has_active_session": False}},
    )
    assert "Chapter 1: Eigenvalues" in n["message"]
    assert n["action_chips"][0]["ui_actions"][0]["op"] == "start_lesson"
    assert n["action_chips"][1]["ui_actions"][0]["op"] == "switch_omni_tab"
    assert _is_affirmative_proactive_reply("ok")
    assert _is_affirmative_proactive_reply("dạy đi")
    assert not _is_affirmative_proactive_reply("tại sao định thức bằng 0?")


def test_inspect_project_studio_react_tool_is_read_only():
    def fake_inspector(**kwargs):
        return {
            "enabled": True,
            "frozen": False,
            "workspace": {
                "title": "Linear Systems Proof",
                "discipline": "stem_theoretical",
                "completion_percent": 50.0,
                "active_milestone_id": "ms_1",
                "building_blocks": [{"block_id": "b1"}],
                "milestones": [
                    {
                        "milestone_id": "ms_1",
                        "title": "Milestone 1",
                        "status": "in_progress",
                        "linked_chapter": "Chapter 1",
                        "acceptance_criteria": ["Prove Av = lambda v"],
                        "deliverables": [{"deliverable_id": "d1", "draft_content": "My proof $Av = \\lambda v$"}],
                        "revisions": [],
                    }
                ],
            },
        }

    executor = ReActToolExecutor(project_inspector_fn=fake_inspector)
    res = executor.execute("inspect_project_studio", {}, {"course_id": "c1", "user_id": "u1"})
    assert res["ok"] is True
    assert res["read_only"] is True
    assert res["project_title"] == "Linear Systems Proof"
    assert "$Av = \\lambda v$" in res["active_milestone"]["draft_content"]


def test_ui_action_bus_normalizes_switch_hub_view_and_closed_loop_fields():
    act = normalize_ui_action({
        "op": "switch_hub_view",
        "params": {"view": "projects"},
        "await_continuation": True,
        "hop_index": 1,
        "max_hops": 3,
    })
    assert act is not None
    assert act["op"] == "switch_hub_view"
    assert act["params"]["view"] == "projects"
    assert act["await_continuation"] is True

    # Self-streaming start_lesson must never await continuation
    start_act = normalize_ui_action({
        "op": "start_lesson",
        "params": {},
        "await_continuation": True,
    })
    assert start_act is not None
    assert start_act["await_continuation"] is False


def test_ws_closed_loop_continuation_and_human_barge_in():
    calls = []

    class FakeFacade:
        def get_user_language(self, user_id="guest_01"):
            return "en"

        def stream_ask(self, req, cancel_event=None):
            calls.append(req.query)
            if len(calls) == 1:
                yield ApplicationEvent(
                    kind=EventKind.UI_ACTION,
                    agent_name="professor",
                    payload={
                        "action_id": "act_hop1",
                        "op": "switch_omni_tab",
                        "params": {"tab": "project"},
                        "await_continuation": True,
                        "label": "Open Project Studio",
                    },
                )
                yield ApplicationEvent(kind=EventKind.FINAL, content="Opening Project Studio...", agent_name="professor", payload={})
            else:
                yield ApplicationEvent(kind=EventKind.FINAL, content="Checked your Project draft!", agent_name="professor", payload={})

    app = FastAPI()
    app.include_router(ws_router)
    app.dependency_overrides[get_learning_app] = lambda: FakeFacade()
    client = TestClient(app)

    _SESSION_COLD_START_EMITTED.clear()
    _SESSION_LAST_PROACTIVE_OFFER.clear()
    _SESSION_CONTINUATION_STATE.clear()

    with client.websocket_connect("/api/ws/session/test_loop_sess") as ws:
        assert ws.receive_json()["type"] == "CONNECTED"
        ws.send_json({
            "type": "CHAT_STREAM",
            "payload": {"user_id": "u1", "query": "Check my Project please", "course_id": "c1"},
        })
        ev1 = ws.receive_json()
        assert ev1["type"] == "CHAT_STREAM_EVENT"
        assert ev1["payload"]["kind"] == "ui_action"
        assert ev1["payload"]["payload"]["hop_index"] == 1
        ev2 = ws.receive_json()
        assert ev2["payload"]["kind"] == "final"

        # Send settled UI_ACTION_RESULT -> triggers Hop 1 Continuation
        ws.send_json({
            "type": "UI_ACTION_RESULT",
            "payload": {
                "user_id": "u1",
                "action_id": "act_hop1",
                "op": "switch_omni_tab",
                "status": "applied",
                "workspace_telemetry": {"course_id": "c1", "active_tab": "project"},
            },
        })
        ack = ws.receive_json()
        assert ack["type"] == "UI_ACTION_RESULT_ACK"
        cont_ev = ws.receive_json()
        assert cont_ev["type"] == "CHAT_STREAM_EVENT"
        assert cont_ev["payload"]["content"] == "Checked your Project draft!"
        assert len(calls) == 2
        assert "CLOSED_LOOP_CONTINUATION" in calls[1]

        # Test HUMAN_BARGE_IN cancels cleanly
        ws.send_json({"type": "HUMAN_BARGE_IN", "payload": {"reason": "manual_tab_switch"}})
        barge_ack = ws.receive_json()
        assert barge_ack["type"] == "BARGE_IN_ACK"
        assert barge_ack["payload"]["cancelled"] is True


def test_course_main_trunk_cold_start_prioritizes_parked_and_project_milestone():
    from types import SimpleNamespace
    from api.routes.ws import _build_course_cold_start_nudge

    # 1. Parked Pop takes Priority 1 on Course Main Trunk
    facade_parked = SimpleNamespace(
        get_course_syllabus_view=lambda cid, **kw: {
            "parked_sessions": [{"section": "Embeddings and Softmax", "current_step_idx": 0, "total_steps": 4}],
            "handovers": [{"from_section": "Attention"}],
            "sections": [{"section": "Attention"}, {"section": "Embeddings and Softmax"}],
            "project_state": {
                "enabled": True,
                "frozen": False,
                "workspace": {
                    "title": "Transformer Capstone",
                    "active_milestone_id": "ms_2",
                    "milestones": [
                        {"milestone_id": "ms_2", "order_index": 1, "title": "3 Model Architecture", "status": "in_progress"},
                    ],
                },
            },
        },
        get_due_flashcards=lambda **kw: [],
    )
    res1 = _build_course_cold_start_nudge(
        facade_parked,
        {"user_id": "u1", "course_id": "c_tf", "course_view_mode": "course"},
        "vi",
        {},
    )
    assert "Embeddings and Softmax" in res1["message"]
    assert res1["action_chips"][0]["ui_actions"][0]["op"] == "start_lesson"
    assert res1["action_chips"][1]["ui_actions"][0]["op"] == "focus_project_milestone"

    # 2. Active Uncompleted Project Milestone takes Priority 2 when no parked Pop
    facade_proj = SimpleNamespace(
        get_course_syllabus_view=lambda cid, **kw: {
            "parked_sessions": [],
            "handovers": [{"from_section": "Attention"}],
            "sections": [{"section": "Attention"}, {"section": "Positional Encoding"}],
            "project_state": {
                "enabled": True,
                "frozen": False,
                "workspace": {
                    "title": "Transformer Capstone",
                    "active_milestone_id": "ms_2",
                    "milestones": [
                        {"milestone_id": "ms_1", "order_index": 0, "title": "Overview", "status": "completed"},
                        {"milestone_id": "ms_2", "order_index": 1, "title": "3 Model Architecture", "status": "in_progress"},
                    ],
                },
            },
        },
        get_due_flashcards=lambda **kw: [],
    )
    res2 = _build_course_cold_start_nudge(
        facade_proj,
        {"user_id": "u1", "course_id": "c_tf", "course_view_mode": "course"},
        "vi",
        {},
    )
    assert "M2" in res2["message"]
    assert "Positional Encoding" in res2["message"]
    assert res2["action_chips"][0]["ui_actions"][0]["op"] == "focus_project_milestone"
    assert res2["action_chips"][1]["ui_actions"][0]["op"] == "start_lesson"
    assert res2["action_chips"][1]["ui_actions"][0]["params"]["section"] == "Positional Encoding"


def test_key_pool_504_deadline_exceeded_fails_over_immediately_with_zero_sleep(tmp_path):
    from orchestrator.key_pool import KeyPoolManager

    slept = []
    pool = KeyPoolManager(
        storage_path=tmp_path / "llm_settings.json",
        load_env=False,
        sleep_fn=lambda s: slept.append(s),
    )
    pool.add_keys("gemini", ["key_dead_504_aaaa", "key_good_fast_bbbb"])

    calls = []

    def _call(slot):
        calls.append(slot.api_key)
        if slot.api_key == "key_dead_504_aaaa":
            raise RuntimeError("504 DEADLINE_EXCEEDED: Deadline expired before operation could complete.")
        return "FAST_OK"

    res = pool.execute_with_pool("gemini", _call, op_name="test_504_failover")
    assert res == "FAST_OK"
    assert calls == ["key_dead_504_aaaa", "key_good_fast_bbbb"]
    assert slept == []


def test_inspect_section_prerequisites_filters_later_section_false_edges():
    from types import SimpleNamespace
    from runtime.engine import RuntimeEngine

    engine = RuntimeEngine.__new__(RuntimeEngine)
    engine.vector_db = None
    engine.graph_db = SimpleNamespace(
        get_course_syllabus=lambda cid: {
            "units": [
                {
                    "title": "Preamble & Overview",
                    "source_slices": [
                        {"section": "Preamble & Overview", "main_entities": ["Transformer Architecture"]}
                    ],
                },
                {
                    "title": "Model Variations",
                    "source_slices": [
                        {"section": "6.2 Model Variations", "main_entities": ["Model Variations"]}
                    ],
                },
            ]
        },
        get_batch_prerequisites=lambda concepts, user_id="guest_01": {
            "Transformer Architecture": {
                "learned": [],
                "unlearned": ["Model Variations", "Transformer Architecture", "Linear Algebra"],
            }
        },
    )
    engine._resolve_virtual_course_section = lambda tf, ts, user_id="guest_01": {
        "composed": {"main_entities": ["Transformer Architecture"], "anchor_nodes": []}
    }

    info = engine.inspect_section_prerequisites("u1", "course::c_tf", "Preamble & Overview")
    # Later-section "Model Variations" & own-section "Transformer Architecture" filtered out;
    # genuine external prerequisite "Linear Algebra" preserved.
    assert info["unlearned_prerequisites"] == ["Linear Algebra"]


