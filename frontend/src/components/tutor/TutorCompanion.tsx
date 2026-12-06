import React, { useState, useRef, useEffect, useMemo } from "react";
import {
  AlertCircle,
  ArrowRight,
  BookDown,
  BookOpen,
  CheckCircle2,
  Compass,
  CornerDownRight,
  Globe,
  Hand,
  HelpCircle,
  Highlighter,
  History,
  Layers,
  Lightbulb,
  Mic,
  MicOff,
  PanelLeftClose,
  PauseCircle,
  PenTool,
  Pin,
  Play,
  Presentation,
  RotateCcw,
  ScanEye,
  Send,
  Sparkles,
  Target,
  Trash2,
  User,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import type { GuidedStepperState } from "../../hooks/useGuidedStepper";
import { truncateTelemetryText } from "../../utils/workspaceTelemetry";
import type {
  ActiveLessonSession,
  BoardActionItem,
  BoardSnapshotData,
  BoardStateData,
  ChatMessage,
  DepthMode,
  GradingResultData,
  ImplicitObservationPayload,
  KnowledgeGraphData,
  ParkedSectionSession,
  PrerequisiteCheckPayload,
  SectionDetail,
  SectionHandoverData,
  TutorSuggestionChip,
  VisualActionPayload,
} from "../../types";
import { FormattedContent } from "../common/FormattedContent";
import { KatexMath } from "../common/KatexMath";
import { LemmaAvatar } from "../common/LemmaAvatar";
import { ImplicitHintBanner } from "./ImplicitHintBanner";
import { useI18n, resolveConceptLabel as resolveBilingualConcept, type AppLanguage } from "../../i18n";
import { computeTutorStreamBlocks, type TutorStreamRenderBlock } from "../../utils/tutorStreamBlocks";
import type { PinToProjectBlockInput } from "../../utils/stage2CourseState";

const ENGLISH_HYDE_PREFIXES = [
  "what ",
  "how ",
  "why ",
  "which ",
  "when ",
  "where ",
  "explain ",
  "define ",
  "describe ",
];

function isLikelyEnglishQuestion(text: string): boolean {
  const low = text.trim().toLowerCase();
  return ENGLISH_HYDE_PREFIXES.some((prefix) => low.startsWith(prefix));
}

function isClarifyingQuestionDuringCheckpoint(q: string): boolean {
  const s = q.trim();
  if (!s) return false;
  if (/^(regarding |về ý )/i.test(s)) return true;
  if (
    s.endsWith("?") &&
    /^(can |could |would |what |why |how |where |when |show |give |explain |illustrate |cho |tại sao|vì sao|làm sao|như thế nào|ví dụ|giải thích)/i.test(s)
  ) {
    return true;
  }
  return false;
}

function truncateChipText(text: string, maxLen: number = 34): string {
  const clean = text.trim();
  if (clean.length <= maxLen) return clean;
  return `${clean.slice(0, maxLen - 1).trimEnd()}…`;
}

function formatHandoverSummary(raw: string): string {
  if (!raw) return "";
  return raw.replace(/((?:Công thức chốt|Key formulas):\s*)([^.]+)\./gi, (_m, prefix: string, group: string) => {
    const parts = group
      .split(";")
      .map((s) => s.trim())
      .filter(Boolean)
      .map((s) => (s.includes("$") ? s : `$${s}$`));
    return `${prefix}${parts.join(" · ")}.`;
  });
}

function sanitizeTutorProse(
  raw: string,
  tx: (vi: string, en: string) => string = (vi) => vi
): { cleanText: string; hasSidePopCta: boolean } {
  if (!raw) return { cleanText: "", hasSidePopCta: false };
  let hasSidePopCta = false;
  let text = raw.replace(
    /\[\[\s*(?:Đã hiểu,?\s*quay lại bài chính|Got it,?\s*back to main lesson)\s*\]\]/gi,
    () => {
      hasSidePopCta = true;
      return "";
    }
  );
  // Strip any leaked or truncated internal [[DIRECTIVE:...]] / raw checkpoint JSON tails
  text = text.replace(/\[\[\s*(?:BOARD_START|BOARD_END|BOARD_OP|BOARD|STEP|STAGE|CHECKPOINT|VISUAL_ACTION|SPAWN_SIMULATION|TOOL_CALL|LESSON_COMPLETE)[\s\S]*?(?:\]\]|$)/gi, "");
  text = text.replace(/\{[^{}]*"prompt_latex"\s*:[\s\S]*?\}\s*\]\]/g, "");
  text = text.replace(/`?sheet_side_[a-zA-Z0-9_]+`?/g, tx("tờ nháp phụ", "side scratchpad"));
  text = text.replace(
    /(?<!↗\s)`?#((?:blank|ex)_[a-zA-Z0-9_]+)`?(?!\s*\]\(board:)/g,
    (_m, bid: string) => `[↗ ${tx("Câu hỏi trên bảng", "Board Question")}](board:${bid})`
  );
  text = text.replace(/(?:Bước|Step)\s+`?#[a-zA-Z0-9_]+`?/gi, tx("Bước này", "This step"));
  return { cleanText: text.trim(), hasSidePopCta };
}

function resolveConceptDisplayLabel(
  conceptId: string,
  graphData?: KnowledgeGraphData | null,
  lang: AppLanguage = "vi"
): string {
  const clean = conceptId.trim();
  if (!clean || !graphData?.nodes?.length) return clean;
  const low = clean.toLowerCase();
  const matched = graphData.nodes.find(
    (n) =>
      n.id.toLowerCase() === low ||
      (n.canonical_name || "").toLowerCase() === low ||
      (n.label || "").toLowerCase() === low
  );
  return matched ? resolveBilingualConcept(matched, lang) : clean;
}

interface TutorCompanionProps {
  messages: ChatMessage[];
  prerequisiteCheck: PrerequisiteCheckPayload | null;
  activeSession: ActiveLessonSession | null;
  selectedSocraticBox: number[] | null;
  isThinking: boolean;
  thinkingStatusText?: string;
  isLessonStreaming?: boolean;
  isCollapsed?: boolean;
  isTtsEnabled?: boolean;
  onToggleTts?: () => void;
  onToggleCollapse?: () => void;
  onSendMessage: (
    query: string,
    mode?: "AUTO_QA" | "GLOBAL_QA" | "LOCAL_QA" | "LEARNING",
    opts?: { focusedElementId?: string }
  ) => void;
  onStreamLesson?: () => void;
  onInterruptLesson?: () => void;
  onResolvePrerequisites: (
    choice: "skip" | "probe" | "bridge",
    payload: PrerequisiteCheckPayload
  ) => void;
  onResumeLesson: (action: "answer" | "continue", studentReply?: string) => void;
  onRestartLesson: () => void;
  onReplayVisualAction?: (action: VisualActionPayload) => void;
  onSelectTimeTravel?: (snapshot: BoardSnapshotData) => void;
  onFocusBoardItem?: (itemId: string, sheetId?: string) => void;
  onExportStudySheet?: (fullNotes?: string, masteredConcepts?: string[]) => void;
  onAdvanceNextSubsection?: (nextStageIdx: number) => void;
  onAdvanceNextSection?: (nextSection: string) => void;
  onPopStackFrame?: () => void;
  selectedDocument?: string;
  selectedSection?: string;
  selectedCourse?: import("../../types").CourseWorkspaceItem | null;
  coursesCount?: number;
  onBackToCourseHub?: () => void;
  onSelectCourse?: (courseId: string, docId?: string) => void;
  onTriggerActionChip?: (chip: import("../../types").ProactiveActionChip) => void;
  onUserTypingBargeIn?: () => void;
  onOpenCourseUpload?: (mode: "create_course" | "add_to_course", courseId?: string) => void;
  depthMode?: DepthMode;
  courseViewMode?: "section" | "course";
  onSwitchCourseView?: (mode: "section" | "course") => void;
  handovers?: SectionHandoverData[];
  parkedSessions?: ParkedSectionSession[];
  onSelectSectionFromStack?: (section: string) => void;
  dueFsrsCount?: number;
  sections?: SectionDetail[];
  currentSectionDetail?: SectionDetail | null;
  currentBoardState?: BoardStateData | null;
  graphData?: KnowledgeGraphData | null;
  gradingResult?: GradingResultData | null;
  onOpenFsrsReview?: () => void;
  onOpenQuiz?: () => void;
  onOpenSimulation?: () => void;
  onClearSectionChat?: () => Promise<void> | void;
  onInputFocusChange?: (focused: boolean, hasDraft: boolean) => void;
  stepperState?: GuidedStepperState;
  onAdvanceGate?: () => void;
  anchoredBoardItem?: BoardActionItem | null;
  onClearBoardAnchor?: () => void;
  implicitObservation?: ImplicitObservationPayload | null;
  onAcceptImplicitHint?: () => void;
  onDismissImplicitHint?: () => void;
  suppressTestIds?: boolean;
  canPinToProject?: boolean;
  onPinToProjectBlock?: (block: PinToProjectBlockInput) => void;
}

const HIGHLIGHTS_STORAGE_KEY = "yl_theory_highlights";

