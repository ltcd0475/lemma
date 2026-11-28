import React from "react";
import { ArrowUpRight } from "lucide-react";
import { KatexMath } from "./KatexMath";
import { useI18n } from "../../i18n";

interface FormattedContentProps {
  content: string;
  className?: string;
  onFocusBoardItem?: (itemId: string) => void;
  stepLabels?: Record<string, string>;
}

const BARE_LATEX_SEG_SPLIT = /(\$\$[\s\S]*?\$\$|\$[^$\n]+\$|`[^`]+`|\[[^\]]+\]\(board:[^)]+\)|\[\[REF:[a-zA-Z0-9_:-]+\]\])/g;
const BARE_LATEX_PAREN_RE = /\(([^()\n]*\\[a-zA-Z]{2,}[^()\n]*)\)/g;
const BARE_LATEX_CMD_RE =
  /(?<![\\$a-zA-Z0-9])(\\(?:lambda|sigma|Sigma|Delta|Gamma|Omega|Theta|Phi|Psi|alpha|beta|gamma|delta|epsilon|varepsilon|theta|phi|psi|omega|mu|nu|rho|tau|pi|det|dim|rank|ker|tr|trace|diag|frac|sqrt|sum|prod|int|mathbf|mathrm|mathcal|mathbb|text|textbf|vec|hat|bar|tilde|neq|ne|leq|le|geq|ge|approx|equiv|sim|cdot|times|pm|mp|infty|partial|nabla|forall|exists|in|notin|subset|subseteq|cup|cap|rightarrow|Rightarrow|implies|iff|to|leftarrow|Leftarrow)(?![a-zA-Z])(?:\{[^{}\n]*\}|_[a-zA-Z0-9{}]+|\^[a-zA-Z0-9{}]+)*)/g;

function autoWrapBareLatex(raw: string): string {
  if (!raw || !raw.includes("\\")) return raw;
  const parts = raw.split(BARE_LATEX_SEG_SPLIT);
  const out: string[] = [];
  for (const seg of parts) {
    if (!seg) continue;
    if (
      (seg.startsWith("$$") && seg.endsWith("$$")) ||
      (seg.startsWith("$") && seg.endsWith("$")) ||
      (seg.startsWith("`") && seg.endsWith("`")) ||
      (seg.includes("(board:") && seg.endsWith(")")) ||
      (seg.startsWith("[[REF:") && seg.endsWith("]]"))
    ) {
      out.push(seg);
      continue;
    }
    const parenWrapped = seg.replace(BARE_LATEX_PAREN_RE, (_m, inner: string) => `$(${inner})$`);
    const subParts = parenWrapped.split(/(\$[^$\n]+\$)/g);
    let wrappedSeg = subParts
      .filter(Boolean)
      .map((sub) =>
        sub.startsWith("$") && sub.endsWith("$")
          ? sub
          : sub.replace(BARE_LATEX_CMD_RE, (_m, cmd: string) => `$${cmd}$`)
      )
      .join("");
    for (let pass = 0; pass < 6; pass += 1) {
      const next = wrappedSeg.replace(
        /\$([^$\n]+)\$([\s0-9=<>+\-*/^_:|()[\]]*)\$([^$\n]+)\$/g,
        (_m, left: string, mid: string, right: string) => `$${left}${mid}${right}$`
      );
      if (next === wrappedSeg) break;
      wrappedSeg = next;
    }
    wrappedSeg = wrappedSeg.replace(
      /\$([^$\n]*\\[^$\n]*)\$(\s*(?:=|<=|>=|<|>)\s*-?[0-9]+(?:\s*,\s*-?[0-9]+)*)(?![a-zA-ZÀ-ỹ0-9])/g,
      (_m, tex: string, tail: string) => `$${tex}${tail}$`
    );
    out.push(wrappedSeg);
  }
  return out.join("");
}

function renderInline(
  text: string,
  keyPrefix: string,
  onFocusBoardItem?: (itemId: string) => void,
  stepLabels?: Record<string, string>,
  tx: (vi: string, en: string) => string = (vi) => vi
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
          className="inline-flex items-center gap-1 px-2 py-0.5 mx-0.5 rounded-md bg-[#EFF6FF] text-[11px] font-semibold text-[#1D4ED8] align-middle"
        >
          <span>{pillLabel}</span>
        </span>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code
          key={key}
          className="px-1 py-0.5 rounded bg-[#EFF6FF]/70 font-mono text-[0.88em] text-[#1D4ED8]"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={key} className="font-semibold text-[#0B0D12]">
          {renderInline(part.slice(2, -2), `${key}_b`, onFocusBoardItem, stepLabels, tx)}
        </strong>
      );
    }
    if (part.startsWith("$") && part.endsWith("$") && part.length > 2) {
      return (
        <span
          key={key}
          className="inline-block px-0.5 mx-0.5 text-[#0B0D12] align-middle"
        >
          <KatexMath tex={part.slice(1, -1)} />
        </span>
      );
    }
    return <React.Fragment key={key}>{part}</React.Fragment>;
  });
}

export const FormattedContent: React.FC<FormattedContentProps> = ({
  content,
  className = "",
  onFocusBoardItem,
  stepLabels,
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

              if (trimmed === "---" || trimmed === "***") {
                return <hr key={k} className="border-[#E2E7F0] my-2" />;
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
                        ? "text-[#1E3A8A] px-2.5 py-1 rounded-lg bg-[#EFF6FF] border border-[#BFDBFE]"
                        : "text-[#0B0D12]"
                    }`}
                  >
                    {renderInline(headingText, k, onFocusBoardItem, stepLabels, tx)}
                  </h4>
                );
              }
              if (trimmed.startsWith("## ")) {
                return (
                  <h3 key={k} className="text-[15px] font-bold text-[#0B0D12] tracking-[-0.015em] pt-1.5">
                    {renderInline(trimmed.slice(3), k, onFocusBoardItem, stepLabels, tx)}
                  </h3>
                );
              }
              if (trimmed.startsWith("# ")) {
                return (
                  <h2 key={k} className="text-base font-bold text-[#0B0D12] tracking-[-0.02em] pt-2">
                    {renderInline(trimmed.slice(2), k, onFocusBoardItem, stepLabels, tx)}
                  </h2>
                );
              }
              if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
                return (
                  <div key={k} className="flex items-start gap-2 pl-2">
                    <span className="text-[#1D4ED8] font-bold mt-0.5 select-none">•</span>
                    <div className="flex-1">{renderInline(trimmed.slice(2), k, onFocusBoardItem, stepLabels, tx)}</div>
                  </div>
                );
              }
              if (/^\d+\.\s+/.test(trimmed)) {
                const match = trimmed.match(/^(\d+\.)\s+(.*)$/);
                if (match) {
                  return (
                    <div key={k} className="flex items-start gap-2 pl-2">
                      <span className="text-[#1D4ED8] font-mono font-medium text-xs tabular-nums">
                        {match[1]}
                      </span>
                      <div className="flex-1">{renderInline(match[2], k, onFocusBoardItem, stepLabels, tx)}</div>
                    </div>
                  );
                }
              }

              return (
                <p key={k} className="text-pretty">
                  {renderInline(line, k, onFocusBoardItem, stepLabels, tx)}
                </p>
              );
            })}
          </div>
        );
      })}
    </div>
  );
};
