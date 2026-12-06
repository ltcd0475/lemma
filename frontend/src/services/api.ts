import type {
  ActiveLessonSession,
  BoardActionItem,
  BuildingBlockSourceSurface,
  ChatHistoryTurnItem,
  CourseModeState,
  CourseNavigateTarget,
  CourseProjectState,
  CourseSyllabusView,
  CourseWorkspaceItem,
  DeliverableCitation,
  DisciplineCategory,
  DocumentDetails,
  DocumentProgress,
  DocumentSummary,
  FsrsDueCardItem,
  FsrsReviewResponse,
  GradingResultData,
  HealthStatus,
  IngestDepthChoice,
  IngestionModeConfig,
  IngestionStatusData,
  InteractiveSimulationData,
  KnowledgeGraphData,
  LLMSettingsState,
  LLMTestResult,
  LiveWorkspaceTelemetry,
  LosslessModeSwitchResult,
  MatchedCourseRef,
  PlayheadCommitPayload,
  ProjectBuildingBlock,
  ProjectBuildingBlockKind,
  ProjectDeliverable,
  ProjectMilestone,
  ProjectSelectionMode,
  ProjectStudioWorkspace,
  ProjectSubmissionRevision,
  ProjectSuggestion,
  QuizQuestionItem,
  SectionDetail,
  SourceBriefingData,
  UserProfileItem,
  VisualActionPayload,
} from "../types";
import { getStoredAppLanguage, type AppLanguage } from "../i18n";

export const DEFAULT_USER_ID = "guest_01";

export const IS_NON_LOCAL_WEB_HOST =
  typeof window !== "undefined" &&
  !["localhost", "127.0.0.1", "[::1]", ""].includes(window.location.hostname);

export const IS_WEB_DEMO_MODE =
  import.meta.env.VITE_DEMO_MODE === "true" ||
  (import.meta.env.VITE_DEMO_MODE !== "false" && IS_NON_LOCAL_WEB_HOST);

const configuredApiBase = import.meta.env.VITE_API_BASE_URL;
const API_BASE = (
  configuredApiBase
    ? configuredApiBase
    : IS_NON_LOCAL_WEB_HOST
      ? ""
      : "http://localhost:8000"
).replace(/\/+$/, "");

export function resolveAssetUrl(url: string): string {
  if (!url) return "";
  if (url.startsWith("http://") || url.startsWith("https://") || url.startsWith("data:")) {
    return url;
  }
  return `${API_BASE}${url.startsWith("/") ? "" : "/"}${url}`;
}

export async function fetchHealth(): Promise<HealthStatus> {
  const res = await fetch(`${API_BASE}/api/health`);
  if (!res.ok) {
    throw new Error(`Health check failed with HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchDocuments(): Promise<DocumentSummary[]> {
  const res = await fetch(`${API_BASE}/api/documents`);
  if (!res.ok) {
    throw new Error(`Failed to load documents: HTTP ${res.status}`);
  }
  const data = await res.json();
  return data.documents || [];
}

export async function fetchDocumentDetails(
  fileName: string,
  userId: string = DEFAULT_USER_ID
): Promise<DocumentDetails> {
  const res = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(fileName)}?user_id=${encodeURIComponent(userId)}`
  );
  if (!res.ok) {
    throw new Error(`Failed to load document details: HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchDocumentSections(
  fileName: string,
  section: string = "",
  userId: string = DEFAULT_USER_ID
): Promise<SectionDetail[]> {
  const params = new URLSearchParams({ user_id: userId });
  if (section) {
    params.set("section", section);
  }
  const res = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(fileName)}/sections?${params.toString()}`
  );
  if (!res.ok) {
    throw new Error(`Failed to load sections: HTTP ${res.status}`);
  }
  const data = await res.json();
  return data.sections || [];
}

export async function fetchDocumentGraph(
  fileName: string,
  chapter?: string,
  userId: string = DEFAULT_USER_ID
): Promise<KnowledgeGraphData> {
  const params = new URLSearchParams({ user_id: userId });
  if (chapter) {
    params.set("chapter", chapter);
  }
  const res = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(fileName)}/graph?${params.toString()}`
  );
  if (!res.ok) {
    throw new Error(`Failed to load graph: HTTP ${res.status}`);
  }
  return res.json();
}

export async function markConceptsLearned(
  fileName: string,
  conceptIds: string[],
  userId: string = DEFAULT_USER_ID
): Promise<{ status: string; marked_concepts: string[]; progress: DocumentProgress }> {
  const res = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(fileName)}/concepts/learn`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: userId, concept_ids: conceptIds }),
    }
  );
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(errorData.detail || `Failed to mark concepts learned: ${res.status}`);
  }
  return res.json();
}

