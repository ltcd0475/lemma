"""Unit tests for Phase 4 Visual Tutor: AssetStore, Office/PDF extraction, Visual Beats, SimulationAgent, and Visual Socratic Checkpoints."""

import base64
import io
from pathlib import Path
from unittest.mock import MagicMock

import docx
import docx.oxml
import fitz
from pptx import Presentation
from pptx.util import Inches
from starlette.testclient import TestClient

from agents.base import BaseAgent
from agents.simulation_agent import SimulationAgent
from api.app import create_app
from api.dependencies import get_learning_app
from application.ingestion_service import IngestionService
from core.schemas import AgentTask, BlackboardState
from database.asset_store import AssetStore
from database.document_router import DocumentRouter
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import SupportAgent
from runtime.protocols import extract_visual_beats

VALID_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def test_asset_store_coords_render_crop_and_delete(tmp_path):
    store = AssetStore(base_dir=tmp_path / "assets")

    assert store.normalize_box_2d([900, 500, 100, -20]) == (100, 0, 900, 500)
    tiny = store.normalize_box_2d([500, 500, 505, 505])
    assert tiny is not None
    assert (tiny[2] - tiny[0]) >= 20
    assert (tiny[3] - tiny[1]) >= 20

    rescaled = store.transform_box_to_crop([300, 400, 500, 600], [100, 200, 900, 800])
    assert rescaled == [250, 333, 500, 667]

    pdf_doc = fitz.open()
    for idx in range(1, 3):
        page = pdf_doc.new_page()
        page.insert_text((60, 80), f"Page {idx}: Figure 1 Diagram")

    try:
        pages = store.render_pdf_pages(pdf_doc, 1, 2, "lecture_1.pdf", dpi=180)
        assert len(pages) == 2
        assert pages[0]["image_url"].startswith("/api/assets/")
        assert Path(pages[0]["local_path"]).exists()
        assert Path(pages[1]["local_path"]).exists()

        cropped = store.crop_pdf_figure(
            pdf_doc,
            page_number=1,
            box_2d=[100, 100, 500, 500],
            file_name="lecture_1.pdf",
            figure_id="sec_0_fig_1",
            dpi=250,
        )
        assert cropped is not None
        fig_url, fig_path = cropped
        assert fig_url.endswith("/sec_0_fig_1.png")
        assert Path(fig_path).exists()
        assert Path(fig_path).stat().st_size > 0
    finally:
        pdf_doc.close()

    store.delete_document_assets("lecture_1.pdf")
    assert not (tmp_path / "assets" / store.doc_slug("lecture_1.pdf")).exists()


def test_document_router_extracts_pptx_and_docx_tables_math_and_images(tmp_path):
    mock_gemini = MagicMock()
    mock_gemini.extract_structure.return_value = None
    store = AssetStore(base_dir=tmp_path / "assets")
    router = DocumentRouter(gemini_extractor=mock_gemini, asset_store=store)

    # 1. PPTX with table + GroupShape + embedded PNG picture
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Slide 1: Neural Nets"
    tbl_shape = slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1.5))
    tbl_shape.table.cell(0, 0).text = "Layer"
    tbl_shape.table.cell(0, 1).text = "Params"
    tbl_shape.table.cell(1, 0).text = "Conv2D"
    tbl_shape.table.cell(1, 1).text = "3x3"

    grp = slide.shapes.add_group_shape()
    tb = grp.shapes.add_textbox(Inches(0.5), Inches(0.5), Inches(2), Inches(0.5))
    tb.text_frame.text = "Grouped Shape Text"
    slide.shapes.add_picture(io.BytesIO(VALID_PNG_BYTES), Inches(1), Inches(4))

    pptx_buf = io.BytesIO()
    prs.save(pptx_buf)
    pptx_chunks, _ = router.process_document(file_bytes=pptx_buf.getvalue(), filename="deck.pptx")

    assert len(pptx_chunks) == 1
    pptx_md = pptx_chunks[0]["page_content"]
    assert "| Layer | Params |" in pptx_md
    assert "| Conv2D | 3x3 |" in pptx_md
    assert "Grouped Shape Text" in pptx_md
    pptx_figs = pptx_chunks[0]["metadata"]["figures"]
    assert len(pptx_figs) >= 1
    assert pptx_figs[0]["image_url"].startswith("/api/assets/")
    assert Path(pptx_figs[0]["local_path"]).exists()

    # 2. DOCX with Heading + XML <m:oMath> + interleaved table + embedded picture
    doc = docx.Document()
    doc.add_heading("1. Linear Algebra", level=1)
    p = doc.add_paragraph("Equation: ")
    omath = docx.oxml.parse_xml(
        '<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        "<m:r><m:t>x+y=z</m:t></m:r></m:oMath>"
    )
    p._element.append(omath)
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Value"
    table.cell(1, 0).text = "Rank"
    table.cell(1, 1).text = "2"
    doc.add_picture(io.BytesIO(VALID_PNG_BYTES))

    docx_buf = io.BytesIO()
    doc.save(docx_buf)
    docx_chunks, _ = router.process_document(file_bytes=docx_buf.getvalue(), filename="notes.docx")

    assert len(docx_chunks) == 1
    docx_md = docx_chunks[0]["page_content"]
    assert "x+y=z" in docx_md
    assert "| Metric | Value |" in docx_md
    assert "| Rank | 2 |" in docx_md
    docx_figs = docx_chunks[0]["metadata"]["figures"]
    assert len(docx_figs) >= 1
    assert docx_figs[0]["image_url"].startswith("/api/assets/")
    assert Path(docx_figs[0]["local_path"]).exists()


