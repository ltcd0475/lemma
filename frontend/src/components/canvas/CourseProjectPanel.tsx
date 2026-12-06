import React, { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Circle,
  Clock,
  FolderKanban,
  Layers,
  Loader2,
  Lock,
  PauseCircle,
  RefreshCw,
  Sparkles,
  X,
} from "lucide-react";
import { useI18n } from "../../i18n";
import type {
  CourseModeState,
  CourseProjectState,
  ProjectMilestoneStatus,
  ProjectSelectionMode,
} from "../../types";
import {
  getDisciplineLabel,
  getProjectDifficultyLabel,
  resolveEffectiveDisciplineCategory,
  resolveNoProjectReasonText,
} from "../../utils/stage2CourseState";

interface CourseProjectPanelProps {
  courseId: string;
  courseTitle?: string;
  modeState?: CourseModeState | null;
  projectState?: CourseProjectState | null;
  isUpdating?: boolean;
  onClose: () => void;
  onRefreshSuggestions?: (refresh?: boolean) => Promise<void> | void;
  onSelectProject?: (payload: {
    selection_mode: ProjectSelectionMode;
    suggestion_id?: string;
    custom_title?: string;
    custom_summary?: string;
  }) => Promise<void> | void;
  onToggleProject?: (enabled: boolean) => Promise<void> | void;
  onOpenProjectStudio?: () => void;
}

