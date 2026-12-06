/* ============================================================================
 * Stage 2–4 Clean Extension Contracts (Types & Constants Only — NO UI or Logic)
 * Reconciled 1:1 with core/extension_contracts.py
 * ============================================================================ */

// ---------------------------------------------------------------------------
// Stage 2: Ingestion-time Deep/Express, Discipline Profiling & Lossless Switch
// ---------------------------------------------------------------------------

export const INGEST_DEPTH_CHOICES = {
  DEEP: "deep",
  EXPRESS: "express",
} as const;

export type IngestDepthChoice =
  (typeof INGEST_DEPTH_CHOICES)[keyof typeof INGEST_DEPTH_CHOICES];

export const DISCIPLINE_CATEGORIES = {
  STEM_THEORETICAL: "stem_theoretical",
  COMPUTER_SCIENCE: "computer_science",
  ENGINEERING_APPLIED: "engineering_applied",
  NATURAL_SCIENCES: "natural_sciences",
  MEDICINE_BIOLOGY: "medicine_biology",
  ECONOMICS_FINANCE: "economics_finance",
  SOCIAL_SCIENCES: "social_sciences",
  HUMANITIES_LAW: "humanities_law",
  GENERAL: "general",
} as const;

export type DisciplineCategory =
  (typeof DISCIPLINE_CATEGORIES)[keyof typeof DISCIPLINE_CATEGORIES];

export interface DisciplineProfile {
  category: DisciplineCategory;
  sub_discipline: string;
  confidence: number;
  math_density: number;
  code_density: number;
  diagram_density: number;
  detected_keywords: string[];
  recommended_depth: IngestDepthChoice;
  recommended_board_ops: string[];
  supports_code_workbench: boolean;
  supports_symbolic_math: boolean;
  pedagogical_notes: string;
}

export interface IngestionModeConfig {
  depth_choice: IngestDepthChoice;
  discipline_profile?: DisciplineProfile | null;
  discipline_override?: DisciplineCategory | null;
  auto_detect_discipline: boolean;
  extract_visual_figures: boolean;
  build_full_dag: boolean;
  preserve_raw_chunks: boolean;
}

export interface LosslessModeSwitchRequest {
  user_id: string;
  course_id: string;
  document_name: string;
  section_name: string;
  from_mode: IngestDepthChoice;
  to_mode: IngestDepthChoice;
  preserve_mastery: boolean;
  preserve_fsrs_cards: boolean;
  preserve_board_sheets: boolean;
  preserve_chat_turns: boolean;
  preserve_handovers: boolean;
}

export interface LosslessModeSwitchResult {
  success: boolean;
  document_name: string;
  from_mode: IngestDepthChoice;
  to_mode: IngestDepthChoice;
  active_mode: IngestDepthChoice;
  discipline_profile?: DisciplineProfile | null;
  preserved_mastery_count: number;
  preserved_fsrs_count: number;
  preserved_board_sheets_count: number;
  preserved_chat_turns_count: number;
  preserved_handovers_count: number;
  migrated_sections: string[];
  warnings: string[];
  switched_at_ms: number;
  error?: string | null;
}

export const PROJECT_SELECTION_MODES = {
  SUGGESTED: "suggested",
  CUSTOM: "custom",
  NONE: "none",
} as const;

export type ProjectSelectionMode =
  (typeof PROJECT_SELECTION_MODES)[keyof typeof PROJECT_SELECTION_MODES];

export const PROJECT_DIFFICULTIES = {
  STARTER: "starter",
  INTERMEDIATE: "intermediate",
  ADVANCED: "advanced",
} as const;

export type ProjectDifficulty =
  (typeof PROJECT_DIFFICULTIES)[keyof typeof PROJECT_DIFFICULTIES];

export const BG_EXTRACTION_STATUSES = {
  IDLE: "idle",
  PENDING: "pending",
  PROCESSING: "processing",
  COMPLETED: "completed",
} as const;

export type BgExtractionStatus =
  (typeof BG_EXTRACTION_STATUSES)[keyof typeof BG_EXTRACTION_STATUSES];

export interface ProjectSuggestion {
  suggestion_id: string;
  title: string;
  summary: string;
  project_type: string;
  discipline: DisciplineCategory;
  difficulty: ProjectDifficulty;
  deliverables: string[];
  estimated_minutes?: number | null;
}

export interface CourseModeState {
  course_id: string;
  depth_mode: IngestDepthChoice;
  discipline_profile?: DisciplineProfile | null;
  discipline_override?: DisciplineCategory | null;
  bg_extraction_status: BgExtractionStatus;
  bg_extraction_progress: number;
  deep_ready: boolean;
  recommend_no_project: boolean;
  recommend_no_project_reason: string;
  recommend_no_project_reason_code?: string;
  updated_at_ms: number;
}

