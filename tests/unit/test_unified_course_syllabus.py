"""Unit tests for Unified Multi-File Course Syllabus merger, API, and RuntimeEngine dispatch."""

import json
import threading
import uuid
from typing import Any, Dict, List
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from api.app import create_app
from api.dependencies import get_learning_app
from application.contracts import IngestDocumentRequest
from application.facade import LearningApplication
from application.project_studio_service import ProjectStudioService
from application.syllabus_merger import (
    CourseSyllabusBuilder,
    _strip_container_prefix,
    classify_slice_role,
)
from database.semantic_dag import Neo4jManager
from database.structural_db import QdrantVectorStore
from runtime.engine import RuntimeEngine


class _TopicBandEmbedder:
    """Deterministic multi-band 384-d embedder for offline unit testing."""

    BANDS = {
        "linalg": ("linear algebra", "vector space", "matrix", "đại số tuyến tính", "ma trận", "inner product"),
        "svm": ("svm", "support vector", "máy vector hỗ trợ", "hyperplane", "margin", "siêu phẳng"),
        "kernel": ("kernel", "rbf", "dual formulation", "mercer", "hàm nhân"),
        "l1": ("l1", "lasso", "sparsity", "l1 regularization"),
        "l2": ("l2", "ridge", "weight decay", "l2 regularization"),
        "bfs": ("bfs", "breadth first", "breadth-first"),
        "dfs": ("dfs", "depth first", "depth-first"),
    }

    def embed_query(self, text: str) -> List[float]:
        low = str(text or "").lower()
        vec = [0.0] * 384
        matched_any = False
        band_keys = list(self.BANDS.keys())
        for b_idx, b_key in enumerate(band_keys):
            if any(tok in low for tok in self.BANDS[b_key]):
                matched_any = True
                start = b_idx * 48
                for i in range(start, start + 48):
                    vec[i] = 1.0
        if not matched_any:
            for i in range(336, 384):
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
    llm.chat_llm = None
    llm.fast_llm = None
    llm.generate_source_briefing.return_value = (
        {"synopsis": "Unified course synopsis", "key_themes": ["SVM", "Linear Algebra"], "podcast_script": "Script"},
        None,
    )
    llm.chat_completion.return_value = json.dumps({"response": "Synthesized answer.", "verified_concepts": []})
    return llm


def _make_harness(monkeypatch, tmp_path):
    monkeypatch.setattr("database.structural_db.LocalFastEmbedder", _TopicBandEmbedder)
    dag = _make_offline_dag(tmp_path)
    vector = QdrantVectorStore(host="127.0.0.1", port=19996, local_data_dir=str(tmp_path))
    llm = _make_mock_llm_service()
    runtime = RuntimeEngine(vector_db=vector, graph_db=dag, llm_service=llm)

    ingestion = MagicMock()
    prioritized_calls: list[tuple[str, str]] = []

    def _get_status(fn: str) -> Dict[str, Any]:
        rows = [
            r for r in (vector.get_section_exact(fn, "") or [])
            if (r.get("metadata") or {}).get("type", "section_anchor") != "curriculum_group"
        ]
        sec_map = {
            str((r.get("metadata") or {}).get("section") or ""): str((r.get("metadata") or {}).get("ingestion_status") or "ready")
            for r in rows
            if (r.get("metadata") or {}).get("section")
        }
        ready_cnt = sum(1 for v in sec_map.values() if v == "ready")
        total = len(sec_map)
        return {
            "file_name": fn,
            "status": "processing" if any(v == "pending" for v in sec_map.values()) else "completed",
            "completed": ready_cnt,
            "total": total,
            "percent": round((ready_cnt / total) * 100.0, 1) if total else 100.0,
            "sections": sec_map,
        }

    def _prioritize(fn: str, sec: str, wait_seconds: float = 0.0) -> Dict[str, Any]:
        prioritized_calls.append((fn, sec))
        return {"file_name": fn, "section": sec, "status": "prioritized"}

    ingestion.get_ingestion_status.side_effect = _get_status
    ingestion.prioritize_section.side_effect = _prioritize
    ingestion.llm_service = llm

    app_facade = LearningApplication(
        ingestion=ingestion,
        runtime_engine=runtime,
        vector_store=vector,
        graph_store=dag,
    )
    return app_facade, dag, vector, runtime, prioritized_calls


