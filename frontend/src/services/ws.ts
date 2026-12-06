import { getStoredAppLanguage, type AppLanguage } from "../i18n";
import type {
  ImplicitObservationPayload,
  LiveWorkspaceTelemetry,
  PlayheadCommitPayload,
  TelemetrySignalPayload,
  UIActionConfirmPayload,
  UIActionErrorPayload,
  UIActionPayload,
  UIActionResultPayload,
  UIActionWSEvent,
} from "../types";

export interface WebSocketMessage {
  type: string;
  session_id?: string;
  payload?: any;
}

type MessageHandler = (message: WebSocketMessage) => void;

class WebSocketClient {
  private ws: WebSocket | null = null;
  private url: string;
  private handlers: Set<MessageHandler> = new Set();
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private isExplicitlyClosed = false;
  private pendingQueue: Array<{ type: string; payload: Record<string, unknown> }> = [];

  constructor(sessionId: string) {
    const configuredBase = import.meta.env?.VITE_API_BASE_URL;
    const isNonLocalWebHost =
      typeof window !== "undefined" &&
      !["localhost", "127.0.0.1", "[::1]", ""].includes(window.location.hostname);
    const rawBase = (
      configuredBase
        ? configuredBase
        : isNonLocalWebHost
          ? ""
          : "http://localhost:8000"
    ).replace(/\/+$/, "");
    // An empty base (VITE_API_BASE_URL="/" or non-local web host) uses the page's own origin.
    const httpBase = rawBase || window.location.origin;
    const wsBase = httpBase.replace(/^http:/, "ws:").replace(/^https:/, "wss:");
    this.url = `${wsBase}/api/ws/session/${sessionId}`;
  }

  public connect(): void {
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
      return;
    }

    this.isExplicitlyClosed = false;