export const CourseProjectPanel: React.FC<CourseProjectPanelProps> = ({
  courseId,
  courseTitle,
  modeState = null,
  projectState = null,
  isUpdating = false,
  onClose,
  onRefreshSuggestions,
  onSelectProject,
  onToggleProject,
  onOpenProjectStudio,
}) => {
  const { lang, tx } = useI18n();
  const [customTitle, setCustomTitle] = useState("");
  const [customSummary, setCustomSummary] = useState("");
  const [isLoadingSuggestions, setIsLoadingSuggestions] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const fetchedForCourseRef = useRef<string>("");

  const suggestions = projectState?.suggestions || [];
  const workspace = projectState?.workspace || null;
  const milestones = workspace?.milestones || [];
  const chapterLinks = projectState?.chapter_links?.length
    ? projectState.chapter_links
    : workspace?.chapter_links || [];
  const isEnabled = Boolean(projectState?.enabled);
  const isFrozen = Boolean(projectState?.frozen);
  const recommendNoProject = Boolean(
    projectState?.recommend_no_project ?? modeState?.recommend_no_project
  );
  const recommendReason = resolveNoProjectReasonText(
    projectState?.recommend_no_project_reason || modeState?.recommend_no_project_reason || "",
    projectState?.recommend_no_project_reason_code || modeState?.recommend_no_project_reason_code || "",
    lang
  );
  const effectiveDiscipline = resolveEffectiveDisciplineCategory(modeState);
  const showMilestones =
    Boolean(workspace) &&
    projectState?.selection_mode !== "none" &&
    (isEnabled || isFrozen);

  useEffect(() => {
    if (!courseId || !onRefreshSuggestions) return;
    if (suggestions.length > 0) return;
    if (fetchedForCourseRef.current === courseId) return;
    fetchedForCourseRef.current = courseId;
    setIsLoadingSuggestions(true);
    Promise.resolve(onRefreshSuggestions(false))
      .catch(() => {})
      .finally(() => setIsLoadingSuggestions(false));
  }, [courseId, suggestions.length, onRefreshSuggestions]);

  const handleRefresh = async () => {
    if (!onRefreshSuggestions || isLoadingSuggestions) return;
    setErrorMsg(null);
    setIsLoadingSuggestions(true);
    try {
      await onRefreshSuggestions(true);
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : tx("Không thể tải lại gợi ý Project.", "Failed to refresh suggestions.")
      );
    } finally {
      setIsLoadingSuggestions(false);
    }
  };

  const handleSelectSuggested = async (suggestionId: string) => {
    if (!onSelectProject || isUpdating) return;
    setErrorMsg(null);
    try {
      await onSelectProject({
        selection_mode: "suggested",
        suggestion_id: suggestionId,
      });
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : tx("Không thể chọn Project.", "Failed to select project.")
      );
    }
  };

  const handleCustomSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!onSelectProject || isUpdating) return;
    const trimmed = customTitle.trim();
    if (!trimmed) {
      setErrorMsg(tx("Vui lòng nhập tên đề tài Project.", "Please enter a custom project title."));
      return;
    }
    setErrorMsg(null);
    try {
      await onSelectProject({
        selection_mode: "custom",
        custom_title: trimmed,
        custom_summary: customSummary.trim() || undefined,
      });
      setCustomTitle("");
      setCustomSummary("");
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : tx("Không thể lưu đề tài Project.", "Failed to save custom project.")
      );
    }
  };

  const handleNoneSelect = async () => {
    if (!onSelectProject || isUpdating) return;
    setErrorMsg(null);
    try {
      await onSelectProject({ selection_mode: "none" });
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : tx("Không thể cập nhật trạng thái Project.", "Failed to update project status.")
      );
    }
  };

  const renderStatusPill = (status: ProjectMilestoneStatus) => {
    if (status === "completed") {
      return (
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[#F0FDF4] border border-[#BBF7D0] text-[#15803D] text-[10.5px] font-semibold">
          <CheckCircle2 className="w-3 h-3" strokeWidth={2.2} />
          <span>✓ {tx("Hoàn thành", "Completed")}</span>
        </span>
      );
    }
    if (status === "submitted") {
      return (
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[#FFFBEB] border border-[#FDE68A] text-[#B45309] text-[10.5px] font-semibold">
          <Clock className="w-3 h-3" strokeWidth={2} />
          <span>{tx("Đã nộp", "Submitted")}</span>
        </span>
      );
    }
    if (status === "in_progress" || status === "available") {
      return (
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[#EFF6FF] border border-[#BFDBFE] text-[#1D4ED8] text-[10.5px] font-semibold">
          <Circle className="w-2.5 h-2.5 fill-current" />
          <span>{status === "in_progress" ? tx("Đang học", "In Progress") : tx("Sẵn sàng", "Available")}</span>
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--surface-subtle)] border border-[var(--border-hairline)] text-[var(--ink-muted)] text-[10.5px] font-medium">
        <Lock className="w-2.5 h-2.5" strokeWidth={1.75} />
        <span>{tx("Chờ chương", "Locked")}</span>
      </span>
    );
  };

  return (
    <aside
      data-testid="course-project-panel"
      aria-label={tx("Bảng Project & Milestone môn học", "Course Project & Milestone Panel")}
      className="w-full sm:w-[400px] lg:w-[420px] shrink-0 h-full min-h-0 flex flex-col bg-[var(--surface-elevated)] border-l border-[var(--border-hairline)] shadow-popover z-20"
    >
      {/* Header */}
      <div className="px-4 py-3 border-b border-[var(--border-hairline)] bg-[var(--surface-subtle)] flex items-start justify-between gap-2 shrink-0">
        <div className="min-w-0 space-y-1">
          <div className="flex items-center gap-1.5">
            <FolderKanban className="w-4 h-4 text-[var(--accent-ink)] shrink-0" strokeWidth={1.9} />
            <h3 className="text-xs font-bold tracking-[-0.01em] text-[var(--ink-primary)] truncate">
              {tx("Lộ trình Project môn học", "Course Project Roadmap")}
            </h3>
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-[var(--ink-muted)]">
            {courseTitle && <span className="truncate max-w-[180px] font-medium">{courseTitle}</span>}
            <span className="px-2 py-0.5 rounded-full bg-[var(--surface-elevated)] border border-[var(--border-hairline)] text-[10px] font-semibold text-[var(--accent-ink)]">
              {getDisciplineLabel(effectiveDiscipline, lang)}
            </span>
          </div>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          {onToggleProject && (
            <button
              type="button"
              disabled={isUpdating}
              onClick={() => void onToggleProject(!isEnabled)}
              className={`px-2 py-1 rounded-lg border text-[11px] font-semibold transition-colors ${
                isEnabled
                  ? "bg-[#EFF6FF] border-[#93C5FD] text-[#1D4ED8]"
                  : "bg-[var(--surface-elevated)] border-[var(--border-hairline)] text-[var(--ink-primary)]"
              }`}
            >
              {isEnabled
                ? tx("Tạm đóng băng", "Freeze")
                : isFrozen
                  ? tx("Khôi phục", "Resume")
                  : tx("Bật Project", "Enable")}
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            aria-label={tx("Đóng bảng Project", "Close Project panel")}
            className="p-1 rounded-lg text-[var(--ink-muted)] hover:text-[var(--ink-primary)] hover:bg-[var(--surface-elevated)]"
          >
            <X className="w-4 h-4" strokeWidth={1.75} />
          </button>
        </div>
      </div>

      {/* Scrollable Body */}
      <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-4">
        {errorMsg && (
          <div className="px-3 py-2 rounded-xl bg-[#FFF1F2] border border-[#FECDD3] text-xs text-[#BE123C] flex items-start gap-2">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
            <span>{errorMsg}</span>
          </div>
        )}

        {recommendNoProject && (
          <div className="px-3 py-2.5 rounded-xl bg-[#FFFBEB] border border-[#FDE68A] text-xs text-[#92400E] space-y-0.5">
            <div className="font-bold">
              {tx("Gợi ý mặc định: Không cần Project", "Recommended: No Project Needed")}
            </div>
            {recommendReason && <p className="text-[11px] opacity-90">{recommendReason}</p>}
          </div>
        )}

        {isFrozen && (
          <div
            data-testid="project-frozen-badge"
            className="px-3 py-2.5 rounded-xl bg-[#FFFBEB] border border-[#FDE68A] text-xs text-[#92400E] flex items-center justify-between gap-2"
          >
            <span className="inline-flex items-center gap-1.5 font-semibold">
              <PauseCircle className="w-4 h-4 text-[#D97706] shrink-0" strokeWidth={1.9} />
              <span>
                {tx(
                  "Project đang đóng băng — toàn bộ tiến độ & Milestone được bảo toàn",
                  "Project frozen — milestones & progress preserved"
                )}
              </span>
            </span>
            {onToggleProject && (
              <button
                type="button"
                disabled={isUpdating}
                onClick={() => void onToggleProject(true)}
                className="px-2 py-1 rounded-lg bg-[#92400E] text-white text-[10.5px] font-semibold whitespace-nowrap"
              >
                {tx("Mở lại", "Unfreeze")}
              </button>
            )}
          </div>
        )}

        {/* Active / Frozen Project Workspace & Chapter-Aligned Milestones (Stage 2 Preview) */}
        {showMilestones && workspace && (
          <div className="space-y-3">
            <div
              className={`p-3 rounded-xl border space-y-1.5 ${
                isFrozen
                  ? "bg-[var(--surface-subtle)]/70 border-[#FDE68A] opacity-85"
                  : "bg-[var(--accent-soft)]/50 border-[var(--accent-border)]"
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <span className="text-[10px] font-mono uppercase tracking-wider text-[var(--accent-ink)] font-semibold">
                    {projectState?.selection_mode === "custom"
                      ? tx("Đề tài tự chọn", "Custom Project")
                      : tx("Project theo ngành", "Selected Project")}
                  </span>
                  <h4 className="text-sm font-bold text-[var(--ink-primary)] leading-snug">
                    {workspace.title}
                  </h4>
                </div>
                <span className="px-2 py-0.5 rounded-full bg-[var(--surface-elevated)] border border-[var(--border-hairline)] text-[11px] font-mono font-semibold tabular-nums text-[var(--ink-primary)] shrink-0">
                  {Math.round(workspace.completion_percent || 0)}%
                </span>
              </div>
              {workspace.summary && (
                <p className="text-[11.5px] text-[var(--ink-secondary)] leading-relaxed">
                  {workspace.summary}
                </p>
              )}
              {onOpenProjectStudio && (
                <button
                  type="button"
                  data-testid="open-project-studio-btn"
                  onClick={onOpenProjectStudio}
                  className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg bg-[var(--accent-primary)] hover:bg-[var(--accent-hover)] text-white text-[11px] font-semibold transition-colors"
                >
                  <FolderKanban className="w-3.5 h-3.5" strokeWidth={1.9} />
                  <span>{tx("Mở Project Studio", "Open Project Studio")}</span>
                </button>
              )}
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-bold uppercase tracking-wider text-[var(--ink-muted)]">
                  {tx("Khung Milestone khớp từng chương", "Chapter-Aligned Milestones")}
                </span>
                <span className="text-[11px] font-mono tabular-nums text-[var(--ink-muted)]">
                  {milestones.filter((m) => m.status === "completed").length}/{milestones.length}
                </span>
              </div>

              {milestones.length === 0 ? (
                <div className="p-3 rounded-xl border border-dashed border-[var(--border-hairline)] text-xs text-[var(--ink-muted)] text-center">
                  {tx(
                    "Môn học chưa có chương mục lục; thêm tài liệu để tự động đồng bộ Milestone.",
                    "No chapters indexed yet; add course files to sync milestones automatically."
                  )}
                </div>
              ) : (
                <div data-testid="project-milestones-list" className="space-y-2">
                  {milestones.map((ms, idx) => {
                    const link = chapterLinks.find(
                      (lnk) =>
                        lnk.milestone_ids?.includes(ms.milestone_id) ||
                        (lnk.chapter_name &&
                          ms.linked_chapter &&
                          lnk.chapter_name.trim().toLowerCase() ===
                            ms.linked_chapter.trim().toLowerCase())
                    );
                    return (
                      <div
                        key={ms.milestone_id || idx}
                        data-testid={`project-milestone-item-${idx}`}
                        data-status={ms.status}
                        className={`p-3 rounded-xl border space-y-1.5 transition-colors ${
                          ms.status === "completed"
                            ? "bg-[#F0FDF4]/60 border-[#BBF7D0]"
                            : "bg-[var(--surface-primary)] border-[var(--border-hairline)]"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              <span className="text-[10.5px] font-mono font-bold text-[var(--accent-ink)]">
                                M{ms.order_index + 1}
                              </span>
                              <span className="text-xs font-semibold text-[var(--ink-primary)] truncate">
                                {ms.title}
                              </span>
                            </div>
                            {ms.linked_chapter && (
                              <div className="inline-flex items-center gap-1 text-[10.5px] text-[var(--ink-muted)] mt-0.5">
                                <Layers className="w-3 h-3 shrink-0" strokeWidth={1.75} />
                                <span className="truncate">{ms.linked_chapter}</span>
                                {link?.sync_status === "synced" && (
                                  <Check className="w-2.5 h-2.5 text-[#15803D]" strokeWidth={2.5} />
                                )}
                              </div>
                            )}
                          </div>
                          <div className="shrink-0">{renderStatusPill(ms.status)}</div>
                        </div>

                        {ms.description && (
                          <p className="text-[11px] text-[var(--ink-secondary)] leading-snug">
                            {ms.description}
                          </p>
                        )}

                        {ms.deliverables && ms.deliverables.length > 0 && (
                          <div className="flex flex-wrap gap-1 pt-0.5">
                            {ms.deliverables.map((del) => (
                              <span
                                key={del.deliverable_id}
                                className="px-2 py-0.5 rounded-md bg-[var(--surface-subtle)] border border-[var(--border-hairline)] text-[10px] text-[var(--ink-secondary)]"
                              >
                                {del.title}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        )}

        {/* 3 Suggestions + Custom Topic + No Project */}
        <div className="space-y-3 pt-1">
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-[var(--ink-muted)]">
              <Sparkles className="w-3.5 h-3.5 text-[var(--accent-ink)]" strokeWidth={1.9} />
              <span>{tx("3 phương án Project gợi ý", "3 Tailored Project Suggestions")}</span>
            </span>
            {onRefreshSuggestions && (
              <button
                type="button"
                disabled={isLoadingSuggestions || isUpdating}
                onClick={() => void handleRefresh()}
                className="inline-flex items-center gap-1 text-[11px] font-semibold text-[var(--accent-ink)] hover:underline disabled:opacity-45"
              >
                <RefreshCw className={`w-3 h-3 ${isLoadingSuggestions ? "animate-spin" : ""}`} />
                <span>{tx("Làm mới", "Refresh")}</span>
              </button>
            )}
          </div>

          {isLoadingSuggestions && suggestions.length === 0 ? (
            <div className="p-4 rounded-xl border border-[var(--border-hairline)] flex items-center justify-center gap-2 text-xs text-[var(--ink-muted)]">
              <Loader2 className="w-4 h-4 animate-spin" />
              <span>{tx("Đang tạo 3 gợi ý theo ngành học...", "Generating 3 discipline-matched ideas...")}</span>
            </div>
          ) : (
            <div className="space-y-2">
              {suggestions.slice(0, 3).map((s, idx) => {
                const isSelected =
                  isEnabled &&
                  projectState?.selection_mode === "suggested" &&
                  workspace?.title?.trim().toLowerCase() === s.title.trim().toLowerCase();
                return (
                  <button
                    key={s.suggestion_id || idx}
                    type="button"
                    data-testid={`project-suggestion-${idx}`}
                    disabled={isUpdating}
                    onClick={() => void handleSelectSuggested(s.suggestion_id)}
                    className={`w-full text-left p-3 rounded-xl border transition-all space-y-1.5 disabled:opacity-50 ${
                      isSelected
                        ? "bg-[var(--accent-soft)] border-[var(--accent-border)] shadow-sm"
                        : "bg-[var(--surface-primary)] border-[var(--border-hairline)] hover:border-[var(--accent-border)] hover:bg-[var(--surface-subtle)]"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="text-xs font-bold text-[var(--ink-primary)] leading-snug">
                        {s.title}
                      </span>
                      <span className="px-1.5 py-0.5 rounded bg-[var(--surface-subtle)] border border-[var(--border-hairline)] text-[10px] font-mono text-[var(--ink-muted)] shrink-0">
                        {getProjectDifficultyLabel(s.difficulty, lang)}
                      </span>
                    </div>
                    <p className="text-[11px] text-[var(--ink-secondary)] leading-relaxed">
                      {s.summary}
                    </p>
                    <div className="flex flex-wrap items-center justify-between gap-1.5 text-[10px] text-[var(--ink-muted)]">
                      <span className="font-medium text-[var(--accent-ink)]">{s.project_type}</span>
                      {s.estimated_minutes != null && (
                        <span className="inline-flex items-center gap-0.5 font-mono tabular-nums">
                          <Clock className="w-2.5 h-2.5" />
                          {s.estimated_minutes}m
                        </span>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          )}

          {/* Custom Project Form */}
          <form
            onSubmit={handleCustomSubmit}
            className="p-3 rounded-xl bg-[var(--surface-subtle)] border border-[var(--border-hairline)] space-y-2"
          >
            <label
              htmlFor="project-custom-title-input"
              className="block text-[11px] font-semibold text-[var(--ink-primary)]"
            >
              {tx("Hoặc tự nhập đề tài Project của em", "Or enter your own Project topic")}
            </label>
            <input
              id="project-custom-title-input"
              data-testid="project-custom-input"
              type="text"
              value={customTitle}
              onChange={(e) => setCustomTitle(e.target.value)}
              placeholder={tx("VD: Phân tích hồ sơ vụ án, Mô phỏng thuật toán...", "e.g., Case Brief, Algorithm Simulator...")}
              className="w-full px-2.5 py-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--surface-elevated)] text-xs text-[var(--ink-primary)] focus:border-[var(--accent-primary)] focus:outline-none"
            />
            <input
              type="text"
              value={customSummary}
              onChange={(e) => setCustomSummary(e.target.value)}
              placeholder={tx("Mục tiêu ngắn (tùy chọn)...", "Short goal summary (optional)...")}
              className="w-full px-2.5 py-1.5 rounded-lg border border-[var(--border-hairline)] bg-[var(--surface-elevated)] text-xs text-[var(--ink-primary)] focus:border-[var(--accent-primary)] focus:outline-none"
            />
            <div className="flex items-center justify-between gap-2 pt-0.5">
              <button
                type="button"
                data-testid="project-none-btn"
                disabled={isUpdating}
                onClick={() => void handleNoneSelect()}
                className={`px-2.5 py-1.5 rounded-lg border text-[11px] font-semibold transition-colors disabled:opacity-50 ${
                  projectState?.selection_mode === "none" && !isEnabled
                    ? "bg-[var(--ink-primary)] border-[var(--ink-primary)] text-[var(--surface-primary)]"
                    : "bg-[var(--surface-elevated)] border-[var(--border-hairline)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                }`}
              >
                {tx("Không làm Project", "No Project")}
              </button>
              <button
                type="submit"
                data-testid="project-custom-submit"
                disabled={isUpdating || !customTitle.trim()}
                className="px-3 py-1.5 rounded-lg bg-[var(--accent-primary)] hover:bg-[var(--accent-hover)] text-white text-[11px] font-semibold disabled:opacity-45 transition-colors"
              >
                {tx("Áp dụng đề tài", "Apply Custom Topic")}
              </button>
            </div>
          </form>
        </div>
      </div>
    </aside>
  );
};
