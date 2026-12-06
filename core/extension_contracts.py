"""Pure Stage 2-4 extension contracts (schemas and protocols only, zero UI/business logic)."""

from typing import Any, Dict, List, Literal, Optional, Protocol, runtime_checkable
from pydantic import BaseModel, Field, model_validator

from core.schemas import DepthMode


# ==============================================================================
# Stage 2: Ingestion-Time Deep/Express, Discipline Profiling & Lossless Switch
# ==============================================================================

IngestDepthChoice = DepthMode

DisciplineCategory = Literal[
    "stem_theoretical",
    "computer_science",
    "engineering_applied",
    "natural_sciences",
    "medicine_biology",
    "economics_finance",
    "social_sciences",
    "humanities_law",
    "general",
]


class DisciplineProfile(BaseModel):
    """Detected academic discipline characteristics governing ingestion and pedagogy."""

    category: DisciplineCategory = "general"
    sub_discipline: str = ""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    math_density: float = Field(default=0.0, ge=0.0, le=1.0)
    code_density: float = Field(default=0.0, ge=0.0, le=1.0)
    diagram_density: float = Field(default=0.0, ge=0.0, le=1.0)
    detected_keywords: List[str] = Field(default_factory=list)
    recommended_depth: IngestDepthChoice = "deep"
    recommended_board_ops: List[str] = Field(default_factory=list)
    supports_code_workbench: bool = False
    supports_symbolic_math: bool = False
    pedagogical_notes: str = ""


class IngestionModeConfig(BaseModel):
    """Ingestion-time depth and discipline configuration contract."""

    depth_choice: IngestDepthChoice = "deep"
    discipline_profile: Optional[DisciplineProfile] = None
    discipline_override: Optional[DisciplineCategory] = None
    auto_detect_discipline: bool = True
    extract_visual_figures: bool = True
    build_full_dag: bool = True
    preserve_raw_chunks: bool = True


class LosslessModeSwitchRequest(BaseModel):
    """Request contract for switching a document/section between Deep and Express without data loss."""

    user_id: str = "guest_01"
    course_id: str = ""
    document_name: str
    section_name: str = ""
    from_mode: IngestDepthChoice
    to_mode: IngestDepthChoice
    preserve_mastery: bool = True
    preserve_fsrs_cards: bool = True
    preserve_board_sheets: bool = True
    preserve_chat_turns: bool = True
    preserve_handovers: bool = True


class LosslessModeSwitchResult(BaseModel):
    """Audit result guaranteeing lossless preservation across Deep <-> Express switch."""

    success: bool = True
    document_name: str
    from_mode: IngestDepthChoice
    to_mode: IngestDepthChoice
    active_mode: IngestDepthChoice
    discipline_profile: Optional[DisciplineProfile] = None
    preserved_mastery_count: int = 0
    preserved_fsrs_count: int = 0
    preserved_board_sheets_count: int = 0
    preserved_chat_turns_count: int = 0
    preserved_handovers_count: int = 0
    migrated_sections: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    switched_at_ms: int = 0
    error: Optional[str] = None


ProjectSelectionMode = Literal["suggested", "custom", "none"]
ProjectDifficulty = Literal["starter", "intermediate", "advanced"]
BgExtractionStatus = Literal["idle", "pending", "processing", "completed"]


class ProjectSuggestion(BaseModel):
    """One discipline-tailored project proposal generated for a course."""

    suggestion_id: str
    title: str
    summary: str = ""
    project_type: str = ""
    discipline: DisciplineCategory = "general"
    difficulty: ProjectDifficulty = "intermediate"
    deliverables: List[str] = Field(default_factory=list)
    estimated_minutes: Optional[int] = Field(default=None, ge=0)


class CourseModeState(BaseModel):
    """Course-level depth mode, discipline profiling, and silent background extraction state."""

    course_id: str = ""
    depth_mode: IngestDepthChoice = "deep"
    discipline_profile: Optional[DisciplineProfile] = None
    discipline_override: Optional[DisciplineCategory] = None
    bg_extraction_status: BgExtractionStatus = "idle"
    bg_extraction_progress: float = Field(default=0.0, ge=0.0, le=100.0)
    deep_ready: bool = False
    recommend_no_project: bool = False
    recommend_no_project_reason: str = ""
    recommend_no_project_reason_code: str = ""
    updated_at_ms: int = Field(default=0, ge=0)


