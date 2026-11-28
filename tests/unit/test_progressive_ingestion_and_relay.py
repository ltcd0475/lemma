"""Unit tests for Phase 7: Living 3-Tier Course Engine, <=4-page Window Slicing, Instant-Start Priority Queue, Chapter-Batched Entity Resolution, and Subsection Relay Teaching."""

import json
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import fitz
from starlette.testclient import TestClient

from agents.base import BaseAgent
from agents.professor_agent import ProfessorAgent
from api.app import create_app
from api.dependencies import get_learning_app
from application.contracts import IngestDocumentRequest
from application.ingestion_service import IngestionService
from core.schemas import (
    BlackboardState,
    ChapterOrTopicNode,
    DocumentStructure,
    DocumentType,
    SectionNode,
    SubSectionNode,
)
from database.document_router import DocumentRouter
from database.entity_resolver import AnchorEntityResolver
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import RuntimeEngine


def _make_pdf_bytes(page_texts: list[str]) -> bytes:
    doc = fitz.open()
    for txt in page_texts:
        page = doc.new_page()
        page.insert_text((72, 72), txt)
    data = doc.tobytes()
    doc.close()
    return data


def test_document_router_and_consolidate_preserves_3_tier_subsections():
    pdf_bytes = _make_pdf_bytes([
        "1.2.1 Động lực\nNội dung phần động lực trang 1.",
        "Tiếp theo phần động lực trang 2.",
        "1.2.2 Hội tụ\nNội dung hội tụ trang 3.",
        "Chứng minh hội tụ trang 4.",
    ])

    mock_gemini = MagicMock()
    mock_gemini.extract_structure.return_value = DocumentStructure(
        document_type=DocumentType.BOOK,
        document_title="Tối ưu hóa",
        total_pages=4,
        hierarchy=[
            ChapterOrTopicNode(
                name="Chương 1: Gradient",
                start_page=1,
                end_page=4,
                sections=[
                    SectionNode(
                        title="1.2 Gradient Descent",
                        start_page=1,
                        end_page=4,
                        subsections=[
                            SubSectionNode(title="1.2.1 Động lực", start_page=1, end_page=2),
                            SubSectionNode(title="1.2.2 Hội tụ", start_page=3, end_page=4),
                        ],
                    )
                ],
            )
        ],
    )

    router = DocumentRouter(gemini_extractor=mock_gemini)
    raw_chunks, raw_toc = router.process_document(file_bytes=pdf_bytes, filename="opt.pdf")

    # DocumentRouter preserves 1 chunk per subsection for full backward compatibility
    assert len(raw_chunks) == 2
    assert raw_chunks[0]["metadata"]["parent_section"] == "1.2 Gradient Descent"
    assert raw_chunks[0]["metadata"]["subsection_title"] == "1.2.1 Động lực"

    # IngestionService consolidates under canonical Section with structured 3-tier subsections
    consolidated = IngestionService._consolidate_sections(raw_chunks)
    assert len(consolidated) == 1
    sec = consolidated[0]
    assert sec["metadata"]["Section"] == "1.2 Gradient Descent"
    assert sec["metadata"]["start_page"] == 1
    assert sec["metadata"]["end_page"] == 4
    subs = sec["metadata"]["subsections"]
    assert len(subs) == 2
    assert [s["title"] for s in subs] == ["1.2.1 Động lực", "1.2.2 Hội tụ"]
    assert subs[0]["start_page"] == 1 and subs[0]["end_page"] == 2
    assert subs[1]["start_page"] == 3 and subs[1]["end_page"] == 4

    canonical_toc = IngestionService._build_canonical_toc(consolidated, raw_toc)
    assert canonical_toc == {"Chương 1: Gradient": ["1.2 Gradient Descent"]}


