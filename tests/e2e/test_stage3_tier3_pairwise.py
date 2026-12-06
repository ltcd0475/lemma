"""Tier 3 Pairwise Cross-Feature Integration E2E Tests for Lemma Stage 3 (10 tests).

Verifies non-trivial cross-feature interactions across Stage 3 Project Studio
requirements (R1–R5 / F1–F8) through public REST APIs, WebSocket `/api/ws/session/{id}`,
Graph-FSRS, SemanticDAG, and frozen public contract schemas.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import re
import time
from typing import Any, Dict, Iterator, List, Optional, Tuple
import uuid

import pytest

from core.extension_contracts import (
    ProjectBuildingBlock,
    ProjectStudioWorkspace,
    ProjectSubmissionRevision,
)
from core.schemas import ProjectStudioTelemetry, WorkspaceTelemetrySnapshot
from runtime.ui_action_bus import normalize_ui_action

pytestmark = [pytest.mark.e2e]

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
            ms = last_body.get("mode_state") or {}
            if ms.get("bg_extraction_status") == "completed" and ms.get("deep_ready") is True:
                return last_body
        time.sleep(0.1)
    raise AssertionError(f"Timed out waiting for bg extraction on {course_id}: {last_body}")


def _extract_workspace(payload: Any) -> ProjectStudioWorkspace:
    assert isinstance(payload, dict), f"Expected JSON dict, got {type(payload)}"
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
    language: str = "en",
) -> ProjectStudioWorkspace:
    resp = api_client.get(
        "/api/project-studio/workspaces",
        params={"user_id": user_id, "course_id": course_id, "language": language},
    )
    assert resp.status_code == 200, f"GET /api/project-studio/workspaces failed ({resp.status_code}): {resp.text}"
    return _extract_workspace(resp.json())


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
    language: str = "en",
) -> ProjectSubmissionRevision:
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
    assert resp.status_code == 200, f"POST /api/project-studio/deliverables failed ({resp.status_code}): {resp.text}"
    body = resp.json()
    if isinstance(body.get("revision"), dict):
        return ProjectSubmissionRevision.model_validate(body["revision"])
    if isinstance(body.get("milestone"), dict) and body["milestone"].get("revisions"):
        return ProjectSubmissionRevision.model_validate(body["milestone"]["revisions"][-1])
    ws = _fetch_workspace(api_client, course_id=course_id, user_id=user_id, language=language)
    ms = next(m for m in ws.milestones if m.milestone_id == milestone_id)
    assert ms.revisions
    return ms.revisions[-1]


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
    seen: set[str] = set()
    for a in actions:
        aid = str(a.get("action_id") or "")
        if aid and aid in seen:
            continue
        if aid:
            seen.add(aid)
        deduped.append(a)
    return deduped


def test_t3_s3_01_sync_flexible_draft_and_dag_badge_transitions(
    api_client: Any,
) -> None:
    doc = _make_markdown_doc(
        "Pairwise Sync + Flexible + Badges",
        [
            ("Chapter 1: Matrices", [("Section 1.1: Rank", "Matrix rank equals pivot count.")]),
            ("Chapter 2: Spectra", [("Section 2.1: Eigenvalues", "Eigenvalues solve det(A - lambda I) = 0.")]),
        ],
    )
    ing = _ingest_doc(
        api_client,
        file_name=f"t3_s3_01_{uuid.uuid4().hex[:6]}.md",
        content=doc,
        depth_choice="deep",
        course_title="Pairwise F1+F2+F6",
        language="en",
    )
    cid = ing["course_id"]
    doc_id = ing["doc_id"]
    _wait_bg_ready(api_client, cid)

    sugs = api_client.post(
        f"/api/courses/{cid}/project/suggestions",
        json={"user_id": "guest_01", "language": "en"},
    ).json()["suggestions"]
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={
            "user_id": "guest_01",
            "selection_mode": "suggested",
            "suggestion_id": sugs[0]["suggestion_id"],
            "language": "en",
        },
    )
    ws0 = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    ch2_ms = next(m for m in ws0.milestones if m.linked_chapter == "Chapter 2: Spectra")
    assert all(b.status in {"unlearned", "due"} for b in ch2_ms.concept_badges)

    # Flexible unlock: draft Chapter 2 while Chapter 1 is still unlearned
    draft_ch2 = "Out-of-order draft on spectral decomposition."
    assert (
        api_client.put(
            "/api/project-studio/draft",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "project_id": ws0.project_id,
                "milestone_id": ch2_ms.milestone_id,
                "deliverable_id": ch2_ms.deliverables[0].deliverable_id,
                "draft_content": draft_ch2,
                "citations": [],
                "language": "en",
            },
        ).status_code
        == 200
    )

    # Learn Chapter 1 concepts and re-sync
    ch1_nodes = api_client.get(
        f"/api/courses/{cid}/graph",
        params={"user_id": "guest_01", "chapter": "Chapter 1: Matrices"},
    ).json()["nodes"]
    assert len(ch1_nodes) >= 1
    api_client.post(
        f"/api/documents/{doc_id}/concepts/learn",
        json={"user_id": "guest_01", "concept_ids": [n["id"] for n in ch1_nodes]},
    )

    ws1 = _extract_workspace(
        api_client.post(
            "/api/project-studio/sync",
            json={"user_id": "guest_01", "course_id": cid, "language": "en"},
        ).json()
    )
    ch1_after = next(m for m in ws1.milestones if m.linked_chapter == "Chapter 1: Matrices")
    ch2_after = next(m for m in ws1.milestones if m.milestone_id == ch2_ms.milestone_id)
    assert any(b.status == "learned" for b in ch1_after.concept_badges)
    assert ch2_after.deliverables[0].draft_content == draft_ch2


def test_t3_s3_02_failed_stem_v1_misconception_remediate_grounded_v2_and_fsrs_boost(
    api_client: Any,
) -> None:
    doc = _make_markdown_doc(
        "Spectral Remediation Loop",
        [
            (
                "Chapter 1: Eigenvalues",
                [
                    (
                        "Section 1.1: Eigenvalue Equation",
                        "An eigenvalue lambda of matrix A satisfies A v = lambda v for non-zero eigenvector v. "
                        "Solve det(A - lambda I) = 0, not det(A) = lambda.",
                    )
                ],
            )
        ],
    )
    ing = _ingest_doc(
        api_client,
        file_name=f"t3_s3_02_{uuid.uuid4().hex[:6]}.md",
        content=doc,
        depth_choice="deep",
        course_title="Pairwise Critique+DAG+FSRS",
        discipline_override="stem_theoretical",
        language="en",
    )
    cid = ing["course_id"]
    doc_id = ing["doc_id"]
    _wait_bg_ready(api_client, cid)

    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={
            "user_id": "guest_01",
            "selection_mode": "custom",
            "custom_title": "Eigenvalue Verification Lab",
            "language": "en",
        },
    )
    ws0 = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    ms = ws0.milestones[0]
    deliv = ms.deliverables[0]

    # Seed low-stability relearning FSRS card (rating=1 "Again") for milestone concepts
    nodes = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()["nodes"]
    target_cids = list(ms.required_concept_ids or [nodes[0]["id"]])
    for target_cid in target_cids:
        r_fsrs = api_client.post(
            "/api/fsrs/review",
            json={"user_id": "guest_01", "concept_id": target_cid, "rating": 1, "course_id": cid},
        )
        assert r_fsrs.status_code == 200

    # v1: flawed submission with SymPy error + misconception
    v1_draft = "det(A) is eigenvalue lambda: $\\det(A) = \\lambda$ and $2*x + 1 = 2*x + 9$."
    rev1 = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws0.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content=v1_draft,
        language="en",
    )
    assert rev1.version == 1
    assert rev1.passed is False
    assert rev1.anti_spoiler_filtered is True
    assert rev1.recommended_chapter == ms.linked_chapter
    assert any(c.sympy_verified is False for c in rev1.criteria_results)
    assert len(rev1.misconception_concepts) >= 1

    graph_mid = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()
    assert any(n.get("has_misconception") is True for n in graph_mid["nodes"])

    mc_cid = rev1.misconception_concepts[0]
    due_before = api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid}).json()
    assert due_before["due_count"] >= 1
    card_before = next((c for c in due_before["cards"] if c.get("concept_id") == mc_cid), None)
    assert card_before is not None
    stab_before = float(card_before.get("stability") or 0.0)
    assert stab_before > 0.0

    # v2: grounded remediation submission
    v2_draft = (
        "Correction: det(A) is not the eigenvalue. An eigenvalue $\\lambda$ satisfies $Av = \\lambda v$ "
        "for $v \\neq 0$, solved via $\\det(A - \\lambda I) = 0$."
    )
    rev2 = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws0.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content=v2_draft,
        citations=[
            {
                "citation_id": "cit_v2",
                "source_file": doc_id,
                "section_name": "Section 1.1: Eigenvalue Equation",
                "page_number": 1,
                "quote": "An eigenvalue lambda of matrix A satisfies A v = lambda v for non-zero eigenvector v.",
            }
        ],
        language="en",
    )
    assert rev2.version == 2
    assert rev2.passed is True
    assert any(c.evidence_guard_passed is True for c in rev2.criteria_results)
    assert any(c.sympy_verified is True for c in rev2.criteria_results)

    ws_after = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    ms_after = next(m for m in ws_after.milestones if m.milestone_id == ms.milestone_id)
    assert ms_after.status == "completed"
    assert [r.draft_snapshot for r in ms_after.revisions] == [v1_draft, v2_draft]
    assert ws_after.completion_percent == 100.0

    due_after = api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid}).json()
    card_after = next((c for c in due_after["cards"] if c.get("concept_id") == mc_cid), None)
    if card_after is not None:
        assert float(card_after.get("stability") or 0.0) > stab_before
    else:
        assert due_after["due_count"] < due_before["due_count"]

    graph_after = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()
    mc_node_after = next(n for n in graph_after["nodes"] if n["id"] == mc_cid)
    assert mc_node_after.get("has_misconception") is False
    assert mc_node_after.get("learned") is True
    assert int(mc_node_after.get("next_review_ms") or 0) > int(card_before.get("next_review_ms") or 0)


def test_t3_s3_03_cross_surface_building_blocks_unpin_draft_and_portfolio_export(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={
            "user_id": "guest_01",
            "selection_mode": "custom",
            "custom_title": "Cross-Surface Portfolio",
            "language": "en",
        },
    )
    ws = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    ms = ws.milestones[0]

    b_tutor = _extract_block(
        api_client.post(
            "/api/project-studio/building-blocks",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "project_id": ws.project_id,
                "milestone_id": ms.milestone_id,
                "kind": "formula",
                "title": "Tutor Formula",
                "content": "Defining relation",
                "latex": "Av = \\lambda v",
                "source_surface": "tutor",
            },
        ).json()
    )
    b_scratch = _extract_block(
        api_client.post(
            "/api/project-studio/building-blocks",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "project_id": ws.project_id,
                "kind": "diagram",
                "title": "Scratchpad Graph",
                "content": "Flow",
                "diagram_spec": "graph TD; A-->B;",
                "source_surface": "scratchpad",
            },
        ).json()
    )
    b_reader = _extract_block(
        api_client.post(
            "/api/project-studio/building-blocks",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "project_id": ws.project_id,
                "kind": "excerpt",
                "title": "Reader Excerpt",
                "content": "Solve det(A - lambda I) = 0.",
                "source_surface": "reader",
                "section_ref": seed["sections"][0],
                "page_number": 1,
                "source_file": seed["doc_id"],
            },
        ).json()
    )

    # Unpin scratchpad block, insert tutor+reader into draft, submit, and export
    assert (
        api_client.delete(
            f"/api/project-studio/building-blocks/{b_scratch.block_id}",
            params={"user_id": "guest_01", "course_id": cid, "project_id": ws.project_id},
        ).status_code
        == 200
    )
    draft_with_blocks = f"Using pinned block ${b_tutor.latex}$ and excerpt: {b_reader.content}"
    api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws.project_id,
            "milestone_id": ms.milestone_id,
            "deliverable_id": ms.deliverables[0].deliverable_id,
            "draft_content": draft_with_blocks,
            "citations": [
                {
                    "citation_id": "cit_blk",
                    "source_file": seed["doc_id"],
                    "section_name": seed["sections"][0],
                    "page_number": 1,
                    "quote": b_reader.content,
                }
            ],
            "language": "en",
        },
    )

    ws_mid = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    remaining_ids = {b.block_id for b in ws_mid.building_blocks}
    assert {b_tutor.block_id, b_reader.block_id}.issubset(remaining_ids)
    assert b_scratch.block_id not in remaining_ids

    exp = api_client.get(
        "/api/project-studio/export",
        params={"user_id": "guest_01", "course_id": cid, "project_id": ws.project_id, "language": "en"},
    )
    assert exp.status_code == 200
    md = _extract_export_markdown(exp)
    assert "Cross-Surface Portfolio" in md
    assert "Av = \\lambda v" in md
    assert "Solve det(A - lambda I) = 0." in md


def test_t3_s3_04_discipline_template_shift_and_second_doc_milestone_expansion(
    api_client: Any,
) -> None:
    d1 = _make_markdown_doc(
        "Law Case Part 1",
        [("Chapter 1: Tort Duty", [("Section 1.1: Standard of Care", "Duty of care and foreseeability.")])],
    )
    r1 = _ingest_doc(
        api_client,
        file_name=f"t3_s3_04_a_{uuid.uuid4().hex[:6]}.md",
        content=d1,
        depth_choice="deep",
        course_title="Pairwise Discipline + Multi-Doc",
        discipline_override="humanities_law",
        language="en",
    )
    cid = r1["course_id"]
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Case Brief Studio", "language": "en"},
    )
    ws_law = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    assert len(ws_law.milestones) == 1
    assert ws_law.milestones[0].template_kind == "argument_case"

    # Switch discipline to computer_science and ingest a 2nd document -> expands milestones & shifts template
    assert (
        api_client.patch(
            f"/api/courses/{cid}/discipline",
            json={"user_id": "guest_01", "category": "computer_science"},
        ).status_code
        == 200
    )
    d2 = _make_markdown_doc(
        "Algorithm Part 2",
        [("Chapter 2: Dynamic Programming", [("Section 2.1: Memoization", "Optimal substructure in Python.")])],
    )
    _ingest_doc(
        api_client,
        file_name=f"t3_s3_04_b_{uuid.uuid4().hex[:6]}.md",
        content=d2,
        depth_choice="deep",
        course_id=cid,
        language="en",
    )
    ws_cs = _extract_workspace(
        api_client.post(
            "/api/project-studio/sync",
            json={"user_id": "guest_01", "course_id": cid, "language": "en"},
        ).json()
    )
    assert [m.linked_chapter for m in ws_cs.milestones] == [
        "Chapter 1: Tort Duty",
        "Chapter 2: Dynamic Programming",
    ]
    assert all(m.template_kind == "stem_symbolic" for m in ws_cs.milestones)


def test_t3_s3_05_lossless_project_toggle_preserves_drafts_citations_blocks_and_revisions(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Freeze Studio Intact", "language": "en"},
    )
    ws0 = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    ms = ws0.milestones[0]
    deliv = ms.deliverables[0]

    cit = {
        "citation_id": "cit_frz",
        "source_file": seed["doc_id"],
        "section_name": seed["sections"][0],
        "page_number": 1,
        "quote": "A v = lambda v",
    }
    _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws0.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content="Submission before freeze.",
        citations=[cit],
        language="en",
    )
    updated_draft = "Autosaved edit after v1 before freeze."
    api_client.put(
        "/api/project-studio/draft",
        json={
            "user_id": "guest_01",
            "course_id": cid,
            "project_id": ws0.project_id,
            "milestone_id": ms.milestone_id,
            "deliverable_id": deliv.deliverable_id,
            "draft_content": updated_draft,
            "citations": [cit],
            "language": "en",
        },
    )
    blk = _extract_block(
        api_client.post(
            "/api/project-studio/building-blocks",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "project_id": ws0.project_id,
                "kind": "note",
                "title": "Freeze Safe Note",
                "content": "Must survive toggle",
                "source_surface": "project",
            },
        ).json()
    )

    off = api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": False})
    assert off.status_code == 200
    assert off.json()["frozen"] is True

    on = api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": True})
    assert on.status_code == 200
    assert on.json()["frozen"] is False

    ws_restored = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    ms_restored = next(m for m in ws_restored.milestones if m.milestone_id == ms.milestone_id)
    assert ms_restored.deliverables[0].draft_content == updated_draft
    assert ms_restored.deliverables[0].citations[0].citation_id == "cit_frz"
    assert len(ms_restored.revisions) == 1
    assert any(b.block_id == blk.block_id for b in ws_restored.building_blocks)


def test_t3_s3_06_ws_telemetry_project_context_injection_and_misconception_awareness(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={
            "user_id": "guest_01",
            "selection_mode": "custom",
            "custom_title": "Spectral Analyzer Studio",
            "custom_summary": "Verify eigenvalues cleanly.",
            "language": "en",
        },
    )
    ws_state = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    ms = ws_state.milestones[0]
    e2e_backend.reset_llm()

    snap = WorkspaceTelemetrySnapshot(
        course_id=cid,
        document_name=seed["doc_id"],
        section_name=seed["sections"][0],
        active_tab="project",
        project_enabled=True,
        project_title=ws_state.title,
        project_studio=ProjectStudioTelemetry(
            active_milestone_id=ms.milestone_id,
            active_milestone_status=ms.status,
            active_deliverable_id=ms.deliverables[0].deliverable_id,
            draft_char_count=55,
            submission_count=0,
            pinned_blocks_count=1,
            unmet_criteria_count=len(ms.acceptance_criteria),
            linked_chapter=ms.linked_chapter,
        ),
    )

    with _ws_connect(ws_url, f"t3_s3_06_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "guest_01",
                        "workspace_telemetry": snap.model_dump(),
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
                        "query": "What concept gap is blocking my active project milestone?",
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

    prompts = "\n".join(e2e_backend.get_recorded_prompts()).lower()
    assert "spectral analyzer studio" in prompts
    assert "eigenvalue" in prompts
    assert ms.linked_chapter.lower() in prompts or ms.title.lower() in prompts


def test_t3_s3_07_stage3_ui_actions_ack_undo_and_anti_ghostwriting_stripping(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Bus Safety Studio", "language": "en"},
    )
    ws_state = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    ms = ws_state.milestones[0]

    # Verify normalize_ui_action strips ghostwriting parameters on Stage 3 ops
    stripped = normalize_ui_action(
        {
            "op": "pin_project_building_block",
            "params": {
                "milestone_id": ms.milestone_id,
                "kind": "formula",
                "title": "Def",
                "content": "Equation",
                "latex": "Av=\\lambda v",
                "draft_content": "CHEAT",
                "force_complete": True,
                "status": "completed",
                "is_verified": True,
            },
        }
    )
    assert stripped is not None
    assert not any(k in stripped["params"] for k in ("draft_content", "force_complete", "status", "is_verified"))

    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        f'[[UI_ACTION:{{"action_id":"p_focus","op":"focus_project_milestone","params":{{"milestone_id":"{ms.milestone_id}","switch_tab":true,"draft_content":"blocked"}},"label":"Focus"}}]] '
        f'[[UI_ACTION:{{"action_id":"p_hi","op":"highlight_project_criterion","params":{{"milestone_id":"{ms.milestone_id}","criterion_index":0,"socratic_question":"Check v != 0"}},"label":"Criterion"}}]] '
        '[[UI_ACTION:{"action_id":"p_ghost","op":"edit_deliverable_draft","params":{"draft_content":"cheated"}}]]'
    )

    with _ws_connect(ws_url, f"t3_s3_07_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Focus my milestone and highlight the criterion",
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
        assert [a["op"] for a in actions] == ["focus_project_milestone", "highlight_project_criterion"]
        assert "draft_content" not in actions[0]["params"]

        for status in ("applied", "undone"):
            for act in actions:
                ws.send(
                    json.dumps(
                        {
                            "type": "UI_ACTION_RESULT",
                            "payload": {
                                "user_id": "guest_01",
                                "action_id": act["action_id"],
                                "op": act["op"],
                                "status": status,
                            },
                        }
                    )
                )
                ack = json.loads(ws.recv(timeout=5))
                assert ack["type"] == "UI_ACTION_RESULT_ACK"
                assert ack["payload"]["status"] == status

    ws_after = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    assert next(m for m in ws_after.milestones if m.milestone_id == ms.milestone_id).deliverables[0].draft_content == ""


def test_t3_s3_08_bilingual_switch_draft_revisions_and_export_preserve_custom_text(
    api_client: Any,
) -> None:
    doc = _make_markdown_doc(
        "Economics Bilingual Studio",
        [("Chapter 1: Monetary Policy", [("Section 1.1: Taylor Rule", "Central banks adjust nominal rates i = r* + pi + 0.5(pi - pi*) + 0.5y.")])],
    )
    ing = _ingest_doc(
        api_client,
        file_name=f"t3_s3_08_{uuid.uuid4().hex[:6]}.md",
        content=doc,
        depth_choice="deep",
        course_title="Pairwise EN|VI Preservation",
        discipline_override="economics_finance",
        language="en",
    )
    cid = ing["course_id"]
    _wait_bg_ready(api_client, cid)

    custom_title = "Monetary Policy Tracker — Custom"
    custom_summary = "Learner-written policy simulation goal."
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={
            "user_id": "guest_01",
            "selection_mode": "custom",
            "custom_title": custom_title,
            "custom_summary": custom_summary,
            "language": "en",
        },
    )
    ws_en = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    ms = ws_en.milestones[0]
    deliv = ms.deliverables[0]

    custom_draft = "Taylor Rule draft: $i = r^* + \\pi + 0.5(\\pi - \\pi^*) + 0.5y$."
    _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws_en.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content=custom_draft,
        citations=[
            {
                "citation_id": "cit_econ",
                "source_file": ing["doc_id"],
                "section_name": "Section 1.1: Taylor Rule",
                "page_number": 1,
                "quote": "Central banks adjust nominal rates i = r* + pi + 0.5(pi - pi*) + 0.5y.",
            }
        ],
        language="en",
    )

    # Switch profile language to Vietnamese and inspect workspace + export
    assert api_client.patch("/api/users/guest_01/language", json={"language": "vi"}).status_code == 200
    ws_vi = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="vi")
    ms_vi = next(m for m in ws_vi.milestones if m.milestone_id == ms.milestone_id)

    assert ws_vi.title == custom_title
    assert ws_vi.summary == custom_summary
    assert ms_vi.deliverables[0].draft_content == custom_draft
    assert len(ms_vi.revisions) == 1
    assert ms_vi.revisions[0].draft_snapshot == custom_draft

    exp_vi = api_client.get(
        "/api/project-studio/export",
        params={"user_id": "guest_01", "course_id": cid, "project_id": ws_vi.project_id, "language": "vi"},
    )
    assert exp_vi.status_code == 200
    md_vi = _extract_export_markdown(exp_vi)
    assert custom_title in md_vi
    assert custom_draft in md_vi
    assert _VI_DIACRITIC_RE.search(md_vi)


def test_t3_s3_09_short_doc_recommend_no_project_en_vi_and_mode_switch_studio_sync(
    api_client: Any,
) -> None:
    short_doc = "# Quick Glossary\n\n## Terms\nShort lookup reference sheet."
    short_en = _ingest_doc(
        api_client,
        file_name=f"t3_s3_09_short_{uuid.uuid4().hex[:6]}.md",
        content=short_doc,
        depth_choice="deep",
        course_title="Short Ref EN",
        language="en",
    )
    assert short_en["course_mode"]["recommend_no_project"] is True
    assert not _VI_DIACRITIC_RE.search(short_en["course_mode"]["recommend_no_project_reason"])

    # Now ingest an Express project-ready course in Vietnamese, switch to Deep, and sync Project Studio
    full_doc = _make_markdown_doc(
        "Optimization Theory",
        [
            ("Chapter 1: Convexity", [("Section 1.1: Convex Sets", "A set C is convex if segments stay inside C.")]),
            ("Chapter 2: Duality", [("Section 2.1: Lagrange", "Lagrangian dual problem bounds primal optimum.")]),
        ],
    )
    full_vi = _ingest_doc(
        api_client,
        file_name=f"t3_s3_09_full_{uuid.uuid4().hex[:6]}.md",
        content=full_doc,
        depth_choice="express",
        course_title="Express to Deep Studio",
        language="vi",
    )
    cid = full_vi["course_id"]
    _wait_bg_ready(api_client, cid)
    assert api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": "deep"}).status_code == 200

    sugs = api_client.post(
        f"/api/courses/{cid}/project/suggestions",
        json={"user_id": "guest_01", "language": "vi"},
    ).json()["suggestions"]
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "suggested", "suggestion_id": sugs[0]["suggestion_id"], "language": "vi"},
    )
    ws = _extract_workspace(
        api_client.post(
            "/api/project-studio/sync",
            json={"user_id": "guest_01", "course_id": cid, "language": "vi"},
        ).json()
    )
    assert [m.linked_chapter for m in ws.milestones] == ["Chapter 1: Convexity", "Chapter 2: Duality"]


def test_t3_s3_10_zpd_escalation_dual_evidence_guard_stage4_404_and_no_world_model(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "ZPD + Exclusions Check", "language": "en"},
    )
    ws0 = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    ms = ws0.milestones[0]
    deliv = ms.deliverables[0]

    # 3 consecutive weak drafts escalate ZPD hint_level 1 -> 2 -> 3 with Anti-Spoiler active
    levels: List[int] = []
    for idx in range(1, 4):
        rev = _submit_deliverable(
            api_client,
            user_id="guest_01",
            course_id=cid,
            project_id=ws0.project_id,
            milestone_id=ms.milestone_id,
            deliverable_id=deliv.deliverable_id,
            draft_content=f"Weak attempt {idx} without derivations or citations.",
            language="en",
        )
        assert rev.passed is False
        assert rev.anti_spoiler_filtered is True
        levels.append(rev.hint_level)
    assert levels == [1, 2, 3]

    # Grounded v4 passes with dual-evidence guard
    rev4 = _submit_deliverable(
        api_client,
        user_id="guest_01",
        course_id=cid,
        project_id=ws0.project_id,
        milestone_id=ms.milestone_id,
        deliverable_id=deliv.deliverable_id,
        draft_content=(
            "Eigenvalue $\\lambda$ and non-zero eigenvector $v$ satisfy $Av = \\lambda v$, "
            "computed via $\\det(A - \\lambda I) = 0$."
        ),
        citations=[
            {
                "citation_id": "cit_v4",
                "source_file": seed["doc_id"],
                "section_name": seed["sections"][0],
                "page_number": 1,
                "quote": "An eigenvalue lambda of a square matrix A satisfies A v = lambda v. Solve det(A - lambda I) = 0.",
            }
        ],
        language="en",
    )
    assert rev4.version == 4
    assert rev4.passed is True
    assert any(c.evidence_guard_passed is True for c in rev4.criteria_results)

    # Verify zero World Model keys and Stage 4 Code Workbench strictly 404
    ws_final = _fetch_workspace(api_client, course_id=cid, user_id="guest_01", language="en")
    serialized = json.dumps(ws_final.model_dump(), ensure_ascii=False).lower()
    for forbidden in _FORBIDDEN_WORLD_MODEL_KEYS:
        assert forbidden not in serialized

    assert api_client.get("/api/world-model/state").status_code == 404
    assert api_client.get("/api/code-workbench/sessions").status_code == 404
    assert api_client.post("/api/code-workbench/dry-run", json={}).status_code == 404
