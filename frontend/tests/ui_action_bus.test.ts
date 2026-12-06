import { describe, it } from "node:test";
import assert from "node:assert/strict";

import {
  UI_ACTION_DYNAMIC_OVERWRITE_OPS,
  UI_ACTION_TIER1_OPS,
  UI_ACTION_TIER2_OPS,
  UI_AUTONOMY_TIERS,
} from "../src/types/uiActions.ts";
import type { UIActionOp, UIActionPayload } from "../src/types/uiActions.ts";
import {
  ALL_UI_ACTION_OPS,
  BACKEND_MUTATING_TIER2_OP_SET,
  CLIENT_OWNED_TIER2_OP_SET,
  DYNAMIC_OVERWRITE_OP_SET,
  TIER1_OP_SET,
  TIER2_OP_SET,
  captureUIUndoSnapshot,
  createAsyncEpochGuard,
  createDefaultUIActionLiveState,
  createUIActionCommandRegistry,
  dispatchUIAction,
  evaluateUIActionPolicy,
  normalizeClientUIAction,
  restoreUIUndoSnapshot,
  type UIActionHandlers,
  type UIActionLiveState,
} from "../src/services/uiActionDispatcher.ts";
import { createUIActionBusController } from "../src/hooks/useUIActionBus.ts";

interface RecordedCall {
  name: string;
  args: unknown[];
}

function createSpyHandlers(
  liveState: UIActionLiveState
): { handlers: UIActionHandlers; calls: RecordedCall[] } {
  const calls: RecordedCall[] = [];
  const rec =
    (name: string, impl?: (...args: any[]) => unknown) =>
    (...args: any[]): any => {
      calls.push({ name, args });
      return impl ? impl(...args) : undefined;
    };

  const handlers: UIActionHandlers = {
    setActiveOmniTab: rec("setActiveOmniTab"),
    setQuizSubMode: rec("setQuizSubMode"),
    setDepthMode: rec("setDepthMode"),
    setCourseDiscipline: rec("setCourseDiscipline"),
    setCourseProject: rec("setCourseProject"),
    setStudioTheme: rec("setStudioTheme"),
    setLanguage: rec("setLanguage"),
    setStageLock: rec("setStageLock"),
    setIsTutorCollapsed: rec("setIsTutorCollapsed"),
    setIsTtsEnabled: rec("setIsTtsEnabled"),
    setAmbientCopilotEnabled: rec("setAmbientCopilotEnabled"),
    openReader: rec("openReader"),
    closeReader: rec("closeReader"),
    selectCourse: rec("selectCourse"),
    selectDocument: rec("selectDocument"),
    selectUnifiedSyllabus: rec("selectUnifiedSyllabus"),
    selectSection: rec("selectSection"),
    selectSubsection: rec("selectSubsection"),
    setCourseViewMode: rec("setCourseViewMode"),
    setCourseOutlineOpen: rec("setCourseOutlineOpen"),
    filterCourses: rec("filterCourses"),
    selectGraphNode: rec("selectGraphNode"),
    setGraphScope: rec("setGraphScope"),
    markConceptsLearned: rec("markConceptsLearned"),
    focusBoardItem: rec("focusBoardItem"),
    switchBoardSheet: rec("switchBoardSheet"),
    createStudentSheet: rec("createStudentSheet", () => {
      const id = `stu_sheet_${calls.length}`;
      return id;
    }),
    addStudentScratchItem: rec("addStudentScratchItem", () => {
      return `stu_step_${calls.length}`;
    }),
    setDrawingMode: rec("setDrawingMode"),
    submitBoardBlank: rec("submitBoardBlank"),
    startLesson: rec("startLesson"),
    interruptLesson: rec("interruptLesson"),
    resumeLesson: rec("resumeLesson"),
    popStackFrame: rec("popStackFrame"),
    generateQuiz: rec("generateQuiz"),
    focusQuizQuestion: rec("focusQuizQuestion"),
    openFsrsReview: rec("openFsrsReview"),
    revealFsrsCard: rec("revealFsrsCard"),
    generateSimulation: rec("generateSimulation"),
    spawnBoardSimulation: rec("spawnBoardSimulation"),
    setSimulationParams: rec("setSimulationParams"),
    generateBriefing: rec("generateBriefing"),
    stepperControl: rec("stepperControl"),
    setLLMModalOpen: rec("setLLMModalOpen"),
    openUploadModal: rec("openUploadModal"),
    closeUploadModal: rec("closeUploadModal"),
    switchUserProfile: rec("switchUserProfile"),
    createUserProfile: rec("createUserProfile"),
    enterTimeTravel: rec("enterTimeTravel"),
    exitTimeTravel: rec("exitTimeTravel"),
    deleteCourse: rec("deleteCourse"),
    deleteDocument: rec("deleteDocument"),
    removeCourseDoc: rec("removeCourseDoc"),
    clearChatHistory: rec("clearChatHistory"),
    clearActiveSession: rec("clearActiveSession"),
    deleteUserProfile: rec("deleteUserProfile"),
    resetUserProfile: rec("resetUserProfile"),
    deleteStudentSheet: rec("deleteStudentSheet"),
    deleteStudentScratchItem: rec("deleteStudentScratchItem"),
    clearBoardInk: rec("clearBoardInk"),
    overwriteBoardItem: rec("overwriteBoardItem"),
    restartLesson: rec("restartLesson"),
    deleteLLMKey: rec("deleteLLMKey"),
    restoreBoardState: rec("restoreBoardState"),
    restoreQuizState: rec("restoreQuizState"),
    restoreSimulationState: rec("restoreSimulationState"),
    restoreBriefingState: rec("restoreBriefingState"),
    restoreActiveSession: rec("restoreActiveSession"),
    restoreGraphAndSections: rec("restoreGraphAndSections"),
    restoreCourseSearchQuery: rec("restoreCourseSearchQuery"),
    focusProjectMilestone: rec("focusProjectMilestone"),
    pinProjectBuildingBlock: rec("pinProjectBuildingBlock"),
    highlightProjectCriterion: rec("highlightProjectCriterion"),
    setHubViewMode: rec("setHubViewMode"),
    restoreProjectBuildingBlocks: rec("restoreProjectBuildingBlocks"),
    restoreProjectStudioActionState: rec("restoreProjectStudioActionState"),
  };

  void liveState;
  return { handlers, calls };
}

function makeAction(
  op: UIActionOp,
  params: Record<string, unknown> = {},
  overrides: Partial<UIActionPayload> = {}
): UIActionPayload {
  const isTier2 = TIER2_OP_SET.has(op);
  return {
    action_id: `uia_test_${op}_${Math.random().toString(36).slice(2, 6)}`,
    op,
    params,
    autonomy_tier: isTier2
      ? UI_AUTONOMY_TIERS.CONFIRM_REQUIRED
      : UI_AUTONOMY_TIERS.AUTO_UNDO,
    requires_confirmation: isTier2,
    reversible: !isTier2,
    label: `Test ${op}`,
    reason: `Testing ${op}`,
    ...overrides,
  };
}

describe("uiActionDispatcher catalog & registry completeness", () => {
  it("contains exact 54 Tier-1 + 13 Tier-2 = 67 unique ops with exhaustive command registry", async () => {
    assert.equal(UI_ACTION_TIER1_OPS.length, 54);
    assert.equal(UI_ACTION_TIER2_OPS.length, 13);
    assert.equal(UI_ACTION_DYNAMIC_OVERWRITE_OPS.length, 4);

    assert.equal(TIER1_OP_SET.size, 54);
    assert.equal(TIER2_OP_SET.size, 13);
    assert.equal(DYNAMIC_OVERWRITE_OP_SET.size, 4);
    assert.equal(BACKEND_MUTATING_TIER2_OP_SET.size, 9);
    assert.equal(CLIENT_OWNED_TIER2_OP_SET.size, 4);
    assert.equal(ALL_UI_ACTION_OPS.size, 67);

    for (const op of TIER2_OP_SET) {
      assert.equal(TIER1_OP_SET.has(op), false);
    }

    const liveState = createDefaultUIActionLiveState({
      course_id: "course_1",
      document_name: "linalg.pdf",
      section_name: "Eigenvalues",
      active_sheet_id: "sheet_1",
      board_state: {
        active_sheet_id: "sheet_1",
        sheets: [
          {
            sheet_id: "sheet_1",
            title: "Sheet 1",
            sheet_kind: "teacher",
            items: [
              { op: "write_eq", id: "eq_1", latex: "Ax=\\lambda x" },
              { op: "fill_blank", id: "blank_1", prompt_latex: "det(A-\\lambda I)=?" },
            ],
          },
          {
            sheet_id: "stu_sheet_1",
            title: "My Pad",
            sheet_kind: "student",
            items: [{ op: "note", id: "stu_1", text: "Step 1" }],
          },
        ],
      },
      simulation: {
        simulation_id: "sim_1",
        title: "Eigen Sim",
        html_code: "<div></div>",
      },
      quiz_questions: [
        {
          question: "Q1?",
          options: ["A", "B"],
          answer_idx: 0,
          explanation: "Because A",
        },
      ],
    });
    const { handlers, calls } = createSpyHandlers(liveState);
    const registry = createUIActionCommandRegistry(handlers);

    assert.equal(Object.keys(registry).length, 67);

    const sampleParams: Partial<Record<UIActionOp, Record<string, unknown>>> = {
      switch_omni_tab: { tab: "graph" },
      switch_quiz_submode: { sub_mode: "fsrs" },
      set_depth_mode: { depth_mode: "express" },
      set_course_discipline: { category: "computer_science", course_id: "course_1" },
      set_course_project: {
        enabled: true,
        selection_mode: "suggested",
        suggestion_id: "sug_1",
        course_id: "course_1",
      },
      set_studio_theme: { theme: "dark" },
      set_language: { language: "en" },
      set_stage_lock: { stage_lock: "board" },
      open_reader: { mode: "pdf", page_number: 3 },
      reader_navigate: { mode: "markdown", highlight_text: "Eigenvalue" },
      select_course: { course_id: "course_1" },
      select_document: { file_name: "linalg.pdf" },
      select_section: { section: "Eigenvalues" },
      select_subsection: { section: "Eigenvalues", subsection_idx: 1 },
      switch_course_view: { mode: "course" },
      filter_courses: { query: "linear" },
      select_graph_node: { node_id: "Eigenvalue" },
      set_graph_scope: { scope: "all" },
      mark_concepts_learned: { concept_ids: ["Eigenvalue"] },
      focus_board_item: { item_id: "eq_1" },
      switch_board_sheet: { sheet_id: "stu_sheet_1" },
      create_student_sheet: { title: "Scratch 2" },
      add_student_scratch_item: { text: "lambda = 2" },
      submit_board_blank: { answer: "0", blank_id: "blank_1" },
      focus_quiz_question: { question_idx: 0 },
      reveal_fsrs_card: { concept_id: "c1" },
      set_simulation_params: { values: { k: 2 } },
      stepper_control: { command: "next" },
      open_upload_modal: { mode: "add_to_course", course_id: "course_1" },
      switch_user_profile: { user_id: "u2" },
      create_user_profile: { display_name: "Alex" },
      delete_course: { course_id: "course_1" },
      delete_document: { file_name: "linalg.pdf" },
      remove_course_doc: { doc_id: "linalg.pdf", course_id: "course_1" },
      clear_chat_history: { scope: "section" },
      clear_active_session: { file_name: "linalg.pdf", section_name: "Eigenvalues" },
      delete_user_profile: { user_id: "u2" },
      reset_user_profile: { user_id: "u2" },
      delete_student_sheet: { sheet_id: "stu_sheet_1" },
      delete_student_scratch_item: { item_id: "stu_1", sheet_id: "stu_sheet_1" },
      clear_board_ink: { sheet_id: "sheet_1" },
      overwrite_board_item: { item_id: "eq_1", latex: "Av=\\lambda v" },
      delete_llm_key: { provider: "gemini", key_id: "k1" },
      focus_project_milestone: { milestone_id: "ms_1", switch_tab: true },
      pin_project_building_block: {
        milestone_id: "ms_1",
        kind: "formula",
        title: "GD Update",
        content: "Step rule",
        latex: "x_{t+1}=x_t-\\eta g_t",
      },
      highlight_project_criterion: {
        milestone_id: "ms_1",
        criterion_index: 0,
        criterion_text: "Show convergence",
        socratic_question: "Why must eta be bounded by 2/L?",
      },
    };

    for (const op of ALL_UI_ACTION_OPS) {
      const beforeCount = calls.length;
      await dispatchUIAction(
        makeAction(op, sampleParams[op] || {}),
        handlers,
        liveState
      );
      assert.ok(
        calls.length > beforeCount,
        `Expected handler call for op "${op}"`
      );
    }
  });
});

