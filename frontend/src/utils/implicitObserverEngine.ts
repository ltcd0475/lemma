import {
  IMPLICIT_OBSERVER_DEFAULTS,
  IMPLICIT_SIGNAL_KINDS,
} from "../types/telemetry.ts";
import type {
  ImplicitObservationPayload,
  ImplicitSignalKind,
  ReaderMode,
  TelemetrySignalPayload,
  WorkspaceTelemetrySnapshot,
} from "../types/telemetry.ts";
import { truncateTelemetryText } from "./workspaceTelemetry.ts";

export interface ImplicitObserverConfig {
  quizHesitationMinFlips: number;
  quizTotalChangesMin: number;
  difficultPageDwellSeconds: number;
  perFingerprintCooldownMs: number;
  globalCooldownMs: number;
  maxObservationsPerSession: number;
}

export const DEFAULT_IMPLICIT_OBSERVER_CONFIG: ImplicitObserverConfig = {
  quizHesitationMinFlips: IMPLICIT_OBSERVER_DEFAULTS.QUIZ_HESITATION_MIN_FLIPS,
  quizTotalChangesMin: 3,
  difficultPageDwellSeconds:
    IMPLICIT_OBSERVER_DEFAULTS.DIFFICULT_PAGE_DWELL_SECONDS,
  perFingerprintCooldownMs:
    IMPLICIT_OBSERVER_DEFAULTS.PER_FINGERPRINT_COOLDOWN_MS,
  globalCooldownMs: IMPLICIT_OBSERVER_DEFAULTS.GLOBAL_SESSION_COOLDOWN_MS,
  maxObservationsPerSession: 6,
};

export interface ImplicitObserverState {
  activeObservation: ImplicitObservationPayload | null;
  lastGlobalEmittedAtMs: number | null;
  fingerprintCooldownUntilMs: Record<string, number>;
  totalEmittedCount: number;
  sequence: number;
}

export function createImplicitObserverState(): ImplicitObserverState {
  return {
    activeObservation: null,
    lastGlobalEmittedAtMs: null,
    fingerprintCooldownUntilMs: {},
    totalEmittedCount: 0,
    sequence: 0,
  };
}

export interface ImplicitObserverContext {
  userId: string;
  language: "vi" | "en";
  isThinking: boolean;
  isLessonStreaming: boolean;
  ambientCopilotEnabled: boolean;
  workspaceTelemetry?: WorkspaceTelemetrySnapshot | null;
}

export type ImplicitSignalCandidate =
  | {
      kind: typeof IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION;
      documentName: string;
      sectionName?: string;
      questionIdx: number;
      questionText?: string;
      conceptId?: string;
      questionFlips: number;
      totalChanges: number;
    }
  | {
      kind: typeof IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK;
      nodeId: string;
      nodeLabel?: string;
      hasMisconception: boolean;
      misconceptionDetail?: string;
    }
  | {
      kind: typeof IMPLICIT_SIGNAL_KINDS.DIFFICULT_PAGE_DWELL;
      documentName: string;
      mode: ReaderMode;
      pageNumber: number;
      sectionName?: string;
      dwellSeconds: number;
      isOpen: boolean;
      isVisible: boolean;
      isEligible: boolean;
    };

export type ImplicitRejectionReason =
  | "emitted"
  | "threshold_not_met"
  | "suppressed_busy_or_disabled"
  | "session_cap_reached"
  | "duplicate_active"
  | "global_cooldown"
  | "fingerprint_cooldown";

export interface ImplicitEvaluationResult {
  state: ImplicitObserverState;
  emitted: boolean;
  reason: ImplicitRejectionReason;
  signal: TelemetrySignalPayload | null;
  observation: ImplicitObservationPayload | null;
}

const VALID_IMPLICIT_SIGNAL_KINDS = new Set<string>(
  Object.values(IMPLICIT_SIGNAL_KINDS)
);

function isNonEmptyString(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}

