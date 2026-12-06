"""Comprehensive Stage 3 unit tests for Project Studio services, SemanticDAG readiness, and EN|VI localization."""

from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from application.discipline_profiler import (
    DISCIPLINE_CATEGORIES,
    HUMANITIES_SOCIAL_ECON_GROUP,
    NO_PROJECT_REASON_CODES,
    STEM_GROUP,
    DisciplineProfiler,
    infer_no_project_reason_code,
    localize_no_project_reason,
)
from application.exceptions import ValidationError
from application.facade import LearningApplication
from application.ingestion_service import IngestionService
from application.project_studio_service import ProjectStudioService
from core.evidence_guard import evaluate_misconception_evidence
from core.extension_contracts import (
    CourseModeState,
    DeliverableCitation,
    ProjectBuildingBlock,
    ProjectDeliverable,
)
from core.fsrs_scheduler import DAY_MS
from database.semantic_dag import Neo4jManager
from tests.unit.test_stage2_services_and_persistence import (
    _InMemoryVectorStore,
    _StubDocProcessor,
    _StubLLMService,
    _make_offline_neo4j,
)


def _make_course_app(tmp_path, *, llm_service=None):
    mgr = _make_offline_neo4j(tmp_path)
    vec = _InMemoryVectorStore()

    def _get_section_exact(target_file, target_section):
        return [
            v
            for v in vec.sections.values()
            if v["metadata"].get("source") == target_file
            and (not target_section or v["metadata"].get("section") == target_section)
        ]

    vec.get_section_exact = _get_section_exact  # type: ignore[attr-defined]
    llm = llm_service or _StubLLMService()
    ing = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=llm,
        document_processor=_StubDocProcessor(),
    )
    app = LearningApplication(
        ingestion=ing,
        runtime_engine=SimpleNamespace(llm_service=llm),
        vector_store=vec,
        graph_store=mgr,
    )
    return app, mgr, vec


def _seed_stem_course(mgr: Neo4jManager, vec: _InMemoryVectorStore, *, cid: str = "c_stem", doc_id: str = "doc_stem.md"):
    mgr.create_course("Linear Algebra & Optimization", course_id=cid)
    mgr.attach_document_to_course(cid, doc_id, display_name="Linear Algebra")
    mgr.save_table_of_contents(
        doc_id,
        {
            "Chapter 1: Quadratic Identities": ["Binomial Expansion"],
            "Chapter 2: Gradient Descent": ["Convergence Bound"],
        },
    )
    mgr.save_course_mode_state(
        cid,
        CourseModeState(
            course_id=cid,
            depth_mode="deep",
            discipline_profile=DisciplineProfiler().apply_discipline_override(None, "stem_theoretical"),
            bg_extraction_status="completed",
            bg_extraction_progress=100.0,
            deep_ready=True,
        ).model_dump(),
    )
    mgr.save_course_syllabus(
        cid,
        {
            "course_id": cid,
            "table_of_contents": {
                "Chapter 1: Quadratic Identities": ["Binomial Expansion"],
                "Chapter 2: Gradient Descent": ["Convergence Bound"],
            },
            "units": [
                {
                    "unit_id": "u_ch1",
                    "chapter": "Chapter 1: Quadratic Identities",
                    "title": "Binomial Expansion",
                    "source_slices": [
                        {
                            "doc_id": doc_id,
                            "section": "Binomial Expansion",
                            "main_entities": ["Binomial Identity", "Rational Simplification"],
                            "ingestion_status": "ready",
                        }
                    ],
                },
                {
                    "unit_id": "u_ch2",
                    "chapter": "Chapter 2: Gradient Descent",
                    "title": "Convergence Bound",
                    "source_slices": [
                        {
                            "doc_id": doc_id,
                            "section": "Convergence Bound",
                            "main_entities": ["Learning Rate Bound", "Convexity"],
                            "ingestion_status": "ready",
                        }
                    ],
                },
            ],
        },
    )
    vec.upsert_section(
        "The difference of squares factors as x^2 - 1 = (x - 1)(x + 1), so \\frac{x^2 - 1}{x - 1} simplifies to x + 1 for x != 1. "
        "Notice also that (a - b)^2 = a^2 - 2ab + b^2 contains the cross term -2ab.",
        {
            "source": doc_id,
            "Chapter": "Chapter 1: Quadratic Identities",
            "section": "Binomial Expansion",
            "start_page": 12,
            "seq_id": 0,
            "main_entities": ["Binomial Identity", "Rational Simplification"],
        },
        "sec_ch1",
    )
    vec.upsert_section(
        "Gradient descent on L-smooth convex functions converges when step size eta satisfies 0 < eta < 2/L. "
        "Each iteration updates theta_{t+1} = theta_t - eta * grad(f(theta_t)).",
        {
            "source": doc_id,
            "Chapter": "Chapter 2: Gradient Descent",
            "section": "Convergence Bound",
            "start_page": 42,
            "seq_id": 1,
            "main_entities": ["Learning Rate Bound", "Convexity"],
        },
        "sec_ch2",
    )
    mgr.save_knowledge_graph(
        nodes=[
            {"canonical_name": "Binomial Identity", "display_label": "Hằng đẳng thức", "type": "concept", "is_main": True},
            {"canonical_name": "Rational Simplification", "display_label": "Rút gọn phân thức", "type": "concept", "is_main": True},
            {"canonical_name": "Learning Rate Bound", "display_label": "Chặn tốc độ học", "type": "concept", "is_main": True},
            {"canonical_name": "Convexity", "display_label": "Tính lồi", "type": "concept", "is_main": True},
        ],
        edges=[{"source": "Binomial Identity", "target": "Learning Rate Bound", "relation": "PREREQUISITE_OF"}],
        file_name=doc_id,
        chapter_name="Chapter 1: Quadratic Identities",
        section_title="Binomial Expansion",
        main_entities=["Binomial Identity"],
    )


# ------------------------------------------------------------------------------
# 1. R4 Bilingual EN | VI & DisciplineProfiler
# ------------------------------------------------------------------------------


def test_r4_all_9_disciplines_bilingual_suggestions_and_profiler_reasons(tmp_path):
    profiler = DisciplineProfiler()
    assert NO_PROJECT_REASON_CODES == ("reference_document", "reference_toc", "short_document")

    # Test all 3 classify_reference_or_short_doc reasons in EN & VI + 2-tuple legacy wrapper
    ref_flag, ref_code, ref_en = profiler.classify_reference_or_short_doc(
        "Quick cheat sheet of formulas",
        {"Summary": ["Formulas"]},
        title="Cheat Sheet",
        language="en",
    )
    assert ref_flag is True
    assert ref_code == "reference_document"
    assert "cheat-sheet" in ref_en.lower()
    legacy_flag, legacy_vi = profiler.is_reference_or_short_doc(
        "Quick cheat sheet of formulas",
        {"Summary": ["Formulas"]},
        title="Cheat Sheet",
    )
    assert (legacy_flag, legacy_vi) == (True, localize_no_project_reason("reference_document", "vi"))

    toc_flag, toc_code, toc_en = profiler.classify_reference_or_short_doc(
        "word " * 600,
        {"Glossary": ["Appendix Terms"], "Appendix A": ["Reference Guide"], "Normal": ["Sec"]},
        title="Course Manual",
        language="en",
    )
    assert toc_flag is True
    assert toc_code == "reference_toc"
    assert "appendices" in toc_en.lower()

    short_flag, short_code, short_en = profiler.classify_reference_or_short_doc(
        "Brief notes on matrices.",
        {"Ch1": ["S1"]},
        title="Brief Note",
        total_words=100,
        total_pages=2,
        language="en",
    )
    assert short_flag is True
    assert short_code == "short_document"
    assert "450 words" in short_en.lower()
    assert infer_no_project_reason_code(localize_no_project_reason("short_document", "vi")) == "short_document"

    # Test all 9 disciplines × 3 suggestions in EN & VI
    app, mgr, _ = _make_course_app(tmp_path)
    cid = "c_bilingual_all9"
    mgr.create_course("Core Foundations", course_id=cid)
    mgr.save_course_syllabus(
        cid,
        {
            "course_id": cid,
            "table_of_contents": {"Chapter 1: Foundations": ["Core Theory"]},
            "units": [{"unit_id": "u1", "chapter": "Chapter 1: Foundations", "title": "Core Theory", "source_slices": []}],
        },
    )
    vi_char_re = re.compile(r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]", re.IGNORECASE)

    for cat in DISCIPLINE_CATEGORIES:
        app.set_course_discipline(course_id=cid, category=cat, user_id="u_en", language="en")
        en_resp = app.generate_project_suggestions(cid, user_id="u_en", refresh=True, language="en")
        assert len(en_resp["suggestions"]) == 3
        for sug in en_resp["suggestions"]:
            assert not vi_char_re.search(sug["title"]), f"Vietnamese leaked into EN title for {cat}: {sug['title']}"
            assert not vi_char_re.search(sug["summary"]), f"Vietnamese leaked into EN summary for {cat}: {sug['summary']}"
            assert not vi_char_re.search(sug["project_type"])
            assert len(sug["deliverables"]) == 3
            assert all(not vi_char_re.search(d) for d in sug["deliverables"])

        vi_resp = app.generate_project_suggestions(cid, user_id="u_en", refresh=False, language="vi")
        assert [s["suggestion_id"] for s in vi_resp["suggestions"]] == [s["suggestion_id"] for s in en_resp["suggestions"]]
        for sug_vi, sug_en in zip(vi_resp["suggestions"], en_resp["suggestions"]):
            assert sug_vi["title"] != sug_en["title"]
            assert sug_vi["summary"] != sug_en["summary"]


def test_r4_instant_relocalization_preserves_user_authored_content(tmp_path):
    app, mgr, vec = _make_course_app(tmp_path)
    _seed_stem_course(mgr, vec, cid="c_reloc")

    # 1. Suggested project switches VI <-> EN cleanly while preserving draft, citations, blocks, revisions
    sugs_vi = app.generate_project_suggestions("c_reloc", user_id="u1", language="vi")["suggestions"]
    sel_vi = app.select_course_project(
        "c_reloc",
        user_id="u1",
        selection_mode="suggested",
        suggestion_id=sugs_vi[0]["suggestion_id"],
        language="vi",
    )
    ws_vi = sel_vi["workspace"]
    assert ws_vi["language"] == "vi"
    assert ws_vi["source_suggestion_id"] == sugs_vi[0]["suggestion_id"]
    assert ws_vi["custom_title_authored"] is False
    assert ws_vi["milestones"][0]["title"].startswith("Cột mốc 1:")

    ms0_id = ws_vi["milestones"][0]["milestone_id"]
    deliv0_id = ws_vi["milestones"][0]["deliverables"][0]["deliverable_id"]
    app.save_project_deliverable_draft(
        "u1",
        "c_reloc",
        ms0_id,
        deliv0_id,
        draft_content="My user-authored draft $(x^2 - 1)/(x - 1) = x + 1$",
        citations=[{"source_file": "doc_stem.md", "section_name": "Binomial Expansion", "page_number": 12, "quote": "x^2 - 1 = (x - 1)(x + 1)"}],
        language="vi",
    )
    app.pin_project_building_block(
        "u1",
        "c_reloc",
        {"kind": "formula", "title": "User Block", "latex": "a^2 - b^2 = (a-b)(a+b)", "source_surface": "scratchpad"},
        language="vi",
    )

    # Toggle to EN
    state_en = app.get_course_project_state("c_reloc", user_id="u1", language="en")
    ws_en = state_en["workspace"]
    assert ws_en["language"] == "en"
    assert ws_en["title"] != ws_vi["title"]
    assert ws_en["summary"] != ws_vi["summary"]
    assert ws_en["milestones"][0]["title"].startswith("Milestone 1:")
    assert ws_en["milestones"][0]["deliverables"][0]["title"].startswith("Milestone Deliverable:")
    # User-authored draft, citations, and building blocks untouched!
    assert ws_en["milestones"][0]["deliverables"][0]["draft_content"] == "My user-authored draft $(x^2 - 1)/(x - 1) = x + 1$"
    assert len(ws_en["milestones"][0]["deliverables"][0]["citations"]) == 1
    assert ws_en["building_blocks"][0]["title"] == "User Block"

    # 2. Custom project preserves custom_title & custom_summary across EN <-> VI
    custom_state = app.select_course_project(
        "c_reloc",
        user_id="u_custom",
        selection_mode="custom",
        custom_title="My Custom Vietnamese-Resistant Title",
        custom_summary="Custom summary written by learner.",
        language="vi",
    )
    assert custom_state["workspace"]["custom_title_authored"] is True
    assert custom_state["workspace"]["custom_summary_authored"] is True

    switched_en = app.get_course_project_state("c_reloc", user_id="u_custom", language="en")
    assert switched_en["workspace"]["title"] == "My Custom Vietnamese-Resistant Title"
    assert switched_en["workspace"]["summary"] == "Custom summary written by learner."
    assert switched_en["workspace"]["milestones"][0]["title"].startswith("Milestone 1:")

    # Legacy custom workspace (custom_title_authored=False, source_suggestion_id=None) also never overwritten!
    raw_legacy = mgr.get_course_project_state("c_reloc", user_id="u_custom")
    raw_legacy["workspace"]["custom_title_authored"] = False
    raw_legacy["workspace"]["custom_summary_authored"] = False
    mgr.save_course_project_state("c_reloc", raw_legacy, user_id="u_custom")
    legacy_en = app.get_course_project_state("c_reloc", user_id="u_custom", language="en")
    assert legacy_en["workspace"]["title"] == "My Custom Vietnamese-Resistant Title"
    assert legacy_en["workspace"]["summary"] == "Custom summary written by learner."


# ------------------------------------------------------------------------------
# 2. Flexible Unlock, template_kind, Building Blocks Tray
# ------------------------------------------------------------------------------


def test_flexible_unlock_template_kind_and_building_blocks_tray(tmp_path):
    app, mgr, vec = _make_course_app(tmp_path)
    _seed_stem_course(mgr, vec, cid="c_flex")

    ps = app.select_course_project(
        "c_flex",
        user_id="u_flex",
        selection_mode="custom",
        custom_title="Flexible Milestone Test",
        language="en",
    )
    ms_list = ps["workspace"]["milestones"]
    assert [m["status"] for m in ms_list] == ["available", "locked"]
    assert all(m["template_kind"] == "stem_symbolic" for m in ms_list)

    # Draft directly on the "locked" 2nd milestone -> promotes to "in_progress"
    ms1 = ms_list[1]
    d1_id = ms1["deliverables"][0]["deliverable_id"]
    saved_ws = app.save_project_deliverable_draft(
        "u_flex",
        "c_flex",
        ms1["milestone_id"],
        d1_id,
        draft_content="Gradient descent converges when step size eta satisfies 0 < eta < 2/L for L-smooth convex functions.",
        citations=[{"source_file": "doc_stem.md", "section_name": "Convergence Bound", "page_number": 42, "quote": "0 < eta < 2/L"}],
        language="en",
    )["workspace"]
    assert saved_ws["milestones"][1]["status"] == "in_progress"

    # Pin and unpin building blocks
    pinned = app.pin_project_building_block(
        "u_flex",
        "c_flex",
        {
            "milestone_id": ms1["milestone_id"],
            "kind": "formula",
            "title": "GD Step Bound",
            "latex": r"0 < \eta < \frac{2}{L}",
            "content": "Stability bound for convex L-smooth optimization.",
            "source_surface": "reader",
            "section_ref": "Convergence Bound",
            "page_number": 42,
        },
        language="en",
    )["workspace"]
    assert len(pinned["building_blocks"]) == 1
    blk_id = pinned["building_blocks"][0]["block_id"]

    # Duplicate pin does not duplicate
    pinned_dup = app.pin_project_building_block(
        "u_flex",
        "c_flex",
        {
            "kind": "formula",
            "title": "GD Step Bound",
            "latex": r"0 < \eta < \frac{2}{L}",
            "content": "Stability bound for convex L-smooth optimization.",
            "source_surface": "reader",
        },
        language="en",
    )["workspace"]
    assert len(pinned_dup["building_blocks"]) == 1

    with pytest.raises(ValidationError):
        app.pin_project_building_block(
            "u_flex",
            "c_flex",
            {"kind": "invalid_kind", "title": "Bad", "source_surface": "project"},
            language="en",
        )

    unpinned = app.unpin_project_building_block("u_flex", "c_flex", blk_id, language="en")["workspace"]
    assert unpinned["building_blocks"] == []

    # Switching discipline updates template_kind (argument_case for Law, balanced for General)
    law_res = app.set_course_discipline(course_id="c_flex", category="humanities_law", user_id="u_flex", language="en")
    assert all(m["template_kind"] == "argument_case" for m in law_res["project_state"]["workspace"]["milestones"])
    gen_res = app.set_course_discipline(course_id="c_flex", category="general", user_id="u_flex", language="en")
    assert all(m["template_kind"] == "balanced" for m in gen_res["project_state"]["workspace"]["milestones"])


# ------------------------------------------------------------------------------
# 3. SemanticDAG + FSRS Concept Readiness (JSON Snapshot & Neo4j Cypher)
# ------------------------------------------------------------------------------


