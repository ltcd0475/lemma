import { describe, it } from "node:test";
import assert from "node:assert/strict";

import {
  DISCIPLINE_CATEGORIES,
  INGEST_DEPTH_CHOICES,
  PROJECT_SELECTION_MODES,
  type CourseModeState,
  type CourseProjectState,
  type CourseWorkspaceItem,
  type DisciplineCategory,
} from "../src/types/index.ts";
import {
  ALL_DISCIPLINE_CATEGORY_LIST,
  DISCIPLINE_META,
  applyGuardedCourseDetailsResult,
  applyGuardedProjectSuggestionsState,
  applyGuardedStage2CourseState,
  computeProjectActionPlan,
  computeStage2MergeGuardFlags,
  deriveProjectSelectionUndoMeta,
  getBgExtractionDisplayState,
  getDisciplineLabel,
  getDisciplineShortLabel,
  guardCourseListStage2Fields,
  inferPreviewDisciplineClient,
  isCourseDeepReady,
  mergeCourseModeAndProject,
  mergeGuardedCourseDetails,
  patchCourseBgExtractionFields,
  patchCourseDepthModeFields,
  patchCourseDisciplineFields,
  readStage2SeqSnapshot,
  resolveBoardDisciplineStyle,
  resolveEffectiveCourseDepth,
  resolveEffectiveDisciplineCategory,
} from "../src/utils/stage2CourseState.ts";
import { buildStudySheetMarkdown } from "../src/utils/boardState.ts";
import {
  createDefaultUIActionLiveState,
  type UIActionHandlers,
  type UIActionLiveState,
} from "../src/services/uiActionDispatcher.ts";
import { createUIActionBusController } from "../src/hooks/useUIActionBus.ts";

function makeCourse(overrides: Partial<CourseWorkspaceItem> = {}): CourseWorkspaceItem {
  const cid = overrides.course_id || "course_1";
  const modeState: CourseModeState = {
    course_id: cid,
    depth_mode: "deep",
    discipline_profile: {
      category: "stem_theoretical",
      sub_discipline: "Linear Algebra",
      confidence: 0.9,
      math_density: 0.7,
      code_density: 0.1,
      diagram_density: 0.4,
      detected_keywords: ["eigenvalue", "matrix"],
      recommended_depth: "deep",
      recommended_board_ops: ["write_eq", "plot_math"],
      supports_code_workbench: false,
      supports_symbolic_math: true,
      pedagogical_notes: "",
    },
    discipline_override: null,
    bg_extraction_status: "processing",
    bg_extraction_progress: 45,
    deep_ready: false,
    recommend_no_project: false,
    recommend_no_project_reason: "",
    updated_at_ms: 1000,
  };
  const projectState: CourseProjectState = {
    course_id: cid,
    enabled: false,
    frozen: false,
    selection_mode: "none",
    recommend_no_project: false,
    recommend_no_project_reason: "",
    suggestions: [
      {
        suggestion_id: "sugg_0",
        title: "Eigenvalue Power Iteration Lab",
        summary: "Implement and analyze dominant eigenvalue convergence.",
        project_type: "algorithm_lab",
        discipline: "stem_theoretical",
        difficulty: "intermediate",
        deliverables: ["power_iter.py"],
        estimated_minutes: 45,
      },
    ],
    workspace: null,
    chapter_links: [],
    updated_at_ms: 1000,
  };
  return {
    course_id: cid,
    title: "Linear Algebra",
    description: "Core course",
    doc_count: 1,
    documents: [
      {
        doc_id: "doc_1.pdf",
        display_name: "Linear Algebra",
        ingestion_status: "completed",
      },
    ],
    progress: { learned: 3, total: 10, percent: 30 },
    due_count: 2,
    mode_state: modeState,
    project_state: projectState,
    ...overrides,
  };
}

describe("Stage 2 Discipline Metadata & Board Style Adaptation", () => {
  it("covers all 9 DisciplineCategory values with VI/EN labels and boardStyle", () => {
    const cats = Object.values(DISCIPLINE_CATEGORIES);
    assert.equal(cats.length, 9);
    assert.equal(ALL_DISCIPLINE_CATEGORY_LIST.length, 9);

    for (const cat of cats) {
      const entry = DISCIPLINE_META[cat];
      assert.ok(entry, `Missing DISCIPLINE_META for ${cat}`);
      assert.ok(entry.viLabel.length > 0);
      assert.ok(entry.enLabel.length > 0);
      assert.ok(getDisciplineLabel(cat, "vi").length > 0);
      assert.ok(getDisciplineLabel(cat, "en").length > 0);
      assert.ok(getDisciplineShortLabel(cat, "vi").length > 0);
      assert.ok(getDisciplineShortLabel(cat, "en").length > 0);
    }

    assert.equal(resolveBoardDisciplineStyle("stem_theoretical"), "stem_symbolic");
    assert.equal(resolveBoardDisciplineStyle("computer_science"), "stem_symbolic");
    assert.equal(resolveBoardDisciplineStyle("humanities_law"), "argument_case");
    assert.equal(resolveBoardDisciplineStyle("economics_finance"), "argument_case");
    assert.equal(resolveBoardDisciplineStyle("social_sciences"), "argument_case");
    assert.equal(resolveBoardDisciplineStyle("medicine_biology"), "stem_symbolic");
    assert.equal(DISCIPLINE_META.medicine_biology.pedagogyTier, "stem");
    assert.equal(resolveBoardDisciplineStyle("general"), "balanced");
    assert.equal(resolveBoardDisciplineStyle(null), "balanced");
  });

  it("prioritizes manual discipline_override over auto-detected profile", () => {
    const course = makeCourse();
    assert.equal(resolveEffectiveDisciplineCategory(course.mode_state), "stem_theoretical");
    const overridden: CourseModeState = {
      ...course.mode_state!,
      discipline_override: "humanities_law",
    };
    assert.equal(resolveEffectiveDisciplineCategory(overridden), "humanities_law");
    assert.equal(resolveBoardDisciplineStyle(resolveEffectiveDisciplineCategory(overridden)), "argument_case");
  });

  it("infers client-side discipline preview and detects short/glossary no-project docs", () => {
    const csPreview = inferPreviewDisciplineClient(
      "algorithms_deep.md",
      "# Chapter 1: Binary Trees\nImplement def dfs(node) in Python with O(n) complexity.\n# Chapter 2: DP\nSolve knapsack dp[i][w].\n" +
        "Additional detailed explanation of recurrence relations and time complexity bounds across multiple paragraphs.\n".repeat(6)
    );
    assert.equal(csPreview.category, "computer_science");
    assert.equal(csPreview.recommendNoProject, false);

    const glossaryPreview = inferPreviewDisciplineClient(
      "quick_glossary.md",
      "# Glossary\n\n## Terms\nShort quick reference glossary snippet."
    );
    assert.equal(glossaryPreview.recommendNoProject, true);

    const lawPreview = inferPreviewDisciplineClient(
      "constitutional_law.md",
      "# Chapter 1\nConstitutional jurisprudence, statutory interpretation, and dialectic arguments.\n".repeat(8)
    );
    assert.equal(lawPreview.category, "humanities_law");
    assert.equal(lawPreview.recommendNoProject, false);
  });
});

