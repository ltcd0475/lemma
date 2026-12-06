import React, { useEffect, useMemo, useState } from "react";
import {
  FileText,
  FolderPlus,
  Loader2,
  Plus,
  Sparkles,
  Trash2,
  Upload,
  X,
  Zap,
} from "lucide-react";
import { useI18n } from "../../i18n";
import {
  createCourse,
  fetchCourseMode,
  selectCourseProject,
  uploadDocument,
} from "../../services/api";
import type {
  CourseModeState,
  CourseProjectState,
  CourseWorkspaceItem,
  DisciplineCategory,
  IngestDepthChoice,
} from "../../types";
import {
  ALL_DISCIPLINE_CATEGORY_LIST,
  getDisciplineLabel,
  inferPreviewDisciplineClient,
  resolveEffectiveCourseDepth,
  resolveEffectiveDisciplineCategory,
} from "../../utils/stage2CourseState";

interface StagedUploadFile {
  id: string;
  file: File;
  displayName: string;
  textSample: string;
}

interface CourseUploadModalProps {
  isOpen: boolean;
  onClose: () => void;
  courses: CourseWorkspaceItem[];
  activeUserId: string;
  initialMode?: "create_course" | "add_to_course";
  initialCourseId?: string;
  onModeOrProjectUpdated?: (
    courseId: string,
    modeState?: CourseModeState | null,
    projectState?: CourseProjectState | null
  ) => void;
  onCompleted: (result: {
    courseId: string;
    firstDocId?: string;
    isNewCourse: boolean;
    uploadedCount: number;
    courseMode?: CourseModeState | null;
    projectState?: CourseProjectState | null;
  }) => Promise<void> | void;
}

function prettyStem(filename: string): string {
  const base = String(filename || "").split(/[\\/]/).pop() || filename;
  return base.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim() || base;
}

