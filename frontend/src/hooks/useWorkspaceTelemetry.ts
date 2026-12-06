import { useCallback, useEffect, useRef } from "react";
import type {
  ActiveLessonSession,
  BoardTelemetry,
  CourseViewMode,
  DisciplineCategory,
  GraphTelemetry,
  InteractiveSimulationData,
  LiveWorkspaceTelemetry,
  OmniBoardTab,
  ProjectStudioTelemetry,
  QuizQuestionItem,
  QuizSubMode,
  QuizTelemetry,
  ReaderTelemetry,
  SimulationTelemetry,
  GradingResultData,
  BoardStateData,
} from "../types";
import {
  buildWorkspaceTelemetrySnapshot,
  createDefaultBoardTelemetry,
  createDefaultGraphTelemetry,
  createDefaultQuizTelemetry,
  createDefaultReaderTelemetry,
  createDefaultSimulationTelemetry,
  sanitizeNonNegInt,
  serializeTelemetryTransitionKey,
} from "../utils/workspaceTelemetry";

export interface UseWorkspaceTelemetryParams {
  userId: string;
  language: "vi" | "en";
  studioTheme: "swiss" | "sage" | "ivory" | "slate" | "dark";
  courseId: string;
  documentName: string;
  sectionName: string;
  subsectionIdx: number;
  courseViewMode: CourseViewMode;
  depthMode: "deep" | "express";
  disciplineCategory?: DisciplineCategory | null;
  projectEnabled?: boolean;
  projectFrozen?: boolean;
  projectTitle?: string | null;
  activeTab: OmniBoardTab;
  quizSubMode: QuizSubMode;
  stageLock: "auto" | "dialogue" | "split" | "board";
  isTutorCollapsed: boolean;
  isReaderOpen: boolean;
  boardState: BoardStateData;
  activeBoardItemId: string;
  quizQuestions: QuizQuestionItem[];
  gradingResult: GradingResultData | null;
  dueFsrsCount: number;
  simulation: InteractiveSimulationData | null;
  latestWidgetState: Record<string, Record<string, unknown>>;
  activeSession: ActiveLessonSession | null;
  projectStudio?: Partial<ProjectStudioTelemetry> | null;
  onSyncWorkspaceTelemetry?: (
    userId: string,
    snapshot: LiveWorkspaceTelemetry
  ) => void;
  debounceMs?: number;
}

export interface UseWorkspaceTelemetryResult {
  getTelemetrySnapshot: () => LiveWorkspaceTelemetry;
  reportReaderTelemetry: (patch: Partial<ReaderTelemetry>) => void;
  reportBoardTelemetry: (board: BoardTelemetry) => void;
  reportGraphTelemetry: (graph: GraphTelemetry) => void;
  reportQuizTelemetry: (quiz: Partial<QuizTelemetry>) => void;
  reportSimulationTelemetry: (sim: SimulationTelemetry) => void;
  flushWorkspaceTelemetry: () => void;
}

function resolveSheetKindFromBoardState(
  boardState: BoardStateData
): "teacher" | "side" | "student" {
  const sheets = boardState.sheets || [];
  const activeId = boardState.active_sheet_id || sheets[0]?.sheet_id || "";
  const activeSheet =
    sheets.find((s) => s.sheet_id === activeId) || sheets[0] || null;
  if (
    activeSheet?.sheet_kind === "student" ||
    activeSheet?.sheet_kind === "side" ||
    activeSheet?.sheet_kind === "teacher"
  ) {
    return activeSheet.sheet_kind;
  }
  if (activeId.startsWith("stu_sheet_")) return "student";
  if (
    activeId.startsWith("sheet_side_") ||
    (activeSheet?.title || "").startsWith("Nháp phụ:") ||
    (activeSheet?.title || "").startsWith("Side:")
  ) {
    return "side";
  }
  return "teacher";
}

