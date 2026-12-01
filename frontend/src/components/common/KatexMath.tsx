import React, { useMemo } from "react";
import katex from "katex";
import { repairPureTex } from "../../utils/latexHeal";

interface KatexMathProps {
  tex: string;
  displayMode?: boolean;
  className?: string;
}

export const KatexMath: React.FC<KatexMathProps> = ({
  tex,
  displayMode = false,
  className = "",
}) => {
  const html = useMemo(() => {
    const clean = repairPureTex(tex || "");
    if (!clean) return "";
    return katex.renderToString(clean, {
      displayMode,
      throwOnError: false,
      strict: "ignore",
      output: "htmlAndMathml",
    });
  }, [tex, displayMode]);

  if (!html) return null;

  if (displayMode) {
    return (
      <div
        className={`katex-display-wrap overflow-x-auto ${className}`}
        // KaTeX compiles math safely with trust: false by default.
        dangerouslySetInnerHTML={{ __html: html }}
      />
    );
  }

  return (
    <span
      className={`inline-block align-middle ${className}`}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
};
