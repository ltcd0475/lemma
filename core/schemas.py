import copy
import math
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing import List, Optional, Dict, Any, Literal


class DocumentType(str, Enum):
    """Categorization of ingested documents."""
    PAPER = "PAPER"
    BOOK = "BOOK"
    SLIDE = "SLIDE"


class SubSectionNode(BaseModel):
    """Granular subsection within a section (for books or detailed papers)."""
    title: str = Field(description="Title of the subsection (e.g., '1.2.1 Stochastic Gradient Descent')")
    start_page: int = Field(description="1-based starting page number")
    end_page: int = Field(description="1-based ending page number")
    is_same_page: bool = Field(default=False, description="Flag indicating if subsection shares a page with adjacent siblings")


class SectionNode(BaseModel):
    """Section within a chapter or topic."""
    title: str = Field(description="Title of the section (e.g., '1.2 Optimization' or 'Slide 4: Loss Function')")
    start_page: int = Field(description="1-based starting page number")
    end_page: int = Field(description="1-based ending page number")
    subsections: Optional[List[SubSectionNode]] = Field(
        default_factory=list,
        description="List of granular subsections for BOOK or detailed PAPER",
    )
    is_same_page: bool = Field(default=False, description="Flag indicating if section shares a page with siblings")


class ChapterOrTopicNode(BaseModel):
    """Top-level chapter for BOOK, major section for PAPER, or topic for SLIDE."""
    name: str = Field(description="Chapter name for BOOK, Major Section for PAPER, or Topic for SLIDE")
    start_page: int = Field(description="1-based starting page number")
    end_page: int = Field(description="1-based ending page number")
    sections: List[SectionNode] = Field(
        default_factory=list,
        description="List of child sections within this chapter or topic",
    )


class DocumentStructure(BaseModel):
    """Hierarchical document outline tree extracted via multimodal vision or parsing."""
    document_type: DocumentType = Field(description="Classified document category: PAPER, BOOK, or SLIDE")
    document_title: str = Field(description="Exact canonical title of the document")
    total_pages: int = Field(description="Total number of pages detected in the document")
    summary: str = Field(default="", description="Concise 2-3 sentence pedagogical overview of the document")
    hierarchy: List[ChapterOrTopicNode] = Field(default_factory=list, description="Hierarchical outline tree of the document")



class PedagogicalRelationType(str, Enum):
    """Standardized pedagogical relation types for the knowledge graph."""
    PREREQUISITE_OF = "PREREQUISITE_OF"
    RELATES_TO = "RELATES_TO"
    PART_OF = "PART_OF"
    DESCRIBES = "DESCRIBES"
    VERSUS = "VERSUS"
    EXEMPLIFIES = "EXEMPLIFIES"
    APPLIED_IN = "APPLIED_IN"


PedagogicalRelation = PedagogicalRelationType


class ConceptExtract(BaseModel):
    """Extracted concept candidate with multilingual alignment and contextual provenance."""
    name_en: str = Field(description="Canonical English name of the concept")
    name_vn: Optional[str] = Field(default=None, description="Vietnamese equivalent or alias")
    acronym: Optional[str] = Field(default=None, description="Acronym or abbreviation (e.g., CNN, SGD, RNN)")
    context_snippet: str = Field(default="", description="Verbatim text context where the concept appears")
    source_location: str = Field(default="", description="Source locator pointer (e.g., slide:12, pdf:p4)")


class Concept(BaseModel):
    """Knowledge graph concept node model with canonical name and alias resolution."""
    id: Optional[str] = Field(default=None, description="Unique node identifier")
    name: Optional[str] = Field(default=None, description="Display name of the concept")
    canonical_name: str = Field(default="", description="Canonical English identifier for the concept")
    display_label: Optional[str] = Field(default=None, description="Friendly Vietnamese label for UI display")
    aliases: List[str] = Field(default_factory=list, description="List of synonymous aliases and abbreviations")
    type: str = Field(default="concept", description="Concept category or ontological type")
    description: str = Field(default="", description="Summary definition of the concept")
    is_main: bool = Field(default=False, description="Flag indicating if concept is a primary subject of the section")
    source_locators: List[str] = Field(default_factory=list, description="List of source locations where this concept occurs")