describe("evaluateUIActionPolicy & normalizeClientUIAction", () => {
  it("rejects malformed or unknown ops and forces Tier-2 ops to confirm_required even when spoofed", () => {
    assert.equal(normalizeClientUIAction(null), null);
    assert.equal(normalizeClientUIAction({}), null);
    assert.equal(normalizeClientUIAction({ op: "unknown_op" }), null);

    const liveState = createDefaultUIActionLiveState();
    for (const op of TIER2_OP_SET) {
      const normalized = normalizeClientUIAction({
        op,
        params: {},
        autonomy_tier: "auto_undo",
        requires_confirmation: false,
        reversible: true,
      });
      assert.ok(normalized);
      assert.equal(normalized.autonomy_tier, UI_AUTONOMY_TIERS.CONFIRM_REQUIRED);
      assert.equal(normalized.requires_confirmation, true);
      assert.equal(normalized.reversible, false);

      const spoofedAction = makeAction(op, {}, {
        autonomy_tier: UI_AUTONOMY_TIERS.AUTO_UNDO,
        requires_confirmation: false,
        reversible: true,
      });
      const decision = evaluateUIActionPolicy(spoofedAction, liveState, "vi");
      assert.equal(decision.effectiveTier, UI_AUTONOMY_TIERS.CONFIRM_REQUIRED);
      assert.equal(decision.requiresConfirmation, true);
      assert.equal(decision.reversible, false);
    }
  });

  it("enforces dynamic overwrite escalation (positive + negative) for all 4 designated ops", () => {
    // 1. start_lesson
    const idleState = createDefaultUIActionLiveState();
    assert.equal(
      evaluateUIActionPolicy(makeAction("start_lesson"), idleState).requiresConfirmation,
      false
    );
    const activeLessonState = createDefaultUIActionLiveState({
      active_session: {
        file: "linalg.pdf",
        section: "Eigenvalues",
        status: "WAITING_SOCRATIC",
        current_step_idx: 2,
        total_steps: 5,
        pending_question: "Why?",
      },
    });
    const startEsc = evaluateUIActionPolicy(
      makeAction("start_lesson"),
      activeLessonState
    );
    assert.equal(startEsc.requiresConfirmation, true);
    assert.equal(startEsc.escalatedByOverwrite, true);

    // 2. generate_quiz
    const ungradedAnswered = createDefaultUIActionLiveState({
      quiz_answers: { "0": 1 },
      quiz_answered_count: 1,
      grading_result: null,
    });
    const quizEsc = evaluateUIActionPolicy(
      makeAction("generate_quiz"),
      ungradedAnswered
    );
    assert.equal(quizEsc.requiresConfirmation, true);
    assert.equal(quizEsc.escalatedByOverwrite, true);

    const gradedQuiz = createDefaultUIActionLiveState({
      quiz_answers: { "0": 1 },
      quiz_answered_count: 1,
      grading_result: {
        score: 1,
        correct: 1,
        total: 1,
        details: [],
        weak_concepts: [],
        remediation_instruction: "",
        feedback: "Good",
      },
    });
    assert.equal(
      evaluateUIActionPolicy(makeAction("generate_quiz"), gradedQuiz).requiresConfirmation,
      false
    );

    // 3. generate_simulation
    const simClean = createDefaultUIActionLiveState({
      simulation: { simulation_id: "sim_1", title: "Sim", html_code: "<div/>" },
      simulation_params: {},
    });
    assert.equal(
      evaluateUIActionPolicy(makeAction("generate_simulation"), simClean).requiresConfirmation,
      false
    );
    const simDirty = createDefaultUIActionLiveState({
      simulation: { simulation_id: "sim_1", title: "Sim", html_code: "<div/>" },
      simulation_params: { alpha: 0.75 },
    });
    const simEsc = evaluateUIActionPolicy(
      makeAction("generate_simulation"),
      simDirty
    );
    assert.equal(simEsc.requiresConfirmation, true);
    assert.equal(simEsc.escalatedByOverwrite, true);

    // 4. submit_board_blank
    const blankEmptyState = createDefaultUIActionLiveState({
      board_state: {
        active_sheet_id: "sheet_1",
        sheets: [
          {
            sheet_id: "sheet_1",
            title: "Sheet 1",
            items: [{ op: "fill_blank", id: "b1", filled_value: "" }],
          },
        ],
      },
    });
    assert.equal(
      evaluateUIActionPolicy(
        makeAction("submit_board_blank", { blank_id: "b1", answer: "5" }),
        blankEmptyState
      ).requiresConfirmation,
      false
    );
    const blankFilledState = createDefaultUIActionLiveState({
      board_state: {
        active_sheet_id: "sheet_1",
        sheets: [
          {
            sheet_id: "sheet_1",
            title: "Sheet 1",
            items: [{ op: "fill_blank", id: "b1", filled_value: "3" }],
          },
        ],
      },
    });
    const blankEsc = evaluateUIActionPolicy(
      makeAction("submit_board_blank", { blank_id: "b1", answer: "5" }),
      blankFilledState
    );
    assert.equal(blankEsc.requiresConfirmation, true);
    assert.equal(blankEsc.escalatedByOverwrite, true);

    // Explicit params.would_overwrite always escalates
    assert.equal(
      evaluateUIActionPolicy(
        makeAction("generate_quiz", { would_overwrite: true }),
        idleState
      ).requiresConfirmation,
      true
    );
  });
});

describe("Sequential chained dispatch, progressive UIUndoSnapshot & 1-tap Undo", () => {
  it("captures progressive snapshots across chained actions and restores exact prior states in reverse order", async () => {
    const liveState = createDefaultUIActionLiveState({
      studio_theme: "swiss",
      active_omni_tab: "scratchpad",
      depth_mode: "deep",
      language: "vi",
    });
    const { handlers } = createSpyHandlers(liveState);

    const actions = [
      makeAction("set_studio_theme", { theme: "dark" }),
      makeAction("switch_omni_tab", { tab: "graph" }),
      makeAction("set_depth_mode", { depth_mode: "express" }),
      makeAction("set_language", { language: "en" }),
    ];

    const snapshots = [];
    for (const act of actions) {
      snapshots.push(captureUIUndoSnapshot(act, liveState));
      await dispatchUIAction(act, handlers, liveState);
    }

    assert.equal(liveState.studio_theme, "dark");
    assert.equal(liveState.active_omni_tab, "graph");
    assert.equal(liveState.depth_mode, "express");
    assert.equal(liveState.language, "en");

    // Undo 4: language back to vi
    restoreUIUndoSnapshot(snapshots.pop()!, handlers, liveState);
    assert.equal(liveState.language, "vi");
    assert.equal(liveState.depth_mode, "express");

    // Undo 3: depth_mode back to deep
    restoreUIUndoSnapshot(snapshots.pop()!, handlers, liveState);
    assert.equal(liveState.depth_mode, "deep");
    assert.equal(liveState.active_omni_tab, "graph");

    // Undo 2: active_omni_tab back to scratchpad
    restoreUIUndoSnapshot(snapshots.pop()!, handlers, liveState);
    assert.equal(liveState.active_omni_tab, "scratchpad");
    assert.equal(liveState.studio_theme, "dark");

    // Undo 1: studio_theme back to swiss
    restoreUIUndoSnapshot(snapshots.pop()!, handlers, liveState);
    assert.equal(liveState.studio_theme, "swiss");
  });

  it("restores reader state (open/navigate/close), graph node/scope, board deep-clone, quiz/FSRS, simulation params, modals & time-travel", async () => {
    const liveState = createDefaultUIActionLiveState({
      active_omni_tab: "quiz",
      quiz_sub_mode: "quiz",
      graph_data: {
        file_name: "linalg.pdf",
        nodes: [
          { id: "n_eigen", label: "Trị riêng", canonical_name: "Eigenvalue", learned: false },
          { id: "n_det", label: "Định thức", canonical_name: "Determinant", learned: true },
        ],
        edges: [],
      },
      simulation: {
        simulation_id: "sim_1",
        title: "Sim",
        html_code: "<div/>",
      },
      simulation_params: { k: 1 },
      widget_state: { sim_1: { k: 1 } },
      quiz_questions: [
        { question: "Q1", options: ["A", "B"], answer_idx: 0, explanation: "E1" },
        { question: "Q2", options: ["C", "D"], answer_idx: 1, explanation: "E2" },
      ],
    });
    const { handlers, calls } = createSpyHandlers(liveState);

    // Reader open -> navigate -> undo -> undo closes reader
    const sOpenReader = captureUIUndoSnapshot(makeAction("open_reader"), liveState);
    await dispatchUIAction(
      makeAction("open_reader", { mode: "pdf", page_number: 2, zoom_pct: 100 }),
      handlers,
      liveState
    );
    assert.equal(liveState.reader.is_open, true);
    assert.equal(liveState.reader.page_number, 2);

    const sNavReader = captureUIUndoSnapshot(makeAction("reader_navigate"), liveState);
    await dispatchUIAction(
      makeAction("reader_navigate", {
        mode: "markdown",
        page_number: 5,
        highlight_text: "characteristic polynomial",
        highlight_box: [10, 20, 200, 400],
        zoom_pct: 125,
        source_filter: "linalg.pdf",
      }),
      handlers,
      liveState
    );
    assert.equal(liveState.reader.mode, "markdown");
    assert.equal(liveState.reader.page_number, 5);
    assert.equal(liveState.reader.zoom_pct, 125);
    assert.deepEqual(liveState.reader.highlight_box, [10, 20, 200, 400]);

    restoreUIUndoSnapshot(sNavReader, handlers, liveState);
    assert.equal(liveState.reader.is_open, true);
    assert.equal(liveState.reader.mode, "pdf");
    assert.equal(liveState.reader.page_number, 2);

    restoreUIUndoSnapshot(sOpenReader, handlers, liveState);
    assert.equal(liveState.reader.is_open, false);

    // Graph node resolution by canonical_name + scope + undo back to quiz tab
    const sGraph = captureUIUndoSnapshot(makeAction("select_graph_node"), liveState);
    await dispatchUIAction(
      makeAction("select_graph_node", { node_id: "Eigenvalue" }),
      handlers,
      liveState
    );
    assert.equal(liveState.selected_graph_node_id, "n_eigen");
    assert.equal(liveState.active_omni_tab, "graph");

    const sScope = captureUIUndoSnapshot(makeAction("set_graph_scope"), liveState);
    await dispatchUIAction(
      makeAction("set_graph_scope", { scope: "all" }),
      handlers,
      liveState
    );
    assert.equal(liveState.graph_scope, "all");
    restoreUIUndoSnapshot(sScope, handlers, liveState);
    assert.equal(liveState.graph_scope, "section");
    restoreUIUndoSnapshot(sGraph, handlers, liveState);
    assert.equal(liveState.selected_graph_node_id, "");
    assert.equal(liveState.active_omni_tab, "quiz");

    // Board deep-clone isolation & drawing mode
    const sSheet = captureUIUndoSnapshot(makeAction("create_student_sheet"), liveState);
    await dispatchUIAction(
      makeAction("create_student_sheet", { title: "Pad A" }),
      handlers,
      liveState
    );
    const createdSheetId = liveState.active_sheet_id;
    assert.equal(liveState.board_state.sheets.length, 2);

    const sItem = captureUIUndoSnapshot(makeAction("add_student_scratch_item"), liveState);
    await dispatchUIAction(
      makeAction("add_student_scratch_item", { text: "det(A)=0" }),
      handlers,
      liveState
    );
    assert.equal(liveState.board_state.sheets[1].items.length, 1);

    const sDraw = captureUIUndoSnapshot(makeAction("toggle_drawing_mode"), liveState);
    await dispatchUIAction(
      makeAction("toggle_drawing_mode", { enabled: true }),
      handlers,
      liveState
    );
    assert.equal(liveState.drawing_mode, true);

    restoreUIUndoSnapshot(sDraw, handlers, liveState);
    assert.equal(liveState.drawing_mode, false);
    restoreUIUndoSnapshot(sItem, handlers, liveState);
    assert.equal(liveState.board_state.sheets.length, 2);
    assert.equal(liveState.board_state.sheets[1].items.length, 0);
    assert.equal(liveState.active_sheet_id, createdSheetId);
    restoreUIUndoSnapshot(sSheet, handlers, liveState);
    assert.equal(liveState.board_state.sheets.length, 1);
    assert.equal(liveState.active_sheet_id, "sheet_1");

    // Simulation params, quiz question, FSRS reveal, modals & time-travel
    const sSim = captureUIUndoSnapshot(makeAction("set_simulation_params"), liveState);
    await dispatchUIAction(
      makeAction("set_simulation_params", { values: { k: 4.5 } }),
      handlers,
      liveState
    );
    assert.equal(liveState.simulation_params.k, 4.5);
    restoreUIUndoSnapshot(sSim, handlers, liveState);
    assert.equal(liveState.simulation_params.k, 1);

    const sQuizIdx = captureUIUndoSnapshot(makeAction("focus_quiz_question"), liveState);
    await dispatchUIAction(
      makeAction("focus_quiz_question", { question_idx: 1 }),
      handlers,
      liveState
    );
    assert.equal(liveState.current_question_idx, 1);
    restoreUIUndoSnapshot(sQuizIdx, handlers, liveState);
    assert.equal(liveState.current_question_idx, 0);

    const sFsrs = captureUIUndoSnapshot(makeAction("reveal_fsrs_card"), liveState);
    await dispatchUIAction(
      makeAction("reveal_fsrs_card", { concept_id: "c_eigen" }),
      handlers,
      liveState
    );
    assert.equal(liveState.revealed_fsrs_concept_id, "c_eigen");
    restoreUIUndoSnapshot(sFsrs, handlers, liveState);
    assert.equal(liveState.revealed_fsrs_concept_id, null);

    const sModal = captureUIUndoSnapshot(makeAction("open_llm_settings"), liveState);
    await dispatchUIAction(
      makeAction("open_llm_settings", { open: true }),
      handlers,
      liveState
    );
    assert.equal(liveState.is_llm_modal_open, true);
    restoreUIUndoSnapshot(sModal, handlers, liveState);
    assert.equal(liveState.is_llm_modal_open, false);

    const sTt = captureUIUndoSnapshot(makeAction("enter_time_travel"), liveState);
    await dispatchUIAction(makeAction("enter_time_travel"), handlers, liveState);
    assert.ok(liveState.time_travel_snapshot);
    restoreUIUndoSnapshot(sTt, handlers, liveState);
    assert.equal(liveState.time_travel_snapshot, null);

    assert.ok(calls.length > 0);
  });
});