export function resolveCandidateIdentity(
  candidate: ImplicitSignalCandidate
): {
  kind: ImplicitSignalKind;
  fingerprint: string;
  targetId: string;
  metrics: Record<string, unknown>;
} {
  if (candidate.kind === IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION) {
    const doc = candidate.documentName || "doc";
    const qIdx = Number.isFinite(candidate.questionIdx)
      ? Math.max(0, Math.trunc(candidate.questionIdx))
      : 0;
    const qFlips = Number.isFinite(candidate.questionFlips)
      ? Math.max(0, Math.trunc(candidate.questionFlips))
      : 0;
    const totalChanges = Number.isFinite(candidate.totalChanges)
      ? Math.max(0, Math.trunc(candidate.totalChanges))
      : 0;
    return {
      kind: IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION,
      fingerprint: `quiz_answer_hesitation:${doc}:${qIdx}`,
      targetId: candidate.conceptId || `question_${qIdx}`,
      metrics: {
        question_idx: qIdx,
        concept_id: candidate.conceptId || "",
        option_flips: qFlips,
        flips: qFlips,
        question_flips: qFlips,
        total_changes: totalChanges,
        is_graded: false,
      },
    };
  }

  if (candidate.kind === IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK) {
    const nodeId = candidate.nodeId.trim();
    return {
      kind: IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK,
      fingerprint: `misconception_node_click:${nodeId}`,
      targetId: nodeId,
      metrics: {
        node_id: nodeId,
        node_label: candidate.nodeLabel || nodeId,
        has_misconception: candidate.hasMisconception,
        misconception_detail: candidate.misconceptionDetail || "",
      },
    };
  }

  const doc = candidate.documentName || "doc";
  const pageNumber = Number.isFinite(candidate.pageNumber)
    ? Math.max(0, Math.trunc(candidate.pageNumber))
    : 1;
  const dwellSeconds = Number.isFinite(candidate.dwellSeconds)
    ? Math.max(0, Math.round(candidate.dwellSeconds))
    : 0;
  const pageOrSection =
    candidate.mode === "markdown"
      ? candidate.sectionName || String(pageNumber)
      : String(pageNumber);
  return {
    kind: IMPLICIT_SIGNAL_KINDS.DIFFICULT_PAGE_DWELL,
    fingerprint: `difficult_page_dwell:${doc}:${pageOrSection}`,
    targetId: pageOrSection,
    metrics: {
      mode: candidate.mode,
      page_number: pageNumber,
      section: candidate.sectionName || "",
      dwell_seconds: dwellSeconds,
    },
  };
}

export function meetsSignalThreshold(
  candidate: ImplicitSignalCandidate,
  config: ImplicitObserverConfig = DEFAULT_IMPLICIT_OBSERVER_CONFIG
): boolean {
  if (candidate.kind === IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION) {
    if (
      !Number.isFinite(candidate.questionIdx) ||
      candidate.questionIdx < 0 ||
      !Number.isFinite(candidate.questionFlips) ||
      !Number.isFinite(candidate.totalChanges)
    ) {
      return false;
    }
    return (
      candidate.questionFlips >= config.quizHesitationMinFlips ||
      candidate.totalChanges >= config.quizTotalChangesMin
    );
  }
  if (candidate.kind === IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK) {
    return (
      candidate.hasMisconception === true &&
      typeof candidate.nodeId === "string" &&
      candidate.nodeId.trim().length > 0
    );
  }
  return (
    candidate.isOpen === true &&
    candidate.isVisible === true &&
    candidate.isEligible === true &&
    (candidate.mode === "pdf" || candidate.mode === "markdown") &&
    Number.isFinite(candidate.pageNumber) &&
    candidate.pageNumber >= 0 &&
    Number.isFinite(candidate.dwellSeconds) &&
    candidate.dwellSeconds >= config.difficultPageDwellSeconds
  );
}

