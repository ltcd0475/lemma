"""Isolated E2E backend & Vite frontend server harnesses for Lemma Stage 1."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple
import urllib.error
import urllib.request


def find_free_port(host: str = "127.0.0.1") -> int:
    """Bind an ephemeral TCP port on ``host`` and return the port number."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        sock.listen(1)
        return int(sock.getsockname()[1])


def _wait_http_ready(url: str, timeout: float = 25.0, interval: float = 0.15) -> None:
    """Poll ``url`` until it returns HTTP 200 or raise TimeoutError."""
    deadline = time.monotonic() + timeout
    last_err: Optional[Exception] = None
    while time.monotonic() < deadline:
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                if 200 <= resp.status < 300:
                    return
        except Exception as exc:  # pragma: no cover - transient startup error
            last_err = exc
        time.sleep(interval)
    raise TimeoutError(f"Timed out waiting for {url} to return HTTP 200 (last error: {last_err})")


def _kill_process_tree(proc: subprocess.Popen[Any]) -> None:
    """Terminate a subprocess and its descendant tree cleanly on Windows or POSIX."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=10,
            )
        except Exception:
            pass
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
    try:
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=3)
        except Exception:
            pass


class _Deterministic384Embedder:
    """Offline 384-d unit-normalized token-hash embedder matching LocalFastEmbedder API."""

    DIM = 384
    DEFAULT_MODEL = "deterministic-e2e-384"

    def __init__(self, model_name: str = DEFAULT_MODEL, batch_size: int = 256) -> None:
        self.model_name = model_name
        self.batch_size = batch_size

    @classmethod
    def _embed_one(cls, text: str) -> List[float]:
        vec = [0.0] * cls.DIM
        raw = str(text or "").lower().strip()
        tokens = re.findall(r"[a-z0-9_à-ỹ]+", raw)
        if not tokens and raw:
            tokens = [raw[i : i + 2] for i in range(max(1, len(raw) - 1))]
        if not tokens:
            vec[0] = 1.0
            return vec

        for tok in tokens:
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "little") % cls.DIM
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            weight = 1.0 + (digest[5] / 255.0) * 0.5
            vec[idx] += sign * weight
            # Add bigram-like secondary projection for richer cosine overlap
            idx2 = int.from_bytes(digest[6:10], "little") % cls.DIM
            sign2 = 1.0 if (digest[10] & 1) == 0 else -1.0
            vec[idx2] += 0.5 * sign2

        norm = math.sqrt(sum(v * v for v in vec))
        if norm <= 1e-12:
            vec[0] = 1.0
            return vec
        return [v / norm for v in vec]

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        return [self._embed_one(t) for t in texts]

    def embed_query(self, text: str) -> List[float]:
        return self._embed_one(text)


@dataclass
class _FakeChatChunk:
    """Streaming chunk object exposing ``.content`` for ``coerce_text_content``."""

    content: str


@dataclass
class _FakeAIMessage:
    """Invoke result object exposing ``.content`` and metadata dicts."""

    content: str
    response_metadata: Dict[str, Any] = field(default_factory=dict)
    additional_kwargs: Dict[str, Any] = field(default_factory=dict)


class FakeChatModel:
    """Deterministic programmable chat model supporting ``.invoke`` and ``.stream``.

    Implemented as a genuine Python class (not ``unittest.mock.MagicMock``) so
    ``BaseAgent._stream_messages`` exercises real chunked streaming.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.recorded_prompts: List[str] = []
        self.next_responses: List[str] = []
        self.keyword_rules: List[Tuple[str, str]] = []

    def reset(self) -> None:
        with self._lock:
            self.recorded_prompts.clear()
            self.next_responses.clear()
            self.keyword_rules.clear()

    def queue_response(self, response: str) -> None:
        with self._lock:
            self.next_responses.append(str(response))

    def add_keyword_rule(self, keyword: str, response: str) -> None:
        with self._lock:
            self.keyword_rules.append((str(keyword), str(response)))

    @staticmethod
    def _flatten_messages(messages: Any) -> str:
        if isinstance(messages, str):
            return messages
        if not isinstance(messages, (list, tuple)):
            return str(getattr(messages, "content", messages))

        parts: List[str] = []
        for msg in messages:
            if isinstance(msg, tuple) and len(msg) >= 2:
                role, content = msg[0], msg[1]
            elif isinstance(msg, dict):
                role = msg.get("role") or msg.get("type") or "message"
                content = msg.get("content", "")
            else:
                role = getattr(msg, "type", None) or getattr(msg, "role", "message")
                content = getattr(msg, "content", str(msg))

            if isinstance(content, list):
                text_bits = []
                for item in content:
                    if isinstance(item, dict) and item.get("type") == "text":
                        text_bits.append(str(item.get("text", "")))
                    elif isinstance(item, str):
                        text_bits.append(item)
                flat_content = "\n".join(text_bits)
            else:
                flat_content = str(content)
            parts.append(f"[{role}] {flat_content}")
        return "\n".join(parts)

    def _default_quiz_json(self, prompt_lower: str) -> str:
        is_en = "write title, every question" in prompt_lower
        if is_en:
            payload = {
                "title": "E2E Diagnostic Quiz",
                "questions": [
                    {
                        "question": "Which equation defines an eigenvalue lambda of matrix A with non-zero eigenvector v?",
                        "options": ["Av = lambda * v", "A + v = lambda", "det(A) = v", "A^T = lambda * I"],
                        "answer_idx": 0,
                        "explanation": "By definition, A multiplies eigenvector v by scalar eigenvalue lambda: Av = lambda v.",
                        "concept_id": "Eigenvalue",
                        "difficulty": "easy",
                    },
                    {
                        "question": "Which polynomial equation finds the eigenvalues of matrix A?",
                        "options": ["det(A) = 0", "det(A - lambda*I) = 0", "trace(A) = lambda", "A*I = 0"],
                        "answer_idx": 1,
                        "explanation": "Non-zero solutions to (A - lambda*I)v = 0 exist iff det(A - lambda*I) = 0.",
                        "concept_id": "Eigenvalue",
                        "difficulty": "medium",
                    },
                    {
                        "question": "If det(A) = 6 for a 2x2 matrix, what can you conclude about its eigenvalues?",
                        "options": [
                            "Every eigenvalue equals 6",
                            "The product of its eigenvalues equals 6",
                            "No eigenvalues exist",
                            "All eigenvectors are zero",
                        ],
                        "answer_idx": 1,
                        "explanation": "The determinant equals the product of eigenvalues, not an individual eigenvalue.",
                        "concept_id": "Eigenvalue",
                        "difficulty": "hard",
                    },
                ],
            }
        else:
            payload = {
                "title": "E2E Diagnostic Quiz",
                "questions": [
                    {
                        "question": "Phương trình nào định nghĩa trị riêng lambda của ma trận A với vector riêng v khác 0?",
                        "options": ["Av = lambda * v", "A + v = lambda", "det(A) = v", "A^T = lambda * I"],
                        "answer_idx": 0,
                        "explanation": "Theo định nghĩa, Av = lambda v với vector riêng v khác 0.",
                        "concept_id": "Eigenvalue",
                        "difficulty": "easy",
                    },
                    {
                        "question": "Để tìm các trị riêng của ma trận A, ta giải phương trình nào?",
                        "options": ["det(A) = 0", "det(A - lambda*I) = 0", "trace(A) = lambda", "A*I = 0"],
                        "answer_idx": 1,
                        "explanation": "Phương trình đặc trưng là det(A - lambda*I) = 0.",
                        "concept_id": "Eigenvalue",
                        "difficulty": "medium",
                    },
                    {
                        "question": "Nếu det(A) = 6 với ma trận 2x2, khẳng định nào đúng về trị riêng?",
                        "options": [
                            "Mọi trị riêng đều bằng 6",
                            "Tích các trị riêng bằng 6",
                            "Ma trận không có trị riêng",
                            "Vector riêng bằng 0",
                        ],
                        "answer_idx": 1,
                        "explanation": "Định thức det(A) bằng tích các trị riêng chứ không phải bản thân một trị riêng.",
                        "concept_id": "Eigenvalue",
                        "difficulty": "hard",
                    },
                ],
            }
        return json.dumps(payload, ensure_ascii=False)

    def _resolve_response(self, prompt_text: str) -> str:
        lower = prompt_text.lower()
        # 1. Health check probe and internal pipeline prompts must never consume programmable test queues
        if "say 'ok'" in lower and len(prompt_text) < 240:
            return "OK"

        if "strict semantic matching api" in lower:
            return '{"best_parent_ids": []}'

        if "rigorous assessment generator" in lower:
            return self._default_quiz_json(lower)

        if "expert technical summarizer" in lower:
            return '{"summary": "- Verified E2E summary"}'

        if (
            "teaching_beats" in lower
            and ("knowledge_graph" in lower or "strict curriculum boundary planner" in lower)
            and "[live workspace telemetry]" not in lower
        ):
            src_match = re.search(
                r"\[SOURCE TEXT TO ANALYZE\]:\s*(.*?)\s*(?:---|### STRICT JSON)",
                prompt_text,
                flags=re.DOTALL | re.IGNORECASE,
            )
            src_snippet = (src_match.group(1).strip() if src_match else "")
            if not src_snippet:
                concept_name = "Eigenvalue"
                concept_vn = "Trị riêng"
                beat_title = "Khái niệm Trị riêng"
                beat_title_en = "Eigenvalue Intuition"
                start_anchor = "An eigenvalue lambda"
            else:
                cleaned_lines: List[str] = []
                context_section = ""
                for ln in src_snippet.splitlines():
                    s_ln = ln.strip()
                    if not s_ln:
                        continue
                    ctx_m = re.match(r"^\[Pedagogical Context:\s*(.+?)\]$", s_ln, flags=re.IGNORECASE)
                    if ctx_m:
                        if ">" in ctx_m.group(1):
                            context_section = ctx_m.group(1).split(">", 1)[1].strip()
                        continue
                    cleaned_lines.append(s_ln)
                body_text = "\n".join(cleaned_lines).strip()
                first_line = (
                    cleaned_lines[0].strip(" #*\t-")
                    if cleaned_lines
                    else (context_section or "Section Concept")
                )
                tokens = re.findall(r"[A-Za-z0-9À-ỹ]+", first_line)[:4]
                concept_name = " ".join(tokens).strip() or f"Concept_{hashlib.md5(src_snippet.encode('utf-8')).hexdigest()[:6]}"
                if concept_name.lower() in {"eigenvalue", "trị riêng"}:
                    sec_clean = re.sub(
                        r"^(?:Section|Mục)\s+[0-9.]+\s*[:.\-–—]\s*",
                        "",
                        context_section,
                        flags=re.IGNORECASE,
                    ).strip()
                    concept_name = (
                        f"{concept_name} {sec_clean}".strip()
                        if sec_clean and sec_clean.lower() not in {"eigenvalue", "trị riêng"}
                        else f"{concept_name}_{hashlib.md5(src_snippet.encode('utf-8')).hexdigest()[:6]}"
                    )
                concept_vn = concept_name
                beat_title = f"Khái niệm {concept_name}"
                beat_title_en = f"{concept_name} Core"
                start_anchor = " ".join((body_text or src_snippet).split()[:6]) or concept_name
            return json.dumps(
                {
                    "main_entities": [concept_name],
                    "teaching_beats": [
                        {
                            "beat_id": "beat_1",
                            "title": beat_title,
                            "title_en": beat_title_en,
                            "archetype": "definition_formula",
                            "start_anchor": start_anchor,
                            "needs_simulation": False,
                        }
                    ],
                    "knowledge_graph": {
                        "nodes": [
                            {
                                "name": concept_name,
                                "name_vn": concept_vn,
                                "type": "concept",
                                "description": f"Core concept extracted for {concept_name}",
                            }
                        ],
                        "edges": [],
                    },
                },
                ensure_ascii=False,
            )

        if (
            "strict data extraction api" in lower
            and "qa_pairs" in lower
            and "[live workspace telemetry]" not in lower
        ):
            return json.dumps(
                {
                    "qa_pairs": [
                        {
                            "question": "Khái niệm trọng tâm trong phần này là gì?",
                            "key_knowledge": "Nội dung trình bày định nghĩa, cơ chế và ví dụ cốt lõi của mục học.",
                        },
                        {
                            "question": "What is the core concept explained in this section?",
                            "key_knowledge": "This section introduces the core definition, mechanism, and canonical examples.",
                        },
                    ]
                },
                ensure_ascii=False,
            )

        if (
            ("executive briefing" in lower or "source briefing" in lower)
            and "[live workspace telemetry]" not in lower
        ):
            return json.dumps(
                {
                    "synopsis": "Briefing for Calculus & Linear Algebra covering Matrix, Eigenvalue, and Gradient Descent.",
                    "key_themes": ["Av = lambda v", "det(A - lambda I) = 0"],
                    "key_takeaways": ["Av = lambda v", "det(A - lambda I) = 0"],
                    "podcast_script": "Welcome to your concise E2E source briefing covering the main sections.",
                },
                ensure_ascii=False,
            )

        if (
            ("disciplinecategory" in lower or ("sub_discipline" in lower and "math_density" in lower))
            and "json" in lower
            and "[live workspace telemetry]" not in lower
        ):
            if any(
                k in lower
                for k in (
                    "luật",
                    "hợp đồng",
                    "hiến pháp",
                    "pháp lý",
                    "vụ án",
                    "tòa án",
                    "constitutional",
                    "statute",
                    "tort",
                    "contract",
                )
            ):
                cat, sub = "humanities_law", "Law & Humanities"
                m_d, c_d, d_d = 0.05, 0.0, 0.35
                board_ops = ["diagram_flow", "pin_excerpt", "note"]
                code_wb, sym_math = False, False
            elif any(k in lower for k in ("kinh tế", "macroeconomics", "gdp", "inflation", "monetary", "fiscal", "tài chính")):
                cat, sub = "economics_finance", "Economics & Finance"
                m_d, c_d, d_d = 0.35, 0.05, 0.45
                board_ops = ["diagram_flow", "pin_excerpt", "note"]
                code_wb, sym_math = False, False
            elif any(k in lower for k in ("xã hội", "sociology", "psychology", "political", "chính trị")):
                cat, sub = "social_sciences", "Social Sciences"
                m_d, c_d, d_d = 0.15, 0.0, 0.35
                board_ops = ["diagram_flow", "pin_excerpt", "note"]
                code_wb, sym_math = False, False
            elif any(k in lower for k in ("python", "algorithm", "thuật toán", "lập trình", "data structure", "binary tree")):
                cat, sub = "computer_science", "Computer Science"
                m_d, c_d, d_d = 0.45, 0.85, 0.45
                board_ops = ["write_eq", "diagram_flow", "pin_simulation"]
                code_wb, sym_math = True, True
            elif any(k in lower for k in ("pharmacology", "anatomy", "biology", "dược lý", "giải phẫu", "sinh học", "y khoa")):
                cat, sub = "medicine_biology", "Medicine & Biology"
                m_d, c_d, d_d = 0.15, 0.0, 0.55
                board_ops = ["diagram_flow", "pin_figure", "note"]
                code_wb, sym_math = False, False
            else:
                cat, sub = "stem_theoretical", "Mathematics & Theoretical STEM"
                m_d, c_d, d_d = 0.85, 0.15, 0.35
                board_ops = ["write_eq", "transform_eq", "plot_math"]
                code_wb, sym_math = False, True
            return json.dumps(
                {
                    "category": cat,
                    "sub_discipline": sub,
                    "confidence": 0.88,
                    "math_density": m_d,
                    "code_density": c_d,
                    "diagram_density": d_d,
                    "detected_keywords": [sub],
                    "recommended_depth": "deep",
                    "recommended_board_ops": board_ops,
                    "supports_code_workbench": code_wb,
                    "supports_symbolic_math": sym_math,
                    "pedagogical_notes": f"Deterministic E2E profile for {sub}",
                },
                ensure_ascii=False,
            )

        if (
            ("project_suggestions" in lower or ("suggestions" in lower and "estimated_minutes" in lower and "project_type" in lower))
            and "json" in lower
            and "[live workspace telemetry]" not in lower
        ):
            explicit_en_tag = bool(re.search(r'\blanguage["\']?\s*[:=]\s*["\']?en\b', lower))
            explicit_vi_tag = bool(re.search(r'\blanguage["\']?\s*[:=]\s*["\']?vi\b', lower))
            unquoted_text = re.sub(r'"[^"]*"|\'[^\']*\'', " ", prompt_text)
            unquoted_lower = unquoted_text.lower()
            explicit_vi_phrase = (
                "in vietnamese" in unquoted_lower
                or "write in vietnamese" in unquoted_lower
                or "tiếng việt" in unquoted_lower
                or "bằng tiếng việt" in unquoted_lower
            )
            explicit_en_phrase = (
                "in english" in unquoted_lower
                or "write in english" in unquoted_lower
                or "bằng tiếng anh" in unquoted_lower
            )
            has_vi_text = bool(
                re.search(
                    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩ"
                    r"òóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]",
                    unquoted_text,
                    flags=re.IGNORECASE,
                )
            ) or any(tok in unquoted_lower for tok in ("gợi ý", "đồ án", "ngành", "trả về", "viết bằng"))
            if explicit_en_tag:
                is_en = True
            elif explicit_vi_tag or explicit_vi_phrase:
                is_en = False
            elif explicit_en_phrase:
                is_en = True
            elif has_vi_text:
                is_en = False
            else:
                is_en = ("academic english" in lower or "english" in lower) and "vietnamese" not in lower
            is_law_hum = any(
                k in lower
                for k in ("humanities_law", "social_sciences", "economics_finance", "luật", "kinh tế", "nhân văn")
            )
            p_disc = (
                "humanities_law"
                if "humanities_law" in lower
                else ("economics_finance" if "economics_finance" in lower else "stem_theoretical")
            )
            p_type = "case_analysis" if is_law_hum else "applied_modeling"
            if is_en:
                suggestions_payload = [
                    {
                        "suggestion_id": f"sug_{p_disc}_1",
                        "title": "Case Analysis & Comparative Critique" if is_law_hum else "Quantitative Modeling & Simulation",
                        "summary": (
                            "Synthesize legal arguments, source citations, and counter-arguments."
                            if is_law_hum
                            else "Build an analytical model and validate parameter behavior."
                        ),
                        "project_type": p_type,
                        "discipline": p_disc,
                        "difficulty": "starter",
                        "deliverables": ["Analysis Brief" if is_law_hum else "Model Report"],
                        "estimated_minutes": 45,
                    },
                    {
                        "suggestion_id": f"sug_{p_disc}_2",
                        "title": "Policy & Case Precedent Matrix" if is_law_hum else "Stepwise Applied Toolkit",
                        "summary": (
                            "Compare statutory clauses and multi-perspective reasoning."
                            if is_law_hum
                            else "Implement empirical problem workflows chapter by chapter."
                        ),
                        "project_type": p_type,
                        "discipline": p_disc,
                        "difficulty": "intermediate",
                        "deliverables": ["Comparative Matrix" if is_law_hum else "Code & Verification Suite"],
                        "estimated_minutes": 75,
                    },
                    {
                        "suggestion_id": f"sug_{p_disc}_3",
                        "title": "Comprehensive Capstone Inquiry" if is_law_hum else "Full-Course Integrated System",
                        "summary": (
                            "Consolidate the full theoretical framework in a critical essay."
                            if is_law_hum
                            else "Integrate chapter modules into an end-to-end simulation."
                        ),
                        "project_type": p_type,
                        "discipline": p_disc,
                        "difficulty": "advanced",
                        "deliverables": ["Capstone Synthesis Report"],
                        "estimated_minutes": 120,
                    },
                ]
            else:
                suggestions_payload = [
                    {
                        "suggestion_id": f"sug_{p_disc}_1",
                        "title": "Phân tích tình huống & phản biện đối chiếu" if is_law_hum else "Mô hình hóa & mô phỏng định lượng",
                        "summary": "Tổng hợp luận điểm, trích dẫn nguồn và phản biện." if is_law_hum else "Xây dựng mô hình giải tích và kiểm chứng tham số.",
                        "project_type": p_type,
                        "discipline": p_disc,
                        "difficulty": "starter",
                        "deliverables": ["Hồ sơ phân tích" if is_law_hum else "Báo cáo mô hình"],
                        "estimated_minutes": 45,
                    },
                    {
                        "suggestion_id": f"sug_{p_disc}_2",
                        "title": "Bản tóm lược chính sách & án lệ đối chiếu" if is_law_hum else "Bộ công cụ thực hành từng bước",
                        "summary": "Đối chiếu điều khoản và lập luận đa chiều." if is_law_hum else "Triển khai bài toán thực nghiệm theo từng chương.",
                        "project_type": p_type,
                        "discipline": p_disc,
                        "difficulty": "intermediate",
                        "deliverables": ["Ma trận đối chiếu" if is_law_hum else "Mã nguồn & kiểm thử"],
                        "estimated_minutes": 75,
                    },
                    {
                        "suggestion_id": f"sug_{p_disc}_3",
                        "title": "Nghiên cứu chuyên đề tổng hợp" if is_law_hum else "Hệ thống tích hợp toàn khóa",
                        "summary": "Tổng kết toàn bộ khung lý thuyết qua bài luận phản biện." if is_law_hum else "Kết nối các chương thành mô phỏng hoàn chỉnh.",
                        "project_type": p_type,
                        "discipline": p_disc,
                        "difficulty": "advanced",
                        "deliverables": ["Báo cáo tổng hợp"],
                        "estimated_minutes": 120,
                    },
                ]
            return json.dumps({"suggestions": suggestions_payload}, ensure_ascii=False)

        with self._lock:
            if self.next_responses:
                return self.next_responses.pop(0)
            for pattern, reply in self.keyword_rules:
                if pattern.lower() in lower:
                    return reply

        if (
            "you are simulationagent" in lower
            or ("interactive html5" in lower and "html_code" in lower)
            or ("single-file html5" in lower and "simulation" in lower)
        ):
            return json.dumps(
                {
                    "title": "Eigenvalue Scaling Sandbox",
                    "description": "Explore how matrix A scales eigenvector v.",
                    "html_code": (
                        "<!DOCTYPE html><html><body>"
                        "<canvas id='e2e-sim' width='400' height='220'></canvas>"
                        "<input id='lambda' type='range' min='-5' max='5' step='0.5' value='2' />"
                        "<script>"
                        "const c=document.getElementById('e2e-sim');"
                        "const inp=document.getElementById('lambda');"
                        "if(inp){inp.addEventListener('input',()=>{"
                        "window.parent.postMessage({type:'OMNI_SIMULATION_CHANGE',values:{lambda:parseFloat(inp.value)}},'*');"
                        "});}"
                        "</script>"
                        "</body></html>"
                    ),
                    "parameters": [
                        {
                            "name": "lambda",
                            "label": "Eigenvalue λ",
                            "min_val": -5,
                            "max_val": 5,
                            "default_val": 2,
                            "step": 0.5,
                        }
                    ],
                    "target_param": "lambda",
                    "target_value": 2.0,
                },
                ensure_ascii=False,
            )

        m_prof = re.search(r"active profile:\s*discipline=([a-z_]+)", lower)
        m_tel = re.search(r"\bdiscipline=([a-z_]+)", lower)
        active_disc = m_prof.group(1) if m_prof else (m_tel.group(1) if m_tel else "")

        if active_disc in {"humanities_law", "social_sciences", "economics_finance"}:
            flow_payload = json.dumps(
                {
                    "op": "diagram_flow",
                    "title": "Khung lập luận & đối chiếu",
                    "nodes": [
                        {"id": "claim", "label": "Luận điểm chính", "tone": "cobalt"},
                        {"id": "cite", "label": "Trích dẫn đối chiếu", "tone": "emerald"},
                        {"id": "counter", "label": "Tình huống phản biện", "tone": "amber"},
                    ],
                    "edges": [
                        {"from": "claim", "to": "cite", "label": "căn cứ"},
                        {"from": "cite", "to": "counter", "label": "kiểm chứng"},
                    ],
                },
                ensure_ascii=False,
            )
            cite_payload = json.dumps(
                {
                    "op": "pin_excerpt",
                    "title": "Trích dẫn đối chiếu",
                    "markdown": "Nguyên tắc cân bằng quyền và nghĩa vụ trong bối cảnh áp dụng thực tiễn.",
                },
                ensure_ascii=False,
            )
            note_payload = json.dumps(
                {
                    "op": "note",
                    "title": "Tình huống phản biện",
                    "text": "Nếu điều kiện ngoại lệ xảy ra, giả định ban đầu cần được giới hạn phạm vi áp dụng.",
                },
                ensure_ascii=False,
            )
            return (
                f"[[BOARD:{flow_payload}]] [[BOARD:{cite_payload}]] [[BOARD:{note_payload}]] "
                "Thầy đã tóm tắt sơ đồ lập luận, trích dẫn đối chiếu và tình huống phản biện cho chuyên ngành này."
            )

        if active_disc in {"stem_theoretical", "computer_science", "engineering_applied"}:
            eq_payload = json.dumps(
                {
                    "op": "write_eq",
                    "title": "Biểu thức trọng tâm",
                    "latex": "A v = \\lambda v",
                },
                ensure_ascii=False,
            )
            plot_payload = json.dumps(
                {
                    "op": "plot_math",
                    "title": "Đồ thị minh họa",
                    "functions": [{"expr": "x^2 - 2", "label": "x^2 - 2"}],
                    "x_domain": [-3, 3],
                },
                ensure_ascii=False,
            )
            return (
                f"[[BOARD:{eq_payload}]] [[BOARD:{plot_payload}]] "
                "Thầy đã viết công thức và dựng đồ thị trực quan trên bảng nháp để em kiểm chứng."
            )

        return (
            "Thầy đã xem ngữ cảnh bài học hiện tại về Trị riêng (Eigenvalue: $Av = \\lambda v$). "
            "Lưu ý đừng nhầm định thức $\\det(A)$ với bản thân trị riêng $\\lambda$."
        )

    @staticmethod
    def _chunk_text(text: str, chunk_size: int = 24) -> List[str]:
        if not text:
            return [""]
        # Keep directive brackets unbroken in single chunks when present so parsers see clean tokens
        if "[[" in text and "]]" in text:
            pieces = re.split(r"(\[\[.*?\]\])", text, flags=re.DOTALL)
            chunks: List[str] = []
            for piece in pieces:
                if not piece:
                    continue
                if piece.startswith("[[") and piece.endswith("]]"):
                    chunks.append(piece)
                else:
                    for i in range(0, len(piece), chunk_size):
                        chunks.append(piece[i : i + chunk_size])
            return chunks or [text]
        return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]

    def invoke(self, messages: Any, **kwargs: Any) -> _FakeAIMessage:
        prompt_text = self._flatten_messages(messages)
        with self._lock:
            self.recorded_prompts.append(prompt_text)
        reply = self._resolve_response(prompt_text)
        return _FakeAIMessage(content=reply)

    def stream(self, messages: Any, **kwargs: Any) -> Iterator[_FakeChatChunk]:
        prompt_text = self._flatten_messages(messages)
        with self._lock:
            self.recorded_prompts.append(prompt_text)
        reply = self._resolve_response(prompt_text)
        for chunk in self._chunk_text(reply):
            yield _FakeChatChunk(content=chunk)


