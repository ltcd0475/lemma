"""Tier 3 Pairwise Cross-Feature Integration E2E Tests for Lemma Stage 2 (12 tests).

Verifies non-trivial cross-feature interactions across R1–R4 (F1–F11) through public REST,
WebSocket, and frozen contract interfaces.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import time
from typing import Any, Dict, Iterator, List, Tuple
import uuid

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.stage2]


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
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "user_id": user_id,
        "file_name": file_name,
        "content": content,
        "async_mode": True,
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
    raise AssertionError(f"Timed out waiting for bg extraction on {course_id}: {last_body}")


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


def test_t3_01_f1_f3_f10_express_ingest_midstream_project_enable_and_autotick(
    api_client: Any,
) -> None:
    content = _make_markdown_doc(
        "Pairwise Express to Project",
        [
            ("Chapter 1: Vectors", [("Section 1.1: Dot Product", "Inner product measures angle between vectors.")]),
            ("Chapter 2: Projections", [("Section 2.1: Orthogonal", "Orthogonal projection onto subspace W.")]),
        ],
    )
    r = _ingest_doc(
        api_client,
        file_name=f"t3_01_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="express",
        course_title="Pairwise F1+F3+F10",
    )
    cid = r["course_id"]
    _wait_bg_ready(api_client, cid)

    ch1_nodes = api_client.get(
        f"/api/courses/{cid}/graph",
        params={"user_id": "guest_01", "chapter": "Chapter 1: Vectors"},
    ).json()["nodes"]
    assert len(ch1_nodes) >= 1
    api_client.post(
        f"/api/documents/{r['doc_id']}/concepts/learn",
        json={"user_id": "guest_01", "concept_ids": [n["id"] for n in ch1_nodes]},
    )

    sw = api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": "deep"})
    assert sw.status_code == 200
    assert sw.json()["switch_result"]["preserved_mastery_count"] >= len(ch1_nodes)

    sugs = api_client.post(f"/api/courses/{cid}/project/suggestions", json={"user_id": "guest_01"}).json()["suggestions"]
    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "suggested", "suggestion_id": sugs[0]["suggestion_id"]},
    ).json()
    by_chap = {m["linked_chapter"]: m["status"] for m in sel["workspace"]["milestones"]}
    assert by_chap["Chapter 1: Vectors"] == "completed"
    assert by_chap["Chapter 2: Projections"] != "completed"


def test_t3_02_f6_f7_f8_discipline_override_refreshes_suggestions_and_shifts_whiteboard(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    content = _make_markdown_doc(
        "Pairwise Discipline Shift",
        [
            ("Chapter 1: Foundations", [("Section 1.1: Core", "Core theoretical principles and analytical framework.")]),
            ("Chapter 2: Analysis", [("Section 2.1: Synthesis", "Comparative synthesis across cases.")]),
        ],
    )
    r = _ingest_doc(
        api_client,
        file_name=f"t3_02_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Pairwise F6+F7+F8",
        discipline_override="stem_theoretical",
    )
    cid = r["course_id"]
    _wait_bg_ready(api_client, cid)

    patch = api_client.patch(
        f"/api/courses/{cid}/discipline",
        json={"user_id": "guest_01", "category": "humanities_law"},
    )
    assert patch.status_code == 200
    sugs = api_client.post(
        f"/api/courses/{cid}/project/suggestions",
        json={"user_id": "guest_01", "refresh": True},
    ).json()["suggestions"]
    assert len(sugs) == 3
    assert all(s["discipline"] == "humanities_law" for s in sugs)

    e2e_backend.reset_llm()
    with _ws_connect(ws_url, f"t3_02_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Phân tích trường hợp đối chiếu trên bảng",
                        "mode": "LOCAL_QA",
                        "target_file": r["doc_id"],
                        "target_section": "Section 1.1: Core",
                        "course_id": cid,
                        "workspace_telemetry": {"course_id": cid, "discipline_category": "humanities_law"},
                    },
                }
            )
        )
        events = _collect_stream_events(ws)
        boards = _extract_board_actions(events)
        assert any(b.get("op") in {"diagram_flow", "pin_excerpt", "note"} for b in boards)
        assert "humanities_law" in "\n".join(e2e_backend.get_recorded_prompts()).lower()


def test_t3_03_f4_f9_f11_course_inheritance_second_doc_milestones_and_ui_action_undo(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    d1 = _make_markdown_doc("Part 1", [("Chapter 1: Intro", [("Section 1.1: Basics", "Introductory reading.")])])
    r1 = _ingest_doc(
        api_client,
        file_name=f"t3_03_a_{uuid.uuid4().hex[:6]}.md",
        content=d1,
        depth_choice="express",
        course_title="Pairwise F4+F9+F11",
    )
    cid = r1["course_id"]
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Course Milestones"},
    )

    d2 = _make_markdown_doc("Part 2", [("Chapter 2: Policy", [("Section 2.1: Fiscal", "Fiscal policy shock.")])])
    r2 = _ingest_doc(
        api_client,
        file_name=f"t3_03_b_{uuid.uuid4().hex[:6]}.md",
        content=d2,
        depth_choice="deep",
        course_id=cid,
    )
    assert r2["course_mode"]["depth_mode"] == "express"
    chaps = [m["linked_chapter"] for m in r2["project_state"]["workspace"]["milestones"]]
    assert chaps == ["Chapter 1: Intro", "Chapter 2: Policy"]

    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        f'[[UI_ACTION:{{"action_id":"u_depth","op":"set_depth_mode","params":{{"depth_mode":"deep","course_id":"{cid}"}},"label":"Deep"}}]] '
        f'[[UI_ACTION:{{"action_id":"u_disc","op":"set_course_discipline","params":{{"category":"economics_finance","course_id":"{cid}"}},"label":"Econ"}}]]'
    )
    with _ws_connect(ws_url, f"t3_03_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Chuyển Deep và đổi ngành Kinh tế",
                        "mode": "LOCAL_QA",
                        "target_file": r2["doc_id"],
                        "target_section": "Section 2.1: Fiscal",
                        "course_id": cid,
                    },
                }
            )
        )
        events = _collect_stream_events(ws)
        actions = _extract_ui_actions(events)
        assert [a["op"] for a in actions] == ["set_depth_mode", "set_course_discipline"]
        def _recv_ack() -> Dict[str, Any]:
            for _ in range(20):
                msg = json.loads(ws.recv(timeout=5))
                if msg.get("type") == "INGESTION_PROGRESS":
                    continue
                return msg
            raise AssertionError("Timed out waiting for UI_ACTION_RESULT_ACK")

        for act in actions:
            ws.send(
                json.dumps(
                    {
                        "type": "UI_ACTION_RESULT",
                        "payload": {"user_id": "guest_01", "action_id": act["action_id"], "op": act["op"], "status": "applied"},
                    }
                )
            )
            assert _recv_ack()["type"] == "UI_ACTION_RESULT_ACK"
        for act in reversed(actions):
            ws.send(
                json.dumps(
                    {
                        "type": "UI_ACTION_RESULT",
                        "payload": {"user_id": "guest_01", "action_id": act["action_id"], "op": act["op"], "status": "undone"},
                    }
                )
            )
            assert _recv_ack()["type"] == "UI_ACTION_RESULT_ACK"

    proj_after = api_client.get(f"/api/courses/{cid}/project", params={"user_id": "guest_01"}).json()
    assert [m["linked_chapter"] for m in proj_after["workspace"]["milestones"]] == [
        "Chapter 1: Intro",
        "Chapter 2: Policy",
    ]


def test_t3_04_f2_f3_bg_extraction_complete_enables_0s_switch_preserving_fsrs(
    api_client: Any, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": "express"})

    rev = api_client.post(
        "/api/fsrs/review",
        json={"user_id": "guest_01", "concept_id": "Eigenvalue", "rating": 3, "course_id": cid},
    )
    assert rev.status_code == 200
    due_before = api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid}).json()

    sw = api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": "deep"})
    assert sw.status_code == 200
    assert sw.json()["switch_result"]["active_mode"] == "deep"

    due_after = api_client.get("/api/fsrs/due", params={"user_id": "guest_01", "course_id": cid}).json()
    assert due_after["due_count"] == due_before["due_count"]
    graph = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()
    assert len(graph["nodes"]) >= 3


def test_t3_05_f5_f6_f8_short_ref_no_project_overridden_to_custom_project(api_client: Any) -> None:
    r = _ingest_doc(
        api_client,
        file_name=f"t3_05_{uuid.uuid4().hex[:6]}.md",
        content="# Reference Table\n\n## Lookup\nShort reference snippet only.",
        depth_choice="deep",
        course_title="Short Ref Override",
    )
    cid = r["course_id"]
    assert r["course_mode"]["recommend_no_project"] is True
    api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": "computer_science"})

    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Reference CLI Tool"},
    ).json()
    assert sel["enabled"] is True
    assert sel["selection_mode"] == "custom"
    assert sel["workspace"]["title"] == "Reference CLI Tool"


def test_t3_06_f4_f10_freeze_add_second_doc_unfreeze_preserves_and_extends_milestones(
    api_client: Any,
) -> None:
    d1 = _make_markdown_doc("Freeze Doc 1", [("Chapter 1: Calculus", [("Section 1.1: Derivatives", "Derivatives f'(x).")])])
    r1 = _ingest_doc(
        api_client,
        file_name=f"t3_06_a_{uuid.uuid4().hex[:6]}.md",
        content=d1,
        depth_choice="deep",
        course_title="Pairwise F4+F10",
    )
    cid = r1["course_id"]
    _wait_bg_ready(api_client, cid)
    ch1_nodes = api_client.get(
        f"/api/courses/{cid}/graph", params={"user_id": "guest_01", "chapter": "Chapter 1: Calculus"}
    ).json()["nodes"]
    api_client.post(
        f"/api/documents/{r1['doc_id']}/concepts/learn",
        json={"user_id": "guest_01", "concept_ids": [n["id"] for n in ch1_nodes]},
    )

    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Calculus Solver"},
    )
    api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": False})

    d2 = _make_markdown_doc("Freeze Doc 2", [("Chapter 2: Integrals", [("Section 2.1: Fundamental", "Fundamental theorem of calculus.")])])
    _ingest_doc(
        api_client,
        file_name=f"t3_06_b_{uuid.uuid4().hex[:6]}.md",
        content=d2,
        depth_choice="deep",
        course_id=cid,
    )
    unfrozen = api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": True}).json()
    statuses = {m["linked_chapter"]: m["status"] for m in unfrozen["workspace"]["milestones"]}
    assert statuses["Chapter 1: Calculus"] == "completed"
    assert "Chapter 2: Integrals" in statuses


def test_t3_07_f7_f11_tutor_switches_discipline_then_whiteboard_adapts_immediately(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        f'[[UI_ACTION:{{"action_id":"u_cs_1","op":"set_course_discipline","params":{{"category":"computer_science","course_id":"{cid}"}},"label":"CS"}}]] Đã chuyển.'
    )
    with _ws_connect(ws_url, f"t3_07_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Đổi sang Tin học",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                    },
                }
            )
        )
        events = _collect_stream_events(ws)
        assert any(a["op"] == "set_course_discipline" for a in _extract_ui_actions(events))

        # Apply server-side discipline change as client handler does, and update telemetry
        api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": "computer_science"})
        ws.send(
            json.dumps(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "guest_01",
                        "workspace_telemetry": {"course_id": cid, "discipline_category": "computer_science"},
                    },
                }
            )
        )

        e2e_backend.reset_llm()
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Viết thuật toán lặp lũy thừa tìm trị riêng",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                    },
                }
            )
        )
        events2 = _collect_stream_events(ws)
        boards2 = _extract_board_actions(events2)
        prompts2 = "\n".join(e2e_backend.get_recorded_prompts()).lower()
        assert "computer_science" in prompts2
        assert any(b.get("op") in {"write_eq", "plot_math", "diagram_flow", "pin_simulation"} for b in boards2)


def test_t3_08_f1_f5_f8_deep_upload_auto_profile_and_immediate_suggestion_pick(
    api_client: Any,
) -> None:
    content = _make_markdown_doc(
        "Python Graph Algorithms",
        [
            ("Chapter 1: BFS", [("Section 1.1: Queue", "Python collections.deque BFS traversal code and complexity.")]),
            ("Chapter 2: DFS", [("Section 2.1: Recursion", "Depth-first search recursion stack in Python.")]),
        ],
    )
    r = _ingest_doc(
        api_client,
        file_name=f"t3_08_{uuid.uuid4().hex[:6]}.md",
        content=content,
        depth_choice="deep",
        course_title="Pairwise F1+F5+F8",
    )
    cid = r["course_id"]
    assert r["course_mode"]["discipline_profile"]["category"] in {"computer_science", "stem_theoretical"}

    sugs = api_client.post(f"/api/courses/{cid}/project/suggestions", json={"user_id": "guest_01"}).json()["suggestions"]
    sel = api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "suggested", "suggestion_id": sugs[1]["suggestion_id"]},
    ).json()
    assert [m["linked_chapter"] for m in sel["workspace"]["milestones"]] == ["Chapter 1: BFS", "Chapter 2: DFS"]
    _wait_bg_ready(api_client, cid)


def test_t3_09_f8_f10_f11_tutor_selects_and_freezes_project_then_undo_restores(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        f'[[UI_ACTION:{{"action_id":"u_p1","op":"set_course_project","params":{{"enabled":true,"selection_mode":"custom","custom_title":"AI Project","course_id":"{cid}"}},"label":"Bật Project"}}]] '
        f'[[UI_ACTION:{{"action_id":"u_p2","op":"set_course_project","params":{{"enabled":false,"course_id":"{cid}"}},"label":"Tạm đóng Project"}}]]'
    )
    with _ws_connect(ws_url, f"t3_09_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Bật rồi tạm đóng Project",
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
        assert len(actions) == 2
        assert all(a["op"] == "set_course_project" and a["autonomy_tier"] == "auto_undo" for a in actions)

        api_client.post(
            f"/api/courses/{cid}/project/select",
            json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "AI Project"},
        )
        frozen = api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": False}).json()
        assert frozen["frozen"] is True
        restored = api_client.post(f"/api/courses/{cid}/project/toggle", json={"user_id": "guest_01", "enabled": True}).json()
        assert restored["enabled"] is True
        assert restored["frozen"] is False
        assert restored["workspace"]["title"] == "AI Project"


def test_t3_10_f2_f4_second_doc_background_extraction_merges_into_course_graph(
    api_client: Any,
) -> None:
    d1 = _make_markdown_doc("Graph Merge 1", [("Chapter 1: Eigen", [("Section 1.1: Matrix", "Spectral Theorem Matrix.")])])
    r1 = _ingest_doc(
        api_client,
        file_name=f"t3_10_a_{uuid.uuid4().hex[:6]}.md",
        content=d1,
        depth_choice="express",
        course_title="Pairwise F2+F4",
    )
    cid = r1["course_id"]
    _wait_bg_ready(api_client, cid)

    d2 = _make_markdown_doc("Graph Merge 2", [("Chapter 2: Singular", [("Section 2.1: SVD", "Singular Value Decomposition.")])])
    r2 = _ingest_doc(
        api_client,
        file_name=f"t3_10_b_{uuid.uuid4().hex[:6]}.md",
        content=d2,
        depth_choice="deep",
        course_id=cid,
    )
    assert r2["course_mode"]["depth_mode"] == "express"
    _wait_bg_ready(api_client, cid)

    graph = api_client.get(f"/api/courses/{cid}/graph", params={"user_id": "guest_01"}).json()
    syl = api_client.get(f"/api/courses/{cid}/syllabus", params={"user_id": "guest_01"}).json()
    assert len(graph["nodes"]) >= 2
    assert len(syl["table_of_contents"]) >= 2


def test_t3_11_f6_f9_discipline_override_preserves_chapter_links_and_studio_sync(
    api_client: Any,
) -> None:
    d1 = _make_markdown_doc(
        "Preserve Links",
        [
            ("Chapter 1: One", [("Section 1.1: A", "First section.")]),
            ("Chapter 2: Two", [("Section 2.1: B", "Second section.")]),
        ],
    )
    r = _ingest_doc(
        api_client,
        file_name=f"t3_11_{uuid.uuid4().hex[:6]}.md",
        content=d1,
        depth_choice="deep",
        course_title="Pairwise F6+F9",
    )
    cid = r["course_id"]
    api_client.post(
        f"/api/courses/{cid}/project/select",
        json={"user_id": "guest_01", "selection_mode": "custom", "custom_title": "Milestone Guard"},
    )
    api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": "social_sciences"})

    proj = api_client.get(f"/api/courses/{cid}/project", params={"user_id": "guest_01"}).json()
    assert [lk["chapter_name"] for lk in proj["chapter_links"]] == ["Chapter 1: One", "Chapter 2: Two"]
    assert api_client.get("/api/project-studio/workspaces").status_code == 400
    assert (
        api_client.get(
            "/api/project-studio/workspaces",
            params={"course_id": "unknown_pairwise_xyz", "user_id": "guest_01"},
        ).status_code
        == 404
    )
    studio_resp = api_client.get(
        "/api/project-studio/workspaces",
        params={"course_id": cid, "user_id": "guest_01"},
    )
    assert studio_resp.status_code == 200
    ws_data = studio_resp.json()["workspace"]
    assert ws_data["discipline"] == "social_sciences"
    assert [lk["chapter_name"] for lk in ws_data["chapter_links"]] == ["Chapter 1: One", "Chapter 2: Two"]
    assert api_client.get("/api/code-workbench/sessions").status_code == 404


def test_t3_12_f3_f7_f11_express_to_deep_via_tutor_updates_telemetry_and_lesson_depth(
    api_client: Any, ws_url: str, e2e_backend: Any
) -> None:
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": "express"})
    api_client.patch(f"/api/courses/{cid}/discipline", json={"user_id": "guest_01", "category": "stem_theoretical"})

    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        f'[[UI_ACTION:{{"action_id":"u_d","op":"set_depth_mode","params":{{"depth_mode":"deep","course_id":"{cid}"}},"label":"Deep"}}]]'
    )
    with _ws_connect(ws_url, f"t3_12_{uuid.uuid4().hex[:8]}") as ws:
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Chuyển sang Deep",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                    },
                }
            )
        )
        events = _collect_stream_events(ws)
        assert any(a["op"] == "set_depth_mode" and a["params"].get("depth_mode") == "deep" for a in _extract_ui_actions(events))

        api_client.post(f"/api/courses/{cid}/mode/switch", json={"user_id": "guest_01", "to_mode": "deep"})
        ws.send(
            json.dumps(
                {
                    "type": "WORKSPACE_TELEMETRY",
                    "payload": {
                        "user_id": "guest_01",
                        "workspace_telemetry": {
                            "course_id": cid,
                            "depth_mode": "deep",
                            "discipline_category": "stem_theoretical",
                        },
                    },
                }
            )
        )
        e2e_backend.reset_llm()
        ws.send(
            json.dumps(
                {
                    "type": "STREAM_LESSON",
                    "payload": {
                        "user_id": "guest_01",
                        "target_file": seed["doc_id"],
                        "target_section": seed["sections"][0],
                        "course_id": cid,
                        "depth_mode": "deep",
                    },
                }
            )
        )
        lesson_events = _collect_stream_events(ws, event_type="LESSON_EVENT")
        assert any(ev.get("kind") in {"final", "socratic_checkpoint"} for ev in lesson_events)
        prompts = "\n".join(e2e_backend.get_recorded_prompts()).lower()
        assert "deep" in prompts and "stem_theoretical" in prompts
