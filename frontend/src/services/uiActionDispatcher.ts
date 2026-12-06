import {
  UI_ACTION_DYNAMIC_OVERWRITE_OPS,
  UI_ACTION_TIER1_OPS,
  UI_ACTION_TIER2_OPS,
  UI_AUTONOMY_TIERS,
} from "../types/uiActions.ts";
import type {
  UIActionOp,
  UIActionPayload,
  UIAutonomyTier,
  UIUndoReaderSnapshot,
  UIUndoSnapshot,
} from "../types/uiActions.ts";
import type {
  ActiveLessonSession,
  BoardSnapshotData,
  BoardStateData,
  CourseViewMode,
  DepthMode,
  GradingResultData,
  GraphScope,
  InteractiveSimulationData,
  KnowledgeGraphData,
  QuizQuestionItem,
  QuizSubMode,
  ReaderMode,
  SectionDetail,
  SourceBriefingData,
  StageLockMode,
  StudioTheme,
} from "../types/index.ts";
import type { OmniBoardTab } from "../types/telemetry.ts";
import {
  DISCIPLINE_CATEGORIES,
  PROJECT_BUILDING_BLOCK_KINDS,
} from "../types/futureStages.ts";
import type {
  DisciplineCategory,
  ProjectBuildingBlock,
  ProjectBuildingBlockKind,
  ProjectSelectionMode,
} from "../types/futureStages.ts";
import { truncateTelemetryText } from "../utils/workspaceTelemetry.ts";

const VALID_DISCIPLINE_SET: ReadonlySet<string> = new Set(
  Object.values(DISCIPLINE_CATEGORIES)
);
const VALID_BLOCK_KIND_SET: ReadonlySet<string> = new Set(
  Object.values(PROJECT_BUILDING_BLOCK_KINDS)
);

export const TIER1_OP_SET: ReadonlySet<UIActionOp> = new Set<UIActionOp>(
  UI_ACTION_TIER1_OPS
);

export const TIER2_OP_SET: ReadonlySet<UIActionOp> = new Set<UIActionOp>(
  UI_ACTION_TIER2_OPS
);

export const DYNAMIC_OVERWRITE_OP_SET: ReadonlySet<UIActionOp> =
  new Set<UIActionOp>(UI_ACTION_DYNAMIC_OVERWRITE_OPS);

export const BACKEND_MUTATING_TIER2_OPS = [
  "delete_course",
  "delete_document",
  "remove_course_doc",
  "clear_chat_history",
  "clear_active_session",
  "delete_user_profile",
  "reset_user_profile",
  "delete_llm_key",
  "restart_lesson",
] as const;

export const BACKEND_MUTATING_TIER2_OP_SET: ReadonlySet<UIActionOp> = new Set(
  BACKEND_MUTATING_TIER2_OPS
);

export const CLIENT_OWNED_TIER2_OP_SET: ReadonlySet<UIActionOp> = new Set([
  "delete_student_sheet",
  "delete_student_scratch_item",
  "clear_board_ink",
  "overwrite_board_item",
]);

export const ASYNC_EPOCH_GUARDED_OP_SET: ReadonlySet<UIActionOp> = new Set([
  "generate_quiz",
  "generate_simulation",
  "create_user_profile",
  "spawn_board_simulation",
  "generate_briefing",
]);

export const ALL_UI_ACTION_OPS: ReadonlySet<UIActionOp> = new Set([
  ...UI_ACTION_TIER1_OPS,
  ...UI_ACTION_TIER2_OPS,
]);

export interface ReaderLiveState extends UIUndoReaderSnapshot {
  highlight_box?: number[] | null;
  source_filter?: string;
}

export interface CourseStage2LiveState {
  depth_mode: DepthMode;
  discipline_category: DisciplineCategory | null;
  project_enabled: boolean;
  project_frozen: boolean;
  project_selection_mode: ProjectSelectionMode;
  project_suggestion_id: string;
  project_title: string;
}

export interface UIActionLiveState {
  user_id: string;
  language: "vi" | "en";
  studio_theme: StudioTheme;
  depth_mode: DepthMode;
  discipline_category?: DisciplineCategory | null;
  project_enabled?: boolean;
  project_frozen?: boolean;
  project_selection_mode?: ProjectSelectionMode;
  project_suggestion_id?: string;
  project_title?: string;
  course_states?: Record<string, CourseStage2LiveState>;
  stage_lock: StageLockMode;
  active_omni_tab: OmniBoardTab;
  quiz_sub_mode: QuizSubMode;
  course_view_mode: CourseViewMode;
  course_id: string;
  document_name: string;
  section_name: string;
  subsection_idx: number;
  is_tutor_collapsed: boolean;
  is_tts_enabled: boolean;
  ambient_copilot_enabled: boolean;
  is_course_outline_open: boolean;
  is_llm_modal_open: boolean;
  is_upload_modal_open: boolean;
  upload_modal_mode: "create_course" | "add_to_course";
  upload_modal_course_id: string;
  course_search_query: string;
  reader: ReaderLiveState;
  board_state: BoardStateData;
  active_sheet_id: string;
  active_board_item_id: string;
  drawing_mode: boolean;
  time_travel_snapshot: BoardSnapshotData | null;
  selected_graph_node_id: string;
  graph_scope: GraphScope;
  graph_data: KnowledgeGraphData | null;
  sections: SectionDetail[];
  quiz_questions: QuizQuestionItem[];
  quiz_answers: Record<string, number>;
  grading_result: GradingResultData | null;
  quiz_answered_count: number;
  current_question_idx: number;
  revealed_fsrs_concept_id: string | null;
  due_fsrs_concept_ids: string[];
  briefing: SourceBriefingData | null;
  simulation: InteractiveSimulationData | null;
  simulation_params: Record<string, unknown>;
  widget_state: Record<string, Record<string, unknown>>;
  active_session: ActiveLessonSession | null;
  is_lesson_streaming: boolean;
  stepper_auto_play: boolean;
  stepper_speed: 1 | 1.5;
  stepper_frozen: boolean;
  active_project_milestone_id?: string;
  highlighted_project_criterion?: {
    milestone_id: string;
    criterion_index?: number | null;
    criterion_text?: string;
    socratic_question: string;
  } | null;
  project_building_blocks?: ProjectBuildingBlock[];
}

export interface UIActionPolicyDecision {
  effectiveTier: UIAutonomyTier;
  requiresConfirmation: boolean;
  reversible: boolean;
  escalatedByOverwrite: boolean;
  confirmationPrompt: string | null;
  reasonHint: string;
}

export interface AsyncEpochGuard {
  getEpoch: () => number;
  bump: () => number;
  isCurrent: (capturedEpoch: number) => boolean;
}

export function createAsyncEpochGuard(initialEpoch: number = 0): AsyncEpochGuard {
  let epoch = initialEpoch;
  return {
    getEpoch: () => epoch,
    bump: () => {
      epoch += 1;
      return epoch;
    },
    isCurrent: (capturedEpoch: number) => capturedEpoch === epoch,
  };
}

export interface ReaderNavigateCommand {
  mode?: ReaderMode;
  pageNumber?: number;
  section?: string;
  sourceFile?: string;
  highlightText?: string;
  highlightBox?: number[] | null;
  zoomPct?: number;
  sourceFilter?: string;
}

export interface UIActionExecutionContext {
  backendAlreadyExecuted?: boolean;
  epochGuard?: AsyncEpochGuard;
}

export interface UIActionHandlers {
  setActiveOmniTab: (tab: OmniBoardTab) => void;
  setQuizSubMode: (mode: QuizSubMode) => void;
  setDepthMode: (mode: DepthMode, courseId?: string) => Promise<void> | void;
  setCourseDiscipline?: (
    category: DisciplineCategory | null,
    courseId?: string
  ) => Promise<void> | void;
  setCourseProject?: (opts: {
    enabled: boolean;
    selectionMode?: ProjectSelectionMode;
    suggestionId?: string;
    customTitle?: string;
    customSummary?: string;
    courseId?: string;
  }) => Promise<void> | void;
  setStudioTheme: (theme: StudioTheme) => void;
  setLanguage: (language: "vi" | "en") => void;
  setStageLock: (lock: StageLockMode) => void;
  setIsTutorCollapsed: (collapsed: boolean) => void;
  setIsTtsEnabled: (enabled: boolean) => void;
  setAmbientCopilotEnabled: (enabled: boolean) => void;
  openReader: (target: ReaderNavigateCommand) => void;
  closeReader: () => void;
  selectCourse: (
    courseId: string,
    preferredDocId?: string,
    openTab?: OmniBoardTab
  ) => Promise<void> | void;
  setHubViewMode?: (view: "courses" | "projects") => void;
  selectDocument: (docName: string) => void;
  selectUnifiedSyllabus: (courseId?: string) => Promise<void> | void;
  selectSection: (section: string) => void;
  selectSubsection: (section: string, subIdx: number) => void;
  setCourseViewMode: (mode: CourseViewMode) => void;
  setCourseOutlineOpen: (open: boolean) => void;
  filterCourses: (
    query: string,
    navigateToHub: boolean
  ) => Promise<void> | void;
  selectGraphNode: (nodeId: string, openTab: boolean) => void;
  setGraphScope: (scope: GraphScope, openTab?: boolean) => void;
  markConceptsLearned: (conceptIds: string[]) => Promise<void> | void;
  focusBoardItem: (itemId: string, sheetId?: string) => void;
  switchBoardSheet: (sheetId: string) => void;
  createStudentSheet: (title?: string) => string | void;
  addStudentScratchItem: (rawInput: string, sheetId?: string) => string | void;
  setDrawingMode: (enabled: boolean) => void;
  submitBoardBlank: (answer: string, blankId?: string) => void;
  startLesson: (opts: {
    section?: string;
    subsectionIdx?: number;
    prerequisiteMode?: "auto" | "skip" | "bridge";
  }) => void;
  interruptLesson: () => void;
  resumeLesson: (
    action: "answer" | "continue",
    studentReply?: string,
    boardAnswer?: string
  ) => void;
  popStackFrame: () => void;
  generateQuiz: (
    section?: string,
    isEpochCurrent?: () => boolean
  ) => Promise<void> | void;
  focusQuizQuestion: (questionIdx: number, scroll?: boolean) => void;
  openFsrsReview: (courseId?: string) => Promise<void> | void;
  revealFsrsCard: (conceptId: string | null, openTab?: boolean) => void;
  generateSimulation: (
    focus?: string,
    isEpochCurrent?: () => boolean
  ) => Promise<void> | void;
  spawnBoardSimulation: (
    focus?: string,
    insertAfterId?: string,
    isEpochCurrent?: () => boolean
  ) => Promise<void> | void;
  setSimulationParams: (
    values: Record<string, unknown>,
    simulationId?: string,
    opts?: { replace?: boolean }
  ) => void;
  generateBriefing: (isEpochCurrent?: () => boolean) => Promise<void> | void;
  stepperControl: (opts: {
    command: string;
    speed?: 1 | 1.5;
    autoPlay?: boolean;
  }) => void;
  setLLMModalOpen: (open: boolean) => void;
  openUploadModal: (
    mode: "create_course" | "add_to_course",
    courseId?: string
  ) => void;
  closeUploadModal: () => void;
  switchUserProfile: (userId: string) => void;
  createUserProfile: (
    displayName: string,
    goal?: string,
    isEpochCurrent?: () => boolean
  ) => Promise<void> | void;
  enterTimeTravel: (
    messageId?: string,
    snapshot?: BoardSnapshotData | null
  ) => void;
  exitTimeTravel: () => void;
  deleteCourse: (
    courseId: string,
    opts: { backendAlreadyExecuted: boolean }
  ) => Promise<void> | void;
  deleteDocument: (
    fileName: string,
    opts: { backendAlreadyExecuted: boolean }
  ) => Promise<void> | void;
  removeCourseDoc: (
    docId: string,
    courseId: string | undefined,
    opts: { backendAlreadyExecuted: boolean }
  ) => Promise<void> | void;
  clearChatHistory: (
    opts: {
      scope?: string;
      targetFile?: string;
      targetSection?: string;
      courseId?: string;
    },
    execOpts: { backendAlreadyExecuted: boolean }
  ) => Promise<void> | void;
  clearActiveSession: (
    opts: { fileName?: string; sectionName?: string },
    execOpts: { backendAlreadyExecuted: boolean }
  ) => Promise<void> | void;
  deleteUserProfile: (
    userId: string,
    opts: { backendAlreadyExecuted: boolean }
  ) => Promise<void> | void;
  resetUserProfile: (
    userId: string | undefined,
    opts: { backendAlreadyExecuted: boolean }
  ) => Promise<void> | void;
  deleteStudentSheet: (sheetId: string) => void;
  deleteStudentScratchItem: (itemId: string, sheetId?: string) => void;
  clearBoardInk: (sheetId?: string) => void;
  overwriteBoardItem: (opts: {
    itemId: string;
    sheetId?: string;
    patch: Record<string, unknown>;
  }) => void;
  restartLesson: (opts: { backendAlreadyExecuted: boolean }) => Promise<void> | void;
  deleteLLMKey: (
    provider: string,
    keyId: string,
    opts: { backendAlreadyExecuted: boolean }
  ) => Promise<void> | void;
  focusProjectMilestone?: (opts: {
    milestoneId: string;
    switchTab: boolean;
  }) => Promise<void> | void;
  pinProjectBuildingBlock?: (opts: {
    milestoneId?: string;
    kind: ProjectBuildingBlockKind;
    title: string;
    content: string;
    latex?: string;
    diagramSpec?: string;
    sectionRef?: string;
    pageNumber?: number;
    sourceFile?: string;
  }) => Promise<string | void> | string | void;
  highlightProjectCriterion?: (opts: {
    milestoneId: string;
    criterionIndex?: number;
    criterionText?: string;
    socraticQuestion: string;
  }) => Promise<void> | void;
  // Optional undo-specific restoration helpers
  restoreBoardState?: (board: BoardStateData, activeItemId?: string) => void;
  restoreQuizState?: (opts: {
    questions: QuizQuestionItem[];
    answers: Record<string, number>;
    gradingResult: GradingResultData | null;
    currentIdx: number;
  }) => void;
  restoreSimulationState?: (opts: {
    simulation: InteractiveSimulationData | null;
    widgetState: Record<string, Record<string, unknown>>;
    simulationParams: Record<string, unknown>;
  }) => void;
  restoreBriefingState?: (briefing: SourceBriefingData | null) => void;
  restoreActiveSession?: (session: ActiveLessonSession | null) => void;
  restoreGraphAndSections?: (opts: {
    graphData: KnowledgeGraphData | null;
    sections: SectionDetail[];
  }) => void;
  restoreCourseSearchQuery?: (query: string) => void;
  restoreProjectBuildingBlocks?: (blocks: ProjectBuildingBlock[]) => void;
  restoreProjectStudioActionState?: (opts: {
    activeMilestoneId: string;
    highlightedCriterion: UIActionLiveState["highlighted_project_criterion"];
    buildingBlocks: ProjectBuildingBlock[];
  }) => void;
}