BeatArchetype = Literal[
    "intuition",
    "definition_formula",
    "derivation_proof",
    "worked_example",
    "algorithm_trace",
    "comparison",
    "synthesis",
]

DepthMode = Literal["deep", "express"]


class TeachingBeat(BaseModel):
    """Adaptive pedagogical beat sliced from stitched section Markdown."""
    beat_id: str = Field(description="Unique beat identifier within the section")
    title: str = Field(description="Short Vietnamese pedagogical title for this beat")
    title_en: str = Field(default="", description="Short English pedagogical title for this beat")
    archetype: BeatArchetype = Field(default="definition_formula", description="Pedagogical archetype governing board rigor")
    start_anchor: str = Field(default="", description="Exact 5-12 word substring starting this beat in section Markdown")
    markdown: str = Field(default="", description="Lossless contiguous Markdown slice for this beat")
    start_page: Optional[int] = Field(default=None, description="Starting page number if known")
    end_page: Optional[int] = Field(default=None, description="Ending page number if known")
    needs_simulation: bool = Field(default=False, description="Whether an interactive simulation helps this beat")


class TeachingStep(BaseModel):
    step_id: str = Field(description="Unique ID for the teaching step")
    step_title: str = Field(description="Title of the teaching step")
    content_focus: str = Field(description="Focus content (Raw text from the book)")

    # Array of Agent Queues decided by the Ingestion LLM
    required_agents: List[str] = Field(
        description="Ordered list of focus tags or agents (e.g., ['professor', 'simulation'])."
    )


class AgentTask(BaseModel):
    """A typed instruction passed to an individual agent."""
    task_id: str = Field(description="Unique task identifier")
    agent_name: str = Field(description="Target agent name")
    instruction: str = Field(description="Natural language instruction for the agent")
    requires_critic: bool = Field(default=True, description="Whether the output should be reviewed by CriticAgent")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="Additional task metadata")


class AgentMessage(BaseModel):
    """A structured message written by an agent to the shared blackboard."""
    agent_name: str
    role: str
    content: str
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    needs_revision: bool = False
    metadata: Dict[str, Any] = Field(default_factory=dict)


class AgentResult(BaseModel):
    """The structured output of a completed agent task."""
    task_id: str
    agent_name: str
    message: AgentMessage
    success: bool = True
    error: Optional[str] = None


class AgentTraceEvent(BaseModel):
    """One observable event emitted during a multi-agent runtime run."""
    event_id: str
    run_id: str
    event_type: str
    timestamp: float
    agent_name: Optional[str] = None
    task_id: Optional[str] = None
    message: str = ""
    success: Optional[bool] = None
    latency_ms: Optional[float] = None
    payload: Dict[str, Any] = Field(default_factory=dict)


class RuntimeTrace(BaseModel):
    """Persistent trace for one runtime execution."""
    run_id: str
    user_id: str = "guest_01"
    target_file: str = ""
    target_section: str = ""
    workflow_mode: str = ""
    started_at: float
    completed_at: Optional[float] = None
    success: bool = True
    events: List[AgentTraceEvent] = Field(default_factory=list)
    blackboard_snapshot: Dict[str, Any] = Field(default_factory=dict)


class QuizQuestion(BaseModel):
    """One multiple-choice assessment question."""
    question: str
    options: List[str] = Field(default_factory=list)
    answer_idx: int = 0
    explanation: str = ""
    concept_id: Optional[str] = None
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    image_url: Optional[str] = None
    figure_title: Optional[str] = None
    page_number: Optional[int] = None
    reference_quote: Optional[str] = None
    answer_cues: Optional[str] = None


class QuizPayload(BaseModel):
    """A generated quiz for a lesson or concept group."""
    quiz_id: str
    title: str = "Assessment"
    questions: List[QuizQuestion] = Field(default_factory=list)
    target_concepts: List[str] = Field(default_factory=list)


class GradingResult(BaseModel):
    """Evaluation result for one submitted quiz."""
    score: float = Field(default=0.0, ge=0.0, le=1.0)
    correct_count: int = 0
    total_count: int = 0
    weak_concepts: List[str] = Field(default_factory=list)
    feedback: str = ""
    remediation_required: bool = False


class RemediationPlan(BaseModel):
    """Follow-up teaching plan for weak concepts detected by assessment."""
    weak_concepts: List[str] = Field(default_factory=list)
    recommended_agents: List[str] = Field(default_factory=list)
    instruction: str = ""