export async function fetchDocumentBriefing(
  fileName: string,
  userId: string = DEFAULT_USER_ID,
  language: AppLanguage = getStoredAppLanguage()
): Promise<SourceBriefingData> {
  const params = new URLSearchParams({ user_id: userId, language });
  const res = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(fileName)}/briefing?${params.toString()}`
  );
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(errorData.detail || `Briefing failed: ${res.status}`);
  }
  return res.json();
}

export async function generateQuiz(
  targetFile: string,
  targetSection: string,
  userId: string = DEFAULT_USER_ID,
  language: AppLanguage = getStoredAppLanguage()
): Promise<{ questions: QuizQuestionItem[]; error?: string | null }> {
  const res = await fetch(`${API_BASE}/api/quiz/generate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      user_id: userId,
      target_file: targetFile,
      target_section: targetSection,
      language,
    }),
  });
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(errorData.detail || `Quiz generation failed: ${res.status}`);
  }
  return res.json();
}

export async function gradeQuiz(
  quiz: QuizQuestionItem[],
  answers: Record<string, number>,
  userId: string = DEFAULT_USER_ID,
  language: AppLanguage = getStoredAppLanguage()
): Promise<GradingResultData> {
  const res = await fetch(`${API_BASE}/api/quiz/grade`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ user_id: userId, quiz, answers, language }),
  });
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(errorData.detail || `Quiz grading failed: ${res.status}`);
  }
  return res.json();
}

export interface ChatRequestPayload {
  query: string;
  user_id?: string;
  mode?: "AUTO_QA" | "GLOBAL_QA" | "LOCAL_QA" | "LEARNING";
  target_file?: string;
  target_section?: string;
  course_id?: string;
  annotated_image_b64?: string;
  figure_id?: string;
  widget_state?: Record<string, unknown>;
  board_context?: Record<string, unknown>;
  focused_element_id?: string;
  language?: AppLanguage;
  playhead_commit?: PlayheadCommitPayload;
  workspace_telemetry?: LiveWorkspaceTelemetry | null;
}

export interface ChatResponsePayload {
  content: string;
  metadata?: {
    sources?: string[];
    source_labels?: Record<string, string>;
    matched_courses?: MatchedCourseRef[];
    navigate_to?: CourseNavigateTarget | null;
    course_id?: string;
    scope_tier?: "section" | "document" | "library";
    scope_label?: string;
    matched_sections?: string[];
    verified_concepts?: string[];
    visual_actions?: VisualActionPayload[];
    board_actions?: BoardActionItem[];
    ui_actions?: import("../types").UIActionPayload[];
    [key: string]: unknown;
  };
}

export async function generateSectionSimulation(
  fileName: string,
  section: string,
  userId: string = DEFAULT_USER_ID,
  focus?: string,
  language: AppLanguage = getStoredAppLanguage()
): Promise<InteractiveSimulationData> {
  const res = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(fileName)}/simulation`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: userId,
        section,
        language,
        ...(focus && focus.trim() ? { focus: focus.trim() } : {}),
      }),
    }
  );
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(errorData.detail || `Simulation generation failed: ${res.status}`);
  }
  const data = await res.json();
  return data.simulation;
}

export async function sendChatMessage(payload: ChatRequestPayload): Promise<ChatResponsePayload> {
  const res = await fetch(`${API_BASE}/api/chat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      query: payload.query,
      user_id: payload.user_id || DEFAULT_USER_ID,
      mode: payload.mode || "AUTO_QA",
      target_file: payload.target_file || "",
      target_section: payload.target_section || "",
      course_id: payload.course_id || "",
      annotated_image_b64: payload.annotated_image_b64 || "",
      figure_id: payload.figure_id || "",
      widget_state: payload.widget_state || {},
      board_context: payload.board_context || {},
      focused_element_id: payload.focused_element_id || "",
      language: payload.language || getStoredAppLanguage(),
      ...(payload.playhead_commit ? { playhead_commit: payload.playhead_commit } : {}),
      ...(payload.workspace_telemetry ? { workspace_telemetry: payload.workspace_telemetry } : {}),
    }),
  });

  if (!res.ok) {
    const errorData = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(errorData.detail || `Chat request failed: ${res.status}`);
  }

  return res.json();
}