export function deepCloneValue<T>(value: T): T {
  if (value === null || value === undefined || typeof value !== "object") {
    return value;
  }
  if (typeof globalThis.structuredClone === "function") {
    try {
      return globalThis.structuredClone(value);
    } catch {
      // Fallback for non-cloneable reactive wrappers
    }
  }
  return JSON.parse(JSON.stringify(value)) as T;
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function readStringParam(
  params: Record<string, unknown>,
  keys: readonly string[],
  fallback: string = ""
): string {
  for (const key of keys) {
    const val = params[key];
    if (typeof val === "string" && val.trim().length > 0) {
      return val.trim();
    }
  }
  return fallback;
}

function readRawStringParam(
  params: Record<string, unknown>,
  keys: readonly string[]
): string | undefined {
  for (const key of keys) {
    const val = params[key];
    if (typeof val === "string") {
      return val;
    }
  }
  return undefined;
}

function readFiniteNumberParam(
  params: Record<string, unknown>,
  keys: readonly string[]
): number | undefined {
  for (const key of keys) {
    const raw = params[key];
    if (typeof raw === "number" && Number.isFinite(raw)) {
      return raw;
    }
    if (typeof raw === "string" && raw.trim() !== "") {
      const parsed = Number(raw);
      if (Number.isFinite(parsed)) return parsed;
    }
  }
  return undefined;
}

function readBooleanParam(
  params: Record<string, unknown>,
  keys: readonly string[]
): boolean | undefined {
  for (const key of keys) {
    const val = params[key];
    if (typeof val === "boolean") return val;
  }
  return undefined;
}

export function createDefaultUIActionLiveState(
  partial: Partial<UIActionLiveState> = {}
): UIActionLiveState {
  const defaultBoard: BoardStateData = partial.board_state
    ? deepCloneValue(partial.board_state)
    : {
        active_sheet_id: "sheet_1",
        sheets: [
          {
            sheet_id: "sheet_1",
            title: "Tờ nháp 1",
            sheet_kind: "teacher",
            items: [],
          },
        ],
      };

  return {
    user_id: partial.user_id ?? "guest_01",
    language: partial.language ?? "vi",
    studio_theme: partial.studio_theme ?? "swiss",
    depth_mode: partial.depth_mode ?? "deep",
    discipline_category: partial.discipline_category ?? null,
    project_enabled: partial.project_enabled ?? false,
    project_frozen: partial.project_frozen ?? false,
    project_selection_mode: partial.project_selection_mode ?? "none",
    project_suggestion_id: partial.project_suggestion_id ?? "",
    project_title: partial.project_title ?? "",
    ...(partial.course_states
      ? { course_states: deepCloneValue(partial.course_states) }
      : {}),
    stage_lock: partial.stage_lock ?? "auto",
    active_omni_tab: partial.active_omni_tab ?? "scratchpad",
    quiz_sub_mode: partial.quiz_sub_mode ?? "quiz",
    course_view_mode: partial.course_view_mode ?? "section",
    course_id: partial.course_id ?? "",
    document_name: partial.document_name ?? "",
    section_name: partial.section_name ?? "",
    subsection_idx: partial.subsection_idx ?? 0,
    is_tutor_collapsed: partial.is_tutor_collapsed ?? false,
    is_tts_enabled: partial.is_tts_enabled ?? false,
    ambient_copilot_enabled: partial.ambient_copilot_enabled ?? true,
    is_course_outline_open: partial.is_course_outline_open ?? false,
    is_llm_modal_open: partial.is_llm_modal_open ?? false,
    is_upload_modal_open: partial.is_upload_modal_open ?? false,
    upload_modal_mode: partial.upload_modal_mode ?? "create_course",
    upload_modal_course_id: partial.upload_modal_course_id ?? "",
    course_search_query: partial.course_search_query ?? "",
    reader: {
      is_open: partial.reader?.is_open ?? false,
      mode: partial.reader?.mode ?? "pdf",
      page_number: partial.reader?.page_number ?? 1,
      section: partial.reader?.section ?? "",
      source_file: partial.reader?.source_file ?? "",
      highlighted_text: partial.reader?.highlighted_text ?? "",
      zoom_pct: partial.reader?.zoom_pct ?? 100,
      highlight_box: partial.reader?.highlight_box ?? null,
      source_filter: partial.reader?.source_filter ?? "all",
    },
    board_state: defaultBoard,
    active_sheet_id:
      partial.active_sheet_id ?? defaultBoard.active_sheet_id ?? "sheet_1",
    active_board_item_id: partial.active_board_item_id ?? "",
    drawing_mode: partial.drawing_mode ?? false,
    time_travel_snapshot: partial.time_travel_snapshot ?? null,
    selected_graph_node_id: partial.selected_graph_node_id ?? "",
    graph_scope: partial.graph_scope ?? "section",
    graph_data: partial.graph_data ?? null,
    sections: partial.sections ?? [],
    quiz_questions: partial.quiz_questions ?? [],
    quiz_answers: partial.quiz_answers ?? {},
    grading_result: partial.grading_result ?? null,
    quiz_answered_count:
      partial.quiz_answered_count ??
      Object.keys(partial.quiz_answers ?? {}).length,
    current_question_idx: partial.current_question_idx ?? 0,
    revealed_fsrs_concept_id: partial.revealed_fsrs_concept_id ?? null,
    due_fsrs_concept_ids: partial.due_fsrs_concept_ids ?? [],
    briefing: partial.briefing ?? null,
    simulation: partial.simulation ?? null,
    simulation_params: partial.simulation_params ?? {},
    widget_state: partial.widget_state ?? {},
    active_session: partial.active_session ?? null,
    is_lesson_streaming: partial.is_lesson_streaming ?? false,
    stepper_auto_play: partial.stepper_auto_play ?? false,
    stepper_speed: partial.stepper_speed ?? 1,
    stepper_frozen: partial.stepper_frozen ?? false,
    active_project_milestone_id: partial.active_project_milestone_id ?? "",
    highlighted_project_criterion: partial.highlighted_project_criterion
      ? deepCloneValue(partial.highlighted_project_criterion)
      : null,
    project_building_blocks: partial.project_building_blocks
      ? deepCloneValue(partial.project_building_blocks)
      : [],
  };
}

const STAGE3_PROJECT_OPS = new Set<string>([
  "focus_project_milestone",
  "pin_project_building_block",
  "highlight_project_criterion",
]);

const STAGE3_FORBIDDEN_PARAM_KEYS = new Set<string>([
  "draft_content",
  "force_complete",
  "status",
  "is_verified",
]);

export function normalizeClientUIAction(raw: unknown): UIActionPayload | null {
  if (!isPlainRecord(raw)) return null;
  const rawOp =
    typeof raw.op === "string" ? raw.op.trim().toLowerCase() : "";
  if (!rawOp || !ALL_UI_ACTION_OPS.has(rawOp as UIActionOp)) {
    return null;
  }
  const op = rawOp as UIActionOp;
  const isTier2 = TIER2_OP_SET.has(op);
  const rawId =
    typeof raw.action_id === "string" && raw.action_id.trim()
      ? raw.action_id.trim()
      : `uia_client_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
  const rawParams = isPlainRecord(raw.params) ? { ...raw.params } : {};
  const params: Record<string, unknown> = {};
  const stripStage3Forbidden = STAGE3_PROJECT_OPS.has(op);
  for (const [k, v] of Object.entries(rawParams)) {
    if (stripStage3Forbidden && STAGE3_FORBIDDEN_PARAM_KEYS.has(k.trim().toLowerCase())) {
      continue;
    }
    params[k] = v;
  }
  const rawTier = raw.autonomy_tier;
  const autonomyTier: UIAutonomyTier = isTier2
    ? UI_AUTONOMY_TIERS.CONFIRM_REQUIRED
    : rawTier === UI_AUTONOMY_TIERS.CONFIRM_REQUIRED ||
        raw.requires_confirmation === true
      ? UI_AUTONOMY_TIERS.CONFIRM_REQUIRED
      : UI_AUTONOMY_TIERS.AUTO_UNDO;

  const requiresConfirmation =
    isTier2 || autonomyTier === UI_AUTONOMY_TIERS.CONFIRM_REQUIRED;
  const reversible = isTier2
    ? false
    : typeof raw.reversible === "boolean"
      ? raw.reversible
      : !requiresConfirmation;

  const label =
    typeof raw.label === "string" && raw.label.trim()
      ? raw.label.trim()
      : op;
  const reason = typeof raw.reason === "string" ? raw.reason.trim() : "";
  const confirmationPrompt =
    typeof raw.confirmation_prompt === "string" &&
    raw.confirmation_prompt.trim()
      ? raw.confirmation_prompt.trim()
      : null;
  const targetSummary =
    typeof raw.target_summary === "string" && raw.target_summary.trim()
      ? raw.target_summary.trim()
      : null;

  const continuationTurnId =
    typeof raw.continuation_turn_id === "string" && raw.continuation_turn_id.trim()
      ? raw.continuation_turn_id.trim()
      : null;
  const hopIndex =
    typeof raw.hop_index === "number" && Number.isFinite(raw.hop_index)
      ? Math.max(0, Math.min(3, Math.trunc(raw.hop_index)))
      : undefined;
  const maxHops =
    typeof raw.max_hops === "number" && Number.isFinite(raw.max_hops)
      ? Math.max(1, Math.min(3, Math.trunc(raw.max_hops)))
      : undefined;
  const awaitContinuation =
    typeof raw.await_continuation === "boolean" ? raw.await_continuation : undefined;

  return {
    action_id: rawId,
    op,
    params,
    autonomy_tier: autonomyTier,
    requires_confirmation: requiresConfirmation,
    reversible,
    label,
    reason,
    confirmation_prompt: confirmationPrompt,
    target_summary: targetSummary,
    ...(continuationTurnId ? { continuation_turn_id: continuationTurnId } : {}),
    ...(hopIndex !== undefined ? { hop_index: hopIndex } : {}),
    ...(maxHops !== undefined ? { max_hops: maxHops } : {}),
    ...(awaitContinuation !== undefined ? { await_continuation: awaitContinuation } : {}),
  };
}

function boardBlankHasLearnerWork(
  boardState: BoardStateData | null | undefined,
  blankId: string
): boolean {
  const sheets = boardState?.sheets || [];
  for (const sheet of sheets) {
    for (const item of sheet.items || []) {
      if (item.op !== "fill_blank") continue;
      if (blankId && item.id !== blankId) continue;
      if (
        (typeof item.filled_value === "string" &&
          item.filled_value.trim().length > 0) ||
        item.filled_correct === true
      ) {
        return true;
      }
    }
  }
  return false;
}

function buildDefaultConfirmPrompt(
  action: UIActionPayload,
  language: "vi" | "en"
): string {
  const target = action.target_summary ? ` (${action.target_summary})` : "";
  const label = action.label || action.op;
  return language === "en"
    ? `Confirm action: ${label}${target}?`
    : `Xác nhận thực hiện thao tác: ${label}${target}?`;
}

export function evaluateUIActionPolicy(
  action: UIActionPayload,
  liveState: UIActionLiveState,
  language: "vi" | "en" = liveState.language || "vi"
): UIActionPolicyDecision {
  // Tier 2 ALWAYS resolves to confirm_required regardless of incoming payload flags
  if (TIER2_OP_SET.has(action.op)) {
    const prompt =
      action.confirmation_prompt || buildDefaultConfirmPrompt(action, language);
    return {
      effectiveTier: UI_AUTONOMY_TIERS.CONFIRM_REQUIRED,
      requiresConfirmation: true,
      reversible: false,
      escalatedByOverwrite: false,
      confirmationPrompt: prompt,
      reasonHint: action.reason || prompt,
    };
  }

  // Dynamic Overwrite Escalation for the 4 designated Tier-1 ops
  if (DYNAMIC_OVERWRITE_OP_SET.has(action.op)) {
    const params = action.params || {};
    let shouldEscalate = Boolean(params.would_overwrite);
    let overwriteReason = "";

    if (action.op === "start_lesson") {
      const sessStatus = String(
        liveState.active_session?.status || ""
      )
        .trim()
        .toUpperCase();
      if (
        liveState.is_lesson_streaming ||
        ["WAITING_SOCRATIC", "INTERRUPTED", "ACTIVE", "PAUSED"].includes(
          sessStatus
        ) ||
        (Boolean(liveState.active_session) && !sessStatus)
      ) {
        shouldEscalate = true;
        overwriteReason =
          language === "en"
            ? "An active lesson session is in progress; starting a new lesson will overwrite current progress."
            : "Đang có phiên bài giảng dở dang; bắt đầu bài mới sẽ ghi đè tiến trình hiện tại.";
      }
    } else if (action.op === "generate_quiz") {
      const answeredCount = Math.max(
        liveState.quiz_answered_count || 0,
        Object.keys(liveState.quiz_answers || {}).length
      );
      if (answeredCount > 0 && !liveState.grading_result) {
        shouldEscalate = true;
        overwriteReason =
          language === "en"
            ? `You have ${answeredCount} ungraded quiz answer(s); generating a new quiz will overwrite them.`
            : `Em đã trả lời ${answeredCount} câu chưa chấm; tạo đề mới sẽ ghi đè bài làm hiện tại.`;
      }
    } else if (action.op === "generate_simulation") {
      const activeSimId = liveState.simulation?.simulation_id || "";
      const simVals =
        (Object.keys(liveState.simulation_params || {}).length > 0
          ? liveState.simulation_params
          : activeSimId
            ? liveState.widget_state?.[activeSimId]
            : undefined) || {};
      if (Boolean(activeSimId) && Object.keys(simVals).length > 0) {
        shouldEscalate = true;
        overwriteReason =
          language === "en"
            ? "The active simulation has modified parameters; generating a new one will replace this state."
            : "Mô phỏng hiện tại đang có thông số người học đã chỉnh; tạo mô phỏng mới sẽ thay thế trạng thái này.";
      }
    } else if (action.op === "submit_board_blank") {
      const blankId = readStringParam(params, ["blank_id", "target_id", "id"]);
      if (boardBlankHasLearnerWork(liveState.board_state, blankId)) {
        shouldEscalate = true;
        overwriteReason =
          language === "en"
            ? "This board exercise already has an answer; submitting will overwrite your previous work."
            : "Ô bài tập trên bảng đã có đáp án; gửi đáp án mới sẽ ghi đè bài làm trước đó.";
      }
    }

    if (shouldEscalate) {
      const prompt =
        action.confirmation_prompt ||
        overwriteReason ||
        buildDefaultConfirmPrompt(action, language);
      return {
        effectiveTier: UI_AUTONOMY_TIERS.CONFIRM_REQUIRED,
        requiresConfirmation: true,
        reversible: false,
        escalatedByOverwrite: true,
        confirmationPrompt: prompt,
        reasonHint: overwriteReason || action.reason || prompt,
      };
    }
  }

  if (
    action.autonomy_tier === UI_AUTONOMY_TIERS.CONFIRM_REQUIRED ||
    action.requires_confirmation
  ) {
    const prompt =
      action.confirmation_prompt || buildDefaultConfirmPrompt(action, language);
    return {
      effectiveTier: UI_AUTONOMY_TIERS.CONFIRM_REQUIRED,
      requiresConfirmation: true,
      reversible: false,
      escalatedByOverwrite: false,
      confirmationPrompt: prompt,
      reasonHint: action.reason || prompt,
    };
  }

  return {
    effectiveTier: UI_AUTONOMY_TIERS.AUTO_UNDO,
    requiresConfirmation: false,
    reversible: action.reversible ?? true,
    escalatedByOverwrite: false,
    confirmationPrompt: null,
    reasonHint: action.reason || action.label,
  };
}

const COURSE_STAGE2_ACTION_OP_SET: ReadonlySet<UIActionOp> = new Set<UIActionOp>([
  "set_depth_mode",
  "set_course_discipline",
  "set_course_project",
]);

function isCrossCourseTarget(
  targetCourseId: string,
  activeCourseId: string
): boolean {
  return Boolean(targetCourseId) && targetCourseId !== activeCourseId;
}

function readCourseStage2State(
  liveState: UIActionLiveState,
  courseId: string
): CourseStage2LiveState {
  if (!courseId || courseId === liveState.course_id) {
    return {
      depth_mode: liveState.depth_mode,
      discipline_category: liveState.discipline_category ?? null,
      project_enabled: Boolean(liveState.project_enabled),
      project_frozen: Boolean(liveState.project_frozen),
      project_selection_mode: liveState.project_selection_mode ?? "none",
      project_suggestion_id: liveState.project_suggestion_id ?? "",
      project_title: liveState.project_title ?? "",
    };
  }
  const perCourse = liveState.course_states?.[courseId];
  if (perCourse) {
    return {
      depth_mode: perCourse.depth_mode ?? "deep",
      discipline_category: perCourse.discipline_category ?? null,
      project_enabled: Boolean(perCourse.project_enabled),
      project_frozen: Boolean(perCourse.project_frozen),
      project_selection_mode: perCourse.project_selection_mode ?? "none",
      project_suggestion_id: perCourse.project_suggestion_id ?? "",
      project_title: perCourse.project_title ?? "",
    };
  }
  return {
    depth_mode: "deep",
    discipline_category: null,
    project_enabled: false,
    project_frozen: false,
    project_selection_mode: "none",
    project_suggestion_id: "",
    project_title: "",
  };
}

function writeCourseStage2State(
  liveState: UIActionLiveState,
  courseId: string,
  nextState: CourseStage2LiveState
): void {
  if (courseId) {
    liveState.course_states = {
      ...(liveState.course_states || {}),
      [courseId]: { ...nextState },
    };
  }
  if (!courseId || courseId === liveState.course_id) {
    liveState.depth_mode = nextState.depth_mode;
    liveState.discipline_category = nextState.discipline_category;
    liveState.project_enabled = nextState.project_enabled;
    liveState.project_frozen = nextState.project_frozen;
    liveState.project_selection_mode = nextState.project_selection_mode;
    liveState.project_suggestion_id = nextState.project_suggestion_id;
    liveState.project_title = nextState.project_title;
  }
}

function syncTopLevelStage2ForCourseSwitch(
  liveState: UIActionLiveState,
  prevCourseId: string,
  nextCourseId: string
): void {
  if (prevCourseId === nextCourseId) return;
  if (prevCourseId && !liveState.course_states?.[prevCourseId]) {
    liveState.course_states = {
      ...(liveState.course_states || {}),
      [prevCourseId]: {
        depth_mode: liveState.depth_mode,
        discipline_category: liveState.discipline_category ?? null,
        project_enabled: Boolean(liveState.project_enabled),
        project_frozen: Boolean(liveState.project_frozen),
        project_selection_mode: liveState.project_selection_mode ?? "none",
        project_suggestion_id: liveState.project_suggestion_id ?? "",
        project_title: liveState.project_title ?? "",
      },
    };
  }
  const nextPerCourse = nextCourseId ? liveState.course_states?.[nextCourseId] : undefined;
  if (nextPerCourse) {
    liveState.depth_mode = nextPerCourse.depth_mode ?? "deep";
    liveState.discipline_category = nextPerCourse.discipline_category ?? null;
    liveState.project_enabled = Boolean(nextPerCourse.project_enabled);
    liveState.project_frozen = Boolean(nextPerCourse.project_frozen);
    liveState.project_selection_mode = nextPerCourse.project_selection_mode ?? "none";
    liveState.project_suggestion_id = nextPerCourse.project_suggestion_id ?? "";
    liveState.project_title = nextPerCourse.project_title ?? "";
  } else {
    liveState.depth_mode = "deep";
    liveState.discipline_category = null;
    liveState.project_enabled = false;
    liveState.project_frozen = false;
    liveState.project_selection_mode = "none";
    liveState.project_suggestion_id = "";
    liveState.project_title = "";
  }
}

export function captureUIUndoSnapshot(
  action: UIActionPayload,
  liveState: UIActionLiveState,
  snapshotId?: string
): UIUndoSnapshot {
  const simId = liveState.simulation?.simulation_id || "";
  const simParams =
    Object.keys(liveState.simulation_params || {}).length > 0
      ? deepCloneValue(liveState.simulation_params)
      : simId && liveState.widget_state?.[simId]
        ? deepCloneValue(liveState.widget_state[simId])
        : {};
  const isCourseStage2Op = COURSE_STAGE2_ACTION_OP_SET.has(action.op);
  const targetCourseId = isCourseStage2Op
    ? readStringParam(action.params, ["course_id"], liveState.course_id)
    : "";
  const isCrossCourseStage2 =
    isCourseStage2Op &&
    isCrossCourseTarget(targetCourseId, liveState.course_id);
  const targetCourseState = isCrossCourseStage2
    ? readCourseStage2State(liveState, targetCourseId)
    : undefined;

  return {
    snapshot_id:
      snapshotId ||
      `snap_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
    action_id: action.action_id,
    op: action.op,
    label: action.label || action.op,
    captured_at_ms: Date.now(),
    studio_theme: liveState.studio_theme,
    language: liveState.language,
    depth_mode: liveState.depth_mode,
    discipline_category: liveState.discipline_category ?? null,
    project_enabled: liveState.project_enabled ?? false,
    project_frozen: liveState.project_frozen ?? false,
    project_selection_mode: liveState.project_selection_mode ?? "none",
    project_suggestion_id: liveState.project_suggestion_id ?? "",
    project_title: liveState.project_title ?? "",
    stage_lock: liveState.stage_lock,
    active_omni_tab: liveState.active_omni_tab,
    quiz_sub_mode: liveState.quiz_sub_mode,
    course_view_mode: liveState.course_view_mode,
    course_id: liveState.course_id,
    document_name: liveState.document_name,
    section_name: liveState.section_name,
    subsection_idx: liveState.subsection_idx,
    is_tutor_collapsed: liveState.is_tutor_collapsed,
    is_tts_enabled: liveState.is_tts_enabled,
    ambient_copilot_enabled: liveState.ambient_copilot_enabled,
    is_course_outline_open: liveState.is_course_outline_open,
    active_sheet_id:
      liveState.active_sheet_id || liveState.board_state?.active_sheet_id || "",
    active_board_item_id: liveState.active_board_item_id,
    selected_graph_node_id: liveState.selected_graph_node_id,
    graph_scope: liveState.graph_scope,
    current_question_idx: liveState.current_question_idx,
    simulation_params: simParams,
    user_id: liveState.user_id,
    reader: {
      is_open: liveState.reader.is_open,
      mode: liveState.reader.mode,
      page_number: liveState.reader.page_number,
      section: liveState.reader.section,
      source_file: liveState.reader.source_file,
      highlighted_text: liveState.reader.highlighted_text,
      zoom_pct: liveState.reader.zoom_pct,
    },
    restore_patch: {
      board_state: deepCloneValue(liveState.board_state),
      drawing_mode: liveState.drawing_mode,
      time_travel_snapshot: deepCloneValue(liveState.time_travel_snapshot),
      is_llm_modal_open: liveState.is_llm_modal_open,
      is_upload_modal_open: liveState.is_upload_modal_open,
      upload_modal_mode: liveState.upload_modal_mode,
      upload_modal_course_id: liveState.upload_modal_course_id,
      course_search_query: liveState.course_search_query,
      revealed_fsrs_concept_id: liveState.revealed_fsrs_concept_id,
      quiz_questions: deepCloneValue(liveState.quiz_questions),
      quiz_answers: deepCloneValue(liveState.quiz_answers),
      grading_result: deepCloneValue(liveState.grading_result),
      briefing: deepCloneValue(liveState.briefing),
      simulation: deepCloneValue(liveState.simulation),
      widget_state: deepCloneValue(liveState.widget_state),
      active_session: deepCloneValue(liveState.active_session),
      is_lesson_streaming: liveState.is_lesson_streaming,
      stepper_auto_play: liveState.stepper_auto_play,
      stepper_speed: liveState.stepper_speed,
      stepper_frozen: liveState.stepper_frozen,
      active_project_milestone_id: liveState.active_project_milestone_id ?? "",
      highlighted_project_criterion: deepCloneValue(
        liveState.highlighted_project_criterion ?? null
      ),
      project_building_blocks: deepCloneValue(
        liveState.project_building_blocks ?? []
      ),
      reader_highlight_box: deepCloneValue(
        liveState.reader.highlight_box ?? null
      ),
      reader_source_filter: liveState.reader.source_filter ?? "all",
      graph_data:
        action.op === "mark_concepts_learned"
          ? deepCloneValue(liveState.graph_data)
          : undefined,
      sections:
        action.op === "mark_concepts_learned"
          ? deepCloneValue(liveState.sections)
          : undefined,
      ...(isCourseStage2Op
        ? {
            target_course_id: targetCourseId,
            ...(targetCourseState
              ? { target_course_state: targetCourseState }
              : {}),
          }
        : {}),
    },
  };
}

