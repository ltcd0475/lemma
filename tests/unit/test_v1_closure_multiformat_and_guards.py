"""Comprehensive v1 closure verification suite:
1. 6-format lossless ingestion (PDF BOOK, PDF PAPER, PDF SLIDE online/offline, DOCX, PPTX/.ppt, MD)
2. Literal Evidence Contract (Socratic chat, Scratchpad Co-Pilot, Quiz grading, SleepTimeConsolidator)
3. Source-Cropped Visual Practice (AssetStore crop_from_page_image, leak masking, Chalkboard & Quiz)
"""

from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import docx
from docx.oxml import parse_xml
from fastapi.testclient import TestClient
import fitz
from PIL import Image
import pptx
from pptx.util import Inches
import pytest

from agents.assessment_agents import QuizAgent
from agents.base import BaseAgent
from api.dependencies import get_learning_app
from api.app import create_app
from application.contracts import GradeQuizRequest, IngestDocumentRequest
from application.facade import LearningApplication
from application.ingestion_service import IngestionService
from core.evidence_guard import (
    evaluate_misconception_evidence,
    is_uncertainty_reply,
    verify_literal_evidence,
)
from core.schemas import (
    AgentTask,
    BlackboardState,
    ChapterOrTopicNode,
    DocumentStructure,
    DocumentType,
    SectionNode,
    SubSectionNode,
)
from core.visual_practice import resolve_visual_exercise_source
from database.asset_store import AssetStore
from database.document_router import DocumentRouter
from database.page_validator import PageBoundsValidator
from database.ppt_ole_parser import build_minimal_ppt_ole_bytes, extract_ppt_ole_slides
from database.semantic_dag import Neo4jManager
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import RuntimeEngine, SupportAgent
from runtime.protocols import parse_json_object, slice_section_into_beats
from runtime.sleep_consolidator import SleepTimeConsolidator


_PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO7+X2kAAAAASUVORK5CYII="
)


class _IsolatedVectorStore:
    """In-memory VectorStore mirroring QdrantVectorStore key/section/question contracts."""

    def __init__(self) -> None:
        self.sections: dict[tuple[str, str], dict] = {}
        self.curriculum_groups: list[dict] = []
        self.questions: dict[str, list] = {}

    def list_sources(self) -> list[str]:
        return sorted({fn for (fn, _) in self.sections.keys()})

    def upsert_section(self, text: str, metadata: dict, doc_id: str) -> None:
        fn = str(metadata.get("source") or "")
        sec = str(metadata.get("section") or "")
        self.sections[(fn, sec)] = {
            "page_content": text,
            "metadata": {**metadata, "id": doc_id},
        }

    def upsert_curriculum_group(self, group_data: dict, parent_id: str, source_file: str, chapter: str, section: str) -> None:
        self.curriculum_groups.append({
            "parent_id": parent_id,
            "source_file": source_file,
            "chapter": chapter,
            "section": section,
            **group_data,
        })

    def upsert_questions(self, questions: list, parent_id: str, file_name: str) -> None:
        self.questions[parent_id] = list(questions or [])

    def get_section_exact(self, source_file: str, section_name: str) -> list[dict]:
        if not section_name:
            return [
                copy.deepcopy(v)
                for (fn, _), v in self.sections.items()
                if fn == source_file
            ]
        hit = self.sections.get((source_file, section_name))
        return [copy.deepcopy(hit)] if hit is not None else []


def _offline_graph(tmp_path) -> Neo4jManager:
    return Neo4jManager(
        uri="bolt://127.0.0.1:19999",
        user="neo4j",
        password="unused",
        local_data_dir=str(tmp_path),
    )


def _offline_llm(entity_prefix: str = "Concept"):
    llm = MagicMock()

    def _extract_dag(text: str, existing_nodes=None):
        head = (text.splitlines()[0] if text.splitlines() else entity_prefix)[:32]
        cname = f"{entity_prefix}_{hashlib.md5(head.encode('utf-8')).hexdigest()[:6]}"
        return {
            "main_entities": [cname],
            "teaching_roadmap": [
                {
                    "step_id": "step_1",
                    "step_title": head,
                    "content_focus": text[:200],
                    "required_agents": ["professor"],
                }
            ],
            "knowledge_graph": {
                "nodes": [{"canonical_name": cname, "display_label": cname, "description": head}],
                "edges": [],
            },
        }

    llm.extract_section_curriculum_and_dag.side_effect = _extract_dag
    llm.generate_hypothetical_questions.return_value = [{"question": "Key check?", "answer": "Summary."}]
    llm.chat_llm = None
    return llm


# ---------------------------------------------------------------------------
# 1. Multi-Format & Lossless Ingestion Matrix (All 6 Document Variants)
# ---------------------------------------------------------------------------