export function canEmitImplicitSignal(
  state: ImplicitObserverState,
  fingerprint: string,
  nowMs: number,
  ctx: Pick<
    ImplicitObserverContext,
    "isThinking" | "isLessonStreaming" | "ambientCopilotEnabled"
  >,
  config: ImplicitObserverConfig = DEFAULT_IMPLICIT_OBSERVER_CONFIG
): { allowed: boolean; reason: ImplicitRejectionReason } {
  if (!ctx.ambientCopilotEnabled || ctx.isThinking || ctx.isLessonStreaming) {
    return { allowed: false, reason: "suppressed_busy_or_disabled" };
  }
  if (state.totalEmittedCount >= config.maxObservationsPerSession) {
    return { allowed: false, reason: "session_cap_reached" };
  }
  if (
    state.activeObservation &&
    state.activeObservation.fingerprint === fingerprint
  ) {
    return { allowed: false, reason: "duplicate_active" };
  }
  if (
    state.lastGlobalEmittedAtMs !== null &&
    nowMs - state.lastGlobalEmittedAtMs < config.globalCooldownMs
  ) {
    return { allowed: false, reason: "global_cooldown" };
  }
  const fpCooldownUntil = state.fingerprintCooldownUntilMs[fingerprint] ?? 0;
  if (fpCooldownUntil > nowMs) {
    return { allowed: false, reason: "fingerprint_cooldown" };
  }
  return { allowed: true, reason: "emitted" };
}

export function buildLocalImplicitObservation(
  candidate: ImplicitSignalCandidate,
  fingerprint: string,
  targetId: string,
  observationId: string,
  cooldownUntilMs: number,
  language: "vi" | "en"
): ImplicitObservationPayload {
  const isVi = language === "vi";

  if (candidate.kind === IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION) {
    const safeQIdx = Number.isFinite(candidate.questionIdx)
      ? Math.max(0, Math.trunc(candidate.questionIdx))
      : 0;
    const safeFlips = Number.isFinite(candidate.questionFlips)
      ? Math.max(0, Math.trunc(candidate.questionFlips))
      : 0;
    const qNumber = Math.max(1, safeQIdx + 1);
    const questionSnippet = truncateTelemetryText(
      (candidate.questionText || "").trim(),
      120
    );
    return {
      observation_id: observationId,
      kind: candidate.kind,
      fingerprint,
      target_id: targetId,
      title: isVi
        ? `Phân vân ở câu ${qNumber}?`
        : `Unsure on Question ${qNumber}?`,
      message: isVi
        ? `Bạn đã đổi lựa chọn ${safeFlips} lần. Muốn Lemma gợi ý cách loại trừ đáp án sai không?`
        : `You switched choices ${safeFlips} times. Want Lemma to walk through eliminating the distractors?`,
      suggested_prompt: isVi
        ? `Mình đang phân vân ở câu trắc nghiệm số ${qNumber}${questionSnippet ? ` ("${questionSnippet}")` : ""}. Hãy gợi ý từng bước cách tư duy loại trừ mà đừng lộ ngay đáp án nhé.`
        : `I am hesitating on quiz question #${qNumber}${questionSnippet ? ` ("${questionSnippet}")` : ""}. Please give me a step-by-step elimination hint without spoiling the final answer.`,
      cooldown_until_ms: cooldownUntilMs,
    };
  }

  if (candidate.kind === IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK) {
    const label = (candidate.nodeLabel || candidate.nodeId).trim();
    const detail = (candidate.misconceptionDetail || "").trim();
    const shortDetail = truncateTelemetryText(detail, 110);
    return {
      observation_id: observationId,
      kind: candidate.kind,
      fingerprint,
      target_id: targetId,
      title: isVi
        ? `Điểm từng nhầm lẫn: ${label}`
        : `Prior misconception: ${label}`,
      message: isVi
        ? shortDetail
          ? `Khái niệm này từng có ghi chú nhầm lẫn (${shortDetail}). Muốn ôn nhanh lại phần cốt lõi không?`
          : `Khái niệm "${label}" từng có hiểu lầm trước đây. Muốn Lemma rà lại cùng bạn không?`
        : shortDetail
          ? `This concept has a logged misconception (${shortDetail}). Want a quick clarification?`
          : `You clicked "${label}", which had a past misconception. Want Lemma to clarify the core pitfall?`,
      suggested_prompt: isVi
        ? `Mình vừa bấm vào khái niệm "${label}" trên đồ thị (từng có hiểu nhầm${detail ? `: ${detail}` : ""}). Hãy giải thích ngắn gọn điểm dễ sai nhất và cách phân biệt đúng nhé.`
        : `I just selected "${label}" on the knowledge graph (flagged with a past misconception${detail ? `: ${detail}` : ""}). Can you clarify the key pitfall and how to avoid it?`,
      cooldown_until_ms: cooldownUntilMs,
    };
  }

  const safePage = Number.isFinite(candidate.pageNumber)
    ? Math.max(0, Math.trunc(candidate.pageNumber))
    : 1;
  const pageLabel =
    candidate.mode === "markdown"
      ? candidate.sectionName || `${safePage}`
      : isVi
        ? `trang ${safePage}`
        : `page ${safePage}`;
  return {
    observation_id: observationId,
    kind: candidate.kind,
    fingerprint,
    target_id: targetId,
    title: isVi
      ? `Đang dừng lâu ở ${pageLabel}`
      : `Spending extra time on ${pageLabel}`,
    message: isVi
      ? `Thấy bạn đọc kỹ ${pageLabel} khá lâu. Muốn Lemma tóm tắt ý cốt lõi hoặc giải thích đoạn này không?`
      : `Looks like ${pageLabel} takes a bit of thought. Want Lemma to break down the core idea here?`,
    suggested_prompt: isVi
      ? `Mình đang dừng khá lâu ở ${pageLabel} của tài liệu "${candidate.documentName || "hiện tại"}". Hãy tóm tắt trực quan ý cốt lõi và chỉ ra điều cần chú ý nhất ở đây nhé.`
      : `I've been dwelling on ${pageLabel} of "${candidate.documentName || "the current document"}". Please break down the core intuition and key takeaway here.`,
    cooldown_until_ms: cooldownUntilMs,
  };
}