def test_semantic_dag_concept_readiness_json_and_mocked_neo4j_cypher(tmp_path):
    mgr = _make_offline_neo4j(tmp_path)
    now_ms = 1_750_000_000_000

    mgr.save_knowledge_graph(
        nodes=[
            {"canonical_name": "C_Learned", "display_label": "Đã thuộc", "type": "concept", "is_main": True},
            {"canonical_name": "C_Due", "display_label": "Cần ôn", "type": "concept", "is_main": True},
            {"canonical_name": "C_Misc", "display_label": "Hiểu nhầm", "type": "concept", "is_main": True},
            {"canonical_name": "C_Unlearned", "display_label": "Chưa học", "type": "concept", "is_main": True},
        ],
        edges=[],
        file_name="f.md",
        chapter_name="Ch1",
        section_title="S1",
        main_entities=["C_Learned"],
    )
    mgr.record_fsrs_review("u_cr", "C_Learned", rating=4, now_ms=now_ms)
    mgr.record_fsrs_review("u_cr", "C_Due", rating=2, now_ms=now_ms - 20 * DAY_MS)
    mgr.mark_concept_misconception("C_Misc", "Confused sign", user_id="u_cr", evidence_quote="x = -y", source="project")

    assert set(mgr.get_user_learned_concepts("u_cr")) == {"C_Learned", "C_Due"}
    badges = mgr.get_concept_readiness(
        "u_cr",
        ["C_Learned", "C_Due", "C_Misc", "C_Unlearned", "C_Learned"],
        now_ms=now_ms,
    )
    assert len(badges) == 4
    by_id = {b["concept_id"]: b for b in badges}
    assert by_id["C_Learned"]["status"] == "learned"
    assert by_id["C_Learned"]["label"] == "Đã thuộc"
    assert by_id["C_Due"]["status"] == "due"
    assert by_id["C_Misc"]["status"] == "has_misconception"
    assert by_id["C_Misc"]["misconception_detail"] == "Confused sign"
    assert by_id["C_Unlearned"]["status"] == "unlearned"

    # Mocked Neo4j Cypher mode (online driver)
    online_mgr = _make_offline_neo4j(tmp_path / "online")
    mock_session = MagicMock()

    def _fake_run(query, **params):
        if "HAS_LEARNED]->(c" in query and "collect(DISTINCT c.id)" in query:
            res = MagicMock()
            res.single.return_value = {"ids": ["Neo_Learned"]}
            return res
        if "UNWIND $concept_ids AS cid" in query:
            return [
                {
                    "concept_id": "Neo_Learned",
                    "canonical_name": "Neo_Learned",
                    "display_label": "Neo Learned Label",
                    "aliases": [],
                    "is_learned": True,
                    "h_fsrs": json.dumps({"stability": 20.0, "last_review_ms": now_ms, "next_review_ms": now_ms + 10 * DAY_MS}),
                    "has_misc": False,
                    "misc_detail": "",
                    "m_fsrs": None,
                },
                {
                    "concept_id": "Neo_Misc",
                    "canonical_name": "Neo_Misc",
                    "display_label": "",
                    "aliases": ["Lỗ hổng Neo"],
                    "is_learned": False,
                    "h_fsrs": None,
                    "has_misc": True,
                    "misc_detail": "Sign reversal",
                    "m_fsrs": None,
                },
                {
                    "concept_id": "Neo_Due",
                    "canonical_name": "Neo_Due",
                    "display_label": "Neo Due",
                    "aliases": [],
                    "is_learned": True,
                    "h_fsrs": json.dumps({"stability": 1.0, "last_review_ms": now_ms - 10 * DAY_MS, "next_review_ms": now_ms - DAY_MS}),
                    "has_misc": False,
                    "misc_detail": "",
                    "m_fsrs": None,
                },
                {
                    "concept_id": "Neo_New",
                    "canonical_name": "Neo_New",
                    "display_label": "Neo New",
                    "aliases": [],
                    "is_learned": False,
                    "h_fsrs": None,
                    "has_misc": False,
                    "misc_detail": "",
                    "m_fsrs": None,
                },
            ]
        if "MATCH (ps:CourseProjectState" in query:
            res = MagicMock()
            res.single.return_value = {
                "state_json": json.dumps({
                    "course_id": "c_neo",
                    "enabled": True,
                    "workspace": {
                        "project_id": "p_neo",
                        "title": "Neo Project",
                        "language": "en",
                        "building_blocks": [{"block_id": "b1", "kind": "formula", "title": "F", "source_surface": "project"}],
                        "milestones": [{"milestone_id": "m1", "title": "M1", "revisions": [{"revision_id": "r1", "version": 1, "deliverable_id": "d1"}]}],
                    },
                })
            }
            return res
        if "MATCH (c:Course {id: $cid}) RETURN c.course_json" in query:
            res = MagicMock()
            res.single.return_value = {"course_json": json.dumps({"course_id": "c_neo", "title": "Neo Course", "documents": []})}
            return res
        res = MagicMock()
        res.single.return_value = None
        return res

    mock_session.run.side_effect = _fake_run
    mock_driver = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = mock_session
    mock_driver.session.return_value.__exit__.return_value = False
    online_mgr.driver = mock_driver
    online_mgr.is_connected = True

    assert online_mgr.get_user_learned_concepts("u_neo") == ["Neo_Learned"]
    neo_badges = online_mgr.get_concept_readiness("u_neo", ["Neo_Learned", "Neo_Misc", "Neo_Due", "Neo_New"], now_ms=now_ms)
    neo_map = {b["concept_id"]: b for b in neo_badges}
    assert neo_map["Neo_Learned"]["status"] == "learned"
    assert neo_map["Neo_Misc"]["status"] == "has_misconception"
    assert neo_map["Neo_Misc"]["label"] == "Lỗ hổng Neo"
    assert neo_map["Neo_Due"]["status"] == "due"
    assert neo_map["Neo_New"]["status"] == "unlearned"

    # Pulls full nested Stage 3 project_state in Neo4j Cypher mode after restart
    pulled_ps = online_mgr.get_course_project_state("c_neo", user_id="u_neo")
    assert pulled_ps is not None
    assert pulled_ps["workspace"]["building_blocks"][0]["block_id"] == "b1"
    assert pulled_ps["workspace"]["milestones"][0]["revisions"][0]["revision_id"] == "r1"


# ------------------------------------------------------------------------------
# 4. 2-Stage Grounded Critique, SymPy, EvidenceGuard, ZPD Ladder, FSRS & Anti-Ghostwriting
# ------------------------------------------------------------------------------


def test_grounded_critique_sympy_zpd_ladder_revisions_fsrs_and_misconception(tmp_path):
    app, mgr, vec = _make_course_app(tmp_path)
    _seed_stem_course(mgr, vec, cid="c_crit")

    # Seed prerequisite stability before milestone pass
    mgr.record_fsrs_review("u_s3", "Binomial Identity", rating=3)
    ps = app.select_course_project(
        "c_crit",
        user_id="u_s3",
        selection_mode="suggested",
        language="en",
    )
    ws = ps["workspace"]
    pid = ws["project_id"]
    ms0 = ws["milestones"][0]
    ms1 = ws["milestones"][1]
    d0_id = ms0["deliverables"][0]["deliverable_id"]
    d1_id = ms1["deliverables"][0]["deliverable_id"]

    # Attempt 1: Wrong algebraic identity (a - b)^2 = a^2 + b^2 -> SymPy catches error & persists :HAS_MISCONCEPTION
    res1 = app.submit_project_deliverable(
        "u_s3",
        "c_crit",
        pid,
        ms0["milestone_id"],
        {
            "deliverable_id": d0_id,
            "title": ms0["deliverables"][0]["title"],
            "draft_content": "By binomial expansion we claim $(a - b)^2 = a^2 + b^2$ for all real numbers.",
            "is_verified": True,  # Anti-Ghostwriting attempt must be ignored!
        },
        language="en",
    )
    rev1 = res1["revision"]
    assert rev1["version"] == 1
    assert rev1["passed"] is False
    assert rev1["hint_level"] == 1
    assert rev1["anti_spoiler_filtered"] is True
    assert rev1["socratic_hint"].endswith("?")
    assert any(c["sympy_verified"] is False for c in rev1["criteria_results"])
    assert res1["milestone"]["deliverables"][0]["is_verified"] is False
    assert res1["milestone"]["status"] == "submitted"
    assert rev1["misconception_concepts"]
    assert rev1["recommended_chapter"] == "Chapter 1: Quadratic Identities"
    assert rev1["recommended_section"] == "Binomial Expansion"
    # Concept badge immediately reflects has_misconception
    assert any(b["status"] == "has_misconception" for b in res1["milestone"]["concept_badges"])

    # Attempt 2: Weak incomplete prose -> escalates to hint_level=2, v1 remains immutable
    res2 = app.submit_project_deliverable(
        "u_s3",
        "c_crit",
        pid,
        ms0["milestone_id"],
        {
            "deliverable_id": d0_id,
            "title": ms0["deliverables"][0]["title"],
            "draft_content": "short",
        },
        language="en",
    )
    assert res2["revision"]["version"] == 2
    assert res2["revision"]["hint_level"] == 2
    assert res2["revision"]["passed"] is False
    assert len(res2["milestone"]["revisions"]) == 2
    assert res2["milestone"]["revisions"][0]["version"] == 1
    assert res2["milestone"]["revisions"][0]["draft_snapshot"].startswith("By binomial expansion")

    # Attempt 3: Pure uncertainty -> hint_level=3, NO false misconception
    before_misc_count = len(mgr._misconceptions_store())
    res3 = app.submit_project_deliverable(
        "u_s3",
        "c_crit",
        pid,
        ms0["milestone_id"],
        {
            "deliverable_id": d0_id,
            "title": ms0["deliverables"][0]["title"],
            "draft_content": "I don't know",
        },
        language="en",
    )
    assert res3["revision"]["version"] == 3
    assert res3["revision"]["hint_level"] == 3
    assert res3["revision"]["passed"] is False
    assert len(mgr._misconceptions_store()) == before_misc_count

    # Attempt 4: Valid grounded STEM derivation with equivalent LaTeX + citation -> passes & boosts FSRS!
    res4 = app.submit_project_deliverable(
        "u_s3",
        "c_crit",
        pid,
        ms0["milestone_id"],
        {
            "deliverable_id": d0_id,
            "title": ms0["deliverables"][0]["title"],
            "draft_content": (
                "Using the Binomial Expansion difference of squares identity, "
                "$\\frac{x^2 - 1}{x - 1} = x + 1$ for $x \\neq 1$, and $(a - b)^2 = a^2 - 2ab + b^2$ "
                "retains the cross term $-2ab$ as required by Binomial Identity and Rational Simplification."
            ),
            "citations": [
                {
                    "source_file": "doc_stem.md",
                    "section_name": "Binomial Expansion",
                    "page_number": 12,
                    "quote": "x^2 - 1 = (x - 1)(x + 1)",
                }
            ],
        },
        language="en",
    )
    rev4 = res4["revision"]
    assert rev4["version"] == 4
    assert rev4["passed"] is True
    assert all(c["status"] == "met" and c["evidence_guard_passed"] is True for c in rev4["criteria_results"])
    assert any(c["sympy_verified"] is True for c in rev4["criteria_results"])
    assert res4["milestone"]["status"] == "completed"
    assert res4["milestone"]["deliverables"][0]["is_verified"] is True
    assert res4["workspace"]["completion_percent"] == 50.0
    # FSRS rating=4 cleared misconception and marked concepts learned with Easy stability!
    assert all(b["status"] == "learned" for b in res4["milestone"]["concept_badges"])
    card_rs = mgr._fsrs_store()[("u_s3", "Rational Simplification")]
    assert card_rs["last_rating"] == 4
    assert card_rs["stability"] >= 15.0

    # Editing verified draft resets is_verified=False and status="in_progress"
    edited_ws = app.save_project_deliverable_draft(
        "u_s3",
        "c_crit",
        ms0["milestone_id"],
        d0_id,
        draft_content="Edited draft waiting for re-review.",
        language="en",
    )["workspace"]
    assert edited_ws["milestones"][0]["status"] == "in_progress"
    assert edited_ws["milestones"][0]["deliverables"][0]["is_verified"] is False
    assert edited_ws["completion_percent"] == 0.0

    # Submit milestone 2 (unlocked flexibly!) and test Anti-Spoiler filter + Portfolio Export
    ms1_fail = app.submit_project_deliverable(
        "u_s3",
        "c_crit",
        pid,
        ms1["milestone_id"],
        {
            "deliverable_id": d1_id,
            "title": ms1["deliverables"][0]["title"],
            "draft_content": "",
            "is_verified": True,
        },
        language="en",
    )
    assert ms1_fail["revision"]["passed"] is False
    assert ms1_fail["milestone"]["deliverables"][0]["is_verified"] is False
    assert ms1_fail["milestone"]["status"] != "completed"


def test_evidence_guard_rejects_hallucinated_llm_quotes_and_anti_spoiler_strips_leaks(tmp_path):
    class _HallucinatingLLM:
        def __init__(self):
            self.chat_llm = self

        def invoke(self, _messages):
            return SimpleNamespace(
                content=json.dumps(
                    {
                        "criteria_verdicts": [
                            {
                                "criterion_index": 0,
                                "status": "met",
                                "student_evidence_quote": "Fabricated quote not in student draft at all",
                                "source_evidence_quote": "Fabricated quote not in textbook source",
                                "feedback": "Looks great!",
                            }
                        ]
                    }
                )
            )

    app, mgr, vec = _make_course_app(tmp_path, llm_service=_HallucinatingLLM())
    _seed_stem_course(mgr, vec, cid="c_halluc")
    ps = app.select_course_project("c_halluc", user_id="u_h", selection_mode="suggested", language="en")
    ws = ps["workspace"]
    ms0 = ws["milestones"][0]
    d0 = ms0["deliverables"][0]

    res = app.submit_project_deliverable(
        "u_h",
        "c_halluc",
        ws["project_id"],
        ms0["milestone_id"],
        {
            "deliverable_id": d0["deliverable_id"],
            "title": d0["title"],
            "draft_content": "Binomial expansion simplifies rational expressions cleanly.",
        },
        language="en",
    )
    rev = res["revision"]
    assert rev["passed"] is False
    assert rev["criteria_results"][0]["evidence_guard_passed"] is False
    assert rev["criteria_results"][0]["status"] != "met"

    # Verify Anti-Spoiler strips equations, code blocks, solution phrases, and >=6-word verbatim textbook quotes
    svc = app.project_studio_service
    chunks = [{"text": "The difference of squares factors nicely into conjugate binomials for rational cancellation."}]
    leaked_hint = (
        "The answer is x = 42. Also $$a^2 - b^2 = (a-b)(a+b)$$ "
        "```python\nprint(42)\n``` "
        "Notice: The difference of squares factors nicely into conjugate binomials."
    )
    cleaned = svc._apply_anti_spoiler_filter(leaked_hint, chunks, lang="en", recommended_section="Binomial Expansion")
    assert "x = 42" not in cleaned
    assert "print(42)" not in cleaned
    assert "a^2 - b^2" not in cleaned
    assert "The difference of squares factors nicely" not in cleaned
    assert cleaned.endswith("?")

    # Verify core.evidence_guard accepts source_kind="project" with min_len=3
    short_ev = evaluate_misconception_evidence(
        misconception="Wrong symbol",
        evidence_quote="xy",
        source_kind="project",
        candidate_sources=["xyz"],
    )
    assert short_ev["verified"] is False
    valid_ev = evaluate_misconception_evidence(
        misconception="Wrong identity",
        evidence_quote="(a-b)^2 = a^2 + b^2",
        source_kind="project",
        candidate_sources=["We assert $(a - b)^2 = a^2 + b^2$ here."],
    )
    assert valid_ev["verified"] is True


def test_capstone_portfolio_markdown_export_en_and_vi(tmp_path):
    app, mgr, vec = _make_course_app(tmp_path)
    _seed_stem_course(mgr, vec, cid="c_export")
    ps = app.select_course_project("c_export", user_id="u_exp", selection_mode="suggested", language="en")
    ws = ps["workspace"]
    ms0 = ws["milestones"][0]
    d0 = ms0["deliverables"][0]

    app.pin_project_building_block(
        "u_exp",
        "c_export",
        {
            "milestone_id": ms0["milestone_id"],
            "kind": "formula",
            "title": "Difference of Squares",
            "latex": r"x^2 - 1 = (x - 1)(x + 1)",
            "content": "Core algebraic factorization.",
            "source_surface": "scratchpad",
            "section_ref": "Binomial Expansion",
            "page_number": 12,
        },
        language="en",
    )
    app.submit_project_deliverable(
        "u_exp",
        "c_export",
        ws["project_id"],
        ms0["milestone_id"],
        {
            "deliverable_id": d0["deliverable_id"],
            "title": d0["title"],
            "draft_content": (
                "Factoring $x^2 - 1 = (x - 1)(x + 1)$ yields $\\frac{x^2 - 1}{x - 1} = x + 1$ "
                "and $(a - b)^2 = a^2 - 2ab + b^2$ via Binomial Expansion."
            ),
            "citations": [
                {
                    "source_file": "doc_stem.md",
                    "section_name": "Binomial Expansion",
                    "page_number": 12,
                    "quote": "x^2 - 1 = (x - 1)(x + 1)",
                }
            ],
        },
        language="en",
    )

    exp_en = app.export_project_portfolio_markdown("u_exp", "c_export", language="en")
    assert exp_en["filename"].endswith("_portfolio.md")
    assert exp_en["generated_at_ms"] > 0
    assert "## Unlocked Building Blocks" in exp_en["markdown"]
    assert "x^2 - 1 = (x - 1)(x + 1)" in exp_en["markdown"]
    assert "p.12" in exp_en["markdown"]
    assert "Verified" in exp_en["markdown"]

    exp_vi = app.export_project_portfolio_markdown("u_exp", "c_export", language="vi")
    assert "## Khay Nguyên liệu đã mở khóa" in exp_vi["markdown"]
    assert "Đã nghiệm thu" in exp_vi["markdown"]
    assert "x^2 - 1 = (x - 1)(x + 1)" in exp_vi["markdown"]


