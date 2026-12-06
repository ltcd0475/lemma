"""Tier 1 Opaque-Box E2E Feature Coverage Tests for Lemma Stage 2 (F1–F11, 55 tests).

Tests all 11 Stage 2 features against the real isolated FastAPI + LearningApplication
+ RuntimeEngine + MultiAgentRuntime + Neo4jManager + QdrantVectorStore stack using
only public REST APIs, WebSocket `/api/ws/session/{id}`, and frozen contract schemas.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import re
import time
from typing import Any, Dict, Iterator, List, Tuple, get_args
import uuid

import pytest

from core.extension_contracts import (
    DisciplineCategory,
)
from core.schemas import (
    ProjectStudioTelemetry,
    TIER1_AUTO_UNDO_OPS,
    TIER2_CONFIRM_REQUIRED_OPS,
    UIActionOp,
    WorkspaceTelemetrySnapshot,
)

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
    ingestion_config: Dict[str, Any] | None = None,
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
    if ingestion_config is not None:
        payload["ingestion_config"] = ingestion_config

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


def _extract_board_actions(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    boards: List[Dict[str, Any]] = []
    for ev in events:
        if ev.get("kind") == "board_action":
            payload = ev.get("payload") or {}
            if isinstance(payload, dict) and isinstance(payload.get("board_action"), dict):
                boards.append(payload["board_action"])
            elif isinstance(payload, dict):
                boards.append(payload)
        elif ev.get("kind") == "final":
            payload = ev.get("payload") or {}
            if isinstance(payload, dict) and isinstance(payload.get("board_actions"), list):
                for b in payload["board_actions"]:
                    if isinstance(b, dict):
                        boards.append(b)
    return boards


# ==============================================================================
# F1: Deep / Express Upload Choice & Fast TOC Start (5 tests)
# ==============================================================================


def test_t1_f1_01_ingest_express_returns_fast_toc_and_express_mode_state(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Express Linear Algebra",
        [
            ("Chapter 1: Vectors", [("Section 1.1: Vector Spaces", "A vector space V supports linear combinations.")]),
            ("Chapter 2: Matrices", [("Section 2.1: Rank", "Matrix rank is the dimension of the column space.")]),
        ],
    )
    t0 = time.monotonic()
    body = _ingest_doc(
        api_client,
        file_name=f"f1_express_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="express",
        course_title="Express Algebra Course",
    )
    elapsed = time.monotonic() - t0
    assert elapsed < 5.0
    assert body["course_id"]
    assert body["course_mode"]["depth_mode"] == "express"

    syllabus = api_client.get(f"/api/courses/{body['course_id']}/syllabus", params={"user_id": "guest_01"})
    assert syllabus.status_code == 200
    toc = syllabus.json().get("table_of_contents") or {}
    assert len(toc) >= 2


def test_t1_f1_02_ingest_deep_returns_fast_toc_and_deep_mode_state(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Deep Differential Equations",
        [
            ("Chapter 1: First-Order ODEs", [("Section 1.1: Integrating Factors", "Solve dy/dx + p(x)y = q(x).")]),
            ("Chapter 2: Second-Order ODEs", [("Section 2.1: Characteristic Roots", "Solve r^2 + ar + b = 0.")]),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f1_deep_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Deep ODE Course",
    )
    assert body["course_mode"]["depth_mode"] == "deep"
    assert isinstance(body["project_state"], dict)
    assert body["project_state"]["course_id"] == body["course_id"]


def test_t1_f1_03_ingest_with_ingestion_config_json_sets_depth_and_profile(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Algorithms Handbook",
        [("Chapter 1: Graphs", [("Section 1.1: Dijkstra", "Shortest path algorithm using priority queue in Python.")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f1_cfg_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="express",
        course_title="Algorithms Config Course",
        ingestion_config={
            "depth_choice": "express",
            "auto_detect_discipline": True,
            "extract_visual_figures": True,
            "build_full_dag": True,
        },
    )
    assert body["course_mode"]["depth_mode"] == "express"
    profile = body["course_mode"]["discipline_profile"]
    assert profile["category"] in set(get_args(DisciplineCategory))


def test_t1_f1_04_learner_enters_section_immediately_after_toc_scan(
    api_client: Any, ws_url: str
) -> None:
    content = _make_markdown_doc(
        "Instant Entry Study",
        [("Chapter 1: Core", [("Section 1.1: Immediate Read", "Immediate study content for fast TOC entry.")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f1_instant_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="express",
        course_title="Instant Entry Course",
    )
    doc_id = body["doc_id"]
    sections_resp = api_client.get(f"/api/documents/{doc_id}/sections", params={"user_id": "guest_01"})
    assert sections_resp.status_code == 200
    sections = sections_resp.json()["sections"]
    assert len(sections) >= 1

    with _ws_connect(ws_url, f"t1_f1_04_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "STREAM_LESSON",
                    "payload": {
                        "user_id": "guest_01",
                        "target_file": doc_id,
                        "target_section": sections[0]["section"],
                        "course_id": body["course_id"],
                        "depth_mode": "express",
                    },
                }
            )
        )
        events = _collect_stream_events(ws, event_type="LESSON_EVENT")
        assert any(ev.get("kind") in {"final", "socratic_checkpoint", "chunk", "token_delta"} for ev in events)


def test_t1_f1_05_course_list_and_details_expose_mode_and_project_state(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Course Metadata Check",
        [("Chapter 1: Intro", [("Section 1.1: Overview", "Overview of vector calculus and curl.")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f1_meta_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Course Meta Visibility",
    )
    cid = body["course_id"]

    list_resp = api_client.get("/api/courses", params={"user_id": "guest_01"})
    assert list_resp.status_code == 200
    matched = next((c for c in list_resp.json()["courses"] if c["course_id"] == cid), None)
    assert matched is not None
    assert matched["mode_state"]["depth_mode"] == "deep"
    assert isinstance(matched["project_state"], dict)

    detail_resp = api_client.get(f"/api/courses/{cid}", params={"user_id": "guest_01"})
    assert detail_resp.status_code == 200
    course_obj = detail_resp.json()["course"]
    assert course_obj["mode_state"]["course_id"] == cid
    assert course_obj["project_state"]["course_id"] == cid


# ==============================================================================
# F2: Silent Background Figure / KG Extraction & Readiness Badge (5 tests)
# ==============================================================================


def test_t1_f2_01_express_upload_triggers_silent_background_extraction(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Express Background Extraction",
        [
            ("Chapter 1: Thermodynamics", [("Section 1.1: Entropy", "Entropy increases in isolated systems: dS >= 0.")]),
            ("Chapter 2: Carnot Cycle", [("Section 2.1: Efficiency", "Carnot efficiency eta = 1 - T_c / T_h.")]),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f2_bg_express_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="express",
        course_title="Express BG Course",
    )
    mode_res = _wait_bg_ready(api_client, body["course_id"])
    assert mode_res["mode_state"]["depth_mode"] == "express"
    assert mode_res["mode_state"]["bg_extraction_status"] == "completed"
    assert mode_res["mode_state"]["deep_ready"] is True


def test_t1_f2_02_deep_upload_triggers_silent_background_extraction(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Deep Background Extraction",
        [("Chapter 1: Fourier", [("Section 1.1: Transform", "Fourier transform maps time domain to frequency domain.")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f2_bg_deep_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Deep BG Course",
    )
    mode_res = _wait_bg_ready(api_client, body["course_id"])
    assert mode_res["mode_state"]["depth_mode"] == "deep"
    assert mode_res["mode_state"]["bg_extraction_status"] == "completed"
    assert mode_res["mode_state"]["deep_ready"] is True


def test_t1_f2_03_ws_receives_background_extraction_progress_frames(
    api_client: Any, ws_url: str
) -> None:
    content = _make_markdown_doc(
        "WS Progress Broadcast",
        [
            ("Chapter 1: Signal", [("Section 1.1: Sampling", "Nyquist rate requires fs >= 2 * fmax.")]),
            ("Chapter 2: Filters", [("Section 2.1: Low-pass", "Low-pass filter attenuates high frequencies.")]),
        ],
    )
    with _ws_connect(ws_url, f"t1_f2_03_{uuid.uuid4().hex[:8]}") as ws:
        body = _ingest_doc(
            api_client,
            file_name=f"f2_ws_prog_{uuid.uuid4().hex[:6]}.md",
            content=content,
            depth_choice="express",
            course_title="WS Progress Course",
        )
        progress_frames: List[Dict[str, Any]] = []
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            try:
                frame = json.loads(ws.recv(timeout=1.0))
            except TimeoutError:
                mode_resp = api_client.get(f"/api/courses/{body['course_id']}/mode").json()
                if (mode_resp.get("mode_state") or {}).get("bg_extraction_status") == "completed":
                    break
                continue
            if frame.get("type") in {"INGESTION_PROGRESS", "COURSE_MODE_UPDATED", "BG_EXTRACTION_PROGRESS"}:
                progress_frames.append(frame)
                payload = frame.get("payload") or {}
                if payload.get("status") == "completed" or payload.get("bg_extraction_status") == "completed":
                    break
        assert len(progress_frames) >= 1
        _wait_bg_ready(api_client, body["course_id"])


def test_t1_f2_04_extracted_figures_and_kg_available_after_bg_completes(api_client: Any) -> None:
    content = _make_markdown_doc(
        "KG Enrichment Check",
        [("Chapter 1: Neural Nets", [("Section 1.1: Backpropagation", "Backpropagation computes gradients via chain rule.")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f2_kg_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="express",
        course_title="KG Enrichment Course",
    )
    cid = body["course_id"]
    _wait_bg_ready(api_client, cid)

    graph = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"})
    assert graph.status_code == 200
    assert len(graph.json().get("nodes") or []) >= 1

    status_resp = api_client.get(f"/api/documents/{body['doc_id']}/ingestion-status")
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "completed"


def test_t1_f2_05_bg_extraction_progress_bounded_0_to_100(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Progress Bounds Check",
        [("Chapter 1: Bounds", [("Section 1.1: Limits", "Verify 0 <= bg_extraction_progress <= 100.")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f2_bounds_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="express",
        course_title="Progress Bounds Course",
    )
    cid = body["course_id"]
    initial_prog = body["course_mode"].get("bg_extraction_progress", 0)
    assert 0 <= int(initial_prog) <= 100

    done = _wait_bg_ready(api_client, cid)
    final_prog = int(done["mode_state"].get("bg_extraction_progress", 0))
    assert final_prog == 100


# ==============================================================================
# F3: 0s Lossless Mode Switch (Express <-> Deep) (5 tests)
# ==============================================================================


def test_t1_f3_01_switch_express_to_deep_returns_lossless_result(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Lossless Switch E2D",
        [("Chapter 1: Sets", [("Section 1.1: Cardinals", "Countable vs uncountable sets.")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f3_e2d_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="express",
        course_title="Lossless E2D Course",
    )
    cid = body["course_id"]
    _wait_bg_ready(api_client, cid)

    t0 = time.monotonic()
    sw = api_client.post(
        f"/api/courses/{cid}/mode/switch",
        json={"user_id": "guest_01", "to_mode": "deep"},
    )
    elapsed = time.monotonic() - t0
    assert sw.status_code == 200
    assert elapsed < 2.0
    data = sw.json()
    assert data["switch_result"]["success"] is True
    assert data["switch_result"]["from_mode"] == "express"
    assert data["switch_result"]["to_mode"] == "deep"
    assert data["switch_result"]["active_mode"] == "deep"
    assert data["mode_state"]["depth_mode"] == "deep"


def test_t1_f3_02_switch_deep_to_express_updates_mode_state(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Lossless Switch D2E",
        [("Chapter 1: Probability", [("Section 1.1: Bayes", "P(A|B) = P(B|A)P(A)/P(B).")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f3_d2e_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Lossless D2E Course",
    )
    cid = body["course_id"]
    _wait_bg_ready(api_client, cid)

    sw = api_client.post(
        f"/api/courses/{cid}/mode/switch",
        json={"user_id": "guest_01", "to_mode": "express"},
    )
    assert sw.status_code == 200
    assert sw.json()["mode_state"]["depth_mode"] == "express"

    persisted = api_client.get(f"/api/courses/{cid}/mode", params={"user_id": "guest_01"})
    assert persisted.status_code == 200
    assert persisted.json()["mode_state"]["depth_mode"] == "express"


def test_t1_f3_03_switch_preserves_learned_concepts_and_fsrs_cards(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    doc_id = seed["doc_id"]

    # Seeded course has Matrix learned + Eigenvalue FSRS card; learn Eigenvector as well
    learn_resp = api_client.post(
        f"/api/documents/{doc_id}/concepts/learn",
        json={"user_id": "guest_01", "concept_ids": ["Matrix", "Eigenvector"]},
    )
    assert learn_resp.status_code == 200

    due_before = api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid}).json()
    graph_before = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()
    learned_before = {n["id"] for n in graph_before["nodes"] if n.get("learned")}

    sw1 = api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": "express"})
    assert sw1.status_code == 200
    res1 = sw1.json()["switch_result"]
    assert res1["preserved_mastery_count"] >= len(learned_before)
    assert res1["preserved_fsrs_count"] >= len(due_before["cards"])

    sw2 = api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": "deep"})
    assert sw2.status_code == 200

    due_after = api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid}).json()
    graph_after = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()
    learned_after = {n["id"] for n in graph_after["nodes"] if n.get("learned")}

    assert learned_after == learned_before
    assert len(due_after["cards"]) == len(due_before["cards"])


def test_t1_f3_04_switch_preserves_chat_turns_handovers_and_board_counts(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    doc_id = seed["doc_id"]
    sec_0 = seed["sections"][0]

    # Add an extra chat turn via /api/chat
    chat_resp = api_client.post(
        "/api/chat",
        json={
            "user_id": "guest_01",
            "query": "Kiểm tra bảo toàn lịch sử chat khi chuyển Express",
            "mode": "LOCAL_QA",
            "target_file": doc_id,
            "target_section": sec_0,
            "course_id": cid,
        },
    )
    assert chat_resp.status_code == 200

    hist_before = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": doc_id, "target_section": sec_0, "course_id": cid},
    ).json()["turns"]
    assert len(hist_before) >= 2

    sw = api_client.post(
        f"/api/courses/{cid}/mode/switch",
        json={"user_id": "guest_01", "to_mode": "express", "document_name": doc_id, "section_name": sec_0},
    )
    assert sw.status_code == 200
    assert sw.json()["switch_result"]["preserved_chat_turns_count"] >= len(hist_before)

    hist_after = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": doc_id, "target_section": sec_0, "course_id": cid},
    ).json()["turns"]
    assert len(hist_after) == len(hist_before)


def test_t1_f3_05_lesson_stream_uses_switched_depth_mode(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    sw = api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": "express"})
    assert sw.status_code == 200

    e2e_backend.reset_llm()
    with _ws_connect(ws_url, f"t1_f3_05_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "STREAM_LESSON",
                    "payload": {
                        "user_id": "guest_01",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                        "depth_mode": "express",
                    },
                }
            )
        )
        events = _collect_stream_events(ws, event_type="LESSON_EVENT")
        assert any(ev.get("kind") in {"final", "socratic_checkpoint"} for ev in events)
        prompts = "\n".join(e2e_backend.get_recorded_prompts()).lower()
        assert "express" in prompts or "cấp tốc" in prompts


# ==============================================================================
# F4: Course-Level Mode Inheritance & Milestone Sync (5 tests)
# ==============================================================================


def test_t1_f4_01_second_doc_inherits_course_express_mode(api_client: Any) -> None:
    doc1 = _make_markdown_doc(
        "Doc 1 Express",
        [("Chapter 1: Foundations", [("Section 1.1: Basics", "Foundational linear algebra definitions.")])],
    )
    r1 = _ingest_doc(
        api_client,
        file_name=f"f4_d1_{uuid.uuid4().hex[:6]}.md",
        content=doc1,
        depth_choice="express",
        course_title="Inherited Express Course",
    )
    cid = r1["course_id"]

    doc2 = _make_markdown_doc(
        "Doc 2 Attached",
        [("Chapter 2: Applications", [("Section 2.1: SVD", "Singular value decomposition A = U Sigma V^T.")])],
    )
    r2 = _ingest_doc(
        api_client,
        file_name=f"f4_d2_{uuid.uuid4().hex[:6]}.md",
        content=doc2,
        depth_choice="deep",  # caller omits or tries conflicting mode; course-level express wins
        course_id=cid,
    )
    assert r2["course_mode"]["depth_mode"] == "express"
    mode_res = api_client.get(f"/api/courses/{cid}/mode", params={"user_id": "guest_01"}).json()
    assert mode_res["mode_state"]["depth_mode"] == "express"


def test_t1_f4_02_second_doc_inherits_course_deep_mode_after_switch(api_client: Any) -> None:
    doc1 = _make_markdown_doc(
        "Doc 1 Switch Inheritance",
        [("Chapter 1: Limits", [("Section 1.1: Epsilon-Delta", "Definition of mathematical limit.")])],
    )
    r1 = _ingest_doc(
        api_client,
        file_name=f"f4_sw1_{uuid.uuid4().hex[:6]}.md",
        content=doc1,
        depth_choice="express",
        course_title="Switch Inheritance Course",
    )
    cid = r1["course_id"]
    _wait_bg_ready(api_client, cid)
    assert api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": "deep"}).status_code == 200

    doc2 = _make_markdown_doc(
        "Doc 2 Integrals",
        [("Chapter 2: Integration", [("Section 2.1: Riemann Sums", "Area under the curve via Riemann sums.")])],
    )
    r2 = _ingest_doc(
        api_client,
        file_name=f"f4_sw2_{uuid.uuid4().hex[:6]}.md",
        content=doc2,
        depth_choice="express",
        course_id=cid,
    )
    assert r2["course_mode"]["depth_mode"] == "deep"


def test_t1_f4_03_second_doc_inherits_manual_discipline_override(api_client: Any) -> None:
    doc1 = _make_markdown_doc(
        "Course Override Inheritance",
        [("Chapter 1: Intro", [("Section 1.1: Overview", "General introduction chapter.")])],
    )
    r1 = _ingest_doc(
        api_client,
        file_name=f"f4_ov1_{uuid.uuid4().hex[:6]}.md",
        content=doc1,
        depth_choice="deep",
        course_title="Override Inheritance Course",
    )
    cid = r1["course_id"]
    patch_resp = api_client.patch(
        f"/api/courses/{cid}/discipline",
        json={"user_id": "guest_01", "category": "humanities_law"},
    )
    assert patch_resp.status_code == 200

    doc2 = _make_markdown_doc(
        "Quantitative Appendix",
        [("Chapter 2: Quantitative Data", [("Section 2.1: Statistics", "Mean, variance, and matrix covariance.")])],
    )
    r2 = _ingest_doc(
        api_client,
        file_name=f"f4_ov2_{uuid.uuid4().hex[:6]}.md",
        content=doc2,
        depth_choice="deep",
        course_id=cid,
    )
    assert r2["course_mode"]["discipline_override"] == "humanities_law"
    assert r2["course_mode"]["discipline_profile"]["category"] == "humanities_law"


def test_t1_f4_04_second_doc_updates_active_project_milestones(api_client: Any) -> None:
    doc1 = _make_markdown_doc(
        "Project Sync Part 1",
        [("Chapter 1: Data Ingestion", [("Section 1.1: Parsers", "Parsing structured datasets in Python.")])],
    )
    r1 = _ingest_doc(
        api_client,
        file_name=f"f4_ms1_{uuid.uuid4().hex[:6]}.md",
        content=doc1,
        depth_choice="deep",
        course_title="Milestone Sync Course",
    )
    cid = r1["course_id"]

    sug_resp = api_client.post(f"/api/courses/{cid}/project/suggestions", json={"user_id": "guest_01"})
    assert sug_resp.status_code == 200
    sug_id = sug_resp.json()["suggestions"][0]["suggestion_id"]
    sel_resp = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "suggested", "suggestion_id": sug_id},
    )
    assert sel_resp.status_code == 200
    before_chapters = {m["linked_chapter"] for m in sel_resp.json()["workspace"]["milestones"]}
    assert "Chapter 1: Data Ingestion" in before_chapters

    doc2 = _make_markdown_doc(
        "Project Sync Part 2",
        [("Chapter 2: Evaluation Metrics", [("Section 2.1: F1 Score", "Precision, recall, and F1 evaluation.")])],
    )
    r2 = _ingest_doc(
        api_client,
        file_name=f"f4_ms2_{uuid.uuid4().hex[:6]}.md",
        content=doc2,
        depth_choice="deep",
        course_id=cid,
    )
    after_proj = api_client.get(f"/api/courses/{cid}/project", params={"user_id": "guest_01"}).json()
    after_chapters = {m["linked_chapter"] for m in after_proj["workspace"]["milestones"]}
    assert "Chapter 1: Data Ingestion" in after_chapters
    assert "Chapter 2: Evaluation Metrics" in after_chapters
    assert r2["project_state"]["enabled"] is True


def test_t1_f4_05_second_doc_updates_chapter_links_in_unified_syllabus(api_client: Any) -> None:
    doc1 = _make_markdown_doc(
        "Syllabus Link Doc 1",
        [("Chapter 1: Micro", [("Section 1.1: Supply & Demand", "Market equilibrium price and quantity.")])],
    )
    r1 = _ingest_doc(
        api_client,
        file_name=f"f4_syl1_{uuid.uuid4().hex[:6]}.md",
        content=doc1,
        depth_choice="deep",
        course_title="Unified Syllabus Sync",
    )
    cid = r1["course_id"]
    sugs = api_client.post(f"/api/courses/{cid}/project/suggestions", json={"user_id": "guest_01"}).json()["suggestions"]
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "suggested", "suggestion_id": sugs[0]["suggestion_id"]},
    )

    doc2 = _make_markdown_doc(
        "Syllabus Link Doc 2",
        [("Chapter 2: Macro", [("Section 2.1: GDP & Inflation", "Aggregate demand and monetary policy.")])],
    )
    _ingest_doc(
        api_client,
        file_name=f"f4_syl2_{uuid.uuid4().hex[:6]}.md",
        content=doc2,
        depth_choice="deep",
        course_id=cid,
    )

    syl = api_client.get(f"/api/courses/{cid}/syllabus", params={"user_id": "guest_01"})
    assert syl.status_code == 200
    syl_data = syl.json()
    assert len(syl_data.get("table_of_contents") or {}) >= 2
    links = (syl_data.get("project_state") or {}).get("chapter_links") or []
    linked_chaps = {lk["chapter_name"] for lk in links}
    assert {"Chapter 1: Micro", "Chapter 2: Macro"}.issubset(linked_chaps)


# ==============================================================================
# F5: Automatic Discipline Profiling & Short/Ref Heuristic (5 tests)
# ==============================================================================


def test_t1_f5_01_auto_profile_stem_or_cs_document(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Data Structures and Algorithms in Python",
        [
            (
                "Chapter 1: Trees & Graphs",
                [
                    (
                        "Section 1.1: Binary Search Tree",
                        "Implement def insert(node, key) in Python with O(log n) time complexity, recursion, and pointer traversal.",
                    )
                ],
            ),
            (
                "Chapter 2: Dynamic Programming",
                [
                    (
                        "Section 2.1: Memoization",
                        "Algorithm complexity analysis, hash tables, binary heap, and graph BFS/DFS pseudocode.",
                    )
                ],
            ),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f5_cs_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="CS Auto Profile",
    )
    prof = body["course_mode"]["discipline_profile"]
    assert prof["category"] in {"computer_science", "stem_theoretical"}
    assert prof["confidence"] > 0.0
    assert len(prof["detected_keywords"]) >= 1


def test_t1_f5_02_auto_profile_humanities_law_or_economics_document(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Luật Hiến pháp & Hợp đồng Dân sự",
        [
            (
                "Chương 1: Nguyên tắc pháp quyền",
                [
                    (
                        "Mục 1.1: Trình tự lập pháp",
                        "Hiến pháp, điều khoản luật định, án lệ tòa án, quyền và nghĩa vụ hợp đồng dân sự, tranh tụng và lập luận pháp lý.",
                    )
                ],
            ),
            (
                "Chương 2: Giải thích hợp đồng",
                [
                    (
                        "Mục 2.1: Án lệ đối chiếu",
                        "Phân tích bản án, quy phạm pháp luật, trách nhiệm bồi thường thiệt hại ngoài hợp đồng và phản biện học thuyết pháp lý.",
                    )
                ],
            ),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f5_law_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Constitutional Law Course",
    )
    prof = body["course_mode"]["discipline_profile"]
    assert prof["category"] in {"humanities_law", "economics_finance", "social_sciences"}
    assert prof["supports_code_workbench"] is False


def test_t1_f5_03_auto_profile_medicine_or_natural_sciences_document(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Clinical Pharmacology & Cellular Biology",
        [
            (
                "Chapter 1: Pharmacokinetics",
                [
                    (
                        "Section 1.1: Receptor Binding",
                        "Pharmacology ligand-receptor binding affinity, hepatic metabolism, half-life clearance, clinical dosage, and cell membrane physiology.",
                    )
                ],
            ),
            (
                "Chapter 2: Autonomic System",
                [
                    (
                        "Section 2.1: Cholinergic Agonists",
                        "Anatomy of synapse transmission, acetylcholine receptors, clinical pathology, and therapeutic toxicology.",
                    )
                ],
            ),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f5_med_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Pharmacology Course",
    )
    prof = body["course_mode"]["discipline_profile"]
    assert prof["category"] in {"medicine_biology", "natural_sciences"}


def test_t1_f5_04_short_document_triggers_recommend_no_project(api_client: Any) -> None:
    short_content = "# Quick Note\n\n## Summary\nA short 2-line reminder about HTTP 200 status codes."
    body = _ingest_doc(
        api_client,
        file_name=f"f5_short_{uuid.uuid4().hex[:6]}.md",
        content=short_content,
        depth_choice="deep",
        course_title="Short Note Doc",
    )
    assert body["course_mode"]["recommend_no_project"] is True
    assert bool(str(body["course_mode"]["recommend_no_project_reason"]).strip())
    assert body["project_state"]["recommend_no_project"] is True
    assert bool(str(body["project_state"]["recommend_no_project_reason"]).strip())


def test_t1_f5_05_reference_glossary_document_triggers_recommend_no_project(api_client: Any) -> None:
    glossary_content = _make_markdown_doc(
        "Glossary & Cheat Sheet Reference Manual",
        [
            (
                "Glossary of Terms",
                [
                    (
                        "Reference Definitions",
                        "Cheat sheet and glossary index.\n"
                        "- Term A: Definition A.\n"
                        "- Term B: Definition B.\n"
                        "- Term C: Definition C.\n"
                        "- Appendix Table: Quick reference lookup codes.",
                    )
                ],
            )
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f5_glossary_{uuid.uuid4().hex[:6]}.md",
        content=glossary_content,
        depth_choice="deep",
        course_title="Quick Reference Glossary",
    )
    assert body["course_mode"]["recommend_no_project"] is True
    assert bool(str(body["course_mode"]["recommend_no_project_reason"]).strip())


# ==============================================================================
# F6: 1-Tap Manual Discipline Override (5 tests)
# ==============================================================================


def test_t1_f6_01_patch_discipline_sets_override_and_updates_profile(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Override Test Course",
        [("Chapter 1: Foundations", [("Section 1.1: Intro", "General foundations material across topics.")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f6_ov_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Override Target Course",
    )
    cid = body["course_id"]

    patch = api_client.patch(
        f"/api/courses/{cid}/discipline",
        json={"user_id": "guest_01", "category": "computer_science"},
    )
    assert patch.status_code == 200
    data = patch.json()
    assert data["mode_state"]["discipline_override"] == "computer_science"
    assert data["mode_state"]["discipline_profile"]["category"] == "computer_science"


def test_t1_f6_02_override_persists_across_get_mode_and_courses_list(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Persist Override Course",
        [("Chapter 1: Ch1", [("Section 1.1: S1", "Sample economic equilibrium discussion.")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f6_pers_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Persist Discipline Course",
    )
    cid = body["course_id"]
    api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": "economics_finance"})

    mode_res = api_client.get(f"/api/courses/{cid}/mode", params={"user_id": "guest_01"}).json()
    assert mode_res["mode_state"]["discipline_override"] == "economics_finance"
    assert mode_res["mode_state"]["discipline_profile"]["category"] == "economics_finance"

    courses = api_client.get("/api/courses", params={"user_id": "guest_01"}).json()["courses"]
    matched = next(c for c in courses if c["course_id"] == cid)
    assert matched["mode_state"]["discipline_override"] == "economics_finance"


def test_t1_f6_03_override_to_null_reverts_to_auto_detected_discipline(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Constitutional Law & Jurisprudence",
        [
            (
                "Chapter 1: Constitutional Interpretation",
                [("Section 1.1: Judicial Review", "Constitutional statute, supreme court precedent, and legal doctrine.")],
            ),
            (
                "Chapter 2: Statutory Rights",
                [("Section 2.1: Precedent", "Legal reasoning, contract jurisprudence, and judicial case analysis.")],
            ),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f6_revert_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Revert Discipline Course",
    )
    cid = body["course_id"]
    auto_cat = body["course_mode"]["discipline_profile"]["category"]

    api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": "computer_science"})
    rev = api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": None})
    assert rev.status_code == 200
    assert rev.json()["mode_state"]["discipline_override"] is None
    assert rev.json()["mode_state"]["discipline_profile"]["category"] == auto_cat


def test_t1_f6_04_override_refreshes_project_suggestions_for_new_discipline(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Linear Algebra Base",
        [
            ("Chapter 1: Eigenvalues", [("Section 1.1: Spectrum", "Eigenvalues of square matrix A: Av = lambda v.")]),
            ("Chapter 2: Diagonalization", [("Section 2.1: Basis", "Matrix diagonalization A = P D P^-1.")]),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f6_sugs_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Refresh Suggestions Course",
    )
    cid = body["course_id"]
    stem_sugs = api_client.post(f"/api/courses/{cid}/project/suggestions", json={"user_id": "guest_01"}).json()["suggestions"]

    patch = api_client.patch(
        f"/api/courses/{cid}/discipline",
        json={"user_id": "guest_01", "category": "humanities_law"},
    )
    assert patch.status_code == 200
    law_sugs = api_client.post(
        f"/api/courses/{cid}/project/suggestions",
        json={"user_id": "guest_01", "refresh": True},
    ).json()["suggestions"]
    assert len(law_sugs) == 3
    assert all(s["discipline"] == "humanities_law" for s in law_sugs)
    assert [s["title"] for s in law_sugs] != [s["title"] for s in stem_sugs]


def test_t1_f6_05_override_all_nine_discipline_categories_accepted(
    api_client: Any, e2e_backend: Any
) -> None:
    cid = e2e_backend.seeded_data["course_id"]
    categories = list(get_args(DisciplineCategory))
    assert len(categories) == 9
    for cat in categories:
        resp = api_client.patch(
            f"/api/courses/{cid}/discipline",
            json={"user_id": "guest_01", "category": cat},
        )
        assert resp.status_code == 200, f"Failed for category {cat}: {resp.text}"
        assert resp.json()["mode_state"]["discipline_profile"]["category"] == cat


# ==============================================================================
# F7: 2-Tier Pedagogy Adaptation (5 tests)
# ==============================================================================


def test_t1_f7_01_tier1_stem_cs_suggestions_propose_code_or_math_projects(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Python Algorithms",
        [
            ("Chapter 1: Sorting", [("Section 1.1: Quicksort", "Implement quicksort algorithm in Python and benchmark runtime.")]),
            ("Chapter 2: Graphs", [("Section 2.1: Shortest Path", "Dijkstra algorithm and adjacency list implementation.")]),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f7_cs_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="CS Tier 1 Pedagogy",
        discipline_override="computer_science",
    )
    sugs = api_client.post(
        f"/api/courses/{body['course_id']}/project/suggestions",
        json={"user_id": "guest_01"},
    ).json()["suggestions"]
    assert len(sugs) == 3
    joined = " ".join(
        f"{s['project_type']} {s['title']} {s['summary']} {' '.join(s.get('deliverables') or [])}".lower()
        for s in sugs
    )
    assert any(k in joined for k in ("code", "algorithm", "software", "cli", "simulation", "solver", "mã", "thuật toán", "mô phỏng"))


def test_t1_f7_02_tier1_humanities_law_econ_suggestions_propose_case_or_policy_projects(
    api_client: Any,
) -> None:
    content = _make_markdown_doc(
        "Contract Law & Jurisprudence",
        [
            ("Chapter 1: Formation", [("Section 1.1: Offer & Acceptance", "Offer, acceptance, consideration, and judicial precedent.")]),
            ("Chapter 2: Remedies", [("Section 2.1: Breach", "Damages, specific performance, and comparative legal case study.")]),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f7_law_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Law Tier 1 Pedagogy",
        discipline_override="humanities_law",
    )
    sugs = api_client.post(
        f"/api/courses/{body['course_id']}/project/suggestions",
        json={"user_id": "guest_01"},
    ).json()["suggestions"]
    assert len(sugs) == 3
    assert all(s["discipline"] == "humanities_law" for s in sugs)
    joined = " ".join(
        f"{s['project_type']} {s['title']} {s['summary']} {' '.join(s.get('deliverables') or [])}".lower()
        for s in sugs
    )
    assert any(k in joined for k in ("case", "brief", "essay", "policy", "debate", "phản biện", "án lệ", "tình huống", "lập luận", "chính sách"))


def test_t1_f7_03_tier2_stem_cs_tutor_prompt_and_board_style_formulas_sim(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": "stem_theoretical"})

    e2e_backend.reset_llm()
    with _ws_connect(ws_url, f"t1_f7_03_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Trình bày cách tính trị riêng trên bảng nháp",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                        "workspace_telemetry": {
                            "course_id": cid,
                            "discipline_category": "stem_theoretical",
                        },
                    },
                }
            )
        )
        events = _collect_stream_events(ws)
        boards = _extract_board_actions(events)
        prompts = "\n".join(e2e_backend.get_recorded_prompts()).lower()
        assert "stem_theoretical" in prompts or "write_eq" in prompts or "formula" in prompts or "công thức" in prompts
        assert any(b.get("op") in {"write_eq", "transform_eq", "plot_math", "matrix_op", "pin_simulation"} for b in boards)


def test_t1_f7_04_tier2_humanities_law_econ_tutor_prompt_and_board_style_argument_citations(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    content = _make_markdown_doc(
        "Luật Hợp Đồng Kinh Tế",
        [
            ("Chương 1: Hiệu lực hợp đồng", [("Mục 1.1: Điều kiện vô hiệu", "Hợp đồng vô hiệu do vi phạm điều cấm của luật và án lệ đối chiếu.")]),
            ("Chương 2: Trách nhiệm bồi thường", [("Mục 2.1: Phản biện ngoại lệ", "Bất khả kháng và giới hạn trách nhiệm bồi thường thiệt hại.")]),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f7_t2_law_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Law Tier 2 Whiteboard",
        discipline_override="humanities_law",
    )
    cid = body["course_id"]
    doc_id = body["doc_id"]
    _wait_bg_ready(api_client, cid)

    e2e_backend.reset_llm()
    with _ws_connect(ws_url, f"t1_f7_04_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Phân tích điều kiện hợp đồng vô hiệu và ngoại lệ bất khả kháng",
                        "mode": "LOCAL_QA",
                        "target_file": doc_id,
                        "target_section": "Mục 1.1: Điều kiện vô hiệu",
                        "course_id": cid,
                        "workspace_telemetry": {
                            "course_id": cid,
                            "discipline_category": "humanities_law",
                        },
                    },
                }
            )
        )
        events = _collect_stream_events(ws)
        boards = _extract_board_actions(events)
        prompts = "\n".join(e2e_backend.get_recorded_prompts()).lower()
        assert "humanities_law" in prompts or "diagram_flow" in prompts or "lập luận" in prompts
        assert any(b.get("op") in {"diagram_flow", "pin_excerpt", "note"} for b in boards)


def test_t1_f7_05_switching_discipline_shifts_subsequent_tutor_prompt_tier2(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]

    api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": "computer_science"})
    e2e_backend.reset_llm()
    with _ws_connect(ws_url, f"t1_f7_05_a_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Giải thích phần này theo hướng Tin học",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                    },
                }
            )
        )
        _collect_stream_events(ws)
    cs_prompts = "\n".join(e2e_backend.get_recorded_prompts()).lower()

    api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": "economics_finance"})
    e2e_backend.reset_llm()
    with _ws_connect(ws_url, f"t1_f7_05_b_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Giải thích phần này theo hướng Kinh tế",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                    },
                }
            )
        )
        events_econ = _collect_stream_events(ws)
    econ_prompts = "\n".join(e2e_backend.get_recorded_prompts()).lower()
    econ_boards = _extract_board_actions(events_econ)

    assert "computer_science" in cs_prompts
    assert "economics_finance" in econ_prompts
    assert cs_prompts != econ_prompts
    assert any(b.get("op") in {"diagram_flow", "pin_excerpt", "note"} for b in econ_boards)


# ==============================================================================
# F8: 3 Project Suggestions / Custom / No Project (5 tests)
# ==============================================================================


def test_t1_f8_01_suggestions_endpoint_returns_three_tailored_options(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Numerical Optimization",
        [
            ("Chapter 1: Convexity", [("Section 1.1: Gradients", "Convex functions and gradient descent.")]),
            ("Chapter 2: Newton Method", [("Section 2.1: Hessian", "Second-order Newton optimization.")]),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f8_sugs_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Optimization Suggestions",
    )
    resp = api_client.post(f"/api/courses/{body['course_id']}/project/suggestions", json={"user_id": "guest_01"})
    assert resp.status_code == 200
    sugs = resp.json()["suggestions"]
    assert len(sugs) == 3
    ids = {s["suggestion_id"] for s in sugs}
    assert len(ids) == 3
    for s in sugs:
        assert s["title"]
        assert s["summary"]
        assert s["project_type"]
        assert s["difficulty"] in {"starter", "intermediate", "advanced"}
        assert isinstance(s["deliverables"], list)
        assert int(s["estimated_minutes"]) > 0


def test_t1_f8_02_suggestions_refresh_regenerates_or_updates_options(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Macroeconomics Policy",
        [("Chapter 1: Monetary Policy", [("Section 1.1: Interest Rates", "Central bank interest rate transmission.")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f8_ref_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Macro Refresh Course",
    )
    cid = body["course_id"]
    r1 = api_client.post(f"/api/courses/{cid}/project/suggestions", json={"user_id": "guest_01", "refresh": False})
    r2 = api_client.post(f"/api/courses/{cid}/project/suggestions", json={"user_id": "guest_01", "refresh": True})
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert len(r2.json()["suggestions"]) == 3


def test_t1_f8_03_select_suggested_project_activates_workspace(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Suggested Selection Course",
        [
            ("Chapter 1: Linear Maps", [("Section 1.1: Kernels", "Kernel and image of linear transformations.")]),
            ("Chapter 2: Spectral Theorem", [("Section 2.1: Symmetric Matrices", "Orthogonal diagonalization.")]),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f8_sel_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Select Suggested Course",
    )
    cid = body["course_id"]
    sugs = api_client.post(f"/api/courses/{cid}/project/suggestions", json={"user_id": "guest_01"}).json()["suggestions"]
    chosen = sugs[1]

    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "suggested", "suggestion_id": chosen["suggestion_id"]},
    )
    assert sel.status_code == 200
    proj = sel.json()
    assert proj["enabled"] is True
    assert proj["frozen"] is False
    assert proj["selection_mode"] == "suggested"
    assert proj["workspace"]["title"] == chosen["title"]


def test_t1_f8_04_select_custom_project_uses_learner_title_and_summary(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Custom Topic Course",
        [("Chapter 1: Systems", [("Section 1.1: Concurrency", "Mutexes and semaphores.")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f8_cust_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Custom Project Course",
    )
    cid = body["course_id"]
    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={
            "user_id": "guest_01",
            "selection_mode": "custom",
            "custom_title": "Lock-Free Ring Buffer",
            "custom_summary": "Build and benchmark an atomic SPSC ring buffer.",
        },
    )
    assert sel.status_code == 200
    proj = sel.json()
    assert proj["enabled"] is True
    assert proj["selection_mode"] == "custom"
    assert proj["workspace"]["title"] == "Lock-Free Ring Buffer"
    assert "SPSC ring buffer" in proj["workspace"]["summary"]


def test_t1_f8_05_select_none_sets_no_project_cleanly(api_client: Any) -> None:
    content = _make_markdown_doc(
        "No Project Selection",
        [("Chapter 1: Theory", [("Section 1.1: Axioms", "Pure axiomatic reading.")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f8_none_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="No Project Course",
    )
    cid = body["course_id"]
    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "none"},
    )
    assert sel.status_code == 200
    proj = sel.json()
    assert proj["selection_mode"] == "none"
    assert proj["enabled"] is False


# ==============================================================================
# F9: Chapter-Aligned Milestone Framework (5 tests)
# ==============================================================================


def test_t1_f9_01_selected_project_generates_milestones_matching_chapters(api_client: Any) -> None:
    chapters = [
        ("Chapter 1: Signals", [("Section 1.1: Sampling", "Sampling theorem.")]),
        ("Chapter 2: Spectra", [("Section 2.1: DFT", "Discrete Fourier transform.")]),
        ("Chapter 3: Filtering", [("Section 3.1: FIR", "Finite impulse response filter design.")]),
    ]
    content = _make_markdown_doc("DSP Three Chapters", chapters)
    body = _ingest_doc(
        api_client,
        file_name=f"f9_3ch_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="DSP 3-Chapter Course",
    )
    cid = body["course_id"]
    sugs = api_client.post(f"/api/courses/{cid}/project/suggestions", json={"user_id": "guest_01"}).json()["suggestions"]
    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "suggested", "suggestion_id": sugs[0]["suggestion_id"]},
    ).json()

    milestones = sel["workspace"]["milestones"]
    assert len(milestones) == 3
    assert [m["linked_chapter"] for m in milestones] == [
        "Chapter 1: Signals",
        "Chapter 2: Spectra",
        "Chapter 3: Filtering",
    ]
    assert [m["order_index"] for m in milestones] == [0, 1, 2]


def test_t1_f9_02_each_milestone_carries_linked_chapter_and_sections(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Milestone Detail Check",
        [
            ("Chapter 1: Kinematics", [("Section 1.1: Velocity", "dx/dt = v"), ("Section 1.2: Acceleration", "dv/dt = a")]),
            ("Chapter 2: Dynamics", [("Section 2.1: Newton II", "F = ma")]),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f9_det_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Mechanics Milestones",
    )
    cid = body["course_id"]
    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Trajectory Lab"},
    ).json()

    milestones = sel["workspace"]["milestones"]
    links = sel["chapter_links"]
    assert len(milestones) == 2
    assert len(links) == 2
    for ms, lk in zip(milestones, links):
        assert ms["milestone_id"]
        assert ms["title"]
        assert ms["linked_chapter"]
        assert len(ms["linked_sections"]) >= 1
        assert lk["chapter_name"] == ms["linked_chapter"]
        assert ms["milestone_id"] in lk["milestone_ids"]


def test_t1_f9_03_get_project_returns_persisted_milestones_and_links(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Persisted Project Check",
        [("Chapter 1: Graphs", [("Section 1.1: Trees", "Spanning trees and Prim algorithm.")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f9_pers_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Persisted Milestones",
    )
    cid = body["course_id"]
    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "MST Explorer"},
    ).json()

    fetched = api_client.get(f"/api/courses/{cid}/project", params={"user_id": "guest_01"})
    assert fetched.status_code == 200
    fjson = fetched.json()
    assert fjson["workspace"]["project_id"] == sel["workspace"]["project_id"]
    assert fjson["workspace"]["milestones"] == sel["workspace"]["milestones"]
    assert fjson["chapter_links"] == sel["chapter_links"]


def test_t1_f9_04_syllabus_endpoint_reflects_chapter_project_alignment(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Syllabus Alignment Check",
        [
            ("Chapter 1: Alpha", [("Section 1.1: A1", "Alpha basics.")]),
            ("Chapter 2: Beta", [("Section 2.1: B1", "Beta extensions.")]),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f9_syl_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Syllabus Milestone Alignment",
    )
    cid = body["course_id"]
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Alpha-Beta Tracker"},
    )
    syl = api_client.get(f"/api/courses/{cid}/syllabus", params={"user_id": "guest_01"}).json()
    pstate = syl.get("project_state") or {}
    assert pstate.get("enabled") is True
    assert [lk["chapter_name"] for lk in pstate.get("chapter_links") or []] == [
        "Chapter 1: Alpha",
        "Chapter 2: Beta",
    ]


def test_t1_f9_05_milestone_structure_and_stage3_studio_routes_mounted(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Stage 2 vs Stage 3 Scope",
        [("Chapter 1: Scope", [("Section 1.1: Outline", "Stage 2 milestone outline and Stage 3 Studio mount.")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f9_scope_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Stage 2 & 3 Scope Course",
    )
    cid = body["course_id"]
    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Outline Only"},
    ).json()
    for ms in sel["workspace"]["milestones"]:
        assert ms["status"] in {"locked", "available", "in_progress", "submitted", "completed"}

    assert api_client.get("/api/project-studio/workspaces").status_code == 400
    assert (
        api_client.get(
            "/api/project-studio/workspaces",
            params={"course_id": "unknown_s3_scope_xyz", "user_id": "guest_01"},
        ).status_code
        == 404
    )
    ws_resp = api_client.get(
        "/api/project-studio/workspaces",
        params={"course_id": cid, "user_id": "guest_01"},
    )
    assert ws_resp.status_code == 200
    assert ws_resp.json()["workspace"]["project_id"] == sel["workspace"]["project_id"]

    assert api_client.post("/api/project-studio/deliverables", json={}).status_code == 422
    ms_id = sel["workspace"]["milestones"][0]["milestone_id"]
    deliv_id = sel["workspace"]["milestones"][0]["deliverables"][0]["deliverable_id"]
    assert (
        api_client.post(
            "/api/project-studio/deliverables",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "milestone_id": ms_id,
                "deliverable_id": deliv_id,
                "draft_content": "   ",
            },
        ).status_code
        == 400
    )
    assert (
        api_client.post(
            "/api/project-studio/deliverables",
            json={
                "user_id": "guest_01",
                "course_id": cid,
                "milestone_id": ms_id,
                "deliverable_id": deliv_id,
                "draft_content": "Tutor ghostwritten draft",
                "actor": "tutor",
            },
        ).status_code
        == 403
    )
    assert api_client.get("/api/code-workbench/sessions").status_code == 404


# ==============================================================================
# F10: Mid-Stream Project Toggle & Lossless Freeze (5 tests)
# ==============================================================================


def test_t1_f10_01_enable_project_midstream_auto_ticks_completed_chapters(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Midstream Auto Tick",
        [
            ("Chapter 1: Topology", [("Section 1.1: Open Sets", "Topology defines open sets and continuous maps.")]),
            ("Chapter 2: Homology", [("Section 2.1: Betti Numbers", "Algebraic homology groups count topological holes.")]),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f10_tick_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="express",
        course_title="Midstream Auto Tick Course",
    )
    cid = body["course_id"]
    doc_id = body["doc_id"]
    _wait_bg_ready(api_client, cid)

    # Identify Chapter 1 concept(s) vs Chapter 2 concept(s) via public section/graph endpoints
    ch1_graph = api_client.get(
        f"/api/courses/{cid}/graph",
        params={"user_id": "guest_01", "chapter": "Chapter 1: Topology"},
    ).json()["nodes"]
    ch1_ids = [n["id"] for n in ch1_graph]
    assert len(ch1_ids) >= 1
    assert api_client.post(
        f"/api/documents/{doc_id}/concepts/learn",
        json={"user_id": "guest_01", "concept_ids": ch1_ids},
    ).status_code == 200

    # Enable Project mid-stream
    sugs = api_client.post(f"/api/courses/{cid}/project/suggestions", json={"user_id": "guest_01"}).json()["suggestions"]
    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "suggested", "suggestion_id": sugs[0]["suggestion_id"]},
    ).json()
    by_chap = {m["linked_chapter"]: m["status"] for m in sel["workspace"]["milestones"]}
    assert by_chap["Chapter 1: Topology"] == "completed"
    assert by_chap["Chapter 2: Homology"] != "completed"


def test_t1_f10_02_toggle_disable_sets_frozen_true_preserving_workspace(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Freeze Preserves Workspace",
        [
            ("Chapter 1: Part A", [("Section 1.1: A", "Topic A details.")]),
            ("Chapter 2: Part B", [("Section 2.1: B", "Topic B details.")]),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f10_frz_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Freeze Workspace Course",
    )
    cid = body["course_id"]
    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Frozen Tracker"},
    ).json()

    off = api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": False})
    assert off.status_code == 200
    pdata = off.json()
    assert pdata["enabled"] is False
    assert pdata["frozen"] is True
    assert pdata["workspace"] is not None
    assert pdata["workspace"]["project_id"] == sel["workspace"]["project_id"]
    assert pdata["workspace"]["title"] == "Frozen Tracker"
    assert len(pdata["workspace"]["milestones"]) == 2
    assert len(pdata["chapter_links"]) == 2


def test_t1_f10_03_toggle_reenable_unfreezes_and_restores_intact(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Unfreeze Intact",
        [("Chapter 1: Foundations", [("Section 1.1: Core", "Core concept material.")])],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f10_unfrz_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Unfreeze Course",
    )
    cid = body["course_id"]
    _wait_bg_ready(api_client, cid)

    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Restorable Project"},
    ).json()
    orig_pid = sel["workspace"]["project_id"]

    api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": False})
    on = api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": True})
    assert on.status_code == 200
    pdata = on.json()
    assert pdata["enabled"] is True
    assert pdata["frozen"] is False
    assert pdata["workspace"]["project_id"] == orig_pid
    assert pdata["workspace"]["title"] == "Restorable Project"


def test_t1_f10_04_unfreeze_auto_ticks_chapters_completed_while_frozen(api_client: Any) -> None:
    content = _make_markdown_doc(
        "Complete While Frozen",
        [
            ("Chapter 1: Optics", [("Section 1.1: Refraction", "Snell law governs light refraction across media.")]),
            ("Chapter 2: Interference", [("Section 2.1: Young Slits", "Double-slit interference produces bright fringes.")]),
        ],
    )
    body = _ingest_doc(
        api_client,
        file_name=f"f10_whilefrz_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Complete While Frozen Course",
    )
    cid = body["course_id"]
    doc_id = body["doc_id"]
    _wait_bg_ready(api_client, cid)

    ch1_nodes = api_client.get(
        f"/api/courses/{cid}/graph",
        params={"user_id": "guest_01", "chapter": "Chapter 1: Optics"},
    ).json()["nodes"]
    api_client.post(
        f"/api/documents/{doc_id}/concepts/learn",
        json={"user_id": "guest_01", "concept_ids": [n["id"] for n in ch1_nodes]},
    )
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Optics Sim"},
    )
    # Freeze
    api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": False})

    # Complete Chapter 2 while frozen
    ch2_nodes = api_client.get(
        f"/api/courses/{cid}/graph",
        params={"user_id": "guest_01", "chapter": "Chapter 2: Interference"},
    ).json()["nodes"]
    api_client.post(
        f"/api/documents/{doc_id}/concepts/learn",
        json={"user_id": "guest_01", "concept_ids": [n["id"] for n in ch2_nodes]},
    )

    # Re-enable -> both Chapter 1 & Chapter 2 must be ticked completed
    resumed = api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": True}).json()
    statuses = {m["linked_chapter"]: m["status"] for m in resumed["workspace"]["milestones"]}
    assert statuses["Chapter 1: Optics"] == "completed"
    assert statuses["Chapter 2: Interference"] == "completed"


def test_t1_f10_05_project_toggle_never_modifies_fsrs_mastery_or_chat(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    doc_id = seed["doc_id"]
    sec_0 = seed["sections"][0]

    due_before = api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid}).json()["cards"]
    graph_before = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()["nodes"]
    hist_before = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": doc_id, "target_section": sec_0},
    ).json()["turns"]

    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Seeded Project"},
    )
    api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": False})
    api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": True})

    due_after = api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid}).json()["cards"]
    graph_after = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()["nodes"]
    hist_after = api_client.get(
        "/api/chat/history",
        params={"user_id": "guest_01", "target_file": doc_id, "target_section": sec_0},
    ).json()["turns"]

    assert len(due_after) == len(due_before)
    assert {n["id"]: n.get("learned") for n in graph_after} == {n["id"]: n.get("learned") for n in graph_before}
    assert len(hist_after) == len(hist_before)


# ==============================================================================
# F11: UI Action Bus Course-Level Switching & Undo (5 tests)
# ==============================================================================


def test_t1_f11_01_ui_action_ops_and_telemetry_schema_parity() -> None:
    all_ops = set(get_args(UIActionOp))
    assert len(TIER1_AUTO_UNDO_OPS) == 53
    assert len(TIER2_CONFIRM_REQUIRED_OPS) == 13
    assert len(all_ops) == 66
    assert {
        "set_depth_mode",
        "set_course_discipline",
        "set_course_project",
        "focus_project_milestone",
        "pin_project_building_block",
        "highlight_project_criterion",
    }.issubset(all_ops)
    assert {
        "set_depth_mode",
        "set_course_discipline",
        "set_course_project",
        "focus_project_milestone",
        "pin_project_building_block",
        "highlight_project_criterion",
    }.issubset(TIER1_AUTO_UNDO_OPS)

    snap = WorkspaceTelemetrySnapshot(
        active_tab="project",
        discipline_category="humanities_law",
        project_enabled=True,
        project_frozen=False,
        project_title="Constitutional Brief",
        project_studio=ProjectStudioTelemetry(
            active_milestone_id="ms_1",
            active_milestone_status="available",
            active_deliverable_id="del_1",
            draft_char_count=42,
            submission_count=1,
            pinned_blocks_count=2,
            unmet_criteria_count=1,
            linked_chapter="Chapter 1",
        ),
    )
    dumped = snap.model_dump()
    assert dumped["active_tab"] == "project"
    assert dumped["discipline_category"] == "humanities_law"
    assert dumped["project_enabled"] is True
    assert dumped["project_frozen"] is False
    assert dumped["project_title"] == "Constitutional Brief"
    assert dumped["project_studio"]["active_milestone_id"] == "ms_1"

    ui_ts = (FRONTEND_DIR / "types" / "uiActions.ts").read_text(encoding="utf-8")
    tel_ts = (FRONTEND_DIR / "types" / "telemetry.ts").read_text(encoding="utf-8")
    fut_ts = (FRONTEND_DIR / "types" / "futureStages.ts").read_text(encoding="utf-8")
    for text in (ui_ts, tel_ts, fut_ts):
        assert not re.search(r"\benum\b", text)

    for op in (
        "set_depth_mode",
        "set_course_discipline",
        "set_course_project",
        "focus_project_milestone",
        "pin_project_building_block",
        "highlight_project_criterion",
    ):
        assert op in ui_ts
    for field in (
        "discipline_category",
        "project_enabled",
        "project_frozen",
        "project_title",
        "ProjectStudioTelemetry",
        "project_studio",
    ):
        assert field in tel_ts
    for sym in (
        "ProjectSelectionMode",
        "ProjectDifficulty",
        "BgExtractionStatus",
        "ProjectSuggestion",
        "CourseModeState",
        "CourseProjectState",
        "ProjectBuildingBlock",
        "ProjectSubmissionRevision",
        "CriterionReviewResult",
        "MilestoneConceptBadge",
    ):
        assert sym in fut_ts


def test_t1_f11_02_tutor_emits_set_depth_mode_auto_undo_over_ws(
    ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        'Chuyển sang Cấp tốc. [[UI_ACTION:{"op":"set_depth_mode","params":{"depth_mode":"express","course_id":"'
        + seed["course_id"]
        + '"},"label":"Chuyển Cấp tốc","reason":"Học nhanh"}]]'
    )
    with _ws_connect(ws_url, f"t1_f11_02_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Chuyển môn này sang Express",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                    },
                }
            )
        )
        events = _collect_stream_events(ws)
        actions = _extract_ui_actions(events)
        assert any(
            a["op"] == "set_depth_mode"
            and a["autonomy_tier"] == "auto_undo"
            and a["requires_confirmation"] is False
            and a["reversible"] is True
            for a in actions
        )


def test_t1_f11_03_tutor_emits_set_course_discipline_auto_undo_over_ws(
    ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        'Đổi ngành sang Luật. [[UI_ACTION:{"op":"set_course_discipline","params":{"category":"humanities_law","course_id":"'
        + seed["course_id"]
        + '"},"label":"Chỉnh ngành Luật","reason":"Phù hợp nội dung"}]]'
    )
    with _ws_connect(ws_url, f"t1_f11_03_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Đổi ngành học của môn này sang Luật",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                    },
                }
            )
        )
        events = _collect_stream_events(ws)
        actions = _extract_ui_actions(events)
        assert any(
            a["op"] == "set_course_discipline"
            and a["params"].get("category") == "humanities_law"
            and a["autonomy_tier"] == "auto_undo"
            and a["requires_confirmation"] is False
            and a["reversible"] is True
            for a in actions
        )


def test_t1_f11_04_tutor_emits_set_course_project_auto_undo_over_ws(
    ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        'Bật Project đề tài tự chọn. [[UI_ACTION:{"op":"set_course_project","params":{"enabled":true,"selection_mode":"custom","custom_title":"Legal Memo","course_id":"'
        + seed["course_id"]
        + '"},"label":"Bật Project","reason":"Thực hành theo chương"}]]'
    )
    with _ws_connect(ws_url, f"t1_f11_04_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Bật Project tên Legal Memo cho môn này",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": seed["course_id"],
                    },
                }
            )
        )
        events = _collect_stream_events(ws)
        actions = _extract_ui_actions(events)
        assert any(
            a["op"] == "set_course_project"
            and a["params"].get("enabled") is True
            and a["params"].get("custom_title") == "Legal Memo"
            and a["autonomy_tier"] == "auto_undo"
            and a["requires_confirmation"] is False
            and a["reversible"] is True
            for a in actions
        )


def test_t1_f11_05_ws_accepts_ui_action_result_applied_and_undone_for_stage2_ops(
    ws_url: str,
) -> None:
    with _ws_connect(ws_url, f"t1_f11_05_{uuid.uuid4().hex[:8]}") as ws:
        for op in ("set_course_discipline", "set_course_project"):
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
