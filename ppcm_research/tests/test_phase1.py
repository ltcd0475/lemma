"""Unit tests for Phase 1 causal_memory package and Proposition 5.1 bounds."""

from pathlib import Path
import random
import pytest

from causal_memory import (
    AnalyticalCausalWorldModel,
    CausalEdge,
    CausalStateGraph,
    EdgeKind,
    EpisodicLog,
    MemoryAtom,
    MemoryKind,
    PrePlayRouter,
    StateNode,
    SystemExpert,
)
from experiments.verify_theorem_5_1 import fano_lower_bound, run_horizon_trial


def test_episodic_log_verbatim_persistence_and_o1_drilldown(tmp_path: Path):
    log_path = tmp_path / "episodes.jsonl"
    log = EpisodicLog(path=log_path)
    t1 = log.append_turn(role="user", raw_text="Never point benchmarks at data/ when :8000 is running.")
    t2 = log.append_turn(role="assistant", raw_text="Understood, will isolate in scratch/.")

    # Reload from disk to confirm zero-loss persistence
    reloaded = EpisodicLog(path=log_path)
    assert len(reloaded) == 2
    assert reloaded.get_turn(t1.turn_id).raw_text == t1.raw_text
    assert reloaded.get_turn(t2.turn_id).raw_text == t2.raw_text
    assert reloaded.recent_window_ids(current_turn=2, window_size=1) == {2}


def test_60_turn_coding_agent_2hop_constraint_rescue_and_verbatim_drilldown(tmp_path: Path):
    log = EpisodicLog(path=tmp_path / "coding_session.jsonl")
    t4 = log.append_turn(
        turn_id=4,
        role="user",
        raw_text="CRITICAL: Port 8000 daemon locks data/qdrant_local; always use scratch/ in benchmarks.",
        touched_nodes=["QdrantVectorStore"],
    )
    for t in range(5, 55):
        log.append_turn(turn_id=t, role="user", raw_text=f"UI polish turn {t}")

    graph = CausalStateGraph()
    graph.upsert_node(StateNode(node_id="data_dir_lock", validity=0.95, last_verified_turn=4, uncertainty=0.1))
    graph.upsert_node(StateNode(node_id="QdrantVectorStore", validity=0.90, last_verified_turn=4, uncertainty=0.2))
    graph.upsert_node(StateNode(node_id="IngestionService", validity=0.90, last_verified_turn=50, uncertainty=0.2))

    # 2-hop causal chain: data_dir_lock --CONFLICTS--> QdrantVectorStore --REQUIRES--> IngestionService
    graph.upsert_edge(CausalEdge(src="data_dir_lock", dst="QdrantVectorStore", kind=EdgeKind.CONFLICTS, weight=0.92))
    graph.upsert_edge(CausalEdge(src="QdrantVectorStore", dst="IngestionService", kind=EdgeKind.REQUIRES, weight=0.90))

    lock_atom = graph.add_memory_atom(
        MemoryAtom(
            mem_id="mem_lock_4",
            kind=MemoryKind.HARD_CONSTRAINT,
            summary="Port 8000 daemon holds lock on data/qdrant_local; use isolated scratch/ dir.",
            governed_nodes=["data_dir_lock", "QdrantVectorStore"],
            source_turn_id=t4.turn_id,
            created_turn=4,
            token_cost=45,
            surprise_severity=0.95,
        )
    )

    router = PrePlayRouter(episodic_log=log, graph=graph, recent_window_size=8)
    plan, capsule = router.prepare_turn(["IngestionService"], current_turn=55, token_budget=250, max_hops=2)

    assert plan.selected_expert == SystemExpert.CONFLICT_GUARD
    assert plan.p_post > plan.p_base
    assert len(plan.selected_memories) == 1
    assert plan.selected_memories[0].atom.mem_id == "mem_lock_4"
    assert "Turn #4" in capsule

    # O(1) verbatim drill-down recovers exact original turn
    raw_turn = router.drill_down_verbatim(lock_atom)
    assert raw_turn is not None
    assert "CRITICAL: Port 8000 daemon locks data/qdrant_local" in raw_turn.raw_text


def test_in_recent_window_and_superseded_memories_have_zero_gain():
    graph = CausalStateGraph()
    graph.upsert_node(StateNode(node_id="auth_api", validity=0.9, last_verified_turn=10, uncertainty=0.2))
    m_old = graph.add_memory_atom(
        MemoryAtom(
            mem_id="m_old",
            kind=MemoryKind.HARD_CONSTRAINT,
            summary="Use JWT v1",
            governed_nodes=["auth_api"],
            source_turn_id=2,
            created_turn=2,
            token_cost=30,
        )
    )
    graph.add_memory_atom(
        MemoryAtom(
            mem_id="m_recent",
            kind=MemoryKind.HARD_CONSTRAINT,
            summary="Switched to JWT v2",
            governed_nodes=["auth_api"],
            source_turn_id=10,
            created_turn=10,
            token_cost=30,
        ),
        supersedes_id=m_old.mem_id,
    )

    wm = AnalyticalCausalWorldModel()
    plan = wm.plan_preplay(graph, ["auth_api"], current_turn=11, recent_turn_ids={9, 10, 11})
    assert m_old.is_valid is False
    # m_recent is already inside recent_turn_ids -> Gain == 0 -> not redundantly re-injected!
    assert plan.selected_memories == []


