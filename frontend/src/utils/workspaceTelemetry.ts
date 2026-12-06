import { DISCIPLINE_CATEGORIES } from "../types/futureStages.ts";
import type { DisciplineCategory } from "../types/futureStages.ts";
import type {
  BoardSheetKind,
  BoardTelemetry,
  CourseViewMode,
  GraphScope,
  GraphTelemetry,
  LessonTelemetry,
  LiveWorkspaceTelemetry,
  OmniBoardTab,
  ProjectStudioTelemetry,
  QuizSubMode,
  QuizTelemetry,
  ReaderMode,
  ReaderTelemetry,
  SimulationTelemetry,
} from "../types/telemetry.ts";

export interface WorkspaceTelemetryInput {
  captured_at_ms?: number;
  user_id?: string;
  language?: "vi" | "en" | string;
  studio_theme?: "swiss" | "sage" | "ivory" | "slate" | "dark" | string;
  course_id?: string;
  document_name?: string;
  section_name?: string;
  subsection_idx?: number;
  course_view_mode?: CourseViewMode | string;
  depth_mode?: "deep" | "express" | string;
  active_tab?: OmniBoardTab | string;
  quiz_sub_mode?: QuizSubMode | string;
  stage_lock?: "auto" | "dialogue" | "split" | "board" | string;
  is_tutor_collapsed?: boolean;
  discipline_category?: DisciplineCategory | string | null;
  project_enabled?: boolean;
  project_frozen?: boolean;
  project_title?: string | null;
  reader?: Partial<ReaderTelemetry> | null;
  board?: Partial<BoardTelemetry> | null;
  graph?: Partial<GraphTelemetry> | null;
  quiz?: Partial<QuizTelemetry> | null;
  simulation?: Partial<SimulationTelemetry> | null;
  lesson?: Partial<LessonTelemetry> | null;
  project_studio?: Partial<ProjectStudioTelemetry> | null;
}

const VALID_LANGUAGES = new Set(["vi", "en"]);
const VALID_THEMES = new Set(["swiss", "sage", "ivory", "slate", "dark"]);
const VALID_COURSE_VIEWS = new Set(["section", "course"]);
const VALID_DEPTH_MODES = new Set(["deep", "express"]);
const VALID_OMNI_TABS = new Set(["scratchpad", "simulation", "graph", "quiz", "project"]);
const VALID_QUIZ_SUBMODES = new Set(["quiz", "fsrs"]);
const VALID_STAGE_LOCKS = new Set(["auto", "dialogue", "split", "board"]);
const VALID_READER_MODES = new Set(["pdf", "markdown", "figures"]);
const VALID_SHEET_KINDS = new Set(["teacher", "side", "student"]);
const VALID_GRAPH_SCOPES = new Set(["section", "all"]);
const VALID_DISCIPLINE_CATEGORIES = new Set<string>(
  Object.values(DISCIPLINE_CATEGORIES)
);

const LONE_SURROGATE_RE =
  /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/g;

export function truncateTelemetryText(value: unknown, maxChars: number): string {
  if (typeof value !== "string") return "";
  if (maxChars <= 0) return "";
  let sliced = value.length > maxChars ? value.slice(0, maxChars) : value;
  if (sliced.length > 0) {
    const lastCode = sliced.charCodeAt(sliced.length - 1);
    if (lastCode >= 0xd800 && lastCode <= 0xdbff) {
      sliced = sliced.slice(0, -1);
    }
  }
  return sliced.replace(LONE_SURROGATE_RE, "");
}

export function sanitizeNonNegInt(value: unknown, fallback: number = 0): number {
  if (typeof value !== "number" || !Number.isFinite(value)) return fallback;
  return Math.max(0, Math.trunc(value));
}

export function sanitizeNonNegFloat(value: unknown, fallback: number = 0): number {
  if (typeof value !== "number" || !Number.isFinite(value)) return fallback;
  return Math.max(0, value);
}

export function sanitizeCropBox(value: unknown): number[] | null {
  if (!Array.isArray(value) || value.length !== 4) return null;
  const out: number[] = [];
  for (const item of value) {
    if (typeof item !== "number" || !Number.isFinite(item)) {
      return null;
    }
    out.push(item);
  }
  return out;
}

