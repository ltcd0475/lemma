"""Core domain-agnostic data structures for Pre-Play Causal Memory (PPCM)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol, Sequence


class EdgeKind(str, Enum):
    REQUIRES = "requires"
    CONFLICTS = "conflicts"
    SUPPORTS = "supports"
    CO_FAILED = "co_failed"


class MemoryKind(str, Enum):
    HARD_CONSTRAINT = "hard_constraint"
    FAILURE_SCAR = "failure_scar"
    STATE_FACT = "state_fact"


class SystemExpert(str, Enum):
    EXPLORER_PROBE = "explorer_probe"
    CONFLICT_GUARD = "conflict_guard"
    VERIFIER_SANDBOX = "verifier_sandbox"
    FAST_DIRECT = "fast_direct"


@dataclass
class EpisodicTurn:
    turn_id: int
    role: str
    raw_text: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    exit_code: int | None = None
    touched_nodes: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class StateNode:
    node_id: str
    label: str = ""
    validity: float = 0.70
    last_verified_turn: int = 0
    stability: float = 1.0
    edits_since_verified: int = 0
    uncertainty: float = 0.70
    past_fail_count: int = 0
    semantic_vec: list[float] = field(default_factory=list)


@dataclass
class CausalEdge:
    src: str
    dst: str
    kind: EdgeKind
    weight: float = 0.75
    created_turn: int = 0
    co_fail_count: int = 0


@dataclass
class MemoryAtom:
    mem_id: str
    kind: MemoryKind
    summary: str
    governed_nodes: list[str]
    source_turn_id: int
    created_turn: int
    token_cost: int = 50
    surprise_severity: float = 0.85
    is_valid: bool = True
    superseded_by: str | None = None
    semantic_vec: list[float] = field(default_factory=list)


@dataclass
class ScoredMemory:
    atom: MemoryAtom
    need: float
    gain: float
    score: float
    causal_path: list[str] = field(default_factory=list)


@dataclass
class PrePlayPlan:
    target_nodes: list[str]
    p_base: float
    p_post: float
    dep_readiness: float
    conflict_hazard: float
    max_bottleneck_uncertainty: float
    selected_expert: SystemExpert
    selected_memories: list[ScoredMemory]
    all_scored_memories: list[ScoredMemory]
    total_tokens: int


class DomainAdapter(Protocol):
    def extract_target_nodes(self, task_input: str, context_meta: dict[str, Any]) -> Sequence[str]:
        ...

    def render_capsule(self, plan: PrePlayPlan) -> str:
        ...

    def evaluate_outcome(self, execution_result: dict[str, Any]) -> float:
        ...
