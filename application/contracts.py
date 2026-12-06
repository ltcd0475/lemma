"""Typed requests and responses shared by presentation adapters."""

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class IngestDocumentRequest:
    content: str
    file_name: str
    user_id: str = "local_user"
    file_bytes: bytes | None = None
    course_id: str = ""
    course_title: str = ""
    display_name: str = ""
    ingestion_config: dict[str, Any] | None = None
    depth_choice: str | None = None
    discipline_override: str | None = None
    language: str = ""


@dataclass(frozen=True)
class LessonRequest:
    user_id: str
    target_file: str
    target_section: str
    step_data: dict[str, Any] = field(default_factory=dict)
    language: str = "vi"
    cancel_event: Any = None
    workspace_telemetry: dict[str, Any] = field(default_factory=dict)
    course_id: str = ""


@dataclass(frozen=True)
class ResumeLessonRequest:
    user_id: str
    target_file: str
    target_section: str
    student_reply: str = ""
    action: str = "answer"
    selected_box: list[int] | None = None
    board_answer: str = ""
    language: str = "vi"
    cancel_event: Any = None
    playhead_commit: dict[str, Any] = field(default_factory=dict)
    workspace_telemetry: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PopFrameRequest:
    user_id: str
    target_file: str
    target_section: str
    resume_lesson: bool = False
    language: str = "vi"
    cancel_event: Any = None


@dataclass(frozen=True)
class QuestionRequest:
    user_id: str
    query: str
    mode: str
    target_file: str = ""
    target_section: str = ""
    annotated_image_b64: str = ""
    figure_id: str = ""
    widget_state: dict[str, Any] = field(default_factory=dict)
    board_context: dict[str, Any] = field(default_factory=dict)
    focused_element_id: str = ""
    language: str = "vi"
    course_id: str = ""
    playhead_commit: dict[str, Any] = field(default_factory=dict)
    workspace_telemetry: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class UIActionConfirmRequest:
    user_id: str
    action_id: str
    approved: bool
    session_id: str = ""


@dataclass(frozen=True)
class QuizRequest:
    user_id: str
    target_file: str
    target_section: str
    language: str = "vi"


@dataclass(frozen=True)
class GradeQuizRequest:
    user_id: str
    quiz: list[dict[str, Any]]
    answers: dict[str, int]
    language: str = "vi"


@dataclass(frozen=True)
class AnswerResult:
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DocumentSummary:
    file_name: str


@dataclass(frozen=True)
class CurriculumView:
    file_name: str
    table_of_contents: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class LearningProgress:
    total: int = 0
    learned: int = 0
    percent: float = 0.0


@dataclass(frozen=True)
class KnowledgeGraphView:
    nodes: list[dict[str, Any]] = field(default_factory=list)
    edges: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class ChatTurnView:
    query: str
    answer: str
    id: str = ""
    summary: str = ""
    file: str = ""
    section: str = ""
    timestamp: int | None = None
    is_lecture: bool = False


@dataclass(frozen=True)
class QuizView:
    questions: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None


@dataclass(frozen=True)
class GradingView:
    score: float
    correct: int
    total: int
    details: list[dict[str, Any]] = field(default_factory=list)
    weak_concepts: list[str] = field(default_factory=list)
    remediation_instruction: str = ""
    feedback: str = ""


@dataclass(frozen=True)
class SourceBriefingView:
    synopsis: str = ""
    key_themes: list[str] = field(default_factory=list)
    podcast_script: str = ""
    error: str | None = None

