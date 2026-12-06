import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  BookOpen,
  Check,
  ChevronLeft,
  ChevronRight,
  Compass,
  FileText,
  FlaskConical,
  Image as ImageIcon,
  Lightbulb,
  MapPin,
  Pin,
  Scissors,
  Sparkles,
  X,
  ZoomIn,
} from "lucide-react";
import { resolveAssetUrl } from "../../services/api";
import type {
  BoardActionItem,
  ReaderTelemetry,
  SectionDetail,
  VisualFigure,
} from "../../types";
import { FormattedContent } from "../common/FormattedContent";
import { useI18n } from "../../i18n";
import { truncateTelemetryText } from "../../utils/workspaceTelemetry";
import type { PinToProjectBlockInput } from "../../utils/stage2CourseState";

export type ReaderMode = "pdf" | "markdown" | "figures";

export interface ReaderJumpTarget {
  seq: number;
  mode?: ReaderMode;
  section?: string;
  pageNumber?: number;
  sourceFile?: string;
  highlightText?: string;
  highlightBox?: number[] | null;
  zoomPct?: number;
  sourceFilter?: string;
}

interface StudentReferenceReaderProps {
  documentName: string;
  displayTitle?: string;
  sections: SectionDetail[];
  activeTeacherSection: string;
  latestTeacherLoc?: { section?: string; pageNumber?: number; sourceFile?: string } | null;
  activeBoardItem?: BoardActionItem | null;
  jumpRequest?: ReaderJumpTarget | null;
  onClose: () => void;
  onPinExcerptToBoard: (payload: {
    markdown: string;
    section: string;
    pageNumber?: number;
    sourceFile?: string;
    question?: string;
  }) => void;
  onPinPdfCropToBoard: (payload: {
    pageNumber: number;
    imageUrl: string;
    cropBox: number[];
    croppedImageB64?: string;
    section: string;
    sourceFile?: string;
    question?: string;
  }) => void;
  onPinFigureToBoard: (fig: VisualFigure, section: string, question?: string) => void;
  onMarkConceptsLearned: (conceptIds: string[]) => Promise<void> | void;
  onMagicAction?: (
    action: "steps" | "simulate" | "example",
    payload: {
      section: string;
      pageNumber?: number;
      markdown?: string;
      imageUrl?: string;
      cropBox?: number[];
      croppedImageB64?: string;
    }
  ) => void;
  onReaderTelemetryChange?: (patch: Partial<ReaderTelemetry>) => void;
  onReaderDwellUpdate?: (payload: {
    documentName: string;
    mode: ReaderMode;
    pageNumber: number;
    sectionName: string;
    dwellSeconds: number;
    isVisible: boolean;
    isEligible: boolean;
    mainEntities: string[];
    anchorNodes: string[];
  }) => void;
  canPinToProject?: boolean;
  onPinToProjectBlock?: (block: PinToProjectBlockInput) => void;
}