# ==============================================================================
# Stage 3: Project Studio Synced with Chapters
# ==============================================================================

ProjectMilestoneStatus = Literal[
    "locked",
    "available",
    "in_progress",
    "submitted",
    "completed",
]

ConceptReadinessStatus = Literal[
    "learned",
    "unlearned",
    "due",
    "has_misconception",
]

CriterionVerdictStatus = Literal[
    "met",
    "partial",
    "unmet",
]

ProjectBuildingBlockKind = Literal[
    "formula",
    "diagram",
    "excerpt",
    "note",
    "figure",
]

BuildingBlockSourceSurface = Literal[
    "tutor",
    "scratchpad",
    "reader",
    "project",
]

MilestoneTemplateKind = Literal[
    "stem_symbolic",
    "argument_case",
    "balanced",
]


class MilestoneConceptBadge(BaseModel):
    """Readiness badge derived directly from SemanticDAG + Graph-FSRS for a milestone concept."""

    concept_id: str
    label: str
    status: ConceptReadinessStatus = "unlearned"
    misconception_detail: str = ""


class DeliverableCitation(BaseModel):
    """Textbook source citation attached to a Project Studio deliverable or revision."""

    citation_id: str
    source_file: str = ""
    section_name: str = ""
    page_number: Optional[int] = Field(default=None, ge=0)
    quote: str = ""


class ProjectBuildingBlock(BaseModel):
    """Pinned reference block (formula, diagram, excerpt, note, figure) in the Building Blocks Tray."""

    block_id: str
    milestone_id: Optional[str] = None
    kind: ProjectBuildingBlockKind = "excerpt"
    title: str
    content: str = ""
    latex: str = ""
    diagram_spec: str = ""
    source_surface: BuildingBlockSourceSurface = "project"
    section_ref: str = ""
    page_number: Optional[int] = Field(default=None, ge=0)
    source_file: str = ""
    created_at_ms: int = Field(default=0, ge=0)


class CriterionReviewResult(BaseModel):
    """Dual-evidence grounded verdict for a single acceptance criterion."""

    criterion_index: int = Field(..., ge=0)
    criterion_text: str
    status: CriterionVerdictStatus
    student_evidence_quote: str = ""
    source_evidence_quote: str = ""
    source_section: str = ""
    source_page: Optional[int] = Field(default=None, ge=0)
    evidence_guard_passed: bool = False
    sympy_verified: Optional[bool] = None
    feedback: str = ""


class ProjectSubmissionRevision(BaseModel):
    """Immutable snapshot of one deliverable submission with rubric review & Socratic feedback."""

    revision_id: str
    version: int = Field(..., ge=1)
    submitted_at_ms: int = Field(default=0, ge=0)
    deliverable_id: str
    draft_snapshot: str = ""
    citations_snapshot: List[DeliverableCitation] = Field(default_factory=list)
    passed: bool = False
    criteria_results: List[CriterionReviewResult] = Field(default_factory=list)
    socratic_hint: str = ""
    hint_level: int = Field(default=1, ge=1, le=3)
    anti_spoiler_filtered: bool = True
    misconception_concepts: List[str] = Field(default_factory=list)
    recommended_chapter: str = ""
    recommended_section: str = ""


class ProjectDeliverable(BaseModel):
    """A concrete artifact deliverable within a Project Studio milestone."""

    deliverable_id: str
    title: str
    description: str = ""
    artifact_type: Literal[
        "code",
        "notebook",
        "report",
        "diagram",
        "simulation",
        "dataset",
        "other",
    ] = "code"
    acceptance_criteria: List[str] = Field(default_factory=list)
    file_path: str = ""
    submitted_uri: Optional[str] = None
    is_verified: bool = False
    feedback: str = ""
    draft_content: str = ""
    citations: List[DeliverableCitation] = Field(default_factory=list)
    updated_at_ms: int = Field(default=0, ge=0)


