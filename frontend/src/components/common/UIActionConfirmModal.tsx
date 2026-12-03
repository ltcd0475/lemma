import React, { useEffect } from "react";
import { AlertTriangle, Check, ShieldAlert, X } from "lucide-react";
import type { PendingUIActionEntry } from "../../hooks/useUIActionBus.ts";

interface UIActionConfirmModalProps {
  pending: PendingUIActionEntry | null;
  pendingCount: number;
  language: "vi" | "en";
  onApprove: () => void;
  onCancel: () => void;
}

export const UIActionConfirmModal: React.FC<UIActionConfirmModalProps> = ({
  pending,
  pendingCount,
  language,
  onApprove,
  onCancel,
}) => {
  useEffect(() => {
    if (!pending) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onCancel();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [pending, onCancel]);

  if (!pending) return null;

  const isVi = language === "vi";
  const { action, policy } = pending;
  const titleText = policy.escalatedByOverwrite
    ? isVi
      ? "Xác nhận ghi đè dữ liệu học tập"
      : "Confirm Overwriting Learner Work"
    : isVi
      ? "Xác nhận thao tác quan trọng"
      : "Confirm Destructive Action";
  const approveLabel = isVi ? "Xác nhận thực hiện" : "Confirm";
  const cancelLabel = isVi ? "Hủy" : "Cancel";
  const promptText =
    policy.confirmationPrompt ||
    action.confirmation_prompt ||
    (isVi
      ? `Bạn có chắc muốn thực hiện "${action.label || action.op}"?`
      : `Are you sure you want to perform "${action.label || action.op}"?`);

  return (
    <div
      data-testid="ui-action-confirm-modal"
      role="dialog"
      aria-modal="true"
      aria-labelledby="ui-action-confirm-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          onCancel();
        }
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#0B0D12]/45 backdrop-blur-sm p-4"
    >
      <div className="w-full max-w-md rounded-2xl border border-[var(--border-strong)] bg-[var(--surface-elevated)] text-[var(--ink-primary)] shadow-popover overflow-hidden">
        <div className="flex items-start justify-between gap-3 border-b border-[var(--border-hairline)] bg-[var(--surface-subtle)] px-5 py-4">
          <div className="flex items-start gap-3 min-w-0">
            <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-[#FECDD3] bg-[#FFF1F2] text-[#BE123C]">
              {policy.escalatedByOverwrite ? (
                <AlertTriangle className="h-4 w-4" strokeWidth={1.9} />
              ) : (
                <ShieldAlert className="h-4 w-4" strokeWidth={1.9} />
              )}
            </span>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h3
                  id="ui-action-confirm-title"
                  className="text-sm font-bold text-[var(--ink-primary)] tracking-[-0.015em]"
                >
                  {titleText}
                </h3>
                {pendingCount > 1 && (
                  <span className="px-1.5 py-0.5 rounded-full bg-[var(--surface-muted)] text-[10px] font-mono tabular-nums font-semibold text-[var(--ink-secondary)]">
                    1/{pendingCount}
                  </span>
                )}
              </div>
              <p className="mt-0.5 text-xs font-semibold text-[var(--ink-secondary)] truncate">
                {action.label || action.op}
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onCancel}
            aria-label={cancelLabel}
            className="rounded-lg p-1 text-[var(--ink-muted)] hover:bg-[var(--surface-muted)] hover:text-[var(--ink-primary)] transition-colors"
          >
            <X className="h-4 w-4" strokeWidth={1.8} />
          </button>
        </div>

        <div className="px-5 py-4 space-y-3 text-xs">
          <p className="leading-relaxed text-[var(--ink-primary)] font-medium">
            {promptText}
          </p>

          {action.target_summary && (
            <div className="rounded-xl border border-[var(--border-hairline)] bg-[var(--surface-subtle)] px-3 py-2 text-[11px] text-[var(--ink-secondary)]">
              <span className="font-semibold text-[var(--ink-primary)]">
                {isVi ? "Đối tượng:" : "Target:"}{" "}
              </span>
              <span className="font-mono break-all">{action.target_summary}</span>
            </div>
          )}

          {action.reason && (
            <p className="text-[11px] leading-relaxed text-[var(--ink-muted)]">
              <span className="font-semibold text-[var(--ink-secondary)]">
                {isVi ? "Lý do:" : "Reason:"}{" "}
              </span>
              {action.reason}
            </p>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-[var(--border-hairline)] bg-[var(--surface-subtle)] px-5 py-3">
          <button
            type="button"
            data-testid="ui-action-confirm-cancel"
            onClick={onCancel}
            className="rounded-xl border border-[var(--border-strong)] bg-[var(--surface-elevated)] hover:bg-[var(--surface-muted)] px-3.5 py-2 text-xs font-semibold text-[var(--ink-primary)] transition-colors"
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            data-testid="ui-action-confirm-approve"
            onClick={onApprove}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#BE123C] hover:bg-[#9F1239] px-4 py-2 text-xs font-semibold text-white transition-colors"
          >
            <Check className="h-3.5 w-3.5" strokeWidth={2.2} />
            <span>{approveLabel}</span>
          </button>
        </div>
      </div>
    </div>
  );
};
