import type { AppLanguage } from "../i18n/core.ts";
import {
  BG_EXTRACTION_STATUSES,
  DISCIPLINE_CATEGORIES,
  INGEST_DEPTH_CHOICES,
  MILESTONE_TEMPLATE_KINDS,
  PROJECT_DIFFICULTIES,
  PROJECT_SELECTION_MODES,
  type BgExtractionStatus,
  type BuildingBlockSourceSurface,
  type CourseModeState,
  type CourseProjectState,
  type CourseWorkspaceItem,
  type DisciplineCategory,
  type DisciplineProfile,
  type IngestDepthChoice,
  type MilestoneTemplateKind,
  type ProjectBuildingBlockKind,
  type ProjectDifficulty,
  type ProjectSelectionMode,
  type ProjectStudioWorkspace,
} from "../types/index.ts";

export interface PinToProjectBlockInput {
  milestone_id?: string | null;
  kind: ProjectBuildingBlockKind;
  title: string;
  content: string;
  latex?: string;
  diagram_spec?: string;
  source_surface: BuildingBlockSourceSurface;
  section_ref?: string;
  page_number?: number | null;
  source_file?: string;
}

export type PedagogyTier = "stem" | "humanities_social" | "general";
export type BoardDisciplineStyle = "stem_symbolic" | "argument_case" | "balanced";

export interface DisciplineMetaEntry {
  category: DisciplineCategory;
  viLabel: string;
  enLabel: string;
  shortVi: string;
  shortEn: string;
  pedagogyTier: PedagogyTier;
  boardStyle: BoardDisciplineStyle;
}

export const DISCIPLINE_META: Record<DisciplineCategory, DisciplineMetaEntry> = {
  [DISCIPLINE_CATEGORIES.STEM_THEORETICAL]: {
    category: DISCIPLINE_CATEGORIES.STEM_THEORETICAL,
    viLabel: "Toán & Lý thuyết STEM",
    enLabel: "Theoretical STEM",
    shortVi: "Toán/STEM",
    shortEn: "STEM",
    pedagogyTier: "stem",
    boardStyle: "stem_symbolic",
  },
  [DISCIPLINE_CATEGORIES.COMPUTER_SCIENCE]: {
    category: DISCIPLINE_CATEGORIES.COMPUTER_SCIENCE,
    viLabel: "Khoa học Máy tính & Code",
    enLabel: "Computer Science",
    shortVi: "KHMT/Code",
    shortEn: "CS/Code",
    pedagogyTier: "stem",
    boardStyle: "stem_symbolic",
  },
  [DISCIPLINE_CATEGORIES.ENGINEERING_APPLIED]: {
    category: DISCIPLINE_CATEGORIES.ENGINEERING_APPLIED,
    viLabel: "Kỹ thuật & Ứng dụng",
    enLabel: "Applied Engineering",
    shortVi: "Kỹ thuật",
    shortEn: "Engineering",
    pedagogyTier: "stem",
    boardStyle: "stem_symbolic",
  },
  [DISCIPLINE_CATEGORIES.NATURAL_SCIENCES]: {
    category: DISCIPLINE_CATEGORIES.NATURAL_SCIENCES,
    viLabel: "Khoa học Tự nhiên",
    enLabel: "Natural Sciences",
    shortVi: "Tự nhiên",
    shortEn: "Nat. Sci.",
    pedagogyTier: "stem",
    boardStyle: "stem_symbolic",
  },
  [DISCIPLINE_CATEGORIES.MEDICINE_BIOLOGY]: {
    category: DISCIPLINE_CATEGORIES.MEDICINE_BIOLOGY,
    viLabel: "Y học & Sinh học",
    enLabel: "Medicine & Biology",
    shortVi: "Y/Sinh",
    shortEn: "Med/Bio",
    pedagogyTier: "stem",
    boardStyle: "stem_symbolic",
  },
  [DISCIPLINE_CATEGORIES.ECONOMICS_FINANCE]: {
    category: DISCIPLINE_CATEGORIES.ECONOMICS_FINANCE,
    viLabel: "Kinh tế & Tài chính",
    enLabel: "Economics & Finance",
    shortVi: "Kinh tế",
    shortEn: "Economics",
    pedagogyTier: "humanities_social",
    boardStyle: "argument_case",
  },
  [DISCIPLINE_CATEGORIES.SOCIAL_SCIENCES]: {
    category: DISCIPLINE_CATEGORIES.SOCIAL_SCIENCES,
    viLabel: "Khoa học Xã hội",
    enLabel: "Social Sciences",
    shortVi: "Xã hội",
    shortEn: "Social Sci.",
    pedagogyTier: "humanities_social",
    boardStyle: "argument_case",
  },
  [DISCIPLINE_CATEGORIES.HUMANITIES_LAW]: {
    category: DISCIPLINE_CATEGORIES.HUMANITIES_LAW,
    viLabel: "Nhân văn & Luật",
    enLabel: "Humanities & Law",
    shortVi: "Nhân văn/Luật",
    shortEn: "Humanities/Law",
    pedagogyTier: "humanities_social",
    boardStyle: "argument_case",
  },
  [DISCIPLINE_CATEGORIES.GENERAL]: {
    category: DISCIPLINE_CATEGORIES.GENERAL,
    viLabel: "Tổng hợp",
    enLabel: "General",
    shortVi: "Tổng hợp",
    shortEn: "General",
    pedagogyTier: "general",
    boardStyle: "balanced",
  },
};

export const ALL_DISCIPLINE_CATEGORY_LIST: DisciplineCategory[] = Object.values(
  DISCIPLINE_CATEGORIES
);

const VALID_DISCIPLINE_SET = new Set<string>(ALL_DISCIPLINE_CATEGORY_LIST);

export function isValidDisciplineCategory(value: unknown): value is DisciplineCategory {
  return typeof value === "string" && VALID_DISCIPLINE_SET.has(value);
}

