"""Guards for the public web demo (enabled by ``DEMO_MODE=true``).

Blocks routes that would change shared state or LLM keys, and caps uploads so a
single visitor cannot exhaust the LLM quota.
"""

from __future__ import annotations

import os
import re
import threading
import time
from typing import Dict, Mapping, Optional

import fitz
from fastapi import HTTPException

from config.settings import settings

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 30
MAX_UPLOADS_PER_USER_PER_DAY = 2
MAX_UPLOADS_PER_DAY = 20

_LOCAL_HOSTS = frozenset({"", "localhost", "127.0.0.1", "::1", "[::1]", "0.0.0.0", "testserver"})
_CLOUD_ENV_VARS = ("SPACE_ID", "SPACE_HOST", "RAILWAY_ENVIRONMENT", "RAILWAY_PROJECT_ID", "RENDER", "FLY_APP_NAME", "K_SERVICE")

_BLOCKED_ROUTES = (
    (re.compile(r"^/api/settings/llm(/.*)?$"), {"PUT", "POST", "PATCH", "DELETE"}),
    (re.compile(r"^/api/courses/[^/]+$"), {"PATCH", "DELETE"}),
    (re.compile(r"^/api/documents/[^/]+$"), {"DELETE"}),
    (re.compile(r"^/api/users/[^/]+$"), {"DELETE"}),
    (re.compile(r"^/api/users/[^/]+/reset$"), {"POST"}),
)

# Confirmed Tier-2 UI actions that would change shared data or keys.
BLOCKED_UI_OPS = frozenset({
    "delete_course",
    "delete_document",
    "remove_course_doc",
    "delete_user_profile",
    "reset_user_profile",
    "delete_llm_key",
})


def _extract_hostname(raw_host: str) -> str:
    host = raw_host.split(",", 1)[0].strip().lower()
    if not host:
        return ""
    if host.startswith("["):
        end = host.find("]")
        return host[: end + 1] if end != -1 else host
    if ":" in host:
        return host.rsplit(":", 1)[0].strip()
    return host


def is_demo_active(headers: Optional[Mapping[str, str]] = None) -> bool:
    """Return True when DEMO_MODE is enabled, running on a cloud host, or served over a public web host."""
    if settings.demo_mode:
        return True
    if os.getenv("DEMO_MODE", "").strip().lower() in {"0", "false", "no"}:
        return False
    if any(os.getenv(var, "").strip() for var in _CLOUD_ENV_VARS):
        return True
    if headers is not None:
        raw_host = headers.get("x-forwarded-host") or headers.get("host") or ""
        hostname = _extract_hostname(str(raw_host))
        if hostname and hostname not in _LOCAL_HOSTS:
            return True
    return False


def is_blocked_route(method: str, path: str) -> bool:
    upper = method.upper()
    return any(upper in methods and pattern.match(path) for pattern, methods in _BLOCKED_ROUTES)


class UploadQuota:
    """In-memory daily upload counters. Reset at UTC midnight or on restart."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._day = ""
        self._per_user: Dict[str, int] = {}
        self._total = 0

    def check_and_count(self, user_id: str, file_name: str, raw_bytes: bytes) -> None:
        if len(raw_bytes) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Demo uploads are limited to {MAX_UPLOAD_BYTES // (1024 * 1024)} MB per file.",
            )
        if file_name.lower().endswith(".pdf"):
            try:
                with fitz.open(stream=raw_bytes, filetype="pdf") as doc:
                    pages = doc.page_count
            except Exception:
                raise HTTPException(status_code=400, detail="Could not read the PDF file.")
            if pages > MAX_PDF_PAGES:
                raise HTTPException(
                    status_code=413,
                    detail=f"Demo uploads are limited to {MAX_PDF_PAGES} PDF pages (this file has {pages}).",
                )

        uid = user_id.strip() or "anonymous"
        with self._lock:
            today = time.strftime("%Y-%m-%d", time.gmtime())
            if today != self._day:
                self._day, self._per_user, self._total = today, {}, 0
            if self._total >= MAX_UPLOADS_PER_DAY:
                raise HTTPException(status_code=429, detail="The demo has reached today's upload limit.")
            if self._per_user.get(uid, 0) >= MAX_UPLOADS_PER_USER_PER_DAY:
                raise HTTPException(
                    status_code=429,
                    detail=f"Demo visitors can upload {MAX_UPLOADS_PER_USER_PER_DAY} files per day.",
                )
            self._per_user[uid] = self._per_user.get(uid, 0) + 1
            self._total += 1


upload_quota = UploadQuota()
