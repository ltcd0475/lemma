import { describe, it } from "node:test";
import assert from "node:assert/strict";

import {
  IMPLICIT_OBSERVER_DEFAULTS,
  IMPLICIT_SIGNAL_KINDS,
} from "../src/types/telemetry.ts";
import {
  buildWorkspaceTelemetrySnapshot,
  sanitizeProjectStudioTelemetry,
  serializeTelemetryTransitionKey,
  truncateTelemetryText,
} from "../src/utils/workspaceTelemetry.ts";
import {
  acceptImplicitObservation,
  createImplicitObserverState,
  dismissImplicitObservation,
  evaluateImplicitSignal,
  receiveRemoteObservation,
} from "../src/utils/implicitObserverEngine.ts";

describe("workspaceTelemetry pure snapshot builder", () => {
  it("truncates highlighted_text to 600 chars and current_question_text to 300 chars", () => {
    const longHighlight = "A".repeat(850);
    const longQuestion = "Q".repeat(420);

    const snapshot = buildWorkspaceTelemetrySnapshot({
      captured_at_ms: 1_700_000_000_000,
      user_id: "u_1",
      language: "vi",
      studio_theme: "dark",
      document_name: "linalg.pdf",
      section_name: "Eigenvalues",
      active_tab: "quiz",
      depth_mode: "express",
      reader: {
        is_open: true,
        mode: "pdf",
        page_number: 7,
        highlighted_text: longHighlight,
        crop_box: [10, 20, 300, 400],
        zoom_pct: 125,
        dwell_seconds: 19,
      },
      quiz: {
        total_questions: 5,
        answered_count: 2,
        current_question_idx: 1,
        current_question_text: longQuestion,
        answer_change_count: 2,
        is_graded: false,
        score: null,
      },
    });

    assert.equal(snapshot.reader.highlighted_text.length, 600);
    assert.equal(snapshot.quiz.current_question_text.length, 300);
    assert.deepEqual(snapshot.reader.crop_box, [10, 20, 300, 400]);
    assert.equal(snapshot.studio_theme, "dark");
    assert.equal(snapshot.depth_mode, "express");
  });

  it("sanitizes invalid crop_box, negative numbers, NaN, and invalid literal fields", () => {
    const snapBadLen = buildWorkspaceTelemetrySnapshot({
      reader: {
        page_number: -5,
        zoom_pct: Number.NaN,
        dwell_seconds: -12,
        crop_box: [1, 2, 3],
      },
      quiz: {
        total_questions: -3,
        answered_count: -1,
        current_question_idx: -2,
        answer_change_count: -4,
        score: Number.POSITIVE_INFINITY,
        due_fsrs_count: -1,
      },
      board: {
        active_sheet_kind: "invalid" as unknown as "teacher",
        sheets_count: -2,
        items_count: -9,
      },
      graph: {
        scope: "invalid" as unknown as "section",
      },
    });

    assert.equal(snapBadLen.reader.crop_box, null);
    assert.equal(snapBadLen.reader.page_number, 0);
    assert.equal(snapBadLen.reader.zoom_pct, 100);
    assert.equal(snapBadLen.reader.dwell_seconds, 0);
    assert.equal(snapBadLen.quiz.total_questions, 0);
    assert.equal(snapBadLen.quiz.score, null);
    assert.equal(snapBadLen.board.active_sheet_kind, "teacher");
    assert.equal(snapBadLen.board.sheets_count, 0);
    assert.equal(snapBadLen.graph.scope, "section");

    const snapBadNumbers = buildWorkspaceTelemetrySnapshot({
      reader: {
        crop_box: [10, Number.NaN, 30, 40],
      },
    });
    assert.equal(snapBadNumbers.reader.crop_box, null);

    const snapBoolInCrop = buildWorkspaceTelemetrySnapshot({
      reader: {
        crop_box: [10, true as unknown as number, 30, 40],
      },
    });
    assert.equal(snapBoolInCrop.reader.crop_box, null);
  });

  it("serializeTelemetryTransitionKey ignores captured_at_ms and 1s dwell ticks but detects UI transitions", () => {
    const base = buildWorkspaceTelemetrySnapshot({
      captured_at_ms: 1000,
      active_tab: "scratchpad",
      reader: { is_open: true, mode: "pdf", page_number: 3, dwell_seconds: 5 },
    });
    const nextSecond = buildWorkspaceTelemetrySnapshot({
      captured_at_ms: 2000,
      active_tab: "scratchpad",
      reader: { is_open: true, mode: "pdf", page_number: 3, dwell_seconds: 6 },
    });
    const pageChanged = buildWorkspaceTelemetrySnapshot({
      captured_at_ms: 3000,
      active_tab: "scratchpad",
      reader: { is_open: true, mode: "pdf", page_number: 4, dwell_seconds: 0 },
    });

    assert.equal(
      serializeTelemetryTransitionKey(base),
      serializeTelemetryTransitionKey(nextSecond)
    );
    assert.notEqual(
      serializeTelemetryTransitionKey(base),
      serializeTelemetryTransitionKey(pageChanged)
    );
  });

  it("populates safe Stage 2 discipline & project defaults, sanitizes invalid values, and detects transitions", () => {
    const defaults = buildWorkspaceTelemetrySnapshot({});
    assert.equal(defaults.discipline_category, null);
    assert.equal(defaults.project_enabled, false);
    assert.equal(defaults.project_frozen, false);
    assert.equal(defaults.project_title, null);

    const invalid = buildWorkspaceTelemetrySnapshot({
      discipline_category: "astrology",
      project_enabled: true,
      project_frozen: false,
      project_title: "   ",
    });
    assert.equal(invalid.discipline_category, null);
    assert.equal(invalid.project_enabled, true);
    assert.equal(invalid.project_frozen, false);
    assert.equal(invalid.project_title, null);

    const longTitle = "🚀".repeat(120);
    const valid = buildWorkspaceTelemetrySnapshot({
      discipline_category: "humanities_law",
      project_enabled: true,
      project_frozen: false,
      project_title: longTitle,
    });
    assert.equal(valid.discipline_category, "humanities_law");
    assert.ok(valid.project_title && valid.project_title.length <= 200);
    // Must not leave a trailing unpaired high surrogate
    assert.equal(
      /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/.test(
        valid.project_title
      ),
      false
    );

    const base = buildWorkspaceTelemetrySnapshot({
      course_id: "c1",
      discipline_category: "computer_science",
      project_enabled: true,
      project_frozen: false,
      project_title: "Raft Lab",
    });
    const diffDiscipline = buildWorkspaceTelemetrySnapshot({
      ...base,
      discipline_category: "humanities_law",
    });
    const diffEnabled = buildWorkspaceTelemetrySnapshot({
      ...base,
      project_enabled: false,
    });
    const diffFrozen = buildWorkspaceTelemetrySnapshot({
      ...base,
      project_frozen: true,
    });
    const diffTitle = buildWorkspaceTelemetrySnapshot({
      ...base,
      project_title: "Paxos Lab",
    });

    assert.notEqual(
      serializeTelemetryTransitionKey(base),
      serializeTelemetryTransitionKey(diffDiscipline)
    );
    assert.notEqual(
      serializeTelemetryTransitionKey(base),
      serializeTelemetryTransitionKey(diffEnabled)
    );
    assert.notEqual(
      serializeTelemetryTransitionKey(base),
      serializeTelemetryTransitionKey(diffFrozen)
    );
    assert.notEqual(
      serializeTelemetryTransitionKey(base),
      serializeTelemetryTransitionKey(diffTitle)
    );
  });

  it("supports active_tab='project', defaults project_studio to null, sanitizes fields, and detects transitions", () => {
    const defaults = buildWorkspaceTelemetrySnapshot({});
    assert.equal(defaults.project_studio, null);

    const projectTabSnap = buildWorkspaceTelemetrySnapshot({
      active_tab: "project",
      project_enabled: true,
      project_studio: {
        active_milestone_id: " ms_1 ",
        active_milestone_status: "in_progress",
        active_deliverable_id: "   ",
        draft_char_count: -12,
        submission_count: 2.9,
        pinned_blocks_count: Number.NaN,
        unmet_criteria_count: 1,
        linked_chapter: "Chapter 3",
      },
    });
    assert.equal(projectTabSnap.active_tab, "project");
    assert.deepEqual(projectTabSnap.project_studio, {
      active_milestone_id: "ms_1",
      active_milestone_status: "in_progress",
      active_deliverable_id: null,
      draft_char_count: 0,
      submission_count: 2,
      pinned_blocks_count: 0,
      unmet_criteria_count: 1,
      linked_chapter: "Chapter 3",
    });

    const nextDraftSnap = buildWorkspaceTelemetrySnapshot({
      ...projectTabSnap,
      project_studio: {
        ...projectTabSnap.project_studio!,
        draft_char_count: 420,
      },
    });
    assert.notEqual(
      serializeTelemetryTransitionKey(projectTabSnap),
      serializeTelemetryTransitionKey(nextDraftSnap)
    );
    assert.notEqual(
      serializeTelemetryTransitionKey(defaults),
      serializeTelemetryTransitionKey(projectTabSnap)
    );

    // Array and non-object inputs must be rejected cleanly
    assert.equal(sanitizeProjectStudioTelemetry(null), null);
    assert.equal(sanitizeProjectStudioTelemetry(undefined), null);
    assert.equal(sanitizeProjectStudioTelemetry([] as unknown as Record<string, unknown>), null);
    assert.equal(sanitizeProjectStudioTelemetry("bad" as unknown as Record<string, unknown>), null);

    // Truncation & transition key detection across submission/block/unmet/milestone fields
    const longChapter = "Ch_" + "😀".repeat(120);
    const sanitizedLong = sanitizeProjectStudioTelemetry({
      active_milestone_id: "ms_2",
      submission_count: 3,
      pinned_blocks_count: 2,
      unmet_criteria_count: 1,
      linked_chapter: longChapter,
    });
    assert.ok(sanitizedLong);
    assert.ok(sanitizedLong.linked_chapter.length <= 200);
    assert.equal(
      /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/.test(
        sanitizedLong.linked_chapter
      ),
      false
    );

    const subChanged = buildWorkspaceTelemetrySnapshot({
      ...projectTabSnap,
      project_studio: { ...projectTabSnap.project_studio!, submission_count: 3 },
    });
    const blocksChanged = buildWorkspaceTelemetrySnapshot({
      ...projectTabSnap,
      project_studio: { ...projectTabSnap.project_studio!, pinned_blocks_count: 2 },
    });
    const unmetChanged = buildWorkspaceTelemetrySnapshot({
      ...projectTabSnap,
      project_studio: { ...projectTabSnap.project_studio!, unmet_criteria_count: 0 },
    });
    assert.notEqual(serializeTelemetryTransitionKey(projectTabSnap), serializeTelemetryTransitionKey(subChanged));
    assert.notEqual(serializeTelemetryTransitionKey(projectTabSnap), serializeTelemetryTransitionKey(blocksChanged));
    assert.notEqual(serializeTelemetryTransitionKey(projectTabSnap), serializeTelemetryTransitionKey(unmetChanged));
  });
});

