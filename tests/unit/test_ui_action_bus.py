"""Comprehensive unit and WebSocket tests for M2.3: UI Action Bus, Streaming Extraction & 2-Tier Confirmation."""

from __future__ import annotations

import json
import threading
from unittest.mock import MagicMock

import pytest
from starlette.testclient import TestClient

from agents.professor_agent import ProfessorAgent
from api.app import create_app
from api.dependencies import get_learning_app, get_runtime_engine
from api.routes import ws as ws_route
from application.contracts import AnswerResult, QuestionRequest
from application.events import EventKind
from application.facade import LearningApplication
from core.schemas import (
    DYNAMIC_OVERWRITE_ESCALATION_OPS,
    TIER1_AUTO_UNDO_OPS,
    TIER2_CONFIRM_REQUIRED_OPS,
    AgentTask,
    BlackboardState,
    LessonTelemetry,
    QuizTelemetry,
    SimulationTelemetry,
    UIAction,
    WorkspaceTelemetrySnapshot,
)
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import RuntimeEngine, SupportAgent
from runtime.protocols import (
    StreamingBeatExtractor,
    _strip_board_tags,
    extract_professor_directives,
)
from runtime.ui_action_bus import (
    PendingUIActionStore,
    apply_dynamic_overwrite_policy,
    execute_confirmed_ui_action,
    normalize_ui_action,
)


class _FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += float(seconds)
        return self.now


class _Chunk:
    def __init__(self, content: str) -> None:
        self.content = content


class _ScriptedStreamLLM:
    def __init__(self, chunks: list[str], invoke_text: str = "") -> None:
        self.chunks = chunks
        self.invoke_text = invoke_text or "".join(chunks)

    def stream(self, messages):
        for piece in self.chunks:
            yield _Chunk(piece)

    def invoke(self, messages):
        return _Chunk(self.invoke_text)


# ==============================================================================
# 1. Protocol Tag Extraction & Anti-Leak Tests
# ==============================================================================


def test_streaming_beat_extractor_parses_ui_action_single_and_char_split():
    tag = '[[UI_ACTION:{"op":"reader_navigate","params":{"page_number":12,"highlight_text":"Gradient {x}"},"label":"Mở trang 12","reason":"Xem công thức"}]]'
    raw = f"Em mở tài liệu nhé! {tag} Phần này rất quan trọng."

    # Single-shot
    ext1 = StreamingBeatExtractor()
    evs1 = ext1.feed(raw) + ext1.flush()
    ui1 = [e["ui_action"] for e in evs1 if e.get("type") == "ui_action"]
    text1 = "".join(e["content"] for e in evs1 if e.get("type") == "token_delta")
    assert len(ui1) == 1
    assert ui1[0]["op"] == "reader_navigate"
    assert ui1[0]["params"]["page_number"] == 12
    assert ui1[0]["params"]["highlight_text"] == "Gradient {x}"
    assert ui1[0]["autonomy_tier"] == "auto_undo"
    assert "[[UI_ACTION" not in text1
    assert "Mở tài liệu" in text1 or "Em mở tài liệu" in text1

    # 1-char split streaming
    ext2 = StreamingBeatExtractor()
    evs2 = []
    for ch in raw:
        evs2.extend(ext2.feed(ch))
    evs2.extend(ext2.flush())
    ui2 = [e["ui_action"] for e in evs2 if e.get("type") == "ui_action"]
    text2 = "".join(e["content"] for e in evs2 if e.get("type") == "token_delta")
    assert len(ui2) == 1
    assert ui2[0]["op"] == "reader_navigate"
    assert "[[UI_ACTION" not in text2


def test_strip_board_tags_and_directives_with_and_without_board_block():
    ui_tag = '[[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"graph"},"label":"Mở đồ thị"}]]'
    plain_raw = f"Thầy chuyển sang tab đồ thị nhé. {ui_tag} Em quan sát các nút."
    stripped_plain = _strip_board_tags(plain_raw)
    assert "[[UI_ACTION" not in stripped_plain
    assert "Thầy chuyển sang tab đồ thị nhé." in stripped_plain

    board_raw = (
        'Intro. [[BOARD_START:{"title":"Test"}]]'
        '[[STEP:{"op":"write_eq","id":"eq1","latex":"a=b"}]]'
        'Giải thích bước 1.'
        '[[BOARD_END:{"takeaway":"a=b"}]] '
        f"{ui_tag}"
    )
    stripped_board = _strip_board_tags(board_raw)
    assert "[[UI_ACTION" not in stripped_board

    dirs = extract_professor_directives(plain_raw)
    assert len(dirs["ui_actions"]) == 1
    assert dirs["ui_actions"][0]["op"] == "switch_omni_tab"
    assert "[[UI_ACTION" not in dirs["clean_markdown"]

    # Malformed JSON or unknown op dropped cleanly
    bad_ext = StreamingBeatExtractor()
    bad_evs = bad_ext.feed('[[UI_ACTION:{bad json}]] [[UI_ACTION:{"op":"hack_system"}]] Ok!') + bad_ext.flush()
    assert [e for e in bad_evs if e.get("type") == "ui_action"] == []
    assert "Ok!" in "".join(e["content"] for e in bad_evs if e.get("type") == "token_delta")


# ==============================================================================
# 2. 2-Tier Policy Enforcement & Dynamic Overwrite Escalation
# ==============================================================================


def test_normalize_ui_action_enforces_tier2_against_llm_bypass():
    assert len(TIER1_AUTO_UNDO_OPS) == 54
    assert len(TIER2_CONFIRM_REQUIRED_OPS) == 13
    assert normalize_ui_action({"op": "unknown_fake_op"}) is None

    for op in TIER2_CONFIRM_REQUIRED_OPS:
        norm = normalize_ui_action({
            "op": op,
            "autonomy_tier": "auto_undo",
            "requires_confirmation": False,
            "reversible": True,
            "params": {"course_id": "c1"},
        })
        assert norm is not None
        assert norm["autonomy_tier"] == "confirm_required"
        assert norm["requires_confirmation"] is True
        assert norm["reversible"] is False
        assert norm["action_id"].startswith("uia_")

    for op in TIER1_AUTO_UNDO_OPS - DYNAMIC_OVERWRITE_ESCALATION_OPS:
        norm = normalize_ui_action({"op": op, "params": {}})
        assert norm is not None
        assert norm["autonomy_tier"] == "auto_undo"
        assert norm["requires_confirmation"] is False


def test_dynamic_overwrite_escalation_for_all_four_ops():
    # 1. start_lesson
    idle_snap = WorkspaceTelemetrySnapshot(lesson=LessonTelemetry(has_active_session=False))
    active_snap = WorkspaceTelemetrySnapshot(
        lesson=LessonTelemetry(has_active_session=True, status="WAITING_SOCRATIC")
    )
    assert normalize_ui_action({"op": "start_lesson"}, workspace_telemetry=idle_snap)["autonomy_tier"] == "auto_undo"
    esc_start = normalize_ui_action({"op": "start_lesson"}, workspace_telemetry=active_snap)
    assert esc_start["autonomy_tier"] == "confirm_required"
    assert esc_start["requires_confirmation"] is True

    # 2. generate_quiz
    fresh_quiz = WorkspaceTelemetrySnapshot(quiz=QuizTelemetry(answered_count=0, is_graded=False))
    in_prog_quiz = WorkspaceTelemetrySnapshot(quiz=QuizTelemetry(answered_count=2, is_graded=False))
    graded_quiz = WorkspaceTelemetrySnapshot(quiz=QuizTelemetry(answered_count=5, is_graded=True))
    assert normalize_ui_action({"op": "generate_quiz"}, workspace_telemetry=fresh_quiz)["autonomy_tier"] == "auto_undo"
    assert normalize_ui_action({"op": "generate_quiz"}, workspace_telemetry=graded_quiz)["autonomy_tier"] == "auto_undo"
    assert normalize_ui_action({"op": "generate_quiz"}, workspace_telemetry=in_prog_quiz)["autonomy_tier"] == "confirm_required"

    # 3. generate_simulation
    no_sim = WorkspaceTelemetrySnapshot(simulation=SimulationTelemetry())
    edited_sim = WorkspaceTelemetrySnapshot(
        simulation=SimulationTelemetry(active_simulation_id="sim_1", widget_values={"k": 2})
    )
    assert normalize_ui_action({"op": "generate_simulation"}, workspace_telemetry=no_sim)["autonomy_tier"] == "auto_undo"
    assert normalize_ui_action({"op": "generate_simulation"}, workspace_telemetry=edited_sim)["autonomy_tier"] == "confirm_required"

    # 4. submit_board_blank
    empty_board = {"sheets": [{"sheet_id": "s1", "items": [{"id": "b1", "op": "fill_blank"}]}]}
    filled_board = {
        "sheets": [{"sheet_id": "s1", "items": [{"id": "b1", "op": "fill_blank", "filled_value": "5"}]}]
    }
    assert (
        normalize_ui_action(
            {"op": "submit_board_blank", "params": {"blank_id": "b1"}},
            board_context=empty_board,
        )["autonomy_tier"]
        == "auto_undo"
    )
    assert (
        normalize_ui_action(
            {"op": "submit_board_blank", "params": {"blank_id": "b1"}},
            board_context=filled_board,
        )["autonomy_tier"]
        == "confirm_required"
    )


# ==============================================================================
# 3. PendingUIActionStore Security, TTL, Isolation & Thread Safety
# ==============================================================================


def test_pending_ui_action_store_security_ttl_and_isolation():
    clock = _FakeClock(1000.0)
    store = PendingUIActionStore(ttl_seconds=300.0, time_fn=clock)

    safe_act = UIAction(action_id="uia_safe", op="switch_omni_tab", params={"tab": "quiz"})
    with pytest.raises(ValueError):
        store.register("s1", "u1", safe_act)

    tier2 = UIAction(
        action_id="uia_del_1",
        op="delete_course",
        params={"course_id": "c1"},
    )
    store.register("s1", "u1", tier2)
    assert store.count_session("s1") == 1

    # Cross-session & cross-user attempts MUST fail WITHOUT deleting owner's entry
    entry, err = store.consume("s2", "u1", "uia_del_1")
    assert entry is None and err == "forbidden"
    entry, err = store.consume("s1", "u2", "uia_del_1")
    assert entry is None and err == "forbidden"
    assert store.count_session("s1") == 1

    # Owner atomic single-use consume succeeds once, fails replay
    entry, err = store.consume("s1", "u1", "uia_del_1")
    assert err is None and entry is not None and entry.action.op == "delete_course"
    replay, err2 = store.consume("s1", "u1", "uia_del_1")
    assert replay is None and err2 == "not_found"

    # TTL expiry
    tier2_exp = UIAction(action_id="uia_exp", op="delete_document", params={"file_name": "a.md"})
    store.register("s1", "u1", tier2_exp)
    clock.advance(300.0)
    exp_entry, exp_err = store.consume("s1", "u1", "uia_exp")
    assert exp_entry is None and exp_err == "expired"

    # clear_session isolation
    store.register("s1", "u1", UIAction(action_id="uia_s1", op="clear_chat_history"))
    store.register("s2", "u1", UIAction(action_id="uia_s2", op="clear_chat_history"))
    assert store.clear_session("s1") == 1
    assert store.count_session("s1") == 0
    assert store.count_session("s2") == 1


