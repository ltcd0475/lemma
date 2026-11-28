"""Unit tests for cross-day chat history endpoint, scoping, and Neo4j call-stack restoration."""

import json
from unittest.mock import MagicMock
from starlette.testclient import TestClient

from api.app import create_app
from api.dependencies import get_learning_app
from application.contracts import QuizRequest
from application.facade import LearningApplication
from core.schemas import BlackboardState, PedagogicalStackFrame
from database.semantic_dag import Neo4jManager


def _make_offline_dag() -> Neo4jManager:
    dag = Neo4jManager.__new__(Neo4jManager)
    dag.driver = None
    dag.is_connected = False
    dag._memory_sessions = {}
    dag._memory_misconceptions = {}
    dag._memory_concepts = {}
    dag._memory_edges = []
    dag._memory_learned = {}
    dag._memory_profiles = {}
    dag._memory_handovers = {}
    dag._memory_bridges = {}
    dag._memory_tocs = {}
    dag._memory_turns = {}
    return dag


def test_offline_chat_history_scoping_and_lecture_detection():
    dag = _make_offline_dag()
    dag.save_chat_turn(
        user_id="u1",
        turn_id="t_global_doc",
        query="Tóm tắt cả sách Đại số?",
        raw_answer="Sách gồm không gian vector và ánh xạ tuyến tính.",
        summary="- Tổng quan sách",
        target_file="linear.pdf",
        target_section="",
    )
    dag.save_chat_turn(
        user_id="u1",
        turn_id="t_sec1",
        query="Độc lập tuyến tính là gì?",
        raw_answer="Hệ chỉ có nghiệm tầm thường c_i = 0.",
        summary="- ĐLTT",
        target_file="linear.pdf",
        target_section="1.1 Độc lập tuyến tính",
    )
    dag.save_chat_turn(
        user_id="u1",
        turn_id="t_lec1",
        query="Learn 1.1 Độc lập tuyến tính_0",
        raw_answer="Bài giảng chi tiết mục 1.1",
        summary="[LECTURE] ProfessorAgent lesson completed: 1.1 Độc lập tuyến tính",
        target_file="linear.pdf",
        target_section="1.1 Độc lập tuyến tính",
    )
    dag.save_chat_turn(
        user_id="u1",
        turn_id="t_sec2",
        query="Số chiều là gì?",
        raw_answer="Số vector trong cơ sở.",
        summary="- Số chiều",
        target_file="linear.pdf",
        target_section="1.2 Cơ sở và số chiều",
    )
    dag.save_chat_turn(
        user_id="u1",
        turn_id="t_other_doc",
        query="Đạo hàm là gì?",
        raw_answer="Giới hạn tỉ số số gia.",
        summary="- Đạo hàm",
        target_file="calculus.pdf",
        target_section="2.1 Đạo hàm",
    )

    facade = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=MagicMock(),
        vector_store=MagicMock(),
        graph_store=dag,
    )

    sec1_turns = facade.get_chat_history("u1", "linear.pdf", "1.1 Độc lập tuyến tính", limit=20)
    assert [t.id for t in sec1_turns] == ["t_global_doc", "t_sec1", "t_lec1"]
    assert sec1_turns[0].is_lecture is False
    assert sec1_turns[2].is_lecture is True
    assert sec1_turns[1].timestamp is not None

    other_turns = facade.get_chat_history("u1", "calculus.pdf", "2.1 Đạo hàm", limit=20)
    assert [t.id for t in other_turns] == ["t_other_doc"]


