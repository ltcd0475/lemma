import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowDown,
  BookOpen,
  Camera,
  CheckCircle2,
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
  PenTool,
  Play,
  Plus,
  Scissors,
  Send,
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
  BoardStateData,
  GraphNodeItem,
  SectionDetail,
  VisualActionPayload,
  VisualFigure,
} from "../../types";
import { FormattedContent } from "../common/FormattedContent";
import { KatexMath } from "../common/KatexMath";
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
  onJumpToSource?: (opts: { section?: string; pageNumber?: number }) => void;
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
  onAskFigureInk?: (annotatedImageB64: string, figureId: string) => void;
  onJumpToSource?: (opts: { section?: string; pageNumber?: number }) => void;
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
  onAskFigureInk,
  onJumpToSource,
}) => {
  const { tx } = useI18n();
  const uid = useId().replace(/:/g, "_");
  const maskId = `pin_mask_${uid}`;
  const arrowId = `pin_arrow_${uid}`;

  const [figDrawMode, setFigDrawMode] = useState(false);
  const [figPenColor, setFigPenColor] = useState("#1D4ED8");
  const [figHasInk, setFigHasInk] = useState(false);
  const [previewVis, setPreviewVis] = useState<VisualActionPayload | null>(null);
  const [customQ, setCustomQ] = useState("");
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
      className={`p-4 rounded-2xl border space-y-3 transition-all ${
        isSocraticTarget
          ? "bg-[#EFF6FF]/60 border-[#2563EB] ring-2 ring-[#2563EB]/20"
          : isSelected
            ? "bg-white border-[#2563EB] ring-2 ring-[#2563EB]/15"
            : "bg-white border-[#CBD5E1]"
      }`}
    >
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span
            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-semibold border ${
              isStudentCrop
                ? "bg-[#0B0D12] border-[#0B0D12] text-white"
                : "bg-[#EFF6FF] border-[#BFDBFE] text-[#1D4ED8]"
            }`}
          >
            {isStudentCrop ? (
              <Scissors className="w-3 h-3" strokeWidth={1.75} />
            ) : (
              <ImageIcon className="w-3 h-3" strokeWidth={1.75} />
            )}
            <span>{isStudentCrop ? tx("Vùng PDF em cắt", "Your PDF Crop") : tx("Hình minh họa", "Figure")}</span>
          </span>
          <h5 className="text-xs font-bold text-[#0B0D12] truncate">
            {item.title || matchedFig?.title || tx("Hình minh họa", "Figure")}
          </h5>
        </div>

        <div className="flex items-center gap-1.5">
          {(pageNum || item.section_ref) && onJumpToSource && (
            <button
              type="button"
              onClick={() =>
                onJumpToSource({ section: item.section_ref || undefined, pageNumber: pageNum })
              }
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] border border-[#BFDBFE] text-[11px] font-medium text-[#1D4ED8] hover:text-white transition-colors"
            >
              <BookOpen className="w-3 h-3" strokeWidth={1.75} />
              <span>{pageNum ? `${tx("Tr.", "p.")}${pageNum}` : tx("Xem sách", "Open Book")}</span>
              <ExternalLink className="w-2.5 h-2.5" strokeWidth={1.75} />
            </button>
          )}
          {resolvedUrl && onAskFigureInk && (
            <button
              type="button"
              onClick={() => setFigDrawMode((v) => !v)}
              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-[11px] font-medium border transition-colors ${
                figDrawMode
                  ? "bg-[#0B0D12] border-[#0B0D12] text-white"
                  : "bg-[#F8FAFC] border-[#E2E7F0] text-[#4B5565] hover:text-[#0B0D12]"
              }`}
            >
              <PenTool className="w-3 h-3" strokeWidth={1.75} />
              <span>{figDrawMode ? tx("Tắt bút", "Pen Off") : tx("Khoanh hình", "Draw Ink")}</span>
            </button>
          )}
          <button
            type="button"
            onClick={onToggleSelect}
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-[#F8FAFC] hover:bg-[#EFF6FF] border border-[#E2E7F0] hover:border-[#93C5FD] text-[11px] font-medium text-[#4B5565] hover:text-[#1D4ED8]"
          >
            <HelpCircle className="w-3 h-3" strokeWidth={1.75} />
            <span>{tx("Hỏi tiếp", "Ask More")}</span>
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
                className={`w-4 h-4 rounded-full border border-white ${
                  figPenColor === c ? "ring-2 ring-[#2563EB] scale-110" : ""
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

      {/* Stage image + SVG spotlight/arrow/compare overlay */}
      {resolvedUrl ? (
        <div
          ref={stageRef}
          onClick={handleStageClick}
          className={`relative w-full rounded-lg bg-[#F8FAFC] ${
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
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-semibold text-[#697586]">{tx("Vùng trên hình:", "Figure regions:")}</span>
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
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#F8FAFC] hover:bg-[#EFF6FF] border border-[#E2E7F0] hover:border-[#93C5FD] text-[11px] text-[#0B0D12] hover:text-[#1D4ED8] transition-colors"
            >
              <Target className="w-3 h-3 text-[#1D4ED8]" strokeWidth={1.75} />
              <span>{hs.label}</span>
            </button>
          ))}
          {previewVis && (
            <button
              type="button"
              onClick={() => setPreviewVis(null)}
              className="px-2 py-0.5 rounded-md bg-[#F1F5F9] hover:bg-[#E2E7F0] text-[11px] text-[#4B5565] font-medium"
            >
              {tx("Theo điểm nhấn của Thầy", "Follow Tutor highlight")}
            </button>
          )}
        </div>
      )}

      {isSelected && (
        <div
          onClick={(e) => e.stopPropagation()}
          className="pt-2.5 border-t border-[#E2E7F0] flex flex-wrap items-center gap-2"
        >
          <input
            type="text"
            value={customQ}
            onChange={(e) => setCustomQ(e.target.value)}
            placeholder={tx(`Hỏi thêm ngay dưới hình ${item.id}...`, `Ask a follow-up under figure ${item.id}...`)}
            className="flex-1 min-w-[200px] bg-[#F8FAFC] border border-[#CBD5E1] rounded-xl px-3 py-1.5 text-xs text-[#0B0D12] placeholder-[#697586] focus:outline-none focus:bg-white focus:border-[#2563EB]"
          />
          <button
            type="button"
            onClick={() => {
              onAskBoardElement(item, customQ.trim() || undefined);
              setCustomQ("");
            }}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#1D4ED8] hover:bg-[#1E40AF] text-xs font-semibold text-white transition-colors"
          >
            <HelpCircle className="w-3.5 h-3.5" strokeWidth={1.75} />
            <span>{tx("Viết giải thích dưới hình", "Explain below figure")}</span>
          </button>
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
}) => {
  const { lang, tx, resolveConceptLabel } = useI18n();
  const [sheetSelection, setSheetSelection] = useState<{
    chosenId: string;
    forActiveId: string;
  } | null>(null);
  const [selectedItemId, setSelectedItemId] = useState<string>("");
  const [customElementQ, setCustomElementQ] = useState<string>("");
  const [blankInputMap, setBlankInputMap] = useState<Record<string, string>>({});
  const [focusedBlankId, setFocusedBlankId] = useState<string>("");
  const [scratchDraft, setScratchDraft] = useState<string>("");
  const [drawingMode, setDrawingMode] = useState<boolean>(false);
  const [inkTool, setInkTool] = useState<"pen" | "eraser">("pen");
  const [penColor, setPenColor] = useState<string>("#1D4ED8");
  const [inkSheets, setInkSheets] = useState<Record<string, boolean>>({});
  const [inkRevision, setInkRevision] = useState<number>(0);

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

  const sheets = boardState.sheets || [];
  const activeSheetId = boardState.active_sheet_id || sheets[0]?.sheet_id || "sheet_1";
  const effectiveSheetId =
    sheetSelection && sheetSelection.forActiveId === activeSheetId
      ? sheetSelection.chosenId
      : activeSheetId;
  const activeSheet =
    sheets.find((s) => s.sheet_id === effectiveSheetId) ||
    sheets.find((s) => s.sheet_id === activeSheetId) ||
    sheets[0];

  const currentViewSheetId = activeSheet?.sheet_id || "sheet_1";
  const isCurrentStudentSheet = Boolean(
    activeSheet?.sheet_kind === "student" || currentViewSheetId.startsWith("stu_sheet_")
  );
  const hasInkOnActiveSheet = Boolean(inkSheets[currentViewSheetId]);

  useEffect(() => {
    if (!activeBoardItemId) return;
    const node = itemRefs.current[activeBoardItemId];
    if (node && typeof node.scrollIntoView === "function") {
      node.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [activeBoardItemId, activeSheet?.items?.length]);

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
    setInkSheets((prev) => ({ ...prev, [currentViewSheetId]: false }));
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

  return (
    <div className="flex flex-col h-full bg-white">
      {/* Top Whiteboard Sheet Bar + Student Scratchpad CTA + Ink Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 border-b border-[#E2E7F0] bg-[#F8FAFC]">
        <div className="flex flex-wrap items-center gap-1.5">
          {sheets.map((sheet, idx) => {
            const isActive = sheet.sheet_id === activeSheet?.sheet_id;
            const isSideSheet =
              sheet.sheet_kind === "side" ||
              sheet.sheet_id.startsWith("sheet_side_") ||
              sheet.title.startsWith("Nháp phụ:") ||
              sheet.title.startsWith("Side:");
            const isStuSheet =
              sheet.sheet_kind === "student" || sheet.sheet_id.startsWith("stu_sheet_");
            const displaySheetTitle = isStuSheet
              ? lang === "en"
                ? sheet.title.replace(/^Nháp của em/, "My Scratchpad")
                : sheet.title.replace(/^My Scratchpad/, "Nháp của em")
              : isSideSheet
                ? lang === "en"
                  ? sheet.title.replace(/^Nháp phụ:/, "Side:")
                  : sheet.title.replace(/^Side:/, "Nháp phụ:")
                : sheet.title === "Tờ nháp 1" || sheet.title === "Sheet 1" || !sheet.title
                  ? `${tx("Tờ", "Sheet")} ${idx + 1}`
                  : `${tx("Tờ", "Sheet")} ${idx + 1}: ${sheet.title}`;
            return (
              <div
                key={sheet.sheet_id}
                className={`inline-flex items-center rounded-lg text-[11px] font-medium transition-all border overflow-hidden ${
                  isActive
                    ? isStuSheet
                      ? "bg-[#1D4ED8] border-[#1D4ED8] text-white font-semibold"
                      : isSideSheet
                        ? "bg-[#1D4ED8] border-[#1D4ED8] text-white font-semibold"
                        : "bg-[#0B0D12] border-[#0B0D12] text-white font-semibold"
                    : isStuSheet
                      ? "bg-[#EFF6FF] border-[#93C5FD] text-[#1D4ED8] hover:border-[#1D4ED8]"
                      : isSideSheet
                        ? "bg-[#EFF6FF] border-[#93C5FD] text-[#1D4ED8] hover:border-[#1D4ED8]"
                        : "bg-white border-[#E2E7F0] text-[#4B5565] hover:text-[#0B0D12] hover:border-[#CBD5E1]"
                }`}
              >
                <button
                  type="button"
                  onClick={() =>
                    setSheetSelection({ chosenId: sheet.sheet_id, forActiveId: activeSheetId })
                  }
                  className="inline-flex items-center gap-1 px-2.5 py-1 whitespace-nowrap"
                >
                  {isStuSheet ? (
                    <Edit3 className="w-3 h-3 shrink-0" strokeWidth={1.75} />
                  ) : isSideSheet ? (
                    <GitBranch className="w-3 h-3 shrink-0" strokeWidth={1.75} />
                  ) : null}
                  <span>{displaySheetTitle}</span>
                </button>
                {isStuSheet && sheets.length > 1 && onDeleteStudentSheet && (
                  <button
                    type="button"
                    aria-label={`${tx("Xóa", "Delete")} ${displaySheetTitle}`}
                    title={`${tx("Xóa", "Delete")} ${displaySheetTitle}`}
                    onClick={() => {
                      delete sheetInkMapRef.current[sheet.sheet_id];
                      onDeleteStudentSheet(sheet.sheet_id);
                    }}
                    className={`pr-1.5 pl-0.5 py-1 transition-colors ${
                      isActive ? "text-white/80 hover:text-white" : "text-[#1D4ED8] hover:text-[#BE123C]"
                    }`}
                  >
                    <X className="w-3 h-3" strokeWidth={2} />
                  </button>
                )}
              </div>
            );
          })}
          {onCreateStudentSheet && (
            <button
              id="create-student-sheet-btn"
              type="button"
              onClick={() => {
                setSheetSelection(null);
                onCreateStudentSheet();
              }}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white hover:bg-[#EFF6FF] border border-dashed border-[#93C5FD] text-[11px] font-semibold text-[#1D4ED8] whitespace-nowrap transition-colors"
              title={tx("Mở tờ nháp riêng cho em tự gõ công thức và vẽ bút tay", "Open a personal scratchpad to type formulas and sketch")}
            >
              <Plus className="w-3.5 h-3.5" strokeWidth={2} />
              <span>{tx("Nháp của em", "My Scratchpad")}</span>
            </button>
          )}
          {isStreaming && (
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-[#EFF6FF] text-[11px] font-medium text-[#1D4ED8]">
              <span className="w-1.5 h-1.5 rounded-full bg-[#1D4ED8] animate-ping" />
              {tx("Đang viết...", "Writing...")}
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            id="toggle-pen-mode-btn"
            type="button"
            onClick={() => {
              setDrawingMode((v) => !v);
              setInkTool("pen");
            }}
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium border whitespace-nowrap transition-colors ${
              drawingMode
                ? "bg-[#0B0D12] border-[#0B0D12] text-white"
                : "bg-white border-[#CBD5E1] text-[#0B0D12] hover:bg-[#F5F7FA]"
            }`}
          >
            <PenTool className="w-3.5 h-3.5" strokeWidth={1.75} />
            <span>{drawingMode ? tx("Xong nét vẽ", "Done Ink") : tx("Bút viết", "Pen")}</span>
          </button>

          {drawingMode && (
            <>
              {["#1D4ED8", "#0B0D12", "#DC2626"].map((col) => (
                <button
                  key={col}
                  type="button"
                  onClick={() => {
                    setPenColor(col);
                    setInkTool("pen");
                  }}
                  style={{ backgroundColor: col }}
                  aria-label={`${tx("Chọn màu bút", "Pen color")} ${col}`}
                  className={`w-4 h-4 rounded-full border border-white ${
                    inkTool === "pen" && penColor === col ? "ring-2 ring-[#2563EB] scale-110" : ""
                  }`}
                />
              ))}
              <button
                type="button"
                onClick={() => setInkTool((t) => (t === "eraser" ? "pen" : "eraser"))}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg border text-[11px] font-medium ${
                  inkTool === "eraser"
                    ? "bg-[#EFF6FF] border-[#2563EB] text-[#1D4ED8]"
                    : "bg-white border-[#E2E7F0] text-[#4B5565] hover:text-[#0B0D12]"
                }`}
                title={tx("Tẩy từng nét bút trên bảng", "Erase individual strokes on board")}
              >
                <Eraser className="w-3.5 h-3.5" strokeWidth={1.75} />
                <span>{tx("Tẩy nét", "Eraser")}</span>
              </button>
              <button
                type="button"
                onClick={clearInk}
                className="px-2 py-1 rounded-lg bg-white border border-[#E2E7F0] text-[11px] text-[#4B5565] hover:text-[#BE123C]"
                title={tx("Xóa sạch toàn bộ nét viết trên tờ này", "Clear all ink strokes on this sheet")}
              >
                {tx("Xóa hết", "Clear Ink")}
              </button>
              <button
                type="button"
                disabled={!hasInkOnActiveSheet}
                onClick={handleSendInk}
                className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#1D4ED8] hover:bg-[#1E40AF] text-[11px] font-semibold text-white whitespace-nowrap disabled:opacity-35"
              >
                <Camera className="w-3.5 h-3.5" strokeWidth={1.75} />
                <span>{tx("Hỏi chỗ vừa khoanh", "Ask Circled Work")}</span>
              </button>
            </>
          )}
        </div>
      </div>

      {/* Student Personal Scratchpad Composer Strip */}
      {isCurrentStudentSheet && onAddStudentScratchItem && (
        <div className="px-3.5 py-2 border-b border-[#E2E7F0] bg-[#FAFBFD] flex flex-wrap items-center gap-2">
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
            className="flex-1 min-w-[220px] bg-white border border-[#CBD5E1] rounded-xl px-3 py-1.5 text-xs text-[#0B0D12] placeholder-[#525E70] focus:outline-none focus:border-[#2563EB]"
          />
          <button
            id="add-student-scratch-btn"
            type="button"
            disabled={!scratchDraft.trim()}
            onClick={() => {
              onAddStudentScratchItem(scratchDraft);
              setScratchDraft("");
            }}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[#0B0D12] hover:bg-[#1E293B] text-xs font-semibold text-white whitespace-nowrap disabled:opacity-40"
          >
            <Plus className="w-3.5 h-3.5" strokeWidth={2} />
            <span>{tx("Thêm dòng nháp", "Add Line")}</span>
          </button>
          {onCheckStudentSheet && (
            <button
              id="check-student-sheet-btn"
              type="button"
              disabled={(activeSheet?.items?.length || 0) === 0 && !hasInkOnActiveSheet}
              onClick={() => onCheckStudentSheet(exportCompositedBoardPng())}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#1D4ED8] hover:bg-[#1E40AF] text-xs font-semibold text-white whitespace-nowrap disabled:opacity-40"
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
                "Gia sư tự quan sát im lặng sau 10 giây ngừng tay trên tờ nháp (đúng tích xanh êm, sai mới gợi ý nhẹ)",
                "Tutor silently reviews after 10s of inactivity (green check if correct, gentle hint if off track)"
              )}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border text-xs font-medium whitespace-nowrap transition-colors ${
                ambientCopilotEnabled
                  ? "bg-[#EFF6FF] border-[#93C5FD] text-[#1D4ED8]"
                  : "bg-white border-[#CBD5E1] text-[#4B5565] hover:text-[#0B0D12]"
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

      {/* Architectural Dot-Matrix Whiteboard Workspace (Ink layer always mounted so drawings stay visible) */}
      <div
        className="relative flex-1 overflow-y-auto p-5 bg-white"
        style={{
          backgroundColor: "#FFFFFF",
          backgroundImage:
            isCurrentStudentSheet || (activeSheet && activeSheet.items.length > 0) || hasInkOnActiveSheet
              ? "radial-gradient(#CBD5E1 1px, #FFFFFF 1px)"
              : undefined,
          backgroundSize: "20px 20px",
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
            ctx.strokeStyle = penColor;
            ctx.lineWidth = inkTool === "eraser" ? 20 : 3.5;
            ctx.lineCap = "round";
            ctx.lineJoin = "round";
            isDrawingRef.current = true;
            if (inkTool !== "eraser") {
              setInkSheets((prev) => ({ ...prev, [currentViewSheetId]: true }));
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
              <div className="h-full min-h-[280px] flex flex-col items-center justify-center text-center p-6 space-y-2.5 bg-white/80">
                <div className="inline-flex items-center justify-center gap-2 px-3 py-1">
                  <Edit3 className="w-5 h-5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
                  <h4 className="text-lg font-bold text-[#0B0D12] tracking-[-0.015em]">
                    {tx("Tờ nháp cá nhân của em", "Your Personal Scratchpad")}
                  </h4>
                </div>
                <p className="text-xs text-[#4B5565] max-w-md leading-relaxed">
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
                <div className="w-full max-w-2xl space-y-5 text-center">
                  <div className="space-y-2">
                    {currentSectionDetail?.start_page != null && (
                      <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-[#EFF6FF] text-[11px] font-medium text-[#1D4ED8] tabular-nums">
                        <BookOpen className="w-3 h-3" strokeWidth={1.75} />
                        <span>{tx("Trang", "Page")} {currentSectionDetail.start_page}</span>
                      </span>
                    )}
                    <h4 className="text-xl font-bold text-[#0B0D12] tracking-[-0.02em]">
                      {secTitle}
                    </h4>
                    <p className="text-sm text-[#4B5565] max-w-xl mx-auto leading-relaxed">
                      {(lang === "en" && hookQuestion && isEnQuery(hookQuestion)) ||
                      (lang === "vi" && hookQuestion && !isEnQuery(hookQuestion))
                        ? hookQuestion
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
                          className="px-2.5 py-0.5 rounded-full bg-[#F8FAFC] text-[11px] font-medium text-[#334155]"
                        >
                          {lbl}
                        </span>
                      ))}
                    </div>
                  )}

                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-left pt-1">
                    <button
                      type="button"
                      onClick={() => onSpawnBoardSimulation?.()}
                      disabled={!onSpawnBoardSimulation}
                      className="group p-4 rounded-2xl bg-white hover:bg-[#EFF6FF]/60 border border-[#E2E7F0] hover:border-[#93C5FD] transition-all space-y-1.5 disabled:opacity-45"
                    >
                      <div className="inline-flex items-center gap-1.5 text-xs font-bold text-[#0B0D12] group-hover:text-[#1D4ED8]">
                        <FlaskConical className="w-4 h-4 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
                        <span>{tx("Chạm Mô phỏng trước", "Explore Simulation First")}</span>
                      </div>
                      <p className="text-[11px] text-[#4B5565] leading-relaxed">
                        {tx("Kéo thanh trượt để thấy trực giác hình học trước khi học công thức.", "Adjust interactive sliders to build geometric intuition before formulas.")}
                      </p>
                    </button>

                    <button
                      type="button"
                      onClick={() => onStartLesson?.()}
                      disabled={!onStartLesson}
                      className="group p-4 rounded-2xl bg-[#1D4ED8] hover:bg-[#1E40AF] border border-[#1D4ED8] text-white transition-all space-y-1.5 disabled:opacity-45"
                    >
                      <div className="inline-flex items-center gap-1.5 text-xs font-bold">
                        <Play className="w-4 h-4 shrink-0" strokeWidth={2} />
                        <span>{tx("Nghe Thầy giảng từng bước", "Step-by-Step Lesson")}</span>
                      </div>
                      <p className="text-[11px] text-white/85 leading-relaxed">
                        {tx("Dẫn dắt từng dòng biến đổi kết hợp giọng giảng trên bảng.", "Walk through derivations step by step with live chalkboard annotations.")}
                      </p>
                    </button>

                    <button
                      type="button"
                      onClick={() => {
                        setSheetSelection(null);
                        onCreateStudentSheet?.();
                      }}
                      disabled={!onCreateStudentSheet}
                      className="group p-4 rounded-2xl bg-white hover:bg-[#F8FAFC] border border-[#E2E7F0] hover:border-[#0B0D12] transition-all space-y-1.5 disabled:opacity-45"
                    >
                      <div className="inline-flex items-center gap-1.5 text-xs font-bold text-[#0B0D12]">
                        <Edit3 className="w-4 h-4 text-[#0B0D12] shrink-0" strokeWidth={1.75} />
                        <span>{tx("Tự nháp giải thử", "Try on Scratchpad")}</span>
                      </div>
                      <p className="text-[11px] text-[#4B5565] leading-relaxed">
                        {tx("Tự gõ biểu thức hoặc viết bút tay để Thầy chấm ngay trên nháp.", "Write formulas or ink sketches for instant feedback from the Tutor.")}
                      </p>
                    </button>
                  </div>
                </div>
              </div>
            );
          })()
        ) : (
          <div className="space-y-3.5 max-w-3xl mx-auto">
            {blocks.map((block, bIdx) => {
              if (block.kind === "flowchart") {
                return (
                  <div
                    key={block.id}
                    className="p-4 rounded-2xl bg-[#F8FAFC] border border-[#E2E7F0] space-y-3"
                  >
                    <div className="flex items-center gap-2 text-[11px] font-mono uppercase tracking-wider text-[#1D4ED8] font-semibold">
                      <GitBranch className="w-3.5 h-3.5" strokeWidth={1.75} />
                      <span>{tx("Sơ đồ khái niệm & Liên kết Neo4j", "Concept Map & Graph Links")}</span>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
                      {block.nodes.map((node) => {
                        const gn = matchGraphStatus(node, graphNodes);
                        const isSelected = selectedItemId === node.id;
                        const statusStyle = gn?.has_misconception
                          ? "bg-[#FFF1F2] border-[#FECDD3] text-[#BE123C]"
                          : gn?.is_paused_target
                            ? "bg-[#EFF6FF] border-[#2563EB] text-[#1E3A8A]"
                            : gn?.learned
                              ? "bg-[#F0FDF4] border-[#BBF7D0] text-[#15803D]"
                              : "bg-white border-[#E2E7F0] text-[#0B0D12]";
                        return (
                          <button
                            key={node.id}
                            type="button"
                            onClick={() =>
                              setSelectedItemId(isSelected ? "" : node.id)
                            }
                            className={`text-left p-3 rounded-xl border transition-all ${statusStyle} ${
                              isSelected ? "ring-2 ring-[#2563EB]" : "hover:border-[#93C5FD]"
                            }`}
                          >
                            <div className="flex items-center justify-between gap-2 mb-1">
                              <span className="text-[11px] font-mono text-[#697586]">
                                #{node.id}
                              </span>
                              {gn?.has_misconception && (
                                <span className="text-[11px] px-1.5 py-0.5 rounded bg-white text-[#BE123C] font-semibold">
                                  {tx("Cần ôn lại", "Needs Review")}
                                </span>
                              )}
                              {gn?.learned && !gn.has_misconception && (
                                <span className="text-[11px] px-1.5 py-0.5 rounded bg-white text-[#15803D] font-semibold">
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
                      <div className="flex flex-wrap gap-2 pt-2 border-t border-[#E2E7F0]">
                        {block.edges.map((ed) => (
                          <div
                            key={ed.id}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white border border-[#E2E7F0] text-[11px] text-[#0B0D12]"
                          >
                            <span className="font-mono font-medium">{ed.from_id}</span>
                            <ChevronRight className="w-3.5 h-3.5 text-[#1D4ED8]" strokeWidth={1.75} />
                            <span className="font-mono font-medium">{ed.to_id}</span>
                            {ed.label && (
                              <span className="text-[#1D4ED8] italic">({ed.label})</span>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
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
              const emphAnn = (item.annotations || []).find((a) => a.op === "emphasize");
              const isEmerald = emphAnn?.color === "emerald" || item.filled_correct;
              const toggleCardSelection = () => {
                const nextId = isSelected ? "" : item.id;
                setSelectedItemId(nextId);
                onSelectBoardItem?.(nextId || item.id);
              };

              if (item.op === "pin_simulation" && item.simulation) {
                const simData = item.simulation;
                return (
                  <div
                    key={item.id}
                    ref={(el) => {
                      itemRefs.current[item.id] = el;
                    }}
                    className={`group p-4 rounded-2xl border bg-white space-y-2.5 transition-all ${
                      isActiveStep || isSelected
                        ? "border-[#2563EB] ring-2 ring-[#2563EB]/15"
                        : "border-[#E2E7F0] hover:border-[#93C5FD]"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        {item.step_no && (
                          <span className="inline-flex items-center px-2 py-0.5 rounded-md bg-[#0B0D12] text-[11px] font-mono font-semibold text-white tabular-nums">
                            {tx("Bước", "Step")} {item.step_no}
                          </span>
                        )}
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#EFF6FF] text-[11px] font-semibold text-[#1D4ED8]">
                          <FlaskConical className="w-3 h-3" strokeWidth={1.75} />
                          <span>{tx("Mô phỏng tương tác", "Interactive Simulation")}</span>
                        </span>
                      </div>
                      {item.narration && onSpeakStep && (
                        <button
                          type="button"
                          onClick={() => onSpeakStep(item)}
                          title={tx("Nghe Thầy giải thích mô phỏng", "Listen to Tutor explanation")}
                          className="opacity-70 group-hover:opacity-100 p-1 rounded-lg text-[#4B5565] hover:text-[#1D4ED8] hover:bg-[#EFF6FF] transition-all"
                        >
                          <Volume2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                        </button>
                      )}
                    </div>

                    <React.Suspense
                      fallback={
                        <div className="p-6 text-center text-xs text-[#4B5565]">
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
                        onGenerateSimulation={() =>
                          onSpawnBoardSimulation?.(item.title || simData.title, item.id)
                        }
                        onSimulationChange={onSimulationChange || (() => {})}
                        onRecordObservation={
                          onRecordLabObservation
                            ? (simTitle, vals) => onRecordLabObservation(simTitle, vals, item.id)
                            : undefined
                        }
                      />
                    </React.Suspense>

                    {item.narration && (
                      <div className="pt-2 border-t border-[#F1F5F9] text-xs text-[#334155] leading-relaxed">
                        <FormattedContent content={item.narration} />
                      </div>
                    )}
                  </div>
                );
              }

              if (item.op === "pin_figure") {
                return (
                  <div
                    key={item.id}
                    ref={(el) => {
                      itemRefs.current[item.id] = el;
                    }}
                  >
                    <PinnedFigureCard
                      item={item}
                      figures={figures}
                      isSelected={isSelected || isActiveStep}
                      socraticTargetFigureId={socraticTargetFigureId}
                      selectedSocraticBox={selectedSocraticBox}
                      onSelectSocraticBox={onSelectSocraticBox}
                      onToggleSelect={toggleCardSelection}
                      onAskBoardElement={onAskBoardElement}
                      onAskFigureInk={onAskFigureInk}
                      onJumpToSource={onJumpToSource}
                    />
                  </div>
                );
              }

              if (item.op === "pin_excerpt") {
                const isStudentPin = item.source_kind === "student";
                const locText = [
                  item.page_number ? `${tx("Trang", "Page")} ${item.page_number}` : "",
                  item.section_ref || "",
                ]
                  .filter(Boolean)
                  .join(" · ");
                return (
                  <div
                    key={item.id}
                    ref={(el) => {
                      itemRefs.current[item.id] = el;
                    }}
                    onClick={toggleCardSelection}
                    className={`p-4 rounded-2xl border cursor-pointer transition-all space-y-2.5 ${
                      isActiveStep || isSelected
                        ? "bg-white border-[#2563EB] ring-2 ring-[#2563EB]/15"
                        : "bg-white border-[#CBD5E1] hover:border-[#2563EB]"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        {item.step_no && (
                          <span className="inline-flex items-center px-2 py-0.5 rounded-md bg-[#F1F5F9] text-[11px] font-mono font-semibold text-[#0B0D12] tabular-nums">
                            {tx("Bước", "Step")} {item.step_no}
                          </span>
                        )}
                        <span
                          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-semibold ${
                            isStudentPin
                              ? "bg-[#0B0D12] text-white"
                              : "bg-[#EFF6FF] text-[#1D4ED8]"
                          }`}
                        >
                          <BookOpen className="w-3 h-3" strokeWidth={1.75} />
                          <span>{isStudentPin ? tx("Đoạn em ghim hỏi", "Your Pinned Excerpt") : tx("Trích giáo trình", "Textbook Excerpt")}</span>
                        </span>
                        {item.title && (
                          <span className="text-xs font-bold text-[#0B0D12] truncate">
                            {item.title}
                          </span>
                        )}
                      </div>
                      {(locText || onJumpToSource) && onJumpToSource && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onJumpToSource({
                              section: item.section_ref || undefined,
                              pageNumber: item.page_number ?? undefined,
                            });
                          }}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] text-[11px] font-medium text-[#1D4ED8] hover:text-white transition-colors"
                        >
                          <span>{locText || tx("Mở sách gốc", "Open Source")}</span>
                          <ExternalLink className="w-2.5 h-2.5" strokeWidth={1.75} />
                        </button>
                      )}
                    </div>

                    <div className="p-3 rounded-xl bg-[#F8FAFC] text-xs text-[#0B0D12]">
                      <FormattedContent content={item.markdown || item.text || ""} />
                    </div>

                    {item.narration && (
                      <div className="pt-2.5 border-t border-[#F1F5F9] text-xs text-[#334155] leading-relaxed">
                        <FormattedContent content={item.narration} />
                      </div>
                    )}

                    {isSelected && (
                      <div
                        onClick={(e) => e.stopPropagation()}
                        className="pt-2 border-t border-[#E2E7F0] flex flex-wrap items-center gap-2"
                      >
                        <input
                          type="text"
                          value={customElementQ}
                          onChange={(e) => setCustomElementQ(e.target.value)}
                          placeholder={tx(`Hỏi Thầy chi tiết hơn về đoạn ${item.id}...`, `Ask Tutor for details on excerpt ${item.id}...`)}
                          className="flex-1 min-w-[200px] bg-[#F8FAFC] border border-[#CBD5E1] rounded-xl px-3 py-1.5 text-xs text-[#0B0D12] placeholder-[#525E70] focus:outline-none focus:bg-white focus:border-[#2563EB]"
                        />
                        <button
                          type="button"
                          onClick={() => {
                            onAskBoardElement(item, customElementQ.trim() || undefined);
                            setCustomElementQ("");
                          }}
                          className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#1D4ED8] hover:bg-[#1E40AF] text-xs font-semibold text-white transition-colors"
                        >
                          <HelpCircle className="w-3.5 h-3.5" strokeWidth={1.75} />
                          <span>{tx("Giải thích ngay bên dưới", "Explain below")}</span>
                        </button>
                      </div>
                    )}
                  </div>
                );
              }

              if (item.op === "write_eq" || item.op === "transform_eq") {
                const narrationText = (item.narration || "").trim();
                const showStandaloneNote = Boolean(item.note && item.note.trim());
                return (
                  <div
                    key={item.id}
                    ref={(el) => {
                      itemRefs.current[item.id] = el;
                    }}
                    className="space-y-2"
                  >
                    {(showStepBridge || (bIdx === 0 && item.op === "transform_eq")) && (
                      <div className="flex items-center gap-2 pl-5 text-[11px] text-[#4B5565]">
                        <ArrowDown className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0" strokeWidth={2} />
                        <span className="font-medium">
                          {item.reason || item.note || tx("Bước tiếp theo", "Next step")}
                        </span>
                        {prevMathItem && onUnfoldStepBridge && (
                          <button
                            type="button"
                            onClick={() => onUnfoldStepBridge(prevMathItem, item)}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[#EFF6FF] hover:bg-[#1D4ED8] text-[11px] font-semibold text-[#1D4ED8] hover:text-white transition-colors"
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
                      className={`group relative p-4 rounded-2xl border cursor-pointer transition-all ${
                        item.struck_out
                          ? "bg-[#FFF1F2] border-[#FECDD3]"
                          : isEmerald
                            ? "bg-[#F0FDF4] border-[#86EFAC] ring-2 ring-[#15803D]/15"
                            : isActiveStep
                              ? "bg-white border-[#2563EB] ring-2 ring-[#2563EB]/20"
                              : emphAnn
                                ? "bg-[#EFF6FF]/55 border-[#2563EB]"
                                : isSelected
                                  ? "bg-white border-[#2563EB] ring-2 ring-[#2563EB]/20"
                                  : "bg-white border-[#E2E7F0] hover:border-[#93C5FD]"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {item.step_no && (
                            <span
                              className={`text-[11px] font-mono font-semibold px-2 py-0.5 rounded-md tabular-nums ${
                                isActiveStep
                                  ? "bg-[#1D4ED8] text-white"
                                  : "bg-[#0B0D12] text-white"
                              }`}
                            >
                              {tx("Bước", "Step")} {item.step_no}
                            </span>
                          )}
                          {item.source_kind === "student" && (
                            <span className="text-[11px] px-2 py-0.5 rounded-md bg-[#EFF6FF] text-[#1D4ED8] font-semibold">
                              {tx("Nháp của em", "My Scratchpad")}
                            </span>
                          )}
                          {showStandaloneNote && narrationText && (
                            <span className="text-[11px] font-medium text-[#4B5565]">
                              {item.note}
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-1.5">
                          {item.page_number != null && onJumpToSource && (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                onJumpToSource({
                                  section: item.section_ref || undefined,
                                  pageNumber: item.page_number ?? undefined,
                                });
                              }}
                              className="opacity-0 group-hover:opacity-100 inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#EFF6FF] text-[11px] font-medium text-[#1D4ED8] transition-opacity"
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
                              className="opacity-0 group-hover:opacity-100 p-1 rounded-md text-[#4B5565] hover:text-[#1D4ED8] hover:bg-[#EFF6FF] transition-all"
                            >
                              <Volume2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                            </button>
                          )}
                          {item.source_kind === "student" && onDeleteStudentScratchItem && (
                            <button
                              type="button"
                              aria-label={`${tx("Xóa dòng nháp", "Delete line")} ${item.id}`}
                              title={tx("Xóa dòng nháp này", "Delete this scratchpad line")}
                              onClick={(e) => {
                                e.stopPropagation();
                                onDeleteStudentScratchItem(currentViewSheetId, item.id);
                              }}
                              className="opacity-65 group-hover:opacity-100 p-1 rounded-md text-[#4B5565] hover:text-[#BE123C] hover:bg-[#FFF1F2] transition-all"
                            >
                              <Trash2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                            </button>
                          )}
                          {isActiveStep && (
                            <span className="inline-flex items-center gap-1.5 text-[11px] px-2.5 py-0.5 rounded-full bg-[#EFF6FF] text-[#1D4ED8] font-semibold">
                              {isStreaming && (
                                <span className="w-1.5 h-1.5 rounded-full bg-[#1D4ED8] animate-ping" />
                              )}
                              <span>{isStreaming ? tx("Đang giảng", "Teaching") : tx("Đang xem", "Active")}</span>
                            </span>
                          )}
                          {emphAnn?.label && (
                            <span
                              className={`inline-flex items-center gap-1 text-[11px] px-2.5 py-0.5 rounded-full font-semibold ${
                                isEmerald
                                  ? "bg-white text-[#15803D]"
                                  : "bg-[#1D4ED8] text-white"
                              }`}
                            >
                              <CircleDot className="w-3 h-3" strokeWidth={2} />
                              {emphAnn.label}
                            </span>
                          )}
                          {item.struck_out && (
                            <span className="text-[11px] px-2.5 py-0.5 rounded-full bg-white text-[#BE123C] font-semibold flex items-center gap-1">
                              <XCircle className="w-3 h-3" strokeWidth={1.75} />
                              {item.strike_reason || tx("Cần sửa", "Needs fix")}
                            </span>
                          )}
                        </div>
                      </div>

                      <div
                        className={`text-center text-base text-[#0B0D12] py-1 ${
                          item.struck_out ? "line-through decoration-[#BE123C] decoration-2" : ""
                        }`}
                      >
                        <KatexMath tex={item.latex || ""} displayMode />
                      </div>

                      {item.focus && (
                        <div className="mt-2.5 flex items-center justify-center gap-2 text-xs text-[#1E3A8A]">
                          <span className="text-[11px] font-mono font-semibold text-[#1D4ED8]">
                            {tx("Điểm nhấn:", "Key Focus:")}
                          </span>
                          <span className="px-2.5 py-0.5 rounded-lg bg-[#EFF6FF] text-[#0B0D12]">
                            <KatexMath tex={item.focus} />
                          </span>
                        </div>
                      )}

                      {narrationText ? (
                        <div className="mt-3 pt-2.5 border-t border-[#F1F5F9] text-xs text-[#334155] leading-relaxed">
                          <FormattedContent content={narrationText} />
                        </div>
                      ) : (
                        showStandaloneNote && (
                          <p className="mt-2.5 px-3 py-1.5 rounded-lg bg-[#F8FAFC] text-xs text-[#4B5565] text-center">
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
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white hover:bg-[#1D4ED8] text-[11px] font-semibold text-[#BE123C] hover:text-white transition-colors"
                          >
                            <FlaskConical className="w-3.5 h-3.5" strokeWidth={1.75} />
                            <span>{tx("Phản ví dụ Mô phỏng", "Visual Counterexample")}</span>
                          </button>
                        </div>
                      )}

                      {isSelected && (
                        <div
                          onClick={(e) => e.stopPropagation()}
                          className="mt-3 pt-3 border-t border-[#E2E7F0] flex flex-wrap items-center gap-2"
                        >
                          <input
                            id={`board-step-q-${item.id}`}
                            name="board_step_question"
                            aria-label={`${tx("Hỏi thêm về bước", "Ask about step")} ${item.step_no || ""}`}
                            type="text"
                            value={customElementQ}
                            onChange={(e) => setCustomElementQ(e.target.value)}
                            placeholder={tx("Hỏi riêng bước này (hoặc để trống để bung chi tiết)...", "Ask about this step (or leave blank to unfold details)...")}
                            className="flex-1 min-w-[200px] bg-[#F8FAFC] border border-[#CBD5E1] rounded-xl px-3 py-1.5 text-xs text-[#0B0D12] placeholder-[#525E70] focus:outline-none focus:bg-white focus:border-[#2563EB]"
                          />
                          <button
                            type="button"
                            onClick={() => {
                              onAskBoardElement(item, customElementQ.trim() || undefined);
                              setCustomElementQ("");
                            }}
                            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#0B0D12] hover:bg-[#1D4ED8] text-xs font-semibold text-white transition-colors"
                          >
                            <HelpCircle className="w-3.5 h-3.5" strokeWidth={1.75} />
                            <span>{tx("Bung bước trung gian", "Unfold Intermediate Step")}</span>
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
                return (
                  <div
                    key={item.id}
                    ref={(el) => {
                      itemRefs.current[item.id] = el;
                    }}
                    className={`p-4 rounded-2xl bg-white border space-y-2.5 overflow-x-auto transition-all ${
                      isActiveStep ? "border-[#2563EB] ring-2 ring-[#2563EB]/20" : "border-[#E2E7F0]"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-bold text-[#0B0D12]">
                      <div className="flex items-center gap-2">
                        {item.step_no && (
                          <span className="text-[11px] font-mono font-semibold px-2 py-0.5 rounded-md bg-[#0B0D12] text-white tabular-nums">
                            {tx("Bước", "Step")} {item.step_no}
                          </span>
                        )}
                        <Table2 className="w-4 h-4 text-[#1D4ED8]" strokeWidth={1.75} />
                        <span>{item.title || tx("Bảng chạy tay từng bước", "Step-by-step Trace Table")}</span>
                      </div>
                      {isActiveStep && (
                        <span className="text-[11px] px-2.5 py-0.5 rounded-full bg-[#EFF6FF] text-[#1D4ED8] font-semibold">
                          {tx("Đang theo dõi bảng này", "Active table")}
                        </span>
                      )}
                    </div>
                    <table className="w-full text-left border-collapse text-xs">
                      <thead>
                        <tr className="bg-[#F8FAFC] border-y border-[#E2E7F0] text-[#1D4ED8] font-mono">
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
                            className={`border-b border-[#E2E7F0] font-mono tabular-nums ${
                              rIdx === rows.length - 1
                                ? "bg-[#EFF6FF] text-[#1E3A8A] font-semibold"
                                : "text-[#0B0D12]"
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
                      <div className="pt-2.5 border-t border-[#F1F5F9] text-xs text-[#334155] leading-relaxed">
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
                return (
                  <div
                    key={item.id}
                    ref={(el) => {
                      itemRefs.current[item.id] = el;
                    }}
                    className={`p-4 rounded-2xl border space-y-3 transition-all ${
                      item.filled_correct
                        ? "bg-[#F0FDF4] border-[#86EFAC]"
                        : item.struck_out
                          ? "bg-[#FFF1F2] border-[#FECDD3]"
                          : isActiveStep
                            ? "bg-[#EFF6FF]/85 border-[#2563EB] ring-2 ring-[#2563EB]/20"
                            : "bg-[#EFF6FF]/65 border-[#93C5FD]"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        {item.step_no && (
                          <span className="text-[11px] font-mono font-semibold px-2 py-0.5 rounded-md bg-[#1D4ED8] text-white tabular-nums">
                            {tx("Bước", "Step")} {item.step_no}
                          </span>
                        )}
                        <span className="inline-flex items-center gap-1.5 text-xs font-bold text-[#0B0D12]">
                          <PenTool className="w-3.5 h-3.5 text-[#1D4ED8]" strokeWidth={1.75} />
                          <span>{item.title || tx("Bài tập tương tác trên bảng", "Interactive Board Exercise")}</span>
                        </span>
                      </div>
                      {item.filled_correct ? (
                        <span className="inline-flex items-center gap-1 text-xs font-semibold text-[#15803D]">
                          <CheckCircle2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                          <span>{tx("Đã giải đúng:", "Solved:")}</span>
                          {renderMathOrText(item.filled_value)}
                        </span>
                      ) : item.struck_out ? (
                        <span className="inline-flex items-center gap-1 text-xs font-semibold text-[#BE123C]">
                          <XCircle className="w-3.5 h-3.5" strokeWidth={1.75} />
                          {item.strike_reason || `${tx("Cần thử lại", "Try again")} (${item.filled_value || "?"})`}
                        </span>
                      ) : (
                        <span className="px-2.5 py-0.5 rounded-full bg-white text-[11px] font-semibold text-[#1D4ED8]">
                          {tx("Đang chờ em giải", "Waiting for your answer")}
                        </span>
                      )}
                    </div>

                    {exerciseBody && (
                      <div className="p-3 rounded-xl bg-white text-xs text-[#0B0D12] leading-relaxed">
                        <FormattedContent content={exerciseBody} />
                      </div>
                    )}

                    {item.prompt_latex && (
                      <div className="p-3 rounded-xl bg-white text-center text-[#0B0D12]">
                        <KatexMath tex={item.prompt_latex} displayMode />
                      </div>
                    )}

                    {item.hint && !item.filled_correct && (
                      <p className="text-xs text-[#1E3A8A]">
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
                                className="px-3 py-1.5 rounded-xl bg-white hover:bg-[#1D4ED8] border border-[#BFDBFE] text-xs font-medium text-[#0B0D12] hover:text-white transition-colors"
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
                              tx("Nhập đáp án điền vào chỗ khuyết [?] hoặc lời giải ngắn...", "Type your answer for [?] or a short solution...")
                            }
                            className="flex-1 min-w-[180px] bg-white border border-[#CBD5E1] rounded-xl px-3 py-1.5 text-xs text-[#0B0D12] placeholder-[#525E70] focus:outline-none focus:border-[#2563EB]"
                          />
                          <button
                            type="button"
                            disabled={!draftVal.trim()}
                            onClick={() => {
                              submitBlankAnswer(draftVal);
                              setBlankInputMap((prev) => ({ ...prev, [item.id]: "" }));
                            }}
                            className="flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[#1D4ED8] hover:bg-[#1E40AF] text-xs font-semibold text-white disabled:opacity-40"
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
                            className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-white hover:bg-[#F5F7FA] border border-[#CBD5E1] text-xs font-medium text-[#0B0D12]"
                          >
                            <Lightbulb className="w-3.5 h-3.5 text-[#1D4ED8]" strokeWidth={1.75} />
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
              return (
                <div
                  key={item.id}
                  ref={(el) => {
                    itemRefs.current[item.id] = el;
                  }}
                  className={`p-3.5 rounded-xl border text-xs flex items-start gap-2.5 transition-all ${
                    isWarn
                      ? "bg-[#FFF1F2] border-[#FECDD3] text-[#BE123C]"
                      : isBridge
                        ? "bg-[#FFFBEB] border-[#FDE68A] text-[#B45309]"
                        : isActiveStep
                          ? "bg-[#EFF6FF] border-[#2563EB] ring-2 ring-[#2563EB]/15 text-[#1E3A8A]"
                          : "bg-[#EFF6FF] border-[#BFDBFE] text-[#1E3A8A]"
                  }`}
                >
                  {isWarn ? (
                    <AlertTriangle className="w-4 h-4 text-[#BE123C] shrink-0 mt-0.5" strokeWidth={1.75} />
                  ) : (
                    <Lightbulb className="w-4 h-4 text-[#1D4ED8] shrink-0 mt-0.5" strokeWidth={1.75} />
                  )}
                  <div className="space-y-1 flex-1 min-w-0">
                    {(item.title || item.step_no || item.source_kind === "student") && (
                      <div className="flex flex-wrap items-center justify-between gap-2 font-semibold text-[#0B0D12]">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {item.step_no && (
                            <span className="text-[11px] font-mono px-1.5 py-0.2 rounded bg-white text-[#1D4ED8] tabular-nums">
                              {tx("Bước", "Step")} {item.step_no}
                            </span>
                          )}
                          {item.source_kind === "student" && (
                            <span className="text-[11px] px-1.5 py-0.2 rounded bg-white text-[#1D4ED8] font-semibold">
                              {tx("Nháp của em", "My Scratchpad")}
                            </span>
                          )}
                          {item.title && <span>{item.title}</span>}
                        </div>
                        {item.source_kind === "student" && onDeleteStudentScratchItem && (
                          <button
                            type="button"
                            aria-label={`${tx("Xóa dòng nháp", "Delete line")} ${item.id}`}
                            title={tx("Xóa dòng nháp này", "Delete this scratchpad line")}
                            onClick={() => onDeleteStudentScratchItem(currentViewSheetId, item.id)}
                            className="p-1 rounded-md text-[#4B5565] hover:text-[#BE123C] hover:bg-white transition-colors"
                          >
                            <Trash2 className="w-3.5 h-3.5" strokeWidth={1.75} />
                          </button>
                        )}
                      </div>
                    )}
                    <div className="leading-relaxed">
                      <FormattedContent content={item.text || item.label || item.narration || ""} />
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