export interface CourseProjectState {
  course_id: string;
  enabled: boolean;
  frozen: boolean;
  selection_mode: ProjectSelectionMode;
  recommend_no_project: boolean;
  recommend_no_project_reason: string;
  recommend_no_project_reason_code?: string;
  suggestions: ProjectSuggestion[];
  workspace?: ProjectStudioWorkspace | null;
  chapter_links: ChapterProjectLink[];
  updated_at_ms: number;
}

// ---------------------------------------------------------------------------
// Stage 3: Project Studio Synced with Chapters
// ---------------------------------------------------------------------------

export const PROJECT_MILESTONE_STATUSES = {
  LOCKED: "locked",
  AVAILABLE: "available",
  IN_PROGRESS: "in_progress",
  SUBMITTED: "submitted",
  COMPLETED: "completed",
} as const;

export type ProjectMilestoneStatus =
  (typeof PROJECT_MILESTONE_STATUSES)[keyof typeof PROJECT_MILESTONE_STATUSES];

export const CONCEPT_READINESS_STATUSES = {
  LEARNED: "learned",
  UNLEARNED: "unlearned",
  DUE: "due",
  HAS_MISCONCEPTION: "has_misconception",
} as const;

export type ConceptReadinessStatus =
  (typeof CONCEPT_READINESS_STATUSES)[keyof typeof CONCEPT_READINESS_STATUSES];

export const CRITERION_VERDICT_STATUSES = {
  MET: "met",
  PARTIAL: "partial",
  UNMET: "unmet",
} as const;

export type CriterionVerdictStatus =
  (typeof CRITERION_VERDICT_STATUSES)[keyof typeof CRITERION_VERDICT_STATUSES];

export const PROJECT_BUILDING_BLOCK_KINDS = {
  FORMULA: "formula",
  DIAGRAM: "diagram",
  EXCERPT: "excerpt",
  NOTE: "note",
  FIGURE: "figure",
} as const;

export type ProjectBuildingBlockKind =
  (typeof PROJECT_BUILDING_BLOCK_KINDS)[keyof typeof PROJECT_BUILDING_BLOCK_KINDS];

export const BUILDING_BLOCK_SOURCE_SURFACES = {
  TUTOR: "tutor",
  SCRATCHPAD: "scratchpad",
  READER: "reader",
  PROJECT: "project",
} as const;

export type BuildingBlockSourceSurface =
  (typeof BUILDING_BLOCK_SOURCE_SURFACES)[keyof typeof BUILDING_BLOCK_SOURCE_SURFACES];

export const MILESTONE_TEMPLATE_KINDS = {
  STEM_SYMBOLIC: "stem_symbolic",
  ARGUMENT_CASE: "argument_case",
  BALANCED: "balanced",
} as const;

export type MilestoneTemplateKind =
  (typeof MILESTONE_TEMPLATE_KINDS)[keyof typeof MILESTONE_TEMPLATE_KINDS];

export interface MilestoneConceptBadge {
  concept_id: string;
  label: string;
  status: ConceptReadinessStatus;
  misconception_detail: string;
}

export interface DeliverableCitation {
  citation_id: string;
  source_file: string;
  section_name: string;
  page_number?: number | null;
  quote: string;
}

export interface ProjectBuildingBlock {
  block_id: string;
  milestone_id?: string | null;
  kind: ProjectBuildingBlockKind;
  title: string;
  content: string;
  latex: string;
  diagram_spec: string;
  source_surface: BuildingBlockSourceSurface;
  section_ref: string;
  page_number?: number | null;
  source_file: string;
  created_at_ms: number;
}

export interface CriterionReviewResult {
  criterion_index: number;
  criterion_text: string;
  status: CriterionVerdictStatus;
  student_evidence_quote: string;
  source_evidence_quote: string;
  source_section: string;
  source_page?: number | null;
  evidence_guard_passed: boolean;
  sympy_verified?: boolean | null;
  feedback: string;
}

export interface ProjectSubmissionRevision {
  revision_id: string;
  version: number;
  submitted_at_ms: number;
  deliverable_id: string;
  draft_snapshot: string;
  citations_snapshot: DeliverableCitation[];
  passed: boolean;
  criteria_results: CriterionReviewResult[];
  socratic_hint: string;
  hint_level: number;
  anti_spoiler_filtered: boolean;
  misconception_concepts: string[];
  recommended_chapter: string;
  recommended_section: string;
}

export interface ProjectDeliverable {
  deliverable_id: string;
  title: string;
  description: string;
  artifact_type:
    | "code"
    | "notebook"
    | "report"
    | "diagram"
    | "simulation"
    | "dataset"
    | "other";
  acceptance_criteria: string[];
  file_path: string;
  submitted_uri?: string | null;
  is_verified: boolean;
  feedback: string;
  draft_content?: string;
  citations?: DeliverableCitation[];
  updated_at_ms?: number;
}

