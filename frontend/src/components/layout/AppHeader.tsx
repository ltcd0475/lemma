import React, { useState } from "react";
import {
  Activity,
  AlertCircle,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  Cpu,
  Database,
  Layers,
  Plus,
  RefreshCw,
  RotateCcw,
  Trash2,
  Upload,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import type {
  CourseWorkspaceItem,
  DocumentSummary,
  HealthStatus,
  UserProfileItem,
} from "../../types";
import { deleteDocument, uploadDocument } from "../../services/api";
import { useI18n, type AppLanguage } from "../../i18n";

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
}) => {
  const { lang, setLang, tx } = useI18n();
  const [isUploadOpen, setIsUploadOpen] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadSuccess, setUploadSuccess] = useState<string | null>(null);
  const [confirmDeleteDoc, setConfirmDeleteDoc] = useState<string | null>(null);

  const [isProfileMenuOpen, setIsProfileMenuOpen] = useState(false);
  const [isSystemMenuOpen, setIsSystemMenuOpen] = useState(false);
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
      return {
        pill: "bg-[#F8FAFC] text-[#0B0D12] border-[#E2E7F0]",
        dot: "bg-[#1D4ED8]",
        tag: "",
      };
    }
    if (status === "local_disk") {
      return {
        pill: "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]",
        dot: "bg-[#15803D]",
        tag: "Local",
      };
    }
    if (status === "error") {
      return {
        pill: "bg-[#FFF1F2] text-[#BE123C] border-[#FECDD3]",
        dot: "bg-[#BE123C]",
        tag: "",
      };
    }
    return {
      pill: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
      dot: "bg-[#D97706]",
      tag: "",
    };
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
  const allReady =
    health?.components.llm.status === "connected" && !hasAnyError;

  const pulseDot = hasAnyError
    ? "bg-[#BE123C]"
    : isLocalMode
      ? "bg-[#15803D]"
      : allReady
        ? "bg-[#1D4ED8]"
        : "bg-[#D97706]";
  const pulseLabel = hasAnyError
    ? tx("Kiểm tra", "Check")
    : isLocalMode
      ? tx("Cục bộ", "Local")
      : allReady
        ? tx("Sẵn sàng", "Ready")
        : tx("Đang nối", "Syncing");

  return (
    <>
      <header className="sticky top-0 z-40 h-14 bg-white px-4">
        <div className="mx-auto max-w-[1640px] h-full flex items-center justify-between gap-3">
          {/* Quiet Luxury Brand Signature */}
          <div className="flex items-center gap-2.5 min-w-0 shrink-0">
            <div className="w-8 h-8 rounded-xl bg-[#0B0D12] text-white flex items-center justify-center font-mono text-xs font-bold tracking-tight">
              YL
            </div>
            <span className="font-bold text-[15px] tracking-[-0.02em] text-[#0B0D12] whitespace-nowrap">
              Your Learning
            </span>
          </div>

          {/* Course / Document Selector & Upload Controls */}
          <div className="flex items-center gap-2 min-w-0">
            {onSelectCourse ? (
              <>
                {selectedCourseId && (
                  <button
                    type="button"
                    onClick={() => onSelectCourse("")}
                    title={tx("Quay lại Sảnh chính", "Back to Course Hub")}
                    className="hidden sm:inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[#F8FAFC] hover:bg-[#EFF6FF] border border-[#E2E7F0] text-[11px] font-medium text-[#0B0D12] hover:text-[#1D4ED8] whitespace-nowrap transition-colors"
                  >
                    <Layers className="w-3.5 h-3.5 text-[#1D4ED8]" strokeWidth={1.75} />
                    <span>{tx("Sảnh chính", "Hub")}</span>
                  </button>
                )}
                <div className="flex items-center gap-1.5 min-w-0 bg-[#F8FAFC] px-2.5 py-1.5 rounded-lg border border-[#E2E7F0]">
                  <BookOpen className="w-3.5 h-3.5 text-[#4B5565] shrink-0" strokeWidth={1.75} />
                  <select
                    id="course-selector"
                    name="course_selector"
                    value={selectedCourseId}
                    onChange={(e) => {
                      setConfirmDeleteDoc(null);
                      onSelectCourse(e.target.value);
                    }}
                    aria-label={tx("Chọn môn học", "Select course workspace")}
                    className="bg-transparent text-xs font-medium text-[#0B0D12] focus:outline-none cursor-pointer pr-1 min-w-0 max-w-[160px] sm:max-w-[220px]"
                  >
                    <option value="" className="bg-white text-[#4B5565]">
                      {tx("Sảnh chính · Tất cả môn học", "Course Hub · All courses")}
                    </option>
                    {courses.map((course) => (
                      <option key={course.course_id} value={course.course_id} className="bg-white text-[#0B0D12]">
                        {course.title} ({course.doc_count})
                      </option>
                    ))}
                  </select>
                </div>

                <button
                  type="button"
                  onClick={() =>
                    onOpenUploadModal
                      ? onOpenUploadModal(selectedCourseId ? "add_to_course" : "create_course", selectedCourseId)
                      : setIsUploadOpen(true)
                  }
                  title={
                    selectedCourseId
                      ? tx("Thêm tài liệu vào môn đang học", "Add files to active course")
                      : tx("Tạo môn học mới & Nạp tài liệu", "Create course & upload files")
                  }
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#0B0D12] hover:bg-[#1D4ED8] text-white text-[11px] font-medium whitespace-nowrap transition-all duration-150 active:scale-[0.985]"
                >
                  <Plus className="w-3.5 h-3.5" strokeWidth={2} />
                  <span className="hidden sm:inline">
                    {selectedCourseId ? tx("Thêm file", "Add file") : tx("Tạo môn", "New course")}
                  </span>
                </button>
              </>
            ) : (
              <>
                <div className="flex items-center gap-1.5 min-w-0 bg-[#F8FAFC] px-2.5 py-1.5 rounded-lg border border-[#E2E7F0]">
                  <BookOpen className="w-3.5 h-3.5 text-[#4B5565] shrink-0" strokeWidth={1.75} />
                  <select
                    id="document-selector"
                    name="document_selector"
                    value={selectedDocument}
                    onChange={(e) => {
                      setConfirmDeleteDoc(null);
                      onSelectDocument(e.target.value);
                    }}
                    aria-label={tx("Chọn tài liệu học tập", "Select study document")}
                    className="bg-transparent text-xs font-medium text-[#0B0D12] focus:outline-none cursor-pointer pr-1 min-w-0 max-w-[140px] sm:max-w-[190px] lg:max-w-[240px]"
                  >
                    {documents.length === 0 ? (
                      <option value="" className="bg-white text-[#697586]">
                        {tx("Chưa có tài liệu nào", "No documents uploaded")}
                      </option>
                    ) : (
                      documents.map((doc) => (
                        <option key={doc.file_name} value={doc.file_name} className="bg-white text-[#0B0D12]">
                          {doc.file_name}
                        </option>
                      ))
                    )}
                  </select>
                </div>

                <button
                  type="button"
                  onClick={() => setIsUploadOpen(true)}
                  title={tx(
                    "Tải tài liệu mới (.md, .txt, .pdf, .pptx, .ppt, .docx)",
                    "Upload new document (.md, .txt, .pdf, .pptx, .ppt, .docx)"
                  )}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#0B0D12] hover:bg-[#1D4ED8] text-white text-[11px] font-medium whitespace-nowrap transition-all duration-150 ease-[cubic-bezier(0.16,1,0.3,1)] active:scale-[0.985]"
                >
                  <Plus className="w-3.5 h-3.5" strokeWidth={2} />
                  <span className="hidden sm:inline">{tx("Tài liệu", "Upload")}</span>
                </button>
              </>
            )}

            {!onSelectCourse && selectedDocument && !isConfirmingDelete && (
              <button
                type="button"
                onClick={() => setConfirmDeleteDoc(selectedDocument)}
                aria-label={tx("Xóa tài liệu đang chọn", "Delete selected document")}
                title={tx("Xóa tài liệu đang chọn", "Delete selected document")}
                className="p-1.5 rounded-lg text-[#697586] hover:text-[#BE123C] hover:bg-[#FFF1F2] transition-colors"
              >
                <Trash2 className="w-3.5 h-3.5" strokeWidth={1.75} />
              </button>
            )}

            {!onSelectCourse && isConfirmingDelete && (
              <div className="flex items-center gap-1 pl-1 border-l border-[#E2E7F0]">
                <button
                  type="button"
                  onClick={handleConfirmDelete}
                  className="px-2 py-0.5 rounded-md bg-[#BE123C] hover:bg-[#9F1239] text-white text-[11px] font-semibold whitespace-nowrap"
                >
                  {tx("Xóa", "Delete")}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmDeleteDoc(null)}
                  className="px-1.5 py-0.5 rounded-md bg-white border border-[#E2E7F0] text-[#4B5565] hover:text-[#0B0D12] text-[11px] whitespace-nowrap"
                >
                  {tx("Hủy", "Cancel")}
                </button>
              </div>
            )}
          </div>

          {/* Right Controls: Language Segmented Toggle + Profile Switcher + Compact System Pulse */}
          <div className="flex items-center gap-1.5 shrink-0">
            {/* Compact VI | EN Switcher */}
            <div
              role="group"
              aria-label={tx("Ngôn ngữ giao diện và Gia sư", "UI and AI Tutor Language")}
              className="inline-flex items-center p-0.5 rounded-lg border border-[#E2E7F0] bg-[#F8FAFC]"
            >
              <button
                type="button"
                id="lang-toggle-vi"
                onClick={() => handleLanguagePick("vi")}
                aria-pressed={lang === "vi"}
                title="Tiếng Việt"
                className={`px-2 py-1 rounded-md text-[11px] font-semibold tracking-wide transition-colors ${
                  lang === "vi"
                    ? "bg-[#0B0D12] text-white"
                    : "text-[#4B5565] hover:text-[#0B0D12]"
                }`}
              >
                VI
              </button>
              <button
                type="button"
                id="lang-toggle-en"
                onClick={() => handleLanguagePick("en")}
                aria-pressed={lang === "en"}
                title="English"
                className={`px-2 py-1 rounded-md text-[11px] font-semibold tracking-wide transition-colors ${
                  lang === "en"
                    ? "bg-[#0B0D12] text-white"
                    : "text-[#4B5565] hover:text-[#0B0D12]"
                }`}
              >
                EN
              </button>
            </div>

            {/* Multi-Learner Profile Switcher */}
            <div className="relative">
              <button
                type="button"
                id="profile-switcher-trigger"
                aria-expanded={isProfileMenuOpen}
                aria-label={tx("Chuyển đổi hồ sơ học viên", "Switch learner profile")}
                onClick={() => {
                  setIsSystemMenuOpen(false);
                  setIsProfileMenuOpen((prev) => !prev);
                  setConfirmProfileAction(null);
                  setProfileError(null);
                }}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-[#E2E7F0] bg-[#F8FAFC] hover:bg-[#EFF6FF] hover:border-[#93C5FD] text-xs font-medium text-[#0B0D12] transition-colors"
              >
                <Users className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
                <span className="max-w-[105px] truncate hidden sm:inline">
                  {activeUser.display_name}
                </span>
                {(activeUser.due_count || 0) > 0 && (
                  <span className="px-1.5 py-0.2 rounded-full bg-[#1D4ED8] text-white text-[11px] font-mono tabular-nums">
                    {activeUser.due_count}
                  </span>
                )}
                <ChevronDown className="w-3 h-3 text-[#697586]" strokeWidth={1.75} />
              </button>

              {isProfileMenuOpen && (
                <div
                  role="dialog"
                  aria-label={tx("Quản lý hồ sơ học viên", "Manage learner profiles")}
                  className="absolute right-0 mt-2 w-80 rounded-2xl bg-white border border-[#CBD5E1] shadow-popover z-50 p-3.5 space-y-3"
                >
                  <div className="flex items-center justify-between gap-2 pb-2 border-b border-[#E2E7F0]">
                    <div>
                      <h4 className="text-xs font-bold text-[#0B0D12]">
                        {tx("Hồ sơ Học viên", "Learner Profiles")}
                      </h4>
                      <p className="text-[11px] text-[#697586]">
                        {tx(
                          "Dùng chung sách · Tách riêng tiến độ & ôn tập",
                          "Shared library · Isolated progress & reviews"
                        )}
                      </p>
                    </div>
                    <button
                      type="button"
                      aria-label={tx("Đóng bảng hồ sơ", "Close profile menu")}
                      onClick={() => setIsProfileMenuOpen(false)}
                      className="p-1 rounded-lg text-[#697586] hover:text-[#0B0D12] hover:bg-[#F5F7FA]"
                    >
                      <X className="w-3.5 h-3.5" strokeWidth={1.75} />
                    </button>
                  </div>

                  {/* Profile List */}
                  <ul className="max-h-44 overflow-y-auto divide-y divide-[#E2E7F0]">
                    {(users.length > 0 ? users : [activeUser]).map((u) => {
                      const isCurrent = u.user_id === activeUserId;
                      const styleText =
                        typeof u.cognitive_profile?.learning_style === "string"
                          ? u.cognitive_profile.learning_style
                          : "";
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
                                ? "bg-[#EFF6FF] text-[#1D4ED8]"
                                : "hover:bg-[#F8FAFC] text-[#0B0D12]"
                            }`}
                          >
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5">
                                <span className="text-xs font-semibold truncate">
                                  {u.display_name}
                                </span>
                                {isCurrent && (
                                  <Check className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0" strokeWidth={2} />
                                )}
                              </div>
                              <p className="text-[11px] text-[#697586] truncate tabular-nums">
                                {u.goal ||
                                  (styleText
                                    ? tx(`Phong cách: ${styleText}`, `Style: ${styleText}`)
                                    : tx("Sẵn sàng học tập", "Ready to learn"))}
                                {typeof u.learned_count === "number"
                                  ? ` · ${u.learned_count} ${tx("kn", "mastered")}`
                                  : ""}
                              </p>
                            </div>
                            {(u.due_count || 0) > 0 && (
                              <span className="shrink-0 px-1.5 py-0.5 rounded bg-white border border-[#BFDBFE] text-[#1D4ED8] text-[11px] font-mono tabular-nums">
                                {u.due_count} {tx("ôn", "due")}
                              </span>
                            )}
                          </button>
                        </li>
                      );
                    })}
                  </ul>

                  {/* Create Profile Form */}
                  <form onSubmit={handleCreateProfileSubmit} className="pt-2.5 border-t border-[#E2E7F0] space-y-2">
                    <span className="text-[11px] font-semibold text-[#0B0D12] block">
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
                      className="w-full px-2.5 py-1.5 rounded-lg bg-[#F8FAFC] border border-[#CBD5E1] text-xs text-[#0B0D12] placeholder-[#525E70] focus:outline-none focus:bg-white focus:border-[#2563EB]"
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
                        className="flex-1 min-w-0 px-2.5 py-1.5 rounded-lg bg-[#F8FAFC] border border-[#CBD5E1] text-xs text-[#0B0D12] placeholder-[#525E70] focus:outline-none focus:bg-white focus:border-[#2563EB]"
                      />
                      <button
                        type="submit"
                        disabled={!newProfileName.trim() || profileBusy}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[#0B0D12] hover:bg-[#1D4ED8] text-white text-[11px] font-semibold whitespace-nowrap disabled:opacity-40 transition-colors"
                      >
                        <UserPlus className="w-3.5 h-3.5" strokeWidth={1.75} />
                        <span>{tx("Tạo", "Create")}</span>
                      </button>
                    </div>
                  </form>

                  {profileError && (
                    <p className="text-[11px] text-[#BE123C]">{profileError}</p>
                  )}

                  {/* Active Profile Actions */}
                  <div className="pt-2.5 border-t border-[#E2E7F0] flex flex-wrap items-center justify-between gap-2">
                    {!confirmProfileAction ? (
                      <>
                        <button
                          type="button"
                          onClick={() => setConfirmProfileAction("reset")}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[#F8FAFC] hover:bg-[#FFFBEB] border border-[#E2E7F0] text-[11px] text-[#4B5565] hover:text-[#B45309] transition-colors"
                        >
                          <RotateCcw className="w-3 h-3" strokeWidth={1.75} />
                          <span>{tx("Đặt lại tiến độ", "Reset progress")}</span>
                        </button>
                        {activeUserId !== "guest_01" && (
                          <button
                            type="button"
                            onClick={() => setConfirmProfileAction("delete")}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[#FFF1F2] hover:bg-[#FFE4E6] border border-[#FECDD3] text-[11px] text-[#BE123C] transition-colors"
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
                            className="px-2 py-0.5 rounded border border-[#E2E7F0] text-[#4B5565]"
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

            {/* Unified System Pulse Popover */}
            <div className="relative">
              <button
                type="button"
                id="system-pulse-btn"
                aria-expanded={isSystemMenuOpen}
                aria-label={tx("Trạng thái hệ thống", "System status")}
                onClick={() => {
                  setIsProfileMenuOpen(false);
                  setIsSystemMenuOpen((prev) => !prev);
                }}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-[#E2E7F0] bg-white hover:bg-[#F8FAFC] text-[11px] font-medium text-[#0B0D12] transition-colors"
                title={tx("Kiểm tra kết nối & đồng bộ", "Check connectivity & sync")}
              >
                <span className={`w-2 h-2 rounded-full ${pulseDot}`} />
                <span className="hidden md:inline">{pulseLabel}</span>
              </button>

              {isSystemMenuOpen && (
                <div
                  role="dialog"
                  aria-label={tx("Trạng thái kết nối hệ thống", "System connectivity status")}
                  className="absolute right-0 mt-2 w-64 rounded-2xl bg-white border border-[#CBD5E1] shadow-popover z-50 p-3 space-y-2.5"
                >
                  <div className="flex items-center justify-between pb-2 border-b border-[#E2E7F0]">
                    <span className="inline-flex items-center gap-1.5 text-xs font-bold text-[#0B0D12]">
                      <Activity className="w-3.5 h-3.5 text-[#1D4ED8]" strokeWidth={1.75} />
                      <span>{tx("Trạng thái hệ thống", "System Status")}</span>
                    </span>
                    <button
                      type="button"
                      aria-label={tx("Đóng trạng thái hệ thống", "Close system status")}
                      onClick={() => setIsSystemMenuOpen(false)}
                      className="p-1 rounded-lg text-[#697586] hover:text-[#0B0D12]"
                    >
                      <X className="w-3.5 h-3.5" strokeWidth={1.75} />
                    </button>
                  </div>

                  <div className="space-y-1.5 text-[11px]">
                    <div className="flex items-center justify-between py-1">
                      <span className="inline-flex items-center gap-1.5 text-[#4B5565]">
                        <Database className="w-3.5 h-3.5" strokeWidth={1.75} />
                        <span>{tx("Đồ thị tri thức", "Knowledge Graph")}</span>
                      </span>
                      <span className="inline-flex items-center gap-1.5 font-medium text-[#0B0D12]">
                        <span>{neoStyle.tag || tx("Đồng bộ", "Synced")}</span>
                        <span className={`w-1.5 h-1.5 rounded-full ${neoStyle.dot}`} />
                      </span>
                    </div>
                    <div className="flex items-center justify-between py-1">
                      <span className="inline-flex items-center gap-1.5 text-[#4B5565]">
                        <Layers className="w-3.5 h-3.5" strokeWidth={1.75} />
                        <span>{tx("Bộ nhớ ngữ nghĩa", "Semantic Memory")}</span>
                      </span>
                      <span className="inline-flex items-center gap-1.5 font-medium text-[#0B0D12]">
                        <span>{qdrantStyle.tag || tx("Đồng bộ", "Synced")}</span>
                        <span className={`w-1.5 h-1.5 rounded-full ${qdrantStyle.dot}`} />
                      </span>
                    </div>
                    <div className="flex items-center justify-between py-1">
                      <span className="inline-flex items-center gap-1.5 text-[#4B5565]">
                        <Cpu className="w-3.5 h-3.5" strokeWidth={1.75} />
                        <span>{tx("Trí tuệ AI", "AI Engine")}</span>
                      </span>
                      <span className="inline-flex items-center gap-1.5 font-medium text-[#0B0D12]">
                        <span>
                          {health?.components.llm.status === "connected"
                            ? tx("Sẵn sàng", "Ready")
                            : tx("Chờ", "Standby")}
                        </span>
                        <span className={`w-1.5 h-1.5 rounded-full ${llmStyle.dot}`} />
                      </span>
                    </div>
                  </div>

                  <button
                    type="button"
                    onClick={() => {
                      onRefreshHealth();
                      onRefreshDocuments();
                    }}
                    className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#F8FAFC] hover:bg-[#EFF6FF] border border-[#E2E7F0] text-[11px] font-semibold text-[#0B0D12] hover:text-[#1D4ED8] transition-colors"
                  >
                    <RefreshCw className="w-3 h-3" strokeWidth={1.75} />
                    <span>{tx("Làm mới kết nối", "Refresh Connections")}</span>
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      </header>

      {/* Multi-Format Upload Modal */}
      {isUploadOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#0B0D12]/45 backdrop-blur-sm p-4">
          <div className="w-full max-w-md rounded-2xl bg-white border border-[#CBD5E1] p-6 shadow-popover relative">
            <button
              type="button"
              onClick={() => setIsUploadOpen(false)}
              aria-label={tx("Đóng hộp thoại nạp tài liệu", "Close upload dialog")}
              className="absolute top-4 right-4 text-[#697586] hover:text-[#0B0D12] p-1.5 rounded-lg hover:bg-[#F5F7FA] transition-colors"
            >
              <X className="w-4 h-4" strokeWidth={1.75} />
            </button>

            <div className="flex items-center gap-3 mb-5">
              <div className="w-10 h-10 rounded-xl bg-[#0B0D12] text-white flex items-center justify-center">
                <Upload className="w-5 h-5" strokeWidth={1.75} />
              </div>
              <div>
                <h3 className="text-base font-bold text-[#0B0D12] tracking-[-0.015em]">
                  {tx("Nạp học liệu mới", "Upload Study Material")}
                </h3>
                <p className="text-xs text-[#4B5565]">
                  {tx(
                    "Hỗ trợ .md, .txt, .pdf, .pptx, .ppt, .docx (tối đa 50MB, mở khóa tức thì)",
                    "Supports .md, .txt, .pdf, .pptx, .ppt, .docx (max 50MB, instant outline unlock)"
                  )}
                </p>
              </div>
            </div>

            <div className="border-2 border-dashed border-[#CBD5E1] rounded-xl p-8 text-center hover:border-[#2563EB] hover:bg-[#EFF6FF]/40 transition-all duration-150 ease-[cubic-bezier(0.16,1,0.3,1)] bg-[#F8FAFC] cursor-pointer relative group">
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
              <div className="w-11 h-11 rounded-xl bg-white border border-[#E2E7F0] mx-auto mb-3 flex items-center justify-center text-[#1D4ED8] group-hover:-translate-y-0.5 transition-transform duration-150">
                <Upload className="w-5 h-5" strokeWidth={1.75} />
              </div>
              <p className="text-sm font-semibold text-[#0B0D12] mb-1">
                {uploading
                  ? tx(
                      "Đang phân tích cấu trúc & khởi tạo cây mục lục...",
                      "Parsing document structure & building outline..."
                    )
                  : tx(
                      "Chọn hoặc kéo thả tài liệu vào đây",
                      "Choose or drag a document here"
                    )}
              </p>
              <p className="text-xs text-[#697586]">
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
    </>
  );
};
