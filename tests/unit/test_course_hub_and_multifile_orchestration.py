"""Unit tests for Multi-File Course Workspaces, Course Hub Grid APIs, and 4-Tier AUTO_QA Orchestration."""

import json
import threading
import uuid
from typing import Any, Dict, List
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from api.app import create_app
from api.dependencies import get_learning_app
from application.events import ApplicationEvent, EventKind
from application.facade import LearningApplication
from core.schemas import BlackboardState, PedagogicalStackFrame
from database.semantic_dag import Neo4jManager
from database.structural_db import QdrantVectorStore
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import RuntimeEngine


class _ThreeBandEmbedder:
    """Deterministic orthogonal 384-d embedder separating SVM vs PCA vs Mitosis topics."""

    def embed_query(self, text: str) -> List[float]:
        low = str(text or "").lower()
        vec = [0.0] * 384
        if any(k in low for k in ("svm", "support vector", "kernel", "margin")):
            for i in range(0, 128):
                vec[i] = 1.0
        elif any(k in low for k in ("pca", "principal component", "eigenvalue", "covariance")):
            for i in range(128, 256):
                vec[i] = 1.0
        else:
            for i in range(256, 384):
                vec[i] = 1.0
        return vec

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return [self.embed_query(t) for t in texts]


def _make_offline_dag(tmp_path) -> Neo4jManager:
    dag = Neo4jManager.__new__(Neo4jManager)
    dag.driver = None
    dag.is_connected = False
    dag.local_data_dir = str(tmp_path)
    dag._local_snapshot_path = str(tmp_path / "graph_local.json")
    dag._snapshot_lock = threading.RLock()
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
    dag._memory_courses = {}
    return dag


def _pid(key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, key))


def _make_mock_llm_service():
    llm = MagicMock()
    llm.chat_completion.return_value = json.dumps({"response": "Synthesized grounded answer.", "verified_concepts": []})
    llm.fast_llm = MagicMock()
    llm.fast_llm.invoke.return_value = '{"summary": "- Key takeaway"}'
    llm.llm = MagicMock()
    llm.llm.invoke.return_value = '{"response": "Grounded response.", "verified_concepts": [], "board_actions": []}'
    return llm


def _make_test_facade(monkeypatch, tmp_path) -> tuple[LearningApplication, Neo4jManager, QdrantVectorStore]:
    monkeypatch.setattr("database.structural_db.LocalFastEmbedder", _ThreeBandEmbedder)
    dag = _make_offline_dag(tmp_path)
    vector = QdrantVectorStore(host="127.0.0.1", port=19997, local_data_dir=str(tmp_path))
    llm = _make_mock_llm_service()
    runtime = RuntimeEngine(vector_db=vector, graph_db=dag, llm_service=llm)

    # Stub synchronous fast ingestion so tests don't require real LLM extraction
    ingestion = MagicMock()
    ingestion.get_ingestion_status.side_effect = lambda fn: {
        "file_name": fn,
        "status": "completed",
        "completed": 1,
        "total": 1,
        "percent": 100.0,
        "sections": {},
    }

    def _fake_ingest(req):
        doc_id = req.file_name
        vector.upsert_section(
            req.content or f"Content for {doc_id}",
            {"source": doc_id, "section": "Section 1", "Chapter": "Ch1", "seq_id": 0, "main_entities": ["ConceptA"]},
            _pid(f"{doc_id}::sec1"),
        )
        dag.save_table_of_contents(doc_id, {"Ch1": ["Section 1"]})
        yield ApplicationEvent(kind=EventKind.STATUS, message=f"Ingested {doc_id}")

    facade = LearningApplication(
        ingestion=ingestion,
        runtime_engine=runtime,
        vector_store=vector,
        graph_store=dag,
    )
    monkeypatch.setattr(facade, "ingest", lambda req: (
        facade._finalize_course_attachment(req),
        *list(_fake_ingest(req)),
    )[1:])
    return facade, dag, vector