export function createDefaultReaderTelemetry(): ReaderTelemetry {
  return {
    is_open: false,
    mode: "pdf",
    page_number: 1,
    source_file: "",
    section: "",
    highlighted_text: "",
    crop_box: null,
    zoom_pct: 100,
    dwell_seconds: 0,
  };
}

export function createDefaultBoardTelemetry(): BoardTelemetry {
  return {
    active_sheet_id: "",
    active_sheet_kind: "teacher",
    active_item_id: "",
    sheets_count: 0,
    items_count: 0,
    drawing_mode: false,
  };
}

export function createDefaultGraphTelemetry(): GraphTelemetry {
  return {
    selected_node_id: "",
    selected_node_label: "",
    has_misconception: false,
    misconception_detail: "",
    scope: "section",
  };
}

export function createDefaultQuizTelemetry(): QuizTelemetry {
  return {
    total_questions: 0,
    answered_count: 0,
    current_question_idx: 0,
    current_question_text: "",
    answer_change_count: 0,
    is_graded: false,
    score: null,
    due_fsrs_count: 0,
    active_fsrs_concept_id: "",
    is_fsrs_revealed: false,
  };
}

export function createDefaultSimulationTelemetry(): SimulationTelemetry {
  return {
    active_simulation_id: "",
    title: "",
    widget_values: {},
  };
}

export function createDefaultLessonTelemetry(): LessonTelemetry {
  return {
    has_active_session: false,
    status: "",
    current_step_idx: 0,
    total_steps: 0,
    paused_concept: "",
  };
}

export function createDefaultProjectStudioTelemetry(): ProjectStudioTelemetry {
  return {
    active_milestone_id: null,
    active_milestone_status: null,
    active_deliverable_id: null,
    draft_char_count: 0,
    submission_count: 0,
    pinned_blocks_count: 0,
    unmet_criteria_count: 0,
    linked_chapter: "",
  };
}

export function sanitizeReaderTelemetry(
  input?: Partial<ReaderTelemetry> | null
): ReaderTelemetry {
  const mode: ReaderMode =
    input?.mode && VALID_READER_MODES.has(input.mode) ? input.mode : "pdf";
  return {
    is_open: Boolean(input?.is_open),
    mode,
    page_number: sanitizeNonNegInt(input?.page_number, 1),
    source_file: typeof input?.source_file === "string" ? input.source_file : "",
    section: typeof input?.section === "string" ? input.section : "",
    highlighted_text: truncateTelemetryText(input?.highlighted_text, 600),
    crop_box: sanitizeCropBox(input?.crop_box),
    zoom_pct: sanitizeNonNegInt(input?.zoom_pct, 100),
    dwell_seconds: sanitizeNonNegFloat(input?.dwell_seconds, 0),
  };
}

export function sanitizeBoardTelemetry(
  input?: Partial<BoardTelemetry> | null
): BoardTelemetry {
  const active_sheet_kind: BoardSheetKind =
    input?.active_sheet_kind && VALID_SHEET_KINDS.has(input.active_sheet_kind)
      ? input.active_sheet_kind
      : "teacher";
  return {
    active_sheet_id:
      typeof input?.active_sheet_id === "string" ? input.active_sheet_id : "",
    active_sheet_kind,
    active_item_id:
      typeof input?.active_item_id === "string" ? input.active_item_id : "",
    sheets_count: sanitizeNonNegInt(input?.sheets_count, 0),
    items_count: sanitizeNonNegInt(input?.items_count, 0),
    drawing_mode: Boolean(input?.drawing_mode),
  };
}

export function sanitizeGraphTelemetry(
  input?: Partial<GraphTelemetry> | null
): GraphTelemetry {
  const scope: GraphScope =
    input?.scope && VALID_GRAPH_SCOPES.has(input.scope) ? input.scope : "section";
  return {
    selected_node_id:
      typeof input?.selected_node_id === "string" ? input.selected_node_id : "",
    selected_node_label:
      typeof input?.selected_node_label === "string" ? input.selected_node_label : "",
    has_misconception: Boolean(input?.has_misconception),
    misconception_detail:
      typeof input?.misconception_detail === "string"
        ? input.misconception_detail
        : "",
    scope,
  };
}