def test_cross_lingual_alignment_role_synthesis_and_collision_safe_assets(monkeypatch, tmp_path):
    facade, dag, vector, _, _ = _make_harness(monkeypatch, tmp_path)
    course = dag.create_course("Machine Learning CS101", course_id="course_ml_01")
    cid = course["course_id"]

    slide_doc = "doc_slide__Lecture3_SVM.pdf"
    textbook_doc = "doc_book__Giao_Trinh_ML.pdf"
    practice_doc = "doc_ex__Bai_Tap_SVM.docx"
    dag.attach_document_to_course(course_id=cid, doc_id=slide_doc, display_name="Lecture 3 Slides")
    dag.attach_document_to_course(course_id=cid, doc_id=textbook_doc, display_name="Giáo trình ML")
    dag.attach_document_to_course(course_id=cid, doc_id=practice_doc, display_name="Bài tập SVM")

    shared_para = "Support Vector Machine finds the maximum margin hyperplane separating two classes in feature space."
    vector.upsert_section(
        f"{shared_para}\n\nSlide key takeaway: Support vectors lie directly on the margin boundaries.",
        {
            "source": slide_doc,
            "section": "Tuần 3: Support Vector Machine (SVM)",
            "Chapter": "Week 3 Slides",
            "seq_id": 0,
            "start_page": 1,
            "end_page": 2,
            "main_entities": ["Support Vector Machine", "Margin"],
            "visual_figures_json": json.dumps([
                {"figure_id": "fig_s1", "title": "SVM Slide Diagram", "page_number": 1, "image_url": "/assets/slide/p1.png"}
            ]),
            "page_images_json": json.dumps([
                {"page_number": 1, "image_url": "/assets/slide/page_1.png"},
                {"page_number": 2, "image_url": "/assets/slide/page_2.png"},
            ]),
        },
        _pid("slide_svm"),
    )
    vector.upsert_section(
        f"{shared_para}\n\nMathematical proof: Minimize 0.5 ||w||^2 subject to y_i (w^T x_i + b) >= 1 via Lagrangian duality.",
        {
            "source": textbook_doc,
            "section": "Chương 4: Máy Vector Hỗ Trợ (SVM)",
            "Chapter": "Chương 4: Phân lớp biên cực đại",
            "seq_id": 0,
            "start_page": 1,
            "end_page": 2,
            "main_entities": ["Máy vector hỗ trợ", "SVM"],
            "visual_figures_json": json.dumps([
                {"figure_id": "fig_b1", "title": "Lagrange Margin Geometry", "page_number": 1, "image_url": "/assets/book/p1.png"}
            ]),
            "page_images_json": json.dumps([
                {"page_number": 1, "image_url": "/assets/book/page_1.png"},
                {"page_number": 2, "image_url": "/assets/book/page_2.png"},
            ]),
        },
        _pid("book_svm"),
    )
    vector.upsert_section(
        "Bài 1: Tính siêu phẳng phân tách và các support vectors cho tập 4 điểm dữ liệu tuyến tính.\nCâu 2: Giải bài toán đối ngẫu Lagrange.",
        {
            "source": practice_doc,
            "section": "Bài tập SVM",
            "Chapter": "Bài tập tuần 3",
            "seq_id": 0,
            "main_entities": ["SVM", "Support Vector"],
        },
        _pid("ex_svm"),
    )

    assert (
        classify_slice_role(
            doc_id=slide_doc,
            display_name="Lecture 3 Slides",
            section_title="Tuần 3: Support Vector Machine (SVM)",
            content="",
        )
        == "skeleton"
    )
    assert (
        classify_slice_role(
            doc_id=practice_doc,
            display_name="Bài tập SVM",
            section_title="Bài tập SVM",
            content="Bài 1: Tính siêu phẳng",
        )
        == "practice"
    )

    view = facade.get_course_syllabus_view(cid, user_id="u_test")
    assert view is not None
    assert view["virtual_file_name"] == f"course::{cid}"
    assert len(view["units"]) == 1, f"Expected all 3 SVM files to merge into 1 unit, got {len(view['units'])}"

    unit = view["units"][0]
    roles = {sl["role"] for sl in unit["source_slices"]}
    assert roles == {"skeleton", "deep_theory", "practice"}

    sec = view["sections"][0]
    assert sec["dedup_ratio"] > 0.0
    assert sec["macro_context"] if "macro_context" in sec else sec["page_content"]
    assert sec["page_content"].count(shared_para) == 1

    # Page 1 and Page 2 from BOTH PDFs must survive with distinct (source_file, page_number) identities
    page_keys = {(pg.get("source_file"), pg.get("page_number")) for pg in sec["page_images"]}
    assert len(page_keys) == 4
    assert (slide_doc, 1) in page_keys
    assert (textbook_doc, 1) in page_keys

    fig_sources = {fg.get("source_file"): fg.get("source_label") for fg in sec["figures"]}
    assert fig_sources[slide_doc] == "Lecture 3 Slides"
    assert fig_sources[textbook_doc] == "Giáo trình ML"

    # Role-aware synthesized beats should order skeleton -> deep_theory -> practice
    beats = sec["teaching_beats"]
    assert len(beats) >= 3
    assert any(b.get("archetype") == "worked_example" for b in beats)


def test_sibling_contrast_guard_and_same_file_barrier(monkeypatch, tmp_path):
    facade, dag, vector, _, _ = _make_harness(monkeypatch, tmp_path)
    course = dag.create_course("Algorithms & Regularization", course_id="course_sib")
    cid = course["course_id"]

    d1 = "doc_a__notes.md"
    d2 = "doc_b__slides.pdf"
    dag.attach_document_to_course(course_id=cid, doc_id=d1, display_name="Notes")
    dag.attach_document_to_course(course_id=cid, doc_id=d2, display_name="Slides")

    # Contrasting siblings across different files: BFS vs DFS, L1 vs L2, plus two sections inside d1
    vector.upsert_section(
        "L1 Regularization (Lasso) uses sum of |w_i| encouraging sparsity.",
        {"source": d1, "section": "Week 2: L1 Regularization", "Chapter": "Reg", "seq_id": 0, "main_entities": ["L1 Regularization"]},
        _pid("l1_d1"),
    )
    vector.upsert_section(
        "BFS (Breadth-First Search) traverses graphs level by level with a queue.",
        {"source": d1, "section": "BFS Graph Traversal", "Chapter": "Graphs", "seq_id": 1, "main_entities": ["BFS"]},
        _pid("bfs_d1"),
    )
    vector.upsert_section(
        "Another summary of SVM inside Notes file.",
        {"source": d1, "section": "SVM Overview", "Chapter": "SVM", "seq_id": 2, "main_entities": ["SVM"]},
        _pid("svm_d1_a"),
    )
    vector.upsert_section(
        "Yet another SVM section in the SAME Notes file must stay separate.",
        {"source": d1, "section": "SVM Margin Notes", "Chapter": "SVM", "seq_id": 3, "main_entities": ["SVM"]},
        _pid("svm_d1_b"),
    )
    vector.upsert_section(
        "L2 Regularization (Ridge) penalizes sum of w_i^2 for weight decay.",
        {"source": d2, "section": "Chapter 2: L2 Regularization", "Chapter": "Reg", "seq_id": 0, "main_entities": ["L2 Regularization"]},
        _pid("l2_d2"),
    )
    vector.upsert_section(
        "DFS (Depth-First Search) explores deepest branch first using a stack.",
        {"source": d2, "section": "DFS Graph Traversal", "Chapter": "Graphs", "seq_id": 1, "main_entities": ["DFS"]},
        _pid("dfs_d2"),
    )

    view = facade.get_course_syllabus_view(cid, user_id="u_test")
    assert view is not None
    # None of (L1 vs L2), (BFS vs DFS), or (SVM Overview vs SVM Margin Notes in same doc) should merge!
    assert len(view["units"]) == 6
    for u in view["units"]:
        doc_ids_in_unit = [sl["doc_id"] for sl in u["source_slices"]]
        assert len(doc_ids_in_unit) == len(set(doc_ids_in_unit))


