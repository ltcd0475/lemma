import React, { useState, useEffect, useRef, useCallback, useMemo } from "react";
import { CheckCircle2, PanelLeftClose, PanelLeftOpen, Send, Target, X } from "lucide-react";
import { AppHeader } from "./components/layout/AppHeader";
import { LemmaAvatar } from "./components/common/LemmaAvatar";
import { CourseUploadModal } from "./components/canvas/CourseUploadModal";
import { MainCanvas, type OmniBoardTab } from "./components/canvas/MainCanvas";
import type {
  HighlightedProjectCriterionState,
  ProjectChapterJumpTarget,
} from "./components/canvas/ProjectStudioPanel";
import type { SimulationParamSyncRequest } from "./components/canvas/SimulationSandbox";
import type { ReaderJumpTarget } from "./components/canvas/StudentReferenceReader";
import { UIActionConfirmModal } from "./components/common/UIActionConfirmModal";
import { UIActionUndoBar } from "./components/common/UIActionUndoBar";
import { TutorCompanion } from "./components/tutor/TutorCompanion";
import { ImplicitHintBanner } from "./components/tutor/ImplicitHintBanner";
import { useGuidedStepper } from "./hooks/useGuidedStepper";
import { useWorkspaceTelemetry } from "./hooks/useWorkspaceTelemetry";
import { useImplicitObserver } from "./hooks/useImplicitObserver";
import { useUIActionBus } from "./hooks/useUIActionBus";
import type {
  CourseStage2LiveState,
  UIActionHandlers,
  UIActionLiveState,
} from "./services/uiActionDispatcher";
import {
  clearActiveSession,
  clearChatHistory,
  DEFAULT_USER_ID,
  deleteCourse,
  deleteDocument,
  deleteProjectBuildingBlockApi,
  deleteProviderKey,
  deleteUserProfile,
  exportProjectPortfolioApi,
  fetchActiveSession,
  fetchChatHistory,
  fetchCourseDetails,
  fetchCourseGraph,
  fetchCourseMode,
  fetchCourseProject,
  fetchCourses,
  fetchDocumentBriefing,
  fetchDocumentDetails,
  fetchDocumentGraph,
  fetchDocuments,
  fetchDocumentSections,
  fetchDueFsrsCards,
  fetchHealth,
  fetchIngestionStatus,
  fetchProjectStudioWorkspace,
  fetchProjectSuggestions,
  fetchUsers,
  IS_WEB_DEMO_MODE,
  generateQuiz,
  generateSectionSimulation,
  gradeQuiz,
  markConceptsLearned,
  pinProjectBuildingBlockApi,
  prioritizeDocumentSection,
  resetUserProfile,
  saveProjectStudioDraft,
  selectCourseProject,
  sendChatMessage,
  setUserLanguage,
  submitFsrsReview,
  submitProjectDeliverable,
  switchCourseMode,
  syncProjectStudioChapters,
  toggleCourseProject,
  updateCourse,
  updateCourseDiscipline,
  upsertUserProfile,
} from "./services/api";
import { detectSpeechLang, useI18n, type AppLanguage } from "./i18n";
import { createWebSocketClient } from "./services/ws";
import {
  appendLiveNarrationToBoard,
  applyBoardActionsClient,
  buildProjectPortfolioMarkdown,
  buildStudySheetMarkdown,
  createInitialBoardState,
  removeBoardItemClient,
  removeBoardSheetClient,
  visualActionToBoardActionClient,
} from "./utils/boardState";
import {
  applyGuardedProjectSuggestionsState,
  applyGuardedStage2CourseState,
  computeProjectActionPlan,
  computeStage2MergeGuardFlags,
  deriveProjectSelectionUndoMeta,
  getDisciplineLabel,
  guardCourseListStage2Fields,
  mergeCourseModeAndProject,
  mergeGuardedCourseDetails,
  mergeLocalizedProjectStatePreservingUserContent,
  mergeLocalizedProjectWorkspacePreservingUserContent,
  patchCourseBgExtractionFields,
  patchCourseDepthModeFields,
  patchCourseDisciplineFields,
  readStage2SeqSnapshot,
  resolveEffectiveCourseDepth,
  resolveEffectiveDisciplineCategory,
  type PinToProjectBlockInput,
  type Stage2SeqSnapshot,
} from "./utils/stage2CourseState";
import { truncateTelemetryText } from "./utils/workspaceTelemetry";
import type {
  ActiveLessonSession,
  BgExtractionStatus,
  BoardActionItem,
  BoardSnapshotData,
  BoardStateData,
  ChatHistoryTurnItem,
  ChatMessage,
  CourseModeState,
  CourseNavigateTarget,
  CourseProjectState,
  CourseWorkspaceItem,
  CurriculumStepItem,
  DeliverableCitation,
  DepthMode,
  DisciplineCategory,
  DocumentDetails,
  DocumentSummary,
  FsrsDueCardItem,
  GradingResultData,
  GraphScope,
  HealthStatus,
  ImplicitObservationPayload,
  IngestionStatusData,
  InteractiveSimulationData,
  ProjectBuildingBlock,
  ProjectSelectionMode,
  ProjectStudioTelemetry,
  ProjectStudioWorkspace,
  ProjectSubmissionRevision,
  KnowledgeGraphData,
  LessonSummaryCardData,
  MatchedCourseRef,
  PlayheadCommitPayload,
  PrerequisiteCheckPayload,
  QuizQuestionItem,
  SectionDetail,
  SourceBriefingData,
  StageDirectivePayload,
  StageLockMode,
  StageMode,
  StudioTheme,
  UIActionWSEvent,
  UserProfileItem,
  VisualActionPayload,
  VisualFigure,
} from "./types";

const StudentReferenceReader = React.lazy(() =>
  import("./components/canvas/StudentReferenceReader").then((m) => ({
    default: m.StudentReferenceReader,
  }))
);

const PROFILE_STORAGE_KEY = "yl_active_user_id";
const AMBIENT_COPILOT_KEY = "yl_ambient_copilot";
const STUDIO_THEME_KEY = "yl_studio_theme";

// Public web demo: every new browser gets its own learner profile instead of the shared default.
const DEMO_MODE = IS_WEB_DEMO_MODE;
const HAD_STORED_PROFILE = (() => {
  try {
    return Boolean(localStorage.getItem(PROFILE_STORAGE_KEY));
  } catch {
    return false;
  }
})();
const INITIAL_DEMO_USER_ID = DEMO_MODE ? `demo_${Math.random().toString(36).slice(2, 10)}` : "";

const MAX_UI_MESSAGES = 120;

const EXERCISE_INTENT_KEYWORDS = [
  "bài tập",
  "cho bài",
  "cho 1 bài",
  "cho một bài",
  "cho em bài",
  "luyện tập",
  "thực hành",
  "đố em",
  "kiểm chứng lại",
  "ví dụ tự làm",
  "thử sức",
  "ra đề",
  "exercise",
  "practice problem",
  "drill",
];

const POP_STUDY_INTENT_KEYWORDS = [
  "học tiếp",
  "dạy tiếp",
  "giảng tiếp",
  "tiếp tục học",
  "tiếp tục bài",
  "tiếp tục mục",
  "vào học",
  "bắt đầu học",
  "bắt đầu giảng",
  "giảng bài",
  "giảng cho em",
  "dạy em",
  "mở lại pop",
  "mở pop",
  "quay lại pop",
  "quay lại bài",
  "continue learning",
  "resume lesson",
  "resume learning",
  "start lesson",
  "teach me",
  "open pop",
  "reopen pop",
  "resume pop",
  "back to lesson",
];

function hasOpenPopStudyIntentClient(text: string): boolean {
  const low = text.trim().toLowerCase();
  if (!low || low.includes("?")) return false;
  return POP_STUDY_INTENT_KEYWORDS.some((kw) => low.includes(kw));
}

function hasExerciseNewIntentClient(text: string): boolean {
  const low = text.trim().toLowerCase();
  return EXERCISE_INTENT_KEYWORDS.some((kw) => low.includes(kw));
}

function formatMathEcho(ans: string): string {
  const s = ans.trim();
  if (!s) return "";
  if (s.includes("$")) return s;
  if (/^\\/.test(s) || (/[\\^_]/.test(s) && !s.includes(" "))) {
    return `$${s}$`;
  }
  return s;
}

function buildClientUserMessage(
  query: string,
  mode: "AUTO_QA" | "GLOBAL_QA" | "LOCAL_QA" | "LEARNING",
  sectionScope: string,
  frameTier: "global" | "course" | "section"
): ChatMessage {
  return {
    id: `usr_${Date.now()}`,
    role: "user",
    content: query,
    timestamp: new Date().toLocaleTimeString(),
    mode,
    metadata: {
      section_scope: sectionScope,
      frame_tier: frameTier,
    },
  };
}

function capUiMessages(items: ChatMessage[]): ChatMessage[] {
  const deduped: ChatMessage[] = [];
  for (const item of items) {
    const prev = deduped[deduped.length - 1];
    const sameTutorDup =
      prev &&
      prev.role === "tutor" &&
      item.role === "tutor" &&
      !prev.metadata?.is_streaming &&
      !prev.metadata?.is_chat_streaming &&
      !item.metadata?.is_streaming &&
      !item.metadata?.is_chat_streaming &&
      prev.content.trim().length > 0 &&
      prev.content.trim() === item.content.trim();
    if (sameTutorDup) {
      deduped[deduped.length - 1] = {
        ...prev,
        ...item,
        metadata: { ...prev.metadata, ...item.metadata },
      };
      continue;
    }
    deduped.push(item);
  }
  return deduped.length > MAX_UI_MESSAGES ? deduped.slice(-MAX_UI_MESSAGES) : deduped;
}

function formatPersistedTimestamp(ts?: number | null, lang: AppLanguage = "vi"): string {
  const fallback = lang === "en" ? "Saved history" : "Lịch sử đã lưu";
  if (!ts || !Number.isFinite(ts)) return fallback;
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return fallback;
  const now = new Date();
  const sameDay =
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate();
  const locale = lang === "en" ? "en-US" : "vi-VN";
  return sameDay
    ? d.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleString(locale, {
        day: "2-digit",
        month: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      });
}

function mapHistoryTurnsToMessages(
  turns: ChatHistoryTurnItem[],
  lang: AppLanguage = "vi"
): ChatMessage[] {
  const out: ChatMessage[] = [];
  turns.forEach((turn, idx) => {
    const baseId = turn.id || `${idx}_${turn.timestamp || 0}`;
    const timeLabel = formatPersistedTimestamp(turn.timestamp, lang);
    const secScope = (turn.section || "").trim();
    const frameTier = secScope
      ? ("section" as const)
      : turn.file
        ? ("course" as const)
        : ("global" as const);
    if (turn.is_lecture) {
      if (turn.answer.trim()) {
        out.push({
          id: `hist_lec_${baseId}`,
          role: "tutor",
          content: turn.answer,
          timestamp: timeLabel,
          mode: "LEARNING",
          metadata: {
            agent_name: "professor",
            restored_history: true,
            section_scope: secScope,
            frame_tier: "section",
          },
        });
      }
      return;
    }
    const qaMode: "LOCAL_QA" | "GLOBAL_QA" = secScope ? "LOCAL_QA" : "GLOBAL_QA";
    if (turn.query.trim()) {
      out.push({
        id: `hist_usr_${baseId}`,
        role: "user",
        content: turn.query,
        timestamp: timeLabel,
        mode: qaMode,
        metadata: {
          section_scope: secScope,
          frame_tier: frameTier,
        },
      });
    }
    if (turn.answer.trim()) {
      out.push({
        id: `hist_asst_${baseId}`,
        role: "tutor",
        content: turn.answer,
        timestamp: timeLabel,
        mode: qaMode,
        metadata: {
          restored_history: true,
          section_scope: secScope,
          frame_tier: frameTier,
        },
      });
    }
  });
  return capUiMessages(out);
}