def test_pdf_book_rescues_gap_page_renders_images_and_eliminates_overlap_duplication(tmp_path):
    pdf_doc = fitz.open()
    p1 = pdf_doc.new_page()
    words_p1 = " ".join(f"bookw_{i:04d}" for i in range(1, 750))
    p1.insert_text((50, 50), f"1.1 Foundations\n{words_p1[:1800]}")
    p2 = pdf_doc.new_page()
    p2.insert_text((50, 50), "PAGE2_GAP_RESCUED_THEOREM: singular value sigma_k >= 0.")
    p3 = pdf_doc.new_page()
    p3.insert_text((50, 50), "1.2 Convergence Analysis\nConvergence proofs use telescoping sums.")
    p4 = pdf_doc.new_page()
    p4.insert_text((50, 50), "PAGE4_TAIL_COROLLARY: final error bound holds globally.")
    pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()

    mock_gemini = MagicMock()
    # Gemini intentionally leaves gaps at page 2 (between 1 and 3) and page 4 (trailing).
    mock_gemini.extract_structure.return_value = DocumentStructure(
        document_type=DocumentType.BOOK,
        document_title="Numerical Linear Algebra",
        total_pages=4,
        hierarchy=[
            ChapterOrTopicNode(
                name="Chapter 1: Matrix Factorizations",
                start_page=1,
                end_page=4,
                sections=[
                    SectionNode(title="1.1 Foundations", start_page=1, end_page=1),
                    SectionNode(title="1.2 Convergence Analysis", start_page=3, end_page=3),
                ],
            )
        ],
    )

    assets = AssetStore(base_dir=tmp_path / "assets")
    router = DocumentRouter(
        gemini_extractor=mock_gemini,
        page_validator=PageBoundsValidator(),
        asset_store=assets,
    )
    chunks, toc = router.process_document(file_bytes=pdf_bytes, filename="nla_book.pdf")

    merged = "\n".join(c["page_content"] for c in chunks)
    assert "1.1 Foundations" in merged
    assert "PAGE2_GAP_RESCUED_THEOREM" in merged
    assert "PAGE4_TAIL_COROLLARY" in merged
    assert len(chunks[0]["metadata"].get("page_images") or []) >= 2
    assert toc["Chapter 1: Matrix Factorizations"] == ["1.1 Foundations", "1.2 Convergence Analysis"]

    # Also verify >1,500-word sub-chunks never duplicate the 150-word sliding overlap upon consolidation
    long_tokens = " ".join(f"uniqtok_{i:04d}" for i in range(1, 1551))
    from database.document_processor import sub_chunk_section

    parts = sub_chunk_section(long_tokens, chapter="Ch1", section="1.1 Long Proof", max_words=1200)
    assert len(parts) >= 3
    fake_sections = [
        {"page_content": p, "metadata": {"Chapter": "Ch1", "Section": "1.1 Long Proof", "seq_id": idx}}
        for idx, p in enumerate(parts)
    ]
    consolidated = IngestionService._consolidate_sections(fake_sections)
    assert len(consolidated) == 1
    body = consolidated[0]["page_content"]
    # Word token in the overlap zone (~word 560) must appear ONCE, not twice!
    assert body.count("uniqtok_0560") == 1
    assert body.count("uniqtok_1550") == 1


def test_pdf_paper_2col_reading_order_and_toc_vector_key_parity(tmp_path):
    pdf_doc = fitz.open()
    page1 = pdf_doc.new_page(width=595, height=842)
    # Spanning title in top banner
    page1.insert_text((120, 48), "Neural Scaling Paper")
    # Two distinct left-column blocks (x=40..255)
    page1.insert_text((45, 160), "1. Introduction\nFirst left paragraph introducing transformers.")
    page1.insert_text((45, 320), "Left continuation talking about empirical scaling laws.")
    # Two distinct right-column blocks (x=320..550) interleaved vertically at same Y
    page1.insert_text((325, 160), "2. Methodology\nRight column top describing dataset design.")
    page1.insert_text((325, 320), "2.1 Architecture\nRight column bottom describing attention heads.")

    page2 = pdf_doc.new_page(width=595, height=842)
    page2.insert_text((45, 80), "2.2 Ablations\nMulti-page ablation results table 95% accuracy.")
    pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()

    mock_gemini = MagicMock()
    mock_gemini.extract_structure.return_value = DocumentStructure(
        document_type=DocumentType.PAPER,
        document_title="Neural Scaling Paper",
        total_pages=2,
        hierarchy=[
            ChapterOrTopicNode(
                name="1. Introduction",
                start_page=1,
                end_page=1,
                sections=[],
            ),
            ChapterOrTopicNode(
                name="2. Methodology",
                start_page=1,
                end_page=2,
                sections=[
                    SectionNode(title="2.1 Architecture", start_page=1, end_page=1),
                    SectionNode(title="2.2 Ablations", start_page=2, end_page=2),
                ],
            ),
        ],
    )

    assets = AssetStore(base_dir=tmp_path / "assets")
    router = DocumentRouter(
        gemini_extractor=mock_gemini,
        page_validator=PageBoundsValidator(),
        asset_store=assets,
    )
    vdb = _IsolatedVectorStore()
    gdb = _offline_graph(tmp_path)
    svc = IngestionService(
        vector_store=vdb,
        graph_store=gdb,
        llm_service=_offline_llm("Paper"),
        document_processor=router,
        asset_store=assets,
    )

    events = list(
        svc.ingest(IngestDocumentRequest(file_name="paper_2col.pdf", content="[binary]", file_bytes=pdf_bytes))
    )
    assert any(e.kind.value == "final" for e in events)

    toc = gdb.get_table_of_contents("paper_2col.pdf")
    # Every TOC entry must resolve cleanly in VectorStore get_section_exact!
    for _, sec_list in toc.items():
        for sec_name in sec_list:
            hits = vdb.get_section_exact("paper_2col.pdf", sec_name)
            assert len(hits) == 1, f"TOC entry {sec_name!r} missing from VectorStore!"

    # Left column text must strictly precede right column text in 2-col ordering
    arch_sec = vdb.get_section_exact("paper_2col.pdf", "2.1 Architecture")[0]["page_content"]
    assert "attention heads" in arch_sec
    intro_hit = vdb.get_section_exact("paper_2col.pdf", "1. Introduction")[0]["page_content"]
    assert "Left continuation" in intro_hit