def test_adaptive_4_page_window_slicing_and_stitching():
    short_section = {
        "page_content": "Nội dung ngắn",
        "metadata": {
            "Chapter": "Ch 1",
            "Section": "1.1 Short",
            "start_page": 1,
            "end_page": 4,
            "subsections": [
                {"sub_id": "sub_1", "title": "1.1.1 Intro", "start_page": 1, "end_page": 2, "raw_text": "A"},
                {"sub_id": "sub_2", "title": "1.1.2 Core", "start_page": 3, "end_page": 4, "raw_text": "B"},
            ],
        },
    }
    assert len(IngestionService._build_section_windows(short_section, max_window_pages=4)) == 1

    long_section = {
        "page_content": "Long content",
        "metadata": {
            "Chapter": "Ch 2",
            "Section": "2.1 Deep Nets",
            "start_page": 1,
            "end_page": 9,
            "subsections": [
                {"sub_id": "sub_1", "title": "2.1.1 Motivation", "start_page": 1, "end_page": 2, "raw_text": "Raw 1"},
                {"sub_id": "sub_2", "title": "2.1.2 Architecture", "start_page": 3, "end_page": 4, "raw_text": "Raw 2"},
                {"sub_id": "sub_3", "title": "2.1.3 Backprop", "start_page": 5, "end_page": 7, "raw_text": "Raw 3"},
                {"sub_id": "sub_4", "title": "2.1.4 Experiments", "start_page": 8, "end_page": 9, "raw_text": "Raw 4"},
            ],
        },
    }
    windows = IngestionService._build_section_windows(long_section, max_window_pages=4)
    assert [(w["start_page"], w["end_page"]) for w in windows] == [(1, 4), (5, 7), (8, 9)]
    assert windows[0]["subsection_titles"] == ["2.1.1 Motivation", "2.1.2 Architecture"]
    assert windows[1]["subsection_titles"] == ["2.1.3 Backprop"]

    stitched = IngestionService._stitch_window_extractions(
        [
            {
                "win_start": 1,
                "data": {
                    "rich_markdown": "### 2.1.1 Motivation\nNội dung $x_1$.\n\n### 2.1.2 Architecture\nKhối encoder.",
                    "figures": [{"title": "Fig W1", "page_offset": 2, "box_2d": [10, 10, 100, 100]}],
                    "main_entities": ["Motivation", "Encoder"],
                    "teaching_roadmap": [{"step_id": "s1", "step_title": "Part 1", "content_focus": "F1", "required_agents": ["concept"]}],
                    "knowledge_graph": {"nodes": [{"name": "Encoder", "type": "arch", "description": "D"}], "edges": []},
                    "qa_pairs": [{"question": "Q1?", "key_knowledge": "K1"}],
                },
            },
            {
                "win_start": 5,
                "data": {
                    "rich_markdown": "### 2.1.3 Backprop\nCông thức $$\\nabla L = 0$$",
                    "figures": [{"title": "Fig W2", "page_offset": 2, "box_2d": [20, 20, 200, 200]}],
                    "main_entities": ["Encoder", "Backprop"],
                    "teaching_roadmap": [{"step_id": "s2", "step_title": "Part 2", "content_focus": "F2", "required_agents": ["math"]}],
                    "knowledge_graph": {"nodes": [{"name": "Backprop", "type": "algo", "description": "B"}], "edges": [{"source": "Backprop", "relation": "RELATES_TO", "target": "Encoder"}]},
                    "qa_pairs": [{"question": "Q2?", "key_knowledge": "K2"}],
                },
            },
            {
                "win_start": 8,
                "data": {
                    "rich_markdown": "### 2.1.4 Experiments\nBảng kết quả.",
                    "figures": [{"title": "Fig W3", "page_offset": 1, "box_2d": [30, 30, 300, 300]}],
                    "main_entities": ["Experiments"],
                    "teaching_roadmap": [],
                    "knowledge_graph": {"nodes": [], "edges": []},
                    "qa_pairs": [],
                },
            },
        ],
        section_start_page=1,
    )

    assert [f["page_offset"] for f in stitched["figures"]] == [2, 6, 8]
    assert stitched["main_entities"] == ["Motivation", "Encoder", "Backprop", "Experiments"]

    enriched_subs = IngestionService._attach_subsection_markdown(
        stitched["rich_markdown"],
        long_section["metadata"]["subsections"],
    )
    assert "$x_1$" in enriched_subs[0]["markdown"]
    assert "### 2.1.2 Architecture" not in enriched_subs[0]["markdown"]
    assert "Khối encoder" in enriched_subs[1]["markdown"]
    assert "\\nabla L = 0" in enriched_subs[2]["markdown"]
    assert "Bảng kết quả" in enriched_subs[3]["markdown"]


