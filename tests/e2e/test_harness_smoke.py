"""Baseline opaque-box smoke tests for the isolated Lemma E2E harness and seed."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any, Dict, Tuple

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _snapshot_tree(root: Path) -> Dict[str, Tuple[int, int]]:
    if not root.exists():
        return {}
    snap: Dict[str, Tuple[int, int]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            st = path.stat()
            snap[str(path.relative_to(root))] = (int(st.st_size), int(st.st_mtime_ns))
    return snap


@pytest.mark.e2e
@pytest.mark.smoke
def test_health_and_isolated_storage_status(api_client: Any, e2e_backend: Any) -> None:
    resp = api_client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "healthy"
    assert body["components"]["qdrant"]["status"] == "local_disk"
    assert body["components"]["neo4j"]["status"] == "local_disk"
    assert body["components"]["llm"]["status"] == "connected"
    assert body["components"]["llm"]["response"] == "OK"

    # Confirm local disk artifacts live inside tmp_path, not repo data/
    assert (e2e_backend.tmp_dir / "graph_local.json").exists()
    assert (e2e_backend.tmp_dir / "qdrant_local").exists()


@pytest.mark.e2e
@pytest.mark.smoke
def test_seeded_rest_endpoints_and_quiz_generation(api_client: Any, e2e_backend: Any) -> None:
    seed = e2e_backend.seeded_data
    course_id = seed["course_id"]
    doc_id = seed["doc_id"]

    # 1. Courses & Documents
    courses_resp = api_client.get("/api/courses", params={"user_id": "guest_01"})
    assert courses_resp.status_code == 200
    courses = courses_resp.json()["courses"]
    matched_course = next((c for c in courses if c["course_id"] == course_id), None)
    assert matched_course is not None
    assert matched_course["title"] == "Calculus & Linear Algebra"

    docs_resp = api_client.get("/api/documents")
    assert docs_resp.status_code == 200
    doc_names = [d["file_name"] for d in docs_resp.json()["documents"]]
    assert doc_id in doc_names

    doc_detail_resp = api_client.get(f"/api/documents/{doc_id}", params={"user_id": "guest_01"})
    assert doc_detail_resp.status_code == 200
    toc = doc_detail_resp.json()["table_of_contents"]
    assert "Chapter 1: Foundations" in toc
    assert "Section 1: Eigenvalues" in toc["Chapter 1: Foundations"]

    # 2. Sections & PNG Page Assets served from tmp_path/assets
    sections_resp = api_client.get(f"/api/documents/{doc_id}/sections", params={"user_id": "guest_01"})
    assert sections_resp.status_code == 200
    sections = sections_resp.json()["sections"]
    assert len(sections) == 2
    assert sections[0]["section"] == "Section 1: Eigenvalues"
    assert len(sections[0]["subsections"]) >= 1
    assert len(sections[0]["page_images"]) == 2
    assert len(sections[0]["figures"]) >= 1

    asset_resp = api_client.get(seed["page_1_url"])
    assert asset_resp.status_code == 200
    assert asset_resp.headers.get("content-type", "").startswith("image/png")
    assert asset_resp.content.startswith(b"\x89PNG")

    # 3. Knowledge Graph with Matrix learned -> Eigenvalue misconception
    graph_resp = api_client.get(f"/api/courses/{course_id}/graph", params={"user_id": "guest_01"})
    assert graph_resp.status_code == 200
    nodes = {n["id"]: n for n in graph_resp.json()["nodes"]}
    assert nodes["Matrix"]["learned"] is True
    assert nodes["Eigenvalue"]["has_misconception"] is True
    assert "determinant" in (nodes["Eigenvalue"].get("misconception_detail") or "").lower()

    # 4. FSRS due cards
    fsrs_resp = api_client.get(
        "/api/fsrs/due",
        params={"user_id": "guest_01", "course_id": course_id, "limit": 30},
    )
    assert fsrs_resp.status_code == 200
    due_cards = fsrs_resp.json()["cards"]
    assert any(c["concept_id"] == "Eigenvalue" for c in due_cards)

    # 5. Quiz Generation via FakeChatModel + QuizAgent
    quiz_resp = api_client.post(
        "/api/quiz/generate",
        json={
            "user_id": "guest_01",
            "target_file": doc_id,
            "target_section": "Section 1: Eigenvalues",
            "language": "vi",
        },
    )
    assert quiz_resp.status_code == 200
    questions = quiz_resp.json()["questions"]
    assert len(questions) >= 2
    assert sum(1 for q in questions if q.get("concept_id") == "Eigenvalue") >= 2
    assert all(len(q.get("options") or []) == 4 for q in questions)


@pytest.mark.e2e
@pytest.mark.smoke
def test_websocket_session_connected_ping_idle_and_chat_stream(ws_url: str, e2e_backend: Any) -> None:
    ws_sync = pytest.importorskip("websockets.sync.client")
    seed = e2e_backend.seeded_data
    url = f"{ws_url}/api/ws/session/e2e_smoke_ws"

    with ws_sync.connect(url, open_timeout=10, close_timeout=5) as ws:
        hello = json.loads(ws.recv(timeout=5))
        assert hello["type"] == "CONNECTED"
        assert hello["session_id"] == "e2e_smoke_ws"

        # 1. PING_IDLE -> PROACTIVE_NUDGE
        ws.send(
            json.dumps(
                {
                    "type": "PING_IDLE",
                    "payload": {
                        "user_id": "guest_01",
                        "idleSeconds": 25,
                        "target_file": seed["doc_id"],
                        "target_section": "Section 1: Eigenvalues",
                    },
                }
            )
        )
        nudge = json.loads(ws.recv(timeout=5))
        assert nudge["type"] == "PROACTIVE_NUDGE"
        assert nudge["payload"]["message"]

        # 2. CHAT_STREAM -> CHAT_STREAM_EVENT ending in final
        ws.send(
            json.dumps(
                {
                    "type": "CHAT_STREAM",
                    "payload": {
                        "user_id": "guest_01",
                        "query": "Giải thích ngắn gọn về trị riêng",
                        "mode": "LOCAL_QA",
                        "target_file": seed["doc_id"],
                        "target_section": "Section 1: Eigenvalues",
                        "course_id": seed["course_id"],
                        "language": "vi",
                    },
                }
            )
        )
        events = []
        for _ in range(40):
            frame = json.loads(ws.recv(timeout=10))
            if frame["type"] == "CHAT_STREAM_EVENT":
                events.append(frame["payload"])
                if frame["payload"].get("kind") == "final":
                    break
        assert events, "Expected at least one CHAT_STREAM_EVENT"
        assert events[-1]["kind"] == "final"
        assert any(ev.get("kind") in {"token_delta", "chunk", "final"} for ev in events)


@pytest.mark.e2e
@pytest.mark.smoke
@pytest.mark.browser
def test_browser_course_workspace_reader_and_graph_smoke(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> None:
    data_before = _snapshot_tree(REPO_ROOT / "data")
    assets_before = _snapshot_tree(REPO_ROOT / "storage" / "assets")

    console_errors = []
    page_errors = []
    browser_page.on(
        "console",
        lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
    )
    browser_page.on("pageerror", lambda exc: page_errors.append(str(exc)))

    # 1. Open Vite frontend and confirm WS handshake + seeded Course Hub card
    with browser_page.expect_websocket(lambda ws: "/api/ws/session/" in ws.url, timeout=20000):
        browser_page.goto(e2e_frontend.base_url, wait_until="domcontentloaded")

    course_title = "Calculus & Linear Algebra"
    browser_page.get_by_text(course_title, exact=False).first.wait_for(state="visible", timeout=20000)

    # 2. Enter the seeded course workspace
    course_card = browser_page.locator("article").filter(has_text=course_title).first
    course_card.get_by_role(
        "button",
        name=re.compile(r"(Vào học|Open|Học tiếp|Resume)", re.IGNORECASE),
    ).first.click()

    workspace_nav = browser_page.locator(
        'nav[aria-label="Chế độ bảng"], nav[aria-label="Workspace Mode"]'
    ).first
    workspace_nav.wait_for(state="visible", timeout=20000)

    # 3. Ensure Reference Reader is open, verify PDF image + Markdown content
    reader_select = browser_page.locator("select#reader-section-select")
    if reader_select.count() == 0 or not reader_select.first.is_visible():
        browser_page.locator(
            'button[title*="Reference Textbook Reader"], button[title*="Sách giáo trình"]'
        ).first.click()
    reader_select.first.wait_for(state="visible", timeout=15000)

    pdf_tab = browser_page.get_by_role("button", name=re.compile(r"(Trang PDF|PDF Pages)", re.IGNORECASE))
    if pdf_tab.count() > 0:
        pdf_tab.first.click()
        reader_img = browser_page.locator('img[src*="/api/assets/"]').first
        reader_img.wait_for(state="visible", timeout=15000)
        browser_page.wait_for_function(
            """() => {
                const img = document.querySelector('img[src*="/api/assets/"]');
                return Boolean(img && img.complete && img.naturalWidth > 0);
            }""",
            timeout=15000,
        )

    md_tab = browser_page.get_by_role("button", name=re.compile(r"(Markdown & Mục|Markdown & Text)", re.IGNORECASE))
    md_tab.first.click()
    browser_page.get_by_text("1.1 Definition", exact=False).first.wait_for(state="visible", timeout=10000)

    # 4. Switch to Graph tab and verify misconception node + inspector badge
    workspace_nav.get_by_role("button", name=re.compile(r"(Bản đồ|Graph)", re.IGNORECASE)).first.click()
    misc_node = browser_page.locator('svg g.cursor-pointer:has(circle[stroke="#BE123C"])').first
    misc_node.wait_for(state="visible", timeout=15000)
    misc_node.click()
    browser_page.get_by_text(re.compile(r"(Cần gỡ rối|Needs Review)", re.IGNORECASE)).first.wait_for(
        state="visible",
        timeout=10000,
    )

    assert console_errors == [], f"Unexpected browser console errors: {console_errors}"
    assert page_errors == [], f"Unexpected uncaught page errors: {page_errors}"
    assert _snapshot_tree(REPO_ROOT / "data") == data_before
    assert _snapshot_tree(REPO_ROOT / "storage" / "assets") == assets_before


@pytest.mark.e2e
@pytest.mark.smoke
@pytest.mark.browser
def test_seeded_workspace_page_fixture_ready(seeded_workspace_page: Any, e2e_backend: Any) -> None:
    """Verify the shared ``seeded_workspace_page`` fixture enters the workspace cleanly."""
    assert seeded_workspace_page.locator("input#tutor-chat-input").is_visible()
    # Cross-process LLM control endpoint also works from Playwright tests
    prompts = e2e_backend.get_recorded_prompts()
    assert isinstance(prompts, list)
