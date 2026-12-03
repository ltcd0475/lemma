import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { computeTutorStreamBlocks } from "../src/utils/tutorStreamBlocks.ts";
import type { ChatMessage, SectionDetail } from "../src/types/index.ts";

describe("Tier 5 remediation: computeTutorStreamBlocks (GAP-10)", () => {
  const tx = (vi: string, _en: string) => vi;

  const unifiedSection: SectionDetail = {
    section: "Unit 1: Eigenvalues",
    parent_id: "ch1",
    seq_id: 1,
    page_content: "",
    main_entities: [],
    anchor_nodes: [],
    curriculum_steps: [],
    questions: [],
    learned_prerequisites: [],
    unlearned_prerequisites: [],
    source_slices: [
      { doc_id: "docA.pdf", display_name: "Doc A", section: "Ch 3: Eigenvalues", role: "deep_theory" },
      { doc_id: "docB.pdf", display_name: "Doc B", section: "Lab 3: Eigen", role: "practice" },
    ],
  };

  const otherSection: SectionDetail = {
    ...unifiedSection,
    section: "Unit 2: SVD",
    source_slices: [
      { doc_id: "docA.pdf", display_name: "Doc A", section: "Ch 4: SVD", role: "deep_theory" },
    ],
  };

  const messages: ChatMessage[] = [
    {
      id: "m1",
      role: "user",
      content: "Q1",
      timestamp: "10:00",
      metadata: { section_scope: "Ch 3: Eigenvalues", frame_tier: "section" },
    },
    {
      id: "m2",
      role: "tutor",
      content: "A1",
      timestamp: "10:01",
      metadata: { section_scope: "Lab 3: Eigen", frame_tier: "section" },
    },
    {
      id: "m3",
      role: "tutor",
      content: "Other section",
      timestamp: "10:02",
      metadata: { section_scope: "Ch 4: SVD", frame_tier: "section" },
    },
  ];

  it("trims selectedSection and ignores mismatched currentSectionDetail slices in Section Pop", () => {
    // Mismatched currentSectionDetail (Unit 2 while selectedSection is padded Unit 1) must NOT leak Ch 4: SVD
    const mismatchedBlocks = computeTutorStreamBlocks({
      messages,
      activeSession: null,
      handovers: [],
      parkedSessions: [],
      sections: [unifiedSection, otherSection],
      currentSectionDetail: otherSection,
      selectedSection: "  Unit 1: Eigenvalues  ",
      isCourseTrunk: false,
      isGlobalHub: false,
      tx,
    });
    assert.equal(mismatchedBlocks.length, 0);

    // Matching currentSectionDetail with padded selectedSection isolates slice turns cleanly
    const matchedBlocks = computeTutorStreamBlocks({
      messages,
      activeSession: null,
      handovers: [],
      parkedSessions: [],
      sections: [unifiedSection, otherSection],
      currentSectionDetail: unifiedSection,
      selectedSection: "  Unit 1: Eigenvalues  ",
      isCourseTrunk: false,
      isGlobalHub: false,
      tx,
    });
    assert.equal(matchedBlocks.length, 2);
    assert.deepEqual(
      matchedBlocks.map((b) => (b.kind === "message" ? b.msg.id : b.key)),
      ["m1", "m2"]
    );
  });

  it("aggregates unified syllabus source_slices turns into totalTurnsBySec for milestone and parked cards", () => {
    const blocks = computeTutorStreamBlocks({
      messages,
      activeSession: null,
      handovers: [
        {
          from_section: "  Unit 1: Eigenvalues ",
          key_formulas: [],
          student_insights: [],
          unresolved_notes: [],
          summary_text: "Done",
        },
      ],
      parkedSessions: [
        {
          section: "Unit 2: SVD ",
          status: "INTERRUPTED",
          current_step_idx: 1,
          total_steps: 2,
        },
      ],
      sections: [unifiedSection, otherSection],
      currentSectionDetail: null,
      selectedSection: "",
      isCourseTrunk: true,
      isGlobalHub: false,
      tx,
    });

    const ms = blocks.find((b) => b.kind === "milestone");
    const parked = blocks.find((b) => b.kind === "parked_pop");
    assert.ok(ms && ms.kind === "milestone");
    assert.equal(ms.section, "Unit 1: Eigenvalues");
    assert.equal(ms.turnCount, 2);
    assert.ok(parked && parked.kind === "parked_pop");
    assert.equal(parked.parked.section, "Unit 2: SVD");
    assert.equal(parked.turnCount, 1);
  });
});