def test_pending_ui_action_store_thread_safety():
    store = PendingUIActionStore(ttl_seconds=300.0)
    action = UIAction(action_id="uia_race", op="delete_course", params={"course_id": "c1"})
    store.register("s1", "u1", action)
    wins = []
    lock = threading.Lock()

    def _try_consume():
        entry, err = store.consume("s1", "u1", "uia_race")
        with lock:
            wins.append((entry is not None, err))

    threads = [threading.Thread(target=_try_consume) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sum(1 for ok, _ in wins if ok) == 1
    assert sum(1 for ok, _ in wins if not ok) == 7


# ==============================================================================
# 4. Runtime & Agent Streaming UI Action Emission (Zero Auto-Execution)
# ==============================================================================


def test_streaming_paths_emit_ui_action_without_executing_tier2():
    # 1. SupportAgent -> RuntimeEngine -> LearningApplication.stream_ask
    chunks = [
        "Thầy mở trang 5 và ",
        '[[UI_ACTION:{"action_id":"uia_nav_1","op":"reader_navigate","params":{"page_number":5},"label":"Mở trang 5"}]]',
        'cảnh báo xóa: [[UI_ACTION:{"action_id":"uia_del_doc","op":"delete_document","params":{"file_name":"a.md"},"autonomy_tier":"auto_undo","requires_confirmation":false,"label":"Xóa tài liệu"}]]',
        " xong rồi.",
    ]
    llm = _ScriptedStreamLLM(chunks)
    support = SupportAgent(llm=llm, stream_llm=llm)
    vector_db = MagicMock()
    vector_db.similarity_search.return_value = []
    vector_db.search_semantic_memory.return_value = []
    vector_db.hybrid_search.return_value = []
    vector_db.get_section_exact.return_value = []
    graph_db = MagicMock()
    graph_db.get_user_language.return_value = "vi"
    graph_db.get_chat_history.return_value = []
    graph_db.get_recent_history.return_value = []
    graph_db.get_learned_prerequisites.return_value = []
    graph_db.get_unlearned_prerequisites.return_value = []
    graph_db.get_learner_profile.return_value = {}
    graph_db.get_lesson_session.return_value = None

    engine = RuntimeEngine(vector_db=vector_db, graph_db=graph_db, support_agent=support)
    facade = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=engine,
        vector_store=vector_db,
        graph_store=graph_db,
    )

    app_events = list(
        facade.stream_ask(
            QuestionRequest(user_id="u1", query="Mở trang 5", mode="GLOBAL_QA")
        )
    )
    ui_events = [e for e in app_events if e.kind == EventKind.UI_ACTION]
    assert len(ui_events) == 2
    assert ui_events[0].payload["op"] == "reader_navigate"
    assert ui_events[0].payload["autonomy_tier"] == "auto_undo"
    assert ui_events[1].payload["op"] == "delete_document"
    # Server MUST enforce Tier-2 even when LLM emitted auto_undo!
    assert ui_events[1].payload["autonomy_tier"] == "confirm_required"
    assert ui_events[1].payload["requires_confirmation"] is True
    assert ui_events[1].payload["reversible"] is False
    # Zero auto-execution during streaming!
    vector_db.delete_source.assert_not_called()
    graph_db.delete_source.assert_not_called()

    final_ev = next(e for e in app_events if e.kind == EventKind.FINAL)
    assert "[[UI_ACTION" not in final_ev.content
    assert not any("[[UI_ACTION" in e.content for e in app_events if e.kind == EventKind.TOKEN_DELTA)

    # 2. ProfessorAgent -> MultiAgentRuntime.execute_learning & stream_ask_in_side_frame
    prof_llm = _ScriptedStreamLLM([
        'Xem đồ thị nhé [[UI_ACTION:{"action_id":"uia_prof","op":"switch_omni_tab","params":{"tab":"graph"}}]] [[LESSON_COMPLETE]]'
    ])
    llm_svc = MagicMock()
    llm_svc.chat_llm = prof_llm
    llm_svc.llm = prof_llm
    rt = MultiAgentRuntime(llm_service=llm_svc, vector_db=vector_db, graph_db=graph_db)

    rt_events = list(
        rt.execute_learning(
            user_id="u1",
            target_file="a.md",
            target_section="Sec 1",
            step_data={"step_title": "Sec 1"},
            macro_context="Context",
        )
    )
    rt_ui = [e for e in rt_events if e.get("type") == "ui_action"]
    assert len(rt_ui) == 1
    assert rt_ui[0]["op"] == "switch_omni_tab"
    assert rt_ui[0]["action_id"] == "uia_prof"

    # Seed active session for side_frame streaming
    bb = BlackboardState(user_id="u1", target_file="a.md", target_section="Sec 1", macro_context="Ctx")
    rt._save_session(
        user_id="u1",
        target_file="a.md",
        target_section="Sec 1",
        session_data={
            "session_id": "ls_1",
            "status": "WAITING_SOCRATIC",
            "blackboard_json": bb.model_dump_json(),
        },
        paused_concept="Sec 1",
    )
    side_events = list(
        rt.stream_ask_in_side_frame(
            user_id="u1",
            target_file="a.md",
            target_section="Sec 1",
            query="Mở tab quiz đi thầy",
        )
    )
    side_ui = [e for e in side_events if e.get("type") == "ui_action"]
    assert len(side_ui) == 1
    assert side_ui[0]["op"] == "switch_omni_tab"


# ==============================================================================
# 5. Confirmed Execution & WS End-to-End 2-Tier Gate Tests
# ==============================================================================


def test_execute_confirmed_ui_action_all_backend_destructive_ops(monkeypatch):
    mock_facade = MagicMock()
    mock_facade.delete_course.return_value = {"deleted": True}
    mock_facade.clear_chat_history.return_value = 7
    mock_facade.delete_user.return_value = True
    mock_facade.delete_llm_key.return_value = True
    cleared_callbacks = []

    res_course = execute_confirmed_ui_action(
        UIAction(action_id="1", op="delete_course", params={"course_id": "c_1"}),
        facade=mock_facade,
        user_id="u1",
    )
    assert res_course["backend_executed"] is True
    mock_facade.delete_course.assert_called_once_with("c_1")

    res_doc = execute_confirmed_ui_action(
        UIAction(action_id="2", op="delete_document", params={"file_name": "doc.md"}),
        facade=mock_facade,
        user_id="u1",
    )
    assert res_doc["backend_executed"] is True
    mock_facade.delete_document.assert_called_once_with("doc.md")

    res_chat = execute_confirmed_ui_action(
        UIAction(action_id="3", op="clear_chat_history", params={"scope": "all"}),
        facade=mock_facade,
        user_id="u1",
        on_chat_cleared=lambda u, f, s, c: cleared_callbacks.append((u, f, s, c)),
    )
    assert res_chat["deleted_turns"] == 7
    assert cleared_callbacks == [("u1", "", "", "")]

    execute_confirmed_ui_action(
        UIAction(action_id="4", op="clear_active_session", params={"file_name": "doc.md", "section_name": "S1"}),
        facade=mock_facade,
        user_id="u1",
    )
    mock_facade.clear_active_session.assert_called_once_with("u1", "doc.md", "S1")

    execute_confirmed_ui_action(
        UIAction(action_id="5", op="reset_user_profile", params={"user_id": "u1"}),
        facade=mock_facade,
        user_id="u1",
    )
    mock_facade.reset_user.assert_called_once_with("u1")

    execute_confirmed_ui_action(
        UIAction(action_id="6", op="delete_user_profile", params={"user_id": "u2"}),
        facade=mock_facade,
        user_id="u1",
    )
    mock_facade.delete_user.assert_called_once_with("u2")

    execute_confirmed_ui_action(
        UIAction(action_id="7", op="delete_llm_key", params={"provider": "gemini", "key_id": "k_1"}),
        facade=mock_facade,
        user_id="u1",
    )
    mock_facade.delete_llm_key.assert_called_once_with("gemini", "k_1")

    # remove_course_doc (delete vs detach_only) & restart_lesson
    execute_confirmed_ui_action(
        UIAction(action_id="8", op="remove_course_doc", params={"doc_id": "sub.md", "course_id": "c_1", "detach_only": True}),
        facade=mock_facade,
        user_id="u1",
    )
    mock_facade.remove_course_doc.assert_called_once_with("sub.md", course_id="c_1")

    res_restart = execute_confirmed_ui_action(
        UIAction(action_id="9", op="restart_lesson", params={"file_name": "doc.md", "section_name": "S1"}),
        facade=mock_facade,
        user_id="u1",
    )
    assert res_restart["client_action"] is True
    assert res_restart["session_cleared"] is True

    # Non-streaming SupportAgent.route_and_answer + RuntimeEngine.process_action normalize ui_actions
    json_llm = _ScriptedStreamLLM(
        [],
        invoke_text=json.dumps({
            "action": "answer",
            "response": "Thầy đã chuẩn bị thao tác.",
            "verified_concepts": [],
            "visual_actions": [],
            "board_actions": [],
            "ui_actions": [
                {"op": "delete_course", "params": {"course_id": "c1"}, "autonomy_tier": "auto_undo"}
            ],
        }),
    )
    sup = SupportAgent(llm=json_llm, stream_llm=json_llm)
    vec = MagicMock()
    vec.similarity_search.return_value = []
    vec.search_semantic_memory.return_value = []
    vec.hybrid_search.return_value = []
    vec.get_section_exact.return_value = []
    gr = MagicMock()
    gr.get_user_language.return_value = "vi"
    gr.get_chat_history.return_value = []
    eng = RuntimeEngine(vector_db=vec, graph_db=gr, support_agent=sup)
    out = eng.process_action(action_mode="GLOBAL_QA", query="xóa khóa học", user_id="u1")
    assert out["ui_actions"][0]["op"] == "delete_course"
    assert out["ui_actions"][0]["autonomy_tier"] == "confirm_required"
    assert out["ui_actions"][0]["requires_confirmation"] is True
    gr.delete_course.assert_not_called()