def test_stage3_4arg_protocol_minimal_doubles_and_facade_language_propagation(tmp_path):
    app, mgr, vec = _make_course_app(tmp_path)

    # 1. Ingest short reference doc with explicit language="en" -> CourseModeState gets EN reason + code
    req, meta = app.prepare_ingest_request(
        raw_name="quick_glossary.md",
        content="# Terms\n## Glossary\nShort glossary of legal terms.",
        user_id="u_en_ing",
        course_title="Legal Glossary",
        depth_choice="deep",
        language="en",
    )
    assert meta["language"] == "en"
    app.ingest_fast_start(req, language="en")
    deadline = time.time() + 5.0
    while time.time() < deadline:
        if app.get_ingestion_status(req.file_name).get("status") == "completed":
            break
        time.sleep(0.03)

    mode_en = app.get_course_mode_state(meta["course_id"], user_id="u_en_ing", language="en")
    assert mode_en["recommend_no_project"] is True
    assert mode_en["recommend_no_project_reason_code"] == "reference_document"
    assert "cheat-sheet" in mode_en["recommend_no_project_reason"].lower()

    # Instant switch to VI localizes recommend_no_project_reason cleanly
    overview_vi = app.get_course_mode_overview(meta["course_id"], user_id="u_en_ing", language="vi")
    assert "bảng tra cứu" in overview_vi["mode_state"]["recommend_no_project_reason"].lower()

    # 2. Facade workspace/sync + list_courses + get_course_details + get_course_syllabus_view with language
    courses_en = app.list_courses(user_id="u_en_ing", language="en")
    assert any(c["course_id"] == meta["course_id"] for c in courses_en)
    details_en = app.get_course_details(meta["course_id"], user_id="u_en_ing", language="en")
    assert details_en is not None
    assert "cheat-sheet" in details_en["mode_state"]["recommend_no_project_reason"].lower()
    syl_en = app.get_course_syllabus_view(meta["course_id"], user_id="u_en_ing", language="en")
    assert syl_en is not None

    synced_ws = app.sync_project_studio_workspace(
        "u_en_ing",
        meta["course_id"],
        chapters=["Chapter 1: Contract Doctrine"],
        language="en",
    )
    assert synced_ws["workspace"]["language"] == "en"
    fetched_ws = app.get_project_studio_workspace("u_en_ing", meta["course_id"], language="en")
    assert fetched_ws["workspace"]["project_id"] == synced_ws["workspace"]["project_id"]

    # 3. 4-arg IProjectStudioService.submit_deliverable + minimal graph double (no get_concept_readiness) + vector_store=None
    class _MinimalGraphDouble:
        def __init__(self):
            self._courses = {
                "c_min": {
                    "course_id": "c_min",
                    "title": "Constitutional Law",
                    "documents": [],
                    "mode_state": {"discipline_override": "humanities_law"},
                }
            }
            self._learned = {"u_min": {"Separation of Powers"}}
            self._misc = {}

        def get_course(self, cid):
            return self._courses.get(cid)

        def list_courses(self):
            return list(self._courses.values())

        def get_course_mode_state(self, cid):
            return self._courses[cid]["mode_state"]

        def get_course_project_state(self, cid, user_id="guest_01"):
            return self._courses[cid].get("ps", {}).get(user_id)

        def save_course_project_state(self, cid, ps, user_id="guest_01"):
            self._courses[cid].setdefault("ps", {})[user_id] = ps
            return ps

        def get_course_syllabus(self, cid):
            return {
                "course_id": cid,
                "table_of_contents": {"Chapter 1: Constitutional Law": ["Judicial Review"]},
                "units": [
                    {
                        "unit_id": "u1",
                        "chapter": "Chapter 1: Constitutional Law",
                        "title": "Judicial Review",
                        "macro_context": "Judicial review establishes constitutional supremacy and checks legislative overreach.",
                        "source_slices": [{"doc_id": "d1", "section": "Judicial Review", "main_entities": ["Separation of Powers", "Judicial Review"]}],
                    }
                ],
            }

        def _learned_store(self):
            return self._learned

        def _misconceptions_store(self):
            return self._misc

        def mark_concept_as_learned(self, concept_id, user_id="guest_01"):
            self._learned.setdefault(user_id, set()).add(concept_id)

    min_graph = _MinimalGraphDouble()
    min_svc = ProjectStudioService(graph_store=min_graph, vector_store=None)
    min_ps = min_svc.select_project("u_min", "c_min", selection_mode="suggested", language="en")
    min_ws = min_ps.workspace
    assert min_ws is not None
    min_ms = min_ws.milestones[0]
    assert min_ms.template_kind == "argument_case"
    assert {b.concept_id: b.status for b in min_ms.concept_badges} == {
        "Separation of Powers": "learned",
        "Judicial Review": "unlearned",
    }

    # Call 4-positional-arg submit_deliverable without course_id or vector_store
    min_deliv = min_ms.deliverables[0].model_copy(
        update={
            "draft_content": (
                "Judicial review establishes constitutional supremacy and checks legislative overreach "
                "by enforcing Separation of Powers across branches of government."
            ),
            "citations": [
                DeliverableCitation(
                    citation_id="cit_law_1",
                    source_file="course::c_min",
                    section_name="Judicial Review",
                    quote="Judicial review establishes constitutional supremacy",
                )
            ],
        }
    )
    updated_min_ms = min_svc.submit_deliverable("u_min", min_ws.project_id, min_ms.milestone_id, min_deliv)
    assert updated_min_ms.status == "completed"
    assert updated_min_ms.deliverables[0].is_verified is True
    assert all(b.status == "learned" for b in updated_min_ms.concept_badges)


# ------------------------------------------------------------------------------
# 5. Iteration 2 Regression Hardening (Math Scanner, Derivatives, Anti-Spoiler,
#    Citation Separation, Multi-Deliverable FSRS, Sync & Rubric Anti-Ghostwriting)
# ------------------------------------------------------------------------------


def test_r2_sympy_gating_prose_equations_and_gibberish_citation_separation(tmp_path):
    app, mgr, vec = _make_course_app(tmp_path)
    _seed_stem_course(mgr, vec, cid="c_r2_math")

    # 1. Plain prose '=' on argument_case must NOT trigger SymPy and must NOT pass
    app.set_course_discipline(course_id="c_r2_math", category="humanities_law", user_id="u_r2_law", language="en")
    law_ws = app.select_course_project("c_r2_math", user_id="u_r2_law", selection_mode="suggested", language="en")["workspace"]
    law_ms0 = law_ws["milestones"][0]
    law_d0 = law_ms0["deliverables"][0]
    law_res = app.submit_project_deliverable(
        "u_r2_law",
        "c_r2_math",
        law_ws["project_id"],
        law_ms0["milestone_id"],
        {
            "deliverable_id": law_d0["deliverable_id"],
            "title": law_d0["title"],
            "draft_content": "Completely unrelated topic = something",
        },
        language="en",
    )
    assert law_res["revision"]["passed"] is False
    assert all(c["sympy_verified"] is None for c in law_res["revision"]["criteria_results"])

    # 2. Unmatched word assignments on stem_symbolic must NOT trigger sympy_verified=True
    app.set_course_discipline(course_id="c_r2_math", category="stem_theoretical", user_id="u_r2_stem", language="en")
    stem_ws = app.select_course_project("c_r2_math", user_id="u_r2_stem", selection_mode="suggested", language="en")["workspace"]
    stem_ms0 = stem_ws["milestones"][0]
    stem_d0 = stem_ms0["deliverables"][0]
    for bad_text in (
        "Totally off-topic assignment: banana = orange",
        "Random prose equality foo = bar with extra filler words here",
        "Delimited nonsense $banana = orange$ with irrelevant filler words",
    ):
        bad_res = app.submit_project_deliverable(
            "u_r2_stem",
            "c_r2_math",
            stem_ws["project_id"],
            stem_ms0["milestone_id"],
            {
                "deliverable_id": stem_d0["deliverable_id"],
                "title": stem_d0["title"],
                "draft_content": bad_text,
            },
            language="en",
        )
        assert bad_res["revision"]["passed"] is False
        assert all(c["sympy_verified"] is None for c in bad_res["revision"]["criteria_results"])

    # 3. Gibberish draft_content + textbook DeliverableCitation.quote must NEVER pass
    #    (neither deterministically nor with a lenient LLM returning status='met')
    gib_res = app.submit_project_deliverable(
        "u_r2_stem",
        "c_r2_math",
        stem_ws["project_id"],
        stem_ms0["milestone_id"],
        {
            "deliverable_id": stem_d0["deliverable_id"],
            "title": stem_d0["title"],
            "draft_content": "asdf qwer zxcv 1234567890 gibberish blah",
            "citations": [
                {
                    "source_file": "doc_stem.md",
                    "section_name": "Binomial Expansion",
                    "page_number": 12,
                    "quote": "x^2 - 1 = (x - 1)(x + 1)",
                }
            ],
        },
        language="en",
    )
    assert gib_res["revision"]["passed"] is False
    for cr in gib_res["revision"]["criteria_results"]:
        assert cr["status"] != "met"
        assert cr["student_evidence_quote"] != "x^2 - 1 = (x - 1)(x + 1)"

    class _LenientLLM:
        def __init__(self):
            self.chat_llm = self

        def invoke(self, _messages):
            return SimpleNamespace(
                content=json.dumps(
                    {
                        "criteria_verdicts": [
                            {
                                "criterion_index": 0,
                                "status": "met",
                                "student_evidence_quote": "asdf qwer zxcv 1234567890 gibberish blah",
                                "source_evidence_quote": "x^2 - 1 = (x - 1)(x + 1)",
                                "feedback": "Approved",
                            },
                            {
                                "criterion_index": 1,
                                "status": "met",
                                "student_evidence_quote": "x^2 - 1 = (x - 1)(x + 1)",
                                "source_evidence_quote": "x^2 - 1 = (x - 1)(x + 1)",
                                "feedback": "Approved",
                            },
                        ]
                    }
                )
            )

    lenient_app, lenient_mgr, lenient_vec = _make_course_app(tmp_path / "lenient", llm_service=_LenientLLM())
    _seed_stem_course(lenient_mgr, lenient_vec, cid="c_lenient")
    l_ws = lenient_app.select_course_project("c_lenient", user_id="u_l", selection_mode="suggested", language="en")["workspace"]
    l_ms0 = l_ws["milestones"][0]
    l_res = lenient_app.submit_project_deliverable(
        "u_l",
        "c_lenient",
        l_ws["project_id"],
        l_ms0["milestone_id"],
        {
            "deliverable_id": l_ms0["deliverables"][0]["deliverable_id"],
            "title": l_ms0["deliverables"][0]["title"],
            "draft_content": "asdf qwer zxcv 1234567890 gibberish blah",
            "citations": [
                {
                    "source_file": "doc_stem.md",
                    "section_name": "Binomial Expansion",
                    "page_number": 12,
                    "quote": "x^2 - 1 = (x - 1)(x + 1)",
                }
            ],
        },
        language="en",
    )
    assert l_res["revision"]["passed"] is False
    assert all(c["status"] != "met" for c in l_res["revision"]["criteria_results"])


def test_r2_inline_prose_equations_derivatives_eigenvalues_and_anti_spoiler(tmp_path):
    app, mgr, vec = _make_course_app(tmp_path)
    _seed_stem_course(mgr, vec, cid="c_r2_deriv")
    # Seed a calculus + linear algebra section for derivative & eigenvalue checks
    vec.upsert_section(
        "Power rule: d/dx(x^3) = 3*x^2 and partial derivative \\frac{\\partial}{\\partial x}(x^2 * y) = 2*x*y. "
        "An eigenvalue lambda of a square matrix A satisfies A v = lambda v. Solve det(A - lambda I) = 0.",
        {
            "source": "doc_stem.md",
            "Chapter": "Chapter 1: Quadratic Identities",
            "section": "Binomial Expansion",
            "start_page": 15,
            "seq_id": 2,
            "main_entities": ["Binomial Identity", "Rational Simplification"],
        },
        "sec_ch1_calc",
    )

    ws = app.select_course_project("c_r2_deriv", user_id="u_d", selection_mode="suggested", language="en")["workspace"]
    ms0 = ws["milestones"][0]
    d0 = ms0["deliverables"][0]

    # 1. Inline prose wrong algebraic equation WITHOUT $...$ -> sympy_verified=False + :HAS_MISCONCEPTION
    misc_before = len(mgr._misconceptions_store())
    r_inline_alg = app.submit_project_deliverable(
        "u_d",
        "c_r2_deriv",
        ws["project_id"],
        ms0["milestone_id"],
        {
            "deliverable_id": d0["deliverable_id"],
            "title": d0["title"],
            "draft_content": "Using Binomial Expansion, we expand (a - b)^2 = a^2 + b^2 as our main identity.",
        },
        language="en",
    )
    assert r_inline_alg["revision"]["passed"] is False
    assert any(c["sympy_verified"] is False for c in r_inline_alg["revision"]["criteria_results"])
    assert len(mgr._misconceptions_store()) > misc_before

    # 2. Inline prose wrong derivative WITHOUT $...$ -> sympy_verified=False
    r_inline_deriv = app.submit_project_deliverable(
        "u_d",
        "c_r2_deriv",
        ws["project_id"],
        ms0["milestone_id"],
        {
            "deliverable_id": d0["deliverable_id"],
            "title": d0["title"],
            "draft_content": "By the power rule in Binomial Expansion, d/dx(x^3) = 2*x^2 holds everywhere.",
        },
        language="en",
    )
    assert r_inline_deriv["revision"]["passed"] is False
    assert any(c["sympy_verified"] is False for c in r_inline_deriv["revision"]["criteria_results"])

    # 3. Valid derivative notations + eigenvalue equations -> sympy_verified=True, passed=True, clears misconception
    assert misc_before < len(mgr._misconceptions_store())
    r_valid = app.submit_project_deliverable(
        "u_d",
        "c_r2_deriv",
        ws["project_id"],
        ms0["milestone_id"],
        {
            "deliverable_id": d0["deliverable_id"],
            "title": d0["title"],
            "draft_content": (
                "Applying Binomial Identity and Rational Simplification: $d/dx(x^3) = 3*x^2$, "
                "$\\frac{d}{dx}(x^3) = 3*x^2$, $\\frac{d(x^3)}{dx} = 3*x^2$, "
                "and $\\frac{\\partial}{\\partial x}(x^2 * y) = 2*x*y$. "
                "Also $Av = \\lambda v$ and $\\det(A - \\lambda I) = 0$."
            ),
            "citations": [
                {
                    "source_file": "doc_stem.md",
                    "section_name": "Binomial Expansion",
                    "page_number": 15,
                    "quote": "d/dx(x^3) = 3*x^2",
                }
            ],
        },
        language="en",
    )
    assert r_valid["revision"]["passed"] is True
    assert all(c["sympy_verified"] is True for c in r_valid["revision"]["criteria_results"])
    assert r_valid["revision"]["misconception_concepts"] == []
    assert len(mgr._misconceptions_store()) == 0

    # 4. Anti-spoiler filter: spaced equations, 1-char RHS, and short non-equation hints
    svc = app.project_studio_service
    spaced_cleaned = svc._apply_anti_spoiler_filter(
        "Look at x^2 + 2x + 1 = (x+1)^2 and det(A - lambda I) = 0 frames?",
        [],
        lang="en",
    )
    assert "x^2" not in spaced_cleaned
    assert "2x" not in spaced_cleaned
    assert "(x+1)^2" not in spaced_cleaned
    assert "det(A - lambda I)" not in spaced_cleaned
    assert spaced_cleaned == "Look at [...] and [...] frames?"

    short_eq_cleaned = svc._apply_anti_spoiler_filter("Hint: a = b?", [], lang="en")
    assert "a = b" not in short_eq_cleaned
    assert short_eq_cleaned == "Hint: [...]?"

    non_eq = "Revisit Binomial Expansion and explain how cross terms affect convergence?"
    assert svc._apply_anti_spoiler_filter(non_eq, [], lang="en") == non_eq


