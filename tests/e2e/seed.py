"""Deterministic E2E workspace seeding for the isolated Lemma stack.

Populates real local-disk Neo4jManager, QdrantVectorStore, AssetStore, and
LearningApplication without any network or LLM calls.
"""

from __future__ import annotations

import base64
import json
from typing import Any, Dict, List
import uuid

# Valid 1x1 white PNG fallback if Pillow is unavailable in a minimal environment.
_FALLBACK_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4//8/AAX+Av4N70a4AAAAAElFTkSuQmCC"
)


def _make_page_png_bytes(label: str) -> bytes:
    """Create a valid non-empty PNG image for a textbook page asset."""
    try:
        from io import BytesIO
        from PIL import Image, ImageDraw

        img = Image.new("RGB", (320, 420), color=(250, 251, 253))
        draw = ImageDraw.Draw(img)
        draw.rectangle([16, 16, 304, 404], outline=(29, 78, 216), width=2)
        draw.text((32, 36), label, fill=(11, 13, 18))
        draw.rectangle([40, 120, 260, 260], fill=(239, 246, 255), outline=(37, 99, 235), width=2)
        buf = BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        return _FALLBACK_PNG_BYTES


def seed_e2e_workspace(backend: Any) -> Dict[str, Any]:
    """Seed deterministic users, course, document, PNG assets, sections, KG, FSRS, and chat history."""
    graph_db = backend.graph_db
    vector_db = backend.vector_db
    asset_store = backend.asset_store
    facade = backend.facade

    # 1. User profiles (Vietnamese default guest_01 + English profile e2e_en)
    graph_db.upsert_user(
        "guest_01",
        "Học viên mặc định",
        goal="Master Calculus & Linear Algebra",
        preferred_language="vi",
    )
    graph_db.upsert_user(
        "e2e_en",
        "E2E English Learner",
        goal="Master Eigenvalues and Optimization",
        preferred_language="en",
    )

    # 2. Course + Document + Table of Contents
    course = facade.create_course(
        title="Calculus & Linear Algebra",
        description="Deterministic E2E course covering Eigenvalues and Gradient Descent",
    )
    course_id = str(course["course_id"])
    doc_id = "e2e_sample.pdf"
    virtual_doc_id = f"course::{course_id}"

    graph_db.attach_document_to_course(
        course_id=course_id,
        doc_id=doc_id,
        display_name="Sample Lecture",
        original_filename=doc_id,
    )
    toc = {
        "Chapter 1: Foundations": [
            "Section 1: Eigenvalues",
            "Section 2: Gradient Descent",
        ]
    }
    graph_db.save_table_of_contents(doc_id, toc)

    # 3. Real PNG page assets in isolated AssetStore
    page1_url, page1_path = asset_store.save_image_bytes(
        _make_page_png_bytes("Page 1: Eigenvalues (Av = lambda v)"),
        "png",
        doc_id,
        "page_1",
    )
    page2_url, page2_path = asset_store.save_image_bytes(
        _make_page_png_bytes("Page 2: Gradient Descent"),
        "png",
        doc_id,
        "page_2",
    )

    # 4. Vector sections + child questions
    sec1_name = "Section 1: Eigenvalues"
    sec2_name = "Section 2: Gradient Descent"
    sec1_parent_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{doc_id}::{sec1_name}"))
    sec2_parent_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{doc_id}::{sec2_name}"))

    sec1_text = (
        "An eigenvalue lambda of a square matrix A satisfies A v = lambda v for a non-zero eigenvector v. "
        "To compute eigenvalues, solve the characteristic equation det(A - lambda I) = 0."
    )
    sec2_text = (
        "Gradient descent updates parameters theta iteratively in the negative gradient direction: "
        "theta_{t+1} = theta_t - eta * grad L(theta_t)."
    )

    sec1_subsections: List[Dict[str, Any]] = [
        {
            "sub_id": "sub_1_1",
            "title": "1.1 Definition",
            "start_page": 1,
            "end_page": 1,
            "raw_text": "An eigenvalue lambda satisfies A v = lambda v.",
            "markdown": "### 1.1 Definition\n\nFor a square matrix $A$, $Av = \\lambda v$ with $v \\neq 0$.",
        },
        {
            "sub_id": "sub_1_2",
            "title": "1.2 Characteristic Polynomial",
            "start_page": 1,
            "end_page": 2,
            "raw_text": "Solve det(A - lambda I) = 0.",
            "markdown": "### 1.2 Characteristic Polynomial\n\nSolve $\\det(A - \\lambda I) = 0$.",
        },
    ]
    sec2_subsections: List[Dict[str, Any]] = [
        {
            "sub_id": "sub_2_1",
            "title": "2.1 Update Rule",
            "start_page": 2,
            "end_page": 2,
            "raw_text": "theta_{t+1} = theta_t - eta * grad L(theta_t).",
            "markdown": "### 2.1 Update Rule\n\n$\\theta_{t+1} = \\theta_t - \\eta \\nabla L(\\theta_t)$.",
        }
    ]

    sec1_figures = [
        {
            "figure_id": "fig_eigen_1",
            "page_number": 1,
            "title": "Eigenvalue Transform",
            "caption": "Scaling along eigenvector direction v: Av = lambda v",
            "image_url": page1_url,
            "box_2d": [100, 100, 500, 500],
            "source_file": doc_id,
        }
    ]
    sec2_figures = [
        {
            "figure_id": "fig_gd_1",
            "page_number": 2,
            "title": "Gradient Descent Trajectory",
            "caption": "Iterative descent down convex loss surface",
            "image_url": page2_url,
            "box_2d": [120, 120, 520, 520],
            "source_file": doc_id,
        }
    ]

    vector_db.upsert_section(
        text=sec1_text,
        metadata={
            "source": doc_id,
            "Chapter": "Chapter 1: Foundations",
            "section": sec1_name,
            "seq_id": 0,
            "start_page": 1,
            "end_page": 2,
            "ingestion_status": "ready",
            "main_entities": ["Eigenvalue", "Eigenvector"],
            "anchor_nodes": ["Matrix", "Eigenvalue", "Eigenvector"],
            "subsections_json": json.dumps(sec1_subsections, ensure_ascii=False),
            "page_images_json": json.dumps(
                [
                    {"page_number": 1, "image_url": page1_url, "source_file": doc_id},
                    {"page_number": 2, "image_url": page2_url, "source_file": doc_id},
                ],
                ensure_ascii=False,
            ),
            "visual_figures_json": json.dumps(sec1_figures, ensure_ascii=False),
        },
        parent_id=sec1_parent_id,
    )
    vector_db.upsert_section(
        text=sec2_text,
        metadata={
            "source": doc_id,
            "Chapter": "Chapter 1: Foundations",
            "section": sec2_name,
            "seq_id": 1,
            "start_page": 2,
            "end_page": 2,
            "ingestion_status": "ready",
            "main_entities": ["Gradient Descent"],
            "anchor_nodes": ["Gradient Descent"],
            "subsections_json": json.dumps(sec2_subsections, ensure_ascii=False),
            "page_images_json": json.dumps(
                [{"page_number": 2, "image_url": page2_url, "source_file": doc_id}],
                ensure_ascii=False,
            ),
            "visual_figures_json": json.dumps(sec2_figures, ensure_ascii=False),
        },
        parent_id=sec2_parent_id,
    )

    vector_db.upsert_questions(
        [
            {
                "question": "What equation defines an eigenvalue lambda and eigenvector v?",
                "key_knowledge": "Av = lambda v for non-zero v",
            },
            {
                "question": "How are eigenvalues computed from matrix A?",
                "key_knowledge": "Solve det(A - lambda I) = 0",
            },
        ],
        parent_id=sec1_parent_id,
        source_file=doc_id,
    )
    vector_db.upsert_questions(
        [
            {
                "question": "Which direction does gradient descent step toward?",
                "key_knowledge": "Negative gradient of the loss function",
            }
        ],
        parent_id=sec2_parent_id,
        source_file=doc_id,
    )

    # 5. Knowledge Graph + Learned & Misconception nodes + FSRS due card
    graph_db.save_knowledge_graph(
        nodes=[
            {
                "canonical_name": "Matrix",
                "display_label": "Ma trận",
                "type": "concept",
                "description": "Rectangular array of numbers representing a linear transformation",
            },
            {
                "canonical_name": "Eigenvalue",
                "display_label": "Trị riêng",
                "type": "concept",
                "description": "Scalar lambda satisfying Av = lambda v for non-zero v",
            },
            {
                "canonical_name": "Eigenvector",
                "display_label": "Vector riêng",
                "type": "concept",
                "description": "Non-zero vector whose direction is invariant under A",
            },
        ],
        edges=[
            {"source": "Matrix", "target": "Eigenvalue", "relation": "PREREQUISITE_OF"},
            {"source": "Eigenvalue", "target": "Eigenvector", "relation": "RELATES_TO"},
        ],
        file_name=doc_id,
        chapter_name="Chapter 1: Foundations",
        section_title=sec1_name,
        main_entities=["Eigenvalue", "Eigenvector"],
    )
    graph_db.save_knowledge_graph(
        nodes=[
            {
                "canonical_name": "Gradient Descent",
                "display_label": "Hạ dốc gradient",
                "type": "algorithm",
                "description": "First-order iterative optimization algorithm",
            }
        ],
        edges=[
            {"source": "Matrix", "target": "Gradient Descent", "relation": "RELATES_TO"},
        ],
        file_name=doc_id,
        chapter_name="Chapter 1: Foundations",
        section_title=sec2_name,
        main_entities=["Gradient Descent"],
    )

    for uid in ("guest_01", "e2e_en"):
        graph_db.mark_concept_as_learned("Matrix", user_id=uid)
        graph_db.mark_concept_misconception(
            "Eigenvalue",
            "Confuses eigenvalue with determinant",
            user_id=uid,
            evidence_quote="det(A) is eigenvalue",
            source="quiz",
        )

    # Refresh merged course syllabus so course::<course_id> virtual document works end-to-end
    facade.refresh_course_syllabus(course_id, user_id="guest_01", polish_with_llm=False)

    # 6. Initial chat turn + semantic memory
    turn_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, "e2e_seed_turn_1"))
    graph_db.save_chat_turn(
        "guest_01",
        turn_id,
        "Trị riêng là gì?",
        "Trị riêng $\\lambda$ thỏa mãn $Av = \\lambda v$ với vector riêng $v \\neq 0$.",
        "- Trị riêng $\\lambda$ thỏa $Av = \\lambda v$",
        concept_ids=["Eigenvalue"],
        target_file=doc_id,
        target_section=sec1_name,
    )
    vector_db.upsert_user_memory(
        "guest_01",
        turn_id,
        "Trị riêng là gì?",
        "Trị riêng lambda thỏa mãn Av = lambda v với vector riêng v khác 0.",
        "- Trị riêng lambda thỏa Av = lambda v",
    )

    return {
        "course_id": course_id,
        "course_title": "Calculus & Linear Algebra",
        "doc_id": doc_id,
        "virtual_doc_id": virtual_doc_id,
        "sections": [sec1_name, sec2_name],
        "page_1_url": page1_url,
        "page_2_url": page2_url,
        "page_1_path": page1_path,
        "page_2_path": page2_path,
        "users": ["guest_01", "e2e_en"],
        "concepts": ["Matrix", "Eigenvalue", "Eigenvector", "Gradient Descent"],
        "misconception_concept": "Eigenvalue",
    }
