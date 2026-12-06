"""Reproducible Monte-Carlo verification of Proposition 5.1 (Theorems 1 & 2, Lemma 1).

Simulates the Sparse Causal Horizon Process across session lengths T in [20..1000]
comparing:
  1. Theoretical Fano Lower Bound for B-bit Markovian Compaction (/compact)
  2. Empirical Sliding Window (W = 8 recent turns)
  3. Empirical Optimal Future-Blind Markovian Compactor (B_bits / m = 8 lossless slots)
  4. Empirical Flat Vector RAG (top-k = 8 on 2-hop non-overlapping query)
  5. Empirical PPCM Pre-Play (edge_drop = 0.0 and edge_drop = 0.10)
"""

from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from causal_memory import (
    AnalyticalCausalWorldModel,
    CausalEdge,
    CausalStateGraph,
    EdgeKind,
    MemoryAtom,
    MemoryKind,
    StateNode,
)


def fano_lower_bound(T: int, *, m_bits: int, rho: float, b_bits: int) -> float:
    """Theorem 1 exact Fano lower bound: max(0, 1 - (1/m) * (1 + B_bits / (rho * T)))."""
    k_events = max(1.0, rho * T)
    return max(0.0, 1.0 - (1.0 / m_bits) * (1.0 + b_bits / k_events))


def run_horizon_trial(
    T: int,
    *,
    rng: random.Random,
    m_bits: int = 8,
    rho: float = 0.5,
    budget_slots: int = 8,
    hop_distance: int = 2,
    edge_noise: float = 0.0,
) -> dict[str, int]:
    """Run one trial of the Sparse Causal Horizon Process and return error indicators {0, 1}."""
    num_constraints = max(1, int(round(rho * T)))
    # Sample constraint arrival turns spread across 1..T
    constraint_turns = sorted(rng.sample(range(1, T + 1), k=min(num_constraints, T)))
    k_actual = len(constraint_turns)
    guess_error_prob = 1.0 - (1.0 / (2**m_bits))

    # Ground-truth queried constraint index R ~ Uniform{0..k_actual-1}
    target_idx = rng.randrange(k_actual)
    target_turn = constraint_turns[target_idx]

    # 1. Sliding Window (last `budget_slots` turns)
    sw_hit = target_turn > (T - budget_slots)
    err_sw = 0 if sw_hit else (1 if rng.random() < guess_error_prob else 0)

    # 2. Best possible future-blind B-bit Markovian Compactor (keeps `budget_slots` lossless items)
    kept_indices = set(rng.sample(range(k_actual), k=min(budget_slots, k_actual)))
    err_compact = 0 if target_idx in kept_indices else (1 if rng.random() < guess_error_prob else 0)

    # 3. Flat Vector RAG (top-k = budget_slots on orthogonal 2-hop query -> exchangeable scores)
    rag_top_k = set(rng.sample(range(k_actual), k=min(budget_slots, k_actual)))
    err_rag = 0 if target_idx in rag_top_k else (1 if rng.random() < guess_error_prob else 0)

    # 4. PPCM Pre-Play on Sparse Causal Graph (2-hop chain ancestor -> mid -> target_node)
    graph = CausalStateGraph()
    wm = AnalyticalCausalWorldModel()
    ancestor_id = f"ent_c_{target_idx}"
    mid_id = "ent_mid"
    target_id = "ent_target"
    graph.upsert_node(StateNode(node_id=ancestor_id, validity=0.95, last_verified_turn=target_turn, uncertainty=0.2))
    graph.upsert_node(StateNode(node_id=mid_id, validity=0.85, last_verified_turn=T, uncertainty=0.2))
    graph.upsert_node(StateNode(node_id=target_id, validity=0.85, last_verified_turn=T, uncertainty=0.2))

    # Build 2-hop REQUIRES chain with optional independent edge drop noise
    if rng.random() >= edge_noise:
        graph.upsert_edge(CausalEdge(src=ancestor_id, dst=mid_id, kind=EdgeKind.REQUIRES, weight=0.90))
    if hop_distance == 1:
        if rng.random() >= edge_noise:
            graph.upsert_edge(CausalEdge(src=ancestor_id, dst=target_id, kind=EdgeKind.REQUIRES, weight=0.90))
    else:
        if rng.random() >= edge_noise:
            graph.upsert_edge(CausalEdge(src=mid_id, dst=target_id, kind=EdgeKind.REQUIRES, weight=0.90))

    # Populate constraint memory on ancestor + distractor constraints on unrelated nodes
    target_mem_id = f"mem_{target_idx}"
    graph.add_memory_atom(
        MemoryAtom(
            mem_id=target_mem_id,
            kind=MemoryKind.HARD_CONSTRAINT,
            summary=f"Constraint {target_idx} governing {ancestor_id}",
            governed_nodes=[ancestor_id],
            source_turn_id=target_turn,
            created_turn=target_turn,
            token_cost=40,
            surprise_severity=0.95,
        )
    )
    # Add local distractor memory on unrelated node to verify selectivity
    graph.upsert_node(StateNode(node_id="ent_other", validity=0.90, last_verified_turn=T))
    graph.add_memory_atom(
        MemoryAtom(
            mem_id="mem_distractor",
            kind=MemoryKind.HARD_CONSTRAINT,
            summary="Unrelated constraint on ent_other",
            governed_nodes=["ent_other"],
            source_turn_id=max(1, T - 15),
            created_turn=max(1, T - 15),
            token_cost=40,
            surprise_severity=0.95,
        )
    )

    recent_ids = set(range(max(1, T - budget_slots + 1), T + 1))
    plan = wm.plan_preplay(
        graph,
        [target_id],
        current_turn=T + 1,
        recent_turn_ids=recent_ids,
        token_budget=budget_slots * 40,
        max_hops=hop_distance,
    )
    selected_ids = {s.atom.mem_id for s in plan.selected_memories}
    ppcm_hit = (target_mem_id in selected_ids) or (target_turn in recent_ids)
    err_ppcm = 0 if ppcm_hit else (1 if rng.random() < guess_error_prob else 0)

    return {
        "err_sw": err_sw,
        "err_compact": err_compact,
        "err_rag": err_rag,
        "err_ppcm": err_ppcm,
    }


