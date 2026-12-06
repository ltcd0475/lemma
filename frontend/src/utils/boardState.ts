import type {
  BoardActionItem,
  BoardSheetItem,
  BoardStateData,
  ProjectStudioWorkspace,
  VisualActionPayload,
  VisualFigure,
} from "../types/index.ts";
import { APP_LANGUAGE_STORAGE_KEY, type AppLanguage } from "../i18n/core.ts";

const isEnLang = (): boolean => {
  if (typeof window === "undefined") return true;
  try {
    const raw = (window.localStorage.getItem(APP_LANGUAGE_STORAGE_KEY) || "").trim().toLowerCase();
    return !raw || !raw.startsWith("vi");
  } catch {
    return true;
  }
};

export function visualActionToBoardActionClient(
  vis: VisualActionPayload | null | undefined,
  figures: VisualFigure[] = []
): BoardActionItem | null {
  if (!vis || vis.action === "clear") return null;
  let figId = (vis.figure_id || "").trim();
  const matchedFig = figId
    ? figures.find((f) => f.figure_id === figId)
    : figures[0];
  if (!figId && matchedFig) {
    figId = matchedFig.figure_id;
  }
  const normalizedVis: VisualActionPayload = {
    ...vis,
    figure_id: figId,
  };
  return {
    op: "pin_figure",
    id: `pin_${figId || "stage"}`,
    figure_id: figId,
    title: matchedFig?.title || vis.label || figId || (isEnLang() ? "Figure" : "Hình minh họa"),
    caption: matchedFig?.caption || "",
    image_url: matchedFig?.image_url || "",
    page_number: matchedFig?.page_number ?? null,
    source_file: matchedFig?.source_file,
    source_label: matchedFig?.source_label,
    label: vis.label || "",
    visual_action: normalizedVis,
    source_kind: "ai",
  };
}

export function createInitialBoardState(defaultTitle?: string): BoardStateData {
  const title = defaultTitle || (isEnLang() ? "Sheet 1" : "Tờ nháp 1");
  return {
    active_sheet_id: "sheet_1",
    sheets: [{ sheet_id: "sheet_1", title, sheet_kind: "teacher", items: [] }],
  };
}

const STEP_BOARD_OPS = new Set([
  "write_eq",
  "transform_eq",
  "plot_math",
  "vector_space",
  "diagram_flow",
  "matrix_op",
  "pin_excerpt",
  "pin_figure",
  "pin_simulation",
  "trace_table",
  "fill_blank",
  "note",
]);

function nextStepNo(items: BoardActionItem[]): number {
  let maxNo = 0;
  for (const it of items) {
    if (typeof it.step_no === "number" && it.step_no > maxNo) {
      maxNo = it.step_no;
    }
  }
  return maxNo + 1;
}

export function appendLiveNarrationToBoard(
  prevState: BoardStateData,
  itemId: string,
  deltaText: string,
  maxChars: number = 340
): BoardStateData {
  if (!itemId || !deltaText) return prevState;
  const sheets = prevState.sheets || [];
  let changed = false;
  const nextSheets = sheets.map((sheet) => {
    const idx = sheet.items.findIndex((it) => it.id === itemId);
    if (idx < 0) return sheet;
    const item = sheet.items[idx];
    const current = item.narration || "";
    if (current.length >= maxChars) return sheet;
    const sep =
      current &&
      /[.!?:;)]$/.test(current) &&
      /^[A-Za-zÀ-ỹ0-9$\\]/.test(deltaText)
        ? " "
        : "";
    const combined = `${current}${sep}${deltaText}`.replace(/^\s+/, "");
    const clipped = combined.length > maxChars ? `${combined.slice(0, maxChars - 3)}...` : combined;
    if (clipped === current) return sheet;
    changed = true;
    const nextItems = [...sheet.items];
    nextItems[idx] = { ...item, narration: clipped };
    return { ...sheet, items: nextItems };
  });
  return changed ? { ...prevState, sheets: nextSheets } : prevState;
}