function resolveGraphNodeId(
  rawId: string,
  graphData: KnowledgeGraphData | null
): string {
  const clean = rawId.trim();
  if (!clean) return "";
  const nodes = graphData?.nodes || [];
  if (nodes.length === 0) return clean;
  const low = clean.toLowerCase();
  const exact =
    nodes.find((n) => n.id.toLowerCase() === low) ||
    nodes.find((n) => (n.canonical_name || "").toLowerCase() === low) ||
    nodes.find((n) => (n.label || "").toLowerCase() === low) ||
    nodes.find((n) => (n.display_label || "").toLowerCase() === low);
  if (exact) return exact.id;
  const partial = nodes.find(
    (n) =>
      n.id.toLowerCase().includes(low) ||
      (n.canonical_name || "").toLowerCase().includes(low) ||
      (n.label || "").toLowerCase().includes(low)
  );
  return partial ? partial.id : clean;
}

function buildBoardSnapshotForTimeTravel(
  liveState: UIActionLiveState,
  params: Record<string, unknown>
): BoardSnapshotData {
  const rawSnap = params.snapshot;
  if (
    isPlainRecord(rawSnap) &&
    isPlainRecord(rawSnap.boardState) &&
    Array.isArray(rawSnap.boardState.sheets)
  ) {
    return deepCloneValue(rawSnap as unknown as BoardSnapshotData);
  }
  return {
    boardState: deepCloneValue(liveState.board_state),
    activeTab: liveState.active_omni_tab,
    capturedAtLabel:
      readStringParam(params, ["captured_at_label", "message_id"]) ||
      new Date().toLocaleTimeString(),
  };
}

export type UIActionCommandHandler = (
  action: UIActionPayload,
  liveState: UIActionLiveState,
  ctx: UIActionExecutionContext
) => Promise<void> | void;

