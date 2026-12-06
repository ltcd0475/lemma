import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { buildProjectPortfolioMarkdown } from "../src/utils/boardState.ts";
import {
  getProjectDifficultyLabel,
  mergeLocalizedProjectStatePreservingUserContent,
  mergeLocalizedProjectWorkspacePreservingUserContent,
  resolveNoProjectReasonText,
  resolveProjectTemplateConfig,
} from "../src/utils/stage2CourseState.ts";
import {
  DISCIPLINE_CATEGORIES,
  type CourseProjectState,
  type ProjectStudioWorkspace,
} from "../src/types/futureStages.ts";

function makeSampleWorkspace(overrides: Partial<ProjectStudioWorkspace> = {}): ProjectStudioWorkspace {
  return {
    project_id: "proj_1",
    course_id: "course_1",
    user_id: "guest_01",
    title: "Dự án Hệ thống Tuyến tính",
    summary: "Tóm tắt mặc định tiếng Việt",
    discipline: DISCIPLINE_CATEGORIES.STEM_THEORETICAL,
    milestones: [
      {
        milestone_id: "ms_1",
        title: "Cột mốc 1: Không gian Vector",
        description: "Chứng minh tính độc lập tuyến tính",
        status: "in_progress",
        order_index: 0,
        linked_chapter: "Chương 1: Không gian Vector",
        linked_sections: ["1.1 Không gian con"],
        required_concept_ids: ["c_vec", "c_basis"],
        concept_badges: [
          {
            concept_id: "c_vec",
            label: "Không gian con",
            status: "learned",
            misconception_detail: "",
          },
          {
            concept_id: "c_basis",
            label: "Cơ sở & Số chiều",
            status: "has_misconception",
            misconception_detail: "Nhầm lẫn giữa tập sinh và cơ sở tối tiểu",
          },
        ],
        template_kind: "stem_symbolic",
        acceptance_criteria: [
          "Chứng minh tổ hợp tuyến tính bằng 0 suy ra mọi hệ số bằng 0",
          "Đối chiếu định lý số chiều trong giáo trình",
        ],
        deliverables: [
          {
            deliverable_id: "del_1",
            title: "Chứng minh hình thức",
            description: "Bản chứng minh LaTeX",
            artifact_type: "report",
            acceptance_criteria: ["Chứng minh đúng"],
            file_path: "proof.md",
            is_verified: false,
            feedback: "",
            draft_content: "Xét phương trình $$\\sum_{i=1}^n c_i v_i = 0$$.",
            citations: [
              {
                citation_id: "cit_1",
                source_file: "linalg.pdf",
                section_name: "1.1 Không gian con",
                page_number: 14,
                quote: "A basis is a linearly independent spanning set.",
              },
            ],
            updated_at_ms: 1000,
          },
        ],
        revisions: [
          {
            revision_id: "rev_1",
            version: 1,
            submitted_at_ms: 500,
            deliverable_id: "del_1",
            draft_snapshot: "Nháp v1",
            citations_snapshot: [],
            passed: false,
            criteria_results: [
              {
                criterion_index: 0,
                criterion_text: "Chứng minh tổ hợp tuyến tính",
                status: "partial",
                student_evidence_quote: "c_1 v_1 + c_2 v_2 = 0",
                source_evidence_quote: "Every vector has a unique linear combination.",
                source_section: "1.1 Không gian con",
                source_page: 14,
                evidence_guard_passed: true,
                sympy_verified: true,
                feedback: "Thiếu bước suy ra c_i = 0.",
              },
            ],
            socratic_hint: "Thử áp dụng tính chất ma trận khả nghịch ở bước cuối xem?",
            hint_level: 1,
            anti_spoiler_filtered: true,
            misconception_concepts: ["c_basis"],
            recommended_chapter: "Chương 1: Không gian Vector",
            recommended_section: "1.1 Không gian con",
          },
        ],
      },
    ],
    chapter_links: [],
    active_milestone_id: "ms_1",
    completion_percent: 50,
    created_at_ms: 100,
    updated_at_ms: 1000,
    building_blocks: [
      {
        block_id: "blk_1",
        milestone_id: "ms_1",
        kind: "formula",
        title: "Linear Combination",
        content: "Basis uniqueness identity",
        latex: "\\sum_{i=1}^n c_i v_i = 0 \\implies c_i = 0",
        diagram_spec: "",
        source_surface: "scratchpad",
        section_ref: "1.1 Không gian con",
        page_number: 14,
        source_file: "linalg.pdf",
        created_at_ms: 800,
      },
    ],
    custom_title_authored: false,
    custom_summary_authored: false,
    language: "vi",
    ...overrides,
  };
}