export const App: React.FC = () => {
  const { lang, setLang, tx } = useI18n();
  const langRef = useRef<AppLanguage>(lang);
  useEffect(() => {
    langRef.current = lang;
  }, [lang]);
  const appliedProfileLangUidRef = useRef<string>("");

  const [activeUserId, setActiveUserId] = useState<string>(() => {
    try {
      return localStorage.getItem(PROFILE_STORAGE_KEY) || INITIAL_DEMO_USER_ID || DEFAULT_USER_ID;
    } catch {
      return INITIAL_DEMO_USER_ID || DEFAULT_USER_ID;
    }
  });
  const [userProfiles, setUserProfiles] = useState<UserProfileItem[]>([]);
  const [dueFsrsCards, setDueFsrsCards] = useState<FsrsDueCardItem[]>([]);
  const [quizSubMode, setQuizSubMode] = useState<"quiz" | "fsrs">("quiz");

  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [courses, setCourses] = useState<CourseWorkspaceItem[]>([]);
  const [selectedCourseId, setSelectedCourseId] = useState<string>("");
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [selectedDocument, setSelectedDocument] = useState<string>("");
  const [uploadModalState, setUploadModalState] = useState<{
    isOpen: boolean;
    mode: "create_course" | "add_to_course";
    courseId: string;
  }>({ isOpen: false, mode: "create_course", courseId: "" });
  const [documentDetails, setDocumentDetails] = useState<DocumentDetails | null>(null);
  const [sections, setSections] = useState<SectionDetail[]>([]);
  const [selectedSection, setSelectedSection] = useState<string>("");
  const [graphData, setGraphData] = useState<KnowledgeGraphData | null>(null);
  const [ingestionStatus, setIngestionStatus] = useState<IngestionStatusData | null>(null);
  const [depthMode, setDepthMode] = useState<DepthMode>("deep");
  const [courseViewMode, setCourseViewMode] = useState<"section" | "course">("section");
  const [activeSubsectionIdx, setActiveSubsectionIdx] = useState<number>(0);
  const [completedSubKeys, setCompletedSubKeys] = useState<string[]>([]);

  const [quizQuestions, setQuizQuestions] = useState<QuizQuestionItem[]>([]);
  const [gradingResult, setGradingResult] = useState<GradingResultData | null>(null);
  const [briefing, setBriefing] = useState<SourceBriefingData | null>(null);
  const [isLoadingQuiz, setIsLoadingQuiz] = useState(false);
  const [isLoadingBriefing, setIsLoadingBriefing] = useState(false);

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streamStatusText, setStreamStatusText] = useState<string>("");
  const [prerequisiteCheck, setPrerequisiteCheck] = useState<PrerequisiteCheckPayload | null>(null);
  const [activeSession, setActiveSession] = useState<ActiveLessonSession | null>(null);
  const [isThinking, setIsThinking] = useState(false);
  const [isLessonStreaming, setIsLessonStreaming] = useState(false);
  const [activeFeedback, setActiveFeedback] = useState<string | null>(null);
  const [simulation, setSimulation] = useState<InteractiveSimulationData | null>(null);
  const [isLoadingSimulation, setIsLoadingSimulation] = useState(false);
  const [latestWidgetState, setLatestWidgetState] = useState<Record<string, Record<string, unknown>>>({});
  const [selectedSocraticBox, setSelectedSocraticBox] = useState<number[] | null>(null);
  const [activeOmniTab, setActiveOmniTab] = useState<OmniBoardTab>("scratchpad");
  const [boardState, setBoardState] = useState<BoardStateData>(() =>
    createInitialBoardState(lang === "en" ? "Sheet 1" : "Tờ nháp 1")
  );
  const [activeBoardItemId, setActiveBoardItemId] = useState<string>("");
  const [composerAnchor, setComposerAnchor] = useState<{ itemId: string; scope: string }>({
    itemId: "",
    scope: "",
  });
  const composerScopeKey = `${selectedDocument}::${selectedSection}`;
  const setComposerAnchoredItemId = useCallback(
    (itemId: string) => {
      setComposerAnchor({ itemId, scope: composerScopeKey });
    },
    [composerScopeKey]
  );
  const [collapsedDraft, setCollapsedDraft] = useState<string>("");
  const [studioTheme, setStudioTheme] = useState<StudioTheme>(() => {
    try {
      const saved = localStorage.getItem(STUDIO_THEME_KEY);
      if (
        saved === "swiss" ||
        saved === "sage" ||
        saved === "ivory" ||
        saved === "slate" ||
        saved === "dark"
      ) {
        return saved;
      }
    } catch {
      // ignore storage failure
    }
    return "swiss";
  });
  const [stageLock, setStageLock] = useState<StageLockMode>("auto");
  const [autoStageCue, setAutoStageCue] = useState<StageMode | null>(null);
  const [timeTravelSnapshot, setTimeTravelSnapshot] = useState<BoardSnapshotData | null>(null);
  const [isReaderOpen, setIsReaderOpen] = useState(false);
  const [isTutorCollapsed, setIsTutorCollapsed] = useState(false);
  const [isTtsEnabled, setIsTtsEnabled] = useState(false);
  const [ambientCopilotEnabled, setAmbientCopilotEnabled] = useState<boolean>(() => {
    try {
      return localStorage.getItem(AMBIENT_COPILOT_KEY) !== "false";
    } catch {
      return true;
    }
  });
  const [isAmbientChecking, setIsAmbientChecking] = useState(false);
  const [readerJumpRequest, setReaderJumpRequest] = useState<ReaderJumpTarget | null>(null);
  const [latestTeacherLoc, setLatestTeacherLoc] = useState<{
    section?: string;
    pageNumber?: number;
    sourceFile?: string;
  } | null>(null);

  const [selectedGraphNodeId, setSelectedGraphNodeId] = useState<string>("");
  const [graphScope, setGraphScope] = useState<GraphScope>("section");
  const [quizAnswers, setQuizAnswers] = useState<Record<string, number>>({});
  const [currentQuizQuestionIdx, setCurrentQuizQuestionIdx] = useState<number>(0);
  const [quizQuestionFocusSeq, setQuizQuestionFocusSeq] = useState<number>(0);
  const [revealedFsrsConceptId, setRevealedFsrsConceptId] = useState<string | null>(null);
  const [courseSearchQuery, setCourseSearchQuery] = useState<string>("");
  const [hubViewMode, setHubViewMode] = useState<"courses" | "projects">("courses");
  const [isContinuationActive, setIsContinuationActive] = useState<boolean>(false);
  const [boardDrawingMode, setBoardDrawingMode] = useState<boolean>(false);
  const [boardSyncSeq, setBoardSyncSeq] = useState<number>(0);
  const [inkCommand, setInkCommand] = useState<{
    seq: number;
    op: "clear";
    sheetId?: string;
    clearedBySheet?: Record<string, number>;
  } | null>(null);
  const [simParamSyncRequest, setSimParamSyncRequest] =
    useState<SimulationParamSyncRequest | null>(null);
  const [isCourseOutlineOpen, setIsCourseOutlineOpen] = useState<boolean>(false);
  const [isProjectPanelOpen, setIsProjectPanelOpen] = useState<boolean>(false);
  const [isUpdatingProject, setIsUpdatingProject] = useState<boolean>(false);
  const [projectSuggestionIdByCourse, setProjectSuggestionIdByCourse] = useState<Record<string, string>>({});
  const [activeProjectMilestoneId, setActiveProjectMilestoneId] = useState<string>("");
  const [highlightedProjectCriterion, setHighlightedProjectCriterion] =
    useState<HighlightedProjectCriterionState | null>(null);
  const [projectPanelTelemetry, setProjectPanelTelemetry] =
    useState<ProjectStudioTelemetry | null>(null);
  const [isLLMModalOpen, setIsLLMModalOpen] = useState<boolean>(false);
  const [llmRefreshSeq, setLlmRefreshSeq] = useState<number>(0);

  const [sessionId] = useState<string>(() => `session_${Math.random().toString(36).substring(2, 9)}`);
  const wsClientRef = useRef<ReturnType<typeof createWebSocketClient> | null>(null);
  const pendingStepRef = useRef<CurriculumStepItem | undefined>(undefined);
  const activeContextRef = useRef({ file: "", section: "" });
  const activeUserRef = useRef<string>(activeUserId);
  const activeContinuationRef = useRef<boolean>(false);
  const isChatComposingRef = useRef<boolean>(false);
  const draftEditLogRef = useRef<Array<{ ts: number; chars: number }>>([]);
  const manualTabSwitchTsRef = useRef<number[]>([]);
  const interactionCountInScopeRef = useRef<number>(0);

  const computeDraftVelocityCpm = useCallback((): { cpm: number; delta60s: number } => {
    const now = Date.now();
    const recent = draftEditLogRef.current.filter((e) => now - e.ts <= 60_000);
    draftEditLogRef.current = recent;
    if (recent.length < 2) {
      const last = recent[recent.length - 1];
      if (last && now - last.ts <= 12_000) return { cpm: 30, delta60s: 1 };
      return { cpm: 0, delta60s: 0 };
    }
    const delta = Math.abs(recent[recent.length - 1].chars - recent[0].chars);
    const spanMin = Math.max(0.15, (recent[recent.length - 1].ts - recent[0].ts) / 60_000);
    return { cpm: Math.round(delta / spanMin), delta60s: recent[recent.length - 1].chars - recent[0].chars };
  }, []);

  const triggerHumanBargeIn = useCallback((reason: string) => {
    if (!activeContinuationRef.current) return;
    activeContinuationRef.current = false;
    setIsContinuationActive(false);
    wsClientRef.current?.sendHumanBargeIn(reason, activeUserRef.current);
  }, []);
  const sectionsRef = useRef<SectionDetail[]>(sections);
  const boardStateRef = useRef<BoardStateData>(boardState);
  const sectionBoardsRef = useRef<Record<string, BoardStateData>>({});
  const loadedDocHistoryKeyRef = useRef<string>("");
  const selectedCourseIdRef = useRef<string>(selectedCourseId);
  const projectSuggestionIdByCourseRef = useRef<Record<string, string>>({});
  const projectDirtyDraftsRef = useRef<Record<string, string>>({});
  const pendingPinBlockIdsRef = useRef<Set<string>>(new Set());
  const activeProjectMilestoneIdRef = useRef<string>("");
  const highlightedProjectCriterionRef = useRef<HighlightedProjectCriterionState | null>(null);
  const stage2MutationSeqRef = useRef<Record<string, number>>({});
  const coursesRef = useRef<CourseWorkspaceItem[]>(courses);
  const updateCoursesState = useCallback(
    (
      updater:
        | CourseWorkspaceItem[]
        | ((prev: CourseWorkspaceItem[]) => CourseWorkspaceItem[])
    ) => {
      if (typeof updater === "function") {
        coursesRef.current = updater(coursesRef.current);
        setCourses((prev) => {
          const next = updater(prev);
          coursesRef.current = next;
          return next;
        });
      } else {
        coursesRef.current = updater;
        setCourses(updater);
      }
    },
    []
  );
  const captureStage2SeqSnapshot = useCallback(
    (courseId: string): Stage2SeqSnapshot =>
      readStage2SeqSnapshot(stage2MutationSeqRef.current, courseId),
    []
  );
  const handleMergeCourseStage2State = useCallback(
    (
      courseId: string,
      modeState?: CourseModeState | null,
      projectState?: CourseProjectState | null,
      capturedSeqs?: Stage2SeqSnapshot
    ) => {
      if (!courseId) return;
      const guard = computeStage2MergeGuardFlags(
        stage2MutationSeqRef.current,
        courseId,
        capturedSeqs
      );
      updateCoursesState((prev) =>
        applyGuardedStage2CourseState(
          prev,
          courseId,
          {
            ...(modeState !== undefined ? { mode_state: modeState } : {}),
            ...(projectState !== undefined ? { project_state: projectState } : {}),
          },
          guard
        )
      );
      if (
        modeState?.depth_mode &&
        courseId === selectedCourseIdRef.current &&
        !guard.preserveDepthMode
      ) {
        setDepthMode(modeState.depth_mode);
      }
    },
    [updateCoursesState]
  );
  const activeCourse = useMemo(
    () => courses.find((c) => c.course_id === selectedCourseId) || null,
    [courses, selectedCourseId]
  );
  const activeCourseRef = useRef<CourseWorkspaceItem | null>(activeCourse);
  const activeChatStreamTargetRef = useRef<{ section: string; tier: "global" | "course" | "section" }>({
    section: "",
    tier: "section",
  });
  useEffect(() => {
    coursesRef.current = courses;
  }, [courses]);
  useEffect(() => {
    selectedCourseIdRef.current = selectedCourseId;
  }, [selectedCourseId]);
  useEffect(() => {
    activeCourseRef.current = activeCourse;
  }, [activeCourse]);
  useEffect(() => {
    activeProjectMilestoneIdRef.current = activeProjectMilestoneId;
  }, [activeProjectMilestoneId]);
  useEffect(() => {
    highlightedProjectCriterionRef.current = highlightedProjectCriterion;
  }, [highlightedProjectCriterion]);

  const updateActiveCourseProjectWorkspace = useCallback(
    (
      courseId: string,
      updater: (
        prevWs: ProjectStudioWorkspace | null | undefined,
        prevProj: CourseProjectState | null | undefined
      ) => ProjectStudioWorkspace | null
    ) => {
      if (!courseId) return;
      updateCoursesState((prev) =>
        prev.map((c) => {
          if (c.course_id !== courseId) return c;
          const prevProj = c.project_state;
          if (!prevProj) return c;
          const nextWs = updater(prevProj.workspace, prevProj);
          if (!nextWs) return c;
          return {
            ...c,
            project_state: {
              ...prevProj,
              workspace: nextWs,
              updated_at_ms: Date.now(),
            },
          };
        })
      );
    },
    [updateCoursesState]
  );
  useEffect(() => {
    document.documentElement.dataset.theme = studioTheme;
    try {
      localStorage.setItem(STUDIO_THEME_KEY, studioTheme);
    } catch {
      // ignore storage failure
    }
  }, [studioTheme]);
  const activeOmniTabRef = useRef<OmniBoardTab>(activeOmniTab);
  const streamingBoardNarrationRef = useRef<{ itemId: string; allowAppend: boolean } | null>(null);
  const isTtsEnabledRef = useRef(false);
  const ambientCopilotRef = useRef(ambientCopilotEnabled);
  const hasMountedAmbientSyncRef = useRef(false);
  const courseViewModeRef = useRef(courseViewMode);
  const simulationRef = useRef(simulation);
  const simSettleTimerRef = useRef<number | null>(null);
  const readerSeqRef = useRef(0);
  const pinSeqRef = useRef(0);
  const inkSeqRef = useRef(0);
  const inkClearedBySheetRef = useRef<Record<string, number>>({});
  const simSyncSeqRef = useRef(0);
  const stepperModeRef = useRef<"lesson" | "chat" | null>(null);
  const deferredSettlementRef = useRef<(() => void) | null>(null);
  const lessonStreamNetworkActiveRef = useRef(false);
  const implicitObsHandlersRef = useRef<Set<(obs: ImplicitObservationPayload) => void>>(
    new Set()
  );
  const subscribeImplicitObservation = useCallback(
    (handler: (obs: ImplicitObservationPayload) => void) => {
      implicitObsHandlersRef.current.add(handler);
      return () => {
        implicitObsHandlersRef.current.delete(handler);
      };
    },
    []
  );
  const uiActionEventHandlersRef = useRef<Set<(ev: UIActionWSEvent) => void>>(
    new Set()
  );
  const subscribeUIActionEvent = useCallback(
    (handler: (ev: UIActionWSEvent) => void) => {
      uiActionEventHandlersRef.current.add(handler);
      return () => {
        uiActionEventHandlersRef.current.delete(handler);
      };
    },
    []
  );
  const syncWorkspaceTelemetryWs = useCallback(
    (uid: string, snapshot: import("./types").LiveWorkspaceTelemetry) => {
      if (wsClientRef.current?.isConnected) {
        wsClientRef.current.sendWorkspaceTelemetry(uid, snapshot);
      }
    },
    []
  );
  const effectiveTelemetryDiscipline = useMemo(
    () =>
      activeCourse?.mode_state
        ? resolveEffectiveDisciplineCategory(activeCourse.mode_state)
        : null,
    [activeCourse]
  );
  const derivedProjectStudioTelemetry = useMemo<ProjectStudioTelemetry | null>(() => {
    const projState = activeCourse?.project_state;
    const ws = projState?.workspace;
    if (!projState?.enabled || !ws) {
      return null;
    }
    const milestones = ws.milestones || [];
    const targetMs =
      (activeProjectMilestoneId
        ? milestones.find((m) => m.milestone_id === activeProjectMilestoneId)
        : undefined) ||
      (ws.active_milestone_id
        ? milestones.find((m) => m.milestone_id === ws.active_milestone_id)
        : undefined) ||
      milestones[0] ||
      null;
    const targetDeliv =
      (projectPanelTelemetry?.active_deliverable_id
        ? targetMs?.deliverables?.find(
            (d) => d.deliverable_id === projectPanelTelemetry.active_deliverable_id
          )
        : undefined) ||
      targetMs?.deliverables?.[0] ||
      null;
    const revisions = targetMs?.revisions || [];
    const latestRev = revisions.length > 0 ? revisions[revisions.length - 1] : null;
    const unmetCount = latestRev?.criteria_results?.length
      ? latestRev.criteria_results.filter((c) => c.status !== "met").length
      : targetMs?.status === "completed"
        ? 0
        : (targetMs?.acceptance_criteria || []).length;
    const draftChars =
      projectPanelTelemetry &&
      projectPanelTelemetry.active_milestone_id === (targetMs?.milestone_id ?? null) &&
      projectPanelTelemetry.active_deliverable_id === (targetDeliv?.deliverable_id ?? null)
        ? projectPanelTelemetry.draft_char_count
        : (targetDeliv?.draft_content || "").length;
    return {
      active_milestone_id: targetMs?.milestone_id ?? null,
      active_milestone_status: targetMs?.status ?? null,
      active_deliverable_id: targetDeliv?.deliverable_id ?? null,
      draft_char_count: draftChars,
      submission_count: revisions.length,
      pinned_blocks_count: (ws.building_blocks || []).length,
      unmet_criteria_count: unmetCount,
      linked_chapter: targetMs?.linked_chapter || "",
    };
  }, [activeCourse?.project_state, activeProjectMilestoneId, projectPanelTelemetry]);
  const workspaceTelemetry = useWorkspaceTelemetry({
    userId: activeUserId,
    language: lang,
    studioTheme,
    courseId: selectedCourseId,
    documentName: selectedDocument,
    sectionName: selectedSection,
    subsectionIdx: activeSubsectionIdx,
    courseViewMode,
    depthMode,
    disciplineCategory: effectiveTelemetryDiscipline,
    projectEnabled: Boolean(activeCourse?.project_state?.enabled),
    projectFrozen: Boolean(activeCourse?.project_state?.frozen),
    projectTitle: activeCourse?.project_state?.workspace?.title ?? null,
    activeTab: activeOmniTab,
    quizSubMode,
    stageLock,
    isTutorCollapsed,
    isReaderOpen,
    boardState,
    activeBoardItemId,
    quizQuestions,
    gradingResult,
    dueFsrsCount: dueFsrsCards.length,
    simulation,
    latestWidgetState,
    activeSession,
    projectStudio: derivedProjectStudioTelemetry,
    onSyncWorkspaceTelemetry: syncWorkspaceTelemetryWs,
  });
  const handleSendMessageRef = useRef<
    ((query: string, mode?: "AUTO_QA" | "GLOBAL_QA" | "LOCAL_QA" | "LEARNING") => Promise<void>) | null
  >(null);
  const uiActionBusRef = useRef<{
    dispatchLocalAction: (rawAction: unknown) => Promise<void>;
  } | null>(null);
  const implicitObserver = useImplicitObserver({
    userId: activeUserId,
    language: lang,
    isThinking,
    isLessonStreaming,
    ambientCopilotEnabled,
    getTelemetrySnapshot: workspaceTelemetry.getTelemetrySnapshot,
    sendTelemetrySignal: (signal) => {
      wsClientRef.current?.sendTelemetrySignal(signal);
    },
    subscribeImplicitObservation,
    onAcceptPrompt: (prompt, obs) => {
      if (Array.isArray(obs?.suggested_ui_actions) && obs.suggested_ui_actions.length > 0) {
        for (const ua of obs.suggested_ui_actions) {
          void uiActionBusRef.current?.dispatchLocalAction(ua);
        }
      }
      void handleSendMessageRef.current?.(prompt, "AUTO_QA");
    },
  });

  useEffect(() => {
    if (appliedProfileLangUidRef.current === activeUserId) return;
    const prof = userProfiles.find((u) => u.user_id === activeUserId);
    if (!prof) return;
    appliedProfileLangUidRef.current = activeUserId;
    if (prof.preferred_language === "en" || prof.preferred_language === "vi") {
      langRef.current = prof.preferred_language;
      setLang(prof.preferred_language);
    }
  }, [activeUserId, userProfiles, setLang]);

  const refreshLocalizationForLanguage = useCallback(
    async (uid: string, nextLang: AppLanguage) => {
      const listSeqSnap = { ...stage2MutationSeqRef.current };
      try {
        const list = await fetchCourses(uid, nextLang);
        if (activeUserRef.current !== uid || langRef.current !== nextLang) return;
        updateCoursesState((prev) => {
          const prevById = new Map(prev.map((c) => [c.course_id, c]));
          const guarded = guardCourseListStage2Fields(list, prev, (cid, field) => {
            const inflight = Boolean(stage2MutationSeqRef.current[`${cid}::${field}_inflight`]);
            const seqAdvanced =
              (stage2MutationSeqRef.current[`${cid}::${field}`] || 0) !==
              (listSeqSnap[`${cid}::${field}`] || 0);
            return inflight || seqAdvanced;
          });
          return guarded.map((c) => {
            const prevCourse = prevById.get(c.course_id);
            if (!prevCourse?.project_state && !c.project_state) return c;
            return {
              ...c,
              project_state: mergeLocalizedProjectStatePreservingUserContent(
                prevCourse?.project_state,
                c.project_state,
                c.course_id === selectedCourseIdRef.current
                  ? projectDirtyDraftsRef.current
                  : {}
              ),
            };
          });
        });
      } catch {
        // Ignore network error during language refresh without wiping local state
      }

      const cid = selectedCourseIdRef.current;
      if (!cid) return;
      const capturedSeqs = captureStage2SeqSnapshot(cid);
      try {
        const [modeRes, suggRes, studioRes] = await Promise.all([
          fetchCourseMode(cid, uid, nextLang).catch(() => null),
          fetchProjectSuggestions(cid, {
            user_id: uid,
            refresh: false,
            language: nextLang,
          }).catch(() => null),
          fetchProjectStudioWorkspace(cid, uid, nextLang).catch(() => null),
        ]);
        if (
          activeUserRef.current !== uid ||
          langRef.current !== nextLang ||
          selectedCourseIdRef.current !== cid
        ) {
          return;
        }
        const guard = computeStage2MergeGuardFlags(
          stage2MutationSeqRef.current,
          cid,
          capturedSeqs
        );
        updateCoursesState((prev) => {
          const prevCourse = prev.find((c) => c.course_id === cid);
          const incomingProj =
            studioRes?.project_state ??
            suggRes?.project_state ??
            modeRes?.project_state;
          const patchedProj = incomingProj
            ? {
                ...incomingProj,
                ...(studioRes?.workspace ? { workspace: studioRes.workspace } : {}),
                ...(suggRes?.suggestions?.length ? { suggestions: suggRes.suggestions } : {}),
              }
            : studioRes?.workspace && prevCourse?.project_state
              ? {
                  ...prevCourse.project_state,
                  workspace: studioRes.workspace,
                }
              : undefined;
          const preservedProj =
            patchedProj !== undefined
              ? mergeLocalizedProjectStatePreservingUserContent(
                  prevCourse?.project_state,
                  patchedProj,
                  projectDirtyDraftsRef.current
                )
              : undefined;
          return applyGuardedStage2CourseState(
            prev,
            cid,
            {
              ...(modeRes?.mode_state ? { mode_state: modeRes.mode_state } : {}),
              ...(preservedProj !== undefined ? { project_state: preservedProj } : {}),
            },
            guard
          );
        });
      } catch {
        // Keep local workspace intact on transient failure
      }
    },
    [captureStage2SeqSnapshot, updateCoursesState]
  );

  const handleSelectLanguage = useCallback(
    (nextLang: AppLanguage) => {
      const uid = activeUserRef.current || DEFAULT_USER_ID;
      appliedProfileLangUidRef.current = uid;
      langRef.current = nextLang;
      setLang(nextLang);
      setUserProfiles((prev) =>
        prev.map((u) => (u.user_id === uid ? { ...u, preferred_language: nextLang } : u))
      );
      void setUserLanguage(uid, nextLang).catch((err) =>
        console.warn("Could not persist user language:", err)
      );
      void refreshLocalizationForLanguage(uid, nextLang);
    },
    [refreshLocalizationForLanguage, setLang]
  );

  useEffect(() => {
    ambientCopilotRef.current = ambientCopilotEnabled;
    try {
      localStorage.setItem(AMBIENT_COPILOT_KEY, ambientCopilotEnabled ? "true" : "false");
    } catch {
      // Ignore storage errors
    }
    if (!hasMountedAmbientSyncRef.current) {
      hasMountedAmbientSyncRef.current = true;
      return;
    }
    wsClientRef.current?.sendAmbientCopilotToggle(
      ambientCopilotEnabled,
      activeUserRef.current
    );
  }, [ambientCopilotEnabled]);

  useEffect(() => {
    courseViewModeRef.current = courseViewMode;
  }, [courseViewMode]);

  useEffect(() => {
    simulationRef.current = simulation;
  }, [simulation]);

  useEffect(() => {
    isTtsEnabledRef.current = isTtsEnabled;
    if (!isTtsEnabled && typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
  }, [isTtsEnabled]);

  const speakBoardText = useCallback(
    (rawText: string, highlightId?: string, force: boolean = false, onDone?: () => void): boolean => {
      if (!force && !isTtsEnabledRef.current) return false;
      if (typeof window === "undefined" || !("speechSynthesis" in window)) return false;
      const curLang = langRef.current;
      const clean = rawText
        .replace(/\[[^\]]+\]\(board:[^)]+\)/g, "")
        .replace(/\$\$?([^$\n]+)\$\$?/g, curLang === "en" ? " expression " : " biểu thức ")
        .replace(/[*_`#>]/g, " ")
        .replace(/\s+/g, " ")
        .trim();
      if (!clean) return false;
      if (highlightId) {
        setActiveBoardItemId(highlightId);
      }
      try {
        window.speechSynthesis.cancel();
        const utt = new SpeechSynthesisUtterance(clean);
        utt.lang = detectSpeechLang(clean, curLang);
        utt.rate = 1.04;
        if (onDone) {
          utt.onend = () => onDone();
          utt.onerror = () => onDone();
        }
        window.speechSynthesis.speak(utt);
        return true;
      } catch {
        return false;
      }
    },
    []
  );

  useEffect(() => {
    activeUserRef.current = activeUserId;
    try {
      localStorage.setItem(PROFILE_STORAGE_KEY, activeUserId);
    } catch {
      // Ignore private browsing storage restrictions
    }
  }, [activeUserId]);

  const syncBoardState = useCallback((next: BoardStateData) => {
    boardStateRef.current = next;
    const { file, section } = activeContextRef.current;
    if (file && section) {
      sectionBoardsRef.current[`${file}::${section}`] = next;
    }
    setBoardState(next);
  }, []);

  const syncOmniTab = useCallback((tab: OmniBoardTab) => {
    activeOmniTabRef.current = tab;
    setActiveOmniTab(tab);
  }, []);

  const getActiveSectionFigures = useCallback((): VisualFigure[] => {
    const secName = activeContextRef.current.section;
    const list = sectionsRef.current;
    const matched = list.find((s) => s.section === secName) || list[0];
    return matched?.figures || [];
  }, []);

  const foldVisualActionsOntoBoard = useCallback(
    (visList: VisualActionPayload[]) => {
      if (!visList.length) return;
      const figs = getActiveSectionFigures();
      const pinActs = visList
        .map((v) => visualActionToBoardActionClient(v, figs))
        .filter((x): x is BoardActionItem => Boolean(x));
      if (pinActs.length > 0) {
        const nextBoard = applyBoardActionsClient(
          boardStateRef.current,
          pinActs,
          activeContextRef.current.section || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1")
        );
        syncBoardState(nextBoard);
      }
    },
    [getActiveSectionFigures, syncBoardState]
  );

  const foldSimulationOntoBoard = useCallback(
    (sim: InteractiveSimulationData, insertAfterId?: string) => {
      if (!sim || !sim.simulation_id) return;
      const simCardId = `sim_card_${sim.simulation_id}`;
      const simAction: BoardActionItem = {
        op: "pin_simulation",
        id: simCardId,
        simulation_id: sim.simulation_id,
        title: sim.title,
        narration: sim.description || "",
        simulation: sim,
        preset_params: sim.teacher_preset || null,
        ...(insertAfterId ? { insert_after: insertAfterId } : {}),
        source_kind: "ai",
      };
      const nextBoard = applyBoardActionsClient(
        boardStateRef.current,
        [simAction],
        activeContextRef.current.section || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1")
      );
      syncBoardState(nextBoard);
      syncOmniTab("scratchpad");
      setActiveBoardItemId(simCardId);
    },
    [syncBoardState, syncOmniTab]
  );

  const captureSnapshot = useCallback(
    (
      overrideBoard?: BoardStateData,
      overrideTab?: OmniBoardTab
    ): BoardSnapshotData => ({
      boardState: structuredClone(overrideBoard || boardStateRef.current),
      activeTab: overrideTab || activeOmniTabRef.current,
      capturedAtLabel: new Date().toLocaleTimeString(),
    }),
    []
  );

  const stepper = useGuidedStepper({
    onApplyBoardState: (nextBoard) => {
      syncBoardState(nextBoard);
      syncOmniTab("scratchpad");
    },
    onHighlightBoardItem: (itemId, inBoardBlock) => {
      setActiveBoardItemId(itemId);
      let matchedItem: BoardActionItem | undefined;
      for (const sh of boardStateRef.current.sheets || []) {
        matchedItem = sh.items.find((it) => it.id === itemId || (it.op === "trace_table" && it.id === itemId));
        if (matchedItem) break;
      }
      if (matchedItem) {
        if (matchedItem.page_number != null || matchedItem.section_ref) {
          setLatestTeacherLoc({
            section: matchedItem.section_ref || activeContextRef.current.section,
            pageNumber: matchedItem.page_number ?? undefined,
            sourceFile: matchedItem.source_file || undefined,
          });
        }
        if (
          !inBoardBlock &&
          ["write_eq", "transform_eq", "plot_math", "vector_space", "diagram_flow", "matrix_op", "fill_blank", "pin_excerpt", "pin_simulation", "trace_table"].includes(
            matchedItem.op
          )
        ) {
          setMessages((prev) => {
            const revIdx = [...prev]
              .reverse()
              .findIndex((m) => Boolean(m.metadata?.is_streaming || m.metadata?.is_chat_streaming));
            if (revIdx === -1) return prev;
            const targetIdx = prev.length - 1 - revIdx;
            const target = prev[targetIdx];
            if (target.content.includes(`(board:${itemId})`)) return prev;
            const updated = [...prev];
            updated[targetIdx] = {
              ...target,
              content: `${target.content} [↗ #${itemId}](board:${itemId}) `,
            };
            return updated;
          });
        }
      }
    },
    onSpeakBoardStep: (text, itemId, onDone) => speakBoardText(text, itemId, false, onDone),
    onCancelSpeech: () => {
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        try {
          window.speechSynthesis.cancel();
        } catch {
          // Ignore browser speech cancel failures
        }
      }
    },
    onRevealProseDelta: (delta) => {
      const modeKind = stepperModeRef.current || "lesson";
      setIsThinking(false);
      setStreamStatusText("");
      if (modeKind === "lesson") {
        setIsLessonStreaming(true);
      }
      setMessages((prev) => {
        const isChat = modeKind === "chat";
        const revIdx = [...prev]
          .reverse()
          .findIndex((m) =>
            isChat ? Boolean(m.metadata?.is_chat_streaming) : Boolean(m.metadata?.is_streaming)
          );
        if (revIdx !== -1) {
          const targetIdx = prev.length - 1 - revIdx;
          const updated = [...prev];
          updated[targetIdx] = {
            ...updated[targetIdx],
            content: updated[targetIdx].content + delta,
          };
          return updated;
        }
        const streamTarget = activeChatStreamTargetRef.current;
        return capUiMessages([
          ...prev,
          {
            id: `${modeKind}_stream_${Date.now()}_${Math.random().toString(36).substring(2, 6)}`,
            role: "tutor",
            content: delta,
            timestamp: new Date().toLocaleTimeString(),
            ...(isChat ? {} : { mode: "LEARNING" as const }),
            metadata: isChat
              ? {
                  is_streaming: true,
                  is_chat_streaming: true,
                  is_stepper_bubble: true,
                  section_scope: streamTarget.section,
                  frame_tier: streamTarget.tier,
                }
              : {
                  agent_name: "professor",
                  is_streaming: true,
                  is_stepper_bubble: true,
                  section_scope: activeContextRef.current.section,
                  frame_tier: "section",
                },
          },
        ]);
      });
    },
    onStageCue: (mode) => {
      setAutoStageCue(mode);
    },
    onSettled: () => {
      const post = deferredSettlementRef.current;
      deferredSettlementRef.current = null;
      if (post) post();
      stepperModeRef.current = null;
      setIsLessonStreaming(false);
      setIsThinking(false);
      setMessages((prev) =>
        capUiMessages(
          prev.map((m) =>
            m.metadata?.is_streaming || m.metadata?.is_chat_streaming || m.metadata?.is_stepper_bubble
              ? {
                  ...m,
                  metadata: {
                    ...m.metadata,
                    is_streaming: false,
                    is_chat_streaming: false,
                    is_stepper_bubble: false,
                  },
                }
              : m
          )
        )
      );
    },
  });

  const stepperRef = useRef(stepper);
  useEffect(() => {
    stepperRef.current = stepper;
  }, [stepper]);

  const handleInputFocusChange = useCallback((focused: boolean, hasDraft: boolean) => {
    isChatComposingRef.current = Boolean(focused || hasDraft);
    if (focused || hasDraft) {
      stepperRef.current.freeze("input");
    } else {
      stepperRef.current.unfreeze("input");
    }
  }, []);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (!stepperRef.current.stepperState.isActive) return;
      const el = document.activeElement;
      const tag = el?.tagName || "";
      if (
        tag === "INPUT" ||
        tag === "TEXTAREA" ||
        tag === "SELECT" ||
        el?.getAttribute("contenteditable") === "true"
      ) {
        return;
      }
      if (e.code === "Space") {
        e.preventDefault();
        if (stepperRef.current.stepperState.gateKind !== "none") {
          stepperRef.current.advanceGate();
        } else {
          stepperRef.current.togglePlay();
        }
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        stepperRef.current.stepPrev();
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        if (stepperRef.current.stepperState.gateKind !== "none") {
          stepperRef.current.advanceGate();
        } else {
          stepperRef.current.stepNext();
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    activeContextRef.current = { file: selectedDocument, section: selectedSection };
  }, [selectedDocument, selectedSection]);

  useEffect(() => {
    sectionsRef.current = sections;
  }, [sections]);

  const loadUsers = useCallback(async () => {
    try {
      const list = await fetchUsers(activeUserRef.current);
      setUserProfiles(list);
    } catch (err) {
      console.warn("Could not load learner profiles:", err);
    }
  }, []);

  useEffect(() => {
    if (!DEMO_MODE || HAD_STORED_PROFILE) return;
    upsertUserProfile({
      user_id: INITIAL_DEMO_USER_ID,
      display_name: `Guest ${INITIAL_DEMO_USER_ID.slice(5, 9).toUpperCase()}`,
      preferred_language: langRef.current,
    })
      .then(() => loadUsers())
      .catch((err) => console.warn("Could not create demo profile:", err));
  }, [loadUsers]);

  const loadDueFsrs = useCallback(
    async (uid: string, fileName: string, courseIdOverride?: string) => {
      const cid = courseIdOverride !== undefined ? courseIdOverride : selectedCourseIdRef.current;
      try {
        const res = await fetchDueFsrsCards(uid, cid ? "" : fileName, 30, cid);
        if (activeUserRef.current !== uid) return;
        setDueFsrsCards(res.cards || []);
      } catch {
        setDueFsrsCards([]);
      }
    },
    []
  );

  const loadCourses = useCallback(async (uidOverride?: string, langOverride?: AppLanguage): Promise<CourseWorkspaceItem[]> => {
    const uid = uidOverride || activeUserRef.current;
    const reqLang = langOverride || langRef.current;
    const seqSnap = { ...stage2MutationSeqRef.current };
    try {
      const list = await fetchCourses(uid, reqLang);
      if (activeUserRef.current !== uid) return list;
      updateCoursesState((prev) => {
        const prevById = new Map(prev.map((c) => [c.course_id, c]));
        const guarded = guardCourseListStage2Fields(list, prev, (cid, field) => {
          const inflight = Boolean(stage2MutationSeqRef.current[`${cid}::${field}_inflight`]);
          const seqAdvanced =
            (stage2MutationSeqRef.current[`${cid}::${field}`] || 0) !==
            (seqSnap[`${cid}::${field}`] || 0);
          return inflight || seqAdvanced;
        });
        return guarded.map((c) => {
          const prevCourse = prevById.get(c.course_id);
          if (!prevCourse?.project_state && !c.project_state) return c;
          return {
            ...c,
            project_state: mergeLocalizedProjectStatePreservingUserContent(
              prevCourse?.project_state,
              c.project_state,
              c.course_id === selectedCourseIdRef.current
                ? projectDirtyDraftsRef.current
                : {}
            ),
          };
        });
      });
      return list;
    } catch (err) {
      console.warn("Could not load courses:", err);
      return [];
    }
  }, [updateCoursesState]);

  const loadHealth = useCallback(async () => {
    try {
      const data = await fetchHealth();
      setHealth(data);
    } catch {
      const apiErr =
        langRef.current === "en"
          ? "Could not connect to API server"
          : "Không thể kết nối đến máy chủ API";
      setHealth({
        status: "unhealthy",
        components: {
          qdrant: { status: "error", error: apiErr },
          neo4j: { status: "error", error: apiErr },
          llm: { status: "error", error: apiErr },
        },
      });
    }
  }, []);

  const loadDocuments = useCallback(async () => {
    const seqSnap = { ...stage2MutationSeqRef.current };
    try {
      const [docs, courseList] = await Promise.all([
        fetchDocuments(),
        fetchCourses(activeUserRef.current, langRef.current).catch(() => [] as CourseWorkspaceItem[]),
      ]);
      setDocuments(docs);
      updateCoursesState((prev) =>
        guardCourseListStage2Fields(courseList, prev, (cid, field) => {
          const inflight = Boolean(stage2MutationSeqRef.current[`${cid}::${field}_inflight`]);
          const seqAdvanced =
            (stage2MutationSeqRef.current[`${cid}::${field}`] || 0) !==
            (seqSnap[`${cid}::${field}`] || 0);
          return inflight || seqAdvanced;
        })
      );

      const curCid = selectedCourseIdRef.current;
      if (curCid) {
        const curCourse = courseList.find((c) => c.course_id === curCid);
        if (!curCourse) {
          selectedCourseIdRef.current = "";
          setSelectedCourseId("");
          setSelectedDocument("");
          setDocumentDetails(null);
          setSections([]);
          setGraphData(null);
        } else {
          setSelectedDocument((prev) => {
            if (prev && curCourse.documents.some((d) => d.doc_id === prev)) return prev;
            return curCourse.documents[0]?.doc_id || "";
          });
        }
      }
    } catch (err) {
      console.warn("Could not load documents:", err);
      setDocuments([]);
    }
  }, [updateCoursesState]);

  const handleSelectDocument = (docName: string) => {
    loadedDocHistoryKeyRef.current = "";
    setSelectedDocument(docName);
    setSelectedSection("");
    setCourseViewMode("section");
    setMessages([]);
    setQuizQuestions([]);
    setQuizAnswers({});
    setCurrentQuizQuestionIdx(0);
    setGradingResult(null);
    setBriefing(null);
    setSelectedGraphNodeId("");
    setRevealedFsrsConceptId(null);
    setPrerequisiteCheck(null);
    setActiveSession(null);
    setSimulation(null);
    setSelectedSocraticBox(null);
    setTimeTravelSnapshot(null);
    setIsLessonStreaming(false);
    setIsReaderOpen(false);
    setIsTutorCollapsed(false);
    setReaderJumpRequest(null);
    setLatestTeacherLoc(null);
    setIngestionStatus(null);
    setActiveSubsectionIdx(0);
    setCompletedSubKeys([]);
    setActiveBoardItemId("");
    streamingBoardNarrationRef.current = null;
    syncBoardState(createInitialBoardState(langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1"));
    syncOmniTab("scratchpad");
  };

  const handlePrioritizeSection = useCallback((sec: string) => {
    const file = activeContextRef.current.file;
    if (!file || !sec) return;
    wsClientRef.current?.sendPrioritizeSection(file, sec);
    void prioritizeDocumentSection(file, sec)
      .then((st) => {
        if (activeContextRef.current.file === file) {
          setIngestionStatus(st);
        }
      })
      .catch(() => {});
    setActiveFeedback(
      langRef.current === "en"
        ? `⚡ Moved "${sec}" to priority #1 in ingestion queue!`
        : `⚡ Đã đẩy "${sec}" lên ưu tiên số 1 trong hàng đợi nạp!`
    );
    setTimeout(() => setActiveFeedback(null), 3000);
  }, []);

  const handleSelectSection = (sec: string) => {
    const curFile = activeContextRef.current.file;
    const curSec = activeContextRef.current.section;
    if (curFile && curSec) {
      sectionBoardsRef.current[`${curFile}::${curSec}`] = boardStateRef.current;
    }
    activeContextRef.current = { file: curFile, section: sec };
    setSelectedSection(sec);
    setCourseViewMode("section");
    setActiveSubsectionIdx(0);
    setSimulation(null);
    setSelectedSocraticBox(null);
    setTimeTravelSnapshot(null);
    setIsLessonStreaming(false);
    setLatestTeacherLoc({ section: sec });
    setActiveBoardItemId("");
    streamingBoardNarrationRef.current = null;
    const cachedBoard = curFile && sec ? sectionBoardsRef.current[`${curFile}::${sec}`] : undefined;
    syncBoardState(
      cachedBoard ||
        createInitialBoardState(sec || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1"))
    );
    syncOmniTab("scratchpad");

    const secObj = sectionsRef.current.find((s) => s.section === sec);
    const liveState = ingestionStatus?.sections?.[sec] || secObj?.ingestion_status;
    if (liveState === "pending") {
      handlePrioritizeSection(sec);
    }

    if (curFile && sec) {
      const uid = activeUserRef.current;
      void fetchChatHistory({
        userId: uid,
        targetFile: curFile,
        targetSection: sec,
        limit: 80,
      })
        .then((secTurns) => {
          if (activeContextRef.current.file !== curFile || activeUserRef.current !== uid) return;
          if (!secTurns?.length) return;
          const mapped = mapHistoryTurnsToMessages(secTurns);
          setMessages((prev) => {
            const seenIds = new Set(prev.map((m) => m.id));
            const seenPairs = new Set(
              prev.map((m) => `${m.role}::${m.metadata?.section_scope || ""}::${m.content.trim()}`)
            );
            const missing = mapped.filter(
              (m) =>
                !seenIds.has(m.id) &&
                !seenPairs.has(`${m.role}::${m.metadata?.section_scope || ""}::${m.content.trim()}`)
            );
            return missing.length > 0 ? capUiMessages([...prev, ...missing]) : prev;
          });
        })
        .catch(() => {});
    }
  };

  const handleSelectSectionRef = useRef(handleSelectSection);
  useEffect(() => {
    handleSelectSectionRef.current = handleSelectSection;
  });

  const handleSelectSubsection = (sec: string, subIdx: number) => {
    if (sec && sec !== selectedSection) {
      handleSelectSection(sec);
    }
    setActiveSubsectionIdx(subIdx);
    const targetSec = sec || selectedSection;
    const sub = sectionsRef.current.find((s) => s.section === targetSec)?.subsections?.[subIdx];
    if (isReaderOpen && sub?.start_page != null) {
      readerSeqRef.current += 1;
      setReaderJumpRequest({
        seq: readerSeqRef.current,
        section: targetSec,
        pageNumber: sub.start_page,
        sourceFile: sub.source_file,
      });
    }
  };

  const historyReqSeqRef = useRef(0);
  const isStreamingRef = useRef(false);

  useEffect(() => {
    isStreamingRef.current = isLessonStreaming;
  }, [isLessonStreaming]);

  const loadActiveSession = useCallback(
    async (
      fileName: string,
      sectionName: string,
      userIdOverride?: string,
      courseIdOverride?: string
    ) => {
      if (isStreamingRef.current) return;
      const reqSeq = ++historyReqSeqRef.current;
      const uid = userIdOverride || activeUserRef.current;
      const cid = courseIdOverride !== undefined ? courseIdOverride : selectedCourseIdRef.current;

      if (!cid && !fileName) {
        loadedDocHistoryKeyRef.current = "";
        setActiveSession(null);
        try {
          const globalTurns = await fetchChatHistory({
            userId: uid,
            targetFile: "",
            targetSection: "",
            courseId: "",
            limit: 40,
          });
          if (reqSeq !== historyReqSeqRef.current || isStreamingRef.current || activeUserRef.current !== uid) return;
          setMessages(mapHistoryTurnsToMessages(globalTurns, langRef.current));
        } catch {
          // Backend history unavailable or empty; keep clean state
        }
        return;
      }

      try {
        const scopeKey = cid || fileName;
        const docKey = `${uid}::${scopeKey}`;
        const shouldReloadDocStream = loadedDocHistoryKeyRef.current !== docKey;
        const capturedSeqs = cid ? captureStage2SeqSnapshot(cid) : undefined;
        const [turns, sess] = await Promise.all([
          shouldReloadDocStream
            ? fetchChatHistory({
                userId: uid,
                targetFile: fileName,
                targetSection: "",
                courseId: cid,
                limit: 150,
              }).catch(() => [])
            : Promise.resolve(null),
          sectionName && fileName
            ? fetchActiveSession(fileName, sectionName, uid).catch(() => null)
            : Promise.resolve(null),
        ]);
        if (reqSeq !== historyReqSeqRef.current || isStreamingRef.current || activeUserRef.current !== uid) return;

        setActiveSession(sess);
        const modeGuarded = cid
          ? computeStage2MergeGuardFlags(stage2MutationSeqRef.current, cid, capturedSeqs)
              .preserveDepthMode
          : false;
        if (
          (sess?.depth_mode === "express" || sess?.depth_mode === "deep") &&
          !activeCourseRef.current?.mode_state?.depth_mode &&
          !modeGuarded
        ) {
          setDepthMode(sess.depth_mode);
        }
        if (sess?.board_state) {
          syncBoardState(sess.board_state);
          syncOmniTab("scratchpad");
        }

        if (shouldReloadDocStream && turns !== null) {
          loadedDocHistoryKeyRef.current = docKey;
          const historyMsgs = mapHistoryTurnsToMessages(turns, langRef.current);
          const existingContents = new Set(historyMsgs.map((m) => m.content.trim()));
          const pausedLabel = langRef.current === "en" ? "Paused session" : "Phiên đang tạm dừng";
          const sessionMsgs: ChatMessage[] = (sess?.restored_messages || [])
            .filter((m) => m.content?.trim() && !existingContents.has(m.content.trim()))
            .map((m, idx) => ({
              id: `restored_${idx}_${sess?.session_id || reqSeq}`,
              role: "tutor" as const,
              content: m.content,
              timestamp: pausedLabel,
              mode: "LEARNING" as const,
              metadata: {
                agent_name: m.agent_name,
                section_scope: sectionName,
                frame_tier: "section" as const,
              },
            }));
          setMessages(capUiMessages([...historyMsgs, ...sessionMsgs]));
        } else if (sess?.restored_messages?.length) {
          const pausedLabel = langRef.current === "en" ? "Paused session" : "Phiên đang tạm dừng";
          setMessages((prev) => {
            const existingContents = new Set(prev.map((m) => m.content.trim()));
            const extraMsgs: ChatMessage[] = (sess.restored_messages || [])
              .filter((m) => m.content?.trim() && !existingContents.has(m.content.trim()))
              .map((m, idx) => ({
                id: `restored_${idx}_${sess.session_id || reqSeq}`,
                role: "tutor" as const,
                content: m.content,
                timestamp: pausedLabel,
                mode: "LEARNING" as const,
                metadata: {
                  agent_name: m.agent_name,
                  section_scope: sectionName,
                  frame_tier: "section" as const,
                },
              }));
            return extraMsgs.length > 0 ? capUiMessages([...prev, ...extraMsgs]) : prev;
          });
        }
      } catch (err) {
        console.warn("Could not load chat history or active Socratic session:", err);
        setActiveSession(null);
      }
    },
    [captureStage2SeqSnapshot, syncBoardState, syncOmniTab]
  );

  const refreshSectionsAndGraphSilent = useCallback(async (fileName: string, userIdOverride?: string) => {
    const cid = selectedCourseIdRef.current;
    if (!fileName && !cid) return;
    const uid = userIdOverride || activeUserRef.current;
    const capturedSeqs = cid ? captureStage2SeqSnapshot(cid) : undefined;
    try {
      const [details, secs, graph, courseDetails] = await Promise.all([
        fileName ? fetchDocumentDetails(fileName, uid) : Promise.resolve(null),
        fileName ? fetchDocumentSections(fileName, "", uid) : Promise.resolve([]),
        cid
          ? fetchCourseGraph(cid, uid)
          : fetchDocumentGraph(fileName, undefined, uid),
        cid ? fetchCourseDetails(cid, uid, langRef.current).catch(() => null) : Promise.resolve(null),
      ]);
      if (activeUserRef.current !== uid) return;
      if (fileName && activeContextRef.current.file && activeContextRef.current.file !== fileName) return;
      setDocumentDetails(details);
      setSections(secs);
      setGraphData(graph);
      if (courseDetails) {
        const guard = computeStage2MergeGuardFlags(
          stage2MutationSeqRef.current,
          courseDetails.course_id,
          capturedSeqs
        );
        updateCoursesState((prev) =>
          mergeGuardedCourseDetails(prev, courseDetails, guard)
        );
        if (
          courseDetails.mode_state?.depth_mode &&
          courseDetails.course_id === selectedCourseIdRef.current &&
          !guard.preserveDepthMode
        ) {
          setDepthMode(courseDetails.mode_state.depth_mode);
        }
      }
      void loadDueFsrs(uid, fileName, cid);
      void loadUsers();
    } catch (err) {
      console.warn("Silent background refresh warning:", err);
    }
  }, [captureStage2SeqSnapshot, loadDueFsrs, loadUsers, updateCoursesState]);

  const refreshDocumentWorkspace = useCallback(async (fileName: string, userIdOverride?: string) => {
    const cid = selectedCourseIdRef.current;
    if (!fileName && !cid) return;
    const uid = userIdOverride || activeUserRef.current;
    const capturedSeqs = cid ? captureStage2SeqSnapshot(cid) : undefined;
    try {
      const [details, secs, graph, ingStatus, courseDetails] = await Promise.all([
        fileName ? fetchDocumentDetails(fileName, uid) : Promise.resolve(null),
        fileName ? fetchDocumentSections(fileName, "", uid) : Promise.resolve([]),
        cid
          ? fetchCourseGraph(cid, uid)
          : fetchDocumentGraph(fileName, undefined, uid),
        fileName ? fetchIngestionStatus(fileName).catch(() => null) : Promise.resolve(null),
        cid ? fetchCourseDetails(cid, uid, langRef.current).catch(() => null) : Promise.resolve(null),
      ]);
      if (activeUserRef.current !== uid) return;
      setDocumentDetails(details);
      setSections(secs);
      setGraphData(graph);
      setIngestionStatus(ingStatus);
      if (courseDetails) {
        const guard = computeStage2MergeGuardFlags(
          stage2MutationSeqRef.current,
          courseDetails.course_id,
          capturedSeqs
        );
        updateCoursesState((prev) =>
          mergeGuardedCourseDetails(prev, courseDetails, guard)
        );
        if (
          courseDetails.mode_state?.depth_mode &&
          courseDetails.course_id === selectedCourseIdRef.current &&
          !guard.preserveDepthMode
        ) {
          setDepthMode(courseDetails.mode_state.depth_mode);
        }
      }
      void loadDueFsrs(uid, fileName, cid);
      void loadUsers();

      if (details) {
        const firstChapter = Object.keys(details.table_of_contents || {})[0];
        const defaultSec =
          (firstChapter && details.table_of_contents[firstChapter]?.[0]) ||
          secs[0]?.section ||
          "";
        setSelectedSection((prev) =>
          prev && (secs.some((s) => s.section === prev) || Object.values(details.table_of_contents || {}).flat().includes(prev))
            ? prev
            : defaultSec
        );
        if (!defaultSec) {
          void loadActiveSession(fileName, "", uid, cid);
        }
      } else {
        setSelectedSection("");
        void loadActiveSession("", "", uid, cid);
      }
    } catch (err) {
      console.warn("Could not load document workspace:", err);
    }
  }, [captureStage2SeqSnapshot, loadActiveSession, loadDueFsrs, loadUsers, updateCoursesState]);

  const handleSelectCourse = useCallback(
    async (courseId: string, preferredDocId?: string, openTab?: OmniBoardTab) => {
      const uid = activeUserRef.current;
      interactionCountInScopeRef.current = 0;
      loadedDocHistoryKeyRef.current = "";
      setQuizQuestions([]);
      setQuizAnswers({});
      setCurrentQuizQuestionIdx(0);
      setGradingResult(null);
      setBriefing(null);
      setSelectedGraphNodeId("");
      setRevealedFsrsConceptId(null);
      setPrerequisiteCheck(null);
      setActiveSession(null);
      setSimulation(null);
      setSelectedSocraticBox(null);
      setTimeTravelSnapshot(null);
      setIsLessonStreaming(false);
      setIsReaderOpen(false);
      setIsTutorCollapsed(false);
      setReaderJumpRequest(null);
      setLatestTeacherLoc(null);
      setIngestionStatus(null);
      setActiveSubsectionIdx(0);
      setCompletedSubKeys([]);
      setActiveBoardItemId("");
      setActiveProjectMilestoneId("");
      setHighlightedProjectCriterion(null);
      setProjectPanelTelemetry(null);
      projectDirtyDraftsRef.current = {};
      pendingPinBlockIdsRef.current.clear();
      streamingBoardNarrationRef.current = null;
      syncBoardState(createInitialBoardState(langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1"));
      syncOmniTab(openTab || "scratchpad");

      if (!courseId) {
        selectedCourseIdRef.current = "";
        setSelectedCourseId("");
        setSelectedDocument("");
        setSelectedSection("");
        setIsProjectPanelOpen(false);
        setCourseViewMode("course");
        activeContextRef.current = { file: "", section: "" };
        setDocumentDetails(null);
        setSections([]);
        setGraphData(null);
        setMessages([]);
        await Promise.all([
          loadCourses(uid),
          loadDueFsrs(uid, "", ""),
          loadActiveSession("", "", uid, ""),
        ]);
        return;
      }

      selectedCourseIdRef.current = courseId;
      setSelectedCourseId(courseId);
      setSelectedSection("");
      setIsProjectPanelOpen(false);
      setCourseViewMode("course");
      setMessages([]);

      let targetCourse = coursesRef.current.find((c) => c.course_id === courseId) || null;
      const capturedSeqs = captureStage2SeqSnapshot(courseId);
      if (
        !targetCourse ||
        !targetCourse.mode_state ||
        (preferredDocId && !targetCourse.documents?.length)
      ) {
        try {
          const fetchedCourse = await fetchCourseDetails(courseId, uid, langRef.current);
          const guard = computeStage2MergeGuardFlags(
            stage2MutationSeqRef.current,
            fetchedCourse.course_id,
            capturedSeqs
          );
          updateCoursesState((prev) =>
            mergeGuardedCourseDetails(prev, fetchedCourse, guard)
          );
          targetCourse =
            coursesRef.current.find((c) => c.course_id === courseId) || fetchedCourse;
        } catch {
          // keep existing targetCourse if available
        }
      }
      const modeGuard = computeStage2MergeGuardFlags(
        stage2MutationSeqRef.current,
        courseId,
        capturedSeqs
      );
      if (
        targetCourse?.mode_state?.depth_mode &&
        selectedCourseIdRef.current === courseId &&
        !modeGuard.preserveDepthMode
      ) {
        setDepthMode(resolveEffectiveCourseDepth(targetCourse, "deep"));
      }
      const hasDocs = Boolean(targetCourse?.documents?.length);
      const nextDocId = !hasDocs
        ? ""
        : preferredDocId &&
            (preferredDocId.startsWith("course::") ||
              targetCourse?.documents.some((d) => d.doc_id === preferredDocId))
          ? preferredDocId
          : `course::${courseId}`;
      setSelectedDocument(nextDocId);
      activeContextRef.current = { file: nextDocId, section: "" };
      await Promise.all([
        refreshDocumentWorkspace(nextDocId, uid),
        loadActiveSession(nextDocId, "", uid, courseId),
      ]);
      if (targetCourse?.project_state?.enabled || targetCourse?.project_state?.workspace) {
        void fetchProjectStudioWorkspace(courseId, uid, langRef.current)
          .then((studioRes) => {
            if (!studioRes || selectedCourseIdRef.current !== courseId) return;
            updateCoursesState((prev) =>
              prev.map((c) => {
                if (c.course_id !== courseId || !c.project_state) return c;
                const incomingWs = studioRes.workspace ?? studioRes.project_state?.workspace;
                if (!incomingWs) return c;
                return {
                  ...c,
                  project_state: {
                    ...c.project_state,
                    ...(studioRes.project_state || {}),
                    workspace: mergeLocalizedProjectWorkspacePreservingUserContent(
                      c.project_state.workspace,
                      incomingWs,
                      projectDirtyDraftsRef.current,
                      { selectionMode: c.project_state.selection_mode }
                    ),
                  },
                };
              })
            );
          })
          .catch(() => {});
      }
    },
    [captureStage2SeqSnapshot, loadActiveSession, loadCourses, loadDueFsrs, refreshDocumentWorkspace, syncBoardState, syncOmniTab, updateCoursesState]
  );

  const handleSelectCourseRef = useRef(handleSelectCourse);
  const loadCoursesRef = useRef(loadCourses);
  useEffect(() => {
    handleSelectCourseRef.current = handleSelectCourse;
    loadCoursesRef.current = loadCourses;
  }, [handleSelectCourse, loadCourses]);

  const handleSelectCourseDoc = useCallback(
    (docId: string) => {
      if (!docId || docId === selectedDocument) return;
      const uid = activeUserRef.current;
      const cid = selectedCourseIdRef.current;
      setSelectedDocument(docId);
      setSelectedSection("");
      activeContextRef.current = { file: docId, section: "" };
      setIngestionStatus(null);
      setActiveSubsectionIdx(0);
      setReaderJumpRequest(null);
      void refreshDocumentWorkspace(docId, uid);
      void loadDueFsrs(uid, docId, cid);
    },
    [loadDueFsrs, refreshDocumentWorkspace, selectedDocument]
  );

  const handleSelectUnifiedSyllabus = useCallback(() => {
    const cid = selectedCourseIdRef.current;
    if (!cid) return;
    handleSelectCourseDoc(`course::${cid}`);
  }, [handleSelectCourseDoc]);

  const handleOpenUploadModal = useCallback(
    (mode: "create_course" | "add_to_course", courseId: string = "") => {
      setUploadModalState({ isOpen: true, mode, courseId });
    },
    []
  );

  const handleRenameCourse = useCallback(async (courseId: string, newTitle: string) => {
    const uid = activeUserRef.current;
    const capturedSeqs = captureStage2SeqSnapshot(courseId);
    const updated = await updateCourse(courseId, { title: newTitle }, uid);
    const guard = computeStage2MergeGuardFlags(
      stage2MutationSeqRef.current,
      courseId,
      capturedSeqs
    );
    updateCoursesState((prev) =>
      mergeGuardedCourseDetails(prev, updated, guard)
    );
  }, [captureStage2SeqSnapshot, updateCoursesState]);

  const handleDeleteCourse = useCallback(async (courseId: string) => {
    await deleteCourse(courseId);
    const uid = activeUserRef.current;
    if (selectedCourseIdRef.current === courseId) {
      await handleSelectCourse("");
    } else {
      await loadDocuments();
    }
    void loadDueFsrs(uid, selectedDocument, selectedCourseIdRef.current);
  }, [handleSelectCourse, loadDocuments, loadDueFsrs, selectedDocument]);

  const handleRemoveCourseDoc = useCallback(async (docId: string) => {
    const cid = selectedCourseIdRef.current;
    const uid = activeUserRef.current;
    await deleteDocument(docId);
    await loadDocuments();
    if (cid) {
      const updated = await fetchCourseDetails(cid, uid, langRef.current).catch(() => null);
      const remainingCount = updated?.documents?.length || 0;
      if (remainingCount === 0) {
        setSelectedDocument("");
        activeContextRef.current = { file: "", section: "" };
        setDocumentDetails(null);
        setSections([]);
        setSelectedSection("");
        setGraphData({ file_name: "", nodes: [], edges: [] });
      } else if (selectedDocument === docId) {
        const nextDocId = `course::${cid}`;
        setSelectedDocument(nextDocId);
        activeContextRef.current = { file: nextDocId, section: "" };
        void refreshDocumentWorkspace(nextDocId, uid);
      } else if (selectedDocument.startsWith("course::")) {
        void refreshDocumentWorkspace(selectedDocument, uid);
      }
    }
  }, [loadDocuments, refreshDocumentWorkspace, selectedDocument]);

  const handleChangeDepthMode = useCallback(
    async (nextMode: DepthMode, courseIdOverride?: string) => {
      const cid = courseIdOverride || selectedCourseIdRef.current;
      const uid = activeUserRef.current || DEFAULT_USER_ID;
      if (!cid || cid === selectedCourseIdRef.current || !selectedCourseIdRef.current) {
        setDepthMode(nextMode);
      }
      if (!cid) return;

      const seqKey = `${cid}::mode`;
      const nextSeq = (stage2MutationSeqRef.current[seqKey] || 0) + 1;
      stage2MutationSeqRef.current[seqKey] = nextSeq;
      stage2MutationSeqRef.current[`${cid}::mode_inflight`] = 1;

      const prevCourse = coursesRef.current.find((c) => c.course_id === cid) || null;
      const hadPrevModeState = Boolean(prevCourse?.mode_state);
      const prevDepthMode = prevCourse?.mode_state?.depth_mode;

      // 0s lossless UI switch: patch ONLY depth_mode inside functional updater so sibling mode_state fields compose losslessly
      updateCoursesState((prev) =>
        patchCourseDepthModeFields(prev, cid, {
          depth_mode: nextMode,
          updated_at_ms: Date.now(),
        })
      );

      try {
        const res = await switchCourseMode(cid, {
          user_id: uid,
          to_mode: nextMode,
          document_name: activeContextRef.current.file || undefined,
          section_name: activeContextRef.current.section || undefined,
        });
        if (stage2MutationSeqRef.current[seqKey] !== nextSeq) return;
        updateCoursesState((prev) =>
          patchCourseDepthModeFields(
            prev,
            cid,
            {
              depth_mode: res.mode_state.depth_mode,
              bg_extraction_status: res.mode_state.bg_extraction_status,
              bg_extraction_progress: res.mode_state.bg_extraction_progress,
              deep_ready: res.mode_state.deep_ready,
              updated_at_ms: res.mode_state.updated_at_ms,
            },
            res.mode_state
          )
        );
        if (res.mode_state?.depth_mode && (cid === selectedCourseIdRef.current || !selectedCourseIdRef.current)) {
          setDepthMode(res.mode_state.depth_mode);
        }
      } catch (err) {
        if (stage2MutationSeqRef.current[seqKey] === nextSeq && hadPrevModeState && prevDepthMode) {
          updateCoursesState((prev) =>
            patchCourseDepthModeFields(prev, cid, {
              depth_mode: prevDepthMode,
              updated_at_ms: Date.now(),
            })
          );
          if (cid === selectedCourseIdRef.current || !selectedCourseIdRef.current) {
            setDepthMode(prevDepthMode);
          }
        }
        console.warn("Failed to persist course depth mode switch:", err);
        throw err;
      } finally {
        if (stage2MutationSeqRef.current[seqKey] === nextSeq) {
          stage2MutationSeqRef.current[`${cid}::mode_inflight`] = 0;
        }
      }
    },
    [updateCoursesState]
  );

  const handleChangeCourseDiscipline = useCallback(
    async (category: DisciplineCategory | null, courseIdOverride?: string) => {
      const cid = courseIdOverride || selectedCourseIdRef.current;
      if (!cid) return;
      const uid = activeUserRef.current || DEFAULT_USER_ID;

      const seqKey = `${cid}::discipline`;
      const nextSeq = (stage2MutationSeqRef.current[seqKey] || 0) + 1;
      stage2MutationSeqRef.current[seqKey] = nextSeq;
      stage2MutationSeqRef.current[`${cid}::discipline_inflight`] = 1;

      const prevCourse = coursesRef.current.find((c) => c.course_id === cid) || null;
      const prevModeState = prevCourse?.mode_state || null;

      // Optimistic client update inside functional updater: update only discipline_override (preserving depth_mode & auto-detected discipline_profile)
      updateCoursesState((prev) =>
        patchCourseDisciplineFields(prev, cid, {
          discipline_override: category,
          updated_at_ms: Date.now(),
        })
      );

      try {
        const res = await updateCourseDiscipline(cid, {
          user_id: uid,
          category,
          language: langRef.current,
        });
        if (stage2MutationSeqRef.current[seqKey] !== nextSeq) return;
        updateCoursesState((prev) =>
          patchCourseDisciplineFields(
            prev,
            cid,
            {
              discipline_override: res.mode_state.discipline_override ?? null,
              discipline_profile: res.mode_state.discipline_profile,
              recommend_no_project: res.mode_state.recommend_no_project,
              recommend_no_project_reason: res.mode_state.recommend_no_project_reason,
              recommend_no_project_reason_code: res.mode_state.recommend_no_project_reason_code,
              updated_at_ms: res.mode_state.updated_at_ms,
            },
            res.project_state,
            res.mode_state
          )
        );
      } catch (err) {
        if (stage2MutationSeqRef.current[seqKey] === nextSeq && prevModeState) {
          updateCoursesState((prev) =>
            patchCourseDisciplineFields(prev, cid, {
              discipline_override: prevModeState.discipline_override ?? null,
              discipline_profile: prevModeState.discipline_profile,
              recommend_no_project: prevModeState.recommend_no_project,
              recommend_no_project_reason: prevModeState.recommend_no_project_reason,
              recommend_no_project_reason_code: prevModeState.recommend_no_project_reason_code,
              updated_at_ms: Date.now(),
            })
          );
        }
        throw err;
      } finally {
        if (stage2MutationSeqRef.current[seqKey] === nextSeq) {
          stage2MutationSeqRef.current[`${cid}::discipline_inflight`] = 0;
        }
      }
    },
    [updateCoursesState]
  );

  const handleRefreshProjectSuggestions = useCallback(
    async (courseIdOverride?: string, refresh: boolean = false) => {
      const cid = courseIdOverride || selectedCourseIdRef.current;
      if (!cid) return;
      const uid = activeUserRef.current || DEFAULT_USER_ID;
      const capturedSeqs = captureStage2SeqSnapshot(cid);
      const res = await fetchProjectSuggestions(cid, {
        user_id: uid,
        refresh,
        language: langRef.current,
      });
      updateCoursesState((prev) =>
        applyGuardedProjectSuggestionsState(
          prev,
          cid,
          res.project_state,
          stage2MutationSeqRef.current,
          capturedSeqs
        )
      );
    },
    [captureStage2SeqSnapshot, updateCoursesState]
  );

  const handleSelectCourseProject = useCallback(
    async (
      payload: {
        selection_mode: ProjectSelectionMode;
        suggestion_id?: string;
        custom_title?: string;
        custom_summary?: string;
      },
      courseIdOverride?: string
    ) => {
      const cid = courseIdOverride || selectedCourseIdRef.current;
      if (!cid) return;
      const uid = activeUserRef.current || DEFAULT_USER_ID;

      const seqKey = `${cid}::project`;
      const nextSeq = (stage2MutationSeqRef.current[seqKey] || 0) + 1;
      stage2MutationSeqRef.current[seqKey] = nextSeq;
      stage2MutationSeqRef.current[`${cid}::project_inflight`] = 1;
      setIsUpdatingProject(true);

      const prevCourse = coursesRef.current.find((c) => c.course_id === cid) || null;
      const prevProjectState = prevCourse?.project_state || null;

      if (payload.selection_mode === "suggested" && payload.suggestion_id) {
        projectSuggestionIdByCourseRef.current[cid] = payload.suggestion_id;
        setProjectSuggestionIdByCourse((prev) => ({ ...prev, [cid]: payload.suggestion_id! }));
      } else if (payload.selection_mode !== "suggested") {
        delete projectSuggestionIdByCourseRef.current[cid];
        setProjectSuggestionIdByCourse((prev) => {
          if (!(cid in prev)) return prev;
          const copy = { ...prev };
          delete copy[cid];
          return copy;
        });
      }

      if (prevProjectState) {
        const matchedSugg = payload.suggestion_id
          ? (prevProjectState.suggestions || []).find(
              (s) => s.suggestion_id === payload.suggestion_id
            )
          : undefined;
        updateCoursesState((prev) => {
          const curProj = prev.find((c) => c.course_id === cid)?.project_state || prevProjectState;
          return mergeCourseModeAndProject(prev, cid, {
            project_state: {
              ...curProj,
              enabled: payload.selection_mode !== "none",
              frozen: false,
              selection_mode: payload.selection_mode,
              workspace:
                payload.selection_mode === "none"
                  ? null
                  : curProj.workspace
                    ? {
                        ...curProj.workspace,
                        title:
                          payload.selection_mode === "custom"
                            ? payload.custom_title || curProj.workspace.title
                            : matchedSugg?.title || curProj.workspace.title,
                      }
                    : curProj.workspace,
              updated_at_ms: Date.now(),
            },
          });
        });
      }

      try {
        const nextProjectState = await selectCourseProject(cid, {
          user_id: uid,
          language: langRef.current,
          ...payload,
        });
        if (stage2MutationSeqRef.current[seqKey] !== nextSeq) return;
        updateCoursesState((prev) =>
          mergeCourseModeAndProject(prev, cid, { project_state: nextProjectState })
        );
      } catch (err) {
        if (stage2MutationSeqRef.current[seqKey] === nextSeq && prevProjectState) {
          updateCoursesState((prev) =>
            mergeCourseModeAndProject(prev, cid, { project_state: prevProjectState })
          );
        }
        throw err;
      } finally {
        if (stage2MutationSeqRef.current[seqKey] === nextSeq) {
          stage2MutationSeqRef.current[`${cid}::project_inflight`] = 0;
          setIsUpdatingProject(false);
        }
      }
    },
    [updateCoursesState]
  );

  const handleToggleCourseProject = useCallback(
    async (enabled: boolean, courseIdOverride?: string) => {
      const cid = courseIdOverride || selectedCourseIdRef.current;
      if (!cid) return;
      const uid = activeUserRef.current || DEFAULT_USER_ID;

      const seqKey = `${cid}::project`;
      const nextSeq = (stage2MutationSeqRef.current[seqKey] || 0) + 1;
      stage2MutationSeqRef.current[seqKey] = nextSeq;
      stage2MutationSeqRef.current[`${cid}::project_inflight`] = 1;
      setIsUpdatingProject(true);

      const prevCourse = coursesRef.current.find((c) => c.course_id === cid) || null;
      const prevProjectState = prevCourse?.project_state || null;

      if (
        enabled &&
        (!prevProjectState?.workspace || prevProjectState.selection_mode === "none")
      ) {
        setIsProjectPanelOpen(true);
      }

      if (prevProjectState) {
        updateCoursesState((prev) => {
          const curProj = prev.find((c) => c.course_id === cid)?.project_state || prevProjectState;
          return mergeCourseModeAndProject(prev, cid, {
            project_state: {
              ...curProj,
              enabled,
              frozen: enabled
                ? false
                : Boolean(
                    curProj.workspace ||
                      curProj.selection_mode === "custom" ||
                      curProj.selection_mode === "suggested"
                  ),
              updated_at_ms: Date.now(),
            },
          });
        });
      }

      try {
        const nextProjectState = await toggleCourseProject(cid, {
          user_id: uid,
          enabled,
          language: langRef.current,
        });
        if (stage2MutationSeqRef.current[seqKey] !== nextSeq) return;
        updateCoursesState((prev) =>
          mergeCourseModeAndProject(prev, cid, { project_state: nextProjectState })
        );
        if (
          enabled &&
          (!nextProjectState.workspace || nextProjectState.selection_mode === "none")
        ) {
          setIsProjectPanelOpen(true);
          if ((nextProjectState.suggestions || []).length === 0) {
            void handleRefreshProjectSuggestions(cid, false).catch(() => {});
          }
        }
      } catch (err) {
        if (stage2MutationSeqRef.current[seqKey] === nextSeq && prevProjectState) {
          updateCoursesState((prev) =>
            mergeCourseModeAndProject(prev, cid, { project_state: prevProjectState })
          );
        }
        throw err;
      } finally {
        if (stage2MutationSeqRef.current[seqKey] === nextSeq) {
          stage2MutationSeqRef.current[`${cid}::project_inflight`] = 0;
          setIsUpdatingProject(false);
        }
      }
    },
    [handleRefreshProjectSuggestions, updateCoursesState]
  );

  const handleSetCourseProject = useCallback(
    async (opts: {
      enabled: boolean;
      selectionMode?: ProjectSelectionMode;
      suggestionId?: string;
      customTitle?: string;
      customSummary?: string;
      courseId?: string;
    }) => {
      const cid = opts.courseId || selectedCourseIdRef.current;
      if (!cid) return;
      const uid = activeUserRef.current || DEFAULT_USER_ID;

      const seqKey = `${cid}::project`;
      const nextSeq = (stage2MutationSeqRef.current[seqKey] || 0) + 1;
      stage2MutationSeqRef.current[seqKey] = nextSeq;
      stage2MutationSeqRef.current[`${cid}::project_inflight`] = 1;
      setIsUpdatingProject(true);

      const prevCourse = coursesRef.current.find((c) => c.course_id === cid) || null;
      const prevProjectState = prevCourse?.project_state || null;
      const plan = computeProjectActionPlan(
        opts,
        prevProjectState,
        projectSuggestionIdByCourseRef.current[cid]
      );

      // Optimistic state update before async REST call (prevents syncParams race on Undo)
      if (prevProjectState) {
        if (plan.kind === "select_none") {
          delete projectSuggestionIdByCourseRef.current[cid];
          setProjectSuggestionIdByCourse((prev) => {
            if (!(cid in prev)) return prev;
            const copy = { ...prev };
            delete copy[cid];
            return copy;
          });
          updateCoursesState((prev) => {
            const curProj = prev.find((c) => c.course_id === cid)?.project_state || prevProjectState;
            return mergeCourseModeAndProject(prev, cid, {
              project_state: {
                ...curProj,
                enabled: false,
                frozen: false,
                selection_mode: "none",
                workspace: null,
                updated_at_ms: Date.now(),
              },
            });
          });
        } else if (plan.kind === "toggle_freeze" || plan.kind === "select_then_freeze") {
          updateCoursesState((prev) => {
            const curProj = prev.find((c) => c.course_id === cid)?.project_state || prevProjectState;
            return mergeCourseModeAndProject(prev, cid, {
              project_state: {
                ...curProj,
                enabled: false,
                frozen: true,
                updated_at_ms: Date.now(),
              },
            });
          });
        } else if (plan.kind === "toggle_unfreeze") {
          updateCoursesState((prev) => {
            const curProj = prev.find((c) => c.course_id === cid)?.project_state || prevProjectState;
            return mergeCourseModeAndProject(prev, cid, {
              project_state: {
                ...curProj,
                enabled: true,
                frozen: false,
                updated_at_ms: Date.now(),
              },
            });
          });
        } else if (plan.kind === "select_custom") {
          delete projectSuggestionIdByCourseRef.current[cid];
          setProjectSuggestionIdByCourse((prev) => {
            if (!(cid in prev)) return prev;
            const copy = { ...prev };
            delete copy[cid];
            return copy;
          });
          updateCoursesState((prev) => {
            const curProj = prev.find((c) => c.course_id === cid)?.project_state || prevProjectState;
            return mergeCourseModeAndProject(prev, cid, {
              project_state: {
                ...curProj,
                enabled: true,
                frozen: false,
                selection_mode: "custom",
                workspace: curProj.workspace
                  ? { ...curProj.workspace, title: plan.customTitle }
                  : curProj.workspace,
                updated_at_ms: Date.now(),
              },
            });
          });
        } else if (plan.kind === "select_suggested") {
          projectSuggestionIdByCourseRef.current[cid] = plan.suggestionId;
          setProjectSuggestionIdByCourse((prev) => ({ ...prev, [cid]: plan.suggestionId }));
          updateCoursesState((prev) => {
            const curProj = prev.find((c) => c.course_id === cid)?.project_state || prevProjectState;
            return mergeCourseModeAndProject(prev, cid, {
              project_state: {
                ...curProj,
                enabled: true,
                frozen: false,
                selection_mode: "suggested",
                updated_at_ms: Date.now(),
              },
            });
          });
        }
      }

      try {
        let nextProjectState: CourseProjectState;
        if (plan.kind === "select_none") {
          nextProjectState = await selectCourseProject(cid, {
            user_id: uid,
            selection_mode: "none",
            language: langRef.current,
          });
        } else if (plan.kind === "select_custom") {
          nextProjectState = await selectCourseProject(cid, {
            user_id: uid,
            selection_mode: "custom",
            custom_title: plan.customTitle,
            custom_summary: plan.customSummary,
            language: langRef.current,
          });
        } else if (plan.kind === "select_suggested") {
          nextProjectState = await selectCourseProject(cid, {
            user_id: uid,
            selection_mode: "suggested",
            suggestion_id: plan.suggestionId,
            language: langRef.current,
          });
        } else if (plan.kind === "toggle_freeze") {
          nextProjectState = await toggleCourseProject(cid, {
            user_id: uid,
            enabled: false,
            language: langRef.current,
          });
        } else if (plan.kind === "toggle_unfreeze") {
          nextProjectState = await toggleCourseProject(cid, {
            user_id: uid,
            enabled: true,
            language: langRef.current,
          });
        } else {
          // select_then_freeze: restore prior selection then freeze intact
          if (plan.selectionMode === "custom") {
            await selectCourseProject(cid, {
              user_id: uid,
              selection_mode: "custom",
              custom_title: plan.customTitle || "Project",
              custom_summary: plan.customSummary,
              language: langRef.current,
            });
          } else {
            await selectCourseProject(cid, {
              user_id: uid,
              selection_mode: "suggested",
              suggestion_id: plan.suggestionId,
              language: langRef.current,
            });
          }
          nextProjectState = await toggleCourseProject(cid, {
            user_id: uid,
            enabled: false,
            language: langRef.current,
          });
        }
        if (stage2MutationSeqRef.current[seqKey] !== nextSeq) return;
        updateCoursesState((prev) =>
          mergeCourseModeAndProject(prev, cid, { project_state: nextProjectState })
        );
      } catch (err) {
        if (stage2MutationSeqRef.current[seqKey] === nextSeq && prevProjectState) {
          updateCoursesState((prev) =>
            mergeCourseModeAndProject(prev, cid, { project_state: prevProjectState })
          );
        }
        throw err;
      } finally {
        if (stage2MutationSeqRef.current[seqKey] === nextSeq) {
          stage2MutationSeqRef.current[`${cid}::project_inflight`] = 0;
          setIsUpdatingProject(false);
        }
      }
    },
    [updateCoursesState]
  );

  const handleSyncProjectStudio = useCallback(async () => {
    const cid = selectedCourseIdRef.current;
    if (!cid) return;
    const uid = activeUserRef.current || DEFAULT_USER_ID;
    const res = await syncProjectStudioChapters({
      course_id: cid,
      user_id: uid,
      language: langRef.current,
    });
    const nextWs = res.workspace ?? res.project_state?.workspace ?? null;
    if (nextWs) {
      updateCoursesState((prev) =>
        prev.map((c) => {
          if (c.course_id !== cid || !c.project_state) return c;
          return {
            ...c,
            project_state: {
              ...c.project_state,
              ...(res.project_state || {}),
              workspace: mergeLocalizedProjectWorkspacePreservingUserContent(
                c.project_state.workspace,
                nextWs,
                cid === selectedCourseIdRef.current ? projectDirtyDraftsRef.current : {},
                { selectionMode: c.project_state.selection_mode }
              ),
            },
          };
        })
      );
    }
  }, [updateCoursesState]);

  const handleSaveProjectDraft = useCallback(
    async (
      milestoneId: string,
      deliverableId: string,
      draftContent: string,
      citations: DeliverableCitation[],
      options?: { flush?: boolean; courseId?: string; projectId?: string }
    ) => {
      const cid = options?.courseId || selectedCourseIdRef.current;
      const targetCourse = coursesRef.current.find((c) => c.course_id === cid);
      const ws = targetCourse?.project_state?.workspace;
      const targetProjectId = options?.projectId || ws?.project_id || "";
      if (!cid || !targetProjectId) return;
      const uid = activeUserRef.current || DEFAULT_USER_ID;
      const nowMs = Date.now();

      updateActiveCourseProjectWorkspace(cid, (prevWs) => {
        if (!prevWs) return null;
        return {
          ...prevWs,
          updated_at_ms: nowMs,
          milestones: (prevWs.milestones || []).map((ms) => {
            if (ms.milestone_id !== milestoneId) return ms;
            const nextStatus =
              ms.status === "available" || ms.status === "locked" ? "in_progress" : ms.status;
            return {
              ...ms,
              status: nextStatus,
              deliverables: (ms.deliverables || []).map((deliv) =>
                deliv.deliverable_id === deliverableId
                  ? {
                      ...deliv,
                      draft_content: draftContent,
                      citations,
                      updated_at_ms: nowMs,
                    }
                  : deliv
              ),
            };
          }),
        };
      });

      try {
        const res = await saveProjectStudioDraft({
          course_id: cid,
          project_id: targetProjectId,
          milestone_id: milestoneId,
          deliverable_id: deliverableId,
          draft_content: draftContent,
          citations,
          user_id: uid,
          language: langRef.current,
        });
        if (res.workspace) {
          updateActiveCourseProjectWorkspace(cid, (prevWs) =>
            mergeLocalizedProjectWorkspacePreservingUserContent(
              prevWs,
              res.workspace,
              cid === selectedCourseIdRef.current ? projectDirtyDraftsRef.current : {}
            )
          );
        }
      } catch (err) {
        console.warn("Project Studio draft save warning:", err);
        if (selectedCourseIdRef.current === cid) {
          const scopedDirtyKey = `${milestoneId}::${deliverableId}`;
          if (projectDirtyDraftsRef.current[scopedDirtyKey] === undefined) {
            projectDirtyDraftsRef.current[scopedDirtyKey] = draftContent;
          }
        }
        throw err;
      }
    },
    [updateActiveCourseProjectWorkspace]
  );

  const handleSubmitProjectDeliverable = useCallback(
    async (
      milestoneId: string,
      deliverableId: string,
      draftContent: string,
      citations: DeliverableCitation[]
    ): Promise<ProjectSubmissionRevision | null> => {
      const cid = selectedCourseIdRef.current;
      const ws = activeCourseRef.current?.project_state?.workspace;
      if (!cid || !ws) return null;
      const uid = activeUserRef.current || DEFAULT_USER_ID;

      const res = await submitProjectDeliverable({
        course_id: cid,
        project_id: ws.project_id,
        milestone_id: milestoneId,
        deliverable_id: deliverableId,
        draft_content: draftContent,
        citations,
        user_id: uid,
        language: langRef.current,
      });

      delete projectDirtyDraftsRef.current[`${milestoneId}::${deliverableId}`];
      delete projectDirtyDraftsRef.current[deliverableId];
      if (res.project_state) {
        updateCoursesState((prev) =>
          mergeCourseModeAndProject(prev, cid, { project_state: res.project_state })
        );
      } else if (res.workspace) {
        updateActiveCourseProjectWorkspace(cid, () => res.workspace ?? null);
      } else if (res.milestone || res.revision) {
        updateActiveCourseProjectWorkspace(cid, (prevWs) => {
          if (!prevWs) return null;
          return {
            ...prevWs,
            milestones: (prevWs.milestones || []).map((ms) => {
              if (ms.milestone_id !== milestoneId) return ms;
              const nextMs = res.milestone ? { ...ms, ...res.milestone } : { ...ms };
              if (
                res.revision &&
                !(nextMs.revisions || []).some(
                  (r) => r.revision_id === res.revision!.revision_id
                )
              ) {
                nextMs.revisions = [...(nextMs.revisions || []), res.revision];
              }
              return nextMs;
            }),
          };
        });
      }
      return res.revision ?? null;
    },
    [updateActiveCourseProjectWorkspace, updateCoursesState]
  );

  const handlePinToProjectBlock = useCallback(
    async (input: PinToProjectBlockInput): Promise<ProjectBuildingBlock | null> => {
      const cid = selectedCourseIdRef.current;
      const projState = activeCourseRef.current?.project_state;
      const ws = projState?.workspace;
      if (!cid || !projState?.enabled || !ws) {
        setActiveFeedback(
          langRef.current === "en"
            ? "Enable a Course Project first to pin building blocks."
            : "Hãy bật Project cho môn học trước khi ghim nguyên liệu."
        );
        setTimeout(() => setActiveFeedback(null), 3200);
        return null;
      }
      const uid = activeUserRef.current || DEFAULT_USER_ID;
      const targetMsId =
        input.milestone_id ||
        activeProjectMilestoneIdRef.current ||
        ws.active_milestone_id ||
        ws.milestones?.[0]?.milestone_id ||
        null;

      const optimisticBlock: ProjectBuildingBlock = {
        block_id: `blk_opt_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
        milestone_id: targetMsId,
        kind: input.kind,
        title: truncateTelemetryText(
          input.title || input.content || input.latex || input.diagram_spec || "Pinned Block",
          80
        ),
        content: input.content || "",
        latex: input.latex || "",
        diagram_spec: input.diagram_spec || "",
        source_surface: input.source_surface,
        section_ref: input.section_ref || "",
        page_number: input.page_number ?? null,
        source_file: input.source_file || "",
        created_at_ms: Date.now(),
      };

      pendingPinBlockIdsRef.current.add(optimisticBlock.block_id);
      updateActiveCourseProjectWorkspace(cid, (prevWs) => {
        if (!prevWs) return null;
        return {
          ...prevWs,
          building_blocks: [...(prevWs.building_blocks || []), optimisticBlock],
        };
      });

      setActiveFeedback(
        langRef.current === "en"
          ? `Pinned "${optimisticBlock.title}" to Project tray.`
          : `Đã ghim "${optimisticBlock.title}" vào Khay Project.`
      );
      setTimeout(() => setActiveFeedback(null), 2600);

      try {
        const res = await pinProjectBuildingBlockApi({
          course_id: cid,
          project_id: ws.project_id,
          milestone_id: targetMsId,
          kind: input.kind,
          title: optimisticBlock.title,
          content: optimisticBlock.content,
          latex: optimisticBlock.latex,
          diagram_spec: optimisticBlock.diagram_spec,
          source_surface: input.source_surface,
          section_ref: optimisticBlock.section_ref,
          page_number: optimisticBlock.page_number,
          source_file: optimisticBlock.source_file,
          user_id: uid,
          language: langRef.current,
        });
        pendingPinBlockIdsRef.current.delete(optimisticBlock.block_id);
        if (res.workspace) {
          updateActiveCourseProjectWorkspace(cid, (prevWs) => {
            const merged = mergeLocalizedProjectWorkspacePreservingUserContent(
              prevWs,
              res.workspace,
              cid === selectedCourseIdRef.current ? projectDirtyDraftsRef.current : {}
            );
            if (!merged) return prevWs ?? null;
            const serverBlockIds = new Set(
              (merged.building_blocks || []).map((b) => b.block_id)
            );
            const pendingConcurrent = (prevWs?.building_blocks || []).filter(
              (b) =>
                b.block_id !== optimisticBlock.block_id &&
                pendingPinBlockIdsRef.current.has(b.block_id) &&
                !serverBlockIds.has(b.block_id)
            );
            return pendingConcurrent.length > 0
              ? {
                  ...merged,
                  building_blocks: [
                    ...(merged.building_blocks || []),
                    ...pendingConcurrent,
                  ],
                }
              : merged;
          });
          if (res.block) {
            return res.block;
          }
          const matchedServerBlock = res.workspace.building_blocks?.find(
            (b) =>
              b.title === optimisticBlock.title &&
              b.source_surface === optimisticBlock.source_surface
          );
          return (
            matchedServerBlock ??
            res.workspace.building_blocks?.slice(-1)[0] ??
            optimisticBlock
          );
        } else if (res.block) {
          updateActiveCourseProjectWorkspace(cid, (prevWs) => {
            if (!prevWs) return null;
            return {
              ...prevWs,
              building_blocks: (prevWs.building_blocks || []).map((b) =>
                b.block_id === optimisticBlock.block_id ? res.block! : b
              ),
            };
          });
          return res.block;
        }
      } catch (err) {
        pendingPinBlockIdsRef.current.delete(optimisticBlock.block_id);
        console.warn("Project building block pin API fallback (kept locally):", err);
      }
      return optimisticBlock;
    },
    [updateActiveCourseProjectWorkspace]
  );

  const handleRemoveProjectBuildingBlock = useCallback(
    async (blockId: string) => {
      const cid = selectedCourseIdRef.current;
      const ws = activeCourseRef.current?.project_state?.workspace;
      if (!cid || !ws) return;
      const uid = activeUserRef.current || DEFAULT_USER_ID;

      updateActiveCourseProjectWorkspace(cid, (prevWs) => {
        if (!prevWs) return null;
        return {
          ...prevWs,
          building_blocks: (prevWs.building_blocks || []).filter(
            (b) => b.block_id !== blockId
          ),
        };
      });

      try {
        const res = await deleteProjectBuildingBlockApi(blockId, {
          course_id: cid,
          project_id: ws.project_id,
          user_id: uid,
          language: langRef.current,
        });
        if (res.workspace) {
          updateActiveCourseProjectWorkspace(cid, (prevWs) =>
            mergeLocalizedProjectWorkspacePreservingUserContent(
              prevWs,
              res.workspace,
              cid === selectedCourseIdRef.current ? projectDirtyDraftsRef.current : {}
            )
          );
        }
      } catch (err) {
        console.warn("Delete project building block warning:", err);
      }
    },
    [updateActiveCourseProjectWorkspace]
  );

  const handleExportProjectPortfolio = useCallback(async () => {
    const cid = selectedCourseIdRef.current;
    const course = activeCourseRef.current;
    const ws = course?.project_state?.workspace;
    if (!cid || !ws) return;
    const uid = activeUserRef.current || DEFAULT_USER_ID;
    const curLang = langRef.current;

    const dirtyMap = projectDirtyDraftsRef.current;
    let hasDirtyForWs = false;
    const wsWithDirtyDrafts: ProjectStudioWorkspace = {
      ...ws,
      milestones: (ws.milestones || []).map((ms) => ({
        ...ms,
        deliverables: (ms.deliverables || []).map((deliv) => {
          const scopedKey = `${ms.milestone_id}::${deliv.deliverable_id}`;
          const dirty =
            dirtyMap[scopedKey] !== undefined
              ? dirtyMap[scopedKey]
              : dirtyMap[deliv.deliverable_id];
          if (dirty !== undefined) {
            hasDirtyForWs = true;
            return { ...deliv, draft_content: dirty };
          }
          return deliv;
        }),
      })),
    };

    let markdown = "";
    let filename = "";
    if (!hasDirtyForWs) {
      try {
        const apiRes = await exportProjectPortfolioApi(cid, ws.project_id, uid, curLang);
        markdown = apiRes.markdown || "";
        filename = apiRes.filename || "";
      } catch {
        // Fallback cleanly to client-side academic portfolio builder
      }
    }

    if (!markdown.trim()) {
      const discLabel = course?.mode_state
        ? getDisciplineLabel(resolveEffectiveDisciplineCategory(course.mode_state), curLang)
        : undefined;
      markdown = buildProjectPortfolioMarkdown({
        workspace: wsWithDirtyDrafts,
        courseTitle: course?.title,
        disciplineLabel: discLabel,
        language: curLang,
      });
    }

    const safeTitle = (ws.title || "capstone_portfolio")
      .replace(/[^a-zA-Z0-9_-]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .slice(0, 48);
    const resolvedFilename =
      filename ||
      `${curLang === "en" ? "project_portfolio" : "ho_so_du_an"}_${safeTitle || "export"}.md`;

    const blob = new Blob(["\uFEFF" + markdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = resolvedFilename.endsWith(".md")
      ? resolvedFilename
      : `${resolvedFilename}.md`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }, []);

  const handleJumpFromProjectToChapter = useCallback(
    (target: ProjectChapterJumpTarget) => {
      const course = activeCourseRef.current;
      const projState = course?.project_state;
      const ws = projState?.workspace;
      const chapterLinks = projState?.chapter_links?.length
        ? projState.chapter_links
        : ws?.chapter_links || [];
      const matchedMs = target.milestoneId
        ? ws?.milestones?.find((m) => m.milestone_id === target.milestoneId)
        : undefined;
      const matchedLink = chapterLinks.find(
        (lnk) =>
          (target.milestoneId && lnk.milestone_ids?.includes(target.milestoneId)) ||
          (target.chapterName &&
            lnk.chapter_name &&
            lnk.chapter_name.trim().toLowerCase() === target.chapterName.trim().toLowerCase())
      );

      const tocEntries = documentDetails?.table_of_contents || {};
      const tocSection =
        target.chapterName && tocEntries[target.chapterName]?.length
          ? tocEntries[target.chapterName][0]
          : "";
      const secMatch = sectionsRef.current.find(
        (s) =>
          (target.sectionName &&
            s.section.trim().toLowerCase() === target.sectionName.trim().toLowerCase()) ||
          (target.chapterName &&
            (s.chapter || "").trim().toLowerCase() === target.chapterName.trim().toLowerCase())
      );

      const resolvedSec =
        target.sectionName ||
        matchedMs?.linked_sections?.[0] ||
        matchedLink?.section_names?.[0] ||
        tocSection ||
        secMatch?.section ||
        sectionsRef.current[0]?.section ||
        target.chapterName ||
        "";

      const resolvedDocId = target.sourceFile || matchedLink?.document_name || "";
      const secExistsInCurrent = resolvedSec
        ? sectionsRef.current.some(
            (s) => s.section.trim().toLowerCase() === resolvedSec.trim().toLowerCase()
          )
        : false;

      if (resolvedSec) {
        if (!secExistsInCurrent && resolvedDocId && resolvedDocId !== activeContextRef.current.file) {
          handleSelectCourseDoc(resolvedDocId);
          setTimeout(() => {
            handleSelectSectionRef.current(resolvedSec);
          }, 80);
        } else {
          handleSelectSectionRef.current(resolvedSec);
        }
      } else {
        syncOmniTab("scratchpad");
      }

      if (target.openReader || target.pageNumber != null) {
        readerSeqRef.current += 1;
        setReaderJumpRequest({
          seq: readerSeqRef.current,
          section: resolvedSec || activeContextRef.current.section,
          pageNumber: target.pageNumber,
          sourceFile: resolvedDocId || undefined,
        });
        setIsReaderOpen(true);
      }

      if (target.focusConcept) {
        setActiveFeedback(
          langRef.current === "en"
            ? `Jumped to "${resolvedSec || target.chapterName}" to review: ${target.focusConcept}`
            : `Đã nhảy về "${resolvedSec || target.chapterName}" để ôn lại: ${target.focusConcept}`
        );
        setTimeout(() => setActiveFeedback(null), 3500);
      }
    },
    [documentDetails?.table_of_contents, handleSelectCourseDoc, syncOmniTab]
  );

  useEffect(() => {
    const timer = setTimeout(() => {
      const uid = activeUserRef.current;
      void loadHealth();
      void loadDocuments();
      void loadUsers();
      void loadDueFsrs(uid, "", "");
      void loadActiveSession("", "", uid, "");
    }, 0);
    return () => clearTimeout(timer);
  }, [loadHealth, loadDocuments, loadUsers, loadDueFsrs, loadActiveSession]);

  useEffect(() => {
    if (!selectedCourseId && !selectedDocument) return;
    const timer = setTimeout(() => {
      void refreshDocumentWorkspace(selectedDocument, activeUserId);
    }, 0);
    return () => clearTimeout(timer);
  }, [selectedCourseId, selectedDocument, activeUserId, refreshDocumentWorkspace]);

  useEffect(() => {
    if (!selectedCourseId && !selectedDocument) return;
    if (selectedDocument && !selectedSection) return;
    const timer = setTimeout(() => {
      void loadActiveSession(selectedDocument, selectedSection, activeUserId, selectedCourseId);
    }, 0);
    return () => clearTimeout(timer);
  }, [selectedCourseId, selectedDocument, selectedSection, activeUserId, loadActiveSession]);

  useEffect(() => {
    if (!selectedCourseId || !activeCourse) return;
    const bgStatus = activeCourse.mode_state?.bg_extraction_status;
    if (bgStatus !== "pending" && bgStatus !== "processing") return;
    const uid = activeUserRef.current || DEFAULT_USER_ID;
    const timer = setInterval(() => {
      const targetCid = selectedCourseId;
      const capturedSeqs = captureStage2SeqSnapshot(targetCid);
      void fetchCourseMode(targetCid, uid, langRef.current)
        .then((res) => {
          handleMergeCourseStage2State(
            targetCid,
            res.mode_state,
            res.project_state,
            capturedSeqs
          );
          if (res.mode_state?.bg_extraction_status === "completed") {
            void loadCoursesRef.current(uid);
          }
        })
        .catch(() => {});
    }, 1500);
    return () => clearInterval(timer);
  }, [
    selectedCourseId,
    activeCourse,
    captureStage2SeqSnapshot,
    handleMergeCourseStage2State,
  ]);

  // WebSocket Subscription
  useEffect(() => {
    const ws = createWebSocketClient(sessionId);
    wsClientRef.current = ws;
    ws.connect();

    const unsubscribeImplicitObs = ws.onImplicitObservation((obs) => {
      implicitObsHandlersRef.current.forEach((h) => h(obs));
    });

    const unsubscribeUIActions = ws.onUIActionEvent((ev) => {
      if (ev.type === "UI_ACTION" && ev.payload?.await_continuation) {
        activeContinuationRef.current = true;
        setIsContinuationActive(true);
      }
      uiActionEventHandlersRef.current.forEach((h) => h(ev));
    });

    const unsubscribe = ws.subscribe((msg) => {
      const trackLiveBoardAction = (act?: BoardActionItem) => {
        if (!act) return;
        if (act.op === "new_sheet") {
          streamingBoardNarrationRef.current = null;
          return;
        }
        if (act.op === "emphasize" || act.op === "strike_out") {
          if (act.target_id) setActiveBoardItemId(act.target_id);
          streamingBoardNarrationRef.current = null;
          return;
        }
        if (act.id) {
          const resolvedId = act.op === "trace_step" ? act.table_id || "trace_1" : act.id;
          setActiveBoardItemId(resolvedId);
          if (
            ["write_eq", "transform_eq", "pin_excerpt", "pin_figure", "trace_step"].includes(act.op)
          ) {
            streamingBoardNarrationRef.current = {
              itemId: resolvedId,
              allowAppend: !(act.narration && act.narration.trim()),
            };
          } else {
            streamingBoardNarrationRef.current = null;
          }
        }
      };

      if (msg.type === "CONNECTED") {
        if (!ambientCopilotRef.current) {
          ws.sendAmbientCopilotToggle(false, activeUserRef.current);
        }
      } else if (msg.type === "BARGE_IN_ACK") {
        activeContinuationRef.current = false;
        setIsContinuationActive(false);
      } else if (msg.type === "PROACTIVE_NUDGE") {
        const nudgeMsg = String(msg.payload?.message || "").trim();
        const rawChips = Array.isArray(msg.payload?.action_chips)
          ? (msg.payload.action_chips as import("./types").ProactiveActionChip[])
          : [];
        const regime = String(msg.payload?.regime || "IDLE_NUDGE");
        if (nudgeMsg && ambientCopilotRef.current) {
          setMessages((prev) => {
            const last = prev[prev.length - 1];
            if (last && last.role === "tutor" && last.content.trim() === nudgeMsg) {
              return prev;
            }
            const frameTier = !selectedCourseIdRef.current && !activeContextRef.current.file
              ? ("global" as const)
              : courseViewModeRef.current === "course" || !activeContextRef.current.section
                ? ("course" as const)
                : ("section" as const);
            return capUiMessages([
              ...prev,
              {
                id: `proactive_${Date.now()}`,
                role: "tutor",
                content: nudgeMsg,
                timestamp: new Date().toLocaleTimeString(),
                metadata: {
                  agent_name: "professor",
                  frame_tier: frameTier,
                  course_id: selectedCourseIdRef.current || undefined,
                  section_scope: frameTier === "section" ? activeContextRef.current.section : "",
                  ...(rawChips.length > 0 ? { action_chips: rawChips } : {}),
                  proactive_regime: regime,
                },
              },
            ]);
          });
        }
      } else if (msg.type === "WIDGET_FEEDBACK") {
        setActiveFeedback(
          msg.payload?.hint ||
            (langRef.current === "en" ? "Context synced" : "Đã đồng bộ ngữ cảnh")
        );
        setTimeout(() => setActiveFeedback(null), 3000);
      } else if (msg.type === "AMBIENT_BOARD_FEEDBACK") {
        setIsAmbientChecking(false);
        const amb = (msg.payload || {}) as {
          source?: string;
          board_actions?: BoardActionItem[];
          has_error?: boolean;
          hint?: string;
        };
        if (Array.isArray(amb.board_actions) && amb.board_actions.length > 0) {
          const mergedBoard = applyBoardActionsClient(
            boardStateRef.current,
            amb.board_actions,
            activeContextRef.current.section || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1")
          );
          syncBoardState(mergedBoard);
        }
        if (amb.hint) {
          setActiveFeedback(amb.hint);
          setTimeout(() => setActiveFeedback(null), 3800);
        }
      } else if (
        msg.type === "INGESTION_PROGRESS" ||
        msg.type === "BG_EXTRACTION_PROGRESS" ||
        msg.type === "COURSE_MODE_UPDATED"
      ) {
        const ingPayload = msg.payload as
          | (IngestionStatusData & {
              section_status?: string;
              course_id?: string;
              doc_id?: string;
              bg_extraction_status?: BgExtractionStatus;
              bg_extraction_progress?: number;
              deep_ready?: boolean;
              mode_state?: CourseModeState;
              project_state?: CourseProjectState;
            })
          | undefined;
        if (ingPayload) {
          const targetDoc = ingPayload.doc_id || ingPayload.file_name || "";
          const targetCourseId =
            ingPayload.course_id ||
            (activeContextRef.current.file.startsWith("course::")
              ? activeContextRef.current.file.slice("course::".length)
              : "");
          const belongsToActiveDoc = Boolean(
            targetDoc && targetDoc === activeContextRef.current.file
          );
          const belongsToActiveCourse = Boolean(
            (ingPayload.course_id && ingPayload.course_id === selectedCourseIdRef.current) ||
              activeCourseRef.current?.documents?.some((d) => d.doc_id === targetDoc)
          );
          if (belongsToActiveDoc) {
            setIngestionStatus(ingPayload);
          }
          if (targetCourseId && (ingPayload.mode_state || ingPayload.project_state)) {
            handleMergeCourseStage2State(
              targetCourseId,
              ingPayload.mode_state,
              ingPayload.project_state
            );
          } else if (
            targetCourseId &&
            (ingPayload.bg_extraction_status !== undefined ||
              ingPayload.bg_extraction_progress !== undefined ||
              ingPayload.deep_ready !== undefined ||
              ingPayload.status === "completed")
          ) {
            updateCoursesState((prev) => {
              const matchedMode = prev.find(
                (c) => c.course_id === targetCourseId
              )?.mode_state;
              if (!matchedMode) return prev;
              const nextStatus: BgExtractionStatus =
                ingPayload.bg_extraction_status ||
                (ingPayload.status === "completed" || ingPayload.deep_ready
                  ? "completed"
                  : matchedMode.bg_extraction_status);
              const nextProg =
                typeof ingPayload.bg_extraction_progress === "number"
                  ? ingPayload.bg_extraction_progress
                  : typeof ingPayload.percent === "number"
                    ? ingPayload.percent
                    : nextStatus === "completed"
                      ? 100
                      : matchedMode.bg_extraction_progress;
              return patchCourseBgExtractionFields(prev, targetCourseId, {
                bg_extraction_status: nextStatus,
                bg_extraction_progress: nextProg,
                deep_ready: Boolean(
                  ingPayload.deep_ready ?? nextStatus === "completed"
                ),
                updated_at_ms: Date.now(),
              });
            });
          }
          if (
            ingPayload.section_status === "ready" ||
            ingPayload.status === "completed" ||
            ingPayload.bg_extraction_status === "completed"
          ) {
            void loadCoursesRef.current(activeUserRef.current);
            if (belongsToActiveCourse && selectedCourseIdRef.current) {
              const targetCid = selectedCourseIdRef.current;
              const capturedSeqs = captureStage2SeqSnapshot(targetCid);
              void fetchCourseMode(
                targetCid,
                activeUserRef.current,
                langRef.current
              )
                .then((res) =>
                  handleMergeCourseStage2State(
                    targetCid,
                    res.mode_state,
                    res.project_state,
                    capturedSeqs
                  )
                )
                .catch(() => {});
            }
            if (belongsToActiveDoc || belongsToActiveCourse) {
              void refreshSectionsAndGraphSilent(
                activeContextRef.current.file || targetDoc
              );
            }
          }
        }
      } else if (msg.type === "PREREQUISITE_CHECK") {
        setPrerequisiteCheck(msg.payload as PrerequisiteCheckPayload);
        setIsThinking(false);
        setIsLessonStreaming(false);
      } else if (msg.type === "CHAT_RESPONSE") {
        const meta = msg.payload?.metadata as Record<string, unknown> | undefined;
        if (meta?.session && typeof meta.session === "object") {
          setActiveSession(meta.session as ActiveLessonSession);
        }
        if (meta?.board_state && typeof meta.board_state === "object") {
          syncBoardState(meta.board_state as BoardStateData);
          syncOmniTab("scratchpad");
        } else if (Array.isArray(meta?.board_actions) && meta.board_actions.length > 0) {
          const nextBoard = applyBoardActionsClient(
            boardStateRef.current,
            meta.board_actions as BoardActionItem[],
            activeContextRef.current.section || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1")
          );
          syncBoardState(nextBoard);
          syncOmniTab("scratchpad");
        }
        if (
          Array.isArray(meta?.visual_actions) &&
          meta.visual_actions.length > 0 &&
          !(Array.isArray(meta?.board_actions) && meta.board_actions.length > 0) &&
          !meta?.board_state
        ) {
          foldVisualActionsOntoBoard(meta.visual_actions as VisualActionPayload[]);
          syncOmniTab("scratchpad");
        }
        const snap = captureSnapshot(boardStateRef.current, activeOmniTabRef.current);
        const isPopDigest = meta?.stack_event === "popped";
        const navTarget =
          meta?.navigate_to && typeof meta.navigate_to === "object"
            ? (meta.navigate_to as CourseNavigateTarget)
            : undefined;
        setMessages((prev) => [
          ...prev,
          {
            id: `msg_${Date.now()}`,
            role: "tutor",
            content: msg.payload?.content || "",
            timestamp: new Date().toLocaleTimeString(),
            metadata: {
              ...(meta || {}),
              is_return_digest: isPopDigest || undefined,
              return_digest: isPopDigest ? String(meta?.return_digest || msg.payload?.content || "") : undefined,
              board_snapshot: snap,
            },
          },
        ]);
        setIsThinking(false);
        if (Array.isArray(meta?.verified_concepts) && meta.verified_concepts.length && (activeContextRef.current.file || selectedCourseIdRef.current)) {
          void refreshDocumentWorkspace(activeContextRef.current.file);
        }
        if (navTarget?.course_id) {
          setTimeout(() => {
            void handleSelectCourseRef.current(navTarget.course_id);
          }, 220);
        }
      } else if (msg.type === "CHAT_STREAM_EVENT") {
        const payload = msg.payload || {};
        const kind = String(payload.kind || "");
        const content = String(payload.content || payload.message || "");
        const extra = (payload.payload || {}) as Record<string, unknown>;
        const rawActions = Array.isArray(extra.visual_actions)
          ? (extra.visual_actions as VisualActionPayload[])
          : undefined;
        const rawAct = extra.visual_action as VisualActionPayload | undefined;
        const rawBoardAct = extra.board_action as BoardActionItem | undefined;
        const rawBoardState =
          extra.board_state && typeof extra.board_state === "object"
            ? (extra.board_state as BoardStateData)
            : undefined;

        if (kind === "status") {
          if (extra.narration_delta && typeof extra.target_id === "string" && content) {
            if (stepperModeRef.current === "chat" && activeChatStreamTargetRef.current.tier === "section") {
              stepperRef.current.enqueueBoardNarrationDelta(extra.target_id, content);
            } else if (
              activeChatStreamTargetRef.current.tier !== "course" &&
              activeChatStreamTargetRef.current.tier !== "global"
            ) {
              syncBoardState(
                appendLiveNarrationToBoard(boardStateRef.current, extra.target_id, content)
              );
            }
          } else {
            if (extra.stage_directive && typeof extra.stage_directive === "object") {
              const stDir = extra.stage_directive as StageDirectivePayload;
              if (stepperModeRef.current) {
                stepperRef.current.enqueueStageDirective(stDir);
              } else {
                const mappedMode = stDir.mode === "board_end" ? "board" : stDir.mode;
                if (mappedMode) setAutoStageCue(mappedMode);
              }
            }
            if (content && extra.stack_event !== "popped") {
              setStreamStatusText(content);
            }
          }
          if (extra.stack_event === "popped") {
            setStreamStatusText("");
            if (rawBoardState) {
              syncBoardState(rawBoardState);
              syncOmniTab("scratchpad");
            }
            if (extra.session && typeof extra.session === "object") {
              setActiveSession(extra.session as ActiveLessonSession);
            }
            const digestText = String(
              extra.return_digest ||
                payload.message ||
                (langRef.current === "en" ? "Returned to main lesson." : "Đã quay lại bài chính.")
            );
            setMessages((prev) =>
              capUiMessages([
                ...prev,
                {
                  id: `pop_qa_${Date.now()}_${Math.random().toString(36).substring(2, 6)}`,
                  role: "tutor",
                  content: digestText,
                  timestamp: new Date().toLocaleTimeString(),
                  metadata: {
                    is_return_digest: true,
                    return_digest: digestText,
                    section_scope: activeContextRef.current.section,
                    frame_tier: "section",
                  },
                },
              ])
            );
          }
        } else if (kind === "token_delta" && content) {
          setIsThinking(false);
          setStreamStatusText("");
          if (stepperModeRef.current === "chat" && activeChatStreamTargetRef.current.tier === "section") {
            stepperRef.current.enqueueProseDelta(content);
          } else {
            if (
              activeChatStreamTargetRef.current.tier !== "course" &&
              activeChatStreamTargetRef.current.tier !== "global" &&
              streamingBoardNarrationRef.current?.allowAppend
            ) {
              syncBoardState(
                appendLiveNarrationToBoard(
                  boardStateRef.current,
                  streamingBoardNarrationRef.current.itemId,
                  content
                )
              );
            }
            const streamTarget = activeChatStreamTargetRef.current;
            setMessages((prev) => {
              const last = prev[prev.length - 1];
              if (last && last.role === "tutor" && last.metadata?.is_chat_streaming) {
                const updated = [...prev];
                updated[updated.length - 1] = {
                  ...last,
                  content: last.content + content,
                };
                return updated;
              }
              return capUiMessages([
                ...prev,
                {
                  id: `chat_stream_${Date.now()}_${Math.random().toString(36).substring(2, 6)}`,
                  role: "tutor",
                  content,
                  timestamp: new Date().toLocaleTimeString(),
                  metadata: {
                    is_streaming: true,
                    is_chat_streaming: true,
                    section_scope: streamTarget.section,
                    frame_tier: streamTarget.tier,
                  },
                },
              ]);
            });
          }
        } else if (kind === "board_action") {
          if (
            stepperModeRef.current === "chat" &&
            activeChatStreamTargetRef.current.tier === "section" &&
            rawBoardAct
          ) {
            stepperRef.current.enqueueBoardAction(rawBoardAct, Boolean(extra.in_board_block));
          } else {
            const nextBoard = rawBoardState
              ? rawBoardState
              : applyBoardActionsClient(
                  boardStateRef.current,
                  rawBoardAct ? [rawBoardAct] : [],
                  activeContextRef.current.section || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1")
                );
            syncBoardState(nextBoard);
            syncOmniTab("scratchpad");
            trackLiveBoardAction(rawBoardAct);
            if (
              rawBoardAct &&
              ["write_eq", "transform_eq", "plot_math", "vector_space", "diagram_flow", "matrix_op", "fill_blank", "pin_excerpt", "pin_simulation", "trace_step"].includes(
                rawBoardAct.op
              )
            ) {
              if (rawBoardAct.narration) {
                speakBoardText(rawBoardAct.narration, rawBoardAct.id);
              }
              const refId =
                rawBoardAct.op === "trace_step" ? rawBoardAct.table_id || "trace_1" : rawBoardAct.id;
              if (refId && !extra.in_board_block) {
                setMessages((prev) => {
                  const revIdx = [...prev]
                    .reverse()
                    .findIndex((m) => Boolean(m.metadata?.is_chat_streaming));
                  if (revIdx === -1) return prev;
                  const targetIdx = prev.length - 1 - revIdx;
                  const target = prev[targetIdx];
                  if (target.content.includes(`(board:${refId})`)) return prev;
                  const updated = [...prev];
                  updated[targetIdx] = {
                    ...target,
                    content: `${target.content} [↗ #${refId}](board:${refId}) `,
                  };
                  return updated;
                });
              }
            }
          }
        } else if (kind === "visual_action") {
          const visList = rawAct ? [rawAct] : rawActions || [];
          if (visList.length > 0 && !rawBoardState) {
            foldVisualActionsOntoBoard(visList);
            syncOmniTab("scratchpad");
          }
        } else if (kind === "final") {
          streamingBoardNarrationRef.current = null;
          setIsThinking(false);
          setStreamStatusText("");
          const stepperWasChat = stepperModeRef.current === "chat";
          const finalizeChatEvent = () => {
            if (extra.session && typeof extra.session === "object") {
              setActiveSession(extra.session as ActiveLessonSession);
            }
            if (rawBoardState && !stepperRef.current.stepperState.isActive) {
              syncBoardState(rawBoardState);
              syncOmniTab("scratchpad");
            }
            const snap = captureSnapshot(boardStateRef.current, activeOmniTabRef.current);
            const isPopDigest = extra.stack_event === "popped";
            const verifiedList = Array.isArray(extra.verified_concepts)
              ? (extra.verified_concepts as string[])
              : undefined;
            const boardActionsList = Array.isArray(extra.board_actions)
              ? (extra.board_actions as BoardActionItem[])
              : undefined;
            const sourcesList = Array.isArray(extra.sources)
              ? (extra.sources as string[])
              : undefined;
            const scopeTier =
              extra.scope_tier === "section" ||
              extra.scope_tier === "document" ||
              extra.scope_tier === "library"
                ? extra.scope_tier
                : undefined;
            const scopeLabel =
              typeof extra.scope_label === "string" && extra.scope_label
                ? extra.scope_label
                : undefined;
            const matchedSections = Array.isArray(extra.matched_sections)
              ? (extra.matched_sections as string[])
              : undefined;
            const sourceLabels =
              extra.source_labels && typeof extra.source_labels === "object"
                ? (extra.source_labels as Record<string, string>)
                : undefined;
            const matchedCourses = Array.isArray(extra.matched_courses)
              ? (extra.matched_courses as MatchedCourseRef[])
              : undefined;
            const resolvedCourseMetaId =
              typeof extra.course_id === "string" && extra.course_id ? extra.course_id : undefined;
            const navTarget =
              extra.navigate_to && typeof extra.navigate_to === "object"
                ? (extra.navigate_to as CourseNavigateTarget)
                : undefined;
            const frameTier =
              extra.frame_tier === "global" ||
              extra.frame_tier === "course" ||
              extra.frame_tier === "section" ||
              extra.frame_tier === "side"
                ? extra.frame_tier
                : !selectedCourseIdRef.current && !activeContextRef.current.file
                  ? "global"
                  : scopeTier === "document" || scopeTier === "library"
                    ? "course"
                    : "section";
            const delegatedFrom =
              typeof extra.delegated_from_section === "string" && extra.delegated_from_section
                ? extra.delegated_from_section
                : undefined;
            const resolvedSecScope =
              frameTier === "course" || frameTier === "global"
                ? ""
                : activeChatStreamTargetRef.current.section || activeContextRef.current.section;
            setMessages((prev) => {
              const updated = [...prev];
              if (frameTier === "course" || frameTier === "global") {
                for (let k = updated.length - 1; k >= 0; k--) {
                  if (updated[k].role === "user") {
                    updated[k] = {
                      ...updated[k],
                      metadata: {
                        ...updated[k].metadata,
                        section_scope: "",
                        frame_tier: frameTier,
                        ...(delegatedFrom ? { delegated_from_section: delegatedFrom } : {}),
                      },
                    };
                    break;
                  }
                }
              }
              const revIdx = [...updated].reverse().findIndex((m) =>
                Boolean(
                  m.metadata?.is_chat_streaming || (stepperWasChat && m.metadata?.is_stepper_bubble)
                )
              );
              if (revIdx !== -1) {
                const targetIdx = updated.length - 1 - revIdx;
                const target = updated[targetIdx];
                updated[targetIdx] = {
                  ...target,
                  content: stepperWasChat ? target.content : content || target.content,
                  metadata: {
                    ...target.metadata,
                    is_streaming: false,
                    is_chat_streaming: false,
                    is_stepper_bubble: false,
                    sources: sourcesList,
                    source_labels: sourceLabels,
                    matched_courses: matchedCourses,
                    course_id: resolvedCourseMetaId,
                    navigate_to: navTarget || null,
                    scope_tier: scopeTier,
                    scope_label: scopeLabel,
                    matched_sections: matchedSections,
                    verified_concepts: verifiedList,
                    frame_tier: frameTier,
                    delegated_from_section: delegatedFrom,
                    section_scope: resolvedSecScope,
                    board_actions: boardActionsList?.length ? boardActionsList : target.metadata?.board_actions,
                    is_return_digest: isPopDigest || undefined,
                    return_digest: isPopDigest ? String(extra.return_digest || content || "") : undefined,
                    board_snapshot: snap,
                  },
                };
                return updated;
              }
              if (!content) return updated;
              return capUiMessages([
                ...updated,
                {
                  id: `chat_final_${Date.now()}`,
                  role: "tutor",
                  content,
                  timestamp: new Date().toLocaleTimeString(),
                  metadata: {
                    sources: sourcesList,
                    source_labels: sourceLabels,
                    matched_courses: matchedCourses,
                    course_id: resolvedCourseMetaId,
                    navigate_to: navTarget || null,
                    scope_tier: scopeTier,
                    scope_label: scopeLabel,
                    matched_sections: matchedSections,
                    verified_concepts: verifiedList,
                    frame_tier: frameTier,
                    delegated_from_section: delegatedFrom,
                    section_scope: resolvedSecScope,
                    board_actions: boardActionsList?.length ? boardActionsList : undefined,
                    is_return_digest: isPopDigest || undefined,
                    return_digest: isPopDigest ? String(extra.return_digest || content || "") : undefined,
                    board_snapshot: snap,
                  },
                },
              ]);
            });
            if (verifiedList?.length && (activeContextRef.current.file || selectedCourseIdRef.current)) {
              void refreshDocumentWorkspace(activeContextRef.current.file);
            }
            const hasMoreCont =
              Array.isArray(extra.ui_actions) &&
              extra.ui_actions.some(
                (ua: unknown) =>
                  Boolean(ua && typeof ua === "object" && (ua as { await_continuation?: boolean }).await_continuation)
              );
            if (!hasMoreCont) {
              activeContinuationRef.current = false;
              setIsContinuationActive(false);
            }
            if (navTarget?.course_id) {
              setTimeout(() => {
                void handleSelectCourseRef.current(navTarget.course_id, navTarget.doc_id);
              }, 220);
            }
          };
          if (stepperWasChat) {
            deferredSettlementRef.current = finalizeChatEvent;
            stepperRef.current.markStreamComplete();
          } else {
            finalizeChatEvent();
          }
        } else if (kind === "error") {
          deferredSettlementRef.current = null;
          stepperModeRef.current = null;
          setIsThinking(false);
          setStreamStatusText("");
          setMessages((prev) =>
            capUiMessages([
              ...prev.map((m) =>
                m.metadata?.is_chat_streaming
                  ? { ...m, metadata: { ...m.metadata, is_streaming: false, is_chat_streaming: false } }
                  : m
              ),
              ...(content
                ? [
                    {
                      id: `chat_err_${Date.now()}`,
                      role: "tutor" as const,
                      content: `⚠️ ${content}`,
                      timestamp: new Date().toLocaleTimeString(),
                    },
                  ]
                : []),
            ])
          );
        }
      } else if (msg.type === "LESSON_EVENT") {
        const payload = msg.payload || {};
        const kind = String(payload.kind || "");
        const content = String(payload.content || payload.message || "");
        const extra = (payload.payload || {}) as Record<string, unknown>;
        const rawActions = Array.isArray(extra.visual_actions)
          ? (extra.visual_actions as VisualActionPayload[])
          : undefined;
        const rawAct = extra.visual_action as VisualActionPayload | undefined;
        const rawBoardAct = extra.board_action as BoardActionItem | undefined;
        const rawBoardActions = Array.isArray(extra.board_actions)
          ? (extra.board_actions as BoardActionItem[])
          : undefined;
        const rawBoardState =
          extra.board_state && typeof extra.board_state === "object"
            ? (extra.board_state as BoardStateData)
            : undefined;
        const rawSim = extra.simulation as InteractiveSimulationData | undefined;
        const agentName = typeof payload.agent_name === "string" ? payload.agent_name : undefined;

        if (kind === "status" && extra.priority_jump && payload.message) {
          setActiveFeedback(String(payload.message));
          setTimeout(() => setActiveFeedback(null), 4000);
        }

        if (
          kind === "status" &&
          payload.message &&
          !extra.narration_delta &&
          !extra.stage_directive &&
          !extra.stack_event &&
          !extra.priority_jump
        ) {
          setStreamStatusText(String(payload.message));
        }

        if (kind === "status" && extra.narration_delta && typeof extra.target_id === "string" && content) {
          if (stepperModeRef.current === "lesson") {
            stepperRef.current.enqueueBoardNarrationDelta(extra.target_id, content);
          } else {
            syncBoardState(appendLiveNarrationToBoard(boardStateRef.current, extra.target_id, content));
          }
        }

        if (kind === "status" && extra.stage_directive && typeof extra.stage_directive === "object") {
          const stDir = extra.stage_directive as StageDirectivePayload;
          if (stepperModeRef.current === "lesson") {
            stepperRef.current.enqueueStageDirective(stDir);
          } else {
            const mappedMode = stDir.mode === "board_end" ? "board" : stDir.mode;
            if (mappedMode) setAutoStageCue(mappedMode);
          }
        }

        if (kind === "status" && extra.stack_event === "popped") {
          if (rawBoardState) {
            syncBoardState(rawBoardState);
            syncOmniTab("scratchpad");
          }
          if (extra.session && typeof extra.session === "object") {
            setActiveSession(extra.session as ActiveLessonSession);
          }
          const digestText = String(
            extra.return_digest ||
              payload.message ||
              (langRef.current === "en" ? "Returned to main lesson." : "Đã quay lại bài chính.")
          );
          setMessages((prev) => [
            ...prev,
            {
              id: `pop_${Date.now()}_${Math.random().toString(36).substring(2, 6)}`,
              role: "tutor",
              content: digestText,
              timestamp: new Date().toLocaleTimeString(),
              mode: "LEARNING",
              metadata: {
                agent_name: "professor",
                is_return_digest: true,
                return_digest: digestText,
                section_scope: activeContextRef.current.section,
                frame_tier: "section",
              },
            },
          ]);
        }

        if (kind === "token_delta" && content) {
          setIsLessonStreaming(true);
          setIsThinking(false);
          if (stepperModeRef.current === "lesson") {
            stepperRef.current.enqueueProseDelta(content);
          } else {
            if (streamingBoardNarrationRef.current?.allowAppend) {
              syncBoardState(
                appendLiveNarrationToBoard(
                  boardStateRef.current,
                  streamingBoardNarrationRef.current.itemId,
                  content
                )
              );
            }
            setMessages((prev) => {
              const last = prev[prev.length - 1];
              if (
                last &&
                last.role === "tutor" &&
                last.metadata?.is_streaming &&
                last.metadata?.agent_name === agentName
              ) {
                const updated = [...prev];
                updated[updated.length - 1] = {
                  ...last,
                  content: last.content + content,
                };
                return updated;
              }
              return [
                ...prev,
                {
                  id: `stream_${Date.now()}_${Math.random().toString(36).substring(2, 6)}`,
                  role: "tutor",
                  content,
                  timestamp: new Date().toLocaleTimeString(),
                  mode: "LEARNING",
                  metadata: {
                    agent_name: agentName,
                    is_streaming: true,
                    section_scope: activeContextRef.current.section,
                    frame_tier: "section",
                  },
                },
              ];
            });
          }
        }

        if (kind === "board_action") {
          if (stepperModeRef.current === "lesson") {
            const acts = rawBoardActions?.length ? rawBoardActions : rawBoardAct ? [rawBoardAct] : [];
            for (const act of acts) {
              stepperRef.current.enqueueBoardAction(act, Boolean(extra.in_board_block));
            }
          } else {
            const nextBoard = rawBoardState
              ? rawBoardState
              : applyBoardActionsClient(
                  boardStateRef.current,
                  rawBoardAct ? [rawBoardAct] : rawBoardActions || [],
                  activeContextRef.current.section || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1")
                );
            syncBoardState(nextBoard);
            syncOmniTab("scratchpad");
            const trackedAct = rawBoardAct || rawBoardActions?.[rawBoardActions.length - 1];
            trackLiveBoardAction(trackedAct);
            if (
              trackedAct &&
              ["write_eq", "transform_eq", "plot_math", "vector_space", "diagram_flow", "matrix_op", "fill_blank", "pin_excerpt", "pin_simulation", "trace_step"].includes(
                trackedAct.op
              )
            ) {
              if (trackedAct.narration) {
                speakBoardText(trackedAct.narration, trackedAct.id);
              }
              const refId =
                trackedAct.op === "trace_step" ? trackedAct.table_id || "trace_1" : trackedAct.id;
              if (refId && !extra.in_board_block) {
                setMessages((prev) => {
                  const revIdx = [...prev]
                    .reverse()
                    .findIndex((m) => Boolean(m.metadata?.is_streaming));
                  if (revIdx === -1) return prev;
                  const targetIdx = prev.length - 1 - revIdx;
                  const target = prev[targetIdx];
                  if (target.content.includes(`(board:${refId})`)) return prev;
                  const updated = [...prev];
                  updated[targetIdx] = {
                    ...target,
                    content: `${target.content} [↗ #${refId}](board:${refId}) `,
                  };
                  return updated;
                });
              }
            }
            const pinnedAct = rawBoardAct || rawBoardActions?.[0];
            if (pinnedAct && (pinnedAct.page_number != null || pinnedAct.section_ref)) {
              setLatestTeacherLoc({
                section: pinnedAct.section_ref || activeContextRef.current.section,
                pageNumber: pinnedAct.page_number ?? undefined,
                sourceFile: pinnedAct.source_file || undefined,
              });
            }
          }
        }

        if (kind === "chunk") {
          streamingBoardNarrationRef.current = null;
          const alreadyStreamed = Boolean(extra.already_streamed);
          if (stepperModeRef.current === "lesson") {
            if (!alreadyStreamed) {
              for (const act of rawBoardActions || []) {
                stepperRef.current.enqueueBoardAction(act);
              }
              if (content) {
                stepperRef.current.enqueueProseDelta(content);
              }
            }
            if (rawSim) {
              setSimulation(rawSim);
              stepperRef.current.enqueueBoardAction({
                op: "pin_simulation",
                id: `sim_card_${rawSim.simulation_id}`,
                simulation_id: rawSim.simulation_id,
                title: rawSim.title,
                narration: rawSim.description || "",
                simulation: rawSim,
                preset_params: rawSim.teacher_preset || null,
                source_kind: "ai",
              });
            }
          } else {
            if (rawBoardState) {
              syncBoardState(rawBoardState);
            } else if (rawBoardActions?.length) {
              syncBoardState(
                applyBoardActionsClient(
                  boardStateRef.current,
                  rawBoardActions,
                  activeContextRef.current.section || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1")
                )
              );
            } else if (rawActions?.length) {
              foldVisualActionsOntoBoard(rawActions);
            }
            if (rawSim) {
              setSimulation(rawSim);
              foldSimulationOntoBoard(rawSim);
            }

            const snap = captureSnapshot(boardStateRef.current, activeOmniTabRef.current);
            if (alreadyStreamed) {
              setMessages((prev) => {
                const revIdx = [...prev]
                  .reverse()
                  .findIndex(
                    (m) => m.metadata?.is_streaming && (!agentName || m.metadata?.agent_name === agentName)
                  );
                if (revIdx !== -1) {
                  const targetIdx = prev.length - 1 - revIdx;
                  const updated = [...prev];
                  const target = updated[targetIdx];
                  updated[targetIdx] = {
                    ...target,
                    content: content || target.content,
                    metadata: {
                      ...target.metadata,
                      is_streaming: false,
                      visual_actions: rawActions?.length ? rawActions : target.metadata?.visual_actions,
                      board_actions: rawBoardActions?.length ? rawBoardActions : target.metadata?.board_actions,
                      board_snapshot: snap,
                    },
                  };
                  return updated;
                }
                if (!content) return prev;
                return [
                  ...prev,
                  {
                    id: `lesson_${Date.now()}_${Math.random().toString(36).substring(2, 6)}`,
                    role: "tutor",
                    content,
                    timestamp: new Date().toLocaleTimeString(),
                    mode: "LEARNING",
                    metadata: {
                      agent_name: agentName,
                      visual_actions: rawActions?.length ? rawActions : undefined,
                      board_actions: rawBoardActions?.length ? rawBoardActions : undefined,
                      board_snapshot: snap,
                    },
                  },
                ];
              });
            } else if (content) {
              setMessages((prev) => [
                ...prev,
                {
                  id: `lesson_${Date.now()}_${Math.random().toString(36).substring(2, 6)}`,
                  role: "tutor",
                  content,
                  timestamp: new Date().toLocaleTimeString(),
                  mode: "LEARNING",
                  metadata: {
                    agent_name: agentName,
                    section_scope: activeContextRef.current.section,
                    frame_tier: "section",
                    visual_actions: rawActions?.length ? rawActions : undefined,
                    board_actions: rawBoardActions?.length ? rawBoardActions : undefined,
                    board_snapshot: snap,
                  },
                },
              ]);
            }
          }
        }

        if (kind === "visual_action") {
          const visList = rawAct ? [rawAct] : rawActions || [];
          if (visList.length > 0 && !rawBoardState) {
            foldVisualActionsOntoBoard(visList);
            syncOmniTab("scratchpad");
          }
          if (rawSim) {
            setSimulation(rawSim);
            foldSimulationOntoBoard(rawSim);
          }
        }

        if (kind === "socratic_checkpoint") {
          lessonStreamNetworkActiveRef.current = false;
          streamingBoardNarrationRef.current = null;
          setStreamStatusText("");
          const rawSession = (extra.session || {}) as Partial<ActiveLessonSession>;
          const wasLessonStepper = stepperModeRef.current === "lesson";
          const applyCheckpointState = () => {
            if (rawSession.board_state && rawSession.status === "INTERRUPTED") {
              syncBoardState(rawSession.board_state);
            }
            setMessages((prev) =>
              prev.map((m) =>
                m.metadata?.is_streaming
                  ? { ...m, metadata: { ...m.metadata, is_streaming: false } }
                  : m
              )
            );
            setActiveSession({
              session_id: rawSession.session_id,
              file: rawSession.file || activeContextRef.current.file,
              section: rawSession.section || activeContextRef.current.section,
              status: rawSession.status || "WAITING_SOCRATIC",
              current_step_idx: rawSession.current_step_idx || 1,
              total_steps: rawSession.total_steps || 2,
              paused_agent: rawSession.paused_agent,
              next_agent: rawSession.next_agent,
              paused_concept: rawSession.paused_concept,
              pending_question: content || rawSession.pending_question || "",
              target_figure_id: rawSession.target_figure_id,
              target_hotspot_label: rawSession.target_hotspot_label,
              target_box: rawSession.target_box,
              board_state: rawSession.board_state,
              pending_blank: rawSession.pending_blank,
              call_stack: rawSession.call_stack,
              active_frame: rawSession.active_frame,
            });
            setSelectedSocraticBox(null);
            syncOmniTab("scratchpad");
            if (rawSession.pending_blank) {
              setAutoStageCue("board");
              if (rawSession.pending_blank?.id) {
                setActiveBoardItemId(rawSession.pending_blank.id);
              }
            } else if (rawSession.target_figure_id) {
              setAutoStageCue("split");
            } else if (content || rawSession.pending_question) {
              setAutoStageCue("dialogue");
            }
            setIsLessonStreaming(false);
            setIsThinking(false);
            if (activeContextRef.current.file) {
              void refreshDocumentWorkspace(activeContextRef.current.file);
            }
          };
          if (rawSession.status === "INTERRUPTED") {
            if (wasLessonStepper) stepperRef.current.showAllNow();
            applyCheckpointState();
          } else if (wasLessonStepper) {
            deferredSettlementRef.current = applyCheckpointState;
            stepperRef.current.markStreamComplete({
              hasPendingCheckpoint: !rawSession.pending_blank,
            });
          } else {
            if (rawSession.board_state) syncBoardState(rawSession.board_state);
            applyCheckpointState();
          }
        }

        if (kind === "final") {
          lessonStreamNetworkActiveRef.current = false;
          streamingBoardNarrationRef.current = null;
          setStreamStatusText("");
          const wasLessonStepper = stepperModeRef.current === "lesson";
          const finalizeLessonState = () => {
            if (rawBoardState && !wasLessonStepper) {
              syncBoardState(rawBoardState);
            }
            setActiveSession(null);
            setSelectedSocraticBox(null);
            setIsLessonStreaming(false);
            setIsThinking(false);
            const snap = captureSnapshot(boardStateRef.current, activeOmniTabRef.current);
            const summaryCard = extra.summary_card as LessonSummaryCardData | undefined;
            if (summaryCard?.sub_id && activeContextRef.current.file) {
              const subKey = `${activeContextRef.current.file}::${summaryCard.section || activeContextRef.current.section}::${summaryCard.sub_id}`;
              setCompletedSubKeys((prev) => (prev.includes(subKey) ? prev : [...prev, subKey]));
            }
            setMessages((prev) => [
              ...prev.map((m) =>
                m.metadata?.is_streaming
                  ? { ...m, metadata: { ...m.metadata, is_streaming: false } }
                  : m
              ),
              {
                id: `summary_${Date.now()}`,
                role: "tutor",
                content:
                  langRef.current === "en"
                    ? "🎉 Interactive lesson completed!"
                    : "🎉 Đã hoàn thành bài giảng tương tác!",
                timestamp: new Date().toLocaleTimeString(),
                mode: "LEARNING",
                metadata: {
                  agent_name: "professor",
                  is_summary_card: true,
                  summary_card: summaryCard,
                  full_notes: content,
                  board_snapshot: snap,
                  section_scope: summaryCard?.section || activeContextRef.current.section,
                  frame_tier: "section",
                },
              },
            ]);
            if (activeContextRef.current.file) {
              void refreshDocumentWorkspace(activeContextRef.current.file);
            }
          };
          if (wasLessonStepper) {
            deferredSettlementRef.current = finalizeLessonState;
            stepperRef.current.markStreamComplete();
          } else {
            finalizeLessonState();
          }
        }

        if (kind === "error") {
          lessonStreamNetworkActiveRef.current = false;
          deferredSettlementRef.current = null;
          stepperModeRef.current = null;
          setStreamStatusText("");
          setMessages((prev) => [
            ...prev.map((m) =>
              m.metadata?.is_streaming
                ? { ...m, metadata: { ...m.metadata, is_streaming: false } }
                : m
            ),
            ...(content
              ? [
                  {
                    id: `lesson_err_${Date.now()}`,
                    role: "tutor" as const,
                    content: `⚠️ ${content}`,
                    timestamp: new Date().toLocaleTimeString(),
                    mode: "LEARNING" as const,
                  },
                ]
              : []),
          ]);
          setIsLessonStreaming(false);
          setIsThinking(false);
          if (activeContextRef.current.file) {
            void refreshDocumentWorkspace(activeContextRef.current.file);
          }
        }
      } else if (msg.type === "ERROR") {
        setMessages((prev) => [
          ...prev.map((m) =>
            m.metadata?.is_streaming
              ? { ...m, metadata: { ...m.metadata, is_streaming: false } }
              : m
          ),
          {
            id: `err_${Date.now()}`,
            role: "tutor",
            content: `⚠️ ${
              msg.payload?.error ||
              (langRef.current === "en"
                ? "An error occurred while processing the request."
                : "Đã xảy ra lỗi khi xử lý yêu cầu.")
            }`,
            timestamp: new Date().toLocaleTimeString(),
          },
        ]);
        setIsLessonStreaming(false);
        setIsThinking(false);
      }
    });

    return () => {
      unsubscribeImplicitObs();
      unsubscribeUIActions();
      unsubscribe();
      ws.disconnect();
    };
  }, [
    sessionId,
    refreshDocumentWorkspace,
    refreshSectionsAndGraphSilent,
    captureStage2SeqSnapshot,
    handleMergeCourseStage2State,
    updateCoursesState,
    captureSnapshot,
    syncBoardState,
    syncOmniTab,
    foldVisualActionsOntoBoard,
    foldSimulationOntoBoard,
    speakBoardText,
  ]);

  // Context-aware Idle Telemetry (12s Cold-Start Proactive Gate + >=90s Sleep-Time Compute trigger)
  useEffect(() => {
    let lastActivity = Date.now();
    let idleTimer12: ReturnType<typeof setTimeout> | null = null;
    let idleTimer90: ReturnType<typeof setTimeout> | null = null;
    const scheduleColdStart = () => {
      if (idleTimer12) clearTimeout(idleTimer12);
      idleTimer12 = setTimeout(() => {
        // Reconsider-Before-Execute: never interrupt active streaming, typing, or drawing
        if (!ambientCopilotRef.current || isChatComposingRef.current || lessonStreamNetworkActiveRef.current) {
          return;
        }
        const { cpm, delta60s } = computeDraftVelocityCpm();
        if (cpm > 15) return;
        const now = Date.now();
        manualTabSwitchTsRef.current = manualTabSwitchTsRef.current.filter((t) => now - t <= 60_000);
        const inCourse = Boolean(selectedCourseIdRef.current || activeContextRef.current.file);
        wsClientRef.current?.sendIdlePing(12, {
          user_id: activeUserRef.current,
          course_id: selectedCourseIdRef.current,
          target_file: activeContextRef.current.file,
          target_section: activeContextRef.current.section,
          language: langRef.current,
          reason: inCourse ? "course_cold_start" : "lobby_cold_start",
          interaction_count: interactionCountInScopeRef.current,
          draft_velocity_cpm: cpm,
          draft_delta_60s: delta60s,
          tab_switches_60s: manualTabSwitchTsRef.current.length,
          is_chat_composing: isChatComposingRef.current,
          course_view_mode: courseViewModeRef.current,
        });
      }, 12_000);
    };

    const resetIdle = () => {
      const now = Date.now();
      if (now - lastActivity < 500) return;
      lastActivity = now;
      scheduleColdStart();
      if (idleTimer90) clearTimeout(idleTimer90);
      idleTimer90 = setTimeout(() => {
        wsClientRef.current?.sendIdlePing(90, {
          user_id: activeUserRef.current,
          course_id: selectedCourseIdRef.current,
          target_file: activeContextRef.current.file,
          target_section: activeContextRef.current.section,
          language: langRef.current,
        });
      }, 90_000);
    };

    window.addEventListener("keydown", resetIdle);
    window.addEventListener("click", resetIdle);
    scheduleColdStart();

    return () => {
      if (idleTimer12) clearTimeout(idleTimer12);
      if (idleTimer90) clearTimeout(idleTimer90);
      window.removeEventListener("keydown", resetIdle);
      window.removeEventListener("click", resetIdle);
    };
  }, [selectedCourseId, computeDraftVelocityCpm]);

  const handleSendMessage = async (
    query: string,
    mode: "AUTO_QA" | "GLOBAL_QA" | "LOCAL_QA" | "LEARNING" = "AUTO_QA",
    opts?: { annotatedImageB64?: string; figureId?: string; focusedElementId?: string }
  ) => {
    interactionCountInScopeRef.current += 1;
    setPrerequisiteCheck(null);
    const uid = activeUserRef.current;
    const activeCid = selectedCourseIdRef.current;
    const isGlobalHubView = !activeCid && !selectedDocument;
    const isCourseTrunkView = isGlobalHubView || courseViewMode === "course";

    // On Mạch chính (Course Trunk) inside a course, if the learner asks to study / continue / reopen a section,
    // jump straight into that Section Pop instead of lecturing raw on Mạch chính!
    if (!isGlobalHubView && isCourseTrunkView && (mode === "LEARNING" || hasOpenPopStudyIntentClient(query))) {
      const lowQ = query.trim().toLowerCase();
      const matchedSec = sectionsRef.current.find((s) => {
        const cleanTitle = s.section.toLowerCase();
        const withoutNum = cleanTitle.replace(/^\d+[.)\s-]+/, "").trim();
        return (
          lowQ.includes(cleanTitle) ||
          (withoutNum.length >= 4 && lowQ.includes(withoutNum))
        );
      })?.section;
      const parkedList = documentDetails?.parked_sessions || [];
      const targetPopSec =
        matchedSec || parkedList[0]?.section || selectedSection || sectionsRef.current[0]?.section || "";
      if (targetPopSec) {
        const hasParked = parkedList.some((p) => p.section === targetPopSec);
        handleSelectSection(targetPopSec);
        if (!hasParked) {
          setTimeout(() => {
            handleStreamLesson(undefined, "auto", targetPopSec);
          }, 0);
        } else {
          setActiveFeedback(
            langRef.current === "en"
              ? `Reopened active Pop: "${targetPopSec}"`
              : `Đã mở lại Pop đang học: "${targetPopSec}"`
          );
          setTimeout(() => setActiveFeedback(null), 3000);
        }
        return;
      }
    }

    let resolvedFocusedId = isCourseTrunkView ? undefined : opts?.focusedElementId;
    if (
      !isCourseTrunkView &&
      !resolvedFocusedId &&
      !hasExerciseNewIntentClient(query) &&
      query.trim().length <= 160
    ) {
      const sheets = boardStateRef.current.sheets || [];
      const curSheet =
        sheets.find((s) => s.sheet_id === boardStateRef.current.active_sheet_id) || sheets[0];
      const unsolvedBlank = [...(curSheet?.items || [])]
        .reverse()
        .find((it) => it.op === "fill_blank" && !it.filled_correct);
      if (unsolvedBlank?.id) {
        resolvedFocusedId = unsolvedBlank.id;
      }
    }

    const targetSecForQa = isCourseTrunkView ? "" : selectedSection;
    const targetFileForQa = isGlobalHubView ? "" : selectedDocument;
    const effectiveMode =
      isCourseTrunkView && mode === "AUTO_QA" && !isGlobalHubView ? "GLOBAL_QA" : mode;
    const streamTier: "global" | "course" | "section" = isGlobalHubView
      ? "global"
      : targetSecForQa
        ? "section"
        : "course";

    deferredSettlementRef.current = null;
    const playheadCommit: PlayheadCommitPayload | undefined =
      !isCourseTrunkView && effectiveMode !== "LEARNING"
        ? stepper.commitPlayheadForBargeIn(
            Boolean(activeSession && activeSession.active_frame?.frame_type !== "side")
          )
        : undefined;

    setMessages((prev) => {
      activeChatStreamTargetRef.current = { section: targetSecForQa, tier: streamTier };
      return capUiMessages([
        ...prev,
        buildClientUserMessage(query, effectiveMode, targetSecForQa, streamTier),
      ]);
    });
    setIsThinking(true);
    setStreamStatusText("");

    if (wsClientRef.current?.isConnected && effectiveMode !== "LEARNING") {
      if (streamTier === "section") {
        stepperModeRef.current = "chat";
        setAutoStageCue("dialogue");
        stepper.startTurn(
          boardStateRef.current,
          targetSecForQa || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1")
        );
      } else {
        stepperModeRef.current = null;
      }
      wsClientRef.current.sendChatStream({
        query,
        user_id: uid,
        mode: effectiveMode,
        target_file: targetFileForQa,
        target_section: targetSecForQa,
        course_id: activeCid,
        annotated_image_b64: opts?.annotatedImageB64,
        figure_id: opts?.figureId,
        widget_state:
          !isCourseTrunkView && Object.keys(latestWidgetState).length
            ? latestWidgetState
            : undefined,
        board_context: isCourseTrunkView
          ? undefined
          : (boardStateRef.current as unknown as Record<string, unknown>),
        focused_element_id: resolvedFocusedId,
        language: langRef.current,
        playhead_commit: playheadCommit,
        workspace_telemetry: workspaceTelemetry.getTelemetrySnapshot(),
      });
      return;
    }

    try {
      const res = await sendChatMessage({
        query,
        user_id: uid,
        mode: effectiveMode,
        target_file: targetFileForQa,
        target_section: targetSecForQa,
        course_id: activeCid,
        annotated_image_b64: opts?.annotatedImageB64,
        figure_id: opts?.figureId,
        widget_state:
          !isCourseTrunkView && Object.keys(latestWidgetState).length
            ? latestWidgetState
            : undefined,
        board_context: isCourseTrunkView
          ? undefined
          : (boardStateRef.current as unknown as Record<string, unknown>),
        focused_element_id: resolvedFocusedId,
        language: langRef.current,
        playhead_commit: playheadCommit,
        workspace_telemetry: workspaceTelemetry.getTelemetrySnapshot(),
      });

      if (res.metadata?.session && typeof res.metadata.session === "object") {
        setActiveSession(res.metadata.session as ActiveLessonSession);
      }
      if (res.metadata?.board_state && typeof res.metadata.board_state === "object") {
        syncBoardState(res.metadata.board_state as BoardStateData);
        syncOmniTab("scratchpad");
      } else if (res.metadata?.board_actions?.length) {
        const nextBoard = applyBoardActionsClient(
          boardStateRef.current,
          res.metadata.board_actions,
          selectedSection || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1")
        );
        syncBoardState(nextBoard);
        syncOmniTab("scratchpad");
      } else if (res.metadata?.visual_actions?.length) {
        foldVisualActionsOntoBoard(res.metadata.visual_actions);
        syncOmniTab("scratchpad");
      }
      if (Array.isArray(res.metadata?.ui_actions) && res.metadata.ui_actions.length > 0) {
        for (const ua of res.metadata.ui_actions) {
          void uiActionBusRef.current?.dispatchLocalAction(ua);
        }
      }

      const snap = captureSnapshot(
        boardStateRef.current,
        activeOmniTabRef.current
      );
      const isPopDigest = res.metadata?.stack_event === "popped";
      const navTarget =
        res.metadata?.navigate_to && typeof res.metadata.navigate_to === "object"
          ? (res.metadata.navigate_to as CourseNavigateTarget)
          : undefined;
      setMessages((prev) =>
        capUiMessages([
          ...prev,
          {
            id: `asst_${Date.now()}`,
            role: "tutor",
            content: res.content,
            timestamp: new Date().toLocaleTimeString(),
            metadata: {
              ...(res.metadata as Record<string, unknown>),
              frame_tier:
                (res.metadata as Record<string, unknown>)?.frame_tier === "global" ||
                (res.metadata as Record<string, unknown>)?.frame_tier === "course" ||
                (res.metadata as Record<string, unknown>)?.frame_tier === "section"
                  ? ((res.metadata as Record<string, unknown>).frame_tier as "global" | "course" | "section")
                  : streamTier,
              is_return_digest: isPopDigest || undefined,
              return_digest: isPopDigest ? String(res.metadata?.return_digest || res.content) : undefined,
              board_snapshot: snap,
            },
          },
        ])
      );

      if (res.metadata?.verified_concepts?.length && (selectedDocument || activeCid)) {
        void refreshDocumentWorkspace(selectedDocument);
      }
      if (navTarget?.course_id) {
        setTimeout(() => {
          void handleSelectCourseRef.current(navTarget.course_id, navTarget.doc_id);
        }, 220);
      }
    } catch (err: unknown) {
      const errMsg =
        err instanceof Error
          ? err.message
          : langRef.current === "en"
            ? "Could not connect to Backend API."
            : "Không thể kết nối Backend API.";
      setMessages((prev) => [
        ...prev,
        {
          id: `err_${Date.now()}`,
          role: "tutor",
          content:
            langRef.current === "en"
              ? `⚠️ Could not connect to Tutor Backend: ${errMsg}`
              : `⚠️ Không thể kết nối Gia sư Backend: ${errMsg}`,
          timestamp: new Date().toLocaleTimeString(),
        },
      ]);
    } finally {
      setIsThinking(false);
    }
  };

  const buildSubsectionStepData = (
    secName: string,
    subIdx: number,
    preserveBoard: boolean,
    baseStep?: CurriculumStepItem
  ): { stepData: Record<string, unknown>; startPage?: number; subTitle?: string } => {
    const secDetail = sectionsRef.current.find((s) => s.section === secName);
    const subs = secDetail?.subsections || [];
    const sub = subs[subIdx];
    if (!sub) {
      return {
        stepData: baseStep ? { ...baseStep } : { step_title: secName },
        startPage: secDetail?.start_page ?? undefined,
      };
    }
    const relayStep: Record<string, unknown> = {
      ...(baseStep || {}),
      step_title: `${secName} — ${sub.title}`,
      content_focus: sub.markdown || sub.raw_text || baseStep?.content_focus || "",
      required_agents:
        baseStep?.required_agents ||
        secDetail?.curriculum_steps?.[0]?.required_agents ||
        ["concept", "formula", "example"],
      subsection_focus: {
        sub_id: sub.sub_id,
        title: sub.title,
        markdown: sub.markdown || sub.raw_text || "",
        start_page: sub.start_page,
        end_page: sub.end_page,
        stage_idx: subIdx,
        total_stages: subs.length,
        next_sub_title: subs[subIdx + 1]?.title || "",
      },
    };
    if (preserveBoard && boardStateRef.current.sheets.length > 0) {
      relayStep.initial_board_state = structuredClone(boardStateRef.current);
    }
    return {
      stepData: relayStep,
      startPage: sub.start_page,
      subTitle: sub.title,
    };
  };

  const handleStreamLesson = (
    stepData?: CurriculumStepItem | Record<string, unknown>,
    prerequisiteMode: "auto" | "skip" | "bridge" = "auto",
    targetSecOverride?: string
  ) => {
    const targetSec = targetSecOverride || selectedSection;
    if (!selectedDocument || !targetSec) return;
    interactionCountInScopeRef.current += 1;
    setCourseViewMode("section");
    if (targetSec !== selectedSection) {
      setSelectedSection(targetSec);
      activeContextRef.current = { file: selectedDocument, section: targetSec };
    }

    const secDetail = sectionsRef.current.find((s) => s.section === targetSec);
    const hasSubFocus = Boolean(
      stepData && typeof stepData === "object" && "subsection_focus" in stepData
    );
    let finalStepData: Record<string, unknown>;
    let teacherPage = secDetail?.start_page ?? undefined;
    let promptLabel = targetSec;

    if (depthMode !== "express" && !hasSubFocus && (secDetail?.subsections?.length || 0) >= 2) {
      const built = buildSubsectionStepData(
        targetSec,
        activeSubsectionIdx,
        false,
        stepData as CurriculumStepItem | undefined
      );
      finalStepData = { ...built.stepData, depth_mode: depthMode };
      teacherPage = built.startPage ?? teacherPage;
      if (built.subTitle) promptLabel = `${targetSec} › ${built.subTitle}`;
    } else {
      finalStepData = { ...(stepData ? { ...stepData } : { step_title: targetSec }), depth_mode: depthMode };
    }

    const preserveBoard = Boolean(finalStepData.initial_board_state);
    pendingStepRef.current = finalStepData as CurriculumStepItem;
    setIsThinking(true);
    setIsLessonStreaming(true);
    setTimeTravelSnapshot(null);
    setSimulation(null);
    setSelectedSocraticBox(null);
    setLatestTeacherLoc({
      section: targetSec,
      pageNumber: teacherPage,
      sourceFile: secDetail?.primary_doc_id || secDetail?.page_images?.[0]?.source_file,
    });
    setActiveBoardItemId("");
    streamingBoardNarrationRef.current = null;
    deferredSettlementRef.current = null;
    lessonStreamNetworkActiveRef.current = true;
    stepperModeRef.current = "lesson";
    setAutoStageCue(null);
    const startingBoard = preserveBoard
      ? boardStateRef.current
      : createInitialBoardState(targetSec || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1"));
    if (!preserveBoard) {
      syncBoardState(startingBoard);
    }
    stepper.startTurn(startingBoard, targetSec || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1"));
    syncOmniTab("scratchpad");

    if (prerequisiteMode === "auto") {
      setMessages((prev) => [
        ...prev,
        {
          id: `usr_${Date.now()}`,
          role: "user",
          content: preserveBoard
            ? langRef.current === "en"
              ? `Please continue lecturing the next subsection: "${promptLabel}" (new sheet)`
              : `Thầy giảng nối tiếp sang phần: "${promptLabel}" (mở Tờ nháp mới)`
            : depthMode === "express"
              ? langRef.current === "en"
                ? `Please give me an express overview of: "${promptLabel}"`
                : `Thầy giảng cấp tốc mục: "${promptLabel}"`
              : langRef.current === "en"
                ? `Please teach me a deep-dive interactive lesson on: "${promptLabel}"`
                : `Thầy hãy bắt đầu giảng chuyên sâu cho em phần: "${promptLabel}"`,
          timestamp: new Date().toLocaleTimeString(),
          mode: "LEARNING",
          metadata: {
            section_scope: targetSec,
            frame_tier: "section",
          },
        },
      ]);
    }

    wsClientRef.current?.sendStreamLesson(selectedDocument, targetSec, {
      userId: activeUserRef.current,
      stepData: finalStepData,
      prerequisiteMode,
      depthMode,
      interactive: true,
      language: langRef.current,
      workspace_telemetry: workspaceTelemetry.getTelemetrySnapshot(),
    });
  };

  const handleStartSubsectionLesson = (
    subIdx: number,
    preserveBoard: boolean,
    targetSecOverride?: string
  ) => {
    const targetSec = targetSecOverride || selectedSection;
    if (!selectedDocument || !targetSec) return;
    setActiveSubsectionIdx(subIdx);
    const built = buildSubsectionStepData(targetSec, subIdx, preserveBoard);
    handleStreamLesson(
      built.stepData,
      preserveBoard ? "skip" : "auto",
      targetSec
    );
  };

  const handleInterruptLesson = () => {
    stepper.freeze("manual");
    if (lessonStreamNetworkActiveRef.current) {
      wsClientRef.current?.sendInterruptLesson(activeUserRef.current);
    }
  };

  const handlePopStackFrame = () => {
    if (!selectedDocument || !selectedSection) return;
    wsClientRef.current?.sendPopStackFrame(selectedDocument, selectedSection, {
      userId: activeUserRef.current,
      resumeLesson: activeSession?.status === "INTERRUPTED",
      language: langRef.current,
    });
  };

  const handleResumeLesson = (
    action: "answer" | "continue",
    studentReply: string = "",
    boardAnswer: string = ""
  ) => {
    if (!selectedDocument || !selectedSection) return;
    const playheadCommit = stepper.commitPlayheadForBargeIn(true);
    deferredSettlementRef.current = null;
    lessonStreamNetworkActiveRef.current = true;
    stepperModeRef.current = "lesson";
    setAutoStageCue("dialogue");
    stepper.startTurn(
      boardStateRef.current,
      selectedSection || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1")
    );
    setIsThinking(true);
    setIsLessonStreaming(true);
    setTimeTravelSnapshot(null);
    setActiveSession(null);
    if (action === "answer" && (studentReply.trim() || selectedSocraticBox || boardAnswer.trim())) {
      setMessages((prev) => [
        ...prev,
        {
          id: `usr_${Date.now()}`,
          role: "user",
          content: boardAnswer.trim()
            ? `${langRef.current === "en" ? "✍️ [Board answer]:" : "✍️ [Điền lên bảng nháp]:"} ${formatMathEcho(boardAnswer)}`
            : studentReply.trim() ||
              (langRef.current === "en"
                ? "📍 [Selected a region on the figure]"
                : "📍 [Đã chọn vùng trên hình để trả lời]"),
          timestamp: new Date().toLocaleTimeString(),
          mode: "LEARNING",
          metadata: {
            section_scope: selectedSection,
            frame_tier: "section",
          },
        },
      ]);
    }
    wsClientRef.current?.sendResumeLesson(selectedDocument, selectedSection, {
      userId: activeUserRef.current,
      studentReply: studentReply.trim(),
      action,
      selectedBox: selectedSocraticBox,
      boardAnswer: boardAnswer.trim(),
      language: langRef.current,
      playhead_commit: playheadCommit,
      workspace_telemetry: workspaceTelemetry.getTelemetrySnapshot(),
    });
    setSelectedSocraticBox(null);
  };

  const handleFocusBoardItem = useCallback(
    (itemId: string, sheetId?: string) => {
      if (!itemId) return;
      const itemExists = (boardStateRef.current.sheets || []).some((sh) =>
        sh.items.some((it) => it.id === itemId)
      );
      if (!itemExists && stepperRef.current.stepperState.hasUnrevealedSteps) {
        stepperRef.current.showAllNow();
      }
      setTimeTravelSnapshot(null);
      syncOmniTab("scratchpad");
      setStageLock((prev) => (prev === "dialogue" ? "auto" : prev));
      setAutoStageCue("board");
      if (sheetId) {
        const cur = boardStateRef.current;
        if (cur.sheets.some((s) => s.sheet_id === sheetId) && cur.active_sheet_id !== sheetId) {
          syncBoardState({ ...cur, active_sheet_id: sheetId });
          setBoardSyncSeq((n) => n + 1);
        }
      }
      setActiveBoardItemId(itemId);
    },
    [syncBoardState, syncOmniTab]
  );

  const handleSubmitBoardBlank = (answer: string, item?: BoardActionItem) => {
    const cleanAns = answer.trim();
    if (!cleanAns) return;
    const isFrame0CheckpointBlank = Boolean(
      activeSession &&
        activeSession.status === "WAITING_SOCRATIC" &&
        activeSession.active_frame?.frame_type !== "side" &&
        (!item?.id || !activeSession.pending_blank?.id || item.id === activeSession.pending_blank.id)
    );
    if (isFrame0CheckpointBlank) {
      handleResumeLesson("answer", "", cleanAns);
      return;
    }

    const nextBoard = structuredClone(boardStateRef.current);
    const activeSheet =
      nextBoard.sheets.find((s) => s.sheet_id === nextBoard.active_sheet_id) || nextBoard.sheets[0];
    let targetItem =
      (item?.id ? activeSheet?.items.find((it) => it.id === item.id) : undefined) ||
      [...(activeSheet?.items || [])]
        .reverse()
        .find((it) => it.op === "fill_blank" && !it.filled_correct);

    if (!targetItem && item?.id) {
      for (const s of nextBoard.sheets) {
        targetItem = s.items.find((it) => it.id === item.id);
        if (targetItem) break;
      }
    }

    if (targetItem) {
      const norm = (val: string) => val.replace(/\$/g, "").replace(/\s+/g, "").toLowerCase();
      targetItem.filled_value = cleanAns;
      targetItem.struck_out = false;
      targetItem.strike_reason = undefined;
      if (targetItem.expected && norm(cleanAns) === norm(targetItem.expected)) {
        targetItem.filled_correct = true;
      }
      syncBoardState(nextBoard);
      setActiveBoardItemId(targetItem.id);
    }

    const refId = targetItem?.id || item?.id || "blank";
    void handleSendMessage(
      `${langRef.current === "en" ? `✍️ [Board work #${refId}]:` : `✍️ [Bài làm trên bảng #${refId}]:`} ${formatMathEcho(cleanAns)}`,
      "LOCAL_QA",
      {
        focusedElementId: targetItem?.id || item?.id,
      }
    );
  };

  const handleAskBoardElement = (item: BoardActionItem, customQuestion?: string) => {
    const labelPreview = item.latex || item.label || item.text || item.op;
    const defaultPrompt =
      langRef.current === "en"
        ? `Please unfold the intermediate step right after item #${item.id} (${labelPreview}) on the chalkboard.`
        : `Thầy bung chi tiết bước trung gian ngay sau phần tử #${item.id} (${labelPreview}) trên bảng nháp giúp em nhé?`;
    void handleSendMessage(customQuestion || defaultPrompt, "LOCAL_QA", {
      focusedElementId: item.id,
    });
  };

  const handleAskScratchpadInk = (annotatedImageB64: string) => {
    void handleSendMessage(
      langRef.current === "en"
        ? "Could you explain the region I just circled on the chalkboard?"
        : "Thầy giải thích giúp em phần em vừa khoanh phấn trên bảng nháp nhé?",
      "LOCAL_QA",
      { annotatedImageB64 }
    );
  };

  const handleCreateStudentSheet = useCallback((titleOverride?: string): string => {
    setTimeTravelSnapshot(null);
    const cur = boardStateRef.current;
    const studentCount = (cur.sheets || []).filter(
      (s) => s.sheet_kind === "student" || s.sheet_id.startsWith("stu_sheet_")
    ).length;
    const newId = `stu_sheet_${Date.now().toString(36)}`;
    const nextBoard = applyBoardActionsClient(
      cur,
      [
        {
          op: "new_sheet",
          id: newId,
          sheet_id: newId,
          sheet_kind: "student",
          source_kind: "student",
          title:
            (titleOverride && titleOverride.trim()) ||
            (langRef.current === "en"
              ? `My Scratchpad ${studentCount + 1}`
              : `Nháp của em ${studentCount + 1}`),
        },
      ],
      selectedSection || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1")
    );
    syncBoardState(nextBoard);
    setBoardSyncSeq((n) => n + 1);
    syncOmniTab("scratchpad");
    setActiveBoardItemId("");
    return newId;
  }, [selectedSection, syncBoardState, syncOmniTab]);

  const handleDeleteStudentSheet = useCallback(
    (sheetId: string) => {
      syncBoardState(removeBoardSheetClient(boardStateRef.current, sheetId));
      setBoardSyncSeq((n) => n + 1);
      inkSeqRef.current += 1;
      const seq = inkSeqRef.current;
      inkClearedBySheetRef.current = {
        ...inkClearedBySheetRef.current,
        [sheetId]: seq,
      };
      setInkCommand({
        seq,
        op: "clear",
        sheetId,
        clearedBySheet: inkClearedBySheetRef.current,
      });
    },
    [syncBoardState]
  );

  const handleAddStudentScratchItem = useCallback(
    (rawInput: string, targetSheetId?: string): string => {
      const text = rawInput.trim();
      if (!text) return "";
      pinSeqRef.current += 1;
      const itemId = `stu_step_${pinSeqRef.current}`;
      const withoutCmds = text
        .replace(/\\[a-zA-Z]+/g, " ")
        .replace(/\b(?:det|dim|rank|ker|tr|trace|diag|sin|cos|tan|log|ln|exp|lim|max|min|sup|inf|mod|gcd)\b/gi, " ");
      const proseWords = withoutCmds.match(/[a-zA-ZÀ-ỹ]{2,}/g) || [];
      const isPureEquation =
        (text.startsWith("$") && text.endsWith("$") && !text.slice(1, -1).includes("$")) ||
        (/[=<>\\^_+\-*/]/.test(text) && !/[À-ỹ]/.test(text) && proseWords.length <= 2);

      const newAct: BoardActionItem = isPureEquation
        ? {
            op: "write_eq",
            id: itemId,
            latex: text
              .replace(/^\$+|\$+$/g, "")
              .replace(/<=>/g, " \\iff ")
              .replace(/=>/g, " \\implies ")
              .trim(),
            note: langRef.current === "en" ? "My step" : "Bước nháp của em",
            source_kind: "student",
          }
        : {
            op: "note",
            id: itemId,
            title: langRef.current === "en" ? "My scratchpad note" : "Dòng nháp của em",
            text,
            source_kind: "student",
          };

      let baseBoard = boardStateRef.current;
      if (
        targetSheetId &&
        baseBoard.sheets.some((s) => s.sheet_id === targetSheetId) &&
        baseBoard.active_sheet_id !== targetSheetId
      ) {
        baseBoard = { ...baseBoard, active_sheet_id: targetSheetId };
        setBoardSyncSeq((n) => n + 1);
      }

      const nextBoard = applyBoardActionsClient(
        baseBoard,
        [newAct],
        selectedSection || (langRef.current === "en" ? "My Scratchpad" : "Nháp của em")
      );
      syncBoardState(nextBoard);
      syncOmniTab("scratchpad");
      setActiveBoardItemId(itemId);
      return itemId;
    },
    [selectedSection, syncBoardState, syncOmniTab]
  );

  const handleDeleteStudentScratchItem = useCallback(
    (sheetId: string, itemId: string) => {
      syncBoardState(removeBoardItemClient(boardStateRef.current, sheetId, itemId));
    },
    [syncBoardState]
  );

  const handleCheckStudentSheet = (annotatedImageB64?: string) => {
    const cur = boardStateRef.current;
    const activeSheet =
      cur.sheets.find((s) => s.sheet_id === cur.active_sheet_id) || cur.sheets[0];
    const sheetTitle = activeSheet?.title || (langRef.current === "en" ? "My Scratchpad" : "Nháp của em");
    void handleSendMessage(
      langRef.current === "en"
        ? `I worked through this on "${sheetTitle}". Please check and grade each step right on my scratchpad (green check for correct lines, gentle strike-out and correction for errors).`
        : `Em vừa làm bài trên tờ "${sheetTitle}". Thầy kiểm tra và chấm phấn xanh/đỏ từng bước ngay trên tờ nháp giúp em (dòng đúng tích xanh, dòng sai gạch nhẹ kèm sửa lại bên dưới nhé)!`,
      "LOCAL_QA",
      annotatedImageB64 ? { annotatedImageB64 } : undefined
    );
  };

  const handleUnfoldStepBridge = (fromItem: BoardActionItem, toItem: BoardActionItem) => {
    const fallbackPrev = langRef.current === "en" ? "previous step" : "bước trước";
    const fallbackNext = langRef.current === "en" ? "next step" : "bước sau";
    const fromLabel = fromItem.latex || fromItem.note || fromItem.title || fallbackPrev;
    const toLabel = toItem.latex || toItem.note || toItem.title || fallbackNext;
    void handleSendMessage(
      langRef.current === "en"
        ? `Why does (${fromLabel}) imply (${toLabel})? Please insert 1–2 concise intermediate derivation steps right after this on the board.`
        : `Tại sao từ (${fromLabel}) lại suy ra được (${toLabel})? Thầy chèn 1–2 bước biến đổi trung gian ngắn gọn ngay sau phần này trên bảng giúp em nhé!`,
      "LOCAL_QA",
      { focusedElementId: fromItem.id }
    );
  };

  const handleRecordLabObservation = (
    simTitle: string,
    values: Record<string, unknown>,
    afterItemId?: string
  ) => {
    const keys = Object.keys(values).slice(0, 5);
    if (keys.length === 0) return;
    const obsAction: BoardActionItem = {
      op: "trace_step",
      id: `obs_${afterItemId || "lab"}`,
      table_id: `trace_obs_${afterItemId || "lab"}`,
      title:
        langRef.current === "en"
          ? `Recorded observation: ${simTitle}`
          : `Số liệu ghi nhận: ${simTitle}`,
      headers: keys,
      row_values: keys.map((k) => String(values[k] ?? "")),
      narration:
        langRef.current === "en"
          ? "Experiment snapshot recorded from the interactive simulation."
          : "Kết quả thử nghiệm do em vừa ghi lại từ mô phỏng tương tác.",
      insert_after: afterItemId,
      source_kind: "student",
    };
    const nextBoard = applyBoardActionsClient(
      boardStateRef.current,
      [obsAction],
      selectedSection || (langRef.current === "en" ? "Sheet 1" : "Tờ 1")
    );
    syncBoardState(nextBoard);
    syncOmniTab("scratchpad");
    setActiveBoardItemId(`trace_obs_${afterItemId || "lab"}`);
  };

  const handleSpawnBoardSimulation = async (
    focus?: string,
    insertAfterId?: string,
    isEpochCurrent?: () => boolean
  ) => {
    if (!selectedDocument || !selectedSection) return;
    setIsLoadingSimulation(true);
    try {
      const sim = await generateSectionSimulation(
        selectedDocument,
        selectedSection,
        activeUserRef.current,
        focus,
        langRef.current
      );
      if (isEpochCurrent && !isEpochCurrent()) return;
      setSimulation(sim);
      foldSimulationOntoBoard(sim, insertAfterId);
    } catch (err) {
      console.warn("Simulation generation failed:", err);
    } finally {
      setIsLoadingSimulation(false);
    }
  };

  const handleSpeakStep = (item: BoardActionItem) => {
    const spoken =
      item.narration || item.note || item.title || item.text || item.markdown || item.latex || "";
    speakBoardText(spoken, item.id, true);
  };

  const handleReaderMagicAction = (
    action: "steps" | "simulate" | "example",
    payload: {
      section: string;
      pageNumber?: number;
      markdown?: string;
      imageUrl?: string;
      cropBox?: number[];
      croppedImageB64?: string;
    }
  ) => {
    pinSeqRef.current += 1;
    const pinId = payload.cropBox ? `stu_crop_${pinSeqRef.current}` : `stu_ex_${pinSeqRef.current}`;
    const pinAct: BoardActionItem = payload.cropBox
      ? {
          op: "pin_figure",
          id: pinId,
          figure_id: pinId,
          title:
            langRef.current === "en"
              ? `Book Region · Page ${payload.pageNumber || "?"}`
              : `Vùng sách Trang ${payload.pageNumber || "?"}`,
          section_ref: payload.section,
          page_number: payload.pageNumber ?? null,
          image_url: payload.imageUrl || "",
          crop_box: payload.cropBox,
          source_kind: "student",
        }
      : {
          op: "pin_excerpt",
          id: pinId,
          title: langRef.current === "en" ? "Textbook Excerpt" : "Trích đoạn từ sách",
          markdown: payload.markdown || "",
          section_ref: payload.section,
          page_number: payload.pageNumber ?? null,
          source_kind: "student",
        };
    syncBoardState(
      applyBoardActionsClient(
        boardStateRef.current,
        [pinAct],
        selectedSection || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1")
      )
    );
    syncOmniTab("scratchpad");
    setActiveBoardItemId(pinId);

    const snippet = (
      payload.markdown ||
      `${langRef.current === "en" ? "book region Page" : "vùng sách Trang"} ${payload.pageNumber || ""}`
    ).slice(0, 280);
    if (action === "simulate") {
      void handleSpawnBoardSimulation(snippet, pinId);
      return;
    }
    const prompt =
      action === "steps"
        ? langRef.current === "en"
          ? `Please break down and write clear step-by-step derivations directly under this pinned passage (#${pinId}):\n\n"${snippet}"`
          : `Thầy tách nhỏ và viết biến đổi từng bước thật dễ hiểu ngay dưới phần em vừa chọn trong sách (#${pinId}) nhé:\n\n"${snippet}"`
        : langRef.current === "en"
          ? `Please give me a super simple numerical example (e.g., 2x2) right on the board to clarify this pinned passage (#${pinId}):\n\n"${snippet}"`
          : `Cho em 1 ví dụ số cực kỳ đơn giản (cỡ 2×2) để hiểu ngay phần em vừa chọn trong sách (#${pinId}), viết lên bảng giúp em:\n\n"${snippet}"`;
    void handleSendMessage(prompt, "LOCAL_QA", {
      focusedElementId: pinId,
      ...(payload.croppedImageB64 ? { annotatedImageB64: payload.croppedImageB64 } : {}),
    });
  };

  const handleAskVisualInk = (
    annotatedImageB64: string,
    figureId: string,
    promptText?: string
  ) => {
    void handleSendMessage(
      promptText?.trim() ||
        (langRef.current === "en"
          ? "Could you explain the region I circled on this figure?"
          : "Thầy giải thích giúp em vùng em vừa khoanh tròn trên hình này nhé?"),
      "LOCAL_QA",
      { annotatedImageB64, figureId }
    );
  };

  const handleGenerateSimulation = async (
    focusOverride?: string,
    isEpochCurrent?: () => boolean
  ) => {
    if (!selectedDocument || !selectedSection) return;
    setIsLoadingSimulation(true);
    try {
      const sim = await generateSectionSimulation(
        selectedDocument,
        selectedSection,
        activeUserRef.current,
        focusOverride,
        langRef.current
      );
      if (isEpochCurrent && !isEpochCurrent()) return;
      setSimulation(sim);
      syncOmniTab("simulation");
    } catch (err) {
      console.warn("Simulation generation failed:", err);
    } finally {
      setIsLoadingSimulation(false);
    }
  };

  useEffect(() => {
    handleSendMessageRef.current = handleSendMessage;
  });

  const handleSimulationChange = (widgetId: string, values: Record<string, unknown>) => {
    setLatestWidgetState((prev) => ({ ...prev, [widgetId]: values }));
    const activeSimId = simulationRef.current?.simulation_id || "";
    if (activeSimId === widgetId || !activeSimId) {
      workspaceTelemetry.reportSimulationTelemetry({
        active_simulation_id: activeSimId || widgetId,
        title: simulationRef.current?.title || "",
        widget_values: values,
      });
    }
    wsClientRef.current?.sendWidgetChange(widgetId, values, { language: langRef.current });
    if (simSettleTimerRef.current !== null) {
      window.clearTimeout(simSettleTimerRef.current);
      simSettleTimerRef.current = null;
    }
    if (!ambientCopilotRef.current || courseViewModeRef.current === "course") return;
    simSettleTimerRef.current = window.setTimeout(() => {
      const ctx = activeContextRef.current;
      if (!ctx.file || !ctx.section || !ambientCopilotRef.current) return;
      let matchedSim =
        simulationRef.current?.simulation_id === widgetId ? simulationRef.current : undefined;
      let simCardId = matchedSim ? `sim_card_${widgetId}` : "";
      for (const sh of boardStateRef.current.sheets || []) {
        const card = sh.items.find(
          (it) => it.op === "pin_simulation" && it.simulation?.simulation_id === widgetId
        );
        if (card) {
          matchedSim = matchedSim || card.simulation || undefined;
          simCardId = card.id;
          break;
        }
      }
      wsClientRef.current?.sendWidgetChange(widgetId, values, {
        settled: true,
        target_file: ctx.file,
        target_section: ctx.section,
        user_id: activeUserRef.current,
        sim_meta: matchedSim ? (matchedSim as unknown as Record<string, unknown>) : undefined,
        sim_card_id: simCardId,
        board_context: boardStateRef.current as unknown as Record<string, unknown>,
        language: langRef.current,
      });
    }, 2000);
  };

  const handleScratchpadIdleWatch = useCallback((sheetId: string, inkSnapshotB64?: string) => {
    const ctx = activeContextRef.current;
    if (!ctx.file || !ambientCopilotRef.current || courseViewModeRef.current === "course") return;
    const sheet = (boardStateRef.current.sheets || []).find((s) => s.sheet_id === sheetId);
    if (!sheet) return;
    if ((sheet.items || []).length === 0 && !inkSnapshotB64) return;
    setIsAmbientChecking(true);
    wsClientRef.current?.sendScratchpadWatch({
      user_id: activeUserRef.current,
      target_file: ctx.file,
      target_section: ctx.section,
      sheet_id: sheetId,
      items: sheet.items,
      annotated_image_b64: inkSnapshotB64,
      board_context: boardStateRef.current as unknown as Record<string, unknown>,
      language: langRef.current,
    });
  }, []);

  const handleCheckpointStruggle = useCallback(() => {
    const ctx = activeContextRef.current;
    if (!ctx.file || !ctx.section || !ambientCopilotRef.current) return;
    wsClientRef.current?.sendCheckpointStruggle(
      ctx.file,
      ctx.section,
      activeUserRef.current,
      langRef.current
    );
  }, []);

  const handleReplayVisualAction = (action: VisualActionPayload) => {
    setTimeTravelSnapshot(null);
    foldVisualActionsOntoBoard([action]);
    syncOmniTab("scratchpad");
  };

  const handleJumpToSource = (opts: { section?: string; pageNumber?: number; sourceFile?: string }) => {
    readerSeqRef.current += 1;
    setReaderJumpRequest({
      seq: readerSeqRef.current,
      section: opts.section || selectedSection,
      pageNumber: opts.pageNumber,
      sourceFile: opts.sourceFile,
    });
    setIsReaderOpen(true);
  };

  const handleToggleReader = () => {
    setIsReaderOpen((prev) => {
      const next = !prev;
      if (next && !readerJumpRequest) {
        readerSeqRef.current += 1;
        setReaderJumpRequest({
          seq: readerSeqRef.current,
          section: selectedSection,
        });
      }
      if (!next) {
        setIsTutorCollapsed(false);
      }
      return next;
    });
  };

  const handlePinExcerptFromReader = (payload: {
    markdown: string;
    section: string;
    pageNumber?: number;
    sourceFile?: string;
    question?: string;
  }) => {
    pinSeqRef.current += 1;
    const pinId = `stu_ex_${pinSeqRef.current}`;
    const excerptAction: BoardActionItem = {
      op: "pin_excerpt",
      id: pinId,
      title: langRef.current === "en" ? "Pinned Textbook Excerpt" : "Đoạn em ghim từ giáo trình",
      markdown: payload.markdown,
      section_ref: payload.section,
      page_number: payload.pageNumber ?? null,
      source_file: payload.sourceFile,
      source_kind: "student",
    };
    syncBoardState(
      applyBoardActionsClient(
        boardStateRef.current,
        [excerptAction],
        selectedSection || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1")
      )
    );
    syncOmniTab("scratchpad");
    const prompt =
      payload.question ||
      (langRef.current === "en"
        ? `Please explain this pinned textbook excerpt (#${pinId}) in detail and write clarifying steps right underneath:\n\n"${payload.markdown}"`
        : `Thầy giải thích kỹ đoạn em vừa ghim (#${pinId}) từ giáo trình giúp em và viết các bước làm rõ ngay bên dưới thẻ đó nhé:\n\n"${payload.markdown}"`);
    void handleSendMessage(prompt, "LOCAL_QA", { focusedElementId: pinId });
  };

  const handlePinPdfCropFromReader = (payload: {
    pageNumber: number;
    imageUrl: string;
    cropBox: number[];
    croppedImageB64?: string;
    section: string;
    sourceFile?: string;
    question?: string;
  }) => {
    pinSeqRef.current += 1;
    const pinId = `stu_crop_${pinSeqRef.current}`;
    const cropAction: BoardActionItem = {
      op: "pin_figure",
      id: pinId,
      figure_id: pinId,
      title:
        langRef.current === "en"
          ? `Cropped Region · Page ${payload.pageNumber}`
          : `Vùng cắt Trang ${payload.pageNumber}`,
      section_ref: payload.section,
      page_number: payload.pageNumber,
      source_file: payload.sourceFile,
      image_url: payload.imageUrl,
      crop_box: payload.cropBox,
      source_kind: "student",
    };
    syncBoardState(
      applyBoardActionsClient(
        boardStateRef.current,
        [cropAction],
        selectedSection || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1")
      )
    );
    syncOmniTab("scratchpad");
    const prompt =
      payload.question ||
      (langRef.current === "en"
        ? `Please explain this cropped region from Page ${payload.pageNumber} (#${pinId}) and add detailed notes right below it.`
        : `Thầy giải thích giúp em phần em vừa cắt ở Trang ${payload.pageNumber} (#${pinId}) và ghi chú/biến đổi chi tiết ngay bên dưới nhé!`);
    void handleSendMessage(prompt, "LOCAL_QA", {
      focusedElementId: pinId,
      annotatedImageB64: payload.croppedImageB64,
    });
  };

  const handlePinFigureFromReader = (
    fig: VisualFigure,
    section: string,
    question?: string
  ) => {
    pinSeqRef.current += 1;
    const pinId = `stu_fig_${pinSeqRef.current}`;
    const figAction: BoardActionItem = {
      op: "pin_figure",
      id: pinId,
      figure_id: fig.figure_id,
      title: fig.title,
      caption: fig.caption,
      image_url: fig.image_url,
      page_number: fig.page_number ?? null,
      source_file: fig.source_file,
      source_label: fig.source_label,
      section_ref: section,
      source_kind: "student",
    };
    syncBoardState(
      applyBoardActionsClient(
        boardStateRef.current,
        [figAction],
        selectedSection || (langRef.current === "en" ? "Sheet 1" : "Tờ nháp 1")
      )
    );
    syncOmniTab("scratchpad");
    const prompt =
      question ||
      (langRef.current === "en"
        ? `Please explain figure "${fig.title}" (#${pinId}) in detail right beneath it.`
        : `Thầy giảng chi tiết về hình "${fig.title}" (#${pinId}) ngay bên dưới giúp em nhé!`);
    void handleSendMessage(prompt, "LOCAL_QA", {
      focusedElementId: pinId,
      figureId: fig.figure_id,
    });
  };

  const handleExportStudySheet = (fullNotes?: string, masteredConcepts?: string[]) => {
    const md = buildStudySheetMarkdown({
      fileName: selectedDocument,
      sectionName: selectedSection,
      boardState: boardStateRef.current,
      masteredConcepts,
      fullNotes,
      language: langRef.current,
    });
    const blob = new Blob(["\uFEFF" + md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    const prefix = langRef.current === "en" ? "study_sheet" : "vo_nhap";
    link.download = `${prefix}_${(selectedSection || (langRef.current === "en" ? "lesson" : "bai_hoc")).replace(/[^a-zA-Z0-9_-]+/g, "_")}.md`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  const handleRestartLesson = async () => {
    if (!selectedDocument || !selectedSection) return;
    try {
      await clearActiveSession(selectedDocument, selectedSection, activeUserRef.current);
    } catch (err) {
      console.warn("Could not clear active session:", err);
    }
    setActiveSession(null);
    handleStreamLesson(pendingStepRef.current, "auto");
  };

  const handleMarkConceptsLearned = async (conceptIds: string[]) => {
    if (!selectedDocument || conceptIds.length === 0) return;
    try {
      await markConceptsLearned(selectedDocument, conceptIds, activeUserRef.current);
      setActiveFeedback(
        langRef.current === "en"
          ? `Recorded: ${conceptIds.join(", ")}`
          : `Đã ghi nhận: ${conceptIds.join(", ")}`
      );
      setTimeout(() => setActiveFeedback(null), 3000);
      await refreshDocumentWorkspace(selectedDocument, activeUserRef.current);
      const targetCid = selectedCourseIdRef.current;
      if (targetCid && activeCourseRef.current?.project_state?.enabled) {
        const capturedSeqs = captureStage2SeqSnapshot(targetCid);
        void fetchCourseProject(targetCid, activeUserRef.current, langRef.current)
          .then((proj) => handleMergeCourseStage2State(targetCid, undefined, proj, capturedSeqs))
          .catch(() => {});
      }
    } catch (err) {
      console.warn("Could not mark concepts learned:", err);
    }
  };

  const handleResolvePrerequisites = async (
    choice: "skip" | "probe" | "bridge",
    payload: PrerequisiteCheckPayload
  ) => {
    setPrerequisiteCheck(null);
    if (choice === "skip") {
      await handleMarkConceptsLearned(payload.unlearned_prerequisites);
      handleStreamLesson(pendingStepRef.current, "skip");
    } else if (choice === "probe") {
      await handleSendMessage(
        langRef.current === "en"
          ? `I think I already know the prerequisite concepts (${payload.unlearned_prerequisites.join(", ")}). Could you ask me 1 quick verification question before starting "${payload.target_section}"?`
          : `Em nghĩ mình đã biết các khái niệm nền (${payload.unlearned_prerequisites.join(", ")}) từ bên ngoài. Thầy hỏi em 1 câu kiểm tra ngắn trước khi vào bài "${payload.target_section}" nhé!`,
        "LOCAL_QA"
      );
    } else {
      handleStreamLesson(pendingStepRef.current, "bridge");
    }
  };

  const handleGenerateQuiz = async (
    targetSecOverride?: string,
    isEpochCurrent?: () => boolean
  ) => {
    const targetSec = targetSecOverride || selectedSection;
    if (!selectedDocument || !targetSec) return;
    if (targetSec !== selectedSection) {
      handleSelectSection(targetSec);
    }
    setIsLoadingQuiz(true);
    setGradingResult(null);
    setQuizAnswers({});
    setCurrentQuizQuestionIdx(0);
    try {
      const res = await generateQuiz(
        selectedDocument,
        targetSec,
        activeUserRef.current,
        langRef.current
      );
      if (isEpochCurrent && !isEpochCurrent()) return;
      setQuizQuestions(res.questions || []);
    } catch (err) {
      console.warn("Quiz generation failed:", err);
    } finally {
      setIsLoadingQuiz(false);
    }
  };

  const handleSubmitQuiz = async (answers: Record<string, number>) => {
    if (quizQuestions.length === 0) return;
    const uid = activeUserRef.current;
    try {
      const result = await gradeQuiz(quizQuestions, answers, uid, langRef.current);
      setGradingResult(result);
      void loadDueFsrs(uid, selectedDocument);
      if (selectedDocument) {
        void refreshSectionsAndGraphSilent(selectedDocument, uid);
      }
    } catch (err) {
      console.warn("Quiz grading failed:", err);
    }
  };

  const handleSelectUser = (nextUid: string) => {
    if (!nextUid || nextUid === activeUserId) return;
    loadedDocHistoryKeyRef.current = "";
    sectionBoardsRef.current = {};
    activeUserRef.current = nextUid;
    setMessages([]);
    setStreamStatusText("");
    setActiveSession(null);
    setQuizQuestions([]);
    setQuizAnswers({});
    setCurrentQuizQuestionIdx(0);
    setGradingResult(null);
    setPrerequisiteCheck(null);
    setSimulation(null);
    setSelectedGraphNodeId("");
    setRevealedFsrsConceptId(null);
    setIsLessonStreaming(false);
    setActiveUserId(nextUid);
    void loadCourses(nextUid);
    void loadDueFsrs(nextUid, selectedDocument, selectedCourseId);
    if (!selectedCourseId && !selectedDocument) {
      void loadActiveSession("", "", nextUid, "");
    }
  };

  const handleCreateUser = async (
    displayName: string,
    goal?: string,
    isEpochCurrent?: () => boolean
  ) => {
    const created = await upsertUserProfile({
      display_name: displayName,
      goal,
      preferred_language: langRef.current,
    });
    await loadUsers();
    if (isEpochCurrent && !isEpochCurrent()) return;
    if (created?.user_id) {
      handleSelectUser(created.user_id);
      setActiveFeedback(
        langRef.current === "en"
          ? `Created & switched to profile "${created.display_name}".`
          : `Đã tạo & chuyển sang hồ sơ "${created.display_name}".`
      );
      setTimeout(() => setActiveFeedback(null), 3000);
    }
  };

  const handleDeleteUser = async (userId: string) => {
    await deleteUserProfile(userId);
    await loadUsers();
    if (activeUserId === userId) {
      handleSelectUser(DEFAULT_USER_ID);
    }
  };

  const handleResetUser = async (userId: string) => {
    await resetUserProfile(userId);
    setMessages([]);
    setActiveSession(null);
    setDueFsrsCards([]);
    await loadUsers();
    if (selectedDocument) {
      await refreshDocumentWorkspace(selectedDocument, userId);
    }
    setActiveFeedback(
      langRef.current === "en"
        ? "Reset learning progress & FSRS schedule for this profile."
        : "Đã đặt lại tiến độ học tập & lịch FSRS cho hồ sơ này."
    );
    setTimeout(() => setActiveFeedback(null), 3000);
  };

  const handleClearSectionChat = async () => {
    const uid = activeUserRef.current;
    const isGlobalHubView = !selectedCourseId && !selectedDocument;
    const clearSec = isGlobalHubView || courseViewMode === "course" ? "" : selectedSection;
    await clearChatHistory({
      userId: uid,
      targetFile: isGlobalHubView ? "" : selectedDocument,
      targetSection: clearSec,
      courseId: isGlobalHubView ? "" : selectedCourseId,
    });
    loadedDocHistoryKeyRef.current = "";
    await loadActiveSession(
      isGlobalHubView ? "" : selectedDocument,
      clearSec,
      uid,
      isGlobalHubView ? "" : selectedCourseId
    );
    setStreamStatusText("");
    setActiveFeedback(
      langRef.current === "en"
        ? "Cleared scoped chat history (graph progress & FSRS preserved)."
        : "Đã dọn lịch sử chat tầng này (tiến độ đồ thị & FSRS vẫn giữ nguyên)."
    );
    setTimeout(() => setActiveFeedback(null), 3500);
  };

  const handleSubmitFsrsReview = async (conceptId: string, rating: 1 | 2 | 3 | 4) => {
    const uid = activeUserRef.current;
    const res = await submitFsrsReview({
      user_id: uid,
      concept_id: conceptId,
      rating,
      target_file: selectedDocument,
      course_id: selectedCourseId,
    });
    await loadDueFsrs(uid, selectedDocument, selectedCourseId);
    void loadCourses(uid);
    if (selectedDocument || selectedCourseId) {
      void refreshSectionsAndGraphSilent(selectedDocument, uid);
    }
    return res;
  };

  const handleGenerateBriefing = async (isEpochCurrent?: () => boolean) => {
    if (!selectedDocument) return;
    setIsLoadingBriefing(true);
    try {
      const res = await fetchDocumentBriefing(
        selectedDocument,
        activeUserRef.current,
        langRef.current
      );
      if (isEpochCurrent && !isEpochCurrent()) return;
      setBriefing(res);
    } catch (err) {
      console.warn("Briefing generation failed:", err);
    } finally {
      setIsLoadingBriefing(false);
    }
  };

  const activeSheetForStage =
    boardState.sheets.find((s) => s.sheet_id === boardState.active_sheet_id) ||
    boardState.sheets[0];
  const isSectionStageEligible =
    !isTutorCollapsed &&
    !isReaderOpen &&
    Boolean(selectedCourseId || selectedDocument) &&
    courseViewMode !== "course" &&
    Boolean(selectedSection) &&
    activeOmniTab === "scratchpad";
  const hasInteractiveBoardTask = Boolean(
    activeSheetForStage &&
      (activeSheetForStage.sheet_kind === "student" ||
        activeSheetForStage.sheet_id.startsWith("stu_sheet_") ||
        activeSheetForStage.items.some(
          (it) =>
            (it.op === "fill_blank" && !it.filled_correct) ||
            (it.op === "plot_math" && Boolean(it.slider))
        ))
  );
  const effectiveStageMode: StageMode = (() => {
    if (!isSectionStageEligible) return "split";
    if (stageLock !== "auto") return stageLock;
    if (hasInteractiveBoardTask) return "board";
    if (autoStageCue === "dialogue") return "dialogue";
    if (autoStageCue === "split") return "split";
    if (autoStageCue === "board") return "board";
    if ((activeSheetForStage?.items?.length || 0) > 0) return "board";
    return "split";
  })();

  const leftPaneWidthClass = isTutorCollapsed
    ? "hidden"
    : isReaderOpen
      ? "w-full lg:w-[24%]"
      : effectiveStageMode === "dialogue"
        ? "w-full lg:w-[60%]"
        : effectiveStageMode === "board"
          ? "w-full lg:w-[28%]"
          : "w-full lg:w-[38%]";

  const rightPaneWidthClass = isTutorCollapsed
    ? "w-full lg:flex-1"
    : isReaderOpen
      ? "w-full lg:w-[76%]"
      : effectiveStageMode === "dialogue"
        ? "w-full lg:w-[40%]"
        : effectiveStageMode === "board"
          ? "w-full lg:w-[72%]"
          : "w-full lg:w-[62%]";

  const anchoredBoardItem = useMemo<BoardActionItem | null>(() => {
    if (!composerAnchor.itemId || composerAnchor.scope !== composerScopeKey) return null;
    for (const sh of boardState.sheets || []) {
      const found = sh.items.find((it) => it.id === composerAnchor.itemId);
      if (found) return found;
    }
    return null;
  }, [boardState.sheets, composerAnchor.itemId, composerAnchor.scope, composerScopeKey]);

  const currentSecDetail = useMemo(
    () => sections.find((s) => s.section === selectedSection) || null,
    [sections, selectedSection]
  );
  const currentSecSubsections = currentSecDetail?.subsections || [];
  const teachLabel =
    depthMode === "express"
      ? tx("Giảng Cấp tốc", "Express Lesson")
      : currentSecSubsections.length > 0 && currentSecSubsections[activeSubsectionIdx]?.title
        ? `${tx("Giảng Chặng", "Teach Beat")} ${activeSubsectionIdx + 1}/${currentSecSubsections.length}`
        : tx("Giảng Chuyên sâu", "Teach Deep Dive");

  const headerOutlineProps = {
    tableOfContents: documentDetails?.table_of_contents || {},
    sections,
    selectedSection,
    activeSubsectionIdx,
    completedSubKeys,
    fileName: documentDetails?.file_name || selectedDocument,
    displayTitle: activeCourse?.title || undefined,
    ingestionStatus,
    progress: documentDetails?.progress,
    isOpen: isCourseOutlineOpen,
    onOpenChange: setIsCourseOutlineOpen,
    onSelectSection: handleSelectSection,
    onSelectSubsection: handleSelectSubsection,
    onStartSubsectionLesson: (sec: string, subIdx: number) => {
      handleStartSubsectionLesson(subIdx, false, sec);
    },
    onPrioritizeSection: handlePrioritizeSection,
  };

  const uiActionContextRef = useRef({
    activeUserId,
    lang,
    selectedCourseId,
    selectedDocument,
    selectedSection,
    courseViewMode,
    messages,
    dueFsrsCards,
    latestWidgetState,
    handleSelectLanguage,
    handleSelectCourse,
    handleSelectDocument,
    handleSelectUnifiedSyllabus,
    handleSelectSection,
    handleSelectSubsection,
    handleMarkConceptsLearned,
    handleFocusBoardItem,
    handleCreateStudentSheet,
    handleDeleteStudentSheet,
    handleAddStudentScratchItem,
    handleDeleteStudentScratchItem,
    handleSubmitBoardBlank,
    handleStreamLesson,
    handleStartSubsectionLesson,
    handleInterruptLesson,
    handleResumeLesson,
    handlePopStackFrame,
    handleGenerateQuiz,
    handleGenerateSimulation,
    handleSpawnBoardSimulation,
    handleSimulationChange,
    handleGenerateBriefing,
    handleOpenUploadModal,
    handleSelectUser,
    handleCreateUser,
    handleDeleteCourse,
    handleRemoveCourseDoc,
    handleDeleteUser,
    handleResetUser,
    handleRestartLesson,
    loadDocuments,
    loadUsers,
    loadDueFsrs,
    loadActiveSession,
    refreshDocumentWorkspace,
    handleChangeDepthMode,
    handleChangeCourseDiscipline,
    handleSetCourseProject,
    handlePinToProjectBlock,
    updateActiveCourseProjectWorkspace,
    syncBoardState,
    syncOmniTab,
    getTelemetrySnapshot: workspaceTelemetry.getTelemetrySnapshot,
    reportBoardTelemetry: workspaceTelemetry.reportBoardTelemetry,
  });
  useEffect(() => {
    uiActionContextRef.current = {
      activeUserId,
      lang,
      selectedCourseId,
      selectedDocument,
      selectedSection,
      courseViewMode,
      messages,
      dueFsrsCards,
      latestWidgetState,
      handleSelectLanguage,
      handleSelectCourse,
      handleSelectDocument,
      handleSelectUnifiedSyllabus,
      handleSelectSection,
      handleSelectSubsection,
      handleMarkConceptsLearned,
      handleFocusBoardItem,
      handleCreateStudentSheet,
      handleDeleteStudentSheet,
      handleAddStudentScratchItem,
      handleDeleteStudentScratchItem,
      handleSubmitBoardBlank,
      handleStreamLesson,
      handleStartSubsectionLesson,
      handleInterruptLesson,
      handleResumeLesson,
      handlePopStackFrame,
      handleGenerateQuiz,
      handleGenerateSimulation,
      handleSpawnBoardSimulation,
      handleSimulationChange,
      handleGenerateBriefing,
      handleOpenUploadModal,
      handleSelectUser,
      handleCreateUser,
      handleDeleteCourse,
      handleRemoveCourseDoc,
      handleDeleteUser,
      handleResetUser,
      handleRestartLesson,
      loadDocuments,
      loadUsers,
      loadDueFsrs,
      loadActiveSession,
      refreshDocumentWorkspace,
      handleChangeDepthMode,
      handleChangeCourseDiscipline,
      handleSetCourseProject,
      handlePinToProjectBlock,
      updateActiveCourseProjectWorkspace,
      syncBoardState,
      syncOmniTab,
      getTelemetrySnapshot: workspaceTelemetry.getTelemetrySnapshot,
      reportBoardTelemetry: workspaceTelemetry.reportBoardTelemetry,
    };
  });

  const uiActionLiveState = useMemo<UIActionLiveState>(() => {
    const telSnap = workspaceTelemetry.getTelemetrySnapshot();
    const readerTel = telSnap.reader;
    const liveSheetId =
      telSnap.board.active_sheet_id || boardState.active_sheet_id || "";
    const activeSimId = simulation?.simulation_id || "";
    const simParams = activeSimId ? latestWidgetState[activeSimId] || {} : {};
    const projectUndoMeta = deriveProjectSelectionUndoMeta(
      activeCourse?.project_state,
      selectedCourseId
        ? projectSuggestionIdByCourse[selectedCourseId]
        : undefined
    );
    const courseStates: Record<string, CourseStage2LiveState> = {};
    for (const c of courses) {
      const projMeta = deriveProjectSelectionUndoMeta(
        c.project_state,
        projectSuggestionIdByCourse[c.course_id]
      );
      courseStates[c.course_id] = {
        depth_mode: resolveEffectiveCourseDepth(c, "deep"),
        discipline_category: c.mode_state?.discipline_override ?? null,
        ...projMeta,
      };
    }
    return {
      user_id: activeUserId,
      language: lang,
      studio_theme: studioTheme,
      depth_mode: depthMode,
      discipline_category: activeCourse?.mode_state?.discipline_override ?? null,
      project_enabled: projectUndoMeta.project_enabled,
      project_frozen: projectUndoMeta.project_frozen,
      project_selection_mode: projectUndoMeta.project_selection_mode,
      project_suggestion_id: projectUndoMeta.project_suggestion_id,
      project_title: projectUndoMeta.project_title,
      course_states: courseStates,
      stage_lock: stageLock,
      active_omni_tab: activeOmniTab,
      quiz_sub_mode: quizSubMode,
      course_view_mode: courseViewMode,
      course_id: selectedCourseId,
      document_name: selectedDocument,
      section_name: selectedSection,
      subsection_idx: activeSubsectionIdx,
      is_tutor_collapsed: isTutorCollapsed,
      is_tts_enabled: isTtsEnabled,
      ambient_copilot_enabled: ambientCopilotEnabled,
      is_course_outline_open: isCourseOutlineOpen,
      is_llm_modal_open: isLLMModalOpen,
      is_upload_modal_open: uploadModalState.isOpen,
      upload_modal_mode: uploadModalState.mode,
      upload_modal_course_id: uploadModalState.courseId,
      course_search_query: courseSearchQuery,
      reader: {
        is_open: isReaderOpen,
        mode: readerTel.mode,
        page_number: readerTel.page_number,
        section: readerTel.section,
        source_file: readerTel.source_file,
        highlighted_text: readerTel.highlighted_text,
        zoom_pct: readerTel.zoom_pct,
        highlight_box: readerJumpRequest?.highlightBox ?? null,
        source_filter: readerJumpRequest?.sourceFilter ?? "all",
      },
      board_state:
        liveSheetId &&
        boardState.sheets?.some((s) => s.sheet_id === liveSheetId)
          ? { ...boardState, active_sheet_id: liveSheetId }
          : boardState,
      active_sheet_id: liveSheetId,
      active_board_item_id: activeBoardItemId,
      drawing_mode: boardDrawingMode,
      time_travel_snapshot: timeTravelSnapshot,
      selected_graph_node_id: selectedGraphNodeId,
      graph_scope: graphScope,
      graph_data: graphData,
      sections,
      quiz_questions: quizQuestions,
      quiz_answers: quizAnswers,
      grading_result: gradingResult,
      quiz_answered_count: Object.keys(quizAnswers).length,
      current_question_idx: currentQuizQuestionIdx,
      revealed_fsrs_concept_id: revealedFsrsConceptId,
      due_fsrs_concept_ids: dueFsrsCards.map((c) => c.concept_id),
      briefing,
      simulation,
      simulation_params: simParams,
      widget_state: latestWidgetState,
      active_session: activeSession,
      is_lesson_streaming: isLessonStreaming,
      stepper_auto_play: stepper.stepperState.autoPlay,
      stepper_speed: stepper.stepperState.speed,
      stepper_frozen:
        stepper.stepperState.isFrozenByInput ||
        stepper.stepperState.isFrozenByHover ||
        (stepper.stepperState.isActive && !stepper.stepperState.isPlaying),
      active_project_milestone_id:
        activeProjectMilestoneId ||
        activeCourse?.project_state?.workspace?.active_milestone_id ||
        "",
      highlighted_project_criterion: highlightedProjectCriterion
        ? { ...highlightedProjectCriterion }
        : null,
      project_building_blocks:
        activeCourse?.project_state?.workspace?.building_blocks || [],
    };
  }, [
    workspaceTelemetry,
    simulation,
    latestWidgetState,
    activeUserId,
    lang,
    studioTheme,
    depthMode,
    courses,
    activeCourse,
    projectSuggestionIdByCourse,
    activeProjectMilestoneId,
    highlightedProjectCriterion,
    stageLock,
    activeOmniTab,
    quizSubMode,
    courseViewMode,
    selectedCourseId,
    selectedDocument,
    selectedSection,
    activeSubsectionIdx,
    isTutorCollapsed,
    isTtsEnabled,
    ambientCopilotEnabled,
    isCourseOutlineOpen,
    isLLMModalOpen,
    uploadModalState,
    courseSearchQuery,
    isReaderOpen,
    readerJumpRequest,
    boardState,
    activeBoardItemId,
    boardDrawingMode,
    timeTravelSnapshot,
    selectedGraphNodeId,
    graphScope,
    graphData,
    sections,
    quizQuestions,
    quizAnswers,
    gradingResult,
    currentQuizQuestionIdx,
    revealedFsrsConceptId,
    dueFsrsCards,
    briefing,
    activeSession,
    isLessonStreaming,
    stepper.stepperState.autoPlay,
    stepper.stepperState.speed,
    stepper.stepperState.isFrozenByInput,
    stepper.stepperState.isFrozenByHover,
    stepper.stepperState.isActive,
    stepper.stepperState.isPlaying,
  ]);

  const uiActionLiveStateRef = useRef<UIActionLiveState>(uiActionLiveState);
  useEffect(() => {
    uiActionLiveStateRef.current = uiActionLiveState;
  }, [uiActionLiveState]);

  const { getTelemetrySnapshot } = workspaceTelemetry;
  const resolveUIActionLiveState = useCallback((): UIActionLiveState => {
    const base = uiActionLiveStateRef.current;
    const tel = getTelemetrySnapshot();
    const liveSheetId =
      tel.board.active_sheet_id ||
      base.active_sheet_id ||
      base.board_state?.active_sheet_id ||
      "";
    const hasLiveSheet = Boolean(
      liveSheetId &&
        base.board_state?.sheets?.some((s) => s.sheet_id === liveSheetId)
    );
    const liveCourseStates: Record<string, CourseStage2LiveState> = {};
    for (const c of coursesRef.current) {
      const projMeta = deriveProjectSelectionUndoMeta(
        c.project_state,
        projectSuggestionIdByCourseRef.current[c.course_id]
      );
      liveCourseStates[c.course_id] = {
        depth_mode: resolveEffectiveCourseDepth(c, "deep"),
        discipline_category: c.mode_state?.discipline_override ?? null,
        ...projMeta,
      };
    }
    const activeCourseLive = coursesRef.current.find(
      (c) => c.course_id === selectedCourseIdRef.current
    );
    return {
      ...base,
      course_states: liveCourseStates,
      active_project_milestone_id:
        activeProjectMilestoneIdRef.current ||
        activeCourseLive?.project_state?.workspace?.active_milestone_id ||
        "",
      highlighted_project_criterion: highlightedProjectCriterionRef.current
        ? { ...highlightedProjectCriterionRef.current }
        : null,
      project_building_blocks:
        activeCourseLive?.project_state?.workspace?.building_blocks || [],
      reader: {
        ...base.reader,
        is_open: tel.reader.is_open,
        mode: tel.reader.mode,
        page_number: tel.reader.page_number,
        section: tel.reader.section,
        source_file: tel.reader.source_file,
        highlighted_text: tel.reader.highlighted_text,
        zoom_pct: tel.reader.zoom_pct,
        highlight_box:
          tel.reader.crop_box !== undefined
            ? tel.reader.crop_box
            : base.reader.highlight_box,
      },
      active_sheet_id: liveSheetId,
      active_board_item_id:
        tel.board.active_item_id || base.active_board_item_id,
      board_state: hasLiveSheet
        ? { ...base.board_state, active_sheet_id: liveSheetId }
        : base.board_state,
    };
  }, [getTelemetrySnapshot]);

  const uiActionHandlers = useMemo<UIActionHandlers>(
    () => ({
      setActiveOmniTab: (tab) => {
        uiActionContextRef.current.syncOmniTab(tab);
      },
      setQuizSubMode: (mode) => {
        setQuizSubMode(mode);
      },
      setDepthMode: (mode, courseId) =>
        uiActionContextRef.current.handleChangeDepthMode(mode, courseId),
      setCourseDiscipline: (category, courseId) =>
        uiActionContextRef.current.handleChangeCourseDiscipline(category, courseId),
      setCourseProject: (opts) =>
        uiActionContextRef.current.handleSetCourseProject(opts),
      setStudioTheme: (theme) => {
        setStudioTheme(theme);
      },
      setLanguage: (nextLang) => {
        uiActionContextRef.current.handleSelectLanguage(nextLang);
      },
      setStageLock: (lock) => {
        setStageLock(lock);
      },
      setIsTutorCollapsed: (collapsed) => {
        setIsTutorCollapsed(collapsed);
      },
      setIsTtsEnabled: (enabled) => {
        setIsTtsEnabled(enabled);
        stepperRef.current.setAutoPlay(enabled);
      },
      setAmbientCopilotEnabled: (enabled) => {
        setAmbientCopilotEnabled(enabled);
      },
      openReader: (target) => {
        readerSeqRef.current += 1;
        setReaderJumpRequest({
          seq: readerSeqRef.current,
          mode: target.mode,
          pageNumber: target.pageNumber,
          section: target.section ?? uiActionContextRef.current.selectedSection,
          sourceFile: target.sourceFile,
          highlightText: target.highlightText,
          highlightBox: target.highlightBox,
          zoomPct: target.zoomPct,
          sourceFilter: target.sourceFilter,
        });
        setIsReaderOpen(true);
      },
      closeReader: () => {
        setIsReaderOpen(false);
      },
      selectCourse: (courseId, preferredDocId, openTab) =>
        uiActionContextRef.current.handleSelectCourse(courseId, preferredDocId, openTab),
      setHubViewMode: (view) => {
        setHubViewMode(view);
      },
      selectDocument: (docName) => {
        uiActionContextRef.current.handleSelectDocument(docName);
      },
      selectUnifiedSyllabus: async (courseId) => {
        if (courseId && courseId !== selectedCourseIdRef.current) {
          await uiActionContextRef.current.handleSelectCourse(
            courseId,
            `course::${courseId}`
          );
        } else {
          uiActionContextRef.current.handleSelectUnifiedSyllabus();
        }
      },
      selectSection: (section) => {
        uiActionContextRef.current.handleSelectSection(section);
      },
      selectSubsection: (section, subIdx) => {
        uiActionContextRef.current.handleSelectSubsection(section, subIdx);
      },
      setCourseViewMode: (mode) => {
        setCourseViewMode(mode);
      },
      setCourseOutlineOpen: (open) => {
        setIsCourseOutlineOpen(open);
      },
      filterCourses: async (query, navigateToHub) => {
        if (navigateToHub && selectedCourseIdRef.current) {
          await uiActionContextRef.current.handleSelectCourse("");
        }
        setCourseSearchQuery(query);
      },
      selectGraphNode: (nodeId, openTab) => {
        setSelectedGraphNodeId(nodeId);
        if (openTab) {
          uiActionContextRef.current.syncOmniTab("graph");
        }
      },
      setGraphScope: (scope, openTab) => {
        setGraphScope(scope);
        if (openTab) {
          uiActionContextRef.current.syncOmniTab("graph");
        }
      },
      markConceptsLearned: (conceptIds) =>
        uiActionContextRef.current.handleMarkConceptsLearned(conceptIds),
      focusBoardItem: (itemId, sheetId) => {
        uiActionContextRef.current.handleFocusBoardItem(itemId, sheetId);
      },
      switchBoardSheet: (sheetId) => {
        const cur = boardStateRef.current;
        const targetSheet = cur.sheets.find((s) => s.sheet_id === sheetId);
        if (targetSheet) {
          uiActionContextRef.current.syncBoardState({
            ...cur,
            active_sheet_id: sheetId,
          });
          setBoardSyncSeq((n) => n + 1);
          const curBoardTel =
            uiActionContextRef.current.getTelemetrySnapshot().board;
          uiActionContextRef.current.reportBoardTelemetry({
            ...curBoardTel,
            active_sheet_id: sheetId,
            active_sheet_kind:
              targetSheet.sheet_kind === "student" ||
              sheetId.startsWith("stu_sheet_")
                ? "student"
                : targetSheet.sheet_kind === "side" ||
                    sheetId.startsWith("sheet_side_")
                  ? "side"
                  : "teacher",
            items_count: targetSheet.items?.length || 0,
          });
        }
        uiActionContextRef.current.syncOmniTab("scratchpad");
      },
      createStudentSheet: (title) =>
        uiActionContextRef.current.handleCreateStudentSheet(title),
      addStudentScratchItem: (rawInput, sheetId) =>
        uiActionContextRef.current.handleAddStudentScratchItem(rawInput, sheetId),
      setDrawingMode: (enabled) => {
        setBoardDrawingMode(enabled);
        if (enabled) {
          uiActionContextRef.current.syncOmniTab("scratchpad");
        }
      },
      submitBoardBlank: (answer, blankId) => {
        const sheets = boardStateRef.current.sheets || [];
        let matchedItem: BoardActionItem | undefined;
        if (blankId) {
          for (const sh of sheets) {
            matchedItem = sh.items.find((it) => it.id === blankId);
            if (matchedItem) break;
          }
        } else {
          const liveSheetId =
            uiActionContextRef.current.getTelemetrySnapshot().board
              .active_sheet_id || boardStateRef.current.active_sheet_id;
          const activeSh =
            sheets.find((sh) => sh.sheet_id === liveSheetId) || sheets[0];
          matchedItem = [...(activeSh?.items || [])]
            .reverse()
            .find((it) => it.op === "fill_blank" && !it.filled_correct);
        }
        uiActionContextRef.current.handleSubmitBoardBlank(answer, matchedItem);
      },
      startLesson: ({ section, subsectionIdx, prerequisiteMode }) => {
        if (subsectionIdx !== undefined) {
          uiActionContextRef.current.handleStartSubsectionLesson(
            subsectionIdx,
            false,
            section
          );
        } else {
          uiActionContextRef.current.handleStreamLesson(
            undefined,
            prerequisiteMode || "auto",
            section
          );
        }
      },
      interruptLesson: () => {
        uiActionContextRef.current.handleInterruptLesson();
      },
      resumeLesson: (action, studentReply, boardAnswer) => {
        uiActionContextRef.current.handleResumeLesson(
          action,
          studentReply,
          boardAnswer
        );
      },
      popStackFrame: () => {
        uiActionContextRef.current.handlePopStackFrame();
      },
      generateQuiz: (section, isEpochCurrent) => {
        setQuizSubMode("quiz");
        uiActionContextRef.current.syncOmniTab("quiz");
        return uiActionContextRef.current.handleGenerateQuiz(
          section,
          isEpochCurrent
        );
      },
      focusQuizQuestion: (questionIdx, scroll = true) => {
        setQuizSubMode("quiz");
        uiActionContextRef.current.syncOmniTab("quiz");
        setCurrentQuizQuestionIdx(questionIdx);
        if (scroll) {
          setQuizQuestionFocusSeq((n) => n + 1);
        }
      },
      openFsrsReview: async (courseId) => {
        if (courseId && courseId !== selectedCourseIdRef.current) {
          await uiActionContextRef.current.handleSelectCourse(courseId);
        }
        setQuizSubMode("fsrs");
        uiActionContextRef.current.syncOmniTab("quiz");
        await uiActionContextRef.current.loadDueFsrs(
          activeUserRef.current,
          activeContextRef.current.file,
          courseId ?? selectedCourseIdRef.current
        );
      },
      revealFsrsCard: (conceptId, openTab = true) => {
        if (openTab) {
          setQuizSubMode("fsrs");
          uiActionContextRef.current.syncOmniTab("quiz");
        }
        if (conceptId === "__first__") {
          setRevealedFsrsConceptId(
            uiActionContextRef.current.dueFsrsCards[0]?.concept_id ?? null
          );
        } else {
          setRevealedFsrsConceptId(conceptId);
        }
      },
      generateSimulation: (focus, isEpochCurrent) =>
        uiActionContextRef.current.handleGenerateSimulation(
          focus,
          isEpochCurrent
        ),
      spawnBoardSimulation: (focus, insertAfterId, isEpochCurrent) =>
        uiActionContextRef.current.handleSpawnBoardSimulation(
          focus,
          insertAfterId,
          isEpochCurrent
        ),
      setSimulationParams: (values, simulationId, opts) => {
        const targetSimId =
          simulationId || simulationRef.current?.simulation_id || "";
        if (targetSimId) {
          const nextValues = opts?.replace
            ? { ...values }
            : {
                ...(uiActionContextRef.current.latestWidgetState[targetSimId] ||
                  {}),
                ...values,
              };
          uiActionContextRef.current.handleSimulationChange(
            targetSimId,
            nextValues
          );
          simSyncSeqRef.current += 1;
          setSimParamSyncRequest({
            seq: simSyncSeqRef.current,
            simulationId: targetSimId,
            values: nextValues,
          });
        } else {
          simSyncSeqRef.current += 1;
          setSimParamSyncRequest({
            seq: simSyncSeqRef.current,
            values: { ...values },
          });
        }
      },
      generateBriefing: (isEpochCurrent) => {
        setQuizSubMode("quiz");
        uiActionContextRef.current.syncOmniTab("quiz");
        return uiActionContextRef.current.handleGenerateBriefing(isEpochCurrent);
      },
      stepperControl: ({ command, speed, autoPlay }) => {
        const st = stepperRef.current;
        switch (command) {
          case "play":
            st.unfreeze("manual");
            if (!st.stepperState.isPlaying) st.togglePlay();
            break;
          case "pause":
            st.freeze("manual");
            break;
          case "toggle_play":
            st.togglePlay();
            break;
          case "prev":
            st.stepPrev();
            break;
          case "next":
            st.stepNext();
            break;
          case "show_all":
            st.showAllNow();
            break;
          case "advance_gate":
            st.advanceGate();
            break;
          case "toggle_autoplay":
            st.toggleAutoPlay();
            break;
          case "set_autoplay":
            if (typeof autoPlay === "boolean") st.setAutoPlay(autoPlay);
            break;
          case "set_speed":
            if (speed === 1 || speed === 1.5) st.setSpeed(speed);
            break;
          default:
            break;
        }
      },
      setLLMModalOpen: (open) => {
        setIsLLMModalOpen(open);
      },
      openUploadModal: (mode, courseId) => {
        uiActionContextRef.current.handleOpenUploadModal(mode, courseId);
      },
      closeUploadModal: () => {
        setUploadModalState((prev) => ({ ...prev, isOpen: false }));
      },
      switchUserProfile: (userId) => {
        uiActionContextRef.current.handleSelectUser(userId);
      },
      createUserProfile: (displayName, goal, isEpochCurrent) =>
        uiActionContextRef.current.handleCreateUser(
          displayName,
          goal,
          isEpochCurrent
        ),
      enterTimeTravel: (messageId, snapshot) => {
        if (snapshot) {
          setTimeTravelSnapshot(snapshot);
          return;
        }
        const msgs = uiActionContextRef.current.messages;
        const matched = messageId
          ? msgs.find(
              (m) => m.id === messageId && Boolean(m.metadata?.board_snapshot)
            )
          : [...msgs]
              .reverse()
              .find((m) => Boolean(m.metadata?.board_snapshot));
        if (matched?.metadata?.board_snapshot) {
          setTimeTravelSnapshot(matched.metadata.board_snapshot);
        } else {
          setTimeTravelSnapshot({
            boardState: structuredClone(boardStateRef.current),
            activeTab: activeOmniTabRef.current,
            capturedAtLabel: new Date().toLocaleTimeString(),
          });
        }
      },
      exitTimeTravel: () => {
        setTimeTravelSnapshot(null);
      },
      deleteCourse: async (courseId, { backendAlreadyExecuted }) => {
        if (!backendAlreadyExecuted) {
          await uiActionContextRef.current.handleDeleteCourse(courseId);
          return;
        }
        const uid = activeUserRef.current;
        if (selectedCourseIdRef.current === courseId) {
          await uiActionContextRef.current.handleSelectCourse("");
        } else {
          await uiActionContextRef.current.loadDocuments();
        }
        void uiActionContextRef.current.loadDueFsrs(
          uid,
          activeContextRef.current.file,
          selectedCourseIdRef.current
        );
      },
      deleteDocument: async (fileName, { backendAlreadyExecuted }) => {
        if (!backendAlreadyExecuted) {
          await deleteDocument(fileName);
        }
        await uiActionContextRef.current.loadDocuments();
        const cid = selectedCourseIdRef.current;
        if (cid && activeContextRef.current.file === fileName) {
          const updated = await fetchCourseDetails(
            cid,
            activeUserRef.current,
            langRef.current
          ).catch(() => null);
          if ((updated?.documents?.length || 0) > 0) {
            uiActionContextRef.current.handleSelectUnifiedSyllabus();
          } else {
            uiActionContextRef.current.handleSelectDocument("");
          }
        } else if (activeContextRef.current.file === fileName) {
          uiActionContextRef.current.handleSelectDocument("");
        }
      },
      removeCourseDoc: async (docId, _courseId, { backendAlreadyExecuted }) => {
        if (!backendAlreadyExecuted) {
          await uiActionContextRef.current.handleRemoveCourseDoc(docId);
          return;
        }
        const cid = selectedCourseIdRef.current;
        const uid = activeUserRef.current;
        await uiActionContextRef.current.loadDocuments();
        if (cid) {
          const updated = await fetchCourseDetails(cid, uid, langRef.current).catch(() => null);
          const remainingCount = updated?.documents?.length || 0;
          if (remainingCount === 0) {
            setSelectedDocument("");
            activeContextRef.current = { file: "", section: "" };
            setDocumentDetails(null);
            setSections([]);
            setSelectedSection("");
            setGraphData({ file_name: "", nodes: [], edges: [] });
          } else if (activeContextRef.current.file === docId) {
            const nextDocId = `course::${cid}`;
            setSelectedDocument(nextDocId);
            activeContextRef.current = { file: nextDocId, section: "" };
            void uiActionContextRef.current.refreshDocumentWorkspace(
              nextDocId,
              uid
            );
          } else if (activeContextRef.current.file.startsWith("course::")) {
            void uiActionContextRef.current.refreshDocumentWorkspace(
              activeContextRef.current.file,
              uid
            );
          }
        }
      },
      clearChatHistory: async (opts, { backendAlreadyExecuted }) => {
        const ctx = uiActionContextRef.current;
        const uid = activeUserRef.current;
        const isGlobalHubView =
          !selectedCourseIdRef.current && !activeContextRef.current.file;
        const resolvedFile =
          opts.targetFile !== undefined
            ? opts.targetFile
            : isGlobalHubView
              ? ""
              : activeContextRef.current.file;
        const resolvedSec =
          opts.targetSection !== undefined
            ? opts.targetSection
            : isGlobalHubView || ctx.courseViewMode === "course"
              ? ""
              : activeContextRef.current.section;
        const resolvedCourse =
          opts.courseId !== undefined
            ? opts.courseId
            : isGlobalHubView
              ? ""
              : selectedCourseIdRef.current;

        if (!backendAlreadyExecuted) {
          await clearChatHistory({
            userId: uid,
            targetFile: resolvedFile,
            targetSection: resolvedSec,
            courseId: resolvedCourse,
          });
        }
        loadedDocHistoryKeyRef.current = "";
        await ctx.loadActiveSession(
          resolvedFile,
          resolvedSec,
          uid,
          resolvedCourse
        );
        if (opts.scope === "all" || (!resolvedSec && !resolvedFile && !resolvedCourse)) {
          setMessages([]);
        } else if (resolvedSec) {
          setMessages((prev) =>
            prev.filter(
              (m) => (m.metadata?.section_scope || "") !== resolvedSec
            )
          );
        }
        setStreamStatusText("");
      },
      clearActiveSession: async (opts, { backendAlreadyExecuted }) => {
        const fn = opts.fileName || activeContextRef.current.file;
        const sec = opts.sectionName || activeContextRef.current.section;
        if (!backendAlreadyExecuted && fn && sec) {
          await clearActiveSession(fn, sec, activeUserRef.current);
        }
        setActiveSession(null);
        setPrerequisiteCheck(null);
        setSelectedSocraticBox(null);
      },
      deleteUserProfile: async (userId, { backendAlreadyExecuted }) => {
        if (!backendAlreadyExecuted) {
          await uiActionContextRef.current.handleDeleteUser(userId);
          return;
        }
        await uiActionContextRef.current.loadUsers();
        if (activeUserRef.current === userId) {
          uiActionContextRef.current.handleSelectUser(DEFAULT_USER_ID);
        }
      },
      resetUserProfile: async (userId, { backendAlreadyExecuted }) => {
        const targetUid = userId || activeUserRef.current;
        if (!backendAlreadyExecuted) {
          await uiActionContextRef.current.handleResetUser(targetUid);
          return;
        }
        setMessages([]);
        setActiveSession(null);
        setDueFsrsCards([]);
        await uiActionContextRef.current.loadUsers();
        if (activeContextRef.current.file) {
          await uiActionContextRef.current.refreshDocumentWorkspace(
            activeContextRef.current.file,
            targetUid
          );
        }
      },
      deleteStudentSheet: (sheetId) => {
        uiActionContextRef.current.handleDeleteStudentSheet(sheetId);
      },
      deleteStudentScratchItem: (itemId, sheetId) => {
        let targetSheetId = sheetId || "";
        if (!targetSheetId) {
          const found = boardStateRef.current.sheets.find((sh) =>
            sh.items.some((it) => it.id === itemId)
          );
          targetSheetId =
            found?.sheet_id || boardStateRef.current.active_sheet_id;
        }
        if (targetSheetId) {
          uiActionContextRef.current.handleDeleteStudentScratchItem(
            targetSheetId,
            itemId
          );
        }
      },
      clearBoardInk: (sheetId) => {
        inkSeqRef.current += 1;
        const seq = inkSeqRef.current;
        const key = sheetId || "*";
        inkClearedBySheetRef.current = {
          ...inkClearedBySheetRef.current,
          [key]: seq,
        };
        setInkCommand({
          seq,
          op: "clear",
          sheetId: sheetId || undefined,
          clearedBySheet: inkClearedBySheetRef.current,
        });
      },
      overwriteBoardItem: ({ itemId, sheetId, patch }) => {
        const cur = structuredClone(boardStateRef.current);
        const sheets = cur.sheets || [];
        let updated = false;
        for (const sh of sheets) {
          if (sheetId && sh.sheet_id !== sheetId) continue;
          const existing = sh.items.find((it) => it.id === itemId);
          if (existing) {
            const nextAct: BoardActionItem = {
              ...existing,
              ...patch,
              id: itemId,
            } as BoardActionItem;
            const nextBoard = applyBoardActionsClient(
              cur,
              [nextAct],
              activeContextRef.current.section || "Sheet 1"
            );
            uiActionContextRef.current.syncBoardState(nextBoard);
            setActiveBoardItemId(itemId);
            uiActionContextRef.current.syncOmniTab("scratchpad");
            updated = true;
            break;
          }
        }
        if (!updated && itemId) {
          const fallbackAct: BoardActionItem = {
            op: "note",
            id: itemId,
            ...patch,
          } as BoardActionItem;
          const nextBoard = applyBoardActionsClient(
            cur,
            [fallbackAct],
            activeContextRef.current.section || "Sheet 1"
          );
          uiActionContextRef.current.syncBoardState(nextBoard);
          setActiveBoardItemId(itemId);
          uiActionContextRef.current.syncOmniTab("scratchpad");
        }
      },
      restartLesson: async ({ backendAlreadyExecuted }) => {
        if (!backendAlreadyExecuted) {
          await uiActionContextRef.current.handleRestartLesson();
          return;
        }
        setActiveSession(null);
        uiActionContextRef.current.handleStreamLesson(
          pendingStepRef.current,
          "auto"
        );
      },
      deleteLLMKey: async (provider, keyId, { backendAlreadyExecuted }) => {
        if (!backendAlreadyExecuted) {
          await deleteProviderKey(provider, keyId);
        }
        setLlmRefreshSeq((n) => n + 1);
      },
      restoreBoardState: (board, activeItemId) => {
        uiActionContextRef.current.syncBoardState(structuredClone(board));
        setBoardSyncSeq((n) => n + 1);
        if (activeItemId !== undefined) {
          setActiveBoardItemId(activeItemId);
        }
      },
      restoreQuizState: ({ questions, answers, gradingResult: gr, currentIdx }) => {
        setQuizQuestions(questions);
        setQuizAnswers(answers);
        setGradingResult(gr);
        setCurrentQuizQuestionIdx(currentIdx);
      },
      restoreSimulationState: ({
        simulation: sim,
        widgetState,
        simulationParams,
      }) => {
        setSimulation(sim);
        setLatestWidgetState(widgetState);
        if (sim?.simulation_id) {
          simSyncSeqRef.current += 1;
          setSimParamSyncRequest({
            seq: simSyncSeqRef.current,
            simulationId: sim.simulation_id,
            values: simulationParams,
          });
        }
      },
      restoreBriefingState: (b) => {
        setBriefing(b);
      },
      restoreActiveSession: (sess) => {
        setActiveSession(sess);
      },
      restoreGraphAndSections: ({ graphData: gd, sections: secs }) => {
        setGraphData(gd);
        setSections(secs);
      },
      restoreCourseSearchQuery: (query) => {
        setCourseSearchQuery(query);
      },
      focusProjectMilestone: ({ milestoneId, switchTab }) => {
        setActiveProjectMilestoneId(milestoneId);
        if (
          highlightedProjectCriterionRef.current &&
          highlightedProjectCriterionRef.current.milestone_id !== milestoneId
        ) {
          setHighlightedProjectCriterion(null);
        }
        if (switchTab) {
          setTimeTravelSnapshot(null);
          uiActionContextRef.current.syncOmniTab("project");
        }
      },
      pinProjectBuildingBlock: async (opts) => {
        const block = await uiActionContextRef.current.handlePinToProjectBlock({
          milestone_id: opts.milestoneId ?? null,
          kind: opts.kind,
          title: opts.title,
          content: opts.content,
          latex: opts.latex,
          diagram_spec: opts.diagramSpec,
          source_surface: "tutor",
          section_ref: opts.sectionRef,
          page_number: opts.pageNumber ?? null,
          source_file: opts.sourceFile,
        });
        return block?.block_id;
      },
      highlightProjectCriterion: ({
        milestoneId,
        criterionIndex,
        criterionText,
        socraticQuestion,
      }) => {
        setActiveProjectMilestoneId(milestoneId);
        setHighlightedProjectCriterion({
          milestone_id: milestoneId,
          criterion_index: criterionIndex ?? null,
          criterion_text: criterionText,
          socratic_question: socraticQuestion,
        });
        setTimeTravelSnapshot(null);
        uiActionContextRef.current.syncOmniTab("project");
      },
      restoreProjectBuildingBlocks: (blocks) => {
        const cid = selectedCourseIdRef.current;
        if (!cid) return;
        const wsBeforeUndo = coursesRef.current.find(
          (c) => c.course_id === cid
        )?.project_state?.workspace;
        const keptIds = new Set(blocks.map((b) => b.block_id));
        const removedPersisted = (wsBeforeUndo?.building_blocks || []).filter(
          (b) =>
            b.block_id &&
            !b.block_id.startsWith("blk_opt_") &&
            !keptIds.has(b.block_id)
        );
        uiActionContextRef.current.updateActiveCourseProjectWorkspace(cid, (prevWs) =>
          prevWs ? { ...prevWs, building_blocks: [...blocks] } : null
        );
        if (wsBeforeUndo?.project_id && removedPersisted.length > 0) {
          const uid = activeUserRef.current || DEFAULT_USER_ID;
          const curLang = langRef.current;
          for (const removed of removedPersisted) {
            void deleteProjectBuildingBlockApi(removed.block_id, {
              course_id: cid,
              project_id: wsBeforeUndo.project_id,
              user_id: uid,
              language: curLang,
            }).catch(() => {});
          }
        }
      },
      restoreProjectStudioActionState: ({
        activeMilestoneId,
        highlightedCriterion,
        buildingBlocks,
      }) => {
        setActiveProjectMilestoneId(activeMilestoneId || "");
        setHighlightedProjectCriterion(
          highlightedCriterion ? { ...highlightedCriterion } : null
        );
        const cid = selectedCourseIdRef.current;
        if (cid) {
          const wsBeforeUndo = coursesRef.current.find(
            (c) => c.course_id === cid
          )?.project_state?.workspace;
          const keptIds = new Set(buildingBlocks.map((b) => b.block_id));
          const removedPersisted = (wsBeforeUndo?.building_blocks || []).filter(
            (b) =>
              b.block_id &&
              !b.block_id.startsWith("blk_opt_") &&
              !keptIds.has(b.block_id)
          );
          uiActionContextRef.current.updateActiveCourseProjectWorkspace(cid, (prevWs) =>
            prevWs ? { ...prevWs, building_blocks: [...buildingBlocks] } : null
          );
          if (wsBeforeUndo?.project_id && removedPersisted.length > 0) {
            const uid = activeUserRef.current || DEFAULT_USER_ID;
            const curLang = langRef.current;
            for (const removed of removedPersisted) {
              void deleteProjectBuildingBlockApi(removed.block_id, {
                course_id: cid,
                project_id: wsBeforeUndo.project_id,
                user_id: uid,
                language: curLang,
              }).catch(() => {});
            }
          }
        }
      },
    }),
    []
  );

  const uiActionBus = useUIActionBus({
    userId: activeUserId,
    language: lang,
    liveState: uiActionLiveState,
    resolveLiveState: resolveUIActionLiveState,
    handlers: uiActionHandlers,
    subscribeUIActionEvent,
    sendUIActionConfirm: (payload) => {
      wsClientRef.current?.sendUIActionConfirm(payload);
    },
    sendUIActionResult: (payload) => {
      wsClientRef.current?.sendUIActionResult(payload);
    },
    resolveTelemetrySnapshot: () =>
      (workspaceTelemetry.getTelemetrySnapshot() as unknown as Record<string, unknown>) || null,
    onHumanBargeIn: (reason) => {
      triggerHumanBargeIn(reason);
    },
  });
  useEffect(() => {
    uiActionBusRef.current = uiActionBus;
  });

  const isCollapsedCheckpointMode = Boolean(
    isTutorCollapsed &&
      courseViewMode !== "course" &&
      selectedSection &&
      activeSession &&
      (!activeSession.section || activeSession.section === selectedSection) &&
      (!activeSession.pending_blank || Boolean(activeSession.target_figure_id))
  );
  const canSubmitCollapsedComposer = isCollapsedCheckpointMode
    ? (Boolean(collapsedDraft.trim()) || Boolean(selectedSocraticBox)) && !isThinking
    : Boolean(collapsedDraft.trim()) && !isThinking;
  const canPinToProject = Boolean(
    selectedCourseId &&
      activeCourse?.project_state?.enabled &&
      activeCourse?.project_state?.workspace
  );

  return (
    <div className="min-h-[100dvh] lg:h-[100dvh] bg-[var(--bg-canvas)] text-[var(--ink-primary)] flex flex-col font-sans">
      <AppHeader
        health={health}
        documents={documents}
        selectedDocument={selectedDocument}
        onSelectDocument={handleSelectDocument}
        onRefreshHealth={loadHealth}
        onRefreshDocuments={loadDocuments}
        users={userProfiles}
        activeUserId={activeUserId}
        onSelectUser={handleSelectUser}
        onCreateUser={handleCreateUser}
        onDeleteUser={handleDeleteUser}
        onResetUser={handleResetUser}
        onSelectLanguage={handleSelectLanguage}
        courses={courses}
        selectedCourseId={selectedCourseId}
        onSelectCourse={(cid, prefDoc) => {
          void handleSelectCourse(cid, prefDoc);
        }}
        onOpenUploadModal={handleOpenUploadModal}
        studioTheme={studioTheme}
        onThemeChange={setStudioTheme}
        activeCourse={activeCourse}
        onSelectUnifiedSyllabus={handleSelectUnifiedSyllabus}
        onSelectCourseDoc={handleSelectCourseDoc}
        onRemoveCourseDoc={handleRemoveCourseDoc}
        outlineProps={headerOutlineProps}
        activeOmniTab={activeOmniTab}
        onOmniTabChange={syncOmniTab}
        dueFsrsCount={dueFsrsCards.length}
        isTimeTravel={Boolean(timeTravelSnapshot)}
        onExitTimeTravel={() => setTimeTravelSnapshot(null)}
        isReaderOpen={isReaderOpen}
        onToggleReader={handleToggleReader}
        depthMode={depthMode}
        onDepthModeChange={(mode) => {
          void handleChangeDepthMode(mode).catch(() => {});
        }}
        courseModeState={activeCourse?.mode_state ?? null}
        courseProjectState={activeCourse?.project_state ?? null}
        onDisciplineChange={(category) => {
          void handleChangeCourseDiscipline(category).catch(() => {});
        }}
        onToggleCourseProject={(enabled) => {
          void handleToggleCourseProject(enabled).catch(() => {});
        }}
        isProjectPanelOpen={isProjectPanelOpen}
        onToggleProjectPanel={() => setIsProjectPanelOpen((v) => !v)}
        onStartLesson={() => handleStreamLesson(undefined, "auto")}
        teachLabel={teachLabel}
        onSpawnSimulation={() => {
          void handleSpawnBoardSimulation();
        }}
        isLoadingSimulation={isLoadingSimulation}
        sectionAgenda={activeSession?.section_agenda || []}
        isLLMModalOpen={isLLMModalOpen}
        onLLMModalOpenChange={setIsLLMModalOpen}
        llmRefreshSeq={llmRefreshSeq}
      />

      <main className="relative flex-1 min-h-0 w-full flex flex-col lg:flex-row bg-[var(--surface-primary)] lg:h-[calc(100dvh-48px)]">
        {/* LEFT PANE: Adaptive Socratic Voice Stream */}
        <div
          className={`h-full min-h-0 transition-[width] duration-300 ease-out ${leftPaneWidthClass}`}
        >
          <TutorCompanion
            messages={messages}
            prerequisiteCheck={prerequisiteCheck}
            activeSession={activeSession}
            selectedSocraticBox={selectedSocraticBox}
            isThinking={isThinking}
            thinkingStatusText={streamStatusText}
            isLessonStreaming={isLessonStreaming}
            isCollapsed={isTutorCollapsed}
            isTtsEnabled={isTtsEnabled}
            onToggleTts={() => {
              const next = !isTtsEnabled;
              setIsTtsEnabled(next);
              stepper.setAutoPlay(next);
            }}
            onToggleCollapse={() => setIsTutorCollapsed((v) => !v)}
            onSendMessage={handleSendMessage}
            stepperState={stepper.stepperState}
            onAdvanceGate={stepper.advanceGate}
            anchoredBoardItem={anchoredBoardItem}
            onClearBoardAnchor={() => setComposerAnchoredItemId("")}
            onStreamLesson={() => handleStreamLesson(undefined, "auto")}
            onInterruptLesson={handleInterruptLesson}
            onPopStackFrame={handlePopStackFrame}
            onResolvePrerequisites={handleResolvePrerequisites}
            onResumeLesson={handleResumeLesson}
            onRestartLesson={() => {
              void handleRestartLesson();
            }}
            onReplayVisualAction={handleReplayVisualAction}
            onSelectTimeTravel={(snap) => setTimeTravelSnapshot(snap)}
            onFocusBoardItem={handleFocusBoardItem}
            onExportStudySheet={handleExportStudySheet}
            onAdvanceNextSubsection={(nextIdx) => {
              handleStartSubsectionLesson(nextIdx, true);
            }}
            onAdvanceNextSection={(nextSec) => {
              handleSelectSection(nextSec);
              setTimeout(() => {
                handleStreamLesson(undefined, "auto", nextSec);
              }, 0);
            }}
            selectedDocument={selectedDocument}
            selectedSection={selectedSection}
            selectedCourse={activeCourse}
            coursesCount={courses.length}
            onBackToCourseHub={() => {
              void handleSelectCourse("");
            }}
            onSelectCourse={(cid, prefDoc) => {
              void handleSelectCourse(cid, prefDoc);
            }}
            onTriggerActionChip={(chip) => {
              interactionCountInScopeRef.current += 1;
              if (chip.ui_actions && chip.ui_actions.length > 0) {
                void (async () => {
                  for (const act of chip.ui_actions || []) {
                    await uiActionBusRef.current?.dispatchLocalAction(act);
                  }
                })();
              } else if (chip.prompt) {
                void handleSendMessage(chip.prompt, "AUTO_QA");
              }
            }}
            onUserTypingBargeIn={() => {
              isChatComposingRef.current = true;
              interactionCountInScopeRef.current += 1;
              triggerHumanBargeIn("chat_typing");
            }}
            onOpenCourseUpload={handleOpenUploadModal}
            depthMode={depthMode}
            courseViewMode={courseViewMode}
            onSwitchCourseView={setCourseViewMode}
            handovers={documentDetails?.handovers || []}
            parkedSessions={
              activeCourse?.parked_sessions?.length
                ? activeCourse.parked_sessions
                : documentDetails?.parked_sessions || []
            }
            onSelectSectionFromStack={(sec) => {
              const parkedMatch = activeCourse?.parked_sessions?.find((p) => p.section === sec);
              if (parkedMatch?.file_name && parkedMatch.file_name !== selectedDocument) {
                handleSelectCourseDoc(parkedMatch.file_name);
                setTimeout(() => handleSelectSection(sec), 80);
              } else {
                handleSelectSection(sec);
              }
            }}
            dueFsrsCount={dueFsrsCards.length}
            sections={sections}
            currentSectionDetail={
              sections.find((s) => s.section.trim() === selectedSection.trim()) || null
            }
            currentBoardState={boardState}
            graphData={graphData}
            gradingResult={gradingResult}
            onOpenFsrsReview={() => {
              setQuizSubMode("fsrs");
              syncOmniTab("quiz");
            }}
            onOpenQuiz={() => {
              setQuizSubMode("quiz");
              syncOmniTab("quiz");
            }}
            onOpenSimulation={() => {
              void handleSpawnBoardSimulation();
            }}
            onClearSectionChat={handleClearSectionChat}
            onInputFocusChange={handleInputFocusChange}
            implicitObservation={isTutorCollapsed ? null : implicitObserver.activeObservation}
            onAcceptImplicitHint={implicitObserver.acceptObservation}
            onDismissImplicitHint={implicitObserver.dismissObservation}
            suppressTestIds={isTutorCollapsed}
            canPinToProject={canPinToProject}
            onPinToProjectBlock={(blk) => {
              void handlePinToProjectBlock(blk);
            }}
          />
        </div>

        {/* Hover-Revealed Center Seam Handle (Auto | Theory | Split | Board + Collapse Tutor) */}
        {!isTutorCollapsed && (
          <div className="hidden lg:flex relative w-px shrink-0 bg-[var(--border-hairline)] hover:bg-[var(--accent-ring)] items-center justify-center z-30 group/seam transition-colors">
            <div aria-hidden="true" className="absolute inset-y-0 -left-2.5 -right-2.5" />
            <div className="opacity-0 group-hover/seam:opacity-100 focus-within:opacity-100 pointer-events-none group-hover/seam:pointer-events-auto focus-within:pointer-events-auto transition-opacity duration-150 flex flex-col items-center gap-1 py-1.5 px-1 rounded-full bg-[var(--surface-elevated)] border border-[var(--border-hairline)] shadow-popover z-30">
              {isSectionStageEligible &&
                (
                  [
                    { id: "auto", label: "Auto" },
                    { id: "dialogue", label: tx("Lý", "The") },
                    { id: "split", label: "50" },
                    { id: "board", label: tx("Bảng", "Brd") },
                  ] as const
                ).map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() => setStageLock(m.id)}
                    title={tx(`Chuyển bố cục: ${m.label}`, `Stage layout: ${m.id}`)}
                    className={`w-7 py-1 rounded-full text-[10px] font-semibold transition-colors ${
                      stageLock === m.id
                        ? "bg-[var(--ink-primary)] text-[var(--surface-primary)]"
                        : "text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--surface-subtle)]"
                    }`}
                  >
                    {m.label}
                  </button>
                ))}
              {isSectionStageEligible && (
                <div aria-hidden="true" className="h-px w-4 bg-[var(--border-hairline)] my-0.5" />
              )}
              <button
                type="button"
                onClick={() => setIsTutorCollapsed(true)}
                title={tx("Thu gọn cột Gia sư", "Collapse Tutor Panel")}
                className="p-1.5 rounded-full text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--surface-subtle)] transition-colors"
              >
                <PanelLeftClose className="w-3.5 h-3.5" strokeWidth={1.75} />
              </button>
            </div>
          </div>
        )}

        {/* RIGHT WORKSPACE: Elastic Monograph Omni-Board (+ Optional Side-by-Side Reader) */}
        <div
          className={`h-full min-h-0 flex flex-col lg:flex-row min-w-0 transition-[width] duration-300 ease-out ${rightPaneWidthClass}`}
        >
          <div className={isReaderOpen ? "w-full lg:w-[54%] h-full min-h-0 min-w-0" : "w-full h-full min-h-0 min-w-0"}>
            <MainCanvas
              documentDetails={documentDetails}
              sections={sections}
              selectedSection={selectedSection}
              graphData={graphData}
              quizQuestions={quizQuestions}
              gradingResult={gradingResult}
              briefing={briefing}
              isLoadingQuiz={isLoadingQuiz}
              isLoadingBriefing={isLoadingBriefing}
              activeFeedback={activeFeedback}
              activeOmniTab={activeOmniTab}
              onOmniTabChange={(tab) => {
                const now = Date.now();
                manualTabSwitchTsRef.current = [
                  ...manualTabSwitchTsRef.current.filter((t) => now - t <= 60_000),
                  now,
                ];
                triggerHumanBargeIn("manual_tab_switch");
                syncOmniTab(tab);
                const { cpm, delta60s } = computeDraftVelocityCpm();
                if (manualTabSwitchTsRef.current.length >= 5 && delta60s <= 0 && cpm <= 15 && ambientCopilotRef.current) {
                  manualTabSwitchTsRef.current = [];
                  wsClientRef.current?.sendIdlePing(15, {
                    user_id: activeUserRef.current,
                    course_id: selectedCourseIdRef.current,
                    target_file: activeContextRef.current.file,
                    target_section: activeContextRef.current.section,
                    language: langRef.current,
                    reason: "wheel_spinning",
                    interaction_count: interactionCountInScopeRef.current,
                    draft_velocity_cpm: cpm,
                    draft_delta_60s: delta60s,
                    tab_switches_60s: 5,
                    is_chat_composing: isChatComposingRef.current,
                  });
                }
              }}
              isReaderOpen={isReaderOpen}
              onToggleReader={handleToggleReader}
              onJumpToSource={handleJumpToSource}
              boardState={boardState}
              activeBoardItemId={activeBoardItemId}
              onSelectBoardItem={setActiveBoardItemId}
              onFocusStepInComposer={(it) => {
                setActiveBoardItemId(it.id);
                setComposerAnchoredItemId(it.id);
              }}
              studioTheme={studioTheme}
              isLessonStreaming={isLessonStreaming}
              timeTravelSnapshot={timeTravelSnapshot}
              onExitTimeTravel={() => setTimeTravelSnapshot(null)}
              onAskBoardElement={handleAskBoardElement}
              onAskScratchpadInk={handleAskScratchpadInk}
              onSubmitBoardBlank={handleSubmitBoardBlank}
              onCreateStudentSheet={handleCreateStudentSheet}
              onDeleteStudentSheet={handleDeleteStudentSheet}
              onAddStudentScratchItem={handleAddStudentScratchItem}
              onDeleteStudentScratchItem={handleDeleteStudentScratchItem}
              onCheckStudentSheet={handleCheckStudentSheet}
              simulation={simulation}
              isLoadingSimulation={isLoadingSimulation}
              latestWidgetValues={
                simulation?.simulation_id ? latestWidgetState[simulation.simulation_id] : undefined
              }
              allWidgetValues={latestWidgetState}
              socraticTargetFigureId={activeSession?.target_figure_id}
              selectedSocraticBox={selectedSocraticBox}
              onSelectSection={handleSelectSection}
              onAskQuestion={(q) => handleSendMessage(q, "LOCAL_QA")}
              onAskVisualInk={handleAskVisualInk}
              onStartLesson={(step) => handleStreamLesson(step, "auto")}
              onMarkConceptsLearned={handleMarkConceptsLearned}
              onGenerateQuiz={handleGenerateQuiz}
              onSubmitQuiz={handleSubmitQuiz}
              onGenerateBriefing={handleGenerateBriefing}
              onGenerateSimulation={handleGenerateSimulation}
              onSpawnBoardSimulation={handleSpawnBoardSimulation}
              onSelectSocraticBox={setSelectedSocraticBox}
              onSimulationChange={handleSimulationChange}
              onWidgetInteraction={handleSimulationChange}
              onRecordLabObservation={handleRecordLabObservation}
              onUnfoldStepBridge={handleUnfoldStepBridge}
              onSpeakStep={handleSpeakStep}
              ambientCopilotEnabled={ambientCopilotEnabled}
              onToggleAmbientCopilot={() => setAmbientCopilotEnabled((v) => !v)}
              isAmbientChecking={isAmbientChecking}
              onScratchpadIdleWatch={handleScratchpadIdleWatch}
              onCheckpointStruggle={handleCheckpointStruggle}
              ingestionStatus={ingestionStatus}
              depthMode={depthMode}
              onDepthModeChange={(mode) => {
                void handleChangeDepthMode(mode).catch(() => {});
              }}
              courseModeState={activeCourse?.mode_state ?? null}
              courseProjectState={activeCourse?.project_state ?? null}
              disciplineCategory={effectiveTelemetryDiscipline}
              isProjectPanelOpen={isProjectPanelOpen}
              onCloseProjectPanel={() => setIsProjectPanelOpen(false)}
              onRefreshProjectSuggestions={(refresh) =>
                handleRefreshProjectSuggestions(undefined, refresh)
              }
              onSelectCourseProject={(payload) =>
                handleSelectCourseProject(payload)
              }
              onToggleCourseProject={(enabled) =>
                handleToggleCourseProject(enabled)
              }
              isUpdatingProject={isUpdatingProject}
              activeSession={activeSession}
              activeSubsectionIdx={activeSubsectionIdx}
              completedSubKeys={completedSubKeys}
              onSelectSubsection={handleSelectSubsection}
              onStartSubsectionLesson={(subIdx, preserveBoard) =>
                handleStartSubsectionLesson(subIdx, preserveBoard)
              }
              onStartSubsectionInSection={(sec, subIdx) =>
                handleStartSubsectionLesson(subIdx, false, sec)
              }
              onPrioritizeSection={handlePrioritizeSection}
              dueFsrsCards={dueFsrsCards}
              dueFsrsCount={dueFsrsCards.length}
              quizSubMode={quizSubMode}
              onQuizSubModeChange={setQuizSubMode}
              onSubmitFsrsReview={handleSubmitFsrsReview}
              onRefreshFsrs={() => {
                void loadDueFsrs(activeUserRef.current, selectedDocument, selectedCourseId);
              }}
              courses={courses}
              selectedCourseId={selectedCourseId}
              selectedDocument={selectedDocument}
              onOpenCourse={(cid, prefDoc) => {
                void handleSelectCourse(cid, prefDoc);
              }}
              onBackToCourseHub={() => {
                void handleSelectCourse("");
              }}
              onOpenCourseUpload={handleOpenUploadModal}
              onRenameCourse={handleRenameCourse}
              onDeleteCourse={handleDeleteCourse}
              onSelectUnifiedSyllabus={handleSelectUnifiedSyllabus}
              onSelectCourseDoc={handleSelectCourseDoc}
              onRemoveCourseDoc={handleRemoveCourseDoc}
              onOpenCourseFsrs={(cid) => {
                void handleSelectCourse(cid).then(() => {
                  setQuizSubMode("fsrs");
                  syncOmniTab("quiz");
                });
              }}
              stageLock={stageLock}
              onStageLockChange={setStageLock}
              sectionAgenda={activeSession?.section_agenda || []}
              stepperState={stepper.stepperState}
              onAdvanceGate={stepper.advanceGate}
              onToggleAutoPlay={stepper.toggleAutoPlay}
              onToggleStepperPlay={stepper.togglePlay}
              onStepPrev={stepper.stepPrev}
              onStepNext={stepper.stepNext}
              onSetStepperSpeed={stepper.setSpeed}
              onShowAllSteps={stepper.showAllNow}
              onBoardHoverFreeze={(hovering) =>
                hovering ? stepper.freeze("hover") : stepper.unfreeze("hover")
              }
              onQuickAskOnBoard={(q, focusedId) => {
                const targetId = focusedId || activeBoardItemId;
                void handleSendMessage(
                  q,
                  "LOCAL_QA",
                  targetId ? { focusedElementId: targetId } : undefined
                );
              }}
              onQuickInputFocusChange={handleInputFocusChange}
              onBoardTelemetryChange={workspaceTelemetry.reportBoardTelemetry}
              onGraphTelemetryChange={workspaceTelemetry.reportGraphTelemetry}
              onQuizTelemetryChange={workspaceTelemetry.reportQuizTelemetry}
              onMisconceptionNodeClick={(payload) => {
                implicitObserver.reportMisconceptionNodeClick({
                  nodeId: payload.nodeId,
                  nodeLabel: payload.nodeLabel,
                  hasMisconception: payload.hasMisconception,
                  misconceptionDetail: payload.misconceptionDetail,
                });
              }}
              onQuizHesitation={(payload) => {
                implicitObserver.reportQuizHesitation({
                  documentName: selectedDocument,
                  sectionName: selectedSection,
                  questionIdx: payload.questionIdx,
                  questionText: payload.questionText,
                  conceptId: payload.conceptId,
                  questionFlips: payload.questionFlips,
                  totalChanges: payload.totalChanges,
                });
              }}
              selectedGraphNodeId={selectedGraphNodeId}
              onSelectedGraphNodeChange={setSelectedGraphNodeId}
              graphScope={graphScope}
              onGraphScopeChange={setGraphScope}
              quizAnswers={quizAnswers}
              onQuizAnswersChange={setQuizAnswers}
              currentQuestionIdx={currentQuizQuestionIdx}
              onCurrentQuestionIdxChange={setCurrentQuizQuestionIdx}
              quizQuestionFocusSeq={quizQuestionFocusSeq}
              revealedFsrsConceptId={revealedFsrsConceptId}
              onRevealedFsrsConceptChange={setRevealedFsrsConceptId}
              courseSearchQuery={courseSearchQuery}
              onCourseSearchQueryChange={setCourseSearchQuery}
              hubViewMode={hubViewMode}
              onHubViewModeChange={setHubViewMode}
              onOpenCourseProject={(cid, initTopicPicker) => {
                void (async () => {
                  await handleSelectCourse(cid, undefined, "project");
                  if (initTopicPicker) {
                    setIsProjectPanelOpen(true);
                  }
                })();
              }}
              onToggleCourseProjectForCourse={async (cid, enabled) => {
                const updatedPs = await toggleCourseProject(cid, {
                  enabled,
                  user_id: activeUserRef.current,
                  language: langRef.current,
                });
                handleMergeCourseStage2State(cid, undefined, updatedPs);
              }}
              onExportCourseProject={async (cid) => {
                try {
                  const res = await exportProjectPortfolioApi(cid, activeUserRef.current, langRef.current);
                  const md = res.markdown || "";
                  if (!md) return;
                  const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement("a");
                  a.href = url;
                  a.download = res.filename || `project_${cid}.md`;
                  document.body.appendChild(a);
                  a.click();
                  document.body.removeChild(a);
                  URL.revokeObjectURL(url);
                } catch (err) {
                  console.warn("Hub project export failed:", err);
                }
              }}
              boardDrawingMode={boardDrawingMode}
              onBoardDrawingModeChange={setBoardDrawingMode}
              boardSyncSeq={boardSyncSeq}
              inkCommand={inkCommand}
              simParamSyncRequest={simParamSyncRequest}
              activeProjectMilestoneId={activeProjectMilestoneId}
              onSelectProjectMilestone={setActiveProjectMilestoneId}
              highlightedProjectCriterion={highlightedProjectCriterion}
              onClearHighlightedProjectCriterion={() => setHighlightedProjectCriterion(null)}
              onOpenProjectPanel={() => setIsProjectPanelOpen(true)}
              onOpenProjectStudioTab={(milestoneId) => {
                if (milestoneId) setActiveProjectMilestoneId(milestoneId);
                syncOmniTab("project");
              }}
              onSyncProjectStudio={handleSyncProjectStudio}
              onSaveProjectDraft={handleSaveProjectDraft}
              onSubmitProjectDeliverable={handleSubmitProjectDeliverable}
              onRemoveProjectBuildingBlock={handleRemoveProjectBuildingBlock}
              onExportProjectPortfolio={handleExportProjectPortfolio}
              onJumpToChapterFromProject={handleJumpFromProjectToChapter}
              onProjectStudioTelemetryChange={setProjectPanelTelemetry}
              onProjectDraftDirtyChange={(deliverableId, draftContent) => {
                if (draftContent === null) {
                  delete projectDirtyDraftsRef.current[deliverableId];
                  const sepIdx = deliverableId.indexOf("::");
                  if (sepIdx !== -1) {
                    delete projectDirtyDraftsRef.current[deliverableId.slice(sepIdx + 2)];
                  }
                } else {
                  projectDirtyDraftsRef.current[deliverableId] = draftContent;
                  interactionCountInScopeRef.current += 1;
                  draftEditLogRef.current.push({ ts: Date.now(), chars: draftContent.length });
                  if (draftEditLogRef.current.length > 30) {
                    draftEditLogRef.current = draftEditLogRef.current.slice(-30);
                  }
                  triggerHumanBargeIn("project_draft_typing");
                }
              }}
              onPinToProjectBlock={
                canPinToProject
                  ? (blk) => {
                      void handlePinToProjectBlock(blk);
                    }
                  : undefined
              }
            />
          </div>

          {isReaderOpen && (
            <>
              <div aria-hidden="true" className="hidden lg:block w-px shrink-0 bg-[#E2E7F0]" />
              <div className="w-full lg:w-[46%] h-full min-h-0 min-w-0">
                <React.Suspense
                  fallback={
                    <div className="h-full bg-white flex items-center justify-center text-xs text-[#4B5565]">
                      {tx("Đang mở Ngăn Giáo Trình...", "Opening Textbook Drawer...")}
                    </div>
                  }
                >
                  <StudentReferenceReader
                    documentName={documentDetails?.file_name || selectedDocument}
                    displayTitle={activeCourse?.title || undefined}
                    sections={sections}
                    activeTeacherSection={selectedSection}
                    latestTeacherLoc={latestTeacherLoc}
                    activeBoardItem={(() => {
                      if (!activeBoardItemId) return null;
                      for (const sh of boardState.sheets || []) {
                        const found = sh.items.find((it) => it.id === activeBoardItemId);
                        if (found) return found;
                      }
                      return null;
                    })()}
                    jumpRequest={readerJumpRequest}
                    onClose={() => {
                      setIsReaderOpen(false);
                      setIsTutorCollapsed(false);
                    }}
                    onPinExcerptToBoard={handlePinExcerptFromReader}
                    onPinPdfCropToBoard={handlePinPdfCropFromReader}
                    onPinFigureToBoard={handlePinFigureFromReader}
                    canPinToProject={canPinToProject}
                    onPinToProjectBlock={(blk) => {
                      void handlePinToProjectBlock(blk);
                    }}
                    onMarkConceptsLearned={handleMarkConceptsLearned}
                    onMagicAction={handleReaderMagicAction}
                    onReaderTelemetryChange={workspaceTelemetry.reportReaderTelemetry}
                    onReaderDwellUpdate={(payload) => {
                      const entities = new Set(
                        [...payload.mainEntities, ...payload.anchorNodes]
                          .map((item) => item.trim().toLowerCase())
                          .filter(Boolean)
                      );
                      const hasGraphNeed = (graphData?.nodes || []).some((node) => {
                        const match =
                          entities.has(node.id.toLowerCase()) ||
                          entities.has((node.canonical_name || "").toLowerCase()) ||
                          entities.has((node.label || "").toLowerCase());
                        return match && (Boolean(node.has_misconception) || !node.learned);
                      });
                      implicitObserver.reportPageDwell({
                        documentName: payload.documentName,
                        mode: payload.mode,
                        pageNumber: payload.pageNumber,
                        sectionName: payload.sectionName,
                        dwellSeconds: payload.dwellSeconds,
                        isOpen: true,
                        isVisible: payload.isVisible,
                        isEligible: payload.isEligible || hasGraphNeed,
                      });
                    }}
                  />
                </React.Suspense>
              </div>
            </>
          )}
        </div>
      </main>

      {/* Centered Floating Omni-Composer & Expand Pill when Tutor column is collapsed */}
      {isTutorCollapsed && (
        <div className="fixed bottom-4 left-1/2 -translate-x-1/2 z-40 w-[min(640px,calc(100vw-2rem))] space-y-2">
          <ImplicitHintBanner
            compact
            observation={implicitObserver.activeObservation}
            language={lang}
            onAskLemma={implicitObserver.acceptObservation}
            onDismiss={implicitObserver.dismissObservation}
          />
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!canSubmitCollapsedComposer) return;
              if (isCollapsedCheckpointMode) {
                handleResumeLesson("answer", collapsedDraft.trim());
              } else if (anchoredBoardItem) {
                void handleSendMessage(collapsedDraft.trim(), "LOCAL_QA", {
                  focusedElementId: anchoredBoardItem.id,
                });
                setComposerAnchoredItemId("");
              } else {
                void handleSendMessage(collapsedDraft.trim(), "AUTO_QA");
              }
              setCollapsedDraft("");
              handleInputFocusChange(false, false);
            }}
            className="w-full rounded-2xl backdrop-blur-md bg-[var(--surface-elevated)]/95 border border-[var(--border-strong)] shadow-popover px-2.5 py-2 flex items-center gap-2"
          >
          <button
            type="button"
            onClick={() => setIsTutorCollapsed(false)}
            title={tx("Mở lại cột Gia sư Lemma", "Expand Lemma Tutor Panel")}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl bg-[var(--surface-subtle)] hover:bg-[var(--accent-soft)] text-xs font-semibold text-[var(--ink-primary)] hover:text-[var(--accent-ink)] shrink-0 transition-colors"
          >
            <PanelLeftOpen className="w-3.5 h-3.5" strokeWidth={1.75} />
            <LemmaAvatar size="xs" shape="circle" />
            <span>Lemma</span>
          </button>

          {isCollapsedCheckpointMode && activeSession ? (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-ink)] text-[11px] font-mono font-semibold shrink-0 tabular-nums">
              {selectedSocraticBox && <CheckCircle2 className="w-3 h-3 text-emerald-600" strokeWidth={2} />}
              <span>Ckpt {activeSession.current_step_idx}/{activeSession.total_steps}</span>
            </span>
          ) : anchoredBoardItem ? (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-ink)] text-[11px] font-mono font-semibold shrink-0 tabular-nums">
              <Target className="w-3 h-3" strokeWidth={1.75} />
              <span>
                {anchoredBoardItem.step_no
                  ? `↗ ${tx("Bước", "Step")} #${anchoredBoardItem.step_no}`
                  : `↗ #${anchoredBoardItem.id}`}
              </span>
              <button
                type="button"
                aria-label={tx("Bỏ neo bước này", "Clear step anchor")}
                onClick={() => setComposerAnchoredItemId("")}
                className="p-0.5 rounded-full hover:bg-[var(--accent-ink)] hover:text-white"
              >
                <X className="w-2.5 h-2.5" strokeWidth={2} />
              </button>
            </span>
          ) : null}

          <input
            id="tutor-chat-input"
            data-testid="tutor-chat-input"
            name="tutor_query"
            aria-label={tx("Nhập câu hỏi cho Gia sư", "Ask the Tutor")}
            type="text"
            value={collapsedDraft}
            onFocus={() => handleInputFocusChange(true, Boolean(collapsedDraft.trim()))}
            onBlur={() => handleInputFocusChange(false, Boolean(collapsedDraft.trim()))}
            onChange={(e) => {
              setCollapsedDraft(e.target.value);
              handleInputFocusChange(true, Boolean(e.target.value.trim()));
            }}
            placeholder={
              isCollapsedCheckpointMode
                ? tx("Trả lời checkpoint hoặc hỏi tiếp...", "Answer checkpoint or ask a follow-up...")
                : tx("Hỏi Gia sư ngay trên bảng rộng...", "Ask the Tutor while studying full-board...")
            }
            className="flex-1 min-w-0 bg-transparent px-2 py-1 text-xs text-[var(--ink-primary)] placeholder-[var(--ink-muted)] focus:outline-none"
          />

          <button
            type="submit"
            data-testid="tutor-send-btn"
            disabled={!canSubmitCollapsedComposer}
            aria-label={tx("Gửi tin nhắn", "Send message")}
            className="p-2 rounded-xl bg-[var(--accent-ink)] text-white disabled:opacity-30 disabled:cursor-not-allowed shrink-0 transition-opacity hover:opacity-90"
          >
            <Send className="w-3.5 h-3.5" strokeWidth={1.75} />
          </button>
        </form>
        </div>
      )}

      {uploadModalState.isOpen && (
        <CourseUploadModal
          isOpen={uploadModalState.isOpen}
          onClose={() => setUploadModalState((prev) => ({ ...prev, isOpen: false }))}
          courses={courses}
          activeUserId={activeUserId}
          initialMode={uploadModalState.mode}
          initialCourseId={uploadModalState.courseId}
          onModeOrProjectUpdated={handleMergeCourseStage2State}
          onCompleted={async (result) => {
            await loadDocuments();
            if (result.courseId) {
              await loadCourses(activeUserId);
              handleMergeCourseStage2State(
                result.courseId,
                result.courseMode,
                result.projectState
              );
              if (selectedCourseIdRef.current) {
                await handleSelectCourse(
                  result.courseId,
                  result.firstDocId ? `course::${result.courseId}` : undefined
                );
              }
            }
            setActiveFeedback(
              result.uploadedCount === 0
                ? langRef.current === "en"
                  ? "Created empty course workspace."
                  : "Đã tạo Workspace môn học trống."
                : langRef.current === "en"
                  ? `Uploaded ${result.uploadedCount} file(s) into workspace.`
                  : `Đã nạp ${result.uploadedCount} tài liệu vào môn học.`
            );
            setTimeout(() => setActiveFeedback(null), 3500);
          }}
        />
      )}

      <UIActionUndoBar
        entry={uiActionBus.latestUndoEntry}
        undoCount={uiActionBus.undoCount}
        language={lang}
        isContinuationActive={isContinuationActive}
        onStopContinuation={() => triggerHumanBargeIn("stop_button")}
        onUndo={uiActionBus.undoLatest}
        onDismiss={uiActionBus.dismissUndo}
      />

      <UIActionConfirmModal
        pending={uiActionBus.activePendingConfirmation}
        pendingCount={uiActionBus.pendingCount}
        language={lang}
        onApprove={uiActionBus.approvePendingConfirmation}
        onCancel={uiActionBus.cancelPendingConfirmation}
      />
    </div>
  );
};

export default App;