export function evaluateImplicitSignal(
  state: ImplicitObserverState,
  candidate: ImplicitSignalCandidate,
  nowMs: number,
  ctx: ImplicitObserverContext,
  config: ImplicitObserverConfig = DEFAULT_IMPLICIT_OBSERVER_CONFIG
): ImplicitEvaluationResult {
  if (!meetsSignalThreshold(candidate, config)) {
    return {
      state,
      emitted: false,
      reason: "threshold_not_met",
      signal: null,
      observation: null,
    };
  }

  const identity = resolveCandidateIdentity(candidate);
  const gate = canEmitImplicitSignal(
    state,
    identity.fingerprint,
    nowMs,
    ctx,
    config
  );
  if (!gate.allowed) {
    return {
      state,
      emitted: false,
      reason: gate.reason,
      signal: null,
      observation: null,
    };
  }

  const nextSeq = state.sequence + 1;
  const cooldownUntilMs = nowMs + config.perFingerprintCooldownMs;
  const observationId = `obs_local_${nowMs}_${nextSeq}`;

  const signal: TelemetrySignalPayload = {
    user_id: ctx.userId || "guest_01",
    kind: identity.kind,
    fingerprint: identity.fingerprint,
    target_id: identity.targetId,
    metrics: identity.metrics,
    ...(ctx.workspaceTelemetry
      ? { workspace_telemetry: ctx.workspaceTelemetry }
      : {}),
  };

  const observation = buildLocalImplicitObservation(
    candidate,
    identity.fingerprint,
    identity.targetId,
    observationId,
    cooldownUntilMs,
    ctx.language
  );

  const nextState: ImplicitObserverState = {
    activeObservation: observation,
    lastGlobalEmittedAtMs: nowMs,
    fingerprintCooldownUntilMs: {
      ...state.fingerprintCooldownUntilMs,
      [identity.fingerprint]: cooldownUntilMs,
    },
    totalEmittedCount: state.totalEmittedCount + 1,
    sequence: nextSeq,
  };

  return {
    state: nextState,
    emitted: true,
    reason: "emitted",
    signal,
    observation,
  };
}