describe("Stage 2 Course Mode, Background Extraction & Lossless Merge", () => {
  it("merges mode_state and project_state without touching progress, docs, or due_count", () => {
    const c1 = makeCourse({ course_id: "c1" });
    const c2 = makeCourse({ course_id: "c2", title: "Constitutional Law" });

    const nextMode: CourseModeState = {
      ...c1.mode_state!,
      depth_mode: INGEST_DEPTH_CHOICES.EXPRESS,
      bg_extraction_status: "completed",
      bg_extraction_progress: 100,
      deep_ready: true,
    };

    const merged = mergeCourseModeAndProject([c1, c2], "c1", { mode_state: nextMode });
    assert.equal(merged[0].mode_state?.depth_mode, "express");
    assert.equal(isCourseDeepReady(merged[0].mode_state), true);
    assert.deepEqual(merged[0].progress, { learned: 3, total: 10, percent: 30 });
    assert.equal(merged[0].due_count, 2);
    assert.equal(merged[0].documents.length, 1);
    assert.equal(merged[1].mode_state?.depth_mode, "deep");
    assert.equal(resolveEffectiveCourseDepth(merged[0]), "express");

    const bg = getBgExtractionDisplayState(merged[0].mode_state);
    assert.equal(bg.status, "completed");
    assert.equal(bg.progress, 100);
    assert.equal(bg.deepReady, true);
  });
});

describe("Stage 2 Project Action Routing & Undo Freeze/None Preservation", () => {
  it("routes forward selection, freeze, unfreeze, and none Undo plans accurately", () => {
    const baseCourse = makeCourse();
    const noneState = baseCourse.project_state!;

    assert.deepEqual(
      computeProjectActionPlan(
        { enabled: true, selectionMode: PROJECT_SELECTION_MODES.CUSTOM, customTitle: "Macro Shock Study" },
        noneState
      ),
      { kind: "select_custom", customTitle: "Macro Shock Study", customSummary: undefined }
    );

    assert.deepEqual(
      computeProjectActionPlan(
        { enabled: false, selectionMode: PROJECT_SELECTION_MODES.NONE },
        noneState
      ),
      { kind: "select_none" }
    );

    const activeCustomState: CourseProjectState = {
      ...noneState,
      enabled: true,
      frozen: false,
      selection_mode: "custom",
      workspace: {
        project_id: "p1",
        course_id: "course_1",
        user_id: "guest_01",
        title: "Macro Shock Study",
        summary: "Analyze monetary policy shocks",
        discipline: "economics_finance",
        milestones: [],
        chapter_links: [],
        completion_percent: 25,
        created_at_ms: 1000,
        updated_at_ms: 2000,
      },
    };

    // Undo from active custom -> previously frozen same custom should freeze non-destructively
    assert.deepEqual(
      computeProjectActionPlan(
        { enabled: false, selectionMode: "custom", customTitle: "Macro Shock Study" },
        activeCustomState
      ),
      { kind: "toggle_freeze" }
    );

    // Undo from active custom -> previously frozen different project should re-select then freeze
    assert.deepEqual(
      computeProjectActionPlan(
        { enabled: false, selectionMode: "custom", customTitle: "Prior Brief" },
        activeCustomState
      ),
      {
        kind: "select_then_freeze",
        selectionMode: "custom",
        customTitle: "Prior Brief",
        customSummary: undefined,
      }
    );

    // Undo from frozen -> active matching project should unfreeze intact
    const frozenCustomState: CourseProjectState = {
      ...activeCustomState,
      enabled: false,
      frozen: true,
    };
    assert.deepEqual(
      computeProjectActionPlan(
        { enabled: true, selectionMode: "custom", customTitle: "Macro Shock Study" },
        frozenCustomState
      ),
      { kind: "toggle_unfreeze" }
    );

    const meta = deriveProjectSelectionUndoMeta(frozenCustomState);
    assert.equal(meta.project_enabled, false);
    assert.equal(meta.project_frozen, true);
    assert.equal(meta.project_selection_mode, "custom");
    assert.equal(meta.project_title, "Macro Shock Study");
  });
});

describe("Stage 2 Tier-2 Humanities/Law/Econ Study Sheet Export", () => {
  it("exports diagram_flow, comparative citation pin_excerpt, and counterargument notes in VI and EN", () => {
    const board = {
      active_sheet_id: "sheet_1",
      sheets: [
        {
          sheet_id: "sheet_1",
          title: "Luật Hiến pháp",
          sheet_kind: "teacher" as const,
          items: [
            {
              op: "diagram_flow" as const,
              id: "df_1",
              title: "Luận điểm chính",
              style: "argument",
              layout: "tb",
              nodes: [
                { id: "n1", label: "Luận điểm A", tone: "cobalt" },
                { id: "n2", label: "Phản biện B", tone: "amber" },
              ],
              edges: [{ from: "n1", to: "n2", label: "Phản biện" }],
            },
            {
              op: "pin_excerpt" as const,
              id: "ex_1",
              style: "citation_compare",
              source_label: "Điều 14 Hiến pháp",
              page_number: 12,
              text: "Quyền con người chỉ có thể bị hạn chế theo luật.",
            },
            {
              op: "note" as const,
              id: "note_1",
              tone: "counterargument",
              title: "Ngoại lệ khẩn cấp",
              text: "Cân nhắc nguyên tắc tương xứng khi áp dụng hạn chế.",
            },
          ],
        },
      ],
    };

    const viMd = buildStudySheetMarkdown({
      fileName: "law.md",
      sectionName: "Chương 1",
      boardState: board,
      language: "vi",
    });
    assert.match(viMd, /Luận điểm chính/);
    assert.match(viMd, /Phản biện B/);
    assert.match(viMd, /Trích dẫn đối chiếu/);
    assert.match(viMd, /Tình huống phản biện/);

    const enMd = buildStudySheetMarkdown({
      fileName: "law.md",
      sectionName: "Chapter 1",
      boardState: board,
      language: "en",
    });
    assert.match(enMd, /Comparative Citation/);
    assert.match(enMd, /Counter-Argument Case/);
  });
});