def _clear_ws_module_state() -> None:
    """Reset module-level caches and trackers in ``api.routes.ws`` between test runs."""
    import api.routes.ws as ws_mod

    known_dicts = [
        "_PROACTIVE_CACHE",
        "_SESSION_WIDGET_STATES",
        "_SESSION_BOARD_STATES",
        "_ACTIVE_LESSON_CANCELS",
        "_SESSION_CONTEXTS",
        "_SIM_COACHING_TRACKER",
        "_TELEMETRY_OBSERVERS",
        "_SESSION_TELEMETRY",
        "_SESSION_TELEMETRY_STATES",
        "_SESSION_AMBIENT_COPILOT",
        "telemetry_observer",
        "_IMPLICIT_OBSERVATION_TRACKER",
        "_IMPLICIT_TRACKER",
        "_PENDING_UI_ACTIONS",
        "_UI_ACTION_STORES",
        "_UI_ACTION_HISTORY",
        "_UI_ACTION_AUDIT",
    ]
    for attr in known_dicts:
        obj = getattr(ws_mod, attr, None)
        if isinstance(obj, dict):
            obj.clear()
        elif hasattr(obj, "clear") and callable(obj.clear):
            try:
                obj.clear()
            except Exception:
                pass

    mgr = getattr(ws_mod, "manager", None)
    if mgr is not None:
        if isinstance(getattr(mgr, "active_connections", None), dict):
            mgr.active_connections.clear()
        if isinstance(getattr(mgr, "_locks", None), dict):
            mgr._locks.clear()