describe("Async epoch guard & Tier-2 backend/client execution split", () => {
  it("invalidates slow async UI responses when undo runs before completion", async () => {
    const liveState = createDefaultUIActionLiveState({
      document_name: "linalg.pdf",
      section_name: "Eigenvalues",
    });
    const epochGuard = createAsyncEpochGuard(0);
    let capturedIsEpochCurrent: (() => boolean) | undefined;

    const { handlers } = createSpyHandlers(liveState);
    handlers.generateQuiz = async (_sec, isEpochCurrent) => {
      capturedIsEpochCurrent = isEpochCurrent;
    };

    const act = makeAction("generate_quiz");
    const snap = captureUIUndoSnapshot(act, liveState);
    await dispatchUIAction(act, handlers, liveState, { epochGuard });

    assert.ok(capturedIsEpochCurrent);
    assert.equal(capturedIsEpochCurrent(), true);

    // User clicks Undo while async quiz request is still in-flight
    restoreUIUndoSnapshot(snap, handlers, liveState, epochGuard);
    assert.equal(capturedIsEpochCurrent(), false);
  });

  it("propagates backendAlreadyExecuted flag accurately for server-mutating vs client-owned Tier-2 ops", async () => {
    const liveState = createDefaultUIActionLiveState({
      course_id: "c1",
      document_name: "doc.pdf",
      section_name: "Sec 1",
    });
    const { handlers, calls } = createSpyHandlers(liveState);

    await dispatchUIAction(
      makeAction("clear_chat_history", { scope: "section" }),
      handlers,
      liveState,
      { backendAlreadyExecuted: true }
    );
    const clearCall = calls.find((c) => c.name === "clearChatHistory");
    assert.ok(clearCall);
    assert.deepEqual(clearCall.args[1], { backendAlreadyExecuted: true });

    await dispatchUIAction(
      makeAction("clear_board_ink", { sheet_id: "sheet_1" }),
      handlers,
      liveState,
      { backendAlreadyExecuted: false }
    );
    const inkCall = calls.find((c) => c.name === "clearBoardInk");
    assert.ok(inkCall);
    assert.equal(inkCall.args[0], "sheet_1");
  });
});

describe("Iteration 2 remediation: policy edge cases, prototype guards, multi-sheet blank, replace undo & FIFO queue", () => {
  it("does not escalate start_lesson when active_session.status is COMPLETED or IDLE, and escalates for active statuses", () => {
    const completedState = createDefaultUIActionLiveState({
      active_session: {
        file: "linalg.pdf",
        section: "Eigenvalues",
        status: "COMPLETED",
        current_step_idx: 5,
        total_steps: 5,
      },
    });
    const completedDecision = evaluateUIActionPolicy(
      makeAction("start_lesson"),
      completedState
    );
    assert.equal(completedDecision.requiresConfirmation, false);
    assert.equal(completedDecision.escalatedByOverwrite, false);

    const idleSessionState = createDefaultUIActionLiveState({
      active_session: {
        file: "linalg.pdf",
        section: "Eigenvalues",
        status: "IDLE",
        current_step_idx: 0,
        total_steps: 5,
      },
    });
    assert.equal(
      evaluateUIActionPolicy(makeAction("start_lesson"), idleSessionState)
        .requiresConfirmation,
      false
    );

    for (const status of ["WAITING_SOCRATIC", "INTERRUPTED", "ACTIVE", "PAUSED", ""]) {
      const activeState = createDefaultUIActionLiveState({
        active_session: {
          file: "linalg.pdf",
          section: "Eigenvalues",
          status,
          current_step_idx: 1,
          total_steps: 5,
        },
      });
      const dec = evaluateUIActionPolicy(makeAction("start_lesson"), activeState);
      assert.equal(dec.requiresConfirmation, true, `Expected escalation for status="${status}"`);
      assert.equal(dec.escalatedByOverwrite, true);
    }

    const streamingState = createDefaultUIActionLiveState({
      is_lesson_streaming: true,
    });
    assert.equal(
      evaluateUIActionPolicy(makeAction("start_lesson"), streamingState)
        .requiresConfirmation,
      true
    );
  });

  it("rejects unknown and Object.prototype op names cleanly in dispatchUIAction", async () => {
    const liveState = createDefaultUIActionLiveState();
    const { handlers } = createSpyHandlers(liveState);

    for (const badOp of [
      "unknown_op",
      "toString",
      "constructor",
      "valueOf",
      "__proto__",
    ]) {
      await assert.rejects(
        () =>
          dispatchUIAction(
            {
              action_id: `bad_${badOp}`,
              op: badOp as UIActionOp,
              params: {},
              autonomy_tier: UI_AUTONOMY_TIERS.AUTO_UNDO,
              requires_confirmation: false,
              reversible: true,
              label: badOp,
              reason: "",
            },
            handlers,
            liveState
          ),
        (err: unknown) =>
          err instanceof Error &&
          err.message.includes("Unsupported UIAction op") &&
          !(err instanceof TypeError)
      );
    }
  });

  it("submit_board_blank with omitted blank_id targets only 1 unfilled blank on active_sheet_id across multi-sheet boards", async () => {
    const liveState = createDefaultUIActionLiveState({
      active_sheet_id: "sheet_2",
      board_state: {
        active_sheet_id: "sheet_2",
        sheets: [
          {
            sheet_id: "sheet_1",
            title: "Sheet 1",
            items: [
              {
                op: "fill_blank",
                id: "b1",
                prompt_latex: "x=?",
                filled_value: "1",
                filled_correct: true,
              },
            ],
          },
          {
            sheet_id: "sheet_2",
            title: "Sheet 2",
            items: [
              {
                op: "fill_blank",
                id: "b2",
                prompt_latex: "y=?",
                filled_value: "",
                filled_correct: false,
              },
              {
                op: "fill_blank",
                id: "b3",
                prompt_latex: "z=?",
                filled_value: "",
                filled_correct: false,
              },
            ],
          },
        ],
      },
    });
    const { handlers } = createSpyHandlers(liveState);

    await dispatchUIAction(
      makeAction("submit_board_blank", { answer: "99" }),
      handlers,
      liveState
    );

    assert.equal(liveState.board_state.sheets[0].items[0].filled_value, "1");
    assert.equal(liveState.board_state.sheets[1].items[0].filled_value, "");
    assert.equal(liveState.board_state.sheets[1].items[1].filled_value, "99");
    assert.equal(liveState.active_board_item_id, "b3");
  });

  it("set_simulation_params Undo passes { replace: true } and removes Tutor-added keys cleanly", async () => {
    const liveState = createDefaultUIActionLiveState({
      simulation: {
        simulation_id: "sim_1",
        title: "Wave Sim",
        html_code: "<div/>",
      },
      simulation_params: {},
      widget_state: { sim_1: {} },
    });
    const { handlers, calls } = createSpyHandlers(liveState);
    const widgetStore: Record<string, Record<string, unknown>> = { sim_1: {} };
    handlers.setSimulationParams = (values, simId, opts) => {
      calls.push({ name: "setSimulationParams", args: [values, simId, opts] });
      const targetId = simId || "sim_1";
      widgetStore[targetId] = opts?.replace
        ? { ...values }
        : { ...(widgetStore[targetId] || {}), ...values };
    };

    const act = makeAction("set_simulation_params", {
      values: { amplitude: 2.5, frequency: 4 },
    });
    const snap = captureUIUndoSnapshot(act, liveState);
    await dispatchUIAction(act, handlers, liveState);
    assert.deepEqual(widgetStore.sim_1, { amplitude: 2.5, frequency: 4 });

    restoreUIUndoSnapshot(snap, handlers, liveState);
    assert.deepEqual(widgetStore.sim_1, {});
    assert.deepEqual(liveState.simulation_params, {});
    assert.deepEqual(liveState.widget_state.sim_1, {});
    const lastCall = calls[calls.length - 1];
    assert.deepEqual(lastCall.args[2], { replace: true });
  });

  it("restores empty-string section_name and document_name on Undo", async () => {
    const liveState = createDefaultUIActionLiveState({
      course_id: "course_1",
      document_name: "",
      section_name: "",
      course_view_mode: "course",
    });
    const { handlers, calls } = createSpyHandlers(liveState);

    const sDoc = captureUIUndoSnapshot(makeAction("select_document"), liveState);
    await dispatchUIAction(
      makeAction("select_document", { file_name: "linalg.pdf" }),
      handlers,
      liveState
    );
    assert.equal(liveState.document_name, "linalg.pdf");

    const sSec = captureUIUndoSnapshot(makeAction("select_section"), liveState);
    await dispatchUIAction(
      makeAction("select_section", { section: "Eigenvalues" }),
      handlers,
      liveState
    );
    assert.equal(liveState.section_name, "Eigenvalues");

    restoreUIUndoSnapshot(sSec, handlers, liveState);
    assert.equal(liveState.section_name, "");
    const secUndoCall = calls
      .filter((c) => c.name === "selectSection")
      .slice(-1)[0];
    assert.equal(secUndoCall.args[0], "");

    restoreUIUndoSnapshot(sDoc, handlers, liveState);
    assert.equal(liveState.document_name, "");
    const docUndoCall = calls
      .filter((c) => c.name === "selectDocument")
      .slice(-1)[0];
    assert.equal(docUndoCall.args[0], "");
  });

  it("serializes mixed async + sync bursts in strict FIFO order and refreshes liveState only when idle", async () => {
    let baseState = createDefaultUIActionLiveState({
      course_id: "",
      active_omni_tab: "scratchpad",
      active_sheet_id: "sheet_1",
      reader: {
        is_open: true,
        mode: "pdf",
        page_number: 1,
        section: "Intro",
        source_file: "doc.pdf",
        highlighted_text: "",
        zoom_pct: 100,
        highlight_box: null,
        source_filter: "all",
      },
      board_state: {
        active_sheet_id: "sheet_1",
        sheets: [
          { sheet_id: "sheet_1", title: "S1", items: [] },
          { sheet_id: "stu_sheet_1", title: "S2", items: [] },
        ],
      },
    });
    const { handlers, calls } = createSpyHandlers(baseState);
    const executionOrder: string[] = [];
    let releaseSelectCourse!: () => void;
    handlers.selectCourse = (cid) =>
      new Promise<void>((resolve) => {
        executionOrder.push(`selectCourse:start:${cid}`);
        releaseSelectCourse = () => {
          executionOrder.push(`selectCourse:end:${cid}`);
          resolve();
        };
      });
    const origSetOmniTab = handlers.setActiveOmniTab;
    handlers.setActiveOmniTab = (tab) => {
      executionOrder.push(`setActiveOmniTab:${tab}`);
      origSetOmniTab(tab);
    };

    const controller = createUIActionBusController({
      getParams: () => ({
        userId: "u1",
        language: "vi",
        liveState: baseState,
        resolveLiveState: () => baseState,
        handlers,
      }),
      deferCommitToExternalSync: true,
    });

    // Fire async select_course + sync switch_omni_tab concurrently in one burst
    const p1 = controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("select_course", { course_id: "c_phys" }),
    });
    const p2 = controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("switch_omni_tab", { tab: "graph" }),
    });

    // Let microtask start p1
    await Promise.resolve();
    assert.equal(controller.getInFlightCount(), 2);
    assert.deepEqual(executionOrder, ["selectCourse:start:c_phys"]);

    // Simulate intermediate React commit while burst is in-flight: must NOT clobber liveState
    controller.onReactCommit();

    releaseSelectCourse();
    await Promise.all([p1, p2]);

    assert.equal(controller.getInFlightCount(), 0);
    assert.deepEqual(executionOrder, [
      "selectCourse:start:c_phys",
      "selectCourse:end:c_phys",
      "setActiveOmniTab:graph",
    ]);
    assert.equal(controller.getUndoStack().length, 2);
    assert.equal(controller.getUndoStack()[0].action.op, "select_course");
    assert.equal(controller.getUndoStack()[1].action.op, "switch_omni_tab");
    assert.equal(controller.getUndoStack()[1].snapshot.course_id, "c_phys");

    // Simulate React commit after burst + zero-rerender manual Reader & Sheet changes
    baseState = createDefaultUIActionLiveState({
      ...controller.getLiveState(),
      active_sheet_id: "stu_sheet_1",
      reader: {
        ...controller.getLiveState().reader,
        page_number: 5,
      },
    });
    controller.onReactCommit();

    // Now tutor navigates reader to page 8; Undo must capture and restore page 5
    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("reader_navigate", { page_number: 8 }),
    });
    const navEntry = controller.getUndoStack().slice(-1)[0];
    assert.equal(navEntry.snapshot.reader.page_number, 5);
    assert.equal(controller.getLiveState().reader.page_number, 8);

    await controller.undoLatest();
    assert.equal(controller.getLiveState().reader.page_number, 5);

    // Clear board ink with omitted sheet_id must target manually selected stu_sheet_1
    const inkAction = makeAction("clear_board_ink", {});
    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: inkAction,
    });
    await controller.approvePendingConfirmation();
    const inkCall = calls.filter((c) => c.name === "clearBoardInk").slice(-1)[0];
    assert.equal(inkCall.args[0], "stu_sheet_1");
  });
});

