import type { DisciplineCategory } from "./futureStages.ts";
import type { UIActionPayload } from "./uiActions.ts";

export type OmniBoardTab = "scratchpad" | "simulation" | "graph" | "quiz" | "project";
export type OmniTab = OmniBoardTab;
export type CourseViewMode = "section" | "course";
export type QuizSubMode = "quiz" | "fsrs";
export type ReaderMode = "pdf" | "markdown" | "figures";
export type BoardSheetKind = "teacher" | "side" | "student";
export type GraphScope = "section" | "all";

export interface ReaderTelemetry {
  is_open: boolean;
  mode: ReaderMode;
  page_number: number;
  source_file: string;
  section: string;
  highlighted_text: string;
  crop_box?: number[] | null;
  zoom_pct: number;
  dwell_seconds: number;
}

export interface BoardTelemetry {
  active_sheet_id: string;
  active_sheet_kind: BoardSheetKind;
  active_item_id: string;
  sheets_count: number;
  items_count: number;
  drawing_mode: boolean;
}

export interface GraphTelemetry {
  selected_node_id: string;
  selected_node_label: string;
  has_misconception: boolean;
  misconception_detail: string;
  scope: GraphScope;
}

export interface QuizTelemetry {
  total_questions: number;
  answered_count: number;
  current_question_idx: number;
  current_question_text: string;
  answer_change_count: number;
  is_graded: boolean;
  score: number | null;
  due_fsrs_count: number;
  active_fsrs_concept_id: string;
  is_fsrs_revealed: boolean;
}

export interface SimulationTelemetry {
  active_simulation_id: string;
  title: string;
  widget_values: Record<string, unknown>;
}

export interface LessonTelemetry {
  has_active_session: boolean;
  status: string;
  current_step_idx: number;
  total_steps: number;
  paused_concept: string;
}

export interface ProjectStudioTelemetry {
  active_milestone_id?: string | null;
  active_milestone_status?: string | null;
  active_deliverable_id?: string | null;
  draft_char_count: number;
  submission_count: number;
  pinned_blocks_count: number;
  unmet_criteria_count: number;
  linked_chapter: string;
}

export interface WorkspaceTelemetrySnapshot {
  captured_at_ms: number;
  user_id: string;
  language: "vi" | "en";
  studio_theme: "swiss" | "sage" | "ivory" | "slate" | "dark";
  course_id: string;
  document_name: string;
  section_name: string;
  subsection_idx: number;
  course_view_mode: CourseViewMode;
  depth_mode: "deep" | "express";
  active_tab: OmniBoardTab;
  quiz_sub_mode: QuizSubMode;
  stage_lock: "auto" | "dialogue" | "split" | "board";
  is_tutor_collapsed: boolean;
  discipline_category: DisciplineCategory | null;
  project_enabled: boolean;
  project_frozen: boolean;
  project_title: string | null;
  reader: ReaderTelemetry;
  board: BoardTelemetry;
  graph: GraphTelemetry;
  quiz: QuizTelemetry;
  simulation: SimulationTelemetry;
  lesson: LessonTelemetry;
  project_studio?: ProjectStudioTelemetry | null;
}

export type LiveWorkspaceTelemetry = WorkspaceTelemetrySnapshot;

export const IMPLICIT_SIGNAL_KINDS = {
  QUIZ_ANSWER_HESITATION: "quiz_answer_hesitation",
  MISCONCEPTION_NODE_CLICK: "misconception_node_click",
  DIFFICULT_PAGE_DWELL: "difficult_page_dwell",
} as const;

export type ImplicitSignalKind =
  (typeof IMPLICIT_SIGNAL_KINDS)[keyof typeof IMPLICIT_SIGNAL_KINDS];

export const IMPLICIT_OBSERVER_DEFAULTS = {
  QUIZ_HESITATION_MIN_FLIPS: 2,
  DIFFICULT_PAGE_DWELL_SECONDS: 45,
  PER_FINGERPRINT_COOLDOWN_MS: 180_000,
  GLOBAL_SESSION_COOLDOWN_MS: 90_000,
} as const;

export interface TelemetrySignalPayload {
  user_id: string;
  kind: ImplicitSignalKind;
  fingerprint: string;
  target_id: string;
  metrics: Record<string, unknown>;
  workspace_telemetry?: WorkspaceTelemetrySnapshot | null;
}

export type TelemetrySignal = TelemetrySignalPayload;

export interface WorkspaceTelemetryMessagePayload {
  user_id: string;
  workspace_telemetry: WorkspaceTelemetrySnapshot;
}

export interface ImplicitObservationPayload {
  observation_id: string;
  kind: ImplicitSignalKind;
  fingerprint: string;
  target_id: string;
  title: string;
  message: string;
  suggested_prompt: string;
  suggested_ui_actions?: UIActionPayload[];
  cooldown_until_ms: number;
}