def test_r2_multi_deliverable_fsrs_gate_sync_guards_rubric_override_and_export_polish(tmp_path):
    app, mgr, vec = _make_course_app(tmp_path)
    _seed_stem_course(mgr, vec, cid="c_r2_multi")
    ws = app.select_course_project("c_r2_multi", user_id="u_m", selection_mode="suggested", language="vi")["workspace"]
    ms0_id = ws["milestones"][0]["milestone_id"]

    # Add a second deliverable to ms0 in persisted state so ms0 has [d1, d2]
    raw_ps = mgr.get_course_project_state("c_r2_multi", user_id="u_m")
    ms0_raw = raw_ps["workspace"]["milestones"][0]
    d1_raw = dict(ms0_raw["deliverables"][0])
    d2_raw = dict(d1_raw)
    d2_raw["deliverable_id"] = "deliv_second"
    d2_raw["title"] = "Second Deliverable"
    ms0_raw["deliverables"] = [d1_raw, d2_raw]
    raw_ps["workspace"]["title"] = "Dự án Đạo hàm"
    raw_ps["workspace"]["custom_title_authored"] = True
    mgr.save_course_project_state("c_r2_multi", raw_ps, user_id="u_m")

    # 1. Pass d1 ONLY -> ms.status == "submitted", NO FSRS rating=4 boost yet!
    assert ("u_m", "Binomial Identity") not in mgr._fsrs_store()
    res_d1 = app.submit_project_deliverable(
        "u_m",
        "c_r2_multi",
        ws["project_id"],
        ms0_id,
        {
            "deliverable_id": d1_raw["deliverable_id"],
            "title": d1_raw["title"],
            "draft_content": (
                "Áp dụng Binomial Identity và Rational Simplification: "
                "$\\frac{x^2 - 1}{x - 1} = x + 1$ và $(a - b)^2 = a^2 - 2ab + b^2$."
            ),
            "citations": [
                {
                    "source_file": "doc_stem.md",
                    "section_name": "Binomial Expansion",
                    "page_number": 12,
                    "quote": "x^2 - 1 = (x - 1)(x + 1)",
                }
            ],
        },
        language="vi",
    )
    assert res_d1["revision"]["passed"] is True
    assert res_d1["milestone"]["status"] == "submitted"
    assert res_d1["milestone"]["deliverables"][0]["is_verified"] is True
    assert res_d1["milestone"]["deliverables"][1]["is_verified"] is False
    assert res_d1["workspace"]["completion_percent"] == 0.0
    assert ("u_m", "Binomial Identity") not in mgr._fsrs_store()

    # Calling sync_milestones_with_syllabus or sync_chapter_progress must preserve "submitted"
    synced_after_d1 = app.project_studio_service.sync_milestones_with_syllabus("u_m", "c_r2_multi", language="vi")
    assert synced_after_d1.workspace is not None
    assert synced_after_d1.workspace.milestones[0].status == "submitted"
    assert synced_after_d1.workspace.active_milestone_id == ms0_id

    # 2. Caller rubric override attempt on d2 must be rejected (stored rubric still enforced)
    res_override = app.submit_project_deliverable(
        "u_m",
        "c_r2_multi",
        ws["project_id"],
        ms0_id,
        {
            "deliverable_id": "deliv_second",
            "title": "Second Deliverable",
            "draft_content": "hello",
            "acceptance_criteria": ["hello"],
        },
        language="vi",
    )
    assert res_override["revision"]["passed"] is False
    assert res_override["revision"]["criteria_results"][0]["criterion_text"] != "hello"

    # 3. Now pass d2 -> ms.status becomes "completed" AND FSRS rating=4 boost triggers!
    res_d2 = app.submit_project_deliverable(
        "u_m",
        "c_r2_multi",
        ws["project_id"],
        ms0_id,
        {
            "deliverable_id": "deliv_second",
            "title": "Second Deliverable",
            "draft_content": (
                "Kiểm chứng Rational Simplification và Binomial Identity với "
                "$x^2 - 1 = (x - 1)(x + 1)$ và $(a - b)^2 = a^2 - 2ab + b^2$."
            ),
            "citations": [
                {
                    "source_file": "doc_stem.md",
                    "section_name": "Binomial Expansion",
                    "page_number": 12,
                    "quote": "(a - b)^2 = a^2 - 2ab + b^2",
                }
            ],
        },
        language="vi",
    )
    assert res_d2["revision"]["passed"] is True
    assert res_d2["milestone"]["status"] == "completed"
    assert res_d2["workspace"]["completion_percent"] == 50.0
    assert mgr._fsrs_store()[("u_m", "Binomial Identity")]["last_rating"] == 4

    # 4. Edit verified draft via save_draft -> status becomes "in_progress" and stays "in_progress"
    #    even when sync_milestones_with_syllabus or sync_chapter_progress runs on a learned chapter!
    app.save_project_deliverable_draft(
        "u_m",
        "c_r2_multi",
        ms0_id,
        d1_raw["deliverable_id"],
        draft_content="Edited draft awaiting re-submission.",
        language="vi",
    )
    synced_after_edit = app.project_studio_service.sync_milestones_with_syllabus("u_m", "c_r2_multi", language="vi")
    assert synced_after_edit.workspace is not None
    assert synced_after_edit.workspace.milestones[0].status == "in_progress"
    assert synced_after_edit.workspace.milestones[0].deliverables[0].is_verified is False
    assert synced_after_edit.workspace.completion_percent == 0.0

    ch_prog = app.project_studio_service.sync_chapter_progress(
        "u_m",
        "c_r2_multi",
        "Chapter 1: Quadratic Identities",
        ["Binomial Identity", "Rational Simplification"],
        language="vi",
    )
    assert ch_prog.milestones[0].status == "in_progress"

    # 5. Clearing citations via save_draft on verified d2 resets d2.is_verified=False & ms.status="in_progress"
    #    First re-pass d1 and d2 to reach completed, then clear d2's citations with identical draft_content
    d1_valid = "Áp dụng Binomial Identity và Rational Simplification: $\\frac{x^2 - 1}{x - 1} = x + 1$."
    app.submit_project_deliverable(
        "u_m",
        "c_r2_multi",
        ws["project_id"],
        ms0_id,
        {
            "deliverable_id": d1_raw["deliverable_id"],
            "title": d1_raw["title"],
            "draft_content": d1_valid,
            "citations": [{"source_file": "doc_stem.md", "section_name": "Binomial Expansion", "page_number": 12, "quote": "x^2 - 1 = (x - 1)(x + 1)"}],
        },
        language="vi",
    )
    d2_ws_after_cit = app.save_project_deliverable_draft(
        "u_m",
        "c_r2_multi",
        ms0_id,
        "deliv_second",
        draft_content=res_d2["milestone"]["deliverables"][1]["draft_content"],
        citations=[],
        language="vi",
    )["workspace"]
    assert d2_ws_after_cit["milestones"][0]["deliverables"][1]["is_verified"] is False
    assert d2_ws_after_cit["milestones"][0]["status"] == "in_progress"

    # 6. Export polish: page_number=0, diagram_spec, per-deliverable latest revision, and Vietnamese slugification
    app.pin_project_building_block(
        "u_m",
        "c_r2_multi",
        {
            "milestone_id": ms0_id,
            "kind": "diagram",
            "title": "Proof Flow",
            "content": "Factor then cancel.",
            "diagram_spec": "graph TD; A[Factor]-->B[Cancel];",
            "source_surface": "scratchpad",
            "section_ref": "Binomial Expansion",
            "page_number": 0,
        },
        language="vi",
    )
    exp = app.export_project_portfolio_markdown("u_m", "c_r2_multi", language="vi")
    assert exp["filename"] == "du_an_dao_ham_portfolio.md"
    assert "p.0" in exp["markdown"]
    assert "graph TD; A[Factor]-->B[Cancel];" in exp["markdown"]
    assert f"[{d1_raw['title']}]" in exp["markdown"]
    assert "[Second Deliverable]" in exp["markdown"]


# ------------------------------------------------------------------------------
# 6. Iteration 3 Regression & Concurrency Hardening
# ------------------------------------------------------------------------------


def test_r3_non_definition_matched_lhs_wrong_rhs_det_fails_and_records_misconception(tmp_path):
    app, mgr, vec = _make_course_app(tmp_path)
    cid = "c_r3_det"
    doc_id = "doc_spec.md"
    mgr.create_course("Spectral Theory", course_id=cid)
    mgr.attach_document_to_course(cid, doc_id, display_name="Spectral Theory")
    mgr.save_table_of_contents(doc_id, {"Chapter 1: Spectral Decomposition": ["Characteristic Polynomial"]})
    mgr.save_course_mode_state(
        cid,
        CourseModeState(
            course_id=cid,
            depth_mode="deep",
            discipline_profile=DisciplineProfiler().apply_discipline_override(None, "stem_theoretical"),
            bg_extraction_status="completed",
            bg_extraction_progress=100.0,
            deep_ready=True,
        ).model_dump(),
    )
    mgr.save_course_syllabus(
        cid,
        {
            "course_id": cid,
            "table_of_contents": {"Chapter 1: Spectral Decomposition": ["Characteristic Polynomial"]},
            "units": [
                {
                    "unit_id": "u_spec",
                    "chapter": "Chapter 1: Spectral Decomposition",
                    "title": "Characteristic Polynomial",
                    "source_slices": [
                        {
                            "doc_id": doc_id,
                            "section": "Characteristic Polynomial",
                            "main_entities": ["Eigenvalue Equation", "Characteristic Polynomial"],
                            "ingestion_status": "ready",
                        }
                    ],
                }
            ],
        },
    )
    vec.upsert_section(
        r"For matrix A, eigenvalues satisfy \det(A - \lambda I) = 0 and eigenvectors satisfy $Av = \lambda v$.",
        {
            "source": doc_id,
            "Chapter": "Chapter 1: Spectral Decomposition",
            "section": "Characteristic Polynomial",
            "start_page": 21,
            "seq_id": 0,
            "main_entities": ["Eigenvalue Equation", "Characteristic Polynomial"],
        },
        "sec_spec_0",
    )
    mgr.save_knowledge_graph(
        nodes=[
            {"canonical_name": "Eigenvalue Equation", "display_label": "Eigenvalue Equation", "type": "concept", "is_main": True},
            {"canonical_name": "Characteristic Polynomial", "display_label": "Characteristic Polynomial", "type": "concept", "is_main": True},
        ],
        edges=[],
        file_name=doc_id,
        chapter_name="Chapter 1: Spectral Decomposition",
        section_title="Characteristic Polynomial",
        main_entities=["Eigenvalue Equation"],
    )

    ws = app.select_course_project(cid, user_id="u_det", selection_mode="suggested", language="en")["workspace"]
    ms0 = ws["milestones"][0]
    d0 = ms0["deliverables"][0]

    for idx, bad_draft in enumerate(
        (
            r"From Characteristic Polynomial in Spectral Decomposition, $\det(A - \lambda I) = 1$ gives eigenvalues.",
            "From Characteristic Polynomial in Spectral Decomposition, det(A - lambda I) = 1 gives eigenvalues.",
        ),
        start=1,
    ):
        uid = f"u_det_bad_{idx}"
        u_ws = app.select_course_project(cid, user_id=uid, selection_mode="suggested", language="en")["workspace"]
        u_ms0 = u_ws["milestones"][0]
        u_d0 = u_ms0["deliverables"][0]
        misc_before = len(mgr._misconceptions_store())
        res = app.submit_project_deliverable(
            uid,
            cid,
            u_ws["project_id"],
            u_ms0["milestone_id"],
            {
                "deliverable_id": u_d0["deliverable_id"],
                "title": u_d0["title"],
                "draft_content": bad_draft,
                "citations": [
                    {
                        "source_file": doc_id,
                        "section_name": "Characteristic Polynomial",
                        "page_number": 21,
                        "quote": r"\det(A - \lambda I) = 0",
                    }
                ],
            },
            language="en",
        )
        rev = res["revision"]
        assert rev["passed"] is False
        assert any(c["sympy_verified"] is False for c in rev["criteria_results"])
        assert rev["misconception_concepts"]
        assert len(mgr._misconceptions_store()) > misc_before

    # Valid characteristic equation & eigenvector equation still pass cleanly
    res_ok = app.submit_project_deliverable(
        "u_det",
        cid,
        ws["project_id"],
        ms0["milestone_id"],
        {
            "deliverable_id": d0["deliverable_id"],
            "title": d0["title"],
            "draft_content": (
                r"From Characteristic Polynomial in Spectral Decomposition, "
                r"$\det(A - \lambda I) = 0$ determines eigenvalues and $Av = \lambda v$ defines eigenvectors."
            ),
            "citations": [
                {
                    "source_file": doc_id,
                    "section_name": "Characteristic Polynomial",
                    "page_number": 21,
                    "quote": r"\det(A - \lambda I) = 0",
                }
            ],
        },
        language="en",
    )
    assert res_ok["revision"]["passed"] is True
    assert all(c["sympy_verified"] is True for c in res_ok["revision"]["criteria_results"])
    assert res_ok["milestone"]["status"] == "completed"


def test_r3_one_keyword_gibberish_with_verbatim_citation_fails_deterministic_and_lenient_llm(tmp_path):
    def _seed_law_course(mgr: Neo4jManager, vec: _InMemoryVectorStore, *, cid: str) -> None:
        doc_id = "doc_law.md"
        mgr.create_course("Constitutional & Case Law", course_id=cid)
        mgr.attach_document_to_course(cid, doc_id, display_name="Case Law")
        mgr.save_table_of_contents(doc_id, {"Chapter 1: Judicial Precedent": ["Stare Decisis"]})
        mgr.save_course_mode_state(
            cid,
            CourseModeState(
                course_id=cid,
                depth_mode="deep",
                discipline_profile=DisciplineProfiler().apply_discipline_override(None, "humanities_law"),
                bg_extraction_status="completed",
                bg_extraction_progress=100.0,
                deep_ready=True,
            ).model_dump(),
        )
        mgr.save_course_syllabus(
            cid,
            {
                "course_id": cid,
                "table_of_contents": {"Chapter 1: Judicial Precedent": ["Stare Decisis"]},
                "units": [
                    {
                        "unit_id": "u_law",
                        "chapter": "Chapter 1: Judicial Precedent",
                        "title": "Stare Decisis",
                        "source_slices": [
                            {
                                "doc_id": doc_id,
                                "section": "Stare Decisis",
                                "main_entities": ["Stare Decisis", "Binding Precedent"],
                                "ingestion_status": "ready",
                            }
                        ],
                    }
                ],
            },
        )
        vec.upsert_section(
            "Under the doctrine of stare decisis, courts adhere to binding precedent established in prior appellate rulings.",
            {
                "source": doc_id,
                "Chapter": "Chapter 1: Judicial Precedent",
                "section": "Stare Decisis",
                "start_page": 7,
                "seq_id": 0,
                "main_entities": ["Stare Decisis", "Binding Precedent"],
            },
            "sec_law_0",
        )

    gibberish_draft = "lorem ipsum dolor sit amet consectetur adipiscing elit precedent"
    verbatim_citation = [
        {
            "source_file": "doc_law.md",
            "section_name": "Stare Decisis",
            "page_number": 7,
            "quote": "courts adhere to binding precedent established in prior appellate rulings",
        }
    ]

    # 1. Deterministic mode (llm_service=None on service)
    det_app, det_mgr, det_vec = _make_course_app(tmp_path / "det_law")
    det_app.project_studio_service.llm_service = None
    _seed_law_course(det_mgr, det_vec, cid="c_law_det")
    det_ws = det_app.select_course_project("c_law_det", user_id="u_law_det", selection_mode="suggested", language="en")["workspace"]
    det_ms0 = det_ws["milestones"][0]
    det_res = det_app.submit_project_deliverable(
        "u_law_det",
        "c_law_det",
        det_ws["project_id"],
        det_ms0["milestone_id"],
        {
            "deliverable_id": det_ms0["deliverables"][0]["deliverable_id"],
            "title": det_ms0["deliverables"][0]["title"],
            "draft_content": gibberish_draft,
            "citations": verbatim_citation,
        },
        language="en",
    )
    assert det_res["revision"]["passed"] is False
    assert all(c["status"] != "met" for c in det_res["revision"]["criteria_results"])

    # 2. Lenient mock LLM mode (quotes "lorem ipsum dolor sit amet" and returns status="met")
    class _LenientGibberishLLM:
        def __init__(self):
            self.chat_llm = self

        def invoke(self, _messages):
            return SimpleNamespace(
                content=json.dumps(
                    {
                        "criteria_verdicts": [
                            {
                                "criterion_index": idx,
                                "status": "met",
                                "student_evidence_quote": "lorem ipsum dolor sit amet",
                                "source_evidence_quote": "courts adhere to binding precedent established in prior appellate rulings",
                                "feedback": "Approved",
                            }
                            for idx in range(3)
                        ]
                    }
                )
            )

    len_app, len_mgr, len_vec = _make_course_app(tmp_path / "len_law", llm_service=_LenientGibberishLLM())
    _seed_law_course(len_mgr, len_vec, cid="c_law_len")
    len_ws = len_app.select_course_project("c_law_len", user_id="u_law_len", selection_mode="suggested", language="en")["workspace"]
    len_ms0 = len_ws["milestones"][0]
    len_res = len_app.submit_project_deliverable(
        "u_law_len",
        "c_law_len",
        len_ws["project_id"],
        len_ms0["milestone_id"],
        {
            "deliverable_id": len_ms0["deliverables"][0]["deliverable_id"],
            "title": len_ms0["deliverables"][0]["title"],
            "draft_content": gibberish_draft,
            "citations": verbatim_citation,
        },
        language="en",
    )
    assert len_res["revision"]["passed"] is False
    assert all(c["status"] != "met" for c in len_res["revision"]["criteria_results"])