export function receiveRemoteObservation(
  state: ImplicitObserverState,
  observation: ImplicitObservationPayload,
  nowMs: number,
  ctx: Pick<
    ImplicitObserverContext,
    "isThinking" | "isLessonStreaming" | "ambientCopilotEnabled"
  >,
  config: ImplicitObserverConfig = DEFAULT_IMPLICIT_OBSERVER_CONFIG
): { state: ImplicitObserverState; applied: boolean; reason: string } {
  if (!observation || typeof observation !== "object" || Array.isArray(observation)) {
    return { state, applied: false, reason: "invalid_payload" };
  }
  const raw = observation as unknown as Record<string, unknown>;
  if (
    !isNonEmptyString(raw.observation_id) ||
    !isNonEmptyString(raw.kind) ||
    !VALID_IMPLICIT_SIGNAL_KINDS.has(raw.kind.trim()) ||
    (!isNonEmptyString(raw.target_id) && !isNonEmptyString(raw.fingerprint)) ||
    !isNonEmptyString(raw.title) ||
    !isNonEmptyString(raw.message)
  ) {
    return { state, applied: false, reason: "invalid_payload" };
  }

  if (!ctx.ambientCopilotEnabled || ctx.isThinking || ctx.isLessonStreaming) {
    return { state, applied: false, reason: "suppressed_busy_or_disabled" };
  }

  const kind = raw.kind.trim() as ImplicitSignalKind;
  const targetId = isNonEmptyString(raw.target_id)
    ? raw.target_id.trim()
    : (raw.fingerprint as string).trim();
  const fp = isNonEmptyString(raw.fingerprint)
    ? raw.fingerprint.trim()
    : `${kind}:${targetId}`;
  const normalizedObs: ImplicitObservationPayload = {
    ...observation,
    observation_id: raw.observation_id.trim(),
    kind,
    target_id: targetId,
    fingerprint: fp,
    title: raw.title.trim(),
    message: raw.message.trim(),
    suggested_prompt:
      typeof raw.suggested_prompt === "string" ? raw.suggested_prompt : "",
    cooldown_until_ms:
      typeof raw.cooldown_until_ms === "number" &&
      Number.isFinite(raw.cooldown_until_ms)
        ? raw.cooldown_until_ms
        : 0,
  };

  // Upgrade currently visible local fallback observation for the same fingerprint in-place
  if (state.activeObservation && state.activeObservation.fingerprint === fp) {
    if (state.activeObservation.observation_id === normalizedObs.observation_id) {
      return { state, applied: false, reason: "duplicate_active" };
    }
    return {
      state: {
        ...state,
        activeObservation: normalizedObs,
        fingerprintCooldownUntilMs: {
          ...state.fingerprintCooldownUntilMs,
          [fp]: Math.max(
            state.fingerprintCooldownUntilMs[fp] ?? 0,
            normalizedObs.cooldown_until_ms || 0,
            nowMs + config.perFingerprintCooldownMs
          ),
        },
      },
      applied: true,
      reason: "upgraded_active_observation",
    };
  }

  if (state.totalEmittedCount >= config.maxObservationsPerSession) {
    return { state, applied: false, reason: "session_cap_reached" };
  }

  const fpCooldownUntil = state.fingerprintCooldownUntilMs[fp] ?? 0;
  if (fpCooldownUntil > nowMs) {
    return { state, applied: false, reason: "fingerprint_cooldown" };
  }

  if (
    state.lastGlobalEmittedAtMs !== null &&
    nowMs - state.lastGlobalEmittedAtMs < config.globalCooldownMs
  ) {
    return { state, applied: false, reason: "global_cooldown" };
  }

  const nextCooldown = Math.max(
    normalizedObs.cooldown_until_ms || 0,
    nowMs + config.perFingerprintCooldownMs
  );

  return {
    state: {
      ...state,
      activeObservation: normalizedObs,
      lastGlobalEmittedAtMs: nowMs,
      fingerprintCooldownUntilMs: {
        ...state.fingerprintCooldownUntilMs,
        [fp]: nextCooldown,
      },
      totalEmittedCount: state.totalEmittedCount + 1,
    },
    applied: true,
    reason: "applied_remote",
  };
}

export function dismissImplicitObservation(
  state: ImplicitObserverState
): ImplicitObserverState {
  if (!state.activeObservation) return state;
  return {
    ...state,
    activeObservation: null,
  };
}

export function acceptImplicitObservation(state: ImplicitObserverState): {
  state: ImplicitObserverState;
  accepted: ImplicitObservationPayload | null;
} {
  return {
    state: state.activeObservation
      ? { ...state, activeObservation: null }
      : state,
    accepted: state.activeObservation,
  };
}