describe("Stage 3 Project Studio helpers, EN|VI preservation & Portfolio Export", () => {
  it("resolves discipline-adaptive starter templates for Law/Social vs STEM/Code vs General in VI and EN", () => {
    const stemVi = resolveProjectTemplateConfig(DISCIPLINE_CATEGORIES.COMPUTER_SCIENCE, undefined, "vi");
    const stemEn = resolveProjectTemplateConfig(DISCIPLINE_CATEGORIES.STEM_THEORETICAL, undefined, "en");
    const lawVi = resolveProjectTemplateConfig(DISCIPLINE_CATEGORIES.HUMANITIES_LAW, undefined, "vi");
    const lawEn = resolveProjectTemplateConfig(DISCIPLINE_CATEGORIES.ECONOMICS_FINANCE, undefined, "en");
    const genEn = resolveProjectTemplateConfig(DISCIPLINE_CATEGORIES.GENERAL, undefined, "en");

    assert.equal(stemVi.style, "stem_symbolic");
    assert.equal(stemEn.style, "stem_symbolic");
    assert.ok(stemEn.starterMarkdown.includes("$$"));
    assert.ok(stemVi.starterMarkdown.includes("SymPy"));

    assert.equal(lawVi.style, "argument_case");
    assert.equal(lawEn.style, "argument_case");
    assert.ok(lawEn.starterMarkdown.includes("Counter-Argument"));
    assert.ok(lawVi.starterMarkdown.includes("Phản biện"));

    assert.equal(genEn.style, "balanced");
    assert.ok(genEn.starterMarkdown.includes("Verification"));
  });

  it("localizes no-project reason codes and difficulty labels in VI and EN", () => {
    assert.match(
      resolveNoProjectReasonText("", "reference_doc", "en"),
      /Reference\/glossary/i
    );
    assert.match(
      resolveNoProjectReasonText("", "reference_doc", "vi"),
      /tra cứu/i
    );
    assert.match(
      resolveNoProjectReasonText("", "reference_headings", "en"),
      /Reference or index/i
    );
    assert.match(
      resolveNoProjectReasonText("", "short_doc", "en"),
      /Short document/i
    );
    assert.equal(resolveNoProjectReasonText("Custom reason", "", "en"), "Custom reason");

    assert.equal(getProjectDifficultyLabel("starter", "en"), "Starter");
    assert.equal(getProjectDifficultyLabel("starter", "vi"), "Cơ bản");
    assert.equal(getProjectDifficultyLabel("intermediate", "en"), "Intermediate");
    assert.equal(getProjectDifficultyLabel("intermediate", "vi"), "Trung bình");
    assert.equal(getProjectDifficultyLabel("advanced", "en"), "Advanced");
    assert.equal(getProjectDifficultyLabel("advanced", "vi"), "Nâng cao");
  });

  it("switches system-generated EN|VI project fields while strictly preserving custom_title, custom_summary & draft_content", () => {
    const prevWs = makeSampleWorkspace({
      title: "My Custom Capstone Title",
      summary: "My custom learner summary that must never be overwritten",
      custom_title_authored: true,
      custom_summary_authored: true,
    });
    const prevState: CourseProjectState = {
      course_id: "course_1",
      enabled: true,
      frozen: false,
      selection_mode: "custom",
      recommend_no_project: false,
      recommend_no_project_reason: "",
      suggestions: [
        {
          suggestion_id: "s1",
          title: "Gợi ý tiếng Việt",
          summary: "Mô tả tiếng Việt",
          project_type: "research",
          discipline: DISCIPLINE_CATEGORIES.STEM_THEORETICAL,
          difficulty: "intermediate",
          deliverables: ["Báo cáo"],
        },
      ],
      workspace: prevWs,
      chapter_links: [],
      updated_at_ms: 1000,
    };

    const nextEnWs = makeSampleWorkspace({
      title: "English System Generated Title",
      summary: "English system generated summary",
      language: "en",
      custom_title_authored: false,
      custom_summary_authored: false,
      milestones: [
        {
          ...prevWs.milestones[0],
          title: "Milestone 1: Vector Spaces",
          description: "Prove linear independence rigorously",
          linked_chapter: "Chapter 1: Vector Spaces",
          acceptance_criteria: [
            "Show trivial linear combination implies zero coefficients",
            "Cross-check dimension theorem in textbook",
          ],
          deliverables: [
            {
              ...prevWs.milestones[0].deliverables[0],
              title: "Formal Proof",
              description: "LaTeX proof document",
              draft_content: "",
              citations: [],
              updated_at_ms: 900,
            },
          ],
          revisions: [],
        },
      ],
      building_blocks: undefined,
    });

    const nextEnState: CourseProjectState = {
      ...prevState,
      suggestions: [
        {
          suggestion_id: "s1",
          title: "English Suggestion",
          summary: "English summary",
          project_type: "research",
          discipline: DISCIPLINE_CATEGORIES.STEM_THEORETICAL,
          difficulty: "intermediate",
          deliverables: ["Report"],
        },
      ],
      workspace: nextEnWs,
      updated_at_ms: 1200,
    };

    const dirtyDrafts = {
      del_1: "Unsaved learner KaTeX proof $$Ax = 0$$",
    };

    const merged = mergeLocalizedProjectStatePreservingUserContent(
      prevState,
      nextEnState,
      dirtyDrafts
    );

    assert.ok(merged?.workspace);
    // System-generated fields updated to EN
    assert.equal(merged.suggestions[0].title, "English Suggestion");
    assert.equal(merged.workspace.milestones[0].title, "Milestone 1: Vector Spaces");
    assert.equal(
      merged.workspace.milestones[0].acceptance_criteria[0],
      "Show trivial linear combination implies zero coefficients"
    );
    // User-authored fields preserved untouched
    assert.equal(merged.workspace.title, "My Custom Capstone Title");
    assert.equal(
      merged.workspace.summary,
      "My custom learner summary that must never be overwritten"
    );
    assert.equal(
      merged.workspace.milestones[0].deliverables[0].draft_content,
      "Unsaved learner KaTeX proof $$Ax = 0$$"
    );
    assert.equal(merged.workspace.milestones[0].deliverables[0].citations?.length, 1);
    assert.equal(merged.workspace.milestones[0].revisions?.length, 1);
    assert.equal(merged.workspace.building_blocks?.length, 1);

    // Non-custom suggested workspace updates title & summary when authored flags are false
    const suggestedPrev = makeSampleWorkspace({
      title: "Tiêu đề hệ thống VI",
      summary: "Tóm tắt hệ thống VI",
      custom_title_authored: false,
      custom_summary_authored: false,
    });
    const suggestedNext = makeSampleWorkspace({
      title: "System Title EN",
      summary: "System Summary EN",
      custom_title_authored: false,
      custom_summary_authored: false,
    });
    const mergedSuggested = mergeLocalizedProjectWorkspacePreservingUserContent(
      suggestedPrev,
      suggestedNext,
      {},
      { selectionMode: "suggested" }
    );
    assert.equal(mergedSuggested?.title, "System Title EN");
    assert.equal(mergedSuggested?.summary, "System Summary EN");
  });

  it("exports clean Capstone Portfolio Markdown preserving KaTeX, citations, blocks & rubric verdicts in VI and EN", () => {
    const ws = makeSampleWorkspace();
    const mdEn = buildProjectPortfolioMarkdown({
      workspace: ws,
      courseTitle: "Linear Algebra 101",
      disciplineLabel: "Theoretical STEM",
      language: "en",
    });
    assert.ok(mdEn.includes("# Capstone Project Portfolio: Dự án Hệ thống Tuyến tính"));
    assert.ok(mdEn.includes("Linear Algebra 101"));
    assert.ok(mdEn.includes("$$\\sum_{i=1}^n c_i v_i = 0$$"));
    assert.ok(mdEn.includes("1.1 Không gian con · p.14"));
    assert.ok(mdEn.includes("Appendix: Pinned Building Blocks"));
    assert.ok(mdEn.includes("[PARTIAL · SymPy ✓]"));

    const mdVi = buildProjectPortfolioMarkdown({
      workspace: ws,
      courseTitle: "Đại số Tuyến tính",
      disciplineLabel: "Toán & Lý thuyết STEM",
      language: "vi",
    });
    assert.ok(mdVi.includes("# Hồ sơ Tổng kết Dự án:"));
    assert.ok(mdVi.includes("Phụ lục: Khay Bổ đề & Nguyên liệu đã ghim"));
    assert.ok(mdVi.includes("1.1 Không gian con · Tr.14"));
  });

  it("does not resurrect stale server drafts or overwrite newer cleared/edited citations during workspace merge", () => {
    const prevWs = makeSampleWorkspace({
      milestones: [
        {
          ...makeSampleWorkspace().milestones[0],
          milestone_id: "ms_1",
          deliverables: [
            {
              ...makeSampleWorkspace().milestones[0].deliverables[0],
              deliverable_id: "del_1",
              draft_content: "",
              citations: [],
              updated_at_ms: 5000,
            },
          ],
        },
        {
          ...makeSampleWorkspace().milestones[0],
          milestone_id: "ms_2",
          order_index: 1,
          deliverables: [
            {
              ...makeSampleWorkspace().milestones[0].deliverables[0],
              deliverable_id: "del_1",
              draft_content: "Newer edited draft in ms_2",
              citations: [
                {
                  citation_id: "cit_edited",
                  source_file: "linalg.pdf",
                  section_name: "2.1 Eigenvalues",
                  page_number: 42,
                  quote: "Edited quote",
                },
              ],
              updated_at_ms: 5000,
            },
          ],
        },
      ],
    });

    const staleServerWs = makeSampleWorkspace({
      language: "en",
      milestones: [
        {
          ...prevWs.milestones[0],
          milestone_id: "ms_1",
          deliverables: [
            {
              ...prevWs.milestones[0].deliverables[0],
              deliverable_id: "del_1",
              draft_content: "Resurrected old draft",
              citations: [
                {
                  citation_id: "cit_stale",
                  source_file: "linalg.pdf",
                  section_name: "1.1 Old",
                  page_number: 10,
                  quote: "Stale citation",
                },
              ],
              updated_at_ms: 1000,
            },
          ],
        },
        {
          ...prevWs.milestones[1],
          milestone_id: "ms_2",
          deliverables: [
            {
              ...prevWs.milestones[1].deliverables[0],
              deliverable_id: "del_1",
              draft_content: "Older server ms_2 draft",
              citations: [
                {
                  citation_id: "cit_old_1",
                  source_file: "linalg.pdf",
                  section_name: "2.0 Old",
                  page_number: 30,
                  quote: "Old 1",
                },
                {
                  citation_id: "cit_old_2",
                  source_file: "linalg.pdf",
                  section_name: "2.0 Old",
                  page_number: 31,
                  quote: "Old 2",
                },
              ],
              updated_at_ms: 1000,
            },
          ],
        },
      ],
    });

    // 1. Cleared draft ("") and cleared citations ([]) with newer updated_at_ms must NOT be overwritten
    const mergedNoDirty = mergeLocalizedProjectWorkspacePreservingUserContent(
      prevWs,
      staleServerWs,
      {}
    );
    assert.ok(mergedNoDirty);
    assert.equal(mergedNoDirty.milestones[0].deliverables[0].draft_content, "");
    assert.deepEqual(mergedNoDirty.milestones[0].deliverables[0].citations, []);
    assert.equal(
      mergedNoDirty.milestones[1].deliverables[0].draft_content,
      "Newer edited draft in ms_2"
    );
    assert.deepEqual(
      mergedNoDirty.milestones[1].deliverables[0].citations.map((c) => c.citation_id),
      ["cit_edited"]
    );

    // 2. Scoped dirty draft key (ms_1::del_1) only overrides ms_1 without colliding with ms_2::del_1
    const mergedScopedDirty = mergeLocalizedProjectWorkspacePreservingUserContent(
      prevWs,
      staleServerWs,
      { "ms_1::del_1": "Scoped dirty ms_1 text" }
    );
    assert.ok(mergedScopedDirty);
    assert.equal(
      mergedScopedDirty.milestones[0].deliverables[0].draft_content,
      "Scoped dirty ms_1 text"
    );
    assert.equal(
      mergedScopedDirty.milestones[1].deliverables[0].draft_content,
      "Newer edited draft in ms_2"
    );
  });

  it("scopes dirty-draft overlay to active courseId so Course A dirty drafts never leak into Course B", () => {
    const courseAWs = makeSampleWorkspace({
      course_id: "course_a",
      project_id: "proj_a",
      milestones: [
        {
          ...makeSampleWorkspace().milestones[0],
          milestone_id: "ms_1",
          deliverables: [
            {
              ...makeSampleWorkspace().milestones[0].deliverables[0],
              deliverable_id: "del_1",
              draft_content: "Saved Course A draft",
              updated_at_ms: 1000,
            },
          ],
        },
      ],
    });
    const courseBWs = makeSampleWorkspace({
      course_id: "course_b",
      project_id: "proj_b",
      milestones: [
        {
          ...makeSampleWorkspace().milestones[0],
          milestone_id: "ms_1",
          deliverables: [
            {
              ...makeSampleWorkspace().milestones[0].deliverables[0],
              deliverable_id: "del_1",
              draft_content: "Course B own draft",
              updated_at_ms: 1000,
            },
          ],
        },
      ],
    });

    const courseAState: CourseProjectState = {
      course_id: "course_a",
      enabled: true,
      frozen: false,
      selection_mode: "suggested",
      recommend_no_project: false,
      recommend_no_project_reason: "",
      suggestions: [],
      workspace: courseAWs,
      chapter_links: [],
      updated_at_ms: 1000,
    };
    const courseBState: CourseProjectState = {
      ...courseAState,
      course_id: "course_b",
      workspace: courseBWs,
    };

    const activeCourseId = "course_a";
    const activeDirtyDrafts = { "ms_1::del_1": "Unsaved Course A edit" };
    const courses = [
      { course_id: "course_a", project_state: courseAState },
      { course_id: "course_b", project_state: courseBState },
    ];

    const refreshed = courses.map((c) => ({
      ...c,
      project_state: mergeLocalizedProjectStatePreservingUserContent(
        c.project_state,
        c.project_state,
        c.course_id === activeCourseId ? activeDirtyDrafts : {}
      ),
    }));

    assert.equal(
      refreshed[0].project_state?.workspace?.milestones[0].deliverables[0].draft_content,
      "Unsaved Course A edit"
    );
    assert.equal(
      refreshed[1].project_state?.workspace?.milestones[0].deliverables[0].draft_content,
      "Course B own draft"
    );
  });
});
