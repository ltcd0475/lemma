"""Unified CLI runner for Lemma Stage 1 E2E test suites.

Executes API/WebSocket E2E tests via the workspace ``.venv`` Python and runs
Playwright browser tests via ``.venv`` (if Playwright is installed) or a
Playwright-capable system Python (which drives the ``.venv`` backend subprocess).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]


def _has_module(python_exe: str, module_name: str) -> bool:
    try:
        res = subprocess.run(
            [python_exe, "-c", f"import {module_name}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


def _resolve_venv_python() -> str:
    for cand in (
        REPO_ROOT / ".venv" / "Scripts" / "python.exe",
        REPO_ROOT / ".venv" / "bin" / "python",
    ):
        if cand.exists():
            return str(cand)
    return sys.executable


def _resolve_playwright_python(venv_py: str) -> Optional[str]:
    if _has_module(venv_py, "playwright.sync_api") and _has_module(venv_py, "pytest"):
        return venv_py

    candidates: List[str] = [sys.executable]
    for name in ("python", "python3", "py"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    if os.name == "nt":
        local_apps = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WindowsApps"
        if local_apps.exists():
            for exe in sorted(local_apps.glob("PythonSoftwareFoundation.Python.*/python.exe")):
                candidates.append(str(exe))
            win_py = local_apps / "python.exe"
            if win_py.exists():
                candidates.append(str(win_py))

    seen: set[str] = set()
    for cand in candidates:
        norm = str(Path(cand)).lower()
        if norm in seen:
            continue
        seen.add(norm)
        if _has_module(cand, "playwright.sync_api") and _has_module(cand, "pytest"):
            return cand
    return None


def _run_pytest(python_exe: str, pytest_args: List[str], label: str) -> int:
    cmd = [python_exe, "-m", "pytest", *pytest_args]
    print(f"[run_e2e] {label}: {' '.join(cmd)}", flush=True)
    proc = subprocess.run(cmd, cwd=str(REPO_ROOT), check=False)
    return int(proc.returncode)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run Lemma Stage 1 E2E tests.")
    parser.add_argument("--smoke-only", action="store_true", help="Run only tests/e2e/test_harness_smoke.py")
    parser.add_argument("--api-only", action="store_true", help="Run only non-browser E2E tests (-m 'not browser')")
    parser.add_argument("--browser-only", action="store_true", help="Run only Playwright browser E2E tests (-m browser)")
    parser.add_argument("-k", dest="keyword", default="", help="Optional pytest -k filter expression")
    parser.add_argument("-v", "--verbose", action="store_true", help="Verbose pytest output")
    args = parser.parse_args(argv)

    if args.api_only and args.browser_only:
        parser.error("--api-only and --browser-only cannot be combined.")

    target = "tests/e2e/test_harness_smoke.py" if args.smoke_only else "tests/e2e"
    common_flags = ["-v"] if args.verbose else ["-q"]
    if args.keyword:
        common_flags.extend(["-k", args.keyword])

    venv_py = _resolve_venv_python()

    # Fast path when .venv itself has Playwright and full E2E is requested
    if not args.api_only and not args.browser_only and _has_module(venv_py, "playwright.sync_api"):
        return _run_pytest(venv_py, [target, *common_flags], "Full E2E (.venv)")

    exit_code = 0
    if not args.browser_only:
        rc = _run_pytest(venv_py, [target, "-m", "not browser", *common_flags], "API & WS E2E")
        if rc != 0:
            exit_code = rc

    if not args.api_only:
        pw_py = _resolve_playwright_python(venv_py)
        if pw_py is None:
            print(
                "[run_e2e] ERROR: No Python interpreter with pytest + playwright.sync_api found.",
                file=sys.stderr,
            )
            return 1
        rc = _run_pytest(pw_py, [target, "-m", "browser", *common_flags], "Browser E2E (Playwright)")
        if rc != 0:
            exit_code = rc

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
