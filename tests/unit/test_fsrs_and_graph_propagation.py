"""Unit tests for FSRS-4.5 scheduling, 1-hop PREREQUISITE_OF propagation, and /api/fsrs routes."""

from unittest.mock import MagicMock
from fastapi.testclient import TestClient

from api.app import create_app
from api.dependencies import get_learning_app, get_runtime_engine
from application.contracts import GradeQuizRequest
from application.facade import LearningApplication
from core.fsrs_scheduler import (
    DAY_MS,
    TEN_MIN_MS,
    compute_retrievability,
    create_initial_fsrs_card,
    preview_rating_intervals,
    schedule_fsrs_review,
)
from database.semantic_dag import Neo4jManager


def test_fsrs_math_retrievability_and_monotonic_intervals():
    now_ms = 1_750_000_000_000
    assert compute_retrievability(10.0, now_ms, now_ms=now_ms) == 1.0
    # Power-law half-life at t = 9 * S => R = 0.5
    assert abs(compute_retrievability(10.0, now_ms - 90 * DAY_MS, now_ms=now_ms) - 0.5) < 1e-6
    # Target ~90% retention around t = S
    r_at_s = compute_retrievability(10.0, now_ms - 10 * DAY_MS, now_ms=now_ms)
    assert abs(r_at_s - 0.9) < 1e-6

    lapse_init = create_initial_fsrs_card(rating=1, now_ms=now_ms)
    assert lapse_init["state"] == "relearning"
    assert lapse_init["lapses"] == 1
    assert lapse_init["next_review_ms"] == now_ms + TEN_MIN_MS

    good_init = create_initial_fsrs_card(rating=3, now_ms=now_ms)
    assert good_init["state"] == "review"
    assert good_init["lapses"] == 0
    assert good_init["interval_days"] >= 1.0

    later_ms = now_ms + int(good_init["interval_days"] * DAY_MS)
    c_forgot = schedule_fsrs_review(good_init, 1, now_ms=later_ms)
    c_hard = schedule_fsrs_review(good_init, 2, now_ms=later_ms)
    c_good = schedule_fsrs_review(good_init, 3, now_ms=later_ms)
    c_easy = schedule_fsrs_review(good_init, 4, now_ms=later_ms)

    assert c_forgot["lapses"] == 1
    assert c_forgot["interval_days"] == 0.0
    assert c_hard["interval_days"] <= c_good["interval_days"] <= c_easy["interval_days"]

    previews = preview_rating_intervals(good_init, now_ms=later_ms)
    assert set(previews.keys()) == {"1", "2", "3", "4"}
    assert "phút" in previews["1"]
    assert "ngày" in previews["3"]


def test_graph_fsrs_1hop_propagation_and_misconception_priority(tmp_path):
    db = Neo4jManager(
        uri="bolt://127.0.0.1:19999",
        user="neo4j",
        password="unused",
        local_data_dir=str(tmp_path),
    )
    t0 = 1_750_000_000_000
    db.save_knowledge_graph(
        nodes=[
            {"canonical_name": "LinearAlgebra", "display_label": "Đại số tuyến tính", "description": "Ma trận và vector"},
            {"canonical_name": "UnlearnedTopic", "display_label": "Chủ đề chưa học", "description": "Tiên quyết chưa học"},
            {"canonical_name": "Eigenvalues", "display_label": "Trị riêng", "description": "Giá trị riêng Av = lv"},
            {"canonical_name": "MatrixInverse", "display_label": "Ma trận nghịch đảo", "description": "Nghịch đảo khi det != 0"},
        ],
        edges=[
            {"source": "LinearAlgebra", "target": "Eigenvalues", "relation": "PREREQUISITE_OF"},
            {"source": "UnlearnedTopic", "target": "Eigenvalues", "relation": "PREREQUISITE_OF"},
        ],
        file_name="math.md",
        chapter_name="Ch1",
        section_title="Sec1",
        main_entities=["Eigenvalues", "MatrixInverse"],
    )

    db.mark_concept_as_learned("LinearAlgebra", user_id="guest_01")
    db.mark_concept_as_learned("Eigenvalues", user_id="guest_01")
    db.mark_concept_as_learned("MatrixInverse", user_id="guest_01")

    # Seed cards backdated by 5 days so both are due and LinearAlgebra starts with known stability
    seed_card = create_initial_fsrs_card(rating=3, now_ms=t0 - 5 * DAY_MS)
    db._fsrs_store()[("guest_01", "LinearAlgebra")] = dict(seed_card)
    db._fsrs_store()[("guest_01", "Eigenvalues")] = dict(seed_card)

    res = db.record_fsrs_review("guest_01", "Eigenvalues", rating=4, now_ms=t0)
    assert res["boosted_prerequisites"] == ["LinearAlgebra"]
    assert "UnlearnedTopic" not in res["boosted_prerequisites"]
    boosted_a = db._fsrs_store()[("guest_01", "LinearAlgebra")]
    assert boosted_a["stability"] > seed_card["stability"]
    assert boosted_a["next_review_ms"] > seed_card["next_review_ms"]

    # Introduce misconception on MatrixInverse -> must float to top of due queue
    db.mark_concept_misconception("MatrixInverse", "Nhầm định thức bằng 0 vẫn khả nghịch", user_id="guest_01")
    due = db.get_due_fsrs_cards("guest_01", file_name="math.md", now_ms=t0 + 10 * DAY_MS)
    assert len(due) >= 2
    assert due[0]["concept_id"] == "MatrixInverse"
    assert due[0]["has_misconception"] is True

    # Graph visual payload exposes FSRS retrievability percentage
    graph = db.get_global_visual_graph("guest_01", "math.md")
    eigen_node = next(n for n in graph["nodes"] if n["id"] == "Eigenvalues")
    assert isinstance(eigen_node["retrievability"], int)
    assert 0 <= eigen_node["retrievability"] <= 100