class IsolatedE2EBackend:
    """Runs the genuine FastAPI + LearningApplication + RuntimeEngine stack in tmp_path."""

    def __init__(
        self,
        tmp_dir: Path | str,
        port: int = 0,
        host: str = "127.0.0.1",
        seed: bool = True,
    ) -> None:
        self.tmp_dir = Path(tmp_dir)
        self.assets_dir = self.tmp_dir / "assets"
        self.host = host
        self.port = int(port) if port else find_free_port(host)
        self._should_seed = bool(seed)

        self.fake_llm: Optional[FakeChatModel] = None
        self.graph_db: Any = None
        self.vector_db: Any = None
        self.asset_store: Any = None
        self.llm_service: Any = None
        self.support_agent: Any = None
        self.multi_agent_runtime: Any = None
        self.runtime_engine: Any = None
        self.ingestion_service: Any = None
        self.facade: Any = None
        self.container: Any = None
        self.app: Any = None
        self.seeded_data: Dict[str, Any] = {}

        self._server: Any = None
        self._thread: Optional[threading.Thread] = None
        self._started = False

        # Saved monkeypatch originals
        self._orig_open_driver: Any = None
        self._orig_try_connect_remote: Any = None
        self._orig_local_fast_embedder: Any = None
        self._orig_settings_google_key: Optional[str] = None
        self._orig_env_google_key: Optional[str] = None
        self._orig_env_gemini_key: Optional[str] = None

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def ws_url(self) -> str:
        return f"ws://{self.host}:{self.port}"

    def get_recorded_prompts(self) -> List[str]:
        if self.fake_llm is None:
            return []
        return list(self.fake_llm.recorded_prompts)

    def queue_llm_response(self, response: str) -> None:
        if self.fake_llm is None:
            raise RuntimeError("Backend not started")
        self.fake_llm.queue_response(response)

    def set_keyword_rule(self, keyword: str, response: str) -> None:
        if self.fake_llm is None:
            raise RuntimeError("Backend not started")
        self.fake_llm.add_keyword_rule(keyword, response)

    def reset_llm(self) -> None:
        if self.fake_llm is not None:
            self.fake_llm.reset()

    def _apply_patches(self) -> None:
        import config.settings as settings_mod
        import database.semantic_dag as sem_mod
        import database.structural_db as struct_mod

        self._orig_open_driver = sem_mod.Neo4jManager._open_driver
        self._orig_try_connect_remote = struct_mod.QdrantVectorStore._try_connect_remote
        self._orig_local_fast_embedder = struct_mod.LocalFastEmbedder
        self._orig_settings_google_key = getattr(settings_mod.settings, "google_api_key", None)
        self._orig_env_google_key = os.environ.get("GOOGLE_API_KEY")
        self._orig_env_gemini_key = os.environ.get("GEMINI_API_KEY")

        def _offline_driver(uri: str, user: str, password: str) -> Any:
            raise RuntimeError("E2E offline isolation: Neo4j remote disabled")

        def _offline_qdrant(self_q: Any, timeout: float = 1.5) -> None:
            return None

        sem_mod.Neo4jManager._open_driver = staticmethod(_offline_driver)
        struct_mod.QdrantVectorStore._try_connect_remote = _offline_qdrant
        struct_mod.LocalFastEmbedder = _Deterministic384Embedder
        if hasattr(settings_mod, "settings"):
            settings_mod.settings.google_api_key = ""
        os.environ.pop("GOOGLE_API_KEY", None)
        os.environ.pop("GEMINI_API_KEY", None)

    def _restore_patches(self) -> None:
        import config.settings as settings_mod
        import database.semantic_dag as sem_mod
        import database.structural_db as struct_mod

        if self._orig_open_driver is not None:
            sem_mod.Neo4jManager._open_driver = self._orig_open_driver
        if self._orig_try_connect_remote is not None:
            struct_mod.QdrantVectorStore._try_connect_remote = self._orig_try_connect_remote
        if self._orig_local_fast_embedder is not None:
            struct_mod.LocalFastEmbedder = self._orig_local_fast_embedder
        if self._orig_settings_google_key is not None and hasattr(settings_mod, "settings"):
            settings_mod.settings.google_api_key = self._orig_settings_google_key
        if self._orig_env_google_key is not None:
            os.environ["GOOGLE_API_KEY"] = self._orig_env_google_key
        else:
            os.environ.pop("GOOGLE_API_KEY", None)
        if self._orig_env_gemini_key is not None:
            os.environ["GEMINI_API_KEY"] = self._orig_env_gemini_key
        else:
            os.environ.pop("GEMINI_API_KEY", None)

    def start(self) -> "IsolatedE2EBackend":
        if self._started:
            return self

        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.assets_dir.mkdir(parents=True, exist_ok=True)

        self._apply_patches()
        try:
            from fastapi import Body
            from fastapi.middleware.cors import CORSMiddleware
            from fastapi.staticfiles import StaticFiles
            import uvicorn

            from api.app import create_app
            from api.dependencies import get_learning_app, get_runtime_engine, set_container
            from application.facade import LearningApplication
            from application.ingestion_service import IngestionService
            from config.settings import Settings
            from core.container import Container
            from database.asset_store import AssetStore
            from database.entity_resolver import AnchorEntityResolver
            from database.semantic_dag import Neo4jManager
            from database.structural_db import QdrantVectorStore
            from orchestrator.llm_service import LLMService
            from runtime.agent_runtime import MultiAgentRuntime
            from runtime.engine import RuntimeEngine, SupportAgent
            from runtime.sleep_consolidator import SleepTimeConsolidator

            _clear_ws_module_state()

            self.graph_db = Neo4jManager(
                uri="bolt://127.0.0.1:19999",
                user="neo4j",
                password="e2e-unused",
                local_data_dir=str(self.tmp_dir),
            )
            self.vector_db = QdrantVectorStore(
                host="127.0.0.1",
                port=19998,
                collection_name="e2e_curriculum",
                local_data_dir=str(self.tmp_dir),
            )
            self.asset_store = AssetStore(base_dir=self.assets_dir, url_prefix="/api/assets")
            self.fake_llm = FakeChatModel()
            self.llm_service = LLMService(llm=self.fake_llm, chat_llm=self.fake_llm, key_pool=None)
            self.support_agent = SupportAgent(llm=self.fake_llm, stream_llm=self.fake_llm)
            sleep_consolidator = SleepTimeConsolidator(
                graph_db=self.graph_db,
                vector_db=self.vector_db,
                llm_service=self.llm_service,
            )
            self.multi_agent_runtime = MultiAgentRuntime(
                llm_service=self.llm_service,
                vector_db=self.vector_db,
                graph_db=self.graph_db,
                critic_enabled=False,
                stream_agent_outputs=True,
                sleep_consolidator=sleep_consolidator,
                asset_store=self.asset_store,
            )
            self.runtime_engine = RuntimeEngine(
                multi_agent_runtime=self.multi_agent_runtime,
                vector_db=self.vector_db,
                graph_db=self.graph_db,
                support_agent=self.support_agent,
                llm_service=self.llm_service,
            )

            container = Container()
            isolated_settings = Settings(local_data_dir=str(self.tmp_dir), google_api_key="")
            container.config.from_pydantic(isolated_settings)
            container._singletons["vector_db"] = self.vector_db
            container._singletons["graph_db"] = self.graph_db
            container._singletons["asset_store"] = self.asset_store
            container._singletons["ingestion_llm"] = self.fake_llm
            container._singletons["learning_llm"] = self.fake_llm
            container._singletons["qa_llm"] = self.fake_llm
            container._singletons["llm_service"] = self.llm_service
            container._singletons["support_agent"] = self.support_agent
            container._singletons["sleep_consolidator"] = sleep_consolidator
            container._singletons["multi_agent_runtime"] = self.multi_agent_runtime
            container._singletons["runtime_engine"] = self.runtime_engine

            entity_resolver = AnchorEntityResolver(
                vector_store=self.vector_db,
                graph_store=self.graph_db,
                llm_service=self.llm_service,
            )
            self.ingestion_service = IngestionService(
                vector_store=self.vector_db,
                graph_store=self.graph_db,
                llm_service=self.llm_service,
                document_processor=container.document_processor(),
                entity_resolver=entity_resolver,
                asset_store=self.asset_store,
            )
            self.facade = LearningApplication(
                ingestion=self.ingestion_service,
                runtime_engine=self.runtime_engine,
                vector_store=self.vector_db,
                graph_store=self.graph_db,
                asset_store=self.asset_store,
            )
            container._singletons["entity_resolver"] = entity_resolver
            container._singletons["ingestion_service"] = self.ingestion_service
            container._singletons["learning_application"] = self.facade
            self.container = container

            app = create_app()
            set_container(container)
            app.dependency_overrides[get_learning_app] = lambda: self.facade
            app.dependency_overrides[get_runtime_engine] = lambda: self.runtime_engine

            # Redirect /api/assets static files strictly to tmp_path/assets
            for route in app.routes:
                if getattr(route, "path", None) == "/api/assets" or getattr(route, "name", None) == "assets":
                    route.app = StaticFiles(directory=str(self.assets_dir))

            # Allow any ephemeral Vite port via CORS
            for mw in app.user_middleware:
                if mw.cls is CORSMiddleware:
                    mw.kwargs["allow_origins"] = ["*"]
            app.middleware_stack = None

            # Test-only control endpoints on the isolated test app for cross-process Playwright runners
            backend_ref = self

            @app.get("/__e2e__/seed-info")
            def _e2e_seed_info() -> Dict[str, Any]:
                return dict(backend_ref.seeded_data)

            @app.get("/__e2e__/llm/prompts")
            def _e2e_llm_prompts() -> Dict[str, Any]:
                return {"prompts": backend_ref.get_recorded_prompts()}

            @app.post("/__e2e__/llm/queue")
            def _e2e_llm_queue(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
                if "response" in payload:
                    backend_ref.queue_llm_response(str(payload["response"]))
                for item in payload.get("responses") or []:
                    backend_ref.queue_llm_response(str(item))
                return {"queued": len(backend_ref.fake_llm.next_responses) if backend_ref.fake_llm else 0}

            @app.post("/__e2e__/llm/rules")
            def _e2e_llm_rules(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
                backend_ref.set_keyword_rule(str(payload["keyword"]), str(payload["response"]))
                return {"status": "ok"}

            @app.post("/__e2e__/llm/reset")
            def _e2e_llm_reset() -> Dict[str, Any]:
                backend_ref.reset_llm()
                return {"status": "ok"}

            self.app = app

            if self._should_seed:
                from tests.e2e.seed import seed_e2e_workspace

                self.seeded_data = seed_e2e_workspace(self)

            config = uvicorn.Config(
                app,
                host=self.host,
                port=self.port,
                log_level="warning",
                access_log=False,
            )
            self._server = uvicorn.Server(config)
            self._server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
            self._thread = threading.Thread(
                target=self._server.run,
                name=f"e2e-uvicorn-{self.port}",
                daemon=True,
            )
            self._thread.start()
            _wait_http_ready(f"{self.base_url}/api/health", timeout=25.0)
            self._started = True
            return self
        except Exception:
            self.stop()
            raise

    def _drain_background_jobs(self, timeout_s: float = 5.0) -> None:
        """Cancel and join any background ingestion worker threads before closing stores."""
        svc = self.ingestion_service
        if svc is not None:
            try:
                jobs_lock = getattr(svc, "_jobs_lock", None)
                jobs = getattr(svc, "_jobs", None)
                if isinstance(jobs, dict):
                    if jobs_lock is not None:
                        with jobs_lock:
                            job_names = list(jobs.keys())
                    else:
                        job_names = list(jobs.keys())
                    for fname in job_names:
                        if hasattr(svc, "cancel_job"):
                            svc.cancel_job(fname)
            except Exception:
                pass
        deadline = time.monotonic() + timeout_s
        for th in list(threading.enumerate()):
            if th is threading.current_thread() or not th.is_alive():
                continue
            if th.name.startswith(("ingest_bg_", "bg_extract_", "stage2_bg_")):
                remaining = max(0.05, deadline - time.monotonic())
                th.join(timeout=remaining)

    def stop(self) -> None:
        try:
            self._drain_background_jobs()
            if self._server is not None:
                self._server.should_exit = True
            if self._thread is not None and self._thread.is_alive():
                self._thread.join(timeout=6.0)
            self._drain_background_jobs(timeout_s=2.0)
        finally:
            self._server = None
            self._thread = None
            try:
                _clear_ws_module_state()
            except Exception:
                pass
            if self.vector_db is not None and hasattr(self.vector_db, "close"):
                try:
                    self.vector_db.close()
                except Exception:
                    pass
            if self.graph_db is not None and hasattr(self.graph_db, "close"):
                try:
                    self.graph_db.close()
                except Exception:
                    pass
            try:
                from api.dependencies import set_container

                set_container(None)
            except Exception:
                pass
            self._restore_patches()
            self._started = False

    def __enter__(self) -> "IsolatedE2EBackend":
        return self.start()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()


class ViteFrontendServer:
    """Manages an ephemeral Vite dev server pointing ``VITE_API_BASE_URL`` at ``api_base_url``."""

    def __init__(
        self,
        api_base_url: str,
        frontend_dir: Optional[Path | str] = None,
        host: str = "127.0.0.1",
        port: int = 0,
    ) -> None:
        self.api_base_url = api_base_url.rstrip("/")
        repo_root = Path(__file__).resolve().parents[2]
        self.frontend_dir = Path(frontend_dir) if frontend_dir else (repo_root / "frontend")
        self.host = host
        self.port = int(port) if port else find_free_port(host)
        self._proc: Optional[subprocess.Popen[Any]] = None

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self, timeout: float = 35.0) -> "ViteFrontendServer":
        if self._proc is not None and self._proc.poll() is None:
            return self

        env = os.environ.copy()
        env["VITE_API_BASE_URL"] = self.api_base_url
        env["BROWSER"] = "none"

        if os.name == "nt":
            npx_bin = shutil.which("npx.cmd") or shutil.which("npx")
            cmd: Any = (
                [npx_bin, "vite", "--host", self.host, "--port", str(self.port), "--strictPort"]
                if npx_bin
                else f"npx vite --host {self.host} --port {self.port} --strictPort"
            )
            use_shell = not isinstance(cmd, list)
            creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            self._proc = subprocess.Popen(
                cmd,
                cwd=str(self.frontend_dir),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=use_shell,
                creationflags=creationflags,
            )
        else:
            npx_bin = shutil.which("npx") or "npx"
            self._proc = subprocess.Popen(
                [npx_bin, "vite", "--host", self.host, "--port", str(self.port), "--strictPort"],
                cwd=str(self.frontend_dir),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

        try:
            _wait_http_ready(self.base_url, timeout=timeout)
        except Exception:
            self.stop()
            raise
        return self

    def stop(self) -> None:
        if self._proc is not None:
            try:
                _kill_process_tree(self._proc)
            finally:
                self._proc = None

    def __enter__(self) -> "ViteFrontendServer":
        return self.start()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()


def _cli_main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run isolated Lemma E2E backend server.")
    parser.add_argument("--port", type=int, default=0, help="Port to bind (0 for ephemeral free port)")
    parser.add_argument("--host", default="127.0.0.1", help="Host interface to bind")
    parser.add_argument("--tmp-dir", required=True, help="Isolated directory for local DBs and assets")
    parser.add_argument("--no-seed", action="store_true", help="Start without deterministic workspace seed")
    args = parser.parse_args(argv)

    stop_event = threading.Event()

    def _handle_sig(_signum: int, _frame: Any) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_sig)
    signal.signal(signal.SIGTERM, _handle_sig)

    backend = IsolatedE2EBackend(
        tmp_dir=Path(args.tmp_dir),
        port=args.port,
        host=args.host,
        seed=not args.no_seed,
    )
    backend.start()
    try:
        print(f"E2E_BACKEND_READY {backend.base_url}", flush=True)
        while not stop_event.is_set():
            time.sleep(0.2)
    finally:
        backend.stop()
    return 0


if __name__ == "__main__":
    sys.exit(_cli_main())
