"""Shared pytest fixtures and marker registration for Lemma Stage 1 E2E tests."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Dict, Iterator, List, Optional
import urllib.request

import pytest

from tests.e2e.harness import (
    ViteFrontendServer,
    _kill_process_tree,
    _wait_http_ready,
    find_free_port,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "e2e: End-to-end tests against the isolated Lemma stack")
    config.addinivalue_line("markers", "browser: Headless Chromium browser E2E tests via Playwright")
    config.addinivalue_line("markers", "stage1: Lemma Stage 1 UI Telemetry & UI Action Bus tests")
    config.addinivalue_line("markers", "stage2: Lemma Stage 2 Deep/Express, Discipline & Course Project tests")
    config.addinivalue_line("markers", "smoke: Baseline E2E harness and smoke verification tests")


def _has_inprocess_backend_deps() -> bool:
    return all(
        importlib.util.find_spec(mod) is not None
        for mod in ("fastapi", "uvicorn", "qdrant_client", "neo4j")
    )


def _find_venv_python() -> str:
    candidates = [
        REPO_ROOT / ".venv" / "Scripts" / "python.exe",
        REPO_ROOT / ".venv" / "bin" / "python",
    ]
    for cand in candidates:
        if cand.exists():
            return str(cand)
    return sys.executable


class _SubprocessBackendHandle:
    """Proxy to a ``.venv`` backend subprocess for external Playwright interpreters."""

    def __init__(self, proc: subprocess.Popen[Any], base_url: str, port: int, tmp_dir: Path) -> None:
        self._proc = proc
        self.base_url = base_url.rstrip("/")
        self.ws_url = self.base_url.replace("http://", "ws://", 1).replace("https://", "wss://", 1)
        self.port = port
        self.tmp_dir = tmp_dir
        self.assets_dir = tmp_dir / "assets"
        self.seeded_data: Dict[str, Any] = self._http_json("GET", "/__e2e__/seed-info")

    def _http_json(self, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def get_recorded_prompts(self) -> List[str]:
        return list(self._http_json("GET", "/__e2e__/llm/prompts").get("prompts") or [])

    def queue_llm_response(self, response: str) -> None:
        self._http_json("POST", "/__e2e__/llm/queue", {"response": response})

    def set_keyword_rule(self, keyword: str, response: str) -> None:
        self._http_json("POST", "/__e2e__/llm/rules", {"keyword": keyword, "response": response})

    def reset_llm(self) -> None:
        self._http_json("POST", "/__e2e__/llm/reset", {})


@pytest.fixture
def e2e_backend(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    """Provide an isolated, seeded Lemma backend bound to an ephemeral localhost port."""
    tmp_dir = tmp_path_factory.mktemp("e2e_backend")
    if _has_inprocess_backend_deps():
        from tests.e2e.harness import IsolatedE2EBackend

        backend = IsolatedE2EBackend(tmp_dir=tmp_dir, port=0, seed=True)
        backend.start()
        try:
            yield backend
        finally:
            backend.stop()
        return

    # Cross-process fallback when running Playwright from an interpreter without backend deps
    venv_py = _find_venv_python()
    port = find_free_port("127.0.0.1")
    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
    proc = subprocess.Popen(
        [venv_py, "-m", "tests.e2e.harness", "--port", str(port), "--tmp-dir", str(tmp_dir)],
        cwd=str(REPO_ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        _wait_http_ready(f"{base_url}/api/health", timeout=30.0)
        yield _SubprocessBackendHandle(proc=proc, base_url=base_url, port=port, tmp_dir=tmp_dir)
    finally:
        _kill_process_tree(proc)


@pytest.fixture
def e2e_frontend(e2e_backend: Any) -> Iterator[ViteFrontendServer]:
    """Start an ephemeral Vite dev server wired to ``e2e_backend.base_url``."""
    frontend = ViteFrontendServer(api_base_url=e2e_backend.base_url)
    frontend.start()
    try:
        yield frontend
    finally:
        frontend.stop()


@pytest.fixture
def api_client(e2e_backend: Any) -> Iterator[Any]:
    """Provide an ``httpx.Client`` pointed at ``e2e_backend.base_url``."""
    httpx = pytest.importorskip("httpx")
    with httpx.Client(base_url=e2e_backend.base_url, timeout=15.0) as client:
        yield client


@pytest.fixture
def ws_url(e2e_backend: Any) -> str:
    """Return the WebSocket base URL (``ws://127.0.0.1:<port>``) for the isolated backend."""
    return str(e2e_backend.ws_url)


@pytest.fixture
def playwright_browser() -> Iterator[Any]:
    """Lazily import Playwright and launch a headless Chromium browser."""
    pw_sync = pytest.importorskip("playwright.sync_api")
    with pw_sync.sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture
def browser_page(playwright_browser: Any) -> Iterator[Any]:
    """Open a fresh 1280x800 Chromium page for one browser test."""
    context = playwright_browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    try:
        yield page
    finally:
        context.close()


@pytest.fixture
def seeded_workspace_page(
    browser_page: Any,
    e2e_frontend: ViteFrontendServer,
    e2e_backend: Any,
) -> Iterator[Any]:
    """Open Vite UI, verify WS connection, and enter the seeded Calculus & Linear Algebra course."""
    with browser_page.expect_websocket(
        lambda ws: "/api/ws/session/" in ws.url,
        timeout=20000,
    ):
        browser_page.goto(e2e_frontend.base_url, wait_until="domcontentloaded")

    course_title = str(e2e_backend.seeded_data.get("course_title") or "Calculus & Linear Algebra")
    browser_page.get_by_text(course_title, exact=False).first.wait_for(state="visible", timeout=20000)

    course_card = browser_page.locator("article").filter(has_text=course_title).first
    open_btn = course_card.get_by_role(
        "button",
        name=re.compile(r"(Vào học|Open|Học tiếp|Resume)", re.IGNORECASE),
    ).first
    open_btn.click()

    browser_page.locator(
        'nav[aria-label="Chế độ bảng"], nav[aria-label="Workspace Mode"]'
    ).first.wait_for(state="visible", timeout=20000)
    browser_page.locator("input#tutor-chat-input").wait_for(state="visible", timeout=15000)
    yield browser_page