def test_course_workspace_decoupled_ids_duplicates_and_snapshot_persistence(monkeypatch, tmp_path):
    monkeypatch.setattr("database.structural_db.LocalFastEmbedder", _ThreeBandEmbedder)
    dag = _make_offline_dag(tmp_path)
    vector = QdrantVectorStore(host="127.0.0.1", port=19996, local_data_dir=str(tmp_path))
    facade = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=MagicMock(),
        vector_store=vector,
        graph_store=dag,
    )

    try:
        c1 = facade.create_course("Machine Learning")
        c2 = facade.create_course("Machine Learning")
        assert c1["course_id"] != c2["course_id"]
        assert c1["course_id"].startswith("course_")

        req1, meta1 = facade.prepare_ingest_request(
            raw_name="lecture1.pdf",
            content="[binary:lecture1.pdf]",
            course_id=c1["course_id"],
            display_name="Slide 1",
        )
        req2, meta2 = facade.prepare_ingest_request(
            raw_name="lecture1.pdf",
            content="[binary:lecture1.pdf]",
            course_id=c2["course_id"],
            display_name="Slide 1",
        )
        assert req1.file_name != req2.file_name
        assert req1.file_name.startswith("doc_") and req1.file_name.endswith("__lecture1.pdf")
        assert meta1["course_id"] == c1["course_id"]
        assert meta2["course_id"] == c2["course_id"]
        assert meta1["display_name"] == "Slide 1"

        # Rename keeps course_id and doc_ids unchanged
        updated = facade.update_course(c1["course_id"], title="ML - HK1")
        assert updated is not None
        assert updated["course_id"] == c1["course_id"]
        assert dag.get_course_doc_ids(c1["course_id"]) == [req1.file_name]
        assert dag.format_source_label(req1.file_name) == "ML - HK1 · Slide 1"

        # Snapshot persistence reload
        dag2 = _make_offline_dag(tmp_path)
        dag2._load_local_snapshot()
        loaded_c1 = dag2.get_course(c1["course_id"])
        assert loaded_c1 is not None
        assert loaded_c1["title"] == "ML - HK1"
        assert loaded_c1["documents"][0]["doc_id"] == req1.file_name
    finally:
        vector.close()


