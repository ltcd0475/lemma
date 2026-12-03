"""Tier 5 concurrency tests for Neo4jManager snapshot locking (GAP-03)."""

from __future__ import annotations

import json
import sys
import threading

from database.semantic_dag import Neo4jManager


def test_delete_source_and_store_mutators_thread_safe_against_save_local_snapshot(tmp_path, monkeypatch):
    """GAP-03: Concurrent delete_source/mutators + _save_local_snapshot must never raise or corrupt JSON."""
    monkeypatch.setattr(
        Neo4jManager,
        "_open_driver",
        staticmethod(lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("offline"))),
    )
    mgr = Neo4jManager(uri="bolt://127.0.0.1:1", user="neo4j", password="pw")
    snap_path = tmp_path / "graph_local.json"
    mgr._local_snapshot_path = str(snap_path)
    mgr.local_persist_enabled = True

    errors: list[BaseException] = []
    old_interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        # Seed initial data across all stores touched by delete_source
        for i in range(60):
            doc = f"doc_{i % 6}.pdf"
            mgr._sessions_store()[f"u1::{doc}::sec_{i}"] = {"file": doc, "section": f"sec_{i}", "status": "ACTIVE"}
            mgr._bridges_store()[("u1", doc, f"sec_{i}")] = {"note": f"b_{i}"}
            mgr._handovers_store()[f"u1::{doc}::sec_{i}"] = [{"from_section": f"sec_{i}"}]
            mgr._concepts_store()[f"c_{i}"] = {
                "id": f"c_{i}",
                "canonical_name": f"Concept {i}",
                "source_locators": [f"{doc}::sec_{i}"],
            }
            mgr._edges_store().append({"source": f"c_{i}", "target": f"c_{(i + 1) % 60}", "relation": "RELATES_TO", "locator": f"{doc}::sec_{i}"})

        def _mutator_worker() -> None:
            try:
                for i in range(30):
                    doc = f"doc_{i % 6}.pdf"
                    mgr.save_learner_profile(f"u_{i % 3}", {"mastery": i})
                    mgr.save_section_handover("u1", doc, f"sec_{i}", {"summary_text": f"s_{i}"})
                    mgr.delete_source(doc)
            except BaseException as exc:  # pragma: no cover - captured for assertion
                errors.append(exc)

        def _snapshot_worker() -> None:
            try:
                for _ in range(40):
                    mgr._save_local_snapshot()
            except BaseException as exc:  # pragma: no cover - captured for assertion
                errors.append(exc)

        threads = [
            threading.Thread(target=_mutator_worker),
            threading.Thread(target=_mutator_worker),
            threading.Thread(target=_snapshot_worker),
            threading.Thread(target=_snapshot_worker),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20.0)
            assert not t.is_alive()

        assert errors == []
        assert snap_path.exists()
        parsed = json.loads(snap_path.read_text(encoding="utf-8"))
        assert isinstance(parsed, dict)
        assert parsed.get("version") == 1
    finally:
        sys.setswitchinterval(old_interval)