describe("Stage 2 UI Action Bus + Undo Bar End-to-End Controller Wiring", () => {
  it("executes set_depth_mode, set_course_discipline (from null override), and set_course_project with exact Undo rollback", async () => {
    let serverDepth: "deep" | "express" = "deep";
    let serverDiscOverride: DisciplineCategory | null = null;
    let serverProjState: CourseProjectState = makeCourse({ course_id: "c_live" }).project_state!;

    const liveState: UIActionLiveState = {
      ...createDefaultUIActionLiveState(),
      course_id: "c_live",
      depth_mode: serverDepth,
      discipline_category: serverDiscOverride,
      project_enabled: false,
      project_frozen: false,
      project_selection_mode: "none",
      project_suggestion_id: "",
      project_title: "",
    };

    const handlers: UIActionHandlers = {
      setActiveOmniTab: () => {},
      setQuizSubMode: () => {},
      setDepthMode: (mode) => {
        serverDepth = mode;
        liveState.depth_mode = mode;
      },
      setCourseDiscipline: async (cat) => {
        serverDiscOverride = cat;
        liveState.discipline_category = cat;
      },
      setCourseProject: async (opts) => {
        const plan = computeProjectActionPlan(opts, serverProjState);
        if (plan.kind === "select_custom") {
          serverProjState = {
            ...serverProjState,
            enabled: true,
            frozen: false,
            selection_mode: "custom",
            workspace: {
              project_id: "p_custom",
              course_id: "c_live",
              user_id: "guest_01",
              title: plan.customTitle,
              summary: "",
              discipline: "economics_finance",
              milestones: [],
              chapter_links: [],
              completion_percent: 0,
              created_at_ms: 1,
              updated_at_ms: 2,
            },
          };
        } else if (plan.kind === "select_none") {
          serverProjState = {
            ...serverProjState,
            enabled: false,
            frozen: false,
            selection_mode: "none",
            workspace: null,
          };
        } else if (plan.kind === "toggle_freeze") {
          serverProjState = { ...serverProjState, enabled: false, frozen: true };
        } else if (plan.kind === "toggle_unfreeze") {
          serverProjState = { ...serverProjState, enabled: true, frozen: false };
        }
      },
      setStudioTheme: () => {},
      setLanguage: () => {},
      setStageLock: () => {},
      setIsTutorCollapsed: () => {},
      setIsTtsEnabled: () => {},
      setAmbientCopilotEnabled: () => {},
      openReader: () => {},
      closeReader: () => {},
      selectCourse: () => {},
      selectDocument: () => {},
      selectUnifiedSyllabus: () => {},
      selectSection: () => {},
      selectSubsection: () => {},
      setCourseViewMode: () => {},
      setCourseOutlineOpen: () => {},
      filterCourses: () => {},
      selectGraphNode: () => {},
      setGraphScope: () => {},
      markConceptsLearned: () => {},
      focusBoardItem: () => {},
      switchBoardSheet: () => {},
      createStudentSheet: () => "stu_1",
      addStudentScratchItem: () => "item_1",
      setDrawingMode: () => {},
      submitBoardBlank: () => {},
      startLesson: () => {},
      interruptLesson: () => {},
      resumeLesson: () => {},
      popStackFrame: () => {},
      generateQuiz: () => {},
      focusQuizQuestion: () => {},
      openFsrsReview: () => {},
      revealFsrsCard: () => {},
      generateSimulation: () => {},
      spawnBoardSimulation: () => {},
      setSimulationParams: () => {},
      generateBriefing: () => {},
      stepperControl: () => {},
      setLLMModalOpen: () => {},
      openUploadModal: () => {},
      closeUploadModal: () => {},
      switchUserProfile: () => {},
      createUserProfile: () => {},
      enterTimeTravel: () => {},
      exitTimeTravel: () => {},
      deleteCourse: () => {},
      deleteDocument: () => {},
      removeCourseDoc: () => {},
      clearChatHistory: () => {},
      clearActiveSession: () => {},
      deleteUserProfile: () => {},
      resetUserProfile: () => {},
      deleteStudentSheet: () => {},
      deleteStudentScratchItem: () => {},
      clearBoardInk: () => {},
      overwriteBoardItem: () => {},
      restartLesson: () => {},
      deleteLLMKey: () => {},
    };

    const controller = createUIActionBusController({
      initialParams: {
        userId: "guest_01",
        resolveLiveState: () => liveState,
        handlers,
      },
      deferCommitToExternalSync: true,
    });

    await controller.dispatchLocalAction({
      action_id: "act_1",
      op: "set_depth_mode",
      params: { depth_mode: "express", course_id: "c_live" },
      autonomy_tier: "auto_undo",
      requires_confirmation: false,
      reversible: true,
      label: "Switch to Express",
      reason: "Test",
    });
    assert.equal(serverDepth, "express");

    await controller.dispatchLocalAction({
      action_id: "act_2",
      op: "set_course_discipline",
      params: { category: "economics_finance", course_id: "c_live" },
      autonomy_tier: "auto_undo",
      requires_confirmation: false,
      reversible: true,
      label: "Set Econ",
      reason: "Test",
    });
    assert.equal(serverDiscOverride, "economics_finance");

    await controller.dispatchLocalAction({
      action_id: "act_3",
      op: "set_course_project",
      params: {
        enabled: true,
        selection_mode: "custom",
        custom_title: "Macro Shock Study",
        course_id: "c_live",
      },
      autonomy_tier: "auto_undo",
      requires_confirmation: false,
      reversible: true,
      label: "Enable Project",
      reason: "Test",
    });
    assert.equal(serverProjState.enabled, true);
    assert.equal(serverProjState.workspace?.title, "Macro Shock Study");

    // Undo all 3 in reverse order
    await controller.undoLatest();
    assert.equal(serverProjState.enabled, false);
    assert.equal(serverProjState.selection_mode, "none");

    await controller.undoLatest();
    assert.equal(serverDiscOverride, null);

    await controller.undoLatest();
    assert.equal(serverDepth, "deep");
  });

  it("composes same-frame mode_state updates, skewed REST settlements, and failure rollbacks without clobbering sibling fields", async () => {
    const baseCourse = makeCourse({ course_id: "c_race" });
    let committedCourses: CourseWorkspaceItem[] = [baseCourse];
    const pendingUpdaters: Array<(prev: CourseWorkspaceItem[]) => CourseWorkspaceItem[]> = [];
    const queueCoursesUpdate = (
      fn: (prev: CourseWorkspaceItem[]) => CourseWorkspaceItem[]
    ) => {
      pendingUpdaters.push(fn);
    };
    const flushReactCommit = () => {
      while (pendingUpdaters.length > 0) {
        const fn = pendingUpdaters.shift()!;
        committedCourses = fn(committedCourses);
      }
      return committedCourses[0].mode_state!;
    };

    // 1. Same-frame optimistic updates: set_depth_mode("express") + set_course_discipline("humanities_law")
    queueCoursesUpdate((prev) =>
      patchCourseDepthModeFields(prev, "c_race", {
        depth_mode: "express",
        updated_at_ms: 2001,
      })
    );
    queueCoursesUpdate((prev) =>
      patchCourseDisciplineFields(prev, "c_race", {
        discipline_override: "humanities_law",
        updated_at_ms: 2002,
      })
    );
    const afterForward = flushReactCommit();
    assert.equal(afterForward.depth_mode, "express");
    assert.equal(afterForward.discipline_override, "humanities_law");
    assert.equal(afterForward.discipline_profile?.category, "stem_theoretical");
    assert.equal(resolveEffectiveDisciplineCategory(afterForward), "humanities_law");

    // 2. Rapid consecutive Undos within the same uncommitted frame (before React commits)
    queueCoursesUpdate((prev) =>
      patchCourseDisciplineFields(prev, "c_race", {
        discipline_override: null,
        updated_at_ms: 3001,
      })
    );
    queueCoursesUpdate((prev) =>
      patchCourseDepthModeFields(prev, "c_race", {
        depth_mode: "deep",
        updated_at_ms: 3002,
      })
    );
    const afterSameFrameUndos = flushReactCommit();
    assert.equal(afterSameFrameUndos.depth_mode, "deep");
    assert.equal(afterSameFrameUndos.discipline_override, null);
    assert.equal(resolveEffectiveDisciplineCategory(afterSameFrameUndos), "stem_theoretical");

    // 3. Skewed REST settlement: stale switchCourseMode response carries old discipline_override
    const staleModeRest: CourseModeState = {
      ...baseCourse.mode_state!,
      depth_mode: "deep",
      discipline_override: "humanities_law",
      bg_extraction_status: "completed",
      bg_extraction_progress: 100,
      deep_ready: true,
      updated_at_ms: 3100,
    };
    queueCoursesUpdate((prev) =>
      patchCourseDepthModeFields(
        prev,
        "c_race",
        {
          depth_mode: staleModeRest.depth_mode,
          bg_extraction_status: staleModeRest.bg_extraction_status,
          bg_extraction_progress: staleModeRest.bg_extraction_progress,
          deep_ready: staleModeRest.deep_ready,
          updated_at_ms: staleModeRest.updated_at_ms,
        },
        staleModeRest
      )
    );
    const afterStaleModeRest = flushReactCommit();
    assert.equal(afterStaleModeRest.depth_mode, "deep");
    assert.equal(afterStaleModeRest.bg_extraction_status, "completed");
    assert.equal(afterStaleModeRest.deep_ready, true);
    assert.equal(afterStaleModeRest.discipline_override, null);

    // 4. Skewed REST settlement: stale updateCourseDiscipline response carries old depth_mode & BG progress
    queueCoursesUpdate((prev) =>
      patchCourseDepthModeFields(prev, "c_race", {
        depth_mode: "express",
        updated_at_ms: 3200,
      })
    );
    const staleDisciplineRest: CourseModeState = {
      ...baseCourse.mode_state!,
      depth_mode: "deep",
      discipline_override: "economics_finance",
      bg_extraction_status: "pending",
      bg_extraction_progress: 10,
      deep_ready: false,
      recommend_no_project: true,
      recommend_no_project_reason: "Short policy memo",
      updated_at_ms: 3205,
    };
    queueCoursesUpdate((prev) =>
      patchCourseDisciplineFields(prev, "c_race", {
        discipline_override: staleDisciplineRest.discipline_override ?? null,
        discipline_profile: staleDisciplineRest.discipline_profile,
        recommend_no_project: staleDisciplineRest.recommend_no_project,
        recommend_no_project_reason: staleDisciplineRest.recommend_no_project_reason,
        updated_at_ms: staleDisciplineRest.updated_at_ms,
      })
    );
    const afterStaleDiscRest = flushReactCommit();
    assert.equal(afterStaleDiscRest.depth_mode, "express");
    assert.equal(afterStaleDiscRest.bg_extraction_status, "completed");
    assert.equal(afterStaleDiscRest.deep_ready, true);
    assert.equal(afterStaleDiscRest.discipline_override, "economics_finance");
    assert.equal(afterStaleDiscRest.recommend_no_project, true);

    // 5. Failure rollback of depth_mode preserves concurrent discipline_override and WS BG progress
    queueCoursesUpdate((prev) =>
      patchCourseBgExtractionFields(prev, "c_race", {
        bg_extraction_status: "processing",
        bg_extraction_progress: 75,
        deep_ready: false,
        updated_at_ms: 3300,
      })
    );
    queueCoursesUpdate((prev) =>
      patchCourseDepthModeFields(prev, "c_race", {
        depth_mode: "deep",
        updated_at_ms: 3305,
      })
    );
    const afterRollback = flushReactCommit();
    assert.equal(afterRollback.depth_mode, "deep");
    assert.equal(afterRollback.discipline_override, "economics_finance");
    assert.equal(afterRollback.bg_extraction_progress, 75);

    // 6. Null mode_state fallback seeding when REST resolves for a previously unloaded course
    const unloaded = makeCourse({ course_id: "c_null", mode_state: null });
    const seeded = patchCourseDepthModeFields(
      [unloaded],
      "c_null",
      { depth_mode: "express" },
      { ...baseCourse.mode_state!, course_id: "c_null", depth_mode: "express" }
    );
    assert.equal(seeded[0].mode_state?.depth_mode, "express");
  });

  it("awaits async set_depth_mode settlement and forwards course_id across multi-action bursts and Undo without corrupting active course", async () => {
    const timeline: string[] = [];
    const liveState: UIActionLiveState = {
      ...createDefaultUIActionLiveState(),
      course_id: "c_active",
      depth_mode: "deep",
      discipline_category: "stem_theoretical",
      project_enabled: true,
      project_frozen: false,
      project_selection_mode: "custom",
      project_suggestion_id: "",
      project_title: "Active Course Project",
    };

    const perCourseStore: Record<
      string,
      {
        depth_mode: "deep" | "express";
        discipline_category: DisciplineCategory | null;
        project_enabled: boolean;
        project_selection_mode: string;
        project_title: string;
      }
    > = {
      c_explicit: {
        depth_mode: "deep",
        discipline_category: null,
        project_enabled: false,
        project_selection_mode: "none",
        project_title: "",
      },
    };

    const delay = (ms: number) =>
      new Promise<void>((resolve) => setTimeout(resolve, ms));

    const handlers: UIActionHandlers = {
      setActiveOmniTab: () => {},
      setQuizSubMode: () => {},
      setDepthMode: async (mode, courseId) => {
        timeline.push(`start:setDepthMode:${mode}:${courseId ?? ""}`);
        await delay(15);
        if (courseId && courseId !== "c_active") {
          perCourseStore[courseId] = {
            ...(perCourseStore[courseId] || {
              depth_mode: "deep",
              discipline_category: null,
              project_enabled: false,
              project_selection_mode: "none",
              project_title: "",
            }),
            depth_mode: mode,
          };
        } else {
          liveState.depth_mode = mode;
        }
        timeline.push(`end:setDepthMode:${mode}:${courseId ?? ""}`);
      },
      setCourseDiscipline: async (cat, courseId) => {
        timeline.push(`start:setCourseDiscipline:${cat ?? "null"}:${courseId ?? ""}`);
        await delay(5);
        if (courseId && courseId !== "c_active") {
          perCourseStore[courseId] = {
            ...(perCourseStore[courseId] || {
              depth_mode: "deep",
              discipline_category: null,
              project_enabled: false,
              project_selection_mode: "none",
              project_title: "",
            }),
            discipline_category: cat,
          };
        } else {
          liveState.discipline_category = cat;
        }
        timeline.push(`end:setCourseDiscipline:${cat ?? "null"}:${courseId ?? ""}`);
      },
      setCourseProject: async (opts) => {
        const courseId = opts.courseId;
        timeline.push(`start:setCourseProject:${opts.enabled}:${courseId ?? ""}`);
        await delay(5);
        if (courseId && courseId !== "c_active") {
          perCourseStore[courseId] = {
            ...(perCourseStore[courseId] || {
              depth_mode: "deep",
              discipline_category: null,
              project_enabled: false,
              project_selection_mode: "none",
              project_title: "",
            }),
            project_enabled: opts.enabled,
            project_selection_mode: opts.selectionMode ?? "none",
            project_title: opts.customTitle ?? "",
          };
        } else {
          liveState.project_enabled = opts.enabled;
          liveState.project_selection_mode = opts.selectionMode ?? "none";
          liveState.project_title = opts.customTitle ?? "";
        }
        timeline.push(`end:setCourseProject:${opts.enabled}:${courseId ?? ""}`);
      },
      setStudioTheme: () => {},
      setLanguage: () => {},
      setStageLock: () => {},
      setIsTutorCollapsed: () => {},
      setIsTtsEnabled: () => {},
      setAmbientCopilotEnabled: () => {},
      openReader: () => {},
      closeReader: () => {},
      selectCourse: () => {},
      selectDocument: () => {},
      selectUnifiedSyllabus: () => {},
      selectSection: () => {},
      selectSubsection: () => {},
      setCourseViewMode: () => {},
      setCourseOutlineOpen: () => {},
      filterCourses: () => {},
      selectGraphNode: () => {},
      setGraphScope: () => {},
      markConceptsLearned: () => {},
      focusBoardItem: () => {},
      switchBoardSheet: () => {},
      createStudentSheet: () => {},
      addStudentScratchItem: () => {},
      setDrawingMode: () => {},
      submitBoardBlank: () => {},
      startLesson: () => {},
      interruptLesson: () => {},
      resumeLesson: () => {},
      popStackFrame: () => {},
      generateQuiz: () => {},
      focusQuizQuestion: () => {},
      openFsrsReview: () => {},
      revealFsrsCard: () => {},
      generateSimulation: () => {},
      spawnBoardSimulation: () => {},
      setSimulationParams: () => {},
      generateBriefing: () => {},
      stepperControl: () => {},
      setLLMModalOpen: () => {},
      openUploadModal: () => {},
      closeUploadModal: () => {},
      switchUserProfile: () => {},
      createUserProfile: () => {},
      enterTimeTravel: () => {},
      exitTimeTravel: () => {},
      deleteCourse: () => {},
      deleteDocument: () => {},
      removeCourseDoc: () => {},
      clearChatHistory: () => {},
      clearActiveSession: () => {},
      deleteUserProfile: () => {},
      resetUserProfile: () => {},
      deleteStudentSheet: () => {},
      deleteStudentScratchItem: () => {},
      clearBoardInk: () => {},
      overwriteBoardItem: () => {},
      restartLesson: () => {},
      deleteLLMKey: () => {},
    };

    const controller = createUIActionBusController({
      initialParams: {
        userId: "guest_01",
        language: "en",
        liveState,
        resolveLiveState: () => liveState,
        handlers,
      },
      deferCommitToExternalSync: true,
    });

    // Fire a multi-action burst targeting explicit course_id="c_explicit" without awaiting in between
    const p1 = controller.dispatchLocalAction({
      action_id: "burst_1",
      op: "set_depth_mode",
      params: { depth_mode: "express", course_id: "c_explicit" },
      autonomy_tier: "auto_undo",
      requires_confirmation: false,
      reversible: true,
      label: "Express",
      reason: "Burst",
    });
    const p2 = controller.dispatchLocalAction({
      action_id: "burst_2",
      op: "set_course_discipline",
      params: { category: "humanities_law", course_id: "c_explicit" },
      autonomy_tier: "auto_undo",
      requires_confirmation: false,
      reversible: true,
      label: "Law",
      reason: "Burst",
    });
    const p3 = controller.dispatchLocalAction({
      action_id: "burst_3",
      op: "set_course_project",
      params: { enabled: true, selection_mode: "custom", custom_title: "Case Study", course_id: "c_explicit" },
      autonomy_tier: "auto_undo",
      requires_confirmation: false,
      reversible: true,
      label: "Project",
      reason: "Burst",
    });
    await Promise.all([p1, p2, p3]);

    assert.deepEqual(timeline, [
      "start:setDepthMode:express:c_explicit",
      "end:setDepthMode:express:c_explicit",
      "start:setCourseDiscipline:humanities_law:c_explicit",
      "end:setCourseDiscipline:humanities_law:c_explicit",
      "start:setCourseProject:true:c_explicit",
      "end:setCourseProject:true:c_explicit",
    ]);

    // Active course global slots must NOT be overwritten/corrupted by cross-course forward mutations
    const midLive = controller.getLiveState();
    assert.equal(midLive.course_id, "c_active");
    assert.equal(midLive.depth_mode, "deep");
    assert.equal(midLive.discipline_category, "stem_theoretical");
    assert.equal(midLive.project_enabled, true);
    assert.equal(midLive.project_selection_mode, "custom");
    assert.equal(midLive.project_title, "Active Course Project");
    assert.equal(perCourseStore.c_explicit.depth_mode, "express");
    assert.equal(perCourseStore.c_explicit.discipline_category, "humanities_law");
    assert.equal(perCourseStore.c_explicit.project_enabled, true);

    // Burst undo in reverse order must serialize via awaited restoreUIUndoSnapshot and target c_explicit (NOT c_active)
    timeline.length = 0;
    await Promise.all([
      controller.undoLatest(),
      controller.undoLatest(),
      controller.undoLatest(),
    ]);

    assert.deepEqual(timeline, [
      "start:setCourseProject:false:c_explicit",
      "end:setCourseProject:false:c_explicit",
      "start:setCourseDiscipline:null:c_explicit",
      "end:setCourseDiscipline:null:c_explicit",
      "start:setDepthMode:deep:c_explicit",
      "end:setDepthMode:deep:c_explicit",
    ]);
    assert.equal(perCourseStore.c_explicit.depth_mode, "deep");
    assert.equal(perCourseStore.c_explicit.discipline_category, null);
    assert.equal(perCourseStore.c_explicit.project_enabled, false);

    // Active course global slots remain intact after cross-course Undo
    const afterUndoLive = controller.getLiveState();
    assert.equal(afterUndoLive.course_id, "c_active");
    assert.equal(afterUndoLive.depth_mode, "deep");
    assert.equal(afterUndoLive.discipline_category, "stem_theoretical");
    assert.equal(afterUndoLive.project_enabled, true);
    assert.equal(afterUndoLive.project_selection_mode, "custom");
    assert.equal(afterUndoLive.project_title, "Active Course Project");
  });

  it("targets explicit course_id on both forward dispatch and Undo from CourseHubGrid (liveState.course_id === '')", async () => {
    const calls: string[] = [];
    const liveState: UIActionLiveState = createDefaultUIActionLiveState({
      course_id: "",
      depth_mode: "deep",
      discipline_category: null,
      project_enabled: false,
      course_states: {
        c_explicit: {
          depth_mode: "express",
          discipline_category: "stem_theoretical",
          project_enabled: true,
          project_frozen: false,
          project_selection_mode: "suggested",
          project_suggestion_id: "sug_hub_1",
          project_title: "Hub Existing Project",
        },
      },
    });

    const handlers: UIActionHandlers = {
      setActiveOmniTab: () => {},
      setQuizSubMode: () => {},
      setDepthMode: async (mode, courseId) => {
        calls.push(`setDepthMode:${mode}:${courseId ?? "undefined"}`);
        assert.equal(courseId, "c_explicit");
      },
      setCourseDiscipline: async (cat, courseId) => {
        calls.push(`setCourseDiscipline:${cat ?? "null"}:${courseId ?? "undefined"}`);
        assert.equal(courseId, "c_explicit");
      },
      setCourseProject: async (opts) => {
        calls.push(
          `setCourseProject:${opts.enabled}:${opts.selectionMode ?? "none"}:${opts.suggestionId ?? ""}:${opts.courseId ?? "undefined"}`
        );
        assert.equal(opts.courseId, "c_explicit");
      },
      setStudioTheme: () => {},
      setLanguage: () => {},
      setStageLock: () => {},
      setIsTutorCollapsed: () => {},
      setIsTtsEnabled: () => {},
      setAmbientCopilotEnabled: () => {},
      openReader: () => {},
      closeReader: () => {},
      selectCourse: () => {},
      selectDocument: () => {},
      selectUnifiedSyllabus: () => {},
      selectSection: () => {},
      selectSubsection: () => {},
      setCourseViewMode: () => {},
      setCourseOutlineOpen: () => {},
      filterCourses: () => {},
      selectGraphNode: () => {},
      setGraphScope: () => {},
      markConceptsLearned: () => {},
      focusBoardItem: () => {},
      switchBoardSheet: () => {},
      createStudentSheet: () => {},
      addStudentScratchItem: () => {},
      setDrawingMode: () => {},
      submitBoardBlank: () => {},
      startLesson: () => {},
      interruptLesson: () => {},
      resumeLesson: () => {},
      popStackFrame: () => {},
      generateQuiz: () => {},
      focusQuizQuestion: () => {},
      openFsrsReview: () => {},
      revealFsrsCard: () => {},
      generateSimulation: () => {},
      spawnBoardSimulation: () => {},
      setSimulationParams: () => {},
      generateBriefing: () => {},
      stepperControl: () => {},
      setLLMModalOpen: () => {},
      openUploadModal: () => {},
      closeUploadModal: () => {},
      switchUserProfile: () => {},
      createUserProfile: () => {},
      enterTimeTravel: () => {},
      exitTimeTravel: () => {},
      deleteCourse: () => {},
      deleteDocument: () => {},
      removeCourseDoc: () => {},
      clearChatHistory: () => {},
      clearActiveSession: () => {},
      deleteUserProfile: () => {},
      resetUserProfile: () => {},
      deleteStudentSheet: () => {},
      deleteStudentScratchItem: () => {},
      clearBoardInk: () => {},
      overwriteBoardItem: () => {},
      restartLesson: () => {},
      deleteLLMKey: () => {},
    };

    const controller = createUIActionBusController({
      initialParams: {
        userId: "guest_01",
        language: "en",
        liveState,
        resolveLiveState: () => liveState,
        handlers,
      },
      deferCommitToExternalSync: true,
    });

    await controller.dispatchLocalAction({
      action_id: "hub_1",
      op: "set_depth_mode",
      params: { depth_mode: "deep", course_id: "c_explicit" },
      autonomy_tier: "auto_undo",
      requires_confirmation: false,
      reversible: true,
      label: "Deep",
      reason: "Hub test",
    });
    await controller.dispatchLocalAction({
      action_id: "hub_2",
      op: "set_course_discipline",
      params: { category: "humanities_law", course_id: "c_explicit" },
      autonomy_tier: "auto_undo",
      requires_confirmation: false,
      reversible: true,
      label: "Law",
      reason: "Hub test",
    });
    await controller.dispatchLocalAction({
      action_id: "hub_3",
      op: "set_course_project",
      params: { enabled: false, course_id: "c_explicit" },
      autonomy_tier: "auto_undo",
      requires_confirmation: false,
      reversible: true,
      label: "Freeze",
      reason: "Hub test",
    });

    assert.deepEqual(calls, [
      "setDepthMode:deep:c_explicit",
      "setCourseDiscipline:humanities_law:c_explicit",
      "setCourseProject:false:none::c_explicit",
    ]);

    calls.length = 0;
    await controller.undoLatest();
    await controller.undoLatest();
    await controller.undoLatest();

    assert.deepEqual(calls, [
      "setCourseProject:true:suggested:sug_hub_1:c_explicit",
      "setCourseDiscipline:stem_theoretical:c_explicit",
      "setDepthMode:express:c_explicit",
    ]);
    assert.equal(controller.getLiveState().course_id, "");
    assert.equal(controller.getLiveState().depth_mode, "deep");
    assert.equal(controller.getLiveState().discipline_category, null);
    assert.equal(controller.getLiveState().project_enabled, false);

    // Also verify CourseHubGrid with default liveState (without pre-populated course_states)
    calls.length = 0;
    const plainHubLiveState = createDefaultUIActionLiveState({ course_id: "" });
    const plainHubController = createUIActionBusController({
      initialParams: {
        userId: "guest_01",
        language: "en",
        liveState: plainHubLiveState,
        resolveLiveState: () => plainHubLiveState,
        handlers,
      },
      deferCommitToExternalSync: true,
    });
    await plainHubController.dispatchLocalAction({
      action_id: "plain_hub_1",
      op: "set_depth_mode",
      params: { depth_mode: "express", course_id: "c_explicit" },
      autonomy_tier: "auto_undo",
      requires_confirmation: false,
      reversible: true,
      label: "Express",
      reason: "Plain hub test",
    });
    await plainHubController.undoLatest();
    assert.deepEqual(calls, [
      "setDepthMode:express:c_explicit",
      "setDepthMode:deep:c_explicit",
    ]);
  });
});