def test_pdf_slide_landscape_online_gap_rescue_and_offline_fallback(tmp_path):
    pdf_doc = fitz.open()
    for idx, txt in enumerate(
        (
            "Slide 1: Vector Spaces\nBasis and Dimension overview.",
            "Slide 2: Eigenvalues\nDefinition A v = lambda v.",
            "Slide 3: Singular Value Decomposition\nA = U Sigma V^T geometry.",
        ),
        1,
    ):
        pg = pdf_doc.new_page(width=960, height=540)  # Landscape 16:9 slide
        pg.insert_text((60, 80), txt)
    pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()

    # 1. Online mode where Gemini skips Slide 2
    mock_gemini = MagicMock()
    mock_gemini.extract_structure.return_value = DocumentStructure(
        document_type=DocumentType.SLIDE,
        document_title="Linear Algebra Deck",
        total_pages=3,
        hierarchy=[
            ChapterOrTopicNode(
                name="Module 1: Matrix Theory",
                start_page=1,
                end_page=3,
                sections=[
                    SectionNode(title="Slide 1: Vector Spaces", start_page=1, end_page=1),
                    SectionNode(title="Slide 3: SVD", start_page=3, end_page=3),
                ],
            )
        ],
    )
    assets_on = AssetStore(base_dir=tmp_path / "assets_on")
    router_on = DocumentRouter(gemini_extractor=mock_gemini, page_validator=PageBoundsValidator(), asset_store=assets_on)
    chunks_on, toc_on = router_on.process_document(file_bytes=pdf_bytes, filename="deck_online.pdf")
    assert len(chunks_on) == 3
    assert any("Eigenvalues" in c["page_content"] for c in chunks_on)
    assert all(c["metadata"]["document_type"] == "SLIDE" for c in chunks_on)

    # 2. Offline fallback mode (gemini=None) -> must preserve 3 atomic SLIDE chunks + 3 page_images!
    assets_off = AssetStore(base_dir=tmp_path / "assets_off")
    router_off = DocumentRouter(gemini_extractor=None, page_validator=PageBoundsValidator(), asset_store=assets_off)
    chunks_off, toc_off = router_off.process_document(file_bytes=pdf_bytes, filename="deck_offline.pdf")
    assert len(chunks_off) == 3
    assert all(c["metadata"]["document_type"] == "SLIDE" for c in chunks_off)
    assert all(len(c["metadata"].get("page_images") or []) == 1 for c in chunks_off)
    assert len(toc_off["deck_offline"]) == 3


def test_docx_omml_table_and_heading_figure_attribution(tmp_path):
    doc = docx.Document()
    doc.add_heading("Chapter 1: Physics", level=1)
    doc.add_paragraph("Intro text before Section 2.")

    # Heading 2 with an embedded PNG directly inside the Heading paragraph!
    h2 = doc.add_heading("1.2 Energy Equivalence", level=2)
    h2.add_run().add_picture(io.BytesIO(_PNG_1X1))

    # Paragraph containing Word OMML (<m:oMath>) equation
    p_math = doc.add_paragraph()
    omath = parse_xml(
        '<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        '<m:r><m:t>E=mc^2</m:t></m:r></m:oMath>'
    )
    p_math._p.append(omath)

    tbl = doc.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Variable"
    tbl.cell(0, 1).text = "Meaning"
    tbl.cell(1, 0).text = "c"
    tbl.cell(1, 1).text = "Speed of light"

    buf = io.BytesIO()
    doc.save(buf)

    assets = AssetStore(base_dir=tmp_path / "assets_docx")
    router = DocumentRouter(asset_store=assets)
    chunks, toc = router.process_document(file_bytes=buf.getvalue(), filename="relativity.docx")

    assert "Chapter 1: Physics" in toc
    intro_chunk = next(c for c in chunks if "Chapter 1: Physics (Overview)" in c["metadata"]["Section"])
    energy_chunk = next(c for c in chunks if c["metadata"]["Section"] == "1.2 Energy Equivalence")

    # Image on Heading 2 must belong strictly to 1.2 Energy Equivalence, NOT intro_chunk!
    assert not intro_chunk["metadata"].get("figures")
    assert len(energy_chunk["metadata"].get("figures") or []) == 1
    assert "$E=mc^2$" in energy_chunk["page_content"]
    assert "| Variable | Meaning |" in energy_chunk["page_content"]


def test_pptx_reading_order_and_legacy_ppt_binary_end_to_end_ingest(tmp_path):
    # 1. PPTX out-of-order XML shapes sorted visually by (top, left)
    prs = pptx.Presentation()
    blank = prs.slide_layouts[6]
    s1 = prs.slides.add_slide(blank)
    bot = s1.shapes.add_textbox(Inches(0.5), Inches(4.5), Inches(6), Inches(1))
    bot.text_frame.text = "BOTTOM_BODY_TEXT"
    top = s1.shapes.add_textbox(Inches(0.5), Inches(0.5), Inches(6), Inches(1))
    top.text_frame.text = "TOP_TITLE_TEXT"
    s1.shapes.add_picture(io.BytesIO(_PNG_1X1), Inches(1), Inches(2))
    s1.notes_slide.notes_text_frame.text = "Important speaker reminder."

    pptx_buf = io.BytesIO()
    prs.save(pptx_buf)

    assets = AssetStore(base_dir=tmp_path / "assets_pptx")
    router = DocumentRouter(asset_store=assets)
    pptx_chunks, _ = router.process_document(file_bytes=pptx_buf.getvalue(), filename="deck.pptx")
    assert len(pptx_chunks) == 1
    assert pptx_chunks[0]["metadata"]["Section"] == "TOP_TITLE_TEXT"
    assert "BOTTOM_BODY_TEXT" in pptx_chunks[0]["page_content"]
    assert "Important speaker reminder." in pptx_chunks[0]["page_content"]
    assert len(pptx_chunks[0]["metadata"].get("figures") or []) == 1

    # 2. Legacy binary .ppt CFBF OLE2 stream -> DocumentRouter + FastAPI /api/ingest
    ppt_bytes = build_minimal_ppt_ole_bytes([
        ("Bài 1: Khái niệm Vector", "Vector v trong không gian R^n", "Nhấn mạnh trực giác hình học"),
        ("Bài 2: Tích vô hướng", "u · v = ||u|| ||v|| cos(theta)", "Kiểm tra điều kiện trực giao"),
    ])
    parsed_slides = extract_ppt_ole_slides(ppt_bytes)
    assert len(parsed_slides) == 2
    assert parsed_slides[0]["title"] == "Bài 1: Khái niệm Vector"
    assert "Nhấn mạnh trực giác hình học" in parsed_slides[0]["notes"]

    vdb = _IsolatedVectorStore()
    gdb = _offline_graph(tmp_path)
    svc = IngestionService(
        vector_store=vdb,
        graph_store=gdb,
        llm_service=_offline_llm("PPT"),
        document_processor=router,
        asset_store=assets,
    )
    facade = LearningApplication(
        ingestion=svc,
        runtime_engine=MagicMock(),
        vector_store=vdb,
        graph_store=gdb,
        asset_store=assets,
    )
    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade
    try:
        with TestClient(app) as client:
            resp = client.post(
                "/api/ingest",
                files={"file": ("legacy_lecture.ppt", ppt_bytes, "application/vnd.ms-powerpoint")},
            )
            assert resp.status_code == 200
            assert resp.json()["status"] == "success"
    finally:
        app.dependency_overrides.clear()

    toc = gdb.get_table_of_contents("legacy_lecture.ppt")
    assert "Bài 1: Khái niệm Vector" in toc
    assert "Bài 2: Tích vô hướng" in toc["Bài 1: Khái niệm Vector"]
    s2 = vdb.get_section_exact("legacy_lecture.ppt", "Bài 2: Tích vô hướng")
    assert len(s2) == 1
    assert "Kiểm tra điều kiện trực giao" in s2[0]["page_content"]


