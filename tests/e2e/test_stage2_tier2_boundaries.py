"""Tier 2 Boundary, Corner-Case & Negative-Rejection E2E Tests for Lemma Stage 2 (F1–F11, 55 tests).

Covers BVA, invalid inputs, idempotency, course-inheritance conflicts, partial-mastery boundaries,
UI Action Bus sanitization/LIFO verification, and strict Stage 3/4 exclusion boundaries.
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
    CourseModeState,
    CourseProjectState,
    DisciplineCategory,
    DisciplineProfile,
)
from runtime.ui_action_bus import normalize_ui_action

pytestmark = [pytest.mark.e2e, pytest.mark.stage2]

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = REPO_ROOT / "frontend" / "src"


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
    depth_choice: str = "express",
    user_id: str = "guest_01",
    course_id: str = "",
    course_title: str = "",
    discipline_override: str | None = None,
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
    resp = api_client.post("/api/ingest", json=payload)
    assert resp.status_code == 200, f"Ingest failed ({resp.status_code}): {resp.text}"
    return resp.json()


def _wait_bg_ready(api_client: Any, course_id: str, timeout_s: float = 15.0) -> Dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    last_body: Dict[str, Any] = {}
    while time.monotonic() < deadline:
        resp = api_client.get(f"/api/courses/{course_id}/mode", params={"user_id": "guest_01"})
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
    for a in actions:
        aid = str(a.get("action_id") or "")
        if aid and aid in seen:
            continue
        if aid:
            seen.add(aid)
        deduped.append(a)
    return deduped


# ==============================================================================
# F1 Boundaries: Upload Depth Validation & Legacy Compatibility (5 tests)
# ==============================================================================


def test_t2_f1_01_ingest_invalid_depth_choice_rejected_4xx(api_client: Any) -> None:
    title = f"Invalid Depth {uuid.uuid4().hex[:6]}"
    resp = api_client.post(
        "/api/ingest",
        json={
            "user_id": "guest_01",
            "file_name": "invalid_depth.md",
            "content": "# Valid\n\n## Ch1\nBody text.",
            "depth_choice": "turbo",
            "course_title": title,
            "async_mode": True,
        },
    )
    assert resp.status_code in {400, 422}
    courses = api_client.get("/api/courses", params={"user_id": "guest_01"}).json()["courses"]
    assert not any(c["title"] == title for c in courses)


def test_t2_f1_02_ingest_without_depth_choice_defaults_safely(api_client: Any) -> None:
    resp = api_client.post(
        "/api/ingest",
        json={
            "user_id": "guest_01",
            "file_name": f"f1_bva_default_{uuid.uuid4().hex[:6]}.md",
            "content": "# Default Depth\n\n## Ch1\nDefault ingestion depth compatibility.",
            "async_mode": True,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["course_mode"]["depth_mode"] in {"deep", "express"}


def test_t2_f1_03_ingest_empty_or_unsupported_ext_rejected_400(api_client: Any) -> None:
    r_empty = api_client.post(
        "/api/ingest",
        json={"user_id": "guest_01", "file_name": "empty.md", "content": "   ", "depth_choice": "express"},
    )
    assert r_empty.status_code == 400
    r_ext = api_client.post(
        "/api/ingest",
        json={"user_id": "guest_01", "file_name": "malware.exe", "content": "# Hello", "depth_choice": "deep"},
    )
    assert r_ext.status_code == 400


def test_t2_f1_04_ingest_duplicate_course_title_creates_distinct_course_ids(api_client: Any) -> None:
    dup_title = "Duplicate Stage 2 Course"
    r1 = _ingest_doc(
        api_client,
        file_name=f"dup1_{uuid.uuid4().hex[:6]}.md",
        content="# Part 1\n\n## Ch1\nFirst course body.",
        depth_choice="express",
        course_title=dup_title,
    )
    r2 = _ingest_doc(
        api_client,
        file_name=f"dup2_{uuid.uuid4().hex[:6]}.md",
        content="# Part 2\n\n## Ch1\nSecond course body.",
        depth_choice="deep",
        course_title=dup_title,
    )
    assert r1["course_id"] != r2["course_id"]
    assert r1["course_mode"]["depth_mode"] == "express"
    assert r2["course_mode"]["depth_mode"] == "deep"


def test_t2_f1_05_ingest_binary_pdf_express_and_deep_both_fast_start(api_client: Any) -> None:
    minimal_pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    for mode in ("express", "deep"):
        resp = api_client.post(
            "/api/ingest",
            data={
                "user_id": "guest_01",
                "course_title": f"PDF Fast {mode}",
                "async_mode": "true",
                "depth_choice": mode,
            },
            files={"file": (f"fast_{mode}_{uuid.uuid4().hex[:6]}.pdf", minimal_pdf, "application/pdf")},
        )
        assert resp.status_code in {200, 400}
        if resp.status_code == 200:
            body = resp.json()
            assert body["status"] in {"processing", "success"}
            assert body["course_mode"]["depth_mode"] == mode


# ==============================================================================
# F2 Boundaries: Background Extraction Timing, Empty & Cleanup (5 tests)
# ==============================================================================


def test_t2_f2_01_switch_before_bg_extraction_completes_safe_non_crashing(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Immediate Switch",
        [
            ("Chapter 1: A", [("Section 1.1: S1", "First section content.")]),
            ("Chapter 2: B", [("Section 2.1: S2", "Second section content.")]),
            ("Chapter 3: C", [("Section 3.1: S3", "Third section content.")]),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f2_early_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="express",
        course_title="Early Switch Course",
    )
    cid = body["course_id"]
    sw = api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": "deep"})
    assert sw.status_code == 200
    assert sw.json()["switch_result"]["active_mode"] == "deep"
    _wait_bg_ready(api_client, cid)


def test_t2_f2_02_prioritize_section_during_bg_extraction_succeeds(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Prioritize During BG",
        [
            ("Chapter 1: First", [("Section 1.1: Early", "Early section.")]),
            ("Chapter 2: Second", [("Section 2.1: Target", "Priority target section.")]),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f2_prio_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="express",
        course_title="Prioritize BG Course",
    )
    prio = api_client.post(
        f"/api/documents/{body['doc_id']}/prioritize",
        json={"section": "Section 2.1: Target", "wait_seconds": 5.0},
    )
    assert prio.status_code == 200
    mode = api_client.get(f"/api/courses/{body['course_id']}/mode", params={"user_id": "guest_01"})
    assert mode.status_code == 200


def test_t2_f2_03_bg_status_for_empty_course_returns_idle(api_client: Any) -> None:
    created = api_client.post("/api/courses", json={"title": "Empty Stage 2 Course", "description": "0 docs"}).json()
    cid = created["course"]["course_id"]
    mode = api_client.get(f"/api/courses/{cid}/mode", params={"user_id": "guest_01"})
    assert mode.status_code == 200
    ms = mode.json()["mode_state"]
    assert ms["bg_extraction_status"] == "idle"
    assert int(ms["bg_extraction_progress"]) == 0
    assert ms["deep_ready"] is False


def test_t2_f2_04_bg_extraction_status_unknown_course_404(api_client: Any) -> None:
    resp = api_client.get("/api/courses/nonexistent_course_xyz/mode", params={"user_id": "guest_01"})
    assert resp.status_code == 404


def test_t2_f2_05_deleted_doc_does_not_leak_stale_bg_status(api_client: Any) -> None:
    content = _make_markdown_doc("Delete Cleanup", [("Chapter 1: C1", [("Section 1.1: S1", "Delete me.")])])
    body = _ingest_doc(
        api_client,
        file_name=f"f2_del_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="express",
        course_title="Delete Cleanup Course",
    )
    cid = body["course_id"]
    _wait_bg_ready(api_client, cid)
    del_resp = api_client.delete(f"/api/documents/{body['doc_id']}")
    assert del_resp.status_code == 200

    mode = api_client.get(f"/api/courses/{cid}/mode", params={"user_id": "guest_01"})
    assert mode.status_code == 200
    assert mode.json()["mode_state"]["bg_extraction_status"] in {"idle", "completed"}


# ==============================================================================
# F3 Boundaries: Lossless Mode Switch Validation & Rapid Oscillation (5 tests)
# ==============================================================================


def test_t2_f3_01_mode_switch_invalid_to_mode_rejected_4xx(
    api_client: Any, e2e_backend: Any
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    resp = api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": "turbo"})
    assert resp.status_code in {400, 422}


def test_t2_f3_02_mode_switch_unknown_course_404(api_client: Any) -> None:
    resp = api_client.post(
        "/api/courses/nonexistent_xyz/mode/switch",
        json={"user_id": "guest_01", "to_mode": "deep"},
    )
    assert resp.status_code == 404


def test_t2_f3_03_idempotent_same_mode_switch_deep_to_deep_is_lossless(
    api_client: Any, e2e_backend: Any
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": "deep"})
    sw = api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": "deep"})
    assert sw.status_code == 200
    res = sw.json()["switch_result"]
    assert res["success"] is True
    assert res["active_mode"] == "deep"
    assert res["preserved_mastery_count"] >= 1


def test_t2_f3_04_rapid_oscillating_switches_preserve_all_data(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    due_before = len(api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid}).json()["cards"])
    hist_before = len(
        api_client.get(
            "/api/chat/history",
            params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
        ).json()["turns"]
    )

    for target in ("express", "deep", "express", "deep"):
        r = api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": target})
        assert r.status_code == 200
        assert r.json()["mode_state"]["depth_mode"] == target

    due_after = len(api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid}).json()["cards"])
    hist_after = len(
        api_client.get(
            "/api/chat/history",
            params={"user_id": "guest_01", "target_file": seed["doc_id"], "target_section": seed["sections"][0]},
        ).json()["turns"]
    )
    assert due_after == due_before
    assert hist_after == hist_before


def test_t2_f3_05_switch_on_course_with_zero_docs_graceful(api_client: Any) -> None:
    created = api_client.post("/api/courses", json={"title": "Empty Switch Course"}).json()
    cid = created["course"]["course_id"]
    sw = api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": "express"})
    assert sw.status_code in {200, 400}
    if sw.status_code == 200:
        assert sw.json()["mode_state"]["depth_mode"] == "express"


# ==============================================================================
# F4 Boundaries: Course Inheritance & Multi-Doc Conflicts (5 tests)
# ==============================================================================


def test_t2_f4_01_attach_doc_with_conflicting_depth_choice_still_inherits_course_mode(
    api_client: Any,
) -> None:
    d1 = _make_markdown_doc("Course Root", [("Chapter 1: Start", [("Section 1.1: S1", "Express root.")])])
    r1 = _ingest_doc(
        api_client,
        file_name=f"f4_b1_{uuid.uuid4().hex[:6]}.md",
        content=d1,
        depth_choice="express",
        course_title="Conflict Inherit Course",
    )
    cid = r1["course_id"]

    d2 = _make_markdown_doc("Doc Two", [("Chapter 2: Next", [("Section 2.1: S2", "Conflicting request.")])])
    r2 = _ingest_doc(
        api_client,
        file_name=f"f4_b2_{uuid.uuid4().hex[:6]}.md",
        content=d2,
        depth_choice="deep",
        course_id=cid,
    )
    assert r2["course_mode"]["depth_mode"] == "express"


def test_t2_f4_02_attach_doc_to_nonexistent_course_id_handled_safely(api_client: Any) -> None:
    resp = api_client.post(
        "/api/ingest",
        json={
            "user_id": "guest_01",
            "file_name": f"f4_missing_{uuid.uuid4().hex[:6]}.md",
            "content": "# Missing Course\n\n## Ch1\nHandled cleanly.",
            "course_id": f"nonexistent_course_{uuid.uuid4().hex[:6]}",
            "depth_choice": "express",
            "async_mode": True,
        },
    )
    assert resp.status_code in {200, 400, 404}
    assert resp.status_code != 500


def test_t2_f4_03_attach_doc_when_project_frozen_updates_or_preserves_freeze_safely(
    api_client: Any,
) -> None:
    d1 = _make_markdown_doc("Frozen Part 1", [("Chapter 1: Alpha", [("Section 1.1: A", "Alpha chapter concept.")])])
    r1 = _ingest_doc(
        api_client,
        file_name=f"f4_frz1_{uuid.uuid4().hex[:6]}.md",
        content=d1,
        depth_choice="deep",
        course_title="Frozen Sync Course",
    )
    cid = r1["course_id"]
    _wait_bg_ready(api_client, cid)
    ch1_nodes = api_client.get(
        f"/api/courses/{cid}/graph", params={"user_id": "guest_01", "chapter": "Chapter 1: Alpha"}
    ).json()["nodes"]
    api_client.post(
        f"/api/documents/{r1['doc_id']}/concepts/learn",
        json={"user_id": "guest_01", "concept_ids": [n["id"] for n in ch1_nodes]},
    )
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Frozen Multi-Doc"},
    )
    api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": False})

    d2 = _make_markdown_doc("Frozen Part 2", [("Chapter 2: Beta", [("Section 2.1: B", "Beta chapter concept.")])])
    _ingest_doc(
        api_client,
        file_name=f"f4_frz2_{uuid.uuid4().hex[:6]}.md",
        content=d2,
        depth_choice="deep",
        course_id=cid,
    )
    unfrozen = api_client.post(
        f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": True}
    ).json()
    assert unfrozen["frozen"] is False
    by_chap = {m["linked_chapter"]: m["status"] for m in unfrozen["workspace"]["milestones"]}
    assert by_chap["Chapter 1: Alpha"] == "completed"
    assert "Chapter 2: Beta" in by_chap


def test_t2_f4_04_attach_doc_when_selection_mode_none_stays_none(api_client: Any) -> None:
    d1 = _make_markdown_doc("No Project Doc 1", [("Chapter 1: C1", [("Section 1.1: S1", "Doc 1.")])])
    r1 = _ingest_doc(
        api_client,
        file_name=f"f4_none1_{uuid.uuid4().hex[:6]}.md",
        content=d1,
        depth_choice="deep",
        course_title="Stay None Course",
    )
    cid = r1["course_id"]
    api_client.post(f"/api/courses/{cid}/project/select", json={"user_id": "guest_01", "selection_mode": "none"})

    d2 = _make_markdown_doc("No Project Doc 2", [("Chapter 2: C2", [("Section 2.1: S2", "Doc 2.")])])
    r2 = _ingest_doc(
        api_client,
        file_name=f"f4_none2_{uuid.uuid4().hex[:6]}.md",
        content=d2,
        depth_choice="deep",
        course_id=cid,
    )
    assert r2["project_state"]["selection_mode"] == "none"
    assert r2["project_state"]["enabled"] is False


def test_t2_f4_05_attach_overlapping_chapter_doc_avoids_duplicate_milestones(api_client: Any) -> None:
    d1 = _make_markdown_doc("Overlap 1", [("Chapter 1: Shared", [("Section 1.1: Part A", "Shared part A.")])])
    r1 = _ingest_doc(
        api_client,
        file_name=f"f4_ovl1_{uuid.uuid4().hex[:6]}.md",
        content=d1,
        depth_choice="deep",
        course_title="Overlap Milestones Course",
    )
    cid = r1["course_id"]
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Dedup Check"},
    )

    d2 = _make_markdown_doc("Overlap 2", [("Chapter 1: Shared", [("Section 1.2: Part B", "Shared part B.")])])
    _ingest_doc(
        api_client,
        file_name=f"f4_ovl2_{uuid.uuid4().hex[:6]}.md",
        content=d2,
        depth_choice="deep",
        course_id=cid,
    )
    proj = api_client.get(f"/api/courses/{cid}/project", params={"user_id": "guest_01"}).json()
    chaps = [m["linked_chapter"] for m in proj["workspace"]["milestones"]]
    assert chaps.count("Chapter 1: Shared") == 1


# ==============================================================================
# F5 Boundaries: Discipline Profiling Edge Cases & Schema Bounds (5 tests)
# ==============================================================================


def test_t2_f5_01_empty_or_minimal_1line_doc_defaults_general_and_no_project(api_client: Any) -> None:
    body = _ingest_doc(
        api_client,
        file_name=f"f5_min_{uuid.uuid4().hex[:6]}.md",
        content="Just a single reminder line.",
        depth_choice="deep",
        course_title="Minimal One-Liner",
    )
    ms = body["course_mode"]
    assert ms["discipline_profile"]["category"] in set(get_args(DisciplineCategory))
    assert 0.0 <= ms["discipline_profile"]["confidence"] <= 1.0
    assert ms["recommend_no_project"] is True


def test_t2_f5_02_mixed_discipline_doc_returns_bounded_densities(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Computational Law & Economics",
        [
            (
                "Chapter 1: Quantitative Antitrust",
                [
                    (
                        "Section 1.1: Market Concentration",
                        "Compute HHI = sum(s_i^2) in Python def hhi(shares) while evaluating Sherman Act precedent and GDP elasticity.",
                    )
                ],
            )
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f5_mix_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Mixed Discipline",
    )
    prof = body["course_mode"]["discipline_profile"]
    assert prof["category"] in set(get_args(DisciplineCategory))
    for field in ("confidence", "math_density", "code_density", "diagram_density"):
        assert 0.0 <= float(prof[field]) <= 1.0


def test_t2_f5_03_short_reference_doc_still_allows_manual_project_override(api_client: Any) -> None:
    body = _ingest_doc(
        api_client,
        file_name=f"f5_ref_ov_{uuid.uuid4().hex[:6]}.md",
        content="# Cheat Sheet\n\n## Commands\nQuick reference commands only.",
        depth_choice="deep",
        course_title="Short Ref Manual Project",
    )
    cid = body["course_id"]
    assert body["course_mode"]["recommend_no_project"] is True

    sugs = api_client.post(f"/api/courses/{cid}/project/suggestions", json={"user_id": "guest_01"})
    assert sugs.status_code == 200
    assert len(sugs.json()["suggestions"]) == 3

    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "CLI Wrapper"},
    )
    assert sel.status_code == 200
    assert sel.json()["enabled"] is True


def test_t2_f5_04_invalid_discipline_profile_density_bounds_rejected() -> None:
    with pytest.raises(ValidationError):
        DisciplineProfile(category="alchemy")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        DisciplineProfile(confidence=1.2)
    with pytest.raises(ValidationError):
        DisciplineProfile(math_density=-0.1)
    with pytest.raises(ValidationError):
        CourseModeState(course_id="c1", bg_extraction_progress=105)
    with pytest.raises(ValidationError):
        CourseProjectState(course_id="c1", selection_mode="invalid_mode")  # type: ignore[arg-type]


def test_t2_f5_05_vietnamese_diacritics_discipline_detection(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Kinh tế vĩ mô và Chính sách tiền tệ",
        [
            (
                "Chương 1: Tổng cầu và Lạm phát",
                [
                    (
                        "Mục 1.1: Chính sách tài khóa",
                        "Phân tích tăng trưởng GDP, lạm phát, lãi suất ngân hàng trung ương, tỷ giá hối đoái và cán cân thanh toán.",
                    )
                ],
            )
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f5_vi_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Kinh tế vĩ mô",
    )
    assert body["course_mode"]["discipline_profile"]["category"] == "economics_finance"


# ==============================================================================
# F6 Boundaries: 1-Tap Override Validation & Preservation (5 tests)
# ==============================================================================


def test_t2_f6_01_patch_unknown_discipline_category_rejected_4xx(
    api_client: Any, e2e_backend: Any
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    resp = api_client.patch(
        f"/api/courses/{cid}/discipline",
        json={"user_id": "guest_01", "category": "astrology_invalid"},
    )
    assert resp.status_code in {400, 422}


def test_t2_f6_02_patch_discipline_unknown_course_404(api_client: Any) -> None:
    resp = api_client.patch(
        "/api/courses/nonexistent_xyz/discipline",
        json={"user_id": "guest_01", "category": "computer_science"},
    )
    assert resp.status_code == 404


def test_t2_f6_03_patch_discipline_missing_category_field_rejected_or_safe(
    api_client: Any, e2e_backend: Any
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    resp = api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01"})
    assert resp.status_code in {400, 422}


def test_t2_f6_04_repeated_override_switches_do_not_erase_selected_project_or_mastery(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Sticky Project"},
    )
    learned_before = {
        n["id"]: n.get("learned")
        for n in api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()["nodes"]
    }
    for cat in ("computer_science", "economics_finance", "humanities_law", "stem_theoretical"):
        r = api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": cat})
        assert r.status_code == 200

    proj = api_client.get(f"/api/courses/{cid}/project", params={"user_id": "guest_01"}).json()
    assert proj["enabled"] is True
    assert proj["workspace"]["title"] == "Sticky Project"
    learned_after = {
        n["id"]: n.get("learned")
        for n in api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()["nodes"]
    }
    assert learned_after == learned_before


def test_t2_f6_05_override_to_same_category_is_idempotent(
    api_client: Any, e2e_backend: Any
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    r1 = api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": "natural_sciences"})
    r2 = api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": "natural_sciences"})
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r2.json()["mode_state"]["discipline_profile"]["category"] == "natural_sciences"


# ==============================================================================
# F7 Boundaries: 2-Tier Pedagogy Neutrality & Multi-Course Isolation (5 tests)
# ==============================================================================


def test_t2_f7_01_general_discipline_uses_neutral_balanced_pedagogy(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": "general"})
    sugs = api_client.post(f"/api/courses/{cid}/project/suggestions", json={"user_id": "guest_01"}).json()["suggestions"]
    assert len(sugs) == 3

    with _ws_connect(ws_url, f"t2_f7_01_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Tóm tắt nội dung chính",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        assert any(ev.get("kind") == "final" for ev in events)


def test_t2_f7_02_humanities_board_renders_without_required_latex(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": "humanities_law"})

    e2e_backend.reset_llm()
    with _ws_connect(ws_url, f"t2_f7_02_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Đối chiếu hai lập luận pháp lý",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                        "workspace_telemetry": {"course_id": cid, "discipline_category": "humanities_law"},
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        final_ev = next((ev for ev in events if ev.get("kind") == "final"), None)
        assert final_ev is not None
        board_ops = [b.get("op") for b in ((final_ev.get("payload") or {}).get("board_actions") or [])]
        assert any(op in {"diagram_flow", "pin_excerpt", "note"} for op in board_ops)


def test_t2_f7_03_stem_to_humanities_override_updates_suggestions_even_when_project_none(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    api_client.post(f"/api/courses/{cid}/project/select", json={"user_id": "guest_01", "selection_mode": "none"})
    api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": "humanities_law"})

    sugs = api_client.post(f"/api/courses/{cid}/project/suggestions", json={"user_id": "guest_01", "refresh": True}).json()["suggestions"]
    assert all(s["discipline"] == "humanities_law" for s in sugs)

    e2e_backend.reset_llm()
    with _ws_connect(ws_url, f"t2_f7_03_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Phân tích phản biện vấn đề này",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                    },
                }
            )
        )
        _collect_chat_events(ws)
    assert "humanities_law" in "\n".join(e2e_backend.get_recorded_prompts()).lower()


def test_t2_f7_04_telemetry_unknown_or_null_discipline_category_safe_fallback(
    ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    with _ws_connect(ws_url, f"t2_f7_04_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Kiểm tra telemetry null discipline",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                        "workspace_telemetry": {"discipline_category": None, "project_enabled": False},
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        assert any(ev.get("kind") == "final" for ev in events)


def test_t2_f7_05_cross_discipline_multi_course_isolation(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    d_cs = _make_markdown_doc("Course CS", [("Chapter 1: Code", [("Section 1.1: Loops", "Python for loop.")])])
    r_cs = _ingest_doc(
        api_client,
        file_name=f"f7_iso_cs_{uuid.uuid4().hex[:6]}.md",
        content=d_cs,
        depth_choice="deep",
        course_title="Isolated CS Course",
        discipline_override="computer_science",
    )
    d_law = _make_markdown_doc("Course Law", [("Chapter 1: Law", [("Section 1.1: Tort", "Tort liability case.")])])
    r_law = _ingest_doc(
        api_client,
        file_name=f"f7_iso_law_{uuid.uuid4().hex[:6]}.md",
        content=d_law,
        depth_choice="deep",
        course_title="Isolated Law Course",
        discipline_override="humanities_law",
    )

    with _ws_connect(ws_url, f"t2_f7_05_{uuid.uuid4().hex[:8]}") as ws:
        e2e_backend.reset_llm()
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Hỏi môn CS",
                        "mode": "LOCAL_QA",
                        "target_file": r_cs["doc_id"],
                        "target_section": "Section 1.1: Loops",
                        "course_id": r_cs["course_id"],
                    },
                }
            )
        )
        _collect_chat_events(ws)
        p_cs = "\n".join(e2e_backend.get_recorded_prompts()).lower()

        e2e_backend.reset_llm()
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Hỏi môn Luật",
                        "mode": "LOCAL_QA",
                        "target_file": r_law["doc_id"],
                        "target_section": "Section 1.1: Tort",
                        "course_id": r_law["course_id"],
                    },
                }
            )
        )
        _collect_chat_events(ws)
        p_law = "\n".join(e2e_backend.get_recorded_prompts()).lower()

    def _strip_ui_action_protocol(prompt_text: str) -> str:
        return "\n".join(
            line
            for line in prompt_text.splitlines()
            if "[ui action bus protocol]" not in line and "set_course_discipline" not in line
        )

    p_cs_body = _strip_ui_action_protocol(p_cs)
    p_law_body = _strip_ui_action_protocol(p_law)

    assert "computer_science" in p_cs_body and "humanities_law" not in p_cs_body
    assert "humanities_law" in p_law_body and "computer_science" not in p_law_body
    assert "active profile: discipline=computer_science" in p_cs_body
    assert "whiteboard presentation (stem / code / quantitative)" in p_cs_body and "lập luận & đối chiếu" not in p_cs_body
    assert "active profile: discipline=humanities_law" in p_law_body
    assert "lập luận & đối chiếu" in p_law_body and "whiteboard presentation (stem / code / quantitative)" not in p_law_body


# ==============================================================================
# F8 Boundaries: Project Suggestion & Selection Validation (5 tests)
# ==============================================================================


def test_t2_f8_01_select_unknown_suggestion_id_rejected_4xx(
    api_client: Any, e2e_backend: Any
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    resp = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "suggested", "suggestion_id": "nonexistent_999"},
    )
    assert resp.status_code in {400, 404}


def test_t2_f8_02_select_custom_with_empty_title_rejected_4xx(
    api_client: Any, e2e_backend: Any
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    resp = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "   "},
    )
    assert resp.status_code in {400, 422}


def test_t2_f8_03_select_invalid_selection_mode_rejected_4xx(
    api_client: Any, e2e_backend: Any
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    resp = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "random_mode"},
    )
    assert resp.status_code in {400, 422}


def test_t2_f8_04_select_oversized_custom_title_handled_safely(
    api_client: Any, e2e_backend: Any
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    huge_title = "Project_" + ("X" * 2000)
    resp = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": huge_title},
    )
    assert resp.status_code in {200, 400, 422}
    if resp.status_code == 200:
        assert len(resp.json()["workspace"]["title"]) <= 2010


def test_t2_f8_05_suggestions_on_unknown_course_404(api_client: Any) -> None:
    resp = api_client.post("/api/courses/nonexistent_xyz/project/suggestions", json={"user_id": "guest_01"})
    assert resp.status_code == 404


# ==============================================================================
# F9 Boundaries: Milestone Edges & Stage 3/4 Negative Boundaries (5 tests)
# ==============================================================================


def test_t2_f9_01_empty_course_zero_chapters_produces_safe_empty_milestones(api_client: Any) -> None:
    cid = api_client.post("/api/courses", json={"title": "Zero Chapter Course"}).json()["course"]["course_id"]
    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Empty Course Project"},
    )
    assert sel.status_code == 200
    assert sel.json()["workspace"]["milestones"] == []


def test_t2_f9_02_single_chapter_course_produces_single_milestone(api_client: Any) -> None:
    d1 = _make_markdown_doc("Single Chapter", [("Chapter 1: Solo", [("Section 1.1: One", "Only chapter.")])])
    r1 = _ingest_doc(
        api_client,
        file_name=f"f9_solo_{uuid.uuid4().hex[:6]}.md",
        content=d1,
        depth_choice="deep",
        course_title="Single Chapter Course",
    )
    sel = api_client.post(
        f"/api/courses/{r1['course_id']}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Solo Milestone"},
    ).json()
    assert len(sel["workspace"]["milestones"]) == 1
    assert sel["workspace"]["milestones"][0]["linked_chapter"] == "Chapter 1: Solo"


def test_t2_f9_03_stage3_project_studio_routes_mounted_and_guarded(api_client: Any) -> None:
    assert api_client.get("/api/project-studio/workspaces").status_code == 400
    assert (
        api_client.get(
            "/api/project-studio/workspaces",
            params={"course_id": "nonexistent_course_xyz", "user_id": "guest_01"},
        ).status_code
        == 404
    )
    assert api_client.post("/api/project-studio/sync", json={}).status_code == 422
    assert api_client.post("/api/project-studio/sync", json={"course_id": "   "}).status_code == 400
    assert api_client.post("/api/project-studio/sync", json={"course_id": "nonexistent_course_xyz"}).status_code == 404
    assert (
        api_client.post(
            "/api/project-studio/sync",
            json={"course_id": "nonexistent_course_xyz", "actor": "tutor"},
        ).status_code
        == 403
    )
    assert (
        api_client.put(
            "/api/project-studio/draft",
            json={
                "course_id": "nonexistent_course_xyz",
                "milestone_id": "m1",
                "deliverable_id": "d1",
                "draft_content": "Tutor draft",
                "actor": "tutor",
            },
        ).status_code
        == 403
    )
    assert api_client.post("/api/project-studio/deliverables", json={}).status_code == 422
    assert (
        api_client.post(
            "/api/project-studio/deliverables",
            json={
                "course_id": "nonexistent_course_xyz",
                "milestone_id": "m1",
                "deliverable_id": "d1",
                "draft_content": "   ",
            },
        ).status_code
        == 400
    )
    assert (
        api_client.post(
            "/api/project-studio/deliverables",
            json={
                "course_id": "nonexistent_course_xyz",
                "milestone_id": "m1",
                "deliverable_id": "d1",
                "draft_content": "Tutor submission",
                "actor": "tutor",
            },
        ).status_code
        == 403
    )


def test_t2_f9_04_stage3_project_studio_present_and_stage4_absent() -> None:
    studio_files = [
        p.name for p in (FRONTEND_DIR / "components").rglob("*.tsx") if "projectstudio" in p.name.lower()
    ]
    assert "ProjectStudioPanel.tsx" in studio_files
    panel_text = (FRONTEND_DIR / "components" / "canvas" / "ProjectStudioPanel.tsx").read_text(encoding="utf-8")
    for testid in (
        "project-studio-panel",
        "project-milestone-rail",
        "project-deliverable-workspace",
        "project-building-blocks-tray",
        "project-rubric-review",
        "project-export-md-btn",
    ):
        assert testid in panel_text

    workbench_files = [
        p.name for p in (FRONTEND_DIR / "components").rglob("*.tsx") if "codeworkbench" in p.name.lower()
    ]
    assert workbench_files == []


def test_t2_f9_05_stage4_code_workbench_routes_strictly_404(api_client: Any) -> None:
    assert api_client.get("/api/code-workbench/sessions").status_code == 404
    assert api_client.post("/api/code-workbench/dry-run", json={}).status_code == 404


# ==============================================================================
# F10 Boundaries: Mid-Stream Toggle, Partial Chapter Mastery & Freeze Cycles (5 tests)
# ==============================================================================


def test_t2_f10_01_toggle_disable_when_no_project_selected_graceful(api_client: Any) -> None:
    cid = api_client.post("/api/courses", json={"title": "No Project Toggle Off"}).json()["course"]["course_id"]
    resp = api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": False})
    assert resp.status_code in {200, 400}
    if resp.status_code == 200:
        assert resp.json()["enabled"] is False


def test_t2_f10_02_toggle_enable_when_no_project_selected_opens_unselected_or_suggestions(
    api_client: Any,
) -> None:
    d1 = _make_markdown_doc("No Project Yet", [("Chapter 1: C1", [("Section 1.1: S1", "Initial text.")])])
    r1 = _ingest_doc(
        api_client,
        file_name=f"f10_nop_{uuid.uuid4().hex[:6]}.md",
        content=d1,
        depth_choice="express",
        course_title="No Project Yet Course",
    )
    resp = api_client.post(
        f"/api/courses/{r1['course_id']}/project/toggle",
        json={"user_id": "guest_01", "enabled": True},
    )
    assert resp.status_code in {200, 400}
    if resp.status_code == 200:
        pdata = resp.json()
        assert len(pdata.get("suggestions") or []) == 3


def test_t2_f10_03_repeated_freeze_unfreeze_cycles_preserve_milestone_data(api_client: Any) -> None:
    d1 = _make_markdown_doc("Cycle Doc", [("Chapter 1: C1", [("Section 1.1: S1", "Cycle content.")])])
    r1 = _ingest_doc(
        api_client,
        file_name=f"f10_cyc_{uuid.uuid4().hex[:6]}.md",
        content=d1,
        depth_choice="deep",
        course_title="Cycle Freeze Course",
    )
    cid = r1["course_id"]
    _wait_bg_ready(api_client, cid)
    ch1 = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01", "chapter": "Chapter 1: C1"}).json()["nodes"]
    api_client.post(f"/api/documents/{r1['doc_id']}/concepts/learn", json={"user_id": "guest_01", "concept_ids": [n["id"] for n in ch1]})

    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Cycle Project"},
    ).json()
    orig_pid = sel["workspace"]["project_id"]

    for state in (False, True, False, True):
        t = api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": state})
        assert t.status_code == 200
        assert t.json()["workspace"]["project_id"] == orig_pid
        assert t.json()["workspace"]["milestones"][0]["status"] == "completed"


def test_t2_f10_04_midstream_enable_with_zero_completed_chapters_ticks_none(api_client: Any) -> None:
    d1 = _make_markdown_doc(
        "Zero Mastery Course",
        [
            ("Chapter 1: Unlearned A", [("Section 1.1: U1", "Unlearned topic A.")]),
            ("Chapter 2: Unlearned B", [("Section 2.1: U2", "Unlearned topic B.")]),
        ],
    )
    r1 = _ingest_doc(
        api_client,
        file_name=f"f10_zero_{uuid.uuid4().hex[:6]}.md",
        content=d1,
        depth_choice="express",
        course_title="Zero Mastery Project",
    )
    cid = r1["course_id"]
    _wait_bg_ready(api_client, cid)
    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Zero Completed"},
    ).json()
    assert all(m["status"] != "completed" for m in sel["workspace"]["milestones"])


def test_t2_f10_05_partial_chapter_completion_does_not_prematurely_complete_milestone(
    api_client: Any,
) -> None:
    d1 = _make_markdown_doc(
        "Partial Mastery Course",
        [
            (
                "Chapter 1: Two Concepts",
                [
                    ("Section 1.1: Concept Alpha", "Alpha theorem describes invariant subspace scaling."),
                    ("Section 1.2: Concept Beta", "Beta lemma proves orthogonal decomposition convergence."),
                ],
            )
        ],
    )
    r1 = _ingest_doc(
        api_client,
        file_name=f"f10_part_{uuid.uuid4().hex[:6]}.md",
        content=d1,
        depth_choice="express",
        course_title="Partial Chapter Course",
    )
    cid = r1["course_id"]
    _wait_bg_ready(api_client, cid)

    nodes = api_client.get(
        f"/api/courses/{cid}/graph",
        params={"user_id": "guest_01", "chapter": "Chapter 1: Two Concepts"},
    ).json()["nodes"]
    assert len(nodes) >= 2
    # Mark ONLY 1 of >=2 concepts learned
    api_client.post(
        f"/api/documents/{r1['doc_id']}/concepts/learn",
        json={"user_id": "guest_01", "concept_ids": [nodes[0]["id"]]},
    )

    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Partial Check"},
    ).json()
    assert sel["workspace"]["milestones"][0]["status"] != "completed"


# ==============================================================================
# F11 Boundaries: UI Action Bus Sanitization, Tier-2 Guards & LIFO Order (5 tests)
# ==============================================================================


def test_t2_f11_01_unknown_course_ui_action_op_dropped_safely() -> None:
    for forbidden in (
        "open_project_studio",
        "submit_deliverable",
        "write_project_draft",
        "complete_project_milestone",
        "run_symbolic_dry_run",
        "hack_course_mode",
    ):
        assert normalize_ui_action({"op": forbidden, "params": {}}) is None


def test_t2_f11_02_spoofed_confirm_required_false_on_tier2_still_enforced() -> None:
    spoofed = normalize_ui_action(
        {
            "op": "delete_course",
            "params": {"course_id": "c1"},
            "autonomy_tier": "auto_undo",
            "requires_confirmation": False,
            "reversible": True,
        }
    )
    assert spoofed is not None
    assert spoofed["autonomy_tier"] == "confirm_required"
    assert spoofed["requires_confirmation"] is True
    assert spoofed["reversible"] is False

    stage2_act = normalize_ui_action(
        {
            "op": "set_course_discipline",
            "params": {"category": "computer_science"},
        }
    )
    assert stage2_act is not None
    assert stage2_act["autonomy_tier"] == "auto_undo"
    assert stage2_act["requires_confirmation"] is False
    assert stage2_act["reversible"] is True

    escalated_stage2_act = normalize_ui_action(
        {
            "op": "set_course_discipline",
            "params": {"category": "computer_science"},
            "requires_confirmation": True,
        }
    )
    assert escalated_stage2_act is not None
    assert escalated_stage2_act["autonomy_tier"] == "confirm_required"
    assert escalated_stage2_act["requires_confirmation"] is True


def test_t2_f11_03_stage2_ui_action_invalid_params_handled_gracefully(
    ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        '[[UI_ACTION:{"op":"set_course_discipline","params":{"category":"alchemy"}}]] '
        '[[UI_ACTION:{"op":"set_course_project","params":{}}]] '
        "Phản hồi an toàn."
    )
    with _ws_connect(ws_url, f"t2_f11_03_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Thử tham số không hợp lệ",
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


def test_t2_f11_04_multi_step_ui_action_undo_restores_exact_sequence(
    ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        f'[[UI_ACTION:{{"action_id":"s2_1","op":"set_depth_mode","params":{{"depth_mode":"express","course_id":"{cid}"}},"label":"Express"}}]] '
        f'[[UI_ACTION:{{"action_id":"s2_2","op":"set_course_discipline","params":{{"category":"economics_finance","course_id":"{cid}"}},"label":"Econ"}}]] '
        f'[[UI_ACTION:{{"action_id":"s2_3","op":"set_course_project","params":{{"enabled":true,"selection_mode":"custom","custom_title":"Macro","course_id":"{cid}"}},"label":"Project"}}]]'
    )
    with _ws_connect(ws_url, f"t2_f11_04_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Áp dụng chuỗi 3 thao tác cấp môn học",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                    },
                }
            )
        )
        events = _collect_chat_events(ws)
        actions = _extract_ui_actions(events)
        assert [a["op"] for a in actions] == ["set_depth_mode", "set_course_discipline", "set_course_project"]
        assert all(a["autonomy_tier"] == "auto_undo" and a["reversible"] is True for a in actions)

        # Simulate LIFO client undo confirmations back to server
        for act in reversed(actions):
            ws.send(
                json.dumps(
                    {
                        "type": "UI_ACTION_RESULT",
                        "payload": {
                            "user_id": "guest_01",
                            "action_id": act["action_id"],
                            "op": act["op"],
                            "status": "undone",
                        },
                    }
                )
            )
            ack = json.loads(ws.recv(timeout=5))
            assert ack["type"] == "UI_ACTION_RESULT_ACK"
            assert ack["payload"]["action_id"] == act["action_id"]
            assert ack["payload"]["status"] == "undone"


def test_t2_f11_05_ws_telemetry_invalid_project_fields_do_not_crash_session(
    ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    with _ws_connect(ws_url, f"t2_f11_05_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "guest_01",
                        "workspace_telemetry": {
                            "course_id": seed["course_id"],
                            "discipline_category": "invalid_cat_xyz",
                            "project_enabled": "yes_bad_bool",
                            "project_frozen": None,
                            "project_title": 12345,
                        },
                    },
                }
            )
        )
        err_frame = json.loads(ws.recv(timeout=5))
        assert err_frame.get("type") == "ERROR"
        assert "WORKSPACE_TELEMETRY" in str((err_frame.get("payload") or {}).get("error") or "")

        # Session must remain alive and serve subsequent CHAT_STREAM cleanly
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Kiểm tra kết nối sau telemetry lỗi",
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
