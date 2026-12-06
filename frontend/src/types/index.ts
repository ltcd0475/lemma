import type { CourseModeState, CourseProjectState } from "./futureStages.ts";
import type { OmniBoardTab } from "./telemetry.ts";

export interface DocumentSummary {
  file_name: string;
  table_of_contents: Record<string, string[]>;
}

export interface DocumentProgress {
  total: number;
  learned: number;
  percent: number;
}

export type DepthMode = "deep" | "express";

export type StudioTheme = "swiss" | "sage" | "ivory" | "slate" | "dark";

export type BeatArchetype =
  | "intuition"
  | "definition_formula"
  | "derivation_proof"
  | "worked_example"
  | "algorithm_trace"
  | "comparison"
  | "synthesis";

export interface TeachingBeatInfo {
  beat_id: string;
  title: string;
  title_en?: string;
  archetype?: BeatArchetype | string;
  start_anchor?: string;
  markdown?: string;
  start_page?: number | null;
  end_page?: number | null;
  needs_simulation?: boolean;
}

export interface SectionHandoverData {
  from_section: string;
  file?: string;
  key_formulas?: string[];
  student_insights?: string[];
  unresolved_notes?: string[];
  summary_text: string;
}

export interface ParkedSectionSession {
  section: string;
  status: string;
  current_step_idx: number;
  total_steps: number;
  paused_concept?: string;
  pending_question?: string;
  depth_mode?: DepthMode;
}

export interface DocumentDetails {
  file_name: string;
  table_of_contents: Record<string, string[]>;
  progress: DocumentProgress;
  handovers?: SectionHandoverData[];
  parked_sessions?: ParkedSectionSession[];
  mode_state?: CourseModeState | null;
  project_state?: CourseProjectState | null;
}

export interface SubSectionItem {
  sub_id: string;
  title: string;
  start_page?: number;
  end_page?: number;
  raw_text?: string;
  markdown?: string;
  source_file?: string;
  source_label?: string;
}

export interface IngestionStatusData {
  file_name: string;
  status: "idle" | "processing" | "completed" | "error" | "cancelled";
  completed: number;
  total: number;
  percent: number;
  sections?: Record<string, "pending" | "processing" | "ready" | "error">;
  active_section?: string;
  error?: string | null;
}

export interface CurriculumStepItem {
  step_id?: string;
  step_title?: string;
  content_focus?: string;
  required_agents?: string[];
  seq_id?: number;
}

export interface VisualHotspot {
  id: string;
  label: string;
  box_2d: number[];
}

export interface VisualFigure {
  figure_id: string;
  title: string;
  caption?: string;
  image_url: string;
  page_number?: number;
  box_2d?: number[];
  hotspots?: VisualHotspot[];
  source_file?: string;
  source_label?: string;
}

export interface PageImageItem {
  page_number: number;
  image_url: string;
  source_file?: string;
  source_label?: string;
}

export interface VisualActionPayload {
  action: "open_figure" | "spotlight" | "draw_arrow" | "compare_regions" | "clear";
  figure_id?: string;
  box_2d?: number[];
  from_box?: number[];
  to_box?: number[];
  student_box?: number[];
  correct_box?: number[];
  label?: string;
}

export interface PedagogicalBeatItem {
  beat_id: string;
  markdown_chunk: string;
  speech_text?: string;
  visual_action?: VisualActionPayload | null;
  board_action?: BoardActionItem | null;
}

export type StageMode = "dialogue" | "split" | "board";
export type StageLockMode = "auto" | StageMode;

export interface StageDirectivePayload {
  mode: StageMode | "board_end";
  board_event?: "start" | "end";
  session_id?: string;
  title?: string;
  steps?: Array<{ id: string; op: string; label?: string }>;
  pin_takeaway?: string;
}

export interface SectionAgendaItem {
  id: string;
  topic: string;
  covered: boolean;
}