class ProjectMilestone(BaseModel):
    """One chapter-linked milestone in a Project Studio workspace."""

    milestone_id: str
    title: str
    description: str = ""
    status: ProjectMilestoneStatus = "locked"
    order_index: int = Field(default=0, ge=0)
    linked_chapter: str = ""
    linked_sections: List[str] = Field(default_factory=list)
    required_concept_ids: List[str] = Field(default_factory=list)
    deliverables: List[ProjectDeliverable] = Field(default_factory=list)
    acceptance_criteria: List[str] = Field(default_factory=list)
    estimated_minutes: Optional[int] = None
    concept_badges: List[MilestoneConceptBadge] = Field(default_factory=list)
    revisions: List[ProjectSubmissionRevision] = Field(default_factory=list)
    template_kind: MilestoneTemplateKind = "balanced"


class ChapterProjectLink(BaseModel):
    """Bidirectional synchronization link between textbook chapters and project milestones."""

    link_id: str
    course_id: str = ""
    document_name: str = ""
    chapter_name: str
    section_names: List[str] = Field(default_factory=list)
    project_id: str
    milestone_ids: List[str] = Field(default_factory=list)
    unlocked_by_concepts: List[str] = Field(default_factory=list)
    sync_status: Literal["synced", "out_of_date", "pending"] = "synced"
    last_synced_ms: Optional[int] = None


class ProjectStudioWorkspace(BaseModel):
    """Top-level Project Studio workspace state synchronized with course chapters."""

    project_id: str
    course_id: str = ""
    user_id: str = "guest_01"
    title: str
    summary: str = ""
    discipline: DisciplineCategory = "general"
    milestones: List[ProjectMilestone] = Field(default_factory=list)
    chapter_links: List[ChapterProjectLink] = Field(default_factory=list)
    active_milestone_id: Optional[str] = None
    completion_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    created_at_ms: int = 0
    updated_at_ms: int = 0
    building_blocks: List[ProjectBuildingBlock] = Field(default_factory=list)
    source_suggestion_id: Optional[str] = None
    custom_title_authored: bool = False
    custom_summary_authored: bool = False
    language: Literal["vi", "en"] = "vi"


class CourseProjectState(BaseModel):
    """Course-level project selection, chapter-aligned links, and lossless freeze state."""

    course_id: str = ""
    enabled: bool = False
    frozen: bool = False
    selection_mode: ProjectSelectionMode = "none"
    recommend_no_project: bool = False
    recommend_no_project_reason: str = ""
    recommend_no_project_reason_code: str = ""
    suggestions: List[ProjectSuggestion] = Field(default_factory=list)
    workspace: Optional[ProjectStudioWorkspace] = None
    chapter_links: List[ChapterProjectLink] = Field(default_factory=list)
    updated_at_ms: int = Field(default=0, ge=0)


@runtime_checkable
class IProjectStudioService(Protocol):
    """Contract for Stage 3 Project Studio chapter synchronization and deliverable submission."""

    def create_or_sync_workspace(
        self,
        user_id: str,
        course_id: str,
        chapters: List[str],
    ) -> ProjectStudioWorkspace:
        ...

    def get_workspace(
        self,
        user_id: str,
        course_id: str,
    ) -> Optional[ProjectStudioWorkspace]:
        ...

    def sync_chapter_progress(
        self,
        user_id: str,
        course_id: str,
        chapter_name: str,
        learned_concepts: List[str],
    ) -> ProjectStudioWorkspace:
        ...

    def submit_deliverable(
        self,
        user_id: str,
        project_id: str,
        milestone_id: str,
        deliverable: ProjectDeliverable,
    ) -> ProjectMilestone:
        ...


# ==============================================================================
# Stage 4: Multi-Language Code Workbench (Symbolic Dry-Run + Inline PR Review)
# ==============================================================================

SupportedCodeLanguage = Literal[
    "python",
    "typescript",
    "javascript",
    "cpp",
    "c",
    "java",
    "rust",
    "go",
    "sql",
]


