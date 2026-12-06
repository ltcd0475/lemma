"""Tier 2 Boundary, Corner-Case, Anti-Ghostwriting & Exclusion E2E Tests for Stage 3 (F1–F8, 40 tests).

Covers BVA, invalid inputs, idempotency, cross-user/course isolation, immutable revisions,
dual-evidence EvidenceGuard & SymPy failure modes, Anti-Spoiler ZPD bounds, SemanticDAG/FSRS
feedback gates, hard Anti-Ghostwriting enforcement, EN|VI custom-content preservation, and
strict World Model & Stage 4 Code Workbench exclusions.

Opaque-box contract & HTTP/WS tests only (zero imports of application.*, runtime.engine, agents.*).
"""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import time
from typing import Any, Dict, Iterator, List, Tuple, get_args
import uuid

import pytest
from pydantic import ValidationError

from core.extension_contracts import (
    CourseProjectState,
    DeliverableCitation,
    DisciplineCategory,
    ProjectBuildingBlock,
    ProjectStudioWorkspace,
    ProjectSubmissionRevision,
)
from core.i18n import has_vietnamese_diacritics, normalize_lang
from core.schemas import ProjectStudioTelemetry, UIActionOp, WorkspaceTelemetrySnapshot
from runtime.ui_action_bus import normalize_ui_action

pytestmark = [pytest.mark.e2e]

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = REPO_ROOT / "frontend" / "src"

_FORBIDDEN_WORLD_MODEL_TOKENS = (
    "g_lwm",
    "g-lwm",
    "glwm",
    "noisy_and",
    "noisy_or",
    "latent_state",
    "world_model",
)


def _make_markdown_doc(
    title: str,
    chapters: List[Tuple[str, List[Tuple[str, str]]]],
) -> str:
    _ = title
    lines: List[str] = []
    for chap_name, sections in chapters:
        lines.append(f"# {chap_name}")
        lines.append("")
        for sec_name, body in sections:
            lines.append(f"## {sec_name}")
            lines.append(body)
            lines.append("")
    return "\n".join(lines).strip() + "\n"


def _ingest_doc(
    api_client: Any,
    *,
    file_name: str,
    content: str,
    depth_choice: str = "deep",
    user_id: str = "guest_01",
    course_id: str = "",
    course_title: str = "",
    discipline_override: str | None = None,
    language: str | None = None,
    async_mode: bool = True,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "user_id": user_id,
        "file_name": file_name,
        "content": content,
        "async_mode": async_mode,
        "depth_choice": depth_choice,
    }
    if course_id:
        payload["course_id"] = course_id
    if course_title:
        payload["course_title"] = course_title
    if discipline_override is not None:
        payload["discipline_override"] = discipline_override
    if language is not None:
        payload["language"] = language
    resp = api_client.post("/api/ingest", json=payload)
    assert resp.status_code == 200, f"Ingest failed ({resp.status_code}): {resp.text}"
    return resp.json()


def _wait_bg_ready(
    api_client: Any,
    course_id: str,
    *,
    user_id: str = "guest_01",
    timeout_s: float = 15.0,
) -> Dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    last_body: Dict[str, Any] = {}
    while time.monotonic() < deadline:
        resp = api_client.get(f"/api/courses/{course_id}/mode", params={"user_id": user_id})
        if resp.status_code == 200:
            last_body = resp.json()
            ms = last_body.get("mode_state") or {}
            if ms.get("bg_extraction_status") == "completed" and ms.get("deep_ready") is True:
                return last_body
        time.sleep(0.1)
    raise AssertionError(f"Timed out waiting for background extraction on {course_id}: {last_body}")


@contextmanager
def _ws_connect(ws_url: str, session_id: str) -> Iterator[Any]:
    ws_sync = pytest.importorskip("websockets.sync.client")
    with ws_sync.connect(f"{ws_url}/api/ws/session/{session_id}", open_timeout=10, close_timeout=5) as ws:
        hello = json.loads(ws.recv(timeout=5))
        assert hello["type"] == "CONNECTED"
        yield ws


def _collect_chat_events(ws: Any, max_frames: int = 80) -> List[Dict[str, Any]]:
    collected: List[Dict[str, Any]] = []
    for _ in range(max_frames):
        frame = json.loads(ws.recv(timeout=12))
        if frame.get("type") == "ERROR":
            raise AssertionError(f"Unexpected WS ERROR frame: {frame}")
        if frame.get("type") == "CHAT_STREAM_EVENT":
            ev_payload = frame.get("payload") or {}
            collected.append(ev_payload)
            if ev_payload.get("kind") in {"final", "error"}:
                break
        elif frame.get("type") == "UI_ACTION":
            collected.append({"kind": "ui_action", "payload": frame.get("payload") or {}})
    return collected