describe("Iteration 3 remediation: confirm commitEpoch, failed burst rollback & toggle_tts stepper_auto_play undo", () => {
  it("merges manual resolveLiveState() reader & sheet changes even if async approvePendingConfirmation commits setPending mid-flight with no post-await syncParams", async () => {
    const baseState = createDefaultUIActionLiveState({
      active_sheet_id: "sheet_1",
      quiz_answers: { "0": 1 },
      quiz_answered_count: 1,
      grading_result: null,
      reader: {
        is_open: true,
        mode: "pdf",
        page_number: 1,
        section: "Intro",
        source_file: "doc.pdf",
        highlighted_text: "",
        zoom_pct: 100,
        highlight_box: null,
        source_filter: "all",
      },
      board_state: {
        active_sheet_id: "sheet_1",
        sheets: [
          { sheet_id: "sheet_1", title: "S1", items: [] },
          { sheet_id: "stu_sheet_2", title: "S2", items: [] },
        ],
      },
    });
    const { handlers } = createSpyHandlers(baseState);
    let releaseGenerateQuiz!: () => void;
    handlers.generateQuiz = () =>
      new Promise<void>((resolve) => {
        releaseGenerateQuiz = resolve;
      });

    let settledNotifications = 0;
    let controller!: ReturnType<typeof createUIActionBusController>;
    const buildParams = () => ({
      userId: "u1",
      language: "vi" as const,
      liveState: baseState,
      resolveLiveState: () => baseState,
      handlers,
    });

    controller = createUIActionBusController({
      initialParams: buildParams(),
      onPendingQueueChange: (queue) => {
        if (queue.length === 0) {
          // Simulate React committing modal close mid-flight while async handler is pending
          controller.syncParams(buildParams());
        }
      },
      onDispatchSettled: () => {
        settledNotifications += 1;
      },
      deferCommitToExternalSync: true,
    });

    // Dynamic overwrite escalation queues generate_quiz for confirmation
    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("generate_quiz", { section: "Eigenvalues" }),
    });
    assert.equal(controller.getPendingQueue().length, 1);

    const approvePromise = controller.approvePendingConfirmation();
    await Promise.resolve();
    assert.equal(controller.getInFlightCount(), 1);
    assert.equal(typeof releaseGenerateQuiz, "function");

    releaseGenerateQuiz();
    await approvePromise;
    assert.equal(controller.getInFlightCount(), 0);
    assert.equal(settledNotifications, 1);

    // Intentionally do NOT call controller.syncParams() post-await.
    // Simulate zero-rerender manual Reader navigation (1 -> 9) and sheet switch
    baseState.reader.page_number = 9;
    baseState.active_sheet_id = "stu_sheet_2";
    baseState.board_state.active_sheet_id = "stu_sheet_2";

    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("reader_navigate", { highlight_text: "Theorem 9" }),
    });

    const snap = controller.getUndoStack().slice(-1)[0]?.snapshot;
    assert.equal(snap?.reader.page_number, 9);
    assert.equal(snap?.active_sheet_id, "stu_sheet_2");
    assert.equal(controller.getLiveState().reader.page_number, 9);
    assert.equal(controller.getLiveState().active_sheet_id, "stu_sheet_2");
  });

  it("rolls back liveState when a queued async UI_ACTION rejects so subsequent actions in the burst stay unpolluted", async () => {
    const baseState = createDefaultUIActionLiveState({
      course_id: "c_initial",
      course_view_mode: "section",
      active_omni_tab: "quiz",
      studio_theme: "swiss",
    });
    const { handlers } = createSpyHandlers(baseState);
    const emittedResults: Array<{ op: string; status: string; error?: string }> = [];

    let rejectSelectCourse!: (err: Error) => void;
    handlers.selectCourse = () =>
      new Promise<void>((_resolve, reject) => {
        rejectSelectCourse = reject;
      });

    const controller = createUIActionBusController({
      initialParams: {
        userId: "u1",
        language: "en",
        liveState: baseState,
        resolveLiveState: () => baseState,
        handlers,
        sendUIActionResult: (res) => {
          emittedResults.push({
            op: res.op,
            status: res.status,
            error: res.error,
          });
        },
      },
      deferCommitToExternalSync: true,
    });

    const pFail = controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("select_course", { course_id: "c_ghost" }),
    });
    const pNext = controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("set_studio_theme", { theme: "dark" }),
    });

    await Promise.resolve();
    rejectSelectCourse(new Error("Course c_ghost not found"));
    await Promise.all([pFail, pNext]);

    assert.equal(emittedResults.length, 2);
    assert.deepEqual(emittedResults[0], {
      op: "select_course",
      status: "failed",
      error: "Course c_ghost not found",
    });
    assert.equal(emittedResults[1].op, "set_studio_theme");
    assert.equal(emittedResults[1].status, "applied");

    assert.equal(controller.getLiveState().course_id, "c_initial");
    assert.equal(controller.getLiveState().course_view_mode, "section");
    assert.equal(controller.getLiveState().active_omni_tab, "quiz");
    assert.equal(controller.getLiveState().studio_theme, "dark");
    assert.equal(controller.getUndoStack().length, 1);
    assert.equal(controller.getUndoStack()[0].action.op, "set_studio_theme");
    assert.equal(controller.getUndoStack()[0].snapshot.course_id, "c_initial");

    // Also verify failed async approvePendingConfirmation (dynamic overwrite) rolls back liveState
    baseState.quiz_answers = { "0": 1 };
    baseState.quiz_answered_count = 1;
    baseState.grading_result = null;
    baseState.section_name = "InitialSection";
    controller.syncParams({
      userId: "u1",
      language: "en",
      liveState: baseState,
      resolveLiveState: () => baseState,
      handlers,
      sendUIActionResult: (res) => {
        emittedResults.push({
          op: res.op,
          status: res.status,
          error: res.error,
        });
      },
    });

    let rejectGenerateQuiz!: (err: Error) => void;
    handlers.generateQuiz = () =>
      new Promise<void>((_resolve, reject) => {
        rejectGenerateQuiz = reject;
      });
    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("generate_quiz", { section: "BrokenSection" }),
    });
    const pApproveFail = controller.approvePendingConfirmation();
    await Promise.resolve();
    rejectGenerateQuiz(new Error("Quiz generation failed"));
    await pApproveFail;

    assert.equal(controller.getLiveState().section_name, "InitialSection");
    assert.equal(controller.getLiveState().active_omni_tab, "quiz");
    assert.deepEqual(controller.getLiveState().quiz_answers, { "0": 1 });
    assert.equal(emittedResults.slice(-1)[0].status, "failed");

    // Also verify failed UI_ACTION_CONFIRMED (delete_course) rolls back liveState
    let rejectDelete!: (err: Error) => void;
    handlers.deleteCourse = () =>
      new Promise<void>((_resolve, reject) => {
        rejectDelete = reject;
      });
    const delAction = makeAction("delete_course", { course_id: "c_initial" });
    const pConfFail = controller.handleUIActionEvent({
      type: "UI_ACTION_CONFIRMED",
      payload: delAction,
    });
    await Promise.resolve();
    rejectDelete(new Error("Delete sync failed"));
    await pConfFail;

    assert.equal(controller.getLiveState().course_id, "c_initial");
    assert.equal(emittedResults.slice(-1)[0].status, "failed");
  });

  it("restores both liveState.is_tts_enabled and liveState.stepper_auto_play when undoing toggle_tts", async () => {
    const liveState = createDefaultUIActionLiveState({
      is_tts_enabled: false,
      stepper_auto_play: false,
    });
    const { handlers } = createSpyHandlers(liveState);

    const ttsAction = makeAction("toggle_tts", { enabled: true });
    const ttsSnap = captureUIUndoSnapshot(ttsAction, liveState);
    await dispatchUIAction(ttsAction, handlers, liveState);
    assert.equal(liveState.is_tts_enabled, true);
    assert.equal(liveState.stepper_auto_play, true);

    const stepperAction = makeAction("stepper_control", {
      command: "set_autoplay",
      auto_play: false,
    });
    const stepperSnap = captureUIUndoSnapshot(stepperAction, liveState);
    await dispatchUIAction(stepperAction, handlers, liveState);
    assert.equal(liveState.stepper_auto_play, false);

    restoreUIUndoSnapshot(stepperSnap, handlers, liveState);
    assert.equal(liveState.stepper_auto_play, true);

    restoreUIUndoSnapshot(ttsSnap, handlers, liveState);
    assert.equal(liveState.is_tts_enabled, false);
    assert.equal(liveState.stepper_auto_play, false);
  });
});

