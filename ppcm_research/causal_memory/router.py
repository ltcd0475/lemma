"""KV-cache-safe Pre-Play Router combining Tier-1 EpisodicLog and Tier-2 CausalStateGraph."""

from __future__ import annotations

from typing import Iterable, Optional

from .engine_analytic import AnalyticalCausalWorldModel
from .episodic_log import EpisodicLog
from .graph_store import CausalStateGraph
from .types import EpisodicTurn, MemoryAtom, PrePlayPlan


class PrePlayRouter:
    """Selects counterfactual memories, renders tail capsules, and supports verbatim drill-down."""

    def __init__(
        self,
        *,
        episodic_log: EpisodicLog,
        graph: CausalStateGraph,
        world_model: Optional[AnalyticalCausalWorldModel] = None,
        recent_window_size: int = 8,
    ) -> None:
        self.episodic_log = episodic_log
        self.graph = graph
        self.world_model = world_model or AnalyticalCausalWorldModel()
        self.recent_window_size = recent_window_size

    def prepare_turn(
        self,
        target_nodes: Iterable[str],
        *,
        current_turn: int,
        token_budget: int = 400,
        max_hops: int = 2,
    ) -> tuple[PrePlayPlan, str]:
        recent_ids = self.episodic_log.recent_window_ids(current_turn, self.recent_window_size)
        plan = self.world_model.plan_preplay(
            self.graph,
            target_nodes,
            current_turn=current_turn,
            recent_turn_ids=recent_ids,
            token_budget=token_budget,
            max_hops=max_hops,
        )
        capsule = self.render_capsule(plan)
        return plan, capsule

    def render_capsule(self, plan: PrePlayPlan) -> str:
        lines = [
            f"[PRE-PLAY EXPERT: {plan.selected_expert.value.upper()} | "
            f"p_base={plan.p_base:.2f} -> p_post={plan.p_post:.2f}]"
        ]
        for item in plan.selected_memories:
            path_str = " -> ".join(item.causal_path)
            lines.append(
                f"- [Turn #{item.atom.source_turn_id} | {item.atom.kind.value} | "
                f"EVB={item.need * item.gain:.3f} | {path_str}] {item.atom.summary}"
            )
        return "\n".join(lines)

    def drill_down_verbatim(self, atom: MemoryAtom) -> Optional[EpisodicTurn]:
        """O(1) pointer jump into Tier-1 cold episodic log for exact verbatim conversation text."""
        return self.episodic_log.get_turn(atom.source_turn_id)