export function getDisciplineLabel(
  category: DisciplineCategory | null | undefined,
  lang: AppLanguage = "vi"
): string {
  const cat = isValidDisciplineCategory(category)
    ? category
    : DISCIPLINE_CATEGORIES.GENERAL;
  const meta = DISCIPLINE_META[cat];
  return lang === "en" ? meta.enLabel : meta.viLabel;
}

export function getDisciplineShortLabel(
  category: DisciplineCategory | null | undefined,
  lang: AppLanguage = "vi"
): string {
  const cat = isValidDisciplineCategory(category)
    ? category
    : DISCIPLINE_CATEGORIES.GENERAL;
  const meta = DISCIPLINE_META[cat];
  return lang === "en" ? meta.shortEn : meta.shortVi;
}

export function resolveEffectiveDisciplineCategory(
  modeState: CourseModeState | null | undefined,
  fallback: DisciplineCategory = DISCIPLINE_CATEGORIES.GENERAL
): DisciplineCategory {
  if (isValidDisciplineCategory(modeState?.discipline_override)) {
    return modeState.discipline_override;
  }
  if (isValidDisciplineCategory(modeState?.discipline_profile?.category)) {
    return modeState.discipline_profile.category;
  }
  return fallback;
}

export function resolveBoardDisciplineStyle(
  category: DisciplineCategory | null | undefined
): BoardDisciplineStyle {
  if (!isValidDisciplineCategory(category)) {
    return "balanced";
  }
  return DISCIPLINE_META[category].boardStyle;
}

export function resolveEffectiveCourseDepth(
  course: CourseWorkspaceItem | null | undefined,
  fallback: IngestDepthChoice = INGEST_DEPTH_CHOICES.DEEP
): IngestDepthChoice {
  const mode = course?.mode_state?.depth_mode;
  if (mode === INGEST_DEPTH_CHOICES.EXPRESS || mode === INGEST_DEPTH_CHOICES.DEEP) {
    return mode;
  }
  return fallback;
}

export function isCourseDeepReady(modeState: CourseModeState | null | undefined): boolean {
  return Boolean(
    modeState?.deep_ready ||
      modeState?.bg_extraction_status === BG_EXTRACTION_STATUSES.COMPLETED
  );
}

export function getBgExtractionDisplayState(modeState: CourseModeState | null | undefined): {
  status: BgExtractionStatus;
  progress: number;
  deepReady: boolean;
} {
  const deepReady = isCourseDeepReady(modeState);
  const rawStatus = modeState?.bg_extraction_status;
  const status: BgExtractionStatus = deepReady
    ? BG_EXTRACTION_STATUSES.COMPLETED
    : rawStatus === BG_EXTRACTION_STATUSES.PENDING ||
        rawStatus === BG_EXTRACTION_STATUSES.PROCESSING ||
        rawStatus === BG_EXTRACTION_STATUSES.COMPLETED
      ? rawStatus
      : BG_EXTRACTION_STATUSES.IDLE;
  const rawProg = Number(modeState?.bg_extraction_progress ?? (deepReady ? 100 : 0));
  const progress = Number.isFinite(rawProg)
    ? Math.max(0, Math.min(100, Math.round(rawProg)))
    : deepReady
      ? 100
      : 0;
  return { status, progress, deepReady };
}

export interface Stage2MergeGuardFlags {
  preserveDepthMode?: boolean;
  preserveDiscipline?: boolean;
  preserveProject?: boolean;
}

export interface Stage2SeqSnapshot {
  modeSeq: number;
  disciplineSeq: number;
  projectSeq: number;
}

export function readStage2SeqSnapshot(
  seqMap: Record<string, number>,
  courseId: string
): Stage2SeqSnapshot {
  return {
    modeSeq: seqMap[`${courseId}::mode`] || 0,
    disciplineSeq: seqMap[`${courseId}::discipline`] || 0,
    projectSeq: seqMap[`${courseId}::project`] || 0,
  };
}

export function computeStage2MergeGuardFlags(
  seqMap: Record<string, number>,
  courseId: string,
  capturedSeqs?: Stage2SeqSnapshot
): Stage2MergeGuardFlags {
  if (!courseId) return {};
  return {
    preserveDepthMode:
      Boolean(seqMap[`${courseId}::mode_inflight`]) ||
      (capturedSeqs !== undefined &&
        (seqMap[`${courseId}::mode`] || 0) !== capturedSeqs.modeSeq),
    preserveDiscipline:
      Boolean(seqMap[`${courseId}::discipline_inflight`]) ||
      (capturedSeqs !== undefined &&
        (seqMap[`${courseId}::discipline`] || 0) !== capturedSeqs.disciplineSeq),
    preserveProject:
      Boolean(seqMap[`${courseId}::project_inflight`]) ||
      (capturedSeqs !== undefined &&
        (seqMap[`${courseId}::project`] || 0) !== capturedSeqs.projectSeq),
  };
}

export function mergeGuardedCourseDetails(
  courses: CourseWorkspaceItem[],
  incomingCourse: CourseWorkspaceItem,
  guard: Stage2MergeGuardFlags = {}
): CourseWorkspaceItem[] {
  const existing = courses.find((c) => c.course_id === incomingCourse.course_id);
  if (!existing) {
    return [incomingCourse, ...courses];
  }
  const [guardedIncoming] = guardCourseListStage2Fields(
    [incomingCourse],
    [existing],
    (_cid, field) => {
      if (field === "mode") return Boolean(guard.preserveDepthMode);
      if (field === "discipline") return Boolean(guard.preserveDiscipline);
      return Boolean(guard.preserveProject);
    }
  );
  return courses.map((c) =>
    c.course_id === incomingCourse.course_id ? guardedIncoming : c
  );
}