export async function uploadDocument(
  file: File,
  asyncMode?: boolean,
  courseOpts?: {
    courseId?: string;
    courseTitle?: string;
    displayName?: string;
    userId?: string;
    depthChoice?: IngestDepthChoice;
    disciplineOverride?: DisciplineCategory | null;
    ingestionConfig?: Partial<IngestionModeConfig>;
    language?: AppLanguage;
  }
): Promise<{
  status: string;
  file_name: string;
  doc_id?: string;
  course_id?: string;
  course_title?: string;
  display_name?: string;
  ingestion?: IngestionStatusData;
  course_mode?: CourseModeState | null;
  project_state?: CourseProjectState | null;
}> {
  const formData = new FormData();
  formData.append("file", file);
  const lower = file.name.toLowerCase();
  const useAsync =
    asyncMode ??
    (lower.endsWith(".pdf") ||
      lower.endsWith(".pptx") ||
      lower.endsWith(".ppt") ||
      lower.endsWith(".docx"));
  if (useAsync) {
    formData.append("async_mode", "true");
  }
  if (courseOpts?.userId) {
    formData.append("user_id", courseOpts.userId);
  }
  if (courseOpts?.courseId) {
    formData.append("course_id", courseOpts.courseId);
  }
  if (courseOpts?.courseTitle) {
    formData.append("course_title", courseOpts.courseTitle);
  }
  if (courseOpts?.displayName) {
    formData.append("display_name", courseOpts.displayName);
  }
  if (courseOpts?.depthChoice) {
    formData.append("depth_choice", courseOpts.depthChoice);
  }
  if (courseOpts?.disciplineOverride) {
    formData.append("discipline_override", courseOpts.disciplineOverride);
  }
  if (courseOpts?.ingestionConfig) {
    formData.append("ingestion_config", JSON.stringify(courseOpts.ingestionConfig));
  }
  formData.append("language", courseOpts?.language || getStoredAppLanguage());

  const res = await fetch(`${API_BASE}/api/ingest`, {
    method: "POST",
    body: formData,
  });

  if (!res.ok) {
    const errorData = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(errorData.detail || `Upload failed: ${res.status}`);
  }

  return res.json();
}

export async function fetchIngestionStatus(fileName: string): Promise<IngestionStatusData> {
  const res = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(fileName)}/ingestion-status`
  );
  if (!res.ok) {
    throw new Error(`Failed to fetch ingestion status: HTTP ${res.status}`);
  }
  return res.json();
}

export async function prioritizeDocumentSection(
  fileName: string,
  section: string,
  waitSeconds: number = 0
): Promise<IngestionStatusData> {
  const res = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(fileName)}/prioritize`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ section, wait_seconds: waitSeconds }),
    }
  );
  if (!res.ok) {
    throw new Error(`Failed to prioritize section: HTTP ${res.status}`);
  }
  return res.json();
}

export async function deleteDocument(fileName: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/documents/${encodeURIComponent(fileName)}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    throw new Error(`Failed to delete document: HTTP ${res.status}`);
  }
}