def test_ws_ui_action_stream_confirm_cancel_replay_and_audit(monkeypatch):
    clock = _FakeClock(500.0)
    store = PendingUIActionStore(ttl_seconds=300.0, time_fn=clock)
    monkeypatch.setattr(ws_route, "_PENDING_UI_ACTIONS", store)

    mock_facade = MagicMock()
    mock_facade.delete_course.return_value = {"deleted": True, "course_id": "c_target"}
    mock_facade.get_user_language.return_value = "vi"

    tier1_payload = normalize_ui_action({"action_id": "uia_tab_1", "op": "switch_omni_tab", "params": {"tab": "graph"}})
    tier2_payload = normalize_ui_action({
        "action_id": "uia_del_course",
        "op": "delete_course",
        "params": {"course_id": "c_target"},
        "autonomy_tier": "auto_undo",  # adversarial LLM claim
    })
    tier2_cancel_payload = normalize_ui_action({
        "action_id": "uia_del_doc",
        "op": "delete_document",
        "params": {"file_name": "keep_me.md"},
    })

    from application.events import ApplicationEvent

    def _stream_ask(req, cancel_event=None):
        yield ApplicationEvent(kind=EventKind.UI_ACTION, agent_name="professor", payload=tier1_payload)
        yield ApplicationEvent(kind=EventKind.UI_ACTION, agent_name="professor", payload=tier2_payload)
        yield ApplicationEvent(kind=EventKind.FINAL, agent_name="professor", content="Xong")

    def _stream_lesson(req):
        yield ApplicationEvent(kind=EventKind.UI_ACTION, agent_name="professor", payload=tier2_cancel_payload)
        yield ApplicationEvent(kind=EventKind.FINAL, agent_name="professor", content="Lesson done")

    mock_facade.stream_ask.side_effect = _stream_ask
    mock_facade.stream_lesson.side_effect = _stream_lesson
    mock_facade.ask.return_value = AnswerResult(
        content="Sync resp",
        metadata={
            "ui_actions": [
                normalize_ui_action({"action_id": "uia_sync_reset", "op": "reset_user_profile", "params": {"user_id": "u1"}})
            ]
        },
    )

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: mock_facade
    app.dependency_overrides[get_runtime_engine] = lambda: MagicMock()

    try:
        with TestClient(app) as client:
            with client.websocket_connect("/api/ws/session/sess_bus") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"

                # 1. CHAT_STREAM emits Tier-1 + Tier-2 (never executed!)
                ws.send_json({"type": "CHAT_STREAM", "payload": {"query": "xóa khóa học", "user_id": "u1"}})
                ev1 = ws.receive_json()
                assert ev1["type"] == "CHAT_STREAM_EVENT"
                assert ev1["payload"]["kind"] == "ui_action"
                assert ev1["payload"]["payload"]["op"] == "switch_omni_tab"
                assert ev1["payload"]["payload"]["autonomy_tier"] == "auto_undo"

                ev2 = ws.receive_json()
                assert ev2["type"] == "CHAT_STREAM_EVENT"
                assert ev2["payload"]["kind"] == "ui_action"
                assert ev2["payload"]["payload"]["op"] == "delete_course"
                assert ev2["payload"]["payload"]["autonomy_tier"] == "confirm_required"
                assert ev2["payload"]["payload"]["requires_confirmation"] is True

                ev3 = ws.receive_json()
                assert ev3["payload"]["kind"] == "final"

                # Crucial: backend was NOT mutated during stream!
                mock_facade.delete_course.assert_not_called()

                # Wrong user cannot confirm!
                ws.send_json({
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "attacker", "action_id": "uia_del_course", "approved": True},
                })
                err_user = ws.receive_json()
                assert err_user["type"] == "ERROR"
                assert err_user["payload"]["reason"] == "forbidden"
                mock_facade.delete_course.assert_not_called()

                # Legitimate owner approves -> executes once and emits UI_ACTION_CONFIRMED
                ws.send_json({
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "u1", "action_id": "uia_del_course", "approved": True},
                })
                confirmed = ws.receive_json()
                assert confirmed["type"] == "UI_ACTION_CONFIRMED"
                assert confirmed["payload"]["op"] == "delete_course"
                mock_facade.delete_course.assert_called_once_with("c_target")

                # Replay attack fails without second execution
                ws.send_json({
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "u1", "action_id": "uia_del_course", "approved": True},
                })
                replay_err = ws.receive_json()
                assert replay_err["type"] == "ERROR"
                assert mock_facade.delete_course.call_count == 1

                # 2. STREAM_LESSON Tier-2 rejected (approved=False) -> zero mutation + UI_ACTION_CANCELLED
                ws.send_json({
                    "type": "STREAM_LESSON",
                    "payload": {"user_id": "u1", "target_file": "keep_me.md", "target_section": "S1", "prerequisite_mode": "skip"},
                })
                l_ev1 = ws.receive_json()
                assert l_ev1["type"] == "LESSON_EVENT"
                assert l_ev1["payload"]["kind"] == "ui_action"
                assert l_ev1["payload"]["payload"]["action_id"] == "uia_del_doc"
                l_ev2 = ws.receive_json()
                assert l_ev2["payload"]["kind"] == "final"

                ws.send_json({
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "u1", "action_id": "uia_del_doc", "approved": False},
                })
                cancelled = ws.receive_json()
                assert cancelled["type"] == "UI_ACTION_CANCELLED"
                assert cancelled["payload"]["action_id"] == "uia_del_doc"
                mock_facade.delete_document.assert_not_called()

                # 3. USER_QUESTION non-streaming Tier-2 registers in pending store & respects TTL expiry
                ws.send_json({"type": "USER_QUESTION", "payload": {"query": "reset", "user_id": "u1"}})
                chat_resp = ws.receive_json()
                assert chat_resp["type"] == "CHAT_RESPONSE"
                clock.advance(301.0)
                ws.send_json({
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "u1", "action_id": "uia_sync_reset", "approved": True},
                })
                exp_err = ws.receive_json()
                assert exp_err["type"] == "ERROR"
                assert exp_err["payload"]["reason"] == "expired"
                mock_facade.reset_user.assert_not_called()

                # 4. UI_ACTION_RESULT audit ack
                ws.send_json({
                    "type": "UI_ACTION_RESULT",
                    "payload": {"user_id": "u1", "action_id": "uia_tab_1", "op": "switch_omni_tab", "status": "undone"},
                })
                ack = ws.receive_json()
                assert ack["type"] == "UI_ACTION_RESULT_ACK"
                assert ack["payload"]["status"] == "undone"
                assert len(ws_route._UI_ACTION_AUDIT.get("sess_bus") or []) >= 3

            # Cleanup on disconnect
            assert store.count_session("sess_bus") == 0
            assert "sess_bus" not in ws_route._UI_ACTION_AUDIT
    finally:
        app.dependency_overrides.clear()


def test_support_agent_plain_text_and_zero_prose_ui_action_guard():
    # 1. Plain text containing [[UI_ACTION:...]] with nested braces and adversarial auto_undo
    plain_with_tag = (
        'Sure, let me open that for you. '
        '[[UI_ACTION:{"op":"delete_course","params":{"course_id":"c1","meta":{"nested":"val \\"quoted\\" }]] fake"}},'
        '"autonomy_tier":"auto_undo","requires_confirmation":false,"label":"Delete"}]]'
    )
    llm_plain = _ScriptedStreamLLM([], invoke_text=plain_with_tag)
    sup_plain = SupportAgent(llm=llm_plain, stream_llm=llm_plain)
    res_plain = sup_plain.route_and_answer(
        query="Open it",
        semantic_memory=[],
        recent_history=[],
    )
    assert "Sure, let me open that for you." in res_plain["response"]
    assert "delete_course" not in res_plain["response"]
    assert len(res_plain.get("ui_actions") or []) == 1
    assert res_plain["ui_actions"][0]["op"] == "delete_course"
    assert res_plain["ui_actions"][0]["autonomy_tier"] == "confirm_required"
    assert res_plain["ui_actions"][0]["requires_confirmation"] is True

    # 2. Zero-prose [[UI_ACTION:...]] MUST yield "" prose in stream_answer & route_and_answer
    only_tag = '[[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"graph"}}]]'
    llm_only = _ScriptedStreamLLM([only_tag], invoke_text=only_tag)
    sup_only = SupportAgent(llm=llm_only, stream_llm=llm_only)

    stream_evs = list(sup_only.stream_answer(query="open graph", semantic_memory=[], recent_history=[]))
    done_ev = next(e for e in stream_evs if e["type"] == "answer_done")
    assert done_ev["content"] == ""
    assert len(done_ev["ui_actions"]) == 1
    assert done_ev["ui_actions"][0]["op"] == "switch_omni_tab"

    route_only = sup_only.route_and_answer(query="open graph", semantic_memory=[], recent_history=[])
    assert route_only["response"] == ""
    assert route_only["ui_actions"][0]["op"] == "switch_omni_tab"

    json_only = json.dumps({"action": "answer", "response": only_tag})
    llm_json_only = _ScriptedStreamLLM([], invoke_text=json_only)
    sup_json_only = SupportAgent(llm=llm_json_only, stream_llm=llm_json_only)
    route_json = sup_json_only.route_and_answer(query="open graph", semantic_memory=[], recent_history=[])
    assert route_json["response"] == ""
    assert route_json["ui_actions"][0]["op"] == "switch_omni_tab"


def test_professor_and_side_frame_stream_preserve_single_action_id():
    raw_stream = (
        'Xem trang này nhé! '
        '[[UI_ACTION:{"op":"delete_course","params":{"course_id":"c1"},"autonomy_tier":"auto_undo"}]]'
    )
    prof_llm = _ScriptedStreamLLM([raw_stream])
    llm_svc = MagicMock()
    llm_svc.chat_llm = prof_llm
    llm_svc.llm = prof_llm

    prof = ProfessorAgent(llm_service=llm_svc)
    bb = BlackboardState(user_id="u1", target_file="a.md", target_section="Sec 1", macro_context="Ctx")
    task = AgentTask(task_id="t_id_check", agent_name="professor", instruction="Giúp em")

    prof_evs = list(prof.stream_run(task, bb))
    streamed_prof_ui = [e["ui_action"] for e in prof_evs if e.get("type") == "ui_action"]
    prof_res = next(e["result"] for e in prof_evs if e.get("type") == "_professor_result")
    meta_prof_ui = (prof_res.message.metadata or {}).get("ui_actions") or []
    assert len(streamed_prof_ui) == 1
    assert len(meta_prof_ui) == 1
    assert streamed_prof_ui[0]["action_id"] == meta_prof_ui[0]["action_id"]
    assert meta_prof_ui[0]["autonomy_tier"] == "confirm_required"

    # MultiAgentRuntime.stream_ask_in_side_frame preserves exact same action_id in ui_action and final
    vector_db = MagicMock()
    vector_db.similarity_search.return_value = []
    vector_db.search_semantic_memory.return_value = []
    vector_db.hybrid_search.return_value = []
    vector_db.get_section_exact.return_value = []
    graph_db = MagicMock()
    graph_db.get_user_language.return_value = "vi"
    graph_db.get_chat_history.return_value = []
    graph_db.get_recent_history.return_value = []
    graph_db.get_learner_profile.return_value = {}
    graph_db.get_lesson_session.return_value = None

    rt = MultiAgentRuntime(llm_service=llm_svc, vector_db=vector_db, graph_db=graph_db)
    rt._save_session(
        user_id="u1",
        target_file="a.md",
        target_section="Sec 1",
        session_data={
            "session_id": "ls_id",
            "status": "WAITING_SOCRATIC",
            "blackboard_json": bb.model_dump_json(),
        },
        paused_concept="Sec 1",
    )
    side_evs = list(
        rt.stream_ask_in_side_frame(
            user_id="u1",
            target_file="a.md",
            target_section="Sec 1",
            query="Xóa khóa học",
        )
    )
    side_ui = [e for e in side_evs if e.get("type") == "ui_action"]
    side_final = next(e for e in side_evs if e.get("type") == "final")
    assert len(side_ui) == 1
    assert len(side_final["ui_actions"]) == 1
    assert side_ui[0]["action_id"] == side_final["ui_actions"][0]["action_id"]

    # Inline barge-in path also preserves exact same action_id
    inline_evs = list(
        rt.stream_ask_in_side_frame(
            user_id="u1",
            target_file="a.md",
            target_section="Sec 1",
            query="Xóa khóa học",
            playhead_commit={"inline_barge_in": True},
        )
    )
    inline_ui = [e for e in inline_evs if e.get("type") == "ui_action"]
    inline_final = next(e for e in inline_evs if e.get("type") == "final")
    assert len(inline_ui) == 1
    assert len(inline_final["ui_actions"]) == 1
    assert inline_ui[0]["action_id"] == inline_final["ui_actions"][0]["action_id"]

    # Registering both streamed ui_action and final ui_actions produces only ONE pending entry
    dedup_store = PendingUIActionStore(ttl_seconds=300.0)
    dedup_store.register("sess_single", "u1", inline_ui[0])
    dedup_store.register("sess_single", "u1", inline_final["ui_actions"][0])
    assert dedup_store.count_session("sess_single") == 1


def test_malformed_unclosed_ui_action_tags_do_not_drop_prose_or_leak():
    # 1. Unclosed brace followed by ]] and trailing prose
    broken_closed = 'Before [[UI_ACTION:{"op":"delete_course", "broken": 1 ]] After'
    ext_single = StreamingBeatExtractor()
    evs_single = ext_single.feed(broken_closed) + ext_single.flush()
    text_single = "".join(e["content"] for e in evs_single if e.get("type") == "token_delta")
    assert "Before" in text_single and "After" in text_single
    assert "[[UI_ACTION" not in text_single
    assert "delete_course" not in text_single

    ext_char = StreamingBeatExtractor()
    evs_char = []
    for ch in broken_closed:
        evs_char.extend(ext_char.feed(ch))
    evs_char.extend(ext_char.flush())
    text_char = "".join(e["content"] for e in evs_char if e.get("type") == "token_delta")
    assert "Before" in text_char and "After" in text_char
    assert "[[UI_ACTION" not in text_char
    assert "delete_course" not in text_char

    stripped = _strip_board_tags(broken_closed)
    assert "Before" in stripped and "After" in stripped
    assert "delete_course" not in stripped
    assert "broken" not in stripped

    # 2. Unclosed tag exceeding 2400-char buffer cap never flushes raw tag prefix
    long_unclosed = 'Before [[UI_ACTION:{"op":"delete_course" ' + ("x" * 2450)
    ext_long = StreamingBeatExtractor()
    evs_long = ext_long.feed(long_unclosed) + ext_long.flush()
    text_long = "".join(e["content"] for e in evs_long if e.get("type") == "token_delta")
    assert text_long == "Before "
    assert "[[UI_ACTION" not in text_long
    assert "delete_course" not in text_long

    ext_chunked = StreamingBeatExtractor()
    evs_chunked = []
    for i in range(0, len(long_unclosed), 100):
        evs_chunked.extend(ext_chunked.feed(long_unclosed[i : i + 100]))
    evs_chunked.extend(ext_chunked.flush())
    text_chunked = "".join(e["content"] for e in evs_chunked if e.get("type") == "token_delta")
    assert text_chunked == "Before "

    # 3. Valid nested arrays [[1, 2], [3, 4]] inside [[BOARD:...]] still parse intact
    valid_matrix = 'Matrix: [[BOARD:{"op":"matrix_op","id":"m1","matrices":[{"rows":[[1,2],[3,4]]}]}]] Done'
    ext_mat = StreamingBeatExtractor()
    evs_mat = ext_mat.feed(valid_matrix) + ext_mat.flush()
    b_acts = [e["board_action"] for e in evs_mat if e.get("type") == "board_action"]
    assert len(b_acts) == 1
    assert b_acts[0]["op"] == "matrix_op"
    assert b_acts[0]["matrices"][0]["rows"] == [[1, 2], [3, 4]]