export function useWorkspaceTelemetry(
  params: UseWorkspaceTelemetryParams
): UseWorkspaceTelemetryResult {
  const latestParamsRef = useRef<UseWorkspaceTelemetryParams>(params);
  useEffect(() => {
    latestParamsRef.current = params;
  });

  const readerRef = useRef<ReaderTelemetry>(createDefaultReaderTelemetry());
  const boardExtraRef = useRef<BoardTelemetry>(createDefaultBoardTelemetry());
  const hasBoardBridgeRef = useRef<boolean>(false);
  const graphRef = useRef<GraphTelemetry>(createDefaultGraphTelemetry());
  const quizExtraRef = useRef<QuizTelemetry>(createDefaultQuizTelemetry());
  const hasQuizBridgeRef = useRef<boolean>(false);
  const simRef = useRef<SimulationTelemetry>(createDefaultSimulationTelemetry());
  const hasSimBridgeRef = useRef<boolean>(false);

  const lastTransitionKeyRef = useRef<string>("");
  const debounceTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const getTelemetrySnapshot = useCallback((): LiveWorkspaceTelemetry => {
    const p = latestParamsRef.current;

    const sheets = p.boardState.sheets || [];
    const fallbackSheetId =
      p.boardState.active_sheet_id || sheets[0]?.sheet_id || "";
    const bridgedSheetId =
      hasBoardBridgeRef.current &&
      boardExtraRef.current.active_sheet_id &&
      sheets.some((s) => s.sheet_id === boardExtraRef.current.active_sheet_id)
        ? boardExtraRef.current.active_sheet_id
        : fallbackSheetId;
    const activeSheet =
      sheets.find((s) => s.sheet_id === bridgedSheetId) || sheets[0] || null;
    const resolvedSheetKind =
      hasBoardBridgeRef.current &&
      bridgedSheetId === boardExtraRef.current.active_sheet_id
        ? boardExtraRef.current.active_sheet_kind
        : resolveSheetKindFromBoardState({
            ...p.boardState,
            active_sheet_id: bridgedSheetId,
          });

    const resolvedBoard: BoardTelemetry = {
      active_sheet_id: activeSheet?.sheet_id || bridgedSheetId,
      active_sheet_kind: resolvedSheetKind,
      active_item_id:
        (hasBoardBridgeRef.current ? boardExtraRef.current.active_item_id : "") ||
        p.activeBoardItemId ||
        "",
      sheets_count: sheets.length,
      items_count: activeSheet?.items?.length || 0,
      drawing_mode:
        p.activeTab === "scratchpad" && hasBoardBridgeRef.current
          ? boardExtraRef.current.drawing_mode
          : false,
    };

    const resolvedQuiz: QuizTelemetry = hasQuizBridgeRef.current
      ? {
          ...quizExtraRef.current,
          total_questions: p.quizQuestions.length,
          is_graded: Boolean(p.gradingResult),
          score: p.gradingResult ? p.gradingResult.score : null,
          due_fsrs_count: sanitizeNonNegInt(p.dueFsrsCount),
        }
      : {
          ...createDefaultQuizTelemetry(),
          total_questions: p.quizQuestions.length,
          current_question_text: p.quizQuestions[0]?.question || "",
          is_graded: Boolean(p.gradingResult),
          score: p.gradingResult ? p.gradingResult.score : null,
          due_fsrs_count: sanitizeNonNegInt(p.dueFsrsCount),
        };

    const activeSimId = p.simulation?.simulation_id || "";
    const resolvedSimulation: SimulationTelemetry = activeSimId
      ? {
          active_simulation_id: activeSimId,
          title: p.simulation?.title || "",
          widget_values:
            hasSimBridgeRef.current &&
            simRef.current.active_simulation_id === activeSimId
              ? simRef.current.widget_values
              : (p.latestWidgetState[activeSimId] ?? {}),
        }
      : {
          active_simulation_id: "",
          title: "",
          widget_values: {},
        };

    const resolvedReader: ReaderTelemetry = p.isReaderOpen
      ? { ...readerRef.current, is_open: true }
      : createDefaultReaderTelemetry();

    return buildWorkspaceTelemetrySnapshot({
      captured_at_ms: Date.now(),
      user_id: p.userId,
      language: p.language,
      studio_theme: p.studioTheme,
      course_id: p.courseId,
      document_name: p.documentName,
      section_name: p.sectionName,
      subsection_idx: p.subsectionIdx,
      course_view_mode: p.courseViewMode,
      depth_mode: p.depthMode,
      discipline_category: p.disciplineCategory ?? null,
      project_enabled: Boolean(p.projectEnabled),
      project_frozen: Boolean(p.projectFrozen),
      project_title: p.projectTitle ?? null,
      active_tab: p.activeTab,
      quiz_sub_mode: p.quizSubMode,
      stage_lock: p.stageLock,
      is_tutor_collapsed: p.isTutorCollapsed,
      reader: resolvedReader,
      board: resolvedBoard,
      graph: graphRef.current,
      quiz: resolvedQuiz,
      simulation: resolvedSimulation,
      lesson: {
        has_active_session: Boolean(p.activeSession),
        status: p.activeSession?.status || "",
        current_step_idx: p.activeSession?.current_step_idx ?? 0,
        total_steps: p.activeSession?.total_steps ?? 0,
        paused_concept: p.activeSession?.paused_concept || "",
      },
      project_studio: p.projectStudio ?? null,
    });
  }, []);

  const scheduleSyncIfTransitioned = useCallback(() => {
    const sync = latestParamsRef.current.onSyncWorkspaceTelemetry;
    if (!sync) return;
    const snapshot = getTelemetrySnapshot();
    const key = serializeTelemetryTransitionKey(snapshot);
    if (key === lastTransitionKeyRef.current) {
      return;
    }
    if (debounceTimerRef.current) {
      clearTimeout(debounceTimerRef.current);
    }
    const waitMs = latestParamsRef.current.debounceMs ?? 400;
    debounceTimerRef.current = setTimeout(() => {
      debounceTimerRef.current = null;
      const latestSnap = getTelemetrySnapshot();
      const latestKey = serializeTelemetryTransitionKey(latestSnap);
      if (latestKey === lastTransitionKeyRef.current) return;
      lastTransitionKeyRef.current = latestKey;
      latestParamsRef.current.onSyncWorkspaceTelemetry?.(
        latestSnap.user_id,
        latestSnap
      );
    }, waitMs);
  }, [getTelemetrySnapshot]);

  const flushWorkspaceTelemetry = useCallback(() => {
    if (debounceTimerRef.current) {
      clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    const sync = latestParamsRef.current.onSyncWorkspaceTelemetry;
    if (!sync) return;
    const snap = getTelemetrySnapshot();
    lastTransitionKeyRef.current = serializeTelemetryTransitionKey(snap);
    sync(snap.user_id, snap);
  }, [getTelemetrySnapshot]);

  useEffect(() => {
    if (!params.isReaderOpen) {
      readerRef.current = createDefaultReaderTelemetry();
    } else {
      readerRef.current = { ...readerRef.current, is_open: true };
    }
  }, [params.isReaderOpen]);

  useEffect(() => {
    scheduleSyncIfTransitioned();
  }, [
    params.userId,
    params.language,
    params.studioTheme,
    params.courseId,
    params.documentName,
    params.sectionName,
    params.subsectionIdx,
    params.courseViewMode,
    params.depthMode,
    params.disciplineCategory,
    params.projectEnabled,
    params.projectFrozen,
    params.projectTitle,
    params.activeTab,
    params.quizSubMode,
    params.stageLock,
    params.isTutorCollapsed,
    params.isReaderOpen,
    params.boardState,
    params.activeBoardItemId,
    params.quizQuestions,
    params.gradingResult,
    params.dueFsrsCount,
    params.simulation,
    params.activeSession,
    params.projectStudio,
    scheduleSyncIfTransitioned,
  ]);

  useEffect(() => {
    return () => {
      if (debounceTimerRef.current) {
        clearTimeout(debounceTimerRef.current);
        debounceTimerRef.current = null;
      }
    };
  }, []);

  const reportReaderTelemetry = useCallback(
    (patch: Partial<ReaderTelemetry>) => {
      readerRef.current = {
        ...readerRef.current,
        ...patch,
        is_open: latestParamsRef.current.isReaderOpen ? (patch.is_open ?? true) : false,
      };
      scheduleSyncIfTransitioned();
    },
    [scheduleSyncIfTransitioned]
  );

  const reportBoardTelemetry = useCallback(
    (board: BoardTelemetry) => {
      hasBoardBridgeRef.current = true;
      boardExtraRef.current = board;
      scheduleSyncIfTransitioned();
    },
    [scheduleSyncIfTransitioned]
  );

  const reportGraphTelemetry = useCallback(
    (graph: GraphTelemetry) => {
      graphRef.current = graph;
      scheduleSyncIfTransitioned();
    },
    [scheduleSyncIfTransitioned]
  );

  const reportQuizTelemetry = useCallback(
    (quiz: Partial<QuizTelemetry>) => {
      hasQuizBridgeRef.current = true;
      quizExtraRef.current = {
        ...quizExtraRef.current,
        ...quiz,
      };
      scheduleSyncIfTransitioned();
    },
    [scheduleSyncIfTransitioned]
  );

  const reportSimulationTelemetry = useCallback(
    (sim: SimulationTelemetry) => {
      hasSimBridgeRef.current = true;
      simRef.current = sim;
      scheduleSyncIfTransitioned();
    },
    [scheduleSyncIfTransitioned]
  );

  return {
    getTelemetrySnapshot,
    reportReaderTelemetry,
    reportBoardTelemetry,
    reportGraphTelemetry,
    reportQuizTelemetry,
    reportSimulationTelemetry,
    flushWorkspaceTelemetry,
  };
}