describe("Iteration 4 remediation: in-flight manual resolveLiveState changes & lagging vs caught-up ref baseline", () => {
  it("preserves manual resolveLiveState() page & sheet changes made while async select_course and approvePendingConfirmation are in-flight", async () => {
    const baseState = createDefaultUIActionLiveState({
      course_id: "c_initial",
      active_sheet_id: "sheet_1",
      quiz_answers: { "0": 1 },
      quiz_answered_count: 1,
      grading_result: null,
      reader: {
        is_open: true,
        mode: "pdf",
        page_number: 1,
        section: "Intro",
        source_file: "doc.pdf",
        highlighted_text: "",
        zoom_pct: 100,
        highlight_box: null,
        source_filter: "all",
      },
      board_state: {
        active_sheet_id: "sheet_1",
        sheets: [
          { sheet_id: "sheet_1", title: "S1", items: [] },
          { sheet_id: "stu_sheet_7", title: "S7", items: [] },
          { sheet_id: "stu_sheet_8", title: "S8", items: [] },
        ],
      },
    });
    const { handlers, calls } = createSpyHandlers(baseState);

    let releaseSelectCourse!: () => void;
    handlers.selectCourse = () =>
      new Promise<void>((resolve) => {
        releaseSelectCourse = resolve;
      });

    let releaseGenerateQuiz!: () => void;
    handlers.generateQuiz = () =>
      new Promise<void>((resolve) => {
        releaseGenerateQuiz = resolve;
      });

    let controller!: ReturnType<typeof createUIActionBusController>;
    const buildParams = () => ({
      userId: "u1",
      language: "vi" as const,
      liveState: baseState,
      resolveLiveState: () => baseState,
      handlers,
    });

    controller = createUIActionBusController({
      initialParams: buildParams(),
      onPendingQueueChange: (queue) => {
        if (queue.length === 0) {
          controller.syncParams(buildParams());
        }
      },
      deferCommitToExternalSync: true,
    });

    // Part 1: In-flight async select_course while learner moves reader 1 -> 7 & sheet_1 -> stu_sheet_7
    const pCourse = controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("select_course", { course_id: "c_next" }),
    });
    await Promise.resolve();
    assert.equal(controller.getInFlightCount(), 1);

    baseState.reader.page_number = 7;
    baseState.active_sheet_id = "stu_sheet_7";
    baseState.board_state.active_sheet_id = "stu_sheet_7";

    releaseSelectCourse();
    await pCourse;
    assert.equal(controller.getInFlightCount(), 0);

    // Next idle reader_navigate + clear_board_ink without any syncParams must observe page 7 & stu_sheet_7
    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("reader_navigate", { highlight_text: "Page 7" }),
    });
    const navSnap = controller.getUndoStack().slice(-1)[0]?.snapshot;
    assert.equal(navSnap?.reader.page_number, 7);
    assert.equal(controller.getLiveState().reader.page_number, 7);
    assert.equal(controller.getLiveState().active_sheet_id, "stu_sheet_7");

    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("clear_board_ink", {}),
    });
    await controller.approvePendingConfirmation();
    const inkCall = calls.filter((c) => c.name === "clearBoardInk").slice(-1)[0];
    assert.equal(inkCall.args[0], "stu_sheet_7");

    // Part 2: Mid-flight manual move (7 -> 11, stu_sheet_7 -> stu_sheet_8) during async approvePendingConfirmation
    controller.syncParams(buildParams());
    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("generate_quiz", { section: "S2" }),
    });
    const pApprove = controller.approvePendingConfirmation();
    await Promise.resolve();
    assert.equal(controller.getInFlightCount(), 1);

    baseState.reader.page_number = 11;
    baseState.active_sheet_id = "stu_sheet_8";
    baseState.board_state.active_sheet_id = "stu_sheet_8";

    releaseGenerateQuiz();
    await pApprove;
    assert.equal(controller.getInFlightCount(), 0);

    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("reader_navigate", { highlight_text: "Page 11" }),
    });
    const navSnap2 = controller.getUndoStack().slice(-1)[0]?.snapshot;
    assert.equal(navSnap2?.reader.page_number, 11);
    assert.equal(navSnap2?.active_sheet_id, "stu_sheet_8");
    assert.equal(controller.getLiveState().reader.page_number, 11);
    assert.equal(controller.getLiveState().active_sheet_id, "stu_sheet_8");
  });

  it("preserves uncommitted reader page 8 when resolveLiveState() lags at 1, and advances baseline when caught up", async () => {
    const baseState = createDefaultUIActionLiveState({
      studio_theme: "swiss",
      active_sheet_id: "sheet_1",
      reader: {
        is_open: true,
        mode: "pdf",
        page_number: 1,
        section: "Intro",
        source_file: "doc.pdf",
        highlighted_text: "",
        zoom_pct: 100,
        highlight_box: null,
        source_filter: "all",
      },
      board_state: {
        active_sheet_id: "sheet_1",
        sheets: [
          { sheet_id: "sheet_1", title: "S1", items: [] },
          { sheet_id: "stu_sheet_2", title: "S2", items: [] },
        ],
      },
    });
    const { handlers } = createSpyHandlers(baseState);

    // Caught-up handler updates baseState sheet when switchBoardSheet runs, while reader ref stays lagging at 1
    handlers.switchBoardSheet = (sheetId) => {
      baseState.active_sheet_id = sheetId;
      baseState.board_state.active_sheet_id = sheetId;
    };

    const controller = createUIActionBusController({
      initialParams: {
        userId: "u1",
        language: "en",
        liveState: baseState,
        resolveLiveState: () => baseState,
        handlers,
      },
      deferCommitToExternalSync: true,
    });

    // 1. Lagging reader case: reader_navigate moves liveState.reader -> 8 while baseState.reader stays at 1
    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("reader_navigate", { page_number: 8 }),
    });
    assert.equal(controller.getLiveState().reader.page_number, 8);
    assert.equal(baseState.reader.page_number, 1);

    // Second idle UI_ACTION must NOT overwrite uncommitted page 8 back to lagging 1
    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("set_studio_theme", { theme: "dark" }),
    });
    assert.equal(controller.getLiveState().studio_theme, "dark");
    assert.equal(controller.getLiveState().reader.page_number, 8);

    // 2. Caught-up sheet case: switch_board_sheet moves both liveState & baseState to stu_sheet_2,
    // advancing baseline so manual switch back to sheet_1 before syncParams is detected cleanly
    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("switch_board_sheet", { sheet_id: "stu_sheet_2" }),
    });
    assert.equal(controller.getLiveState().active_sheet_id, "stu_sheet_2");

    baseState.active_sheet_id = "sheet_1";
    baseState.board_state.active_sheet_id = "sheet_1";

    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("set_studio_theme", { theme: "slate" }),
    });
    assert.equal(controller.getLiveState().active_sheet_id, "sheet_1");
    assert.equal(controller.getLiveState().reader.page_number, 8);
  });
});

describe("Tier 5 remediation: CHAT_RESPONSE routing, invalid sheet, Undo parity & WS ERROR release", () => {
  it("GAP-09a: switch_board_sheet ignores nonexistent sheet_id without mutating active_sheet_id", async () => {
    const baseState = createDefaultUIActionLiveState({
      active_sheet_id: "sheet_1",
      board_state: {
        active_sheet_id: "sheet_1",
        sheets: [{ sheet_id: "sheet_1", title: "S1", items: [] }],
      },
    });
    const { handlers, calls } = createSpyHandlers(baseState);
    const results: unknown[] = [];

    const controller = createUIActionBusController({
      initialParams: {
        userId: "u1",
        language: "en",
        liveState: baseState,
        handlers,
        sendUIActionResult: (r) => results.push(r),
      },
    });

    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("switch_board_sheet", { sheet_id: "missing_sheet" }),
    });

    assert.equal(controller.getLiveState().active_sheet_id, "sheet_1");
    assert.equal(controller.getLiveState().board_state.active_sheet_id, "sheet_1");
    assert.equal(calls.filter((c) => c.name === "switchBoardSheet").length, 0);
  });

  it("GAP-09b: Undo restores board_state for select_unified_syllabus and quiz/sim/session for create_user_profile", async () => {
    const baseState = createDefaultUIActionLiveState({
      user_id: "u_orig",
      course_id: "c1",
      document_name: "doc1.pdf",
      active_sheet_id: "sheet_doc",
      board_state: {
        active_sheet_id: "sheet_doc",
        sheets: [{ sheet_id: "sheet_doc", title: "Doc Sheet", items: [] }],
      },
      quiz_questions: [{ question: "Q?", options: ["A", "B"], answer_idx: 0, explanation: "exp" }],
      quiz_answers: { "0": 1 },
      quiz_answered_count: 1,
      simulation: { simulation_id: "sim_orig", title: "Sim", html_code: "<canvas></canvas><script></script>" },
      widget_state: { sim_orig: { k: 3 } },
      simulation_params: { k: 3 },
      active_session: {
        user_id: "u_orig",
        file_name: "doc1.pdf",
        section: "Sec 1",
        status: "WAITING_SOCRATIC",
        current_step_idx: 1,
        total_steps: 3,
      },
    });
    const { handlers, calls } = createSpyHandlers(baseState);
    const controller = createUIActionBusController({
      initialParams: { userId: "u_orig", language: "en", liveState: baseState, handlers },
    });

    // 1. select_unified_syllabus -> simulate syllabus replacing board_state -> Undo must restore sheet_doc
    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("select_unified_syllabus", { course_id: "c1" }),
    });
    controller.getLiveState().board_state = {
      active_sheet_id: "sheet_syl",
      sheets: [{ sheet_id: "sheet_syl", title: "Syl Sheet", items: [] }],
    };
    controller.getLiveState().active_sheet_id = "sheet_syl";

    await controller.undoLatest();
    assert.equal(controller.getLiveState().active_sheet_id, "sheet_doc");
    assert.equal(controller.getLiveState().board_state.sheets[0].sheet_id, "sheet_doc");
    assert.ok(calls.some((c) => c.name === "restoreBoardState"));

    // 2. create_user_profile -> simulate profile switch clearing quiz/sim/session -> Undo must restore all 3
    await controller.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("create_user_profile", { display_name: "New Learner" }),
    });
    const live = controller.getLiveState();
    live.user_id = "u_new";
    live.quiz_questions = [];
    live.quiz_answers = {};
    live.simulation = null;
    live.widget_state = {};
    live.simulation_params = {};
    live.active_session = null;

    await controller.undoLatest();
    assert.equal(controller.getLiveState().user_id, "u_orig");
    assert.equal(controller.getLiveState().quiz_questions.length, 1);
    assert.equal(controller.getLiveState().simulation?.simulation_id, "sim_orig");
    assert.equal(controller.getLiveState().active_session?.status, "WAITING_SOCRATIC");
    assert.ok(calls.some((c) => c.name === "restoreQuizState"));
    assert.ok(calls.some((c) => c.name === "restoreSimulationState"));
    assert.ok(calls.some((c) => c.name === "restoreActiveSession"));
  });

  it("GAP-09c: WS UI_ACTION_ERROR / ERROR releases awaitingServerConfirm and emits UI_ACTION_RESULT(failed)", async () => {
    const baseState = createDefaultUIActionLiveState({ course_id: "c_del" });
    const { handlers } = createSpyHandlers(baseState);
    const results: Array<{ action_id: string; status: string; error?: string | null }> = [];
    const confirms: Array<{ action_id: string; approved: boolean }> = [];

    const controller = createUIActionBusController({
      initialParams: {
        userId: "u1",
        language: "en",
        liveState: baseState,
        handlers,
        sendUIActionConfirm: (c) => confirms.push({ action_id: c.action_id, approved: c.approved }),
        sendUIActionResult: (r) => results.push({ action_id: r.action_id, status: r.status, error: r.error }),
      },
    });

    const serverAction = makeAction(
      "delete_course",
      { course_id: "c_del" },
      { action_id: "uia_srv_fail", autonomy_tier: "confirm_required", requires_confirmation: true }
    );
    await controller.handleUIActionEvent({ type: "UI_ACTION", payload: serverAction });
    await controller.approvePendingConfirmation();

    assert.equal(confirms.length, 1);
    assert.equal(controller.getAwaitingServerConfirmCount(), 1);

    await controller.handleUIActionEvent({
      type: "UI_ACTION_ERROR",
      payload: {
        action_id: "uia_srv_fail",
        op: "delete_course",
        error: "Permission denied",
      },
    });

    assert.equal(controller.getAwaitingServerConfirmCount(), 0);
    assert.equal(results.length, 1);
    assert.equal(results[0].action_id, "uia_srv_fail");
    assert.equal(results[0].status, "failed");
    assert.match(String(results[0].error), /Permission denied/);
  });

  it("GAP-06 & GAP-09c: wsClient.onUIActionEvent forwards CHAT_RESPONSE ui_actions and ERROR with action_id", async () => {
    const nodeModule = await import("node:module");
    const hook = nodeModule.registerHooks({
      resolve(specifier, context, nextResolve) {
        if (specifier === "../i18n" || specifier.endsWith("/i18n") || specifier.endsWith("\\i18n")) {
          return { shortCircuit: true, url: "data:text/javascript,export const getStoredAppLanguage = () => 'en';" };
        }
        return nextResolve(specifier, context);
      },
    });

    const prevWs = globalThis.WebSocket;
    class FakeWebSocket {
      static OPEN = 1;
      static CONNECTING = 0;
      static CLOSED = 3;
      readyState = 1;
      onmessage: ((ev: { data: string }) => void) | null = null;
      onopen: (() => void) | null = null;
      onclose: (() => void) | null = null;
      onerror: (() => void) | null = null;
      send() {}
      close() {}
    }
    globalThis.WebSocket = FakeWebSocket as unknown as typeof WebSocket;

    try {
      const { createWebSocketClient } = await import("../src/services/ws.ts");
      const client = createWebSocketClient("sess_ws_probe");
      const events: Array<{ type: string; payload: Record<string, unknown> }> = [];
      client.onUIActionEvent((ev) => {
        events.push({ type: ev.type, payload: ev.payload as unknown as Record<string, unknown> });
      });
      client.connect();
      const lastSocket = (client as unknown as { ws: FakeWebSocket | null }).ws;
      assert.ok(lastSocket);

      // 1. CHAT_RESPONSE carrying metadata.ui_actions
      lastSocket.onmessage?.({
        data: JSON.stringify({
          type: "CHAT_RESPONSE",
          session_id: "sess_ws_probe",
          payload: {
            content: "Opening graph",
            metadata: {
              ui_actions: [
                { action_id: "uia_chat_resp_1", op: "switch_omni_tab", params: { tab: "graph" } },
              ],
            },
          },
        }),
      });

      // 2. ERROR carrying action_id
      lastSocket.onmessage?.({
        data: JSON.stringify({
          type: "ERROR",
          session_id: "sess_ws_probe",
          payload: {
            action_id: "uia_err_1",
            op: "clear_chat_history",
            error: "user_id mismatch",
          },
        }),
      });

      assert.equal(events.length, 2);
      assert.equal(events[0].type, "UI_ACTION");
      assert.equal(events[0].payload.op, "switch_omni_tab");
      assert.equal(events[1].type, "UI_ACTION_ERROR");
      assert.equal(events[1].payload.action_id, "uia_err_1");
    } finally {
      hook.deregister();
      globalThis.WebSocket = prevWs;
    }
  });
});

