"""Unit tests for Phase 10 Auto-Scope 3-Tier Q&A, 5ms Vector Probe, [[ESCALATE_GLOBAL]] & Vietnamese HyDE."""

from unittest.mock import MagicMock
import uuid
from fastapi.testclient import TestClient

from api.app import create_app
from api.dependencies import get_learning_app, get_runtime_engine
from api.routes.ws import _build_proactive_nudge
from application.contracts import LessonRequest, QuestionRequest
from application.facade import LearningApplication
from database.semantic_dag import Neo4jManager
from database.structural_db import QdrantVectorStore
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import RuntimeEngine, SupportAgent
from runtime.protocols import StreamingBeatExtractor, extract_professor_directives


class _KeywordEmbedder:
    """Deterministic orthogonal 384-d embedder separating SVD vs Eigenvalues vs Fourier topics."""

    def embed_query(self, text: str) -> list[float]:
        low = str(text).lower()
        vec = [0.0] * 384
        if "svd" in low or "suy biến" in low or "suy bien" in low or "singular" in low:
            for i in range(0, 128):
                vec[i] = 1.0
        elif "fourier" in low or "biến đổi fourier" in low or "bien doi fourier" in low:
            for i in range(128, 256):
                vec[i] = 1.0
        else:
            for i in range(256, 384):
                vec[i] = 1.0
        return vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(t) for t in texts]


def _pid(key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, key))


def test_probe_candidate_sections_zero_llm_and_auto_tier2_promotion(monkeypatch, tmp_path):
    monkeypatch.setattr("database.structural_db.LocalFastEmbedder", _KeywordEmbedder)
    vector = QdrantVectorStore(
        host="127.0.0.1",
        port=19998,
        local_data_dir=str(tmp_path),
    )
    try:
        p1 = _pid("math_sec1")
        p2 = _pid("math_sec2")
        vector.upsert_section(
            "Tri rieng thoa man Av = lambda v.",
            {"source": "math.md", "section": "Sec 1: Eigenvalues", "Chapter": "Ch1", "seq_id": 0, "main_entities": ["Eigenvalue"]},
            p1,
        )
        vector.upsert_section(
            "Phan ra SVD tach ma tran M = U Sigma V^T su dung gia tri suy bien.",
            {"source": "math.md", "section": "Sec 2: SVD Decomposition", "Chapter": "Ch1", "seq_id": 1, "main_entities": ["SVD"]},
            p2,
        )
        vector.upsert_questions(
            [{"question": "Tri rieng cua ma tran la gi?", "key_knowledge": "Tri rieng xac dinh he so co dan."}],
            p1,
            "math.md",
        )
        vector.upsert_questions(
            [{"question": "Phan ra gia tri suy bien SVD hoat dong the nao?", "key_knowledge": "SVD phan ra M = U Sigma V^T."}],
            p2,
            "math.md",
        )

        llm_mock = MagicMock()
        hits = vector.probe_candidate_sections("SVD suy bien la gi?", target_file="math.md", limit=4)
        assert hits
        assert hits[0]["section"] == "Sec 2: SVD Decomposition"
        assert llm_mock.rerank_candidate_questions.call_count == 0

        graph_mock = MagicMock()
        graph_mock.get_recent_history.return_value = []
        graph_mock.get_graph_context.return_value = []

        class _Chunk:
            def __init__(self, content: str):
                self.content = content

        class _DirectLLM:
            def stream(self, messages):
                yield _Chunk("SVD lien he truc tiep voi tri rieng cua M^T M.")

            def invoke(self, messages):
                return _Chunk('{"summary": "- SVD -> M^T M"}')

        support = SupportAgent(llm=_DirectLLM(), stream_llm=_DirectLLM())
        rt = MultiAgentRuntime(critic_enabled=False, graph_db=graph_mock, vector_db=vector)
        engine = RuntimeEngine(
            multi_agent_runtime=rt,
            vector_db=vector,
            graph_db=graph_mock,
            support_agent=support,
            llm_service=llm_mock,
        )

        events = list(
            engine.stream_qa_action(
                action_mode="AUTO_QA",
                query="SVD và giá trị suy biến liên hệ gì với mục này?",
                target_file="math.md",
                target_section="Sec 1: Eigenvalues",
                user_id="guest_01",
            )
        )
        final_ev = next(e for e in events if e.get("type") == "final")
        assert llm_mock.rerank_candidate_questions.call_count == 0
        assert final_ev["scope_tier"] == "document"
        assert "Sec 2: SVD Decomposition" in final_ev["scope_label"]
    finally:
        vector.close()