class CriticReport(BaseModel):
    """Verification report produced by CriticAgent."""
    status: Literal["pass", "needs_revision", "fail"] = "pass"
    action: Literal["none", "supplement", "replace", "retry"] = "none"
    reviewed_agent: Optional[str] = None
    issues: List[str] = Field(default_factory=list)
    revised_instruction: Optional[str] = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class PlanStep(BaseModel):
    """One step in a runtime multi-agent execution plan."""
    step_id: str
    agent_name: str
    instruction: str
    requires_critic: bool = True
    metadata: Dict[str, Any] = Field(default_factory=dict)


class RuntimePlan(BaseModel):
    """A dynamic execution plan produced by PlannerAgent."""
    plan_id: str
    objective: str
    steps: List[PlanStep] = Field(default_factory=list)
    rationale: str = ""
    metadata: Dict[str, Any] = Field(default_factory=dict)


class PedagogicalStackFrame(BaseModel):
    """One execution frame on the explicit pedagogical call-stack (course trunk, section pop, or side clarification)."""
    frame_id: str
    depth: int = 0
    frame_type: Literal["course", "main", "section", "side"] = "main"
    topic: str = ""
    focused_element_id: str = ""
    parent_sheet_id: str = ""
    board_sheet_id: str = ""
    messages: List[Dict[str, str]] = Field(default_factory=list)
    compacted_summary: str = ""
    return_digest: str = ""
    status: Literal["active", "popped"] = "active"


class SectionHandoverDigest(BaseModel):
    """Compact ~350-token cognitive bridge carried across section boundaries."""
    from_section: str = ""
    key_formulas: List[str] = Field(default_factory=list)
    student_insights: List[str] = Field(default_factory=list)
    unresolved_notes: List[str] = Field(default_factory=list)
    summary_text: str = ""


class BlackboardState(BaseModel):
    """Shared state for one multi-agent runtime execution."""
    user_id: str = "guest_01"
    target_file: str = ""
    target_section: str = ""
    language: Literal["vi", "en"] = "vi"
    lesson_goal: str = ""
    macro_context: str = ""
    micro_context: str = ""
    graph_context: Dict[str, Any] = Field(default_factory=dict)
    semantic_memory: List[Dict[str, Any]] = Field(default_factory=list)
    recent_history: List[Dict[str, Any]] = Field(default_factory=list)
    agent_messages: List[AgentMessage] = Field(default_factory=list)
    critic_reports: List[CriticReport] = Field(default_factory=list)
    call_stack: List[PedagogicalStackFrame] = Field(default_factory=list)
    section_handover: Optional[SectionHandoverDigest] = None
    final_output: str = ""
    artifacts: Dict[str, Any] = Field(default_factory=dict)


class VisualHotspot(BaseModel):
    """Named sub-region inside a cropped visual figure (0..1000 normalized)."""
    id: str
    label: str
    box_2d: List[int] = Field(default_factory=list)


class VisualFigure(BaseModel):
    """Extracted visual asset (figure, diagram, slide graphic, table snapshot)."""
    figure_id: str
    title: str
    caption: str = ""
    image_url: str
    local_path: str = ""
    page_number: Optional[int] = None
    box_2d: Optional[List[int]] = None
    hotspots: List[VisualHotspot] = Field(default_factory=list)


class VisualAction(BaseModel):
    """Choreographed pointer/spotlight gesture emitted onto Shared Visual Stage."""
    action: Literal["open_figure", "spotlight", "draw_arrow", "compare_regions", "clear"] = "spotlight"
    figure_id: str = ""
    box_2d: Optional[List[int]] = None
    from_box: Optional[List[int]] = None
    to_box: Optional[List[int]] = None
    student_box: Optional[List[int]] = None
    correct_box: Optional[List[int]] = None
    label: str = ""


BoardOpType = Literal[
    "new_sheet",
    "write_eq",
    "transform_eq",
    "plot_math",
    "vector_space",
    "diagram_flow",
    "matrix_op",
    "add_node",
    "connect",
    "trace_step",
    "emphasize",
    "strike_out",
    "note",
    "fill_blank",
    "pin_excerpt",
    "pin_figure",
    "pin_simulation",
]