export function removeBoardSheetClient(
  prevState: BoardStateData,
  sheetId: string
): BoardStateData {
  const sheets = prevState.sheets || [];
  if (sheets.length <= 1) return prevState;
  const idx = sheets.findIndex((s) => s.sheet_id === sheetId);
  if (idx < 0) return prevState;
  const nextSheets = sheets.filter((s) => s.sheet_id !== sheetId);
  const nextActive =
    prevState.active_sheet_id === sheetId
      ? nextSheets[Math.max(0, idx - 1)]?.sheet_id || nextSheets[0].sheet_id
      : prevState.active_sheet_id;
  return { ...prevState, active_sheet_id: nextActive, sheets: nextSheets };
}

export function removeBoardItemClient(
  prevState: BoardStateData,
  sheetId: string,
  itemId: string
): BoardStateData {
  const sheets = prevState.sheets || [];
  let changed = false;
  const nextSheets = sheets.map((sh) => {
    if (sh.sheet_id !== sheetId) return sh;
    const filtered = sh.items.filter((it) => it.id !== itemId);
    if (filtered.length === sh.items.length) return sh;
    changed = true;
    return { ...sh, items: filtered };
  });
  return changed ? { ...prevState, sheets: nextSheets } : prevState;
}

export function applyBoardActionsClient(
  prevState: BoardStateData | null,
  actions: BoardActionItem[],
  defaultTitle?: string
): BoardStateData {
  const fallbackTitle = defaultTitle || (isEnLang() ? "Sheet 1" : "Tờ nháp 1");
  const base =
    prevState && prevState.sheets.length > 0
      ? structuredClone(prevState)
      : createInitialBoardState(fallbackTitle);

  const sheets = base.sheets;

  const getActiveSheet = (): BoardSheetItem => {
    return sheets.find((s) => s.sheet_id === base.active_sheet_id) || sheets[0];
  };

  for (const act of actions || []) {
    if (!act || !act.op) continue;

    if (act.op === "new_sheet") {
      const sid = act.sheet_id || act.id || `sheet_${sheets.length + 1}`;
      const kind =
        act.sheet_kind || (act.source_kind === "student" ? "student" : "teacher");
      const existing = sheets.find((s) => s.sheet_id === sid);
      if (!existing) {
        sheets.push({
          sheet_id: sid,
          title:
            act.title ||
            act.label ||
            (isEnLang() ? `Sheet ${sheets.length + 1}` : `Tờ nháp ${sheets.length + 1}`),
          sheet_kind: kind,
          items: [],
        });
      } else {
        if (act.title) existing.title = act.title;
        if (act.sheet_kind) existing.sheet_kind = act.sheet_kind;
      }
      base.active_sheet_id = sid;
      continue;
    }

    if (act.sheet_id) {
      const targetSid = act.sheet_id;
      if (!sheets.some((s) => s.sheet_id === targetSid)) {
        sheets.push({
          sheet_id: targetSid,
          title:
            act.title ||
            (isEnLang() ? `Sheet ${sheets.length + 1}` : `Tờ nháp ${sheets.length + 1}`),
          sheet_kind:
            act.sheet_kind || (act.source_kind === "student" ? "student" : "teacher"),
          items: [],
        });
      }
      base.active_sheet_id = targetSid;
    }

    const sheet = getActiveSheet();
    const items = sheet.items;

    if (act.op === "trace_step") {
      const tid = act.table_id || "trace_1";
      let tbl = items.find((it) => it.op === "trace_table" && it.id === tid);
      if (!tbl) {
        tbl = {
          op: "trace_table",
          id: tid,
          step_no: act.step_no ?? nextStepNo(items),
          narration: act.narration || "",
          title: act.title || (isEnLang() ? "Trace Table" : "Bảng chạy tay"),
          headers: [...(act.headers || [])],
          rows: [],
        };
        items.push(tbl);
      } else {
        if ((!tbl.headers || tbl.headers.length === 0) && act.headers?.length) {
          tbl.headers = [...act.headers];
        }
        if (act.narration) {
          tbl.narration = act.narration;
        }
      }
      if (act.row_values && act.row_values.length > 0) {
        const rows = tbl.rows || [];
        const prevRow = rows[rows.length - 1];
        const isDup =
          Array.isArray(prevRow) &&
          prevRow.length === act.row_values.length &&
          prevRow.every((val, i) => val === act.row_values![i]);
        if (!isDup) {
          tbl.rows = [...rows, [...act.row_values]];
        }
      }
      continue;
    }

    if (act.op === "emphasize" || act.op === "strike_out") {
      const tid = act.target_id || "";
      let matchedSheet: BoardSheetItem = sheet;
      let matched = tid ? items.find((it) => it.id === tid) : undefined;
      if (!matched && tid) {
        for (const s of sheets) {
          matched = s.items.find((it) => it.id === tid);
          if (matched) {
            matchedSheet = s;
            break;
          }
        }
      }
      if (matched) {
        const prevAnns = matched.annotations || [];
        const lastAnn = prevAnns[prevAnns.length - 1];
        const isDupAnn =
          Boolean(lastAnn) &&
          lastAnn.op === act.op &&
          (lastAnn.label || "") === (act.label || "") &&
          (lastAnn.reason || "") === (act.reason || "") &&
          (lastAnn.color || "") === (act.color || "");
        if (!isDupAnn) {
          matched.annotations = [...prevAnns, act];
        }
        if (act.op === "strike_out") {
          matched.struck_out = true;
          matched.strike_reason = act.reason || act.label || act.text || "";
          if (matched.op === "fill_blank") {
            matched.filled_correct = false;
          }
        } else if (act.color === "emerald") {
          matched.struck_out = false;
          matched.filled_correct = true;
          if (act.label) {
            matched.filled_value = act.label;
          }
          if (tid) {
            const staleIds = new Set([`remedy_${tid}`, `scaffold_${tid}`]);
            matchedSheet.items = matchedSheet.items.filter((it) => !staleIds.has(it.id));
          }
        }
        continue;
      }
    }

    if (act.op === "pin_figure" && act.figure_id && act.source_kind !== "student") {
      const existingFig = items.find(
        (it) =>
          it.op === "pin_figure" &&
          it.figure_id === act.figure_id &&
          it.source_kind !== "student"
      );
      if (existingFig) {
        if (act.title) existingFig.title = act.title;
        if (act.caption) existingFig.caption = act.caption;
        if (act.image_url) existingFig.image_url = act.image_url;
        if (act.section_ref) existingFig.section_ref = act.section_ref;
        if (act.narration) existingFig.narration = act.narration;
        if (act.page_number != null) existingFig.page_number = act.page_number;
        if (act.crop_box) existingFig.crop_box = act.crop_box;
        if (act.visual_action) existingFig.visual_action = act.visual_action;
        if (act.label) existingFig.label = act.label;
        continue;
      }
    }

    if (act.op === "pin_simulation" && act.simulation_id && act.source_kind !== "student") {
      const existingSim = items.find(
        (it) =>
          it.op === "pin_simulation" &&
          it.simulation_id === act.simulation_id &&
          it.source_kind !== "student"
      );
      if (existingSim) {
        if (act.title) existingSim.title = act.title;
        if (act.narration) existingSim.narration = act.narration;
        if (act.simulation) existingSim.simulation = act.simulation;
        if (act.preset_params) existingSim.preset_params = act.preset_params;
        if (act.challenge) existingSim.challenge = act.challenge;
        continue;
      }
    }

    const existingIdx = items.findIndex((it) => it.id === act.id);
    if (existingIdx >= 0) {
      const prev = items[existingIdx];
      items[existingIdx] = {
        ...act,
        annotations: prev.annotations,
        step_no: act.step_no ?? prev.step_no,
        narration: act.narration || prev.narration,
        filled_value: act.filled_value ?? prev.filled_value,
        filled_correct: act.filled_correct ?? prev.filled_correct,
      };
      continue;
    }

    const newItem: BoardActionItem = {
      ...act,
      step_no:
        act.step_no ?? (STEP_BOARD_OPS.has(act.op) ? nextStepNo(items) : undefined),
    };

    if (act.insert_after) {
      const afterIdx = items.findIndex((it) => it.id === act.insert_after);
      if (afterIdx >= 0) {
        items.splice(afterIdx + 1, 0, newItem);
        continue;
      }
    }

    items.push(newItem);
  }

  return base;
}

