import React, { useState } from "react";
import {
  FileText,
  FolderPlus,
  Loader2,
  Plus,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { useI18n } from "../../i18n";
import { createCourse, uploadDocument } from "../../services/api";
import type { CourseWorkspaceItem } from "../../types";

interface StagedUploadFile {
  id: string;
  file: File;
  displayName: string;
}

interface CourseUploadModalProps {
  isOpen: boolean;
  onClose: () => void;
  courses: CourseWorkspaceItem[];
  activeUserId: string;
  initialMode?: "create_course" | "add_to_course";
  initialCourseId?: string;
  onCompleted: (result: {
    courseId: string;
    firstDocId?: string;
    isNewCourse: boolean;
    uploadedCount: number;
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
  onCompleted,
}) => {
  const { tx } = useI18n();
  const [targetMode, setTargetMode] = useState<"new" | "existing">(() =>
    initialMode === "add_to_course" && (initialCourseId || courses.length > 0) ? "existing" : "new"
  );
  const [courseTitle, setCourseTitle] = useState("");
  const [courseDesc, setCourseDesc] = useState("");
  const [selectedExistingId, setSelectedExistingId] = useState(
    () => initialCourseId || courses[0]?.course_id || ""
  );
  const [stagedFiles, setStagedFiles] = useState<StagedUploadFile[]>([]);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [progressLabel, setProgressLabel] = useState("");
  const [errorText, setErrorText] = useState<string | null>(null);

  if (!isOpen) return null;

  const appendFiles = (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    const incoming: StagedUploadFile[] = Array.from(fileList).map((f, idx) => ({
      id: `${Date.now()}_${idx}_${f.name}`,
      file: f,
      displayName: prettyStem(f.name),
    }));
    setStagedFiles((prev) => [...prev, ...incoming]);
    setCourseTitle((prev) => prev || prettyStem(incoming[0].file.name));
    setErrorText(null);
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
      for (let i = 0; i < stagedFiles.length; i++) {
        const item = stagedFiles[i];
        setProgressLabel(
          tx(
            `Đang nạp (${i + 1}/${stagedFiles.length}): ${item.displayName || item.file.name}`,
            `Uploading (${i + 1}/${stagedFiles.length}): ${item.displayName || item.file.name}`
          )
        );
        const res = await uploadDocument(item.file, undefined, {
          courseId: resolvedCourseId,
          courseTitle: resolvedCourseTitle,
          displayName: item.displayName.trim() || prettyStem(item.file.name),
          userId: activeUserId,
        });
        const uploadedDocId = res.doc_id || res.file_name;
        if (!firstDocId && uploadedDocId) {
          firstDocId = uploadedDocId;
        }
      }

      await onCompleted({
        courseId: resolvedCourseId,
        firstDocId,
        isNewCourse: isNew,
        uploadedCount: stagedFiles.length,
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
            </div>
          ) : (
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
              disabled={isSubmitting}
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