def test_topological_prerequisite_ordering_independent_of_upload_order(monkeypatch, tmp_path):
    facade, dag, vector, _, _ = _make_harness(monkeypatch, tmp_path)
    course = dag.create_course("Topological ML", course_id="course_topo")
    cid = course["course_id"]

    # Deliberately attach Advanced topic FIRST and foundational Linear Algebra LAST!
    adv_doc = "doc_1__kernel.md"
    mid_doc = "doc_2__svm.md"
    base_doc = "doc_3__linalg.md"
    dag.attach_document_to_course(course_id=cid, doc_id=adv_doc, display_name="Kernel")
    dag.attach_document_to_course(course_id=cid, doc_id=mid_doc, display_name="SVM")
    dag.attach_document_to_course(course_id=cid, doc_id=base_doc, display_name="LinAlg")

    vector.upsert_section(
        "Kernel Trick maps data into higher dimensions using Mercer theorem.",
        {"source": adv_doc, "section": "Kernel Trick", "Chapter": "Advanced", "seq_id": 0, "main_entities": ["Kernel Trick"]},
        _pid("topo_kernel"),
    )
    vector.upsert_section(
        "SVM maximizes separating margin using inner products.",
        {"source": mid_doc, "section": "Support Vector Machine", "Chapter": "Core", "seq_id": 0, "main_entities": ["SVM"]},
        _pid("topo_svm"),
    )
    vector.upsert_section(
        "Linear Algebra inner products and vector spaces.",
        {"source": base_doc, "section": "Linear Algebra Foundations", "Chapter": "Foundations", "seq_id": 0, "main_entities": ["Linear Algebra"]},
        _pid("topo_linalg"),
    )

    dag._memory_concepts["c_linalg"] = {"id": "c_linalg", "canonical_name": "Linear Algebra", "display_label": "Linear Algebra"}
    dag._memory_concepts["c_svm"] = {"id": "c_svm", "canonical_name": "SVM", "display_label": "SVM"}
    dag._memory_concepts["c_kernel"] = {"id": "c_kernel", "canonical_name": "Kernel Trick", "display_label": "Kernel Trick"}
    dag._memory_edges.extend([
        {"source": "c_linalg", "target": "c_svm", "relation": "PREREQUISITE_OF"},
        {"source": "c_svm", "target": "c_kernel", "relation": "PREREQUISITE_OF"},
    ])

    view = facade.get_course_syllabus_view(cid, user_id="u_test")
    ordered_titles = [u["title"] for u in view["units"]]
    assert ordered_titles == [
        "Linear Algebra Foundations",
        "Support Vector Machine",
        "Kernel Trick",
    ]


def test_incremental_attach_preserves_unit_id_marks_supplement_and_prunes_on_delete(monkeypatch, tmp_path):
    facade, dag, vector, _, _ = _make_harness(monkeypatch, tmp_path)
    course = dag.create_course("Incremental Course", course_id="course_inc")
    cid = course["course_id"]

    d1 = "doc_1__svm_intro.pdf"
    dag.attach_document_to_course(course_id=cid, doc_id=d1, display_name="SVM Intro")
    vector.upsert_section(
        "SVM basics and margin geometry.",
        {"source": d1, "section": "Support Vector Machine (SVM)", "Chapter": "Ch1", "seq_id": 0, "main_entities": ["SVM"]},
        _pid("inc_d1"),
    )

    v1 = facade.get_course_syllabus_view(cid, user_id="u_inc")
    orig_unit_id = v1["units"][0]["unit_id"]
    orig_title = v1["units"][0]["title"]

    # Student finishes studying this unit on the virtual course document
    dag.save_section_handover(
        "u_inc",
        f"course::{cid}",
        orig_title,
        {"summary_text": "Mastered SVM basics", "from_section": orig_title},
    )

    # Attach supplementary practice file later
    d2 = "doc_2__svm_exercises.docx"
    dag.attach_document_to_course(course_id=cid, doc_id=d2, display_name="SVM Exercises")
    vector.upsert_section(
        "Bài 1: Chứng minh lề hình học SVM bằng 1/||w||.",
        {"source": d2, "section": "Bài tập SVM", "Chapter": "Practice", "seq_id": 0, "main_entities": ["SVM"]},
        _pid("inc_d2"),
    )

    v2 = facade.get_course_syllabus_view(cid, user_id="u_inc")
    assert len(v2["units"]) == 1
    u2 = v2["units"][0]
    assert u2["unit_id"] == orig_unit_id
    assert u2["title"] == orig_title
    assert u2["has_new_supplement"] is True
    new_flags = {sl["doc_id"]: sl.get("is_supplementary_new") for sl in u2["source_slices"]}
    assert new_flags[d1] is False
    assert new_flags[d2] is True

    # Delete the supplementary file -> unit remains intact without the deleted slice or stale supplement flag
    facade.delete_document(d2)
    v3 = facade.get_course_syllabus_view(cid, user_id="u_inc")
    assert len(v3["units"]) == 1
    assert [sl["doc_id"] for sl in v3["units"][0]["source_slices"]] == [d1]
    assert v3["units"][0]["has_new_supplement"] is False