export function buildStudySheetMarkdown(params: {
  fileName: string;
  sectionName: string;
  boardState: BoardStateData;
  masteredConcepts?: string[];
  fullNotes?: string;
  language?: AppLanguage;
}): string {
  const {
    fileName,
    sectionName,
    boardState,
    masteredConcepts = [],
    fullNotes = "",
    language = "vi",
  } = params;
  const isEn = language === "en";
  const tx = (vi: string, en: string) => (isEn ? en : vi);
  const lines: string[] = [
    `# ${tx("Vở Nháp Ôn Tập", "Study Sheet")}: ${sectionName || tx("Bài học Omni-Tutor", "Omni-Tutor Lesson")}`,
    `> **${tx("Học liệu", "Source")}:** ${fileName || tx("Không rõ", "Unknown")}`,
  ];
  if (masteredConcepts.length > 0) {
    lines.push(`> **${tx("Khái niệm đã nắm vững", "Mastered Concepts")}:** ${masteredConcepts.join(", ")}`);
  }
  lines.push("", "---");

  boardState.sheets.forEach((sheet, idx) => {
    const tag = sheet.sheet_kind === "student" ? tx(" [Nháp của em]", " [My Scratchpad]") : "";
    lines.push(`\n## ${tx("Tờ", "Sheet")} ${idx + 1}: ${sheet.title || sheet.sheet_id}${tag}\n`);
    for (const item of sheet.items) {
      const stepPrefix = item.step_no ? `**[${tx("Bước", "Step")} ${item.step_no}]** ` : "";
      if (item.op === "write_eq" || item.op === "transform_eq") {
        if (item.reason) lines.push(`${stepPrefix}*${tx("Biến đổi", "Transform")} (${item.reason}):*`);
        else if (stepPrefix) lines.push(stepPrefix);
        lines.push(`$$\n${item.latex || ""}\n$$`);
        if (item.narration) lines.push(`- *${tx("Lời giảng của Thầy", "Tutor explanation")}:* ${item.narration}`);
        if (item.note) lines.push(`- ${tx("Ghi chú", "Note")}: ${item.note}`);
        if (item.struck_out) lines.push(`- **[${tx("ĐÃ GẠCH BỎ", "STRUCK OUT")}]**: ${item.strike_reason || ""}`);
      } else if (item.op === "add_node") {
        lines.push(`- **[${tx("Khối sơ đồ", "Node")} \`${item.id}\`]**: ${item.label || item.concept_id || ""}`);
      } else if (item.op === "connect") {
        lines.push(`  - \`${item.from_id}\` → \`${item.to_id}\` ${item.label ? `(*${item.label}*)` : ""}`);
      } else if (item.op === "diagram_flow") {
        const isArg =
          item.style === "argument" ||
          item.style === "case_comparison" ||
          item.style === "dialectic";
        const defaultFlowTitle = isArg
          ? tx("Sơ đồ lập luận & phản biện", "Argument & Counter-Argument Flow")
          : tx("Sơ đồ luồng biến đổi", "Concept Flow Diagram");
        lines.push(`\n${stepPrefix}**${item.title || defaultFlowTitle}**`);
        for (const n of item.nodes || []) {
          lines.push(`- \`${n.id}\`: **${n.label}**${n.sublabel ? ` — ${n.sublabel}` : ""}`);
        }
        for (const ed of item.edges || []) {
          lines.push(`  - \`${ed.from}\` → \`${ed.to}\`${ed.label ? ` (*${ed.label}*)` : ""}`);
        }
        if (item.narration) {
          lines.push(`- *${tx("Lời giảng", "Explanation")}:* ${item.narration}`);
        }
        lines.push("");
      } else if (item.op === "trace_table") {
        const headers = item.headers || [];
        if (headers.length > 0) {
          lines.push(`\n${stepPrefix}**${item.title || tx("Bảng chạy tay", "Trace Table")}**\n`);
          lines.push(`| ${headers.join(" | ")} |`);
          lines.push(`| ${headers.map(() => "---").join(" | ")} |`);
          for (const row of item.rows || []) {
            lines.push(`| ${row.join(" | ")} |`);
          }
          if (item.narration) lines.push(`\n- *${tx("Lời giảng", "Explanation")}:* ${item.narration}`);
          lines.push("");
        }
      } else if (item.op === "note") {
        const tonePrefix =
          item.tone === "counterargument" || item.tone === "rebuttal"
            ? `[${tx("Tình huống phản biện", "Counter-Argument Case")}] `
            : item.tone === "case_study"
              ? `[${tx("Tình huống thực tiễn", "Case Study")}] `
              : item.tone === "citation"
                ? `[${tx("Dẫn chứng học thuật", "Citation Evidence")}] `
                : "";
        lines.push(`> ${stepPrefix}${tonePrefix}**${item.title || tx("Ghi chú", "Note")}:** ${item.text || item.narration || ""}`);
      } else if (item.op === "fill_blank") {
        const val = item.filled_value || item.expected || "[?]";
        lines.push(`- ${stepPrefix}**${item.title || tx("Bài tập trên bảng", "Board Exercise")}:** ${item.markdown || item.text || ""}`);
        if (item.prompt_latex) lines.push(`  $$\n  ${item.prompt_latex}\n  $$`);
        lines.push(`  - ${tx("Đáp án / bài làm", "Answer / Work")}: ${val}`);
      } else if (item.op === "pin_excerpt") {
        const locParts = [
          item.source_label || "",
          item.page_number ? `${tx("Trang", "Page")} ${item.page_number}` : "",
          item.section_ref || "",
        ].filter(Boolean);
        const locLabel = locParts.length > 0 ? ` (${locParts.join(" · ")})` : "";
        const prefix =
          item.source_kind === "student"
            ? tx("Trích đoạn em hỏi", "Student Excerpt")
            : item.style === "citation_compare"
              ? tx("Trích dẫn đối chiếu", "Comparative Citation")
              : tx("Trích giáo trình", "Textbook Excerpt");
        lines.push(`\n> **📌 ${prefix}${item.title ? `: ${item.title}` : ""}${locLabel}**`);
        const body = (item.markdown || item.text || "").trim();
        for (const bl of body.split("\n")) {
          lines.push(`> ${bl}`);
        }
        if (item.narration) lines.push(`> *${tx("Lời giảng", "Explanation")}:* ${item.narration}`);
        lines.push("");
      } else if (item.op === "pin_figure") {
        const pageLabel = item.page_number ? ` (${tx("Trang", "Page")} ${item.page_number})` : "";
        lines.push(`\n**🖼️ ${item.title || item.figure_id || tx("Hình minh họa", "Figure")}${pageLabel}**`);
        if (item.caption) lines.push(`- ${tx("Chú thích", "Caption")}: *${item.caption}*`);
        if (item.image_url) lines.push(`- ${tx("Ảnh gốc", "Source image")}: \`${item.image_url}\``);
        lines.push("");
      } else if (item.op === "pin_simulation") {
        lines.push(`\n**[${tx("Mô phỏng tương tác", "Interactive Simulation")}]: ${item.title || item.simulation?.title || "Micro-Lab"}**`);
        if (item.narration) lines.push(`- *${tx("Ghi chú", "Note")}:* ${item.narration}`);
        lines.push("");
      }
    }
  });

  if (fullNotes.trim()) {
    const cleanNotes = fullNotes
      .trim()
      .replace(/\[[^\]]+\]\(board:([a-zA-Z0-9_:-]+)\)/g, `*(${tx("xem", "see")} \`#$1\` ${tx("trên bảng", "on board")})*`);
    lines.push(`\n---\n\n## ${tx("Chi tiết Lời Giảng Tổng hợp", "Compiled Lecture Notes")}\n`, cleanNotes);
  }

  return lines.join("\n");
}