def test_neo4j_cypher_chat_history_and_call_stack_persistence():
    dag = _make_offline_dag()
    dag.is_connected = True
    mock_driver = MagicMock()
    mock_session = MagicMock()
    mock_session.__enter__.return_value = mock_session
    mock_session.__exit__.return_value = False
    mock_driver.session.return_value = mock_session
    dag.driver = mock_driver

    # Neo4j returns newest-first (DESC); get_chat_history reverses to chronological order
    mock_session.run.return_value = [
        {
            "id": "t2",
            "query": "Câu 2",
            "answer": "Trả lời 2",
            "summary": "- s2",
            "file": "linear.pdf",
            "section": "1.1",
            "timestamp": 2000,
        },
        {
            "id": "t1",
            "query": "Câu 1",
            "answer": "Trả lời 1",
            "summary": "- s1",
            "file": "linear.pdf",
            "section": "1.1",
            "timestamp": 1000,
        },
    ]
    rows = dag.get_chat_history("u1", "linear.pdf", "1.1", limit=10)
    assert [r["id"] for r in rows] == ["t1", "t2"]

    # Verify save_lesson_session persists call_stack_json and active_frame_json to Neo4j
    mock_session.run.reset_mock()
    dag.save_lesson_session(
        "u1",
        "linear.pdf",
        "1.1",
        {
            "session_id": "sess_1",
            "status": "WAITING_SOCRATIC",
            "call_stack": [{"frame_id": "frame_main", "depth": 0, "frame_type": "main", "topic": "1.1"}],
            "active_frame": {"frame_id": "frame_main", "depth": 0, "frame_type": "main", "topic": "1.1"},
            "blackboard_json": "{}",
        },
    )
    _, kwargs = mock_session.run.call_args_list[0]
    assert "frame_main" in kwargs["call_stack_json"]
    assert "frame_main" in kwargs["active_frame_json"]


def test_facade_restores_call_stack_from_neo4j_blackboard_json():
    bb = BlackboardState(
        user_id="u1",
        target_file="linear.pdf",
        target_section="1.2",
        call_stack=[
            PedagogicalStackFrame(frame_id="frame_main", depth=0, frame_type="main", topic="1.2", status="active"),
            PedagogicalStackFrame(
                frame_id="side_abc",
                depth=1,
                frame_type="side",
                topic="Ôn ĐLTT",
                board_sheet_id="sheet_side_1",
                messages=[{"role": "user", "content": "Hỏi ngang"}],
                status="active",
            ),
        ],
    )
    graph_store = MagicMock()
    # Simulate Neo4j properties(s) where raw["call_stack"] list is absent, only blackboard_json exists
    graph_store.get_lesson_session.return_value = {
        "session_id": "sess_neo",
        "file": "linear.pdf",
        "section": "1.2",
        "status": "WAITING_SOCRATIC",
        "pending_question": "Câu hỏi chờ?",
        "blackboard_json": bb.model_dump_json(),
    }
    engine = MagicMock()
    engine.get_active_session.return_value = None

    facade = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=engine,
        vector_store=MagicMock(),
        graph_store=graph_store,
    )
    restored = facade.get_active_session("u1", "linear.pdf", "1.2")
    assert restored is not None
    assert len(restored["call_stack"]) == 2
    assert restored["active_frame"]["frame_id"] == "side_abc"
    assert "messages" not in restored["active_frame"]


def test_get_chat_history_api_endpoint_and_quiz_user_id_forwarding():
    dag = _make_offline_dag()
    dag.save_chat_turn(
        user_id="student_42",
        turn_id="turn_99",
        query="Hạng ma trận là gì?",
        raw_answer="Số hàng khác 0 của dạng bậc thang.",
        summary="- Hạng ma trận",
        target_file="linear.pdf",
        target_section="1.3 Hạng ma trận",
    )

    captured_quiz_calls = []

    class StubEngine:
        def get_lesson_quiz(self, target_file, target_section, user_id="guest_01"):
            captured_quiz_calls.append((target_file, target_section, user_id))
            return ([{"question": "Rank?", "options": ["1", "2"], "answer_idx": 0}], None)

    facade = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=StubEngine(),
        vector_store=MagicMock(),
        graph_store=dag,
    )

    quiz_view = facade.generate_quiz(QuizRequest(user_id="student_42", target_file="linear.pdf", target_section="1.3 Hạng ma trận"))
    assert len(quiz_view.questions) == 1
    assert captured_quiz_calls == [("linear.pdf", "1.3 Hạng ma trận", "student_42")]

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade
    with TestClient(app) as client:
        resp = client.get(
            "/api/chat/history",
            params={
                "user_id": "student_42",
                "target_file": "linear.pdf",
                "target_section": "1.3 Hạng ma trận",
                "limit": 25,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["turns"]) == 1
        assert body["turns"][0]["id"] == "turn_99"
        assert body["turns"][0]["query"] == "Hạng ma trận là gì?"
    app.dependency_overrides.clear()
