import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
  CircleDot,
  Clock,
  Layers,
  Lock,
  Play,
  Zap,
} from "lucide-react";
import type {
  CourseProjectState,
  DocumentProgress,
  IngestionStatusData,
  ProjectMilestone,
  SectionDetail,
} from "../../types";
import { useI18n } from "../../i18n";

interface CourseOutlinePopoverProps {
  tableOfContents: Record<string, string[]>;
  sections: SectionDetail[];
  selectedSection: string;
  activeSubsectionIdx: number;
  completedSubKeys: string[];
  fileName: string;
  displayTitle?: string;
  ingestionStatus: IngestionStatusData | null;
  progress?: DocumentProgress;
  projectState?: CourseProjectState | null;
  isOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
  onSelectSection: (section: string) => void;
  onSelectSubsection: (section: string, subIdx: number) => void;
  onStartSubsectionLesson: (section: string, subIdx: number) => void;
  onPrioritizeSection?: (section: string) => void;
}

export const CourseOutlinePopover: React.FC<CourseOutlinePopoverProps> = ({
  tableOfContents,
  sections,
  selectedSection,
  activeSubsectionIdx,
  completedSubKeys,
  fileName,
  displayTitle,
  ingestionStatus,
  progress,
  projectState = null,
  isOpen: controlledIsOpen,
  onOpenChange,
  onSelectSection,
  onSelectSubsection,
  onStartSubsectionLesson,
  onPrioritizeSection,
}) => {
  const { tx } = useI18n();
  const [localIsOpen, setLocalIsOpen] = useState(false);
  const isOpen = controlledIsOpen ?? localIsOpen;
  const setIsOpen = (next: boolean | ((prev: boolean) => boolean)) => {
    const resolved = typeof next === "function" ? next(isOpen) : next;
    setLocalIsOpen(resolved);
    onOpenChange?.(resolved);
  };
  const [collapsedChapters, setCollapsedChapters] = useState<Record<string, boolean>>({});
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setLocalIsOpen(false);
        onOpenChange?.(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [isOpen, onOpenChange]);

  const sectionMap = useMemo(() => {
    const map = new Map<string, SectionDetail>();
    for (const s of sections) {
      if (s.section) map.set(s.section, s);
    }
    return map;
  }, [sections]);

  const chapters = useMemo(() => {
    const tocEntries = Object.entries(tableOfContents || {}).filter(
      ([, list]) => Array.isArray(list) && list.length > 0
    );
    if (tocEntries.length > 0) return tocEntries;

    const grouped = new Map<string, string[]>();
    for (const sec of sections) {
      const chap = sec.chapter || tx("Nội dung khóa học", "Course Content");
      const bucket = grouped.get(chap) || [];
      if (sec.section && !bucket.includes(sec.section)) {
        bucket.push(sec.section);
      }
      grouped.set(chap, bucket);
    }
    return Array.from(grouped.entries());
  }, [tableOfContents, sections, tx]);

  const chapterMilestoneMap = useMemo(() => {
    const map = new Map<string, ProjectMilestone>();
    if (!projectState?.enabled || !projectState.workspace?.milestones?.length) {
      return map;
    }
    const milestones = projectState.workspace.milestones;
    const msById = new Map(milestones.map((m) => [m.milestone_id, m]));
    for (const ms of milestones) {
      const chKey = (ms.linked_chapter || "").trim().toLowerCase();
      if (chKey && !map.has(chKey)) {
        map.set(chKey, ms);
      }
    }
    for (const link of projectState.chapter_links || projectState.workspace.chapter_links || []) {
      const chKey = (link.chapter_name || "").trim().toLowerCase();
      const firstId = link.milestone_ids?.[0];
      if (chKey && firstId && msById.has(firstId) && !map.has(chKey)) {
        map.set(chKey, msById.get(firstId)!);
      }
    }
    return map;
  }, [projectState]);

  const activeSecDetail = sectionMap.get(selectedSection);
  const activeSubs = activeSecDetail?.subsections || [];
  const activeSub =
    activeSubs.length > 0
      ? activeSubs[Math.min(activeSubsectionIdx, activeSubs.length - 1)]
      : null;

  const isBgProcessing =
    ingestionStatus?.status === "processing" &&
    ingestionStatus.total > 0 &&
    ingestionStatus.completed < ingestionStatus.total;

  const getSectionIngestionState = (
    secTitle: string
  ): "pending" | "processing" | "ready" | "error" => {
    const live = ingestionStatus?.sections?.[secTitle];
    if (live) return live;
    return sectionMap.get(secTitle)?.ingestion_status || "ready";
  };

  return (
    <div ref={containerRef} className="relative min-w-0 max-w-[135px] xl:max-w-[165px] 2xl:max-w-[235px]">
      <button
        type="button"
        onClick={() => setIsOpen((v) => !v)}
        disabled={chapters.length === 0}
        className="flex items-center gap-1.5 max-w-full min-w-0 bg-[#F5F7FA] hover:bg-[#EFF6FF] border border-[#E2E7F0] hover:border-[#93C5FD] rounded-lg px-2 py-1.5 text-[11px] text-[#0B0D12] whitespace-nowrap transition-all duration-150 active:scale-[0.985] disabled:opacity-40"
        title={tx("Mở Cây Mục Lục 3 Cấp", "Open 3-Tier Course Outline")}
      >
        <Layers className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
        <span className="truncate font-semibold">
          {selectedSection || tx("Chọn mục học", "Select Section")}
        </span>
        {activeSub && (
          <span className="hidden sm:inline px-1.5 py-0.5 rounded bg-white border border-[#E2E7F0] text-[11px] font-mono tabular-nums text-[#1D4ED8] shrink-0">
            {activeSubsectionIdx + 1}/{activeSubs.length}
          </span>
        )}
        {isBgProcessing && ingestionStatus && (
          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-[#EFF6FF] border border-[#BFDBFE] text-[11px] font-mono tabular-nums text-[#1D4ED8] shrink-0">
            <Zap className="w-2.5 h-2.5 animate-pulse" strokeWidth={1.75} />
            {ingestionStatus.completed}/{ingestionStatus.total}
          </span>
        )}
        <ChevronDown className="w-3.5 h-3.5 text-[#697586] shrink-0" strokeWidth={1.75} />
      </button>

      {isOpen && (
        <div className="absolute left-0 mt-2 w-[360px] max-w-[calc(100vw-2rem)] max-h-[72vh] flex flex-col rounded-2xl bg-white border border-[#CBD5E1] shadow-popover z-50 overflow-hidden">
          {/* Header & Background Queue Telemetry */}
          <div className="px-4 py-3 border-b border-[#E2E7F0] bg-[#F8FAFC] space-y-2">
            <div className="flex items-center justify-between gap-2">
              <div className="min-w-0">
                <h4 className="text-xs font-bold text-[#0B0D12] tracking-[-0.01em]">
                  {fileName.startsWith("course::")
                    ? tx("Giáo án hợp nhất", "Unified Course Syllabus")
                    : tx("Cây khóa học 3 cấp", "3-Tier Course Outline")}
                </h4>
                <p className="text-xs text-[#4B5565] truncate max-w-[235px]">
                  {displayTitle ||
                    (fileName.startsWith("course::")
                      ? tx("Hợp nhất toàn môn", "Merged Course Syllabus")
                      : fileName) ||
                    tx("Học liệu hiện tại", "Current Material")}
                </p>
              </div>
              {progress && (
                <span className="px-2 py-0.5 rounded-md bg-[#0B0D12] text-white text-[11px] font-mono tabular-nums shrink-0">
                  {progress.learned}/{progress.total} ({Math.round(progress.percent)}%)
                </span>
              )}
            </div>

            {isBgProcessing && ingestionStatus && (
              <div className="p-2.5 rounded-xl bg-[#EFF6FF] border border-[#BFDBFE] space-y-1.5">
                <div className="flex items-center justify-between text-[11px] text-[#1E3A8A]">
                  <span className="flex items-center gap-1.5 font-medium">
                    <Zap className="w-3.5 h-3.5 text-[#1D4ED8] animate-pulse" strokeWidth={1.75} />
                    {tx(
                      `Đang xử lý ngầm ${ingestionStatus.completed}/${ingestionStatus.total} mục`,
                      `Enriching ${ingestionStatus.completed}/${ingestionStatus.total} sections in background`
                    )}
                  </span>
                  <span className="font-mono tabular-nums font-semibold">
                    {Math.round(ingestionStatus.percent)}%
                  </span>
                </div>
                <div className="w-full h-1.5 rounded-full bg-white border border-[#BFDBFE] overflow-hidden">
                  <div
                    className="h-full bg-[#1D4ED8] transition-all duration-300"
                    style={{ width: `${Math.min(100, Math.max(4, ingestionStatus.percent))}%` }}
                  />
                </div>
                <p className="text-xs text-[#1E3A8A]">
                  {tx(
                    "Chọn bất kỳ mục đang chờ nào để đẩy lên ưu tiên số 1 ngay lập tức.",
                    "Click any pending section to prioritize it to #1 right away."
                  )}
                </p>
              </div>
            )}
          </div>

          {/* 3-Tier Tree */}
          <div className="flex-1 overflow-y-auto p-3 space-y-2.5 bg-white">
            {chapters.map(([chapterTitle, secList]) => {
              const isChapCollapsed = Boolean(collapsedChapters[chapterTitle]);
              const matchedMilestone = chapterMilestoneMap.get(
                chapterTitle.trim().toLowerCase()
              );
              return (
                <div
                  key={chapterTitle}
                  className="rounded-xl bg-white border border-[#E2E7F0] overflow-hidden"
                >
                  {/* Tier 1: Chapter */}
                  <button
                    type="button"
                    onClick={() =>
                      setCollapsedChapters((prev) => ({
                        ...prev,
                        [chapterTitle]: !prev[chapterTitle],
                      }))
                    }
                    className="w-full flex items-center justify-between gap-2 px-3 py-2 bg-[#F8FAFC] hover:bg-[#F1F5F9] text-left transition-colors"
                  >
                    <div className="flex items-center gap-1.5 min-w-0">
                      {isChapCollapsed ? (
                        <ChevronRight className="w-3.5 h-3.5 text-[#697586] shrink-0" strokeWidth={1.75} />
                      ) : (
                        <ChevronDown className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
                      )}
                      <span className="text-[11.5px] font-semibold text-[#0B0D12] truncate">
                        {chapterTitle}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      {matchedMilestone && (
                        <span
                          title={`${matchedMilestone.title} (${matchedMilestone.status})`}
                          className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-full text-[9.5px] font-semibold border ${
                            matchedMilestone.status === "completed"
                              ? "bg-[#F0FDF4] border-[#BBF7D0] text-[#15803D]"
                              : matchedMilestone.status === "locked"
                                ? "bg-[#F8FAFC] border-[#E2E7F0] text-[#697586]"
                                : "bg-[#EFF6FF] border-[#BFDBFE] text-[#1D4ED8]"
                          }`}
                        >
                          {matchedMilestone.status === "completed" ? (
                            <Check className="w-2.5 h-2.5" strokeWidth={2.5} />
                          ) : matchedMilestone.status === "locked" ? (
                            <Lock className="w-2.5 h-2.5" strokeWidth={2} />
                          ) : (
                            <CircleDot className="w-2.5 h-2.5" strokeWidth={2} />
                          )}
                          <span>M{matchedMilestone.order_index + 1}</span>
                        </span>
                      )}
                      <span className="text-[11px] font-mono tabular-nums text-[#697586]">
                        {secList.length} {secList.length === 1 ? tx("mục", "section") : tx("mục", "sections")}
                      </span>
                    </div>
                  </button>

                  {!isChapCollapsed && (
                    <div className="divide-y divide-[#E2E7F0]">
                      {secList.map((secTitle) => {
                        const secObj = sectionMap.get(secTitle);
                        const isSecActive = secTitle === selectedSection;
                        const status = getSectionIngestionState(secTitle);
                        const subs = secObj?.subsections || [];
                        const pgPrefix = tx("Tr.", "p.");
                        const pRange =
                          secObj?.start_page != null
                            ? secObj.end_page && secObj.end_page !== secObj.start_page
                              ? `${pgPrefix}${secObj.start_page}–${secObj.end_page}`
                              : `${pgPrefix}${secObj.start_page}`
                            : "";

                        return (
                          <div key={secTitle} className="px-2 py-1.5 space-y-1">
                            {/* Tier 2: Section */}
                            <div
                              className={`flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg transition-colors border ${
                                isSecActive
                                  ? "bg-[#EFF6FF] border-[#BFDBFE]"
                                  : "hover:bg-[#F8FAFC] border-transparent"
                              }`}
                            >
                              <button
                                type="button"
                                onClick={() => {
                                  onSelectSection(secTitle);
                                  setIsOpen(false);
                                }}
                                className="flex items-center gap-2 min-w-0 flex-1 text-left"
                              >
                                {status === "ready" ? (
                                  <CheckCircle2 className="w-3.5 h-3.5 text-[#15803D] shrink-0" strokeWidth={1.75} />
                                ) : status === "processing" ? (
                                  <Zap className="w-3.5 h-3.5 text-[#1D4ED8] animate-pulse shrink-0" strokeWidth={1.75} />
                                ) : (
                                  <Clock className="w-3.5 h-3.5 text-[#697586] shrink-0" strokeWidth={1.75} />
                                )}
                                <span
                                  className={`text-[11.5px] truncate ${
                                    isSecActive ? "font-semibold text-[#1E3A8A]" : "text-[#0B0D12]"
                                  }`}
                                >
                                  {secTitle}
                                </span>
                              </button>

                              <div className="flex items-center gap-1.5 shrink-0">
                                {(secObj?.source_slices?.length || 0) > 1 && (
                                  <span
                                    className="px-1.5 py-0.5 rounded bg-[#F1F5F9] border border-[#CBD5E1] text-[9.5px] font-semibold text-[#334155] whitespace-nowrap"
                                    title={(secObj?.source_slices || [])
                                      .map((sl) => `${sl.display_name || sl.doc_id} (${sl.role || "source"})`)
                                      .join(" + ")}
                                  >
                                    {secObj!.source_slices!.length} {tx("nguồn", "sources")}
                                  </span>
                                )}
                                {secObj?.has_new_supplement && (
                                  <span
                                    className="px-1.5 py-0.5 rounded bg-[#EFF6FF] border border-[#BFDBFE] text-[9.5px] font-semibold text-[#1D4ED8] whitespace-nowrap"
                                    title={tx(
                                      "Mục này vừa có nội dung bổ sung từ tài liệu mới",
                                      "New supplementary material was added to this unit"
                                    )}
                                  >
                                    {tx("+ Bổ sung", "+ New")}
                                  </span>
                                )}
                                {pRange && (
                                  <span className="text-[10px] font-mono tabular-nums text-[#697586]">
                                    {pRange}
                                  </span>
                                )}
                                {status === "pending" && onPrioritizeSection && (
                                  <button
                                    type="button"
                                    onClick={() => onPrioritizeSection(secTitle)}
                                    className="px-1.5 py-0.5 rounded bg-[#0B0D12] hover:bg-[#1D4ED8] text-white text-[9.5px] font-medium whitespace-nowrap transition-colors"
                                    title={tx(
                                      "Đưa lên ưu tiên số 1 trong hàng đợi nạp",
                                      "Prioritize to #1 in ingestion queue"
                                    )}
                                  >
                                    {tx("Ưu tiên", "Prioritize")}
                                  </button>
                                )}
                              </div>
                            </div>

                            {secObj?.source_slices && secObj.source_slices.length > 0 && (
                              <div className="flex flex-wrap items-center gap-1 px-2 pb-0.5">
                                {secObj.source_slices.slice(0, 3).map((sl, slIdx) => {
                                  const roleLabel =
                                    sl.role === "skeleton"
                                      ? tx("Slide", "Slide")
                                      : sl.role === "practice"
                                        ? tx("Bài tập", "Practice")
                                        : tx("Lý thuyết", "Theory");
                                  return (
                                    <span
                                      key={`${sl.doc_id}_${slIdx}`}
                                      title={`${sl.display_name} · ${sl.section}`}
                                      className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded border text-[9.5px] leading-none max-w-[140px] ${
                                        sl.is_supplementary_new
                                          ? "bg-[#EFF6FF] border-[#BFDBFE] text-[#1D4ED8] font-medium"
                                          : "bg-[#F8FAFC] border-[#E2E7F0] text-[#4B5565]"
                                      }`}
                                    >
                                      <span className="font-semibold shrink-0">{roleLabel}</span>
                                      <span className="truncate opacity-80">· {sl.display_name}</span>
                                    </span>
                                  );
                                })}
                                {secObj.source_slices.length > 3 && (
                                  <span className="text-[9.5px] font-mono text-[#697586]">
                                    +{secObj.source_slices.length - 3}
                                  </span>
                                )}
                              </div>
                            )}

                            {/* Tier 3: Subsections */}
                            {subs.length > 0 && (
                              <div className="pl-5 space-y-0.5">
                                {subs.map((sub, sIdx) => {
                                  const subDone = completedSubKeys.includes(
                                    `${fileName}::${secTitle}::${sub.sub_id}`
                                  );
                                  const isSubActive = isSecActive && sIdx === activeSubsectionIdx;
                                  return (
                                    <div
                                      key={sub.sub_id || sIdx}
                                      className={`group flex items-center justify-between gap-1.5 px-2 py-1 rounded-md text-[11px] border ${
                                        isSubActive
                                          ? "bg-[#0B0D12] text-white border-[#0B0D12]"
                                          : "text-[#4B5565] hover:text-[#0B0D12] hover:bg-[#F5F7FA] border-transparent"
                                      }`}
                                    >
                                      <button
                                        type="button"
                                        onClick={() => {
                                          onSelectSubsection(secTitle, sIdx);
                                          setIsOpen(false);
                                        }}
                                        className="flex items-center gap-1.5 min-w-0 flex-1 text-left"
                                      >
                                        {subDone ? (
                                          <Check className="w-3 h-3 text-[#15803D] shrink-0" strokeWidth={2} />
                                        ) : isSubActive ? (
                                          <CircleDot className="w-3 h-3 text-[#60A5FA] shrink-0" strokeWidth={2} />
                                        ) : (
                                          <Circle className="w-3 h-3 text-[#94A3B8] shrink-0" strokeWidth={1.75} />
                                        )}
                                        <span className="truncate">{sub.title}</span>
                                      </button>

                                      <div className="flex items-center gap-1.5 shrink-0">
                                        {sub.source_label && (secObj?.source_slices?.length || 0) > 1 && (
                                          <span
                                            title={sub.source_label}
                                            className={`max-w-[68px] truncate text-[9px] ${
                                              isSubActive ? "text-[#CBD5E1]" : "text-[#697586]"
                                            }`}
                                          >
                                            {sub.source_label}
                                          </span>
                                        )}
                                        {sub.start_page != null && (
                                          <span
                                            className={`text-[9.5px] font-mono tabular-nums ${
                                              isSubActive ? "text-[#CBD5E1]" : "text-[#697586]"
                                            }`}
                                          >
                                            {pgPrefix}{sub.start_page}
                                          </span>
                                        )}
                                        <button
                                          type="button"
                                          onClick={() => {
                                            onStartSubsectionLesson(secTitle, sIdx);
                                            setIsOpen(false);
                                          }}
                                          title={tx(
                                            `Giảng ngay tiểu mục: ${sub.title}`,
                                            `Teach subsection now: ${sub.title}`
                                          )}
                                          className={`p-1 rounded transition-colors ${
                                            isSubActive
                                              ? "bg-[#1D4ED8] hover:bg-[#2563EB] text-white"
                                              : "bg-[#EFF6FF] hover:bg-[#1D4ED8] text-[#1D4ED8] hover:text-white"
                                          }`}
                                        >
                                          <Play className="w-2.5 h-2.5" strokeWidth={2} />
                                        </button>
                                      </div>
                                    </div>
                                  );
                                })}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
};