describe("Stage 2 Poll Race Guard Helpers", () => {
  it("preserves newer depth_mode, discipline, and project while merging fresh bg_extraction status", () => {
    const currentCourse = makeCourse({
      course_id: "c_race",
      mode_state: {
        ...makeCourse({ course_id: "c_race" }).mode_state!,
        depth_mode: "express",
        discipline_override: "humanities_law",
        bg_extraction_status: "processing",
        bg_extraction_progress: 40,
        deep_ready: false,
      },
      project_state: {
        ...makeCourse({ course_id: "c_race" }).project_state!,
        enabled: true,
        selection_mode: "custom",
        workspace: {
          project_id: "p_new",
          course_id: "c_race",
          user_id: "guest_01",
          title: "New Custom Project",
          summary: "",
          discipline: "humanities_law",
          milestones: [],
          chapter_links: [],
          completion_percent: 0,
          created_at_ms: 1000,
          updated_at_ms: 3000,
        },
      },
    });

    // Stale poll started before user mutations: brings completed BG extraction, but stale deep/stem/none
    const stalePollMode: CourseModeState = {
      ...currentCourse.mode_state!,
      depth_mode: "deep",
      discipline_override: null,
      bg_extraction_status: "completed",
      bg_extraction_progress: 100,
      deep_ready: true,
    };
    const stalePollProject: CourseProjectState = {
      ...currentCourse.project_state!,
      enabled: false,
      selection_mode: "none",
      workspace: null,
    };

    const guarded = applyGuardedStage2CourseState(
      [currentCourse],
      "c_race",
      { mode_state: stalePollMode, project_state: stalePollProject },
      { preserveDepthMode: true, preserveDiscipline: true, preserveProject: true }
    );

    assert.equal(guarded[0].mode_state?.depth_mode, "express");
    assert.equal(guarded[0].mode_state?.discipline_override, "humanities_law");
    assert.equal(guarded[0].mode_state?.bg_extraction_status, "completed");
    assert.equal(guarded[0].mode_state?.bg_extraction_progress, 100);
    assert.equal(guarded[0].mode_state?.deep_ready, true);
    assert.equal(guarded[0].project_state?.enabled, true);
    assert.equal(guarded[0].project_state?.workspace?.title, "New Custom Project");

    const guardedList = guardCourseListStage2Fields(
      [{ ...currentCourse, mode_state: stalePollMode, project_state: stalePollProject }],
      [currentCourse],
      (_cid, field) => field === "mode" || field === "discipline" || field === "project"
    );
    assert.equal(guardedList[0].mode_state?.depth_mode, "express");
    assert.equal(guardedList[0].mode_state?.discipline_override, "humanities_law");
    assert.equal(guardedList[0].mode_state?.bg_extraction_status, "completed");
    assert.equal(guardedList[0].project_state?.enabled, true);
  });

  it("guards stale fetchCourseDetails against completed mutations and blocks setDepthMode", () => {
    const seqMap: Record<string, number> = {
      "c_details::mode": 1,
      "c_details::mode_inflight": 0,
      "c_details::discipline": 1,
      "c_details::discipline_inflight": 0,
      "c_details::project": 1,
      "c_details::project_inflight": 0,
    };
    const capturedSeqs = readStage2SeqSnapshot(seqMap, "c_details");

    // Simulate fast user mutations completing while fetchCourseDetails is still in-flight
    seqMap["c_details::mode"] = 2;
    seqMap["c_details::discipline"] = 2;
    seqMap["c_details::project"] = 2;

    const currentCourse = makeCourse({
      course_id: "c_details",
      title: "Old Title",
      documents: [{ doc_id: "doc_1.md", doc_name: "Doc 1" } as CourseWorkspaceItem["documents"][number]],
      mode_state: {
        ...makeCourse({ course_id: "c_details" }).mode_state!,
        depth_mode: "deep",
        discipline_override: "humanities_law",
        bg_extraction_status: "processing",
        bg_extraction_progress: 50,
        deep_ready: false,
      },
      project_state: {
        ...makeCourse({ course_id: "c_details" }).project_state!,
        enabled: true,
        selection_mode: "custom",
        workspace: {
          project_id: "p_custom",
          course_id: "c_details",
          user_id: "guest_01",
          title: "Constitutional Brief",
          summary: "",
          discipline: "humanities_law",
          milestones: [],
          chapter_links: [],
          completion_percent: 0,
          created_at_ms: 1000,
          updated_at_ms: 2000,
        },
      },
    });

    const staleCourseDetails: CourseWorkspaceItem = {
      ...currentCourse,
      title: "Updated Course Title",
      documents: [
        { doc_id: "doc_1.md", doc_name: "Doc 1" } as CourseWorkspaceItem["documents"][number],
        { doc_id: "doc_2.md", doc_name: "Doc 2" } as CourseWorkspaceItem["documents"][number],
      ],
      mode_state: {
        ...currentCourse.mode_state!,
        depth_mode: "express",
        discipline_override: null,
        bg_extraction_status: "completed",
        bg_extraction_progress: 100,
        deep_ready: true,
      },
      project_state: {
        ...currentCourse.project_state!,
        enabled: false,
        selection_mode: "none",
        workspace: null,
      },
    };

    const res = applyGuardedCourseDetailsResult(
      [currentCourse],
      staleCourseDetails,
      seqMap,
      capturedSeqs
    );

    assert.equal(res.guard.preserveDepthMode, true);
    assert.equal(res.guard.preserveDiscipline, true);
    assert.equal(res.guard.preserveProject, true);
    assert.equal(res.canSyncDepthMode, false);

    // Non-conflicting fields update while guarded Stage 2 fields are preserved
    assert.equal(res.nextCourses[0].title, "Updated Course Title");
    assert.equal(res.nextCourses[0].documents.length, 2);
    assert.equal(res.nextCourses[0].mode_state?.bg_extraction_status, "completed");
    assert.equal(res.nextCourses[0].mode_state?.bg_extraction_progress, 100);
    assert.equal(res.nextCourses[0].mode_state?.deep_ready, true);
    assert.equal(res.nextCourses[0].mode_state?.depth_mode, "deep");
    assert.equal(res.nextCourses[0].mode_state?.discipline_override, "humanities_law");
    assert.equal(res.nextCourses[0].project_state?.enabled, true);
    assert.equal(res.nextCourses[0].project_state?.workspace?.title, "Constitutional Brief");

    // When no mutation occurred since capturedSeqs, depthMode sync is permitted
    const freshSnap = readStage2SeqSnapshot(seqMap, "c_details");
    const unguarded = applyGuardedCourseDetailsResult(
      [currentCourse],
      staleCourseDetails,
      seqMap,
      freshSnap
    );
    assert.equal(unguarded.canSyncDepthMode, true);
    assert.equal(unguarded.nextCourses[0].mode_state?.depth_mode, "express");

    // When course is not yet in courses list, mergeGuardedCourseDetails prepends it
    const inserted = mergeGuardedCourseDetails([], staleCourseDetails, computeStage2MergeGuardFlags(seqMap, "c_details", capturedSeqs));
    assert.equal(inserted.length, 1);
    assert.equal(inserted[0].course_id, "c_details");
  });

  it("ignores stale fetchProjectSuggestions when project_inflight is set or projectSeq advanced", () => {
    const baseCourse = makeCourse({
      course_id: "c_sugg",
      project_state: {
        ...makeCourse({ course_id: "c_sugg" }).project_state!,
        enabled: true,
        selection_mode: "custom",
        suggestions: [],
        workspace: {
          project_id: "p_selected",
          course_id: "c_sugg",
          user_id: "guest_01",
          title: "Selected Custom Topic",
          summary: "",
          discipline: "stem_theoretical",
          milestones: [],
          chapter_links: [],
          completion_percent: 0,
          created_at_ms: 1000,
          updated_at_ms: 2000,
        },
      },
    });
    const staleSuggestionsProject: CourseProjectState = {
      ...baseCourse.project_state!,
      enabled: true,
      selection_mode: "none",
      workspace: null,
      suggestions: [
        {
          suggestion_id: "sug_late",
          title: "Late Suggestion",
          summary: "Should not overwrite selection",
          project_type: "analysis",
          discipline: "stem_theoretical",
          difficulty: "starter",
          deliverables: [],
          estimated_minutes: 30,
        },
      ],
    };

    // Case 1: projectSeq advanced while fetchProjectSuggestions was in-flight
    const seqMapAdvanced: Record<string, number> = {
      "c_sugg::project": 1,
      "c_sugg::project_inflight": 0,
    };
    const capturedBefore = readStage2SeqSnapshot(seqMapAdvanced, "c_sugg");
    seqMapAdvanced["c_sugg::project"] = 2;

    const afterSeqAdvance = applyGuardedProjectSuggestionsState(
      [baseCourse],
      "c_sugg",
      staleSuggestionsProject,
      seqMapAdvanced,
      capturedBefore
    );
    assert.equal(afterSeqAdvance[0].project_state?.selection_mode, "custom");
    assert.equal(afterSeqAdvance[0].project_state?.workspace?.title, "Selected Custom Topic");
    assert.equal(afterSeqAdvance[0].project_state?.suggestions.length, 0);

    // Case 2: project_inflight is active
    const seqMapInflight: Record<string, number> = {
      "c_sugg::project": 2,
      "c_sugg::project_inflight": 1,
    };
    const capturedDuring = readStage2SeqSnapshot(seqMapInflight, "c_sugg");
    const whileInflight = applyGuardedProjectSuggestionsState(
      [baseCourse],
      "c_sugg",
      staleSuggestionsProject,
      seqMapInflight,
      capturedDuring
    );
    assert.equal(whileInflight[0].project_state?.selection_mode, "custom");
    assert.equal(whileInflight[0].project_state?.workspace?.title, "Selected Custom Topic");

    // Case 3: No concurrent mutation -> suggestions merge cleanly
    seqMapInflight["c_sugg::project_inflight"] = 0;
    const whenIdle = applyGuardedProjectSuggestionsState(
      [baseCourse],
      "c_sugg",
      staleSuggestionsProject,
      seqMapInflight,
      capturedDuring
    );
    assert.equal(whenIdle[0].project_state?.suggestions.length, 1);
    assert.equal(whenIdle[0].project_state?.suggestions[0].suggestion_id, "sug_late");
  });
});

