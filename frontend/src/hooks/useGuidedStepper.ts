import { useCallback, useEffect, useRef, useState } from "react";
import type {
  BoardActionItem,
  BoardStateData,
  PlayheadCommitPayload,
  StageDirectivePayload,
  StageMode,
} from "../types";
import { applyBoardActionsClient, createInitialBoardState } from "../utils/boardState";

export type StepperFreezeReason = "input" | "hover" | "manual";

export type StepperGateKind = "none" | "open_board" | "next_board_step" | "continue_theory";

type QueuedStep =
  | {
      kind: "prose";
      id: string;
      fullText: string;
      revealedLen: number;
      isBoardSessionCard?: boolean;
      stageCued?: boolean;
    }
  | {
      kind: "board";
      id: string;
      targetId: string;
      action: BoardActionItem;
      inBoardBlock?: boolean;
      liveNarration: string;
      revealedNarrationLen: number;
      cardApplied: boolean;
      ttsTriggered?: boolean;
    }
  | { kind: "stage"; id: string; stage: StageDirectivePayload };

export interface GuidedStepperCallbacks {
  onApplyBoardState: (board: BoardStateData) => void;
  onHighlightBoardItem: (itemId: string, inBoardBlock?: boolean) => void;
  onRevealProseDelta: (chunk: string, fullCommittedText: string) => void;
  onStageCue: (mode: StageMode, pinTakeaway?: string) => void;
  onSpeakBoardStep?: (text: string, itemId: string, onDone: () => void) => boolean;
  onCancelSpeech?: () => void;
  onSettled?: () => void;
}

const QUICK_BOARD_OPS = new Set(["new_sheet", "emphasize", "strike_out"]);

function isSubstantiveBoardStep(
  step: QueuedStep | undefined
): step is Extract<QueuedStep, { kind: "board" }> {
  return Boolean(step && step.kind === "board" && !QUICK_BOARD_OPS.has(step.action.op));
}

function isSubstantiveProseStep(
  step: QueuedStep | undefined
): step is Extract<QueuedStep, { kind: "prose" }> {
  return Boolean(
    step && step.kind === "prose" && !step.isBoardSessionCard && step.fullText.trim().length >= 16
  );
}

function findNextSubstantiveIdx(queue: QueuedStep[], fromIdx: number): number {
  for (let i = Math.max(0, fromIdx); i < queue.length; i += 1) {
    if (isSubstantiveBoardStep(queue[i]) || isSubstantiveProseStep(queue[i])) {
      return i;
    }
  }
  return -1;
}

function measureBoardCluster(
  queue: QueuedStep[],
  boardIdx: number
): { position: number; total: number; title: string; nextTitle: string } {
  let start = boardIdx;
  while (start > 0 && !isSubstantiveProseStep(queue[start - 1])) {
    start -= 1;
  }
  let end = boardIdx + 1;
  while (end < queue.length && !isSubstantiveProseStep(queue[end])) {
    end += 1;
  }
  const cluster = queue.slice(start, end).filter(isSubstantiveBoardStep);
  const currentStep = queue[boardIdx];
  const pos = isSubstantiveBoardStep(currentStep) ? Math.max(0, cluster.indexOf(currentStep)) + 1 : 1;
  let title = "";
  for (let i = start; i < end; i += 1) {
    const it = queue[i];
    if (it.kind === "stage" && it.stage.pin_takeaway) {
      title = it.stage.pin_takeaway;
      break;
    }
    if (isSubstantiveBoardStep(it)) {
      title = it.action.title || it.action.note || it.action.pointer_label || "";
      if (title) break;
    }
  }
  const nextBoard = queue.slice(boardIdx + 1, end).find(isSubstantiveBoardStep);
  const nextTitle = nextBoard
    ? nextBoard.action.title || nextBoard.action.note || nextBoard.action.pointer_label || ""
    : "";
  return {
    position: pos,
    total: Math.max(1, cluster.length),
    title,
    nextTitle,
  };
}

function computeBoardDwellMs(action: BoardActionItem): number {
  if (QUICK_BOARD_OPS.has(action.op)) return 650;
  const narrLen = (action.narration || action.note || action.title || "").trim().length;
  return Math.min(3400, Math.max(1800, 1200 + narrLen * 20));
}

function summarizeBoardStep(action: BoardActionItem, liveNarration?: string): string {
  const title = action.title || action.label || action.note || action.latex || action.op;
  const narr = (liveNarration || action.narration || "").trim();
  const suffix = narr ? ` — ${narr}` : "";
  return `[${action.op}] ${String(title).slice(0, 70)}${suffix.slice(0, 80)}`.trim();
}

function boardHasInteractiveTask(board: BoardStateData): boolean {
  const active =
    board.sheets.find((s) => s.sheet_id === board.active_sheet_id) || board.sheets[0];
  if (!active) return false;
  return active.items.some(
    (it) =>
      (it.op === "fill_blank" && !it.filled_correct) ||
      (it.op === "plot_math" && Boolean(it.slider))
  );
}

