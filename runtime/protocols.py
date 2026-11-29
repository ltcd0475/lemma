import copy
import json
import re
from typing import Any, Dict, List, Optional

from core.schemas import AgentResult, BoardAction, CriticReport


def has_cross_doc_intent(query: str) -> bool:
    """Detect whether the learner is explicitly asking across multiple documents."""
    low = str(query or "").lower()
    return any(
        kw in low
        for kw in (
            "tài liệu khác",
            "sách khác",
            "giáo trình khác",
            "các tài liệu",
            "mọi tài liệu",
            "xuyên tài liệu",
            "so sánh hai",
            "đối chiếu tài liệu",
            "all documents",
        )
    )


def has_whole_doc_intent(query: str) -> bool:
    """Detect whether the learner asks about other sections or whole-document synthesis."""
    low = str(query or "").lower()
    return any(
        kw in low
        for kw in (
            "toàn tài liệu",
            "toàn bộ bài",
            "toàn bộ tài liệu",
            "tổng quan tài liệu",
            "các chương",
            "chương trước",
            "chương sau",
            "mục trước",
            "mục sau",
            "phần trước",
            "phần sau",
        )
    )


def has_cross_course_intent(query: str) -> bool:
    """Detect whether the learner asks to compare or search across multiple courses / the whole library."""
    low = str(query or "").lower()
    return any(
        kw in low
        for kw in (
            "các môn",
            "giữa các môn",
            "môn khác",
            "tất cả môn",
            "tất cả các môn",
            "toàn bộ kho",
            "across courses",
            "other course",
            "compare courses",
            "all courses",
        )
    )


def has_workspace_wide_intent(query: str) -> bool:
    """Detect whether the learner asks across multiple files inside the active Course Workspace."""
    low = str(query or "").lower()
    return any(
        kw in low
        for kw in (
            "cả môn",
            "toàn môn",
            "toàn bộ môn",
            "các file trong môn",
            "file khác trong môn",
            "file còn lại",
            "tài liệu khác trong môn",
            "giữa các file",
            "slide và sách",
            "whole course",
            "across workspace",
            "other file in course",
        )
    )


def has_course_nav_intent(query: str) -> bool:
    """Detect explicit natural-language intent to open/switch into a Course Workspace from Sảnh chính."""
    low = str(query or "").lower().strip()
    if not low:
        return False
    return any(
        kw in low
        for kw in (
            "vào môn",
            "mở môn",
            "chọn môn",
            "chuyển sang môn",
            "học môn",
            "bắt đầu môn",
            "bắt đầu học môn",
            "vào lớp",
            "open course",
            "enter course",
            "switch to course",
            "go to course",
            "study course",
        )
    )


def has_exercise_intent(query: str) -> bool:
    """Detect whether the learner asks for an interactive practice problem or drill."""
    low = str(query or "").lower()
    return any(
        kw in low
        for kw in (
            "bài tập",
            "cho bài",
            "cho 1 bài",
            "cho một bài",
            "cho em bài",
            "luyện tập",
            "thực hành",
            "đố em",
            "kiểm chứng lại",
            "ví dụ tự làm",
            "thử sức",
            "ra đề",
            "exercise",
            "practice problem",
            "drill",
        )
    )


def has_remediation_intent(query: str) -> bool:
    """Detect whether the learner is launching quiz/FSRS remediation or confusion clarifying."""
    low = str(query or "").lower()
    return any(
        kw in low
        for kw in (
            "giảng bù",
            "vừa làm sai",
            "gỡ rối",
            "ôn thẻ fsrs",
            "chữa bài",
            "sai phần",
        )
    )


_BARE_LATEX_SEG_SPLIT = re.compile(r"(\$\$[\s\S]*?\$\$|\$[^$\n]+\$|`[^`]+`|\[[^\]]+\]\(board:[^)]+\))")
_BARE_LATEX_PAREN_RE = re.compile(r"\(([^()\n]*\\[a-zA-Z]{2,}[^()\n]*)\)")
_BARE_LATEX_CMD_RE = re.compile(
    r"(?<![\\$a-zA-Z0-9])(\\(?:lambda|sigma|Sigma|Delta|Gamma|Omega|Theta|Phi|Psi|alpha|beta|gamma|delta|epsilon|varepsilon|theta|phi|psi|omega|mu|nu|rho|tau|pi|det|dim|rank|ker|tr|trace|diag|frac|sqrt|sum|prod|int|mathbf|mathrm|mathcal|mathbb|text|textbf|vec|hat|bar|tilde|neq|ne|leq|le|geq|ge|approx|equiv|sim|cdot|times|pm|mp|infty|partial|nabla|forall|exists|in|notin|subset|subseteq|cup|cap|rightarrow|Rightarrow|implies|iff|to|leftarrow|Leftarrow)(?![a-zA-Z])(?:\{[^{}\n]*\}|_[a-zA-Z0-9{}]+|\^[a-zA-Z0-9{}]+)*)"
)


def wrap_bare_latex_in_prose(text: Any) -> str:
    """Wrap bare LaTeX expressions (e.g. `(A - \\lambda I)`, `\\lambda_1`) in `$...$` without touching existing math/code."""
    src = coerce_text_content(text)
    if not src or "\\" not in src:
        return src
    parts = _BARE_LATEX_SEG_SPLIT.split(src)
    rebuilt: List[str] = []
    for seg in parts:
        if not seg:
            continue
        if (
            (seg.startswith("$$") and seg.endswith("$$"))
            or (seg.startswith("$") and seg.endswith("$"))
            or (seg.startswith("`") and seg.endswith("`"))
            or seg.endswith(")") and "(board:" in seg
        ):
            rebuilt.append(seg)
            continue
        wrapped = _BARE_LATEX_PAREN_RE.sub(r"$(\1)$", seg)
        sub_parts = re.split(r"(\$[^$\n]+\$)", wrapped)
        for sub in sub_parts:
            if not sub:
                continue
            if sub.startswith("$") and sub.endswith("$"):
                rebuilt.append(sub)
            else:
                rebuilt.append(_BARE_LATEX_CMD_RE.sub(r"$\1$", sub))
    return "".join(rebuilt)