describe("Tier 5 Stage 2 Hardening: GAP-S2-04, GAP-S2-05, GAP-S2-06, GAP-S2-08b", () => {
  it("GAP-S2-04: deriveProjectSelectionUndoMeta & computeProjectActionPlan preserve prior suggested title across discipline switch", () => {
    const postSwitchState: CourseProjectState = {
      course_id: "c_switch",
      enabled: true,
      frozen: false,
      selection_mode: "suggested",
      recommend_no_project: false,
      recommend_no_project_reason: "",
      // Suggestions replaced after switching to humanities_law
      suggestions: [
        {
          suggestion_id: "sug_law_0",
          title: "Law Case Brief",
          summary: "New discipline suggestion",
          project_type: "report",
          discipline: "humanities_law",
          difficulty: "starter",
          deliverables: ["brief.md"],
          estimated_minutes: 45,
        },
      ],
      workspace: {
        project_id: "p_old_cs",
        course_id: "c_switch",
        user_id: "guest_01",
        title: "CS Graph Traversal Lab",
        summary: "Old CS project",
        discipline: "humanities_law",
        milestones: [],
        chapter_links: [],
        completion_percent: 0,
        created_at_ms: 1000,
        updated_at_ms: 2000,
      },
      chapter_links: [],
      updated_at_ms: 2000,
    };

    // With rememberedSuggestionId: retains exact old_sid
    const metaRemembered = deriveProjectSelectionUndoMeta(postSwitchState, "sug_cs_0");
    assert.equal(metaRemembered.project_suggestion_id, "sug_cs_0");
    assert.equal(metaRemembered.project_title, "CS Graph Traversal Lab");

    // Without rememberedSuggestionId (e.g., after reload): does NOT substitute sug_law_0!
    const metaReloaded = deriveProjectSelectionUndoMeta(postSwitchState);
    assert.equal(metaReloaded.project_suggestion_id, "");
    assert.equal(metaReloaded.project_title, "CS Graph Traversal Lab");

    // computeProjectActionPlan falls back to preserving prior title instead of picking sug_law_0
    const plan = computeProjectActionPlan(
      {
        enabled: true,
        selectionMode: "suggested",
        customTitle: "CS Graph Traversal Lab",
      },
      { ...postSwitchState, selection_mode: "none", enabled: false, workspace: null }
    );
    assert.deepEqual(plan, {
      kind: "select_custom",
      customTitle: "CS Graph Traversal Lab",
      customSummary: undefined,
    });
  });

  it("GAP-S2-05: chained select_course(course_B) + set_depth_mode without course_id preserves course_B sibling fields & Undo", async () => {
    const perCourse: Record<
      string,
      {
        depth_mode: "deep" | "express";
        discipline_category: DisciplineCategory | null;
        project_enabled: boolean;
        project_title: string;
      }
    > = {
      course_A: {
        depth_mode: "express",
        discipline_category: "humanities_law",
        project_enabled: false,
        project_title: "",
      },
      course_B: {
        depth_mode: "deep",
        discipline_category: "computer_science",
        project_enabled: true,
        project_title: "CS Compiler",
      },
    };
    const depthCalls: Array<{ mode: string; cid?: string }> = [];

    const liveState: UIActionLiveState = {
      ...createDefaultUIActionLiveState(),
      course_id: "course_A",
      depth_mode: "express",
      discipline_category: "humanities_law",
      project_enabled: false,
      project_frozen: false,
      project_selection_mode: "none",
      project_suggestion_id: "",
      project_title: "",
      course_states: {
        course_A: {
          depth_mode: "express",
          discipline_category: "humanities_law",
          project_enabled: false,
          project_frozen: false,
          project_selection_mode: "none",
          project_suggestion_id: "",
          project_title: "",
        },
        course_B: {
          depth_mode: "deep",
          discipline_category: "computer_science",
          project_enabled: true,
          project_frozen: false,
          project_selection_mode: "custom",
          project_suggestion_id: "",
          project_title: "CS Compiler",
        },
      },
    };

    const handlers: UIActionHandlers = {
      setActiveOmniTab: () => {},
      setQuizSubMode: () => {},
      setDepthMode: async (mode, cid) => {
        depthCalls.push({ mode, cid });
        const target = cid || liveState.course_id;
        perCourse[target].depth_mode = mode;
      },
      setCourseDiscipline: async (cat, cid) => {
        const target = cid || liveState.course_id;
        perCourse[target].discipline_category = cat;
      },
      setCourseProject: () => {},
      setStudioTheme: () => {},
      setLanguage: () => {},
      setStageLock: () => {},
      setIsTutorCollapsed: () => {},
      setIsTtsEnabled: () => {},
      setAmbientCopilotEnabled: () => {},
      openReader: () => {},
      closeReader: () => {},
      selectCourse: () => {},
      selectDocument: () => {},
      selectUnifiedSyllabus: () => {},
      selectSection: () => {},
      selectSubsection: () => {},
      setCourseViewMode: () => {},
      setCourseOutlineOpen: () => {},
      filterCourses: () => {},
      selectGraphNode: () => {},
      setGraphScope: () => {},
      markConceptsLearned: () => {},
      focusBoardItem: () => {},
      switchBoardSheet: () => {},
      createStudentSheet: () => {},
      addStudentScratchItem: () => {},
      setDrawingMode: () => {},
      submitBoardBlank: () => {},
      startLesson: () => {},
      interruptLesson: () => {},
      resumeLesson: () => {},
      popStackFrame: () => {},
      generateQuiz: () => {},
      focusQuizQuestion: () => {},
      openFsrsReview: () => {},
      revealFsrsCard: () => {},
      generateSimulation: () => {},
      spawnBoardSimulation: () => {},
      setSimulationParams: () => {},
      generateBriefing: () => {},
      stepperControl: () => {},
      setLLMModalOpen: () => {},
      openUploadModal: () => {},
      closeUploadModal: () => {},
      switchUserProfile: () => {},
      createUserProfile: () => {},
      enterTimeTravel: () => {},
      exitTimeTravel: () => {},
      deleteCourse: () => {},
      deleteDocument: () => {},
      removeCourseDoc: () => {},
      clearChatHistory: () => {},
      clearActiveSession: () => {},
      deleteUserProfile: () => {},
      resetUserProfile: () => {},
      deleteStudentSheet: () => {},
      deleteStudentScratchItem: () => {},
      clearBoardInk: () => {},
      overwriteBoardItem: () => {},
      restartLesson: () => {},
      deleteLLMKey: () => {},
    };

    const ctrl = createUIActionBusController({
      initialParams: {
        userId: "guest_01",
        liveState,
        resolveLiveState: () => liveState,
        handlers,
      },
      deferCommitToExternalSync: true,
    });

    await Promise.all([
      ctrl.dispatchLocalAction({
        action_id: "ch_1",
        op: "select_course",
        params: { course_id: "course_B" },
      }),
      ctrl.dispatchLocalAction({
        action_id: "ch_2",
        op: "set_depth_mode",
        params: { depth_mode: "express" },
      }),
    ]);

    const afterBurst = ctrl.getLiveState();
    assert.equal(afterBurst.course_id, "course_B");
    assert.equal(afterBurst.depth_mode, "express");
    assert.equal(afterBurst.discipline_category, "computer_science");
    assert.equal(afterBurst.project_enabled, true);
    assert.equal(afterBurst.project_title, "CS Compiler");
    assert.equal(afterBurst.course_states?.course_B.discipline_category, "computer_science");
    assert.equal(afterBurst.course_states?.course_B.project_title, "CS Compiler");
    assert.deepEqual(depthCalls, [{ mode: "express", cid: "course_B" }]);

    // Undo set_depth_mode -> restores course_B back to "deep" without touching course_A
    await ctrl.undoLatest();
    assert.equal(perCourse.course_B.depth_mode, "deep");
    assert.equal(perCourse.course_A.depth_mode, "express");
    assert.equal(ctrl.getLiveState().depth_mode, "deep");
    assert.equal(ctrl.getLiveState().discipline_category, "computer_science");

    // Undo select_course -> returns to course_A without calling setDepthMode on course_A
    await ctrl.undoLatest();
    assert.equal(ctrl.getLiveState().course_id, "course_A");
    assert.equal(ctrl.getLiveState().depth_mode, "express");
    assert.equal(ctrl.getLiveState().discipline_category, "humanities_law");
    assert.deepEqual(depthCalls, [
      { mode: "express", cid: "course_B" },
      { mode: "deep", cid: "course_B" },
    ]);
  });
});