describe("implicitObserverEngine thresholds, triggers & anti-spam lock", () => {
  const baseCtx = {
    userId: "student_01",
    language: "vi" as const,
    isThinking: false,
    isLessonStreaming: false,
    ambientCopilotEnabled: true,
  };

  it("triggers quiz_answer_hesitation at >= 2 flips (or >= 3 total changes) and ignores < 2", () => {
    const s0 = createImplicitObserverState();

    const below = evaluateImplicitSignal(
      s0,
      {
        kind: IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION,
        documentName: "calc.pdf",
        questionIdx: 0,
        questionText: "What is the derivative of sin(x)?",
        conceptId: "derivative_sin",
        questionFlips: 1,
        totalChanges: 1,
      },
      10_000,
      baseCtx
    );
    assert.equal(below.emitted, false);
    assert.equal(below.reason, "threshold_not_met");

    const atThreshold = evaluateImplicitSignal(
      below.state,
      {
        kind: IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION,
        documentName: "calc.pdf",
        questionIdx: 0,
        questionText: "What is the derivative of sin(x)?",
        conceptId: "derivative_sin",
        questionFlips: IMPLICIT_OBSERVER_DEFAULTS.QUIZ_HESITATION_MIN_FLIPS,
        totalChanges: 2,
      },
      20_000,
      baseCtx
    );
    assert.equal(atThreshold.emitted, true);
    assert.equal(atThreshold.signal?.kind, IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION);
    assert.equal(atThreshold.signal?.fingerprint, "quiz_answer_hesitation:calc.pdf:0");
    assert.ok(atThreshold.observation?.suggested_prompt.length);

    // Alternative totalChanges >= 3 boundary
    const totalBoundary = evaluateImplicitSignal(
      s0,
      {
        kind: IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION,
        documentName: "calc.pdf",
        questionIdx: 2,
        questionFlips: 1,
        totalChanges: 3,
      },
      20_000,
      baseCtx
    );
    assert.equal(totalBoundary.emitted, true);
  });

  it("triggers misconception_node_click only when hasMisconception is true", () => {
    const s0 = createImplicitObserverState();

    const cleanNode = evaluateImplicitSignal(
      s0,
      {
        kind: IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK,
        nodeId: "matrix_rank",
        nodeLabel: "Matrix Rank",
        hasMisconception: false,
      },
      50_000,
      baseCtx
    );
    assert.equal(cleanNode.emitted, false);
    assert.equal(cleanNode.reason, "threshold_not_met");

    const misNode = evaluateImplicitSignal(
      cleanNode.state,
      {
        kind: IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK,
        nodeId: "eigen_basis",
        nodeLabel: "Eigenbasis",
        hasMisconception: true,
        misconceptionDetail: "Confuses algebraic and geometric multiplicity",
      },
      60_000,
      baseCtx
    );
    assert.equal(misNode.emitted, true);
    assert.equal(misNode.signal?.fingerprint, "misconception_node_click:eigen_basis");
    assert.equal(misNode.observation?.target_id, "eigen_basis");
  });

  it("triggers difficult_page_dwell at >= 45s and suppresses when hidden, closed, or ineligible", () => {
    const s0 = createImplicitObserverState();

    const tooShort = evaluateImplicitSignal(
      s0,
      {
        kind: IMPLICIT_SIGNAL_KINDS.DIFFICULT_PAGE_DWELL,
        documentName: "linalg.pdf",
        mode: "pdf",
        pageNumber: 12,
        sectionName: "SVD",
        dwellSeconds: IMPLICIT_OBSERVER_DEFAULTS.DIFFICULT_PAGE_DWELL_SECONDS - 1,
        isOpen: true,
        isVisible: true,
        isEligible: true,
      },
      100_000,
      baseCtx
    );
    assert.equal(tooShort.emitted, false);
    assert.equal(tooShort.reason, "threshold_not_met");

    const hiddenTab = evaluateImplicitSignal(
      s0,
      {
        kind: IMPLICIT_SIGNAL_KINDS.DIFFICULT_PAGE_DWELL,
        documentName: "linalg.pdf",
        mode: "pdf",
        pageNumber: 12,
        sectionName: "SVD",
        dwellSeconds: 60,
        isOpen: true,
        isVisible: false,
        isEligible: true,
      },
      100_000,
      baseCtx
    );
    assert.equal(hiddenTab.emitted, false);
    assert.equal(hiddenTab.reason, "threshold_not_met");

    const ineligible = evaluateImplicitSignal(
      s0,
      {
        kind: IMPLICIT_SIGNAL_KINDS.DIFFICULT_PAGE_DWELL,
        documentName: "linalg.pdf",
        mode: "figures",
        pageNumber: 12,
        dwellSeconds: 60,
        isOpen: true,
        isVisible: true,
        isEligible: true,
      },
      100_000,
      baseCtx
    );
    assert.equal(ineligible.emitted, false);

    const eligibleDwell = evaluateImplicitSignal(
      s0,
      {
        kind: IMPLICIT_SIGNAL_KINDS.DIFFICULT_PAGE_DWELL,
        documentName: "linalg.pdf",
        mode: "pdf",
        pageNumber: 12,
        sectionName: "SVD",
        dwellSeconds: IMPLICIT_OBSERVER_DEFAULTS.DIFFICULT_PAGE_DWELL_SECONDS,
        isOpen: true,
        isVisible: true,
        isEligible: true,
      },
      100_000,
      baseCtx
    );
    assert.equal(eligibleDwell.emitted, true);
    assert.equal(eligibleDwell.signal?.fingerprint, "difficult_page_dwell:linalg.pdf:12");
  });

  it("enforces 90s global cooldown, 180s per-fingerprint cooldown, and duplicate active suppression", () => {
    const t0 = 1_000_000;
    const s0 = createImplicitObserverState();

    // 1. Emit misconception node click at t0
    const first = evaluateImplicitSignal(
      s0,
      {
        kind: IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK,
        nodeId: "node_a",
        hasMisconception: true,
      },
      t0,
      baseCtx
    );
    assert.equal(first.emitted, true);

    // 2. Same fingerprint while still active -> duplicate_active
    const dupActive = evaluateImplicitSignal(
      first.state,
      {
        kind: IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK,
        nodeId: "node_a",
        hasMisconception: true,
      },
      t0 + 200_000,
      baseCtx
    );
    assert.equal(dupActive.emitted, false);
    assert.equal(dupActive.reason, "duplicate_active");

    // 3. Dismiss banner, try different fingerprint before 90s global cooldown -> global_cooldown
    const afterDismiss = dismissImplicitObservation(first.state);
    assert.equal(afterDismiss.activeObservation, null);

    const blockedGlobal = evaluateImplicitSignal(
      afterDismiss,
      {
        kind: IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION,
        documentName: "doc.pdf",
        questionIdx: 1,
        questionFlips: 2,
        totalChanges: 2,
      },
      t0 + IMPLICIT_OBSERVER_DEFAULTS.GLOBAL_SESSION_COOLDOWN_MS - 1,
      baseCtx
    );
    assert.equal(blockedGlobal.emitted, false);
    assert.equal(blockedGlobal.reason, "global_cooldown");

    // 4. Same fingerprint after 90s global cooldown but before 180s per-fingerprint cooldown -> fingerprint_cooldown
    const blockedFp = evaluateImplicitSignal(
      afterDismiss,
      {
        kind: IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK,
        nodeId: "node_a",
        hasMisconception: true,
      },
      t0 + IMPLICIT_OBSERVER_DEFAULTS.GLOBAL_SESSION_COOLDOWN_MS + 1000,
      baseCtx
    );
    assert.equal(blockedFp.emitted, false);
    assert.equal(blockedFp.reason, "fingerprint_cooldown");

    // 5. Different fingerprint at exactly >= 90s global cooldown -> allowed!
    const differentAllowed = evaluateImplicitSignal(
      afterDismiss,
      {
        kind: IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION,
        documentName: "doc.pdf",
        questionIdx: 1,
        questionFlips: 2,
        totalChanges: 2,
      },
      t0 + IMPLICIT_OBSERVER_DEFAULTS.GLOBAL_SESSION_COOLDOWN_MS,
      baseCtx
    );
    assert.equal(differentAllowed.emitted, true);

    // 6. Accept clears activeObservation, and original node_a can fire again at t0 + 180_000
    const accepted = acceptImplicitObservation(differentAllowed.state);
    assert.ok(accepted.accepted?.suggested_prompt);
    assert.equal(accepted.state.activeObservation, null);

    const afterFpCooldown = evaluateImplicitSignal(
      accepted.state,
      {
        kind: IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK,
        nodeId: "node_a",
        hasMisconception: true,
      },
      t0 + IMPLICIT_OBSERVER_DEFAULTS.PER_FINGERPRINT_COOLDOWN_MS,
      baseCtx
    );
    assert.equal(afterFpCooldown.emitted, true);
  });

  it("suppresses when isThinking, isLessonStreaming, or ambientCopilotEnabled=false", () => {
    const s0 = createImplicitObserverState();
    const candidate = {
      kind: IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK,
      nodeId: "node_b",
      hasMisconception: true,
    } as const;

    assert.equal(
      evaluateImplicitSignal(s0, candidate, 500_000, {
        ...baseCtx,
        isThinking: true,
      }).reason,
      "suppressed_busy_or_disabled"
    );
    assert.equal(
      evaluateImplicitSignal(s0, candidate, 500_000, {
        ...baseCtx,
        isLessonStreaming: true,
      }).reason,
      "suppressed_busy_or_disabled"
    );
    assert.equal(
      evaluateImplicitSignal(s0, candidate, 500_000, {
        ...baseCtx,
        ambientCopilotEnabled: false,
      }).reason,
      "suppressed_busy_or_disabled"
    );
  });

  it("deduplicates and upgrades remote IMPLICIT_OBSERVATION without duplicating counts or resurrecting dismissed hints", () => {
    const t0 = 2_000_000;
    const s0 = createImplicitObserverState();
    const localEmit = evaluateImplicitSignal(
      s0,
      {
        kind: IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK,
        nodeId: "chain_rule",
        hasMisconception: true,
      },
      t0,
      baseCtx
    );
    assert.equal(localEmit.emitted, true);
    assert.equal(localEmit.state.totalEmittedCount, 1);

    // Backend echoes authoritative IMPLICIT_OBSERVATION for the same active fingerprint
    const upgraded = receiveRemoteObservation(
      localEmit.state,
      {
        observation_id: "obs_backend_99",
        kind: IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK,
        fingerprint: "misconception_node_click:chain_rule",
        target_id: "chain_rule",
        title: "Backend refined title",
        message: "Backend refined hint message",
        suggested_prompt: "Backend refined prompt",
        cooldown_until_ms: t0 + 180_000,
      },
      t0 + 250,
      baseCtx
    );
    assert.equal(upgraded.applied, true);
    assert.equal(upgraded.state.totalEmittedCount, 1);
    assert.equal(upgraded.state.activeObservation?.observation_id, "obs_backend_99");

    // Dismissing then receiving another remote observation for same fingerprint within cooldown does not resurrect
    const dismissed = dismissImplicitObservation(upgraded.state);
    const blockedResurrection = receiveRemoteObservation(
      dismissed,
      {
        observation_id: "obs_backend_100",
        kind: IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK,
        fingerprint: "misconception_node_click:chain_rule",
        target_id: "chain_rule",
        title: "Duplicate",
        message: "Duplicate",
        suggested_prompt: "Duplicate",
        cooldown_until_ms: t0 + 180_000,
      },
      t0 + 5_000,
      baseCtx
    );
    assert.equal(blockedResurrection.applied, false);
    assert.equal(blockedResurrection.state.activeObservation, null);
  });

  it("emits option_flips, flips, and is_graded: false in quiz_answer_hesitation TELEMETRY_SIGNAL metrics", () => {
    const s0 = createImplicitObserverState();
    const res = evaluateImplicitSignal(
      s0,
      {
        kind: IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION,
        documentName: "calc.pdf",
        questionIdx: 1,
        questionText: "What is the integral of 2x?",
        conceptId: "antiderivative",
        questionFlips: 2,
        totalChanges: 2,
      },
      30_000,
      baseCtx
    );
    assert.equal(res.emitted, true);
    assert.ok(res.signal);
    assert.equal(res.signal.metrics.option_flips, 2);
    assert.equal(res.signal.metrics.flips, 2);
    assert.equal(res.signal.metrics.question_flips, 2);
    assert.equal(res.signal.metrics.total_changes, 2);
    assert.equal(res.signal.metrics.is_graded, false);
  });

  it("receiveRemoteObservation safely rejects null, {}, and missing-field payloads without throwing or consuming cooldowns", () => {
    const s0 = createImplicitObserverState();
    const malformedInputs = [
      null,
      undefined,
      {},
      { observation_id: "obs_1" },
      {
        observation_id: "obs_2",
        kind: "unknown_kind",
        target_id: "x",
        title: "T",
        message: "M",
      },
      {
        observation_id: "obs_3",
        kind: IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK,
        target_id: "",
        fingerprint: "",
        title: "T",
        message: "M",
      },
      {
        observation_id: "obs_4",
        kind: IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK,
        target_id: "node_x",
        title: "",
        message: "M",
      },
    ];

    let curState = s0;
    for (const bad of malformedInputs) {
      const rejected = receiveRemoteObservation(
        curState,
        bad as unknown as Parameters<typeof receiveRemoteObservation>[1],
        10_000,
        baseCtx
      );
      assert.equal(rejected.applied, false);
      assert.equal(rejected.reason, "invalid_payload");
      assert.equal(rejected.state.totalEmittedCount, 0);
      assert.equal(rejected.state.lastGlobalEmittedAtMs, null);
      assert.deepEqual(rejected.state.fingerprintCooldownUntilMs, {});
      curState = rejected.state;
    }

    // Valid remote observation immediately afterward still succeeds (cooldowns untouched)
    const valid = receiveRemoteObservation(
      curState,
      {
        observation_id: "obs_valid_1",
        kind: IMPLICIT_SIGNAL_KINDS.MISCONCEPTION_NODE_CLICK,
        fingerprint: "misconception_node_click:node_x",
        target_id: "node_x",
        title: "Clarify node_x",
        message: "Let's review node_x.",
        suggested_prompt: "Explain node_x.",
        cooldown_until_ms: 190_000,
      },
      10_000,
      baseCtx
    );
    assert.equal(valid.applied, true);
    assert.equal(valid.reason, "applied_remote");
    assert.equal(valid.state.totalEmittedCount, 1);
  });

  it("evaluateImplicitSignal safely rejects NaN and Infinity inputs", () => {
    const s0 = createImplicitObserverState();

    const nanQIdx = evaluateImplicitSignal(
      s0,
      {
        kind: IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION,
        documentName: "doc.pdf",
        questionIdx: Number.NaN,
        questionFlips: 2,
        totalChanges: 2,
      },
      10_000,
      baseCtx
    );
    assert.equal(nanQIdx.emitted, false);
    assert.equal(nanQIdx.reason, "threshold_not_met");

    const infFlips = evaluateImplicitSignal(
      s0,
      {
        kind: IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION,
        documentName: "doc.pdf",
        questionIdx: 0,
        questionFlips: Number.POSITIVE_INFINITY,
        totalChanges: 2,
      },
      10_000,
      baseCtx
    );
    assert.equal(infFlips.emitted, false);
    assert.equal(infFlips.reason, "threshold_not_met");

    const infDwell = evaluateImplicitSignal(
      s0,
      {
        kind: IMPLICIT_SIGNAL_KINDS.DIFFICULT_PAGE_DWELL,
        documentName: "doc.pdf",
        mode: "pdf",
        pageNumber: 1,
        dwellSeconds: Number.POSITIVE_INFINITY,
        isOpen: true,
        isVisible: true,
        isEligible: true,
      },
      10_000,
      baseCtx
    );
    assert.equal(infDwell.emitted, false);
    assert.equal(infDwell.reason, "threshold_not_met");

    const nanPage = evaluateImplicitSignal(
      s0,
      {
        kind: IMPLICIT_SIGNAL_KINDS.DIFFICULT_PAGE_DWELL,
        documentName: "doc.pdf",
        mode: "pdf",
        pageNumber: Number.NaN,
        dwellSeconds: 60,
        isOpen: true,
        isVisible: true,
        isEligible: true,
      },
      10_000,
      baseCtx
    );
    assert.equal(nanPage.emitted, false);
    assert.equal(nanPage.reason, "threshold_not_met");
  });
});

