import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowDown,
  ArrowRight,
  BookOpen,
  Camera,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleDot,
  Edit3,
  Eraser,
  ExternalLink,
  Eye,
  FlaskConical,
  GitBranch,
  HelpCircle,
  Image as ImageIcon,
  Lightbulb,
  MapPin,
  Pause,
  PenTool,
  Pin,
  Play,
  Plus,
  Quote,
  Scale,
  Scissors,
  Send,
  SkipForward,
  Sparkles,
  Table2,
  Target,
  Trash2,
  Volume2,
  X,
  XCircle,
} from "lucide-react";
import { resolveAssetUrl } from "../../services/api";
import type {
  BoardActionItem,
  BoardSheetKind,
  BoardStateData,
  BoardTelemetry,
  DisciplineCategory,
  GraphNodeItem,
  SectionDetail,
  StudioTheme,
  VisualActionPayload,
  VisualFigure,
} from "../../types";
import {
  resolveBoardDisciplineStyle,
  type PinToProjectBlockInput,
} from "../../utils/stage2CourseState";
import { truncateTelemetryText } from "../../utils/workspaceTelemetry";
import { autoWrapBareLatex } from "../../utils/latexHeal";
import type { GuidedStepperState } from "../../hooks/useGuidedStepper";
import { FormattedContent } from "../common/FormattedContent";
import { KatexMath } from "../common/KatexMath";
import {
  DiagramFlowCard,
  MathPlotCard,
  MatrixOpCard,
  VectorSpaceCard,
} from "./BoardVisualRenderers";
import type { SimulationParamSyncRequest } from "./SimulationSandbox";
import { useI18n } from "../../i18n";

const SimulationSandbox = React.lazy(() =>
  import("./SimulationSandbox").then((m) => ({ default: m.SimulationSandbox }))
);

interface ChalkboardScratchpadProps {
  boardState: BoardStateData;
  graphNodes: GraphNodeItem[];
  figures?: VisualFigure[];
  currentSectionDetail?: SectionDetail | null;
  latestWidgetValues?: Record<string, Record<string, unknown>>;
  isStreaming: boolean;
  activeBoardItemId?: string;
  onSelectBoardItem?: (itemId: string) => void;
  socraticTargetFigureId?: string;
  selectedSocraticBox?: number[] | null;
  onSelectSocraticBox?: (box: number[]) => void;
  onAskBoardElement: (item: BoardActionItem, customQuestion?: string) => void;
  onAskInkSnapshot: (annotatedImageB64: string) => void;
  onAskFigureInk?: (annotatedImageB64: string, figureId: string) => void;
  onSubmitBlank?: (answer: string, item?: BoardActionItem) => void;
  onJumpToSource?: (opts: { section?: string; pageNumber?: number; sourceFile?: string }) => void;
  onCreateStudentSheet?: () => void;
  onDeleteStudentSheet?: (sheetId: string) => void;
  onAddStudentScratchItem?: (rawInput: string) => void;
  onDeleteStudentScratchItem?: (sheetId: string, itemId: string) => void;
  onCheckStudentSheet?: (annotatedImageB64?: string) => void;
  onStartLesson?: () => void;
  onSpawnBoardSimulation?: (focus?: string, afterItemId?: string) => void;
  onSimulationChange?: (widgetId: string, values: Record<string, unknown>) => void;
  onRecordLabObservation?: (
    simTitle: string,
    values: Record<string, unknown>,
    afterItemId?: string
  ) => void;
  onUnfoldStepBridge?: (fromItem: BoardActionItem, toItem: BoardActionItem) => void;
  onSpeakStep?: (item: BoardActionItem) => void;
  ambientCopilotEnabled?: boolean;
  onToggleAmbientCopilot?: () => void;
  isAmbientChecking?: boolean;
  onScratchpadIdleWatch?: (sheetId: string, inkSnapshotB64?: string) => void;
  onCheckpointStruggle?: (blankId: string) => void;
  stepperState?: GuidedStepperState;
  onAdvanceGate?: () => void;
  onToggleAutoPlay?: () => void;
  onToggleStepperPlay?: () => void;
  onStepPrev?: () => void;
  onStepNext?: () => void;
  onSetStepperSpeed?: (speed: 1 | 1.5) => void;
  onShowAllSteps?: () => void;
  onBoardHoverFreeze?: (hovering: boolean) => void;
  onQuickAskOnBoard?: (query: string, focusedItemId?: string) => void;
  onQuickInputFocusChange?: (focused: boolean, hasDraft: boolean) => void;
  onFocusStepInComposer?: (item: BoardActionItem) => void;
  studioTheme?: StudioTheme;
  disciplineCategory?: DisciplineCategory | null;
  onBoardTelemetryChange?: (board: BoardTelemetry) => void;
  boardDrawingMode?: boolean;
  onBoardDrawingModeChange?: (enabled: boolean) => void;
  boardSyncSeq?: number;
  inkCommand?: {
    seq: number;
    op: "clear";
    sheetId?: string;
    clearedBySheet?: Record<string, number>;
  } | null;
  simParamSyncRequest?: SimulationParamSyncRequest | null;
  onPinToProjectBlock?: (block: PinToProjectBlockInput) => void;
}

function clamp1000(val: number): number {
  return Math.max(0, Math.min(1000, Math.round(val)));
}

function renderMathOrText(raw?: string | null): React.ReactNode {
  const s = (raw || "").trim();
  if (!s) return null;
  if (s.startsWith("$") && s.endsWith("$") && s.length > 2) {
    return <KatexMath tex={s.slice(1, -1)} />;
  }
  if (/^\\/.test(s) || (/[\\^_]/.test(s) && !s.includes(" "))) {
    return <KatexMath tex={s} />;
  }
  return <span>{s}</span>;
}

function centerOfBox(box?: number[] | null): [number, number] | null {
  if (!box || box.length !== 4) return null;
  return [(box[1] + box[3]) / 2, (box[0] + box[2]) / 2];
}

interface PinnedFigureCardProps {
  item: BoardActionItem;
  figures: VisualFigure[];
  isSelected: boolean;
  socraticTargetFigureId?: string;
  selectedSocraticBox?: number[] | null;
  onSelectSocraticBox?: (box: number[]) => void;
  onToggleSelect: () => void;
  onAskBoardElement: (item: BoardActionItem, customQuestion?: string) => void;
  onFocusStepInComposer?: (item: BoardActionItem) => void;
  onAskFigureInk?: (annotatedImageB64: string, figureId: string) => void;
  onJumpToSource?: (opts: { section?: string; pageNumber?: number; sourceFile?: string }) => void;
  onPinToProject?: () => void;
}