class BoardAction(BaseModel):
    """Semantic Omni-Board chalkboard scratchpad operation emitted inline by specialists/QA."""
    op: BoardOpType = "write_eq"
    id: str = ""
    sheet_id: str = ""
    sheet_kind: str = ""
    title: str = ""
    insert_after: str = ""
    step_no: Optional[int] = None
    narration: str = ""
    latex: str = ""
    from_id: str = ""
    focus: str = ""
    note: str = ""
    reason: str = ""
    label: str = ""
    concept_id: str = ""
    to_id: str = ""
    row: Optional[int] = None
    col: Optional[int] = None
    table_id: str = ""
    headers: List[str] = Field(default_factory=list)
    row_values: List[str] = Field(default_factory=list)
    target_id: str = ""
    style: str = "circle"
    color: str = "amber"
    tone: str = "tip"
    text: str = ""
    prompt_latex: str = ""
    blank_placeholder: str = "[?]"
    expected: str = ""
    choices: List[str] = Field(default_factory=list)
    hint: str = ""
    markdown: str = ""
    section_ref: str = ""
    page_number: Optional[int] = None
    source_kind: str = "ai"
    figure_id: str = ""
    image_url: str = ""
    crop_box: Optional[List[int]] = None
    caption: str = ""
    visual_action: Optional[Dict[str, Any]] = None
    simulation_id: str = ""
    simulation: Optional[Dict[str, Any]] = None
    preset_params: Optional[Dict[str, Any]] = None
    challenge: Optional[Dict[str, Any]] = None
    # Declarative SVG Visual Chalkboard fields (plot_math, vector_space, diagram_flow, matrix_op)
    x_domain: Optional[List[float]] = None
    y_domain: Optional[List[float]] = None
    functions: List[Dict[str, Any]] = Field(default_factory=list)
    points: List[Dict[str, Any]] = Field(default_factory=list)
    shaded_region: Optional[Dict[str, Any]] = None
    slider: Optional[Dict[str, Any]] = None
    vectors: List[Dict[str, Any]] = Field(default_factory=list)
    angle_arc: Optional[Dict[str, Any]] = None
    nodes: List[Dict[str, Any]] = Field(default_factory=list)
    edges: List[Dict[str, Any]] = Field(default_factory=list)
    layout: str = "lr"
    matrices: List[Dict[str, Any]] = Field(default_factory=list)
    operator: str = ""
    result_matrix: Optional[Dict[str, Any]] = None
    pointer_label: str = ""
    pinned_takeaway: str = ""


class PedagogicalBeat(BaseModel):
    """Synchronized lecture beat combining markdown chunk, TTS speech, and visual/board gesture."""
    beat_id: str
    markdown_chunk: str
    speech_text: str = ""
    visual_action: Optional[VisualAction] = None
    board_action: Optional[BoardAction] = None


class SimulationParameter(BaseModel):
    """Interactive parameter slider descriptor for a generative HTML5 Canvas micro-lab."""
    name: str
    label: str
    min_val: float = 0.0
    max_val: float = 10.0
    default_val: float = 1.0
    step: float = 0.1
    unit: str = ""


class InteractiveSimulation(BaseModel):
    """Self-contained HTML5/Canvas parameter micro-lab produced by SimulationAgent."""
    simulation_id: str
    title: str
    concept_id: str = ""
    description: str = ""
    html_code: str
    parameters: List[SimulationParameter] = Field(default_factory=list)
    teacher_preset: Dict[str, float] = Field(default_factory=dict)
    challenge_prompt: str = ""
    target_param: str = ""
    target_value: Optional[float] = None
    target_tolerance: float = 0.15


# ==============================================================================
# Stage 1: Live Workspace Telemetry, Implicit Observation & UI Action Bus
# ==============================================================================


