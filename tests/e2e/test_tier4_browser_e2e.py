"""Tier 4 Real-World Chromium Browser E2E Tests for Lemma Stage 1 (Playwright).

Executes 6 end-to-end user workloads in headless Chromium (1280x800) against
the real isolated FastAPI backend and real Vite React frontend.
"""

from __future__ import annotations

import json
import re
import time
import urllib.request
from typing import Any, Dict, List, Tuple

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.browser, pytest.mark.stage1]


_RECV_PAGE_MAP: Dict[int, Any] = {}


@pytest.fixture(autouse=True)
def _cleanup_recv_page_map() -> Any:
    yield
    _RECV_PAGE_MAP.clear()


def _open_seeded_workspace(
    page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str], List[str]]:
    """Open Vite UI with WS frame spy + console/pageerror collectors, then enter the seeded course."""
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

    with page.expect_websocket(lambda ws: "/api/ws/session/" in ws.url, timeout=20000):
        page.goto(e2e_frontend.base_url, wait_until="domcontentloaded")

    course_title = str(e2e_backend.seeded_data.get("course_title") or "Calculus & Linear Algebra")
    page.get_by_text(course_title, exact=False).first.wait_for(state="visible", timeout=20000)

    course_card = page.locator("article").filter(has_text=course_title).first
    course_card.get_by_role(
        "button",
        name=re.compile(r"(Vào học|Open|Học tiếp|Resume)", re.IGNORECASE),
    ).first.click()

    page.locator(
        'nav[aria-label="Chế độ bảng"], nav[aria-label="Workspace Mode"]'
    ).first.wait_for(state="visible", timeout=20000)
    page.locator("input#tutor-chat-input").wait_for(state="visible", timeout=15000)
    return sent_frames, recv_frames, console_errors, page_errors


def _wait_for(predicate: Any, timeout_s: float = 12.0, desc: str = "condition", page: Any = None) -> Any:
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