export async function fetchActiveSession(
  fileName: string,
  section: string,
  userId: string = DEFAULT_USER_ID
): Promise<ActiveLessonSession | null> {
  if (!fileName || !section) return null;
  const params = new URLSearchParams({ section, user_id: userId });
  const res = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(fileName)}/session?${params.toString()}`
  );
  if (!res.ok) {
    throw new Error(`Failed to load active session: HTTP ${res.status}`);
  }
  const data = await res.json();
  return data.active_session || null;
}

export async function clearActiveSession(
  fileName: string,
  section: string,
  userId: string = DEFAULT_USER_ID
): Promise<void> {
  if (!fileName || !section) return;
  const params = new URLSearchParams({ section, user_id: userId });
  const res = await fetch(
    `${API_BASE}/api/documents/${encodeURIComponent(fileName)}/session?${params.toString()}`,
    { method: "DELETE" }
  );
  if (!res.ok) {
    throw new Error(`Failed to clear active session: HTTP ${res.status}`);
  }
}

export async function fetchChatHistory(opts: {
  userId?: string;
  targetFile?: string;
  targetSection?: string;
  courseId?: string;
  limit?: number;
} = {}): Promise<ChatHistoryTurnItem[]> {
  const params = new URLSearchParams({
    user_id: opts.userId || DEFAULT_USER_ID,
    limit: String(opts.limit ?? 40),
  });
  if (opts.targetFile) {
    params.set("target_file", opts.targetFile);
  }
  if (opts.targetSection) {
    params.set("target_section", opts.targetSection);
  }
  if (opts.courseId) {
    params.set("course_id", opts.courseId);
  }
  const res = await fetch(`${API_BASE}/api/chat/history?${params.toString()}`);
  if (!res.ok) {
    throw new Error(`Failed to fetch chat history: HTTP ${res.status}`);
  }
  const data = await res.json();
  return Array.isArray(data.turns) ? data.turns : [];
}

export async function clearChatHistory(opts: {
  userId?: string;
  targetFile?: string;
  targetSection?: string;
  courseId?: string;
} = {}): Promise<number> {
  const params = new URLSearchParams({
    user_id: opts.userId || DEFAULT_USER_ID,
  });
  if (opts.targetFile) {
    params.set("target_file", opts.targetFile);
  }
  if (opts.targetSection) {
    params.set("target_section", opts.targetSection);
  }
  if (opts.courseId) {
    params.set("course_id", opts.courseId);
  }
  const res = await fetch(`${API_BASE}/api/chat/history?${params.toString()}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    throw new Error(`Failed to clear chat history: HTTP ${res.status}`);
  }
  const data = await res.json();
  return Number(data.deleted_turns || 0);
}

export async function fetchUsers(userId?: string): Promise<UserProfileItem[]> {
  const qs = userId ? `?user_id=${encodeURIComponent(userId)}` : "";
  const res = await fetch(`${API_BASE}/api/users${qs}`);
  if (!res.ok) {
    throw new Error(`Failed to load learner profiles: HTTP ${res.status}`);
  }
  const data = await res.json();
  return Array.isArray(data.users) ? data.users : [];
}

export async function upsertUserProfile(payload: {
  user_id?: string;
  display_name: string;
  goal?: string;
  preferred_language?: AppLanguage;
}): Promise<UserProfileItem> {
  const res = await fetch(`${API_BASE}/api/users`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ...payload,
      preferred_language: payload.preferred_language || getStoredAppLanguage(),
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to save profile: HTTP ${res.status}`);
  }
  const data = await res.json();
  return data.user;
}

export async function setUserLanguage(
  userId: string,
  language: AppLanguage
): Promise<{ user_id: string; preferred_language: AppLanguage }> {
  const res = await fetch(
    `${API_BASE}/api/users/${encodeURIComponent(userId)}/language`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ language }),
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to update language: HTTP ${res.status}`);
  }
  return res.json();
}

