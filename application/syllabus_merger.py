"""Unified Multi-File Course Syllabus Builder & Role-Aware Pedagogical Synthesizer.

Phase 1 (<50ms, deterministic, offline-safe):
  - Aligns semantically equivalent sections across different files in a Course Workspace
    using AnchorEntityResolver acronym matching, entity overlap, 384-d embedding cosine similarity,
    and Sibling Contrast Guard (never merges BFS vs DFS, L1 vs L2, Ridge vs Lasso, or sections
    within the same file).
  - Topologically orders unified units along Neo4j PREREQUISITE_OF edges (Kahn's algorithm)
    with document sequence tie-breaking.
  - Supports non-destructive Incremental Attach when files are added mid-course.

Phase 2 (Optional non-blocking fast-LLM polish):
  - Refines untaught unit titles & chapter groupings smoothly when LLM is online.

Pedagogical Role Synthesis:
  - Classifies slices into `skeleton` (slides/summaries), `deep_theory` (textbooks/papers), and
    `practice` (exercises/problem sets), deduplicates repetitive paragraphs, stamps source_file +
    source_label onto figures & page images, and compiles 2-4 cohesive teaching beats.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import math
import re
import time
import unicodedata
import uuid
from typing import Any, Dict, List, Literal, Optional, Sequence, Set, Tuple

from core.i18n import has_vietnamese_diacritics
from database.entity_resolver import has_sibling_contrast, is_acronym_match
from runtime.protocols import coerce_text_content, fallback_slice_markdown_beats, parse_json_list

SliceRole = Literal["skeleton", "deep_theory", "practice"]

_GLOBAL_SLICE_EMB_CACHE: Dict[Tuple[str, str, int, str], List[float]] = {}
_GLOBAL_SLICE_EMB_CACHE_MAX = 4096

_COMPOUND_PREFIX_RE = re.compile(
    r"^(?:bài\s*tập|bai\s*tap|bài\s*giảng|bai\s*giang|ôn\s*tập|on\s*tap|luyện\s*tập|luyen\s*tap|"
    r"thực\s*hành|thuc\s*hanh|tóm\s*tắt|tom\s*tat|recap|summary|overview|cheat\s*sheet|"
    r"problem\s*set|exercise|exercises|homework)\s*[:.\-–—|]+\s*",
    re.IGNORECASE,
)

_CONTAINER_PREFIX_RE = re.compile(
    r"^(?:"
    r"(?:chương|chuong|chapter|chap\.?|ch\.?)\s*(?:[0-9ivx]+(?:\.[0-9]+)*\b[:.\-–—|]*|[:.\-–—|]+)|"
    r"(?:bài|bai|lesson|tuần|tuan|week|buổi|buoi|lecture|lec\.?|slide|slides|phần|phan|part|mục|muc|section|sec\.?|module|unit)\s*(?:[0-9]+(?:\.[0-9]+)*\b[:.\-–—|]*|\s+[ivx]+\b[:.\-–—|]*|[:.\-–—|]+)|"
    r"[0-9]+(?:\.[0-9]+)*\s*[:.\-–—|]*"
    r")\s*",
    re.IGNORECASE,
)

_BOILERPLATE_TOPIC_RE = re.compile(
    r"^(?:general\s+chapter\s*[:.\-]?\s*)?(?:introduction|overview|preamble(?:\s*&\s*overview)?|further\s+reading|references|bibliography|appendix|conclusion|summary|recap|mở\s+đầu|giới\s+thiệu|tổng\s+quan|tài\s+liệu\s+tham\s+khảo|phụ\s+lục|kết\s+luận)$",
    re.IGNORECASE,
)

_OVERVIEW_SUFFIX_RE = re.compile(r"\s*\(\s*overview\s*\)\s*$", re.IGNORECASE)

_PRACTICE_TITLE_RE = re.compile(
    r"\b(?:bài\s*tập|bai\s*tap|exercise|exercises|problem\s*set|problems|homework|quiz|đề\s*cương|ôn\s*tập|on\s*tap|luyện\s*tập|luyen\s*tap|thực\s*hành|thuc\s*hanh|tutorial|worksheet|practice|assignment|lab\b)\b",
    re.IGNORECASE,
)

_SKELETON_HINT_RE = re.compile(
    r"\b(?:slide|slides|lecture|bài\s*giảng|bai\s*giang|tóm\s*tắt|tom\s*tat|summary|overview|outline|cheatsheet|recap)\b",
    re.IGNORECASE,
)

_PRACTICE_BODY_ITEM_RE = re.compile(
    r"(?m)^\s*(?:bài|câu|problem|exercise|question|q)\s*\d+[:.)\s]|\[[?\s]*\]",
    re.IGNORECASE,
)


def _fold_ascii(text: str) -> str:
    nfd = unicodedata.normalize("NFD", str(text or ""))
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return stripped.replace("đ", "d").replace("Đ", "D")


def _strip_container_prefix(title: str) -> str:
    cur = _OVERVIEW_SUFFIX_RE.sub("", str(title or "").strip()).strip()
    for _ in range(3):
        nxt = _COMPOUND_PREFIX_RE.sub("", cur).strip()
        if nxt == cur:
            nxt = _CONTAINER_PREFIX_RE.sub("", cur).strip()
        if not nxt or nxt == cur:
            break
        # Prevent over-stripping headings like "Section 12.4." down to "4." or a bare number
        alpha_only = re.sub(r"[^a-zA-ZÀ-Ỹà-ỹ]+", "", nxt)
        if len(alpha_only) < 3:
            break
        cur = nxt
    cur = _OVERVIEW_SUFFIX_RE.sub("", cur).strip()
    if cur.endswith(".") and len(re.sub(r"[^a-zA-ZÀ-Ỹà-ỹ]+", "", cur)) >= 3 and re.match(r"^(?:section|sec\.?|chapter|chương|bài|mục)\s+[0-9]+", cur, re.IGNORECASE):
        cur = cur.rstrip(".").strip()
    return cur or str(title or "").strip()


_COMPOUND_HEAD_SPLIT_RE = re.compile(r"\s*(?:—|–|\||:)\s*")


def _normalize_topic_text(text: str) -> str:
    clean = _fold_ascii(_strip_container_prefix(text)).lower()
    clean = re.sub(r"[^a-z0-9\s]+", " ", clean)
    return re.sub(r"\s+", " ", clean).strip()


def _extract_head_topic(text: str) -> str:
    core = _strip_container_prefix(text)
    head = _COMPOUND_HEAD_SPLIT_RE.split(core, maxsplit=1)[0].strip()
    return _normalize_topic_text(head)


def _normalize_entity(name: str) -> str:
    clean = _fold_ascii(str(name or "")).lower()
    clean = re.sub(r"[^a-z0-9\s]+", " ", clean)
    return re.sub(r"\s+", " ", clean).strip()


def _extract_acronym_parens(text: str) -> List[str]:
    return re.findall(r"\(([A-Z][A-Z0-9-]{1,10})\)", str(text or ""))


def _cosine_similarity(v1: Sequence[float], v2: Sequence[float]) -> float:
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    dot = 0.0
    n1 = 0.0
    n2 = 0.0
    for a, b in zip(v1, v2):
        dot += float(a) * float(b)
        n1 += float(a) * float(a)
        n2 += float(b) * float(b)
    denom = math.sqrt(n1) * math.sqrt(n2)
    return float(dot / denom) if denom > 1e-9 else 0.0


def _text_shingles(text: str, k: int = 4) -> Set[str]:
    words = _fold_ascii(str(text or "")).lower().split()
    if len(words) < k:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}


def _shingle_overlap_ratio(text_a: str, text_b: str) -> float:
    sa = _text_shingles(text_a)
    sb = _text_shingles(text_b)
    if not sa or not sb:
        return 0.0
    inter = len(sa & sb)
    return float(inter / max(1, min(len(sa), len(sb))))


def classify_slice_role(
    *,
    doc_id: str,
    display_name: str,
    section_title: str,
    content: str = "",
) -> SliceRole:
    """Classify a document slice by pedagogical function: skeleton, deep_theory, or practice."""
    combined_meta = f"{display_name} {section_title}"
    low_doc = str(doc_id or "").lower()

    if _PRACTICE_TITLE_RE.search(combined_meta):
        return "practice"
    practice_hits = len(_PRACTICE_BODY_ITEM_RE.findall(content or ""))
    if practice_hits >= 2 and len((content or "").split()) < 650:
        return "practice"

    if low_doc.endswith(".ppt") or low_doc.endswith(".pptx") or _SKELETON_HINT_RE.search(combined_meta):
        return "skeleton"

    lines = [ln.strip() for ln in str(content or "").splitlines() if ln.strip()]
    if lines:
        bullet_lines = sum(1 for ln in lines if ln.startswith(("-", "*", "•", "▪")))
        word_count = len((content or "").split())
        if bullet_lines / max(1, len(lines)) >= 0.45 and word_count < 260:
            return "skeleton"

    return "deep_theory"


def _strip_json_fences(raw: str) -> str:
    cleaned = str(raw or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


class CourseSyllabusBuilder:
    """Builds, incrementally updates, and synthesizes a Course's 1-topic = 1-section Syllabus."""

    def __init__(self, *, vector_store: Any, graph_store: Any, llm_service: Any = None):
        self.vector_store = vector_store
        self.graph_store = graph_store
        self.llm_service = llm_service
        self._emb_cache: Dict[Tuple[str, str, int], List[float]] = {}

    @staticmethod
    def _split_list(raw: Any) -> List[str]:
        if not raw:
            return []
        if isinstance(raw, (list, tuple, set)):
            items = [str(x).strip() for x in raw if str(x).strip()]
        else:
            items = [x.strip() for x in str(raw).split(",") if x.strip()]
        return list(dict.fromkeys(items))

    def _get_store_cache_ns(self) -> str:
        return str(getattr(self.vector_store, "local_data_dir", "") or id(self.vector_store))

    def _embed_slices_batch(self, items: List[Tuple[Tuple[str, str, str, str], str]]) -> Dict[Tuple[str, str, str, str], List[float]]:
        """Batch-embed uncached slices via vector_store.embeddings when available."""
        out: Dict[Tuple[str, str, str, str], List[float]] = {}
        missing: List[Tuple[Tuple[str, str, str, str], str]] = []
        for ck, txt in items:
            if ck in _GLOBAL_SLICE_EMB_CACHE:
                out[ck] = _GLOBAL_SLICE_EMB_CACHE[ck]
            else:
                missing.append((ck, txt))

        if not missing:
            return out

        embed_obj = getattr(self.vector_store, "embeddings", None)
        batch_fn = getattr(embed_obj, "embed_documents", None) if embed_obj is not None else None
        if callable(batch_fn):
            try:
                vecs = list(batch_fn([txt for _, txt in missing]) or [])
                if len(vecs) == len(missing):
                    for (ck, _), raw_v in zip(missing, vecs):
                        vec = list(raw_v or [])
                        if vec:
                            if len(_GLOBAL_SLICE_EMB_CACHE) >= _GLOBAL_SLICE_EMB_CACHE_MAX:
                                _GLOBAL_SLICE_EMB_CACHE.pop(next(iter(_GLOBAL_SLICE_EMB_CACHE)))
                            _GLOBAL_SLICE_EMB_CACHE[ck] = vec
                            out[ck] = vec
                    return out
            except Exception:
                pass

        embed_safe = getattr(self.vector_store, "_embed_query_safe", None)
        if callable(embed_safe):
            for ck, txt in missing:
                try:
                    vec = list(embed_safe(txt) or [])
                except Exception:
                    vec = []
                if vec:
                    if len(_GLOBAL_SLICE_EMB_CACHE) >= _GLOBAL_SLICE_EMB_CACHE_MAX:
                        _GLOBAL_SLICE_EMB_CACHE.pop(next(iter(_GLOBAL_SLICE_EMB_CACHE)))
                    _GLOBAL_SLICE_EMB_CACHE[ck] = vec
                    out[ck] = vec
        return out

    def _collect_course_slices(self, course: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Collect normalized section metadata across all documents inside a Course Workspace."""
        slices: List[Dict[str, Any]] = []
        pending_embs: List[Tuple[Tuple[str, str, str, str], str]] = []
        store_ns = self._get_store_cache_ns()
        docs = [d for d in (course.get("documents") or []) if isinstance(d, dict) and d.get("doc_id")]
        total_docs = max(1, len(docs))

        for doc_idx, doc in enumerate(docs):
            did = str(doc["doc_id"])
            disp = str(doc.get("display_name") or did).strip()

            toc_order: List[str] = []
            sec_to_chap: Dict[str, str] = {}
            if self.graph_store is not None and hasattr(self.graph_store, "get_table_of_contents"):
                try:
                    toc_map = self.graph_store.get_table_of_contents(did) or {}
                    if isinstance(toc_map, dict):
                        for ch_name, ch_secs in toc_map.items():
                            if isinstance(ch_secs, list):
                                for s in ch_secs:
                                    cs = str(s or "").strip()
                                    if cs:
                                        if cs not in toc_order:
                                            toc_order.append(cs)
                                        sec_to_chap[cs] = str(ch_name or "").strip()
                except Exception:
                    pass

            recs: List[Dict[str, Any]] = []
            if self.vector_store is not None and hasattr(self.vector_store, "get_section_exact"):
                try:
                    raw = self.vector_store.get_section_exact(did, "") or []
                    recs = [
                        r for r in raw
                        if isinstance(r, dict)
                        and (r.get("metadata") or {}).get("type", "section_anchor") != "curriculum_group"
                    ]
                except Exception:
                    recs = []

            by_sec_title: Dict[str, Dict[str, Any]] = {}
            for r in recs:
                meta = r.get("metadata") or {}
                sec_name = str(meta.get("section") or meta.get("Section") or "").strip()
                if sec_name and sec_name not in by_sec_title:
                    by_sec_title[sec_name] = r

            ordered_titles: List[str] = list(toc_order)
            for s_name in by_sec_title.keys():
                if s_name not in ordered_titles:
                    ordered_titles.append(s_name)

            toc_pos_map = {sn: idx for idx, sn in enumerate(ordered_titles)}
            distinct_seq_ids = {
                int(((rec or {}).get("metadata") or {}).get("seq_id", 0) or 0)
                for rec in by_sec_title.values()
            }
            # Preserve true chronological document sequence whenever distinct seq_ids exist
            if len(distinct_seq_ids) > 1:
                ordered_titles.sort(
                    key=lambda sn: (
                        int(((by_sec_title.get(sn) or {}).get("metadata") or {}).get("seq_id", toc_pos_map.get(sn, 0)) or 0),
                        toc_pos_map.get(sn, 0),
                    )
                )
            elif not toc_order:
                ordered_titles.sort(
                    key=lambda sn: int(((by_sec_title.get(sn) or {}).get("metadata") or {}).get("seq_id", 0) or 0)
                )

            n_secs = max(1, len(ordered_titles))
            for sec_idx, sec_title in enumerate(ordered_titles):
                rec = by_sec_title.get(sec_title) or {}
                meta = rec.get("metadata") or {}
                content = str(rec.get("page_content") or "").strip()
                chap = str(meta.get("Chapter") or meta.get("chapter") or sec_to_chap.get(sec_title) or "").strip()
                if not chap or re.match(r"^doc_[0-9a-f]{8}__", chap):
                    chap = disp
                main_ents = self._split_list(meta.get("main_entities") or meta.get("anchor_nodes"))
                core_topic = _strip_container_prefix(sec_title)
                if not main_ents:
                    # Extract acronym fallback (e.g. SVM, PCA, BFS) when entities aren't extracted yet
                    acronyms = _extract_acronym_parens(sec_title)
                    if acronyms:
                        main_ents = acronyms
                role = classify_slice_role(
                    doc_id=did,
                    display_name=disp,
                    section_title=sec_title,
                    content=content,
                )
                sig_text = f"{core_topic}. Entities: {', '.join(main_ents[:8])}. {content[:360]}".strip()
                sig_hash = hashlib.md5(sig_text.encode("utf-8")).hexdigest()[:12]
                ck = (store_ns, did, sec_title, sig_hash)
                pending_embs.append((ck, sig_text))

                resolved_seq = (
                    int(meta.get("seq_id", sec_idx) or 0)
                    if (len(distinct_seq_ids) > 1 and meta.get("seq_id") is not None)
                    else sec_idx
                )
                slices.append({
                    "doc_id": did,
                    "display_name": disp,
                    "doc_order": doc_idx,
                    "doc_count_in_course": total_docs,
                    "section": sec_title,
                    "core_topic": core_topic,
                    "norm_topic": _normalize_topic_text(sec_title),
                    "chapter": chap,
                    "role": role,
                    "seq_id": resolved_seq,
                    "rel_pos": float(sec_idx / n_secs),
                    "start_page": meta.get("start_page"),
                    "end_page": meta.get("end_page"),
                    "main_entities": main_ents,
                    "norm_entities": [_normalize_entity(e) for e in main_ents if _normalize_entity(e)],
                    "ingestion_status": str(meta.get("ingestion_status") or ("ready" if rec else "pending")),
                    "content_len": len(content),
                    "_emb_key": ck,
                    "embedding": [],
                    "has_record": bool(rec),
                })

        if pending_embs:
            emb_map = self._embed_slices_batch(pending_embs)
            for sl in slices:
                ck = sl.pop("_emb_key", None)
                if ck is not None:
                    sl["embedding"] = emb_map.get(ck, [])

        return slices

    def _entity_pair_similarity(self, a: Dict[str, Any], b: Dict[str, Any]) -> Tuple[float, bool]:
        """Compute entity match ratio (supports EN/VN & acronym equivalence) plus sibling conflict flag."""
        raw_a = a.get("main_entities") or []
        raw_b = b.get("main_entities") or []
        if not raw_a or not raw_b:
            return 0.0, False

        norm_set_a = {_normalize_entity(x) for x in raw_a if _normalize_entity(x)}
        norm_set_b = {_normalize_entity(x) for x in raw_b if _normalize_entity(x)}

        matched_a = 0
        for ea in raw_a:
            na = _normalize_entity(ea)
            if any(
                (na and na == _normalize_entity(eb)) or is_acronym_match(ea, eb) or is_acronym_match(eb, ea)
                for eb in raw_b
            ):
                matched_a += 1
                continue
            for eb in raw_b:
                nb = _normalize_entity(eb)
                if nb in norm_set_a:
                    continue
                if has_sibling_contrast(ea, eb):
                    # Explicitly block contrasting entity pairs on primary topic entities
                    if ea == raw_a[0] or eb == raw_b[0]:
                        return 0.0, True
                    continue

        denom = max(1, min(len(raw_a), len(raw_b)))
        return min(1.0, matched_a / denom), False

    def _pair_alignment_score(self, a: Dict[str, Any], b: Dict[str, Any]) -> float:
        """Return alignment score in [0, 1] or 0.0 when blocked (same file or contrasting sibling)."""
        if a["doc_id"] == b["doc_id"]:
            return 0.0

        core_a = a["core_topic"]
        core_b = b["core_topic"]
        if _BOILERPLATE_TOPIC_RE.match(core_a) or _BOILERPLATE_TOPIC_RE.match(core_b):
            return 0.0
        if has_sibling_contrast(core_a, core_b):
            return 0.0

        norm_a = a["norm_topic"]
        norm_b = b["norm_topic"]
        ent_sim, ent_conflict = self._entity_pair_similarity(a, b)
        if ent_conflict:
            return 0.0

        emb_sim = _cosine_similarity(a.get("embedding") or [], b.get("embedding") or [])

        # Acronym / exact normalized title match (e.g. "SVM" vs "Support Vector Machine")
        if norm_a and norm_a == norm_b:
            return max(0.96, emb_sim)
        if is_acronym_match(core_a, core_b) or is_acronym_match(core_b, core_a):
            if emb_sim == 0.0 or emb_sim >= 0.35:
                return max(0.92, emb_sim)

        # Also check acronyms inside parentheses vs full topic words
        ac_a = {ac.lower() for ac in _extract_acronym_parens(a["section"])}
        ac_b = {ac.lower() for ac in _extract_acronym_parens(b["section"])}
        if ac_a and ac_b and (ac_a & ac_b):
            return max(0.90, emb_sim)
        for ac in ac_a:
            if is_acronym_match(ac, core_b):
                return max(0.90, emb_sim)
        for ac in ac_b:
            if is_acronym_match(ac, core_a):
                return max(0.90, emb_sim)

        # Title token Jaccard (helps short topic names cleanly)
        toks_a = set(norm_a.split())
        toks_b = set(norm_b.split())
        title_jaccard = (len(toks_a & toks_b) / len(toks_a | toks_b)) if (toks_a and toks_b) else 0.0
        if title_jaccard >= 0.65 and emb_sim >= 0.45:
            return min(1.0, 0.5 * title_jaccard + 0.5 * emb_sim)

        # Practice / cross-role compound title head match (e.g. "3.2 Attention — Variance Proof Drill" -> "3.2 Attention")
        is_practice_pair = (a["role"] == "practice") ^ (b["role"] == "practice")
        if a["role"] != b["role"]:
            head_a = _extract_head_topic(a["section"])
            head_b = _extract_head_topic(b["section"])
            head_match = (
                (bool(head_a) and len(head_a) >= 3 and head_a == norm_b and not _BOILERPLATE_TOPIC_RE.match(head_a))
                or (bool(head_b) and len(head_b) >= 3 and head_b == norm_a and not _BOILERPLATE_TOPIC_RE.match(head_b))
            )
            if head_match and (ent_sim >= 0.45 or emb_sim >= 0.45):
                return 0.97 if ent_sim >= 0.50 else max(0.95, min(0.96, emb_sim))

        # Practice slice attachment slightly looser when core entity matches theory/slide slice
        min_ent_emb = 0.52 if (is_practice_pair and title_jaccard >= 0.15) else (0.66 if is_practice_pair else (0.58 if title_jaccard >= 0.20 else 0.72))
        if ent_sim >= 0.50 and emb_sim >= min_ent_emb:
            return min(1.0, 0.45 * ent_sim + 0.55 * emb_sim)

        # Strong bilingual dense embedding similarity (e.g. "Hồi quy tuyến tính" vs "Linear Regression")
        if emb_sim >= 0.76:
            return min(0.94, emb_sim)

        # Pure offline structural test without dense embedder but clear shared primary entities
        if not (a.get("embedding") and b.get("embedding")) and ent_sim >= 0.66:
            return 0.75 * ent_sim

        return 0.0

    def _cluster_slices(self, slices: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
        """Cluster cross-file slices while keeping at most one non-practice slice per source file."""
        n = len(slices)
        if n == 0:
            return []

        edges: List[Tuple[float, int, int]] = []
        for i in range(n):
            for j in range(i + 1, n):
                score = self._pair_alignment_score(slices[i], slices[j])
                if score > 0.0:
                    edges.append((score, i, j))
        edges.sort(reverse=True)

        parent = list(range(n))
        cluster_docs: List[Set[str]] = [{slices[i]["doc_id"]} for i in range(n)]

        def _find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for _score, i, j in edges:
            ri = _find(i)
            rj = _find(j)
            if ri == rj:
                continue
            # Never merge two sections from the same source document
            if cluster_docs[ri] & cluster_docs[rj]:
                continue
            # Double check sibling contrast across EVERY member of both clusters
            members_i = [k for k in range(n) if _find(k) == ri]
            members_j = [k for k in range(n) if _find(k) == rj]
            conflict = False
            for mi in members_i:
                for mj in members_j:
                    if has_sibling_contrast(slices[mi]["core_topic"], slices[mj]["core_topic"]):
                        conflict = True
                        break
                    _, e_conf = self._entity_pair_similarity(slices[mi], slices[mj])
                    if e_conf:
                        conflict = True
                        break
                if conflict:
                    break
            if conflict:
                continue
            parent[rj] = ri
            cluster_docs[ri].update(cluster_docs[rj])

        groups_map: Dict[int, List[Dict[str, Any]]] = {}
        for idx in range(n):
            root = _find(idx)
            groups_map.setdefault(root, []).append(slices[idx])

        role_rank = {"skeleton": 0, "deep_theory": 1, "practice": 2}
        clusters = list(groups_map.values())
        for c in clusters:
            c.sort(key=lambda s: (role_rank.get(s["role"], 1), s["doc_order"], s["seq_id"]))
        return clusters

    @staticmethod
    def _pick_cluster_title_and_chapter(cluster: List[Dict[str, Any]]) -> Tuple[str, str]:
        """Pick the cleanest authoritative title & chapter from constituent slices."""
        # Prefer deep_theory > skeleton > practice, and clean core topic without file prefixes
        ranked = sorted(
            cluster,
            key=lambda s: (
                0 if s["role"] == "deep_theory" else (1 if s["role"] == "skeleton" else 2),
                -len(_strip_container_prefix(s["section"])),
                s["doc_order"],
            ),
        )
        best = ranked[0]
        title = _strip_container_prefix(best["section"]) or best["section"]
        # Pick non-empty chapter preferring deep_theory or skeleton
        chap = ""
        for s in ranked:
            if s.get("chapter"):
                chap = s["chapter"]
                break
        return title, chap

    def _topological_sort_clusters(self, units: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Order unified units using Kahn's topological sort on PREREQUISITE_OF edges."""
        n = len(units)
        if n <= 1:
            return units

        # Collect PREREQUISITE_OF pairs (src_norm, dst_norm) from graph_store
        prereq_pairs: List[Tuple[str, str]] = []
        if self.graph_store is not None and hasattr(self.graph_store, "_edges_store"):
            try:
                concepts_map = (
                    self.graph_store._concepts_store()
                    if hasattr(self.graph_store, "_concepts_store")
                    else {}
                )
                for e in (self.graph_store._edges_store() or []):
                    if not isinstance(e, dict) or e.get("relation") != "PREREQUISITE_OF":
                        continue
                    raw_src = str(e.get("source") or "").strip()
                    raw_tgt = str(e.get("target") or "").strip()
                    src_c = concepts_map.get(raw_src) or {}
                    tgt_c = concepts_map.get(raw_tgt) or {}
                    src_names = {
                        _normalize_entity(x)
                        for x in [raw_src, src_c.get("canonical_name"), src_c.get("display_label"), *(src_c.get("aliases") or [])]
                        if _normalize_entity(str(x or ""))
                    }
                    tgt_names = {
                        _normalize_entity(x)
                        for x in [raw_tgt, tgt_c.get("canonical_name"), tgt_c.get("display_label"), *(tgt_c.get("aliases") or [])]
                        if _normalize_entity(str(x or ""))
                    }
                    for sn in src_names:
                        for tn in tgt_names:
                            if sn != tn:
                                prereq_pairs.append((sn, tn))
            except Exception:
                prereq_pairs = []

        # Also query Neo4j batch prerequisites when remote driver is active
        if self.graph_store is not None and hasattr(self.graph_store, "get_batch_prerequisites"):
            all_ents = [
                e for u in units for s in (u.get("source_slices") or []) for e in (s.get("main_entities") or [])
            ]
            if all_ents:
                try:
                    batch = self.graph_store.get_batch_prerequisites(all_ents)
                    for target_ent, info in (batch or {}).items():
                        tn = _normalize_entity(target_ent)
                        for p in (info.get("learned") or []) + (info.get("unlearned") or []):
                            pn = _normalize_entity(p)
                            if pn and tn and pn != tn:
                                prereq_pairs.append((pn, tn))
                except Exception:
                    pass

        unit_ent_sets: List[Set[str]] = []
        for u in units:
            ents = set()
            for s in u.get("source_slices") or []:
                for e in s.get("main_entities") or []:
                    ne = _normalize_entity(e)
                    if ne:
                        ents.add(ne)
            unit_ent_sets.append(ents)

        adj: List[Set[int]] = [set() for _ in range(n)]
        indeg: List[int] = [0] * n

        def _is_reachable(src: int, target: int) -> bool:
            if src == target:
                return True
            seen: Set[int] = {src}
            stack: List[int] = [src]
            while stack:
                cur = stack.pop()
                for nxt in adj[cur]:
                    if nxt == target:
                        return True
                    if nxt not in seen:
                        seen.add(nxt)
                        stack.append(nxt)
            return False

        # 1. Preserve intra-document authorial monotonicity first: never scramble sections inside the same file
        unit_doc_ids: List[Set[str]] = []
        by_doc: Dict[str, List[Tuple[int, float, int]]] = {}
        for idx in range(n):
            slices = units[idx].get("_raw_slices") or units[idx].get("source_slices") or []
            d_ids: Set[str] = set()
            for s in slices:
                did = str(s.get("doc_id") or "").strip()
                if not did:
                    continue
                d_ids.add(did)
                seq_v = int(s.get("seq_id", idx) if s.get("seq_id") is not None else idx)
                rel_v = float(s.get("rel_pos", 0.0) or 0.0)
                by_doc.setdefault(did, []).append((seq_v, rel_v, idx))
            unit_doc_ids.append(d_ids)

        for entries in by_doc.values():
            entries.sort(key=lambda x: (x[0], x[1], x[2]))
            for k in range(len(entries) - 1):
                u_prev = entries[k][2]
                u_next = entries[k + 1][2]
                if u_prev != u_next and u_next not in adj[u_prev] and not _is_reachable(u_next, u_prev):
                    adj[u_prev].add(u_next)
                    indeg[u_next] += 1

        # 2. Apply cross-document PREREQUISITE_OF edges only between units from disjoint documents (cycle-safe)
        if prereq_pairs:
            prereq_set = set(prereq_pairs)
            for i in range(n):
                for j in range(n):
                    if i == j or not unit_ent_sets[i] or not unit_ent_sets[j]:
                        continue
                    # Never let noisy concept edges override authorial ordering inside the same document
                    if unit_doc_ids[i] and unit_doc_ids[j] and not unit_doc_ids[i].isdisjoint(unit_doc_ids[j]):
                        continue
                    linked = any(
                        (ei, ej) in prereq_set
                        for ei in unit_ent_sets[i]
                        for ej in unit_ent_sets[j]
                    )
                    if linked and j not in adj[i] and not _is_reachable(j, i):
                        adj[i].add(j)
                        indeg[j] += 1

        # Tie-breaker priority: attachment doc_order, earliest-doc rel_pos & seq_id, then cluster idx & unit_id
        def _priority_key(idx: int) -> Tuple[int, float, int, int, str]:
            slices = units[idx].get("_raw_slices") or units[idx].get("source_slices") or []
            if not slices:
                return (idx, 0.0, idx, idx, str(units[idx].get("unit_id") or ""))
            doc_orders = [
                (int(s["doc_order"]) if s.get("doc_order") is not None else idx, s)
                for s in slices
            ]
            min_doc_order = min(do for do, _ in doc_orders)
            earliest_slices = [s for do, s in doc_orders if do == min_doc_order]
            min_rel = min(float(s.get("rel_pos", 0.0) or 0.0) for s in earliest_slices)
            min_seq = min(int(s.get("seq_id", 0) or 0) for s in earliest_slices)
            return (min_doc_order, min_rel, min_seq, idx, str(units[idx].get("unit_id") or ""))

        heap: List[Tuple[Tuple[int, float, int, int, str], int]] = []
        for i in range(n):
            if indeg[i] == 0:
                heapq.heappush(heap, (_priority_key(i), i))

        ordered_idx: List[int] = []
        visited: Set[int] = set()
        while len(ordered_idx) < n:
            if not heap:
                # Cycle breaker: pick lowest-indegree remaining node
                rem = min(
                    (i for i in range(n) if i not in visited),
                    key=lambda x: (indeg[x], _priority_key(x)),
                )
                heapq.heappush(heap, (_priority_key(rem), rem))
            _, u_idx = heapq.heappop(heap)
            if u_idx in visited:
                continue
            visited.add(u_idx)
            ordered_idx.append(u_idx)
            for nxt in sorted(adj[u_idx]):
                indeg[nxt] -= 1
                if indeg[nxt] <= 0 and nxt not in visited:
                    heapq.heappush(heap, (_priority_key(nxt), nxt))

        return [units[i] for i in ordered_idx]

    def _unit_has_handover_or_session(
        self,
        course_id: str,
        user_id: str,
        unit_title: str,
        slice_keys: List[Tuple[str, str]],
    ) -> bool:
        if self.graph_store is None:
            return False
        virtual_doc = f"course::{course_id}"
        checks = [(virtual_doc, unit_title), *slice_keys]
        if hasattr(self.graph_store, "list_section_handovers"):
            try:
                for doc_k, sec_k in checks:
                    hos = self.graph_store.list_section_handovers(user_id, doc_k) or []
                    if any(isinstance(h, dict) and str(h.get("from_section") or "") == sec_k for h in hos):
                        return True
            except Exception:
                pass
        if hasattr(self.graph_store, "list_lesson_sessions"):
            try:
                for doc_k, sec_k in checks:
                    sess = self.graph_store.list_lesson_sessions(user_id, doc_k) or []
                    if any(
                        isinstance(s, dict)
                        and str(s.get("section") or "") == sec_k
                        and str(s.get("status") or "").upper() == "COMPLETED"
                        for s in sess
                    ):
                        return True
            except Exception:
                pass
        return False

    def _polish_units_with_fast_llm(self, course_title: str, units: List[Dict[str, Any]]) -> None:
        """Optionally refine titles/chapters of untaught units via fast_llm; offline safe fallback."""
        fast_llm = getattr(self.llm_service, "fast_llm", None) if self.llm_service is not None else None
        if fast_llm is None or not units:
            return
        editable = [
            {
                "unit_id": u["unit_id"],
                "chapter": u.get("chapter") or "",
                "title": u["title"],
                "sources": [f"{s['display_name']}: {s['section']} ({s['role']})" for s in u["source_slices"]],
            }
            for u in units
            if not u.get("_locked_title")
        ]
        if not editable:
            return
        prompt = (
            f"Course: {course_title}\n"
            "Normalize and polish ONLY the chapter name and concise unified section title for each study unit below.\n"
            "Do NOT merge or drop any unit_id. Return ONLY valid JSON list: "
            '[{"unit_id":"...","chapter":"...","title":"..."}]\n\n'
            + json.dumps(editable[:25], ensure_ascii=False)
        )
        try:
            resp = fast_llm.invoke([("human", prompt)])
            raw_text = coerce_text_content(resp)
            parsed = json.loads(_strip_json_fences(raw_text))
            if isinstance(parsed, list):
                by_id = {
                    str(item.get("unit_id") or ""): item
                    for item in parsed
                    if isinstance(item, dict) and item.get("unit_id")
                }
                for u in units:
                    if u.get("_locked_title"):
                        continue
                    upd = by_id.get(u["unit_id"])
                    if upd:
                        if str(upd.get("title") or "").strip():
                            u["title"] = str(upd["title"]).strip()
                        if str(upd.get("chapter") or "").strip():
                            u["chapter"] = str(upd["chapter"]).strip()
        except Exception as exc:
            print(f"[SyllabusMerger] LLM polish fallback: {exc}")

    def build_or_update_syllabus(
        self,
        course: Dict[str, Any],
        *,
        user_id: str = "guest_01",
        polish_with_llm: bool = False,
    ) -> Dict[str, Any]:
        """Compute (or non-destructively increment) a Course's 1-topic = 1-section Unified Syllabus."""
        cid = str(course.get("course_id") or "").strip()
        course_title = str(course.get("title") or "Môn học").strip()
        existing = self.graph_store.get_course_syllabus(cid) if (cid and hasattr(self.graph_store, "get_course_syllabus")) else None
        existing_units = list((existing or {}).get("units") or [])

        # Index previous slice memberships for stable non-destructive reconciliation
        slice_to_existing: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for eu in existing_units:
            if not isinstance(eu, dict):
                continue
            for es in eu.get("source_slices") or []:
                if isinstance(es, dict) and es.get("doc_id") and es.get("section"):
                    slice_to_existing[(str(es["doc_id"]), str(es["section"]))] = eu

        raw_slices = self._collect_course_slices(course)
        clusters = self._cluster_slices(raw_slices)

        used_titles: Set[str] = set()
        claimed_unit_ids: Set[str] = set()
        reconciled_units: List[Dict[str, Any]] = []

        for cluster in clusters:
            matched_eu: Optional[Dict[str, Any]] = None
            for s in cluster:
                eu = slice_to_existing.get((s["doc_id"], s["section"]))
                if eu and str(eu.get("unit_id") or "") not in claimed_unit_ids:
                    matched_eu = eu
                    break

            phase1_title, phase1_chap = self._pick_cluster_title_and_chapter(cluster)
            if matched_eu is not None:
                unit_id = str(matched_eu["unit_id"])
                claimed_unit_ids.add(unit_id)
                prev_title = str(matched_eu.get("title") or phase1_title).strip()
                prev_chap = str(matched_eu.get("chapter") or phase1_chap).strip()
                prev_keys = {
                    (str(ps.get("doc_id") or ""), str(ps.get("section") or ""))
                    for ps in (matched_eu.get("source_slices") or [])
                    if isinstance(ps, dict)
                }
                cur_keys = {(str(s.get("doc_id") or ""), str(s.get("section") or "")) for s in cluster}
                prev_supp = {
                    (str(ps.get("doc_id") or ""), str(ps.get("section") or "")): bool(ps.get("is_supplementary_new"))
                    for ps in (matched_eu.get("source_slices") or [])
                    if isinstance(ps, dict)
                }
                already_completed = self._unit_has_handover_or_session(
                    cid,
                    user_id,
                    prev_title,
                    list(prev_keys),
                )
                if already_completed or (cur_keys == prev_keys and matched_eu.get("title")):
                    base_title = prev_title
                    base_chap = prev_chap
                else:
                    base_title = phase1_title
                    base_chap = phase1_chap
            else:
                unit_id = f"unit_{uuid.uuid4().hex[:8]}"
                base_title = phase1_title
                base_chap = phase1_chap
                prev_keys = set()
                prev_supp = {}
                already_completed = False

            # Keep titles unique across units inside a course so section keys never collide
            final_title = base_title
            if final_title in used_titles:
                suffix = cluster[0]["display_name"]
                candidate = f"{base_title} ({suffix})"
                idx_dup = 2
                while candidate in used_titles:
                    candidate = f"{base_title} ({idx_dup})"
                    idx_dup += 1
                final_title = candidate
            used_titles.add(final_title)

            source_slices: List[Dict[str, Any]] = []
            for s in cluster:
                skey = (s["doc_id"], s["section"])
                is_new_slice = bool(matched_eu is not None and skey not in prev_keys)
                sup_flag = (is_new_slice and already_completed) or bool(prev_supp.get(skey))
                source_slices.append({
                    "doc_id": s["doc_id"],
                    "display_name": s["display_name"],
                    "section": s["section"],
                    "role": s["role"],
                    "doc_order": s["doc_order"],
                    "seq_id": s["seq_id"],
                    "rel_pos": s["rel_pos"],
                    "start_page": s.get("start_page"),
                    "end_page": s.get("end_page"),
                    "main_entities": s.get("main_entities") or [],
                    "ingestion_status": str(s.get("ingestion_status") or "ready"),
                    "is_supplementary_new": sup_flag,
                })

            reconciled_units.append({
                "unit_id": unit_id,
                "title": final_title,
                "chapter": base_chap or course_title,
                "source_slices": source_slices,
                "has_new_supplement": any(bool(sl["is_supplementary_new"]) for sl in source_slices),
                "_locked_title": bool(already_completed),
                "_raw_slices": cluster,
            })

        ordered_units = self._topological_sort_clusters(reconciled_units)

        sig_src = json.dumps(
            [
                [u["unit_id"], sorted([f"{s['doc_id']}::{s['section']}" for s in u["source_slices"]])]
                for u in ordered_units
            ],
            ensure_ascii=False,
        )
        fingerprint = hashlib.md5(sig_src.encode("utf-8")).hexdigest()[:12]
        prev_fp = str((existing or {}).get("polished_fingerprint") or "")

        if polish_with_llm and fingerprint != prev_fp:
            self._polish_units_with_fast_llm(course_title, ordered_units)
            polished_fp = fingerprint
        else:
            polished_fp = prev_fp if (existing and prev_fp == fingerprint) else ""

        fallback_chaps: Set[str] = {course_title.strip().lower()}
        for d in (course.get("documents") or []):
            if not isinstance(d, dict):
                continue
            dn = str(d.get("display_name") or "").strip().lower()
            if dn:
                fallback_chaps.add(dn)
            raw_did = str(d.get("doc_id") or "")
            stem = re.sub(r"^doc_[0-9a-f]{8}__", "", raw_did)
            stem = re.sub(r"\.[a-z0-9]{1,5}$", "", stem, flags=re.IGNORECASE)
            stem = re.sub(r"[_\-]+", " ", stem).strip().lower()
            if stem:
                fallback_chaps.add(stem)

        toc: Dict[str, List[str]] = {}
        clean_units: List[Dict[str, Any]] = []
        last_chap = ""
        for idx, u in enumerate(ordered_units):
            u.pop("_locked_title", None)
            u.pop("_raw_slices", None)
            u["seq_id"] = idx
            chap = str(u.get("chapter") or course_title).strip() or course_title
            if chap.lower() in fallback_chaps and chap in toc and last_chap and last_chap != chap:
                raw_primary_sec = str((u.get("source_slices") or [{}])[0].get("section") or "").strip()
                chap = raw_primary_sec or u["title"]
                u["chapter"] = chap
            toc.setdefault(chap, []).append(u["title"])
            last_chap = chap
            clean_units.append(u)

        syllabus_obj = {
            "course_id": cid,
            "virtual_file_name": f"course::{cid}",
            "version": 2,
            "fingerprint": fingerprint,
            "polished_fingerprint": polished_fp,
            "table_of_contents": toc,
            "units": clean_units,
            "updated_at": int(time.time() * 1000),
        }
        if cid and self.graph_store is not None and hasattr(self.graph_store, "save_course_syllabus"):
            try:
                self.graph_store.save_course_syllabus(cid, syllabus_obj)
            except Exception:
                pass
        return syllabus_obj

    @staticmethod
    def extract_ordered_chapters(syllabus: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Extract ordered chapter descriptors from a Unified Syllabus for Milestone alignment."""
        if not isinstance(syllabus, dict):
            return []
        toc = syllabus.get("table_of_contents")
        units = [u for u in (syllabus.get("units") or []) if isinstance(u, dict)]
        units_by_title: Dict[str, Dict[str, Any]] = {
            str(u.get("title") or "").strip(): u
            for u in units
            if str(u.get("title") or "").strip()
        }

        ordered_chapters: List[Dict[str, Any]] = []
        seen_chapters: Dict[str, Dict[str, Any]] = {}

        if isinstance(toc, dict) and toc:
            for raw_chap, raw_secs in toc.items():
                chap_name = str(raw_chap or "").strip() or "Chương tổng quan"
                sec_list = [str(s).strip() for s in (raw_secs or []) if str(s).strip()] if isinstance(raw_secs, list) else []
                entry = seen_chapters.get(chap_name)
                if entry is None:
                    entry = {
                        "chapter": chap_name,
                        "sections": [],
                        "unit_ids": [],
                        "doc_ids": [],
                        "units": [],
                    }
                    seen_chapters[chap_name] = entry
                    ordered_chapters.append(entry)
                for sec in sec_list:
                    if sec not in entry["sections"]:
                        entry["sections"].append(sec)
                    u = units_by_title.get(sec)
                    if u is not None:
                        uid = str(u.get("unit_id") or "").strip()
                        if uid and uid not in entry["unit_ids"]:
                            entry["unit_ids"].append(uid)
                        if u not in entry["units"]:
                            entry["units"].append(u)
                        for sl in (u.get("source_slices") or []):
                            if isinstance(sl, dict):
                                did = str(sl.get("doc_id") or "").strip()
                                if did and did not in entry["doc_ids"]:
                                    entry["doc_ids"].append(did)

        # Include any units whose chapter wasn't listed in TOC
        for u in units:
            chap_name = str(u.get("chapter") or "").strip() or "Chương tổng quan"
            sec_title = str(u.get("title") or "").strip()
            entry = seen_chapters.get(chap_name)
            if entry is None:
                entry = {
                    "chapter": chap_name,
                    "sections": [],
                    "unit_ids": [],
                    "doc_ids": [],
                    "units": [],
                }
                seen_chapters[chap_name] = entry
                ordered_chapters.append(entry)
            if sec_title and sec_title not in entry["sections"]:
                entry["sections"].append(sec_title)
            uid = str(u.get("unit_id") or "").strip()
            if uid and uid not in entry["unit_ids"]:
                entry["unit_ids"].append(uid)
            if u not in entry["units"]:
                entry["units"].append(u)
            for sl in (u.get("source_slices") or []):
                if isinstance(sl, dict):
                    did = str(sl.get("doc_id") or "").strip()
                    if did and did not in entry["doc_ids"]:
                        entry["doc_ids"].append(did)

        return ordered_chapters

    @staticmethod
    def _dedupe_slice_paragraphs(slice_items: List[Dict[str, Any]]) -> Tuple[str, float]:
        """Deduplicate overlapping paragraphs across multi-file slices using 4-word shingle Jaccard."""
        kept_blocks: List[str] = []
        kept_paras: List[str] = []
        total_paras = 0
        deduped_paras = 0

        sample_text = " ".join(str(sl.get("page_content") or "")[:300] for sl in slice_items)
        is_vi = has_vietnamese_diacritics(sample_text)
        role_headers = (
            {
                "skeleton": "SƯỜN Ý BÀI GIẢNG",
                "deep_theory": "LÝ THUYẾT CHUYÊN SÂU & CHỨNG MINH",
                "practice": "BÀI TẬP & THỰC HÀNH",
            }
            if is_vi
            else {
                "skeleton": "LECTURE OUTLINE",
                "deep_theory": "DEEP THEORY & PROOFS",
                "practice": "EXERCISES & PRACTICE",
            }
        )
        page_prefix = "Tr." if is_vi else "p."
        fallback_role = "TÀI LIỆU" if is_vi else "SOURCE"

        for sl in slice_items:
            raw_text = str(sl.get("page_content") or "").strip()
            if not raw_text:
                continue
            paragraphs = [p.strip() for p in re.split(r"\n{2,}", raw_text) if p.strip()]
            slice_kept: List[str] = []
            for p in paragraphs:
                total_paras += 1
                is_dup = False
                for prev in kept_paras:
                    ov = _shingle_overlap_ratio(p, prev)
                    if ov >= 0.72 and len(p) <= int(len(prev) * 1.25):
                        is_dup = True
                        break
                if is_dup:
                    deduped_paras += 1
                else:
                    kept_paras.append(p)
                    slice_kept.append(p)
            if slice_kept:
                pages_tag = ""
                if sl.get("start_page") is not None:
                    pages_tag = (
                        f" · {page_prefix}{sl['start_page']}-{sl['end_page']}"
                        if sl.get("end_page") and sl["end_page"] != sl["start_page"]
                        else f" · {page_prefix}{sl['start_page']}"
                    )
                hdr = f"[{role_headers.get(sl['role'], fallback_role)} — {sl['display_name']}{pages_tag}]"
                kept_blocks.append(f"{hdr}\n" + "\n\n".join(slice_kept))

        dedup_ratio = float(deduped_paras / total_paras) if total_paras > 0 else 0.0
        return "\n\n---\n\n".join(kept_blocks), dedup_ratio

    @staticmethod
    def _synthesize_role_beats(
        unit_title: str,
        loaded_slices: List[Dict[str, Any]],
        macro_context: str,
    ) -> List[Dict[str, Any]]:
        """Synthesize 2-4 cohesive Socratic teaching beats respecting source roles."""
        if len(loaded_slices) == 1:
            sl = loaded_slices[0]
            stored_beats = sl.get("teaching_beats") or []
            beats = (
                list(stored_beats)
                if stored_beats
                else fallback_slice_markdown_beats(
                    sl.get("page_content") or macro_context,
                    start_page=sl.get("start_page"),
                    end_page=sl.get("end_page"),
                )
            )
            for b in beats:
                if isinstance(b, dict):
                    b.setdefault("source_file", sl["doc_id"])
                    b.setdefault("source_label", sl["display_name"])
            return beats[:4]

        skeletons = [s for s in loaded_slices if s["role"] == "skeleton" and s.get("page_content")]
        theories = [s for s in loaded_slices if s["role"] == "deep_theory" and s.get("page_content")]
        practices = [s for s in loaded_slices if s["role"] == "practice" and s.get("page_content")]

        beats: List[Dict[str, Any]] = []

        # Beat 1: Core intuition / outline from skeleton (fallback to opening of theory)
        lead = skeletons[0] if skeletons else (theories[0] if theories else loaded_slices[0])
        beats.append({
            "beat_id": "beat_1_overview",
            "title": f"Bức tranh tổng quan: {unit_title}",
            "archetype": "intuition",
            "role": lead["role"],
            "source_file": lead["doc_id"],
            "source_label": lead["display_name"],
            "start_page": lead.get("start_page"),
            "end_page": lead.get("end_page"),
            "markdown": str(lead.get("page_content") or "")[:3600],
            "required_agents": ["concept"],
        })

        # Beat 2-3: Deep theory / proofs / visual diagrams
        for t_idx, th in enumerate(theories[:2], 2):
            th_beats = fallback_slice_markdown_beats(
                str(th.get("page_content") or ""),
                start_page=th.get("start_page"),
                end_page=th.get("end_page"),
            )
            chosen_md = (
                th_beats[0]["markdown"]
                if th_beats and isinstance(th_beats[0], dict)
                else str(th.get("page_content") or "")[:4000]
            )
            if len(theories) == 1 and len(th_beats) >= 2 and not practices:
                for sub_i, tb in enumerate(th_beats[:2], 2):
                    beats.append({
                        "beat_id": f"beat_{sub_i}_theory",
                        "title": tb.get("title") or f"Cơ chế & Chứng minh: {unit_title}",
                        "archetype": tb.get("archetype") or "derivation_proof",
                        "role": "deep_theory",
                        "source_file": th["doc_id"],
                        "source_label": th["display_name"],
                        "start_page": tb.get("start_page") or th.get("start_page"),
                        "end_page": tb.get("end_page") or th.get("end_page"),
                        "markdown": str(tb.get("markdown") or "")[:4000],
                        "required_agents": ["concept", "visual"],
                    })
            else:
                beats.append({
                    "beat_id": f"beat_{t_idx}_theory",
                    "title": (
                        f"Đào sâu lý thuyết & Hình minh họa ({th['display_name']})"
                        if th is not lead
                        else f"Chi tiết kỹ thuật & Ví dụ ({th['display_name']})"
                    ),
                    "archetype": "derivation_proof",
                    "role": "deep_theory",
                    "source_file": th["doc_id"],
                    "source_label": th["display_name"],
                    "start_page": th.get("start_page"),
                    "end_page": th.get("end_page"),
                    "markdown": chosen_md,
                    "required_agents": ["concept", "visual"],
                })

        # Final Beat: Practice & Socratic Synthesis
        if practices:
            pr = practices[0]
            beats.append({
                "beat_id": f"beat_{len(beats) + 1}_practice",
                "title": f"Thực hành & Kiểm chứng ({pr['display_name']})",
                "archetype": "worked_example",
                "role": "practice",
                "source_file": pr["doc_id"],
                "source_label": pr["display_name"],
                "start_page": pr.get("start_page"),
                "end_page": pr.get("end_page"),
                "markdown": str(pr.get("page_content") or "")[:3600],
                "required_agents": ["example", "grader"],
            })

        return beats[:4]

    def compose_unit_learning_material(
        self,
        course_id: str,
        unit: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Compose deduplicated, role-synthesized teaching material for one Unified Section."""
        slices = list(unit.get("source_slices") or [])
        role_rank = {"skeleton": 0, "deep_theory": 1, "practice": 2}
        sorted_slices = sorted(
            slices,
            key=lambda s: (
                role_rank.get(s.get("role", "deep_theory"), 1),
                int(s["doc_order"]) if s.get("doc_order") is not None else 0,
                int(s["seq_id"]) if s.get("seq_id") is not None else 0,
            ),
        )

        loaded: List[Dict[str, Any]] = []
        merged_entities: List[str] = []
        merged_anchors: List[str] = []
        merged_figures: List[Dict[str, Any]] = []
        merged_pages: List[Dict[str, Any]] = []
        merged_questions: List[str] = []
        merged_subsections: List[Dict[str, Any]] = []
        seen_figs: Set[Tuple[str, str]] = set()
        seen_pages: Set[Tuple[str, Any]] = set()

        for sl in sorted_slices:
            did = str(sl.get("doc_id") or "")
            sec = str(sl.get("section") or "")
            disp = str(sl.get("display_name") or did)
            rec: Dict[str, Any] = {}
            if self.vector_store is not None and hasattr(self.vector_store, "get_section_exact"):
                try:
                    raw = self.vector_store.get_section_exact(did, sec) or []
                    anchors_only = [
                        r for r in raw
                        if isinstance(r, dict)
                        and (r.get("metadata") or {}).get("type", "section_anchor") != "curriculum_group"
                    ]
                    if anchors_only:
                        rec = anchors_only[0]
                except Exception:
                    rec = {}
            meta = rec.get("metadata") or {}
            page_content = str(rec.get("page_content") or "").strip()

            ents = self._split_list(meta.get("main_entities") or sl.get("main_entities"))
            ancs = self._split_list(meta.get("anchor_nodes") or ents)
            for e in ents:
                if e not in merged_entities:
                    merged_entities.append(e)
            for a in ancs:
                if a not in merged_anchors:
                    merged_anchors.append(a)

            figs = parse_json_list(meta.get("visual_figures_json"))
            for fig in figs:
                if not isinstance(fig, dict):
                    continue
                fc = dict(fig)
                fc.setdefault("source_file", did)
                fc.setdefault("source_label", disp)
                fkey = (did, str(fc.get("figure_id") or fc.get("caption") or len(merged_figures)))
                if fkey not in seen_figs:
                    seen_figs.add(fkey)
                    merged_figures.append(fc)

            pages = parse_json_list(meta.get("page_images_json"))
            for pg in pages:
                if not isinstance(pg, dict):
                    continue
                pc = dict(pg)
                pc["source_file"] = did
                pc["source_label"] = disp
                pkey = (did, pc.get("page_number"))
                if pkey not in seen_pages:
                    seen_pages.add(pkey)
                    merged_pages.append(pc)

            parent_id = str(meta.get("parent_id") or "").strip()
            if parent_id and hasattr(self.vector_store, "get_section_questions"):
                try:
                    for q in (self.vector_store.get_section_questions(parent_id) or []):
                        if q and q not in merged_questions:
                            merged_questions.append(q)
                except Exception:
                    pass

            for sub in parse_json_list(meta.get("subsections_json")):
                if isinstance(sub, dict):
                    sc = dict(sub)
                    sc["source_file"] = did
                    sc["source_label"] = disp
                    merged_subsections.append(sc)

            loaded.append({
                "doc_id": did,
                "display_name": disp,
                "section": sec,
                "role": sl.get("role") or "deep_theory",
                "start_page": meta.get("start_page") or sl.get("start_page"),
                "end_page": meta.get("end_page") or sl.get("end_page"),
                "page_content": page_content,
                "teaching_beats": parse_json_list(meta.get("teaching_beats_json")),
            })

        macro_context, dedup_ratio = self._dedupe_slice_paragraphs(loaded)
        teaching_beats = self._synthesize_role_beats(str(unit.get("title") or ""), loaded, macro_context)

        start_pages = [s["start_page"] for s in loaded if s.get("start_page") is not None]
        end_pages = [s["end_page"] for s in loaded if s.get("end_page") is not None]

        return {
            "course_id": course_id,
            "unit_id": unit.get("unit_id"),
            "title": unit.get("title"),
            "chapter": unit.get("chapter"),
            "macro_context": macro_context,
            "dedup_ratio": dedup_ratio,
            "main_entities": merged_entities,
            "anchor_nodes": merged_anchors,
            "figures": merged_figures,
            "page_images": merged_pages,
            "questions": merged_questions,
            "subsections": merged_subsections,
            "teaching_beats": teaching_beats,
            "source_slices": sorted_slices,
            "start_page": min(start_pages) if start_pages else None,
            "end_page": max(end_pages) if end_pages else None,
            "primary_doc_id": (
                next((s["doc_id"] for s in loaded if s["role"] == "deep_theory"), "")
                or (loaded[0]["doc_id"] if loaded else "")
            ),
        }
