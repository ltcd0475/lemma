"""Framework-neutral progress events emitted by long-running use cases."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class EventKind(str, Enum):
    STATUS = "status"
    AGENT_START = "agent_start"
    TOKEN_DELTA = "token_delta"
    CHUNK = "chunk"
    AGENT_END = "agent_end"
    VISUAL_ACTION = "visual_action"
    BOARD_ACTION = "board_action"
    UI_ACTION = "ui_action"
    SOCRATIC_CHECKPOINT = "socratic_checkpoint"
    FINAL = "final"
    ERROR = "error"
    TRACE = "trace"


@dataclass(frozen=True)
class ApplicationEvent:
    kind: EventKind
    message: str = ""
    content: str = ""
    agent_name: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)

    @property
    def is_terminal(self) -> bool:
        """Return whether consumers must stop reading the current operation."""
        return self.kind in {EventKind.FINAL, EventKind.ERROR, EventKind.SOCRATIC_CHECKPOINT}
