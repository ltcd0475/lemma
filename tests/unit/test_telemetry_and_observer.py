"""Comprehensive unit and WebSocket tests for M2.1 (Telemetry Prompting) & M2.2 (Anti-Spam Implicit Observer)."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock

import pytest
from starlette.testclient import TestClient

from agents.professor_agent import ProfessorAgent
from api.app import create_app
from api.dependencies import get_learning_app, get_runtime_engine
from api.routes import ws as ws_route
from application.contracts import AnswerResult, LessonRequest, QuestionRequest, ResumeLessonRequest
from application.events import ApplicationEvent, EventKind
from application.facade import LearningApplication
from core.schemas import (
    AgentTask,
    BlackboardState,
    BoardTelemetry,
    GraphTelemetry,
    ImplicitObservationPayload,
    LessonTelemetry,
    ProjectStudioTelemetry,
    QuizTelemetry,
    ReaderTelemetry,
    SimulationTelemetry,
    TelemetrySignal,
    WorkspaceTelemetrySnapshot,
)
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import RuntimeEngine, SupportAgent
from runtime.telemetry_observer import (
    ImplicitObservationEngine,
    TelemetryObserver,
    summarize_telemetry_for_prompt,
)


class _FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += float(seconds)
        return self.now


class _Chunk:
    def __init__(self, content: str) -> None:
        self.content = content


class _CaptureLLM:
    def __init__(self, response_text: str = "OK") -> None:
        self.response_text = response_text
        self.calls: list[list[tuple[str, object]]] = []

    def invoke(self, messages):
        self.calls.append(list(messages))
        return _Chunk(self.response_text)

    def stream(self, messages):
        self.calls.append(list(messages))
        yield _Chunk(self.response_text)


def _rich_snapshot(**overrides) -> WorkspaceTelemetrySnapshot:
    snap = WorkspaceTelemetrySnapshot(
        captured_at_ms=1733130000000,
        user_id="learner_01",
        language="vi",
        studio_theme="slate",
        course_id="course_ml_101",
        document_name="gradient_descent.pdf",
        section_name="Backpropagation",
        subsection_idx=2,
        course_view_mode="section",
        depth_mode="deep",
        active_tab="quiz",
        quiz_sub_mode="fsrs",
        stage_lock="split",
        is_tutor_collapsed=False,
        reader=ReaderTelemetry(
            is_open=True,
            mode="pdf",
            page_number=14,
            source_file="gradient_descent.pdf",
            section="Chain Rule",
            highlighted_text="Đạo hàm hàm hợp dL/dw = dL/dy * dy/dw",
            zoom_pct=125,
            dwell_seconds=48.0,
        ),
        board=BoardTelemetry(
            active_sheet_id="sheet_2",
            active_sheet_kind="teacher",
            active_item_id="eq_3",
            sheets_count=2,
            items_count=5,
            drawing_mode=True,
        ),
        graph=GraphTelemetry(
            selected_node_id="ChainRule",
            selected_node_label="Quy tắc dây chuyền",
            has_misconception=True,
            misconception_detail="Nhầm thứ tự nhân ma trận Jacobian",
            scope="all",
        ),
        quiz=QuizTelemetry(
            total_questions=5,
            answered_count=2,
            current_question_idx=1,
            current_question_text="Đạo hàm của L(g(w)) theo w bằng gì?",
            answer_change_count=2,
            is_graded=False,
            due_fsrs_count=3,
            active_fsrs_concept_id="Jacobian",
            is_fsrs_revealed=True,
        ),
        simulation=SimulationTelemetry(
            active_simulation_id="sim_gd",
            title="Gradient Descent 2D",
            widget_values={"lr": 0.05, "steps": 20},
        ),
        lesson=LessonTelemetry(
            has_active_session=True,
            status="WAITING_SOCRATIC",
            current_step_idx=1,
            total_steps=3,
            paused_concept="Chain Rule",
        ),
    )
    if overrides:
        return snap.model_copy(update=overrides)
    return snap


# ==============================================================================
# 1. Prompt Summarizer Budget & Fidelity Tests
# ==============================================================================


def test_summarize_telemetry_handles_empty_and_partial():
    assert summarize_telemetry_for_prompt(None) == ""
    assert summarize_telemetry_for_prompt({}) == ""

    partial = summarize_telemetry_for_prompt(
        {"depth_mode": "express", "active_tab": "graph", "unknown_field": 123}
    )
    assert "depth=express" in partial
    assert "tab=graph" in partial
    assert "highlight=" not in partial
    assert "graph_node=" not in partial
    assert "quiz=" not in partial


def test_summarize_telemetry_surfaces_core_fields_within_budget():
    snap = _rich_snapshot(
        reader=ReaderTelemetry(
            is_open=True,
            mode="pdf",
            page_number=27,
            source_file="linear_algebra.pdf",
            section="Eigenvalues",
            highlighted_text="X" * 600,
            dwell_seconds=50,
        ),
        quiz=QuizTelemetry(
            total_questions=8,
            answered_count=3,
            current_question_idx=4,
            current_question_text="Q" * 300,
            answer_change_count=2,
            is_graded=False,
        ),
        graph=GraphTelemetry(
            selected_node_id="Eigenvalues",
            selected_node_label="Trị riêng",
            has_misconception=True,
            misconception_detail="M" * 200,
            scope="section",
        ),
        simulation=SimulationTelemetry(
            active_simulation_id="sim_eig",
            title="Eigen Explorer",
            widget_values={f"k{i}": i * 100 for i in range(40)},
        ),
    )

    summary = summarize_telemetry_for_prompt(snap)
    assert 0 < len(summary) <= 1000
    assert "depth=deep" in summary
    assert "tab=quiz" in summary
    assert "reader=pdf p.27" in summary
    assert 'highlight="' in summary
    assert 'graph_node="Trị riêng"' in summary
    assert "MISCONCEPTION=true" in summary
    assert "quiz=q5/8" in summary
    assert 'q="' in summary
    assert "course=course_ml_101" in summary
    assert "doc=gradient_descent.pdf" in summary
    assert "sec=Backpropagation" in summary
    assert "theme=slate" in summary

    tight = summarize_telemetry_for_prompt(snap, max_chars=180)
    assert 0 < len(tight) <= 180
    assert "depth=deep" in tight


# ==============================================================================
# 2. End-to-End Prompt Injection & TypeError Backward Compatibility
# ==============================================================================


def test_support_agent_qa_and_stream_inject_live_telemetry():
    llm = _CaptureLLM('{"action":"answer","response":"Giải thích Chain Rule.","verified_concepts":[]}')
    agent = SupportAgent(llm=llm, stream_llm=llm)
    snap = _rich_snapshot().model_dump()

    res = agent.route_and_answer(
        query="Em chưa rõ đoạn bôi đen",
        semantic_memory=[],
        recent_history=[],
        workspace_telemetry=snap,
    )
    assert res["action"] == "answer"
    assert len(llm.calls) == 1
    human_msg = str(llm.calls[0][-1][1])
    assert "[LIVE WORKSPACE TELEMETRY]:" in human_msg
    assert "reader=pdf p.14" in human_msg
    assert "MISCONCEPTION=true" in human_msg
    assert "depth=deep" in human_msg

    stream_llm = _CaptureLLM("Đây là gợi ý từng bước.")
    stream_agent = SupportAgent(llm=stream_llm, stream_llm=stream_llm)
    events = list(
        stream_agent.stream_answer(
            query="Giúp em câu quiz này",
            semantic_memory=[],
            recent_history=[],
            workspace_telemetry=snap,
        )
    )
    assert any(e["type"] == "answer_done" for e in events)
    stream_human = str(stream_llm.calls[0][-1][1])
    assert "[LIVE WORKSPACE TELEMETRY]:" in stream_human
    assert "quiz=q2/5" in stream_human


def test_professor_agent_and_runtime_inject_telemetry_across_flows():
    llm = _CaptureLLM("Chào em, cùng xem trang 14 nhé! [[LESSON_COMPLETE]]")
    llm_svc = MagicMock()
    llm_svc.chat_llm = llm
    llm_svc.llm = llm

    prof = ProfessorAgent(llm_service=llm_svc)
    snap = _rich_snapshot().model_dump()
    bb = BlackboardState(
        user_id="learner_01",
        target_file="gradient_descent.pdf",
        target_section="Backpropagation",
        macro_context="Backpropagation computes gradients via chain rule.",
        artifacts={"workspace_telemetry": snap},
    )
    task = AgentTask(task_id="t_tel", agent_name="professor", instruction="Giảng phần đạo hàm.")
    _, human_prompt, _, _ = prof._prepare_prompts(task, bb)
    assert "[LIVE WORKSPACE TELEMETRY]" in human_prompt
    assert "reader=pdf p.14" in human_prompt
    assert "MISCONCEPTION=true" in human_prompt

    # Supplement mode also gets telemetry
    supp_task = AgentTask(
        task_id="t_supp",
        agent_name="professor",
        instruction="Bổ trợ",
        metadata={"mode": "supplement", "revised_instruction": "Nói thêm về Jacobian"},
    )
    _, supp_human, _, _ = prof._prepare_prompts(supp_task, bb)
    assert "[LIVE WORKSPACE TELEMETRY]" in supp_human
    assert "ChainRule" in supp_human

    # MultiAgentRuntime.build_blackboard forwards workspace_telemetry
    rt = MultiAgentRuntime(llm_service=llm_svc, vector_db=MagicMock(), graph_db=MagicMock())
    built = rt.build_blackboard(
        user_id="learner_01",
        target_file="gradient_descent.pdf",
        target_section="Backpropagation",
        workspace_telemetry=snap,
    )
    assert built.artifacts["workspace_telemetry"]["document_name"] == "gradient_descent.pdf"


def test_facade_and_rest_chat_forward_telemetry_with_legacy_fallback():
    captured_calls: list[dict] = []

    class _LegacyRuntimeEngine:
        """Simulates old test doubles that do NOT accept workspace_telemetry."""

        def process_action(self, action_mode, query="", target_file="", target_section="", user_id="guest_01", **kwargs):
            if "workspace_telemetry" in kwargs:
                raise TypeError("unexpected keyword argument 'workspace_telemetry'")
            captured_calls.append({"method": "process_action", "kwargs": dict(kwargs)})
            if action_mode == "LEARNING":
                return [{"type": "final", "content": "lesson ok"}]
            return {"answer": "legacy ok"}

        def stream_qa_action(self, action_mode, query="", target_file="", target_section="", user_id="guest_01", **kwargs):
            if "workspace_telemetry" in kwargs:
                raise TypeError("unexpected keyword argument 'workspace_telemetry'")
            captured_calls.append({"method": "stream_qa_action", "kwargs": dict(kwargs)})
            yield {"type": "token_delta", "content": "ok"}
            yield {"type": "final", "content": "ok"}

        def resume_lesson(self, user_id, target_file, target_section, student_reply="", action="answer", selected_box=None, **kwargs):
            if "workspace_telemetry" in kwargs:
                raise TypeError("unexpected keyword argument 'workspace_telemetry'")
            captured_calls.append({"method": "resume_lesson", "kwargs": dict(kwargs)})
            yield {"type": "final", "content": "resumed"}

    graph = MagicMock()
    graph.get_user_language.return_value = "vi"
    facade = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=_LegacyRuntimeEngine(),
        vector_store=MagicMock(),
        graph_store=graph,
    )
    snap = _rich_snapshot().model_dump()

    ask_res = facade.ask(
        QuestionRequest(user_id="u1", query="Hỏi bài", mode="GLOBAL_QA", workspace_telemetry=snap)
    )
    assert ask_res.content == "legacy ok"
    stream_evs = list(
        facade.stream_ask(
            QuestionRequest(user_id="u1", query="Hỏi stream", mode="GLOBAL_QA", workspace_telemetry=snap)
        )
    )
    assert stream_evs[-1].kind == EventKind.FINAL
    lesson_evs = list(
        facade.stream_lesson(
            LessonRequest(
                user_id="u1",
                target_file="doc.md",
                target_section="Sec 1",
                step_data={"step_title": "Sec 1"},
                workspace_telemetry=snap,
            )
        )
    )
    assert lesson_evs[0].kind == EventKind.FINAL
    resume_evs = list(
        facade.resume_lesson(
            ResumeLessonRequest(
                user_id="u1",
                target_file="doc.md",
                target_section="Sec 1",
                workspace_telemetry=snap,
            )
        )
    )
    assert resume_evs[0].kind == EventKind.FINAL
    assert len(captured_calls) == 4

    # REST POST /api/chat forwards workspace_telemetry into QuestionRequest
    mock_facade = MagicMock()
    mock_facade.ask.return_value = AnswerResult(content="Trả lời", metadata={"mode": "AUTO_QA"})
    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: mock_facade
    app.dependency_overrides[get_runtime_engine] = lambda: MagicMock()
    try:
        with TestClient(app) as client:
            resp = client.post(
                "/api/chat",
                json={"query": "Giải thích trang 14", "user_id": "u1", "workspace_telemetry": snap},
            )
            assert resp.status_code == 200
            req_passed = mock_facade.ask.call_args[0][0]
            assert isinstance(req_passed, QuestionRequest)
            assert req_passed.workspace_telemetry["reader"]["page_number"] == 14
            assert req_passed.workspace_telemetry["depth_mode"] == "deep"
    finally:
        app.dependency_overrides.clear()


def test_runtime_engine_process_and_stream_qa_pass_telemetry_to_support_agent():
    vector_db = MagicMock()
    vector_db.similarity_search.return_value = []
    vector_db.search_semantic_memory.return_value = []
    vector_db.hybrid_search.return_value = []
    vector_db.get_section_exact.return_value = []
    graph_db = MagicMock()
    graph_db.get_user_language.return_value = "vi"
    graph_db.get_chat_history.return_value = []
    graph_db.get_learned_prerequisites.return_value = []
    graph_db.get_unlearned_prerequisites.return_value = []

    llm = _CaptureLLM('{"action":"answer","response":"Đã rõ bối cảnh.","verified_concepts":[]}')
    stream_llm = _CaptureLLM("Đây là giải thích stream.")
    support = SupportAgent(llm=llm, stream_llm=stream_llm)
    engine = RuntimeEngine(
        multi_agent_runtime=None,
        vector_db=vector_db,
        graph_db=graph_db,
        support_agent=support,
        llm_service=None,
    )
    snap = _rich_snapshot().model_dump()

    out = engine.process_action(
        action_mode="GLOBAL_QA",
        query="Giải thích phần đang bôi đen",
        target_file="gradient_descent.pdf",
        target_section="Backpropagation",
        user_id="learner_01",
        workspace_telemetry=snap,
    )
    assert out["answer"] == "Đã rõ bối cảnh."
    assert "[LIVE WORKSPACE TELEMETRY]:" in str(llm.calls[0][-1][1])

    evs = list(
        engine.stream_qa_action(
            action_mode="GLOBAL_QA",
            query="Streaming với telemetry",
            target_file="gradient_descent.pdf",
            target_section="Backpropagation",
            user_id="learner_01",
            workspace_telemetry=snap,
        )
    )
    assert any(e.get("type") == "final" for e in evs)
    assert "[LIVE WORKSPACE TELEMETRY]:" in str(stream_llm.calls[0][-1][1])


def test_retrieve_qa_context_handles_list_and_csv_anchor_nodes_in_global_qa():
    vector_db = MagicMock()
    vector_db.search_semantic_memory.return_value = []
    vector_db.search_candidates_and_fetch_parent.return_value = [
        {
            "page_content": "Eigenvalue definition Av = lambda v.",
            "metadata": {
                "matched_knowledge": "Av = lambda v",
                "anchor_nodes": ["Matrix", "Eigenvalue", " "],
                "visual_figures_json": "[]",
            },
        },
        {
            "page_content": "Characteristic polynomial det(A - lambda I) = 0.",
            "metadata": {
                "matched_knowledge": "det(A - lambda I) = 0",
                "anchor_nodes": "Eigenvector, Eigenvalue",
                "visual_figures_json": "[]",
            },
        },
    ]
    graph_db = MagicMock()
    graph_db.get_recent_history.return_value = []
    graph_db.get_graph_context.return_value = [{"node": "Eigenvalue"}]
    graph_db.get_user_language.return_value = "vi"
    graph_db.get_chat_history.return_value = []

    stream_llm = _CaptureLLM("Giải thích về Trị riêng.")
    support = SupportAgent(llm=stream_llm, stream_llm=stream_llm)
    engine = RuntimeEngine(
        multi_agent_runtime=None,
        vector_db=vector_db,
        graph_db=graph_db,
        support_agent=support,
        llm_service=None,
    )

    ctx = engine._retrieve_qa_context(
        action_mode="GLOBAL_QA",
        query="Trị riêng là gì?",
        target_file="linear_algebra.pdf",
        target_section="",
        user_id="learner_01",
    )
    assert set(ctx["anchor_nodes"]) == {"Matrix", "Eigenvalue", "Eigenvector"}
    assert ctx["graph_data"] == [{"node": "Eigenvalue"}]
    graph_db.get_graph_context.assert_called_once()
    assert graph_db.get_graph_context.call_args.kwargs.get("search_mode") == "search"

    events = list(
        engine.stream_qa_action(
            action_mode="GLOBAL_QA",
            query="Trị riêng là gì?",
            target_file="linear_algebra.pdf",
            target_section="",
            user_id="learner_01",
        )
    )
    assert any(e.get("type") == "final" for e in events)
    assert not any(e.get("type") == "error" for e in events)


# ==============================================================================
# 3. Anti-Spam TelemetryObserver Unit Tests
# ==============================================================================


def test_telemetry_observer_thresholds_for_all_three_triggers():
    clock = _FakeClock(2000.0)
    obs = TelemetryObserver(time_fn=clock)
    assert ImplicitObservationEngine is TelemetryObserver

    # 1. quiz_answer_hesitation
    below = obs.evaluate_signal(
        "s1",
        TelemetrySignal(
            user_id="u1",
            kind="quiz_answer_hesitation",
            target_id="q_1",
            metrics={"option_flips": 1, "total_changes": 2},
        ),
    )
    assert below is None

    graded = obs.evaluate_signal(
        "s1",
        TelemetrySignal(
            user_id="u1",
            kind="quiz_answer_hesitation",
            target_id="q_1",
            metrics={"option_flips": 4, "is_graded": True},
        ),
    )
    assert graded is None

    hit_quiz = obs.evaluate_signal(
        "s1",
        TelemetrySignal(
            user_id="u1",
            kind="quiz_answer_hesitation",
            target_id="q_1",
            metrics={"option_flips": 2, "question_idx": 1},
        ),
    )
    assert isinstance(hit_quiz, ImplicitObservationPayload)
    assert hit_quiz.kind == "quiz_answer_hesitation"
    assert hit_quiz.suggested_ui_actions[0].op == "focus_quiz_question"

    # Also test >= 3 total changes with only 1 flip in another session
    hit_changes = obs.evaluate_signal(
        "s2",
        TelemetrySignal(
            user_id="u1",
            kind="quiz_answer_hesitation",
            target_id="q_2",
            metrics={"option_flips": 1, "total_changes": 3, "question_idx": 2},
        ),
    )
    assert hit_changes is not None
    assert hit_changes.kind == "quiz_answer_hesitation"

    # 2. misconception_node_click
    no_misc = obs.evaluate_signal(
        "s3",
        TelemetrySignal(
            user_id="u1",
            kind="misconception_node_click",
            target_id="NodeA",
            metrics={"has_misconception": False},
        ),
    )
    assert no_misc is None

    hit_misc = obs.evaluate_signal(
        "s3",
        TelemetrySignal(
            user_id="u1",
            kind="misconception_node_click",
            target_id="NodeA",
            metrics={"has_misconception": True, "node_label": "Jacobian"},
        ),
    )
    assert hit_misc is not None
    assert hit_misc.kind == "misconception_node_click"
    assert hit_misc.suggested_ui_actions[0].op == "select_graph_node"

    # 3. difficult_page_dwell
    short_dwell = obs.evaluate_signal(
        "s4",
        TelemetrySignal(
            user_id="u1",
            kind="difficult_page_dwell",
            target_id="page_9",
            metrics={"dwell_seconds": 44.9, "reader_open": True, "page_number": 9},
        ),
    )
    assert short_dwell is None

    paused_dwell = obs.evaluate_signal(
        "s4",
        TelemetrySignal(
            user_id="u1",
            kind="difficult_page_dwell",
            target_id="page_9",
            metrics={"dwell_seconds": 60, "reader_open": True, "is_paused": True, "page_number": 9},
        ),
    )
    assert paused_dwell is None

    closed_dwell = obs.evaluate_signal(
        "s4",
        TelemetrySignal(
            user_id="u1",
            kind="difficult_page_dwell",
            target_id="page_9",
            metrics={"dwell_seconds": 60, "reader_open": False, "page_number": 9},
        ),
    )
    assert closed_dwell is None

    hit_dwell = obs.evaluate_signal(
        "s4",
        TelemetrySignal(
            user_id="u1",
            kind="difficult_page_dwell",
            target_id="page_9",
            metrics={"dwell_seconds": 45.0, "reader_open": True, "page_number": 9, "is_difficult": True},
        ),
    )
    assert hit_dwell is not None
    assert hit_dwell.kind == "difficult_page_dwell"
    assert hit_dwell.suggested_ui_actions[0].op == "reader_navigate"


def test_telemetry_observer_cooldowns_caps_dedup_and_stream_suppression():
    clock = _FakeClock(5000.0)
    obs = TelemetryObserver(
        time_fn=clock,
        per_fingerprint_cooldown_s=180.0,
        global_cooldown_s=90.0,
        max_observations_per_session=3,
    )

    sig_a = TelemetrySignal(
        user_id="u1",
        kind="misconception_node_click",
        fingerprint="fp_a",
        target_id="NodeA",
        metrics={"has_misconception": True},
    )
    sig_b = TelemetrySignal(
        user_id="u1",
        kind="quiz_answer_hesitation",
        fingerprint="fp_b",
        target_id="q_0",
        metrics={"option_flips": 2},
    )

    # Suppressed while stream active or ambient copilot disabled without consuming cooldown
    assert obs.evaluate_signal("s1", sig_a, is_stream_active=True) is None
    assert obs.evaluate_signal("s1", sig_a, ambient_copilot_enabled=False) is None
    assert obs.get_session_stats("s1")["observation_count"] == 0

    # First emit succeeds
    first = obs.evaluate_signal("s1", sig_a)
    assert first is not None
    assert first.cooldown_until_ms == int((5000.0 + 180.0) * 1000)

    # Different fingerprint blocked within 90s global cooldown
    clock.advance(89.0)
    assert obs.evaluate_signal("s1", sig_b) is None

    # Different fingerprint succeeds at >= 90s global cooldown
    clock.advance(1.0)
    second = obs.evaluate_signal("s1", sig_b)
    assert second is not None

    # Same fingerprint (fp_a) still blocked at 100s (< 180s per-fingerprint cooldown)
    clock.advance(10.0)  # total +100s since sig_a, +10s since sig_b
    clock.advance(80.0)  # total +180s since sig_a, +90s since sig_b -> wait, check 179s vs 180s:
    # Let's test exact boundary on fresh session s_fp
    obs.reset_session("s_fp")
    assert obs.evaluate_signal("s_fp", sig_a) is not None
    clock.advance(120.0)  # > 90s global, < 180s fingerprint
    assert obs.evaluate_signal("s_fp", sig_a) is None
    clock.advance(60.0)  # == 180s
    assert obs.evaluate_signal("s_fp", sig_a) is not None

    # Duplicate signature / event_id suppression even after cooldown
    sig_dup = TelemetrySignal(
        user_id="u1",
        kind="misconception_node_click",
        fingerprint="fp_dup",
        target_id="NodeDup",
        metrics={"has_misconception": True, "event_id": "evt_123"},
    )
    assert obs.evaluate_signal("s_dedup", sig_dup) is not None
    clock.advance(500.0)
    assert obs.evaluate_signal("s_dedup", sig_dup) is None

    # Stationary snapshot heartbeat deduplication
    snap = _rich_snapshot(
        quiz=QuizTelemetry(answer_change_count=0),
        graph=GraphTelemetry(selected_node_id="ChainRule", has_misconception=True),
        reader=ReaderTelemetry(is_open=True, page_number=14, dwell_seconds=10.0),
    )
    assert obs.evaluate_snapshot("s_snap", snap) is not None
    clock.advance(500.0)
    assert obs.evaluate_snapshot("s_snap", snap) is None

    # Max observations cap (3) + session isolation + reset_session
    obs.reset_session("s_cap")
    for idx in range(3):
        clock.advance(200.0)
        res = obs.evaluate_signal(
            "s_cap",
            TelemetrySignal(
                user_id="u1",
                kind="misconception_node_click",
                fingerprint=f"fp_{idx}",
                target_id=f"Node_{idx}",
                metrics={"has_misconception": True},
            ),
        )
        assert res is not None
    clock.advance(500.0)
    assert (
        obs.evaluate_signal(
            "s_cap",
            TelemetrySignal(
                user_id="u1",
                kind="misconception_node_click",
                fingerprint="fp_overflow",
                target_id="Node_overflow",
                metrics={"has_misconception": True},
            ),
        )
        is None
    )
    # Other session unaffected
    assert (
        obs.evaluate_signal(
            "s_other",
            TelemetrySignal(
                user_id="u2",
                kind="misconception_node_click",
                fingerprint="fp_overflow",
                target_id="Node_overflow",
                metrics={"has_misconception": True},
            ),
        )
        is not None
    )
    obs.reset_session("s_cap")
    assert obs.get_session_stats("s_cap")["observation_count"] == 0


# ==============================================================================
# 4. WebSocket Caching, Merging & Implicit Observation Integration Tests
# ==============================================================================


def test_ws_caches_merges_and_cleans_up_workspace_telemetry(monkeypatch):
    clock = _FakeClock(9000.0)
    monkeypatch.setattr(ws_route, "telemetry_observer", TelemetryObserver(time_fn=clock))

    captured_reqs: list[object] = []
    mock_facade = MagicMock()

    def _fake_stream_ask(req, cancel_event=None):
        captured_reqs.append(req)
        yield ApplicationEvent(kind=EventKind.FINAL, content="stream ok")

    def _fake_ask(req):
        captured_reqs.append(req)
        return AnswerResult(content="ask ok", metadata={})

    def _fake_stream_lesson(req):
        captured_reqs.append(req)
        yield ApplicationEvent(kind=EventKind.FINAL, content="lesson ok")

    def _fake_resume_lesson(req):
        captured_reqs.append(req)
        yield ApplicationEvent(kind=EventKind.FINAL, content="resume ok")

    mock_facade.stream_ask.side_effect = _fake_stream_ask
    mock_facade.ask.side_effect = _fake_ask
    mock_facade.stream_lesson.side_effect = _fake_stream_lesson
    mock_facade.resume_lesson.side_effect = _fake_resume_lesson
    mock_facade.get_user_language.return_value = "vi"

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: mock_facade
    app.dependency_overrides[get_runtime_engine] = lambda: MagicMock()

    snap = _rich_snapshot(
        quiz=QuizTelemetry(answer_change_count=0),
        graph=GraphTelemetry(has_misconception=False),
        reader=ReaderTelemetry(is_open=True, page_number=19, dwell_seconds=10.0),
    ).model_dump()

    try:
        with TestClient(app) as client:
            with client.websocket_connect("/api/ws/session/sess_A") as ws_a:
                assert ws_a.receive_json()["type"] == "CONNECTED"
                ws_a.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {"user_id": "learner_01", "workspace_telemetry": snap},
                })
                # Below threshold -> no IMPLICIT_OBSERVATION emitted; send CHAT_STREAM without telemetry
                ws_a.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {"query": "Giải thích trang 19", "user_id": "learner_01"},
                })
                ev = ws_a.receive_json()
                assert ev["type"] == "CHAT_STREAM_EVENT"

                ws_a.send_json({
                    "type": "USER_QUESTION",
                    "payload": {"query": "Câu hỏi sync", "user_id": "learner_01"},
                })
                resp = ws_a.receive_json()
                assert resp["type"] == "CHAT_RESPONSE"

                ws_a.send_json({
                    "type": "STREAM_LESSON",
                    "payload": {"target_file": "doc.md", "target_section": "Sec 1", "prerequisite_mode": "skip"},
                })
                lev = ws_a.receive_json()
                assert lev["type"] == "LESSON_EVENT"

                ws_a.send_json({
                    "type": "RESUME_LESSON",
                    "payload": {"target_file": "doc.md", "target_section": "Sec 1", "student_reply": "ok"},
                })
                rev = ws_a.receive_json()
                assert rev["type"] == "LESSON_EVENT"

                # Session B must be isolated from Session A
                with client.websocket_connect("/api/ws/session/sess_B") as ws_b:
                    assert ws_b.receive_json()["type"] == "CONNECTED"
                    ws_b.send_json({
                        "type": "USER_QUESTION",
                        "payload": {"query": "Session B query", "user_id": "learner_02"},
                    })
                    assert ws_b.receive_json()["type"] == "CHAT_RESPONSE"

            # After disconnect, Session A cache must be cleared
            assert "sess_A" not in ws_route._SESSION_TELEMETRY
            assert "sess_B" not in ws_route._SESSION_TELEMETRY

        assert len(captured_reqs) == 5
        for req in captured_reqs[:4]:
            assert req.workspace_telemetry["reader"]["page_number"] == 19
            assert req.workspace_telemetry["course_id"] == "course_ml_101"
        assert captured_reqs[4].workspace_telemetry == {}
    finally:
        app.dependency_overrides.clear()


def test_ws_telemetry_signal_implicit_observation_and_anti_spam(monkeypatch):
    clock = _FakeClock(12000.0)
    monkeypatch.setattr(ws_route, "telemetry_observer", TelemetryObserver(time_fn=clock))

    mock_facade = MagicMock()
    mock_facade.get_user_language.return_value = "en"
    llm_spy = MagicMock()
    mock_engine = MagicMock()
    mock_engine.llm_service.chat_llm = llm_spy

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: mock_facade
    app.dependency_overrides[get_runtime_engine] = lambda: mock_engine

    try:
        with TestClient(app) as client:
            with client.websocket_connect("/api/ws/session/sess_obs") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"

                # 1. Valid signal emits IMPLICIT_OBSERVATION without calling LLM
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u1",
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": "quiz_answer_hesitation:doc:0",
                        "target_id": "q_0",
                        "metrics": {"option_flips": 2, "question_idx": 0},
                    },
                })
                obs_msg = ws.receive_json()
                assert obs_msg["type"] == "IMPLICIT_OBSERVATION"
                assert obs_msg["session_id"] == "sess_obs"
                parsed = ImplicitObservationPayload.model_validate(obs_msg["payload"])
                assert parsed.kind == "quiz_answer_hesitation"
                assert parsed.suggested_prompt
                llm_spy.invoke.assert_not_called()

                # 2. Invalid signal returns ERROR without crashing WS
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {"user_id": "u1", "kind": "unknown_kind"},
                })
                err_msg = ws.receive_json()
                assert err_msg["type"] == "ERROR"

                # 3. Disable ambient copilot -> suppresses even after cooldown
                ws.send_json({"type": "AMBIENT_COPILOT_TOGGLE", "payload": {"enabled": False}})
                ack = ws.receive_json()
                assert ack["type"] == "AMBIENT_COPILOT_STATUS"
                assert ack["payload"]["enabled"] is False

                clock.advance(500.0)
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u1",
                        "kind": "misconception_node_click",
                        "fingerprint": "misconception_node_click:Grad",
                        "target_id": "Grad",
                        "metrics": {"has_misconception": True},
                    },
                })
                # Re-enable and verify next signal passes
                ws.send_json({"type": "AMBIENT_COPILOT_TOGGLE", "payload": {"enabled": True}})
                ack2 = ws.receive_json()
                assert ack2["type"] == "AMBIENT_COPILOT_STATUS"
                assert ack2["payload"]["enabled"] is True

                # 4. Active stream suppression via _ACTIVE_LESSON_CANCELS
                ws_route._ACTIVE_LESSON_CANCELS["sess_obs"] = ws_route._CancelToken()
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u1",
                        "kind": "misconception_node_click",
                        "fingerprint": "misconception_node_click:Grad",
                        "target_id": "Grad",
                        "metrics": {"has_misconception": True},
                    },
                })
                ws_route._ACTIVE_LESSON_CANCELS.pop("sess_obs", None)

                # Now not streaming -> succeeds!
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u1",
                        "kind": "misconception_node_click",
                        "fingerprint": "misconception_node_click:Grad",
                        "target_id": "Grad",
                        "metrics": {"has_misconception": True},
                    },
                })
                obs2 = ws.receive_json()
                assert obs2["type"] == "IMPLICIT_OBSERVATION"
                assert obs2["payload"]["kind"] == "misconception_node_click"
                llm_spy.invoke.assert_not_called()
    finally:
        ws_route._ACTIVE_LESSON_CANCELS.pop("sess_obs", None)
        app.dependency_overrides.clear()


def test_coerce_snapshot_preserves_valid_siblings_when_one_field_is_dirty():
    dirty_cases = [
        {"reader": {"is_open": True, "page_number": 7, "highlighted_text": "Eigenvalue decomposition", "dwell_seconds": float("nan")}},
        {"reader": {"is_open": True, "page_number": 7, "highlighted_text": 987654}},
        {"reader": {"is_open": True, "page_number": 7, "highlighted_text": "Eigenvalue decomposition", "crop_box": [True, 1, 2, 3]}},
        {"subsection_idx": "not_an_int"},
        {"quiz": {"current_question_text": "What is det(A)?", "score": float("nan")}},
    ]
    for dirty_patch in dirty_cases:
        payload = {
            "depth_mode": "express",
            "active_tab": "graph",
            "reader": {"is_open": True, "page_number": 7, "highlighted_text": "Eigenvalue decomposition"},
            "graph": {"selected_node_id": "n1", "has_misconception": True},
            "quiz": {"total_questions": 3, "current_question_idx": 0, "current_question_text": "What is det(A)?"},
        }
        for k, v in dirty_patch.items():
            if isinstance(v, dict) and isinstance(payload.get(k), dict):
                payload[k] = {**payload[k], **v}
            else:
                payload[k] = v
        summary = summarize_telemetry_for_prompt(payload)
        assert "depth=express" in summary
        assert "tab=graph" in summary
        assert "reader=pdf p.7" in summary
        assert "MISCONCEPTION=true" in summary
        assert 'q="What is det(A)?"' in summary


def test_evaluate_signal_handles_inf_and_nan_metrics_without_overflow():
    clock = _FakeClock(4000.0)
    obs = TelemetryObserver(time_fn=clock)

    res1 = obs.evaluate_signal(
        "s_inf",
        {"kind": "quiz_answer_hesitation", "metrics": {"question_idx": float("inf"), "option_flips": 3}},
    )
    assert res1 is not None
    assert res1.target_id == "q_0"

    clock.advance(200.0)
    res2 = obs.evaluate_signal(
        "s_inf",
        {"kind": "quiz_answer_hesitation", "metrics": {"question_idx": 1, "option_flips": float("inf")}},
    )
    assert res2 is None

    res3 = obs.evaluate_signal(
        "s_inf",
        {"kind": "difficult_page_dwell", "metrics": {"page_number": float("-inf"), "dwell_seconds": float("nan")}},
    )
    assert res3 is None


def test_ws_respects_observer_ambient_copilot_when_unset(monkeypatch):
    clock = _FakeClock(15000.0)
    observer = TelemetryObserver(time_fn=clock)
    observer.set_ambient_copilot("sess_direct_off", False)
    monkeypatch.setattr(ws_route, "telemetry_observer", observer)

    mock_facade = MagicMock()
    mock_facade.get_user_language.return_value = "vi"
    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: mock_facade
    app.dependency_overrides[get_runtime_engine] = lambda: MagicMock()
    try:
        with TestClient(app) as client:
            with client.websocket_connect("/api/ws/session/sess_direct_off") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u1",
                        "kind": "misconception_node_click",
                        "fingerprint": "misconception_node_click:N1",
                        "target_id": "N1",
                        "metrics": {"has_misconception": True},
                    },
                })
                assert observer.get_session_stats("sess_direct_off")["observation_count"] == 0
    finally:
        app.dependency_overrides.clear()


def test_evaluate_signal_per_signal_ambient_copilot_suppression_and_isolation():
    clock = _FakeClock(20000.0)
    obs = TelemetryObserver(time_fn=clock)

    signals = [
        TelemetrySignal(
            user_id="u1",
            kind="quiz_answer_hesitation",
            fingerprint="fp_quiz",
            target_id="q_0",
            metrics={"answer_change_count": 5, "ambient_copilot_enabled": False},
        ),
        TelemetrySignal(
            user_id="u1",
            kind="misconception_node_click",
            fingerprint="fp_misc",
            target_id="Eigenvalue",
            metrics={"has_misconception": True, "ambient_copilot_enabled": False},
        ),
        TelemetrySignal(
            user_id="u1",
            kind="difficult_page_dwell",
            fingerprint="fp_dwell",
            target_id="page_3",
            metrics={"dwell_seconds": 60.0, "reader_open": True, "ambient_copilot_enabled": False},
        ),
    ]

    for idx, sig in enumerate(signals):
        sid = f"s_amb_{idx}"
        assert obs.evaluate_signal(sid, sig) is None
        assert obs.get_session_stats(sid)["observation_count"] == 0
        assert obs.is_ambient_copilot_enabled(sid) is True

        # Subsequent clean signal without ambient_copilot_enabled=False must succeed immediately
        clean_sig = sig.model_copy(
            update={"metrics": {k: v for k, v in sig.metrics.items() if k != "ambient_copilot_enabled"}}
        )
        emitted = obs.evaluate_signal(sid, clean_sig)
        assert emitted is not None
        assert emitted.kind == sig.kind
        assert obs.get_session_stats(sid)["observation_count"] == 1

    # Session disabled via set_ambient_copilot or kwarg cannot be re-enabled by metrics={"ambient_copilot_enabled": True}
    obs.set_ambient_copilot("s_locked_off", False)
    bypass_sig = TelemetrySignal(
        user_id="u1",
        kind="misconception_node_click",
        fingerprint="fp_bypass",
        target_id="NodeLock",
        metrics={"has_misconception": True, "ambient_copilot_enabled": True},
    )
    assert obs.evaluate_signal("s_locked_off", bypass_sig) is None
    assert obs.get_session_stats("s_locked_off")["observation_count"] == 0

    assert obs.evaluate_signal("s_kwarg_off", bypass_sig, ambient_copilot_enabled=False) is None
    assert obs.get_session_stats("s_kwarg_off")["observation_count"] == 0


def test_evaluate_signal_metrics_stream_and_thinking_suppression():
    clock = _FakeClock(25000.0)
    obs = TelemetryObserver(time_fn=clock)

    for flag in ("is_thinking", "is_lesson_streaming", "is_stream_active"):
        for idx, (kind, base_metrics) in enumerate(
            [
                ("quiz_answer_hesitation", {"answer_change_count": 4}),
                ("misconception_node_click", {"has_misconception": True}),
                ("difficult_page_dwell", {"dwell_seconds": 55.0, "reader_open": True}),
            ]
        ):
            sid = f"s_{flag}_{idx}"
            suppressed_sig = TelemetrySignal(
                user_id="u1",
                kind=kind,
                fingerprint=f"fp_{kind}_{idx}",
                target_id=f"tgt_{idx}",
                metrics={**base_metrics, flag: True},
            )
            assert obs.evaluate_signal(sid, suppressed_sig) is None
            assert obs.get_session_stats(sid)["observation_count"] == 0

            # Clean signal right afterward emits without cooldown having been consumed
            clean_sig = TelemetrySignal(
                user_id="u1",
                kind=kind,
                fingerprint=f"fp_{kind}_{idx}",
                target_id=f"tgt_{idx}",
                metrics=base_metrics,
            )
            emitted = obs.evaluate_signal(sid, clean_sig)
            assert emitted is not None
            assert emitted.kind == kind
            assert obs.get_session_stats(sid)["observation_count"] == 1


def test_telemetry_observer_and_pending_store_clear():
    from runtime.ui_action_bus import PendingUIActionStore

    obs = TelemetryObserver()
    obs.set_ambient_copilot("s1", False)
    assert obs.is_ambient_copilot_enabled("s1") is False
    obs.clear()
    assert obs.is_ambient_copilot_enabled("s1") is True
    assert obs.get_session_stats("s1")["observation_count"] == 0

    store = PendingUIActionStore()
    store.register(
        "s1",
        "u1",
        {"action_id": "uia_clear_1", "op": "delete_course", "params": {"course_id": "c1"}},
    )
    assert store.count_session("s1") == 1
    store.clear()
    assert store.count_session("s1") == 0


def test_ws_telemetry_signal_suppresses_metrics_and_top_level_thinking_independently(monkeypatch):
    clock = _FakeClock(30000.0)
    observer = TelemetryObserver(time_fn=clock)
    monkeypatch.setattr(ws_route, "telemetry_observer", observer)

    mock_facade = MagicMock()
    mock_facade.get_user_language.return_value = "en"
    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: mock_facade
    app.dependency_overrides[get_runtime_engine] = lambda: MagicMock()

    try:
        with TestClient(app) as client:
            with client.websocket_connect("/api/ws/session/sess_sup_reg") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"

                # 1. Per-signal ambient_copilot_enabled=False in metrics
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u1",
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": "fp_ws_1",
                        "target_id": "q_1",
                        "metrics": {"answer_change_count": 5, "ambient_copilot_enabled": False},
                    },
                })
                # 2. Per-signal is_thinking=True in metrics
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u1",
                        "kind": "misconception_node_click",
                        "fingerprint": "fp_ws_2",
                        "target_id": "Eigenvalue",
                        "metrics": {"has_misconception": True, "is_thinking": True},
                    },
                })
                # 3. Top-level is_thinking / is_lesson_streaming / is_stream_active on WS payload
                for flag in ("is_thinking", "is_lesson_streaming", "is_stream_active"):
                    ws.send_json({
                        "type": "TELEMETRY_SIGNAL",
                        "payload": {
                            "user_id": "u1",
                            "kind": "misconception_node_click",
                            "fingerprint": f"fp_ws_{flag}",
                            "target_id": "Gradient",
                            "metrics": {"has_misconception": True},
                            flag: True,
                        },
                    })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 1.0}})
                ack = ws.receive_json()
                assert ack["type"] == "SYNC_ACK"
                assert observer.get_session_stats("sess_sup_reg")["observation_count"] == 0
                assert "sess_sup_reg" not in ws_route._SESSION_AMBIENT_COPILOT

                # 4. Subsequent clean signal still emits (per-signal flag did not disable session)
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u1",
                        "kind": "misconception_node_click",
                        "fingerprint": "fp_ws_clean",
                        "target_id": "Eigenvalue",
                        "metrics": {"has_misconception": True},
                    },
                })
                obs_msg = ws.receive_json()
                assert obs_msg["type"] == "IMPLICIT_OBSERVATION"
                assert obs_msg["payload"]["kind"] == "misconception_node_click"
                assert observer.get_session_stats("sess_sup_reg")["observation_count"] == 1

                # 5. Session toggle disabled cannot be bypassed by metrics={"ambient_copilot_enabled": True}
                ws.send_json({"type": "AMBIENT_COPILOT_TOGGLE", "payload": {"enabled": False}})
                toggle_ack = ws.receive_json()
                assert toggle_ack["type"] == "AMBIENT_COPILOT_STATUS"
                assert toggle_ack["payload"]["enabled"] is False

                clock.advance(500.0)
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u1",
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": "fp_ws_bypass",
                        "target_id": "q_2",
                        "metrics": {"answer_change_count": 5, "ambient_copilot_enabled": True},
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 2.0}})
                ack2 = ws.receive_json()
                assert ack2["type"] == "SYNC_ACK"
                assert observer.get_session_stats("sess_sup_reg")["observation_count"] == 1
    finally:
        app.dependency_overrides.clear()


# ==============================================================================
# Tier 5 Adversarial Remediation Tests (GAP-04, GAP-08, GAP-11)
# ==============================================================================


def test_ws_telemetry_deep_merge_null_copilot_and_language_precedence(monkeypatch):
    """GAP-04: Partial telemetry preserves prior fields, null copilot doesn't disable, and en isn't shadowed by vi default."""
    clock = _FakeClock(40000.0)
    observer = TelemetryObserver(time_fn=clock)
    monkeypatch.setattr(ws_route, "telemetry_observer", observer)

    captured_reqs: list[object] = []
    mock_facade = MagicMock()
    mock_facade.get_user_language.return_value = "en"

    def _fake_stream_ask(req, cancel_event=None):
        captured_reqs.append(req)
        yield ApplicationEvent(kind=EventKind.FINAL, content="ok")

    mock_facade.stream_ask.side_effect = _fake_stream_ask

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: mock_facade
    app.dependency_overrides[get_runtime_engine] = lambda: MagicMock()

    try:
        with TestClient(app) as client:
            with client.websocket_connect("/api/ws/session/sess_gap04") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"

                # 1. Full initial snapshot + enable copilot
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_en",
                        "ambient_copilot_enabled": True,
                        "workspace_telemetry": {
                            "user_id": "u_en",
                            "language": "en",
                            "document_name": "linalg.pdf",
                            "active_tab": "scratchpad",
                            "reader": {"is_open": True, "page_number": 7, "highlighted_text": "Av = lv"},
                        },
                    },
                })
                # 2. Partial update with ambient_copilot_enabled=None
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_en",
                        "ambient_copilot_enabled": None,
                        "workspace_telemetry": {"active_tab": "quiz"},
                    },
                })
                # 3. Chat turn with partial reader patch must preserve document_name & reader.is_open
                ws.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "u_en",
                        "query": "Explain",
                        "workspace_telemetry": {"reader": {"page_number": 9}},
                    },
                })
                while True:
                    ev = ws.receive_json()
                    if ev["type"] == "CHAT_STREAM_EVENT" and ev["payload"]["kind"] == "final":
                        break

                assert observer.is_ambient_copilot_enabled("sess_gap04") is True
                assert len(captured_reqs) == 1
                merged_tel = captured_reqs[0].workspace_telemetry
                assert merged_tel["document_name"] == "linalg.pdf"
                assert merged_tel["active_tab"] == "quiz"
                assert merged_tel["reader"]["is_open"] is True
                assert merged_tel["reader"]["page_number"] == 9
                assert merged_tel["reader"]["highlighted_text"] == "Av = lv"
                assert merged_tel["language"] == "en"

                # 4. TELEMETRY_SIGNAL for en user omitting workspace_telemetry.language must emit English
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u_en",
                        "language": "en",
                        "ambient_copilot_enabled": None,
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": "fp_en_shadow",
                        "target_id": "q_0",
                        "metrics": {"option_flips": 3, "total_changes": 3},
                        "workspace_telemetry": {"active_tab": "quiz"},
                    },
                })
                obs = ws.receive_json()
                assert obs["type"] == "IMPLICIT_OBSERVATION"
                assert obs["payload"]["title"] == "Quick quiz hint"
    finally:
        app.dependency_overrides.clear()


def test_telemetry_observer_safe_bool_parses_stringified_booleans():
    """GAP-08: Stringified 'false'/'0'/'no'/'off' metrics must evaluate to False, not Python truthy."""
    clock = _FakeClock(50000.0)
    obs = TelemetryObserver(time_fn=clock)

    # 1. ambient_copilot_enabled="false" -> suppressed
    r1 = obs.evaluate_signal(
        "s_str",
        {
            "user_id": "u1",
            "kind": "misconception_node_click",
            "fingerprint": "fp_1",
            "target_id": "n1",
            "metrics": {"has_misconception": True, "ambient_copilot_enabled": "false"},
        },
    )
    assert r1 is None

    # 2. has_misconception="false" / "0" -> suppressed
    r2 = obs.evaluate_signal(
        "s_str",
        {
            "user_id": "u1",
            "kind": "misconception_node_click",
            "fingerprint": "fp_2",
            "target_id": "n1",
            "metrics": {"has_misconception": "false"},
        },
    )
    assert r2 is None

    # 3. is_thinking="false", is_graded="0" -> emits!
    r3 = obs.evaluate_signal(
        "s_str",
        {
            "user_id": "u1",
            "kind": "quiz_answer_hesitation",
            "fingerprint": "fp_3",
            "target_id": "q_0",
            "metrics": {"option_flips": 2, "is_thinking": "false", "is_graded": "0"},
        },
    )
    assert r3 is not None
    assert r3.kind == "quiz_answer_hesitation"

    # 4. difficult_page_dwell with is_paused="off", is_difficult="true", reader_open="yes" -> emits after cooldown!
    clock.advance(200.0)
    r4 = obs.evaluate_signal(
        "s_str",
        {
            "user_id": "u1",
            "kind": "difficult_page_dwell",
            "fingerprint": "fp_4",
            "target_id": "page_4",
            "metrics": {
                "dwell_seconds": 50,
                "is_paused": "off",
                "is_difficult": "true",
                "reader_open": "yes",
            },
        },
    )
    assert r4 is not None
    assert r4.kind == "difficult_page_dwell"


def test_parse_concept_list_handles_json_arrays_and_none_elements():
    """GAP-11: _parse_concept_list parses JSON array strings cleanly and ignores None items."""
    from runtime.engine import _parse_concept_list

    assert _parse_concept_list('["Matrix", "Eigenvalue", "Matrix"]') == ["Matrix", "Eigenvalue"]
    assert _parse_concept_list([None, "", "  ", "Matrix", None, "Eigenvalue"]) == [
        "Matrix",
        "Eigenvalue",
    ]
    assert _parse_concept_list("Matrix, Eigenvalue, ") == ["Matrix", "Eigenvalue"]
    assert _parse_concept_list(None) == []


def test_stage2_telemetry_summarizer_and_coerce_snapshot():
    from runtime.telemetry_observer import _coerce_snapshot

    # 1. Default Stage 2 fields are omitted from prompt summary
    default_snap = WorkspaceTelemetrySnapshot(course_id="c1")
    default_summary = summarize_telemetry_for_prompt(default_snap)
    assert "discipline=" not in default_summary
    assert "project=" not in default_summary
    assert "project_title=" not in default_summary

    # 2. Active Stage 2 discipline & project fields appear in prompt summary
    active_snap = WorkspaceTelemetrySnapshot(
        course_id="c1",
        discipline_category="humanities_law",
        project_enabled=True,
        project_frozen=False,
        project_title="Constitutional Case Brief",
    )
    active_summary = summarize_telemetry_for_prompt(active_snap)
    assert "discipline=humanities_law" in active_summary
    assert "project=on" in active_summary
    assert 'project_title="Constitutional Case Brief"' in active_summary

    # 3. Frozen project surfaces project=frozen
    frozen_snap = WorkspaceTelemetrySnapshot(
        course_id="c1",
        discipline_category="computer_science",
        project_enabled=False,
        project_frozen=True,
        project_title="Raft Lab",
    )
    frozen_summary = summarize_telemetry_for_prompt(frozen_snap)
    assert "discipline=computer_science" in frozen_summary
    assert "project=frozen" in frozen_summary
    assert "project=on" not in frozen_summary

    # 4. _coerce_snapshot preserves Stage 2 fields when sibling telemetry fields are dirty
    dirty_dict = {
        "course_id": "c_dirty",
        "discipline_category": "economics_finance",
        "project_enabled": True,
        "project_frozen": False,
        "project_title": "Macro Policy Model",
        "active_tab": "INVALID_TAB_SHOULD_SALVAGE",
        "reader": {"page_number": -99, "is_open": True},
    }
    coerced = _coerce_snapshot(dirty_dict)
    assert coerced is not None
    assert coerced.course_id == "c_dirty"
    assert coerced.discipline_category == "economics_finance"
    assert coerced.project_enabled is True
    assert coerced.project_frozen is False
    assert coerced.project_title == "Macro Policy Model"
    assert coerced.reader.is_open is True

    # 5. Whitespace-only discipline_category / project_title never emit malformed tags
    ws_inactive = WorkspaceTelemetrySnapshot(
        course_id="c_ws",
        discipline_category="   \t ",
        project_enabled=False,
        project_frozen=False,
        project_title=" \n\t ",
    )
    ws_inactive_summary = summarize_telemetry_for_prompt(ws_inactive)
    assert "discipline=" not in ws_inactive_summary
    assert "project=" not in ws_inactive_summary
    assert "project_title=" not in ws_inactive_summary

    ws_active = WorkspaceTelemetrySnapshot(
        course_id="c_ws",
        discipline_category="   ",
        project_enabled=True,
        project_frozen=False,
        project_title=" \n ",
    )
    ws_active_summary = summarize_telemetry_for_prompt(ws_active)
    assert "discipline=" not in ws_active_summary
    assert "project=on" in ws_active_summary
    assert "project_title=" not in ws_active_summary


def test_stage3_project_studio_telemetry_and_coerce_snapshot():
    from runtime.telemetry_observer import _coerce_snapshot

    snap = WorkspaceTelemetrySnapshot(
        course_id="c_proj",
        active_tab="project",
        project_enabled=True,
        project_studio=ProjectStudioTelemetry(
            active_milestone_id="ms_1",
            active_milestone_status="in_progress",
            active_deliverable_id="del_1",
            draft_char_count=256,
            submission_count=2,
            pinned_blocks_count=4,
            unmet_criteria_count=1,
            linked_chapter="Chapter 3",
        ),
    )
    assert snap.active_tab == "project"
    assert snap.project_studio is not None
    assert snap.project_studio.pinned_blocks_count == 4

    # _coerce_snapshot preserves project_studio when sibling fields fail validation
    dirty = {
        "course_id": "c_proj",
        "active_tab": "project",
        "reader": {"page_number": -10, "is_open": True},
        "project_studio": {
            "active_milestone_id": "ms_2",
            "active_milestone_status": "submitted",
            "draft_char_count": -5,
            "submission_count": 3,
            "pinned_blocks_count": 2,
            "unmet_criteria_count": 1,
            "linked_chapter": "Chapter 4",
        },
    }
    coerced = _coerce_snapshot(dirty)
    assert coerced is not None
    assert coerced.active_tab == "project"
    assert coerced.reader.is_open is True
    assert coerced.project_studio is not None
    assert coerced.project_studio.active_milestone_id == "ms_2"
    assert coerced.project_studio.draft_char_count == 0
    assert coerced.project_studio.submission_count == 3
    assert coerced.project_studio.pinned_blocks_count == 2
    assert coerced.project_studio.linked_chapter == "Chapter 4"

