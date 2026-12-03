"""Stage 2 unit tests: persistence, ModeSwitchService, DisciplineProfiler, Ingestion & ProjectStudioService."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from application.contracts import IngestDocumentRequest
from application.discipline_profiler import (
    DISCIPLINE_CATEGORIES,
    DisciplineProfiler,
    format_discipline_pedagogy_block,
)
from application.exceptions import ValidationError
from application.facade import LearningApplication
from application.ingestion_service import IngestionService
from application.mode_switch_service import ModeSwitchService
from application.project_studio_service import ProjectStudioService
from core.extension_contracts import (
    CourseModeState,
    CourseProjectState,
    LosslessModeSwitchRequest,
)
from core.schemas import BlackboardState
from database.semantic_dag import Neo4jManager
from runtime.agent_runtime import MultiAgentRuntime


class _InMemoryVectorStore:
    def __init__(self):
        self.sections = {}
        self.questions = {}
        self.curriculum = {}

    def upsert_section(self, content, metadata, doc_id):
        self.sections[doc_id] = {"page_content": content, "metadata": dict(metadata)}

    def upsert_curriculum_group(self, group_data, parent_id, source_file, chapter, section):
        self.curriculum.setdefault((source_file, section), []).append(dict(group_data))

    def upsert_questions(self, questions, parent_id, source_file):
        self.questions[parent_id] = list(questions)

    def get_section_exact(self, target_file, target_section):
        return [
            v
            for v in self.sections.values()
            if v["metadata"].get("source") == target_file and v["metadata"].get("section") == target_section
        ]

    def get_all_sections_for_file(self, target_file):
        return [v for v in self.sections.values() if v["metadata"].get("source") == target_file]

    def list_sources(self):
        return sorted({v["metadata"].get("source") for v in self.sections.values() if v["metadata"].get("source")})

    def search_semantic_memory(self, user_id, query, limit=5):
        return []

    def search_candidates_and_fetch_parent(self, **kwargs):
        return []

    def get_section_questions(self, parent_id):
        return []

    def upsert_user_memory(self, *args, **kwargs):
        pass


class _StubDocProcessor:
    def process_document(self, *, content, filename, file_bytes=None):
        sections = []
        toc = {}
        cur_chap = "Chương 1: Tổng quan"
        cur_sec = "Mục 1.1: Giới thiệu"
        buf = []
        for line in content.splitlines():
            if line.startswith("# "):
                if buf:
                    sections.append({
                        "page_content": "\n".join(buf),
                        "metadata": {"Chapter": cur_chap, "Section": cur_sec, "seq_id": len(sections)},
                    })
                    buf = []
                cur_chap = line[2:].strip()
                toc.setdefault(cur_chap, [])
            elif line.startswith("## "):
                if buf:
                    sections.append({
                        "page_content": "\n".join(buf),
                        "metadata": {"Chapter": cur_chap, "Section": cur_sec, "seq_id": len(sections)},
                    })
                    buf = []
                cur_sec = line[3:].strip()
                toc.setdefault(cur_chap, []).append(cur_sec)
            else:
                buf.append(line)
        if buf or not sections:
            toc.setdefault(cur_chap, [])
            if cur_sec not in toc[cur_chap]:
                toc[cur_chap].append(cur_sec)
            sections.append({
                "page_content": "\n".join(buf) or content,
                "metadata": {"Chapter": cur_chap, "Section": cur_sec, "seq_id": len(sections)},
            })
        return sections, toc


class _StubLLMService:
    def __init__(self):
        self.llm = self
        self.chat_llm = self
        self.extract_calls = []

    def invoke(self, *args, **kwargs):
        return MagicMock(content="{}")

    def extract_section_curriculum_and_dag(self, text, existing_nodes=None):
        self.extract_calls.append(text[:40])
        return {
            "main_entities": ["Gradient Descent"],
            "teaching_roadmap": [
                {"step_id": "s1", "step_title": "Core", "content_focus": text[:80], "required_agents": ["professor"]}
            ],
            "knowledge_graph": {
                "nodes": [{"canonical_name": "Gradient Descent", "display_label": "Gradient Descent", "type": "concept", "is_main": True}],
                "edges": [],
            },
        }

    def generate_hypothetical_questions(self, text, num_questions=5):
        return ["What is the core idea?"]


def _make_offline_neo4j(tmp_path) -> Neo4jManager:
    snap_path = tmp_path / "graph_local.json"
    mgr = Neo4jManager.__new__(Neo4jManager)
    mgr.driver = None
    mgr.is_connected = False
    mgr.local_persist_enabled = True
    mgr._local_snapshot_path = str(snap_path)
    return mgr


def test_neo4j_new_offline_persistence_for_mode_and_project_state(tmp_path):
    mgr = _make_offline_neo4j(tmp_path)
    course = mgr.create_course("Giải tích 1", course_id="c_math_01")
    assert course["course_id"] == "c_math_01"

    mode_payload = CourseModeState(
        course_id="c_math_01",
        depth_mode="express",
        discipline_override="stem_theoretical",
        bg_extraction_status="completed",
        bg_extraction_progress=100.0,
        deep_ready=True,
    ).model_dump()
    mgr.save_course_mode_state("c_math_01", mode_payload)

    proj_payload = CourseProjectState(
        course_id="c_math_01",
        enabled=True,
        frozen=False,
        selection_mode="custom",
    ).model_dump()
    mgr.save_course_project_state("c_math_01", proj_payload, user_id="alice")

    # Reload into fresh Neo4jManager.__new__ instance from graph_local.json
    reloaded = _make_offline_neo4j(tmp_path)
    reloaded._snapshot_lock = reloaded._get_snapshot_lock()
    reloaded._load_local_snapshot()

    loaded_mode = reloaded.get_course_mode_state("c_math_01")
    assert loaded_mode is not None
    assert loaded_mode["depth_mode"] == "express"
    assert loaded_mode["discipline_override"] == "stem_theoretical"
    assert loaded_mode["deep_ready"] is True

    loaded_proj = reloaded.get_course_project_state("c_math_01", user_id="alice")
    assert loaded_proj is not None
    assert loaded_proj["enabled"] is True
    assert loaded_proj["selection_mode"] == "custom"

    # Multi-user isolation: another user does not inherit alice's project
    assert reloaded.get_course_project_state("c_math_01", user_id="bob") is None


def test_mode_switch_service_0s_lossless_with_audit_counts_and_session_sync(tmp_path):
    mgr = _make_offline_neo4j(tmp_path)
    mgr.create_course("Machine Learning", course_id="c_ml")
    mgr.attach_document_to_course("c_ml", "doc_1.md", display_name="Lecture 1")
    mgr.save_course_mode_state(
        "c_ml",
        CourseModeState(
            course_id="c_ml",
            depth_mode="express",
            bg_extraction_status="processing",
            bg_extraction_progress=40.0,
            deep_ready=False,
        ).model_dump(),
    )

    # Seed concepts, mastery, FSRS, board sheets, chat turns, handovers
    mgr.save_knowledge_graph(
        nodes=[
            {"id": "Loss", "canonical_name": "Loss", "type": "concept", "is_main": True},
            {"id": "Grad", "canonical_name": "Grad", "type": "concept", "is_main": True},
        ],
        edges=[],
        file_name="doc_1.md",
        chapter_name="Ch1",
        section_title="Sec1",
        main_entities=["Loss", "Grad"],
    )
    mgr.save_knowledge_graph(
        nodes=[{"id": "UnrelatedConcept", "canonical_name": "UnrelatedConcept", "type": "concept", "is_main": True}],
        edges=[],
        file_name="other_doc.md",
        chapter_name="Ch1",
        section_title="Sec1",
        main_entities=[],
    )
    mgr.mark_concept_as_learned("Loss", user_id="u1")
    mgr.mark_concept_as_learned("Grad", user_id="u1")
    mgr.mark_concept_as_learned("UnrelatedConcept", user_id="u1")

    bb = BlackboardState(user_id="u1", target_file="course::c_ml", target_section="Sec1")
    bb.artifacts["depth_mode"] = "express"
    bb.artifacts["board_state"] = {
        "active_sheet_id": "sh_1",
        "sheets": [
            {"sheet_id": "sh_1", "title": "Sheet 1", "items": [{"id": "eq_1", "op": "write_eq"}]},
            {"sheet_id": "sh_2", "title": "Sheet 2", "items": []},
        ],
    }
    sess_data = {
        "session_id": "s_ml_1",
        "status": "WAITING_SOCRATIC",
        "depth_mode": "express",
        "current_step_idx": 1,
        "total_steps": 3,
        "call_stack": [{"frame_id": "f0", "depth": 0, "frame_type": "main"}],
        "board_state": bb.artifacts["board_state"],
        "step_data_json": json.dumps({"depth_mode": "express", "step_title": "Sec1"}),
        "blackboard_json": bb.model_dump_json(),
    }
    mgr.save_lesson_session("u1", "course::c_ml", "Sec1", sess_data, paused_concept="Loss")

    mgr.save_chat_turn("u1", "t1", "q1", "a1", ["Loss"], target_file="course::c_ml", target_section="Sec1")
    mgr.save_chat_turn("u1", "t2", "q2", "a2", ["Grad"], target_file="doc_1.md", target_section="Sec1")
    mgr.save_section_handover("u1", "course::c_ml", "Intro", {"from_section": "Intro", "summary_text": "Done"})

    rt = MultiAgentRuntime(critic_enabled=False, graph_db=mgr)
    rt._local_sessions[rt._session_key("u1", "course::c_ml", "Sec1")] = dict(sess_data, file="course::c_ml", user_id="u1", section="Sec1")
    engine = SimpleNamespace(multi_agent_runtime=rt)

    svc = ModeSwitchService(graph_store=mgr, runtime_engine=engine)
    res = svc.switch_course_depth_mode(
        LosslessModeSwitchRequest(
            user_id="u1",
            course_id="c_ml",
            document_name="course::c_ml",
            from_mode="express",
            to_mode="deep",
        )
    )

    assert res.success is True
    assert res.from_mode == "express"
    assert res.to_mode == "deep"
    assert res.active_mode == "deep"
    assert res.preserved_mastery_count == 2
    assert res.preserved_fsrs_count == 2
    assert res.preserved_board_sheets_count == 2
    assert res.preserved_chat_turns_count == 2
    assert res.preserved_handovers_count == 1
    assert "Sec1" in res.migrated_sections
    assert any("Background figure" in w for w in res.warnings)

    # Verify session & board & call_stack remained completely intact while depth_mode updated
    updated_sess = mgr.get_lesson_session("u1", "course::c_ml", "Sec1")
    assert updated_sess["depth_mode"] == "deep"
    assert updated_sess["current_step_idx"] == 1
    assert len(updated_sess["board_state"]["sheets"]) == 2
    assert len(updated_sess["call_stack"]) == 1
    assert json.loads(updated_sess["step_data_json"])["depth_mode"] == "deep"
    assert json.loads(updated_sess["blackboard_json"])["artifacts"]["depth_mode"] == "deep"
    assert rt._local_sessions[rt._session_key("u1", "course::c_ml", "Sec1")]["depth_mode"] == "deep"


@pytest.mark.parametrize(
    "expected_cat,sample_text",
    [
        ("stem_theoretical", "Theorem 1.1: Let V be a vector space. Proof by eigenvalue decomposition and integral $$\\int_0^1 x^2 dx$$."),
        ("computer_science", "```python\ndef binary_tree_dfs(node):\n    return node.val\n```\nAlgorithm complexity O(n log n) and neural network transformer attention."),
        ("engineering_applied", "PID control system transfer function, circuit voltage impedance, thermodynamics actuator and sensor loop."),
        ("natural_sciences", "Organic chemistry oxidation-reduction reaction with catalyst, molecular structure and thermodynamics."),
        ("medicine_biology", "Clinical diagnosis, cell biology DNA/RNA transcription, enzyme metabolism, physiology and pharmacology."),
        ("economics_finance", "Macroeconomics inflation, GDP, central bank monetary policy, CAPM portfolio valuation and supply-demand equilibrium."),
        ("social_sciences", "Sociology survey methodology, cognitive bias in psychology, public policy governance and qualitative ethnography."),
        ("humanities_law", "Constitutional jurisprudence, contract law precedent, plaintiff vs defendant legal reasoning, ethics and philosophy."),
        ("general", "Today we reflect on everyday habits, organizing notes cleanly, and planning weekly personal goals."),
    ],
)
def test_discipline_profiler_all_9_categories_and_short_ref_heuristic(expected_cat, sample_text):
    profiler = DisciplineProfiler()
    prof = profiler.profile_document(sample_text, title="Study Material")
    assert prof.category == expected_cat
    assert prof.category in DISCIPLINE_CATEGORIES

    # Short / reference detection
    is_ref_short, reason_short = profiler.is_reference_or_short_doc("Short note on formulas.", {"Ch1": ["S1"]})
    assert is_ref_short is True
    assert reason_short

    is_ref_cs, reason_cs = profiler.is_reference_or_short_doc(
        "Python Cheat Sheet & Glossary\n" + ("word " * 600),
        {"Cheat Sheet": ["Syntax"], "Glossary": ["Terms"]},
        title="Python Quick Reference",
    )
    assert is_ref_cs is True
    assert reason_cs

    long_text = " ".join(["concept"] * 600)
    is_ref_long, _ = profiler.is_reference_or_short_doc(
        long_text,
        {"Chapter 1": ["S1", "S2"], "Chapter 2": ["S3", "S4"]},
        title="Full Textbook",
    )
    assert is_ref_long is False


def test_discipline_profiler_llm_fallback_and_2tier_override():
    # Mock LLM raising/returning non-JSON must never crash
    bad_llm_svc = SimpleNamespace(chat_llm=MagicMock(invoke=MagicMock(side_effect=RuntimeError("offline"))))
    profiler = DisciplineProfiler(llm_service=bad_llm_svc)
    prof = profiler.profile_document("General overview text without strong markers.", use_llm=True)
    assert prof.category == "general"

    # Override to humanities_law updates Tier 1 & Tier 2
    law_prof = profiler.apply_discipline_override(prof, "humanities_law")
    assert law_prof.category == "humanities_law"
    assert "pin_excerpt" in law_prof.recommended_board_ops
    assert "diagram_flow" in law_prof.recommended_board_ops
    assert law_prof.supports_symbolic_math is False
    assert law_prof.supports_code_workbench is False

    law_prompt = format_discipline_pedagogy_block(law_prof, lang="vi")
    assert "LẬP LUẬN & ĐỐI CHIẾU" in law_prompt
    assert "pin_excerpt" in law_prompt

    cs_prof = profiler.apply_discipline_override(prof, "computer_science")
    cs_prompt = format_discipline_pedagogy_block(cs_prof, lang="en")
    assert "STEM / CODE / QUANTITATIVE" in cs_prompt
    assert "trace_step" in cs_prompt

    # Clearing override restores auto-profile
    restored = profiler.apply_discipline_override(law_prof, None, auto_profile=prof)
    assert restored.category == "general"


def test_fast_start_express_and_deep_with_course_inheritance_and_milestone_sync(tmp_path):
    mgr = _make_offline_neo4j(tmp_path)
    vec = _InMemoryVectorStore()
    llm_svc = _StubLLMService()
    ing = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=llm_svc,
        document_processor=_StubDocProcessor(),
    )
    app = LearningApplication(
        ingestion=ing,
        runtime_engine=SimpleNamespace(llm_service=llm_svc),
        vector_store=vec,
        graph_store=mgr,
    )

    doc1_content = (
        "# Chương 1: Hàm số & Đạo hàm\n"
        "## Đạo hàm cơ bản\n"
        + ("Nội dung giải tích đại số định lý chứng minh " * 120)
        + "\n# Chương 2: Tối ưu hóa\n"
        "## Gradient Descent\n"
        + ("Thuật toán gradient descent lặp cập nhật trọng số " * 120)
    )
    req1, meta1 = app.prepare_ingest_request(
        raw_name="lecture_1.md",
        content=doc1_content,
        user_id="u1",
        course_title="Toán Tối ưu",
        depth_choice="express",
    )
    assert meta1["depth_choice"] == "express"
    assert req1.ingestion_config["extract_visual_figures"] is True
    assert req1.ingestion_config["build_full_dag"] is True

    job1 = app.ingest_fast_start(req1)
    assert job1["file_name"] == req1.file_name
    assert job1["depth_choice"] == "express"

    # Wait briefly for daemon background enrichment thread to complete
    deadline = time.time() + 5.0
    while time.time() < deadline:
        st = app.get_ingestion_status(req1.file_name)
        if st.get("status") == "completed":
            break
        time.sleep(0.05)

    mode1 = app.get_course_mode_state(meta1["course_id"], user_id="u1")
    assert mode1["depth_mode"] == "express"
    assert mode1["bg_extraction_status"] == "completed"
    assert mode1["bg_extraction_progress"] == 100.0
    assert mode1["deep_ready"] is True

    # Mark Chapter 1 completed via handover BEFORE enabling Project mid-stream!
    mgr.save_section_handover("u1", req1.file_name, "Đạo hàm cơ bản", {"from_section": "Đạo hàm cơ bản", "summary_text": "Done"})

    # Enable project mid-stream -> generates 3 suggestions, pick suggestion 0 -> Chapter 1 auto-ticked!
    toggled_on = app.toggle_course_project(meta1["course_id"], user_id="u1", enabled=True)
    assert toggled_on["enabled"] is True
    assert len(toggled_on["suggestions"]) == 3

    selected = app.select_course_project(
        meta1["course_id"],
        user_id="u1",
        selection_mode="suggested",
        suggestion_id=toggled_on["suggestions"][0]["suggestion_id"],
    )
    assert selected["enabled"] is True
    assert selected["frozen"] is False
    assert len(selected["workspace"]["milestones"]) == 2
    assert selected["workspace"]["milestones"][0]["status"] == "completed"
    assert selected["workspace"]["milestones"][1]["status"] == "available"
    assert selected["workspace"]["completion_percent"] == 50.0

    # Freeze project (disable) -> data preserved intact
    frozen = app.toggle_course_project(meta1["course_id"], user_id="u1", enabled=False)
    assert frozen["enabled"] is False
    assert frozen["frozen"] is True
    assert frozen["workspace"]["completion_percent"] == 50.0
    assert len(frozen["workspace"]["milestones"]) == 2

    # Attach 2nd doc to same course -> inherits depth_mode="express" even if request omitted/differed, updates milestones!
    doc2_content = (
        "# Chương 3: Mạng Nơ-ron\n"
        "## Backpropagation\n"
        + ("Lan truyền ngược chuỗi đạo hàm " * 120)
    )
    req2, meta2 = app.prepare_ingest_request(
        raw_name="lecture_2.md",
        content=doc2_content,
        user_id="u1",
        course_id=meta1["course_id"],
        depth_choice="deep",
    )
    assert meta2["inherited_from_course"] == "true"
    assert meta2["depth_choice"] == "express"
    app.ingest_fast_start(req2)

    deadline2 = time.time() + 5.0
    while time.time() < deadline2:
        if app.get_ingestion_status(req2.file_name).get("status") == "completed":
            break
        time.sleep(0.05)

    # Complete Chapter 2 while frozen, then unfreeze -> newly completed chapter auto-ticked & Chapter 3 milestone added!
    mgr.save_section_handover("u1", req2.file_name, "Gradient Descent", {"from_section": "Gradient Descent", "summary_text": "Done"})
    mgr.save_section_handover("u1", req1.file_name, "Gradient Descent", {"from_section": "Gradient Descent", "summary_text": "Done"})
    unfrozen = app.toggle_course_project(meta1["course_id"], user_id="u1", enabled=True)
    assert unfrozen["enabled"] is True
    assert unfrozen["frozen"] is False
    ms_list = unfrozen["workspace"]["milestones"]
    assert len(ms_list) == 3
    by_chap = {m["linked_chapter"]: m for m in ms_list}
    assert by_chap["Chương 1: Hàm số & Đạo hàm"]["status"] == "completed"
    assert by_chap["Chương 2: Tối ưu hóa"]["status"] == "completed"
    assert by_chap["Chương 3: Mạng Nơ-ron"]["status"] == "available"

    # Explicit "none" selection clears workspace
    no_proj = app.select_course_project(meta1["course_id"], user_id="u1", selection_mode="none")
    assert no_proj["enabled"] is False
    assert no_proj["selection_mode"] == "none"
    assert no_proj["workspace"] is None

    # Custom project validation
    with pytest.raises(ValidationError):
        app.select_course_project(meta1["course_id"], user_id="u1", selection_mode="custom", custom_title="   ")


def test_ingest_fast_start_concurrency_race_and_multidoc_auto_profile_preservation(tmp_path):
    mgr = _make_offline_neo4j(tmp_path)
    vec = _InMemoryVectorStore()
    llm_svc = _StubLLMService()
    ing = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=llm_svc,
        document_processor=_StubDocProcessor(),
    )
    app = LearningApplication(
        ingestion=ing,
        runtime_engine=SimpleNamespace(llm_service=llm_svc),
        vector_store=vec,
        graph_store=mgr,
    )

    orig_profile = app.discipline_profiler.profile_document
    race_gate = {"wait_for_file": ""}

    def _delayed_profile(*args, **kwargs):
        time.sleep(0.15)
        target_f = race_gate["wait_for_file"]
        if target_f:
            t_end = time.time() + 5.0
            while time.time() < t_end:
                if app.get_ingestion_status(target_f).get("status") == "completed":
                    break
                time.sleep(0.02)
            # Give _on_ingestion_job_update a moment to run while CourseModeState is still None
            time.sleep(0.05)
        return orig_profile(*args, **kwargs)

    app.discipline_profiler.profile_document = _delayed_profile  # type: ignore[method-assign]

    # 1. Fast background completion while profile_document sleeps 0.15s+ must not leave CourseModeState stuck at processing
    short_law_doc = "# Chương 1: Tổng quan\n## Mục 1.1: Khái niệm\n" + ("Luật dân sự hợp đồng án lệ nguyên đơn bị đơn " * 12)
    req1, meta1 = app.prepare_ingest_request(
        raw_name="glossary_law.md",
        content=short_law_doc,
        user_id="u_race",
        course_title="Tài liệu học tập 1",
        depth_choice="express",
    )
    cid = meta1["course_id"]
    race_gate["wait_for_file"] = req1.file_name
    app.ingest_fast_start(req1)

    # Immediately after ingest_fast_start returns (with no post-return polling), persisted state must already be completed!
    persisted_1 = mgr.get_course_mode_state(cid)
    assert persisted_1 is not None
    assert persisted_1["bg_extraction_status"] == "completed"
    assert persisted_1["bg_extraction_progress"] == 100.0
    assert persisted_1["deep_ready"] is True
    assert persisted_1["recommend_no_project"] is True
    assert persisted_1["discipline_profile"]["category"] == "humanities_law"

    # 2. Attaching a 2nd substantive generic-worded doc flips recommend_no_project True -> False
    #    without _on_ingestion_job_update clobbering it back to True, and preserves stronger humanities_law auto-profile
    race_gate["wait_for_file"] = ""
    substantive_generic_doc = (
        "# Chương 2: Kế hoạch học tập\n## Mục 2.1: Tổng hợp\n"
        + ("học tập ghi chú chuẩn bị nội dung tổng hợp hàng ngày " * 140)
        + "\n# Chương 3: Thực hành\n## Mục 3.1: Ôn tập\n"
        + ("lập kế hoạch theo dõi tiến độ ôn tập bài học " * 140)
    )
    req2, _ = app.prepare_ingest_request(
        raw_name="study_guide_general.md",
        content=substantive_generic_doc,
        user_id="u_race",
        course_id=cid,
        depth_choice="deep",
    )
    app.ingest_fast_start(req2)

    deadline2 = time.time() + 5.0
    while time.time() < deadline2:
        st2 = app.get_ingestion_status(f"course::{cid}")
        ms2 = mgr.get_course_mode_state(cid) or {}
        if st2.get("status") == "completed" and ms2.get("bg_extraction_status") == "completed" and ms2.get("deep_ready") is True:
            break
        time.sleep(0.02)

    # Also explicitly fire a late job update payload to verify field-scoped non-clobbering merge
    app._on_ingestion_job_update(
        {
            "course_id": cid,
            "file_name": req2.file_name,
            "bg_extraction_status": "completed",
            "bg_extraction_progress": 100.0,
        }
    )

    persisted_2 = mgr.get_course_mode_state(cid)
    assert persisted_2 is not None
    assert persisted_2["bg_extraction_status"] == "completed"
    assert persisted_2["bg_extraction_progress"] == 100.0
    assert persisted_2["deep_ready"] is True
    assert persisted_2["recommend_no_project"] is False
    assert persisted_2["discipline_profile"]["category"] == "humanities_law"


def test_fast_start_bg_completion_refreshes_syllabus_and_autoticks_via_concepts_learn(tmp_path):
    class _CourseVectorStore(_InMemoryVectorStore):
        def get_section_exact(self, target_file, target_section):
            return [
                v
                for v in self.sections.values()
                if v["metadata"].get("source") == target_file
                and (not target_section or v["metadata"].get("section") == target_section)
            ]

    class _SectionAwareLLM(_StubLLMService):
        def extract_section_curriculum_and_dag(self, text, existing_nodes=None):
            ent = "Topology Open Sets" if "open sets" in text.lower() else "Betti Homology"
            self.extract_calls.append(ent)
            return {
                "main_entities": [ent],
                "teaching_roadmap": [
                    {"step_id": "s1", "step_title": ent, "content_focus": text[:80], "required_agents": ["professor"]}
                ],
                "knowledge_graph": {
                    "nodes": [{"canonical_name": ent, "display_label": ent, "type": "concept", "is_main": True}],
                    "edges": [],
                },
            }

    mgr = _make_offline_neo4j(tmp_path)
    vec = _CourseVectorStore()
    llm_svc = _SectionAwareLLM()
    ing = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=llm_svc,
        document_processor=_StubDocProcessor(),
    )
    app = LearningApplication(
        ingestion=ing,
        runtime_engine=SimpleNamespace(llm_service=llm_svc),
        vector_store=vec,
        graph_store=mgr,
    )

    doc_content = (
        "# Chapter 1: Topology\n"
        "## Section 1.1: Open Sets\n"
        + ("Topology defines open sets and continuous maps. " * 40)
        + "\n# Chapter 2: Homology\n"
        "## Section 2.1: Betti Numbers\n"
        + ("Algebraic homology groups count topological holes. " * 40)
    )
    req, meta = app.prepare_ingest_request(
        raw_name="topology.md",
        content=doc_content,
        user_id="guest_01",
        course_title="Topology Course",
        depth_choice="express",
    )
    cid = meta["course_id"]
    app.ingest_fast_start(req)

    # Wait for background enrichment and _on_ingestion_job_update completion
    deadline = time.time() + 5.0
    while time.time() < deadline:
        st = app.get_ingestion_status(f"course::{cid}")
        ms = mgr.get_course_mode_state(cid) or {}
        if st.get("status") == "completed" and ms.get("bg_extraction_status") == "completed":
            break
        time.sleep(0.02)

    # Persisted syllabus must be refreshed automatically with extracted main_entities & ready status
    refreshed_syl = mgr.get_course_syllabus(cid)
    assert refreshed_syl is not None
    all_slices = [
        sl
        for u in refreshed_syl.get("units", [])
        for sl in u.get("source_slices", [])
    ]
    assert len(all_slices) == 2
    assert all(sl.get("ingestion_status") == "ready" for sl in all_slices)
    assert all(sl.get("main_entities") for sl in all_slices)

    # Course-level chapter graph query must filter strictly to requested chapter
    ch1_graph = app.get_graph("guest_01", chapter_name="Chapter 1: Topology", course_id=cid)
    assert [n["id"] for n in ch1_graph.nodes] == ["Topology Open Sets"]

    # Learn Chapter 1 concept (concepts/learn path, no section handover) -> select project mid-stream
    mgr.mark_concept_as_learned("Topology Open Sets", user_id="guest_01")
    sugs = app.generate_project_suggestions(cid, user_id="guest_01")["suggestions"]
    sel = app.select_course_project(
        cid,
        user_id="guest_01",
        selection_mode="suggested",
        suggestion_id=sugs[0]["suggestion_id"],
    )
    by_chap = {m["linked_chapter"]: m["status"] for m in sel["workspace"]["milestones"]}
    assert by_chap["Chapter 1: Topology"] == "completed"
    assert by_chap["Chapter 2: Homology"] == "available"

    # Freeze -> learn Chapter 2 concept -> unfreeze auto-ticks Chapter 2
    app.toggle_course_project(cid, user_id="guest_01", enabled=False)
    mgr.mark_concept_as_learned("Betti Homology", user_id="guest_01")
    resumed = app.toggle_course_project(cid, user_id="guest_01", enabled=True)
    resumed_by_chap = {m["linked_chapter"]: m["status"] for m in resumed["workspace"]["milestones"]}
    assert resumed_by_chap["Chapter 1: Topology"] == "completed"
    assert resumed_by_chap["Chapter 2: Homology"] == "completed"


def test_project_studio_stale_syllabus_rebuild_and_locator_fallback(tmp_path):
    class _CourseVectorStore(_InMemoryVectorStore):
        def get_section_exact(self, target_file, target_section):
            return [
                v
                for v in self.sections.values()
                if v["metadata"].get("source") == target_file
                and (not target_section or v["metadata"].get("section") == target_section)
            ]

    mgr = _make_offline_neo4j(tmp_path)
    vec = _CourseVectorStore()
    cid = "c_stale"
    did = "doc_stale.md"
    mgr.create_course("Optics", course_id=cid)
    mgr.attach_document_to_course(cid, did, display_name="Optics")
    mgr.save_table_of_contents(did, {"Chapter 1: Optics": ["Section 1.1: Refraction"]})

    # Seed stale Phase-1 syllabus in graph_store while vector_store already has enriched ready record
    mgr.save_course_syllabus(
        cid,
        {
            "course_id": cid,
            "table_of_contents": {"Chapter 1: Optics": ["Section 1.1: Refraction"]},
            "units": [
                {
                    "unit_id": "u1",
                    "title": "Section 1.1: Refraction",
                    "chapter": "Chapter 1: Optics",
                    "source_slices": [
                        {
                            "doc_id": did,
                            "display_name": "Optics",
                            "section": "Section 1.1: Refraction",
                            "role": "deep_theory",
                            "seq_id": 0,
                            "main_entities": [],
                            "ingestion_status": "pending",
                        }
                    ],
                }
            ],
        },
    )
    vec.upsert_section(
        "Snell law governs light refraction.",
        {
            "source": did,
            "Chapter": "Chapter 1: Optics",
            "section": "Section 1.1: Refraction",
            "seq_id": 0,
            "main_entities": "Snell Law",
            "ingestion_status": "ready",
        },
        "p_optics_1",
    )

    svc = ProjectStudioService(graph_store=mgr, vector_store=vec)
    course = mgr.get_course(cid)
    rebuilt = svc._get_course_syllabus(cid, course, "guest_01")
    assert rebuilt["units"][0]["source_slices"][0]["main_entities"] == ["Snell Law"]
    assert rebuilt["units"][0]["source_slices"][0]["ingestion_status"] == "ready"

    # Also verify _is_unit_completed locator fallback when slice main_entities are empty and vector_store is absent
    svc_no_vec = ProjectStudioService(graph_store=mgr, vector_store=None)
    mgr.save_knowledge_graph(
        nodes=[{"canonical_name": "Snell Law", "display_label": "Snell Law", "type": "concept", "is_main": True}],
        edges=[],
        file_name=did,
        chapter_name="Chapter 1: Optics",
        section_title="Section 1.1: Refraction",
        main_entities=["Snell Law"],
    )
    unit_empty_entities = {
        "title": "Section 1.1: Refraction",
        "chapter": "Chapter 1: Optics",
        "source_slices": [
            {
                "doc_id": did,
                "section": "Section 1.1: Refraction",
                "main_entities": [],
            }
        ],
    }
    assert (
        svc_no_vec._is_unit_completed(
            course_id=cid,
            user_id="guest_01",
            unit=unit_empty_entities,
            learned_set=set(),
            handovers_by_doc={},
            completed_sessions_by_doc={},
        )
        is False
    )
    assert (
        svc_no_vec._is_unit_completed(
            course_id=cid,
            user_id="guest_01",
            unit=unit_empty_entities,
            learned_set={"Snell Law"},
            handovers_by_doc={},
            completed_sessions_by_doc={},
        )
        is True
    )


def test_normalize_board_action_legacy_field_fallbacks():
    from runtime.protocols import normalize_board_action

    excerpt = normalize_board_action(
        {"op": "pin_excerpt", "title": "Trích dẫn", "quote": "Điều 1 Hiến pháp"},
        idx=1,
    )
    assert excerpt is not None
    assert excerpt["markdown"] == "Điều 1 Hiến pháp"

    note = normalize_board_action(
        {"op": "note", "title": "Phản biện", "content": "Ngoại lệ bất khả kháng"},
        idx=2,
    )
    assert note is not None
    assert note["text"] == "Ngoại lệ bất khả kháng"

    plot = normalize_board_action(
        {"op": "plot_math", "title": "Đồ thị", "fn": "x^2 - 2", "x_min": -3, "x_max": 3},
        idx=3,
    )
    assert plot is not None
    assert plot["functions"] == [{"expr": "x^2 - 2", "label": "x^2 - 2"}]
    assert plot["x_domain"] == [-3.0, 3.0]


def test_zero_chapter_course_project_select_empty_milestones_then_sync_after_attach(tmp_path):
    mgr = _make_offline_neo4j(tmp_path)
    vec = _InMemoryVectorStore()
    llm_svc = _StubLLMService()
    ing = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=llm_svc,
        document_processor=_StubDocProcessor(),
    )
    app = LearningApplication(
        ingestion=ing,
        runtime_engine=SimpleNamespace(llm_service=llm_svc),
        vector_store=vec,
        graph_store=mgr,
    )

    course = mgr.create_course("Empty Course 0 Chapters")
    cid = course["course_id"]

    selected = app.select_course_project(
        cid,
        user_id="u_empty",
        selection_mode="custom",
        custom_title="Custom Empty Course Project",
        custom_summary="Wait for real chapters",
    )
    assert selected["enabled"] is True
    assert selected["frozen"] is False
    assert selected["chapter_links"] == []
    ws = selected["workspace"]
    assert ws is not None
    assert ws["milestones"] == []
    assert ws["chapter_links"] == []
    assert ws["active_milestone_id"] is None
    assert ws["completion_percent"] == 0.0

    # Attach a real multi-chapter document -> sync_milestones_with_syllabus populates real milestones
    doc_content = (
        "# Chương 1: Nhập môn\n"
        "## Mục 1.1: Khái niệm\n"
        + ("Nội dung thuật toán cấu trúc dữ liệu đồ thị " * 120)
        + "\n# Chương 2: Ứng dụng\n"
        "## Mục 2.1: Thực hành\n"
        + ("Triển khai mã nguồn kiểm thử hệ thống " * 120)
    )
    req, _ = app.prepare_ingest_request(
        raw_name="attached_chapters.md",
        content=doc_content,
        user_id="u_empty",
        course_id=cid,
        depth_choice="deep",
    )
    app.ingest_fast_start(req)

    deadline = time.time() + 5.0
    while time.time() < deadline:
        if app.get_ingestion_status(req.file_name).get("status") == "completed":
            break
        time.sleep(0.05)

    synced = app.project_studio_service.sync_milestones_with_syllabus("u_empty", cid)
    synced_ws = synced.workspace
    assert synced_ws is not None
    titles = [ms.linked_chapter for ms in synced_ws.milestones]
    assert titles == ["Chương 1: Nhập môn", "Chương 2: Ứng dụng"]
    assert len(synced_ws.chapter_links) == 2
    assert synced_ws.active_milestone_id == synced_ws.milestones[0].milestone_id
    assert synced_ws.completion_percent == 0.0


def test_tier5_gap_s2_01_cross_user_project_isolation_and_legacy_migration(tmp_path):
    mgr = _make_offline_neo4j(tmp_path)
    mgr.create_course("Isolated Course", course_id="c_iso")

    alice_ps = CourseProjectState(
        course_id="c_iso",
        enabled=True,
        frozen=False,
        selection_mode="custom",
    ).model_dump()
    alice_ps["workspace"] = {
        "project_id": "proj_alice",
        "course_id": "c_iso",
        "user_id": "alice",
        "title": "Alice Secret Project",
        "summary": "Private",
        "discipline": "computer_science",
        "milestones": [],
        "chapter_links": [],
        "completion_percent": 0.0,
        "created_at_ms": 1,
        "updated_at_ms": 1,
    }
    mgr.save_course_project_state("c_iso", alice_ps, user_id="alice")

    # Reload from snapshot to verify disk persistence does not leak to guest_01 or bob
    reloaded = _make_offline_neo4j(tmp_path)
    reloaded._snapshot_lock = reloaded._get_snapshot_lock()
    reloaded._load_local_snapshot()

    assert reloaded.get_course_project_state("c_iso", user_id="alice")["workspace"]["title"] == "Alice Secret Project"
    assert reloaded.get_course_project_state("c_iso", user_id="bob") is None
    assert reloaded.get_course_project_state("c_iso", user_id="guest_01") is None

    # Legacy unmigrated course with project_states == {} and legacy project_state still migrates cleanly
    reloaded.create_course("Legacy Course", course_id="c_legacy")
    reloaded._courses_store()["c_legacy"]["project_states"] = {}
    reloaded._courses_store()["c_legacy"]["project_state"] = {
        "course_id": "c_legacy",
        "enabled": True,
        "frozen": False,
        "selection_mode": "custom",
    }
    assert reloaded.get_course_project_state("c_legacy", user_id="guest_01")["selection_mode"] == "custom"


def test_tier5_gap_s2_02_failed_and_cancelled_bg_extraction_never_marks_deep_ready(tmp_path):
    class _FailingLLMService(_StubLLMService):
        def extract_section_curriculum_and_dag(self, text, existing_nodes=None):
            raise RuntimeError("Simulated background LLM failure")

    mgr = _make_offline_neo4j(tmp_path)
    vec = _InMemoryVectorStore()
    llm_fail = _FailingLLMService()
    ing = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=llm_fail,
        document_processor=_StubDocProcessor(),
    )
    app = LearningApplication(
        ingestion=ing,
        runtime_engine=SimpleNamespace(llm_service=llm_fail),
        vector_store=vec,
        graph_store=mgr,
    )

    doc_content = "# Chapter 1: Fail\n## S1\n" + ("Algorithm failure test " * 40)
    req, meta = app.prepare_ingest_request(
        raw_name="fail_bg.md",
        content=doc_content,
        user_id="u_err",
        course_title="Fail BG Course",
        depth_choice="express",
    )
    cid = meta["course_id"]
    app.ingest_fast_start(req)

    deadline = time.time() + 5.0
    while time.time() < deadline:
        st_doc = app.get_ingestion_status(req.file_name)
        if st_doc.get("status") == "error":
            break
        time.sleep(0.03)
    assert app.get_ingestion_status(req.file_name)["status"] == "error"

    agg = app.get_ingestion_status(f"course::{cid}")
    assert agg["status"] == "error"
    assert agg["percent"] == 0.0

    mode_state = app.get_course_mode_state(cid, user_id="u_err")
    assert mode_state["bg_extraction_status"] != "completed"
    assert mode_state["bg_extraction_progress"] < 100.0
    assert mode_state["deep_ready"] is False

    # Also verify explicit mid-extraction cancellation never falsely marks completed/deep_ready
    import threading
    gate = threading.Event()

    class _BlockingLLM(_StubLLMService):
        def extract_section_curriculum_and_dag(self, text, existing_nodes=None):
            gate.wait(timeout=3.0)
            return super().extract_section_curriculum_and_dag(text, existing_nodes=existing_nodes)

    ing2 = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=_BlockingLLM(),
        document_processor=_StubDocProcessor(),
    )
    app2 = LearningApplication(
        ingestion=ing2,
        runtime_engine=SimpleNamespace(llm_service=_StubLLMService()),
        vector_store=vec,
        graph_store=mgr,
    )
    req2, meta2 = app2.prepare_ingest_request(
        raw_name="cancel_bg.md",
        content=doc_content,
        user_id="u_cancel",
        course_title="Cancel BG Course",
        depth_choice="express",
    )
    cid2 = meta2["course_id"]
    app2.ingest_fast_start(req2)
    ing2.cancel_job(req2.file_name)
    gate.set()

    agg2 = app2.get_ingestion_status(f"course::{cid2}")
    assert agg2["status"] == "cancelled"
    assert agg2["percent"] < 100.0
    mode2 = app2.get_course_mode_state(cid2, user_id="u_cancel")
    assert mode2["bg_extraction_status"] != "completed"
    assert mode2["bg_extraction_progress"] < 100.0
    assert mode2["deep_ready"] is False


def test_tier5_gap_s2_03_delete_document_prunes_syllabus_toc_and_syncs_milestones(tmp_path):
    mgr = _make_offline_neo4j(tmp_path)
    vec = _InMemoryVectorStore()
    vec.delete_source = lambda fn: [vec.sections.pop(k) for k in list(vec.sections) if vec.sections[k]["metadata"].get("source") == fn]  # type: ignore[attr-defined]
    llm_svc = _StubLLMService()
    ing = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=llm_svc,
        document_processor=_StubDocProcessor(),
    )
    app = LearningApplication(
        ingestion=ing,
        runtime_engine=SimpleNamespace(llm_service=llm_svc),
        vector_store=vec,
        graph_store=mgr,
    )

    req_a, meta_a = app.prepare_ingest_request(
        raw_name="docA.md",
        content="# Chapter A\n## Sec A1\n" + ("algorithm data structure " * 60),
        user_id="u_del",
        course_title="Multi-Doc Delete Course",
        depth_choice="deep",
    )
    cid = meta_a["course_id"]
    app.ingest_fast_start(req_a)
    req_b, _ = app.prepare_ingest_request(
        raw_name="docB.md",
        content="# Chapter B\n## Sec B1\n" + ("neural network transformer " * 60),
        user_id="u_del",
        course_id=cid,
        depth_choice="deep",
    )
    app.ingest_fast_start(req_b)

    deadline = time.time() + 5.0
    while time.time() < deadline:
        if app.get_ingestion_status(f"course::{cid}").get("status") == "completed":
            break
        time.sleep(0.03)

    ps = app.select_course_project(
        cid,
        user_id="u_del",
        selection_mode="custom",
        custom_title="Multi-Doc Project",
    )
    assert [m["linked_chapter"] for m in ps["workspace"]["milestones"]] == ["Chapter A", "Chapter B"]

    # Delete docB -> syllabus TOC & uncompleted Chapter B milestone must be removed cleanly
    app.delete_document(req_b.file_name)
    syl = mgr.get_course_syllabus(cid)
    assert list((syl or {}).get("table_of_contents", {}).keys()) == ["Chapter A"]
    ps_after = app.get_course_project_state(cid, user_id="u_del")
    assert [m["linked_chapter"] for m in ps_after["workspace"]["milestones"]] == ["Chapter A"]


def test_tier5_gap_s2_04_stale_suggestion_undo_after_discipline_switch_and_bogus_still_400(tmp_path):
    mgr = _make_offline_neo4j(tmp_path)
    vec = _InMemoryVectorStore()
    llm_svc = _StubLLMService()
    ing = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=llm_svc,
        document_processor=_StubDocProcessor(),
    )
    app = LearningApplication(
        ingestion=ing,
        runtime_engine=SimpleNamespace(llm_service=llm_svc),
        vector_store=vec,
        graph_store=mgr,
    )

    req, meta = app.prepare_ingest_request(
        raw_name="cs_proj.md",
        content="# Chapter 1: Trees\n## DFS\n" + ("algorithm binary tree python " * 60),
        user_id="u_undo",
        course_title="CS Algorithms",
        depth_choice="deep",
    )
    cid = meta["course_id"]
    app.ingest_fast_start(req)
    deadline = time.time() + 5.0
    while time.time() < deadline:
        if app.get_ingestion_status(req.file_name).get("status") == "completed":
            break
        time.sleep(0.03)

    sugg_resp = app.generate_project_suggestions(cid, user_id="u_undo")
    old_sid = sugg_resp["suggestions"][0]["suggestion_id"]
    old_title = sugg_resp["suggestions"][0]["title"]
    app.select_course_project(cid, user_id="u_undo", selection_mode="suggested", suggestion_id=old_sid)

    # Switch discipline -> refreshes suggestions, replacing old_sid in state.suggestions
    app.set_course_discipline(course_id=cid, category="humanities_law", user_id="u_undo")
    # Switch project to custom
    app.select_course_project(cid, user_id="u_undo", selection_mode="custom", custom_title="Temp Custom")

    # Undo back to old_sid succeeds cleanly even after discipline switch!
    restored = app.select_course_project(
        cid,
        user_id="u_undo",
        selection_mode="suggested",
        suggestion_id=old_sid,
    )
    assert restored["selection_mode"] == "suggested"
    assert restored["workspace"]["title"] == old_title

    # Bogus suggestion_id that was never valid for this course STILL raises ValidationError
    with pytest.raises(ValidationError):
        app.select_course_project(
            cid,
            user_id="u_undo",
            selection_mode="suggested",
            suggestion_id="sug_never_existed_999",
        )


def test_tier5_gap_s2_08b_python_ts_discipline_pedagogy_tier_parity():
    from pathlib import Path
    import re
    from application.discipline_profiler import HUMANITIES_SOCIAL_ECON_GROUP, STEM_GROUP

    ts_path = Path(__file__).resolve().parents[2] / "frontend" / "src" / "utils" / "stage2CourseState.ts"
    ts_text = ts_path.read_text(encoding="utf-8")

    # Parse every DISCIPLINE_CATEGORIES.<KEY>: { ... pedagogyTier: "...", boardStyle: "..." } block
    blocks = re.findall(
        r"\[DISCIPLINE_CATEGORIES\.([A-Z_]+)\]\s*:\s*\{(.*?)\n\s*\}",
        ts_text,
        re.DOTALL,
    )
    assert len(blocks) == 9
    ts_tiers: dict[str, tuple[str, str]] = {}
    for key, body in blocks:
        cat_name = key.lower()
        tier_m = re.search(r'pedagogyTier:\s*"([^"]+)"', body)
        style_m = re.search(r'boardStyle:\s*"([^"]+)"', body)
        assert tier_m and style_m
        ts_tiers[cat_name] = (tier_m.group(1), style_m.group(1))

    assert set(ts_tiers.keys()) == set(DISCIPLINE_CATEGORIES)
    for cat in DISCIPLINE_CATEGORIES:
        tier, style = ts_tiers[cat]
        if cat in STEM_GROUP:
            assert (tier, style) == ("stem", "stem_symbolic"), f"Mismatch for {cat}: {(tier, style)}"
        elif cat in HUMANITIES_SOCIAL_ECON_GROUP:
            assert (tier, style) == ("humanities_social", "argument_case"), f"Mismatch for {cat}: {(tier, style)}"
        else:
            assert (tier, style) == ("general", "balanced"), f"Mismatch for {cat}: {(tier, style)}"


def test_tier5_r2_01_unmigrated_legacy_project_state_never_leaks_to_other_users(tmp_path):
    mgr = _make_offline_neo4j(tmp_path)

    # 1. Empty project_states={} + legacy guest_01 project_state with workspace
    mgr.create_course("Legacy Stage1 Course", course_id="c_leg_1")
    mgr._courses_store()["c_leg_1"]["project_states"] = {}
    mgr._courses_store()["c_leg_1"]["project_state"] = {
        "course_id": "c_leg_1",
        "enabled": True,
        "frozen": False,
        "selection_mode": "custom",
        "workspace": {
            "project_id": "proj_leg_guest",
            "course_id": "c_leg_1",
            "user_id": "guest_01",
            "title": "Guest Stage1 Secret Project",
            "summary": "Private",
            "discipline": "computer_science",
            "milestones": [],
            "chapter_links": [],
            "completion_percent": 0.0,
            "created_at_ms": 1,
            "updated_at_ms": 1,
        },
    }
    mgr._save_local_snapshot()

    reloaded = _make_offline_neo4j(tmp_path)
    reloaded._snapshot_lock = reloaded._get_snapshot_lock()
    reloaded._load_local_snapshot()

    assert reloaded.get_course_project_state("c_leg_1", user_id="guest_01")["workspace"]["title"] == "Guest Stage1 Secret Project"
    assert reloaded.get_course_project_state("c_leg_1", user_id="bob") is None
    assert reloaded.get_course_project_state("c_leg_1", user_id="alice") is None

    # 2. Missing project_states key (not a dict) + legacy project_state without workspace
    reloaded.create_course("Legacy Missing Map", course_id="c_leg_2")
    c2 = reloaded._courses_store()["c_leg_2"]
    c2.pop("project_states", None)
    c2["project_state"] = {
        "course_id": "c_leg_2",
        "enabled": False,
        "frozen": False,
        "selection_mode": "custom",
    }
    assert reloaded.get_course_project_state("c_leg_2", user_id="guest_01")["selection_mode"] == "custom"
    assert reloaded.get_course_project_state("c_leg_2", user_id="bob") is None

    # 3. Legacy project_state explicitly owned by bob via workspace.user_id does not leak to guest_01 or alice
    reloaded.create_course("Legacy Bob Owned", course_id="c_leg_3")
    c3 = reloaded._courses_store()["c_leg_3"]
    c3["project_states"] = {}
    c3["project_state"] = {
        "course_id": "c_leg_3",
        "enabled": True,
        "frozen": False,
        "selection_mode": "custom",
        "workspace": {"project_id": "p_bob", "course_id": "c_leg_3", "user_id": "bob", "title": "Bob Legacy"},
    }
    assert reloaded.get_course_project_state("c_leg_3", user_id="bob")["workspace"]["title"] == "Bob Legacy"
    assert reloaded.get_course_project_state("c_leg_3", user_id="guest_01") is None
    assert reloaded.get_course_project_state("c_leg_3", user_id="alice") is None


def test_tier5_r2_02_restart_after_failed_or_cancelled_bg_never_flips_completed_or_deep_ready(tmp_path):
    class _PartialFailLLM(_StubLLMService):
        def extract_section_curriculum_and_dag(self, text, existing_nodes=None):
            if "CrashTriggerSectionTwo" in text:
                raise RuntimeError("Simulated section 2 crash")
            return super().extract_section_curriculum_and_dag(text, existing_nodes=existing_nodes)

    mgr = _make_offline_neo4j(tmp_path)
    vec = _InMemoryVectorStore()
    llm_partial = _PartialFailLLM()
    ing = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=llm_partial,
        document_processor=_StubDocProcessor(),
    )
    app = LearningApplication(
        ingestion=ing,
        runtime_engine=SimpleNamespace(llm_service=llm_partial),
        vector_store=vec,
        graph_store=mgr,
    )

    two_sec_doc = (
        "# Chapter 1: Intro\n## Section One Ok\n"
        + ("Gradient descent optimization fundamentals. " * 30)
        + "\n# Chapter 2: Failure\n## Section Two Crash\n"
        + ("CrashTriggerSectionTwo backpropagation crash test payload. " * 30)
    )
    req_err, meta_err = app.prepare_ingest_request(
        raw_name="restart_err.md",
        content=two_sec_doc,
        user_id="alice",
        course_title="Restart Fail Course",
        depth_choice="express",
    )
    cid_err = meta_err["course_id"]
    app.ingest_fast_start(req_err)

    deadline = time.time() + 5.0
    while time.time() < deadline:
        if app.get_ingestion_status(req_err.file_name).get("status") == "error":
            break
        time.sleep(0.03)
    assert app.get_ingestion_status(req_err.file_name)["status"] == "error"

    # Also create a cancelled course in the same store
    import threading
    gate = threading.Event()

    class _BlockingLLM(_StubLLMService):
        def extract_section_curriculum_and_dag(self, text, existing_nodes=None):
            gate.wait(timeout=3.0)
            return super().extract_section_curriculum_and_dag(text, existing_nodes=existing_nodes)

    ing_cancel = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=_BlockingLLM(),
        document_processor=_StubDocProcessor(),
    )
    app_cancel = LearningApplication(
        ingestion=ing_cancel,
        runtime_engine=SimpleNamespace(llm_service=_StubLLMService()),
        vector_store=vec,
        graph_store=mgr,
    )
    req_can, meta_can = app_cancel.prepare_ingest_request(
        raw_name="restart_cancel.md",
        content=two_sec_doc,
        user_id="alice",
        course_title="Restart Cancel Course",
        depth_choice="express",
    )
    cid_can = meta_can["course_id"]
    app_cancel.ingest_fast_start(req_can)
    ing_cancel.cancel_job(req_can.file_name)
    gate.set()

    # Also create a genuinely completed control course
    ing_ok = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=_StubLLMService(),
        document_processor=_StubDocProcessor(),
    )
    app_ok = LearningApplication(
        ingestion=ing_ok,
        runtime_engine=SimpleNamespace(llm_service=_StubLLMService()),
        vector_store=vec,
        graph_store=mgr,
    )
    req_ok, meta_ok = app_ok.prepare_ingest_request(
        raw_name="restart_ok.md",
        content=two_sec_doc,
        user_id="alice",
        course_title="Restart Completed Course",
        depth_choice="express",
    )
    cid_ok = meta_ok["course_id"]
    app_ok.ingest_fast_start(req_ok)
    deadline_ok = time.time() + 5.0
    while time.time() < deadline_ok:
        if app_ok.get_ingestion_status(f"course::{cid_ok}").get("status") == "completed":
            break
        time.sleep(0.03)

    # Simulate full backend restart: fresh Neo4jManager from graph_local.json, fresh IngestionService (empty _jobs), fresh LearningApplication
    mgr_restarted = _make_offline_neo4j(tmp_path)
    mgr_restarted._snapshot_lock = mgr_restarted._get_snapshot_lock()
    mgr_restarted._load_local_snapshot()
    ing_restarted = IngestionService(
        vector_store=vec,
        graph_store=mgr_restarted,
        llm_service=_StubLLMService(),
        document_processor=_StubDocProcessor(),
    )
    app_restarted = LearningApplication(
        ingestion=ing_restarted,
        runtime_engine=SimpleNamespace(llm_service=_StubLLMService()),
        vector_store=vec,
        graph_store=mgr_restarted,
    )

    err_status_after = app_restarted.get_ingestion_status(f"course::{cid_err}")
    assert err_status_after["status"] != "completed"
    assert err_status_after["percent"] == 50.0
    assert err_status_after["sections"]["Section Two Crash"] == "pending"

    err_mode_after = app_restarted.get_course_mode_state(cid_err, user_id="alice")
    assert err_mode_after["bg_extraction_status"] != "completed"
    assert err_mode_after["bg_extraction_progress"] < 100.0
    assert err_mode_after["deep_ready"] is False

    can_status_after = app_restarted.get_ingestion_status(f"course::{cid_can}")
    assert can_status_after["status"] != "completed"
    assert can_status_after["percent"] < 100.0

    can_mode_after = app_restarted.get_course_mode_state(cid_can, user_id="alice")
    assert can_mode_after["bg_extraction_status"] != "completed"
    assert can_mode_after["bg_extraction_progress"] < 100.0
    assert can_mode_after["deep_ready"] is False

    # Control completed course remains ready after restart
    ok_mode_after = app_restarted.get_course_mode_state(cid_ok, user_id="alice")
    assert ok_mode_after["bg_extraction_status"] == "completed"
    assert ok_mode_after["bg_extraction_progress"] == 100.0
    assert ok_mode_after["deep_ready"] is True


def test_tier5_r2_03_sync_ingest_syncs_milestones_for_all_course_users(tmp_path):
    mgr = _make_offline_neo4j(tmp_path)
    vec = _InMemoryVectorStore()
    llm_svc = _StubLLMService()
    ing = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=llm_svc,
        document_processor=_StubDocProcessor(),
    )
    app = LearningApplication(
        ingestion=ing,
        runtime_engine=SimpleNamespace(llm_service=llm_svc),
        vector_store=vec,
        graph_store=mgr,
    )

    req1, meta1 = app.prepare_ingest_request(
        raw_name="sync_u1.md",
        content="# Chap S1\n## Sec S1\n" + ("Algorithms and trees. " * 30),
        user_id="alice",
        course_title="Sync MultiUser Course",
        depth_choice="deep",
    )
    cid = meta1["course_id"]
    list(app.ingest(req1))

    alice_ps = app.select_course_project(
        cid,
        user_id="alice",
        selection_mode="custom",
        custom_title="Alice Sync Project",
    )
    assert [m["linked_chapter"] for m in alice_ps["workspace"]["milestones"]] == ["Chap S1"]

    # Bob ingests 2nd doc synchronously (async_mode=False -> app.ingest) into the same course
    req2, _ = app.prepare_ingest_request(
        raw_name="sync_u2.md",
        content="# Chap S2\n## Sec S2\n" + ("Graphs and shortest paths. " * 30),
        user_id="bob",
        course_id=cid,
        depth_choice="deep",
    )
    list(app.ingest(req2))

    alice_after = app.get_course_project_state(cid, user_id="alice")
    assert [m["linked_chapter"] for m in alice_after["workspace"]["milestones"]] == ["Chap S1", "Chap S2"]

    bob_after = app.get_course_project_state(cid, user_id="bob")
    assert bob_after["workspace"] is None
    assert bob_after["selection_mode"] == "none"