export interface PlayheadCommitPayload {
  truncated?: boolean;
  inline_barge_in?: boolean;
  committed_text?: string;
  committed_board_ids?: string[];
  visible_board_state?: BoardStateData;
  unspoken_tail?: Array<{
    id?: string;
    op?: string;
    title?: string;
    summary?: string;
  }>;
}

export type BoardOpType =
  | "new_sheet"
  | "write_eq"
  | "transform_eq"
  | "plot_math"
  | "vector_space"
  | "diagram_flow"
  | "matrix_op"
  | "add_node"
  | "connect"
  | "trace_step"
  | "emphasize"
  | "strike_out"
  | "note"
  | "fill_blank"
  | "pin_excerpt"
  | "pin_figure"
  | "pin_simulation";

export interface PlotFunctionSpec {
  expr: string;
  label?: string;
  color?: string;
  dashed?: boolean;
}

export interface PlotPointSpec {
  x: number;
  y: number;
  label?: string;
  color?: string;
}

export interface PlotSliderSpec {
  param: string;
  label?: string;
  min: number;
  max: number;
  step?: number;
  default: number;
}

export interface VectorSpec {
  ox?: number;
  oy?: number;
  dx: number;
  dy: number;
  label?: string;
  color?: string;
}

export interface DiagramNodeSpec {
  id: string;
  label: string;
  sublabel?: string;
  tone?: "default" | "cobalt" | "emerald" | "amber";
}

export interface DiagramEdgeSpec {
  from: string;
  to: string;
  label?: string;
  curved?: boolean;
}

export interface MatrixSpec {
  label?: string;
  rows: Array<Array<number | string>>;
}

export interface BoardActionItem {
  op: BoardOpType | "trace_table";
  id: string;
  sheet_id?: string;
  sheet_kind?: "teacher" | "side" | "student";
  title?: string;
  insert_after?: string;
  step_no?: number | null;
  narration?: string;
  latex?: string;
  from_id?: string;
  focus?: string;
  note?: string;
  reason?: string;
  label?: string;
  concept_id?: string;
  to_id?: string;
  row?: number | null;
  col?: number | null;
  table_id?: string;
  headers?: string[];
  row_values?: string[];
  rows?: string[][];
  target_id?: string;
  style?: string;
  color?: string;
  tone?: string;
  text?: string;
  prompt_latex?: string;
  blank_placeholder?: string;
  expected?: string;
  choices?: string[];
  hint?: string;
  markdown?: string;
  section_ref?: string;
  page_number?: number | null;
  source_file?: string;
  source_label?: string;
  source_kind?: "ai" | "student";
  figure_id?: string;
  image_url?: string;
  crop_box?: number[] | null;
  caption?: string;
  visual_action?: VisualActionPayload | null;
  annotations?: BoardActionItem[];
  struck_out?: boolean;
  strike_reason?: string;
  filled_value?: string;
  filled_correct?: boolean;
  simulation_id?: string;
  simulation?: InteractiveSimulationData | null;
  preset_params?: Record<string, number> | null;
  challenge?: Record<string, unknown> | null;
  x_domain?: number[] | null;
  y_domain?: number[] | null;
  functions?: PlotFunctionSpec[];
  points?: PlotPointSpec[];
  shaded_region?: { from_x?: number; to_x?: number; expr?: string; label?: string; color?: string } | null;
  slider?: PlotSliderSpec | null;
  vectors?: VectorSpec[];
  angle_arc?: { label?: string; radius?: number } | null;
  nodes?: DiagramNodeSpec[];
  edges?: DiagramEdgeSpec[];
  layout?: "lr" | "tb" | string;
  matrices?: MatrixSpec[];
  operator?: string;
  result_matrix?: MatrixSpec | null;
  highlight_row?: number | null;
  highlight_col?: number | null;
  highlight_cell?: number[] | null;
  pointer_label?: string;
  pinned_takeaway?: string;
}

export interface BoardSheetItem {
  sheet_id: string;
  title: string;
  sheet_kind?: "teacher" | "side" | "student";
  items: BoardActionItem[];
}

export interface BoardStateData {
  active_sheet_id: string;
  sheets: BoardSheetItem[];
}