def test_auto_qa_streaming_escalate_global_sentinel_3tier_cascade(monkeypatch, tmp_path):
    monkeypatch.setattr("database.structural_db.LocalFastEmbedder", _KeywordEmbedder)
    vector = QdrantVectorStore(
        host="127.0.0.1",
        port=19998,
        local_data_dir=str(tmp_path),
    )
    try:
        p1 = _pid("cascade_math_sec1")
        p_sig = _pid("cascade_signal_sec1")
        vector.upsert_section(
            "Tri rieng thoa man Av = lambda v.",
            {"source": "math.md", "section": "Sec 1: Eigenvalues", "Chapter": "Ch1", "seq_id": 0, "main_entities": ["Eigenvalue"]},
            p1,
        )
        vector.upsert_section(
            "Bien doi Fourier chuyen tin hieu sang mien tan so.",
            {"source": "signal.md", "section": "Sec 1: Fourier Transform", "Chapter": "Ch1", "seq_id": 0, "main_entities": ["Fourier"]},
            p_sig,
        )
        vector.upsert_questions(
            [{"question": "Bien doi Fourier la gi?", "key_knowledge": "Chuyen tin hieu tu mien thoi gian sang tan so."}],
            p_sig,
            "signal.md",
        )

        # Extractor catches [[ESCALATE_GLOBAL:...]] and strips it cleanly
        ext = StreamingBeatExtractor()
        evs = ext.feed('[[ESCALATE_GLOBAL:{"query":"Fourier","scope":"file"}]]') + ext.flush()
        assert any(e.get("type") == "escalate_global" for e in evs)
        directives = extract_professor_directives('[[ESCALATE_GLOBAL:{"query":"Fourier","scope":"file"}]]Phan tich Fourier.')
        assert directives["escalate_global"]["query"] == "Fourier"
        assert "ESCALATE_GLOBAL" not in directives["clean_markdown"]

        class _Chunk:
            def __init__(self, content: str):
                self.content = content

        class _EscalatingLLM:
            def __init__(self):
                self.calls = 0

            def stream(self, messages):
                self.calls += 1
                if self.calls == 1:
                    yield _Chunk('[[ESCALATE_GLOBAL:{"query":"Fourier","scope":"file"}]]')
                    return
                yield _Chunk("Biến đổi Fourier được trình bày ở tài liệu signal.md.")

            def invoke(self, messages):
                return _Chunk('{"summary": "- Fourier trong signal.md"}')

        fake_llm = _EscalatingLLM()
        support = SupportAgent(llm=fake_llm, stream_llm=fake_llm)
        graph_mock = MagicMock()
        graph_mock.get_recent_history.return_value = []
        graph_mock.get_graph_context.return_value = []

        rt = MultiAgentRuntime(critic_enabled=False, graph_db=graph_mock, vector_db=vector)
        engine = RuntimeEngine(
            multi_agent_runtime=rt,
            vector_db=vector,
            graph_db=graph_mock,
            support_agent=support,
            llm_service=MagicMock(),
        )

        streamed = list(
            engine.stream_qa_action(
                action_mode="AUTO_QA",
                query="Biến đổi Fourier dùng để làm gì?",
                target_file="math.md",
                target_section="Sec 1: Eigenvalues",
                user_id="guest_01",
            )
        )
        deltas = "".join(e["content"] for e in streamed if e.get("type") == "token_delta")
        assert "ESCALATE_GLOBAL" not in deltas
        assert "Fourier" in deltas
        assert any(e.get("type") == "status" for e in streamed)
        final_ev = next(e for e in streamed if e.get("type") == "final")
        assert final_ev["scope_tier"] == "library"
        assert "signal.md" in final_ev["sources"]
    finally:
        vector.close()


