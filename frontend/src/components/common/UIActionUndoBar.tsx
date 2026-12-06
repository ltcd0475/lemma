import React from "react";
import { RotateCcw, Sparkles, Square, X } from "lucide-react";
import type { UIUndoEntry } from "../../types";

interface UIActionUndoBarProps {
  entry: UIUndoEntry | null;
  undoCount: number;
  language: "vi" | "en";
  isContinuationActive?: boolean;
  onStopContinuation?: () => void;
  onUndo: () => void;
  onDismiss: () => void;
}

const AUTO_HIDE_MS = 10_000;

export const UIActionUndoBar: React.FC<UIActionUndoBarProps> = ({
  entry,
  undoCount,
  language,
  isContinuationActive = false,
  onStopContinuation,
  onUndo,
  onDismiss,
}) => {
  const [autoHiddenActionId, setAutoHiddenActionId] = React.useState<string>("");
  const [isHovered, setIsHovered] = React.useState(false);
  const actionId = entry?.action.action_id || "";

  React.useEffect(() => {
    if (!actionId || isContinuationActive || isHovered || autoHiddenActionId === actionId) {
      return;
    }
    const timer = window.setTimeout(() => {
      setAutoHiddenActionId(actionId);
    }, AUTO_HIDE_MS);
    return () => window.clearTimeout(timer);
  }, [actionId, isContinuationActive, isHovered, autoHiddenActionId]);

  if (!entry || (!isContinuationActive && autoHiddenActionId === actionId)) return null;

  const isVi = language === "vi";
  const undoLabel = isVi ? "Hoàn tác" : "Undo";
  const stopLabel = isVi ? "Dừng" : "Stop";
  const dismissLabel = isVi ? "Đóng" : "Dismiss";
  const appliedPrefix = isVi ? "Gia sư đã thực hiện:" : "Tutor applied:";
  const actionLabel = entry.action.label || entry.action.op;
  const hopIndex = entry.action.hop_index ?? 0;
  const maxHops = entry.action.max_hops ?? 3;

  return (
    <div
      data-testid="ui-action-undo-bar"
      role="status"
      aria-live="polite"
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
      className="fixed top-16 right-4 sm:right-5 z-40 w-[min(440px,calc(100vw-2rem))] rounded-2xl border border-[var(--border-strong)] bg-[var(--surface-elevated)]/95 backdrop-blur-md text-[var(--ink-primary)] shadow-popover px-3.5 py-2.5 transition-all"
    >
      <div className="flex items-center gap-2.5">
        <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-ink)]">
          <Sparkles className="h-3.5 w-3.5" strokeWidth={1.8} />
        </span>

        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-[var(--ink-muted)]">
              {appliedPrefix}
            </span>
            {hopIndex > 0 && (
              <span className="px-1.5 py-0.5 rounded-full bg-[var(--surface-subtle)] border border-[var(--border-hairline)] text-[10px] font-mono tabular-nums font-semibold text-[var(--accent-ink)]">
                {isVi ? `Bước ${hopIndex}/${maxHops}` : `Step ${hopIndex}/${maxHops}`}
              </span>
            )}
            {undoCount > 1 && (
              <span className="px-1.5 py-0.5 rounded-full bg-[var(--accent-soft)] border border-[var(--accent-border)] text-[10px] font-mono tabular-nums font-semibold text-[var(--accent-ink)]">
                {undoCount}
              </span>
            )}
          </div>
          <p className="truncate text-xs font-semibold text-[var(--ink-primary)]">
            {actionLabel}
          </p>
          {entry.action.reason && (
            <p className="truncate text-[11px] text-[var(--ink-secondary)]">
              {entry.action.reason}
            </p>
          )}
        </div>

        <div className="flex items-center gap-1 shrink-0">
          {isContinuationActive && onStopContinuation && (
            <button
              type="button"
              data-testid="ui-action-stop-loop-btn"
              onClick={onStopContinuation}
              className="inline-flex items-center gap-1 rounded-xl border border-[#FECDD3] bg-[#FFF1F2] hover:bg-[#BE123C] px-2.5 py-1.5 text-xs font-semibold text-[#BE123C] hover:text-white transition-colors"
            >
              <Square className="h-3 w-3 fill-current" />
              <span>{stopLabel}</span>
            </button>
          )}
          <button
            type="button"
            data-testid="ui-action-undo-btn"
            onClick={onUndo}
            className="inline-flex items-center gap-1 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] hover:bg-[var(--accent-primary)] px-2.5 py-1.5 text-xs font-semibold text-[var(--accent-ink)] hover:text-white transition-colors"
          >
            <RotateCcw className="h-3.5 w-3.5" strokeWidth={2} />
            <span>{undoLabel}</span>
          </button>
          <button
            type="button"
            data-testid="ui-action-undo-dismiss"
            onClick={onDismiss}
            aria-label={dismissLabel}
            title={dismissLabel}
            className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-[var(--ink-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink-primary)] transition-colors"
          >
            <X className="h-3.5 w-3.5" strokeWidth={1.8} />
          </button>
        </div>
      </div>
    </div>
  );
};
