"""Tier 1 Opaque-Box E2E Feature Coverage Tests for Lemma Stage 3 (F1–F8, 40 tests).

Tests all 8 Stage 3 Project Studio features against the isolated FastAPI +
Neo4jManager + QdrantVectorStore + Graph-FSRS + MultiAgentRuntime stack using
only public REST APIs, WebSocket `/api/ws/session/{id}`, public contract schemas,
and `runtime.ui_action_bus.normalize_ui_action`.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import re
import time
from typing import Any, Dict, Iterator, List, Optional, Tuple, get_args
import uuid

import pytest

from core.extension_contracts import (
    BuildingBlockSourceSurface,
    ConceptReadinessStatus,
    CriterionReviewResult,
    CriterionVerdictStatus,
    DeliverableCitation,
    IProjectStudioService,
    MilestoneConceptBadge,
    MilestoneTemplateKind,
    ProjectBuildingBlock,
    ProjectBuildingBlockKind,
    ProjectDeliverable,
    ProjectMilestone,
    ProjectMilestoneStatus,
    ProjectStudioWorkspace,
    ProjectSubmissionRevision,
)
from core.schemas import (
    TIER1_AUTO_UNDO_OPS,
    TIER2_CONFIRM_REQUIRED_OPS,
    ProjectStudioTelemetry,
    UIActionOp,
    WorkspaceTelemetrySnapshot,
)
from runtime.ui_action_bus import normalize_ui_action

pytestmark = [pytest.mark.e2e]

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = REPO_ROOT / "frontend" / "src"

_VI_DIACRITIC_RE = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩ"
    r"òóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]",
    re.IGNORECASE,
)

_FORBIDDEN_WORLD_MODEL_KEYS = (
    "world_model",
    "g_lwm",
    "noisy_and",
    "noisy_or",
    "latent_state",
    "edge_weight_learning",
    "trajectory_log",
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
            mode_state = last_body.get("mode_state") or {}
            if mode_state.get("bg_extraction_status") == "completed" and mode_state.get("deep_ready") is True:
                return last_body
        time.sleep(0.1)
    raise AssertionError(f"Timed out waiting for course {course_id} background extraction; last={last_body}")


def _extract_workspace(payload: Any) -> ProjectStudioWorkspace:
    assert isinstance(payload, dict), f"Expected JSON object for workspace, got {type(payload)}"
    if isinstance(payload.get("workspace"), dict):
        raw = payload["workspace"]
    elif isinstance(payload.get("workspaces"), list) and payload["workspaces"]:
        raw = payload["workspaces"][0]
    else:
        raw = payload
    return ProjectStudioWorkspace.model_validate(raw)


def _fetch_workspace(
    api_client: Any,
    *,
    course_id: str,
    user_id: str = "guest_01",
    language: str = "vi",
) -> ProjectStudioWorkspace:
    resp = api_client.get(
        "/api/project-studio/workspaces",
        params={"user_id": user_id, "course_id": course_id, "language": language},
    )
    assert resp.status_code == 200, f"GET /api/project-studio/workspaces failed ({resp.status_code}): {resp.text}"
    return _extract_workspace(resp.json())


def _select_suggested_project(
    api_client: Any,
    *,
    course_id: str,
    user_id: str = "guest_01",
    language: str = "vi",
    idx: int = 0,
) -> ProjectStudioWorkspace:
    sugs_resp = api_client.post(
        f"/api/courses/{course_id}/project/suggestions",
        json={"user_id": user_id, "language": language},
    )
    assert sugs_resp.status_code == 200, f"Suggestions failed ({sugs_resp.status_code}): {sugs_resp.text}"
    sugs = sugs_resp.json().get("suggestions") or []
    assert len(sugs) >= 1
    sel_resp = api_client.post(
        f"/api/courses/{course_id}/project/select",
        json={
            "user_id": user_id,
            "selection_mode": "suggested",
            "suggestion_id": sugs[idx]["suggestion_id"],
            "language": language,
        },
    )
    assert sel_resp.status_code == 200, f"Project select failed ({sel_resp.status_code}): {sel_resp.text}"
    return _fetch_workspace(api_client, course_id=course_id, user_id=user_id, language=language)


def _select_custom_project(
    api_client: Any,
    *,
    course_id: str,
    custom_title: str,
    custom_summary: str = "",
    user_id: str = "guest_01",
    language: str = "vi",
) -> ProjectStudioWorkspace:
    sel_resp = api_client.post(
        f"/api/courses/{course_id}/project/select",
        json={
            "user_id": user_id,
            "selection_mode": "custom",
            "custom_title": custom_title,
            "custom_summary": custom_summary,
            "language": language,
        },
    )
    assert sel_resp.status_code == 200, f"Custom project select failed ({sel_resp.status_code}): {sel_resp.text}"
    return _fetch_workspace(api_client, course_id=course_id, user_id=user_id, language=language)


def _submit_deliverable(
    api_client: Any,
    *,
    user_id: str,
    course_id: str,
    project_id: str,
    milestone_id: str,
    deliverable_id: str,
    draft_content: str,
    citations: Optional[List[Dict[str, Any]]] = None,
    language: str = "vi",
) -> Tuple[Dict[str, Any], ProjectSubmissionRevision]:
    resp = api_client.post(
        "/api/project-studio/deliverables",
        json={
            "user_id": user_id,
            "course_id": course_id,
            "project_id": project_id,
            "milestone_id": milestone_id,
            "deliverable_id": deliverable_id,
            "draft_content": draft_content,
            "citations": citations or [],
            "language": language,
        },
    )
    assert resp.status_code == 200, f"Submit deliverable failed ({resp.status_code}): {resp.text}"
    body = resp.json()
    if isinstance(body.get("revision"), dict):
        rev = ProjectSubmissionRevision.model_validate(body["revision"])
    elif isinstance(body.get("milestone"), dict) and body["milestone"].get("revisions"):
        rev = ProjectSubmissionRevision.model_validate(body["milestone"]["revisions"][-1])
    elif isinstance(body.get("workspace"), dict):
        ws = ProjectStudioWorkspace.model_validate(body["workspace"])
        ms = next(m for m in ws.milestones if m.milestone_id == milestone_id)
        rev = ms.revisions[-1]
    else:
        ws = _fetch_workspace(api_client, course_id=course_id, user_id=user_id, language=language)
        ms = next(m for m in ws.milestones if m.milestone_id == milestone_id)
        assert ms.revisions, "Expected at least one revision after deliverable submission"
        rev = ms.revisions[-1]
    return body, rev


def _extract_block(resp_json: Dict[str, Any]) -> ProjectBuildingBlock:
    if isinstance(resp_json.get("block"), dict):
        return ProjectBuildingBlock.model_validate(resp_json["block"])
    if isinstance(resp_json.get("building_block"), dict):
        return ProjectBuildingBlock.model_validate(resp_json["building_block"])
    return ProjectBuildingBlock.model_validate(resp_json)


def _extract_export_markdown(resp: Any) -> str:
    ctype = (resp.headers.get("content-type") or "").lower()
    if "application/json" in ctype:
        data = resp.json()
        return str(data.get("markdown") or data.get("content") or "")
    return str(resp.text or "")


def _assert_no_world_model_keys(obj: Any) -> None:
    serialized = json.dumps(obj, ensure_ascii=False).lower()
    for forbidden in _FORBIDDEN_WORLD_MODEL_KEYS:
        assert forbidden not in serialized, f"Forbidden World Model key '{forbidden}' leaked into payload"


@contextmanager
def _ws_connect(ws_url: str, session_id: str) -> Iterator[Any]:
    ws_sync = pytest.importorskip("websockets.sync.client")
    with ws_sync.connect(f"{ws_url}/api/ws/session/{session_id}", open_timeout=10, close_timeout=5) as ws:
        hello = json.loads(ws.recv(timeout=5))
        assert hello["type"] == "CONNECTED"
        yield ws


def _collect_stream_events(
    ws: Any,
    *,
    event_type: str = "CHAT_STREAM_EVENT",
    stop_kinds: Tuple[str, ...] = ("final", "error", "socratic_checkpoint"),
    max_frames: int = 80,
) -> List[Dict[str, Any]]:
    collected: List[Dict[str, Any]] = []
    for _ in range(max_frames):
        frame = json.loads(ws.recv(timeout=12))
        if frame.get("type") == "ERROR":
            raise AssertionError(f"Unexpected WS ERROR frame: {frame}")
        if frame.get("type") == event_type:
            ev_payload = frame.get("payload") or {}
            collected.append(ev_payload)
            if ev_payload.get("kind") in stop_kinds:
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
    seen_ids: set[str] = set()
    for act in actions:
        aid = str(act.get("action_id") or "")
        if aid and aid in seen_ids:
            continue
        if aid:
            seen_ids.add(aid)
        deduped.append(act)
    return deduped


# ==============================================================================
# F1: Stage 3 Contracts, 1:1 TS Parity, Workspace Hydration & Sync (5 tests)
# ==============================================================================


def test_t1_s3_f1_01_stage3_contracts_and_ts_one_to_one_parity() -> None:
    all_ops = set(get_args(UIActionOp))
    assert len(TIER1_AUTO_UNDO_OPS) == 53
    assert len(TIER2_CONFIRM_REQUIRED_OPS) == 13
    assert len(all_ops) == 66

    stage3_ops = {
        "focus_project_milestone",
        "pin_project_building_block",
        "highlight_project_criterion",
    }
    assert stage3_ops.issubset(TIER1_AUTO_UNDO_OPS)
    assert stage3_ops.issubset(all_ops)

    assert set(get_args(ProjectMilestoneStatus)) == {
        "locked",
        "available",
        "in_progress",
        "submitted",
        "completed",
    }
    assert set(get_args(ConceptReadinessStatus)) == {
        "learned",
        "unlearned",
        "due",
        "has_misconception",
    }
    assert set(get_args(CriterionVerdictStatus)) == {"met", "partial", "unmet"}
    assert set(get_args(ProjectBuildingBlockKind)) == {
        "formula",
        "diagram",
        "excerpt",
        "note",
        "figure",
    }
    assert set(get_args(BuildingBlockSourceSurface)) == {
        "tutor",
        "scratchpad",
        "reader",
        "project",
    }
    assert set(get_args(MilestoneTemplateKind)) == {
        "stem_symbolic",
        "argument_case",
        "balanced",
    }

    snap = WorkspaceTelemetrySnapshot(
        active_tab="project",
        project_studio=ProjectStudioTelemetry(
            active_milestone_id="ms_1",
            active_milestone_status="in_progress",
            active_deliverable_id="del_1",
            draft_char_count=42,
            submission_count=1,
            pinned_blocks_count=2,
            unmet_criteria_count=1,
            linked_chapter="Chapter 1: Foundations",
        ),
    )
    dumped = snap.model_dump()
    assert dumped["active_tab"] == "project"
    assert dumped["project_studio"]["active_milestone_id"] == "ms_1"
    assert hasattr(IProjectStudioService, "submit_deliverable")

    # Verify strict 1:1 TypeScript parity and zero TS enums
    ui_ts = (FRONTEND_DIR / "types" / "uiActions.ts").read_text(encoding="utf-8")
    tel_ts = (FRONTEND_DIR / "types" / "telemetry.ts").read_text(encoding="utf-8")
    fut_ts = (FRONTEND_DIR / "types" / "futureStages.ts").read_text(encoding="utf-8")
    for text in (ui_ts, tel_ts, fut_ts):
        assert not re.search(r"\benum\b", text), "TypeScript files must not use `enum`"

    for op in stage3_ops:
        assert op in ui_ts
    assert '"project"' in tel_ts
    assert "ProjectStudioTelemetry" in tel_ts
    for sym in (
        "MilestoneConceptBadge",
        "DeliverableCitation",
        "ProjectBuildingBlock",
        "CriterionReviewResult",
        "ProjectSubmissionRevision",
        "ProjectDeliverable",
        "ProjectMilestone",
        "ProjectStudioWorkspace",
        "CONCEPT_READINESS_STATUSES",
        "PROJECT_BUILDING_BLOCK_KINDS",
        "MILESTONE_TEMPLATE_KINDS",
    ):
        assert sym in fut_ts


def test_t1_s3_f1_02_get_workspaces_hydrates_milestone_rail_and_concept_badges(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]

    ws = _select_custom_project(
        api_client,
        course_id=cid,
        custom_title="Spectral Foundations Capstone",
        custom_summary="Connect eigenvalues and optimization.",
        user_id="guest_01",
        language="en",
    )
    assert ws.course_id == cid
    assert len(ws.milestones) >= 1

    graph = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()
    graph_by_id = {n["id"]: n for n in graph["nodes"]}
    assert "Matrix" in graph_by_id
    assert "Eigenvalue" in graph_by_id

    all_badges = {b.concept_id: b for m in ws.milestones for b in m.concept_badges}
    assert len(all_badges) >= 1
    assert "Matrix" in all_badges
    assert all_badges["Matrix"].status == "learned"
    assert "Eigenvalue" in all_badges
    assert all_badges["Eigenvalue"].status == "has_misconception"


def test_t1_s3_f1_03_post_sync_updates_concept_badges_when_concepts_learned(
    api_client: Any,
) -> None:
    content = _make_markdown_doc(
        "Linear Systems Sync",
        [
            ("Chapter 1: Vectors", [("Section 1.1: Basis", "A basis spans the vector space linearly independently.")]),
            ("Chapter 2: Projections", [("Section 2.1: Orthogonal", "Orthogonal projection minimizes residual norm.")]),
        ],
    )
    ing = _ingest_doc(
        api_client,
        file_name=f"s3_f1_03_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Stage 3 Sync Course",
    )
    cid = ing["course_id"]
    doc_id = ing["doc_id"]
    _wait_bg_ready(api_client, cid)

    _select_suggested_project(api_client, course_id=cid, user_id="guest_01", language="en")

    ch1_nodes = api_client.get(
        f"/api/courses/{cid}/graph",
        params={"user_id": "guest_01", "chapter": "Chapter 1: Vectors"},
    ).json()["nodes"]
    assert len(ch1_nodes) >= 1
    ch1_ids = [n["id"] for n in ch1_nodes]

    learn_resp = api_client.post(
        f"/api/documents/{doc_id}/concepts/learn",
        json={"user_id": "guest_01", "concept_ids": ch1_ids},
    )
    assert learn_resp.status_code == 200

    sync_resp = api_client.post(
        "/api/project-studio/sync",
        json={"user_id": "guest_01", "course_id": cid, "language": "en"},
    )
    assert sync_resp.status_code == 200
    ws = _extract_workspace(sync_resp.json())

    ms_ch1 = next(m for m in ws.milestones if m.linked_chapter == "Chapter 1: Vectors")
    ms_ch2 = next(m for m in ws.milestones if m.linked_chapter == "Chapter 2: Projections")
    assert any(b.status == "learned" for b in ms_ch1.concept_badges)
    assert all(b.status != "learned" for b in ms_ch2.concept_badges)


def test_t1_s3_f1_04_get_workspaces_reflects_fsrs_due_and_misconception_badges(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]

    # Ensure Eigenvalue FSRS card is reviewed/tracked and check due state
    due_resp = api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid})
    assert due_resp.status_code == 200

    ws = _select_custom_project(
        api_client,
        course_id=cid,
        custom_title="FSRS & DAG Readiness Tracker",
        user_id="guest_01",
        language="en",
    )
    all_badges = {b.concept_id: b for m in ws.milestones for b in m.concept_badges}
    assert any(b.status in {"has_misconception", "due", "learned", "unlearned"} for b in all_badges.values())
    assert "Eigenvalue" in all_badges
    assert all_badges["Eigenvalue"].status == "has_misconception"
    _assert_no_world_model_keys(ws.model_dump())


def test_t1_s3_f1_05_completion_percent_updates_across_milestones(
    api_client: Any,
) -> None:
    content = _make_markdown_doc(
        "Two-Chapter Mastery",
        [
            (
                "Chapter 1: Eigenvalues",
                [("Section 1.1: Spectrum", "An eigenvalue lambda satisfies A v = lambda v and det(A - lambda I) = 0.")],
            ),
            (
                "Chapter 2: Gradient Descent",
                [("Section 2.1: Update Rule", "Gradient descent updates theta_{t+1} = theta_t - eta * grad L(theta_t).")],
            ),
        ],
    )
    ing = _ingest_doc(
        api_client,
        file_name=f"s3_f1_05_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Completion Progress Course",
        discipline_override="stem_theoretical",
    )
    cid = ing["course_id"]
    doc_id = ing["doc_id"]
    _wait_bg_ready(api_client, cid)

    ws0 = _select_suggested_project(api_client, course_id=cid, user_id="guest_01", language="en")
    assert ws0.completion_percent == 0.0
    assert len(ws0.milestones) == 2

    m1 = ws0.milestones[0]
    d1 = m1.deliverables[0]
    _, rev1 = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws0.project_id,
        milestone_id=m1.milestone_id,
        deliverable_id=d1.deliverable_id,
        draft_content=(
            "For any square matrix $A$, an eigenvalue $\\lambda$ and non-zero eigenvector $v$ satisfy "
            "$Av = \\lambda v$. Solving $\\det(A - \\lambda I) = 0$ yields the spectrum."
        ),
        citations=[
            {
                "citation_id": "cit_1",
                "source_file": doc_id,
                "section_name": "Section 1.1: Spectrum",
                "page_number": 1,
                "quote": "An eigenvalue lambda satisfies A v = lambda v and det(A - lambda I) = 0.",
            }
        ],
        language="en",
    )
    assert rev1.passed is True

    ws1 = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    assert 40.0 <= ws1.completion_percent < 100.0
    assert next(m for m in ws1.milestones if m.milestone_id == m1.milestone_id).status == "completed"

    m2 = ws1.milestones[1]
    d2 = m2.deliverables[0]
    _, rev2 = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws1.project_id,
        milestone_id=m2.milestone_id,
        deliverable_id=d2.deliverable_id,
        draft_content=(
            "Gradient descent iteratively updates parameters along the negative gradient: "
            "$\\theta_{t+1} = \\theta_t - \\eta \\nabla L(\\theta_t)$."
        ),
        citations=[
            {
                "citation_id": "cit_2",
                "source_file": doc_id,
                "section_name": "Section 2.1: Update Rule",
                "page_number": 1,
                "quote": "Gradient descent updates theta_{t+1} = theta_t - eta * grad L(theta_t).",
            }
        ],
        language="en",
    )
    assert rev2.passed is True

    ws2 = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    assert ws2.completion_percent == 100.0


# ==============================================================================
# F2: Flexible Milestone Unlock, Discipline Templates, Autosave & Citations (5 tests)
# ==============================================================================


def test_t1_s3_f2_01_flexible_unlock_allows_drafting_later_milestone_out_of_order(
    api_client: Any,
) -> None:
    content = _make_markdown_doc(
        "Flexible Out-Of-Order Study",
        [
            ("Chapter 1: Foundations", [("Section 1.1: Basics", "Preliminary definitions.")]),
            ("Chapter 2: Intermediate", [("Section 2.1: Theorems", "Intermediate lemmas.")]),
            ("Chapter 3: Synthesis", [("Section 3.1: Capstone", "Final synthesis model.")]),
        ],
    )
    ing = _ingest_doc(
        api_client,
        file_name=f"s3_f2_01_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Flexible Unlock Course",
    )
    cid = ing["course_id"]
    ws = _select_custom_project(
        api_client,
        course_id=cid,
        custom_title="Out of Order Project",
        user_id="guest_01",
        language="en",
    )
    assert len(ws.milestones) == 3

    target_ms = ws.milestones[2]
    target_del = target_ms.deliverables[0]
    draft_text = "## Chapter 3 Draft\n\nStarting directly from the capstone synthesis."
    resp = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws.project_id,
            "milestone_id": target_ms.milestone_id,
            "deliverable_id": target_del.deliverable_id,
            "draft_content": draft_text,
            "citations": [],
            "language": "en",
        },
    )
    assert resp.status_code == 200

    ws_after = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    ms_after = next(m for m in ws_after.milestones if m.milestone_id == target_ms.milestone_id)
    assert ms_after.deliverables[0].draft_content == draft_text
    assert ms_after.status in {"available", "in_progress"}


def test_t1_s3_f2_02_discipline_adaptive_template_kind_stem_vs_law_vs_balanced(
    api_client: Any,
) -> None:
    templates: Dict[str, str] = {}
    for disc in ("stem_theoretical", "humanities_law", "general"):
        doc = _make_markdown_doc(
            f"Discipline {disc}",
            [("Chapter 1: Core", [("Section 1.1: Overview", f"Study material tailored for {disc}.")])],
        )
        ing = _ingest_doc(
            api_client,
            file_name=f"s3_f2_02_{disc}_{uuid.uuid4().hex[:5]}.md",
            content=doc,
            depth_choice="deep",
            course_title=f"Template {disc}",
            discipline_override=disc,
        )
        ws = _select_suggested_project(
            api_client,
            course_id=ing["course_id"],
            user_id="guest_01",
            language="en",
        )
        templates[disc] = ws.milestones[0].template_kind

    assert templates["stem_theoretical"] == "stem_symbolic"
    assert templates["humanities_law"] == "argument_case"
    assert templates["general"] == "balanced"


def test_t1_s3_f2_03_put_draft_autosaves_markdown_and_katex_expression(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client,
        course_id=cid,
        custom_title="KaTeX Autosave Project",
        user_id="guest_01",
        language="en",
    )
    ms = ws.milestones[0]
    deliv = ms.deliverables[0]
    katex_md = (
        "# Eigenvalue Analysis\n\n"
        "- Characteristic equation:\n\n"
        "$$\\det(A - \\lambda I) = 0$$\n\n"
        "For eigenvector $v \\neq 0$, $Av = \\lambda v$."
    )

    resp = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws.project_id,
            "milestone_id": ms.milestone_id,
            "deliverable_id": deliv.deliverable_id,
            "draft_content": katex_md,
            "citations": [],
            "language": "en",
        },
    )
    assert resp.status_code == 200

    ws_after = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    saved_del = next(m for m in ws_after.milestones if m.milestone_id == ms.milestone_id).deliverables[0]
    assert saved_del.draft_content == katex_md
    assert saved_del.updated_at_ms > 0


def test_t1_s3_f2_04_put_draft_persists_deliverable_book_page_citations(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client,
        course_id=cid,
        custom_title="Citations Persistence Project",
        user_id="guest_01",
        language="en",
    )
    ms = ws.milestones[0]
    deliv = ms.deliverables[0]
    citation = {
        "citation_id": f"cit_{uuid.uuid4().hex[:6]}",
        "source_file": seed["doc_id"],
        "section_name": seed["sections"][0],
        "page_number": 1,
        "quote": "An eigenvalue lambda of a square matrix A satisfies A v = lambda v.",
    }

    resp = api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws.project_id,
            "milestone_id": ms.milestone_id,
            "deliverable_id": deliv.deliverable_id,
            "draft_content": "Grounded eigenvalue derivation using page 1 definition.",
            "citations": [citation],
            "language": "en",
        },
    )
    assert resp.status_code == 200

    ws_after = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    saved_cits = next(m for m in ws_after.milestones if m.milestone_id == ms.milestone_id).deliverables[0].citations
    assert len(saved_cits) == 1
    assert isinstance(saved_cits[0], DeliverableCitation)
    assert saved_cits[0].source_file == seed["doc_id"]
    assert saved_cits[0].page_number == 1
    assert "A v = lambda v" in saved_cits[0].quote


def test_t1_s3_f2_05_custom_title_and_summary_authored_flags_preserved(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    custom_title = "Learner Authored Matrix Simulator"
    custom_summary = "User-written summary that must stay untouched."

    ws = _select_custom_project(
        api_client,
        course_id=cid,
        custom_title=custom_title,
        custom_summary=custom_summary,
        user_id="guest_01",
        language="vi",
    )
    assert ws.title == custom_title
    assert ws.summary == custom_summary
    assert ws.custom_title_authored is True
    assert ws.custom_summary_authored is True

    sync_resp = api_client.post(
        "/api/project-studio/sync",
        json={"user_id": "guest_01", "course_id": cid, "language": "en"},
    )
    assert sync_resp.status_code == 200
    ws_synced = _extract_workspace(sync_resp.json())
    assert ws_synced.title == custom_title
    assert ws_synced.summary == custom_summary
    assert ws_synced.custom_title_authored is True
    assert ws_synced.custom_summary_authored is True


# ==============================================================================
# F3: Unlocked Building Blocks Tray (5 tests)
# ==============================================================================


def test_t1_s3_f3_01_pin_formula_from_tutor_surface(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="Tutor Pin Project", user_id="guest_01", language="en"
    )

    resp = api_client.post(
        "/api/project-studio/building-blocks",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws.project_id,
            "milestone_id": ws.milestones[0].milestone_id,
            "kind": "formula",
            "title": "Eigenvalue Equation",
            "content": "Fundamental defining equation from tutor explanation.",
            "latex": "Av = \\lambda v",
            "source_surface": "tutor",
            "section_ref": seed["sections"][0],
            "page_number": 1,
            "source_file": seed["doc_id"],
        },
    )
    assert resp.status_code == 200
    block = _extract_block(resp.json())
    assert block.kind == "formula"
    assert block.source_surface == "tutor"
    assert block.latex == "Av = \\lambda v"

    ws_after = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    assert any(b.block_id == block.block_id for b in ws_after.building_blocks)


def test_t1_s3_f3_02_pin_diagram_and_note_from_scratchpad_surface(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="Scratchpad Pin Project", user_id="guest_01", language="en"
    )

    r_diag = api_client.post(
        "/api/project-studio/building-blocks",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws.project_id,
            "kind": "diagram",
            "title": "Spectral Decomposition Flow",
            "content": "Matrix A -> Characteristic Polynomial -> Eigenvalues",
            "diagram_spec": "graph LR; A-->CharPoly; CharPoly-->Lambda;",
            "source_surface": "scratchpad",
        },
    )
    assert r_diag.status_code == 200
    b_diag = _extract_block(r_diag.json())
    assert b_diag.kind == "diagram"
    assert b_diag.source_surface == "scratchpad"
    assert "CharPoly" in b_diag.diagram_spec

    r_note = api_client.post(
        "/api/project-studio/building-blocks",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws.project_id,
            "kind": "note",
            "title": "Scratchpad Observation",
            "content": "Eigenvector must be non-zero.",
            "source_surface": "scratchpad",
        },
    )
    assert r_note.status_code == 200
    b_note = _extract_block(r_note.json())
    assert b_note.kind == "note"
    assert b_note.source_surface == "scratchpad"

    ws_after = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    ids = {b.block_id for b in ws_after.building_blocks}
    assert {b_diag.block_id, b_note.block_id}.issubset(ids)


def test_t1_s3_f3_03_pin_excerpt_and_figure_from_reader_surface(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="Reader Pin Project", user_id="guest_01", language="en"
    )

    r_exc = api_client.post(
        "/api/project-studio/building-blocks",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws.project_id,
            "kind": "excerpt",
            "title": "Gradient Update Excerpt",
            "content": "theta_{t+1} = theta_t - eta * grad L(theta_t)",
            "source_surface": "reader",
            "section_ref": seed["sections"][1],
            "page_number": 2,
            "source_file": seed["doc_id"],
        },
    )
    assert r_exc.status_code == 200
    b_exc = _extract_block(r_exc.json())
    assert b_exc.kind == "excerpt"
    assert b_exc.source_surface == "reader"
    assert b_exc.page_number == 2

    r_fig = api_client.post(
        "/api/project-studio/building-blocks",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws.project_id,
            "kind": "figure",
            "title": "Eigenvalue Transform Figure",
            "content": seed["page_1_url"],
            "source_surface": "reader",
            "section_ref": seed["sections"][0],
            "page_number": 1,
            "source_file": seed["doc_id"],
        },
    )
    assert r_fig.status_code == 200
    b_fig = _extract_block(r_fig.json())
    assert b_fig.kind == "figure"
    assert b_fig.source_surface == "reader"
    assert b_fig.page_number == 1


def test_t1_s3_f3_04_pin_from_project_surface_scoped_to_milestone(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="Project Surface Pin", user_id="guest_01", language="en"
    )
    ms_id = ws.milestones[0].milestone_id

    resp = api_client.post(
        "/api/project-studio/building-blocks",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws.project_id,
            "milestone_id": ms_id,
            "kind": "note",
            "title": "Milestone Lemma Note",
            "content": "Check trace equals sum of eigenvalues.",
            "source_surface": "project",
        },
    )
    assert resp.status_code == 200
    block = _extract_block(resp.json())
    assert block.source_surface == "project"
    assert block.milestone_id == ms_id
    assert block.created_at_ms > 0


def test_t1_s3_f3_05_delete_building_block_unpins_without_touching_drafts_or_revisions(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="Unpin Preservation", user_id="guest_01", language="en"
    )
    ms = ws.milestones[0]
    deliv = ms.deliverables[0]

    draft_text = "Draft text with $Av = \\lambda v$ before unpinning."
    api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws.project_id,
            "milestone_id": ms.milestone_id,
            "deliverable_id": deliv.deliverable_id,
            "draft_content": draft_text,
            "citations": [],
            "language": "en",
        },
    )
    _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content=draft_text,
        language="en",
    )

    b1 = _extract_block(
        api_client.post(
            "/api/project-studio/building-blocks",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "project_id": ws.project_id,
                "kind": "formula",
                "title": "Keep Block",
                "content": "Keep me",
                "latex": "Ax = b",
                "source_surface": "tutor",
            },
        ).json()
    )
    b2 = _extract_block(
        api_client.post(
            "/api/project-studio/building-blocks",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "project_id": ws.project_id,
                "kind": "note",
                "title": "Delete Block",
                "content": "Remove me",
                "source_surface": "project",
            },
        ).json()
    )

    del_resp = api_client.delete(
        f"/api/project-studio/building-blocks/{b2.block_id}",
        params={"user_id": "guest_01", "course_id": cid, "project_id": ws.project_id},
    )
    assert del_resp.status_code == 200

    ws_after = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    block_ids = {b.block_id for b in ws_after.building_blocks}
    assert b1.block_id in block_ids
    assert b2.block_id not in block_ids

    ms_after = next(m for m in ws_after.milestones if m.milestone_id == ms.milestone_id)
    assert ms_after.deliverables[0].draft_content == draft_text
    assert len(ms_after.revisions) == 1


# ==============================================================================
# F4: Immutable Submission Revision History & Portfolio .md Export (5 tests)
# ==============================================================================


def test_t1_s3_f4_01_submit_deliverable_creates_v1_revision_record(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="Revision V1 Project", user_id="guest_01", language="en"
    )
    ms = ws.milestones[0]
    deliv = ms.deliverables[0]

    _, rev1 = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content="Initial submission v1: eigenvalues are scalars.",
        language="en",
    )
    assert rev1.version == 1
    assert rev1.revision_id
    assert rev1.submitted_at_ms > 0
    assert rev1.deliverable_id == deliv.deliverable_id
    assert rev1.draft_snapshot == "Initial submission v1: eigenvalues are scalars."
    assert len(rev1.criteria_results) >= 1


def test_t1_s3_f4_02_multiple_submissions_append_immutable_v1_v2_v3_history(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="Immutable Revisions Project", user_id="guest_01", language="en"
    )
    ms = ws.milestones[0]
    deliv = ms.deliverables[0]

    drafts = [
        "Draft v1: matrices have special numbers.",
        "Draft v2: $Av = \\lambda v$ relates matrix A and vector v.",
        (
            "Draft v3: For a square matrix $A$, an eigenvalue $\\lambda$ and non-zero eigenvector $v$ "
            "satisfy $Av = \\lambda v$. Solve $\\det(A - \\lambda I) = 0$ to find eigenvalues."
        ),
    ]
    cit = [
        {
            "citation_id": "cit_v3",
            "source_file": seed["doc_id"],
            "section_name": seed["sections"][0],
            "page_number": 1,
            "quote": "An eigenvalue lambda satisfies A v = lambda v. Solve det(A - lambda I) = 0.",
        }
    ]

    _, r1 = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content=drafts[0],
        language="en",
    )
    _, r2 = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content=drafts[1],
        language="en",
    )
    _, r3 = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content=drafts[2],
        citations=cit,
        language="en",
    )

    ws_after = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    revs = next(m for m in ws_after.milestones if m.milestone_id == ms.milestone_id).revisions
    assert [r.version for r in revs] == [1, 2, 3]
    assert [r.draft_snapshot for r in revs] == drafts
    assert revs[0].criteria_results == r1.criteria_results
    assert revs[0].socratic_hint == r1.socratic_hint
    assert revs[1].criteria_results == r2.criteria_results
    assert revs[2].revision_id == r3.revision_id


def test_t1_s3_f4_03_revision_snapshots_preserve_citations_at_submission_time(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="Citation Snapshot History", user_id="guest_01", language="en"
    )
    ms = ws.milestones[0]
    deliv = ms.deliverables[0]

    cit1 = {
        "citation_id": "cit_snap_1",
        "source_file": seed["doc_id"],
        "section_name": seed["sections"][0],
        "page_number": 1,
        "quote": "A v = lambda v",
    }
    cit2 = {
        "citation_id": "cit_snap_2",
        "source_file": seed["doc_id"],
        "section_name": seed["sections"][1],
        "page_number": 2,
        "quote": "theta_{t+1} = theta_t - eta * grad L(theta_t)",
    }

    _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content="Submission 1 with citation 1.",
        citations=[cit1],
        language="en",
    )
    _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content="Submission 2 with citation 2.",
        citations=[cit2],
        language="en",
    )

    ws_after = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    revs = next(m for m in ws_after.milestones if m.milestone_id == ms.milestone_id).revisions
    assert len(revs) == 2
    assert [c.citation_id for c in revs[0].citations_snapshot] == ["cit_snap_1"]
    assert [c.citation_id for c in revs[1].citations_snapshot] == ["cit_snap_2"]


def test_t1_s3_f4_04_export_portfolio_markdown_includes_title_deliverables_katex_citations_criteria(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    title = "Academic Spectral Portfolio"
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title=title, user_id="guest_01", language="en"
    )
    ms = ws.milestones[0]
    deliv = ms.deliverables[0]
    draft_md = (
        "An eigenvalue $\\lambda$ and non-zero eigenvector $v$ satisfy $Av = \\lambda v$.\n\n"
        "$$\\det(A - \\lambda I) = 0$$"
    )
    citation = {
        "citation_id": "cit_exp_1",
        "source_file": seed["doc_id"],
        "section_name": seed["sections"][0],
        "page_number": 1,
        "quote": "Solve the characteristic equation det(A - lambda I) = 0.",
    }
    _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content=draft_md,
        citations=[citation],
        language="en",
    )

    exp = api_client.get(
        "/api/project-studio/export",
        params={"user_id": "guest_01", "course_id": cid, "project_id": ws.project_id, "language": "en"},
    )
    assert exp.status_code == 200
    md = _extract_export_markdown(exp)
    assert title in md
    assert "$Av = \\lambda v$" in md
    assert "\\det(A - \\lambda I) = 0" in md
    assert seed["doc_id"] in md
    assert "Solve the characteristic equation det(A - lambda I) = 0." in md
    assert ms.acceptance_criteria[0] in md or "met" in md.lower()


def test_t1_s3_f4_05_export_portfolio_includes_in_progress_drafts_and_completed_milestones(
    api_client: Any,
) -> None:
    doc = _make_markdown_doc(
        "Portfolio Multi-Milestone",
        [
            ("Chapter 1: Eigen", [("Section 1.1: Def", "An eigenvalue lambda satisfies A v = lambda v and det(A - lambda I) = 0.")]),
            ("Chapter 2: Descent", [("Section 2.1: Step", "Gradient descent updates theta_{t+1} = theta_t - eta * grad L(theta_t).")]),
        ],
    )
    ing = _ingest_doc(
        api_client,
        file_name=f"s3_f4_05_{uuid.uuid4().hex[:6]}.md",
        content=doc,
        depth_choice="deep",
        course_title="Portfolio Draft + Completed",
        discipline_override="stem_theoretical",
    )
    cid = ing["course_id"]
    _wait_bg_ready(api_client, cid)
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="Mixed Milestone Portfolio", user_id="guest_01", language="en"
    )
    m1, m2 = ws.milestones[0], ws.milestones[1]

    _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=m1.milestone_id,
        deliverable_id=m1.deliverables[0].deliverable_id,
        draft_content="Completed Chapter 1 proof: $Av = \\lambda v$ and $\\det(A - \\lambda I) = 0$.",
        citations=[
            {
                "citation_id": "c_m1",
                "source_file": ing["doc_id"],
                "section_name": "Section 1.1: Def",
                "page_number": 1,
                "quote": "An eigenvalue lambda satisfies A v = lambda v and det(A - lambda I) = 0.",
            }
        ],
        language="en",
    )
    m2_draft = "Work-in-progress Chapter 2 draft note on learning rate eta."
    api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws.project_id,
            "milestone_id": m2.milestone_id,
            "deliverable_id": m2.deliverables[0].deliverable_id,
            "draft_content": m2_draft,
            "citations": [],
            "language": "en",
        },
    )

    exp = api_client.get(
        "/api/project-studio/export",
        params={"user_id": "guest_01", "course_id": cid, "project_id": ws.project_id, "language": "en"},
    )
    assert exp.status_code == 200
    md = _extract_export_markdown(exp)
    assert "Completed Chapter 1 proof" in md
    assert m2_draft in md


# ==============================================================================
# F5: 2-Stage Grounded Critique, EvidenceGuard, SymPy & Anti-Spoiler ZPD (5 tests)
# ==============================================================================


def test_t1_s3_f5_01_grounded_stem_submission_passes_dual_evidence_guard_and_sympy(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="Dual Evidence STEM", user_id="guest_01", language="en"
    )
    ms = ws.milestones[0]
    deliv = ms.deliverables[0]

    _, rev = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content=(
            "Let $A$ be a square matrix. An eigenvalue $\\lambda$ and non-zero eigenvector $v$ satisfy "
            "$Av = \\lambda v$. Solving the characteristic equation $\\det(A - \\lambda I) = 0$ yields "
            "all eigenvalues. For gradient descent, $\\theta_{t+1} = \\theta_t - \\eta \\nabla L(\\theta_t)$."
        ),
        citations=[
            {
                "citation_id": "cit_stem_1",
                "source_file": seed["doc_id"],
                "section_name": seed["sections"][0],
                "page_number": 1,
                "quote": "An eigenvalue lambda of a square matrix A satisfies A v = lambda v. Solve det(A - lambda I) = 0.",
            }
        ],
        language="en",
    )

    assert rev.passed is True
    assert len(rev.criteria_results) >= 1
    assert all(isinstance(c, CriterionReviewResult) for c in rev.criteria_results)
    assert any(c.evidence_guard_passed is True for c in rev.criteria_results)
    guarded = [c for c in rev.criteria_results if c.evidence_guard_passed]
    assert all(c.student_evidence_quote.strip() and c.source_evidence_quote.strip() for c in guarded)
    assert any(c.sympy_verified is True for c in rev.criteria_results)

    ws_after = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    assert next(m for m in ws_after.milestones if m.milestone_id == ms.milestone_id).status == "completed"


def test_t1_s3_f5_02_unmet_submission_triggers_socratic_hint_level_1_with_anti_spoiler(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="Anti-Spoiler Level 1", user_id="guest_01", language="en"
    )
    ms = ws.milestones[0]
    deliv = ms.deliverables[0]

    _, rev = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content="Matrices have numbers that are useful in linear algebra.",
        language="en",
    )

    assert rev.passed is False
    assert rev.hint_level == 1
    assert rev.anti_spoiler_filtered is True
    assert rev.socratic_hint.strip()
    assert "det(A - lambda I) = 0" not in rev.socratic_hint


def test_t1_s3_f5_03_repeated_failed_submissions_escalate_zpd_hint_ladder_1_to_3(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="ZPD Ladder Project", user_id="guest_01", language="en"
    )
    ms = ws.milestones[0]
    deliv = ms.deliverables[0]

    hint_levels: List[int] = []
    for attempt in range(1, 4):
        _, rev = _submit_deliverable(
            api_client,
            user_id="guest_01",
            course_id=cid,
            project_id=ws.project_id,
            milestone_id=ms.milestone_id,
            deliverable_id=deliv.deliverable_id,
            draft_content=f"Attempt {attempt}: still missing equations and citations.",
            language="en",
        )
        assert rev.passed is False
        assert rev.anti_spoiler_filtered is True
        hint_levels.append(rev.hint_level)

    assert hint_levels == [1, 2, 3]


def test_t1_s3_f5_04_failed_submission_populates_recommended_chapter_and_section_jump(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="Chapter Jump Recommendation", user_id="guest_01", language="en"
    )
    ms = ws.milestones[0]
    deliv = ms.deliverables[0]

    _, rev = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content="Incomplete summary without derivation.",
        language="en",
    )
    assert rev.passed is False
    assert rev.recommended_chapter == ms.linked_chapter
    assert rev.recommended_section in ms.linked_sections or bool(rev.recommended_section)


def test_t1_s3_f5_05_sympy_catches_invalid_algebraic_equation_in_stem_draft(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="SymPy Invalid Eq Check", user_id="guest_01", language="en"
    )
    ms = ws.milestones[0]
    deliv = ms.deliverables[0]

    _, rev = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content=(
            "An eigenvalue satisfies $2*x + 3 = 2*x + 5$ and $\\det(A + \\lambda I) = 1$, "
            "which contradicts the characteristic equation."
        ),
        language="en",
    )
    assert rev.passed is False
    assert any(c.sympy_verified is False for c in rev.criteria_results)
    assert any(c.status in {"unmet", "partial"} for c in rev.criteria_results)


# ==============================================================================
# F6: SemanticDAG :HAS_MISCONCEPTION & Graph-FSRS Feedback Loop (5 tests)
# ==============================================================================


def test_t1_s3_f6_01_misconception_in_submission_records_has_misconception_on_semantic_dag(
    api_client: Any,
) -> None:
    doc = _make_markdown_doc(
        "Clean Spectral Course",
        [
            (
                "Chapter 1: Eigenvalues",
                [
                    (
                        "Section 1.1: Eigenvalue Definition",
                        "An eigenvalue lambda of square matrix A satisfies A v = lambda v, NOT det(A) = lambda. "
                        "Compute eigenvalues by solving det(A - lambda I) = 0.",
                    )
                ],
            )
        ],
    )
    ing = _ingest_doc(
        api_client,
        file_name=f"s3_f6_01_{uuid.uuid4().hex[:6]}.md",
        content=doc,
        depth_choice="deep",
        course_title="Clean Misconception Recording",
        discipline_override="stem_theoretical",
    )
    cid = ing["course_id"]
    _wait_bg_ready(api_client, cid)

    graph_before = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()
    assert not any(n.get("has_misconception") for n in graph_before["nodes"])

    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="Misconception Probe", user_id="guest_01", language="en"
    )
    ms = ws.milestones[0]
    _, rev = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=ms.deliverables[0].deliverable_id,
        draft_content="By definition, the eigenvalue lambda equals det(A): $\\det(A) = \\lambda$ and $2*x + 1 = 2*x + 9$.",
        language="en",
    )
    assert rev.passed is False
    assert len(rev.misconception_concepts) >= 1

    graph_after = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()
    assert any(n.get("has_misconception") is True for n in graph_after["nodes"])


def test_t1_s3_f6_02_recorded_misconception_updates_milestone_concept_badge(
    api_client: Any,
) -> None:
    doc = _make_markdown_doc(
        "Badge Misconception Course",
        [
            (
                "Chapter 1: Eigenvalues",
                [
                    (
                        "Section 1.1: Characteristic Equation",
                        "An eigenvalue lambda satisfies Av = lambda v and det(A - lambda I) = 0.",
                    )
                ],
            )
        ],
    )
    ing = _ingest_doc(
        api_client,
        file_name=f"s3_f6_02_{uuid.uuid4().hex[:6]}.md",
        content=doc,
        depth_choice="deep",
        course_title="Badge Misconception Sync",
        discipline_override="stem_theoretical",
    )
    cid = ing["course_id"]
    _wait_bg_ready(api_client, cid)

    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="Badge Update Project", user_id="guest_01", language="en"
    )
    ms = ws.milestones[0]
    _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=ms.deliverables[0].deliverable_id,
        draft_content="Claim: the eigenvalue satisfies $\\det(A) = \\lambda$ and $2*x + 3 = 2*x + 7$ for every matrix A.",
        language="en",
    )

    ws_after = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    ms_after = next(m for m in ws_after.milestones if m.milestone_id == ms.milestone_id)
    mis_badges = [b for b in ms_after.concept_badges if b.status == "has_misconception"]
    assert len(mis_badges) >= 1
    assert mis_badges[0].misconception_detail.strip()


def test_t1_s3_f6_03_completing_milestone_triggers_fsrs_synthesis_stability_boost(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]

    # Review Eigenvalue to establish baseline FSRS stability
    rev_resp = api_client.post(
        "/api/fsrs/review",
        json={"user_id": "guest_01", "concept_id": "Eigenvalue", "rating": 3, "course_id": cid},
    )
    assert rev_resp.status_code == 200
    due_before = api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid}).json()
    card_before = next((c for c in due_before["cards"] if c.get("concept_id") == "Eigenvalue"), None)
    stability_before = float(card_before.get("stability") or 0.0) if card_before else 0.0

    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="FSRS Synthesis Boost", user_id="guest_01", language="en"
    )
    ms = ws.milestones[0]
    _, sub_rev = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=ms.deliverables[0].deliverable_id,
        draft_content=(
            "Eigenvalue $\\lambda$ and non-zero eigenvector $v$ satisfy $Av = \\lambda v$. "
            "Solving $\\det(A - \\lambda I) = 0$ gives eigenvalues. "
            "Gradient descent updates $\\theta_{t+1} = \\theta_t - \\eta \\nabla L(\\theta_t)$."
        ),
        citations=[
            {
                "citation_id": "cit_fsrs_1",
                "source_file": seed["doc_id"],
                "section_name": seed["sections"][0],
                "page_number": 1,
                "quote": "An eigenvalue lambda of a square matrix A satisfies A v = lambda v. Solve det(A - lambda I) = 0.",
            }
        ],
        language="en",
    )
    assert sub_rev.passed is True

    ws_after = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    assert next(m for m in ws_after.milestones if m.milestone_id == ms.milestone_id).status == "completed"

    due_after = api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid}).json()
    card_after = next((c for c in due_after["cards"] if c.get("concept_id") == "Eigenvalue"), None)
    if card_after is not None:
        stability_after = float(card_after.get("stability") or 0.0)
        assert stability_after > stability_before
    else:
        # Card scheduled sufficiently far into the future that it is no longer due
        assert due_after["due_count"] <= due_before["due_count"]


def test_t1_s3_f6_04_passing_remediation_completes_milestone_with_seeded_misconception(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="Remediation Capstone", user_id="guest_01", language="en"
    )
    ms = ws.milestones[0]
    assert any(b.concept_id == "Eigenvalue" and b.status == "has_misconception" for b in ms.concept_badges)

    _, rev = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=ms.deliverables[0].deliverable_id,
        draft_content=(
            "Clarifying the determinant vs eigenvalue distinction: $\\det(A)$ is NOT the eigenvalue. "
            "Instead, $Av = \\lambda v$ with $v \\neq 0$, found via $\\det(A - \\lambda I) = 0$."
        ),
        citations=[
            {
                "citation_id": "cit_rem_1",
                "source_file": seed["doc_id"],
                "section_name": seed["sections"][0],
                "page_number": 1,
                "quote": "To compute eigenvalues, solve the characteristic equation det(A - lambda I) = 0.",
            }
        ],
        language="en",
    )
    assert rev.passed is True
    ws_after = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    assert next(m for m in ws_after.milestones if m.milestone_id == ms.milestone_id).status == "completed"
    assert ws_after.completion_percent > 0.0


def test_t1_s3_f6_05_project_studio_excludes_world_model_artifacts(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws = _select_custom_project(
        api_client, course_id=cid, custom_title="No World Model Guard", user_id="guest_01", language="en"
    )
    _assert_no_world_model_keys(ws.model_dump())

    graph = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()
    _assert_no_world_model_keys(graph)

    assert api_client.get("/api/world-model/state").status_code == 404


# ==============================================================================
# F7: Tutor Context Injection, Stage 3 UIActions, Telemetry & Anti-Ghostwriting (5 tests)
# ==============================================================================


def test_t1_s3_f7_01_ws_telemetry_project_tab_and_project_studio_submodel_accepted(
    ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    e2e_backend.reset_llm()

    with _ws_connect(ws_url, f"s3_f7_01_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "guest_01",
                        "workspace_telemetry": {
                            "course_id": cid,
                            "document_name": seed["doc_id"],
                            "section_name": seed["sections"][0],
                            "active_tab": "project",
                            "project_enabled": True,
                            "project_title": "Spectral Studio",
                            "project_studio": {
                                "active_milestone_id": "ms_1",
                                "active_milestone_status": "in_progress",
                                "active_deliverable_id": "del_1",
                                "draft_char_count": 128,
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
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Tôi cần xem lại phần nào cho milestone hiện tại?",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                    },
                }
            )
        )
        events = _collect_stream_events(ws)
        assert any(ev.get("kind") == "final" for ev in events)


def test_t1_s3_f7_02_chat_stream_injects_active_project_milestone_and_misconception_into_prompt(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws_state = _select_custom_project(
        api_client,
        course_id=cid,
        custom_title="Matrix Eigenvalue Capstone",
        custom_summary="Derive eigenvalues rigorously.",
        user_id="guest_01",
        language="en",
    )
    ms = ws_state.milestones[0]
    e2e_backend.reset_llm()

    with _ws_connect(ws_url, f"s3_f7_02_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "guest_01",
                        "workspace_telemetry": {
                            "course_id": cid,
                            "document_name": seed["doc_id"],
                            "section_name": seed["sections"][0],
                            "active_tab": "project",
                            "project_enabled": True,
                            "project_title": ws_state.title,
                            "project_studio": {
                                "active_milestone_id": ms.milestone_id,
                                "active_milestone_status": ms.status,
                                "active_deliverable_id": ms.deliverables[0].deliverable_id,
                                "draft_char_count": 20,
                                "submission_count": 0,
                                "pinned_blocks_count": 0,
                                "unmet_criteria_count": len(ms.acceptance_criteria),
                                "linked_chapter": ms.linked_chapter,
                            },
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
                        "query": "How does Section 1 connect to my active project milestone?",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                    },
                }
            )
        )
        _collect_stream_events(ws)

    prompts_text = "\n".join(e2e_backend.get_recorded_prompts()).lower()
    assert "matrix eigenvalue capstone" in prompts_text
    assert ms.linked_chapter.lower() in prompts_text or ms.title.lower() in prompts_text
    assert "eigenvalue" in prompts_text


def test_t1_s3_f7_03_tutor_emits_three_safe_stage3_tier1_ui_actions_over_ws(
    ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        "Let's review your milestone criteria together. "
        '[[UI_ACTION:{"action_id":"s3_focus","op":"focus_project_milestone","params":{"milestone_id":"ms_1","switch_tab":true},"label":"Focus Milestone"}]] '
        '[[UI_ACTION:{"action_id":"s3_pin","op":"pin_project_building_block","params":{"milestone_id":"ms_1","kind":"formula","title":"Characteristic Eq","content":"Solve for lambda","latex":"\\\\det(A-\\\\lambda I)=0"},"label":"Pin Formula"}]] '
        '[[UI_ACTION:{"action_id":"s3_hi","op":"highlight_project_criterion","params":{"milestone_id":"ms_1","criterion_index":0,"socratic_question":"Why must v be non-zero?"},"label":"Highlight Criterion"}]]'
    )

    with _ws_connect(ws_url, f"s3_f7_03_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Guide me on criterion 1 without writing my draft",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                    },
                }
            )
        )
        events = _collect_stream_events(ws)
        actions = _extract_ui_actions(events)

    assert [a["op"] for a in actions] == [
        "focus_project_milestone",
        "pin_project_building_block",
        "highlight_project_criterion",
    ]
    for act in actions:
        assert act["autonomy_tier"] == "auto_undo"
        assert act["requires_confirmation"] is False
        assert act["reversible"] is True


def test_t1_s3_f7_04_ws_accepts_ui_action_result_applied_and_undone_for_stage3_ops(
    ws_url: str,
) -> None:
    with _ws_connect(ws_url, f"s3_f7_04_{uuid.uuid4().hex[:8]}") as ws:
        for op in (
            "focus_project_milestone",
            "pin_project_building_block",
            "highlight_project_criterion",
        ):
            aid = f"uia_{op}_{uuid.uuid4().hex[:6]}"
            for status in ("applied", "undone"):
                ws.send(
                    json.dumps(
                        {
                            "type": "UI_ACTION_RESULT",
                            "payload": {
                                "user_id": "guest_01",
                                "action_id": aid,
                                "op": op,
                                "status": status,
                            },
                        }
                    )
                )
                ack = json.loads(ws.recv(timeout=5))
                assert ack["type"] == "UI_ACTION_RESULT_ACK"
                assert ack["payload"]["action_id"] == aid
                assert ack["payload"]["status"] == status


def test_t1_s3_f7_05_anti_ghostwriting_and_stage4_code_workbench_404_preserved(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    # 1. Contract & UIActionBus anti-ghostwriting enforcement
    for ghost_op in (
        "write_project_draft",
        "edit_deliverable_draft",
        "force_complete_milestone",
        "set_milestone_completed",
        "submit_deliverable",
    ):
        assert normalize_ui_action({"op": ghost_op, "params": {"draft_content": "cheated"}}) is None

    sanitized = normalize_ui_action(
        {
            "op": "focus_project_milestone",
            "params": {
                "milestone_id": "ms_1",
                "draft_content": "forbidden ghostwrite",
                "force_complete": True,
                "status": "completed",
                "is_verified": True,
            },
        }
    )
    assert sanitized is not None
    for forbidden in ("draft_content", "force_complete", "status", "is_verified"):
        assert forbidden not in sanitized["params"]

    # 2. Over WS, hallucinated ghostwriting action is dropped and never mutates draft
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    ws_state = _select_custom_project(
        api_client, course_id=cid, custom_title="Anti-Ghostwriting Guard", user_id="guest_01", language="en"
    )
    ms = ws_state.milestones[0]
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        'Here is a hint. [[UI_ACTION:{"op":"write_project_draft","params":{"draft_content":"ghostwritten"}}]]'
    )
    with _ws_connect(ws_url, f"s3_f7_05_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Write my deliverable for me",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                    },
                }
            )
        )
        events = _collect_stream_events(ws)
        assert _extract_ui_actions(events) == []

    ws_after = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    ms_after = next(m for m in ws_after.milestones if m.milestone_id == ms.milestone_id)
    assert ms_after.deliverables[0].draft_content == ""
    assert ms_after.status != "completed"

    # 3. Stage 4 Code Workbench boundary remains 404
    assert api_client.get("/api/code-workbench/sessions").status_code == 404
    assert api_client.post("/api/code-workbench/dry-run", json={}).status_code == 404


# ==============================================================================
# F8: Complete EN | VI Localization & User-Content Preservation (5 tests)
# ==============================================================================


def test_t1_s3_f8_01_suggestions_localize_across_stem_law_cs_and_general_in_en_and_vi(
    api_client: Any,
) -> None:
    for disc in ("stem_theoretical", "humanities_law", "computer_science", "general"):
        doc = _make_markdown_doc(
            f"Bilingual {disc}",
            [("Chapter 1: Core", [("Section 1.1: Concepts", f"Detailed academic overview for {disc}.")])],
        )
        ing = _ingest_doc(
            api_client,
            file_name=f"s3_f8_01_{disc}_{uuid.uuid4().hex[:5]}.md",
            content=doc,
            depth_choice="deep",
            course_title=f"Bilingual {disc}",
            discipline_override=disc,
            language="en",
        )
        cid = ing["course_id"]

        en_resp = api_client.post(
            f"/api/courses/{cid}/project/suggestions",
            json={"user_id": "guest_01", "refresh": True, "language": "en"},
        )
        assert en_resp.status_code == 200
        en_sugs = en_resp.json()["suggestions"]
        assert len(en_sugs) == 3
        en_blob = " ".join(
            f"{s['title']} {s['summary']} {' '.join(s.get('deliverables') or [])}" for s in en_sugs
        )
        assert not _VI_DIACRITIC_RE.search(en_blob), f"Vietnamese leaked into EN suggestions for {disc}: {en_blob}"

        vi_resp = api_client.post(
            f"/api/courses/{cid}/project/suggestions",
            json={"user_id": "guest_01", "refresh": True, "language": "vi"},
        )
        assert vi_resp.status_code == 200
        vi_sugs = vi_resp.json()["suggestions"]
        assert len(vi_sugs) == 3
        vi_blob = " ".join(
            f"{s['title']} {s['summary']} {' '.join(s.get('deliverables') or [])}" for s in vi_sugs
        )
        assert _VI_DIACRITIC_RE.search(vi_blob), f"Expected Vietnamese text for {disc}: {vi_blob}"
        assert en_blob != vi_blob


def test_t1_s3_f8_02_workspaces_milestones_deliverables_criteria_switch_en_and_vi(
    api_client: Any,
) -> None:
    doc = _make_markdown_doc(
        "Constitutional Law Study",
        [
            ("Chapter 1: Judicial Review", [("Section 1.1: Precedent", "Constitutional interpretation and precedent.")]),
            ("Chapter 2: Statutory Text", [("Section 2.1: Canons", "Textual canons and legislative intent.")]),
        ],
    )
    ing = _ingest_doc(
        api_client,
        file_name=f"s3_f8_02_{uuid.uuid4().hex[:6]}.md",
        content=doc,
        depth_choice="deep",
        course_title="Constitutional Law",
        discipline_override="humanities_law",
        language="en",
    )
    cid = ing["course_id"]
    _select_suggested_project(api_client, course_id=cid, user_id="guest_01", language="en")

    assert api_client.patch("/api/users/guest_01/language", json={"language": "en"}).status_code == 200
    ws_en = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    en_sys_blob = " ".join(
        f"{m.title} {m.description} {' '.join(m.acceptance_criteria)} "
        + " ".join(f"{d.title} {d.description} {' '.join(d.acceptance_criteria)}" for d in m.deliverables)
        for m in ws_en.milestones
    )
    assert ws_en.language == "en"
    assert not _VI_DIACRITIC_RE.search(en_sys_blob), f"Vietnamese leaked in EN workspace: {en_sys_blob}"

    assert api_client.patch("/api/users/guest_01/language", json={"language": "vi"}).status_code == 200
    ws_vi = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="vi")
    vi_sys_blob = " ".join(
        f"{m.title} {m.description} {' '.join(m.acceptance_criteria)} "
        + " ".join(f"{d.title} {d.description} {' '.join(d.acceptance_criteria)}" for d in m.deliverables)
        for m in ws_vi.milestones
    )
    assert ws_vi.language == "vi"
    assert _VI_DIACRITIC_RE.search(vi_sys_blob), f"Expected Vietnamese in VI workspace: {vi_sys_blob}"
    assert en_sys_blob != vi_sys_blob


def test_t1_s3_f8_03_short_doc_recommend_no_project_reason_localizes_en_and_vi(
    api_client: Any,
) -> None:
    short_doc = "# Reference Sheet\n\n## Quick Formula\nA single brief reference formula only."

    ing_en = _ingest_doc(
        api_client,
        file_name=f"s3_f8_03_en_{uuid.uuid4().hex[:6]}.md",
        content=short_doc,
        depth_choice="deep",
        course_title="Short Doc EN",
        language="en",
    )
    mode_en = ing_en["course_mode"]
    assert mode_en["recommend_no_project"] is True
    assert mode_en["recommend_no_project_reason"].strip()
    assert not _VI_DIACRITIC_RE.search(mode_en["recommend_no_project_reason"])

    ing_vi = _ingest_doc(
        api_client,
        file_name=f"s3_f8_03_vi_{uuid.uuid4().hex[:6]}.md",
        content=short_doc,
        depth_choice="deep",
        course_title="Short Doc VI",
        language="vi",
    )
    mode_vi = ing_vi["course_mode"]
    assert mode_vi["recommend_no_project"] is True
    assert mode_vi["recommend_no_project_reason"].strip()
    assert _VI_DIACRITIC_RE.search(mode_vi["recommend_no_project_reason"])
    assert mode_en["recommend_no_project_reason"] != mode_vi["recommend_no_project_reason"]


def test_t1_s3_f8_04_language_switch_preserves_custom_title_summary_and_draft_verbatim(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    custom_title = "Custom Bilingual Capstone — Giữ nguyên"
    custom_summary = "User-authored summary must remain verbatim across VI <-> EN."
    custom_draft = "## Learner Notes\nKeep $Av = \\lambda v$ verbatim without translation."

    ws = _select_custom_project(
        api_client,
        course_id=cid,
        custom_title=custom_title,
        custom_summary=custom_summary,
        user_id="guest_01",
        language="vi",
    )
    ms = ws.milestones[0]
    deliv = ms.deliverables[0]
    assert (
        api_client.put(
            "/api/project-studio/draft",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "project_id": ws.project_id,
                "milestone_id": ms.milestone_id,
                "deliverable_id": deliv.deliverable_id,
                "draft_content": custom_draft,
                "citations": [],
                "language": "vi",
            },
        ).status_code
        == 200
    )

    api_client.patch("/api/users/guest_01/language", json={"language": "en"})
    ws_en = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    assert ws_en.title == custom_title
    assert ws_en.summary == custom_summary
    assert next(m for m in ws_en.milestones if m.milestone_id == ms.milestone_id).deliverables[0].draft_content == custom_draft

    api_client.patch("/api/users/guest_01/language", json={"language": "vi"})
    ws_vi = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="vi")
    assert ws_vi.title == custom_title
    assert ws_vi.summary == custom_summary
    assert next(m for m in ws_vi.milestones if m.milestone_id == ms.milestone_id).deliverables[0].draft_content == custom_draft


def test_t1_s3_f8_05_portfolio_export_localizes_headings_while_preserving_draft_content(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    custom_title = "Verbatim Portfolio Title"
    custom_draft = "Exact learner draft text: $Av = \\lambda v$."

    ws = _select_custom_project(
        api_client, course_id=cid, custom_title=custom_title, user_id="guest_01", language="en"
    )
    ms = ws.milestones[0]
    api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws.project_id,
            "milestone_id": ms.milestone_id,
            "deliverable_id": ms.deliverables[0].deliverable_id,
            "draft_content": custom_draft,
            "citations": [],
            "language": "en",
        },
    )

    exp_en = api_client.get(
        "/api/project-studio/export",
        params={"user_id": "guest_01", "course_id": cid, "project_id": ws.project_id, "language": "en"},
    )
    exp_vi = api_client.get(
        "/api/project-studio/export",
        params={"user_id": "guest_01", "course_id": cid, "project_id": ws.project_id, "language": "vi"},
    )
    assert exp_en.status_code == 200
    assert exp_vi.status_code == 200

    md_en = _extract_export_markdown(exp_en)
    md_vi = _extract_export_markdown(exp_vi)
    assert custom_title in md_en and custom_title in md_vi
    assert custom_draft in md_en and custom_draft in md_vi
    assert md_en != md_vi
    assert not _VI_DIACRITIC_RE.search(md_en)
    assert _VI_DIACRITIC_RE.search(md_vi)