export async function deleteUserProfile(userId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/users/${encodeURIComponent(userId)}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to delete profile: HTTP ${res.status}`);
  }
}

export async function resetUserProfile(userId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/users/${encodeURIComponent(userId)}/reset`, {
    method: "POST",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to reset profile: HTTP ${res.status}`);
  }
}

export async function fetchDueFsrsCards(
  userId: string = DEFAULT_USER_ID,
  targetFile: string = "",
  limit: number = 30,
  courseId: string = ""
): Promise<{ due_count: number; cards: FsrsDueCardItem[] }> {
  const params = new URLSearchParams({ user_id: userId, limit: String(limit) });
  if (targetFile) {
    params.set("target_file", targetFile);
  }
  if (courseId) {
    params.set("course_id", courseId);
  }
  const res = await fetch(`${API_BASE}/api/fsrs/due?${params.toString()}`);
  if (!res.ok) {
    throw new Error(`Failed to load FSRS due cards: HTTP ${res.status}`);
  }
  const data = await res.json();
  return {
    due_count: Number(data.due_count || 0),
    cards: Array.isArray(data.cards) ? data.cards : [],
  };
}

export async function submitFsrsReview(payload: {
  user_id: string;
  concept_id: string;
  rating: 1 | 2 | 3 | 4;
  target_file?: string;
  course_id?: string;
}): Promise<FsrsReviewResponse> {
  const res = await fetch(`${API_BASE}/api/fsrs/review`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to submit FSRS review: HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchCourses(
  userId: string = DEFAULT_USER_ID,
  language: AppLanguage = getStoredAppLanguage()
): Promise<CourseWorkspaceItem[]> {
  const params = new URLSearchParams({ user_id: userId, language });
  const res = await fetch(`${API_BASE}/api/courses?${params.toString()}`);
  if (!res.ok) {
    throw new Error(`Failed to load courses: HTTP ${res.status}`);
  }
  const data = await res.json();
  return Array.isArray(data.courses) ? data.courses : [];
}

export async function fetchCourseDetails(
  courseId: string,
  userId: string = DEFAULT_USER_ID,
  language: AppLanguage = getStoredAppLanguage()
): Promise<CourseWorkspaceItem> {
  const params = new URLSearchParams({ user_id: userId, language });
  const res = await fetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}?${params.toString()}`
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to load course details: HTTP ${res.status}`);
  }
  const data = await res.json();
  return data.course;
}

export async function createCourse(payload: {
  title: string;
  description?: string;
  user_id?: string;
}): Promise<CourseWorkspaceItem> {
  const params = payload.user_id ? `?user_id=${encodeURIComponent(payload.user_id)}` : "";
  const res = await fetch(`${API_BASE}/api/courses${params}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      title: payload.title,
      description: payload.description || "",
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to create course: HTTP ${res.status}`);
  }
  const data = await res.json();
  return data.course;
}

export async function updateCourse(
  courseId: string,
  payload: { title?: string; description?: string },
  userId: string = DEFAULT_USER_ID
): Promise<CourseWorkspaceItem> {
  const res = await fetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}?user_id=${encodeURIComponent(userId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to update course: HTTP ${res.status}`);
  }
  const data = await res.json();
  return data.course;
}

export async function deleteCourse(courseId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/courses/${encodeURIComponent(courseId)}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to delete course: HTTP ${res.status}`);
  }
}

export async function fetchCourseGraph(
  courseId: string,
  userId: string = DEFAULT_USER_ID,
  chapter?: string,
  fileName: string = ""
): Promise<KnowledgeGraphData> {
  const params = new URLSearchParams({ user_id: userId });
  if (chapter) params.set("chapter", chapter);
  if (fileName) params.set("file_name", fileName);
  const res = await fetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}/graph?${params.toString()}`
  );
  if (!res.ok) {
    throw new Error(`Failed to load course knowledge graph: HTTP ${res.status}`);
  }
  const data = await res.json();
  return {
    file_name: fileName || courseId,
    nodes: Array.isArray(data.nodes) ? data.nodes : [],
    edges: Array.isArray(data.edges) ? data.edges : [],
  };
}