export function sanitizeQuizTelemetry(
  input?: Partial<QuizTelemetry> | null
): QuizTelemetry {
  const rawScore = input?.score;
  const score =
    rawScore === null || rawScore === undefined
      ? null
      : typeof rawScore === "number" && Number.isFinite(rawScore)
        ? Math.max(0, rawScore)
        : null;
  return {
    total_questions: sanitizeNonNegInt(input?.total_questions, 0),
    answered_count: sanitizeNonNegInt(input?.answered_count, 0),
    current_question_idx: sanitizeNonNegInt(input?.current_question_idx, 0),
    current_question_text: truncateTelemetryText(input?.current_question_text, 300),
    answer_change_count: sanitizeNonNegInt(input?.answer_change_count, 0),
    is_graded: Boolean(input?.is_graded),
    score,
    due_fsrs_count: sanitizeNonNegInt(input?.due_fsrs_count, 0),
    active_fsrs_concept_id:
      typeof input?.active_fsrs_concept_id === "string"
        ? input.active_fsrs_concept_id
        : "",
    is_fsrs_revealed: Boolean(input?.is_fsrs_revealed),
  };
}

export function sanitizeSimulationTelemetry(
  input?: Partial<SimulationTelemetry> | null
): SimulationTelemetry {
  const rawValues = input?.widget_values;
  const widget_values: Record<string, unknown> = {};
  if (rawValues && typeof rawValues === "object" && !Array.isArray(rawValues)) {
    for (const [key, val] of Object.entries(rawValues)) {
      if (val !== undefined) {
        widget_values[key] = val;
      }
    }
  }
  return {
    active_simulation_id:
      typeof input?.active_simulation_id === "string"
        ? input.active_simulation_id
        : "",
    title: typeof input?.title === "string" ? input.title : "",
    widget_values,
  };
}

export function sanitizeLessonTelemetry(
  input?: Partial<LessonTelemetry> | null
): LessonTelemetry {
  return {
    has_active_session: Boolean(input?.has_active_session),
    status: typeof input?.status === "string" ? input.status : "",
    current_step_idx: sanitizeNonNegInt(input?.current_step_idx, 0),
    total_steps: sanitizeNonNegInt(input?.total_steps, 0),
    paused_concept:
      typeof input?.paused_concept === "string" ? input.paused_concept : "",
  };
}

export function sanitizeProjectStudioTelemetry(
  input?: Partial<ProjectStudioTelemetry> | null
): ProjectStudioTelemetry | null {
  if (!input || typeof input !== "object" || Array.isArray(input)) {
    return null;
  }
  return {
    active_milestone_id:
      typeof input.active_milestone_id === "string" &&
      input.active_milestone_id.trim()
        ? input.active_milestone_id.trim()
        : null,
    active_milestone_status:
      typeof input.active_milestone_status === "string" &&
      input.active_milestone_status.trim()
        ? input.active_milestone_status.trim()
        : null,
    active_deliverable_id:
      typeof input.active_deliverable_id === "string" &&
      input.active_deliverable_id.trim()
        ? input.active_deliverable_id.trim()
        : null,
    draft_char_count: sanitizeNonNegInt(input.draft_char_count, 0),
    submission_count: sanitizeNonNegInt(input.submission_count, 0),
    pinned_blocks_count: sanitizeNonNegInt(input.pinned_blocks_count, 0),
    unmet_criteria_count: sanitizeNonNegInt(input.unmet_criteria_count, 0),
    linked_chapter:
      typeof input.linked_chapter === "string"
        ? truncateTelemetryText(input.linked_chapter, 200)
        : "",
  };
}

