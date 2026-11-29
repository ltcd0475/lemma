"""Source-bound visual exercise resolution, on-demand page cropping, and cue protection."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Optional, Sequence

from core.evidence_guard import normalize_evidence_text, verify_literal_evidence


def detect_answer_cue_status(
    *,
    expected_answer: str,
    caption_text: str,
    reference_quote: str = "",
) -> str:
    """Return ``'visible'`` if the expected answer leaks inside the figure title/caption."""
    ans = normalize_evidence_text(expected_answer)
    if len(ans) < 2:
        return "none"
    if caption_text and verify_literal_evidence(ans, [caption_text], min_len=2):
        return "visible"
    return "none"


def trim_box_caption_strip(
    box_2d: Sequence[int | float],
    *,
    trim_ratio: float = 0.14,
) -> List[int]:
    """Trim the bottom caption strip from a ``[ymin, xmin, ymax, xmax]`` region."""
    y1, x1, y2, x2 = (int(round(float(v))) for v in box_2d)
    if y1 > y2:
        y1, y2 = y2, y1
    if x1 > x2:
        x1, x2 = x2, x1
    span = max(1, y2 - y1)
    new_y2 = max(y1 + min(60, span), min(y2, int(round(y2 - span * trim_ratio))))
    return [max(0, y1), max(0, x1), min(1000, new_y2), min(1000, x2)]


def _extract_fallback_reference_quote(
    *,
    section_markdown: str,
    figure: Optional[Dict[str, Any]],
) -> str:
    if isinstance(figure, dict):
        cap = str(figure.get("caption") or "").strip()
        if len(cap) >= 6:
            return cap[:220]
        title = str(figure.get("title") or "").strip()
        if len(title) >= 6:
            return title[:220]
    for raw_line in str(section_markdown or "").splitlines():
        clean = re.sub(r"^[#>\-*\s]+", "", raw_line).strip()
        if len(clean) >= 16 and not clean.startswith("[Pedagogical Context:"):
            return clean[:220]
    return ""


def resolve_visual_exercise_source(
    *,
    asset_store: Any,
    file_name: str,
    visual_spec: Dict[str, Any],
    section_figures: Sequence[Dict[str, Any]] = (),
    page_images: Sequence[Dict[str, Any]] = (),
    section_markdown: str = "",
    expected_answer: str = "",
    crop_prefix: str = "vis_ex",
    mask_caption_leaks: bool = True,
) -> Optional[Dict[str, Any]]:
    """Resolve an exercise visual source into a cropped URL + grounded reference quote.

    Supports both:
    - Existing extracted ``section_figures`` referenced by ``figure_id``.
    - On-demand ``box_2d`` cropping from rendered ``page_N.png`` in ``asset_store``.
    """
    if not isinstance(visual_spec, dict):
        return None

    fig_id = str(visual_spec.get("figure_id") or "").strip()
    page_num_raw = visual_spec.get("page_number")
    page_num = int(page_num_raw) if isinstance(page_num_raw, (int, float)) or (isinstance(page_num_raw, str) and page_num_raw.isdigit()) else None
    raw_box = visual_spec.get("box_2d")
    box_2d = (
        [int(round(float(v))) for v in raw_box]
        if isinstance(raw_box, (list, tuple)) and len(raw_box) == 4
        else None
    )

    matched_fig: Optional[Dict[str, Any]] = None
    if fig_id:
        matched_fig = next(
            (f for f in section_figures if isinstance(f, dict) and str(f.get("figure_id") or "").strip() == fig_id),
            None,
        )
    if matched_fig is None and page_num is not None and box_2d is None:
        matched_fig = next(
            (f for f in section_figures if isinstance(f, dict) and f.get("page_number") == page_num),
            None,
        )

    effective_page = page_num or (matched_fig.get("page_number") if isinstance(matched_fig, dict) else None)
    matched_box = (
        list(matched_fig["box_2d"])
        if isinstance(matched_fig, dict) and isinstance(matched_fig.get("box_2d"), (list, tuple)) and len(matched_fig["box_2d"]) == 4
        else None
    )
    effective_box = matched_box or box_2d

    caption_text = " ".join(
        part
        for part in (
            str(matched_fig.get("title") or "") if isinstance(matched_fig, dict) else "",
            str(matched_fig.get("caption") or "") if isinstance(matched_fig, dict) else "",
            str(visual_spec.get("title") or ""),
            str(visual_spec.get("caption") or ""),
        )
        if part.strip()
    )

    candidate_sources = [str(section_markdown or "")]
    for f in section_figures:
        if isinstance(f, dict):
            candidate_sources.append(f"{f.get('title', '')} {f.get('caption', '')}")
    raw_ref = str(visual_spec.get("reference_quote") or "").strip()
    if raw_ref and verify_literal_evidence(raw_ref, candidate_sources, min_len=4):
        grounded_ref = raw_ref
    else:
        grounded_ref = _extract_fallback_reference_quote(
            section_markdown=section_markdown,
            figure=matched_fig,
        )

    cue_status = detect_answer_cue_status(
        expected_answer=expected_answer,
        caption_text=caption_text,
        reference_quote=grounded_ref,
    )

    page_entry = (
        next(
            (
                p for p in page_images
                if isinstance(p, dict) and int(p.get("page_number") or 0) == int(effective_page or 0)
            ),
            None,
        )
        if effective_page is not None
        else None
    )
    page_img_ref = str((page_entry or {}).get("local_path") or (page_entry or {}).get("image_url") or "")

    image_url = str((matched_fig or {}).get("image_url") or "").strip()
    local_path = str((matched_fig or {}).get("local_path") or "").strip()
    if isinstance(matched_fig, dict) and matched_fig.get("figure_id"):
        fig_id = str(matched_fig["figure_id"]).strip()
    final_box = list(effective_box) if effective_box is not None else None

    if cue_status == "visible" and mask_caption_leaks and effective_box is not None and effective_page is not None and asset_store is not None and hasattr(asset_store, "crop_from_page_image"):
        trimmed_box = trim_box_caption_strip(effective_box)
        crop_key = hashlib.md5(f"{crop_prefix}_{effective_page}_{trimmed_box}".encode("utf-8")).hexdigest()[:8]
        crop_id = f"{crop_prefix}_p{effective_page}_{crop_key}"
        cropped = asset_store.crop_from_page_image(
            file_name=file_name,
            page_number=int(effective_page),
            box_2d=trimmed_box,
            crop_id=crop_id,
            page_image_url_or_path=page_img_ref,
        )
        if cropped:
            image_url, local_path = cropped
            final_box = trimmed_box
            cue_status = "masked"
            fig_id = crop_id

    if not image_url and box_2d is not None and effective_page is not None and asset_store is not None and hasattr(asset_store, "crop_from_page_image"):
        crop_key = hashlib.md5(f"{crop_prefix}_{effective_page}_{box_2d}".encode("utf-8")).hexdigest()[:8]
        raw_fig_id = str(fig_id or "").strip()
        is_bare_page_id = raw_fig_id.startswith("page_") and raw_fig_id[5:].isdigit()
        safe_fig_id = (
            raw_fig_id
            if (raw_fig_id and not is_bare_page_id and raw_fig_id.startswith(f"{crop_prefix}_"))
            else f"{crop_prefix}_p{effective_page}_{crop_key}"
        )
        crop_id = safe_fig_id
        cropped = asset_store.crop_from_page_image(
            file_name=file_name,
            page_number=int(effective_page),
            box_2d=box_2d,
            crop_id=crop_id,
            page_image_url_or_path=page_img_ref,
        )
        if cropped:
            image_url, local_path = cropped
            fig_id = crop_id

    if not image_url and page_img_ref and str((page_entry or {}).get("image_url") or "").strip():
        image_url = str((page_entry or {}).get("image_url") or "").strip()
        local_path = str((page_entry or {}).get("local_path") or "").strip()

    if not image_url:
        return None

    if cue_status == "visible" and mask_caption_leaks:
        raw_cap = str((matched_fig or {}).get("caption") or visual_spec.get("caption") or "").strip()
        if raw_cap and verify_literal_evidence(normalize_evidence_text(expected_answer), [raw_cap], min_len=2):
            return None
        cue_status = "masked"

    safe_title = str((matched_fig or {}).get("title") or visual_spec.get("title") or "").strip()
    if cue_status == "masked" or not safe_title:
        safe_title = f"Hình minh họa (Trang {effective_page})" if effective_page else "Hình minh họa từ tài liệu"

    return {
        "figure_id": fig_id or f"{crop_prefix}_fig",
        "title": safe_title,
        "caption": "" if cue_status == "masked" else str((matched_fig or {}).get("caption") or visual_spec.get("caption") or ""),
        "image_url": image_url,
        "local_path": local_path,
        "page_number": effective_page,
        "box_2d": final_box,
        "reference_quote": grounded_ref,
        "answer_cues": cue_status,
        "task": str(visual_spec.get("task") or "identification"),
    }


__all__ = [
    "detect_answer_cue_status",
    "trim_box_caption_strip",
    "resolve_visual_exercise_source",
]