def test_virtual_course_api_routes_and_runtime_auto_qa_scoping(monkeypatch, tmp_path):
    facade, dag, vector, runtime, prioritized_calls = _make_harness(monkeypatch, tmp_path)
    course = dag.create_course("GNN Seminar", course_id="course_gnn")
    cid = course["course_id"]
    vfile = f"course::{cid}"

    d_slide = "doc_1__gnn_slide.pdf"
    d_book = "doc_2__gnn_book.pdf"
    dag.attach_document_to_course(course_id=cid, doc_id=d_slide, display_name="GNN Slides")
    dag.attach_document_to_course(course_id=cid, doc_id=d_book, display_name="GNN Book")

    vector.upsert_section(
        "Graph Neural Networks pass messages along edges.",
        {
            "source": d_slide,
            "section": "Message Passing GNN",
            "Chapter": "Ch1",
            "seq_id": 0,
            "ingestion_status": "pending",
            "main_entities": ["SVM"],
        },
        _pid("gnn_s1"),
    )
    vector.upsert_section(
        "Deep theory of Message Passing Neural Networks and neighborhood aggregation.",
        {
            "source": d_book,
            "section": "Chương 1: Message Passing Neural Networks",
            "Chapter": "Ch1",
            "seq_id": 0,
            "ingestion_status": "ready",
            "main_entities": ["SVM"],
        },
        _pid("gnn_b1"),
    )

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade
    client = TestClient(app)

    res = client.get(f"/api/courses/{cid}/syllabus", params={"user_id": "u_api"})
    assert res.status_code == 200
    payload = res.json()
    assert payload["course_id"] == cid
    assert payload["virtual_file_name"] == vfile
    assert len(payload["sections"]) == 1
    unit_title = payload["sections"][0]["section"]
    assert payload["ingestion_status"]["sections"][unit_title] == "pending"

    res_doc = client.get(f"/api/documents/{vfile}", params={"user_id": "u_api"})
    assert res_doc.status_code == 200
    assert unit_title in [sec for secs in res_doc.json()["table_of_contents"].values() for sec in secs]

    res_prio = client.post(f"/api/documents/{vfile}/prioritize", json={"section": unit_title, "wait_seconds": 0.0})
    assert res_prio.status_code == 200
    assert len(prioritized_calls) == 2

    # RuntimeEngine AUTO_QA on virtual course + unit must treat slices inside the active unit as in-section (no false foreign expansion)
    monkeypatch.setattr(
        runtime,
        "_probe_across_files",
        lambda query, doc_ids, limit=5: [
            {
                "source": d_book,
                "section": "Chương 1: Message Passing Neural Networks",
                "page_content": "Neighborhood aggregation formula.",
                "score": 0.92,
                "metadata": {"source": d_book, "section": "Chương 1: Message Passing Neural Networks"},
            }
        ],
    )
    ctx = runtime._resolve_auto_qa_context(
        action_mode="AUTO_QA",
        query="Explain neighborhood aggregation",
        target_file=vfile,
        target_section=unit_title,
        user_id="u_api",
    )
    assert ctx["scope_tier"] == "section"
    assert set(ctx["sources"]) == {d_slide, d_book}

    briefing, err = runtime.get_source_briefing(vfile, language="en")
    assert err is None
    assert briefing["synopsis"] == "Unified course synopsis"


def test_prefix_boilerplate_guards_and_untaught_title_upgrade(monkeypatch, tmp_path):
    assert (
        _strip_container_prefix("Bài tập: Support Vector Machine (SVM) (Overview)")
        == "Support Vector Machine (SVM)"
    )
    assert _strip_container_prefix("Section 12.4.") == "Section 12.4"

    facade, dag, vector, _, _ = _make_harness(monkeypatch, tmp_path)
    course = dag.create_course("Title Upgrade Course", course_id="course_upg")
    cid = course["course_id"]

    doc_ex = "doc_1__svm_ex.docx"
    doc_book = "doc_2__svm_book.pdf"
    doc_intro = "doc_3__svm_intro.pdf"
    dag.attach_document_to_course(course_id=cid, doc_id=doc_ex, display_name="Bài tập SVM")

    vector.upsert_section(
        "Bài 1: Tính biên SVM.",
        {"source": doc_ex, "section": "Bài tập: Support Vector Machine (SVM)", "Chapter": "Bài tập", "seq_id": 0, "main_entities": ["SVM"]},
        _pid("upg_ex"),
    )
    v1 = facade.get_course_syllabus_view(cid, user_id="u_upg")
    orig_uid = v1["units"][0]["unit_id"]
    assert v1["units"][0]["title"] == "Support Vector Machine (SVM)"

    # Attach textbook later while unit is still untaught -> title upgrades to deep_theory textbook title while unit_id stays identical!
    dag.attach_document_to_course(course_id=cid, doc_id=doc_book, display_name="Giáo trình SVM")
    vector.upsert_section(
        "Lý thuyết chuyên sâu về Máy Vector Hỗ Trợ (SVM).",
        {"source": doc_book, "section": "Chương 4: Máy Vector Hỗ Trợ (SVM)", "Chapter": "Chương 4: SVM", "seq_id": 0, "main_entities": ["SVM"]},
        _pid("upg_book"),
    )
    dag.attach_document_to_course(course_id=cid, doc_id=doc_intro, display_name="Slide Giới thiệu")
    vector.upsert_section(
        "Tổng quan tài liệu môn học.",
        {"source": doc_intro, "section": "General Chapter: Introduction (Overview)", "Chapter": "Mở đầu", "seq_id": 0, "main_entities": ["SVM"]},
        _pid("upg_intro"),
    )

    v2 = facade.get_course_syllabus_view(cid, user_id="u_upg")
    assert len(v2["units"]) == 2
    svm_unit = next(u for u in v2["units"] if u["unit_id"] == orig_uid)
    assert svm_unit["title"] == "Máy Vector Hỗ Trợ (SVM)"
    intro_unit = next(u for u in v2["units"] if u["unit_id"] != orig_uid)
    assert len(intro_unit["source_slices"]) == 1


