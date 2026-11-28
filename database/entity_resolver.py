"""Anchor Entity Resolution Engine.

Implements Method 1: Anchor-based clustering algorithm for entity deduplication,
multilingual alignment (EN/VN), Sibling Contrast Guard, and alias harmonization.
"""

import json
import math
import re
import unicodedata
from typing import Any, Dict, List, Optional, Set, Tuple

from core.schemas import Concept, ConceptExtract
from runtime.protocols import coerce_text_content


_SIBLING_ANTONYM_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("forward", "backward"),
    ("forward", "reverse"),
    ("local", "global"),
    ("pointwise", "uniform"),
    ("discrete", "continuous"),
    ("primal", "dual"),
    ("supervised", "unsupervised"),
    ("semi", "self"),
    ("convex", "nonconvex"),
    ("linear", "nonlinear"),
    ("parametric", "nonparametric"),
    ("deterministic", "stochastic"),
    ("batch", "stochastic"),
    ("batch", "minibatch"),
    ("online", "offline"),
    ("hard", "soft"),
    ("underfitting", "overfitting"),
    ("encoder", "decoder"),
    ("bfs", "dfs"),
    ("breadth", "depth"),
    ("mae", "mse"),
    ("ridge", "lasso"),
    ("left", "right"),
    ("upper", "lower"),
    ("inner", "outer"),
    ("max", "min"),
    ("maximum", "minimum"),
    ("positive", "negative"),
    ("explicit", "implicit"),
    ("synchronous", "asynchronous"),
    ("centralized", "decentralized"),
)

_GENERIC_TAIL_TOKENS: Set[str] = {
    "algorithm", "method", "theorem", "rule", "law", "function", "model",
    "concept", "technique", "process", "approach", "architecture", "framework",
    "problem", "operator", "property", "principle", "equation", "formula",
    "optimization", "elimination", "regularization", "propagation", "learning",
    "thuat", "toan", "phuong", "phap", "dinh", "ly", "mo", "hinh", "khai", "niem",
}

_SPECIALIZATION_MODIFIERS: Set[str] = {
    "jordan", "stochastic", "minibatch", "mini", "batch", "momentum", "nesterov",
    "accelerated", "adam", "convolutional", "recurrent", "graph", "variational",
    "bidirectional", "wasserstein", "masked", "multihead", "multi", "sparse",
    "kernel", "cross", "relative", "conditional", "marginal", "joint", "weighted",
    "regularized", "proximal", "conjugate", "coordinate", "natural", "projected",
    "quasi", "generalized", "fast", "dual", "orthogonal", "unitary", "symmetric",
    "hermitian", "hierarchical", "residual", "seidel", "jacobi", "kutta", "maruyama",
}

_ROMAN_TO_DIGIT = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5"}
_ORDINAL_TO_DIGIT = {
    "1st": "1", "first": "1", "2nd": "2", "second": "2", "3rd": "3", "third": "3",
}


def compute_cosine_similarity(vec1: List[float], vec2: List[float]) -> float:
    """Compute cosine similarity between two numeric vectors."""
    if not vec1 or not vec2 or len(vec1) != len(vec2):
        return 0.0
    dot = sum(a * b for a, b in zip(vec1, vec2))
    norm1 = math.sqrt(sum(a * a for a in vec1))
    norm2 = math.sqrt(sum(b * b for b in vec2))
    if norm1 == 0.0 or norm2 == 0.0:
        return 0.0
    return dot / (norm1 * norm2)


def is_acronym_match(short_name: str, long_name: str) -> bool:
    """Check if short_name is an acronym abbreviation of long_name."""
    s_raw = short_name.strip()
    l_raw = long_name.strip()
    if not s_raw or not l_raw or len(s_raw) >= len(l_raw):
        return False

    s = re.sub(r"[^A-Za-z0-9]", "", s_raw).upper()
    if not s or len(s) > 8:
        return False

    words = re.findall(r"[A-Za-z0-9]+", l_raw)
    if not words or len(words) < len(s):
        return False

    initials = "".join(w[0].upper() for w in words)
    if s == initials:
        return True

    stopwords = {"and", "of", "the", "in", "for", "with", "to", "a", "an"}
    sig_words = [w for w in words if w.lower() not in stopwords]
    if sig_words:
        sig_initials = "".join(w[0].upper() for w in sig_words)
        if s == sig_initials:
            return True

    alt_initials = "".join(w[0].upper() for w in words[: len(s)])
    return s == alt_initials


def _fold_ascii(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text.replace("đ", "d").replace("Đ", "D"))
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _tokenize_contrast(text: str) -> List[str]:
    folded = _fold_ascii(text).lower()
    folded = re.sub(r"\bmini[-\s]+batch\b", "minibatch", folded)
    return re.findall(r"[a-z0-9]+", folded)