export interface BoardSnapshotData {
  boardState: BoardStateData;
  activeTab: OmniBoardTab;
  visualAction?: VisualActionPayload | null;
  capturedAtLabel?: string;
}

export interface LessonSummaryCardData {
  section: string;
  mastered_concepts: string[];
  unresolved_concepts: string[];
  sheets_count: number;
  handover_digest?: SectionHandoverData;
  depth_mode?: DepthMode;
  next_section?: string;
  sub_id?: string;
  sub_title?: string;
  stage_idx?: number;
  total_stages?: number;
  next_sub_title?: string;
}

export interface SimulationParameterItem {
  name: string;
  label: string;
  min_val: number;
  max_val: number;
  default_val: number;
  step: number;
  unit?: string;
}

export interface InteractiveSimulationData {
  simulation_id: string;
  title: string;
  concept_id?: string;
  description?: string;
  html_code: string;
  parameters?: SimulationParameterItem[];
  teacher_preset?: Record<string, number>;
  challenge_prompt?: string;
  target_param?: string;
  target_value?: number | null;
  target_tolerance?: number;
}

export type SyllabusSourceRole = "skeleton" | "deep_theory" | "practice";

export interface SyllabusSourceSlice {
  doc_id: string;
  display_name: string;
  section: string;
  role: SyllabusSourceRole | string;
  seq_id?: number;
  start_page?: number | null;
  end_page?: number | null;
  main_entities?: string[];
  is_supplementary_new?: boolean;
}

export interface SectionDetail {
  section: string;
  unit_id?: string;
  chapter?: string;
  parent_id: string;
  seq_id: number;
  start_page?: number | null;
  end_page?: number | null;
  ingestion_status?: "pending" | "processing" | "ready" | "error";
  subsections?: SubSectionItem[];
  teaching_beats?: TeachingBeatInfo[];
  page_content: string;
  main_entities: string[];
  anchor_nodes: string[];
  curriculum_steps: CurriculumStepItem[];
  questions: string[];
  figures?: VisualFigure[];
  page_images?: PageImageItem[];
  learned_prerequisites: string[];
  unlearned_prerequisites: string[];
  next_section?: string;
  anticipatory_bridge?: {
    from_section?: string;
    target_section?: string;
    bridge_note?: string;
  } | null;
  handover?: SectionHandoverData | null;
  parked_session?: ParkedSectionSession | null;
  source_slices?: SyllabusSourceSlice[];
  has_new_supplement?: boolean;
  primary_doc_id?: string;
  dedup_ratio?: number;
}

export interface CourseSyllabusView {
  course_id: string;
  virtual_file_name: string;
  table_of_contents: Record<string, string[]>;
  units: Array<{
    unit_id: string;
    title: string;
    chapter: string;
    seq_id: number;
    has_new_supplement?: boolean;
    source_slices: SyllabusSourceSlice[];
  }>;
  sections: SectionDetail[];
  progress: DocumentProgress;
  handovers?: SectionHandoverData[];
  parked_sessions?: ParkedSectionSession[];
  ingestion_status?: IngestionStatusData;
  mode_state?: CourseModeState | null;
  project_state?: CourseProjectState | null;
}

export interface GraphNodeItem {
  id: string;
  label: string;
  display_label?: string;
  title?: string;
  type?: string;
  learned: boolean;
  is_main?: boolean;
  canonical_name?: string;
  aliases?: string[];
  has_misconception?: boolean;
  misconception_detail?: string;
  is_paused_target?: boolean;
  paused_question?: string;
  retrievability?: number | null;
  next_review_ms?: number | null;
}

export interface PedagogicalStackFrameInfo {
  frame_id: string;
  depth: number;
  frame_type: "course" | "main" | "section" | "side";
  topic: string;
  focused_element_id?: string;
  parent_sheet_id?: string;
  board_sheet_id?: string;
  compacted_summary?: string;
  return_digest?: string;
  status?: "active" | "popped";
}