def test_multidoc_chapter_and_milestone_order_deterministic_under_reversed_uuids(monkeypatch, tmp_path):
    facade, dag, vector, _, _ = _make_harness(monkeypatch, tmp_path)
    studio = ProjectStudioService(graph_store=dag, vector_store=vector)

    reversed_uuids = iter([
        uuid.UUID("ffffffff-0000-4000-8000-000000000001"),
        uuid.UUID("00000000-0000-4000-8000-000000000002"),
        uuid.UUID("00000001-0000-4000-8000-000000000003"),
        uuid.UUID("00000002-0000-4000-8000-000000000004"),
    ])
    monkeypatch.setattr("application.syllabus_merger.uuid.uuid4", lambda: next(reversed_uuids))

    course = dag.create_course("Deterministic MultiDoc Course", course_id="course_det_order")
    cid = course["course_id"]

    d1 = "doc_1__intro.md"
    dag.attach_document_to_course(course_id=cid, doc_id=d1, display_name="Doc 1 Intro")
    dag.save_table_of_contents(d1, {"Chapter 1: Intro": ["Linear Algebra Basics"]})
    vector.upsert_section(
        "Linear algebra vector space and matrix foundations.",
        {"source": d1, "section": "Linear Algebra Basics", "Chapter": "Chapter 1: Intro", "seq_id": 0, "main_entities": ["Linear Algebra"]},
        _pid("det_d1_s1"),
    )

    syl_1 = facade.get_course_syllabus_view(cid, user_id="u_det")
    assert [u["chapter"] for u in syl_1["units"]] == ["Chapter 1: Intro"]
    u_d1_id = syl_1["units"][0]["unit_id"]
    assert u_d1_id == "unit_ffffffff"

    sel_state = studio.select_project(
        course_id=cid,
        user_id="u_det",
        selection_mode="custom",
        custom_title="Course Capstone",
    )
    assert sel_state.enabled is True
    assert [m.linked_chapter for m in sel_state.workspace.milestones] == ["Chapter 1: Intro"]

    d2 = "doc_2__followup.md"
    dag.attach_document_to_course(course_id=cid, doc_id=d2, display_name="Doc 2 Followup")
    dag.save_table_of_contents(d2, {"Chapter 2: Alpha": ["SVM Margin"], "Chapter 3: Beta": ["Kernel Trick"]})
    vector.upsert_section(
        "Support vector machine margin hyperplane geometry.",
        {"source": d2, "section": "SVM Margin", "Chapter": "Chapter 2: Alpha", "seq_id": 0, "main_entities": ["SVM"]},
        _pid("det_d2_s1"),
    )
    vector.upsert_section(
        "Kernel trick RBF dual formulation.",
        {"source": d2, "section": "Kernel Trick", "Chapter": "Chapter 3: Beta", "seq_id": 1, "main_entities": ["Kernel"]},
        _pid("det_d2_s2"),
    )

    syl_2 = facade.get_course_syllabus_view(cid, user_id="u_det")
    assert [u["chapter"] for u in syl_2["units"]] == [
        "Chapter 1: Intro",
        "Chapter 2: Alpha",
        "Chapter 3: Beta",
    ]
    assert list(syl_2["table_of_contents"].keys()) == [
        "Chapter 1: Intro",
        "Chapter 2: Alpha",
        "Chapter 3: Beta",
    ]
    # Prove d2 unit_ids actually sort lexicographically before d1's unit_id
    u_d2_ids = [u["unit_id"] for u in syl_2["units"][1:]]
    assert all(uid < u_d1_id for uid in u_d2_ids)

    # Verify doc_order and rel_pos persisted on source_slices
    assert syl_2["units"][0]["source_slices"][0]["doc_order"] == 0
    assert syl_2["units"][0]["source_slices"][0]["rel_pos"] == 0.0
    assert syl_2["units"][1]["source_slices"][0]["doc_order"] == 1
    assert syl_2["units"][1]["source_slices"][0]["rel_pos"] == 0.0
    assert syl_2["units"][2]["source_slices"][0]["doc_order"] == 1
    assert syl_2["units"][2]["source_slices"][0]["rel_pos"] == 0.5

    synced = studio.sync_milestones_with_syllabus(course_id=cid, user_id="u_det", syllabus=syl_2)
    assert synced.workspace is not None
    assert [m.linked_chapter for m in synced.workspace.milestones] == [
        "Chapter 1: Intro",
        "Chapter 2: Alpha",
        "Chapter 3: Beta",
    ]
    assert [m.order_index for m in synced.workspace.milestones] == [0, 1, 2]

    # Re-sorting persisted units (without _raw_slices) remains deterministic even if reversed
    builder = CourseSyllabusBuilder(vector_store=vector, graph_store=dag)
    resorted = builder._topological_sort_clusters(list(reversed(syl_2["units"])))
    assert [u["chapter"] for u in resorted] == [
        "Chapter 1: Intro",
        "Chapter 2: Alpha",
        "Chapter 3: Beta",
    ]


