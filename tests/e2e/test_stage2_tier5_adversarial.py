"""Tier 5 White-Box Adversarial Coverage & Regression Tests for Lemma Stage 2 (GAP-S2-01..GAP-S2-08).

Tests run against the genuine isolated FastAPI + WebSocket + LearningApplication +
RuntimeEngine + MultiAgentRuntime + Neo4jManager + IngestionService stack.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import re
import threading
import time
from typing import Any, Dict, Iterator, List, Tuple
import uuid

import pytest

from application.discipline_profiler import HUMANITIES_SOCIAL_ECON_GROUP, STEM_GROUP

pytestmark = [pytest.mark.e2e, pytest.mark.stage2]

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_markdown_doc(chapters: List[Tuple[str, List[Tuple[str, str]]]]) -> str:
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
        time.sleep(0.05)
    raise AssertionError(f"Timed out waiting for course {course_id} BG completion; last={last_body}")


@contextmanager
def _ws_connect(ws_url: str, session_id: str) -> Iterator[Any]:
    ws_sync = pytest.importorskip("websockets.sync.client")
    with ws_sync.connect(f"{ws_url}/api/ws/session/{session_id}", open_timeout=10, close_timeout=5) as ws:
        hello = json.loads(ws.recv(timeout=5))
        assert hello["type"] == "CONNECTED"
        yield ws


def test_tier5_s2_gap01_cross_user_project_isolation_never_leaks_to_guest_or_bob(
    api_client: Any, e2e_backend: Any
) -> None:
    """GAP-S2-01: Saving a project as 'alice' leaves 'guest_01' and 'bob' with selection_mode='none' and workspace=None."""
    content = _make_markdown_doc(
        [
            ("Chapter 1: Systems", [("Section 1.1: Concurrency", "Mutex locks and isolation boundaries across users. " * 25)]),
        ]
    )
    ing = _ingest_doc(
        api_client,
        file_name=f"t5_gap01_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        user_id="alice",
        course_title="Alice Isolated Course",
    )
    cid = ing["course_id"]
    _wait_bg_ready(api_client, cid, user_id="alice")

    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "alice", "selection_mode": "custom", "custom_title": "Alice Secret Project"},
    )
    assert sel.status_code == 200
    assert sel.json()["workspace"]["title"] == "Alice Secret Project"

    for victim in ("guest_01", "bob"):
        proj = api_client.get(f"/api/courses/{cid}/project", params={"user_id": victim})
        assert proj.status_code == 200
        pdata = proj.json()
        assert pdata["enabled"] is False
        assert pdata["selection_mode"] == "none"
        assert pdata["workspace"] is None

        courses = api_client.get("/api/courses", params={"user_id": victim}).json()["courses"]
        row = next(c for c in courses if c["course_id"] == cid)
        assert row["project_state"]["selection_mode"] == "none"
        assert row["project_state"]["workspace"] is None

    # Verify reload from graph_local.json preserves isolation
    e2e_backend.graph_db._load_local_snapshot()
    assert e2e_backend.graph_db.get_course_project_state(cid, user_id="guest_01") is None
    assert e2e_backend.graph_db.get_course_project_state(cid, user_id="bob") is None
    assert e2e_backend.graph_db.get_course_project_state(cid, user_id="alice")["workspace"]["title"] == "Alice Secret Project"


def test_tier5_s2_gap02_failed_and_cancelled_bg_extraction_report_honest_not_ready_status(
    api_client: Any, e2e_backend: Any, monkeypatch: Any
) -> None:
    """GAP-S2-02: Failed or cancelled background extraction must never report status='completed' or deep_ready=True."""
    # 1. Force worker exception during background extraction
    orig_extract = e2e_backend.ingestion_service._process_single_window

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Simulated background worker crash")

    monkeypatch.setattr(e2e_backend.ingestion_service, "_process_single_window", _boom)

    content = _make_markdown_doc(
        [
            ("Chapter 1: Fault", [("Section 1.1: Crash", "Failure handling test content. " * 25)]),
            ("Chapter 2: Retry", [("Section 2.1: Recover", "Recovery path verification. " * 25)]),
        ]
    )
    ing_err = _ingest_doc(
        api_client,
        file_name=f"t5_gap02_err_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="express",
        course_title="BG Error Course",
    )
    cid_err = ing_err["course_id"]
    doc_err = ing_err["doc_id"]

    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        st = api_client.get(f"/api/documents/{doc_err}/ingestion-status").json()
        if st.get("status") == "error":
            break
        time.sleep(0.05)

    course_st = api_client.get(f"/api/documents/course::{cid_err}/ingestion-status").json()
    assert course_st["status"] == "error"
    assert course_st["percent"] == 0.0

    mode_err = api_client.get(f"/api/courses/{cid_err}/mode").json()["mode_state"]
    assert mode_err["bg_extraction_status"] != "completed"
    assert mode_err["bg_extraction_progress"] < 100.0
    assert mode_err["deep_ready"] is False

    # 2. Restore normal extractor, block on gate, and cancel mid-extraction
    gate = threading.Event()

    def _slow_extract(*args: Any, **kwargs: Any) -> Any:
        gate.wait(timeout=3.0)
        return orig_extract(*args, **kwargs)

    monkeypatch.setattr(e2e_backend.ingestion_service, "_process_single_window", _slow_extract)
    ing_cancel = _ingest_doc(
        api_client,
        file_name=f"t5_gap02_cancel_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="express",
        course_title="BG Cancel Course",
    )
    cid_cancel = ing_cancel["course_id"]
    doc_cancel = ing_cancel["doc_id"]

    e2e_backend.ingestion_service.cancel_job(doc_cancel)
    gate.set()

    cancel_agg = api_client.get(f"/api/documents/course::{cid_cancel}/ingestion-status").json()
    assert cancel_agg["status"] == "cancelled"
    assert cancel_agg["percent"] < 100.0

    mode_cancel = api_client.get(f"/api/courses/{cid_cancel}/mode").json()["mode_state"]
    assert mode_cancel["bg_extraction_status"] != "completed"
    assert mode_cancel["bg_extraction_progress"] < 100.0
    assert mode_cancel["deep_ready"] is False


def test_tier5_s2_gap03_delete_document_prunes_toc_and_syncs_milestones_preserving_completed(
    api_client: Any, e2e_backend: Any
) -> None:
    """GAP-S2-03: DELETE /api/documents/{doc_id} prunes syllabus TOC and removes uncompleted milestones while keeping completed ones."""
    doc_a = _make_markdown_doc(
        [("Chapter Alpha", [("Section Alpha 1", "Algorithm design and binary trees. " * 30)])]
    )
    doc_b = _make_markdown_doc(
        [("Chapter Beta", [("Section Beta 1", "Graph shortest paths and Dijkstra. " * 30)])]
    )
    doc_c = _make_markdown_doc(
        [("Chapter Gamma", [("Section Gamma 1", "Dynamic programming optimal substructure. " * 30)])]
    )

    ing_a = _ingest_doc(
        api_client,
        file_name=f"t5_gap03_a_{uuid.uuid4().hex[:6]}.md",
        content=doc_a,
        depth_choice="deep",
        course_title="Delete Sync Course",
    )
    cid = ing_a["course_id"]
    ing_b = _ingest_doc(
        api_client,
        file_name=f"t5_gap03_b_{uuid.uuid4().hex[:6]}.md",
        content=doc_b,
        course_id=cid,
        depth_choice="deep",
    )
    ing_c = _ingest_doc(
        api_client,
        file_name=f"t5_gap03_c_{uuid.uuid4().hex[:6]}.md",
        content=doc_c,
        course_id=cid,
        depth_choice="deep",
    )
    _wait_bg_ready(api_client, cid)

    # Mark Chapter Beta completed via section handover BEFORE deleting docB and docC
    e2e_backend.graph_db.save_section_handover(
        "guest_01",
        ing_b["doc_id"],
        "Section Beta 1",
        {"from_section": "Section Beta 1", "summary_text": "Completed Beta"},
    )

    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "3-Doc Project"},
    )
    assert sel.status_code == 200
    before_ms = {m["linked_chapter"]: m["status"] for m in sel.json()["workspace"]["milestones"]}
    assert list(before_ms.keys()) == ["Chapter Alpha", "Chapter Beta", "Chapter Gamma"]
    assert before_ms["Chapter Beta"] == "completed"
    assert before_ms["Chapter Gamma"] != "completed"

    # Delete uncompleted docC -> Chapter Gamma removed from syllabus TOC AND milestones
    del_c = api_client.delete(f"/api/documents/{ing_c['doc_id']}")
    assert del_c.status_code == 200

    syl_after_c = api_client.get(f"/api/courses/{cid}/syllabus", params={"user_id": "guest_01"}).json()
    assert list(syl_after_c["table_of_contents"].keys()) == ["Chapter Alpha", "Chapter Beta"]
    proj_after_c = api_client.get(f"/api/courses/{cid}/project", params={"user_id": "guest_01"}).json()
    assert [m["linked_chapter"] for m in proj_after_c["workspace"]["milestones"]] == [
        "Chapter Alpha",
        "Chapter Beta",
    ]

    # Delete completed docB -> Chapter Beta pruned from syllabus TOC, while already-completed milestone is preserved!
    del_b = api_client.delete(f"/api/documents/{ing_b['doc_id']}")
    assert del_b.status_code == 200

    syl_after_b = api_client.get(f"/api/courses/{cid}/syllabus", params={"user_id": "guest_01"}).json()
    assert list(syl_after_b["table_of_contents"].keys()) == ["Chapter Alpha"]
    proj_after_b = api_client.get(f"/api/courses/{cid}/project", params={"user_id": "guest_01"}).json()
    by_chap_b = {m["linked_chapter"]: m["status"] for m in proj_after_b["workspace"]["milestones"]}
    assert "Chapter Alpha" in by_chap_b
    assert by_chap_b["Chapter Beta"] == "completed"


def test_tier5_s2_gap04_stale_suggestion_undo_succeeds_after_discipline_switch_and_bogus_400(
    api_client: Any,
) -> None:
    """GAP-S2-04: Undoing back to a prior suggested project succeeds after discipline switch; bogus suggestion_id still returns 400."""
    content = _make_markdown_doc(
        [("Chapter 1: Algorithms", [("Section 1.1: Trees", "Python algorithm binary tree complexity O(n log n). " * 30)])]
    )
    ing = _ingest_doc(
        api_client,
        file_name=f"t5_gap04_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="CS Undo Resilience",
    )
    cid = ing["course_id"]
    _wait_bg_ready(api_client, cid)

    sugg_res = api_client.post(f"/api/courses/{cid}/project/suggestions", json={"user_id": "guest_01"})
    assert sugg_res.status_code == 200
    old_sid = sugg_res.json()["suggestions"][0]["suggestion_id"]
    old_title = sugg_res.json()["suggestions"][0]["title"]

    assert (
        api_client.post(
            f"/api/courses/{cid}/project/select",
            json={"user_id": "guest_01", "selection_mode": "suggested", "suggestion_id": old_sid},
        ).status_code
        == 200
    )

    # Switch discipline -> replaces state.suggestions with humanities_law IDs
    disc_res = api_client.patch(
        f"/api/courses/{cid}/discipline",
        json={"user_id": "guest_01", "category": "humanities_law"},
    )
    assert disc_res.status_code == 200
    new_sids = {s["suggestion_id"] for s in disc_res.json()["project_state"]["suggestions"]}
    assert old_sid not in new_sids

    # Switch project to custom
    assert (
        api_client.post(
            f"/api/courses/{cid}/project/select",
            json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Temporary Custom"},
        ).status_code
        == 200
    )

    # Undo back to old_sid -> succeeds with 200 and restores old_title
    undo_res = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "suggested", "suggestion_id": old_sid},
    )
    assert undo_res.status_code == 200
    assert undo_res.json()["selection_mode"] == "suggested"
    assert undo_res.json()["workspace"]["title"] == old_title

    # Bogus suggestion_id must still fail 400
    bogus = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "suggested", "suggestion_id": "sug_totally_bogus_404"},
    )
    assert bogus.status_code == 400


def test_tier5_s2_gap08b_medicine_biology_and_all_disciplines_tier_parity_and_ws_pedagogy(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    """GAP-S2-08b: medicine_biology aligns as STEM tier on both backend prompts and frontend DISCIPLINE_META."""
    ts_path = REPO_ROOT / "frontend" / "src" / "utils" / "stage2CourseState.ts"
    ts_text = ts_path.read_text(encoding="utf-8")
    med_match = re.search(
        r"\[DISCIPLINE_CATEGORIES\.MEDICINE_BIOLOGY\]\s*:\s*\{(.*?)\n\s*\}",
        ts_text,
        re.DOTALL,
    )
    assert med_match is not None
    assert 'pedagogyTier: "stem"' in med_match.group(1)
    assert 'boardStyle: "stem_symbolic"' in med_match.group(1)

    for cat in ("medicine_biology", "humanities_law"):
        assert (cat in STEM_GROUP) != (cat in HUMANITIES_SOCIAL_ECON_GROUP)

    content = _make_markdown_doc(
        [("Chapter 1: Cell Biology", [("Section 1.1: Enzymes", "Enzyme kinetics, clinical diagnosis, physiology and pharmacology. " * 30)])]
    )
    ing = _ingest_doc(
        api_client,
        file_name=f"t5_gap08_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Medical Biochemistry",
        discipline_override="medicine_biology",
    )
    cid = ing["course_id"]
    _wait_bg_ready(api_client, cid)

    e2e_backend.reset_llm()
    with _ws_connect(ws_url, f"t5_gap08_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Giải thích động học enzyme",
                        "mode": "LOCAL_QA",
                        "target_file": f"course::{cid}",
                        "target_section": "Section 1.1: Enzymes",
                        "course_id": cid,
                    },
                }
            )
        )
        for _ in range(50):
            frame = json.loads(ws.recv(timeout=10))
            if frame.get("type") == "CHAT_STREAM_EVENT" and frame.get("payload", {}).get("kind") == "final":
                break

    prompts = "\n".join(e2e_backend.get_recorded_prompts())
    assert "Discipline=medicine_biology" in prompts
    assert "STEM / CODE / QUANTITATIVE" in prompts


def test_tier5_s2_stage3_mounted_validation_and_stage4_404_preserved(api_client: Any) -> None:
    """Stage 3 routes enforce validation & Anti-Ghostwriting while Stage 4 remains strictly 404."""
    assert api_client.get("/api/project-studio/workspaces").status_code == 400
    assert (
        api_client.get(
            "/api/project-studio/workspaces",
            params={"course_id": "nonexistent_c1", "user_id": "guest_01"},
        ).status_code
        == 404
    )
    assert api_client.post("/api/project-studio/sync", json={"course_id": "nonexistent_c1"}).status_code == 404
    assert (
        api_client.put(
            "/api/project-studio/draft",
            json={
                "course_id": "nonexistent_c1",
                "milestone_id": "ms_1",
                "deliverable_id": "del_1",
                "draft_content": "Tutor ghostwrite probe",
                "actor": "tutor",
            },
        ).status_code
        == 403
    )
    assert api_client.get("/api/code-workbench/sessions").status_code == 404
    assert api_client.post("/api/code-workbench/dry-run", json={"code": "x=1"}).status_code == 404


def test_tier5_s2_r2_01_unmigrated_legacy_project_state_never_leaks_on_api_routes(
    api_client: Any, e2e_backend: Any
) -> None:
    """BUG-R2-01: Unmigrated Stage 1 legacy project_state (guest_01) must never leak to bob/alice on GET project or GET courses."""
    cid = f"c_legacy_{uuid.uuid4().hex[:6]}"
    e2e_backend.graph_db.create_course("Legacy Guest Course", course_id=cid)
    with e2e_backend.graph_db._get_snapshot_lock():
        course = e2e_backend.graph_db._courses_store()[cid]
        course["project_states"] = {}
        course["project_state"] = {
            "course_id": cid,
            "enabled": True,
            "frozen": False,
            "selection_mode": "custom",
            "workspace": {
                "project_id": "proj_guest_legacy",
                "course_id": cid,
                "user_id": "guest_01",
                "title": "Guest Stage1 Secret Project",
                "summary": "Legacy workspace",
                "discipline": "computer_science",
                "milestones": [],
                "chapter_links": [],
                "completion_percent": 0.0,
                "created_at_ms": 1,
                "updated_at_ms": 1,
            },
        }
        e2e_backend.graph_db._save_local_snapshot()

    for victim in ("bob", "alice"):
        proj_resp = api_client.get(f"/api/courses/{cid}/project", params={"user_id": victim})
        assert proj_resp.status_code == 200
        pdata = proj_resp.json()
        assert pdata["enabled"] is False
        assert pdata["selection_mode"] == "none"
        assert pdata["workspace"] is None

        list_resp = api_client.get("/api/courses", params={"user_id": victim})
        assert list_resp.status_code == 200
        row = next(c for c in list_resp.json()["courses"] if c["course_id"] == cid)
        assert row["project_state"]["enabled"] is False
        assert row["project_state"]["selection_mode"] == "none"
        assert row["project_state"]["workspace"] is None

    guest_resp = api_client.get(f"/api/courses/{cid}/project", params={"user_id": "guest_01"})
    assert guest_resp.status_code == 200
    assert guest_resp.json()["selection_mode"] == "custom"
    assert guest_resp.json()["workspace"]["title"] == "Guest Stage1 Secret Project"


def test_tier5_s2_r2_02_restart_after_failed_or_cancelled_bg_extraction_preserves_not_ready(
    tmp_path: Path,
) -> None:
    """BUG-R2-02: Restarting backend from persisted disk + Qdrant after failed/cancelled ingest_fast_start keeps deep_ready=False and progress < 100."""
    httpx = pytest.importorskip("httpx")
    from tests.e2e.harness import IsolatedE2EBackend

    two_doc_a = _make_markdown_doc([("Chapter 1: Ok", [("Section 1.1: Ok", "Optimization ok content. " * 25)])])
    two_doc_b = _make_markdown_doc([("Chapter 2: Fail", [("Section 2.1: Crash", "Failure crash content. " * 25)])])
    cancel_doc = _make_markdown_doc(
        [
            ("Chapter 1: Cancel A", [("Section 1.1: Cancel A", "Cancel section A content. " * 25)]),
            ("Chapter 2: Cancel B", [("Section 2.1: Cancel B", "Cancel section B content. " * 25)]),
        ]
    )

    backend1 = IsolatedE2EBackend(tmp_dir=tmp_path, port=0, seed=True).start()
    try:
        with httpx.Client(base_url=backend1.base_url, timeout=15.0) as client1:
            # 1. Partial failure course: doc p1 completes, doc p2 errors
            ing_p1 = _ingest_doc(
                client1,
                file_name="r2_p1_ok.md",
                content=two_doc_a,
                depth_choice="express",
                user_id="alice",
                course_title="Restart Partial Fail Course",
            )
            cid_err = ing_p1["course_id"]
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                if client1.get(f"/api/documents/{ing_p1['doc_id']}/ingestion-status").json().get("status") == "completed":
                    break
                time.sleep(0.05)

            orig_proc = backend1.ingestion_service._process_single_window

            def _boom(*args: Any, **kwargs: Any) -> Any:
                raise RuntimeError("Simulated crash on p2")

            backend1.ingestion_service._process_single_window = _boom  # type: ignore[method-assign]
            ing_p2 = _ingest_doc(
                client1,
                file_name="r2_p2_err.md",
                content=two_doc_b,
                course_id=cid_err,
                depth_choice="express",
                user_id="alice",
            )
            doc_p2 = ing_p2["doc_id"]
            deadline_err = time.monotonic() + 8.0
            while time.monotonic() < deadline_err:
                if client1.get(f"/api/documents/{doc_p2}/ingestion-status").json().get("status") == "error":
                    break
                time.sleep(0.05)
            assert client1.get(f"/api/courses/{cid_err}/mode", params={"user_id": "alice"}).json()["mode_state"]["deep_ready"] is False

            # 2. Cancelled course
            gate = threading.Event()

            def _slow(*args: Any, **kwargs: Any) -> Any:
                gate.wait(timeout=3.0)
                return orig_proc(*args, **kwargs)

            backend1.ingestion_service._process_single_window = _slow  # type: ignore[method-assign]
            ing_can = _ingest_doc(
                client1,
                file_name="r2_cancel.md",
                content=cancel_doc,
                depth_choice="express",
                user_id="alice",
                course_title="Restart Cancel Course",
            )
            cid_can = ing_can["course_id"]
            backend1.ingestion_service.cancel_job(ing_can["doc_id"])
            gate.set()
            assert client1.get(f"/api/courses/{cid_can}/mode", params={"user_id": "alice"}).json()["mode_state"]["deep_ready"] is False
    finally:
        backend1.stop()

    # Boot a brand-new backend2 against the SAME persisted tmp_path (empty IngestionService._jobs)
    backend2 = IsolatedE2EBackend(tmp_dir=tmp_path, port=0, seed=False).start()
    try:
        with httpx.Client(base_url=backend2.base_url, timeout=15.0) as client2:
            mode_err = client2.get(f"/api/courses/{cid_err}/mode", params={"user_id": "alice"}).json()["mode_state"]
            assert mode_err["bg_extraction_status"] != "completed"
            assert mode_err["bg_extraction_progress"] == 50.0
            assert mode_err["deep_ready"] is False

            ing_err_after = client2.get(f"/api/documents/course::{cid_err}/ingestion-status").json()
            assert ing_err_after["status"] != "completed"
            assert ing_err_after["percent"] == 50.0
            assert "pending" in ing_err_after["sections"].values()
            assert "ready" in ing_err_after["sections"].values()

            mode_can = client2.get(f"/api/courses/{cid_can}/mode", params={"user_id": "alice"}).json()["mode_state"]
            assert mode_can["bg_extraction_status"] != "completed"
            assert mode_can["bg_extraction_progress"] < 100.0
            assert mode_can["deep_ready"] is False

            ing_can_after = client2.get(f"/api/documents/course::{cid_can}/ingestion-status").json()
            assert ing_can_after["status"] != "completed"
            assert ing_can_after["percent"] < 100.0

            # Deleting errored p2 restores deep_ready=True for remaining completed p1
            assert client2.delete(f"/api/documents/{doc_p2}").status_code == 200
            mode_recovered = client2.get(f"/api/courses/{cid_err}/mode", params={"user_id": "alice"}).json()["mode_state"]
            assert mode_recovered["bg_extraction_status"] == "completed"
            assert mode_recovered["bg_extraction_progress"] == 100.0
            assert mode_recovered["deep_ready"] is True
    finally:
        backend2.stop()


def test_tier5_s2_r2_03_sync_ingest_async_false_syncs_other_users_milestones(
    api_client: Any,
) -> None:
    """BUG-R2-03: Synchronous POST /api/ingest (async_mode=false) by bob updates alice's active course project milestones."""
    doc1 = _make_markdown_doc(
        [("Chapter Sync 1", [("Section S1", "Linear algebra eigenvalues and vectors. " * 25)])]
    )
    doc2 = _make_markdown_doc(
        [("Chapter Sync 2", [("Section S2", "Singular value decomposition and PCA. " * 25)])]
    )

    ing1 = _ingest_doc(
        api_client,
        file_name=f"t5_r2_03_a_{uuid.uuid4().hex[:6]}.md",
        content=doc1,
        depth_choice="deep",
        user_id="alice",
        course_title="Sync Ingest MultiUser",
        async_mode=False,
    )
    cid = ing1["course_id"]

    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "alice", "selection_mode": "custom", "custom_title": "Alice Sync Proj"},
    )
    assert sel.status_code == 200
    assert [m["linked_chapter"] for m in sel.json()["workspace"]["milestones"]] == ["Chapter Sync 1"]

    # Bob ingests doc2 synchronously with async_mode=False
    _ingest_doc(
        api_client,
        file_name=f"t5_r2_03_b_{uuid.uuid4().hex[:6]}.md",
        content=doc2,
        depth_choice="deep",
        user_id="bob",
        course_id=cid,
        async_mode=False,
    )

    alice_proj = api_client.get(f"/api/courses/{cid}/project", params={"user_id": "alice"})
    assert alice_proj.status_code == 200
    assert [m["linked_chapter"] for m in alice_proj.json()["workspace"]["milestones"]] == [
        "Chapter Sync 1",
        "Chapter Sync 2",
    ]

    bob_proj = api_client.get(f"/api/courses/{cid}/project", params={"user_id": "bob"})
    assert bob_proj.status_code == 200
    assert bob_proj.json()["selection_mode"] == "none"
    assert bob_proj.json()["workspace"] is None
