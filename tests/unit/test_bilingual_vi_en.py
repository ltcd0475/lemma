"""Offline unit tests for Phase 16 (v1.0-B) Full Bilingual Architecture (VI | EN)."""

from types import SimpleNamespace

from starlette.testclient import TestClient

from agents.professor_agent import ProfessorAgent
from agents.simulation_agent import SimulationAgent, _build_fallback_simulation
from api.app import create_app
from api.dependencies import get_learning_app
from core.i18n import (
    has_vietnamese_diacritics,
    normalize_lang,
    resolve_qa_response_lang,
    tutor_language_rule,
)
from core.schemas import AgentTask, BlackboardState
from database.semantic_dag import Neo4jManager
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import RuntimeEngine
from runtime.protocols import fallback_slice_markdown_beats


def test_core_i18n_normalization_and_cross_language_qa_policy():
    assert normalize_lang("en-US") == "en"
    assert normalize_lang("EN") == "en"
    assert normalize_lang("vi-VN") == "vi"
    assert normalize_lang("", default="vi") == "vi"

    assert has_vietnamese_diacritics("Phân rã Giá trị Suy biến") is True
    assert has_vietnamese_diacritics("Singular Value Decomposition") is False

    # Short greetings and acks stay anchored to active UI language
    assert resolve_qa_response_lang("hello", "vi") == "vi"
    assert resolve_qa_response_lang("hi", "vi") == "vi"
    assert resolve_qa_response_lang("hey", "vi") == "vi"
    assert resolve_qa_response_lang("ok", "vi") == "vi"

    # Substantive opposite-language questions trigger single-turn override without changing UI
    assert (
        resolve_qa_response_lang(
            "Can you explain why eigenvalues matter here?", "vi"
        )
        == "en"
    )
    assert resolve_qa_response_lang("Giải thích trị riêng là gì?", "en") == "vi"

    # Explicit directives always win
    assert (
        resolve_qa_response_lang("Giải thích phần này explain in english", "vi")
        == "en"
    )
    assert (
        resolve_qa_response_lang(
            "Please explain SVD bằng tiếng việt", "en"
        )
        == "vi"
    )

    en_rule = tutor_language_rule("en")
    assert "[LANGUAGE DIRECTIVE: ACADEMIC ENGLISH" in en_rule
    vi_rule = tutor_language_rule("vi")
    assert "[LANGUAGE DIRECTIVE: NATURAL ACADEMIC VIETNAMESE" in vi_rule


def test_user_language_persistence_and_fsrs_bilingual_labels(tmp_path):
    db1 = Neo4jManager(
        uri="bolt://127.0.0.1:19999",
        user="neo4j",
        password="unused",
        local_data_dir=str(tmp_path),
    )
    assert db1.get_user_language("guest_01") == "vi"

    updated = db1.set_user_language("guest_01", "en")
    assert updated["user_id"] == "guest_01"
    assert updated["preferred_language"] == "en"

    # Reopen from disk to confirm durable local JSON persistence
    db2 = Neo4jManager(
        uri="bolt://127.0.0.1:19999",
        user="neo4j",
        password="unused",
        local_data_dir=str(tmp_path),
    )
    assert db2.get_user_language("guest_01") == "en"
    users = {u["user_id"]: u for u in db2.list_users()}
    assert users["guest_01"]["preferred_language"] == "en"

    # FSRS due cards expose both canonical_name (EN) and display_label (VI)
    db2.save_table_of_contents("svd.md", {"Ch2": ["2. SVD"]})
    db2.save_knowledge_graph(
        nodes=[
            {
                "canonical_name": "Singular Value Decomposition",
                "display_label": "Phân rã Giá trị Suy biến",
            }
        ],
        edges=[],
        file_name="svd.md",
        chapter_name="Ch2",
        section_title="2. SVD",
        main_entities=["Singular Value Decomposition"],
    )
    db2.mark_concept_as_learned("Singular Value Decomposition", user_id="guest_01")
    due = db2.get_due_fsrs_cards(
        "guest_01", file_name="svd.md", now_ms=9_999_999_999_999
    )
    assert len(due) >= 1
    card = due[0]
    assert card["canonical_name"] == "Singular Value Decomposition"
    assert card["display_label"] == "Phân rã Giá trị Suy biến"