def test_topological_sort_clusters_persisted_slices_and_empty_slices_type_safe():
    builder = CourseSyllabusBuilder(vector_store=None, graph_store=None)
    units = [
        {
            "unit_id": "unit_00000000",
            "title": "Second Doc Unit",
            "chapter": "Chapter 2",
            "source_slices": [
                {
                    "doc_id": "d2.md",
                    "section": "S2",
                    "role": "deep_theory",
                    "doc_order": 1,
                    "seq_id": 0,
                    "rel_pos": 0.0,
                    "main_entities": [],
                }
            ],
        },
        {
            "unit_id": "unit_empty",
            "title": "Empty Slice Unit",
            "chapter": "Chapter Empty",
            "source_slices": [],
        },
        {
            "unit_id": "unit_ffffffff",
            "title": "First Doc Unit",
            "chapter": "Chapter 1",
            "source_slices": [
                {
                    "doc_id": "d1.md",
                    "section": "S1",
                    "role": "deep_theory",
                    "doc_order": 0,
                    "seq_id": 0,
                    "rel_pos": 0.0,
                    "main_entities": [],
                }
            ],
        },
    ]
    ordered = builder._topological_sort_clusters(units)
    assert len(ordered) == 3
    non_empty_ids = [u["unit_id"] for u in ordered if u["source_slices"]]
    assert non_empty_ids == ["unit_ffffffff", "unit_00000000"]


def test_multichapter_sequential_doc_attach_preserves_chapter_and_milestone_order(monkeypatch, tmp_path):
    facade, dag, vector, _, _ = _make_harness(monkeypatch, tmp_path)
    studio = ProjectStudioService(graph_store=dag, vector_store=vector)

    descending_uuids = iter([
        uuid.UUID("ffffffff-0000-4000-8000-000000000001"),
        uuid.UUID("eeeeeeee-0000-4000-8000-000000000002"),
        uuid.UUID("00000003-0000-4000-8000-000000000003"),
        uuid.UUID("00000002-0000-4000-8000-000000000004"),
        uuid.UUID("00000001-0000-4000-8000-000000000005"),
        uuid.UUID("00000000-0000-4000-8000-000000000006"),
    ])
    monkeypatch.setattr("application.syllabus_merger.uuid.uuid4", lambda: next(descending_uuids))

    course = dag.create_course("Sequential MultiChapter Course", course_id="course_seq_multi")
    cid = course["course_id"]

    d1 = "doc_1__foundations.md"
    dag.attach_document_to_course(course_id=cid, doc_id=d1, display_name="Doc 1 Foundations")
    dag.save_table_of_contents(
        d1,
        {
            "Chapter 1: Vectors": ["Vector Basics"],
            "Chapter 2: Eigenvalues": ["Eigen Decomposition"],
        },
    )
    vector.upsert_section(
        "Linear algebra vector space and dot products.",
        {"source": d1, "section": "Vector Basics", "Chapter": "Chapter 1: Vectors", "seq_id": 0, "main_entities": ["Vectors"]},
        _pid("seq_d1_s1"),
    )
    vector.upsert_section(
        "Support vector machine margin and hyperplane geometry.",
        {"source": d1, "section": "Eigen Decomposition", "Chapter": "Chapter 2: Eigenvalues", "seq_id": 1, "main_entities": ["Eigenvalues"]},
        _pid("seq_d1_s2"),
    )

    dag.save_section_handover("u_seq", d1, "Vector Basics", {"summary": "Completed Vectors"})
    dag.mark_concept_as_learned("u_seq", "Vectors")

    sel_state = studio.select_project(
        course_id=cid,
        user_id="u_seq",
        selection_mode="custom",
        custom_title="Linear Algebra Capstone",
    )
    assert sel_state.enabled is True
    assert [m.linked_chapter for m in sel_state.workspace.milestones] == [
        "Chapter 1: Vectors",
        "Chapter 2: Eigenvalues",
    ]
    assert [m.status for m in sel_state.workspace.milestones] == ["completed", "available"]
    ms_ch2_id = sel_state.workspace.milestones[1].milestone_id
    assert sel_state.workspace.active_milestone_id == ms_ch2_id

    d2 = "doc_2__advanced.md"
    dag.attach_document_to_course(course_id=cid, doc_id=d2, display_name="Doc 2 Advanced")
    dag.save_table_of_contents(
        d2,
        {
            "Chapter 3: SVD": ["Singular Value Decomposition"],
            "Chapter 4: PCA": ["Principal Components"],
        },
    )
    vector.upsert_section(
        "Kernel trick RBF dual formulation and Mercer theorem.",
        {"source": d2, "section": "Singular Value Decomposition", "Chapter": "Chapter 3: SVD", "seq_id": 0, "main_entities": ["SVD"]},
        _pid("seq_d2_s1"),
    )
    vector.upsert_section(
        "Breadth-first graph traversal and BFS queue ordering.",
        {"source": d2, "section": "Principal Components", "Chapter": "Chapter 4: PCA", "seq_id": 1, "main_entities": ["PCA"]},
        _pid("seq_d2_s2"),
    )

    syl_2 = facade.get_course_syllabus_view(cid, user_id="u_seq")
    expected_chapters = [
        "Chapter 1: Vectors",
        "Chapter 2: Eigenvalues",
        "Chapter 3: SVD",
        "Chapter 4: PCA",
    ]
    assert [u["chapter"] for u in syl_2["units"]] == expected_chapters
    assert list(syl_2["table_of_contents"].keys()) == expected_chapters

    synced = studio.sync_milestones_with_syllabus(course_id=cid, user_id="u_seq", syllabus=syl_2)
    assert synced.workspace is not None
    assert [m.linked_chapter for m in synced.workspace.milestones] == expected_chapters
    assert [m.status for m in synced.workspace.milestones] == ["completed", "available", "locked", "locked"]
    assert synced.workspace.active_milestone_id == ms_ch2_id