const PinnedFigureCard: React.FC<PinnedFigureCardProps> = ({
  item,
  figures,
  isSelected,
  socraticTargetFigureId,
  selectedSocraticBox,
  onSelectSocraticBox,
  onToggleSelect,
  onAskBoardElement,
  onFocusStepInComposer,
  onAskFigureInk,
  onJumpToSource,
  onPinToProject,
}) => {
  const { tx } = useI18n();
  const uid = useId().replace(/:/g, "_");
  const maskId = `pin_mask_${uid}`;
  const arrowId = `pin_arrow_${uid}`;

  const [figDrawMode, setFigDrawMode] = useState(false);
  const [figPenColor, setFigPenColor] = useState("#1D4ED8");
  const [figHasInk, setFigHasInk] = useState(false);
  const [previewVis, setPreviewVis] = useState<VisualActionPayload | null>(null);
  const [naturalDims, setNaturalDims] = useState<{ w: number; h: number }>({ w: 800, h: 1100 });

  const stageRef = useRef<HTMLDivElement | null>(null);
  const imgRef = useRef<HTMLImageElement | null>(null);
  const drawCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const isDrawingRef = useRef(false);

  const matchedFig = item.figure_id
    ? figures.find((f) => f.figure_id === item.figure_id)
    : undefined;
  const resolvedUrl = resolveAssetUrl(item.image_url || matchedFig?.image_url || "");
  const pageNum = item.page_number ?? matchedFig?.page_number ?? undefined;
  const cropBox = item.crop_box && item.crop_box.length === 4 ? item.crop_box : null;
  const activeVis = previewVis || item.visual_action || null;
  const isSocraticTarget = Boolean(
    socraticTargetFigureId &&
    item.figure_id &&
    socraticTargetFigureId === item.figure_id
  );
  const isStudentCrop = item.source_kind === "student";

  const spotlightBox =
    activeVis && (activeVis.action === "spotlight" || activeVis.action === "open_figure")
      ? activeVis.box_2d
      : null;
  const fromCenter = activeVis?.action === "draw_arrow" ? centerOfBox(activeVis.from_box) : null;
  const toCenter = activeVis?.action === "draw_arrow" ? centerOfBox(activeVis.to_box) : null;

  const getPt = (e: React.MouseEvent<HTMLCanvasElement> | React.TouchEvent<HTMLCanvasElement>) => {
    const c = drawCanvasRef.current;
    if (!c) return { x: 0, y: 0 };
    const rect = c.getBoundingClientRect();
    const cx = "touches" in e ? e.touches[0].clientX : e.clientX;
    const cy = "touches" in e ? e.touches[0].clientY : e.clientY;
    return {
      x: ((cx - rect.left) * c.width) / Math.max(1, rect.width),
      y: ((cy - rect.top) * c.height) / Math.max(1, rect.height),
    };
  };

  const clearFigInk = () => {
    const c = drawCanvasRef.current;
    if (!c) return;
    const ctx = c.getContext("2d");
    if (ctx) ctx.clearRect(0, 0, c.width, c.height);
    setFigHasInk(false);
  };

  const handleSendFigInk = () => {
    const img = imgRef.current;
    const drawC = drawCanvasRef.current;
    if (!img || !drawC || !onAskFigureInk) return;
    const out = document.createElement("canvas");
    out.width = drawC.width;
    out.height = drawC.height;
    const ctx = out.getContext("2d");
    if (!ctx) return;
    try {
      if (cropBox && img.naturalWidth > 0 && img.naturalHeight > 0) {
        const [y1, x1, y2, x2] = cropBox;
        const sx = (x1 / 1000) * img.naturalWidth;
        const sy = (y1 / 1000) * img.naturalHeight;
        const sw = Math.max(10, ((x2 - x1) / 1000) * img.naturalWidth);
        const sh = Math.max(10, ((y2 - y1) / 1000) * img.naturalHeight);
        ctx.drawImage(img, sx, sy, sw, sh, 0, 0, out.width, out.height);
      } else {
        ctx.drawImage(img, 0, 0, out.width, out.height);
      }
      ctx.drawImage(drawC, 0, 0, out.width, out.height);
      const dataUrl = out.toDataURL("image/png");
      onAskFigureInk(dataUrl, item.figure_id || item.id);
      clearFigInk();
      setFigDrawMode(false);
    } catch (err) {
      console.warn("Could not composite pinned figure ink:", err);
    }
  };

  const handleStageClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!isSocraticTarget || figDrawMode || !onSelectSocraticBox) return;
    const wrap = stageRef.current;
    if (!wrap) return;
    const rect = wrap.getBoundingClientRect();
    const normX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * 1000;
    const normY = ((e.clientY - rect.top) / Math.max(1, rect.height)) * 1000;
    onSelectSocraticBox([
      clamp1000(normY - 55),
      clamp1000(normX - 75),
      clamp1000(normY + 55),
      clamp1000(normX + 75),
    ]);
  };

  const cropVx = cropBox ? (cropBox[1] / 1000) * naturalDims.w : 0;
  const cropVy = cropBox ? (cropBox[0] / 1000) * naturalDims.h : 0;
  const cropVw = cropBox ? Math.max(20, ((cropBox[3] - cropBox[1]) / 1000) * naturalDims.w) : naturalDims.w;
  const cropVh = cropBox ? Math.max(20, ((cropBox[2] - cropBox[0]) / 1000) * naturalDims.h) : naturalDims.h;

  return (
    <div
      onClick={onToggleSelect}
      className={`group rounded-2xl border space-y-3 transition-all cursor-pointer ${
        isSocraticTarget || isSelected
          ? "p-4 bg-[var(--surface-elevated)] border-[var(--accent-border)] shadow-[var(--active-card-shadow)]"
          : "p-3.5 border-transparent bg-transparent hover:bg-[var(--surface-subtle)]/70"
      }`}
    >
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span
            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium ${
              isStudentCrop
                ? "bg-[var(--ink-primary)] text-[var(--surface-primary)]"
                : "bg-[var(--accent-soft)] text-[var(--accent-ink)]"
            }`}
          >
            {isStudentCrop ? (
              <Scissors className="w-3 h-3" strokeWidth={1.75} />
            ) : (
              <ImageIcon className="w-3 h-3" strokeWidth={1.75} />
            )}
            <span>{isStudentCrop ? tx("Vùng PDF em cắt", "Your PDF Crop") : tx("Hình minh họa", "Figure")}</span>
          </span>
          <h5 className="text-xs font-semibold text-[var(--ink-primary)] truncate">
            {item.title || matchedFig?.title || tx("Hình minh họa", "Figure")}
          </h5>
        </div>

        <div
          onClick={(e) => e.stopPropagation()}
          className="flex items-center gap-1 opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity"
        >
          {(pageNum || item.section_ref) && onJumpToSource && (
            <button
              type="button"
              onClick={() =>
                onJumpToSource({
                  section: item.section_ref || undefined,
                  pageNumber: pageNum,
                  sourceFile: item.source_file || matchedFig?.source_file || undefined,
                })
              }
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[11px] font-medium text-[var(--accent-ink)]"
            >
              <BookOpen className="w-3 h-3" strokeWidth={1.75} />
              <span>{pageNum ? `${tx("Tr.", "p.")}${pageNum}` : tx("Xem sách", "Book")}</span>
              <ExternalLink className="w-2.5 h-2.5" strokeWidth={1.75} />
            </button>
          )}
          {resolvedUrl && onAskFigureInk && (
            <button
              type="button"
              onClick={() => setFigDrawMode((v) => !v)}
              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium border transition-colors ${
                figDrawMode
                  ? "bg-[var(--ink-primary)] border-[var(--ink-primary)] text-[var(--surface-primary)]"
                  : "bg-[var(--surface-subtle)] border-[var(--border-hairline)] text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
              }`}
            >
              <PenTool className="w-3 h-3" strokeWidth={1.75} />
              <span>{figDrawMode ? tx("Tắt bút", "Pen Off") : tx("Khoanh hình", "Draw Ink")}</span>
            </button>
          )}
          {onPinToProject && (
            <button
              type="button"
              onClick={onPinToProject}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--surface-subtle)] hover:bg-[var(--accent-soft)] border border-[var(--border-hairline)] text-[11px] font-medium text-[var(--ink-muted)] hover:text-[var(--accent-ink)]"
              title={tx("Ghim vào Khay Nguyên liệu Project", "Pin to Project Building Blocks")}
            >
              <Pin className="w-3 h-3" strokeWidth={1.75} />
              <span>{tx("Ghim Project", "Pin Project")}</span>
            </button>
          )}
          <button
            type="button"
            onClick={() =>
              onFocusStepInComposer ? onFocusStepInComposer(item) : onAskBoardElement(item)
            }
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--surface-subtle)] hover:bg-[var(--accent-soft)] border border-[var(--border-hairline)] text-[11px] font-medium text-[var(--ink-muted)] hover:text-[var(--accent-ink)]"
          >
            <HelpCircle className="w-3 h-3" strokeWidth={1.75} />
            <span>{tx("Hỏi", "Ask")}</span>
          </button>
        </div>
      </div>

      {/* Socratic visual prompt banner */}
      {isSocraticTarget && !figDrawMode && (
        <div className="px-3 py-1.5 rounded-xl bg-[#EFF6FF] border border-[#BFDBFE] text-[11px] text-[#1E3A8A] flex items-center gap-2">
          <Target className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
          <span>
            {tx("Kiểm tra Socratic: Hãy", "Socratic Check: Please")}{" "}
            <strong>{tx("bấm chọn trực tiếp vị trí", "click the exact region")}</strong>{" "}
            {tx("trên hình này rồi gửi lời giải thích ở cột Trái.", "on this figure, then submit your explanation on the left.")}
          </span>
        </div>
      )}

      {/* Ink drawing controls */}
      {figDrawMode && (
        <div className="px-3 py-1.5 rounded-xl bg-[#F8FAFC] border border-[#CBD5E1] text-[11px] text-[#0B0D12] flex flex-wrap items-center justify-between gap-2">
          <span className="font-medium">{tx("Khoanh trực tiếp lên vùng muốn hỏi rồi gửi Thầy:", "Circle the region you want to ask about and send to the Tutor:")}</span>
          <div className="flex items-center gap-1.5">
            {["#1D4ED8", "#0B0D12", "#DC2626"].map((c) => (
              <button
                key={c}
                type="button"
                onClick={() => setFigPenColor(c)}
                style={{ backgroundColor: c }}
                className={`w-4 h-4 rounded-full border border-white ${figPenColor === c ? "ring-2 ring-[#2563EB] scale-110" : ""
                  }`}
              />
            ))}
            <button
              type="button"
              onClick={clearFigInk}
              className="px-2 py-0.5 rounded bg-white border border-[#E2E7F0] text-[#4B5565] hover:text-[#0B0D12] inline-flex items-center gap-1"
            >
              <Eraser className="w-3 h-3" strokeWidth={1.75} />
              <span>{tx("Xóa", "Clear")}</span>
            </button>
            <button
              type="button"
              disabled={!figHasInk}
              onClick={handleSendFigInk}
              className="px-2.5 py-0.5 rounded-lg bg-[#1D4ED8] hover:bg-[#1E40AF] text-white font-semibold inline-flex items-center gap-1 disabled:opacity-40"
            >
              <Camera className="w-3 h-3" strokeWidth={1.75} />
              <span>{tx("Hỏi vùng vừa khoanh", "Ask Circled Region")}</span>
            </button>
          </div>
        </div>
      )}

      {/* Stage image + SVG spotlight/arrow/compare overlay (kept on soft pearl mat for PDF clarity in Dark Mode) */}
      {resolvedUrl ? (
        <div
          ref={stageRef}
          onClick={(e) => {
            if (isSocraticTarget && !figDrawMode) {
              e.stopPropagation();
            }
            handleStageClick(e);
          }}
          className={`relative w-full rounded-xl overflow-hidden border border-[#E2E7F0] pdf-figure-mat bg-[#F8FAFC] ${
            isSocraticTarget && !figDrawMode ? "cursor-crosshair" : ""
          }`}
        >
          <img
            ref={imgRef}
            src={resolvedUrl}
            alt={item.title || matchedFig?.title || tx("Hình minh họa trên bảng", "Board figure")}
            crossOrigin="anonymous"
            onLoad={(e) => {
              const im = e.currentTarget;
              if (im.naturalWidth > 0 && im.naturalHeight > 0) {
                setNaturalDims({ w: im.naturalWidth, h: im.naturalHeight });
              }
            }}
            className={
              cropBox
                ? "hidden"
                : "w-full max-h-[380px] object-contain mx-auto select-none block"
            }
          />

          {cropBox && (
            <svg
              viewBox={`${cropVx} ${cropVy} ${cropVw} ${cropVh}`}
              className="w-full max-h-[340px] mx-auto block bg-[#F8FAFC]"
            >
              <image
                href={resolvedUrl}
                x={0}
                y={0}
                width={naturalDims.w}
                height={naturalDims.h}
                preserveAspectRatio="none"
              />
            </svg>
          )}

          {!cropBox && (
            <svg
              viewBox="0 0 1000 1000"
              preserveAspectRatio="none"
              className="absolute inset-0 w-full h-full pointer-events-none"
            >
              <defs>
                <mask id={maskId}>
                  <rect x="0" y="0" width="1000" height="1000" fill="white" />
                  {spotlightBox && spotlightBox.length === 4 && (
                    <rect
                      x={spotlightBox[1]}
                      y={spotlightBox[0]}
                      width={Math.max(20, spotlightBox[3] - spotlightBox[1])}
                      height={Math.max(20, spotlightBox[2] - spotlightBox[0])}
                      rx="14"
                      fill="black"
                    />
                  )}
                </mask>
                <marker
                  id={arrowId}
                  viewBox="0 0 10 10"
                  refX="8"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto"
                >
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="#1D4ED8" />
                </marker>
              </defs>

              {spotlightBox && spotlightBox.length === 4 && (
                <>
                  <rect
                    x="0"
                    y="0"
                    width="1000"
                    height="1000"
                    fill="rgba(11, 13, 18, 0.42)"
                    mask={`url(#${maskId})`}
                  />
                  <rect
                    x={spotlightBox[1]}
                    y={spotlightBox[0]}
                    width={Math.max(20, spotlightBox[3] - spotlightBox[1])}
                    height={Math.max(20, spotlightBox[2] - spotlightBox[0])}
                    rx="14"
                    fill="none"
                    stroke="#2563EB"
                    strokeWidth="6"
                  />
                </>
              )}

              {fromCenter && toCenter && (
                <line
                  x1={fromCenter[0]}
                  y1={fromCenter[1]}
                  x2={toCenter[0]}
                  y2={toCenter[1]}
                  stroke="#1D4ED8"
                  strokeWidth="7"
                  strokeDasharray="16 8"
                  markerEnd={`url(#${arrowId})`}
                />
              )}

              {activeVis?.action === "compare_regions" && (
                <>
                  {activeVis.student_box && activeVis.student_box.length === 4 && (
                    <rect
                      x={activeVis.student_box[1]}
                      y={activeVis.student_box[0]}
                      width={Math.max(20, activeVis.student_box[3] - activeVis.student_box[1])}
                      height={Math.max(20, activeVis.student_box[2] - activeVis.student_box[0])}
                      rx="12"
                      fill="rgba(190, 18, 60, 0.14)"
                      stroke="#BE123C"
                      strokeWidth="6"
                      strokeDasharray="14 8"
                    />
                  )}
                  {activeVis.correct_box && activeVis.correct_box.length === 4 && (
                    <rect
                      x={activeVis.correct_box[1]}
                      y={activeVis.correct_box[0]}
                      width={Math.max(20, activeVis.correct_box[3] - activeVis.correct_box[1])}
                      height={Math.max(20, activeVis.correct_box[2] - activeVis.correct_box[0])}
                      rx="12"
                      fill="rgba(21, 128, 61, 0.14)"
                      stroke="#15803D"
                      strokeWidth="6"
                    />
                  )}
                </>
              )}

              {isSocraticTarget && selectedSocraticBox && selectedSocraticBox.length === 4 && (
                <rect
                  x={selectedSocraticBox[1]}
                  y={selectedSocraticBox[0]}
                  width={Math.max(20, selectedSocraticBox[3] - selectedSocraticBox[1])}
                  height={Math.max(20, selectedSocraticBox[2] - selectedSocraticBox[0])}
                  rx="12"
                  fill="rgba(29, 78, 216, 0.16)"
                  stroke="#1D4ED8"
                  strokeWidth="6"
                />
              )}
            </svg>
          )}

          {figDrawMode && (
            <canvas
              ref={drawCanvasRef}
              width={900}
              height={520}
              onMouseDown={(e) => {
                const ctx = drawCanvasRef.current?.getContext("2d");
                if (!ctx) return;
                const p = getPt(e);
                ctx.beginPath();
                ctx.moveTo(p.x, p.y);
                isDrawingRef.current = true;
                setFigHasInk(true);
              }}
              onMouseMove={(e) => {
                if (!isDrawingRef.current) return;
                const ctx = drawCanvasRef.current?.getContext("2d");
                if (!ctx) return;
                const p = getPt(e);
                ctx.strokeStyle = figPenColor;
                ctx.lineWidth = 4;
                ctx.lineCap = "round";
                ctx.lineTo(p.x, p.y);
                ctx.stroke();
              }}
              onMouseUp={() => {
                isDrawingRef.current = false;
              }}
              onMouseLeave={() => {
                isDrawingRef.current = false;
              }}
              className="absolute inset-0 z-20 w-full h-full cursor-crosshair"
            />
          )}

          {activeVis?.label && (
            <div className="absolute bottom-2 left-2 z-10 inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#0B0D12]/90 text-[11px] font-medium text-white shadow-sm">
              <MapPin className="w-3 h-3 text-[#60A5FA]" strokeWidth={1.75} />
              <span>{activeVis.label}</span>
            </div>
          )}
        </div>
      ) : (
        <div className="p-3 rounded-xl bg-[#F8FAFC] border border-[#E2E7F0] text-xs text-[#4B5565] flex items-center gap-1.5">
          <MapPin className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
          <span>
            {tx("Đã ghim tham chiếu hình", "Pinned figure reference")}{" "}
            <span className="font-mono text-[#1D4ED8] font-medium">{item.figure_id}</span>
            {item.label ? ` · ${item.label}` : ""}
          </span>
        </div>
      )}

      {(item.caption || matchedFig?.caption) && (
        <p className="text-[11px] text-[#697586] italic">
          {item.caption || matchedFig?.caption}
        </p>
      )}

      {matchedFig?.hotspots && matchedFig.hotspots.length > 0 && !cropBox && (
        <div onClick={(e) => e.stopPropagation()} className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-medium text-[var(--ink-muted)]">
            {tx("Vùng trên hình:", "Figure regions:")}
          </span>
          {matchedFig.hotspots.map((hs) => (
            <button
              key={hs.id}
              type="button"
              onClick={() =>
                setPreviewVis({
                  action: "spotlight",
                  figure_id: matchedFig.figure_id,
                  box_2d: hs.box_2d,
                  label: hs.label,
                })
              }
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--surface-subtle)] hover:bg-[var(--accent-soft)] border border-[var(--border-hairline)] text-[11px] text-[var(--ink-primary)] hover:text-[var(--accent-ink)] transition-colors"
            >
              <Target className="w-3 h-3 text-[var(--accent-ink)]" strokeWidth={1.75} />
              <span>{hs.label}</span>
            </button>
          ))}
          {previewVis && (
            <button
              type="button"
              onClick={() => setPreviewVis(null)}
              className="px-2 py-0.5 rounded-full bg-[var(--surface-muted)] text-[11px] text-[var(--ink-muted)] font-medium"
            >
              {tx("Theo điểm nhấn của Thầy", "Follow Tutor highlight")}
            </button>
          )}
        </div>
      )}
    </div>
  );
};

type RenderBlock =
  | { kind: "flowchart"; id: string; nodes: BoardActionItem[]; edges: BoardActionItem[] }
  | { kind: "item"; item: BoardActionItem };

function matchGraphStatus(
  nodeItem: BoardActionItem,
  graphNodes: GraphNodeItem[]
): GraphNodeItem | undefined {
  const needle = (nodeItem.concept_id || nodeItem.label || "").trim().toLowerCase();
  if (!needle) return undefined;
  return graphNodes.find((gn) => {
    const gid = (gn.id || "").toLowerCase();
    const gcan = (gn.canonical_name || "").toLowerCase();
    return gid === needle || gcan === needle || (gn.aliases || []).some((a) => a.toLowerCase() === needle);
  });
}