def test_empty_and_multifile_course_aggregation_progress_graph_fsrs(monkeypatch, tmp_path):
    monkeypatch.setattr("database.structural_db.LocalFastEmbedder", _ThreeBandEmbedder)
    dag = _make_offline_dag(tmp_path)
    vector = QdrantVectorStore(host="127.0.0.1", port=19995, local_data_dir=str(tmp_path))
    facade = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=MagicMock(),
        vector_store=vector,
        graph_store=dag,
    )

    try:
        course = facade.create_course("Linear Algebra", "Lectures & Textbook")
        cid = course["course_id"]

        # Empty workspace (0 files) should work cleanly across all queries
        empty_prog = facade.get_progress("u1", course_id=cid)
        assert empty_prog.total == 0 and empty_prog.learned == 0 and empty_prog.percent == 0.0
        empty_graph = facade.get_graph("u1", course_id=cid)
        assert empty_graph.nodes == [] and empty_graph.edges == []
        assert facade.get_due_reviews("u1", course_id=cid) == []

        # Attach 2 files to the same workspace + 1 unrelated course doc
        req_a, _ = facade.prepare_ingest_request(
            raw_name="slides.pdf", content="a", course_id=cid, display_name="Lecture Slides"
        )
        req_b, _ = facade.prepare_ingest_request(
            raw_name="textbook.md", content="b", course_id=cid, display_name="Core Textbook"
        )
        doc_a, doc_b = req_a.file_name, req_b.file_name

        c_other = facade.create_course("Biology")
        req_o, _ = facade.prepare_ingest_request(
            raw_name="bio.md", content="c", course_id=c_other["course_id"], display_name="Bio Book"
        )
        doc_other = req_o.file_name

        dag._concepts_store()["matrix_rank"] = {
            "id": "matrix_rank",
            "canonical_name": "Matrix Rank",
            "display_label": "Hạng ma trận",
            "source_locators": [f"{doc_a}::Ch1", f"{doc_b}::Ch2"],
        }
        dag._concepts_store()["svd"] = {
            "id": "svd",
            "canonical_name": "SVD",
            "display_label": "Phân rã SVD",
            "source_locators": [f"{doc_b}::Ch4"],
        }
        dag._concepts_store()["mitosis"] = {
            "id": "mitosis",
            "canonical_name": "Mitosis",
            "display_label": "Nguyên phân",
            "source_locators": [f"{doc_other}::Ch1"],
        }
        dag._edges_store().append({
            "source": "matrix_rank",
            "target": "svd",
            "relation": "PREREQUISITE_OF",
        })
        dag._learned_store()["u1"] = {"matrix_rank", "mitosis"}
        dag._misconceptions_store()[("u1", "svd")] = "Confused U and V^T"

        # Progress deduplicates matrix_rank appearing in both doc_a and doc_b
        prog = facade.get_progress("u1", course_id=cid)
        assert prog.total == 2
        assert prog.learned == 1
        assert prog.percent == 50.0

        # Unified multi-file graph includes doc_a + doc_b concepts & edges, excludes bio
        graph = facade.get_graph("u1", course_id=cid)
        node_ids = {n["id"] for n in graph.nodes}
        assert node_ids == {"matrix_rank", "svd"}
        assert len(graph.edges) == 1

        # Multi-file FSRS returns both course concepts (misconception + learned) with source_label
        due = facade.get_due_reviews("u1", course_id=cid)
        due_ids = {d["concept_id"] for d in due}
        assert due_ids == {"svd", "matrix_rank"}
        assert "mitosis" not in due_ids
        svd_card = next(d for d in due if d["concept_id"] == "svd")
        assert "Linear Algebra" in svd_card["source_label"]
    finally:
        vector.close()


def test_legacy_auto_wrap_and_course_rest_crud(monkeypatch, tmp_path):
    facade, dag, vector = _make_test_facade(monkeypatch, tmp_path)
    try:
        # Seed legacy unattached doc in Qdrant
        vector.upsert_section(
            "Distributed replication consensus notes.",
            {"source": "data-intensive.md", "section": "Ch5: Replication", "Chapter": "Ch5", "seq_id": 0},
            _pid("legacy::ch5"),
        )
        dag.save_table_of_contents("data-intensive.md", {"Ch5": ["Ch5: Replication"]})

        app = create_app()
        app.dependency_overrides[get_learning_app] = lambda: facade

        with TestClient(app) as client:
            # GET /api/courses auto-wraps legacy doc
            res_list = client.get("/api/courses")
            assert res_list.status_code == 200
            courses = res_list.json()["courses"]
            assert any(
                any(d["doc_id"] == "data-intensive.md" for d in c["documents"])
                and c["course_id"].startswith("course_auto_")
                for c in courses
            )

            # Raw /api/ingest without course params preserves raw file_name for compat
            res_raw = client.post(
                "/api/ingest",
                json={"file_name": "raw_compat.md", "content": "# Intro\n\nSome text."},
            )
            assert res_raw.status_code == 200
            assert res_raw.json()["file_name"] == "raw_compat.md"

            # POST /api/courses creates empty course -> upload 2 files -> PATCH rename -> DELETE file -> DELETE course
            res_create = client.post("/api/courses", json={"title": "Deep Learning", "description": "Notes + Slides"})
            assert res_create.status_code == 200
            dl_cid = res_create.json()["course"]["course_id"]
            assert res_create.json()["course"]["doc_count"] == 0

            monkeypatch.setattr(facade, "ingest", lambda req: iter([
                ApplicationEvent(kind=EventKind.STATUS, message=f"OK {req.file_name}")
            ]))

            r_f1 = client.post(
                "/api/ingest",
                data={"course_id": dl_cid, "display_name": "Lecture 1"},
                files={"file": ("slides.md", b"# Backprop\n\nChain rule gradients.", "text/markdown")},
            )
            r_f2 = client.post(
                "/api/ingest",
                data={"course_id": dl_cid, "display_name": "Lecture 2"},
                files={"file": ("notes.md", b"# CNN\n\nConvolutions.", "text/markdown")},
            )
            assert r_f1.status_code == 200 and r_f2.status_code == 200
            doc1_id = r_f1.json()["doc_id"]
            doc2_id = r_f2.json()["doc_id"]
            assert doc1_id != doc2_id
            assert doc1_id.startswith("doc_") and doc1_id.endswith("__slides.md")

            res_detail = client.get(f"/api/courses/{dl_cid}")
            assert res_detail.status_code == 200
            assert res_detail.json()["course"]["doc_count"] == 2

            res_patch = client.patch(f"/api/courses/{dl_cid}", json={"title": "Deep Learning Pro"})
            assert res_patch.status_code == 200
            assert res_patch.json()["course"]["title"] == "Deep Learning Pro"
            assert res_patch.json()["course"]["doc_count"] == 2

            # Delete 1 file inside workspace leaves the other intact
            res_del_f1 = client.delete(f"/api/documents/{doc1_id}")
            assert res_del_f1.status_code == 200
            assert client.get(f"/api/courses/{dl_cid}").json()["course"]["doc_count"] == 1

            # Delete entire course cleans remaining docs and course
            res_del_c = client.delete(f"/api/courses/{dl_cid}")
            assert res_del_c.status_code == 200
            assert res_del_c.json()["deleted"] is True
            assert doc2_id in res_del_c.json()["deleted_docs"]
            assert client.get(f"/api/courses/{dl_cid}").status_code == 404
    finally:
        vector.close()