def _api_get_json(base_url: str, path: str) -> Dict[str, Any]:
    with urllib.request.urlopen(f"{base_url.rstrip('/')}{path}", timeout=10.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ==============================================================================
# Scenario 1: Live Workspace Telemetry Attachment on Chat Turn
# ==============================================================================


def test_t4_scenario1_live_workspace_telemetry_attached_on_chat_turn(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> None:
    sent_frames, recv_frames, console_errors, page_errors = _open_seeded_workspace(
        browser_page, e2e_frontend, e2e_backend
    )

    # 1. Switch Depth Mode -> Express
    pacing_btn = browser_page.locator(
        'button[aria-label="Tùy chọn nhịp giảng & Mô phỏng"], button[aria-label="Lesson pacing & simulation options"]'
    ).first
    pacing_btn.click()
    browser_page.get_by_role("button", name=re.compile(r"(Cấp tốc|Express)", re.IGNORECASE)).first.click()
    if browser_page.locator('div[role="dialog"][aria-label="Chế độ giảng bài"], div[role="dialog"][aria-label="Teaching options"]').count() > 0:
        pacing_btn.click()

    # 2. Open Reader -> PDF Pages -> Page 2
    reader_select = browser_page.locator("select#reader-section-select")
    if reader_select.count() == 0 or not reader_select.first.is_visible():
        browser_page.locator(
            'button[title*="Reference Textbook Reader"], button[title*="Sách giáo trình"]'
        ).first.click()
    reader_select.first.wait_for(state="visible", timeout=15000)

    pdf_tab = browser_page.get_by_role("button", name=re.compile(r"(Trang PDF|PDF Pages)", re.IGNORECASE)).first
    pdf_tab.click()
    page_select = browser_page.locator(
        'select[aria-label="Chọn trang PDF"], select[aria-label="Select PDF page"]'
    ).first
    page_select.wait_for(state="visible", timeout=10000)
    page_select.select_option(index=1)

    # 3. Switch to Graph tab and select Eigenvalue misconception node
    workspace_nav = browser_page.locator(
        'nav[aria-label="Chế độ bảng"], nav[aria-label="Workspace Mode"]'
    ).first
    workspace_nav.get_by_role("button", name=re.compile(r"(Bản đồ|Graph)", re.IGNORECASE)).first.click()
    misc_node = browser_page.locator('svg g.cursor-pointer:has(circle[stroke="#BE123C"])').first
    misc_node.wait_for(state="visible", timeout=15000)
    misc_node.click()
    browser_page.get_by_text(re.compile(r"(Cần gỡ rối|Needs Review)", re.IGNORECASE)).first.wait_for(
        state="visible", timeout=10000
    )

    # 4. Send chat turn and inspect WS frame + FakeChatModel recorded prompts
    e2e_backend.reset_llm()
    recv_idx = len(recv_frames)
    _send_tutor_message(browser_page, "Giải thích node Trị riêng trên màn hình hiện tại")
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx)

    chat_sent = [f for f in sent_frames if f.get("type") == "CHAT_STREAM"]
    assert chat_sent, "Expected CHAT_STREAM frame sent from browser"
    tel = (chat_sent[-1].get("payload") or {}).get("workspace_telemetry") or {}
    assert tel.get("active_tab") == "graph"
    assert tel.get("depth_mode") == "express"
    assert (tel.get("reader") or {}).get("is_open") is True
    assert int((tel.get("reader") or {}).get("page_number") or 0) == 2
    assert (tel.get("graph") or {}).get("selected_node_id") == "Eigenvalue"
    assert (tel.get("graph") or {}).get("has_misconception") is True

    prompts = "\n".join(e2e_backend.get_recorded_prompts()).lower()
    assert "graph" in prompts
    assert "express" in prompts
    assert "eigenvalue" in prompts
    assert console_errors == []
    assert page_errors == []


# ==============================================================================
# Scenario 2: Implicit Observation + Anti-Spam Lock in Real Browser
# ==============================================================================


def test_t4_scenario2_implicit_observation_and_antispam_lock(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> None:
    sent_frames, recv_frames, console_errors, page_errors = _open_seeded_workspace(
        browser_page, e2e_frontend, e2e_backend
    )

    workspace_nav = browser_page.locator(
        'nav[aria-label="Chế độ bảng"], nav[aria-label="Workspace Mode"]'
    ).first
    workspace_nav.get_by_role("button", name=re.compile(r"(Ôn tập|Review)", re.IGNORECASE)).first.click()

    browser_page.get_by_role(
        "button", name=re.compile(r"(Tạo bài trắc nghiệm|Generate Quiz)", re.IGNORECASE)
    ).first.click()

    opt_0 = browser_page.locator('[data-testid="quiz-option-0-0"]').or_(
        browser_page.locator("div.grid.grid-cols-1.sm\\:grid-cols-2 button").nth(0)
    ).first
    opt_1 = browser_page.locator('[data-testid="quiz-option-0-1"]').or_(
        browser_page.locator("div.grid.grid-cols-1.sm\\:grid-cols-2 button").nth(1)
    ).first
    opt_2 = browser_page.locator('[data-testid="quiz-option-0-2"]').or_(
        browser_page.locator("div.grid.grid-cols-1.sm\\:grid-cols-2 button").nth(2)
    ).first
    opt_3 = browser_page.locator('[data-testid="quiz-option-0-3"]').or_(
        browser_page.locator("div.grid.grid-cols-1.sm\\:grid-cols-2 button").nth(3)
    ).first

    opt_0.wait_for(state="visible", timeout=15000)

    # Flip answer >= 2 times on Q0 -> triggers quiz_answer_hesitation
    opt_0.click()
    opt_1.click()
    opt_2.click()

    banner = browser_page.locator('[data-testid="implicit-hint-banner"]').first
    banner.wait_for(state="visible", timeout=15000)

    obs_frames = [f for f in recv_frames if f.get("type") == "IMPLICIT_OBSERVATION"]
    assert len(obs_frames) == 1

    # Anti-spam check: flip again AND click misconception node inside cooldown
    opt_3.click()
    opt_0.click()
    workspace_nav.get_by_role("button", name=re.compile(r"(Bản đồ|Graph)", re.IGNORECASE)).first.click()
    misc_node = browser_page.locator('svg g.cursor-pointer:has(circle[stroke="#BE123C"])').first
    misc_node.wait_for(state="visible", timeout=10000)
    misc_node.click()
    browser_page.wait_for_timeout(400)

    obs_frames_after = [f for f in recv_frames if f.get("type") == "IMPLICIT_OBSERVATION"]
    assert len(obs_frames_after) == 1, f"Anti-spam cooldown failed; got {len(obs_frames_after)} observations"

    # Dismiss banner cleanly
    browser_page.locator('[data-testid="implicit-hint-dismiss"]').first.click()
    banner.wait_for(state="hidden", timeout=5000)
    assert console_errors == []
    assert page_errors == []


# ==============================================================================
# Scenario 3: Tutor UI_ACTION Execution + 1-Tap Undo Restores Exact State
# ==============================================================================


def test_t4_scenario3_tutor_ui_action_execution_and_1_tap_undo(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> None:
    sent_frames, recv_frames, console_errors, page_errors = _open_seeded_workspace(
        browser_page, e2e_frontend, e2e_backend
    )

    initial_theme = browser_page.evaluate("() => document.documentElement.dataset.theme")
    assert initial_theme == "swiss"

    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        "Thầy chuyển giao diện tối và mở Đồ thị để em xem trực quan hơn nhé. "
        '[[UI_ACTION:{"op":"set_studio_theme","params":{"theme":"dark"},"label":"Giao diện tối","reason":"Dễ nhìn"}]] '
        '[[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"graph"},"label":"Mở Đồ thị","reason":"Xem node"}]] '
        '[[UI_ACTION:{"op":"set_depth_mode","params":{"depth_mode":"express"},"label":"Chế độ Cấp tốc","reason":"Tóm tắt nhanh"}]]'
    )

    recv_idx = len(recv_frames)
    _send_tutor_message(browser_page, "Đổi sang dark mode, mở đồ thị và chế độ express giúp em")
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx)

    # Verify UI updated immediately
    _wait_for(
        lambda: browser_page.evaluate("() => document.documentElement.dataset.theme") == "dark",
        timeout_s=8.0,
        desc="theme == dark",
        page=browser_page,
    )
    browser_page.locator('svg g.cursor-pointer:has(circle[stroke="#BE123C"])').first.wait_for(
        state="visible", timeout=8000
    )

    undo_bar = browser_page.locator('[data-testid="ui-action-undo-bar"]').first
    undo_bar.wait_for(state="visible", timeout=8000)

    # Audit frames sent with status="applied"
    _wait_for(
        lambda: any(
            f.get("type") == "UI_ACTION_RESULT" and (f.get("payload") or {}).get("status") == "applied"
            for f in sent_frames
        ),
        timeout_s=6.0,
        desc="UI_ACTION_RESULT applied",
        page=browser_page,
    )

    # Click 1-tap Undo until stack reverts back to initial state
    undo_btn = browser_page.locator('[data-testid="ui-action-undo-btn"]').first
    for _ in range(5):
        if not undo_bar.is_visible():
            break
        undo_btn.click()
        browser_page.wait_for_timeout(150)

    _wait_for(
        lambda: browser_page.evaluate("() => document.documentElement.dataset.theme") == "swiss",
        timeout_s=8.0,
        desc="theme restored to swiss",
        page=browser_page,
    )
    # Scratchpad tab should be active again (#create-student-sheet-btn visible on Chalkboard)
    browser_page.locator("#create-student-sheet-btn").first.wait_for(state="visible", timeout=8000)
    assert any(
        f.get("type") == "UI_ACTION_RESULT" and (f.get("payload") or {}).get("status") == "undone"
        for f in sent_frames
    )
    assert console_errors == []
    assert page_errors == []


# ==============================================================================
# Scenario 4: Tier 2 Destructive Confirmation Gate (Reject & Approve)
# ==============================================================================


def test_t4_scenario4_tier2_confirmation_gate_reject_and_approve(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> None:
    sent_frames, recv_frames, console_errors, page_errors = _open_seeded_workspace(
        browser_page, e2e_frontend, e2e_backend
    )
    seed = e2e_backend.seeded_data

    # Navigate from Course Trunk into Section 1 Pop so section-scoped seeded turns are visible
    open_pop_btn = browser_page.get_by_role(
        "button",
        name=re.compile(r"(Mở Pop|Open Pop|Tiếp tục Pop|Resume Pop)", re.IGNORECASE),
    ).first
    open_pop_btn.wait_for(state="visible", timeout=10000)
    open_pop_btn.click()

    # Seeded chat turn should be visible
    browser_page.get_by_text("Trị riêng là gì?", exact=False).first.wait_for(state="visible", timeout=10000)

    clear_payload = {
        "op": "clear_chat_history",
        "params": {
            "user_id": "guest_01",
            "target_file": seed["doc_id"],
            "target_section": seed["sections"][0],
        },
        "label": "Xóa lịch sử chat",
        "reason": "Dọn khung chat theo yêu cầu",
    }

    # 1. Trigger and REJECT
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(f"[[UI_ACTION:{json.dumps(clear_payload, ensure_ascii=False)}]]")
    recv_idx = len(recv_frames)
    _send_tutor_message(browser_page, "Xóa lịch sử chat giúp em")
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx)

    modal = browser_page.locator('[data-testid="ui-action-confirm-modal"]').first
    modal.wait_for(state="visible", timeout=10000)

    # Seeded chat turn MUST still be visible before approval
    assert browser_page.get_by_text("Trị riêng là gì?", exact=False).first.is_visible()

    browser_page.locator('[data-testid="ui-action-confirm-cancel"]').first.click()
    modal.wait_for(state="hidden", timeout=5000)
    assert browser_page.get_by_text("Trị riêng là gì?", exact=False).first.is_visible()

    # Confirm REST history is intact
    hist_after_cancel = _api_get_json(
        e2e_backend.base_url,
        f"/api/chat/history?user_id=guest_01&target_file={seed['doc_id']}&target_section=Section%201%3A%20Eigenvalues",
    )
    assert len(hist_after_cancel["turns"]) >= 1

    # 2. Re-trigger and APPROVE
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(f"[[UI_ACTION:{json.dumps(clear_payload, ensure_ascii=False)}]]")
    recv_idx2 = len(recv_frames)
    _send_tutor_message(browser_page, "Xóa lịch sử chat lần nữa")
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx2)

    modal.wait_for(state="visible", timeout=10000)
    browser_page.locator('[data-testid="ui-action-confirm-approve"]').first.click()
    modal.wait_for(state="hidden", timeout=8000)

    _wait_for(
        lambda: len(
            _api_get_json(
                e2e_backend.base_url,
                f"/api/chat/history?user_id=guest_01&target_file={seed['doc_id']}&target_section=Section%201%3A%20Eigenvalues",
            )["turns"]
        )
        == 0,
        timeout_s=10.0,
        desc="chat history cleared after approval",
        page=browser_page,
    )
    assert console_errors == []
    assert page_errors == []