export function createUIActionCommandRegistry(
  handlers: UIActionHandlers
): Record<UIActionOp, UIActionCommandHandler> {
  const isEpochCurrentFor = (ctx: UIActionExecutionContext): (() => boolean) => {
    const guard = ctx.epochGuard;
    if (!guard) return () => true;
    const captured = guard.getEpoch();
    return () => guard.isCurrent(captured);
  };

  return {
    // 1. switch_omni_tab
    switch_omni_tab: (action, liveState) => {
      const rawTab = readStringParam(action.params, ["tab", "active_tab"]);
      const tab: OmniBoardTab =
        rawTab === "simulation" ||
        rawTab === "graph" ||
        rawTab === "quiz" ||
        rawTab === "project" ||
        rawTab === "scratchpad"
          ? rawTab
          : "scratchpad";
      if (liveState.time_travel_snapshot) {
        handlers.exitTimeTravel();
        liveState.time_travel_snapshot = null;
      }
      handlers.setActiveOmniTab(tab);
      liveState.active_omni_tab = tab;
    },

    // 2. switch_quiz_submode
    switch_quiz_submode: (action, liveState) => {
      const rawSub = readStringParam(action.params, [
        "sub_mode",
        "submode",
        "mode",
      ]);
      const subMode: QuizSubMode = rawSub === "fsrs" ? "fsrs" : "quiz";
      handlers.setQuizSubMode(subMode);
      handlers.setActiveOmniTab("quiz");
      liveState.quiz_sub_mode = subMode;
      liveState.active_omni_tab = "quiz";
    },

    // 3. set_depth_mode
    set_depth_mode: (action, liveState) => {
      const rawMode = readStringParam(action.params, ["depth_mode", "mode"]);
      const mode: DepthMode = rawMode === "express" ? "express" : "deep";
      const courseId = readStringParam(
        action.params,
        ["course_id"],
        liveState.course_id
      );
      const prevState = readCourseStage2State(liveState, courseId);
      writeCourseStage2State(liveState, courseId, {
        ...prevState,
        depth_mode: mode,
      });
      return handlers.setDepthMode(mode, courseId || undefined);
    },

    // 3a. set_course_discipline
    set_course_discipline: (action, liveState) => {
      const courseId = readStringParam(
        action.params,
        ["course_id"],
        liveState.course_id
      );
      const rawCat =
        action.params.category !== undefined
          ? action.params.category
          : action.params.discipline;
      let nextCategory: DisciplineCategory | null;
      if (
        rawCat === null ||
        (typeof rawCat === "string" && rawCat.trim() === "")
      ) {
        nextCategory = null;
      } else if (typeof rawCat === "string") {
        const normalizedCat = rawCat.trim().toLowerCase();
        if (!VALID_DISCIPLINE_SET.has(normalizedCat)) {
          throw new Error(`Unsupported discipline category: ${rawCat}`);
        }
        nextCategory = normalizedCat as DisciplineCategory;
      } else {
        throw new Error("Invalid discipline category parameter");
      }
      const prevState = readCourseStage2State(liveState, courseId);
      writeCourseStage2State(liveState, courseId, {
        ...prevState,
        discipline_category: nextCategory,
      });
      return handlers.setCourseDiscipline?.(
        nextCategory,
        courseId || undefined
      );
    },

    // 3b. set_course_project
    set_course_project: (action, liveState) => {
      const courseId = readStringParam(
        action.params,
        ["course_id"],
        liveState.course_id
      );
      const rawSel = action.params.selection_mode;
      let selectionMode: ProjectSelectionMode | undefined;
      if (rawSel !== undefined) {
        if (typeof rawSel !== "string") {
          throw new Error("Invalid project selection_mode parameter");
        }
        const normalizedSel = rawSel.trim().toLowerCase();
        if (
          normalizedSel !== "suggested" &&
          normalizedSel !== "custom" &&
          normalizedSel !== "none"
        ) {
          throw new Error(`Unsupported project selection_mode: ${rawSel}`);
        }
        selectionMode = normalizedSel as ProjectSelectionMode;
      }
      const prevState = readCourseStage2State(liveState, courseId);
      const explicitEnabled = readBooleanParam(action.params, ["enabled"]);
      if (selectionMode === "none" && explicitEnabled === true) {
        throw new Error("Contradictory project parameters: enabled=true with selection_mode=none");
      }
      const enabled =
        explicitEnabled !== undefined
          ? explicitEnabled
          : selectionMode === "none"
            ? false
            : selectionMode !== undefined
              ? true
              : !prevState.project_enabled;
      const suggestionId =
        readStringParam(action.params, ["suggestion_id"]) || undefined;
      const customTitle = readRawStringParam(action.params, [
        "custom_title",
        "title",
      ]);
      const customSummary = readRawStringParam(action.params, [
        "custom_summary",
        "summary",
      ]);

      const prevSelectionMode = prevState.project_selection_mode ?? "none";
      const prevSuggestionId = prevState.project_suggestion_id ?? "";

      let nextFrozen = prevState.project_frozen;
      let nextSelectionMode: ProjectSelectionMode = prevSelectionMode;
      let nextSuggestionId = prevSuggestionId;
      let nextTitle = prevState.project_title;

      if (enabled) {
        nextFrozen = false;
      } else if (selectionMode === "none") {
        nextFrozen = false;
      } else {
        nextFrozen = Boolean(
          prevState.project_title ||
            prevState.project_suggestion_id ||
            prevSelectionMode === "suggested" ||
            prevSelectionMode === "custom"
        );
      }

      if (selectionMode) {
        nextSelectionMode = selectionMode;
      } else if (!enabled && !prevState.project_selection_mode) {
        nextSelectionMode = "none";
      }

      if (selectionMode === "none" && !enabled) {
        nextSuggestionId = "";
        nextTitle = "";
      } else if (selectionMode === "custom") {
        nextSuggestionId = "";
        if (customTitle !== undefined) {
          nextTitle = customTitle.trim();
        } else if (prevSelectionMode !== "custom") {
          nextTitle = "";
        }
      } else if (selectionMode === "suggested") {
        const resolvedSuggestionId =
          suggestionId ?? (enabled ? prevSuggestionId : "");
        nextSuggestionId = resolvedSuggestionId;
        if (customTitle !== undefined) {
          nextTitle = customTitle.trim();
        } else if (
          prevSelectionMode !== "suggested" ||
          resolvedSuggestionId !== prevSuggestionId
        ) {
          nextTitle = "";
        }
      } else {
        if (suggestionId !== undefined) {
          if (suggestionId !== prevSuggestionId) {
            nextTitle = "";
          }
          nextSuggestionId = suggestionId;
        }
        if (customTitle !== undefined) {
          nextTitle = customTitle.trim();
        }
      }

      writeCourseStage2State(liveState, courseId, {
        ...prevState,
        project_enabled: enabled,
        project_frozen: nextFrozen,
        project_selection_mode: nextSelectionMode,
        project_suggestion_id: nextSuggestionId,
        project_title: nextTitle,
      });

      return handlers.setCourseProject?.({
        enabled,
        ...(selectionMode ? { selectionMode } : {}),
        ...(suggestionId ? { suggestionId } : {}),
        ...(customTitle !== undefined
          ? { customTitle: customTitle.trim() }
          : {}),
        ...(customSummary !== undefined
          ? { customSummary: customSummary.trim() }
          : {}),
        ...(courseId ? { courseId } : {}),
      });
    },

    // 4. set_studio_theme
    set_studio_theme: (action, liveState) => {
      const rawTheme = readStringParam(action.params, [
        "theme",
        "studio_theme",
      ]);
      const theme: StudioTheme =
        rawTheme === "swiss" ||
        rawTheme === "sage" ||
        rawTheme === "ivory" ||
        rawTheme === "slate" ||
        rawTheme === "dark"
          ? rawTheme
          : "swiss";
      handlers.setStudioTheme(theme);
      liveState.studio_theme = theme;
    },

    // 5. set_language
    set_language: (action, liveState) => {
      const rawLang = readStringParam(action.params, ["language", "lang"]);
      const lang: "vi" | "en" = rawLang === "en" ? "en" : "vi";
      handlers.setLanguage(lang);
      liveState.language = lang;
    },

    // 6. set_stage_lock
    set_stage_lock: (action, liveState) => {
      const rawLock = readStringParam(action.params, ["stage_lock", "mode"]);
      const lock: StageLockMode =
        rawLock === "dialogue" ||
        rawLock === "split" ||
        rawLock === "board" ||
        rawLock === "auto"
          ? rawLock
          : "auto";
      handlers.setStageLock(lock);
      liveState.stage_lock = lock;
    },

    // 7. toggle_tutor_panel
    toggle_tutor_panel: (action, liveState) => {
      const explicit = readBooleanParam(action.params, ["collapsed"]);
      const next =
        explicit !== undefined ? explicit : !liveState.is_tutor_collapsed;
      handlers.setIsTutorCollapsed(next);
      liveState.is_tutor_collapsed = next;
    },

    // 8. toggle_tts
    toggle_tts: (action, liveState) => {
      const explicit = readBooleanParam(action.params, ["enabled"]);
      const next =
        explicit !== undefined ? explicit : !liveState.is_tts_enabled;
      handlers.setIsTtsEnabled(next);
      liveState.is_tts_enabled = next;
      liveState.stepper_auto_play = next;
    },

    // 9. toggle_ambient_copilot
    toggle_ambient_copilot: (action, liveState) => {
      const explicit = readBooleanParam(action.params, ["enabled"]);
      const next =
        explicit !== undefined ? explicit : !liveState.ambient_copilot_enabled;
      handlers.setAmbientCopilotEnabled(next);
      liveState.ambient_copilot_enabled = next;
    },

    // 10. open_reader
    open_reader: (action, liveState) => {
      const p = action.params;
      const rawMode = readStringParam(p, ["mode"]);
      const mode: ReaderMode | undefined =
        rawMode === "pdf" || rawMode === "markdown" || rawMode === "figures"
          ? rawMode
          : undefined;
      const pageNumber = readFiniteNumberParam(p, ["page_number", "page"]);
      const section = readRawStringParam(p, ["section", "section_name"]);
      const sourceFile = readRawStringParam(p, ["source_file"]);
      const highlightText = readRawStringParam(p, [
        "highlight_text",
        "highlighted_text",
      ]);
      const zoomPct = readFiniteNumberParam(p, ["zoom_pct", "zoom"]);
      const sourceFilter = readRawStringParam(p, ["source_filter"]);
      const rawBox = p.highlight_box;
      const highlightBox =
        Array.isArray(rawBox) &&
        rawBox.length === 4 &&
        rawBox.every((n) => typeof n === "number" && Number.isFinite(n))
          ? [...(rawBox as number[])]
          : undefined;

      const target: ReaderNavigateCommand = {
        mode: mode ?? liveState.reader.mode,
        section: section ?? (liveState.reader.section || liveState.section_name),
        ...(pageNumber !== undefined ? { pageNumber } : {}),
        ...(sourceFile !== undefined ? { sourceFile } : {}),
        ...(highlightText !== undefined ? { highlightText } : {}),
        ...(highlightBox !== undefined ? { highlightBox } : {}),
        ...(zoomPct !== undefined ? { zoomPct } : {}),
        ...(sourceFilter !== undefined ? { sourceFilter } : {}),
      };
      handlers.openReader(target);
      liveState.reader = {
        ...liveState.reader,
        is_open: true,
        mode: target.mode ?? liveState.reader.mode,
        page_number: target.pageNumber ?? liveState.reader.page_number,
        section: target.section ?? liveState.reader.section,
        source_file: target.sourceFile ?? liveState.reader.source_file,
        highlighted_text:
          target.highlightText ?? liveState.reader.highlighted_text,
        zoom_pct: target.zoomPct ?? liveState.reader.zoom_pct,
        highlight_box:
          target.highlightBox !== undefined
            ? target.highlightBox
            : liveState.reader.highlight_box,
        source_filter: target.sourceFilter ?? liveState.reader.source_filter,
      };
    },

    // 11. close_reader
    close_reader: (_action, liveState) => {
      handlers.closeReader();
      liveState.reader = {
        ...liveState.reader,
        is_open: false,
      };
    },

    // 12. reader_navigate
    reader_navigate: (action, liveState) => {
      const p = action.params;
      const rawMode = readStringParam(p, ["mode"]);
      const mode: ReaderMode | undefined =
        rawMode === "pdf" || rawMode === "markdown" || rawMode === "figures"
          ? rawMode
          : undefined;
      const pageNumber = readFiniteNumberParam(p, ["page_number", "page"]);
      const section = readRawStringParam(p, ["section", "section_name"]);
      const sourceFile = readRawStringParam(p, ["source_file"]);
      const highlightText = readRawStringParam(p, [
        "highlight_text",
        "highlighted_text",
      ]);
      const zoomPct = readFiniteNumberParam(p, ["zoom_pct", "zoom"]);
      const sourceFilter = readRawStringParam(p, ["source_filter"]);
      const rawBox = p.highlight_box;
      const highlightBox =
        rawBox === null
          ? null
          : Array.isArray(rawBox) &&
              rawBox.length === 4 &&
              rawBox.every((n) => typeof n === "number" && Number.isFinite(n))
            ? [...(rawBox as number[])]
            : undefined;

      const target: ReaderNavigateCommand = {
        mode: mode ?? liveState.reader.mode,
        section: section ?? (liveState.reader.section || liveState.section_name),
        ...(pageNumber !== undefined ? { pageNumber } : {}),
        ...(sourceFile !== undefined ? { sourceFile } : {}),
        ...(highlightText !== undefined ? { highlightText } : {}),
        ...(highlightBox !== undefined ? { highlightBox } : {}),
        ...(zoomPct !== undefined ? { zoomPct } : {}),
        ...(sourceFilter !== undefined ? { sourceFilter } : {}),
      };
      handlers.openReader(target);
      liveState.reader = {
        ...liveState.reader,
        is_open: true,
        mode: target.mode ?? liveState.reader.mode,
        page_number: target.pageNumber ?? liveState.reader.page_number,
        section: target.section ?? liveState.reader.section,
        source_file: target.sourceFile ?? liveState.reader.source_file,
        highlighted_text:
          target.highlightText ?? liveState.reader.highlighted_text,
        zoom_pct: target.zoomPct ?? liveState.reader.zoom_pct,
        highlight_box:
          target.highlightBox !== undefined
            ? target.highlightBox
            : liveState.reader.highlight_box,
        source_filter: target.sourceFilter ?? liveState.reader.source_filter,
      };
    },

    // 13. select_course
    select_course: (action, liveState) => {
      const prevCourseId = liveState.course_id;
      const courseId =
        readRawStringParam(action.params, ["course_id"]) ?? "";
      const docId = readRawStringParam(action.params, ["doc_id"]);
      const rawOpenTab = readStringParam(action.params, ["open_tab"]);
      const openTab: OmniBoardTab | undefined =
        rawOpenTab === "project" ||
        rawOpenTab === "scratchpad" ||
        rawOpenTab === "graph" ||
        rawOpenTab === "quiz" ||
        rawOpenTab === "simulation"
          ? rawOpenTab
          : undefined;
      liveState.course_id = courseId;
      syncTopLevelStage2ForCourseSwitch(liveState, prevCourseId, courseId);
      liveState.course_view_mode = "course";
      liveState.active_omni_tab = openTab ?? "scratchpad";
      if (docId) liveState.document_name = docId;
      return handlers.selectCourse(courseId, docId, openTab);
    },

    // 14. select_document
    select_document: (action, liveState) => {
      const docName = readStringParam(action.params, [
        "file_name",
        "doc_id",
        "document_name",
      ]);
      if (!docName) return;
      liveState.document_name = docName;
      liveState.section_name = "";
      handlers.selectDocument(docName);
    },

    // 15. select_unified_syllabus
    select_unified_syllabus: (action, liveState) => {
      const prevCourseId = liveState.course_id;
      const courseId = readStringParam(action.params, ["course_id"]);
      const effectiveCourseId = courseId || liveState.course_id;
      if (effectiveCourseId) {
        liveState.course_id = effectiveCourseId;
        syncTopLevelStage2ForCourseSwitch(
          liveState,
          prevCourseId,
          effectiveCourseId
        );
        liveState.document_name = `course::${effectiveCourseId}`;
      }
      return handlers.selectUnifiedSyllabus(courseId || undefined);
    },

    // 16. select_section
    select_section: (action, liveState) => {
      const section = readStringParam(action.params, [
        "section",
        "section_name",
        "target_section",
      ]);
      if (!section) return;
      liveState.section_name = section;
      liveState.subsection_idx = 0;
      liveState.course_view_mode = "section";
      liveState.active_omni_tab = "scratchpad";
      handlers.selectSection(section);
    },

    // 17. select_subsection
    select_subsection: (action, liveState) => {
      const section = readStringParam(
        action.params,
        ["section", "section_name", "target_section"],
        liveState.section_name
      );
      const rawIdx =
        readFiniteNumberParam(action.params, ["subsection_idx", "sub_idx"]) ?? 0;
      const subIdx = Math.max(0, Math.floor(rawIdx));
      if (section) liveState.section_name = section;
      liveState.subsection_idx = subIdx;
      handlers.selectSubsection(section, subIdx);
    },

    // 18. switch_course_view
    switch_course_view: (action, liveState) => {
      const rawMode = readStringParam(action.params, ["mode", "view_mode"]);
      const mode: CourseViewMode = rawMode === "course" ? "course" : "section";
      handlers.setCourseViewMode(mode);
      liveState.course_view_mode = mode;
    },

    // 19. toggle_course_outline
    toggle_course_outline: (action, liveState) => {
      const explicit = readBooleanParam(action.params, ["open"]);
      const next =
        explicit !== undefined ? explicit : !liveState.is_course_outline_open;
      handlers.setCourseOutlineOpen(next);
      liveState.is_course_outline_open = next;
    },

    // 20. filter_courses
    filter_courses: (action, liveState) => {
      const query =
        readRawStringParam(action.params, ["query", "search_query"]) ?? "";
      const navigateToHub =
        readBooleanParam(action.params, ["navigate_to_hub"]) ?? true;
      liveState.course_search_query = query;
      if (navigateToHub && liveState.course_id) {
        liveState.course_id = "";
      }
      return handlers.filterCourses(query, navigateToHub);
    },

    // 21. select_graph_node
    select_graph_node: (action, liveState) => {
      const rawId = readStringParam(action.params, [
        "node_id",
        "concept_id",
        "label",
      ]);
      const resolvedId = resolveGraphNodeId(rawId, liveState.graph_data);
      const openTab = readBooleanParam(action.params, ["open_tab"]) ?? true;
      if (!resolvedId) return;
      liveState.selected_graph_node_id = resolvedId;
      if (openTab) {
        liveState.active_omni_tab = "graph";
      }
      handlers.selectGraphNode(resolvedId, openTab);
    },

    // 22. set_graph_scope
    set_graph_scope: (action, liveState) => {
      const rawScope = readStringParam(action.params, ["scope"]);
      const scope: GraphScope = rawScope === "all" ? "all" : "section";
      const openTab = readBooleanParam(action.params, ["open_tab"]);
      liveState.graph_scope = scope;
      if (openTab) {
        liveState.active_omni_tab = "graph";
      }
      handlers.setGraphScope(scope, openTab);
    },

    // 23. mark_concepts_learned
    mark_concepts_learned: (action) => {
      const rawList = action.params.concept_ids;
      const conceptIds = Array.isArray(rawList)
        ? rawList.map((v) => String(v || "").trim()).filter(Boolean)
        : [];
      const single = readStringParam(action.params, ["concept_id", "node_id"]);
      if (conceptIds.length === 0 && single) {
        conceptIds.push(single);
      }
      if (conceptIds.length === 0) return;
      return handlers.markConceptsLearned(conceptIds);
    },

    // 24. focus_board_item
    focus_board_item: (action, liveState) => {
      const itemId = readStringParam(action.params, ["item_id", "target_id"]);
      const sheetId = readStringParam(action.params, ["sheet_id"]);
      if (!itemId) return;
      liveState.active_board_item_id = itemId;
      liveState.active_omni_tab = "scratchpad";
      liveState.time_travel_snapshot = null;
      if (
        sheetId &&
        liveState.board_state.sheets.some((s) => s.sheet_id === sheetId)
      ) {
        liveState.active_sheet_id = sheetId;
        liveState.board_state = {
          ...liveState.board_state,
          active_sheet_id: sheetId,
        };
      }
      handlers.focusBoardItem(itemId, sheetId || undefined);
    },

    // 25. switch_board_sheet
    switch_board_sheet: (action, liveState) => {
      const sheetId = readStringParam(action.params, [
        "sheet_id",
        "target_sheet_id",
        "id",
      ]);
      if (!sheetId) return;
      const targetExists = (liveState.board_state?.sheets || []).some(
        (s) => s.sheet_id === sheetId
      );
      if (!targetExists) return;
      liveState.active_sheet_id = sheetId;
      liveState.active_omni_tab = "scratchpad";
      liveState.board_state = {
        ...liveState.board_state,
        active_sheet_id: sheetId,
      };
      handlers.switchBoardSheet(sheetId);
    },

    // 26. create_student_sheet
    create_student_sheet: (action, liveState) => {
      const title = readRawStringParam(action.params, ["title"]);
      const createdId = handlers.createStudentSheet(title);
      const nextSheetId =
        typeof createdId === "string" && createdId
          ? createdId
          : `stu_sheet_${Date.now().toString(36)}`;
      const cloned = deepCloneValue(liveState.board_state);
      if (!cloned.sheets.some((s) => s.sheet_id === nextSheetId)) {
        cloned.sheets.push({
          sheet_id: nextSheetId,
          title:
            title ||
            (liveState.language === "en" ? "My Scratchpad" : "Nháp của em"),
          sheet_kind: "student",
          items: [],
        });
      }
      cloned.active_sheet_id = nextSheetId;
      liveState.board_state = cloned;
      liveState.active_sheet_id = nextSheetId;
      liveState.active_board_item_id = "";
      liveState.active_omni_tab = "scratchpad";
    },

    // 27. add_student_scratch_item
    add_student_scratch_item: (action, liveState) => {
      const text = readStringParam(action.params, [
        "text",
        "raw_input",
        "latex",
      ]);
      if (!text) return;
      const sheetId = readStringParam(action.params, ["sheet_id"]);
      const createdItemId = handlers.addStudentScratchItem(
        text,
        sheetId || undefined
      );
      const itemId =
        typeof createdItemId === "string" && createdItemId
          ? createdItemId
          : `stu_step_${Date.now().toString(36)}`;
      const cloned = deepCloneValue(liveState.board_state);
      const targetSheetId =
        sheetId || cloned.active_sheet_id || cloned.sheets[0]?.sheet_id || "sheet_1";
      let sheet = cloned.sheets.find((s) => s.sheet_id === targetSheetId);
      if (!sheet && cloned.sheets.length > 0) {
        sheet = cloned.sheets[0];
      }
      if (sheet) {
        sheet.items.push({
          op: "note",
          id: itemId,
          text,
          source_kind: "student",
        });
        cloned.active_sheet_id = sheet.sheet_id;
      }
      liveState.board_state = cloned;
      liveState.active_sheet_id = cloned.active_sheet_id;
      liveState.active_board_item_id = itemId;
      liveState.active_omni_tab = "scratchpad";
    },

    // 28. toggle_drawing_mode
    toggle_drawing_mode: (action, liveState) => {
      const explicit = readBooleanParam(action.params, ["enabled"]);
      const next = explicit !== undefined ? explicit : !liveState.drawing_mode;
      handlers.setDrawingMode(next);
      liveState.drawing_mode = next;
      if (next) {
        liveState.active_omni_tab = "scratchpad";
      }
    },

    // 29. submit_board_blank [DYN]
    submit_board_blank: (action, liveState) => {
      const answer = readStringParam(action.params, [
        "answer",
        "text",
        "value",
      ]);
      if (!answer) return;
      const blankId = readStringParam(action.params, [
        "blank_id",
        "target_id",
        "id",
      ]);
      handlers.submitBoardBlank(answer, blankId || undefined);
      const cloned = deepCloneValue(liveState.board_state);
      const activeSheetId =
        liveState.active_sheet_id || cloned.active_sheet_id || "";
      const activeSheet =
        cloned.sheets.find((s) => s.sheet_id === activeSheetId) ||
        cloned.sheets[0];

      let matched: (typeof cloned.sheets)[number]["items"][number] | undefined;
      if (blankId) {
        matched = activeSheet?.items.find(
          (it) => it.op === "fill_blank" && it.id === blankId
        );
        if (!matched) {
          for (const sh of cloned.sheets) {
            matched = sh.items.find(
              (it) => it.op === "fill_blank" && it.id === blankId
            );
            if (matched) break;
          }
        }
      } else {
        matched = [...(activeSheet?.items || [])]
          .reverse()
          .find((it) => it.op === "fill_blank" && !it.filled_correct);
        if (!matched) {
          for (const sh of cloned.sheets) {
            if (sh === activeSheet) continue;
            matched = [...(sh.items || [])]
              .reverse()
              .find((it) => it.op === "fill_blank" && !it.filled_correct);
            if (matched) break;
          }
        }
      }

      if (matched) {
        matched.filled_value = answer;
        liveState.active_board_item_id = matched.id;
      }
      liveState.board_state = cloned;
    },

    // 30. start_lesson [DYN]
    start_lesson: (action, liveState) => {
      const section = readStringParam(action.params, [
        "section",
        "section_name",
        "target_section",
      ]);
      const subsectionIdx = readFiniteNumberParam(action.params, [
        "subsection_idx",
        "sub_idx",
      ]);
      const rawPrereq = readStringParam(action.params, ["prerequisite_mode"]);
      const prerequisiteMode: "auto" | "skip" | "bridge" =
        rawPrereq === "skip" || rawPrereq === "bridge" ? rawPrereq : "auto";
      if (section) liveState.section_name = section;
      if (subsectionIdx !== undefined) {
        liveState.subsection_idx = Math.max(0, Math.floor(subsectionIdx));
      }
      liveState.course_view_mode = "section";
      liveState.active_omni_tab = "scratchpad";
      liveState.is_lesson_streaming = true;
      handlers.startLesson({
        section: section || undefined,
        subsectionIdx:
          subsectionIdx !== undefined
            ? Math.max(0, Math.floor(subsectionIdx))
            : undefined,
        prerequisiteMode,
      });
    },

    // 31. interrupt_lesson
    interrupt_lesson: (_action, liveState) => {
      handlers.interruptLesson();
      liveState.stepper_frozen = true;
    },

    // 32. resume_lesson
    resume_lesson: (action, liveState) => {
      const rawAct = readStringParam(action.params, ["action"]);
      const resumeAct: "answer" | "continue" =
        rawAct === "answer" ? "answer" : "continue";
      const studentReply =
        readRawStringParam(action.params, ["student_reply", "reply"]) ?? "";
      const boardAnswer =
        readRawStringParam(action.params, ["board_answer"]) ?? "";
      liveState.is_lesson_streaming = true;
      handlers.resumeLesson(resumeAct, studentReply, boardAnswer);
    },

    // 33. pop_stack_frame
    pop_stack_frame: () => {
      handlers.popStackFrame();
    },

    // 34. generate_quiz [DYN]
    generate_quiz: (action, liveState, ctx) => {
      const section = readStringParam(action.params, [
        "section",
        "target_section",
        "section_name",
      ]);
      if (section) liveState.section_name = section;
      liveState.quiz_sub_mode = "quiz";
      liveState.active_omni_tab = "quiz";
      liveState.quiz_answers = {};
      liveState.quiz_answered_count = 0;
      liveState.grading_result = null;
      liveState.current_question_idx = 0;
      return handlers.generateQuiz(section || undefined, isEpochCurrentFor(ctx));
    },

    // 35. focus_quiz_question
    focus_quiz_question: (action, liveState) => {
      const rawIdx =
        readFiniteNumberParam(action.params, ["question_idx", "index"]) ?? 0;
      const maxIdx = Math.max(0, liveState.quiz_questions.length - 1);
      const clampedIdx =
        liveState.quiz_questions.length > 0
          ? Math.max(0, Math.min(Math.floor(rawIdx), maxIdx))
          : Math.max(0, Math.floor(rawIdx));
      liveState.quiz_sub_mode = "quiz";
      liveState.active_omni_tab = "quiz";
      liveState.current_question_idx = clampedIdx;
      handlers.focusQuizQuestion(clampedIdx, true);
    },

    // 36. open_fsrs_review
    open_fsrs_review: (action, liveState) => {
      const courseId = readStringParam(action.params, ["course_id"]);
      if (courseId) liveState.course_id = courseId;
      liveState.quiz_sub_mode = "fsrs";
      liveState.active_omni_tab = "quiz";
      return handlers.openFsrsReview(courseId || undefined);
    },

    // 37. reveal_fsrs_card
    reveal_fsrs_card: (action, liveState) => {
      const revealed = readBooleanParam(action.params, ["revealed"]) ?? true;
      const conceptId = readStringParam(action.params, ["concept_id"]);
      const resolvedId = revealed
        ? conceptId || liveState.due_fsrs_concept_ids[0] || "__first__"
        : null;
      liveState.quiz_sub_mode = "fsrs";
      liveState.active_omni_tab = "quiz";
      liveState.revealed_fsrs_concept_id = resolvedId;
      handlers.revealFsrsCard(resolvedId, true);
    },

    // 38. generate_simulation [DYN]
    generate_simulation: (action, liveState, ctx) => {
      const focus = readStringParam(action.params, ["focus"]);
      liveState.active_omni_tab = "simulation";
      return handlers.generateSimulation(
        focus || undefined,
        isEpochCurrentFor(ctx)
      );
    },

    // 39. spawn_board_simulation
    spawn_board_simulation: (action, liveState, ctx) => {
      const focus = readStringParam(action.params, ["focus"]);
      const insertAfter = readStringParam(action.params, [
        "insert_after",
        "after_item_id",
      ]);
      liveState.active_omni_tab = "scratchpad";
      return handlers.spawnBoardSimulation(
        focus || undefined,
        insertAfter || undefined,
        isEpochCurrentFor(ctx)
      );
    },

    // 40. set_simulation_params
    set_simulation_params: (action, liveState) => {
      const rawVals = isPlainRecord(action.params.values)
        ? action.params.values
        : isPlainRecord(action.params.params)
          ? action.params.params
          : {};
      const simId =
        readStringParam(action.params, ["simulation_id", "widget_id"]) ||
        liveState.simulation?.simulation_id ||
        "";
      const prevVals =
        (simId && liveState.widget_state[simId]) ||
        liveState.simulation_params ||
        {};
      const merged = { ...prevVals, ...rawVals };
      liveState.simulation_params = deepCloneValue(merged);
      if (simId) {
        liveState.widget_state = {
          ...liveState.widget_state,
          [simId]: deepCloneValue(merged),
        };
      }
      handlers.setSimulationParams(merged, simId || undefined);
    },

    // 41. generate_briefing
    generate_briefing: (_action, liveState, ctx) => {
      liveState.quiz_sub_mode = "quiz";
      liveState.active_omni_tab = "quiz";
      return handlers.generateBriefing(isEpochCurrentFor(ctx));
    },

    // 42. stepper_control
    stepper_control: (action, liveState) => {
      const command = readStringParam(
        action.params,
        ["command", "action"],
        "toggle_play"
      );
      const rawSpeed = readFiniteNumberParam(action.params, ["speed"]);
      const speed: 1 | 1.5 | undefined =
        rawSpeed === 1.5 ? 1.5 : rawSpeed === 1 ? 1 : undefined;
      const autoPlay = readBooleanParam(action.params, ["auto_play"]);
      if (speed !== undefined) liveState.stepper_speed = speed;
      if (autoPlay !== undefined) liveState.stepper_auto_play = autoPlay;
      else if (command === "toggle_autoplay") {
        liveState.stepper_auto_play = !liveState.stepper_auto_play;
      }
      if (command === "pause") liveState.stepper_frozen = true;
      if (command === "play") liveState.stepper_frozen = false;
      handlers.stepperControl({ command, speed, autoPlay });
    },

    // 43. open_llm_settings
    open_llm_settings: (action, liveState) => {
      const open = readBooleanParam(action.params, ["open"]) ?? true;
      liveState.is_llm_modal_open = open;
      handlers.setLLMModalOpen(open);
    },

    // 44. open_upload_modal
    open_upload_modal: (action, liveState) => {
      const rawMode = readStringParam(action.params, ["mode"]);
      const mode: "create_course" | "add_to_course" =
        rawMode === "add_to_course" ? "add_to_course" : "create_course";
      const courseId = readStringParam(
        action.params,
        ["course_id"],
        liveState.course_id
      );
      liveState.is_upload_modal_open = true;
      liveState.upload_modal_mode = mode;
      liveState.upload_modal_course_id = courseId;
      handlers.openUploadModal(mode, courseId || undefined);
    },

    // 45. switch_user_profile
    switch_user_profile: (action, liveState) => {
      const userId = readStringParam(action.params, [
        "user_id",
        "target_user_id",
      ]);
      if (!userId) return;
      liveState.user_id = userId;
      handlers.switchUserProfile(userId);
    },

    // 46. create_user_profile
    create_user_profile: (action, _liveState, ctx) => {
      const displayName = readStringParam(action.params, [
        "display_name",
        "name",
      ]);
      if (!displayName) return;
      const goal = readRawStringParam(action.params, ["goal"]);
      return handlers.createUserProfile(
        displayName,
        goal,
        isEpochCurrentFor(ctx)
      );
    },

    // 47. enter_time_travel
    enter_time_travel: (action, liveState) => {
      const messageId = readStringParam(action.params, ["message_id"]);
      const snap = buildBoardSnapshotForTimeTravel(liveState, action.params);
      liveState.time_travel_snapshot = snap;
      handlers.enterTimeTravel(
        messageId || undefined,
        isPlainRecord(action.params.snapshot) ? snap : undefined
      );
    },

    // 48. exit_time_travel
    exit_time_travel: (_action, liveState) => {
      liveState.time_travel_snapshot = null;
      handlers.exitTimeTravel();
    },

    // =========================================================================
    // Tier 2: Confirm Required (13 ops)
    // =========================================================================

    // 49. delete_course
    delete_course: (action, liveState, ctx) => {
      const courseId = readStringParam(
        action.params,
        ["course_id"],
        liveState.course_id
      );
      if (!courseId) return;
      if (liveState.course_id === courseId) {
        liveState.course_id = "";
        liveState.document_name = "";
        liveState.section_name = "";
      }
      return handlers.deleteCourse(courseId, {
        backendAlreadyExecuted: Boolean(ctx.backendAlreadyExecuted),
      });
    },

    // 50. delete_document
    delete_document: (action, liveState, ctx) => {
      const fileName = readStringParam(
        action.params,
        ["file_name", "doc_id", "document_name"],
        liveState.document_name
      );
      if (!fileName) return;
      if (liveState.document_name === fileName) {
        liveState.document_name = "";
        liveState.section_name = "";
      }
      return handlers.deleteDocument(fileName, {
        backendAlreadyExecuted: Boolean(ctx.backendAlreadyExecuted),
      });
    },

    // 51. remove_course_doc
    remove_course_doc: (action, liveState, ctx) => {
      const docId = readStringParam(
        action.params,
        ["doc_id", "file_name", "document_name"],
        liveState.document_name
      );
      const courseId = readStringParam(
        action.params,
        ["course_id"],
        liveState.course_id
      );
      if (!docId) return;
      return handlers.removeCourseDoc(docId, courseId || undefined, {
        backendAlreadyExecuted: Boolean(ctx.backendAlreadyExecuted),
      });
    },

    // 52. clear_chat_history
    clear_chat_history: (action, liveState, ctx) => {
      const scope = readStringParam(action.params, ["scope"]);
      const targetFile = readStringParam(
        action.params,
        ["target_file", "file_name", "document_name"],
        liveState.document_name
      );
      const targetSection = readStringParam(
        action.params,
        ["target_section", "section_name", "section"],
        liveState.section_name
      );
      const courseId = readStringParam(
        action.params,
        ["course_id"],
        liveState.course_id
      );
      return handlers.clearChatHistory(
        {
          scope: scope || undefined,
          targetFile: targetFile || undefined,
          targetSection: targetSection || undefined,
          courseId: courseId || undefined,
        },
        { backendAlreadyExecuted: Boolean(ctx.backendAlreadyExecuted) }
      );
    },

    // 53. clear_active_session
    clear_active_session: (action, liveState, ctx) => {
      const fileName = readStringParam(
        action.params,
        ["file_name", "target_file", "document_name"],
        liveState.document_name
      );
      const sectionName = readStringParam(
        action.params,
        ["section_name", "target_section", "section"],
        liveState.section_name
      );
      liveState.active_session = null;
      return handlers.clearActiveSession(
        {
          fileName: fileName || undefined,
          sectionName: sectionName || undefined,
        },
        { backendAlreadyExecuted: Boolean(ctx.backendAlreadyExecuted) }
      );
    },

    // 54. delete_user_profile
    delete_user_profile: (action, liveState, ctx) => {
      const userId = readStringParam(
        action.params,
        ["target_user_id", "user_id"],
        liveState.user_id
      );
      if (!userId) return;
      return handlers.deleteUserProfile(userId, {
        backendAlreadyExecuted: Boolean(ctx.backendAlreadyExecuted),
      });
    },

    // 55. reset_user_profile
    reset_user_profile: (action, liveState, ctx) => {
      const userId = readStringParam(
        action.params,
        ["target_user_id", "user_id"],
        liveState.user_id
      );
      liveState.active_session = null;
      return handlers.resetUserProfile(userId || undefined, {
        backendAlreadyExecuted: Boolean(ctx.backendAlreadyExecuted),
      });
    },

    // 56. delete_student_sheet
    delete_student_sheet: (action, liveState) => {
      const sheetId = readStringParam(
        action.params,
        ["sheet_id"],
        liveState.active_sheet_id
      );
      if (!sheetId) return;
      handlers.deleteStudentSheet(sheetId);
      const cloned = deepCloneValue(liveState.board_state);
      if (cloned.sheets.length > 1) {
        const idx = cloned.sheets.findIndex((s) => s.sheet_id === sheetId);
        if (idx >= 0) {
          cloned.sheets = cloned.sheets.filter((s) => s.sheet_id !== sheetId);
          if (cloned.active_sheet_id === sheetId) {
            cloned.active_sheet_id =
              cloned.sheets[Math.max(0, idx - 1)]?.sheet_id ||
              cloned.sheets[0].sheet_id;
          }
          liveState.board_state = cloned;
          liveState.active_sheet_id = cloned.active_sheet_id;
        }
      }
    },

    // 57. delete_student_scratch_item
    delete_student_scratch_item: (action, liveState) => {
      const itemId = readStringParam(action.params, ["item_id", "target_id"]);
      if (!itemId) return;
      let sheetId = readStringParam(action.params, ["sheet_id"]);
      if (!sheetId) {
        const foundSheet = liveState.board_state.sheets.find((sh) =>
          sh.items.some((it) => it.id === itemId)
        );
        sheetId =
          foundSheet?.sheet_id ||
          liveState.active_sheet_id ||
          liveState.board_state.active_sheet_id;
      }
      handlers.deleteStudentScratchItem(itemId, sheetId);
      const cloned = deepCloneValue(liveState.board_state);
      for (const sh of cloned.sheets) {
        if (!sheetId || sh.sheet_id === sheetId) {
          sh.items = sh.items.filter((it) => it.id !== itemId);
        }
      }
      if (liveState.active_board_item_id === itemId) {
        liveState.active_board_item_id = "";
      }
      liveState.board_state = cloned;
    },

    // 58. clear_board_ink
    clear_board_ink: (action, liveState) => {
      const sheetId = readStringParam(
        action.params,
        ["sheet_id"],
        liveState.active_sheet_id
      );
      handlers.clearBoardInk(sheetId || undefined);
    },

    // 59. overwrite_board_item
    overwrite_board_item: (action, liveState) => {
      const itemId = readStringParam(action.params, [
        "item_id",
        "target_id",
        "id",
      ]);
      if (!itemId) return;
      const sheetId = readStringParam(action.params, ["sheet_id"]);
      const patch: Record<string, unknown> = {};
      for (const field of [
        "latex",
        "text",
        "markdown",
        "title",
        "note",
        "op",
        "narration",
      ]) {
        if (action.params[field] !== undefined) {
          patch[field] = action.params[field];
        }
      }
      handlers.overwriteBoardItem({
        itemId,
        sheetId: sheetId || undefined,
        patch,
      });
      const cloned = deepCloneValue(liveState.board_state);
      for (const sh of cloned.sheets) {
        const idx = sh.items.findIndex((it) => it.id === itemId);
        if (idx >= 0) {
          sh.items[idx] = { ...sh.items[idx], ...patch };
          liveState.active_board_item_id = itemId;
          break;
        }
      }
      liveState.board_state = cloned;
    },

    // 60. restart_lesson
    restart_lesson: (_action, liveState, ctx) => {
      liveState.active_session = null;
      liveState.is_lesson_streaming = true;
      liveState.active_omni_tab = "scratchpad";
      return handlers.restartLesson({
        backendAlreadyExecuted: Boolean(ctx.backendAlreadyExecuted),
      });
    },

    // 61. delete_llm_key
    delete_llm_key: (action, _liveState, ctx) => {
      const provider = readStringParam(action.params, ["provider"]);
      const keyId = readStringParam(action.params, ["key_id", "id"]);
      if (!provider || !keyId) return;
      return handlers.deleteLLMKey(provider, keyId, {
        backendAlreadyExecuted: Boolean(ctx.backendAlreadyExecuted),
      });
    },

    // 62. focus_project_milestone
    focus_project_milestone: (action, liveState) => {
      const milestoneId = readStringParam(action.params, ["milestone_id", "id"]);
      if (!milestoneId) {
        throw new Error("focus_project_milestone requires milestone_id");
      }
      const switchTab = readBooleanParam(action.params, ["switch_tab"]) ?? true;
      liveState.active_project_milestone_id = milestoneId;
      if (switchTab) {
        if (liveState.time_travel_snapshot) {
          handlers.exitTimeTravel();
          liveState.time_travel_snapshot = null;
        }
        handlers.setActiveOmniTab("project");
        liveState.active_omni_tab = "project";
      }
      return handlers.focusProjectMilestone?.({ milestoneId, switchTab });
    },

    // 63. pin_project_building_block
    pin_project_building_block: (action, liveState) => {
      const rawKind = readStringParam(
        action.params,
        ["kind"],
        "excerpt"
      ).toLowerCase();
      if (!VALID_BLOCK_KIND_SET.has(rawKind)) {
        throw new Error(`Unsupported project building block kind: ${rawKind}`);
      }
      const kind = rawKind as ProjectBuildingBlockKind;
      const milestoneId =
        readStringParam(action.params, ["milestone_id"]) || undefined;
      const title = readStringParam(action.params, ["title"]);
      const content = readStringParam(action.params, ["content", "text"]);
      const latex = readStringParam(action.params, ["latex"]);
      const diagramSpec = readStringParam(action.params, ["diagram_spec"]);
      const sectionRef = readStringParam(action.params, ["section_ref"]);
      const sourceFile = readStringParam(action.params, ["source_file"]);
      const pageNumber = readFiniteNumberParam(action.params, ["page_number"]);
      if (!title && !content && !latex && !diagramSpec) {
        throw new Error(
          "pin_project_building_block requires non-empty title or content"
        );
      }
      const existingBlocks = liveState.project_building_blocks ?? [];
      const normalizedPage =
        pageNumber !== undefined ? Math.max(0, Math.trunc(pageNumber)) : null;
      const block: ProjectBuildingBlock = {
        block_id: `blk_${Date.now()}_${existingBlocks.length + 1}`,
        milestone_id: milestoneId ?? null,
        kind,
        title:
          title ||
          truncateTelemetryText(content, 60) ||
          truncateTelemetryText(latex, 60) ||
          truncateTelemetryText(diagramSpec, 60),
        content,
        latex,
        diagram_spec: diagramSpec,
        source_surface: "tutor",
        section_ref: sectionRef,
        page_number: normalizedPage,
        source_file: sourceFile,
        created_at_ms: Date.now(),
      };
      liveState.project_building_blocks = [...existingBlocks, block];
      const res = handlers.pinProjectBuildingBlock?.({
        milestoneId,
        kind,
        title: block.title,
        content,
        ...(latex ? { latex } : {}),
        ...(diagramSpec ? { diagramSpec } : {}),
        ...(sectionRef ? { sectionRef } : {}),
        ...(normalizedPage !== null ? { pageNumber: normalizedPage } : {}),
        ...(sourceFile ? { sourceFile } : {}),
      });
      if (res && typeof (res as Promise<unknown>).then === "function") {
        return (res as Promise<unknown>).then(() => undefined);
      }
      return undefined;
    },

    // 64. highlight_project_criterion
    highlight_project_criterion: (action, liveState) => {
      const milestoneId = readStringParam(action.params, ["milestone_id"]);
      const criterionIndex = readFiniteNumberParam(action.params, [
        "criterion_index",
      ]);
      const criterionText =
        readStringParam(action.params, ["criterion_text"]) || undefined;
      const socraticQuestion = readStringParam(action.params, [
        "socratic_question",
        "question",
      ]);
      if (!milestoneId || !socraticQuestion) {
        throw new Error(
          "highlight_project_criterion requires milestone_id and socratic_question"
        );
      }
      const switchTab = readBooleanParam(action.params, ["switch_tab"]) ?? true;
      const normalizedIndex =
        criterionIndex !== undefined
          ? Math.max(0, Math.trunc(criterionIndex))
          : undefined;
      liveState.active_project_milestone_id = milestoneId;
      liveState.highlighted_project_criterion = {
        milestone_id: milestoneId,
        criterion_index: normalizedIndex ?? null,
        ...(criterionText ? { criterion_text: criterionText } : {}),
        socratic_question: socraticQuestion,
      };
      if (switchTab) {
        if (liveState.time_travel_snapshot) {
          handlers.exitTimeTravel();
          liveState.time_travel_snapshot = null;
        }
        handlers.setActiveOmniTab("project");
        liveState.active_omni_tab = "project";
      }
      return handlers.highlightProjectCriterion?.({
        milestoneId,
        ...(normalizedIndex !== undefined
          ? { criterionIndex: normalizedIndex }
          : {}),
        ...(criterionText ? { criterionText } : {}),
        socraticQuestion,
      });
    },

    // 54. switch_hub_view
    switch_hub_view: (action) => {
      const rawView = readStringParam(action.params, ["view", "mode"]);
      const view: "courses" | "projects" =
        rawView === "projects" || rawView === "project" || rawView === "portfolio"
          ? "projects"
          : "courses";
      handlers.setHubViewMode?.(view);
    },
  };
}