def test_ingestion_consolidate_sections_prevents_subchunk_overwrite():
    sub_chunks = [
        {
            "page_content": "[Pedagogical Context: Chapter 1 > 1.1 Gradient]\n\nPart one content.",
            "metadata": {
                "Chapter": "Chapter 1",
                "Section": "1.1 Gradient",
                "seq_id": 0,
                "start_page": 1,
                "end_page": 2,
                "figures": [{"figure_id": "fig_1", "image_url": "/api/assets/doc/fig_1.png"}],
                "page_images": [{"page_number": 1, "image_url": "/api/assets/doc/page_1.png"}],
            },
        },
        {
            "page_content": "[Pedagogical Context: Chapter 1 > 1.1 Gradient]\n\nPart two content.",
            "metadata": {
                "Chapter": "Chapter 1",
                "Section": "1.1 Gradient",
                "seq_id": 1,
                "start_page": 2,
                "end_page": 3,
                "figures": [{"figure_id": "fig_2", "image_url": "/api/assets/doc/fig_2.png"}],
                "page_images": [{"page_number": 3, "image_url": "/api/assets/doc/page_3.png"}],
            },
        },
    ]

    merged = IngestionService._consolidate_sections(sub_chunks)
    assert len(merged) == 1
    section = merged[0]
    assert "Part one content." in section["page_content"]
    assert "Part two content." in section["page_content"]
    assert section["page_content"].count("[Pedagogical Context:") == 1
    assert section["metadata"]["start_page"] == 1
    assert section["metadata"]["end_page"] == 3
    assert [f["figure_id"] for f in section["metadata"]["figures"]] == ["fig_1", "fig_2"]


def test_extract_visual_beats_parses_markers_into_pedagogical_beats():
    raw_text = (
        "Giới thiệu nhanh.\n\n"
        '[[VISUAL:{"action":"spotlight","figure_id":"sec_0_fig_1","box_2d":[100,200,400,500],"label":"Bottleneck"}]]'
        "Quan sát vùng **Bottleneck** nơi kích thước đặc trưng nhỏ nhất.\n\n"
        '[[VISUAL:{"action":"draw_arrow","figure_id":"sec_0_fig_1","from_box":[100,100,200,200],"to_box":[500,500,600,600],"label":"Flow"}]]'
        "Luồng dữ liệu truyền thẳng qua phần giải mã."
    )

    clean_md, beats = extract_visual_beats(raw_text)
    assert "[[VISUAL:" not in clean_md
    assert "Bottleneck" in clean_md
    assert len(beats) == 2
    assert beats[0]["visual_action"]["action"] == "spotlight"
    assert beats[0]["visual_action"]["box_2d"] == [100, 200, 400, 500]
    assert "Bottleneck" in beats[0]["speech_text"]
    assert beats[1]["visual_action"]["action"] == "draw_arrow"
    assert beats[1]["visual_action"]["from_box"] == [100, 100, 200, 200]
    assert beats[1]["visual_action"]["to_box"] == [500, 500, 600, 600]


