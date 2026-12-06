import copy
import json
import re
from typing import Any, Dict, List, Optional

from core.i18n import normalize_lang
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


_LATEX_CTRL_PREFIX_RE = re.compile(
    r"^(?:text|textbf|textit|textrm|texttt|theta|times|tau|tilde|to|top|triangle|tanh|tan|tfrac|trace|"
    r"frac|forall|flat|fbox|"
    r"begin|beta|bar|bf|binom|bigcup|bigcap|bigoplus|bigotimes|bot|bullet|boxed|backslash|breve|"
    r"right|rightarrow|Rightarrow|rho|rangle|rceil|rfloor|"
    r"nabla|neq|ne|nu|notin|ni|neg|natural|norm)(?![a-zA-Z])"
)

_HEAL_TAB_RE = re.compile(
    r"\t(extbf|extit|extrm|exttt|ext|imes|heta|au|ilde|o|op|riangle|anh|an|frac|race)(?![a-zA-Z])"
)
_HEAL_FF_RE = re.compile(r"\f(rac|orall|lat|box)(?![a-zA-Z])")
_HEAL_BS_RE = re.compile(
    r"\x08(egin|eta|ar|f|inom|igcup|igcap|igoplus|igotimes|ot|ullet|oxed|ackslash|reve)(?![a-zA-Z])"
)
_HEAL_CR_RE = re.compile(r"\r(ightarrow|ight|ho|angle|ceil|floor)(?![a-zA-Z])")
_HEAL_SPACE_TEXT_RE = re.compile(r"\{\s+ext\{")


def heal_latex_escapes(text: Any) -> str:
    """Restore LaTeX commands corrupted into JSON control chars (\\t, \\f, \\b, \\r) or space-collapsed `{ ext{...}}`."""
    s = coerce_text_content(text)
    if not s:
        return ""
    s = _HEAL_TAB_RE.sub(r"\\t\1", s)
    s = _HEAL_FF_RE.sub(r"\\f\1", s)
    s = _HEAL_BS_RE.sub(r"\\b\1", s)
    s = _HEAL_CR_RE.sub(r"\\r\1", s)
    s = _HEAL_SPACE_TEXT_RE.sub(r"{\\text{", s)
    return s


def validate_and_repair_katex(tex: Any) -> tuple[str, List[str]]:
    """Repair common KaTeX delimiters, control-char escapes, and unbalanced braces/brackets."""
    s = heal_latex_escapes(tex).strip()
    issues: List[str] = []
    if not s:
        return "", issues

    if s.startswith("$$") and s.endswith("$$") and len(s) > 4:
        s = s[2:-2].strip()
    elif s.startswith("$") and s.endswith("$") and len(s) > 2 and "$" not in s[1:-1]:
        s = s[1:-1].strip()
    elif s.startswith(r"\(") and s.endswith(r"\)") and len(s) > 4:
        s = s[2:-2].strip()
    elif s.startswith(r"\[") and s.endswith(r"\]") and len(s) > 4:
        s = s[2:-2].strip()

    depth = 0
    escaped = False
    for ch in s:
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1

    if depth > 0:
        issues.append(f"added {depth} missing '}}'")
        s = s + ("}" * depth)
    elif depth < 0:
        excess = -depth
        issues.append(f"trimmed {excess} extra '}}'")
        while excess > 0 and s.endswith("}"):
            s = s[:-1]
            excess -= 1

    left_cnt = len(re.findall(r"\\left(?![a-zA-Z])", s))
    right_cnt = len(re.findall(r"\\right(?![a-zA-Z])", s))
    if left_cnt > right_cnt:
        issues.append("balanced \\left with \\right.")
        s = s + (" \\right." * (left_cnt - right_cnt))

    return s.strip(), issues


_BRACE3 = r"\{(?:[^{}\n]|\{(?:[^{}\n]|\{[^{}\n]*\})*\})*\}"
_LATEX_SUB_SUP = rf"(?:{_BRACE3}|_[a-zA-Z0-9]+|_{_BRACE3}|\^[a-zA-Z0-9]+|\^{_BRACE3})"

_BARE_LATEX_SEG_SPLIT = re.compile(r"(\$\$[\s\S]*?\$\$|\$[^$\n]+\$|`[^`]+`|\[[^\]]+\]\(board:[^)]+\))")
_BARE_LATEX_PAREN_RE = re.compile(r"\(([^()\n]*\\[a-zA-Z]{2,}[^()\n]*)\)")
_BARE_SQRT_BRACE_RE = re.compile(r"(?<![\\$A-Za-z])sqrt\{([^{}\n]+)\}")
_BARE_SQRT_TOKEN_RE = re.compile(r"(?<![\\$A-Za-z])sqrt([A-Za-z](?:_[A-Za-z0-9{}]+|\^[A-Za-z0-9{}]+)+)\b")
_BARE_LATEX_CMD_RE = re.compile(
    rf"(?<![\\$a-zA-Z0-9])(\\(?:lambda|sigma|Sigma|Delta|Gamma|Omega|Theta|Phi|Psi|alpha|beta|gamma|delta|epsilon|varepsilon|theta|phi|psi|omega|mu|nu|rho|tau|pi|det|dim|rank|ker|tr|trace|diag|frac|dfrac|tfrac|sqrt|sum|prod|int|mathbf|mathrm|mathcal|mathbb|text|textbf|textit|vec|hat|bar|tilde|neq|ne|leq|le|geq|ge|approx|equiv|sim|cdot|times|pm|mp|infty|partial|nabla|forall|exists|in|notin|subset|subseteq|cup|cap|rightarrow|Rightarrow|implies|iff|to|leftarrow|Leftarrow|dots|cdots|ldots|softmax|log|exp|max|min)(?![a-zA-Z]){_LATEX_SUB_SUP}*)"
)


