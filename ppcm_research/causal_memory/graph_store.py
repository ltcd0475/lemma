"""Tier-2 sparse heterogeneous causal state graph with K-hop cone extraction and PyG tensor export."""

from __future__ import annotations

import math
from collections import deque
from typing import Any, Iterable, Optional

from .types import CausalEdge, EdgeKind, MemoryAtom, MemoryKind, StateNode


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 1e-12 or nb <= 1e-12:
        return 0.0
    return max(-1.0, min(1.0, dot / (na * nb)))


def _pad_or_trim(vec: list[float], dim: int) -> list[float]:
    if len(vec) == dim:
        return list(vec)
    if len(vec) > dim:
        return list(vec[:dim])
    return list(vec) + [0.0] * (dim - len(vec))


class CausalStateGraph:
    """In-memory sparse heterogeneous causal graph ready for Analytical PPCM and PyG HeteroData."""

    def __init__(self) -> None:
        self.nodes: dict[str, StateNode] = {}
        self.edges: dict[tuple[str, str, EdgeKind], CausalEdge] = {}
        self.memories: dict[str, MemoryAtom] = {}
        self._in_edges: dict[str, list[CausalEdge]] = {}
        self._out_edges: dict[str, list[CausalEdge]] = {}
        self._mem_by_node: dict[str, list[str]] = {}

    def upsert_node(self, node: StateNode) -> StateNode:
        self.nodes[node.node_id] = node
        self._in_edges.setdefault(node.node_id, [])
        self._out_edges.setdefault(node.node_id, [])
        self._mem_by_node.setdefault(node.node_id, [])
        return node

    def ensure_node(self, node_id: str, **kwargs: Any) -> StateNode:
        if node_id not in self.nodes:
            self.upsert_node(StateNode(node_id=node_id, label=kwargs.pop("label", node_id), **kwargs))
        return self.nodes[node_id]

    def upsert_edge(self, edge: CausalEdge) -> CausalEdge:
        self.ensure_node(edge.src)
        self.ensure_node(edge.dst)
        key = (edge.src, edge.dst, edge.kind)
        if key in self.edges:
            existing = self.edges[key]
            existing.weight = edge.weight
            existing.co_fail_count = max(existing.co_fail_count, edge.co_fail_count)
            return existing
        self.edges[key] = edge
        self._out_edges[edge.src].append(edge)
        self._in_edges[edge.dst].append(edge)
        return edge

    def add_memory_atom(self, atom: MemoryAtom, *, supersedes_id: Optional[str] = None) -> MemoryAtom:
        if supersedes_id and supersedes_id in self.memories:
            old = self.memories[supersedes_id]
            old.is_valid = False
            old.superseded_by = atom.mem_id
        self.memories[atom.mem_id] = atom
        for nid in atom.governed_nodes:
            self.ensure_node(nid)
            if atom.mem_id not in self._mem_by_node[nid]:
                self._mem_by_node[nid].append(atom.mem_id)
        return atom

    def incoming_edges(self, node_id: str, kind: Optional[EdgeKind] = None) -> list[CausalEdge]:
        edges = self._in_edges.get(node_id, [])
        if kind is None:
            return list(edges)
        return [e for e in edges if e.kind == kind]

    def outgoing_edges(self, node_id: str, kind: Optional[EdgeKind] = None) -> list[CausalEdge]:
        edges = self._out_edges.get(node_id, [])
        if kind is None:
            return list(edges)
        return [e for e in edges if e.kind == kind]

    def memories_for_node(self, node_id: str, *, valid_only: bool = True) -> list[MemoryAtom]:
        atoms = [self.memories[mid] for mid in self._mem_by_node.get(node_id, []) if mid in self.memories]
        if valid_only:
            return [a for a in atoms if a.is_valid]
        return atoms

    def extract_k_hop_cone(
        self,
        target_ids: Iterable[str],
        *,
        max_hops: int = 2,
        hop_decay: float = 0.65,
    ) -> dict[str, Any]:
        """Traverse backward along REQUIRES and CONFLICTS edges to build the local causal cone."""
        targets = [tid for tid in target_ids if tid in self.nodes]
        best_path_weight: dict[str, float] = {tid: 1.0 for tid in targets}
        best_path_nodes: dict[str, list[str]] = {tid: [tid] for tid in targets}
        queue: deque[tuple[str, int, float, list[str]]] = deque(
            (tid, 0, 1.0, [tid]) for tid in targets
        )

        while queue:
            curr, depth, strength, path = queue.popleft()
            if depth >= max_hops:
                continue
            for edge in self._in_edges.get(curr, []):
                if edge.kind not in {EdgeKind.REQUIRES, EdgeKind.CONFLICTS, EdgeKind.CO_FAILED}:
                    continue
                step_factor = 1.0 if depth == 0 else hop_decay
                cand_w = strength * edge.weight * step_factor
                prev_w = best_path_weight.get(edge.src, 0.0)
                if cand_w > prev_w + 1e-6:
                    best_path_weight[edge.src] = cand_w
                    new_path = [edge.src] + path
                    best_path_nodes[edge.src] = new_path
                    queue.append((edge.src, depth + 1, cand_w, new_path))

        cone_nodes = set(best_path_weight.keys())
        cone_edges = [
            e for e in self.edges.values() if e.src in cone_nodes and e.dst in cone_nodes
        ]
        candidate_mems: dict[str, MemoryAtom] = {}
        for nid in cone_nodes:
            for atom in self.memories_for_node(nid, valid_only=True):
                candidate_mems[atom.mem_id] = atom

        return {
            "targets": targets,
            "node_weights": best_path_weight,
            "node_paths": best_path_nodes,
            "edges": cone_edges,
            "memories": list(candidate_mems.values()),
        }

    def export_pyg_tensors(
        self,
        *,
        query_vec: list[float],
        current_turn: int,
        recent_turn_ids: set[int],
        sem_dim: int = 384,
    ) -> dict[str, Any]:
        """Export pure-Python tensor payloads matching HeteroData spec in Section 4.3."""
        ent_ids = sorted(self.nodes.keys())
        ent_index = {nid: idx for idx, nid in enumerate(ent_ids)}
        mem_ids = sorted(self.memories.keys())
        mem_index = {mid: idx for idx, mid in enumerate(mem_ids)}

        q_vec = _pad_or_trim(query_vec, sem_dim)
        ent_x: list[list[float]] = []
        for nid in ent_ids:
            n = self.nodes[nid]
            sem = _pad_or_trim(n.semantic_vec, sem_dim)
            dyn = [
                float(n.validity),
                math.log1p(max(0, current_turn - n.last_verified_turn)) / 5.0,
                math.log1p(max(0, n.edits_since_verified)) / 3.0,
                float(n.uncertainty),
                math.log1p(max(0, n.past_fail_count)) / 3.0,
                math.log1p(len(self._in_edges.get(nid, []))) / 4.0,
                math.log1p(len(self._out_edges.get(nid, []))) / 4.0,
                _cosine(sem, q_vec),
            ]
            ent_x.append(sem + dyn)

        mem_x: list[list[float]] = []
        for mid in mem_ids:
            m = self.memories[mid]
            sem = _pad_or_trim(m.semantic_vec, sem_dim)
            kind_onehot = [
                1.0 if m.kind == MemoryKind.HARD_CONSTRAINT else 0.0,
                1.0 if m.kind == MemoryKind.FAILURE_SCAR else 0.0,
                1.0 if m.kind == MemoryKind.STATE_FACT else 0.0,
            ]
            meta = kind_onehot + [
                math.log1p(max(0, current_turn - m.created_turn)) / 5.0,
                1.0 if m.is_valid else 0.0,
                float(m.surprise_severity),
                float(m.token_cost) / 250.0,
                1.0 if m.source_turn_id in recent_turn_ids else 0.0,
                _cosine(sem, q_vec),
            ]
            mem_x.append(sem + meta)

        req_src, req_dst = [], []
        cof_src, cof_dst = [], []
        for e in self.edges.values():
            if e.kind == EdgeKind.REQUIRES:
                req_src.append(ent_index[e.src])
                req_dst.append(ent_index[e.dst])
            elif e.kind in {EdgeKind.CO_FAILED, EdgeKind.CONFLICTS}:
                cof_src.append(ent_index[e.src])
                cof_dst.append(ent_index[e.dst])

        gov_src, gov_dst = [], []
        sup_src, sup_dst = [], []
        for mid in mem_ids:
            m = self.memories[mid]
            for nid in m.governed_nodes:
                if nid in ent_index:
                    gov_src.append(mem_index[mid])
                    gov_dst.append(ent_index[nid])
            if m.superseded_by and m.superseded_by in mem_index:
                sup_src.append(mem_index[m.superseded_by])
                sup_dst.append(mem_index[mid])

        return {
            "entity_ids": ent_ids,
            "memory_ids": mem_ids,
            "entity_x": ent_x,
            "memory_x": mem_x,
            "edge_index_dict": {
                ("entity", "requires", "entity"): [req_src, req_dst],
                ("entity", "co_failed", "entity"): [cof_src, cof_dst],
                ("memory", "governs", "entity"): [gov_src, gov_dst],
                ("memory", "supersedes", "memory"): [sup_src, sup_dst],
            },
        }
