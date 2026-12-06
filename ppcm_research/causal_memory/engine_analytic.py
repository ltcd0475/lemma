"""Zero-parameter analytical Pre-Play Causal World Model (Section 3 baseline & inductive bias)."""

from __future__ import annotations

import math
from typing import Iterable, Optional

from .graph_store import CausalStateGraph
from .types import (
    EdgeKind,
    MemoryAtom,
    MemoryKind,
    PrePlayPlan,
    ScoredMemory,
    StateNode,
    SystemExpert,
)


def _sigmoid(x: float) -> float:
    x_clamped = max(-30.0, min(30.0, x))
    return 1.0 / (1.0 + math.exp(-x_clamped))


class AnalyticalCausalWorldModel:
    """Differentiable Noisy-AND / Noisy-OR causal world model with Need x Gain memory selection."""

    def __init__(
        self,
        *,
        tau_0: float = 10.0,
        lambda_u: float = 0.35,
        gamma_0: float = -0.25,
        gamma_f: float = 3.20,
        gamma_i: float = 2.60,
        base_difficulty: float = 0.90,
        token_alpha: float = 0.50,
    ) -> None:
        self.tau_0 = tau_0
        self.lambda_u = lambda_u
        self.gamma_0 = gamma_0
        self.gamma_f = gamma_f
        self.gamma_i = gamma_i
        self.base_difficulty = base_difficulty
        self.token_alpha = token_alpha

    def freshness(self, node: StateNode, current_turn: int) -> float:
        delta_t = max(0, int(current_turn) - int(node.last_verified_turn))
        denom = max(0.1, self.tau_0 * max(0.1, node.stability))
        return 1.0 / (1.0 + (delta_t / denom))

    def effective_reliability(
        self,
        node: StateNode,
        current_turn: int,
        *,
        freshness_override: Optional[float] = None,
        uncertainty_override: Optional[float] = None,
    ) -> float:
        f_i = self.freshness(node, current_turn) if freshness_override is None else freshness_override
        u_i = node.uncertainty if uncertainty_override is None else uncertainty_override
        return max(0.0, min(1.0, node.validity * f_i * (1.0 - self.lambda_u * u_i)))

    def evaluate_targets(
        self,
        graph: CausalStateGraph,
        target_ids: Iterable[str],
        *,
        current_turn: int,
        recent_turn_ids: set[int],
        injected_mem_ids: Optional[set[str]] = None,
        max_hops: int = 2,
    ) -> tuple[float, float, float, float]:
        """Compute (p_pass, dep_readiness F, conflict_hazard I, max_bottleneck_uncertainty)."""
        injected = injected_mem_ids or set()
        cone = graph.extract_k_hop_cone(target_ids, max_hops=max_hops)
        targets: list[str] = cone["targets"]
        node_weights: dict[str, float] = cone["node_weights"]
        if not targets:
            return (0.85, 1.0, 0.0, 0.0)

        # Simulated refreshes from injected STATE_FACT memories
        refreshed_nodes: set[str] = set()
        for mid in injected:
            atom = graph.memories.get(mid)
            if atom and atom.is_valid and atom.kind == MemoryKind.STATE_FACT:
                refreshed_nodes.update(atom.governed_nodes)

        # 1. Dependency readiness F (Noisy-AND across backward REQUIRES cone)
        dep_prod = 1.0
        max_bottleneck_u = 0.0
        for nid, path_w in node_weights.items():
            if nid in targets:
                continue
            node = graph.nodes[nid]
            if nid in refreshed_nodes:
                e_i = self.effective_reliability(
                    node,
                    current_turn,
                    freshness_override=max(self.freshness(node, current_turn), 0.95),
                    uncertainty_override=0.5 * node.uncertainty,
                )
            else:
                e_i = self.effective_reliability(node, current_turn)
            dep_prod *= max(1e-4, 1.0 - path_w * (1.0 - e_i))
            max_bottleneck_u = max(max_bottleneck_u, path_w * node.uncertainty)

        # 2. Conflict / constraint hazard I (Noisy-OR across explicit CONFLICTS + active memories)
        safe_prod = 1.0
        for edge in cone["edges"]:
            if edge.kind == EdgeKind.CONFLICTS:
                src_node = graph.nodes[edge.src]
                # Check if any memory governing edge.src is already injected or in recent turns
                gov_mems = graph.memories_for_node(edge.src, valid_only=True)
                covered = any(
                    (m.mem_id in injected or m.source_turn_id in recent_turn_ids) for m in gov_mems
                )
                rho = 0.15 if covered else 1.0
                safe_prod *= max(1e-4, 1.0 - rho * edge.weight * src_node.validity)

        for atom in cone["memories"]:
            if atom.kind not in {MemoryKind.HARD_CONSTRAINT, MemoryKind.FAILURE_SCAR}:
                continue
            path_w = max((node_weights.get(nid, 0.0) for nid in atom.governed_nodes), default=0.0)
            if path_w <= 0.0:
                continue
            covered = atom.mem_id in injected or atom.source_turn_id in recent_turn_ids
            rho = 0.15 if covered else 1.0
            safe_prod *= max(1e-4, 1.0 - rho * path_w * atom.surprise_severity)

        conflict_i = max(0.0, min(0.999, 1.0 - safe_prod))
        z = self.gamma_0 + self.gamma_f * dep_prod - self.gamma_i * conflict_i - self.base_difficulty
        p_pass = _sigmoid(z)
        return (p_pass, dep_prod, conflict_i, max_bottleneck_u)

    def plan_preplay(
        self,
        graph: CausalStateGraph,
        target_ids: Iterable[str],
        *,
        current_turn: int,
        recent_turn_ids: set[int],
        token_budget: int = 400,
        max_hops: int = 2,
    ) -> PrePlayPlan:
        """Run counterfactual Need x Gain scoring and select Top-K memories + SystemExpert."""
        cone = graph.extract_k_hop_cone(target_ids, max_hops=max_hops)
        targets: list[str] = cone["targets"]
        node_weights: dict[str, float] = cone["node_weights"]
        node_paths: dict[str, list[str]] = cone["node_paths"]

        p_base, dep_f, conf_i, max_bu = self.evaluate_targets(
            graph,
            targets,
            current_turn=current_turn,
            recent_turn_ids=recent_turn_ids,
            injected_mem_ids=set(),
            max_hops=max_hops,
        )

        scored: list[ScoredMemory] = []
        for atom in cone["memories"]:
            if not atom.is_valid:
                continue
            best_nid = max(atom.governed_nodes, key=lambda n: node_weights.get(n, 0.0), default="")
            need = node_weights.get(best_nid, 0.0)
            if need <= 0.0:
                continue
            if atom.source_turn_id in recent_turn_ids:
                gain = 0.0
            else:
                p_with, _, _, _ = self.evaluate_targets(
                    graph,
                    targets,
                    current_turn=current_turn,
                    recent_turn_ids=recent_turn_ids,
                    injected_mem_ids={atom.mem_id},
                    max_hops=max_hops,
                )
                gain = max(0.0, p_with - p_base)
            cost_factor = max(1.0, float(atom.token_cost)) ** self.token_alpha
            score = (need * gain) / cost_factor
            scored.append(
                ScoredMemory(
                    atom=atom,
                    need=need,
                    gain=gain,
                    score=score,
                    causal_path=list(node_paths.get(best_nid, [best_nid])),
                )
            )

        scored.sort(key=lambda s: s.score, reverse=True)
        selected: list[ScoredMemory] = []
        used_tokens = 0
        for item in scored:
            if item.score <= 1e-6:
                continue
            if used_tokens + item.atom.token_cost <= token_budget:
                selected.append(item)
                used_tokens += item.atom.token_cost

        selected_ids = {s.atom.mem_id for s in selected}
        p_post, _, _, _ = self.evaluate_targets(
            graph,
            targets,
            current_turn=current_turn,
            recent_turn_ids=recent_turn_ids,
            injected_mem_ids=selected_ids,
            max_hops=max_hops,
        )

        if conf_i >= 0.45:
            expert = SystemExpert.CONFLICT_GUARD
        elif max_bu >= 0.55:
            expert = SystemExpert.EXPLORER_PROBE
        elif dep_f < 0.65:
            expert = SystemExpert.VERIFIER_SANDBOX
        else:
            expert = SystemExpert.FAST_DIRECT

        return PrePlayPlan(
            target_nodes=targets,
            p_base=p_base,
            p_post=p_post,
            dep_readiness=dep_f,
            conflict_hazard=conf_i,
            max_bottleneck_uncertainty=max_bu,
            selected_expert=expert,
            selected_memories=selected,
            all_scored_memories=scored,
            total_tokens=used_tokens,
        )

    def update_from_outcome(
        self,
        graph: CausalStateGraph,
        plan: PrePlayPlan,
        *,
        outcome_y: float,
        current_turn: int,
        lr: float = 0.08,
    ) -> None:
        """Closed-form projected SGD on REQUIRES/CONFLICTS edge weights + blame attribution."""
        y = max(0.0, min(1.0, float(outcome_y)))
        p_hat = max(1e-5, min(1.0 - 1e-5, plan.p_post))
        err = p_hat - y

        for tid in plan.target_nodes:
            target = graph.nodes.get(tid)
            if target is None:
                continue

            # Update incoming REQUIRES edges via closed-form gradient
            req_edges = graph.incoming_edges(tid, EdgeKind.REQUIRES)
            blame_weights: list[tuple[StateNode, float]] = []
            for edge in req_edges:
                parent = graph.nodes[edge.src]
                e_p = self.effective_reliability(parent, current_turn)
                denom = max(1e-4, 1.0 - edge.weight * (1.0 - e_p))
                # Notice: if e_p == 1.0 (parent fully solid), (1 - e_p) == 0 -> exact 0 gradient!
                grad_w = err * self.gamma_f * plan.dep_readiness * (-(1.0 - e_p) / denom)
                edge.weight = max(0.05, min(0.98, edge.weight - lr * grad_w))
                blame_weights.append((parent, edge.weight * (1.0 - e_p) * (0.5 + parent.uncertainty)))

            # Update incoming CONFLICTS edges
            conf_edges = graph.incoming_edges(tid, EdgeKind.CONFLICTS)
            selected_ids = {s.atom.mem_id for s in plan.selected_memories}
            for edge in conf_edges:
                src_node = graph.nodes[edge.src]
                gov_mems = graph.memories_for_node(edge.src, valid_only=True)
                rho = 0.15 if any(m.mem_id in selected_ids for m in gov_mems) else 1.0
                psi = src_node.validity
                denom = max(1e-4, 1.0 - rho * edge.weight * psi)
                grad_w = err * (-self.gamma_i) * (1.0 - plan.conflict_hazard) * ((rho * psi) / denom)
                edge.weight = max(0.05, min(0.98, edge.weight - lr * grad_w))

            # Blame attribution on failure
            if y < 0.5 and blame_weights:
                total_b = sum(b for _, b in blame_weights) + 1e-6
                for parent, raw_b in blame_weights:
                    beta = raw_b / total_b
                    parent.validity = max(0.08, parent.validity - 0.20 * beta)

            # Update target node state after real environment feedback
            target.last_verified_turn = current_turn
            target.edits_since_verified = 0
            target.uncertainty = max(0.05, 0.50 * target.uncertainty)
            if y >= 0.5:
                target.validity = min(0.98, target.validity + 0.40 * y * (1.0 - target.validity))
            else:
                target.validity = max(0.08, 0.70 * target.validity)
                target.past_fail_count += 1