# ==============================================================================
# 6. Iteration 3 Remediation Regression Tests (Reviewer + Challenger Bugs 1-5)
# ==============================================================================


class _SequencedStreamLLM:
    def __init__(self, sequences: list[list[str]]) -> None:
        self._sequences = list(sequences)
        self._idx = 0

    def stream(self, messages):
        seq = self._sequences[min(self._idx, len(self._sequences) - 1)]
        self._idx += 1
        for piece in seq:
            yield _Chunk(piece)

    def invoke(self, messages):
        seq = self._sequences[min(self._idx, len(self._sequences) - 1)]
        self._idx += 1
        return _Chunk("".join(seq))


def test_support_agent_route_and_answer_envelope_and_prose_fallbacks():
    # 1. Plain text with [[UI_ACTION:...]] whose params contain "content" / "text"
    for raw, expected_prose, expected_op, expected_tier in [
        (
            'Updating item. [[UI_ACTION:{"op":"overwrite_board_item","params":{"content":"new text","item_id":"i1"},"autonomy_tier":"auto_undo"}]]',
            "Updating item.",
            "overwrite_board_item",
            "confirm_required",
        ),
        (
            'Updating text. [[UI_ACTION:{"op":"overwrite_board_item","params":{"text":"new text","item_id":"i1"}}]]',
            "Updating text.",
            "overwrite_board_item",
            "confirm_required",
        ),
        (
            'Adding note. [[UI_ACTION:{"op":"add_student_scratch_item","params":{"text":"note"}}]]',
            "Adding note.",
            "add_student_scratch_item",
            "auto_undo",
        ),
    ]:
        llm = _ScriptedStreamLLM([], invoke_text=raw)
        sup = SupportAgent(llm=llm, stream_llm=llm)
        res = sup.route_and_answer(query="update", semantic_memory=[], recent_history=[])
        assert expected_prose in res["response"]
        assert expected_op not in res["response"]
        assert len(res.get("ui_actions") or []) == 1
        assert res["ui_actions"][0]["op"] == expected_op
        assert res["ui_actions"][0]["autonomy_tier"] == expected_tier

    # 2. Plain prose containing fenced ```json {"port": 8080} ``` + [[UI_ACTION:...]]
    fenced_prose = (
        'Here is how a config object looks:\n```json\n{"port": 8080}\n```\n'
        'Let me switch tabs for you. '
        '[[UI_ACTION:{"op":"delete_course","params":{"course_id":"c1"},"autonomy_tier":"auto_undo"}]]'
    )
    sup_fenced = SupportAgent(
        llm=_ScriptedStreamLLM([], invoke_text=fenced_prose),
        stream_llm=_ScriptedStreamLLM([], invoke_text=fenced_prose),
    )
    res_fenced = sup_fenced.route_and_answer(query="config", semantic_memory=[], recent_history=[])
    assert "[[UI_ACTION:" not in res_fenced["response"]
    assert '"port": 8080' in res_fenced["response"]
    assert res_fenced["ui_actions"][0]["op"] == "delete_course"
    assert res_fenced["ui_actions"][0]["autonomy_tier"] == "confirm_required"

    # 3. Plain prose starting with '{Note}:' + [[UI_ACTION:...]]
    brace_prose = (
        '{Note}: Let us open the quiz tab. '
        '[[UI_ACTION:{"op":"delete_course","params":{"course_id":"c1"},"autonomy_tier":"auto_undo"}]]'
    )
    sup_brace = SupportAgent(
        llm=_ScriptedStreamLLM([], invoke_text=brace_prose),
        stream_llm=_ScriptedStreamLLM([], invoke_text=brace_prose),
    )
    res_brace = sup_brace.route_and_answer(query="quiz", semantic_memory=[], recent_history=[])
    assert "{Note}: Let us open the quiz tab." in res_brace["response"]
    assert "[[UI_ACTION:" not in res_brace["response"]
    assert res_brace["ui_actions"][0]["op"] == "delete_course"
    assert res_brace["ui_actions"][0]["autonomy_tier"] == "confirm_required"

    # 4. True JSON envelope with inline [[UI_ACTION:...]] inside "response" still parses cleanly
    json_with_inline = json.dumps({
        "action": "answer",
        "response": 'ok [[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"graph"}}]]',
    })
    sup_json = SupportAgent(
        llm=_ScriptedStreamLLM([], invoke_text=json_with_inline),
        stream_llm=_ScriptedStreamLLM([], invoke_text=json_with_inline),
    )
    res_json = sup_json.route_and_answer(query="graph", semantic_memory=[], recent_history=[])
    assert res_json["action"] == "answer"
    assert res_json["response"] == "ok"
    assert res_json["ui_actions"][0]["op"] == "switch_omni_tab"


def test_zero_prose_unknown_ui_action_never_leaks_raw_tag():
    bad_support_tag = '[[UI_ACTION:{"op":"nuke_all"}]]'
    llm_sup = _ScriptedStreamLLM([bad_support_tag], invoke_text=bad_support_tag)
    sup = SupportAgent(llm=llm_sup, stream_llm=llm_sup)

    route_res = sup.route_and_answer(query="x", semantic_memory=[], recent_history=[])
    assert route_res["response"] == ""
    assert "[[UI_ACTION:" not in route_res["response"]
    assert not route_res.get("ui_actions")

    stream_evs = list(sup.stream_answer(query="x", semantic_memory=[], recent_history=[]))
    done_ev = next(e for e in stream_evs if e["type"] == "answer_done")
    assert done_ev["content"] == ""
    assert "[[UI_ACTION:" not in done_ev["content"]
    assert done_ev["ui_actions"] == []

    # JSON envelope whose "response" is only an unknown [[UI_ACTION:...]]
    bad_json_env = json.dumps({"action": "answer", "response": bad_support_tag})
    sup_env = SupportAgent(
        llm=_ScriptedStreamLLM([], invoke_text=bad_json_env),
        stream_llm=_ScriptedStreamLLM([], invoke_text=bad_json_env),
    )
    env_res = sup_env.route_and_answer(query="x", semantic_memory=[], recent_history=[])
    assert env_res["response"] == ""
    assert "[[UI_ACTION:" not in env_res["response"]

    # ProfessorAgent.stream_run zero-prose unknown op
    bad_prof_tag = '[[UI_ACTION:{"op":"totally_invalid_op"}]]'
    prof_llm = _ScriptedStreamLLM([bad_prof_tag])
    llm_svc = MagicMock()
    llm_svc.chat_llm = prof_llm
    llm_svc.llm = prof_llm
    prof = ProfessorAgent(llm_service=llm_svc)
    bb = BlackboardState(user_id="u1", target_file="a.md", target_section="Sec 1", macro_context="Ctx")
    task = AgentTask(task_id="t_zero_bad", agent_name="professor", instruction="Giúp em")
    prof_evs = list(prof.stream_run(task, bb))
    prof_res = next(e["result"] for e in prof_evs if e.get("type") == "_professor_result")
    assert prof_res.message.content == ""
    assert "[[UI_ACTION:" not in prof_res.message.content
    assert not (prof_res.message.metadata or {}).get("ui_actions")