# ==============================================================================
# Scenario 5: Full End-to-End Study Session (Course -> Reader -> Quiz -> Hint -> UI_ACTION -> Undo)
# ==============================================================================


def test_t4_scenario5_full_end_to_end_study_session(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> None:
    sent_frames, recv_frames, console_errors, page_errors = _open_seeded_workspace(
        browser_page, e2e_frontend, e2e_backend
    )

    # 1. Open Reader Markdown & verify content
    reader_select = browser_page.locator("select#reader-section-select")
    if reader_select.count() == 0 or not reader_select.first.is_visible():
        browser_page.locator(
            'button[title*="Reference Textbook Reader"], button[title*="Sách giáo trình"]'
        ).first.click()
    reader_select.first.wait_for(state="visible", timeout=15000)
    browser_page.get_by_role("button", name=re.compile(r"(Markdown & Mục|Markdown & Text)", re.IGNORECASE)).first.click()
    browser_page.get_by_text("1.1 Definition", exact=False).first.wait_for(state="visible", timeout=10000)

    # 2. Create Student Sheet on Chalkboard
    create_sheet_btn = browser_page.locator("#create-student-sheet-btn").first
    create_sheet_btn.wait_for(state="visible", timeout=10000)
    create_sheet_btn.click()

    # 3. Switch to Review tab, generate Quiz, hesitate >= 2 flips
    workspace_nav = browser_page.locator(
        'nav[aria-label="Chế độ bảng"], nav[aria-label="Workspace Mode"]'
    ).first
    workspace_nav.get_by_role("button", name=re.compile(r"(Ôn tập|Review)", re.IGNORECASE)).first.click()
    browser_page.get_by_role(
        "button", name=re.compile(r"(Tạo bài trắc nghiệm|Generate Quiz)", re.IGNORECASE)
    ).first.click()

    opt_0 = browser_page.locator('[data-testid="quiz-option-0-0"]').or_(
        browser_page.locator("div.grid.grid-cols-1.sm\\:grid-cols-2 button").nth(0)
    ).first
    opt_1 = browser_page.locator('[data-testid="quiz-option-0-1"]').or_(
        browser_page.locator("div.grid.grid-cols-1.sm\\:grid-cols-2 button").nth(1)
    ).first
    opt_2 = browser_page.locator('[data-testid="quiz-option-0-2"]').or_(
        browser_page.locator("div.grid.grid-cols-1.sm\\:grid-cols-2 button").nth(2)
    ).first
    opt_0.wait_for(state="visible", timeout=15000)
    opt_0.click()
    opt_1.click()
    opt_2.click()

    banner = browser_page.locator('[data-testid="implicit-hint-banner"]').first
    banner.wait_for(state="visible", timeout=15000)

    # 4. Accept Implicit Hint -> Tutor emits UI_ACTION focusing Graph misconception node
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        "Thầy thấy em phân vân định thức với trị riêng, mình xem trên Đồ thị nhé! "
        '[[UI_ACTION:{"op":"switch_omni_tab","params":{"tab":"graph"},"label":"Mở Đồ thị","reason":"Xem khái niệm"}]] '
        '[[UI_ACTION:{"op":"select_graph_node","params":{"node_id":"Eigenvalue"},"label":"Chọn Trị riêng","reason":"Gỡ rối hiểu nhầm"}]]'
    )
    recv_idx = len(recv_frames)
    browser_page.locator('[data-testid="implicit-hint-accept"]').first.click()
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx)

    browser_page.get_by_text(re.compile(r"(Cần gỡ rối|Needs Review)", re.IGNORECASE)).first.wait_for(
        state="visible", timeout=10000
    )

    # 5. Undo restores prior tab (Quiz tab)
    undo_bar = browser_page.locator('[data-testid="ui-action-undo-bar"]').first
    undo_bar.wait_for(state="visible", timeout=8000)
    undo_btn = browser_page.locator('[data-testid="ui-action-undo-btn"]').first
    for _ in range(4):
        if not undo_bar.is_visible():
            break
        undo_btn.click()
        browser_page.wait_for_timeout(150)

    # Quiz submit button / options visible again after undo restores Quiz tab
    browser_page.get_by_role(
        "button", name=re.compile(r"(Nộp bài & Chấm điểm|Submit & Grade)", re.IGNORECASE)
    ).first.wait_for(state="visible", timeout=10000)
    assert console_errors == []
    assert page_errors == []