def test_merged_supplement_slice_in_d2_preserves_d1_chapter_order(monkeypatch, tmp_path):
    facade, dag, vector, _, _ = _make_harness(monkeypatch, tmp_path)

    reversed_uuids = iter([
        uuid.UUID("ffffffff-0000-4000-8000-000000000001"),
        uuid.UUID("00000001-0000-4000-8000-000000000002"),
        uuid.UUID("00000000-0000-4000-8000-000000000003"),
    ])
    monkeypatch.setattr("application.syllabus_merger.uuid.uuid4", lambda: next(reversed_uuids))

    course = dag.create_course("Merged Supplement Order Course", course_id="course_merged_supp")
    cid = course["course_id"]

    d1 = "doc_1__core.md"
    dag.attach_document_to_course(course_id=cid, doc_id=d1, display_name="Doc 1 Core")
    dag.save_table_of_contents(
        d1,
        {
            "Chapter 1: Foundations": ["Linear Algebra Foundations"],
            "Chapter 2: Classifiers": ["Support Vector Machine (SVM)"],
        },
    )
    vector.upsert_section(
        "Linear algebra vector space and matrix operations.",
        {
            "source": d1,
            "section": "Linear Algebra Foundations",
            "Chapter": "Chapter 1: Foundations",
            "seq_id": 0,
            "main_entities": ["Linear Algebra"],
        },
        _pid("supp_d1_s1"),
    )
    vector.upsert_section(
        "Support vector machine maximum margin hyperplane theory.",
        {
            "source": d1,
            "section": "Support Vector Machine (SVM)",
            "Chapter": "Chapter 2: Classifiers",
            "seq_id": 1,
            "main_entities": ["SVM"],
        },
        _pid("supp_d1_s2"),
    )

    d2 = "doc_2__exercises.md"
    dag.attach_document_to_course(course_id=cid, doc_id=d2, display_name="Doc 2 Exercises")
    dag.save_table_of_contents(d2, {"Chapter 3: Practice": ["Bài tập SVM"]})
    vector.upsert_section(
        "Bài tập thực hành support vector machine margin hyperplane.",
        {
            "source": d2,
            "section": "Bài tập SVM",
            "Chapter": "Chapter 3: Practice",
            "seq_id": 0,
            "main_entities": ["SVM"],
        },
        _pid("supp_d2_s1"),
    )

    syl = facade.get_course_syllabus_view(cid, user_id="u_supp")
    assert len(syl["units"]) == 2
    assert syl["units"][0]["chapter"] == "Chapter 1: Foundations"
    assert syl["units"][1]["chapter"] == "Chapter 2: Classifiers"
    assert syl["units"][1]["unit_id"] < syl["units"][0]["unit_id"]

    builder = CourseSyllabusBuilder(vector_store=vector, graph_store=dag)
    resorted = builder._topological_sort_clusters(list(reversed(syl["units"])))
    assert [u["chapter"] for u in resorted] == [
        "Chapter 1: Foundations",
        "Chapter 2: Classifiers",
    ]


def test_sync_milestones_never_locks_previously_available_milestone(monkeypatch, tmp_path):
    facade, dag, vector, _, _ = _make_harness(monkeypatch, tmp_path)
    studio = ProjectStudioService(graph_store=dag, vector_store=vector)

    course = dag.create_course("Available Preservation Course", course_id="course_avail_preserve")
    cid = course["course_id"]
    d1 = "doc_avail.md"
    dag.attach_document_to_course(course_id=cid, doc_id=d1, display_name="Doc Avail")
    dag.save_table_of_contents(
        d1,
        {
            "Chapter 1: Vectors": ["Vectors Sec"],
            "Chapter 2: Eigenvalues": ["Eigen Sec"],
        },
    )
    vector.upsert_section(
        "Vector space basics.",
        {"source": d1, "section": "Vectors Sec", "Chapter": "Chapter 1: Vectors", "seq_id": 0, "main_entities": ["Vectors"]},
        _pid("avail_d1_s1"),
    )
    vector.upsert_section(
        "Eigenvalue decomposition.",
        {"source": d1, "section": "Eigen Sec", "Chapter": "Chapter 2: Eigenvalues", "seq_id": 1, "main_entities": ["Eigenvalues"]},
        _pid("avail_d1_s2"),
    )
    dag.save_section_handover("u_avail", d1, "Vectors Sec", {"summary": "Done Ch1"})

    sel_state = studio.select_project(
        course_id=cid,
        user_id="u_avail",
        selection_mode="custom",
        custom_title="Milestone Safety Project",
    )
    assert [m.status for m in sel_state.workspace.milestones] == ["completed", "available"]
    ms_ch2_id = sel_state.workspace.milestones[1].milestone_id
    assert sel_state.workspace.active_milestone_id == ms_ch2_id

    custom_syllabus = {
        "course_id": cid,
        "units": [
            {
                "unit_id": "u_ch1",
                "chapter": "Chapter 1: Vectors",
                "title": "Vectors Sec",
                "source_slices": [{"doc_id": d1, "section": "Vectors Sec", "role": "deep_theory"}],
            },
            {
                "unit_id": "u_ch0",
                "chapter": "Chapter 0: Prerequisites",
                "title": "Matrix Prep",
                "source_slices": [{"doc_id": "doc_prereq.md", "section": "Matrix Prep", "role": "deep_theory"}],
            },
            {
                "unit_id": "u_ch2",
                "chapter": "Chapter 2: Eigenvalues",
                "title": "Eigen Sec",
                "source_slices": [{"doc_id": d1, "section": "Eigen Sec", "role": "deep_theory"}],
            },
        ],
        "table_of_contents": {
            "Chapter 1: Vectors": ["Vectors Sec"],
            "Chapter 0: Prerequisites": ["Matrix Prep"],
            "Chapter 2: Eigenvalues": ["Eigen Sec"],
        },
    }

    synced = studio.sync_milestones_with_syllabus(course_id=cid, user_id="u_avail", syllabus=custom_syllabus)
    assert synced.workspace is not None
    by_chap = {m.linked_chapter: m for m in synced.workspace.milestones}
    assert by_chap["Chapter 1: Vectors"].status == "completed"
    assert by_chap["Chapter 0: Prerequisites"].status == "available"
    assert by_chap["Chapter 2: Eigenvalues"].status == "available"
    assert synced.workspace.active_milestone_id == ms_ch2_id