class ReaderTelemetry(BaseModel):
    """Live state of the StudentReferenceReader pane."""

    is_open: bool = False
    mode: Literal["pdf", "markdown", "figures"] = "pdf"
    page_number: int = Field(default=1, ge=0)
    source_file: str = ""
    section: str = ""
    highlighted_text: str = ""
    crop_box: Optional[List[float]] = None
    zoom_pct: int = Field(default=100, ge=0)
    dwell_seconds: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)

    @field_validator("highlighted_text", mode="before")
    @classmethod
    def _truncate_highlighted_text(cls, v: Any) -> str:
        if v is None:
            return ""
        if not isinstance(v, str):
            raise ValueError("highlighted_text must be a string")
        return v[:600]

    @field_validator("crop_box", mode="before")
    @classmethod
    def _reject_crop_box_bools(cls, v: Any) -> Any:
        if isinstance(v, (list, tuple)) and any(isinstance(x, bool) for x in v):
            raise ValueError("crop_box elements must be numbers, not booleans")
        return v

    @field_validator("crop_box")
    @classmethod
    def _validate_crop_box(cls, v: Optional[List[float]]) -> Optional[List[float]]:
        if v is None:
            return None
        if len(v) != 4:
            raise ValueError("crop_box must contain exactly 4 numbers")
        if not all(math.isfinite(x) for x in v):
            raise ValueError("crop_box coordinates must be finite numbers")
        return v


class BoardTelemetry(BaseModel):
    """Live state of the ChalkboardScratchpad."""

    active_sheet_id: str = ""
    active_sheet_kind: Literal["teacher", "side", "student"] = "teacher"
    active_item_id: str = ""
    sheets_count: int = Field(default=0, ge=0)
    items_count: int = Field(default=0, ge=0)
    drawing_mode: bool = False


class GraphTelemetry(BaseModel):
    """Live state of the Knowledge Graph explorer."""

    selected_node_id: str = ""
    selected_node_label: str = ""
    has_misconception: bool = False
    misconception_detail: str = ""
    scope: Literal["section", "all"] = "section"


class QuizTelemetry(BaseModel):
    """Live state of Quiz & FSRS sub-modes."""

    total_questions: int = Field(default=0, ge=0)
    answered_count: int = Field(default=0, ge=0)
    current_question_idx: int = Field(default=0, ge=0)
    current_question_text: str = ""
    answer_change_count: int = Field(default=0, ge=0)
    is_graded: bool = False
    score: Optional[float] = Field(default=None, ge=0.0, allow_inf_nan=False)
    due_fsrs_count: int = Field(default=0, ge=0)
    active_fsrs_concept_id: str = ""
    is_fsrs_revealed: bool = False

    @field_validator("current_question_text", mode="before")
    @classmethod
    def _truncate_question_text(cls, v: Any) -> str:
        if v is None:
            return ""
        if not isinstance(v, str):
            raise ValueError("current_question_text must be a string")
        return v[:300]


class SimulationTelemetry(BaseModel):
    """Live state of active interactive simulation."""

    active_simulation_id: str = ""
    title: str = ""
    widget_values: Dict[str, Any] = Field(default_factory=dict)


class LessonTelemetry(BaseModel):
    """Live state of the active Socratic/lesson stream."""

    has_active_session: bool = False
    status: str = ""
    current_step_idx: int = Field(default=0, ge=0)
    total_steps: int = Field(default=0, ge=0)
    paused_concept: str = ""


class ProjectStudioTelemetry(BaseModel):
    """Live state of the Stage 3 Project Studio pane."""

    active_milestone_id: Optional[str] = None
    active_milestone_status: Optional[str] = None
    active_deliverable_id: Optional[str] = None
    draft_char_count: int = Field(default=0, ge=0)
    submission_count: int = Field(default=0, ge=0)
    pinned_blocks_count: int = Field(default=0, ge=0)
    unmet_criteria_count: int = Field(default=0, ge=0)
    linked_chapter: str = ""


class WorkspaceTelemetrySnapshot(BaseModel):
    """Full live UI workspace snapshot attached to every tutor turn."""

    captured_at_ms: int = Field(default=0, ge=0)
    user_id: str = "guest_01"
    language: Literal["vi", "en"] = "vi"
    studio_theme: Literal["swiss", "sage", "ivory", "slate", "dark"] = "swiss"
    course_id: str = ""
    document_name: str = ""
    section_name: str = ""
    subsection_idx: int = Field(default=0, ge=0)
    course_view_mode: Literal["section", "course"] = "section"
    depth_mode: DepthMode = "deep"
    active_tab: Literal["scratchpad", "simulation", "graph", "quiz", "project"] = "scratchpad"
    quiz_sub_mode: Literal["quiz", "fsrs"] = "quiz"
    stage_lock: Literal["auto", "dialogue", "split", "board"] = "auto"
    is_tutor_collapsed: bool = False
    discipline_category: Optional[str] = None
    project_enabled: bool = False
    project_frozen: bool = False
    project_title: Optional[str] = None
    reader: ReaderTelemetry = Field(default_factory=ReaderTelemetry)
    board: BoardTelemetry = Field(default_factory=BoardTelemetry)
    graph: GraphTelemetry = Field(default_factory=GraphTelemetry)
    quiz: QuizTelemetry = Field(default_factory=QuizTelemetry)
    simulation: SimulationTelemetry = Field(default_factory=SimulationTelemetry)
    lesson: LessonTelemetry = Field(default_factory=LessonTelemetry)
    project_studio: Optional[ProjectStudioTelemetry] = None


