import { useCallback, useEffect, useState } from "react";
import { UI_ACTION_STATUSES } from "../types/uiActions.ts";
import type {
  UIActionConfirmPayload,
  UIActionPayload,
  UIActionResultPayload,
  UIActionWSEvent,
  UIUndoEntry,
} from "../types/index.ts";
import {
  BACKEND_MUTATING_TIER2_OP_SET,
  captureUIUndoSnapshot,
  createAsyncEpochGuard,
  deepCloneValue,
  dispatchUIAction,
  evaluateUIActionPolicy,
  normalizeClientUIAction,
  restoreUIUndoSnapshot,
  type ReaderLiveState,
  type UIActionHandlers,
  type UIActionLiveState,
  type UIActionPolicyDecision,
} from "../services/uiActionDispatcher.ts";

export interface PendingUIActionEntry {
  action: UIActionPayload;
  policy: UIActionPolicyDecision;
  serverPending: boolean;
  receivedAtMs: number;
}

export interface UseUIActionBusParams {
  userId: string;
  language: "vi" | "en";
  liveState: UIActionLiveState;
  resolveLiveState?: () => UIActionLiveState;
  handlers: UIActionHandlers;
  subscribeUIActionEvent?: (
    handler: (event: UIActionWSEvent) => void
  ) => () => void;
  sendUIActionConfirm?: (payload: UIActionConfirmPayload) => void;
  sendUIActionResult?: (payload: UIActionResultPayload) => void;
  resolveTelemetrySnapshot?: () => Record<string, unknown> | null;
  onHumanBargeIn?: (reason: string) => void;
  maxUndoStack?: number;
}

export interface UseUIActionBusResult {
  undoStack: UIUndoEntry[];
  latestUndoEntry: UIUndoEntry | null;
  undoCount: number;
  pendingQueue: PendingUIActionEntry[];
  activePendingConfirmation: PendingUIActionEntry | null;
  pendingCount: number;
  undoLatest: () => void;
  dismissUndo: () => void;
  approvePendingConfirmation: () => void;
  cancelPendingConfirmation: () => void;
  dispatchLocalAction: (rawAction: unknown) => Promise<void>;
}

const MAX_SEEN_ACTION_IDS = 250;

export type UIActionBusParamsSnapshot = Pick<
  UseUIActionBusParams,
  | "userId"
  | "language"
  | "liveState"
  | "resolveLiveState"
  | "handlers"
  | "sendUIActionConfirm"
  | "sendUIActionResult"
  | "resolveTelemetrySnapshot"
  | "onHumanBargeIn"
  | "maxUndoStack"
>;

export interface UIActionBusControllerOptions {
  getParams?: () => UIActionBusParamsSnapshot;
  initialParams?: UIActionBusParamsSnapshot;
  onUndoStackChange?: (stack: UIUndoEntry[]) => void;
  onPendingQueueChange?: (queue: PendingUIActionEntry[]) => void;
  onDispatchSettled?: () => void;
  deferCommitToExternalSync?: boolean;
}

export interface UIActionBusController {
  handleUIActionEvent: (event: UIActionWSEvent) => Promise<void>;
  dispatchLocalAction: (rawAction: unknown) => Promise<void>;
  undoLatest: () => Promise<void>;
  dismissUndo: () => Promise<void>;
  approvePendingConfirmation: () => Promise<void>;
  cancelPendingConfirmation: () => Promise<void>;
  syncParams: (nextParams: UIActionBusParamsSnapshot) => void;
  onReactCommit: () => void;
  getInFlightCount: () => number;
  getUndoStack: () => UIUndoEntry[];
  getPendingQueue: () => PendingUIActionEntry[];
  getAwaitingServerConfirmCount: () => number;
  getLiveState: () => UIActionLiveState;
}

function cloneReaderState(reader: ReaderLiveState): ReaderLiveState {
  return {
    ...reader,
    highlight_box: Array.isArray(reader.highlight_box)
      ? [...reader.highlight_box]
      : (reader.highlight_box ?? null),
  };
}

