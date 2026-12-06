import React, { useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertCircle,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  ClipboardCheck,
  CloudSun,
  Contrast,
  Cpu,
  Database,
  Feather,
  FileText,
  FlaskConical,
  FolderKanban,
  KeyRound,
  Layers,
  Leaf,
  Loader2,
  Moon,
  Network,
  PenTool,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Trash2,
  Upload,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import type {
  CourseModeState,
  CourseProjectState,
  CourseWorkspaceItem,
  DepthMode,
  DisciplineCategory,
  DocumentProgress,
  DocumentSummary,
  HealthStatus,
  IngestionStatusData,
  LLMSettingsState,
  SectionAgendaItem,
  SectionDetail,
  StudioTheme,
  UserProfileItem,
} from "../../types";
import type { OmniBoardTab } from "../canvas/MainCanvas";
import { CourseOutlinePopover } from "../canvas/CourseOutlinePopover";
import { deleteDocument, fetchLLMSettings, uploadDocument } from "../../services/api";
import { useI18n, type AppLanguage } from "../../i18n";
import {
  ALL_DISCIPLINE_CATEGORY_LIST,
  getBgExtractionDisplayState,
  getDisciplineLabel,
  getDisciplineShortLabel,
  resolveEffectiveDisciplineCategory,
} from "../../utils/stage2CourseState";
import { LLMSettingsModal } from "./LLMSettingsModal";
import { LemmaAvatar } from "../common/LemmaAvatar";

export interface HeaderOutlineProps {
  tableOfContents: Record<string, string[]>;
  sections: SectionDetail[];
  selectedSection: string;
  activeSubsectionIdx: number;
  completedSubKeys: string[];
  fileName: string;
  displayTitle?: string;
  ingestionStatus: IngestionStatusData | null;
  progress?: DocumentProgress;
  isOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
  onSelectSection: (section: string) => void;
  onSelectSubsection: (section: string, subIdx: number) => void;
  onStartSubsectionLesson: (section: string, subIdx: number) => void;
  onPrioritizeSection?: (section: string) => void;
}

interface AppHeaderProps {
  health: HealthStatus | null;
  documents: DocumentSummary[];
  selectedDocument: string;
  onSelectDocument: (docName: string) => void;
  onRefreshHealth: () => void;
  onRefreshDocuments: () => void;
  users: UserProfileItem[];
  activeUserId: string;
  onSelectUser: (userId: string) => void;
  onCreateUser: (displayName: string, goal?: string) => Promise<void> | void;
  onDeleteUser: (userId: string) => Promise<void> | void;
  onResetUser: (userId: string) => Promise<void> | void;
  onSelectLanguage?: (language: AppLanguage) => void;
  courses?: CourseWorkspaceItem[];
  selectedCourseId?: string;
  onSelectCourse?: (courseId: string, preferredDocId?: string) => void;
  onOpenUploadModal?: (mode: "create_course" | "add_to_course", courseId?: string) => void;
  studioTheme?: StudioTheme;
  onThemeChange?: (theme: StudioTheme) => void;
  activeCourse?: CourseWorkspaceItem | null;
  onSelectUnifiedSyllabus?: () => void;
  onSelectCourseDoc?: (docId: string) => void;
  onRemoveCourseDoc?: (docId: string) => Promise<void> | void;
  outlineProps?: HeaderOutlineProps;
  activeOmniTab?: OmniBoardTab;
  onOmniTabChange?: (tab: OmniBoardTab) => void;
  dueFsrsCount?: number;
  isTimeTravel?: boolean;
  onExitTimeTravel?: () => void;
  isReaderOpen?: boolean;
  onToggleReader?: () => void;
  depthMode?: DepthMode;
  onDepthModeChange?: (mode: DepthMode) => void;
  courseModeState?: CourseModeState | null;
  courseProjectState?: CourseProjectState | null;
  onDisciplineChange?: (category: DisciplineCategory | null) => void;
  onToggleCourseProject?: (enabled: boolean) => void;
  isProjectPanelOpen?: boolean;
  onToggleProjectPanel?: () => void;
  onStartLesson?: () => void;
  teachLabel?: string;
  onSpawnSimulation?: () => void;
  isLoadingSimulation?: boolean;
  sectionAgenda?: SectionAgendaItem[];
  isLLMModalOpen?: boolean;
  onLLMModalOpenChange?: (open: boolean) => void;
  llmRefreshSeq?: number;
}

export const AppHeader: React.FC<AppHeaderProps> = ({
  health,
  documents,
  selectedDocument,
  onSelectDocument,
  onRefreshHealth,
  onRefreshDocuments,
  users,
  activeUserId,
  onSelectUser,
  onCreateUser,
  onDeleteUser,
  onResetUser,
  onSelectLanguage,
  courses = [],
  selectedCourseId = "",
  onSelectCourse,
  onOpenUploadModal,
  studioTheme = "swiss",
  onThemeChange,
  activeCourse = null,
  onSelectUnifiedSyllabus,
  onSelectCourseDoc,
  onRemoveCourseDoc,
  outlineProps,
  activeOmniTab = "scratchpad",
  onOmniTabChange,
  dueFsrsCount = 0,
  isTimeTravel = false,
  onExitTimeTravel,
  isReaderOpen = false,
  onToggleReader,
  depthMode = "deep",
  onDepthModeChange,
  courseModeState = null,
  courseProjectState = null,
  onDisciplineChange,
  onToggleCourseProject,
  isProjectPanelOpen = false,
  onToggleProjectPanel,
  onStartLesson,
  teachLabel = "",
  onSpawnSimulation,
  isLoadingSimulation = false,
  sectionAgenda = [],
  isLLMModalOpen: controlledIsLLMModalOpen,
  onLLMModalOpenChange,
  llmRefreshSeq = 0,
}) => {
  const { lang, setLang, tx } = useI18n();
  const [isUploadOpen, setIsUploadOpen] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadSuccess, setUploadSuccess] = useState<string | null>(null);
  const [confirmDeleteDoc, setConfirmDeleteDoc] = useState<string | null>(null);
  const [confirmRemoveDocId, setConfirmRemoveDocId] = useState<string | null>(null);
  const [isCourseModeMenuOpen, setIsCourseModeMenuOpen] = useState(false);

  const [isCourseMenuOpen, setIsCourseMenuOpen] = useState(false);
  const [isTeachMenuOpen, setIsTeachMenuOpen] = useState(false);
  const [isProfileMenuOpen, setIsProfileMenuOpen] = useState(false);
  const [localIsLLMModalOpen, setLocalIsLLMModalOpen] = useState(false);
  const isLLMModalOpen = controlledIsLLMModalOpen ?? localIsLLMModalOpen;
  const setIsLLMModalOpen = (next: boolean) => {
    setLocalIsLLMModalOpen(next);
    onLLMModalOpenChange?.(next);
  };
  const [llmSummary, setLlmSummary] = useState<{ model: string; usableKeys: number } | null>(null);

  const headerRef = useRef<HTMLElement>(null);

  useEffect(() => {
    fetchLLMSettings()
      .then((s) => {
        setLlmSummary({
          model: s.active_model,
          usableKeys: s.telemetry?.usable_keys ?? 1,
        });
      })
      .catch(() => {});
  }, [llmRefreshSeq]);

  useEffect(() => {
    const handleOutside = (e: MouseEvent) => {
      if (headerRef.current && !headerRef.current.contains(e.target as Node)) {
        setIsCourseMenuOpen(false);
        setIsCourseModeMenuOpen(false);
        setIsTeachMenuOpen(false);
        setIsProfileMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, []);

  const [newProfileName, setNewProfileName] = useState("");
  const [newProfileGoal, setNewProfileGoal] = useState("");
  const [profileBusy, setProfileBusy] = useState(false);
  const [profileError, setProfileError] = useState<string | null>(null);
  const [confirmProfileAction, setConfirmProfileAction] = useState<"reset" | "delete" | null>(null);

  const handleLanguagePick = (nextLang: AppLanguage) => {
    if (onSelectLanguage) {
      onSelectLanguage(nextLang);
    } else {
      setLang(nextLang);
    }
  };

  const isConfirmingDelete = Boolean(selectedDocument && confirmDeleteDoc === selectedDocument);
  const activeUser =
    users.find((u) => u.user_id === activeUserId) ||
    ({
      user_id: activeUserId,
      display_name:
        activeUserId === "guest_01" ? tx("Học viên mặc định", "Default Learner") : activeUserId,
      due_count: 0,
    } as UserProfileItem);

  const resolvedCourse =
    activeCourse || courses.find((c) => c.course_id === selectedCourseId) || null;
  const inWorkspace = Boolean(selectedCourseId || selectedDocument);
  const effectiveModeState = courseModeState ?? resolvedCourse?.mode_state ?? null;
  const effectiveProjectState = courseProjectState ?? resolvedCourse?.project_state ?? null;
  const effectiveDiscipline = resolveEffectiveDisciplineCategory(effectiveModeState);
  const autoDetectedDiscipline =
    effectiveModeState?.discipline_profile?.category ?? effectiveDiscipline;
  const bgState = getBgExtractionDisplayState(effectiveModeState);
  const resolvedBgStatus =
    bgState.status !== "idle"
      ? bgState.status
      : outlineProps?.ingestionStatus?.status === "completed"
        ? "completed"
        : outlineProps?.ingestionStatus?.status === "processing"
          ? "processing"
          : "idle";
  const resolvedBgProgress =
    bgState.status !== "idle"
      ? bgState.progress
      : outlineProps?.ingestionStatus
        ? Math.round(outlineProps.ingestionStatus.percent || 0)
        : 0;
  const completedMilestonesCount = (
    effectiveProjectState?.workspace?.milestones || []
  ).filter((m) => m.status === "completed").length;
  const totalMilestonesCount = (
    effectiveProjectState?.workspace?.milestones || []
  ).length;

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setUploading(true);
    setUploadError(null);
    setUploadSuccess(null);

    try {
      const res = await uploadDocument(file);
      setUploadSuccess(
        res.status === "processing"
          ? tx(
              `Đã mở khóa mục lục ${res.file_name}. Đang làm giàu dữ liệu ngầm theo từng mục.`,
              `Unlocked outline for ${res.file_name}. Enriching sections in the background.`
            )
          : tx(
              `Đã nạp hoàn tất tài liệu ${res.file_name}.`,
              `Successfully ingested ${res.file_name}.`
            )
      );
      onRefreshDocuments();
      onSelectDocument(res.file_name);
      setTimeout(() => {
        setIsUploadOpen(false);
        setUploadSuccess(null);
      }, res.status === "processing" ? 1000 : 1400);
    } catch (err: unknown) {
      const msg =
        err instanceof Error ? err.message : tx("Tải tài liệu thất bại.", "Upload failed.");
      setUploadError(msg);
    } finally {
      setUploading(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!selectedDocument) return;
    try {
      await deleteDocument(selectedDocument);
      setConfirmDeleteDoc(null);
      onSelectDocument("");
      onRefreshDocuments();
    } catch (err) {
      console.warn("Failed to delete document:", err);
      setConfirmDeleteDoc(null);
    }
  };

  const handleCreateProfileSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newProfileName.trim() || profileBusy) return;
    setProfileBusy(true);
    setProfileError(null);
    try {
      await onCreateUser(newProfileName.trim(), newProfileGoal.trim());
      setNewProfileName("");
      setNewProfileGoal("");
      setConfirmProfileAction(null);
    } catch (err: unknown) {
      setProfileError(
        err instanceof Error
          ? err.message
          : tx("Không thể tạo hồ sơ.", "Could not create profile.")
      );
    } finally {
      setProfileBusy(false);
    }
  };

  const getStatusClasses = (status?: string) => {
    if (status === "connected") {
      return { dot: "bg-[#1D4ED8]", tag: "" };
    }
    if (status === "local_disk") {
      return { dot: "bg-[#15803D]", tag: "Local" };
    }
    if (status === "error") {
      return { dot: "bg-[#BE123C]", tag: "" };
    }
    return { dot: "bg-[#D97706]", tag: "" };
  };

  const neoStyle = getStatusClasses(health?.components.neo4j.status);
  const qdrantStyle = getStatusClasses(health?.components.qdrant.status);
  const llmStyle = getStatusClasses(health?.components.llm.status);

  const hasAnyError =
    health?.components.neo4j.status === "error" ||
    health?.components.qdrant.status === "error" ||
    health?.components.llm.status === "error";
  const isLocalMode =
    health?.components.neo4j.status === "local_disk" ||
    health?.components.qdrant.status === "local_disk";
  const allReady = health?.components.llm.status === "connected" && !hasAnyError;

  const pulseDot = hasAnyError
    ? "bg-[#BE123C]"
    : isLocalMode
      ? "bg-[#15803D]"
      : allReady
        ? "bg-[#1D4ED8]"
        : "bg-[#D97706]";

  const modeTabs: Array<{ id: OmniBoardTab; label: string; icon: React.ReactNode }> = [
    {
      id: "scratchpad",
      label: tx("Bảng", "Board"),
      icon: <PenTool className="w-3 h-3" strokeWidth={1.75} />,
    },
    {
      id: "graph",
      label: tx("Bản đồ", "Graph"),
      icon: <Network className="w-3 h-3" strokeWidth={1.75} />,
    },
    {
      id: "quiz",
      label: tx("Ôn tập", "Review"),
      icon: <ClipboardCheck className="w-3 h-3" strokeWidth={1.75} />,
    },
    {
      id: "project",
      label: tx("Dự án", "Project"),
      icon: <FolderKanban className="w-3 h-3" strokeWidth={1.75} />,
    },
  ];

  const themeOptions: Array<{ id: StudioTheme; label: string; icon: React.ReactNode }> = [
    {
      id: "swiss",
      label: tx("Xám sương dịu (Mặc định)", "Soft Mist Grey (Default)"),
      icon: <CloudSun className="w-3 h-3" strokeWidth={1.85} />,
    },
    {
      id: "sage",
      label: tx("Xanh lá dịu (Sage)", "Soft Sage Green"),
      icon: <Leaf className="w-3 h-3" strokeWidth={1.85} />,
    },
    {
      id: "ivory",
      label: tx("Giấy ngà ấm (Ivory)", "Warm Ivory Paper"),
      icon: <Feather className="w-3 h-3" strokeWidth={1.85} />,
    },
    {
      id: "slate",
      label: tx("Xám đen (Slate)", "Slate Charcoal"),
      icon: <Contrast className="w-3 h-3" strokeWidth={1.85} />,
    },
    {
      id: "dark",
      label: tx("Đêm sâu (Obsidian)", "Deep Graphite Dark"),
      icon: <Moon className="w-3 h-3" strokeWidth={1.85} />,
    },
  ];

  const coveredAgendaCount = sectionAgenda.filter((it) => it.covered).length;

  return (
    <>
      <header
        ref={headerRef}
        className="sticky top-0 z-40 h-14 bg-[var(--surface-primary)]/95 backdrop-blur-md border-b border-[var(--border-hairline)] px-4 lg:px-5 shrink-0"
      >
        <div className="mx-auto max-w-[1680px] h-full flex items-center justify-between gap-3">
          {/* LEFT ZONE: Brand / Course & Files Popover / 3-Tier Outline */}
          <div className="flex-1 min-w-0 flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                if (selectedCourseId && onSelectCourse) {
                  onSelectCourse("");
                }
              }}
              title={
                selectedCourseId
                  ? tx("Quay về Sảnh các môn học", "Back to Course Hub")
                  : "Lemma — Quiet Monograph Studio"
              }
              className="inline-flex items-center gap-2 rounded-lg p-0.5 pr-1 hover:bg-[var(--surface-subtle)] transition-colors shrink-0"
            >
              <LemmaAvatar size="sm" shape="rounded" />
              <span
                className={
                  inWorkspace
                    ? "hidden xl:inline text-sm font-bold tracking-[-0.02em] text-[var(--ink-primary)]"
                    : "hidden sm:inline text-sm font-bold tracking-[-0.02em] text-[var(--ink-primary)]"
                }
              >
                Lemma
              </span>
            </button>

            {onSelectCourse ? (
              <div
                className={`relative min-w-0 ${
                  inWorkspace
                    ? "max-w-[180px] sm:max-w-[230px] lg:max-w-[280px] 2xl:max-w-[340px]"
                    : "max-w-[200px] sm:max-w-[280px]"
                }`}
              >
                <button
                  type="button"
                  onClick={() => {
                    setIsTeachMenuOpen(false);
                    setIsCourseModeMenuOpen(false);
                    setIsProfileMenuOpen(false);
                    setConfirmRemoveDocId(null);
                    setIsCourseMenuOpen((v) => !v);
                  }}
                  aria-expanded={isCourseMenuOpen}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg hover:bg-[var(--surface-subtle)] text-[13px] font-medium text-[var(--ink-primary)] max-w-full min-w-0 transition-colors"
                  title={
                    resolvedCourse?.title || tx("Không gian các môn học", "Learning Space · Courses")
                  }
                >
                  <span className="truncate font-semibold">
                    {resolvedCourse?.title || tx("Tất cả môn học", "Courses")}
                  </span>
                  {resolvedCourse && (
                    <span className="hidden sm:inline text-[11px] font-mono tabular-nums text-[var(--ink-muted)] shrink-0">
                      ({resolvedCourse.doc_count})
                    </span>
                  )}
                  <ChevronDown className="w-3.5 h-3.5 text-[var(--ink-muted)] shrink-0" strokeWidth={1.75} />
                </button>

                {isCourseMenuOpen && (
                  <div
                    role="dialog"
                    aria-label={tx("Môn học và Tài liệu", "Courses & Files")}
                    className="absolute left-0 mt-2 w-80 max-w-[calc(100vw-2rem)] rounded-2xl bg-[var(--surface-elevated)] border border-[var(--border-strong)] shadow-popover z-50 p-3 space-y-3"
                  >
                    <div className="flex items-center justify-between gap-2 pb-2 border-b border-[var(--border-hairline)]">
                      <span className="text-[11px] font-semibold uppercase tracking-wider text-[var(--ink-muted)]">
                        {tx("Môn học", "Workspaces")}
                      </span>
                      <div className="flex items-center gap-1.5">
                        {selectedCourseId && (
                          <button
                            type="button"
                            onClick={() => {
                              setIsCourseMenuOpen(false);
                              onSelectCourse("");
                            }}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[var(--surface-subtle)] hover:bg-[var(--accent-soft)] text-[11px] font-medium text-[var(--ink-primary)] hover:text-[var(--accent-ink)] transition-colors"
                          >
                            <Layers className="w-3 h-3" strokeWidth={1.75} />
                            <span>{tx("Sảnh chính", "Hub")}</span>
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => {
                            setIsCourseMenuOpen(false);
                            if (onOpenUploadModal) {
                              onOpenUploadModal("create_course");
                            } else {
                              setIsUploadOpen(true);
                            }
                          }}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[var(--accent-primary)] text-white text-[11px] font-semibold"
                        >
                          <Plus className="w-3 h-3" strokeWidth={2} />
                          <span>{tx("Tạo môn", "New")}</span>
                        </button>
                      </div>
                    </div>

                    <ul className="max-h-40 overflow-y-auto space-y-0.5">
                      {courses.map((c) => {
                        const isCurr = c.course_id === selectedCourseId;
                        return (
                          <li key={c.course_id}>
                            <button
                              type="button"
                              onClick={() => {
                                setIsCourseMenuOpen(false);
                                onSelectCourse(c.course_id);
                              }}
                              className={`w-full text-left px-2.5 py-1.5 rounded-lg text-xs flex items-center justify-between gap-2 transition-colors ${
                                isCurr
                                  ? "bg-[var(--accent-soft)] text-[var(--accent-ink)] font-semibold"
                                  : "text-[var(--ink-primary)] hover:bg-[var(--surface-subtle)]"
                              }`}
                            >
                              <span className="truncate">{c.title}</span>
                              <span className="text-[10px] font-mono tabular-nums text-[var(--ink-muted)] shrink-0">
                                {c.doc_count}
                              </span>
                            </button>
                          </li>
                        );
                      })}
                    </ul>

                    {resolvedCourse && (
                      <div className="pt-2 border-t border-[var(--border-hairline)] space-y-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[11px] font-semibold uppercase tracking-wider text-[var(--ink-muted)]">
                            {tx("Học liệu trong môn", "Course Files")}
                          </span>
                          {onOpenUploadModal && (
                            <button
                              type="button"
                              onClick={() => {
                                setIsCourseMenuOpen(false);
                                onOpenUploadModal("add_to_course", resolvedCourse.course_id);
                              }}
                              className="inline-flex items-center gap-1 text-[11px] font-semibold text-[var(--accent-ink)] hover:underline"
                            >
                              <Plus className="w-3 h-3" strokeWidth={2} />
                              <span>{tx("Thêm file", "Add file")}</span>
                            </button>
                          )}
                        </div>

                        {onSelectUnifiedSyllabus && resolvedCourse.documents.length > 0 && (
                          <button
                            type="button"
                            onClick={() => {
                              setIsCourseMenuOpen(false);
                              onSelectUnifiedSyllabus();
                            }}
                            className={`w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-xs transition-colors ${
                              selectedDocument.startsWith("course::")
                                ? "bg-[var(--accent-soft)] text-[var(--accent-ink)] font-semibold"
                                : "text-[var(--ink-primary)] hover:bg-[var(--surface-subtle)]"
                            }`}
                          >
                            <Sparkles className="w-3.5 h-3.5 shrink-0 text-[var(--accent-ink)]" strokeWidth={1.75} />
                            <span>{tx("Giáo án hợp nhất toàn môn", "Unified Course Syllabus")}</span>
                          </button>
                        )}

                        <div className="max-h-36 overflow-y-auto space-y-1">
                          {resolvedCourse.documents.map((doc) => {
                            const isActiveDoc =
                              !selectedDocument.startsWith("course::") && doc.doc_id === selectedDocument;
                            const isBusyDoc =
                              doc.ingestion_status === "processing" || doc.ingestion_status === "queued";
                            const isConfirmRem = confirmRemoveDocId === doc.doc_id;
                            return (
                              <div
                                key={doc.doc_id}
                                className={`flex items-center justify-between gap-1.5 px-2.5 py-1.5 rounded-lg text-xs ${
                                  isActiveDoc
                                    ? "bg-[var(--accent-soft)] text-[var(--accent-ink)] font-semibold"
                                    : "text-[var(--ink-primary)] hover:bg-[var(--surface-subtle)]"
                                }`}
                              >
                                <button
                                  type="button"
                                  onClick={() => {
                                    setIsCourseMenuOpen(false);
                                    onSelectCourseDoc?.(doc.doc_id);
                                  }}
                                  className="flex items-center gap-1.5 min-w-0 flex-1 text-left"
                                >
                                  {isBusyDoc ? (
                                    <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" />
                                  ) : (
                                    <FileText className="w-3.5 h-3.5 shrink-0 text-[var(--ink-muted)]" strokeWidth={1.75} />
                                  )}
                                  <span className="truncate">{doc.display_name}</span>
                                </button>
                                {onRemoveCourseDoc && !isConfirmRem && (
                                  <button
                                    type="button"
                                    onClick={() => setConfirmRemoveDocId(doc.doc_id)}
                                    title={tx("Xóa file khỏi môn này", "Remove file from course")}
                                    className="p-0.5 text-[var(--ink-muted)] hover:text-[#BE123C]"
                                  >
                                    <X className="w-3 h-3" strokeWidth={1.9} />
                                  </button>
                                )}
                                {onRemoveCourseDoc && isConfirmRem && (
                                  <span className="inline-flex items-center gap-1 shrink-0">
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setConfirmRemoveDocId(null);
                                        void onRemoveCourseDoc(doc.doc_id);
                                      }}
                                      className="px-1.5 py-0.5 rounded bg-[#BE123C] text-white text-[10px] font-semibold"
                                    >
                                      {tx("Xóa", "Del")}
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => setConfirmRemoveDocId(null)}
                                      className="px-1 py-0.5 rounded bg-[var(--surface-primary)] text-[var(--ink-muted)] text-[10px]"
                                    >
                                      {tx("Hủy", "No")}
                                    </button>
                                  </span>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            ) : (
              <div className="flex items-center gap-1.5 min-w-0">
                <div className="flex items-center gap-1.5 min-w-0 bg-[var(--surface-subtle)] px-2 py-1 rounded-lg border border-[var(--border-hairline)]">
                  <BookOpen className="w-3.5 h-3.5 text-[var(--ink-muted)] shrink-0" strokeWidth={1.75} />
                  <select
                    id="document-selector"
                    name="document_selector"
                    value={selectedDocument}
                    onChange={(e) => {
                      setConfirmDeleteDoc(null);
                      onSelectDocument(e.target.value);
                    }}
                    aria-label={tx("Chọn tài liệu học tập", "Select study document")}
                    className="bg-transparent text-xs font-medium text-[var(--ink-primary)] focus:outline-none cursor-pointer pr-1 min-w-0 max-w-[140px] sm:max-w-[200px]"
                  >
                    {documents.length === 0 ? (
                      <option value="">{tx("Chưa có tài liệu nào", "No documents uploaded")}</option>
                    ) : (
                      documents.map((doc) => (
                        <option key={doc.file_name} value={doc.file_name}>
                          {doc.file_name}
                        </option>
                      ))
                    )}
                  </select>
                </div>
                <button
                  type="button"
                  onClick={() => setIsUploadOpen(true)}
                  className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[var(--ink-primary)] text-[var(--surface-primary)] text-[11px] font-medium"
                >
                  <Plus className="w-3.5 h-3.5" strokeWidth={2} />
                  <span className="hidden sm:inline">{tx("Tài liệu", "Upload")}</span>
                </button>
                {selectedDocument && !isConfirmingDelete && (
                  <button
                    type="button"
                    onClick={() => setConfirmDeleteDoc(selectedDocument)}
                    aria-label={tx("Xóa tài liệu đang chọn", "Delete selected document")}
                    className="p-1 rounded-lg text-[var(--ink-muted)] hover:text-[#BE123C]"
                  >
                    <Trash2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                  </button>
                )}
                {isConfirmingDelete && (
                  <div className="flex items-center gap-1 pl-1">
                    <button
                      type="button"
                      onClick={handleConfirmDelete}
                      className="px-2 py-0.5 rounded bg-[#BE123C] text-white text-[11px] font-semibold"
                    >
                      {tx("Xóa", "Delete")}
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmDeleteDoc(null)}
                      className="px-1.5 py-0.5 rounded border border-[var(--border-hairline)] text-[11px]"
                    >
                      {tx("Hủy", "Cancel")}
                    </button>
                  </div>
                )}
              </div>
            )}

            {inWorkspace && outlineProps && outlineProps.sections.length > 0 && (
              <>
                <span aria-hidden="true" className="text-[var(--border-strong)] text-xs select-none hidden sm:inline">
                  /
                </span>
                <CourseOutlinePopover
                  tableOfContents={outlineProps.tableOfContents}
                  sections={outlineProps.sections}
                  selectedSection={outlineProps.selectedSection}
                  activeSubsectionIdx={outlineProps.activeSubsectionIdx}
                  completedSubKeys={outlineProps.completedSubKeys}
                  fileName={outlineProps.fileName}
                  displayTitle={outlineProps.displayTitle}
                  ingestionStatus={outlineProps.ingestionStatus}
                  progress={outlineProps.progress}
                  projectState={effectiveProjectState}
                  isOpen={outlineProps.isOpen}
                  onOpenChange={outlineProps.onOpenChange}
                  onSelectSection={outlineProps.onSelectSection}
                  onSelectSubsection={outlineProps.onSelectSubsection}
                  onStartSubsectionLesson={outlineProps.onStartSubsectionLesson}
                  onPrioritizeSection={outlineProps.onPrioritizeSection}
                />
              </>
            )}
          </div>

          {/* CENTER ZONE: Whisper Board · Graph · Review Segmented Control + Text Reader */}
          {inWorkspace && onOmniTabChange && (
            <div className="hidden md:flex items-center gap-1 2xl:gap-1.5 shrink-0 relative z-10">
              <nav
                aria-label={tx("Chế độ bảng", "Workspace Mode")}
                className="inline-flex items-center p-0.5 rounded-full bg-[var(--surface-subtle)] border border-[var(--border-hairline)]"
              >
                {modeTabs.map((t) => {
                  const isActive = activeOmniTab === t.id;
                  return (
                    <button
                      key={t.id}
                      type="button"
                      data-testid={`omni-tab-${t.id}`}
                      onClick={() => {
                        if (isTimeTravel && onExitTimeTravel) onExitTimeTravel();
                        onOmniTabChange(t.id);
                      }}
                      className={`inline-flex items-center gap-1 2xl:gap-1.5 px-2 2xl:px-2.5 py-1 rounded-full text-[11px] whitespace-nowrap transition-all duration-150 ${
                        isActive
                          ? "bg-[var(--surface-elevated)] text-[var(--ink-primary)] font-semibold shadow-sm"
                          : "text-[var(--ink-muted)] hover:text-[var(--ink-primary)] font-medium"
                      }`}
                    >
                      {t.icon}
                      <span>{t.label}</span>
                      {t.id === "quiz" && dueFsrsCount > 0 && (
                        <span
                          className={`px-1.5 rounded-full text-[10px] font-mono tabular-nums ${
                            isActive
                              ? "bg-[var(--accent-primary)] text-white"
                              : "bg-[var(--accent-soft)] text-[var(--accent-ink)]"
                          }`}
                        >
                          {dueFsrsCount}
                        </span>
                      )}
                      {t.id === "project" && totalMilestonesCount > 0 && (
                        <span
                          className={`px-1.5 rounded-full text-[10px] font-mono tabular-nums ${
                            isActive
                              ? "bg-[var(--accent-soft)] text-[var(--accent-ink)]"
                              : "bg-[var(--surface-elevated)] text-[var(--ink-muted)]"
                          }`}
                        >
                          {completedMilestonesCount}/{totalMilestonesCount}
                        </span>
                      )}
                    </button>
                  );
                })}
              </nav>

              {onToggleReader && outlineProps?.selectedSection && outlineProps.sections.length > 0 && (
                <button
                  type="button"
                  data-testid="header-reader-toggle-btn"
                  onClick={onToggleReader}
                  className={`inline-flex items-center gap-1 px-2 2xl:px-2.5 py-1 rounded-full border text-[11px] font-medium whitespace-nowrap transition-colors ${
                    isReaderOpen
                      ? "bg-[var(--accent-soft)] border-[var(--accent-border)] text-[var(--accent-ink)] font-semibold"
                      : "bg-transparent border-[var(--border-hairline)] text-[var(--ink-muted)] hover:text-[var(--ink-primary)] hover:bg-[var(--surface-subtle)]"
                  }`}
                  title={tx("Mở Sách giáo trình song song", "Toggle Reference Textbook Reader")}
                >
                  <BookOpen className="w-3 h-3" strokeWidth={1.75} />
                  <span>{isReaderOpen ? tx("Đóng Sách", "Close Text") : tx("Sách", "Text")}</span>
                </button>
              )}
            </div>
          )}

          {/* RIGHT ZONE: 3 Clean Controls — [Deep · STEM ● ▾] + [▶ Teach | ▾] + [Profile ▾] */}
          <div className="flex items-center gap-2 shrink-0">
            {inWorkspace && (resolvedCourse || onDepthModeChange) && (
              <div className="relative">
                <button
                  type="button"
                  data-testid="course-mode-popover-trigger"
                  aria-expanded={isCourseModeMenuOpen}
                  onClick={() => {
                    setIsCourseMenuOpen(false);
                    setIsTeachMenuOpen(false);
                    setIsProfileMenuOpen(false);
                    setIsCourseModeMenuOpen((v) => !v);
                  }}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full border text-xs font-semibold whitespace-nowrap transition-colors ${
                    isCourseModeMenuOpen
                      ? "bg-[var(--surface-elevated)] border-[var(--accent-primary)] text-[var(--ink-primary)] shadow-sm"
                      : "bg-[var(--surface-subtle)] border-[var(--border-hairline)] text-[var(--ink-primary)] hover:border-[var(--border-strong)]"
                  }`}
                >
                  <span>{depthMode === "express" ? "Express" : "Deep"}</span>
                  {resolvedCourse && (
                    <>
                      <span className="text-[var(--border-strong)]">·</span>
                      <span
                        data-testid="course-discipline-badge"
                        className="text-[var(--accent-ink)] max-w-[80px] truncate"
                      >
                        {getDisciplineShortLabel(effectiveDiscipline, lang)}
                      </span>
                      <span
                        data-testid="bg-extraction-status-badge"
                        data-status={resolvedBgStatus}
                        title={
                          resolvedBgStatus === "completed"
                            ? tx("Xây nền ngầm hoàn tất — chuyển Deep/Express tức thì 0 giây", "Background extraction complete — 0s lossless switch ready")
                            : tx(`Đang trích xuất hình vẽ & đồ thị ngầm (${resolvedBgProgress}%)`, `Extracting figures & graph in background (${resolvedBgProgress}%)`)
                        }
                        className="inline-flex items-center gap-1"
                      >
                        {resolvedBgStatus === "completed" ? (
                          <span className="w-2 h-2 rounded-full bg-[#15803D]" />
                        ) : resolvedBgStatus === "processing" || resolvedBgStatus === "pending" ? (
                          <Loader2 className="w-3 h-3 animate-spin text-[#1D4ED8]" strokeWidth={2.2} />
                        ) : (
                          <span className="w-2 h-2 rounded-full bg-[var(--ink-muted)]/50" />
                        )}
                      </span>
                    </>
                  )}
                  <ChevronDown className="w-3.5 h-3.5 text-[var(--ink-muted)] shrink-0" strokeWidth={1.75} />
                </button>

                {isCourseModeMenuOpen && (
                  <div
                    role="dialog"
                    data-testid="course-mode-popover"
                    aria-label={tx("Cấu hình chế độ môn học & Project", "Course Mode & Project Settings")}
                    className="absolute right-0 top-full mt-2 w-80 max-w-[calc(100vw-2rem)] rounded-2xl bg-[var(--surface-elevated)] border border-[var(--border-strong)] shadow-popover z-50 p-3.5 space-y-3.5"
                  >
                    {onDepthModeChange && (
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[11px] font-semibold uppercase tracking-wider text-[var(--ink-muted)]">
                            {tx("Độ sâu môn học (0s)", "Course Depth (0s)")}
                          </span>
                          <span
                            className={`text-[10.5px] font-mono tabular-nums font-medium ${
                              resolvedBgStatus === "completed"
                                ? "text-[#15803D]"
                                : resolvedBgStatus === "processing" || resolvedBgStatus === "pending"
                                  ? "text-[#1D4ED8]"
                                  : "text-[var(--ink-muted)]"
                            }`}
                          >
                            {resolvedBgStatus === "completed"
                              ? tx("Sẵn sàng 0s · 100%", "Deep Ready · 100%")
                              : resolvedBgStatus === "processing" || resolvedBgStatus === "pending"
                                ? tx(`Đang xây nền ${resolvedBgProgress}%`, `BG ${resolvedBgProgress}%`)
                                : tx("Nền chờ", "BG Idle")}
                          </span>
                        </div>
                        <div
                          role="group"
                          aria-label={tx("Chế độ độ sâu toàn môn", "Course Depth Mode")}
                          className="grid grid-cols-2 gap-1 p-0.5 rounded-xl bg-[var(--surface-subtle)] border border-[var(--border-hairline)]"
                        >
                          <button
                            type="button"
                            data-testid="depth-mode-deep"
                            aria-pressed={depthMode === "deep"}
                            onClick={() => onDepthModeChange("deep")}
                            className={`px-2.5 py-1.5 rounded-lg text-xs font-semibold transition-colors ${
                              depthMode === "deep"
                                ? "bg-[var(--surface-elevated)] text-[var(--ink-primary)] shadow-sm"
                                : "text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                            }`}
                          >
                            {tx("Chuyên sâu (Deep)", "Deep")}
                          </button>
                          <button
                            type="button"
                            data-testid="depth-mode-express"
                            aria-pressed={depthMode === "express"}
                            onClick={() => onDepthModeChange("express")}
                            className={`px-2.5 py-1.5 rounded-lg text-xs font-semibold transition-colors ${
                              depthMode === "express"
                                ? "bg-[var(--surface-elevated)] text-[var(--accent-ink)] shadow-sm"
                                : "text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                            }`}
                          >
                            {tx("Cấp tốc (Express)", "Express")}
                          </button>
                        </div>
                      </div>
                    )}

                    {resolvedCourse && (
                      <div className="space-y-1.5 pt-2.5 border-t border-[var(--border-hairline)]">
                        <label
                          htmlFor="header-course-discipline-select"
                          className="text-[11px] font-semibold uppercase tracking-wider text-[var(--ink-muted)] block"
                        >
                          {tx("Đặc thù ngành học", "Academic Discipline")}
                        </label>
                        <select
                          id="header-course-discipline-select"
                          data-testid="course-discipline-select"
                          aria-label={tx("Chọn đặc thù ngành học", "Select course discipline")}
                          value={effectiveModeState?.discipline_override ?? ""}
                          onChange={(e) => {
                            const val = e.target.value;
                            onDisciplineChange?.(val ? (val as DisciplineCategory) : null);
                          }}
                          className="w-full px-2.5 py-1.5 rounded-xl bg-[var(--surface-subtle)] border border-[var(--border-hairline)] text-xs font-medium text-[var(--ink-primary)] focus:border-[var(--accent-primary)] focus:outline-none cursor-pointer"
                        >
                          <option value="">
                            {tx("Tự động", "Auto")}: {getDisciplineShortLabel(autoDetectedDiscipline, lang)}
                          </option>
                          {ALL_DISCIPLINE_CATEGORY_LIST.map((cat) => (
                            <option key={cat} value={cat}>
                              {getDisciplineLabel(cat, lang)}
                            </option>
                          ))}
                        </select>
                      </div>
                    )}

                    {resolvedCourse && (onToggleCourseProject || onToggleProjectPanel) && (
                      <div className="space-y-2 pt-2.5 border-t border-[var(--border-hairline)]">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[11px] font-semibold uppercase tracking-wider text-[var(--ink-muted)]">
                            {tx("Dự án thực hành", "Course Project")}
                          </span>
                          {onToggleCourseProject && (
                            <button
                              type="button"
                              data-testid="course-project-toggle-btn"
                              aria-pressed={Boolean(effectiveProjectState?.enabled)}
                              onClick={() => onToggleCourseProject(!effectiveProjectState?.enabled)}
                              className={`px-2.5 py-1 rounded-full border text-[11px] font-semibold transition-colors ${
                                effectiveProjectState?.enabled
                                  ? "bg-[#EFF6FF] border-[#93C5FD] text-[#1D4ED8]"
                                  : effectiveProjectState?.frozen
                                    ? "bg-[#FFFBEB] border-[#FDE68A] text-[#92400E]"
                                    : "bg-[var(--surface-subtle)] border-[var(--border-hairline)] text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                              }`}
                            >
                              {effectiveProjectState?.enabled
                                ? tx("Đang bật · Đóng băng", "On · Freeze")
                                : effectiveProjectState?.frozen
                                  ? tx("Đóng băng · Mở lại", "Frozen · Resume")
                                  : tx("Đang tắt · Bật ngay", "Off · Enable")}
                            </button>
                          )}
                        </div>
                        {onToggleProjectPanel && (
                          <button
                            type="button"
                            data-testid="course-project-panel-btn"
                            aria-expanded={isProjectPanelOpen}
                            onClick={() => {
                              setIsCourseModeMenuOpen(false);
                              onToggleProjectPanel();
                            }}
                            className="w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl bg-[var(--surface-subtle)] hover:bg-[var(--accent-soft)] border border-[var(--border-hairline)] text-xs font-semibold text-[var(--ink-primary)] hover:text-[var(--accent-ink)] transition-colors"
                          >
                            <span className="inline-flex items-center gap-1.5">
                              <Layers className="w-3.5 h-3.5 text-[var(--accent-ink)]" strokeWidth={1.8} />
                              <span>{tx("Chọn / Đổi đề tài Project", "Choose / Change Project Topic")}</span>
                            </span>
                            {totalMilestonesCount > 0 && (
                              <span className="font-mono tabular-nums text-[11px] text-[var(--ink-muted)]">
                                {completedMilestonesCount}/{totalMilestonesCount}
                              </span>
                            )}
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {inWorkspace && outlineProps?.selectedSection && onStartLesson && (
              <div className="relative flex items-center">
                <div className="inline-flex items-center rounded-full bg-[var(--accent-primary)] text-white overflow-hidden shadow-sm">
                  <button
                    type="button"
                    onClick={onStartLesson}
                    className="inline-flex items-center gap-1.5 pl-3.5 pr-2 py-1.5 text-xs font-semibold whitespace-nowrap hover:bg-[var(--accent-hover)] transition-colors"
                  >
                    <Play className="w-3.5 h-3.5" strokeWidth={2.2} />
                    <span>{teachLabel || tx("Giảng bài", "Teach")}</span>
                  </button>
                  <button
                    type="button"
                    aria-label={tx("Tùy chọn Mô phỏng & Mục lục giảng", "Simulation & Section Agenda options")}
                    onClick={() => {
                      setIsCourseMenuOpen(false);
                      setIsCourseModeMenuOpen(false);
                      setIsProfileMenuOpen(false);
                      setIsTeachMenuOpen((v) => !v);
                    }}
                    className="pl-1.5 pr-2.5 py-1.5 border-l border-white/20 hover:bg-[var(--accent-hover)] transition-colors"
                  >
                    <ChevronDown className="w-3.5 h-3.5" strokeWidth={2} />
                  </button>
                </div>

                {isTeachMenuOpen && (
                  <div
                    role="dialog"
                    aria-label={tx("Tùy chọn giảng bài", "Teaching options")}
                    className="absolute right-0 top-full mt-2 w-64 rounded-2xl bg-[var(--surface-elevated)] border border-[var(--border-strong)] shadow-popover z-50 p-3 space-y-3"
                  >
                    {onSpawnSimulation && (
                      <button
                        type="button"
                        disabled={isLoadingSimulation}
                        onClick={() => {
                          setIsTeachMenuOpen(false);
                          onSpawnSimulation();
                        }}
                        className="w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl bg-[var(--surface-subtle)] hover:bg-[var(--accent-soft)] border border-[var(--border-hairline)] text-xs font-semibold text-[var(--ink-primary)] hover:text-[var(--accent-ink)] transition-colors disabled:opacity-45"
                      >
                        <span className="inline-flex items-center gap-1.5">
                          <FlaskConical className="w-3.5 h-3.5 text-[var(--accent-ink)]" strokeWidth={1.75} />
                          <span>{isLoadingSimulation ? tx("Đang dựng...", "Building...") : tx("Mở Mô phỏng tương tác", "Explore Simulation")}</span>
                        </span>
                      </button>
                    )}

                    {sectionAgenda.length > 0 && (
                      <div className="pt-2 border-t border-[var(--border-hairline)] space-y-1.5">
                        <div className="flex items-center justify-between text-[11px] text-[var(--ink-muted)]">
                          <span className="font-semibold">{tx("Tiến độ mục học", "Section Agenda")}</span>
                          <span className="font-mono tabular-nums font-semibold text-[var(--ink-primary)]">
                            {coveredAgendaCount}/{sectionAgenda.length}
                          </span>
                        </div>
                        <ul className="max-h-32 overflow-y-auto space-y-1">
                          {sectionAgenda.map((it, idx) => (
                            <li key={it.id || idx} className="flex items-start gap-1.5 text-[11px] text-[var(--ink-muted)]">
                              <span
                                className={`mt-1 w-1.5 h-1.5 rounded-full shrink-0 ${
                                  it.covered ? "bg-[#15803D]" : "bg-[var(--border-strong)]"
                                }`}
                              />
                              <span className={it.covered ? "text-[var(--ink-primary)] font-medium" : ""}>
                                {it.topic}
                              </span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* Unified Learner Profile + Studio Theme + Language + Model & System Health Popover */}
            <div className="relative">
              <button
                type="button"
                id="profile-switcher-trigger"
                aria-expanded={isProfileMenuOpen}
                aria-label={tx("Hồ sơ học viên & Cài đặt hệ thống", "Learner profile & studio settings")}
                onClick={() => {
                  setIsCourseMenuOpen(false);
                  setIsCourseModeMenuOpen(false);
                  setIsTeachMenuOpen(false);
                  setIsProfileMenuOpen((prev) => !prev);
                  setConfirmProfileAction(null);
                  setProfileError(null);
                }}
                className="inline-flex items-center gap-1.5 pl-2 pr-2.5 py-1.5 rounded-full border border-[var(--border-hairline)] bg-[var(--surface-subtle)] hover:bg-[var(--surface-muted)] text-xs font-medium text-[var(--ink-primary)] transition-colors"
              >
                <Users className="w-3.5 h-3.5 text-[var(--accent-ink)] shrink-0" strokeWidth={1.75} />
                <span className="max-w-[60px] 2xl:max-w-[82px] truncate hidden sm:inline font-semibold">
                  {activeUser.display_name}
                </span>
                <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${pulseDot}`} />
                <ChevronDown className="w-3 h-3 text-[var(--ink-muted)]" strokeWidth={1.75} />
              </button>

              {isProfileMenuOpen && (
                <div
                  role="dialog"
                  aria-label={tx("Cài đặt Studio & Hồ sơ học viên", "Studio Settings & Learner Profiles")}
                  className="absolute right-0 mt-2 w-80 max-w-[calc(100vw-2rem)] rounded-2xl bg-[var(--surface-elevated)] border border-[var(--border-strong)] shadow-popover z-50 p-3.5 space-y-3"
                >
                  {/* Top System Bar: VI | EN, LLM & Keys, Health Dots */}
                  <div className="space-y-2 pb-2.5 border-b border-[var(--border-hairline)]">
                    <div className="flex items-center justify-between gap-2">
                      <div
                        role="group"
                        aria-label={tx("Ngôn ngữ giao diện và Gia sư", "UI and AI Tutor Language")}
                        className="inline-flex items-center p-0.5 rounded-full border border-[var(--border-hairline)] bg-[var(--surface-subtle)]"
                      >
                        <button
                          type="button"
                          id="lang-toggle-vi"
                          onClick={() => handleLanguagePick("vi")}
                          aria-pressed={lang === "vi"}
                          className={`px-2 py-0.5 rounded-full text-[11px] font-semibold transition-colors ${
                            lang === "vi"
                              ? "bg-[var(--ink-primary)] text-[var(--surface-primary)]"
                              : "text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                          }`}
                        >
                          VI
                        </button>
                        <button
                          type="button"
                          id="lang-toggle-en"
                          onClick={() => handleLanguagePick("en")}
                          aria-pressed={lang === "en"}
                          className={`px-2 py-0.5 rounded-full text-[11px] font-semibold transition-colors ${
                            lang === "en"
                              ? "bg-[var(--ink-primary)] text-[var(--surface-primary)]"
                              : "text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                          }`}
                        >
                          EN
                        </button>
                      </div>

                      <button
                        type="button"
                        id="llm-settings-trigger"
                        onClick={() => {
                          setIsProfileMenuOpen(false);
                          setIsLLMModalOpen(true);
                        }}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-[var(--border-hairline)] bg-[var(--surface-subtle)] hover:bg-[var(--accent-soft)] text-[11px] font-medium text-[var(--ink-primary)] transition-colors min-w-0"
                      >
                        <KeyRound className="w-3 h-3 text-[var(--accent-ink)] shrink-0" strokeWidth={1.75} />
                        <span className="truncate max-w-[115px] font-mono">
                          {llmSummary?.model || "AI & Keys"}
                        </span>
                        {llmSummary && llmSummary.usableKeys > 0 && (
                          <span className="px-1 rounded bg-[var(--accent-soft)] text-[var(--accent-ink)] font-mono tabular-nums text-[10px]">
                            {llmSummary.usableKeys}k
                          </span>
                        )}
                      </button>

                      <button
                        type="button"
                        aria-label={tx("Đóng bảng cài đặt", "Close settings menu")}
                        onClick={() => setIsProfileMenuOpen(false)}
                        className="p-1 rounded-lg text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                      >
                        <X className="w-3.5 h-3.5" strokeWidth={1.75} />
                      </button>
                    </div>

                    {/* Studio Theme Row (moved cleanly into Profile Menu) */}
                    {onThemeChange && (
                      <div className="flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg bg-[var(--surface-subtle)]">
                        <span className="text-[11px] font-medium text-[var(--ink-muted)]">
                          {tx("Màu giao diện", "Studio Theme")}
                        </span>
                        <div
                          role="group"
                          aria-label={tx("Chọn giao diện màu sắc", "Studio Theme")}
                          className="inline-flex items-center gap-0.5 p-0.5 rounded-full bg-[var(--surface-primary)] border border-[var(--border-hairline)]"
                        >
                          {themeOptions.map((opt) => {
                            const active = studioTheme === opt.id;
                            return (
                              <button
                                key={opt.id}
                                type="button"
                                onClick={() => onThemeChange(opt.id)}
                                aria-pressed={active}
                                title={opt.label}
                                aria-label={opt.label}
                                className={`p-1.5 rounded-full transition-colors ${
                                  active
                                    ? "bg-[var(--accent-soft)] text-[var(--accent-ink)] shadow-sm"
                                    : "text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                                }`}
                              >
                                {opt.icon}
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    )}

                    {/* System Pulse Row */}
                    <div className="flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg bg-[var(--surface-subtle)] text-[11px] text-[var(--ink-muted)]">
                      <div className="flex items-center gap-2.5 flex-wrap">
                        <span className="inline-flex items-center gap-1" title="Neo4j">
                          <Database className="w-3 h-3" strokeWidth={1.75} />
                          <span className={`w-1.5 h-1.5 rounded-full ${neoStyle.dot}`} />
                        </span>
                        <span className="inline-flex items-center gap-1" title="Qdrant">
                          <Layers className="w-3 h-3" strokeWidth={1.75} />
                          <span className={`w-1.5 h-1.5 rounded-full ${qdrantStyle.dot}`} />
                        </span>
                        <span className="inline-flex items-center gap-1" title="LLM">
                          <Cpu className="w-3 h-3" strokeWidth={1.75} />
                          <span className={`w-1.5 h-1.5 rounded-full ${llmStyle.dot}`} />
                        </span>
                        <span className="inline-flex items-center gap-1 font-medium text-[var(--ink-primary)]">
                          <Activity className="w-3 h-3 text-[var(--accent-ink)]" strokeWidth={1.75} />
                          {hasAnyError ? tx("Kiểm tra", "Check") : isLocalMode ? "Local" : tx("Sẵn sàng", "Ready")}
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          onRefreshHealth();
                          onRefreshDocuments();
                        }}
                        title={tx("Làm mới kết nối", "Refresh Connections")}
                        className="p-1 rounded hover:bg-[var(--surface-elevated)] text-[var(--ink-muted)] hover:text-[var(--accent-ink)]"
                      >
                        <RefreshCw className="w-3 h-3" strokeWidth={1.75} />
                      </button>
                    </div>
                  </div>

                  {/* Mobile Workspace Switcher fallback (< md screens) */}
                  {inWorkspace && onOmniTabChange && (
                    <div className="md:hidden pb-2.5 border-b border-[var(--border-hairline)] flex flex-wrap gap-1.5">
                      {modeTabs.map((t) => (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => {
                            setIsProfileMenuOpen(false);
                            onOmniTabChange(t.id);
                          }}
                          className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium ${
                            activeOmniTab === t.id
                              ? "bg-[var(--accent-soft)] text-[var(--accent-ink)] font-semibold"
                              : "bg-[var(--surface-subtle)] text-[var(--ink-muted)]"
                          }`}
                        >
                          {t.icon}
                          <span>{t.label}</span>
                        </button>
                      ))}
                      {onToggleReader && outlineProps?.selectedSection && (
                        <button
                          type="button"
                          onClick={() => {
                            setIsProfileMenuOpen(false);
                            onToggleReader();
                          }}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[var(--surface-subtle)] text-[11px] font-medium text-[var(--ink-primary)]"
                        >
                          <BookOpen className="w-3 h-3" strokeWidth={1.75} />
                          <span>{isReaderOpen ? tx("Đóng Sách", "Close Text") : tx("Sách", "Text")}</span>
                        </button>
                      )}
                    </div>
                  )}

                  {/* Learner Profile Header */}
                  <div className="flex items-center justify-between gap-2">
                    <div>
                      <h4 className="text-xs font-bold text-[var(--ink-primary)]">
                        {tx("Hồ sơ Học viên", "Learner Profiles")}
                      </h4>
                      <p className="text-[11px] text-[var(--ink-muted)]">
                        {tx(
                          "Dùng chung sách · Tách riêng tiến độ",
                          "Shared library · Isolated progress"
                        )}
                      </p>
                    </div>
                  </div>

                  <ul className="max-h-40 overflow-y-auto divide-y divide-[var(--border-hairline)]">
                    {(users.length > 0 ? users : [activeUser]).map((u) => {
                      const isCurrent = u.user_id === activeUserId;
                      return (
                        <li key={u.user_id}>
                          <button
                            type="button"
                            onClick={() => {
                              onSelectUser(u.user_id);
                              setIsProfileMenuOpen(false);
                            }}
                            className={`w-full text-left py-2 px-2 rounded-lg flex items-center justify-between gap-2 transition-colors ${
                              isCurrent
                                ? "bg-[var(--accent-soft)] text-[var(--accent-ink)]"
                                : "hover:bg-[var(--surface-subtle)] text-[var(--ink-primary)]"
                            }`}
                          >
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5">
                                <span className="text-xs font-semibold truncate">{u.display_name}</span>
                                {isCurrent && <Check className="w-3.5 h-3.5 shrink-0" strokeWidth={2} />}
                              </div>
                              <p className="text-[11px] text-[var(--ink-muted)] truncate tabular-nums">
                                {u.goal || tx("Sẵn sàng học tập", "Ready to learn")}
                                {typeof u.learned_count === "number"
                                  ? ` · ${u.learned_count} ${tx("kn", "mastered")}`
                                  : ""}
                              </p>
                            </div>
                            {(u.due_count || 0) > 0 && (
                              <span className="shrink-0 px-1.5 py-0.5 rounded bg-[var(--surface-elevated)] border border-[var(--accent-border)] text-[var(--accent-ink)] text-[11px] font-mono tabular-nums">
                                {u.due_count} {tx("ôn", "due")}
                              </span>
                            )}
                          </button>
                        </li>
                      );
                    })}
                  </ul>

                  <form onSubmit={handleCreateProfileSubmit} className="pt-2 border-t border-[var(--border-hairline)] space-y-2">
                    <span className="text-[11px] font-semibold text-[var(--ink-primary)] block">
                      {tx("Thêm hồ sơ mới", "Add new profile")}
                    </span>
                    <input
                      id="new-profile-name"
                      name="profileName"
                      aria-label={tx("Tên hồ sơ học viên mới", "New learner name")}
                      type="text"
                      value={newProfileName}
                      onChange={(e) => setNewProfileName(e.target.value)}
                      placeholder={tx("VD: Minh Anh (Ôn thi)", "e.g., Alex (Exam Prep)")}
                      className="w-full px-2.5 py-1.5 rounded-lg bg-[var(--surface-subtle)] border border-[var(--border-strong)] text-xs text-[var(--ink-primary)] placeholder-[var(--ink-muted)] focus:outline-none focus:border-[#2563EB]"
                    />
                    <div className="flex items-center gap-1.5">
                      <input
                        id="new-profile-goal"
                        name="profileGoal"
                        aria-label={tx("Mục tiêu học tập (tùy chọn)", "Learning goal (optional)")}
                        type="text"
                        value={newProfileGoal}
                        onChange={(e) => setNewProfileGoal(e.target.value)}
                        placeholder={tx("Mục tiêu (tùy chọn)", "Goal (optional)")}
                        className="flex-1 min-w-0 px-2.5 py-1.5 rounded-lg bg-[var(--surface-subtle)] border border-[var(--border-strong)] text-xs text-[var(--ink-primary)] placeholder-[var(--ink-muted)] focus:outline-none focus:border-[#2563EB]"
                      />
                      <button
                        type="submit"
                        disabled={!newProfileName.trim() || profileBusy}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[var(--ink-primary)] text-[var(--surface-primary)] text-[11px] font-semibold whitespace-nowrap disabled:opacity-40"
                      >
                        <UserPlus className="w-3.5 h-3.5" strokeWidth={1.75} />
                        <span>{tx("Tạo", "Create")}</span>
                      </button>
                    </div>
                  </form>

                  {profileError && <p className="text-[11px] text-[#BE123C]">{profileError}</p>}

                  <div className="pt-2 border-t border-[var(--border-hairline)] flex flex-wrap items-center justify-between gap-2">
                    {!confirmProfileAction ? (
                      <>
                        <button
                          type="button"
                          onClick={() => setConfirmProfileAction("reset")}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[var(--surface-subtle)] border border-[var(--border-hairline)] text-[11px] text-[var(--ink-muted)] hover:text-[#B45309]"
                        >
                          <RotateCcw className="w-3 h-3" strokeWidth={1.75} />
                          <span>{tx("Đặt lại tiến độ", "Reset progress")}</span>
                        </button>
                        {activeUserId !== "guest_01" && (
                          <button
                            type="button"
                            onClick={() => setConfirmProfileAction("delete")}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[#FFF1F2] border border-[#FECDD3] text-[11px] text-[#BE123C]"
                          >
                            <Trash2 className="w-3 h-3" strokeWidth={1.75} />
                            <span>{tx("Xóa hồ sơ", "Delete profile")}</span>
                          </button>
                        )}
                      </>
                    ) : (
                      <div className="w-full flex items-center justify-between gap-2 text-[11px]">
                        <span className="text-[#BE123C] font-medium">
                          {confirmProfileAction === "delete"
                            ? tx(
                                `Xóa hẳn hồ sơ "${activeUser.display_name}"?`,
                                `Permanently delete "${activeUser.display_name}"?`
                              )
                            : tx(
                                `Đặt lại tiến độ "${activeUser.display_name}"?`,
                                `Reset progress for "${activeUser.display_name}"?`
                              )}
                        </span>
                        <div className="flex items-center gap-1 shrink-0">
                          <button
                            type="button"
                            disabled={profileBusy}
                            onClick={async () => {
                              setProfileBusy(true);
                              try {
                                if (confirmProfileAction === "delete") {
                                  await onDeleteUser(activeUserId);
                                } else {
                                  await onResetUser(activeUserId);
                                }
                                setConfirmProfileAction(null);
                                setIsProfileMenuOpen(false);
                              } catch (err: unknown) {
                                setProfileError(
                                  err instanceof Error
                                    ? err.message
                                    : tx("Thao tác thất bại.", "Operation failed.")
                                );
                              } finally {
                                setProfileBusy(false);
                              }
                            }}
                            className="px-2 py-0.5 rounded bg-[#BE123C] text-white font-semibold"
                          >
                            {tx("Xác nhận", "Confirm")}
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmProfileAction(null)}
                            className="px-2 py-0.5 rounded border border-[var(--border-hairline)] text-[var(--ink-muted)]"
                          >
                            {tx("Hủy", "Cancel")}
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      </header>

      {/* Multi-Format Upload Modal */}
      {isUploadOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#0B0D12]/45 backdrop-blur-sm p-4">
          <div className="w-full max-w-md rounded-2xl bg-[var(--surface-elevated)] border border-[var(--border-strong)] p-6 shadow-popover relative">
            <button
              type="button"
              onClick={() => setIsUploadOpen(false)}
              aria-label={tx("Đóng hộp thoại nạp tài liệu", "Close upload dialog")}
              className="absolute top-4 right-4 text-[var(--ink-muted)] hover:text-[var(--ink-primary)] p-1.5 rounded-lg"
            >
              <X className="w-4 h-4" strokeWidth={1.75} />
            </button>

            <div className="flex items-center gap-3 mb-5">
              <div className="w-10 h-10 rounded-xl bg-[var(--ink-primary)] text-[var(--surface-primary)] flex items-center justify-center">
                <Upload className="w-5 h-5" strokeWidth={1.75} />
              </div>
              <div>
                <h3 className="text-base font-bold text-[var(--ink-primary)] tracking-[-0.015em]">
                  {tx("Nạp học liệu mới", "Upload Study Material")}
                </h3>
                <p className="text-xs text-[var(--ink-muted)]">
                  {tx(
                    "Hỗ trợ .md, .txt, .pdf, .pptx, .ppt, .docx (tối đa 50MB)",
                    "Supports .md, .txt, .pdf, .pptx, .ppt, .docx (max 50MB)"
                  )}
                </p>
              </div>
            </div>

            <div className="border-2 border-dashed border-[var(--border-strong)] rounded-xl p-8 text-center hover:border-[#2563EB] bg-[var(--surface-subtle)] cursor-pointer relative group">
              <input
                id="document-upload-input"
                name="document_upload"
                aria-label={tx("Tải tài liệu học liệu mới", "Upload new study material")}
                type="file"
                accept=".md,.txt,.pdf,.pptx,.ppt,.docx"
                onChange={handleFileUpload}
                disabled={uploading}
                className="absolute inset-0 opacity-0 cursor-pointer"
              />
              <div className="w-11 h-11 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border-hairline)] mx-auto mb-3 flex items-center justify-center text-[var(--accent-ink)]">
                <Upload className="w-5 h-5" strokeWidth={1.75} />
              </div>
              <p className="text-sm font-semibold text-[var(--ink-primary)] mb-1">
                {uploading
                  ? tx("Đang phân tích cấu trúc & khởi tạo cây mục lục...", "Parsing document structure...")
                  : tx("Chọn hoặc kéo thả tài liệu vào đây", "Choose or drag a document here")}
              </p>
              <p className="text-xs text-[var(--ink-muted)]">
                {tx(
                  "Hệ thống tách cây 3 cấp và xây dựng Knowledge Graph tự động",
                  "Automatically extracts the 3-tier outline & Knowledge Graph"
                )}
              </p>
            </div>

            {uploadSuccess && (
              <div className="mt-4 p-3 rounded-xl bg-[#F0FDF4] border border-[#BBF7D0] text-[#15803D] text-xs flex items-center gap-2 font-medium">
                <CheckCircle2 className="w-4 h-4 shrink-0" strokeWidth={1.75} />
                <span>{uploadSuccess}</span>
              </div>
            )}

            {uploadError && (
              <div className="mt-4 p-3 rounded-xl bg-[#FFF1F2] border border-[#FECDD3] text-[#BE123C] text-xs flex items-center gap-2 font-medium">
                <AlertCircle className="w-4 h-4 shrink-0" strokeWidth={1.75} />
                <span>{uploadError}</span>
              </div>
            )}
          </div>
        </div>
      )}

      <LLMSettingsModal
        isOpen={isLLMModalOpen}
        refreshSeq={llmRefreshSeq}
        onClose={() => setIsLLMModalOpen(false)}
        onConfigChanged={(s: LLMSettingsState) => {
          setLlmSummary({
            model: s.active_model,
            usableKeys: s.telemetry?.usable_keys ?? 1,
          });
        }}
      />
    </>
  );
};
