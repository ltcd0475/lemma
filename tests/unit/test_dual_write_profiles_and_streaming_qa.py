"""Unit tests for Dual-Write disk persistence, UNWIND batch prerequisites, multi-learner profiles, scoped chat cleanup & streaming Q&A."""

import time
from unittest.mock import MagicMock
from fastapi.testclient import TestClient

from api.app import create_app
from api.dependencies import get_learning_app, get_runtime_engine
from application.facade import LearningApplication
from database.semantic_dag import Neo4jManager
from database.structural_db import QdrantVectorStore
from orchestrator.llm_service import LLMService
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import RuntimeEngine, SupportAgent
from runtime.protocols import clean_think_tags, coerce_text_content


class _FakeEmbedder:
    """Fast deterministic 384-d embedder for offline local Qdrant unit tests."""

    def embed_query(self, text: str) -> list[float]:
        val = (sum(ord(c) for c in str(text)) % 97) / 100.0 + 0.01
        return [val] * 384

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(t) for t in texts]


def test_neo4j_local_disk_snapshot_and_batch_prerequisites(tmp_path):
    db1 = Neo4jManager(
        uri="bolt://127.0.0.1:19999",
        user="neo4j",
        password="unused",
        local_data_dir=str(tmp_path),
    )
    assert db1.check_or_reconnect() == "local_disk"

    db1.upsert_user("learner_02", "Minh Anh", goal="Ôn Graph Neural Networks")
    db1.save_table_of_contents("gnn.md", {"Ch1": ["Message Passing"]})
    db1.save_knowledge_graph(
        nodes=[
            {"canonical_name": "Graph", "display_label": "Đồ thị"},
            {"canonical_name": "MessagePassing", "display_label": "Truyền thông điệp"},
            {"canonical_name": "GNN", "display_label": "Mạng Nơ-ron Đồ thị"},
        ],
        edges=[
            {"source": "Graph", "target": "MessagePassing", "relation": "PREREQUISITE_OF"},
            {"source": "MessagePassing", "target": "GNN", "relation": "PREREQUISITE_OF"},
        ],
        file_name="gnn.md",
        chapter_name="Ch1",
        section_title="Message Passing",
        main_entities=["GNN"],
    )
    db1.mark_concept_as_learned("Graph", user_id="learner_02")
    db1.save_chat_turn(
        user_id="learner_02",
        turn_id="turn_a1",
        query="Message Passing hoạt động ra sao?",
        raw_answer="Tổng hợp đặc trưng từ các đỉnh láng giềng.",
        summary="- Tổng hợp từ láng giềng",
        target_file="gnn.md",
        target_section="Message Passing",
    )

    # Recreate manager from empty RAM pointed at same local_data_dir
    db2 = Neo4jManager(
        uri="bolt://127.0.0.1:19999",
        user="neo4j",
        password="unused",
        local_data_dir=str(tmp_path),
    )
    users = {u["user_id"]: u for u in db2.list_users()}
    assert "guest_01" in users and "learner_02" in users
    assert users["learner_02"]["display_name"] == "Minh Anh"
    assert db2.get_table_of_contents("gnn.md") == {"Ch1": ["Message Passing"]}

    # Profile isolation: shared document TOC, isolated progress & chat history
    assert db2.get_file_learning_progress("guest_01", "gnn.md")["learned"] == 0
    assert db2.get_file_learning_progress("learner_02", "gnn.md")["learned"] == 1
    assert len(db2.get_chat_history("guest_01", "gnn.md", "Message Passing")) == 0
    assert len(db2.get_chat_history("learner_02", "gnn.md", "Message Passing")) == 1

    # Batch prerequisites lookup
    batch = db2.get_batch_prerequisites(["GNN", "MessagePassing"], user_id="learner_02")
    assert batch["GNN"]["learned"] == ["Graph"]
    assert batch["GNN"]["unlearned"] == ["MessagePassing"]
    assert batch["MessagePassing"]["learned"] == ["Graph"]
    assert batch["MessagePassing"]["unlearned"] == []