function readerStatesEqual(a: ReaderLiveState, b: ReaderLiveState): boolean {
  if (
    a.is_open !== b.is_open ||
    a.mode !== b.mode ||
    a.page_number !== b.page_number ||
    a.section !== b.section ||
    a.source_file !== b.source_file ||
    (a.highlighted_text || "") !== (b.highlighted_text || "") ||
    (a.zoom_pct ?? 100) !== (b.zoom_pct ?? 100) ||
    (a.source_filter ?? "all") !== (b.source_filter ?? "all")
  ) {
    return false;
  }
  const boxA = a.highlight_box ?? null;
  const boxB = b.highlight_box ?? null;
  if (boxA === boxB) return true;
  if (!Array.isArray(boxA) || !Array.isArray(boxB)) return false;
  if (boxA.length !== boxB.length) return false;
  return boxA.every((val, idx) => val === boxB[idx]);
}

export function createUIActionBusController(
  options: UIActionBusControllerOptions
): UIActionBusController {
  let latestParams: UIActionBusParamsSnapshot | undefined =
    options.initialParams;
  const getParams = (): UIActionBusParamsSnapshot => {
    if (options.getParams) return options.getParams();
    if (!latestParams) {
      throw new Error("UIActionBusController initialized without params");
    }
    return latestParams;
  };
  const readResolvedSource = (
    p: UIActionBusParamsSnapshot
  ): UIActionLiveState =>
    p.resolveLiveState ? p.resolveLiveState() : p.liveState;

  let undoStack: UIUndoEntry[] = [];
  let pendingQueue: PendingUIActionEntry[] = [];
  const initParams = getParams();
  const initFresh = readResolvedSource(initParams);
  let liveState: UIActionLiveState = {
    ...initFresh,
    ...(initFresh.course_states
      ? { course_states: deepCloneValue(initFresh.course_states) }
      : {}),
  };
  let lastResolvedRefTelemetry: {
    reader: ReaderLiveState;
    active_sheet_id: string;
  } = {
    reader: cloneReaderState(initFresh.reader),
    active_sheet_id:
      initFresh.active_sheet_id || initFresh.board_state?.active_sheet_id || "",
  };
  const seenActionIds = new Set<string>();
  const awaitingServerConfirm = new Map<string, PendingUIActionEntry>();
  const locallyHandledConfirmIds = new Set<string>();
  const epochGuard = createAsyncEpochGuard(0);
  let queue: Promise<void> = Promise.resolve();
  let inFlightCount = 0;
  let hasUncommittedDispatch = false;
  let commitEpoch = 0;
  let lastDispatchCommitEpoch = 0;

  const getMaxUndoStack = (): number =>
    Math.max(1, getParams().maxUndoStack ?? 10);

  const syncMatchedRefBaselineFromParams = () => {
    const fresh = readResolvedSource(getParams());
    if (readerStatesEqual(fresh.reader, liveState.reader)) {
      lastResolvedRefTelemetry.reader = cloneReaderState(fresh.reader);
    }
    const freshSheetId =
      fresh.active_sheet_id || fresh.board_state?.active_sheet_id || "";
    const liveSheetId =
      liveState.active_sheet_id || liveState.board_state?.active_sheet_id || "";
    if (freshSheetId === liveSheetId) {
      lastResolvedRefTelemetry.active_sheet_id = freshSheetId;
    }
  };

  const syncLiveStateFromParams = () => {
    const fresh = readResolvedSource(getParams());
    liveState = {
      ...fresh,
      ...(fresh.course_states
        ? { course_states: deepCloneValue(fresh.course_states) }
        : {}),
    };
    lastResolvedRefTelemetry = {
      reader: cloneReaderState(fresh.reader),
      active_sheet_id:
        fresh.active_sheet_id || fresh.board_state?.active_sheet_id || "",
    };
  };

  const mergeChangedRefTelemetryFromParams = () => {
    const fresh = readResolvedSource(getParams());
    if (!readerStatesEqual(fresh.reader, lastResolvedRefTelemetry.reader)) {
      liveState.reader = cloneReaderState(fresh.reader);
      lastResolvedRefTelemetry.reader = cloneReaderState(fresh.reader);
    }
    const freshSheetId =
      fresh.active_sheet_id || fresh.board_state?.active_sheet_id || "";
    if (freshSheetId !== lastResolvedRefTelemetry.active_sheet_id) {
      liveState.active_sheet_id = freshSheetId;
      if (liveState.board_state) {
        liveState.board_state = {
          ...liveState.board_state,
          active_sheet_id: freshSheetId,
        };
      }
      lastResolvedRefTelemetry.active_sheet_id = freshSheetId;
    }
  };

  const markUncommittedDispatch = () => {
    hasUncommittedDispatch = true;
    lastDispatchCommitEpoch = commitEpoch;
    syncMatchedRefBaselineFromParams();
  };

  const rememberSeenActionId = (actionId: string): boolean => {
    if (seenActionIds.has(actionId)) return false;
    seenActionIds.add(actionId);
    if (seenActionIds.size > MAX_SEEN_ACTION_IDS) {
      const oldest = seenActionIds.values().next().value;
      if (typeof oldest === "string") {
        seenActionIds.delete(oldest);
      }
    }
    return true;
  };

  const emitResult = (
    action: UIActionPayload,
    status: UIActionResultPayload["status"],
    error?: string,
    bargeIn: boolean = false
  ) => {
    const p = getParams();
    const settledTelemetry =
      status === UI_ACTION_STATUSES.APPLIED
        ? p.resolveTelemetrySnapshot?.() ?? null
        : null;
    p.sendUIActionResult?.({
      user_id: p.userId || "guest_01",
      action_id: action.action_id,
      op: action.op,
      status,
      ...(error ? { error } : {}),
      ...(settledTelemetry ? { workspace_telemetry: settledTelemetry } : {}),
      ...(action.continuation_turn_id ? { continuation_turn_id: action.continuation_turn_id } : {}),
      ...(typeof action.hop_index === "number" && action.hop_index > 0 ? { hop_index: action.hop_index } : {}),
      ...(bargeIn ? { barge_in: true } : {}),
    });
  };

  const setUndo = (nextStack: UIUndoEntry[]) => {
    undoStack = nextStack;
    options.onUndoStackChange?.(nextStack);
  };

  const setPending = (nextPending: PendingUIActionEntry[]) => {
    pendingQueue = nextPending;
    options.onPendingQueueChange?.(nextPending);
  };

  const enqueueTask = (task: () => Promise<void> | void): Promise<void> => {
    const wasIdle = inFlightCount === 0;
    inFlightCount += 1;
    if (wasIdle) {
      if (!options.deferCommitToExternalSync || !hasUncommittedDispatch) {
        syncLiveStateFromParams();
      } else {
        mergeChangedRefTelemetryFromParams();
      }
    }
    const run = queue
      .then(() => task())
      .catch((err: unknown) => {
        console.error("[UIActionBus] Queued task error:", err);
      })
      .finally(() => {
        inFlightCount = Math.max(0, inFlightCount - 1);
        if (
          inFlightCount === 0 &&
          hasUncommittedDispatch &&
          commitEpoch === lastDispatchCommitEpoch
        ) {
          options.onDispatchSettled?.();
        }
      });
    queue = run;
    return run;
  };

  const executeAutoUndoAction = async (action: UIActionPayload) => {
    const p = getParams();
    const snapshot = captureUIUndoSnapshot(action, liveState);
    const rollbackState = deepCloneValue(liveState);
    try {
      await dispatchUIAction(action, p.handlers, liveState, {
        backendAlreadyExecuted: false,
        epochGuard,
      });
      markUncommittedDispatch();
      const entry: UIUndoEntry = { action, snapshot };
      const nextStack = [...undoStack, entry].slice(-getMaxUndoStack());
      setUndo(nextStack);
      emitResult(action, UI_ACTION_STATUSES.APPLIED);
    } catch (err: unknown) {
      liveState = rollbackState;
      const message =
        err instanceof Error ? err.message : "Failed to execute UI action";
      emitResult(action, UI_ACTION_STATUSES.FAILED, message);
    }
  };

  const processIncomingUIAction = async (rawPayload: unknown) => {
    const rawObj =
      rawPayload && typeof rawPayload === "object"
        ? (rawPayload as Record<string, unknown>)
        : null;
    const serverPending = Boolean(
      rawObj?.requires_confirmation === true ||
        rawObj?.autonomy_tier === "confirm_required"
    );

    const action = normalizeClientUIAction(rawPayload);
    if (!action) return;
    if (!rememberSeenActionId(action.action_id)) return;

    const p = getParams();
    const policy = evaluateUIActionPolicy(action, liveState, p.language);

    if (policy.requiresConfirmation) {
      const pendingEntry: PendingUIActionEntry = {
        action,
        policy,
        serverPending,
        receivedAtMs: Date.now(),
      };
      setPending([...pendingQueue, pendingEntry]);
      return;
    }

    await executeAutoUndoAction(action);
  };

  const processUIActionEvent = async (event: UIActionWSEvent) => {
    if (!event || !event.payload) return;

    if (event.type === "UI_ACTION_ERROR" || event.type === "ERROR") {
      const actionId = String(event.payload.action_id || "").trim();
      if (!actionId) return;
      const awaiting = awaitingServerConfirm.get(actionId);
      awaitingServerConfirm.delete(actionId);
      locallyHandledConfirmIds.delete(actionId);
      const pendingMatch = pendingQueue.find(
        (item) => item.action.action_id === actionId
      );
      if (pendingMatch) {
        setPending(
          pendingQueue.filter((item) => item.action.action_id !== actionId)
        );
      }
      const fallbackAction =
        awaiting?.action ??
        pendingMatch?.action ??
        normalizeClientUIAction({
          action_id: actionId,
          op: event.payload.op,
          params: {},
        });
      if (fallbackAction) {
        const message = String(
          event.payload.error ||
            event.payload.reason ||
            "Server UI action failed"
        );
        emitResult(fallbackAction, UI_ACTION_STATUSES.FAILED, message);
      }
      return;
    }

    if (event.type === "UI_ACTION") {
      await processIncomingUIAction(event.payload);
      return;
    }

    const action = normalizeClientUIAction(event.payload);
    if (!action) return;

    if (event.type === "UI_ACTION_CONFIRMED") {
      if (
        pendingQueue.some(
          (item) => item.action.action_id === action.action_id
        )
      ) {
        setPending(
          pendingQueue.filter(
            (item) => item.action.action_id !== action.action_id
          )
        );
      }

      if (locallyHandledConfirmIds.has(action.action_id)) {
        locallyHandledConfirmIds.delete(action.action_id);
        return;
      }

      const awaiting = awaitingServerConfirm.get(action.action_id);
      awaitingServerConfirm.delete(action.action_id);

      const rollbackState = deepCloneValue(liveState);
      try {
        const p = getParams();
        await dispatchUIAction(awaiting?.action ?? action, p.handlers, liveState, {
          backendAlreadyExecuted: true,
          epochGuard,
        });
        markUncommittedDispatch();
        emitResult(action, UI_ACTION_STATUSES.CONFIRMED);
      } catch (err: unknown) {
        liveState = rollbackState;
        const message =
          err instanceof Error
            ? err.message
            : "Confirmed UI action sync failed";
        emitResult(action, UI_ACTION_STATUSES.FAILED, message);
      }
      return;
    }

    if (event.type === "UI_ACTION_CANCELLED") {
      awaitingServerConfirm.delete(action.action_id);
      locallyHandledConfirmIds.delete(action.action_id);
      if (
        pendingQueue.some(
          (item) => item.action.action_id === action.action_id
        )
      ) {
        setPending(
          pendingQueue.filter(
            (item) => item.action.action_id !== action.action_id
          )
        );
      }
    }
  };

  return {
    handleUIActionEvent: (event: UIActionWSEvent) =>
      enqueueTask(() => processUIActionEvent(event)),

    dispatchLocalAction: (rawAction: unknown) =>
      enqueueTask(() => processIncomingUIAction(rawAction)),

    undoLatest: () =>
      enqueueTask(async () => {
        if (undoStack.length === 0) return;
        const entry = undoStack[undoStack.length - 1];
        const nextStack = undoStack.slice(0, -1);

        const p = getParams();
        const rollbackState = deepCloneValue(liveState);
        try {
          await restoreUIUndoSnapshot(entry.snapshot, p.handlers, liveState, epochGuard);
          setUndo(nextStack);
          markUncommittedDispatch();
          p.onHumanBargeIn?.("undo");
          emitResult(entry.action, UI_ACTION_STATUSES.UNDONE, undefined, true);
        } catch (err: unknown) {
          liveState = rollbackState;
          const message =
            err instanceof Error ? err.message : "Failed to undo UI action";
          emitResult(entry.action, UI_ACTION_STATUSES.FAILED, message);
        }
      }),

    dismissUndo: () =>
      enqueueTask(() => {
        setUndo([]);
      }),

    approvePendingConfirmation: () =>
      enqueueTask(async () => {
        if (pendingQueue.length === 0) return;
        const entry = pendingQueue[0];
        setPending(pendingQueue.slice(1));

        const p = getParams();
        const { action, serverPending } = entry;

        if (serverPending) {
          p.sendUIActionConfirm?.({
            user_id: p.userId || "guest_01",
            action_id: action.action_id,
            approved: true,
          });

          if (BACKEND_MUTATING_TIER2_OP_SET.has(action.op)) {
            awaitingServerConfirm.set(action.action_id, entry);
            return;
          }

          locallyHandledConfirmIds.add(action.action_id);
          if (locallyHandledConfirmIds.size > MAX_SEEN_ACTION_IDS) {
            const oldest = locallyHandledConfirmIds.values().next().value;
            if (typeof oldest === "string") {
              locallyHandledConfirmIds.delete(oldest);
            }
          }
        }

        const rollbackState = deepCloneValue(liveState);
        try {
          await dispatchUIAction(action, p.handlers, liveState, {
            backendAlreadyExecuted: false,
            epochGuard,
          });
          markUncommittedDispatch();
          emitResult(action, UI_ACTION_STATUSES.CONFIRMED);
        } catch (err: unknown) {
          liveState = rollbackState;
          const message =
            err instanceof Error ? err.message : "Confirmed UI action failed";
          emitResult(action, UI_ACTION_STATUSES.FAILED, message);
        }
      }),

    cancelPendingConfirmation: () =>
      enqueueTask(() => {
        if (pendingQueue.length === 0) return;
        const entry = pendingQueue[0];
        setPending(pendingQueue.slice(1));

        const p = getParams();
        if (entry.serverPending) {
          p.sendUIActionConfirm?.({
            user_id: p.userId || "guest_01",
            action_id: entry.action.action_id,
            approved: false,
          });
        }
        emitResult(entry.action, UI_ACTION_STATUSES.CANCELLED);
      }),

    syncParams: (nextParams: UIActionBusParamsSnapshot) => {
      latestParams = nextParams;
      commitEpoch += 1;
      hasUncommittedDispatch = false;
      if (inFlightCount === 0) {
        syncLiveStateFromParams();
      }
    },

    onReactCommit: () => {
      commitEpoch += 1;
      hasUncommittedDispatch = false;
      if (inFlightCount === 0) {
        syncLiveStateFromParams();
      }
    },

    getInFlightCount: () => inFlightCount,
    getUndoStack: () => undoStack,
    getPendingQueue: () => pendingQueue,
    getAwaitingServerConfirmCount: () => awaitingServerConfirm.size,
    getLiveState: () => liveState,
  };
}

