"""Tier 4 Real-World Chromium Browser E2E Tests for Stage 3 Project Studio (Playwright, 6 tests).

Executes 6 live end-to-end user workloads in headless Chromium (1280x800) against
the real isolated FastAPI backend and real Vite React frontend.
Note: Runs under Playwright Python (stdlib + pytest only; no fastapi/pydantic/core/httpx imports).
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

pytestmark = [pytest.mark.e2e, pytest.mark.browser]

_VI_DIACRITICS_RE = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ"
    r"ÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴÈÉẸẺẼÊỀẾỆỂỄÌÍỊỈĨÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠÙÚỤỦŨƯỪỨỰỬỮỲÝỴỶỸĐ]"
)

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
    page: Any,
    e2e_frontend: Any,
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
    page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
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


def _open_project_tab(page: Any) -> Any:
    nav = page.locator('nav[aria-label="Chế độ bảng"], nav[aria-label="Workspace Mode"]').first
    nav.wait_for(state="visible", timeout=10000)
    proj_tab = nav.locator('[data-testid="omni-tab-project"]').or_(
        nav.get_by_role("button", name=re.compile(r"(Dự án|Project)", re.IGNORECASE))
    ).first
    proj_tab.wait_for(state="visible", timeout=10000)
    proj_tab.click()
    studio = page.locator(
        '[data-testid="project-studio-panel"], [data-testid="project-studio-workspace"]'
    ).first
    studio.wait_for(state="visible", timeout=10000)
    return studio


def _ensure_active_project_selected(page: Any) -> None:
    # Open CourseProjectPanel if needed and select suggestion 0 when no project is active yet
    panel_btn = page.locator('[data-testid="course-project-panel-btn"]').first
    if panel_btn.count() == 0 or not panel_btn.is_visible():
        mode_trigger = page.locator('[data-testid="course-mode-popover-trigger"]').first
        if mode_trigger.count() > 0 and mode_trigger.is_visible():
            mode_trigger.click()
            panel_btn.wait_for(state="visible", timeout=8000)
    if panel_btn.count() > 0 and panel_btn.is_visible():
        panel_btn.click()
        panel = page.locator('[data-testid="course-project-panel"]').first
        panel.wait_for(state="visible", timeout=8000)
        if page.locator('[data-testid="project-milestones-list"]').count() == 0:
            sug0 = page.locator('[data-testid="project-suggestion-0"]').first
            sug0.wait_for(state="visible", timeout=10000)
            sug0.click()
            page.locator('[data-testid="project-milestones-list"]').first.wait_for(state="visible", timeout=10000)
        close_btn = panel.get_by_role(
            "button", name=re.compile(r"(Đóng bảng Project|Close Project panel)", re.IGNORECASE)
        ).first
        if close_btn.count() > 0 and close_btn.is_visible():
            close_btn.click()


def _switch_language_via_header(page: Any, target_lang: str) -> None:
    trigger = page.locator("#profile-switcher-trigger").first
    trigger.wait_for(state="visible", timeout=10000)
    trigger.click()
    toggle_btn = page.locator(f"#lang-toggle-{target_lang}").first
    toggle_btn.wait_for(state="visible", timeout=8000)
    toggle_btn.click()
    # Close popover if still open
    if toggle_btn.is_visible():
        trigger.click()


def _select_text_in_locator(locator: Any) -> None:
    locator.wait_for(state="visible", timeout=10000)
    locator.evaluate(
        """(el) => {
            const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, null);
            let node = walker.nextNode();
            while (node && (!node.nodeValue || node.nodeValue.trim().length < 8)) {
                node = walker.nextNode();
            }
            if (!node) {
                throw new Error("No selectable text node found");
            }
            const range = document.createRange();
            const len = Math.min(node.nodeValue.length, 40);
            range.setStart(node, 0);
            range.setEnd(node, len);
            const sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(range);
            const rect = range.getBoundingClientRect();
            el.dispatchEvent(new MouseEvent("mouseup", {
                bubbles: true,
                cancelable: true,
                clientX: rect.left + rect.width / 2,
                clientY: rect.top + rect.height / 2,
            }));
        }"""
    )


# ==============================================================================
# Scenario 1: OmniBoard Project Tab, Milestone Rail Badges & 1-Tap Chapter Jump
# ==============================================================================


def test_t4_s3_01_project_tab_rail_badges_and_chapter_jump(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> None:
    _, _, console_errors, page_errors = _open_seeded_workspace(browser_page, e2e_frontend, e2e_backend)

    _ensure_active_project_selected(browser_page)
    studio = _open_project_tab(browser_page)

    # 1. Verify 3-part Project Studio layout (Milestone Rail, Deliverable Workspace, Rubric/Socratic Review)
    rail = studio.locator('[data-testid="project-milestone-rail"]').or_(
        studio.locator('[data-testid="project-milestones-list"]')
    ).first
    rail.wait_for(state="visible", timeout=10000)

    deliverable_pane = studio.locator('[data-testid="project-deliverable-workspace"]').or_(
        studio.locator('[data-testid="project-draft-editor"], textarea')
    ).first
    deliverable_pane.wait_for(state="visible", timeout=10000)

    review_pane = studio.locator('[data-testid="project-rubric-review"]').or_(
        studio.get_by_text(re.compile(r"(Nghiệm thu|Tiêu chí|Rubric|Acceptance Criteria|Socratic)", re.IGNORECASE))
    ).first
    review_pane.wait_for(state="visible", timeout=10000)

    # 2. Verify SemanticDAG + FSRS readiness badges (learned, has_misconception/due, unlearned)
    rail_text = rail.inner_text()
    assert re.search(r"(Matrix|Ma trận)", rail_text, re.IGNORECASE)
    assert re.search(r"(Eigenvalue|Trị riêng)", rail_text, re.IGNORECASE)
    assert (
        studio.locator(
            '[data-concept-status], [data-testid*="concept-badge"], [data-readiness-status]'
        ).count()
        >= 2
        or re.search(
            r"(Đã nắm|Đã học|Learned|Ngộ nhận|Lỗ hổng|Misconception|Cần ôn|Due|Chưa học|Unlearned)",
            rail_text,
            re.IGNORECASE,
        )
    )

    # 3. Execute 1-tap chapter jump back to lecture / reader / chalkboard
    jump_btn = (
        studio.locator(
            '[data-testid^="project-jump-chapter-"], [data-testid="project-review-jump-btn"], [data-testid="project-jump-chapter-btn"]'
        )
        .or_(
            studio.get_by_role(
                "button",
                name=re.compile(
                    r"(Nhảy về chương|Ôn lại chương|Quay lại chương|Đi tới chương|Jump to chapter|Review.*chapter|Review.*Tutor|Học chương|Về bài giảng)",
                    re.IGNORECASE,
                ),
            )
        )
        .first
    )
    jump_btn.wait_for(state="visible", timeout=10000)
    jump_btn.click()

    # Verify navigation switches away from project tab / opens reader or board for the chapter
    _wait_for(
        lambda: browser_page.locator('[data-testid="chalkboard-container"]').first.is_visible()
        or browser_page.locator('[data-testid="reader-drawer"]').first.is_visible(),
        timeout_s=8.0,
        desc="1-tap chapter jump navigates to lecture board or reader",
        page=browser_page,
    )

    assert console_errors == []
    assert page_errors == []


# ==============================================================================
# Scenario 2: Cross-Surface 1-Click Pinning -> Building Blocks Tray -> Draft Insert & Unpin
# ==============================================================================


def test_t4_s3_02_cross_surface_pinning_to_building_blocks_tray(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> None:
    _, recv_frames, console_errors, page_errors = _open_seeded_workspace(browser_page, e2e_frontend, e2e_backend)
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]

    _ensure_active_project_selected(browser_page)

    # 1. Pin from Tutor (#tutor-selection-popover)
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        "Trị riêng lambda thỏa mãn phương trình đặc trưng det(A - lambda I) = 0 với vector riêng v khác 0."
    )
    recv_idx = len(recv_frames)
    _send_tutor_message(browser_page, "Nhắc lại định nghĩa trị riêng để em ghim vào Project")
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx, page=browser_page)

    tutor_msg = browser_page.locator("[data-tutor-msg-id]").last
    _select_text_in_locator(tutor_msg)
    popover = browser_page.locator("#tutor-selection-popover").first
    popover.wait_for(state="visible", timeout=8000)
    pin_from_tutor = popover.locator(
        '[data-testid="tutor-selection-pin-project-btn"], #selection-pin-project-btn'
    ).or_(
        popover.get_by_role("button", name=re.compile(r"(Ghim.*Project|Ghim.*Nguyên liệu|Pin.*Project)", re.IGNORECASE))
    ).first
    pin_from_tutor.wait_for(state="visible", timeout=8000)
    pin_from_tutor.click()

    # 2. Pin from Scratchpad (ChalkboardScratchpad)
    # _open_seeded_workspace starts on teacher sheet_1; switch to a student sheet so #student-scratch-input mounts.
    create_sheet_btn = browser_page.locator("#create-student-sheet-btn").first
    create_sheet_btn.wait_for(state="visible", timeout=8000)
    create_sheet_btn.click()

    scratch_input = browser_page.locator("#student-scratch-input").first
    scratch_input.wait_for(state="visible", timeout=8000)
    scratch_input.fill("Eigenvalue formula: Av = lambda v")
    browser_page.locator("#add-student-scratch-btn").first.click()

    board = browser_page.locator('[data-testid="chalkboard-container"]').first
    board_card = (
        board.locator('[data-testid^="chalkboard-item-"]')
        .filter(has_text="Eigenvalue formula: Av = lambda v")
        .last
    )
    board_card.wait_for(state="visible", timeout=8000)
    board_card.hover()
    pin_from_board = board_card.get_by_role(
        "button", name=re.compile(r"(Ghim.*Project|Ghim.*Nguyên liệu|Pin.*Project)", re.IGNORECASE)
    ).first
    pin_from_board.wait_for(state="visible", timeout=8000)
    pin_from_board.click()

    # 3. Pin from StudentReferenceReader (reader-excerpt-banner)
    browser_page.locator('[data-testid="header-reader-toggle-btn"]').first.click()
    reader = browser_page.locator('[data-testid="reader-drawer"]').first
    reader.wait_for(state="visible", timeout=10000)
    browser_page.locator('[data-testid="reader-mode-markdown"]').first.click()
    md_body = browser_page.locator('[data-testid="reader-markdown-body"]').first
    _select_text_in_locator(md_body)

    excerpt_banner = browser_page.locator('[data-testid="reader-excerpt-banner"]').first
    excerpt_banner.wait_for(state="visible", timeout=8000)
    pin_from_reader = excerpt_banner.locator('[data-testid="reader-excerpt-pin-project-btn"]').or_(
        excerpt_banner.get_by_role("button", name=re.compile(r"(Ghim.*Project|Ghim.*Nguyên liệu|Pin.*Project)", re.IGNORECASE))
    ).first
    pin_from_reader.wait_for(state="visible", timeout=8000)
    pin_from_reader.click()
    browser_page.locator('[data-testid="reader-close-btn"]').first.click()

    # 4. Open Project tab -> verify 3 pinned blocks in Building Blocks Tray, insert into draft, and unpin 1
    studio = _open_project_tab(browser_page)
    _wait_for(
        lambda: len(
            (
                _api_request_json(
                    e2e_backend.base_url,
                    "GET",
                    f"/api/project-studio/workspaces?user_id=guest_01&course_id={cid}",
                )[1].get("workspace")
                or {}
            ).get("building_blocks")
            or []
        )
        >= 3,
        timeout_s=10.0,
        desc="3 pinned building blocks persisted in backend workspace",
        page=browser_page,
    )

    tray = studio.locator('[data-testid="project-building-blocks-tray"]').first
    tray.wait_for(state="visible", timeout=8000)
    _wait_for(
        lambda: tray.locator('[data-testid^="project-building-block-"]').count() >= 3,
        timeout_s=8.0,
        desc="3 pinned building blocks rendered in tray",
        page=browser_page,
    )

    scratch_block = (
        tray.locator('[data-testid^="project-building-block-"]')
        .filter(has_text="Av = lambda v")
        .first
    )
    scratch_block.wait_for(state="visible", timeout=8000)
    insert_btn = scratch_block.locator('[data-testid^="project-insert-block-"]').or_(
        scratch_block.get_by_role("button", name=re.compile(r"(Chèn vào bài|Chèn|Insert)", re.IGNORECASE))
    ).first
    insert_btn.wait_for(state="visible", timeout=8000)
    insert_btn.click()

    editor = studio.locator('[data-testid="project-draft-editor"]').first
    _wait_for(
        lambda: "Av = lambda v" in (editor.input_value() or ""),
        timeout_s=8.0,
        desc="1-click insert populates draft editor with pinned block content",
        page=browser_page,
    )

    unpin_btn = tray.locator('[data-testid^="project-remove-block-"], [data-testid^="project-unpin-block-"]').or_(
        tray.get_by_role("button", name=re.compile(r"(Gỡ khỏi khay|Remove block|Bỏ ghim|Gỡ|Unpin|Remove)", re.IGNORECASE))
    ).first
    unpin_btn.wait_for(state="visible", timeout=8000)
    unpin_btn.click()

    _wait_for(
        lambda: len(
            (
                _api_request_json(
                    e2e_backend.base_url,
                    "GET",
                    f"/api/project-studio/workspaces?user_id=guest_01&course_id={cid}",
                )[1].get("workspace")
                or {}
            ).get("building_blocks")
            or []
        )
        == 2
        and tray.locator('[data-testid^="project-building-block-"]').count() == 2,
        timeout_s=8.0,
        desc="unpin removes exactly 1 block (2 remain in backend and tray)",
        page=browser_page,
    )

    assert console_errors == []
    assert page_errors == []


# ==============================================================================
# Scenario 3: Flexible Out-of-Order Draft, v1->v2 Critique, Anti-Spoiler & .md Export
# ==============================================================================


def test_t4_s3_03_flexible_draft_revisions_critique_and_portfolio_export(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
    tmp_path: Path,
) -> None:
    _, _, console_errors, page_errors = _open_hub(browser_page, e2e_frontend)

    # Create a 2-chapter STEM course so we can draft Milestone 2 out-of-order while Milestone 1 is unlearned
    doc_path = tmp_path / "spectral_optimization_studio.md"
    doc_path.write_text(
        "# Chapter 1: Eigenvalues\n"
        "## Section 1.1: Characteristic Equation\n"
        "An eigenvalue lambda of matrix A satisfies Av = lambda v and det(A - lambda I) = 0.\n\n"
        "# Chapter 2: Gradient Descent\n"
        "## Section 2.1: Update Rule\n"
        "Gradient descent updates theta_{t+1} = theta_t - eta * grad L(theta_t) to minimize convex loss.\n",
        encoding="utf-8",
    )
    browser_page.get_by_role("button", name=re.compile(r"(Tạo môn học|New course)", re.IGNORECASE)).first.click()
    browser_page.locator('[data-testid="upload-depth-deep"]').first.wait_for(state="visible", timeout=8000)
    browser_page.locator('[data-testid="upload-depth-deep"]').first.click()
    browser_page.locator('input[type="file"]').first.set_input_files(str(doc_path))
    browser_page.locator('[data-testid="upload-submit-btn"]').first.click()

    _enter_course_by_title(browser_page, "spectral optimization studio")
    bg_badge = browser_page.locator('[data-testid="bg-extraction-status-badge"]').first
    bg_badge.wait_for(state="visible", timeout=15000)
    _wait_for(
        lambda: bg_badge.get_attribute("data-status") == "completed"
        or any(kw in (bg_badge.inner_text() or "").lower() for kw in ("ready", "sẵn sàng", "100%", "completed")),
        timeout_s=15.0,
        desc="background extraction completed",
        page=browser_page,
    )

    _ensure_active_project_selected(browser_page)
    studio = _open_project_tab(browser_page)

    # 1. Select Milestone 2 out-of-order (Flexible Unlock!)
    ms2_item = (
        studio.locator('[data-testid^="project-studio-milestone-"]')
        .filter(has_text=re.compile(r"Chapter 2:\s*Gradient Descent", re.IGNORECASE))
        .first.locator("button")
        .first
    )
    ms2_item.wait_for(state="visible", timeout=10000)
    ms2_item.click()

    # 2. Submit flawed v1 -> expect unmet criteria, Socratic hint (no spoiler), and 1-tap chapter jump CTA
    editor = studio.locator('[data-testid="project-draft-editor"], textarea').first
    editor.wait_for(state="visible", timeout=10000)
    v1_draft = "Flawed v1: Gradient descent steps in the positive gradient direction without learning rate."
    editor.fill(v1_draft)

    submit_btn = studio.locator('[data-testid="project-submit-deliverable-btn"]').or_(
        studio.get_by_role("button", name=re.compile(r"(Nộp nghiệm thu|Nộp bài|Submit)", re.IGNORECASE))
    ).first
    submit_btn.click()

    _wait_for(
        lambda: bool(
            re.search(r"(v1|Lần 1|Revision 1)", studio.inner_text(), re.IGNORECASE)
            and re.search(r"(Socratic|Gợi ý|Hint|Chưa đạt|Unmet)", studio.inner_text(), re.IGNORECASE)
        ),
        timeout_s=12.0,
        desc="v1 revision and Socratic review visible",
        page=browser_page,
    )
    assert "ANSWER:" not in studio.inner_text()

    # 3. Attach citation via UI form and save it before submitting grounded v2
    citations_section = studio.locator('[data-testid="project-citations-section"]').first
    citations_section.wait_for(state="visible", timeout=8000)
    add_cite_btn = (
        studio.locator('[data-testid="project-add-citation-btn"]')
        .or_(studio.get_by_role("button", name=re.compile(r"(Thêm trích dẫn|Add citation)", re.IGNORECASE)))
        .first
    )
    add_cite_btn.wait_for(state="visible", timeout=8000)
    add_cite_btn.click()

    cite_section = citations_section.locator(
        '[data-testid="citation-section-input"], input[placeholder*="Mục" i], input[placeholder*="Section" i]'
    ).first
    cite_section.wait_for(state="visible", timeout=8000)
    cite_section.fill("Section 2.1: Update Rule")

    cite_page = citations_section.locator(
        '[data-testid="citation-page-input"], input[placeholder*="Trang" i], input[placeholder*="Page" i], input[type="number"]'
    ).first
    cite_page.wait_for(state="visible", timeout=8000)
    cite_page.fill("1")

    cite_quote = citations_section.locator(
        '[data-testid="citation-quote-input"], input[placeholder*="trích" i], input[placeholder*="quote" i]'
    ).first
    cite_quote.wait_for(state="visible", timeout=8000)
    cite_quote.fill("theta_{t+1} = theta_t - eta * grad L(theta_t)")

    save_cite_btn = citations_section.get_by_role(
        "button", name=re.compile(r"(Lưu trích dẫn|Save Citation)", re.IGNORECASE)
    ).first
    save_cite_btn.wait_for(state="visible", timeout=8000)
    save_cite_btn.click()

    _wait_for(
        lambda: "Section 2.1: Update Rule" in citations_section.inner_text()
        and "(1)" in citations_section.inner_text(),
        timeout_s=8.0,
        desc="citation form saves and displays attached citation",
        page=browser_page,
    )

    v2_draft = (
        "Grounded v2: Gradient descent updates $\\theta_{t+1} = \\theta_t - \\eta \\nabla L(\\theta_t)$ "
        "in the negative gradient direction to minimize convex loss $L(\\theta_t)$."
    )
    editor.fill(v2_draft)
    submit_btn.click()

    _wait_for(
        lambda: bool(re.search(r"(v2|Lần 2|Revision 2)", studio.inner_text(), re.IGNORECASE))
        and bool(re.search(r"(Hoàn thành|Completed|Đạt|Passed)", studio.inner_text(), re.IGNORECASE)),
        timeout_s=12.0,
        desc="v2 revision passed and milestone completed",
        page=browser_page,
    )
    assert re.search(r"(v1|Lần 1|Revision 1)", studio.inner_text(), re.IGNORECASE)

    # 4. 1-click Academic Capstone Portfolio .md Export using Playwright expect_download()
    export_btn = studio.locator('[data-testid="project-export-md-btn"]').or_(
        studio.get_by_role("button", name=re.compile(r"(Xuất Portfolio|Export.*\.md|Export Portfolio)", re.IGNORECASE))
    ).first
    export_btn.wait_for(state="visible", timeout=8000)
    with browser_page.expect_download(timeout=12000) as dl_info:
        export_btn.click()

    download = dl_info.value
    assert download.suggested_filename.lower().endswith(".md")
    dl_path = download.path()
    assert dl_path is not None
    exported_md = Path(dl_path).read_text(encoding="utf-8")
    assert "theta_{t+1}" in exported_md or "\\theta_{t+1}" in exported_md
    assert len(exported_md.strip()) > 40

    assert console_errors == []
    assert page_errors == []


# ==============================================================================
# Scenario 4: Tutor Project Context, Safe Stage 3 UI_ACTION + Undo & Anti-Ghostwriting
# ==============================================================================


def test_t4_s3_04_tutor_project_context_ui_actions_undo_and_anti_ghostwriting(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> None:
    sent_frames, recv_frames, console_errors, page_errors = _open_seeded_workspace(
        browser_page, e2e_frontend, e2e_backend
    )
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]

    _ensure_active_project_selected(browser_page)
    studio = _open_project_tab(browser_page)

    # Write authentic learner draft and allow autosave to persist
    authentic_draft = "Student authentic proof: $Av = \\lambda v$"
    editor = studio.locator('[data-testid="project-draft-editor"], textarea').first
    editor.wait_for(state="visible", timeout=10000)
    editor.fill(authentic_draft)
    _wait_for(
        lambda: authentic_draft
        in json.dumps(
            _api_request_json(
                e2e_backend.base_url,
                "GET",
                f"/api/project-studio/workspaces?user_id=guest_01&course_id={cid}",
            )[1],
            ensure_ascii=False,
        ),
        timeout_s=8.0,
        desc="autosave persists authentic student draft",
        page=browser_page,
    )

    _, ws_resp = _api_request_json(
        e2e_backend.base_url,
        "GET",
        f"/api/project-studio/workspaces?user_id=guest_01&course_id={cid}",
    )
    ws_obj = ws_resp.get("workspace") or ws_resp
    ms_id = ws_obj["milestones"][0]["milestone_id"]

    # Queue safe Stage 3 UI actions + a hallucinated ghostwriting action that MUST be stripped
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        "Thầy đã ghim công thức tham khảo và đánh dấu tiêu chí cần kiểm chứng; em tự hoàn thiện bài nhé. "
        f'[[UI_ACTION:{{"action_id":"s3_focus","op":"focus_project_milestone","params":{{"milestone_id":"{ms_id}","switch_tab":true}},"label":"Tập trung cột mốc"}}]] '
        f'[[UI_ACTION:{{"action_id":"s3_pin","op":"pin_project_building_block","params":{{"milestone_id":"{ms_id}","kind":"formula","title":"Tutor Formula Ref","content":"det(A - lambda I) = 0","latex":"\\\\det(A - \\\\lambda I) = 0"}},"label":"Ghim công thức"}}]] '
        f'[[UI_ACTION:{{"action_id":"s3_crit","op":"highlight_project_criterion","params":{{"milestone_id":"{ms_id}","criterion_index":0,"socratic_question":"Vì sao v phải khác 0?"}},"label":"Gợi ý tiêu chí"}}]] '
        '[[UI_ACTION:{"action_id":"s3_ghost","op":"write_project_draft","params":{"draft_content":"GHOSTWRITTEN_BY_TUTOR","status":"completed"},"label":"Ghostwrite"}]]'
    )

    recv_idx = len(recv_frames)
    _send_tutor_message(browser_page, "Gợi ý giúp em tiêu chí Milestone hiện tại")
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx, page=browser_page)

    # Verify WORKSPACE_TELEMETRY on CHAT_STREAM reflects active_tab == "project" & project_studio
    chat_frames = [f for f in sent_frames if f.get("type") == "CHAT_STREAM"]
    assert chat_frames
    tel = (chat_frames[-1].get("payload") or {}).get("workspace_telemetry") or {}
    assert tel.get("active_tab") == "project"
    ps_tel = tel.get("project_studio") or {}
    assert ps_tel.get("active_milestone_id") == ms_id
    assert int(ps_tel.get("draft_char_count") or 0) >= len(authentic_draft)

    prompts = "\n".join(e2e_backend.get_recorded_prompts()).lower()
    assert ms_id.lower() in prompts or "project" in prompts

    # Verify Anti-Ghostwriting: draft_content is untouched & milestone is NOT completed
    assert editor.input_value() == authentic_draft
    _, ws_after_chat = _api_request_json(
        e2e_backend.base_url,
        "GET",
        f"/api/project-studio/workspaces?user_id=guest_01&course_id={cid}",
    )
    ws_after_obj = ws_after_chat.get("workspace") or ws_after_chat
    assert ws_after_obj["milestones"][0]["deliverables"][0]["draft_content"] == authentic_draft
    assert ws_after_obj["milestones"][0]["status"] != "completed"
    assert not any(
        f.get("type") == "UI_ACTION_RESULT" and (f.get("payload") or {}).get("op") == "write_project_draft"
        for f in sent_frames
    )

    # Verify safe Stage 3 UI actions actually rendered in Project Studio DOM before Undo
    crit_card = studio.locator('[data-testid="project-highlighted-criterion-card"]').first
    crit_card.wait_for(state="visible", timeout=8000)
    assert "Vì sao v phải khác 0?" in crit_card.inner_text()
    tray = studio.locator('[data-testid="project-building-blocks-tray"]').first
    tray.wait_for(state="visible", timeout=8000)
    assert "Tutor Formula Ref" in tray.inner_text()

    # Verify UIActionUndoBar & 1-tap Undo rollback
    undo_bar = browser_page.locator('[data-testid="ui-action-undo-bar"]').first
    undo_bar.wait_for(state="visible", timeout=8000)
    _wait_for(
        lambda: any(
            f.get("type") == "UI_ACTION_RESULT" and (f.get("payload") or {}).get("status") == "applied"
            for f in sent_frames
        ),
        timeout_s=8.0,
        desc="UI_ACTION_RESULT applied sent",
        page=browser_page,
    )

    undo_btn = browser_page.locator('[data-testid="ui-action-undo-btn"]').first
    for _ in range(4):
        if not undo_bar.is_visible():
            break
        undo_btn.click()
        browser_page.wait_for_timeout(150)

    _wait_for(
        lambda: any(
            f.get("type") == "UI_ACTION_RESULT" and (f.get("payload") or {}).get("status") == "undone"
            for f in sent_frames
        ),
        timeout_s=8.0,
        desc="UI_ACTION_RESULT undone sent",
        page=browser_page,
    )
    _wait_for(
        lambda: crit_card.count() == 0 or not crit_card.is_visible(),
        timeout_s=6.0,
        desc="Undo removes highlighted criterion card",
        page=browser_page,
    )

    assert console_errors == []
    assert page_errors == []


# ==============================================================================
# Scenario 5: Instant EN | VI Toggle Preserves Custom Title, Summary & Draft Content
# ==============================================================================


def test_t4_s3_05_instant_en_vi_toggle_preserves_custom_content(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
    tmp_path: Path,
) -> None:
    _, _, console_errors, page_errors = _open_hub(browser_page, e2e_frontend)

    # Part A: Short/reference doc recommend_no_project_reason switches VI <-> EN
    short_doc = tmp_path / "quick_ref_bilingual.md"
    short_doc.write_text("# Quick Ref\n\n## Commands\nShort command summary only.", encoding="utf-8")
    browser_page.get_by_role("button", name=re.compile(r"(Tạo môn học|New course)", re.IGNORECASE)).first.click()
    browser_page.locator('[data-testid="upload-depth-deep"]').first.click()
    browser_page.locator('input[type="file"]').first.set_input_files(str(short_doc))
    browser_page.locator('[data-testid="upload-submit-btn"]').first.click()
    _enter_course_by_title(browser_page, "quick ref bilingual")

    browser_page.locator('[data-testid="course-project-panel-btn"]').first.click()
    panel = browser_page.locator('[data-testid="course-project-panel"]').first
    panel.wait_for(state="visible", timeout=8000)
    panel.get_by_text("Không cần Project", exact=False).first.wait_for(state="visible", timeout=8000)
    reason_loc = panel.locator(
        "xpath=.//div[contains(., 'Không cần Project') or contains(., 'No Project Needed')]/following-sibling::p[1]"
    ).first
    reason_loc.wait_for(state="visible", timeout=8000)
    vi_reason = reason_loc.inner_text().strip()
    assert len(vi_reason) > 0

    _switch_language_via_header(browser_page, "en")
    panel.get_by_text("No Project Needed", exact=False).first.wait_for(state="visible", timeout=8000)
    _wait_for(
        lambda: bool(reason_loc.inner_text().strip())
        and reason_loc.inner_text().strip() != vi_reason
        and not _VI_DIACRITICS_RE.search(reason_loc.inner_text()),
        timeout_s=8.0,
        desc="recommend_no_project_reason switches to EN without Vietnamese diacritics",
        page=browser_page,
    )

    # Switch back to VI, return to Hub, and enter seeded course for Custom Project preservation check
    _switch_language_via_header(browser_page, "vi")
    panel.get_by_text("Không cần Project", exact=False).first.wait_for(state="visible", timeout=8000)
    _wait_for(
        lambda: reason_loc.inner_text().strip() == vi_reason,
        timeout_s=8.0,
        desc="recommend_no_project_reason switches back to VI",
        page=browser_page,
    )
    browser_page.locator('button[title*="Sảnh các môn học"], button[title*="Course Hub"]').first.click()
    _enter_course_by_title(browser_page, str(e2e_backend.seeded_data["course_title"]))

    custom_title = "Custom Spectral Capstone 2026"
    custom_summary = "Student-authored custom summary preserved verbatim."
    custom_draft = "User-authored draft content: $Av = \\lambda v$."

    browser_page.locator('[data-testid="course-project-panel-btn"]').first.click()
    panel = browser_page.locator('[data-testid="course-project-panel"]').first
    panel.wait_for(state="visible", timeout=8000)
    panel.locator('[data-testid="project-custom-input"]').first.fill(custom_title)
    summary_input = panel.locator('input[placeholder*="Mục tiêu" i], input[placeholder*="goal" i]').first
    summary_input.wait_for(state="visible", timeout=8000)
    summary_input.fill(custom_summary)
    panel.locator('[data-testid="project-custom-submit"]').first.click()
    panel.get_by_text(custom_title, exact=False).first.wait_for(state="visible", timeout=10000)
    close_btn = panel.get_by_role(
        "button", name=re.compile(r"(Đóng bảng Project|Close Project panel)", re.IGNORECASE)
    ).first
    if close_btn.count() > 0 and close_btn.is_visible():
        close_btn.click()

    studio = _open_project_tab(browser_page)
    editor = studio.locator('[data-testid="project-draft-editor"], textarea').first
    editor.wait_for(state="visible", timeout=10000)
    editor.fill(custom_draft)
    cid = e2e_backend.seeded_data["course_id"]
    _wait_for(
        lambda: custom_draft
        in json.dumps(
            _api_request_json(
                e2e_backend.base_url,
                "GET",
                f"/api/project-studio/workspaces?user_id=guest_01&course_id={cid}",
            )[1],
            ensure_ascii=False,
        ),
        timeout_s=8.0,
        desc="custom draft persisted before EN switch",
        page=browser_page,
    )

    # Toggle Header EN -> verify system UI switches to English while custom_title, custom_summary, draft_content stay verbatim
    _switch_language_via_header(browser_page, "en")
    _wait_for(
        lambda: bool(
            re.search(r"(Milestone|Acceptance Criteria|Deliverable|Export)", studio.inner_text(), re.IGNORECASE)
        ),
        timeout_s=8.0,
        desc="Project Studio system chrome updates to EN",
        page=browser_page,
    )
    en_studio_text = studio.inner_text()
    assert custom_title in en_studio_text
    assert custom_summary in en_studio_text
    assert editor.input_value() == custom_draft

    # Toggle back to VI -> custom content still untouched
    _switch_language_via_header(browser_page, "vi")
    _wait_for(
        lambda: bool(re.search(r"(Cột mốc|Tiêu chí|Sản phẩm|Xuất)", studio.inner_text(), re.IGNORECASE)),
        timeout_s=8.0,
        desc="Project Studio system chrome updates back to VI",
        page=browser_page,
    )
    vi_studio_text = studio.inner_text()
    assert custom_title in vi_studio_text
    assert custom_summary in vi_studio_text
    assert editor.input_value() == custom_draft

    assert console_errors == []
    assert page_errors == []


# ==============================================================================
# Scenario 6: Discipline Template Adaptation (STEM vs Law) & Stage 4 404 Guard
# ==============================================================================


def test_t4_s3_06_discipline_template_adaptation_and_stage4_boundary(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> None:
    _, _, console_errors, page_errors = _open_seeded_workspace(browser_page, e2e_frontend, e2e_backend)
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]

    _ensure_active_project_selected(browser_page)

    # 1. STEM mode -> verify stem_symbolic template adaptation in Project Studio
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

    studio = _open_project_tab(browser_page)
    _wait_for(
        lambda: "stem_symbolic"
        in json.dumps(
            _api_request_json(
                e2e_backend.base_url,
                "GET",
                f"/api/project-studio/workspaces?user_id=guest_01&course_id={cid}",
            )[1],
            ensure_ascii=False,
        ),
        timeout_s=8.0,
        desc="workspace reflects stem_symbolic template",
        page=browser_page,
    )
    stem_text = studio.inner_text()
    assert len(stem_text.strip()) > 0
    template_badge = studio.locator('[data-testid="project-template-badge"]').first
    template_badge.wait_for(state="visible", timeout=8000)
    assert re.search(r"(STEM|Ký hiệu|Symbolic)", template_badge.inner_text(), re.IGNORECASE)
    editor = studio.locator('[data-testid="project-draft-editor"]').first
    editor.wait_for(state="visible", timeout=8000)
    stem_placeholder = editor.get_attribute("placeholder") or ""
    assert "\\sum_{i=1}^{n}" in stem_placeholder

    # 2. Switch to humanities_law -> verify argument_case template adaptation
    disc_select.select_option("humanities_law")
    _wait_for(
        lambda: "argument_case"
        in json.dumps(
            _api_request_json(
                e2e_backend.base_url,
                "GET",
                f"/api/project-studio/workspaces?user_id=guest_01&course_id={cid}",
            )[1],
            ensure_ascii=False,
        ),
        timeout_s=8.0,
        desc="workspace reflects argument_case template",
        page=browser_page,
    )
    _wait_for(
        lambda: bool(re.search(r"(Luận điểm|Tình huống|Law|Case)", template_badge.inner_text(), re.IGNORECASE)),
        timeout_s=8.0,
        desc="template badge switches to Law / Case Argument",
        page=browser_page,
    )
    law_placeholder = editor.get_attribute("placeholder") or ""
    assert re.search(r"(Phản biện|Án lệ|Counter-Argument|Statutes)", law_placeholder, re.IGNORECASE)
    law_text = studio.inner_text()
    assert law_text != stem_text or re.search(
        r"(Lập luận|Luận điểm|Án lệ|Trích dẫn|Argument|Case|Precedent)", law_text, re.IGNORECASE
    )

    # 3. Preserve Stage 4 Code Workbench & World Model 404 boundaries
    st_s4_sess, _ = _api_request_json(e2e_backend.base_url, "GET", "/api/code-workbench/sessions")
    assert st_s4_sess == 404
    st_s4_dry, _ = _api_request_json(
        e2e_backend.base_url, "POST", "/api/code-workbench/dry-run", {"code": "print(1)"}
    )
    assert st_s4_dry == 404
    st_wm, _ = _api_request_json(e2e_backend.base_url, "GET", "/api/world-model/state")
    assert st_wm == 404

    assert console_errors == []
    assert page_errors == []