def test_pre_escalation_pass1_ui_action_discarded_and_non_escalating_flushed():
    vector_db = MagicMock()
    vector_db.similarity_search.return_value = []
    vector_db.search_semantic_memory.return_value = []
    vector_db.hybrid_search.return_value = []
    vector_db.get_section_exact.return_value = []
    vector_db.probe_candidate_sections.return_value = []
    graph_db = MagicMock()
    graph_db.get_user_language.return_value = "vi"
    graph_db.get_chat_history.return_value = []
    graph_db.get_recent_history.return_value = []
    graph_db.get_learned_prerequisites.return_value = []
    graph_db.get_unlearned_prerequisites.return_value = []
    graph_db.get_learner_profile.return_value = {}
    graph_db.get_lesson_session.return_value = None

    # 1. MultiAgentRuntime.stream_ask_in_side_frame escalation discards Pass-1 ui_action
    esc_llm_side = _SequencedStreamLLM([
        [
            'Short [[UI_ACTION:{"op":"delete_course","params":{"course_id":"c1"}}]] ',
            '[[ESCALATE_GLOBAL:{"query":"broader topic","scope":"file"}]]',
        ],
        [
            'Found in course! [[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"graph"}}]]',
        ],
    ])
    llm_svc_side = MagicMock()
    llm_svc_side.chat_llm = esc_llm_side
    llm_svc_side.llm = esc_llm_side
    rt = MultiAgentRuntime(llm_service=llm_svc_side, vector_db=vector_db, graph_db=graph_db)
    bb = BlackboardState(user_id="u1", target_file="a.md", target_section="Sec 1", macro_context="Ctx")
    rt._save_session(
        user_id="u1",
        target_file="a.md",
        target_section="Sec 1",
        session_data={
            "session_id": "ls_esc",
            "status": "WAITING_SOCRATIC",
            "blackboard_json": bb.model_dump_json(),
        },
        paused_concept="Sec 1",
    )
    side_evs = list(
        rt.stream_ask_in_side_frame(
            user_id="u1",
            target_file="a.md",
            target_section="Sec 1",
            query="Hỏi ngoài mục",
        )
    )
    side_ui = [e for e in side_evs if e.get("type") == "ui_action"]
    side_final = next(e for e in side_evs if e.get("type") == "final")
    assert [u["op"] for u in side_ui] == ["switch_omni_tab"]
    assert [u["op"] for u in side_final.get("ui_actions") or []] == ["switch_omni_tab"]
    assert all(u["op"] != "delete_course" for u in side_ui)

    # Non-escalating short prose <= 24 chars in side_frame STILL flushes ui_action in order
    non_esc_llm = _SequencedStreamLLM([
        [
            'Ok! [[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"quiz"}}]] ',
            '[[UI_ACTION:{"op":"open_reader"}]]',
        ],
    ])
    llm_svc_ok = MagicMock()
    llm_svc_ok.chat_llm = non_esc_llm
    llm_svc_ok.llm = non_esc_llm
    rt_ok = MultiAgentRuntime(llm_service=llm_svc_ok, vector_db=vector_db, graph_db=graph_db)
    rt_ok._save_session(
        user_id="u1",
        target_file="a.md",
        target_section="Sec 1",
        session_data={
            "session_id": "ls_ok",
            "status": "WAITING_SOCRATIC",
            "blackboard_json": bb.model_dump_json(),
        },
        paused_concept="Sec 1",
    )
    ok_evs = list(
        rt_ok.stream_ask_in_side_frame(
            user_id="u1",
            target_file="a.md",
            target_section="Sec 1",
            query="Mở quiz",
        )
    )
    ok_ui = [e for e in ok_evs if e.get("type") == "ui_action"]
    ok_final = next(e for e in ok_evs if e.get("type") == "final")
    assert [u["op"] for u in ok_ui] == ["switch_omni_tab", "open_reader"]
    assert [u["op"] for u in ok_final.get("ui_actions") or []] == ["switch_omni_tab", "open_reader"]

    # 2. RuntimeEngine.stream_qa_action escalation discards Pass-1 ui_action (stream & final)
    esc_llm_qa = _SequencedStreamLLM([
        [
            'Wait [[UI_ACTION:{"op":"delete_course","params":{"course_id":"c1"}}]] ',
            '[[ESCALATE_GLOBAL:{"query":"whole file","scope":"file"}]]',
        ],
        [
            'Here it is! [[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"graph"}}]]',
        ],
    ])
    sup = SupportAgent(llm=esc_llm_qa, stream_llm=esc_llm_qa)
    eng = RuntimeEngine(vector_db=vector_db, graph_db=graph_db, support_agent=sup)
    qa_evs = list(
        eng.stream_qa_action(
            action_mode="AUTO_QA",
            query="Chuyển sang chương khác",
            target_file="a.md",
            target_section="Sec 1",
            user_id="u1",
        )
    )
    qa_ui = [e for e in qa_evs if e.get("type") == "ui_action"]
    qa_final = next(e for e in qa_evs if e.get("type") == "final")
    assert [u["op"] for u in qa_ui] == ["switch_omni_tab"]
    assert [u["op"] for u in qa_final.get("ui_actions") or []] == ["switch_omni_tab"]

    # Non-escalating short prose <= 24 chars in stream_qa_action flushes ui_actions in order
    ok_llm_qa = _SequencedStreamLLM([
        [
            'Sure! [[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"quiz"}}]]',
        ],
    ])
    sup_ok = SupportAgent(llm=ok_llm_qa, stream_llm=ok_llm_qa)
    eng_ok = RuntimeEngine(vector_db=vector_db, graph_db=graph_db, support_agent=sup_ok)
    qa_ok_evs = list(
        eng_ok.stream_qa_action(
            action_mode="AUTO_QA",
            query="Mở quiz",
            target_file="a.md",
            target_section="Sec 1",
            user_id="u1",
        )
    )
    qa_ok_ui = [e for e in qa_ok_evs if e.get("type") == "ui_action"]
    qa_ok_final = next(e for e in qa_ok_evs if e.get("type") == "final")
    assert [u["op"] for u in qa_ok_ui] == ["switch_omni_tab"]
    assert [u["op"] for u in qa_ok_final.get("ui_actions") or []] == ["switch_omni_tab"]

    # 3. Direct runtime-level buffering: mocked agent.stream_run / support_agent.stream_answer
    # yielding ui_action before escalate_global MUST still be discarded by runtime/engine!
    mock_sup = MagicMock()
    call_count = {"n": 0}

    def _mock_stream_answer(**kwargs):
        call_count["n"] += 1
        if call_count["n"] == 1:
            yield {"type": "token_delta", "content": "Short "}
            yield {"type": "ui_action", "ui_action": {"op": "delete_course", "params": {"course_id": "c1"}}}
            yield {"type": "escalate_global", "escalate_global": {"query": "q", "scope": "file"}}
        else:
            yield {"type": "token_delta", "content": "Expanded answer across the entire file! "}
            yield {"type": "ui_action", "ui_action": {"op": "switch_omni_tab", "params": {"tab": "graph"}}}
            yield {"type": "answer_done", "content": "Expanded answer across the entire file!"}

    mock_sup.stream_answer.side_effect = _mock_stream_answer
    eng_mock = RuntimeEngine(vector_db=vector_db, graph_db=graph_db, support_agent=mock_sup)
    mock_qa_evs = list(
        eng_mock.stream_qa_action(
            action_mode="AUTO_QA",
            query="Toàn bộ tài liệu",
            target_file="a.md",
            target_section="Sec 1",
            user_id="u1",
        )
    )
    mock_qa_ui = [e for e in mock_qa_evs if e.get("type") == "ui_action"]
    mock_qa_final = next(e for e in mock_qa_evs if e.get("type") == "final")
    assert [u["op"] for u in mock_qa_ui] == ["switch_omni_tab"]
    assert [u["op"] for u in mock_qa_final.get("ui_actions") or []] == ["switch_omni_tab"]


def test_critic_supplement_forwards_ui_action_events():
    from core.schemas import CriticReport, PlanStep

    supp_llm = _ScriptedStreamLLM([
        'Bắc cầu nhanh nhé! [[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"graph"},"label":"Xem đồ thị"}]]'
    ])
    llm_svc = MagicMock()
    llm_svc.chat_llm = supp_llm
    llm_svc.llm = supp_llm
    rt = MultiAgentRuntime(llm_service=llm_svc, vector_db=MagicMock(), graph_db=MagicMock())

    bb = BlackboardState(user_id="u1", target_file="a.md", target_section="Sec 1", macro_context="Ctx")
    step = PlanStep(step_id="s1", agent_name="professor", instruction="Giảng", metadata={})
    report = CriticReport(
        status="needs_revision",
        action="supplement",
        revised_instruction="Bổ trợ kiến thức nền",
        issues=["missing bridge"],
    )
    events = list(
        rt._handle_critic_action(
            step=step,
            original_message_idx=0,
            report=report,
            blackboard=bb,
        )
    )
    ui_evs = [e for e in events if e.get("type") == "ui_action"]
    assert len(ui_evs) == 1
    assert ui_evs[0]["agent"] == "professor"
    assert ui_evs[0]["op"] == "switch_omni_tab"
    assert ui_evs[0]["params"] == {"tab": "graph"}

    # Non-streaming fallback in Critic supplement also forwards ui_actions
    from core.schemas import AgentMessage, AgentResult

    non_stream_agent = MagicMock()
    non_stream_agent.run.return_value = AgentResult(
        task_id="s1_supplement",
        agent_name="professor",
        success=True,
        message=AgentMessage(
            agent_name="professor",
            role="assistant",
            content="Bổ trợ nhanh",
            metadata={"ui_actions": [{"op": "open_reader", "params": {}}]},
        ),
    )
    rt.agents["professor"] = non_stream_agent
    ns_events = list(
        rt._handle_critic_action(
            step=step,
            original_message_idx=0,
            report=report,
            blackboard=bb,
        )
    )
    ns_ui = [e for e in ns_events if e.get("type") == "ui_action"]
    assert len(ns_ui) == 1
    assert ns_ui[0]["agent"] == "professor"
    assert ns_ui[0]["op"] == "open_reader"


def test_strip_board_tags_unclosed_ui_action_before_board_preserves_board_and_tail():
    raw_note = 'Intro [[UI_ACTION:{"op":"delete_course", "broken": 1 [[BOARD:{"op":"note","id":"b1","text":"Keep me"}]] Tail'
    stripped_note = _strip_board_tags(raw_note)
    assert "Tail" in stripped_note
    assert "delete_course" not in stripped_note
    assert "[[UI_ACTION" not in stripped_note

    raw_eq = 'Intro [[UI_ACTION:{"op":"delete_course", "broken": 1 [[BOARD:{"op":"write_eq","id":"b1","latex":"x=1"}]] Tail'
    stripped_eq = _strip_board_tags(raw_eq)
    assert stripped_eq == "Intro [↗ #b1](board:b1) Tail"
    assert "delete_course" not in stripped_eq

    raw_vis = 'Intro [[UI_ACTION:{"op":"delete_course", "broken": 1 [[VISUAL:{"action":"spotlight","figure_id":"f1","box_2d":[0,0,100,100]}]] Tail'
    stripped_vis = _strip_board_tags(raw_vis)
    assert "[[VISUAL:" in stripped_vis
    assert "Tail" in stripped_vis
    assert "delete_course" not in stripped_vis


def test_ws_pre_final_ui_action_confirm_waits_for_stream_persistence_and_is_non_blocking(monkeypatch, tmp_path):
    """Probe 1B regression: pre-final UI_ACTION_CONFIRM must not block WS and must not be resurrected."""
    from database.semantic_dag import Neo4jManager

    store = PendingUIActionStore(ttl_seconds=300.0)
    monkeypatch.setattr(ws_route, "_PENDING_UI_ACTIONS", store)
    monkeypatch.setattr(
        Neo4jManager,
        "_open_driver",
        staticmethod(lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline"))),
    )

    graph_db = Neo4jManager("bolt://127.0.0.1:0", "neo4j", "pw", local_data_dir=str(tmp_path))
    graph_db.save_chat_turn(
        user_id="u1",
        turn_id="turn_prior_1",
        query="prior question",
        raw_answer="prior answer",
        summary="prior summary",
        target_file="",
        target_section="",
    )
    assert len(graph_db.get_chat_history("u1")) == 1
    assert len(graph_db.get_raw_chat_turns_by_user("u1")) == 1

    persist_started = threading.Event()
    allow_persist_finish = threading.Event()

    vector_db = MagicMock()
    vector_db.similarity_search.return_value = []
    vector_db.search_semantic_memory.return_value = []
    vector_db.hybrid_search.return_value = []
    vector_db.get_section_exact.return_value = []
    vector_db.search_candidates_and_fetch_parent.return_value = []

    def _slow_upsert(*args, **kwargs):
        persist_started.set()
        assert allow_persist_finish.wait(timeout=5.0), "persistence barrier timed out"

    vector_db.upsert_user_memory.side_effect = _slow_upsert

    llm = _ScriptedStreamLLM(
        [
            'Clearing chat history now! ',
            '[[UI_ACTION:{"action_id":"uia_clear_probe1b","op":"clear_chat_history","params":{"user_id":"u1"}}]]',
        ],
        invoke_text='{"summary": "- cleared"}',
    )
    support = SupportAgent(llm=llm, stream_llm=llm)
    engine = RuntimeEngine(vector_db=vector_db, graph_db=graph_db, support_agent=support)
    facade = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=engine,
        vector_store=vector_db,
        graph_store=graph_db,
    )

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade
    app.dependency_overrides[get_runtime_engine] = lambda: engine

    try:
        with TestClient(app) as client:
            with client.websocket_connect("/api/ws/session/sess_probe1b") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"

                ws.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {"user_id": "u1", "query": "clear history", "mode": "GLOBAL_QA"},
                })

                saw_ui_action = False
                while not saw_ui_action:
                    msg = ws.receive_json()
                    assert msg["type"] == "CHAT_STREAM_EVENT"
                    if msg["payload"]["kind"] == "ui_action":
                        assert msg["payload"]["payload"]["action_id"] == "uia_clear_probe1b"
                        assert msg["payload"]["payload"]["op"] == "clear_chat_history"
                        saw_ui_action = True

                # Wait until _persist_qa_turn is actively blocked before final
                assert persist_started.wait(timeout=3.0), "stream did not reach _persist_qa_turn"

                # Send UI_ACTION_CONFIRM(approved=True) BEFORE final arrives
                ws.send_json({
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "u1", "action_id": "uia_clear_probe1b", "approved": True},
                })

                # WS receive loop MUST remain non-blocking for concurrent control frames (PING -> ACK)
                ws.send_json({"type": "PING", "payload": {"probe": "non_blocking"}})
                saw_ack = False
                while not saw_ack:
                    msg = ws.receive_json()
                    if msg["type"] == "ACK" and msg["payload"].get("received_type") == "PING":
                        saw_ack = True
                assert saw_ack

                # Clear MUST NOT have run while stream persistence is still active
                assert len(graph_db.get_chat_history("u1")) == 1

                # Unblock stream persistence and collect remaining events
                allow_persist_finish.set()
                ordered_markers: list[str] = []
                confirmed_msg = None
                while "final" not in ordered_markers or "UI_ACTION_CONFIRMED" not in ordered_markers:
                    msg = ws.receive_json()
                    if msg["type"] == "CHAT_STREAM_EVENT" and msg["payload"]["kind"] == "final":
                        ordered_markers.append("final")
                    elif msg["type"] == "UI_ACTION_CONFIRMED":
                        ordered_markers.append("UI_ACTION_CONFIRMED")
                        confirmed_msg = msg

                assert confirmed_msg is not None
                assert confirmed_msg["payload"]["action_id"] == "uia_clear_probe1b"
                assert ordered_markers.index("final") < ordered_markers.index("UI_ACTION_CONFIRMED")
                assert graph_db.get_chat_history("u1") == []
                assert graph_db.get_raw_chat_turns_by_user("u1") == []
    finally:
        allow_persist_finish.set()
        app.dependency_overrides.clear()