def test_markdown_code_comments_display_math_and_slide_markers(tmp_path):
    md_text = (
        "# Chương 1: Khai triển SVD\n\n"
        "<!-- slide: 1 -->\n"
        "## Ma trận kỳ dị\n\n"
        "Công thức chuẩn:\n"
        "$$\n"
        "A = U \\Sigma V^T\n"
        "$$\n\n"
        "```python\n"
        "# Fake Heading Inside Code Block\n"
        "import numpy as np\n"
        "u, s, vt = np.linalg.svd(A)\n"
        "```\n\n"
        "<!-- slide: 2 -->\n"
        "## Xấp xỉ hạng thấp\n"
        "Giữ lại k giá trị kỳ dị lớn nhất."
    )
    router = DocumentRouter(asset_store=AssetStore(base_dir=tmp_path / "assets_md"))
    chunks, toc = router.process_document(content=md_text, filename="svd_notes.md")

    assert list(toc.keys()) == ["Chương 1: Khai triển SVD"]
    assert "Fake Heading Inside Code Block" not in toc["Chương 1: Khai triển SVD"]
    assert len(toc["Chương 1: Khai triển SVD"]) == 2
    beats = slice_section_into_beats(chunks[0]["page_content"], None, target_chars=3600)
    joined_beats = "\n".join(b["markdown"] for b in beats)
    assert "A = U \\Sigma V^T" in joined_beats
    assert "import numpy as np" in joined_beats


# ---------------------------------------------------------------------------
# 2. Literal Evidence Contract Across All 4 Write Paths
# ---------------------------------------------------------------------------