def test_same_doc_chapter_order_immune_to_backward_prereq_edges_and_practice_head_merge(monkeypatch, tmp_path):
    facade, dag, vector, _, _ = _make_harness(monkeypatch, tmp_path)
    course = dag.create_course("Transformer — Attention Is All You Need", course_id="course_tf_order")
    cid = course["course_id"]

    pdf_doc = "doc_ce7e072d__Attention_Is_All_You_Need.pdf"
    md_doc = "doc_b3cdaa27__Transformer_Attention_Exercises.md"
    dag.attach_document_to_course(course_id=cid, doc_id=pdf_doc, display_name="Attention Is All You Need (Paper PDF)")
    dag.attach_document_to_course(course_id=cid, doc_id=md_doc, display_name="Attention Practice Worksheet (MD)")

    # Mirror the exact grouped PDF TOC structure where 4 Why Self-Attention & 7 Conclusion share fallback doc title
    dag.save_table_of_contents(
        pdf_doc,
        {
            "Attention Is All You Need": [
                "Preamble & Overview",
                "1 Introduction",
                "4 Why Self-Attention",
                "7 Conclusion",
            ],
            "3 Model Architecture": [
                "3.1 Encoder and Decoder Stacks",
                "3.2 Attention",
            ],
            "5 Training": [
                "5.1 Training Data and Batching",
            ],
            "6 Results": [
                "6.1 Machine Translation",
            ],
        },
    )
    dag.save_table_of_contents(
        md_doc,
        {
            "Practice Worksheet: Scaled Dot-Product & Multi-Head Attention": [
                "3.2 Attention — Variance Proof & Dimensionality Drill",
            ],
        },
    )

    records = [
        ("Preamble & Overview", "Attention Is All You Need", 0, ["Transformer Architecture"]),
        ("1 Introduction", "Attention Is All You Need", 1, ["Recurrent Neural Network", "Attention Mechanism"]),
        ("3.1 Encoder and Decoder Stacks", "3 Model Architecture", 2, ["Encoder Stack", "Decoder Stack"]),
        ("3.2 Attention", "3 Model Architecture", 3, ["Scaled Dot-Product Attention", "Multi-Head Attention"]),
        ("4 Why Self-Attention", "Attention Is All You Need", 4, ["Self-Attention"]),
        ("5.1 Training Data and Batching", "5 Training", 5, ["Adam Optimizer", "Training Data"]),
        ("6.1 Machine Translation", "6 Results", 6, ["BLEU Score"]),
        ("7 Conclusion", "Attention Is All You Need", 7, ["Transformer Architecture"]),
    ]
    for sec, chap, seq, ents in records:
        vector.upsert_section(
            f"Content for {sec}",
            {"source": pdf_doc, "section": sec, "Chapter": chap, "seq_id": seq, "main_entities": ents},
            _pid(f"tf_{seq}"),
        )

    vector.upsert_section(
        "Bài 1: Prove variance of dot product in Scaled Dot-Product Attention.\nBài 2: Compute Multi-Head dimensions.",
        {
            "source": md_doc,
            "section": "3.2 Attention — Variance Proof & Dimensionality Drill",
            "Chapter": "Practice Worksheet: Scaled Dot-Product & Multi-Head Attention",
            "seq_id": 0,
            "main_entities": ["Scaled Dot-Product Attention", "Multi-Head Attention"],
        },
        _pid("tf_prac"),
    )

    # Inject noisy backward PREREQUISITE_OF edges from Ch.5/Ch.6 -> Ch.1/Ch.3
    dag._memory_concepts["c_opt"] = {"id": "c_opt", "canonical_name": "Adam Optimizer", "display_label": "Adam Optimizer"}
    dag._memory_concepts["c_attn"] = {"id": "c_attn", "canonical_name": "Attention Mechanism", "display_label": "Attention Mechanism"}
    dag._memory_concepts["c_bleu"] = {"id": "c_bleu", "canonical_name": "BLEU Score", "display_label": "BLEU Score"}
    dag._memory_concepts["c_enc"] = {"id": "c_enc", "canonical_name": "Encoder Stack", "display_label": "Encoder Stack"}
    dag._memory_edges.extend([
        {"source": "c_opt", "target": "c_attn", "relation": "PREREQUISITE_OF"},
        {"source": "c_bleu", "target": "c_enc", "relation": "PREREQUISITE_OF"},
    ])

    view = facade.get_course_syllabus_view(cid, user_id="u_tf")
    assert view is not None

    # 1. Practice drill merges cleanly into "Attention" -> 8 units total (no orphan 1-section worksheet chapter)
    assert len(view["units"]) == 8
    attn_unit = next(u for u in view["units"] if u["title"] == "Attention")
    assert {sl["role"] for sl in attn_unit["source_slices"]} == {"deep_theory", "practice"}

    # 2. Chapter order is strictly chronological (never 5 Training / 6 Results ahead of Intro / 3 Model Architecture)
    toc_chapters = list(view["table_of_contents"].keys())
    assert toc_chapters == [
        "Attention Is All You Need",
        "3 Model Architecture",
        "4 Why Self-Attention",
        "5 Training",
        "6 Results",
        "7 Conclusion",
    ]
    assert view["table_of_contents"]["Attention Is All You Need"] == [
        "Preamble & Overview",
        "Introduction",
    ]
    assert view["table_of_contents"]["3 Model Architecture"] == [
        "Encoder and Decoder Stacks",
        "Attention",
    ]




