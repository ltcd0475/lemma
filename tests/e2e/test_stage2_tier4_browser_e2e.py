"""Tier 4 Real-World Chromium Browser E2E Tests for Lemma Stage 2 (Playwright, 6 tests).

Executes 6 live end-to-end user workloads in headless Chromium (1280x800) against
the real isolated FastAPI backend and real Vite React frontend.
Note: Runs under Playwright Python (stdlib + playwright.sync_api only; no fastapi/pydantic imports).
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Optional, Tuple
import urllib.error
import urllib.request
import uuid

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.browser, pytest.mark.stage2]

_RECV_PAGE_MAP: Dict[int, Any] = {}


@pytest.fixture(autouse=True)
def _cleanup_recv_page_map() -> Any:
    yield
    _RECV_PAGE_MAP.clear()


def _attach_spies(
    page: Any,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str], List[str]]:
    sent_frames: List[Dict[str, Any]] = []
    recv_frames: List[Dict[str, Any]] = []
    recv_key = id(recv_frames)
    _RECV_PAGE_MAP[recv_key] = page
    page.once("close", lambda: _RECV_PAGE_MAP.pop(recv_key, None))
    console_errors: List[str] = []
    page_errors: List[str] = []

    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda exc: page_errors.append(str(exc)))

    def _on_ws(ws: Any) -> None:
        if "/api/ws/session/" not in ws.url:
            return

        def _rec_sent(raw: Any) -> None:
            if isinstance(raw, str):
                try:
                    sent_frames.append(json.loads(raw))
                except Exception:
                    pass

        def _rec_recv(raw: Any) -> None:
            if isinstance(raw, str):
                try:
                    recv_frames.append(json.loads(raw))
                except Exception:
                    pass

        ws.on("framesent", _rec_sent)
        ws.on("framereceived", _rec_recv)

    page.on("websocket", _on_ws)
    return sent_frames, recv_frames, console_errors, page_errors


def _open_hub(
    page: Any, e2e_frontend: Any
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str], List[str]]:
    sent_frames, recv_frames, console_errors, page_errors = _attach_spies(page)
    with page.expect_websocket(lambda ws: "/api/ws/session/" in ws.url, timeout=20000):
        page.goto(e2e_frontend.base_url, wait_until="domcontentloaded")
    page.get_by_role("button", name=re.compile(r"(Tạo môn học|New course)", re.IGNORECASE)).first.wait_for(
        state="visible", timeout=20000
    )
    return sent_frames, recv_frames, console_errors, page_errors


def _enter_course_by_title(page: Any, course_title: str) -> None:
    page.get_by_text(course_title, exact=False).first.wait_for(state="visible", timeout=20000)
    card = page.locator("article").filter(has_text=course_title).first
    card.get_by_role(
        "button",
        name=re.compile(r"(Vào học|Open|Học tiếp|Resume)", re.IGNORECASE),
    ).first.click()
    page.locator('nav[aria-label="Chế độ bảng"], nav[aria-label="Workspace Mode"]').first.wait_for(
        state="visible", timeout=20000
    )
    page.locator("input#tutor-chat-input").wait_for(state="visible", timeout=15000)


def _open_seeded_workspace(
    page: Any, e2e_frontend: Any, e2e_backend: Any
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str], List[str]]:
    sent_frames, recv_frames, console_errors, page_errors = _open_hub(page, e2e_frontend)
    course_title = str(e2e_backend.seeded_data.get("course_title") or "Calculus & Linear Algebra")
    _enter_course_by_title(page, course_title)
    return sent_frames, recv_frames, console_errors, page_errors


def _wait_for(predicate: Any, timeout_s: float = 15.0, desc: str = "condition", page: Any = None) -> Any:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        val = predicate()
        if val:
            return val
        if page is not None:
            page.wait_for_timeout(50)
        else:
            time.sleep(0.1)
    raise AssertionError(f"Timed out after {timeout_s}s waiting for {desc}")


def _send_tutor_message(page: Any, text: str) -> None:
    chat_input = page.locator("input#tutor-chat-input")
    chat_input.fill(text)
    submit_btn = page.locator(
        'button[type="submit"][aria-label="Gửi tin nhắn"], button[type="submit"][aria-label="Send message"]'
    ).first
    submit_btn.click()


def _wait_chat_stream_final(recv_frames: List[Dict[str, Any]], start_idx: int = 0, page: Any = None) -> None:
    def _done() -> bool:
        for f in recv_frames[start_idx:]:
            if f.get("type") == "CHAT_STREAM_EVENT":
                p = f.get("payload") or {}
                if p.get("kind") == "error":
                    raise AssertionError(f"CHAT_STREAM_EVENT error: {p}")
                if p.get("kind") == "final":
                    return True
        return False

    target_page = page if page is not None else _RECV_PAGE_MAP.get(id(recv_frames))
    _wait_for(_done, timeout_s=15.0, desc="CHAT_STREAM_EVENT final", page=target_page)


def _api_request_json(
    base_url: str,
    method: str,
    path: str,
    body: Optional[Dict[str, Any]] = None,
) -> Tuple[int, Dict[str, Any]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(f"{base_url.rstrip('/')}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=12.0) as resp:
            raw = resp.read().decode("utf-8")
            return int(resp.status), (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = {"detail": raw}
        return int(err.code), parsed


def _open_course_mode_popover(page: Any) -> None:
    popover = page.locator('[data-testid="course-mode-popover"]').first
    if popover.count() == 0 or not popover.is_visible():
        trigger = page.locator('[data-testid="course-mode-popover-trigger"]').first
        if trigger.count() > 0 and trigger.is_visible():
            trigger.click()
            popover.wait_for(state="visible", timeout=8000)


def _click_depth_mode(page: Any, target_mode: str) -> None:
    btn = page.locator(f'[data-testid="depth-mode-{target_mode}"]').first
    if btn.count() == 0 or not btn.is_visible():
        _open_course_mode_popover(page)
        btn.wait_for(state="visible", timeout=8000)
    btn.click()


def _ensure_project_panel_open(page: Any) -> Any:
    panel = page.locator('[data-testid="course-project-panel"]').first
    if panel.count() == 0 or not panel.is_visible():
        btn = page.locator('[data-testid="course-project-panel-btn"]').first
        if btn.count() == 0 or not btn.is_visible():
            _open_course_mode_popover(page)
            btn.wait_for(state="visible", timeout=8000)
        btn.click()
        panel.wait_for(state="visible", timeout=10000)
    return panel


# ==============================================================================
# Scenario 1 (R1): Deep/Express Upload, Fast TOC Start, BG Badge & 0s Switch
# ==============================================================================


def test_t4_s2_01_deep_and_express_upload_fast_start_bg_badge_and_0s_lossless_switch(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
    tmp_path: Path,
) -> None:
    sent_frames, recv_frames, console_errors, page_errors = _open_hub(browser_page, e2e_frontend)

    # 1. Create a multi-chapter document via CourseUploadModal choosing Express
    doc_path = tmp_path / "linear_systems_express.md"
    doc_path.write_text(
        "# Chapter 1: Gaussian Elimination\n"
        "## Section 1.1: Row Operations\n"
        "Elementary row operations preserve the solution set of Ax = b.\n\n"
        "# Chapter 2: Vector Spaces\n"
        "## Section 2.1: Basis & Dimension\n"
        "A basis is a linearly independent spanning set of V.\n",
        encoding="utf-8",
    )
    browser_page.get_by_role("button", name=re.compile(r"(Tạo môn học|New course)", re.IGNORECASE)).first.click()
    browser_page.locator('[data-testid="upload-depth-deep"]').first.wait_for(state="visible", timeout=8000)
    browser_page.locator('[data-testid="upload-depth-express"]').first.click()
    browser_page.locator('input[type="file"]').first.set_input_files(str(doc_path))
    browser_page.locator('[data-testid="upload-submit-btn"]').first.click()

    # 2. Enter the newly uploaded course immediately after fast TOC scan
    _enter_course_by_title(browser_page, "linear systems express")

    # 3. Wait for silent background extraction badge to settle ready/completed
    bg_badge = browser_page.locator('[data-testid="bg-extraction-status-badge"]').first
    bg_badge.wait_for(state="visible", timeout=15000)
    _wait_for(
        lambda: any(
            kw in (bg_badge.inner_text() or "").lower()
            for kw in ("ready", "sẵn sàng", "100%", "completed", "hoàn tất")
        )
        or (bg_badge.get_attribute("data-status") == "completed"),
        timeout_s=15.0,
        desc="bg-extraction-status-badge ready",
        page=browser_page,
    )

    # 4. Create student scratchpad sheet & verify 0s lossless switch Express -> Deep
    create_sheet = browser_page.locator("#create-student-sheet-btn").first
    create_sheet.wait_for(state="visible", timeout=10000)
    create_sheet.click()

    _click_depth_mode(browser_page, "deep")

    # Verify telemetry / chat turn reflects depth_mode == deep and student sheet preserved
    e2e_backend.reset_llm()
    recv_idx = len(recv_frames)
    _send_tutor_message(browser_page, "Kiểm tra chuyển Deep tức thì")
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx, page=browser_page)

    chat_sent = [f for f in sent_frames if f.get("type") == "CHAT_STREAM"]
    assert chat_sent
    tel = (chat_sent[-1].get("payload") or {}).get("workspace_telemetry") or {}
    assert tel.get("depth_mode") == "deep"
    assert int((tel.get("board") or {}).get("sheets_count") or 0) >= 2
    assert console_errors == []
    assert page_errors == []


# ==============================================================================
# Scenario 2 (R2 + R3): Auto Discipline, 1-Tap Override, 3 Suggestions/Custom/None & Milestones
# ==============================================================================


def test_t4_s2_02_discipline_detection_1tap_override_3_suggestions_custom_none_and_milestones(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
    tmp_path: Path,
) -> None:
    _, _, console_errors, page_errors = _open_hub(browser_page, e2e_frontend)

    # Part A: Short/reference doc shows Không cần Project recommendation
    short_path = tmp_path / "quick_glossary.md"
    short_path.write_text("# Glossary\n\n## Terms\nShort quick reference glossary snippet.", encoding="utf-8")
    browser_page.get_by_role("button", name=re.compile(r"(Tạo môn học|New course)", re.IGNORECASE)).first.click()
    browser_page.locator('[data-testid="upload-depth-deep"]').first.click()
    browser_page.locator('input[type="file"]').first.set_input_files(str(short_path))
    browser_page.locator('[data-testid="upload-discipline-badge"]').first.wait_for(state="visible", timeout=10000)
    browser_page.locator('[data-testid="upload-submit-btn"]').first.click()
    _enter_course_by_title(browser_page, "quick glossary")
    panel = _ensure_project_panel_open(browser_page)
    panel.get_by_text(re.compile(r"(Không cần Project|No Project Needed)", re.IGNORECASE)).first.wait_for(
        state="visible", timeout=10000
    )

    # Return to Course Hub for full Deep STEM/CS course
    browser_page.locator('button[title*="Sảnh các môn học"], button[title*="Course Hub"]').first.click()

    cs_path = tmp_path / "algorithms_deep.md"
    cs_path.write_text(
        "# Chapter 1: Binary Trees\n"
        "## Section 1.1: Tree Traversal\n"
        "Implement def dfs(node) in Python with O(n) complexity.\n\n"
        "# Chapter 2: Dynamic Programming\n"
        "## Section 2.1: Knapsack\n"
        "Solve knapsack recurrence dp[i][w] in Python code.\n",
        encoding="utf-8",
    )
    browser_page.get_by_role("button", name=re.compile(r"(Tạo môn học|New course)", re.IGNORECASE)).first.click()
    browser_page.locator('[data-testid="upload-depth-deep"]').first.click()
    browser_page.locator('input[type="file"]').first.set_input_files(str(cs_path))
    browser_page.locator('[data-testid="upload-project-picker"]').first.wait_for(state="visible", timeout=10000)
    browser_page.locator('[data-testid="upload-submit-btn"]').first.click()
    _enter_course_by_title(browser_page, "algorithms deep")

    # Verify discipline badge + 1-tap override select
    browser_page.locator('[data-testid="course-discipline-badge"]').first.wait_for(state="visible", timeout=10000)
    disc_select = browser_page.locator('[data-testid="course-discipline-select"]').first
    disc_select.wait_for(state="visible", timeout=10000)
    disc_select.select_option("humanities_law")

    panel = _ensure_project_panel_open(browser_page)
    for idx in range(3):
        browser_page.locator(f'[data-testid="project-suggestion-{idx}"]').first.wait_for(
            state="visible", timeout=10000
        )

    # Select suggestion 0 and verify chapter-aligned milestones
    browser_page.locator('[data-testid="project-suggestion-0"]').first.click()
    ms_list = browser_page.locator('[data-testid="project-milestones-list"]').first
    ms_list.wait_for(state="visible", timeout=10000)
    browser_page.locator('[data-testid="project-milestone-item-0"]').first.wait_for(state="visible", timeout=10000)
    browser_page.locator('[data-testid="project-milestone-item-1"]').first.wait_for(state="visible", timeout=10000)

    # Test Custom Topic + "Không làm Project"
    custom_input = browser_page.locator('[data-testid="project-custom-input"]').first
    custom_input.fill("Custom Constitutional Brief")
    browser_page.locator('[data-testid="project-custom-submit"]').first.click()
    panel.get_by_text("Custom Constitutional Brief", exact=False).first.wait_for(state="visible", timeout=10000)

    browser_page.locator('[data-testid="project-none-btn"]').first.click()
    _wait_for(
        lambda: browser_page.locator('[data-testid="project-milestones-list"]').count() == 0
        or not browser_page.locator('[data-testid="project-milestones-list"]').first.is_visible(),
        timeout_s=8.0,
        desc="milestones hidden after selecting Không làm Project",
        page=browser_page,
    )
    assert console_errors == []
    assert page_errors == []


# ==============================================================================
# Scenario 3 (R1 + R3): Inheritance on 2nd Doc, Mid-Stream Auto-Tick & Lossless Freeze
# ==============================================================================


def test_t4_s2_03_course_inheritance_second_doc_midstream_autotick_and_freeze_unfreeze(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
    tmp_path: Path,
) -> None:
    _, _, console_errors, page_errors = _open_hub(browser_page, e2e_frontend)
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    doc_id = seed["doc_id"]

    # Switch seeded course to Express and complete all concepts in Chapter 1
    st, _ = _api_request_json(
        e2e_backend.base_url,
        "POST",
        f"/api/courses/{cid}/mode/switch",
        {"user_id": "guest_01", "to_mode": "express"},
    )
    assert st == 200
    st_g, graph = _api_request_json(e2e_backend.base_url, "GET", f"/api/courses/{cid}/graph?user_id=guest_01")
    assert st_g == 200
    all_ids = [n["id"] for n in graph.get("nodes") or []]
    st_l, _ = _api_request_json(
        e2e_backend.base_url,
        "POST",
        f"/api/documents/{doc_id}/concepts/learn",
        {"user_id": "guest_01", "concept_ids": all_ids},
    )
    assert st_l == 200

    # 1. Open Upload Modal in add_to_course mode -> verify inherited Express mode badge
    card = browser_page.locator("article").filter(has_text=seed["course_title"]).first
    card.get_by_role("button", name=re.compile(r"(Thêm file|Add file)", re.IGNORECASE)).first.click()
    inh_badge = browser_page.locator('[data-testid="upload-inherited-mode-badge"]').first
    inh_badge.wait_for(state="visible", timeout=10000)
    assert any(k in (inh_badge.inner_text() or "").lower() for k in ("express", "cấp tốc"))

    doc2_path = tmp_path / "chapter2_extension.md"
    doc2_path.write_text(
        "# Chapter 2: Singular Values\n"
        "## Section 2.1: SVD\n"
        "Every real matrix admits a singular value decomposition A = U Sigma V^T.\n",
        encoding="utf-8",
    )
    browser_page.locator('input[type="file"]').first.set_input_files(str(doc2_path))
    browser_page.locator('[data-testid="upload-submit-btn"]').first.click()

    # Wait modal closes & enter the course
    browser_page.locator('[data-testid="upload-inherited-mode-badge"]').wait_for(state="hidden", timeout=15000)
    _enter_course_by_title(browser_page, seed["course_title"])

    # 2. Enable Project mid-stream via toggle button -> pick suggestion -> Chapter 1 auto-ticked!
    toggle_btn = browser_page.locator('[data-testid="course-project-toggle-btn"]').first
    toggle_btn.wait_for(state="visible", timeout=10000)
    toggle_btn.click()

    _ensure_project_panel_open(browser_page)
    browser_page.locator('[data-testid="project-suggestion-0"]').first.wait_for(state="visible", timeout=10000)
    browser_page.locator('[data-testid="project-suggestion-0"]').first.click()

    ms0 = browser_page.locator('[data-testid="project-milestone-item-0"]').first
    ms1 = browser_page.locator('[data-testid="project-milestone-item-1"]').first
    ms0.wait_for(state="visible", timeout=10000)
    ms1.wait_for(state="visible", timeout=10000)
    _wait_for(
        lambda: "completed" in (ms0.get_attribute("data-status") or "")
        or "hoàn thành" in (ms0.inner_text() or "").lower()
        or "✓" in (ms0.inner_text() or ""),
        timeout_s=8.0,
        desc="Chapter 1 milestone auto-ticked completed",
        page=browser_page,
    )

    # 3. Toggle Project OFF -> frozen badge appears (non-destructive) -> toggle ON restores intact
    toggle_btn.click()
    browser_page.locator('[data-testid="project-frozen-badge"]').first.wait_for(state="visible", timeout=10000)
    toggle_btn.click()
    browser_page.locator('[data-testid="project-frozen-badge"]').wait_for(state="hidden", timeout=8000)
    ms0.wait_for(state="visible", timeout=8000)
    ms1.wait_for(state="visible", timeout=8000)

    assert console_errors == []
    assert page_errors == []


# ==============================================================================
# Scenario 4 (R2): 2-Tier Whiteboard Style (STEM/Code vs Humanities/Law/Econ)
# ==============================================================================


def test_t4_s2_04_two_tier_whiteboard_style_stem_vs_humanities_law_econ(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> None:
    _, recv_frames, console_errors, page_errors = _open_seeded_workspace(
        browser_page, e2e_frontend, e2e_backend
    )
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]
    board = browser_page.locator('[data-testid="chalkboard-container"]').first
    board.wait_for(state="visible", timeout=10000)

    # Part A: STEM / CS mode -> write_eq + plot_math rendered on Chalkboard
    disc_select = browser_page.locator('[data-testid="course-discipline-select"]').first
    disc_select.wait_for(state="visible", timeout=10000)
    disc_select.select_option("stem_theoretical")
    _wait_for(
        lambda: _api_request_json(e2e_backend.base_url, "GET", f"/api/courses/{cid}/mode")[1]["mode_state"][
            "discipline_profile"
        ]["category"]
        == "stem_theoretical",
        timeout_s=8.0,
        desc="discipline == stem_theoretical",
        page=browser_page,
    )

    e2e_backend.reset_llm()
    recv_idx = len(recv_frames)
    _send_tutor_message(browser_page, "Biểu diễn công thức và đồ thị trị riêng")
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx, page=browser_page)

    _wait_for(
        lambda: board.locator(".katex").count() >= 1 and board.locator("svg").count() >= 1,
        timeout_s=10.0,
        desc="STEM KaTeX equation + MathPlot SVG rendered",
        page=browser_page,
    )

    # Part B: Override to Humanities / Law -> diagram_flow + pin_excerpt + note rendered
    disc_select.select_option("humanities_law")
    _wait_for(
        lambda: _api_request_json(e2e_backend.base_url, "GET", f"/api/courses/{cid}/mode")[1]["mode_state"][
            "discipline_profile"
        ]["category"]
        == "humanities_law",
        timeout_s=8.0,
        desc="discipline == humanities_law",
        page=browser_page,
    )

    e2e_backend.reset_llm()
    recv_idx2 = len(recv_frames)
    _send_tutor_message(browser_page, "Phân tích sơ đồ lập luận, trích dẫn đối chiếu và phản biện")
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx2, page=browser_page)

    board.get_by_text("Luận điểm chính", exact=False).first.wait_for(state="visible", timeout=10000)
    board.get_by_text("Trích dẫn đối chiếu", exact=False).first.wait_for(state="visible", timeout=10000)
    board.get_by_text("Tình huống phản biện", exact=False).first.wait_for(state="visible", timeout=10000)

    prompts = "\n".join(e2e_backend.get_recorded_prompts()).lower()
    assert "humanities_law" in prompts
    assert console_errors == []
    assert page_errors == []


# ==============================================================================
# Scenario 5 (R4): Tutor UI Action Bus Course Switching + UIActionUndoBar Rollback
# ==============================================================================


def test_t4_s2_05_tutor_ui_action_bus_course_switching_and_undo_bar_rollback(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> None:
    sent_frames, recv_frames, console_errors, page_errors = _open_seeded_workspace(
        browser_page, e2e_frontend, e2e_backend
    )
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]

    # Record initial backend course state
    _, before_mode = _api_request_json(e2e_backend.base_url, "GET", f"/api/courses/{cid}/mode?user_id=guest_01")
    _, before_proj = _api_request_json(e2e_backend.base_url, "GET", f"/api/courses/{cid}/project?user_id=guest_01")
    init_depth = before_mode["mode_state"]["depth_mode"]
    init_disc = before_mode["mode_state"]["discipline_override"]
    init_proj_enabled = before_proj["enabled"]

    target_depth = "express" if init_depth == "deep" else "deep"
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        "Thầy đã chuyển đổi thiết lập cấp môn học cho em. "
        f'[[UI_ACTION:{{"op":"set_depth_mode","params":{{"depth_mode":"{target_depth}","course_id":"{cid}"}},"label":"Đổi độ sâu","reason":"Theo yêu cầu"}}]] '
        f'[[UI_ACTION:{{"op":"set_course_discipline","params":{{"category":"economics_finance","course_id":"{cid}"}},"label":"Đổi ngành Kinh tế","reason":"Phân tích vĩ mô"}}]] '
        f'[[UI_ACTION:{{"op":"set_course_project","params":{{"enabled":true,"selection_mode":"custom","custom_title":"Macro Shock Study","course_id":"{cid}"}},"label":"Bật Project Macro","reason":"Thực hành"}}]]'
    )

    recv_idx = len(recv_frames)
    _send_tutor_message(browser_page, "Chuyển sang Cấp tốc, ngành Kinh tế và bật Project Macro Shock Study")
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx, page=browser_page)

    # Verify backend & DOM updated immediately
    _wait_for(
        lambda: _api_request_json(e2e_backend.base_url, "GET", f"/api/courses/{cid}/mode?user_id=guest_01")[1][
            "mode_state"
        ]["depth_mode"]
        == target_depth,
        timeout_s=8.0,
        desc="backend depth_mode updated",
        page=browser_page,
    )
    _wait_for(
        lambda: _api_request_json(e2e_backend.base_url, "GET", f"/api/courses/{cid}/mode?user_id=guest_01")[1][
            "mode_state"
        ]["discipline_profile"]["category"]
        == "economics_finance",
        timeout_s=8.0,
        desc="backend discipline updated",
        page=browser_page,
    )
    _wait_for(
        lambda: _api_request_json(e2e_backend.base_url, "GET", f"/api/courses/{cid}/project?user_id=guest_01")[1][
            "enabled"
        ]
        is True,
        timeout_s=8.0,
        desc="backend project enabled",
        page=browser_page,
    )

    undo_bar = browser_page.locator('[data-testid="ui-action-undo-bar"]').first
    undo_bar.wait_for(state="visible", timeout=8000)

    _wait_for(
        lambda: sum(
            1
            for f in sent_frames
            if f.get("type") == "UI_ACTION_RESULT" and (f.get("payload") or {}).get("status") == "applied"
        )
        >= 3,
        timeout_s=8.0,
        desc="3 UI_ACTION_RESULT applied frames",
        page=browser_page,
    )

    # Click 1-tap Undo until stack reverts back to initial client + server state
    undo_btn = browser_page.locator('[data-testid="ui-action-undo-btn"]').first
    for _ in range(5):
        if not undo_bar.is_visible():
            break
        undo_btn.click()
        browser_page.wait_for_timeout(200)

    _wait_for(
        lambda: _api_request_json(e2e_backend.base_url, "GET", f"/api/courses/{cid}/mode?user_id=guest_01")[1][
            "mode_state"
        ]["depth_mode"]
        == init_depth,
        timeout_s=8.0,
        desc="server depth_mode rolled back",
        page=browser_page,
    )
    _wait_for(
        lambda: _api_request_json(e2e_backend.base_url, "GET", f"/api/courses/{cid}/mode?user_id=guest_01")[1][
            "mode_state"
        ]["discipline_override"]
        == init_disc,
        timeout_s=8.0,
        desc="server discipline_override rolled back",
        page=browser_page,
    )
    _wait_for(
        lambda: _api_request_json(e2e_backend.base_url, "GET", f"/api/courses/{cid}/project?user_id=guest_01")[1][
            "enabled"
        ]
        == init_proj_enabled,
        timeout_s=8.0,
        desc="server project_enabled rolled back",
        page=browser_page,
    )
    assert any(
        f.get("type") == "UI_ACTION_RESULT" and (f.get("payload") or {}).get("status") == "undone"
        for f in sent_frames
    )
    assert console_errors == []
    assert page_errors == []


# ==============================================================================
# Scenario 6 (R1–R4 + Boundary): Full End-to-End Stage 2 Journey, Stage 3 Studio & Stage 4 404
# ==============================================================================


def test_t4_s2_06_full_stage2_journey_stage3_mounted_and_stage4_404(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
    tmp_path: Path,
) -> None:
    _, recv_frames, console_errors, page_errors = _open_hub(browser_page, e2e_frontend)

    course_doc = tmp_path / "full_stage2_journey.md"
    course_doc.write_text(
        "# Chapter 1: OLS Regression\n"
        "## Section 1.1: Gauss-Markov\n"
        "OLS estimators are BLUE under Gauss-Markov assumptions.\n\n"
        "# Chapter 2: Instrumental Variables\n"
        "## Section 2.1: 2SLS\n"
        "Two-stage least squares addresses endogeneity bias.\n",
        encoding="utf-8",
    )
    browser_page.get_by_role("button", name=re.compile(r"(Tạo môn học|New course)", re.IGNORECASE)).first.click()
    browser_page.locator('[data-testid="upload-depth-express"]').first.click()
    browser_page.locator('input[type="file"]').first.set_input_files(str(course_doc))
    browser_page.locator('[data-testid="upload-submit-btn"]').first.click()

    _enter_course_by_title(browser_page, "full stage2 journey")

    # Wait for background completion badge
    bg_badge = browser_page.locator('[data-testid="bg-extraction-status-badge"]').first
    bg_badge.wait_for(state="visible", timeout=15000)
    _wait_for(
        lambda: any(
            kw in (bg_badge.inner_text() or "").lower()
            for kw in ("ready", "sẵn sàng", "100%", "completed", "hoàn tất")
        )
        or (bg_badge.get_attribute("data-status") == "completed"),
        timeout_s=15.0,
        desc="bg badge ready",
        page=browser_page,
    )

    # 1-tap discipline override -> mid-stream Project enable -> 0s switch Deep -> Tutor UI_ACTION + Undo
    browser_page.locator('[data-testid="course-discipline-select"]').first.select_option("economics_finance")
    browser_page.locator('[data-testid="course-project-toggle-btn"]').first.click()
    _ensure_project_panel_open(browser_page)
    browser_page.locator('[data-testid="project-suggestion-0"]').first.wait_for(state="visible", timeout=10000)
    browser_page.locator('[data-testid="project-suggestion-0"]').first.click()

    _click_depth_mode(browser_page, "deep")

    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        '[[UI_ACTION:{"op":"set_depth_mode","params":{"depth_mode":"express"},"label":"Thử Express"}]] Đã đổi thử.'
    )
    recv_idx = len(recv_frames)
    _send_tutor_message(browser_page, "Chuyển thử sang Express")
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx, page=browser_page)

    undo_bar = browser_page.locator('[data-testid="ui-action-undo-bar"]').first
    undo_bar.wait_for(state="visible", timeout=8000)
    browser_page.locator('[data-testid="ui-action-undo-btn"]').first.click()

    # Stage 3 Project Studio UI & API mounted + Stage 4 negative boundary strictly 404
    omni_proj_tab = browser_page.locator('[data-testid="omni-tab-project"]').first
    omni_proj_tab.wait_for(state="visible", timeout=10000)
    open_studio_btn = browser_page.locator('[data-testid="open-project-studio-btn"]').first
    if open_studio_btn.count() > 0 and open_studio_btn.is_visible():
        open_studio_btn.click()
    else:
        omni_proj_tab.click()
    browser_page.locator('[data-testid="project-studio-panel"]').first.wait_for(state="visible", timeout=10000)

    st_s3_missing, _ = _api_request_json(e2e_backend.base_url, "GET", "/api/project-studio/workspaces")
    assert st_s3_missing == 400
    st_courses, courses_data = _api_request_json(e2e_backend.base_url, "GET", "/api/courses")
    assert st_courses == 200
    matched_course = next(
        c for c in (courses_data.get("courses") or []) if "full stage2 journey" in str(c.get("title") or "").lower()
    )
    st_s3_ok, ws_payload = _api_request_json(
        e2e_backend.base_url,
        "GET",
        f"/api/project-studio/workspaces?course_id={matched_course['course_id']}&user_id=guest_01",
    )
    assert st_s3_ok == 200
    assert isinstance(ws_payload.get("workspace"), dict)

    st_s4, _ = _api_request_json(e2e_backend.base_url, "GET", "/api/code-workbench/sessions")
    assert st_s4 == 404

    assert console_errors == []
    assert page_errors == []
