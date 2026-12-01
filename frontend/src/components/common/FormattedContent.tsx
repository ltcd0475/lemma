import React from "react";
import { ArrowUpRight, BookmarkCheck, Presentation } from "lucide-react";
import { autoWrapBareLatex } from "../../utils/latexHeal";
import { KatexMath } from "./KatexMath";
import { useI18n } from "../../i18n";

interface FormattedContentProps {
  content: string;
  className?: string;
  onFocusBoardItem?: (itemId: string) => void;
  stepLabels?: Record<string, string>;
  highlights?: string[];
}

function escapeRegExp(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function renderHighlightedPlainText(
  text: string,
  keyPrefix: string,
  highlights?: string[]
): React.ReactNode {
  const valid = (highlights || [])
    .map((h) => h.trim())
    .filter((h) => h.length >= 3)
    .sort((a, b) => b.length - a.length);
  if (!valid.length || !text) return text;
  const pat = new RegExp(`(${valid.map(escapeRegExp).join("|")})`, "gi");
  const chunks = text.split(pat);
  if (chunks.length <= 1) return text;
  return chunks.map((chunk, idx) => {
    if (!chunk) return null;
    const isHit = valid.some((v) => v.toLowerCase() === chunk.toLowerCase());
    if (!isHit) {
      return <React.Fragment key={`${keyPrefix}_p_${idx}`}>{chunk}</React.Fragment>;
    }
    return (
      <mark
        key={`${keyPrefix}_m_${idx}`}
        className="px-1 py-0.5 rounded bg-amber-300/40 text-[var(--ink-primary)] border-b border-amber-500/50"
      >
        {chunk}
      </mark>
    );
  });
}

function renderInline(
  text: string,
  keyPrefix: string,
  onFocusBoardItem?: (itemId: string) => void,
  stepLabels?: Record<string, string>,
  tx: (vi: string, en: string) => string = (vi) => vi,
  highlights?: string[]
): React.ReactNode[] {
  const tokenRegex =
    /(`[^`]+`|\*\*(?:(?!\*\*).)+\*\*|\$[^$\n]+\$|\[[^\]]+\]\(board:[a-zA-Z0-9_:-]+\)|\[\[REF:[a-zA-Z0-9_:-]+\]\])/g;
  const parts = text.split(tokenRegex);

  return parts.map((part, idx) => {
    const key = `${keyPrefix}_${idx}`;
    const boardLinkMatch = part.match(/^\[([^\]]+)\]\(board:([a-zA-Z0-9_:-]+)\)$/);
    const legacyRefMatch = !boardLinkMatch ? part.match(/^\[\[REF:([a-zA-Z0-9_:-]+)\]\]$/) : null;
    if (boardLinkMatch || legacyRefMatch) {
      const refId = boardLinkMatch ? boardLinkMatch[2] : legacyRefMatch![1];
      const rawLinkText = boardLinkMatch ? boardLinkMatch[1].replace(/^↗\s*/, "").trim() : "";
      const friendlyFallback =
        rawLinkText && !rawLinkText.startsWith("#")
          ? rawLinkText
          : refId.startsWith("blank_") || refId.startsWith("ex_")
            ? tx("Câu hỏi trên bảng", "Board Question")
            : `#${refId}`;
      const pillLabel = stepLabels?.[refId] || friendlyFallback;
      if (onFocusBoardItem) {
        return (
          <button
            key={key}
            type="button"
            onClick={() => onFocusBoardItem(refId)}
            className="inline-flex items-center gap-1 px-2 py-0.5 mx-1 rounded-md bg-[#EFF6FF] hover:bg-[#1D4ED8] text-[11px] font-semibold text-[#1D4ED8] hover:text-white align-middle transition-colors"
            title={tx(`Nhảy tới ${pillLabel} trên bảng`, `Jump to ${pillLabel} on board`)}
          >
            <ArrowUpRight className="w-3 h-3 shrink-0" strokeWidth={2} />
            <span>{pillLabel}</span>
          </button>
        );
      }
      return (
        <span
          key={key}
          className="inline-flex items-center gap-1 px-2 py-0.5 mx-0.5 rounded-md bg-[var(--accent-soft)] text-[11px] font-semibold text-[var(--accent-ink)] align-middle"
        >
          <span>{pillLabel}</span>
        </span>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code
          key={key}
          className="px-1 py-0.5 rounded bg-[var(--accent-soft)]/80 font-mono text-[0.88em] text-[var(--accent-ink)]"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={key} className="font-semibold text-[var(--ink-primary)]">
          {renderInline(part.slice(2, -2), `${key}_b`, onFocusBoardItem, stepLabels, tx, highlights)}
        </strong>
      );
    }
    if (part.startsWith("$") && part.endsWith("$") && part.length > 2) {
      return (
        <span
          key={key}
          className="inline-block px-0.5 mx-0.5 text-[var(--ink-primary)] align-middle"
        >
          <KatexMath tex={part.slice(1, -1)} />
        </span>
      );
    }
    return <React.Fragment key={key}>{renderHighlightedPlainText(part, key, highlights)}</React.Fragment>;
  });
}