def _extract_designators(text: str) -> Set[str]:
    folded = _fold_ascii(text).lower()
    designators: Set[str] = set()

    for m in re.finditer(r"\bl[-\s]?(0|1|2|p|inf|∞)\b", folded):
        designators.add(f"norm_{m.group(1)}")
    for m in re.finditer(r"\b([1234]|n)d\b", folded):
        designators.add(f"dim_{m.group(1)}d")
    for m in re.finditer(r"\bv([0-9]+)\b", folded):
        designators.add(f"ver_{m.group(1)}")
    for m in re.finditer(r"\b(?:type|loai|tier|order|phase|stage|kind|cap|bac)[-\s]*(i|ii|iii|iv|v|[1-5])\b", folded):
        val = m.group(1)
        designators.add(f"type_{_ROMAN_TO_DIGIT.get(val, val)}")
    for tok in _tokenize_contrast(folded):
        if tok in _ORDINAL_TO_DIGIT:
            designators.add(f"ord_{_ORDINAL_TO_DIGIT[tok]}")
        elif tok.isdigit():
            designators.add(f"num_{tok}")
    return designators


def _stem_core_token(tok: str) -> str:
    if tok in {"gaussian", "gauss"}:
        return "gauss"
    return tok


def has_sibling_contrast(name_a: str, name_b: str) -> bool:
    """Return True when two concept names are contrasting sibling variants that MUST NOT auto-merge."""
    a = str(name_a or "").strip()
    b = str(name_b or "").strip()
    if not a or not b or a.lower() == b.lower():
        return False

    if is_acronym_match(a, b) or is_acronym_match(b, a):
        return False

    des_a = _extract_designators(a)
    des_b = _extract_designators(b)
    if des_a and des_b and des_a != des_b:
        return True

    toks_a_list = _tokenize_contrast(a)
    toks_b_list = _tokenize_contrast(b)
    toks_a = set(toks_a_list)
    toks_b = set(toks_b_list)

    if ("minibatch" in toks_a or "stochastic" in toks_a) and "batch" in toks_a:
        toks_a.discard("batch")
    if ("minibatch" in toks_b or "stochastic" in toks_b) and "batch" in toks_b:
        toks_b.discard("batch")

    for p1, p2 in _SIBLING_ANTONYM_PAIRS:
        if (p1 in toks_a and p2 in toks_b and p2 not in toks_a and p1 not in toks_b) or (
            p2 in toks_a and p1 in toks_b and p1 not in toks_a and p2 not in toks_b
        ):
            return True

    core_a = {_stem_core_token(t) for t in toks_a_list if _stem_core_token(t) not in _GENERIC_TAIL_TOKENS}
    core_b = {_stem_core_token(t) for t in toks_b_list if _stem_core_token(t) not in _GENERIC_TAIL_TOKENS}
    if not core_a or not core_b:
        return False

    shared = core_a & core_b
    if not shared:
        return False

    sym_diff = core_a ^ core_b
    if sym_diff & _SPECIALIZATION_MODIFIERS:
        return True

    short_c, long_c = (core_a, core_b) if len(core_a) <= len(core_b) else (core_b, core_a)
    extra = long_c - short_c
    if short_c < long_c and extra and ("-" in a or "-" in b) and all(t.isascii() for t in extra):
        return True

    return False


def _pick_vietnamese_label(canonical_name: str, explicit_label: str, aliases: List[str]) -> str:
    if explicit_label and explicit_label.strip():
        return explicit_label.strip()
    for alias in aliases:
        clean = str(alias or "").strip()
        if clean and any(ord(ch) > 127 for ch in clean):
            return clean
    return canonical_name