    try {
      this.ws = new WebSocket(this.url);

      this.ws.onopen = () => {
        while (this.pendingQueue.length > 0) {
          const item = this.pendingQueue.shift();
          if (item && this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.send(JSON.stringify(item));
          }
        }
      };

      this.ws.onmessage = (event) => {
        try {
          const parsed = JSON.parse(event.data);
          this.handlers.forEach((h) => h(parsed));
        } catch (err) {
          console.warn("[WS] Non-JSON message received:", event.data, err);
        }
      };

      this.ws.onclose = () => {
        if (!this.isExplicitlyClosed) {
          if (this.reconnectTimer) {
            clearTimeout(this.reconnectTimer);
          }
          this.reconnectTimer = setTimeout(() => this.connect(), 3000);
        }
      };

      this.ws.onerror = (err) => {
        console.warn("[WS] WebSocket error:", err);
      };
    } catch (err) {
      console.error("[WS] Failed to create WebSocket connection:", err);
    }
  }

  public subscribe(handler: MessageHandler): () => void {
    this.handlers.add(handler);
    return () => {
      this.handlers.delete(handler);
    };
  }

  public onImplicitObservation(
    handler: (payload: ImplicitObservationPayload, sessionId?: string) => void
  ): () => void {
    return this.subscribe((message) => {
      if (message.type !== "IMPLICIT_OBSERVATION" || !message.payload) return;
      handler(message.payload as ImplicitObservationPayload, message.session_id);
    });
  }

  public onUIActionEvent(handler: (event: UIActionWSEvent) => void): () => void {
    return this.subscribe((message) => {
      if (
        message.type === "UI_ACTION" ||
        message.type === "UI_ACTION_CONFIRMED" ||
        message.type === "UI_ACTION_CANCELLED"
      ) {
        if (!message.payload || typeof message.payload !== "object") return;
        handler({
          type: message.type,
          session_id: message.session_id,
          payload: message.payload as UIActionPayload,
        });
        return;
      }
      if (
        (message.type === "CHAT_STREAM_EVENT" || message.type === "LESSON_EVENT") &&
        message.payload?.kind === "ui_action"
      ) {
        const inner =
          message.payload?.payload?.ui_action ??
          message.payload?.payload ??
          message.payload?.ui_action;
        if (inner && typeof inner === "object" && "op" in inner) {
          handler({
            type: "UI_ACTION",
            session_id: message.session_id,
            payload: inner as UIActionPayload,
          });
        }
        return;
      }
      if (
        message.type === "ERROR" &&
        message.payload &&
        typeof message.payload === "object" &&
        typeof message.payload.action_id === "string" &&
        message.payload.action_id.trim()
      ) {
        handler({
          type: "UI_ACTION_ERROR",
          session_id: message.session_id,
          payload: message.payload as UIActionErrorPayload,
        });
        return;
      }
      if (
        message.type === "CHAT_RESPONSE" &&
        Array.isArray(message.payload?.metadata?.ui_actions)
      ) {
        for (const inner of message.payload.metadata.ui_actions) {
          if (inner && typeof inner === "object" && "op" in inner) {
            handler({
              type: "UI_ACTION",
              session_id: message.session_id,
              payload: inner as UIActionPayload,
            });
          }
        }
        return;
      }
      if (
        (message.type === "CHAT_STREAM_EVENT" || message.type === "LESSON_EVENT") &&
        message.payload?.kind === "final" &&
        Array.isArray(message.payload?.payload?.ui_actions)
      ) {
        for (const inner of message.payload.payload.ui_actions) {
          if (inner && typeof inner === "object" && "op" in inner) {
            handler({
              type: "UI_ACTION",
              session_id: message.session_id,
              payload: inner as UIActionPayload,
            });
          }
        }
      }
    });
  }

  public send(type: string, payload: Record<string, unknown> = {}): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type, payload }));
    } else {
      this.pendingQueue.push({ type, payload });
      if (!this.ws || this.ws.readyState === WebSocket.CLOSED) {
        this.connect();
      }
    }
  }

  public sendIdlePing(
    idleSeconds: number = 20,
    context: {
      target_file?: string;
      target_section?: string;
      course_id?: string;
      user_id?: string;
      language?: AppLanguage;
      reason?: string;
      interaction_count?: number;
      draft_velocity_cpm?: number;
      draft_delta_60s?: number;
      tab_switches_60s?: number;
      is_chat_composing?: boolean;
      course_view_mode?: "course" | "section";
    } = {}
  ): void {
    this.send("PING_IDLE", {
      idleSeconds,
      ...context,
      language: context.language || getStoredAppLanguage(),
    });
  }

  public sendHumanBargeIn(reason: string = "human_barge_in", userId?: string): void {
    this.send("HUMAN_BARGE_IN", {
      reason,
      timestamp: Date.now(),
      ...(userId ? { user_id: userId } : {}),
    });
  }

  public sendWidgetChange(
    widgetId: string,
    values: Record<string, unknown>,
    options?: {
      settled?: boolean;
      target_file?: string;
      target_section?: string;
      user_id?: string;
      sim_meta?: Record<string, unknown>;
      sim_card_id?: string;
      board_context?: Record<string, unknown>;
      language?: AppLanguage;
    }
  ): void {
    this.send("WIDGET_CHANGE", {
      widget_id: widgetId,
      values,
      ...(options || {}),
      language: options?.language || getStoredAppLanguage(),
    });
  }

  public sendScratchpadWatch(payload: {
    user_id: string;
    target_file: string;
    target_section: string;
    sheet_id: string;
    items: unknown[];
    annotated_image_b64?: string;
    board_context?: Record<string, unknown>;
    language?: AppLanguage;
  }): void {
    this.send("SCRATCHPAD_WATCH", {
      user_id: payload.user_id || "guest_01",
      target_file: payload.target_file || "",
      target_section: payload.target_section || "",
      sheet_id: payload.sheet_id,
      items: payload.items,
      annotated_image_b64: payload.annotated_image_b64 || "",
      board_context: payload.board_context || {},
      language: payload.language || getStoredAppLanguage(),
    });
  }

  public sendCheckpointStruggle(
    targetFile: string,
    targetSection: string,
    userId: string = "guest_01",
    language?: AppLanguage
  ): void {
    this.send("CHECKPOINT_STRUGGLE", {
      user_id: userId,
      target_file: targetFile,
      target_section: targetSection,
      language: language || getStoredAppLanguage(),
    });
  }

  public sendInterruptLesson(userId: string = "guest_01"): void {
    this.send("INTERRUPT_LESSON", { user_id: userId });
  }

  public sendPrioritizeSection(targetFile: string, targetSection: string): void {
    this.send("PRIORITIZE_SECTION", {
      target_file: targetFile,
      target_section: targetSection,
    });
  }

  public sendStreamLesson(
    targetFile: string,
    targetSection: string,
    options: {
      userId?: string;
      stepData?: Record<string, unknown>;
      prerequisiteMode?: "auto" | "skip" | "bridge";
      depthMode?: "deep" | "express";
      interactive?: boolean;
      language?: AppLanguage;
      workspace_telemetry?: LiveWorkspaceTelemetry | null;
    } = {}
  ): void {
    const resolvedDepth = options.depthMode || "deep";
    const resolvedLang = options.language || getStoredAppLanguage();
    this.send("STREAM_LESSON", {
      user_id: options.userId || "guest_01",
      target_file: targetFile,
      target_section: targetSection,
      prerequisite_mode: options.prerequisiteMode || "auto",
      depth_mode: resolvedDepth,
      interactive: options.interactive ?? true,
      language: resolvedLang,
      step_data: {
        ...(options.stepData || { step_title: targetSection }),
        depth_mode: resolvedDepth,
      },
      ...(options.workspace_telemetry ? { workspace_telemetry: options.workspace_telemetry } : {}),
    });
  }

  public sendResumeLesson(
    targetFile: string,
    targetSection: string,
    options: {
      userId?: string;
      studentReply?: string;
      action?: "answer" | "continue";
      selectedBox?: number[] | null;
      boardAnswer?: string;
      language?: AppLanguage;
      playhead_commit?: PlayheadCommitPayload;
      workspace_telemetry?: LiveWorkspaceTelemetry | null;
    } = {}
  ): void {
    this.send("RESUME_LESSON", {
      user_id: options.userId || "guest_01",
      target_file: targetFile,
      target_section: targetSection,
      student_reply: options.studentReply || "",
      action: options.action || "answer",
      selected_box: options.selectedBox || undefined,
      board_answer: options.boardAnswer || "",
      language: options.language || getStoredAppLanguage(),
      ...(options.playhead_commit ? { playhead_commit: options.playhead_commit } : {}),
      ...(options.workspace_telemetry ? { workspace_telemetry: options.workspace_telemetry } : {}),
    });
  }

  public sendPopStackFrame(
    targetFile: string,
    targetSection: string,
    options: { userId?: string; resumeLesson?: boolean; language?: AppLanguage } = {}
  ): void {
    this.send("POP_STACK_FRAME", {
      user_id: options.userId || "guest_01",
      target_file: targetFile,
      target_section: targetSection,
      resume_lesson: options.resumeLesson ?? false,
      language: options.language || getStoredAppLanguage(),
    });
  }

  public sendChatStream(payload: {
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
  }): void {
    this.send("CHAT_STREAM", {
      query: payload.query,
      user_id: payload.user_id || "guest_01",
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
    });
  }

  public sendWorkspaceTelemetry(
    userId: string,
    snapshot: LiveWorkspaceTelemetry
  ): void {
    const payload = {
      user_id: userId || snapshot.user_id || "guest_01",
      workspace_telemetry: snapshot,
    };
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: "WORKSPACE_TELEMETRY", payload }));
      return;
    }
    const existingIdx = this.pendingQueue.findIndex(
      (item) => item.type === "WORKSPACE_TELEMETRY"
    );
    if (existingIdx >= 0) {
      this.pendingQueue[existingIdx] = { type: "WORKSPACE_TELEMETRY", payload };
    } else {
      this.pendingQueue.push({ type: "WORKSPACE_TELEMETRY", payload });
    }
    if (!this.ws || this.ws.readyState === WebSocket.CLOSED) {
      this.connect();
    }
  }

  public sendTelemetrySignal(payload: TelemetrySignalPayload): void {
    this.send("TELEMETRY_SIGNAL", {
      ...payload,
      user_id: payload.user_id || "guest_01",
    });
  }

  public sendUIActionConfirm(payload: UIActionConfirmPayload): void {
    this.send("UI_ACTION_CONFIRM", {
      ...payload,
      user_id: payload.user_id || "guest_01",
    });
  }

  public sendUIActionResult(payload: UIActionResultPayload): void {
    this.send("UI_ACTION_RESULT", {
      ...payload,
      user_id: payload.user_id || "guest_01",
    });
  }

  public sendAmbientCopilotToggle(enabled: boolean, userId?: string): void {
    this.send("AMBIENT_COPILOT_TOGGLE", {
      enabled: Boolean(enabled),
      ...(userId ? { user_id: userId } : {}),
    });
  }

  public disconnect(): void {
    this.isExplicitlyClosed = true;
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.pendingQueue = [];
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
  }

  public get isConnected(): boolean {
    return this.ws !== null && this.ws.readyState === WebSocket.OPEN;
  }
}

export const createWebSocketClient = (sessionId: string) => new WebSocketClient(sessionId);
