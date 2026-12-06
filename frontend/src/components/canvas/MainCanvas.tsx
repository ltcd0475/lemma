import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  Brain,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  Eye,
  FileText,
  HelpCircle,
  History,
  Lightbulb,
  Network,
  Plus,
  RefreshCw,
  Sparkles,
  Target,
} from "lucide-react";
import type {
  ActiveLessonSession,
  BoardActionItem,
  BoardSnapshotData,
  BoardStateData,
  BoardTelemetry,
  CourseModeState,
  CourseProjectState,
  CurriculumStepItem,
  DepthMode,
  DisciplineCategory,
  DocumentDetails,
  FsrsDueCardItem,
  GradingResultData,
  GraphNodeItem,
  GraphTelemetry,
  IngestionStatusData,
  InteractiveSimulationData,
  KnowledgeGraphData,
  OmniBoardTab,
  ProjectSelectionMode,
  ProjectStudioTelemetry,
  ProjectStudioWorkspace,
  ProjectSubmissionRevision,
  DeliverableCitation,
  QuizQuestionItem,
  QuizTelemetry,
  SectionAgendaItem,
  SectionDetail,
  SourceBriefingData,
  StageLockMode,
  StudioTheme,
} from "../../types";
import type { GuidedStepperState } from "../../hooks/useGuidedStepper";
import { FormattedContent } from "../common/FormattedContent";
import { ChalkboardScratchpad } from "./ChalkboardScratchpad";
import { CourseProjectPanel } from "./CourseProjectPanel";
import {
  ProjectStudioPanel,
  type HighlightedProjectCriterionState,
  type ProjectChapterJumpTarget,
} from "./ProjectStudioPanel";
import { resolveAssetUrl } from "../../services/api";
import { useI18n, hasVietnameseDiacritics } from "../../i18n";
import { truncateTelemetryText } from "../../utils/workspaceTelemetry";
import {
  resolveEffectiveDisciplineCategory,
  type PinToProjectBlockInput,
} from "../../utils/stage2CourseState";

const SimulationSandbox = React.lazy(() =>
  import("./SimulationSandbox").then((m) => ({ default: m.SimulationSandbox }))
);

export type { OmniBoardTab };

import { CourseHubGrid } from "./CourseHubGrid";
import type { SimulationParamSyncRequest } from "./SimulationSandbox";

interface MainCanvasProps {
  documentDetails: DocumentDetails | null;
  sections: SectionDetail[];
  selectedSection: string;
  graphData: KnowledgeGraphData | null;
  quizQuestions: QuizQuestionItem[];
  gradingResult: GradingResultData | null;
  briefing: SourceBriefingData | null;
  isLoadingQuiz: boolean;
  isLoadingBriefing: boolean;
  activeFeedback?: string | null;
  activeOmniTab: OmniBoardTab;
  onOmniTabChange: (tab: OmniBoardTab) => void;
  isReaderOpen: boolean;
  onToggleReader: () => void;
  onJumpToSource: (opts: { section?: string; pageNumber?: number; sourceFile?: string }) => void;
  boardState: BoardStateData;
  activeBoardItemId?: string;
  onSelectBoardItem?: (itemId: string) => void;
  isLessonStreaming: boolean;
  timeTravelSnapshot: BoardSnapshotData | null;
  onExitTimeTravel: () => void;
  onAskBoardElement: (item: BoardActionItem, customQuestion?: string) => void;
  onAskScratchpadInk: (annotatedImageB64: string) => void;
  onSubmitBoardBlank: (answer: string, item?: BoardActionItem) => void;
  onCreateStudentSheet?: () => void;
  onDeleteStudentSheet?: (sheetId: string) => void;
  onAddStudentScratchItem?: (rawInput: string) => void;
  onDeleteStudentScratchItem?: (sheetId: string, itemId: string) => void;
  onCheckStudentSheet?: (annotatedImageB64?: string) => void;
  simulation: InteractiveSimulationData | null;
  isLoadingSimulation: boolean;
  latestWidgetValues?: Record<string, unknown>;
  allWidgetValues?: Record<string, Record<string, unknown>>;
  socraticTargetFigureId?: string;
  selectedSocraticBox: number[] | null;
  onSelectSocraticBox: (box: number[]) => void;
  onAskVisualInk: (annotatedImageB64: string, figureId: string) => void;
  onGenerateSimulation: () => void;
  onSpawnBoardSimulation?: (focus?: string, afterItemId?: string) => void;
  onSimulationChange: (widgetId: string, values: Record<string, unknown>) => void;
  onRecordLabObservation?: (
    simTitle: string,
    values: Record<string, unknown>,
    afterItemId?: string
  ) => void;
  onUnfoldStepBridge?: (fromItem: BoardActionItem, toItem: BoardActionItem) => void;
  onSpeakStep?: (item: BoardActionItem) => void;
  ambientCopilotEnabled?: boolean;
  onToggleAmbientCopilot?: () => void;
  isAmbientChecking?: boolean;
  onScratchpadIdleWatch?: (sheetId: string, inkSnapshotB64?: string) => void;
  onCheckpointStruggle?: (blankId: string) => void;
  onSelectSection: (section: string) => void;
  onAskQuestion: (query: string) => void;
  onStartLesson: (stepData?: CurriculumStepItem) => void;
  onMarkConceptsLearned: (conceptIds: string[]) => Promise<void> | void;
  onGenerateQuiz: () => void;
  onSubmitQuiz: (answers: Record<string, number>) => void;
  onGenerateBriefing: () => void;
  onWidgetInteraction: (widgetId: string, values: Record<string, unknown>) => void;
  ingestionStatus?: IngestionStatusData | null;
  depthMode?: DepthMode;
  onDepthModeChange?: (mode: DepthMode) => void;
  courseModeState?: CourseModeState | null;
  courseProjectState?: CourseProjectState | null;
  disciplineCategory?: DisciplineCategory | null;
  isProjectPanelOpen?: boolean;
  onCloseProjectPanel?: () => void;
  onRefreshProjectSuggestions?: (refresh?: boolean) => Promise<void> | void;
  onSelectCourseProject?: (payload: {
    selection_mode: ProjectSelectionMode;
    suggestion_id?: string;
    custom_title?: string;
    custom_summary?: string;
  }) => Promise<void> | void;
  onToggleCourseProject?: (enabled: boolean) => Promise<void> | void;
  isUpdatingProject?: boolean;
  activeSession?: ActiveLessonSession | null;
  courses?: import("../../types").CourseWorkspaceItem[];
  selectedCourseId?: string;
  selectedDocument?: string;
  onOpenCourse?: (courseId: string, preferredDocId?: string) => void;
  onBackToCourseHub?: () => void;
  onOpenCourseUpload?: (mode: "create_course" | "add_to_course", courseId?: string) => void;
  onRenameCourse?: (courseId: string, newTitle: string) => Promise<void> | void;
  onDeleteCourse?: (courseId: string) => Promise<void> | void;
  onSelectUnifiedSyllabus?: () => void;
  onSelectCourseDoc?: (docId: string) => void;
  onRemoveCourseDoc?: (docId: string) => Promise<void> | void;
  onOpenCourseFsrs?: (courseId: string) => void;
  activeSubsectionIdx?: number;
  completedSubKeys?: string[];
  onSelectSubsection?: (section: string, subIdx: number) => void;
  onStartSubsectionLesson?: (subIdx: number, preserveBoard: boolean) => void;
  onStartSubsectionInSection?: (section: string, subIdx: number) => void;
  onPrioritizeSection?: (section: string) => void;
  dueFsrsCards?: FsrsDueCardItem[];
  dueFsrsCount?: number;
  quizSubMode?: "quiz" | "fsrs";
  onQuizSubModeChange?: (mode: "quiz" | "fsrs") => void;
  onSubmitFsrsReview?: (
    conceptId: string,
    rating: 1 | 2 | 3 | 4
  ) => Promise<{ boosted_prerequisites?: string[] } | void>;
  onRefreshFsrs?: () => void;
  stageLock?: StageLockMode;
  onStageLockChange?: (mode: StageLockMode) => void;
  sectionAgenda?: SectionAgendaItem[];
  stepperState?: GuidedStepperState;
  onAdvanceGate?: () => void;
  onToggleAutoPlay?: () => void;
  onToggleStepperPlay?: () => void;
  onStepPrev?: () => void;
  onStepNext?: () => void;
  onSetStepperSpeed?: (speed: 1 | 1.5) => void;
  onShowAllSteps?: () => void;
  onBoardHoverFreeze?: (hovering: boolean) => void;
  onQuickAskOnBoard?: (query: string, focusedItemId?: string) => void;
  onQuickInputFocusChange?: (focused: boolean, hasDraft: boolean) => void;
  onFocusStepInComposer?: (item: BoardActionItem) => void;
  studioTheme?: StudioTheme;
  onBoardTelemetryChange?: (board: BoardTelemetry) => void;
  onGraphTelemetryChange?: (graph: GraphTelemetry) => void;
  onQuizTelemetryChange?: (quiz: Partial<QuizTelemetry>) => void;
  onMisconceptionNodeClick?: (payload: {
    nodeId: string;
    nodeLabel: string;
    hasMisconception: boolean;
    misconceptionDetail: string;
  }) => void;
  onQuizHesitation?: (payload: {
    questionIdx: number;
    questionText: string;
    conceptId: string;
    questionFlips: number;
    totalChanges: number;
  }) => void;
  selectedGraphNodeId?: string;
  onSelectedGraphNodeChange?: (nodeId: string) => void;
  graphScope?: "section" | "all";
  onGraphScopeChange?: (scope: "section" | "all") => void;
  quizAnswers?: Record<string, number>;
  onQuizAnswersChange?: (answers: Record<string, number>) => void;
  currentQuestionIdx?: number;
  onCurrentQuestionIdxChange?: (idx: number) => void;
  quizQuestionFocusSeq?: number;
  revealedFsrsConceptId?: string | null;
  onRevealedFsrsConceptChange?: (conceptId: string | null) => void;
  courseSearchQuery?: string;
  onCourseSearchQueryChange?: (query: string) => void;
  hubViewMode?: "courses" | "projects";
  onHubViewModeChange?: (mode: "courses" | "projects") => void;
  onOpenCourseProject?: (courseId: string, initTopicPicker?: boolean) => void;
  onToggleCourseProjectForCourse?: (courseId: string, enabled: boolean) => Promise<void> | void;
  onExportCourseProject?: (courseId: string) => Promise<void> | void;
  boardDrawingMode?: boolean;
  onBoardDrawingModeChange?: (enabled: boolean) => void;
  boardSyncSeq?: number;
  inkCommand?: {
    seq: number;
    op: "clear";
    sheetId?: string;
    clearedBySheet?: Record<string, number>;
  } | null;
  simParamSyncRequest?: SimulationParamSyncRequest | null;
  projectWorkspaceOverride?: ProjectStudioWorkspace | null;
  activeProjectMilestoneId?: string;
  onSelectProjectMilestone?: (milestoneId: string) => void;
  highlightedProjectCriterion?: HighlightedProjectCriterionState | null;
  onClearHighlightedProjectCriterion?: () => void;
  onOpenProjectPanel?: () => void;
  onOpenProjectStudioTab?: (milestoneId?: string) => void;
  onSyncProjectStudio?: () => Promise<void> | void;
  onSaveProjectDraft?: (
    milestoneId: string,
    deliverableId: string,
    draftContent: string,
    citations: DeliverableCitation[],
    opts?: { flush?: boolean; courseId?: string; projectId?: string }
  ) => Promise<void> | void;
  onSubmitProjectDeliverable?: (
    milestoneId: string,
    deliverableId: string,
    draftContent: string,
    citations: DeliverableCitation[]
  ) => Promise<ProjectSubmissionRevision | null | void> | void;
  onRemoveProjectBuildingBlock?: (blockId: string) => Promise<void> | void;
  onExportProjectPortfolio?: () => Promise<void> | void;
  onJumpToChapterFromProject?: (target: ProjectChapterJumpTarget) => void;
  onProjectStudioTelemetryChange?: (telemetry: ProjectStudioTelemetry | null) => void;
  onProjectDraftDirtyChange?: (deliverableId: string, draftContent: string | null) => void;
  onPinToProjectBlock?: (block: PinToProjectBlockInput) => void;
}