export interface ProjectMilestone {
  milestone_id: string;
  title: string;
  description: string;
  status: ProjectMilestoneStatus;
  order_index: number;
  linked_chapter: string;
  linked_sections: string[];
  required_concept_ids: string[];
  deliverables: ProjectDeliverable[];
  acceptance_criteria: string[];
  estimated_minutes?: number | null;
  concept_badges?: MilestoneConceptBadge[];
  revisions?: ProjectSubmissionRevision[];
  template_kind?: MilestoneTemplateKind;
}

export interface ChapterProjectLink {
  link_id: string;
  course_id: string;
  document_name: string;
  chapter_name: string;
  section_names: string[];
  project_id: string;
  milestone_ids: string[];
  unlocked_by_concepts: string[];
  sync_status: "synced" | "out_of_date" | "pending";
  last_synced_ms?: number | null;
}

export interface ProjectStudioWorkspace {
  project_id: string;
  course_id: string;
  user_id: string;
  title: string;
  summary: string;
  discipline: DisciplineCategory;
  milestones: ProjectMilestone[];
  chapter_links: ChapterProjectLink[];
  active_milestone_id?: string | null;
  completion_percent: number;
  created_at_ms: number;
  updated_at_ms: number;
  building_blocks?: ProjectBuildingBlock[];
  source_suggestion_id?: string | null;
  custom_title_authored?: boolean;
  custom_summary_authored?: boolean;
  language?: "vi" | "en";
}

// ---------------------------------------------------------------------------
// Stage 4: Multi-Language Code Workbench (Symbolic Dry-Run + Inline PR Review)
// ---------------------------------------------------------------------------

export const SUPPORTED_CODE_LANGUAGES = {
  PYTHON: "python",
  TYPESCRIPT: "typescript",
  JAVASCRIPT: "javascript",
  CPP: "cpp",
  C: "c",
  JAVA: "java",
  RUST: "rust",
  GO: "go",
  SQL: "sql",
} as const;

export type SupportedCodeLanguage =
  (typeof SUPPORTED_CODE_LANGUAGES)[keyof typeof SUPPORTED_CODE_LANGUAGES];

export interface CodeFileBuffer {
  file_id: string;
  path: string;
  language: SupportedCodeLanguage;
  content: string;
  is_entrypoint: boolean;
  read_only: boolean;
  is_dirty: boolean;
  cursor_line?: number | null;
}

export interface SymbolicTraceStep {
  step_index: number;
  file_path: string;
  line_number: number;
  expression: string;
  variable_bindings: Record<string, string>;
  path_condition?: string | null;
  condition_outcome?: boolean | null;
  call_stack: string[];
  stdout_delta: string;
  note: string;
}

export interface SymbolicDryRunTrace {
  trace_id: string;
  language: SupportedCodeLanguage;
  entry_symbol: string;
  input_summary: string;
  steps: SymbolicTraceStep[];
  invariants_checked: string[];
  detected_anomalies: string[];
  final_state: Record<string, string>;
  passed: boolean;
  duration_ms?: number | null;
}

export const PR_REVIEW_SEVERITIES = {
  INFO: "info",
  SUGGESTION: "suggestion",
  WARNING: "warning",
  ERROR: "error",
  CRITICAL: "critical",
} as const;

export type PRReviewSeverity =
  (typeof PR_REVIEW_SEVERITIES)[keyof typeof PR_REVIEW_SEVERITIES];

export interface PRReviewComment {
  comment_id: string;
  file_path: string;
  start_line: number;
  end_line?: number | null;
  severity: PRReviewSeverity;
  category: string;
  title: string;
  body: string;
  concept_id?: string | null;
  suggested_patch?: string | null;
}

export const CODE_REVIEW_VERDICTS = {
  APPROVED: "approved",
  CHANGES_REQUESTED: "changes_requested",
  NEEDS_DISCUSSION: "needs_discussion",
} as const;

export type CodeReviewVerdict =
  (typeof CODE_REVIEW_VERDICTS)[keyof typeof CODE_REVIEW_VERDICTS];

export interface InlinePRReview {
  review_id: string;
  session_id: string;
  verdict: CodeReviewVerdict;
  summary: string;
  comments: PRReviewComment[];
  strengths: string[];
  next_concept_ids: string[];
  dry_run_trace?: SymbolicDryRunTrace | null;
  created_at_ms: number;
}

export interface CodeWorkbenchSession {
  session_id: string;
  user_id: string;
  course_id: string;
  document_name: string;
  section_name: string;
  project_id?: string | null;
  milestone_id?: string | null;
  language: SupportedCodeLanguage;
  files: CodeFileBuffer[];
  active_file_path: string;
  latest_trace?: SymbolicDryRunTrace | null;
  latest_review?: InlinePRReview | null;
  status: "editing" | "tracing" | "reviewed" | "completed";
  updated_at_ms: number;
}