describe("truncateTelemetryText UTF-16 surrogate safety", () => {
  it("truncates astral Unicode strings without leaving lone UTF-16 surrogates and respects maxChars", () => {
    const astral = "a" + "😀".repeat(305);
    const truncated = truncateTelemetryText(astral, 600);
    assert.ok(truncated.length <= 600);
    assert.equal(
      /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/.test(
        truncated
      ),
      false
    );
    assert.equal(truncated, "a" + "😀".repeat(299));

    const snap = buildWorkspaceTelemetrySnapshot({
      reader: {
        highlighted_text: astral,
      },
    });
    assert.ok(snap.reader.highlighted_text.length <= 600);
    assert.equal(
      /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/.test(
        snap.reader.highlighted_text
      ),
      false
    );

    // Strips pre-existing lone surrogates too
    const withLoneSurrogates = "ok\uD83Dmiddle\uDE00end";
    assert.equal(truncateTelemetryText(withLoneSurrogates, 100), "okmiddleend");
  });
});

describe("Tier 5 remediation: implicit observation suggested_ui_actions acceptance (GAP-06)", () => {
  it("acceptImplicitObservation preserves suggested_ui_actions from remote IMPLICIT_OBSERVATION for UIActionBus dispatch", () => {
    const s0 = createImplicitObserverState();
    const localRes = evaluateImplicitSignal(
      s0,
      {
        kind: IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION,
        documentName: "linalg.pdf",
        questionIdx: 2,
        questionFlips: 3,
        totalChanges: 3,
      },
      100_000,
      {
        userId: "u1",
        language: "en",
        isThinking: false,
        isLessonStreaming: false,
        ambientCopilotEnabled: true,
      }
    );
    assert.equal(localRes.emitted, true);

    const remoteRes = receiveRemoteObservation(
      localRes.state,
      {
        observation_id: "obs_remote_1",
        kind: IMPLICIT_SIGNAL_KINDS.QUIZ_ANSWER_HESITATION,
        fingerprint: "quiz_answer_hesitation:linalg.pdf:2",
        target_id: "q_2",
        title: "Quick quiz hint",
        message: "Want a hint?",
        suggested_prompt: "Hint for question 3",
        suggested_ui_actions: [
          {
            action_id: "uia_obs_1",
            op: "focus_quiz_question",
            params: { question_idx: 2 },
            autonomy_tier: "auto_undo",
            requires_confirmation: false,
            reversible: true,
            label: "Focus question 3",
            reason: "Hesitated on question 3",
          },
        ],
        cooldown_until_ms: 280_000,
      },
      100_500,
      {
        isThinking: false,
        isLessonStreaming: false,
        ambientCopilotEnabled: true,
      }
    );
    assert.equal(remoteRes.applied, true);

    const { state: s2, accepted } = acceptImplicitObservation(remoteRes.state);
    assert.equal(s2.activeObservation, null);
    assert.ok(accepted);
    assert.equal(accepted.suggested_ui_actions?.[0]?.op, "focus_quiz_question");
    assert.equal(accepted.suggested_ui_actions?.[0]?.params?.question_idx, 2);
  });
});