export function buildWorkspaceTelemetrySnapshot(
  input: WorkspaceTelemetryInput
): LiveWorkspaceTelemetry {
  const language =
    input.language && VALID_LANGUAGES.has(input.language)
      ? (input.language as "vi" | "en")
      : "vi";
  const studio_theme =
    input.studio_theme && VALID_THEMES.has(input.studio_theme)
      ? (input.studio_theme as "swiss" | "sage" | "ivory" | "slate" | "dark")
      : "swiss";
  const course_view_mode =
    input.course_view_mode && VALID_COURSE_VIEWS.has(input.course_view_mode)
      ? (input.course_view_mode as CourseViewMode)
      : "section";
  const depth_mode =
    input.depth_mode && VALID_DEPTH_MODES.has(input.depth_mode)
      ? (input.depth_mode as "deep" | "express")
      : "deep";
  const active_tab =
    input.active_tab && VALID_OMNI_TABS.has(input.active_tab)
      ? (input.active_tab as OmniBoardTab)
      : "scratchpad";
  const quiz_sub_mode =
    input.quiz_sub_mode && VALID_QUIZ_SUBMODES.has(input.quiz_sub_mode)
      ? (input.quiz_sub_mode as QuizSubMode)
      : "quiz";
  const stage_lock =
    input.stage_lock && VALID_STAGE_LOCKS.has(input.stage_lock)
      ? (input.stage_lock as "auto" | "dialogue" | "split" | "board")
      : "auto";

  const capturedAt =
    typeof input.captured_at_ms === "number" && Number.isFinite(input.captured_at_ms)
      ? Math.max(0, Math.trunc(input.captured_at_ms))
      : Date.now();
  const rawDiscipline =
    typeof input.discipline_category === "string"
      ? input.discipline_category.trim()
      : "";
  const discipline_category: DisciplineCategory | null =
    rawDiscipline && VALID_DISCIPLINE_CATEGORIES.has(rawDiscipline)
      ? (rawDiscipline as DisciplineCategory)
      : null;
  const rawProjectTitle =
    typeof input.project_title === "string" ? input.project_title.trim() : "";
  const project_title: string | null = rawProjectTitle
    ? truncateTelemetryText(rawProjectTitle, 200)
    : null;

  return {
    captured_at_ms: capturedAt,
    user_id: typeof input.user_id === "string" && input.user_id ? input.user_id : "guest_01",
    language,
    studio_theme,
    course_id: typeof input.course_id === "string" ? input.course_id : "",
    document_name: typeof input.document_name === "string" ? input.document_name : "",
    section_name: typeof input.section_name === "string" ? input.section_name : "",
    subsection_idx: sanitizeNonNegInt(input.subsection_idx, 0),
    course_view_mode,
    depth_mode,
    active_tab,
    quiz_sub_mode,
    stage_lock,
    is_tutor_collapsed: Boolean(input.is_tutor_collapsed),
    discipline_category,
    project_enabled: Boolean(input.project_enabled),
    project_frozen: Boolean(input.project_frozen),
    project_title,
    reader: sanitizeReaderTelemetry(input.reader),
    board: sanitizeBoardTelemetry(input.board),
    graph: sanitizeGraphTelemetry(input.graph),
    quiz: sanitizeQuizTelemetry(input.quiz),
    simulation: sanitizeSimulationTelemetry(input.simulation),
    lesson: sanitizeLessonTelemetry(input.lesson),
    project_studio: sanitizeProjectStudioTelemetry(input.project_studio),
  };
}

export function serializeTelemetryTransitionKey(
  snapshot: LiveWorkspaceTelemetry
): string {
  return JSON.stringify({
    user_id: snapshot.user_id,
    language: snapshot.language,
    studio_theme: snapshot.studio_theme,
    course_id: snapshot.course_id,
    document_name: snapshot.document_name,
    section_name: snapshot.section_name,
    subsection_idx: snapshot.subsection_idx,
    course_view_mode: snapshot.course_view_mode,
    depth_mode: snapshot.depth_mode,
    active_tab: snapshot.active_tab,
    quiz_sub_mode: snapshot.quiz_sub_mode,
    stage_lock: snapshot.stage_lock,
    is_tutor_collapsed: snapshot.is_tutor_collapsed,
    discipline_category: snapshot.discipline_category ?? null,
    project_enabled: Boolean(snapshot.project_enabled),
    project_frozen: Boolean(snapshot.project_frozen),
    project_title: snapshot.project_title ?? null,
    reader: {
      is_open: snapshot.reader.is_open,
      mode: snapshot.reader.mode,
      page_number: snapshot.reader.page_number,
      source_file: snapshot.reader.source_file,
      section: snapshot.reader.section,
      highlighted_text: snapshot.reader.highlighted_text,
      crop_box: snapshot.reader.crop_box,
      zoom_pct: snapshot.reader.zoom_pct,
    },
    board: snapshot.board,
    graph: snapshot.graph,
    quiz: snapshot.quiz,
    simulation: {
      active_simulation_id: snapshot.simulation.active_simulation_id,
      title: snapshot.simulation.title,
    },
    lesson: snapshot.lesson,
    project_studio: snapshot.project_studio ?? null,
  });
}