export async function dispatchUIAction(
  action: UIActionPayload,
  handlers: UIActionHandlers,
  liveState: UIActionLiveState,
  ctx: UIActionExecutionContext = {}
): Promise<void> {
  const registry = createUIActionCommandRegistry(handlers);
  if (
    !action ||
    typeof action.op !== "string" ||
    !ALL_UI_ACTION_OPS.has(action.op as UIActionOp) ||
    !Object.prototype.hasOwnProperty.call(registry, action.op)
  ) {
    throw new Error(
      `Unsupported UIAction op: ${String((action as { op?: unknown } | null)?.op)}`
    );
  }
  const command = registry[action.op];
  const rollbackState = deepCloneValue(liveState);
  try {
    await command(action, liveState, ctx);
  } catch (err: unknown) {
    Object.assign(liveState, rollbackState);
    throw err;
  }
}

export function restoreUIUndoSnapshot(
  snapshot: UIUndoSnapshot,
  handlers: UIActionHandlers,
  liveState: UIActionLiveState,
  epochGuard?: AsyncEpochGuard
): Promise<void> | void {
  if (epochGuard) {
    epochGuard.bump();
  }

  const pendingPromises: Promise<void>[] = [];
  const trackPromise = (res: Promise<void> | void) => {
    if (res && typeof (res as Promise<void>).then === "function") {
      pendingPromises.push(res as Promise<void>);
    }
  };

  const patch = isPlainRecord(snapshot.restore_patch)
    ? snapshot.restore_patch
    : {};

  // Interrupt active stream if we are undoing start_lesson / resume_lesson
  if (
    (snapshot.op === "start_lesson" || snapshot.op === "resume_lesson") &&
    liveState.is_lesson_streaming
  ) {
    handlers.interruptLesson();
    liveState.is_lesson_streaming = false;
  }

  // 1. User / Course / Document / Section / Subsection hierarchy (restore coarse-to-fine only if changed)
  if (snapshot.user_id && snapshot.user_id !== liveState.user_id) {
    liveState.user_id = snapshot.user_id;
    handlers.switchUserProfile(snapshot.user_id);
  }

  if (
    snapshot.course_id !== undefined &&
    snapshot.course_id !== liveState.course_id
  ) {
    liveState.course_id = snapshot.course_id;
    liveState.document_name = snapshot.document_name ?? "";
    liveState.section_name = snapshot.section_name ?? "";
    if (snapshot.depth_mode) {
      liveState.depth_mode = snapshot.depth_mode;
    }
    if (snapshot.discipline_category !== undefined) {
      liveState.discipline_category = snapshot.discipline_category;
    }
    if (typeof snapshot.project_enabled === "boolean") {
      liveState.project_enabled = snapshot.project_enabled;
    }
    if (typeof snapshot.project_frozen === "boolean") {
      liveState.project_frozen = snapshot.project_frozen;
    }
    if (snapshot.project_selection_mode !== undefined) {
      liveState.project_selection_mode = snapshot.project_selection_mode;
    }
    if (snapshot.project_suggestion_id !== undefined) {
      liveState.project_suggestion_id = snapshot.project_suggestion_id;
    }
    if (snapshot.project_title !== undefined) {
      liveState.project_title = snapshot.project_title;
    }
    trackPromise(
      handlers.selectCourse(
        snapshot.course_id,
        snapshot.document_name || undefined
      )
    );
  } else if (
    snapshot.document_name !== undefined &&
    snapshot.document_name !== liveState.document_name
  ) {
    liveState.document_name = snapshot.document_name;
    liveState.section_name = snapshot.section_name ?? "";
    if (
      snapshot.course_id &&
      snapshot.document_name === `course::${snapshot.course_id}`
    ) {
      trackPromise(handlers.selectUnifiedSyllabus(snapshot.course_id));
    } else {
      handlers.selectDocument(snapshot.document_name);
    }
  } else if (
    snapshot.section_name !== undefined &&
    snapshot.section_name !== liveState.section_name
  ) {
    liveState.section_name = snapshot.section_name;
    handlers.selectSection(snapshot.section_name);
  } else if (
    snapshot.subsection_idx !== undefined &&
    snapshot.subsection_idx !== liveState.subsection_idx
  ) {
    liveState.subsection_idx = snapshot.subsection_idx;
    handlers.selectSubsection(
      snapshot.section_name || liveState.section_name,
      snapshot.subsection_idx
    );
  }

  // 2. Global Preferences & Modes
  if (
    snapshot.studio_theme &&
    snapshot.studio_theme !== liveState.studio_theme
  ) {
    liveState.studio_theme = snapshot.studio_theme;
    handlers.setStudioTheme(snapshot.studio_theme);
  }
  if (snapshot.language && snapshot.language !== liveState.language) {
    liveState.language = snapshot.language;
    handlers.setLanguage(snapshot.language);
  }
  const targetCourseId =
    readStringParam(patch, ["target_course_id"]) ||
    snapshot.course_id ||
    liveState.course_id ||
    undefined;
  const isCrossCourseStage2Restore = Boolean(
    targetCourseId && targetCourseId !== liveState.course_id
  );
  if (isCrossCourseStage2Restore && targetCourseId) {
    const rawTargetPatch = isPlainRecord(patch.target_course_state)
      ? patch.target_course_state
      : null;
    const hasTrackedCourseState = Boolean(
      liveState.course_states?.[targetCourseId]
    );
    let nextTargetState = readCourseStage2State(liveState, targetCourseId);

    if (rawTargetPatch) {
      const prevDepth =
        rawTargetPatch.depth_mode === "express" ||
        rawTargetPatch.depth_mode === "deep"
          ? rawTargetPatch.depth_mode
          : undefined;
      if (prevDepth && prevDepth !== nextTargetState.depth_mode) {
        nextTargetState = { ...nextTargetState, depth_mode: prevDepth };
        writeCourseStage2State(liveState, targetCourseId, nextTargetState);
        trackPromise(handlers.setDepthMode(prevDepth, targetCourseId));
      }

      if (rawTargetPatch.discipline_category !== undefined) {
        const prevDisc =
          rawTargetPatch.discipline_category === null
            ? null
            : typeof rawTargetPatch.discipline_category === "string" &&
                VALID_DISCIPLINE_SET.has(rawTargetPatch.discipline_category)
              ? (rawTargetPatch.discipline_category as DisciplineCategory)
              : undefined;
        if (
          prevDisc !== undefined &&
          prevDisc !== nextTargetState.discipline_category
        ) {
          nextTargetState = { ...nextTargetState, discipline_category: prevDisc };
          writeCourseStage2State(liveState, targetCourseId, nextTargetState);
          trackPromise(
            handlers.setCourseDiscipline?.(prevDisc, targetCourseId)
          );
        }
      }

      const prevEnabled = Boolean(rawTargetPatch.project_enabled);
      const prevFrozen = Boolean(rawTargetPatch.project_frozen);
      const prevSelMode: ProjectSelectionMode =
        rawTargetPatch.project_selection_mode === "suggested" ||
        rawTargetPatch.project_selection_mode === "custom" ||
        rawTargetPatch.project_selection_mode === "none"
          ? rawTargetPatch.project_selection_mode
          : "none";
      const prevSuggId =
        typeof rawTargetPatch.project_suggestion_id === "string"
          ? rawTargetPatch.project_suggestion_id
          : "";
      const prevTitle =
        typeof rawTargetPatch.project_title === "string"
          ? rawTargetPatch.project_title
          : "";
      const targetProjectChanged =
        (typeof rawTargetPatch.project_enabled === "boolean" &&
          prevEnabled !== nextTargetState.project_enabled) ||
        (typeof rawTargetPatch.project_frozen === "boolean" &&
          prevFrozen !== nextTargetState.project_frozen) ||
        (rawTargetPatch.project_selection_mode !== undefined &&
          prevSelMode !== nextTargetState.project_selection_mode) ||
        (rawTargetPatch.project_suggestion_id !== undefined &&
          prevSuggId !== nextTargetState.project_suggestion_id) ||
        (rawTargetPatch.project_title !== undefined &&
          prevTitle !== nextTargetState.project_title);
      if (targetProjectChanged) {
        nextTargetState = {
          ...nextTargetState,
          project_enabled: prevEnabled,
          project_frozen: prevFrozen,
          project_selection_mode: prevSelMode,
          project_suggestion_id: prevSuggId,
          project_title: prevTitle,
        };
        writeCourseStage2State(liveState, targetCourseId, nextTargetState);
        trackPromise(
          handlers.setCourseProject?.({
            enabled: prevEnabled,
            selectionMode: prevSelMode,
            ...(prevSuggId && prevSelMode === "suggested"
              ? { suggestionId: prevSuggId }
              : {}),
            ...(prevTitle &&
            (prevSelMode === "custom" ||
              (prevSelMode === "suggested" && !prevSuggId))
              ? { customTitle: prevTitle }
              : {}),
            courseId: targetCourseId,
          })
        );
      }
    } else {
      if (
        snapshot.depth_mode &&
        (hasTrackedCourseState
          ? snapshot.depth_mode !== nextTargetState.depth_mode
          : snapshot.op === "set_depth_mode")
      ) {
        nextTargetState = { ...nextTargetState, depth_mode: snapshot.depth_mode };
        writeCourseStage2State(liveState, targetCourseId, nextTargetState);
        trackPromise(handlers.setDepthMode(snapshot.depth_mode, targetCourseId));
      }
      if (
        snapshot.discipline_category !== undefined &&
        (hasTrackedCourseState
          ? snapshot.discipline_category !== nextTargetState.discipline_category
          : snapshot.op === "set_course_discipline")
      ) {
        nextTargetState = {
          ...nextTargetState,
          discipline_category: snapshot.discipline_category,
        };
        writeCourseStage2State(liveState, targetCourseId, nextTargetState);
        trackPromise(
          handlers.setCourseDiscipline?.(
            snapshot.discipline_category,
            targetCourseId
          )
        );
      }
      const fallbackProjChanged = hasTrackedCourseState
        ? (typeof snapshot.project_enabled === "boolean" &&
            snapshot.project_enabled !== nextTargetState.project_enabled) ||
          (typeof snapshot.project_frozen === "boolean" &&
            snapshot.project_frozen !== nextTargetState.project_frozen) ||
          (snapshot.project_selection_mode !== undefined &&
            snapshot.project_selection_mode !==
              nextTargetState.project_selection_mode) ||
          (snapshot.project_suggestion_id !== undefined &&
            snapshot.project_suggestion_id !==
              nextTargetState.project_suggestion_id) ||
          (snapshot.project_title !== undefined &&
            snapshot.project_title !== nextTargetState.project_title)
        : snapshot.op === "set_course_project";
      if (fallbackProjChanged) {
        const prevEnabled = Boolean(snapshot.project_enabled);
        const prevSelectionMode = snapshot.project_selection_mode ?? "none";
        const prevSuggestionId = snapshot.project_suggestion_id ?? "";
        const prevTitle = snapshot.project_title ?? "";
        nextTargetState = {
          ...nextTargetState,
          project_enabled: prevEnabled,
          project_frozen: Boolean(snapshot.project_frozen),
          project_selection_mode: prevSelectionMode,
          project_suggestion_id: prevSuggestionId,
          project_title: prevTitle,
        };
        writeCourseStage2State(liveState, targetCourseId, nextTargetState);
        trackPromise(
          handlers.setCourseProject?.({
            enabled: prevEnabled,
            selectionMode: prevSelectionMode,
            ...(prevSuggestionId && prevSelectionMode === "suggested"
              ? { suggestionId: prevSuggestionId }
              : {}),
            ...(prevTitle &&
            (prevSelectionMode === "custom" ||
              (prevSelectionMode === "suggested" && !prevSuggestionId))
              ? { customTitle: prevTitle }
              : {}),
            courseId: targetCourseId,
          })
        );
      }
    }
  } else {
    if (snapshot.depth_mode && snapshot.depth_mode !== liveState.depth_mode) {
      liveState.depth_mode = snapshot.depth_mode;
      if (targetCourseId) {
        writeCourseStage2State(liveState, targetCourseId, {
          ...readCourseStage2State(liveState, targetCourseId),
          depth_mode: snapshot.depth_mode,
        });
      }
      trackPromise(handlers.setDepthMode(snapshot.depth_mode, targetCourseId));
    }
    if (
      snapshot.discipline_category !== undefined &&
      snapshot.discipline_category !== (liveState.discipline_category ?? null)
    ) {
      liveState.discipline_category = snapshot.discipline_category;
      if (targetCourseId) {
        writeCourseStage2State(liveState, targetCourseId, {
          ...readCourseStage2State(liveState, targetCourseId),
          discipline_category: snapshot.discipline_category,
        });
      }
      trackPromise(
        handlers.setCourseDiscipline?.(
          snapshot.discipline_category,
          targetCourseId
        )
      );
    }
    const projectChanged =
      (typeof snapshot.project_enabled === "boolean" &&
        snapshot.project_enabled !== Boolean(liveState.project_enabled)) ||
      (typeof snapshot.project_frozen === "boolean" &&
        snapshot.project_frozen !== Boolean(liveState.project_frozen)) ||
      (snapshot.project_selection_mode !== undefined &&
        snapshot.project_selection_mode !==
          (liveState.project_selection_mode ?? "none")) ||
      (snapshot.project_suggestion_id !== undefined &&
        snapshot.project_suggestion_id !==
          (liveState.project_suggestion_id ?? "")) ||
      (snapshot.project_title !== undefined &&
        snapshot.project_title !== (liveState.project_title ?? ""));
    if (projectChanged) {
      const prevEnabled = Boolean(snapshot.project_enabled);
      const prevSelectionMode = snapshot.project_selection_mode ?? "none";
      const prevSuggestionId = snapshot.project_suggestion_id ?? "";
      const prevTitle = snapshot.project_title ?? "";
      liveState.project_enabled = prevEnabled;
      liveState.project_frozen = Boolean(snapshot.project_frozen);
      liveState.project_selection_mode = prevSelectionMode;
      liveState.project_suggestion_id = prevSuggestionId;
      liveState.project_title = prevTitle;
      if (targetCourseId) {
        writeCourseStage2State(liveState, targetCourseId, {
          ...readCourseStage2State(liveState, targetCourseId),
          project_enabled: prevEnabled,
          project_frozen: Boolean(snapshot.project_frozen),
          project_selection_mode: prevSelectionMode,
          project_suggestion_id: prevSuggestionId,
          project_title: prevTitle,
        });
      }
      trackPromise(
        handlers.setCourseProject?.({
          enabled: prevEnabled,
          selectionMode: prevSelectionMode,
          ...(prevSuggestionId && prevSelectionMode === "suggested"
            ? { suggestionId: prevSuggestionId }
            : {}),
          ...(prevTitle &&
          (prevSelectionMode === "custom" ||
            (prevSelectionMode === "suggested" && !prevSuggestionId))
            ? { customTitle: prevTitle }
            : {}),
          courseId: targetCourseId,
        })
      );
    }
  }
  if (snapshot.stage_lock && snapshot.stage_lock !== liveState.stage_lock) {
    liveState.stage_lock = snapshot.stage_lock;
    handlers.setStageLock(snapshot.stage_lock);
  }
  if (
    snapshot.course_view_mode &&
    snapshot.course_view_mode !== liveState.course_view_mode
  ) {
    liveState.course_view_mode = snapshot.course_view_mode;
    handlers.setCourseViewMode(snapshot.course_view_mode);
  }
  if (
    typeof snapshot.is_tutor_collapsed === "boolean" &&
    snapshot.is_tutor_collapsed !== liveState.is_tutor_collapsed
  ) {
    liveState.is_tutor_collapsed = snapshot.is_tutor_collapsed;
    handlers.setIsTutorCollapsed(snapshot.is_tutor_collapsed);
  }
  if (
    typeof snapshot.is_tts_enabled === "boolean" &&
    snapshot.is_tts_enabled !== liveState.is_tts_enabled
  ) {
    liveState.is_tts_enabled = snapshot.is_tts_enabled;
    handlers.setIsTtsEnabled(snapshot.is_tts_enabled);
    if (
      snapshot.op === "toggle_tts" ||
      typeof patch.stepper_auto_play === "boolean"
    ) {
      const restoredAutoPlay =
        typeof patch.stepper_auto_play === "boolean"
          ? patch.stepper_auto_play
          : Boolean(snapshot.is_tts_enabled);
      liveState.stepper_auto_play = restoredAutoPlay;
      if (
        snapshot.op === "toggle_tts" &&
        restoredAutoPlay !== snapshot.is_tts_enabled
      ) {
        handlers.stepperControl({
          command: "set_autoplay",
          autoPlay: restoredAutoPlay,
        });
      }
    }
  } else if (
    snapshot.op === "toggle_tts" &&
    typeof patch.stepper_auto_play === "boolean" &&
    patch.stepper_auto_play !== liveState.stepper_auto_play
  ) {
    liveState.stepper_auto_play = patch.stepper_auto_play;
    handlers.stepperControl({
      command: "set_autoplay",
      autoPlay: patch.stepper_auto_play,
    });
  }
  if (
    typeof snapshot.ambient_copilot_enabled === "boolean" &&
    snapshot.ambient_copilot_enabled !== liveState.ambient_copilot_enabled
  ) {
    liveState.ambient_copilot_enabled = snapshot.ambient_copilot_enabled;
    handlers.setAmbientCopilotEnabled(snapshot.ambient_copilot_enabled);
  }
  if (
    typeof snapshot.is_course_outline_open === "boolean" &&
    snapshot.is_course_outline_open !== liveState.is_course_outline_open
  ) {
    liveState.is_course_outline_open = snapshot.is_course_outline_open;
    handlers.setCourseOutlineOpen(snapshot.is_course_outline_open);
  }

  // 3. Modals & Hub Search
  if (
    typeof patch.is_llm_modal_open === "boolean" &&
    patch.is_llm_modal_open !== liveState.is_llm_modal_open
  ) {
    liveState.is_llm_modal_open = patch.is_llm_modal_open;
    handlers.setLLMModalOpen(patch.is_llm_modal_open);
  }
  if (
    typeof patch.is_upload_modal_open === "boolean" &&
    patch.is_upload_modal_open !== liveState.is_upload_modal_open
  ) {
    liveState.is_upload_modal_open = patch.is_upload_modal_open;
    if (patch.is_upload_modal_open) {
      const m =
        patch.upload_modal_mode === "add_to_course"
          ? "add_to_course"
          : "create_course";
      const cid =
        typeof patch.upload_modal_course_id === "string"
          ? patch.upload_modal_course_id
          : "";
      liveState.upload_modal_mode = m;
      liveState.upload_modal_course_id = cid;
      handlers.openUploadModal(m, cid || undefined);
    } else {
      handlers.closeUploadModal();
    }
  }
  if (
    typeof patch.course_search_query === "string" &&
    patch.course_search_query !== liveState.course_search_query
  ) {
    liveState.course_search_query = patch.course_search_query;
    handlers.restoreCourseSearchQuery?.(patch.course_search_query);
  }

  // 4. Reader restoration
  if (snapshot.reader) {
    const snapBox = Array.isArray(patch.reader_highlight_box)
      ? (patch.reader_highlight_box as number[])
      : null;
    const snapFilter =
      typeof patch.reader_source_filter === "string"
        ? patch.reader_source_filter
        : "all";
    const readerChanged =
      snapshot.reader.is_open !== liveState.reader.is_open ||
      snapshot.reader.mode !== liveState.reader.mode ||
      snapshot.reader.page_number !== liveState.reader.page_number ||
      snapshot.reader.section !== liveState.reader.section ||
      snapshot.reader.source_file !== liveState.reader.source_file ||
      (snapshot.reader.highlighted_text || "") !==
        (liveState.reader.highlighted_text || "") ||
      (snapshot.reader.zoom_pct ?? 100) !== (liveState.reader.zoom_pct ?? 100) ||
      JSON.stringify(snapBox) !==
        JSON.stringify(liveState.reader.highlight_box ?? null) ||
      snapFilter !== (liveState.reader.source_filter ?? "all");

    if (readerChanged) {
      if (!snapshot.reader.is_open) {
        handlers.closeReader();
        liveState.reader = {
          ...liveState.reader,
          is_open: false,
          mode: snapshot.reader.mode,
          page_number: snapshot.reader.page_number,
          section: snapshot.reader.section,
          source_file: snapshot.reader.source_file,
          highlighted_text: snapshot.reader.highlighted_text || "",
          zoom_pct: snapshot.reader.zoom_pct ?? 100,
          highlight_box: snapBox,
          source_filter: snapFilter,
        };
      } else {
        const target: ReaderNavigateCommand = {
          mode: snapshot.reader.mode,
          pageNumber: snapshot.reader.page_number,
          section: snapshot.reader.section,
          sourceFile: snapshot.reader.source_file,
          highlightText: snapshot.reader.highlighted_text || "",
          zoomPct: snapshot.reader.zoom_pct ?? 100,
          highlightBox: snapBox,
          sourceFilter: snapFilter,
        };
        handlers.openReader(target);
        liveState.reader = {
          ...snapshot.reader,
          highlight_box: snapBox,
          source_filter: snapFilter,
        };
      }
    }
  }

  // 5. Graph restoration
  if (
    snapshot.graph_scope &&
    snapshot.graph_scope !== liveState.graph_scope
  ) {
    liveState.graph_scope = snapshot.graph_scope;
    handlers.setGraphScope(snapshot.graph_scope, false);
  }
  if (
    snapshot.selected_graph_node_id !== undefined &&
    snapshot.selected_graph_node_id !== liveState.selected_graph_node_id
  ) {
    liveState.selected_graph_node_id = snapshot.selected_graph_node_id;
    handlers.selectGraphNode(snapshot.selected_graph_node_id, false);
  }
  if (
    snapshot.op === "mark_concepts_learned" &&
    patch.graph_data !== undefined &&
    Array.isArray(patch.sections)
  ) {
    const prevGraph = deepCloneValue(patch.graph_data as KnowledgeGraphData | null);
    const prevSections = deepCloneValue(patch.sections as SectionDetail[]);
    liveState.graph_data = prevGraph;
    liveState.sections = prevSections;
    handlers.restoreGraphAndSections?.({
      graphData: prevGraph,
      sections: prevSections,
    });
  }

  // 6. Board & Time-Travel restoration
  const isBoardStructuralOp = [
    "create_student_sheet",
    "add_student_scratch_item",
    "submit_board_blank",
    "spawn_board_simulation",
    "start_lesson",
    "pop_stack_frame",
    "stepper_control",
    "select_course",
    "select_document",
    "select_unified_syllabus",
    "select_section",
  ].includes(snapshot.op);

  if (
    isBoardStructuralOp &&
    isPlainRecord(patch.board_state) &&
    Array.isArray((patch.board_state as unknown as BoardStateData).sheets)
  ) {
    const restoredBoard = deepCloneValue(
      patch.board_state as unknown as BoardStateData
    );
    liveState.board_state = restoredBoard;
    liveState.active_sheet_id =
      snapshot.active_sheet_id || restoredBoard.active_sheet_id || "";
    liveState.active_board_item_id = snapshot.active_board_item_id || "";
    if (handlers.restoreBoardState) {
      handlers.restoreBoardState(
        restoredBoard,
        snapshot.active_board_item_id || ""
      );
    } else if (liveState.active_sheet_id) {
      handlers.switchBoardSheet(liveState.active_sheet_id);
    }
  } else {
    if (
      snapshot.active_sheet_id &&
      snapshot.active_sheet_id !== liveState.active_sheet_id
    ) {
      liveState.active_sheet_id = snapshot.active_sheet_id;
      liveState.board_state = {
        ...liveState.board_state,
        active_sheet_id: snapshot.active_sheet_id,
      };
      handlers.switchBoardSheet(snapshot.active_sheet_id);
    }
    if (
      snapshot.active_board_item_id !== undefined &&
      snapshot.active_board_item_id !== liveState.active_board_item_id
    ) {
      liveState.active_board_item_id = snapshot.active_board_item_id;
      if (snapshot.active_board_item_id) {
        handlers.focusBoardItem(
          snapshot.active_board_item_id,
          snapshot.active_sheet_id
        );
      }
    }
  }

  if (
    typeof patch.drawing_mode === "boolean" &&
    patch.drawing_mode !== liveState.drawing_mode
  ) {
    liveState.drawing_mode = patch.drawing_mode;
    handlers.setDrawingMode(patch.drawing_mode);
  }

  if (patch.time_travel_snapshot !== undefined) {
    const prevTt = deepCloneValue(
      patch.time_travel_snapshot as BoardSnapshotData | null
    );
    const curTtJson = JSON.stringify(liveState.time_travel_snapshot);
    const prevTtJson = JSON.stringify(prevTt);
    if (curTtJson !== prevTtJson) {
      liveState.time_travel_snapshot = prevTt;
      if (prevTt) {
        handlers.enterTimeTravel(undefined, prevTt);
      } else {
        handlers.exitTimeTravel();
      }
    }
  }

  // 7. Quiz, FSRS & Briefing restoration
  if (
    [
      "generate_quiz",
      "focus_quiz_question",
      "switch_user_profile",
      "create_user_profile",
    ].includes(snapshot.op) &&
    Array.isArray(patch.quiz_questions)
  ) {
    const prevQuestions = deepCloneValue(
      patch.quiz_questions as QuizQuestionItem[]
    );
    const prevAnswers = isPlainRecord(patch.quiz_answers)
      ? (deepCloneValue(patch.quiz_answers) as Record<string, number>)
      : {};
    const prevGrading =
      (patch.grading_result as GradingResultData | null) ?? null;
    const prevIdx = snapshot.current_question_idx ?? 0;

    liveState.quiz_questions = prevQuestions;
    liveState.quiz_answers = prevAnswers;
    liveState.quiz_answered_count = Object.keys(prevAnswers).length;
    liveState.grading_result = deepCloneValue(prevGrading);
    liveState.current_question_idx = prevIdx;

    if (handlers.restoreQuizState) {
      handlers.restoreQuizState({
        questions: prevQuestions,
        answers: prevAnswers,
        gradingResult: prevGrading,
        currentIdx: prevIdx,
      });
    } else {
      handlers.focusQuizQuestion(prevIdx, false);
    }
  } else if (
    snapshot.current_question_idx !== undefined &&
    snapshot.current_question_idx !== liveState.current_question_idx
  ) {
    liveState.current_question_idx = snapshot.current_question_idx;
    handlers.focusQuizQuestion(snapshot.current_question_idx, false);
  }

  if (
    patch.revealed_fsrs_concept_id !== undefined &&
    patch.revealed_fsrs_concept_id !== liveState.revealed_fsrs_concept_id
  ) {
    const prevConcept =
      typeof patch.revealed_fsrs_concept_id === "string"
        ? patch.revealed_fsrs_concept_id
        : null;
    liveState.revealed_fsrs_concept_id = prevConcept;
    handlers.revealFsrsCard(prevConcept, false);
  }

  if (snapshot.op === "generate_briefing" && patch.briefing !== undefined) {
    const prevBriefing = deepCloneValue(
      patch.briefing as SourceBriefingData | null
    );
    liveState.briefing = prevBriefing;
    handlers.restoreBriefingState?.(prevBriefing);
  }

  // 8. Simulation restoration
  if (
    [
      "generate_simulation",
      "spawn_board_simulation",
      "switch_user_profile",
      "create_user_profile",
    ].includes(snapshot.op) &&
    patch.simulation !== undefined
  ) {
    const prevSim = deepCloneValue(
      patch.simulation as InteractiveSimulationData | null
    );
    const prevWidgetState = isPlainRecord(patch.widget_state)
      ? deepCloneValue(
          patch.widget_state as Record<string, Record<string, unknown>>
        )
      : {};
    const prevSimParams = deepCloneValue(snapshot.simulation_params || {});
    liveState.simulation = prevSim;
    liveState.widget_state = prevWidgetState;
    liveState.simulation_params = prevSimParams;
    handlers.restoreSimulationState?.({
      simulation: prevSim,
      widgetState: prevWidgetState,
      simulationParams: prevSimParams,
    });
  } else if (snapshot.op === "set_simulation_params") {
    const prevSimParams = deepCloneValue(snapshot.simulation_params || {});
    const simId = liveState.simulation?.simulation_id || "";
    liveState.simulation_params = prevSimParams;
    if (simId) {
      liveState.widget_state = {
        ...liveState.widget_state,
        [simId]: deepCloneValue(prevSimParams),
      };
    }
    handlers.setSimulationParams(prevSimParams, simId || undefined, {
      replace: true,
    });
  }

  // 9. Lesson Session & Stepper restoration
  if (
    [
      "start_lesson",
      "resume_lesson",
      "pop_stack_frame",
      "switch_user_profile",
      "create_user_profile",
    ].includes(snapshot.op) &&
    patch.active_session !== undefined
  ) {
    const prevSession = deepCloneValue(
      patch.active_session as ActiveLessonSession | null
    );
    liveState.active_session = prevSession;
    handlers.restoreActiveSession?.(prevSession);
  }

  if (snapshot.op === "stepper_control") {
    const prevAuto =
      typeof patch.stepper_auto_play === "boolean"
        ? patch.stepper_auto_play
        : liveState.stepper_auto_play;
    const prevSpeed =
      patch.stepper_speed === 1.5 ? (1.5 as const) : (1 as const);
    if (prevAuto !== liveState.stepper_auto_play) {
      liveState.stepper_auto_play = prevAuto;
      handlers.stepperControl({ command: "set_autoplay", autoPlay: prevAuto });
    }
    if (prevSpeed !== liveState.stepper_speed) {
      liveState.stepper_speed = prevSpeed;
      handlers.stepperControl({ command: "set_speed", speed: prevSpeed });
    }
  }

  // 9b. Stage 3 Project Studio restoration
  if (
    snapshot.op === "focus_project_milestone" ||
    snapshot.op === "pin_project_building_block" ||
    snapshot.op === "highlight_project_criterion"
  ) {
    const prevMilestoneId =
      typeof patch.active_project_milestone_id === "string"
        ? patch.active_project_milestone_id
        : "";
    const prevHighlighted = isPlainRecord(patch.highlighted_project_criterion)
      ? (deepCloneValue(
          patch.highlighted_project_criterion
        ) as UIActionLiveState["highlighted_project_criterion"])
      : null;
    const prevBlocks = Array.isArray(patch.project_building_blocks)
      ? deepCloneValue(
          patch.project_building_blocks as ProjectBuildingBlock[]
        )
      : [];
    liveState.active_project_milestone_id = prevMilestoneId;
    liveState.highlighted_project_criterion = prevHighlighted;
    liveState.project_building_blocks = prevBlocks;
    handlers.restoreProjectBuildingBlocks?.(prevBlocks);
    handlers.restoreProjectStudioActionState?.({
      activeMilestoneId: prevMilestoneId,
      highlightedCriterion: prevHighlighted,
      buildingBlocks: prevBlocks,
    });
  }

  // 10. Restore Quiz SubMode & Active Omni Tab LAST so tab selection isn't overwritten by earlier steps
  if (
    snapshot.quiz_sub_mode &&
    snapshot.quiz_sub_mode !== liveState.quiz_sub_mode
  ) {
    liveState.quiz_sub_mode = snapshot.quiz_sub_mode;
    handlers.setQuizSubMode(snapshot.quiz_sub_mode);
  }
  if (
    snapshot.active_omni_tab &&
    snapshot.active_omni_tab !== liveState.active_omni_tab
  ) {
    liveState.active_omni_tab = snapshot.active_omni_tab;
    handlers.setActiveOmniTab(snapshot.active_omni_tab);
  }
  if (pendingPromises.length > 0) {
    return Promise.all(pendingPromises).then(() => undefined);
  }
}