def wrap_bare_latex_in_prose(text: Any) -> str:
    """Wrap bare LaTeX expressions (including nested braces & leading variables) in `$...$` without touching existing math/code."""
    src = heal_latex_escapes(coerce_text_content(text))
    if not src or ("\\" not in src and "sqrt" not in src):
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
            or (seg.endswith(")") and "(board:" in seg)
        ):
            rebuilt.append(seg)
            continue
        norm_seg = _BARE_SQRT_BRACE_RE.sub(r"\\sqrt{\1}", seg)
        norm_seg = _BARE_SQRT_TOKEN_RE.sub(r"\\sqrt{\1}", norm_seg)
        wrapped = _BARE_LATEX_PAREN_RE.sub(r"$(\1)$", norm_seg)
        sub_parts = re.split(r"(\$[^$\n]+\$)", wrapped)
        wrapped_seg = "".join(
            sub if (sub.startswith("$") and sub.endswith("$")) else _BARE_LATEX_CMD_RE.sub(r"$\1$", sub)
            for sub in sub_parts
            if sub
        )
        # Merge adjacent math fragments separated only by operators/spaces or short subscripts
        for _ in range(6):
            next_seg = re.sub(
                r"\$([^$\n]+)\$([\s0-9=<>+\-*/^_:|()\[\]]*)\$([^$\n]+)\$",
                r"$\1\2\3$",
                wrapped_seg,
            )
            if next_seg == wrapped_seg:
                break
            wrapped_seg = next_seg
        # Absorb leading variable with sub/superscript (e.g. W_i^Q $\in ...$) strictly at plain->math segment boundaries
        seg_tokens = re.split(r"(\$[^$\n]+\$)", wrapped_seg)
        for ti in range(len(seg_tokens) - 1):
            plain_s = seg_tokens[ti]
            math_s = seg_tokens[ti + 1]
            if not (math_s.startswith("$") and math_s.endswith("$") and not plain_s.startswith("$")):
                continue
            lead_m = re.search(
                r"(?<![A-Za-zÀ-ỹ$])([A-Za-z](?:_[A-Za-z0-9{}]+|\^[A-Za-z0-9{}]+)+)\s*$",
                plain_s,
            )
            if lead_m:
                seg_tokens[ti] = plain_s[: lead_m.start()]
                seg_tokens[ti + 1] = f"${lead_m.group(1)} {math_s[1:-1]}$"
        wrapped_seg = "".join(seg_tokens)
        rebuilt.append(wrapped_seg)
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


def _protect_latex_in_json_strings(text: str) -> str:
    """Escape single unescaped backslashes before LaTeX commands inside JSON strings before json.loads runs."""
    if "\\" not in text:
        return text
    out: List[str] = []
    in_string = False
    idx = 0
    n = len(text)
    while idx < n:
        ch = text[idx]
        if ch == '"':
            bs = 0
            lb = idx - 1
            while lb >= 0 and text[lb] == "\\":
                bs += 1
                lb -= 1
            if bs % 2 == 0:
                in_string = not in_string
            out.append(ch)
            idx += 1
            continue
        if in_string and ch == "\\":
            nxt = text[idx + 1] if idx + 1 < n else ""
            if nxt == "\\":
                out.append("\\\\")
                idx += 2
                continue
            if nxt in {"t", "f", "b", "r", "n"} and _LATEX_CTRL_PREFIX_RE.match(text[idx + 1 :]):
                out.append("\\\\" + nxt)
                idx += 2
                continue
            out.append(ch)
            idx += 1
            continue
        out.append(ch)
        idx += 1
    return "".join(out)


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
                if next_char in {"b", "f", "n", "r", "t"} and _LATEX_CTRL_PREFIX_RE.match(text[idx + 1 :]):
                    escaped.append("\\\\" + next_char)
                else:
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
    candidate = _protect_latex_in_json_strings(extract_json_object(text))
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
    "plot": "plot_math",
    "graph": "plot_math",
    "vectors": "vector_space",
    "vector": "vector_space",
    "flowchart": "diagram_flow",
    "diagram": "diagram_flow",
    "matrix": "matrix_op",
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
    "plot_math",
    "vector_space",
    "diagram_flow",
    "matrix_op",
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

    for domain_field in ("x_domain", "y_domain"):
        raw_dom = data.get(domain_field)
        if isinstance(raw_dom, (list, tuple)) and len(raw_dom) == 2:
            try:
                lo_v, hi_v = float(raw_dom[0]), float(raw_dom[1])
                data[domain_field] = [lo_v, hi_v] if hi_v > lo_v else [hi_v, lo_v + 1.0]
            except (TypeError, ValueError):
                data[domain_field] = None
        else:
            data[domain_field] = None

    for dict_field in ("simulation", "preset_params", "challenge", "shaded_region", "slider", "angle_arc", "result_matrix"):
        val = data.get(dict_field)
        data[dict_field] = dict(val) if isinstance(val, dict) else None

    for dict_list_field in ("functions", "points", "vectors", "nodes", "edges", "matrices"):
        val = data.get(dict_list_field)
        if isinstance(val, list):
            data[dict_list_field] = [dict(x) for x in val if isinstance(x, dict)]
        else:
            data[dict_list_field] = []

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
        "layout",
        "operator",
        "pointer_label",
        "pinned_takeaway",
    ):
        if data.get(str_field) is None:
            data.pop(str_field, None)
        else:
            data[str_field] = heal_latex_escapes(str(data[str_field]))

    for tex_field in ("latex", "prompt_latex"):
        if data.get(tex_field):
            repaired_tex, _ = validate_and_repair_katex(data[tex_field])
            data[tex_field] = repaired_tex

    for prose_field in ("narration", "hint", "text", "markdown", "note", "reason"):
        if data.get(prose_field) and ("\\" in data[prose_field] or "sqrt" in data[prose_field]):
            data[prose_field] = wrap_bare_latex_in_prose(data[prose_field])

    if op == "pin_excerpt" and not data.get("markdown"):
        fallback_excerpt = data.get("text") or raw.get("quote")
        if fallback_excerpt:
            md_val = heal_latex_escapes(str(fallback_excerpt))
            data["markdown"] = wrap_bare_latex_in_prose(md_val) if ("\\" in md_val or "sqrt" in md_val) else md_val
    if op == "note" and not data.get("text") and raw.get("content"):
        txt_val = heal_latex_escapes(str(raw["content"]))
        data["text"] = wrap_bare_latex_in_prose(txt_val) if ("\\" in txt_val or "sqrt" in txt_val) else txt_val
    if op == "plot_math":
        if not data.get("functions") and raw.get("fn"):
            expr_str = str(raw["fn"]).strip()
            if expr_str:
                data["functions"] = [{"expr": expr_str, "label": expr_str}]
        if data.get("x_domain") is None and raw.get("x_min") is not None and raw.get("x_max") is not None:
            try:
                lo_v, hi_v = float(raw["x_min"]), float(raw["x_max"])
                data["x_domain"] = [lo_v, hi_v] if hi_v > lo_v else [hi_v, lo_v + 1.0]
            except (TypeError, ValueError):
                pass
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
    "plot_math",
    "vector_space",
    "diagram_flow",
    "matrix_op",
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
    "plot_math",
    "vector_space",
    "diagram_flow",
    "matrix_op",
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
            matched_sheet = sheet
            if target_id:
                matched = next((it for it in items if it.get("id") == target_id), None)
                if matched is None:
                    for s in sheets:
                        matched = next((it for it in s.get("items", []) if it.get("id") == target_id), None)
                        if matched is not None:
                            matched_sheet = s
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
                    if target_id and isinstance(matched_sheet, dict):
                        stale_ids = {f"remedy_{target_id}", f"scaffold_{target_id}"}
                        matched_sheet["items"] = [
                            it for it in matched_sheet.get("items", []) if it.get("id") not in stale_ids
                        ]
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
        elif it.get("op") == "plot_math":
            if it.get("title"):
                row["title"] = str(it["title"])[:80]
            funcs = [str(f.get("expr") or "")[:40] for f in (it.get("functions") or [])[:3] if isinstance(f, dict)]
            if funcs:
                row["functions"] = funcs
        elif it.get("op") == "vector_space":
            if it.get("title"):
                row["title"] = str(it["title"])[:80]
            vecs = [str(v.get("label") or f"({v.get('dx')},{v.get('dy')})")[:30] for v in (it.get("vectors") or [])[:4] if isinstance(v, dict)]
            if vecs:
                row["vectors"] = vecs
        elif it.get("op") == "diagram_flow":
            if it.get("title"):
                row["title"] = str(it["title"])[:80]
            nodes = [str(n.get("label") or n.get("id") or "")[:30] for n in (it.get("nodes") or [])[:6] if isinstance(n, dict)]
            if nodes:
                row["nodes"] = nodes
        elif it.get("op") == "matrix_op":
            if it.get("title"):
                row["title"] = str(it["title"])[:80]
            mats = [str(m.get("label") or "")[:30] for m in (it.get("matrices") or [])[:3] if isinstance(m, dict)]
            if mats:
                row["matrices"] = mats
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