class CodeFileBuffer(BaseModel):
    """One source buffer open inside the multi-language Code Workbench."""

    file_id: str
    path: str
    language: SupportedCodeLanguage = "python"
    content: str = ""
    is_entrypoint: bool = False
    read_only: bool = False
    is_dirty: bool = False
    cursor_line: Optional[int] = Field(default=1, ge=1)


class SymbolicTraceStep(BaseModel):
    """Single step in a Symbolic Dry-Run execution trace."""

    step_index: int = Field(..., ge=0)
    file_path: str = ""
    line_number: int = Field(..., ge=1)
    expression: str = ""
    variable_bindings: Dict[str, str] = Field(default_factory=dict)
    path_condition: Optional[str] = None
    condition_outcome: Optional[bool] = None
    call_stack: List[str] = Field(default_factory=list)
    stdout_delta: str = ""
    note: str = ""


class SymbolicDryRunTrace(BaseModel):
    """Complete Symbolic Dry-Run Trace produced without unsafe host execution."""

    trace_id: str
    language: SupportedCodeLanguage
    entry_symbol: str = ""
    input_summary: str = ""
    steps: List[SymbolicTraceStep] = Field(default_factory=list)
    invariants_checked: List[str] = Field(default_factory=list)
    detected_anomalies: List[str] = Field(default_factory=list)
    final_state: Dict[str, str] = Field(default_factory=dict)
    passed: bool = True
    duration_ms: Optional[int] = None


PRReviewSeverity = Literal["info", "suggestion", "warning", "error", "critical"]


class PRReviewComment(BaseModel):
    """Inline line-range PR review annotation tied to curriculum concepts."""

    comment_id: str
    file_path: str
    start_line: int = Field(..., ge=1)
    end_line: Optional[int] = Field(default=None, ge=1)
    severity: PRReviewSeverity = "suggestion"
    category: str = ""
    title: str = ""
    body: str
    concept_id: Optional[str] = None
    suggested_patch: Optional[str] = None

    @model_validator(mode="after")
    def _validate_line_range(self) -> "PRReviewComment":
        if self.end_line is not None and self.end_line < self.start_line:
            raise ValueError("end_line must be greater than or equal to start_line")
        return self


CodeReviewVerdict = Literal["approved", "changes_requested", "needs_discussion"]


class InlinePRReview(BaseModel):
    """Structured pedagogical PR review grounded in symbolic dry-run findings."""

    review_id: str
    session_id: str
    verdict: CodeReviewVerdict = "needs_discussion"
    summary: str = ""
    comments: List[PRReviewComment] = Field(default_factory=list)
    strengths: List[str] = Field(default_factory=list)
    next_concept_ids: List[str] = Field(default_factory=list)
    dry_run_trace: Optional[SymbolicDryRunTrace] = None
    created_at_ms: int = 0


class CodeWorkbenchSession(BaseModel):
    """Workspace session state for Stage 4 multi-language Code Workbench."""

    session_id: str
    user_id: str = "guest_01"
    course_id: str = ""
    document_name: str = ""
    section_name: str = ""
    project_id: Optional[str] = None
    milestone_id: Optional[str] = None
    language: SupportedCodeLanguage = "python"
    files: List[CodeFileBuffer] = Field(default_factory=list)
    active_file_path: str = ""
    latest_trace: Optional[SymbolicDryRunTrace] = None
    latest_review: Optional[InlinePRReview] = None
    status: Literal["editing", "tracing", "reviewed", "completed"] = "editing"
    updated_at_ms: int = 0


@runtime_checkable
class ICodeWorkbenchEvaluator(Protocol):
    """Contract for Stage 4 symbolic dry-run tracing and inline PR review generation."""

    def run_symbolic_dry_run(
        self,
        session: CodeWorkbenchSession,
        entry_symbol: str = "",
        sample_inputs: Optional[Dict[str, Any]] = None,
    ) -> SymbolicDryRunTrace:
        ...

    def generate_inline_pr_review(
        self,
        session: CodeWorkbenchSession,
        target_concepts: Optional[List[str]] = None,
    ) -> InlinePRReview:
        ...
