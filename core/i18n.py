"""Core bilingual (VI / EN) normalization, cross-language detection, and prompt directives."""

from __future__ import annotations

import re
from typing import Any, Literal, Optional

AppLang = Literal["vi", "en"]

_VI_DIACRITIC_RE = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩ"
    r"òóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]",
    re.IGNORECASE,
)

_EXPLICIT_EN_RE = re.compile(
    r"\b(?:in\s+english|explain\s+in\s+english|answer\s+in\s+english|english\s+please)\b",
    re.IGNORECASE,
)
_EXPLICIT_VI_RE = re.compile(
    r"(?:bằng\s+tiếng\s+việt|trả\s+lời\s+tiếng\s+việt|giải\s+thích\s+bằng\s+tiếng\s+việt|tiếng\s+việt\s+nhé)",
    re.IGNORECASE,
)

_EN_QUESTION_MARKER_RE = re.compile(
    r"\b(?:what|why|how|when|where|which|explain|derive|prove|calculate|compute|"
    r"compare|summarize|define|can\s+you|could\s+you|show\s+me|difference\s+between|"
    r"tell\s+me|walk\s+me\s+through)\b",
    re.IGNORECASE,
)
_ALPHA_WORD_RE = re.compile(r"[a-zA-Z]{2,}")


def normalize_lang(lang: Any, default: AppLang = "vi") -> AppLang:
    """Normalize arbitrary language tag ('en-US', 'EN', 'vi', None) to 'vi' | 'en'."""
    raw = str(lang or "").strip().lower()
    if not raw:
        return default
    if raw.startswith("en"):
        return "en"
    if raw.startswith("vi"):
        return "vi"
    return default


def has_vietnamese_diacritics(text: str) -> bool:
    """Return True when text contains Vietnamese tonal/accented characters."""
    return bool(_VI_DIACRITIC_RE.search(str(text or "")))


def resolve_qa_response_lang(query: str, ui_lang: AppLang = "vi") -> AppLang:
    """Resolve Q&A response language for a single turn without flipping the UI switcher.

    - Explicit request ('in english' / 'bằng tiếng việt') wins.
    - When UI is 'en' and the learner asks in Vietnamese (has diacritics), reply in 'vi' for this turn.
    - When UI is 'vi' and the learner writes a multi-word English question (>= 4 alphabetic words +
      clear English question/imperative marker, no Vietnamese diacritics), reply in 'en' for this turn.
      Short greetings like 'hello', 'hi', 'hey', 'ok' or pure math expressions keep 'vi'.
    """
    base = normalize_lang(ui_lang)
    q = str(query or "").strip()
    if not q:
        return base

    if _EXPLICIT_EN_RE.search(q):
        return "en"
    if _EXPLICIT_VI_RE.search(q):
        return "vi"

    has_vi = has_vietnamese_diacritics(q)
    if base == "en" and has_vi:
        return "vi"

    if base == "vi" and not has_vi:
        alpha_words = _ALPHA_WORD_RE.findall(q)
        if len(alpha_words) >= 4 and _EN_QUESTION_MARKER_RE.search(q):
            return "en"

    return base


def tr(lang: Any, vi: str, en: str) -> str:
    """Select localized runtime string between Vietnamese and English."""
    return en if normalize_lang(lang) == "en" else vi


def tutor_language_rule(
    lang: Any,
    *,
    allow_query_override: bool = False,
    effective_lang: Optional[str] = None,
) -> str:
    """Return crisp prompt instructions governing language across tutor dialogue & board JSON fields."""
    ui_l = normalize_lang(lang)
    eff_l = normalize_lang(effective_lang, default=ui_l) if effective_lang else ui_l

    if eff_l == "en":
        override_note = (
            " (switching to English just for this reply to match the student's question while keeping UI context intact)"
            if allow_query_override and ui_l != "en"
            else ""
        )
        return (
            f"[LANGUAGE DIRECTIVE: ACADEMIC ENGLISH{override_note}]\n"
            "- Write ALL spoken explanations, step hints, checkpoint questions, and all human-readable JSON values inside "
            "[[BOARD:...]] / [[CHECKPOINT:...]] (`title`, `note`, `narration`, `reason`, `label`, `hint`, `question`, `text`, `markdown`) "
            "in clear, natural Academic English.\n"
            "- Keep JSON structure keys (`op`, `id`, `latex`, `narration`, `expected`, `choices`, etc.) and tool/protocol markers verbatim.\n"
            "- Even if the source textbook passage uses Vietnamese, explain and symbolize all steps fluently in English.\n"
        )

    override_note = (
        " (tạm chuyển sang Tiếng Việt cho riêng lượt giải đáp này theo câu hỏi của học viên)"
        if allow_query_override and ui_l != "vi"
        else ""
    )
    return (
        f"[LANGUAGE DIRECTIVE: NATURAL ACADEMIC VIETNAMESE{override_note}]\n"
        "- Viết TẤT CẢ lời giảng, câu hỏi kiểm chứng và các trường mô tả trong "
        "[[BOARD:...]] / [[CHECKPOINT:...]] (`title`, `note`, `narration`, `reason`, `label`, `hint`, `question`, `text`, `markdown`) "
        "bằng Tiếng Việt tự nhiên, mạch lạc, giữ thuật ngữ tiếng Anh chuẩn trong ngoặc đơn ở lần đầu xuất hiện khi hữu ích.\n"
        "- Giữ nguyên tên key JSON của giao thức (`op`, `id`, `latex`, `narration`, `expected`, `choices`, ...).\n"
    )