export async function fetchCourseSyllabus(
  courseId: string,
  userId: string = DEFAULT_USER_ID,
  polish: boolean = false
): Promise<CourseSyllabusView> {
  const params = new URLSearchParams({ user_id: userId });
  if (polish) params.set("polish", "true");
  const res = await fetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}/syllabus?${params.toString()}`
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to load course syllabus: HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchCourseMode(
  courseId: string,
  userId: string = DEFAULT_USER_ID,
  language: AppLanguage = getStoredAppLanguage()
): Promise<{ mode_state: CourseModeState; project_state: CourseProjectState }> {
  const params = new URLSearchParams({ user_id: userId, language });
  const res = await fetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}/mode?${params.toString()}`
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to load course mode: HTTP ${res.status}`);
  }
  return res.json();
}

export async function switchCourseMode(
  courseId: string,
  payload: {
    user_id?: string;
    to_mode: IngestDepthChoice;
    document_name?: string;
    section_name?: string;
  }
): Promise<{ switch_result: LosslessModeSwitchResult; mode_state: CourseModeState }> {
  const res = await fetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}/mode/switch`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: payload.user_id || DEFAULT_USER_ID,
        to_mode: payload.to_mode,
        ...(payload.document_name ? { document_name: payload.document_name } : {}),
        ...(payload.section_name ? { section_name: payload.section_name } : {}),
      }),
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to switch course mode: HTTP ${res.status}`);
  }
  return res.json();
}

export async function updateCourseDiscipline(
  courseId: string,
  payload: {
    user_id?: string;
    category: DisciplineCategory | null;
    language?: AppLanguage;
  }
): Promise<{ mode_state: CourseModeState; project_state: CourseProjectState }> {
  const res = await fetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}/discipline`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: payload.user_id || DEFAULT_USER_ID,
        category: payload.category,
        language: payload.language || getStoredAppLanguage(),
      }),
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to update course discipline: HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchCourseProject(
  courseId: string,
  userId: string = DEFAULT_USER_ID,
  language: AppLanguage = getStoredAppLanguage()
): Promise<CourseProjectState> {
  const params = new URLSearchParams({ user_id: userId, language });
  const res = await fetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}/project?${params.toString()}`
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to load course project: HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchProjectSuggestions(
  courseId: string,
  payload: {
    user_id?: string;
    refresh?: boolean;
    language?: AppLanguage;
  } = {}
): Promise<{
  suggestions: ProjectSuggestion[];
  recommend_no_project: boolean;
  recommend_no_project_reason: string;
  recommend_no_project_reason_code?: string;
  project_state: CourseProjectState;
}> {
  const res = await fetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}/project/suggestions`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: payload.user_id || DEFAULT_USER_ID,
        refresh: Boolean(payload.refresh),
        language: payload.language || getStoredAppLanguage(),
      }),
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to load project suggestions: HTTP ${res.status}`);
  }
  return res.json();
}

export async function selectCourseProject(
  courseId: string,
  payload: {
    user_id?: string;
    selection_mode: ProjectSelectionMode;
    suggestion_id?: string;
    custom_title?: string;
    custom_summary?: string;
    language?: AppLanguage;
  }
): Promise<CourseProjectState> {
  const res = await fetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}/project/select`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: payload.user_id || DEFAULT_USER_ID,
        selection_mode: payload.selection_mode,
        language: payload.language || getStoredAppLanguage(),
        ...(payload.suggestion_id ? { suggestion_id: payload.suggestion_id } : {}),
        ...(payload.custom_title !== undefined ? { custom_title: payload.custom_title } : {}),
        ...(payload.custom_summary !== undefined ? { custom_summary: payload.custom_summary } : {}),
      }),
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to select course project: HTTP ${res.status}`);
  }
  return res.json();
}

export async function toggleCourseProject(
  courseId: string,
  payload: {
    user_id?: string;
    enabled: boolean;
    language?: AppLanguage;
  }
): Promise<CourseProjectState> {
  const res = await fetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}/project/toggle`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: payload.user_id || DEFAULT_USER_ID,
        enabled: payload.enabled,
        language: payload.language || getStoredAppLanguage(),
      }),
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to toggle course project: HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchProjectStudioWorkspace(
  courseId: string,
  userId: string = DEFAULT_USER_ID,
  language: AppLanguage = getStoredAppLanguage()
): Promise<{
  workspace: ProjectStudioWorkspace | null;
  project_state?: CourseProjectState | null;
} | null> {
  const params = new URLSearchParams({
    user_id: userId,
    course_id: courseId,
    language,
  });
  const res = await fetch(
    `${API_BASE}/api/project-studio/workspaces?${params.toString()}`
  );
  if (res.status === 404) {
    return null;
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to load project studio workspace: HTTP ${res.status}`);
  }
  const data = await res.json();
  if (!data || typeof data !== "object") {
    return null;
  }
  if ("workspace" in data || "project_state" in data) {
    const projectState = (data.project_state ?? null) as CourseProjectState | null;
    const workspace = (data.workspace ?? projectState?.workspace ?? null) as ProjectStudioWorkspace | null;
    return { workspace, project_state: projectState };
  }
  if ("project_id" in data && "milestones" in data) {
    return { workspace: data as ProjectStudioWorkspace, project_state: null };
  }
  return { workspace: null, project_state: null };
}

export async function syncProjectStudioChapters(payload: {
  course_id: string;
  user_id?: string;
  chapter_name?: string;
  learned_concepts?: string[];
  language?: AppLanguage;
}): Promise<{
  workspace: ProjectStudioWorkspace | null;
  project_state?: CourseProjectState | null;
}> {
  const res = await fetch(`${API_BASE}/api/project-studio/sync`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      user_id: payload.user_id || DEFAULT_USER_ID,
      course_id: payload.course_id,
      language: payload.language || getStoredAppLanguage(),
      ...(payload.chapter_name ? { chapter_name: payload.chapter_name } : {}),
      ...(payload.learned_concepts ? { learned_concepts: payload.learned_concepts } : {}),
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to sync project studio chapters: HTTP ${res.status}`);
  }
  const data = await res.json();
  return {
    workspace: (data?.workspace ?? data?.project_state?.workspace ?? null) as ProjectStudioWorkspace | null,
    project_state: (data?.project_state ?? null) as CourseProjectState | null,
  };
}