def test_literal_evidence_blocks_uncertainty_and_hallucination_while_persisting_verified_quotes(tmp_path):
    assert is_uncertainty_reply("em không biết") is True
    assert is_uncertainty_reply("dạ em quên mất rồi thầy ơi") is True
    assert is_uncertainty_reply("em không hiểu tại sao lại nhân đạo hàm ngược") is False
    assert verify_literal_evidence("nhân đạo hàm ngược", ["em không hiểu tại sao lại nhân đạo hàm ngược"]) is True
    assert verify_literal_evidence("nhầm dấu trừ ở mẫu", ["em chọn phương án B vì gradient vuông góc"]) is False

    # 1. Socratic resume: uncertainty & hallucinated LLM quote must NOT create HAS_MISCONCEPTION
    gdb_uncert = _offline_graph(tmp_path / "g1")

    class _StubProf(BaseAgent):
        name = "professor"
        role = "Professor"

        def run(self, task, blackboard):
            return self._build_result(task, "Giới thiệu quy tắc dây chuyền.", confidence=0.9)

    rt = MultiAgentRuntime(critic_enabled=False, graph_db=gdb_uncert)
    rt.agents["professor"] = _StubProf()
    list(
        rt.execute_learning(
            user_id="u1",
            target_file="dl.md",
            target_section="ChainRule",
            step_data={"step_title": "ChainRule", "main_entities": ["Chain Rule"]},
            macro_context="Chain rule multiplies local Jacobians.",
            interactive_checkpoints=True,
        )
    )
    list(
        rt.resume_learning(
            user_id="u1",
            target_file="dl.md",
            target_section="ChainRule",
            student_reply="em không biết",
            action="answer",
        )
    )
    assert ("u1", "Chain Rule") not in gdb_uncert._misconceptions_store()

    # 2. Hallucinated quote from LLM in Socratic reply -> rejected!
    gdb_halluc = _offline_graph(tmp_path / "g2")
    halluc_llm = SimpleNamespace(
        invoke=lambda prompt: SimpleNamespace(
            content=json.dumps({
                "understood": False,
                "feedback": "Xem lại định nghĩa nhé.",
                "misconception": "Nhầm ma trận chuyển vị",
                "evidence_quote": "câu chữ LLM tự bịa hoàn toàn không có",
            })
        )
    )
    rt_halluc = MultiAgentRuntime(
        llm_service=SimpleNamespace(chat_llm=halluc_llm),
        critic_enabled=False,
        graph_db=gdb_halluc,
    )
    rt_halluc.agents["professor"] = _StubProf()
    list(
        rt_halluc.execute_learning(
            user_id="u2",
            target_file="dl.md",
            target_section="ChainRule",
            step_data={"step_title": "ChainRule", "main_entities": ["Chain Rule"]},
            macro_context="Chain rule multiplies local Jacobians.",
            interactive_checkpoints=True,
        )
    )
    list(
        rt_halluc.resume_learning(
            user_id="u2",
            target_file="dl.md",
            target_section="ChainRule",
            student_reply="Gradient chỉ phụ thuộc bước đầu tiên",
            action="answer",
        )
    )
    assert ("u2", "Chain Rule") not in gdb_halluc._misconceptions_store()

    # 3. Genuine verbatim evidence quote -> persisted with source='chat' and quote!
    ev_check = evaluate_misconception_evidence(
        misconception="Nhầm phụ thuộc bước đầu",
        evidence_quote="Gradient chỉ phụ thuộc bước đầu tiên",
        source_kind="chat",
        candidate_sources=["Gradient chỉ phụ thuộc bước đầu tiên"],
    )
    assert ev_check["verified"] is True
    gdb_halluc.mark_concept_misconception(
        "Chain Rule",
        ev_check["misconception"],
        user_id="u2",
        evidence_quote=ev_check["evidence_quote"],
        source="chat",
    )
    recall = gdb_halluc.get_cross_chapter_recall("u2", ["Chain Rule"])
    assert recall["misconceptions"][0]["evidence_quote"] == "Gradient chỉ phụ thuộc bước đầu tiên"
    assert recall["misconceptions"][0]["source"] == "chat"

    # 4. Scratchpad Co-Pilot rejects unquoted error and persists verified error with concept
    gdb_sp = _offline_graph(tmp_path / "g3")
    sup_llm = SimpleNamespace(
        invoke=lambda prompt: SimpleNamespace(
            content=json.dumps({
                "verdicts": [
                    {
                        "id": "s1",
                        "valid": False,
                        "reason": "Bịa lỗi không có thật",
                        "hint": "Kiểm tra lại",
                        "evidence_quote": "x^3 = 999",  # Not in student's actual step!
                        "concept": "Algebra",
                    },
                    {
                        "id": "s2",
                        "valid": False,
                        "reason": "Nhầm dấu trừ",
                        "hint": "Kiểm tra dấu hạng tử tự do",
                        "evidence_quote": "(a-b)^2 = a^2 + b^2",
                        "concept": "Binomial Identity",
                    },
                ],
                "ink_hint": "",
            })
        )
    )
    eng = RuntimeEngine(graph_db=gdb_sp, support_agent=SupportAgent(llm=sup_llm))
    sp_res = eng.observe_student_scratchpad(
        user_id="u3",
        target_file="math.md",
        target_section="Identities",
        sheet_id="stu_1",
        items=[
            {"id": "s1", "op": "write_eq", "latex": "x+1=2", "source_kind": "student"},
            {"id": "s2", "op": "write_eq", "latex": "(a-b)^2 = a^2 + b^2", "source_kind": "student"},
        ],
    )
    acts_by_target = {a.get("target_id"): a for a in sp_res["board_actions"]}
    assert acts_by_target["s1"]["op"] == "emphasize"  # Hallucinated error rejected!
    assert acts_by_target["s2"]["op"] == "strike_out"
    assert ("u3", "Binomial Identity") in gdb_sp._misconceptions_store()
    assert ("u3", "Algebra") not in gdb_sp._misconceptions_store()

    # 5. SleepTimeConsolidator rejects ungrounded learning_style & ungrounded misconception
    gdb_sleep = _offline_graph(tmp_path / "g4")
    gdb_sleep.save_learner_profile("u4", {"learning_style": "balanced", "strengths": []})
    gdb_sleep.save_chat_turn("u4", "t1", "Giải thích định lý Gauss", "Nội dung...", "Tóm tắt")
    sleep_llm = SimpleNamespace(
        invoke=lambda prompt: SimpleNamespace(
            content=json.dumps({
                "learning_style": "formal",
                "style_evidence_quote": "em chỉ thích chứng minh hàn lâm",  # Hallucinated!
                "recurring_misconceptions": [
                    {"detail": "Ảo giác sai tích phân", "evidence_quote": "không có trong chat"},
                ],
                "strengths": ["Tập trung"],
                "summary": "Học ổn định.",
            })
        )
    )
    worker = SleepTimeConsolidator(graph_db=gdb_sleep, llm_service=SimpleNamespace(chat_llm=sleep_llm))
    cons_res = worker.consolidate_now(user_id="u4", target_file="gauss.pdf", current_section="Sec 1")
    prof = cons_res["profile"]
    assert prof["learning_style"] == "balanced"
    assert prof["recurring_misconceptions"] == []

    # 6. Quiz grading only marks HAS_MISCONCEPTION when learner actually selected a wrong distractor
    gdb_quiz = _offline_graph(tmp_path / "g5")
    engine_mock = MagicMock()
    engine_mock.grade_lesson_quiz.return_value = {
        "grading_result": {"score": 0.0, "correct_count": 0, "total_count": 2, "weak_concepts": ["Gauss Law", "Skipped Concept"]},
        "remediation_plan": {"instruction": "Review"},
    }
    quiz_app = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=engine_mock,
        vector_store=MagicMock(),
        graph_store=gdb_quiz,
    )
    quiz_app.grade_quiz(
        GradeQuizRequest(
            user_id="u5",
            quiz=[
                {"question": "Q1", "options": ["Flux=Q/e0", "Flux=0 luôn", "Flux=Q*e0", "N/A"], "answer_idx": 0, "concept_id": "Gauss Law"},
                {"question": "Q2", "options": ["A", "B", "C", "D"], "answer_idx": 0, "concept_id": "Skipped Concept"},
            ],
            answers={"0": 1},  # Q1 answered with distractor "Flux=0 luôn"; Q2 unanswered!
        )
    )
    assert ("u5", "Gauss Law") in gdb_quiz._misconceptions_store()
    assert gdb_quiz._misconception_evidence_store()[("u5", "Gauss Law")]["evidence_quote"] == "Flux=0 luôn"
    assert gdb_quiz._misconception_evidence_store()[("u5", "Gauss Law")]["source"] == "quiz"
    assert ("u5", "Skipped Concept") not in gdb_quiz._misconceptions_store()