def test_simulation_agent_offline_and_endpoint():
    agent = SimulationAgent(llm_service=None)
    task = AgentTask(
        task_id="sim_test",
        agent_name="simulation",
        instruction="Build an interactive gradient descent widget.",
        requires_critic=False,
    )
    bb = BlackboardState(
        user_id="u1",
        target_file="opt.pdf",
        target_section="1.1 Gradient Descent",
        lesson_goal="Understand learning rate convergence",
        micro_context="w_{t+1} = w_t - alpha * grad",
    )
    result = agent.run(task, bb)
    assert result.success is True
    sim = result.message.metadata["simulation"]
    assert sim["simulation_id"].startswith("sim_")
    assert "OMNI_SIMULATION_CHANGE" in sim["html_code"]
    assert len(sim["parameters"]) == 3

    fake_facade = MagicMock()
    fake_facade.generate_simulation.return_value = sim
    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: fake_facade

    with TestClient(app) as client:
        resp = client.post(
            "/api/documents/lecture.pdf/simulation",
            json={"user_id": "u1", "section": "1.1 Gradient Descent"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["simulation"]["simulation_id"] == sim["simulation_id"]
    assert "OMNI_SIMULATION_CHANGE" in body["simulation"]["html_code"]
    fake_facade.generate_simulation.assert_called_once_with(
        user_id="u1",
        file_name="lecture.pdf",
        section_name="1.1 Gradient Descent",
    )


class _InMemoryVisualGraphDB:
    def __init__(self):
        self.sessions = {}
        self.learned = []
        self.misconceptions = {}

    def get_concepts_by_section(self, *args, **kwargs):
        return []

    def get_section_prerequisites(self, *args, **kwargs):
        return []

    def get_learned_concepts(self, *args, **kwargs):
        return [c for c, _ in self.learned]

    def get_learner_misconceptions(self, *args, **kwargs):
        return []

    def get_chat_history(self, *args, **kwargs):
        return []

    def mark_concept_as_learned(self, concept, user_id="guest_01"):
        self.misconceptions.pop((user_id, concept), None)
        self.learned.append((concept, user_id))

    def mark_concept_misconception(self, concept, detail, user_id="guest_01"):
        self.misconceptions[(user_id, concept)] = detail

    def save_lesson_session(self, user_id, file_name, section_title, session_data, paused_concept=""):
        self.sessions[(user_id, file_name, section_title)] = {**session_data, "paused_concept": paused_concept}

    def get_lesson_session(self, user_id, file_name, section_title):
        return self.sessions.get((user_id, file_name, section_title))

    def clear_lesson_session(self, user_id, file_name, section_title):
        self.sessions.pop((user_id, file_name, section_title), None)

    def save_chat_turn(self, **kwargs):
        pass


class _StubProfessorVisual(BaseAgent):
    name = "professor"
    role = "Socratic Professor"

    def __init__(self):
        super().__init__()
        self.calls = 0

    def run(self, task, blackboard):
        self.calls += 1
        if self.calls == 1:
            return self._build_result(task, "Attention weight matrix highlights token focus.", confidence=0.95)
        return self._build_result(task, "Example 1: Computing scaled dot-product weights.", confidence=0.9)


def test_visual_socratic_checkpoint_wrong_and_right_box_selection():
    graph_db = _InMemoryVisualGraphDB()
    rt = MultiAgentRuntime(critic_enabled=False, stream_agent_outputs=True, graph_db=graph_db)
    rt.agents["professor"] = _StubProfessorVisual()

    step_data = {
        "step_title": "Self-Attention",
        "main_entities": ["Attention"],
        "figures": [
            {
                "figure_id": "sec_0_fig_1",
                "title": "Figure 1: Attention Block",
                "image_url": "/api/assets/doc/sec_0_fig_1.png",
                "hotspots": [
                    {"id": "hs_1", "label": "Softmax Gate", "box_2d": [200, 200, 400, 400]},
                ],
            }
        ],
    }

    # 1. Wrong click -> compare_regions + HAS_MISCONCEPTION
    pause_events = list(
        rt.execute_learning(
            user_id="u1",
            target_file="attn.pdf",
            target_section="Sec 1",
            step_data=step_data,
            macro_context="Self-attention uses softmax weights.",
            interactive_checkpoints=True,
        )
    )
    ckpt = next(e for e in pause_events if e.get("type") == "socratic_checkpoint")
    assert ckpt["session"]["target_figure_id"] == "sec_0_fig_1"
    assert ckpt["session"]["target_hotspot_label"] == "Softmax Gate"
    assert ckpt["session"]["target_box"] == [200, 200, 400, 400]

    wrong_resume = list(
        rt.resume_learning(
            user_id="u1",
            target_file="attn.pdf",
            target_section="Sec 1",
            student_reply="",
            action="answer",
            selected_box=[800, 800, 900, 900],
        )
    )
    visual_evts = [e for e in wrong_resume if e.get("type") == "visual_action"]
    assert any(e["visual_action"]["action"] == "compare_regions" for e in visual_evts)
    assert ("u1", "Attention") in graph_db.misconceptions

    # 2. Right click -> spotlight + HAS_LEARNED
    graph_db2 = _InMemoryVisualGraphDB()
    rt2 = MultiAgentRuntime(critic_enabled=False, stream_agent_outputs=True, graph_db=graph_db2)
    rt2.agents["professor"] = _StubProfessorVisual()
    list(
        rt2.execute_learning(
            user_id="u1",
            target_file="attn.pdf",
            target_section="Sec 1",
            step_data=step_data,
            macro_context="Self-attention uses softmax weights.",
            interactive_checkpoints=True,
        )
    )
    right_resume = list(
        rt2.resume_learning(
            user_id="u1",
            target_file="attn.pdf",
            target_section="Sec 1",
            student_reply="",
            action="answer",
            selected_box=[250, 250, 350, 350],
        )
    )
    right_visual = [e for e in right_resume if e.get("type") == "visual_action"]
    assert any(e["visual_action"]["action"] == "spotlight" for e in right_visual)
    assert ("Attention", "u1") in graph_db2.learned


def test_support_agent_visual_ink_multimodal_and_widget_state():
    captured = {}
    tiny_b64 = base64.b64encode(VALID_PNG_BYTES).decode("ascii")

    class _MockMultimodalLLM:
        def invoke(self, messages, **kwargs):
            captured["messages"] = messages
            captured["kwargs"] = kwargs
            return MagicMock(
                content=(
                    '{"action": "answer", '
                    '"response": "Vùng khoanh tròn chính là khối Attention.", '
                    '"verified_concepts": [], '
                    '"visual_actions": [{"action": "spotlight", "figure_id": "fig_1", "box_2d": [120, 150, 320, 450], "label": "Attention"}]}'
                )
            )

    agent = SupportAgent(llm=_MockMultimodalLLM())
    res = agent.route_and_answer(
        query="Đây là khối nào vậy thầy?",
        semantic_memory=[],
        recent_history=[],
        annotated_image_b64=f"data:image/png;base64,{tiny_b64}",
        figure_id="fig_1",
        widget_state={"sim_1": {"rate": 2.5}},
        visual_figures=[{"figure_id": "fig_1", "title": "Hình 1", "hotspots": []}],
    )

    assert res["action"] == "answer"
    assert "Attention" in res["response"]
    assert len(res["visual_actions"]) == 1
    assert res["visual_actions"][0]["action"] == "spotlight"
    assert res["visual_actions"][0]["figure_id"] == "fig_1"

    human_msg = captured["messages"][1]
    assert isinstance(human_msg, tuple) and human_msg[0] == "human"
    msg_content = human_msg[1]
    assert isinstance(msg_content, list)
    assert any(part.get("type") == "image_url" for part in msg_content if isinstance(part, dict))
    text_blob = " ".join(part.get("text", "") for part in msg_content if isinstance(part, dict))
    assert "sim_1" in text_blob
    assert "2.5" in text_blob
