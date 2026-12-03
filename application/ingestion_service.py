from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import re
import threading
from collections.abc import Callable, Iterable
from typing import Any, Optional

from application.contracts import IngestDocumentRequest
from application.events import ApplicationEvent, EventKind
from database.asset_store import AssetStore
from database.entity_resolver import AnchorEntityResolver
from orchestrator.key_pool import get_global_key_pool
from orchestrator.rate_limiter import get_global_rate_limiter
from runtime.protocols import slice_section_into_beats

_ORIG_GET_GLOBAL_LIMITER = get_global_rate_limiter


class IngestionService:
    def __init__(
        self,
        vector_store: Any,
        graph_store: Any,
        llm_service: Any,
        document_processor: Any,
        entity_resolver: Optional[Any] = None,
        asset_store: Optional[Any] = None,
        progress_callback: Optional[Callable[[dict[str, Any]], None]] = None,
        on_job_update: Optional[Callable[[dict[str, Any]], None]] = None,
    ):
        self.vector_store = vector_store
        self.graph_store = graph_store
        self.llm_service = llm_service
        self.document_processor = document_processor
        self.asset_store = asset_store
        self.entity_resolver = entity_resolver or AnchorEntityResolver(
            vector_store=vector_store,
            graph_store=graph_store,
            llm_service=llm_service,
        )
        self.progress_callback = progress_callback
        self.on_job_update = on_job_update
        self._jobs_lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._samples_lock = threading.Lock()
        self._extracted_text_samples: dict[str, tuple[str, int, int]] = {}

    @staticmethod
    def _strip_context_prefix(text: str) -> str:
        clean = str(text or "").strip()
        if clean.startswith("[Pedagogical Context:"):
            parts = clean.split("]\n\n", 1)
            if len(parts) == 2:
                return parts[1].strip()
        return clean

    @staticmethod
    def _merge_non_overlapping_text(existing_text: str, new_chunk: str) -> str:
        """Append ``new_chunk`` while stripping 150-word sub-chunk sliding overlap."""
        cur = str(existing_text or "").strip()
        nxt = str(new_chunk or "").strip()
        if not nxt or nxt in cur:
            return cur
        if not cur:
            return nxt

        cur_matches = list(re.finditer(r"\S+", cur))
        nxt_matches = list(re.finditer(r"\S+", nxt))
        max_k = min(220, len(cur_matches), len(nxt_matches))
        cur_words = [m.group(0) for m in cur_matches]
        nxt_words = [m.group(0) for m in nxt_matches]
        for k in range(max_k, 7, -1):
            if cur_words[-k:] == nxt_words[:k]:
                if k >= len(nxt_matches):
                    return cur
                tail = nxt[nxt_matches[k].start() :].strip()
                return f"{cur}\n\n{tail}".strip() if tail else cur
        return f"{cur}\n\n{nxt}".strip()

    @staticmethod
    def _dedupe_page_images(raw_images: list[Any]) -> list[dict[str, Any]]:
        seen_pages: set[int] = set()
        result: list[dict[str, Any]] = []
        for item in raw_images:
            if not isinstance(item, dict):
                continue
            p_num = item.get("page_number")
            if isinstance(p_num, int):
                if p_num in seen_pages:
                    continue
                seen_pages.add(p_num)
            result.append(item)
        result.sort(key=lambda x: int(x.get("page_number") or 0))
        return result

    @classmethod
    def _consolidate_sections(cls, sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Merge sub-chunks and 3-tier subsections sharing (Chapter, Section) cleanly."""
        grouped: dict[tuple[str, str], dict[str, Any]] = {}
        order: list[tuple[str, str]] = []

        for idx, section in enumerate(sections):
            meta = dict(section.get("metadata") or {})
            chap = str(meta.get("Chapter", "Unknown"))
            raw_sec = str(meta.get("Section", "Unknown"))
            parent_sec = str(meta.get("parent_section") or "").strip()
            sub_title = str(meta.get("subsection_title") or "").strip()
            canonical_sec = parent_sec or raw_sec
            key = (chap, canonical_sec)
            raw_content = str(section.get("page_content", "") or "").strip()
            clean_body = cls._strip_context_prefix(raw_content)

            sec_start = meta.get("section_start_page") or meta.get("start_page")
            sec_end = meta.get("section_end_page") or meta.get("end_page")
            chunk_start = meta.get("start_page")
            chunk_end = meta.get("end_page")

            if key not in grouped:
                order.append(key)
                subs_list: list[dict[str, Any]] = list(meta.get("subsections") or [])
                subs_map: dict[str, dict[str, Any]] = {
                    str(s.get("title") or f"sub_{i}"): s for i, s in enumerate(subs_list) if isinstance(s, dict)
                }
                if parent_sec and sub_title:
                    sub_entry = {
                        "sub_id": "sub_1",
                        "title": sub_title,
                        "start_page": int(chunk_start) if chunk_start is not None else 1,
                        "end_page": int(chunk_end or chunk_start or 1),
                        "raw_text": clean_body,
                        "markdown": "",
                    }
                    subs_list = [sub_entry]
                    subs_map[sub_title] = sub_entry
                    initial_text = f"[Pedagogical Context: {chap} > {canonical_sec}]\n\n### {sub_title}\n\n{clean_body}".strip()
                else:
                    initial_text = raw_content

                grouped[key] = {
                    "page_content": initial_text,
                    "metadata": {
                        **meta,
                        "Chapter": chap,
                        "Section": canonical_sec,
                        "seq_id": meta.get("seq_id", idx),
                        "start_page": sec_start,
                        "end_page": sec_end,
                        "figures": list(meta.get("figures") or []),
                        "page_images": cls._dedupe_page_images(list(meta.get("page_images") or [])),
                        "subsections": subs_list,
                        "_subs_map": subs_map,
                        "_from_parent_section": bool(parent_sec),
                    },
                }
                continue

            entry = grouped[key]
            existing_meta = entry["metadata"]
            existing_text = entry["page_content"]

            if parent_sec and sub_title:
                existing_meta["_from_parent_section"] = True
                subs_map = existing_meta["_subs_map"]
                if sub_title not in subs_map:
                    new_sub = {
                        "sub_id": f"sub_{len(existing_meta['subsections']) + 1}",
                        "title": sub_title,
                        "start_page": int(chunk_start) if chunk_start is not None else 1,
                        "end_page": int(chunk_end or chunk_start or 1),
                        "raw_text": clean_body,
                        "markdown": "",
                    }
                    subs_map[sub_title] = new_sub
                    existing_meta["subsections"].append(new_sub)
                    if clean_body:
                        entry["page_content"] = f"{existing_text}\n\n### {sub_title}\n\n{clean_body}".strip()
                else:
                    cur_sub = subs_map[sub_title]
                    if clean_body and clean_body not in cur_sub["raw_text"]:
                        cur_sub["raw_text"] = cls._merge_non_overlapping_text(cur_sub["raw_text"], clean_body)
                        entry["page_content"] = cls._merge_non_overlapping_text(existing_text, clean_body)
                    if chunk_start is not None:
                        cur_sub["start_page"] = min(int(cur_sub["start_page"]), int(chunk_start))
                    if chunk_end is not None:
                        cur_sub["end_page"] = max(int(cur_sub["end_page"]), int(chunk_end))
            elif clean_body and clean_body not in existing_text:
                entry["page_content"] = cls._merge_non_overlapping_text(existing_text, clean_body)

            for fig in meta.get("figures") or []:
                if fig not in existing_meta["figures"]:
                    existing_meta["figures"].append(fig)

            merged_pages = existing_meta["page_images"] + list(meta.get("page_images") or [])
            existing_meta["page_images"] = cls._dedupe_page_images(merged_pages)

            cand_start = sec_start if sec_start is not None else chunk_start
            cand_end = sec_end if sec_end is not None else chunk_end
            if cand_start is not None:
                cur_s = existing_meta.get("start_page")
                existing_meta["start_page"] = min(int(cur_s), int(cand_start)) if cur_s is not None else cand_start
            if cand_end is not None:
                cur_e = existing_meta.get("end_page")
                existing_meta["end_page"] = max(int(cur_e), int(cand_end)) if cur_e is not None else cand_end

        consolidated: list[dict[str, Any]] = []
        for key in order:
            entry = grouped[key]
            entry["metadata"].pop("_subs_map", None)
            consolidated.append(entry)
        return consolidated

    @staticmethod
    def _build_canonical_toc(
        consolidated_sections: list[dict[str, Any]],
        fallback_toc: dict[str, list[str]],
    ) -> dict[str, list[str]]:
        """Build 2-level {Chapter: [Canonical Section]} TOC when 3-tier consolidation ran."""
        if not any((s.get("metadata") or {}).get("_from_parent_section") for s in consolidated_sections):
            return fallback_toc

        canonical: dict[str, list[str]] = {}
        for sec in consolidated_sections:
            meta = sec.get("metadata") or {}
            chap = str(meta.get("Chapter") or "Document")
            sec_title = str(meta.get("Section") or "Unknown")
            bucket = canonical.setdefault(chap, [])
            if sec_title not in bucket:
                bucket.append(sec_title)
        return canonical

    @classmethod
    def _build_section_windows(
        cls,
        section: dict[str, Any],
        max_window_pages: int = 4,
    ) -> list[dict[str, Any]]:
        """Partition long Sections into <= max_window_pages windows aligned to SubSection boundaries."""
        meta = section.get("metadata") or {}
        start_p = int(meta.get("start_page") or 1)
        end_p = max(start_p, int(meta.get("end_page") or start_p))
        subs = [s for s in (meta.get("subsections") or []) if isinstance(s, dict)]
        full_text = str(section.get("page_content") or "")

        if (end_p - start_p + 1) <= max_window_pages:
            return [{
                "start_page": start_p,
                "end_page": end_p,
                "text": full_text,
                "subsection_titles": [str(s.get("title") or "") for s in subs if s.get("title")],
            }]

        def slice_oversized_range(
            r_start: int,
            r_end: int,
            text_blob: str,
            first_titles: list[str],
        ) -> list[dict[str, Any]]:
            span = max(1, r_end - r_start + 1)
            n_chunks = (span + max_window_pages - 1) // max_window_pages
            clean_blob = cls._strip_context_prefix(text_blob)
            chunk_chars = max(400, (len(clean_blob) + n_chunks - 1) // max(1, n_chunks))
            slices: list[dict[str, Any]] = []
            cur = r_start
            c_idx = 0
            while cur <= r_end:
                w_end = min(r_end, cur + max_window_pages - 1)
                lo = c_idx * chunk_chars
                hi = (c_idx + 1) * chunk_chars if cur + max_window_pages <= r_end else len(clean_blob)
                slices.append({
                    "start_page": cur,
                    "end_page": w_end,
                    "text": clean_blob[lo:hi].strip() or clean_blob[:12000],
                    "subsection_titles": first_titles if c_idx == 0 else [],
                })
                cur = w_end + 1
                c_idx += 1
            return slices

        if len(subs) <= 1:
            titles = [str(s.get("title") or "") for s in subs if s.get("title")]
            return slice_oversized_range(start_p, end_p, full_text, titles)

        windows: list[dict[str, Any]] = []
        cur_subs: list[dict[str, Any]] = []
        cur_start: Optional[int] = None
        cur_end: Optional[int] = None

        def flush_current() -> None:
            nonlocal cur_subs, cur_start, cur_end
            if not cur_subs or cur_start is None or cur_end is None:
                return
            combined_text = "\n\n".join(
                f"### {s.get('title', 'Subsection')}\n\n{s.get('raw_text', '')}".strip()
                for s in cur_subs
            )
            windows.append({
                "start_page": cur_start,
                "end_page": cur_end,
                "text": combined_text,
                "subsection_titles": [str(s.get("title") or "") for s in cur_subs if s.get("title")],
            })
            cur_subs = []
            cur_start = None
            cur_end = None

        for sub in subs:
            s_start = int(sub.get("start_page") or start_p)
            s_end = max(s_start, int(sub.get("end_page") or s_start))
            s_span = s_end - s_start + 1

            if s_span > max_window_pages:
                flush_current()
                s_title = str(sub.get("title") or "").strip()
                s_body = f"### {s_title}\n\n{sub.get('raw_text', '')}".strip() if s_title else str(sub.get("raw_text", ""))
                windows.extend(
                    slice_oversized_range(s_start, s_end, s_body, [s_title] if s_title else [])
                )
                continue

            if not cur_subs:
                cur_subs = [sub]
                cur_start = s_start
                cur_end = s_end
            else:
                new_start = min(cur_start or s_start, s_start)
                new_end = max(cur_end or s_end, s_end)
                if (new_end - new_start + 1) <= max_window_pages:
                    cur_subs.append(sub)
                    cur_start = new_start
                    cur_end = new_end
                else:
                    flush_current()
                    cur_subs = [sub]
                    cur_start = s_start
                    cur_end = s_end

        flush_current()
        return windows or [{
            "start_page": start_p,
            "end_page": end_p,
            "text": full_text,
            "subsection_titles": [str(s.get("title") or "") for s in subs if s.get("title")],
        }]

    @staticmethod
    def _resolve_abs_page(raw_offset: Any, start_page: int, end_page: Optional[int] = None) -> int:
        offset = int(raw_offset or 1)
        s = max(1, int(start_page or 1))
        e = max(s, int(end_page)) if end_page else None
        if e is not None and offset > (e - s + 1) and s <= offset <= e:
            abs_page = offset
        else:
            abs_page = max(1, s + offset - 1)
        if e is not None:
            abs_page = min(e, max(s, abs_page))
        return abs_page

    @classmethod
    def _stitch_window_extractions(
        cls,
        window_outputs: list[dict[str, Any]],
        section_start_page: int,
    ) -> dict[str, Any]:
        """Merge window-level multimodal outputs into a single coherent Section extraction."""
        rich_parts: list[str] = []
        figures: list[dict[str, Any]] = []
        seen_figs: set[tuple[int, tuple[Any, ...]]] = set()
        main_entities: list[str] = []
        seen_entities: set[str] = set()
        roadmap: list[dict[str, Any]] = []
        seen_steps: set[tuple[str, str]] = set()
        kg_nodes: list[dict[str, Any]] = []
        seen_nodes: set[str] = set()
        kg_edges: list[dict[str, Any]] = []
        seen_edges: set[tuple[str, str, str]] = set()
        qa_pairs: list[dict[str, Any]] = []
        seen_questions: set[str] = set()

        for win in window_outputs:
            win_start = int(win.get("win_start") or section_start_page)
            win_end = int(win.get("win_end") or 0) or None
            data = win.get("data") or {}
            md = str(data.get("rich_markdown") or "").strip()
            if md:
                rich_parts.append(md)

            for raw_fig in data.get("figures") or []:
                if not isinstance(raw_fig, dict):
                    continue
                abs_page = cls._resolve_abs_page(raw_fig.get("page_offset", 1), win_start, win_end)
                global_offset = max(1, abs_page - section_start_page + 1)
                norm_box = AssetStore.normalize_box_2d(raw_fig.get("box_2d"))
                box_key: tuple[Any, ...] = (
                    norm_box
                    if norm_box is not None
                    else (json.dumps(raw_fig.get("box_2d"), sort_keys=True, default=str),)
                )
                fig_key = (abs_page, box_key)
                if fig_key in seen_figs:
                    continue
                seen_figs.add(fig_key)
                fig_copy = {**raw_fig, "page_offset": global_offset}
                if norm_box is not None:
                    fig_copy["box_2d"] = list(norm_box)
                figures.append(fig_copy)

            for ent in data.get("main_entities") or []:
                clean_ent = str(ent or "").strip()
                if clean_ent and clean_ent.lower() not in seen_entities:
                    seen_entities.add(clean_ent.lower())
                    main_entities.append(clean_ent)

            for step in data.get("teaching_roadmap") or []:
                if not isinstance(step, dict):
                    continue
                s_title = str(step.get("step_title") or "").strip()
                s_focus = str(step.get("content_focus") or "").strip()
                step_key = (s_title.lower(), s_focus[:80].lower())
                if step_key in seen_steps:
                    continue
                seen_steps.add(step_key)
                step_copy = dict(step)
                step_copy["seq_id"] = len(roadmap)
                if not step_copy.get("step_id"):
                    step_copy["step_id"] = f"step_{len(roadmap) + 1}"
                roadmap.append(step_copy)

            kg = data.get("knowledge_graph") or {}
            for node in kg.get("nodes") or []:
                if not isinstance(node, dict):
                    continue
                n_name = str(node.get("canonical_name") or node.get("name") or "").strip()
                if n_name and n_name.lower() not in seen_nodes:
                    seen_nodes.add(n_name.lower())
                    kg_nodes.append(node)
            for edge in kg.get("edges") or []:
                if not isinstance(edge, dict):
                    continue
                src = str(edge.get("source") or "").strip()
                tgt = str(edge.get("target") or "").strip()
                rel = str(edge.get("relation") or "RELATES_TO").strip()
                ek = (src.lower(), rel.upper(), tgt.lower())
                if src and tgt and ek not in seen_edges:
                    seen_edges.add(ek)
                    kg_edges.append(edge)

            for qa in data.get("qa_pairs") or []:
                if not isinstance(qa, dict):
                    continue
                q_txt = str(qa.get("question") or "").strip()
                if q_txt and q_txt.lower() not in seen_questions:
                    seen_questions.add(q_txt.lower())
                    qa_pairs.append(qa)

        return {
            "rich_markdown": "\n\n".join(rich_parts).strip(),
            "figures": figures,
            "main_entities": main_entities,
            "teaching_roadmap": roadmap,
            "teaching_beats": list((window_outputs[0].get("data") or {}).get("teaching_beats") or []) if len(window_outputs) == 1 else [],
            "knowledge_graph": {"nodes": kg_nodes, "edges": kg_edges},
            "qa_pairs": qa_pairs[:8],
        }

    @classmethod
    def _attach_subsection_markdown(
        cls,
        full_markdown: str,
        subsections: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Slice rich Section Markdown into per-subsection slices by matching headings in order."""
        if not subsections:
            return []
        body = cls._strip_context_prefix(full_markdown)
        positions: list[Optional[int]] = []
        cursor = 0

        for sub in subsections:
            title = str(sub.get("title") or "").strip()
            found_idx: Optional[int] = None
            if title and body:
                # 1. Exact Markdown heading line match
                pattern = re.compile(rf"(?im)^#{{1,4}}\s+{re.escape(title)}(?:\s|$)")
                m = pattern.search(body, pos=cursor)
                if m is not None:
                    found_idx = m.start()
                else:
                    # 2. Substring fallback after cursor
                    idx_ci = body.lower().find(title.lower(), cursor)
                    if idx_ci != -1:
                        found_idx = idx_ci
            positions.append(found_idx)
            if found_idx is not None:
                cursor = found_idx + max(1, len(title))

        result: list[dict[str, Any]] = []
        for idx, sub in enumerate(subsections):
            sub_copy = dict(sub)
            start_pos = positions[idx]
            if start_pos is not None:
                end_pos = len(body)
                for nxt in positions[idx + 1 :]:
                    if nxt is not None:
                        end_pos = nxt
                        break
                sliced = body[start_pos:end_pos].strip()
                sub_copy["markdown"] = sliced or str(sub.get("raw_text") or "")
            else:
                sub_copy["markdown"] = str(sub.get("markdown") or sub.get("raw_text") or "")
            result.append(sub_copy)
        return result

    def _invoke_multimodal_safe(
        self,
        text: str,
        *,
        pdf_slice_bytes: Optional[bytes],
        image_paths: list[str],
        start_page: int,
        existing_nodes: list[str],
        subsection_titles: list[str],
    ) -> Optional[dict[str, Any]]:
        if not hasattr(self.llm_service, "analyze_section_multimodal"):
            return None
        if not pdf_slice_bytes and not image_paths:
            return None
        try:
            return self.llm_service.analyze_section_multimodal(
                text,
                pdf_slice_bytes=pdf_slice_bytes,
                image_paths=image_paths,
                start_page=start_page,
                existing_nodes=existing_nodes,
                subsection_titles=subsection_titles or None,
            )
        except TypeError:
            return self.llm_service.analyze_section_multimodal(
                text,
                pdf_slice_bytes=pdf_slice_bytes,
                image_paths=image_paths,
                start_page=start_page,
                existing_nodes=existing_nodes,
            )

    def _process_single_window(
        self,
        win: dict[str, Any],
        *,
        existing_nodes: list[str],
        is_text_fallback_allowed: bool = True,
    ) -> dict[str, Any]:
        mm_res = self._invoke_multimodal_safe(
            str(win.get("text") or ""),
            pdf_slice_bytes=win.get("pdf_slice_bytes"),
            image_paths=list(win.get("image_paths") or []),
            start_page=int(win.get("start_page") or 1),
            existing_nodes=existing_nodes,
            subsection_titles=list(win.get("subsection_titles") or []),
        )
        if isinstance(mm_res, dict) and mm_res.get("knowledge_graph") is not None:
            return {
                "mode": "multimodal",
                "win_start": int(win.get("start_page") or 1),
                "win_end": int(win.get("end_page") or win.get("start_page") or 1),
                "data": mm_res,
            }

        if not is_text_fallback_allowed:
            return {
                "mode": "skip",
                "win_start": int(win.get("start_page") or 1),
                "win_end": int(win.get("end_page") or win.get("start_page") or 1),
                "data": {},
            }

        text = str(win.get("text") or "")
        dag_res = self.llm_service.extract_section_curriculum_and_dag(
            text, existing_nodes=existing_nodes
        )
        questions = self.llm_service.generate_hypothetical_questions(text, num_questions=5)
        return {
            "mode": "text",
            "win_start": int(win.get("start_page") or 1),
            "win_end": int(win.get("end_page") or win.get("start_page") or 1),
            "data": dag_res,
            "questions": questions,
        }

    @staticmethod
    def _resolve_window_max_workers(window_count: int) -> int:
        """Scale concurrent extraction workers according to key pool capacity or active RPM budget."""
        if window_count <= 1:
            return 1
        if get_global_rate_limiter is _ORIG_GET_GLOBAL_LIMITER:
            pooled_workers = get_global_key_pool().resolve_parallel_workers(window_count)
            if pooled_workers is not None:
                return pooled_workers
        effective_rpm = get_global_rate_limiter().max_rpm
        if 0 < effective_rpm <= 15:
            return 1
        if 15 < effective_rpm <= 30:
            return min(2, window_count)
        if 30 < effective_rpm <= 48:
            return min(4, window_count)
        if effective_rpm > 48:
            return min(8, window_count)
        return min(4, window_count)

    def _prepare_section_windows_with_bytes(
        self,
        section: dict[str, Any],
        *,
        pdf_doc: Any,
        max_window_pages: int = 4,
    ) -> list[dict[str, Any]]:
        """Extract <= 4-page windows and PDF slice bytes on the current thread (fitz safety)."""
        meta = section.get("metadata") or {}
        windows = self._build_section_windows(section, max_window_pages=max_window_pages)
        img_paths = [
            str(fig.get("local_path"))
            for fig in (meta.get("figures") or [])
            if isinstance(fig, dict) and fig.get("local_path")
        ]
        prepared: list[dict[str, Any]] = []
        for idx, win in enumerate(windows):
            slice_bytes: Optional[bytes] = None
            if pdf_doc is not None:
                try:
                    slice_bytes = AssetStore.extract_pdf_slice_bytes(
                        pdf_doc, int(win["start_page"]), int(win["end_page"])
                    )
                except Exception:
                    slice_bytes = None
            prepared.append({
                **win,
                "pdf_slice_bytes": slice_bytes,
                "image_paths": img_paths if idx == 0 else [],
            })
        return prepared

    def _enrich_section_windows(
        self,
        *,
        section_index: int,
        section: dict[str, Any],
        window_results: list[dict[str, Any]],
        file_name: str,
        pdf_doc: Any,
    ) -> dict[str, Any]:
        """Stitch window outputs, crop 250-DPI figures, and slice per-subsection Markdown."""
        meta = section.get("metadata", {}) or {}
        sec_name = meta.get("Section", "Unknown")
        chapter_name = meta.get("Chapter", "Unknown")
        full_section_text = str(section.get("page_content") or "")
        sec_start = int(meta.get("start_page") or 1)
        sec_end = int(meta.get("end_page") or sec_start)
        section_figures = list(meta.get("figures") or [])
        page_images = list(meta.get("page_images") or [])
        raw_subsections = list(meta.get("subsections") or [])

        mm_windows = [w for w in window_results if w.get("mode") == "multimodal"]
        if mm_windows:
            llm_data = (
                mm_windows[0]["data"]
                if len(mm_windows) == 1
                else self._stitch_window_extractions(mm_windows, sec_start)
            )
            rich_md = str(llm_data.get("rich_markdown") or "").strip()
            if rich_md:
                prefix = ""
                if full_section_text.startswith("[Pedagogical Context:"):
                    prefix = full_section_text.split("]\n\n", 1)[0] + "]\n\n"
                full_section_text = (
                    f"{prefix}{rich_md}"
                    if prefix and not rich_md.startswith("[Pedagogical Context:")
                    else rich_md
                )
            detected_figs = list(llm_data.get("figures") or [])
            if detected_figs and pdf_doc is not None:
                cropped_figs = self._crop_detected_figures(
                    pdf_doc=pdf_doc,
                    file_name=file_name,
                    section_idx=section_index,
                    start_page=sec_start,
                    end_page=sec_end,
                    detected_figures=detected_figs,
                )
                if cropped_figs:
                    section_figures = cropped_figs
            questions = list(llm_data.get("qa_pairs") or [])
        else:
            # Merge single/multi-window text fallback outputs cleanly without dropping tail windows
            text_windows = [w for w in window_results if w.get("mode") == "text"]
            if len(text_windows) <= 1:
                first_text = text_windows[0] if text_windows else {"data": {}, "questions": []}
                llm_data = dict(first_text.get("data") or {})
                questions = list(first_text.get("questions") or [])
            else:
                stitched_text = self._stitch_window_extractions(text_windows, sec_start)
                llm_data = {
                    "main_entities": stitched_text["main_entities"],
                    "teaching_roadmap": stitched_text["teaching_roadmap"],
                    "teaching_beats": [],
                    "knowledge_graph": stitched_text["knowledge_graph"],
                }
                merged_q: list[dict[str, Any]] = []
                seen_q: set[str] = set()
                for tw in text_windows:
                    for qa in tw.get("questions") or []:
                        if isinstance(qa, dict):
                            qt = str(qa.get("question") or "").strip()
                            if qt and qt.lower() not in seen_q:
                                seen_q.add(qt.lower())
                                merged_q.append(qa)
                questions = merged_q[:8]

        enriched_subsections = self._attach_subsection_markdown(full_section_text, raw_subsections)
        has_oversized_sub = any(
            (int(s.get("end_page") or 1) - int(s.get("start_page") or 1) + 1) > 4
            for s in enriched_subsections
            if isinstance(s, dict)
        )
        planned_beats: list[dict[str, Any]] = list(llm_data.get("teaching_beats") or [])
        if (
            len(window_results) > 1
            and (len(enriched_subsections) <= 1 or has_oversized_sub)
            and hasattr(self.llm_service, "plan_section_beats")
            and callable(getattr(self.llm_service, "plan_section_beats", None))
        ):
            try:
                stitched_beats = self.llm_service.plan_section_beats(full_section_text, section_title=sec_name)
                if isinstance(stitched_beats, list) and stitched_beats:
                    planned_beats = stitched_beats
            except Exception as exc:
                print(f"[IngestionService] plan_section_beats fallback for '{sec_name}': {exc}")

        teaching_beats = slice_section_into_beats(
            full_section_text,
            planned_beats,
            start_page=meta.get("start_page"),
            end_page=meta.get("end_page"),
        )
        return {
            "section_name": sec_name,
            "chapter_name": chapter_name,
            "full_section_text": full_section_text,
            "meta": meta,
            "section_figures": section_figures,
            "page_images": page_images,
            "subsections": enriched_subsections,
            "teaching_beats": teaching_beats,
            "main_entities": list(llm_data.get("main_entities") or []),
            "teaching_roadmap": list(llm_data.get("teaching_roadmap") or []),
            "knowledge_graph": dict(llm_data.get("knowledge_graph") or {}),
            "questions": questions,
        }

    def _persist_enriched_section(
        self,
        *,
        file_name: str,
        section_index: int,
        enriched: dict[str, Any],
        deferred_by_chapter: Optional[dict[str, list[dict[str, Any]]]] = None,
        chapter_anchor_sections: Optional[dict[str, str]] = None,
    ) -> None:
        sec_name = enriched["section_name"]
        chapter_name = enriched["chapter_name"]
        meta = enriched["meta"]
        full_section_text = enriched["full_section_text"]
        parent_id = hashlib.md5(f"{file_name}__{chapter_name}__{sec_name}".encode("utf-8")).hexdigest()

        main_entities = list(enriched["main_entities"])
        teaching_roadmap = list(enriched["teaching_roadmap"])
        kg_data = enriched["knowledge_graph"]
        edges = list(kg_data.get("edges") or [])
        nodes = list(kg_data.get("nodes") or [])

        if self.entity_resolver:
            source_loc = f"{file_name}::{chapter_name}::{sec_name}"
            if (
                deferred_by_chapter is not None
                and hasattr(self.entity_resolver, "resolve_section_fast_and_collect_deferred")
            ):
                resolved_nodes, resolved_edges, name_map, deferred = (
                    self.entity_resolver.resolve_section_fast_and_collect_deferred(
                        nodes=nodes,
                        edges=edges,
                        source_locator=source_loc,
                    )
                )
                if deferred:
                    deferred_by_chapter.setdefault(chapter_name, []).extend(deferred)
                if chapter_anchor_sections is not None:
                    chapter_anchor_sections.setdefault(chapter_name, sec_name)
            else:
                resolved_nodes, resolved_edges, name_map = self.entity_resolver.resolve_section_entities(
                    nodes=nodes,
                    edges=edges,
                    source_locator=source_loc,
                )
            nodes = resolved_nodes
            edges = resolved_edges
            main_entities = [name_map.get(m, m) for m in main_entities if m]

        section_anchors = set()
        for node in nodes:
            n_id = node.get("canonical_name") or node.get("name")
            if n_id:
                section_anchors.add(n_id)
        for e in edges:
            if "source" in e:
                section_anchors.add(e["source"])
            if "target" in e:
                section_anchors.add(e["target"])

        if nodes or edges:
            self.graph_store.save_knowledge_graph(
                nodes=nodes,
                edges=edges,
                file_name=file_name,
                chapter_name=chapter_name,
                section_title=sec_name,
                main_entities=main_entities,
            )

        for idx, step_data in enumerate(teaching_roadmap):
            step_data["seq_id"] = idx
            self.vector_store.upsert_curriculum_group(
                group_data=step_data,
                parent_id=parent_id,
                source_file=file_name,
                chapter=chapter_name,
                section=sec_name,
            )

        parent_metadata = {
            "source": file_name,
            "Chapter": chapter_name,
            "section": sec_name,
            "seq_id": meta.get("seq_id", section_index),
            "anchor_nodes": ", ".join(list(section_anchors)),
            "main_entities": ", ".join(main_entities),
            "start_page": meta.get("start_page"),
            "end_page": meta.get("end_page"),
            "ingestion_status": "ready",
            "subsections_json": json.dumps(enriched["subsections"], ensure_ascii=False),
            "teaching_beats_json": json.dumps(enriched.get("teaching_beats") or [], ensure_ascii=False),
            "visual_figures_json": json.dumps(enriched["section_figures"], ensure_ascii=False),
            "page_images_json": json.dumps(enriched["page_images"], ensure_ascii=False),
        }

        self.vector_store.upsert_section(full_section_text, parent_metadata, parent_id)
        self.vector_store.upsert_questions(enriched["questions"], parent_id, file_name)

    def _flush_chapter_entities(
        self,
        *,
        file_name: str,
        chapter_name: str,
        deferred_by_chapter: dict[str, list[dict[str, Any]]],
        chapter_anchor_sections: dict[str, str],
    ) -> None:
        deferred = deferred_by_chapter.pop(chapter_name, [])
        if deferred and self.entity_resolver and hasattr(self.entity_resolver, "flush_chapter_deferred"):
            self.entity_resolver.flush_chapter_deferred(
                deferred,
                file_name=file_name,
                chapter_name=chapter_name,
                anchor_section_title=chapter_anchor_sections.get(chapter_name, ""),
            )

    def _crop_detected_figures(
        self,
        *,
        pdf_doc: Any,
        file_name: str,
        section_idx: int,
        start_page: int,
        detected_figures: list[dict[str, Any]],
        end_page: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        """Crop 250-DPI figure PNGs from PDF pages and transform hotspot boxes to figure coordinates."""
        if pdf_doc is None or self.asset_store is None or not detected_figures:
            return []

        cropped: list[dict[str, Any]] = []
        for f_idx, raw_fig in enumerate(detected_figures, 1):
            if not isinstance(raw_fig, dict):
                continue
            abs_page = self._resolve_abs_page(raw_fig.get("page_offset", 1), start_page, end_page)
            if getattr(pdf_doc, "page_count", 0):
                abs_page = min(int(pdf_doc.page_count), max(1, abs_page))
            raw_box = raw_fig.get("box_2d")
            fig_id = f"sec_{section_idx}_fig_{f_idx}"
            crop_res = self.asset_store.crop_pdf_figure(
                pdf_doc,
                page_number=abs_page,
                box_2d=raw_box,
                file_name=file_name,
                figure_id=fig_id,
                dpi=250,
            )
            if not crop_res:
                continue
            image_url, local_path = crop_res
            hotspots: list[dict[str, Any]] = []
            for h_idx, raw_hs in enumerate(raw_fig.get("hotspots") or [], 1):
                if not isinstance(raw_hs, dict):
                    continue
                hs_box = AssetStore.normalize_box_2d(raw_hs.get("box_2d"))
                if hs_box is None:
                    continue
                rel_box = AssetStore.transform_box_to_crop(hs_box, raw_box or [0, 0, 1000, 1000])
                hotspots.append({
                    "id": str(raw_hs.get("id") or f"hs_{h_idx}"),
                    "label": str(raw_hs.get("label") or f"Thành phần {h_idx}"),
                    "box_2d": rel_box,
                })

            cropped.append({
                "figure_id": fig_id,
                "title": str(raw_fig.get("title") or f"Hình {f_idx}"),
                "caption": str(raw_fig.get("caption") or ""),
                "image_url": image_url,
                "local_path": local_path,
                "page_number": abs_page,
                "box_2d": list(AssetStore.normalize_box_2d(raw_box) or [0, 0, 1000, 1000]),
                "hotspots": hotspots,
            })
        return cropped

    def _extract_structure(self, request: IngestDocumentRequest) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
        if hasattr(self.document_processor, "process_document"):
            raw_sections, toc_tree = self.document_processor.process_document(
                content=request.content,
                filename=request.file_name,
                file_bytes=getattr(request, "file_bytes", None),
            )
        else:
            clean_content = (
                self.document_processor.convert_to_markdown(request.content, filename=request.file_name)
                if hasattr(self.document_processor, "convert_to_markdown")
                else request.content
            )
            raw_sections, toc_tree = self.document_processor.process_markdown(clean_content)

        final_document = self._consolidate_sections(raw_sections)
        canonical_toc = self._build_canonical_toc(final_document, toc_tree)
        return final_document, canonical_toc

    def _get_samples_lock(self) -> threading.Lock:
        lock = getattr(self, "_samples_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._samples_lock = lock
        return lock

    def _get_extracted_text_samples_store(self) -> dict[str, tuple[str, int, int]]:
        store = getattr(self, "_extracted_text_samples", None)
        if store is None:
            store = {}
            self._extracted_text_samples = store
        return store

    @classmethod
    def _build_extracted_text_sample(
        cls,
        sections: Any,
        *,
        max_chars: int = 16000,
    ) -> tuple[str, int, int]:
        if isinstance(sections, list):
            sec_list = [s for s in sections if isinstance(s, dict)]
            parts: list[str] = []
            total_len = 0
            max_page = 0
            for sec in sec_list:
                meta = sec.get("metadata") or {}
                end_p = meta.get("end_page") or meta.get("start_page") or 0
                try:
                    max_page = max(max_page, int(end_p or 0))
                except (TypeError, ValueError):
                    pass
                raw_pc = str(sec.get("page_content") or "").strip()
                clean_pc = cls._strip_context_prefix(raw_pc) or raw_pc
                if clean_pc and total_len < max_chars:
                    remaining = max_chars - total_len
                    snippet = clean_pc[:remaining]
                    parts.append(snippet)
                    total_len += len(snippet) + 2
            sample_text = "\n\n".join(parts).strip()[:max_chars]
            return sample_text, max_page, len(sec_list)

        md = str(getattr(sections, "markdown_content", "") or "").strip()[:max_chars]
        try:
            p_cnt = max(0, int(getattr(sections, "page_count", 0) or 0))
        except (TypeError, ValueError):
            p_cnt = 0
        return md, p_cnt, 0

    def _store_extracted_text_sample(
        self,
        file_name: str,
        final_document: Any,
    ) -> tuple[str, int, int]:
        clean_name = str(file_name or "").strip()
        sample = self._build_extracted_text_sample(final_document)
        if clean_name:
            with self._get_samples_lock():
                self._get_extracted_text_samples_store()[clean_name] = sample
        return sample

    def get_extracted_text_sample(self, file_name: str) -> tuple[str, int, int]:
        """Return bounded (sample_text, page_count, section_count) captured during structure extraction."""
        clean_name = str(file_name or "").strip()
        if not clean_name:
            return ("", 0, 0)
        with self._get_samples_lock():
            entry = self._get_extracted_text_samples_store().get(clean_name)
        if isinstance(entry, tuple) and len(entry) == 3:
            return (str(entry[0] or ""), max(0, int(entry[1] or 0)), max(0, int(entry[2] or 0)))
        return ("", 0, 0)

    @staticmethod
    def _build_ingestion_mode_config(request: IngestDocumentRequest) -> dict[str, Any]:
        """Normalize depth_choice / ingestion_config while always enabling full background figure/DAG extraction."""
        raw_cfg = dict(getattr(request, "ingestion_config", None) or {})
        raw_depth = str(
            getattr(request, "depth_choice", None)
            or raw_cfg.get("depth_choice")
            or "deep"
        ).strip().lower()
        depth_choice = "express" if raw_depth == "express" else "deep"
        raw_override = getattr(request, "discipline_override", None) or raw_cfg.get("discipline_override")
        clean_override = str(raw_override).strip().lower() if raw_override else None
        return {
            **raw_cfg,
            "depth_choice": depth_choice,
            "discipline_override": clean_override,
            "auto_detect_discipline": bool(raw_cfg.get("auto_detect_discipline", True)),
            # R1: always silently extract full visual figures & DAG in background for 0s Express <-> Deep switch
            "extract_visual_figures": True,
            "build_full_dag": True,
            "preserve_raw_chunks": bool(raw_cfg.get("preserve_raw_chunks", True)),
        }

    def _snapshot_job_status(self, file_name: str) -> dict[str, Any]:
        with self._jobs_lock:
            job = self._jobs.get(file_name)
        if not job:
            return {
                "file_name": file_name,
                "status": "idle",
                "completed": 0,
                "total": 0,
                "percent": 100.0,
                "sections": {},
                "bg_extraction_status": "idle",
                "bg_extraction_progress": 100.0,
                "deep_ready": False,
            }
        with job["lock"]:
            total = int(job["total"])
            completed = int(job["completed"])
            raw_status = str(job["status"])
            if total > 0:
                pct = round((completed / max(1, total)) * 100.0, 1)
            elif raw_status in {"error", "cancelled"}:
                pct = 0.0
            else:
                pct = 100.0
            bg_status = (
                "completed"
                if raw_status == "completed"
                else ("processing" if raw_status == "processing" else ("pending" if raw_status == "pending" else "idle"))
            )
            deep_ready = bool(job.get("deep_ready", raw_status == "completed")) and raw_status == "completed"
            return {
                "file_name": file_name,
                "course_id": str(job.get("course_id") or ""),
                "depth_choice": str(job.get("depth_choice") or "deep"),
                "status": raw_status,
                "completed": completed,
                "total": total,
                "percent": pct,
                "sections": dict(job["section_states"]),
                "active_section": job.get("active_section", ""),
                "error": job.get("error"),
                "bg_extraction_status": bg_status,
                "bg_extraction_progress": pct,
                "deep_ready": deep_ready,
            }

    def get_ingestion_status(self, file_name: str) -> dict[str, Any]:
        """Return live background enrichment status for a document."""
        return self._snapshot_job_status(file_name)

    def cancel_job(self, file_name: str, *, remove: bool = False) -> None:
        """Signal any running background enrichment worker for a document to stop."""
        with self._jobs_lock:
            job = self._jobs.pop(file_name, None) if remove else self._jobs.get(file_name)
        if job is not None:
            job["cancelled"].set()
            with job["lock"]:
                if str(job.get("status") or "").lower() in {"processing", "pending", "queued", "active"}:
                    job["status"] = "cancelled"
                    job["deep_ready"] = False
                for ev in (job.get("section_events") or {}).values():
                    ev.set()
            if not remove:
                self._emit_progress(file_name)
        clean_name = str(file_name or "").strip()
        if clean_name:
            with self._get_samples_lock():
                self._get_extracted_text_samples_store().pop(clean_name, None)

    def _emit_progress(self, file_name: str, extra: Optional[dict[str, Any]] = None) -> None:
        payload = self._snapshot_job_status(file_name)
        if extra:
            payload.update(extra)
        if callable(getattr(self, "on_job_update", None)):
            try:
                self.on_job_update(payload)
            except Exception as exc:
                print(f"[IngestionService] Job update hook warning: {exc}")
        if not self.progress_callback:
            return
        try:
            self.progress_callback({"type": "INGESTION_PROGRESS", "payload": payload})
        except Exception as exc:
            print(f"[IngestionService] Progress callback warning: {exc}")

    def _run_background_enrichment(
        self,
        file_name: str,
        consolidated_sections: list[dict[str, Any]],
        file_bytes: Optional[bytes],
        job: dict[str, Any],
    ) -> None:
        pdf_doc = None
        if file_bytes and file_name.strip().lower().endswith(".pdf"):
            try:
                import fitz
                pdf_doc = fitz.open(stream=file_bytes, filetype="pdf")
            except Exception:
                pdf_doc = None

        deferred_by_chapter: dict[str, list[dict[str, Any]]] = {}
        chapter_anchor_sections: dict[str, str] = {}
        remaining_by_chapter: dict[str, int] = {}
        for sec in consolidated_sections:
            chap = str((sec.get("metadata") or {}).get("Chapter") or "Unknown")
            remaining_by_chapter[chap] = remaining_by_chapter.get(chap, 0) + 1

        try:
            existing_nodes: list[str] = []
            if hasattr(self.graph_store, "get_all_concepts"):
                try:
                    raw_concepts = self.graph_store.get_all_concepts() or []
                    existing_nodes = [
                        str(c.get("canonical_name") or c.get("name") or "")
                        for c in raw_concepts
                        if isinstance(c, dict) and (c.get("canonical_name") or c.get("name"))
                    ]
                except Exception:
                    existing_nodes = []

            while not job["cancelled"].is_set():
                with job["lock"]:
                    if not job["pending_indices"]:
                        break
                    sec_idx = job["pending_indices"].pop(0)
                    sec = consolidated_sections[sec_idx]
                    sec_name = str((sec.get("metadata") or {}).get("Section") or "Unknown")
                    job["section_states"][sec_name] = "processing"
                    job["active_section"] = sec_name

                self._emit_progress(file_name, {"section": sec_name, "section_status": "processing"})

                windows = self._prepare_section_windows_with_bytes(sec, pdf_doc=pdf_doc, max_window_pages=4)
                max_workers = self._resolve_window_max_workers(len(windows))
                if max_workers > 1:
                    with ThreadPoolExecutor(max_workers=max_workers) as pool:
                        win_results = list(
                            pool.map(
                                lambda w: self._process_single_window(w, existing_nodes=existing_nodes),
                                windows,
                            )
                        )
                else:
                    win_results = [self._process_single_window(w, existing_nodes=existing_nodes) for w in windows]

                if job["cancelled"].is_set():
                    break

                enriched = self._enrich_section_windows(
                    section_index=sec_idx,
                    section=sec,
                    window_results=win_results,
                    file_name=file_name,
                    pdf_doc=pdf_doc,
                )
                self._persist_enriched_section(
                    file_name=file_name,
                    section_index=sec_idx,
                    enriched=enriched,
                    deferred_by_chapter=deferred_by_chapter,
                    chapter_anchor_sections=chapter_anchor_sections,
                )

                for n in (enriched["knowledge_graph"].get("nodes") or []):
                    if isinstance(n, dict):
                        nn = str(n.get("canonical_name") or n.get("name") or "").strip()
                        if nn and nn not in existing_nodes:
                            existing_nodes.append(nn)

                chap_name = enriched["chapter_name"]
                remaining_by_chapter[chap_name] = max(0, remaining_by_chapter.get(chap_name, 1) - 1)
                if remaining_by_chapter[chap_name] == 0:
                    self._flush_chapter_entities(
                        file_name=file_name,
                        chapter_name=chap_name,
                        deferred_by_chapter=deferred_by_chapter,
                        chapter_anchor_sections=chapter_anchor_sections,
                    )

                with job["lock"]:
                    job["section_states"][sec_name] = "ready"
                    job["completed"] += 1
                    job["active_section"] = ""
                    ev = job["section_events"].get(sec_name)
                    if ev is not None:
                        ev.set()

                self._emit_progress(file_name, {"section": sec_name, "section_status": "ready"})

            for chap_left in list(deferred_by_chapter.keys()):
                if not job["cancelled"].is_set():
                    self._flush_chapter_entities(
                        file_name=file_name,
                        chapter_name=chap_left,
                        deferred_by_chapter=deferred_by_chapter,
                        chapter_anchor_sections=chapter_anchor_sections,
                    )

            with job["lock"]:
                job["status"] = "cancelled" if job["cancelled"].is_set() else "completed"
                job["deep_ready"] = job["status"] == "completed"
                for ev in job["section_events"].values():
                    ev.set()
            self._emit_progress(file_name)
        except Exception as exc:
            with job["lock"]:
                job["status"] = "error"
                job["deep_ready"] = False
                job["error"] = str(exc)
                for ev in job["section_events"].values():
                    ev.set()
            self._emit_progress(file_name, {"error": str(exc)})
        finally:
            if pdf_doc is not None:
                try:
                    pdf_doc.close()
                except Exception:
                    pass

    def ingest_fast_start(self, request: IngestDocumentRequest) -> dict[str, Any]:
        """Instant-Start (~5s) Phase 1: Extract 3-tier TOC + skeletons & enqueue background enrichment."""
        if not request.file_name or not request.file_name.strip():
            raise ValueError("Document file_name is required")
        if not request.content or not request.content.strip():
            raise ValueError("Document content cannot be empty")

        self.cancel_job(request.file_name, remove=True)
        mode_cfg = self._build_ingestion_mode_config(request)
        final_document, canonical_toc = self._extract_structure(request)
        self._store_extracted_text_sample(request.file_name, final_document)
        self.graph_store.save_table_of_contents(request.file_name, canonical_toc)

        section_states: dict[str, str] = {}
        section_events: dict[str, threading.Event] = {}
        for i, sec in enumerate(final_document):
            meta = sec.get("metadata") or {}
            sec_name = str(meta.get("Section") or "Unknown")
            chapter_name = str(meta.get("Chapter") or "Unknown")
            parent_id = hashlib.md5(f"{request.file_name}__{chapter_name}__{sec_name}".encode("utf-8")).hexdigest()
            skeleton_subs = list(meta.get("subsections") or [])
            skeleton_meta = {
                "source": request.file_name,
                "Chapter": chapter_name,
                "section": sec_name,
                "seq_id": meta.get("seq_id", i),
                "anchor_nodes": "",
                "main_entities": "",
                "start_page": meta.get("start_page"),
                "end_page": meta.get("end_page"),
                "ingestion_status": "pending",
                "subsections_json": json.dumps(skeleton_subs, ensure_ascii=False),
                "teaching_beats_json": "[]",
                "visual_figures_json": json.dumps(list(meta.get("figures") or []), ensure_ascii=False),
                "page_images_json": json.dumps(list(meta.get("page_images") or []), ensure_ascii=False),
            }
            self.vector_store.upsert_section(str(sec.get("page_content") or ""), skeleton_meta, parent_id)
            section_states[sec_name] = "pending"
            section_events[sec_name] = threading.Event()

        job: dict[str, Any] = {
            "lock": threading.Lock(),
            "cancelled": threading.Event(),
            "course_id": str(getattr(request, "course_id", "") or "").strip(),
            "user_id": str(getattr(request, "user_id", "guest_01") or "guest_01"),
            "depth_choice": mode_cfg["depth_choice"],
            "ingestion_config": mode_cfg,
            "pending_indices": list(range(len(final_document))),
            "section_names": [
                str((sec.get("metadata") or {}).get("Section") or "Unknown")
                for sec in final_document
            ],
            "section_states": section_states,
            "section_events": section_events,
            "total": len(final_document),
            "completed": 0,
            "status": "processing" if final_document else "completed",
            "deep_ready": not bool(final_document),
            "active_section": "",
        }
        with self._jobs_lock:
            self._jobs[request.file_name] = job

        if final_document:
            worker = threading.Thread(
                target=self._run_background_enrichment,
                args=(request.file_name, final_document, getattr(request, "file_bytes", None), job),
                daemon=True,
                name=f"ingest_bg_{hashlib.md5(request.file_name.encode('utf-8')).hexdigest()[:8]}",
            )
            worker.start()

        return self._snapshot_job_status(request.file_name)

    def prioritize_section(
        self,
        file_name: str,
        section_name: str,
        wait_seconds: float = 0.0,
    ) -> dict[str, Any]:
        """Jump target section to index 0 of the background enrichment queue (VIP Priority Jump)."""
        with self._jobs_lock:
            job = self._jobs.get(file_name)
        if not job or not section_name:
            return self._snapshot_job_status(file_name)

        wait_ev: Optional[threading.Event] = None
        section_names: list[str] = list(job.get("section_names") or [])
        with job["lock"]:
            wait_ev = job["section_events"].get(section_name)
            state = job["section_states"].get(section_name)
            if state == "ready" or job["status"] == "completed":
                return self._snapshot_job_status(file_name)
            for pos, idx in enumerate(job["pending_indices"]):
                if 0 <= idx < len(section_names) and section_names[idx] == section_name:
                    job["pending_indices"].pop(pos)
                    job["pending_indices"].insert(0, idx)
                    break

        if wait_seconds > 0 and wait_ev is not None:
            wait_ev.wait(timeout=wait_seconds)
        return self._snapshot_job_status(file_name)

    def ingest(self, request: IngestDocumentRequest) -> Iterable[ApplicationEvent]:
        """Synchronously ingest one document using adaptive <=4-page windows and chapter entity batching."""
        if not request.file_name or not request.file_name.strip():
            yield ApplicationEvent(kind=EventKind.ERROR, message="Document file_name is required")
            return

        if not request.content or not request.content.strip():
            yield ApplicationEvent(kind=EventKind.ERROR, message="Document content cannot be empty")
            return

        pdf_doc = None
        try:
            yield ApplicationEvent(
                kind=EventKind.STATUS,
                message=f"Analyzing document structure: {request.file_name}",
            )
            final_document, canonical_toc = self._extract_structure(request)
            self._store_extracted_text_sample(request.file_name, final_document)

            yield ApplicationEvent(
                kind=EventKind.STATUS,
                message=f"Saving Table of Contents for {request.file_name}",
            )
            self.graph_store.save_table_of_contents(request.file_name, canonical_toc)

            file_bytes = getattr(request, "file_bytes", None)
            if file_bytes and request.file_name.strip().lower().endswith(".pdf"):
                try:
                    import fitz
                    pdf_doc = fitz.open(stream=file_bytes, filetype="pdf")
                except Exception:
                    pdf_doc = None

            total_sections = len(final_document)
            existing_nodes: list[str] = []
            if hasattr(self.graph_store, "get_all_concepts"):
                try:
                    raw_concepts = self.graph_store.get_all_concepts() or []
                    existing_nodes = [
                        str(c.get("canonical_name") or c.get("name") or "")
                        for c in raw_concepts
                        if isinstance(c, dict) and (c.get("canonical_name") or c.get("name"))
                    ]
                except Exception:
                    existing_nodes = []

            # Pre-slice adaptive <=4-page windows sequentially across all sections
            all_windows: list[dict[str, Any]] = []
            sec_window_ranges: list[tuple[int, int]] = []
            for i, section in enumerate(final_document):
                w_list = self._prepare_section_windows_with_bytes(section, pdf_doc=pdf_doc, max_window_pages=4)
                start_idx = len(all_windows)
                all_windows.extend(w_list)
                sec_window_ranges.append((start_idx, len(all_windows)))

            max_workers = self._resolve_window_max_workers(len(all_windows))
            if max_workers > 1 and (pdf_doc is not None or any(w["image_paths"] for w in all_windows)):
                with ThreadPoolExecutor(max_workers=max_workers) as pool:
                    flat_results = list(
                        pool.map(
                            lambda w: self._process_single_window(w, existing_nodes=existing_nodes),
                            all_windows,
                        )
                    )
            else:
                flat_results = [
                    self._process_single_window(w, existing_nodes=existing_nodes)
                    for w in all_windows
                ]

            deferred_by_chapter: dict[str, list[dict[str, Any]]] = {}
            chapter_anchor_sections: dict[str, str] = {}
            use_chapter_batch = total_sections > 1

            for i, (section, (w_lo, w_hi)) in enumerate(zip(final_document, sec_window_ranges)):
                meta = section.get("metadata", {}) or {}
                sec_name = meta.get("Section", "Unknown")
                chapter_name = meta.get("Chapter", "Unknown")

                yield ApplicationEvent(
                    kind=EventKind.STATUS,
                    message=f"Processing section {i+1}/{total_sections}: {sec_name}",
                )

                enriched = self._enrich_section_windows(
                    section_index=i,
                    section=section,
                    window_results=flat_results[w_lo:w_hi],
                    file_name=request.file_name,
                    pdf_doc=pdf_doc,
                )
                self._persist_enriched_section(
                    file_name=request.file_name,
                    section_index=i,
                    enriched=enriched,
                    deferred_by_chapter=deferred_by_chapter if use_chapter_batch else None,
                    chapter_anchor_sections=chapter_anchor_sections if use_chapter_batch else None,
                )

                next_chapter = (
                    str((final_document[i + 1].get("metadata") or {}).get("Chapter") or "Unknown")
                    if i + 1 < total_sections
                    else None
                )
                if use_chapter_batch and next_chapter != chapter_name:
                    self._flush_chapter_entities(
                        file_name=request.file_name,
                        chapter_name=chapter_name,
                        deferred_by_chapter=deferred_by_chapter,
                        chapter_anchor_sections=chapter_anchor_sections,
                    )

                yield ApplicationEvent(
                    kind=EventKind.CHUNK,
                    content=f"Processed section: {sec_name}",
                    payload={
                        "section": sec_name,
                        "chapter": chapter_name,
                        "index": i + 1,
                        "total": total_sections,
                        "figures_count": len(enriched["section_figures"]),
                    },
                )

            yield ApplicationEvent(
                kind=EventKind.FINAL,
                message=f"Successfully ingested {request.file_name}",
                payload={"file_name": request.file_name, "sections": total_sections},
            )

        except Exception as exc:
            yield ApplicationEvent(
                kind=EventKind.ERROR,
                message=f"Ingestion failed for {request.file_name}: {str(exc)}",
                payload={"error": str(exc)},
            )
        finally:
            if pdf_doc is not None:
                try:
                    pdf_doc.close()
                except Exception:
                    pass