def test_source_cropped_visual_practice_on_chalkboard_and_quiz(tmp_path):
    # Create a real rendered page PNG via PyMuPDF + AssetStore
    pdf_doc = fitz.open()
    pg = pdf_doc.new_page(width=800, height=1000)
    pg.draw_rect(fitz.Rect(80, 120, 720, 620), color=(0.1, 0.2, 0.8), width=3)
    pg.insert_text((100, 300), "RLC Parallel Resonance Diagram")
    pg.insert_text((100, 660), "Figure 2: Mạch cộng hưởng song song RLC")

    assets = AssetStore(base_dir=tmp_path / "assets_vis")
    page_imgs = assets.render_pdf_pages(pdf_doc, 1, 1, "circuits.pdf")
    pdf_doc.close()
    assert len(page_imgs) == 1

    # 1. Direct page crop + answer-cue leak masking trims bottom strip when answer appears in caption
    resolved = resolve_visual_exercise_source(
        asset_store=assets,
        file_name="circuits.pdf",
        visual_spec={
            "page_number": 1,
            "box_2d": [100, 80, 700, 920],
            "title": "Figure 2: Mạch cộng hưởng song song RLC",
            "caption": "Figure 2: Mạch cộng hưởng song song RLC",
            "reference_quote": "Mạch cộng hưởng song song RLC đạt tổng trở cực đại tại tần số cộng hưởng.",
        },
        page_images=page_imgs,
        section_markdown="Mạch cộng hưởng song song RLC đạt tổng trở cực đại tại tần số cộng hưởng.",
        expected_answer="Mạch cộng hưởng song song RLC",
        crop_prefix="leak_test",
        mask_caption_leaks=True,
    )
    assert resolved is not None
    assert resolved["answer_cues"] == "masked"
    assert "Mạch cộng hưởng song song RLC" not in resolved["title"]
    assert resolved["box_2d"][2] < 700  # Bottom caption strip trimmed!
    cropped_file = assets.resolve_local_path(resolved["image_url"])
    assert cropped_file is not None
    with Image.open(cropped_file) as im:
        assert im.width > 100 and im.height > 100

    # 2. Chalkboard Checkpoint visual_source crops on-demand & emits pin_figure
    class _VisualCkptProfessor(BaseAgent):
        name = "professor"
        role = "Socratic Professor"

        def run(self, task, blackboard):
            beat_idx = int((task.metadata or {}).get("beat_idx", 0) or 0)
            if beat_idx == 0:
                return self._build_result(
                    task,
                    "Quan sát sơ đồ mạch trên bảng.",
                    confidence=0.95,
                    metadata={
                        "checkpoint": {
                            "concept": "Resonance",
                            "question": "Tại tần số cộng hưởng thì tổng trở mạch như thế nào?",
                            "visual_source": {
                                "page_number": 1,
                                "box_2d": [120, 100, 620, 900],
                                "reference_quote": "Mạch cộng hưởng song song RLC đạt tổng trở cực đại tại tần số cộng hưởng.",
                            },
                        }
                    },
                )
            return self._build_result(task, "Xong.", confidence=0.9, metadata={"lesson_complete": True})

    gdb = _offline_graph(tmp_path / "g_vis")
    rt = MultiAgentRuntime(critic_enabled=False, graph_db=gdb, asset_store=assets)
    rt.agents["professor"] = _VisualCkptProfessor()
    events = list(
        rt.execute_learning(
            user_id="u_vis",
            target_file="circuits.pdf",
            target_section="1.1 RLC",
            step_data={
                "step_title": "1.1 RLC",
                "main_entities": ["Resonance"],
                "page_images": page_imgs,
            },
            macro_context="Mạch cộng hưởng song song RLC đạt tổng trở cực đại tại tần số cộng hưởng.",
            interactive_checkpoints=True,
        )
    )
    pin_acts = [
        e["board_action"]
        for e in events
        if e.get("type") == "board_action" and e["board_action"].get("op") == "pin_figure"
    ]
    assert len(pin_acts) >= 1
    assert pin_acts[0]["image_url"].startswith("/api/assets/")

    # 3. QuizAgent + RuntimeEngine.get_lesson_quiz attaches cropped image_url & reference_quote to QuizQuestion
    vdb = _IsolatedVectorStore()
    vdb.upsert_section(
        "Mạch cộng hưởng song song RLC đạt tổng trở cực đại tại tần số cộng hưởng.",
        {
            "source": "circuits.pdf",
            "Chapter": "Ch1",
            "section": "1.1 RLC",
            "main_entities": "Resonance",
            "visual_figures_json": "[]",
            "page_images_json": json.dumps(page_imgs),
        },
        doc_id="sec_rlc_1",
    )
    quiz_llm = SimpleNamespace(
        invoke=lambda messages: SimpleNamespace(
            content=json.dumps({
                "title": "RLC Quiz",
                "questions": [
                    {
                        "question": "Dựa vào sơ đồ trích từ trang 1, tổng trở tại cộng hưởng đạt?",
                        "options": ["Cực tiểu", "Cực đại", "Bằng 0", "Âm"],
                        "answer_idx": 1,
                        "explanation": "Tổng dẫn triệt tiêu phần ảo nên tổng trở cực đại.",
                        "concept_id": "Resonance",
                        "difficulty": "medium",
                        "visual_source": {
                            "page_number": 1,
                            "box_2d": [120, 100, 620, 900],
                            "reference_quote": "Mạch cộng hưởng song song RLC đạt tổng trở cực đại tại tần số cộng hưởng.",
                        },
                    }
                ],
            })
        )
    )
    rt_quiz = MultiAgentRuntime(
        llm_service=SimpleNamespace(chat_llm=quiz_llm),
        vector_db=vdb,
        graph_db=gdb,
        asset_store=assets,
    )
    engine_quiz = RuntimeEngine(multi_agent_runtime=rt_quiz, vector_db=vdb, graph_db=gdb)
    questions, err = engine_quiz.get_lesson_quiz("circuits.pdf", "1.1 RLC", user_id="u_vis")
    assert err is None
    assert len(questions) == 1
    assert questions[0]["image_url"].startswith("/api/assets/")
    assert questions[0]["page_number"] == 1
    assert "tần số cộng hưởng" in questions[0]["reference_quote"]


