import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { IMPLICIT_SIGNAL_KINDS } from "../types/telemetry.ts";
import type {
  ImplicitObservationPayload,
  LiveWorkspaceTelemetry,
  ReaderMode,
  TelemetrySignalPayload,
} from "../types";
import {
  acceptImplicitObservation,
  createImplicitObserverState,
  DEFAULT_IMPLICIT_OBSERVER_CONFIG,
  dismissImplicitObservation,
  evaluateImplicitSignal,
  receiveRemoteObservation,
  type ImplicitObserverConfig,
  type ImplicitObserverState,
  type ImplicitSignalCandidate,
} from "../utils/implicitObserverEngine";

export interface UseImplicitObserverParams {
  userId: string;
  language: "vi" | "en";
  isThinking: boolean;
  isLessonStreaming: boolean;
  ambientCopilotEnabled: boolean;
  getTelemetrySnapshot: () => LiveWorkspaceTelemetry;
  sendTelemetrySignal?: (payload: TelemetrySignalPayload) => void;
  subscribeImplicitObservation?: (
    handler: (obs: ImplicitObservationPayload) => void
  ) => () => void;
  onAcceptPrompt?: (prompt: string, obs: ImplicitObservationPayload) => void;
  config?: Partial<ImplicitObserverConfig>;
}

export interface QuizHesitationReport {
  documentName: string;
  sectionName?: string;
  questionIdx: number;
  questionText?: string;
  conceptId?: string;
  questionFlips: number;
  totalChanges: number;
}

export interface MisconceptionNodeClickReport {
  nodeId: string;
  nodeLabel?: string;
  hasMisconception: boolean;
  misconceptionDetail?: string;
}

export interface PageDwellReport {
  documentName: string;
  mode: ReaderMode;
  pageNumber: number;
  sectionName?: string;
  dwellSeconds: number;
  isOpen: boolean;
  isVisible: boolean;
  isEligible: boolean;
}

export interface UseImplicitObserverResult {
  activeObservation: ImplicitObservationPayload | null;
  reportQuizHesitation: (report: QuizHesitationReport) => boolean;
  reportMisconceptionNodeClick: (report: MisconceptionNodeClickReport) => boolean;
  reportPageDwell: (report: PageDwellReport) => boolean;
  dismissObservation: () => void;
  acceptObservation: () => void;
}

export function useImplicitObserver(
  params: UseImplicitObserverParams
): UseImplicitObserverResult {
  const resolvedConfig = useMemo<ImplicitObserverConfig>(
    () => ({
      ...DEFAULT_IMPLICIT_OBSERVER_CONFIG,
      ...(params.config || {}),
    }),
    [params.config]
  );

  const [observerState, setObserverState] = useState<ImplicitObserverState>(
    createImplicitObserverState
  );
  const stateRef = useRef<ImplicitObserverState>(observerState);
  const latestParamsRef = useRef(params);
  const configRef = useRef(resolvedConfig);

  useEffect(() => {
    stateRef.current = observerState;
    latestParamsRef.current = params;
    configRef.current = resolvedConfig;
  });

  useEffect(() => {
    if (!params.ambientCopilotEnabled && stateRef.current.activeObservation) {
      const next = dismissImplicitObservation(stateRef.current);
      stateRef.current = next;
      setObserverState(next);
    }
  }, [params.ambientCopilotEnabled]);

  useEffect(() => {
    const subscribe = params.subscribeImplicitObservation;
    if (!subscribe) return;
    return subscribe((obs) => {
      const p = latestParamsRef.current;
      const result = receiveRemoteObservation(
        stateRef.current,
        obs,
        Date.now(),
        {
          isThinking: p.isThinking,
          isLessonStreaming: p.isLessonStreaming,
          ambientCopilotEnabled: p.ambientCopilotEnabled,
        },
        configRef.current
      );
      if (result.applied) {
        stateRef.current = result.state;
        setObserverState(result.state);
      }
    });
  }, [params.subscribeImplicitObservation]);

  const processCandidate = useCallback(
    (candidate: ImplicitSignalCandidate): boolean => {
      const p = latestParamsRef.current;
      const result = evaluateImplicitSignal(
        stateRef.current,
        candidate,
        Date.now(),
        {
          userId: p.userId,
          language: p.language,
          isThinking: p.isThinking,
          isLessonStreaming: p.isLessonStreaming,
          ambientCopilotEnabled: p.ambientCopilotEnabled,
          workspaceTelemetry: p.getTelemetrySnapshot(),
        },
        configRef.current
      );
      if (!result.emitted || !result.signal) {
        return false;
      }
      stateRef.current = result.state;
      setObserverState(result.state);
      p.sendTelemetrySignal?.(result.signal);
      return true;
    },
    []
  );

  const reportQuizHesitation = useCallback(
    (report: QuizHesitationReport) =>
      processCandidate({
        kind: IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION,
        documentName: report.documentName,
        sectionName: report.sectionName,
        questionIdx: report.questionIdx,
        questionText: report.questionText,
        conceptId: report.conceptId,
        questionFlips: report.questionFlips,
        totalChanges: report.totalChanges,
      }),
    [processCandidate]
  );

  const reportMisconceptionNodeClick = useCallback(
    (report: MisconceptionNodeClickReport) =>
      processCandidate({
        kind: IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK,
        nodeId: report.nodeId,
        nodeLabel: report.nodeLabel,
        hasMisconception: report.hasMisconception,
        misconceptionDetail: report.misconceptionDetail,
      }),
    [processCandidate]
  );

  const reportPageDwell = useCallback(
    (report: PageDwellReport) =>
      processCandidate({
        kind: IMPLICIT_SIGNAL_KINDS.DIFFICULT_PAGE_DWELL,
        documentName: report.documentName,
        mode: report.mode,
        pageNumber: report.pageNumber,
        sectionName: report.sectionName,
        dwellSeconds: report.dwellSeconds,
        isOpen: report.isOpen,
        isVisible: report.isVisible,
        isEligible: report.isEligible,
      }),
    [processCandidate]
  );

  const dismissObservation = useCallback(() => {
    const next = dismissImplicitObservation(stateRef.current);
    stateRef.current = next;
    setObserverState(next);
  }, []);

  const acceptObservation = useCallback(() => {
    const { state: next, accepted } = acceptImplicitObservation(stateRef.current);
    stateRef.current = next;
    setObserverState(next);
    if (accepted) {
      latestParamsRef.current.onAcceptPrompt?.(
        accepted.suggested_prompt,
        accepted
      );
    }
  }, []);

  return {
    activeObservation: observerState.activeObservation,
    reportQuizHesitation,
    reportMisconceptionNodeClick,
    reportPageDwell,
    dismissObservation,
    acceptObservation,
  };
}