def test_fast_start_priority_jump_and_chapter_batched_entity_resolver():
    first_started = threading.Event()
    release_first = threading.Event()
    execution_order: list[str] = []

    class _FakeVectorStore:
        def __init__(self):
            self.sections = {}
            self.groups = []
            self.questions = []

        def upsert_section(self, text, metadata, parent_id):
            self.sections[metadata["section"]] = {"text": text, "metadata": metadata, "parent_id": parent_id}

        def upsert_curriculum_group(self, **kwargs):
            self.groups.append(kwargs)

        def upsert_questions(self, qa_pairs, parent_id, source_file):
            self.questions.extend(qa_pairs)

    class _FakeGraphStore:
        def __init__(self):
            self.toc = {}
            self.kg_calls = []

        def save_table_of_contents(self, file_name, toc_tree):
            self.toc[file_name] = toc_tree

        def get_all_concepts(self):
            return []

        def save_knowledge_graph(self, **kwargs):
            self.kg_calls.append(kwargs)

    class _FakeProcessor:
        def process_document(self, *, content="", filename="", file_bytes=None):
            chunks = [
                {
                    "page_content": "Intro text",
                    "metadata": {"Chapter": "Ch 1", "Section": "1.1 Intro", "seq_id": 0, "start_page": 1, "end_page": 1},
                },
                {
                    "page_content": "Vectors text",
                    "metadata": {"Chapter": "Ch 1", "Section": "1.2 Vectors", "seq_id": 1, "start_page": 2, "end_page": 2},
                },
                {
                    "page_content": "Matrix norm text",
                    "metadata": {"Chapter": "Ch 2", "Section": "2.1 Matrix Norm", "seq_id": 2, "start_page": 3, "end_page": 3},
                },
            ]
            toc = {"Ch 1": ["1.1 Intro", "1.2 Vectors"], "Ch 2": ["2.1 Matrix Norm"]}
            return chunks, toc

    class _FakeLLMService:
        def extract_section_curriculum_and_dag(self, text, existing_nodes=None):
            if "Intro text" in text:
                execution_order.append("1.1 Intro")
                first_started.set()
                release_first.wait(timeout=5)
                nodes = [{"name": "Scalar Field", "type": "concept", "description": "Base scalars"}]
            elif "Vectors text" in text:
                execution_order.append("1.2 Vectors")
                nodes = [{"name": "Vector Space", "type": "concept", "description": "Linear vectors"}]
            else:
                execution_order.append("2.1 Matrix Norm")
                nodes = [{"name": "Matrix Norm", "type": "concept", "description": "Operator norm"}]
            return {
                "main_entities": [n["name"] for n in nodes],
                "teaching_roadmap": [{"step_id": "s1", "step_title": "Step 1", "content_focus": text[:30], "required_agents": ["concept"]}],
                "knowledge_graph": {"nodes": nodes, "edges": []},
            }

        def generate_hypothetical_questions(self, text, num_questions=5):
            return [{"question": f"What is {text[:12]}?", "key_knowledge": text[:20]}]

    spy_resolver_llm = MagicMock()
    spy_resolver_llm.invoke.return_value = SimpleNamespace(
        content=json.dumps([
            {"canonical_name": "Scalar Field", "aliases": [], "type": "concept", "description": "Scalars"},
            {"canonical_name": "Vector Space", "aliases": [], "type": "concept", "description": "Vectors"},
        ])
    )
    fake_embedder = SimpleNamespace(embed_query=lambda text: [1.0 if ch in text.lower() else 0.0 for ch in "svmn"])
    fake_vdb = _FakeVectorStore()
    fake_gdb = _FakeGraphStore()
    resolver = AnchorEntityResolver(
        vector_store=None,
        graph_store=fake_gdb,
        llm_service=spy_resolver_llm,
        embed_model=fake_embedder,
    )

    progress_events: list[dict] = []
    service = IngestionService(
        vector_store=fake_vdb,
        graph_store=fake_gdb,
        llm_service=_FakeLLMService(),
        document_processor=_FakeProcessor(),
        entity_resolver=resolver,
        progress_callback=progress_events.append,
    )

    initial_status = service.ingest_fast_start(
        IngestDocumentRequest(file_name="linear.pdf", content="[binary:linear.pdf]")
    )
    assert initial_status["status"] == "processing"
    assert initial_status["total"] == 3
    assert set(fake_vdb.sections.keys()) == {"1.1 Intro", "1.2 Vectors", "2.1 Matrix Norm"}
    # Initially pending in Qdrant for instant UI unlock before background LLM finishes
    assert fake_vdb.sections["2.1 Matrix Norm"]["metadata"]["ingestion_status"] == "pending"

    assert first_started.wait(timeout=5)
    # Learner clicks Section 2.1 in Chapter 2 -> jumps ahead of 1.2!
    service.prioritize_section("linear.pdf", "2.1 Matrix Norm")
    release_first.set()

    # Wait for all sections & final worker flush without re-prioritizing 1.2!
    with service._jobs_lock:
        job = service._jobs.get("linear.pdf")
    assert job is not None
    assert job["section_events"]["2.1 Matrix Norm"].wait(timeout=5.0)
    assert job["section_events"]["1.2 Vectors"].wait(timeout=5.0)
    import time
    for _ in range(50):
        if service.get_ingestion_status("linear.pdf")["status"] == "completed":
            break
        time.sleep(0.02)

    assert execution_order == ["1.1 Intro", "2.1 Matrix Norm", "1.2 Vectors"]
    assert fake_vdb.sections["2.1 Matrix Norm"]["metadata"]["ingestion_status"] == "ready"
    assert any(ev["type"] == "INGESTION_PROGRESS" for ev in progress_events)
    # Chapter 1 had 2 sections -> batched into at most 1 LLM call for Ch 1 (Ch 2 has 1 node -> 0 LLM calls!)
    assert spy_resolver_llm.invoke.call_count <= 1