export const ChalkboardScratchpad: React.FC<ChalkboardScratchpadProps> = ({
  boardState,
  graphNodes,
  figures = [],
  currentSectionDetail = null,
  latestWidgetValues = {},
  isStreaming,
  activeBoardItemId = "",
  onSelectBoardItem,
  socraticTargetFigureId,
  selectedSocraticBox,
  onSelectSocraticBox,
  onAskBoardElement,
  onAskInkSnapshot,
  onAskFigureInk,
  onSubmitBlank,
  onJumpToSource,
  onCreateStudentSheet,
  onDeleteStudentSheet,
  onAddStudentScratchItem,
  onDeleteStudentScratchItem,
  onCheckStudentSheet,
  onStartLesson,
  onSpawnBoardSimulation,
  onSimulationChange,
  onRecordLabObservation,
  onUnfoldStepBridge,
  onSpeakStep,
  ambientCopilotEnabled = true,
  onToggleAmbientCopilot,
  isAmbientChecking = false,
  onScratchpadIdleWatch,
  onCheckpointStruggle,
  stepperState,
  onAdvanceGate,
  onToggleAutoPlay,
  onToggleStepperPlay,
  onStepPrev,
  onStepNext,
  onSetStepperSpeed,
  onShowAllSteps,
  onBoardHoverFreeze,
  onQuickAskOnBoard,
  onQuickInputFocusChange,
  onFocusStepInComposer,
  studioTheme = "swiss",
  disciplineCategory = null,
  onBoardTelemetryChange,
  boardDrawingMode,
  onBoardDrawingModeChange,
  boardSyncSeq = 0,
  inkCommand = null,
  simParamSyncRequest = null,
  onPinToProjectBlock,
}) => {
  const { lang, tx, resolveConceptLabel } = useI18n();
  const boardDisciplineStyle = resolveBoardDisciplineStyle(disciplineCategory);
  const isArgumentBoard = boardDisciplineStyle === "argument_case";
  const pinBoardItemToProject = onPinToProjectBlock
    ? (item: BoardActionItem) => {
        if (item.op === "write_eq" || item.op === "transform_eq") {
          onPinToProjectBlock({
            kind: "formula",
            title:
              item.note ||
              item.reason ||
              item.title ||
              truncateTelemetryText(item.latex || "", 60) ||
              tx("Công thức Bảng nháp", "Board Formula"),
            content: item.narration || item.note || item.reason || "",
            latex: item.latex || "",
            source_surface: "scratchpad",
            section_ref: item.section_ref || currentSectionDetail?.section || "",
            page_number: item.page_number ?? null,
            source_file: item.source_file || currentSectionDetail?.primary_doc_id || "",
          });
          return;
        }
        if (item.op === "pin_excerpt") {
          const text = (item.markdown || item.text || "").trim();
          onPinToProjectBlock({
            kind: "excerpt",
            title: item.title || truncateTelemetryText(text, 60) || tx("Trích dẫn trên bảng", "Board Excerpt"),
            content: text,
            source_surface: "scratchpad",
            section_ref: item.section_ref || currentSectionDetail?.section || "",
            page_number: item.page_number ?? null,
            source_file: item.source_file || currentSectionDetail?.primary_doc_id || "",
          });
          return;
        }
        if (item.op === "pin_figure") {
          onPinToProjectBlock({
            kind: "figure",
            title: item.title || item.figure_id || tx("Hình minh họa", "Figure"),
            content: item.caption || item.narration || item.title || "",
            source_surface: "scratchpad",
            section_ref: item.section_ref || currentSectionDetail?.section || "",
            page_number: item.page_number ?? null,
            source_file: item.source_file || currentSectionDetail?.primary_doc_id || "",
          });
          return;
        }
        if (item.op === "trace_table") {
          const headers = item.headers || [];
          const rows = item.rows || [];
          const tableMd = [
            headers.length ? `| ${headers.join(" | ")} |` : "",
            headers.length ? `| ${headers.map(() => "---").join(" | ")} |` : "",
            ...rows.map((r) => `| ${r.join(" | ")} |`),
          ]
            .filter(Boolean)
            .join("\n");
          onPinToProjectBlock({
            kind: "note",
            title: item.title || tx("Bảng chạy tay", "Trace Table"),
            content: tableMd || item.narration || "",
            source_surface: "scratchpad",
            section_ref: currentSectionDetail?.section || "",
            source_file: currentSectionDetail?.primary_doc_id || "",
          });
          return;
        }
        if (
          item.op === "plot_math" ||
          item.op === "vector_space" ||
          item.op === "diagram_flow" ||
          item.op === "matrix_op"
        ) {
          onPinToProjectBlock({
            kind: "diagram",
            title: item.title || item.op,
            content: item.narration || item.title || item.op,
            diagram_spec: JSON.stringify(item),
            source_surface: "scratchpad",
            section_ref: currentSectionDetail?.section || "",
            source_file: currentSectionDetail?.primary_doc_id || "",
          });
          return;
        }
        const noteBody = (item.text || item.label || item.narration || "").trim();
        onPinToProjectBlock({
          kind: "note",
          title: item.title || truncateTelemetryText(noteBody, 60) || tx("Ghi chú trên bảng", "Board Note"),
          content: noteBody,
          source_surface: "scratchpad",
          section_ref: currentSectionDetail?.section || "",
          source_file: currentSectionDetail?.primary_doc_id || "",
        });
      }
    : undefined;
  void onQuickAskOnBoard;
  void onQuickInputFocusChange;
  const [sheetSelection, setSheetSelection] = useState<{
    chosenId: string;
    forActiveId: string;
    forSyncSeq: number;
  } | null>(null);
  const [isSheetMenuOpen, setIsSheetMenuOpen] = useState(false);
  const [selectedItemId, setSelectedItemId] = useState<string>("");
  const [blankInputMap, setBlankInputMap] = useState<Record<string, string>>({});
  const [focusedBlankId, setFocusedBlankId] = useState<string>("");
  const [scratchDraft, setScratchDraft] = useState<string>("");
  const [localDrawingMode, setLocalDrawingMode] = useState<boolean>(false);
  const drawingMode = boardDrawingMode ?? localDrawingMode;
  const setDrawingMode = (next: boolean | ((prev: boolean) => boolean)) => {
    const resolved = typeof next === "function" ? next(drawingMode) : next;
    setLocalDrawingMode(resolved);
    onBoardDrawingModeChange?.(resolved);
  };
  const [inkTool, setInkTool] = useState<"pen" | "eraser">("pen");
  const [penColor, setPenColor] = useState<string>("#1D4ED8");
  const [inkSheets, setInkSheets] = useState<Record<string, number>>({});
  const [inkRevision, setInkRevision] = useState<number>(0);

  const sheetMenuRef = useRef<HTMLDivElement | null>(null);
  const inkCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const sheetInkMapRef = useRef<Record<string, string>>({});
  const renderedInkSheetRef = useRef<string>("");
  const itemRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const isDrawingRef = useRef<boolean>(false);
  const lastWatchedFingerprintRef = useRef<string>("");
  const lastWatchedInkRevRef = useRef<number>(0);
  const struggleSentIdsRef = useRef<Set<string>>(new Set());
  const onScratchpadWatchRef = useRef(onScratchpadIdleWatch);
  const onCheckpointStruggleRef = useRef(onCheckpointStruggle);
  const exportInkPngRef = useRef<() => string | undefined>(() => undefined);

  useEffect(() => {
    onScratchpadWatchRef.current = onScratchpadIdleWatch;
    onCheckpointStruggleRef.current = onCheckpointStruggle;
  }, [onScratchpadIdleWatch, onCheckpointStruggle]);

  useEffect(() => {
    if (!isSheetMenuOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (sheetMenuRef.current && !sheetMenuRef.current.contains(e.target as Node)) {
        setIsSheetMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [isSheetMenuOpen]);

  const isDarkSurface = studioTheme === "dark" || studioTheme === "slate";
  const effectivePenColors = isDarkSurface
    ? ["#60A5FA", "#F8FAFC", "#FB7185"]
    : ["#1D4ED8", "#0B0D12", "#DC2626"];
  const activeStrokeColor =
    isDarkSurface && penColor === "#0B0D12" ? "#F8FAFC" : penColor;

  const sheets = boardState.sheets || [];
  const activeSheetId = boardState.active_sheet_id || sheets[0]?.sheet_id || "sheet_1";
  const effectiveSheetId =
    sheetSelection &&
    sheetSelection.forActiveId === activeSheetId &&
    sheetSelection.forSyncSeq === boardSyncSeq
      ? sheetSelection.chosenId
      : activeSheetId;
  const activeSheet =
    sheets.find((s) => s.sheet_id === effectiveSheetId) ||
    sheets.find((s) => s.sheet_id === activeSheetId) ||
    sheets[0];

  const currentViewSheetId = activeSheet?.sheet_id || "sheet_1";

  useEffect(() => {
    if (!inkCommand || inkCommand.seq <= 0 || inkCommand.op !== "clear") return;
    const targetSheetId = inkCommand.sheetId || currentViewSheetId;
    if (targetSheetId === currentViewSheetId) {
      const canvas = inkCanvasRef.current;
      const ctx = canvas?.getContext("2d");
      if (canvas && ctx) {
        ctx.globalCompositeOperation = "source-over";
        ctx.clearRect(0, 0, canvas.width, canvas.height);
      }
    }
    delete sheetInkMapRef.current[targetSheetId];
  }, [inkCommand, currentViewSheetId]);
  const isCurrentStudentSheet = Boolean(
    activeSheet?.sheet_kind === "student" || currentViewSheetId.startsWith("stu_sheet_")
  );
  const activeClearedSeq = Math.max(
    inkCommand?.clearedBySheet?.["*"] ?? 0,
    inkCommand?.clearedBySheet?.[currentViewSheetId] ?? 0
  );
  const hasInkOnActiveSheet = (inkSheets[currentViewSheetId] ?? 0) > activeClearedSeq;

  const activeSheetKind: BoardSheetKind =
    activeSheet?.sheet_kind === "student" ||
    activeSheet?.sheet_kind === "side" ||
    activeSheet?.sheet_kind === "teacher"
      ? activeSheet.sheet_kind
      : isCurrentStudentSheet
        ? "student"
        : currentViewSheetId.startsWith("sheet_side_") ||
            (activeSheet?.title || "").startsWith("Nháp phụ:") ||
            (activeSheet?.title || "").startsWith("Side:")
          ? "side"
          : "teacher";
  const validSelectedItemId =
    selectedItemId && activeSheet?.items?.some((it) => it.id === selectedItemId)
      ? selectedItemId
      : "";
  const effectiveActiveItemId = validSelectedItemId || activeBoardItemId || "";
  const sheetsCount = sheets.length;
  const itemsCount = activeSheet?.items?.length || 0;

  const onBoardTelemetryRef = useRef(onBoardTelemetryChange);
  useEffect(() => {
    onBoardTelemetryRef.current = onBoardTelemetryChange;
  }, [onBoardTelemetryChange]);
  const lastBoardTelKeyRef = useRef<string>("");

  useEffect(() => {
    const key = `${currentViewSheetId}|${activeSheetKind}|${effectiveActiveItemId}|${sheetsCount}|${itemsCount}|${drawingMode}`;
    if (key === lastBoardTelKeyRef.current) return;
    lastBoardTelKeyRef.current = key;
    onBoardTelemetryRef.current?.({
      active_sheet_id: currentViewSheetId,
      active_sheet_kind: activeSheetKind,
      active_item_id: effectiveActiveItemId,
      sheets_count: sheetsCount,
      items_count: itemsCount,
      drawing_mode: drawingMode,
    });
  }, [
    currentViewSheetId,
    activeSheetKind,
    effectiveActiveItemId,
    sheetsCount,
    itemsCount,
    drawingMode,
  ]);

  useEffect(() => {
    if (!activeBoardItemId) return;
    const node = itemRefs.current[activeBoardItemId];
    if (node && typeof node.scrollIntoView === "function") {
      node.scrollIntoView({
        behavior: "smooth",
        block: "nearest",
      });
    }
  }, [activeBoardItemId, activeSheet?.items?.length, stepperState?.isPlaying, stepperState?.gateKind]);

  // Preserve freehand handwriting ink independently for each chalkboard / student sheet
  useEffect(() => {
    const canvas = inkCanvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const prevSid = renderedInkSheetRef.current;
    if (prevSid && prevSid !== currentViewSheetId) {
      try {
        sheetInkMapRef.current[prevSid] = canvas.toDataURL("image/png");
      } catch {
        // Ignore tainted canvas serialization
      }
    }
    renderedInkSheetRef.current = currentViewSheetId;
    ctx.globalCompositeOperation = "source-over";
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    const savedUrl = sheetInkMapRef.current[currentViewSheetId];
    if (savedUrl) {
      const img = new Image();
      img.onload = () => {
        if (renderedInkSheetRef.current === currentViewSheetId) {
          ctx.globalCompositeOperation = "source-over";
          ctx.drawImage(img, 0, 0);
        }
      };
      img.src = savedUrl;
    }
  }, [currentViewSheetId]);

  const blocks: RenderBlock[] = useMemo(() => {
    const items = activeSheet?.items || [];
    const result: RenderBlock[] = [];
    let currentNodes: BoardActionItem[] = [];
    let currentEdges: BoardActionItem[] = [];
    let flowSeq = 0;

    const flushFlow = () => {
      if (currentNodes.length > 0 || currentEdges.length > 0) {
        flowSeq += 1;
        result.push({
          kind: "flowchart",
          id: `flow_${flowSeq}`,
          nodes: currentNodes,
          edges: currentEdges,
        });
        currentNodes = [];
        currentEdges = [];
      }
    };

    for (const item of items) {
      if (item.op === "add_node") {
        currentNodes.push(item);
      } else if (item.op === "connect") {
        currentEdges.push(item);
      } else {
        flushFlow();
        result.push({ kind: "item", item });
      }
    }
    flushFlow();
    return result;
  }, [activeSheet]);

  const getInkPoint = (
    e: React.PointerEvent<HTMLCanvasElement>
  ) => {
    const canvas = inkCanvasRef.current;
    if (!canvas) return { x: 0, y: 0 };
    const rect = canvas.getBoundingClientRect();
    return {
      x: ((e.clientX - rect.left) * canvas.width) / Math.max(1, rect.width),
      y: ((e.clientY - rect.top) * canvas.height) / Math.max(1, rect.height),
    };
  };

  const persistActiveSheetInk = () => {
    const canvas = inkCanvasRef.current;
    if (!canvas) return;
    try {
      sheetInkMapRef.current[currentViewSheetId] = canvas.toDataURL("image/png");
    } catch {
      // Ignore canvas export errors
    }
  };

  const clearInk = () => {
    const canvas = inkCanvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (ctx) {
      ctx.globalCompositeOperation = "source-over";
      ctx.clearRect(0, 0, canvas.width, canvas.height);
    }
    delete sheetInkMapRef.current[currentViewSheetId];
    setInkSheets((prev) => ({ ...prev, [currentViewSheetId]: 0 }));
    setInkRevision((r) => r + 1);
  };

  const exportCompositedBoardPng = (): string | undefined => {
    const inkCanvas = inkCanvasRef.current;
    if (!inkCanvas || !hasInkOnActiveSheet) return undefined;
    const offscreen = document.createElement("canvas");
    offscreen.width = inkCanvas.width;
    offscreen.height = inkCanvas.height;
    const ctx = offscreen.getContext("2d");
    if (!ctx) return undefined;
    ctx.fillStyle = "#FFFFFF";
    ctx.fillRect(0, 0, offscreen.width, offscreen.height);
    // High-contrast carbon anchors for multimodal VLM comprehension on whiteboard ink
    ctx.fillStyle = "#0B0D12";
    ctx.font = "15px monospace";
    let yCursor = 32;
    for (const it of (activeSheet?.items || []).slice(0, 12)) {
      const labelText = it.latex
        ? `[${it.id}] ${it.latex}`
        : it.label
          ? `[${it.id}] ${it.label}`
          : `[${it.id}] ${it.text || it.title || it.op}`;
      ctx.fillText(labelText.slice(0, 76), 28, yCursor);
      yCursor += 42;
      if (yCursor > offscreen.height - 24) break;
    }
    ctx.drawImage(inkCanvas, 0, 0);
    return offscreen.toDataURL("image/png");
  };

  useEffect(() => {
    exportInkPngRef.current = exportCompositedBoardPng;
  });

  // Ambient Co-Pilot 10s inactivity watcher on `Nháp của em` (items + freehand ink)
  useEffect(() => {
    if (!isCurrentStudentSheet || !ambientCopilotEnabled || !onScratchpadWatchRef.current) return;
    if (scratchDraft.trim()) return;
    const sheetItems = activeSheet?.items || [];
    const unreviewedIds = sheetItems
      .filter((it) => {
        if (it.source_kind !== "student" && !it.id.startsWith("stu_")) return false;
        if (it.struck_out) return false;
        return !(it.annotations || []).some((a) => a.op === "emphasize" || a.op === "strike_out");
      })
      .map((it) => it.id);
    const hasPendingInk = hasInkOnActiveSheet && inkRevision !== lastWatchedInkRevRef.current;
    if (unreviewedIds.length === 0 && !hasPendingInk) return;

    const fingerprint = `${currentViewSheetId}::${unreviewedIds.join(",")}::${inkRevision}`;
    if (fingerprint === lastWatchedFingerprintRef.current) return;

    const timer = window.setTimeout(() => {
      if (isDrawingRef.current) return;
      lastWatchedFingerprintRef.current = fingerprint;
      const sendInk = hasInkOnActiveSheet && inkRevision !== lastWatchedInkRevRef.current;
      lastWatchedInkRevRef.current = inkRevision;
      const snap = sendInk ? exportInkPngRef.current() : undefined;
      onScratchpadWatchRef.current?.(currentViewSheetId, snap);
    }, 10000);

    return () => window.clearTimeout(timer);
  }, [
    activeSheet?.items,
    ambientCopilotEnabled,
    currentViewSheetId,
    hasInkOnActiveSheet,
    inkRevision,
    isCurrentStudentSheet,
    scratchDraft,
  ]);

  // Proactive 35s struggle detector after focusing into an unsolved checkpoint `fill_blank`
  useEffect(() => {
    if (!focusedBlankId || !ambientCopilotEnabled || !onCheckpointStruggleRef.current) return;
    if (struggleSentIdsRef.current.has(focusedBlankId)) return;
    const targetBlank = (activeSheet?.items || []).find(
      (it) => it.id === focusedBlankId && it.op === "fill_blank" && !it.filled_correct
    );
    if (!targetBlank) return;

    const timer = window.setTimeout(() => {
      struggleSentIdsRef.current.add(focusedBlankId);
      onCheckpointStruggleRef.current?.(focusedBlankId);
    }, 35000);

    return () => window.clearTimeout(timer);
  }, [activeSheet?.items, ambientCopilotEnabled, blankInputMap, focusedBlankId]);

  const handleSendInk = () => {
    const snap = exportCompositedBoardPng();
    if (!snap) return;
    onAskInkSnapshot(snap);
    setDrawingMode(false);
  };

  const formatSheetTitle = (sheet: { sheet_id: string; sheet_kind?: string; title: string }, idx: number) => {
    const isSideSheet =
      sheet.sheet_kind === "side" ||
      sheet.sheet_id.startsWith("sheet_side_") ||
      sheet.title.startsWith("Nháp phụ:") ||
      sheet.title.startsWith("Side:");
    const isStuSheet =
      sheet.sheet_kind === "student" || sheet.sheet_id.startsWith("stu_sheet_");
    if (isStuSheet) {
      return lang === "en"
        ? sheet.title.replace(/^Nháp của em/, "My Scratchpad")
        : sheet.title.replace(/^My Scratchpad/, "Nháp của em");
    }
    if (isSideSheet) {
      return lang === "en"
        ? sheet.title.replace(/^Nháp phụ:/, "Side:")
        : sheet.title.replace(/^Side:/, "Nháp phụ:");
    }
    if (sheet.title === "Tờ nháp 1" || sheet.title === "Sheet 1" || !sheet.title) {
      return `${tx("Tờ", "Sheet")} ${idx + 1}`;
    }
    return `${tx("Tờ", "Sheet")} ${idx + 1}: ${sheet.title}`;
  };

  const activeSheetIdx = Math.max(0, sheets.findIndex((s) => s.sheet_id === currentViewSheetId));
  const activeSheetLabel = activeSheet
    ? formatSheetTitle(activeSheet, activeSheetIdx)
    : `${tx("Tờ", "Sheet")} 1`;

  return (
    <div
      data-testid="chalkboard-container"
      data-discipline-style={boardDisciplineStyle}
      data-discipline-category={disciplineCategory || "general"}
      className="relative flex flex-col h-full bg-[var(--surface-primary)]"
    >
      {/* Floating Top-Left Sheet Switcher & Ink Pill */}
      <div
        ref={sheetMenuRef}
        className="sticky top-3 z-30 mx-4 mt-3 w-fit max-w-[calc(100%-2rem)] inline-flex flex-wrap items-center gap-1 rounded-full px-2 py-1 backdrop-blur-md bg-[var(--surface-elevated)]/90 border border-[var(--border-hairline)] shadow-sm self-start shrink-0"
      >
        <div className="relative">
          <button
            type="button"
            data-testid="chalkboard-sheet-menu-btn"
            onClick={() => setIsSheetMenuOpen((v) => !v)}
            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full hover:bg-[var(--surface-subtle)] text-[11px] font-semibold text-[var(--ink-primary)] transition-colors"
          >
            {isCurrentStudentSheet ? (
              <Edit3 className="w-3 h-3 text-[var(--accent-ink)] shrink-0" strokeWidth={1.75} />
            ) : (
              <span className="font-mono tabular-nums text-[var(--accent-ink)]">
                {activeSheetIdx + 1}/{Math.max(1, sheets.length)}
              </span>
            )}
            <span className="truncate max-w-[180px] sm:max-w-[240px]">{activeSheetLabel}</span>
            <ChevronDown className="w-3 h-3 text-[var(--ink-muted)] shrink-0" strokeWidth={1.75} />
          </button>

          {isSheetMenuOpen && (
            <div className="absolute left-0 top-full mt-2 w-72 max-w-[calc(100vw-2rem)] rounded-2xl bg-[var(--surface-elevated)] border border-[var(--border-strong)] shadow-popover z-50 p-2 space-y-1">
              {sheets.map((sheet, idx) => {
                const isActive = sheet.sheet_id === activeSheet?.sheet_id;
                const isStuSheet =
                  sheet.sheet_kind === "student" || sheet.sheet_id.startsWith("stu_sheet_");
                const isSideSheet =
                  sheet.sheet_kind === "side" ||
                  sheet.sheet_id.startsWith("sheet_side_") ||
                  sheet.title.startsWith("Nháp phụ:") ||
                  sheet.title.startsWith("Side:");
                const title = formatSheetTitle(sheet, idx);
                return (
                  <div
                    key={sheet.sheet_id}
                    className={`flex items-center justify-between gap-1 rounded-xl px-2.5 py-1.5 text-xs ${
                      isActive
                        ? "bg-[var(--accent-soft)] text-[var(--accent-ink)] font-semibold"
                        : "text-[var(--ink-primary)] hover:bg-[var(--surface-subtle)]"
                    }`}
                  >
                    <button
                      type="button"
                      data-testid={`chalkboard-sheet-option-${sheet.sheet_id}`}
                      onClick={() => {
                        setSheetSelection({
                          chosenId: sheet.sheet_id,
                          forActiveId: activeSheetId,
                          forSyncSeq: boardSyncSeq,
                        });
                        setIsSheetMenuOpen(false);
                      }}
                      className="flex items-center gap-1.5 min-w-0 flex-1 text-left"
                    >
                      {isStuSheet ? (
                        <Edit3 className="w-3 h-3 shrink-0" strokeWidth={1.75} />
                      ) : isSideSheet ? (
                        <GitBranch className="w-3 h-3 shrink-0" strokeWidth={1.75} />
                      ) : null}
                      <span className="truncate">{title}</span>
                    </button>
                    {isStuSheet && sheets.length > 1 && onDeleteStudentSheet && (
                      <button
                        type="button"
                        aria-label={`${tx("Xóa", "Delete")} ${title}`}
                        onClick={() => {
                          delete sheetInkMapRef.current[sheet.sheet_id];
                          onDeleteStudentSheet(sheet.sheet_id);
                        }}
                        className="p-0.5 text-[var(--ink-muted)] hover:text-[#BE123C]"
                      >
                        <X className="w-3 h-3" strokeWidth={2} />
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {onCreateStudentSheet && (
          <button
            id="create-student-sheet-btn"
            type="button"
            onClick={() => {
              setSheetSelection(null);
              setIsSheetMenuOpen(false);
              onCreateStudentSheet();
            }}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full hover:bg-[var(--accent-soft)] text-[11px] font-medium text-[var(--accent-ink)] whitespace-nowrap transition-colors"
            title={tx("Mở tờ nháp riêng cho em tự gõ công thức và vẽ bút tay", "Open a personal scratchpad to type formulas and sketch")}
          >
            <Plus className="w-3 h-3" strokeWidth={2} />
            <span>{tx("Nháp", "My Pad")}</span>
          </button>
        )}

        <button
          id="toggle-pen-mode-btn"
          data-testid="chalkboard-pen-toggle-btn"
          type="button"
          onClick={() => {
            setDrawingMode((v) => !v);
            setInkTool("pen");
          }}
          className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-medium whitespace-nowrap transition-colors ${
            drawingMode
              ? "bg-[var(--ink-primary)] text-[var(--surface-primary)]"
              : "hover:bg-[var(--surface-subtle)] text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
          }`}
        >
          <PenTool className="w-3 h-3" strokeWidth={1.75} />
          <span>{drawingMode ? tx("Xong nét", "Done Ink") : tx("Bút viết", "Pen")}</span>
        </button>

        {drawingMode && (
          <div className="flex items-center gap-1 pl-1 border-l border-[var(--border-hairline)]">
            {effectivePenColors.map((col) => (
              <button
                key={col}
                type="button"
                onClick={() => {
                  setPenColor(col);
                  setInkTool("pen");
                }}
                style={{ backgroundColor: col }}
                aria-label={`${tx("Chọn màu bút", "Pen color")} ${col}`}
                className={`w-3.5 h-3.5 rounded-full border border-[var(--border-strong)] ${
                  inkTool === "pen" && activeStrokeColor === col ? "ring-2 ring-[#2563EB] scale-110" : ""
                }`}
              />
            ))}
            <button
              type="button"
              onClick={() => setInkTool((t) => (t === "eraser" ? "pen" : "eraser"))}
              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium ${
                inkTool === "eraser"
                  ? "bg-[var(--accent-soft)] text-[var(--accent-ink)]"
                  : "text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
              }`}
              title={tx("Tẩy từng nét bút", "Erase individual ink strokes")}
            >
              <Eraser className="w-3 h-3" strokeWidth={1.75} />
            </button>
            <button
              type="button"
              onClick={clearInk}
              className="px-1.5 py-0.5 rounded-full text-[11px] text-[var(--ink-muted)] hover:text-[#BE123C]"
              title={tx("Xóa toàn bộ nét viết", "Clear all ink strokes")}
            >
              {tx("Xóa", "Clear")}
            </button>
            <button
              type="button"
              disabled={!hasInkOnActiveSheet}
              onClick={handleSendInk}
              className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-[var(--accent-primary)] text-[11px] font-semibold text-white whitespace-nowrap disabled:opacity-35"
            >
              <Camera className="w-3 h-3" strokeWidth={1.75} />
              <span>{tx("Hỏi vùng khoanh", "Ask Ink")}</span>
            </button>
          </div>
        )}

        {isStreaming && (
          <span className="inline-flex items-center gap-1.5 pl-2 pr-1 text-[11px] font-medium text-[var(--accent-ink)]">
            <span className="w-1.5 h-1.5 rounded-full bg-[var(--accent-ink)] animate-ping" />
            <span>{tx("Đang viết", "Live")}</span>
          </span>
        )}
        {disciplineCategory && (
          <span
            title={tx("Phong cách bảng thích ứng theo ngành học", "Discipline-adapted board style")}
            className="hidden sm:inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--surface-subtle)] border border-[var(--border-hairline)] text-[10px] font-medium text-[var(--ink-muted)]"
          >
            {isArgumentBoard ? (
              <Scale className="w-2.5 h-2.5 text-[var(--accent-ink)]" strokeWidth={1.9} />
            ) : (
              <Sparkles className="w-2.5 h-2.5 text-[var(--accent-ink)]" strokeWidth={1.9} />
            )}
            <span>
              {isArgumentBoard
                ? tx("Lập luận & Trích dẫn", "Arguments & Citations")
                : boardDisciplineStyle === "stem_symbolic"
                  ? tx("Công thức & Mô phỏng", "Formulas & Simulation")
                  : tx("Bảng tổng hợp", "Balanced Board")}
            </span>
          </span>
        )}
      </div>

      {/* Student Personal Scratchpad Composer Strip (only shown on Student Scratchpad sheet) */}
      {isCurrentStudentSheet && onAddStudentScratchItem && (
        <div className="mx-4 mt-2.5 px-3 py-2 rounded-2xl border border-[var(--border-hairline)] bg-[var(--surface-subtle)] flex flex-wrap items-center gap-2 shrink-0">
          <input
            id="student-scratch-input"
            name="student_scratch_input"
            aria-label={tx("Nhập bước nháp hoặc công thức của em", "Enter your scratchpad step or formula")}
            type="text"
            value={scratchDraft}
            onChange={(e) => setScratchDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && scratchDraft.trim()) {
                e.preventDefault();
                onAddStudentScratchItem(scratchDraft);
                setScratchDraft("");
              }
            }}
            placeholder={tx(
              "Gõ bước giải nháp hoặc công thức (VD: (2-\\lambda)(3-\\lambda)=0 => \\lambda=2, 3)...",
              "Type a derivation step or formula (e.g., (2-\\lambda)(3-\\lambda)=0 => \\lambda=2, 3)..."
            )}
            className="flex-1 min-w-[200px] bg-[var(--surface-elevated)] border border-[var(--border-strong)] rounded-xl px-3 py-1.5 text-xs text-[var(--ink-primary)] placeholder-[var(--ink-muted)] focus:outline-none focus:border-[#2563EB]"
          />
          <button
            id="add-student-scratch-btn"
            type="button"
            disabled={!scratchDraft.trim()}
            onClick={() => {
              onAddStudentScratchItem(scratchDraft);
              setScratchDraft("");
            }}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[var(--ink-primary)] text-xs font-semibold text-[var(--surface-primary)] whitespace-nowrap disabled:opacity-40"
          >
            <Plus className="w-3.5 h-3.5" strokeWidth={2} />
            <span>{tx("Thêm dòng", "Add Line")}</span>
          </button>
          {onCheckStudentSheet && (
            <button
              id="check-student-sheet-btn"
              type="button"
              disabled={(activeSheet?.items?.length || 0) === 0 && !hasInkOnActiveSheet}
              onClick={() => onCheckStudentSheet(exportCompositedBoardPng())}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[var(--accent-primary)] hover:bg-[var(--accent-hover)] text-xs font-semibold text-white whitespace-nowrap disabled:opacity-40"
            >
              <CheckCircle2 className="w-3.5 h-3.5" strokeWidth={1.75} />
              <span>{tx("Nhờ Thầy chấm nháp", "Grade Scratchpad")}</span>
            </button>
          )}
          {onToggleAmbientCopilot && (
            <button
              id="toggle-ambient-copilot-btn"
              type="button"
              onClick={onToggleAmbientCopilot}
              title={tx(
                "Gia sư tự quan sát im lặng sau 10 giây ngừng tay trên tờ nháp",
                "Tutor silently reviews after 10s of inactivity"
              )}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border text-xs font-medium whitespace-nowrap transition-colors ${
                ambientCopilotEnabled
                  ? "bg-[var(--accent-soft)] border-[var(--accent-border)] text-[var(--accent-ink)]"
                  : "bg-[var(--surface-elevated)] border-[var(--border-hairline)] text-[var(--ink-muted)]"
              }`}
            >
              <Eye className="w-3.5 h-3.5 shrink-0" strokeWidth={1.75} />
              <span>
                {isAmbientChecking
                  ? tx("Đang xem nháp...", "Observing...")
                  : ambientCopilotEnabled
                    ? tx("Tự quan sát (10s)", "Auto-Watch (10s)")
                    : tx("Tắt tự quan sát", "Auto-Watch Off")}
              </span>
            </button>
          )}
        </div>
      )}

      {/* Tranquil Monograph Surface (Dot-matrix shows ONLY in Pen / Personal Scratchpad mode) */}
      <div
        className="relative flex-1 overflow-y-auto px-5 pt-4 pb-16"
        style={{
          backgroundColor: "var(--surface-primary)",
          backgroundImage:
            drawingMode || isCurrentStudentSheet
              ? "radial-gradient(var(--border-strong) 1px, transparent 1px)"
              : undefined,
          backgroundSize: "22px 22px",
        }}
      >
        <canvas
          ref={inkCanvasRef}
          width={960}
          height={680}
          onPointerDown={(e) => {
            if (!drawingMode) return;
            const canvas = inkCanvasRef.current;
            const ctx = canvas?.getContext("2d");
            if (!canvas || !ctx) return;
            try {
              canvas.setPointerCapture(e.pointerId);
            } catch {
              // Ignore synthetic events without active pointer
            }
            const p = getInkPoint(e);
            ctx.beginPath();
            ctx.moveTo(p.x, p.y);
            ctx.globalCompositeOperation = inkTool === "eraser" ? "destination-out" : "source-over";
            ctx.strokeStyle = activeStrokeColor;
            ctx.lineWidth = inkTool === "eraser" ? 20 : 3.5;
            ctx.lineCap = "round";
            ctx.lineJoin = "round";
            isDrawingRef.current = true;
            if (inkTool !== "eraser") {
              setInkSheets((prev) => ({
                ...prev,
                [currentViewSheetId]: (inkCommand?.seq ?? 0) + 1,
              }));
            }
          }}
          onPointerMove={(e) => {
            if (!drawingMode || !isDrawingRef.current) return;
            const ctx = inkCanvasRef.current?.getContext("2d");
            if (!ctx) return;
            const p = getInkPoint(e);
            ctx.lineTo(p.x, p.y);
            ctx.stroke();
          }}
          onPointerUp={() => {
            if (!isDrawingRef.current) return;
            isDrawingRef.current = false;
            persistActiveSheetInk();
            setInkRevision((r) => r + 1);
          }}
          onPointerCancel={() => {
            if (!isDrawingRef.current) return;
            isDrawingRef.current = false;
            persistActiveSheetInk();
            setInkRevision((r) => r + 1);
          }}
          className={`absolute inset-0 w-full h-full touch-none ${
            drawingMode ? "z-30 cursor-crosshair pointer-events-auto" : "z-20 pointer-events-none"
          }`}
        />

        {!activeSheet || activeSheet.items.length === 0 ? (
          isCurrentStudentSheet ? (
            hasInkOnActiveSheet ? null : (
              <div className="h-full min-h-[280px] flex flex-col items-center justify-center text-center p-6 space-y-2.5">
                <div className="inline-flex items-center justify-center gap-2 px-3 py-1">
                  <Edit3 className="w-5 h-5 text-[var(--accent-ink)] shrink-0" strokeWidth={1.75} />
                  <h4 className="font-monograph text-2xl font-medium text-[var(--ink-primary)]">
                    {tx("Tờ nháp cá nhân của em", "Your Personal Scratchpad")}
                  </h4>
                </div>
                <p className="text-xs text-[var(--ink-muted)] max-w-md leading-relaxed">
                  {tx("Gõ biểu thức hoặc bật", "Type a step or enable")} <strong>{tx("Bút viết", "Pen")}</strong>{" "}
                  {tx("để tự giải, rồi bấm", "to sketch your solution, then click")}{" "}
                  <strong>{tx("Nhờ Thầy chấm nháp", "Grade Scratchpad")}</strong>.
                </p>
              </div>
            )
          ) : (() => {
            const secTitle = currentSectionDetail?.section || activeSheet?.title || tx("Bài học mới", "New Lesson");
            const isEnQuery = (q: string) =>
              /^(what|how|why|which|when|where|explain|define|describe)\b/i.test(q.trim());
            const hookQuestion =
              lang === "en"
                ? (currentSectionDetail?.questions || []).find((q) => isEnQuery(q)) ||
                (currentSectionDetail?.questions || [])[0]
                : (currentSectionDetail?.questions || []).find((q) => !isEnQuery(q)) ||
                (currentSectionDetail?.questions || [])[0];
            const rawConcepts = (currentSectionDetail?.main_entities || []).slice(0, 4);
            const displayConcepts = rawConcepts.map((cid) => {
              const matched = graphNodes.find(
                (n) =>
                  n.id.toLowerCase() === cid.toLowerCase() ||
                  (n.canonical_name || "").toLowerCase() === cid.toLowerCase()
              );
              return matched ? resolveConceptLabel(matched) : cid;
            });
            const firstConcept = displayConcepts[0] || tx("khái niệm cốt lõi", "this core concept");
            return (
              <div className="h-full min-h-[340px] flex flex-col items-center justify-center p-6">
                <div className="w-full max-w-2xl space-y-6 text-center">
                  <div className="space-y-2.5">
                    {currentSectionDetail?.start_page != null && (
                      <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-[var(--accent-soft)] text-[11px] font-mono font-medium text-[var(--accent-ink)] tabular-nums">
                        <BookOpen className="w-3 h-3" strokeWidth={1.75} />
                        <span>{tx("Trang", "Page")} {currentSectionDetail.start_page}</span>
                      </span>
                    )}
                    <h4 className="font-monograph text-2xl sm:text-[28px] font-medium text-[var(--ink-primary)] leading-tight">
                      {secTitle}
                    </h4>
                    <p className="text-sm text-[var(--ink-muted)] max-w-xl mx-auto leading-relaxed">
                      {(lang === "en" && hookQuestion && isEnQuery(hookQuestion)) ||
                        (lang === "vi" && hookQuestion && !isEnQuery(hookQuestion))
                        ? hookQuestion
                        : isArgumentBoard
                          ? tx(
                            `Luận điểm cốt lõi của ${firstConcept} là gì, và những dẫn chứng hoặc tình huống phản biện nào làm thay đổi kết luận?`,
                            `What is the core thesis of ${firstConcept}, and which citations or counter-arguments reshape the conclusion?`
                          )
                          : tx(
                            `Điều gì quyết định bản chất của ${firstConcept}, và khi thông số thay đổi thì trạng thái sẽ biến thiên ra sao?`,
                            `What governs ${firstConcept}, and how does its state transform as parameters vary?`
                          )}
                    </p>
                  </div>

                  {displayConcepts.length > 0 && (
                    <div className="flex flex-wrap items-center justify-center gap-1.5">
                      {displayConcepts.map((lbl) => (
                        <span
                          key={lbl}
                          className="px-2.5 py-0.5 rounded-full bg-[var(--surface-subtle)] border border-[var(--border-hairline)] text-[11px] font-medium text-[var(--ink-secondary)]"
                        >
                          {lbl}
                        </span>
                      ))}
                    </div>
                  )}

                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-left pt-1">
                    {isArgumentBoard ? (
                      <button
                        type="button"
                        onClick={() => onStartLesson?.()}
                        disabled={!onStartLesson}
                        className="group p-4 rounded-2xl bg-[var(--surface-elevated)] hover:bg-[var(--accent-soft)] border border-[var(--border-hairline)] hover:border-[var(--accent-border)] transition-all space-y-1.5 disabled:opacity-45"
                      >
                        <div className="inline-flex items-center gap-1.5 text-xs font-bold text-[var(--ink-primary)] group-hover:text-[var(--accent-ink)]">
                          <Scale className="w-4 h-4 text-[var(--accent-ink)] shrink-0" strokeWidth={1.75} />
                          <span>{tx("Sơ đồ Lập luận", "Explore Argument Map")}</span>
                        </div>
                        <p className="text-[11px] text-[var(--ink-muted)] leading-relaxed">
                          {tx("Đối chiếu luận điểm, trích dẫn nguồn và tình huống phản biện.", "Compare claims, comparative citations, and counter-argument cases.")}
                        </p>
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() => onSpawnBoardSimulation?.()}
                        disabled={!onSpawnBoardSimulation}
                        className="group p-4 rounded-2xl bg-[var(--surface-elevated)] hover:bg-[var(--accent-soft)] border border-[var(--border-hairline)] hover:border-[var(--accent-border)] transition-all space-y-1.5 disabled:opacity-45"
                      >
                        <div className="inline-flex items-center gap-1.5 text-xs font-bold text-[var(--ink-primary)] group-hover:text-[var(--accent-ink)]">
                          <FlaskConical className="w-4 h-4 text-[var(--accent-ink)] shrink-0" strokeWidth={1.75} />
                          <span>{tx("Chạm Mô phỏng trước", "Explore Simulation First")}</span>
                        </div>
                        <p className="text-[11px] text-[var(--ink-muted)] leading-relaxed">
                          {tx("Kéo thanh trượt để thấy trực giác hình học trước khi học công thức.", "Adjust interactive sliders to build geometric intuition before formulas.")}
                        </p>
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={() => onStartLesson?.()}
                      disabled={!onStartLesson}
                      className="group p-4 rounded-2xl bg-[var(--accent-primary)] hover:bg-[var(--accent-hover)] text-white transition-all space-y-1.5 disabled:opacity-45 shadow-sm"
                    >
                      <div className="inline-flex items-center gap-1.5 text-xs font-bold">
                        <Play className="w-4 h-4 shrink-0" strokeWidth={2} />
                        <span>
                          {isArgumentBoard
                            ? tx("Phân tích tình huống & Dẫn chứng", "Case & Argument Walkthrough")
                            : tx("Nghe Thầy giảng từng bước", "Step-by-Step Lesson")}
                        </span>
                      </div>
                      <p className="text-[11px] text-white/85 leading-relaxed">
                        {isArgumentBoard
                          ? tx("Dựng sơ đồ lập luận, trích dẫn đối chiếu và tình huống phản biện.", "Build argument flows, comparative citations, and counter-argument cases.")
                          : tx("Dẫn dắt từng dòng biến đổi kết hợp giọng giảng trên bảng.", "Walk through derivations step by step with live chalkboard annotations.")}
                      </p>
                    </button>

                    <button
                      type="button"
                      onClick={() => {
                        setSheetSelection(null);
                        onCreateStudentSheet?.();
                      }}
                      disabled={!onCreateStudentSheet}
                      className="group p-4 rounded-2xl bg-[var(--surface-elevated)] hover:bg-[var(--surface-subtle)] border border-[var(--border-hairline)] hover:border-[var(--border-strong)] transition-all space-y-1.5 disabled:opacity-45"
                    >
                      <div className="inline-flex items-center gap-1.5 text-xs font-bold text-[var(--ink-primary)]">
                        <Edit3 className="w-4 h-4 text-[var(--ink-primary)] shrink-0" strokeWidth={1.75} />
                        <span>
                          {isArgumentBoard
                            ? tx("Tự nháp phản biện", "Draft Counter-Argument")
                            : tx("Tự nháp giải thử", "Try on Scratchpad")}
                        </span>
                      </div>
                      <p className="text-[11px] text-[var(--ink-muted)] leading-relaxed">
                        {isArgumentBoard
                          ? tx("Ghi nhanh luận điểm phản biện hoặc dẫn chứng để Thầy góp ý ngay.", "Jot down your rebuttal or citation analysis for instant Tutor feedback.")
                          : tx("Tự gõ biểu thức hoặc viết bút tay để Thầy chấm ngay trên nháp.", "Write formulas or ink sketches for instant feedback from the Tutor.")}
                      </p>
                    </button>
                  </div>
                </div>
              </div>
            );
          })()
        ) : (
          <div
            onMouseEnter={() => {
              if (stepperState?.isPlaying) onBoardHoverFreeze?.(true);
            }}
            onMouseLeave={() => onBoardHoverFreeze?.(false)}
            className="space-y-3 max-w-3xl mx-auto pb-10"
          >
            {blocks.map((block, bIdx) => {
              const hasNextRow = bIdx < blocks.length - 1;
              const isLastBlock = bIdx === blocks.length - 1;
              const showSpineGateHere = isLastBlock && Boolean(onAdvanceGate);
              const nextStepNo =
                stepperState?.gateNextStepIndex || (stepperState?.currentStepIndex ?? 0) + 1;
              const totalClusterSteps =
                stepperState?.gateTotalClusterSteps || stepperState?.totalSteps || 0;
              const spineGateNode =
                showSpineGateHere && stepperState?.gateKind === "next_board_step" ? (
                  <div className="mt-3 pt-2.5 flex flex-wrap items-center gap-2">
                    <button
                      id="gate-next-step-btn"
                      type="button"
                      onClick={onAdvanceGate}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full bg-[var(--accent-ink)] hover:opacity-92 text-xs font-semibold text-white shadow-sm transition-all duration-150 active:scale-[0.985]"
                    >
                      <ArrowDown className="w-3.5 h-3.5 shrink-0" strokeWidth={2} />
                      <span>
                        {totalClusterSteps > 0
                          ? tx(
                              `Bước tiếp theo (${nextStepNo}/${totalClusterSteps})`,
                              `Next Step (${nextStepNo}/${totalClusterSteps})`
                            )
                          : tx("Bước tiếp theo", "Next Step")}
                      </span>
                    </button>
                    {onShowAllSteps && (
                      <button
                        type="button"
                        onClick={onShowAllSteps}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full bg-[var(--surface-subtle)] hover:bg-[var(--accent-soft)] border border-[var(--border-hairline)] text-xs font-medium text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] transition-colors"
                      >
                        <SkipForward className="w-3 h-3 shrink-0" strokeWidth={1.75} />
                        <span>{tx("Hiện hết", "Show All")}</span>
                      </button>
                    )}
                  </div>
                ) : showSpineGateHere && stepperState?.gateKind === "continue_theory" ? (
                  <div className="mt-3 pt-2.5 flex flex-wrap items-center gap-2">
                    <button
                      id="gate-continue-theory-btn"
                      type="button"
                      onClick={onAdvanceGate}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full bg-[var(--ink-primary)] hover:bg-[var(--accent-ink)] text-xs font-semibold text-[var(--surface-primary)] hover:text-white shadow-sm transition-all duration-150 active:scale-[0.985]"
                    >
                      <span>
                        {stepperState.gateBoardTitle === "checkpoint"
                          ? tx("Qua câu hỏi kiểm chứng bên trái", "Continue to Checkpoint on Left")
                          : tx("Đọc tiếp lý thuyết bên trái", "Continue Theory on Left")}
                      </span>
                      <ArrowRight className="w-3.5 h-3.5 shrink-0" strokeWidth={2} />
                    </button>
                  </div>
                ) : null;

              if (block.kind === "flowchart") {
                return (
                  <div key={block.id} className="flex items-stretch gap-3">
                    <div className="w-8 shrink-0 flex flex-col items-center pt-3 select-none">
                      <GitBranch className="w-3.5 h-3.5 text-[var(--accent-ink)]" strokeWidth={1.75} />
                      {hasNextRow && (
                        <div aria-hidden="true" className="w-px flex-1 mt-1.5 bg-[var(--spine-line)]" />
                      )}
                    </div>
                    <div className="flex-1 min-w-0">
                      <div
                        data-discipline-style={boardDisciplineStyle}
                        className="p-4 rounded-2xl bg-[var(--surface-subtle)]/75 border border-transparent hover:border-[var(--border-hairline)] transition-all space-y-3"
                      >
                      <div className="flex items-center gap-2 text-[11px] font-mono uppercase tracking-wider text-[var(--accent-ink)] font-semibold">
                        <span>
                          {isArgumentBoard
                            ? tx("Sơ đồ Lập luận & Đối chiếu", "Argument & Evidence Map")
                            : tx("Sơ đồ khái niệm & Liên kết Neo4j", "Concept Map & Graph Links")}
                        </span>
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2.5">
                        {block.nodes.map((node) => {
                          const gn = matchGraphStatus(node, graphNodes);
                          const isSelected = selectedItemId === node.id;
                          const statusStyle = gn?.has_misconception
                            ? "bg-rose-500/10 border-rose-500/30 text-rose-700"
                            : gn?.is_paused_target
                              ? "bg-[var(--accent-soft)] border-[var(--accent-ring)] text-[var(--accent-ink)]"
                              : gn?.learned
                                ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-700"
                                : "bg-[var(--surface-elevated)] border-[var(--border-hairline)] text-[var(--ink-primary)]";
                          return (
                            <button
                              key={node.id}
                              type="button"
                              onClick={() =>
                                setSelectedItemId(isSelected ? "" : node.id)
                              }
                              className={`text-left p-3 rounded-xl border transition-all ${statusStyle} ${isSelected ? "shadow-[var(--active-card-shadow)] border-[var(--accent-ring)]" : "hover:border-[var(--border-strong)]"
                                }`}
                            >
                              <div className="flex items-center justify-between gap-2 mb-1">
                                <span className="text-[11px] font-mono text-[var(--ink-muted)] tabular-nums">
                                  #{node.id}
                                </span>
                                {gn?.has_misconception && (
                                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-[var(--surface-elevated)] text-rose-600 font-semibold">
                                    {tx("Cần ôn lại", "Needs Review")}
                                  </span>
                                )}
                                {gn?.learned && !gn.has_misconception && (
                                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-[var(--surface-elevated)] text-emerald-600 font-semibold">
                                    {tx("Đã hiểu", "Mastered")}
                                  </span>
                                )}
                              </div>
                              <div className="text-xs font-semibold">
                                {gn ? resolveConceptLabel(gn) : (node.label || node.concept_id || node.id)}
                              </div>
                            </button>
                          );
                        })}
                      </div>

                      {block.edges.length > 0 && (
                        <div className="flex flex-wrap gap-2 pt-2 border-t border-[var(--border-hairline)]">
                          {block.edges.map((ed) => (
                            <div
                              key={ed.id}
                              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border-hairline)] text-[11px] text-[var(--ink-primary)]"
                            >
                              <span className="font-mono font-medium">{ed.from_id}</span>
                              <ChevronRight className="w-3.5 h-3.5 text-[var(--accent-ink)]" strokeWidth={1.75} />
                              <span className="font-mono font-medium">{ed.to_id}</span>
                              {ed.label && (
                                <span className="text-[var(--accent-ink)] italic">({ed.label})</span>
                              )}
                            </div>
                          ))}
                        </div>
                      )}
                      </div>
                      {spineGateNode}
                    </div>
                  </div>
                );
              }

              const { item } = block;
              const prevBlock = bIdx > 0 ? blocks[bIdx - 1] : null;
              const prevMathItem =
                prevBlock &&
                  prevBlock.kind === "item" &&
                  (prevBlock.item.op === "write_eq" || prevBlock.item.op === "transform_eq")
                  ? prevBlock.item
                  : null;
              const showStepBridge = Boolean(
                prevMathItem &&
                (item.op === "transform_eq" || item.op === "write_eq") &&
                !isCurrentStudentSheet
              );
              const isSelected = selectedItemId === item.id;
              const isActiveStep = Boolean(activeBoardItemId && activeBoardItemId === item.id);
              const isElevated = isActiveStep || isSelected;
              const spotlightDimClass =
                (stepperState?.isPlaying || (stepperState?.gateKind && stepperState.gateKind !== "none")) &&
                activeBoardItemId &&
                item.id !== activeBoardItemId
                  ? "opacity-55 hover:opacity-100 transition-opacity duration-200"
                  : "";
              const emphAnn = (item.annotations || []).find((a) => a.op === "emphasize");
              const isEmerald = emphAnn?.color === "emerald" || item.filled_correct;
              const toggleCardSelection = () => {
                const nextId = isSelected ? "" : item.id;
                setSelectedItemId(nextId);
                onSelectBoardItem?.(nextId || item.id);
              };
              const askCardInComposer = (e: React.MouseEvent) => {
                e.stopPropagation();
                if (onFocusStepInComposer) {
                  onFocusStepInComposer(item);
                } else {
                  onAskBoardElement(item);
                }
              };

              const spineNum = String(item.step_no ?? bIdx + 1).padStart(2, "0");
              const wrapSpineRow = (inner: React.ReactNode) => (
                <div
                  key={item.id}
                  data-testid={`chalkboard-item-${item.id}`}
                  ref={(el) => {
                    itemRefs.current[item.id] = el;
                  }}
                  className={`flex items-stretch gap-3 ${spotlightDimClass}`}
                >
                  <div className="w-8 shrink-0 flex flex-col items-center pt-3.5 select-none">
                    <span
                      className={`font-mono text-[11px] font-semibold tabular-nums transition-colors ${isElevated
                        ? "text-[var(--accent-ink)]"
                        : "text-[var(--ink-muted)]"
                        }`}
                    >
                      {spineNum}
                    </span>
                    {hasNextRow && (
                      <div aria-hidden="true" className="w-px flex-1 mt-1.5 bg-[var(--spine-line)]" />
                    )}
                  </div>
                  <div className="flex-1 min-w-0">
                    {inner}
                    {spineGateNode}
                  </div>
                </div>
              );

              if (item.op === "plot_math") {
                return wrapSpineRow(
                  <MathPlotCard
                    item={item}
                    isActiveStep={isActiveStep}
                    isStreaming={isStreaming}
                    onSelect={toggleCardSelection}
                    onAskStep={() => (onFocusStepInComposer ? onFocusStepInComposer(item) : onAskBoardElement(item))}
                    onPinToProject={pinBoardItemToProject}
                  />
                );
              }

              if (item.op === "vector_space") {
                return wrapSpineRow(
                  <VectorSpaceCard
                    item={item}
                    isActiveStep={isActiveStep}
                    isStreaming={isStreaming}
                    onSelect={toggleCardSelection}
                    onAskStep={() => (onFocusStepInComposer ? onFocusStepInComposer(item) : onAskBoardElement(item))}
                    onPinToProject={pinBoardItemToProject}
                  />
                );
              }

              if (item.op === "diagram_flow") {
                return wrapSpineRow(
                  <DiagramFlowCard
                    item={item}
                    isActiveStep={isActiveStep}
                    isStreaming={isStreaming}
                    disciplineStyle={boardDisciplineStyle}
                    onSelect={toggleCardSelection}
                    onAskStep={() => (onFocusStepInComposer ? onFocusStepInComposer(item) : onAskBoardElement(item))}
                    onPinToProject={pinBoardItemToProject}
                  />
                );
              }

              if (item.op === "matrix_op") {
                return wrapSpineRow(
                  <MatrixOpCard
                    item={item}
                    isActiveStep={isActiveStep}
                    isStreaming={isStreaming}
                    onSelect={toggleCardSelection}
                    onAskStep={() => (onFocusStepInComposer ? onFocusStepInComposer(item) : onAskBoardElement(item))}
                    onPinToProject={pinBoardItemToProject}
                  />
                );
              }

              if (item.op === "pin_simulation" && item.simulation) {
                const simData = item.simulation;
                return wrapSpineRow(
                  <div
                    onClick={toggleCardSelection}
                    className={`group p-4 rounded-2xl border cursor-pointer transition-all space-y-2.5 ${isElevated
                      ? "bg-[var(--surface-elevated)] border-[var(--accent-ring)]/40 shadow-[var(--active-card-shadow)]"
                      : "bg-transparent border-transparent hover:bg-[var(--surface-subtle)]/70"
                      }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-[var(--accent-ink)]">
                        <FlaskConical className="w-3.5 h-3.5" strokeWidth={1.75} />
                        <span>{simData.title || tx("Mô phỏng tương tác", "Interactive Simulation")}</span>
                      </span>
                      <div className="opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity flex items-center gap-1">
                        {item.narration && onSpeakStep && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onSpeakStep(item);
                            }}
                            title={tx("Nghe Thầy giải thích mô phỏng", "Listen to Tutor explanation")}
                            className="p-1 rounded-md text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--accent-soft)] transition-colors"
                          >
                            <Volume2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={askCardInComposer}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--accent-soft)] transition-colors"
                        >
                          <HelpCircle className="w-3 h-3" strokeWidth={1.75} />
                          <span>{tx("Hỏi", "Ask")}</span>
                        </button>
                      </div>
                    </div>

                    <React.Suspense
                      fallback={
                        <div className="p-6 text-center text-xs text-[var(--ink-secondary)]">
                          {tx("Đang khởi tạo mô phỏng tương tác...", "Initializing interactive simulation...")}
                        </div>
                      }
                    >
                      <SimulationSandbox
                        compact
                        simulation={simData}
                        isLoading={false}
                        latestValues={
                          simData.simulation_id ? latestWidgetValues[simData.simulation_id] : undefined
                        }
                        paramSyncRequest={simParamSyncRequest}
                        onGenerateSimulation={() =>
                          onSpawnBoardSimulation?.(item.title || simData.title, item.id)
                        }
                        onSimulationChange={onSimulationChange || (() => { })}
                        onRecordObservation={
                          onRecordLabObservation
                            ? (simTitle, vals) => onRecordLabObservation(simTitle, vals, item.id)
                            : undefined
                        }
                      />
                    </React.Suspense>

                    {item.narration && (
                      <div className="pt-2 border-t border-[var(--border-hairline)] text-xs text-[var(--ink-secondary)] leading-relaxed">
                        <FormattedContent content={item.narration} />
                      </div>
                    )}
                  </div>
                );
              }

              if (item.op === "pin_figure") {
                return wrapSpineRow(
                  <PinnedFigureCard
                    item={item}
                    figures={figures}
                    isSelected={isSelected || isActiveStep}
                    socraticTargetFigureId={socraticTargetFigureId}
                    selectedSocraticBox={selectedSocraticBox}
                    onSelectSocraticBox={onSelectSocraticBox}
                    onToggleSelect={toggleCardSelection}
                    onAskBoardElement={onAskBoardElement}
                    onFocusStepInComposer={onFocusStepInComposer}
                    onAskFigureInk={onAskFigureInk}
                    onJumpToSource={onJumpToSource}
                    onPinToProject={pinBoardItemToProject ? () => pinBoardItemToProject(item) : undefined}
                  />
                );
              }

              if (item.op === "pin_excerpt") {
                const isStudentPin = item.source_kind === "student";
                const isComparativeCitation =
                  !isStudentPin &&
                  (item.style === "citation_compare" || isArgumentBoard);
                const locText = [
                  item.source_label || "",
                  item.page_number ? `${tx("Tr.", "p.")} ${item.page_number}` : "",
                  item.section_ref || "",
                ]
                  .filter(Boolean)
                  .join(" · ");
                return wrapSpineRow(
                  <div
                    onClick={toggleCardSelection}
                    className={`group p-4 rounded-2xl border cursor-pointer transition-all space-y-2.5 ${isElevated
                      ? "bg-[var(--surface-elevated)] border-[var(--accent-ring)]/40 shadow-[var(--active-card-shadow)]"
                      : "bg-transparent border-transparent hover:bg-[var(--surface-subtle)]/70"
                      }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <span
                          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold ${isStudentPin
                            ? "bg-[var(--ink-primary)] text-[var(--surface-primary)]"
                            : "bg-[var(--accent-soft)] text-[var(--accent-ink)]"
                            }`}
                        >
                          {isComparativeCitation ? (
                            <Quote className="w-3 h-3" strokeWidth={1.75} />
                          ) : (
                            <BookOpen className="w-3 h-3" strokeWidth={1.75} />
                          )}
                          <span>
                            {isStudentPin
                              ? tx("Đoạn em ghim hỏi", "Your Pinned Excerpt")
                              : isComparativeCitation
                                ? tx("Trích dẫn đối chiếu", "Comparative Citation")
                                : tx("Trích giáo trình", "Textbook Excerpt")}
                          </span>
                        </span>
                        {item.title && (
                          <span className="text-xs font-semibold text-[var(--ink-primary)] truncate">
                            {item.title}
                          </span>
                        )}
                      </div>
                      <div className="opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity flex items-center gap-1">
                        {(locText || onJumpToSource) && onJumpToSource && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onJumpToSource({
                                section: item.section_ref || undefined,
                                pageNumber: item.page_number ?? undefined,
                                sourceFile: item.source_file || undefined,
                              });
                            }}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--accent-soft)] hover:bg-[var(--accent-ink)] text-[11px] font-medium text-[var(--accent-ink)] hover:text-white transition-colors"
                          >
                            <span>{locText || tx("Mở sách gốc", "Open Source")}</span>
                            <ExternalLink className="w-2.5 h-2.5" strokeWidth={1.75} />
                          </button>
                        )}
                        {pinBoardItemToProject && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              pinBoardItemToProject(item);
                            }}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--accent-soft)] transition-colors"
                            title={tx("Ghim vào Khay Nguyên liệu Project", "Pin to Project Building Blocks")}
                          >
                            <Pin className="w-3 h-3" strokeWidth={1.75} />
                            <span>{tx("Ghim Project", "Pin Project")}</span>
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={askCardInComposer}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--accent-soft)] transition-colors"
                        >
                          <HelpCircle className="w-3 h-3" strokeWidth={1.75} />
                          <span>{tx("Hỏi", "Ask")}</span>
                        </button>
                      </div>
                    </div>

                    <div className="p-3 rounded-xl bg-[var(--surface-subtle)] border border-[var(--border-hairline)] text-xs text-[var(--ink-primary)]">
                      <FormattedContent content={item.markdown || item.text || ""} />
                    </div>

                    {item.narration && (
                      <div className="pt-2 border-t border-[var(--border-hairline)] text-xs text-[var(--ink-secondary)] leading-relaxed">
                        <FormattedContent content={item.narration} />
                      </div>
                    )}
                  </div>
                );
              }

              if (item.op === "write_eq" || item.op === "transform_eq") {
                const narrationText = (item.narration || "").trim();
                const showStandaloneNote = Boolean(item.note && item.note.trim());
                return wrapSpineRow(
                  <div className="space-y-1.5">
                    {(showStepBridge || (bIdx === 0 && item.op === "transform_eq")) && (
                      <div className="flex items-center gap-2 pl-2 text-[11px] text-[var(--ink-secondary)]">
                        <ArrowDown className="w-3 h-3 text-[var(--accent-ink)] shrink-0" strokeWidth={2} />
                        <span className="font-medium">
                          {item.reason || item.note || tx("Bước tiếp theo", "Next step")}
                        </span>
                        {prevMathItem && onUnfoldStepBridge && (
                          <button
                            type="button"
                            onClick={() => onUnfoldStepBridge(prevMathItem, item)}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--accent-soft)] hover:bg-[var(--accent-ink)] text-[11px] font-semibold text-[var(--accent-ink)] hover:text-white transition-colors"
                            title={tx("Mở thêm bước giải thích trung gian ngay tại khớp chuyển này", "Reveal an intermediate derivation step here")}
                          >
                            <Sparkles className="w-2.5 h-2.5" strokeWidth={2} />
                            <span>{tx("Tại sao?", "Why?")}</span>
                          </button>
                        )}
                      </div>
                    )}

                    <div
                      onClick={toggleCardSelection}
                      className={`group relative px-4 py-3.5 rounded-2xl border cursor-pointer transition-all ${item.struck_out
                        ? "bg-rose-500/10 border-rose-500/35"
                        : isEmerald
                          ? "bg-emerald-500/10 border-emerald-500/40 shadow-[var(--active-card-shadow)]"
                          : isElevated
                            ? "bg-[var(--surface-elevated)] border-[var(--accent-ring)]/40 shadow-[var(--active-card-shadow)]"
                            : emphAnn
                              ? "bg-[var(--accent-soft)]/50 border-[var(--accent-ring)]/35"
                              : "bg-transparent border-transparent hover:bg-[var(--surface-subtle)]/70"
                        }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5 min-h-[20px]">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {item.source_kind === "student" && (
                            <span className="text-[11px] px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-ink)] font-semibold">
                              {tx("Nháp của em", "My Scratchpad")}
                            </span>
                          )}
                          {showStandaloneNote && narrationText && (
                            <span className="text-[11px] font-medium text-[var(--ink-secondary)]">
                              {item.note}
                            </span>
                          )}
                          {item.pointer_label && (
                            <span className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-700 font-semibold">
                              <Target className="w-3 h-3 shrink-0" strokeWidth={1.75} />
                              <span>{item.pointer_label}</span>
                            </span>
                          )}
                          {isActiveStep && (
                            <span className="inline-flex items-center gap-1.5 text-[11px] px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-ink)] font-semibold">
                              {isStreaming && (
                                <span className="w-1.5 h-1.5 rounded-full bg-[var(--accent-ink)] animate-ping" />
                              )}
                              <span>{isStreaming ? tx("Đang giảng", "Teaching") : tx("Đang xem", "Active")}</span>
                            </span>
                          )}
                          {emphAnn?.label && (
                            <span
                              className={`inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full font-semibold ${isEmerald
                                ? "bg-emerald-600 text-white"
                                : "bg-[var(--accent-ink)] text-white"
                                }`}
                            >
                              <CircleDot className="w-3 h-3" strokeWidth={2} />
                              {emphAnn.label}
                            </span>
                          )}
                          {item.struck_out && (
                            <span className="text-[11px] px-2 py-0.5 rounded-full bg-[var(--surface-elevated)] text-rose-600 font-semibold flex items-center gap-1">
                              <XCircle className="w-3 h-3" strokeWidth={1.75} />
                              {item.strike_reason || tx("Cần sửa", "Needs fix")}
                            </span>
                          )}
                        </div>

                        <div className="opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity flex items-center gap-1">
                          {item.page_number != null && onJumpToSource && (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                onJumpToSource({
                                  section: item.section_ref || undefined,
                                  pageNumber: item.page_number ?? undefined,
                                  sourceFile: item.source_file || undefined,
                                });
                              }}
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[11px] font-medium text-[var(--accent-ink)]"
                            >
                              <BookOpen className="w-3 h-3" strokeWidth={1.75} />
                              <span>{tx("Tr.", "p.")}{item.page_number}</span>
                            </button>
                          )}
                          {(narrationText || item.latex) && onSpeakStep && (
                            <button
                              type="button"
                              aria-label={tx("Nghe Thầy đọc bước này", "Listen to step narration")}
                              title={tx("Nghe Thầy giải thích bước này", "Listen to Tutor explanation for this step")}
                              onClick={(e) => {
                                e.stopPropagation();
                                onSpeakStep(item);
                              }}
                              className="p-1 rounded-full text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--accent-soft)] transition-colors"
                            >
                              <Volume2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                            </button>
                          )}
                          {pinBoardItemToProject && (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                pinBoardItemToProject(item);
                              }}
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--accent-soft)] transition-colors"
                              title={tx("Ghim vào Khay Nguyên liệu Project", "Pin to Project Building Blocks")}
                            >
                              <Pin className="w-3 h-3" strokeWidth={1.75} />
                              <span>{tx("Ghim Project", "Pin Project")}</span>
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={askCardInComposer}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--accent-soft)] transition-colors"
                            title={tx("Ghim bước này vào khung hỏi ở dưới", "Pin this step into the composer below")}
                          >
                            <HelpCircle className="w-3 h-3" strokeWidth={1.75} />
                            <span>{tx("Hỏi", "Ask")}</span>
                          </button>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onAskBoardElement(item);
                            }}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--accent-soft)] transition-colors"
                            title={tx("Bung bước giải thích trung gian ngay tại đây", "Unfold intermediate step here")}
                          >
                            <Sparkles className="w-3 h-3" strokeWidth={1.75} />
                            <span>{tx("Bung chi tiết", "Unfold")}</span>
                          </button>
                          {item.source_kind === "student" && onDeleteStudentScratchItem && (
                            <button
                              type="button"
                              aria-label={`${tx("Xóa dòng nháp", "Delete line")} ${item.id}`}
                              title={tx("Xóa dòng nháp này", "Delete this scratchpad line")}
                              onClick={(e) => {
                                e.stopPropagation();
                                onDeleteStudentScratchItem(currentViewSheetId, item.id);
                              }}
                              className="p-1 rounded-full text-[var(--ink-secondary)] hover:text-rose-600 hover:bg-rose-500/10 transition-colors"
                            >
                              <Trash2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                            </button>
                          )}
                        </div>
                      </div>

                      <div
                        className={`text-center text-base text-[var(--ink-primary)] py-1.5 ${item.struck_out ? "line-through decoration-rose-600 decoration-2" : ""
                          }`}
                      >
                        <KatexMath tex={item.latex || ""} displayMode />
                      </div>

                      {item.focus && (
                        <div className="mt-2 flex items-center justify-center gap-2 text-xs text-[var(--accent-ink)]">
                          <span className="text-[11px] font-mono font-semibold">
                            {tx("Điểm nhấn:", "Key Focus:")}
                          </span>
                          <span className="px-2.5 py-0.5 rounded-lg bg-[var(--accent-soft)] text-[var(--ink-primary)]">
                            <KatexMath tex={item.focus} />
                          </span>
                        </div>
                      )}

                      {narrationText ? (
                        <div className="mt-2.5 pt-2 border-t border-[var(--border-hairline)] text-xs text-[var(--ink-secondary)] leading-relaxed">
                          <FormattedContent content={narrationText} />
                        </div>
                      ) : (
                        showStandaloneNote && (
                          <p className="mt-2 text-xs text-[var(--ink-secondary)] text-center">
                            {item.note}
                          </p>
                        )
                      )}

                      {item.struck_out && onSpawnBoardSimulation && (
                        <div
                          onClick={(e) => e.stopPropagation()}
                          className="mt-2.5 flex justify-end"
                        >
                          <button
                            type="button"
                            onClick={() =>
                              onSpawnBoardSimulation(
                                tx(
                                  `Phản ví dụ trực quan kiểm chứng bước: ${item.latex || item.note || ""} (${item.strike_reason || "cần kiểm tra lại"})`,
                                  `Visual counterexample to verify step: ${item.latex || item.note || ""} (${item.strike_reason || "needs verification"})`
                                ),
                                item.id
                              )
                            }
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[var(--surface-elevated)] hover:bg-[var(--accent-ink)] text-[11px] font-semibold text-rose-600 hover:text-white border border-[var(--border-hairline)] transition-colors"
                          >
                            <FlaskConical className="w-3.5 h-3.5" strokeWidth={1.75} />
                            <span>{tx("Phản ví dụ Mô phỏng", "Visual Counterexample")}</span>
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                );
              }

              if (item.op === "trace_table") {
                const headers = item.headers || [];
                const rows = item.rows || [];
                return wrapSpineRow(
                  <div
                    onClick={toggleCardSelection}
                    className={`group p-4 rounded-2xl border cursor-pointer space-y-2.5 overflow-x-auto transition-all ${isElevated
                      ? "bg-[var(--surface-elevated)] border-[var(--accent-ring)]/40 shadow-[var(--active-card-shadow)]"
                      : "bg-transparent border-transparent hover:bg-[var(--surface-subtle)]/70"
                      }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-semibold text-[var(--ink-primary)]">
                      <div className="flex items-center gap-2">
                        <Table2 className="w-4 h-4 text-[var(--accent-ink)]" strokeWidth={1.75} />
                        <span>{item.title || tx("Bảng chạy tay từng bước", "Step-by-step Trace Table")}</span>
                      </div>
                      <div className="flex items-center gap-1.5">
                        {item.pointer_label && (
                          <span className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-700 font-semibold">
                            <Target className="w-3 h-3 shrink-0" strokeWidth={1.75} />
                            <span>{item.pointer_label}</span>
                          </span>
                        )}
                        {pinBoardItemToProject && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              pinBoardItemToProject(item);
                            }}
                            className="opacity-0 group-hover:opacity-100 inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--accent-soft)] transition-all"
                            title={tx("Ghim vào Khay Nguyên liệu Project", "Pin to Project Building Blocks")}
                          >
                            <Pin className="w-3 h-3" strokeWidth={1.75} />
                            <span>{tx("Ghim Project", "Pin Project")}</span>
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={askCardInComposer}
                          className="opacity-0 group-hover:opacity-100 inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--accent-soft)] transition-all"
                        >
                          <HelpCircle className="w-3 h-3" strokeWidth={1.75} />
                          <span>{tx("Hỏi", "Ask")}</span>
                        </button>
                      </div>
                    </div>
                    <table className="w-full text-left border-collapse text-xs">
                      <thead>
                        <tr className="bg-[var(--surface-subtle)] border-y border-[var(--border-hairline)] text-[var(--accent-ink)] font-mono">
                          {headers.map((h, hIdx) => (
                            <th key={hIdx} className="py-2 px-3 font-semibold">
                              {h}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {rows.map((r, rIdx) => (
                          <tr
                            key={rIdx}
                            className={`border-b border-[var(--border-hairline)] font-mono tabular-nums ${rIdx === rows.length - 1
                              ? "bg-[var(--accent-soft)]/70 text-[var(--accent-ink)] font-semibold"
                              : "text-[var(--ink-primary)]"
                              }`}
                          >
                            {r.map((cell, cIdx) => (
                              <td key={cIdx} className="py-2 px-3">
                                {cell}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    {item.narration && (
                      <div className="pt-2 border-t border-[var(--border-hairline)] text-xs text-[var(--ink-secondary)] leading-relaxed">
                        <FormattedContent content={item.narration} />
                      </div>
                    )}
                  </div>
                );
              }

              if (item.op === "fill_blank") {
                const draftVal = blankInputMap[item.id] || "";
                const exerciseBody = item.markdown || item.text || item.narration || "";
                const submitBlankAnswer = (ans: string) => {
                  const trimmed = ans.trim();
                  if (!trimmed || !onSubmitBlank) return;
                  onSubmitBlank(trimmed, item);
                };
                return wrapSpineRow(
                  <div
                    className={`p-4 rounded-2xl border space-y-3 transition-all ${item.filled_correct
                      ? "bg-emerald-500/10 border-emerald-500/40"
                      : item.struck_out
                        ? "bg-rose-500/10 border-rose-500/40"
                        : isElevated
                          ? "bg-[var(--surface-elevated)] border-[var(--accent-ring)] shadow-[var(--active-card-shadow)]"
                          : "bg-[var(--accent-soft)]/45 border-[var(--accent-ring)]/30"
                      }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--ink-primary)]">
                        <PenTool className="w-3.5 h-3.5 text-[var(--accent-ink)]" strokeWidth={1.75} />
                        <span>
                          {item.title ||
                            (isArgumentBoard
                              ? tx("Câu hỏi phân tích & phản biện", "Argument & Case Checkpoint")
                              : tx("Bài tập tương tác trên bảng", "Interactive Board Exercise"))}
                        </span>
                      </span>
                      {item.filled_correct ? (
                        <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-600">
                          <CheckCircle2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                          <span>{tx("Đã giải đúng:", "Solved:")}</span>
                          {renderMathOrText(item.filled_value)}
                        </span>
                      ) : item.struck_out ? (
                        <span className="inline-flex items-center gap-1 text-xs font-semibold text-rose-600">
                          <XCircle className="w-3.5 h-3.5" strokeWidth={1.75} />
                          {item.strike_reason || `${tx("Cần thử lại", "Try again")} (${item.filled_value || "?"})`}
                        </span>
                      ) : (
                        <span className="px-2 py-0.5 rounded-full bg-[var(--surface-elevated)] text-[11px] font-semibold text-[var(--accent-ink)]">
                          {tx("Đang chờ em giải", "Waiting for your answer")}
                        </span>
                      )}
                    </div>

                    {exerciseBody && (
                      <div className="p-3 rounded-xl bg-[var(--surface-elevated)] text-xs text-[var(--ink-primary)] leading-relaxed">
                        <FormattedContent content={exerciseBody} />
                      </div>
                    )}

                    {item.prompt_latex && (() => {
                      const rawPromptTex = item.prompt_latex.trim();
                      const hasLongTextCmd = /\\text\{[^{}]{24,}\}/.test(rawPromptTex);
                      const strippedWords = rawPromptTex
                        .replace(/\\[A-Za-z]+/g, " ")
                        .replace(/\[\?\]/g, " ")
                        .replace(/[^A-Za-zÀ-ỹ\s]/g, " ")
                        .trim()
                        .split(/\s+/)
                        .filter((w) => w.length >= 2);
                      const isProseMixed =
                        rawPromptTex.includes("$") ||
                        hasLongTextCmd ||
                        strippedWords.length >= 4;

                      if (isProseMixed) {
                        if (rawPromptTex === exerciseBody.trim()) return null;
                        let mdPrompt = rawPromptTex.replace(/\\text\{([^{}]*)\}/g, "$1");
                        if (!mdPrompt.includes("$")) {
                          mdPrompt = mdPrompt.replace(
                            /(?<!\$)(\\mathcal\{O\}\([^()\n]+\)|\bO\([^()\n]+\))/g,
                            (_m, g1: string) => `$${g1}$`
                          );
                        }
                        mdPrompt = autoWrapBareLatex(mdPrompt);
                        return (
                          <div className="p-3 rounded-xl bg-[var(--surface-elevated)] text-xs text-[var(--ink-primary)] leading-relaxed break-words">
                            <FormattedContent content={mdPrompt} />
                          </div>
                        );
                      }

                      return (
                        <div className="p-3 rounded-xl bg-[var(--surface-elevated)] text-center text-[var(--ink-primary)] overflow-x-auto max-w-full">
                          <KatexMath tex={rawPromptTex} displayMode />
                        </div>
                      );
                    })()}

                    {item.hint && !item.filled_correct && (
                      <p className="text-xs text-[var(--accent-ink)]">
                        <strong>{tx("Gợi ý:", "Hint:")}</strong> {item.hint}
                      </p>
                    )}

                    {!item.filled_correct && onSubmitBlank && (
                      <div className="space-y-2">
                        {item.choices && item.choices.length > 0 && (
                          <div className="flex flex-wrap gap-1.5">
                            {item.choices.map((ch) => (
                              <button
                                key={ch}
                                type="button"
                                onClick={() => submitBlankAnswer(ch)}
                                className="px-3 py-1.5 rounded-xl bg-[var(--surface-elevated)] hover:bg-[var(--accent-ink)] border border-[var(--border-hairline)] text-xs font-medium text-[var(--ink-primary)] hover:text-white transition-colors"
                              >
                                {renderMathOrText(ch)}
                              </button>
                            ))}
                          </div>
                        )}
                        <div className="flex flex-wrap items-center gap-2">
                          <input
                            id={`board-blank-${item.id}`}
                            name="board_blank_answer"
                            aria-label={tx("Điền đáp án vào bài tập trên bảng", "Enter answer for board exercise")}
                            type="text"
                            value={draftVal}
                            onFocus={() => setFocusedBlankId(item.id)}
                            onBlur={() => setFocusedBlankId((prev) => (prev === item.id ? "" : prev))}
                            onChange={(e) =>
                              setBlankInputMap((prev) => ({ ...prev, [item.id]: e.target.value }))
                            }
                            onKeyDown={(e) => {
                              if (e.key === "Enter" && draftVal.trim()) {
                                e.preventDefault();
                                submitBlankAnswer(draftVal);
                                setBlankInputMap((prev) => ({ ...prev, [item.id]: "" }));
                              }
                            }}
                            placeholder={
                              item.blank_placeholder ||
                              (isArgumentBoard
                                ? tx("Nhập lập luận hoặc phương án phản biện của em...", "Enter your argument or counter-case choice...")
                                : tx("Nhập đáp án điền vào chỗ khuyết [?] hoặc lời giải ngắn...", "Type your answer for [?] or a short solution..."))
                            }
                            className="flex-1 min-w-[180px] bg-[var(--surface-elevated)] border border-[var(--border-strong)] rounded-xl px-3 py-1.5 text-xs text-[var(--ink-primary)] placeholder-[var(--ink-muted)] focus:outline-none focus:border-[var(--accent-ring)]"
                          />
                          <button
                            type="button"
                            disabled={!draftVal.trim()}
                            onClick={() => {
                              submitBlankAnswer(draftVal);
                              setBlankInputMap((prev) => ({ ...prev, [item.id]: "" }));
                            }}
                            className="flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[var(--accent-ink)] text-xs font-semibold text-white disabled:opacity-40"
                          >
                            <Send className="w-3.5 h-3.5" strokeWidth={1.75} />
                            <span>{tx("Nộp lên bảng", "Submit to Board")}</span>
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              onAskBoardElement(
                                item,
                                tx(
                                  `Cho em gợi ý từng bước để giải bài tập #${item.id} trên bảng nhé (chưa giải hết đáp án luôn)!`,
                                  `Give me a step-by-step hint for board exercise #${item.id} without revealing the full answer!`
                                )
                              )
                            }
                            className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-[var(--surface-elevated)] hover:bg-[var(--surface-subtle)] border border-[var(--border-hairline)] text-xs font-medium text-[var(--ink-primary)]"
                          >
                            <Lightbulb className="w-3.5 h-3.5 text-[var(--accent-ink)]" strokeWidth={1.75} />
                            <span>{tx("Gợi ý từng bước", "Step-by-Step Hint")}</span>
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                );
              }

              const isBridge = item.tone === "bridge";
              const isWarn = item.tone === "warning";
              const isCounterArg =
                item.tone === "counterargument" ||
                item.tone === "rebuttal" ||
                item.style === "counter_argument";
              const isCaseStudy = item.tone === "case_study" || item.style === "case";
              const isCitationNote = item.tone === "citation";
              return wrapSpineRow(
                <div
                  onClick={toggleCardSelection}
                  data-note-tone={item.tone || "default"}
                  className={`group p-3.5 rounded-2xl border cursor-pointer text-xs flex items-start gap-2.5 transition-all ${isWarn
                    ? "bg-rose-500/10 border-rose-500/35 text-rose-700"
                    : isCounterArg
                      ? "bg-amber-500/10 border-amber-500/40 text-amber-900"
                      : isCaseStudy || isCitationNote
                        ? "bg-[var(--accent-soft)]/50 border-[var(--accent-border)] text-[var(--ink-primary)]"
                        : isBridge
                          ? "bg-amber-500/10 border-amber-500/35 text-amber-800"
                          : isElevated
                            ? "bg-[var(--surface-elevated)] border-[var(--accent-ring)]/40 shadow-[var(--active-card-shadow)] text-[var(--ink-primary)]"
                            : "bg-transparent border-transparent hover:bg-[var(--surface-subtle)]/70 text-[var(--ink-primary)]"
                    }`}
                >
                  {isWarn ? (
                    <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" strokeWidth={1.75} />
                  ) : isCounterArg ? (
                    <Scale className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" strokeWidth={1.75} />
                  ) : isCitationNote ? (
                    <Quote className="w-4 h-4 text-[var(--accent-ink)] shrink-0 mt-0.5" strokeWidth={1.75} />
                  ) : (
                    <Lightbulb className="w-4 h-4 text-[var(--accent-ink)] shrink-0 mt-0.5" strokeWidth={1.75} />
                  )}
                  <div className="space-y-1 flex-1 min-w-0">
                    <div className="flex flex-wrap items-center justify-between gap-2 font-semibold text-[var(--ink-primary)]">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {item.source_kind === "student" && (
                          <span className="text-[11px] px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-ink)] font-semibold">
                            {tx("Nháp của em", "My Scratchpad")}
                          </span>
                        )}
                        {isCounterArg && (
                          <span className="text-[10.5px] px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-900 font-semibold">
                            {tx("Tình huống phản biện", "Counter-Argument Case")}
                          </span>
                        )}
                        {isCaseStudy && (
                          <span className="text-[10.5px] px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-ink)] font-semibold">
                            {tx("Tình huống thực tiễn", "Case Study")}
                          </span>
                        )}
                        {isCitationNote && (
                          <span className="text-[10.5px] px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-ink)] font-semibold">
                            {tx("Dẫn chứng học thuật", "Citation Evidence")}
                          </span>
                        )}
                        {item.title && <span>{item.title}</span>}
                      </div>
                      <div className="opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity flex items-center gap-1">
                        {pinBoardItemToProject && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              pinBoardItemToProject(item);
                            }}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--accent-soft)] transition-colors"
                            title={tx("Ghim vào Khay Nguyên liệu Project", "Pin to Project Building Blocks")}
                          >
                            <Pin className="w-3 h-3" strokeWidth={1.75} />
                            <span>{tx("Ghim Project", "Pin Project")}</span>
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={askCardInComposer}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium text-[var(--ink-secondary)] hover:text-[var(--accent-ink)] hover:bg-[var(--accent-soft)] transition-colors"
                        >
                          <HelpCircle className="w-3 h-3" strokeWidth={1.75} />
                          <span>{tx("Hỏi", "Ask")}</span>
                        </button>
                        {item.source_kind === "student" && onDeleteStudentScratchItem && (
                          <button
                            type="button"
                            aria-label={`${tx("Xóa dòng nháp", "Delete line")} ${item.id}`}
                            title={tx("Xóa dòng nháp này", "Delete this scratchpad line")}
                            onClick={(e) => {
                              e.stopPropagation();
                              onDeleteStudentScratchItem(currentViewSheetId, item.id);
                            }}
                            className="p-1 rounded-full text-[var(--ink-secondary)] hover:text-rose-600 hover:bg-rose-500/10 transition-colors"
                          >
                            <Trash2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                          </button>
                        )}
                      </div>
                    </div>
                    <div className="leading-relaxed text-[var(--ink-secondary)]">
                      <FormattedContent content={item.text || item.label || item.narration || ""} />
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Centered Floating Guided Stepper Media Pill (only during active playback or unrevealed steps) */}
      {stepperState &&
        (stepperState.isActive || stepperState.hasUnrevealedSteps) &&
        Boolean(activeSheet && (activeSheet.items.length > 0 || stepperState.isActive)) && (
          <div className="pointer-events-none sticky bottom-3 z-30 flex justify-center px-4 pb-1 shrink-0">
            <div className="pointer-events-auto inline-flex items-center gap-1.5 rounded-full px-2.5 py-1.5 backdrop-blur-md bg-[var(--surface-elevated)]/92 border border-[var(--border-hairline)] shadow-popover">
              {onToggleAutoPlay && (
                <button
                  id="stepper-autoplay-toggle-btn"
                  type="button"
                  onClick={onToggleAutoPlay}
                  title={
                    stepperState.autoPlay
                      ? tx("Đang tự động chạy từng bước (bấm để chuyển sang Thủ công)", "Auto-playing steps (click for Manual pace)")
                      : tx("Chế độ Thủ công theo nhịp đọc (bấm để bật Tự động)", "Manual reader-paced mode (click for Auto-Play)")
                  }
                  className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[11px] font-semibold transition-colors ${
                    stepperState.autoPlay
                      ? "bg-[var(--accent-ink)] text-white"
                      : "bg-[var(--surface-subtle)] text-[var(--ink-primary)] hover:bg-[var(--accent-soft)] hover:text-[var(--accent-ink)]"
                  }`}
                >
                  {stepperState.autoPlay ? (
                    <>
                      <Play className="w-3 h-3" strokeWidth={2} />
                      <span>{tx("Tự chạy: Bật", "Auto: On")}</span>
                    </>
                  ) : (
                    <>
                      <Pause className="w-3 h-3" strokeWidth={2} />
                      <span>{tx("Thủ công", "Manual")}</span>
                    </>
                  )}
                </button>
              )}

              {stepperState.autoPlay && onToggleStepperPlay && (
                <button
                  type="button"
                  onClick={onToggleStepperPlay}
                  title={
                    stepperState.isPlaying
                      ? tx("Tạm dừng nhịp bảng (Phím Space)", "Pause board flow (Space)")
                      : tx("Tiếp tục giảng trên bảng (Phím Space)", "Resume board flow (Space)")
                  }
                  className="p-1.5 rounded-full hover:bg-[var(--surface-subtle)] text-[var(--ink-primary)] transition-colors"
                >
                  {stepperState.isPlaying ? (
                    <Pause className="w-3 h-3" strokeWidth={2} />
                  ) : (
                    <Play className="w-3 h-3" strokeWidth={2} />
                  )}
                </button>
              )}

              {onStepPrev && (
                <button
                  type="button"
                  onClick={onStepPrev}
                  disabled={stepperState.currentStepIndex <= 1}
                  title={tx("Lùi lại bước trước (←)", "Previous board step (←)")}
                  className="p-1.5 rounded-full hover:bg-[var(--surface-subtle)] text-[var(--ink-primary)] disabled:opacity-35 transition-colors"
                >
                  <ChevronLeft className="w-3.5 h-3.5" strokeWidth={1.75} />
                </button>
              )}

              {stepperState.totalSteps > 0 && (
                <span className="px-1.5 text-[11px] font-mono tabular-nums text-[var(--ink-secondary)]">
                  {stepperState.currentStepIndex}/{stepperState.totalSteps}
                </span>
              )}

              {(onStepNext || onAdvanceGate) && (
                <button
                  type="button"
                  onClick={
                    stepperState.gateKind !== "none" && onAdvanceGate ? onAdvanceGate : onStepNext
                  }
                  disabled={!stepperState.hasUnrevealedSteps && stepperState.gateKind === "none"}
                  title={tx("Bước kế tiếp (→)", "Next board step (→)")}
                  className="p-1.5 rounded-full hover:bg-[var(--surface-subtle)] text-[var(--ink-primary)] disabled:opacity-35 transition-colors"
                >
                  <ChevronRight className="w-3.5 h-3.5" strokeWidth={1.75} />
                </button>
              )}

              {onSetStepperSpeed && (
                <button
                  type="button"
                  onClick={() => onSetStepperSpeed(stepperState.speed === 1 ? 1.5 : 1)}
                  className="px-2 py-0.5 rounded-full hover:bg-[var(--surface-subtle)] text-[11px] font-mono tabular-nums font-semibold text-[var(--accent-ink)] transition-colors"
                  title={tx("Đổi tốc độ trình diễn", "Toggle pacing speed")}
                >
                  {stepperState.speed}x
                </button>
              )}

              {onShowAllSteps && stepperState.hasUnrevealedSteps && (
                <button
                  type="button"
                  onClick={onShowAllSteps}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-[var(--accent-soft)] hover:bg-[var(--accent-ink)] text-[11px] font-semibold text-[var(--accent-ink)] hover:text-white transition-colors"
                >
                  <SkipForward className="w-3 h-3" strokeWidth={1.75} />
                  <span>{tx("Hiện hết", "Show All")}</span>
                </button>
              )}
            </div>
          </div>
        )}
    </div>
  );
};