export const StudentReferenceReader: React.FC<StudentReferenceReaderProps> = ({
  documentName,
  displayTitle,
  sections,
  activeTeacherSection,
  latestTeacherLoc,
  activeBoardItem = null,
  jumpRequest,
  onClose,
  onPinExcerptToBoard,
  onPinPdfCropToBoard,
  onPinFigureToBoard,
  onMarkConceptsLearned,
  onMagicAction,
  onReaderTelemetryChange,
  onReaderDwellUpdate,
  canPinToProject = false,
  onPinToProjectBlock,
}) => {
  const { tx } = useI18n();
  const reqSeq = jumpRequest?.seq ?? 0;

  const { allPages, allFigures } = useMemo(() => {
    const pageMap = new Map<
      string,
      {
        key: string;
        pageNumber: number;
        imageUrl: string;
        section: string;
        sourceFile?: string;
        sourceLabel?: string;
      }
    >();
    const figMap = new Map<string, { fig: VisualFigure; section: string }>();

    for (const sec of sections) {
      for (const pg of sec.page_images || []) {
        if (pg && typeof pg.page_number === "number") {
          const srcFile = pg.source_file || sec.primary_doc_id || "";
          const key = `${srcFile}::${pg.page_number}`;
          if (!pageMap.has(key)) {
            pageMap.set(key, {
              key,
              pageNumber: pg.page_number,
              imageUrl: pg.image_url,
              section: sec.section,
              sourceFile: srcFile || undefined,
              sourceLabel: pg.source_label,
            });
          }
        }
      }
      for (const fig of sec.figures || []) {
        if (fig && fig.figure_id) {
          const fKey = `${fig.source_file || sec.primary_doc_id || ""}::${fig.figure_id}`;
          if (!figMap.has(fKey)) {
            figMap.set(fKey, { fig, section: sec.section });
          }
        }
      }
    }

    const sortedPages = Array.from(pageMap.values()).sort((a, b) => {
      const sa = a.sourceFile || "";
      const sb = b.sourceFile || "";
      if (sa !== sb) return sa.localeCompare(sb);
      return a.pageNumber - b.pageNumber;
    });
    return {
      allPages: sortedPages,
      allFigures: Array.from(figMap.values()),
    };
  }, [sections]);

  const [navOverride, setNavOverride] = useState<{
    forSeq: number;
    manual: boolean;
    mode: ReaderMode;
    section: string;
    pageNumber: number;
    sourceFile?: string;
    sourceFilter?: string;
  } | null>(null);

  const [zoomOverride, setZoomOverride] = useState<{
    forSeq: number;
    value: number;
  } | null>(null);
  const defaultZoomPct =
    typeof jumpRequest?.zoomPct === "number" && Number.isFinite(jumpRequest.zoomPct)
      ? Math.max(50, Math.min(250, Math.round(jumpRequest.zoomPct)))
      : 100;
  const zoomPct =
    zoomOverride && zoomOverride.forSeq === reqSeq
      ? zoomOverride.value
      : defaultZoomPct;
  const setZoomPct = (next: number | ((prev: number) => number)) => {
    const resolved = typeof next === "function" ? next(zoomPct) : next;
    setZoomOverride({ forSeq: reqSeq, value: resolved });
  };

  const [cropMode, setCropMode] = useState<boolean>(false);
  const [dragBox, setDragBox] = useState<number[] | null>(null);
  const [highlightBoxOverride, setHighlightBoxOverride] = useState<{
    forSeq: number;
    value: number[] | null;
  } | null>(null);
  const defaultHighlightBox =
    Array.isArray(jumpRequest?.highlightBox) && jumpRequest.highlightBox.length === 4
      ? jumpRequest.highlightBox
      : null;
  const highlightBox =
    highlightBoxOverride && highlightBoxOverride.forSeq === reqSeq
      ? highlightBoxOverride.value
      : defaultHighlightBox;
  const setHighlightBox = (box: number[] | null) => {
    setHighlightBoxOverride({ forSeq: reqSeq, value: box });
  };

  const [cropQuestion, setCropQuestion] = useState<string>("");
  const [selectedTextOverride, setSelectedTextOverride] = useState<{
    forSeq: number;
    value: string;
  } | null>(null);
  const defaultSelectedText = jumpRequest?.highlightText ?? "";
  const selectedText =
    selectedTextOverride && selectedTextOverride.forSeq === reqSeq
      ? selectedTextOverride.value
      : defaultSelectedText;
  const setSelectedText = (val: string) => {
    setSelectedTextOverride({ forSeq: reqSeq, value: val });
  };
  const [excerptQuestion, setExcerptQuestion] = useState<string>("");
  const [showCustomAsk, setShowCustomAsk] = useState<boolean>(false);

  const pdfWrapRef = useRef<HTMLDivElement | null>(null);
  const pdfImgRef = useRef<HTMLImageElement | null>(null);
  const dragOriginRef = useRef<{ x: number; y: number } | null>(null);

  const matchedItemFig = useMemo(() => {
    if (!activeBoardItem?.figure_id) return null;
    if (activeBoardItem.source_file) {
      const exact = allFigures.find(
        (f) =>
          f.fig.figure_id === activeBoardItem.figure_id &&
          f.fig.source_file === activeBoardItem.source_file
      );
      if (exact) return exact.fig;
    }
    return allFigures.find((f) => f.fig.figure_id === activeBoardItem.figure_id)?.fig || null;
  }, [activeBoardItem, allFigures]);

  const liveBoardPage = activeBoardItem?.page_number ?? matchedItemFig?.page_number ?? null;
  const liveBoardSource =
    activeBoardItem?.source_file || matchedItemFig?.source_file || undefined;
  const liveBoardSection = activeBoardItem?.section_ref || activeTeacherSection;
  const teacherSpotlightBox = useMemo(() => {
    if (!activeBoardItem || !liveBoardPage) return null;
    if (activeBoardItem.crop_box && activeBoardItem.crop_box.length === 4) {
      return activeBoardItem.crop_box;
    }
    if (activeBoardItem.visual_action?.box_2d && activeBoardItem.visual_action.box_2d.length === 4) {
      return activeBoardItem.visual_action.box_2d;
    }
    if (matchedItemFig?.box_2d && matchedItemFig.box_2d.length === 4) {
      return matchedItemFig.box_2d;
    }
    return [180, 60, 420, 940];
  }, [activeBoardItem, liveBoardPage, matchedItemFig]);

  const hasOverride =
    navOverride !== null && navOverride.forSeq === reqSeq && navOverride.manual;
  const fallbackSection =
    jumpRequest?.section || liveBoardSection || activeTeacherSection || sections[0]?.section || "";
  const fallbackSecObj =
    sections.find((s) => s.section === fallbackSection) || sections[0] || null;
  const effectiveSourceFilter = hasOverride
    ? navOverride.sourceFilter || "all"
    : jumpRequest?.sourceFilter || "all";
  const visiblePages = useMemo(
    () =>
      effectiveSourceFilter === "all"
        ? allPages
        : allPages.filter((p) => p.sourceFile === effectiveSourceFilter),
    [allPages, effectiveSourceFilter]
  );
  const fallbackSourceFile =
    jumpRequest?.sourceFile ||
    liveBoardSource ||
    fallbackSecObj?.primary_doc_id ||
    visiblePages[0]?.sourceFile;
  const fallbackPage =
    jumpRequest?.pageNumber ??
    liveBoardPage ??
    fallbackSecObj?.page_images?.[0]?.page_number ??
    visiblePages[0]?.pageNumber ??
    1;
  const defaultMode: ReaderMode =
    jumpRequest?.mode === "markdown"
      ? "markdown"
      : jumpRequest?.mode === "figures"
        ? "figures"
        : allPages.length > 0
          ? "pdf"
          : "markdown";

  const effectiveMode: ReaderMode = hasOverride
    ? navOverride.mode === "pdf" && visiblePages.length === 0
      ? "markdown"
      : navOverride.mode
    : defaultMode;
  const effectiveSection = hasOverride ? navOverride.section : fallbackSection;
  const effectivePageNum = hasOverride ? navOverride.pageNumber : fallbackPage;
  const effectiveSourceFile = hasOverride ? navOverride.sourceFile : fallbackSourceFile;

  const updateNav = (
    patch: Partial<{
      mode: ReaderMode;
      section: string;
      pageNumber: number;
      sourceFile?: string;
      sourceFilter?: string;
    }>
  ) => {
    setNavOverride({
      forSeq: reqSeq,
      manual: true,
      mode: patch.mode ?? effectiveMode,
      section: patch.section ?? effectiveSection,
      pageNumber: patch.pageNumber ?? effectivePageNum,
      sourceFile:
        patch.sourceFile !== undefined ? patch.sourceFile : effectiveSourceFile,
      sourceFilter:
        patch.sourceFilter !== undefined ? patch.sourceFilter : effectiveSourceFilter,
    });
    setHighlightBox(null);
  };

  const currentSecDetail =
    sections.find((s) => s.section === effectiveSection) || sections[0] || null;
  const currentPageIdx = (() => {
    if (effectiveSourceFile) {
      const exactIdx = visiblePages.findIndex(
        (p) => p.pageNumber === effectivePageNum && p.sourceFile === effectiveSourceFile
      );
      if (exactIdx >= 0) return exactIdx;
    }
    return visiblePages.findIndex((p) => p.pageNumber === effectivePageNum);
  })();
  const resolvedPageIdx =
    currentPageIdx >= 0 ? currentPageIdx : visiblePages.length > 0 ? 0 : -1;
  const currentPage = resolvedPageIdx >= 0 ? visiblePages[resolvedPageIdx] : null;

  const resolvedPageNumber = currentPage?.pageNumber ?? effectivePageNum;
  const resolvedSourceFile =
    currentPage?.sourceFile || effectiveSourceFile || "";
  const resolvedSection = currentSecDetail?.section || effectiveSection || "";
  const highlightedTextForTelemetry = truncateTelemetryText(selectedText, 600);
  const activeOverlayBox = dragBox || highlightBox;
  const cropBoxKey =
    activeOverlayBox && activeOverlayBox.length === 4
      ? activeOverlayBox.join(",")
      : "";
  const locationKey = `${documentName}::${effectiveMode}::${resolvedSourceFile}::${resolvedPageNumber}::${resolvedSection}`;

  const onReaderTelemetryRef = useRef(onReaderTelemetryChange);
  const onReaderDwellRef = useRef(onReaderDwellUpdate);

  const dwellMsRef = useRef<number>(0);
  const lastTickAtRef = useRef<number>(0);
  const isDocVisibleRef = useRef<boolean>(
    typeof document !== "undefined" ? !document.hidden : true
  );
  const dwellMetaRef = useRef({
    documentName,
    effectiveMode,
    resolvedPageNumber,
    resolvedSection,
    currentPage,
    currentSecDetail,
    sectionsCount: sections.length,
  });

  useEffect(() => {
    onReaderTelemetryRef.current = onReaderTelemetryChange;
    onReaderDwellRef.current = onReaderDwellUpdate;
    dwellMetaRef.current = {
      documentName,
      effectiveMode,
      resolvedPageNumber,
      resolvedSection,
      currentPage,
      currentSecDetail,
      sectionsCount: sections.length,
    };
  });

  useEffect(() => {
    dwellMsRef.current = 0;
    lastTickAtRef.current = Date.now();
  }, [locationKey]);

  useEffect(() => {
    const parsedCropBox = cropBoxKey
      ? cropBoxKey.split(",").map(Number)
      : null;
    onReaderTelemetryRef.current?.({
      is_open: true,
      mode: effectiveMode,
      page_number: resolvedPageNumber,
      source_file: resolvedSourceFile,
      section: resolvedSection,
      highlighted_text: highlightedTextForTelemetry,
      crop_box: parsedCropBox,
      zoom_pct: zoomPct,
      dwell_seconds: Math.floor(dwellMsRef.current / 1000),
    });
  }, [
    effectiveMode,
    resolvedPageNumber,
    resolvedSourceFile,
    resolvedSection,
    highlightedTextForTelemetry,
    cropBoxKey,
    zoomPct,
  ]);

  useEffect(() => {
    if (lastTickAtRef.current === 0) {
      lastTickAtRef.current = Date.now();
    }
    const handleVisibility = () => {
      isDocVisibleRef.current =
        typeof document !== "undefined" ? !document.hidden : true;
      lastTickAtRef.current = Date.now();
    };
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", handleVisibility);
    }

    const timer = setInterval(() => {
      const now = Date.now();
      const visible =
        typeof document !== "undefined"
          ? !document.hidden && isDocVisibleRef.current
          : isDocVisibleRef.current;
      if (visible) {
        dwellMsRef.current += Math.max(0, now - lastTickAtRef.current);
      }
      lastTickAtRef.current = now;

      const dwellSeconds = Math.floor(dwellMsRef.current / 1000);
      onReaderTelemetryRef.current?.({ dwell_seconds: dwellSeconds });

      const meta = dwellMetaRef.current;
      const sec = meta.currentSecDetail;
      const hasContent =
        meta.effectiveMode === "pdf"
          ? Boolean(meta.currentPage)
          : meta.effectiveMode === "markdown"
            ? (sec?.page_content?.trim().length ?? 0) >= 120
            : false;
      const baseEligible =
        meta.sectionsCount > 0 &&
        sec !== null &&
        hasContent &&
        (!sec.handover || (sec.unlearned_prerequisites?.length ?? 0) > 0);

      onReaderDwellRef.current?.({
        documentName: meta.documentName,
        mode: meta.effectiveMode,
        pageNumber: meta.resolvedPageNumber,
        sectionName: meta.resolvedSection,
        dwellSeconds,
        isVisible: visible,
        isEligible: baseEligible,
        mainEntities: sec?.main_entities || [],
        anchorNodes: sec?.anchor_nodes || [],
      });
    }, 1000);

    return () => {
      clearInterval(timer);
      if (typeof document !== "undefined") {
        document.removeEventListener("visibilitychange", handleVisibility);
      }
      dwellMsRef.current = 0;
    };
  }, []);

  const teacherSec = latestTeacherLoc?.section || activeTeacherSection || "";
  const teacherSecObj = sections.find((s) => s.section === teacherSec) || null;
  const teacherPage =
    latestTeacherLoc?.pageNumber ?? teacherSecObj?.page_images?.[0]?.page_number;
  const teacherSourceFile =
    latestTeacherLoc?.sourceFile ??
    teacherSecObj?.primary_doc_id ??
    teacherSecObj?.page_images?.[0]?.source_file;

  const isAwayFromTeacher =
    (effectiveMode === "pdf" &&
      teacherPage != null &&
      currentPage != null &&
      (currentPage.pageNumber !== teacherPage ||
        (Boolean(teacherSourceFile) && currentPage.sourceFile !== teacherSourceFile))) ||
    (effectiveMode !== "pdf" && Boolean(teacherSec) && effectiveSection !== teacherSec);

  const getNormPoint = (clientX: number, clientY: number) => {
    const el = pdfWrapRef.current;
    if (!el) return null;
    const rect = el.getBoundingClientRect();
    const nx = Math.max(0, Math.min(1000, ((clientX - rect.left) / Math.max(1, rect.width)) * 1000));
    const ny = Math.max(0, Math.min(1000, ((clientY - rect.top) / Math.max(1, rect.height)) * 1000));
    return { x: Math.round(nx), y: Math.round(ny) };
  };

  const handleCropMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!cropMode) return;
    e.preventDefault();
    const pt = getNormPoint(e.clientX, e.clientY);
    if (!pt) return;
    dragOriginRef.current = pt;
    setDragBox([pt.y, pt.x, pt.y + 10, pt.x + 10]);
  };

  const handleCropMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!cropMode || !dragOriginRef.current) return;
    const pt = getNormPoint(e.clientX, e.clientY);
    if (!pt) return;
    const orig = dragOriginRef.current;
    const y1 = Math.min(orig.y, pt.y);
    const x1 = Math.min(orig.x, pt.x);
    const y2 = Math.max(orig.y, pt.y);
    const x2 = Math.max(orig.x, pt.x);
    setDragBox([y1, x1, y2, x2]);
  };

  const handleCropMouseUp = () => {
    if (!cropMode || !dragOriginRef.current) return;
    dragOriginRef.current = null;
    setDragBox((prev) => {
      if (!prev) return null;
      const [y1, x1, y2, x2] = prev;
      if (y2 - y1 < 30 || x2 - x1 < 30) {
        return [
          Math.max(0, y1 - 35),
          Math.max(0, x1 - 55),
          Math.min(1000, y1 + 35),
          Math.min(1000, x1 + 55),
        ];
      }
      return prev;
    });
  };

  const rasterizeCropB64 = (): string | undefined => {
    if (!dragBox) return undefined;
    const img = pdfImgRef.current;
    if (img && img.naturalWidth > 0 && img.naturalHeight > 0) {
      try {
        const [y1, x1, y2, x2] = dragBox;
        const sx = (x1 / 1000) * img.naturalWidth;
        const sy = (y1 / 1000) * img.naturalHeight;
        const sw = Math.max(20, ((x2 - x1) / 1000) * img.naturalWidth);
        const sh = Math.max(20, ((y2 - y1) / 1000) * img.naturalHeight);
        const canvas = document.createElement("canvas");
        canvas.width = Math.min(900, Math.round(sw));
        canvas.height = Math.min(900, Math.round((sh * Math.min(900, Math.round(sw))) / sw));
        const ctx = canvas.getContext("2d");
        if (ctx) {
          ctx.drawImage(img, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height);
          return canvas.toDataURL("image/png");
        }
      } catch (err) {
        console.warn("Could not rasterize PDF crop (CORS fallback uses SVG viewBox):", err);
      }
    }
    return undefined;
  };

  const handleSendCropToBoard = () => {
    if (!currentPage || !dragBox) return;
    const croppedB64 = rasterizeCropB64();
    onPinPdfCropToBoard({
      pageNumber: currentPage.pageNumber,
      imageUrl: currentPage.imageUrl,
      cropBox: dragBox,
      croppedImageB64: croppedB64,
      section: currentPage.section || effectiveSection,
      sourceFile: currentPage.sourceFile,
      question: cropQuestion.trim() || undefined,
    });
    setDragBox(null);
    setCropQuestion("");
    setCropMode(false);
    setShowCustomAsk(false);
  };

  const handleCropMagic = (action: "steps" | "simulate" | "example") => {
    if (!currentPage || !dragBox) return;
    const croppedB64 = rasterizeCropB64();
    if (onMagicAction) {
      onMagicAction(action, {
        section: currentPage.section || effectiveSection,
        pageNumber: currentPage.pageNumber,
        imageUrl: currentPage.imageUrl,
        cropBox: dragBox,
        croppedImageB64: croppedB64,
      });
    }
    setDragBox(null);
    setCropMode(false);
    setShowCustomAsk(false);
  };

  const handleMarkdownSelection = () => {
    if (typeof window === "undefined") return;
    const raw = window.getSelection()?.toString().trim() || "";
    if (raw.length >= 6) {
      setSelectedText(
        raw.length > 900
          ? `${truncateTelemetryText(raw, 897)}...`
          : truncateTelemetryText(raw, 900)
      );
    }
  };

  const handleSendExcerptToBoard = () => {
    if (!selectedText.trim() || !currentSecDetail) return;
    onPinExcerptToBoard({
      markdown: selectedText.trim(),
      section: currentSecDetail.section,
      pageNumber: currentSecDetail.page_images?.[0]?.page_number,
      sourceFile: currentSecDetail.primary_doc_id || currentPage?.sourceFile,
      question: excerptQuestion.trim() || undefined,
    });
    setSelectedText("");
    setExcerptQuestion("");
    setShowCustomAsk(false);
    window.getSelection()?.removeAllRanges();
  };

  const handleExcerptMagic = (action: "steps" | "simulate" | "example") => {
    if (!selectedText.trim() || !currentSecDetail) return;
    if (onMagicAction) {
      onMagicAction(action, {
        markdown: selectedText.trim(),
        section: currentSecDetail.section,
        pageNumber: currentSecDetail.page_images?.[0]?.page_number,
      });
    }
    setSelectedText("");
    setShowCustomAsk(false);
    window.getSelection()?.removeAllRanges();
  };

  return (
    <div data-testid="reader-drawer" className="flex flex-col h-full bg-white">
      {/* Reader Header */}
      <div className="px-3.5 py-2.5 border-b border-[#E2E7F0] bg-[#F8FAFC] space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-7 h-7 rounded-lg bg-[#0B0D12] text-white flex items-center justify-center shrink-0">
              <BookOpen className="w-3.5 h-3.5" strokeWidth={1.75} />
            </div>
            <div className="min-w-0">
              <h3 className="text-xs font-bold text-[#0B0D12] tracking-[-0.01em] truncate">
                {tx("Giáo Trình", "Textbook Reader")}
              </h3>
              <p className="text-[11px] text-[#4B5565] truncate">
                {displayTitle ||
                  (documentName.startsWith("course::")
                    ? tx("Giáo án hợp nhất", "Unified Course Syllabus")
                    : documentName) ||
                  tx("Chưa chọn học liệu", "No document selected")}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            {(hasOverride || isAwayFromTeacher) && (
              <button
                type="button"
                data-testid="reader-sync-btn"
                onClick={() => {
                  setNavOverride(null);
                  if (teacherPage || teacherSec) {
                    updateNav({
                      section: teacherSec || effectiveSection,
                      pageNumber: teacherPage ?? effectivePageNum,
                      sourceFile: teacherSourceFile,
                      sourceFilter: "all",
                      mode: teacherPage && allPages.length > 0 ? "pdf" : "markdown",
                    });
                    setNavOverride(null);
                  }
                }}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] border border-[#BFDBFE] text-[11px] font-semibold text-[#1D4ED8] hover:text-white transition-colors"
                title={tx("Đồng bộ đúng chỗ Thầy đang giảng", "Sync to tutor's active position")}
              >
                <MapPin className="w-3 h-3" strokeWidth={1.75} />
                <span>
                  {teacherPage
                    ? tx(`Đồng bộ (Tr.${teacherPage})`, `Sync (p.${teacherPage})`)
                    : tx("Về mục Thầy", "Sync Section")}
                </span>
              </button>
            )}
            <button
              type="button"
              data-testid="reader-close-btn"
              onClick={onClose}
              title={tx(
                "Đóng Ngăn Giáo Trình để mở rộng Bảng Nháp",
                "Close Reference Reader to widen the Board"
              )}
              className="p-1.5 rounded-lg bg-white border border-[#E2E7F0] text-[#697586] hover:text-[#0B0D12] hover:border-[#CBD5E1] transition-colors"
            >
              <X className="w-4 h-4" strokeWidth={1.75} />
            </button>
          </div>
        </div>

        {/* Sub-mode tabs */}
        <div className="flex flex-wrap items-center justify-between gap-1.5">
          <div className="flex items-center gap-1 p-0.5 rounded-lg bg-[#EEF2F7] border border-[#E2E7F0]">
            {allPages.length > 0 && (
              <button
                type="button"
                data-testid="reader-mode-pdf"
                onClick={() => updateNav({ mode: "pdf" })}
                className={`flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-medium transition-all ${
                  effectiveMode === "pdf"
                    ? "bg-[#0B0D12] text-white"
                    : "text-[#4B5565] hover:text-[#0B0D12]"
                }`}
              >
                <FileText className="w-3 h-3" strokeWidth={1.75} />
                <span>{tx(`Trang PDF (${visiblePages.length})`, `PDF Pages (${visiblePages.length})`)}</span>
              </button>
            )}
            <button
              type="button"
              data-testid="reader-mode-markdown"
              onClick={() => updateNav({ mode: "markdown" })}
              className={`flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-medium transition-all ${
                effectiveMode === "markdown"
                  ? "bg-[#0B0D12] text-white"
                  : "text-[#4B5565] hover:text-[#0B0D12]"
              }`}
            >
              <BookOpen className="w-3 h-3" strokeWidth={1.75} />
              <span>{tx("Markdown & Mục", "Markdown & Text")}</span>
            </button>
            {allFigures.length > 0 && (
              <button
                type="button"
                data-testid="reader-mode-figures"
                onClick={() => updateNav({ mode: "figures" })}
                className={`flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-medium transition-all ${
                  effectiveMode === "figures"
                    ? "bg-[#0B0D12] text-white"
                    : "text-[#4B5565] hover:text-[#0B0D12]"
                }`}
              >
                <ImageIcon className="w-3 h-3" strokeWidth={1.75} />
                <span>{tx(`Kho Hình (${allFigures.length})`, `Figures (${allFigures.length})`)}</span>
              </button>
            )}
          </div>

          {sections.length > 0 && (
            <select
              id="reader-section-select"
              data-testid="reader-section-select"
              name="reader_section"
              value={effectiveSection}
              onChange={(e) => {
                const nextSec = e.target.value;
                const matched = sections.find((s) => s.section === nextSec);
                const firstPg = matched?.page_images?.[0];
                updateNav({
                  section: nextSec,
                  sourceFilter: "all",
                  ...(firstPg
                    ? { pageNumber: firstPg.page_number, sourceFile: firstPg.source_file }
                    : {}),
                });
              }}
              aria-label={tx("Chọn mục trong giáo trình", "Select textbook section")}
              className="max-w-[175px] bg-white border border-[#E2E7F0] rounded-lg px-2 py-1 text-[11px] font-medium text-[#0B0D12] focus:outline-none focus:border-[#2563EB]"
            >
              {sections.map((s) => (
                <option key={s.parent_id || s.section} value={s.section}>
                  {s.section}
                </option>
              ))}
            </select>
          )}
        </div>

        {/* Multi-Source Slice Switcher Bar */}
        {currentSecDetail?.source_slices && currentSecDetail.source_slices.length > 1 && (
          <div className="flex items-center gap-1 overflow-x-auto pb-0.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            <button
              type="button"
              onClick={() =>
                updateNav({
                  sourceFilter: "all",
                  sourceFile: currentPage?.sourceFile || allPages[0]?.sourceFile,
                  section: currentSecDetail.section,
                })
              }
              className={`px-2 py-0.5 rounded-md border text-[10.5px] whitespace-nowrap transition-colors shrink-0 ${
                effectiveSourceFilter === "all"
                  ? "bg-[#0B0D12] text-white border-[#0B0D12] font-semibold"
                  : "bg-white text-[#4B5565] hover:text-[#0B0D12] border-[#E2E7F0]"
              }`}
            >
              {tx(`Tất cả (${allPages.length} tr.)`, `All (${allPages.length} pp.)`)}
            </button>
            {currentSecDetail.source_slices.map((sl, idx) => {
              const isSliceSelected =
                effectiveSourceFilter === sl.doc_id ||
                (effectiveSourceFilter === "all" && currentPage?.sourceFile === sl.doc_id);
              const slicePages = allPages.filter((p) => p.sourceFile === sl.doc_id);
              const roleBadge =
                sl.role === "skeleton"
                  ? tx("Slide", "Slide")
                  : sl.role === "practice"
                    ? tx("Bài tập", "Practice")
                    : tx("Lý thuyết", "Theory");
              return (
                <button
                  key={`${sl.doc_id}_${idx}`}
                  type="button"
                  onClick={() => {
                    const firstPg = slicePages[0];
                    updateNav({
                      sourceFilter: sl.doc_id,
                      sourceFile: sl.doc_id,
                      section: currentSecDetail.section,
                      ...(firstPg
                        ? { mode: "pdf", pageNumber: firstPg.pageNumber }
                        : { mode: "markdown" }),
                    });
                    setDragBox(null);
                  }}
                  title={`${sl.display_name} · ${sl.section}`}
                  className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[10.5px] max-w-[175px] shrink-0 transition-colors ${
                    isSliceSelected
                      ? "bg-[#EFF6FF] text-[#1D4ED8] border-[#93C5FD] font-semibold"
                      : "bg-white text-[#4B5565] hover:text-[#0B0D12] border-[#E2E7F0]"
                  }`}
                >
                  <span className="font-mono text-[9.5px] opacity-80 shrink-0">{roleBadge}</span>
                  <span className="truncate">{sl.display_name}</span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Body */}
      <div className="flex-1 overflow-y-auto p-3.5 space-y-3 bg-[#FAFBFD]">
        {currentSecDetail?.subsections && currentSecDetail.subsections.length > 0 && (
          <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
            <span className="text-[11px] font-semibold text-[#697586] shrink-0">
              {tx("Tiểu mục:", "Subsections:")}
            </span>
            {currentSecDetail.subsections.map((sub, idx) => (
              <button
                key={sub.sub_id || idx}
                type="button"
                onClick={() =>
                  updateNav({
                    section: currentSecDetail.section,
                    ...(sub.source_file ? { sourceFile: sub.source_file, sourceFilter: "all" } : {}),
                    ...(sub.start_page != null && allPages.length > 0
                      ? { mode: "pdf", pageNumber: sub.start_page }
                      : { mode: "markdown" }),
                  })
                }
                className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-lg bg-white hover:bg-[#EFF6FF] border border-[#E2E7F0] hover:border-[#93C5FD] text-[11px] font-medium text-[#0B0D12] hover:text-[#1D4ED8] shrink-0 transition-colors"
                title={
                  sub.start_page != null
                    ? tx(`Nhảy tới Trang ${sub.start_page}`, `Jump to Page ${sub.start_page}`)
                    : sub.title
                }
              >
                <span className="max-w-[140px] truncate">{sub.title}</span>
                {sub.start_page != null && (
                  <span className="text-[11px] font-mono tabular-nums text-[#1D4ED8]">
                    {tx("Tr.", "p.")}{sub.start_page}
                  </span>
                )}
              </button>
            ))}
          </div>
        )}

        {sections.length === 0 ? (
          <div className="h-full min-h-[260px] flex flex-col items-center justify-center text-center p-6 space-y-2 text-[#697586]">
            <Compass className="w-8 h-8 text-[#94A3B8]" strokeWidth={1.5} />
            <p className="text-xs">
              {tx(
                "Hãy chọn một học liệu để mở Giáo trình cầm tay.",
                "Select a document to open the Reference Reader."
              )}
            </p>
          </div>
        ) : effectiveMode === "pdf" && currentPage ? (
          <div className="space-y-2.5">
            {/* PDF Toolbar */}
            <div className="flex flex-wrap items-center justify-between gap-2 p-2 rounded-xl bg-white border border-[#E2E7F0]">
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  data-testid="reader-prev-page"
                  disabled={resolvedPageIdx <= 0}
                  onClick={() => {
                    if (resolvedPageIdx > 0) {
                      const prevPg = visiblePages[resolvedPageIdx - 1];
                      updateNav({
                        pageNumber: prevPg.pageNumber,
                        sourceFile: prevPg.sourceFile,
                        section: prevPg.section,
                      });
                      setDragBox(null);
                    }
                  }}
                  className="p-1 rounded-lg bg-[#F5F7FA] hover:bg-[#EEF2F7] text-[#4B5565] hover:text-[#0B0D12] disabled:opacity-30"
                >
                  <ChevronLeft className="w-3.5 h-3.5" strokeWidth={1.75} />
                </button>
                <select
                  data-testid="reader-page-select"
                  value={currentPage.key}
                  onChange={(e) => {
                    const found = visiblePages.find((p) => p.key === e.target.value);
                    if (found) {
                      updateNav({
                        pageNumber: found.pageNumber,
                        sourceFile: found.sourceFile,
                        section: found.section,
                      });
                    }
                    setDragBox(null);
                  }}
                  aria-label={tx("Chọn trang PDF", "Select PDF page")}
                  className="max-w-[180px] bg-[#F8FAFC] border border-[#E2E7F0] rounded-lg px-2 py-0.5 text-[11px] font-mono tabular-nums text-[#0B0D12]"
                >
                  {visiblePages.map((pg) => (
                    <option key={pg.key} value={pg.key}>
                      {tx("Trang", "Page")} {pg.pageNumber}
                      {pg.sourceLabel ? ` · ${pg.sourceLabel}` : ""}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  data-testid="reader-next-page"
                  disabled={resolvedPageIdx >= visiblePages.length - 1}
                  onClick={() => {
                    if (resolvedPageIdx < visiblePages.length - 1) {
                      const nxtPg = visiblePages[resolvedPageIdx + 1];
                      updateNav({
                        pageNumber: nxtPg.pageNumber,
                        sourceFile: nxtPg.sourceFile,
                        section: nxtPg.section,
                      });
                      setDragBox(null);
                    }
                  }}
                  className="p-1 rounded-lg bg-[#F5F7FA] hover:bg-[#EEF2F7] text-[#4B5565] hover:text-[#0B0D12] disabled:opacity-30"
                >
                  <ChevronRight className="w-3.5 h-3.5" strokeWidth={1.75} />
                </button>
              </div>

              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  data-testid="reader-zoom-btn"
                  onClick={() => setZoomPct((z) => (z === 100 ? 125 : z === 125 ? 150 : 100))}
                  className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[#F5F7FA] hover:bg-[#EEF2F7] border border-[#E2E7F0] text-[11px] font-mono tabular-nums text-[#0B0D12]"
                  title={tx("Đổi mức phóng to trang PDF", "Cycle PDF zoom level")}
                >
                  <ZoomIn className="w-3 h-3 text-[#4B5565]" strokeWidth={1.75} />
                  <span>{zoomPct}%</span>
                </button>
                <button
                  type="button"
                  data-testid="reader-crop-toggle"
                  onClick={() => {
                    setCropMode((v) => !v);
                    setDragBox(null);
                  }}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition-colors ${
                    cropMode
                      ? "bg-[#0B0D12] border-[#0B0D12] text-white"
                      : "bg-[#EFF6FF] hover:bg-[#1D4ED8] border-[#BFDBFE] text-[#1D4ED8] hover:text-white"
                  }`}
                >
                  <Scissors className="w-3.5 h-3.5" strokeWidth={1.75} />
                  <span>{cropMode ? tx("Đang cắt PDF", "Cropping PDF") : tx("Cắt vùng PDF", "Crop PDF")}</span>
                </button>
              </div>
            </div>

            {cropMode && !dragBox && (
              <div className="flex items-center gap-2 px-3 py-1.5 rounded-xl bg-[#EFF6FF] text-[11px] text-[#1E3A8A]">
                <Scissors className="w-3.5 h-3.5 shrink-0 text-[#1D4ED8]" strokeWidth={1.75} />
                <span>
                  {tx(
                    "Kéo chuột khoanh một vùng trên trang sách để hiện thanh Magic Lens.",
                    "Drag across a region on the page to reveal Magic Lens actions."
                  )}
                </span>
              </div>
            )}

            {dragBox && (
              <div className="p-2.5 rounded-xl bg-white border border-[#2563EB] space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#0B0D12]">
                  <span className="font-semibold inline-flex items-center gap-1 text-[#1D4ED8]">
                    <Pin className="w-3.5 h-3.5" strokeWidth={1.75} />
                    <span>{tx(`Trang ${currentPage.pageNumber}`, `Page ${currentPage.pageNumber}`)}</span>
                  </span>
                  <div className="flex flex-wrap items-center gap-1">
                    {onMagicAction && (
                      <>
                        <button
                          type="button"
                          onClick={() => handleCropMagic("steps")}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] text-[#1D4ED8] hover:text-white font-semibold transition-colors"
                        >
                          <Sparkles className="w-3 h-3" strokeWidth={1.75} />
                          <span>{tx("Tách bước", "Break Down")}</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => handleCropMagic("simulate")}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] text-[#1D4ED8] hover:text-white font-semibold transition-colors"
                        >
                          <FlaskConical className="w-3 h-3" strokeWidth={1.75} />
                          <span>{tx("Mô phỏng", "Simulate")}</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => handleCropMagic("example")}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] text-[#1D4ED8] hover:text-white font-semibold transition-colors"
                        >
                          <Lightbulb className="w-3 h-3" strokeWidth={1.75} />
                          <span>{tx("Ví dụ nhỏ", "Example")}</span>
                        </button>
                      </>
                    )}
                    {canPinToProject && onPinToProjectBlock && (
                      <button
                        type="button"
                        data-testid="reader-crop-pin-project-btn"
                        onClick={() => {
                          if (!currentPage || !dragBox) return;
                          onPinToProjectBlock({
                            kind: "figure",
                            title: tx(
                              `Vùng PDF Trang ${currentPage.pageNumber}`,
                              `PDF Crop Page ${currentPage.pageNumber}`
                            ),
                            content:
                              cropQuestion.trim() ||
                              tx(
                                `Vùng trích từ trang ${currentPage.pageNumber} (${currentPage.section || effectiveSection})`,
                                `Cropped figure from page ${currentPage.pageNumber} (${currentPage.section || effectiveSection})`
                              ),
                            source_surface: "reader",
                            section_ref: currentPage.section || effectiveSection,
                            page_number: currentPage.pageNumber,
                            source_file: currentPage.sourceFile || documentName,
                          });
                        }}
                        className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[#F0FDF4] hover:bg-[#15803D] border border-[#BBF7D0] text-[#15803D] hover:text-white font-semibold transition-colors"
                      >
                        <Pin className="w-3 h-3" strokeWidth={1.75} />
                        <span>{tx("Ghim vào Project", "Pin to Project")}</span>
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => setShowCustomAsk((v) => !v)}
                      className="px-2 py-1 rounded-lg bg-[#F8FAFC] text-[#4B5565] hover:text-[#0B0D12] font-medium"
                    >
                      {tx("Hỏi riêng", "Ask")}
                    </button>
                    <button
                      type="button"
                      onClick={() => setDragBox(null)}
                      className="p-1 text-[#697586] hover:text-[#0B0D12]"
                      aria-label={tx("Bỏ chọn vùng cắt", "Clear crop")}
                    >
                      <X className="w-3.5 h-3.5" strokeWidth={1.75} />
                    </button>
                  </div>
                </div>
                {(showCustomAsk || !onMagicAction) && (
                  <div className="flex items-center gap-2">
                    <input
                      id="pdf-crop-question"
                      name="pdf_crop_question"
                      aria-label={tx("Câu hỏi cho vùng cắt PDF", "Question for PDF crop")}
                      type="text"
                      value={cropQuestion}
                      onChange={(e) => setCropQuestion(e.target.value)}
                      placeholder={tx("Ghi chú câu hỏi cho Thầy...", "Ask the tutor about this crop...")}
                      className="flex-1 bg-[#F8FAFC] border border-[#CBD5E1] rounded-lg px-2.5 py-1 text-xs text-[#0B0D12] placeholder-[#525E70] focus:outline-none focus:border-[#2563EB]"
                    />
                    <button
                      type="button"
                      onClick={handleSendCropToBoard}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#1D4ED8] hover:bg-[#1E40AF] text-xs font-semibold text-white shrink-0"
                    >
                      <Pin className="w-3.5 h-3.5" strokeWidth={1.75} />
                      <span>{tx("Đưa lên Bảng", "Pin to Board")}</span>
                    </button>
                  </div>
                )}
              </div>
            )}

            {/* Scrollable zoomed PDF container */}
            <div className="overflow-auto rounded-xl border border-[#CBD5E1] bg-[#E9EEF6] p-2">
              <div
                ref={pdfWrapRef}
                data-testid="reader-pdf-canvas"
                onMouseDown={handleCropMouseDown}
                onMouseMove={handleCropMouseMove}
                onMouseUp={handleCropMouseUp}
                style={{ width: `${zoomPct}%` }}
                className={`relative mx-auto select-none shadow-bezel ${cropMode ? "cursor-crosshair" : ""}`}
              >
                <img
                  ref={pdfImgRef}
                  src={resolveAssetUrl(currentPage.imageUrl)}
                  alt={`${tx("Trang", "Page")} ${currentPage.pageNumber}`}
                  crossOrigin="anonymous"
                  draggable={false}
                  className="w-full h-auto block rounded-lg bg-white"
                />
                {(dragBox ||
                  (!cropMode && highlightBox && highlightBox.length === 4) ||
                  (!cropMode &&
                    liveBoardPage === currentPage.pageNumber &&
                    (!liveBoardSource || liveBoardSource === currentPage.sourceFile) &&
                    teacherSpotlightBox)) && (
                  <svg
                    viewBox="0 0 1000 1000"
                    preserveAspectRatio="none"
                    className="absolute inset-0 w-full h-full pointer-events-none"
                  >
                    {!dragBox &&
                      !cropMode &&
                      highlightBox &&
                      highlightBox.length === 4 && (
                      <rect
                        data-testid="reader-programmatic-highlight-box"
                        x={highlightBox[1]}
                        y={highlightBox[0]}
                        width={Math.max(10, highlightBox[3] - highlightBox[1])}
                        height={Math.max(10, highlightBox[2] - highlightBox[0])}
                        rx="8"
                        fill="rgba(245, 158, 11, 0.18)"
                        stroke="#D97706"
                        strokeWidth="5"
                      />
                    )}
                    {!dragBox &&
                      liveBoardPage === currentPage.pageNumber &&
                      (!liveBoardSource || liveBoardSource === currentPage.sourceFile) &&
                      teacherSpotlightBox && (
                      <rect
                        x={teacherSpotlightBox[1]}
                        y={teacherSpotlightBox[0]}
                        width={Math.max(10, teacherSpotlightBox[3] - teacherSpotlightBox[1])}
                        height={Math.max(10, teacherSpotlightBox[2] - teacherSpotlightBox[0])}
                        rx="10"
                        fill="rgba(37, 99, 235, 0.10)"
                        stroke="#2563EB"
                        strokeWidth="5"
                      />
                    )}
                    {dragBox && (
                      <rect
                        x={dragBox[1]}
                        y={dragBox[0]}
                        width={Math.max(10, dragBox[3] - dragBox[1])}
                        height={Math.max(10, dragBox[2] - dragBox[0])}
                        rx="8"
                        fill="rgba(29, 78, 216, 0.16)"
                        stroke="#1D4ED8"
                        strokeWidth="6"
                        strokeDasharray="12 6"
                      />
                    )}
                  </svg>
                )}
              </div>
            </div>
          </div>
        ) : effectiveMode === "figures" ? (
          <div className="space-y-3">
            {allFigures.map(({ fig, section }) => (
              <div
                key={`${fig.source_file || ""}::${fig.figure_id}`}
                className="p-3 rounded-xl bg-white border border-[#E2E7F0] space-y-2"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-xs font-bold text-[#0B0D12]">{fig.title}</div>
                    <div className="text-[11px] text-[#697586]">
                      {section}
                      {fig.source_label ? ` · ${fig.source_label}` : ""}
                      {fig.page_number ? ` · ${tx(`Trang ${fig.page_number}`, `Page ${fig.page_number}`)}` : ""}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    {canPinToProject && onPinToProjectBlock && (
                      <button
                        type="button"
                        data-testid={`reader-figure-pin-project-${fig.figure_id}`}
                        onClick={() =>
                          onPinToProjectBlock({
                            kind: "figure",
                            title: fig.title,
                            content: fig.caption || fig.title,
                            source_surface: "reader",
                            section_ref: section,
                            page_number: fig.page_number ?? null,
                            source_file: fig.source_file || documentName,
                          })
                        }
                        className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[#F0FDF4] hover:bg-[#15803D] border border-[#BBF7D0] text-[11px] font-semibold text-[#15803D] hover:text-white transition-colors"
                      >
                        <Pin className="w-3 h-3" strokeWidth={1.75} />
                        <span>{tx("Ghim Project", "Pin to Project")}</span>
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => onPinFigureToBoard(fig, section)}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] border border-[#BFDBFE] text-[11px] font-semibold text-[#1D4ED8] hover:text-white shrink-0 transition-colors"
                    >
                      <Pin className="w-3 h-3" strokeWidth={1.75} />
                      <span>{tx("Ghim lên Bảng", "Pin to Board")}</span>
                    </button>
                  </div>
                </div>
                {fig.image_url && (
                  <img
                    src={resolveAssetUrl(fig.image_url)}
                    alt={fig.title}
                    className="w-full max-h-[220px] object-contain rounded-lg bg-[#F8FAFC]"
                  />
                )}
              </div>
            ))}
          </div>
        ) : (
          currentSecDetail && (
            <div className="space-y-3">
              {selectedText && (
                <div
                  data-testid="reader-excerpt-banner"
                  className="sticky top-0 z-10 p-3 rounded-xl bg-white border border-[#2563EB] shadow-popover space-y-2"
                >
                  <div className="flex items-start justify-between gap-2 text-[11px] text-[#0B0D12]">
                    <span className="line-clamp-2 italic text-[#4B5565]">
                      &ldquo;{selectedText}&rdquo;
                    </span>
                    <button
                      type="button"
                      data-testid="reader-clear-excerpt-btn"
                      aria-label={tx("Bỏ đoạn đang chọn", "Clear excerpt")}
                      onClick={() => setSelectedText("")}
                      className="text-[#697586] hover:text-[#0B0D12] shrink-0"
                    >
                      <X className="w-3.5 h-3.5" strokeWidth={1.75} />
                    </button>
                  </div>
                  {(onMagicAction || (canPinToProject && onPinToProjectBlock)) && (
                    <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                      {onMagicAction && (
                        <>
                          <button
                            type="button"
                            onClick={() => handleExcerptMagic("steps")}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] text-[#1D4ED8] hover:text-white font-semibold transition-colors"
                          >
                            <Sparkles className="w-3 h-3" strokeWidth={1.75} />
                            <span>{tx("Tách bước", "Break Down")}</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => handleExcerptMagic("simulate")}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] text-[#1D4ED8] hover:text-white font-semibold transition-colors"
                          >
                            <FlaskConical className="w-3 h-3" strokeWidth={1.75} />
                            <span>{tx("Mô phỏng", "Simulate")}</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => handleExcerptMagic("example")}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#EFF6FF] hover:bg-[#1D4ED8] text-[#1D4ED8] hover:text-white font-semibold transition-colors"
                          >
                            <Lightbulb className="w-3 h-3" strokeWidth={1.75} />
                            <span>{tx("Ví dụ nhỏ", "Example")}</span>
                          </button>
                        </>
                      )}
                      {canPinToProject && onPinToProjectBlock && (
                        <button
                          type="button"
                          data-testid="reader-excerpt-pin-project-btn"
                          onClick={() => {
                            if (!selectedText.trim() || !currentSecDetail) return;
                            onPinToProjectBlock({
                              kind: "excerpt",
                              title: truncateTelemetryText(selectedText.trim(), 60),
                              content: selectedText.trim(),
                              source_surface: "reader",
                              section_ref: currentSecDetail.section,
                              page_number: currentSecDetail.page_images?.[0]?.page_number ?? null,
                              source_file:
                                currentSecDetail.primary_doc_id ||
                                currentPage?.sourceFile ||
                                documentName,
                            });
                            setSelectedText("");
                            window.getSelection()?.removeAllRanges();
                          }}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#F0FDF4] hover:bg-[#15803D] border border-[#BBF7D0] text-[#15803D] hover:text-white font-semibold transition-colors"
                        >
                          <Pin className="w-3 h-3" strokeWidth={1.75} />
                          <span>{tx("Ghim Project", "Pin to Project")}</span>
                        </button>
                      )}
                      {onMagicAction && (
                        <button
                          type="button"
                          onClick={() => setShowCustomAsk((v) => !v)}
                          className="ml-auto px-2 py-1 rounded-lg bg-[#F8FAFC] text-[#4B5565] hover:text-[#0B0D12] font-medium"
                        >
                          {tx("Hỏi riêng", "Ask")}
                        </button>
                      )}
                    </div>
                  )}
                  {(showCustomAsk || !onMagicAction) && (
                    <div className="flex items-center gap-2">
                      <input
                        id="markdown-excerpt-question"
                        name="markdown_excerpt_question"
                        aria-label={tx("Câu hỏi cho đoạn trích dẫn", "Question for selected excerpt")}
                        type="text"
                        value={excerptQuestion}
                        onChange={(e) => setExcerptQuestion(e.target.value)}
                        placeholder={tx("Hỏi Thầy về đoạn vừa chọn...", "Ask tutor about selection...")}
                        className="flex-1 bg-[#F8FAFC] border border-[#CBD5E1] rounded-lg px-2.5 py-1 text-xs text-[#0B0D12] placeholder-[#525E70] focus:outline-none focus:border-[#2563EB]"
                      />
                      <button
                        type="button"
                        onClick={handleSendExcerptToBoard}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[#1D4ED8] hover:bg-[#1E40AF] text-[11px] font-semibold text-white shrink-0"
                      >
                        <Pin className="w-3.5 h-3.5" strokeWidth={1.75} />
                        <span>{tx("Đưa lên Bảng", "Pin to Board")}</span>
                      </button>
                    </div>
                  )}
                </div>
              )}

              {activeBoardItem && (activeBoardItem.narration || activeBoardItem.title || activeBoardItem.markdown) && (
                <div className="px-3 py-2 rounded-xl bg-[#EFF6FF] text-[11px] text-[#1E3A8A] flex items-center gap-2">
                  <MapPin className="w-3.5 h-3.5 text-[#1D4ED8] shrink-0" strokeWidth={1.75} />
                  <span className="truncate">
                    {tx("Đang đối chiếu", "Cross-referencing")}
                    {activeBoardItem.step_no ? tx(` Bước ${activeBoardItem.step_no}`, ` Step ${activeBoardItem.step_no}`) : ""}:{" "}
                    <strong>{activeBoardItem.title || activeBoardItem.note || activeBoardItem.narration}</strong>
                  </span>
                </div>
              )}

              {currentSecDetail.unlearned_prerequisites.length > 0 && (
                <div className="flex flex-wrap items-center justify-between gap-2 p-2.5 rounded-xl bg-[#EFF6FF] text-[11px]">
                  <span className="text-[#1E3A8A] font-medium">
                    {tx("Kiến thức nền liên quan:", "Related prerequisites:")}{" "}
                    {currentSecDetail.unlearned_prerequisites.join(", ")}
                  </span>
                  <button
                    type="button"
                    onClick={() => onMarkConceptsLearned(currentSecDetail.unlearned_prerequisites)}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-white hover:bg-[#0B0D12] text-[#1D4ED8] hover:text-white font-semibold transition-colors"
                  >
                    <Check className="w-3 h-3" strokeWidth={2} />
                    <span>{tx("Đã biết", "Mark Known")}</span>
                  </button>
                </div>
              )}

              <div
                data-testid="reader-markdown-body"
                onMouseUp={handleMarkdownSelection}
                className="p-4 rounded-xl bg-white border border-[#E2E7F0] text-xs text-[#0B0D12] select-text"
              >
                <FormattedContent
                  content={currentSecDetail.page_content}
                  highlights={
                    selectedText.trim().length >= 3
                      ? [selectedText.trim()]
                      : undefined
                  }
                />
              </div>
            </div>
          )
        )}
      </div>
    </div>
  );
};