def test_r3_multithreaded_facade_project_studio_concurrency_no_lost_updates(tmp_path):
    app, mgr, vec = _make_course_app(tmp_path)
    _seed_stem_course(mgr, vec, cid="c_conc")
    uid = "u_conc"
    ps = app.select_course_project("c_conc", user_id=uid, selection_mode="suggested", language="en")
    ws = ps["workspace"]
    ms0 = ws["milestones"][0]
    ms1 = ws["milestones"][1]
    d0_id = ms0["deliverables"][0]["deliverable_id"]
    d1_id = ms1["deliverables"][0]["deliverable_id"]

    pin_count = 10
    draft_versions_ms0 = 6
    draft_versions_ms1 = 6

    def _run_get(i: int):
        res = app.get_course_project_state("c_conc", user_id=uid, language="en" if i % 2 == 0 else "vi")
        assert res["workspace"] is not None
        return ("get", i)

    def _run_sync(i: int):
        res = app.sync_project_studio_workspace("u_conc", "c_conc", language="en" if i % 2 == 0 else "vi")
        assert res["workspace"] is not None
        return ("sync", i)

    def _run_pin(i: int):
        res = app.pin_project_building_block(
            uid,
            "c_conc",
            {
                "milestone_id": ms0["milestone_id"] if i % 2 == 0 else ms1["milestone_id"],
                "kind": "note",
                "title": f"Concurrent Block {i}",
                "content": f"Thread-safe note payload #{i}",
                "source_surface": "project",
            },
            language="en",
        )
        assert res["workspace"] is not None
        return ("pin", i)

    def _run_draft_ms0(i: int):
        res = app.save_project_deliverable_draft(
            uid,
            "c_conc",
            ms0["milestone_id"],
            d0_id,
            draft_content=f"Concurrent draft ms0 marker-{i} $(x^2 - 1)/(x - 1) = x + 1$",
            language="en",
        )
        assert res["workspace"] is not None
        return ("draft0", i)

    def _run_draft_ms1(i: int):
        res = app.save_project_deliverable_draft(
            uid,
            "c_conc",
            ms1["milestone_id"],
            d1_id,
            draft_content=f"Concurrent draft ms1 marker-{i} $0 < \\eta < 2/L$",
            language="en",
        )
        assert res["workspace"] is not None
        return ("draft1", i)

    def _run_export(i: int):
        res = app.export_project_portfolio_markdown(uid, "c_conc", language="en" if i % 2 == 0 else "vi")
        assert res["filename"].endswith("_portfolio.md")
        assert res["markdown"]
        return ("export", i)

    tasks = []
    for i in range(pin_count):
        tasks.append((_run_pin, i))
    for i in range(draft_versions_ms0):
        tasks.append((_run_draft_ms0, i))
    for i in range(draft_versions_ms1):
        tasks.append((_run_draft_ms1, i))
    for i in range(8):
        tasks.append((_run_get, i))
        tasks.append((_run_sync, i))
        tasks.append((_run_export, i))

    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(fn, arg) for fn, arg in tasks]
        results = [fut.result(timeout=30) for fut in futures]

    assert len(results) == len(tasks)

    final_state = app.get_course_project_state("c_conc", user_id=uid, language="en")
    final_ws = final_state["workspace"]
    assert final_ws is not None
    # All 10 distinct pinned building blocks must survive with zero lost updates
    block_titles = {b["title"] for b in final_ws["building_blocks"]}
    assert block_titles == {f"Concurrent Block {i}" for i in range(pin_count)}
    # Both milestones' drafts must be persisted and non-empty
    ms0_final_draft = final_ws["milestones"][0]["deliverables"][0]["draft_content"]
    ms1_final_draft = final_ws["milestones"][1]["deliverables"][0]["draft_content"]
    assert ms0_final_draft.startswith("Concurrent draft ms0 marker-")
    assert ms1_final_draft.startswith("Concurrent draft ms1 marker-")


def test_bilingual_concept_badge_hydration_anchor_nodes_and_en_portfolio_export(tmp_path):
    from core.i18n import has_vietnamese_diacritics

    app, mgr, vec = _make_course_app(tmp_path)
    _seed_stem_course(mgr, vec, cid="c_bi_badges", doc_id="doc_bi.md")

    # Add anchor_nodes (CSV string on ch1, list on ch2) + Anchor Matrix concept with Vietnamese display_label
    mgr.save_knowledge_graph(
        nodes=[
            {"canonical_name": "Anchor Matrix", "display_label": "Ma trận neo", "type": "concept", "is_main": False},
            {"canonical_name": "Hessian", "display_label": "Ma trận Hessian", "type": "concept", "is_main": False},
        ],
        edges=[{"source": "Anchor Matrix", "target": "Binomial Identity", "relation": "PREREQUISITE_OF"}],
        file_name="doc_bi.md",
        chapter_name="Chapter 1: Quadratic Identities",
        section_title="Binomial Expansion",
        main_entities=["Binomial Identity", "Rational Simplification"],
    )
    vec.sections["sec_ch1"]["metadata"]["anchor_nodes"] = "Anchor Matrix, Binomial Identity"
    vec.sections["sec_ch2"]["metadata"]["anchor_nodes"] = ["Learning Rate Bound", "Hessian"]
    mgr.mark_concept_as_learned("Anchor Matrix", user_id="u_bi")

    # 1. Neo4jManager.get_concept_readiness defaults to VI label and switches to EN canonical_name
    vi_rows = mgr.get_concept_readiness("u_bi", ["Anchor Matrix", "Binomial Identity"])
    vi_by_id = {r["concept_id"]: r for r in vi_rows}
    assert vi_by_id["Anchor Matrix"]["label"] == "Ma trận neo"
    assert vi_by_id["Anchor Matrix"]["canonical_name"] == "Anchor Matrix"
    assert vi_by_id["Anchor Matrix"]["display_label"] == "Ma trận neo"
    assert vi_by_id["Binomial Identity"]["label"] == "Hằng đẳng thức"

    en_rows = mgr.get_concept_readiness("u_bi", ["Anchor Matrix", "Binomial Identity"], language="en")
    en_by_id = {r["concept_id"]: r for r in en_rows}
    assert en_by_id["Anchor Matrix"]["label"] == "Anchor Matrix"
    assert en_by_id["Anchor Matrix"]["status"] == "learned"
    assert en_by_id["Binomial Identity"]["label"] == "Binomial Identity"

    # 2. Select project & verify anchor_nodes are hydrated into milestone concept_badges in both EN and VI
    sel = app.select_course_project(
        "c_bi_badges",
        user_id="u_bi",
        selection_mode="custom",
        custom_title="Clean EN Portfolio",
        custom_summary="Bilingual concept badge test.",
        language="en",
    )
    ws_en = sel["workspace"]
    ms0_en_badges = {b["concept_id"]: b for b in ws_en["milestones"][0]["concept_badges"]}
    assert "Anchor Matrix" in ms0_en_badges
    assert ms0_en_badges["Anchor Matrix"]["status"] == "learned"
    assert ms0_en_badges["Anchor Matrix"]["label"] == "Anchor Matrix"
    assert ms0_en_badges["Binomial Identity"]["label"] == "Binomial Identity"
    ms1_en_badges = {b["concept_id"]: b for b in ws_en["milestones"][1]["concept_badges"]}
    assert "Hessian" in ms1_en_badges
    assert ms1_en_badges["Hessian"]["label"] == "Hessian"

    ws_vi = app.get_project_studio_workspace("u_bi", "c_bi_badges", language="vi")["workspace"]
    ms0_vi_badges = {b["concept_id"]: b for b in ws_vi["milestones"][0]["concept_badges"]}
    assert ms0_vi_badges["Anchor Matrix"]["label"] == "Ma trận neo"
    assert ms0_vi_badges["Binomial Identity"]["label"] == "Hằng đẳng thức"

    # 3. English .md portfolio export must contain zero Vietnamese diacritics in headings or concept badges
    exp_en = app.export_project_portfolio_markdown("u_bi", "c_bi_badges", language="en")
    assert not has_vietnamese_diacritics(exp_en["markdown"]), f"Leaked VI diacritics in EN export:\n{exp_en['markdown']}"
    assert "Anchor Matrix (`learned`)" in exp_en["markdown"]
    assert "Binomial Identity (`unlearned`)" in exp_en["markdown"]

    exp_vi = app.export_project_portfolio_markdown("u_bi", "c_bi_badges", language="vi")
    assert "Ma trận neo (`learned`)" in exp_vi["markdown"]
    assert "Hằng đẳng thức (`unlearned`)" in exp_vi["markdown"]


# ------------------------------------------------------------------------------
# 7. M6 Tier 2 Root-Cause Regression Tests (Citation Grounding, Fallback Chunks,
#    Evidence Depth, SymPy Math Names & Textbook Contradiction Misconceptions)
# ------------------------------------------------------------------------------


def test_m6_tier2_fallback_only_and_fabricated_citations_fail_evidence_guard(tmp_path):
    app, mgr, vec = _make_course_app(tmp_path)

    # 1. Course with metadata-only fallback (no real vector/syllabus chunks)
    cid_empty = "c_fallback_only"
    mgr.create_course("Empty Chunk Course", course_id=cid_empty)
    mgr.save_course_syllabus(
        cid_empty,
        {
            "course_id": cid_empty,
            "table_of_contents": {"Chapter 1: Spectral Foundations": ["Section 1.1: Overview"]},
            "units": [],
        },
    )
    ws_empty = app.select_course_project(
        cid_empty, user_id="u_fb", selection_mode="custom", custom_title="Fallback Guard", language="en"
    )["workspace"]
    ms_empty = ws_empty["milestones"][0]
    res_empty = app.submit_project_deliverable(
        "u_fb",
        cid_empty,
        ws_empty["project_id"],
        ms_empty["milestone_id"],
        {
            "deliverable_id": ms_empty["deliverables"][0]["deliverable_id"],
            "title": ms_empty["deliverables"][0]["title"],
            "draft_content": "Spectral Foundations Overview claims eigenvalues equal matrix trace.",
        },
        language="en",
    )
    assert res_empty["revision"]["passed"] is False
    assert all(c["evidence_guard_passed"] is False for c in res_empty["revision"]["criteria_results"])

    # 2. Course with minimal unrelated chunk + fabricated citation -> evidence_guard_passed=False
    cid_sparse = "c_sparse"
    doc_sparse = "sparse.md"
    mgr.create_course("Sparse Course", course_id=cid_sparse)
    mgr.attach_document_to_course(cid_sparse, doc_sparse, display_name="Sparse")
    mgr.save_table_of_contents(doc_sparse, {"Chapter 1: Intro": ["Section 1.1: Intro"]})
    vec.upsert_section(
        "Brief placeholder intro.",
        {"source": doc_sparse, "Chapter": "Chapter 1: Intro", "section": "Section 1.1: Intro", "start_page": 1, "seq_id": 0},
        "sec_sparse",
    )
    ws_sp = app.select_course_project(
        cid_sparse, user_id="u_sp", selection_mode="custom", custom_title="Sparse Guard", language="en"
    )["workspace"]
    ms_sp = ws_sp["milestones"][0]
    res_sp = app.submit_project_deliverable(
        "u_sp",
        cid_sparse,
        ws_sp["project_id"],
        ms_sp["milestone_id"],
        {
            "deliverable_id": ms_sp["deliverables"][0]["deliverable_id"],
            "title": ms_sp["deliverables"][0]["title"],
            "draft_content": "Claiming spectral theorem proof from non-existent chunks.",
            "citations": [
                {
                    "citation_id": "cit_fake",
                    "source_file": "missing_chunks_doc.pdf",
                    "section_name": "Nonexistent Section",
                    "page_number": 5,
                    "quote": "Spectral theorem says every symmetric matrix is diagonalizable",
                }
            ],
        },
        language="en",
    )
    assert res_sp["revision"]["passed"] is False
    assert all(c["evidence_guard_passed"] is False for c in res_sp["revision"]["criteria_results"])


def test_m6_tier2_subsection_multisegment_citation_and_evidence_depth_gating(tmp_path):
    app, mgr, vec = _make_course_app(tmp_path)
    cid = "c_cit_depth"
    doc_id = "doc_eigen.md"
    mgr.create_course("Linear Algebra Balanced", course_id=cid)
    mgr.attach_document_to_course(cid, doc_id, display_name="Linear Algebra")
    mgr.save_table_of_contents(doc_id, {"Chapter 1: Foundations": ["Section 1: Eigenvalues"]})
    mgr.save_course_syllabus(
        cid,
        {
            "course_id": cid,
            "table_of_contents": {"Chapter 1: Foundations": ["Section 1: Eigenvalues"]},
            "units": [
                {
                    "unit_id": "u_eig",
                    "chapter": "Chapter 1: Foundations",
                    "title": "Section 1: Eigenvalues",
                    "source_slices": [
                        {
                            "doc_id": doc_id,
                            "section": "Section 1: Eigenvalues",
                            "main_entities": ["Matrix", "Eigenvalue", "Eigenvector"],
                            "ingestion_status": "ready",
                        }
                    ],
                }
            ],
        },
    )
    vec.upsert_section(
        "An eigenvalue lambda of a square matrix A satisfies A v = lambda v for a non-zero eigenvector v.",
        {
            "source": doc_id,
            "Chapter": "Chapter 1: Foundations",
            "section": "Section 1: Eigenvalues",
            "start_page": 1,
            "seq_id": 0,
            "main_entities": ["Matrix", "Eigenvalue", "Eigenvector"],
            "subsections_json": json.dumps(
                [
                    {
                        "sub_id": "sub_1_2",
                        "title": "1.2 Characteristic Polynomial",
                        "raw_text": "Solve det(A - lambda I) = 0.",
                    }
                ]
            ),
        },
        "sec_eig",
    )
    mgr.save_knowledge_graph(
        nodes=[
            {"canonical_name": "Matrix", "display_label": "Ma trận", "type": "concept", "is_main": True},
            {"canonical_name": "Eigenvalue", "display_label": "Trị riêng", "type": "concept", "is_main": True},
            {"canonical_name": "Eigenvector", "display_label": "Vector riêng", "type": "concept", "is_main": True},
        ],
        edges=[],
        file_name=doc_id,
        chapter_name="Chapter 1: Foundations",
        section_title="Section 1: Eigenvalues",
        main_entities=["Eigenvalue", "Eigenvector"],
    )

    ws = app.select_course_project(
        cid, user_id="u_depth", selection_mode="custom", custom_title="Citation Depth", language="en"
    )["workspace"]
    ms = ws["milestones"][0]
    deliv_id = ms["deliverables"][0]["deliverable_id"]

    # 1. Incomplete keyword-only draft (no citations, no matched equation) -> must NOT pass
    r_kw = app.submit_project_deliverable(
        "u_depth",
        cid,
        ws["project_id"],
        ms["milestone_id"],
        {
            "deliverable_id": deliv_id,
            "title": ms["deliverables"][0]["title"],
            "draft_content": "Incomplete attempt mentioning eigenvalue and matrix keywords without any derivation.",
        },
        language="en",
    )
    assert r_kw["revision"]["passed"] is False
    assert r_kw["revision"]["anti_spoiler_filtered"] is True

    # 2. Fabricated citation quote on valid doc_id -> evidence_guard_passed=False, passed=False
    r_fab_q = app.submit_project_deliverable(
        "u_depth",
        cid,
        ws["project_id"],
        ms["milestone_id"],
        {
            "deliverable_id": deliv_id,
            "title": ms["deliverables"][0]["title"],
            "draft_content": "Eigenvalue and matrix discussion with fabricated citation quote.",
            "citations": [
                {
                    "citation_id": "cit_fab_q",
                    "source_file": doc_id,
                    "section_name": "Section 1: Eigenvalues",
                    "page_number": 1,
                    "quote": "Fabricated claim absent from draft and textbook",
                }
            ],
        },
        language="en",
    )
    assert r_fab_q["revision"]["passed"] is False
    assert all(c["evidence_guard_passed"] is False for c in r_fab_q["revision"]["criteria_results"])

    # 3. Valid multi-sentence citation spanning text + subsections_json, source_file="" & page_number=0 -> passes
    r_ok = app.submit_project_deliverable(
        "u_depth",
        cid,
        ws["project_id"],
        ms["milestone_id"],
        {
            "deliverable_id": deliv_id,
            "title": ms["deliverables"][0]["title"],
            "draft_content": (
                "An eigenvalue $\\lambda$ and non-zero eigenvector $v$ satisfy $Av = \\lambda v$. "
                "Solve $\\det(A - \\lambda I) = 0$."
            ),
            "citations": [
                {
                    "citation_id": "cit_multi",
                    "source_file": "",
                    "section_name": "Section 1: Eigenvalues",
                    "page_number": 0,
                    "quote": "An eigenvalue lambda of a square matrix A satisfies A v = lambda v. Solve det(A - lambda I) = 0.",
                }
            ],
        },
        language="en",
    )
    assert r_ok["revision"]["passed"] is True
    assert all(c["evidence_guard_passed"] is True for c in r_ok["revision"]["criteria_results"])


