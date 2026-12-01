import { getStoredAppLanguage, type AppLanguage } from "../i18n";
import type { PlayheadCommitPayload } from "../types";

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
    const rawBase = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");
    const wsBase = rawBase.replace(/^http:/, "ws:").replace(/^https:/, "wss:");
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
    } = {}
  ): void {
    this.send("PING_IDLE", {
      idleSeconds,
      ...context,
      language: context.language || getStoredAppLanguage(),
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
