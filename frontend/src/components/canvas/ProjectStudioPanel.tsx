import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Columns2,
  Download,
  Eye,
  FileText,
  FolderKanban,
  HelpCircle,
  History,
  Layers,
  Loader2,
  PenLine,
  Pin,
  Plus,
  RefreshCw,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { useI18n } from "../../i18n";
import type {
  CourseModeState,
  CourseProjectState,
  CriterionReviewResult,
  DeliverableCitation,
  DisciplineCategory,
  KnowledgeGraphData,
  MilestoneConceptBadge,
  ProjectBuildingBlock,
  ProjectDeliverable,
  ProjectMilestone,
  ProjectStudioTelemetry,
  ProjectStudioWorkspace,
  ProjectSubmissionRevision,
  SectionDetail,
} from "../../types";
import { FormattedContent } from "../common/FormattedContent";
import { KatexMath } from "../common/KatexMath";
import {
  getDisciplineShortLabel,
  resolveEffectiveDisciplineCategory,
  resolveProjectTemplateConfig,
} from "../../utils/stage2CourseState";
import { truncateTelemetryText } from "../../utils/workspaceTelemetry";

export interface HighlightedProjectCriterionState {
  milestone_id: string;
  criterion_index?: number | null;
  criterion_text?: string;
  socratic_question: string;
}

export interface ProjectChapterJumpTarget {
  chapterName?: string;
  sectionName?: string;
  sourceFile?: string;
  pageNumber?: number;
  openReader?: boolean;
  milestoneId?: string;
  focusConcept?: string;
}

interface ProjectStudioPanelProps {
  courseId: string;
  courseTitle?: string;
  modeState?: CourseModeState | null;
  projectState?: CourseProjectState | null;
  workspaceOverride?: ProjectStudioWorkspace | null;
  disciplineCategory?: DisciplineCategory | null;
  sections?: SectionDetail[];
  selectedDocument?: string;
  selectedSection?: string;
  graphData?: KnowledgeGraphData | null;
  activeMilestoneId?: string;
  onSelectMilestone?: (milestoneId: string) => void;
  highlightedCriterion?: HighlightedProjectCriterionState | null;
  onClearHighlightedCriterion?: () => void;
  onOpenProjectPanel?: () => void;
  onToggleProject?: (enabled: boolean) => Promise<void> | void;
  onSyncWorkspace?: () => Promise<void> | void;
  onSaveDraft?: (
    milestoneId: string,
    deliverableId: string,
    draftContent: string,
    citations: DeliverableCitation[],
    opts?: { flush?: boolean; courseId?: string; projectId?: string }
  ) => Promise<void> | void;
  onSubmitDeliverable?: (
    milestoneId: string,
    deliverableId: string,
    draftContent: string,
    citations: DeliverableCitation[]
  ) => Promise<ProjectSubmissionRevision | null | void> | void;
  onRemoveBuildingBlock?: (blockId: string) => Promise<void> | void;
  onExportPortfolio?: () => Promise<void> | void;
  onJumpToChapter?: (target: ProjectChapterJumpTarget) => void;
  onTelemetryChange?: (telemetry: ProjectStudioTelemetry | null) => void;
  onDraftDirtyChange?: (deliverableId: string, draftContent: string | null) => void;
}

