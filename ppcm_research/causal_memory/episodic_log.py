"""Tier-1 append-only verbatim episodic store (0 LLM tokens, lossless drill-down via turn_id)."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any, Optional

from .types import EpisodicTurn


class EpisodicLog:
    """Lossless append-only conversation and tool-execution log with O(1) turn lookup."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self._path = Path(path) if path is not None else None
        self._turns: dict[int, EpisodicTurn] = {}
        self._next_turn_id: int = 1
        if self._path is not None and self._path.exists():
            self._load_existing()

    def _load_existing(self) -> None:
        assert self._path is not None
        with self._path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                turn = EpisodicTurn(
                    turn_id=int(row["turn_id"]),
                    role=str(row["role"]),
                    raw_text=str(row["raw_text"]),
                    tool_calls=list(row.get("tool_calls") or []),
                    exit_code=row.get("exit_code"),
                    touched_nodes=list(row.get("touched_nodes") or []),
                    metadata=dict(row.get("metadata") or {}),
                )
                self._turns[turn.turn_id] = turn
                self._next_turn_id = max(self._next_turn_id, turn.turn_id + 1)

    def append_turn(
        self,
        *,
        role: str,
        raw_text: str,
        turn_id: Optional[int] = None,
        tool_calls: Optional[list[dict[str, Any]]] = None,
        exit_code: Optional[int] = None,
        touched_nodes: Optional[list[str]] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> EpisodicTurn:
        tid = self._next_turn_id if turn_id is None else int(turn_id)
        self._next_turn_id = max(self._next_turn_id, tid + 1)
        turn = EpisodicTurn(
            turn_id=tid,
            role=role,
            raw_text=raw_text,
            tool_calls=list(tool_calls or []),
            exit_code=exit_code,
            touched_nodes=list(touched_nodes or []),
            metadata=dict(metadata or {}),
        )
        self._turns[tid] = turn
        if self._path is not None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(asdict(turn), ensure_ascii=False) + "\n")
        return turn

    def get_turn(self, turn_id: int) -> Optional[EpisodicTurn]:
        return self._turns.get(int(turn_id))

    def recent_window_ids(self, current_turn: int, window_size: int = 8) -> set[int]:
        if window_size <= 0:
            return set()
        lo = max(1, int(current_turn) - int(window_size) + 1)
        return {tid for tid in self._turns if lo <= tid <= current_turn}

    def __len__(self) -> int:
        return len(self._turns)
