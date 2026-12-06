"""Prepare a clean, secret-free ``demo_seed/`` snapshot from local ``data/`` and ``storage/``.

Usage:
    python scripts/prepare_demo_seed.py --courses course_8cce9652
    python scripts/prepare_demo_seed.py  # keeps all non-test courses
"""

from __future__ import annotations

import argparse
import copy
import json
import shutil
from pathlib import Path
from typing import Any, Dict, Iterable, List, Set

from qdrant_client import QdrantClient
from qdrant_client.http.models import FieldCondition, Filter, MatchAny

ROOT = Path(__file__).resolve().parent.parent


def _extract_doc_ids(course: Dict[str, Any]) -> Set[str]:
    doc_ids: Set[str] = set()
    for doc in course.get("documents") or []:
        if isinstance(doc, str) and doc.strip():
            doc_ids.add(doc.strip())
        elif isinstance(doc, dict):
            val = str(doc.get("doc_id") or doc.get("file_name") or "").strip()
            if val:
                doc_ids.add(val)
    return doc_ids


def _scrub_course(course: Dict[str, Any]) -> Dict[str, Any]:
    cleaned = copy.deepcopy(course)
    cleaned["project_states"] = {}
    cleaned.pop("project_state", None)
    return cleaned


def _slug_matches_doc(slug_name: str, doc_ids: Set[str]) -> bool:
    low = slug_name.lower()
    for d in doc_ids:
        stem = Path(d).stem.lower()
        clean_d = "".join(c if c.isalnum() else "_" for c in d.lower()).strip("_")
        clean_stem = "".join(c if c.isalnum() else "_" for c in stem).strip("_")
        if low == d.lower() or low == stem or (clean_d and clean_d in low) or (clean_stem and clean_stem in low):
            return True
    return False


def build_demo_seed(
    *,
    src_data: Path = ROOT / "data",
    src_storage: Path = ROOT / "storage",
    dst_root: Path = ROOT / "demo_seed",
    course_ids: Iterable[str] | None = None,
) -> Dict[str, Any]:
    graph_src = src_data / "graph_local.json"
    if not graph_src.exists():
        raise FileNotFoundError(f"Source graph snapshot not found: {graph_src}")

    raw_graph: Dict[str, Any] = json.loads(graph_src.read_text(encoding="utf-8"))
    all_courses: Dict[str, Any] = raw_graph.get("courses") or {}

    requested = [c.strip() for c in (course_ids or []) if str(c).strip()]
    if requested:
        selected_courses = {cid: all_courses[cid] for cid in requested if cid in all_courses}
    else:
        selected_courses = {
            cid: c
            for cid, c in all_courses.items()
            if isinstance(c, dict) and "stage 3" not in str(c.get("title") or "").lower()
        }

    kept_docs: Set[str] = set()
    for course in selected_courses.values():
        kept_docs |= _extract_doc_ids(course)

    # Filter TOCs, concepts, and edges to the selected documents.
    raw_tocs: Dict[str, Any] = raw_graph.get("tocs") or {}
    kept_tocs = {doc: toc for doc, toc in raw_tocs.items() if not kept_docs or doc in kept_docs}

    raw_concepts: Dict[str, Any] = raw_graph.get("concepts") or {}
    kept_concepts: Dict[str, Any] = {}
    for cid, cdata in raw_concepts.items():
        if not isinstance(cdata, dict):
            continue
        locators = cdata.get("source_locators") or []
        if not kept_docs or any(
            str(loc).split("::", 1)[0] in kept_docs for loc in locators if isinstance(loc, str)
        ):
            kept_concepts[cid] = copy.deepcopy(cdata)

    raw_edges: List[Any] = raw_graph.get("edges") or []
    kept_edges = [
        e
        for e in raw_edges
        if isinstance(e, dict)
        and (not kept_docs or (e.get("source") in kept_concepts and e.get("target") in kept_concepts))
    ]

    scrubbed_graph: Dict[str, Any] = {
        "version": raw_graph.get("version", 1),
        "users": {
            "guest_01": {
                "user_id": "guest_01",
                "display_name": "Demo Learner",
                "goal": "",
                "preferred_language": "vi",
            }
        },
        "concepts": kept_concepts,
        "edges": kept_edges,
        "tocs": kept_tocs,
        "learned": {},
        "misconceptions": {},
        "fsrs": {},
        "sessions": {},
        "turns": {},
        "profiles": {},
        "handovers": {},
        "bridges": {},
        "courses": {cid: _scrub_course(c) for cid, c in selected_courses.items()},
    }

    dst_data = dst_root / "data"
    dst_storage = dst_root / "storage"
    if dst_root.exists():
        shutil.rmtree(dst_root)
    dst_data.mkdir(parents=True, exist_ok=True)
    dst_storage.mkdir(parents=True, exist_ok=True)

    (dst_data / "graph_local.json").write_text(
        json.dumps(scrubbed_graph, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Copy Qdrant embedded storage first, then scrub user_memory_v1 & unselected docs on the COPY
    # so we never contend with a live lock on src_data/qdrant_local.
    qdrant_src = src_data / "qdrant_local"
    qdrant_dst = dst_data / "qdrant_local"
    if qdrant_src.exists():
        shutil.copytree(
            qdrant_src,
            qdrant_dst,
            ignore=shutil.ignore_patterns(".lock", "*.lock"),
        )
        client = QdrantClient(path=str(qdrant_dst))
        try:
            existing_colls = {c.name for c in client.get_collections().collections}
            if "user_memory_v1" in existing_colls:
                client.delete_collection("user_memory_v1")
            if kept_docs:
                for coll in ("math_curriculum_v4", "math_curriculum_v4_questions"):
                    if coll not in existing_colls:
                        continue
                    client.delete(
                        collection_name=coll,
                        points_selector=Filter(
                            must_not=[
                                FieldCondition(
                                    key="source",
                                    match=MatchAny(any=sorted(kept_docs)),
                                )
                            ]
                        ),
                    )
        finally:
            client.close()
        (qdrant_dst / ".lock").unlink(missing_ok=True)
        shutil.rmtree(qdrant_dst / "collection" / "user_memory_v1", ignore_errors=True)

    # Copy matching visual assets (180-DPI pages & 250-DPI figure crops).
    assets_src = src_storage / "assets"
    assets_dst = dst_storage / "assets"
    copied_asset_dirs: List[str] = []
    if assets_src.exists():
        assets_dst.mkdir(parents=True, exist_ok=True)
        for child in assets_src.iterdir():
            if child.is_dir() and (not kept_docs or _slug_matches_doc(child.name, kept_docs)):
                shutil.copytree(child, assets_dst / child.name)
                copied_asset_dirs.append(child.name)

    # Never keep API key settings in the seed.
    (dst_data / "llm_settings.json").unlink(missing_ok=True)

    return {
        "courses": list(selected_courses.keys()),
        "documents": sorted(kept_docs),
        "concepts": len(kept_concepts),
        "edges": len(kept_edges),
        "asset_dirs": copied_asset_dirs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a clean demo_seed/ folder for web deployment.")
    parser.add_argument(
        "--courses",
        nargs="*",
        default=None,
        help="Course IDs to include (default: all non-test courses).",
    )
    args = parser.parse_args()
    summary = build_demo_seed(course_ids=args.courses)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