def test_qdrant_local_disk_persistence_and_scoped_turn_deletion(monkeypatch, tmp_path):
    monkeypatch.setattr("database.structural_db.LocalFastEmbedder", _FakeEmbedder)

    q1 = QdrantVectorStore(
        host="127.0.0.1",
        port=19999,
        collection_name="test_coll",
        local_data_dir=str(tmp_path),
    )
    try:
        assert q1.check_or_reconnect() == "local_disk"
        q1.upsert_section(
            text="Nội dung mục SVD",
            metadata={"source": "la.md", "section": "SVD", "seq_id": 0},
            parent_id="11111111-1111-4111-8111-111111111111",
        )
        t_sec1 = "22222222-2222-4222-8222-222222222222"
        t_sec2 = "33333333-3333-4333-8333-333333333333"
        q1.upsert_user_memory("u1", t_sec1, "Hỏi về SVD", "Trả lời SVD", "Tóm tắt SVD")
        q1.upsert_user_memory("u1", t_sec2, "Hỏi về PCA", "Trả lời PCA", "Tóm tắt PCA")
    finally:
        q1.close()

    # Reopen from local disk directory
    q2 = QdrantVectorStore(
        host="127.0.0.1",
        port=19999,
        collection_name="test_coll",
        local_data_dir=str(tmp_path),
    )
    try:
        assert q2.list_sources() == ["la.md"]
        deleted = q2.delete_turns_by_ids("u1", [t_sec1])
        assert deleted == 1
        remaining = q2.search_semantic_memory("u1", "PCA", limit=5)
        remaining_ids = {r.get("turn_id") for r in remaining}
        assert t_sec1 not in remaining_ids
        assert t_sec2 in remaining_ids
    finally:
        q2.close()


def test_profile_routes_and_scoped_chat_cleanup_preserve_progress(monkeypatch, tmp_path):
    monkeypatch.setattr("database.structural_db.LocalFastEmbedder", _FakeEmbedder)

    graph = Neo4jManager(
        uri="bolt://127.0.0.1:19999",
        user="neo4j",
        password="unused",
        local_data_dir=str(tmp_path),
    )
    vector = QdrantVectorStore(
        host="127.0.0.1",
        port=19999,
        collection_name="test_profile_coll",
        local_data_dir=str(tmp_path),
    )
    app = None
    try:
        graph.save_knowledge_graph(
            nodes=[{"canonical_name": "Rank", "display_label": "Hạng ma trận"}],
            edges=[],
            file_name="la.md",
            chapter_name="Ch1",
            section_title="Sec1",
            main_entities=["Rank"],
        )
        t1 = "44444444-4444-4444-8444-444444444444"
        t2 = "55555555-5555-4555-8555-555555555555"
        graph.save_chat_turn("guest_01", t1, "Q sec1", "A sec1", "S1", target_file="la.md", target_section="Sec1")
        graph.save_chat_turn("guest_01", t2, "Q sec2", "A sec2", "S2", target_file="la.md", target_section="Sec2")
        vector.upsert_user_memory("guest_01", t1, "Q sec1", "A sec1", "S1")
        vector.upsert_user_memory("guest_01", t2, "Q sec2", "A sec2", "S2")
        graph.mark_concept_as_learned("Rank", user_id="guest_01")
        graph.save_lesson_session("guest_01", "la.md", "Sec1", {"status": "WAITING_SOCRATIC", "pending_question": "Why?"})

        engine = RuntimeEngine(vector_db=vector, graph_db=graph, llm_service=MagicMock())
        facade = LearningApplication(
            ingestion=MagicMock(),
            runtime_engine=engine,
            vector_store=vector,
            graph_store=graph,
        )

        app = create_app()
        app.dependency_overrides[get_learning_app] = lambda: facade
        app.dependency_overrides[get_runtime_engine] = lambda: engine
        with TestClient(app) as client:
            # 1. Create + delete custom user (and protect guest_01)
            c_res = client.post("/api/users", json={"display_name": "Lan Anh", "goal": "ML"})
            assert c_res.status_code == 200
            new_uid = c_res.json()["user"]["user_id"]
            assert any(u["user_id"] == new_uid for u in client.get("/api/users").json()["users"])

            bad_del = client.delete("/api/users/guest_01")
            assert bad_del.status_code == 400
            ok_del = client.delete(f"/api/users/{new_uid}")
            assert ok_del.status_code == 200

            # 2. Scoped chat deletion deletes only Sec1 turns across Neo4j + Qdrant while keeping Rank & Session
            clr_res = client.delete(
                "/api/chat/history",
                params={"user_id": "guest_01", "target_file": "la.md", "target_section": "Sec1"},
            )
            assert clr_res.status_code == 200
            assert clr_res.json()["deleted_turns"] == 1
            assert len(graph.get_chat_history("guest_01", "la.md", "Sec1")) == 0
            assert len(graph.get_chat_history("guest_01", "la.md", "Sec2")) == 1
            assert "Rank" in graph._learned_store().get("guest_01", set())
            assert graph.get_lesson_session("guest_01", "la.md", "Sec1") is not None
            mem_ids = {r.get("turn_id") for r in vector.search_semantic_memory("guest_01", "Q sec2", limit=5)}
            assert t1 not in mem_ids
            assert t2 in mem_ids

            # 3. Health check reports durable local_disk cleanly when Docker offline
            h_res = client.get("/api/health")
            assert h_res.status_code == 200
            h_data = h_res.json()
            assert h_data["components"]["qdrant"]["status"] == "local_disk"
            assert h_data["components"]["neo4j"]["status"] == "local_disk"
    finally:
        if app is not None:
            app.dependency_overrides.clear()
        vector.close()