describe("Stage 2 course discipline & project UIAction ops + 1-tap Undo", () => {
  it("treats set_course_discipline and set_course_project as Tier-1 auto_undo ops", () => {
    const liveState = createDefaultUIActionLiveState({ course_id: "course_s2" });
    for (const op of ["set_course_discipline", "set_course_project"] as const) {
      assert.equal(TIER1_OP_SET.has(op), true);
      assert.equal(TIER2_OP_SET.has(op), false);
      assert.equal(DYNAMIC_OVERWRITE_OP_SET.has(op), false);
      const decision = evaluateUIActionPolicy(makeAction(op), liveState, "vi");
      assert.equal(decision.effectiveTier, UI_AUTONOMY_TIERS.AUTO_UNDO);
      assert.equal(decision.requiresConfirmation, false);
      assert.equal(decision.reversible, true);
    }
  });

  it("dispatches set_course_discipline (override & clear to null) and restores accurately via 1-tap Undo", async () => {
    const liveState = createDefaultUIActionLiveState({
      course_id: "course_law",
      discipline_category: null,
    });
    const { handlers, calls } = createSpyHandlers(liveState);

    // 1. null -> humanities_law -> Undo -> null
    const setAct = makeAction("set_course_discipline", {
      category: "humanities_law",
      course_id: "course_law",
    });
    const snap1 = captureUIUndoSnapshot(setAct, liveState);
    await dispatchUIAction(setAct, handlers, liveState);
    assert.equal(liveState.discipline_category, "humanities_law");
    assert.deepEqual(calls.at(-1), {
      name: "setCourseDiscipline",
      args: ["humanities_law", "course_law"],
    });

    restoreUIUndoSnapshot(snap1, handlers, liveState);
    assert.equal(liveState.discipline_category, null);
    assert.deepEqual(calls.at(-1), {
      name: "setCourseDiscipline",
      args: [null, "course_law"],
    });

    // 2. computer_science -> null -> Undo -> computer_science
    liveState.discipline_category = "computer_science";
    const clearAct = makeAction("set_course_discipline", {
      category: null,
      course_id: "course_law",
    });
    const snap2 = captureUIUndoSnapshot(clearAct, liveState);
    await dispatchUIAction(clearAct, handlers, liveState);
    assert.equal(liveState.discipline_category, null);

    restoreUIUndoSnapshot(snap2, handlers, liveState);
    assert.equal(liveState.discipline_category, "computer_science");

    // 3. Unknown category rejects cleanly without corrupting state
    const badAct = makeAction("set_course_discipline", {
      category: "astrology",
      course_id: "course_law",
    });
    const callsBefore = calls.length;
    await assert.rejects(
      () => dispatchUIAction(badAct, handlers, liveState),
      /Unsupported discipline category/
    );
    assert.equal(liveState.discipline_category, "computer_science");
    assert.equal(calls.length, callsBefore);
  });

  it("dispatches set_course_project (suggested, custom, switch, freeze) and restores accurately via 1-tap Undo", async () => {
    const liveState = createDefaultUIActionLiveState({
      course_id: "course_s2",
      project_enabled: false,
      project_frozen: false,
      project_selection_mode: "none",
      project_suggestion_id: "",
      project_title: "",
    });
    const { handlers, calls } = createSpyHandlers(liveState);

    // 1. disabled -> suggested -> Undo -> disabled
    const pickSuggested = makeAction("set_course_project", {
      enabled: true,
      selection_mode: "suggested",
      suggestion_id: "sug_1",
      course_id: "course_s2",
    });
    const snap1 = captureUIUndoSnapshot(pickSuggested, liveState);
    await dispatchUIAction(pickSuggested, handlers, liveState);
    assert.equal(liveState.project_enabled, true);
    assert.equal(liveState.project_frozen, false);
    assert.equal(liveState.project_selection_mode, "suggested");
    assert.equal(liveState.project_suggestion_id, "sug_1");

    restoreUIUndoSnapshot(snap1, handlers, liveState);
    assert.equal(liveState.project_enabled, false);
    assert.equal(liveState.project_frozen, false);
    assert.equal(liveState.project_selection_mode, "none");
    assert.equal(liveState.project_suggestion_id, "");

    // 2. suggested(sug_1) -> custom("My Custom App") -> Undo -> suggested(sug_1)
    await dispatchUIAction(pickSuggested, handlers, liveState);
    const pickCustom = makeAction("set_course_project", {
      enabled: true,
      selection_mode: "custom",
      custom_title: "My Custom App",
      custom_summary: "Build end-to-end demo",
      course_id: "course_s2",
    });
    const snap2 = captureUIUndoSnapshot(pickCustom, liveState);
    await dispatchUIAction(pickCustom, handlers, liveState);
    assert.equal(liveState.project_enabled, true);
    assert.equal(liveState.project_selection_mode, "custom");
    assert.equal(liveState.project_suggestion_id, "");
    assert.equal(liveState.project_title, "My Custom App");

    restoreUIUndoSnapshot(snap2, handlers, liveState);
    assert.equal(liveState.project_enabled, true);
    assert.equal(liveState.project_selection_mode, "suggested");
    assert.equal(liveState.project_suggestion_id, "sug_1");
    assert.deepEqual(calls.at(-1), {
      name: "setCourseProject",
      args: [
        {
          enabled: true,
          selectionMode: "suggested",
          suggestionId: "sug_1",
          courseId: "course_s2",
        },
      ],
    });

    // 3. enabled(true) -> freeze(false) -> Undo -> enabled(true, frozen=false)
    const freezeAct = makeAction("set_course_project", {
      enabled: false,
      course_id: "course_s2",
    });
    const snap3 = captureUIUndoSnapshot(freezeAct, liveState);
    await dispatchUIAction(freezeAct, handlers, liveState);
    assert.equal(liveState.project_enabled, false);
    assert.equal(liveState.project_frozen, true);
    assert.equal(liveState.project_selection_mode, "suggested");
    assert.equal(liveState.project_suggestion_id, "sug_1");

    restoreUIUndoSnapshot(snap3, handlers, liveState);
    assert.equal(liveState.project_enabled, true);
    assert.equal(liveState.project_frozen, false);
    assert.equal(liveState.project_selection_mode, "suggested");
    assert.equal(liveState.project_suggestion_id, "sug_1");
  });

  it("rolls back liveState on async handler rejection and stays safe when optional Stage 2 handlers are omitted", async () => {
    const liveState = createDefaultUIActionLiveState({
      course_id: "course_s2",
      discipline_category: "natural_sciences",
      project_enabled: false,
    });
    const { handlers } = createSpyHandlers(liveState);

    // 1. Optional handlers omitted -> no throw
    const minimalHandlers: UIActionHandlers = {
      ...handlers,
      setCourseDiscipline: undefined,
      setCourseProject: undefined,
    };
    await dispatchUIAction(
      makeAction("set_course_discipline", { category: "engineering_applied" }),
      minimalHandlers,
      liveState
    );
    assert.equal(liveState.discipline_category, "engineering_applied");

    await dispatchUIAction(
      makeAction("set_course_project", {
        enabled: true,
        selection_mode: "custom",
        custom_title: "Circuit Lab",
      }),
      minimalHandlers,
      liveState
    );
    assert.equal(liveState.project_enabled, true);
    assert.equal(liveState.project_title, "Circuit Lab");

    // 2. Async rejection via bus controller rolls back liveState without pushing Undo entry
    const emittedResults: Array<{ op: string; status: string; error?: string | null }> = [];
    const bus = createUIActionBusController({
      initialParams: {
        userId: "u1",
        language: "en",
        liveState,
        resolveLiveState: () => liveState,
        handlers: {
          ...handlers,
          setCourseDiscipline: async () => {
            throw new Error("Discipline API 500");
          },
          setCourseProject: async () => {
            throw new Error("Project API 500");
          },
        },
        sendUIActionResult: (res) => {
          emittedResults.push({
            op: res.op,
            status: res.status,
            error: res.error,
          });
        },
      },
    });

    await bus.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("set_course_discipline", {
        category: "humanities_law",
        course_id: "course_s2",
      }),
    });
    assert.equal(bus.getLiveState().discipline_category, "engineering_applied");
    assert.equal(bus.getUndoStack().length, 0);
    assert.equal(emittedResults.at(-1)?.status, "failed");
    assert.match(emittedResults.at(-1)?.error || "", /Discipline API 500/);

    await bus.handleUIActionEvent({
      type: "UI_ACTION",
      payload: makeAction("set_course_project", {
        enabled: false,
        selection_mode: "none",
        course_id: "course_s2",
      }),
    });
    assert.equal(bus.getLiveState().project_enabled, true);
    assert.equal(bus.getLiveState().project_title, "Circuit Lab");
    assert.equal(bus.getUndoStack().length, 0);
    assert.equal(emittedResults.at(-1)?.status, "failed");
    assert.match(emittedResults.at(-1)?.error || "", /Project API 500/);
  });

  it("rejects invalid selection_mode as no-op, prevents suggestionId leaking into project_title, and normalizes case/whitespace in op & discipline", async () => {
    // 1. normalizeClientUIAction lowercases & trims op like Python normalize_ui_action
    const upperNormalized = normalizeClientUIAction({
      op: "  SET_COURSE_DISCIPLINE  ",
      params: { category: "  HUMANITIES_LAW  " },
    });
    assert.ok(upperNormalized);
    assert.equal(upperNormalized.op, "set_course_discipline");

    const liveState = createDefaultUIActionLiveState({
      course_id: "course_parity",
      discipline_category: "general",
      project_enabled: false,
      project_frozen: false,
      project_selection_mode: "none",
      project_suggestion_id: "",
      project_title: "",
    });
    const { handlers, calls } = createSpyHandlers(liveState);

    // 2. set_course_discipline normalizes uppercase/whitespace category & clears whitespace-only to null
    await dispatchUIAction(
      makeAction("set_course_discipline", {
        category: "  COMPUTER_SCIENCE  ",
        course_id: "course_parity",
      }),
      handlers,
      liveState
    );
    assert.equal(liveState.discipline_category, "computer_science");
    assert.deepEqual(calls.at(-1), {
      name: "setCourseDiscipline",
      args: ["computer_science", "course_parity"],
    });

    await dispatchUIAction(
      makeAction("set_course_discipline", {
        category: "   \t ",
        course_id: "course_parity",
      }),
      handlers,
      liveState
    );
    assert.equal(liveState.discipline_category, null);
    assert.deepEqual(calls.at(-1), {
      name: "setCourseDiscipline",
      args: [null, "course_parity"],
    });

    // 3. Invalid selection_mode rejects cleanly (does not flip project_enabled or invoke handler)
    const callsBeforeInvalid = calls.length;
    await assert.rejects(
      () =>
        dispatchUIAction(
          makeAction("set_course_project", {
            selection_mode: "invalid_mode",
            course_id: "course_parity",
          }),
          handlers,
          liveState
        ),
      /Unsupported project selection_mode/
    );
    assert.equal(liveState.project_enabled, false);
    assert.equal(liveState.project_frozen, false);
    assert.equal(liveState.project_selection_mode, "none");
    assert.equal(calls.length, callsBeforeInvalid);

    // 4. Case-insensitive valid selection_mode ("  SUGGESTED  ") does NOT leak suggestionId into project_title
    await dispatchUIAction(
      makeAction("set_course_project", {
        selection_mode: "  SUGGESTED  ",
        suggestion_id: "sug_1",
        course_id: "course_parity",
      }),
      handlers,
      liveState
    );
    assert.equal(liveState.project_enabled, true);
    assert.equal(liveState.project_selection_mode, "suggested");
    assert.equal(liveState.project_suggestion_id, "sug_1");
    assert.equal(liveState.project_title, "");
    assert.deepEqual(calls.at(-1), {
      name: "setCourseProject",
      args: [
        {
          enabled: true,
          selectionMode: "suggested",
          suggestionId: "sug_1",
          courseId: "course_parity",
        },
      ],
    });

    // 5. Switching suggested -> custom without custom_title clears suggestion_id and leaves project_title empty
    await dispatchUIAction(
      makeAction("set_course_project", {
        enabled: true,
        selection_mode: "custom",
        course_id: "course_parity",
      }),
      handlers,
      liveState
    );
    assert.equal(liveState.project_selection_mode, "custom");
    assert.equal(liveState.project_suggestion_id, "");
    assert.equal(liveState.project_title, "");

    // 6. Custom title set -> freeze/unfreeze preserves title -> switch to suggested without custom_title clears title and never leaks suggestionId
    await dispatchUIAction(
      makeAction("set_course_project", {
        enabled: true,
        selection_mode: "custom",
        custom_title: "Custom App",
        course_id: "course_parity",
      }),
      handlers,
      liveState
    );
    assert.equal(liveState.project_title, "Custom App");

    await dispatchUIAction(
      makeAction("set_course_project", {
        enabled: false,
        course_id: "course_parity",
      }),
      handlers,
      liveState
    );
    assert.equal(liveState.project_frozen, true);
    assert.equal(liveState.project_title, "Custom App");

    await dispatchUIAction(
      makeAction("set_course_project", {
        enabled: true,
        selection_mode: "custom",
        course_id: "course_parity",
      }),
      handlers,
      liveState
    );
    assert.equal(liveState.project_frozen, false);
    assert.equal(liveState.project_title, "Custom App");

    await dispatchUIAction(
      makeAction("set_course_project", {
        enabled: true,
        selection_mode: "suggested",
        suggestion_id: "sug_2",
        course_id: "course_parity",
      }),
      handlers,
      liveState
    );
    assert.equal(liveState.project_selection_mode, "suggested");
    assert.equal(liveState.project_suggestion_id, "sug_2");
    assert.equal(liveState.project_title, "");
  });

  it("rejects non-string or blank selection_mode and { enabled: true, selection_mode: 'none' } while keeping omitted selection_mode freeze/unfreeze/toggle functional", async () => {
    const liveState = createDefaultUIActionLiveState({
      course_id: "course_guard",
      project_enabled: false,
      project_frozen: false,
      project_selection_mode: "none",
      project_suggestion_id: "",
      project_title: "",
    });
    const { handlers, calls } = createSpyHandlers(liveState);
    const projectCallCount = () =>
      calls.filter((c) => c.name === "setCourseProject").length;

    // 1. Non-string and empty/whitespace selection_mode values must reject cleanly
    const badSelectionModes: unknown[] = [123, {}, [], true, null, "", "   "];
    for (const badSel of badSelectionModes) {
      const beforeCalls = projectCallCount();
      await assert.rejects(() =>
        dispatchUIAction(
          makeAction("set_course_project", {
            selection_mode: badSel,
            course_id: "course_guard",
          }),
          handlers,
          liveState
        )
      );
      assert.equal(liveState.project_enabled, false);
      assert.equal(liveState.project_frozen, false);
      assert.equal(liveState.project_selection_mode, "none");
      assert.equal(projectCallCount(), beforeCalls);

      await assert.rejects(() =>
        dispatchUIAction(
          makeAction("set_course_project", {
            enabled: true,
            selection_mode: badSel,
            course_id: "course_guard",
          }),
          handlers,
          liveState
        )
      );
      assert.equal(liveState.project_enabled, false);
      assert.equal(liveState.project_frozen, false);
      assert.equal(liveState.project_selection_mode, "none");
      assert.equal(projectCallCount(), beforeCalls);
    }

    // 2. Contradictory { enabled: true, selection_mode: "none" } must reject cleanly from disabled state
    const beforeContradictory1 = projectCallCount();
    await assert.rejects(() =>
      dispatchUIAction(
        makeAction("set_course_project", {
          enabled: true,
          selection_mode: "none",
          course_id: "course_guard",
        }),
        handlers,
        liveState
      )
    );
    assert.equal(liveState.project_enabled, false);
    assert.equal(liveState.project_frozen, false);
    assert.equal(liveState.project_selection_mode, "none");
    assert.equal(projectCallCount(), beforeContradictory1);

    // 3. Omitted selection_mode with {} toggles project_enabled cleanly
    await dispatchUIAction(
      makeAction("set_course_project", {}),
      handlers,
      liveState
    );
    assert.equal(liveState.project_enabled, true);
    assert.equal(liveState.project_frozen, false);
    assert.deepEqual(calls.at(-1), {
      name: "setCourseProject",
      args: [{ enabled: true, courseId: "course_guard" }],
    });

    await dispatchUIAction(
      makeAction("set_course_project", {}),
      handlers,
      liveState
    );
    assert.equal(liveState.project_enabled, false);
    assert.equal(liveState.project_frozen, false);

    // 4. Active custom project: freeze ({ enabled: false }) -> contradictory { enabled: true, selection_mode: "NONE" } rejects -> unfreeze ({ enabled: true })
    await dispatchUIAction(
      makeAction("set_course_project", {
        enabled: true,
        selection_mode: "custom",
        custom_title: "Autonomous Drone Nav",
        course_id: "course_guard",
      }),
      handlers,
      liveState
    );
    assert.equal(liveState.project_enabled, true);
    assert.equal(liveState.project_selection_mode, "custom");
    assert.equal(liveState.project_title, "Autonomous Drone Nav");

    const beforeContradictory2 = projectCallCount();
    await assert.rejects(() =>
      dispatchUIAction(
        makeAction("set_course_project", {
          enabled: true,
          selection_mode: "  NONE  ",
          course_id: "course_guard",
        }),
        handlers,
        liveState
      )
    );
    assert.equal(liveState.project_enabled, true);
    assert.equal(liveState.project_selection_mode, "custom");
    assert.equal(liveState.project_title, "Autonomous Drone Nav");
    assert.equal(projectCallCount(), beforeContradictory2);

    await dispatchUIAction(
      makeAction("set_course_project", {
        enabled: false,
        course_id: "course_guard",
      }),
      handlers,
      liveState
    );
    assert.equal(liveState.project_enabled, false);
    assert.equal(liveState.project_frozen, true);
    assert.equal(liveState.project_selection_mode, "custom");
    assert.equal(liveState.project_title, "Autonomous Drone Nav");
    assert.deepEqual(calls.at(-1), {
      name: "setCourseProject",
      args: [{ enabled: false, courseId: "course_guard" }],
    });

    await dispatchUIAction(
      makeAction("set_course_project", {
        enabled: true,
        course_id: "course_guard",
      }),
      handlers,
      liveState
    );
    assert.equal(liveState.project_enabled, true);
    assert.equal(liveState.project_frozen, false);
    assert.equal(liveState.project_selection_mode, "custom");
    assert.equal(liveState.project_title, "Autonomous Drone Nav");
    assert.deepEqual(calls.at(-1), {
      name: "setCourseProject",
      args: [{ enabled: true, courseId: "course_guard" }],
    });
  });

  it("GAP-S2-07 & GAP-S2-08a: preserves undoStack on Undo rejection and emits failed (not applied) on invalid Stage 2 UI_ACTION", async () => {
    const liveState = createDefaultUIActionLiveState({
      course_id: "course_t5",
      depth_mode: "deep",
      discipline_category: null,
      project_enabled: false,
      project_frozen: false,
      project_selection_mode: "none",
      project_suggestion_id: "",
      project_title: "",
    });
    const { handlers } = createSpyHandlers(liveState);
    let failDepthCall = false;
    handlers.setDepthMode = async (mode) => {
      if (failDepthCall) {
        throw new Error("Transient HTTP 500 during Undo");
      }
      liveState.depth_mode = mode;
    };

    const emittedResults: Array<{ action_id: string; status: string; error?: string }> = [];
    const ctrl = createUIActionBusController({
      initialParams: {
        userId: "guest_01",
        liveState,
        resolveLiveState: () => liveState,
        handlers,
        sendUIActionResult: (res) => {
          emittedResults.push({
            action_id: res.action_id,
            status: res.status,
            error: res.error,
          });
        },
      },
      deferCommitToExternalSync: true,
    });

    // GAP-S2-08a: Invalid Stage 2 params through handleUIActionEvent must NEVER push undoStack or emit applied
    await ctrl.handleUIActionEvent({
      type: "UI_ACTION",
      payload: { action_id: "inv_disc", op: "set_course_discipline", params: { category: "alchemy" } },
    });
    await ctrl.handleUIActionEvent({
      type: "UI_ACTION",
      payload: { action_id: "inv_sel", op: "set_course_project", params: { selection_mode: "bogus" } },
    });
    await ctrl.handleUIActionEvent({
      type: "UI_ACTION",
      payload: { action_id: "inv_contra", op: "set_course_project", params: { enabled: true, selection_mode: "none" } },
    });
    assert.equal(ctrl.getUndoStack().length, 0);
    assert.equal(emittedResults.length, 3);
    assert.ok(emittedResults.every((r) => r.status === "failed"));

    // Valid null category still succeeds cleanly
    await ctrl.handleUIActionEvent({
      type: "UI_ACTION",
      payload: { action_id: "valid_null", op: "set_course_discipline", params: { category: null } },
    });
    assert.equal(ctrl.getUndoStack().length, 1);
    assert.equal(emittedResults.at(-1)?.status, "applied");
    await ctrl.undoLatest();
    assert.equal(ctrl.getUndoStack().length, 0);

    // GAP-S2-06 + GAP-S2-07: Forward succeeds, then Undo fails transiently -> undoStack preserves entry for retry!
    await ctrl.handleUIActionEvent({
      type: "UI_ACTION",
      payload: { action_id: "depth_ok", op: "set_depth_mode", params: { depth_mode: "express" } },
    });
    assert.equal(ctrl.getUndoStack().length, 1);
    assert.equal(ctrl.getLiveState().depth_mode, "express");

    failDepthCall = true;
    await ctrl.undoLatest();
    assert.equal(ctrl.getUndoStack().length, 1);
    assert.equal(emittedResults.at(-1)?.status, "failed");
    assert.match(emittedResults.at(-1)?.error || "", /Transient HTTP 500/);
    assert.equal(ctrl.getLiveState().depth_mode, "express");

    // Retry Undo once transient error clears -> succeeds & pops stack
    failDepthCall = false;
    await ctrl.undoLatest();
    assert.equal(ctrl.getUndoStack().length, 0);
    assert.equal(emittedResults.at(-1)?.status, "undone");
    assert.equal(ctrl.getLiveState().depth_mode, "deep");
  });
});