# ==============================================================================
# Scenario 6: Bilingual Language Switch + Dynamic Overwrite Escalation
# ==============================================================================


def test_t4_scenario6_bilingual_switch_and_dynamic_overwrite_escalation(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> None:
    sent_frames, recv_frames, console_errors, page_errors = _open_seeded_workspace(
        browser_page, e2e_frontend, e2e_backend
    )

    assert browser_page.evaluate("() => document.documentElement.lang") == "vi"

    # 1. Safe set_language UI_ACTION ("vi" -> "en") + 1-tap Undo back to "vi"
    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        'Switching to English. [[UI_ACTION:{"op":"set_language","params":{"language":"en"},"label":"Switch to English","reason":"Learner requested English"}]]'
    )
    recv_idx = len(recv_frames)
    _send_tutor_message(browser_page, "Switch interface to English")
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx)

    _wait_for(
        lambda: browser_page.evaluate("() => document.documentElement.lang") == "en",
        timeout_s=8.0,
        desc="lang == en",
        page=browser_page,
    )
    browser_page.locator('[data-testid="ui-action-undo-bar"]').first.wait_for(state="visible", timeout=8000)
    browser_page.locator('[data-testid="ui-action-undo-btn"]').first.click()
    _wait_for(
        lambda: browser_page.evaluate("() => document.documentElement.lang") == "vi",
        timeout_s=8.0,
        desc="lang restored to vi",
        page=browser_page,
    )

    # 2. Generate Quiz, select an answer (creating unsaved student work), then trigger generate_quiz UI_ACTION
    workspace_nav = browser_page.locator(
        'nav[aria-label="Chế độ bảng"], nav[aria-label="Workspace Mode"]'
    ).first
    workspace_nav.get_by_role("button", name=re.compile(r"(Ôn tập|Review)", re.IGNORECASE)).first.click()
    browser_page.get_by_role(
        "button", name=re.compile(r"(Tạo bài trắc nghiệm|Generate Quiz)", re.IGNORECASE)
    ).first.click()

    opt_0 = browser_page.locator('[data-testid="quiz-option-0-0"]').or_(
        browser_page.locator("div.grid.grid-cols-1.sm\\:grid-cols-2 button").nth(0)
    ).first
    opt_0.wait_for(state="visible", timeout=15000)
    opt_0.click()

    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        '[[UI_ACTION:{"op":"generate_quiz","params":{"target_section":"Section 1: Eigenvalues"},"label":"Tạo bộ quiz mới","reason":"Thay đổi câu hỏi"}]]'
    )
    recv_idx2 = len(recv_frames)
    _send_tutor_message(browser_page, "Tạo cho em bộ quiz mới")
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx2)

    # Dynamic overwrite escalation MUST require confirmation instead of wiping selected answer
    modal = browser_page.locator('[data-testid="ui-action-confirm-modal"]').first
    modal.wait_for(state="visible", timeout=10000)
    browser_page.locator('[data-testid="ui-action-confirm-cancel"]').first.click()
    modal.wait_for(state="hidden", timeout=5000)

    # Original quiz remains intact
    assert opt_0.is_visible()
    assert console_errors == []
    assert page_errors == []