export const CourseUploadModal: React.FC<CourseUploadModalProps> = ({
  isOpen,
  onClose,
  courses,
  activeUserId,
  initialMode = "create_course",
  initialCourseId = "",
  onModeOrProjectUpdated,
  onCompleted,
}) => {
  const { lang, tx } = useI18n();
  const [targetMode, setTargetMode] = useState<"new" | "existing">(() =>
    initialMode === "add_to_course" && (initialCourseId || courses.length > 0) ? "existing" : "new"
  );
  const [courseTitle, setCourseTitle] = useState("");
  const [courseDesc, setCourseDesc] = useState("");
  const [selectedExistingId, setSelectedExistingId] = useState(
    () => initialCourseId || courses[0]?.course_id || ""
  );
  const [depthChoice, setDepthChoice] = useState<IngestDepthChoice>("deep");
  const [disciplineOverride, setDisciplineOverride] = useState<DisciplineCategory | null>(null);
  const [projectChoice, setProjectChoice] = useState<"auto" | "custom" | "none">("auto");
  const [customProjectTitle, setCustomProjectTitle] = useState("");
  const [customProjectSummary, setCustomProjectSummary] = useState("");
  const [stagedFiles, setStagedFiles] = useState<StagedUploadFile[]>([]);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [progressLabel, setProgressLabel] = useState("");
  const [errorText, setErrorText] = useState<string | null>(null);
  const [freshCourseState, setFreshCourseState] = useState<{
    courseId: string;
    modeState: CourseModeState;
    projectState: CourseProjectState;
  } | null>(null);
  const [syncedExistingCourseId, setSyncedExistingCourseId] = useState<string>("");

  useEffect(() => {
    if (!isOpen || targetMode !== "existing" || !selectedExistingId) return;
    let cancelled = false;
    void fetchCourseMode(selectedExistingId, activeUserId, lang)
      .then((res) => {
        if (cancelled) return;
        setFreshCourseState({
          courseId: selectedExistingId,
          modeState: res.mode_state,
          projectState: res.project_state,
        });
        setSyncedExistingCourseId(selectedExistingId);
        onModeOrProjectUpdated?.(selectedExistingId, res.mode_state, res.project_state);
      })
      .catch(() => {
        if (cancelled) return;
        setSyncedExistingCourseId(selectedExistingId);
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, targetMode, selectedExistingId, activeUserId, lang, onModeOrProjectUpdated]);

  const selectedExistingCourse = useMemo(
    () => courses.find((c) => c.course_id === selectedExistingId) || courses[0] || null,
    [courses, selectedExistingId]
  );
  const isSyncingExistingMode =
    isOpen &&
    targetMode === "existing" &&
    Boolean(selectedExistingId) &&
    syncedExistingCourseId !== selectedExistingId;
  const effectiveExistingModeState =
    freshCourseState && freshCourseState.courseId === selectedExistingId
      ? freshCourseState.modeState
      : selectedExistingCourse?.mode_state;
  const inheritedDepth: IngestDepthChoice =
    effectiveExistingModeState?.depth_mode === "express" ||
    effectiveExistingModeState?.depth_mode === "deep"
      ? effectiveExistingModeState.depth_mode
      : resolveEffectiveCourseDepth(selectedExistingCourse, "deep");
  const inheritedDiscipline = resolveEffectiveDisciplineCategory(
    effectiveExistingModeState
  );

  const clientPreview = useMemo(() => {
    const first = stagedFiles[0];
    const combinedNames = stagedFiles.map((f) => `${f.file.name} ${f.displayName}`).join(" ");
    const combinedSamples = stagedFiles.map((f) => f.textSample).filter(Boolean).join("\n");
    const totalBytes = stagedFiles.reduce((acc, f) => acc + (f.file.size || 0), 0);
    return inferPreviewDisciplineClient(
      `${courseTitle} ${combinedNames || first?.file.name || ""}`.trim(),
      combinedSamples,
      totalBytes
    );
  }, [courseTitle, stagedFiles]);

  const effectivePreviewDiscipline: DisciplineCategory =
    disciplineOverride ?? clientPreview.category;

  if (!isOpen) return null;

  const appendFiles = (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    const filesArr = Array.from(fileList);
    const incoming: StagedUploadFile[] = filesArr.map((f, idx) => ({
      id: `${Date.now()}_${idx}_${f.name}`,
      file: f,
      displayName: prettyStem(f.name),
      textSample: "",
    }));
    setStagedFiles((prev) => [...prev, ...incoming]);
    setCourseTitle((prev) => prev || prettyStem(incoming[0].file.name));
    setErrorText(null);

    incoming.forEach((item) => {
      const lower = item.file.name.toLowerCase();
      if (lower.endsWith(".md") || lower.endsWith(".txt")) {
        item.file
          .slice(0, 8192)
          .text()
          .then((sample) => {
            setStagedFiles((prev) =>
              prev.map((row) =>
                row.id === item.id ? { ...row, textSample: sample } : row
              )
            );
          })
          .catch(() => {});
      }
    });
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isSubmitting) return;
    setErrorText(null);

    const isNew = targetMode === "new";
    if (isNew && !courseTitle.trim() && stagedFiles.length === 0) {
      setErrorText(
        tx(
          "Vui lòng nhập Tên môn học hoặc chọn ít nhất 1 file tài liệu.",
          "Please enter a course name or select at least 1 file."
        )
      );
      return;
    }
    if (!isNew && !selectedExistingId) {
      setErrorText(tx("Vui lòng chọn môn học đích.", "Please choose a target course."));
      return;
    }
    if (!isNew && stagedFiles.length === 0) {
      setErrorText(
        tx(
          "Vui lòng chọn ít nhất 1 file để thêm vào môn này.",
          "Please choose at least 1 file to add."
        )
      );
      return;
    }

    const effectiveDepth: IngestDepthChoice = isNew ? depthChoice : inheritedDepth;

    setIsSubmitting(true);
    try {
      let resolvedCourseId = selectedExistingId;
      let resolvedCourseTitle =
        courses.find((c) => c.course_id === selectedExistingId)?.title || courseTitle.trim();

      if (isNew) {
        const finalTitle =
          courseTitle.trim() ||
          stagedFiles[0]?.displayName.trim() ||
          tx("Môn học mới", "New course");
        setProgressLabel(tx("Đang tạo Workspace môn học...", "Creating course workspace..."));
        const created = await createCourse({
          title: finalTitle,
          description: courseDesc.trim(),
          user_id: activeUserId,
        });
        resolvedCourseId = created.course_id;
        resolvedCourseTitle = created.title;
      }

      let firstDocId: string | undefined;
      let latestCourseMode: CourseModeState | null | undefined;
      let latestProjectState: CourseProjectState | null | undefined;

      for (let i = 0; i < stagedFiles.length; i++) {
        const item = stagedFiles[i];
        setProgressLabel(
          tx(
            `Đang quét mục lục (${i + 1}/${stagedFiles.length}): ${item.displayName || item.file.name}`,
            `Scanning outline (${i + 1}/${stagedFiles.length}): ${item.displayName || item.file.name}`
          )
        );
        const res = await uploadDocument(item.file, undefined, {
          courseId: resolvedCourseId,
          courseTitle: resolvedCourseTitle,
          displayName: item.displayName.trim() || prettyStem(item.file.name),
          userId: activeUserId,
          depthChoice: effectiveDepth,
          disciplineOverride: isNew ? disciplineOverride : undefined,
          language: lang,
          ingestionConfig: {
            depth_choice: effectiveDepth,
            ...(isNew && disciplineOverride ? { discipline_override: disciplineOverride } : {}),
            auto_detect_discipline: !isNew || !disciplineOverride,
            extract_visual_figures: true,
            build_full_dag: true,
            preserve_raw_chunks: true,
          },
        });
        const uploadedDocId = res.doc_id || res.file_name;
        if (!firstDocId && uploadedDocId) {
          firstDocId = uploadedDocId;
        }
        if (res.course_mode) {
          latestCourseMode = res.course_mode;
        }
        if (res.project_state) {
          latestProjectState = res.project_state;
        }
      }

      if (isNew && effectiveDepth === "deep" && resolvedCourseId) {
        if (projectChoice === "custom" && customProjectTitle.trim()) {
          latestProjectState = await selectCourseProject(resolvedCourseId, {
            user_id: activeUserId,
            selection_mode: "custom",
            custom_title: customProjectTitle.trim(),
            custom_summary: customProjectSummary.trim(),
            language: lang,
          }).catch(() => latestProjectState);
        } else if (projectChoice === "none") {
          latestProjectState = await selectCourseProject(resolvedCourseId, {
            user_id: activeUserId,
            selection_mode: "none",
            language: lang,
          }).catch(() => latestProjectState);
        }
      }

      onModeOrProjectUpdated?.(resolvedCourseId, latestCourseMode, latestProjectState);
      await onCompleted({
        courseId: resolvedCourseId,
        firstDocId,
        isNewCourse: isNew,
        uploadedCount: stagedFiles.length,
        courseMode: latestCourseMode,
        projectState: latestProjectState,
      });
      onClose();
    } catch (err: unknown) {
      setErrorText(
        err instanceof Error
          ? err.message
          : tx("Không thể tạo môn học hoặc nạp file.", "Failed to create course or upload files.")
      );
    } finally {
      setIsSubmitting(false);
      setProgressLabel("");
    }
  };

  return (
    <div
      data-testid="course-upload-modal"
      className="fixed inset-0 z-50 bg-[#0B0D12]/40 backdrop-blur-[1px] flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-label={tx("Tạo môn học & Nạp tài liệu", "Create course & Upload files")}
    >
      <div className="w-full max-w-lg rounded-2xl bg-white border border-[#E2E7F0] shadow-xl overflow-hidden text-[#0B0D12]">
        <div className="px-5 py-3.5 border-b border-[#E2E7F0] flex items-center justify-between gap-2 bg-[#FAFBFD]">
          <div className="flex items-center gap-2">
            <FolderPlus className="w-4 h-4 text-[#1D4ED8]" strokeWidth={1.9} />
            <h2 className="text-sm font-bold tracking-[-0.015em]">
              {targetMode === "new"
                ? tx("Tạo Workspace Môn học mới", "New Course Workspace")
                : tx("Thêm tài liệu vào Môn học", "Add Files to Course")}
            </h2>
          </div>
          <button
            type="button"
            disabled={isSubmitting}
            onClick={onClose}
            aria-label={tx("Đóng", "Close")}
            className="p-1 rounded-lg text-[#697586] hover:text-[#0B0D12] hover:bg-[#F1F5F9] disabled:opacity-40"
          >
            <X className="w-4 h-4" strokeWidth={1.75} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          {courses.length > 0 && (
            <div className="grid grid-cols-2 gap-1.5 p-1 rounded-xl bg-[#F8FAFC] border border-[#E2E7F0]">
              <button
                type="button"
                onClick={() => setTargetMode("new")}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${
                  targetMode === "new"
                    ? "bg-[#0B0D12] text-white"
                    : "text-[#4B5565] hover:text-[#0B0D12]"
                }`}
              >
                {tx("Tạo môn học mới", "Create new course")}
              </button>
              <button
                type="button"
                onClick={() => setTargetMode("existing")}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${
                  targetMode === "existing"
                    ? "bg-[#0B0D12] text-white"
                    : "text-[#4B5565] hover:text-[#0B0D12]"
                }`}
              >
                {tx("Thêm vào môn có sẵn", "Add to existing course")}
              </button>
            </div>
          )}

          {targetMode === "new" ? (
            <div className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-[#0B0D12] mb-1">
                  {tx("Tên môn học (có thể đặt tùy ý hoặc trùng tên)", "Course title")}
                </label>
                <input
                  type="text"
                  value={courseTitle}
                  onChange={(e) => setCourseTitle(e.target.value)}
                  placeholder={tx("VD: Giải tích 1, Machine Learning HK2...", "e.g., Linear Algebra, ML Fall...")}
                  className="w-full px-3 py-2 rounded-lg border border-[#E2E7F0] focus:border-[#1D4ED8] focus:outline-none text-xs text-[#0B0D12]"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-[#4B5565] mb-1">
                  {tx("Mô tả ngắn (không bắt buộc)", "Short description (optional)")}
                </label>
                <input
                  type="text"
                  value={courseDesc}
                  onChange={(e) => setCourseDesc(e.target.value)}
                  placeholder={tx("VD: Giáo trình + slide chương 1-4", "e.g., Textbook + Lecture slides")}
                  className="w-full px-3 py-2 rounded-lg border border-[#E2E7F0] focus:border-[#1D4ED8] focus:outline-none text-xs text-[#0B0D12]"
                />
              </div>

              {/* Stage 2: Deep / Express Ingestion Depth Selector */}
              <div className="space-y-1.5">
                <span className="block text-xs font-semibold text-[#0B0D12]">
                  {tx("Chế độ học & Xử lý tài liệu", "Study Depth & Ingestion Mode")}
                </span>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    data-testid="upload-depth-deep"
                    aria-pressed={depthChoice === "deep"}
                    onClick={() => setDepthChoice("deep")}
                    className={`text-left px-3 py-2 rounded-xl border transition-colors ${
                      depthChoice === "deep"
                        ? "bg-[#EFF6FF] border-[#1D4ED8] text-[#1E3A8A]"
                        : "bg-[#FAFBFD] border-[#E2E7F0] text-[#4B5565] hover:border-[#CBD5E1]"
                    }`}
                  >
                    <div className="flex items-center gap-1.5 text-xs font-bold">
                      <Sparkles className="w-3.5 h-3.5 text-[#1D4ED8]" strokeWidth={1.9} />
                      <span>{tx("Deep · Chuyên sâu", "Deep · Full + Project")}</span>
                    </div>
                    <p className="text-[11px] opacity-80 mt-0.5 leading-snug">
                      {tx("Gợi ý Project & lộ trình Milestone theo chương", "Tailored Project & chapter Milestones")}
                    </p>
                  </button>

                  <button
                    type="button"
                    data-testid="upload-depth-express"
                    aria-pressed={depthChoice === "express"}
                    onClick={() => setDepthChoice("express")}
                    className={`text-left px-3 py-2 rounded-xl border transition-colors ${
                      depthChoice === "express"
                        ? "bg-[#EFF6FF] border-[#1D4ED8] text-[#1E3A8A]"
                        : "bg-[#FAFBFD] border-[#E2E7F0] text-[#4B5565] hover:border-[#CBD5E1]"
                    }`}
                  >
                    <div className="flex items-center gap-1.5 text-xs font-bold">
                      <Zap className="w-3.5 h-3.5 text-[#1D4ED8]" strokeWidth={1.9} />
                      <span>{tx("Express · Cấp tốc", "Express · Fast Track")}</span>
                    </div>
                    <p className="text-[11px] opacity-80 mt-0.5 leading-snug">
                      {tx("Vào học ngay, vẫn trích xuất ngầm để đổi 0s", "Instant focus; silent BG prep for 0s switch")}
                    </p>
                  </button>
                </div>
                <p className="text-[11px] text-[#697586] leading-snug">
                  {tx(
                    "Vào học ngay sau vài giây quét mục lục; hình vẽ & đồ thị được xử lý ngầm để chuyển Deep ↔ Express tức thì 0 giây.",
                    "Start studying right after TOC scan; figures & graphs extract silently in background for 0s mode switching."
                  )}
                </p>
              </div>
            </div>
          ) : (
            <div className="space-y-2.5">
              <div>
                <label className="block text-xs font-semibold text-[#0B0D12] mb-1">
                  {tx("Chọn Workspace Môn học", "Select target course")}
                </label>
                <select
                  value={selectedExistingId}
                  onChange={(e) => setSelectedExistingId(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-[#E2E7F0] focus:border-[#1D4ED8] focus:outline-none text-xs bg-white text-[#0B0D12]"
                >
                  {courses.map((c) => (
                    <option key={c.course_id} value={c.course_id}>
                      {c.title} ({tx(`${c.doc_count} file`, `${c.doc_count} files`)})
                    </option>
                  ))}
                </select>
              </div>

              {selectedExistingCourse && (
                isSyncingExistingMode ? (
                  <div className="px-3 py-2 rounded-xl bg-[#EFF6FF] border border-[#BFDBFE] text-xs text-[#1E3A8A] flex items-center gap-2">
                    <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" />
                    <span>{tx("Đang đồng bộ chế độ môn học...", "Syncing course mode...")}</span>
                  </div>
                ) : (
                  <div
                    data-testid="upload-inherited-mode-badge"
                    className="px-3 py-2 rounded-xl bg-[#EFF6FF] border border-[#BFDBFE] text-xs text-[#1E3A8A] flex flex-wrap items-center justify-between gap-2"
                  >
                    <span className="font-semibold">
                      {tx(
                        `Kế thừa chế độ môn học: ${inheritedDepth === "express" ? "Express (Cấp tốc)" : "Deep (Chuyên sâu)"}`,
                        `Inherits course mode: ${inheritedDepth === "express" ? "Express" : "Deep"}`
                      )}
                    </span>
                    <span className="px-2 py-0.5 rounded-full bg-white/80 border border-[#BFDBFE] text-[11px] font-medium">
                      {getDisciplineLabel(inheritedDiscipline, lang)}
                    </span>
                  </div>
                )
              )}
            </div>
          )}

          {/* Multi-file Dropzone / Picker */}
          <div>
            <div className="flex items-center justify-between mb-1">
              <span className="text-xs font-semibold text-[#0B0D12]">
                {targetMode === "new"
                  ? tx("Tài liệu đính kèm (tùy chọn nhiều file hoặc thêm sau)", "Files (multi-select or add later)")
                  : tx("Chọn các tài liệu cần thêm (chọn nhiều file cùng lúc)", "Choose files (multi-select)")}
              </span>
              <span className="text-[11px] text-[#697586]">.pdf .md .txt .docx .pptx .ppt</span>
            </div>

            <label className="flex flex-col items-center justify-center gap-1.5 rounded-xl border border-dashed border-[#CBD5E1] hover:border-[#1D4ED8] bg-[#FAFBFD] hover:bg-[#EFF6FF]/40 px-4 py-4 cursor-pointer transition-colors text-center">
              <Upload className="w-5 h-5 text-[#1D4ED8]" strokeWidth={1.75} />
              <span className="text-xs font-medium text-[#0B0D12]">
                {tx("Nhấn để chọn 1 hoặc nhiều file từ máy", "Click to pick one or multiple files")}
              </span>
              <span className="text-[11px] text-[#697586]">
                {tx("Tối đa 50MB mỗi file · Mỗi file nhận ID riêng biệt", "Up to 50MB each · Each file keeps its own unique ID")}
              </span>
              <input
                type="file"
                multiple
                accept=".md,.txt,.pdf,.pptx,.ppt,.docx"
                onChange={(e) => {
                  appendFiles(e.target.files);
                  e.target.value = "";
                }}
                className="hidden"
              />
            </label>
          </div>

          {/* Staged Queue with Editable Display Names */}
          {stagedFiles.length > 0 && (
            <div className="space-y-2 max-h-48 overflow-y-auto pr-1">
              {stagedFiles.map((item) => (
                <div
                  key={item.id}
                  className="flex items-center gap-2 px-2.5 py-2 rounded-lg bg-[#F8FAFC] border border-[#E2E7F0]"
                >
                  <FileText className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
                  <input
                    type="text"
                    value={item.displayName}
                    onChange={(e) =>
                      setStagedFiles((prev) =>
                        prev.map((row) =>
                          row.id === item.id ? { ...row, displayName: e.target.value } : row
                        )
                      )
                    }
                    placeholder={item.file.name}
                    aria-label={tx("Tên hiển thị của tài liệu", "Document display name")}
                    className="flex-1 min-w-0 px-2 py-1 rounded-md border border-[#E2E7F0] focus:border-[#1D4ED8] bg-white text-xs text-[#0B0D12] focus:outline-none"
                  />
                  <span className="text-[11px] font-mono text-[#697586] tabular-nums shrink-0">
                    {Math.max(1, Math.round(item.file.size / 1024))} KB
                  </span>
                  <button
                    type="button"
                    disabled={isSubmitting}
                    onClick={() =>
                      setStagedFiles((prev) => prev.filter((row) => row.id !== item.id))
                    }
                    className="p-1 text-[#94A3B8] hover:text-[#BE123C] disabled:opacity-40"
                    title={tx("Bỏ file này", "Remove file")}
                  >
                    <Trash2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                  </button>
                </div>
              ))}
            </div>
          )}

          {/* Stage 2: Pre-submit Discipline Preview & 1-Tap Override + Deep Project Picker */}
          {targetMode === "new" && stagedFiles.length > 0 && (
            <div
              data-testid="upload-discipline-badge"
              className="px-3 py-2.5 rounded-xl bg-[#F8FAFC] border border-[#E2E7F0] space-y-2"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-xs font-semibold text-[#0B0D12]">
                  {tx("Ngành học nhận diện:", "Detected discipline:")}{" "}
                  <span className="text-[#1D4ED8]">
                    {getDisciplineLabel(effectivePreviewDiscipline, lang)}
                  </span>
                </div>
                <select
                  aria-label={tx("Chỉnh ngành học nhanh", "Quick discipline override")}
                  value={disciplineOverride ?? ""}
                  onChange={(e) => {
                    const val = e.target.value;
                    setDisciplineOverride(val ? (val as DisciplineCategory) : null);
                  }}
                  className="px-2 py-1 rounded-lg border border-[#E2E7F0] bg-white text-[11px] font-medium text-[#0B0D12] focus:border-[#1D4ED8] focus:outline-none"
                >
                  <option value="">
                    {tx("Tự động", "Auto")}: {getDisciplineLabel(clientPreview.category, lang)}
                  </option>
                  {ALL_DISCIPLINE_CATEGORY_LIST.map((cat) => (
                    <option key={cat} value={cat}>
                      {getDisciplineLabel(cat, lang)}
                    </option>
                  ))}
                </select>
              </div>
              {clientPreview.recommendNoProject && (
                <div className="text-[11px] px-2.5 py-1.5 rounded-lg bg-[#FFFBEB] border border-[#FDE68A] text-[#92400E] font-medium">
                  {tx("Gợi ý: Không cần Project", "Recommended: No Project Needed")} ·{" "}
                  {tx(clientPreview.recommendNoProjectReasonVi, clientPreview.recommendNoProjectReasonEn)}
                </div>
              )}
            </div>
          )}

          {targetMode === "new" && depthChoice === "deep" && (
            <div
              data-testid="upload-project-picker"
              className="p-3 rounded-xl bg-[#FAFBFD] border border-[#E2E7F0] space-y-2"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-[#0B0D12]">
                  {tx("Định hướng Project môn học", "Course Project Option")}
                </span>
                {clientPreview.recommendNoProject && (
                  <span className="px-2 py-0.5 rounded-full bg-[#FEF3C7] text-[#92400E] text-[10px] font-semibold">
                    {tx("Không cần Project", "No Project Needed")}
                  </span>
                )}
              </div>
              <div className="flex flex-wrap gap-1.5">
                <button
                  type="button"
                  onClick={() => setProjectChoice("auto")}
                  className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition-colors ${
                    projectChoice === "auto"
                      ? "bg-[#1D4ED8] border-[#1D4ED8] text-white"
                      : "bg-white border-[#E2E7F0] text-[#4B5565] hover:text-[#0B0D12]"
                  }`}
                >
                  {tx("Gợi ý 3 phương án theo ngành", "Auto-suggest 3 options")}
                </button>
                <button
                  type="button"
                  onClick={() => setProjectChoice("custom")}
                  className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition-colors ${
                    projectChoice === "custom"
                      ? "bg-[#1D4ED8] border-[#1D4ED8] text-white"
                      : "bg-white border-[#E2E7F0] text-[#4B5565] hover:text-[#0B0D12]"
                  }`}
                >
                  {tx("Tự nhập đề tài", "Custom topic")}
                </button>
                <button
                  type="button"
                  onClick={() => setProjectChoice("none")}
                  className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition-colors ${
                    projectChoice === "none"
                      ? "bg-[#0B0D12] border-[#0B0D12] text-white"
                      : "bg-white border-[#E2E7F0] text-[#4B5565] hover:text-[#0B0D12]"
                  }`}
                >
                  {tx("Không làm Project", "No Project")}
                </button>
              </div>
              {projectChoice === "custom" && (
                <div className="space-y-1.5 pt-1">
                  <input
                    type="text"
                    value={customProjectTitle}
                    onChange={(e) => setCustomProjectTitle(e.target.value)}
                    placeholder={tx("Nhập tên đề tài Project của em...", "Enter your custom Project title...")}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-[#E2E7F0] focus:border-[#1D4ED8] bg-white text-xs text-[#0B0D12] focus:outline-none"
                  />
                  <input
                    type="text"
                    value={customProjectSummary}
                    onChange={(e) => setCustomProjectSummary(e.target.value)}
                    placeholder={tx("Mô tả mục tiêu ngắn (tùy chọn)...", "Short goal summary (optional)...")}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-[#E2E7F0] focus:border-[#1D4ED8] bg-white text-xs text-[#0B0D12] focus:outline-none"
                  />
                </div>
              )}
            </div>
          )}

          {errorText && (
            <div className="px-3 py-2 rounded-lg bg-[#FFF1F2] border border-[#FECDD3] text-xs text-[#BE123C]">
              {errorText}
            </div>
          )}

          {progressLabel && (
            <div className="flex items-center gap-2 px-3 py-2 rounded-lg bg-[#EFF6FF] border border-[#BFDBFE] text-xs text-[#1E3A8A]">
              <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" />
              <span className="truncate">{progressLabel}</span>
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-2 border-t border-[#E2E7F0]">
            <button
              type="button"
              disabled={isSubmitting}
              onClick={onClose}
              className="px-3 py-2 rounded-lg border border-[#E2E7F0] text-xs font-medium text-[#4B5565] hover:text-[#0B0D12] disabled:opacity-40"
            >
              {tx("Hủy", "Cancel")}
            </button>
            <button
              type="submit"
              data-testid="upload-submit-btn"
              disabled={isSubmitting || isSyncingExistingMode}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#0B0D12] hover:bg-[#1D4ED8] text-white text-xs font-semibold disabled:opacity-50 transition-colors"
            >
              {isSubmitting ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Plus className="w-3.5 h-3.5" strokeWidth={2} />
              )}
              <span>
                {targetMode === "new" && stagedFiles.length === 0
                  ? tx("Tạo môn học trống", "Create empty course")
                  : stagedFiles.length > 1
                    ? tx(`Nạp ${stagedFiles.length} file`, `Upload ${stagedFiles.length} files`)
                    : tx("Xác nhận nạp", "Upload")}
              </span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