describe("Stage 3 Project Studio UIActionOps, Undo & Anti-Ghostwriting", () => {
  it("supports switch_omni_tab('project') and Stage 3 Tier-1 ops with full undo", async () => {
    const liveState = createDefaultUIActionLiveState({
      course_id: "course_s3",
      active_omni_tab: "scratchpad",
    });
    const { handlers, calls } = createSpyHandlers(liveState);

    // 1. switch_omni_tab to project + undo
    const tabAction = makeAction("switch_omni_tab", { tab: "project" });
    const tabSnap = captureUIUndoSnapshot(tabAction, liveState);
    await dispatchUIAction(tabAction, handlers, liveState);
    assert.equal(liveState.active_omni_tab, "project");
    await restoreUIUndoSnapshot(tabSnap, handlers, liveState);
    assert.equal(liveState.active_omni_tab, "scratchpad");

    // 2. focus_project_milestone + undo
    const focusAction = makeAction("focus_project_milestone", {
      milestone_id: "ms_2",
      switch_tab: true,
    });
    const focusSnap = captureUIUndoSnapshot(focusAction, liveState);
    await dispatchUIAction(focusAction, handlers, liveState);
    assert.equal(liveState.active_project_milestone_id, "ms_2");
    assert.equal(liveState.active_omni_tab, "project");
    await restoreUIUndoSnapshot(focusSnap, handlers, liveState);
    assert.equal(liveState.active_project_milestone_id, "");
    assert.equal(liveState.active_omni_tab, "scratchpad");

    // 3. pin_project_building_block + undo
    const pinAction = makeAction("pin_project_building_block", {
      milestone_id: "ms_2",
      kind: "formula",
      title: "Chain Rule",
      content: "Composite derivative",
      latex: "d(f\\circ g)/dx = f'(g(x))g'(x)",
      section_ref: "Ch 2",
      page_number: 18,
    });
    const pinSnap = captureUIUndoSnapshot(pinAction, liveState);
    await dispatchUIAction(pinAction, handlers, liveState);
    assert.equal(liveState.project_building_blocks?.length, 1);
    assert.equal(liveState.project_building_blocks?.[0]?.source_surface, "tutor");
    await restoreUIUndoSnapshot(pinSnap, handlers, liveState);
    assert.equal(liveState.project_building_blocks?.length, 0);

    // 4. highlight_project_criterion + undo
    const hlAction = makeAction("highlight_project_criterion", {
      milestone_id: "ms_2",
      criterion_index: 1,
      criterion_text: "Prove error bound",
      socratic_question: "Which norm inequality bounds the residual?",
    });
    const hlSnap = captureUIUndoSnapshot(hlAction, liveState);
    await dispatchUIAction(hlAction, handlers, liveState);
    assert.equal(liveState.highlighted_project_criterion?.criterion_index, 1);
    assert.equal(
      liveState.highlighted_project_criterion?.socratic_question,
      "Which norm inequality bounds the residual?"
    );
    await restoreUIUndoSnapshot(hlSnap, handlers, liveState);
    assert.equal(liveState.highlighted_project_criterion, null);
    assert.ok(calls.some((c) => c.name === "restoreProjectStudioActionState"));
  });

  it("rejects any forbidden ghostwriting ops in normalizeClientUIAction and dispatchUIAction", async () => {
    const liveState = createDefaultUIActionLiveState();
    const { handlers } = createSpyHandlers(liveState);
    for (const ghostOp of [
      "write_project_draft",
      "edit_draft_content",
      "overwrite_project_draft",
      "force_complete_milestone",
      "set_milestone_completed",
      "update_deliverable_draft",
    ]) {
      assert.equal(
        normalizeClientUIAction({ op: ghostOp, params: { draft_content: "cheat" } }),
        null
      );
      await assert.rejects(async () => {
        await dispatchUIAction(
          {
            action_id: `ghost_${ghostOp}`,
            op: ghostOp as UIActionOp,
            params: { draft_content: "cheat" },
            autonomy_tier: UI_AUTONOMY_TIERS.AUTO_UNDO,
            requires_confirmation: false,
            reversible: true,
            label: "Ghost",
            reason: "Cheat",
          },
          handlers,
          liveState
        );
      }, /Unsupported UIAction op/);
    }
  });

  it("strips forbidden ghostwriting keys case-insensitively on Stage 3 ops in normalizeClientUIAction", () => {
    for (const op of [
      "focus_project_milestone",
      "pin_project_building_block",
      "highlight_project_criterion",
    ] as const) {
      const normalized = normalizeClientUIAction({
        op,
        params: {
          milestone_id: "ms_1",
          kind: "excerpt",
          title: "Theorem 1",
          content: "Proof idea",
          socratic_question: "Why does the norm bound hold?",
          draft_content: "ghostwritten",
          DRAFT_CONTENT: "GHOSTWRITTEN",
          force_complete: true,
          Force_Complete: true,
          status: "completed",
          Status: "completed",
          is_verified: true,
          IS_VERIFIED: true,
        },
      });
      assert.ok(normalized);
      assert.equal("draft_content" in normalized.params, false);
      assert.equal("DRAFT_CONTENT" in normalized.params, false);
      assert.equal("force_complete" in normalized.params, false);
      assert.equal("Force_Complete" in normalized.params, false);
      assert.equal("status" in normalized.params, false);
      assert.equal("Status" in normalized.params, false);
      assert.equal("is_verified" in normalized.params, false);
      assert.equal("IS_VERIFIED" in normalized.params, false);
      assert.equal(normalized.params.milestone_id, "ms_1");
    }
  });

  it("populates block.title from diagram_spec when pin_project_building_block provides only diagram_spec", async () => {
    const liveState = createDefaultUIActionLiveState({ course_id: "course_s3" });
    const { handlers } = createSpyHandlers(liveState);
    const spec = '{"nodes":[{"id":"A","label":"Premise"}],"edges":[{"from":"A","to":"B"}]}';
    const act = makeAction("pin_project_building_block", {
      kind: "diagram",
      diagram_spec: spec,
    });
    await dispatchUIAction(act, handlers, liveState);
    assert.equal(liveState.project_building_blocks?.length, 1);
    assert.equal(liveState.project_building_blocks?.[0]?.title, spec.slice(0, 60));
    assert.equal(liveState.project_building_blocks?.[0]?.diagram_spec, spec);
  });

  it("truncates fallback pin_project_building_block titles safely without splitting UTF-16 surrogate pairs", async () => {
    const liveState = createDefaultUIActionLiveState({ course_id: "course_s3" });
    const { handlers } = createSpyHandlers(liveState);
    const loneSurrogateRe =
      /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/;

    // 59 ASCII chars + 2-unit UTF-16 emoji "🚀" straddling index 59..60 across content, latex, and diagram_spec
    const boundaryStr = "A".repeat(59) + "🚀" + "B".repeat(20);
    await dispatchUIAction(
      makeAction("pin_project_building_block", {
        kind: "excerpt",
        content: boundaryStr,
      }),
      handlers,
      liveState
    );
    await dispatchUIAction(
      makeAction("pin_project_building_block", {
        kind: "formula",
        latex: boundaryStr,
      }),
      handlers,
      liveState
    );
    await dispatchUIAction(
      makeAction("pin_project_building_block", {
        kind: "diagram",
        diagram_spec: boundaryStr,
      }),
      handlers,
      liveState
    );

    // 58 ASCII chars + "🚀" fits cleanly inside 60 code units without dropping the pair
    const exactFitStr = "A".repeat(58) + "🚀" + "B".repeat(20);
    await dispatchUIAction(
      makeAction("pin_project_building_block", {
        kind: "diagram",
        diagram_spec: exactFitStr,
      }),
      handlers,
      liveState
    );

    const blocks = liveState.project_building_blocks || [];
    assert.equal(blocks.length, 4);
    for (let i = 0; i < 3; i++) {
      assert.equal(loneSurrogateRe.test(blocks[i].title), false);
      assert.equal(blocks[i].title, "A".repeat(59));
    }
    assert.equal(loneSurrogateRe.test(blocks[3].title), false);
    assert.equal(blocks[3].title, "A".repeat(58) + "🚀");
  });

  it("executes queued Stage 3 burst via createUIActionBusController and restores cleanly via reverse Undo", async () => {
    const liveState = createDefaultUIActionLiveState({
      course_id: "course_s3",
      active_omni_tab: "scratchpad",
      active_project_milestone_id: "ms_1",
      highlighted_project_criterion: null,
      project_building_blocks: [],
    });
    const { handlers } = createSpyHandlers(liveState);
    const bus = createUIActionBusController({
      initialParams: {
        userId: "u1",
        language: "en",
        liveState,
        resolveLiveState: () => liveState,
        handlers,
        sendUIActionConfirm: () => {},
        sendUIActionResult: () => {},
      },
      deferCommitToExternalSync: true,
    });

    await Promise.all([
      bus.handleUIActionEvent({
        type: "UI_ACTION",
        payload: makeAction("focus_project_milestone", {
          milestone_id: "ms_2",
          switch_tab: true,
        }),
      }),
      bus.handleUIActionEvent({
        type: "UI_ACTION",
        payload: makeAction("pin_project_building_block", {
          milestone_id: "ms_2",
          kind: "formula",
          title: "Euler Formula",
          content: "Complex exponential",
          latex: "e^{i\\pi}+1=0",
        }),
      }),
      bus.handleUIActionEvent({
        type: "UI_ACTION",
        payload: makeAction("highlight_project_criterion", {
          milestone_id: "ms_2",
          criterion_index: 0,
          criterion_text: "Derive boundary condition",
          socratic_question: "Which identity relates cos and sin here?",
        }),
      }),
    ]);

    assert.equal(bus.getLiveState().active_omni_tab, "project");
    assert.equal(bus.getLiveState().active_project_milestone_id, "ms_2");
    assert.equal(bus.getLiveState().project_building_blocks?.length, 1);
    assert.equal(bus.getLiveState().highlighted_project_criterion?.criterion_index, 0);
    assert.equal(bus.getUndoStack().length, 3);

    await bus.undoLatest();
    assert.equal(bus.getLiveState().highlighted_project_criterion, null);
    assert.equal(bus.getLiveState().project_building_blocks?.length, 1);

    await bus.undoLatest();
    assert.equal(bus.getLiveState().project_building_blocks?.length, 0);

    await bus.undoLatest();
    assert.equal(bus.getLiveState().active_project_milestone_id, "ms_1");
    assert.equal(bus.getLiveState().active_omni_tab, "scratchpad");
  });

  it("fires at most 1 delete per persisted block across restoreProjectBuildingBlocks and restoreProjectStudioActionState using synchronous coursesRef lookup", async () => {
    const persistedBlock = {
      block_id: "blk_srv_1",
      milestone_id: "ms_1",
      kind: "formula" as const,
      title: "Gauss Divergence",
      content: "Flux integral identity",
      latex: "\\iiint_V (\\nabla \\cdot F) dV = \\iint_{\\partial V} F \\cdot dS",
      diagram_spec: "",
      source_surface: "tutor" as const,
      section_ref: "3.2 Divergence",
      page_number: 88,
      source_file: "calc.pdf",
      created_at_ms: 1000,
    };
    const optimisticBlock = {
      ...persistedBlock,
      block_id: "blk_opt_2",
      title: "Pending Local Pin",
    };

    const liveState = createDefaultUIActionLiveState({
      course_id: "course_s3",
      active_omni_tab: "project",
      active_project_milestone_id: "ms_1",
      project_building_blocks: [persistedBlock, optimisticBlock],
    });

    const snapshot = captureUIUndoSnapshot(
      makeAction("pin_project_building_block", {
        milestone_id: "ms_1",
        kind: "formula",
        title: "Gauss Divergence",
      }),
      {
        ...liveState,
        project_building_blocks: [],
      }
    );

    // Simulate App.tsx synchronous coursesRef store vs render-lagged activeCourseRef
    let coursesRef = [
      {
        course_id: "course_s3",
        project_state: {
          workspace: {
            project_id: "proj_s3",
            building_blocks: [persistedBlock, optimisticBlock],
          },
        },
      },
    ];
    const deleteCalls: string[] = [];

    const syncDeleteAndUpdate = (blocks: typeof liveState.project_building_blocks) => {
      const wsBeforeUndo = coursesRef.find((c) => c.course_id === "course_s3")?.project_state
        ?.workspace;
      const keptIds = new Set((blocks || []).map((b) => b.block_id));
      const removedPersisted = (wsBeforeUndo?.building_blocks || []).filter(
        (b) =>
          b.block_id && !b.block_id.startsWith("blk_opt_") && !keptIds.has(b.block_id)
      );
      coursesRef = coursesRef.map((c) =>
        c.course_id === "course_s3"
          ? {
              ...c,
              project_state: {
                ...c.project_state,
                workspace: {
                  ...c.project_state.workspace,
                  building_blocks: [...(blocks || [])],
                },
              },
            }
          : c
      );
      if (wsBeforeUndo?.project_id) {
        for (const removed of removedPersisted) {
          deleteCalls.push(removed.block_id);
        }
      }
    };

    const { handlers } = createSpyHandlers(liveState);
    handlers.restoreProjectBuildingBlocks = (blocks) => {
      syncDeleteAndUpdate(blocks);
    };
    handlers.restoreProjectStudioActionState = ({ buildingBlocks }) => {
      syncDeleteAndUpdate(buildingBlocks);
    };

    await restoreUIUndoSnapshot(snapshot, handlers, liveState);

    assert.deepEqual(deleteCalls, ["blk_srv_1"]);
    assert.deepEqual(
      coursesRef[0].project_state.workspace.building_blocks,
      []
    );
  });
});

