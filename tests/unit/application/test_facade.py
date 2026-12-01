from unittest.mock import MagicMock
import pytest

from agents.critic_agent import CriticAgent
from application.contracts import (
    GradeQuizRequest,
    IngestDocumentRequest,
    LessonRequest,
    QuestionRequest,
    QuizRequest,
    ResumeLessonRequest,
)
from application.events import ApplicationEvent, EventKind
from application.exceptions import InvalidModeError, OperationFailedError, ValidationError
from application.facade import LearningApplication
from core import schemas
from core.schemas import AgentMessage, AgentTask, BlackboardState


class FakeEngine:
    def __init__(self, qa_result="answer", stream_events=None, error=None):
        self.qa_result = qa_result
        self.stream_events = stream_events or [
            {"type": "status", "message": "start"},
            {"type": "chunk", "content": "hello"},
            {"type": "final", "content": "done"},
        ]
        self.error = error
        self.calls = []

    def process_action(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        if kwargs.get("action_mode") == "LEARNING":
            return iter(self.stream_events)
        return self.qa_result

    def get_lesson_quiz(self, file_name, section):
        return ([{"question": "What is X?"}], None)

    def grade_lesson_quiz(self, quiz, answers, user_id="guest_01"):
        return {"grading_result": {"score": 1.0, "correct_count": 1, "total_count": 1}}

    def get_source_briefing(self, file_name):
        return ({"synopsis": "s", "key_themes": ["k"], "podcast_script": "p"}, None)


class FakeVectorStore:
    def __init__(self):
        self.calls = []

    def list_sources(self):
        return ["a.md", "b.md"]

    def get_section_questions(self, parent_id):
        return [f"question:{parent_id}"]

    def delete_source(self, name):
        self.calls.append(("delete_source", name))

    def delete_user_history(self, user_id):
        self.calls.append(("delete_user_history", user_id))


class FakeGraphStore:
    def __init__(self):
        self.calls = []

    def get_table_of_contents(self, name):
        return {"Chapter": ["Section"]}

    def get_file_learning_progress(self, user_id, name):
        return {"total": 4, "learned": 1, "percent": 25}

    def get_global_visual_graph(self, user_id, name):
        return {"nodes": [{"id": "A"}], "edges": []}

    def get_chapter_visual_graph(self, user_id, name, chapter):
        return {"nodes": [{"id": chapter}], "edges": []}

    def get_history_by_section(self, user_id, name, section, limit=50):
        return [{"query": "q", "answer": "a"}]

    def mark_concept_as_learned(self, concept, user):
        self.calls.append(("learn", concept, user))

    def delete_source(self, name):
        self.calls.append(("delete_source", name))

    def delete_table_of_contents(self, name):
        self.calls.append(("delete_toc", name))

    def reset_user_data(self, user):
        self.calls.append(("reset_user", user))


def make_app(*, engine=None, ingestion=None, vector_store=None, graph_store=None):
    return LearningApplication(
        ingestion=ingestion or MagicMock(),
        runtime_engine=engine or FakeEngine(),
        vector_store=vector_store or FakeVectorStore(),
        graph_store=graph_store or FakeGraphStore(),
    )


def test_qa_delegation_normalization_and_validation():
    engine = FakeEngine(qa_result="hello")
    app = make_app(engine=engine)
    result = app.ask(QuestionRequest("u", "q", "global_qa"))
    assert result.content == "hello"
    assert engine.calls[0]["action_mode"] == "GLOBAL_QA"

    dict_app = make_app(engine=FakeEngine(qa_result={"answer": "a", "sources": ["s"]}))
    dict_res = dict_app.ask(QuestionRequest("u", "q", "GLOBAL_QA"))
    assert dict_res.content == "a"
    assert dict_res.metadata["sources"] == ["s"]

    with pytest.raises(ValidationError):
        app.ask(QuestionRequest("u", "q", "LOCAL_QA"))
    with pytest.raises(ValidationError):
        app.ask(QuestionRequest("u", " ", "GLOBAL_QA"))
    with pytest.raises(InvalidModeError):
        app.ask(QuestionRequest("u", "q", "LEARNING"))

    failing_app = make_app(engine=FakeEngine(error=RuntimeError("secret")))
    with pytest.raises(OperationFailedError) as exc_info:
        failing_app.ask(QuestionRequest("u", "q", "GLOBAL_QA"))
    assert isinstance(exc_info.value.__cause__, RuntimeError)


def test_lesson_streaming_and_validation():
    engine = FakeEngine()
    app = make_app(engine=engine)
    req = LessonRequest("u", "f", "s", {"step_id": "1"})
    events = list(app.stream_lesson(req))
    assert [e.kind for e in events] == [EventKind.STATUS, EventKind.CHUNK, EventKind.FINAL]
    assert engine.calls[0]["action_mode"] == "LEARNING"

    failing_app = make_app(engine=FakeEngine(error=RuntimeError("boom")))
    err_event = list(failing_app.stream_lesson(req))[0]
    assert err_event.kind is EventKind.ERROR
    assert err_event.payload["exception_type"] == "RuntimeError"

    with pytest.raises(ValidationError):
        list(app.stream_lesson(LessonRequest("u", "", "s", {})))


def test_assessment_and_briefing():
    app = make_app()
    quiz_view = app.generate_quiz(QuizRequest("u", "f", "s"))
    assert len(quiz_view.questions) == 1

    grade_view = app.grade_quiz(GradeQuizRequest("u", [{"question": "q"}], {"0": 0}))
    assert grade_view.score == 1.0
    assert grade_view.correct == 1

    briefing = app.generate_briefing("f")
    assert briefing.synopsis == "s"
    assert briefing.key_themes == ["k"]

    with pytest.raises(ValidationError):
        app.generate_quiz(QuizRequest("u", "", "s"))
    with pytest.raises(ValidationError):
        app.grade_quiz(GradeQuizRequest("u", [], {}))
    with pytest.raises(ValidationError):
        app.generate_briefing("  ")


def test_library_operations_and_validation():
    vector_store = FakeVectorStore()
    graph_store = FakeGraphStore()
    ingestion = MagicMock()
    ingestion.ingest.return_value = [ApplicationEvent(kind=EventKind.FINAL, message="Done")]
    app = make_app(ingestion=ingestion, vector_store=vector_store, graph_store=graph_store)

    ingest_req = IngestDocumentRequest(content="# Doc", file_name="a.md")
    assert list(app.ingest(ingest_req))[0].kind is EventKind.FINAL
    ingestion.ingest.assert_called_once_with(ingest_req)

    assert [d.file_name for d in app.list_documents()] == ["a.md", "b.md"]
    assert app.get_curriculum("a.md").table_of_contents["Chapter"] == ["Section"]
    assert app.get_progress("u", "a.md").percent == 25.0
    assert app.get_graph("u", "a.md").nodes[0]["id"] == "A"
    assert app.get_graph("u", "a.md", "C").nodes[0]["id"] == "C"
    assert app.get_section_history("u", "a.md", "S")[0].answer == "a"
    assert app.get_section_questions("p") == ["question:p"]

    app.mark_concept_learned("u", "A")
    app.delete_document("a.md")
    app.reset_user("u")
    assert ("learn", "A", "u") in graph_store.calls
    assert ("delete_toc", "a.md") in graph_store.calls
    assert ("delete_user_history", "u") in vector_store.calls

    for invalid_op in (
        lambda: app.get_curriculum(""),
        lambda: app.get_progress("u", " "),
        lambda: app.get_section_questions(""),
        lambda: app.reset_user(""),
    ):
        with pytest.raises(ValidationError):
            invalid_op()


def test_critic_agent_marks_failed_agent_as_fail():
    critic = CriticAgent()

    bb = BlackboardState()
    bb.agent_messages.append(
        AgentMessage(
            agent_name="concept",
            role="Concept Expert",
            content="Agent concept failed: API rate limit exceeded",
            metadata={"error": "Rate limit"},
        )
    )
    result = critic.run(AgentTask(task_id="critic_step_1", agent_name="critic", instruction="Review concept"), bb)
    report = result.message.metadata["critic_report"]
    assert report["status"] == "fail"
    assert "Agent execution failed" in report["issues"][0]
    assert result.message.needs_revision is True

    bb2 = BlackboardState()
    bb2.agent_messages.append(
        AgentMessage(
            agent_name="math",
            role="Math Expert",
            content="MathAgent failed: Remote disconnected",
        )
    )
    result2 = critic.run(AgentTask(task_id="critic_step_2", agent_name="critic", instruction="Review math"), bb2)
    assert result2.message.metadata["critic_report"]["status"] == "fail"
    assert result2.message.needs_revision is True


def test_synthesize_lesson_notes_excludes_orchestration_messages():
    from runtime.agent_runtime import MultiAgentRuntime

    bb = BlackboardState()
    bb.agent_messages = [
        AgentMessage(agent_name="supervisor", role="Runtime Supervisor", content="Selected LEARNING"),
        AgentMessage(agent_name="planner", role="Pedagogical Planner", content="Planned path"),
        AgentMessage(agent_name="graph", role="GraphRAG Context Agent", content="Graph context"),
        AgentMessage(agent_name="memory", role="Learner Memory Agent", content="Memory context"),
        AgentMessage(agent_name="professor", role="Socratic Professor", content="Core intuition here."),
        AgentMessage(agent_name="professor", role="Socratic Professor", content="Side branch raw text.", metadata={"frame_type": "side"}),
        AgentMessage(agent_name="critic", role="Critic and Verifier", content="Critic pass"),
    ]
    synthesized = MultiAgentRuntime._synthesize_lesson_notes(bb)
    assert "Core intuition here." in synthesized
    assert "Side branch raw text." not in synthesized
    assert "Selected LEARNING" not in synthesized
    assert "Planned path" not in synthesized
    assert "Graph context" not in synthesized


def test_schemas_and_runtime_clean_without_legacy_shims():
    from agents import ProfessorAgent
    from runtime.engine import RuntimeEngine

    assert ProfessorAgent is not None
    assert not hasattr(schemas, "AgentClaim")
    assert not hasattr(schemas, "QueueState")
    assert not hasattr(schemas, "QAResponse")
    assert not hasattr(RuntimeEngine, "orchestrator")
    assert not hasattr(RuntimeEngine, "save_learning_turn")


def test_critic_3_modes_and_runtime_loops():
    from agents.base import BaseAgent
    from runtime.agent_runtime import MultiAgentRuntime

    # 1. Supplement mode when unlearned prerequisite is omitted by ProfessorAgent
    class StubProfessorSupplement(BaseAgent):
        name = "professor"
        role = "Socratic Professor"

        def run(self, task, blackboard):
            if task.metadata.get("mode") == "supplement":
                return self._build_result(
                    task,
                    "### 💡 Bổ trợ & Bắc cầu kiến thức\nDerivative measures rate of change.",
                    confidence=0.9,
                    metadata={"mode": "supplement"},
                )
            return self._build_result(
                task,
                "Gradient descent optimizes loss.",
                confidence=0.8,
                metadata={"lesson_complete": True},
            )

    class StubGraphDB:
        def __init__(self):
            self.marked = []

        def get_learned_prerequisites(self, concept, user_id="guest_01"):
            return []

        def get_unlearned_prerequisites(self, concept, user_id="guest_01"):
            return ["Derivative"]

        def mark_concept_as_learned(self, concept, user_id="guest_01"):
            self.marked.append((concept, user_id))

    rt = MultiAgentRuntime(critic_enabled=True, stream_agent_outputs=True, graph_db=StubGraphDB())
    rt.agents["professor"] = StubProfessorSupplement()
    events = list(
        rt.execute_learning(
            user_id="u1",
            target_file="book.md",
            target_section="Optimization",
            step_data={"step_title": "GD", "main_entities": ["GD"]},
            macro_context="Gradient descent uses derivatives.",
        )
    )
    critic_events = [e for e in events if e.get("type") == "critic_report"]
    assert critic_events[0]["status"] == "needs_revision"
    assert critic_events[0]["action"] == "supplement"
    final_events = [e for e in events if e.get("type") == "final"]
    assert "Gradient descent optimizes loss." in final_events[0]["content"]
    assert "💡 Bổ trợ & Bắc cầu kiến thức" in final_events[0]["content"]

    # 2. Replace mode on hallucination + Retry on fail
    class StubHallucinatingProfessor(BaseAgent):
        name = "professor"
        role = "Socratic Professor"

        def run(self, task, blackboard):
            if task.metadata.get("mode") == "replace":
                return self._build_result(task, "Grounded derivation: f'(x) = 2x.", confidence=0.9)
            return self._build_result(
                task,
                "Wrong hallucinated proof.",
                needs_revision=True,
                metadata={"hallucination": True, "revised_instruction": "Fix proof.", "lesson_complete": True},
            )

    class FailingOnceProfessor(BaseAgent):
        name = "professor"
        role = "Socratic Professor"

        def __init__(self):
            super().__init__()
            self.calls = 0

        def run(self, task, blackboard):
            self.calls += 1
            if task.metadata.get("mode") == "retry":
                return self._build_result(task, "Recovered clean explanation.", confidence=0.9)
            return self._build_result(task, "Agent professor failed: timeout", success=False, error="timeout")

    rt2 = MultiAgentRuntime(critic_enabled=True, stream_agent_outputs=True)
    rt2.agents["professor"] = StubHallucinatingProfessor()
    events2 = list(
        rt2.execute_learning(
            user_id="u1",
            target_file="book.md",
            target_section="Calculus",
            step_data={"step_title": "Derivatives"},
            macro_context="f(x)=x^2 => f'(x)=2x.",
        )
    )
    final_text2 = [e for e in events2 if e.get("type") == "final"][0]["content"]
    assert "Grounded derivation: f'(x) = 2x." in final_text2
    assert "Wrong hallucinated proof." not in final_text2

    rt3 = MultiAgentRuntime(critic_enabled=True, stream_agent_outputs=True)
    rt3.agents["professor"] = FailingOnceProfessor()
    events3 = list(
        rt3.execute_learning(
            user_id="u1",
            target_file="book.md",
            target_section="Calculus",
            step_data={"step_title": "Derivatives"},
            macro_context="f(x)=x^2 => f'(x)=2x.",
        )
    )
    assert any(e.get("type") == "critic_report" and e.get("action") == "retry" for e in events3)
    assert "Recovered clean explanation." in [e for e in events3 if e.get("type") == "final"][0]["content"]


def test_open_world_prerequisite_skip_and_chat_mastery_sync():
    from agents.base import BaseAgent
    from runtime.agent_runtime import MultiAgentRuntime
    from runtime.engine import RuntimeEngine

    class StubProfessor(BaseAgent):
        name = "professor"
        role = "Socratic Professor"

        def run(self, task, blackboard):
            return self._build_result(task, "Main concept explanation.", confidence=0.85, metadata={"lesson_complete": True})

    class StubGraphDB:
        def __init__(self):
            self.marked = []

        def get_learned_prerequisites(self, concept, user_id="guest_01"):
            return []

        def get_unlearned_prerequisites(self, concept, user_id="guest_01"):
            return ["Linear Algebra"]

        def mark_concept_as_learned(self, concept, user_id="guest_01"):
            self.marked.append((concept, user_id))

        def get_recent_history(self, user_id, limit=5):
            return []

        def get_graph_context(self, anchor_nodes, search_mode="semi_search"):
            return []

        def save_chat_turn(self, **kwargs):
            pass

    class StubVectorDB:
        def search_semantic_memory(self, user_id, query, limit=5):
            return []

        def search_candidates_and_fetch_parent(self, **kwargs):
            return [{"page_content": "SVD decomposes matrices.", "metadata": {"matched_knowledge": "SVD", "anchor_nodes": "SVD"}}]

        def upsert_user_memory(self, *args, **kwargs):
            pass

        def get_section_exact(self, target_file, target_section):
            return [
                {
                    "page_content": "Real section body",
                    "metadata": {"type": "section_anchor", "section": "Sec 1", "parent_id": "p1", "main_entities": "SVD"},
                },
                {
                    "page_content": "",
                    "metadata": {"type": "curriculum_group", "section": "Sec 1"},
                },
            ]

        def get_curriculum_groups(self, target_file, target_section):
            return [{"step_id": "s1", "step_title": "Step 1", "required_agents": ["professor"]}]

        def get_section_questions(self, parent_id):
            return ["What is SVD?"]

    class StubSupportAgent:
        def route_and_answer(self, **kwargs):
            return {"action": "answer", "response": "Great answer!", "verified_concepts": ["Linear Algebra"]}

        def summarize_turn(self, query, answer):
            return "- Verified Linear Algebra"

    graph_db = StubGraphDB()
    rt = MultiAgentRuntime(critic_enabled=True, graph_db=graph_db)
    rt.agents["professor"] = StubProfessor()
    events = list(
        rt.execute_learning(
            user_id="u1",
            target_file="book.md",
            target_section="SVD",
            step_data={"step_title": "SVD", "main_entities": ["SVD"]},
            macro_context="SVD uses Linear Algebra.",
            prerequisite_mode="skip",
        )
    )
    assert ("Linear Algebra", "u1") in graph_db.marked
    assert not any(e.get("action") == "supplement" for e in events if e.get("type") == "critic_report")

    graph_db2 = StubGraphDB()
    engine = RuntimeEngine(
        multi_agent_runtime=rt,
        vector_db=StubVectorDB(),
        graph_db=graph_db2,
        support_agent=StubSupportAgent(),
    )
    app = make_app(engine=engine, vector_store=StubVectorDB(), graph_store=graph_db2)
    ans = app.ask(QuestionRequest("u1", "I already know Linear Algebra from university", "LOCAL_QA", "book.md", "Sec 1"))
    assert ans.content == "Great answer!"
    assert ans.metadata["verified_concepts"] == ["Linear Algebra"]
    assert ("Linear Algebra", "u1") in graph_db2.marked

    sec_details = app.get_section_details("u1", "book.md", "Sec 1")
    assert len(sec_details) == 1
    assert sec_details[0]["questions"] == ["What is SVD?"]
    assert sec_details[0]["unlearned_prerequisites"] == ["Linear Algebra"]

    prereq_info = app.inspect_prerequisites("u1", "book.md", "Sec 1")
    assert prereq_info["unlearned_prerequisites"] == ["Linear Algebra"]

    marked = app.mark_concepts_learned("u1", ["Eigenvalues"])
    assert marked == ["Eigenvalues"]
    assert ("Eigenvalues", "u1") in graph_db2.marked


class _InMemorySocraticGraphDB:
    """In-memory graph mock simulating Neo4j Tri-Graph persistence across restarts."""

    def __init__(self):
        self.learned = []
        self.misconceptions = {}
        self.sessions = {}

    def get_learned_prerequisites(self, concept, user_id="guest_01"):
        return []

    def get_unlearned_prerequisites(self, concept, user_id="guest_01"):
        return []

    def mark_concept_as_learned(self, concept, user_id="guest_01"):
        self.misconceptions.pop((user_id, concept), None)
        self.learned.append((concept, user_id))

    def mark_concept_misconception(self, concept, detail, user_id="guest_01"):
        self.misconceptions[(user_id, concept)] = detail

    def save_lesson_session(self, user_id, file_name, section_title, session_data, paused_concept=""):
        key = (user_id, file_name, section_title)
        self.sessions[key] = {**session_data, "paused_concept": paused_concept}

    def get_lesson_session(self, user_id, file_name, section_title):
        return self.sessions.get((user_id, file_name, section_title))

    def clear_lesson_session(self, user_id, file_name, section_title):
        self.sessions.pop((user_id, file_name, section_title), None)

    def save_chat_turn(self, **kwargs):
        pass


def test_graph_native_socratic_checkpoint_pause_and_resume():
    from agents.base import BaseAgent
    from runtime.agent_runtime import MultiAgentRuntime

    class StubProfessorSocratic(BaseAgent):
        name = "professor"
        role = "Socratic Professor"

        def run(self, task, blackboard):
            beat_idx = int((task.metadata or {}).get("beat_idx", 0) or 0)
            if beat_idx == 0:
                return self._build_result(
                    task,
                    "Gradient Descent steps opposite to the gradient.",
                    confidence=0.9,
                    metadata={"checkpoint": {"question": "Why negative gradient?", "concept": "Gradient Descent"}},
                )
            return self._build_result(
                task,
                f"Numerical example ({task.instruction})",
                confidence=0.9,
                metadata={"lesson_complete": True},
            )

    graph_db = _InMemorySocraticGraphDB()
    rt = MultiAgentRuntime(critic_enabled=False, stream_agent_outputs=True, graph_db=graph_db)
    rt.agents["professor"] = StubProfessorSocratic()

    pause_events = list(
        rt.execute_learning(
            user_id="u1",
            target_file="opt.md",
            target_section="Optimization",
            step_data={"step_title": "Gradient Descent", "main_entities": ["Gradient Descent"]},
            macro_context="Gradient descent minimizes loss functions iteratively.",
            interactive_checkpoints=True,
        )
    )
    ckpts = [e for e in pause_events if e.get("type") == "socratic_checkpoint"]
    assert len(ckpts) == 1
    assert ckpts[0]["session"]["current_step_idx"] == 1
    assert ckpts[0]["session"]["total_steps"] == 2
    assert not any(e.get("type") == "final" for e in pause_events)
    assert graph_db.get_lesson_session("u1", "opt.md", "Optimization") is not None

    # Simulate process restart: brand-new MultiAgentRuntime with empty RAM state
    rt_restarted = MultiAgentRuntime(critic_enabled=False, stream_agent_outputs=True, graph_db=graph_db)
    rt_restarted.agents["professor"] = StubProfessorSocratic()

    resume_events = list(
        rt_restarted.resume_learning(
            user_id="u1",
            target_file="opt.md",
            target_section="Optimization",
            student_reply="Nó đi ngược chiều đạo hàm để tìm cực tiểu hàm mất mát.",
            action="answer",
        )
    )
    finals = [e for e in resume_events if e.get("type") == "final"]
    assert len(finals) == 1
    assert "Gradient Descent steps opposite to the gradient." in finals[0]["content"]
    assert "Numerical example" in finals[0]["content"]
    assert ("Gradient Descent", "u1") in graph_db.learned
    assert graph_db.get_lesson_session("u1", "opt.md", "Optimization") is None


def test_socratic_resume_misconception_records_graph_and_remediates():
    from agents.base import BaseAgent
    from runtime.agent_runtime import MultiAgentRuntime

    class StubProfessorRemediate(BaseAgent):
        name = "professor"
        role = "Socratic Professor"

        def run(self, task, blackboard):
            beat_idx = int((task.metadata or {}).get("beat_idx", 0) or 0)
            if beat_idx == 0:
                return self._build_result(task, "Backpropagation applies the chain rule backwards.", confidence=0.9)
            return self._build_result(
                task,
                f"Worked trace: {task.instruction}",
                confidence=0.9,
                metadata={"lesson_complete": True},
            )

    graph_db = _InMemorySocraticGraphDB()
    rt = MultiAgentRuntime(critic_enabled=False, stream_agent_outputs=True, graph_db=graph_db)
    rt.agents["professor"] = StubProfessorRemediate()

    list(
        rt.execute_learning(
            user_id="u1",
            target_file="dl.md",
            target_section="Backprop",
            step_data={"step_title": "Backprop", "main_entities": ["Backprop"]},
            macro_context="Backprop computes layer gradients via chain rule.",
            interactive_checkpoints=True,
        )
    )

    rt2 = MultiAgentRuntime(critic_enabled=False, stream_agent_outputs=True, graph_db=graph_db)
    rt2.agents["professor"] = StubProfessorRemediate()
    resumed = list(
        rt2.resume_learning(
            user_id="u1",
            target_file="dl.md",
            target_section="Backprop",
            student_reply="em không hiểu tại sao lại nhân đạo hàm ngược",
            action="answer",
        )
    )
    assert ("u1", "Backprop") in graph_db.misconceptions
    assert ("Backprop", "u1") not in graph_db.learned
    assert any("🎯 Gỡ rối tư duy" in (e.get("content") or "") for e in resumed)
    final_content = [e for e in resumed if e.get("type") == "final"][0]["content"]
    assert "🎯 Gỡ rối tư duy" in final_content
    assert "Address learner misconception on 'Backprop'" in final_content
    assert graph_db.get_lesson_session("u1", "dl.md", "Backprop") is None


def test_facade_active_session_restore_and_resume_validation():
    from runtime.agent_runtime import MultiAgentRuntime
    from runtime.engine import RuntimeEngine

    graph_db = _InMemorySocraticGraphDB()
    bb = BlackboardState(user_id="u1", target_file="book.md", target_section="Sec 1")
    bb.agent_messages = [
        AgentMessage(agent_name="supervisor", role="Supervisor", content="LEARNING"),
        AgentMessage(agent_name="concept", role="Concept Expert", content="Restored concept lecture."),
    ]
    graph_db.save_lesson_session(
        user_id="u1",
        file_name="book.md",
        section_title="Sec 1",
        session_data={
            "session_id": "sess_1",
            "status": "WAITING_SOCRATIC",
            "current_step_idx": 1,
            "total_steps": 2,
            "paused_agent": "concept",
            "next_agent": "example",
            "pending_question": "What did we learn?",
            "blackboard_json": bb.model_dump_json(),
            "step_data_json": "{}",
        },
        paused_concept="SVD",
    )

    rt = MultiAgentRuntime(critic_enabled=False, graph_db=graph_db)
    engine = RuntimeEngine(multi_agent_runtime=rt, graph_db=graph_db)
    app = make_app(engine=engine, graph_store=graph_db)

    active = app.get_active_session("u1", "book.md", "Sec 1")
    assert active is not None
    assert active["paused_concept"] == "SVD"
    assert len(active["restored_messages"]) == 1
    assert active["restored_messages"][0]["content"] == "Restored concept lecture."

    with pytest.raises(ValidationError):
        list(app.resume_lesson(ResumeLessonRequest("u1", "book.md", "Sec 1", action="invalid_action")))

    app.clear_active_session("u1", "book.md", "Sec 1")
    assert app.get_active_session("u1", "book.md", "Sec 1") is None


def test_support_agent_invokes_llm_without_provider_specific_max_tokens():
    from runtime.engine import SupportAgent

    captured = {}

    class StrictGeminiLikeLLM:
        def invoke(self, messages, **kwargs):
            captured["messages"] = messages
            captured["kwargs"] = kwargs
            if "max_tokens" in kwargs:
                raise ValueError("Extra inputs are not permitted: max_tokens")
            return MagicMock(content='{"action": "answer", "response": "Chào em!", "verified_concepts": []}')

    agent = SupportAgent(llm=StrictGeminiLikeLLM())
    result = agent.route_and_answer(query="Hello", semantic_memory=[], recent_history=[])
    assert result["action"] == "answer"
    assert result["response"] == "Chào em!"
    assert "max_tokens" not in captured["kwargs"]


def test_reset_user_clears_in_memory_runtime_sessions():
    from runtime.agent_runtime import MultiAgentRuntime
    from runtime.engine import RuntimeEngine
    from runtime.sleep_consolidator import SleepTimeConsolidator

    class _ResettableGraphDB(_InMemorySocraticGraphDB):
        def reset_user_data(self, user_id: str = "guest_01"):
            for k in [key for key in list(self.sessions.keys()) if key[0] == user_id]:
                self.sessions.pop(k, None)

    graph_db = _ResettableGraphDB()
    consolidator = SleepTimeConsolidator(graph_db=graph_db, debounce_seconds=30.0)
    rt = MultiAgentRuntime(critic_enabled=False, graph_db=graph_db, sleep_consolidator=consolidator)
    engine = RuntimeEngine(multi_agent_runtime=rt, graph_db=graph_db)
    app = make_app(engine=engine, graph_store=graph_db)

    # Seed in-memory _local_sessions for u1 and u2, clear graph_db entry for u1 to simulate partial reset
    rt._save_session(
        user_id="u1",
        target_file="course::c1",
        target_section="Attention",
        session_data={"session_id": "s1", "status": "WAITING_SOCRATIC"},
    )
    rt._save_session(
        user_id="u2",
        target_file="course::c1",
        target_section="Attention",
        session_data={"session_id": "s2", "status": "WAITING_SOCRATIC"},
    )
    consolidator.schedule(user_id="u1", target_file="course::c1", current_section="Attention", reason="test")
    consolidator.schedule(user_id="u2", target_file="course::c1", current_section="Attention", reason="test")
    graph_db.sessions.pop(("u1", "course::c1", "Attention"), None)

    # Without the fix, RAM fallback still returns s1 even though graph_db is empty
    assert app.get_active_session("u1", "course::c1", "Attention") is not None

    app.reset_user("u1")
    try:
        assert app.get_active_session("u1", "course::c1", "Attention") is None
        assert ("u1", "course::c1") not in consolidator._timers
        # Other users remain isolated
        assert app.get_active_session("u2", "course::c1", "Attention") is not None
        assert ("u2", "course::c1") in consolidator._timers
    finally:
        consolidator.cancel_pending()

