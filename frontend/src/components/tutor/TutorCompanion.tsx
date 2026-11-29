import React, { useState, useRef, useEffect, useMemo } from "react";
import {
  AlertCircle,
  ArrowRight,
  BookDown,
  BookOpen,
  Bot,
  CheckCircle2,
  ChevronRight,
  Compass,
  CornerDownRight,
  Globe,
  Hand,
  HelpCircle,
  History,
  Layers,
  Lightbulb,
  Mic,
  MicOff,
  PanelLeftClose,
  PanelLeftOpen,
  PauseCircle,
  PenTool,
  Play,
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
import type {
  ActiveLessonSession,
  BoardSnapshotData,
  BoardStateData,
  ChatMessage,
  DepthMode,
  GradingResultData,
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
import { useI18n, resolveConceptLabel as resolveBilingualConcept, type AppLanguage } from "../../i18n";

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
    mode?: "AUTO_QA" | "GLOBAL_QA" | "LOCAL_QA" | "LEARNING"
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
  onOpenCourseUpload?: (mode: "create_course" | "add_to_course", courseId?: string) => void;
  depthMode?: DepthMode;
  courseViewMode?: "section" | "course";
  onSwitchCourseView?: (mode: "section" | "course") => void;
  handovers?: SectionHandoverData[];
  parkedSessions?: ParkedSectionSession[];
  onSelectSectionFromStack?: (section: string) => void;
  dueFsrsCount?: number;
  currentSectionDetail?: SectionDetail | null;
  currentBoardState?: BoardStateData | null;
  graphData?: KnowledgeGraphData | null;
  gradingResult?: GradingResultData | null;
  onOpenFsrsReview?: () => void;
  onOpenQuiz?: () => void;
  onOpenSimulation?: () => void;
  onClearSectionChat?: () => Promise<void> | void;
}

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
  onOpenCourseUpload,
  depthMode = "deep",
  courseViewMode = "section",
  onSwitchCourseView,
  handovers = [],
  parkedSessions = [],
  onSelectSectionFromStack,
  dueFsrsCount = 0,
  currentSectionDetail = null,
  currentBoardState = null,
  graphData = null,
  gradingResult = null,
  onOpenFsrsReview,
  onOpenQuiz,
  onOpenSimulation,
  onClearSectionChat,
}) => {
  const { lang, tx } = useI18n();
  const [inputQuery, setInputQuery] = useState("");
  const [socraticReply, setSocraticReply] = useState("");
  const [dismissedChipState, setDismissedChipState] = useState<string>("");
  const [isVoiceActive, setIsVoiceActive] = useState(false);
  const [voiceNotice, setVoiceNotice] = useState<string | null>(null);
  const [confirmClearChat, setConfirmClearChat] = useState(false);
  const [isClearingChat, setIsClearingChat] = useState(false);
  const chatStreamRef = useRef<HTMLDivElement>(null);
  const recognitionRef = useRef<any>(null);

  const isGlobalHub = !selectedCourse && !selectedDocument;
  const isCourseTrunk = isGlobalHub || courseViewMode === "course" || !selectedSection;
  const isInActiveSectionPop =
    !isCourseTrunk &&
    Boolean(activeSession) &&
    (!activeSession?.section || activeSession.section === selectedSection);

  const primaryParkedSession = useMemo(
    () => parkedSessions.find((ps) => Boolean(ps.section)) || null,
    [parkedSessions]
  );

  const reopenPopTarget = primaryParkedSession?.section || selectedSection || "";

  type StreamRenderBlock =
    | {
        kind: "milestone";
        key: string;
        section: string;
        handover: SectionHandoverData;
        turnCount: number;
      }
    | {
        kind: "parked_pop";
        key: string;
        parked: ParkedSectionSession;
        turnCount: number;
      }
    | {
        kind: "message";
        key: string;
        msg: ChatMessage;
      };

  const streamBlocks = useMemo<StreamRenderBlock[]>(() => {
    const parkedMap = new Map<string, ParkedSectionSession>();
    for (const ps of parkedSessions) {
      if (ps?.section) {
        parkedMap.set(ps.section, ps);
      }
    }
    if (activeSession?.section && !parkedMap.has(activeSession.section)) {
      parkedMap.set(activeSession.section, {
        section: activeSession.section,
        status: activeSession.status,
        current_step_idx: activeSession.current_step_idx,
        total_steps: activeSession.total_steps,
        depth_mode: activeSession.depth_mode,
      });
    }

    const handoverMap = new Map<string, SectionHandoverData>();
    for (const h of handovers) {
      if (h?.from_section && !parkedMap.has(h.from_section)) {
        handoverMap.set(h.from_section, h);
      }
    }
    for (const m of messages) {
      const sc = m.metadata?.summary_card;
      if (
        m.metadata?.is_summary_card &&
        sc?.section &&
        !sc.next_sub_title &&
        !parkedMap.has(sc.section)
      ) {
        if (!handoverMap.has(sc.section)) {
          handoverMap.set(
            sc.section,
            sc.handover_digest || {
              from_section: sc.section,
              key_formulas: [],
              student_insights: sc.mastered_concepts || [],
              unresolved_notes: sc.unresolved_concepts || [],
              summary_text: tx(
                `Đã hoàn thành mục "${sc.section}".`,
                `Completed "${sc.section}".`
              ),
            }
          );
        }
      }
    }

    const totalTurnsBySec = new Map<string, number>();
    for (const m of messages) {
      const scope =
        m.metadata?.frame_tier === "course"
          ? ""
          : String(m.metadata?.section_scope ?? "").trim();
      if (scope) {
        totalTurnsBySec.set(scope, (totalTurnsBySec.get(scope) || 0) + 1);
      }
    }

    const blocks: StreamRenderBlock[] = [];

    // 1. Level 0 Global Hub (`Sảnh chính` — cross-course study advisor)
    if (isGlobalHub) {
      for (const m of messages) {
        const tier = m.metadata?.frame_tier;
        const secScope = String(m.metadata?.section_scope ?? "").trim();
        if (tier === "global" || (!secScope && !m.metadata?.course_id)) {
          blocks.push({ kind: "message", key: m.id, msg: m });
        }
      }
      return blocks;
    }

    // 2. Inside a Section Pop (Frame 1): strict isolation — ONLY this section's turns + any global turn delegated FROM this section
    if (!isCourseTrunk && selectedSection) {
      for (const m of messages) {
        const secScope = String(m.metadata?.section_scope ?? "").trim();
        const delegatedFrom = String(m.metadata?.delegated_from_section ?? "").trim();
        const belongsToPop =
          (m.metadata?.frame_tier !== "course" && secScope === selectedSection) ||
          delegatedFrom === selectedSection;
        if (belongsToPop) {
          blocks.push({ kind: "message", key: m.id, msg: m });
        }
      }
      return blocks;
    }

    // 3. Course Trunk (`Mạch chính` — Frame 0): completed Milestone Capsules + Parked Pop Cards + Course-level Q&A
    for (const [sec, ho] of handoverMap.entries()) {
      blocks.push({
        kind: "milestone",
        key: `ms_${sec}`,
        section: sec,
        handover: ho,
        turnCount: totalTurnsBySec.get(sec) || 0,
      });
    }

    for (const [sec, ps] of parkedMap.entries()) {
      blocks.push({
        kind: "parked_pop",
        key: `parked_${sec}`,
        parked: ps,
        turnCount: totalTurnsBySec.get(sec) || 0,
      });
    }

    for (const m of messages) {
      const secScope = String(m.metadata?.section_scope ?? "").trim();
      const isCourseMsg = m.metadata?.frame_tier === "course" || !secScope;
      if (isCourseMsg && !m.metadata?.is_return_digest && !m.metadata?.is_summary_card && m.metadata?.frame_tier !== "global") {
        blocks.push({ kind: "message", key: m.id, msg: m });
      }
    }

    return blocks;
  }, [activeSession, handovers, isCourseTrunk, isGlobalHub, messages, parkedSessions, selectedSection, tx]);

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
  }, [messages, isThinking, prerequisiteCheck, activeSession]);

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

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputQuery.trim() || isThinking) return;
    onSendMessage(inputQuery.trim(), "AUTO_QA");
    setInputQuery("");
  };

  if (isCollapsed) {
    return (
      <div className="flex flex-col items-center justify-between h-full bg-white py-3.5 px-1.5">
        <div className="flex flex-col items-center gap-3">
          {onToggleCollapse && (
            <button
              type="button"
              onClick={onToggleCollapse}
              title={tx("Mở rộng cột Lời Thầy", "Expand Tutor Panel")}
              className="p-2 rounded-xl bg-[#EFF6FF] hover:bg-[#1D4ED8] border border-[#BFDBFE] text-[#1D4ED8] hover:text-white transition-colors"
            >
              <PanelLeftOpen className="w-4 h-4" strokeWidth={1.75} />
            </button>
          )}
          <div className="w-8 h-8 rounded-xl bg-[#0B0D12] text-white flex items-center justify-center">
            <Bot className="w-4 h-4" strokeWidth={1.75} />
          </div>
          <span
            className="text-[11px] font-semibold tracking-wider text-[#4B5565] uppercase"
            style={{ writingMode: "vertical-rl" }}
          >
            {tx("Gia sư Socratic", "Socratic Tutor")}
          </span>
        </div>

        <div className="flex flex-col items-center gap-2">
          {(isLessonStreaming || isThinking) && (
            <span className="w-2.5 h-2.5 rounded-full bg-[#1D4ED8] animate-ping" />
          )}
          {isLessonStreaming && onInterruptLesson && (
            <button
              type="button"
              onClick={onInterruptLesson}
              title={tx("Khoan đã Thầy!", "Hold on, Tutor!")}
              className="p-2 rounded-xl bg-[#0B0D12] hover:bg-[#1D4ED8] text-white transition-colors"
            >
              <Hand className="w-4 h-4" strokeWidth={1.75} />
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full bg-white">
      {/* Header */}
      <div className="px-4 py-3 border-b border-[#E2E7F0] bg-white flex items-center justify-between gap-2">
        <div className="flex items-center gap-3 min-w-0">
          <div className="relative shrink-0">
            <span className="w-9 h-9 rounded-full bg-[#0B0D12] text-white flex items-center justify-center">
              <Bot className="w-4.5 h-4.5" strokeWidth={1.75} />
            </span>
            <span className="absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 rounded-full bg-[#1D4ED8] border-2 border-white" />
          </div>

          <div className="min-w-0">
            <h3 className="text-lg font-bold text-[#0B0D12] tracking-[-0.015em] truncate">
              {tx("Gia sư", "Tutor")}
            </h3>
            <p className="text-xs text-[#4B5565] truncate">
              {isVoiceActive
                ? tx("Đang nghe...", "Listening...")
                : isThinking
                  ? tx("Đang soạn ý...", "Thinking...")
                  : isLessonStreaming
                    ? tx("Đang giảng bài...", "Teaching...")
                    : tx("Đồng hành cùng em", "Ready with you")}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          <div className="flex items-center gap-1 h-6 px-2" aria-hidden="true">
            <span className={`inline-block w-1 rounded-full bg-[#0B0D12] transition-all ${isVoiceActive || isThinking || isLessonStreaming ? "animate-wave-bar h-4" : "h-2"}`} />
            <span className={`inline-block w-1 rounded-full bg-[#1D4ED8] transition-all ${isVoiceActive || isThinking || isLessonStreaming ? "animate-wave-bar h-4" : "h-3"}`} />
            <span className={`inline-block w-1 rounded-full bg-[#0B0D12] transition-all ${isVoiceActive || isThinking || isLessonStreaming ? "animate-wave-bar h-5" : "h-1.5"}`} />
            <span className={`inline-block w-1 rounded-full bg-[#3B82F6] transition-all ${isVoiceActive || isThinking || isLessonStreaming ? "animate-wave-bar h-3" : "h-2.5"}`} />
          </div>
          {onToggleTts && (
            <button
              type="button"
              onClick={onToggleTts}
              aria-label={isTtsEnabled ? tx("Tắt giọng đọc Thầy", "Mute tutor voice") : tx("Bật giọng đọc từng dòng", "Enable line-by-line voice")}
              title={isTtsEnabled ? tx("Đang bật giọng đọc theo bảng", "Board narration active") : tx("Bật giọng đọc từng dòng", "Enable line-by-line voice")}
              className={`p-1.5 rounded-lg border transition-colors ${
                isTtsEnabled
                  ? "bg-[#EFF6FF] border-[#93C5FD] text-[#1D4ED8]"
                  : "bg-[#F5F7FA] hover:bg-[#EFF6FF] border-[#E2E7F0] text-[#4B5565] hover:text-[#1D4ED8]"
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
              className={`p-1.5 rounded-lg border transition-colors ${
                confirmClearChat
                  ? "bg-[#FFF1F2] border-[#FECDD3] text-[#BE123C]"
                  : "bg-[#F5F7FA] hover:bg-[#FFF1F2] border-[#E2E7F0] hover:border-[#FECDD3] text-[#4B5565] hover:text-[#BE123C]"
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
              className="p-1.5 rounded-lg bg-[#F5F7FA] hover:bg-[#EFF6FF] border border-[#E2E7F0] hover:border-[#93C5FD] text-[#4B5565] hover:text-[#1D4ED8] transition-colors"
            >
              <PanelLeftClose className="w-3.5 h-3.5" strokeWidth={1.75} />
            </button>
          )}
        </div>
      </div>

      {/* Unified 4-Tier Call-Stack Bar: Level 0 Sảnh chính > Level 1 Mạch chính Môn > Level 2 Section Pop > Level 3 Nháp phụ */}
      {(isGlobalHub || selectedCourse || selectedDocument) && (
        <div className="px-4 py-2 border-b border-[#E2E7F0] bg-[#FAFBFD] flex items-center justify-between gap-2 text-xs">
          {isGlobalHub ? (
            <div className="flex items-center justify-between w-full gap-2 min-w-0">
              <div className="flex items-center gap-1.5 min-w-0">
                <Globe className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
                <span className="px-2 py-0.5 rounded-md bg-[#0B0D12] text-white font-semibold whitespace-nowrap">
                  {tx("Sảnh chính · Cố vấn đa môn", "Level 0 · Global Study Advisor")}
                </span>
              </div>
              <span className="text-[11px] text-[#4B5565] font-medium tabular-nums shrink-0">
                {tx(`${coursesCount} môn học`, `${coursesCount} courses`)}
              </span>
            </div>
          ) : (
            <>
              <div className="flex items-center gap-1.5 min-w-0">
                {onBackToCourseHub && (
                  <>
                    <button
                      type="button"
                      onClick={onBackToCourseHub}
                      title={tx("Quay lại Sảnh chính (Danh sách môn học)", "Return to Course Hub (All courses)")}
                      className="px-2 py-0.5 rounded-md bg-white hover:bg-[#EFF6FF] border border-[#E2E7F0] text-[#4B5565] hover:text-[#1D4ED8] font-medium whitespace-nowrap transition-colors shrink-0"
                    >
                      {tx("Các môn", "Hub")}
                    </button>
                    <ChevronRight className="w-3 h-3 text-[#94A3B8] shrink-0" strokeWidth={1.75} />
                  </>
                )}
                <Layers className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
                <button
                  type="button"
                  onClick={() => onSwitchCourseView?.("course")}
                  className={`px-2 py-0.5 rounded-md transition-colors whitespace-nowrap truncate max-w-[155px] ${
                    isCourseTrunk
                      ? "bg-[#0B0D12] text-white font-semibold"
                      : "text-[#4B5565] hover:text-[#0B0D12] hover:bg-[#E2E8F0]/60 font-medium"
                  }`}
                  title={tx(
                    `Mạch chính toàn môn${selectedCourse?.title ? ` (${selectedCourse.title})` : ""}: Hỏi đáp xuyên file/chương`,
                    `Course Main Trunk${selectedCourse?.title ? ` (${selectedCourse.title})` : ""}: Cross-file & cross-chapter Q&A`
                  )}
                >
                  {selectedCourse?.title ? `Mạch: ${selectedCourse.title}` : tx("Mạch chính", "Main Trunk")}
                </button>
                {!isCourseTrunk && selectedSection && (
                  <>
                    <ChevronRight className="w-3 h-3 text-[#94A3B8] shrink-0" strokeWidth={1.75} />
                    <span
                      className="font-semibold text-[#1D4ED8] truncate max-w-[140px]"
                      title={tx(`Pop mục đang học: ${selectedSection}`, `Active Section Pop: ${selectedSection}`)}
                    >
                      {selectedSection}
                    </span>
                    {isInActiveSectionPop && activeSession?.active_frame?.frame_type === "side" && (
                      <>
                        <ChevronRight className="w-3 h-3 text-[#94A3B8] shrink-0" strokeWidth={1.75} />
                        <span className="px-1.5 py-0.5 rounded bg-[#EFF6FF] text-[#1D4ED8] font-medium whitespace-nowrap">
                          {tx("Nhánh phụ", "Side Branch")}
                        </span>
                      </>
                    )}
                  </>
                )}
              </div>

          {isCourseTrunk && reopenPopTarget ? (
            <button
              type="button"
              onClick={() => {
                if (onSelectSectionFromStack) {
                  onSelectSectionFromStack(reopenPopTarget);
                } else {
                  onSwitchCourseView?.("section");
                }
              }}
              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg font-semibold whitespace-nowrap transition-colors ${
                primaryParkedSession
                  ? "bg-[#0B0D12] hover:bg-[#1E293B] text-white"
                  : "bg-[#EFF6FF] hover:bg-[#1D4ED8] text-[#1D4ED8] hover:text-white"
              }`}
            >
              <span>
                {primaryParkedSession
                  ? tx(
                      `Tiếp tục Pop: ${truncateChipText(reopenPopTarget, 18)} (${primaryParkedSession.current_step_idx}/${primaryParkedSession.total_steps})`,
                      `Resume Pop: ${truncateChipText(reopenPopTarget, 18)} (${primaryParkedSession.current_step_idx}/${primaryParkedSession.total_steps})`
                    )
                  : tx(
                      `Mở Pop: ${truncateChipText(reopenPopTarget, 20)}`,
                      `Open Pop: ${truncateChipText(reopenPopTarget, 20)}`
                    )}
              </span>
              <ArrowRight className="w-3 h-3 shrink-0" strokeWidth={1.75} />
            </button>
          ) : isInActiveSectionPop &&
            activeSession?.active_frame?.frame_type === "side" &&
            onPopStackFrame ? (
            <button
              type="button"
              onClick={onPopStackFrame}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#1D4ED8] hover:bg-[#1E40AF] text-white font-semibold whitespace-nowrap transition-colors"
            >
              <CheckCircle2 className="w-3 h-3 shrink-0" strokeWidth={1.75} />
              <span>{tx("Quay lại bài chính", "Back to main lesson")}</span>
            </button>
              ) : !isCourseTrunk && selectedSection ? (
                <span className="px-2 py-0.5 rounded-md bg-[#F1F5F9] text-[#4B5565] font-medium whitespace-nowrap">
                  {depthMode === "express" ? tx("Cấp tốc", "Express") : tx("Chuyên sâu", "Deep Dive")}
                </span>
              ) : null}
            </>
          )}
        </div>
      )}

      {/* Inline Scoped Chat Cleanup Confirmation */}
      {confirmClearChat && messages.length > 0 && onClearSectionChat && (
        <div className="px-4 py-2 bg-[#FFF1F2] border-b border-[#FECDD3] flex items-center justify-between gap-2 text-xs">
          <span className="text-[#9F1239] font-medium">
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
              className="px-2.5 py-1 rounded-lg bg-[#BE123C] hover:bg-[#9F1239] text-white text-[11px] font-semibold whitespace-nowrap disabled:opacity-50"
            >
              {isClearingChat ? tx("Đang dọn...", "Clearing...") : tx("Xóa chat", "Clear chat")}
            </button>
            <button
              type="button"
              onClick={() => setConfirmClearChat(false)}
              className="px-2 py-1 rounded-lg bg-white border border-[#E2E7F0] text-[#4B5565] hover:text-[#0B0D12] text-[11px]"
            >
              {tx("Hủy", "Cancel")}
            </button>
          </div>
        </div>
      )}

      {/* Live Streaming Barge-In Bar */}
      {isLessonStreaming && onInterruptLesson && (
        <div className="px-4 py-2 bg-[#EFF6FF] border-b border-[#BFDBFE] flex items-center justify-between gap-2">
          <span className="text-xs font-medium text-[#1E3A8A] flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-[#1D4ED8] animate-ping shrink-0" />
            <span>{tx("Thầy đang giảng trực tiếp trên bảng...", "Tutor is writing & teaching live on the board...")}</span>
          </span>
          <button
            type="button"
            onClick={onInterruptLesson}
            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[#0B0D12] hover:bg-[#1D4ED8] text-xs font-semibold text-white whitespace-nowrap transition-all duration-150 active:scale-[0.985]"
          >
            <Hand className="w-3.5 h-3.5" strokeWidth={1.75} />
            <span>{tx("Khoan đã Thầy", "Hold on")}</span>
          </button>
        </div>
      )}

      {/* Open-World HITL Prerequisite Check Card */}
      {prerequisiteCheck && prerequisiteCheck.unlearned_prerequisites.length > 0 && (
        <div className="p-3.5 bg-[#F8FAFC] border-b border-[#E2E7F0] space-y-2.5">
          <div className="flex items-start gap-2 text-xs text-[#0B0D12]">
            <HelpCircle className="w-4 h-4 text-[#1D4ED8] shrink-0 mt-0.5" strokeWidth={1.75} />
            <div>
              <span className="font-semibold text-[#0B0D12] block mb-0.5">
                {tx("Kiểm tra kiến thức nền trước mục", "Prerequisite check before")} &ldquo;{prerequisiteCheck.target_section}&rdquo;
              </span>
              <p className="text-[#4B5565]">
                {tx("Hệ thống chưa ghi nhận:", "Not yet verified in your profile:")}{" "}
                <strong className="text-[#0B0D12]">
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
              className="flex items-center gap-2 text-left px-3 py-1.5 rounded-lg bg-[#1D4ED8] hover:bg-[#1E40AF] text-[11px] font-semibold text-white transition-colors"
            >
              <CheckCircle2 className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} />
              <span>{tx("Em đã vững rồi (Vào thẳng bài chính)", "I already know this (Start lesson)")}</span>
            </button>
            <button
              type="button"
              onClick={() => onResolvePrerequisites("probe", prerequisiteCheck)}
              className="flex items-center gap-2 text-left px-3 py-1.5 rounded-lg bg-white hover:bg-[#EFF6FF] border border-[#CBD5E1] hover:border-[#93C5FD] text-[11px] font-medium text-[#0B0D12] transition-colors"
            >
              <HelpCircle className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
              <span>{tx("Hỏi nhanh em 1 câu kiểm tra", "Ask me 1 quick check question")}</span>
            </button>
            <button
              type="button"
              onClick={() => onResolvePrerequisites("bridge", prerequisiteCheck)}
              className="flex items-center gap-2 text-left px-3 py-1.5 rounded-lg bg-white hover:bg-[#F1F5F9] border border-[#E2E7F0] text-[11px] font-medium text-[#4B5565] hover:text-[#0B0D12] transition-colors"
            >
              <BookOpen className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} />
              <span>{tx("Giảng ôn bắc cầu giúp em", "Give me a quick bridge recap")}</span>
            </button>
          </div>
        </div>
      )}

      {/* Stateful Socratic / Interrupted / Unified Co-Solving Bar (Scoped strictly to active Section Pop) */}
      {isInActiveSectionPop && activeSession && (
        activeSession.pending_blank && !activeSession.target_figure_id ? (
          <div className="px-4 py-2 bg-[#EFF6FF]/65 border-b border-[#BFDBFE] flex items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-1.5 min-w-0">
              <PenTool className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
              <span className="font-medium text-[#1E3A8A] truncate">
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
                  className="px-2.5 py-1 rounded-lg bg-[#1D4ED8] hover:bg-[#1E40AF] text-white text-xs font-semibold transition-colors"
                >
                  {tx("Tới câu hỏi", "Go to question")}
                </button>
              )}
              <button
                type="button"
                disabled={isThinking}
                onClick={() => {
                  setSocraticReply("");
                  onResumeLesson("continue", "");
                }}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white hover:bg-[#F5F7FA] border border-[#CBD5E1] text-xs font-medium text-[#0B0D12] disabled:opacity-40"
              >
                <Play className="w-3 h-3 text-[#1D4ED8]" strokeWidth={1.75} />
                <span>{tx("Giảng tiếp", "Continue")}</span>
              </button>
            </div>
          </div>
        ) : (
        <div className="p-3.5 bg-[#EFF6FF]/65 border-b border-[#BFDBFE] space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 text-[11px] font-mono tabular-nums font-semibold text-[#1D4ED8]">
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
            <span className="px-2 py-0.5 rounded-md bg-white border border-[#BFDBFE] text-[11px] font-mono text-[#1E3A8A] truncate max-w-[160px]">
              {resolveConceptDisplayLabel(activeSession.paused_concept || activeSession.section, graphData, lang)}
            </span>
          </div>

          <div className="text-xs text-[#0B0D12] bg-white border border-[#E2E7F0] rounded-xl p-3">
            <FormattedContent content={activeSession.pending_question} />
          </div>

          {activeSession.target_figure_id && (
            <div
              className={`flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-[11px] border ${
                selectedSocraticBox
                  ? "bg-[#F0FDF4] border-[#BBF7D0] text-[#15803D]"
                  : "bg-white border-[#BFDBFE] text-[#1E3A8A]"
              }`}
            >
              {selectedSocraticBox ? (
                <CheckCircle2 className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} />
              ) : (
                <Target className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} />
              )}
              <span>
                {selectedSocraticBox
                  ? tx("Đã chấm chọn vùng trên hình", "Region selected on figure")
                  : tx("Bấm chọn vị trí tương ứng trên hình ở Bảng bên phải", "Click the matching region on the figure on the Board")}
              </span>
            </div>
          )}

          <form
            onSubmit={(e) => {
              e.preventDefault();
              if ((!socraticReply.trim() && !selectedSocraticBox) || isThinking) return;
              onResumeLesson("answer", socraticReply.trim());
              setSocraticReply("");
            }}
            className="space-y-2"
          >
            <input
              id="socratic-reply-input"
              name="socratic_reply"
              aria-label={tx("Trả lời câu hỏi kiểm chứng", "Answer checkpoint question")}
              type="text"
              value={socraticReply}
              onChange={(e) => setSocraticReply(e.target.value)}
              placeholder={
                activeSession.target_figure_id
                  ? tx("Chọn vùng trên hình và gõ giải thích ngắn...", "Select the region on the figure and add a brief explanation...")
                  : tx("Nhập câu trả lời để đi tiếp...", "Type your answer to continue...")
              }
              className="w-full bg-white border border-[#CBD5E1] rounded-xl px-3 py-2 text-xs text-[#0B0D12] placeholder-[#525E70] focus:outline-none focus:border-[#2563EB]"
            />
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="submit"
                disabled={(!socraticReply.trim() && !selectedSocraticBox) || isThinking}
                className="flex-1 inline-flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-[#1D4ED8] hover:bg-[#1E40AF] text-[11px] font-semibold text-white whitespace-nowrap disabled:opacity-40 transition-colors"
              >
                <Send className="w-3 h-3" strokeWidth={1.75} />
                <span>{tx("Trả lời & Học tiếp", "Answer & Continue")}</span>
              </button>
              <button
                type="button"
                disabled={isThinking}
                onClick={() => {
                  setSocraticReply("");
                  onResumeLesson("continue", "");
                }}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-white hover:bg-[#F5F7FA] border border-[#CBD5E1] text-[11px] font-medium text-[#0B0D12] whitespace-nowrap disabled:opacity-40"
              >
                <Play className="w-3 h-3 text-[#1D4ED8]" strokeWidth={1.75} />
                <span>{tx("Giảng tiếp", "Continue")}</span>
              </button>
              <button
                type="button"
                disabled={isThinking}
                onClick={() => {
                  setSocraticReply("");
                  onRestartLesson();
                }}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-white hover:bg-[#F5F7FA] border border-[#E2E7F0] text-[11px] text-[#4B5565] hover:text-[#0B0D12] whitespace-nowrap disabled:opacity-40"
              >
                <RotateCcw className="w-3 h-3" strokeWidth={1.75} />
                <span>{tx("Học lại", "Restart")}</span>
              </button>
            </div>
          </form>
        </div>
        )
      )}

      {/* Chat Stream */}
      <div ref={chatStreamRef} className="flex-1 min-h-0 p-4 overflow-y-auto space-y-3.5 bg-[#FAFBFD]">
        {streamBlocks.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center p-6">
            <div className="inline-flex items-center justify-center gap-2 mb-1.5">
              <Compass className="w-5 h-5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
              <h4 className="text-base font-bold text-[#0B0D12] tracking-[-0.015em]">
                {isGlobalHub
                  ? tx("Sảnh chính · Cố vấn đa môn", "Course Hub · Study Advisor")
                  : courseViewMode === "course"
                    ? tx("Mạch chính toàn môn", "Course Main Trunk")
                    : tx("Sẵn sàng cùng em", "Ready with you")}
              </h4>
            </div>
            <p className="text-xs text-[#4B5565] max-w-xs leading-relaxed">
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
                className="mt-3 px-3.5 py-1.5 rounded-lg bg-[#0B0D12] hover:bg-[#1D4ED8] text-white text-xs font-semibold transition-colors"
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
                  className="rounded-xl bg-white border border-[#E2E7F0] px-3.5 py-3 space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#0B0D12] min-w-0">
                      <CheckCircle2 className="w-4 h-4 text-[#15803D] shrink-0" strokeWidth={1.75} />
                      <span className="truncate">{tx("Đã chốt mục:", "Completed:")} {block.section}</span>
                    </span>
                    {onSelectSectionFromStack && (
                      <button
                        type="button"
                        onClick={() => onSelectSectionFromStack(block.section)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] text-xs font-semibold text-[#1D4ED8] hover:text-white whitespace-nowrap transition-colors shrink-0"
                      >
                        <span>
                          {block.turnCount > 0 ? tx(`Xem lại Pop (${block.turnCount})`, `Review Pop (${block.turnCount})`) : tx("Mở Pop", "Open Pop")}
                        </span>
                        <ArrowRight className="w-3 h-3 shrink-0" strokeWidth={1.75} />
                      </button>
                    )}
                  </div>
                  {block.handover.summary_text && (
                    <div className="text-xs text-[#4B5565] leading-relaxed">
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
                  className="rounded-xl bg-white border border-[#CBD5E1] px-3.5 py-3 flex items-center justify-between gap-3"
                >
                  <div className="min-w-0 space-y-0.5">
                    <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#0B0D12] truncate">
                      <PauseCircle className="w-4 h-4 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
                      <span className="truncate">{tx("Pop đang học dở:", "Paused Pop:")} {block.parked.section}</span>
                    </span>
                    <p className="text-xs text-[#4B5565]">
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
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#0B0D12] hover:bg-[#1E293B] text-xs font-semibold text-white whitespace-nowrap transition-colors shrink-0"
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
              <div
                className={`w-7 h-7 rounded-xl flex items-center justify-center shrink-0 ${
                  msg.role === "user"
                    ? "bg-[#1D4ED8] text-white"
                    : "bg-[#0B0D12] text-white"
                }`}
              >
                {msg.role === "user" ? (
                  <User className="w-3.5 h-3.5" strokeWidth={1.75} />
                ) : (
                  <Bot className="w-3.5 h-3.5" strokeWidth={1.75} />
                )}
              </div>

              <div
                className={`max-w-[88%] p-3.5 text-xs leading-relaxed ${
                  msg.role === "user"
                    ? "rounded-2xl rounded-tr-sm bg-[#0B0D12] text-white"
                    : "rounded-xl rounded-tl-sm bg-[#F5F7FA] text-[#0B0D12]"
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

                {msg.metadata?.is_streaming && !msg.metadata?.is_summary_card && !msg.metadata?.is_return_digest && (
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
                  <p className="whitespace-pre-wrap text-white/95 leading-relaxed">
                    {msg.content.split(/(\$[^$\n]+\$)/g).map((part, pIdx) =>
                      part.startsWith("$") && part.endsWith("$") && part.length > 2 ? (
                        <span key={pIdx} className="inline-block align-middle mx-0.5 text-white">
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
              </div>
            </div>
            );
          })
        )}

        {isThinking && (
          <div className="flex items-center gap-2 p-3 rounded-xl bg-white border border-[#E2E7F0] text-xs text-[#4B5565] w-fit">
            <Sparkles className="w-4 h-4 text-[#1D4ED8] animate-spin" strokeWidth={1.75} />
            <span>{thinkingStatusText || tx("Thầy đang đối chiếu GraphRAG và soạn câu trả lời...", "Consulting GraphRAG and composing reply...")}</span>
          </div>
        )}
      </div>

      {/* Chat Input Dock */}
      <div className="p-3 border-t border-[#E2E7F0] bg-white space-y-2">
        {voiceNotice && (
          <div className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-[#FFF1F2] border border-[#FECDD3] text-[11px] text-[#BE123C]">
            <span>{voiceNotice}</span>
            <button type="button" aria-label={tx("Đóng thông báo", "Dismiss notice")} onClick={() => setVoiceNotice(null)}>
              <X className="w-3.5 h-3.5" strokeWidth={1.75} />
            </button>
          </div>
        )}

        {/* Single-Row Context-Matched Suggestion Chips */}
        {contextualChips.chips.length > 0 && !inputQuery.trim() && !isThinking && !isLessonStreaming && (
          dismissedChipState !== contextualChips.stateKey ? (
            <div className="flex items-center gap-1.5 px-0.5 overflow-x-auto whitespace-nowrap [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
              <span
                className="inline-flex items-center gap-1 text-xs font-medium text-[#4B5565] shrink-0"
                title={tx(`Gợi ý tự động (${contextualChips.stateLabel})`, `Smart suggestions (${contextualChips.stateLabel})`)}
              >
                <Lightbulb className="w-3.5 h-3.5 text-[#1D4ED8]" strokeWidth={1.75} />
              </span>
              {contextualChips.chips.map((chip) => (
                <button
                  key={chip.id}
                  type="button"
                  onClick={() => handleChipClick(chip)}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border text-xs font-medium whitespace-nowrap shrink-0 transition-colors ${
                    chip.kind === "action"
                      ? "bg-[#EFF6FF] hover:bg-[#1D4ED8] border-[#BFDBFE] text-[#1D4ED8] hover:text-white"
                      : "bg-[#F8FAFC] hover:bg-[#F1F5F9] border-[#E2E7F0] text-[#0B0D12]"
                  }`}
                >
                  {chip.kind === "action" && <Play className="w-3 h-3 shrink-0" strokeWidth={1.75} />}
                  <span>{chip.label}</span>
                  {chip.kind === "chat" && <ArrowRight className="w-3 h-3 text-[#4B5565] shrink-0" strokeWidth={1.75} />}
                </button>
              ))}
              <button
                type="button"
                aria-label={tx("Ẩn gợi ý bước học", "Hide suggestions")}
                title={tx("Ẩn dải gợi ý", "Hide suggestion strip")}
                onClick={() => setDismissedChipState(contextualChips.stateKey)}
                className="ml-auto p-1 rounded text-[#4B5565] hover:text-[#0B0D12] shrink-0"
              >
                <X className="w-3.5 h-3.5" strokeWidth={1.75} />
              </button>
            </div>
          ) : (
            <div className="flex items-center justify-end px-0.5">
              <button
                type="button"
                onClick={() => setDismissedChipState("")}
                className="inline-flex items-center gap-1 text-xs font-medium text-[#1D4ED8] hover:underline"
              >
                <Lightbulb className="w-3 h-3" strokeWidth={1.75} />
                <span>{tx("Hiện gợi ý", "Show suggestions")} ({contextualChips.stateLabel})</span>
              </button>
            </div>
          )
        )}

        <form onSubmit={handleSubmit} className="flex items-center gap-2">
          <button
            type="button"
            onClick={toggleVoice}
            title={isVoiceActive ? tx("Dừng ghi âm", "Stop recording") : tx("Nói chuyện bằng giọng nói", "Speak with voice input")}
            className={`p-2.5 rounded-xl border transition-all ${
              isVoiceActive
                ? "bg-[#FFF1F2] text-[#BE123C] border-[#FECDD3] ring-2 ring-[#BE123C]/20"
                : "bg-[#F8FAFC] text-[#4B5565] border-[#CBD5E1] hover:text-[#0B0D12] hover:bg-[#F1F5F9]"
            }`}
          >
            {isVoiceActive ? (
              <Mic className="w-4 h-4 animate-pulse" strokeWidth={1.75} />
            ) : (
              <MicOff className="w-4 h-4" strokeWidth={1.75} />
            )}
          </button>

          <div className="relative flex-1">
            <input
              id="tutor-chat-input"
              name="tutor_query"
              aria-label={tx("Nhập câu hỏi cho Gia sư", "Ask the Tutor")}
              type="text"
              value={inputQuery}
              onChange={(e) => setInputQuery(e.target.value)}
              placeholder={tx("Hỏi Gia sư hoặc xác nhận kiến thức...", "Ask the Tutor or confirm a concept...")}
              className="w-full bg-[#F8FAFC] border border-[#CBD5E1] rounded-xl px-3.5 py-2.5 text-xs text-[#0B0D12] placeholder-[#525E70] focus:outline-none focus:bg-white focus:border-[#2563EB] transition-colors pr-10"
            />
            <button
              type="submit"
              disabled={!inputQuery.trim() || isThinking}
              aria-label={tx("Gửi tin nhắn", "Send message")}
              className="absolute right-1.5 top-1/2 -translate-y-1/2 p-1.5 rounded-lg bg-[#1D4ED8] hover:bg-[#1E40AF] text-white disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
            >
              <Send className="w-3.5 h-3.5" strokeWidth={1.75} />
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