export function buildProjectPortfolioMarkdown(params: {
  workspace: ProjectStudioWorkspace;
  courseTitle?: string;
  disciplineLabel?: string;
  language?: AppLanguage;
}): string {
  const { workspace, courseTitle = "", disciplineLabel = "", language = "vi" } = params;
  const isEn = language === "en";
  const tx = (vi: string, en: string) => (isEn ? en : vi);

  const milestones = [...(workspace.milestones || [])].sort(
    (a, b) => (a.order_index ?? 0) - (b.order_index ?? 0)
  );
  const completedCount = milestones.filter((m) => m.status === "completed").length;

  const lines: string[] = [
    `# ${tx("Hồ sơ Tổng kết Dự án", "Capstone Project Portfolio")}: ${workspace.title || tx("Dự án học tập", "Learning Project")}`,
  ];
  if (courseTitle.trim()) {
    lines.push(`> **${tx("Môn học", "Course")}:** ${courseTitle.trim()}`);
  }
  lines.push(
    `> **${tx("Ngành / Phong cách", "Discipline")}:** ${disciplineLabel || workspace.discipline}`,
    `> **${tx("Tiến độ", "Progress")}:** ${completedCount}/${milestones.length} ${tx("cột mốc", "milestones")} (${Math.round(workspace.completion_percent || 0)}%)`
  );
  if (workspace.summary?.trim()) {
    lines.push("", workspace.summary.trim());
  }
  lines.push("", "---");

  for (const ms of milestones) {
    const statusLabel =
      ms.status === "completed"
        ? tx("Hoàn thành", "Completed")
        : ms.status === "submitted"
          ? tx("Đã nộp", "Submitted")
          : ms.status === "in_progress"
            ? tx("Đang thực hiện", "In Progress")
            : ms.status === "available"
              ? tx("Sẵn sàng", "Available")
              : tx("Chờ chương", "Locked");
    lines.push(
      `\n## M${(ms.order_index ?? 0) + 1}: ${ms.title} [${statusLabel}]`
    );
    if (ms.linked_chapter) {
      const secText = ms.linked_sections?.length
        ? ` — ${ms.linked_sections.join(", ")}`
        : "";
      lines.push(`- **${tx("Chương liên kết", "Linked Chapter")}:** ${ms.linked_chapter}${secText}`);
    }
    if (ms.description?.trim()) {
      lines.push(`- **${tx("Mục tiêu", "Objective")}:** ${ms.description.trim()}`);
    }
    if (ms.concept_badges?.length) {
      const badgeStr = ms.concept_badges
        .map((b) => `${b.label} (${b.status})`)
        .join(", ");
      lines.push(`- **${tx("Khái niệm nền", "Foundation Concepts")}:** ${badgeStr}`);
    }

    const revisions = [...(ms.revisions || [])].sort(
      (a, b) => (a.version ?? 0) - (b.version ?? 0)
    );
    const latestRevision = revisions.length > 0 ? revisions[revisions.length - 1] : null;

    for (const deliv of ms.deliverables || []) {
      const delivRev = [...revisions]
        .reverse()
        .find((r) => r.deliverable_id === deliv.deliverable_id);
      const draftText = (deliv.draft_content || delivRev?.draft_snapshot || "").trim();
      const citations = deliv.citations?.length
        ? deliv.citations
        : delivRev?.citations_snapshot || [];
      const stateTag = deliv.is_verified
        ? tx("Đã nghiệm thu", "Verified")
        : draftText
          ? tx("Bản nháp / Đang làm", "Draft")
          : tx("Chưa có nội dung", "Not started");

      lines.push(`\n### ${deliv.title} (${stateTag})`);
      if (draftText) {
        lines.push("", draftText);
      } else {
        lines.push(`*${tx("Chưa có nội dung bài làm.", "No deliverable content yet.")}*`);
      }

      if (citations.length > 0) {
        lines.push(`\n**${tx("Trích dẫn nguồn giáo trình", "Textbook Citations")}:**`);
        for (const cit of citations) {
          const loc = [
            cit.source_file || "",
            cit.section_name || "",
            cit.page_number != null ? `${tx("Tr.", "p.")}${cit.page_number}` : "",
          ]
            .filter(Boolean)
            .join(" · ");
          const quotePart = cit.quote?.trim() ? ` — *"${cit.quote.trim()}"*` : "";
          lines.push(`- ${loc || tx("Tài liệu học tập", "Course Source")}${quotePart}`);
        }
      }
    }

    const criteriaResults = latestRevision?.criteria_results || [];
    if (criteriaResults.length > 0) {
      lines.push(
        `\n**${tx("Kết quả nghiệm thu Rubric", "Rubric Verification")} (v${latestRevision?.version ?? 1}):**`
      );
      for (const cr of criteriaResults) {
        const verdictTag =
          cr.status === "met"
            ? "MET"
            : cr.status === "partial"
              ? "PARTIAL"
              : "UNMET";
        const sympyTag =
          cr.sympy_verified === true
            ? " · SymPy ✓"
            : cr.sympy_verified === false
              ? " · SymPy ✗"
              : "";
        lines.push(`- [${verdictTag}${sympyTag}] ${cr.criterion_text}`);
        if (cr.source_evidence_quote?.trim()) {
          const srcLoc = [
            cr.source_section || "",
            cr.source_page != null ? `${tx("Tr.", "p.")}${cr.source_page}` : "",
          ]
            .filter(Boolean)
            .join(" · ");
          lines.push(
            `  - ${tx("Đối chiếu nguồn", "Source evidence")}${srcLoc ? ` (${srcLoc})` : ""}: "${cr.source_evidence_quote.trim()}"`
          );
        }
      }
    } else if (ms.acceptance_criteria?.length) {
      lines.push(`\n**${tx("Tiêu chí nghiệm thu", "Acceptance Criteria")}:**`);
      for (const crit of ms.acceptance_criteria) {
        lines.push(`- [ ] ${crit}`);
      }
    }
  }

  const blocks = workspace.building_blocks || [];
  if (blocks.length > 0) {
    lines.push(
      `\n---\n\n## ${tx("Phụ lục: Khay Bổ đề & Nguyên liệu đã ghim", "Appendix: Pinned Building Blocks")}`
    );
    for (const blk of blocks) {
      const refLoc = [
        blk.source_surface,
        blk.section_ref || "",
        blk.page_number != null ? `${tx("Tr.", "p.")}${blk.page_number}` : "",
      ]
        .filter(Boolean)
        .join(" · ");
      lines.push(`\n### [${blk.kind}] ${blk.title || blk.block_id}${refLoc ? ` (${refLoc})` : ""}`);
      if (blk.latex?.trim()) {
        lines.push(`$$\n${blk.latex.trim()}\n$$`);
      }
      if (blk.content?.trim()) {
        lines.push(blk.content.trim());
      }
      if (blk.diagram_spec?.trim()) {
        lines.push("```json\n" + blk.diagram_spec.trim() + "\n```");
      }
    }
  }

  return lines.join("\n");
}