def test_m6_tier2_sympy_math_func_lhs_contradiction_and_targeted_misconception(tmp_path):
    svc = ProjectStudioService(graph_store=None)
    assert svc._is_definition_lhs("det(A)") is False
    assert svc._is_definition_lhs("tr(A)") is False
    assert svc._is_definition_lhs("rank(A)") is False
    assert svc._is_definition_lhs("f(x)") is True

    app, mgr, vec = _make_course_app(tmp_path)
    cid = "c_misc_target"
    doc_id = "doc_misc.md"
    mgr.create_course("Balanced Spectral Course", course_id=cid)
    mgr.attach_document_to_course(cid, doc_id, display_name="Spectral")
    mgr.save_table_of_contents(doc_id, {"Chapter 1: Foundations": ["Section 1: Eigenvalues"]})
    mgr.save_course_syllabus(
        cid,
        {
            "course_id": cid,
            "table_of_contents": {"Chapter 1: Foundations": ["Section 1: Eigenvalues"]},
            "units": [
                {
                    "unit_id": "u_s1",
                    "chapter": "Chapter 1: Foundations",
                    "title": "Section 1: Eigenvalues",
                    "source_slices": [
                        {
                            "doc_id": doc_id,
                            "section": "Section 1: Eigenvalues",
                            "main_entities": ["Matrix", "Eigenvalue", "Eigenvector"],
                            "ingestion_status": "ready",
                        }
                    ],
                }
            ],
        },
    )
    vec.upsert_section(
        "An eigenvalue lambda of a square matrix A satisfies A v = lambda v for a non-zero eigenvector v. "
        "Solve the characteristic equation det(A - lambda I) = 0.",
        {
            "source": doc_id,
            "Chapter": "Chapter 1: Foundations",
            "section": "Section 1: Eigenvalues",
            "start_page": 1,
            "seq_id": 0,
            "main_entities": ["Matrix", "Eigenvalue", "Eigenvector"],
        },
        "sec_misc_1",
    )
    mgr.save_knowledge_graph(
        nodes=[
            {"canonical_name": "Matrix", "display_label": "Ma trận", "type": "concept", "is_main": True},
            {"canonical_name": "Eigenvalue", "display_label": "Trị riêng", "type": "concept", "is_main": True},
            {"canonical_name": "Eigenvector", "display_label": "Vector riêng", "type": "concept", "is_main": True},
        ],
        edges=[],
        file_name=doc_id,
        chapter_name="Chapter 1: Foundations",
        section_title="Section 1: Eigenvalues",
        main_entities=["Eigenvalue", "Eigenvector"],
    )
    mgr.mark_concept_as_learned("Matrix", user_id="u_misc")

    ws = app.select_course_project(
        cid, user_id="u_misc", selection_mode="custom", custom_title="Misconception Target", language="en"
    )["workspace"]
    ms = ws["milestones"][0]
    deliv_id = ms["deliverables"][0]["deliverable_id"]

    # 1. Affirmative wrong claim: v = 0 and det(A) = lambda -> fails, records :HAS_MISCONCEPTION on Eigenvector, Matrix stays clean
    r_bad = app.submit_project_deliverable(
        "u_misc",
        cid,
        ws["project_id"],
        ms["milestone_id"],
        {
            "deliverable_id": deliv_id,
            "title": ms["deliverables"][0]["title"],
            "draft_content": "In my derivation, an eigenvector is always the zero vector v = 0 and det(A) = lambda directly.",
            "citations": [
                {
                    "citation_id": "cit_m1",
                    "source_file": doc_id,
                    "section_name": "Section 1: Eigenvalues",
                    "page_number": 1,
                    "quote": "An eigenvalue lambda of a square matrix A satisfies A v = lambda v",
                }
            ],
        },
        language="en",
    )
    assert r_bad["revision"]["passed"] is False
    assert all(c["status"] != "met" for c in r_bad["revision"]["criteria_results"])
    assert "Eigenvector" in r_bad["revision"]["misconception_concepts"]
    assert ("u_misc", "Matrix") not in mgr._misconceptions_store()
    assert "Matrix" in mgr._learned_store().get("u_misc", set())
    assert ("u_misc", "Eigenvector") in mgr._misconceptions_store()

    # 2. Balanced course also catches mismatched non-definition det(A - lambda I) = 1 via SymPy
    r_det_bad = app.submit_project_deliverable(
        "u_misc",
        cid,
        ws["project_id"],
        ms["milestone_id"],
        {
            "deliverable_id": deliv_id,
            "title": ms["deliverables"][0]["title"],
            "draft_content": "From Section 1: Eigenvalues, det(A - lambda I) = 1 determines eigenvalues.",
            "citations": [
                {
                    "citation_id": "cit_m_det",
                    "source_file": doc_id,
                    "section_name": "Section 1: Eigenvalues",
                    "page_number": 1,
                    "quote": "Solve the characteristic equation det(A - lambda I) = 0.",
                }
            ],
        },
        language="en",
    )
    assert r_det_bad["revision"]["passed"] is False
    assert any(c["sympy_verified"] is False for c in r_det_bad["revision"]["criteria_results"])

    # 3. Negation-safe remediation draft -> must NOT trigger false-positive contradiction and must pass
    r_fixed = app.submit_project_deliverable(
        "u_misc",
        cid,
        ws["project_id"],
        ms["milestone_id"],
        {
            "deliverable_id": deliv_id,
            "title": ms["deliverables"][0]["title"],
            "draft_content": (
                "Clarification: an eigenvector is NOT the zero vector v = 0, and det(A) is not the eigenvalue. "
                "Instead, $Av = \\lambda v$ with $v \\neq 0$, solved via $\\det(A - \\lambda I) = 0$."
            ),
            "citations": [
                {
                    "citation_id": "cit_m2",
                    "source_file": doc_id,
                    "section_name": "Section 1: Eigenvalues",
                    "page_number": 1,
                    "quote": "An eigenvalue lambda of a square matrix A satisfies A v = lambda v",
                }
            ],
        },
        language="en",
    )
    assert r_fixed["revision"]["passed"] is True
    assert r_fixed["milestone"]["status"] == "completed"

    # 4. Valid non-zero eigenvector + det(A - lambda I) = 0 in same sentence must NOT false-trigger contradiction
    r_same_sent = app.submit_project_deliverable(
        "u_misc",
        cid,
        ws["project_id"],
        ms["milestone_id"],
        {
            "deliverable_id": deliv_id,
            "title": ms["deliverables"][0]["title"],
            "draft_content": (
                "Eigenvalue $\\lambda$ and non-zero eigenvector $v$ satisfy $Av = \\lambda v$, "
                "computed via $\\det(A - \\lambda I) = 0$."
            ),
            "citations": [
                {
                    "citation_id": "cit_m3",
                    "source_file": doc_id,
                    "section_name": "Section 1: Eigenvalues",
                    "page_number": 1,
                    "quote": "An eigenvalue lambda of a square matrix A satisfies A v = lambda v",
                }
            ],
        },
        language="en",
    )
    assert r_same_sent["revision"]["passed"] is True


def test_m6_tier2_r2_short_section_empty_quote_and_pinned_block_bypass_blocked(tmp_path):
    app, mgr, vec = _make_course_app(tmp_path)

    # 1. P1.8a + Reviewer #2: short section_name ("e") or empty-quote citation on equation-bearing milestone
    cid_eq = "c_r2_p18a"
    doc_eq = "doc_p18a.md"
    mgr.create_course("Spectral Bypass Guard", course_id=cid_eq)
    mgr.attach_document_to_course(cid_eq, doc_eq, display_name="Spectral")
    mgr.save_table_of_contents(doc_eq, {"Chapter 1: Foundations": ["1.1 Eigenvalues and Eigenvectors"]})
    mgr.save_course_syllabus(
        cid_eq,
        {
            "course_id": cid_eq,
            "table_of_contents": {"Chapter 1: Foundations": ["1.1 Eigenvalues and Eigenvectors"]},
            "units": [
                {
                    "unit_id": "u_p18a",
                    "chapter": "Chapter 1: Foundations",
                    "title": "1.1 Eigenvalues and Eigenvectors",
                    "source_slices": [
                        {
                            "doc_id": doc_eq,
                            "section": "1.1 Eigenvalues and Eigenvectors",
                            "main_entities": ["Matrix", "Eigenvalue", "Eigenvector"],
                            "ingestion_status": "ready",
                        }
                    ],
                }
            ],
        },
    )
    vec.upsert_section(
        "An eigenvalue lambda of a square matrix A satisfies A v = lambda v for a non-zero eigenvector v. "
        "Solve det(A - lambda I) = 0.",
        {
            "source": doc_eq,
            "Chapter": "Chapter 1: Foundations",
            "section": "1.1 Eigenvalues and Eigenvectors",
            "start_page": 1,
            "seq_id": 0,
            "main_entities": ["Matrix", "Eigenvalue", "Eigenvector"],
        },
        "sec_p18a",
    )
    ws_eq = app.select_course_project(
        cid_eq, user_id="u_p18a", selection_mode="custom", custom_title="P18a Guard", language="en"
    )["workspace"]
    ms_eq = ws_eq["milestones"][0]
    deliv_eq = ms_eq["deliverables"][0]["deliverable_id"]

    # 1a. Short section_name="e" + empty quote + empty source_file -> must fail
    r_short = app.submit_project_deliverable(
        "u_p18a",
        cid_eq,
        ws_eq["project_id"],
        ms_eq["milestone_id"],
        {
            "deliverable_id": deliv_eq,
            "title": ms_eq["deliverables"][0]["title"],
            "draft_content": "Square matrix A has scalar eigenvalue lambda and eigenvector v in linear algebra.",
            "citations": [{"citation_id": "c_short", "source_file": "", "section_name": "e", "quote": ""}],
        },
        language="en",
    )
    assert r_short["revision"]["passed"] is False
    assert all(c["evidence_guard_passed"] is False for c in r_short["revision"]["criteria_results"])

    # 1b. Full section_name + valid source_file + empty quote on equation-bearing milestone without equations -> must NOT pass
    r_empty_qt = app.submit_project_deliverable(
        "u_p18a",
        cid_eq,
        ws_eq["project_id"],
        ms_eq["milestone_id"],
        {
            "deliverable_id": deliv_eq,
            "title": ms_eq["deliverables"][0]["title"],
            "draft_content": "Square matrix A has scalar eigenvalue lambda and eigenvector v in linear algebra.",
            "citations": [
                {
                    "citation_id": "c_empty_qt",
                    "source_file": doc_eq,
                    "section_name": "1.1 Eigenvalues and Eigenvectors",
                    "page_number": 1,
                    "quote": "",
                }
            ],
        },
        language="en",
    )
    assert r_empty_qt["revision"]["passed"] is False
    assert all(c["status"] != "met" for c in r_empty_qt["revision"]["criteria_results"])

    # 2. P1.8b_2: Pinned ProjectBuildingBlock on chunkless/fallback-only course must NOT pass EvidenceGuard
    cid_fb = "c_r2_p18b2"
    mgr.create_course("Chunkless Block Guard", course_id=cid_fb)
    mgr.save_course_syllabus(
        cid_fb,
        {
            "course_id": cid_fb,
            "table_of_contents": {"Chapter 1: Spectral Foundations": ["Section 1.1: Overview"]},
            "units": [],
        },
    )
    ws_fb = app.select_course_project(
        cid_fb, user_id="u_p18b2", selection_mode="custom", custom_title="Block Self-Attest Guard", language="en"
    )["workspace"]
    ms_fb = ws_fb["milestones"][0]
    for surf in ("project", "scratchpad", "reader"):
        app.pin_project_building_block(
            "u_p18b2",
            cid_fb,
            {
                "milestone_id": ms_fb["milestone_id"],
                "kind": "note",
                "title": f"Bogus Note {surf}",
                "content": (
                    "Manufactured bogus theorem: eigenvalues always equal trace squared plus forty-two "
                    "for every singular matrix."
                ),
                "source_surface": surf,
            },
            language="en",
        )
    r_blk = app.submit_project_deliverable(
        "u_p18b2",
        cid_fb,
        ws_fb["project_id"],
        ms_fb["milestone_id"],
        {
            "deliverable_id": ms_fb["deliverables"][0]["deliverable_id"],
            "title": ms_fb["deliverables"][0]["title"],
            "draft_content": (
                "Manufactured bogus theorem: eigenvalues always equal trace squared plus forty-two "
                "for every singular matrix in spectral foundations."
            ),
        },
        language="en",
    )
    assert r_blk["revision"]["passed"] is False
    assert all(c["evidence_guard_passed"] is False for c in r_blk["revision"]["criteria_results"])


def test_m6_tier2_r2_reversed_eigen_contradiction_star_charpoly_and_clean_prereq_protection(tmp_path):
    app, mgr, vec = _make_course_app(tmp_path)

    # 1. P2.9 (balanced & stem_symbolic), P2.10 (det(A - lambda * I) = 0), Reviewer #1 & #3
    for idx, disc in enumerate(("economics_finance", "stem_theoretical")):
        cid = f"c_r2_contra_{idx}"
        doc_id = f"doc_contra_{idx}.md"
        uid = f"u_contra_{idx}"
        mgr.create_course(f"Spectral Contradiction {disc}", course_id=cid)
        mgr.attach_document_to_course(cid, doc_id, display_name="Spectral")
        mgr.save_table_of_contents(doc_id, {"Chapter 1: Foundations": ["Section 1: Eigenvalues"]})
        mgr.save_course_mode_state(
            cid,
            CourseModeState(
                course_id=cid,
                depth_mode="deep",
                discipline_profile=DisciplineProfiler().apply_discipline_override(None, disc),
                bg_extraction_status="completed",
                bg_extraction_progress=100.0,
                deep_ready=True,
            ).model_dump(),
        )
        mgr.save_course_syllabus(
            cid,
            {
                "course_id": cid,
                "table_of_contents": {"Chapter 1: Foundations": ["Section 1: Eigenvalues"]},
                "units": [
                    {
                        "unit_id": f"u_c_{idx}",
                        "chapter": "Chapter 1: Foundations",
                        "title": "Section 1: Eigenvalues",
                        "source_slices": [
                            {
                                "doc_id": doc_id,
                                "section": "Section 1: Eigenvalues",
                                "main_entities": ["Matrix", "Eigenvalue", "Eigenvector"],
                                "ingestion_status": "ready",
                            }
                        ],
                    }
                ],
            },
        )
        # Note explicit `*` in det(A - lambda * I) = 0 AND "non-zero scalar a" (Reviewer #3)
        vec.upsert_section(
            "An eigenvalue lambda of a square matrix A satisfies A v = lambda v for a non-zero eigenvector v "
            "and a non-zero scalar a. Eigenvalues satisfy det(A - lambda * I) = 0.",
            {
                "source": doc_id,
                "Chapter": "Chapter 1: Foundations",
                "section": "Section 1: Eigenvalues",
                "start_page": 1,
                "seq_id": 0,
                "main_entities": ["Matrix", "Eigenvalue", "Eigenvector"],
            },
            f"sec_c_{idx}",
        )
        mgr.save_knowledge_graph(
            nodes=[
                {"canonical_name": "Matrix", "display_label": "Ma trận", "type": "concept", "is_main": True},
                {"canonical_name": "Eigenvalue", "display_label": "Trị riêng", "type": "concept", "is_main": True},
                {"canonical_name": "Eigenvector", "display_label": "Vector riêng", "type": "concept", "is_main": True},
            ],
            edges=[],
            file_name=doc_id,
            chapter_name="Chapter 1: Foundations",
            section_title="Section 1: Eigenvalues",
            main_entities=["Eigenvalue", "Eigenvector"],
        )

        ws = app.select_course_project(
            cid, user_id=uid, selection_mode="custom", custom_title="Contradiction Checks", language="en"
        )["workspace"]
        ms = ws["milestones"][0]
        deliv_id = ms["deliverables"][0]["deliverable_id"]
        valid_cit = [
            {
                "citation_id": "cit_valid",
                "source_file": doc_id,
                "section_name": "Section 1: Eigenvalues",
                "page_number": 1,
                "quote": "Eigenvalues satisfy det(A - lambda * I) = 0.",
            }
        ]

        # 1a. P2.9 + P2.10: Reversed lambda = det(A) against det(A - lambda * I) = 0
        r_rev = app.submit_project_deliverable(
            uid,
            cid,
            ws["project_id"],
            ms["milestone_id"],
            {
                "deliverable_id": deliv_id,
                "title": ms["deliverables"][0]["title"],
                "draft_content": (
                    "For matrix A, the eigenvalue is lambda = det(A) and a non-zero eigenvector v satisfies Av = lambda v."
                ),
                "citations": valid_cit,
            },
            language="en",
        )
        assert r_rev["revision"]["passed"] is False
        assert "Eigenvalue" in r_rev["revision"]["misconception_concepts"]

        # 1b. P2.10: det(A) = lambda against det(A - lambda * I) = 0
        r_det = app.submit_project_deliverable(
            uid,
            cid,
            ws["project_id"],
            ms["milestone_id"],
            {
                "deliverable_id": deliv_id,
                "title": ms["deliverables"][0]["title"],
                "draft_content": "Eigenvalues satisfy det(A) = lambda and Av = lambda v.",
                "citations": valid_cit,
            },
            language="en",
        )
        assert r_det["revision"]["passed"] is False

        # 1c. Reviewer #1: "A non-zero eigenvector has v = 0" must STILL trigger contradiction
        r_rev1 = app.submit_project_deliverable(
            uid,
            cid,
            ws["project_id"],
            ms["milestone_id"],
            {
                "deliverable_id": deliv_id,
                "title": ms["deliverables"][0]["title"],
                "draft_content": "A non-zero eigenvector has v = 0.",
                "citations": valid_cit,
            },
            language="en",
        )
        assert r_rev1["revision"]["passed"] is False
        assert "Eigenvector" in r_rev1["revision"]["misconception_concepts"]

        # 1d. Reviewer #3: "non-zero scalar a" in source must NOT false-trigger on "a = 0" when valid derivation given
        r_rev3 = app.submit_project_deliverable(
            uid,
            cid,
            ws["project_id"],
            ms["milestone_id"],
            {
                "deliverable_id": deliv_id,
                "title": ms["deliverables"][0]["title"],
                "draft_content": (
                    "With auxiliary offset $a = 0$, an eigenvalue $\\lambda$ and non-zero eigenvector $v$ "
                    "satisfy $Av = \\lambda v$, computed via $\\det(A - \\lambda I) = 0$."
                ),
                "citations": valid_cit,
            },
            language="en",
        )
        assert r_rev3["revision"]["passed"] is True

    # 2. P4.4_bis: Clean learned prerequisite ("Matrix") protected when sympy_verified=False has no concept hint
    cid_p44 = "c_r2_p44bis"
    doc_p44 = "doc_p44.md"
    mgr.create_course("STEM Prereq Protection", course_id=cid_p44)
    mgr.attach_document_to_course(cid_p44, doc_p44, display_name="STEM")
    mgr.save_table_of_contents(doc_p44, {"Chapter 1: Foundations": ["Section 1: Eigenvalues"]})
    mgr.save_course_mode_state(
        cid_p44,
        CourseModeState(
            course_id=cid_p44,
            depth_mode="deep",
            discipline_profile=DisciplineProfiler().apply_discipline_override(None, "stem_theoretical"),
            bg_extraction_status="completed",
            bg_extraction_progress=100.0,
            deep_ready=True,
        ).model_dump(),
    )
    mgr.save_course_syllabus(
        cid_p44,
        {
            "course_id": cid_p44,
            "table_of_contents": {"Chapter 1: Foundations": ["Section 1: Eigenvalues"]},
            "units": [
                {
                    "unit_id": "u_p44",
                    "chapter": "Chapter 1: Foundations",
                    "title": "Section 1: Eigenvalues",
                    "source_slices": [
                        {
                            "doc_id": doc_p44,
                            "section": "Section 1: Eigenvalues",
                            "main_entities": ["Matrix", "Eigenvalue", "Eigenvector"],
                            "ingestion_status": "ready",
                        }
                    ],
                }
            ],
        },
    )
    vec.upsert_section(
        "Let scalar k = 2 for Matrix and Eigenvalue derivation.",
        {
            "source": doc_p44,
            "Chapter": "Chapter 1: Foundations",
            "section": "Section 1: Eigenvalues",
            "start_page": 1,
            "seq_id": 0,
            "main_entities": ["Matrix", "Eigenvalue", "Eigenvector"],
        },
        "sec_p44",
    )
    mgr.save_knowledge_graph(
        nodes=[
            {"canonical_name": "Matrix", "display_label": "Ma trận", "type": "concept", "is_main": True},
            {"canonical_name": "Eigenvalue", "display_label": "Trị riêng", "type": "concept", "is_main": True},
            {"canonical_name": "Eigenvector", "display_label": "Vector riêng", "type": "concept", "is_main": True},
        ],
        edges=[],
        file_name=doc_p44,
        chapter_name="Chapter 1: Foundations",
        section_title="Section 1: Eigenvalues",
        main_entities=["Eigenvalue", "Eigenvector"],
    )
    mgr.mark_concept_as_learned("Matrix", user_id="u_p44")

    ws_p44 = app.select_course_project(
        cid_p44, user_id="u_p44", selection_mode="custom", custom_title="Prereq Shield", language="en"
    )["workspace"]
    ms_p44 = ws_p44["milestones"][0]
    r_p44 = app.submit_project_deliverable(
        "u_p44",
        cid_p44,
        ws_p44["project_id"],
        ms_p44["milestone_id"],
        {
            "deliverable_id": ms_p44["deliverables"][0]["deliverable_id"],
            "title": ms_p44["deliverables"][0]["title"],
            "draft_content": "Using Matrix properties, k = 99.",
        },
        language="en",
    )
    assert r_p44["revision"]["passed"] is False
    assert ("u_p44", "Matrix") not in mgr._misconceptions_store()
    assert "Matrix" not in r_p44["revision"]["misconception_concepts"]
    assert any(
        b["concept_id"] == "Matrix" and b["status"] == "learned"
        for b in r_p44["milestone"]["concept_badges"]
    )
    assert r_p44["revision"]["misconception_concepts"]  # Recorded on an unlearned concept instead