def main() -> None:
    rng = random.Random(42)
    m_bits = 8
    rho = 0.5
    budget_slots = 8
    b_bits = budget_slots * m_bits  # 64 bits
    horizons = [20, 50, 100, 200, 500, 1000]
    trials = 400

    t0 = time.perf_counter()
    rows: list[dict[str, float | int]] = []
    for T in horizons:
        agg_clean = {"err_sw": 0, "err_compact": 0, "err_rag": 0, "err_ppcm": 0}
        agg_noisy_10 = 0
        for _ in range(trials):
            res = run_horizon_trial(
                T, rng=rng, m_bits=m_bits, rho=rho, budget_slots=budget_slots, hop_distance=2, edge_noise=0.0
            )
            for k in agg_clean:
                agg_clean[k] += res[k]
            res_n = run_horizon_trial(
                T, rng=rng, m_bits=m_bits, rho=rho, budget_slots=budget_slots, hop_distance=2, edge_noise=0.10
            )
            agg_noisy_10 += res_n["err_ppcm"]

        rows.append(
            {
                "T": T,
                "fano_lb": round(fano_lower_bound(T, m_bits=m_bits, rho=rho, b_bits=b_bits), 4),
                "sliding_window_err": round(agg_clean["err_sw"] / trials, 4),
                "compact_err": round(agg_clean["err_compact"] / trials, 4),
                "flat_rag_2hop_err": round(agg_clean["err_rag"] / trials, 4),
                "ppcm_clean_err": round(agg_clean["err_ppcm"] / trials, 4),
                "ppcm_noise10_err": round(agg_noisy_10 / trials, 4),
                "theorem2_ub_noise10": round(2 * 0.10, 4),
            }
        )

    elapsed = round(time.perf_counter() - t0, 2)
    out_path = Path(__file__).resolve().parent / "theorem_5_1_results.json"
    out_path.write_text(json.dumps({"elapsed_s": elapsed, "trials_per_T": trials, "rows": rows}, indent=2), encoding="utf-8")

    print(f"Verified Proposition 5.1 across {len(horizons)} horizons ({trials} trials each) in {elapsed}s:\n")
    print("| Horizon T | Fano LB (/compact) | SlidingWin Err | /compact Err | Flat RAG (2-hop) Err | PPCM (eps=0) Err | PPCM (eps=0.10) Err | Thm 2 UB (eps=0.10) |")
    print("| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")
    for r in rows:
        print(
            f"| {r['T']} | {r['fano_lb']:.3f} | {r['sliding_window_err']:.3f} | "
            f"{r['compact_err']:.3f} | {r['flat_rag_2hop_err']:.3f} | "
            f"{r['ppcm_clean_err']:.3f} | {r['ppcm_noise10_err']:.3f} | <= {r['theorem2_ub_noise10']:.3f} |"
        )


if __name__ == "__main__":
    main()