export function useUIActionBus(
  params: UseUIActionBusParams
): UseUIActionBusResult {
  const [undoStack, setUndoStack] = useState<UIUndoEntry[]>([]);
  const [pendingQueue, setPendingQueue] = useState<PendingUIActionEntry[]>([]);
  const [, setActionRevision] = useState(0);

  const [controller] = useState<UIActionBusController>(() =>
    createUIActionBusController({
      initialParams: params,
      onUndoStackChange: setUndoStack,
      onPendingQueueChange: setPendingQueue,
      onDispatchSettled: () => {
        setActionRevision((r) => (r + 1) & 0x7fffffff);
      },
      deferCommitToExternalSync: true,
    })
  );

  useEffect(() => {
    controller.syncParams(params);
  });

  useEffect(() => {
    const subscribe = params.subscribeUIActionEvent;
    if (!subscribe) return;
    return subscribe((event) => {
      void controller.handleUIActionEvent(event);
    });
  }, [params.subscribeUIActionEvent, controller]);

  const undoLatest = useCallback(() => {
    void controller.undoLatest();
  }, [controller]);

  const dismissUndo = useCallback(() => {
    void controller.dismissUndo();
  }, [controller]);

  const approvePendingConfirmation = useCallback(() => {
    void controller.approvePendingConfirmation();
  }, [controller]);

  const cancelPendingConfirmation = useCallback(() => {
    void controller.cancelPendingConfirmation();
  }, [controller]);

  const dispatchLocalAction = useCallback(
    async (rawAction: unknown) => {
      await controller.dispatchLocalAction(rawAction);
    },
    [controller]
  );

  return {
    undoStack,
    latestUndoEntry:
      undoStack.length > 0 ? undoStack[undoStack.length - 1] : null,
    undoCount: undoStack.length,
    pendingQueue,
    activePendingConfirmation: pendingQueue.length > 0 ? pendingQueue[0] : null,
    pendingCount: pendingQueue.length,
    undoLatest,
    dismissUndo,
    approvePendingConfirmation,
    cancelPendingConfirmation,
    dispatchLocalAction,
  };
}