class AnchorEntityResolver:
    """Anchor-based entity resolution engine implementing Method 1 clustering."""

    def __init__(
        self,
        vector_store: Optional[Any] = None,
        graph_store: Optional[Any] = None,
        llm_service: Optional[Any] = None,
        embed_model: Optional[Any] = None,
        auto_absorb_threshold: float = 0.92,
        candidate_anchor_threshold: float = 0.80,
        feedback_loop_threshold: float = 0.90,
        batch_size: int = 15,
    ):
        self.vector_store = vector_store
        self.graph_store = graph_store
        self.llm_service = llm_service
        self.auto_absorb_threshold = auto_absorb_threshold
        self.candidate_anchor_threshold = candidate_anchor_threshold
        self.feedback_loop_threshold = feedback_loop_threshold
        self.batch_size = batch_size
        self._accumulated_anchors: List[Dict[str, Any]] = []

        if embed_model is not None:
            self.embed_model = embed_model
        elif vector_store is not None and hasattr(vector_store, "embed_model"):
            self.embed_model = vector_store.embed_model
        else:
            try:
                from database.structural_db import LocalFastEmbedder

                self.embed_model = LocalFastEmbedder()
            except Exception:
                self.embed_model = None

    def get_embedding(self, text: str) -> List[float]:
        """Compute normalized vector embedding for a text snippet."""
        clean_text = text.strip()
        if not clean_text:
            return [0.0] * 64

        if self.embed_model is not None:
            try:
                if hasattr(self.embed_model, "embed_query"):
                    return self.embed_model.embed_query(clean_text)
                elif hasattr(self.embed_model, "embed_documents"):
                    return self.embed_model.embed_documents([clean_text])[0]
            except Exception as e:
                print(f"[AnchorEntityResolver] Embedding model query error: {e}. Using deterministic fallback.")

        return self._fallback_embedding(clean_text)

    def _fallback_embedding(self, text: str, dim: int = 128) -> List[float]:
        """Deterministic lightweight character n-gram embedding fallback."""
        vec = [0.0] * dim
        lower_text = f" {text.lower()} "
        for i in range(len(lower_text) - 2):
            trigram = lower_text[i : i + 3]
            h = hash(trigram) % dim
            vec[h] += 1.0

        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            return [v / norm for v in vec]
        return vec

    def _normalize_entity_dict(self, entity: Any) -> Dict[str, Any]:
        """Normalize entity representation into a standard dictionary preserving bilingual labels."""
        if isinstance(entity, ConceptExtract):
            canonical = entity.name_en.strip()
            aliases = []
            display_label = ""
            if entity.name_vn:
                display_label = entity.name_vn.strip()
                aliases.append(display_label)
            if entity.acronym:
                aliases.append(entity.acronym.strip())
            return {
                "name": canonical,
                "canonical_name": canonical,
                "display_label": display_label or canonical,
                "aliases": aliases,
                "type": "concept",
                "description": entity.context_snippet,
                "source_locators": [entity.source_location] if entity.source_location else [],
            }
        elif isinstance(entity, Concept):
            canonical = entity.canonical_name or entity.name or entity.id or ""
            aliases = list(entity.aliases)
            if entity.display_label and entity.display_label not in aliases and entity.display_label != canonical:
                aliases.append(entity.display_label)
            return {
                "name": canonical,
                "canonical_name": canonical,
                "display_label": _pick_vietnamese_label(canonical, entity.display_label or "", aliases),
                "aliases": aliases,
                "type": entity.type,
                "description": entity.description,
                "source_locators": list(entity.source_locators),
            }
        elif isinstance(entity, dict):
            name = str(
                entity.get("canonical_name") or entity.get("name_en") or entity.get("name") or entity.get("id") or ""
            ).strip()
            canonical = str(entity.get("canonical_name") or name).strip()
            raw_aliases = entity.get("aliases", [])
            if not isinstance(raw_aliases, list):
                raw_aliases = [str(raw_aliases)]
            aliases = [str(a).strip() for a in raw_aliases if str(a).strip()]
            raw_vn = str(entity.get("display_label") or entity.get("name_vn") or "").strip()
            if raw_vn and raw_vn.lower() != canonical.lower() and raw_vn not in aliases:
                aliases.append(raw_vn)
            orig_name = str(entity.get("name") or "").strip()
            if orig_name and orig_name.lower() != canonical.lower() and orig_name not in aliases:
                aliases.append(orig_name)
            return {
                "name": canonical,
                "canonical_name": canonical,
                "display_label": _pick_vietnamese_label(canonical, raw_vn, aliases),
                "aliases": aliases,
                "type": str(entity.get("type", "concept")),
                "description": str(entity.get("description", "")),
                "source_locators": list(entity.get("source_locators", [])),
            }
        else:
            name_str = str(entity).strip()
            return {
                "name": name_str,
                "canonical_name": name_str,
                "display_label": name_str,
                "aliases": [],
                "type": "concept",
                "description": "",
                "source_locators": [],
            }

    def pre_filter_with_existing_graph(
        self,
        entities: List[Dict[str, Any]],
        existing_anchors: List[Dict[str, Any]],
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, str]]:
        """Step 0: Pre-filter candidate entities against existing graph anchors with Sibling Contrast Guard."""
        unresolved_entities: List[Dict[str, Any]] = []
        candidate_anchors_set: Dict[str, Dict[str, Any]] = {}
        name_map: Dict[str, str] = {}

        if not existing_anchors:
            return entities, [], existing_anchors, name_map

        anchor_embeddings = [
            (
                anchor,
                self.get_embedding(
                    f"{anchor.get('canonical_name', '')} {' '.join(anchor.get('aliases', []))} {anchor.get('description', '')}"
                ),
            )
            for anchor in existing_anchors
        ]

        for ent in entities:
            ent_name = ent.get("canonical_name") or ent.get("name", "")
            ent_text = f"{ent_name} {' '.join(ent.get('aliases', []))} {ent.get('description', '')}"
            ent_vec = self.get_embedding(ent_text)

            best_sim = -1.0
            best_anchor: Optional[Dict[str, Any]] = None

            for anchor, anchor_vec in anchor_embeddings:
                anchor_name = anchor.get("canonical_name", "")
                if has_sibling_contrast(ent_name, anchor_name):
                    continue
                sim = compute_cosine_similarity(ent_vec, anchor_vec)
                if is_acronym_match(ent_name, anchor_name) or is_acronym_match(anchor_name, ent_name):
                    sim = max(sim, 0.95)

                if sim > best_sim:
                    best_sim = sim
                    best_anchor = anchor

            if best_sim >= self.auto_absorb_threshold and best_anchor is not None:
                canonical_name = best_anchor.get("canonical_name", "")
                name_map[ent_name] = canonical_name
                if ent.get("name"):
                    name_map[ent["name"]] = canonical_name
                for a in ent.get("aliases", []):
                    name_map[a] = canonical_name

                alias_set = set(best_anchor.get("aliases", []))
                if ent_name != canonical_name:
                    alias_set.add(ent_name)
                for a in ent.get("aliases", []):
                    alias_set.add(a)
                best_anchor["aliases"] = [a for a in alias_set if a != canonical_name]

                ent_label = str(ent.get("display_label") or "").strip()
                best_anchor["display_label"] = _pick_vietnamese_label(
                    canonical_name,
                    str(best_anchor.get("display_label") or "") or ent_label,
                    best_anchor["aliases"],
                )

                locs = set(best_anchor.get("source_locators", []))
                for loc in ent.get("source_locators", []):
                    locs.add(loc)
                best_anchor["source_locators"] = list(locs)

            elif best_sim >= self.candidate_anchor_threshold and best_anchor is not None:
                anchor_id = best_anchor.get("canonical_name", "")
                candidate_anchors_set[anchor_id] = best_anchor
                unresolved_entities.append(ent)
            else:
                unresolved_entities.append(ent)

        return (
            unresolved_entities,
            list(candidate_anchors_set.values()),
            existing_anchors,
            name_map,
        )

    def _resolve_batch_with_llm(
        self,
        batch: List[Dict[str, Any]],
        candidate_anchors: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Prompt LLM for merge/split decisions on a batch of entities."""
        if not self.llm_service:
            return self._heuristic_batch_resolution(batch, candidate_anchors)

        prompt = (
            "You are an Academic Entity Resolution Engine.\n"
            "Analyze the following batch of concept candidates and candidate anchors.\n"
            "Task: Determine which entities refer to the exact same academic concept "
            "(including English canonical name, Vietnamese translations, and abbreviations/acronyms).\n"
            "Group equivalent mentions into a canonical concept with:\n"
            "- 'canonical_name': Canonical singular Academic English name (e.g. 'Convolutional Neural Network')\n"
            "- 'display_label': Concise friendly Vietnamese label (e.g. 'Mạng nơ-ron tích chập')\n"
            "- 'aliases': List of alternative names, Vietnamese equivalents, and acronyms (e.g. ['CNN'])\n"
            "- 'type': Category string (e.g. 'architecture', 'algorithm', 'concept')\n"
            "- 'description': One-sentence definition\n"
            "CRITICAL: Contrasting siblings (e.g., L1 vs L2, 1D vs 2D, Gauss vs Gauss-Jordan, Forward vs Backward, "
            "Gradient Descent vs Stochastic Gradient Descent) MUST NOT be merged.\n\n"
            f"Candidate Entities:\n{json.dumps(batch, ensure_ascii=False)}\n\n"
            f"Candidate Anchors:\n{json.dumps(candidate_anchors, ensure_ascii=False)}\n\n"
            "Return strictly a raw JSON array of resolved canonical entities."
        )

        try:
            target_llm = (
                getattr(self.llm_service, "llm", None)
                or getattr(self.llm_service, "chat_llm", None)
                or self.llm_service
            )
            response = target_llm.invoke(prompt)
            content = coerce_text_content(response).strip()

            if "```json" in content:
                content = content.split("```json")[1].split("```")[0].strip()
            elif "```" in content:
                content = content.split("```")[1].split("```")[0].strip()

            data = json.loads(content)
            if isinstance(data, list):
                return data
        except Exception as e:
            print(f"[AnchorEntityResolver] LLM resolution failed: {e}. Falling back to heuristic resolution.")

        return self._heuristic_batch_resolution(batch, candidate_anchors)

    def _heuristic_batch_resolution(
        self,
        batch: List[Dict[str, Any]],
        candidate_anchors: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Heuristic clustering for synonyms and acronyms respecting Sibling Contrast Guard."""
        clusters: List[Dict[str, Any]] = []

        for anchor in candidate_anchors:
            c_name = anchor.get("canonical_name", "")
            aliases = [a for a in anchor.get("aliases", []) if a.lower() != c_name.lower()]
            clusters.append({
                "canonical_name": c_name,
                "display_label": _pick_vietnamese_label(c_name, str(anchor.get("display_label") or ""), aliases),
                "aliases": list(dict.fromkeys(aliases)),
                "type": anchor.get("type", "concept"),
                "description": anchor.get("description", ""),
                "source_locators": list(anchor.get("source_locators", [])),
            })

        for ent in batch:
            ent_name = ent.get("canonical_name") or ent.get("name", "")
            ent_label = str(ent.get("display_label") or ent.get("name_vn") or "").strip()
            merged = False

            for cluster in clusters:
                c_name = cluster["canonical_name"]
                c_aliases = cluster["aliases"]

                if has_sibling_contrast(ent_name, c_name):
                    continue

                if ent_name.lower() == c_name.lower() or any(ent_name.lower() == a.lower() for a in c_aliases):
                    merged = True
                elif is_acronym_match(c_name, ent_name):
                    merged = True
                    cluster["canonical_name"] = ent_name
                    if c_name not in cluster["aliases"] and c_name.lower() != ent_name.lower():
                        cluster["aliases"].append(c_name)
                    c_name = ent_name
                elif is_acronym_match(ent_name, c_name):
                    merged = True
                    if ent_name not in cluster["aliases"] and ent_name.lower() != c_name.lower():
                        cluster["aliases"].append(ent_name)
                elif len(ent_name) > 4 and len(c_name) > 4 and (ent_name.lower() in c_name.lower() or c_name.lower() in ent_name.lower()):
                    merged = True
                    if len(ent_name) > len(c_name):
                        cluster["canonical_name"] = ent_name
                        if c_name not in cluster["aliases"]:
                            cluster["aliases"].append(c_name)
                        c_name = ent_name

                if merged:
                    if ent_name != c_name and ent_name not in cluster["aliases"]:
                        cluster["aliases"].append(ent_name)
                    for a in ent.get("aliases", []):
                        if a not in cluster["aliases"] and a != c_name:
                            cluster["aliases"].append(a)
                    cluster["aliases"] = [a for a in dict.fromkeys(cluster["aliases"]) if a.lower() != cluster["canonical_name"].lower()]
                    cluster["display_label"] = _pick_vietnamese_label(
                        cluster["canonical_name"],
                        str(cluster.get("display_label") or "") if cluster.get("display_label") != cluster["canonical_name"] else ent_label,
                        cluster["aliases"],
                    )
                    for loc in ent.get("source_locators", []):
                        if loc not in cluster["source_locators"]:
                            cluster["source_locators"].append(loc)
                    break

            if not merged:
                canonical = ent_name
                aliases = list(ent.get("aliases", []))
                for a in list(aliases):
                    if (
                        len(a) > len(canonical)
                        and not has_sibling_contrast(canonical, a)
                        and (is_acronym_match(canonical, a) or (not is_acronym_match(a, canonical) and not any(ord(ch) > 127 for ch in a)))
                    ):
                        aliases.append(canonical)
                        canonical = a
                        aliases.remove(a)
                        break

                clean_aliases = [a for a in dict.fromkeys(aliases) if a.lower() != canonical.lower()]
                clusters.append({
                    "canonical_name": canonical,
                    "display_label": _pick_vietnamese_label(canonical, ent_label, clean_aliases),
                    "aliases": clean_aliases,
                    "type": ent.get("type", "concept"),
                    "description": ent.get("description", ""),
                    "source_locators": list(ent.get("source_locators", [])),
                })

        return clusters

    def resolve_batch_anchors(
        self,
        unresolved_entities: List[Dict[str, Any]],
        candidate_anchors: List[Dict[str, Any]],
        batch_size: Optional[int] = None,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
        """Divide-and-conquer batch resolution with guarded Cosine feedback loop."""
        bsize = batch_size or self.batch_size
        canonical_anchors: List[Dict[str, Any]] = list(candidate_anchors)
        name_map: Dict[str, str] = {}

        for anchor in candidate_anchors:
            c_name = anchor.get("canonical_name", "")
            for a in anchor.get("aliases", []):
                name_map[a] = c_name

        remaining = list(unresolved_entities)

        while remaining:
            batch = remaining[:bsize]
            remaining = remaining[bsize:]

            resolved_clusters = self._resolve_batch_with_llm(batch, canonical_anchors)

            for cluster in resolved_clusters:
                c_name = cluster.get("canonical_name", "").strip()
                if not c_name:
                    continue

                name_map[c_name] = c_name
                for a in cluster.get("aliases", []):
                    name_map[a] = c_name

                existing = next(
                    (
                        ca
                        for ca in canonical_anchors
                        if ca.get("canonical_name", "").lower() == c_name.lower()
                        and not has_sibling_contrast(ca.get("canonical_name", ""), c_name)
                    ),
                    None,
                )
                if existing:
                    existing_aliases = set(existing.get("aliases", []))
                    existing_aliases.update(cluster.get("aliases", []))
                    existing["aliases"] = [a for a in existing_aliases if a.lower() != c_name.lower()]
                    existing["display_label"] = _pick_vietnamese_label(
                        c_name,
                        str(existing.get("display_label") or cluster.get("display_label") or ""),
                        existing["aliases"],
                    )
                    for loc in cluster.get("source_locators", []):
                        if loc not in existing.setdefault("source_locators", []):
                            existing["source_locators"].append(loc)
                else:
                    c_aliases = list(cluster.get("aliases", []))
                    cluster["display_label"] = _pick_vietnamese_label(
                        c_name,
                        str(cluster.get("display_label") or cluster.get("name_vn") or ""),
                        c_aliases,
                    )
                    canonical_anchors.append(cluster)

            if remaining and canonical_anchors:
                anchor_vectors = [
                    (
                        anchor,
                        self.get_embedding(
                            f"{anchor.get('canonical_name', '')} {' '.join(anchor.get('aliases', []))}"
                        ),
                    )
                    for anchor in canonical_anchors
                ]

                still_remaining = []
                for item in remaining:
                    item_name = item.get("canonical_name") or item.get("name", "")
                    item_vec = self.get_embedding(item_name)
                    absorbed = False

                    for anchor, a_vec in anchor_vectors:
                        canonical_target = anchor.get("canonical_name", "")
                        if has_sibling_contrast(item_name, canonical_target):
                            continue
                        sim = compute_cosine_similarity(item_vec, a_vec)
                        if is_acronym_match(item_name, canonical_target):
                            sim = max(sim, 0.95)

                        if sim >= self.feedback_loop_threshold:
                            name_map[item_name] = canonical_target
                            if item.get("name"):
                                name_map[item["name"]] = canonical_target
                            for a in item.get("aliases", []):
                                name_map[a] = canonical_target

                            aliases = anchor.setdefault("aliases", [])
                            if item_name not in aliases and item_name.lower() != canonical_target.lower():
                                aliases.append(item_name)
                            for a in item.get("aliases", []):
                                if a not in aliases and a.lower() != canonical_target.lower():
                                    aliases.append(a)
                            anchor["display_label"] = _pick_vietnamese_label(
                                canonical_target,
                                str(anchor.get("display_label") or item.get("display_label") or ""),
                                aliases,
                            )

                            for loc in item.get("source_locators", []):
                                if loc not in anchor.setdefault("source_locators", []):
                                    anchor["source_locators"].append(loc)

                            absorbed = True
                            break

                    if not absorbed:
                        still_remaining.append(item)

                remaining = still_remaining

        return canonical_anchors, name_map

    @staticmethod
    def _augment_versus_edges(
        final_nodes: List[Dict[str, Any]],
        resolved_edges: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Add VERSUS differentiation links between unlinked sibling concepts in the same section."""
        existing_pairs: Set[Tuple[str, str]] = {
            tuple(sorted([e["source"], e["target"]]))
            for e in resolved_edges
            if e.get("source") and e.get("target")
        }
        names = [n["canonical_name"] for n in final_nodes if n.get("canonical_name")]
        augmented = list(resolved_edges)
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                a, b = names[i], names[j]
                if tuple(sorted([a, b])) in existing_pairs:
                    continue
                if has_sibling_contrast(a, b):
                    stems_a = {_stem_core_token(t) for t in _tokenize_contrast(a)} - {"type", "loai", "with", "from", "that", "this"}
                    stems_b = {_stem_core_token(t) for t in _tokenize_contrast(b)} - {"type", "loai", "with", "from", "that", "this"}
                    if any(len(t) >= 4 for t in (stems_a & stems_b)):
                        augmented.append({"source": a, "target": b, "relation": "VERSUS"})
                        existing_pairs.add(tuple(sorted([a, b])))
        return augmented

    def resolve_section_entities(
        self,
        nodes: List[Dict[str, Any]],
        edges: List[Dict[str, Any]],
        source_locator: str = "",
        existing_anchors: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, str]]:
        """Run full anchor entity resolution pipeline on a section's nodes and edges."""
        normalized_nodes = [self._normalize_entity_dict(n) for n in nodes]
        anchors_pool = self._get_anchors_pool(existing_anchors)

        unresolved, candidate_anchors, updated_anchors, name_map = self.pre_filter_with_existing_graph(
            entities=normalized_nodes,
            existing_anchors=anchors_pool,
        )

        resolved_anchors, batch_map = self.resolve_batch_anchors(
            unresolved_entities=unresolved,
            candidate_anchors=candidate_anchors,
        )
        name_map.update(batch_map)

        absorbed_anchors = [
            anchor
            for anchor in updated_anchors
            if anchor.get("canonical_name") in name_map.values()
        ]

        all_section_anchors = list(resolved_anchors)
        for abs_anchor in absorbed_anchors:
            if not any(a.get("canonical_name", "").lower() == abs_anchor.get("canonical_name", "").lower() for a in all_section_anchors):
                all_section_anchors.append(abs_anchor)

        final_nodes: List[Dict[str, Any]] = []
        seen_canonical: Set[str] = set()

        for anchor in all_section_anchors:
            c_name = anchor.get("canonical_name", "").strip()
            if not c_name or c_name in seen_canonical:
                continue
            seen_canonical.add(c_name)

            locators = list(anchor.get("source_locators", []))
            if source_locator and source_locator not in locators:
                locators.append(source_locator)

            aliases = [a for a in anchor.get("aliases", []) if a.lower() != c_name.lower()]
            clean_aliases = list(dict.fromkeys(aliases))
            display_label = _pick_vietnamese_label(
                c_name,
                str(anchor.get("display_label") or anchor.get("name_vn") or ""),
                clean_aliases,
            )
            final_nodes.append({
                "name": c_name,
                "canonical_name": c_name,
                "display_label": display_label,
                "aliases": clean_aliases,
                "type": anchor.get("type", "concept"),
                "description": anchor.get("description", ""),
                "source_locators": locators,
            })

        for fn in final_nodes:
            if not any(acc.get("canonical_name", "").lower() == fn["canonical_name"].lower() for acc in self._accumulated_anchors):
                self._accumulated_anchors.append(fn)

        resolved_edges = self._remap_edges(edges, name_map)
        resolved_edges = self._augment_versus_edges(final_nodes, resolved_edges)
        return final_nodes, resolved_edges, name_map

    def _get_anchors_pool(
        self, existing_anchors: Optional[List[Dict[str, Any]]] = None
    ) -> List[Dict[str, Any]]:
        if existing_anchors is not None:
            return list(existing_anchors)
        anchors_pool: List[Dict[str, Any]] = []
        if self.graph_store and hasattr(self.graph_store, "get_all_concepts"):
            try:
                anchors_pool.extend(self.graph_store.get_all_concepts())
            except Exception as e:
                print(f"[AnchorEntityResolver] Graph store fetch error: {e}")
        for acc in self._accumulated_anchors:
            if not any(
                ea.get("canonical_name", "").lower() == acc.get("canonical_name", "").lower()
                for ea in anchors_pool
            ):
                anchors_pool.append(acc)
        return anchors_pool

    @staticmethod
    def _remap_edges(
        edges: List[Dict[str, Any]],
        name_map: Dict[str, str],
    ) -> List[Dict[str, Any]]:
        lower_name_map = {k.lower(): v for k, v in name_map.items()}

        def get_canonical_target(name: str) -> str:
            clean = name.strip()
            if clean in name_map:
                return name_map[clean]
            if clean.lower() in lower_name_map:
                return lower_name_map[clean.lower()]
            return clean

        resolved_edges: List[Dict[str, Any]] = []
        seen_edges: Set[Tuple[str, str, str]] = set()
        for e in edges:
            raw_src = str(e.get("source", "")).strip()
            raw_tgt = str(e.get("target", "")).strip()
            rel = str(e.get("relation", "RELATES_TO")).strip().upper().replace(" ", "_")
            src = get_canonical_target(raw_src)
            tgt = get_canonical_target(raw_tgt)
            if src and tgt and src != tgt:
                edge_key = (src, tgt, rel)
                if edge_key not in seen_edges:
                    seen_edges.add(edge_key)
                    resolved_edges.append({"source": src, "target": tgt, "relation": rel})
        return resolved_edges

    def resolve_section_fast_and_collect_deferred(
        self,
        nodes: List[Dict[str, Any]],
        edges: List[Dict[str, Any]],
        source_locator: str = "",
        existing_anchors: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, str], List[Dict[str, Any]]]:
        """Fast 0ms Cosine + Acronym + Heuristic resolution; collects ambiguous items for chapter-end LLM batch."""
        normalized_nodes = [self._normalize_entity_dict(n) for n in nodes]
        if source_locator:
            for item in normalized_nodes:
                if source_locator not in item["source_locators"]:
                    item["source_locators"].append(source_locator)

        anchors_pool = self._get_anchors_pool(existing_anchors)
        unresolved, candidate_anchors, updated_anchors, name_map = self.pre_filter_with_existing_graph(
            entities=normalized_nodes,
            existing_anchors=anchors_pool,
        )

        heuristic_clusters = self._heuristic_batch_resolution(unresolved, candidate_anchors)
        for cluster in heuristic_clusters:
            c_name = cluster.get("canonical_name", "").strip()
            if not c_name:
                continue
            name_map[c_name] = c_name
            for a in cluster.get("aliases", []):
                name_map[a] = c_name

        absorbed_anchors = [
            anchor for anchor in updated_anchors if anchor.get("canonical_name") in name_map.values()
        ]
        combined = list(heuristic_clusters)
        for abs_anchor in absorbed_anchors:
            if not any(
                a.get("canonical_name", "").lower() == abs_anchor.get("canonical_name", "").lower()
                for a in combined
            ):
                combined.append(abs_anchor)

        final_nodes: List[Dict[str, Any]] = []
        seen_canonical: Set[str] = set()
        for anchor in combined:
            c_name = anchor.get("canonical_name", "").strip()
            if not c_name or c_name in seen_canonical:
                continue
            seen_canonical.add(c_name)
            locators = list(anchor.get("source_locators", []))
            if source_locator and source_locator not in locators:
                locators.append(source_locator)
            aliases = [a for a in anchor.get("aliases", []) if a.lower() != c_name.lower()]
            clean_aliases = list(dict.fromkeys(aliases))
            display_label = _pick_vietnamese_label(
                c_name,
                str(anchor.get("display_label") or anchor.get("name_vn") or ""),
                clean_aliases,
            )
            final_nodes.append({
                "name": c_name,
                "canonical_name": c_name,
                "display_label": display_label,
                "aliases": clean_aliases,
                "type": anchor.get("type", "concept"),
                "description": anchor.get("description", ""),
                "source_locators": locators,
            })

        for fn in final_nodes:
            if not any(
                acc.get("canonical_name", "").lower() == fn["canonical_name"].lower()
                for acc in self._accumulated_anchors
            ):
                self._accumulated_anchors.append(fn)

        resolved_edges = self._remap_edges(edges, name_map)
        resolved_edges = self._augment_versus_edges(final_nodes, resolved_edges)
        deferred: List[Dict[str, Any]] = []
        if self.llm_service is not None and unresolved and (candidate_anchors or len(unresolved) >= 2):
            deferred = list(unresolved)

        return final_nodes, resolved_edges, name_map, deferred

    def flush_chapter_deferred(
        self,
        deferred_entities: List[Dict[str, Any]],
        *,
        file_name: str = "",
        chapter_name: str = "",
        anchor_section_title: str = "",
    ) -> Dict[str, str]:
        """Run at most 1 batched LLM arbitration call for all ambiguous candidates in a Chapter."""
        if not deferred_entities or self.llm_service is None:
            return {}

        deduped: List[Dict[str, Any]] = []
        seen_keys: Set[str] = set()
        for ent in deferred_entities:
            norm = self._normalize_entity_dict(ent)
            key = (norm.get("canonical_name") or norm.get("name", "")).lower()
            if key and key not in seen_keys:
                seen_keys.add(key)
                deduped.append(norm)

        if not deduped:
            return {}

        anchors_pool = self._get_anchors_pool(None)
        unresolved, candidate_anchors, _, name_map = self.pre_filter_with_existing_graph(
            entities=deduped,
            existing_anchors=anchors_pool,
        )
        if not unresolved or (not candidate_anchors and len(unresolved) < 2):
            return name_map

        batch_cap = max(self.batch_size, 25)
        resolved_clusters = self._resolve_batch_with_llm(unresolved[:batch_cap], candidate_anchors)

        merged_nodes: List[Dict[str, Any]] = []
        for cluster in resolved_clusters:
            c_name = str(cluster.get("canonical_name") or "").strip()
            if not c_name:
                continue
            aliases = [
                str(a).strip()
                for a in (cluster.get("aliases") or [])
                if str(a).strip() and str(a).strip().lower() != c_name.lower()
            ]
            clean_aliases = list(dict.fromkeys(aliases))
            name_map[c_name] = c_name
            for a in clean_aliases:
                name_map[a] = c_name
            display_label = _pick_vietnamese_label(
                c_name,
                str(cluster.get("display_label") or cluster.get("name_vn") or ""),
                clean_aliases,
            )
            node_dict = {
                "name": c_name,
                "canonical_name": c_name,
                "display_label": display_label,
                "aliases": clean_aliases,
                "type": str(cluster.get("type") or "concept"),
                "description": str(cluster.get("description") or ""),
                "source_locators": list(cluster.get("source_locators") or []),
            }
            merged_nodes.append(node_dict)
            existing = next(
                (acc for acc in self._accumulated_anchors if acc.get("canonical_name", "").lower() == c_name.lower()),
                None,
            )
            if existing is not None:
                alias_set = set(existing.get("aliases", [])) | set(node_dict["aliases"])
                existing["aliases"] = [a for a in alias_set if a.lower() != c_name.lower()]
                existing["display_label"] = _pick_vietnamese_label(
                    c_name,
                    str(existing.get("display_label") or display_label),
                    existing["aliases"],
                )
            else:
                self._accumulated_anchors.append(node_dict)

        if merged_nodes and self.graph_store and file_name and hasattr(self.graph_store, "save_knowledge_graph"):
            try:
                self.graph_store.save_knowledge_graph(
                    nodes=merged_nodes,
                    edges=[],
                    file_name=file_name,
                    chapter_name=chapter_name or "Chapter",
                    section_title=anchor_section_title or (chapter_name or "Chapter"),
                    main_entities=[],
                )
            except Exception as exc:
                print(f"[AnchorEntityResolver] Chapter deferred sync error: {exc}")

        return name_map