def test_subsection_relay_preserves_prior_board_sheets_and_opens_new_sheet():
    recorded_blackboards: list[BlackboardState] = []

    class _SpyProfessor(ProfessorAgent):
        def run(self, task, blackboard):
            recorded_blackboards.append(blackboard.model_copy(deep=True))
            return self._build_result(
                task,
                f"Đã giảng xong phần {blackboard.lesson_goal}.",
                confidence=0.95,
                metadata={
                    "lesson_complete": True,
                    "board_actions": [
                        {
                            "op": "write_eq",
                            "id": f"eq_{len(recorded_blackboards)}",
                            "latex": f"x_{len(recorded_blackboards)} = \\alpha^{len(recorded_blackboards)}",
                            "note": blackboard.lesson_goal,
                        }
                    ],
                },
            )

    class _FakeRuntimeVDB:
        def get_section_exact(self, target_file, target_section):
            subs = [
                {
                    "sub_id": "sub_1",
                    "title": "1.2.1 Động lực",
                    "start_page": 1,
                    "end_page": 2,
                    "markdown": "### 1.2.1 Động lực\nToàn văn tiểu mục 1: $J(\\theta)$.",
                },
                {
                    "sub_id": "sub_2",
                    "title": "1.2.2 Hội tụ",
                    "start_page": 3,
                    "end_page": 4,
                    "markdown": "### 1.2.2 Hội tụ\nToàn văn tiểu mục 2: $\\|\\nabla J\\| \\to 0$.",
                },
                {
                    "sub_id": "sub_3",
                    "title": "1.2.3 Thực nghiệm",
                    "start_page": 5,
                    "end_page": 5,
                    "markdown": "### 1.2.3 Thực nghiệm\nToàn văn tiểu mục 3.",
                },
            ]
            figs = [
                {"figure_id": "fig_p1", "title": "Hình Tr1", "page_number": 1},
                {"figure_id": "fig_p4", "title": "Hình Tr4", "page_number": 4},
            ]
            return [
                {
                    "page_content": "Full 12-page section intro",
                    "metadata": {
                        "type": "section_anchor",
                        "main_entities": "Gradient Descent",
                        "subsections_json": json.dumps(subs, ensure_ascii=False),
                        "visual_figures_json": json.dumps(figs, ensure_ascii=False),
                    },
                }
            ]

    rt = MultiAgentRuntime(critic_enabled=False, stream_agent_outputs=True)
    rt.agents["professor"] = _SpyProfessor()
    engine = RuntimeEngine(multi_agent_runtime=rt, vector_db=_FakeRuntimeVDB())

    # Stage 1
    events_1 = list(
        engine.process_action(
            action_mode="LEARNING",
            user_id="u1",
            target_file="opt.pdf",
            target_section="1.2 Gradient Descent",
            step_data={
                "required_agents": ["professor"],
                "subsection_focus": {
                    "sub_id": "sub_1",
                    "title": "1.2.1 Động lực",
                    "stage_idx": 0,
                    "total_stages": 3,
                    "next_sub_title": "1.2.2 Hội tụ",
                },
            },
        )
    )
    final_1 = next(e for e in events_1 if e.get("type") == "final")
    board_after_1 = final_1["board_state"]
    assert len(board_after_1["sheets"]) == 1
    assert [f["figure_id"] for f in recorded_blackboards[0].artifacts["visual_figures"]] == ["fig_p1"]
    assert "Toàn văn tiểu mục 1" in recorded_blackboards[0].micro_context

    # Stage 2: Relay from Stage 1's board_state
    events_2 = list(
        engine.process_action(
            action_mode="LEARNING",
            user_id="u1",
            target_file="opt.pdf",
            target_section="1.2 Gradient Descent",
            step_data={
                "required_agents": ["professor"],
                "initial_board_state": board_after_1,
                "subsection_focus": {
                    "sub_id": "sub_2",
                    "title": "1.2.2 Hội tụ",
                    "stage_idx": 1,
                    "total_stages": 3,
                    "next_sub_title": "1.2.3 Thực nghiệm",
                },
            },
        )
    )
    final_2 = next(e for e in events_2 if e.get("type") == "final")
    board_after_2 = final_2["board_state"]

    assert len(board_after_2["sheets"]) == 2
    assert board_after_2["sheets"][0]["items"][0]["id"] == "eq_1"
    assert "1.2.2 Hội tụ" in board_after_2["sheets"][1]["title"]
    assert board_after_2["sheets"][1]["items"][0]["id"] == "eq_2"

    # Professor prompt sees Sheet 1 memory + Stage 2 verbatim markdown + Page 4 figure only
    bb2 = recorded_blackboards[1]
    assert "Toàn văn tiểu mục 2" in bb2.micro_context
    assert "eq_1" in bb2.artifacts["previous_sheets_summary"]
    assert [f["figure_id"] for f in bb2.artifacts["visual_figures"]] == ["fig_p4"]
    _, human_prompt, _, _ = ProfessorAgent()._prepare_prompts(
        MagicMock(instruction="Derive", metadata={}),
        bb2,
    )
    assert "[PREVIOUS SUBSECTION SHEETS MEMORY" in human_prompt
    assert final_2["summary_card"]["stage_idx"] == 1
    assert final_2["summary_card"]["total_stages"] == 3
    assert final_2["summary_card"]["next_sub_title"] == "1.2.3 Thực nghiệm"


