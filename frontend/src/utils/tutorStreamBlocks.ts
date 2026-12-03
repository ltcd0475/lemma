import type {
  ActiveLessonSession,
  ChatMessage,
  ParkedSectionSession,
  SectionDetail,
  SectionHandoverData,
} from "../types/index.ts";

export type TutorStreamRenderBlock =
  | {
      kind: "milestone";
      key: string;
      section: string;
      handover: SectionHandoverData;
      turnCount: number;
    }
  | {
      kind: "parked_pop";
      key: string;
      parked: ParkedSectionSession;
      turnCount: number;
    }
  | {
      kind: "message";
      key: string;
      msg: ChatMessage;
    };

export interface ComputeTutorStreamBlocksParams {
  messages: ChatMessage[];
  activeSession: ActiveLessonSession | null;
  handovers: SectionHandoverData[];
  parkedSessions: ParkedSectionSession[];
  sections?: SectionDetail[];
  currentSectionDetail: SectionDetail | null;
  selectedSection: string;
  isCourseTrunk: boolean;
  isGlobalHub: boolean;
  tx: (vi: string, en: string) => string;
}

export function computeTutorStreamBlocks({
  messages,
  activeSession,
  handovers,
  parkedSessions,
  sections = [],
  currentSectionDetail,
  selectedSection,
  isCourseTrunk,
  isGlobalHub,
  tx,
}: ComputeTutorStreamBlocksParams): TutorStreamRenderBlock[] {
  const trimmedSelectedSection = String(selectedSection || "").trim();

  const parkedMap = new Map<string, ParkedSectionSession>();
  for (const ps of parkedSessions) {
    const secName = String(ps?.section ?? "").trim();
    if (secName) {
      parkedMap.set(secName, { ...ps, section: secName });
    }
  }
  const activeSessionSec = String(activeSession?.section ?? "").trim();
  if (activeSession && activeSessionSec && !parkedMap.has(activeSessionSec)) {
    parkedMap.set(activeSessionSec, {
      section: activeSessionSec,
      status: activeSession.status,
      current_step_idx: activeSession.current_step_idx,
      total_steps: activeSession.total_steps,
      depth_mode: activeSession.depth_mode,
    });
  }

  const handoverMap = new Map<string, SectionHandoverData>();
  for (const h of handovers) {
    const fromSec = String(h?.from_section ?? "").trim();
    if (fromSec && !parkedMap.has(fromSec)) {
      handoverMap.set(fromSec, { ...h, from_section: fromSec });
    }
  }
  for (const m of messages) {
    const sc = m.metadata?.summary_card;
    const scSec = String(sc?.section ?? "").trim();
    if (
      m.metadata?.is_summary_card &&
      sc &&
      scSec &&
      !sc.next_sub_title &&
      !parkedMap.has(scSec)
    ) {
      if (!handoverMap.has(scSec)) {
        handoverMap.set(
          scSec,
          sc.handover_digest || {
            from_section: scSec,
            key_formulas: [],
            student_insights: sc.mastered_concepts || [],
            unresolved_notes: sc.unresolved_concepts || [],
            summary_text: tx(
              `Đã hoàn thành mục "${scSec}".`,
              `Completed "${scSec}".`
            ),
          }
        );
      }
    }
  }

  // Map unified-syllabus slice section names -> parent unified section title(s)
  const sliceToUnifiedMap = new Map<string, Set<string>>();
  const allSectionDetails: SectionDetail[] = [...sections];
  if (currentSectionDetail) {
    allSectionDetails.push(currentSectionDetail);
  }
  for (const secDetail of allSectionDetails) {
    const unifiedSec = String(secDetail?.section ?? "").trim();
    if (!unifiedSec) continue;
    for (const sl of secDetail.source_slices || []) {
      const sliceSec = String(sl?.section ?? "").trim();
      if (!sliceSec || sliceSec === unifiedSec) continue;
      let targets = sliceToUnifiedMap.get(sliceSec);
      if (!targets) {
        targets = new Set<string>();
        sliceToUnifiedMap.set(sliceSec, targets);
      }
      targets.add(unifiedSec);
    }
  }

  const totalTurnsBySec = new Map<string, number>();
  for (const m of messages) {
    const scope =
      m.metadata?.frame_tier === "course"
        ? ""
        : String(m.metadata?.section_scope ?? "").trim();
    if (!scope) continue;
    const countedKeys = new Set<string>([scope]);
    const unifiedTargets = sliceToUnifiedMap.get(scope);
    if (unifiedTargets) {
      for (const u of unifiedTargets) {
        countedKeys.add(u);
      }
    }
    for (const key of countedKeys) {
      totalTurnsBySec.set(key, (totalTurnsBySec.get(key) || 0) + 1);
    }
  }

  const blocks: TutorStreamRenderBlock[] = [];

  // 1. Level 0 Global Hub (`Sảnh chính` — cross-course study advisor)
  if (isGlobalHub) {
    for (const m of messages) {
      const tier = m.metadata?.frame_tier;
      const secScope = String(m.metadata?.section_scope ?? "").trim();
      if (tier === "global" || (!secScope && !m.metadata?.course_id)) {
        blocks.push({ kind: "message", key: m.id, msg: m });
      }
    }
    return blocks;
  }

  // 2. Inside a Section Pop (Frame 1): strict isolation — ONLY this section's turns + any global turn delegated FROM this section
  if (!isCourseTrunk && trimmedSelectedSection) {
    const popSections = new Set<string>([trimmedSelectedSection]);
    const matchedDetail =
      currentSectionDetail &&
      String(currentSectionDetail.section ?? "").trim() ===
        trimmedSelectedSection
        ? currentSectionDetail
        : null;
    for (const sl of matchedDetail?.source_slices || []) {
      const rawSec = String(sl?.section ?? "").trim();
      if (rawSec) popSections.add(rawSec);
    }
    for (const m of messages) {
      const secScope = String(m.metadata?.section_scope ?? "").trim();
      const delegatedFrom = String(
        m.metadata?.delegated_from_section ?? ""
      ).trim();
      const belongsToPop =
        (m.metadata?.frame_tier !== "course" && popSections.has(secScope)) ||
        popSections.has(delegatedFrom);
      if (belongsToPop) {
        blocks.push({ kind: "message", key: m.id, msg: m });
      }
    }
    return blocks;
  }

  // 3. Course Trunk (`Mạch chính` — Frame 0): completed Milestone Capsules + Parked Pop Cards + Course-level Q&A
  for (const [sec, ho] of handoverMap.entries()) {
    blocks.push({
      kind: "milestone",
      key: `ms_${sec}`,
      section: sec,
      handover: ho,
      turnCount: totalTurnsBySec.get(sec) || 0,
    });
  }

  for (const [sec, ps] of parkedMap.entries()) {
    blocks.push({
      kind: "parked_pop",
      key: `parked_${sec}`,
      parked: ps,
      turnCount: totalTurnsBySec.get(sec) || 0,
    });
  }

  for (const m of messages) {
    const secScope = String(m.metadata?.section_scope ?? "").trim();
    const isCourseMsg = m.metadata?.frame_tier === "course" || !secScope;
    if (
      isCourseMsg &&
      !m.metadata?.is_return_digest &&
      !m.metadata?.is_summary_card &&
      m.metadata?.frame_tier !== "global"
    ) {
      blocks.push({ kind: "message", key: m.id, msg: m });
    }
  }

  return blocks;
}