export function applyGuardedCourseDetailsResult(
  courses: CourseWorkspaceItem[],
  courseDetails: CourseWorkspaceItem | null | undefined,
  seqMap: Record<string, number>,
  capturedSeqs?: Stage2SeqSnapshot
): {
  nextCourses: CourseWorkspaceItem[];
  guard: Stage2MergeGuardFlags;
  canSyncDepthMode: boolean;
} {
  if (!courseDetails) {
    return { nextCourses: courses, guard: {}, canSyncDepthMode: false };
  }
  const guard = computeStage2MergeGuardFlags(
    seqMap,
    courseDetails.course_id,
    capturedSeqs
  );
  const nextCourses = mergeGuardedCourseDetails(courses, courseDetails, guard);
  const canSyncDepthMode = Boolean(
    courseDetails.mode_state?.depth_mode && !guard.preserveDepthMode
  );
  return { nextCourses, guard, canSyncDepthMode };
}

export function applyGuardedProjectSuggestionsState(
  courses: CourseWorkspaceItem[],
  courseId: string,
  incomingProjectState: CourseProjectState | null | undefined,
  seqMap: Record<string, number>,
  capturedSeqs?: Stage2SeqSnapshot
): CourseWorkspaceItem[] {
  if (!courseId || incomingProjectState === undefined) return courses;
  const guard = computeStage2MergeGuardFlags(seqMap, courseId, capturedSeqs);
  if (guard.preserveProject) {
    return courses;
  }
  return applyGuardedStage2CourseState(
    courses,
    courseId,
    { project_state: incomingProjectState },
    guard
  );
}

export function applyGuardedStage2CourseState(
  courses: CourseWorkspaceItem[],
  courseId: string,
  incoming: {
    mode_state?: CourseModeState | null;
    project_state?: CourseProjectState | null;
  },
  guard: Stage2MergeGuardFlags = {}
): CourseWorkspaceItem[] {
  if (!courseId) return courses;
  const existing = courses.find((c) => c.course_id === courseId);
  const existingMode = existing?.mode_state;

  const scopedModeState =
    incoming.mode_state && existingMode
      ? {
          ...incoming.mode_state,
          ...(guard.preserveDepthMode ? { depth_mode: existingMode.depth_mode } : {}),
          ...(guard.preserveDiscipline
            ? {
                discipline_override: existingMode.discipline_override,
                discipline_profile: existingMode.discipline_profile,
                recommend_no_project: existingMode.recommend_no_project,
                recommend_no_project_reason: existingMode.recommend_no_project_reason,
                recommend_no_project_reason_code: existingMode.recommend_no_project_reason_code,
              }
            : {}),
        }
      : incoming.mode_state;

  return mergeCourseModeAndProject(courses, courseId, {
    ...(incoming.mode_state !== undefined ? { mode_state: scopedModeState } : {}),
    ...(incoming.project_state !== undefined && !guard.preserveProject
      ? { project_state: incoming.project_state }
      : {}),
  });
}

export function guardCourseListStage2Fields(
  incomingList: CourseWorkspaceItem[],
  prevList: CourseWorkspaceItem[],
  isFieldGuarded: (courseId: string, field: "mode" | "discipline" | "project") => boolean
): CourseWorkspaceItem[] {
  if (prevList.length === 0 || incomingList.length === 0) return incomingList;
  const prevById = new Map(prevList.map((c) => [c.course_id, c]));
  let changed = false;
  const next = incomingList.map((inc) => {
    const prev = prevById.get(inc.course_id);
    if (!prev) return inc;
    const preserveMode = isFieldGuarded(inc.course_id, "mode");
    const preserveDisc = isFieldGuarded(inc.course_id, "discipline");
    const preserveProj = isFieldGuarded(inc.course_id, "project");
    if (!preserveMode && !preserveDisc && !preserveProj) return inc;

    let nextMode = inc.mode_state;
    if ((preserveMode || preserveDisc) && prev.mode_state) {
      nextMode = inc.mode_state
        ? {
            ...inc.mode_state,
            ...(preserveMode ? { depth_mode: prev.mode_state.depth_mode } : {}),
            ...(preserveDisc
              ? {
                  discipline_override: prev.mode_state.discipline_override,
                  discipline_profile: prev.mode_state.discipline_profile,
                  recommend_no_project: prev.mode_state.recommend_no_project,
                  recommend_no_project_reason: prev.mode_state.recommend_no_project_reason,
                  recommend_no_project_reason_code: prev.mode_state.recommend_no_project_reason_code,
                }
              : {}),
          }
        : prev.mode_state;
    }

    const nextProj =
      preserveProj && prev.project_state !== undefined ? prev.project_state : inc.project_state;

    if (nextMode !== inc.mode_state || nextProj !== inc.project_state) {
      changed = true;
      return {
        ...inc,
        ...(nextMode !== undefined ? { mode_state: nextMode } : {}),
        ...(nextProj !== undefined ? { project_state: nextProj } : {}),
      };
    }
    return inc;
  });
  return changed ? next : incomingList;
}

export function mergeCourseModeAndProject(
  courses: CourseWorkspaceItem[],
  courseId: string,
  patch: {
    mode_state?: CourseModeState | null;
    project_state?: CourseProjectState | null;
  }
): CourseWorkspaceItem[] {
  if (!courseId) return courses;
  let changed = false;
  const next = courses.map((course) => {
    if (course.course_id !== courseId) return course;
    changed = true;
    return {
      ...course,
      ...(patch.mode_state !== undefined ? { mode_state: patch.mode_state } : {}),
      ...(patch.project_state !== undefined ? { project_state: patch.project_state } : {}),
    };
  });
  return changed ? next : courses;
}

export type DepthModeFieldPatch = Pick<CourseModeState, "depth_mode"> &
  Partial<
    Pick<
      CourseModeState,
      "bg_extraction_status" | "bg_extraction_progress" | "deep_ready" | "updated_at_ms"
    >
  >;

export type BgExtractionFieldPatch = Pick<
  CourseModeState,
  "bg_extraction_status" | "bg_extraction_progress" | "deep_ready"
> &
  Partial<Pick<CourseModeState, "updated_at_ms">>;

export interface DisciplineModeFieldPatch {
  discipline_override: DisciplineCategory | null;
  discipline_profile?: DisciplineProfile | null;
  recommend_no_project?: boolean;
  recommend_no_project_reason?: string;
  recommend_no_project_reason_code?: string;
  updated_at_ms?: number;
}

