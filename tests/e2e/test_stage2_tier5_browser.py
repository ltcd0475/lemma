"""Tier 5 Live Chromium Browser Adversarial Tests for Lemma Stage 2 (GAP-S2-04 & GAP-S2-06).

Runs against the live isolated FastAPI + Vite React dev server in headless Chromium.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.e2e.test_stage2_tier4_browser_e2e import (
    _api_request_json,
    _open_seeded_workspace,
    _send_tutor_message,
    _wait_chat_stream_final,
    _wait_for,
)

pytestmark = [pytest.mark.e2e, pytest.mark.browser, pytest.mark.stage2]


def test_t5_s2_browser_gap04_suggested_undo_survives_discipline_switch(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> None:
    """GAP-S2-04: Live UIActionUndoBar restores prior suggested project cleanly even after discipline switch."""
    sent_frames, recv_frames, console_errors, page_errors = _open_seeded_workspace(
        browser_page, e2e_frontend, e2e_backend
    )
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]

    # Fetch initial suggestions so we know suggestion 0's exact ID and title
    _, sugg_res = _api_request_json(
        e2e_backend.base_url,
        "POST",
        f"/api/courses/{cid}/project/suggestions",
        {"user_id": "guest_01"},
    )
    old_sid = sugg_res["suggestions"][0]["suggestion_id"]
    old_title = sugg_res["suggestions"][0]["title"]

    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        f'[[UI_ACTION:{{"op":"set_course_project","params":{{"enabled":true,"selection_mode":"suggested","suggestion_id":"{old_sid}","course_id":"{cid}"}},"label":"Chọn Project 1"}}]] '
        f'[[UI_ACTION:{{"op":"set_course_discipline","params":{{"category":"humanities_law","course_id":"{cid}"}},"label":"Đổi ngành Luật"}}]] '
        f'[[UI_ACTION:{{"op":"set_course_project","params":{{"enabled":true,"selection_mode":"custom","custom_title":"Law Custom Topic","course_id":"{cid}"}},"label":"Đổi đề tài"}}]]'
    )

    recv_idx = len(recv_frames)
    _send_tutor_message(browser_page, "Chọn gợi ý 1, đổi ngành Luật, rồi đổi sang đề tài Law Custom Topic")
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx, page=browser_page)

    _wait_for(
        lambda: (
            _api_request_json(e2e_backend.base_url, "GET", f"/api/courses/{cid}/project?user_id=guest_01")[1]
            .get("workspace")
            or {}
        ).get("title")
        == "Law Custom Topic",
        timeout_s=8.0,
        desc="custom project applied",
        page=browser_page,
    )

    # Click Undo on UIActionUndoBar -> must restore old_title without HTTP 400!
    undo_btn = browser_page.locator('[data-testid="ui-action-undo-btn"]').first
    undo_btn.wait_for(state="visible", timeout=8000)
    undo_btn.click()

    _wait_for(
        lambda: (
            _api_request_json(e2e_backend.base_url, "GET", f"/api/courses/{cid}/project?user_id=guest_01")[1]
            .get("workspace")
            or {}
        ).get("title")
        == old_title,
        timeout_s=8.0,
        desc="prior suggested project restored after discipline switch",
        page=browser_page,
    )
    _wait_for(
        lambda: any(
            f.get("type") == "UI_ACTION_RESULT" and (f.get("payload") or {}).get("status") == "undone"
            for f in sent_frames
        ),
        timeout_s=8.0,
        desc="UI_ACTION_RESULT status=undone",
        page=browser_page,
    )
    assert page_errors == []
    assert console_errors == []


def test_t5_s2_browser_gap06_depth_mode_rest_500_emits_failed_and_skips_undo_stack(
    browser_page: Any,
    e2e_frontend: Any,
    e2e_backend: Any,
) -> None:
    """GAP-S2-06: When POST /api/courses/{cid}/mode/switch returns 500, UIActionBus emits status=failed and no phantom Undo bar appears."""
    sent_frames, recv_frames, _console_errors, page_errors = _open_seeded_workspace(
        browser_page, e2e_frontend, e2e_backend
    )
    seed = e2e_backend.seeded_data
    cid = seed["course_id"]

    # Intercept mode/switch with HTTP 500
    def _fail_mode_switch(route: Any) -> None:
        route.fulfill(
            status=500,
            content_type="application/json",
            body='{"detail":"Simulated mode switch failure"}',
        )

    browser_page.route(f"**/api/courses/{cid}/mode/switch", _fail_mode_switch)

    e2e_backend.reset_llm()
    e2e_backend.queue_llm_response(
        f'[[UI_ACTION:{{"action_id":"t5_fail_depth","op":"set_depth_mode","params":{{"depth_mode":"express","course_id":"{cid}"}},"label":"Express"}}]]'
    )

    recv_idx = len(recv_frames)
    _send_tutor_message(browser_page, "Chuyển sang Express giúp em")
    _wait_chat_stream_final(recv_frames, start_idx=recv_idx, page=browser_page)

    _wait_for(
        lambda: any(
            f.get("type") == "UI_ACTION_RESULT"
            and (f.get("payload") or {}).get("action_id") == "t5_fail_depth"
            and (f.get("payload") or {}).get("status") == "failed"
            for f in sent_frames
        ),
        timeout_s=8.0,
        desc="UI_ACTION_RESULT status=failed on HTTP 500",
        page=browser_page,
    )
    assert browser_page.locator('[data-testid="ui-action-undo-bar"]').count() == 0
    assert page_errors == []