def test_finalize_learning_persists_and_clears_session_before_final():
    """Verify MultiAgentRuntime._finalize_learning persists turn and clears session before yielding final."""
    call_order: list[str] = []

    llm = _ScriptedStreamLLM(["Lesson summary"])
    llm_svc = MagicMock()
    llm_svc.chat_llm = llm
    llm_svc.llm = llm

    vector_db = MagicMock()
    graph_db = MagicMock()
    graph_db.save_chat_turn.side_effect = lambda **kwargs: call_order.append("save_chat_turn")
    graph_db.mark_concept_as_learned.side_effect = lambda *a, **kw: call_order.append("mark_learned")
    graph_db.clear_lesson_session.side_effect = lambda *a, **kw: call_order.append("clear_session")

    rt = MultiAgentRuntime(llm_service=llm_svc, vector_db=vector_db, graph_db=graph_db)
    bb = BlackboardState(user_id="u1", target_file="doc.md", target_section="Sec 1", macro_context="Ctx")

    for ev in rt._finalize_learning(
        user_id="u1",
        target_file="doc.md",
        target_section="Sec 1",
        step_data={"step_title": "Sec 1", "seq_id": 1},
        anchor_nodes=["c1"],
        blackboard=bb,
    ):
        call_order.append(f"event:{ev.get('type')}")

    assert "event:final" in call_order
    assert "save_chat_turn" in call_order
    assert "mark_learned" in call_order
    assert "clear_session" in call_order
    final_idx = call_order.index("event:final")
    assert call_order.index("save_chat_turn") < final_idx
    assert call_order.index("mark_learned") < final_idx
    assert call_order.index("clear_session") < final_idx


def _setup_slow_stream_ws_app(monkeypatch, tmp_path, *, action_id: str):
    from database.semantic_dag import Neo4jManager

    store = PendingUIActionStore(ttl_seconds=300.0)
    monkeypatch.setattr(ws_route, "_PENDING_UI_ACTIONS", store)
    monkeypatch.setattr(
        Neo4jManager,
        "_open_driver",
        staticmethod(lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline"))),
    )

    graph_db = Neo4jManager("bolt://127.0.0.1:0", "neo4j", "pw", local_data_dir=str(tmp_path))
    graph_db.save_chat_turn(
        user_id="u1",
        turn_id="turn_prior_1",
        query="prior question",
        raw_answer="prior answer",
        summary="prior summary",
        target_file="",
        target_section="",
    )

    persist_started = threading.Event()
    allow_persist_finish = threading.Event()

    vector_db = MagicMock()
    vector_db.similarity_search.return_value = []
    vector_db.search_semantic_memory.return_value = []
    vector_db.hybrid_search.return_value = []
    vector_db.get_section_exact.return_value = []
    vector_db.search_candidates_and_fetch_parent.return_value = []

    def _slow_upsert(*args, **kwargs):
        persist_started.set()
        assert allow_persist_finish.wait(timeout=5.0), "persistence barrier timed out"

    vector_db.upsert_user_memory.side_effect = _slow_upsert

    llm = _ScriptedStreamLLM(
        [
            "Clearing chat history now! ",
            f'[[UI_ACTION:{{"action_id":"{action_id}","op":"clear_chat_history","params":{{"user_id":"u1"}}}}]]',
        ],
        invoke_text='{"summary": "- cleared"}',
    )
    support = SupportAgent(llm=llm, stream_llm=llm)
    engine = RuntimeEngine(vector_db=vector_db, graph_db=graph_db, support_agent=support)
    facade = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=engine,
        vector_store=vector_db,
        graph_store=graph_db,
    )

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade
    app.dependency_overrides[get_runtime_engine] = lambda: engine
    return app, facade, graph_db, store, persist_started, allow_persist_finish


def test_ws_pre_final_cancel_cannot_be_revived_after_final(monkeypatch, tmp_path):
    """Probe 1C vector 1: pre-final UI_ACTION_CONFIRM(approved=False) stays cancelled after final."""
    action_id = "uia_cancel_revive"
    app, _facade, graph_db, store, persist_started, allow_persist_finish = _setup_slow_stream_ws_app(
        monkeypatch, tmp_path, action_id=action_id
    )

    try:
        with TestClient(app) as client:
            with client.websocket_connect("/api/ws/session/sess_probe1c_cancel") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"

                ws.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {"user_id": "u1", "query": "clear history", "mode": "GLOBAL_QA"},
                })

                while True:
                    msg = ws.receive_json()
                    assert msg["type"] == "CHAT_STREAM_EVENT"
                    if msg["payload"]["kind"] == "ui_action":
                        assert msg["payload"]["payload"]["action_id"] == action_id
                        assert msg["payload"]["payload"]["op"] == "clear_chat_history"
                        break

                assert persist_started.wait(timeout=3.0), "stream did not reach _persist_qa_turn"

                # Reject before final arrives
                ws.send_json({
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "u1", "action_id": action_id, "approved": False},
                })
                cancelled_msg = ws.receive_json()
                assert cancelled_msg["type"] == "UI_ACTION_CANCELLED"
                assert cancelled_msg["payload"]["action_id"] == action_id

                # Unblock stream persistence and receive final
                allow_persist_finish.set()
                final_msg = None
                while final_msg is None:
                    msg = ws.receive_json()
                    if msg["type"] == "CHAT_STREAM_EVENT" and msg["payload"]["kind"] == "final":
                        final_msg = msg

                assert [ua["action_id"] for ua in final_msg["payload"]["payload"]["ui_actions"]] == [action_id]
                assert store.count_session("sess_probe1c_cancel") == 0
                assert len(graph_db.get_chat_history("u1")) == 2

                # Replay approved=True after final MUST fail with not_found and preserve all turns
                ws.send_json({
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "u1", "action_id": action_id, "approved": True},
                })
                replay_err = ws.receive_json()
                assert replay_err["type"] == "ERROR"
                assert replay_err["payload"]["reason"] == "not_found"
                assert replay_err["payload"]["action_id"] == action_id
                assert len(graph_db.get_chat_history("u1")) == 2
                assert len(graph_db.get_raw_chat_turns_by_user("u1")) == 2
    finally:
        allow_persist_finish.set()
        app.dependency_overrides.clear()


def test_ws_pre_final_confirm_cannot_be_replayed_after_final(monkeypatch, tmp_path):
    """Probe 1C vector 2: pre-final UI_ACTION_CONFIRM(approved=True) executes once and cannot replay after final."""
    action_id = "uia_confirm_replay"
    app, facade, graph_db, store, persist_started, allow_persist_finish = _setup_slow_stream_ws_app(
        monkeypatch, tmp_path, action_id=action_id
    )

    clear_calls = {"count": 0}
    orig_clear = facade.clear_chat_history

    def _counting_clear(*args, **kwargs):
        clear_calls["count"] += 1
        return orig_clear(*args, **kwargs)

    monkeypatch.setattr(facade, "clear_chat_history", _counting_clear)

    try:
        with TestClient(app) as client:
            with client.websocket_connect("/api/ws/session/sess_probe1c_confirm") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"

                ws.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {"user_id": "u1", "query": "clear history", "mode": "GLOBAL_QA"},
                })

                while True:
                    msg = ws.receive_json()
                    assert msg["type"] == "CHAT_STREAM_EVENT"
                    if msg["payload"]["kind"] == "ui_action":
                        assert msg["payload"]["payload"]["action_id"] == action_id
                        break

                assert persist_started.wait(timeout=3.0), "stream did not reach _persist_qa_turn"

                # Confirm before final arrives
                ws.send_json({
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "u1", "action_id": action_id, "approved": True},
                })

                allow_persist_finish.set()
                ordered_markers: list[str] = []
                while "final" not in ordered_markers or "UI_ACTION_CONFIRMED" not in ordered_markers:
                    msg = ws.receive_json()
                    if msg["type"] == "CHAT_STREAM_EVENT" and msg["payload"]["kind"] == "final":
                        ordered_markers.append("final")
                    elif msg["type"] == "UI_ACTION_CONFIRMED":
                        ordered_markers.append("UI_ACTION_CONFIRMED")
                        assert msg["payload"]["action_id"] == action_id

                assert ordered_markers.index("final") < ordered_markers.index("UI_ACTION_CONFIRMED")
                assert clear_calls["count"] == 1
                assert store.count_session("sess_probe1c_confirm") == 0
                assert graph_db.get_chat_history("u1") == []

                # Seed a post-clear turn and replay the same action_id -> MUST return not_found without re-executing
                graph_db.save_chat_turn(
                    user_id="u1",
                    turn_id="turn_after_confirm",
                    query="new question",
                    raw_answer="new answer",
                    summary="new summary",
                    target_file="",
                    target_section="",
                )
                ws.send_json({
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "u1", "action_id": action_id, "approved": True},
                })
                replay_err = ws.receive_json()
                assert replay_err["type"] == "ERROR"
                assert replay_err["payload"]["reason"] == "not_found"
                assert replay_err["payload"]["action_id"] == action_id
                assert clear_calls["count"] == 1
                assert len(graph_db.get_chat_history("u1")) == 1
    finally:
        allow_persist_finish.set()
        app.dependency_overrides.clear()


def test_ws_final_only_ui_actions_and_uiaction_models_register_without_dedup_loss(monkeypatch):
    """Streamed UIAction models deduplicate against FINAL, while FINAL-only actions still register."""
    from application.events import ApplicationEvent

    store = PendingUIActionStore(ttl_seconds=300.0)
    monkeypatch.setattr(ws_route, "_PENDING_UI_ACTIONS", store)

    # _register_ui_action_if_confirm_required safely skips registration when normalized action_id is empty
    monkeypatch.setattr(
        ws_route,
        "_normalize_ws_ui_action",
        lambda sid, raw: {"action_id": "   ", "op": "delete_course", "autonomy_tier": "confirm_required", "requires_confirmation": True, "reversible": False, "params": {}},
    )
    res_empty = ws_route._register_ui_action_if_confirm_required("sess_empty", "u1", {"op": "delete_course"})
    assert res_empty is not None
    assert store.count_session("sess_empty") == 0
    monkeypatch.undo()
    monkeypatch.setattr(ws_route, "_PENDING_UI_ACTIONS", store)

    mock_facade = MagicMock()
    mock_facade.get_user_language.return_value = "vi"
    mock_facade.delete_document.return_value = None

    streamed_model = UIAction(action_id="uia_obj_1", op="delete_course", params={"course_id": "c1"})
    final_only_dict = {"action_id": "uia_final_only_1", "op": "delete_document", "params": {"file_name": "keep.md"}}

    def _stream_with_barrier(req, cancel_event=None):
        yield ApplicationEvent(kind=EventKind.UI_ACTION, agent_name="professor", payload={"ui_action": streamed_model})
        yield ApplicationEvent(
            kind=EventKind.FINAL,
            agent_name="professor",
            content="Done",
            payload={"ui_actions": [streamed_model, final_only_dict]},
        )

    mock_facade.stream_ask.side_effect = _stream_with_barrier

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: mock_facade
    app.dependency_overrides[get_runtime_engine] = lambda: MagicMock()

    try:
        with TestClient(app) as client:
            with client.websocket_connect("/api/ws/session/sess_final_only") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                ws.send_json({"type": "CHAT_STREAM", "payload": {"user_id": "u1", "query": "test"}})

                ev_ui = ws.receive_json()
                assert ev_ui["payload"]["kind"] == "ui_action"
                assert ev_ui["payload"]["payload"]["action_id"] == "uia_obj_1"

                ev_final = ws.receive_json()
                assert ev_final["payload"]["kind"] == "final"
                final_ids = [u["action_id"] for u in ev_final["payload"]["payload"]["ui_actions"]]
                assert final_ids == ["uia_obj_1", "uia_final_only_1"]

                # Both actions are pending once; confirming each once works and neither can replay
                ws.send_json({"type": "UI_ACTION_CONFIRM", "payload": {"user_id": "u1", "action_id": "uia_final_only_1", "approved": True}})
                conf = ws.receive_json()
                assert conf["type"] == "UI_ACTION_CONFIRMED"
                assert conf["payload"]["action_id"] == "uia_final_only_1"
                mock_facade.delete_document.assert_called_once_with("keep.md")

                ws.send_json({"type": "UI_ACTION_CONFIRM", "payload": {"user_id": "u1", "action_id": "uia_obj_1", "approved": False}})
                canc = ws.receive_json()
                assert canc["type"] == "UI_ACTION_CANCELLED"
                assert canc["payload"]["action_id"] == "uia_obj_1"
                assert store.count_session("sess_final_only") == 0
    finally:
        app.dependency_overrides.clear()