def test_users_language_patch_endpoint(tmp_path):
    db = Neo4jManager(
        uri="bolt://127.0.0.1:19999",
        user="neo4j",
        password="unused",
        local_data_dir=str(tmp_path),
    )
    app = create_app()
    fake_facade = SimpleNamespace(
        set_user_language=db.set_user_language,
        list_users=db.list_users,
    )
    app.dependency_overrides[get_learning_app] = lambda: fake_facade
    try:
        client = TestClient(app)
        resp = client.patch(
            "/api/users/guest_01/language", json={"language": "en"}
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "success"
        assert body["user"]["user_id"] == "guest_01"
        assert body["user"]["preferred_language"] == "en"
        assert db.get_user_language("guest_01") == "en"
    finally:
        app.dependency_overrides.clear()


def test_teaching_beats_bilingual_title_en_and_legacy_fallback():
    short_beats = fallback_slice_markdown_beats(
        "## Định nghĩa\n\n$$A = U\\Sigma V^T$$", target_chars=3600
    )
    assert len(short_beats) == 1
    assert short_beats[0].get("title_en")

    long_md = (
        "## Phần 1\n\n" + ("Đây là phần mở đầu trực giác. " * 90) + "\n\n"
        "## Phần 2\n\n" + ("Đây là phần chứng minh công thức $x^2 + y^2 = r^2$. " * 90)
    )
    long_beats = fallback_slice_markdown_beats(long_md, target_chars=1800)
    assert len(long_beats) >= 2
    assert all(b.get("title_en") for b in long_beats)

    # explicit title_en wins in English mode
    assert (
        MultiAgentRuntime._resolve_beat_title(
            {
                "title": "Trực giác hình học",
                "title_en": "Geometric Intuition",
                "archetype": "intuition",
            },
            "en",
            1,
        )
        == "Geometric Intuition"
    )
    # Legacy accented Vietnamese beat falls back to _ARCHETYPE_EN_TITLES
    assert (
        MultiAgentRuntime._resolve_beat_title(
            {"title": "Chứng minh chi tiết", "archetype": "derivation_proof"},
            "en",
            2,
        )
        == "Step-by-Step Derivation"
    )
    # ASCII English beat title without title_en is preserved cleanly
    assert (
        MultiAgentRuntime._resolve_beat_title(
            {"title": "Matrix Rank Theorem", "archetype": "definition_formula"},
            "en",
            1,
        )
        == "Matrix Rank Theorem"
    )


def test_professor_agent_and_blackboard_english_directives():
    bb = BlackboardState(
        user_id="guest_01",
        target_file="svd.md",
        target_section="2. SVD",
        language="en",
    )
    beats = [
        {
            "beat_id": "b1",
            "title": "Trực giác SVD",
            "title_en": "SVD Intuition",
            "archetype": "intuition",
            "markdown": "Any matrix rotates and scales.",
        },
        {
            "beat_id": "b2",
            "title": "Chứng minh",
            "title_en": "Formal Proof",
            "archetype": "derivation_proof",
            "markdown": "$$M = U \\Sigma V^T$$",
        },
    ]
    meta = MultiAgentRuntime._activate_beat_on_blackboard(bb, beats, 0, "2. SVD")
    assert meta["title"] == "SVD Intuition"
    assert "Beat 1/2:" in bb.lesson_goal

    prof = ProfessorAgent()
    std_task = AgentTask(
        task_id="t_std",
        agent_name="professor",
        instruction="Teach SVD Intuition",
        metadata={"mode": "standard", "depth_mode": "deep"},
    )
    sys_std, _, _, _ = prof._prepare_prompts(std_task, bb)
    assert "[LANGUAGE DIRECTIVE: ACADEMIC ENGLISH" in sys_std

    # UI in Vietnamese, student asks multi-word question in English inside side_qa
    bb_vi = BlackboardState(
        user_id="guest_01",
        target_file="svd.md",
        target_section="2. SVD",
        language="vi",
    )
    side_task = AgentTask(
        task_id="t_side",
        agent_name="professor",
        instruction="Why does M^T M remain symmetric for any rectangular matrix?",
        metadata={"mode": "side_qa"},
    )
    sys_side, _, _, _ = prof._prepare_prompts(side_task, bb_vi)
    assert "[LANGUAGE DIRECTIVE: ACADEMIC ENGLISH" in sys_side
    assert "Got it, back to main lesson" in sys_side


def test_ambient_scratchpad_and_simulation_english_mode():
    engine = RuntimeEngine(
        graph_db=None, vector_db=None, support_agent=None, llm_service=None
    )
    res = engine.observe_student_scratchpad(
        user_id="guest_01",
        target_file="la.md",
        target_section="SVD",
        sheet_id="stu_sheet_1",
        items=[
            {
                "id": "stu_step_1",
                "op": "write_eq",
                "latex": "2+3=6",
                "source_kind": "student",
            }
        ],
        language="en",
    )
    assert res["has_error"] is True
    strike_act = next(
        a for a in res["board_actions"] if a.get("op") == "strike_out"
    )
    assert strike_act["reason"] == "Both sides do not match"

    sim_fb = _build_fallback_simulation(
        "sim_123",
        "Visual Lab: SVD",
        "SVD",
        "Adjust singular values",
        language="en",
    )
    assert '<html lang="en">' in sim_fb.html_code
    assert sim_fb.parameters[0].label == "Primary Parameter (α / Scale)"

    bb_en = BlackboardState(
        user_id="guest_01",
        target_file="svd.md",
        target_section="2. SVD",
        lesson_goal="SVD",
        language="en",
    )
    sim_agent = SimulationAgent(llm_service=None)
    agent_res = sim_agent.run(
        AgentTask(
            task_id="t_sim",
            agent_name="simulation",
            instruction="Simulate SVD",
        ),
        bb_en,
    )
    assert '<html lang="en">' in agent_res.message.metadata["simulation"]["html_code"]
    assert "Created interactive micro-lab" in agent_res.message.content