export function patchCourseDepthModeFields(
  courses: CourseWorkspaceItem[],
  courseId: string,
  patch: DepthModeFieldPatch,
  fallbackFullModeState?: CourseModeState | null
): CourseWorkspaceItem[] {
  if (!courseId) return courses;
  let changed = false;
  const next = courses.map((course) => {
    if (course.course_id !== courseId) return course;
    const cur = course.mode_state;
    if (!cur) {
      if (!fallbackFullModeState) return course;
      changed = true;
      return {
        ...course,
        mode_state: fallbackFullModeState,
      };
    }
    changed = true;
    return {
      ...course,
      mode_state: {
        ...cur,
        depth_mode: patch.depth_mode,
        ...(patch.bg_extraction_status !== undefined
          ? { bg_extraction_status: patch.bg_extraction_status }
          : {}),
        ...(patch.bg_extraction_progress !== undefined
          ? { bg_extraction_progress: patch.bg_extraction_progress }
          : {}),
        ...(patch.deep_ready !== undefined ? { deep_ready: patch.deep_ready } : {}),
        updated_at_ms: patch.updated_at_ms ?? Date.now(),
      },
    };
  });
  return changed ? next : courses;
}

export function patchCourseBgExtractionFields(
  courses: CourseWorkspaceItem[],
  courseId: string,
  patch: BgExtractionFieldPatch
): CourseWorkspaceItem[] {
  if (!courseId) return courses;
  let changed = false;
  const next = courses.map((course) => {
    if (course.course_id !== courseId || !course.mode_state) return course;
    changed = true;
    return {
      ...course,
      mode_state: {
        ...course.mode_state,
        bg_extraction_status: patch.bg_extraction_status,
        bg_extraction_progress: patch.bg_extraction_progress,
        deep_ready: patch.deep_ready,
        updated_at_ms: patch.updated_at_ms ?? Date.now(),
      },
    };
  });
  return changed ? next : courses;
}

export function patchCourseDisciplineFields(
  courses: CourseWorkspaceItem[],
  courseId: string,
  patch: DisciplineModeFieldPatch,
  projectState?: CourseProjectState | null,
  fallbackFullModeState?: CourseModeState | null
): CourseWorkspaceItem[] {
  if (!courseId) return courses;
  let changed = false;
  const next = courses.map((course) => {
    if (course.course_id !== courseId) return course;
    const cur = course.mode_state;
    if (!cur) {
      if (!fallbackFullModeState && projectState === undefined) return course;
      changed = true;
      return {
        ...course,
        ...(fallbackFullModeState ? { mode_state: fallbackFullModeState } : {}),
        ...(projectState !== undefined ? { project_state: projectState } : {}),
      };
    }
    changed = true;
    return {
      ...course,
      mode_state: {
        ...cur,
        discipline_override: patch.discipline_override,
        ...(patch.discipline_profile !== undefined
          ? { discipline_profile: patch.discipline_profile }
          : {}),
        ...(patch.recommend_no_project !== undefined
          ? { recommend_no_project: patch.recommend_no_project }
          : {}),
        ...(patch.recommend_no_project_reason !== undefined
          ? { recommend_no_project_reason: patch.recommend_no_project_reason }
          : {}),
        ...(patch.recommend_no_project_reason_code !== undefined
          ? { recommend_no_project_reason_code: patch.recommend_no_project_reason_code }
          : {}),
        updated_at_ms: patch.updated_at_ms ?? Date.now(),
      },
      ...(projectState !== undefined ? { project_state: projectState } : {}),
    };
  });
  return changed ? next : courses;
}

export function deriveProjectSelectionUndoMeta(
  projectState: CourseProjectState | null | undefined,
  rememberedSuggestionId?: string
): {
  project_enabled: boolean;
  project_frozen: boolean;
  project_selection_mode: ProjectSelectionMode;
  project_suggestion_id: string;
  project_title: string;
} {
  if (!projectState) {
    return {
      project_enabled: false,
      project_frozen: false,
      project_selection_mode: PROJECT_SELECTION_MODES.NONE,
      project_suggestion_id: "",
      project_title: "",
    };
  }
  const selectionMode: ProjectSelectionMode =
    projectState.selection_mode === PROJECT_SELECTION_MODES.SUGGESTED ||
    projectState.selection_mode === PROJECT_SELECTION_MODES.CUSTOM ||
    projectState.selection_mode === PROJECT_SELECTION_MODES.NONE
      ? projectState.selection_mode
      : projectState.workspace
        ? PROJECT_SELECTION_MODES.CUSTOM
        : PROJECT_SELECTION_MODES.NONE;

  const title =
    selectionMode === PROJECT_SELECTION_MODES.NONE
      ? ""
      : projectState.workspace?.title?.trim() || "";

  let suggestionId = "";
  if (selectionMode === PROJECT_SELECTION_MODES.SUGGESTED) {
    const matched = (projectState.suggestions || []).find(
      (s) => s.title.trim().toLowerCase() === title.toLowerCase()
    );
    suggestionId =
      matched?.suggestion_id ||
      rememberedSuggestionId ||
      (!title ? projectState.suggestions?.[0]?.suggestion_id : "") ||
      "";
  }

  return {
    project_enabled: Boolean(projectState.enabled),
    project_frozen: Boolean(projectState.frozen),
    project_selection_mode: selectionMode,
    project_suggestion_id: suggestionId,
    project_title: title,
  };
}

export interface SetCourseProjectActionOpts {
  enabled: boolean;
  selectionMode?: ProjectSelectionMode;
  suggestionId?: string;
  customTitle?: string;
  customSummary?: string;
  courseId?: string;
}

export type ProjectActionPlan =
  | { kind: "select_none" }
  | { kind: "select_suggested"; suggestionId: string }
  | { kind: "select_custom"; customTitle: string; customSummary?: string }
  | { kind: "toggle_freeze" }
  | { kind: "toggle_unfreeze" }
  | {
      kind: "select_then_freeze";
      selectionMode: "suggested" | "custom";
      suggestionId?: string;
      customTitle?: string;
      customSummary?: string;
    };