class _GatedDuplicateUIStreamLLM:
    def __init__(self, first_chunks: list[str], second_chunks: list[str], gate: threading.Event, invoke_text: str) -> None:
        self.first_chunks = first_chunks
        self.second_chunks = second_chunks
        self.gate = gate
        self.invoke_text = invoke_text

    def stream(self, messages):
        for piece in self.first_chunks:
            yield _Chunk(piece)
        assert self.gate.wait(timeout=5.0), "duplicate UI_ACTION chunk gate timed out"
        for piece in self.second_chunks:
            yield _Chunk(piece)

    def invoke(self, messages):
        return _Chunk(self.invoke_text)


def _setup_duplicate_ui_action_ws_app(monkeypatch, tmp_path, *, action_id: str):
    from database.semantic_dag import Neo4jManager

    store = PendingUIActionStore(ttl_seconds=300.0)
    monkeypatch.setattr(ws_route, "_PENDING_UI_ACTIONS", store)
    monkeypatch.setattr(
        Neo4jManager,
        "_open_driver",
        staticmethod(lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline"))),
    )

    graph_db = Neo4jManager("bolt://127.0.0.1:0", "neo4j", "pw", local_data_dir=str(tmp_path))
    graph_db.save_chat_turn(
        user_id="u1",
        turn_id="turn_dup_prior_1",
        query="prior question",
        raw_answer="prior answer",
        summary="prior summary",
        target_file="",
        target_section="",
    )

    vector_db = MagicMock()
    vector_db.similarity_search.return_value = []
    vector_db.search_semantic_memory.return_value = []
    vector_db.hybrid_search.return_value = []
    vector_db.get_section_exact.return_value = []
    vector_db.search_candidates_and_fetch_parent.return_value = []

    second_chunk_gate = threading.Event()
    tag = f'[[UI_ACTION:{{"action_id":"{action_id}","op":"clear_chat_history","params":{{"user_id":"u1"}}}}]]'
    llm = _GatedDuplicateUIStreamLLM(
        first_chunks=["First chunk ", tag],
        second_chunks=[" Second chunk ", tag, " Done."],
        gate=second_chunk_gate,
        invoke_text='{"summary": "- cleared"}',
    )
    support = SupportAgent(llm=llm, stream_llm=llm)
    engine = RuntimeEngine(vector_db=vector_db, graph_db=graph_db, support_agent=support)
    facade = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=engine,
        vector_store=vector_db,
        graph_store=graph_db,
    )

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade
    app.dependency_overrides[get_runtime_engine] = lambda: engine
    return app, facade, graph_db, store, second_chunk_gate


def test_ws_duplicate_ui_action_cancel_cannot_be_revived(monkeypatch, tmp_path):
    """Probe 1C-3b/c: cancelling first EventKind.UI_ACTION cannot be revived by duplicate tag/event with same action_id."""
    action_id = "uia_dup_cancel_llm"
    app, _facade, graph_db, store, second_chunk_gate = _setup_duplicate_ui_action_ws_app(
        monkeypatch, tmp_path, action_id=action_id
    )

    try:
        with TestClient(app) as client:
            with client.websocket_connect("/api/ws/session/sess_dup_cancel") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                ws.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {"user_id": "u1", "query": "clear history", "mode": "GLOBAL_QA"},
                })

                # Receive first ui_action event before second duplicate [[UI_ACTION:...]] chunk is released
                while True:
                    msg = ws.receive_json()
                    assert msg["type"] == "CHAT_STREAM_EVENT"
                    if msg["payload"]["kind"] == "ui_action":
                        assert msg["payload"]["payload"]["action_id"] == action_id
                        assert msg["payload"]["payload"]["op"] == "clear_chat_history"
                        break

                ws.send_json({
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "u1", "action_id": action_id, "approved": False},
                })
                cancelled_msg = ws.receive_json()
                assert cancelled_msg["type"] == "UI_ACTION_CANCELLED"
                assert cancelled_msg["payload"]["action_id"] == action_id

                # Release second duplicate [[UI_ACTION:...]] chunk + FINAL
                second_chunk_gate.set()
                ui_action_events = 1
                final_msg = None
                while final_msg is None:
                    msg = ws.receive_json()
                    if msg["type"] == "CHAT_STREAM_EVENT":
                        if msg["payload"]["kind"] == "ui_action":
                            ui_action_events += 1
                            assert msg["payload"]["payload"]["action_id"] == action_id
                        elif msg["payload"]["kind"] == "final":
                            final_msg = msg

                assert ui_action_events == 2
                assert store.count_session("sess_dup_cancel") == 0
                assert len(graph_db.get_chat_history("u1")) == 2

                # Replay approved=True after duplicate UI_ACTION + FINAL MUST fail with not_found
                ws.send_json({
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "u1", "action_id": action_id, "approved": True},
                })
                replay_err = ws.receive_json()
                assert replay_err["type"] == "ERROR"
                assert replay_err["payload"]["reason"] == "not_found"
                assert replay_err["payload"]["action_id"] == action_id
                assert len(graph_db.get_chat_history("u1")) == 2
                assert len(graph_db.get_raw_chat_turns_by_user("u1")) == 2
    finally:
        second_chunk_gate.set()
        app.dependency_overrides.clear()


def test_ws_duplicate_ui_action_confirm_cannot_execute_twice(monkeypatch, tmp_path):
    """Probe 1C-3d: confirming first EventKind.UI_ACTION executes once even if duplicate UI_ACTION arrives in stream."""
    action_id = "uia_dup_confirm_llm"
    app, facade, graph_db, store, second_chunk_gate = _setup_duplicate_ui_action_ws_app(
        monkeypatch, tmp_path, action_id=action_id
    )

    clear_calls = {"count": 0}
    orig_clear = facade.clear_chat_history

    def _counting_clear(*args, **kwargs):
        clear_calls["count"] += 1
        return orig_clear(*args, **kwargs)

    monkeypatch.setattr(facade, "clear_chat_history", _counting_clear)

    try:
        with TestClient(app) as client:
            with client.websocket_connect("/api/ws/session/sess_dup_confirm") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                ws.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {"user_id": "u1", "query": "clear history", "mode": "GLOBAL_QA"},
                })

                while True:
                    msg = ws.receive_json()
                    assert msg["type"] == "CHAT_STREAM_EVENT"
                    if msg["payload"]["kind"] == "ui_action":
                        assert msg["payload"]["payload"]["action_id"] == action_id
                        break

                ws.send_json({
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "u1", "action_id": action_id, "approved": True},
                })
                # Wait for round-trip PING/ACK so confirm is queued in the WS loop before releasing chunk 2
                ws.send_json({"type": "PING", "payload": {"probe": "confirm_queued"}})
                while True:
                    msg = ws.receive_json()
                    if msg["type"] == "ACK" and msg["payload"].get("received_type") == "PING":
                        break

                second_chunk_gate.set()
                ui_action_events = 1
                ordered_markers: list[str] = []
                while "final" not in ordered_markers or "UI_ACTION_CONFIRMED" not in ordered_markers:
                    msg = ws.receive_json()
                    if msg["type"] == "CHAT_STREAM_EVENT":
                        if msg["payload"]["kind"] == "ui_action":
                            ui_action_events += 1
                            assert msg["payload"]["payload"]["action_id"] == action_id
                        elif msg["payload"]["kind"] == "final":
                            ordered_markers.append("final")
                    elif msg["type"] == "UI_ACTION_CONFIRMED":
                        ordered_markers.append("UI_ACTION_CONFIRMED")
                        assert msg["payload"]["action_id"] == action_id

                assert ui_action_events == 2
                assert ordered_markers.index("final") < ordered_markers.index("UI_ACTION_CONFIRMED")
                assert clear_calls["count"] == 1
                assert store.count_session("sess_dup_confirm") == 0
                assert graph_db.get_chat_history("u1") == []

                # Seed a new turn and replay approved=True -> MUST return not_found without re-executing clear_chat_history
                graph_db.save_chat_turn(
                    user_id="u1",
                    turn_id="turn_after_dup_confirm",
                    query="new question",
                    raw_answer="new answer",
                    summary="new summary",
                    target_file="",
                    target_section="",
                )
                ws.send_json({
                    "type": "UI_ACTION_CONFIRM",
                    "payload": {"user_id": "u1", "action_id": action_id, "approved": True},
                })
                replay_err = ws.receive_json()
                assert replay_err["type"] == "ERROR"
                assert replay_err["payload"]["reason"] == "not_found"
                assert replay_err["payload"]["action_id"] == action_id
                assert clear_calls["count"] == 1
                assert len(graph_db.get_chat_history("u1")) == 1
    finally:
        second_chunk_gate.set()
        app.dependency_overrides.clear()


# ==============================================================================
# Tier 5 Adversarial Remediation Tests (GAP-01, GAP-02, GAP-05, GAP-07)
# ==============================================================================


def test_dirty_reader_or_graph_subfield_still_escalates_dynamic_overwrite():
    """GAP-01: Invalid nested reader/graph subfield must not disable dynamic overwrite escalation."""
    quiz_norm = normalize_ui_action(
        {"op": "generate_quiz", "params": {"section_name": "Sec1"}},
        workspace_telemetry={
            "reader": {"page_number": "NOT_AN_INT", "zoom_pct": "BAD"},
            "graph": {"scope": "invalid_scope"},
            "quiz": {"total_questions": 5, "answered_count": 3, "is_graded": False},
        },
    )
    assert quiz_norm is not None
    assert quiz_norm["autonomy_tier"] == "confirm_required"
    assert quiz_norm["requires_confirmation"] is True

    sim_norm = normalize_ui_action(
        {"op": "generate_simulation", "params": {"focus": "Eigen"}},
        workspace_telemetry={
            "reader": {"page_number": "BAD"},
            "simulation": {"active_simulation_id": "sim_1", "widget_values": {"k": 2}},
        },
    )
    assert sim_norm is not None
    assert sim_norm["autonomy_tier"] == "confirm_required"
    assert sim_norm["requires_confirmation"] is True

    lesson_norm = normalize_ui_action(
        {"op": "start_lesson", "params": {"section": "Sec1"}},
        workspace_telemetry={
            "reader": {"page_number": "BAD"},
            "lesson": {"has_active_session": True, "status": "WAITING_SOCRATIC"},
        },
    )
    assert lesson_norm is not None
    assert lesson_norm["autonomy_tier"] == "confirm_required"
    assert lesson_norm["requires_confirmation"] is True


