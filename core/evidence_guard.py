"""Deterministic Literal Evidence Contract for learner memory persistence.

Prevents ungrounded LLM guesses from polluting ``HAS_MISCONCEPTION`` edges or
``LearnerCognitiveProfile`` fields unless backed by a verbatim substring quote
from the learner's message/scratchpad or a deterministic distractor/hotspot choice.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, Literal, Sequence
import unicodedata

_UNCERTAINTY_PHRASES: tuple[str, ...] = (
    "không biết",
    "ko biết",
    "k biết",
    "chưa biết",
    "em quên",
    "quên rồi",
    "quên mất",
    "chưa hiểu",
    "không hiểu",
    "không nhớ",
    "chưa nhớ",
    "chịu",
    "bối rối",
    "mù tịt",
    "i don't know",
    "dont know",
    "don't know",
    "forgot",
    "not sure",
    "no idea",
    "unsure",
    "idk",
    "skip",
)

_STYLE_KEYWORDS: tuple[str, ...] = (
    "ví dụ",
    "trực quan",
    "example",
    "visual",
    "chứng minh",
    "đạo hàm",
    "proof",
    "rigor",
    "ngắn gọn",
    "chi tiết",
)


def normalize_evidence_text(value: Any) -> str:
    """Normalize Unicode, dashes, quotes, LaTeX delimiters, and whitespace."""
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = (
        text.replace("−", "-")
        .replace("–", "-")
        .replace("—", "-")
        .replace("“", '"')
        .replace("”", '"')
        .replace("’", "'")
        .replace("‘", "'")
    )
    return re.sub(r"\s+", " ", text).casefold().strip()


def _strip_math_wrappers(text: str) -> str:
    cleaned = text.replace("$", "").replace("\\left", "").replace("\\right", "")
    return re.sub(r"\s+", "", cleaned)


def verify_literal_evidence(
    quote: Any,
    candidate_sources: Sequence[Any],
    *,
    min_len: int = 3,
) -> bool:
    """Return True only if ``quote`` appears verbatim in one of ``candidate_sources``."""
    q = normalize_evidence_text(quote)
    if not q:
        return False

    sources = [normalize_evidence_text(s) for s in candidate_sources if str(s or "").strip()]
    if not sources:
        return False

    if len(q) < min_len:
        pattern = r"(?<![a-z0-9])" + re.escape(q) + r"(?![a-z0-9])"
        for src in sources:
            if q == src or re.search(pattern, src) is not None:
                return True
        return False

    q_compact = _strip_math_wrappers(q)
    for src in sources:
        if q in src:
            return True
        if len(q_compact) >= max(2, min_len) and q_compact in _strip_math_wrappers(src):
            return True
    return False


def is_uncertainty_reply(text: Any) -> bool:
    """Detect pure uncertainty / forgetting replies without a substantive misconception claim."""
    q = normalize_evidence_text(text).strip(" .!?…")
    if not q:
        return True
    if "=" in q:
        return False
    if len(q) <= 2 and q in {"?", "...", "??", "k", "x"}:
        return True
    if not any(phrase in q for phrase in _UNCERTAINTY_PHRASES):
        return False

    fillers = {
        "dạ", "vâng", "em", "mình", "tôi", "con", "thầy", "cô", "ơi", "ạ",
        "nhé", "rồi", "mất", "hết", "lắm", "quá", "nữa", "thật", "sự", "cũng",
        "không", "ko", "k", "chưa", "biết", "quên", "nhớ", "hiểu", "rõ", "bối",
        "rối", "chịu", "mù", "tịt", "đâu", "gì", "cả",
        "i", "don't", "dont", "do", "not", "know", "forgot", "forget", "sure",
        "no", "idea", "unsure", "idk", "skip", "sorry", "confused", "really",
    }
    remaining = [tok for tok in re.findall(r"[^\s,.;:!?]+", q) if tok not in fillers]
    return len(remaining) <= 1


def evaluate_misconception_evidence(
    *,
    misconception: str,
    evidence_quote: str,
    source_kind: Literal["chat", "scratchpad", "quiz", "blank", "hotspot", "project"],
    candidate_sources: Sequence[str],
) -> Dict[str, Any]:
    """Classify a candidate misconception as ``verified_evidence`` or ``tentative``."""
    clean_detail = str(misconception or "").strip()
    clean_quote = str(evidence_quote or "").strip()

    if source_kind in {"chat", "blank"} and len(candidate_sources) == 1 and is_uncertainty_reply(candidate_sources[0]):
        return {
            "verified": False,
            "basis": "tentative",
            "is_uncertainty": True,
            "misconception": clean_detail,
            "evidence_quote": "",
            "source": source_kind,
        }

    min_len = 1 if source_kind in {"quiz", "blank", "scratchpad", "hotspot"} else 3
    matched = bool(clean_detail) and verify_literal_evidence(clean_quote, candidate_sources, min_len=min_len)
    return {
        "verified": matched,
        "basis": "verified_evidence" if matched else "tentative",
        "is_uncertainty": False,
        "misconception": clean_detail,
        "evidence_quote": clean_quote if matched else "",
        "source": source_kind,
    }


def persist_verified_misconception(
    graph_db: Any,
    concept_id: str,
    detail: str,
    *,
    user_id: str,
    evidence_quote: str,
    source: str,
) -> bool:
    """Persist verified misconception while staying compatible with minimal graph doubles."""
    clean_cid = str(concept_id or "").strip()
    if not clean_cid or graph_db is None or not hasattr(graph_db, "mark_concept_misconception"):
        return False
    try:
        graph_db.mark_concept_misconception(
            clean_cid,
            detail,
            user_id=user_id,
            evidence_quote=evidence_quote,
            source=source,
        )
        return True
    except TypeError:
        graph_db.mark_concept_misconception(clean_cid, detail, user_id=user_id)
        return True
    except Exception:
        return False


def sanitize_profile_update(
    *,
    parsed: Dict[str, Any],
    prev_profile: Dict[str, Any],
    learner_queries: Sequence[str],
    active_misconceptions: Sequence[str],
) -> Dict[str, Any]:
    """Filter Sleep-Time LearnerCognitiveProfile updates so styles & flaws stay evidence-bound."""
    prev_style = str(prev_profile.get("learning_style") or "balanced").strip() or "balanced"
    proposed_style = str(parsed.get("learning_style") or prev_style).strip() or prev_style
    style_quote = str(parsed.get("style_evidence_quote") or "").strip()

    if proposed_style != prev_style:
        has_style_quote = verify_literal_evidence(style_quote, learner_queries, min_len=3)
        joined_queries = normalize_evidence_text(" ".join(str(q or "") for q in learner_queries))
        has_kw_signal = any(kw in joined_queries for kw in _STYLE_KEYWORDS)
        resolved_style = proposed_style if (has_style_quote or has_kw_signal) else prev_style
    else:
        resolved_style = prev_style

    norm_active = [normalize_evidence_text(m) for m in active_misconceptions if str(m or "").strip()]
    verified_recurring: list[str] = []
    seen_rec: set[str] = set()
    for item in parsed.get("recurring_misconceptions") or []:
        if isinstance(item, dict):
            text = str(item.get("detail") or item.get("text") or item.get("concept") or "").strip()
            quote = str(item.get("evidence_quote") or "").strip()
        else:
            text = str(item or "").strip()
            quote = ""
        if not text:
            continue
        norm_text = normalize_evidence_text(text)
        matches_active = any(
            norm_text in act or act in norm_text or act.split(":", 1)[0].strip() in norm_text
            for act in norm_active
            if act
        )
        matches_quote = bool(quote) and verify_literal_evidence(quote, learner_queries, min_len=3)
        if (matches_active or matches_quote) and norm_text not in seen_rec:
            seen_rec.add(norm_text)
            verified_recurring.append(text)

    if not verified_recurring and active_misconceptions:
        verified_recurring = [str(m).strip() for m in active_misconceptions[:5] if str(m).strip()]

    return {
        "learning_style": resolved_style,
        "recurring_misconceptions": verified_recurring[:5],
        "strengths": [str(s).strip() for s in (parsed.get("strengths") or prev_profile.get("strengths") or []) if str(s).strip()],
        "summary": str(parsed.get("summary") or "").strip(),
    }


__all__ = [
    "normalize_evidence_text",
    "verify_literal_evidence",
    "is_uncertainty_reply",
    "evaluate_misconception_evidence",
    "persist_verified_misconception",
    "sanitize_profile_update",
]