function normalizeTitle(raw: string | undefined | null): string {
  return (raw || "").trim().toLowerCase();
}

function currentProjectMatchesSelection(
  current: CourseProjectState | null | undefined,
  opts: SetCourseProjectActionOpts,
  rememberedSuggestionId?: string
): boolean {
  if (!current?.workspace) return false;
  const currentMode = current.selection_mode;
  if (opts.selectionMode && opts.selectionMode !== currentMode) {
    return false;
  }
  if (opts.selectionMode === PROJECT_SELECTION_MODES.CUSTOM) {
    if (!opts.customTitle) return true;
    return normalizeTitle(current.workspace.title) === normalizeTitle(opts.customTitle);
  }
  if (opts.selectionMode === PROJECT_SELECTION_MODES.SUGGESTED) {
    if (!opts.suggestionId) return true;
    const matchedSugg = (current.suggestions || []).find(
      (s) => s.suggestion_id === opts.suggestionId
    );
    if (matchedSugg) {
      return normalizeTitle(current.workspace.title) === normalizeTitle(matchedSugg.title);
    }
    return rememberedSuggestionId ? rememberedSuggestionId === opts.suggestionId : false;
  }
  return true;
}

export function computeProjectActionPlan(
  opts: SetCourseProjectActionOpts,
  currentProjectState: CourseProjectState | null | undefined,
  rememberedSuggestionId?: string
): ProjectActionPlan {
  const { enabled, selectionMode } = opts;

  if (!enabled) {
    if (selectionMode === PROJECT_SELECTION_MODES.NONE) {
      return { kind: "select_none" };
    }
    if (selectionMode === PROJECT_SELECTION_MODES.CUSTOM) {
      if (currentProjectMatchesSelection(currentProjectState, opts, rememberedSuggestionId)) {
        return { kind: "toggle_freeze" };
      }
      return {
        kind: "select_then_freeze",
        selectionMode: "custom",
        customTitle: (opts.customTitle || currentProjectState?.workspace?.title || "Project").trim(),
        customSummary: opts.customSummary,
      };
    }
    if (selectionMode === PROJECT_SELECTION_MODES.SUGGESTED) {
      if (currentProjectMatchesSelection(currentProjectState, opts, rememberedSuggestionId)) {
        return { kind: "toggle_freeze" };
      }
      const resolvedSugg =
        opts.suggestionId ||
        rememberedSuggestionId ||
        currentProjectState?.suggestions?.[0]?.suggestion_id ||
        "";
      if (!resolvedSugg) {
        return { kind: "toggle_freeze" };
      }
      return {
        kind: "select_then_freeze",
        selectionMode: "suggested",
        suggestionId: resolvedSugg,
      };
    }
    return { kind: "toggle_freeze" };
  }

  // enabled === true
  if (selectionMode === PROJECT_SELECTION_MODES.CUSTOM) {
    if (
      currentProjectState?.frozen &&
      currentProjectMatchesSelection(currentProjectState, opts, rememberedSuggestionId)
    ) {
      return { kind: "toggle_unfreeze" };
    }
    const title = (opts.customTitle || "").trim();
    if (!title && currentProjectState?.workspace) {
      return { kind: "toggle_unfreeze" };
    }
    return {
      kind: "select_custom",
      customTitle: title || "Custom Project",
      customSummary: opts.customSummary,
    };
  }

  if (selectionMode === PROJECT_SELECTION_MODES.SUGGESTED) {
    if (
      currentProjectState?.frozen &&
      currentProjectMatchesSelection(currentProjectState, opts, rememberedSuggestionId)
    ) {
      return { kind: "toggle_unfreeze" };
    }
    if (!opts.suggestionId && opts.customTitle) {
      const titleMatch = (currentProjectState?.suggestions || []).find(
        (s) => normalizeTitle(s.title) === normalizeTitle(opts.customTitle)
      );
      if (titleMatch) {
        return {
          kind: "select_suggested",
          suggestionId: titleMatch.suggestion_id,
        };
      }
      return {
        kind: "select_custom",
        customTitle: opts.customTitle.trim(),
        customSummary: opts.customSummary,
      };
    }
    const resolvedSugg =
      opts.suggestionId ||
      rememberedSuggestionId ||
      currentProjectState?.suggestions?.[0]?.suggestion_id ||
      "";
    if (!resolvedSugg) {
      return { kind: "toggle_unfreeze" };
    }
    return {
      kind: "select_suggested",
      suggestionId: resolvedSugg,
    };
  }

  return { kind: "toggle_unfreeze" };
}

export interface ClientDisciplinePreview {
  category: DisciplineCategory;
  confidence: number;
  recommendNoProject: boolean;
  recommendNoProjectReasonVi: string;
  recommendNoProjectReasonEn: string;
}