LiveWorkspaceTelemetry = WorkspaceTelemetrySnapshot


ImplicitSignalKind = Literal[
    "quiz_answer_hesitation",
    "misconception_node_click",
    "difficult_page_dwell",
]

UIAutonomyTier = Literal["auto_undo", "confirm_required"]

UIActionStatus = Literal["applied", "undone", "confirmed", "cancelled", "failed"]

UIActionOp = Literal[
    # Tier 1 — safe / reversible (auto_undo) — 53 ops
    "switch_omni_tab",
    "switch_quiz_submode",
    "set_depth_mode",
    "set_course_discipline",
    "set_course_project",
    "set_studio_theme",
    "set_language",
    "set_stage_lock",
    "toggle_tutor_panel",
    "toggle_tts",
    "toggle_ambient_copilot",
    "open_reader",
    "close_reader",
    "reader_navigate",
    "select_course",
    "select_document",
    "select_unified_syllabus",
    "select_section",
    "select_subsection",
    "switch_course_view",
    "toggle_course_outline",
    "filter_courses",
    "select_graph_node",
    "set_graph_scope",
    "mark_concepts_learned",
    "focus_board_item",
    "switch_board_sheet",
    "create_student_sheet",
    "add_student_scratch_item",
    "toggle_drawing_mode",
    "submit_board_blank",
    "start_lesson",
    "interrupt_lesson",
    "resume_lesson",
    "pop_stack_frame",
    "generate_quiz",
    "focus_quiz_question",
    "open_fsrs_review",
    "reveal_fsrs_card",
    "generate_simulation",
    "spawn_board_simulation",
    "set_simulation_params",
    "generate_briefing",
    "stepper_control",
    "open_llm_settings",
    "open_upload_modal",
    "switch_user_profile",
    "create_user_profile",
    "enter_time_travel",
    "exit_time_travel",
    "focus_project_milestone",
    "pin_project_building_block",
    "highlight_project_criterion",
    "switch_hub_view",
    # Tier 2 — destructive / overwrite (confirm_required) — 13 ops
    "delete_course",
    "delete_document",
    "remove_course_doc",
    "clear_chat_history",
    "clear_active_session",
    "delete_user_profile",
    "reset_user_profile",
    "delete_student_sheet",
    "delete_student_scratch_item",
    "clear_board_ink",
    "overwrite_board_item",
    "restart_lesson",
    "delete_llm_key",
]

TIER1_AUTO_UNDO_OPS: frozenset[str] = frozenset({
    "switch_omni_tab",
    "switch_quiz_submode",
    "set_depth_mode",
    "set_course_discipline",
    "set_course_project",
    "set_studio_theme",
    "set_language",
    "set_stage_lock",
    "toggle_tutor_panel",
    "toggle_tts",
    "toggle_ambient_copilot",
    "open_reader",
    "close_reader",
    "reader_navigate",
    "select_course",
    "select_document",
    "select_unified_syllabus",
    "select_section",
    "select_subsection",
    "switch_course_view",
    "toggle_course_outline",
    "filter_courses",
    "select_graph_node",
    "set_graph_scope",
    "mark_concepts_learned",
    "focus_board_item",
    "switch_board_sheet",
    "create_student_sheet",
    "add_student_scratch_item",
    "toggle_drawing_mode",
    "submit_board_blank",
    "start_lesson",
    "interrupt_lesson",
    "resume_lesson",
    "pop_stack_frame",
    "generate_quiz",
    "focus_quiz_question",
    "open_fsrs_review",
    "reveal_fsrs_card",
    "generate_simulation",
    "spawn_board_simulation",
    "set_simulation_params",
    "generate_briefing",
    "stepper_control",
    "open_llm_settings",
    "open_upload_modal",
    "switch_user_profile",
    "create_user_profile",
    "enter_time_travel",
    "exit_time_travel",
    "focus_project_milestone",
    "pin_project_building_block",
    "highlight_project_criterion",
    "switch_hub_view",
})