def test_online_edge_gradient_strengthens_culprit_and_spares_innocent_parent():
    graph = CausalStateGraph()
    # Innocent parent: validity=1.0, freshness=1.0, uncertainty=0.0 -> e_p == 1.0 -> exact 0 gradient!
    graph.upsert_node(StateNode(node_id="innocent_parent", validity=1.0, last_verified_turn=20, uncertainty=0.0))
    # Culprit weak parent: validity=0.2, uncertainty=0.8 -> low e_p
    graph.upsert_node(StateNode(node_id="culprit_parent", validity=0.2, last_verified_turn=1, uncertainty=0.8))
    graph.upsert_node(StateNode(node_id="target_mod", validity=0.5, last_verified_turn=10, uncertainty=0.5))

    e_inno = graph.upsert_edge(CausalEdge(src="innocent_parent", dst="target_mod", kind=EdgeKind.REQUIRES, weight=0.60))
    e_culp = graph.upsert_edge(CausalEdge(src="culprit_parent", dst="target_mod", kind=EdgeKind.REQUIRES, weight=0.50))

    wm = AnalyticalCausalWorldModel()
    plan = wm.plan_preplay(graph, ["target_mod"], current_turn=20, recent_turn_ids=set())
    w_inno_before, w_culp_before = e_inno.weight, e_culp.weight

    # Environment reports hard failure y = 0.0
    wm.update_from_outcome(graph, plan, outcome_y=0.0, current_turn=20, lr=0.10)

    assert e_inno.weight == pytest.approx(w_inno_before, abs=1e-9)
    assert e_culp.weight > w_culp_before


def test_export_pyg_tensors_matches_section_4_3_dimensions():
    graph = CausalStateGraph()
    graph.upsert_node(StateNode(node_id="a", semantic_vec=[1.0, 0.0]))
    graph.upsert_node(StateNode(node_id="b", semantic_vec=[0.0, 1.0]))
    graph.upsert_edge(CausalEdge(src="a", dst="b", kind=EdgeKind.REQUIRES, weight=0.8))
    graph.add_memory_atom(
        MemoryAtom(
            mem_id="m1",
            kind=MemoryKind.FAILURE_SCAR,
            summary="Failed on edge case",
            governed_nodes=["a"],
            source_turn_id=3,
            created_turn=3,
            semantic_vec=[1.0, 0.0],
        )
    )
    payload = graph.export_pyg_tensors(query_vec=[1.0, 0.0], current_turn=10, recent_turn_ids={9, 10}, sem_dim=384)
    assert len(payload["entity_x"]) == 2
    assert len(payload["entity_x"][0]) == 384 + 8
    assert len(payload["memory_x"]) == 1
    assert len(payload["memory_x"][0]) == 384 + 9
    assert payload["edge_index_dict"][("entity", "requires", "entity")] == [[0], [1]]
    assert payload["edge_index_dict"][("memory", "governs", "entity")] == [[0], [0]]


def test_theorem_5_1_horizon_invariance_at_T_500():
    rng = random.Random(123)
    T = 500
    trials = 150
    compact_errs = 0
    rag_errs = 0
    ppcm_clean_errs = 0
    ppcm_noisy_errs = 0
    for _ in range(trials):
        r0 = run_horizon_trial(T, rng=rng, m_bits=8, rho=0.5, budget_slots=8, hop_distance=2, edge_noise=0.0)
        compact_errs += r0["err_compact"]
        rag_errs += r0["err_rag"]
        ppcm_clean_errs += r0["err_ppcm"]
        rn = run_horizon_trial(T, rng=rng, m_bits=8, rho=0.5, budget_slots=8, hop_distance=2, edge_noise=0.10)
        ppcm_noisy_errs += rn["err_ppcm"]

    lb = fano_lower_bound(T, m_bits=8, rho=0.5, b_bits=64)
    assert (compact_errs / trials) >= lb - 0.05
    assert (rag_errs / trials) >= 0.85
    assert (ppcm_clean_errs / trials) == 0.0
    assert (ppcm_noisy_errs / trials) <= 0.25  # Theorem 2 upper bound: H * eps = 2 * 0.10 = 0.20 (+ sampling margin)