export function inferPreviewDisciplineClient(
  fileName: string,
  textSample: string = "",
  fileSizeBytes: number = 0
): ClientDisciplinePreview {
  const combined = `${fileName} ${textSample}`.toLowerCase();

  let category: DisciplineCategory = DISCIPLINE_CATEGORIES.GENERAL;
  let confidence = 0.55;

  if (
    /\b(python|java|rust|golang|typescript|javascript|algorithm|binary\s+tree|knapsack|dp\[|def\s+\w+|class\s+\w+|sql|compiler|leetcode|o\(n|complexity|database)\b/i.test(
      combined
    )
  ) {
    category = DISCIPLINE_CATEGORIES.COMPUTER_SCIENCE;
    confidence = 0.88;
  } else if (
    /\b(theorem|proof|lemma|eigenvalue|eigenvector|matrix|vector\s+space|calculus|integral|differential|linear\s+system|gaussian|svd|algebra|topology)\b/i.test(
      combined
    )
  ) {
    category = DISCIPLINE_CATEGORIES.STEM_THEORETICAL;
    confidence = 0.86;
  } else if (
    /\b(circuit|signal|nyquist|fourier|control\s+system|cad|robot|kinematics|thermodynamics|carnot|mechanics|antenna|vlsi)\b/i.test(
      combined
    )
  ) {
    category = DISCIPLINE_CATEGORIES.ENGINEERING_APPLIED;
    confidence = 0.84;
  } else if (
    /\b(law|constitutional|jurisprudence|statute|contract|philosophy|ethics|history|literature|dialectic|rhetoric|luật|hiến pháp|triết|nhân văn)\b/i.test(
      combined
    )
  ) {
    category = DISCIPLINE_CATEGORIES.HUMANITIES_LAW;
    confidence = 0.85;
  } else if (
    /\b(economics|macro|micro|ols|regression|gauss-markov|endogeneity|2sls|gdp|inflation|finance|portfolio|monetary|kinh tế|tài chính)\b/i.test(
      combined
    )
  ) {
    category = DISCIPLINE_CATEGORIES.ECONOMICS_FINANCE;
    confidence = 0.85;
  } else if (
    /\b(sociology|psychology|anthropology|political|survey|demography|xã hội|tâm lý)\b/i.test(
      combined
    )
  ) {
    category = DISCIPLINE_CATEGORIES.SOCIAL_SCIENCES;
    confidence = 0.82;
  } else if (
    /\b(anatomy|pharmacology|clinical|diagnosis|pathology|biology|genetics|cell|protein|enzyme|y khoa|sinh học)\b/i.test(
      combined
    )
  ) {
    category = DISCIPLINE_CATEGORIES.MEDICINE_BIOLOGY;
    confidence = 0.82;
  } else if (
    /\b(physics|chemistry|quantum|molecule|thermodynamic|entropy|optics|vật lý|hóa học)\b/i.test(
      combined
    )
  ) {
    category = DISCIPLINE_CATEGORIES.NATURAL_SCIENCES;
    confidence = 0.82;
  }

  const isGlossaryOrRefName = /\b(glossary|cheat\s*sheet|cheatsheet|reference|appendix|formula\s*sheet|thuật\s*ngữ|tra\s*cứu|bảng\s*tóm\s*tắt)\b/i.test(
    combined
  );
  const trimmedSample = textSample.trim();
  const isVeryShortText =
    trimmedSample.length > 0 && trimmedSample.length < 420 && trimmedSample.split(/\n+/).length <= 12;
  const isTinyFile = fileSizeBytes > 0 && fileSizeBytes < 450 && !trimmedSample;

  const recommendNoProject = isGlossaryOrRefName || isVeryShortText || isTinyFile;
  return {
    category,
    confidence,
    recommendNoProject,
    recommendNoProjectReasonVi: isGlossaryOrRefName
      ? "Tài liệu dạng bảng tra cứu / thuật ngữ ngắn — hệ thống gợi ý Không cần Project."
      : "Tài liệu ngắn gọn — có thể học trực tiếp mà Không cần Project.",
    recommendNoProjectReasonEn: isGlossaryOrRefName
      ? "Short reference / glossary document — No Project Needed is recommended."
      : "Short document — you can study directly with No Project Needed.",
  };
}

export function resolveNoProjectReasonText(
  reason: string | null | undefined,
  reasonCode: string | null | undefined,
  lang: AppLanguage = "vi"
): string {
  const code = (reasonCode || "").trim().toLowerCase();
  if (code === "reference_doc") {
    return lang === "en"
      ? "Reference/glossary document detected — No Project Needed is recommended."
      : "Tài liệu dạng bảng tra cứu / thuật ngữ — hệ thống gợi ý Không cần Project.";
  }
  if (code === "reference_headings") {
    return lang === "en"
      ? "Reference or index-structured document — No Project Needed is recommended."
      : "Tài liệu thiên về mục lục / tham khảo ngắn — hệ thống gợi ý Không cần Project.";
  }
  if (code === "short_doc") {
    return lang === "en"
      ? "Short document — you can study directly without a Capstone Project."
      : "Tài liệu ngắn gọn — có thể học trực tiếp mà không cần Project.";
  }
  return (reason || "").trim();
}

export function getProjectDifficultyLabel(
  difficulty: ProjectDifficulty | string | null | undefined,
  lang: AppLanguage = "vi"
): string {
  const norm = (difficulty || "").trim().toLowerCase();
  if (norm === PROJECT_DIFFICULTIES.STARTER) {
    return lang === "en" ? "Starter" : "Cơ bản";
  }
  if (norm === PROJECT_DIFFICULTIES.INTERMEDIATE) {
    return lang === "en" ? "Intermediate" : "Trung bình";
  }
  if (norm === PROJECT_DIFFICULTIES.ADVANCED) {
    return lang === "en" ? "Advanced" : "Nâng cao";
  }
  return (difficulty || "").trim();
}

export interface ProjectTemplateConfig {
  style: MilestoneTemplateKind;
  badgeLabel: string;
  starterMarkdown: string;
  citationHint: string;
  guidanceNotes: string[];
}

export function resolveProjectTemplateConfig(
  discipline: DisciplineCategory | null | undefined,
  templateKind?: MilestoneTemplateKind | null,
  lang: AppLanguage = "vi"
): ProjectTemplateConfig {
  const style: MilestoneTemplateKind =
    templateKind === MILESTONE_TEMPLATE_KINDS.STEM_SYMBOLIC ||
    templateKind === MILESTONE_TEMPLATE_KINDS.ARGUMENT_CASE ||
    templateKind === MILESTONE_TEMPLATE_KINDS.BALANCED
      ? templateKind
      : resolveBoardDisciplineStyle(discipline);
  const isEn = lang === "en";

  if (style === MILESTONE_TEMPLATE_KINDS.STEM_SYMBOLIC) {
    return {
      style,
      badgeLabel: isEn ? "STEM / Symbolic" : "STEM / Ký hiệu",
      starterMarkdown: isEn
        ? [
            "## 1. Problem Formulation & Assumptions",
            "- State the target model, boundary conditions, or complexity constraints.",
            "",
            "## 2. Symbolic Derivation / Algorithm Proof",
            "$$",
            "f(x) = \\sum_{i=1}^{n} w_i x_i",
            "$$",
            "- Justify each transformation step and cite the textbook theorem.",
            "",
            "## 3. Verification & Boundary Case Check",
            "- Test edge cases, dimensional consistency, or SymPy/numerical checks.",
          ].join("\n")
        : [
            "## 1. Phát biểu Mô hình & Giả thiết",
            "- Nêu rõ mô hình mục tiêu, điều kiện biên hoặc ràng buộc độ phức tạp.",
            "",
            "## 2. Biến đổi Ký hiệu / Chứng minh Thuật toán",
            "$$",
            "f(x) = \\sum_{i=1}^{n} w_i x_i",
            "$$",
            "- Giải thích từng bước biến đổi và dẫn chiếu định lý trong giáo trình.",
            "",
            "## 3. Kiểm chứng & Trường hợp Biên",
            "- Kiểm tra trường hợp biên, đơn vị hoặc đối chiếu bằng SymPy / tính tay.",
          ].join("\n"),
      citationHint: isEn
        ? "Cite the exact theorem, equation number, or algorithm section from the textbook."
        : "Trích dẫn đúng định lý, công thức hoặc mục thuật toán trong giáo trình.",
      guidanceNotes: isEn
        ? [
            "Keep symbolic equations inside $$...$$ or $...$ so SymPy and KaTeX render cleanly.",
            "Pin derivations or diagrams from the Scratchpad into your Building Blocks tray.",
          ]
        : [
            "Đặt công thức trong $$...$$ hoặc $...$ để KaTeX và SymPy kiểm tra chính xác.",
            "Ghim các phép biến đổi hoặc sơ đồ từ Bảng nháp vào Khay Nguyên liệu.",
          ],
    };
  }

  if (style === MILESTONE_TEMPLATE_KINDS.ARGUMENT_CASE) {
    return {
      style,
      badgeLabel: isEn ? "Law / Case Argument" : "Luận điểm / Tình huống",
      starterMarkdown: isEn
        ? [
            "## 1. Core Legal / Theoretical Issue & Thesis",
            "- State the central question and your defensible thesis.",
            "",
            "## 2. Primary Authorities & Empirical Evidence",
            "- Quote relevant statutes, precedent cases, or economic/social data.",
            "",
            "## 3. Causal / Policy Analysis & Counter-Argument",
            "- Address the strongest counter-argument and explain why your thesis holds.",
            "",
            "## 4. Synthesis & Conclusion",
          ].join("\n")
        : [
            "## 1. Vấn đề Cốt lõi & Luận điểm Chính",
            "- Nêu câu hỏi trung tâm và lập trường phân tích của em.",
            "",
            "## 2. Căn cứ Pháp lý / Dẫn chứng Thực nghiệm",
            "- Trích dẫn điều luật, án lệ hoặc số liệu kinh tế – xã hội từ giáo trình.",
            "",
            "## 3. Phân tích Nhân quả & Phản biện Đối lập",
            "- Trình bày quan điểm phản biện mạnh nhất và lý giải cách bác bỏ.",
            "",
            "## 4. Kết luận Tổng hợp",
          ].join("\n"),
      citationHint: isEn
        ? "Cite primary statutes, case names, or chapter pages supporting each claim."
        : "Trích dẫn điều luật, án lệ hoặc số trang giáo trình cho từng luận điểm.",
      guidanceNotes: isEn
        ? [
            "Pair every claim with a primary textbook or statute quote.",
            "Explicitly test at least one counter-argument before concluding.",
          ]
        : [
            "Mỗi luận điểm cần đi kèm trích dẫn nguồn từ giáo trình hoặc văn bản gốc.",
            "Nêu rõ ít nhất một lập luận phản biện và hướng giải quyết trước khi kết luận.",
          ],
    };
  }

  return {
    style,
    badgeLabel: isEn ? "Structured Synthesis" : "Tổng hợp Cấu trúc",
    starterMarkdown: isEn
      ? [
          "## 1. Objective & Scope",
          "- Summarize what this milestone demonstrates.",
          "",
          "## 2. Core Concepts & Evidence",
          "- Connect the chapter's main concepts with concrete examples.",
          "",
          "## 3. Verification & Reflection",
          "- Verify each rubric criterion against your textbook citations.",
        ].join("\n")
      : [
          "## 1. Mục tiêu & Phạm vi",
          "- Tóm tắt vấn đề mà cột mốc này giải quyết.",
          "",
          "## 2. Khái niệm Cốt lõi & Dẫn chứng",
          "- Liên kết các khái niệm trong chương với ví dụ cụ thể.",
          "",
          "## 3. Đối chiếu Tiêu chí & Tự kiểm tra",
          "- Kiểm tra lại từng tiêu chí nghiệm thu với trích dẫn giáo trình.",
        ].join("\n"),
    citationHint: isEn
      ? "Add at least one textbook section & page reference."
      : "Đính kèm ít nhất một trích dẫn mục sách và số trang.",
    guidanceNotes: isEn
      ? [
          "Use Markdown headings and $...$ math if formulas apply.",
          "Pin helpful excerpts from the Reference Reader or Tutor chat.",
        ]
      : [
          "Dùng tiêu đề Markdown và $...$ nếu cần chèn công thức.",
          "Ghim nhanh trích đoạn hay từ Sách giáo trình hoặc khung Gia sư.",
        ],
  };
}

function resolveDirtyDraftOverride(
  dirtyDraftsByDeliverableId: Record<string, string>,
  milestoneId: string,
  deliverableId: string
): string | undefined {
  const scopedKey = `${milestoneId}::${deliverableId}`;
  if (
    Object.prototype.hasOwnProperty.call(dirtyDraftsByDeliverableId, scopedKey) &&
    dirtyDraftsByDeliverableId[scopedKey] !== undefined
  ) {
    return dirtyDraftsByDeliverableId[scopedKey];
  }
  if (
    Object.prototype.hasOwnProperty.call(dirtyDraftsByDeliverableId, deliverableId) &&
    dirtyDraftsByDeliverableId[deliverableId] !== undefined
  ) {
    return dirtyDraftsByDeliverableId[deliverableId];
  }
  return undefined;
}

export function mergeLocalizedProjectWorkspacePreservingUserContent(
  prevWs: ProjectStudioWorkspace | null | undefined,
  nextWs: ProjectStudioWorkspace | null | undefined,
  dirtyDraftsByDeliverableId: Record<string, string> = {},
  options: { selectionMode?: ProjectSelectionMode } = {}
): ProjectStudioWorkspace | null {
  if (!nextWs) return prevWs ?? null;
  if (!prevWs) {
    if (Object.keys(dirtyDraftsByDeliverableId).length === 0) return nextWs;
    return {
      ...nextWs,
      milestones: (nextWs.milestones || []).map((ms) => ({
        ...ms,
        deliverables: (ms.deliverables || []).map((deliv) => {
          const dirty = resolveDirtyDraftOverride(
            dirtyDraftsByDeliverableId,
            ms.milestone_id,
            deliv.deliverable_id
          );
          return dirty !== undefined ? { ...deliv, draft_content: dirty } : deliv;
        }),
      })),
    };
  }

  const prevMsById = new Map((prevWs.milestones || []).map((m) => [m.milestone_id, m]));
  const preserveTitle =
    Boolean(
      prevWs.custom_title_authored ||
        nextWs.custom_title_authored ||
        options.selectionMode === PROJECT_SELECTION_MODES.CUSTOM
    ) && Boolean(prevWs.title?.trim());
  const preserveSummary =
    Boolean(
      prevWs.custom_summary_authored ||
        nextWs.custom_summary_authored ||
        options.selectionMode === PROJECT_SELECTION_MODES.CUSTOM
    ) && Boolean(prevWs.summary?.trim());

  const mergedMilestones = (nextWs.milestones || []).map((nextMs) => {
    const prevMs = prevMsById.get(nextMs.milestone_id);
    if (!prevMs) {
      return {
        ...nextMs,
        deliverables: (nextMs.deliverables || []).map((deliv) => {
          const dirty = resolveDirtyDraftOverride(
            dirtyDraftsByDeliverableId,
            nextMs.milestone_id,
            deliv.deliverable_id
          );
          return dirty !== undefined ? { ...deliv, draft_content: dirty } : deliv;
        }),
      };
    }

    const prevDelivById = new Map(
      (prevMs.deliverables || []).map((d) => [d.deliverable_id, d])
    );

    const mergedDeliverables = (nextMs.deliverables || []).map((nextDeliv) => {
      const prevDeliv = prevDelivById.get(nextDeliv.deliverable_id);
      const dirtyDraft = resolveDirtyDraftOverride(
        dirtyDraftsByDeliverableId,
        nextMs.milestone_id,
        nextDeliv.deliverable_id
      );
      const hasDirtyDraft = dirtyDraft !== undefined;
      const prevDraft = prevDeliv?.draft_content ?? "";
      const nextDraft = nextDeliv.draft_content ?? "";
      const prevNewer =
        Boolean(prevDeliv) &&
        (prevDeliv?.updated_at_ms ?? 0) > (nextDeliv.updated_at_ms ?? 0);
      const preservedDraft = hasDirtyDraft
        ? dirtyDraft
        : prevNewer
          ? prevDraft
          : !nextDraft && prevDraft
            ? prevDraft
            : nextDraft;

      const preservedCitations = prevNewer
        ? prevDeliv?.citations || []
        : nextDeliv.citations && nextDeliv.citations.length > 0
          ? nextDeliv.citations
          : prevDeliv?.citations || [];

      return {
        ...nextDeliv,
        draft_content: preservedDraft,
        citations: preservedCitations,
        updated_at_ms: Math.max(
          prevDeliv?.updated_at_ms ?? 0,
          nextDeliv.updated_at_ms ?? 0
        ),
      };
    });

    const mergedRevisions =
      nextMs.revisions && nextMs.revisions.length > 0
        ? nextMs.revisions
        : prevMs.revisions || [];

    return {
      ...nextMs,
      deliverables: mergedDeliverables,
      revisions: mergedRevisions,
    };
  });

  const mergedBlocks =
    nextWs.building_blocks !== undefined
      ? nextWs.building_blocks
      : prevWs.building_blocks || [];

  return {
    ...nextWs,
    title: preserveTitle ? prevWs.title : nextWs.title,
    summary: preserveSummary ? prevWs.summary : nextWs.summary,
    custom_title_authored: Boolean(prevWs.custom_title_authored || nextWs.custom_title_authored),
    custom_summary_authored: Boolean(
      prevWs.custom_summary_authored || nextWs.custom_summary_authored
    ),
    building_blocks: mergedBlocks,
    milestones: mergedMilestones,
  };
}

export function mergeLocalizedProjectStatePreservingUserContent(
  prevState: CourseProjectState | null | undefined,
  nextState: CourseProjectState | null | undefined,
  dirtyDraftsByDeliverableId: Record<string, string> = {}
): CourseProjectState | null {
  if (!nextState) return prevState ?? null;
  if (!prevState) {
    return {
      ...nextState,
      workspace: mergeLocalizedProjectWorkspacePreservingUserContent(
        null,
        nextState.workspace,
        dirtyDraftsByDeliverableId,
        { selectionMode: nextState.selection_mode }
      ),
    };
  }
  const mergedWorkspace = mergeLocalizedProjectWorkspacePreservingUserContent(
    prevState.workspace,
    nextState.workspace,
    dirtyDraftsByDeliverableId,
    { selectionMode: nextState.selection_mode || prevState.selection_mode }
  );
  return {
    ...nextState,
    workspace: mergedWorkspace,
  };
}
