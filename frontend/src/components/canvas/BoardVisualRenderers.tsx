import React, { useCallback, useId, useMemo, useState } from "react";
import {
  Activity,
  ArrowDown,
  ArrowRight,
  Compass,
  GitBranch,
  Grid3x3,
  HelpCircle,
  Pin,
  Scale,
  SlidersHorizontal,
  Target,
} from "lucide-react";
import type { BoardActionItem } from "../../types";
import type { BoardDisciplineStyle } from "../../utils/stage2CourseState";
import { evaluateMathExpr } from "../../utils/mathEval";
import { FormattedContent } from "../common/FormattedContent";
import { KatexMath } from "../common/KatexMath";
import { useI18n } from "../../i18n";

const PALETTE = ["#1D4ED8", "#15803D", "#B45309", "#BE123C", "#0B0D12"];

interface VisualCardShellProps {
  item: BoardActionItem;
  icon: React.ReactNode;
  fallbackTitle: string;
  isActiveStep?: boolean;
  isStreaming?: boolean;
  onSelect?: () => void;
  onAskStep?: () => void;
  onPinToProject?: () => void;
  headerRight?: React.ReactNode;
  children: React.ReactNode;
}

const VisualCardShell: React.FC<VisualCardShellProps> = ({
  item,
  icon,
  fallbackTitle,
  isActiveStep = false,
  isStreaming = false,
  onSelect,
  onAskStep,
  onPinToProject,
  headerRight,
  children,
}) => {
  const { tx } = useI18n();
  return (
    <div
      onClick={onSelect}
      className={`group rounded-2xl border transition-all space-y-2.5 cursor-pointer ${
        isActiveStep
          ? "p-4 bg-[var(--surface-elevated)] border-[var(--accent-border)] shadow-[var(--active-card-shadow)]"
          : "p-3.5 border-transparent bg-transparent hover:bg-[var(--surface-subtle)]/70"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--ink-primary)]">
            {icon}
            <span>{item.title || fallbackTitle}</span>
          </span>
          {(isActiveStep || item.pointer_label) && (
            <span
              className={`inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full font-semibold ${
                isActiveStep
                  ? "bg-[var(--accent-soft)] text-[var(--accent-ink)]"
                  : "bg-[#FEF3C7] text-[#92400E]"
              }`}
            >
              {isActiveStep ? (
                <span className={`w-1.5 h-1.5 rounded-full bg-[var(--accent-ink)] ${isStreaming ? "animate-ping" : ""}`} />
              ) : (
                <Target className="w-3 h-3 shrink-0" strokeWidth={1.75} />
              )}
              <span>{item.pointer_label || tx("Thầy đang chỉ", "Tutor Focus")}</span>
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5 opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity">
          {headerRight}
          {onPinToProject && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onPinToProject();
              }}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--surface-subtle)] hover:bg-[var(--accent-soft)] border border-[var(--border-hairline)] text-[11px] font-medium text-[var(--ink-muted)] hover:text-[var(--accent-ink)] transition-colors"
              title={tx("Ghim vào Khay Nguyên liệu Project", "Pin to Project Building Blocks")}
            >
              <Pin className="w-3 h-3" strokeWidth={1.75} />
              <span>{tx("Ghim Project", "Pin Project")}</span>
            </button>
          )}
          {onAskStep && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onAskStep();
              }}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--surface-subtle)] hover:bg-[var(--accent-soft)] border border-[var(--border-hairline)] text-[11px] font-medium text-[var(--ink-muted)] hover:text-[var(--accent-ink)] transition-colors"
            >
              <HelpCircle className="w-3 h-3" strokeWidth={1.75} />
              <span>{tx("Hỏi", "Ask")}</span>
            </button>
          )}
        </div>
      </div>

      {children}

      {item.narration && (
        <div className="pt-2 border-t border-[var(--border-hairline)]/70 text-xs text-[var(--ink-secondary)] leading-relaxed">
          <FormattedContent content={item.narration} />
        </div>
      )}
    </div>
  );
};

interface VisualCardProps {
  item: BoardActionItem;
  isActiveStep?: boolean;
  isStreaming?: boolean;
  disciplineStyle?: BoardDisciplineStyle;
  onSelect?: () => void;
  onAskStep?: () => void;
  onPinToProject?: (item: BoardActionItem) => void;
}

export const MathPlotCard: React.FC<VisualCardProps> = ({
  item,
  isActiveStep,
  isStreaming,
  onSelect,
  onAskStep,
  onPinToProject,
}) => {
  const { tx } = useI18n();
  const slider = item.slider;
  const [sliderVal, setSliderVal] = useState<number>(slider?.default ?? 1);
  const [hoverX, setHoverX] = useState<number | null>(null);

  const [xMin, xMax] = useMemo(() => {
    if (Array.isArray(item.x_domain) && item.x_domain.length === 2 && item.x_domain[1] > item.x_domain[0]) {
      return [Number(item.x_domain[0]), Number(item.x_domain[1])];
    }
    return [-4, 4];
  }, [item.x_domain]);

  const funcs = useMemo(() => item.functions || [], [item.functions]);
  const paramName = (slider?.param || "a").toLowerCase();

  const { yMin, yMax, seriesPaths } = useMemo(() => {
    const sampleN = 120;
    const allYs: number[] = [];
    const sampled: Array<{ expr: string; label: string; color: string; dashed: boolean; pts: Array<[number, number] | null> }> = [];

    funcs.forEach((f, fIdx) => {
      const pts: Array<[number, number] | null> = [];
      for (let i = 0; i <= sampleN; i += 1) {
        const x = xMin + ((xMax - xMin) * i) / sampleN;
        const y = evaluateMathExpr(f.expr, { x, [paramName]: sliderVal });
        if (Number.isFinite(y) && Math.abs(y) < 1e4) {
          pts.push([x, y]);
          allYs.push(y);
        } else {
          pts.push(null);
        }
      }
      sampled.push({
        expr: f.expr,
        label: f.label || f.expr,
        color: f.color || PALETTE[fIdx % PALETTE.length],
        dashed: Boolean(f.dashed),
        pts,
      });
    });

    (item.points || []).forEach((pt) => {
      if (Number.isFinite(pt.y)) allYs.push(Number(pt.y));
    });

    let y0 = -2;
    let y1 = 2;
    if (Array.isArray(item.y_domain) && item.y_domain.length === 2 && item.y_domain[1] > item.y_domain[0]) {
      y0 = Number(item.y_domain[0]);
      y1 = Number(item.y_domain[1]);
    } else if (allYs.length > 0) {
      const rawMin = Math.min(...allYs, 0);
      const rawMax = Math.max(...allYs, 0);
      const pad = Math.max(0.4, (rawMax - rawMin) * 0.14);
      y0 = rawMin - pad;
      y1 = rawMax + pad;
    }
    return { yMin: y0, yMax: y1, seriesPaths: sampled };
  }, [funcs, item.points, item.y_domain, paramName, sliderVal, xMax, xMin]);

  const W = 520;
  const H = 230;
  const PAD = { l: 42, r: 18, t: 16, b: 30 };
  const plotW = W - PAD.l - PAD.r;
  const plotH = H - PAD.t - PAD.b;

  const toPxX = useCallback((x: number) => PAD.l + ((x - xMin) / (xMax - xMin)) * plotW, [PAD.l, plotW, xMax, xMin]);
  const toPxY = useCallback((y: number) => PAD.t + (1 - (y - yMin) / (yMax - yMin)) * plotH, [PAD.t, plotH, yMax, yMin]);

  const zeroX = xMin <= 0 && xMax >= 0 ? toPxX(0) : null;
  const zeroY = yMin <= 0 && yMax >= 0 ? toPxY(0) : null;

  const buildPathD = (pts: Array<[number, number] | null>) => {
    let d = "";
    let penDown = false;
    for (const pt of pts) {
      if (!pt) {
        penDown = false;
        continue;
      }
      const px = toPxX(pt[0]).toFixed(1);
      const py = toPxY(pt[1]).toFixed(1);
      d += penDown ? ` L ${px} ${py}` : ` M ${px} ${py}`;
      penDown = true;
    }
    return d.trim();
  };

  const shadedPathD = useMemo(() => {
    const sh = item.shaded_region;
    const expr = sh?.expr || funcs[0]?.expr;
    if (!sh || !expr) return "";
    const fx0 = Math.max(xMin, Number(sh.from_x ?? xMin));
    const fx1 = Math.min(xMax, Number(sh.to_x ?? xMax));
    if (fx1 <= fx0) return "";
    const steps = 48;
    const baseY = toPxY(Math.max(yMin, Math.min(yMax, 0)));
    let d = `M ${toPxX(fx0).toFixed(1)} ${baseY.toFixed(1)}`;
    for (let i = 0; i <= steps; i += 1) {
      const x = fx0 + ((fx1 - fx0) * i) / steps;
      const y = evaluateMathExpr(expr, { x, [paramName]: sliderVal });
      if (Number.isFinite(y)) {
        d += ` L ${toPxX(x).toFixed(1)} ${toPxY(y).toFixed(1)}`;
      }
    }
    d += ` L ${toPxX(fx1).toFixed(1)} ${baseY.toFixed(1)} Z`;
    return d;
  }, [funcs, item.shaded_region, paramName, sliderVal, toPxX, toPxY, xMax, xMin, yMax, yMin]);

  const hoverValues = useMemo(() => {
    if (hoverX === null) return [];
    return funcs.map((f, idx) => ({
      label: f.label || f.expr,
      color: f.color || PALETTE[idx % PALETTE.length],
      y: evaluateMathExpr(f.expr, { x: hoverX, [paramName]: sliderVal }),
    }));
  }, [funcs, hoverX, paramName, sliderVal]);

  return (
    <VisualCardShell
      item={item}
      icon={<Activity className="w-4 h-4 text-[#1D4ED8]" strokeWidth={1.75} />}
      fallbackTitle={tx("Đồ thị trực quan", "Interactive Function Plot")}
      isActiveStep={isActiveStep}
      isStreaming={isStreaming}
      onSelect={onSelect}
      onAskStep={onAskStep}
      onPinToProject={onPinToProject ? () => onPinToProject(item) : undefined}
    >
      <div className="rounded-xl bg-[#FAFBFD] border border-[#E2E7F0] p-2.5">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="w-full h-auto max-h-[250px] select-none cursor-crosshair"
          onMouseMove={(e) => {
            const rect = e.currentTarget.getBoundingClientRect();
            const relX = ((e.clientX - rect.left) / rect.width) * W;
            const normX = (relX - PAD.l) / plotW;
            if (normX >= 0 && normX <= 1) {
              setHoverX(xMin + normX * (xMax - xMin));
            } else {
              setHoverX(null);
            }
          }}
          onMouseLeave={() => setHoverX(null)}
        >
          {/* Subtle grid */}
          {[0, 0.25, 0.5, 0.75, 1].map((t) => {
            const gx = PAD.l + t * plotW;
            const gy = PAD.t + t * plotH;
            const xVal = xMin + t * (xMax - xMin);
            const yVal = yMax - t * (yMax - yMin);
            return (
              <g key={t}>
                <line x1={gx} y1={PAD.t} x2={gx} y2={H - PAD.b} stroke="var(--border-hairline)" strokeWidth={0.8} strokeDasharray="3 3" />
                <line x1={PAD.l} y1={gy} x2={W - PAD.r} y2={gy} stroke="var(--border-hairline)" strokeWidth={0.8} strokeDasharray="3 3" />
                <text x={gx} y={H - 10} textAnchor="middle" fontSize="10" fill="#64748B" className="font-mono tabular-nums">
                  {Number.isInteger(xVal) ? xVal : xVal.toFixed(1)}
                </text>
                <text x={PAD.l - 6} y={gy + 3} textAnchor="end" fontSize="10" fill="#64748B" className="font-mono tabular-nums">
                  {Number.isInteger(yVal) ? yVal : yVal.toFixed(1)}
                </text>
              </g>
            );
          })}

          {zeroX !== null && <line x1={zeroX} y1={PAD.t} x2={zeroX} y2={H - PAD.b} stroke="var(--ink-primary)" strokeWidth={1.1} opacity={0.4} />}
          {zeroY !== null && <line x1={PAD.l} y1={zeroY} x2={W - PAD.r} y2={zeroY} stroke="var(--ink-primary)" strokeWidth={1.1} opacity={0.4} />}

          {shadedPathD && (
            <path d={shadedPathD} fill={item.shaded_region?.color || "#1D4ED8"} opacity={0.14} />
          )}

          {seriesPaths.map((sp, idx) => {
            const d = buildPathD(sp.pts);
            if (!d) return null;
            return (
              <path
                key={`${sp.expr}_${idx}`}
                d={d}
                fill="none"
                stroke={sp.color}
                strokeWidth={2.25}
                strokeDasharray={sp.dashed ? "5 4" : undefined}
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            );
          })}

          {(item.points || []).map((pt, idx) => {
            const cx = toPxX(Number(pt.x));
            const cy = toPxY(Number(pt.y));
            const col = pt.color || "#B45309";
            return (
              <g key={idx}>
                <circle cx={cx} cy={cy} r={4.5} fill="#FFFFFF" stroke={col} strokeWidth={2.2} />
                {pt.label && (
                  <text x={cx + 7} y={cy - 6} fontSize="10.5" fontWeight="600" fill="#0B0D12">
                    {pt.label}
                  </text>
                )}
              </g>
            );
          })}

          {hoverX !== null && (
            <g>
              <line
                x1={toPxX(hoverX)}
                y1={PAD.t}
                x2={toPxX(hoverX)}
                y2={H - PAD.b}
                stroke="#2563EB"
                strokeWidth={1}
                strokeDasharray="2 2"
              />
              {hoverValues.map((hv, idx) =>
                Number.isFinite(hv.y) ? (
                  <circle
                    key={idx}
                    cx={toPxX(hoverX)}
                    cy={toPxY(hv.y)}
                    r={4}
                    fill={hv.color}
                    stroke="#FFFFFF"
                    strokeWidth={1.5}
                  />
                ) : null
              )}
            </g>
          )}
        </svg>

        <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px] px-1">
          <div className="flex flex-wrap items-center gap-3">
            {seriesPaths.map((sp, idx) => (
              <span key={idx} className="inline-flex items-center gap-1.5 font-medium text-[#0B0D12]">
                <span className="w-2.5 h-0.5 rounded-full" style={{ backgroundColor: sp.color }} />
                <span>{sp.label}</span>
              </span>
            ))}
          </div>
          {hoverX !== null && hoverValues[0] && Number.isFinite(hoverValues[0].y) && (
            <span className="font-mono tabular-nums text-[#1D4ED8] bg-[#EFF6FF] px-2 py-0.5 rounded">
              x={hoverX.toFixed(2)} · y={hoverValues[0].y.toFixed(3)}
            </span>
          )}
        </div>

        {slider && (
          <div
            onClick={(e) => e.stopPropagation()}
            className="mt-2.5 pt-2.5 border-t border-[#E2E7F0] flex flex-wrap items-center gap-3 px-1"
          >
            <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#0B0D12]">
              <SlidersHorizontal className="w-3.5 h-3.5 text-[#1D4ED8]" strokeWidth={1.75} />
              <span>{slider.label || paramName}:</span>
              <span className="font-mono tabular-nums text-[#1D4ED8]">{sliderVal}</span>
            </span>
            <input
              type="range"
              aria-label={slider.label || paramName}
              min={slider.min}
              max={slider.max}
              step={slider.step || 0.1}
              value={sliderVal}
              onChange={(e) => setSliderVal(Number(e.target.value))}
              className="flex-1 min-w-[140px] accent-[#1D4ED8]"
            />
          </div>
        )}
      </div>
    </VisualCardShell>
  );
};

export const VectorSpaceCard: React.FC<VisualCardProps> = ({
  item,
  isActiveStep,
  isStreaming,
  onSelect,
  onAskStep,
  onPinToProject,
}) => {
  const { tx } = useI18n();
  const uid = useId().replace(/:/g, "_");
  const vectors = useMemo(() => item.vectors || [], [item.vectors]);

  const [xMin, xMax, yMin, yMax] = useMemo(() => {
    const xs = [0];
    const ys = [0];
    vectors.forEach((v) => {
      const ox = Number(v.ox || 0);
      const oy = Number(v.oy || 0);
      xs.push(ox, ox + Number(v.dx || 0));
      ys.push(oy, oy + Number(v.dy || 0));
    });
    const x0 = Array.isArray(item.x_domain) && item.x_domain.length === 2 ? item.x_domain[0] : Math.min(...xs) - 1;
    const x1 = Array.isArray(item.x_domain) && item.x_domain.length === 2 ? item.x_domain[1] : Math.max(...xs) + 1;
    const y0 = Array.isArray(item.y_domain) && item.y_domain.length === 2 ? item.y_domain[0] : Math.min(...ys) - 1;
    const y1 = Array.isArray(item.y_domain) && item.y_domain.length === 2 ? item.y_domain[1] : Math.max(...ys) + 1;
    return [x0, Math.max(x0 + 1, x1), y0, Math.max(y0 + 1, y1)];
  }, [item.x_domain, item.y_domain, vectors]);

  const W = 460;
  const H = 220;
  const PAD = 28;
  const toX = (x: number) => PAD + ((x - xMin) / (xMax - xMin)) * (W - PAD * 2);
  const toY = (y: number) => PAD + (1 - (y - yMin) / (yMax - yMin)) * (H - PAD * 2);

  const zx = toX(0);
  const zy = toY(0);

  return (
    <VisualCardShell
      item={item}
      icon={<Compass className="w-4 h-4 text-[#1D4ED8]" strokeWidth={1.75} />}
      fallbackTitle={tx("Không gian Vector", "2D Vector Space")}
      isActiveStep={isActiveStep}
      isStreaming={isStreaming}
      onSelect={onSelect}
      onAskStep={onAskStep}
      onPinToProject={onPinToProject ? () => onPinToProject(item) : undefined}
    >
      <div className="rounded-xl bg-[#FAFBFD] border border-[#E2E7F0] p-2.5">
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto max-h-[240px] select-none">
          <defs>
            {PALETTE.map((col, idx) => (
              <marker
                key={col}
                id={`vec_arr_${uid}_${idx}`}
                markerWidth="8"
                markerHeight="8"
                refX="6.5"
                refY="3"
                orient="auto"
              >
                <path d="M0,0 L7,3 L0,6 Z" fill={col} />
              </marker>
            ))}
          </defs>

          <line x1={PAD} y1={zy} x2={W - PAD} y2={zy} stroke="var(--border-strong)" strokeWidth={1.2} />
          <line x1={zx} y1={PAD} x2={zx} y2={H - PAD} stroke="var(--border-strong)" strokeWidth={1.2} />

          {item.angle_arc?.label && (
            <g>
              <circle cx={zx} cy={zy} r={24} fill="none" stroke="#1D4ED8" strokeWidth={1.2} strokeDasharray="3 3" />
              <text x={zx + 28} y={zy - 14} fontSize="11" fontWeight="600" fill="#1D4ED8">
                {item.angle_arc.label}
              </text>
            </g>
          )}

          {vectors.map((v, idx) => {
            const colorIdx = PALETTE.indexOf(v.color || "") >= 0 ? PALETTE.indexOf(v.color || "") : idx % PALETTE.length;
            const col = v.color || PALETTE[colorIdx];
            const x1 = toX(Number(v.ox || 0));
            const y1 = toY(Number(v.oy || 0));
            const x2 = toX(Number(v.ox || 0) + Number(v.dx || 0));
            const y2 = toY(Number(v.oy || 0) + Number(v.dy || 0));
            return (
              <g key={idx}>
                <line
                  x1={x1}
                  y1={y1}
                  x2={x2}
                  y2={y2}
                  stroke={col}
                  strokeWidth={2.5}
                  markerEnd={`url(#vec_arr_${uid}_${colorIdx})`}
                />
                {v.label && (
                  <text
                    x={(x1 + x2) / 2 + 6}
                    y={(y1 + y2) / 2 - 6}
                    fontSize="11"
                    fontWeight="700"
                    fill={col}
                  >
                    {v.label} ({v.dx}, {v.dy})
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      </div>
    </VisualCardShell>
  );
};

export const DiagramFlowCard: React.FC<VisualCardProps> = ({
  item,
  isActiveStep,
  isStreaming,
  disciplineStyle = "balanced",
  onSelect,
  onAskStep,
  onPinToProject,
}) => {
  const { tx } = useI18n();
  const nodes = item.nodes || [];
  const edges = item.edges || [];
  const isArgumentMode =
    disciplineStyle === "argument_case" ||
    item.style === "argument" ||
    item.style === "case_comparison" ||
    item.style === "dialectic";
  const isVertical = item.layout === "tb";
  const nodeLabelMap = new Map(nodes.map((n) => [n.id, n.label || n.id]));

  const toneClass = (tone?: string) => {
    if (tone === "cobalt") return "bg-[#EFF6FF] border-[#93C5FD] text-[#1E3A8A]";
    if (tone === "emerald") return "bg-[#F0FDF4] border-[#86EFAC] text-[#14532D]";
    if (tone === "amber") return "bg-[#FFFBEB] border-[#FDE68A] text-[#92400E]";
    return "bg-[#FAFBFD] border-[#E2E7F0] text-[#0B0D12]";
  };

  return (
    <VisualCardShell
      item={item}
      icon={
        isArgumentMode ? (
          <Scale className="w-4 h-4 text-[#1D4ED8]" strokeWidth={1.75} />
        ) : (
          <GitBranch className="w-4 h-4 text-[#1D4ED8]" strokeWidth={1.75} />
        )
      }
      fallbackTitle={
        isArgumentMode
          ? tx("Sơ đồ lập luận & phản biện", "Argument & Counter-Argument Flow")
          : tx("Sơ đồ luồng biến đổi", "Concept Flow Diagram")
      }
      isActiveStep={isActiveStep}
      isStreaming={isStreaming}
      onSelect={onSelect}
      onAskStep={onAskStep}
      onPinToProject={onPinToProject ? () => onPinToProject(item) : undefined}
      headerRight={
        isArgumentMode ? (
          <span className="px-2 py-0.5 rounded-full bg-[#EFF6FF] border border-[#BFDBFE] text-[10px] font-semibold text-[#1E3A8A]">
            {tx("Lập luận", "Argument Flow")}
          </span>
        ) : undefined
      }
    >
      <div
        data-discipline-style={disciplineStyle}
        className={isVertical ? "flex flex-col items-stretch gap-2" : "flex flex-wrap items-center gap-2"}
      >
        {nodes.map((n, idx) => {
          const nextNode = idx < nodes.length - 1 ? nodes[idx + 1] : null;
          const outEdge =
            (nextNode && edges.find((e) => e.from === n.id && e.to === nextNode.id)) ||
            edges.find((e) => e.from === n.id);
          return (
            <React.Fragment key={n.id || idx}>
              <div className={`px-3 py-2 rounded-xl border text-xs ${toneClass(n.tone)}`}>
                <div className="font-semibold">{n.label}</div>
                {n.sublabel && <div className="text-[11px] opacity-80 mt-0.5">{n.sublabel}</div>}
              </div>
              {idx < nodes.length - 1 && (
                <div
                  className={
                    isVertical
                      ? "inline-flex items-center justify-center gap-1.5 py-0.5"
                      : "inline-flex flex-col items-center px-1"
                  }
                >
                  {outEdge?.label && (
                    <span className="text-[10px] font-mono text-[#1D4ED8] bg-[#EFF6FF] px-1.5 py-0.5 rounded">
                      {outEdge.label}
                    </span>
                  )}
                  {isVertical ? (
                    <ArrowDown className="w-4 h-4 text-[#64748B]" strokeWidth={1.75} />
                  ) : (
                    <ArrowRight className="w-4 h-4 text-[#64748B]" strokeWidth={1.75} />
                  )}
                </div>
              )}
            </React.Fragment>
          );
        })}
      </div>
      {edges.length > Math.max(0, nodes.length - 1) && (
        <div className="flex flex-wrap gap-1.5 pt-2 border-t border-[var(--border-hairline)]/70">
          {edges.map((ed, eIdx) => (
            <span
              key={`${ed.from}_${ed.to}_${eIdx}`}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-[var(--surface-subtle)] border border-[var(--border-hairline)] text-[10.5px] text-[var(--ink-secondary)]"
            >
              <span className="font-semibold text-[var(--ink-primary)]">
                {nodeLabelMap.get(ed.from) || ed.from}
              </span>
              <ArrowRight className="w-3 h-3 text-[var(--accent-ink)]" strokeWidth={1.75} />
              <span className="font-semibold text-[var(--ink-primary)]">
                {nodeLabelMap.get(ed.to) || ed.to}
              </span>
              {ed.label && <span className="italic text-[var(--accent-ink)]">({ed.label})</span>}
            </span>
          ))}
        </div>
      )}
    </VisualCardShell>
  );
};

export const MatrixOpCard: React.FC<VisualCardProps> = ({
  item,
  isActiveStep,
  isStreaming,
  onSelect,
  onAskStep,
  onPinToProject,
}) => {
  const { tx } = useI18n();
  const [focusCell, setFocusCell] = useState<[number, number] | null>(
    Array.isArray(item.highlight_cell) && item.highlight_cell.length === 2
      ? [Number(item.highlight_cell[0]), Number(item.highlight_cell[1])]
      : item.highlight_row != null || item.highlight_col != null
        ? [Number(item.highlight_row ?? 0), Number(item.highlight_col ?? 0)]
        : null
  );

  const matrices = item.matrices || [];
  const resMat = item.result_matrix;
  const activeRow = focusCell ? focusCell[0] : item.highlight_row ?? null;
  const activeCol = focusCell ? focusCell[1] : item.highlight_col ?? null;

  const renderGrid = (
    mat: { label?: string; rows: Array<Array<number | string>> },
    role: "left" | "right" | "result"
  ) => (
    <div className="inline-flex flex-col items-center gap-1">
      {mat.label && (
        <span className="text-[11px] font-semibold text-[#4B5565]">
          <KatexMath tex={mat.label} />
        </span>
      )}
      <div className="px-2 py-1.5 rounded-xl border-x-2 border-[var(--ink-primary)] bg-[var(--surface-subtle)] grid gap-1">
        {(mat.rows || []).map((r, rIdx) => (
          <div key={rIdx} className="flex items-center gap-1">
            {r.map((val, cIdx) => {
              const isRowHit = role === "left" && activeRow === rIdx;
              const isColHit = role === "right" && activeCol === cIdx;
              const isCellHit = role === "result" && activeRow === rIdx && activeCol === cIdx;
              return (
                <button
                  key={cIdx}
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    if (role === "result") setFocusCell([rIdx, cIdx]);
                    else if (role === "left") setFocusCell([rIdx, activeCol ?? 0]);
                    else setFocusCell([activeRow ?? 0, cIdx]);
                  }}
                  className={`min-w-[34px] h-7 px-1.5 rounded-md font-mono text-xs tabular-nums transition-colors ${
                    isCellHit
                      ? "bg-[#1D4ED8] text-white font-bold"
                      : isRowHit
                        ? "bg-[#DBEAFE] text-[#1E3A8A] font-semibold"
                        : isColHit
                          ? "bg-[#DCFCE7] text-[#14532D] font-semibold"
                          : "bg-white text-[#0B0D12] border border-[#E2E7F0]"
                  }`}
                >
                  {String(val)}
                </button>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );

  return (
    <VisualCardShell
      item={item}
      icon={<Grid3x3 className="w-4 h-4 text-[#1D4ED8]" strokeWidth={1.75} />}
      fallbackTitle={tx("Phép toán Ma trận", "Matrix Operation")}
      isActiveStep={isActiveStep}
      isStreaming={isStreaming}
      onSelect={onSelect}
      onAskStep={onAskStep}
      onPinToProject={onPinToProject ? () => onPinToProject(item) : undefined}
    >
      <div className="flex flex-wrap items-center justify-center gap-3 py-1">
        {matrices.map((m, idx) => (
          <React.Fragment key={idx}>
            {idx > 0 && (
              <span className="text-sm font-bold text-[#4B5565] font-mono">
                {item.operator || "×"}
              </span>
            )}
            {renderGrid(m, idx === 0 ? "left" : "right")}
          </React.Fragment>
        ))}
        {resMat && (
          <>
            <span className="text-sm font-bold text-[#4B5565] font-mono">=</span>
            {renderGrid(resMat, "result")}
          </>
        )}
      </div>
    </VisualCardShell>
  );
};