export async function saveProjectStudioDraft(payload: {
  course_id: string;
  project_id: string;
  milestone_id: string;
  deliverable_id: string;
  draft_content: string;
  citations?: DeliverableCitation[];
  user_id?: string;
  language?: AppLanguage;
}): Promise<{
  workspace?: ProjectStudioWorkspace | null;
  deliverable?: ProjectDeliverable | null;
  updated_at_ms?: number;
}> {
  const res = await fetch(`${API_BASE}/api/project-studio/draft`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      user_id: payload.user_id || DEFAULT_USER_ID,
      course_id: payload.course_id,
      project_id: payload.project_id,
      milestone_id: payload.milestone_id,
      deliverable_id: payload.deliverable_id,
      draft_content: payload.draft_content,
      citations: payload.citations || [],
      language: payload.language || getStoredAppLanguage(),
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to save deliverable draft: HTTP ${res.status}`);
  }
  return res.json();
}

export async function submitProjectDeliverable(payload: {
  course_id: string;
  project_id: string;
  milestone_id: string;
  deliverable_id: string;
  draft_content: string;
  citations?: DeliverableCitation[];
  user_id?: string;
  language?: AppLanguage;
}): Promise<{
  workspace?: ProjectStudioWorkspace | null;
  project_state?: CourseProjectState | null;
  milestone?: ProjectMilestone | null;
  revision?: ProjectSubmissionRevision | null;
}> {
  const res = await fetch(`${API_BASE}/api/project-studio/deliverables`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      user_id: payload.user_id || DEFAULT_USER_ID,
      course_id: payload.course_id,
      project_id: payload.project_id,
      milestone_id: payload.milestone_id,
      deliverable_id: payload.deliverable_id,
      draft_content: payload.draft_content,
      citations: payload.citations || [],
      language: payload.language || getStoredAppLanguage(),
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to submit project deliverable: HTTP ${res.status}`);
  }
  return res.json();
}

export async function pinProjectBuildingBlockApi(payload: {
  course_id: string;
  project_id?: string;
  milestone_id?: string | null;
  kind: ProjectBuildingBlockKind;
  title: string;
  content: string;
  latex?: string;
  diagram_spec?: string;
  source_surface: BuildingBlockSourceSurface;
  section_ref?: string;
  page_number?: number | null;
  source_file?: string;
  user_id?: string;
  language?: AppLanguage;
}): Promise<{
  block?: ProjectBuildingBlock | null;
  workspace?: ProjectStudioWorkspace | null;
}> {
  const res = await fetch(`${API_BASE}/api/project-studio/building-blocks`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      user_id: payload.user_id || DEFAULT_USER_ID,
      course_id: payload.course_id,
      ...(payload.project_id ? { project_id: payload.project_id } : {}),
      ...(payload.milestone_id ? { milestone_id: payload.milestone_id } : {}),
      kind: payload.kind,
      title: payload.title,
      content: payload.content,
      latex: payload.latex || "",
      diagram_spec: payload.diagram_spec || "",
      source_surface: payload.source_surface,
      section_ref: payload.section_ref || "",
      page_number: payload.page_number ?? null,
      source_file: payload.source_file || "",
      language: payload.language || getStoredAppLanguage(),
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to pin project building block: HTTP ${res.status}`);
  }
  return res.json();
}

export async function deleteProjectBuildingBlockApi(
  blockId: string,
  opts: {
    course_id: string;
    project_id?: string;
    user_id?: string;
    language?: AppLanguage;
  }
): Promise<{
  deleted_block_id?: string;
  workspace?: ProjectStudioWorkspace | null;
}> {
  const params = new URLSearchParams({
    user_id: opts.user_id || DEFAULT_USER_ID,
    course_id: opts.course_id,
    language: opts.language || getStoredAppLanguage(),
  });
  if (opts.project_id) {
    params.set("project_id", opts.project_id);
  }
  const res = await fetch(
    `${API_BASE}/api/project-studio/building-blocks/${encodeURIComponent(blockId)}?${params.toString()}`,
    { method: "DELETE" }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to delete project building block: HTTP ${res.status}`);
  }
  return res.json();
}