def coerce_text_content(value: Any) -> str:
    """Normalize plain strings, response objects (.content), or multi-part lists into text."""
    if value is not None and not isinstance(value, (str, list)) and hasattr(value, "content"):
        value = getattr(value, "content")
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: List[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                block_type = str(item.get("type") or "").lower()
                if block_type in {"thinking", "thought"}:
                    continue
                if "text" in item and item.get("text") is not None:
                    parts.append(str(item.get("text") or ""))
                elif isinstance(item.get("content"), str):
                    parts.append(item["content"])
        return "".join(parts)
    return str(value or "")


def clean_think_tags(text: Any) -> str:
    """Remove reasoning traces emitted inside <think>...</think> blocks."""
    text_str = coerce_text_content(text)
    if not text_str:
        return ""
    return re.sub(r"<think>.*?</think>", "", text_str, flags=re.DOTALL).strip()


def strip_markdown_fences(text: Any) -> str:
    """Remove surrounding Markdown code fences from model output."""
    text_str = coerce_text_content(text)
    if not text_str:
        return ""
    pattern = r"^\s*```(?:json)?\s*(.*?)\s*```\s*$"
    match = re.match(pattern, text_str, flags=re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else text_str.strip()


def normalize_latex_markdown(text: str) -> str:
    """Normalize common malformed LLM LaTeX into KaTeX-friendly Markdown math."""
    if not text:
        return ""

    cleaned = text.strip()
    cleaned = re.sub(r"\\\[\s*", "$$\n", cleaned)
    cleaned = re.sub(r"\s*\\\]", "\n$$", cleaned)
    cleaned = re.sub(r"\\\(\s*", "$", cleaned)
    cleaned = re.sub(r"\s*\\\)", "$", cleaned)

    # Convert raw LaTeX matrix environments that were emitted without delimiters.
    cleaned = re.sub(r"(?<!\$)(\\begin\{(?:b|p|v|B|V)?matrix\})", r"$$\n\1", cleaned)
    cleaned = re.sub(r"(\\end\{(?:b|p|v|B|V)?matrix\})(?!\$)", r"\1\n$$", cleaned)

    # Repair responses that start mid-matrix, e.g. 'd_1 & 0 ... \\ ... \end{pmatrix} $$'.
    if "\\end{pmatrix}" in cleaned and "\\begin{pmatrix}" not in cleaned:
        matrix_start = re.search(r"(?m)^[^\n]*&[^\n]*(?:\\\\|\\cdots|\\ddots)", cleaned)
        if matrix_start:
            idx = matrix_start.start()
            prefix = cleaned[:idx].rstrip()
            matrix_body = cleaned[idx:].lstrip()
            matrix_body = re.sub(r"\$\$\s*$", "", matrix_body).strip()
            cleaned = f"{prefix}\n\n$$\n\\begin{{pmatrix}}\n{matrix_body}\n\\end{{pmatrix}}\n$$"

    # Ensure display math delimiters sit on their own lines for KaTeX.
    cleaned = re.sub(r"(?<!\$)\$\$(?!\$)", "\n$$\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def extract_json_object(text: str) -> str:
    """Extract the first likely JSON object from an LLM response."""
    cleaned = strip_markdown_fences(clean_think_tags(text))
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return cleaned[start:end + 1]
    return cleaned


def repair_truncated_json(text: str) -> str:
    """Best-effort repair for simple truncated JSON object responses."""
    candidate = extract_json_object(text)
    if not candidate:
        return candidate

    if candidate.count('"') % 2 != 0:
        candidate += '"'

    open_braces = candidate.count("{")
    close_braces = candidate.count("}")
    if open_braces > close_braces:
        candidate += "}" * (open_braces - close_braces)

    open_brackets = candidate.count("[")
    close_brackets = candidate.count("]")
    if open_brackets > close_brackets:
        candidate += "]" * (open_brackets - close_brackets)

    return candidate


def _sanitize_json_string_content(text: str) -> str:
    """Escape raw control chars and invalid backslash escapes inside JSON strings."""
    escaped = []
    in_string = False
    idx = 0

    while idx < len(text):
        char = text[idx]

        if char == '"':
            escaped.append(char)
            # Toggle only when quote is not escaped by an odd number of backslashes.
            backslash_count = 0
            lookbehind = idx - 1
            while lookbehind >= 0 and text[lookbehind] == "\\":
                backslash_count += 1
                lookbehind -= 1
            if backslash_count % 2 == 0:
                in_string = not in_string
            idx += 1
            continue

        if in_string and char in {"\n", "\r", "\t"}:
            escaped.append(char.encode("unicode_escape").decode("ascii"))
            idx += 1
            continue

        if in_string and char == "\\":
            next_char = text[idx + 1] if idx + 1 < len(text) else ""
            if next_char == "\\":
                escaped.append("\\\\")
                idx += 2
                continue
            if next_char == "u":
                hex4 = text[idx + 2 : idx + 6]
                if len(hex4) == 4 and all(c in "0123456789abcdefABCDEF" for c in hex4):
                    escaped.append(text[idx : idx + 6])
                    idx += 6
                    continue
            elif next_char and next_char in {'"', "/", "b", "f", "n", "r", "t"}:
                escaped.append("\\" + next_char)
                idx += 2
                continue
            # Single unescaped backslash (e.g. \lambda, \underline): double it cleanly.
            escaped.append("\\\\")
            idx += 1
            continue

        escaped.append(char)
        idx += 1

    return "".join(escaped)


def parse_json_object(text: str) -> Dict[str, Any]:
    """Parse an LLM JSON object with cleaning and best-effort repair."""
    candidate = extract_json_object(text)
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        try:
            parsed = json.loads(candidate, strict=False)
        except json.JSONDecodeError:
            pre_repaired = re.sub(
                r'([{\[,]\s*)([A-Za-z_][A-Za-z0-9_]*)"\s*:',
                r'\1"\2":',
                candidate,
            )
            repaired = repair_truncated_json(_sanitize_json_string_content(pre_repaired))
            try:
                parsed = json.loads(repaired, strict=False)
            except json.JSONDecodeError:
                repaired = re.sub(
                    r'(?<!\\)\\(?!["\\/bfnrt]|u[0-9a-fA-F]{4})',
                    r'\\\\',
                    repaired,
                )
                parsed = json.loads(repaired, strict=False)

    if not isinstance(parsed, dict):
        raise ValueError("Expected a JSON object from model output.")
    return parsed


def agent_result_to_event(result: AgentResult) -> Dict[str, Any]:
    """Convert an AgentResult into a runtime event dictionary."""
    return {
        "type": "agent_result",
        "agent": result.agent_name,
        "content": result.message.content,
        "success": result.success,
        "error": result.error,
        "metadata": result.message.metadata,
    }


def critic_report_to_event(report: CriticReport) -> Dict[str, Any]:
    """Convert a CriticReport into a runtime event dictionary."""
    return {
        "type": "critic_report",
        "status": report.status,
        "action": report.action,
        "reviewed_agent": report.reviewed_agent,
        "issues": report.issues,
        "revised_instruction": report.revised_instruction,
        "confidence": report.confidence,
    }


_BOARD_OP_ALIASES = {
    "equation": "write_eq",
    "eq": "write_eq",
    "derive": "transform_eq",
    "transform": "transform_eq",
    "node": "add_node",
    "edge": "connect",
    "circle": "emphasize",
    "highlight": "emphasize",
    "cross_out": "strike_out",
    "strike": "strike_out",
    "row": "trace_step",
    "table_row": "trace_step",
    "excerpt": "pin_excerpt",
    "quote": "pin_excerpt",
    "cite_doc": "pin_excerpt",
    "pin_markdown": "pin_excerpt",
    "figure": "pin_figure",
    "pin_crop": "pin_figure",
    "crop_pdf": "pin_figure",
    "simulation": "pin_simulation",
    "lab": "pin_simulation",
}

_ALLOWED_BOARD_OPS = {
    "new_sheet",
    "write_eq",
    "transform_eq",
    "add_node",
    "connect",
    "trace_step",
    "emphasize",
    "strike_out",
    "note",
    "fill_blank",
    "pin_excerpt",
    "pin_figure",
    "pin_simulation",
}

_ALLOWED_VISUAL_ACTIONS = {"open_figure", "spotlight", "draw_arrow", "compare_regions", "clear"}


def _normalize_visual_action(obj: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(obj, dict):
        return None
    act = str(obj.get("action") or "spotlight").strip().lower()
    if act not in _ALLOWED_VISUAL_ACTIONS:
        act = "spotlight"
    return {
        "action": act,
        "figure_id": str(obj.get("figure_id") or "").strip(),
        "box_2d": obj.get("box_2d"),
        "from_box": obj.get("from_box"),
        "to_box": obj.get("to_box"),
        "student_box": obj.get("student_box"),
        "correct_box": obj.get("correct_box"),
        "label": str(obj.get("label") or "").strip(),
    }


def normalize_board_action(raw: Any, idx: int = 1) -> Optional[Dict[str, Any]]:
    """Validate and normalize a raw dict into a canonical ``BoardAction`` dict."""
    if not isinstance(raw, dict):
        return None
    raw_op = str(raw.get("op") or raw.get("action") or "write_eq").strip().lower()
    op = _BOARD_OP_ALIASES.get(raw_op, raw_op)
    if op not in _ALLOWED_BOARD_OPS:
        return None

    data: Dict[str, Any] = dict(raw)
    data["op"] = op
    if "from" in data and not data.get("from_id"):
        data["from_id"] = str(data.pop("from") or "")
    if "to" in data and not data.get("to_id"):
        data["to_id"] = str(data.pop("to") or "")
    if "target" in data and not data.get("target_id"):
        data["target_id"] = str(data.pop("target") or "")

    raw_row = data.get("row")
    if isinstance(raw_row, list):
        data["row_values"] = [str(v) for v in raw_row]
        data["row"] = None
    elif raw_row is not None:
        try:
            data["row"] = int(raw_row)
        except (TypeError, ValueError):
            data["row"] = None

    if data.get("col") is not None:
        try:
            data["col"] = int(data["col"])
        except (TypeError, ValueError):
            data["col"] = None

    if data.get("page_number") is not None:
        try:
            data["page_number"] = int(data["page_number"])
        except (TypeError, ValueError):
            data["page_number"] = None

    if data.get("step_no") is not None:
        try:
            parsed_step = int(data["step_no"])
            data["step_no"] = parsed_step if parsed_step > 0 else None
        except (TypeError, ValueError):
            data["step_no"] = None

    raw_crop = data.get("crop_box")
    if isinstance(raw_crop, (list, tuple)) and len(raw_crop) == 4:
        try:
            data["crop_box"] = [max(0, min(1000, int(round(float(v))))) for v in raw_crop]
        except (TypeError, ValueError):
            data["crop_box"] = None
    else:
        data["crop_box"] = None

    raw_vis = data.get("visual_action")
    if isinstance(raw_vis, dict):
        data["visual_action"] = _normalize_visual_action(raw_vis)
    else:
        data["visual_action"] = None

    for dict_field in ("simulation", "preset_params", "challenge"):
        val = data.get(dict_field)
        data[dict_field] = dict(val) if isinstance(val, dict) else None

    for list_field in ("headers", "row_values", "choices"):
        val = data.get(list_field)
        if isinstance(val, list):
            data[list_field] = [str(x) for x in val]
        elif val is None:
            data[list_field] = []
        else:
            data[list_field] = [str(val)]

    for str_field in (
        "id",
        "sheet_id",
        "sheet_kind",
        "title",
        "insert_after",
        "narration",
        "latex",
        "from_id",
        "focus",
        "note",
        "reason",
        "label",
        "concept_id",
        "to_id",
        "table_id",
        "target_id",
        "style",
        "color",
        "tone",
        "text",
        "prompt_latex",
        "blank_placeholder",
        "expected",
        "hint",
        "markdown",
        "section_ref",
        "source_kind",
        "figure_id",
        "image_url",
        "caption",
        "simulation_id",
    ):
        if data.get(str_field) is None:
            data.pop(str_field, None)
        else:
            data[str_field] = str(data[str_field])

    if data.get("narration") and "\\" in data["narration"]:
        data["narration"] = wrap_bare_latex_in_prose(data["narration"])
    if data.get("hint") and "\\" in data["hint"]:
        data["hint"] = wrap_bare_latex_in_prose(data["hint"])

    if op == "pin_excerpt" and not data.get("markdown") and data.get("text"):
        data["markdown"] = data["text"]
    if op == "fill_blank" and not data.get("markdown"):
        fallback_q = raw.get("question") or data.get("text")
        if fallback_q:
            data["markdown"] = str(fallback_q)

    if not data.get("id"):
        data["id"] = f"{op}_{idx}"
    if op == "trace_step" and not data.get("table_id"):
        data["table_id"] = "trace_1"

    try:
        return BoardAction(**data).model_dump()
    except Exception:
        return None


def visual_action_to_board_action(
    visual_act: Optional[Dict[str, Any]],
    figures: Optional[List[Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    """Map a ``VisualAction`` directive into a ``pin_figure`` ``BoardAction`` for the Scratchpad."""
    norm_vis = _normalize_visual_action(visual_act or {})
    if not norm_vis or norm_vis.get("action") == "clear":
        return None

    fig_id = norm_vis.get("figure_id") or ""
    matched_fig: Optional[Dict[str, Any]] = None
    fig_list = [f for f in (figures or []) if isinstance(f, dict)]
    if fig_id:
        matched_fig = next((f for f in fig_list if str(f.get("figure_id") or "") == fig_id), None)
    elif fig_list:
        matched_fig = fig_list[0]

    if matched_fig and not fig_id:
        fig_id = str(matched_fig.get("figure_id") or "")
        norm_vis["figure_id"] = fig_id

    return normalize_board_action(
        {
            "op": "pin_figure",
            "id": f"pin_{fig_id or 'stage'}",
            "figure_id": fig_id,
            "title": (matched_fig or {}).get("title") or norm_vis.get("label") or fig_id or "Hình minh họa",
            "caption": (matched_fig or {}).get("caption") or "",
            "image_url": (matched_fig or {}).get("image_url") or "",
            "page_number": (matched_fig or {}).get("page_number"),
            "label": norm_vis.get("label") or "",
            "visual_action": norm_vis,
            "source_kind": "ai",
        },
        idx=1,
    )


def _ensure_board_state(board_state: Optional[Dict[str, Any]], default_title: str = "Tờ nháp 1") -> Dict[str, Any]:
    if isinstance(board_state, dict) and isinstance(board_state.get("sheets"), list) and board_state["sheets"]:
        cloned = copy.deepcopy(board_state)
        if not cloned.get("active_sheet_id"):
            cloned["active_sheet_id"] = str(cloned["sheets"][0].get("sheet_id") or "sheet_1")
        return cloned
    return {
        "active_sheet_id": "sheet_1",
        "sheets": [
            {
                "sheet_id": "sheet_1",
                "title": default_title or "Tờ nháp 1",
                "sheet_kind": "teacher",
                "items": [],
            }
        ],
    }


_STEP_BOARD_OPS = frozenset({
    "write_eq",
    "transform_eq",
    "pin_excerpt",
    "pin_figure",
    "pin_simulation",
    "trace_table",
    "fill_blank",
    "note",
})

_NARRATION_BOARD_OPS = frozenset({
    "write_eq",
    "transform_eq",
    "pin_excerpt",
    "pin_figure",
    "pin_simulation",
    "trace_step",
})


def _next_step_no(items: List[Dict[str, Any]]) -> int:
    return 1 + max((int(it.get("step_no") or 0) for it in items), default=0)


def apply_board_actions(
    board_state: Optional[Dict[str, Any]],
    actions: List[Dict[str, Any]],
    default_title: str = "Tờ nháp 1",
) -> Dict[str, Any]:
    """Deterministically fold BoardAction events into an immutable chalkboard state dict."""
    state = _ensure_board_state(board_state, default_title=default_title)
    sheets: List[Dict[str, Any]] = state["sheets"]

    def active_sheet() -> Dict[str, Any]:
        sid = state.get("active_sheet_id")
        for s in sheets:
            if s.get("sheet_id") == sid:
                return s
        return sheets[0]

    for idx, raw_act in enumerate(actions or [], 1):
        act = normalize_board_action(raw_act, idx=idx)
        if not act:
            continue
        op = act["op"]

        if op == "new_sheet":
            sid = act.get("sheet_id") or act.get("id") or f"sheet_{len(sheets) + 1}"
            kind = act.get("sheet_kind") or ("student" if act.get("source_kind") == "student" else "teacher")
            existing = next((s for s in sheets if s.get("sheet_id") == sid), None)
            if (
                existing is None
                and board_state is None
                and idx == 1
                and len(sheets) == 1
                and not sheets[0].get("items")
            ):
                sheets[0]["sheet_id"] = sid
                sheets[0]["title"] = act.get("title") or act.get("label") or sheets[0]["title"]
                sheets[0]["sheet_kind"] = kind
                state["active_sheet_id"] = sid
                continue
            if existing is None:
                sheets.append({
                    "sheet_id": sid,
                    "title": act.get("title") or act.get("label") or f"Tờ nháp {len(sheets) + 1}",
                    "sheet_kind": kind,
                    "items": [],
                })
            else:
                if act.get("title"):
                    existing["title"] = act["title"]
                if act.get("sheet_kind"):
                    existing["sheet_kind"] = act["sheet_kind"]
            state["active_sheet_id"] = sid
            continue

        if act.get("sheet_id"):
            target_sid = act["sheet_id"]
            if not any(s.get("sheet_id") == target_sid for s in sheets):
                kind = act.get("sheet_kind") or ("student" if act.get("source_kind") == "student" else "teacher")
                sheets.append({
                    "sheet_id": target_sid,
                    "title": act.get("title") or f"Tờ nháp {len(sheets) + 1}",
                    "sheet_kind": kind,
                    "items": [],
                })
            state["active_sheet_id"] = target_sid

        sheet = active_sheet()
        items: List[Dict[str, Any]] = sheet.setdefault("items", [])

        if op == "trace_step":
            tid = act.get("table_id") or "trace_1"
            table_item = next(
                (it for it in items if it.get("op") == "trace_table" and it.get("id") == tid),
                None,
            )
            if table_item is None:
                table_item = {
                    "op": "trace_table",
                    "id": tid,
                    "step_no": act.get("step_no") or _next_step_no(items),
                    "narration": act.get("narration") or "",
                    "title": act.get("title") or "Bảng chạy tay",
                    "headers": list(act.get("headers") or []),
                    "rows": [],
                }
                items.append(table_item)
            else:
                if not table_item.get("headers") and act.get("headers"):
                    table_item["headers"] = list(act["headers"])
                if act.get("narration"):
                    table_item["narration"] = act["narration"]
            if act.get("row_values"):
                new_row = list(act["row_values"])
                rows = table_item.setdefault("rows", [])
                if not rows or rows[-1] != new_row:
                    rows.append(new_row)
            continue

        if op in {"emphasize", "strike_out"}:
            target_id = act.get("target_id") or ""
            matched = None
            if target_id:
                matched = next((it for it in items if it.get("id") == target_id), None)
                if matched is None:
                    for s in sheets:
                        matched = next((it for it in s.get("items", []) if it.get("id") == target_id), None)
                        if matched is not None:
                            break
            if matched is not None:
                ann_list = matched.setdefault("annotations", [])
                ann_sig = (op, act.get("label") or "", act.get("reason") or "", act.get("color") or "")
                last_sig = (
                    (
                        ann_list[-1].get("op"),
                        ann_list[-1].get("label") or "",
                        ann_list[-1].get("reason") or "",
                        ann_list[-1].get("color") or "",
                    )
                    if ann_list and isinstance(ann_list[-1], dict)
                    else None
                )
                if ann_sig != last_sig:
                    ann_list.append(act)
                if op == "strike_out":
                    matched["struck_out"] = True
                    matched["strike_reason"] = act.get("reason") or act.get("label") or act.get("text") or ""
                    if matched.get("op") == "fill_blank":
                        matched["filled_correct"] = False
                elif act.get("color") == "emerald":
                    matched["struck_out"] = False
                    matched["filled_correct"] = True
                    if act.get("label"):
                        matched["filled_value"] = act["label"]
                continue

        if op == "pin_figure" and act.get("figure_id") and act.get("source_kind", "ai") != "student":
            existing_fig = next(
                (
                    it
                    for it in items
                    if it.get("op") == "pin_figure"
                    and it.get("figure_id") == act["figure_id"]
                    and it.get("source_kind", "ai") != "student"
                ),
                None,
            )
            if existing_fig is not None:
                for k in ("title", "caption", "image_url", "section_ref", "narration"):
                    if act.get(k):
                        existing_fig[k] = act[k]
                if act.get("page_number") is not None:
                    existing_fig["page_number"] = act["page_number"]
                if act.get("crop_box") is not None:
                    existing_fig["crop_box"] = act["crop_box"]
                if act.get("visual_action") is not None:
                    existing_fig["visual_action"] = act["visual_action"]
                if act.get("label"):
                    existing_fig["label"] = act["label"]
                continue

        if op == "pin_simulation" and act.get("simulation_id") and act.get("source_kind", "ai") != "student":
            existing_sim = next(
                (
                    it
                    for it in items
                    if it.get("op") == "pin_simulation"
                    and it.get("simulation_id") == act["simulation_id"]
                    and it.get("source_kind", "ai") != "student"
                ),
                None,
            )
            if existing_sim is not None:
                for k in ("title", "narration", "label"):
                    if act.get(k):
                        existing_sim[k] = act[k]
                for dk in ("simulation", "preset_params", "challenge"):
                    if isinstance(act.get(dk), dict):
                        existing_sim[dk] = act[dk]
                continue

        item_id = act["id"]
        existing_idx = next((i for i, it in enumerate(items) if it.get("id") == item_id), None)
        if existing_idx is not None:
            prev_item = items[existing_idx]
            updated = dict(act)
            if prev_item.get("annotations"):
                updated["annotations"] = prev_item["annotations"]
            if not updated.get("step_no") and prev_item.get("step_no"):
                updated["step_no"] = prev_item["step_no"]
            if not updated.get("narration") and prev_item.get("narration"):
                updated["narration"] = prev_item["narration"]
            if prev_item.get("filled_value") is not None and not updated.get("filled_value"):
                updated["filled_value"] = prev_item["filled_value"]
            if prev_item.get("filled_correct") is not None and "filled_correct" not in raw_act:
                updated["filled_correct"] = prev_item["filled_correct"]
            items[existing_idx] = updated
            continue

        new_item = dict(act)
        if op in _STEP_BOARD_OPS and not new_item.get("step_no"):
            new_item["step_no"] = _next_step_no(items)

        insert_after = act.get("insert_after") or ""
        if insert_after:
            after_idx = next((i for i, it in enumerate(items) if it.get("id") == insert_after), None)
            if after_idx is not None:
                items.insert(after_idx + 1, new_item)
                continue

        items.append(new_item)

    return state


def summarize_board_state_for_prompt(board_state: Optional[Dict[str, Any]]) -> str:
    """Return a compact JSON summary (<350 tokens) of current chalkboard items."""
    state = _ensure_board_state(board_state)
    active_sid = state.get("active_sheet_id", "sheet_1")
    active = next((s for s in state["sheets"] if s.get("sheet_id") == active_sid), state["sheets"][0])
    compact_items: List[Dict[str, Any]] = []
    for it in (active.get("items") or [])[-12:]:
        row: Dict[str, Any] = {"id": it.get("id"), "op": it.get("op")}
        if it.get("step_no") is not None:
            row["step_no"] = it["step_no"]
        if it.get("source_kind") == "student":
            row["by"] = "student"
        if it.get("narration"):
            row["narration"] = str(it["narration"])[:90]
        if it.get("op") == "pin_excerpt":
            row["markdown"] = str(it.get("markdown") or it.get("text") or "")[:110]
            if it.get("page_number") is not None:
                row["page_number"] = it["page_number"]
        elif it.get("op") == "pin_figure":
            if it.get("figure_id"):
                row["figure_id"] = it["figure_id"]
            if it.get("page_number") is not None:
                row["page_number"] = it["page_number"]
            if it.get("crop_box") is not None:
                row["crop_box"] = it["crop_box"]
            lbl = str(it.get("label") or it.get("title") or "")[:80]
            if lbl:
                row["label"] = lbl
        elif it.get("op") == "pin_simulation":
            if it.get("simulation_id"):
                row["simulation_id"] = it["simulation_id"]
            if it.get("title"):
                row["title"] = str(it["title"])[:80]
        elif it.get("op") == "fill_blank":
            if it.get("title"):
                row["title"] = str(it["title"])[:60]
            if it.get("markdown") or it.get("text"):
                row["markdown"] = str(it.get("markdown") or it.get("text") or "")[:110]
            if it.get("prompt_latex"):
                row["prompt_latex"] = str(it["prompt_latex"])[:110]
            if it.get("expected"):
                row["expected"] = str(it["expected"])[:80]
            if it.get("choices"):
                row["choices"] = [str(c)[:40] for c in (it.get("choices") or [])[:5]]
            if it.get("filled_value"):
                row["filled_value"] = str(it["filled_value"])[:60]
            if it.get("filled_correct") is not None:
                row["filled_correct"] = bool(it["filled_correct"])
        elif it.get("latex"):
            row["latex"] = str(it["latex"])[:120]
        elif it.get("label"):
            row["label"] = str(it["label"])[:80]
        elif it.get("text"):
            row["text"] = str(it["text"])[:100]
        elif it.get("op") == "trace_table":
            row["rows_count"] = len(it.get("rows") or [])
        if it.get("struck_out"):
            row["struck_out"] = True
        compact_items.append(row)
    summary = {
        "active_sheet_id": active_sid,
        "sheet_title": active.get("title", ""),
        "sheet_kind": active.get("sheet_kind", "teacher"),
        "sheets_count": len(state["sheets"]),
        "items": compact_items,
    }
    return json.dumps(summary, ensure_ascii=False)


class StreamingBeatExtractor:
    """Incrementally separates plain speech deltas from inline ``[[BOARD:{...}]]``, ``[[VISUAL:{...}]]``, and Professor control cues."""

    _TAG_MARKERS = (
        "[[TOOL_CALL:",
        "[[BOARD:",
        "[[VISUAL:",
        "[[CHECKPOINT:",
        "[[SPAWN_SIMULATION:",
        "[[LOOKUP_SECTION:",
        "[[ESCALATE_GLOBAL:",
        "[[VERIFIED:",
        "[[LESSON_COMPLETE]]",
        "[[LESSON_COMPLETE:",
    )

    def __init__(self) -> None:
        self._buf: str = ""
        self._action_seq: int = 0

    def _find_earliest_marker(self) -> tuple[int, str]:
        best_idx = -1
        best_marker = ""
        for marker in self._TAG_MARKERS:
            idx = self._buf.find(marker)
            if idx != -1 and (best_idx == -1 or idx < best_idx):
                best_idx = idx
                best_marker = marker
        return best_idx, best_marker

    @staticmethod
    def _scan_tag_end(text: str, start_after_prefix: int) -> Optional[int]:
        """Scan balanced JSON ``{...}`` followed by ``]]``, returning index right after ``]]`` or ``None``."""
        n = len(text)
        pos = start_after_prefix
        while pos < n and text[pos].isspace():
            pos += 1
        if pos >= n:
            return None
        if text[pos] != "{":
            close_idx = text.find("]]", pos)
            return close_idx + 2 if close_idx != -1 else None

        depth = 0
        in_string = False
        escape = False
        i = pos
        while i < n:
            ch = text[i]
            if escape:
                escape = False
            elif ch == "\\" and in_string:
                escape = True
            elif ch == '"':
                in_string = not in_string
            elif not in_string:
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        j = i + 1
                        while j < n and text[j].isspace():
                            j += 1
                        if j + 1 < n and text[j : j + 2] == "]]":
                            return j + 2
                        if j < n:
                            close_idx = text.find("]]", i + 1)
                            return close_idx + 2 if close_idx != -1 else None
                        return None
            i += 1
        return None

    @staticmethod
    def _trailing_prefix_len(text: str) -> int:
        max_len = max(len(m) for m in StreamingBeatExtractor._TAG_MARKERS) - 1
        limit = min(len(text), max_len)
        for k in range(limit, 0, -1):
            suffix = text[-k:]
            if any(marker.startswith(suffix) for marker in StreamingBeatExtractor._TAG_MARKERS):
                return k
        return 0

    def _emit_tag(self, marker: str, body: str) -> Optional[Dict[str, Any]]:
        if marker in {"[[LESSON_COMPLETE]]", "[[LESSON_COMPLETE:"}:
            return {"type": "lesson_complete"}

        self._action_seq += 1
        try:
            obj = parse_json_object(body)
        except Exception:
            return None

        if marker == "[[TOOL_CALL:":
            tool_name = str(obj.get("tool") or obj.get("name") or "").strip()
            raw_args = obj.get("args")
            if not isinstance(raw_args, dict):
                raw_args = {k: v for k, v in obj.items() if k not in {"tool", "name", "thought"}}
            return {
                "type": "tool_call",
                "tool_call": {
                    "tool": tool_name,
                    "args": raw_args,
                    "thought": str(obj.get("thought") or "").strip(),
                },
            }
        if marker == "[[BOARD:":
            norm = normalize_board_action(obj, idx=self._action_seq)
            return {"type": "board_action", "board_action": norm} if norm else None
        if marker == "[[VISUAL:":
            norm_v = _normalize_visual_action(obj)
            return {"type": "visual_action", "visual_action": norm_v} if norm_v else None
        if marker == "[[CHECKPOINT:":
            return {"type": "checkpoint_directive", "checkpoint": obj}
        if marker == "[[SPAWN_SIMULATION:":
            return {"type": "spawn_simulation", "spawn_simulation": obj}
        if marker == "[[LOOKUP_SECTION:":
            return {"type": "lookup_section", "lookup_section": obj}
        if marker == "[[ESCALATE_GLOBAL:":
            return {
                "type": "escalate_global",
                "escalate_global": {
                    "query": str(obj.get("query") or "").strip(),
                    "scope": str(obj.get("scope") or "file").strip().lower(),
                },
            }
        if marker == "[[VERIFIED:":
            raw_list = obj.get("concepts") or []
            concepts = [str(c).strip() for c in raw_list if str(c).strip()] if isinstance(raw_list, list) else []
            return {"type": "verified_concepts", "concepts": concepts}
        return None

    def feed(self, delta: str) -> List[Dict[str, Any]]:
        if not delta:
            return []
        self._buf += delta
        events: List[Dict[str, Any]] = []

        while self._buf:
            idx, marker = self._find_earliest_marker()
            if idx == -1:
                hold = self._trailing_prefix_len(self._buf)
                emit_len = len(self._buf) - hold
                if emit_len > 0:
                    events.append({"type": "token_delta", "content": self._buf[:emit_len]})
                    self._buf = self._buf[emit_len:]
                break

            if idx > 0:
                events.append({"type": "token_delta", "content": self._buf[:idx]})
                self._buf = self._buf[idx:]

            if marker == "[[LESSON_COMPLETE]]":
                self._buf = self._buf[len(marker):]
                events.append({"type": "lesson_complete"})
                continue

            end_pos = self._scan_tag_end(self._buf, len(marker))
            if end_pos is None:
                if len(self._buf) >= 2400:
                    events.append({"type": "token_delta", "content": self._buf[:2]})
                    self._buf = self._buf[2:]
                    continue
                break

            inner = self._buf[len(marker) : end_pos - 2].strip()
            self._buf = self._buf[end_pos:]
            tag_event = self._emit_tag(marker, inner)
            if tag_event is not None:
                events.append(tag_event)

        return events

    def flush(self) -> List[Dict[str, Any]]:
        if not self._buf:
            return []
        leftover = self._buf
        self._buf = ""
        if any(leftover.startswith(m) for m in self._TAG_MARKERS):
            # Incomplete unclosed tag at end-of-stream: drop bracket noise if clearly malformed JSON
            return []
        return [{"type": "token_delta", "content": leftover}]


def _to_speech_text(markdown_chunk: str, fallback_label: str = "") -> str:
    plain = re.sub(r"\$\$?.*?\$\$?", " ", markdown_chunk, flags=re.DOTALL)
    plain = re.sub(r"[*_`#>|]", " ", plain)
    plain = re.sub(r"\s+", " ", plain).strip()
    if len(plain) > 320:
        plain = plain[:317].rsplit(" ", 1)[0] + "..."
    return plain or fallback_label


_INLINE_REF_OPS = frozenset(
    {"write_eq", "transform_eq", "fill_blank", "pin_excerpt", "pin_simulation", "trace_step"}
)


def _strip_board_tags(raw: str) -> str:
    """Remove balanced non-visual inline markers, inserting inline board step refs where primary steps appeared."""
    stripped = str(raw or "").replace("[[LESSON_COMPLETE]]", "")
    markers = (
        "[[TOOL_CALL:",
        "[[BOARD:",
        "[[CHECKPOINT:",
        "[[SPAWN_SIMULATION:",
        "[[LOOKUP_SECTION:",
        "[[ESCALATE_GLOBAL:",
        "[[VERIFIED:",
        "[[LESSON_COMPLETE:",
    )
    ref_seq = 0
    for marker in markers:
        out: List[str] = []
        pos = 0
        while pos < len(stripped):
            idx = stripped.find(marker, pos)
            if idx == -1:
                out.append(stripped[pos:])
                break
            out.append(stripped[pos:idx])
            end_pos = StreamingBeatExtractor._scan_tag_end(stripped, idx + len(marker))
            if end_pos is None:
                pos = idx + len(marker)
            else:
                if marker == "[[BOARD:":
                    ref_seq += 1
                    inner = stripped[idx + len(marker) : end_pos - 2].strip()
                    try:
                        norm = normalize_board_action(parse_json_object(inner), idx=ref_seq)
                    except Exception:
                        norm = None
                    if isinstance(norm, dict) and norm.get("op") in _INLINE_REF_OPS:
                        ref_id = (
                            str(norm.get("table_id") or "trace_1")
                            if norm.get("op") == "trace_step"
                            else str(norm.get("id") or f"step_{ref_seq}")
                        )
                        out.append(f" [↗ #{ref_id}](board:{ref_id}) ")
                pos = end_pos
        stripped = "".join(out)
    stripped = re.sub(r"[ \t]{2,}", " ", stripped)
    return re.sub(r"\n{3,}", "\n\n", stripped).strip()


def extract_visual_beats(text: str) -> tuple[str, list[Dict[str, Any]]]:
    """Strip inline ``[[BOARD:{...}]]`` and ``[[VISUAL:{...}]]`` stage cues and return clean Markdown + ordered PedagogicalBeats."""
    raw = str(text or "").strip()
    if not raw:
        return "", []

    raw_clean = _strip_board_tags(raw)
    matches = list(re.finditer(r"\[\[VISUAL:(\{.*?\})\]\]", raw_clean, flags=re.DOTALL))
    if not matches:
        return raw_clean, []

    intro = raw_clean[: matches[0].start()].strip()
    beats: list[Dict[str, Any]] = []
    markdown_parts: list[str] = [intro] if intro else []

    for idx, match in enumerate(matches):
        seg_start = match.end()
        seg_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_clean)
        segment = raw_clean[seg_start:seg_end].strip()

        parsed_action: Optional[Dict[str, Any]] = None
        try:
            parsed_action = _normalize_visual_action(parse_json_object(match.group(1)))
        except Exception:
            parsed_action = None

        if segment:
            markdown_parts.append(segment)

        if parsed_action is not None:
            beats.append({
                "beat_id": f"beat_{len(beats) + 1}",
                "markdown_chunk": segment,
                "speech_text": _to_speech_text(segment, parsed_action.get("label", "")),
                "visual_action": parsed_action,
            })

    clean_markdown = "\n\n".join(markdown_parts).strip()
    return clean_markdown, beats


def extract_board_and_visual_beats(text: str) -> tuple[str, list[Dict[str, Any]], list[Dict[str, Any]]]:
    """Parse a full response into ``(clean_markdown, visual_beats, board_actions)``."""
    directives = extract_professor_directives(text)
    return (
        directives["clean_markdown"],
        directives["visual_beats"],
        directives["board_actions"],
    )


def extract_professor_directives(text: str) -> Dict[str, Any]:
    """Parse a ProfessorAgent response into spoken Markdown plus board, visual, and control directives."""
    raw = str(text or "").strip()
    if not raw:
        return {
            "clean_markdown": "",
            "visual_beats": [],
            "board_actions": [],
            "tool_calls": [],
            "checkpoint": None,
            "spawn_simulation": None,
            "lookup_section": None,
            "escalate_global": None,
            "lesson_complete": False,
        }

    extractor = StreamingBeatExtractor()
    streamed = extractor.feed(raw) + extractor.flush()

    # Pair trailing spoken explanation with each formula/diagram/table line on the board
    board_actions: List[Dict[str, Any]] = []
    for pos, ev in enumerate(streamed):
        if ev.get("type") != "board_action":
            continue
        act = dict(ev["board_action"])
        if act.get("op") in _NARRATION_BOARD_OPS and not str(act.get("narration") or "").strip():
            trailing: List[str] = []
            for nxt in streamed[pos + 1 :]:
                nxt_type = nxt.get("type")
                if nxt_type == "token_delta":
                    trailing.append(str(nxt.get("content") or ""))
                elif nxt_type in {
                    "board_action",
                    "checkpoint_directive",
                    "spawn_simulation",
                    "lookup_section",
                    "lesson_complete",
                    "verified_concepts",
                }:
                    break
            seg = wrap_bare_latex_in_prose(re.sub(r"\s+", " ", "".join(trailing)).strip())
            if len(seg) >= 8:
                if len(seg) > 340:
                    seg = seg[:337].rsplit(" ", 1)[0] + "..."
                act["narration"] = seg
        board_actions.append(act)

    checkpoint = next((ev["checkpoint"] for ev in streamed if ev.get("type") == "checkpoint_directive"), None)
    spawn_simulation = next((ev["spawn_simulation"] for ev in streamed if ev.get("type") == "spawn_simulation"), None)
    lookup_section = next((ev["lookup_section"] for ev in streamed if ev.get("type") == "lookup_section"), None)
    escalate_global = next((ev["escalate_global"] for ev in streamed if ev.get("type") == "escalate_global"), None)
    tool_calls = [ev["tool_call"] for ev in streamed if ev.get("type") == "tool_call" and isinstance(ev.get("tool_call"), dict)]
    lesson_complete = any(ev.get("type") == "lesson_complete" for ev in streamed)
    spoken_text = "".join(ev["content"] for ev in streamed if ev.get("type") == "token_delta").strip()

    clean_md, visual_beats = extract_visual_beats(raw)
    if not clean_md and spoken_text:
        clean_md = spoken_text
    return {
        "clean_markdown": clean_md,
        "visual_beats": visual_beats,
        "board_actions": board_actions,
        "tool_calls": tool_calls,
        "checkpoint": checkpoint,
        "spawn_simulation": spawn_simulation,
        "lookup_section": lookup_section,
        "escalate_global": escalate_global,
        "lesson_complete": lesson_complete,
    }


def parse_json_list(raw: Any) -> list[Dict[str, Any]]:
    """Safely parse a JSON list string or list of dicts into clean dict items."""
    if not raw:
        return []
    data: Any = raw
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except Exception:
            return []
    if not isinstance(data, list):
        return []
    return [dict(item) for item in data if isinstance(item, dict)]


_ALLOWED_BEAT_ARCHETYPES = frozenset({
    "intuition",
    "definition_formula",
    "derivation_proof",
    "worked_example",
    "algorithm_trace",
    "comparison",
    "synthesis",
})


def _strip_pedagogical_prefix(text: str) -> str:
    clean = str(text or "").strip()
    if clean.startswith("[Pedagogical Context:"):
        parts = clean.split("]\n\n", 1)
        if len(parts) == 2:
            return parts[1].strip()
    return clean


def _build_protected_spans(text: str) -> List[tuple[int, int]]:
    """Find fenced code blocks and $$...$$ display math spans that must never be split mid-block."""
    spans: List[tuple[int, int]] = []
    for pattern in (r"```[\s\S]*?```", r"\$\$[\s\S]*?\$\$"):
        for match in re.finditer(pattern, text):
            spans.append((match.start(), match.end()))
    spans.sort(key=lambda s: s[0])
    return spans


def _is_inside_spans(pos: int, spans: List[tuple[int, int]]) -> Optional[tuple[int, int]]:
    for lo, hi in spans:
        if lo < pos < hi:
            return (lo, hi)
        if lo >= pos:
            break
    return None


def _snap_split_outside_protected(text: str, pos: int, spans: List[tuple[int, int]], min_pos: int = 0) -> int:
    """Snap a split index cleanly outside code fences / $$...$$ blocks and onto a clean line/paragraph break."""
    n = len(text)
    pos = max(min_pos, min(pos, n))
    hit = _is_inside_spans(pos, spans)
    if hit is not None:
        lo, hi = hit
        pos = lo if lo > min_pos + 120 else hi

    # Prefer nearby blank-line boundary before or slightly after pos if safe
    win_lo = max(min_pos + 120, pos - 360)
    win_hi = min(n - 120, pos + 240)
    if win_lo < win_hi:
        before_break = text.rfind("\n\n", win_lo, pos + 1)
        if before_break != -1 and _is_inside_spans(before_break, spans) is None:
            return before_break + 2
        after_break = text.find("\n\n", pos, win_hi)
        if after_break != -1 and _is_inside_spans(after_break, spans) is None:
            return after_break + 2

    nl = text.rfind("\n", max(min_pos, pos - 200), pos + 1)
    if nl != -1 and nl > min_pos and _is_inside_spans(nl, spans) is None:
        return nl + 1
    return pos


def _infer_beat_archetype(slice_md: str, idx: int, total: int) -> str:
    low = slice_md.lower()
    if any(k in low for k in ("chứng minh", "proof", "suy ra", "biến đổi", "\\Rightarrow", "đạo hàm")):
        if "$$" in slice_md or "\\begin{" in slice_md:
            return "derivation_proof"
    if any(k in low for k in ("ví dụ", "example", "bài toán mẫu", "lời giải", "áp dụng số")):
        return "worked_example"
    if "```" in slice_md or any(k in low for k in ("thuật toán", "algorithm", "bước lặp", "pseudocode")):
        return "algorithm_trace"
    if any(k in low for k in ("so sánh", "đối chiếu", "ưu điểm", "nhược điểm", "versus")):
        return "comparison"
    if "$$" in slice_md or "$" in slice_md or any(k in low for k in ("định nghĩa", "định lý", "công thức", "theorem", "definition")):
        return "definition_formula"
    if idx == 0:
        return "intuition"
    if idx == total - 1 and total > 1:
        return "synthesis"
    return "definition_formula"


def _extract_heading_or_lead_title(slice_md: str, fallback_idx: int) -> str:
    for line in slice_md.splitlines():
        clean = line.strip()
        if not clean:
            continue
        if clean.startswith("#"):
            hdr = clean.lstrip("#").strip()
            if hdr:
                return hdr[:72]
        plain = re.sub(r"(\$\$?.*?\$\$?|[*_`>])", "", clean).strip()
        if len(plain) >= 6:
            words = plain.split()
            snippet = " ".join(words[:9])
            return f"{snippet}{'…' if len(words) > 9 else ''}"[:72]
    return f"Chặng {fallback_idx}"


_ARCHETYPE_EN_TITLES = {
    "intuition": "Core Intuition",
    "definition_formula": "Definition & Formula",
    "derivation_proof": "Step-by-Step Derivation",
    "worked_example": "Worked Example",
    "algorithm_trace": "Algorithm Trace",
    "comparison": "Comparison & Contrast",
    "synthesis": "Section Synthesis",
}


def fallback_slice_markdown_beats(
    full_markdown: str,
    *,
    target_chars: int = 3600,
    start_page: Optional[int] = None,
    end_page: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Deterministically slice Markdown into contiguous math/code-safe TeachingBeats without dropping a single char."""
    body = _strip_pedagogical_prefix(full_markdown)
    if not body:
        return []
    if len(body) <= target_chars:
        arch = _infer_beat_archetype(body, 0, 1)
        return [
            {
                "beat_id": "beat_1",
                "title": _extract_heading_or_lead_title(body, 1),
                "title_en": _ARCHETYPE_EN_TITLES.get(arch, "Part 1"),
                "archetype": arch,
                "start_anchor": " ".join(body.split()[:8]),
                "markdown": body,
                "start_page": start_page,
                "end_page": end_page,
                "needs_simulation": arch in {"definition_formula", "derivation_proof"} and "$$" in body,
            }
        ]

    spans = _build_protected_spans(body)
    # Candidate natural break points: level 2-4 headings outside protected blocks
    heading_positions: List[int] = []
    for m in re.finditer(r"(?m)^#{2,4}\s+\S", body):
        if m.start() > 200 and _is_inside_spans(m.start(), spans) is None:
            heading_positions.append(m.start())

    cuts: List[int] = [0]
    cursor = 0
    n = len(body)
    min_chunk = max(1200, int(target_chars * 0.55))
    max_chunk = int(target_chars * 1.25)

    while n - cursor > max_chunk:
        ideal = cursor + target_chars
        # Prefer a Markdown heading inside [cursor + min_chunk, cursor + max_chunk]
        best_heading = next(
            (hp for hp in heading_positions if (cursor + min_chunk) <= hp <= min(n - 600, cursor + max_chunk)),
            None,
        )
        if best_heading is not None:
            split_at = best_heading
        else:
            split_at = _snap_split_outside_protected(body, ideal, spans, min_pos=cursor + min_chunk)
        if split_at <= cursor or split_at >= n - 300:
            break
        cuts.append(split_at)
        cursor = split_at

    cuts.append(n)
    total = len(cuts) - 1
    p_start = int(start_page) if start_page is not None else None
    p_end = int(end_page) if end_page is not None else p_start

    beats: List[Dict[str, Any]] = []
    for i in range(total):
        chunk = body[cuts[i] : cuts[i + 1]].strip()
        if not chunk:
            continue
        arch = _infer_beat_archetype(chunk, i, total)
        b_start_p = p_start
        b_end_p = p_end
        if p_start is not None and p_end is not None and p_end >= p_start and total > 1:
            span_pages = p_end - p_start
            b_start_p = p_start + int(round((cuts[i] / max(1, n)) * span_pages))
            b_end_p = p_start + int(round((cuts[i + 1] / max(1, n)) * span_pages))
            b_end_p = max(b_start_p, b_end_p)
        beats.append(
            {
                "beat_id": f"beat_{len(beats) + 1}",
                "title": _extract_heading_or_lead_title(chunk, len(beats) + 1),
                "title_en": _ARCHETYPE_EN_TITLES.get(arch, f"Part {len(beats) + 1}"),
                "archetype": arch,
                "start_anchor": " ".join(chunk.split()[:8]),
                "markdown": chunk,
                "start_page": b_start_p,
                "end_page": b_end_p,
                "needs_simulation": arch in {"definition_formula", "derivation_proof", "algorithm_trace"} and "$$" in chunk,
            }
        )
    return beats


def slice_section_into_beats(
    full_markdown: str,
    raw_beats: Optional[List[Dict[str, Any]]],
    *,
    start_page: Optional[int] = None,
    end_page: Optional[int] = None,
    target_chars: int = 3600,
) -> List[Dict[str, Any]]:
    """Slice stitched section Markdown at semantic LLM anchors while guaranteeing 100% lossless text coverage."""
    body = _strip_pedagogical_prefix(full_markdown)
    if not body:
        return []
    valid_specs = [b for b in (raw_beats or []) if isinstance(b, dict)]
    if not valid_specs:
        return fallback_slice_markdown_beats(
            body, target_chars=target_chars, start_page=start_page, end_page=end_page
        )

    spans = _build_protected_spans(body)
    lower_body = body.lower()
    matched_specs: List[tuple[int, Dict[str, Any]]] = []
    cursor = 0

    for idx, spec in enumerate(valid_specs):
        if idx == 0:
            matched_specs.append((0, spec))
            cursor = 1
            continue
        anchor = str(spec.get("start_anchor") or "").strip()
        title = str(spec.get("title") or "").strip()
        found_pos = -1
        for candidate in (anchor, anchor[:48] if len(anchor) > 48 else "", title):
            cand = candidate.strip()
            if len(cand) < 4:
                continue
            pos = lower_body.find(cand.lower(), cursor)
            if pos != -1:
                found_pos = pos
                break
        if found_pos != -1 and found_pos > cursor + 120:
            safe_pos = _snap_split_outside_protected(body, found_pos, spans, min_pos=cursor + 80)
            if safe_pos > matched_specs[-1][0] + 120 and safe_pos < len(body) - 120:
                matched_specs.append((safe_pos, spec))
                cursor = safe_pos + max(1, min(len(anchor or title), 32))

    # If multi-page text collapsed to a single anchor despite exceeding safe beat budget, fall back to smart slicer
    if len(matched_specs) == 1 and len(body) > int(target_chars * 1.45):
        return fallback_slice_markdown_beats(
            body, target_chars=target_chars, start_page=start_page, end_page=end_page
        )

    n = len(body)
    p_start = int(start_page) if start_page is not None else None
    p_end = int(end_page) if end_page is not None else p_start
    final_beats: List[Dict[str, Any]] = []

    for i, (cut_lo, spec) in enumerate(matched_specs):
        cut_hi = matched_specs[i + 1][0] if i + 1 < len(matched_specs) else n
        chunk = body[cut_lo:cut_hi].strip()
        if not chunk:
            continue
        raw_arch = str(spec.get("archetype") or "").strip().lower()
        arch = raw_arch if raw_arch in _ALLOWED_BEAT_ARCHETYPES else _infer_beat_archetype(chunk, i, len(matched_specs))
        b_start_p = spec.get("start_page") if spec.get("start_page") is not None else p_start
        b_end_p = spec.get("end_page") if spec.get("end_page") is not None else p_end
        if p_start is not None and p_end is not None and p_end >= p_start and len(matched_specs) > 1:
            span_pages = p_end - p_start
            if spec.get("start_page") is None:
                b_start_p = p_start + int(round((cut_lo / max(1, n)) * span_pages))
            if spec.get("end_page") is None:
                b_end_p = max(int(b_start_p), p_start + int(round((cut_hi / max(1, n)) * span_pages)))

        # Guard against an oversized individual slice (> 6500 chars)
        if len(chunk) > 6500:
            sub_slices = fallback_slice_markdown_beats(
                chunk,
                target_chars=target_chars,
                start_page=b_start_p,
                end_page=b_end_p,
            )
            base_title = str(spec.get("title") or "").strip()
            base_title_en = str(spec.get("title_en") or "").strip()
            for s_idx, sub_b in enumerate(sub_slices, 1):
                sub_title = (
                    f"{base_title} ({s_idx}/{len(sub_slices)})"
                    if base_title and len(sub_slices) > 1
                    else (base_title or sub_b["title"])
                )
                sub_title_en = (
                    f"{base_title_en} ({s_idx}/{len(sub_slices)})"
                    if base_title_en and len(sub_slices) > 1
                    else (base_title_en or sub_b.get("title_en") or _ARCHETYPE_EN_TITLES.get(arch, f"Part {len(final_beats) + 1}"))
                )
                final_beats.append(
                    {
                        **sub_b,
                        "beat_id": f"beat_{len(final_beats) + 1}",
                        "title": sub_title,
                        "title_en": sub_title_en,
                        "needs_simulation": bool(spec.get("needs_simulation")) or bool(sub_b.get("needs_simulation")),
                    }
                )
            continue

        final_beats.append(
            {
                "beat_id": str(spec.get("beat_id") or f"beat_{len(final_beats) + 1}"),
                "title": str(spec.get("title") or _extract_heading_or_lead_title(chunk, len(final_beats) + 1)),
                "title_en": str(spec.get("title_en") or _ARCHETYPE_EN_TITLES.get(arch, f"Part {len(final_beats) + 1}")),
                "archetype": arch,
                "start_anchor": str(spec.get("start_anchor") or " ".join(chunk.split()[:8])),
                "markdown": chunk,
                "start_page": b_start_p,
                "end_page": b_end_p,
                "needs_simulation": bool(spec.get("needs_simulation", False)),
            }
        )

    for idx, beat in enumerate(final_beats, 1):
        beat["beat_id"] = f"beat_{idx}"
    return final_beats