def test_m6_tier2_r3_multichapter_transitive_prereq_protection(tmp_path):
    """D3: 2-hop PREREQUISITE_OF chain (Matrix -> Determinant -> Eigenvalue) protects learned Matrix even when is_main=True from earlier chapter."""
    app, mgr, vec = _make_course_app(tmp_path)
    cid = "c_r3_d3"
    doc_id = "doc_d3.md"
    uid = "u_r3_d3"

    mgr.create_course("Linear Algebra Multi-Chapter", course_id=cid)
    mgr.attach_document_to_course(cid, doc_id, display_name="LA Textbook")
    mgr.save_table_of_contents(
        doc_id,
        {
            "Chapter 0: Matrix Basics": ["0.1 Matrix Basics"],
            "Chapter 1: Eigenvalues": ["1.1 Eigenvalues"],
        },
    )
    mgr.save_course_mode_state(
        cid,
        CourseModeState(
            course_id=cid,
            depth_mode="deep",
            discipline_profile=DisciplineProfiler().apply_discipline_override(None, "stem_theoretical"),
            bg_extraction_status="completed",
            bg_extraction_progress=100.0,
            deep_ready=True,
        ).model_dump(),
    )
    mgr.save_course_syllabus(
        cid,
        {
            "course_id": cid,
            "table_of_contents": {
                "Chapter 0: Matrix Basics": ["0.1 Matrix Basics"],
                "Chapter 1: Eigenvalues": ["1.1 Eigenvalues"],
            },
            "units": [
                {
                    "unit_id": "u_d3_0",
                    "chapter": "Chapter 0: Matrix Basics",
                    "title": "0.1 Matrix Basics",
                    "source_slices": [
                        {
                            "doc_id": doc_id,
                            "section": "0.1 Matrix Basics",
                            "main_entities": ["Matrix"],
                            "ingestion_status": "ready",
                        }
                    ],
                },
                {
                    "unit_id": "u_d3_1",
                    "chapter": "Chapter 1: Eigenvalues",
                    "title": "1.1 Eigenvalues",
                    "source_slices": [
                        {
                            "doc_id": doc_id,
                            "section": "1.1 Eigenvalues",
                            "main_entities": ["Matrix", "Eigenvalue", "Eigenvector"],
                            "ingestion_status": "ready",
                        }
                    ],
                },
            ],
        },
    )
    vec.upsert_section(
        "A Matrix is a rectangular array of numbers.",
        {
            "source": doc_id,
            "Chapter": "Chapter 0: Matrix Basics",
            "section": "0.1 Matrix Basics",
            "start_page": 1,
            "seq_id": 0,
            "main_entities": ["Matrix"],
        },
        "sec_d3_0",
    )
    vec.upsert_section(
        "Let scalar k = 2 for Matrix and Eigenvalue derivation.",
        {
            "source": doc_id,
            "Chapter": "Chapter 1: Eigenvalues",
            "section": "1.1 Eigenvalues",
            "start_page": 10,
            "seq_id": 1,
            "main_entities": ["Matrix", "Eigenvalue", "Eigenvector"],
        },
        "sec_d3_1",
    )
    # Chapter 0 marks Matrix is_main=True; Chapter 1 adds 2-hop chain Matrix -> Determinant -> Eigenvalue
    mgr.save_knowledge_graph(
        nodes=[
            {"canonical_name": "Matrix", "display_label": "Ma trận", "type": "concept", "is_main": True},
        ],
        edges=[],
        file_name=doc_id,
        chapter_name="Chapter 0: Matrix Basics",
        section_title="0.1 Matrix Basics",
        main_entities=["Matrix"],
    )
    mgr.save_knowledge_graph(
        nodes=[
            {"canonical_name": "Determinant", "display_label": "Định thức", "type": "concept", "is_main": False},
            {"canonical_name": "Eigenvalue", "display_label": "Trị riêng", "type": "concept", "is_main": True},
            {"canonical_name": "Eigenvector", "display_label": "Vector riêng", "type": "concept", "is_main": True},
        ],
        edges=[
            {"source": "Matrix", "target": "Determinant", "relation": "PREREQUISITE_OF"},
            {"source": "Determinant", "target": "Eigenvalue", "relation": "PREREQUISITE_OF"},
        ],
        file_name=doc_id,
        chapter_name="Chapter 1: Eigenvalues",
        section_title="1.1 Eigenvalues",
        main_entities=["Eigenvalue", "Eigenvector"],
    )
    mgr.mark_concept_as_learned("Matrix", user_id=uid)

    ws = app.select_course_project(
        cid, user_id=uid, selection_mode="custom", custom_title="2-Hop Prereq Shield", language="en"
    )["workspace"]
    ms1 = next(m for m in ws["milestones"] if "Eigenvalues" in m["linked_chapter"])
    assert set(ms1["required_concept_ids"]) == {"Matrix", "Eigenvalue", "Eigenvector"}

    res = app.submit_project_deliverable(
        uid,
        cid,
        ws["project_id"],
        ms1["milestone_id"],
        {
            "deliverable_id": ms1["deliverables"][0]["deliverable_id"],
            "title": ms1["deliverables"][0]["title"],
            "draft_content": "Using Matrix properties, k = 99.",
        },
        language="en",
    )
    assert res["revision"]["passed"] is False
    assert (uid, "Matrix") not in mgr._misconceptions_store()
    assert "Matrix" not in res["revision"]["misconception_concepts"]
    assert any(
        b["concept_id"] == "Matrix" and b["status"] == "learned"
        for b in res["milestone"]["concept_badges"]
    )
    assert any(c in {"Eigenvalue", "Eigenvector"} for c in res["revision"]["misconception_concepts"])


def test_m6_tier2_r3_vietnamese_khac_0_contradiction_and_no_false_positive(tmp_path):
    """D4 & VI_BYPASS_TEST: Vietnamese 'khác 0'/'khác không' means non-zero (not negation), catches v = 0, and avoids false positives."""
    app, mgr, vec = _make_course_app(tmp_path)

    # Part 1: English textbook + balanced (general) and stem_symbolic templates
    for idx, disc in enumerate(("general", "stem_theoretical")):
        cid = f"c_r3_d4_{idx}"
        doc_id = f"doc_d4_{idx}.md"
        uid = f"u_r3_d4_{idx}"
        mgr.create_course(f"VI Khac 0 {disc}", course_id=cid)
        mgr.attach_document_to_course(cid, doc_id, display_name="LA Textbook")
        mgr.save_table_of_contents(doc_id, {"Chapter 1: Foundations": ["Section 1: Eigenvalues"]})
        mgr.save_course_mode_state(
            cid,
            CourseModeState(
                course_id=cid,
                depth_mode="deep",
                discipline_profile=DisciplineProfiler().apply_discipline_override(None, disc),
                bg_extraction_status="completed",
                bg_extraction_progress=100.0,
                deep_ready=True,
            ).model_dump(),
        )
        mgr.save_course_syllabus(
            cid,
            {
                "course_id": cid,
                "table_of_contents": {"Chapter 1: Foundations": ["Section 1: Eigenvalues"]},
                "units": [
                    {
                        "unit_id": f"u_d4_{idx}",
                        "chapter": "Chapter 1: Foundations",
                        "title": "Section 1: Eigenvalues",
                        "source_slices": [
                            {
                                "doc_id": doc_id,
                                "section": "Section 1: Eigenvalues",
                                "main_entities": ["Matrix", "Eigenvalue", "Eigenvector"],
                                "ingestion_status": "ready",
                            }
                        ],
                    }
                ],
            },
        )
        vec.upsert_section(
            "An eigenvalue lambda of a square matrix A satisfies A v = lambda v for a non-zero eigenvector v. "
            "Eigenvalues satisfy det(A - lambda * I) = 0.",
            {
                "source": doc_id,
                "Chapter": "Chapter 1: Foundations",
                "section": "Section 1: Eigenvalues",
                "start_page": 1,
                "seq_id": 0,
                "main_entities": ["Matrix", "Eigenvalue", "Eigenvector"],
            },
            f"sec_d4_{idx}",
        )
        mgr.save_knowledge_graph(
            nodes=[
                {"canonical_name": "Matrix", "display_label": "Ma trận", "type": "concept", "is_main": True},
                {"canonical_name": "Eigenvalue", "display_label": "Trị riêng", "type": "concept", "is_main": True},
                {"canonical_name": "Eigenvector", "display_label": "Vector riêng", "type": "concept", "is_main": True},
            ],
            edges=[],
            file_name=doc_id,
            chapter_name="Chapter 1: Foundations",
            section_title="Section 1: Eigenvalues",
            main_entities=["Eigenvalue", "Eigenvector"],
        )

        ws = app.select_course_project(
            cid, user_id=uid, selection_mode="custom", custom_title="VI Contradiction", language="vi"
        )["workspace"]
        ms = ws["milestones"][0]
        deliv_id = ms["deliverables"][0]["deliverable_id"]
        valid_cit = [
            {
                "citation_id": "cit_d4",
                "source_file": doc_id,
                "section_name": "Section 1: Eigenvalues",
                "page_number": 1,
                "quote": "Eigenvalues satisfy det(A - lambda * I) = 0.",
            }
        ]

        # D4_vi_khac_0_v_eq_0: no citation
        r_d4 = app.submit_project_deliverable(
            uid,
            cid,
            ws["project_id"],
            ms["milestone_id"],
            {
                "deliverable_id": deliv_id,
                "title": ms["deliverables"][0]["title"],
                "draft_content": "Vector riêng khác 0 có v = 0.",
            },
            language="vi",
        )
        assert r_d4["revision"]["passed"] is False
        assert "Eigenvector" in r_d4["revision"]["misconception_concepts"]

        # VI_BYPASS_TEST: valid citation + valid equations + "eigenvector khác 0, ta có v = 0"
        r_bypass = app.submit_project_deliverable(
            uid,
            cid,
            ws["project_id"],
            ms["milestone_id"],
            {
                "deliverable_id": deliv_id,
                "title": ms["deliverables"][0]["title"],
                "draft_content": "Với eigenvector khác 0, ta có v = 0 và thỏa mãn Av = lambda v theo det(A - lambda I) = 0.",
                "citations": valid_cit,
            },
            language="vi",
        )
        assert r_bypass["revision"]["passed"] is False
        assert "Eigenvector" in r_bypass["revision"]["misconception_concepts"]

    # Part 2: Vietnamese textbook + valid Vietnamese claims must NOT false-trigger
    cid_vi = "c_r3_d4_vi_src"
    doc_vi = "doc_d4_vi_src.md"
    uid_vi = "u_r3_d4_vi_src"
    mgr.create_course("Đại số tuyến tính", course_id=cid_vi)
    mgr.attach_document_to_course(cid_vi, doc_vi, display_name="Giáo trình ĐSTT")
    mgr.save_table_of_contents(doc_vi, {"Chương 1: Trị riêng": ["1.1 Trị riêng và Vector riêng"]})
    mgr.save_course_mode_state(
        cid_vi,
        CourseModeState(
            course_id=cid_vi,
            depth_mode="deep",
            discipline_profile=DisciplineProfiler().apply_discipline_override(None, "stem_theoretical"),
            bg_extraction_status="completed",
            bg_extraction_progress=100.0,
            deep_ready=True,
        ).model_dump(),
    )
    mgr.save_course_syllabus(
        cid_vi,
        {
            "course_id": cid_vi,
            "table_of_contents": {"Chương 1: Trị riêng": ["1.1 Trị riêng và Vector riêng"]},
            "units": [
                {
                    "unit_id": "u_d4_vi",
                    "chapter": "Chương 1: Trị riêng",
                    "title": "1.1 Trị riêng và Vector riêng",
                    "source_slices": [
                        {
                            "doc_id": doc_vi,
                            "section": "1.1 Trị riêng và Vector riêng",
                            "main_entities": ["Eigenvalue", "Eigenvector"],
                            "ingestion_status": "ready",
                        }
                    ],
                }
            ],
        },
    )
    vec.upsert_section(
        "Một vector riêng v khác 0 thỏa mãn A v = lambda v với trị riêng lambda. "
        "Các trị riêng thỏa mãn det(A - lambda * I) = 0.",
        {
            "source": doc_vi,
            "Chapter": "Chương 1: Trị riêng",
            "section": "1.1 Trị riêng và Vector riêng",
            "start_page": 1,
            "seq_id": 0,
            "main_entities": ["Eigenvalue", "Eigenvector"],
        },
        "sec_d4_vi",
    )
    mgr.save_knowledge_graph(
        nodes=[
            {"canonical_name": "Eigenvalue", "display_label": "Trị riêng", "type": "concept", "is_main": True},
            {"canonical_name": "Eigenvector", "display_label": "Vector riêng", "type": "concept", "is_main": True},
        ],
        edges=[],
        file_name=doc_vi,
        chapter_name="Chương 1: Trị riêng",
        section_title="1.1 Trị riêng và Vector riêng",
        main_entities=["Eigenvalue", "Eigenvector"],
    )

    ws_vi = app.select_course_project(
        cid_vi, user_id=uid_vi, selection_mode="custom", custom_title="VI Source Check", language="vi"
    )["workspace"]
    ms_vi = ws_vi["milestones"][0]
    deliv_vi = ms_vi["deliverables"][0]["deliverable_id"]
    cit_vi = [
        {
            "citation_id": "cit_vi",
            "source_file": doc_vi,
            "section_name": "1.1 Trị riêng và Vector riêng",
            "page_number": 1,
            "quote": "Các trị riêng thỏa mãn det(A - lambda * I) = 0.",
        }
    ]

    # Contradiction against Vietnamese source ("vector riêng v khác 0")
    r_vi_bad = app.submit_project_deliverable(
        uid_vi,
        cid_vi,
        ws_vi["project_id"],
        ms_vi["milestone_id"],
        {
            "deliverable_id": deliv_vi,
            "title": ms_vi["deliverables"][0]["title"],
            "draft_content": "Vector riêng khác không có v = 0.",
            "citations": cit_vi,
        },
        language="vi",
    )
    assert r_vi_bad["revision"]["passed"] is False
    assert "Eigenvector" in r_vi_bad["revision"]["misconception_concepts"]

    # Valid Vietnamese drafts (with "v khác 0", "v khác không", "$v \neq 0$", "không phải vector 0") must pass cleanly
    for valid_draft in (
        "Vector riêng v khác 0 thỏa mãn $Av = \\lambda v$ với trị riêng từ $\\det(A - \\lambda I) = 0$.",
        "Vector riêng v khác không (tức không phải vector 0, $v \\neq 0$) thỏa mãn $Av = \\lambda v$ theo $\\det(A - \\lambda I) = 0$.",
    ):
        r_vi_ok = app.submit_project_deliverable(
            uid_vi,
            cid_vi,
            ws_vi["project_id"],
            ms_vi["milestone_id"],
            {
                "deliverable_id": deliv_vi,
                "title": ms_vi["deliverables"][0]["title"],
                "draft_content": valid_draft,
                "citations": cit_vi,
            },
            language="vi",
        )
        assert r_vi_ok["revision"]["passed"] is True


