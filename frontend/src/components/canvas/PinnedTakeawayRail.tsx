import React from "react";
import {
  Activity,
  BookmarkCheck,
  Maximize2,
  PenTool,
  Sigma,
  Sparkles,
} from "lucide-react";
import type { BoardActionItem, BoardStateData, StageLockMode } from "../../types";
import { KatexMath } from "../common/KatexMath";
import { useI18n } from "../../i18n";

interface PinnedTakeawayRailProps {
  boardState: BoardStateData;
  pinnedTakeaways: string[];
  activeBoardItemId?: string;
  stageLock?: StageLockMode;
  onStageLockChange?: (mode: StageLockMode) => void;
  onExpandBoard: () => void;
  onFocusItem: (itemId: string) => void;
}

const KEY_RAIL_OPS = new Set([
  "write_eq",
  "transform_eq",
  "plot_math",
  "vector_space",
  "diagram_flow",
  "matrix_op",
  "fill_blank",
  "pin_simulation",
]);

export const PinnedTakeawayRail: React.FC<PinnedTakeawayRailProps> = ({
  boardState,
  pinnedTakeaways,
  activeBoardItemId,
  stageLock = "dialogue",
  onStageLockChange,
  onExpandBoard,
  onFocusItem,
}) => {
  const { tx } = useI18n();
  const activeSheet =
    boardState.sheets.find((s) => s.sheet_id === boardState.active_sheet_id) ||
    boardState.sheets[0];
  const allItems = activeSheet?.items || [];
  const keyItems = allItems
    .filter((it) => KEY_RAIL_OPS.has(it.op))
    .slice(-5)
    .reverse();

  return (
    <aside
      aria-label={tx("Bảng ghim tóm tắt", "Pinned Board Summary")}
      className="h-full flex flex-col bg-[#FAFBFD] border-l border-[#E2E7F0]"
    >
      <div className="px-4 py-3 border-b border-[#E2E7F0] bg-white flex items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 text-xs font-bold text-[#0B0D12]">
            <BookmarkCheck className="w-4 h-4 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
            <span className="truncate">{tx("Bảng tóm tắt ghim", "Pinned Board Rail")}</span>
          </div>
          <p className="text-[11px] text-[#4B5565] truncate mt-0.5">
            {activeSheet?.title || tx("Tờ nháp hiện tại", "Current Sheet")} ·{" "}
            <span className="font-mono tabular-nums">{allItems.length}</span>{" "}
            {tx("bước", "steps")}
          </p>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          {onStageLockChange && (
            <div className="hidden xl:inline-flex items-center p-0.5 rounded-lg bg-[#F1F5F9]">
              {(
                [
                  { id: "auto", vi: "Tự động", en: "Auto" },
                  { id: "dialogue", vi: "Lý thuyết", en: "Theory" },
                  { id: "split", vi: "Đôi", en: "Split" },
                  { id: "board", vi: "Bảng", en: "Board" },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => onStageLockChange(opt.id)}
                  className={`px-1.5 py-0.5 rounded-md text-[10px] whitespace-nowrap transition-colors ${
                    stageLock === opt.id
                      ? "bg-white text-[#1D4ED8] font-semibold shadow-sm"
                      : "text-[#4B5565] hover:text-[#0B0D12]"
                  }`}
                >
                  {tx(opt.vi, opt.en)}
                </button>
              ))}
            </div>
          )}
          <button
            type="button"
            onClick={onExpandBoard}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-[#0B0D12] hover:bg-[#1D4ED8] text-[11px] font-semibold text-white whitespace-nowrap transition-colors"
          >
            <Maximize2 className="w-3.5 h-3.5" strokeWidth={1.75} />
            <span>{tx("Mở bảng", "Open Board")}</span>
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-3 space-y-2.5">
        {pinnedTakeaways.length > 0 && (
          <div className="p-3 rounded-xl bg-[#EFF6FF] border border-[#BFDBFE] space-y-1.5">
            <div className="flex items-center gap-1.5 text-[11px] font-bold text-[#1D4ED8]">
              <Sparkles className="w-3.5 h-3.5" strokeWidth={1.75} />
              <span>{tx("Điểm cốt lõi vừa chốt", "Key Pinned Takeaway")}</span>
            </div>
            {pinnedTakeaways.slice(-3).map((txt, idx) => (
              <p key={idx} className="text-xs text-[#0B0D12] leading-relaxed">
                • {txt}
              </p>
            ))}
          </div>
        )}

        {keyItems.length === 0 ? (
          <div className="p-4 rounded-xl bg-white border border-dashed border-[#CBD5E1] text-center space-y-2 mt-2">
            <Sigma className="w-5 h-5 text-[#1D4ED8] mx-auto" strokeWidth={1.75} />
            <p className="text-xs text-[#4B5565] leading-relaxed">
              {tx(
                "Thầy đang giảng trực giác bên trái. Bảng sẽ tự bung rộng ngay khi cần viết công thức hay vẽ đồ thị.",
                "Focus on intuition in the dialogue pane. The chalkboard will expand automatically when writing math or plotting graphs."
              )}
            </p>
          </div>
        ) : (
          keyItems.map((it: BoardActionItem) => {
            const isActive = it.id === activeBoardItemId;
            return (
              <button
                key={it.id}
                type="button"
                onClick={() => {
                  onFocusItem(it.id);
                  onExpandBoard();
                }}
                className={`w-full text-left p-3 rounded-xl border transition-all ${
                  isActive
                    ? "bg-[#EFF6FF] border-[#2563EB]"
                    : "bg-white border-[#E2E7F0] hover:border-[#93C5FD]"
                }`}
              >
                <div className="flex items-center justify-between gap-2 mb-1">
                  <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#1D4ED8]">
                    {it.op === "fill_blank" ? (
                      <PenTool className="w-3 h-3" strokeWidth={1.75} />
                    ) : it.op === "plot_math" || it.op === "vector_space" ? (
                      <Activity className="w-3 h-3" strokeWidth={1.75} />
                    ) : (
                      <Sigma className="w-3 h-3" strokeWidth={1.75} />
                    )}
                    <span className="truncate">{it.title || it.note || it.op}</span>
                  </span>
                  {it.step_no && (
                    <span className="text-[10px] font-mono px-1.5 py-0.2 rounded bg-[#F1F5F9] text-[#4B5565] tabular-nums">
                      #{it.step_no}
                    </span>
                  )}
                </div>
                {it.latex && (
                  <div className="text-xs text-[#0B0D12] overflow-x-auto py-0.5">
                    <KatexMath tex={it.latex} />
                  </div>
                )}
                {it.narration && (
                  <p className="text-[11px] text-[#4B5565] line-clamp-2 mt-1">{it.narration}</p>
                )}
              </button>
            );
          })
        )}
      </div>
    </aside>
  );
};
