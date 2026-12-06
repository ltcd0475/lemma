"""Stage 2 unit tests: REST endpoints, WebSocket telemetry/depth resolution, 2-tier pedagogy & UI Action Bus."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from starlette.testclient import TestClient

from agents.professor_agent import ProfessorAgent
from api.app import create_app
from api.dependencies import get_learning_app, get_runtime_engine
from api.routes.ws import (
    _PENDING_UI_ACTIONS,
    _SESSION_TELEMETRY,
    _deep_merge_telemetry_dict,
    _merge_session_telemetry,
)
from application.contracts import IngestDocumentRequest
from application.facade import LearningApplication
from application.ingestion_service import IngestionService
from core.schemas import AgentTask, BlackboardState
from database.document_processor import MathAwareDocumentProcessor
from database.document_router import DocumentRouter
from database.page_validator import PageBoundsValidator
from database.semantic_dag import Neo4jManager
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import RuntimeEngine, SupportAgent
from tests.unit.test_stage2_services_and_persistence import (
    _InMemoryVectorStore,
    _StubDocProcessor,
    _StubLLMService,
)


def _make_live_test_client(tmp_path, doc_processor=None):
    mgr = Neo4jManager.__new__(Neo4jManager)
    mgr.driver = None
    mgr.is_connected = False
    mgr.local_persist_enabled = True
    mgr._local_snapshot_path = str(tmp_path / "graph_local.json")

    vec = _InMemoryVectorStore()
    llm_svc = _StubLLMService()
    ing = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=llm_svc,
        document_processor=doc_processor or _StubDocProcessor(),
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
    return TestClient(app), facade, mgr, rt, engine


def test_stage2_rest_routes_ingest_mode_discipline_project_and_404_boundaries(tmp_path):
    with _make_live_test_client(tmp_path)[0] as client:
        # 1. Stage 3 Project Studio is mounted while Stage 4 / World Model boundaries remain 404
        assert client.get("/api/project-studio/workspaces").status_code == 400
        assert client.get("/api/project-studio/workspaces", params={"course_id": "unknown_c"}).status_code == 404
        assert client.post("/api/project-studio/sync", json={"course_id": "unknown_c"}).status_code == 404
        assert client.get("/api/code-workbench/sessions").status_code == 404
        assert client.post("/api/code-workbench/dry-run", json={"code": "print(1)"}).status_code == 404
        assert client.get("/api/world-model/state").status_code == 404

        # 2. Unknown course_id returns 404 on every Stage 2 /api/courses/{course_id}/* route
        for method, path, body in [
            ("get", "/api/courses/unknown_c/mode", None),
            ("post", "/api/courses/unknown_c/mode/switch", {"to_mode": "express"}),
            ("patch", "/api/courses/unknown_c/discipline", {"category": "humanities_law"}),
            ("get", "/api/courses/unknown_c/project", None),
            ("post", "/api/courses/unknown_c/project/suggestions", {"refresh": True}),
            ("post", "/api/courses/unknown_c/project/select", {"selection_mode": "none"}),
            ("post", "/api/courses/unknown_c/project/toggle", {"enabled": True}),
        ]:
            res = getattr(client, method)(path, json=body) if body is not None else getattr(client, method)(path)
            assert res.status_code == 404, f"{method.upper()} {path} returned {res.status_code}"

        # 3. POST /api/ingest validation: invalid depth_choice / discipline_override -> 400
        bad_depth = client.post(
            "/api/ingest",
            json={"file_name": "a.md", "content": "# Ch1\n## S1\nText", "depth_choice": "turbo"},
        )
        assert bad_depth.status_code == 400
        bad_disc = client.post(
            "/api/ingest",
            json={"file_name": "a.md", "content": "# Ch1\n## S1\nText", "discipline_override": "astrology"},
        )
        assert bad_disc.status_code == 400

        # 4. Valid POST /api/ingest with depth_choice="deep" & course_title
        body_text = "# Chương 1: Luật Hợp đồng\n## Giao kết hợp đồng\n" + ("Luật học điều luật án lệ hợp đồng nguyên đơn bị đơn " * 120)
        ing_res = client.post(
            "/api/ingest",
            json={
                "file_name": "contract_law.md",
                "content": body_text,
                "course_title": "Luật Dân sự",
                "depth_choice": "deep",
                "user_id": "u_api",
            },
        )
        assert ing_res.status_code == 200
        data = ing_res.json()
        assert data["status"] == "processing"
        cid = data["course_id"]
        assert cid
        assert data["course_mode"]["depth_mode"] == "deep"
        assert data["course_mode"]["discipline_profile"]["category"] == "humanities_law"
        assert len(data["project_state"]["suggestions"]) == 3

        # 5. GET /api/courses & GET /api/courses/{id}/syllabus include mode_state and project_state
        courses_res = client.get("/api/courses", params={"user_id": "u_api"})
        assert courses_res.status_code == 200
        c_row = next(c for c in courses_res.json()["courses"] if c["course_id"] == cid)
        assert c_row["mode_state"]["depth_mode"] == "deep"
        assert c_row["project_state"]["course_id"] == cid

        syl_res = client.get(f"/api/courses/{cid}/syllabus", params={"user_id": "u_api"})
        assert syl_res.status_code == 200
        assert syl_res.json()["mode_state"]["depth_mode"] == "deep"

        # 6. Switch mode deep -> express
        sw_res = client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "u_api", "to_mode": "express"})
        assert sw_res.status_code == 200
        assert sw_res.json()["switch_result"]["active_mode"] == "express"
        assert sw_res.json()["mode_state"]["depth_mode"] == "express"

        # 7. 1-tap discipline override & clear
        disc_res = client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "u_api", "category": "economics_finance"})
        assert disc_res.status_code == 200
        assert disc_res.json()["mode_state"]["discipline_override"] == "economics_finance"
        assert disc_res.json()["project_state"]["suggestions"][0]["discipline"] == "economics_finance"

        # 8. Custom project select + freeze toggle + blank validation
        bad_custom = client.post(
            f"/api/courses/{cid}/project/select",
            json={"user_id": "u_api", "selection_mode": "custom", "custom_title": "   "},
        )
        assert bad_custom.status_code == 400

        sel_res = client.post(
            f"/api/courses/{cid}/project/select",
            json={"user_id": "u_api", "selection_mode": "custom", "custom_title": "Bản ghi nhớ So sánh Luật & Kinh tế"},
        )
        assert sel_res.status_code == 200
        assert sel_res.json()["enabled"] is True
        assert sel_res.json()["workspace"]["title"] == "Bản ghi nhớ So sánh Luật & Kinh tế"

        tog_off = client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "u_api", "enabled": False})
        assert tog_off.status_code == 200
        assert tog_off.json()["enabled"] is False
        assert tog_off.json()["frozen"] is True
        assert tog_off.json()["workspace"] is not None

        tog_on = client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "u_api", "enabled": True})
        assert tog_on.status_code == 200
        assert tog_on.json()["enabled"] is True
        assert tog_on.json()["frozen"] is False

        # 9. Multipart upload with depth_choice="express" & discipline_override
        mp_res = client.post(
            "/api/ingest",
            files={"file": ("cs_notes.md", b"# Ch1\n## S1\n" + b"algorithm binary tree python " * 60, "text/markdown")},
            data={"user_id": "u_api", "course_title": "CS 101", "depth_choice": "express", "discipline_override": "computer_science"},
        )
        assert mp_res.status_code == 200
        mp_data = mp_res.json()
        assert mp_data["status"] == "processing"
        assert mp_data["course_mode"]["depth_mode"] == "express"
        assert mp_data["course_mode"]["discipline_override"] == "computer_science"


def test_ws_telemetry_null_clearing_flat_keys_and_stream_lesson_course_resolution(tmp_path):
    # 1. _deep_merge_telemetry_dict clears discipline_category & project_title on explicit None
    merged = _deep_merge_telemetry_dict(
        {"discipline_category": "humanities_law", "project_title": "Old Title", "active_tab": "scratchpad"},
        {"discipline_category": None, "project_title": None},
    )
    assert merged["discipline_category"] is None
    assert merged["project_title"] is None
    assert merged["active_tab"] == "scratchpad"

    client, facade, mgr, _, _ = _make_live_test_client(tmp_path)
    # Seed a course set to express + humanities_law
    mgr.create_course("Luật Kinh tế", course_id="c_ws_law")
    mgr.save_course_mode_state(
        "c_ws_law",
        {
            "course_id": "c_ws_law",
            "depth_mode": "express",
            "discipline_profile": {"category": "humanities_law", "sub_discipline": "Law"},
            "discipline_override": "humanities_law",
            "bg_extraction_status": "completed",
            "bg_extraction_progress": 100.0,
            "deep_ready": True,
        },
    )
    captured_reqs = []
    facade.stream_lesson = lambda req: (captured_reqs.append(req), iter([]))[1]

    with client:
        with client.websocket_connect("/api/ws/session/ws_stage2_probe") as ws:
            ws.receive_json()  # CONNECTED

            # 2. Flat WORKSPACE_TELEMETRY with only Stage 2 fields is accepted (no ERROR)
            ws.send_json({
                "type": "WORKSPACE_TELEMETRY",
                "payload": {
                    "discipline_category": "humanities_law",
                    "project_enabled": True,
                    "project_frozen": False,
                    "project_title": "Phân tích Án lệ",
                },
            })
            ws.send_json({
                "type": "WORKSPACE_TELEMETRY",
                "payload": {"discipline_category": None, "project_title": None},
            })

            # 3. STREAM_LESSON omitting depth_mode inherits course depth_mode="express" and discipline_profile
            ws.send_json({
                "type": "STREAM_LESSON",
                "payload": {
                    "user_id": "u_ws",
                    "target_file": "course::c_ws_law",
                    "target_section": "Mục 1",
                },
            })
            # Drain until stream finishes or ping_idle
            ws.send_json({"type": "PING_IDLE", "payload": {"idleSeconds": 1}})
            ws.receive_json()

    assert _SESSION_TELEMETRY.get("ws_stage2_probe", {}).get("discipline_category") is None
    assert _SESSION_TELEMETRY.get("ws_stage2_probe", {}).get("project_title") is None
    assert len(captured_reqs) == 1
    assert captured_reqs[0].step_data["depth_mode"] == "express"
    assert captured_reqs[0].step_data["discipline_profile"]["category"] == "humanities_law"
    assert captured_reqs[0].course_id == "c_ws_law"


def test_pedagogy_2tier_prompts_blackboard_refresh_and_ui_action_stream(tmp_path):
    client, _, mgr, rt, engine = _make_live_test_client(tmp_path)
    mgr.create_course("Kinh tế & Luật", course_id="c_ped")
    mgr.save_course_mode_state(
        "c_ped",
        {
            "course_id": "c_ped",
            "depth_mode": "deep",
            "discipline_profile": {"category": "humanities_law", "sub_discipline": "Law"},
            "discipline_override": "humanities_law",
        },
    )

    # 1. MultiAgentRuntime populates discipline_profile on build_blackboard and refreshes on resume
    bb = rt.build_blackboard(user_id="u1", target_file="course::c_ped", target_section="Sec 1")
    assert bb.artifacts["discipline_profile"]["category"] == "humanities_law"

    # 2. ProfessorAgent prompt adaptation + UI_ACTION protocol
    prof = ProfessorAgent()
    law_task = AgentTask(task_id="t_law", agent_name="professor", instruction="Giảng hợp đồng")
    sys_law, _, _, _ = prof._prepare_prompts(law_task, bb)
    assert "LẬP LUẬN & ĐỐI CHIẾU" in sys_law
    assert "pin_excerpt" in sys_law
    assert "set_course_discipline" in sys_law
    assert "set_course_project" in sys_law
    assert "set_depth_mode" in sys_law

    bb_cs = BlackboardState(user_id="u1", target_file="cs.md", target_section="Trees")
    bb_cs.artifacts["discipline_profile"] = {"category": "computer_science", "sub_discipline": "CS"}
    sys_cs, _, _, _ = prof._prepare_prompts(AgentTask(task_id="t_cs", agent_name="professor", instruction="Explain DFS"), bb_cs)
    assert "STEM / CODE / QUANTITATIVE" in sys_cs
    assert "trace_step" in sys_cs

    # Simulate 1-tap discipline override mid-lesson -> _load_session_and_truncate refreshes blackboard
    mgr.save_lesson_session(
        "u1",
        "course::c_ped",
        "Sec 1",
        {"session_id": "sess_ped", "status": "WAITING_SOCRATIC", "blackboard_json": bb.model_dump_json()},
    )
    mgr.save_course_mode_state(
        "c_ped",
        {
            "course_id": "c_ped",
            "depth_mode": "deep",
            "discipline_profile": {"category": "computer_science", "sub_discipline": "CS"},
            "discipline_override": "computer_science",
        },
    )
    _, refreshed_bb, _ = rt._load_session_and_truncate(
        user_id="u1",
        target_file="course::c_ped",
        target_section="Sec 1",
        language="vi",
        board_context=None,
        playhead_commit=None,
    )
    assert refreshed_bb is not None
    assert refreshed_bb.artifacts["discipline_profile"]["category"] == "computer_science"

    # 3. SupportAgent stream_answer & route_and_answer expose Stage 2 UI actions and Tier-2 pedagogy
    captured_sys = {}

    class _StreamCaptureLLM:
        def stream(self, messages, **kwargs):
            captured_sys["stream"] = messages[0][1]
            yield SimpleNamespace(
                content=(
                    'Đang chuyển sang chế độ Express và bật Project ngay. '
                    '[[UI_ACTION:{"op":"set_depth_mode","params":{"depth_mode":"express","course_id":"c_ped"},"label":"Express"}]]'
                    '[[UI_ACTION:{"op":"set_course_discipline","params":{"category":"humanities_law","course_id":"c_ped"},"label":"Luật"}]]'
                    '[[UI_ACTION:{"op":"set_course_project","params":{"enabled":true,"selection_mode":"custom","custom_title":"Án lệ 1","course_id":"c_ped"},"label":"Project"}]]'
                )
            )

        def invoke(self, messages, **kwargs):
            captured_sys["route"] = messages[0][1]
            return SimpleNamespace(
                content=json.dumps({
                    "action": "answer",
                    "response": "OK",
                    "verified_concepts": [],
                    "visual_actions": [],
                    "board_actions": [],
                    "ui_actions": [
                        {"op": "set_course_discipline", "params": {"category": "humanities_law", "course_id": "c_ped"}, "label": "Luật"}
                    ],
                })
            )

    cap_llm = _StreamCaptureLLM()
    engine.support_agent = SupportAgent(llm=cap_llm, stream_llm=cap_llm)
    qa_events = list(
        engine.stream_qa_action(
            action_mode="LOCAL_QA",
            query="Chuyển giúp em sang chế độ Express và ngành Luật",
            target_file="course::c_ped",
            target_section="Sec 2",
            user_id="u1",
            course_id="c_ped",
        )
    )
    assert "set_course_discipline" in captured_sys["stream"]
    assert "set_course_project" in captured_sys["stream"]
    assert "STEM / CODE / QUANTITATIVE" in captured_sys["stream"]

    ui_events = [e for e in qa_events if e.get("type") == "ui_action"]
    assert [u["op"] for u in ui_events] == ["set_depth_mode", "set_course_discipline", "set_course_project"]
    assert all(u["autonomy_tier"] == "auto_undo" for u in ui_events)
    assert all(u["requires_confirmation"] is False for u in ui_events)

    # Also verify route_and_answer accepts discipline_profile & exposes Stage 2 protocol
    route_res = engine.support_agent.route_and_answer(
        query="Phân tích án lệ",
        semantic_memory=[],
        recent_history=[],
        discipline_profile={"category": "humanities_law"},
    )
    assert "set_course_discipline" in captured_sys["route"]
    assert "LẬP LUẬN & ĐỐI CHIẾU" in captured_sys["route"]
    assert route_res["ui_actions"][0]["op"] == "set_course_discipline"

    # End-to-end WS CHAT_STREAM ensures Tier-1 auto_undo UI_ACTIONs are NOT placed in _PENDING_UI_ACTIONS
    _PENDING_UI_ACTIONS.clear()
    with client:
        with client.websocket_connect("/api/ws/session/ws_ui_action_bus") as ws:
            ws.receive_json()  # CONNECTED
            ws.send_json({
                "type": "CHAT_STREAM",
                "payload": {
                    "user_id": "u1",
                    "query": "Chuyển sang Express",
                    "mode": "LOCAL_QA",
                    "target_file": "course::c_ped",
                    "target_section": "Sec 2",
                    "course_id": "c_ped",
                },
            })
            received = []
            for _ in range(25):
                msg = ws.receive_json()
                received.append(msg)
                if msg.get("type") == "CHAT_STREAM_EVENT" and msg.get("payload", {}).get("kind") == "final":
                    break
    ws_ui = [m["payload"]["payload"] for m in received if m.get("type") == "CHAT_STREAM_EVENT" and m.get("payload", {}).get("kind") == "ui_action"]
    assert len(ws_ui) == 3
    assert _PENDING_UI_ACTIONS.count_session("ws_ui_action_bus") == 0


def test_patch_course_discipline_null_restores_auto_detected_profile_after_reload(tmp_path):
    client, _, mgr, _, _ = _make_live_test_client(tmp_path)
    law_content = (
        "# Chương 1: Tổng quan\n"
        "## Mục 1.1: Khái niệm\n"
        + ("hiến pháp bộ luật hợp đồng án lệ nguyên đơn bị đơn quy phạm pháp luật " * 120)
    )
    with client:
        ing_res = client.post(
            "/api/ingest",
            json={
                "file_name": "generic_doc_1.md",
                "content": law_content,
                "course_title": "Tài liệu học tập 1",
                "depth_choice": "deep",
                "user_id": "u_disc",
            },
        )
        assert ing_res.status_code == 200
        ing_data = ing_res.json()
        cid = ing_data["course_id"]
        assert ing_data["course_mode"]["discipline_profile"]["category"] == "humanities_law"

        # 1-tap override to engineering_applied
        ovr_res = client.patch(
            f"/api/courses/{cid}/discipline",
            json={"user_id": "u_disc", "category": "engineering_applied"},
        )
        assert ovr_res.status_code == 200
        assert ovr_res.json()["mode_state"]["discipline_override"] == "engineering_applied"
        assert ovr_res.json()["mode_state"]["discipline_profile"]["category"] == "engineering_applied"

    # Reload a fresh Neo4jManager + TestClient from graph_local.json and clear override with category=None
    client_reloaded, _, mgr_reloaded, _, _ = _make_live_test_client(tmp_path)
    mgr_reloaded._snapshot_lock = mgr_reloaded._get_snapshot_lock()
    mgr_reloaded._load_local_snapshot()

    with client_reloaded:
        clr_res = client_reloaded.patch(
            f"/api/courses/{cid}/discipline",
            json={"user_id": "u_disc", "category": None},
        )
        assert clr_res.status_code == 200
        clr_data = clr_res.json()
        assert clr_data["mode_state"]["discipline_override"] is None
        assert clr_data["mode_state"]["discipline_profile"]["category"] == "humanities_law"
        assert clr_data["project_state"]["suggestions"][0]["discipline"] == "humanities_law"


def _build_substantive_law_pdf_bytes() -> bytes:
    import fitz

    doc = fitz.open()
    law_en = " ".join(
        ["jurisprudence statute contract law plaintiff defendant constitution precedent legal reasoning"] * 45
    )
    law_vi = " ".join(
        ["hiến pháp bộ luật hợp đồng án lệ nguyên đơn bị đơn chế tài lập luận pháp lý"] * 45
    )
    pages_html = [
        f"<h2>Chương 1: Tổng quan</h2><p>{law_en}</p>",
        f"<p>{law_en}</p>",
        f"<h2>Chương 2: Phân tích</h2><p>{law_vi}</p>",
        f"<p>{law_vi}</p>",
    ]
    for html in pages_html:
        page = doc.new_page()
        page.insert_htmlbox((40, 40, 555, 780), html)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def test_binary_pdf_multipart_ingest_profiles_extracted_text_and_restores_auto_discipline(tmp_path):
    router = DocumentRouter(
        gemini_extractor=None,
        page_validator=PageBoundsValidator(),
        fallback_processor=MathAwareDocumentProcessor(),
    )
    pdf_bytes = _build_substantive_law_pdf_bytes()
    client, facade, _, _, _ = _make_live_test_client(tmp_path, doc_processor=router)

    with client:
        ing_res = client.post(
            "/api/ingest",
            files={"file": ("tai_lieu_1.pdf", pdf_bytes, "application/pdf")},
            data={
                "course_title": "Tài liệu học tập 1",
                "depth_choice": "deep",
                "user_id": "u_pdf",
            },
        )
        assert ing_res.status_code == 200
        ing_data = ing_res.json()
        cid = ing_data["course_id"]
        doc_id = ing_data["doc_id"]
        assert ing_data["course_mode"]["discipline_profile"]["category"] == "humanities_law"
        assert ing_data["course_mode"]["recommend_no_project"] is False
        assert len(ing_data["project_state"]["suggestions"]) == 3

        ovr_res = client.patch(
            f"/api/courses/{cid}/discipline",
            json={"user_id": "u_pdf", "category": "engineering_applied"},
        )
        assert ovr_res.status_code == 200
        assert ovr_res.json()["mode_state"]["discipline_override"] == "engineering_applied"
        assert ovr_res.json()["mode_state"]["discipline_profile"]["category"] == "engineering_applied"

        facade.ingestion.cancel_job(doc_id)

    # Reload fresh Neo4jManager + TestClient from graph_local.json and verify PATCH category=None restores humanities_law
    client_reloaded, _, mgr_reloaded, _, _ = _make_live_test_client(tmp_path, doc_processor=router)
    mgr_reloaded._snapshot_lock = mgr_reloaded._get_snapshot_lock()
    mgr_reloaded._load_local_snapshot()

    with client_reloaded:
        clr_res = client_reloaded.patch(
            f"/api/courses/{cid}/discipline",
            json={"user_id": "u_pdf", "category": None},
        )
        assert clr_res.status_code == 200
        clr_data = clr_res.json()
        assert clr_data["mode_state"]["discipline_override"] is None
        assert clr_data["mode_state"]["discipline_profile"]["category"] == "humanities_law"
        assert clr_data["project_state"]["suggestions"][0]["discipline"] == "humanities_law"


def test_binary_document_profiling_sync_ingest_vector_fallback_and_new_instance_safety(tmp_path):
    # 1. IngestionService.__new__ works safely for extracted text sample APIs
    bare_ing = IngestionService.__new__(IngestionService)
    assert bare_ing.get_extracted_text_sample("missing.pdf") == ("", 0, 0)
    stored = bare_ing._store_extracted_text_sample(
        "bare.pdf",
        [
            {
                "page_content": "[Pedagogical Context: Ch1 > S1]\n\njurisprudence statute contract law",
                "metadata": {"start_page": 1, "end_page": 4},
            }
        ],
    )
    assert stored[1] == 4
    assert stored[2] == 1
    assert bare_ing.get_extracted_text_sample("bare.pdf") == ("jurisprudence statute contract law", 4, 1)

    # 2. Sync ingest() path with binary PDF also profiles extracted text properly
    router = DocumentRouter(
        gemini_extractor=None,
        page_validator=PageBoundsValidator(),
        fallback_processor=MathAwareDocumentProcessor(),
    )
    pdf_bytes = _build_substantive_law_pdf_bytes()
    client, facade, _, _, _ = _make_live_test_client(tmp_path, doc_processor=router)
    with client:
        sync_res = client.post(
            "/api/ingest",
            files={"file": ("tai_lieu_sync.pdf", pdf_bytes, "application/pdf")},
            data={
                "course_title": "Tài liệu học tập Sync",
                "depth_choice": "deep",
                "async_mode": "false",
                "user_id": "u_sync_pdf",
            },
        )
        assert sync_res.status_code == 200
        sync_data = sync_res.json()
        assert sync_data["status"] == "success"
        assert sync_data["course_mode"]["discipline_profile"]["category"] == "humanities_law"
        assert sync_data["course_mode"]["recommend_no_project"] is False
        assert len(sync_data["project_state"]["suggestions"]) == 3

    # 3. Facade falls back to Qdrant-style get_section_exact(file_name, "") when ingestion sample is unavailable
    qdrant_like_vdb = MagicMock(spec=["get_section_exact"])
    qdrant_like_vdb.get_section_exact.return_value = [
        {
            "page_content": "",
            "metadata": {"type": "curriculum_group", "source": "qdrant_law.pdf"},
        },
        {
            "page_content": "[Pedagogical Context: Ch1 > S1]\n\n" + ("jurisprudence statute contract law plaintiff defendant " * 40),
            "metadata": {"type": "section_anchor", "source": "qdrant_law.pdf", "start_page": 1, "end_page": 2},
        },
        {
            "page_content": "[Pedagogical Context: Ch2 > S2]\n\n" + ("hiến pháp bộ luật hợp đồng án lệ nguyên đơn bị đơn " * 40),
            "metadata": {"type": "section_anchor", "source": "qdrant_law.pdf", "start_page": 3, "end_page": 4},
        },
    ]
    mock_ing = MagicMock(spec=[])
    fallback_facade = LearningApplication(
        ingestion=mock_ing,
        runtime_engine=SimpleNamespace(llm_service=None),
        vector_store=qdrant_like_vdb,
        graph_store=facade.graph_store,
    )
    resolved_txt, resolved_pages, resolved_secs = fallback_facade._resolve_document_profiling_input(
        IngestDocumentRequest(
            file_name="qdrant_law.pdf",
            content="[binary:qdrant_law.pdf]",
            file_bytes=b"%PDF-1.4",
            user_id="u_q",
        )
    )
    qdrant_like_vdb.get_section_exact.assert_called_once_with("qdrant_law.pdf", "")
    assert "jurisprudence" in resolved_txt
    assert "hiến pháp" in resolved_txt
    assert resolved_pages == 4
    assert resolved_secs == 2


def test_patch_course_discipline_missing_category_422_and_cross_course_telemetry_isolation(tmp_path):
    client, _, mgr, rt, engine = _make_live_test_client(tmp_path)
    law_content = (
        "# Chương 1: Tổng quan\n"
        "## Mục 1.1: Khái niệm\n"
        + ("hiến pháp bộ luật hợp đồng án lệ nguyên đơn bị đơn quy phạm pháp luật " * 120)
    )
    with client:
        ing_res = client.post(
            "/api/ingest",
            json={
                "file_name": "val_law.md",
                "content": law_content,
                "course_title": "Luật Kiểm thử",
                "depth_choice": "deep",
                "user_id": "u_val",
            },
        )
        assert ing_res.status_code == 200
        cid = ing_res.json()["course_id"]

        set_res = client.patch(
            f"/api/courses/{cid}/discipline",
            json={"user_id": "u_val", "category": "engineering_applied"},
        )
        assert set_res.status_code == 200
        assert set_res.json()["mode_state"]["discipline_override"] == "engineering_applied"

        # Omitting category must return HTTP 422 and NOT clear existing override
        missing_res = client.patch(
            f"/api/courses/{cid}/discipline",
            json={"user_id": "u_val"},
        )
        assert missing_res.status_code == 422

        mode_check = client.get(f"/api/courses/{cid}/mode", params={"user_id": "u_val"})
        assert mode_check.status_code == 200
        assert mode_check.json()["mode_state"]["discipline_override"] == "engineering_applied"

        # Explicit null clears override -> HTTP 200
        clear_res = client.patch(
            f"/api/courses/{cid}/discipline",
            json={"user_id": "u_val", "category": None},
        )
        assert clear_res.status_code == 200
        assert clear_res.json()["mode_state"]["discipline_override"] is None
        assert clear_res.json()["mode_state"]["discipline_profile"]["category"] == "humanities_law"

    # Cross-course _merge_session_telemetry isolation when switching course_id in same session
    sid = "sess_cross_course_iso"
    _SESSION_TELEMETRY.pop(sid, None)
    try:
        tel_a = _merge_session_telemetry(
            sid,
            {
                "course_id": "course_a",
                "workspace_telemetry": {
                    "course_id": "course_a",
                    "discipline_category": "computer_science",
                    "project_enabled": True,
                    "project_frozen": False,
                    "project_title": "Course A Project",
                },
            },
        )
        assert tel_a["course_id"] == "course_a"
        assert tel_a["discipline_category"] == "computer_science"
        assert tel_a["project_enabled"] is True
        assert tel_a["project_title"] == "Course A Project"

        # Switching to course_b without workspace_telemetry clears course-scoped fields
        tel_b = _merge_session_telemetry(sid, {"course_id": "course_b"})
        assert tel_b["course_id"] == "course_b"
        assert tel_b["discipline_category"] is None
        assert tel_b["project_enabled"] is False
        assert tel_b["project_frozen"] is False
        assert tel_b["project_title"] is None

        # Switching to course_c with partial workspace_telemetry also clears course-scoped fields
        _merge_session_telemetry(
            sid,
            {
                "course_id": "course_b",
                "workspace_telemetry": {
                    "course_id": "course_b",
                    "discipline_category": "humanities_law",
                    "project_enabled": True,
                    "project_title": "Course B Project",
                },
            },
        )
        tel_c = _merge_session_telemetry(
            sid,
            {
                "course_id": "course_c",
                "workspace_telemetry": {"active_tab": "quiz"},
            },
        )
        assert tel_c["course_id"] == "course_c"
        assert tel_c["discipline_category"] is None
        assert tel_c["project_enabled"] is False
        assert tel_c["project_title"] is None
        assert tel_c["active_tab"] == "quiz"
    finally:
        _SESSION_TELEMETRY.pop(sid, None)

    # Defense-in-depth discipline fallback isolation across Engine, Runtime & ProfessorAgent
    mgr.create_course("Empty Target Course", course_id="course_target_b")
    stale_wt = {"course_id": "course_source_a", "discipline_category": "humanities_law"}
    matching_wt = {"course_id": "course_target_b", "discipline_category": "computer_science"}

    assert (
        engine._resolve_course_discipline_profile(
            course_id="course_target_b",
            workspace_telemetry=stale_wt,
        )
        is None
    )
    assert (
        engine._resolve_course_discipline_profile(
            course_id="course_target_b",
            workspace_telemetry=matching_wt,
        )
        == {"category": "computer_science"}
    )

    assert (
        rt._resolve_discipline_profile(
            course_id="course_target_b",
            workspace_telemetry=stale_wt,
        )
        is None
    )
    assert (
        rt._resolve_discipline_profile(
            course_id="course_target_b",
            workspace_telemetry=matching_wt,
        )
        == {"category": "computer_science"}
    )

    prof = ProfessorAgent()
    bb_stale = BlackboardState(
        user_id="u_val",
        target_file="course::course_target_b",
        target_section="Sec 1",
    )
    bb_stale.artifacts["workspace_telemetry"] = stale_wt
    sys_stale, _, _, _ = prof._prepare_prompts(
        AgentTask(
            task_id="t_stale",
            agent_name="professor",
            instruction="Explain",
            metadata={"course_id": "course_target_b", "workspace_telemetry": stale_wt},
        ),
        bb_stale,
    )
    assert "Active Profile: Discipline=humanities_law" not in sys_stale

    bb_match = BlackboardState(
        user_id="u_val",
        target_file="course::course_target_b",
        target_section="Sec 1",
    )
    bb_match.artifacts["workspace_telemetry"] = matching_wt
    sys_match, _, _, _ = prof._prepare_prompts(
        AgentTask(
            task_id="t_match",
            agent_name="professor",
            instruction="Explain",
            metadata={"course_id": "course_target_b", "workspace_telemetry": matching_wt},
        ),
        bb_match,
    )
    assert "Active Profile: Discipline=computer_science" in sys_match


def test_ws_probe3_partial_telemetry_and_signal_cross_course_isolation(tmp_path):
    """Challenger Probe 3 regression: partial WORKSPACE_TELEMETRY & TELEMETRY_SIGNAL course switches must clear stale course-scoped telemetry."""
    recorded_prompts: list[str] = []

    class _PromptRecordingLLM(_StubLLMService):
        def _record(self, messages):
            if isinstance(messages, str):
                recorded_prompts.append(messages)
            elif isinstance(messages, list):
                parts = []
                for m in messages:
                    if isinstance(m, tuple) and len(m) >= 2:
                        parts.append(str(m[1]))
                    elif hasattr(m, "content"):
                        parts.append(str(m.content))
                    else:
                        parts.append(str(m))
                recorded_prompts.append("\n".join(parts))

        def invoke(self, messages, **kwargs):
            self._record(messages)
            return SimpleNamespace(content="Phản hồi kiểm thử.")

        def stream(self, messages, **kwargs):
            self._record(messages)
            yield SimpleNamespace(
                content='Giải thích ngắn gọn. [[CHECKPOINT:{"question":"Em hiểu chưa?"}]]'
            )

    mgr = Neo4jManager.__new__(Neo4jManager)
    mgr.driver = None
    mgr.is_connected = False
    mgr.local_persist_enabled = True
    mgr._local_snapshot_path = str(tmp_path / "graph_local.json")

    vec = _InMemoryVectorStore()
    rec_llm = _PromptRecordingLLM()
    ing = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=rec_llm,
        document_processor=_StubDocProcessor(),
    )
    rt = MultiAgentRuntime(critic_enabled=False, graph_db=mgr, vector_db=vec, llm_service=rec_llm)
    support = SupportAgent(llm=rec_llm, stream_llm=rec_llm)
    engine = RuntimeEngine(multi_agent_runtime=rt, vector_db=vec, graph_db=mgr, support_agent=support, llm_service=rec_llm)
    facade = LearningApplication(ingestion=ing, runtime_engine=engine, vector_store=vec, graph_store=mgr)

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade
    app.dependency_overrides[get_runtime_engine] = lambda: engine
    client = TestClient(app)

    cid_a = "course_probe3_cs"
    cid_b = "course_probe3_empty_b"
    cid_c = "course_probe3_law_c"
    cid_d = "course_probe3_sig_d"
    mgr.create_course("CS Course", course_id=cid_a)
    mgr.create_course("Empty Target Course B", course_id=cid_b)
    mgr.create_course("Law Course C", course_id=cid_c)
    mgr.save_course_mode_state(
        cid_c,
        {
            "course_id": cid_c,
            "depth_mode": "deep",
            "discipline_profile": {"category": "humanities_law", "sub_discipline": "Law"},
            "discipline_override": "humanities_law",
        },
    )
    mgr.create_course("Empty Target Course D", course_id=cid_d)

    # Seed minimal section for Course B so STREAM_LESSON & RESUME_LESSON run through ProfessorAgent
    mgr.save_table_of_contents("doc_b.md", {"Chương 1": ["Mục B1"]})
    mgr.attach_document_to_course(cid_b, "doc_b.md")
    vec.upsert_section(
        "Nội dung bài học mục B1.",
        {"source": "doc_b.md", "Chapter": "Chương 1", "Section": "Mục B1", "type": "section_anchor"},
        "doc_b_sec1",
    )

    sid = "ws_probe3_reg"
    _SESSION_TELEMETRY.pop(sid, None)
    try:
        with client:
            with client.websocket_connect(f"/api/ws/session/{sid}") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"

                # 1. Establish Course A telemetry (computer_science + CS Secret Compiler)
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_p3",
                        "workspace_telemetry": {
                            "user_id": "u_p3",
                            "course_id": cid_a,
                            "discipline_category": "computer_science",
                            "project_enabled": True,
                            "project_frozen": True,
                            "project_title": "CS Secret Compiler",
                            "active_tab": "simulation",
                        },
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 1.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                assert _SESSION_TELEMETRY[sid]["course_id"] == cid_a
                assert _SESSION_TELEMETRY[sid]["discipline_category"] == "computer_science"
                assert _SESSION_TELEMETRY[sid]["project_title"] == "CS Secret Compiler"

                # 2. Partial WORKSPACE_TELEMETRY switching course_id to Course B must clear Course A fields
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_p3",
                        "workspace_telemetry": {
                            "user_id": "u_p3",
                            "course_id": cid_b,
                            "active_tab": "scratchpad",
                        },
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 2.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"

                cached_b = _SESSION_TELEMETRY[sid]
                assert cached_b["course_id"] == cid_b
                assert cached_b["active_tab"] == "scratchpad"
                assert cached_b["discipline_category"] is None
                assert cached_b["project_enabled"] is False
                assert cached_b["project_frozen"] is False
                assert cached_b["project_title"] is None

                # 3. Subsequent CHAT_STREAM / STREAM_LESSON / RESUME_LESSON for Course B must NOT see Course A
                recorded_prompts.clear()
                ws.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "u_p3",
                        "query": "Giải thích khái niệm",
                        "mode": "LOCAL_QA",
                        "course_id": cid_b,
                        "target_file": f"course::{cid_b}",
                        "target_section": "Mục B1",
                    },
                })
                chat_events = []
                for _ in range(40):
                    ev = ws.receive_json()
                    chat_events.append(ev)
                    if ev["type"] == "ERROR":
                        pytest.fail(f"Unexpected ERROR on CHAT_STREAM: {ev}")
                    if ev["type"] == "CHAT_STREAM_EVENT" and ev["payload"].get("kind") in {"final", "error"}:
                        break
                assert any(
                    e["type"] == "CHAT_STREAM_EVENT" and e["payload"].get("kind") == "final"
                    for e in chat_events
                ), f"Expected final CHAT_STREAM_EVENT, got: {chat_events}"

                ws.send_json({
                    "type": "USER_QUESTION",
                    "payload": {
                        "user_id": "u_p3",
                        "query": "Hỏi nhanh về mục B1",
                        "mode": "LOCAL_QA",
                        "course_id": cid_b,
                        "target_file": f"course::{cid_b}",
                        "target_section": "Mục B1",
                    },
                })
                uq_resp = ws.receive_json()
                assert uq_resp["type"] == "CHAT_RESPONSE"

                ws.send_json({
                    "type": "STREAM_LESSON",
                    "payload": {
                        "user_id": "u_p3",
                        "target_file": "doc_b.md",
                        "target_section": "Mục B1",
                        "prerequisite_mode": "skip",
                        "interactive": True,
                    },
                })
                lesson_events = []
                for _ in range(40):
                    ev = ws.receive_json()
                    lesson_events.append(ev)
                    if ev["type"] == "ERROR":
                        pytest.fail(f"Unexpected ERROR on STREAM_LESSON: {ev}")
                    if ev["type"] == "LESSON_EVENT" and ev["payload"].get("kind") in {"final", "socratic_checkpoint", "error"}:
                        break
                assert any(
                    e["type"] == "LESSON_EVENT" and e["payload"].get("kind") in {"final", "socratic_checkpoint"}
                    for e in lesson_events
                ), f"Expected final/socratic_checkpoint LESSON_EVENT on STREAM_LESSON, got: {lesson_events}"

                ws.send_json({
                    "type": "RESUME_LESSON",
                    "payload": {
                        "user_id": "u_p3",
                        "target_file": "doc_b.md",
                        "target_section": "Mục B1",
                        "student_reply": "Em hiểu rồi ạ",
                    },
                })
                resume_events = []
                for _ in range(40):
                    ev = ws.receive_json()
                    resume_events.append(ev)
                    if ev["type"] == "ERROR":
                        pytest.fail(f"Unexpected ERROR on RESUME_LESSON: {ev}")
                    if ev["type"] == "LESSON_EVENT" and ev["payload"].get("kind") in {"final", "socratic_checkpoint", "error"}:
                        break
                assert any(
                    e["type"] == "LESSON_EVENT" and e["payload"].get("kind") in {"final", "socratic_checkpoint"}
                    for e in resume_events
                ), f"Expected final/socratic_checkpoint LESSON_EVENT on RESUME_LESSON, got: {resume_events}"

                assert recorded_prompts, "Expected real prompts to be recorded for Course B"
                joined_b = "\n".join(recorded_prompts)
                assert "CS Secret Compiler" not in joined_b
                assert "discipline=computer_science" not in joined_b
                assert "Active Profile: Discipline=computer_science" not in joined_b

                # 4. Flat top-level WORKSPACE_TELEMETRY with course_id switching to Course C also clears Course A/B
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_p3",
                        "course_id": cid_a,
                        "discipline_category": "computer_science",
                        "project_enabled": True,
                        "project_title": "CS Secret Compiler",
                    },
                })
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "course_id": cid_c,
                        "active_tab": "graph",
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 3.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                cached_c = _SESSION_TELEMETRY[sid]
                assert cached_c["course_id"] == cid_c
                assert cached_c["active_tab"] == "graph"
                assert cached_c["discipline_category"] is None
                assert cached_c["project_enabled"] is False
                assert cached_c["project_frozen"] is False
                assert cached_c["project_title"] is None

                # 5. Partial TELEMETRY_SIGNAL switching course_id back from Course A to Course D clears Course A fields
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_p3",
                        "workspace_telemetry": {
                            "user_id": "u_p3",
                            "course_id": cid_a,
                            "discipline_category": "computer_science",
                            "project_enabled": True,
                            "project_frozen": True,
                            "project_title": "CS Secret Compiler",
                        },
                    },
                })
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u_p3",
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": "fp_probe3_sig",
                        "target_id": "q_0",
                        "metrics": {"option_flips": 1, "total_changes": 1},
                        "workspace_telemetry": {
                            "user_id": "u_p3",
                            "course_id": cid_d,
                            "active_tab": "quiz",
                        },
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 4.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                cached_d = _SESSION_TELEMETRY[sid]
                assert cached_d["course_id"] == cid_d
                assert cached_d["active_tab"] == "quiz"
                assert cached_d["discipline_category"] is None
                assert cached_d["project_enabled"] is False
                assert cached_d["project_frozen"] is False
                assert cached_d["project_title"] is None
    finally:
        _SESSION_TELEMETRY.pop(sid, None)


def test_build_blackboard_propagates_course_id_and_isolates_stale_telemetry(tmp_path):
    mgr = Neo4jManager.__new__(Neo4jManager)
    mgr.driver = None
    mgr.is_connected = False
    mgr.local_persist_enabled = True
    mgr._local_snapshot_path = str(tmp_path / "graph_local.json")

    mgr.create_course("Empty Doc Course", course_id="c_bb_target")
    mgr.attach_document_to_course("c_bb_target", "plain_doc_b.pdf")
    rt = MultiAgentRuntime(critic_enabled=False, graph_db=mgr, vector_db=_InMemoryVectorStore())
    stale_wt = {
        "course_id": "c_bb_other",
        "discipline_category": "computer_science",
        "project_enabled": True,
        "project_title": "CS Secret Compiler",
    }

    # 1. Plain doc_id target resolves course_id via graph_db, stores bb.artifacts["course_id"], and blocks stale telemetry
    bb_doc = rt.build_blackboard(
        user_id="u_bb",
        target_file="plain_doc_b.pdf",
        target_section="Sec 1",
        workspace_telemetry=stale_wt,
    )
    assert bb_doc.artifacts.get("course_id") == "c_bb_target"
    assert "discipline_profile" not in bb_doc.artifacts

    # 2. ProfessorAgent._prepare_prompts sees active_cid from bb.artifacts["course_id"] even with plain doc_id and disc_prof=None
    prof = ProfessorAgent()
    sys_prompt, _, _, _ = prof._prepare_prompts(
        AgentTask(task_id="t_bb_iso", agent_name="professor", instruction="Explain"),
        bb_doc,
    )
    assert "Active Profile: Discipline=computer_science" not in sys_prompt

    # 3. course:: prefix and step_data["course_id"] also propagate bb.artifacts["course_id"]
    bb_virtual = rt.build_blackboard(user_id="u_bb", target_file="course::c_bb_target", target_section="Sec 1")
    assert bb_virtual.artifacts.get("course_id") == "c_bb_target"
    bb_step = rt.build_blackboard(
        user_id="u_bb",
        target_file="",
        target_section="Sec 1",
        step_data={"course_id": "c_bb_target"},
        workspace_telemetry=stale_wt,
    )
    assert bb_step.artifacts.get("course_id") == "c_bb_target"
    assert "discipline_profile" not in bb_step.artifacts


def test_ws_untagged_initial_telemetry_and_empty_wt_course_switch_isolation(tmp_path):
    """Regression: untagged initial telemetry -> tagged course switches, empty workspace_telemetry with top-level course_id, and empty nested course_id guard."""
    recorded_prompts: list[str] = []

    class _PromptRecordingLLM(_StubLLMService):
        def _record(self, messages):
            if isinstance(messages, str):
                recorded_prompts.append(messages)
            elif isinstance(messages, list):
                parts = []
                for m in messages:
                    if isinstance(m, tuple) and len(m) >= 2:
                        parts.append(str(m[1]))
                    elif hasattr(m, "content"):
                        parts.append(str(m.content))
                    else:
                        parts.append(str(m))
                recorded_prompts.append("\n".join(parts))

        def invoke(self, messages, **kwargs):
            self._record(messages)
            return SimpleNamespace(content="Phản hồi kiểm thử.")

        def stream(self, messages, **kwargs):
            self._record(messages)
            yield SimpleNamespace(
                content='Giải thích ngắn gọn. [[CHECKPOINT:{"question":"Em hiểu chưa?"}]]'
            )

    mgr = Neo4jManager.__new__(Neo4jManager)
    mgr.driver = None
    mgr.is_connected = False
    mgr.local_persist_enabled = True
    mgr._local_snapshot_path = str(tmp_path / "graph_local.json")

    vec = _InMemoryVectorStore()
    rec_llm = _PromptRecordingLLM()
    ing = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=rec_llm,
        document_processor=_StubDocProcessor(),
    )
    rt = MultiAgentRuntime(critic_enabled=False, graph_db=mgr, vector_db=vec, llm_service=rec_llm)
    support = SupportAgent(llm=rec_llm, stream_llm=rec_llm)
    engine = RuntimeEngine(multi_agent_runtime=rt, vector_db=vec, graph_db=mgr, support_agent=support, llm_service=rec_llm)
    facade = LearningApplication(ingestion=ing, runtime_engine=engine, vector_store=vec, graph_store=mgr)

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade
    app.dependency_overrides[get_runtime_engine] = lambda: engine
    client = TestClient(app)

    cid_b = "course_ut_empty_b"
    cid_c = "course_ut_law_c"
    cid_d = "course_ut_empty_wt_d"
    cid_e = "course_ut_empty_nested_cid_e"
    for cid, title in (
        (cid_b, "Empty B"),
        (cid_c, "Law C"),
        (cid_d, "Empty WT D"),
        (cid_e, "Empty Nested CID E"),
    ):
        mgr.create_course(title, course_id=cid)
    mgr.save_table_of_contents("doc_ut_b.md", {"Chương 1": ["Mục B1"]})
    mgr.attach_document_to_course(cid_b, "doc_ut_b.md")
    vec.upsert_section(
        "Nội dung bài học mục B1.",
        {"source": "doc_ut_b.md", "Chapter": "Chương 1", "Section": "Mục B1", "type": "section_anchor"},
        "doc_ut_b_sec1",
    )

    def _run_chat_and_assert_no_cs_leak(ws, target_cid: str) -> None:
        recorded_prompts.clear()
        ws.send_json({
            "type": "CHAT_STREAM",
            "payload": {
                "user_id": "u_ut",
                "query": "Giải thích mục B1",
                "mode": "LOCAL_QA",
                "course_id": target_cid,
                "target_file": f"course::{target_cid}",
                "target_section": "Mục B1",
            },
        })
        events = []
        for _ in range(40):
            ev = ws.receive_json()
            events.append(ev)
            if ev["type"] == "ERROR":
                pytest.fail(f"Unexpected ERROR on CHAT_STREAM: {ev}")
            if ev["type"] == "CHAT_STREAM_EVENT" and ev["payload"].get("kind") in {"final", "error"}:
                break
        assert any(
            e["type"] == "CHAT_STREAM_EVENT" and e["payload"].get("kind") == "final"
            for e in events
        ), f"Expected final CHAT_STREAM_EVENT, got: {events}"
        assert recorded_prompts
        joined = "\n".join(recorded_prompts)
        assert "CS Secret Compiler" not in joined
        assert "discipline=computer_science" not in joined
        assert "Active Profile: Discipline=computer_science" not in joined

    def _assert_cleared(sid: str, expected_cid: str) -> None:
        cached = _SESSION_TELEMETRY[sid]
        assert cached["course_id"] == expected_cid
        assert cached["discipline_category"] is None
        assert cached["project_enabled"] is False
        assert cached["project_frozen"] is False
        assert cached["project_title"] is None

    sids = ["ws_ut_nested", "ws_ut_flat", "ws_ut_signal", "ws_ut_inline_chat", "ws_ut_empty_wt", "ws_ut_empty_fresh"]
    for sid in sids:
        _SESSION_TELEMETRY.pop(sid, None)

    try:
        with client:
            # 1a. Untagged initial WORKSPACE_TELEMETRY -> partial nested WORKSPACE_TELEMETRY -> CHAT_STREAM
            with client.websocket_connect(f"/api/ws/session/{sids[0]}") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_ut",
                        "workspace_telemetry": {
                            "user_id": "u_ut",
                            "course_id": "",
                            "language": "vi",
                            "discipline_category": "computer_science",
                            "project_enabled": True,
                            "project_frozen": True,
                            "project_title": "CS Secret Compiler",
                            "active_tab": "simulation",
                        },
                    },
                })
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_ut",
                        "workspace_telemetry": {
                            "user_id": "u_ut",
                            "course_id": cid_b,
                            "active_tab": "scratchpad",
                        },
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 1.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                _assert_cleared(sids[0], cid_b)
                assert _SESSION_TELEMETRY[sids[0]]["active_tab"] == "scratchpad"
                assert _SESSION_TELEMETRY[sids[0]]["language"] == "vi"
                _run_chat_and_assert_no_cs_leak(ws, cid_b)

            # 1b. Untagged initial flat WORKSPACE_TELEMETRY -> partial flat WORKSPACE_TELEMETRY -> CHAT_STREAM
            with client.websocket_connect(f"/api/ws/session/{sids[1]}") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_ut",
                        "course_id": "",
                        "discipline_category": "computer_science",
                        "project_enabled": True,
                        "project_frozen": True,
                        "project_title": "CS Secret Compiler",
                    },
                })
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "course_id": cid_b,
                        "active_tab": "graph",
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 2.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                _assert_cleared(sids[1], cid_b)
                assert _SESSION_TELEMETRY[sids[1]]["active_tab"] == "graph"
                _run_chat_and_assert_no_cs_leak(ws, cid_b)

            # 1c. Untagged initial WORKSPACE_TELEMETRY -> partial TELEMETRY_SIGNAL -> CHAT_STREAM
            with client.websocket_connect(f"/api/ws/session/{sids[2]}") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_ut",
                        "workspace_telemetry": {
                            "user_id": "u_ut",
                            "course_id": "",
                            "discipline_category": "computer_science",
                            "project_enabled": True,
                            "project_frozen": True,
                            "project_title": "CS Secret Compiler",
                        },
                    },
                })
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u_ut",
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": "fp_ut_sig",
                        "target_id": "q_0",
                        "metrics": {"option_flips": 1, "total_changes": 1},
                        "workspace_telemetry": {
                            "user_id": "u_ut",
                            "course_id": cid_b,
                            "active_tab": "quiz",
                        },
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 3.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                _assert_cleared(sids[2], cid_b)
                assert _SESSION_TELEMETRY[sids[2]]["active_tab"] == "quiz"
                _run_chat_and_assert_no_cs_leak(ws, cid_b)

            # 1d. Untagged initial WORKSPACE_TELEMETRY -> CHAT_STREAM with inline partial workspace_telemetry
            #     Plus untagged -> tagged with explicit incoming discipline/project fields preserved
            with client.websocket_connect(f"/api/ws/session/{sids[3]}") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_ut",
                        "workspace_telemetry": {
                            "user_id": "u_ut",
                            "course_id": "",
                            "discipline_category": "computer_science",
                            "project_enabled": True,
                            "project_frozen": True,
                            "project_title": "CS Secret Compiler",
                        },
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 4.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                recorded_prompts.clear()
                ws.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "u_ut",
                        "query": "Giải thích inline",
                        "mode": "LOCAL_QA",
                        "course_id": cid_b,
                        "target_file": f"course::{cid_b}",
                        "target_section": "Mục B1",
                        "workspace_telemetry": {
                            "course_id": cid_b,
                            "active_tab": "scratchpad",
                        },
                    },
                })
                events = []
                for _ in range(40):
                    ev = ws.receive_json()
                    events.append(ev)
                    if ev["type"] == "ERROR":
                        pytest.fail(f"Unexpected ERROR on inline CHAT_STREAM: {ev}")
                    if ev["type"] == "CHAT_STREAM_EVENT" and ev["payload"].get("kind") in {"final", "error"}:
                        break
                assert any(
                    e["type"] == "CHAT_STREAM_EVENT" and e["payload"].get("kind") == "final"
                    for e in events
                )
                _assert_cleared(sids[3], cid_b)
                joined = "\n".join(recorded_prompts)
                assert "CS Secret Compiler" not in joined
                assert "discipline=computer_science" not in joined
                assert "Active Profile: Discipline=computer_science" not in joined

                # Transition to cid_c with explicit incoming discipline_category & project_title preserves incoming values and clears stale project_frozen
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_ut",
                        "workspace_telemetry": {
                            "user_id": "u_ut",
                            "course_id": "",
                            "discipline_category": "computer_science",
                            "project_enabled": True,
                            "project_frozen": True,
                            "project_title": "CS Secret Compiler",
                        },
                    },
                })
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_ut",
                        "workspace_telemetry": {
                            "user_id": "u_ut",
                            "course_id": cid_c,
                            "discipline_category": "humanities_law",
                            "project_enabled": True,
                            "project_title": "Law Brief",
                        },
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 5.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                cached_c = _SESSION_TELEMETRY[sids[3]]
                assert cached_c["course_id"] == cid_c
                assert cached_c["discipline_category"] == "humanities_law"
                assert cached_c["project_enabled"] is True
                assert cached_c["project_frozen"] is False
                assert cached_c["project_title"] == "Law Brief"

            # 2 & 3. Empty workspace_telemetry: {} with top-level course_id, and empty nested course_id guard
            with client.websocket_connect(f"/api/ws/session/{sids[4]}") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_ut",
                        "workspace_telemetry": {
                            "user_id": "u_ut",
                            "course_id": cid_c,
                            "discipline_category": "humanities_law",
                            "project_enabled": True,
                            "project_frozen": True,
                            "project_title": "Law Leak",
                            "active_tab": "simulation",
                        },
                    },
                })
                # Empty workspace_telemetry: {} + top-level course_id switches course and clears course-scoped fields
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "course_id": cid_d,
                        "workspace_telemetry": {},
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 6.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                _assert_cleared(sids[4], cid_d)
                assert _SESSION_TELEMETRY[sids[4]]["active_tab"] == "simulation"

                # Re-seed course-scoped fields, then send {"course_id": cid_e, "workspace_telemetry": {"course_id": "", "active_tab": "quiz"}}
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_ut",
                        "workspace_telemetry": {
                            "user_id": "u_ut",
                            "course_id": cid_c,
                            "discipline_category": "humanities_law",
                            "project_enabled": True,
                            "project_frozen": True,
                            "project_title": "Law Leak",
                        },
                    },
                })
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "course_id": cid_e,
                        "workspace_telemetry": {
                            "course_id": "",
                            "active_tab": "quiz",
                        },
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 7.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                _assert_cleared(sids[4], cid_e)
                assert _SESSION_TELEMETRY[sids[4]]["active_tab"] == "quiz"

                # Same empty nested course_id guard & empty workspace_telemetry: {} over TELEMETRY_SIGNAL
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_ut",
                        "workspace_telemetry": {
                            "user_id": "u_ut",
                            "course_id": cid_c,
                            "discipline_category": "humanities_law",
                            "project_enabled": True,
                            "project_frozen": True,
                            "project_title": "Law Leak",
                        },
                    },
                })
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u_ut",
                        "course_id": cid_d,
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": "fp_empty_wt_sig",
                        "target_id": "q_0",
                        "metrics": {"option_flips": 1, "total_changes": 1},
                        "workspace_telemetry": {},
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 8.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                _assert_cleared(sids[4], cid_d)

                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u_ut",
                        "course_id": cid_e,
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": "fp_empty_nested_cid_sig",
                        "target_id": "q_1",
                        "metrics": {"option_flips": 1, "total_changes": 1},
                        "workspace_telemetry": {
                            "course_id": "",
                            "active_tab": "quiz",
                        },
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 9.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                _assert_cleared(sids[4], cid_e)
                assert _SESSION_TELEMETRY[sids[4]]["active_tab"] == "quiz"

            # Fresh session receiving WORKSPACE_TELEMETRY with empty workspace_telemetry: {} + top-level course_id
            with client.websocket_connect(f"/api/ws/session/{sids[5]}") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "course_id": cid_d,
                        "workspace_telemetry": {},
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 10.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                _assert_cleared(sids[5], cid_d)
    finally:
        for sid in sids:
            _SESSION_TELEMETRY.pop(sid, None)


def test_ws_whitespace_course_id_does_not_shadow_fallback_or_leak(tmp_path):
    """Regression: whitespace-only course_id ('   ') must never shadow valid fallback course_id, cache '   ', or leak prior course telemetry."""
    recorded_prompts: list[str] = []

    class _PromptRecordingLLM(_StubLLMService):
        def _record(self, messages):
            if isinstance(messages, str):
                recorded_prompts.append(messages)
            elif isinstance(messages, list):
                parts = []
                for m in messages:
                    if isinstance(m, tuple) and len(m) >= 2:
                        parts.append(str(m[1]))
                    elif hasattr(m, "content"):
                        parts.append(str(m.content))
                    else:
                        parts.append(str(m))
                recorded_prompts.append("\n".join(parts))

        def invoke(self, messages, **kwargs):
            self._record(messages)
            return SimpleNamespace(content="Phản hồi kiểm thử.")

        def stream(self, messages, **kwargs):
            self._record(messages)
            yield SimpleNamespace(
                content='Giải thích ngắn gọn. [[CHECKPOINT:{"question":"Em hiểu chưa?"}]]'
            )

    mgr = Neo4jManager.__new__(Neo4jManager)
    mgr.driver = None
    mgr.is_connected = False
    mgr.local_persist_enabled = True
    mgr._local_snapshot_path = str(tmp_path / "graph_local.json")

    vec = _InMemoryVectorStore()
    rec_llm = _PromptRecordingLLM()
    ing = IngestionService(
        vector_store=vec,
        graph_store=mgr,
        llm_service=rec_llm,
        document_processor=_StubDocProcessor(),
    )
    rt = MultiAgentRuntime(critic_enabled=False, graph_db=mgr, vector_db=vec, llm_service=rec_llm)
    support = SupportAgent(llm=rec_llm, stream_llm=rec_llm)
    engine = RuntimeEngine(multi_agent_runtime=rt, vector_db=vec, graph_db=mgr, support_agent=support, llm_service=rec_llm)
    facade = LearningApplication(ingestion=ing, runtime_engine=engine, vector_store=vec, graph_store=mgr)

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade
    app.dependency_overrides[get_runtime_engine] = lambda: engine
    client = TestClient(app)

    cid_a = "course_ws_space_a"
    cid_b = "course_ws_space_b"
    mgr.create_course("Course A CS", course_id=cid_a)
    mgr.create_course("Course B Empty", course_id=cid_b)
    mgr.save_table_of_contents("doc_b.md", {"Chương 1": ["Mục B1"]})
    mgr.attach_document_to_course(cid_b, "doc_b.md")
    vec.upsert_section(
        "Nội dung bài học mục B1.",
        {"source": "doc_b.md", "Chapter": "Chương 1", "Section": "Mục B1", "type": "section_anchor"},
        "doc_b_sec1",
    )

    def _seed_course_a(ws) -> None:
        ws.send_json({
            "type": "WORKSPACE_TELEMETRY",
            "payload": {
                "user_id": "u_ws",
                "workspace_telemetry": {
                    "user_id": "u_ws",
                    "course_id": cid_a,
                    "language": "vi",
                    "discipline_category": "computer_science",
                    "project_enabled": True,
                    "project_frozen": True,
                    "project_title": "CS Secret Compiler",
                    "active_tab": "simulation",
                },
            },
        })

    def _assert_cleared(sid: str, expected_cid: str) -> None:
        cached = _SESSION_TELEMETRY[sid]
        assert cached["course_id"] == expected_cid
        assert cached["discipline_category"] is None
        assert cached["project_enabled"] is False
        assert cached["project_frozen"] is False
        assert cached["project_title"] is None

    def _assert_no_cs_leak() -> None:
        assert recorded_prompts
        joined = "\n".join(recorded_prompts)
        assert "CS Secret Compiler" not in joined
        assert "discipline=computer_science" not in joined
        assert "Active Profile: Discipline=computer_science" not in joined

    def _drain_chat_stream(ws) -> None:
        events = []
        for _ in range(40):
            ev = ws.receive_json()
            events.append(ev)
            if ev["type"] == "ERROR":
                pytest.fail(f"Unexpected ERROR on CHAT_STREAM: {ev}")
            if ev["type"] == "CHAT_STREAM_EVENT" and ev["payload"].get("kind") in {"final", "error"}:
                break
        assert any(
            e["type"] == "CHAT_STREAM_EVENT" and e["payload"].get("kind") == "final"
            for e in events
        ), f"Expected final CHAT_STREAM_EVENT, got: {events}"

    sids = [
        "ws_space_wt_top",
        "ws_space_wt_doc",
        "ws_space_sig_top",
        "ws_space_sig_untagged",
        "ws_space_chat_top",
        "ws_space_chat_doc",
    ]
    for sid in sids:
        _SESSION_TELEMETRY.pop(sid, None)

    try:
        with client:
            # 1. WORKSPACE_TELEMETRY with nested course_id="   " + top-level course_id=cid_b -> CHAT_STREAM
            with client.websocket_connect(f"/api/ws/session/{sids[0]}") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                _seed_course_a(ws)
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_ws",
                        "course_id": cid_b,
                        "workspace_telemetry": {
                            "course_id": "   ",
                            "active_tab": "quiz",
                        },
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 1.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                _assert_cleared(sids[0], cid_b)
                assert _SESSION_TELEMETRY[sids[0]]["active_tab"] == "quiz"

                recorded_prompts.clear()
                ws.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "u_ws",
                        "query": "Giải thích mục B1",
                        "mode": "LOCAL_QA",
                        "course_id": cid_b,
                        "target_file": f"course::{cid_b}",
                        "target_section": "Mục B1",
                    },
                })
                _drain_chat_stream(ws)
                _assert_no_cs_leak()

            # 2. WORKSPACE_TELEMETRY with nested course_id="   " + top-level whitespace + target_file="doc_b.md"
            with client.websocket_connect(f"/api/ws/session/{sids[1]}") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                _seed_course_a(ws)
                ws.send_json({
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "u_ws",
                        "course_id": "   ",
                        "target_file": "doc_b.md",
                        "workspace_telemetry": {
                            "course_id": "   ",
                            "active_tab": "graph",
                        },
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 2.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                _assert_cleared(sids[1], cid_b)
                assert _SESSION_TELEMETRY[sids[1]]["active_tab"] == "graph"

            # 3. TELEMETRY_SIGNAL with nested course_id="   " + top-level course_id=cid_b -> CHAT_STREAM
            with client.websocket_connect(f"/api/ws/session/{sids[2]}") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                _seed_course_a(ws)
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u_ws",
                        "course_id": cid_b,
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": "fp_ws_space_sig",
                        "target_id": "q_0",
                        "metrics": {"option_flips": 1, "total_changes": 1},
                        "workspace_telemetry": {
                            "course_id": "   ",
                            "active_tab": "quiz",
                        },
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 3.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                _assert_cleared(sids[2], cid_b)
                assert _SESSION_TELEMETRY[sids[2]]["active_tab"] == "quiz"

                recorded_prompts.clear()
                ws.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "u_ws",
                        "query": "Giải thích mục B1",
                        "mode": "LOCAL_QA",
                        "target_file": "doc_b.md",
                        "target_section": "Mục B1",
                    },
                })
                _drain_chat_stream(ws)
                _assert_no_cs_leak()

            # 4. Purely untagged TELEMETRY_SIGNAL with nested course_id="   " and empty top-level course_id=""
            #    must normalize cached course_id to "" (never "   ")
            with client.websocket_connect(f"/api/ws/session/{sids[3]}") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                ws.send_json({
                    "type": "TELEMETRY_SIGNAL",
                    "payload": {
                        "user_id": "u_ws",
                        "course_id": "",
                        "kind": "quiz_answer_hesitation",
                        "fingerprint": "fp_ws_space_untagged",
                        "target_id": "q_1",
                        "metrics": {"option_flips": 1, "total_changes": 1},
                        "workspace_telemetry": {
                            "course_id": "   ",
                            "active_tab": "quiz",
                        },
                    },
                })
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 4.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                assert _SESSION_TELEMETRY[sids[3]]["course_id"] == ""
                assert _SESSION_TELEMETRY[sids[3]]["active_tab"] == "quiz"

            # 5. CHAT_STREAM with nested course_id="   " + top-level course_id=cid_b
            with client.websocket_connect(f"/api/ws/session/{sids[4]}") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                _seed_course_a(ws)
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 5.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                recorded_prompts.clear()
                ws.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "u_ws",
                        "query": "Giải thích mục B1",
                        "mode": "LOCAL_QA",
                        "course_id": cid_b,
                        "target_file": f"course::{cid_b}",
                        "target_section": "Mục B1",
                        "workspace_telemetry": {
                            "course_id": "   ",
                            "active_tab": "quiz",
                        },
                    },
                })
                _drain_chat_stream(ws)
                _assert_cleared(sids[4], cid_b)
                assert _SESSION_TELEMETRY[sids[4]]["active_tab"] == "quiz"
                _assert_no_cs_leak()

            # 6. CHAT_STREAM with nested course_id="   " + top-level whitespace + target_file="doc_b.md"
            with client.websocket_connect(f"/api/ws/session/{sids[5]}") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                _seed_course_a(ws)
                ws.send_json({"type": "VIDEO_SEEK", "payload": {"currentTime": 6.0}})
                assert ws.receive_json()["type"] == "SYNC_ACK"
                recorded_prompts.clear()
                ws.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "u_ws",
                        "query": "Giải thích mục B1",
                        "mode": "LOCAL_QA",
                        "course_id": "   ",
                        "target_file": "doc_b.md",
                        "target_section": "Mục B1",
                        "workspace_telemetry": {
                            "course_id": "   ",
                            "active_tab": "quiz",
                        },
                    },
                })
                _drain_chat_stream(ws)
                _assert_cleared(sids[5], cid_b)
                assert _SESSION_TELEMETRY[sids[5]]["active_tab"] == "quiz"
                _assert_no_cs_leak()
    finally:
        for sid in sids:
            _SESSION_TELEMETRY.pop(sid, None)


def test_discipline_override_precedence_over_mismatched_profile(tmp_path):
    """discipline_override must take precedence over stale/mismatched discipline_profile in Engine & Runtime."""
    _, _, mgr, rt, engine = _make_live_test_client(tmp_path)
    mgr.create_course("Override Precedence Course", course_id="c_ovr_prec")
    mgr.save_course_mode_state(
        "c_ovr_prec",
        {
            "course_id": "c_ovr_prec",
            "depth_mode": "deep",
            "discipline_profile": {"category": "computer_science", "sub_discipline": "Algorithms"},
            "discipline_override": "humanities_law",
        },
    )
    eng_prof = engine._resolve_course_discipline_profile(course_id="c_ovr_prec")
    rt_prof = rt._resolve_discipline_profile(course_id="c_ovr_prec")
    assert eng_prof == {"category": "humanities_law"}
    assert rt_prof == {"category": "humanities_law"}

    # Matching override preserves full profile dict (including sub_discipline)
    mgr.save_course_mode_state(
        "c_ovr_prec",
        {
            "course_id": "c_ovr_prec",
            "depth_mode": "deep",
            "discipline_profile": {"category": "computer_science", "sub_discipline": "Algorithms"},
            "discipline_override": "computer_science",
        },
    )
    assert engine._resolve_course_discipline_profile(course_id="c_ovr_prec") == {
        "category": "computer_science",
        "sub_discipline": "Algorithms",
    }
    assert rt._resolve_discipline_profile(course_id="c_ovr_prec") == {
        "category": "computer_science",
        "sub_discipline": "Algorithms",
    }


def test_rest_chat_and_support_agent_cross_course_telemetry_isolation(tmp_path):
    """REST POST /api/chat & direct SupportAgent calls must clear/ignore mismatched course telemetry."""
    recorded_prompts: list[str] = []

    class _PromptCaptureLLM(_StubLLMService):
        def _cap(self, messages):
            if isinstance(messages, str):
                recorded_prompts.append(messages)
            elif isinstance(messages, list):
                recorded_prompts.append(
                    "\n".join(str(m[1]) if isinstance(m, tuple) and len(m) >= 2 else str(m) for m in messages)
                )

        def invoke(self, messages, **kwargs):
            self._cap(messages)
            return SimpleNamespace(content=json.dumps({"action": "answer", "response": "Đã rõ.", "ui_actions": []}))

        def stream(self, messages, **kwargs):
            self._cap(messages)
            yield SimpleNamespace(content="Giải thích ngắn gọn.")

    mgr = Neo4jManager.__new__(Neo4jManager)
    mgr.driver = None
    mgr.is_connected = False
    mgr.local_persist_enabled = True
    mgr._local_snapshot_path = str(tmp_path / "graph_local.json")

    vec = _InMemoryVectorStore()
    cap_llm = _PromptCaptureLLM()
    ing = IngestionService(vector_store=vec, graph_store=mgr, llm_service=cap_llm, document_processor=_StubDocProcessor())
    rt = MultiAgentRuntime(critic_enabled=False, graph_db=mgr, vector_db=vec, llm_service=cap_llm)
    support = SupportAgent(llm=cap_llm, stream_llm=cap_llm)
    engine = RuntimeEngine(multi_agent_runtime=rt, vector_db=vec, graph_db=mgr, support_agent=support, llm_service=cap_llm)
    facade = LearningApplication(ingestion=ing, runtime_engine=engine, vector_store=vec, graph_store=mgr)
    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade
    app.dependency_overrides[get_runtime_engine] = lambda: engine
    client = TestClient(app)

    mgr.create_course("Course A", course_id="c_src_a")
    mgr.create_course("Course B No ModeState", course_id="c_dst_b")
    mgr.save_table_of_contents("doc_dst_b.md", {"Ch1": ["Sec B1"]})
    mgr.attach_document_to_course("c_dst_b", "doc_dst_b.md")
    vec.upsert_section(
        "Nội dung bài B1.",
        {"source": "doc_dst_b.md", "Chapter": "Ch1", "Section": "Sec B1", "type": "section_anchor"},
        "doc_dst_b_s1",
    )

    stale_wt = {
        "course_id": "c_src_a",
        "discipline_category": "computer_science",
        "project_enabled": True,
        "project_frozen": True,
        "project_title": "Secret Course A Project",
        "active_tab": "quiz",
    }

    with client:
        res = client.post(
            "/api/chat",
            json={
                "user_id": "u_rest",
                "query": "Giải thích Sec B1",
                "mode": "LOCAL_QA",
                "course_id": "c_dst_b",
                "target_file": "course::c_dst_b",
                "target_section": "Sec B1",
                "workspace_telemetry": stale_wt,
            },
        )
        assert res.status_code == 200
    joined = "\n".join(recorded_prompts)
    assert "Secret Course A Project" not in joined
    assert "STEM / CODE / QUANTITATIVE" not in joined
    assert "discipline=computer_science" not in joined

    # Direct SupportAgent.stream_answer & route_and_answer also isolate mismatched telemetry
    recorded_prompts.clear()
    list(
        support.stream_answer(
            query="Explain",
            semantic_memory=[],
            recent_history=[],
            target_file="course::c_dst_b",
            course_id="c_dst_b",
            workspace_telemetry=stale_wt,
        )
    )
    stream_joined = "\n".join(recorded_prompts)
    assert "Secret Course A Project" not in stream_joined
    assert "STEM / CODE / QUANTITATIVE" not in stream_joined

    recorded_prompts.clear()
    support.route_and_answer(
        query="Explain",
        semantic_memory=[],
        recent_history=[],
        target_file="course::c_dst_b",
        course_id="c_dst_b",
        workspace_telemetry=stale_wt,
    )
    route_joined = "\n".join(recorded_prompts)
    assert "Secret Course A Project" not in route_joined
    assert "STEM / CODE / QUANTITATIVE" not in route_joined


def test_side_frame_telemetry_updates_discipline_before_prepare_task(tmp_path):
    """ask_in_side_frame & stream_ask_in_side_frame must apply fresh workspace_telemetry before _resolve_discipline_profile."""
    _, _, mgr, rt, _ = _make_live_test_client(tmp_path)
    mgr.create_course("Side Frame Telemetry Course", course_id="c_side_tel")
    # Seed active session with NO course mode_state and stale computer_science telemetry on blackboard
    bb = BlackboardState(user_id="u_side", target_file="course::c_side_tel", target_section="Sec 1")
    bb.artifacts["course_id"] = "c_side_tel"
    bb.artifacts["workspace_telemetry"] = {
        "course_id": "c_side_tel",
        "discipline_category": "computer_science",
    }
    bb.artifacts["discipline_profile"] = {"category": "computer_science"}
    mgr.save_lesson_session(
        "u_side",
        "course::c_side_tel",
        "Sec 1",
        {"session_id": "sess_side_tel", "status": "WAITING_SOCRATIC", "blackboard_json": bb.model_dump_json()},
    )

    seen_categories: list[str] = []

    def _fake_prof_run(task, blackboard):
        seen_categories.append(str((blackboard.artifacts.get("discipline_profile") or {}).get("category") or ""))
        from core.schemas import AgentMessage, AgentResult

        return AgentResult(
            task_id=task.task_id,
            agent_name="professor",
            message=AgentMessage(agent_name="professor", role="assistant", content="Trả lời nháp phụ."),
        )

    rt.agents["professor"].run = _fake_prof_run
    rt.ask_in_side_frame(
        user_id="u_side",
        target_file="course::c_side_tel",
        target_section="Sec 1",
        query="Hỏi ngoài lề một chút",
        workspace_telemetry={"course_id": "c_side_tel", "discipline_category": "humanities_law"},
    )
    assert seen_categories[-1] == "humanities_law"

    # Now test stream_ask_in_side_frame switching back to economics_finance
    seen_stream_cats: list[str] = []

    def _fake_stream_run(task, blackboard, cancel_event=None):
        seen_stream_cats.append(str((blackboard.artifacts.get("discipline_profile") or {}).get("category") or ""))
        from core.schemas import AgentMessage, AgentResult

        res = AgentResult(
            task_id=task.task_id,
            agent_name="professor",
            message=AgentMessage(agent_name="professor", role="assistant", content="Stream nháp phụ."),
        )
        yield {"type": "token_delta", "agent": "professor", "content": "Stream nháp phụ."}
        yield {"type": "_professor_result", "result": res}

    rt.agents["professor"].stream_run = _fake_stream_run
    list(
        rt.stream_ask_in_side_frame(
            user_id="u_side",
            target_file="course::c_side_tel",
            target_section="Sec 1",
            query="Hỏi tiếp về kinh tế",
            workspace_telemetry={"course_id": "c_side_tel", "discipline_category": "economics_finance"},
        )
    )
    assert seen_stream_cats[-1] == "economics_finance"


def test_ingest_json_boolean_async_mode_false_runs_synchronously(tmp_path):
    """POST /api/ingest with JSON boolean async_mode=false and depth_choice='deep' must execute synchronously."""
    client, _, _, _, _ = _make_live_test_client(tmp_path)
    body_text = "# Chương 1: Nhập môn\n## Mục 1\n" + ("Toán học đại số tuyến tính ma trận " * 40)
    with client:
        res = client.post(
            "/api/ingest",
            json={
                "file_name": "sync_bool.md",
                "content": body_text,
                "course_title": "Sync Boolean Course",
                "depth_choice": "deep",
                "async_mode": False,
                "user_id": "u_bool",
            },
        )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"
    assert data["course_mode"]["depth_mode"] == "deep"


def test_direct_side_frame_cross_course_telemetry_scoped(tmp_path, monkeypatch):
    """Direct ask_in_side_frame & stream_ask_in_side_frame (side_qa + inline_main + ui_action) must scope mismatched telemetry."""
    recorded_prompts: list[str] = []
    seen_norm_telemetry: list[dict | None] = []

    class _RecordingProfessorLLM(_StubLLMService):
        def _cap(self, messages):
            parts = []
            for m in messages:
                if isinstance(m, tuple) and len(m) >= 2:
                    parts.append(str(m[1]))
                elif hasattr(m, "content"):
                    parts.append(str(m.content))
                else:
                    parts.append(str(m))
            recorded_prompts.append("\n".join(parts))

        def invoke(self, messages, **kwargs):
            self._cap(messages)
            return SimpleNamespace(
                content='Thầy sẽ giải thích chi tiết phần này ngay bây giờ cho em nhé. [[UI_ACTION:{"op":"set_depth_mode","params":{"depth_mode":"express"}}]]'
            )

        def stream(self, messages, **kwargs):
            self._cap(messages)
            yield SimpleNamespace(
                content='Thầy sẽ giải thích chi tiết phần này ngay bây giờ cho em nhé. [[UI_ACTION:{"op":"set_depth_mode","params":{"depth_mode":"express"}}]]'
            )

    import runtime.agent_runtime as ar_mod

    orig_norm_ui = ar_mod.normalize_ui_action

    def _spy_norm_ui(action, **kwargs):
        seen_norm_telemetry.append(kwargs.get("workspace_telemetry"))
        return orig_norm_ui(action, **kwargs)

    monkeypatch.setattr(ar_mod, "normalize_ui_action", _spy_norm_ui)

    mgr = Neo4jManager.__new__(Neo4jManager)
    mgr.driver = None
    mgr.is_connected = False
    mgr.local_persist_enabled = True
    mgr._local_snapshot_path = str(tmp_path / "graph_local.json")

    vec = _InMemoryVectorStore()
    rec_llm = _RecordingProfessorLLM()
    rt = MultiAgentRuntime(critic_enabled=False, graph_db=mgr, vector_db=vec, llm_service=rec_llm)

    mgr.create_course("Target Humanities Course", course_id="c_target")
    mgr.create_course("Intruder CS Course", course_id="c_intruder")

    stale_wt = {
        "course_id": "c_intruder",
        "discipline_category": "computer_science",
        "project_enabled": True,
        "project_frozen": True,
        "project_title": "INTRUDER_PROJECT_LEAK",
        "active_tab": "quiz",
    }

    def _seed_unmapped_session(target_file: str, *, via_step_data: bool = False):
        bb = BlackboardState(user_id="u_sf", target_file=target_file, target_section="Sec 1")
        if not via_step_data:
            bb.artifacts["course_id"] = "c_target"
        bb.artifacts["workspace_telemetry"] = {
            "course_id": "c_intruder",
            "discipline_category": "computer_science",
            "project_enabled": True,
            "project_frozen": True,
            "project_title": "PERSISTED_STALE_LEAK",
            "active_tab": "notes",
        }
        sess_data = {
            "session_id": f"sess_{target_file}",
            "status": "WAITING_SOCRATIC",
            "blackboard_json": bb.model_dump_json(),
        }
        if via_step_data:
            sess_data["step_data_json"] = json.dumps({"course_id": "c_target"})
        mgr.save_lesson_session("u_sf", target_file, "Sec 1", sess_data)

    # 1. Unmapped target_file with course_id only on bb.artifacts["course_id"] — side_qa + inline_main
    _seed_unmapped_session("standalone_lesson.md", via_step_data=False)

    # Spy on ProfessorAgent.run & stream_run to inspect task.metadata & blackboard.artifacts
    captured_tasks: list[tuple[dict | None, dict | None]] = []
    orig_run = rt.agents["professor"].run
    orig_stream_run = rt.agents["professor"].stream_run

    def _spy_run(task, blackboard):
        captured_tasks.append((
            dict(task.metadata.get("workspace_telemetry")) if isinstance(task.metadata.get("workspace_telemetry"), dict) else None,
            dict(blackboard.artifacts.get("workspace_telemetry")) if isinstance(blackboard.artifacts.get("workspace_telemetry"), dict) else None,
        ))
        return orig_run(task, blackboard)

    def _spy_stream_run(task, blackboard, cancel_event=None):
        captured_tasks.append((
            dict(task.metadata.get("workspace_telemetry")) if isinstance(task.metadata.get("workspace_telemetry"), dict) else None,
            dict(blackboard.artifacts.get("workspace_telemetry")) if isinstance(blackboard.artifacts.get("workspace_telemetry"), dict) else None,
        ))
        yield from orig_stream_run(task, blackboard, cancel_event=cancel_event)

    rt.agents["professor"].run = _spy_run
    rt.agents["professor"].stream_run = _spy_stream_run

    # 1a. side_qa sync
    rt.ask_in_side_frame(
        user_id="u_sf",
        target_file="standalone_lesson.md",
        target_section="Sec 1",
        query="Ôn lại kiến thức nền chương trước",
        workspace_telemetry=stale_wt,
    )
    # 1b. inline_main sync
    rt.ask_in_side_frame(
        user_id="u_sf",
        target_file="standalone_lesson.md",
        target_section="Sec 1",
        query="Ý này nghĩa là gì thầy?",
        playhead_commit={"truncated": True, "inline_barge_in": True},
        workspace_telemetry=stale_wt,
    )
    # 1c. side_qa stream (triggers normalize_ui_action)
    list(
        rt.stream_ask_in_side_frame(
            user_id="u_sf",
            target_file="standalone_lesson.md",
            target_section="Sec 1",
            query="Nhánh phụ giải thích thêm đi ạ",
            workspace_telemetry=stale_wt,
        )
    )
    # 1d. inline_main stream (triggers normalize_ui_action)
    list(
        rt.stream_ask_in_side_frame(
            user_id="u_sf",
            target_file="standalone_lesson.md",
            target_section="Sec 1",
            query="Nói kỹ hơn chỗ này được không?",
            playhead_commit={"truncated": True, "inline_barge_in": True},
            workspace_telemetry=stale_wt,
        )
    )

    # 2. step_data_json course_id resolution on unmapped target_file (with omitted incoming telemetry -> rescopes persisted stale!)
    _seed_unmapped_session("step_json_lesson.md", via_step_data=True)
    rt.ask_in_side_frame(
        user_id="u_sf",
        target_file="step_json_lesson.md",
        target_section="Sec 1",
        query="Ý này là sao?",
        playhead_commit={"truncated": True, "inline_barge_in": True},
        workspace_telemetry=None,
    )

    # 3. course::c_target virtual target_file
    _seed_unmapped_session("course::c_target", via_step_data=False)
    list(
        rt.stream_ask_in_side_frame(
            user_id="u_sf",
            target_file="course::c_target",
            target_section="Sec 1",
            query="Giải thích thêm ở nháp phụ",
            workspace_telemetry=stale_wt,
        )
    )

    joined_prompts = "\n".join(recorded_prompts)
    assert "INTRUDER_PROJECT_LEAK" not in joined_prompts
    assert "PERSISTED_STALE_LEAK" not in joined_prompts
    assert "c_intruder" not in joined_prompts
    assert "discipline=computer_science" not in joined_prompts

    assert len(captured_tasks) >= 6
    for idx, (task_wt, bb_wt) in enumerate(captured_tasks):
        assert isinstance(bb_wt, dict), f"Missing bb_wt at call {idx}"
        assert bb_wt["course_id"] == "c_target"
        assert bb_wt["project_title"] is None
        assert bb_wt["project_enabled"] is False
        assert bb_wt["project_frozen"] is False
        assert bb_wt["discipline_category"] is None
        if task_wt is not None:
            assert task_wt["course_id"] == "c_target"
            assert task_wt["project_title"] is None
            assert task_wt["project_enabled"] is False
            assert task_wt["discipline_category"] is None

    # Verify non-course active_tab preserved on incoming stale_wt runs
    assert captured_tasks[0][0]["active_tab"] == "quiz"
    assert captured_tasks[1][0]["active_tab"] == "quiz"

    # Verify normalize_ui_action received scoped telemetry during streaming
    assert seen_norm_telemetry
    for nt in seen_norm_telemetry:
        assert isinstance(nt, dict)
        assert nt["course_id"] == "c_target"
        assert nt["project_title"] is None
        assert nt["project_enabled"] is False
        assert nt["discipline_category"] is None


def test_direct_execute_learning_and_resume_learning_telemetry_scoped(tmp_path):
    """execute_learning, resume_learning, process_action('LEARNING'), and resume_lesson must scope mismatched telemetry."""
    recorded_prompts: list[str] = []

    class _PromptCaptureLLM(_StubLLMService):
        def _cap(self, messages):
            parts = []
            for m in messages:
                if isinstance(m, tuple) and len(m) >= 2:
                    parts.append(str(m[1]))
                elif hasattr(m, "content"):
                    parts.append(str(m.content))
                else:
                    parts.append(str(m))
            recorded_prompts.append("\n".join(parts))

        def invoke(self, messages, **kwargs):
            self._cap(messages)
            return SimpleNamespace(content='Bài giảng thử nghiệm. [[CHECKPOINT:{"question":"Em hiểu phần này chưa?"}]]')

        def stream(self, messages, **kwargs):
            self._cap(messages)
            yield SimpleNamespace(content='Bài giảng thử nghiệm. [[CHECKPOINT:{"question":"Em hiểu phần này chưa?"}]]')

    mgr = Neo4jManager.__new__(Neo4jManager)
    mgr.driver = None
    mgr.is_connected = False
    mgr.local_persist_enabled = True
    mgr._local_snapshot_path = str(tmp_path / "graph_local.json")

    vec = _InMemoryVectorStore()
    cap_llm = _PromptCaptureLLM()
    rt = MultiAgentRuntime(critic_enabled=False, graph_db=mgr, vector_db=vec, llm_service=cap_llm)
    support = SupportAgent(llm=cap_llm, stream_llm=cap_llm)
    engine = RuntimeEngine(multi_agent_runtime=rt, vector_db=vec, graph_db=mgr, support_agent=support, llm_service=cap_llm)

    mgr.create_course("Target Learning Course", course_id="c_learn_tgt")
    mgr.create_course("Intruder Project Course", course_id="c_learn_intruder")
    mgr.save_table_of_contents("doc_learn.md", {"Ch1": ["Sec L1"]})
    mgr.attach_document_to_course("c_learn_tgt", "doc_learn.md")
    vec.upsert_section(
        "Nội dung mục L1.",
        {"source": "doc_learn.md", "Chapter": "Ch1", "Section": "Sec L1", "type": "section_anchor"},
        "doc_learn_s1",
    )

    stale_wt = {
        "course_id": "c_learn_intruder",
        "discipline_category": "computer_science",
        "project_enabled": True,
        "project_frozen": True,
        "project_title": "INTRUDER_LEARN_PROJECT",
        "active_tab": "board",
    }

    # 1. Direct build_blackboard & execute_learning
    three_beats = [
        {"beat_id": "b1", "title": "Beat 1", "archetype": "intuition", "markdown": "Nội dung chặng 1."},
        {"beat_id": "b2", "title": "Beat 2", "archetype": "formalism", "markdown": "Nội dung chặng 2."},
        {"beat_id": "b3", "title": "Beat 3", "archetype": "synthesis", "markdown": "Nội dung chặng 3."},
    ]
    step_payload = {
        "step_title": "Sec L1",
        "course_id": "c_learn_tgt",
        "teaching_beats": three_beats,
        "interactive_checkpoints": True,
    }
    bb = rt.build_blackboard(
        user_id="u_lrn",
        target_file="doc_learn.md",
        target_section="Sec L1",
        step_data=step_payload,
        macro_context="Nội dung mục L1.",
        workspace_telemetry=stale_wt,
    )
    assert bb.artifacts["course_id"] == "c_learn_tgt"
    assert bb.artifacts["workspace_telemetry"]["course_id"] == "c_learn_tgt"
    assert bb.artifacts["workspace_telemetry"]["project_title"] is None
    assert bb.artifacts["workspace_telemetry"]["project_enabled"] is False
    assert bb.artifacts["workspace_telemetry"]["discipline_category"] is None
    assert bb.artifacts["workspace_telemetry"]["active_tab"] == "board"

    seen_prof_wt: list[dict] = []
    orig_prof_run = rt.agents["professor"].run
    orig_prof_stream = rt.agents["professor"].stream_run

    def _spy_prof_run(task, blackboard):
        if isinstance(blackboard.artifacts.get("workspace_telemetry"), dict):
            seen_prof_wt.append(dict(blackboard.artifacts["workspace_telemetry"]))
        return orig_prof_run(task, blackboard)

    def _spy_prof_stream(task, blackboard, cancel_event=None):
        if isinstance(blackboard.artifacts.get("workspace_telemetry"), dict):
            seen_prof_wt.append(dict(blackboard.artifacts["workspace_telemetry"]))
        yield from orig_prof_stream(task, blackboard, cancel_event=cancel_event)

    rt.agents["professor"].run = _spy_prof_run
    rt.agents["professor"].stream_run = _spy_prof_stream

    list(
        rt.execute_learning(
            user_id="u_lrn",
            target_file="doc_learn.md",
            target_section="Sec L1",
            step_data=step_payload,
            macro_context="Nội dung mục L1.",
            interactive_checkpoints=True,
            workspace_telemetry=stale_wt,
        )
    )

    # 2. Direct resume_learning with mismatched incoming telemetry
    list(
        rt.resume_learning(
            user_id="u_lrn",
            target_file="doc_learn.md",
            target_section="Sec L1",
            student_reply="Em hiểu rồi ạ",
            action="continue",
            workspace_telemetry=stale_wt,
        )
    )
    saved_sess = rt.get_active_session(user_id="u_lrn", target_file="doc_learn.md", target_section="Sec L1")
    assert saved_sess is not None
    saved_bb = BlackboardState.model_validate_json(saved_sess["blackboard_json"])
    assert saved_bb.artifacts["workspace_telemetry"]["course_id"] == "c_learn_tgt"
    assert saved_bb.artifacts["workspace_telemetry"]["project_title"] is None
    assert saved_bb.artifacts["workspace_telemetry"]["project_enabled"] is False

    # 3. Via RuntimeEngine.process_action("LEARNING", ...) and RuntimeEngine.resume_lesson(...)
    list(
        engine.process_action(
            action_mode="LEARNING",
            query="",
            target_file="doc_learn.md",
            target_section="Sec L1",
            user_id="u_lrn",
            step_data=step_payload,
            workspace_telemetry=stale_wt,
        )
    )
    list(
        engine.resume_lesson(
            user_id="u_lrn",
            target_file="doc_learn.md",
            target_section="Sec L1",
            student_reply="Tiếp tục ạ",
            action="continue",
            workspace_telemetry=stale_wt,
        )
    )

    assert len(seen_prof_wt) >= 4
    for wt in seen_prof_wt:
        assert wt["course_id"] == "c_learn_tgt"
        assert wt["project_title"] is None
        assert wt["project_enabled"] is False
        assert wt["project_frozen"] is False
        assert wt["discipline_category"] is None
        assert wt["active_tab"] == "board"

    joined = "\n".join(recorded_prompts)
    assert "INTRUDER_LEARN_PROJECT" not in joined
    assert "c_learn_intruder" not in joined
    assert "discipline=computer_science" not in joined


def test_engine_side_frame_resolves_course_id_from_session_when_target_file_unmapped(tmp_path):
    """RuntimeEngine side-frame & resume_lesson must resolve course_id from active session when target_file is unmapped."""
    _, _, mgr, rt, engine = _make_live_test_client(tmp_path)

    bb = BlackboardState(user_id="u_eng_sf", target_file="unmapped_notes.md", target_section="Sec 1")
    bb.artifacts["course_id"] = "c_target"
    mgr.save_lesson_session(
        "u_eng_sf",
        "unmapped_notes.md",
        "Sec 1",
        {"session_id": "sess_unmapped", "status": "WAITING_SOCRATIC", "blackboard_json": bb.model_dump_json()},
    )

    seen_side_wt: list[dict] = []
    seen_stream_wt: list[dict] = []
    seen_resume_wt: list[dict] = []

    def _fake_ask(**kwargs):
        seen_side_wt.append(dict(kwargs.get("workspace_telemetry") or {}))
        return {"answer": "OK"}

    def _fake_stream(**kwargs):
        seen_stream_wt.append(dict(kwargs.get("workspace_telemetry") or {}))
        yield {"type": "final", "content": "OK"}

    def _fake_resume(**kwargs):
        seen_resume_wt.append(dict(kwargs.get("workspace_telemetry") or {}))
        yield {"type": "final", "content": "OK"}

    rt.ask_in_side_frame = _fake_ask
    rt.stream_ask_in_side_frame = _fake_stream
    rt.resume_learning = _fake_resume

    stale_wt = {
        "course_id": "c_intruder",
        "discipline_category": "computer_science",
        "project_enabled": True,
        "project_frozen": True,
        "project_title": "INTRUDER_SIDE_LEAK",
        "active_tab": "quiz",
    }

    engine.process_action(
        action_mode="LOCAL_QA",
        query="Giải thích thêm",
        target_file="unmapped_notes.md",
        target_section="Sec 1",
        user_id="u_eng_sf",
        course_id="",
        workspace_telemetry=stale_wt,
    )
    list(
        engine.stream_qa_action(
            action_mode="LOCAL_QA",
            query="Giải thích thêm",
            target_file="unmapped_notes.md",
            target_section="Sec 1",
            user_id="u_eng_sf",
            course_id="",
            workspace_telemetry=stale_wt,
        )
    )
    list(
        engine.resume_lesson(
            user_id="u_eng_sf",
            target_file="unmapped_notes.md",
            target_section="Sec 1",
            student_reply="Dạ vâng",
            workspace_telemetry=stale_wt,
        )
    )

    for label, captured in [
        ("ask_in_side_frame", seen_side_wt),
        ("stream_ask_in_side_frame", seen_stream_wt),
        ("resume_learning", seen_resume_wt),
    ]:
        assert len(captured) == 1, f"Expected 1 call for {label}"
        wt = captured[0]
        assert wt["course_id"] == "c_target", f"{label} got {wt}"
        assert wt["project_title"] is None
        assert wt["project_enabled"] is False
        assert wt["project_frozen"] is False
        assert wt["discipline_category"] is None
        assert wt["active_tab"] == "quiz"


def test_ws_chat_stream_stale_wt_course_id_does_not_poison_session_telemetry(tmp_path):
    """CHAT_STREAM targeting course B via target_file must override stale nested workspace_telemetry.course_id (course A)."""
    recorded_prompts: list[str] = []

    class _PromptRecordingLLM(_StubLLMService):
        def _record(self, messages):
            if isinstance(messages, str):
                recorded_prompts.append(messages)
            elif isinstance(messages, list):
                parts = []
                for m in messages:
                    if isinstance(m, tuple) and len(m) >= 2:
                        parts.append(str(m[1]))
                    elif hasattr(m, "content"):
                        parts.append(str(m.content))
                    else:
                        parts.append(str(m))
                recorded_prompts.append("\n".join(parts))

        def invoke(self, messages, **kwargs):
            self._record(messages)
            return SimpleNamespace(content="Phản hồi kiểm thử.")

        def stream(self, messages, **kwargs):
            self._record(messages)
            yield SimpleNamespace(content="Giải thích ngắn gọn.")

    mgr = Neo4jManager.__new__(Neo4jManager)
    mgr.driver = None
    mgr.is_connected = False
    mgr.local_persist_enabled = True
    mgr._local_snapshot_path = str(tmp_path / "graph_local.json")

    vec = _InMemoryVectorStore()
    rec_llm = _PromptRecordingLLM()
    ing = IngestionService(vector_store=vec, graph_store=mgr, llm_service=rec_llm, document_processor=_StubDocProcessor())
    rt = MultiAgentRuntime(critic_enabled=False, graph_db=mgr, vector_db=vec, llm_service=rec_llm)
    support = SupportAgent(llm=rec_llm, stream_llm=rec_llm)
    engine = RuntimeEngine(multi_agent_runtime=rt, vector_db=vec, graph_db=mgr, support_agent=support, llm_service=rec_llm)
    facade = LearningApplication(ingestion=ing, runtime_engine=engine, vector_store=vec, graph_store=mgr)

    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade
    app.dependency_overrides[get_runtime_engine] = lambda: engine
    client = TestClient(app)

    cid_a = "course_ws_poison_a"
    cid_b = "course_ws_poison_b"
    mgr.create_course("Course A CS", course_id=cid_a)
    mgr.create_course("Course B Target", course_id=cid_b)
    mgr.save_table_of_contents("doc_b.md", {"Chương 1": ["Mục B1"]})
    mgr.attach_document_to_course(cid_b, "doc_b.md")
    vec.upsert_section(
        "Nội dung bài học mục B1.",
        {"source": "doc_b.md", "Chapter": "Chương 1", "Section": "Mục B1", "type": "section_anchor"},
        "doc_b_sec1",
    )

    sid = "ws_stale_wt_poison"
    _SESSION_TELEMETRY.pop(sid, None)
    try:
        with client:
            with client.websocket_connect(f"/api/ws/session/{sid}") as ws:
                assert ws.receive_json()["type"] == "CONNECTED"
                ws.send_json({
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "u_ws",
                        "query": "Giải thích mục B1",
                        "mode": "LOCAL_QA",
                        "target_file": "doc_b.md",
                        "target_section": "Mục B1",
                        "workspace_telemetry": {
                            "course_id": cid_a,
                            "discipline_category": "computer_science",
                            "project_enabled": True,
                            "project_frozen": True,
                            "project_title": "CS Secret Compiler",
                            "active_tab": "quiz",
                        },
                    },
                })
                events = []
                for _ in range(40):
                    ev = ws.receive_json()
                    events.append(ev)
                    if ev["type"] == "CHAT_STREAM_EVENT" and ev["payload"].get("kind") in {"final", "error"}:
                        break
                assert any(e["type"] == "CHAT_STREAM_EVENT" and e["payload"].get("kind") == "final" for e in events)

                cached = _SESSION_TELEMETRY[sid]
                assert cached["course_id"] == cid_b
                assert cached["project_title"] is None
                assert cached["project_enabled"] is False
                assert cached["project_frozen"] is False
                assert cached["discipline_category"] is None
                assert cached["active_tab"] == "quiz"

        joined = "\n".join(recorded_prompts)
        assert "CS Secret Compiler" not in joined
        assert "discipline=computer_science" not in joined
    finally:
        _SESSION_TELEMETRY.pop(sid, None)


def test_tier5_api_regressions_guest_isolation_delete_doc_and_stale_suggestion_undo(tmp_path):
    client, facade, mgr, _, _ = _make_live_test_client(tmp_path)
    facade.vector_store.delete_source = lambda fn: [  # type: ignore[attr-defined]
        facade.vector_store.sections.pop(k)
        for k in list(facade.vector_store.sections)
        if facade.vector_store.sections[k]["metadata"].get("source") == fn
    ]
    with client:
        # 1. Ingest 2 docs into one course as "alice"
        r1 = client.post(
            "/api/ingest",
            json={
                "file_name": "api_doc_a.md",
                "content": "# Chapter Alpha\n## Alpha 1\n" + ("algorithm binary tree python " * 120),
                "course_title": "Tier5 API Course",
                "depth_choice": "deep",
                "user_id": "alice",
            },
        )
        assert r1.status_code == 200
        d1 = r1.json()
        cid = d1["course_id"]

        r2 = client.post(
            "/api/ingest",
            json={
                "file_name": "api_doc_b.md",
                "content": "# Chapter Beta\n## Beta 1\n" + ("neural network backpropagation " * 120),
                "course_id": cid,
                "depth_choice": "deep",
                "user_id": "alice",
            },
        )
        assert r2.status_code == 200

        import time
        deadline = time.time() + 5.0
        while time.time() < deadline:
            if facade.get_ingestion_status(f"course::{cid}").get("status") == "completed":
                break
            time.sleep(0.03)

        # 2. GAP-S2-01: Alice picks suggested project -> guest_01 & bob still see selection_mode="none", workspace=None
        sugg_list = d1["project_state"]["suggestions"]
        if not sugg_list:
            sugg_list = client.post(
                f"/api/courses/{cid}/project/suggestions",
                json={"user_id": "alice"},
            ).json()["suggestions"]
        sugg_id = sugg_list[0]["suggestion_id"]
        sugg_title = sugg_list[0]["title"]
        sel_alice = client.post(
            f"/api/courses/{cid}/project/select",
            json={"user_id": "alice", "selection_mode": "suggested", "suggestion_id": sugg_id},
        )
        assert sel_alice.status_code == 200
        assert sel_alice.json()["workspace"]["title"] == sugg_title

        guest_proj = client.get(f"/api/courses/{cid}/project", params={"user_id": "guest_01"})
        assert guest_proj.status_code == 200
        assert guest_proj.json()["selection_mode"] == "none"
        assert guest_proj.json()["workspace"] is None

        bob_proj = client.get(f"/api/courses/{cid}/project", params={"user_id": "bob"})
        assert bob_proj.status_code == 200
        assert bob_proj.json()["selection_mode"] == "none"
        assert bob_proj.json()["workspace"] is None

        # 3. GAP-S2-04: Switch discipline -> switch custom -> Undo back to old sugg_id succeeds (200), bogus returns 400
        assert client.patch(
            f"/api/courses/{cid}/discipline",
            json={"user_id": "alice", "category": "humanities_law"},
        ).status_code == 200
        assert client.post(
            f"/api/courses/{cid}/project/select",
            json={"user_id": "alice", "selection_mode": "custom", "custom_title": "Override Law Project"},
        ).status_code == 200
        undo_res = client.post(
            f"/api/courses/{cid}/project/select",
            json={"user_id": "alice", "selection_mode": "suggested", "suggestion_id": sugg_id},
        )
        assert undo_res.status_code == 200
        assert undo_res.json()["workspace"]["title"] == sugg_title

        bogus_res = client.post(
            f"/api/courses/{cid}/project/select",
            json={"user_id": "alice", "selection_mode": "suggested", "suggestion_id": "sug_bogus_000"},
        )
        assert bogus_res.status_code == 400

        # 4. GAP-S2-03: DELETE /api/documents/{doc_b} prunes syllabus TOC and syncs alice's milestones
        doc_b_id = r2.json()["doc_id"]
        del_res = client.delete(f"/api/documents/{doc_b_id}")
        assert del_res.status_code == 200

        syl_after = client.get(f"/api/courses/{cid}/syllabus", params={"user_id": "alice"}).json()
        assert list(syl_after["table_of_contents"].keys()) == ["Chapter Alpha"]
        alice_after = client.get(f"/api/courses/{cid}/project", params={"user_id": "alice"}).json()
        assert [m["linked_chapter"] for m in alice_after["workspace"]["milestones"]] == ["Chapter Alpha"]


