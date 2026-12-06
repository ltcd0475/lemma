import React, { useMemo, useState } from "react";
import {
  ArrowRight,
  BookOpen,
  Check,
  CheckCircle2,
  Download,
  FileText,
  FolderKanban,
  FolderOpen,
  Layers,
  Loader2,
  PauseCircle,
  Pencil,
  PlayCircle,
  Plus,
  Search,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { useI18n } from "../../i18n";
import type { CourseWorkspaceItem } from "../../types";
import {
  getBgExtractionDisplayState,
  getDisciplineShortLabel,
  resolveEffectiveCourseDepth,
  resolveEffectiveDisciplineCategory,
} from "../../utils/stage2CourseState";

interface CourseHubGridProps {
  courses: CourseWorkspaceItem[];
  searchQuery?: string;
  onSearchQueryChange?: (query: string) => void;
  hubViewMode?: "courses" | "projects";
  onHubViewModeChange?: (mode: "courses" | "projects") => void;
  onOpenCourse: (courseId: string, preferredDocId?: string) => void;
  onOpenCourseProject?: (courseId: string, initTopicPicker?: boolean) => void;
  onToggleCourseProjectForCourse?: (courseId: string, enabled: boolean) => Promise<void> | void;
  onExportCourseProject?: (courseId: string) => Promise<void> | void;
  onOpenUploadModal: (mode: "create_course" | "add_to_course", courseId?: string) => void;
  onRenameCourse: (courseId: string, newTitle: string) => Promise<void> | void;
  onDeleteCourse: (courseId: string) => Promise<void> | void;
  onOpenCourseFsrs?: (courseId: string) => void;
}

function getFileExtTag(filename: string): string {
  const parts = String(filename || "").split(".");
  const ext = parts.length > 1 ? parts[parts.length - 1].toUpperCase() : "DOC";
  return ext.slice(0, 4);
}

export const CourseHubGrid: React.FC<CourseHubGridProps> = ({
  courses,
  searchQuery: controlledSearchQuery,
  onSearchQueryChange,
  hubViewMode: controlledHubViewMode,
  onHubViewModeChange,
  onOpenCourse,
  onOpenCourseProject,
  onToggleCourseProjectForCourse,
  onExportCourseProject,
  onOpenUploadModal,
  onRenameCourse,
  onDeleteCourse,
  onOpenCourseFsrs,
}) => {
  const { lang, tx } = useI18n();
  const [localSearchQuery, setLocalSearchQuery] = useState("");
  const [localHubViewMode, setLocalHubViewMode] = useState<"courses" | "projects">("courses");
  const [projectStatusFilter, setProjectStatusFilter] = useState<
    "all" | "active" | "completed" | "frozen" | "uninitialized"
  >("all");
  const [busyProjectCourseId, setBusyProjectCourseId] = useState<string | null>(null);
  const effectiveHubViewMode = controlledHubViewMode ?? localHubViewMode;
  const setEffectiveHubViewMode = (mode: "courses" | "projects") => {
    setLocalHubViewMode(mode);
    onHubViewModeChange?.(mode);
  };
  const searchQuery = controlledSearchQuery ?? localSearchQuery;
  const setSearchQuery = (nextQuery: string) => {
    setLocalSearchQuery(nextQuery);
    onSearchQueryChange?.(nextQuery);
  };
  const [editingCourseId, setEditingCourseId] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState("");
  const [savingCourseId, setSavingCourseId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingCourseId, setDeletingCourseId] = useState<string | null>(null);

  const filteredCourses = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return courses;
    return courses.filter((c) => {
      if (c.title.toLowerCase().includes(q)) return true;
      if ((c.description || "").toLowerCase().includes(q)) return true;
      return (c.documents || []).some(
        (d) =>
          (d.display_name || "").toLowerCase().includes(q) ||
          (d.original_filename || "").toLowerCase().includes(q)
      );
    });
  }, [courses, searchQuery]);

  const totals = useMemo(() => {
    let docs = 0;
    let due = 0;
    let projects = 0;
    for (const c of courses) {
      docs += Number(c.doc_count ?? c.documents?.length ?? 0);
      due += Number(c.due_count || 0);
      if (c.project_state?.workspace && c.project_state?.selection_mode !== "none") {
        projects += 1;
      }
    }
    return { courses: courses.length, docs, due, projects };
  }, [courses]);

  const projectPortfolioItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return courses
      .map((course) => {
        const ps = course.project_state;
        const ws = ps?.workspace && ps?.selection_mode !== "none" ? ps.workspace : null;
        const milestones = ws?.milestones || [];
        const completedCount = milestones.filter((m) => m.status === "completed").length;
        const totalCount = milestones.length;
        const pct = ws ? Math.max(0, Math.min(100, Math.round(ws.completion_percent || 0))) : 0;
        const isCompleted = Boolean(ws && totalCount > 0 && completedCount === totalCount);
        const bucket: "active" | "completed" | "frozen" | "uninitialized" = !ws
          ? "uninitialized"
          : ps?.frozen && !ps?.enabled
            ? "frozen"
            : isCompleted
              ? "completed"
              : "active";
        const activeMs =
          milestones.find((m) => m.milestone_id === ws?.active_milestone_id) ||
          milestones.find((m) => m.status !== "completed") ||
          milestones[0] ||
          null;
        return { course, ps, ws, milestones, completedCount, totalCount, pct, bucket, activeMs };
      })
      .filter((item) => {
        if (projectStatusFilter !== "all" && item.bucket !== projectStatusFilter) return false;
        if (!q) return true;
        return (
          item.course.title.toLowerCase().includes(q) ||
          (item.ws?.title || "").toLowerCase().includes(q) ||
          (item.ws?.summary || "").toLowerCase().includes(q) ||
          (item.activeMs?.title || "").toLowerCase().includes(q)
        );
      });
  }, [courses, projectStatusFilter, searchQuery]);

  const handleSaveRename = async (courseId: string) => {
    const trimmed = editingTitle.trim();
    if (!trimmed) {
      setEditingCourseId(null);
      return;
    }
    setSavingCourseId(courseId);
    try {
      await onRenameCourse(courseId, trimmed);
      setEditingCourseId(null);
    } finally {
      setSavingCourseId(null);
    }
  };

  const handleConfirmDelete = async (courseId: string) => {
    setDeletingCourseId(courseId);
    try {
      await onDeleteCourse(courseId);
      setConfirmDeleteId(null);
    } finally {
      setDeletingCourseId(null);
    }
  };

  return (
    <div className="flex flex-col h-full bg-[#FAFBFD] text-[#0B0D12]">
      {/* Desk Header Bar */}
      <div className="px-5 py-4 bg-white border-b border-[#E2E7F0] flex flex-wrap items-center justify-between gap-3 shrink-0">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Layers className="w-4 h-4 text-[#1D4ED8] shrink-0" strokeWidth={1.9} />
            <h1 className="text-[17px] font-bold tracking-[-0.02em] text-[#0B0D12]">
              {tx("Không gian môn học", "Learning Workspaces")}
            </h1>
          </div>
          <p className="text-xs text-[#4B5565] mt-0.5 leading-relaxed">
            {tx(
              "Mỗi ô là một learning space môn học độc lập. Chọn môn để vào bàn học hoặc hỏi Cố vấn đa môn ở khung chat bên trái.",
              "Each learning space is an independent course learning space. Open a course to enter its workspace or chat across all courses on the left."
            )}
          </p>
        </div>

        <div className="flex items-center gap-2.5 shrink-0 flex-wrap">
          <div
            role="tablist"
            aria-label={tx("Chuyển góc nhìn Sảnh chính", "Switch Lobby View")}
            className="inline-flex items-center p-0.5 rounded-xl bg-[#F1F5F9] border border-[#E2E7F0]"
          >
            <button
              type="button"
              role="tab"
              data-testid="hub-view-courses"
              aria-selected={effectiveHubViewMode === "courses"}
              onClick={() => setEffectiveHubViewMode("courses")}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
                effectiveHubViewMode === "courses"
                  ? "bg-white text-[#0B0D12] shadow-sm"
                  : "text-[#4B5565] hover:text-[#0B0D12]"
              }`}
            >
              <Layers className="w-3.5 h-3.5" strokeWidth={1.85} />
              <span>{tx("Môn học", "Courses")}</span>
              <span className="font-mono text-[10.5px] opacity-75 tabular-nums">({totals.courses})</span>
            </button>
            <button
              type="button"
              role="tab"
              data-testid="hub-view-projects"
              aria-selected={effectiveHubViewMode === "projects"}
              onClick={() => setEffectiveHubViewMode("projects")}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
                effectiveHubViewMode === "projects"
                  ? "bg-white text-[#1D4ED8] shadow-sm"
                  : "text-[#4B5565] hover:text-[#0B0D12]"
              }`}
            >
              <FolderKanban className="w-3.5 h-3.5" strokeWidth={1.85} />
              <span>{tx("Dự án", "Projects")}</span>
              <span className="font-mono text-[10.5px] opacity-75 tabular-nums">({totals.projects})</span>
            </button>
          </div>

          <button
            type="button"
            onClick={() => onOpenUploadModal("create_course")}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-[#0B0D12] hover:bg-[#1D4ED8] text-white text-xs font-semibold whitespace-nowrap transition-all duration-150 active:scale-[0.985]"
          >
            <Plus className="w-3.5 h-3.5" strokeWidth={2.2} />
            <span>{tx("Tạo môn học", "New course")}</span>
          </button>
        </div>
      </div>

      {/* Filter Strip */}
      {courses.length > 0 && (
        <div className="px-5 py-2.5 bg-white/70 border-b border-[#E2E7F0] flex flex-wrap items-center justify-between gap-3 shrink-0">
          <div className="relative flex-1 min-w-[200px] max-w-md">
            <Search
              className="w-3.5 h-3.5 text-[#697586] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none"
              strokeWidth={1.75}
            />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder={
                effectiveHubViewMode === "projects"
                  ? tx("Tìm tên dự án, cột mốc hoặc môn học...", "Filter projects, milestones, or courses...")
                  : tx("Tìm tên môn học hoặc tên tài liệu bên trong...", "Filter courses or files inside...")
              }
              className="w-full pl-8 pr-8 py-1.5 rounded-lg bg-white border border-[#E2E7F0] focus:border-[#1D4ED8] focus:outline-none text-xs text-[#0B0D12] placeholder-[#94A3B8]"
            />
            {searchQuery && (
              <button
                type="button"
                onClick={() => setSearchQuery("")}
                aria-label={tx("Xóa từ khóa tìm kiếm", "Clear filter")}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[#697586] hover:text-[#0B0D12]"
              >
                <X className="w-3.5 h-3.5" strokeWidth={1.75} />
              </button>
            )}
          </div>

          {effectiveHubViewMode === "projects" ? (
            <div className="flex flex-wrap items-center gap-1.5">
              {(
                [
                  { id: "all", label: tx("Tất cả", "All") },
                  { id: "active", label: tx("Đang làm", "Active") },
                  { id: "completed", label: tx("Hoàn thành", "Completed") },
                  { id: "frozen", label: tx("Đóng băng", "Frozen") },
                  { id: "uninitialized", label: tx("Chưa tạo", "No Project") },
                ] as const
              ).map((f) => (
                <button
                  key={f.id}
                  type="button"
                  data-testid={`hub-project-filter-${f.id}`}
                  onClick={() => setProjectStatusFilter(f.id)}
                  className={`px-2.5 py-1 rounded-full text-[11px] font-semibold border transition-colors ${
                    projectStatusFilter === f.id
                      ? "bg-[#0B0D12] border-[#0B0D12] text-white"
                      : "bg-white border-[#E2E7F0] text-[#4B5565] hover:text-[#0B0D12]"
                  }`}
                >
                  {f.label}
                </button>
              ))}
            </div>
          ) : (
            <span className="text-[11px] text-[#697586] tabular-nums hidden md:inline">
              {tx(
                `Đang hiển thị ${filteredCourses.length}/${courses.length} môn học`,
                `Showing ${filteredCourses.length} of ${courses.length} courses`
              )}
            </span>
          )}
        </div>
      )}

      {/* Main Grid: Courses OR Global Projects Portfolio */}
      <div className="flex-1 min-h-0 overflow-y-auto p-5">
        {effectiveHubViewMode === "projects" && courses.length > 0 ? (
          projectPortfolioItems.length === 0 ? (
            <div className="rounded-xl bg-white border border-[#E2E7F0] p-8 text-center text-xs text-[#4B5565]">
              {tx(
                "Không có dự án nào khớp với bộ lọc hiện tại.",
                "No projects match the current filter."
              )}
            </div>
          ) : (
            <div
              data-testid="hub-projects-portfolio-grid"
              className="grid grid-cols-1 xl:grid-cols-2 gap-4 max-w-[1280px] mx-auto"
            >
              {projectPortfolioItems.map(
                ({ course, ps, ws, completedCount, totalCount, pct, bucket, activeMs }) => {
                  const courseDisc = resolveEffectiveDisciplineCategory(course.mode_state);
                  const isBusyProj = busyProjectCourseId === course.course_id;
                  return (
                    <article
                      key={`proj_${course.course_id}`}
                      data-testid={`hub-project-card-${course.course_id}`}
                      className="rounded-xl bg-white border border-[#E2E7F0] hover:border-[#93C5FD] transition-all duration-150 flex flex-col justify-between p-4 shadow-[0_1px_2px_rgba(11,13,18,0.03)] space-y-3"
                    >
                      <div className="space-y-2">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0 space-y-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="px-2 py-0.5 rounded-full bg-[#F8FAFC] border border-[#E2E7F0] text-[10.5px] font-semibold text-[#4B5565]">
                                {course.title}
                              </span>
                              <span className="px-2 py-0.5 rounded-full bg-[#EFF6FF] border border-[#BFDBFE] text-[10.5px] font-semibold text-[#1D4ED8]">
                                {getDisciplineShortLabel(courseDisc, lang)}
                              </span>
                            </div>
                            <h3 className="text-[15px] font-bold text-[#0B0D12] tracking-[-0.015em] line-clamp-1">
                              {ws?.title || tx("Chưa khởi tạo Project cho môn này", "No project initialized yet")}
                            </h3>
                            {ws?.summary && (
                              <p className="text-xs text-[#697586] line-clamp-1">{ws.summary}</p>
                            )}
                          </div>

                          <span
                            className={`px-2.5 py-0.5 rounded-full text-[10.5px] font-semibold border shrink-0 ${
                              bucket === "completed"
                                ? "bg-[#F0FDF4] border-[#BBF7D0] text-[#15803D]"
                                : bucket === "active"
                                  ? "bg-[#EFF6FF] border-[#93C5FD] text-[#1D4ED8]"
                                  : bucket === "frozen"
                                    ? "bg-[#FFFBEB] border-[#FDE68A] text-[#92400E]"
                                    : "bg-[#F8FAFC] border-[#E2E7F0] text-[#697586]"
                            }`}
                          >
                            {bucket === "completed"
                              ? tx("Hoàn thành", "Completed")
                              : bucket === "active"
                                ? tx("Đang làm", "Active")
                                : bucket === "frozen"
                                  ? tx("Đóng băng", "Frozen")
                                  : tx("Chưa tạo", "Uninitialized")}
                          </span>
                        </div>

                        {ws && (
                          <div className="space-y-1.5 pt-1">
                            <div className="flex items-center justify-between text-[11px] text-[#4B5565] tabular-nums">
                              <span className="inline-flex items-center gap-1 truncate max-w-[75%]">
                                <CheckCircle2 className="w-3 h-3 text-[#15803D] shrink-0" strokeWidth={2} />
                                <span className="truncate">
                                  {activeMs
                                    ? tx(`Cột mốc hiện tại: ${activeMs.title}`, `Active milestone: ${activeMs.title}`)
                                    : tx(`${completedCount}/${totalCount} cột mốc`, `${completedCount}/${totalCount} milestones`)}
                                </span>
                              </span>
                              <span className="font-mono font-semibold text-[#0B0D12] shrink-0">
                                {completedCount}/{totalCount} · {pct}%
                              </span>
                            </div>
                            <div className="h-1.5 w-full rounded-full bg-[#F1F5F9] overflow-hidden">
                              <div
                                className={`h-full rounded-full transition-all duration-300 ${
                                  bucket === "completed" ? "bg-[#15803D]" : "bg-[#1D4ED8]"
                                }`}
                                style={{ width: `${pct}%` }}
                              />
                            </div>
                          </div>
                        )}
                      </div>

                      <div className="pt-3 border-t border-[#F1F5F9] flex flex-wrap items-center justify-between gap-2">
                        {ws ? (
                          <>
                            <div className="flex items-center gap-1.5">
                              {onToggleCourseProjectForCourse && (
                                <button
                                  type="button"
                                  disabled={isBusyProj}
                                  data-testid={`hub-toggle-project-${course.course_id}`}
                                  onClick={() => {
                                    setBusyProjectCourseId(course.course_id);
                                    void Promise.resolve(
                                      onToggleCourseProjectForCourse(course.course_id, !ps?.enabled)
                                    ).finally(() => setBusyProjectCourseId(null));
                                  }}
                                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[#F8FAFC] hover:bg-[#F1F5F9] border border-[#E2E7F0] text-[11px] font-semibold text-[#4B5565] hover:text-[#0B0D12] transition-colors disabled:opacity-50"
                                >
                                  {ps?.enabled ? (
                                    <>
                                      <PauseCircle className="w-3.5 h-3.5" />
                                      <span>{tx("Đóng băng", "Freeze")}</span>
                                    </>
                                  ) : (
                                    <>
                                      <PlayCircle className="w-3.5 h-3.5 text-[#15803D]" />
                                      <span>{tx("Tiếp tục", "Resume")}</span>
                                    </>
                                  )}
                                </button>
                              )}
                              {onExportCourseProject && (
                                <button
                                  type="button"
                                  data-testid={`hub-export-project-${course.course_id}`}
                                  onClick={() => void onExportCourseProject(course.course_id)}
                                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[#F8FAFC] hover:bg-[#EFF6FF] border border-[#E2E7F0] text-[11px] font-semibold text-[#4B5565] hover:text-[#1D4ED8] transition-colors"
                                >
                                  <Download className="w-3.5 h-3.5" />
                                  <span>{tx("Xuất .md", "Export .md")}</span>
                                </button>
                              )}
                            </div>

                            <button
                              type="button"
                              data-testid={`hub-open-project-${course.course_id}`}
                              onClick={() => {
                                if (onOpenCourseProject) {
                                  onOpenCourseProject(course.course_id, false);
                                } else {
                                  onOpenCourse(course.course_id);
                                }
                              }}
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#0B0D12] hover:bg-[#1D4ED8] text-white text-xs font-semibold whitespace-nowrap transition-colors"
                            >
                              <span>{tx("Mở Project Studio", "Open Project Studio")}</span>
                              <ArrowRight className="w-3.5 h-3.5" strokeWidth={2} />
                            </button>
                          </>
                        ) : (
                          <>
                            <span className="text-[11px] text-[#697586]">
                              {tx(
                                "Chọn đề tài thực hành gắn với chương sách của môn này.",
                                "Pick a chapter-synced project blueprint for this course."
                              )}
                            </span>
                            <button
                              type="button"
                              data-testid={`hub-init-project-${course.course_id}`}
                              onClick={() => {
                                if (onOpenCourseProject) {
                                  onOpenCourseProject(course.course_id, true);
                                } else {
                                  onOpenCourse(course.course_id);
                                }
                              }}
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] border border-[#BFDBFE] text-[#1D4ED8] hover:text-white text-xs font-semibold whitespace-nowrap transition-colors"
                            >
                              <Sparkles className="w-3.5 h-3.5" />
                              <span>{tx("Khởi tạo Project", "Initialize Project")}</span>
                            </button>
                          </>
                        )}
                      </div>
                    </article>
                  );
                }
              )}
            </div>
          )
        ) : courses.length === 0 ? (
          <div className="h-full min-h-[320px] flex items-center justify-center">
            <div className="max-w-md w-full rounded-2xl bg-white border border-[#E2E7F0] p-7 text-center shadow-[0_1px_2px_rgba(11,13,18,0.04)] space-y-4">
              <div className="w-11 h-11 rounded-xl bg-[#EFF6FF] border border-[#BFDBFE] text-[#1D4ED8] flex items-center justify-center mx-auto">
                <FolderOpen className="w-5 h-5" strokeWidth={1.75} />
              </div>
              <div className="space-y-1.5">
                <h2 className="text-base font-bold text-[#0B0D12] tracking-[-0.015em]">
                  {tx("Bắt đầu môn học đầu tiên", "Create your first Course Workspace")}
                </h2>
                <p className="text-xs text-[#4B5565] leading-relaxed">
                  {tx(
                    "Tạo một môn học mới và tải lên bài giảng, slide hoặc giáo trình (.pdf, .md, .docx, .pptx). Bạn có thể gộp nhiều file vào cùng 1 môn học.",
                    "Create a course workspace and add lecture slides, textbooks, or notes (.pdf, .md, .docx, .pptx)."
                  )}
                </p>
              </div>
              <button
                type="button"
                onClick={() => onOpenUploadModal("create_course")}
                className="inline-flex items-center justify-center gap-1.5 px-4 py-2.5 rounded-xl bg-[#0B0D12] hover:bg-[#1D4ED8] text-white text-xs font-semibold transition-all duration-150"
              >
                <Plus className="w-4 h-4" strokeWidth={2} />
                <span>{tx("Tạo môn & Nạp học liệu", "Create course & Upload files")}</span>
              </button>
            </div>
          </div>
        ) : filteredCourses.length === 0 ? (
          <div className="rounded-xl bg-white border border-[#E2E7F0] p-8 text-center text-xs text-[#4B5565]">
            {tx(
              `Không tìm thấy môn học hay tài liệu nào khớp với "${searchQuery}".`,
              `No courses or files match "${searchQuery}".`
            )}
          </div>
        ) : (
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 max-w-[1280px] mx-auto">
            {filteredCourses.map((course) => {
              const isEditing = editingCourseId === course.course_id;
              const isConfirmingDel = confirmDeleteId === course.course_id;
              const isBusySaving = savingCourseId === course.course_id;
              const isBusyDeleting = deletingCourseId === course.course_id;
              const pct = Math.max(0, Math.min(100, Math.round(course.progress?.percent || 0)));
              const totalConcepts = Number(course.progress?.total || 0);
              const learnedConcepts = Number(course.progress?.learned || 0);
              const hasActiveProcessing = (course.documents || []).some(
                (d) => d.ingestion_status === "processing" || d.ingestion_status === "queued"
              );
              const courseDepth = resolveEffectiveCourseDepth(course);
              const courseDisc = resolveEffectiveDisciplineCategory(course.mode_state);
              const bgDisplay = getBgExtractionDisplayState(course.mode_state);
              const projState = course.project_state;

              return (
                <article
                  key={course.course_id}
                  className="group rounded-xl bg-white border border-[#E2E7F0] hover:border-[#93C5FD] transition-all duration-150 flex flex-col justify-between p-4 shadow-[0_1px_2px_rgba(11,13,18,0.03)]"
                >
                  <div className="space-y-3">
                    {/* Top Row: Title + Quick Actions */}
                    <div className="flex items-start justify-between gap-2.5">
                      <div className="flex-1 min-w-0">
                        {isEditing ? (
                          <div className="flex items-center gap-1.5">
                            <input
                              type="text"
                              autoFocus
                              value={editingTitle}
                              onChange={(e) => setEditingTitle(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === "Enter") {
                                  e.preventDefault();
                                  void handleSaveRename(course.course_id);
                                } else if (e.key === "Escape") {
                                  setEditingCourseId(null);
                                }
                              }}
                              className="flex-1 min-w-0 px-2.5 py-1 rounded-lg border border-[#1D4ED8] bg-white text-sm font-bold text-[#0B0D12] focus:outline-none"
                            />
                            <button
                              type="button"
                              disabled={isBusySaving}
                              onClick={() => void handleSaveRename(course.course_id)}
                              className="p-1.5 rounded-lg bg-[#1D4ED8] text-white hover:bg-[#1E40AF] disabled:opacity-50"
                              title={tx("Lưu tên môn", "Save title")}
                            >
                              <Check className="w-3.5 h-3.5" strokeWidth={2.2} />
                            </button>
                            <button
                              type="button"
                              onClick={() => setEditingCourseId(null)}
                              className="p-1.5 rounded-lg border border-[#E2E7F0] text-[#4B5565] hover:text-[#0B0D12]"
                              title={tx("Hủy", "Cancel")}
                            >
                              <X className="w-3.5 h-3.5" strokeWidth={1.75} />
                            </button>
                          </div>
                        ) : (
                          <div className="flex items-center gap-1.5 min-w-0">
                            <button
                              type="button"
                              onClick={() => onOpenCourse(course.course_id)}
                              className="text-left text-[15px] font-bold text-[#0B0D12] hover:text-[#1D4ED8] tracking-[-0.015em] truncate transition-colors"
                              title={course.title}
                            >
                              {course.title}
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setEditingCourseId(course.course_id);
                                setEditingTitle(course.title);
                              }}
                              title={tx("Đổi tên hiển thị môn học", "Rename course")}
                              aria-label={tx("Đổi tên hiển thị môn học", "Rename course")}
                              className="p-1 rounded-md text-[#94A3B8] hover:text-[#0B0D12] hover:bg-[#F1F5F9] opacity-75 group-hover:opacity-100 transition-all shrink-0"
                            >
                              <Pencil className="w-3 h-3" strokeWidth={1.75} />
                            </button>
                          </div>
                        )}
                        {course.description && (
                          <p className="text-xs text-[#697586] mt-0.5 line-clamp-1">
                            {course.description}
                          </p>
                        )}
                        {(course.mode_state || projState) && (
                          <div className="flex flex-wrap items-center gap-1.5 mt-1.5">
                            <span
                              data-testid={`hub-course-mode-${course.course_id}`}
                              className={`px-2 py-0.5 rounded-full text-[10px] font-semibold border ${
                                courseDepth === "express"
                                  ? "bg-[#EFF6FF] border-[#BFDBFE] text-[#1D4ED8]"
                                  : "bg-[#F8FAFC] border-[#E2E7F0] text-[#0B0D12]"
                              }`}
                            >
                              {courseDepth === "express" ? "Express" : "Deep"}
                            </span>
                            <span
                              data-testid={`hub-course-discipline-${course.course_id}`}
                              className="px-2 py-0.5 rounded-full bg-[#F8FAFC] border border-[#E2E7F0] text-[10px] font-medium text-[#4B5565]"
                            >
                              {getDisciplineShortLabel(courseDisc, lang)}
                            </span>
                            {course.mode_state && (
                              <span
                                className={`px-2 py-0.5 rounded-full text-[10px] font-medium border ${
                                  bgDisplay.deepReady
                                    ? "bg-[#F0FDF4] border-[#BBF7D0] text-[#15803D]"
                                    : "bg-[#EFF6FF] border-[#BFDBFE] text-[#1D4ED8]"
                                }`}
                              >
                                {bgDisplay.deepReady
                                  ? tx("Sẵn sàng 0s", "Deep Ready")
                                  : tx(`Nền ${bgDisplay.progress}%`, `BG ${bgDisplay.progress}%`)}
                              </span>
                            )}
                            {projState?.workspace?.title && (
                              <span
                                data-testid={`hub-course-project-${course.course_id}`}
                                className={`px-2 py-0.5 rounded-full text-[10px] font-medium border truncate max-w-[180px] ${
                                  projState.enabled
                                    ? "bg-[#EFF6FF] border-[#93C5FD] text-[#1E3A8A]"
                                    : projState.frozen
                                      ? "bg-[#FFFBEB] border-[#FDE68A] text-[#92400E]"
                                      : "bg-[#F8FAFC] border-[#E2E7F0] text-[#697586]"
                                }`}
                              >
                                {projState.frozen
                                  ? tx(`Đóng băng: ${projState.workspace.title}`, `Frozen: ${projState.workspace.title}`)
                                  : projState.workspace.title}
                              </span>
                            )}
                          </div>
                        )}
                      </div>

                      <div className="flex items-center gap-1 shrink-0">
                        <button
                          type="button"
                          onClick={() => onOpenUploadModal("add_to_course", course.course_id)}
                          title={tx("Thêm file tài liệu vào môn này", "Add files to this course")}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[#F8FAFC] hover:bg-[#EFF6FF] border border-[#E2E7F0] hover:border-[#BFDBFE] text-[11px] font-medium text-[#0B0D12] hover:text-[#1D4ED8] transition-colors whitespace-nowrap"
                        >
                          <Plus className="w-3 h-3" strokeWidth={2} />
                          <span>{tx("Thêm file", "Add file")}</span>
                        </button>

                        {!isConfirmingDel ? (
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(course.course_id)}
                            title={tx("Xóa môn học và các file bên trong", "Delete course workspace")}
                            aria-label={tx("Xóa môn học", "Delete course")}
                            className="p-1.5 rounded-lg text-[#94A3B8] hover:text-[#BE123C] hover:bg-[#FFF1F2] transition-colors"
                          >
                            <Trash2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                          </button>
                        ) : (
                          <div className="flex items-center gap-1 pl-1 border-l border-[#E2E7F0]">
                            <button
                              type="button"
                              disabled={isBusyDeleting}
                              onClick={() => void handleConfirmDelete(course.course_id)}
                              className="px-2 py-1 rounded-md bg-[#BE123C] hover:bg-[#9F1239] text-white text-[11px] font-semibold whitespace-nowrap disabled:opacity-50"
                            >
                              {isBusyDeleting ? "..." : tx("Xóa", "Delete")}
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmDeleteId(null)}
                              className="px-1.5 py-1 rounded-md bg-white border border-[#E2E7F0] text-[#4B5565] text-[11px] whitespace-nowrap"
                            >
                              {tx("Hủy", "Cancel")}
                            </button>
                          </div>
                        )}
                      </div>
                    </div>

                    {/* Constituent Files Pill List */}
                    <div className="flex flex-wrap items-center gap-1.5">
                      {course.documents.length === 0 ? (
                        <button
                          type="button"
                          onClick={() => onOpenUploadModal("add_to_course", course.course_id)}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-dashed border-[#CBD5E1] hover:border-[#1D4ED8] bg-[#FAFBFD] text-xs text-[#4B5565] hover:text-[#1D4ED8] transition-colors"
                        >
                          <Plus className="w-3.5 h-3.5" strokeWidth={1.75} />
                          <span>
                            {tx(
                              "Chưa có tài liệu · Nhấn để thêm file (.pdf, .md, .docx, .pptx)",
                              "Empty workspace · Click to add files"
                            )}
                          </span>
                        </button>
                      ) : (
                        course.documents.slice(0, 5).map((doc) => {
                          const isBusy =
                            doc.ingestion_status === "processing" || doc.ingestion_status === "queued";
                          return (
                            <button
                              key={doc.doc_id}
                              type="button"
                              onClick={() => onOpenCourse(course.course_id, doc.doc_id)}
                              title={`${doc.display_name} (${doc.original_filename || doc.doc_id})`}
                              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[#F8FAFC] hover:bg-[#EFF6FF] border border-[#E2E7F0] hover:border-[#BFDBFE] text-xs text-[#0B0D12] max-w-[230px] transition-colors"
                            >
                              {isBusy ? (
                                <Loader2 className="w-3 h-3 text-[#1D4ED8] animate-spin shrink-0" />
                              ) : (
                                <FileText className="w-3 h-3 text-[#4B5565] shrink-0" strokeWidth={1.75} />
                              )}
                              <span className="truncate font-medium">{doc.display_name}</span>
                              <span className="text-[10px] font-mono text-[#697586] shrink-0">
                                {getFileExtTag(doc.original_filename || doc.doc_id)}
                              </span>
                            </button>
                          );
                        })
                      )}
                      {course.documents.length > 5 && (
                        <span className="px-2 py-1 rounded-lg bg-[#F1F5F9] text-[11px] font-medium text-[#4B5565] tabular-nums">
                          +{course.documents.length - 5}
                        </span>
                      )}
                    </div>

                    {/* Parked Pop Status (if learner left mid-section) */}
                    {course.active_parked?.section && (
                      <div className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-[#FFFBEB] border border-[#FDE68A] text-xs text-[#92400E]">
                        <span className="inline-flex items-center gap-1.5 min-w-0 truncate">
                          <Sparkles className="w-3.5 h-3.5 text-[#D97706] shrink-0" strokeWidth={1.75} />
                          <span className="truncate">
                            {tx("Đang tạm dừng:", "Paused:")}{" "}
                            <strong className="font-semibold">{course.active_parked.section}</strong>
                          </span>
                        </span>
                        <span className="font-mono text-[11px] tabular-nums shrink-0">
                          {course.active_parked.current_step_idx}/{course.active_parked.total_steps}
                        </span>
                      </div>
                    )}
                  </div>

                  {/* Card Footer: Progress + FSRS + Enter Workspace */}
                  <div className="mt-4 pt-3 border-t border-[#F1F5F9] flex items-center justify-between gap-3">
                    <div className="flex-1 min-w-0 space-y-1">
                      <div className="flex items-center justify-between text-[11px] text-[#4B5565] tabular-nums">
                        <span className="inline-flex items-center gap-1">
                          <BookOpen className="w-3 h-3 text-[#697586]" strokeWidth={1.75} />
                          {totalConcepts > 0
                            ? tx(
                              `${learnedConcepts}/${totalConcepts} khái niệm`,
                              `${learnedConcepts}/${totalConcepts} concepts`
                            )
                            : hasActiveProcessing
                              ? tx("Đang trích xuất khái niệm...", "Indexing concepts...")
                              : tx(`${course.documents.length} file`, `${course.documents.length} files`)}
                        </span>
                        <span className="font-mono font-semibold text-[#0B0D12]">{pct}%</span>
                      </div>
                      <div className="h-1.5 w-full rounded-full bg-[#F1F5F9] overflow-hidden">
                        <div
                          className="h-full rounded-full bg-[#1D4ED8] transition-all duration-300"
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                    </div>

                    <div className="flex items-center gap-1.5 shrink-0">
                      {course.due_count > 0 && (
                        <button
                          type="button"
                          onClick={() => {
                            if (onOpenCourseFsrs) {
                              onOpenCourseFsrs(course.course_id);
                            } else {
                              onOpenCourse(course.course_id);
                            }
                          }}
                          title={tx("Ôn thẻ FSRS đến hạn của môn này", "Review due FSRS cards in this course")}
                          className="px-2 py-1.5 rounded-lg bg-[#EFF6FF] hover:bg-[#DBEAFE] border border-[#BFDBFE] text-[11px] font-semibold text-[#1D4ED8] tabular-nums whitespace-nowrap transition-colors"
                        >
                          {tx(`${course.due_count} ôn tập`, `${course.due_count} due`)}
                        </button>
                      )}

                      <button
                        type="button"
                        onClick={() => onOpenCourse(course.course_id)}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#0B0D12] group-hover:bg-[#1D4ED8] text-white text-xs font-semibold whitespace-nowrap transition-colors"
                      >
                        <span>
                          {course.active_parked?.section
                            ? tx("Học tiếp", "Resume")
                            : tx("Vào học", "Open")}
                        </span>
                        <ArrowRight className="w-3.5 h-3.5" strokeWidth={2} />
                      </button>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
