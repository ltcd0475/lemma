"""Stage 3 unit tests: /api/project-studio/* REST routes, EN|VI propagation, WS telemetry, UIActionBus, and Agent Context + Anti-Ghostwriting."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from starlette.testclient import TestClient

from agents.professor_agent import ProfessorAgent
from api.app import create_app
from api.dependencies import get_learning_app, get_runtime_engine
from api.routes.ws import _SESSION_TELEMETRY, _merge_session_telemetry
from application.contracts import IngestDocumentRequest
from application.facade import LearningApplication
from application.ingestion_service import IngestionService
from core.i18n import has_vietnamese_diacritics
from core.schemas import AgentTask, BlackboardState, ProjectStudioTelemetry, WorkspaceTelemetrySnapshot
from database.semantic_dag import Neo4jManager
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import RuntimeEngine, SupportAgent
from runtime.protocols import build_project_studio_context, format_project_context_for_prompt, scope_telemetry_for_course
from runtime.telemetry_observer import summarize_telemetry_for_prompt
from runtime.ui_action_bus import FORBIDDEN_GHOSTWRITING_OPS, STAGE3_FORBIDDEN_PARAM_KEYS, normalize_ui_action
from tests.unit.test_stage2_services_and_persistence import (
    _InMemoryVectorStore,
    _StubDocProcessor,
    _StubLLMService,
)


class _PromptCaptureLLM(_StubLLMService):
    def __init__(self) -> None:
        super().__init__()
        self.prompts: list[str] = []
        self.queued_responses: list[str] = []

    def _record(self, messages) -> None:
        if isinstance(messages, str):
            self.prompts.append(messages)
        elif isinstance(messages, list):
            parts = []
            for m in messages:
                if isinstance(m, tuple) and len(m) >= 2:
                    parts.append(str(m[1]))
                elif hasattr(m, "content"):
                    parts.append(str(m.content))
                else:
                    parts.append(str(m))
            self.prompts.append("\n".join(parts))

    def invoke(self, messages, **kwargs):
        self._record(messages)
        if self.queued_responses:
            return SimpleNamespace(content=self.queued_responses.pop(0))
        return SimpleNamespace(
            content=json.dumps(
                {
                    "action": "answer",
                    "response": "Guided Socratic hint without writing your draft.",
                    "verified_concepts": [],
                    "visual_actions": [],
                    "board_actions": [],
                    "ui_actions": [],
                }
            )
        )

    def stream(self, messages, **kwargs):
        self._record(messages)
        if self.queued_responses:
            yield SimpleNamespace(content=self.queued_responses.pop(0))
            return
        yield SimpleNamespace(content="Guided Socratic hint without writing your draft.")


def _make_stage3_test_env(tmp_path):
    mgr = Neo4jManager.__new__(Neo4jManager)
    mgr.driver = None
    mgr.is_connected = False
    mgr.local_persist_enabled = True
    mgr._local_snapshot_path = str(tmp_path / "graph_local.json")

    vec = _InMemoryVectorStore()
    llm_svc = _PromptCaptureLLM()
    ing = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=llm_svc,
        document_processor=_StubDocProcessor(),
    )
    rt = MultiAgentRuntime(critic_enabled=False, graph_db=mgr, vector_db=vec, llm_service=llm_svc)
    support = SupportAgent(llm=llm_svc, stream_llm=llm_svc)
    engine = RuntimeEngine(multi_agent_runtime=rt, vector_db=vec, graph_db=mgr, support_agent=support, llm_service=llm_svc)
    facade = LearningApplication(
        ingestion=ing,
        runtime_engine=engine,
        vector_store=vec,
        graph_store=mgr,
    )
    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade
    app.dependency_overrides[get_runtime_engine] = lambda: engine
    return TestClient(app), facade, mgr, vec, rt, engine, llm_svc


def _seed_stem_course(client: TestClient, vec: _InMemoryVectorStore, mgr: Neo4jManager, *, language: str = "en") -> tuple[str, str, dict]:
    content = (
        "# Chapter 1: Eigenvalues and Eigenvectors\n"
        "## Characteristic Equation\n"
        "An eigenvalue lambda of square matrix A satisfies Av = lambda v for non-zero v.\n"
        "Compute eigenvalues by solving det(A - lambda I) = 0.\n\n"
        "# Chapter 2: Gradient Descent Optimization\n"
        "## Parameter Updates\n"
        "Gradient descent updates parameters via theta_{t+1} = theta_t - eta * grad L(theta_t).\n"
    )
    res = client.post(
        "/api/ingest",
        json={
            "file_name": "linear_opt.md",
            "content": content,
            "course_title": "Linear Optimization",
            "depth_choice": "deep",
            "discipline_override": "stem_theoretical",
            "user_id": "guest_01",
            "language": language,
            "async_mode": False,
        },
    )
    assert res.status_code == 200
    data = res.json()
    cid = data["course_id"]
    doc_id = data["doc_id"]

    # Ensure textbook chunks exist for dual-evidence verification
    vec.upsert_section(
        "An eigenvalue lambda of square matrix A satisfies Av = lambda v and det(A - lambda I) = 0.",
        {
            "source": doc_id,
            "section": "Characteristic Equation",
            "chapter": "Chapter 1: Eigenvalues and Eigenvectors",
            "page_number": 1,
            "seq_id": 100,
        },
        f"{doc_id}::sec_eig_test",
    )
    vec.upsert_section(
        "Gradient descent updates theta_{t+1} = theta_t - eta * grad L(theta_t).",
        {
            "source": doc_id,
            "section": "Parameter Updates",
            "chapter": "Chapter 2: Gradient Descent Optimization",
            "page_number": 2,
            "seq_id": 101,
        },
        f"{doc_id}::sec_gd_test",
    )
    mgr.save_knowledge_graph(
        nodes=[
            {"id": "c_eig", "canonical_name": "Eigenvalue", "display_label": "Eigenvalue", "type": "concept", "is_main": True},
            {"id": "c_gd", "canonical_name": "Gradient Descent", "display_label": "Gradient Descent", "type": "concept", "is_main": True},
        ],
        edges=[],
        file_name=doc_id,
        chapter_name="Chapter 1: Eigenvalues and Eigenvectors",
        section_title="Characteristic Equation",
        main_entities=["c_eig", "c_gd"],
    )

    sel = client.post(
        f"/api/courses/{cid}/project/select",
        json={
            "user_id": "guest_01",
            "selection_mode": "custom",
            "custom_title": "Spectral Analyzer Capstone",
            "custom_summary": "Build an eigenvalue analyzer.",
            "language": language,
        },
    )
    assert sel.status_code == 200
    ws_res = client.get(
        "/api/project-studio/workspaces",
        params={"user_id": "guest_01", "course_id": cid, "language": language},
    )
    assert ws_res.status_code == 200
    return cid, doc_id, ws_res.json()["workspace"]


def test_stage3_rest_all_7_routes_boundaries_anti_ghostwriting_and_stage4_404(tmp_path):
    client, facade, mgr, vec, _, _, _ = _make_stage3_test_env(tmp_path)
    with client:
        # Stage 4 & World Model must remain 404
        assert client.get("/api/code-workbench/sessions").status_code == 404
        assert client.post("/api/code-workbench/dry-run", json={"code": "print(1)"}).status_code == 404
        assert client.get("/api/world-model/state").status_code == 404
        assert client.post("/api/world-model/predict", json={}).status_code == 404

        # Validation 400 / 404 on missing/unknown course_id
        assert client.get("/api/project-studio/workspaces").status_code == 400
        assert client.get("/api/project-studio/workspaces", params={"course_id": "no_such_course"}).status_code == 404
        assert client.get("/api/project-studio/export", params={"course_id": "no_such_course"}).status_code == 404

        cid, doc_id, ws = _seed_stem_course(client, vec, mgr, language="en")
        pid = ws["project_id"]
        ms = ws["milestones"][0]
        mid = ms["milestone_id"]
        deliv = ms["deliverables"][0]
        did = deliv["deliverable_id"]

        # POST /sync (syllabus sync with spoofed force_complete ignored) and actor="tutor" -> 403
        r_sync_tutor = client.post(
            "/api/project-studio/sync",
            json={"course_id": cid, "actor": "tutor"},
        )
        assert r_sync_tutor.status_code == 403

        r_sync = client.post(
            "/api/project-studio/sync",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "milestone_id": mid,
                "status": "completed",
                "force_complete": True,
                "language": "en",
            },
        )
        assert r_sync.status_code == 200
        assert r_sync.json()["workspace"]["milestones"][0]["status"] != "completed"

        # PUT /draft boundary checks: page_number=0 accepted; -1, non-int, missing citation_id -> 422; actor="professor" -> 403
        assert (
            client.put(
                "/api/project-studio/draft",
                json={
                    "user_id": "guest_01",
                    "course_id": cid,
                    "project_id": pid,
                    "milestone_id": mid,
                    "deliverable_id": did,
                    "draft_content": "Draft",
                    "actor": "professor",
                },
            ).status_code
            == 403
        )
        r_zero = client.put(
            "/api/project-studio/draft",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "project_id": pid,
                "milestone_id": mid,
                "deliverable_id": did,
                "draft_content": "Initial draft $Av = \\lambda v$.",
                "citations": [{"citation_id": "cit_0", "source_file": "", "section_name": "Characteristic Equation", "page_number": 0, "quote": "Av = lambda v"}],
                "status": "completed",
                "is_verified": True,
                "passed": True,
                "language": "en",
            },
        )
        assert r_zero.status_code == 200
        d_json = r_zero.json()
        assert d_json["deliverable"]["deliverable_id"] == did
        assert d_json["deliverable"]["is_verified"] is False
        assert d_json["updated_at_ms"] > 0
        assert d_json["workspace"]["milestones"][0]["status"] != "completed"

        # POST /sync with chapter_name + learned_concepts preserves local draft & does not flip to completed
        r_sync_chap = client.post(
            "/api/project-studio/sync",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "chapter_name": ms["linked_chapter"],
                "learned_concepts": [],
                "status": "completed",
                "force_complete": True,
                "language": "en",
            },
        )
        assert r_sync_chap.status_code == 200
        assert r_sync_chap.json()["workspace"]["milestones"][0]["status"] != "completed"

        for bad_cit in (
            [{"citation_id": "c1", "page_number": -1}],
            [{"citation_id": "c2", "page_number": "abc"}],
            ["not_a_dict"],
            [{"source_file": "x.md", "page_number": 1}],
        ):
            r_bad = client.put(
                "/api/project-studio/draft",
                json={
                    "course_id": cid,
                    "project_id": pid,
                    "milestone_id": mid,
                    "deliverable_id": did,
                    "draft_content": "Draft",
                    "citations": bad_cit,
                },
            )
            assert r_bad.status_code == 422

        # POST /deliverables boundary checks: whitespace draft -> 400, missing deliverable_id -> 404 (no fallback!), tutor actor -> 403
        assert (
            client.post(
                "/api/project-studio/deliverables",
                json={
                    "course_id": cid,
                    "project_id": pid,
                    "milestone_id": mid,
                    "deliverable_id": did,
                    "draft_content": "   \n\t ",
                },
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/project-studio/deliverables",
                json={
                    "course_id": cid,
                    "project_id": pid,
                    "milestone_id": mid,
                    "deliverable_id": "deliv_nonexistent_999",
                    "draft_content": "Valid non-empty draft",
                },
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/project-studio/deliverables",
                json={
                    "course_id": cid,
                    "project_id": pid,
                    "milestone_id": mid,
                    "deliverable_id": did,
                    "draft_content": "Valid non-empty draft",
                    "actor": "agent",
                },
            ).status_code
            == 403
        )

        # POST /deliverables valid submission creates immutable revision
        r_sub = client.post(
            "/api/project-studio/deliverables",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "project_id": pid,
                "milestone_id": mid,
                "deliverable_id": did,
                "draft_content": "An eigenvalue lambda of square matrix A satisfies Av = lambda v and det(A - lambda I) = 0.",
                "citations": [{"citation_id": "cit_1", "source_file": doc_id, "section_name": "Characteristic Equation", "page_number": 1, "quote": "Av = lambda v"}],
                "language": "en",
            },
        )
        assert r_sub.status_code == 200
        sub_json = r_sub.json()
        assert sub_json["revision"]["version"] == 1
        assert sub_json["revision"]["draft_snapshot"].startswith("An eigenvalue")

        # POST /building-blocks & DELETE /building-blocks/{block_id}
        assert (
            client.post(
                "/api/project-studio/building-blocks",
                json={"course_id": cid, "project_id": pid, "milestone_id": mid, "kind": "note", "title": "   ", "content": "abc", "source_surface": "project"},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/project-studio/building-blocks",
                json={"course_id": cid, "project_id": pid, "milestone_id": mid, "kind": "excerpt", "title": "Title", "content": "   ", "source_surface": "reader"},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/project-studio/building-blocks",
                json={"course_id": cid, "project_id": pid, "milestone_id": "ms_missing_999", "kind": "note", "title": "Title", "content": "Body", "source_surface": "tutor"},
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/project-studio/building-blocks",
                json={"course_id": cid, "project_id": pid, "milestone_id": mid, "kind": "bad_kind", "title": "Title", "content": "Body", "source_surface": "tutor"},
            ).status_code
            == 422
        )

        r_pin = client.post(
            "/api/project-studio/building-blocks",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "project_id": pid,
                "milestone_id": mid,
                "kind": "formula",
                "title": "Characteristic Eq",
                "content": "det(A - lambda I) = 0",
                "latex": "\\det(A - \\lambda I) = 0",
                "source_surface": "scratchpad",
                "section_ref": "Characteristic Equation",
                "page_number": 1,
                "source_file": doc_id,
                "language": "en",
            },
        )
        assert r_pin.status_code == 200
        pin_json = r_pin.json()
        assert pin_json["block"]["title"] == "Characteristic Eq"
        bid = pin_json["block"]["block_id"]

        # Delete missing block -> 404; delete pinned block -> 200 with deleted_block_id
        assert (
            client.delete(
                "/api/project-studio/building-blocks/no_such_blk",
                params={"course_id": cid, "project_id": pid},
            ).status_code
            == 404
        )
        r_del = client.delete(
            f"/api/project-studio/building-blocks/{bid}",
            params={"user_id": "guest_01", "course_id": cid, "project_id": pid, "language": "en"},
        )
        assert r_del.status_code == 200
        assert r_del.json()["deleted_block_id"] == bid
        assert r_del.json()["workspace"]["building_blocks"] == []

        # GET /export supports both JSON and raw markdown
        r_exp_json = client.get(
            "/api/project-studio/export",
            params={"user_id": "guest_01", "course_id": cid, "project_id": pid, "language": "en"},
        )
        assert r_exp_json.status_code == 200
        exp_data = r_exp_json.json()
        assert "Spectral Analyzer Capstone" in exp_data["markdown"]
        assert exp_data["filename"].endswith("_portfolio.md")

        r_exp_md = client.get(
            "/api/project-studio/export",
            params={"user_id": "guest_01", "course_id": cid, "project_id": pid, "language": "en", "format": "md"},
        )
        assert r_exp_md.status_code == 200
        assert "text/markdown" in r_exp_md.headers.get("content-type", "")
        assert "Spectral Analyzer Capstone" in r_exp_md.text


def test_stage3_language_propagation_and_user_content_preservation(tmp_path):
    client, _, mgr, vec, _, _, _ = _make_stage3_test_env(tmp_path)
    with client:
        # 1. Ingest short reference doc with language="en" (JSON) -> no Vietnamese diacritics in recommend_no_project_reason / suggestions
        r_ing_en = client.post(
            "/api/ingest",
            json={
                "file_name": "short_ref_en.md",
                "content": "# Glossary\n## Terms\nShort lookup reference sheet.",
                "course_title": "Quick Ref EN",
                "user_id": "u_lang_en",
                "language": "en",
                "async_mode": False,
            },
        )
        assert r_ing_en.status_code == 200
        ing_en = r_ing_en.json()
        assert ing_en["project_state"]["recommend_no_project"] is True
        assert ing_en["project_state"]["recommend_no_project_reason"]
        assert not has_vietnamese_diacritics(ing_en["project_state"]["recommend_no_project_reason"])
        for sug in ing_en["project_state"]["suggestions"]:
            assert not has_vietnamese_diacritics(sug["title"])
            assert not has_vietnamese_diacritics(sug["summary"])

        # 2. Multipart ingest with language="en" preserves language in fast_start
        r_multi = client.post(
            "/api/ingest",
            files={"file": ("multi_en.md", b"# Chapter 1\n## Intro\nReference formula sheet.", "text/markdown")},
            data={
                "course_title": "Multi Ref EN",
                "user_id": "u_lang_en",
                "language": "en",
                "async_mode": "false",
            },
        )
        assert r_multi.status_code == 200
        assert not has_vietnamese_diacritics(r_multi.json()["project_state"]["recommend_no_project_reason"])

        # 3. Full course with custom title/summary/draft preserves user-authored fields across EN <-> VI switches
        cid, _, ws_en = _seed_stem_course(client, vec, mgr, language="en")
        ms = ws_en["milestones"][0]
        deliv = ms["deliverables"][0]
        custom_draft = "My custom bilingual proof $Av = \\lambda v$."
        assert (
            client.put(
                "/api/project-studio/draft",
                json={
                    "user_id": "guest_01",
                    "course_id": cid,
                    "project_id": ws_en["project_id"],
                    "milestone_id": ms["milestone_id"],
                    "deliverable_id": deliv["deliverable_id"],
                    "draft_content": custom_draft,
                    "language": "en",
                },
            ).status_code
            == 200
        )

        # Toggle user language & fetch courses/mode/project/workspaces in VI then back to EN
        assert client.patch("/api/users/guest_01/language", json={"language": "vi"}).status_code == 200
        r_ws_vi = client.get("/api/project-studio/workspaces", params={"user_id": "guest_01", "course_id": cid, "language": "vi"})
        assert r_ws_vi.status_code == 200
        ws_vi = r_ws_vi.json()["workspace"]
        assert ws_vi["language"] == "vi"
        assert ws_vi["title"] == "Spectral Analyzer Capstone"
        assert ws_vi["summary"] == "Build an eigenvalue analyzer."
        assert ws_vi["milestones"][0]["deliverables"][0]["draft_content"] == custom_draft

        # Explicit language="en" overrides user's VI profile across course endpoints
        r_courses_en = client.get("/api/courses", params={"user_id": "guest_01", "language": "en"})
        assert r_courses_en.status_code == 200
        r_mode_en = client.get(f"/api/courses/{cid}/mode", params={"user_id": "guest_01", "language": "en"})
        assert r_mode_en.status_code == 200
        assert r_mode_en.json()["project_state"]["workspace"]["language"] == "en"
        r_sug_en = client.post(
            f"/api/courses/{cid}/project/suggestions",
            json={"user_id": "guest_01", "refresh": True, "language": "en"},
        )
        assert r_sug_en.status_code == 200
        for sug in r_sug_en.json()["suggestions"]:
            assert not has_vietnamese_diacritics(sug["title"])


def test_ui_action_bus_hardening_and_telemetry_prompt_summary():
    # Ghostwriting ops rejected
    for bad_op in FORBIDDEN_GHOSTWRITING_OPS:
        assert normalize_ui_action({"op": bad_op, "params": {"draft_content": "hack"}}) is None

    # Mixed-case & whitespace-padded forbidden keys stripped from Stage 3 ops
    assert STAGE3_FORBIDDEN_PARAM_KEYS >= {"draft_content", "force_complete", "status", "is_verified"}
    norm_focus = normalize_ui_action(
        {
            "op": "focus_project_milestone",
            "params": {
                "milestone_id": " ms_1 ",
                "Draft_Content": "spoof",
                " force_complete ": True,
                "STATUS": "completed",
                "Is_Verified": True,
            },
        }
    )
    assert norm_focus is not None
    assert norm_focus["autonomy_tier"] == "auto_undo"
    assert norm_focus["requires_confirmation"] is False
    assert norm_focus["reversible"] is True
    assert norm_focus["params"] == {"milestone_id": "ms_1"}

    norm_pin = normalize_ui_action(
        {
            "op": "pin_project_building_block",
            "params": {"kind": " FORMULA ", "title": " Eq ", "content": " Av = lv ", "  draft_content ": "x"},
        }
    )
    assert norm_pin is not None
    assert norm_pin["params"] == {"kind": "formula", "title": "Eq", "content": "Av = lv"}

    # Global stripping of draft_content / force_complete on non-Stage3 ops
    norm_tab = normalize_ui_action(
        {
            "op": "switch_omni_tab",
            "params": {"tab": " PROJECT ", "  DRAFT_CONTENT ": "x", "Force_Complete": True},
        }
    )
    assert norm_tab is not None
    assert norm_tab["params"] == {"tab": "project"}

    # TelemetryObserver.summarize_telemetry_for_prompt surfaces project_studio when active
    snap = WorkspaceTelemetrySnapshot(
        course_id="c1",
        active_tab="project",
        project_enabled=True,
        project_title="Eigenvalue Studio",
        project_studio=ProjectStudioTelemetry(
            active_milestone_id="ms_1",
            active_milestone_status="in_progress",
            active_deliverable_id="deliv_1",
            draft_char_count=128,
            submission_count=2,
            pinned_blocks_count=3,
            unmet_criteria_count=1,
            linked_chapter="Chapter 1: Eigenvalues",
        ),
    )
    summary = summarize_telemetry_for_prompt(snap)
    assert "tab=project" in summary
    assert "project_ms=ms_1(in_progress)" in summary
    assert "deliv=deliv_1" in summary
    assert 'ms_chap="Chapter 1: Eigenvalues"' in summary
    assert "draft_chars=128" in summary
    assert "subs=2" in summary
    assert "blocks=3" in summary
    assert "unmet=1" in summary

    # Course-switch reset clears project_studio
    scoped = scope_telemetry_for_course(snap.model_dump(), "c2")
    assert scoped is not None
    assert scoped["course_id"] == "c2"
    assert scoped["project_enabled"] is False
    assert scoped["project_title"] is None
    assert scoped["project_studio"] is None


def test_ws_project_studio_telemetry_course_reset_and_ui_action_result(tmp_path):
    client, _, mgr, vec, _, _, _ = _make_stage3_test_env(tmp_path)
    _SESSION_TELEMETRY.clear()
    with client:
        with client.websocket_connect("/api/ws/session/ws_s3_test") as ws:
            conn_msg = ws.receive_json()
            assert conn_msg["type"] == "CONNECTED"
            # 1. Valid project_studio telemetry
            ws.send_json(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "course_id": "c_alpha",
                        "active_tab": "project",
                        "project_enabled": True,
                        "project_title": "Alpha Project",
                        "project_studio": {
                            "active_milestone_id": "ms_alpha",
                            "active_milestone_status": "in_progress",
                            "active_deliverable_id": "deliv_alpha",
                            "draft_char_count": 42,
                            "linked_chapter": "Chapter 1",
                        },
                    },
                }
            )
            # 2. Invalid project_studio field -> ERROR, session remains alive
            ws.send_json(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "course_id": "c_alpha",
                        "project_studio": {"draft_char_count": -5},
                    },
                }
            )
            err_msg = ws.receive_json()
            assert err_msg["type"] == "ERROR"

            # 3. Course switch via _merge_session_telemetry resets project_studio
            merged_b = _merge_session_telemetry(
                "ws_s3_test",
                {"course_id": "c_beta", "workspace_telemetry": {"course_id": "c_beta", "active_tab": "scratchpad"}},
                resolved_course_id="c_beta",
            )
            assert merged_b["course_id"] == "c_beta"
            assert merged_b.get("project_studio") is None
            assert merged_b.get("project_enabled") is False

            # 4. UI_ACTION_RESULT ACK for Stage 3 op
            ws.send_json(
                {
                    "type": "UI_ACTION_RESULT",
                    "payload": {
                        "action_id": "uia_s3_1",
                        "op": "focus_project_milestone",
                        "status": "applied",
                    },
                }
            )
            ack = ws.receive_json()
            assert ack["type"] == "UI_ACTION_RESULT_ACK"
            assert ack["payload"]["op"] == "focus_project_milestone"


def test_agents_and_runtime_project_context_anti_ghostwriting_and_legacy_fallback(tmp_path):
    client, facade, mgr, vec, rt, engine, llm_svc = _make_stage3_test_env(tmp_path)
    with client:
        cid, doc_id, ws = _seed_stem_course(client, vec, mgr, language="en")
        ms = ws["milestones"][0]
        mid = ms["milestone_id"]
        did = ms["deliverables"][0]["deliverable_id"]

        # Record a verified misconception on c_eig so ProfessorAgent / SupportAgent see :HAS_MISCONCEPTION
        mgr.mark_concept_misconception("c_eig", "Confused trace with eigenvalue", user_id="guest_01")
        # Ensure ms.required_concept_ids includes c_eig
        ps_raw = mgr.get_course_project_state(cid, user_id="guest_01")
        assert ps_raw is not None
        ps_raw["workspace"]["milestones"][0]["required_concept_ids"] = ["c_eig", "c_gd"]
        mgr.save_course_project_state(cid, ps_raw, user_id="guest_01")

        tel = {
            "course_id": cid,
            "active_tab": "project",
            "project_enabled": True,
            "project_title": "Spectral Analyzer Capstone",
            "project_studio": {
                "active_milestone_id": mid,
                "active_milestone_status": "in_progress",
                "active_deliverable_id": did,
                "draft_char_count": 30,
                "unmet_criteria_count": 2,
                "linked_chapter": ms["linked_chapter"],
            },
        }

        # 1. MultiAgentRuntime.build_blackboard populates project_context
        bb = rt.build_blackboard(
            user_id="guest_01",
            target_file=doc_id,
            target_section="Characteristic Equation",
            language="en",
            course_id=cid,
            workspace_telemetry=tel,
        )
        assert "project_context" in bb.artifacts
        assert bb.artifacts["project_context"]["project_title"] == "Spectral Analyzer Capstone"
        assert bb.artifacts["project_context"]["misconceptions"]

        # 2. ProfessorAgent injects [PROJECT STUDIO CONTEXT] and [ANTI-GHOSTWRITING RULE] across standard, side_qa, supplement
        prof = ProfessorAgent()
        for mode in ("standard", "side_qa", "supplement"):
            task = AgentTask(
                task_id=f"t_{mode}",
                agent_name="professor",
                instruction="Explain how eigenvalues connect to my milestone.",
                metadata={"mode": mode, "course_id": cid, "workspace_telemetry": tel},
            )
            sys_p, hum_p, _, _ = prof._prepare_prompts(task, bb)
            assert "[PROJECT STUDIO CONTEXT]" in hum_p
            assert "Spectral Analyzer Capstone" in hum_p
            assert "Confused trace with eigenvalue" in hum_p
            assert "ANTI-GHOSTWRITING" in sys_p.upper()
            if mode != "supplement":
                assert "focus_project_milestone" in sys_p
                assert "pin_project_building_block" in sys_p
                assert "highlight_project_criterion" in sys_p

        # 3. Cross-course isolation: Course B suppresses Course A project_context and project_studio telemetry
        bb_other = BlackboardState(
            user_id="guest_01",
            target_file="other_book.md",
            target_section="Intro",
            language="en",
            artifacts={
                "course_id": "course_other",
                "project_context": bb.artifacts["project_context"],
                "workspace_telemetry": tel,
            },
        )
        task_other = AgentTask(
            task_id="t_other",
            agent_name="professor",
            instruction="Hello",
            metadata={"mode": "standard", "course_id": "course_other", "workspace_telemetry": tel},
        )
        _, hum_other, _, _ = prof._prepare_prompts(task_other, bb_other)
        assert "Spectral Analyzer Capstone" not in hum_other
        assert "ms_1" not in hum_other

        # 4. RuntimeEngine -> SupportAgent stream_qa_action injects [PROJECT STUDIO CONTEXT] & [ANTI-GHOSTWRITING RULE]
        llm_svc.prompts.clear()
        events = list(
            engine.stream_qa_action(
                user_id="guest_01",
                query="Help me verify my eigenvalue milestone",
                action_mode="LOCAL_QA",
                target_file=doc_id,
                target_section="Characteristic Equation",
                language="en",
                course_id=cid,
                workspace_telemetry=tel,
            )
        )
        assert events
        combined_prompts = "\n".join(llm_svc.prompts)
        assert "[PROJECT STUDIO CONTEXT]" in combined_prompts
        assert "Spectral Analyzer Capstone" in combined_prompts
        assert "ANTI-GHOSTWRITING" in combined_prompts.upper()

        # 4b. RuntimeEngine.process_action -> SupportAgent.route_and_answer injects [PROJECT STUDIO CONTEXT] & [ANTI-GHOSTWRITING RULE]
        llm_svc.prompts.clear()
        ans_sync = engine.process_action(
            user_id="guest_01",
            query="Help me verify my eigenvalue milestone",
            action_mode="LOCAL_QA",
            target_file=doc_id,
            target_section="Characteristic Equation",
            language="en",
            course_id=cid,
            workspace_telemetry=tel,
        )
        assert isinstance(ans_sync, str) and ans_sync
        sync_prompts = "\n".join(llm_svc.prompts)
        assert "[PROJECT STUDIO CONTEXT]" in sync_prompts
        assert "Spectral Analyzer Capstone" in sync_prompts
        assert "ANTI-GHOSTWRITING" in sync_prompts.upper()

        # 5. Legacy SupportAgent double without project_context kwarg works via except TypeError fallback
        class _LegacySupportDouble:
            def route_and_answer(
                self,
                query,
                semantic_memory,
                recent_history,
                graph_context=None,
                macro_context="",
                micro_context="",
                allow_escalate=False,
                current_scope_tier="section",
                is_course_trunk=False,
                language="vi",
            ):
                return {"action": "answer", "response": "legacy_ok"}

        legacy_engine = RuntimeEngine(
            multi_agent_runtime=rt,
            vector_db=vec,
            graph_db=mgr,
            support_agent=_LegacySupportDouble(),
            llm_service=llm_svc,
        )
        res_legacy = legacy_engine.process_action(
            user_id="guest_01",
            query="Question",
            action_mode="LOCAL_QA",
            target_file=doc_id,
            target_section="Characteristic Equation",
            language="en",
            course_id=cid,
            workspace_telemetry=tel,
        )
        assert res_legacy == "legacy_ok"


def test_build_project_studio_context_forwards_language_and_handles_2arg_double(tmp_path):
    mgr = Neo4jManager.__new__(Neo4jManager)
    mgr.driver = None
    mgr.is_connected = False
    mgr.local_persist_enabled = True
    mgr._local_snapshot_path = str(tmp_path / "graph_local_lang.json")

    mgr.create_course("Spectral Methods", course_id="c_lang_ctx")
    mgr.save_knowledge_graph(
        nodes=[
            {"canonical_name": "Eigenvalue", "display_label": "Trị riêng", "type": "concept", "is_main": True},
            {"canonical_name": "Eigenvector", "display_label": "Vector riêng", "type": "concept", "is_main": True},
            {"canonical_name": "Gradient Descent", "display_label": "Hạ dốc gradient", "type": "concept", "is_main": True},
        ],
        edges=[],
        file_name="book.md",
        chapter_name="Chapter 1",
        section_title="1.1 Eigenvalues",
        main_entities=["Eigenvalue", "Eigenvector"],
    )
    mgr.mark_concept_misconception("Eigenvalue", "Confuses eigenvalue with determinant", user_id="u_en_ctx")
    mgr.save_course_project_state(
        "c_lang_ctx",
        {
            "course_id": "c_lang_ctx",
            "enabled": True,
            "frozen": False,
            "workspace": {
                "project_id": "p_lang_ctx",
                "title": "Spectral Analyzer EN",
                "discipline": "stem_theoretical",
                "language": "en",
                "completion_percent": 0.0,
                "active_milestone_id": "ms_1",
                "milestones": [
                    {
                        "milestone_id": "ms_1",
                        "title": "Milestone 1: Spectral Foundations",
                        "status": "in_progress",
                        "linked_chapter": "Chapter 1",
                        "linked_sections": ["1.1 Eigenvalues"],
                        "required_concept_ids": ["Eigenvalue", "Eigenvector", "Gradient Descent"],
                        "acceptance_criteria": ["Derive Av = lambda v"],
                        "deliverables": [{"deliverable_id": "d1", "title": "Proof", "draft_content": "Draft"}],
                        "revisions": [],
                    }
                ],
                "building_blocks": [],
            },
        },
        user_id="u_en_ctx",
    )

    # Even if workspace_telemetry defaults language="vi", ws.language="en" must resolve English labels
    ctx = build_project_studio_context(
        mgr,
        user_id="u_en_ctx",
        course_id="c_lang_ctx",
        workspace_telemetry={"course_id": "c_lang_ctx", "language": "vi", "active_tab": "project"},
    )
    assert ctx is not None
    rendered = format_project_context_for_prompt(ctx)
    assert "Eigenvalue: Confuses eigenvalue with determinant" in rendered
    assert "Eigenvector" in rendered
    assert "Gradient Descent" in rendered
    assert "Trị riêng" not in rendered
    assert "Vector riêng" not in rendered
    assert "Hạ dốc gradient" not in rendered

    # Minimal 2-arg graph double (no language kwarg on get_concept_readiness) falls back cleanly via TypeError
    class _TwoArgGraphDouble:
        def get_course_project_state(self, cid, user_id="guest_01"):
            return mgr.get_course_project_state(cid, user_id=user_id)

        def get_concept_readiness(self, user_id, concept_ids):
            return [
                {"concept_id": "Eigenvalue", "label": "Eigenvalue", "status": "has_misconception", "misconception_detail": "2-arg ok"},
                {"concept_id": "Eigenvector", "label": "Eigenvector", "status": "unlearned"},
            ]

    ctx_2arg = build_project_studio_context(
        _TwoArgGraphDouble(),
        user_id="u_en_ctx",
        course_id="c_lang_ctx",
    )
    assert ctx_2arg is not None
    assert ctx_2arg["misconceptions"][0]["label"] == "Eigenvalue"
    assert ctx_2arg["missing_concepts"] == ["Eigenvector"]