def test_unified_websocket_chat_stream_and_background_memory():
    class _Chunk:
        def __init__(self, content: str):
            self.content = content

    class _FakeStreamLLM:
        def stream(self, messages):
            for piece in [
                "Công thức ",
                "nổi tiếng: ",
                '[[BOARD:{"op":"write_eq","id":"eq_mc2","latex":"E=mc^2","note":"Năng lượng"}]]',
                "rất ngắn gọn.",
            ]:
                yield _Chunk(piece)

        def invoke(self, messages):
            return _Chunk('{"summary": "- E=mc^2"}')

    fake_llm = _FakeStreamLLM()
    support = SupportAgent(llm=fake_llm, stream_llm=fake_llm)

    vector_mock = MagicMock()
    vector_mock.search_semantic_memory.return_value = []
    vector_mock.search_candidates_and_fetch_parent.return_value = []

    graph_mock = MagicMock()
    graph_mock.get_recent_history.return_value = []
    graph_mock.get_graph_context.return_value = []

    rt = MultiAgentRuntime(critic_enabled=False, graph_db=graph_mock, vector_db=vector_mock)
    engine = RuntimeEngine(
        multi_agent_runtime=rt,
        vector_db=vector_mock,
        graph_db=graph_mock,
        support_agent=support,
        llm_service=MagicMock(),
    )
    facade = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=engine,
        vector_store=vector_mock,
        graph_store=graph_mock,
    )

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade
    app.dependency_overrides[get_runtime_engine] = lambda: engine
    try:
        with TestClient(app) as client:
            with client.websocket_connect("/api/ws/session/test_chat_stream_ws") as ws:
                handshake = ws.receive_json()
                assert handshake["type"] == "CONNECTED"

                ws.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Giải thích E=mc^2",
                        "mode": "GLOBAL_QA",
                    },
                })
                events = []
                while True:
                    msg = ws.receive_json()
                    assert msg["type"] == "CHAT_STREAM_EVENT"
                    events.append(msg["payload"])
                    if msg["payload"]["kind"] == "final":
                        break

                kinds = [e["kind"] for e in events]
                assert "token_delta" in kinds
                assert "board_action" in kinds
                assert kinds[-1] == "final"
                final_ev = events[-1]
                assert "E=mc^2" not in final_ev["content"] or "Công thức" in final_ev["content"]
                board_ev = next(e for e in events if e["kind"] == "board_action")
                assert board_ev["payload"]["board_action"]["op"] == "write_eq"
                assert board_ev["payload"]["board_state"]["sheets"][0]["items"][0]["latex"] == "E=mc^2"

        # Allow daemon thread to flush background memory write
        deadline = time.time() + 2.0
        while time.time() < deadline and not graph_mock.save_chat_turn.called:
            time.sleep(0.05)
        assert graph_mock.save_chat_turn.called
        assert vector_mock.upsert_user_memory.called
    finally:
        app.dependency_overrides.clear()


def test_coerce_multipart_llm_list_content_and_extraction():
    multipart_blocks = [
        {"type": "thinking", "thinking": "internal trace"},
        {"type": "thought", "text": "hidden thought"},
        {
            "type": "text",
            "text": '{"main_entities": ["Eigenvalue"], "teaching_roadmap": [], "knowledge_graph": {"nodes": [], "edges": []}}',
        },
    ]
    assert "internal trace" not in coerce_text_content(multipart_blocks)
    assert "hidden thought" not in coerce_text_content(multipart_blocks)
    assert '"Eigenvalue"' in clean_think_tags(multipart_blocks)

    # Unconfigured MagicMock must not recurse endlessly on nested .content
    raw_mock = MagicMock()
    coerced_mock = coerce_text_content(raw_mock)
    assert isinstance(coerced_mock, str)

    fake_resp = MagicMock()
    fake_resp.content = multipart_blocks
    fake_llm = MagicMock()
    fake_llm.invoke.return_value = fake_resp
    svc = LLMService(llm=fake_llm, chat_llm=fake_llm)
    extracted = svc.extract_section_curriculum_and_dag("Eigenvalues satisfy Av = lambda v.")
    assert extracted["main_entities"] == ["Eigenvalue"]