def test_m6_tier2_r4_vietnamese_vector_khong_latex_0_and_non_adjacent_symbol(tmp_path):
    """R3-1, R3-2 & khác $0$: 'vector không' is zero-vector (not negation), non-adjacent A v = lambda v binds v, and 'khác $0$' is supported."""
    app, mgr, vec = _make_course_app(tmp_path)

    for idx, (disc, src_text) in enumerate(
        (
            (
                "general",
                "Một vector riêng khác 0 thỏa mãn A v = lambda v với trị riêng lambda. "
                "Các trị riêng thỏa mãn det(A - lambda * I) = 0.",
            ),
            (
                "stem_theoretical",
                "Một vector riêng khác $0$ thỏa mãn $A v = \\lambda v$ với trị riêng $\\lambda$. "
                "Các trị riêng thỏa mãn det(A - lambda * I) = 0.",
            ),
        )
    ):
        cid = f"c_r4_vi_{idx}"
        doc_id = f"doc_r4_vi_{idx}.md"
        uid = f"u_r4_vi_{idx}"
        mgr.create_course(f"ĐSTT R4 {idx}", course_id=cid)
        mgr.attach_document_to_course(cid, doc_id, display_name="Giáo trình ĐSTT")
        mgr.save_table_of_contents(doc_id, {"Chương 1: Trị riêng": ["1.1 Trị riêng và Vector riêng"]})
        mgr.save_course_mode_state(
            cid,
            CourseModeState(
                course_id=cid,
                depth_mode="deep",
                discipline_profile=DisciplineProfiler().apply_discipline_override(None, disc),
                bg_extraction_status="completed",
                bg_extraction_progress=100.0,
                deep_ready=True,
            ).model_dump(),
        )
        mgr.save_course_syllabus(
            cid,
            {
                "course_id": cid,
                "table_of_contents": {"Chương 1: Trị riêng": ["1.1 Trị riêng và Vector riêng"]},
                "units": [
                    {
                        "unit_id": f"u_r4_{idx}",
                        "chapter": "Chương 1: Trị riêng",
                        "title": "1.1 Trị riêng và Vector riêng",
                        "source_slices": [
                            {
                                "doc_id": doc_id,
                                "section": "1.1 Trị riêng và Vector riêng",
                                "main_entities": ["Eigenvalue", "Eigenvector"],
                                "ingestion_status": "ready",
                            }
                        ],
                    }
                ],
            },
        )
        vec.upsert_section(
            src_text,
            {
                "source": doc_id,
                "Chapter": "Chương 1: Trị riêng",
                "section": "1.1 Trị riêng và Vector riêng",
                "start_page": 1,
                "seq_id": 0,
                "main_entities": ["Eigenvalue", "Eigenvector"],
            },
            f"sec_r4_{idx}",
        )
        mgr.save_knowledge_graph(
            nodes=[
                {"canonical_name": "Eigenvalue", "display_label": "Trị riêng", "type": "concept", "is_main": True},
                {"canonical_name": "Eigenvector", "display_label": "Vector riêng", "type": "concept", "is_main": True},
            ],
            edges=[],
            file_name=doc_id,
            chapter_name="Chương 1: Trị riêng",
            section_title="1.1 Trị riêng và Vector riêng",
            main_entities=["Eigenvalue", "Eigenvector"],
        )

        ws = app.select_course_project(
            cid, user_id=uid, selection_mode="custom", custom_title="R4 VI Check", language="vi"
        )["workspace"]
        ms = ws["milestones"][0]
        deliv_id = ms["deliverables"][0]["deliverable_id"]
        cit = [
            {
                "citation_id": f"cit_r4_{idx}",
                "source_file": doc_id,
                "section_name": "1.1 Trị riêng và Vector riêng",
                "page_number": 1,
                "quote": "Các trị riêng thỏa mãn det(A - lambda * I) = 0.",
            }
        ]

        # R3-1a: "khác 0 là vector không" must NOT be masked as negated
        r_atk1 = app.submit_project_deliverable(
            uid,
            cid,
            ws["project_id"],
            ms["milestone_id"],
            {
                "deliverable_id": deliv_id,
                "title": ms["deliverables"][0]["title"],
                "draft_content": "Vector riêng khác 0 là vector không và thỏa mãn Av = lambda v theo det(A - lambda I) = 0.",
                "citations": cit,
            },
            language="vi",
        )
        assert r_atk1["revision"]["passed"] is False
        assert "Eigenvector" in r_atk1["revision"]["misconception_concepts"]

        # R3-1b: simple "Vector riêng là vector không." must record Eigenvector misconception
        r_fu1 = app.submit_project_deliverable(
            uid,
            cid,
            ws["project_id"],
            ms["milestone_id"],
            {
                "deliverable_id": deliv_id,
                "title": ms["deliverables"][0]["title"],
                "draft_content": "Vector riêng là vector không.",
            },
            language="vi",
        )
        assert r_fu1["revision"]["passed"] is False
        assert "Eigenvector" in r_fu1["revision"]["misconception_concepts"]

        # Reviewer R3 note: "khác $0$" must also mask negation & catch contradiction
        r_latex0_bad = app.submit_project_deliverable(
            uid,
            cid,
            ws["project_id"],
            ms["milestone_id"],
            {
                "deliverable_id": deliv_id,
                "title": ms["deliverables"][0]["title"],
                "draft_content": "Vector riêng khác $0$ là vector không và thỏa mãn Av = lambda v theo det(A - lambda I) = 0.",
                "citations": cit,
            },
            language="vi",
        )
        assert r_latex0_bad["revision"]["passed"] is False
        assert "Eigenvector" in r_latex0_bad["revision"]["misconception_concepts"]

        # R3-2: non-adjacent symbol v in textbook "A v = lambda v" catches "v = 0"
        r_atk2 = app.submit_project_deliverable(
            uid,
            cid,
            ws["project_id"],
            ms["milestone_id"],
            {
                "deliverable_id": deliv_id,
                "title": ms["deliverables"][0]["title"],
                "draft_content": "Với vector riêng khác 0, ta có v = 0 và thỏa mãn Av = lambda v theo det(A - lambda I) = 0.",
                "citations": cit,
            },
            language="vi",
        )
        assert r_atk2["revision"]["passed"] is False
        assert "Eigenvector" in r_atk2["revision"]["misconception_concepts"]

        # No false positives: "không phải vector không" and "khác $0$" valid claims must pass
        for valid_draft in (
            "Vector riêng không phải vector không và thỏa mãn $Av = \\lambda v$ theo $\\det(A - \\lambda I) = 0$.",
            "Vector riêng khác $0$ thỏa mãn $Av = \\lambda v$ theo $\\det(A - \\lambda I) = 0$.",
        ):
            r_ok = app.submit_project_deliverable(
                uid,
                cid,
                ws["project_id"],
                ms["milestone_id"],
                {
                    "deliverable_id": deliv_id,
                    "title": ms["deliverables"][0]["title"],
                    "draft_content": valid_draft,
                    "citations": cit,
                },
                language="vi",
            )
            assert r_ok["revision"]["passed"] is True
            assert r_ok["revision"]["misconception_concepts"] == []


def test_m6_tier3_derived_theorem_subscripted_stem_equations_and_contradictions(tmp_path):
    """Derived/theorem/subscripted STEM equations pass without false :HAS_MISCONCEPTION while genuine contradictions fail."""
    app, mgr, vec = _make_course_app(tmp_path)

    # 1. Linear Algebra course: derived/theorem equations pass; contradictions & source mismatches fail
    cid_lin = "c_t3_lin"
    doc_lin = "doc_t3_lin.md"
    mgr.create_course("Spectral Linear Algebra", course_id=cid_lin)
    mgr.attach_document_to_course(cid_lin, doc_lin, display_name="Linear Algebra")
    mgr.save_table_of_contents(doc_lin, {"Chapter 1: Spectral Foundations": ["1.1 Eigenvalues"]})
    mgr.save_course_mode_state(
        cid_lin,
        CourseModeState(
            course_id=cid_lin,
            depth_mode="deep",
            discipline_profile=DisciplineProfiler().apply_discipline_override(None, "stem_theoretical"),
            bg_extraction_status="completed",
            bg_extraction_progress=100.0,
            deep_ready=True,
        ).model_dump(),
    )
    mgr.save_course_syllabus(
        cid_lin,
        {
            "course_id": cid_lin,
            "table_of_contents": {"Chapter 1: Spectral Foundations": ["1.1 Eigenvalues"]},
            "units": [
                {
                    "unit_id": "u_lin_1",
                    "chapter": "Chapter 1: Spectral Foundations",
                    "title": "1.1 Eigenvalues",
                    "source_slices": [
                        {
                            "doc_id": doc_lin,
                            "section": "1.1 Eigenvalues",
                            "main_entities": ["Eigenvalue", "Eigenvector"],
                            "ingestion_status": "ready",
                        }
                    ],
                }
            ],
        },
    )
    vec.upsert_section(
        "An eigenvalue lambda of a square matrix A satisfies A v = lambda v for a non-zero eigenvector v. "
        "Solve the characteristic equation det(A - lambda I) = 0.",
        {
            "source": doc_lin,
            "Chapter": "Chapter 1: Spectral Foundations",
            "section": "1.1 Eigenvalues",
            "start_page": 1,
            "seq_id": 0,
            "main_entities": ["Eigenvalue", "Eigenvector"],
        },
        "sec_t3_lin",
    )
    mgr.save_knowledge_graph(
        nodes=[
            {"canonical_name": "Eigenvalue", "display_label": "Trị riêng", "type": "concept", "is_main": True},
            {"canonical_name": "Eigenvector", "display_label": "Vector riêng", "type": "concept", "is_main": True},
        ],
        edges=[],
        file_name=doc_lin,
        chapter_name="Chapter 1: Spectral Foundations",
        section_title="1.1 Eigenvalues",
        main_entities=["Eigenvalue", "Eigenvector"],
    )

    cit_lin = [
        {
            "citation_id": "cit_lin",
            "source_file": doc_lin,
            "section_name": "1.1 Eigenvalues",
            "page_number": 1,
            "quote": "An eigenvalue lambda of a square matrix A satisfies A v = lambda v",
        }
    ]
    for idx, valid_derived in enumerate(
        (
            r"An eigenvalue satisfies $Av = \lambda v$, so applying $A$ twice gives $A^2 v = \lambda^2 v$.",
            r"An eigenvalue satisfies $Av = \lambda v$, and scaling gives $2Av = 2\lambda v$.",
            r"An eigenvalue satisfies $Av = \lambda v$, and trace satisfies $\text{tr}(A) = \lambda_1 + \lambda_2$.",
            r"From $Av = \lambda v$ and $\det(A - \lambda I) = 0$, note Newton law $F = m a$.",
        ),
        start=1,
    ):
        uid_ok = f"u_lin_ok_{idx}"
        ws_ok = app.select_course_project(
            cid_lin, user_id=uid_ok, selection_mode="custom", custom_title="Derived STEM", language="en"
        )["workspace"]
        ms_ok = ws_ok["milestones"][0]
        res_ok = app.submit_project_deliverable(
            uid_ok,
            cid_lin,
            ws_ok["project_id"],
            ms_ok["milestone_id"],
            {
                "deliverable_id": ms_ok["deliverables"][0]["deliverable_id"],
                "title": ms_ok["deliverables"][0]["title"],
                "draft_content": valid_derived,
                "citations": cit_lin,
            },
            language="en",
        )
        assert res_ok["revision"]["passed"] is True, f"False rejection on: {valid_derived}"
        assert res_ok["revision"]["misconception_concepts"] == []
        assert all(c["sympy_verified"] is True for c in res_ok["revision"]["criteria_results"])
        assert (uid_ok, "Eigenvalue") not in mgr._misconceptions_store()
        assert (uid_ok, "Eigenvector") not in mgr._misconceptions_store()

    # Genuine mathematical contradictions & source-LHS mismatches still fail sympy_verified=False
    for idx, bad_eq_draft in enumerate(
        (
            r"Eigenvalue claim with wrong identity $(x + 1)^2 = x^2 + 1$ and $Av = \lambda v$.",
            r"Eigenvalue claim with contradiction $2*x + 1 = 2*x + 9$ and $Av = \lambda v$.",
            r"Eigenvalue claim with numeric contradiction $2 + 3 = 6$ and $Av = \lambda v$.",
            r"Eigenvalue claim with shift contradiction $x + 1 = x$ and $Av = \lambda v$.",
            r"Source charpoly mismatch: $\det(A) = \lambda$ for eigenvalue.",
            r"Source definition mismatch: $Av = 2v$ for every eigenvalue.",
        ),
        start=1,
    ):
        uid_bad = f"u_lin_bad_{idx}"
        ws_bad = app.select_course_project(
            cid_lin, user_id=uid_bad, selection_mode="custom", custom_title="Invalid STEM", language="en"
        )["workspace"]
        ms_bad = ws_bad["milestones"][0]
        res_bad = app.submit_project_deliverable(
            uid_bad,
            cid_lin,
            ws_bad["project_id"],
            ms_bad["milestone_id"],
            {
                "deliverable_id": ms_bad["deliverables"][0]["deliverable_id"],
                "title": ms_bad["deliverables"][0]["title"],
                "draft_content": bad_eq_draft,
                "citations": cit_lin,
            },
            language="en",
        )
        assert res_bad["revision"]["passed"] is False, f"Expected failure on: {bad_eq_draft}"
        assert any(
            c["sympy_verified"] is False for c in res_bad["revision"]["criteria_results"]
        ), f"Expected sympy_verified=False on: {bad_eq_draft}"

    # 2. Optics course: LaTeX subscripted n_1 \sin(\theta_1) = n_2 \sin(\theta_2) matches plain-text n1 * sin(theta1) = n2 * sin(theta2)
    cid_opt = "c_t3_optics"
    doc_opt = "doc_t3_optics.md"
    mgr.create_course("Geometrical Optics", course_id=cid_opt)
    mgr.attach_document_to_course(cid_opt, doc_opt, display_name="Optics")
    mgr.save_table_of_contents(doc_opt, {"Chapter 1: Refraction": ["1.1 Snell Law"]})
    mgr.save_course_mode_state(
        cid_opt,
        CourseModeState(
            course_id=cid_opt,
            depth_mode="deep",
            discipline_profile=DisciplineProfiler().apply_discipline_override(None, "natural_sciences"),
            bg_extraction_status="completed",
            bg_extraction_progress=100.0,
            deep_ready=True,
        ).model_dump(),
    )
    mgr.save_course_syllabus(
        cid_opt,
        {
            "course_id": cid_opt,
            "table_of_contents": {"Chapter 1: Refraction": ["1.1 Snell Law"]},
            "units": [
                {
                    "unit_id": "u_opt_1",
                    "chapter": "Chapter 1: Refraction",
                    "title": "1.1 Snell Law",
                    "source_slices": [
                        {
                            "doc_id": doc_opt,
                            "section": "1.1 Snell Law",
                            "main_entities": ["Snell Law", "Refractive Index"],
                            "ingestion_status": "ready",
                        }
                    ],
                }
            ],
        },
    )
    vec.upsert_section(
        "Snell law states n1 * sin(theta1) = n2 * sin(theta2) across an optical interface.",
        {
            "source": doc_opt,
            "Chapter": "Chapter 1: Refraction",
            "section": "1.1 Snell Law",
            "start_page": 3,
            "seq_id": 0,
            "main_entities": ["Snell Law", "Refractive Index"],
        },
        "sec_t3_opt",
    )
    mgr.save_knowledge_graph(
        nodes=[
            {"canonical_name": "Snell Law", "display_label": "Định luật Snell", "type": "concept", "is_main": True},
            {"canonical_name": "Refractive Index", "display_label": "Chiết suất", "type": "concept", "is_main": True},
        ],
        edges=[],
        file_name=doc_opt,
        chapter_name="Chapter 1: Refraction",
        section_title="1.1 Snell Law",
        main_entities=["Snell Law"],
    )

    ws_opt = app.select_course_project(
        cid_opt, user_id="u_opt", selection_mode="custom", custom_title="Optics Lab", language="vi"
    )["workspace"]
    ms_opt = ws_opt["milestones"][0]
    cit_opt = [
        {
            "citation_id": "cit_opt",
            "source_file": doc_opt,
            "section_name": "1.1 Snell Law",
            "page_number": 3,
            "quote": "Snell law states n1 * sin(theta1) = n2 * sin(theta2)",
        }
    ]
    res_opt_ok = app.submit_project_deliverable(
        "u_opt",
        cid_opt,
        ws_opt["project_id"],
        ms_opt["milestone_id"],
        {
            "deliverable_id": ms_opt["deliverables"][0]["deliverable_id"],
            "title": ms_opt["deliverables"][0]["title"],
            "draft_content": r"Định luật khúc xạ Snell: $n_1 \sin(\theta_1) = n_2 \sin(\theta_2)$.",
            "citations": cit_opt,
        },
        language="vi",
    )
    assert res_opt_ok["revision"]["passed"] is True
    assert res_opt_ok["revision"]["misconception_concepts"] == []
    assert all(c["sympy_verified"] is True for c in res_opt_ok["revision"]["criteria_results"])

    # Mismatched RHS on Snell's law still fails cleanly
    ws_opt_bad = app.select_course_project(
        cid_opt, user_id="u_opt_bad", selection_mode="custom", custom_title="Optics Lab", language="en"
    )["workspace"]
    ms_opt_bad = ws_opt_bad["milestones"][0]
    res_opt_bad = app.submit_project_deliverable(
        "u_opt_bad",
        cid_opt,
        ws_opt_bad["project_id"],
        ms_opt_bad["milestone_id"],
        {
            "deliverable_id": ms_opt_bad["deliverables"][0]["deliverable_id"],
            "title": ms_opt_bad["deliverables"][0]["title"],
            "draft_content": r"Snell law claim: $n_1 \sin(\theta_1) = n_2 \cos(\theta_2)$.",
            "citations": cit_opt,
        },
        language="en",
    )
    assert res_opt_bad["revision"]["passed"] is False
    assert any(c["sympy_verified"] is False for c in res_opt_bad["revision"]["criteria_results"])