export interface RestoredAgentMessage {
  agent_name: string;
  role?: string;
  content: string;
}

export interface ActiveLessonSession {
  session_id?: string;
  file: string;
  section: string;
  status: string;
  depth_mode?: DepthMode;
  current_step_idx: number;
  total_steps: number;
  paused_agent?: string;
  next_agent?: string;
  paused_concept?: string;
  pending_question: string;
  target_figure_id?: string;
  target_hotspot_label?: string;
  target_box?: number[] | null;
  board_state?: BoardStateData | null;
  pending_blank?: BoardActionItem | null;
  call_stack?: PedagogicalStackFrameInfo[];
  active_frame?: PedagogicalStackFrameInfo | null;
  section_agenda?: SectionAgendaItem[];
  restored_messages?: RestoredAgentMessage[];
}

export interface GraphEdgeItem {
  source: string;
  target: string;
  label: string;
}

export interface KnowledgeGraphData {
  file_name: string;
  nodes: GraphNodeItem[];
  edges: GraphEdgeItem[];
}

export interface QuizQuestionItem {
  question: string;
  options: string[];
  answer_idx: number;
  explanation: string;
  concept_id?: string;
  difficulty?: "easy" | "medium" | "hard";
  image_url?: string | null;
  figure_title?: string | null;
  page_number?: number | null;
  reference_quote?: string | null;
  answer_cues?: string | null;
}

export interface GradingResultData {
  score: number;
  correct: number;
  total: number;
  details: Array<Record<string, unknown>>;
  weak_concepts: string[];
  remediation_instruction: string;
  feedback: string;
}

export interface SourceBriefingData {
  file_name: string;
  synopsis: string;
  key_themes: string[];
  podcast_script: string;
  error?: string | null;
}

export interface PrerequisiteCheckPayload {
  target_file: string;
  target_section: string;
  concepts: string[];
  learned_prerequisites: string[];
  unlearned_prerequisites: string[];
}

export interface HealthComponentStatus {
  status: "connected" | "local_disk" | "error";
  details?: string;
  response?: string;
  error?: string;
}

export interface UserProfileItem {
  user_id: string;
  display_name: string;
  goal?: string;
  preferred_language?: "vi" | "en";
  created_at?: number | null;
  cognitive_profile?: Record<string, unknown>;
  due_count?: number;
  learned_count?: number;
}

export interface FsrsDueCardItem {
  concept_id: string;
  label: string;
  display_label?: string;
  canonical_name: string;
  description?: string;
  source_file?: string;
  source_label?: string;
  section?: string;
  retrievability: number;
  stability: number;
  difficulty: number;
  reps: number;
  lapses: number;
  next_review_ms: number;
  has_misconception?: boolean;
  misconception_detail?: string;
  prerequisites?: string[];
  interval_previews?: Record<string, string>;
}

export interface FsrsReviewResponse {
  status?: string;
  concept_id: string;
  retrievability?: number;
  due_count: number;
  boosted_prerequisites?: string[];
  interval_previews?: Record<string, string>;
}

export interface HealthStatus {
  status: "healthy" | "degraded" | "unhealthy";
  components: {
    qdrant: HealthComponentStatus;
    neo4j: HealthComponentStatus;
    llm: HealthComponentStatus;
  };
}

export interface CourseDocumentEntry {
  doc_id: string;
  display_name: string;
  original_filename?: string;
  added_at?: number | null;
  in_library?: boolean;
  ingestion_status?: string;
}

export interface CourseWorkspaceItem {
  course_id: string;
  title: string;
  description?: string;
  doc_count: number;
  documents: CourseDocumentEntry[];
  progress: {
    total: number;
    learned: number;
    percent: number;
  };
  due_count: number;
  parked_sessions?: Array<ParkedSectionSession & { file_name?: string }>;
  active_parked?: (ParkedSectionSession & { file_name?: string }) | null;
  created_at?: number | null;
  updated_at?: number | null;
  mode_state?: CourseModeState | null;
  project_state?: CourseProjectState | null;
}