TIER2_CONFIRM_REQUIRED_OPS: frozenset[str] = frozenset({
    "delete_course",
    "delete_document",
    "remove_course_doc",
    "clear_chat_history",
    "clear_active_session",
    "delete_user_profile",
    "reset_user_profile",
    "delete_student_sheet",
    "delete_student_scratch_item",
    "clear_board_ink",
    "overwrite_board_item",
    "restart_lesson",
    "delete_llm_key",
})

DYNAMIC_OVERWRITE_ESCALATION_OPS: frozenset[str] = frozenset({
    "start_lesson",
    "generate_quiz",
    "generate_simulation",
    "submit_board_blank",
})


class UIAction(BaseModel):
    """Typed UI action emitted over EventKind.UI_ACTION with 2-tier autonomy policy."""

    model_config = ConfigDict(validate_assignment=True)

    action_id: str = ""
    op: UIActionOp
    params: Dict[str, Any] = Field(default_factory=dict)
    autonomy_tier: UIAutonomyTier = "auto_undo"
    requires_confirmation: bool = False
    reversible: bool = True
    label: str = ""
    reason: str = ""
    confirmation_prompt: Optional[str] = None
    target_summary: Optional[str] = None
    continuation_turn_id: Optional[str] = None
    hop_index: int = Field(default=0, ge=0, le=3)
    max_hops: int = Field(default=3, ge=1, le=3)
    await_continuation: bool = False

    @model_validator(mode="after")
    def _enforce_tier_policy(self) -> "UIAction":
        if self.op in TIER2_CONFIRM_REQUIRED_OPS:
            object.__setattr__(self, "autonomy_tier", "confirm_required")
            object.__setattr__(self, "requires_confirmation", True)
            object.__setattr__(self, "reversible", False)
        elif self.autonomy_tier == "confirm_required" or self.requires_confirmation:
            object.__setattr__(self, "autonomy_tier", "confirm_required")
            object.__setattr__(self, "requires_confirmation", True)
        return self

    def model_copy(
        self,
        *,
        update: Optional[Dict[str, Any]] = None,
        deep: bool = False,
    ) -> "UIAction":
        copied = super().model_copy(update=update, deep=deep)
        if update is not None:
            data = copied.model_dump()
            if deep:
                data = copy.deepcopy(data)
            return self.__class__.model_validate(data)
        return copied


class UIActionConfirmPayload(BaseModel):
    """Inbound WS payload confirming or rejecting a Tier-2 UIAction."""

    user_id: str = "guest_01"
    action_id: str
    approved: bool
    session_id: str = ""


class UIActionResultPayload(BaseModel):
    """Audit payload for UI_ACTION_RESULT reporting execution or undo status."""

    user_id: str = "guest_01"
    action_id: str
    op: UIActionOp
    status: UIActionStatus
    error: Optional[str] = None
    workspace_telemetry: Optional[Dict[str, Any]] = None
    continuation_turn_id: Optional[str] = None
    hop_index: int = Field(default=0, ge=0)
    barge_in: bool = False


class TelemetrySignal(BaseModel):
    """Inbound WS TELEMETRY_SIGNAL payload for bottleneck detection."""

    user_id: str = "guest_01"
    kind: ImplicitSignalKind
    fingerprint: str = ""
    target_id: str = ""
    metrics: Dict[str, Any] = Field(default_factory=dict)
    workspace_telemetry: Optional[WorkspaceTelemetrySnapshot] = None


class ImplicitObservationPayload(BaseModel):
    """Outbound WS IMPLICIT_OBSERVATION payload emitted when threshold passes anti-spam."""

    observation_id: str
    kind: ImplicitSignalKind
    fingerprint: str = ""
    target_id: str = ""
    title: str = ""
    message: str = ""
    suggested_prompt: str = ""
    suggested_ui_actions: List[UIAction] = Field(default_factory=list)
    cooldown_until_ms: int = Field(default=0, ge=0)