def test_4tier_chat_isolation_navigation_and_symmetric_upward_auto_qa(monkeypatch, tmp_path):
    monkeypatch.setattr("database.structural_db.LocalFastEmbedder", _ThreeBandEmbedder)
    dag = _make_offline_dag(tmp_path)
    vector = QdrantVectorStore(host="127.0.0.1", port=19994, local_data_dir=str(tmp_path))

    captured_prompts: List[Dict[str, Any]] = []

    class _FakeSupportAgent:
        def route_and_answer(self, **kwargs):
            captured_prompts.append(dict(kwargs))
            return {"response": "Mocked tutor answer.", "verified_concepts": [], "board_actions": []}

        def summarize_turn(self, query, answer):
            return f"- {query[:40]}"

    llm = _make_mock_llm_service()
    runtime = RuntimeEngine(vector_db=vector, graph_db=dag, llm_service=llm)
    runtime.support_agent = _FakeSupportAgent()
    facade = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=runtime,
        vector_store=vector,
        graph_store=dag,
    )

    try:
        # Build Course 1 (ML, 2 files) & Course 2 (Bio, 1 file)
        c_ml = facade.create_course("Machine Learning")
        c_bio = facade.create_course("Cell Biology")
        cid_ml = c_ml["course_id"]
        cid_bio = c_bio["course_id"]

        req_svm, _ = facade.prepare_ingest_request(
            raw_name="ml_slides.pdf", content="s", course_id=cid_ml, display_name="Bài giảng SVM"
        )
        req_pca, _ = facade.prepare_ingest_request(
            raw_name="ml_book.md", content="p", course_id=cid_ml, display_name="Giáo trình PCA"
        )
        req_bio, _ = facade.prepare_ingest_request(
            raw_name="bio_notes.md", content="b", course_id=cid_bio, display_name="Ghi chú Sinh học"
        )
        doc_svm, doc_pca, doc_bio = req_svm.file_name, req_pca.file_name, req_bio.file_name

        vector.upsert_section(
            "Support Vector Machine finds maximum margin hyperplane with kernel trick.",
            {"source": doc_svm, "section": "Lecture 1: SVM", "Chapter": "Ch1", "seq_id": 0, "main_entities": ["SVM"]},
            _pid("svm_s1"),
        )
        vector.upsert_questions(
            [{"question": "Support vector machine kernel trick margin?", "key_knowledge": "SVM kernel trick."}],
            _pid("svm_s1"),
            doc_svm,
        )
        vector.upsert_section(
            "Principal Component Analysis uses covariance matrix eigenvalues and eigenvectors.",
            {"source": doc_pca, "section": "Chapter 4: PCA", "Chapter": "Ch4", "seq_id": 0, "main_entities": ["PCA"]},
            _pid("pca_c4"),
        )
        vector.upsert_questions(
            [{"question": "Principal component analysis eigenvalues covariance?", "key_knowledge": "PCA covariance eigenvalues."}],
            _pid("pca_c4"),
            doc_pca,
        )
        vector.upsert_section(
            "Mitosis is cell division producing two genetically identical daughter cells.",
            {"source": doc_bio, "section": "Mitosis Overview", "Chapter": "Ch2", "seq_id": 0, "main_entities": ["Mitosis"]},
            _pid("bio_c2"),
        )
        vector.upsert_questions(
            [{"question": "Mitosis cell division daughter cells?", "key_knowledge": "Mitosis produces identical daughter cells."}],
            _pid("bio_c2"),
            doc_bio,
        )
        dag.save_table_of_contents(doc_svm, {"Ch1": ["Lecture 1: SVM"]})
        dag.save_table_of_contents(doc_pca, {"Ch4": ["Chapter 4: PCA"]})
        dag.save_table_of_contents(doc_bio, {"Ch2": ["Mitosis Overview"]})

        # 1. Level 0 Global Hub: isolated chat + catalog digest + NL navigate_to
        ctx_hub = runtime._resolve_auto_qa_context(
            action_mode="AUTO_QA",
            query="Mở môn Machine Learning giúp em",
            target_file="",
            target_section="",
            user_id="u1",
            course_id="",
        )
        assert ctx_hub["is_global_hub"] is True
        assert ctx_hub["scope_tier"] == "library"
        assert "Machine Learning" in ctx_hub["macro_context"]
        assert "Cell Biology" in ctx_hub["macro_context"]
        assert ctx_hub["navigate_to"] is not None
        assert ctx_hub["navigate_to"]["course_id"] == cid_ml

        # Save turns at Level 0, Level 1, and Level 2 and verify strict history isolation
        dag.save_chat_turn("u1", "t0", "Hỏi chung ở Sảnh chính", "Trả lời sảnh chính", "- sảnh chính", target_file="", target_section="")
        dag.save_chat_turn("u1", "t1", "Hỏi ở Mạch chính ML", "Trả lời mạch ML", "- mạch ML", target_file=f"course::{cid_ml}", target_section="")
        dag.save_chat_turn("u1", "t2", "Hỏi ở Pop SVM", "Trả lời SVM", "- svm", target_file=doc_svm, target_section="Lecture 1: SVM")

        assert [x.id for x in facade.get_chat_history("u1", file_name="", section_name="", course_id="")] == ["t0"]
        ml_hist_ids = {t.id for t in facade.get_chat_history("u1", course_id=cid_ml)}
        assert ml_hist_ids == {"t1", "t2"}
        bio_hist_ids = {t.id for t in facade.get_chat_history("u1", course_id=cid_bio)}
        assert bio_hist_ids == set()

        # 2. Level 1 Course Trunk (AUTO_QA): searches sibling file doc_pca inside ML workspace
        res_trunk_pca = runtime.process_action(
            action_mode="AUTO_QA",
            query="PCA eigenvalues covariance",
            target_file=doc_svm,
            target_section="",
            user_id="u1",
            course_id=cid_ml,
        )
        assert res_trunk_pca["scope_tier"] == "document"
        assert doc_pca in res_trunk_pca["sources"]
        assert doc_bio not in res_trunk_pca["sources"]
        assert res_trunk_pca["source_labels"][doc_pca] == "Machine Learning · Giáo trình PCA"

        # Level 1 AUTO_QA upward escalation to Course 2 when local ML match is weak (<0.45) and external Bio >= 0.58
        res_trunk_bio = runtime.process_action(
            action_mode="AUTO_QA",
            query="mitosis cell division identical",
            target_file=doc_svm,
            target_section="",
            user_id="u1",
            course_id=cid_ml,
        )
        assert res_trunk_bio["scope_tier"] == "library"
        assert doc_bio in res_trunk_bio["sources"]
        assert any(mc["course_id"] == cid_bio for mc in res_trunk_bio["matched_courses"])

        # LOCAL_QA never escapes Course 1
        ctx_local = runtime._resolve_auto_qa_context(
            action_mode="LOCAL_QA",
            query="mitosis cell division",
            target_file=doc_svm,
            target_section="Lecture 1: SVM",
            user_id="u1",
            course_id=cid_ml,
        )
        assert ctx_local["scope_tier"] == "section"

        # 3. Level 2 Section Pop ("Lecture 1: SVM"): AUTO_QA escalates to sibling file doc_pca inside Course 1
        ctx_sec_to_sibling_doc = runtime._resolve_auto_qa_context(
            action_mode="AUTO_QA",
            query="PCA eigenvalues covariance matrix",
            target_file=doc_svm,
            target_section="Lecture 1: SVM",
            user_id="u1",
            course_id=cid_ml,
        )
        assert ctx_sec_to_sibling_doc["scope_tier"] == "document"
        assert doc_pca in ctx_sec_to_sibling_doc["sources"]
        assert "Chapter 4: PCA" in ctx_sec_to_sibling_doc["matched_sections"]

        # Level 2 Section Pop explicit cross-course escalation to Course 2
        ctx_sec_to_lib = runtime._resolve_auto_qa_context(
            action_mode="AUTO_QA",
            query="so sánh với tài liệu khác về mitosis cell division",
            target_file=doc_svm,
            target_section="Lecture 1: SVM",
            user_id="u1",
            course_id=cid_ml,
        )
        assert ctx_sec_to_lib["scope_tier"] == "library"
        assert doc_bio in ctx_sec_to_lib["sources"]

        # 4. Level 3 Side Pop (_prepare_side_frame_task): sibling file in same course + cross-course escalation
        multi_rt = MultiAgentRuntime(llm_service=llm, vector_db=vector, graph_db=dag)
        bb = BlackboardState(
            session_id="sess_svm",
            user_id="u1",
            target_file=doc_svm,
            target_section="Lecture 1: SVM",
            call_stack=[PedagogicalStackFrame(frame_id="main", frame_type="section", topic="Lecture 1: SVM")],
        )
        dag.save_lesson_session("u1", doc_svm, "Lecture 1: SVM", {
            "session_id": "sess_svm",
            "status": "WAITING_SOCRATIC",
            "current_step_idx": 1,
            "total_steps": 2,
            "blackboard_json": bb.model_dump_json(),
        })

        _, _, _, side_task_pca = multi_rt._prepare_side_frame_task(
            user_id="u1",
            target_file=doc_svm,
            target_section="Lecture 1: SVM",
            query="giải thích PCA eigenvalues trong toàn môn",
        )
        assert side_task_pca is not None
        assert side_task_pca.metadata["scope_tier"] == "document"
        assert doc_pca in side_task_pca.metadata["sources"]
        assert "Trong môn" in side_task_pca.metadata["scope_label"]

        _, _, _, side_task_bio = multi_rt._prepare_side_frame_task(
            user_id="u1",
            target_file=doc_svm,
            target_section="Lecture 1: SVM",
            query="mitosis cell division identical",
        )
        assert side_task_bio is not None
        assert side_task_bio.metadata["scope_tier"] == "library"
        assert doc_bio in side_task_bio.metadata["sources"]
        assert "Liên môn" in side_task_bio.metadata["scope_label"]
    finally:
        vector.close()