function cloneWithUpdatedNarration(
  board: BoardStateData,
  targetId: string,
  narrationText: string
): BoardStateData {
  if (!targetId) return board;
  const activeId = board.active_sheet_id;
  return {
    ...board,
    sheets: board.sheets.map((sh) => {
      if (activeId && sh.sheet_id !== activeId && !sh.items.some((it) => it.id === targetId)) {
        return sh;
      }
      let touched = false;
      const nextItems = sh.items.map((it) => {
        if (it.id === targetId) {
          touched = true;
          return { ...it, narration: narrationText };
        }
        return it;
      });
      return touched ? { ...sh, items: nextItems } : sh;
    }),
  };
}

export interface GuidedStepperState {
  isActive: boolean;
  isPlaying: boolean;
  autoPlay: boolean;
  isActivelyTyping: boolean;
  isStreamComplete: boolean;
  gateKind: StepperGateKind;
  gateNextStepIndex: number;
  gateTotalClusterSteps: number;
  gateBoardTitle: string;
  isFrozenByInput: boolean;
  isFrozenByHover: boolean;
  speed: 1 | 1.5;
  currentStepIndex: number;
  totalSteps: number;
  hasUnrevealedSteps: boolean;
  activeStepLabel: string;
}

export function useGuidedStepper(callbacks: GuidedStepperCallbacks) {
  const cbRef = useRef(callbacks);
  useEffect(() => {
    cbRef.current = callbacks;
  }, [callbacks]);

  const baseBoardRef = useRef<BoardStateData>(createInitialBoardState());
  const visibleBoardRef = useRef<BoardStateData>(createInitialBoardState());
  const defaultSheetTitleRef = useRef<string>("Sheet 1");
  const queueRef = useRef<QueuedStep[]>([]);
  const cursorRef = useRef<number>(0);
  const appliedUpToRef = useRef<number>(-1);
  const committedTextRef = useRef<string>("");
  const streamDoneRef = useRef<boolean>(true);
  const hasPendingCheckpointRef = useRef<boolean>(false);
  const inBoardBlockRef = useRef<boolean>(false);
  const waitedTailOnceRef = useRef<Record<string, boolean>>({});
  const freezeReasonsRef = useRef<Set<StepperFreezeReason>>(new Set());
  const autoPlayRef = useRef<boolean>(false);
  const gateKindRef = useRef<StepperGateKind>("none");
  const gateBoardTitleRef = useRef<string>("");
  const gateTargetIdxRef = useRef<number>(-1);
  const speedRef = useRef<1 | 1.5>(1);
  const stepSeqRef = useRef<number>(0);
  const timerRef = useRef<number | null>(null);
  const fallbackTimerRef = useRef<number | null>(null);
  const playbackGenRef = useRef<number>(0);

  const [uiState, setUiState] = useState<GuidedStepperState>({
    isActive: false,
    isPlaying: false,
    autoPlay: false,
    isActivelyTyping: false,
    isStreamComplete: true,
    gateKind: "none",
    gateNextStepIndex: 0,
    gateTotalClusterSteps: 0,
    gateBoardTitle: "",
    isFrozenByInput: false,
    isFrozenByHover: false,
    speed: 1,
    currentStepIndex: 0,
    totalSteps: 0,
    hasUnrevealedSteps: false,
    activeStepLabel: "",
  });

  const clearScheduledTick = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    if (fallbackTimerRef.current !== null) {
      window.clearTimeout(fallbackTimerRef.current);
      fallbackTimerRef.current = null;
    }
  }, []);

  const syncUiState = useCallback(() => {
    const queue = queueRef.current;
    const boardSteps = queue.filter(isSubstantiveBoardStep);
    const boardIdxDone = boardSteps.filter((s) => s.cardApplied).length;
    const currentStep = queue[cursorRef.current];
    const hasUnrevealed =
      cursorRef.current < queue.length &&
      queue.slice(cursorRef.current).some((s) => {
        if (s.kind === "prose") return s.revealedLen < s.fullText.length;
        if (s.kind === "board") {
          return !s.cardApplied || s.revealedNarrationLen < s.liveNarration.length;
        }
        return true;
      });
    const gateKind = gateKindRef.current;
    let gateNextStepIndex = 0;
    let gateTotalClusterSteps = 0;
    let gateBoardTitle = gateBoardTitleRef.current;
    if (gateKind === "open_board" || gateKind === "next_board_step") {
      const refIdx = gateTargetIdxRef.current >= 0 ? gateTargetIdxRef.current : cursorRef.current;
      const targetBoardIdx = isSubstantiveBoardStep(queue[refIdx])
        ? refIdx
        : queue.findIndex((s, i) => i >= refIdx && isSubstantiveBoardStep(s));
      if (targetBoardIdx !== -1) {
        const info = measureBoardCluster(queue, targetBoardIdx);
        gateNextStepIndex = info.position;
        gateTotalClusterSteps = info.total;
        if (!gateBoardTitle) gateBoardTitle = info.title;
      }
    }
    const frozen = freezeReasonsRef.current;
    const activelyTyping =
      gateKind === "none" &&
      frozen.size === 0 &&
      cursorRef.current < queue.length &&
      Boolean(
        (currentStep?.kind === "prose" && currentStep.revealedLen < currentStep.fullText.length) ||
          (currentStep?.kind === "board" &&
            (!currentStep.cardApplied ||
              currentStep.revealedNarrationLen < currentStep.liveNarration.length))
      );

    setUiState({
      isActive: !streamDoneRef.current || hasUnrevealed || boardSteps.length > 0 || gateKind !== "none",
      isPlaying: autoPlayRef.current && frozen.size === 0 && (!streamDoneRef.current || hasUnrevealed),
      autoPlay: autoPlayRef.current,
      isActivelyTyping: activelyTyping,
      isStreamComplete: streamDoneRef.current,
      gateKind,
      gateNextStepIndex,
      gateTotalClusterSteps,
      gateBoardTitle,
      isFrozenByInput: frozen.has("input"),
      isFrozenByHover: frozen.has("hover"),
      speed: speedRef.current,
      currentStepIndex: Math.min(boardIdxDone, boardSteps.length),
      totalSteps: boardSteps.length,
      hasUnrevealedSteps: hasUnrevealed || gateKind !== "none",
      activeStepLabel:
        currentStep?.kind === "board"
          ? currentStep.action.pointer_label || currentStep.action.title || currentStep.action.op
          : "",
    });
  }, []);

  const rebuildBoardUpToCursor = useCallback((targetCursor: number) => {
    const queue = queueRef.current;
    const bounded = Math.max(-1, Math.min(targetCursor, queue.length - 1));
    const opsToApply: BoardActionItem[] = [];
    let lastBoardId = "";
    let lastInBlock = false;
    for (let i = 0; i <= bounded; i += 1) {
      const item = queue[i];
      if (item?.kind === "board") {
        item.cardApplied = true;
        item.revealedNarrationLen = item.liveNarration.length;
        opsToApply.push({
          ...item.action,
          ...(item.liveNarration ? { narration: item.liveNarration } : {}),
        });
        if (item.targetId && !QUICK_BOARD_OPS.has(item.action.op)) {
          lastBoardId = item.targetId;
          lastInBlock = Boolean(item.inBoardBlock);
        }
      }
    }
    const rebuilt = applyBoardActionsClient(
      baseBoardRef.current,
      opsToApply,
      defaultSheetTitleRef.current
    );
    visibleBoardRef.current = rebuilt;
    appliedUpToRef.current = bounded;
    cbRef.current.onApplyBoardState(rebuilt);
    if (lastBoardId) {
      cbRef.current.onHighlightBoardItem(lastBoardId, lastInBlock);
    }
  }, []);

  const applyNonSubstantiveRange = useCallback((startIdx: number, endExclusive: number, cueStage: boolean) => {
    const queue = queueRef.current;
    let touchedBoard = false;
    let addedCardProse = "";
    for (let j = startIdx; j < endExclusive; j += 1) {
      const it = queue[j];
      if (!it) continue;
      if (it.kind === "stage") {
        appliedUpToRef.current = Math.max(appliedUpToRef.current, j);
        if (it.stage.board_event === "start") {
          inBoardBlockRef.current = true;
          if (cueStage) cbRef.current.onStageCue("board", it.stage.pin_takeaway);
        } else if (it.stage.mode === "board_end" || it.stage.board_event === "end") {
          inBoardBlockRef.current = false;
        } else if (cueStage) {
          cbRef.current.onStageCue(it.stage.mode as StageMode, it.stage.pin_takeaway);
        }
      } else if (it.kind === "board" && QUICK_BOARD_OPS.has(it.action.op) && !it.cardApplied) {
        it.cardApplied = true;
        appliedUpToRef.current = Math.max(appliedUpToRef.current, j);
        visibleBoardRef.current = applyBoardActionsClient(
          visibleBoardRef.current,
          [it.action],
          defaultSheetTitleRef.current
        );
        touchedBoard = true;
      } else if (it.kind === "prose" && it.isBoardSessionCard && it.revealedLen < it.fullText.length) {
        const delta = it.fullText.slice(it.revealedLen);
        it.revealedLen = it.fullText.length;
        addedCardProse += delta;
      }
    }
    if (touchedBoard) {
      cbRef.current.onApplyBoardState(visibleBoardRef.current);
    }
    if (addedCardProse) {
      committedTextRef.current += addedCardProse;
      cbRef.current.onRevealProseDelta(addedCardProse, committedTextRef.current);
    }
  }, []);

  const scheduleNextTick = useCallback(
    function tick() {
      clearScheduledTick();
      if (freezeReasonsRef.current.size > 0) {
        syncUiState();
        return;
      }
      if (!autoPlayRef.current && gateKindRef.current !== "none") {
        syncUiState();
        return;
      }

      const queue = queueRef.current;
      const idx = cursorRef.current;
      if (idx >= queue.length) {
        syncUiState();
        if (streamDoneRef.current) {
          cbRef.current.onSettled?.();
        }
        return;
      }

      const step = queue[idx];
      const spd = speedRef.current;

      if (step.kind === "stage") {
        if (step.stage.board_event === "start") {
          inBoardBlockRef.current = true;
          appliedUpToRef.current = Math.max(appliedUpToRef.current, idx);
          if (autoPlayRef.current || findNextSubstantiveIdx(queue, 0) >= idx) {
            cbRef.current.onStageCue("board", step.stage.pin_takeaway);
          }
          cursorRef.current = idx + 1;
          syncUiState();
          timerRef.current = window.setTimeout(tick, 40);
          return;
        }

        if (step.stage.mode === "board_end" || step.stage.board_event === "end") {
          if (!autoPlayRef.current) {
            inBoardBlockRef.current = false;
            appliedUpToRef.current = Math.max(appliedUpToRef.current, idx);
            cursorRef.current = idx + 1;
            syncUiState();
            timerRef.current = window.setTimeout(tick, 35);
            return;
          }
          const hasFollowingTheory = queue
            .slice(idx + 1)
            .some(
              (s) =>
                s.kind === "prose" && !s.isBoardSessionCard && s.fullText.trim().length >= 24
            );
          if (!hasFollowingTheory && !streamDoneRef.current && !waitedTailOnceRef.current[step.id]) {
            waitedTailOnceRef.current[step.id] = true;
            timerRef.current = window.setTimeout(tick, 140);
            return;
          }
          inBoardBlockRef.current = false;
          appliedUpToRef.current = Math.max(appliedUpToRef.current, idx);
          const hasInteractiveTask = boardHasInteractiveTask(visibleBoardRef.current);
          cbRef.current.onStageCue(
            hasFollowingTheory && !hasInteractiveTask ? "dialogue" : "board",
            step.stage.pin_takeaway
          );
          cursorRef.current = idx + 1;
          syncUiState();
          timerRef.current = window.setTimeout(tick, 50);
          return;
        }

        if (appliedUpToRef.current < idx) {
          appliedUpToRef.current = idx;
          cbRef.current.onStageCue(step.stage.mode as StageMode, step.stage.pin_takeaway);
        }
        cursorRef.current = idx + 1;
        syncUiState();
        timerRef.current = window.setTimeout(tick, 40);
        return;
      }

      if (step.kind === "prose") {
        if (
          !step.stageCued &&
          !step.isBoardSessionCard &&
          !inBoardBlockRef.current &&
          step.fullText.trim().length >= 8 &&
          !boardHasInteractiveTask(visibleBoardRef.current)
        ) {
          step.stageCued = true;
          cbRef.current.onStageCue("dialogue");
        }
        if (step.revealedLen < step.fullText.length) {
          const take = step.isBoardSessionCard
            ? step.fullText.length - step.revealedLen
            : Math.max(20, Math.round(32 * spd));
          const nextLen = Math.min(step.fullText.length, step.revealedLen + take);
          const delta = step.fullText.slice(step.revealedLen, nextLen);
          step.revealedLen = nextLen;
          committedTextRef.current += delta;
          cbRef.current.onRevealProseDelta(delta, committedTextRef.current);
          syncUiState();
          timerRef.current = window.setTimeout(
            tick,
            step.isBoardSessionCard ? 25 : Math.round(36 / spd)
          );
          return;
        }

        if (autoPlayRef.current || step.isBoardSessionCard) {
          cursorRef.current = idx + 1;
          syncUiState();
          timerRef.current = window.setTimeout(tick, 35);
          return;
        }

        // Manual Gate Check at end of Prose block
        const nextSubstIdx = findNextSubstantiveIdx(queue, idx + 1);
        if (nextSubstIdx === -1) {
          if (!streamDoneRef.current) {
            syncUiState();
            return;
          }
          applyNonSubstantiveRange(idx + 1, queue.length, false);
          cursorRef.current = queue.length;
          gateKindRef.current = "none";
          gateTargetIdxRef.current = -1;
          gateBoardTitleRef.current = "";
          syncUiState();
          cbRef.current.onSettled?.();
          return;
        }

        if (isSubstantiveBoardStep(queue[nextSubstIdx])) {
          // Consume only quick pre-board ops (e.g. new_sheet) silently without switching to board yet
          applyNonSubstantiveRange(idx + 1, nextSubstIdx, false);
          cursorRef.current = nextSubstIdx;
          gateKindRef.current = "open_board";
          gateTargetIdxRef.current = nextSubstIdx;
          gateBoardTitleRef.current = "";
          syncUiState();
          return;
        }

        cursorRef.current = nextSubstIdx;
        syncUiState();
        timerRef.current = window.setTimeout(tick, 25);
        return;
      }

      if (step.kind === "board") {
        const isQuickOp = QUICK_BOARD_OPS.has(step.action.op);
        if (!step.cardApplied) {
          step.cardApplied = true;
          appliedUpToRef.current = Math.max(appliedUpToRef.current, idx);
          const initialAction: BoardActionItem = {
            ...step.action,
            ...(isQuickOp ? {} : { narration: "" }),
          };
          const nextBoard = applyBoardActionsClient(
            visibleBoardRef.current,
            [initialAction],
            defaultSheetTitleRef.current
          );
          visibleBoardRef.current = nextBoard;
          cbRef.current.onApplyBoardState(nextBoard);
          if (step.action.op !== "new_sheet") {
            cbRef.current.onStageCue("board", step.action.pinned_takeaway);
          }
          if (step.targetId && step.action.op !== "new_sheet") {
            cbRef.current.onHighlightBoardItem(step.targetId, step.inBoardBlock);
          }
          syncUiState();
          timerRef.current = window.setTimeout(tick, isQuickOp ? 60 : Math.round(90 / spd));
          return;
        }

        if (!isQuickOp && step.revealedNarrationLen < step.liveNarration.length) {
          const take = Math.max(20, Math.round(30 * spd));
          const nextLen = Math.min(step.liveNarration.length, step.revealedNarrationLen + take);
          step.revealedNarrationLen = nextLen;
          const partial = step.liveNarration.slice(0, nextLen);
          const nextBoard = cloneWithUpdatedNarration(
            visibleBoardRef.current,
            step.targetId,
            partial
          );
          visibleBoardRef.current = nextBoard;
          cbRef.current.onApplyBoardState(nextBoard);
          syncUiState();
          timerRef.current = window.setTimeout(tick, Math.round(32 / spd));
          return;
        }

        if (isQuickOp) {
          cursorRef.current = idx + 1;
          syncUiState();
          timerRef.current = window.setTimeout(tick, 40);
          return;
        }

        if (!streamDoneRef.current && idx === queue.length - 1) {
          syncUiState();
          return;
        }

        if (!autoPlayRef.current) {
          const nextSubstIdx = findNextSubstantiveIdx(queue, idx + 1);
          const immediateEnd = nextSubstIdx !== -1 ? nextSubstIdx : queue.length;
          // Apply trailing quick badges immediately while keeping cursor cleanly gated
          for (let j = idx + 1; j < immediateEnd; j += 1) {
            const tj = queue[j];
            if (tj.kind === "board" && QUICK_BOARD_OPS.has(tj.action.op) && !tj.cardApplied) {
              tj.cardApplied = true;
              appliedUpToRef.current = Math.max(appliedUpToRef.current, j);
              visibleBoardRef.current = applyBoardActionsClient(
                visibleBoardRef.current,
                [tj.action],
                defaultSheetTitleRef.current
              );
              cbRef.current.onApplyBoardState(visibleBoardRef.current);
            }
          }

          if (nextSubstIdx === -1 && !streamDoneRef.current) {
            syncUiState();
            return;
          }

          if (nextSubstIdx !== -1 && isSubstantiveBoardStep(queue[nextSubstIdx])) {
            applyNonSubstantiveRange(idx + 1, nextSubstIdx, false);
            cursorRef.current = nextSubstIdx;
            gateKindRef.current = "next_board_step";
            gateTargetIdxRef.current = nextSubstIdx;
            gateBoardTitleRef.current = "";
            syncUiState();
            return;
          }

          applyNonSubstantiveRange(idx + 1, immediateEnd, false);
          cursorRef.current = immediateEnd;

          const hasProseNext = nextSubstIdx !== -1 && isSubstantiveProseStep(queue[nextSubstIdx]);
          const hasCheckpointNext =
            nextSubstIdx === -1 &&
            streamDoneRef.current &&
            hasPendingCheckpointRef.current &&
            !boardHasInteractiveTask(visibleBoardRef.current);

          if (hasProseNext || hasCheckpointNext) {
            gateKindRef.current = "continue_theory";
            gateTargetIdxRef.current = -1;
            gateBoardTitleRef.current = hasProseNext ? "theory" : "checkpoint";
            syncUiState();
            return;
          }

          gateKindRef.current = "none";
          gateTargetIdxRef.current = -1;
          gateBoardTitleRef.current = "";
          syncUiState();
          if (streamDoneRef.current) {
            cbRef.current.onSettled?.();
          }
          return;
        }

        if (!streamDoneRef.current && idx === queue.length - 1 && !waitedTailOnceRef.current[step.id]) {
          waitedTailOnceRef.current[step.id] = true;
          timerRef.current = window.setTimeout(tick, 110);
          return;
        }

        const gen = playbackGenRef.current;
        const advanceStep = () => {
          clearScheduledTick();
          if (
            playbackGenRef.current === gen &&
            freezeReasonsRef.current.size === 0 &&
            cursorRef.current === idx
          ) {
            cursorRef.current = idx + 1;
            tick();
          } else {
            syncUiState();
          }
        };

        const spoken = step.liveNarration.trim();
        if (!step.ttsTriggered && spoken && cbRef.current.onSpeakBoardStep) {
          step.ttsTriggered = true;
          const startedTts = cbRef.current.onSpeakBoardStep(spoken, step.targetId, () => {
            timerRef.current = window.setTimeout(advanceStep, 280);
          });
          if (startedTts) {
            fallbackTimerRef.current = window.setTimeout(advanceStep, 11000);
            syncUiState();
            return;
          }
        }

        const dwell = spoken
          ? Math.round(900 / spd)
          : Math.round(computeBoardDwellMs(step.action) / spd);
        syncUiState();
        timerRef.current = window.setTimeout(advanceStep, dwell);
      }
    },
    [applyNonSubstantiveRange, clearScheduledTick, syncUiState]
  );

  const startTurn = useCallback(
    (initialBoard: BoardStateData, sheetTitle: string) => {
      playbackGenRef.current += 1;
      clearScheduledTick();
      cbRef.current.onCancelSpeech?.();
      baseBoardRef.current = structuredClone(initialBoard);
      visibleBoardRef.current = structuredClone(initialBoard);
      defaultSheetTitleRef.current = sheetTitle || "Sheet 1";
      queueRef.current = [];
      cursorRef.current = 0;
      appliedUpToRef.current = -1;
      committedTextRef.current = "";
      streamDoneRef.current = false;
      hasPendingCheckpointRef.current = false;
      inBoardBlockRef.current = false;
      waitedTailOnceRef.current = {};
      freezeReasonsRef.current.clear();
      gateKindRef.current = "none";
      gateTargetIdxRef.current = -1;
      gateBoardTitleRef.current = "";
      syncUiState();
    },
    [clearScheduledTick, syncUiState]
  );

  const canKickTick = () =>
    timerRef.current === null &&
    fallbackTimerRef.current === null &&
    freezeReasonsRef.current.size === 0 &&
    (autoPlayRef.current || gateKindRef.current === "none");

  const enqueueProseDelta = useCallback(
    (delta: string) => {
      if (!delta) return;
      const queue = queueRef.current;
      const isCard = delta.includes("[BOARD_SESSION]");
      const last = queue[queue.length - 1];
      if (
        !isCard &&
        last &&
        last.kind === "prose" &&
        !last.isBoardSessionCard &&
        queue.length - 1 >= cursorRef.current
      ) {
        const needsBreak =
          delta.trimStart().startsWith("#") &&
          !delta.startsWith("\n") &&
          last.fullText.length > 0 &&
          !last.fullText.endsWith("\n");
        last.fullText += needsBreak ? `\n\n${delta}` : delta;
      } else {
        const needsBreak =
          !isCard &&
          delta.trimStart().startsWith("#") &&
          !delta.startsWith("\n") &&
          committedTextRef.current.length > 0 &&
          !committedTextRef.current.endsWith("\n");
        stepSeqRef.current += 1;
        queue.push({
          kind: "prose",
          id: `prose_${stepSeqRef.current}`,
          fullText: needsBreak ? `\n\n${delta}` : delta,
          revealedLen: 0,
          ...(isCard ? { isBoardSessionCard: true } : {}),
        });
      }
      syncUiState();
      if (canKickTick()) {
        scheduleNextTick();
      }
    },
    [scheduleNextTick, syncUiState]
  );

  const enqueueBoardAction = useCallback(
    (action: BoardActionItem, inBoardBlock: boolean = false) => {
      if (!action || !action.op) return;
      stepSeqRef.current += 1;
      const targetId =
        action.op === "trace_step"
          ? String(action.table_id || "trace_1")
          : String(action.id || "");
      queueRef.current.push({
        kind: "board",
        id: `board_${action.id || stepSeqRef.current}_${stepSeqRef.current}`,
        targetId,
        action,
        inBoardBlock,
        liveNarration: String(action.narration || ""),
        revealedNarrationLen: 0,
        cardApplied: false,
      });
      syncUiState();
      if (canKickTick()) {
        scheduleNextTick();
      }
    },
    [scheduleNextTick, syncUiState]
  );

  const enqueueBoardNarrationDelta = useCallback(
    (targetId: string, delta: string) => {
      if (!delta) return;
      const queue = queueRef.current;
      let matchedIdx = -1;
      for (let i = queue.length - 1; i >= 0; i -= 1) {
        const s = queue[i];
        if (s.kind === "board" && (!targetId || s.targetId === targetId)) {
          matchedIdx = i;
          break;
        }
      }
      if (matchedIdx === -1) {
        for (let i = queue.length - 1; i >= cursorRef.current; i -= 1) {
          const s = queue[i];
          if (s.kind === "board") {
            matchedIdx = i;
            break;
          }
        }
      }
      if (matchedIdx === -1) return;
      const targetStep = queue[matchedIdx];
      if (targetStep.kind !== "board") return;
      queueRef.current[matchedIdx] = {
        ...targetStep,
        liveNarration: `${targetStep.liveNarration}${delta}`,
      };
      syncUiState();
      if (canKickTick()) {
        scheduleNextTick();
      }
    },
    [scheduleNextTick, syncUiState]
  );

  const enqueueStageDirective = useCallback(
    (stage: StageDirectivePayload) => {
      if (!stage || !stage.mode) return;
      stepSeqRef.current += 1;
      queueRef.current.push({
        kind: "stage",
        id: `stage_${stepSeqRef.current}`,
        stage,
      });
      syncUiState();
      if (canKickTick()) {
        scheduleNextTick();
      }
    },
    [scheduleNextTick, syncUiState]
  );

  const markStreamComplete = useCallback(
    (opts?: { hasPendingCheckpoint?: boolean }) => {
      if (opts?.hasPendingCheckpoint !== undefined) {
        hasPendingCheckpointRef.current = opts.hasPendingCheckpoint;
      }
      streamDoneRef.current = true;
      syncUiState();
      if (
        gateKindRef.current === "none" &&
        cursorRef.current >= queueRef.current.length &&
        freezeReasonsRef.current.size === 0
      ) {
        cbRef.current.onSettled?.();
      } else if (canKickTick()) {
        scheduleNextTick();
      }
    },
    [scheduleNextTick, syncUiState]
  );

  const advanceGate = useCallback(() => {
    const prevGate = gateKindRef.current;
    if (prevGate === "none") return;
    playbackGenRef.current += 1;
    clearScheduledTick();
    freezeReasonsRef.current.delete("manual");
    gateKindRef.current = "none";
    gateTargetIdxRef.current = -1;
    gateBoardTitleRef.current = "";

    if (prevGate === "open_board") {
      cbRef.current.onStageCue("board");
      syncUiState();
      scheduleNextTick();
      return;
    }

    if (prevGate === "next_board_step") {
      syncUiState();
      scheduleNextTick();
      return;
    }

    if (prevGate === "continue_theory") {
      cbRef.current.onStageCue("dialogue");
      if (cursorRef.current >= queueRef.current.length && streamDoneRef.current) {
        syncUiState();
        cbRef.current.onSettled?.();
      } else {
        syncUiState();
        scheduleNextTick();
      }
    }
  }, [clearScheduledTick, scheduleNextTick, syncUiState]);

  const setAutoPlay = useCallback(
    (next: boolean) => {
      autoPlayRef.current = next;
      if (next) {
        const prevGate = gateKindRef.current;
        gateKindRef.current = "none";
        gateTargetIdxRef.current = -1;
        gateBoardTitleRef.current = "";
        freezeReasonsRef.current.clear();
        if (prevGate === "open_board") cbRef.current.onStageCue("board");
        if (prevGate === "continue_theory") cbRef.current.onStageCue("dialogue");
        syncUiState();
        scheduleNextTick();
      } else {
        syncUiState();
      }
    },
    [scheduleNextTick, syncUiState]
  );

  const toggleAutoPlay = useCallback(() => {
    setAutoPlay(!autoPlayRef.current);
  }, [setAutoPlay]);

  const freeze = useCallback(
    (reason: StepperFreezeReason) => {
      if (reason === "hover" && !autoPlayRef.current) return;
      const hasMore =
        !streamDoneRef.current || cursorRef.current < queueRef.current.length;
      if (!hasMore && reason !== "manual") return;
      playbackGenRef.current += 1;
      freezeReasonsRef.current.add(reason);
      clearScheduledTick();
      cbRef.current.onCancelSpeech?.();
      syncUiState();
    },
    [clearScheduledTick, syncUiState]
  );

  const unfreeze = useCallback(
    (reason: StepperFreezeReason) => {
      if (!freezeReasonsRef.current.has(reason)) return;
      freezeReasonsRef.current.delete(reason);
      syncUiState();
      if (freezeReasonsRef.current.size === 0 && (autoPlayRef.current || gateKindRef.current === "none")) {
        scheduleNextTick();
      }
    },
    [scheduleNextTick, syncUiState]
  );

  const togglePlay = useCallback(() => {
    if (!autoPlayRef.current && gateKindRef.current !== "none") {
      advanceGate();
      return;
    }
    const reasons = freezeReasonsRef.current;
    if (reasons.size > 0) {
      reasons.clear();
      syncUiState();
      scheduleNextTick();
    } else {
      playbackGenRef.current += 1;
      reasons.add("manual");
      clearScheduledTick();
      cbRef.current.onCancelSpeech?.();
      syncUiState();
    }
  }, [advanceGate, clearScheduledTick, scheduleNextTick, syncUiState]);

  const setSpeed = useCallback(
    (nextSpeed: 1 | 1.5) => {
      speedRef.current = nextSpeed;
      syncUiState();
    },
    [syncUiState]
  );

  const stepPrev = useCallback(() => {
    playbackGenRef.current += 1;
    freezeReasonsRef.current.add("manual");
    gateKindRef.current = "none";
    gateTargetIdxRef.current = -1;
    gateBoardTitleRef.current = "";
    clearScheduledTick();
    cbRef.current.onCancelSpeech?.();
    const queue = queueRef.current;
    let target = Math.max(0, cursorRef.current - 1);
    while (target > 0 && queue[target]?.kind !== "board") {
      target -= 1;
    }
    cursorRef.current = target;
    rebuildBoardUpToCursor(target);
    syncUiState();
  }, [clearScheduledTick, rebuildBoardUpToCursor, syncUiState]);

  const stepNext = useCallback(() => {
    if (!autoPlayRef.current && gateKindRef.current !== "none") {
      advanceGate();
      return;
    }
    playbackGenRef.current += 1;
    freezeReasonsRef.current.add("manual");
    clearScheduledTick();
    cbRef.current.onCancelSpeech?.();
    const queue = queueRef.current;
    let i = cursorRef.current;
    if (i >= queue.length) return;
    while (i < queue.length) {
      const item = queue[i];
      if (item.kind === "prose" && item.revealedLen < item.fullText.length) {
        const delta = item.fullText.slice(item.revealedLen);
        item.revealedLen = item.fullText.length;
        committedTextRef.current += delta;
        cbRef.current.onRevealProseDelta(delta, committedTextRef.current);
      } else if (item.kind === "stage") {
        if (item.stage.mode === "board_end" || item.stage.board_event === "end") {
          const hasTheoryAfter = queue
            .slice(i + 1)
            .some((s) => s.kind === "prose" && !s.isBoardSessionCard && s.fullText.trim().length >= 24);
          cbRef.current.onStageCue(
            hasTheoryAfter && !boardHasInteractiveTask(visibleBoardRef.current) ? "dialogue" : "board",
            item.stage.pin_takeaway
          );
        } else {
          cbRef.current.onStageCue(item.stage.mode as StageMode, item.stage.pin_takeaway);
        }
      } else if (item.kind === "board") {
        item.cardApplied = true;
        item.revealedNarrationLen = item.liveNarration.length;
        rebuildBoardUpToCursor(i);
        if (item.action.op !== "new_sheet") {
          cbRef.current.onStageCue("board", item.action.pinned_takeaway);
        }
        cursorRef.current = i + 1;
        syncUiState();
        return;
      }
      i += 1;
    }
    cursorRef.current = queue.length;
    syncUiState();
    if (streamDoneRef.current) cbRef.current.onSettled?.();
  }, [advanceGate, clearScheduledTick, rebuildBoardUpToCursor, syncUiState]);

  const showAllNow = useCallback(() => {
    playbackGenRef.current += 1;
    clearScheduledTick();
    cbRef.current.onCancelSpeech?.();
    freezeReasonsRef.current.clear();
    gateKindRef.current = "none";
    gateTargetIdxRef.current = -1;
    gateBoardTitleRef.current = "";
    const queue = queueRef.current;
    let addedProse = "";
    const actions: BoardActionItem[] = [];
    for (let i = 0; i < queue.length; i += 1) {
      const item = queue[i];
      if (item.kind === "prose" && item.revealedLen < item.fullText.length) {
        const delta = item.fullText.slice(item.revealedLen);
        item.revealedLen = item.fullText.length;
        addedProse += delta;
      } else if (item.kind === "board") {
        item.cardApplied = true;
        item.revealedNarrationLen = item.liveNarration.length;
        actions.push({
          ...item.action,
          ...(item.liveNarration ? { narration: item.liveNarration } : {}),
        });
      } else if (item.kind === "stage" && appliedUpToRef.current < i) {
        if (item.stage.mode === "board_end" || item.stage.board_event === "end") {
          const hasTheoryAfter = queue
            .slice(i + 1)
            .some((s) => s.kind === "prose" && !s.isBoardSessionCard && s.fullText.trim().length >= 24);
          cbRef.current.onStageCue(
            hasTheoryAfter && !boardHasInteractiveTask(visibleBoardRef.current) ? "dialogue" : "board",
            item.stage.pin_takeaway
          );
        } else {
          cbRef.current.onStageCue(item.stage.mode as StageMode, item.stage.pin_takeaway);
        }
      }
    }
    if (addedProse) {
      committedTextRef.current += addedProse;
      cbRef.current.onRevealProseDelta(addedProse, committedTextRef.current);
    }
    const rebuilt = applyBoardActionsClient(
      baseBoardRef.current,
      actions,
      defaultSheetTitleRef.current
    );
    visibleBoardRef.current = rebuilt;
    const lastId = [...actions].reverse().find((a) => a.op !== "new_sheet")?.id;
    if (lastId) cbRef.current.onHighlightBoardItem(lastId, true);
    cbRef.current.onApplyBoardState(rebuilt);
    cursorRef.current = queue.length;
    appliedUpToRef.current = queue.length - 1;
    syncUiState();
    if (streamDoneRef.current) cbRef.current.onSettled?.();
  }, [clearScheduledTick, syncUiState]);

  const commitPlayheadForBargeIn = useCallback(
    (hasActiveFrame0Session: boolean): PlayheadCommitPayload | undefined => {
      playbackGenRef.current += 1;
      clearScheduledTick();
      cbRef.current.onCancelSpeech?.();
      gateKindRef.current = "none";
      gateTargetIdxRef.current = -1;
      gateBoardTitleRef.current = "";
      const queue = queueRef.current;
      const cur = cursorRef.current;
      const unrevealed = queue.slice(cur);
      const unspokenTail: NonNullable<PlayheadCommitPayload["unspoken_tail"]> = [];

      for (const item of unrevealed) {
        if (item.kind === "board") {
          unspokenTail.push({
            id: item.action.id,
            op: item.action.op,
            title: item.action.title || item.action.label || item.action.latex || item.action.op,
            summary: summarizeBoardStep(item.action, item.liveNarration),
          });
        } else if (item.kind === "prose" && !item.isBoardSessionCard) {
          const rest = item.fullText.slice(item.revealedLen).trim();
          if (rest.length >= 16) {
            unspokenTail.push({
              op: "prose",
              summary: rest.slice(0, 140),
            });
          }
        }
      }

      if (unspokenTail.length > 0 || !streamDoneRef.current) {
        queueRef.current = queue.slice(0, cur);
        if (queueRef.current[cur - 1]?.kind === "prose") {
          const lastProse = queueRef.current[cur - 1] as Extract<QueuedStep, { kind: "prose" }>;
          lastProse.fullText = lastProse.fullText.slice(0, lastProse.revealedLen);
        }
        streamDoneRef.current = true;
        freezeReasonsRef.current.clear();

        const committedIds: string[] = [];
        for (const sh of visibleBoardRef.current.sheets || []) {
          for (const it of sh.items || []) {
            if (it.id) committedIds.push(it.id);
          }
        }
        syncUiState();
        cbRef.current.onSettled?.();
        return {
          truncated: true,
          inline_barge_in: true,
          committed_text: committedTextRef.current.trim(),
          committed_board_ids: committedIds,
          visible_board_state: structuredClone(visibleBoardRef.current),
          unspoken_tail: unspokenTail.slice(0, 8),
        };
      }

      if (hasActiveFrame0Session) {
        return { inline_barge_in: true };
      }
      return undefined;
    },
    [clearScheduledTick, syncUiState]
  );

  useEffect(() => clearScheduledTick, [clearScheduledTick]);

  return {
    stepperState: uiState,
    startTurn,
    enqueueProseDelta,
    enqueueBoardAction,
    enqueueBoardNarrationDelta,
    enqueueStageDirective,
    markStreamComplete,
    advanceGate,
    toggleAutoPlay,
    setAutoPlay,
    freeze,
    unfreeze,
    togglePlay,
    setSpeed,
    stepPrev,
    stepNext,
    showAllNow,
    commitPlayheadForBargeIn,
  };
}