export interface MatchedCourseRef {
  course_id: string;
  title: string;
  doc_id: string;
  display_name?: string;
}

export interface CourseNavigateTarget {
  course_id: string;
  title: string;
  doc_id?: string;
}

export interface ChatHistoryTurnItem {
  id: string;
  query: string;
  answer: string;
  summary?: string;
  file?: string;
  section?: string;
  timestamp?: number | null;
  is_lecture?: boolean;
}

export interface ProactiveActionChip {
  id: string;
  label: string;
  prompt?: string;
  ui_actions?: import("./uiActions.ts").UIActionPayload[];
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "tutor";
  content: string;
  timestamp: string;
  mode?: "AUTO_QA" | "GLOBAL_QA" | "LOCAL_QA" | "LEARNING";
  metadata?: {
    sources?: string[];
    scope_tier?: "section" | "document" | "library";
    scope_label?: string;
    matched_sections?: string[];
    verified_concepts?: string[];
    agent_name?: string;
    visual_beats?: PedagogicalBeatItem[];
    visual_actions?: VisualActionPayload[];
    board_actions?: BoardActionItem[];
    board_snapshot?: BoardSnapshotData | null;
    is_streaming?: boolean;
    is_chat_streaming?: boolean;
    is_stepper_bubble?: boolean;
    is_summary_card?: boolean;
    summary_card?: LessonSummaryCardData;
    full_notes?: string;
    simulation?: InteractiveSimulationData;
    is_return_digest?: boolean;
    return_digest?: string;
    frame_type?: "global" | "course" | "main" | "section" | "side";
    frame_tier?: "global" | "course" | "section" | "side";
    course_id?: string;
    source_labels?: Record<string, string>;
    matched_courses?: MatchedCourseRef[];
    navigate_to?: CourseNavigateTarget | null;
    delegated_from_section?: string;
    section_scope?: string;
    session?: ActiveLessonSession;
    board_state?: BoardStateData;
    action_chips?: ProactiveActionChip[];
    proactive_regime?: string;
    stack_event?: string;
    [key: string]: unknown;
  };
}

export interface TutorSuggestionChip {
  id: string;
  label: string;
  kind: "chat" | "action";
  prompt?: string;
  action?:
    | "reopen_pop"
    | "start_lesson"
    | "hint_checkpoint"
    | "pop_stack"
    | "open_fsrs"
    | "open_quiz"
    | "open_simulation";
}

export interface ProactiveNudge {
  id: string;
  message: string;
  suggestions?: string[];
  timestamp: number;
}

export interface LLMKeyItem {
  key_id: string;
  provider: string;
  masked_key: string;
  label: string;
  source: "env" | "ui" | string;
  enabled: boolean;
  status: "healthy" | "cooldown" | "daily_exhausted" | "invalid" | "disabled" | string;
  cooldown_remaining_s: number;
  in_flight: number;
  recent_requests_60s: number;
  max_rpm: number;
  total_calls: number;
  total_errors: number;
  last_error: string;
}

export interface LLMProviderMeta {
  id: string;
  label: string;
  supports_vision: boolean;
  supports_pdf_vision: boolean;
  requires_key: boolean;
  default_per_key_rpm: number;
  effective_per_key_rpm: number;
  custom_per_key_rpm?: number | null;
  default_model: string;
  models: string[];
  total_keys: number;
  usable_keys: number;
}

export interface LLMSettingsState {
  active_provider: string;
  active_model: string;
  split_roles_enabled: boolean;
  ingestion_provider: string;
  ingestion_model: string;
  vision_fallback_enabled: boolean;
  max_parallel_workers: number | null;
  effective_parallel_workers: number;
  telemetry: {
    provider: string;
    model: string;
    total_keys: number;
    usable_keys: number;
    in_flight: number;
    per_key_rpm: number;
    max_rpm: number;
    recent_requests_60s: number;
    cooldown_remaining_s: number;
    total_acquired: number;
    total_retries: number;
    total_rate_limit_waits: number;
  };
  providers: LLMProviderMeta[];
  keys: Record<string, LLMKeyItem[]>;
}