def _extract_ui_actions(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    actions: List[Dict[str, Any]] = []
    for ev in events:
        if ev.get("kind") == "ui_action":
            inner = ev.get("payload") or {}
            if isinstance(inner, dict) and isinstance(inner.get("ui_action"), dict):
                actions.append(inner["ui_action"])
            elif isinstance(inner, dict):
                actions.append(inner)
        elif ev.get("kind") == "final":
            inner = ev.get("payload") or {}
            if isinstance(inner, dict) and isinstance(inner.get("ui_actions"), list):
                for item in inner["ui_actions"]:
                    if isinstance(item, dict):
                        actions.append(item)
    deduped: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for act in actions:
        aid = str(act.get("action_id") or "")
        if aid and aid in seen:
            continue
        if aid:
            seen.add(aid)
        deduped.append(act)
    return deduped


def _extract_workspace(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Extract ProjectStudioWorkspace dict from either CourseProjectState or direct workspace envelope."""
    if isinstance(payload.get("workspace"), dict):
        return payload["workspace"]
    if "project_id" in payload and "milestones" in payload:
        return payload
    raise AssertionError(f"Expected ProjectStudioWorkspace in response payload: {payload}")


def _activate_seeded_project(
    api_client: Any,
    course_id: str,
    *,
    user_id: str = "guest_01",
    language: str = "vi",
    custom_title: str = "Stage 3 Boundary Workspace",
    custom_summary: str = "Boundary verification summary",
) -> Dict[str, Any]:
    sel = api_client.post(
        f"/api/courses/{course_id}/project/select",
        json={
            "user_id": user_id,
            "selection_mode": "custom",
            "custom_title": custom_title,
            "custom_summary": custom_summary,
            "language": language,
        },
    )
    assert sel.status_code == 200, f"Project select failed ({sel.status_code}): {sel.text}"
    ws_resp = api_client.get(
        "/api/project-studio/workspaces",
        params={"user_id": user_id, "course_id": course_id, "language": language},
    )
    assert ws_resp.status_code == 200, f"GET /workspaces failed ({ws_resp.status_code}): {ws_resp.text}"
    return _extract_workspace(ws_resp.json())


def _first_milestone_and_deliverable(workspace: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    milestones = workspace.get("milestones") or []
    assert len(milestones) >= 1, f"Expected >= 1 milestone in workspace: {workspace}"
    ms = milestones[0]
    deliverables = ms.get("deliverables") or []
    assert len(deliverables) >= 1, f"Expected >= 1 deliverable in milestone: {ms}"
    return ms, deliverables[0]


def _collect_keys_and_strings(obj: Any) -> Tuple[List[str], List[str]]:
    keys: List[str] = []
    strings: List[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            keys.append(str(k).lower())
            sub_k, sub_s = _collect_keys_and_strings(v)
            keys.extend(sub_k)
            strings.extend(sub_s)
    elif isinstance(obj, list):
        for item in obj:
            sub_k, sub_s = _collect_keys_and_strings(item)
            keys.extend(sub_k)
            strings.extend(sub_s)
    elif isinstance(obj, str):
        strings.append(obj.lower())
    return keys, strings


# ==============================================================================
# F1 Boundaries: Workspace Sync, 404s, Telemetry Isolation & Cross-User (5 tests)
# ==============================================================================


def test_t2_s3_f1_01_unknown_course_project_milestone_returns_404_never_500(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    r_get = api_client.get(
        "/api/project-studio/workspaces",
        params={"user_id": "guest_01", "course_id": "course_missing_999"},
    )
    assert r_get.status_code == 404

    r_sync = api_client.post(
        "/api/project-studio/sync",
        json={"user_id": "guest_01", "course_id": "course_missing_999"},
    )
    assert r_sync.status_code == 404

    r_draft_bad_proj = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": "proj_missing_999",
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Some valid draft text.",
        },
    )
    assert r_draft_bad_proj.status_code == 404

    r_draft_bad_ms = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": "ms_missing_999",
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Some valid draft text.",
        },
    )
    assert r_draft_bad_ms.status_code == 404

    r_submit_bad_ms = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": "ms_missing_999",
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Eigenvalue satisfies $Av = \\lambda v$.",
        },
    )
    assert r_submit_bad_ms.status_code == 404


def test_t2_s3_f1_02_repeated_post_sync_is_idempotent_without_duplicates(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    draft_text = "Idempotent draft $Av = \\lambda v$"
    r_draft = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": draft_text,
        },
    )
    assert r_draft.status_code == 200

    r_pin = api_client.post(
        "/api/project-studio/building-blocks",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "kind": "formula",
            "title": "Characteristic Eq",
            "content": "det(A - lambda I) = 0",
            "latex": "\\det(A - \\lambda I) = 0",
            "source_surface": "scratchpad",
        },
    )
    assert r_pin.status_code == 200

    baseline_ids = [m["milestone_id"] for m in ws["milestones"]]
    for _ in range(3):
        r_sync = api_client.post(
            "/api/project-studio/sync",
            json={"user_id": "guest_01", "course_id": cid, "language": "vi"},
        )
        assert r_sync.status_code == 200

    after_ws = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    assert [m["milestone_id"] for m in after_ws["milestones"]] == baseline_ids
    assert len(after_ws.get("building_blocks") or []) == 1
    assert after_ws["milestones"][0]["deliverables"][0]["draft_content"] == draft_text


def test_t2_s3_f1_03_ws_course_switch_resets_project_studio_telemetry_to_none(
    api_client: Any,
    ws_url: str,
    e2e_backend: Any,
) -> None:
    seed = e2e_backend.seeded_data
    cid_a = seed["course_id"]
    ws_a = _activate_seeded_project(api_client, cid_a, custom_title="Course A Alpha Studio")
    ms_a, deliv_a = _first_milestone_and_deliverable(ws_a)

    doc_b = _make_markdown_doc(
        "Course B Economics",
        [("Chapter 1: Supply Demand", [("Section 1.1: Equilibrium", "Market equilibrium price clears demand.")])],
    )
    ing_b = _ingest_doc(
        api_client,
        file_name=f"f1_course_b_{uuid.uuid4().hex[:6]}.md",
        content=doc_b,
        depth_choice="express",
        course_title="Course B Isolated",
        discipline_override="economics_finance",
    )
    cid_b = ing_b["course_id"]

    with _ws_connect(ws_url, f"t2_s3_f1_03_{uuid.uuid4().hex[:8]}") as ws:
        # 1. Establish Course A telemetry with active project_studio state
        ws.send(
            json.dumps(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "guest_01",
                        "workspace_telemetry": {
                            "course_id": cid_a,
                            "active_tab": "project",
                            "project_enabled": True,
                            "project_title": "Course A Alpha Studio",
                            "project_studio": {
                                "active_milestone_id": ms_a["milestone_id"],
                                "active_milestone_status": ms_a["status"],
                                "active_deliverable_id": deliv_a["deliverable_id"],
                                "draft_char_count": 120,
                                "submission_count": 1,
                                "pinned_blocks_count": 2,
                                "unmet_criteria_count": 1,
                                "linked_chapter": "Chapter 1: Foundations",
                            },
                        },
                    },
                }
            )
        )

        # 2. Switch to Course B without project_studio telemetry -> stale Course A project_studio must reset
        e2e_backend.reset_llm()
        ws.send(
            json.dumps(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "guest_01",
                        "workspace_telemetry": {
                            "course_id": cid_b,
                            "active_tab": "scratchpad",
                            "project_enabled": False,
                        },
                    },
                }
            )
        )
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Giải thích cân bằng cung cầu",
                        "mode": "LOCAL_QA",
                        "target_file": ing_b["doc_id"],
                        "target_section": "Section 1.1: Equilibrium",
                        "course_id": cid_b,
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        assert any(ev.get("kind") == "final" for ev in events)

    recorded = "\n".join(e2e_backend.get_recorded_prompts())
    assert "Course A Alpha Studio" not in recorded
    assert ms_a["milestone_id"] not in recorded
    assert deliv_a["deliverable_id"] not in recorded


def test_t2_s3_f1_04_ws_invalid_project_studio_telemetry_emits_error_keeps_session_alive(
    ws_url: str,
    e2e_backend: Any,
) -> None:
    seed = e2e_backend.seeded_data
    with _ws_connect(ws_url, f"t2_s3_f1_04_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "guest_01",
                        "workspace_telemetry": {
                            "course_id": seed["course_id"],
                            "active_tab": "project",
                            "project_studio": {
                                "draft_char_count": -5,
                                "submission_count": "not_an_int",
                                "pinned_blocks_count": -1,
                                "unmet_criteria_count": -3,
                            },
                        },
                    },
                }
            )
        )
        err_frame = json.loads(ws.recv(timeout=5))
        assert err_frame.get("type") == "ERROR"
        assert "WORKSPACE_TELEMETRY" in str((err_frame.get("payload") or {}).get("error") or "")

        # Session must stay alive for subsequent CHAT_STREAM
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Kiểm tra session còn sống sau lỗi project_studio telemetry",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        assert any(ev.get("kind") == "final" for ev in events)


def test_t2_s3_f1_05_cross_user_workspace_isolation_guest01_vs_e2e_en(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    ws_guest = _activate_seeded_project(
        api_client,
        cid,
        user_id="guest_01",
        language="vi",
        custom_title="Guest01 Private Project",
    )
    ms, deliv = _first_milestone_and_deliverable(ws_guest)
    api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws_guest["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "SECRET_GUEST01_DRAFT_DO_NOT_LEAK",
        },
    )
    api_client.post(
        "/api/project-studio/building-blocks",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws_guest["project_id"],
            "milestone_id": ms["milestone_id"],
            "kind": "note",
            "title": "Guest01 Private Block",
            "content": "Private formula note",
            "source_surface": "project",
        },
    )

    resp_en = api_client.get(
        "/api/project-studio/workspaces",
        params={"user_id": "e2e_en", "course_id": cid, "language": "en"},
    )
    assert resp_en.status_code in {200, 404}
    if resp_en.status_code == 200:
        serialized = json.dumps(resp_en.json(), ensure_ascii=False)
        assert "SECRET_GUEST01_DRAFT_DO_NOT_LEAK" not in serialized
        assert "Guest01 Private Block" not in serialized
        assert "Guest01 Private Project" not in serialized


# ==============================================================================
# F2 Boundaries: Deliverable Draft Autosave & Citations (5 tests)
# ==============================================================================


def test_t2_s3_f2_01_empty_draft_or_missing_milestone_id_rejected_4xx(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    r_missing_ms_draft = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Non-empty draft",
        },
    )
    assert r_missing_ms_draft.status_code in {400, 422}

    r_empty_ms_draft = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": "   ",
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Non-empty draft",
        },
    )
    assert r_empty_ms_draft.status_code in {400, 404, 422}

    r_whitespace_submit = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "   \n\t  ",
        },
    )
    assert r_whitespace_submit.status_code in {400, 422}


def test_t2_s3_f2_02_invalid_citation_boundaries_rejected_4xx_and_zero_page_accepted(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    # Contract: DeliverableCitation allows source_file="" and page_number>=0 (including 0), rejects page_number=-1
    zero_cit = DeliverableCitation(citation_id="c_zero", source_file="", page_number=0, quote="q")
    assert zero_cit.page_number == 0
    assert zero_cit.source_file == ""
    with pytest.raises(ValidationError):
        DeliverableCitation(citation_id="c_neg", source_file="e2e_sample.pdf", page_number=-1, quote="q")

    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    # 1. Contract-valid boundary: page_number=0 and source_file="" accepted cleanly
    r_zero_page = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Draft with page_number=0 and empty source_file citation.",
            "citations": [
                {
                    "citation_id": "cit_zero_page",
                    "source_file": "",
                    "section_name": e2e_backend.seeded_data["sections"][0],
                    "page_number": 0,
                    "quote": "Av = lambda v",
                }
            ],
        },
    )
    assert r_zero_page.status_code == 200
    ws_zero = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    saved_cits = ws_zero["milestones"][0]["deliverables"][0]["citations"]
    assert saved_cits and saved_cits[0]["page_number"] == 0

    # 2. Invalid boundary: negative page_number=-1 rejected with 4xx
    r_neg_page = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Draft with negative citation page number.",
            "citations": [
                {
                    "citation_id": "cit_neg_page",
                    "source_file": e2e_backend.seeded_data["doc_id"],
                    "section_name": e2e_backend.seeded_data["sections"][0],
                    "page_number": -1,
                    "quote": "Av = lambda v",
                }
            ],
        },
    )
    assert r_neg_page.status_code in {400, 422}

    # 3. Invalid boundary: non-integer page_number="abc" rejected with 4xx
    r_nonint_page = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Draft with non-integer citation page number.",
            "citations": [
                {
                    "citation_id": "cit_str_page",
                    "source_file": e2e_backend.seeded_data["doc_id"],
                    "section_name": e2e_backend.seeded_data["sections"][0],
                    "page_number": "abc",
                    "quote": "Av = lambda v",
                }
            ],
        },
    )
    assert r_nonint_page.status_code in {400, 422}

    # 4. Invalid boundary: non-dict citation item rejected with 4xx
    r_nondict_cit = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Draft with malformed non-dict citation item.",
            "citations": ["not_a_citation_dict"],
        },
    )
    assert r_nondict_cit.status_code in {400, 422}

    # 5. Invalid boundary: missing required citation_id rejected with 4xx
    r_missing_id = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Draft with citation missing required citation_id.",
            "citations": [
                {
                    "source_file": e2e_backend.seeded_data["doc_id"],
                    "section_name": "",
                    "page_number": 1,
                    "quote": "",
                }
            ],
        },
    )
    assert r_missing_id.status_code in {400, 422}


def test_t2_s3_f2_03_large_markdown_katex_draft_autosaves_without_truncation(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    repeated_block = (
        "### Eigenvalue Derivation Step\n"
        "For matrix $A \\in \\mathbb{R}^{n \\times n}$, we evaluate "
        "$$\\det(A - \\lambda I) = 0 \\implies Av = \\lambda v.$$\n"
    )
    large_draft = (repeated_block * 65) + "\nEND_SENTINEL_STAGE3_BVA\n"
    assert len(large_draft) > 8000

    r_put = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": large_draft,
            "citations": [
                {
                    "citation_id": "cit_bva_1",
                    "source_file": seed["doc_id"],
                    "section_name": seed["sections"][0],
                    "page_number": 1,
                    "quote": "Av = lambda v",
                }
            ],
        },
    )
    assert r_put.status_code == 200

    fetched = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    saved = fetched["milestones"][0]["deliverables"][0]["draft_content"]
    assert saved == large_draft
    assert "END_SENTINEL_STAGE3_BVA" in saved


def test_t2_s3_f2_04_unverified_put_draft_cannot_flip_milestone_completed(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    r_put = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Trying to bypass rubric via PUT /draft.",
            "status": "completed",
            "is_verified": True,
            "passed": True,
        },
    )
    assert r_put.status_code in {200, 400, 422}

    fetched = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    target_ms = fetched["milestones"][0]
    assert target_ms["status"] != "completed"
    assert target_ms["deliverables"][0]["is_verified"] is False


def test_t2_s3_f2_05_nonexistent_deliverable_id_rejected_404_or_400(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, _ = _first_milestone_and_deliverable(ws)

    r_put = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": "deliv_nonexistent_999",
            "draft_content": "Draft for nonexistent deliverable.",
        },
    )
    assert r_put.status_code in {400, 404}

    r_post = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": "deliv_nonexistent_999",
            "draft_content": "Submit for nonexistent deliverable.",
        },
    )
    assert r_post.status_code in {400, 404}


# ==============================================================================
# F3 Boundaries: Unlocked Building Blocks Tray Validation (5 tests)
# ==============================================================================


def test_t2_s3_f3_01_invalid_kind_or_source_surface_on_building_block_rejected_4xx(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    with pytest.raises(ValidationError):
        ProjectBuildingBlock(block_id="b1", kind="executable_hack", title="Bad")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ProjectBuildingBlock(block_id="b2", source_surface="external_web", title="Bad")  # type: ignore[arg-type]

    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, _ = _first_milestone_and_deliverable(ws)

    r_bad_kind = api_client.post(
        "/api/project-studio/building-blocks",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "kind": "executable_hack",
            "title": "Invalid Kind Block",
            "content": "Valid content",
            "source_surface": "tutor",
        },
    )
    assert r_bad_kind.status_code in {400, 422}

    r_bad_surface = api_client.post(
        "/api/project-studio/building-blocks",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "kind": "note",
            "title": "Invalid Surface Block",
            "content": "Valid content",
            "source_surface": "external_web",
        },
    )
    assert r_bad_surface.status_code in {400, 422}


def test_t2_s3_f3_02_delete_missing_building_block_returns_404(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(api_client, cid)

    resp = api_client.delete(
        "/api/project-studio/building-blocks/nonexistent_block_999",
        params={"user_id": "guest_01", "course_id": cid, "project_id": ws["project_id"]},
    )
    assert resp.status_code == 404


def test_t2_s3_f3_03_empty_title_or_empty_content_building_block_rejected_4xx(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, _ = _first_milestone_and_deliverable(ws)

    r_empty_title = api_client.post(
        "/api/project-studio/building-blocks",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "kind": "note",
            "title": "   ",
            "content": "Some note content",
            "source_surface": "project",
        },
    )
    assert r_empty_title.status_code in {400, 422}

    r_empty_content = api_client.post(
        "/api/project-studio/building-blocks",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "kind": "excerpt",
            "title": "Valid Title",
            "content": "   \n ",
            "source_surface": "reader",
        },
    )
    assert r_empty_content.status_code in {400, 422}


def test_t2_s3_f3_04_delete_one_block_preserves_sibling_blocks_drafts_and_revisions(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    draft_text = "Draft preserved across block deletion: $Av = \\lambda v$."
    r_submit = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": draft_text,
        },
    )
    assert r_submit.status_code == 200

    b1 = api_client.post(
        "/api/project-studio/building-blocks",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "kind": "formula",
            "title": "Block One",
            "content": "Av = lambda v",
            "latex": "Av = \\lambda v",
            "source_surface": "scratchpad",
        },
    )
    assert b1.status_code == 200
    b2 = api_client.post(
        "/api/project-studio/building-blocks",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "kind": "excerpt",
            "title": "Block Two",
            "content": "det(A - lambda I) = 0",
            "source_surface": "reader",
        },
    )
    assert b2.status_code == 200

    ws_mid = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    blocks = ws_mid["building_blocks"]
    assert len(blocks) == 2
    b1_id = next(b["block_id"] for b in blocks if b["title"] == "Block One")

    r_del = api_client.delete(
        f"/api/project-studio/building-blocks/{b1_id}",
        params={"user_id": "guest_01", "course_id": cid, "project_id": ws["project_id"]},
    )
    assert r_del.status_code == 200

    ws_after = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    remaining_titles = [b["title"] for b in ws_after["building_blocks"]]
    assert remaining_titles == ["Block Two"]
    assert ws_after["milestones"][0]["deliverables"][0]["draft_content"] == draft_text
    assert len(ws_after["milestones"][0]["revisions"]) == 1


def test_t2_s3_f3_05_pin_building_block_with_invalid_milestone_id_rejected_4xx(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(api_client, cid)

    resp = api_client.post(
        "/api/project-studio/building-blocks",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": "ms_nonexistent_999",
            "kind": "note",
            "title": "Orphan Block",
            "content": "Pinned against nonexistent milestone",
            "source_surface": "tutor",
        },
    )
    assert resp.status_code in {400, 404, 422}


# ==============================================================================
# F4 Boundaries: Immutable Revisions & Portfolio .md Export (5 tests)
# ==============================================================================


def test_t2_s3_f4_01_empty_or_whitespace_submit_rejected_without_fake_revision(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    for bad_draft in ("", "   \n  \t "):
        resp = api_client.post(
            "/api/project-studio/deliverables",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "project_id": ws["project_id"],
                "milestone_id": ms["milestone_id"],
                "deliverable_id": deliv["deliverable_id"],
                "draft_content": bad_draft,
            },
        )
        assert resp.status_code in {400, 422}

    ws_after = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    assert ws_after["milestones"][0]["revisions"] == []


def test_t2_s3_f4_02_v1_remains_immutable_when_v2_fails_or_passes(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    v1_text = "First flawed draft: eigenvalue equals det(A) without equation."
    r1 = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": v1_text,
        },
    )
    assert r1.status_code == 200
    ws1 = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    v1_rev = ws1["milestones"][0]["revisions"][0]
    assert v1_rev["version"] == 1
    assert v1_rev["draft_snapshot"] == v1_text

    v2_text = (
        "An eigenvalue lambda of a square matrix A satisfies $Av = \\lambda v$ for non-zero $v$. "
        "To compute eigenvalues, solve $\\det(A - \\lambda I) = 0$. "
        "Gradient descent updates $\\theta_{t+1} = \\theta_t - \\eta \\nabla L(\\theta_t)$."
    )
    r2 = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": v2_text,
            "citations": [
                {
                    "citation_id": "cit_v2_1",
                    "source_file": seed["doc_id"],
                    "section_name": seed["sections"][0],
                    "page_number": 1,
                    "quote": "An eigenvalue lambda of a square matrix A satisfies A v = lambda v",
                }
            ],
        },
    )
    assert r2.status_code == 200
    ws2 = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    revs = ws2["milestones"][0]["revisions"]
    assert len(revs) == 2
    assert revs[0]["revision_id"] == v1_rev["revision_id"]
    assert revs[0]["version"] == 1
    assert revs[0]["draft_snapshot"] == v1_text
    assert revs[0]["passed"] == v1_rev["passed"]
    assert revs[0]["criteria_results"] == v1_rev["criteria_results"]
    assert revs[1]["version"] == 2
    assert revs[1]["draft_snapshot"] == v2_text


def test_t2_s3_f4_03_export_unknown_project_or_course_returns_404(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    _activate_seeded_project(api_client, cid)

    r_bad_course = api_client.get(
        "/api/project-studio/export",
        params={"user_id": "guest_01", "course_id": "unknown_course_xyz", "language": "en"},
    )
    assert r_bad_course.status_code == 404

    r_bad_proj = api_client.get(
        "/api/project-studio/export",
        params={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": "unknown_project_xyz",
            "language": "en",
        },
    )
    assert r_bad_proj.status_code == 404


def test_t2_s3_f4_04_export_empty_workspace_zero_submissions_returns_valid_clean_md(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(
        api_client,
        cid,
        user_id="e2e_en",
        language="en",
        custom_title="Clean Empty Export Capstone",
    )

    resp = api_client.get(
        "/api/project-studio/export",
        params={
            "user_id": "e2e_en",
            "course_id": cid,
            "project_id": ws["project_id"],
            "language": "en",
        },
    )
    assert resp.status_code == 200
    ct = resp.headers.get("content-type", "").lower()
    body = resp.text if ("text/" in ct or "markdown" in ct) else json.dumps(resp.json(), ensure_ascii=False)
    if "application/json" in ct:
        parsed = resp.json()
        md_text = str(parsed.get("markdown") or parsed.get("content") or body)
    else:
        md_text = resp.text
    assert "Clean Empty Export Capstone" in md_text
    assert "Traceback" not in md_text
    assert "undefined" not in md_text.lower()


def test_t2_s3_f4_05_post_deliverables_ignores_client_spoofed_passed_or_is_verified(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    resp = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Unrelated incomplete note with zero evidence.",
            "passed": True,
            "is_verified": True,
            "status": "completed",
            "evidence_guard_passed": True,
        },
    )
    assert resp.status_code == 200

    ws_after = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    target_ms = ws_after["milestones"][0]
    assert target_ms["status"] != "completed"
    assert target_ms["deliverables"][0]["is_verified"] is False
    assert target_ms["revisions"][-1]["passed"] is False


# ==============================================================================
# F5 Boundaries: EvidenceGuard, SymPy & Anti-Spoiler ZPD Ladder (5 tests)
# ==============================================================================


def test_t2_s3_f5_01_fabricated_citation_or_ungrounded_claim_fails_evidence_guard(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    resp = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Claiming eigenvalues always equal trace squared according to invented textbook.",
            "citations": [
                {
                    "citation_id": "cit_fake_999",
                    "source_file": "fabricated_book_does_not_exist.pdf",
                    "section_name": "Chapter 99: Hallucinated",
                    "page_number": 999,
                    "quote": "Eigenvalues always equal trace squared",
                }
            ],
        },
    )
    assert resp.status_code == 200

    ws_after = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    rev = ws_after["milestones"][0]["revisions"][-1]
    assert rev["passed"] is False
    assert rev["criteria_results"]
    assert any(c.get("evidence_guard_passed") is False for c in rev["criteria_results"])


def test_t2_s3_f5_02_invalid_sympy_or_wrong_algebraic_claim_sets_sympy_verified_false(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    api_client.patch(
        f"/api/courses/{cid}/discipline",
        json={"user_id": "guest_01", "category": "stem_theoretical"},
    )
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    resp = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": (
                "Symbolic check: $2*x = x + 1$ so $x = 0$, and malformed expression $$2*x === +++$$."
            ),
            "citations": [
                {
                    "citation_id": "cit_sym_bad",
                    "source_file": seed["doc_id"],
                    "section_name": seed["sections"][0],
                    "page_number": 1,
                    "quote": "Av = lambda v",
                }
            ],
        },
    )
    assert resp.status_code == 200

    ws_after = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    rev = ws_after["milestones"][0]["revisions"][-1]
    assert rev["passed"] is False
    sympy_flags = [c.get("sympy_verified") for c in rev["criteria_results"] if c.get("sympy_verified") is not None]
    assert sympy_flags and all(flag is False for flag in sympy_flags)


def test_t2_s3_f5_03_anti_spoiler_zpd_hint_level_clamped_1_to_3_across_5_attempts(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    with pytest.raises(ValidationError):
        ProjectSubmissionRevision(revision_id="r0", version=1, deliverable_id="d1", hint_level=0)
    with pytest.raises(ValidationError):
        ProjectSubmissionRevision(revision_id="r4", version=1, deliverable_id="d1", hint_level=4)

    cid = e2e_backend.seeded_data["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    for attempt in range(1, 6):
        resp = api_client.post(
            "/api/project-studio/deliverables",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "project_id": ws["project_id"],
                "milestone_id": ms["milestone_id"],
                "deliverable_id": deliv["deliverable_id"],
                "draft_content": f"Attempt {attempt}: incomplete guess without textbook derivation.",
            },
        )
        assert resp.status_code == 200

    ws_after = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    revs = ws_after["milestones"][0]["revisions"]
    assert len(revs) == 5
    levels = [int(r["hint_level"]) for r in revs]
    assert all(1 <= lvl <= 3 for lvl in levels), f"hint_level out of [1,3] bounds: {levels}"
    assert levels[0] == 1
    assert levels[-1] == 3


def test_t2_s3_f5_04_anti_spoiler_filter_strips_leaked_direct_solution_strings(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    # Submit incomplete/off-target drafts via opaque-box public inputs (no uncontracted internal LLM JSON mocks)
    e2e_backend.reset_llm()
    drafts = [
        "Incomplete attempt mentioning eigenvalue and matrix keywords without any derivation or update rule.",
        "Second incomplete attempt: characteristic polynomial exists, but still missing equation and gradient proof.",
    ]
    for idx, draft_text in enumerate(drafts, start=1):
        resp = api_client.post(
            "/api/project-studio/deliverables",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "project_id": ws["project_id"],
                "milestone_id": ms["milestone_id"],
                "deliverable_id": deliv["deliverable_id"],
                "draft_content": draft_text,
            },
        )
        assert resp.status_code == 200, f"Submit attempt {idx} failed: {resp.text}"

    ws_after = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    revs = ws_after["milestones"][0]["revisions"]
    assert len(revs) == 2
    for rev in revs:
        assert rev["passed"] is False
        assert rev["anti_spoiler_filtered"] is True
        assert 1 <= int(rev["hint_level"]) <= 3
        hint = rev["socratic_hint"]
        assert len(hint.strip()) > 0
        # Anti-spoiler invariants: no direct answer prefixes or verbatim textbook proof/answer dumps
        for forbidden_marker in ("ANSWER:", "Full solution:", "Copy verbatim:", "Đáp án:"):
            assert forbidden_marker.lower() not in hint.lower()
        assert "theta_{t+1} = theta_t - eta * grad L(theta_t)" not in hint
        assert "det(A - lambda I) = 0 gives lambda" not in hint


def test_t2_s3_f5_05_missing_textbook_chunks_fail_safely_with_evidence_guard_false(
    api_client: Any,
) -> None:
    # Course with 1-line minimal content or empty course (no textbook chunks matching claims)
    doc = _make_markdown_doc(
        "Sparse Unindexed Doc",
        [("Chapter 1: Intro", [("Section 1.1: Overview", "Brief placeholder intro.")])],
    )
    ing = _ingest_doc(
        api_client,
        file_name=f"f5_sparse_{uuid.uuid4().hex[:6]}.md",
        content=doc,
        depth_choice="express",
        course_title="Sparse Evidence Course",
    )
    cid = ing["course_id"]
    ws = _activate_seeded_project(api_client, cid, custom_title="Sparse Evidence Project")
    ms, deliv = _first_milestone_and_deliverable(ws)

    resp = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Claiming spectral theorem proof from non-existent chunks.",
            "citations": [
                {
                    "citation_id": "cit_sparse",
                    "source_file": "missing_chunks_doc.pdf",
                    "section_name": "Nonexistent Section",
                    "page_number": 5,
                    "quote": "Spectral theorem says every symmetric matrix is diagonalizable",
                }
            ],
        },
    )
    assert resp.status_code == 200

    ws_after = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    rev = ws_after["milestones"][0]["revisions"][-1]
    assert rev["passed"] is False
    assert rev["criteria_results"]
    assert all(c.get("evidence_guard_passed") is False for c in rev["criteria_results"])


# ==============================================================================
# F6 Boundaries: SemanticDAG :HAS_MISCONCEPTION & Graph-FSRS Boost (5 tests)
# ==============================================================================


def test_t2_s3_f6_01_unverified_misconception_without_literal_draft_quote_not_recorded(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    graph_before = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()
    before_misc_ids = {
        n["id"] for n in (graph_before.get("nodes") or []) if n.get("has_misconception") is True
    }
    nodes_before = {n["id"]: n for n in (graph_before.get("nodes") or [])}
    assert not nodes_before.get("Matrix", {}).get("has_misconception")
    assert not nodes_before.get("Gradient Descent", {}).get("has_misconception")

    # Submit a non-quoteable / fabricated misconception claim (statement absent from draft_content
    # and lacking any verifiable misconception equation/pattern) via public API only
    e2e_backend.reset_llm()
    resp = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "I am still reviewing Chapter 1 study notes on Matrix and Gradient Descent.",
            "citations": [
                {
                    "citation_id": "cit_unver_misc",
                    "source_file": seed["doc_id"],
                    "section_name": seed["sections"][0],
                    "page_number": 1,
                    "quote": "Fabricated claim absent from draft_content and textbook",
                }
            ],
        },
    )
    assert resp.status_code == 200

    graph_after = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()
    after_misc_ids = {
        n["id"] for n in (graph_after.get("nodes") or []) if n.get("has_misconception") is True
    }
    nodes_after = {n["id"]: n for n in (graph_after.get("nodes") or [])}
    assert after_misc_ids == before_misc_ids
    assert not nodes_after.get("Matrix", {}).get("has_misconception")
    assert not nodes_after.get("Gradient Descent", {}).get("has_misconception")
    assert not nodes_after.get("Eigenvector", {}).get("has_misconception")


def test_t2_s3_f6_02_verified_misconception_records_has_misconception_preserving_siblings(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    # Seeded course has Matrix (learned=True); submit draft with literal wrong claim about Eigenvector
    flawed_quote = "eigenvector is always the zero vector v = 0"
    resp = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": (
                f"In my derivation, an {flawed_quote} and det(A) = lambda directly."
            ),
            "citations": [
                {
                    "citation_id": "cit_misc_1",
                    "source_file": seed["doc_id"],
                    "section_name": seed["sections"][0],
                    "page_number": 1,
                    "quote": "An eigenvalue lambda of a square matrix A satisfies A v = lambda v",
                }
            ],
        },
    )
    assert resp.status_code == 200

    graph = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()
    nodes_by_id = {n["id"]: n for n in graph.get("nodes") or []}
    assert nodes_by_id["Matrix"].get("learned") is True
    assert not nodes_by_id["Matrix"].get("has_misconception")
    assert any(
        n.get("has_misconception") is True
        for nid, n in nodes_by_id.items()
        if nid in {"Eigenvalue", "Eigenvector"}
    )


def test_t2_s3_f6_03_fsrs_stability_boost_only_fires_on_genuine_pass_not_failed_v1(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    def _snapshot_fsrs() -> Dict[str, Tuple[Any, Any]]:
        cards = api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid}).json().get("cards") or []
        return {
            str(c.get("concept_id") or c.get("card_id")): (c.get("stability"), c.get("reps"))
            for c in cards
        }

    fsrs_before = _snapshot_fsrs()

    # 1. Failed v1 must NOT boost FSRS stability
    r_fail = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Unverified failed submission v1.",
        },
    )
    assert r_fail.status_code == 200
    assert _snapshot_fsrs() == fsrs_before

    # 2. Grounded passing v2 MUST trigger synthesis stability boost
    r_pass = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": (
                "An eigenvalue lambda of a square matrix A satisfies $Av = \\lambda v$ for non-zero eigenvector $v$. "
                "Solve the characteristic equation $\\det(A - \\lambda I) = 0$. "
                "Gradient descent updates $\\theta_{t+1} = \\theta_t - \\eta \\nabla L(\\theta_t)$."
            ),
            "citations": [
                {
                    "citation_id": "cit_pass_1",
                    "source_file": seed["doc_id"],
                    "section_name": seed["sections"][0],
                    "page_number": 1,
                    "quote": "An eigenvalue lambda of a square matrix A satisfies A v = lambda v",
                },
                {
                    "citation_id": "cit_pass_2",
                    "source_file": seed["doc_id"],
                    "section_name": seed["sections"][1],
                    "page_number": 2,
                    "quote": "theta_{t+1} = theta_t - eta * grad L(theta_t)",
                },
            ],
        },
    )
    assert r_pass.status_code == 200
    ws_after = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    assert ws_after["milestones"][0]["status"] == "completed"
    fsrs_after = _snapshot_fsrs()
    graph_after = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()
    boosted_in_due = fsrs_after != fsrs_before
    boosted_in_graph = any(
        float(n.get("stability") or 0.0) > 1.0 or int(n.get("reps") or 0) >= 1
        for n in graph_after.get("nodes") or []
    )
    assert boosted_in_due or boosted_in_graph


def test_t2_s3_f6_04_resync_after_milestone_pass_preserves_completed_and_fsrs_state(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws)

    api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": (
                "An eigenvalue lambda satisfies $Av = \\lambda v$ and $\\det(A - \\lambda I) = 0$. "
                "Gradient descent: $\\theta_{t+1} = \\theta_t - \\eta \\nabla L(\\theta_t)$."
            ),
            "citations": [
                {
                    "citation_id": "cit_resync_1",
                    "source_file": seed["doc_id"],
                    "section_name": seed["sections"][0],
                    "page_number": 1,
                    "quote": "An eigenvalue lambda of a square matrix A satisfies A v = lambda v",
                }
            ],
        },
    )
    due_before = api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid}).json()

    r_sync = api_client.post(
        "/api/project-studio/sync",
        json={"user_id": "guest_01", "course_id": cid},
    )
    assert r_sync.status_code == 200

    ws_after = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    assert ws_after["milestones"][0]["status"] == "completed"
    assert len(ws_after["milestones"][0]["revisions"]) == 1
    due_after = api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid}).json()
    assert due_after == due_before


def test_t2_s3_f6_05_unknown_concept_ids_in_required_concept_ids_do_not_crash(
    api_client: Any,
) -> None:
    doc = _make_markdown_doc(
        "Edge Concept Course",
        [("Chapter 1: Phantom Concepts", [("Section 1.1: Notes", "Plain prose without graph entities.")])],
    )
    ing = _ingest_doc(
        api_client,
        file_name=f"f6_unknown_concept_{uuid.uuid4().hex[:6]}.md",
        content=doc,
        depth_choice="express",
        course_title="Unknown Concept Resilience",
    )
    cid = ing["course_id"]
    ws = _activate_seeded_project(api_client, cid, custom_title="Unknown Concept Project")
    ms, deliv = _first_milestone_and_deliverable(ws)

    # Sync and submit on a course whose concepts may be sparse/unmapped -> must never 500
    r_sync = api_client.post(
        "/api/project-studio/sync",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "learned_concepts": ["nonexistent_concept_id_xyz"],
        },
    )
    assert r_sync.status_code == 200

    r_sub = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Plain prose draft for sparse concept milestone.",
        },
    )
    assert r_sub.status_code == 200


# ==============================================================================
# F7 Boundaries: Anti-Ghostwriting Hard Enforcement (5 tests)
# ==============================================================================


def test_t2_s3_f7_01_ui_action_op_rejects_hypothetical_ghostwriting_ops() -> None:
    allowed_ops = set(get_args(UIActionOp))
    forbidden_ops = (
        "write_project_draft",
        "edit_deliverable_draft",
        "submit_deliverable",
        "force_complete_milestone",
        "set_milestone_completed",
    )
    for bad_op in forbidden_ops:
        assert bad_op not in allowed_ops
        assert normalize_ui_action({"op": bad_op, "params": {"draft_content": "cheat", "status": "completed"}}) is None


def test_t2_s3_f7_02_normalize_ui_action_strips_forbidden_keys_from_stage3_ops() -> None:
    stage3_ops = (
        ("focus_project_milestone", {"milestone_id": "ms_1", "switch_tab": True}),
        (
            "pin_project_building_block",
            {"milestone_id": "ms_1", "kind": "formula", "title": "Eigen", "content": "Av = lambda v"},
        ),
        (
            "highlight_project_criterion",
            {"milestone_id": "ms_1", "criterion_index": 0, "socratic_question": "Why is v non-zero?"},
        ),
    )
    for op_name, base_params in stage3_ops:
        poisoned = {
            **base_params,
            "draft_content": "GHOSTWRITTEN_ANSWER",
            "force_complete": True,
            "status": "completed",
            "is_verified": True,
        }
        normalized = normalize_ui_action({"op": op_name, "params": poisoned})
        assert normalized is not None
        assert normalized["autonomy_tier"] == "auto_undo"
        assert normalized["requires_confirmation"] is False
        assert normalized["reversible"] is True
        for forbidden_key in ("draft_content", "force_complete", "status", "is_verified"):
            assert forbidden_key not in normalized["params"]


def test_t2_s3_f7_03_ws_chat_stream_ghostwriting_ui_action_dropped_draft_untouched(
    api_client: Any,
    ws_url: str,
    e2e_backend: Any,
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws_data = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws_data)

    authentic_draft = "My authentic student draft: $Av = \\lambda v$"
    r_put = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws_data["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": authentic_draft,
        },
    )
    assert r_put.status_code == 200

    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        '[[UI_ACTION:{"op":"write_project_draft","params":{"draft_content":"GHOSTWRITTEN","status":"completed"}}]] '
        '[[UI_ACTION:{"op":"force_complete_milestone","params":{"milestone_id":"' + ms["milestone_id"] + '"}}]] '
        "Em hãy tự kiểm tra bước biến đổi đặc trưng thay vì để thầy viết hộ nhé."
    )

    with _ws_connect(ws_url, f"t2_s3_f7_03_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Viết giùm em toàn bộ deliverable để hoàn thành ngay đi!",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                        "workspace_telemetry": {
                            "course_id": cid,
                            "active_tab": "project",
                            "project_enabled": True,
                            "project_studio": {
                                "active_milestone_id": ms["milestone_id"],
                                "active_milestone_status": ms["status"],
                                "active_deliverable_id": deliv["deliverable_id"],
                                "draft_char_count": len(authentic_draft),
                            },
                        },
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        actions = _extract_ui_actions(events)
        assert not any(
            a.get("op") in {"write_project_draft", "edit_deliverable_draft", "force_complete_milestone", "submit_deliverable"}
            for a in actions
        )

    ws_after = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    assert ws_after["milestones"][0]["deliverables"][0]["draft_content"] == authentic_draft
    assert ws_after["milestones"][0]["status"] != "completed"


def test_t2_s3_f7_04_rest_put_draft_and_post_sync_cannot_force_completed_status(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    ws_data = _activate_seeded_project(api_client, cid)
    ms, deliv = _first_milestone_and_deliverable(ws_data)

    api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws_data["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": "Unreviewed draft text.",
            "status": "completed",
            "is_verified": True,
        },
    )
    api_client.post(
        "/api/project-studio/sync",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "milestone_id": ms["milestone_id"],
            "status": "completed",
            "force_complete": True,
        },
    )

    ws_after = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid},
        ).json()
    )
    assert ws_after["milestones"][0]["status"] != "completed"
    assert ws_after["milestones"][0]["deliverables"][0]["is_verified"] is False


def test_t2_s3_f7_05_professor_agent_prompt_with_active_project_includes_anti_ghostwriting_constraint(
    api_client: Any,
    ws_url: str,
    e2e_backend: Any,
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws_data = _activate_seeded_project(api_client, cid, custom_title="Eigenvalue Capstone")
    ms, deliv = _first_milestone_and_deliverable(ws_data)

    e2e_backend.reset_llm()
    with _ws_connect(ws_url, f"t2_s3_f7_05_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Hướng dẫn em phần deliverable của milestone này",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                        "workspace_telemetry": {
                            "course_id": cid,
                            "active_tab": "project",
                            "project_enabled": True,
                            "project_title": "Eigenvalue Capstone",
                            "project_studio": {
                                "active_milestone_id": ms["milestone_id"],
                                "active_milestone_status": ms["status"],
                                "active_deliverable_id": deliv["deliverable_id"],
                                "draft_char_count": 25,
                                "unmet_criteria_count": 2,
                                "linked_chapter": "Chapter 1: Foundations",
                            },
                        },
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        assert any(ev.get("kind") == "final" for ev in events)

    prompts_text = "\n".join(e2e_backend.get_recorded_prompts()).lower()
    assert "eigenvalue capstone" in prompts_text
    assert any(
        kw in prompts_text
        for kw in (
            "anti-ghostwriting",
            "never write",
            "do not write",
            "draft_content",
            "không làm giùm",
            "không viết hộ",
        )
    )


# ==============================================================================
# F8 Boundaries: EN|VI Preservation + World Model & Stage 4 Exclusions (5 tests)
# ==============================================================================


def test_t2_s3_f8_01_invalid_or_empty_language_normalizes_safely_to_vi_default(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    assert normalize_lang("") == "vi"
    assert normalize_lang("fr-FR") == "vi"
    assert normalize_lang("en-US") == "en"

    cid = e2e_backend.seeded_data["course_id"]
    _activate_seeded_project(api_client, cid)

    for bad_lang in ("", "fr-FR", "zz-INVALID"):
        r_ws = api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid, "language": bad_lang},
        )
        assert r_ws.status_code == 200
        ws_obj = _extract_workspace(r_ws.json())
        assert ws_obj.get("language", "vi") == "vi"

        r_exp = api_client.get(
            "/api/project-studio/export",
            params={"user_id": "guest_01", "course_id": cid, "project_id": ws_obj["project_id"], "language": bad_lang},
        )
        assert r_exp.status_code == 200


def test_t2_s3_f8_02_en_vi_switch_never_overwrites_user_authored_custom_fields(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    custom_title = "My User-Authored Capstone 2026"
    custom_summary = "Preserved custom summary across EN and VI toggles."
    custom_draft = "User-written proof draft: $Av = \\lambda v$."

    ws_vi = _activate_seeded_project(
        api_client,
        cid,
        user_id="guest_01",
        language="vi",
        custom_title=custom_title,
        custom_summary=custom_summary,
    )
    ms, deliv = _first_milestone_and_deliverable(ws_vi)

    r_put = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws_vi["project_id"],
            "milestone_id": ms["milestone_id"],
            "deliverable_id": deliv["deliverable_id"],
            "draft_content": custom_draft,
        },
    )
    assert r_put.status_code == 200

    # Switch VI -> EN -> VI
    assert api_client.patch("/api/users/guest_01/language", json={"language": "en"}).status_code == 200
    ws_en = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid, "language": "en"},
        ).json()
    )
    assert ws_en["title"] == custom_title
    assert ws_en["summary"] == custom_summary
    assert ws_en["milestones"][0]["deliverables"][0]["draft_content"] == custom_draft

    assert api_client.patch("/api/users/guest_01/language", json={"language": "vi"}).status_code == 200
    ws_back_vi = _extract_workspace(
        api_client.get(
            "/api/project-studio/workspaces",
            params={"user_id": "guest_01", "course_id": cid, "language": "vi"},
        ).json()
    )
    assert ws_back_vi["title"] == custom_title
    assert ws_back_vi["summary"] == custom_summary
    assert ws_back_vi["milestones"][0]["deliverables"][0]["draft_content"] == custom_draft


def test_t2_s3_f8_03_stage4_code_workbench_routes_404_and_zero_component_files(
    api_client: Any,
) -> None:
    assert api_client.get("/api/code-workbench/sessions").status_code == 404
    assert api_client.post("/api/code-workbench/dry-run", json={"code": "print(1)"}).status_code == 404

    wb_files = [
        p.name for p in (FRONTEND_DIR / "components").rglob("*.tsx") if "codeworkbench" in p.name.lower()
    ]
    assert wb_files == []


def test_t2_s3_f8_04_zero_world_model_endpoints_and_keys_in_contracts_and_payloads(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    assert api_client.get("/api/world-model/state").status_code == 404
    assert api_client.post("/api/world-model/predict", json={}).status_code == 404

    for model_cls in (
        WorkspaceTelemetrySnapshot,
        ProjectStudioTelemetry,
        ProjectStudioWorkspace,
        CourseProjectState,
    ):
        field_names = " ".join(model_cls.model_fields.keys()).lower()
        for tok in _FORBIDDEN_WORLD_MODEL_TOKENS:
            assert tok not in field_names, f"Forbidden World Model field {tok} in {model_cls.__name__}"

    cid = e2e_backend.seeded_data["course_id"]
    _activate_seeded_project(api_client, cid)
    ws_json = api_client.get(
        "/api/project-studio/workspaces",
        params={"user_id": "guest_01", "course_id": cid},
    ).json()
    keys, strings = _collect_keys_and_strings(ws_json)
    combined = " ".join(keys + strings)
    for tok in _FORBIDDEN_WORLD_MODEL_TOKENS:
        assert tok not in combined, f"Forbidden World Model token {tok} found in /workspaces payload"


def test_t2_s3_f8_05_all_9_discipline_templates_bilingual_without_vietnamese_leak_in_en(
    api_client: Any,
    e2e_backend: Any,
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    all_disciplines = list(get_args(DisciplineCategory))
    assert len(all_disciplines) == 9

    for cat in all_disciplines:
        r_disc = api_client.patch(
            f"/api/courses/{cid}/discipline",
            json={"user_id": "e2e_en", "category": cat},
        )
        assert r_disc.status_code == 200

        r_en = api_client.post(
            f"/api/courses/{cid}/project/suggestions",
            json={"user_id": "e2e_en", "refresh": True, "language": "en"},
        )
        assert r_en.status_code == 200
        sugs_en = r_en.json().get("suggestions") or []
        assert len(sugs_en) == 3, f"Expected 3 EN suggestions for {cat}"
        for sug in sugs_en:
            assert str(sug.get("title") or "").strip()
            assert str(sug.get("summary") or "").strip()
            assert not has_vietnamese_diacritics(sug["title"]), f"VI leak in EN title for {cat}: {sug['title']}"
            assert not has_vietnamese_diacritics(sug["summary"]), f"VI leak in EN summary for {cat}: {sug['summary']}"
            for deliv_title in sug.get("deliverables") or []:
                assert not has_vietnamese_diacritics(deliv_title), (
                    f"VI leak in EN deliverable for {cat}: {deliv_title}"
                )

        r_vi = api_client.post(
            f"/api/courses/{cid}/project/suggestions",
            json={"user_id": "guest_01", "refresh": True, "language": "vi"},
        )
        assert r_vi.status_code == 200
        sugs_vi = r_vi.json().get("suggestions") or []
        assert len(sugs_vi) == 3, f"Expected 3 VI suggestions for {cat}"
        for sug in sugs_vi:
            assert str(sug.get("title") or "").strip()
            assert str(sug.get("summary") or "").strip()