export async function exportProjectPortfolioApi(
  courseId: string,
  projectId: string = "",
  userId: string = DEFAULT_USER_ID,
  language: AppLanguage = getStoredAppLanguage()
): Promise<{ markdown: string; filename?: string }> {
  const params = new URLSearchParams({
    user_id: userId,
    course_id: courseId,
    language,
  });
  if (projectId) {
    params.set("project_id", projectId);
  }
  const res = await fetch(
    `${API_BASE}/api/project-studio/export?${params.toString()}`
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to export project portfolio: HTTP ${res.status}`);
  }
  const contentType = (res.headers.get("content-type") || "").toLowerCase();
  if (contentType.includes("text/markdown") || contentType.includes("text/plain")) {
    const markdown = await res.text();
    const disp = res.headers.get("content-disposition") || "";
    const match = disp.match(/filename="?([^";]+)"?/i);
    return { markdown, filename: match?.[1] };
  }
  const data = await res.json();
  return {
    markdown: typeof data?.markdown === "string" ? data.markdown : "",
    filename: typeof data?.filename === "string" ? data.filename : undefined,
  };
}

export async function fetchLLMSettings(): Promise<LLMSettingsState> {
  const res = await fetch(`${API_BASE}/api/settings/llm`);
  if (!res.ok) {
    throw new Error(`Failed to fetch LLM settings: HTTP ${res.status}`);
  }
  return res.json();
}

export async function updateLLMSettings(payload: {
  active_provider?: string;
  active_model?: string;
  split_roles_enabled?: boolean;
  ingestion_provider?: string;
  ingestion_model?: string;
  vision_fallback_enabled?: boolean;
  per_key_rpm?: number | null;
  per_key_rpm_provider?: string;
  max_parallel_workers?: number | null;
}): Promise<LLMSettingsState> {
  const res = await fetch(`${API_BASE}/api/settings/llm`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to update LLM settings: HTTP ${res.status}`);
  }
  return res.json();
}

export async function addProviderKeys(payload: {
  provider: string;
  api_keys: string;
  label?: string;
}): Promise<{ added_count: number; state: LLMSettingsState }> {
  const res = await fetch(`${API_BASE}/api/settings/llm/keys`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to add API keys: HTTP ${res.status}`);
  }
  return res.json();
}

export async function patchProviderKey(
  provider: string,
  keyId: string,
  payload: { enabled?: boolean; reset_health?: boolean }
): Promise<{ state: LLMSettingsState }> {
  const res = await fetch(
    `${API_BASE}/api/settings/llm/keys/${encodeURIComponent(provider)}/${encodeURIComponent(keyId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to update API key: HTTP ${res.status}`);
  }
  return res.json();
}

export async function deleteProviderKey(
  provider: string,
  keyId: string
): Promise<{ state: LLMSettingsState }> {
  const res = await fetch(
    `${API_BASE}/api/settings/llm/keys/${encodeURIComponent(provider)}/${encodeURIComponent(keyId)}`,
    { method: "DELETE" }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to delete API key: HTTP ${res.status}`);
  }
  return res.json();
}

export async function testLLMConnection(payload: {
  provider?: string;
  model?: string;
  raw_api_key?: string;
  key_id?: string;
}): Promise<LLMTestResult> {
  const res = await fetch(`${API_BASE}/api/settings/llm/test`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Connection test failed: HTTP ${res.status}`);
  }
  return res.json();
}