export const FormattedContent: React.FC<FormattedContentProps> = ({
  content,
  className = "",
  onFocusBoardItem,
  stepLabels,
  highlights,
}) => {
  const { tx } = useI18n();
  if (!content) return null;

  const normalizedContent = autoWrapBareLatex(content);
  // Split by fenced code blocks and $$...$$ display math blocks first
  const blockRegex = /(```[\s\S]*?```|\$\$[\s\S]*?\$\$)/g;
  const segments = normalizedContent.split(blockRegex);

  return (
    <div className={`space-y-2.5 leading-relaxed text-[#1E2430] max-w-[70ch] ${className}`}>
      {segments.map((segment, segIdx) => {
        if (!segment.trim()) return null;

        if (segment.startsWith("```") && segment.endsWith("```")) {
          const inner = segment.slice(3, -3);
          const firstNewline = inner.indexOf("\n");
          const codeBody = firstNewline !== -1 ? inner.slice(firstNewline + 1) : inner;
          return (
            <pre
              key={`code_${segIdx}`}
              className="p-3.5 rounded-xl bg-[#0B0D12] border border-[#1E293B] font-mono text-xs text-[#F8FAFC] overflow-x-auto"
            >
              <code>{codeBody.trim()}</code>
            </pre>
          );
        }

        if (segment.startsWith("$$") && segment.endsWith("$$")) {
          const mathBody = segment.slice(2, -2);
          return (
            <div
              key={`math_${segIdx}`}
              className="my-1.5 py-1 text-center text-sm text-[#0B0D12] overflow-x-auto"
            >
              <KatexMath tex={mathBody} displayMode />
            </div>
          );
        }

        const lines = segment.split("\n");
        return (
          <div key={`text_${segIdx}`} className="space-y-1.5">
            {lines.map((line, lineIdx) => {
              const trimmed = line.trim();
              const k = `${segIdx}_${lineIdx}`;
              if (!trimmed) return <div key={k} className="h-1" />;

              if (trimmed.startsWith("> [BOARD_SESSION]")) {
                const rawCard = trimmed.slice("> [BOARD_SESSION]".length).trim();
                const takeIdx = rawCard.indexOf(" || ");
                const headAndPills = takeIdx !== -1 ? rawCard.slice(0, takeIdx) : rawCard;
                const takeawayText = takeIdx !== -1 ? rawCard.slice(takeIdx + 4).trim() : "";
                const pipeIdx = headAndPills.indexOf(" | ");
                const boardTitle = (pipeIdx !== -1 ? headAndPills.slice(0, pipeIdx) : "").trim();
                const pillsPart = (pipeIdx !== -1 ? headAndPills.slice(pipeIdx + 3) : headAndPills).trim();
                return (
                  <div
                    key={k}
                    className="my-2 rounded-xl bg-[var(--surface-subtle)]/65 border border-[var(--border-hairline)] px-3.5 py-2.5 space-y-1.5"
                  >
                    <div className="flex items-center gap-1.5 text-[11px] font-semibold text-[var(--ink-primary)]">
                      <Presentation className="w-3.5 h-3.5 text-[var(--accent-ink)] shrink-0" strokeWidth={1.75} />
                      <span className="truncate">{boardTitle || tx("Phiên giảng trên bảng", "Board Walkthrough")}</span>
                    </div>
                    {pillsPart && (
                      <div className="flex flex-wrap items-center gap-y-1 text-xs leading-relaxed text-[var(--ink-secondary)]">
                        {renderInline(pillsPart, `${k}_pills`, onFocusBoardItem, stepLabels, tx, highlights)}
                      </div>
                    )}
                    {takeawayText && (
                      <div className="pt-1.5 border-t border-[var(--border-hairline)] flex items-start gap-1.5 text-[11px] text-[var(--ink-secondary)] leading-relaxed">
                        <BookmarkCheck className="w-3.5 h-3.5 text-[var(--accent-ink)] shrink-0 mt-0.5" strokeWidth={1.75} />
                        <div className="min-w-0 flex-1">
                          {renderInline(takeawayText, `${k}_tk`, onFocusBoardItem, stepLabels, tx, highlights)}
                        </div>
                      </div>
                    )}
                  </div>
                );
              }
              if (trimmed === "---" || trimmed === "***") {
                return <hr key={k} className="border-[var(--border-hairline)] my-2" />;
              }
              if (trimmed.startsWith("### ")) {
                const headingText = trimmed.slice(4);
                const isBridge =
                  headingText.includes("Bổ trợ") ||
                  headingText.includes("Bridge") ||
                  headingText.includes("Remediation");
                return (
                  <h4
                    key={k}
                    className={`text-sm font-semibold pt-1.5 tracking-[-0.01em] ${
                      isBridge
                        ? "text-[var(--accent-ink)] px-2.5 py-1 rounded-lg bg-[var(--accent-soft)] border border-[var(--border-hairline)]"
                        : "text-[var(--ink-primary)]"
                    }`}
                  >
                    {renderInline(headingText, k, onFocusBoardItem, stepLabels, tx, highlights)}
                  </h4>
                );
              }
              if (trimmed.startsWith("## ")) {
                return (
                  <h3 key={k} className="text-[15px] font-semibold text-[var(--ink-primary)] tracking-[-0.015em] pt-1.5">
                    {renderInline(trimmed.slice(3), k, onFocusBoardItem, stepLabels, tx, highlights)}
                  </h3>
                );
              }
              if (trimmed.startsWith("# ")) {
                return (
                  <h2 key={k} className="text-base font-semibold text-[var(--ink-primary)] tracking-[-0.02em] pt-2">
                    {renderInline(trimmed.slice(2), k, onFocusBoardItem, stepLabels, tx, highlights)}
                  </h2>
                );
              }
              if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
                return (
                  <div key={k} className="flex items-start gap-2 pl-2">
                    <span className="text-[var(--accent-ink)] font-bold mt-0.5 select-none">•</span>
                    <div className="flex-1">{renderInline(trimmed.slice(2), k, onFocusBoardItem, stepLabels, tx, highlights)}</div>
                  </div>
                );
              }
              if (/^\d+\.\s+/.test(trimmed)) {
                const match = trimmed.match(/^(\d+\.)\s+(.*)$/);
                if (match) {
                  return (
                    <div key={k} className="flex items-start gap-2 pl-2">
                      <span className="text-[var(--accent-ink)] font-mono font-medium text-xs tabular-nums">
                        {match[1]}
                      </span>
                      <div className="flex-1">{renderInline(match[2], k, onFocusBoardItem, stepLabels, tx, highlights)}</div>
                    </div>
                  );
                }
              }

              return (
                <p key={k} className="text-pretty">
                  {renderInline(line, k, onFocusBoardItem, stepLabels, tx, highlights)}
                </p>
              );
            })}
          </div>
        );
      })}
    </div>
  );
};