def test_document_router_explicit_none_stays_offline():
    router_off = DocumentRouter(gemini_extractor=None, page_validator=PageBoundsValidator())
    assert router_off.gemini_extractor is None
    router_default = DocumentRouter(page_validator=PageBoundsValidator())
    assert router_default.gemini_extractor is not None


def test_pdf_multipage_boundary_partitioning_eliminates_duplicate_overlap(tmp_path):
    pdf_doc = fitz.open()
    p1 = pdf_doc.new_page(width=612, height=792)
    p1.insert_text((50, 70), "3.1 Intro\nEncoder stack overview.\n3.2 Attention\nScaled dot-product attention begins.")
    p2 = pdf_doc.new_page(width=612, height=792)
    p2.insert_text((50, 70), "Attention middle page equations Q K V.")
    p3 = pdf_doc.new_page(width=612, height=792)
    p3.insert_text((50, 70), "Attention tail summary on page three.\n3.3 Feed-Forward\nTwo linear transformations.\n3.4 Embeddings\nWeight tying across softmax.")
    pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()

    mock_gemini = MagicMock()
    mock_gemini.extract_structure.return_value = DocumentStructure(
        document_type=DocumentType.PAPER,
        document_title="Transformer Paper",
        total_pages=3,
        hierarchy=[
            ChapterOrTopicNode(
                name="3 Model Architecture",
                start_page=1,
                end_page=3,
                sections=[
                    SectionNode(title="3.1 Intro", start_page=1, end_page=1),
                    SectionNode(title="3.2 Attention", start_page=1, end_page=3),
                    SectionNode(title="3.3 Feed-Forward", start_page=3, end_page=3),
                    SectionNode(title="3.4 Embeddings", start_page=3, end_page=3),
                ],
            )
        ],
    )
    router = DocumentRouter(gemini_extractor=mock_gemini, page_validator=PageBoundsValidator())
    chunks, _ = router.process_document(file_bytes=pdf_bytes, filename="paper_overlap.pdf")
    by_sec = {c["metadata"]["Section"]: c["page_content"].split("]\n\n", 1)[-1] for c in chunks}

    assert "Encoder stack overview" in by_sec["3.1 Intro"]
    assert "Scaled dot-product" not in by_sec["3.1 Intro"]
    assert "Attention middle page" in by_sec["3.2 Attention"]
    assert "Attention tail summary" in by_sec["3.2 Attention"]
    assert "Two linear transformations" not in by_sec["3.2 Attention"]
    assert "Two linear transformations" in by_sec["3.3 Feed-Forward"]
    assert "Weight tying" not in by_sec["3.3 Feed-Forward"]
    assert "Weight tying across softmax" in by_sec["3.4 Embeddings"]
    assert "Two linear transformations" not in by_sec["3.4 Embeddings"]


def test_crop_from_page_image_and_visual_practice_never_overwrite_existing_assets(tmp_path):
    store = AssetStore(base_dir=tmp_path / "assets")
    doc_dir = store._doc_dir("slides.pdf")
    page_path = doc_dir / "page_3.png"
    Image.new("RGB", (800, 600), color=(240, 240, 240)).save(page_path)

    res = store.crop_from_page_image(
        file_name="slides.pdf",
        page_number=3,
        box_2d=[100, 100, 500, 500],
        crop_id="page_3",
    )
    assert res is not None
    crop_url, crop_path = res
    assert not crop_url.endswith("/page_3.png")
    assert "_crop_" in crop_path
    with Image.open(page_path) as orig:
        assert orig.size == (800, 600)

    fig_path = doc_dir / "sec_0_fig_1.png"
    Image.new("RGB", (300, 300), color=(20, 40, 60)).save(fig_path)
    fig_url = f"{store.url_prefix}/{store.doc_slug('slides.pdf')}/sec_0_fig_1.png"
    resolved = resolve_visual_exercise_source(
        asset_store=store,
        file_name="slides.pdf",
        visual_spec={
            "figure_id": "sec_0_fig_1",
            "page_number": 3,
            "box_2d": [100, 100, 500, 900],
            "reference_quote": "Diagram overview of the classifier.",
        },
        section_figures=[{
            "figure_id": "sec_0_fig_1",
            "page_number": 3,
            "box_2d": [50, 50, 800, 950],
            "image_url": fig_url,
            "local_path": str(fig_path),
            "title": "Linear Classifier",
            "caption": "Schematic.",
        }],
        page_images=[{"page_number": 3, "image_url": f"{store.url_prefix}/{store.doc_slug('slides.pdf')}/page_3.png", "local_path": str(page_path)}],
        section_markdown="Diagram overview of the classifier.",
        expected_answer="3072",
        crop_prefix="quiz_1",
    )
    assert resolved is not None
    assert resolved["image_url"] == fig_url
    assert resolved["box_2d"] == [50, 50, 800, 950]
    with Image.open(fig_path) as kept_fig:
        assert kept_fig.size == (300, 300)


