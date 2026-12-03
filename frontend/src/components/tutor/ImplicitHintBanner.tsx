import React from "react";
import { Lightbulb, Sparkles, X } from "lucide-react";
import type { ImplicitObservationPayload } from "../../types";

interface ImplicitHintBannerProps {
  observation: ImplicitObservationPayload | null;
  language: "vi" | "en";
  onAskLemma: () => void;
  onDismiss: () => void;
  compact?: boolean;
}

export const ImplicitHintBanner: React.FC<ImplicitHintBannerProps> = ({
  observation,
  language,
  onAskLemma,
  onDismiss,
  compact = false,
}) => {
  if (!observation) return null;

  const isVi = language === "vi";
  const askLabel = isVi ? "Hỏi Lemma" : "Ask Lemma";
  const dismissLabel = isVi ? "Đóng" : "Dismiss";

  return (
    <div
      data-testid="implicit-hint-banner"
      role="status"
      aria-live="polite"
      className={`rounded-xl border border-[var(--accent-border)] bg-[var(--surface-elevated)] text-[var(--ink-primary)] shadow-sm transition-colors ${
        compact ? "px-3 py-2" : "px-3 py-2.5"
      }`}
    >
      <div className="flex items-start gap-2.5">
        <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-ink)]">
          <Lightbulb className="h-3.5 w-3.5" />
        </span>

        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-2">
            <p className="truncate text-[11px] font-semibold tracking-tight text-[var(--ink-primary)]">
              {observation.title}
            </p>
            <button
              type="button"
              onClick={onDismiss}
              aria-label={dismissLabel}
              title={dismissLabel}
              className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-md text-[var(--ink-secondary)] hover:bg-[var(--accent-soft)] hover:text-[var(--ink-primary)] transition-colors"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>

          <p
            className={`mt-0.5 text-[11px] leading-snug text-[var(--ink-secondary)] ${
              compact ? "line-clamp-2" : "line-clamp-3"
            }`}
          >
            {observation.message}
          </p>

          <div className="mt-2 flex items-center gap-2">
            <button
              type="button"
              data-testid="implicit-hint-accept"
              onClick={onAskLemma}
              className="inline-flex items-center gap-1 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] px-2.5 py-1 text-[11px] font-semibold text-[var(--accent-ink)] hover:brightness-95 transition-all"
            >
              <Sparkles className="h-3 w-3" />
              <span>{askLabel}</span>
            </button>
            <button
              type="button"
              data-testid="implicit-hint-dismiss"
              onClick={onDismiss}
              className="inline-flex items-center rounded-lg px-2 py-1 text-[11px] font-medium text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink-primary)] transition-colors"
            >
              {dismissLabel}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