export interface LLMTestResult {
  ok: boolean;
  provider: string;
  model: string;
  masked_key?: string;
  key_id?: string;
  latency_ms?: number;
  reply?: string;
  error?: string;
  state?: LLMSettingsState;
}

export {
  IMPLICIT_OBSERVER_DEFAULTS,
  IMPLICIT_SIGNAL_KINDS,
} from "./telemetry.ts";
export type {
  BoardSheetKind,
  BoardTelemetry,
  CourseViewMode,
  GraphScope,
  GraphTelemetry,
  ImplicitObservationPayload,
  ImplicitSignalKind,
  LessonTelemetry,
  LiveWorkspaceTelemetry,
  OmniBoardTab,
  OmniTab,
  ProjectStudioTelemetry,
  QuizSubMode,
  QuizTelemetry,
  ReaderMode,
  ReaderTelemetry,
  SimulationTelemetry,
  TelemetrySignal,
  TelemetrySignalPayload,
  WorkspaceTelemetryMessagePayload,
  WorkspaceTelemetrySnapshot,
} from "./telemetry.ts";

export {
  UI_ACTION_DYNAMIC_OVERWRITE_OPS,
  UI_ACTION_STATUSES,
  UI_ACTION_TIER1_OPS,
  UI_ACTION_TIER2_OPS,
  UI_AUTONOMY_TIERS,
} from "./uiActions.ts";
export type {
  UIAction,
  UIActionConfirmPayload,
  UIActionDynamicOverwriteOp,
  UIActionErrorPayload,
  UIActionOp,
  UIActionPayload,
  UIActionResultPayload,
  UIActionStatus,
  UIActionTier1Op,
  UIActionTier2Op,
  UIActionWSEvent,
  UIAutonomyTier,
  UIStateUndoSnapshot,
  UIUndoEntry,
  UIUndoReaderSnapshot,
  UIUndoSnapshot,
} from "./uiActions.ts";

export {
  BG_EXTRACTION_STATUSES,
  BUILDING_BLOCK_SOURCE_SURFACES,
  CODE_REVIEW_VERDICTS,
  CONCEPT_READINESS_STATUSES,
  CRITERION_VERDICT_STATUSES,
  DISCIPLINE_CATEGORIES,
  INGEST_DEPTH_CHOICES,
  MILESTONE_TEMPLATE_KINDS,
  PR_REVIEW_SEVERITIES,
  PROJECT_BUILDING_BLOCK_KINDS,
  PROJECT_DIFFICULTIES,
  PROJECT_MILESTONE_STATUSES,
  PROJECT_SELECTION_MODES,
  SUPPORTED_CODE_LANGUAGES,
} from "./futureStages.ts";
export type {
  BgExtractionStatus,
  BuildingBlockSourceSurface,
  ChapterProjectLink,
  CodeFileBuffer,
  CodeReviewVerdict,
  CodeWorkbenchSession,
  ConceptReadinessStatus,
  CourseModeState,
  CourseProjectState,
  CriterionReviewResult,
  CriterionVerdictStatus,
  DeliverableCitation,
  DisciplineCategory,
  DisciplineProfile,
  IngestDepthChoice,
  IngestionModeConfig,
  InlinePRReview,
  LosslessModeSwitchRequest,
  LosslessModeSwitchResult,
  MilestoneConceptBadge,
  MilestoneTemplateKind,
  PRReviewComment,
  PRReviewSeverity,
  ProjectBuildingBlock,
  ProjectBuildingBlockKind,
  ProjectDeliverable,
  ProjectDifficulty,
  ProjectMilestone,
  ProjectMilestoneStatus,
  ProjectSelectionMode,
  ProjectStudioWorkspace,
  ProjectSubmissionRevision,
  ProjectSuggestion,
  SupportedCodeLanguage,
  SymbolicDryRunTrace,
  SymbolicTraceStep,
} from "./futureStages.ts";