export const TutorCompanion: React.FC<TutorCompanionProps> = ({
  messages,
  prerequisiteCheck,
  activeSession,
  selectedSocraticBox,
  isThinking,
  thinkingStatusText = "",
  isLessonStreaming = false,
  isCollapsed = false,
  isTtsEnabled = false,
  onToggleTts,
  onToggleCollapse,
  onSendMessage,
  onStreamLesson,
  onInterruptLesson,
  onResolvePrerequisites,
  onResumeLesson,
  onRestartLesson,
  onReplayVisualAction,
  onSelectTimeTravel,
  onFocusBoardItem,
  onExportStudySheet,
  onAdvanceNextSubsection,
  onAdvanceNextSection,
  onPopStackFrame,
  selectedDocument = "",
  selectedSection = "",
  selectedCourse = null,
  coursesCount = 0,
  onBackToCourseHub,
  onSelectCourse,
  onTriggerActionChip,
  onUserTypingBargeIn,
  onOpenCourseUpload,
  depthMode = "deep",
  courseViewMode = "section",
  onSwitchCourseView,
  handovers = [],
  parkedSessions = [],
  onSelectSectionFromStack,
  dueFsrsCount = 0,
  sections = [],
  currentSectionDetail = null,
  currentBoardState = null,
  graphData = null,
  gradingResult = null,
  onOpenFsrsReview,
  onOpenQuiz,
  onOpenSimulation,
  onClearSectionChat,
  onInputFocusChange,
  stepperState,
  onAdvanceGate,
  anchoredBoardItem = null,
  onClearBoardAnchor,
  implicitObservation = null,
  onAcceptImplicitHint,
  onDismissImplicitHint,
  suppressTestIds = false,
  canPinToProject = false,
  onPinToProjectBlock,
}) => {
  const { lang, tx } = useI18n();
  void depthMode;
  void onBackToCourseHub;
  const [inputQuery, setInputQuery] = useState("");
  const [dismissedChipState, setDismissedChipState] = useState<string>("");
  const [isVoiceActive, setIsVoiceActive] = useState(false);
  const [voiceNotice, setVoiceNotice] = useState<string | null>(null);
  const [confirmClearChat, setConfirmClearChat] = useState(false);
  const [isClearingChat, setIsClearingChat] = useState(false);
  const [highlightsByMsg, setHighlightsByMsg] = useState<Record<string, string[]>>(() => {
    try {
      const raw = localStorage.getItem(HIGHLIGHTS_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object") return parsed as Record<string, string[]>;
      }
    } catch {
      // ignore storage failure
    }
    return {};
  });
  const [selectionMenu, setSelectionMenu] = useState<{
    msgId: string;
    text: string;
    x: number;
    y: number;
  } | null>(null);
  const chatStreamRef = useRef<HTMLDivElement>(null);
  const tutorInputRef = useRef<HTMLInputElement | null>(null);
  const recognitionRef = useRef<any>(null);

  useEffect(() => {
    try {
      localStorage.setItem(HIGHLIGHTS_STORAGE_KEY, JSON.stringify(highlightsByMsg));
    } catch {
      // ignore storage failure
    }
  }, [highlightsByMsg]);

  useEffect(() => {
    if (!selectionMenu) return;
    const handleOutside = (ev: MouseEvent) => {
      const target = ev.target instanceof HTMLElement ? ev.target : null;
      if (target?.closest("#tutor-selection-popover")) return;
      setSelectionMenu(null);
    };
    window.addEventListener("mousedown", handleOutside);
    return () => window.removeEventListener("mousedown", handleOutside);
  }, [selectionMenu]);

  const handleChatSelectionMouseUp = () => {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || sel.rangeCount === 0) {
      setSelectionMenu(null);
      return;
    }
    const rawText = sel.toString().replace(/\s+/g, " ").trim();
    if (rawText.length < 3 || rawText.length > 260) {
      setSelectionMenu(null);
      return;
    }
    const anchorEl =
      sel.anchorNode instanceof HTMLElement
        ? sel.anchorNode
        : sel.anchorNode?.parentElement || null;
    const msgEl = anchorEl?.closest<HTMLElement>("[data-tutor-msg-id]");
    const msgId = msgEl?.dataset?.tutorMsgId;
    if (!msgId) {
      setSelectionMenu(null);
      return;
    }
    const rect = sel.getRangeAt(0).getBoundingClientRect();
    if (rect.width < 4 || rect.height < 4) {
      setSelectionMenu(null);
      return;
    }
    const clampedX = Math.max(96, Math.min(window.innerWidth - 165, rect.left + rect.width * 0.5));
    const clampedY = Math.max(56, rect.top - 44);
    setSelectionMenu({ msgId, text: rawText, x: clampedX, y: clampedY });
  };

  const isGlobalHub = !selectedCourse && !selectedDocument;
  const trimmedSelectedSection = selectedSection.trim();
  const isCourseTrunk = isGlobalHub || courseViewMode === "course" || !trimmedSelectedSection;
  const isInActiveSectionPop =
    !isCourseTrunk &&
    Boolean(activeSession) &&
    (!activeSession?.section || activeSession.section.trim() === trimmedSelectedSection);

  const primaryParkedSession = useMemo(
    () => parkedSessions.find((ps) => Boolean(ps.section)) || null,
    [parkedSessions]
  );

  const reopenPopTarget = primaryParkedSession?.section || trimmedSelectedSection || "";

  const streamBlocks = useMemo<TutorStreamRenderBlock[]>(
    () =>
      computeTutorStreamBlocks({
        messages,
        activeSession,
        handovers,
        parkedSessions,
        sections,
        currentSectionDetail,
        selectedSection: trimmedSelectedSection,
        isCourseTrunk,
        isGlobalHub,
        tx,
      }),
    [
      activeSession,
      currentSectionDetail,
      handovers,
      isCourseTrunk,
      isGlobalHub,
      messages,
      parkedSessions,
      sections,
      trimmedSelectedSection,
      tx,
    ]
  );

  const lastCourseTutorMsgId = useMemo(() => {
    if (!isCourseTrunk) return "";
    for (let i = streamBlocks.length - 1; i >= 0; i--) {
      const b = streamBlocks[i];
      if (b.kind === "message" && b.msg.role === "tutor" && !b.msg.metadata?.is_streaming) {
        return b.msg.id;
      }
    }
    return "";
  }, [isCourseTrunk, streamBlocks]);

  useEffect(() => {
    const el = chatStreamRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [messages, isThinking, prerequisiteCheck, activeSession, stepperState?.gateKind]);

  const toggleVoice = () => {
    setVoiceNotice(null);
    if (isVoiceActive) {
      if (recognitionRef.current) {
        recognitionRef.current.stop();
      }
      setIsVoiceActive(false);
      return;
    }

    const SpeechRecognition =
      (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;

    if (!SpeechRecognition) {
      setVoiceNotice(
        tx(
          "Trình duyệt hiện tại không hỗ trợ Web Speech API. Em hãy nhập câu hỏi bên dưới.",
          "Your browser does not support the Web Speech API. Type your question below."
        )
      );
      return;
    }

    try {
      const recognition = new SpeechRecognition();
      recognition.lang = lang === "en" ? "en-US" : "vi-VN";
      recognition.interimResults = true;
      recognition.continuous = false;

      recognition.onstart = () => setIsVoiceActive(true);
      recognition.onresult = (event: any) => {
        const transcript = Array.from(event.results)
          .map((result: any) => result[0].transcript)
          .join("");
        setInputQuery(transcript);
      };
      recognition.onerror = () => setIsVoiceActive(false);
      recognition.onend = () => setIsVoiceActive(false);

      recognitionRef.current = recognition;
      recognition.start();
    } catch {
      setIsVoiceActive(false);
      setVoiceNotice(
        tx(
          "Không thể khởi động micro. Vui lòng kiểm tra quyền truy cập micro.",
          "Could not start the microphone. Please check browser mic permissions."
        )
      );
    }
  };

  const contextualChips = useMemo<{
    stateKey: string;
    stateLabel: string;
    chips: TutorSuggestionChip[];
  }>(() => {
    // -1. Level 0 Global Hub (`Sảnh chính` — cross-course study advisor)
    if (isGlobalHub) {
      const chips: TutorSuggestionChip[] = [
        {
          id: "hub_compare",
          label: tx("Tổng quan & Lộ trình các môn", "Overview & Study sequence"),
          kind: "chat",
          prompt: tx(
            "Tổng hợp giúp em tiến độ các môn hiện có và gợi ý thứ tự học hiệu quả nhất nhé!",
            "Summarize my progress across all courses and suggest the best study order!"
          ),
        },
        {
          id: "hub_cross",
          label: tx("So sánh kiến thức liên môn", "Cross-course connections"),
          kind: "chat",
          prompt: tx(
            "Các môn học của em đang có những khái niệm nào liên kết chéo với nhau?",
            "What core concepts connect across my existing courses?"
          ),
        },
      ];
      if (dueFsrsCount > 0 && onOpenFsrsReview) {
        chips.push({
          id: "hub_fsrs",
          label: tx(`Ôn thẻ đến hạn (${dueFsrsCount})`, `Due FSRS (${dueFsrsCount})`),
          kind: "action",
          action: "open_fsrs",
        });
      }
      return {
        stateKey: `hub:${lang}:${coursesCount}:${dueFsrsCount}`,
        stateLabel: tx("Sảnh chính", "Course Hub"),
        chips: chips.slice(0, 3),
      };
    }

    // 0. Course Trunk (`Mạch chính` / `Course Trunk` — Frame 0): Course-wide guidance & 1-click Pop entry
    if (isCourseTrunk) {
      const chips: TutorSuggestionChip[] = [];
      if (reopenPopTarget && onSelectSectionFromStack) {
        chips.push({
          id: "course_reopen_pop",
          label: primaryParkedSession
            ? `${tx("Tiếp tục Pop:", "Resume Pop:")} ${truncateChipText(reopenPopTarget, 22)}`
            : `${tx("Vào Pop:", "Open Pop:")} ${truncateChipText(reopenPopTarget, 22)}`,
          kind: "action",
          action: "reopen_pop",
        });
      }
      chips.push({
        id: "course_connect",
        label: tx("Liên kết các mục đã học", "Connect studied sections"),
        kind: "chat",
        prompt: tx(
          "Tóm tắt ngắn gọn mối liên hệ cốt lõi giữa các mục trong tài liệu này giúp em nhé!",
          "Summarize the core conceptual links connecting the sections in this document."
        ),
      });
      if (dueFsrsCount > 0 && onOpenFsrsReview) {
        chips.push({
          id: "course_fsrs",
          label: tx(`Ôn thẻ đến hạn (${dueFsrsCount})`, `Due FSRS (${dueFsrsCount})`),
          kind: "action",
          action: "open_fsrs",
        });
      } else {
        chips.push({
          id: "course_synth",
          label: tx("Câu hỏi xuyên chương", "Cross-chapter check"),
          kind: "chat",
          prompt: tx(
            "Đặt cho em 1 câu hỏi tư duy kết nối kiến thức giữa các mục trong môn học này nhé!",
            "Ask me one synthesis question connecting ideas across multiple sections of this course."
          ),
        });
      }
      return {
        stateKey: `course:${lang}:${reopenPopTarget}:${dueFsrsCount}`,
        stateLabel: tx("Mạch chính", "Course Trunk"),
        chips: chips.slice(0, 3),
      };
    }

    const secName = currentSectionDetail?.section || "";
    const entities = currentSectionDetail?.main_entities || [];
    const entitySet = new Set(entities.map((e) => e.toLowerCase()));

    // 1. Paused Socratic Checkpoint or Active Call-Stack Side Branch (ONLY inside active Section Pop)
    if (isInActiveSectionPop && activeSession) {
      if (activeSession.active_frame?.frame_type === "side") {
        const chips: TutorSuggestionChip[] = [
          {
            id: "side_example",
            label: tx("Ví dụ số nhỏ 2×2 trên nháp phụ", "Small 2×2 example on side pad"),
            kind: "chat",
            prompt: tx(
              "Cho em 1 ví dụ số nhỏ 2×2 trên nháp phụ để dễ hình dung nhé!",
              "Walk me through a concrete 2×2 numerical example on the side scratchpad!"
            ),
          },
          {
            id: "side_intuition",
            label: tx("Giải thích trực quan bước đang vướng", "Intuitive step explanation"),
            kind: "chat",
            prompt: tx(
              "Giải thích trực quan bước biến đổi em đang vướng ở nhánh phụ này.",
              "Explain intuitively why this step works right here in the side branch."
            ),
          },
        ];
        if (onPopStackFrame) {
          chips.push({
            id: "side_pop",
            label: tx("Đã hiểu, quay lại bài chính", "Got it, back to lesson"),
            kind: "action",
            action: "pop_stack",
          });
        }
        return {
          stateKey: `side:${lang}:${secName}:${activeSession.active_frame.topic}`,
          stateLabel: tx("Đang ở nhánh phụ", "Side Branch"),
          chips: chips.slice(0, 3),
        };
      }

      return {
        stateKey: `paused:${lang}:${secName}:${activeSession.current_step_idx}`,
        stateLabel: tx("Gỡ bí checkpoint", "Checkpoint Hint"),
        chips: [
          {
            id: "ckpt_hint",
            label: tx("Xin gợi ý nhỏ (chưa giải luôn)", "Small hint (no spoiler)"),
            kind: "action",
            action: "hint_checkpoint",
          },
          {
            id: "ckpt_example",
            label: tx("Minh họa bằng ví dụ nhỏ", "Small example"),
            kind: "chat",
            prompt: tx(
              "Minh họa câu hỏi checkpoint này bằng một ví dụ cụ thể nhỏ trên nháp phụ nhé!",
              "Illustrate this checkpoint question with a small concrete example on a side sheet!"
            ),
          },
          {
            id: "ckpt_meaning",
            label: tx("Ý nghĩa trực quan là gì?", "What is the intuition?"),
            kind: "chat",
            prompt: tx(
              "Giải thích ngắn gọn ý nghĩa trực quan của khái niệm Thầy vừa hỏi nhé!",
              "Explain concisely the geometric or intuitive meaning behind this checkpoint concept."
            ),
          },
        ],
      };
    }

    // 2. Active Misconception / Quiz Weak Concepts / Due Graph-FSRS Cards
    const sectionNodes = (graphData?.nodes || []).filter(
      (n) =>
        entitySet.has(n.id.toLowerCase()) ||
        entitySet.has((n.canonical_name || "").toLowerCase())
    );
    const miscNode =
      sectionNodes.find((n) => n.has_misconception) ||
      (graphData?.nodes || []).find((n) => n.has_misconception);
    const weakConceptId = gradingResult?.weak_concepts?.[0] || miscNode?.id || "";

    if (miscNode || dueFsrsCount > 0 || (gradingResult?.weak_concepts?.length || 0) > 0) {
      const weakLabel = weakConceptId
        ? resolveConceptDisplayLabel(weakConceptId, graphData, lang)
        : tx("điểm dễ nhầm vừa gặp", "recent weak concept");
      const targetEdge = (graphData?.edges || []).find(
        (e) =>
          e.label === "VERSUS" &&
          (entitySet.size === 0 ||
            entitySet.has(e.source.toLowerCase()) ||
            entitySet.has(e.target.toLowerCase()))
      );
      const chips: TutorSuggestionChip[] = [
        {
          id: "rem_clarify",
          label: `${tx("Gỡ rối:", "Clarify:")} ${truncateChipText(weakLabel, 24)}`,
          kind: "chat",
          prompt: tx(
            `Gỡ rối giúp em chỗ dễ nhầm về "${weakLabel}" và chỉ ra lỗi sai hay gặp nhất nhé!`,
            `Clarify "${weakLabel}" for me and point out the most common mistake!`
          ),
        },
        targetEdge
          ? {
              id: "rem_versus",
              label: `${tx("Phân biệt", "Compare")} ${truncateChipText(
                resolveConceptDisplayLabel(targetEdge.source, graphData, lang),
                14
              )} vs ${truncateChipText(
                resolveConceptDisplayLabel(targetEdge.target, graphData, lang),
                14
              )}`,
              kind: "chat",
              prompt: tx(
                `Phân biệt rõ "${resolveConceptDisplayLabel(targetEdge.source, graphData, lang)}" và "${resolveConceptDisplayLabel(targetEdge.target, graphData, lang)}" để em không nhầm lại.`,
                `Contrast "${resolveConceptDisplayLabel(targetEdge.source, graphData, lang)}" vs "${resolveConceptDisplayLabel(targetEdge.target, graphData, lang)}" clearly so I don't mix them up.`
              ),
            }
          : {
              id: "rem_drill",
              label: tx("Bài tập ngắn trên bảng", "Quick board drill"),
              kind: "chat",
              prompt: tx(
                `Cho em 1 câu bài tập ngắn trên bảng để kiểm chứng lại "${weakLabel}" nhé!`,
                `Give me one short drill exercise on the board to check "${weakLabel}".`
              ),
            },
      ];
      if (dueFsrsCount > 0 && onOpenFsrsReview) {
        chips.push({
          id: "rem_fsrs",
          label: tx(`Ôn FSRS (${dueFsrsCount})`, `FSRS (${dueFsrsCount})`),
          kind: "action",
          action: "open_fsrs",
        });
      } else if (onOpenQuiz) {
        chips.push({
          id: "rem_quiz",
          label: tx("Làm Trắc nghiệm", "Take Quiz"),
          kind: "action",
          action: "open_quiz",
        });
      }
      return {
        stateKey: `rem:${lang}:${secName}:${dueFsrsCount}:${weakConceptId}`,
        stateLabel: tx("Củng cố & Gỡ rối", "Review & Clarify"),
        chips: chips.slice(0, 3),
      };
    }

    // 3. Completed Section (Summary card emitted or all main concepts learned)
    const hasSummary = messages.some(
      (m) =>
        m.metadata?.is_summary_card &&
        (!secName || m.metadata.summary_card?.section === secName)
    );
    const allMainLearned =
      entities.length > 0 &&
      sectionNodes.length > 0 &&
      sectionNodes.every((n) => n.learned);

    if (secName && (hasSummary || allMainLearned)) {
      const nextSec = currentSectionDetail?.next_section || "";
      const askedSet = new Set(
        messages
          .filter((m) => m.role === "user")
          .map((m) => m.content.trim().toLowerCase())
      );
      const gapHyde = (currentSectionDetail?.questions || []).find((q) => {
        const trimmed = q.trim();
        if (!trimmed || askedSet.has(trimmed.toLowerCase())) return false;
        return lang === "en" ? isLikelyEnglishQuestion(trimmed) : !isLikelyEnglishQuestion(trimmed);
      });
      const firstEntityLabel = entities[0]
        ? resolveConceptDisplayLabel(entities[0], graphData, lang)
        : secName;

      const chips: TutorSuggestionChip[] = [
        nextSec
          ? {
              id: "done_bridge",
              label: `${tx("Nối sang:", "Bridge to:")} ${truncateChipText(nextSec, 22)}`,
              kind: "chat",
              prompt: tx(
                `Mục "${secName}" nối sang "${nextSec}" như thế nào?`,
                `How does "${secName}" lead into "${nextSec}"?`
              ),
            }
          : {
              id: "done_map",
              label: tx("Tổng hợp sơ đồ chốt mục", "Board recap map"),
              kind: "chat",
              prompt: tx(
                `Tổng hợp sơ đồ các ý cốt lõi của mục "${secName}" lên bảng nháp giúp em nhé!`,
                `Summarize the key takeaways of "${secName}" as a concept map on the board!`
              ),
            },
        gapHyde
          ? {
              id: "done_gap",
              label: truncateChipText(gapHyde, 32),
              kind: "chat",
              prompt: gapHyde,
            }
          : {
              id: "done_edge",
              label: tx("Khi nào điều kiện bị suy biến?", "When does it break down?"),
              kind: "chat",
              prompt: tx(
                `Khi nào điều kiện của "${firstEntityLabel}" bị suy biến hoặc không áp dụng được?`,
                `When do edge cases or degeneracy break "${firstEntityLabel}"?`
              ),
            },
      ];
      if ((gradingResult?.score ?? -1) >= 0.8 && onOpenSimulation) {
        chips.push({
          id: "done_sim",
          label: tx("Mở mô phỏng", "Open Simulation"),
          kind: "action",
          action: "open_simulation",
        });
      } else if (onOpenQuiz) {
        chips.push({
          id: "done_quiz",
          label: tx("Kiểm tra nhanh", "Quick Quiz"),
          kind: "action",
          action: "open_quiz",
        });
      }
      return {
        stateKey: `done:${lang}:${secName}:${nextSec}:${Boolean(gradingResult)}`,
        stateLabel: tx("Mở rộng & Chốt mục", "Synthesize & Next"),
        chips: chips.slice(0, 3),
      };
    }

    // 4. Pre-learning / Opening Section
    if (secName) {
      const unlearned = currentSectionDetail?.unlearned_prerequisites || [];
      const localizedHyde = (currentSectionDetail?.questions || []).find((q) => {
        const trimmed = q.trim();
        if (!trimmed) return false;
        return lang === "en" ? isLikelyEnglishQuestion(trimmed) : !isLikelyEnglishQuestion(trimmed);
      });
      const prereqLabel = unlearned[0]
        ? resolveConceptDisplayLabel(unlearned[0], graphData, lang)
        : "";
      const chips: TutorSuggestionChip[] = [
        prereqLabel
          ? {
              id: "pre_prereq",
              label: `${tx("Ôn nền:", "Prerequisite:")} ${truncateChipText(prereqLabel, 24)}`,
              kind: "chat",
              prompt: tx(
                `Ôn nhanh 2 phút kiến thức nền: ${prereqLabel}`,
                `Give me a 2-minute refresher on prerequisite: ${prereqLabel}`
              ),
            }
          : localizedHyde
            ? {
                id: "pre_hyde",
                label: truncateChipText(localizedHyde, 32),
                kind: "chat",
                prompt: localizedHyde,
              }
            : {
                id: "pre_intuition",
                label: tx("Ý tưởng trực quan cốt lõi?", "Core intuition?"),
                kind: "chat",
                prompt: tx(
                  `Ý tưởng trực quan cốt lõi của "${secName}" là gì?`,
                  `What is the core intuition behind "${secName}"?`
                ),
              },
        {
          id: "pre_example",
          label: tx("Cho ví dụ thực tế gần gũi", "Concrete real-world example"),
          kind: "chat",
          prompt: tx(
            "Cho em 1 ví dụ thực tế gần gũi trước khi vào công thức nhé!",
            "Give me one relatable real-world example before diving into the formulas!"
          ),
        },
      ];
      if (onStreamLesson) {
        chips.push({
          id: "pre_start",
          label: tx("Bắt đầu giảng bài", "Start Lesson"),
          kind: "action",
          action: "start_lesson",
        });
      }
      return {
        stateKey: `pre:${lang}:${secName}:${prereqLabel}:${Boolean(localizedHyde)}`,
        stateLabel: tx("Khởi động mục học", "Start Section"),
        chips: chips.slice(0, 3),
      };
    }

    return { stateKey: "empty", stateLabel: "", chips: [] };
  }, [
    activeSession,
    coursesCount,
    currentSectionDetail,
    dueFsrsCount,
    gradingResult,
    graphData,
    isCourseTrunk,
    isGlobalHub,
    isInActiveSectionPop,
    lang,
    messages,
    onOpenFsrsReview,
    onOpenQuiz,
    onOpenSimulation,
    onPopStackFrame,
    onSelectSectionFromStack,
    onStreamLesson,
    primaryParkedSession,
    reopenPopTarget,
    tx,
  ]);

  const handleChipClick = (chip: TutorSuggestionChip) => {
    if (chip.kind === "chat" && chip.prompt) {
      onSendMessage(chip.prompt, "AUTO_QA");
      return;
    }
    switch (chip.action) {
      case "reopen_pop":
        if (reopenPopTarget && onSelectSectionFromStack) {
          onSelectSectionFromStack(reopenPopTarget);
        } else {
          onSwitchCourseView?.("section");
        }
        break;
      case "start_lesson":
        onStreamLesson?.();
        break;
      case "hint_checkpoint":
        onResumeLesson(
          "answer",
          tx(
            "Thầy cho em một gợi ý nhỏ (hint) để em tự suy nghĩ tiếp nhé, chưa cần giải luôn ạ.",
            "Give me a small hint so I can keep reasoning without spoiling the final answer."
          )
        );
        break;
      case "pop_stack":
        onPopStackFrame?.();
        break;
      case "open_fsrs":
        onOpenFsrsReview?.();
        break;
      case "open_quiz":
        onOpenQuiz?.();
        break;
      case "open_simulation":
        onOpenSimulation?.();
        break;
    }
  };

  const isCheckpointReplyMode = Boolean(
    isInActiveSectionPop &&
      activeSession &&
      (!activeSession.pending_blank || Boolean(activeSession.target_figure_id))
  );

  const canSubmitComposer = isCheckpointReplyMode
    ? (Boolean(inputQuery.trim()) || Boolean(selectedSocraticBox)) && !isThinking
    : Boolean(inputQuery.trim()) && !isThinking;

  useEffect(() => {
    if (anchoredBoardItem?.id && !isCollapsed) {
      tutorInputRef.current?.focus();
    }
  }, [anchoredBoardItem?.id, isCollapsed]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSubmitComposer) return;
    if (
      isCheckpointReplyMode &&
      (Boolean(selectedSocraticBox) || !isClarifyingQuestionDuringCheckpoint(inputQuery))
    ) {
      onResumeLesson("answer", inputQuery.trim());
    } else if (anchoredBoardItem) {
      onSendMessage(inputQuery.trim(), "LOCAL_QA", {
        focusedElementId: anchoredBoardItem.id,
      });
      onClearBoardAnchor?.();
    } else {
      onSendMessage(inputQuery.trim(), "AUTO_QA");
    }
    setInputQuery("");
    onInputFocusChange?.(false, false);
  };

  if (isCollapsed) {
    return null;
  }

  return (
    <div className="flex flex-col h-full bg-[var(--surface-primary)]">
      {/* Slim Seminar Header (h-11) */}
      <div className="h-11 px-4 border-b border-[var(--border-hairline)] bg-[var(--surface-primary)] flex items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-2.5 min-w-0">
          <LemmaAvatar size="sm" shape="circle" />
          <div className="flex items-baseline gap-2 min-w-0">
            <h3 className="text-sm font-semibold text-[var(--ink-primary)] tracking-[-0.01em] truncate">
              Lemma
            </h3>
            <span className="text-[11px] text-[var(--ink-muted)] truncate hidden sm:inline">
              {isVoiceActive
                ? tx("Đang nghe...", "Listening...")
                : isThinking
                  ? tx("Đang soạn ý...", "Thinking...")
                  : isLessonStreaming
                    ? tx("Đang giảng bài...", "Teaching...")
                    : tx("Gia sư · Sẵn sàng", "Tutor · Ready")}
            </span>
          </div>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          <div className="flex items-center gap-0.5 h-5 px-1.5" aria-hidden="true">
            <span className={`inline-block w-0.5 rounded-full bg-[var(--ink-primary)] transition-all ${isVoiceActive || isThinking || isLessonStreaming ? "animate-wave-bar h-3.5" : "h-1.5"}`} />
            <span className={`inline-block w-0.5 rounded-full bg-[var(--accent-ink)] transition-all ${isVoiceActive || isThinking || isLessonStreaming ? "animate-wave-bar h-3.5" : "h-2.5"}`} />
            <span className={`inline-block w-0.5 rounded-full bg-[var(--ink-primary)] transition-all ${isVoiceActive || isThinking || isLessonStreaming ? "animate-wave-bar h-4" : "h-1"}`} />
            <span className={`inline-block w-0.5 rounded-full bg-[var(--accent-ring)] transition-all ${isVoiceActive || isThinking || isLessonStreaming ? "animate-wave-bar h-2.5" : "h-2"}`} />
          </div>
          {onToggleTts && (
            <button
              type="button"
              onClick={onToggleTts}
              aria-label={isTtsEnabled ? tx("Tắt giọng đọc Thầy", "Mute tutor voice") : tx("Bật giọng đọc từng dòng", "Enable line-by-line voice")}
              title={isTtsEnabled ? tx("Đang bật giọng đọc theo bảng", "Board narration active") : tx("Bật giọng đọc từng dòng", "Enable line-by-line voice")}
              className={`p-1.5 rounded-lg transition-colors ${
                isTtsEnabled
                  ? "bg-[var(--accent-soft)] text-[var(--accent-ink)]"
                  : "text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--surface-subtle)]"
              }`}
            >
              {isTtsEnabled ? (
                <Volume2 className="w-3.5 h-3.5" strokeWidth={1.75} />
              ) : (
                <VolumeX className="w-3.5 h-3.5" strokeWidth={1.75} />
              )}
            </button>
          )}
          {onClearSectionChat && messages.length > 0 && !isLessonStreaming && !isThinking && (
            <button
              type="button"
              onClick={() => setConfirmClearChat((v) => !v)}
              aria-label={tx("Dọn lịch sử chat mục này", "Clear section chat history")}
              title={tx("Dọn lịch sử chat mục này (giữ nguyên tiến độ & FSRS)", "Clear section chat history (keeps progress & FSRS)")}
              className={`p-1.5 rounded-lg transition-colors ${
                confirmClearChat
                  ? "bg-rose-500/15 text-rose-600"
                  : "text-[var(--ink-secondary)] hover:text-rose-600 hover:bg-rose-500/10"
              }`}
            >
              <Trash2 className="w-3.5 h-3.5" strokeWidth={1.75} />
            </button>
          )}
          {onToggleCollapse && (
            <button
              type="button"
              onClick={onToggleCollapse}
              title={tx("Thu gọn cột Gia sư", "Collapse Tutor Panel")}
              className="p-1.5 rounded-lg text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--surface-subtle)] transition-colors"
            >
              <PanelLeftClose className="w-3.5 h-3.5" strokeWidth={1.75} />
            </button>
          )}
        </div>
      </div>

      {/* Conditional Slim Call-Stack Strip (only in Side Branch or Course Trunk with a resumable Pop) */}
      {isInActiveSectionPop &&
        activeSession?.active_frame?.frame_type === "side" &&
        onPopStackFrame ? (
        <div className="px-4 py-1.5 border-b border-[var(--border-hairline)] bg-[var(--surface-subtle)] flex items-center justify-between gap-2 text-xs shrink-0">
          <span className="inline-flex items-center gap-1.5 font-medium text-[var(--accent-ink)] truncate">
            <CornerDownRight className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} />
            <span className="truncate">
              {tx("Nhánh phụ", "Side Branch")}
              {activeSession.active_frame.topic ? ` · ${activeSession.active_frame.topic}` : ""}
            </span>
          </span>
          <button
            type="button"
            onClick={onPopStackFrame}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-[var(--accent-ink)] text-white text-[11px] font-semibold whitespace-nowrap transition-opacity hover:opacity-90 shrink-0"
          >
            <CheckCircle2 className="w-3 h-3 shrink-0" strokeWidth={1.75} />
            <span>{tx("Quay lại bài chính", "Back to main lesson")}</span>
          </button>
        </div>
      ) : !isGlobalHub && isCourseTrunk && Boolean(reopenPopTarget) ? (
        <div className="px-4 py-1.5 border-b border-[var(--border-hairline)] bg-[var(--surface-subtle)] flex items-center justify-between gap-2 text-xs shrink-0">
          <span className="inline-flex items-center gap-1.5 font-medium text-[var(--ink-secondary)] truncate">
            <Layers className="w-3.5 h-3.5 text-[var(--accent-ink)] shrink-0" strokeWidth={1.75} />
            <span className="truncate">{tx("Mạch chính toàn môn", "Course Main Trunk")}</span>
          </span>
          <button
            type="button"
            onClick={() => {
              if (onSelectSectionFromStack) {
                onSelectSectionFromStack(reopenPopTarget);
              } else {
                onSwitchCourseView?.("section");
              }
            }}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-[var(--ink-primary)] text-[var(--surface-primary)] text-[11px] font-semibold whitespace-nowrap transition-opacity hover:opacity-90 shrink-0"
          >
            <span>
              {primaryParkedSession
                ? tx(
                    `Tiếp tục Pop: ${truncateChipText(reopenPopTarget, 18)}`,
                    `Resume Pop: ${truncateChipText(reopenPopTarget, 18)}`
                  )
                : tx(
                    `Mở Pop: ${truncateChipText(reopenPopTarget, 20)}`,
                    `Open Pop: ${truncateChipText(reopenPopTarget, 20)}`
                  )}
            </span>
            <ArrowRight className="w-3 h-3 shrink-0" strokeWidth={1.75} />
          </button>
        </div>
      ) : null}

      {/* Inline Scoped Chat Cleanup Confirmation */}
      {confirmClearChat && messages.length > 0 && onClearSectionChat && (
        <div className="px-4 py-2 bg-rose-500/10 border-b border-rose-500/30 flex items-center justify-between gap-2 text-xs shrink-0">
          <span className="text-rose-700 font-medium">
            {tx("Xóa lịch sử chat mục này? Tiến độ & FSRS vẫn giữ nguyên.", "Clear chat history for this section? Progress & FSRS stay intact.")}
          </span>
          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              disabled={isClearingChat}
              onClick={async () => {
                setIsClearingChat(true);
                try {
                  await onClearSectionChat();
                  setConfirmClearChat(false);
                } finally {
                  setIsClearingChat(false);
                }
              }}
              className="px-2.5 py-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-[11px] font-semibold whitespace-nowrap disabled:opacity-50"
            >
              {isClearingChat ? tx("Đang dọn...", "Clearing...") : tx("Xóa chat", "Clear chat")}
            </button>
            <button
              type="button"
              onClick={() => setConfirmClearChat(false)}
              className="px-2 py-1 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border-hairline)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] text-[11px]"
            >
              {tx("Hủy", "Cancel")}
            </button>
          </div>
        </div>
      )}

      {/* Live Streaming Barge-In Bar */}
      {isLessonStreaming &&
        onInterruptLesson &&
        (!stepperState?.gateKind || stepperState.gateKind === "none") && (
        <div className="px-4 py-2 bg-[var(--accent-soft)] border-b border-[var(--border-hairline)] flex items-center justify-between gap-2 shrink-0">
          <span className="text-xs font-medium text-[var(--accent-ink)] flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-[var(--accent-ink)] animate-ping shrink-0" />
            <span>{tx("Thầy đang giảng trực tiếp trên bảng...", "Tutor is writing & teaching live on the board...")}</span>
          </span>
          <button
            type="button"
            onClick={onInterruptLesson}
            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[var(--ink-primary)] hover:bg-[var(--accent-ink)] text-xs font-semibold text-[var(--surface-primary)] whitespace-nowrap transition-all duration-150 active:scale-[0.985]"
          >
            <Hand className="w-3.5 h-3.5" strokeWidth={1.75} />
            <span>{tx("Khoan đã Thầy", "Hold on")}</span>
          </button>
        </div>
      )}

      {/* Chat Stream */}
      <div
        ref={chatStreamRef}
        onMouseUp={handleChatSelectionMouseUp}
        onScroll={() => setSelectionMenu(null)}
        className="flex-1 min-h-0 px-4 py-4 overflow-y-auto bg-[var(--bg-canvas)]"
      >
        <div className="max-w-[640px] mx-auto w-full space-y-4 h-full">
        {streamBlocks.length === 0 && !isInActiveSectionPop ? (
          <div className="h-full flex flex-col items-center justify-center text-center p-6">
            <LemmaAvatar size="lg" shape="circle" className="mb-3 shadow-sm" />
            <div className="inline-flex items-center justify-center gap-2 mb-1.5">
              <Compass className="w-5 h-5 text-[var(--accent-ink)] shrink-0" strokeWidth={1.75} />
              <h4 className="font-monograph text-lg font-medium text-[var(--ink-primary)] tracking-[-0.015em]">
                {isGlobalHub
                  ? tx("Sảnh chính · Cố vấn đa môn", "Course Hub · Study Advisor")
                  : courseViewMode === "course"
                    ? tx("Mạch chính toàn môn", "Course Main Trunk")
                    : tx("Lemma sẵn sàng cùng em", "Lemma is ready with you")}
              </h4>
            </div>
            <p className="text-xs text-[var(--ink-secondary)] max-w-xs leading-relaxed">
              {isGlobalHub
                ? tx(
                    "Hỏi về lộ trình giữa các môn học, so sánh khái niệm xuyên thư viện, hoặc gõ 'Mở môn ...' để vào ngay bài học.",
                    "Ask about your study roadmap across courses, compare topics, or type 'Open course ...' to jump straight in."
                  )
                : courseViewMode === "course"
                  ? tx("Đặt câu hỏi kết nối kiến thức xuyên các file/chương trong môn hoặc chọn một mục để mở Pop học tiếp.", "Ask cross-chapter or cross-file questions in this course, or open a section Pop.")
                  : tx("Chọn một lối bắt đầu ở bảng bên phải hoặc đặt bất kỳ câu hỏi nào bên dưới.", "Choose a starting path on the board or ask any question below.")}
            </p>
            {selectedCourse && selectedCourse.documents.length === 0 && onOpenCourseUpload && (
              <button
                type="button"
                onClick={() => onOpenCourseUpload("add_to_course", selectedCourse.course_id)}
                className="mt-3 px-3.5 py-1.5 rounded-full bg-[var(--ink-primary)] text-[var(--surface-primary)] text-xs font-semibold transition-opacity hover:opacity-90"
              >
                {tx("+ Nạp tài liệu vào môn", "+ Add files to course")}
              </button>
            )}
          </div>
        ) : (
          streamBlocks.map((block) => {
            if (block.kind === "milestone") {
              return (
                <div
                  key={block.key}
                  className="rounded-xl bg-[var(--surface-elevated)] border border-[var(--border-hairline)] px-3.5 py-3 space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--ink-primary)] min-w-0">
                      <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" strokeWidth={1.75} />
                      <span className="truncate">{tx("Đã chốt mục:", "Completed:")} {block.section}</span>
                    </span>
                    {onSelectSectionFromStack && (
                      <button
                        type="button"
                        onClick={() => onSelectSectionFromStack(block.section)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-[var(--accent-soft)] hover:bg-[var(--accent-ink)] text-xs font-semibold text-[var(--accent-ink)] hover:text-white whitespace-nowrap transition-colors shrink-0"
                      >
                        <span>
                          {block.turnCount > 0 ? tx(`Xem lại Pop (${block.turnCount})`, `Review Pop (${block.turnCount})`) : tx("Mở Pop", "Open Pop")}
                        </span>
                        <ArrowRight className="w-3 h-3 shrink-0" strokeWidth={1.75} />
                      </button>
                    )}
                  </div>
                  {block.handover.summary_text && (
                    <div className="text-xs text-[var(--ink-secondary)] leading-relaxed">
                      <FormattedContent content={formatHandoverSummary(block.handover.summary_text)} />
                    </div>
                  )}
                </div>
              );
            }

            if (block.kind === "parked_pop") {
              return (
                <div
                  key={block.key}
                  className="rounded-xl bg-[var(--surface-elevated)] border border-[var(--border-hairline)] px-3.5 py-3 flex items-center justify-between gap-3"
                >
                  <div className="min-w-0 space-y-0.5">
                    <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--ink-primary)] truncate">
                      <PauseCircle className="w-4 h-4 text-[var(--accent-ink)] shrink-0" strokeWidth={1.75} />
                      <span className="truncate">{tx("Pop đang học dở:", "Paused Pop:")} {block.parked.section}</span>
                    </span>
                    <p className="text-xs text-[var(--ink-secondary)]">
                      {tx(
                        `Đang dừng ở Chặng ${block.parked.current_step_idx}/${block.parked.total_steps}`,
                        `Paused at Stage ${block.parked.current_step_idx}/${block.parked.total_steps}`
                      )}
                      {block.turnCount > 0 ? tx(` · ${block.turnCount} lượt trao đổi trong Pop`, ` · ${block.turnCount} turns inside Pop`) : ""}
                    </p>
                  </div>
                  {onSelectSectionFromStack && (
                    <button
                      type="button"
                      onClick={() => onSelectSectionFromStack(block.parked.section)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full bg-[var(--ink-primary)] text-[var(--surface-primary)] text-xs font-semibold whitespace-nowrap transition-opacity hover:opacity-90 shrink-0"
                    >
                      <span>{tx("Tiếp tục Pop", "Resume Pop")}</span>
                      <ArrowRight className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} />
                    </button>
                  )}
                </div>
              );
            }

            const msg = block.msg;
            const sanitized = msg.role !== "user" ? sanitizeTutorProse(msg.content, tx) : { cleanText: msg.content, hasSidePopCta: false };
            const hasBoardMutations = (msg.metadata?.board_actions?.length || 0) > 0;
            const showCrossScopeFooter =
              msg.metadata?.scope_tier === "library" ||
              (msg.metadata?.matched_sections?.length || 0) > 0;
            const showCourseReopenCta =
              isCourseTrunk &&
              Boolean(reopenPopTarget) &&
              Boolean(onSelectSectionFromStack) &&
              msg.id === lastCourseTutorMsgId;
            return (
            <div
              key={msg.id}
              className={`group flex items-start gap-2.5 ${msg.role === "user" ? "flex-row-reverse" : "flex-row"}`}
            >
              {msg.role === "user" ? (
                <div className="w-6 h-6 rounded-full flex items-center justify-center shrink-0 mt-0.5 bg-[var(--accent-ink)] text-white">
                  <User className="w-3 h-3" strokeWidth={1.75} />
                </div>
              ) : (
                <LemmaAvatar size="xs" shape="circle" className="mt-0.5" />
              )}

              <div
                data-tutor-msg-id={msg.role !== "user" ? msg.id : undefined}
                className={`max-w-[89%] px-3.5 py-2.5 text-xs leading-relaxed ${
                  msg.role === "user"
                    ? "rounded-2xl rounded-tr-sm bg-[var(--ink-primary)] text-[var(--surface-primary)]"
                    : "rounded-2xl rounded-tl-sm bg-[var(--surface-elevated)] border border-[var(--border-hairline)] text-[var(--ink-primary)] select-text"
                }`}
              >
                {msg.role !== "user" && Boolean(msg.metadata?.delegated_from_section) && (
                  <div className="mb-2 inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-[#EFF6FF] text-xs font-semibold text-[#1D4ED8]">
                    <Globe className="w-3 h-3 shrink-0" strokeWidth={1.75} />
                    <span>
                      {isCourseTrunk
                        ? tx(`Hỏi từ Pop: ${msg.metadata?.delegated_from_section}`, `Asked from Pop: ${msg.metadata?.delegated_from_section}`)
                        : tx("Đã đối chiếu Mạch chính toàn môn", "Synced with Course Main Trunk")}
                    </span>
                  </div>
                )}

                {msg.metadata?.is_streaming &&
                  !msg.metadata?.is_summary_card &&
                  !msg.metadata?.is_return_digest &&
                  (!stepperState?.gateKind || stepperState.gateKind === "none") && (
                  <div className="mb-1 flex items-center gap-1.5 text-xs text-[#1D4ED8] font-medium">
                    <span className="inline-block w-1.5 h-1.5 rounded-full bg-[#1D4ED8] animate-ping" />
                    <span>{tx("Đang trả lời...", "Responding...")}</span>
                  </div>
                )}

                {msg.metadata?.is_return_digest ? (
                  <div className="flex items-start gap-2 rounded-lg bg-white/80 px-3 py-2 text-xs text-[#0B0D12]">
                    <CornerDownRight className="w-4 h-4 text-[#1D4ED8] shrink-0 mt-0.5" strokeWidth={1.75} />
                    <div className="space-y-0.5 min-w-0">
                      <span className="text-xs font-semibold text-[#1D4ED8] block">
                        {tx("Đã quay lại bài chính", "Returned to main lesson")}
                      </span>
                      <div className="text-xs text-[#4B5565] leading-relaxed">
                        <FormattedContent content={msg.metadata.return_digest || msg.content} />
                      </div>
                    </div>
                  </div>
                ) : msg.metadata?.is_summary_card ? (
                  <div className="space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold text-[#0B0D12] flex items-center gap-1.5">
                        <CheckCircle2 className="w-4 h-4 text-[#15803D] shrink-0" strokeWidth={1.75} />
                        <span>{tx("Tổng kết:", "Summary:")} {msg.metadata.summary_card?.section || tx("Bài học", "Lesson")}</span>
                      </span>
                      {typeof msg.metadata.summary_card?.sheets_count === "number" && (
                        <span className="px-2 py-0.5 rounded-md bg-white text-[11px] font-mono tabular-nums text-[#4B5565]">
                          {msg.metadata.summary_card.sheets_count} {tx("tờ", "sheets")}
                        </span>
                      )}
                    </div>

                    {msg.metadata.summary_card?.mastered_concepts &&
                      msg.metadata.summary_card.mastered_concepts.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {msg.metadata.summary_card.mastered_concepts.map((c) => (
                            <span
                              key={c}
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#F0FDF4] text-[11px] font-medium text-[#15803D]"
                            >
                              <CheckCircle2 className="w-3 h-3" strokeWidth={1.75} />
                              {resolveConceptDisplayLabel(c, graphData, lang)}
                            </span>
                          ))}
                        </div>
                      )}

                    {msg.metadata.summary_card?.unresolved_concepts &&
                      msg.metadata.summary_card.unresolved_concepts.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {msg.metadata.summary_card.unresolved_concepts.map((c) => (
                            <span
                              key={c}
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#FFF1F2] text-[11px] font-medium text-[#BE123C]"
                            >
                              <AlertCircle className="w-3 h-3" strokeWidth={1.75} />
                              {tx("Cần ôn:", "Needs review:")} {resolveConceptDisplayLabel(c, graphData, lang)}
                            </span>
                          ))}
                        </div>
                      )}

                    {msg.metadata.summary_card?.handover_digest?.summary_text && (
                      <div className="text-xs text-[#4B5565] leading-relaxed">
                        <FormattedContent
                          content={formatHandoverSummary(
                            msg.metadata.summary_card.handover_digest.summary_text
                          )}
                        />
                      </div>
                    )}

                    {msg.metadata.summary_card?.next_sub_title && onAdvanceNextSubsection ? (
                      <button
                        type="button"
                        onClick={() =>
                          onAdvanceNextSubsection((msg.metadata?.summary_card?.stage_idx ?? 0) + 1)
                        }
                        className="w-full flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-[#1D4ED8] hover:bg-[#1E40AF] text-xs font-semibold text-white transition-all duration-150 active:scale-[0.985]"
                      >
                        <ArrowRight className="w-4 h-4 shrink-0" strokeWidth={1.75} />
                        <span>
                          {tx("Học tiếp Tiểu mục", "Continue Subsection")} {(msg.metadata.summary_card.stage_idx ?? 0) + 2}/
                          {msg.metadata.summary_card.total_stages || "?"}:{" "}
                          {msg.metadata.summary_card.next_sub_title} ({tx("Mở tờ mới", "New sheet")})
                        </span>
                      </button>
                    ) : (
                      (() => {
                        const rolloverSec =
                          msg.metadata?.summary_card?.next_section ||
                          (msg.metadata?.summary_card?.section === currentSectionDetail?.section
                            ? currentSectionDetail?.next_section
                            : "") ||
                          "";
                        if (!rolloverSec || !onAdvanceNextSection) return null;
                        return (
                          <button
                            type="button"
                            onClick={() => onAdvanceNextSection(rolloverSec)}
                            className="w-full flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-[#1D4ED8] hover:bg-[#1E40AF] text-xs font-semibold text-white transition-all duration-150 active:scale-[0.985]"
                          >
                            <ArrowRight className="w-4 h-4 shrink-0" strokeWidth={1.75} />
                            <span className="truncate">{tx("Học tiếp mục kế:", "Next section:")} {rolloverSec}</span>
                          </button>
                        );
                      })()
                    )}

                    {onExportStudySheet && (
                      <button
                        type="button"
                        onClick={() =>
                          onExportStudySheet(
                            msg.metadata?.full_notes,
                            msg.metadata?.summary_card?.mastered_concepts
                          )
                        }
                        className="w-full flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-[#0B0D12] hover:bg-[#1E293B] text-xs font-semibold text-white transition-all duration-150 active:scale-[0.985]"
                      >
                        <BookDown className="w-4 h-4" strokeWidth={1.75} />
                        <span>{tx("Xuất Vở Nháp Ôn Tập (.md)", "Export Study Sheet (.md)")}</span>
                      </button>
                    )}
                  </div>
                ) : msg.role === "user" ? (
                  <p className="whitespace-pre-wrap leading-relaxed">
                    {msg.content.split(/(\$[^$\n]+\$)/g).map((part, pIdx) =>
                      part.startsWith("$") && part.endsWith("$") && part.length > 2 ? (
                        <span key={pIdx} className="inline-block align-middle mx-0.5">
                          <KatexMath tex={part.slice(1, -1)} />
                        </span>
                      ) : (
                        <React.Fragment key={pIdx}>{part}</React.Fragment>
                      )
                    )}
                  </p>
                ) : (
                  (() => {
                    const stepLabels: Record<string, string> = {};
                    const sheetByItem: Record<string, string> = {};
                    const snapSheets = msg.metadata?.board_snapshot?.boardState?.sheets || [];
                    const fallbackSheets =
                      !isCourseTrunk &&
                      (!msg.metadata?.section_scope || msg.metadata.section_scope === selectedSection)
                        ? currentBoardState?.sheets || activeSession?.board_state?.sheets || []
                        : [];
                    for (const sh of [...snapSheets, ...fallbackSheets]) {
                      for (const it of sh.items) {
                        if (!sheetByItem[it.id]) {
                          sheetByItem[it.id] = sh.sheet_id;
                        }
                        if (!stepLabels[it.id]) {
                          if (it.op === "fill_blank") {
                            stepLabels[it.id] = tx("Bài tập trên bảng", "Board Exercise");
                          } else if (it.step_no) {
                            stepLabels[it.id] = `${tx("Bước", "Step")} ${it.step_no}`;
                          }
                        }
                      }
                    }
                    (msg.metadata?.board_actions || []).forEach((act) => {
                      const tid = act.op === "trace_step" ? act.table_id || "trace_1" : act.id;
                      if (tid && !stepLabels[tid]) {
                        stepLabels[tid] =
                          act.op === "fill_blank"
                            ? tx("Bài tập trên bảng", "Board Exercise")
                            : act.step_no
                              ? `${tx("Bước", "Step")} ${act.step_no}`
                              : `#${tid}`;
                      }
                      if (tid && act.sheet_id) {
                        sheetByItem[tid] = act.sheet_id;
                      }
                    });
                    return (
                      <div className="space-y-2">
                        <FormattedContent
                          content={sanitized.cleanText}
                          stepLabels={stepLabels}
                          highlights={highlightsByMsg[msg.id]}
                          onFocusBoardItem={
                            onFocusBoardItem ? (id) => onFocusBoardItem(id, sheetByItem[id]) : undefined
                          }
                        />
                        {sanitized.hasSidePopCta &&
                          isInActiveSectionPop &&
                          activeSession?.active_frame?.frame_type === "side" &&
                          onPopStackFrame && (
                            <button
                              type="button"
                              onClick={onPopStackFrame}
                              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#1D4ED8] hover:bg-[#1E40AF] text-xs font-semibold text-white transition-colors"
                            >
                              <CheckCircle2 className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} />
                              <span>{tx("Đã hiểu, quay lại bài chính", "Got it, back to main lesson")}</span>
                            </button>
                          )}
                        {showCourseReopenCta && onSelectSectionFromStack && (
                          <button
                            type="button"
                            onClick={() => onSelectSectionFromStack(reopenPopTarget)}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white hover:bg-[#EFF6FF] border border-[#CBD5E1] hover:border-[#93C5FD] text-xs font-semibold text-[#1D4ED8] transition-colors"
                          >
                            <span>
                              {primaryParkedSession
                                ? tx(`Tiếp tục Pop: ${truncateChipText(reopenPopTarget, 26)}`, `Resume Pop: ${truncateChipText(reopenPopTarget, 26)}`)
                                : tx(`Mở Pop: ${truncateChipText(reopenPopTarget, 26)}`, `Open Pop: ${truncateChipText(reopenPopTarget, 26)}`)}
                            </span>
                            <ArrowRight className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} />
                          </button>
                        )}
                      </div>
                    );
                  })()
                )}

                {onReplayVisualAction &&
                  ((msg.metadata?.visual_beats && msg.metadata.visual_beats.length > 0) ||
                    (msg.metadata?.visual_actions && msg.metadata.visual_actions.length > 0)) && (
                    <div className="mt-2.5 pt-2 border-t border-[#E2E7F0] flex flex-wrap gap-1.5">
                      {(msg.metadata.visual_beats || []).map((beat, bIdx) =>
                        beat.visual_action ? (
                          <button
                            key={beat.beat_id || bIdx}
                            type="button"
                            onClick={() => beat.visual_action && onReplayVisualAction(beat.visual_action)}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] border border-[#BFDBFE] text-[11px] font-medium text-[#1D4ED8] hover:text-white transition-colors"
                          >
                            <ScanEye className="w-3 h-3" strokeWidth={1.75} />
                            <span>{tx("Chỉ trên hình:", "On figure:")} {beat.visual_action.label || `${tx("Nhịp", "Beat")} ${bIdx + 1}`}</span>
                          </button>
                        ) : null
                      )}
                      {(msg.metadata.visual_actions || []).map((act, aIdx) => (
                        <button
                          key={aIdx}
                          type="button"
                          onClick={() => onReplayVisualAction(act)}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] border border-[#BFDBFE] text-[11px] font-medium text-[#1D4ED8] hover:text-white transition-colors"
                        >
                          <Target className="w-3 h-3" strokeWidth={1.75} />
                          <span>{tx("Xem vùng chỉ dẫn:", "Focus region:")} {act.label || act.action}</span>
                        </button>
                      ))}
                    </div>
                  )}

                {onFocusBoardItem &&
                  msg.metadata?.board_actions &&
                  msg.metadata.board_actions.some((act) => {
                    const tid = act.op === "trace_step" ? act.table_id || "trace_1" : act.id;
                    return (
                      ["write_eq", "transform_eq", "fill_blank", "pin_excerpt", "trace_step", "note"].includes(
                        act.op
                      ) &&
                      !msg.content.includes(`(board:${tid})`) &&
                      !msg.content.includes(`[[REF:${tid}]]`)
                    );
                  }) && (
                    <div className="mt-2.5 pt-2 border-t border-[#E2E7F0] flex flex-wrap gap-1.5">
                      {msg.metadata.board_actions
                        .filter((act) => {
                          const tid = act.op === "trace_step" ? act.table_id || "trace_1" : act.id;
                          return (
                            ["write_eq", "transform_eq", "fill_blank", "pin_excerpt", "trace_step", "note"].includes(
                              act.op
                            ) &&
                            !msg.content.includes(`(board:${tid})`) &&
                            !msg.content.includes(`[[REF:${tid}]]`)
                          );
                        })
                        .slice(0, 6)
                        .map((act, idx) => {
                          const targetId = act.op === "trace_step" ? act.table_id || "trace_1" : act.id;
                          const snapSheets = msg.metadata?.board_snapshot?.boardState?.sheets || [];
                          let snapMatch = undefined;
                          for (const sh of snapSheets) {
                            const found = sh.items.find((it) => it.id === targetId);
                            if (found) {
                              snapMatch = found;
                              break;
                            }
                          }
                          const stepNo = act.step_no ?? snapMatch?.step_no;
                          const shortTag =
                            act.note || act.title || act.reason || snapMatch?.note || snapMatch?.title || "";
                          const pillText =
                            act.op === "fill_blank"
                              ? `${tx("Bài tập trên bảng", "Board Exercise")} · #${targetId}`
                              : `${stepNo ? `${tx("Bước", "Step")} ${stepNo}` : `#${targetId}`}${
                                  shortTag ? ` · ${truncateChipText(shortTag, 22)}` : ""
                                }`;
                          return (
                            <button
                              key={`${targetId}_${act.op}_${idx}`}
                              type="button"
                              onClick={() => onFocusBoardItem(targetId, act.sheet_id || snapSheets.find((sh) => sh.items.some((it) => it.id === targetId))?.sheet_id)}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] text-[11px] font-medium text-[#1D4ED8] hover:text-white transition-colors"
                            >
                              <PenTool className="w-3 h-3 shrink-0" strokeWidth={1.75} />
                              <span>{pillText}</span>
                            </button>
                          );
                        })}
                    </div>
                  )}

                {hasBoardMutations && msg.metadata?.board_snapshot && onSelectTimeTravel && (
                  <div className="mt-2 pt-1.5 border-t border-[#E2E7F0] opacity-75 group-hover:opacity-100 transition-opacity">
                    <button
                      type="button"
                      onClick={() =>
                        msg.metadata?.board_snapshot &&
                        onSelectTimeTravel(msg.metadata.board_snapshot)
                      }
                      className="inline-flex items-center gap-1 text-xs font-medium text-[#4B5565] hover:text-[#1D4ED8] transition-colors"
                    >
                      <History className="w-3 h-3" strokeWidth={1.75} />
                      <span>{tx("Xem bảng lúc này", "View board at this step")}</span>
                    </button>
                  </div>
                )}

                {msg.metadata?.verified_concepts && msg.metadata.verified_concepts.length > 0 && (
                  <div className="mt-2 pt-2 border-t border-[#E2E7F0] text-xs font-medium text-[#15803D] flex items-center gap-1.5">
                    <CheckCircle2 className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} />
                    <span>
                      {tx("Đã nắm vững:", "Mastered:")}{" "}
                      {msg.metadata.verified_concepts
                        .map((cid) => resolveConceptDisplayLabel(cid, graphData, lang))
                        .join(", ")}
                    </span>
                  </div>
                )}

                {((showCrossScopeFooter && msg.metadata?.scope_label) ||
                  (msg.metadata?.matched_courses && msg.metadata.matched_courses.length > 0)) && (
                  <div className="mt-2 pt-1.5 border-t border-[#E2E7F0] flex flex-wrap items-center gap-1.5 text-xs text-[#4B5565]">
                    {showCrossScopeFooter && msg.metadata?.scope_label && (
                      <span
                        className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md font-medium ${
                          msg.metadata.scope_tier === "library"
                            ? "bg-[#ECFDF5] text-[#047857]"
                            : "bg-[#EFF6FF] text-[#1D4ED8]"
                        }`}
                      >
                        {msg.metadata.scope_tier === "library" ? (
                          <Globe className="w-3 h-3 shrink-0" strokeWidth={1.75} />
                        ) : (
                          <BookOpen className="w-3 h-3 shrink-0" strokeWidth={1.75} />
                        )}
                        <span>{msg.metadata.scope_label}</span>
                      </span>
                    )}
                    {msg.metadata?.matched_courses?.map((mc) => (
                      <button
                        key={`${msg.id}_mc_${mc.course_id}_${mc.doc_id}`}
                        type="button"
                        onClick={() => onSelectCourse?.(mc.course_id, mc.doc_id)}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-white hover:bg-[#EFF6FF] border border-[#E2E7F0] hover:border-[#93C5FD] text-[11px] font-medium text-[#0B0D12] hover:text-[#1D4ED8] transition-colors"
                        title={tx(`Mở workspace môn ${mc.title}`, `Open course ${mc.title}`)}
                      >
                        <BookOpen className="w-3 h-3 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
                        <span>{mc.title}</span>
                      </button>
                    ))}
                  </div>
                )}

                {msg.metadata?.action_chips && msg.metadata.action_chips.length > 0 && (
                  <div className="mt-2.5 pt-2 border-t border-[var(--border-hairline)] flex flex-wrap items-center gap-1.5">
                    {msg.metadata.action_chips.map((chip) => (
                      <button
                        key={`${msg.id}_chip_${chip.id}`}
                        type="button"
                        data-testid={`proactive-action-chip-${chip.id}`}
                        onClick={() => onTriggerActionChip?.(chip)}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[var(--accent-soft)] hover:bg-[var(--accent-primary)] border border-[var(--accent-border)] text-[11.5px] font-semibold text-[var(--accent-ink)] hover:text-white transition-colors"
                      >
                        <span>{chip.label}</span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
            );
          })
        )}

        {/* Reader-Paced Gate 1: Open Board Walkthrough CTA */}
        {stepperState?.gateKind === "open_board" && onAdvanceGate && (
          <div className="rounded-2xl bg-[var(--accent-soft)]/70 border border-[var(--accent-ring)]/45 p-3.5 shadow-[var(--active-card-shadow)] flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="min-w-0 space-y-0.5">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-[var(--accent-ink)]">
                <Presentation className="w-4 h-4 shrink-0" strokeWidth={1.75} />
                <span className="truncate">
                  {stepperState.gateBoardTitle || tx("Sẵn sàng viết công thức lên Bảng", "Ready for Board Walkthrough")}
                </span>
              </div>
              <p className="text-[11px] text-[var(--ink-secondary)] leading-relaxed">
                {tx(
                  "Đọc xong phần lý thuyết trên, bấm để mở rộng Bảng và học từng bước.",
                  "Finished reading above? Click to expand the Board and step through."
                )}
              </p>
            </div>
            <button
              id="gate-open-board-btn"
              type="button"
              onClick={onAdvanceGate}
              className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-xl bg-[var(--accent-ink)] hover:opacity-92 text-xs font-semibold text-white whitespace-nowrap shrink-0 shadow-sm transition-all duration-150 active:scale-[0.985]"
            >
              <span>{tx("Mở bảng minh hoạ", "Open Board Walkthrough")}</span>
              {stepperState.gateTotalClusterSteps > 0 && (
                <span className="px-1.5 py-0.2 rounded-md bg-white/20 text-[10px] font-mono tabular-nums">
                  {tx(`Bước 1/${stepperState.gateTotalClusterSteps}`, `Step 1/${stepperState.gateTotalClusterSteps}`)}
                </span>
              )}
              <ArrowRight className="w-3.5 h-3.5 shrink-0" strokeWidth={2} />
            </button>
          </div>
        )}

        {/* Inline Open-World HITL Prerequisite Check Card inside Chat Stream */}
        {prerequisiteCheck && prerequisiteCheck.unlearned_prerequisites.length > 0 && (
          <div className="rounded-2xl bg-[var(--surface-elevated)] border border-[var(--accent-border)] shadow-[var(--active-card-shadow)] p-4 space-y-3">
            <div className="flex items-start gap-2.5 text-xs text-[var(--ink-primary)]">
              <HelpCircle className="w-4 h-4 text-[var(--accent-ink)] shrink-0 mt-0.5" strokeWidth={1.75} />
              <div className="space-y-0.5">
                <span className="font-semibold text-[var(--ink-primary)] block">
                  {tx("Kiểm tra kiến thức nền trước mục", "Prerequisite check before")} &ldquo;{prerequisiteCheck.target_section}&rdquo;
                </span>
                <p className="text-[var(--ink-secondary)] leading-relaxed">
                  {tx("Hệ thống chưa ghi nhận:", "Not yet verified in your profile:")}{" "}
                  <strong className="text-[var(--ink-primary)]">
                    {prerequisiteCheck.unlearned_prerequisites.join(", ")}
                  </strong>
                  {tx(". Em đã nắm các phần này chưa?", ". Are you already comfortable with these?")}
                </p>
              </div>
            </div>

            <div className="flex flex-col gap-1.5">
              <button
                type="button"
                onClick={() => onResolvePrerequisites("skip", prerequisiteCheck)}
                className="flex items-center gap-2 text-left px-3 py-2 rounded-xl bg-[var(--accent-ink)] text-xs font-semibold text-white transition-opacity hover:opacity-90"
              >
                <CheckCircle2 className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} />
                <span>{tx("Em đã vững rồi (Vào thẳng bài chính)", "I already know this (Start lesson)")}</span>
              </button>
              <button
                type="button"
                onClick={() => onResolvePrerequisites("probe", prerequisiteCheck)}
                className="flex items-center gap-2 text-left px-3 py-1.5 rounded-xl bg-[var(--surface-subtle)] hover:bg-[var(--accent-soft)] border border-[var(--border-hairline)] text-xs font-medium text-[var(--ink-primary)] transition-colors"
              >
                <HelpCircle className="w-3.5 h-3.5 text-[var(--accent-ink)] shrink-0" strokeWidth={1.75} />
                <span>{tx("Hỏi nhanh em 1 câu kiểm tra", "Ask me 1 quick check question")}</span>
              </button>
              <button
                type="button"
                onClick={() => onResolvePrerequisites("bridge", prerequisiteCheck)}
                className="flex items-center gap-2 text-left px-3 py-1.5 rounded-xl bg-[var(--surface-subtle)] hover:bg-[var(--surface-primary)] border border-[var(--border-hairline)] text-xs font-medium text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] transition-colors"
              >
                <BookOpen className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} />
                <span>{tx("Giảng ôn bắc cầu giúp em", "Give me a quick bridge recap")}</span>
              </button>
            </div>
          </div>
        )}

        {/* Inline Monograph Socratic Checkpoint Card inside Chat Stream */}
        {isInActiveSectionPop && activeSession && (
          activeSession.pending_blank && !activeSession.target_figure_id ? (
            <div className="rounded-xl bg-[var(--surface-elevated)] border border-[var(--accent-ring)]/40 px-3.5 py-2.5 flex items-center justify-between gap-2 text-xs shadow-[var(--active-card-shadow)]">
              <div className="flex items-center gap-1.5 min-w-0">
                <PenTool className="w-3.5 h-3.5 text-[var(--accent-ink)] shrink-0" strokeWidth={1.75} />
                <span className="font-medium text-[var(--ink-primary)] truncate">
                  {tx(
                    `Câu kiểm chứng đang mở trên Bảng (Chặng ${activeSession.current_step_idx}/${activeSession.total_steps})`,
                    `Check-in question open on Board (Stage ${activeSession.current_step_idx}/${activeSession.total_steps})`
                  )}
                </span>
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                {onFocusBoardItem && (
                  <button
                    type="button"
                    onClick={() => onFocusBoardItem(activeSession.pending_blank!.id)}
                    className="px-2.5 py-1 rounded-full bg-[var(--accent-ink)] text-white text-[11px] font-semibold transition-opacity hover:opacity-90"
                  >
                    {tx("Tới câu hỏi", "Go to question")}
                  </button>
                )}
                <button
                  type="button"
                  disabled={isThinking}
                  onClick={() => onResumeLesson("continue", "")}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full hover:bg-[var(--surface-subtle)] text-[11px] font-medium text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] disabled:opacity-40"
                >
                  <Play className="w-3 h-3 text-[var(--accent-ink)]" strokeWidth={1.75} />
                  <span>{tx("Giảng tiếp", "Continue")}</span>
                </button>
              </div>
            </div>
          ) : (
            <div className="rounded-2xl bg-[var(--surface-elevated)] border border-[var(--accent-ring)]/40 shadow-[var(--active-card-shadow)] p-4 space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-[11px] font-mono tabular-nums font-semibold text-[var(--accent-ink)]">
                  {activeSession.status === "INTERRUPTED" ? (
                    <Hand className="w-3.5 h-3.5" strokeWidth={1.75} />
                  ) : (
                    <PauseCircle className="w-3.5 h-3.5" strokeWidth={1.75} />
                  )}
                  <span>
                    {activeSession.status === "INTERRUPTED"
                      ? tx(
                          `Đang tạm dừng · Chặng ${activeSession.current_step_idx}/${activeSession.total_steps}`,
                          `Paused · Stage ${activeSession.current_step_idx}/${activeSession.total_steps}`
                        )
                      : tx(
                          `Điểm dừng kiểm chứng · Chặng ${activeSession.current_step_idx}/${activeSession.total_steps}`,
                          `Checkpoint · Stage ${activeSession.current_step_idx}/${activeSession.total_steps}`
                        )}
                  </span>
                </span>
                <span className="px-2 py-0.5 rounded-full bg-[var(--surface-subtle)] border border-[var(--border-hairline)] text-[11px] font-mono text-[var(--ink-secondary)] truncate max-w-[160px]">
                  {resolveConceptDisplayLabel(activeSession.paused_concept || activeSession.section, graphData, lang)}
                </span>
              </div>

              <div className="text-xs text-[var(--ink-primary)] leading-relaxed">
                <FormattedContent content={activeSession.pending_question} />
              </div>

              {activeSession.target_figure_id && (
                <div
                  className={`flex items-center gap-2 px-2.5 py-1.5 rounded-xl text-[11px] border ${
                    selectedSocraticBox
                      ? "bg-emerald-500/10 border-emerald-500/35 text-emerald-700"
                      : "bg-[var(--accent-soft)] border-[var(--border-hairline)] text-[var(--accent-ink)]"
                  }`}
                >
                  {selectedSocraticBox ? (
                    <CheckCircle2 className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} />
                  ) : (
                    <Target className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} />
                  )}
                  <span>
                    {selectedSocraticBox
                      ? tx("Đã chấm chọn vùng trên hình — hãy gõ giải thích ở khung bên dưới", "Region selected — type your explanation in the composer below")
                      : tx("Bấm chọn vị trí tương ứng trên hình ở Bảng bên phải", "Click the matching region on the figure on the Board")}
                  </span>
                </div>
              )}
            </div>
          )
        )}

        {isThinking && (
          <div className="flex items-center gap-2 p-3 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border-hairline)] text-xs text-[var(--ink-secondary)] w-fit">
            <Sparkles className="w-4 h-4 text-[var(--accent-ink)] animate-spin" strokeWidth={1.75} />
            <span>{thinkingStatusText || tx("Thầy đang đối chiếu GraphRAG và soạn câu trả lời...", "Consulting GraphRAG and composing reply...")}</span>
          </div>
        )}
        </div>
      </div>

      {/* Single Magnetic Omni-Composer + Borderless Ghost Suggestion Links */}
      <div className="px-3.5 py-3 border-t border-[var(--border-hairline)] bg-[var(--surface-primary)] space-y-2 shrink-0">
        {voiceNotice && (
          <div className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-[11px] text-rose-600">
            <span>{voiceNotice}</span>
            <button type="button" aria-label={tx("Đóng thông báo", "Dismiss notice")} onClick={() => setVoiceNotice(null)}>
              <X className="w-3.5 h-3.5" strokeWidth={1.75} />
            </button>
          </div>
        )}

        <ImplicitHintBanner
          observation={implicitObservation}
          language={lang}
          onAskLemma={() => onAcceptImplicitHint?.()}
          onDismiss={() => onDismissImplicitHint?.()}
        />

        {/* Quiet Borderless Ghost Suggestion Links */}
        {contextualChips.chips.length > 0 && !inputQuery.trim() && !isThinking && !isLessonStreaming && (
          dismissedChipState !== contextualChips.stateKey ? (
            <div className="flex items-center gap-1 px-1 overflow-x-auto whitespace-nowrap [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
              <Lightbulb
                className="w-3 h-3 text-[var(--accent-ink)] shrink-0 mr-0.5"
                strokeWidth={1.75}
                aria-hidden="true"
              />
              {contextualChips.chips.map((chip, idx) => (
                <React.Fragment key={chip.id}>
                  {idx > 0 && (
                    <span aria-hidden="true" className="text-[var(--ink-muted)] text-[10px] select-none px-0.5">
                      ·
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() => handleChipClick(chip)}
                    className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md text-[11px] font-medium whitespace-nowrap shrink-0 transition-colors ${
                      chip.kind === "action"
                        ? "text-[var(--accent-ink)] hover:underline"
                        : "text-[var(--ink-secondary)] hover:text-[var(--accent-ink)]"
                    }`}
                  >
                    {chip.kind === "action" && <Play className="w-2.5 h-2.5 shrink-0" strokeWidth={2} />}
                    <span>{chip.label}</span>
                  </button>
                </React.Fragment>
              ))}
              <button
                type="button"
                aria-label={tx("Ẩn gợi ý bước học", "Hide suggestions")}
                title={tx("Ẩn dải gợi ý", "Hide suggestion strip")}
                onClick={() => setDismissedChipState(contextualChips.stateKey)}
                className="ml-auto p-1 rounded text-[var(--ink-muted)] hover:text-[var(--ink-primary)] shrink-0"
              >
                <X className="w-3 h-3" strokeWidth={1.75} />
              </button>
            </div>
          ) : (
            <div className="flex items-center justify-end px-1">
              <button
                type="button"
                onClick={() => setDismissedChipState("")}
                className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--accent-ink)] hover:underline"
              >
                <Lightbulb className="w-3 h-3" strokeWidth={1.75} />
                <span>{tx("Hiện gợi ý", "Show suggestions")} ({contextualChips.stateLabel})</span>
              </button>
            </div>
          )
        )}

        <form
          onSubmit={handleSubmit}
          className={`rounded-2xl bg-[var(--surface-elevated)] border p-1.5 transition-all ${
            isCheckpointReplyMode || Boolean(anchoredBoardItem)
              ? "border-[var(--accent-ring)] shadow-[var(--active-card-shadow)]"
              : "border-[var(--border-strong)] focus-within:border-[var(--accent-ring)]"
          }`}
        >
          {/* Magnetic Top Context Eyebrow (Checkpoint Reply OR Anchored Board Step) */}
          {isCheckpointReplyMode && activeSession ? (
            <div className="flex flex-wrap items-center justify-between gap-1.5 px-2 pb-1.5 mb-1 border-b border-[var(--border-hairline)] text-[11px]">
              <div className="flex items-center gap-1.5 min-w-0">
                <span className="inline-flex items-center gap-1 font-mono font-semibold text-[var(--accent-ink)] tabular-nums">
                  <span className="w-1.5 h-1.5 rounded-full bg-[var(--accent-ink)]" />
                  <span>Checkpoint {activeSession.current_step_idx}/{activeSession.total_steps}</span>
                </span>
                {activeSession.target_figure_id && selectedSocraticBox && (
                  <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full bg-emerald-500/15 text-emerald-700 font-medium">
                    <CheckCircle2 className="w-2.5 h-2.5" strokeWidth={2} />
                    <span>{tx("Đã chọn vùng", "Region selected")}</span>
                  </span>
                )}
              </div>
              <div className="flex items-center gap-1 shrink-0">
                <button
                  type="button"
                  disabled={isThinking}
                  onClick={() =>
                    onResumeLesson(
                      "answer",
                      tx(
                        "Thầy cho em một gợi ý nhỏ (hint) để em tự suy nghĩ tiếp nhé, chưa cần giải luôn ạ.",
                        "Give me a small hint so I can keep reasoning without spoiling the final answer."
                      )
                    )
                  }
                  className="px-2 py-0.5 rounded-md hover:bg-[var(--surface-subtle)] text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] font-medium transition-colors disabled:opacity-40"
                >
                  {tx("Gợi ý", "Hint")}
                </button>
                <button
                  type="button"
                  disabled={isThinking}
                  onClick={() => {
                    setInputQuery("");
                    onResumeLesson("continue", "");
                  }}
                  className="inline-flex items-center gap-0.5 px-2 py-0.5 rounded-md hover:bg-[var(--surface-subtle)] text-[var(--accent-ink)] font-semibold transition-colors disabled:opacity-40"
                >
                  <span>{tx("Giảng tiếp", "Continue")}</span>
                  <ArrowRight className="w-2.5 h-2.5" strokeWidth={2} />
                </button>
                <button
                  type="button"
                  disabled={isThinking}
                  onClick={() => {
                    setInputQuery("");
                    onRestartLesson();
                  }}
                  className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md hover:bg-[var(--surface-subtle)] text-[var(--ink-muted)] hover:text-[var(--ink-primary)] transition-colors disabled:opacity-40"
                  title={tx("Học lại mục này", "Restart section")}
                >
                  <RotateCcw className="w-2.5 h-2.5" strokeWidth={1.75} />
                  <span>{tx("Học lại", "Restart")}</span>
                </button>
              </div>
            </div>
          ) : anchoredBoardItem ? (
            <div className="flex items-center justify-between gap-2 px-2 pb-1.5 mb-1 border-b border-[var(--border-hairline)] text-[11px]">
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-ink)] font-mono font-semibold tabular-nums">
                <Target className="w-3 h-3 shrink-0" strokeWidth={1.75} />
                <span>
                  {anchoredBoardItem.step_no
                    ? `↗ ${tx("Bước", "Step")} #${anchoredBoardItem.step_no}`
                    : `↗ #${anchoredBoardItem.id}`}
                </span>
                {onClearBoardAnchor && (
                  <button
                    type="button"
                    aria-label={tx("Bỏ neo bước này", "Clear step anchor")}
                    onClick={onClearBoardAnchor}
                    className="ml-0.5 p-0.5 rounded-full hover:bg-[var(--accent-ink)] hover:text-white transition-colors"
                  >
                    <X className="w-2.5 h-2.5" strokeWidth={2} />
                  </button>
                )}
              </span>
              <span className="text-[var(--ink-muted)] truncate">
                {tx("Tự dừng bảng để giải đáp tại bước này", "Pauses flow to answer at this step")}
              </span>
            </div>
          ) : null}

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={toggleVoice}
              title={isVoiceActive ? tx("Dừng ghi âm", "Stop recording") : tx("Nói chuyện bằng giọng nói", "Speak with voice input")}
              className={`p-2 rounded-xl transition-all shrink-0 ${
                isVoiceActive
                  ? "bg-rose-500/15 text-rose-600 ring-2 ring-rose-500/20"
                  : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] hover:bg-[var(--surface-subtle)]"
              }`}
            >
              {isVoiceActive ? (
                <Mic className="w-4 h-4 animate-pulse" strokeWidth={1.75} />
              ) : (
                <MicOff className="w-4 h-4" strokeWidth={1.75} />
              )}
            </button>

            <input
              ref={tutorInputRef}
              id={suppressTestIds ? undefined : "tutor-chat-input"}
              data-testid={suppressTestIds ? undefined : "tutor-chat-input"}
              name="tutor_query"
              aria-label={tx("Nhập câu hỏi cho Lemma", "Ask Lemma")}
              type="text"
              value={inputQuery}
              onFocus={() => onInputFocusChange?.(true, Boolean(inputQuery.trim()))}
              onBlur={() => onInputFocusChange?.(false, Boolean(inputQuery.trim()))}
              onChange={(e) => {
                setInputQuery(e.target.value);
                onInputFocusChange?.(true, Boolean(e.target.value.trim()));
                if (e.target.value.trim()) {
                  onUserTypingBargeIn?.();
                }
              }}
              placeholder={
                isCheckpointReplyMode
                  ? activeSession?.target_figure_id
                    ? tx("Chọn vùng trên hình và nhập giải thích tại đây...", "Select region on figure and type explanation here...")
                    : tx("Trả lời câu kiểm chứng hoặc gõ câu hỏi...", "Answer the checkpoint or ask a follow-up...")
                  : anchoredBoardItem
                    ? tx(
                        anchoredBoardItem.step_no
                          ? `Hỏi riêng về Bước #${anchoredBoardItem.step_no}...`
                          : "Hỏi riêng về phần đang ghim...",
                        anchoredBoardItem.step_no
                          ? `Ask about Step #${anchoredBoardItem.step_no}...`
                          : "Ask about pinned board item..."
                      )
                    : tx("Hỏi Lemma hoặc xác nhận kiến thức...", "Ask Lemma or confirm a concept...")
              }
              className="flex-1 min-w-0 bg-transparent px-2 py-1.5 text-xs text-[var(--ink-primary)] placeholder-[var(--ink-muted)] focus:outline-none"
            />

            <button
              type="submit"
              data-testid={suppressTestIds ? undefined : "tutor-send-btn"}
              disabled={!canSubmitComposer}
              aria-label={tx("Gửi tin nhắn", "Send message")}
              className="p-2 rounded-xl bg-[var(--accent-ink)] text-white disabled:opacity-30 disabled:cursor-not-allowed transition-opacity hover:opacity-90 shrink-0"
            >
              <Send className="w-3.5 h-3.5" strokeWidth={1.75} />
            </button>
          </div>
        </form>
      </div>

      {selectionMenu && (
        <div
          id="tutor-selection-popover"
          style={{ left: selectionMenu.x, top: selectionMenu.y }}
          onMouseDown={(e) => e.preventDefault()}
          className="fixed z-50 -translate-x-1/2 inline-flex items-center gap-1 p-1 rounded-full backdrop-blur-md bg-[var(--ink-primary)] text-[var(--surface-primary)] shadow-popover border border-[var(--border-strong)]"
        >
          <button
            id="selection-highlight-btn"
            type="button"
            onClick={() => {
              const { msgId, text } = selectionMenu;
              setHighlightsByMsg((prev) => {
                const cur = prev[msgId] || [];
                const exists = cur.some((p) => p.toLowerCase() === text.toLowerCase());
                const nextList = exists
                  ? cur.filter((p) => p.toLowerCase() !== text.toLowerCase())
                  : [...cur, text];
                return { ...prev, [msgId]: nextList };
              });
              window.getSelection()?.removeAllRanges();
              setSelectionMenu(null);
            }}
            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-semibold hover:bg-amber-400/25 transition-colors whitespace-nowrap"
          >
            <Highlighter className="w-3 h-3 text-amber-300 shrink-0" strokeWidth={2} />
            <span>Highlight</span>
          </button>
          <div aria-hidden="true" className="w-px h-3.5 bg-white/20" />
          <button
            id="selection-ask-btn"
            type="button"
            onClick={() => {
              const snippet = selectionMenu.text.slice(0, 140);
              const prefill = tx(`Về ý "${snippet}": `, `Regarding "${snippet}": `);
              setInputQuery(prefill);
              onInputFocusChange?.(true, true);
              window.getSelection()?.removeAllRanges();
              setSelectionMenu(null);
              window.setTimeout(() => tutorInputRef.current?.focus(), 0);
            }}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-semibold hover:bg-white/15 transition-colors whitespace-nowrap"
          >
            <Sparkles className="w-3 h-3 text-sky-300 shrink-0" strokeWidth={2} />
            <span>{tx("Hỏi chỗ này", "Ask about this")}</span>
          </button>
          {canPinToProject && onPinToProjectBlock && (
            <>
              <div aria-hidden="true" className="w-px h-3.5 bg-white/20" />
              <button
                id="selection-pin-project-btn"
                data-testid="tutor-selection-pin-project-btn"
                type="button"
                onClick={() => {
                  const snippet = selectionMenu.text.trim();
                  const hasLatex = /\$[^$\n]+\$|\\frac|\\sum|\\int|\\sqrt|\\alpha|\\beta|\\theta|\\nabla|\\partial/.test(
                    snippet
                  );
                  onPinToProjectBlock({
                    kind: hasLatex ? "formula" : "excerpt",
                    title: truncateTelemetryText(snippet, 60),
                    content: snippet,
                    ...(hasLatex ? { latex: snippet.replace(/^\$+|\$+$/g, "").trim() } : {}),
                    source_surface: "tutor",
                    section_ref: selectedSection || "",
                    source_file: selectedDocument || "",
                  });
                  window.getSelection()?.removeAllRanges();
                  setSelectionMenu(null);
                }}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-semibold hover:bg-emerald-400/25 transition-colors whitespace-nowrap"
              >
                <Pin className="w-3 h-3 text-emerald-300 shrink-0" strokeWidth={2} />
                <span>{tx("Ghim Project", "Pin to Project")}</span>
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
};