def test_execute_confirmed_ui_action_rejects_cross_user_override_and_populates_profile_summary():
    """GAP-02: LLM params['user_id'] cannot wipe another user's history/session; profile ops get target_summary."""
    mock_facade = MagicMock()

    with pytest.raises(ValueError, match="user_id mismatch"):
        execute_confirmed_ui_action(
            UIAction(
                action_id="a_cross_hist",
                op="clear_chat_history",
                params={"scope": "all", "user_id": "victim_user"},
            ),
            facade=mock_facade,
            user_id="attacker_user",
        )
    mock_facade.clear_chat_history.assert_not_called()

    with pytest.raises(ValueError, match="user_id mismatch"):
        execute_confirmed_ui_action(
            UIAction(
                action_id="a_cross_sess",
                op="clear_active_session",
                params={"file_name": "doc.pdf", "section_name": "Sec 1", "user_id": "victim_user"},
            ),
            facade=mock_facade,
            user_id="attacker_user",
        )
    mock_facade.clear_active_session.assert_not_called()

    # Matching user_id succeeds strictly scoped to authenticated user
    mock_facade.clear_chat_history.return_value = 3
    ok_res = execute_confirmed_ui_action(
        UIAction(
            action_id="a_self_hist",
            op="clear_chat_history",
            params={"scope": "all", "user_id": "attacker_user"},
        ),
        facade=mock_facade,
        user_id="attacker_user",
    )
    assert ok_res["user_id"] == "attacker_user"
    mock_facade.clear_chat_history.assert_called_once_with(
        user_id="attacker_user", file_name="", section_name="", course_id=""
    )

    del_norm = normalize_ui_action(
        {"op": "delete_user_profile", "params": {"target_user_id": "other_user"}}
    )
    assert del_norm is not None
    assert del_norm["target_summary"] == "profile:other_user"
    assert "profile:other_user" in (del_norm["confirmation_prompt"] or "")

    reset_norm = normalize_ui_action(
        {"op": "reset_user_profile", "params": {"user_id": "other_user"}}
    )
    assert reset_norm is not None
    assert reset_norm["target_summary"] == "profile:other_user"


def test_agent_runtime_forwards_ui_actions_in_side_frame_critic_replace_retry_and_active_session():
    """GAP-05: ask_in_side_frame course delegation, Critic replace/retry, and _execute_professor_beat active_session."""
    from core.schemas import AgentMessage, AgentResult, CriticReport, PlanStep

    # 1. ask_in_side_frame course-trunk delegation forwards normalized ui_actions
    rt = MultiAgentRuntime(llm_service=MagicMock(), vector_db=MagicMock(), graph_db=MagicMock())
    rt.graph_db.get_learning_progress.return_value = {"percent": 0}
    rt.graph_db.get_cross_chapter_recall.return_value = {"prerequisites": [], "misconceptions": []}
    rt.graph_db.get_latest_section_handover.return_value = None
    rt.graph_db.get_anticipatory_bridge.return_value = None
    rt.graph_db.list_section_handovers.return_value = []
    rt.vector_db.get_section_exact.return_value = []

    bb = BlackboardState(target_file="doc.pdf", target_section="Sec 1", lesson_goal="Learn")
    side_sess = {
        "user_id": "u1",
        "target_file": "doc.pdf",
        "target_section": "Sec 1",
        "status": "WAITING_SOCRATIC",
        "blackboard_json": bb.model_dump_json(),
    }
    rt.graph_db.get_lesson_session.return_value = side_sess
    rt._prepare_side_frame_task = lambda **kw: (
        side_sess,
        bb,
        MagicMock(),
        AgentTask(
            task_id="t_course_del",
            agent_name="professor",
            instruction="compare chapters",
            metadata={"scope_tier": "document", "scope_label": "Mạch chính · Toàn tài liệu"},
        ),
    )
    rt.agents["professor"] = MagicMock()
    rt.agents["professor"].run.return_value = AgentResult(
        task_id="t_course_del",
        agent_name="professor",
        success=True,
        message=AgentMessage(
            agent_name="professor",
            role="assistant",
            content="Here is the cross-chapter summary.",
            metadata={"ui_actions": [{"op": "switch_omni_tab", "params": {"tab": "graph"}}]},
        ),
    )
    side_res = rt.ask_in_side_frame(user_id="u1", target_file="doc.pdf", target_section="Sec 1", query="Overview?")
    assert "ui_actions" in side_res
    assert len(side_res["ui_actions"]) == 1
    assert side_res["ui_actions"][0]["op"] == "switch_omni_tab"
    assert side_res["ui_actions"][0]["params"]["tab"] == "graph"

    # 2. _handle_critic_action replace & retry emit ui_action events
    for status, action_kind in [("needs_revision", "replace"), ("fail", "retry")]:
        critic_bb = BlackboardState(target_file="doc.pdf", target_section="Sec 1", lesson_goal="Learn")
        critic_bb.agent_messages.append(
            AgentMessage(agent_name="professor", role="assistant", content="initial")
        )
        critic_agent = MagicMock()
        critic_agent.run.return_value = AgentResult(
            task_id="step_fix",
            agent_name="professor",
            success=True,
            message=AgentMessage(
                agent_name="professor",
                role="assistant",
                content="Corrected response",
                metadata={"ui_actions": [{"op": "open_reader", "params": {"page_number": 3}}]},
            ),
        )
        rt.agents["professor"] = critic_agent
        step = PlanStep(step_id="s1", agent_name="professor", instruction="i")
        report = CriticReport(
            status=status,
            action=action_kind,
            revised_instruction="fix it",
            issues=["issue"],
        )
        events = list(rt._handle_critic_action(step=step, original_message_idx=0, report=report, blackboard=critic_bb))
        ui_evs = [e for e in events if e.get("type") == "ui_action"]
        assert len(ui_evs) == 1
        assert ui_evs[0]["op"] == "open_reader"
        assert ui_evs[0]["params"]["page_number"] == 3

    # 3. _execute_professor_beat passes active_session to escalate start_lesson with empty telemetry
    beat_bb = BlackboardState(target_file="doc.pdf", target_section="Sec 1", lesson_goal="Learn")
    beat_bb.artifacts["active_session"] = {"status": "WAITING_SOCRATIC"}
    beat_bb.artifacts["workspace_telemetry"] = {}
    beat_prof = MagicMock()
    beat_prof.run.return_value = AgentResult(
        task_id="professor_beat_1",
        agent_name="professor",
        success=True,
        message=AgentMessage(
            agent_name="professor",
            role="assistant",
            content="Restarting lesson.",
            metadata={"ui_actions": [{"op": "start_lesson", "params": {"section": "Sec 2"}}]},
        ),
    )
    rt.agents["professor"] = beat_prof
    beat_evs = list(rt._execute_professor_beat(beat_idx=0, instruction="Teach", blackboard=beat_bb, interactive=False))
    beat_ui = [e for e in beat_evs if e.get("type") == "ui_action"]
    assert len(beat_ui) == 1
    assert beat_ui[0]["op"] == "start_lesson"
    assert beat_ui[0]["autonomy_tier"] == "confirm_required"
    assert beat_ui[0]["requires_confirmation"] is True


def test_streaming_beat_extractor_handles_large_chunked_ui_action_over_2400_chars():
    """GAP-07: [[UI_ACTION:...]] payloads >= 2400 chars streamed in small chunks must not be dropped."""
    long_reason = "R" * 2600
    tag = json.dumps(
        {
            "op": "reader_navigate",
            "params": {"page_number": 9, "highlight_text": "Eigenvalue"},
            "label": "Open page 9",
            "reason": long_reason,
        }
    )
    raw = f"Hi [[UI_ACTION:{tag}]] bye"
    assert len(tag) > 2500

    ext = StreamingBeatExtractor()
    events = []
    for i in range(0, len(raw), 200):
        events.extend(ext.feed(raw[i : i + 200]))
    events.extend(ext.flush())

    ui_events = [e for e in events if e.get("type") == "ui_action"]
    prose = "".join(e.get("content", "") for e in events if e.get("type") == "token_delta")
    assert len(ui_events) == 1
    assert ui_events[0]["ui_action"]["op"] == "reader_navigate"
    assert ui_events[0]["ui_action"]["params"]["page_number"] == 9
    assert len(ui_events[0]["ui_action"]["reason"]) == 2600
    assert "[[UI_ACTION" not in prose
    assert "Hi" in prose and "bye" in prose


def test_normalize_ui_action_stage2_course_discipline_and_project_ops():
    # Empty params remain accepted cleanly
    for op in ("set_course_discipline", "set_course_project"):
        empty_norm = normalize_ui_action({"op": op, "params": {}})
        assert empty_norm is not None
        assert empty_norm["autonomy_tier"] == "auto_undo"
        assert empty_norm["requires_confirmation"] is False
        assert empty_norm["reversible"] is True

    disc = normalize_ui_action({
        "op": "set_course_discipline",
        "params": {"category": " Humanities_Law ", "course_id": " c_law_1 "},
    })
    assert disc is not None
    assert disc["params"] == {"category": "humanities_law", "course_id": "c_law_1"}
    assert disc["autonomy_tier"] == "auto_undo"

    disc_clear = normalize_ui_action({
        "op": "set_course_discipline",
        "params": {"category": None, "course_id": "c_law_1"},
    })
    assert disc_clear is not None
    assert disc_clear["params"]["category"] is None

    proj = normalize_ui_action({
        "op": "set_course_project",
        "params": {
            "enabled": True,
            "selection_mode": " SUGGESTED ",
            "suggestion_id": " sug_1 ",
            "course_id": " c_law_1 ",
        },
    })
    assert proj is not None
    assert proj["params"]["selection_mode"] == "suggested"
    assert proj["params"]["suggestion_id"] == "sug_1"
    assert proj["params"]["course_id"] == "c_law_1"
    assert proj["autonomy_tier"] == "auto_undo"


def test_stage3_project_studio_ui_actions_and_anti_ghostwriting():
    # 1. switch_omni_tab normalizes tab="project" cleanly
    tab_act = normalize_ui_action({
        "op": "switch_omni_tab",
        "params": {"tab": "  PROJECT  "},
    })
    assert tab_act is not None
    assert tab_act["params"]["tab"] == "project"
    assert tab_act["autonomy_tier"] == "auto_undo"
    assert tab_act["requires_confirmation"] is False

    # 2. All 3 safe Stage 3 Tier-1 ops normalize cleanly and strip injected ghostwriting keys
    focus_act = normalize_ui_action({
        "op": "focus_project_milestone",
        "params": {
            "milestone_id": " ms_2 ",
            "switch_tab": True,
            "draft_content": "HACKED DRAFT",
            "status": "completed",
            "force_complete": True,
            "is_verified": True,
        },
    })
    assert focus_act is not None
    assert focus_act["autonomy_tier"] == "auto_undo"
    assert focus_act["requires_confirmation"] is False
    assert focus_act["params"] == {"milestone_id": "ms_2", "switch_tab": True}

    pin_act = normalize_ui_action({
        "op": "pin_project_building_block",
        "params": {
            "milestone_id": " ms_2 ",
            "kind": " FORMULA ",
            "title": " Gradient Update ",
            "content": " Update step ",
            "latex": " x_{t+1} = x_t - \\eta g_t ",
            "section_ref": " Sec 3.1 ",
            "page_number": 42,
            "source_file": " opt.pdf ",
            "draft_content": "HACKED",
            "status": "completed",
        },
    })
    assert pin_act is not None
    assert pin_act["autonomy_tier"] == "auto_undo"
    assert pin_act["params"]["kind"] == "formula"
    assert pin_act["params"]["title"] == "Gradient Update"
    assert "draft_content" not in pin_act["params"]
    assert "status" not in pin_act["params"]

    hl_act = normalize_ui_action({
        "op": "highlight_project_criterion",
        "params": {
            "milestone_id": " ms_2 ",
            "criterion_index": 1,
            "criterion_text": " Derive step-size bound ",
            "socratic_question": " What happens if eta >= 2/L? ",
            "draft_content": "HACKED",
            "force_complete": True,
        },
    })
    assert hl_act is not None
    assert hl_act["autonomy_tier"] == "auto_undo"
    assert hl_act["params"]["socratic_question"] == "What happens if eta >= 2/L?"
    assert "draft_content" not in hl_act["params"]
    assert "force_complete" not in hl_act["params"]

    # 3. Any ghostwriting op name is strictly rejected
    for ghost_op in (
        "write_project_draft",
        "edit_draft_content",
        "overwrite_project_draft",
        "force_complete_milestone",
        "set_milestone_completed",
        "update_deliverable_draft",
    ):
        assert normalize_ui_action({"op": ghost_op, "params": {"draft_content": "cheat"}}) is None