function formatBlockInsertMarkdown(block: ProjectBuildingBlock, isEn: boolean): string {
  const parts: string[] = [];
  const headerLoc = [
    block.section_ref || "",
    block.page_number != null ? `${isEn ? "p." : "Tr."}${block.page_number}` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  if (block.kind === "formula" && block.latex?.trim()) {
    parts.push(`$$`);
    parts.push(block.latex.trim());
    parts.push(`$$`);
    if (block.content?.trim()) {
      parts.push(`*${block.title || (isEn ? "Formula" : "Công thức")}${headerLoc ? ` (${headerLoc})` : ""}:* ${block.content.trim()}`);
    }
  } else if (block.kind === "diagram" && block.diagram_spec?.trim()) {
    parts.push(`**${block.title || (isEn ? "Diagram" : "Sơ đồ")}${headerLoc ? ` (${headerLoc})` : ""}**`);
    if (block.content?.trim()) parts.push(block.content.trim());
    parts.push("```json");
    parts.push(block.diagram_spec.trim());
    parts.push("```");
  } else {
    const label = block.title || (isEn ? "Pinned Reference" : "Tư liệu tham khảo");
    const locSuffix = headerLoc ? ` (${headerLoc})` : "";
    const body = (block.content || block.latex || "").trim();
    parts.push(`> **${label}${locSuffix}:** ${body}`);
  }
  return parts.join("\n");
}

function formatRevisionTime(ms: number, lang: "vi" | "en"): string {
  if (!ms || !Number.isFinite(ms)) return "";
  try {
    return new Date(ms).toLocaleTimeString(lang === "en" ? "en-US" : "vi-VN", {
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "";
  }
}

export const ProjectStudioPanel: React.FC<ProjectStudioPanelProps> = ({
  courseId,
  courseTitle,
  modeState = null,
  projectState = null,
  workspaceOverride = null,
  disciplineCategory = null,
  selectedDocument = "",
  selectedSection = "",
  graphData = null,
  activeMilestoneId = "",
  onSelectMilestone,
  highlightedCriterion = null,
  onClearHighlightedCriterion,
  onOpenProjectPanel,
  onToggleProject,
  onSyncWorkspace,
  onSaveDraft,
  onSubmitDeliverable,
  onRemoveBuildingBlock,
  onExportPortfolio,
  onJumpToChapter,
  onTelemetryChange,
  onDraftDirtyChange,
}) => {
  const { lang, tx } = useI18n();
  const isEn = lang === "en";

  const workspace = workspaceOverride ?? projectState?.workspace ?? null;
  const isEnabled = Boolean(projectState?.enabled);
  const isFrozen = Boolean(projectState?.frozen);
  const effectiveDiscipline =
    disciplineCategory ??
    workspace?.discipline ??
    resolveEffectiveDisciplineCategory(modeState);

  const milestones = useMemo(
    () =>
      [...(workspace?.milestones || [])].sort(
        (a, b) => (a.order_index ?? 0) - (b.order_index ?? 0)
      ),
    [workspace]
  );

  const selectedMilestone: ProjectMilestone | null = useMemo(() => {
    if (milestones.length === 0) return null;
    if (activeMilestoneId) {
      const hit = milestones.find((m) => m.milestone_id === activeMilestoneId);
      if (hit) return hit;
    }
    if (workspace?.active_milestone_id) {
      const hit = milestones.find((m) => m.milestone_id === workspace.active_milestone_id);
      if (hit) return hit;
    }
    return milestones[0];
  }, [activeMilestoneId, milestones, workspace]);

  const [selectedDeliverableId, setSelectedDeliverableId] = useState<string>("");
  const activeDeliverable: ProjectDeliverable | null = useMemo(() => {
    const delivs = selectedMilestone?.deliverables || [];
    if (delivs.length === 0) return null;
    if (selectedDeliverableId) {
      const hit = delivs.find((d) => d.deliverable_id === selectedDeliverableId);
      if (hit) return hit;
    }
    return delivs[0];
  }, [selectedDeliverableId, selectedMilestone]);

  const [editorMode, setEditorMode] = useState<"write" | "split" | "preview">("write");
  const [briefTab, setBriefTab] = useState<"brief" | "criteria">("brief");
  const [blocksShelfMode, setBlocksShelfMode] = useState<"auto" | "open" | "closed">("auto");
  const [showRevisionSnapshot, setShowRevisionSnapshot] = useState<boolean>(false);
  const [showConceptWall, setShowConceptWall] = useState<boolean>(false);
  const [expandedMetCriteria, setExpandedMetCriteria] = useState<Record<number, boolean>>({});
  const [editorState, setEditorState] = useState<{
    key: string;
    text: string;
    citations: DeliverableCitation[];
    saveStatus: "idle" | "saving" | "saved" | "error";
  } | null>(null);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [isSyncing, setIsSyncing] = useState<boolean>(false);
  const [isExporting, setIsExporting] = useState<boolean>(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [inspectedRevisionId, setInspectedRevisionId] = useState<string>("");

  // Citation quick-add state
  const [isAddingCitation, setIsAddingCitation] = useState<boolean>(false);
  const [citSection, setCitSection] = useState<string>("");
  const [citPage, setCitPage] = useState<string>("");
  const [citQuote, setCitQuote] = useState<string>("");

  interface PendingAutosave {
    key: string;
    courseId: string;
    projectId: string;
    milestoneId: string;
    deliverableId: string;
    draft: string;
    citations: DeliverableCitation[];
    timer: ReturnType<typeof setTimeout> | null;
  }

  const effectiveCourseId = workspace?.course_id || courseId || "";
  const pendingAutosaveRef = useRef<PendingAutosave | null>(null);
  const onSaveDraftRef = useRef(onSaveDraft);
  const onDraftDirtyChangeRef = useRef(onDraftDirtyChange);
  const isMountedRef = useRef<boolean>(true);
  const currentCourseIdRef = useRef<string>(effectiveCourseId);
  const citSeqRef = useRef<number>(0);

  useEffect(() => {
    currentCourseIdRef.current = effectiveCourseId;
  }, [effectiveCourseId]);

  useEffect(() => {
    onSaveDraftRef.current = onSaveDraft;
    onDraftDirtyChangeRef.current = onDraftDirtyChange;
  }, [onSaveDraft, onDraftDirtyChange]);

  const delivServerKey = activeDeliverable
    ? `${effectiveCourseId}::${workspace?.project_id || ""}::${selectedMilestone?.milestone_id || ""}::${activeDeliverable.deliverable_id}`
    : "";
  const isUsingLocalEditor = Boolean(editorState && editorState.key === delivServerKey);
  const draftText = isUsingLocalEditor
    ? editorState!.text
    : activeDeliverable?.draft_content || "";
  const citations = isUsingLocalEditor
    ? editorState!.citations
    : activeDeliverable?.citations || [];
  const saveStatus = isUsingLocalEditor ? editorState!.saveStatus : "idle";

  const flushPendingAutosave = useCallback((): Promise<void> => {
    const pending = pendingAutosaveRef.current;
    if (!pending) return Promise.resolve();
    pendingAutosaveRef.current = null;
    if (pending.timer) {
      clearTimeout(pending.timer);
    }
    const saveFn = onSaveDraftRef.current;
    if (!saveFn) return Promise.resolve();
    return Promise.resolve(
      saveFn(
        pending.milestoneId,
        pending.deliverableId,
        pending.draft,
        pending.citations,
        {
          flush: true,
          courseId: pending.courseId,
          projectId: pending.projectId,
        }
      )
    )
      .then(() => {
        if (
          isMountedRef.current &&
          currentCourseIdRef.current === pending.courseId &&
          (!pendingAutosaveRef.current || pendingAutosaveRef.current.key !== pending.key)
        ) {
          onDraftDirtyChangeRef.current?.(
            `${pending.milestoneId}::${pending.deliverableId}`,
            null
          );
        }
        if (isMountedRef.current) {
          setEditorState((prev) =>
            prev && prev.key === pending.key ? { ...prev, saveStatus: "saved" } : prev
          );
        }
      })
      .catch(() => {
        if (isMountedRef.current) {
          setEditorState((prev) =>
            prev && prev.key === pending.key ? { ...prev, saveStatus: "error" } : prev
          );
        }
      });
  }, []);

  const prevDelivServerKeyRef = useRef<string>(delivServerKey);
  useEffect(() => {
    if (prevDelivServerKeyRef.current !== delivServerKey) {
      prevDelivServerKeyRef.current = delivServerKey;
      void flushPendingAutosave();
    }
  }, [delivServerKey, flushPendingAutosave]);

  // Flush any pending autosave on unmount (tab switch, Jump to Chapter, panel close)
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      void flushPendingAutosave();
    };
  }, [flushPendingAutosave]);

  const orderedRevisions = useMemo(() => {
    const revs = selectedMilestone?.revisions || [];
    return [...revs].sort((a, b) => (a.version ?? 0) - (b.version ?? 0));
  }, [selectedMilestone]);

  const activeRevision: ProjectSubmissionRevision | null = useMemo(() => {
    if (orderedRevisions.length === 0) return null;
    if (inspectedRevisionId) {
      const hit = orderedRevisions.find((r) => r.revision_id === inspectedRevisionId);
      if (hit) return hit;
    }
    return orderedRevisions[orderedRevisions.length - 1];
  }, [inspectedRevisionId, orderedRevisions]);

  const templateConfig = useMemo(
    () =>
      resolveProjectTemplateConfig(
        effectiveDiscipline,
        selectedMilestone?.template_kind,
        lang
      ),
    [effectiveDiscipline, lang, selectedMilestone]
  );

  // Derive concept readiness badges from milestone.concept_badges, or synthesize from graphData
  const resolvedConceptBadges = useMemo<MilestoneConceptBadge[]>(() => {
    if (!selectedMilestone) return [];
    if (selectedMilestone.concept_badges && selectedMilestone.concept_badges.length > 0) {
      return selectedMilestone.concept_badges;
    }
    const reqIds = selectedMilestone.required_concept_ids || [];
    if (reqIds.length === 0) return [];
    const nodeMap = new Map(
      (graphData?.nodes || []).map((n) => [n.id.toLowerCase(), n])
    );
    return reqIds.map((cid) => {
      const node = nodeMap.get(cid.toLowerCase());
      const status = node?.has_misconception
        ? "has_misconception"
        : node?.learned
          ? "learned"
          : "unlearned";
      return {
        concept_id: cid,
        label: node?.label || cid,
        status,
        misconception_detail: node?.misconception_detail || "",
      };
    });
  }, [graphData, selectedMilestone]);

  // Emit live Stage 3 telemetry whenever milestone, deliverable, draft length, submissions, or blocks change
  const buildingBlocks = useMemo(
    () => workspace?.building_blocks || [],
    [workspace]
  );
  const unmetCriteriaCount = useMemo(() => {
    if (!selectedMilestone) return 0;
    const criteriaRes = activeRevision?.criteria_results;
    if (criteriaRes && criteriaRes.length > 0) {
      return criteriaRes.filter((c) => c.status !== "met").length;
    }
    return selectedMilestone.status === "completed"
      ? 0
      : (selectedMilestone.acceptance_criteria || []).length;
  }, [activeRevision, selectedMilestone]);

  useEffect(() => {
    if (!onTelemetryChange) return;
    if (!workspace || !isEnabled) {
      onTelemetryChange(null);
      return;
    }
    onTelemetryChange({
      active_milestone_id: selectedMilestone?.milestone_id ?? null,
      active_milestone_status: selectedMilestone?.status ?? null,
      active_deliverable_id: activeDeliverable?.deliverable_id ?? null,
      draft_char_count: draftText.length,
      submission_count: orderedRevisions.length,
      pinned_blocks_count: buildingBlocks.length,
      unmet_criteria_count: unmetCriteriaCount,
      linked_chapter: selectedMilestone?.linked_chapter || "",
    });
  }, [
    activeDeliverable?.deliverable_id,
    buildingBlocks.length,
    draftText.length,
    isEnabled,
    onTelemetryChange,
    orderedRevisions.length,
    selectedMilestone?.linked_chapter,
    selectedMilestone?.milestone_id,
    selectedMilestone?.status,
    unmetCriteriaCount,
    workspace,
  ]);

  const scheduleAutosave = (nextDraft: string, nextCitations: DeliverableCitation[]) => {
    if (!selectedMilestone || !activeDeliverable || !onSaveDraft) return;
    const msId = selectedMilestone.milestone_id;
    const delivId = activeDeliverable.deliverable_id;
    const schedCourseId = workspace?.course_id || courseId || "";
    const schedProjectId = workspace?.project_id || "";
    const targetKey = delivServerKey;
    const dirtyKey = `${msId}::${delivId}`;
    onDraftDirtyChangeRef.current?.(dirtyKey, nextDraft);
    setEditorState({
      key: targetKey,
      text: nextDraft,
      citations: nextCitations,
      saveStatus: "saving",
    });
    const existingPending = pendingAutosaveRef.current;
    if (existingPending) {
      if (existingPending.key !== targetKey) {
        void flushPendingAutosave();
      } else if (existingPending.timer) {
        clearTimeout(existingPending.timer);
      }
    }
    const pendingEntry: PendingAutosave = {
      key: targetKey,
      courseId: schedCourseId,
      projectId: schedProjectId,
      milestoneId: msId,
      deliverableId: delivId,
      draft: nextDraft,
      citations: nextCitations,
      timer: null,
    };
    pendingEntry.timer = setTimeout(() => {
      if (pendingAutosaveRef.current === pendingEntry) {
        pendingAutosaveRef.current = null;
      }
      void Promise.resolve(
        onSaveDraftRef.current?.(msId, delivId, nextDraft, nextCitations, {
          courseId: schedCourseId,
          projectId: schedProjectId,
        })
      )
        .then(() => {
          if (
            isMountedRef.current &&
            currentCourseIdRef.current === schedCourseId &&
            (!pendingAutosaveRef.current || pendingAutosaveRef.current.key !== targetKey)
          ) {
            onDraftDirtyChangeRef.current?.(dirtyKey, null);
          }
          if (isMountedRef.current) {
            setEditorState((prev) =>
              prev && prev.key === targetKey ? { ...prev, saveStatus: "saved" } : prev
            );
          }
        })
        .catch(() => {
          if (isMountedRef.current) {
            setEditorState((prev) =>
              prev && prev.key === targetKey ? { ...prev, saveStatus: "error" } : prev
            );
          }
        });
    }, 550);
    pendingAutosaveRef.current = pendingEntry;
  };

  const handleDraftChange = (val: string) => {
    setEditorState({
      key: delivServerKey,
      text: val,
      citations,
      saveStatus: onSaveDraft ? "saving" : "idle",
    });
    scheduleAutosave(val, citations);
  };

  const handleApplyTemplate = () => {
    const nextDraft = draftText.trim()
      ? `${draftText.trim()}\n\n${templateConfig.starterMarkdown}`
      : templateConfig.starterMarkdown;
    setEditorState({
      key: delivServerKey,
      text: nextDraft,
      citations,
      saveStatus: onSaveDraft ? "saving" : "idle",
    });
    scheduleAutosave(nextDraft, citations);
  };

  const handleInsertBuildingBlock = (block: ProjectBuildingBlock) => {
    const snippet = formatBlockInsertMarkdown(block, isEn);
    const nextDraft = draftText.trim() ? `${draftText.trim()}\n\n${snippet}` : snippet;
    let nextCitations = citations;
    if (block.section_ref || block.page_number != null) {
      const alreadyCited = citations.some(
        (c) =>
          c.section_name === block.section_ref &&
          c.page_number === (block.page_number ?? null) &&
          c.quote === (block.content || block.title)
      );
      if (!alreadyCited) {
        citSeqRef.current += 1;
        nextCitations = [
          ...citations,
          {
            citation_id: `cit_blk_${citSeqRef.current}_${citations.length + 1}`,
            source_file: block.source_file || selectedDocument || "",
            section_name: block.section_ref || selectedSection || "",
            page_number: block.page_number ?? null,
            quote: truncateTelemetryText(block.content || block.title || "", 220),
          },
        ];
      }
    }
    setEditorState({
      key: delivServerKey,
      text: nextDraft,
      citations: nextCitations,
      saveStatus: onSaveDraft ? "saving" : "idle",
    });
    setEditorMode("write");
    scheduleAutosave(nextDraft, nextCitations);
  };

  const handleAddCitation = (e: React.FormEvent) => {
    e.preventDefault();
    const sec = citSection.trim() || selectedSection || selectedMilestone?.linked_chapter || "";
    const parsedPage = citPage.trim() ? Number(citPage.trim()) : null;
    const validPage =
      parsedPage !== null && Number.isFinite(parsedPage) && parsedPage > 0
        ? Math.trunc(parsedPage)
        : null;
    const quote = citQuote.trim();
    if (!sec && !quote) return;
    citSeqRef.current += 1;
    const newCit: DeliverableCitation = {
      citation_id: `cit_add_${citSeqRef.current}_${citations.length + 1}`,
      source_file: selectedDocument || "",
      section_name: sec,
      page_number: validPage,
      quote,
    };
    const nextCitations = [...citations, newCit];
    setEditorState({
      key: delivServerKey,
      text: draftText,
      citations: nextCitations,
      saveStatus: onSaveDraft ? "saving" : "idle",
    });
    setCitSection("");
    setCitPage("");
    setCitQuote("");
    setIsAddingCitation(false);
    scheduleAutosave(draftText, nextCitations);
  };

  const handleRemoveCitation = (citationId: string) => {
    const nextCitations = citations.filter((c) => c.citation_id !== citationId);
    setEditorState({
      key: delivServerKey,
      text: draftText,
      citations: nextCitations,
      saveStatus: onSaveDraft ? "saving" : "idle",
    });
    scheduleAutosave(draftText, nextCitations);
  };

  const handleSubmit = async () => {
    if (!selectedMilestone || !activeDeliverable || !onSubmitDeliverable || isSubmitting) {
      return;
    }
    if (!draftText.trim()) {
      setActionError(
        tx(
          "Vui lòng nhập nội dung bài làm trước khi nộp nghiệm thu.",
          "Write your deliverable content before submitting for review."
        )
      );
      return;
    }
    setActionError(null);
    setIsSubmitting(true);
    await flushPendingAutosave();
    const targetKey = delivServerKey;
    const submitCourseId = workspace?.course_id || courseId || "";
    const msId = selectedMilestone.milestone_id;
    const delivId = activeDeliverable.deliverable_id;
    try {
      const rev = await onSubmitDeliverable(
        msId,
        delivId,
        draftText,
        citations
      );
      if (isMountedRef.current && currentCourseIdRef.current === submitCourseId) {
        onDraftDirtyChangeRef.current?.(`${msId}::${delivId}`, null);
      }
      setEditorState((prev) =>
        prev && prev.key === targetKey
          ? { ...prev, saveStatus: "saved" }
          : { key: targetKey, text: draftText, citations, saveStatus: "saved" }
      );
      if (rev && typeof rev === "object" && "revision_id" in rev && rev.revision_id) {
        setInspectedRevisionId(rev.revision_id);
      } else {
        setInspectedRevisionId("");
      }
    } catch (err: unknown) {
      setActionError(
        err instanceof Error
          ? err.message
          : tx("Không thể nộp bài nghiệm thu.", "Could not submit deliverable.")
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleSync = async () => {
    if (!onSyncWorkspace || isSyncing) return;
    setActionError(null);
    setIsSyncing(true);
    try {
      await onSyncWorkspace();
    } catch (err: unknown) {
      setActionError(
        err instanceof Error
          ? err.message
          : tx("Không thể đồng bộ chương sách.", "Failed to sync chapters.")
      );
    } finally {
      setIsSyncing(false);
    }
  };

  const handleExport = async () => {
    if (!onExportPortfolio || isExporting) return;
    setActionError(null);
    setIsExporting(true);
    try {
      await flushPendingAutosave();
      await onExportPortfolio();
    } catch (err: unknown) {
      setActionError(
        err instanceof Error
          ? err.message
          : tx("Không thể xuất Portfolio Markdown.", "Failed to export portfolio.")
      );
    } finally {
      setIsExporting(false);
    }
  };

  const renderConceptBadge = (badge: MilestoneConceptBadge) => {
    const tone =
      badge.status === "learned"
        ? "bg-[#F0FDF4] border-[#BBF7D0] text-[#15803D]"
        : badge.status === "has_misconception"
          ? "bg-[#FFF1F2] border-[#FECDD3] text-[#BE123C]"
          : badge.status === "due"
            ? "bg-[#FFFBEB] border-[#FDE68A] text-[#B45309]"
            : "bg-[var(--surface-subtle)] border-[var(--border-hairline)] text-[var(--ink-muted)]";
    const statusLabel =
      badge.status === "learned"
        ? tx("Đã nắm", "Learned")
        : badge.status === "has_misconception"
          ? tx("Lỗ hổng", "Misconception")
          : badge.status === "due"
            ? tx("Cần ôn", "Due")
            : tx("Chưa học", "Unlearned");
    return (
      <span
        key={badge.concept_id}
        data-concept-status={badge.status}
        title={
          badge.misconception_detail
            ? `${badge.label}: ${badge.misconception_detail}`
            : `${badge.label} (${statusLabel})`
        }
        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-xs font-medium ${tone}`}
      >
        <span className="truncate max-w-[180px]">{badge.label}</span>
        <span className="opacity-75">· {statusLabel}</span>
      </span>
    );
  };

  const renderCriterionRow = (
    criterionText: string,
    idx: number,
    result?: CriterionReviewResult
  ) => {
    const isHighlighted = Boolean(
      highlightedCriterion &&
        highlightedCriterion.milestone_id === selectedMilestone?.milestone_id &&
        ((highlightedCriterion.criterion_index !== null &&
          highlightedCriterion.criterion_index !== undefined &&
          highlightedCriterion.criterion_index === idx) ||
          (highlightedCriterion.criterion_text &&
            highlightedCriterion.criterion_text.trim().toLowerCase() ===
              criterionText.trim().toLowerCase()))
    );

    const status = result?.status;
    const isCollapsedMet = Boolean(status === "met" && !isHighlighted && !expandedMetCriteria[idx]);
    const rowToneClass = isHighlighted
      ? "bg-[var(--accent-soft)]/45 border-l-2 border-l-[var(--accent-primary)]"
      : status === "partial"
        ? "bg-[#FFFBEB]/40"
        : status === "unmet"
          ? "bg-[#FFF1F2]/40"
          : "";

    return (
      <div
        key={`${idx}_${criterionText.slice(0, 24)}`}
        data-testid={`project-criterion-item-${idx}`}
        data-criterion-status={status || "pending"}
        data-highlighted={isHighlighted ? "true" : "false"}
        className={`px-5 py-4 space-y-3 transition-colors ${rowToneClass}`}
      >
        <div className="flex flex-wrap sm:flex-nowrap items-start justify-between gap-3">
          <div className="text-[14px] font-medium text-[var(--ink-primary)] leading-relaxed min-w-0 flex items-start gap-2.5 flex-1">
            {status === "met" ? (
              <CheckCircle2 className="w-4 h-4 text-[#16A34A] shrink-0 mt-1" strokeWidth={2.2} />
            ) : status === "unmet" ? (
              <AlertTriangle className="w-4 h-4 text-[#BE123C] shrink-0 mt-1" strokeWidth={2.1} />
            ) : (
              <span className="font-mono text-xs font-semibold text-[var(--ink-muted)] tabular-nums shrink-0 mt-1">
                {idx + 1}.
              </span>
            )}
            <div className="min-w-0 flex-1 [&>p]:m-0">
              <FormattedContent content={criterionText} />
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {result?.sympy_verified === true && (
              <span className="px-2 py-0.5 rounded-md bg-[#F0FDF4] border border-[#BBF7D0] text-[#15803D] text-[11px] font-mono font-semibold">
                SymPy ✓
              </span>
            )}
            {result?.sympy_verified === false && (
              <span className="px-2 py-0.5 rounded-md bg-[#FFF1F2] border border-[#FECDD3] text-[#BE123C] text-[11px] font-mono font-semibold">
                SymPy ✗
              </span>
            )}
            {status === "met" ? (
              <button
                type="button"
                data-testid={`project-criterion-toggle-${idx}`}
                onClick={() =>
                  setExpandedMetCriteria((prev) => ({ ...prev, [idx]: !prev[idx] }))
                }
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-[#F0FDF4] hover:bg-[#DCFCE7] border border-[#BBF7D0] text-[#15803D] text-xs font-semibold transition-colors"
              >
                <span>{tx("Đạt", "Met")}</span>
                <ChevronDown
                  className={`w-3.5 h-3.5 transition-transform ${isCollapsedMet ? "" : "rotate-180"}`}
                  strokeWidth={2}
                />
              </button>
            ) : status === "partial" ? (
              <span className="px-2.5 py-1 rounded-full bg-[#FFFBEB] border border-[#FDE68A] text-[#B45309] text-xs font-semibold">
                {tx("Đạt một phần", "Partial")}
              </span>
            ) : status === "unmet" ? (
              <span className="px-2.5 py-1 rounded-full bg-[#FFF1F2] border border-[#FECDD3] text-[#BE123C] text-xs font-semibold">
                {tx("Chưa đạt", "Unmet")}
              </span>
            ) : (
              <span className="px-2.5 py-1 rounded-full bg-[var(--surface-subtle)] border border-[var(--border-hairline)] text-[var(--ink-muted)] text-xs font-medium">
                {tx("Chưa nộp", "Pending")}
              </span>
            )}
          </div>
        </div>

        {result && !isCollapsedMet && (
          <div className="pl-6 space-y-3 text-[13.5px] text-[var(--ink-secondary)]">
            {result.feedback && (
              <div className="leading-relaxed [&>p]:m-0">
                <FormattedContent content={result.feedback} />
              </div>
            )}
            {(result.student_evidence_quote || result.source_evidence_quote) && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5 pt-0.5">
                {result.student_evidence_quote && (
                  <div className="p-3.5 rounded-xl bg-[var(--surface-subtle)]/70 border border-[var(--border-hairline)] space-y-1.5">
                    <span className="font-semibold text-[var(--ink-primary)] block text-xs">
                      {tx("Bằng chứng bài làm", "Your work")}
                    </span>
                    <div className="text-[13.5px] text-[var(--ink-secondary)] leading-relaxed [&>p]:m-0 overflow-x-auto">
                      <FormattedContent content={result.student_evidence_quote} />
                    </div>
                  </div>
                )}
                {result.source_evidence_quote && (
                  <div className="p-3.5 rounded-xl bg-[var(--surface-subtle)]/70 border border-[var(--border-hairline)] space-y-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <span className="font-semibold text-[var(--accent-ink)] text-xs">
                        {tx("Đối chiếu giáo trình", "Textbook source")}
                        {result.source_section ? ` · ${result.source_section}` : ""}
                        {result.source_page != null ? ` · ${tx("Tr.", "p.")}${result.source_page}` : ""}
                      </span>
                      {result.evidence_guard_passed && (
                        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-[#15803D]">
                          <ShieldCheck className="w-3.5 h-3.5" strokeWidth={2} />
                          <span>EvidenceGuard</span>
                        </span>
                      )}
                    </div>
                    <div className="text-[13.5px] text-[var(--ink-secondary)] leading-relaxed [&>p]:m-0 overflow-x-auto">
                      <FormattedContent content={result.source_evidence_quote} />
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    );
  };

  // Empty state when no course or no active workspace
  if (!courseId || !workspace || projectState?.selection_mode === "none") {
    return (
      <div
        data-testid="project-studio-empty"
        className="h-full min-h-0 flex items-center justify-center p-8 bg-[var(--surface-primary)]"
      >
        <div className="max-w-lg w-full p-7 rounded-2xl bg-[var(--surface-elevated)] border border-[var(--border-hairline)] space-y-4">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-[var(--accent-soft)] border border-[var(--accent-border)] flex items-center justify-center text-[var(--accent-ink)]">
              <FolderKanban className="w-5 h-5" strokeWidth={1.8} />
            </div>
            <div>
              <h2 className="font-monograph text-lg font-bold text-[var(--ink-primary)]">
                {tx("Không gian Project Studio", "Project Studio Workspace")}
              </h2>
              <p className="text-sm text-[var(--ink-muted)]">
                {courseTitle || tx("Chưa kích hoạt đề tài Project", "No active project selected yet")}
              </p>
            </div>
          </div>
          <p className="text-sm text-[var(--ink-secondary)] leading-relaxed">
            {tx(
              "Chọn một đề tài gợi ý theo ngành hoặc tự đặt đề tài để mở khóa lộ trình Cột mốc gắn chương sách, Trang soạn thảo Monograph và Phản biện Socratic.",
              "Select a tailored project or define your own topic to unlock chapter-linked milestones, the Monograph drafting sheet, and Socratic rubric review."
            )}
          </p>
          {onOpenProjectPanel && (
            <button
              type="button"
              data-testid="project-studio-choose-btn"
              onClick={onOpenProjectPanel}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[var(--accent-primary)] hover:bg-[var(--accent-hover)] text-white text-sm font-semibold transition-colors"
            >
              <Sparkles className="w-4 h-4" strokeWidth={2} />
              <span>{tx("Chọn đề tài Project", "Choose Project Topic")}</span>
            </button>
          )}
        </div>
      </div>
    );
  }

  const completedMilestonesCount = milestones.filter((m) => m.status === "completed").length;
  const hasMisconceptionBadge = resolvedConceptBadges.some(
    (b) => b.status === "has_misconception"
  );
  const needsChapterReview = Boolean(
    hasMisconceptionBadge ||
      unmetCriteriaCount > 0 ||
      (activeRevision && !activeRevision.passed)
  );
  const jumpChapterName =
    activeRevision?.recommended_chapter || selectedMilestone?.linked_chapter || "";
  const jumpSectionName =
    activeRevision?.recommended_section || selectedMilestone?.linked_sections?.[0] || "";
  const firstMisconception = resolvedConceptBadges.find(
    (b) => b.status === "has_misconception"
  );

  const acceptanceCriteria = selectedMilestone?.acceptance_criteria || [];
  const metCriteriaCount = acceptanceCriteria.filter((crit, idx) => {
    const hit = activeRevision?.criteria_results?.find(
      (r) =>
        r.criterion_index === idx ||
        r.criterion_text.trim().toLowerCase() === crit.trim().toLowerCase()
    );
    return hit?.status === "met";
  }).length;

  const showBlocksShelf =
    blocksShelfMode === "open" || (blocksShelfMode === "auto" && buildingBlocks.length > 0);
  const wordCount = draftText.trim() ? draftText.trim().split(/\s+/).length : 0;

  return (
    <div
      data-testid="project-studio-panel"
      className="h-full min-h-0 flex flex-col bg-[var(--surface-primary)] text-[var(--ink-primary)]"
    >
      {/* Top Monograph Project Bar */}
      <header className="px-6 py-4 border-b border-[var(--border-hairline)] bg-[var(--surface-elevated)] shrink-0">
        <div className="max-w-[1240px] mx-auto flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="px-2.5 py-0.5 rounded-full bg-[var(--accent-soft)] border border-[var(--accent-border)] text-[var(--accent-ink)] text-[11px] font-semibold">
                {getDisciplineShortLabel(effectiveDiscipline, lang)}
              </span>
              <span
                data-testid="project-template-badge"
                className="px-2.5 py-0.5 rounded-full bg-[var(--surface-subtle)] border border-[var(--border-hairline)] text-[var(--ink-secondary)] text-[11px] font-medium"
              >
                {templateConfig.badgeLabel}
              </span>
              <div className="inline-flex items-center gap-2 pl-1">
                <div className="w-16 h-1.5 rounded-full bg-[var(--border-hairline)] overflow-hidden">
                  <div
                    className="h-full bg-[#16A34A] transition-all duration-200"
                    style={{
                      width: `${Math.max(0, Math.min(100, Math.round(workspace.completion_percent || 0)))}%`,
                    }}
                  />
                </div>
                <span className="text-xs font-mono tabular-nums font-semibold text-[var(--ink-secondary)]">
                  {completedMilestonesCount}/{milestones.length} ·{" "}
                  {Math.round(workspace.completion_percent || 0)}%
                </span>
              </div>
            </div>
            <h2 className="font-monograph text-lg sm:text-[20px] font-bold text-[var(--ink-primary)] leading-snug">
              {workspace.title}
            </h2>
            {workspace.summary && (
              <p className="text-[13px] text-[var(--ink-secondary)] leading-relaxed max-w-[78ch]">
                {workspace.summary}
              </p>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0 pt-0.5">
            {onOpenProjectPanel && (
              <button
                type="button"
                data-testid="project-studio-change-topic-btn"
                onClick={onOpenProjectPanel}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[var(--surface-subtle)] hover:bg-[var(--accent-soft)] border border-[var(--border-hairline)] text-xs font-semibold text-[var(--ink-primary)] hover:text-[var(--accent-ink)] transition-colors"
              >
                <Sparkles className="w-3.5 h-3.5" strokeWidth={1.85} />
                <span>{tx("Đổi đề tài", "Topics")}</span>
              </button>
            )}

            {onSyncWorkspace && (
              <button
                type="button"
                data-testid="project-sync-btn"
                disabled={isSyncing}
                onClick={() => void handleSync()}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[var(--surface-subtle)] hover:bg-[var(--accent-soft)] border border-[var(--border-hairline)] text-xs font-semibold text-[var(--ink-primary)] hover:text-[var(--accent-ink)] transition-colors disabled:opacity-50"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${isSyncing ? "animate-spin" : ""}`} />
                <span>{tx("Đồng bộ chương", "Sync Chapters")}</span>
              </button>
            )}

            {onExportPortfolio && (
              <button
                type="button"
                data-testid="project-export-md-btn"
                disabled={isExporting}
                onClick={() => void handleExport()}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-[var(--ink-primary)] hover:opacity-90 text-[var(--surface-primary)] text-xs font-semibold transition-opacity disabled:opacity-50"
              >
                <Download className="w-3.5 h-3.5" strokeWidth={1.85} />
                <span>{tx("Xuất Portfolio .md", "Export Portfolio .md")}</span>
              </button>
            )}
          </div>
        </div>
      </header>

      {isFrozen && !isEnabled && (
        <div className="px-6 py-2.5 bg-[#FFFBEB] border-b border-[#FDE68A] text-xs text-[#92400E] flex items-center justify-between gap-3 shrink-0">
          <span>
            {tx(
              "Project đang ở trạng thái tạm đóng băng — dữ liệu bài làm vẫn được giữ nguyên.",
              "Project is frozen — your drafts and milestones are preserved."
            )}
          </span>
          {onToggleProject && (
            <button
              type="button"
              onClick={() => void onToggleProject(true)}
              className="px-3 py-1 rounded-lg bg-[#92400E] text-white text-xs font-semibold"
            >
              {tx("Mở khóa tiếp tục", "Resume Project")}
            </button>
          )}
        </div>
      )}

      {actionError && (
        <div className="mx-6 mt-4 px-4 py-2.5 rounded-xl bg-[#FFF1F2] border border-[#FECDD3] text-xs text-[#BE123C] flex items-center justify-between gap-2 shrink-0">
          <span className="inline-flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{actionError}</span>
          </span>
          <button
            type="button"
            onClick={() => setActionError(null)}
            className="text-[#BE123C] hover:opacity-75"
            aria-label={tx("Đóng thông báo", "Dismiss error")}
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* 2-Stream Quiet Monograph Body: Left Main Project Flow + Right Vertical Numbered Milestone Spine */}
      <div className="flex-1 min-h-0 overflow-y-auto">
        <div className="max-w-[1240px] mx-auto px-5 sm:px-6 py-6 flex flex-col lg:flex-row gap-6 xl:gap-8 items-start">
          {/* STREAM A (Left): Main Monograph Project Workspace */}
          <div className="flex-1 min-w-0 w-full max-w-4xl space-y-6 order-2 lg:order-1">
            {selectedMilestone ? (
              <>
                {/* A1. Active Milestone Heading + Horizontal Brief / Criteria Strip */}
                <section className="space-y-4">
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--ink-muted)]">
                      <span className="font-mono font-bold text-[var(--accent-ink)] tabular-nums">
                        {tx(`Cột mốc ${(selectedMilestone.order_index ?? 0) + 1}`, `Milestone ${(selectedMilestone.order_index ?? 0) + 1}`)}
                      </span>
                      {selectedMilestone.linked_chapter && (
                        <>
                          <span>·</span>
                          <span className="inline-flex items-center gap-1 text-[var(--ink-secondary)] font-medium">
                            <Layers className="w-3.5 h-3.5 text-[var(--ink-muted)]" strokeWidth={1.75} />
                            <span>{selectedMilestone.linked_chapter}</span>
                          </span>
                        </>
                      )}
                      {selectedMilestone.linked_chapter && onJumpToChapter && (
                        <button
                          type="button"
                          onClick={() =>
                            onJumpToChapter({
                              chapterName: selectedMilestone.linked_chapter,
                              sectionName: selectedMilestone.linked_sections?.[0],
                              milestoneId: selectedMilestone.milestone_id,
                              focusConcept: firstMisconception?.label,
                            })
                          }
                          className="inline-flex items-center gap-1 text-[var(--accent-ink)] font-semibold hover:underline ml-1"
                        >
                          <span>{tx("Mở chương học", "Open Chapter")}</span>
                          <ArrowUpRight className="w-3.5 h-3.5" strokeWidth={1.85} />
                        </button>
                      )}
                    </div>

                    <h3 className="font-monograph text-[21px] sm:text-[23px] font-bold text-[var(--ink-primary)] leading-snug">
                      {selectedMilestone.title}
                    </h3>

                    {resolvedConceptBadges.length > 0 && (() => {
                      const learnedCnt = resolvedConceptBadges.filter((b) => b.status === "learned").length;
                      const isExpanded = showConceptWall || hasMisconceptionBadge;
                      return (
                        <div className="pt-0.5 space-y-2">
                          <button
                            type="button"
                            data-testid="project-concepts-summary-toggle"
                            onClick={() => setShowConceptWall((v) => !v)}
                            className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full border text-xs font-medium transition-colors ${
                              hasMisconceptionBadge
                                ? "bg-[#FFF1F2] border-[#FECDD3] text-[#BE123C]"
                                : "bg-[var(--surface-elevated)] border-[var(--border-hairline)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                            }`}
                          >
                            {hasMisconceptionBadge ? (
                              <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                            ) : (
                              <CheckCircle2 className="w-3.5 h-3.5 text-[#16A34A] shrink-0" strokeWidth={2.2} />
                            )}
                            <span className="tabular-nums">
                              {tx(
                                `Đã nắm ${learnedCnt}/${resolvedConceptBadges.length} khái niệm nền tảng`,
                                `${learnedCnt}/${resolvedConceptBadges.length} core concepts mastered`
                              )}
                            </span>
                            <ChevronDown
                              className={`w-3.5 h-3.5 transition-transform ${isExpanded ? "rotate-180" : ""}`}
                              strokeWidth={2}
                            />
                          </button>
                          {isExpanded && (
                            <div className="flex flex-wrap gap-1.5">
                              {resolvedConceptBadges.map(renderConceptBadge)}
                            </div>
                          )}
                        </div>
                      );
                    })()}
                  </div>

                  {/* Horizontal Context Bar: Đề bài & Yêu cầu | Tiêu chí Nghiệm thu */}
                  <div className="rounded-2xl bg-[var(--surface-elevated)] border border-[var(--border-hairline)] overflow-hidden">
                    <div
                      role="tablist"
                      aria-label={tx("Đề bài và Tiêu chí", "Brief and Criteria")}
                      className="flex items-center gap-1 px-4 pt-2.5 border-b border-[var(--border-hairline)] bg-[var(--surface-subtle)]/40"
                    >
                      <button
                        type="button"
                        role="tab"
                        aria-selected={briefTab === "brief"}
                        data-testid="project-context-tab-brief"
                        onClick={() => setBriefTab("brief")}
                        className={`inline-flex items-center gap-1.5 px-3.5 py-2 text-[13px] font-semibold border-b-2 -mb-px transition-colors ${
                          briefTab === "brief"
                            ? "border-[var(--accent-primary)] text-[var(--accent-ink)]"
                            : "border-transparent text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                        }`}
                      >
                        <FileText className="w-3.5 h-3.5" strokeWidth={1.9} />
                        <span>{tx("Đề bài & Yêu cầu", "Brief & Goal")}</span>
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={briefTab === "criteria"}
                        data-testid="project-context-tab-criteria"
                        onClick={() => setBriefTab("criteria")}
                        className={`inline-flex items-center gap-1.5 px-3.5 py-2 text-[13px] font-semibold border-b-2 -mb-px transition-colors ${
                          briefTab === "criteria"
                            ? "border-[var(--accent-primary)] text-[var(--accent-ink)]"
                            : "border-transparent text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                        }`}
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" strokeWidth={1.9} />
                        <span>{tx("Tiêu chí Nghiệm thu", "Acceptance Criteria")}</span>
                        <span className="px-1.5 py-0.5 rounded-full bg-[var(--surface-subtle)] border border-[var(--border-hairline)] text-[11px] font-mono tabular-nums text-[var(--ink-secondary)]">
                          {metCriteriaCount}/{acceptanceCriteria.length}
                        </span>
                      </button>
                    </div>

                    <div className="px-5 py-4">
                      {briefTab === "brief" ? (
                        <div className="space-y-3">
                          {selectedMilestone.description ? (
                            <p className="text-[14px] text-[var(--ink-secondary)] leading-[1.7] max-w-[74ch]">
                              {selectedMilestone.description}
                            </p>
                          ) : (
                            <p className="text-[14px] text-[var(--ink-muted)]">
                              {tx(
                                "Hoàn thiện sản phẩm đầu ra bên dưới dựa trên kiến thức chương học.",
                                "Complete the deliverable below grounded in this chapter's concepts."
                              )}
                            </p>
                          )}

                          {(selectedMilestone.deliverables || []).length > 0 && (
                            <div className="flex flex-wrap items-center gap-2 pt-1">
                              {(selectedMilestone.deliverables || []).map((deliv) => {
                                const isSel = activeDeliverable?.deliverable_id === deliv.deliverable_id;
                                return (
                                  <button
                                    key={deliv.deliverable_id}
                                    type="button"
                                    data-testid={`project-deliverable-tab-${deliv.deliverable_id}`}
                                    onClick={() => {
                                      void flushPendingAutosave();
                                      setSelectedDeliverableId(deliv.deliverable_id);
                                    }}
                                    className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-xs font-medium transition-colors ${
                                      isSel
                                        ? "bg-[var(--accent-soft)] border-[var(--accent-border)] text-[var(--accent-ink)] font-semibold"
                                        : "bg-[var(--surface-subtle)] border-[var(--border-hairline)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                                    }`}
                                  >
                                    <FileText className="w-3.5 h-3.5" strokeWidth={1.8} />
                                    <span>{deliv.title}</span>
                                    {deliv.is_verified && (
                                      <CheckCircle2 className="w-3.5 h-3.5 text-[#16A34A]" strokeWidth={2.2} />
                                    )}
                                  </button>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      ) : (
                        <div className="space-y-2.5">
                          {acceptanceCriteria.length === 0 ? (
                            <p className="text-sm text-[var(--ink-muted)]">
                              {tx("Chưa có tiêu chí nghiệm thu cụ thể cho cột mốc này.", "No acceptance criteria defined for this milestone yet.")}
                            </p>
                          ) : (
                            acceptanceCriteria.map((crit, idx) => {
                              const matchedRes = activeRevision?.criteria_results?.find(
                                (r) =>
                                  r.criterion_index === idx ||
                                  r.criterion_text.trim().toLowerCase() === crit.trim().toLowerCase()
                              );
                              const st = matchedRes?.status;
                              return (
                                <div
                                  key={`brief_crit_${idx}`}
                                  className="flex flex-wrap sm:flex-nowrap items-start justify-between gap-3 py-1.5 border-b last:border-b-0 border-[var(--border-hairline)]/70"
                                >
                                  <div className="flex items-start gap-2.5 min-w-0 flex-1 text-[14px] leading-relaxed text-[var(--ink-primary)]">
                                    {st === "met" ? (
                                      <CheckCircle2 className="w-4 h-4 text-[#16A34A] shrink-0 mt-1" strokeWidth={2.2} />
                                    ) : st === "unmet" ? (
                                      <AlertTriangle className="w-4 h-4 text-[#BE123C] shrink-0 mt-1" strokeWidth={2.1} />
                                    ) : (
                                      <span className="font-mono text-xs font-semibold text-[var(--ink-muted)] tabular-nums shrink-0 mt-1">
                                        {idx + 1}.
                                      </span>
                                    )}
                                    <div className="min-w-0 flex-1 [&>p]:m-0">
                                      <FormattedContent content={crit} />
                                    </div>
                                  </div>
                                  <div className="flex items-center gap-1.5 shrink-0">
                                    {matchedRes?.sympy_verified === true && (
                                      <span className="px-2 py-0.5 rounded bg-[#F0FDF4] border border-[#BBF7D0] text-[#15803D] text-[11px] font-mono font-semibold">
                                        SymPy ✓
                                      </span>
                                    )}
                                    <span
                                      className={`px-2.5 py-0.5 rounded-full text-xs font-semibold border ${
                                        st === "met"
                                          ? "bg-[#F0FDF4] border-[#BBF7D0] text-[#15803D]"
                                          : st === "partial"
                                            ? "bg-[#FFFBEB] border-[#FDE68A] text-[#B45309]"
                                            : st === "unmet"
                                              ? "bg-[#FFF1F2] border-[#FECDD3] text-[#BE123C]"
                                              : "bg-[var(--surface-subtle)] border-[var(--border-hairline)] text-[var(--ink-muted)]"
                                      }`}
                                    >
                                      {st === "met"
                                        ? tx("Đạt", "Met")
                                        : st === "partial"
                                          ? tx("Đạt một phần", "Partial")
                                          : st === "unmet"
                                            ? tx("Chưa đạt", "Unmet")
                                            : tx("Chưa nộp", "Pending")}
                                    </span>
                                  </div>
                                </div>
                              );
                            })
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                </section>

                {/* A2. Spacious Monograph Paper Sheet (Write | Split Live KaTeX | Preview) */}
                <section
                  data-testid="project-deliverable-workspace"
                  aria-label={tx("Trang giấy Soạn thảo Project", "Deliverable Workspace")}
                  className="rounded-2xl bg-[var(--surface-elevated)] border border-[var(--border-hairline)] shadow-[0_1px_3px_rgba(11,13,18,0.04)] overflow-hidden"
                >
                  {activeDeliverable ? (
                    <>
                      {/* Paper Toolbar */}
                      <div className="px-5 py-3 border-b border-[var(--border-hairline)] bg-[var(--surface-subtle)]/45 flex flex-wrap items-center justify-between gap-3">
                        <div className="inline-flex items-center p-0.5 rounded-xl bg-[var(--surface-primary)] border border-[var(--border-hairline)]">
                          <button
                            type="button"
                            data-testid="project-editor-mode-write"
                            onClick={() => setEditorMode("write")}
                            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${
                              editorMode === "write"
                                ? "bg-[var(--surface-elevated)] text-[var(--ink-primary)] shadow-sm"
                                : "text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                            }`}
                          >
                            <PenLine className="w-3.5 h-3.5" strokeWidth={1.85} />
                            <span>{tx("Soạn thảo", "Write")}</span>
                          </button>
                          <button
                            type="button"
                            data-testid="project-editor-mode-split"
                            onClick={() => setEditorMode("split")}
                            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${
                              editorMode === "split"
                                ? "bg-[var(--surface-elevated)] text-[var(--ink-primary)] shadow-sm"
                                : "text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                            }`}
                          >
                            <Columns2 className="w-3.5 h-3.5" strokeWidth={1.85} />
                            <span>{tx("Chia đôi · KaTeX", "Split · KaTeX")}</span>
                          </button>
                          <button
                            type="button"
                            data-testid="project-editor-mode-preview"
                            onClick={() => setEditorMode("preview")}
                            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${
                              editorMode === "preview"
                                ? "bg-[var(--surface-elevated)] text-[var(--ink-primary)] shadow-sm"
                                : "text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                            }`}
                          >
                            <Eye className="w-3.5 h-3.5" strokeWidth={1.85} />
                            <span>{tx("Xem trước", "Preview")}</span>
                          </button>
                        </div>

                        <div className="flex flex-wrap items-center gap-2">
                          <button
                            type="button"
                            data-testid="project-editor-mode-blocks"
                            onClick={() =>
                              setBlocksShelfMode((prev) =>
                                prev === "open" || (prev === "auto" && buildingBlocks.length > 0)
                                  ? "closed"
                                  : "open"
                              )
                            }
                            className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs font-medium transition-colors ${
                              showBlocksShelf
                                ? "bg-[var(--accent-soft)] border-[var(--accent-border)] text-[var(--accent-ink)]"
                                : "bg-[var(--surface-primary)] border-[var(--border-hairline)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                            }`}
                          >
                            <Pin className="w-3.5 h-3.5" strokeWidth={1.85} />
                            <span>{tx("Nguyên liệu", "Blocks")}</span>
                            <span className="font-mono tabular-nums text-[11px] opacity-80">
                              ({buildingBlocks.length})
                            </span>
                          </button>

                          {editorMode !== "preview" && (
                            <button
                              type="button"
                              data-testid="project-use-template-btn"
                              onClick={handleApplyTemplate}
                              className="px-2.5 py-1.5 rounded-lg bg-[var(--surface-primary)] hover:bg-[var(--accent-soft)] border border-[var(--border-hairline)] text-xs font-medium text-[var(--accent-ink)] transition-colors"
                            >
                              {tx("Chèn khung mẫu", "Starter Template")}
                            </button>
                          )}

                          <span
                            data-testid="project-autosave-status"
                            className="text-xs font-mono text-[var(--ink-muted)]"
                          >
                            {saveStatus === "saving"
                              ? tx("Đang lưu...", "Saving...")
                              : saveStatus === "saved"
                                ? tx("Đã lưu nháp", "Saved")
                                : saveStatus === "error"
                                  ? tx("Lỗi lưu nháp", "Save failed")
                                  : ""}
                          </span>
                        </div>
                      </div>

                      {/* Inline Pinned Building Blocks Shelf (auto-shown when blocks exist or toggled) */}
                      {showBlocksShelf && (
                        <div
                          data-testid="project-building-blocks-tray"
                          className="px-5 py-3.5 border-b border-[var(--border-hairline)] bg-[var(--surface-subtle)]/35 space-y-2.5"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--ink-primary)]">
                              <Pin className="w-3.5 h-3.5 text-[var(--accent-ink)]" strokeWidth={1.9} />
                              <span>
                                {tx("Nguyên liệu đã ghim", "Pinned Building Blocks")} ({buildingBlocks.length})
                              </span>
                            </span>
                            <button
                              type="button"
                              onClick={() => setBlocksShelfMode("closed")}
                              className="text-xs text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                            >
                              {tx("Ẩn", "Hide")}
                            </button>
                          </div>

                          {buildingBlocks.length === 0 ? (
                            <p className="text-xs text-[var(--ink-muted)] leading-relaxed">
                              {tx(
                                "Bấm nút Ghim trên công thức, sơ đồ Bảng nháp, trích đoạn Giáo trình hoặc tin nhắn Gia sư để gom nguyên liệu vào đây.",
                                "Pin formulas, Scratchpad diagrams, Textbook excerpts, or Tutor insights from any surface to collect building blocks here."
                              )}
                            </p>
                          ) : (
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 max-h-[220px] overflow-y-auto pr-1">
                              {buildingBlocks.map((blk) => (
                                <div
                                  key={blk.block_id}
                                  data-testid={`project-building-block-${blk.block_id}`}
                                  className="p-3 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border-hairline)] space-y-1.5"
                                >
                                  <div className="flex items-start justify-between gap-2">
                                    <div className="min-w-0 flex flex-wrap items-center gap-1.5">
                                      <span className="px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[var(--accent-ink)] text-[10.5px] font-mono font-semibold">
                                        {blk.kind}
                                      </span>
                                      <span className="text-xs font-semibold text-[var(--ink-primary)] truncate max-w-[180px]">
                                        {blk.title}
                                      </span>
                                    </div>
                                    <div className="flex items-center gap-1 shrink-0">
                                      <button
                                        type="button"
                                        data-testid={`project-insert-block-${blk.block_id}`}
                                        onClick={() => handleInsertBuildingBlock(blk)}
                                        className="inline-flex items-center gap-0.5 px-2 py-0.5 rounded-md bg-[var(--accent-soft)] hover:bg-[var(--accent-primary)] text-[var(--accent-ink)] hover:text-white text-[11px] font-semibold transition-colors"
                                      >
                                        <ChevronRight className="w-3 h-3" />
                                        <span>{tx("Chèn", "Insert")}</span>
                                      </button>
                                      {onRemoveBuildingBlock && (
                                        <button
                                          type="button"
                                          data-testid={`project-remove-block-${blk.block_id}`}
                                          aria-label={tx("Gỡ khỏi khay", "Remove block")}
                                          onClick={() => void onRemoveBuildingBlock(blk.block_id)}
                                          className="p-1 rounded-md text-[var(--ink-muted)] hover:text-[#BE123C]"
                                        >
                                          <Trash2 className="w-3.5 h-3.5" />
                                        </button>
                                      )}
                                    </div>
                                  </div>
                                  {blk.latex?.trim() ? (
                                    <div className="text-xs py-0.5 overflow-x-auto">
                                      <KatexMath tex={blk.latex} displayMode />
                                    </div>
                                  ) : null}
                                  {blk.content?.trim() ? (
                                    <div className="text-xs text-[var(--ink-secondary)] leading-relaxed [&>p]:m-0 overflow-x-auto">
                                      <FormattedContent content={blk.content} />
                                    </div>
                                  ) : null}
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      )}

                      {/* Writing / Split / Preview Surface */}
                      {editorMode === "write" ? (
                        <textarea
                          data-testid="project-draft-editor"
                          aria-label={tx("Trình soạn thảo bài làm Project", "Project deliverable editor")}
                          rows={12}
                          value={draftText}
                          onChange={(e) => handleDraftChange(e.target.value)}
                          placeholder={templateConfig.starterMarkdown}
                          className="w-full min-h-[290px] px-6 py-5 bg-transparent border-0 text-[14.5px] text-[var(--ink-primary)] leading-[1.8] focus:outline-none resize-y placeholder:text-[var(--ink-muted)]/70"
                        />
                      ) : editorMode === "split" ? (
                        <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-[var(--border-hairline)] min-h-[320px]">
                          <div className="flex flex-col min-w-0">
                            <div className="px-5 py-2 border-b border-[var(--border-hairline)]/60 bg-[var(--surface-subtle)]/25 text-[11px] font-medium text-[var(--ink-muted)]">
                              Markdown & LaTeX (`$...$`, `$$...$$`)
                            </div>
                            <textarea
                              data-testid="project-draft-editor"
                              aria-label={tx("Trình soạn thảo bài làm Project", "Project deliverable editor")}
                              rows={12}
                              value={draftText}
                              onChange={(e) => handleDraftChange(e.target.value)}
                              placeholder={templateConfig.starterMarkdown}
                              className="w-full flex-1 min-h-[280px] px-5 py-4 bg-transparent border-0 text-[14px] text-[var(--ink-primary)] leading-[1.75] focus:outline-none resize-y placeholder:text-[var(--ink-muted)]/70"
                            />
                          </div>
                          <div className="flex flex-col min-w-0 bg-[var(--surface-subtle)]/20">
                            <div className="px-5 py-2 border-b border-[var(--border-hairline)]/60 bg-[var(--surface-subtle)]/35 text-[11px] font-medium text-[var(--accent-ink)]">
                              {tx("Xem trước KaTeX trực tiếp", "Live KaTeX Preview")}
                            </div>
                            <div
                              data-testid="project-draft-preview"
                              className="flex-1 min-h-[280px] px-5 py-4 text-[14.5px] leading-[1.8] text-[var(--ink-primary)] overflow-x-auto"
                            >
                              {draftText.trim() ? (
                                <FormattedContent content={draftText} />
                              ) : (
                                <p className="text-sm text-[var(--ink-muted)] italic">
                                  {tx(
                                    "Gõ nội dung hoặc công thức $...$ bên trái để xem hiển thị tức thì.",
                                    "Type text or $...$ math on the left to preview live."
                                  )}
                                </p>
                              )}
                            </div>
                          </div>
                        </div>
                      ) : (
                        <div
                          data-testid="project-draft-preview"
                          className="min-h-[290px] px-7 py-6 text-[15px] leading-[1.85] text-[var(--ink-primary)] max-w-[74ch] overflow-x-auto"
                        >
                          {draftText.trim() ? (
                            <FormattedContent content={draftText} />
                          ) : (
                            <p className="text-sm text-[var(--ink-muted)] italic">
                              {tx(
                                "Chưa có nội dung nháp để xem trước.",
                                "No draft content to preview yet."
                              )}
                            </p>
                          )}
                        </div>
                      )}

                      {/* Paper Footer: Citations + Submit CTA */}
                      <div className="px-5 py-4 border-t border-[var(--border-hairline)] bg-[var(--surface-subtle)]/30 space-y-3.5">
                        <div data-testid="project-citations-section" className="space-y-2.5">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="text-xs font-semibold text-[var(--ink-primary)]">
                              {tx("Trích dẫn giáo trình", "Textbook Citations")} ({citations.length})
                            </span>
                            <div className="flex items-center gap-2">
                              {selectedSection && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setCitSection(selectedSection);
                                    setIsAddingCitation(true);
                                  }}
                                  className="px-2.5 py-1 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border-hairline)] text-xs font-medium text-[var(--accent-ink)] hover:bg-[var(--accent-soft)] transition-colors"
                                >
                                  {tx("Trích mục đang học", "Cite Active Section")}
                                </button>
                              )}
                              <button
                                type="button"
                                data-testid="project-add-citation-btn"
                                onClick={() => setIsAddingCitation((v) => !v)}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border-hairline)] text-xs font-medium text-[var(--ink-primary)] hover:border-[var(--border-strong)] transition-colors"
                              >
                                <Plus className="w-3.5 h-3.5" />
                                <span>{tx("Thêm trích dẫn", "Add Citation")}</span>
                              </button>
                            </div>
                          </div>

                          {isAddingCitation && (
                            <form
                              onSubmit={handleAddCitation}
                              className="p-3.5 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border-hairline)] space-y-2.5"
                            >
                              <div className="grid grid-cols-3 gap-2.5">
                                <input
                                  type="text"
                                  value={citSection}
                                  onChange={(e) => setCitSection(e.target.value)}
                                  placeholder={tx("Chương / Mục...", "Section name...")}
                                  className="col-span-2 px-3 py-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--surface-primary)] text-xs"
                                />
                                <input
                                  type="number"
                                  min={1}
                                  value={citPage}
                                  onChange={(e) => setCitPage(e.target.value)}
                                  placeholder={tx("Trang", "Page")}
                                  className="px-3 py-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--surface-primary)] text-xs"
                                />
                              </div>
                              <input
                                type="text"
                                value={citQuote}
                                onChange={(e) => setCitQuote(e.target.value)}
                                placeholder={tx("Đoạn trích dẫn ngắn từ sách...", "Short textbook quote...")}
                                className="w-full px-3 py-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--surface-primary)] text-xs"
                              />
                              <div className="flex justify-end gap-2">
                                <button
                                  type="button"
                                  onClick={() => setIsAddingCitation(false)}
                                  className="px-3 py-1.5 rounded-lg text-xs text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                                >
                                  {tx("Hủy", "Cancel")}
                                </button>
                                <button
                                  type="submit"
                                  className="px-3.5 py-1.5 rounded-lg bg-[var(--accent-primary)] text-white text-xs font-semibold"
                                >
                                  {tx("Lưu trích dẫn", "Save Citation")}
                                </button>
                              </div>
                            </form>
                          )}

                          {citations.length > 0 && (
                            <div className="flex flex-wrap gap-2">
                              {citations.map((cit) => (
                                <span
                                  key={cit.citation_id}
                                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[var(--surface-elevated)] border border-[var(--border-hairline)] text-xs text-[var(--ink-secondary)]"
                                >
                                  <BookOpen className="w-3.5 h-3.5 text-[var(--accent-ink)] shrink-0" />
                                  <span className="truncate max-w-[300px]">
                                    {cit.section_name || cit.source_file || tx("Nguồn", "Source")}
                                    {cit.page_number != null ? ` · ${tx("Tr.", "p.")}${cit.page_number}` : ""}
                                    {cit.quote ? `: "${cit.quote}"` : ""}
                                  </span>
                                  <button
                                    type="button"
                                    aria-label={tx("Xóa trích dẫn", "Remove citation")}
                                    onClick={() => handleRemoveCitation(cit.citation_id)}
                                    className="text-[var(--ink-muted)] hover:text-[#BE123C]"
                                  >
                                    <X className="w-3.5 h-3.5" />
                                  </button>
                                </span>
                              ))}
                            </div>
                          )}
                        </div>

                        <div className="flex flex-wrap items-center justify-between gap-3 pt-2.5 border-t border-[var(--border-hairline)]">
                          <span className="text-xs font-mono tabular-nums text-[var(--ink-muted)]">
                            {draftText.length} {tx("ký tự", "chars")} · {wordCount} {tx("từ", "words")}
                          </span>
                          <button
                            type="button"
                            data-testid="project-submit-deliverable-btn"
                            disabled={isSubmitting || !draftText.trim()}
                            onClick={() => void handleSubmit()}
                            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[var(--accent-primary)] hover:bg-[var(--accent-hover)] text-white text-[13px] font-semibold disabled:opacity-45 transition-colors"
                          >
                            {isSubmitting ? (
                              <Loader2 className="w-4 h-4 animate-spin" />
                            ) : (
                              <Send className="w-4 h-4" strokeWidth={1.9} />
                            )}
                            <span>{tx("Nộp nghiệm thu", "Submit for Critique")}</span>
                          </button>
                        </div>
                      </div>
                    </>
                  ) : (
                    <p className="p-6 text-sm text-[var(--ink-muted)]">
                      {tx("Cột mốc này chưa có sản phẩm cần nộp.", "No deliverable defined for this milestone.")}
                    </p>
                  )}
                </section>

                {/* A3. Full-Width Socratic Review & Revision Ledger */}
                <section
                  data-testid="project-rubric-review"
                  aria-label={tx("Bảng Nghiệm thu & Phản biện Socratic", "Rubric & Socratic Review")}
                  className="rounded-2xl bg-[var(--surface-elevated)] border border-[var(--border-hairline)] overflow-hidden"
                >
                  <div className="px-5 py-3.5 border-b border-[var(--border-hairline)] bg-[var(--surface-subtle)]/40 flex flex-wrap items-center justify-between gap-3">
                    <div className="flex items-center gap-2.5">
                      <h3 className="text-[15px] font-bold text-[var(--ink-primary)]">
                        {tx("Nghiệm thu Tiêu chí & Phản biện Socratic", "Rubric & Socratic Review")}
                      </h3>
                      <span className="px-2 py-0.5 rounded-full bg-[var(--surface-primary)] border border-[var(--border-hairline)] text-xs font-mono tabular-nums text-[var(--ink-secondary)]">
                        {metCriteriaCount}/{acceptanceCriteria.length}
                      </span>
                    </div>

                    {orderedRevisions.length > 0 && (
                      <div className="flex flex-wrap items-center gap-1.5">
                        {orderedRevisions.map((rev) => {
                          const isSel = activeRevision?.revision_id === rev.revision_id;
                          return (
                            <button
                              key={rev.revision_id}
                              type="button"
                              data-testid={`project-revision-chip-v${rev.version}`}
                              onClick={() => setInspectedRevisionId(rev.revision_id)}
                              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border text-xs font-mono tabular-nums transition-colors ${
                                isSel
                                  ? "bg-[var(--ink-primary)] border-[var(--ink-primary)] text-[var(--surface-primary)] font-semibold"
                                  : "bg-[var(--surface-primary)] border-[var(--border-hairline)] text-[var(--ink-primary)] hover:border-[var(--border-strong)]"
                              }`}
                            >
                              <span>v{rev.version}</span>
                              <span>{rev.passed ? "✓" : "•"}</span>
                              {rev.submitted_at_ms > 0 && (
                                <span className="opacity-75 text-[11px]">
                                  {formatRevisionTime(rev.submitted_at_ms, lang)}
                                </span>
                              )}
                            </button>
                          );
                        })}

                        <button
                          type="button"
                          data-testid="project-editor-mode-history"
                          onClick={() => setShowRevisionSnapshot((v) => !v)}
                          className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border text-xs font-medium transition-colors ${
                            showRevisionSnapshot
                              ? "bg-[var(--accent-soft)] border-[var(--accent-border)] text-[var(--accent-ink)]"
                              : "bg-[var(--surface-primary)] border-[var(--border-hairline)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                          }`}
                        >
                          <History className="w-3.5 h-3.5" strokeWidth={1.85} />
                          <span>{tx("Bản nộp", "Snapshot")}</span>
                        </button>
                      </div>
                    )}
                  </div>

                  {/* Optional Expandable Revision Draft Snapshot */}
                  {showRevisionSnapshot && activeRevision && (
                    <div
                      data-testid="project-revision-history"
                      className="px-5 py-4 border-b border-[var(--border-hairline)] bg-[var(--surface-subtle)]/25"
                    >
                      <div
                        data-testid="project-revision-detail"
                        className="p-4 rounded-xl bg-[var(--surface-primary)] border border-[var(--border-hairline)] space-y-2.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-mono font-bold text-[var(--ink-primary)]">
                            {tx(`Bản nộp lưu trữ v${activeRevision.version}`, `Submitted Snapshot v${activeRevision.version}`)}
                          </span>
                          <span
                            className={`px-2.5 py-0.5 rounded-full text-xs font-semibold ${
                              activeRevision.passed
                                ? "bg-[#F0FDF4] text-[#15803D] border border-[#BBF7D0]"
                                : "bg-[#FFFBEB] text-[#B45309] border border-[#FDE68A]"
                            }`}
                          >
                            {activeRevision.passed
                              ? tx("Đạt nghiệm thu", "Passed")
                              : tx("Cần hoàn thiện thêm", "Needs Revision")}
                          </span>
                        </div>
                        <div className="max-h-[220px] overflow-y-auto text-[14px] text-[var(--ink-secondary)] leading-relaxed [&>p]:m-0">
                          <FormattedContent content={activeRevision.draft_snapshot} />
                        </div>
                      </div>
                    </div>
                  )}

                  {/* Tutor Highlighted Criterion + Socratic Question */}
                  {highlightedCriterion &&
                    highlightedCriterion.milestone_id === selectedMilestone?.milestone_id && (
                      <div
                        data-testid="project-highlighted-criterion-card"
                        className="mx-5 mt-4 p-4 rounded-xl bg-[var(--accent-soft)] border border-[var(--accent-border)] space-y-1.5"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <span className="inline-flex items-center gap-1.5 text-xs font-bold text-[var(--accent-ink)]">
                            <HelpCircle className="w-4 h-4 shrink-0" />
                            <span>{tx("Câu hỏi Socratic từ Gia sư", "Tutor Socratic Focus")}</span>
                          </span>
                          {onClearHighlightedCriterion && (
                            <button
                              type="button"
                              onClick={onClearHighlightedCriterion}
                              className="text-[var(--accent-ink)] hover:opacity-75"
                              aria-label={tx("Đóng gợi ý", "Dismiss focus")}
                            >
                              <X className="w-4 h-4" />
                            </button>
                          )}
                        </div>
                        {highlightedCriterion.criterion_text && (
                          <div className="text-xs font-semibold text-[var(--ink-primary)] [&>p]:m-0">
                            <FormattedContent content={highlightedCriterion.criterion_text} />
                          </div>
                        )}
                        <div className="text-[14px] text-[var(--ink-primary)] leading-relaxed">
                          <FormattedContent content={highlightedCriterion.socratic_question} />
                        </div>
                      </div>
                    )}

                  {/* Full-Width Hairline-Divided Criteria List */}
                  <div className="divide-y divide-[var(--border-hairline)]">
                    {acceptanceCriteria.map((crit, idx) => {
                      const matchedRes = activeRevision?.criteria_results?.find(
                        (r) =>
                          r.criterion_index === idx ||
                          r.criterion_text.trim().toLowerCase() === crit.trim().toLowerCase()
                      );
                      return renderCriterionRow(crit, idx, matchedRes);
                    })}
                  </div>

                  {/* Socratic ZPD Hint & 1-Tap Jump to Chapter */}
                  {(activeRevision?.socratic_hint || (needsChapterReview && jumpChapterName && onJumpToChapter)) && (
                    <div className="px-5 py-4 border-t border-[var(--border-hairline)] bg-[var(--surface-subtle)]/30 space-y-3">
                      {activeRevision?.socratic_hint && (
                        <div
                          data-testid="project-socratic-hint-card"
                          className="p-4 rounded-xl bg-[var(--surface-primary)] border border-[var(--border-hairline)] space-y-2"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="text-xs font-bold text-[var(--ink-primary)]">
                              {tx(
                                `Gợi ý Socratic (Mức ${activeRevision.hint_level || 1}/3)`,
                                `Socratic Hint (Level ${activeRevision.hint_level || 1}/3)`
                              )}
                            </span>
                            {activeRevision.anti_spoiler_filtered && (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-[#F0FDF4] border border-[#BBF7D0] text-[#15803D] text-[11px] font-semibold">
                                <ShieldCheck className="w-3.5 h-3.5" />
                                <span>Anti-Spoiler</span>
                              </span>
                            )}
                          </div>
                          <div className="text-[13.5px] text-[var(--ink-secondary)] leading-relaxed">
                            <FormattedContent content={activeRevision.socratic_hint} />
                          </div>
                          {activeRevision.misconception_concepts?.length > 0 && (
                            <div className="flex flex-wrap gap-1.5 pt-1">
                              {activeRevision.misconception_concepts.map((mc) => (
                                <span
                                  key={mc}
                                  className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md bg-[#FFF1F2] border border-[#FECDD3] text-[#BE123C] text-xs font-medium"
                                >
                                  <AlertTriangle className="w-3.5 h-3.5" />
                                  <span>{mc}</span>
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                      )}

                      {needsChapterReview && jumpChapterName && onJumpToChapter && (
                        <button
                          type="button"
                          data-testid="project-review-jump-btn"
                          onClick={() =>
                            onJumpToChapter({
                              chapterName: jumpChapterName,
                              sectionName: jumpSectionName,
                              milestoneId: selectedMilestone?.milestone_id,
                              focusConcept:
                                activeRevision?.misconception_concepts?.[0] ||
                                firstMisconception?.label,
                            })
                          }
                          className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-[#FFF1F2] hover:bg-[#FFE4E6] border border-[#FECDD3] text-xs font-semibold text-[#BE123C] transition-colors"
                        >
                          <BookOpen className="w-4 h-4" strokeWidth={1.9} />
                          <span>
                            {tx(
                              `Ôn lại chương "${jumpChapterName}" với Gia sư`,
                              `Review "${jumpChapterName}" with Tutor`
                            )}
                          </span>
                          <ArrowUpRight className="w-4 h-4" strokeWidth={1.9} />
                        </button>
                      )}
                    </div>
                  )}
                </section>
              </>
            ) : null}
          </div>

          {/* STREAM B (Right): Vertical Numbered Milestone Stepper Spine */}
          <aside
            data-testid="project-milestone-rail"
            aria-label={tx("Lộ trình Cột mốc theo chương", "Chapter-Linked Milestone Rail")}
            className="w-full lg:w-[244px] xl:w-[264px] shrink-0 order-1 lg:order-2 lg:sticky lg:top-6"
          >
            <div className="lg:pl-5 lg:border-l lg:border-[var(--border-hairline)] space-y-4">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-xs font-bold uppercase tracking-[0.06em] text-[var(--ink-muted)]">
                  {tx("Lộ trình Cột mốc", "Milestones")}
                </h3>
                <span className="text-xs font-mono tabular-nums font-semibold text-[var(--ink-secondary)]">
                  {completedMilestonesCount}/{milestones.length}
                </span>
              </div>

              {milestones.length === 0 ? (
                <div className="p-4 rounded-xl border border-dashed border-[var(--border-hairline)] text-xs text-[var(--ink-muted)]">
                  {tx(
                    "Chưa có cột mốc nào. Bấm Đồng bộ chương hoặc nạp thêm tài liệu.",
                    "No milestones yet. Click Sync Chapters or upload course material."
                  )}
                </div>
              ) : (
                <div className="flex flex-row lg:flex-col gap-3 lg:gap-0 overflow-x-auto lg:overflow-visible pb-2 lg:pb-0">
                  {milestones.map((ms, msIdx) => {
                    const isActive = selectedMilestone?.milestone_id === ms.milestone_id;
                    const badges =
                      ms.concept_badges && ms.concept_badges.length > 0
                        ? ms.concept_badges
                        : isActive
                          ? resolvedConceptBadges
                          : [];
                    const learnedCnt = badges.filter((b) => b.status === "learned").length;
                    const hasMsMisconception = badges.some(
                      (b) => b.status === "has_misconception"
                    );
                    const hasAnyDraft = Boolean(
                      (isActive && draftText.trim().length > 0) ||
                        (ms.deliverables || []).some((d) => Boolean((d.draft_content || "").trim()))
                    );
                    const isDone = ms.status === "completed";
                    const isWorking =
                      !isDone &&
                      (ms.status === "in_progress" ||
                        ms.status === "submitted" ||
                        hasAnyDraft ||
                        isActive);

                    const circleToneClass = isDone
                      ? `bg-[#16A34A] border-[#16A34A] text-white ${isActive ? "ring-4 ring-[#16A34A]/20" : ""}`
                      : isWorking
                        ? `bg-[#F59E0B] border-[#D97706] text-white ${isActive ? "ring-4 ring-[#F59E0B]/20" : ""}`
                        : "bg-[var(--surface-muted)] border-[var(--border-strong)] text-[var(--ink-muted)]";

                    const statusText = isDone
                      ? tx("Hoàn thành", "Completed")
                      : ms.status === "submitted"
                        ? tx("Đã nộp", "Submitted")
                        : isWorking
                          ? tx("Đang làm", "In progress")
                          : tx("Chưa làm", "Not started");

                    const statusToneClass = isDone
                      ? "text-[#15803D]"
                      : isWorking
                        ? "text-[#B45309]"
                        : "text-[var(--ink-muted)]";

                    const isLast = msIdx === milestones.length - 1;

                    return (
                      <div
                        key={ms.milestone_id}
                        data-testid={`project-studio-milestone-${ms.milestone_id}`}
                        data-milestone-status={ms.status}
                        className="flex items-stretch gap-3 shrink-0 lg:shrink min-w-[205px] lg:min-w-0"
                      >
                        {/* Numbered Circle + Vertical Connector Line */}
                        <div className="flex flex-col items-center shrink-0">
                          <button
                            type="button"
                            onClick={() => {
                              void flushPendingAutosave();
                              setInspectedRevisionId("");
                              setSelectedDeliverableId("");
                              onSelectMilestone?.(ms.milestone_id);
                            }}
                            aria-label={`${tx("Cột mốc", "Milestone")} ${msIdx + 1}: ${ms.title}`}
                            className={`w-8 h-8 rounded-full border-2 flex items-center justify-center text-[13px] font-bold tabular-nums transition-all cursor-pointer ${circleToneClass}`}
                          >
                            {msIdx + 1}
                          </button>
                          {!isLast && (
                            <div
                              className={`hidden lg:block w-[2px] flex-1 min-h-[30px] my-1 rounded-full transition-colors ${
                                isDone ? "bg-[#16A34A]" : "bg-[var(--border-strong)]"
                              }`}
                            />
                          )}
                        </div>

                        {/* Clean Milestone Label */}
                        <div className={`min-w-0 flex-1 ${isLast ? "pb-1" : "lg:pb-5"}`}>
                          <button
                            type="button"
                            onClick={() => {
                              void flushPendingAutosave();
                              setInspectedRevisionId("");
                              setSelectedDeliverableId("");
                              onSelectMilestone?.(ms.milestone_id);
                            }}
                            className={`w-full text-left rounded-xl px-2.5 py-1.5 -mt-1 transition-colors ${
                              isActive
                                ? "bg-[var(--surface-elevated)] border border-[var(--border-hairline)] shadow-[0_1px_2px_rgba(11,13,18,0.04)]"
                                : "hover:bg-[var(--surface-subtle)]/70 border border-transparent"
                            }`}
                          >
                            <div
                              className={`text-[13px] leading-snug line-clamp-2 ${
                                isActive
                                  ? "font-bold text-[var(--ink-primary)]"
                                  : "font-semibold text-[var(--ink-secondary)]"
                              }`}
                            >
                              {ms.title}
                            </div>
                            <div className="mt-1 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[11.5px]">
                              <span className={`font-semibold ${statusToneClass}`}>
                                {statusText}
                              </span>
                              {badges.length > 0 && (
                                <span className="text-[var(--ink-muted)] tabular-nums">
                                  · {learnedCnt}/{badges.length}
                                </span>
                              )}
                            </div>
                            {ms.linked_chapter && (
                              <div className="mt-0.5 text-[11px] text-[var(--ink-muted)] truncate">
                                {ms.linked_chapter}
                              </div>
                            )}
                          </button>

                          {isActive && ms.linked_chapter && onJumpToChapter && (
                            <button
                              type="button"
                              data-testid={`project-jump-chapter-${ms.milestone_id}`}
                              onClick={() =>
                                onJumpToChapter({
                                  chapterName: ms.linked_chapter,
                                  sectionName: ms.linked_sections?.[0],
                                  milestoneId: ms.milestone_id,
                                  focusConcept: hasMsMisconception
                                    ? badges.find((b) => b.status === "has_misconception")?.label
                                    : undefined,
                                })
                              }
                              className="mt-1.5 ml-2.5 inline-flex items-center gap-1 text-[11.5px] font-semibold text-[var(--accent-ink)] hover:underline"
                            >
                              <BookOpen className="w-3 h-3" strokeWidth={1.85} />
                              <span>{tx("Nhảy về chương học", "Jump to Chapter")}</span>
                              <ArrowUpRight className="w-3 h-3" strokeWidth={1.85} />
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              {/* Compact 3-Color Legend */}
              {milestones.length > 0 && (
                <div className="hidden lg:flex flex-wrap items-center gap-x-3 gap-y-1 pt-2 border-t border-[var(--border-hairline)] text-[11px] text-[var(--ink-muted)]">
                  <span className="inline-flex items-center gap-1">
                    <span className="w-2 h-2 rounded-full bg-[#16A34A]" />
                    <span>{tx("Xong", "Done")}</span>
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span className="w-2 h-2 rounded-full bg-[#F59E0B]" />
                    <span>{tx("Đang làm", "Active")}</span>
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <span className="w-2 h-2 rounded-full bg-[var(--border-strong)]" />
                    <span>{tx("Chưa làm", "Pending")}</span>
                  </span>
                </div>
              )}
            </div>
          </aside>
        </div>
      </div>
    </div>
  );
};