export const MainCanvas: React.FC<MainCanvasProps> = ({
  documentDetails,
  sections,
  selectedSection,
  graphData,
  quizQuestions,
  gradingResult,
  briefing,
  isLoadingQuiz,
  isLoadingBriefing,
  activeFeedback,
  activeOmniTab,
  onOmniTabChange,
  isReaderOpen,
  onToggleReader,
  onJumpToSource,
  boardState,
  activeBoardItemId = "",
  onSelectBoardItem,
  isLessonStreaming,
  timeTravelSnapshot,
  onExitTimeTravel,
  onAskBoardElement,
  onAskScratchpadInk,
  onSubmitBoardBlank,
  onCreateStudentSheet,
  onDeleteStudentSheet,
  onAddStudentScratchItem,
  onDeleteStudentScratchItem,
  onCheckStudentSheet,
  simulation,
  isLoadingSimulation,
  latestWidgetValues,
  allWidgetValues = {},
  socraticTargetFigureId,
  selectedSocraticBox,
  onSelectSocraticBox,
  onAskVisualInk,
  onGenerateSimulation,
  onSpawnBoardSimulation,
  onSimulationChange,
  onRecordLabObservation,
  onUnfoldStepBridge,
  onSpeakStep,
  ambientCopilotEnabled = true,
  onToggleAmbientCopilot,
  isAmbientChecking = false,
  onScratchpadIdleWatch,
  onCheckpointStruggle,
  onSelectSection,
  onAskQuestion,
  onStartLesson,
  onMarkConceptsLearned,
  onGenerateQuiz,
  onSubmitQuiz,
  onGenerateBriefing,
  onWidgetInteraction,
  ingestionStatus = null,
  depthMode = "deep",
  onDepthModeChange,
  courseModeState = null,
  courseProjectState = null,
  disciplineCategory = null,
  isProjectPanelOpen = false,
  onCloseProjectPanel,
  onRefreshProjectSuggestions,
  onSelectCourseProject,
  onToggleCourseProject,
  isUpdatingProject = false,
  activeSession = null,
  courses = [],
  selectedCourseId = "",
  selectedDocument = "",
  onOpenCourse,
  onBackToCourseHub,
  onOpenCourseUpload,
  onRenameCourse,
  onDeleteCourse,
  onSelectUnifiedSyllabus,
  onSelectCourseDoc,
  onRemoveCourseDoc,
  onOpenCourseFsrs,
  activeSubsectionIdx = 0,
  completedSubKeys = [],
  onSelectSubsection,
  onStartSubsectionLesson,
  onStartSubsectionInSection,
  onPrioritizeSection,
  dueFsrsCards = [],
  dueFsrsCount,
  quizSubMode,
  onQuizSubModeChange,
  onSubmitFsrsReview,
  onRefreshFsrs,
  stageLock = "auto",
  onStageLockChange,
  sectionAgenda = [],
  stepperState,
  onAdvanceGate,
  onToggleAutoPlay,
  onToggleStepperPlay,
  onStepPrev,
  onStepNext,
  onSetStepperSpeed,
  onShowAllSteps,
  onBoardHoverFreeze,
  onQuickAskOnBoard,
  onQuickInputFocusChange,
  onFocusStepInComposer,
  studioTheme = "swiss",
  onBoardTelemetryChange,
  onGraphTelemetryChange,
  onQuizTelemetryChange,
  onMisconceptionNodeClick,
  onQuizHesitation,
  selectedGraphNodeId: controlledSelectedNodeId,
  onSelectedGraphNodeChange,
  graphScope: controlledGraphScope,
  onGraphScopeChange,
  quizAnswers: controlledQuizAnswers,
  onQuizAnswersChange,
  currentQuestionIdx: controlledCurrentQuestionIdx,
  onCurrentQuestionIdxChange,
  quizQuestionFocusSeq = 0,
  revealedFsrsConceptId: controlledRevealedFsrsConceptId,
  onRevealedFsrsConceptChange,
  courseSearchQuery,
  onCourseSearchQueryChange,
  hubViewMode,
  onHubViewModeChange,
  onOpenCourseProject,
  onToggleCourseProjectForCourse,
  onExportCourseProject,
  boardDrawingMode,
  onBoardDrawingModeChange,
  boardSyncSeq = 0,
  inkCommand = null,
  simParamSyncRequest = null,
  projectWorkspaceOverride = null,
  activeProjectMilestoneId = "",
  onSelectProjectMilestone,
  highlightedProjectCriterion = null,
  onClearHighlightedProjectCriterion,
  onOpenProjectPanel,
  onOpenProjectStudioTab,
  onSyncProjectStudio,
  onSaveProjectDraft,
  onSubmitProjectDeliverable,
  onRemoveProjectBuildingBlock,
  onExportProjectPortfolio,
  onJumpToChapterFromProject,
  onProjectStudioTelemetryChange,
  onProjectDraftDirtyChange,
  onPinToProjectBlock,
}) => {
  const { lang, tx, resolveConceptLabel, resolveBeatTitle } = useI18n();
  void selectedDocument;
  void onStartSubsectionLesson;
  const [localSelectedNodeId, setLocalSelectedNodeId] = useState<string>("");
  const selectedNodeId = controlledSelectedNodeId ?? localSelectedNodeId;
  const setSelectedNodeId = (id: string) => {
    setLocalSelectedNodeId(id);
    onSelectedGraphNodeChange?.(id);
  };
  const [quizAnswersState, setQuizAnswersState] = useState<{
    forQuestions: QuizQuestionItem[];
    answers: Record<string, number>;
  }>({ forQuestions: quizQuestions, answers: {} });
  const localQuizAnswers = useMemo(
    () => (quizAnswersState.forQuestions === quizQuestions ? quizAnswersState.answers : {}),
    [quizAnswersState, quizQuestions]
  );
  const quizAnswers = controlledQuizAnswers ?? localQuizAnswers;
  const [quizTracker, setQuizTracker] = useState<{
    forQuestions: QuizQuestionItem[];
    currentIdx: number;
    answerChanges: number;
  }>({ forQuestions: quizQuestions, currentIdx: 0, answerChanges: 0 });
  const perQuestionChangesRef = useRef<{
    forQuestions: QuizQuestionItem[];
    counts: Record<string, number>;
  }>({ forQuestions: quizQuestions, counts: {} });
  const localCurrentQuestionIdx =
    quizTracker.forQuestions === quizQuestions ? quizTracker.currentIdx : 0;
  const currentQuestionIdx = controlledCurrentQuestionIdx ?? localCurrentQuestionIdx;
  const answerChangeCount =
    quizTracker.forQuestions === quizQuestions ? quizTracker.answerChanges : 0;
  const [localQuizSubMode, setLocalQuizSubMode] = useState<"quiz" | "fsrs">("quiz");
  const [localRevealedFsrsConceptId, setLocalRevealedFsrsConceptId] = useState<string | null>(null);
  const revealedFsrsConceptId =
    controlledRevealedFsrsConceptId !== undefined
      ? controlledRevealedFsrsConceptId
      : localRevealedFsrsConceptId;
  const setRevealedFsrsConceptId = (id: string | null) => {
    setLocalRevealedFsrsConceptId(id);
    onRevealedFsrsConceptChange?.(id);
  };
  const [isSubmittingFsrs, setIsSubmittingFsrs] = useState(false);
  const [fsrsFeedbackNotice, setFsrsFeedbackNotice] = useState<string | null>(null);
  const [hoveredSegIdx, setHoveredSegIdx] = useState<number | null>(null);
  const [localGraphScope, setLocalGraphScope] = useState<"section" | "all">("section");
  const graphScope = controlledGraphScope ?? localGraphScope;
  const setGraphScope = (scope: "section" | "all") => {
    setLocalGraphScope(scope);
    onGraphScopeChange?.(scope);
  };

  // Keep unused-prop compatibility while controls live cleanly in the 48px Whisper Header
  void isReaderOpen;
  void onToggleReader;
  void ingestionStatus;
  void onSelectSection;
  void onStartSubsectionInSection;
  void onPrioritizeSection;
  void stageLock;
  void onStageLockChange;
  void sectionAgenda;
  void onBackToCourseHub;
  void onSelectUnifiedSyllabus;
  void onSelectCourseDoc;
  void onRemoveCourseDoc;
  void onDepthModeChange;
  void onQuickAskOnBoard;
  void onQuickInputFocusChange;

  const effectiveQuizSubMode = quizSubMode ?? localQuizSubMode;
  const setEffectiveQuizSubMode = (mode: "quiz" | "fsrs") => {
    setLocalQuizSubMode(mode);
    onQuizSubModeChange?.(mode);
  };
  const effectiveDueCount = typeof dueFsrsCount === "number" ? dueFsrsCount : dueFsrsCards.length;
  const topDueCard = dueFsrsCards[0] || null;
  const isFsrsRevealed = Boolean(
    topDueCard?.concept_id && revealedFsrsConceptId === topDueCard.concept_id
  );

  const activeSectionDetail =
    sections.find((s) => s.section === selectedSection) || sections[0] || null;

  const currentSteps = activeSectionDetail?.curriculum_steps || [];
  const activeStep = currentSteps[0];
  const activeSubsections = activeSectionDetail?.subsections || [];
  const activeTeachingBeats = activeSectionDetail?.teaching_beats || [];
  const safeSubIdx =
    activeSubsections.length > 0 ? Math.min(activeSubsectionIdx, activeSubsections.length - 1) : 0;
  const activeBeatIdx =
    activeSession && activeSession.section === selectedSection
      ? Math.max(0, Math.min(activeSession.current_step_idx - 1, Math.max(0, activeTeachingBeats.length - 1)))
      : 0;

  // Effective view (live vs. Time-Travel historical board snapshot)
  const displayedTab: OmniBoardTab = timeTravelSnapshot
    ? timeTravelSnapshot.activeTab
    : activeOmniTab;
  const displayedBoardState: BoardStateData = timeTravelSnapshot
    ? timeTravelSnapshot.boardState
    : boardState;

  // Graph node layout coordinates (section-focused clean DAG when > 12 nodes)
  const allGraphNodes = graphData?.nodes || [];
  const allGraphEdges = graphData?.edges || [];
  const sectionSeedSet = new Set(
    (activeSectionDetail?.main_entities || []).map((e) => e.trim().toLowerCase()).filter(Boolean)
  );
  const sectionCoreIds = new Set<string>();
  for (const n of allGraphNodes) {
    const idLow = n.id.toLowerCase();
    const cLow = (n.canonical_name || "").toLowerCase();
    const lLow = (n.label || "").toLowerCase();
    if (sectionSeedSet.has(idLow) || sectionSeedSet.has(cLow) || sectionSeedSet.has(lLow) || n.has_misconception || n.is_paused_target) {
      sectionCoreIds.add(n.id);
    }
  }
  if (sectionCoreIds.size > 0 && sectionCoreIds.size < 10) {
    for (const edge of allGraphEdges) {
      if (sectionCoreIds.size >= 11) break;
      if (sectionCoreIds.has(edge.source)) sectionCoreIds.add(edge.target);
      else if (sectionCoreIds.has(edge.target)) sectionCoreIds.add(edge.source);
    }
  }
  const hasFocusedSubset = allGraphNodes.length > 12 && sectionCoreIds.size >= 3;
  const graphNodes =
    graphScope === "section" && hasFocusedSubset
      ? allGraphNodes.filter((n) => sectionCoreIds.has(n.id)).slice(0, 12)
      : allGraphNodes.slice(0, 24);
  const visibleIdSet = new Set(graphNodes.map((n) => n.id));
  const graphEdges = allGraphEdges.filter((e) => visibleIdSet.has(e.source) && visibleIdSet.has(e.target));

  const positionedNodes = graphNodes.map((node, idx) => {
    const count = Math.max(1, graphNodes.length);
    const angle = (2 * Math.PI * idx) / count - Math.PI / 2;
    const ringRadius = count <= 6 ? 125 : count <= 12 ? 148 : idx % 2 === 0 ? 162 : 98;
    const cx = 380 + ringRadius * Math.cos(angle) * (count <= 12 ? (idx % 2 === 0 ? 1.12 : 0.84) : 1.08);
    const cy = 205 + ringRadius * Math.sin(angle) * (count <= 12 ? (idx % 2 === 0 ? 0.92 : 0.74) : 0.88);
    return { ...node, x: cx, y: cy };
  });
  const nodePosMap = new Map(positionedNodes.map((n) => [n.id, n]));
  const explicitSelectedGraphNode: GraphNodeItem | null = selectedNodeId
    ? graphNodes.find((n) => n.id === selectedNodeId) ||
      allGraphNodes.find((n) => n.id === selectedNodeId) ||
      null
    : null;
  const selectedGraphNode: GraphNodeItem | null =
    explicitSelectedGraphNode || graphNodes[0] || null;
  const resolveNodeLabel = (cid: string): string => {
    const clean = cid.trim();
    if (!clean) return clean;
    const low = clean.toLowerCase();
    const matched = allGraphNodes.find(
      (n) =>
        n.id.toLowerCase() === low ||
        (n.canonical_name || "").toLowerCase() === low ||
        (n.label || "").toLowerCase() === low
    );
    return matched ? resolveConceptLabel(matched) : clean;
  };

  const activeCourse = courses.find((c) => c.course_id === selectedCourseId) || null;
  const effectiveModeState = courseModeState ?? activeCourse?.mode_state ?? null;
  const effectiveProjectState = courseProjectState ?? activeCourse?.project_state ?? null;
  const effectiveDiscipline =
    disciplineCategory ?? resolveEffectiveDisciplineCategory(effectiveModeState);

  const onGraphTelemetryRef = useRef(onGraphTelemetryChange);
  const onQuizTelemetryRef = useRef(onQuizTelemetryChange);
  useEffect(() => {
    onGraphTelemetryRef.current = onGraphTelemetryChange;
    onQuizTelemetryRef.current = onQuizTelemetryChange;
  }, [onGraphTelemetryChange, onQuizTelemetryChange]);
  const lastGraphTelKeyRef = useRef<string>("");
  const lastQuizTelKeyRef = useRef<string>("");

  useEffect(() => {
    perQuestionChangesRef.current = { forQuestions: quizQuestions, counts: {} };
  }, [quizQuestions]);

  const reportedGraphNode = explicitSelectedGraphNode;
  const reportedNodeId = reportedGraphNode?.id || "";
  const reportedNodeLabel = reportedGraphNode
    ? resolveConceptLabel(reportedGraphNode)
    : "";
  const reportedHasMisconception = Boolean(reportedGraphNode?.has_misconception);
  const reportedMisconceptionDetail =
    reportedGraphNode?.misconception_detail || "";

  useEffect(() => {
    const key = `${reportedNodeId}|${reportedNodeLabel}|${reportedHasMisconception}|${reportedMisconceptionDetail}|${graphScope}`;
    if (key === lastGraphTelKeyRef.current) return;
    lastGraphTelKeyRef.current = key;
    onGraphTelemetryRef.current?.({
      selected_node_id: reportedNodeId,
      selected_node_label: reportedNodeLabel,
      has_misconception: reportedHasMisconception,
      misconception_detail: reportedMisconceptionDetail,
      scope: graphScope,
    });
  }, [
    reportedNodeId,
    reportedNodeLabel,
    reportedHasMisconception,
    reportedMisconceptionDetail,
    graphScope,
  ]);

  const quizTotalQuestions = quizQuestions.length;
  const quizAnsweredCount = Object.keys(quizAnswers).length;
  const safeQuizIdx =
    quizTotalQuestions > 0
      ? Math.min(currentQuestionIdx, quizTotalQuestions - 1)
      : 0;
  const currentQuestionText = truncateTelemetryText(
    quizQuestions[safeQuizIdx]?.question || "",
    300
  );
  const quizIsGraded = Boolean(gradingResult);
  const quizScore = gradingResult ? gradingResult.score : null;
  const activeFsrsConceptId = topDueCard?.concept_id || "";

  useEffect(() => {
    const key = `${quizTotalQuestions}|${quizAnsweredCount}|${safeQuizIdx}|${currentQuestionText}|${answerChangeCount}|${quizIsGraded}|${quizScore}|${effectiveDueCount}|${activeFsrsConceptId}|${isFsrsRevealed}`;
    if (key === lastQuizTelKeyRef.current) return;
    lastQuizTelKeyRef.current = key;
    onQuizTelemetryRef.current?.({
      total_questions: quizTotalQuestions,
      answered_count: quizAnsweredCount,
      current_question_idx: safeQuizIdx,
      current_question_text: currentQuestionText,
      answer_change_count: answerChangeCount,
      is_graded: quizIsGraded,
      score: quizScore,
      due_fsrs_count: effectiveDueCount,
      active_fsrs_concept_id: activeFsrsConceptId,
      is_fsrs_revealed: isFsrsRevealed,
    });
  }, [
    quizTotalQuestions,
    quizAnsweredCount,
    safeQuizIdx,
    currentQuestionText,
    answerChangeCount,
    quizIsGraded,
    quizScore,
    effectiveDueCount,
    activeFsrsConceptId,
    isFsrsRevealed,
  ]);

  useEffect(() => {
    if (!quizQuestionFocusSeq || quizQuestionFocusSeq <= 0) return;
    const el = document.querySelector(`[data-testid="quiz-question-${safeQuizIdx}"]`);
    if (el && typeof el.scrollIntoView === "function") {
      el.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [quizQuestionFocusSeq, safeQuizIdx]);

  if (!selectedCourseId && onOpenCourse && onOpenCourseUpload) {
    return (
      <CourseHubGrid
        courses={courses}
        searchQuery={courseSearchQuery}
        onSearchQueryChange={onCourseSearchQueryChange}
        hubViewMode={hubViewMode}
        onHubViewModeChange={onHubViewModeChange}
        onOpenCourse={onOpenCourse}
        onOpenCourseProject={onOpenCourseProject}
        onToggleCourseProjectForCourse={onToggleCourseProjectForCourse}
        onExportCourseProject={onExportCourseProject}
        onOpenUploadModal={onOpenCourseUpload}
        onRenameCourse={onRenameCourse || (async () => {})}
        onDeleteCourse={onDeleteCourse || (async () => {})}
        onOpenCourseFsrs={onOpenCourseFsrs}
      />
    );
  }

  return (
    <div className="flex flex-col h-full bg-[var(--surface-primary)]">
      {/* Time-Travel Snapshot Banner */}
      {timeTravelSnapshot && (
        <div className="px-4 py-2 bg-[var(--accent-soft)] border-b border-[var(--accent-border)] flex items-center justify-between gap-2 text-xs text-[var(--ink-primary)] shrink-0">
          <div className="flex items-center gap-2">
            <History className="w-4 h-4 text-[var(--accent-ink)] shrink-0" strokeWidth={1.75} />
            <span>
              <strong>{tx("Chế độ Du hành Thời gian:", "Time-Travel View:")}</strong>{" "}
              {tx("Đang xem lại mặt bảng lúc", "Inspecting board snapshot from")}{" "}
              <span className="font-mono tabular-nums font-semibold">
                {timeTravelSnapshot.capturedAtLabel || tx("trước", "earlier")}
              </span>
            </span>
          </div>
          <button
            type="button"
            onClick={onExitTimeTravel}
            className="px-2.5 py-1 rounded-full bg-[var(--ink-primary)] text-[11px] font-semibold text-[var(--surface-primary)] whitespace-nowrap"
          >
            {tx("Quay về bảng hiện tại", "Return to Live Board")}
          </button>
        </div>
      )}

      {/* Main Omni-Board Workspace (+ Docked Stage 2 Course Project Panel) */}
      <div className="flex-1 min-h-0 flex overflow-hidden">
      <div
        className={`relative flex-1 min-w-0 min-h-0 flex flex-col ${
          displayedTab === "scratchpad"
            ? "bg-[var(--surface-primary)]"
            : "p-4 overflow-y-auto bg-[var(--bg-canvas)]"
        }`}
      >
        {activeFeedback && (
          <div
            className={`px-3.5 py-1.5 rounded-full bg-[var(--accent-soft)] border border-[var(--accent-border)] text-[var(--accent-ink)] text-xs font-medium inline-flex items-center gap-2 self-start ${
              displayedTab === "scratchpad" ? "mx-4 mt-2.5" : "mb-3"
            }`}
          >
            <Sparkles className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} />
            <span>{activeFeedback}</span>
          </div>
        )}

        {/* SURFACE 1: LIVE UNIFIED MONOGRAPH CHALKBOARD */}
        {displayedTab === "scratchpad" && (
          activeCourse && activeCourse.documents.length === 0 ? (
            <div className="flex-1 min-h-0 flex items-center justify-center p-6 bg-[var(--bg-canvas)]">
              <div className="max-w-md w-full rounded-2xl bg-[var(--surface-elevated)] border border-[var(--border-hairline)] p-7 text-center space-y-3.5">
                <div className="w-11 h-11 rounded-xl bg-[var(--accent-soft)] border border-[var(--accent-border)] text-[var(--accent-ink)] flex items-center justify-center mx-auto">
                  <FileText className="w-5 h-5" strokeWidth={1.75} />
                </div>
                <div className="space-y-1">
                  <h3 className="text-base font-monograph font-medium text-[var(--ink-primary)]">
                    {tx(
                      `Workspace "${activeCourse.title}" chưa có tài liệu`,
                      `"${activeCourse.title}" workspace has no files yet`
                    )}
                  </h3>
                  <p className="text-xs text-[var(--ink-muted)] leading-relaxed">
                    {tx(
                      "Thêm giáo trình, slide bài giảng hoặc ghi chú (.pdf, .md, .docx, .pptx) vào môn này để hệ thống tự dựng Mục lục, Knowledge Graph và Bảng nháp.",
                      "Add textbooks, slides, or notes (.pdf, .md, .docx, .pptx) to this course to build its curriculum outline, Knowledge Graph, and Chalkboard."
                    )}
                  </p>
                </div>
                {onOpenCourseUpload && (
                  <button
                    type="button"
                    onClick={() => onOpenCourseUpload("add_to_course", selectedCourseId)}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full bg-[var(--ink-primary)] text-[var(--surface-primary)] text-xs font-semibold transition-opacity hover:opacity-90"
                  >
                    <Plus className="w-3.5 h-3.5" strokeWidth={2} />
                    <span>{tx("Nạp tài liệu vào môn này", "Add files to this course")}</span>
                  </button>
                )}
              </div>
            </div>
          ) : (
          <div className="flex flex-col flex-1 min-h-0">
            {/* 3px Interactive Beat / Subsection Progress Hairline */}
            {!timeTravelSnapshot &&
              (activeSubsections.length >= 2 ||
                (depthMode === "deep" && activeTeachingBeats.length >= 2)) && (
                <div
                  className="relative group/hairline shrink-0"
                  onMouseLeave={() => setHoveredSegIdx(null)}
                >
                  <div className="flex items-stretch gap-0.5 h-[3px] w-full bg-[var(--surface-primary)]">
                    {activeSubsections.length >= 2
                      ? activeSubsections.map((sub, sIdx) => {
                          const isCurrent = sIdx === safeSubIdx;
                          const isCompleted = completedSubKeys.includes(
                            `${documentDetails?.file_name || ""}::${selectedSection}::${sub.sub_id}`
                          );
                          return (
                            <button
                              key={sub.sub_id || sIdx}
                              type="button"
                              onMouseEnter={() => setHoveredSegIdx(sIdx)}
                              onClick={() => onSelectSubsection?.(selectedSection, sIdx)}
                              aria-label={`${sIdx + 1}/${activeSubsections.length}: ${sub.title}`}
                              className={`flex-1 h-full transition-colors cursor-pointer ${
                                isCurrent
                                  ? "bg-[var(--accent-primary)]"
                                  : isCompleted
                                    ? "bg-[#15803D]"
                                    : "bg-[var(--border-hairline)] hover:bg-[var(--border-strong)]"
                              }`}
                            />
                          );
                        })
                      : activeTeachingBeats.map((beat, bIdx) => {
                          const isCompletedSection = Boolean(activeSectionDetail?.handover);
                          const isDoneBeat =
                            isCompletedSection ||
                            Boolean(
                              activeSession &&
                                activeSession.section === selectedSection &&
                                bIdx < activeSession.current_step_idx - 1
                            );
                          const isCurrentBeat =
                            !isCompletedSection &&
                            (activeSession?.section === selectedSection
                              ? bIdx === activeBeatIdx
                              : bIdx === 0);
                          const beatLabel = resolveBeatTitle(beat, bIdx + 1);
                          return (
                            <div
                              key={beat.beat_id || bIdx}
                              onMouseEnter={() => setHoveredSegIdx(bIdx)}
                              title={`${bIdx + 1}/${activeTeachingBeats.length}: ${beatLabel}`}
                              className={`flex-1 h-full transition-colors ${
                                isCurrentBeat
                                  ? "bg-[var(--accent-primary)]"
                                  : isDoneBeat
                                    ? "bg-[#15803D]"
                                    : "bg-[var(--border-hairline)]"
                              }`}
                            />
                          );
                        })}
                  </div>

                  {hoveredSegIdx !== null && (
                    <div className="pointer-events-none absolute top-2 left-1/2 -translate-x-1/2 z-30 px-2.5 py-1 rounded-full bg-[var(--surface-elevated)] border border-[var(--border-hairline)] shadow-sm text-[11px] font-medium text-[var(--ink-primary)] whitespace-nowrap flex items-center gap-1.5">
                      {activeSubsections.length >= 2 && activeSubsections[hoveredSegIdx] ? (
                        <>
                          <span className="font-mono tabular-nums text-[var(--accent-ink)] font-semibold">
                            {hoveredSegIdx + 1}/{activeSubsections.length}
                          </span>
                          <span className="truncate max-w-[260px]">
                            {activeSubsections[hoveredSegIdx].title}
                          </span>
                        </>
                      ) : activeTeachingBeats[hoveredSegIdx] ? (
                        <>
                          <span className="font-mono tabular-nums text-[var(--accent-ink)] font-semibold">
                            {tx("Chặng", "Beat")} {hoveredSegIdx + 1}/{activeTeachingBeats.length}
                          </span>
                          <span className="truncate max-w-[260px]">
                            {resolveBeatTitle(activeTeachingBeats[hoveredSegIdx], hoveredSegIdx + 1)}
                          </span>
                        </>
                      ) : null}
                    </div>
                  )}
                </div>
              )}

            <div className="flex-1 min-h-0">
              <ChalkboardScratchpad
                boardState={displayedBoardState}
                graphNodes={graphNodes}
                figures={activeSectionDetail?.figures || []}
                currentSectionDetail={activeSectionDetail}
                latestWidgetValues={allWidgetValues}
                isStreaming={isLessonStreaming && !timeTravelSnapshot}
                activeBoardItemId={timeTravelSnapshot ? "" : activeBoardItemId}
                onSelectBoardItem={onSelectBoardItem}
                socraticTargetFigureId={socraticTargetFigureId}
                selectedSocraticBox={selectedSocraticBox}
                onSelectSocraticBox={onSelectSocraticBox}
                onAskBoardElement={onAskBoardElement}
                onAskInkSnapshot={onAskScratchpadInk}
                onAskFigureInk={onAskVisualInk}
                onSubmitBlank={onSubmitBoardBlank}
                onJumpToSource={onJumpToSource}
                onCreateStudentSheet={onCreateStudentSheet}
                onDeleteStudentSheet={onDeleteStudentSheet}
                onAddStudentScratchItem={onAddStudentScratchItem}
                onDeleteStudentScratchItem={onDeleteStudentScratchItem}
                onCheckStudentSheet={onCheckStudentSheet}
                onStartLesson={() => onStartLesson(activeStep)}
                onSpawnBoardSimulation={onSpawnBoardSimulation}
                onSimulationChange={onSimulationChange}
                onRecordLabObservation={onRecordLabObservation}
                onUnfoldStepBridge={onUnfoldStepBridge}
                onSpeakStep={onSpeakStep}
                ambientCopilotEnabled={ambientCopilotEnabled}
                onToggleAmbientCopilot={onToggleAmbientCopilot}
                isAmbientChecking={isAmbientChecking}
                onScratchpadIdleWatch={onScratchpadIdleWatch}
                onCheckpointStruggle={onCheckpointStruggle}
                stepperState={stepperState}
                onAdvanceGate={onAdvanceGate}
                onToggleAutoPlay={onToggleAutoPlay}
                onToggleStepperPlay={onToggleStepperPlay}
                onStepPrev={onStepPrev}
                onStepNext={onStepNext}
                onSetStepperSpeed={onSetStepperSpeed}
                onShowAllSteps={onShowAllSteps}
                onBoardHoverFreeze={onBoardHoverFreeze}
                onFocusStepInComposer={onFocusStepInComposer}
                studioTheme={studioTheme}
                disciplineCategory={effectiveDiscipline}
                onBoardTelemetryChange={onBoardTelemetryChange}
                boardDrawingMode={boardDrawingMode}
                onBoardDrawingModeChange={onBoardDrawingModeChange}
                boardSyncSeq={boardSyncSeq}
                inkCommand={inkCommand}
                simParamSyncRequest={simParamSyncRequest}
                onPinToProjectBlock={onPinToProjectBlock}
              />
            </div>
          </div>
          )
        )}

        {/* SURFACE 2: STANDALONE SIMULATION VIEW */}
        {displayedTab === "simulation" && (
          <div className="max-w-5xl mx-auto space-y-3">
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => onOmniTabChange("scratchpad")}
                className="px-3 py-1 rounded-lg bg-white border border-[#E2E7F0] text-[11px] font-semibold text-[#0B0D12] hover:text-[#1D4ED8]"
              >
                {tx("Quay lại mặt Bảng", "Back to Board")}
              </button>
            </div>
            <React.Suspense
              fallback={
                <div className="p-8 text-center text-xs text-[#4B5565]">
                  {tx("Đang tải phòng thí nghiệm mô phỏng...", "Loading simulation lab...")}
                </div>
              }
            >
              <SimulationSandbox
                simulation={simulation}
                isLoading={isLoadingSimulation}
                latestValues={latestWidgetValues}
                paramSyncRequest={simParamSyncRequest}
                onGenerateSimulation={onGenerateSimulation}
                onSimulationChange={onSimulationChange}
                onRecordObservation={
                  onRecordLabObservation
                    ? (simTitle, vals) => {
                        onRecordLabObservation(simTitle, vals);
                        onOmniTabChange("scratchpad");
                      }
                    : undefined
                }
              />
            </React.Suspense>
          </div>
        )}

        {/* SURFACE 3: INTERACTIVE NEO4J KNOWLEDGE GRAPH */}
        {displayedTab === "graph" && (
          <div data-testid="kg-container" className="max-w-5xl mx-auto space-y-4">
            {!graphData || graphNodes.length === 0 ? (
              <div className="p-10 rounded-2xl bg-white border border-[#E2E7F0] text-center space-y-2">
                <Network className="w-10 h-10 text-[#94A3B8] mx-auto" strokeWidth={1.5} />
                <h3 className="text-sm font-bold text-[#0B0D12]">
                  {tx(
                    "Chưa có dữ liệu bản đồ tri thức cho tài liệu này",
                    "No Knowledge Graph data available for this document"
                  )}
                </h3>
                <p className="text-xs text-[#4B5565]">
                  {tx(
                    "Tải tài liệu hoặc chọn học liệu khác để xem mạng lưới khái niệm.",
                    "Upload a document or switch materials to view the concept graph."
                  )}
                </p>
              </div>
            ) : (
              <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
                {/* Interactive SVG DAG */}
                <div className="lg:col-span-2 rounded-2xl bg-white border border-[#E2E7F0] p-4 flex flex-col">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs pb-3 border-b border-[#E2E7F0] text-[#4B5565]">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-[#0B0D12] tabular-nums">
                        {tx(
                          `Bản đồ khái niệm (${graphNodes.length}/${allGraphNodes.length} nút · ${graphEdges.length} liên kết)`,
                          `Concept Graph (${graphNodes.length}/${allGraphNodes.length} nodes · ${graphEdges.length} edges)`
                        )}
                      </span>
                      {hasFocusedSubset && (
                        <div className="inline-flex items-center p-0.5 rounded-lg bg-[#F1F5F9] text-[11px]">
                          <button
                            type="button"
                            data-testid="kg-scope-section"
                            onClick={() => setGraphScope("section")}
                            className={`px-2 py-0.5 rounded-md transition-colors ${
                              graphScope === "section"
                                ? "bg-white text-[#0B0D12] font-semibold shadow-sm"
                                : "text-[#4B5565] hover:text-[#0B0D12]"
                            }`}
                          >
                            {tx("Mục đang học", "Active Section")}
                          </button>
                          <button
                            type="button"
                            data-testid="kg-scope-all"
                            onClick={() => setGraphScope("all")}
                            className={`px-2 py-0.5 rounded-md transition-colors ${
                              graphScope === "all"
                                ? "bg-white text-[#0B0D12] font-semibold shadow-sm"
                                : "text-[#4B5565] hover:text-[#0B0D12]"
                            }`}
                          >
                            {tx("Mở rộng", "Overview")}
                          </button>
                        </div>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-3 text-[11px]">
                      <span className="flex items-center gap-1.5 text-[#15803D] font-medium">
                        <span className="w-2.5 h-2.5 rounded-full bg-[#15803D]" />{" "}
                        {tx("Đã nắm vững", "Mastered")}
                      </span>
                      <span className="flex items-center gap-1.5 text-[#1D4ED8] font-medium">
                        <span className="w-2.5 h-2.5 rounded-full bg-[#1D4ED8]" />{" "}
                        {tx("Đang dừng Socratic", "Active Checkpoint")}
                      </span>
                      <span className="flex items-center gap-1.5 text-[#BE123C] font-medium">
                        <span className="w-2.5 h-2.5 rounded-full bg-[#BE123C]" />{" "}
                        {tx("Cần gỡ rối", "Needs Review")}
                      </span>
                      <span className="flex items-center gap-1.5 text-[#697586] font-medium">
                        <span className="w-2.5 h-2.5 rounded-full bg-[#64748B]" />{" "}
                        {tx("Chưa học", "Unlearned")}
                      </span>
                    </div>
                  </div>
                  <svg viewBox="145 20 470 365" className="w-full min-h-[260px] h-[340px] mt-2">
                    <defs>
                      <marker
                        id="kg-arrow"
                        viewBox="0 0 10 10"
                        refX="9"
                        refY="5"
                        markerWidth="6"
                        markerHeight="6"
                        orient="auto"
                      >
                        <path d="M 0 1 L 10 5 L 0 9 z" fill="#64748B" />
                      </marker>
                    </defs>

                    {graphEdges.map((edge, idx) => {
                      const src = nodePosMap.get(edge.source);
                      const tgt = nodePosMap.get(edge.target);
                      if (!src || !tgt) return null;
                      const mx = (src.x + tgt.x) / 2;
                      const my = (src.y + tgt.y) / 2;
                      return (
                        <g key={`${edge.source}_${edge.target}_${idx}`}>
                          <line
                            x1={src.x}
                            y1={src.y}
                            x2={tgt.x}
                            y2={tgt.y}
                            stroke="#CBD5E1"
                            strokeWidth="1.5"
                            markerEnd="url(#kg-arrow)"
                          />
                          <text
                            x={mx}
                            y={my - 4}
                            textAnchor="middle"
                            fill="#4B5565"
                            fontSize="10"
                            fontFamily="Fira Code"
                          >
                            {edge.label}
                          </text>
                        </g>
                      );
                    })}

                    {positionedNodes.map((node) => {
                      const isSelected = selectedGraphNode?.id === node.id;
                      const strokeColor = node.is_paused_target
                        ? "#1D4ED8"
                        : node.has_misconception
                          ? "#BE123C"
                          : node.learned
                            ? "#15803D"
                            : "#475569";
                      const radius = node.is_main ? 20 : 15;
                      const nodeDisplay = resolveConceptLabel(node);
                      return (
                        <g
                          key={node.id}
                          data-testid={`graph-node-${node.id}`}
                          onClick={() => {
                            setSelectedNodeId(node.id);
                            onGraphTelemetryRef.current?.({
                              selected_node_id: node.id,
                              selected_node_label: nodeDisplay,
                              has_misconception: Boolean(node.has_misconception),
                              misconception_detail: node.misconception_detail || "",
                              scope: graphScope,
                            });
                            onWidgetInteraction("knowledge_graph", { concept: node.id });
                            if (node.has_misconception) {
                              onMisconceptionNodeClick?.({
                                nodeId: node.id,
                                nodeLabel: nodeDisplay,
                                hasMisconception: true,
                                misconceptionDetail: node.misconception_detail || "",
                              });
                            }
                          }}
                          className="cursor-pointer"
                        >
                          {node.is_paused_target && (
                            <circle
                              cx={node.x}
                              cy={node.y}
                              r={radius + 7}
                              fill="none"
                              stroke="#2563EB"
                              strokeWidth="1.5"
                              strokeDasharray="4 3"
                            />
                          )}
                          <circle
                            cx={node.x}
                            cy={node.y}
                            r={radius + (isSelected ? 4 : 0)}
                            fill={strokeColor}
                            fillOpacity={isSelected ? 0.18 : 0.1}
                            stroke={strokeColor}
                            strokeWidth={isSelected ? 2.5 : 1.5}
                          />
                          <text
                            x={node.x}
                            y={node.y + radius + 15}
                            textAnchor="middle"
                            fill={isSelected ? "#1D4ED8" : "#0B0D12"}
                            fontSize="11.5"
                            fontWeight={isSelected ? "bold" : "600"}
                          >
                            {nodeDisplay.length > 22 ? `${nodeDisplay.slice(0, 20)}…` : nodeDisplay}
                          </text>
                        </g>
                      );
                    })}
                  </svg>
                </div>

                {/* Selected Node Inspector */}
                <div
                  data-testid="kg-inspector"
                  className="rounded-2xl bg-white border border-[#E2E7F0] p-4 flex flex-col justify-between space-y-4"
                >
                  {selectedGraphNode ? (() => {
                    const selectedLabel = resolveConceptLabel(selectedGraphNode);
                    const visibleAliases = (selectedGraphNode.aliases || []).filter(
                      (a) => lang !== "en" || !hasVietnameseDiacritics(a)
                    );
                    return (
                    <>
                      <div className="space-y-3">
                        <div className="flex items-center justify-between">
                          <span className="text-[11px] font-mono uppercase px-2 py-0.5 rounded-md bg-[#F5F7FA] border border-[#E2E7F0] text-[#4B5565]">
                            {selectedGraphNode.type || "concept"}
                          </span>
                          <span
                            className={`text-[11px] font-semibold px-2 py-0.5 rounded-md border ${
                              selectedGraphNode.is_paused_target
                                ? "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]"
                                : selectedGraphNode.has_misconception
                                  ? "bg-[#FFF1F2] text-[#BE123C] border-[#FECDD3]"
                                  : selectedGraphNode.learned
                                    ? "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]"
                                    : "bg-[#F8FAFC] text-[#4B5565] border-[#E2E7F0]"
                            }`}
                          >
                            {selectedGraphNode.is_paused_target
                              ? tx("Đang kiểm chứng", "Active Checkpoint")
                              : selectedGraphNode.has_misconception
                                ? tx("Cần gỡ rối", "Needs Review")
                                : selectedGraphNode.learned
                                  ? tx("Đã nắm vững", "Mastered")
                                  : tx("Chưa đánh dấu", "Unmarked")}
                          </span>
                        </div>

                        <h3
                          data-testid="kg-selected-label"
                          className="text-base font-bold text-[#0B0D12] tracking-[-0.015em]"
                        >
                          {selectedLabel}
                        </h3>

                        {lang === "vi" &&
                          selectedGraphNode.canonical_name &&
                          selectedGraphNode.canonical_name !== selectedLabel && (
                            <div>
                              <span className="inline-block px-2 py-0.5 rounded-md bg-[#EFF6FF] border border-[#BFDBFE] text-[11px] font-mono text-[#1D4ED8]">
                                EN: {selectedGraphNode.canonical_name}
                              </span>
                            </div>
                          )}

                        <p className="text-xs text-[#4B5565] leading-relaxed">
                          {selectedGraphNode.title ||
                            tx(
                              "Chưa có mô tả chi tiết cho khái niệm này.",
                              "No detailed summary recorded for this concept yet."
                            )}
                        </p>

                        {selectedGraphNode.is_paused_target && selectedGraphNode.paused_question && (
                          <div className="p-2.5 rounded-xl bg-[#EFF6FF] border border-[#BFDBFE] text-[11px] text-[#1E3A8A] space-y-1">
                            <span className="font-semibold block">
                              {tx("Câu hỏi Socratic đang chờ", "Pending Socratic Question")}
                            </span>
                            <p>{selectedGraphNode.paused_question}</p>
                          </div>
                        )}

                        {selectedGraphNode.has_misconception && (
                          <div
                            data-testid="kg-misconception-badge"
                            className="p-2.5 rounded-xl bg-[#FFF1F2] border border-[#FECDD3] text-[11px] text-[#BE123C] space-y-1"
                          >
                            <span className="font-semibold flex items-center gap-1">
                              <AlertCircle className="w-3.5 h-3.5" strokeWidth={1.75} />
                              {tx("Lỗi tư duy cần gỡ rối", "Misconception to Address")}
                            </span>
                            <p>
                              {selectedGraphNode.misconception_detail ||
                                tx(
                                  "Cần củng cố lại bản chất khái niệm này.",
                                  "Needs reinforcement on the core intuition."
                                )}
                            </p>
                          </div>
                        )}

                        {visibleAliases.length > 0 && (
                          <div>
                            <span className="text-[11px] text-[#697586] block mb-1.5">
                              {tx("Tên gọi khác / Từ đồng nghĩa", "Aliases / Synonyms")}
                            </span>
                            <div className="flex flex-wrap gap-1">
                              {visibleAliases.map((a) => (
                                <span
                                  key={a}
                                  className="px-2 py-0.5 rounded-md bg-[#F8FAFC] border border-[#E2E7F0] text-[11px] text-[#4B5565]"
                                >
                                  {a}
                                </span>
                              ))}
                            </div>
                          </div>
                        )}

                        {typeof selectedGraphNode.retrievability === "number" && (
                          <div className="pt-2.5 border-t border-[#E2E7F0] space-y-1.5">
                            <div className="flex items-center justify-between text-[11px]">
                              <span className="text-[#4B5565] font-medium flex items-center gap-1">
                                <Clock className="w-3 h-3 text-[#1D4ED8]" strokeWidth={1.75} />
                                <span>{tx("Độ nhớ Graph-FSRS", "Graph-FSRS Retention")}</span>
                              </span>
                              <span
                                className={`font-mono tabular-nums font-bold ${
                                  selectedGraphNode.retrievability >= 85
                                    ? "text-[#15803D]"
                                    : selectedGraphNode.retrievability >= 60
                                      ? "text-[#1D4ED8]"
                                      : "text-[#BE123C]"
                                }`}
                              >
                                {selectedGraphNode.retrievability}%
                              </span>
                            </div>
                            <div className="h-1.5 w-full rounded-full bg-[#E2E7F0] overflow-hidden">
                              <div
                                className={`h-full rounded-full transition-all ${
                                  selectedGraphNode.retrievability >= 85
                                    ? "bg-[#15803D]"
                                    : selectedGraphNode.retrievability >= 60
                                      ? "bg-[#1D4ED8]"
                                      : "bg-[#BE123C]"
                                }`}
                                style={{ width: `${Math.max(4, Math.min(100, selectedGraphNode.retrievability))}%` }}
                              />
                            </div>
                            {(selectedGraphNode.retrievability < 90 || selectedGraphNode.has_misconception) && (
                              <button
                                type="button"
                                onClick={() => {
                                  setEffectiveQuizSubMode("fsrs");
                                  onOmniTabChange("quiz");
                                }}
                                className="text-[11px] font-semibold text-[#1D4ED8] hover:underline"
                              >
                                {tx("Mở thẻ ôn tập FSRS ngay", "Review FSRS Card Now")}
                              </button>
                            )}
                          </div>
                        )}
                      </div>

                      <div className="space-y-2 pt-3 border-t border-[#E2E7F0]">
                        {!selectedGraphNode.learned && (
                          <button
                            type="button"
                            onClick={() => onMarkConceptsLearned([selectedGraphNode.id])}
                            className="w-full py-2 px-3 rounded-xl bg-[#0B0D12] hover:bg-[#1E293B] text-xs font-semibold text-white flex items-center justify-center gap-1.5 transition-colors"
                          >
                            <CheckCircle2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                            <span>{tx("Đánh dấu đã biết", "Mark as Known")}</span>
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() =>
                            onAskQuestion(
                              tx(
                                `Giải thích khái niệm "${selectedLabel}" và các liên kết của nó trong đồ thị`,
                                `Explain "${selectedLabel}" and how it connects to related concepts in the graph`
                              )
                            )
                          }
                          className="w-full py-2 px-3 rounded-xl bg-[#EFF6FF] hover:bg-[#1D4ED8] border border-[#BFDBFE] text-xs font-semibold text-[#1D4ED8] hover:text-white flex items-center justify-center gap-1.5 transition-colors"
                        >
                          <HelpCircle className="w-3.5 h-3.5" strokeWidth={1.75} />
                          <span>{tx("Hỏi Gia sư về khái niệm này", "Ask Tutor About Concept")}</span>
                        </button>
                      </div>
                    </>
                    );
                  })() : (
                    <p className="text-xs text-[#697586]">
                      {tx("Chọn một nút trên đồ thị để xem chi tiết.", "Select a node on the graph to inspect.")}
                    </p>
                  )}
                </div>
              </div>
            )}
          </div>
        )}

        {/* SURFACE 4: AI QUIZ, GRAPH-FSRS RECALL & SOURCE BRIEFING */}
        {displayedTab === "quiz" && (
          <div className="max-w-4xl mx-auto space-y-4">
            <nav aria-label={tx("Chế độ kiểm tra", "Review Mode")} className="flex flex-wrap items-center justify-between gap-2">
              <div className="inline-flex items-center gap-1.5">
                <button
                  type="button"
                  data-testid="quiz-submode-quiz"
                  onClick={() => setEffectiveQuizSubMode("quiz")}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs transition-colors ${
                    effectiveQuizSubMode === "quiz"
                      ? "bg-[#0B0D12] text-white font-semibold"
                      : "bg-white border border-[#E2E7F0] text-[#4B5565] hover:text-[#0B0D12] font-medium"
                  }`}
                >
                  <ClipboardCheck className="w-3.5 h-3.5" strokeWidth={1.75} />
                  <span>{tx("Trắc Nghiệm AI", "AI Quiz")}</span>
                </button>
                <button
                  type="button"
                  data-testid="quiz-submode-fsrs"
                  onClick={() => setEffectiveQuizSubMode("fsrs")}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs transition-colors ${
                    effectiveQuizSubMode === "fsrs"
                      ? "bg-[#0B0D12] text-white font-semibold"
                      : "bg-white border border-[#E2E7F0] text-[#4B5565] hover:text-[#0B0D12] font-medium"
                  }`}
                >
                  <Brain className="w-3.5 h-3.5" strokeWidth={1.75} />
                  <span>{tx("Ôn Tập FSRS", "FSRS Review")}</span>
                  {effectiveDueCount > 0 && (
                    <span
                      className={`px-1.5 py-0.2 rounded-full text-[11px] font-mono tabular-nums ${
                        effectiveQuizSubMode === "fsrs"
                          ? "bg-[#2563EB] text-white"
                          : "bg-[#DBEAFE] text-[#1D4ED8]"
                      }`}
                    >
                      {effectiveDueCount}
                    </span>
                  )}
                </button>
              </div>
              {effectiveQuizSubMode === "fsrs" && onRefreshFsrs && (
                <button
                  type="button"
                  onClick={onRefreshFsrs}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-white border border-[#E2E7F0] text-[11px] font-medium text-[#4B5565] hover:text-[#0B0D12]"
                >
                  <RefreshCw className="w-3 h-3" strokeWidth={1.75} />
                  <span>{tx("Làm mới hàng đợi", "Refresh Queue")}</span>
                </button>
              )}
            </nav>

            {effectiveQuizSubMode === "fsrs" ? (
              <section className="p-5 rounded-2xl bg-white border border-[#E2E7F0] space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-[#E2E7F0]">
                  <div>
                    <h3 className="text-sm font-bold text-[#0B0D12] tracking-[-0.015em]">
                      {tx("Ôn Tập Ngắt Quãng Trên Đồ Thị (Graph-FSRS)", "Graph Spaced Repetition (Graph-FSRS)")}
                    </h3>
                    <p className="text-xs text-[#4B5565] mt-0.5">
                      {tx(
                        "Ưu tiên lỗi tư duy trước, tự động lan truyền độ bền +0.35x sang kiến thức tiên quyết khi nhớ vững.",
                        "Prioritizes active misconceptions first and propagates +0.35x implicit stability boost to prerequisite nodes."
                      )}
                    </p>
                  </div>
                  <span className="px-2.5 py-1 rounded-lg bg-[#F8FAFC] border border-[#E2E7F0] text-[11px] font-mono tabular-nums text-[#0B0D12] font-semibold">
                    {tx(`Còn hạn: ${dueFsrsCards.length} thẻ`, `Due: ${dueFsrsCards.length} cards`)}
                  </span>
                </div>

                {fsrsFeedbackNotice && (
                  <p className="text-xs font-medium text-[#15803D] pb-2 border-b border-[#E2E7F0]">
                    {fsrsFeedbackNotice}
                  </p>
                )}

                {!topDueCard ? (
                  <div className="py-10 text-center space-y-3">
                    <CheckCircle2 className="w-10 h-10 text-[#15803D] mx-auto" strokeWidth={1.5} />
                    <h4 className="text-sm font-bold text-[#0B0D12]">
                      {tx("Trí nhớ của em đang ở trạng thái tối ưu", "Memory Retention Is Optimal")}
                    </h4>
                    <p className="text-xs text-[#4B5565] max-w-md mx-auto">
                      {tx(
                        "Tất cả các khái niệm đã học hiện có độ nhớ dự kiến đạt chuẩn (≥ 90%) và chưa phát sinh lỗi cần ôn gấp.",
                        "All learned concepts currently exceed target retention (≥ 90%) with no overdue items."
                      )}
                    </p>
                    <div className="flex flex-wrap items-center justify-center gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => setEffectiveQuizSubMode("quiz")}
                        className="px-3.5 py-2 rounded-xl bg-[#0B0D12] hover:bg-[#1D4ED8] text-white text-xs font-semibold transition-colors"
                      >
                        {tx("Làm bài Trắc Nghiệm AI", "Take AI Diagnostic Quiz")}
                      </button>
                      {onRefreshFsrs && (
                        <button
                          type="button"
                          onClick={onRefreshFsrs}
                          className="px-3.5 py-2 rounded-xl bg-white border border-[#CBD5E1] text-xs font-medium text-[#0B0D12] hover:bg-[#F5F7FA]"
                        >
                          {tx("Kiểm tra lại", "Check Again")}
                        </button>
                      )}
                    </div>
                  </div>
                ) : (() => {
                  const dueCardTitle = resolveConceptLabel({
                    id: topDueCard.concept_id,
                    label: topDueCard.label,
                    display_label: topDueCard.display_label,
                    canonical_name: topDueCard.canonical_name,
                  });
                  const viAlt = (topDueCard.display_label || topDueCard.label || "").trim();
                  return (
                  <div data-testid="fsrs-card" className="space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {topDueCard.section && (
                          <span className="px-2 py-0.5 rounded-md bg-[#F8FAFC] border border-[#E2E7F0] text-[11px] font-medium text-[#4B5565]">
                            {topDueCard.section}
                          </span>
                        )}
                        {topDueCard.has_misconception && (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#FFF1F2] border border-[#FECDD3] text-[11px] font-semibold text-[#BE123C]">
                            <AlertCircle className="w-3 h-3" strokeWidth={1.75} />
                            <span>{tx("Cần gỡ rối", "Misconception")}</span>
                          </span>
                        )}
                      </div>
                      <span className="px-2 py-0.5 rounded-md bg-[#EFF6FF] border border-[#BFDBFE] text-[11px] font-mono tabular-nums font-semibold text-[#1D4ED8]">
                        R = {topDueCard.retrievability}% · {tx("Lượt", "Reps")} {topDueCard.reps}
                      </span>
                    </div>

                    <div className="space-y-2">
                      <h4 className="text-lg font-bold text-[#0B0D12] tracking-[-0.02em]">
                        {dueCardTitle}
                      </h4>
                      {lang === "vi" &&
                        topDueCard.canonical_name &&
                        topDueCard.canonical_name !== dueCardTitle && (
                          <span className="inline-block px-2 py-0.5 rounded-md bg-[#F8FAFC] border border-[#E2E7F0] text-[11px] font-mono text-[#4B5565]">
                            EN: {topDueCard.canonical_name}
                          </span>
                        )}
                      {lang === "en" &&
                        viAlt &&
                        viAlt !== dueCardTitle &&
                        hasVietnameseDiacritics(viAlt) && (
                          <span className="inline-block px-2 py-0.5 rounded-md bg-[#F8FAFC] border border-[#E2E7F0] text-[11px] font-mono text-[#4B5565]">
                            VI: {viAlt}
                          </span>
                        )}
                      {topDueCard.has_misconception && topDueCard.misconception_detail && (
                        <p className="text-xs text-[#BE123C] pt-1">
                          {tx("Điểm vướng từng ghi nhận:", "Recorded misconception:")}{" "}
                          {topDueCard.misconception_detail}
                        </p>
                      )}
                    </div>

                    <div className="pt-4 border-t border-[#E2E7F0] space-y-4">
                      {!isFsrsRevealed ? (
                        <div className="space-y-4">
                          <p className="text-xs text-[#4B5565] leading-relaxed">
                            {tx(
                              "Em hãy tự nhớ lại bản chất cốt lõi, điều kiện áp dụng và mối liên hệ của khái niệm này trong 10 giây rồi lật thẻ để tự chấm mức nhớ.",
                              "Spend 10 seconds actively recalling the intuition, conditions, and relations of this concept, then reveal to grade yourself."
                            )}
                          </p>
                          <button
                            type="button"
                            data-testid="fsrs-reveal-btn"
                            onClick={() => setRevealedFsrsConceptId(topDueCard.concept_id)}
                            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#0B0D12] hover:bg-[#1D4ED8] text-white text-xs font-semibold transition-colors"
                          >
                            <Eye className="w-4 h-4" strokeWidth={1.75} />
                            <span>{tx("Lật xem đáp án & Tự đánh giá", "Reveal Answer & Grade")}</span>
                          </button>
                        </div>
                      ) : (
                        <div className="space-y-4">
                          <div className="text-xs text-[#0B0D12] leading-relaxed">
                            <FormattedContent
                              content={
                                topDueCard.description ||
                                tx(
                                  `Khái niệm **${dueCardTitle}** thuộc mục **${topDueCard.section || "đã học"}**. Nếu chưa chắc chắn, em hãy bấm nút Nhờ Thầy giảng lại bên dưới.`,
                                  `Concept **${dueCardTitle}** appears in **${topDueCard.section || "studied sections"}**. Click below for a quick tutor refresher if needed.`
                                )
                              }
                            />
                          </div>

                          {topDueCard.prerequisites && topDueCard.prerequisites.length > 0 && (
                            <div className="flex flex-wrap items-center gap-1.5 pt-1">
                              <span className="text-[11px] text-[#697586] mr-1">
                                {tx(
                                  "Tiên quyết 1-hop (được cộng +0.35x khi nhớ vững):",
                                  "1-hop prerequisites (+0.35x stability boost on solid recall):"
                                )}
                              </span>
                              {topDueCard.prerequisites.map((pr) => (
                                <span
                                  key={pr}
                                  className="px-2 py-0.5 rounded-md bg-[#F8FAFC] border border-[#E2E7F0] text-[11px] text-[#0B0D12]"
                                >
                                  {resolveNodeLabel(pr)}
                                </span>
                              ))}
                            </div>
                          )}

                          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-2">
                            {(
                              [
                                {
                                  rating: 1 as const,
                                  label: tx("Quên", "Again"),
                                  tone: "border-[#FECDD3] bg-[#FFF1F2] text-[#BE123C] hover:bg-[#FFE4E6]",
                                },
                                {
                                  rating: 2 as const,
                                  label: tx("Khó", "Hard"),
                                  tone: "border-[#FDE68A] bg-[#FFFBEB] text-[#B45309] hover:bg-[#FEF3C7]",
                                },
                                {
                                  rating: 3 as const,
                                  label: tx("Nhớ được", "Good"),
                                  tone: "border-[#BFDBFE] bg-[#EFF6FF] text-[#1D4ED8] hover:bg-[#DBEAFE]",
                                },
                                {
                                  rating: 4 as const,
                                  label: tx("Rất dễ", "Easy"),
                                  tone: "border-[#BBF7D0] bg-[#F0FDF4] text-[#15803D] hover:bg-[#DCFCE7]",
                                },
                              ] as const
                            ).map((opt) => (
                              <button
                                key={opt.rating}
                                type="button"
                                data-testid={`fsrs-rate-${opt.rating}`}
                                disabled={isSubmittingFsrs || !onSubmitFsrsReview}
                                onClick={async () => {
                                  if (!onSubmitFsrsReview) return;
                                  setIsSubmittingFsrs(true);
                                  setFsrsFeedbackNotice(null);
                                  try {
                                    const res = await onSubmitFsrsReview(topDueCard.concept_id, opt.rating);
                                    const boosted = res?.boosted_prerequisites || [];
                                    if (boosted.length > 0) {
                                      setFsrsFeedbackNotice(
                                        tx(
                                          `Đã cập nhật FSRS cho "${dueCardTitle}" · Củng cố ngầm +0.35x cho nền tảng: ${boosted.join(", ")}`,
                                          `Updated FSRS for "${dueCardTitle}" · Implicit +0.35x stability boost to: ${boosted.join(", ")}`
                                        )
                                      );
                                    } else {
                                      setFsrsFeedbackNotice(
                                        tx(
                                          `Đã ghi nhận mức "${opt.label}" cho "${dueCardTitle}".`,
                                          `Recorded "${opt.label}" for "${dueCardTitle}".`
                                        )
                                      );
                                    }
                                    setRevealedFsrsConceptId(null);
                                  } finally {
                                    setIsSubmittingFsrs(false);
                                  }
                                }}
                                className={`px-3 py-2.5 rounded-xl border text-center transition-colors disabled:opacity-50 ${opt.tone}`}
                              >
                                <span className="block text-xs font-bold">{opt.label}</span>
                                <span className="block text-[11px] font-mono tabular-nums opacity-85 mt-0.5">
                                  {topDueCard.interval_previews?.[String(opt.rating)] || ""}
                                </span>
                              </button>
                            ))}
                          </div>

                          <div className="pt-1">
                            <button
                              type="button"
                              onClick={() =>
                                onAskQuestion(
                                  tx(
                                    `Em đang ôn thẻ FSRS về "${dueCardTitle}" (${topDueCard.canonical_name}). Thầy giảng ngắn gọn lại bản chất và 1 ví dụ trực giác giúp em nhé!`,
                                    `I am reviewing the FSRS card for "${dueCardTitle}" (${topDueCard.canonical_name}). Give me a crisp intuition recap and one quick example.`
                                  )
                                )
                              }
                              className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#1D4ED8] hover:underline"
                            >
                              <HelpCircle className="w-3.5 h-3.5" strokeWidth={1.75} />
                              <span>{tx("Nhờ Thầy gỡ rối nhanh khái niệm này", "Ask Tutor for Quick Recap")}</span>
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                  );
                })()}
              </section>
            ) : (
              <>
            {/* Live Quiz Card */}
            <div className="p-5 rounded-2xl bg-white border border-[#E2E7F0] space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h3 className="text-sm font-bold text-[#0B0D12] tracking-[-0.015em]">
                    {tx("Kiểm tra chẩn đoán", "Diagnostic Quiz")} (
                    {selectedSection || tx("Chưa chọn mục", "No section selected")})
                  </h3>
                  <p className="text-xs text-[#4B5565] mt-0.5">
                    {tx(
                      "Sinh câu hỏi từ nội dung mục đang học; tự động phát hiện khái niệm cần bổ trợ.",
                      "Generates section-grounded questions and pinpoints concepts that need reinforcement."
                    )}
                  </p>
                </div>
                <button
                  type="button"
                  data-testid="quiz-generate-btn"
                  disabled={!selectedSection || isLoadingQuiz}
                  onClick={() => {
                    setQuizAnswersState({ forQuestions: quizQuestions, answers: {} });
                    onQuizAnswersChange?.({});
                    setQuizTracker({
                      forQuestions: quizQuestions,
                      currentIdx: 0,
                      answerChanges: 0,
                    });
                    onCurrentQuestionIdxChange?.(0);
                    perQuestionChangesRef.current = {
                      forQuestions: quizQuestions,
                      counts: {},
                    };
                    onGenerateQuiz();
                  }}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#1D4ED8] hover:bg-[#1E40AF] text-xs font-semibold text-white whitespace-nowrap disabled:opacity-40 transition-colors"
                >
                  <Sparkles className="w-3.5 h-3.5" strokeWidth={1.75} />
                  <span>
                    {isLoadingQuiz
                      ? tx("Đang tạo câu hỏi...", "Generating Quiz...")
                      : tx("Tạo bài trắc nghiệm", "Generate Quiz")}
                  </span>
                </button>
              </div>

              {quizQuestions.length > 0 && (
                <div className="space-y-4 pt-2 border-t border-[#E2E7F0]">
                  {quizQuestions.map((q, qIdx) => {
                    const chosen = quizAnswers[String(qIdx)];
                    const isGraded = Boolean(gradingResult);
                    return (
                      <div
                        key={qIdx}
                        data-testid={`quiz-question-${qIdx}`}
                        onClick={() => {
                          setQuizTracker((prev) => ({
                            forQuestions: quizQuestions,
                            currentIdx: qIdx,
                            answerChanges:
                              prev.forQuestions === quizQuestions
                                ? prev.answerChanges
                                : 0,
                          }));
                          onCurrentQuestionIdxChange?.(qIdx);
                        }}
                        className="p-4 rounded-xl bg-[#F8FAFC] border border-[#E2E7F0] space-y-3"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <p className="text-xs font-semibold text-[#0B0D12]">
                            {tx("Câu", "Q")} {qIdx + 1}: {q.question}
                          </p>
                          {q.concept_id && (
                            <span className="shrink-0 px-2 py-0.5 rounded-md bg-white border border-[#E2E7F0] text-[11px] font-medium text-[#1D4ED8]">
                              {resolveNodeLabel(q.concept_id)}
                            </span>
                          )}
                        </div>
                        {q.image_url && (
                          <div className="rounded-lg border border-[#E2E7F0] bg-white p-2.5 space-y-1.5">
                            <div className="flex items-center justify-between gap-2 text-[11px] text-[#4B5565]">
                              <span className="font-medium text-[#0B0D12] truncate">
                                {q.figure_title || tx("Hình minh họa trích từ bài học", "Cropped Source Figure")}
                              </span>
                              {q.page_number != null && (
                                <span className="shrink-0 font-mono text-[10px] px-1.5 py-0.5 rounded bg-[#F1F5F9] text-[#334155]">
                                  {tx(`Trang ${q.page_number}`, `Page ${q.page_number}`)}
                                </span>
                              )}
                            </div>
                            <img
                              src={resolveAssetUrl(q.image_url)}
                              alt={q.figure_title || q.question}
                              className="max-h-56 w-auto mx-auto rounded-md object-contain"
                              loading="lazy"
                            />
                          </div>
                        )}
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          {q.options.map((opt, optIdx) => {
                            const selected = chosen === optIdx;
                            const isCorrectOpt = isGraded && q.answer_idx === optIdx;
                            const isWrongChosen = isGraded && selected && q.answer_idx !== optIdx;
                            return (
                              <button
                                key={optIdx}
                                type="button"
                                data-testid={`quiz-option-${qIdx}-${optIdx}`}
                                disabled={isGraded}
                                onClick={() => {
                                  if (isGraded) return;
                                  const qKey = String(qIdx);
                                  const prevChoice = quizAnswers[qKey];
                                  const nextAnswers = { ...quizAnswers, [qKey]: optIdx };
                                  const nextAnsweredCount = Object.keys(nextAnswers).length;
                                  const nextQuestionText = truncateTelemetryText(q.question || "", 300);
                                  let nextTotal = answerChangeCount;
                                  let nextQFlips = 0;
                                  if (prevChoice !== undefined && prevChoice !== optIdx) {
                                    if (perQuestionChangesRef.current.forQuestions !== quizQuestions) {
                                      perQuestionChangesRef.current = {
                                        forQuestions: quizQuestions,
                                        counts: {},
                                      };
                                    }
                                    nextQFlips =
                                      (perQuestionChangesRef.current.counts[qKey] || 0) + 1;
                                    perQuestionChangesRef.current.counts[qKey] = nextQFlips;
                                    nextTotal = answerChangeCount + 1;
                                  }
                                  onQuizTelemetryRef.current?.({
                                    total_questions: quizTotalQuestions,
                                    answered_count: nextAnsweredCount,
                                    current_question_idx: qIdx,
                                    current_question_text: nextQuestionText,
                                    answer_change_count: nextTotal,
                                    is_graded: false,
                                    score: null,
                                    due_fsrs_count: effectiveDueCount,
                                    active_fsrs_concept_id: activeFsrsConceptId,
                                    is_fsrs_revealed: isFsrsRevealed,
                                  });
                                  if (
                                    prevChoice !== undefined &&
                                    prevChoice !== optIdx &&
                                    (nextQFlips >= 2 || nextTotal >= 3)
                                  ) {
                                    onQuizHesitation?.({
                                      questionIdx: qIdx,
                                      questionText: q.question || "",
                                      conceptId: q.concept_id || "",
                                      questionFlips: nextQFlips,
                                      totalChanges: nextTotal,
                                    });
                                  }
                                  setQuizTracker({
                                    forQuestions: quizQuestions,
                                    currentIdx: qIdx,
                                    answerChanges: nextTotal,
                                  });
                                  onCurrentQuestionIdxChange?.(qIdx);
                                  setQuizAnswersState({
                                    forQuestions: quizQuestions,
                                    answers: nextAnswers,
                                  });
                                  onQuizAnswersChange?.(nextAnswers);
                                }}
                                className={`text-left px-3 py-2 rounded-lg text-xs border transition-colors ${
                                  isCorrectOpt
                                    ? "bg-[#F0FDF4] border-[#86EFAC] text-[#15803D] font-semibold"
                                    : isWrongChosen
                                      ? "bg-[#FFF1F2] border-[#FDA4AF] text-[#BE123C] font-medium"
                                      : selected
                                        ? "bg-[#EFF6FF] border-[#2563EB] text-[#1E3A8A] font-semibold"
                                        : "bg-white border-[#E2E7F0] text-[#0B0D12] hover:border-[#93C5FD]"
                                }`}
                              >
                                {opt}
                              </button>
                            );
                          })}
                        </div>
                        {isGraded && q.explanation && (
                          <p className="text-[11px] text-[#15803D] flex items-start gap-1.5 pt-1">
                            <Lightbulb className="w-3.5 h-3.5 shrink-0 mt-0.5" strokeWidth={1.75} />
                            <span>{q.explanation}</span>
                          </p>
                        )}
                        {isGraded && q.reference_quote && (
                          <p className="text-[11px] text-[#4B5565] italic border-l-2 border-[#CBD5E1] pl-2">
                            “{q.reference_quote}”
                          </p>
                        )}
                      </div>
                    );
                  })}

                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <button
                      type="button"
                      data-testid="quiz-submit-btn"
                      onClick={() => onSubmitQuiz(quizAnswers)}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#0B0D12] hover:bg-[#1D4ED8] text-xs font-semibold text-white transition-colors"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                      <span>{tx("Nộp bài & Chấm điểm", "Submit & Grade")}</span>
                    </button>

                    {gradingResult && (
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <span
                          data-testid="quiz-score-badge"
                          className="px-3 py-1 rounded-lg bg-[#0B0D12] font-mono tabular-nums font-semibold text-white"
                        >
                          {tx("Kết quả:", "Score:")} {gradingResult.correct}/{gradingResult.total} (
                          {Math.round(gradingResult.score * 100)}%)
                        </span>
                        {gradingResult.weak_concepts.length > 0 && (() => {
                          const localizedWeakLabels = gradingResult.weak_concepts.map(resolveNodeLabel);
                          return (
                            <button
                              type="button"
                              onClick={() =>
                                onAskQuestion(
                                  tx(
                                    `Thầy giảng bù trực quan kèm ví dụ giúp em các phần vừa làm sai: ${localizedWeakLabels.join(", ")} nhé!`,
                                    `Please give me an intuitive recap with examples for the concepts I missed: ${localizedWeakLabels.join(", ")}.`
                                  )
                                )
                              }
                              className="flex items-center gap-1.5 px-3 py-1 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] border border-[#BFDBFE] text-[#1D4ED8] hover:text-white font-semibold transition-colors"
                            >
                              <Target className="w-3.5 h-3.5" strokeWidth={1.75} />
                              <span>
                                {tx("Giảng bù:", "Review Weak Spots:")} {localizedWeakLabels.join(", ")}
                              </span>
                            </button>
                          );
                        })()}
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>

            {/* Source Briefing Card */}
            <div className="p-5 rounded-2xl bg-white border border-[#E2E7F0] space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h3 className="text-sm font-bold text-[#0B0D12] tracking-[-0.015em]">
                    {tx("Tổng quan toàn tài liệu", "Source Briefing Overview")}
                  </h3>
                  <p className="text-xs text-[#4B5565] mt-0.5">
                    {tx(
                      "Tóm tắt tổng thể, chủ đề cốt lõi và kịch bản giảng audio.",
                      "High-level synopsis, core themes, and spoken audio briefing script."
                    )}
                  </p>
                </div>
                <button
                  type="button"
                  disabled={!documentDetails?.file_name || isLoadingBriefing}
                  onClick={onGenerateBriefing}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-white hover:bg-[#EFF6FF] border border-[#CBD5E1] hover:border-[#2563EB] text-xs font-semibold text-[#0B0D12] hover:text-[#1D4ED8] whitespace-nowrap disabled:opacity-40 transition-colors"
                >
                  <FileText className="w-3.5 h-3.5" strokeWidth={1.75} />
                  <span>
                    {isLoadingBriefing
                      ? tx("Đang tổng hợp...", "Generating...")
                      : tx("Tạo Source Briefing", "Generate Briefing")}
                  </span>
                </button>
              </div>

              {briefing && (
                <div className="space-y-3 pt-3 border-t border-[#E2E7F0] text-xs text-[#0B0D12]">
                  {briefing.synopsis && <FormattedContent content={briefing.synopsis} />}
                  {briefing.key_themes.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {briefing.key_themes.map((theme, idx) => (
                        <span
                          key={idx}
                          className="px-2.5 py-1 rounded-lg bg-[#EFF6FF] border border-[#BFDBFE] text-[#1E3A8A] font-medium"
                        >
                          {theme}
                        </span>
                      ))}
                    </div>
                  )}
                  {briefing.podcast_script && (
                    <details className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E7F0]">
                      <summary className="cursor-pointer font-semibold text-[#1D4ED8]">
                        {tx("Xem kịch bản giảng tổng quan", "View Audio Briefing Script")}
                      </summary>
                      <div className="mt-2.5">
                        <FormattedContent content={briefing.podcast_script} />
                      </div>
                    </details>
                  )}
                </div>
              )}
            </div>
              </>
            )}
          </div>
        )}

        {displayedTab === "project" && (
          <div className="h-full min-h-0">
            <ProjectStudioPanel
              courseId={selectedCourseId || ""}
              courseTitle={activeCourse?.title}
              modeState={effectiveModeState}
              projectState={effectiveProjectState}
              workspaceOverride={projectWorkspaceOverride}
              disciplineCategory={effectiveDiscipline}
              sections={sections}
              selectedDocument={selectedDocument}
              selectedSection={selectedSection}
              graphData={graphData}
              activeMilestoneId={activeProjectMilestoneId}
              onSelectMilestone={onSelectProjectMilestone}
              highlightedCriterion={highlightedProjectCriterion}
              onClearHighlightedCriterion={onClearHighlightedProjectCriterion}
              onOpenProjectPanel={onOpenProjectPanel}
              onToggleProject={onToggleCourseProject}
              onSyncWorkspace={onSyncProjectStudio}
              onSaveDraft={onSaveProjectDraft}
              onSubmitDeliverable={onSubmitProjectDeliverable}
              onRemoveBuildingBlock={onRemoveProjectBuildingBlock}
              onExportPortfolio={onExportProjectPortfolio}
              onJumpToChapter={onJumpToChapterFromProject}
              onTelemetryChange={onProjectStudioTelemetryChange}
              onDraftDirtyChange={onProjectDraftDirtyChange}
            />
          </div>
        )}
      </div>

      {isProjectPanelOpen && selectedCourseId && (
        <CourseProjectPanel
          courseId={selectedCourseId}
          courseTitle={activeCourse?.title}
          modeState={effectiveModeState}
          projectState={effectiveProjectState}
          isUpdating={isUpdatingProject}
          onClose={() => onCloseProjectPanel?.()}
          onRefreshSuggestions={onRefreshProjectSuggestions}
          onSelectProject={onSelectCourseProject}
          onToggleProject={onToggleCourseProject}
          onOpenProjectStudio={() => {
            if (onOpenProjectStudioTab) {
              onOpenProjectStudioTab();
            } else {
              onOmniTabChange("project");
            }
            onCloseProjectPanel?.();
          }}
        />
      )}
      </div>
    </div>
  );
};