_BOARD_BLOCK_ANCHOR_OPS = _NARRATION_BOARD_OPS | {"fill_blank", "note"}


class StreamingBeatExtractor:
    """Incrementally separates plain speech deltas from ``[[BOARD_START]]...[[BOARD_END]]``, ``[[BOARD:{...}]]``, ``[[VISUAL:{...}]]``, and Professor control cues."""

    _TAG_MARKERS = (
        "[[TOOL_CALL:",
        "[[BOARD_START]]",
        "[[BOARD_START:",
        "[[BOARD_END]]",
        "[[BOARD_END:",
        "[[STEP:",
        "[[BOARD:",
        "[[STAGE:",
        "[[VISUAL:",
        "[[CHECKPOINT:",
        "[[SPAWN_SIMULATION:",
        "[[LOOKUP_SECTION:",
        "[[ESCALATE_GLOBAL:",
        "[[VERIFIED:",
        "[[UI_ACTION:",
        "[[LESSON_COMPLETE]]",
        "[[LESSON_COMPLETE:",
    )

    def __init__(self) -> None:
        self._buf: str = ""
        self._action_seq: int = 0
        self._in_board_block: bool = False
        self._board_session_seq: int = 0
        self._board_session_id: str = ""
        self._board_session_title: str = ""
        self._board_session_steps: List[Dict[str, str]] = []
        self._active_board_step_id: str = ""
        self._pending_board_intro: str = ""
        self._started_step_ids: set[str] = set()
        self._step_has_seed_narration: set[str] = set()
        self._discard_until_close: bool = False

    def _find_earliest_marker(self, start: int = 0) -> tuple[int, str]:
        best_idx = -1
        best_marker = ""
        for marker in self._TAG_MARKERS:
            idx = self._buf.find(marker, start)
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

    def _route_prose_chunk(self, chunk: str) -> List[Dict[str, Any]]:
        if not chunk:
            return []
        if not self._in_board_block:
            return [{"type": "token_delta", "content": chunk}]
        if self._active_board_step_id:
            txt = chunk
            if self._active_board_step_id not in self._started_step_ids:
                txt = txt.lstrip("\r\n ")
                if not txt:
                    return []
                self._started_step_ids.add(self._active_board_step_id)
                if self._active_board_step_id in self._step_has_seed_narration:
                    txt = " " + txt
            return [
                {
                    "type": "board_narration_delta",
                    "target_id": self._active_board_step_id,
                    "content": txt,
                }
            ]
        self._pending_board_intro += chunk
        return []

    def _open_board_block(self, obj: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        if self._in_board_block:
            events.extend(self._close_board_block({}))
        meta = obj if isinstance(obj, dict) else {}
        self._board_session_seq += 1
        self._in_board_block = True
        self._board_session_id = f"bsess_{self._board_session_seq}"
        self._board_session_title = str(meta.get("title") or meta.get("topic") or "").strip()
        self._board_session_steps = []
        self._active_board_step_id = ""
        self._pending_board_intro = ""
        self._started_step_ids = set()
        self._step_has_seed_narration = set()
        events.append(
            {
                "type": "stage_directive",
                "stage": {
                    "mode": "board",
                    "board_event": "start",
                    "session_id": self._board_session_id,
                    "title": self._board_session_title,
                },
            }
        )
        return events

    def _close_board_block(self, obj: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        if not self._in_board_block:
            return []
        meta = obj if isinstance(obj, dict) else {}
        takeaway = str(meta.get("takeaway") or meta.get("pin_takeaway") or "").strip()
        events: List[Dict[str, Any]] = []
        if self._board_session_steps:
            pills = " ".join(f"[↗ #{s['id']}](board:{s['id']})" for s in self._board_session_steps)
            clean_title = self._board_session_title.replace("|", "·").replace("\n", " ").strip()
            clean_takeaway = takeaway.replace("\n", " ").strip()
            card_line = f"\n\n> [BOARD_SESSION] {clean_title} | {pills}"
            if clean_takeaway:
                card_line += f" || {clean_takeaway}"
            card_line += "\n\n"
            events.append(
                {
                    "type": "token_delta",
                    "content": card_line,
                    "is_board_session_card": True,
                }
            )
        elif self._pending_board_intro.strip():
            events.append({"type": "token_delta", "content": self._pending_board_intro})

        events.append(
            {
                "type": "stage_directive",
                "stage": {
                    "mode": "board_end",
                    "board_event": "end",
                    "session_id": self._board_session_id,
                    "title": self._board_session_title,
                    "steps": list(self._board_session_steps),
                    "pin_takeaway": takeaway,
                },
            }
        )
        self._in_board_block = False
        self._active_board_step_id = ""
        self._board_session_steps = []
        self._pending_board_intro = ""
        self._started_step_ids = set()
        self._step_has_seed_narration = set()
        return events

    def _emit_board_action_events(self, obj: Dict[str, Any]) -> List[Dict[str, Any]]:
        norm = normalize_board_action(obj, idx=self._action_seq)
        if not norm:
            return []
        events: List[Dict[str, Any]] = []
        ev_payload: Dict[str, Any] = {"type": "board_action", "board_action": norm}
        if self._in_board_block:
            ev_payload["in_board_block"] = True
            ev_payload["board_session_id"] = self._board_session_id
            op = norm.get("op", "")
            target_id = (
                str(norm.get("table_id") or "trace_1")
                if op == "trace_step"
                else str(norm.get("id") or "")
            )
            if op in _BOARD_BLOCK_ANCHOR_OPS and target_id:
                self._active_board_step_id = target_id
                if str(norm.get("narration") or "").strip():
                    self._step_has_seed_narration.add(target_id)
                if not any(s["id"] == target_id for s in self._board_session_steps):
                    self._board_session_steps.append(
                        {
                            "id": target_id,
                            "op": str(op),
                            "label": str(norm.get("title") or norm.get("label") or op),
                        }
                    )
        events.append(ev_payload)
        if self._in_board_block and self._pending_board_intro.strip() and self._active_board_step_id:
            intro = self._pending_board_intro.strip()
            self._pending_board_intro = ""
            self._started_step_ids.add(self._active_board_step_id)
            events.append(
                {
                    "type": "board_narration_delta",
                    "target_id": self._active_board_step_id,
                    "content": intro + " ",
                }
            )
        return events

    def _emit_tag(self, marker: str, body: str) -> List[Dict[str, Any]]:
        if marker in {"[[LESSON_COMPLETE]]", "[[LESSON_COMPLETE:"}:
            events = self._close_board_block({}) if self._in_board_block else []
            events.append({"type": "lesson_complete"})
            return events
        if marker == "[[BOARD_START]]":
            return self._open_board_block({})
        if marker == "[[BOARD_END]]":
            return self._close_board_block({})

        self._action_seq += 1
        try:
            obj = parse_json_object(body) if body.strip() else {}
        except Exception:
            if marker == "[[BOARD_START:":
                return self._open_board_block({})
            if marker == "[[BOARD_END:":
                return self._close_board_block({})
            return []

        if marker == "[[BOARD_START:":
            return self._open_board_block(obj)
        if marker == "[[BOARD_END:":
            return self._close_board_block(obj)
        if marker == "[[TOOL_CALL:":
            tool_name = str(obj.get("tool") or obj.get("name") or "").strip()
            raw_args = obj.get("args")
            if not isinstance(raw_args, dict):
                raw_args = {k: v for k, v in obj.items() if k not in {"tool", "name", "thought"}}
            return [
                {
                    "type": "tool_call",
                    "tool_call": {
                        "tool": tool_name,
                        "args": raw_args,
                        "thought": str(obj.get("thought") or "").strip(),
                    },
                }
            ]
        if marker in {"[[BOARD:", "[[STEP:"}:
            return self._emit_board_action_events(obj)
        if marker == "[[STAGE:":
            raw_mode = str(obj.get("mode") or "split").strip().lower()
            if raw_mode in {"theory", "chat", "dialogue", "conceptual"}:
                norm_mode = "dialogue"
            elif raw_mode in {"board", "canvas", "scratchpad", "visual"}:
                norm_mode = "board"
            else:
                norm_mode = "split"
            return [
                {
                    "type": "stage_directive",
                    "stage": {
                        "mode": norm_mode,
                        "pin_takeaway": str(obj.get("pin_takeaway") or obj.get("takeaway") or "").strip(),
                    },
                }
            ]
        if marker == "[[VISUAL:":
            norm_v = _normalize_visual_action(obj)
            return [{"type": "visual_action", "visual_action": norm_v}] if norm_v else []
        if marker == "[[CHECKPOINT:":
            return [{"type": "checkpoint_directive", "checkpoint": obj}]
        if marker == "[[SPAWN_SIMULATION:":
            return [{"type": "spawn_simulation", "spawn_simulation": obj}]
        if marker == "[[LOOKUP_SECTION:":
            return [{"type": "lookup_section", "lookup_section": obj}]
        if marker == "[[ESCALATE_GLOBAL:":
            return [
                {
                    "type": "escalate_global",
                    "escalate_global": {
                        "query": str(obj.get("query") or "").strip(),
                        "scope": str(obj.get("scope") or "file").strip().lower(),
                    },
                }
            ]
        if marker == "[[VERIFIED:":
            raw_list = obj.get("concepts") or []
            concepts = [str(c).strip() for c in raw_list if str(c).strip()] if isinstance(raw_list, list) else []
            return [{"type": "verified_concepts", "concepts": concepts}]
        if marker == "[[UI_ACTION:":
            from runtime.ui_action_bus import normalize_ui_action

            norm_ui = normalize_ui_action(obj, idx=self._action_seq)
            return [{"type": "ui_action", "ui_action": norm_ui}] if norm_ui else []
        return []

    def feed(self, delta: str) -> List[Dict[str, Any]]:
        if not delta:
            return []
        self._buf += delta
        events: List[Dict[str, Any]] = []

        while self._buf:
            if self._discard_until_close:
                close_idx = self._buf.find("]]")
                next_idx, _ = self._find_earliest_marker()
                if close_idx != -1 and (next_idx == -1 or close_idx < next_idx):
                    self._buf = self._buf[close_idx + 2 :]
                    self._discard_until_close = False
                    continue
                if next_idx != -1:
                    self._buf = self._buf[next_idx:]
                    self._discard_until_close = False
                    continue
                hold = max(1 if self._buf.endswith("]") else 0, self._trailing_prefix_len(self._buf))
                self._buf = self._buf[len(self._buf) - hold :] if hold > 0 else ""
                break

            idx, marker = self._find_earliest_marker()
            if idx == -1:
                hold = self._trailing_prefix_len(self._buf)
                emit_len = len(self._buf) - hold
                if emit_len > 0:
                    events.extend(self._route_prose_chunk(self._buf[:emit_len]))
                    self._buf = self._buf[emit_len:]
                break

            if idx > 0:
                events.extend(self._route_prose_chunk(self._buf[:idx]))
                self._buf = self._buf[idx:]

            if marker in {"[[LESSON_COMPLETE]]", "[[BOARD_START]]", "[[BOARD_END]]"}:
                self._buf = self._buf[len(marker):]
                events.extend(self._emit_tag(marker, ""))
                continue

            end_pos = self._scan_tag_end(self._buf, len(marker))
            if end_pos is None:
                max_unclosed_len = 16384 if marker == "[[UI_ACTION:" else 2400
                if len(self._buf) >= max_unclosed_len:
                    close_idx = self._buf.find("]]", len(marker))
                    next_idx, _ = self._find_earliest_marker(start=len(marker))
                    if close_idx != -1 and (next_idx == -1 or close_idx < next_idx):
                        self._buf = self._buf[close_idx + 2 :]
                        continue
                    if next_idx != -1:
                        self._buf = self._buf[next_idx:]
                        continue
                    self._discard_until_close = True
                    hold = max(1 if self._buf.endswith("]") else 0, self._trailing_prefix_len(self._buf))
                    self._buf = self._buf[len(self._buf) - hold :] if hold > 0 else ""
                    break
                break

            inner = self._buf[len(marker) : end_pos - 2].strip()
            self._buf = self._buf[end_pos:]
            events.extend(self._emit_tag(marker, inner))

        return events

    def flush(self) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        if self._discard_until_close:
            self._buf = ""
            self._discard_until_close = False
        while self._buf:
            idx, marker = self._find_earliest_marker()
            if idx == -1:
                events.extend(self._route_prose_chunk(self._buf))
                self._buf = ""
                break
            if idx > 0:
                events.extend(self._route_prose_chunk(self._buf[:idx]))
                self._buf = self._buf[idx:]
            if marker in {"[[LESSON_COMPLETE]]", "[[BOARD_START]]", "[[BOARD_END]]"}:
                self._buf = self._buf[len(marker):]
                events.extend(self._emit_tag(marker, ""))
                continue
            end_pos = self._scan_tag_end(self._buf, len(marker))
            if end_pos is not None:
                inner = self._buf[len(marker) : end_pos - 2].strip()
                self._buf = self._buf[end_pos:]
                events.extend(self._emit_tag(marker, inner))
                continue
            close_idx = self._buf.find("]]", len(marker))
            next_idx, _ = self._find_earliest_marker(start=len(marker))
            if close_idx != -1 and (next_idx == -1 or close_idx < next_idx):
                self._buf = self._buf[close_idx + 2 :]
                continue
            if next_idx != -1:
                self._buf = self._buf[next_idx:]
                continue
            self._buf = ""
            break
        if self._in_board_block:
            events.extend(self._close_board_block({}))
        return events


def _to_speech_text(markdown_chunk: str, fallback_label: str = "") -> str:
    plain = re.sub(r"\$\$?.*?\$\$?", " ", markdown_chunk, flags=re.DOTALL)
    plain = re.sub(r"[*_`#>|]", " ", plain)
    plain = re.sub(r"\s+", " ", plain).strip()
    if len(plain) > 320:
        plain = plain[:317].rsplit(" ", 1)[0] + "..."
    return plain or fallback_label


_INLINE_REF_OPS = frozenset({
    "write_eq",
    "transform_eq",
    "plot_math",
    "vector_space",
    "diagram_flow",
    "matrix_op",
    "fill_blank",
    "pin_excerpt",
    "pin_simulation",
    "trace_step",
})


def _strip_board_tags(raw: str) -> str:
    """Remove balanced non-visual inline markers, collapsing [[BOARD_START]]...[[BOARD_END]] into one Board Session card."""
    text_in = str(raw or "")
    if "[[BOARD_START" in text_in or "[[STEP:" in text_in:
        vis_matches: List[str] = []

        def _mask_vis(match: re.Match[str]) -> str:
            token = f" __YLP_VIS_{len(vis_matches)}__ "
            vis_matches.append(match.group(0))
            return token

        masked = re.sub(r"\[\[VISUAL:(\{.*?\})\]\]", _mask_vis, text_in, flags=re.DOTALL)
        ext = StreamingBeatExtractor()
        streamed = ext.feed(masked) + ext.flush()
        out_parts: List[str] = []
        for ev in streamed:
            ev_type = ev.get("type")
            if ev_type == "token_delta":
                out_parts.append(str(ev.get("content") or ""))
            elif ev_type == "board_action" and not ev.get("in_board_block"):
                act = ev.get("board_action") or {}
                if act.get("op") in _INLINE_REF_OPS:
                    ref_id = (
                        str(act.get("table_id") or "trace_1")
                        if act.get("op") == "trace_step"
                        else str(act.get("id") or "")
                    )
                    if ref_id:
                        out_parts.append(f" [↗ #{ref_id}](board:{ref_id}) ")
        stripped_vis = "".join(out_parts)
        for v_idx, v_raw in enumerate(vis_matches):
            token = f"__YLP_VIS_{v_idx}__"
            if token in stripped_vis:
                stripped_vis = stripped_vis.replace(token, v_raw)
            else:
                stripped_vis = f"{stripped_vis}\n\n{v_raw}"
        stripped_vis = re.sub(r"[ \t]{2,}", " ", stripped_vis)
        return re.sub(r"\n{3,}", "\n\n", stripped_vis).strip()

    stripped = text_in.replace("[[LESSON_COMPLETE]]", "").replace("[[BOARD_START]]", "").replace("[[BOARD_END]]", "")
    markers = (
        "[[TOOL_CALL:",
        "[[BOARD_START:",
        "[[BOARD_END:",
        "[[STEP:",
        "[[BOARD:",
        "[[STAGE:",
        "[[CHECKPOINT:",
        "[[SPAWN_SIMULATION:",
        "[[LOOKUP_SECTION:",
        "[[ESCALATE_GLOBAL:",
        "[[VERIFIED:",
        "[[UI_ACTION:",
        "[[LESSON_COMPLETE:",
    )
    ref_seq = 0
    all_markers_with_visual = markers + ("[[VISUAL:",)
    out: List[str] = []
    pos = 0
    while pos < len(stripped):
        idx = -1
        marker = ""
        for m in markers:
            m_idx = stripped.find(m, pos)
            if m_idx != -1 and (idx == -1 or m_idx < idx):
                idx = m_idx
                marker = m
        if idx == -1:
            out.append(stripped[pos:])
            break
        out.append(stripped[pos:idx])
        end_pos = StreamingBeatExtractor._scan_tag_end(stripped, idx + len(marker))
        if end_pos is None:
            close_idx = stripped.find("]]", idx + len(marker))
            next_marker_pos = -1
            for m in all_markers_with_visual:
                m_idx = stripped.find(m, idx + len(marker))
                if m_idx != -1 and (next_marker_pos == -1 or m_idx < next_marker_pos):
                    next_marker_pos = m_idx
            if next_marker_pos != -1 and (close_idx == -1 or next_marker_pos < close_idx):
                pos = next_marker_pos
            elif close_idx != -1:
                pos = close_idx + 2
            else:
                break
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
            "stage_directives": [],
            "tool_calls": [],
            "checkpoint": None,
            "spawn_simulation": None,
            "lookup_section": None,
            "escalate_global": None,
            "ui_actions": [],
            "lesson_complete": False,
        }

    extractor = StreamingBeatExtractor()
    streamed = extractor.feed(raw) + extractor.flush()

    narration_by_id: Dict[str, List[str]] = {}
    for ev in streamed:
        if ev.get("type") == "board_narration_delta":
            tid = str(ev.get("target_id") or "").strip()
            chunk_n = str(ev.get("content") or "")
            if tid and chunk_n:
                narration_by_id.setdefault(tid, []).append(chunk_n)

    # Pair in-block narration or trailing spoken explanation with each board step
    board_actions: List[Dict[str, Any]] = []
    for pos, ev in enumerate(streamed):
        if ev.get("type") != "board_action":
            continue
        act = dict(ev["board_action"])
        tid = (
            str(act.get("table_id") or "trace_1")
            if act.get("op") == "trace_step"
            else str(act.get("id") or "")
        )
        block_chunks = narration_by_id.get(tid)
        if block_chunks:
            merged_n = wrap_bare_latex_in_prose(re.sub(r"\s+", " ", "".join(block_chunks)).strip())
            if merged_n:
                existing_n = str(act.get("narration") or "").strip()
                act["narration"] = f"{existing_n} {merged_n}".strip() if existing_n else merged_n
        elif act.get("op") in _NARRATION_BOARD_OPS and not str(act.get("narration") or "").strip() and not ev.get("in_board_block"):
            trailing: List[str] = []
            for nxt in streamed[pos + 1 :]:
                nxt_type = nxt.get("type")
                if nxt_type == "token_delta":
                    trailing.append(str(nxt.get("content") or ""))
                elif nxt_type in {
                    "board_action",
                    "board_narration_delta",
                    "stage_directive",
                    "checkpoint_directive",
                    "spawn_simulation",
                    "lookup_section",
                    "lesson_complete",
                    "verified_concepts",
                    "ui_action",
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
    stage_directives = [ev["stage"] for ev in streamed if ev.get("type") == "stage_directive" and isinstance(ev.get("stage"), dict)]
    tool_calls = [ev["tool_call"] for ev in streamed if ev.get("type") == "tool_call" and isinstance(ev.get("tool_call"), dict)]
    ui_actions = [ev["ui_action"] for ev in streamed if ev.get("type") == "ui_action" and isinstance(ev.get("ui_action"), dict)]
    lesson_complete = any(ev.get("type") == "lesson_complete" for ev in streamed)
    spoken_text = "".join(ev["content"] for ev in streamed if ev.get("type") == "token_delta").strip()

    clean_md, visual_beats = extract_visual_beats(raw)
    if not clean_md and spoken_text:
        clean_md = spoken_text
    return {
        "clean_markdown": clean_md,
        "visual_beats": visual_beats,
        "board_actions": board_actions,
        "stage_directives": stage_directives,
        "tool_calls": tool_calls,
        "ui_actions": ui_actions,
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


def scope_telemetry_for_course(
    workspace_telemetry: Optional[Dict[str, Any]],
    course_id: str,
) -> Optional[Dict[str, Any]]:
    """Return a copy of workspace_telemetry with course-scoped fields cleared when course_id mismatches."""
    if not isinstance(workspace_telemetry, dict) or not workspace_telemetry:
        return None
    scoped = dict(workspace_telemetry)
    cid = str(course_id or "").strip()
    wt_cid = str(scoped.get("course_id") or "").strip()
    if cid and wt_cid and wt_cid != cid:
        scoped["course_id"] = cid
        scoped["discipline_category"] = None
        scoped["project_enabled"] = False
        scoped["project_frozen"] = False
        scoped["project_title"] = None
        scoped["project_studio"] = None
    return scoped


def build_project_studio_context(
    graph_db: Any,
    *,
    user_id: str,
    course_id: str = "",
    target_file: str = "",
    target_section: str = "",
    workspace_telemetry: Optional[Dict[str, Any]] = None,
    language: str = "",
) -> Optional[Dict[str, Any]]:
    """Build compact Stage 3 Project Studio context from Graph/FSRS state and scoped telemetry."""
    clean_uid = str(user_id or "guest_01").strip() or "guest_01"
    clean_file = str(target_file or "").strip()
    clean_sec = str(target_section or "").strip()
    resolved_cid = str(course_id or "").strip()
    if not resolved_cid and clean_file.startswith("course::"):
        resolved_cid = clean_file[len("course::"):].strip()
    if not resolved_cid and clean_file and graph_db is not None and hasattr(graph_db, "find_course_by_doc"):
        try:
            found = graph_db.find_course_by_doc(clean_file)
            if isinstance(found, dict) and found.get("course_id"):
                resolved_cid = str(found["course_id"]).strip()
        except Exception:
            pass
    if not resolved_cid and isinstance(workspace_telemetry, dict):
        resolved_cid = str(workspace_telemetry.get("course_id") or "").strip()

    scoped_wt = scope_telemetry_for_course(workspace_telemetry, resolved_cid)
    ps_tel = (
        scoped_wt.get("project_studio")
        if isinstance(scoped_wt, dict) and isinstance(scoped_wt.get("project_studio"), dict)
        else {}
    )

    ps_state: Optional[Dict[str, Any]] = None
    if resolved_cid and graph_db is not None and hasattr(graph_db, "get_course_project_state"):
        try:
            raw_ps = graph_db.get_course_project_state(resolved_cid, user_id=clean_uid)
            if isinstance(raw_ps, dict):
                ps_state = raw_ps
        except Exception:
            ps_state = None

    if isinstance(ps_state, dict):
        if ps_state.get("enabled") is False or ps_state.get("frozen") is True:
            return None
        ws = ps_state.get("workspace")
        if isinstance(ws, dict):
            milestones = [m for m in (ws.get("milestones") or []) if isinstance(m, dict)]
            active_ms: Optional[Dict[str, Any]] = None
            tel_mid = str(ps_tel.get("active_milestone_id") or "").strip()
            ws_mid = str(ws.get("active_milestone_id") or "").strip()
            if tel_mid:
                active_ms = next((m for m in milestones if str(m.get("milestone_id") or "").strip() == tel_mid), None)
            if active_ms is None and ws_mid:
                active_ms = next((m for m in milestones if str(m.get("milestone_id") or "").strip() == ws_mid), None)
            if active_ms is None and clean_sec:
                low_sec = clean_sec.lower()
                active_ms = next(
                    (
                        m
                        for m in milestones
                        if any(str(s or "").strip().lower() == low_sec for s in (m.get("linked_sections") or []))
                        or str(m.get("linked_chapter") or "").strip().lower() == low_sec
                    ),
                    None,
                )
            if active_ms is None and milestones:
                active_ms = next(
                    (m for m in milestones if str(m.get("status") or "") in {"in_progress", "submitted", "available"}),
                    milestones[0],
                )

            req_ids = (
                [str(c).strip() for c in (active_ms.get("required_concept_ids") or []) if str(c).strip()]
                if active_ms
                else []
            )
            ctx_lang = normalize_lang(
                ws.get("language") or language or (scoped_wt or {}).get("language") or "vi"
            )
            badges: List[Dict[str, Any]] = []
            if req_ids and graph_db is not None and hasattr(graph_db, "get_concept_readiness"):
                try:
                    try:
                        raw_badges = graph_db.get_concept_readiness(
                            clean_uid,
                            req_ids,
                            language=ctx_lang,
                        )
                    except TypeError:
                        raw_badges = graph_db.get_concept_readiness(clean_uid, req_ids)
                    if isinstance(raw_badges, list):
                        badges = [b for b in raw_badges if isinstance(b, dict)]
                except Exception:
                    badges = []
            if not badges and active_ms:
                badges = [b for b in (active_ms.get("concept_badges") or []) if isinstance(b, dict)]

            misconceptions: List[Dict[str, str]] = []
            missing_concepts: List[str] = []
            learned_concepts: List[str] = []
            for b in badges:
                st = str(b.get("status") or "unlearned").strip().lower()
                lbl = str(b.get("label") or b.get("concept_id") or "").strip()
                cid_b = str(b.get("concept_id") or lbl).strip()
                if st == "has_misconception":
                    misconceptions.append({
                        "concept_id": cid_b,
                        "label": lbl or cid_b,
                        "detail": str(b.get("misconception_detail") or "").strip(),
                    })
                elif st in {"unlearned", "due"}:
                    if lbl:
                        missing_concepts.append(f"{lbl} ({st})" if st == "due" else lbl)
                elif st == "learned":
                    if lbl:
                        learned_concepts.append(lbl)

            deliverables = [d for d in ((active_ms or {}).get("deliverables") or []) if isinstance(d, dict)]
            tel_did = str(ps_tel.get("active_deliverable_id") or "").strip()
            active_deliv = (
                next((d for d in deliverables if str(d.get("deliverable_id") or "").strip() == tel_did), None)
                if tel_did
                else None
            )
            if active_deliv is None and deliverables:
                active_deliv = deliverables[0]

            revisions = [r for r in ((active_ms or {}).get("revisions") or []) if isinstance(r, dict)]
            unmet_criteria: List[str] = []
            if revisions:
                latest_rev = revisions[-1]
                for cr in latest_rev.get("criteria_results") or []:
                    if isinstance(cr, dict) and str(cr.get("status") or "").strip().lower() != "met":
                        c_txt = str(cr.get("criterion_text") or "").strip()
                        if c_txt:
                            unmet_criteria.append(c_txt)
            if not unmet_criteria and active_ms:
                raw_ac = active_ms.get("acceptance_criteria") or (active_deliv or {}).get("acceptance_criteria") or []
                unmet_criteria = [str(c).strip() for c in raw_ac if str(c).strip()][:5]

            draft_chars = (
                int(ps_tel["draft_char_count"])
                if ps_tel.get("draft_char_count") is not None
                else len(str((active_deliv or {}).get("draft_content") or ""))
            )
            sub_cnt = (
                int(ps_tel["submission_count"])
                if ps_tel.get("submission_count") is not None
                else len(revisions)
            )
            blk_cnt = (
                int(ps_tel["pinned_blocks_count"])
                if ps_tel.get("pinned_blocks_count") is not None
                else len(ws.get("building_blocks") or [])
            )
            unmet_cnt = (
                len(unmet_criteria)
                if unmet_criteria
                else int(ps_tel.get("unmet_criteria_count") or 0)
            )

            return {
                "course_id": resolved_cid,
                "project_id": str(ws.get("project_id") or ""),
                "project_title": str(ws.get("title") or ps_tel.get("project_title") or (scoped_wt or {}).get("project_title") or ""),
                "discipline": str(ws.get("discipline") or (scoped_wt or {}).get("discipline_category") or "general"),
                "completion_percent": float(ws.get("completion_percent") or 0.0),
                "active_milestone_id": str((active_ms or {}).get("milestone_id") or ps_tel.get("active_milestone_id") or ""),
                "active_milestone_title": str((active_ms or {}).get("title") or ""),
                "active_milestone_status": str((active_ms or {}).get("status") or ps_tel.get("active_milestone_status") or ""),
                "linked_chapter": str((active_ms or {}).get("linked_chapter") or ps_tel.get("linked_chapter") or ""),
                "linked_sections": list((active_ms or {}).get("linked_sections") or []),
                "active_deliverable_id": str((active_deliv or {}).get("deliverable_id") or tel_did or ""),
                "active_deliverable_title": str((active_deliv or {}).get("title") or ""),
                "draft_char_count": draft_chars,
                "submission_count": sub_cnt,
                "pinned_blocks_count": blk_cnt,
                "unmet_criteria": unmet_criteria[:5],
                "unmet_criteria_count": unmet_cnt,
                "missing_concepts": missing_concepts[:8],
                "learned_concepts": learned_concepts[:8],
                "misconceptions": misconceptions[:4],
            }

    if isinstance(scoped_wt, dict) and scoped_wt.get("project_enabled") and not scoped_wt.get("project_frozen"):
        if scoped_wt.get("project_title") or ps_tel:
            return {
                "course_id": resolved_cid,
                "project_id": "",
                "project_title": str(scoped_wt.get("project_title") or ""),
                "discipline": str(scoped_wt.get("discipline_category") or "general"),
                "completion_percent": 0.0,
                "active_milestone_id": str(ps_tel.get("active_milestone_id") or ""),
                "active_milestone_title": str(ps_tel.get("active_milestone_id") or ""),
                "active_milestone_status": str(ps_tel.get("active_milestone_status") or ""),
                "linked_chapter": str(ps_tel.get("linked_chapter") or ""),
                "linked_sections": [],
                "active_deliverable_id": str(ps_tel.get("active_deliverable_id") or ""),
                "active_deliverable_title": "",
                "draft_char_count": int(ps_tel.get("draft_char_count") or 0),
                "submission_count": int(ps_tel.get("submission_count") or 0),
                "pinned_blocks_count": int(ps_tel.get("pinned_blocks_count") or 0),
                "unmet_criteria": [],
                "unmet_criteria_count": int(ps_tel.get("unmet_criteria_count") or 0),
                "missing_concepts": [],
                "learned_concepts": [],
                "misconceptions": [],
            }
    return None


def format_project_context_for_prompt(
    project_context: Optional[Dict[str, Any]],
    *,
    max_chars: int = 1200,
) -> str:
    """Format compact [PROJECT STUDIO CONTEXT] prompt block for ProfessorAgent and SupportAgent."""
    if not isinstance(project_context, dict) or not project_context or max_chars <= 0:
        return ""

    lines: List[str] = ["[PROJECT STUDIO CONTEXT]"]
    title = str(project_context.get("project_title") or "").strip()
    disc = str(project_context.get("discipline") or "").strip()
    pct = project_context.get("completion_percent")
    if title:
        meta_parts = []
        if disc:
            meta_parts.append(f"discipline={disc}")
        if isinstance(pct, (int, float)):
            meta_parts.append(f"completion={pct:.0f}%")
        meta_str = f" ({', '.join(meta_parts)})" if meta_parts else ""
        lines.append(f'- Project: "{title}"{meta_str}')

    ms_id = str(project_context.get("active_milestone_id") or "").strip()
    ms_title = str(project_context.get("active_milestone_title") or ms_id).strip()
    ms_status = str(project_context.get("active_milestone_status") or "").strip()
    chap = str(project_context.get("linked_chapter") or "").strip()
    if ms_title or ms_id or chap:
        ms_bits = [b for b in (f"id={ms_id}" if ms_id else "", f"status={ms_status}" if ms_status else "", f'linked_chapter="{chap}"' if chap else "") if b]
        lines.append(f"- Active Milestone: {ms_title or ms_id} ({', '.join(ms_bits)})")

    deliv_id = str(project_context.get("active_deliverable_id") or "").strip()
    deliv_title = str(project_context.get("active_deliverable_title") or deliv_id).strip()
    draft_chars = int(project_context.get("draft_char_count") or 0)
    subs = int(project_context.get("submission_count") or 0)
    blks = int(project_context.get("pinned_blocks_count") or 0)
    if deliv_title or deliv_id or draft_chars or subs or blks:
        d_label = deliv_title or deliv_id or "active"
        lines.append(f"- Deliverable: {d_label} (draft_chars={draft_chars}, submissions={subs}, pinned_blocks={blks})")

    missing = [str(c).strip() for c in (project_context.get("missing_concepts") or []) if str(c).strip()]
    if missing:
        lines.append(f"- Missing/Due Concepts (teach proactively): {', '.join(missing[:6])}")

    miscs = [m for m in (project_context.get("misconceptions") or []) if isinstance(m, dict)]
    if miscs:
        misc_strs = [
            f"{m.get('label') or m.get('concept_id')}: {m.get('detail')}"
            if m.get("detail")
            else str(m.get("label") or m.get("concept_id"))
            for m in miscs[:3]
        ]
        lines.append(f"- Detected :HAS_MISCONCEPTION (address directly): {'; '.join(misc_strs)}")

    unmet = [str(c).strip() for c in (project_context.get("unmet_criteria") or []) if str(c).strip()]
    unmet_cnt = int(project_context.get("unmet_criteria_count") or len(unmet) or 0)
    if unmet:
        lines.append(f"- Unmet Criteria ({unmet_cnt}): {'; '.join(unmet[:4])}")
    elif unmet_cnt > 0:
        lines.append(f"- Unmet Criteria Count: {unmet_cnt}")

    if len(lines) == 1:
        return ""
    rendered = "\n".join(lines)
    if len(rendered) > max_chars:
        rendered = rendered[: max(0, max_chars - 3)] + "..."
    return rendered