def test_ingest_async_mode_and_priority_endpoints():
    fake_facade = MagicMock()
    fake_facade.ingest_fast_start.return_value = {
        "file_name": "book.pdf",
        "status": "processing",
        "completed": 0,
        "total": 4,
        "percent": 0.0,
        "sections": {"Ch1": "pending"},
    }
    fake_facade.get_ingestion_status.return_value = {
        "file_name": "book.pdf",
        "status": "processing",
        "completed": 1,
        "total": 4,
        "percent": 25.0,
        "sections": {"Ch1": "ready"},
    }
    fake_facade.prioritize_section.return_value = {
        "file_name": "book.pdf",
        "status": "processing",
        "completed": 1,
        "total": 4,
        "percent": 25.0,
        "sections": {"Sec4": "processing"},
    }

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: fake_facade
    with TestClient(app) as client:
        res_ing = client.post(
            "/api/ingest",
            data={"async_mode": "true"},
            files={"file": ("book.pdf", b"%PDF-1.4 fake", "application/pdf")},
        )
        assert res_ing.status_code == 200
        assert res_ing.json()["status"] == "processing"
        fake_facade.ingest_fast_start.assert_called_once()

        res_st = client.get("/api/documents/book.pdf/ingestion-status")
        assert res_st.status_code == 200
        assert res_st.json()["percent"] == 25.0

        res_pri = client.post(
            "/api/documents/book.pdf/prioritize",
            json={"section": "Sec4", "wait_seconds": 0.0},
        )
        assert res_pri.status_code == 200
        fake_facade.prioritize_section.assert_called_once_with(
            file_name="book.pdf", section_name="Sec4", wait_seconds=0.0
        )