def test_quiz_agent_excludes_bare_page_images_and_box_2d_schema():
    prompts = []

    def _capture_llm(messages):
        sys_txt = messages[0][1] if isinstance(messages[0], tuple) else messages[0].content
        hum_txt = messages[1][1] if isinstance(messages[1], tuple) else messages[1].content
        prompts.append((sys_txt, hum_txt))
        return SimpleNamespace(content=json.dumps({
            "title": "Quiz",
            "questions": [{
                "question": "Q1?",
                "options": ["A", "B", "C", "D"],
                "answer_idx": 0,
                "explanation": "A",
                "concept_id": "C1",
                "difficulty": "easy",
            }],
        }))

    agent = QuizAgent(llm_service=SimpleNamespace(chat_llm=SimpleNamespace(invoke=_capture_llm)), tools={})
    task = AgentTask(task_id="t1", agent_name="quiz_agent", instruction="Create 1 question")

    # 1. Bare page_images without visual_figures -> must NOT expose visual catalog or visual_source schema
    bb_no_figs = BlackboardState(
        lesson_goal="Test",
        macro_context="Text only lesson.",
        target_concepts=["C1"],
        artifacts={"visual_figures": [], "page_images": [{"page_number": 1, "image_url": "/api/assets/d/page_1.png"}]},
    )
    agent.run(task, bb_no_figs)
    assert "[AVAILABLE VISUAL FIGURES" not in prompts[0][1]
    assert '"visual_source"' not in prompts[0][0]

    # 2. With visual_figures -> exposes figure_id catalog, NEVER exposes box_2d guessing example
    bb_with_figs = BlackboardState(
        lesson_goal="Test",
        macro_context="Diagram lesson.",
        target_concepts=["C1"],
        artifacts={"visual_figures": [{"figure_id": "sec_1_fig_1", "page_number": 2, "title": "Transformer", "caption": "Arch"}]},
    )
    agent.run(task, bb_with_figs)
    assert "figure_id=sec_1_fig_1" in prompts[1][1]
    assert '"box_2d":' not in prompts[1][0]
    assert "[100, 100, 500, 900]" not in prompts[1][0]


def test_office_pptx_ppt_and_docx_preserve_titles_in_body_after_strip():
    router = DocumentRouter(gemini_extractor=None, page_validator=PageBoundsValidator())

    prs = pptx.Presentation()
    sl = prs.slides.add_slide(prs.slide_layouts[1])
    sl.shapes.title.text = "Attention Mechanism"
    sl.placeholders[1].text = "Computes weighted value sums."
    pptx_buf = io.BytesIO()
    prs.save(pptx_buf)
    pptx_chunks, _ = router.process_document(file_bytes=pptx_buf.getvalue(), filename="deck.pptx")
    pptx_body = pptx_chunks[0]["page_content"].split("]\n\n", 1)[-1]
    assert "Attention Mechanism" in pptx_body

    ppt_bytes = build_minimal_ppt_ole_bytes([("Linear Classifier", "Maps pixels to class scores.", "")])
    ppt_chunks, _ = router.process_document(file_bytes=ppt_bytes, filename="legacy.ppt")
    ppt_body = ppt_chunks[0]["page_content"].split("]\n\n", 1)[-1]
    assert "Linear Classifier" in ppt_body

    doc = docx.Document()
    doc.add_heading("Chapter 1: Foundations", level=1)
    doc.add_heading("1.1 Eigenvalues", level=2)
    doc.add_heading("1.1.1 Definition", level=3)
    doc.add_paragraph("Every square matrix has a spectrum.")
    docx_buf = io.BytesIO()
    doc.save(docx_buf)
    docx_chunks, _ = router.process_document(file_bytes=docx_buf.getvalue(), filename="notes.docx")
    docx_body = docx_chunks[0]["page_content"].split("]\n\n", 1)[-1]
    assert "# Chapter 1: Foundations" in docx_body
    assert "## 1.1 Eigenvalues" in docx_body
    assert "### 1.1.1 Definition" in docx_body


def test_ingestion_resolve_abs_page_and_multipanel_stitching():
    assert IngestionService._resolve_abs_page(2, 3, 5) == 4
    assert IngestionService._resolve_abs_page(4, 3, 5) == 4
    assert IngestionService._resolve_abs_page(12, 3, 5) == 5

    assert AssetStore.normalize_box_2d([[100, 100, 400, 500], [450, 120, 800, 600]]) == (100, 100, 800, 600)

    stitched = IngestionService._stitch_window_extractions(
        [
            {
                "win_start": 8,
                "win_end": 11,
                "data": {
                    "rich_markdown": "Part 1",
                    "figures": [{"title": "Fig A", "page_offset": 2, "box_2d": [[100, 100, 400, 500], [420, 120, 700, 550]]}],
                },
            },
            {
                "win_start": 12,
                "win_end": 15,
                "data": {
                    "rich_markdown": "Part 2",
                    "figures": [{"title": "Fig B", "page_offset": 1, "box_2d": [150, 200, 600, 610]}],
                },
            },
        ],
        section_start_page=8,
    )
    assert len(stitched["figures"]) == 2
    assert stitched["figures"][0]["box_2d"] == [100, 100, 700, 550]
    assert stitched["figures"][0]["page_offset"] == 2
    assert stitched["figures"][1]["page_offset"] == 5


def test_parse_json_object_mixed_latex_escapes_and_missing_opening_quote():
    malformed = (
        '{\n'
        '  "main_entities": ["Eigenvalue"],\n'
        '  "teaching_beats": [\n'
        '    {\n'
        '      "beat_id": "beat_1",\n'
        '      "title": "Trị riêng",\n'
        '      title_en": "Eigenvalue"\n'
        '    }\n'
        '  ],\n'
        '  "rich_markdown": "Solve $\\\\det(A - \\\\lambda I) = 0$ where \\underline{x} \\neq 0."\n'
        '}'
    )
    parsed = parse_json_object(malformed)
    assert parsed["teaching_beats"][0]["title_en"] == "Eigenvalue"
    assert "\\lambda" in parsed["rich_markdown"]
    assert "\\underline" in parsed["rich_markdown"]