def test_auto_qa_active_session_routes_to_call_stack_frame_1(monkeypatch, tmp_path):
    monkeypatch.setattr("database.structural_db.LocalFastEmbedder", _KeywordEmbedder)
    vector = QdrantVectorStore(
        host="127.0.0.1",
        port=19998,
        local_data_dir=str(tmp_path),
    )
    graph = Neo4jManager(
        uri="bolt://127.0.0.1:19999",
        user="neo4j",
        password="unused",
        local_data_dir=str(tmp_path),
    )
    try:
        p1 = _pid("stack_math_sec1")
        vector.upsert_section(
            "Tri rieng Av = lambda v.",
            {"source": "math.md", "section": "Sec 1: Eigenvalues", "Chapter": "Ch1", "seq_id": 0, "main_entities": ["Eigenvalue"]},
            p1,
        )

        class _Chunk:
            def __init__(self, content: str):
                self.content = content

        class _PauseProfessorLLM:
            def __init__(self):
                self.turn = 0

            def stream(self, messages):
                self.turn += 1
                if self.turn == 1:
                    yield _Chunk(
                        'Bắt đầu mục 1 [[BOARD:{"op":"write_eq","id":"eq_main","latex":"A v = \\lambda v"}]] '
                        '[[CHECKPOINT:{"question":"Điều kiện của vector riêng v là gì?","concept":"Eigenvalue"}]]'
                    )
                    return
                yield _Chunk("Giải đáp trong nhánh phụ: vector v phải khác 0.")

            def invoke(self, messages):
                return _Chunk("Vector v khác vector 0.")

        fake_llm = _PauseProfessorLLM()
        llm_service = MagicMock()
        llm_service.chat_llm = fake_llm
        llm_service.llm = fake_llm
        rt = MultiAgentRuntime(llm_service=llm_service, graph_db=graph, vector_db=vector, critic_enabled=False)
        engine = RuntimeEngine(
            multi_agent_runtime=rt,
            vector_db=vector,
            graph_db=graph,
            support_agent=SupportAgent(llm=fake_llm, stream_llm=fake_llm),
            llm_service=llm_service,
        )
        facade = LearningApplication(
            ingestion=MagicMock(),
            runtime_engine=engine,
            vector_store=vector,
            graph_store=graph,
        )

        # Start lesson -> pauses at Socratic Checkpoint
        list(
            facade.stream_lesson(
                LessonRequest(
                    user_id="guest_01",
                    target_file="math.md",
                    target_section="Sec 1: Eigenvalues",
                    step_data={
                        "step_title": "Sec 1: Eigenvalues",
                        "prerequisite_mode": "skip",
                        "interactive_checkpoints": True,
                    },
                )
            )
        )
        assert facade.get_active_session("guest_01", "math.md", "Sec 1: Eigenvalues") is not None

        # Sending AUTO_QA while paused must route into Call-Stack Frame 1
        qa_events = list(
            facade.stream_ask(
                QuestionRequest(
                    user_id="guest_01",
                    query="Vì sao vector v không được bằng 0?",
                    mode="AUTO_QA",
                    target_file="math.md",
                    target_section="Sec 1: Eigenvalues",
                )
            )
        )
        final_ev = next(e for e in qa_events if e.kind.value == "final")
        assert final_ev.payload["frame_type"] == "side"
        assert final_ev.payload["active_frame"]["frame_type"] == "side"
        assert "nháp phụ" in final_ev.payload["scope_label"].lower()
    finally:
        vector.close()


def test_ws_chat_stream_auto_qa_default_and_vietnamese_hyde_filter():
    # _build_proactive_nudge filters legacy English HyDE questions cleanly
    facade_mock = MagicMock()
    facade_mock.runtime_engine = None
    facade_mock.get_section_details.return_value = [
        {
            "section": "1. Vector riêng",
            "questions": [
                "What is an eigenvector?",
                "How are eigenvalues found?",
                "Vì sao cần định thức đặc trưng det(A - lambda I) = 0?",
            ],
            "unlearned_prerequisites": [],
            "main_entities": ["Eigenvector"],
            "page_content": "Nội dung mẫu",
        }
    ]
    nudge = _build_proactive_nudge(
        facade_mock,
        {"user_id": "guest_ws_test", "target_file": "svd.md", "target_section": "1. Vector riêng"},
    )
    assert all(not q.startswith(("What ", "How ")) for q in nudge["suggestions"])
    assert any("định thức đặc trưng" in q for q in nudge["suggestions"])

    # WS CHAT_STREAM works cleanly when client omits explicit mode (defaults to AUTO_QA)
    class _Chunk:
        def __init__(self, content: str):
            self.content = content

    class _SimpleLLM:
        def stream(self, messages):
            yield _Chunk("Trả lời tự động theo AUTO_QA.")

        def invoke(self, messages):
            return _Chunk('{"summary": "- AUTO_QA"}')

    fake_llm = _SimpleLLM()
    vector_mock = MagicMock()
    vector_mock.search_semantic_memory.return_value = []
    vector_mock.get_section_exact.return_value = [
        {"page_content": "Noi dung muc 1", "metadata": {"type": "section_anchor", "main_entities": ["A"]}}
    ]
    graph_mock = MagicMock()
    graph_mock.get_recent_history.return_value = []
    graph_mock.get_graph_context.return_value = []

    rt = MultiAgentRuntime(critic_enabled=False, graph_db=graph_mock, vector_db=vector_mock)
    engine = RuntimeEngine(
        multi_agent_runtime=rt,
        vector_db=vector_mock,
        graph_db=graph_mock,
        support_agent=SupportAgent(llm=fake_llm, stream_llm=fake_llm),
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
            with client.websocket_connect("/api/ws/session/test_auto_qa_ws") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                ws.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Giải thích mục 1",
                        "target_file": "math.md",
                        "target_section": "Sec 1",
                    },
                })
                events = []
                while True:
                    msg = ws.receive_json()
                    events.append(msg["payload"])
                    if msg["payload"]["kind"] == "final":
                        break
                final_ev = events[-1]
                assert final_ev["payload"]["scope_tier"] == "section"
                assert "AUTO_QA" in final_ev["content"]
    finally:
        app.dependency_overrides.clear()