def test_fsrs_endpoints_end_to_end(tmp_path):
    graph = Neo4jManager(
        uri="bolt://127.0.0.1:19999",
        user="neo4j",
        password="unused",
        local_data_dir=str(tmp_path),
    )
    graph.save_knowledge_graph(
        nodes=[
            {"canonical_name": "VectorSpace", "display_label": "Không gian vector", "description": "Đóng với cộng và nhân vô hướng"},
            {"canonical_name": "Subspace", "display_label": "Không gian con", "description": "Chứa vector 0"},
        ],
        edges=[{"source": "VectorSpace", "target": "Subspace", "relation": "PREREQUISITE_OF"}],
        file_name="la.md",
        chapter_name="Ch1",
        section_title="Sec1",
        main_entities=["Subspace"],
    )
    graph.mark_concept_as_learned("VectorSpace", user_id="guest_01")
    graph.mark_concept_misconception("Subspace", "Quên điều kiện vector 0", user_id="guest_01")

    vector_mock = MagicMock()
    engine_mock = MagicMock()
    facade = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=engine_mock,
        vector_store=vector_mock,
        graph_store=graph,
    )

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade
    app.dependency_overrides[get_runtime_engine] = lambda: engine_mock
    try:
        with TestClient(app) as client:
            due_res = client.get("/api/fsrs/due", params={"user_id": "guest_01", "target_file": "la.md"})
            assert due_res.status_code == 200
            due_data = due_res.json()
            assert due_data["due_count"] >= 1
            assert due_data["cards"][0]["concept_id"] == "Subspace"

            rev_res = client.post(
                "/api/fsrs/review",
                json={"user_id": "guest_01", "concept_id": "Subspace", "rating": 4, "target_file": "la.md"},
            )
            assert rev_res.status_code == 200
            rev_data = rev_res.json()
            assert rev_data["concept_id"] == "Subspace"
            assert "VectorSpace" in rev_data["boosted_prerequisites"]
            assert rev_data["retrievability"] == 100
    finally:
        app.dependency_overrides.clear()


def test_grade_quiz_marks_misconception_and_surfaces_due_fsrs_card(tmp_path):
    graph = Neo4jManager(
        uri="bolt://127.0.0.1:19999",
        user="neo4j",
        password="unused",
        local_data_dir=str(tmp_path),
    )
    graph.save_knowledge_graph(
        nodes=[
            {"canonical_name": "Eigenvector", "display_label": "Vector riêng", "description": "Av = lv"},
            {"canonical_name": "Eigenvalue", "display_label": "Trị riêng", "description": "det(A - lI) = 0"},
        ],
        edges=[{"source": "Eigenvector", "target": "Eigenvalue", "relation": "RELATES_TO"}],
        file_name="la.md",
        chapter_name="Ch1",
        section_title="Sec1",
        main_entities=["Eigenvector", "Eigenvalue"],
    )

    engine_mock = MagicMock()
    engine_mock.grade_lesson_quiz.return_value = {
        "grading_result": {
            "score": 0.67,
            "correct_count": 2,
            "total_count": 3,
            "weak_concepts": ["Eigenvector"],
            "feedback": "Score: 2/3.",
        },
        "remediation_plan": {"instruction": "Review Eigenvector"},
    }
    facade = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=engine_mock,
        vector_store=MagicMock(),
        graph_store=graph,
    )

    quiz = [
        {"question": "Q1 Ev", "options": ["A", "B", "C", "D"], "answer_idx": 0, "concept_id": "Eigenvector"},
        {"question": "Q2 Ev", "options": ["A", "B", "C", "D"], "answer_idx": 1, "concept_id": "Eigenvector"},
        {"question": "Q3 Val", "options": ["A", "B", "C", "D"], "answer_idx": 2, "concept_id": "Eigenvalue"},
    ]
    facade.grade_quiz(GradeQuizRequest(user_id="guest_01", quiz=quiz, answers={"0": 1, "1": 1, "2": 2}))

    due = graph.get_due_fsrs_cards("guest_01", file_name="la.md")
    assert len(due) == 1
    assert due[0]["concept_id"] == "Eigenvector"
    assert due[0]["has_misconception"] is True

    visual = graph.get_global_visual_graph("guest_01", "la.md")
    val_node = next(n for n in visual["nodes"] if n["id"] == "Eigenvalue")
    assert val_node["retrievability"] == 100
