import ast
from dataclasses import FrozenInstanceError
from pathlib import Path
import re
from typing import get_args

import pytest
from pydantic import ValidationError

from application.contracts import (
    IngestDocumentRequest,
    LessonRequest,
    QuestionRequest,
    ResumeLessonRequest,
    UIActionConfirmRequest,
)
from application.events import ApplicationEvent, EventKind
from application.mappers import map_runtime_event
from core.extension_contracts import (
    BgExtractionStatus,
    BuildingBlockSourceSurface,
    ChapterProjectLink,
    CodeFileBuffer,
    CodeReviewVerdict,
    CodeWorkbenchSession,
    ConceptReadinessStatus,
    CourseModeState,
    CourseProjectState,
    CriterionReviewResult,
    CriterionVerdictStatus,
    DeliverableCitation,
    DisciplineCategory,
    DisciplineProfile,
    ICodeWorkbenchEvaluator,
    IProjectStudioService,
    IngestDepthChoice,
    IngestionModeConfig,
    InlinePRReview,
    LosslessModeSwitchRequest,
    LosslessModeSwitchResult,
    MilestoneConceptBadge,
    MilestoneTemplateKind,
    PRReviewComment,
    PRReviewSeverity,
    ProjectBuildingBlock,
    ProjectBuildingBlockKind,
    ProjectDeliverable,
    ProjectDifficulty,
    ProjectMilestone,
    ProjectMilestoneStatus,
    ProjectSelectionMode,
    ProjectStudioWorkspace,
    ProjectSubmissionRevision,
    ProjectSuggestion,
    SupportedCodeLanguage,
    SymbolicDryRunTrace,
    SymbolicTraceStep,
)
from core.interfaces import (
    ICodeWorkbenchEvaluator as InterfacesCodeWorkbenchEvaluator,
    IGraphStore,
    ILLMService,
    IProjectStudioService as InterfacesProjectStudioService,
    IVectorStore,
)
from core.schemas import (
    DYNAMIC_OVERWRITE_ESCALATION_OPS,
    TIER1_AUTO_UNDO_OPS,
    TIER2_CONFIRM_REQUIRED_OPS,
    BoardTelemetry,
    DepthMode,
    GraphTelemetry,
    ImplicitObservationPayload,
    ImplicitSignalKind,
    LessonTelemetry,
    LiveWorkspaceTelemetry,
    ProjectStudioTelemetry,
    QuizTelemetry,
    ReaderTelemetry,
    SimulationTelemetry,
    TelemetrySignal,
    UIAction,
    UIActionConfirmPayload,
    UIActionOp,
    UIActionResultPayload,
    UIActionStatus,
    UIAutonomyTier,
    WorkspaceTelemetrySnapshot,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_TYPES_DIR = REPO_ROOT / "frontend" / "src" / "types"


def _extract_ts_array_strings(ts_text: str, const_name: str) -> list[str]:
    pattern = rf"export const {const_name}\s*=\s*\[(.*?)\]\s*as const;"
    match = re.search(pattern, ts_text, re.DOTALL)
    assert match is not None, f"Missing {const_name} in TS file"
    return re.findall(r'"([^"]+)"', match.group(1))


def _extract_ts_const_object_values(ts_text: str, const_name: str) -> list[str]:
    pattern = rf"export const {const_name}\s*=\s*\{{(.*?)\}}\s*as const;"
    match = re.search(pattern, ts_text, re.DOTALL)
    assert match is not None, f"Missing {const_name} in TS file"
    return re.findall(r':\s*"([^"]+)"', match.group(1))


def _extract_ts_interface_fields(ts_text: str, interface_name: str) -> set[str]:
    pattern = rf"export interface {interface_name}\s*\{{(.*?)\n\}}"
    match = re.search(pattern, ts_text, re.DOTALL)
    assert match is not None, f"Missing interface {interface_name} in TS file"
    fields: set[str] = set()
    for line in match.group(1).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("//") or stripped.startswith("|"):
            continue
        field_match = re.match(r"^([a-zA-Z0-9_]+)\??\s*:", stripped)
        if field_match:
            fields.add(field_match.group(1))
    return fields


# ------------------------------------------------------------------------------
# 1. Workspace Telemetry & Implicit Observation Tests
# ------------------------------------------------------------------------------


def test_workspace_telemetry_snapshot_defaults_and_json_keys():
    snap = WorkspaceTelemetrySnapshot()
    assert LiveWorkspaceTelemetry is WorkspaceTelemetrySnapshot
    dumped = snap.model_dump()

    expected_top_keys = {
        "captured_at_ms",
        "user_id",
        "language",
        "studio_theme",
        "course_id",
        "document_name",
        "section_name",
        "subsection_idx",
        "course_view_mode",
        "depth_mode",
        "active_tab",
        "quiz_sub_mode",
        "stage_lock",
        "is_tutor_collapsed",
        "discipline_category",
        "project_enabled",
        "project_frozen",
        "project_title",
        "reader",
        "board",
        "graph",
        "quiz",
        "simulation",
        "lesson",
        "project_studio",
    }
    assert set(dumped.keys()) == expected_top_keys
    assert set(dumped["reader"].keys()) == set(ReaderTelemetry.model_fields.keys())
    assert set(dumped["board"].keys()) == set(BoardTelemetry.model_fields.keys())
    assert set(dumped["graph"].keys()) == set(GraphTelemetry.model_fields.keys())
    assert set(dumped["quiz"].keys()) == set(QuizTelemetry.model_fields.keys())
    assert set(dumped["simulation"].keys()) == set(SimulationTelemetry.model_fields.keys())
    assert set(dumped["lesson"].keys()) == set(LessonTelemetry.model_fields.keys())
    assert dumped["reader"]["crop_box"] is None
    assert dumped["discipline_category"] is None
    assert dumped["project_enabled"] is False
    assert dumped["project_frozen"] is False
    assert dumped["project_title"] is None
    assert dumped["project_studio"] is None

    proj_snap = WorkspaceTelemetrySnapshot(
        active_tab="project",
        project_studio=ProjectStudioTelemetry(
            active_milestone_id="ms_1",
            active_milestone_status="in_progress",
            active_deliverable_id="del_1",
            draft_char_count=128,
            submission_count=2,
            pinned_blocks_count=3,
            unmet_criteria_count=1,
            linked_chapter="Chapter 2",
        ),
    )
    assert proj_snap.active_tab == "project"
    assert proj_snap.project_studio is not None
    assert proj_snap.project_studio.draft_char_count == 128
    for bad_ps in (
        {"draft_char_count": -1},
        {"submission_count": -1},
        {"pinned_blocks_count": -1},
        {"unmet_criteria_count": -1},
    ):
        with pytest.raises(ValidationError):
            ProjectStudioTelemetry(**bad_ps)


def test_telemetry_truncation_and_validation():
    long_highlight = "x" * 950
    long_question = "q" * 500
    snap = WorkspaceTelemetrySnapshot(
        reader=ReaderTelemetry(highlighted_text=long_highlight, crop_box=[10.5, 20.0, 300.0, 400.0]),
        quiz=QuizTelemetry(current_question_text=long_question),
    )
    assert len(snap.reader.highlighted_text) == 600
    assert len(snap.quiz.current_question_text) == 300
    assert snap.reader.crop_box == [10.5, 20.0, 300.0, 400.0]

    # None coerces cleanly to empty string without crashing chat turns
    coerced = WorkspaceTelemetrySnapshot(
        reader=ReaderTelemetry(highlighted_text=None),  # type: ignore[arg-type]
        quiz=QuizTelemetry(current_question_text=None),  # type: ignore[arg-type]
    )
    assert coerced.reader.highlighted_text == ""
    assert coerced.quiz.current_question_text == ""

    with pytest.raises(ValidationError):
        WorkspaceTelemetrySnapshot(active_tab="invalid_tab")  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        WorkspaceTelemetrySnapshot(depth_mode="shallow")  # type: ignore[arg-type]


def test_implicit_signal_and_observation_contracts():
    assert set(get_args(ImplicitSignalKind)) == {
        "quiz_answer_hesitation",
        "misconception_node_click",
        "difficult_page_dwell",
    }
    sig = TelemetrySignal(
        user_id="u1",
        kind="quiz_answer_hesitation",
        fingerprint="quiz_answer_hesitation:doc.pdf:2",
        target_id="q_2",
        metrics={"flip_count": 3},
        workspace_telemetry=WorkspaceTelemetrySnapshot(user_id="u1"),
    )
    assert sig.metrics["flip_count"] == 3

    obs = ImplicitObservationPayload(
        observation_id="obs_1",
        kind="misconception_node_click",
        fingerprint="misconception_node_click:node_sgd",
        target_id="node_sgd",
        title="Misconception detected",
        message="Need a quick refresher?",
        suggested_prompt="Explain SGD step size",
        suggested_ui_actions=[
            UIAction(action_id="uia_1", op="select_graph_node", params={"node_id": "node_sgd"})
        ],
        cooldown_until_ms=1733130180000,
    )
    assert obs.suggested_ui_actions[0].op == "select_graph_node"

    with pytest.raises(ValidationError):
        TelemetrySignal(kind="unknown_signal")  # type: ignore[arg-type]


# ------------------------------------------------------------------------------
# 2. UIActionOp Catalog & 2-Tier Autonomy Policy Tests
# ------------------------------------------------------------------------------


def test_ui_action_op_catalog_partition_and_count():
    all_ops = set(get_args(UIActionOp))
    assert len(all_ops) == 67
    assert len(TIER1_AUTO_UNDO_OPS) == 54
    assert len(TIER2_CONFIRM_REQUIRED_OPS) == 13
    assert "submit_board_blank" in all_ops
    assert "submit_board_blank" in TIER1_AUTO_UNDO_OPS
    assert {"set_course_discipline", "set_course_project"}.issubset(all_ops)
    assert {"set_course_discipline", "set_course_project"}.issubset(TIER1_AUTO_UNDO_OPS)
    stage3_ops = {
        "focus_project_milestone",
        "pin_project_building_block",
        "highlight_project_criterion",
    }
    assert stage3_ops.issubset(all_ops)
    assert stage3_ops.issubset(TIER1_AUTO_UNDO_OPS)
    forbidden_ghostwriting_ops = {
        "write_project_draft",
        "edit_draft_content",
        "overwrite_project_draft",
        "force_complete_milestone",
        "set_milestone_completed",
    }
    assert all_ops.isdisjoint(forbidden_ghostwriting_ops)
    assert TIER1_AUTO_UNDO_OPS & TIER2_CONFIRM_REQUIRED_OPS == set()
    assert TIER1_AUTO_UNDO_OPS | TIER2_CONFIRM_REQUIRED_OPS == all_ops
    assert DYNAMIC_OVERWRITE_ESCALATION_OPS == {
        "start_lesson",
        "generate_quiz",
        "generate_simulation",
        "submit_board_blank",
    }
    assert DYNAMIC_OVERWRITE_ESCALATION_OPS.issubset(TIER1_AUTO_UNDO_OPS)


def test_ui_action_tier2_enforcement_and_dynamic_escalation():
    # Tier-2 ops MUST force confirm_required, requires_confirmation=True, reversible=False
    for op in TIER2_CONFIRM_REQUIRED_OPS:
        action = UIAction(
            action_id=f"uia_{op}",
            op=op,  # type: ignore[arg-type]
            autonomy_tier="auto_undo",
            requires_confirmation=False,
            reversible=True,
        )
        assert action.autonomy_tier == "confirm_required"
        assert action.requires_confirmation is True
        assert action.reversible is False

    # Tier-1 dynamic overwrite op can escalate cleanly to confirm_required
    escalated = UIAction(
        action_id="uia_gen_quiz",
        op="generate_quiz",
        autonomy_tier="confirm_required",
        confirmation_prompt="Replace active quiz?",
        target_summary="5 unanswered questions",
    )
    assert escalated.autonomy_tier == "confirm_required"
    assert escalated.requires_confirmation is True
    assert escalated.confirmation_prompt == "Replace active quiz?"

    with pytest.raises(ValidationError):
        UIAction(op="nonexistent_ui_op")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        UIAction(op="write_project_draft")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        UIAction(op="force_complete_milestone")  # type: ignore[arg-type]


def test_ui_action_confirm_and_result_payloads():
    confirm = UIActionConfirmPayload(user_id="u1", action_id="uia_1", approved=True, session_id="s1")
    assert confirm.approved is True

    res = UIActionResultPayload(
        user_id="u1",
        action_id="uia_1",
        op="switch_omni_tab",
        status="applied",
    )
    assert res.status == "applied"
    assert res.error is None

    with pytest.raises(ValidationError):
        UIActionResultPayload(
            user_id="u1",
            action_id="uia_1",
            op="switch_omni_tab",
            status="unknown_status",  # type: ignore[arg-type]
        )


# ------------------------------------------------------------------------------
# 3. EventKind.UI_ACTION, Mappers & Application Contracts Tests
# ------------------------------------------------------------------------------


def test_event_kind_ui_action_non_terminal_and_mapper_round_trip():
    assert EventKind.UI_ACTION.value == "ui_action"
    evt = ApplicationEvent(kind=EventKind.UI_ACTION)
    assert evt.is_terminal is False

    raw = {
        "type": "UI_ACTION",
        "message": "Switching tab",
        "agent": "professor",
        "action_id": "uia_42",
        "op": "switch_omni_tab",
        "params": {"tab": "graph"},
        "autonomy_tier": "auto_undo",
        "requires_confirmation": False,
        "reversible": True,
        "label": "Open Knowledge Graph",
        "reason": "Inspect prerequisites",
        "confirmation_prompt": None,
        "target_summary": "Graph tab",
    }
    mapped = map_runtime_event(raw)
    assert mapped.kind is EventKind.UI_ACTION
    assert mapped.is_terminal is False
    assert mapped.agent_name == "professor"
    assert mapped.payload["action_id"] == "uia_42"
    assert mapped.payload["op"] == "switch_omni_tab"
    assert mapped.payload["params"] == {"tab": "graph"}
    assert mapped.payload["autonomy_tier"] == "auto_undo"


def test_application_contracts_backward_compatibility():
    # Positional calls matching existing test_facade.py usage
    q_pos = QuestionRequest("u1", "What is SGD?", "global_qa")
    assert q_pos.workspace_telemetry == {}
    q_full = QuestionRequest(
        user_id="u1",
        query="Explain",
        mode="local_qa",
        workspace_telemetry={"active_tab": "graph"},
    )
    assert q_full.workspace_telemetry["active_tab"] == "graph"

    l_pos = LessonRequest("u1", "book.md", "Sec 1", {"step_id": "1"})
    assert l_pos.workspace_telemetry == {}

    r_pos = ResumeLessonRequest("u1", "book.md", "Sec 1")
    assert r_pos.workspace_telemetry == {}

    i_pos = IngestDocumentRequest("# content", "book.md")
    assert i_pos.ingestion_config is None
    i_cfg = IngestDocumentRequest("# content", "book.md", ingestion_config={"depth_choice": "express"})
    assert i_cfg.ingestion_config == {"depth_choice": "express"}

    confirm_req = UIActionConfirmRequest(user_id="u1", action_id="uia_1", approved=False)
    assert confirm_req.session_id == ""
    with pytest.raises(FrozenInstanceError):
        confirm_req.approved = True  # type: ignore[misc]


# ------------------------------------------------------------------------------
# 4. Stage 2-4 Extension Contracts, Protocols & Boundary Hygiene Tests
# ------------------------------------------------------------------------------


def test_stage2_extension_contracts_validation():
    assert DepthMode == Literal_deep_express_check()
    assert IngestDepthChoice == DepthMode

    profile = DisciplineProfile(
        category="computer_science",
        sub_discipline="Distributed Systems",
        confidence=0.92,
        math_density=0.3,
        code_density=0.85,
        diagram_density=0.4,
        detected_keywords=["consensus", "raft"],
        recommended_depth="deep",
        recommended_board_ops=["diagram_flow", "trace_step"],
        supports_code_workbench=True,
        supports_symbolic_math=False,
    )
    cfg = IngestionModeConfig(depth_choice="deep", discipline_profile=profile)
    assert cfg.preserve_raw_chunks is True

    req = LosslessModeSwitchRequest(
        user_id="u1",
        course_id="c1",
        document_name="raft.pdf",
        from_mode="express",
        to_mode="deep",
    )
    assert req.preserve_mastery and req.preserve_fsrs_cards and req.preserve_board_sheets
    assert req.preserve_chat_turns and req.preserve_handovers

    res = LosslessModeSwitchResult(
        document_name="raft.pdf",
        from_mode="express",
        to_mode="deep",
        active_mode="deep",
        preserved_mastery_count=12,
        preserved_fsrs_count=8,
    )
    assert res.success is True

    with pytest.raises(ValidationError):
        DisciplineProfile(confidence=1.5)

    with pytest.raises(ValidationError):
        DisciplineProfile(category="astrology")  # type: ignore[arg-type]

    assert set(get_args(ProjectSelectionMode)) == {"suggested", "custom", "none"}
    assert set(get_args(ProjectDifficulty)) == {"starter", "intermediate", "advanced"}
    assert set(get_args(BgExtractionStatus)) == {"idle", "pending", "processing", "completed"}

    suggestion = ProjectSuggestion(
        suggestion_id="sug_1",
        title="Raft Consensus Simulator",
        summary="Build a leader election & log replication lab.",
        project_type="systems_lab",
        discipline="computer_science",
        difficulty="intermediate",
        deliverables=["Leader election module", "Unit test suite"],
        estimated_minutes=120,
    )
    assert suggestion.deliverables == ["Leader election module", "Unit test suite"]
    assert suggestion.estimated_minutes == 120
    assert ProjectSuggestion(suggestion_id="sug_2", title="Mini").estimated_minutes is None

    mode_state = CourseModeState(
        course_id="c1",
        depth_mode="express",
        discipline_profile=profile,
        discipline_override="computer_science",
        bg_extraction_status="processing",
        bg_extraction_progress=45.5,
        deep_ready=False,
    )
    assert mode_state.bg_extraction_progress == 45.5

    project_state = CourseProjectState(
        course_id="c1",
        enabled=True,
        frozen=False,
        selection_mode="suggested",
        suggestions=[suggestion],
    )
    assert project_state.suggestions[0].suggestion_id == "sug_1"

    with pytest.raises(ValidationError):
        ProjectSuggestion(suggestion_id="s_bad", title="Bad", estimated_minutes=-5)
    with pytest.raises(ValidationError):
        CourseModeState(bg_extraction_progress=105.0)
    with pytest.raises(ValidationError):
        CourseModeState(bg_extraction_progress=-1.0)
    with pytest.raises(ValidationError):
        CourseModeState(bg_extraction_status="broken")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        CourseModeState(updated_at_ms=-1)
    with pytest.raises(ValidationError):
        CourseProjectState(selection_mode="invalid")  # type: ignore[arg-type]


def Literal_deep_express_check():
    from typing import Literal

    return Literal["deep", "express"]


def test_stage3_and_stage4_contracts_and_protocols():
    deliverable = ProjectDeliverable(
        deliverable_id="del_1",
        title="Gradient Descent Solver",
        artifact_type="code",
        acceptance_criteria=["Converges on convex quadratic"],
    )
    milestone = ProjectMilestone(
        milestone_id="ms_1",
        title="Implement Optimizer",
        status="available",
        linked_chapter="Chapter 3",
        deliverables=[deliverable],
    )
    link = ChapterProjectLink(
        link_id="lnk_1",
        course_id="c1",
        document_name="opt.pdf",
        chapter_name="Chapter 3",
        project_id="proj_1",
        milestone_ids=["ms_1"],
    )
    workspace = ProjectStudioWorkspace(
        project_id="proj_1",
        course_id="c1",
        title="Optimization Lab",
        discipline="computer_science",
        milestones=[milestone],
        chapter_links=[link],
        completion_percent=25.0,
    )
    assert workspace.milestones[0].deliverables[0].artifact_type == "code"
    assert workspace.building_blocks == []
    assert workspace.language == "vi"
    assert workspace.custom_title_authored is False
    assert workspace.custom_summary_authored is False
    assert workspace.milestones[0].template_kind == "balanced"
    assert workspace.milestones[0].concept_badges == []
    assert workspace.milestones[0].revisions == []
    assert workspace.milestones[0].deliverables[0].draft_content == ""
    assert workspace.milestones[0].deliverables[0].citations == []
    assert CourseModeState().recommend_no_project_reason_code == ""
    assert CourseProjectState().recommend_no_project_reason_code == ""

    badge = MilestoneConceptBadge(
        concept_id="c_grad",
        label="Gradient Descent",
        status="has_misconception",
        misconception_detail="Sign error in update step",
    )
    citation = DeliverableCitation(
        citation_id="cit_1",
        source_file="opt.pdf",
        section_name="Chapter 3",
        page_number=42,
        quote="theta_{t+1} = theta_t - eta * grad",
    )
    block = ProjectBuildingBlock(
        block_id="blk_1",
        milestone_id="ms_1",
        kind="formula",
        title="GD Update",
        latex=r"\theta_{t+1} = \theta_t - \eta \nabla f(\theta_t)",
        source_surface="scratchpad",
        section_ref="Chapter 3",
        page_number=42,
    )
    crit_res = CriterionReviewResult(
        criterion_index=0,
        criterion_text="Converges on convex quadratic",
        status="met",
        student_evidence_quote="We set eta < 2/L",
        source_evidence_quote="Step size bound eta < 2/L",
        source_section="Chapter 3",
        source_page=43,
        evidence_guard_passed=True,
        sympy_verified=True,
    )
    rev = ProjectSubmissionRevision(
        revision_id="rev_s3_1",
        version=1,
        submitted_at_ms=1733130000000,
        deliverable_id="del_1",
        draft_snapshot="My derivation...",
        citations_snapshot=[citation],
        passed=True,
        criteria_results=[crit_res],
        socratic_hint="",
        hint_level=1,
        anti_spoiler_filtered=True,
        misconception_concepts=[],
        recommended_chapter="Chapter 3",
        recommended_section="Section 3.1",
    )
    assert badge.status == "has_misconception"
    assert block.kind == "formula"
    assert rev.criteria_results[0].sympy_verified is True

    with pytest.raises(ValidationError):
        MilestoneConceptBadge(concept_id="c1", label="L", status="unknown")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        DeliverableCitation(citation_id="c1", page_number=-1)
    with pytest.raises(ValidationError):
        CriterionReviewResult(criterion_index=-1, criterion_text="x", status="met")
    with pytest.raises(ValidationError):
        CriterionReviewResult(criterion_index=0, criterion_text="x", status="bogus")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ProjectSubmissionRevision(revision_id="r1", version=0, deliverable_id="d1")
    with pytest.raises(ValidationError):
        ProjectSubmissionRevision(revision_id="r1", version=1, deliverable_id="d1", hint_level=4)

    with pytest.raises(ValidationError):
        ProjectStudioWorkspace(project_id="p", title="bad", completion_percent=120.0)

    trace_step = SymbolicTraceStep(
        step_index=0,
        file_path="main.py",
        line_number=4,
        expression="lr * grad",
        variable_bindings={"lr": "0.01", "grad": "2.0"},
        condition_outcome=True,
    )
    trace = SymbolicDryRunTrace(
        trace_id="tr_1",
        language="python",
        entry_symbol="step",
        steps=[trace_step],
        passed=True,
    )
    comment = PRReviewComment(
        comment_id="cm_1",
        file_path="main.py",
        start_line=4,
        severity="warning",
        body="Check step size divergence",
    )
    review = InlinePRReview(
        review_id="rev_1",
        session_id="sess_1",
        verdict="changes_requested",
        comments=[comment],
        dry_run_trace=trace,
    )
    session = CodeWorkbenchSession(
        session_id="sess_1",
        language="python",
        files=[CodeFileBuffer(file_id="f1", path="main.py", language="python", is_entrypoint=True)],
        active_file_path="main.py",
        latest_trace=trace,
        latest_review=review,
    )
    assert session.latest_review is not None and session.latest_review.verdict == "changes_requested"

    class StubProjectService:
        def create_or_sync_workspace(self, user_id, course_id, chapters):
            return workspace

        def get_workspace(self, user_id, course_id):
            return workspace

        def sync_chapter_progress(self, user_id, course_id, chapter_name, learned_concepts):
            return workspace

        def submit_deliverable(self, user_id, project_id, milestone_id, deliverable):
            return milestone

    class StubCodeEvaluator:
        def run_symbolic_dry_run(self, session, entry_symbol="", sample_inputs=None):
            return trace

        def generate_inline_pr_review(self, session, target_concepts=None):
            return review

    assert isinstance(StubProjectService(), IProjectStudioService)
    assert isinstance(StubCodeEvaluator(), ICodeWorkbenchEvaluator)
    assert InterfacesProjectStudioService is IProjectStudioService
    assert InterfacesCodeWorkbenchEvaluator is ICodeWorkbenchEvaluator
    assert ILLMService and IVectorStore and IGraphStore


def test_stage2_4_pure_contract_boundaries_and_ts_parity():
    # 1. core/extension_contracts.py must contain ZERO UI or Stage 2-4 business logic imports
    ext_path = REPO_ROOT / "core" / "extension_contracts.py"
    tree = ast.parse(ext_path.read_text(encoding="utf-8"))
    forbidden_roots = {"fastapi", "agents", "runtime", "database", "api", "application", "orchestrator"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in forbidden_roots
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in forbidden_roots

    # 2. Frontend TS files must have ZERO TS `enum` declarations and futureStages.ts ZERO UI/runtime logic
    for ts_file in FRONTEND_TYPES_DIR.glob("*.ts"):
        content = ts_file.read_text(encoding="utf-8")
        assert not re.search(r"\benum\b", content), f"Forbidden TS enum in {ts_file.name}"

    future_ts = (FRONTEND_TYPES_DIR / "futureStages.ts").read_text(encoding="utf-8")
    for forbidden_kw in ("import React", "from \"react\"", "useState", "useEffect", "fetch(", "export function ", "export class "):
        assert forbidden_kw not in future_ts

    # 3. 1:1 Parity: UIActionOp & Action interfaces between Python and TS
    ui_ts = (FRONTEND_TYPES_DIR / "uiActions.ts").read_text(encoding="utf-8")
    ts_tier1 = set(_extract_ts_array_strings(ui_ts, "UI_ACTION_TIER1_OPS"))
    ts_tier2 = set(_extract_ts_array_strings(ui_ts, "UI_ACTION_TIER2_OPS"))
    ts_dyn = set(_extract_ts_array_strings(ui_ts, "UI_ACTION_DYNAMIC_OVERWRITE_OPS"))
    assert ts_tier1 == TIER1_AUTO_UNDO_OPS
    assert ts_tier2 == TIER2_CONFIRM_REQUIRED_OPS
    assert ts_dyn == DYNAMIC_OVERWRITE_ESCALATION_OPS
    assert set(_extract_ts_const_object_values(ui_ts, "UI_AUTONOMY_TIERS")) == set(get_args(UIAutonomyTier))
    assert set(_extract_ts_const_object_values(ui_ts, "UI_ACTION_STATUSES")) == set(get_args(UIActionStatus))
    assert _extract_ts_interface_fields(ui_ts, "UIActionPayload") == set(UIAction.model_fields.keys())
    assert _extract_ts_interface_fields(ui_ts, "UIActionConfirmPayload") == set(UIActionConfirmPayload.model_fields.keys())
    assert _extract_ts_interface_fields(ui_ts, "UIActionResultPayload") == set(UIActionResultPayload.model_fields.keys())

    # 4. 1:1 Parity: Telemetry & Signal interfaces between Python and TS
    tel_ts = (FRONTEND_TYPES_DIR / "telemetry.ts").read_text(encoding="utf-8")
    assert _extract_ts_interface_fields(tel_ts, "WorkspaceTelemetrySnapshot") == set(WorkspaceTelemetrySnapshot.model_fields.keys())
    assert _extract_ts_interface_fields(tel_ts, "ReaderTelemetry") == set(ReaderTelemetry.model_fields.keys())
    assert _extract_ts_interface_fields(tel_ts, "BoardTelemetry") == set(BoardTelemetry.model_fields.keys())
    assert _extract_ts_interface_fields(tel_ts, "GraphTelemetry") == set(GraphTelemetry.model_fields.keys())
    assert _extract_ts_interface_fields(tel_ts, "QuizTelemetry") == set(QuizTelemetry.model_fields.keys())
    assert _extract_ts_interface_fields(tel_ts, "SimulationTelemetry") == set(SimulationTelemetry.model_fields.keys())
    assert _extract_ts_interface_fields(tel_ts, "LessonTelemetry") == set(LessonTelemetry.model_fields.keys())
    assert _extract_ts_interface_fields(tel_ts, "ProjectStudioTelemetry") == set(ProjectStudioTelemetry.model_fields.keys())
    assert _extract_ts_interface_fields(tel_ts, "TelemetrySignalPayload") == set(TelemetrySignal.model_fields.keys())
    assert _extract_ts_interface_fields(tel_ts, "ImplicitObservationPayload") == set(ImplicitObservationPayload.model_fields.keys())
    assert set(_extract_ts_const_object_values(tel_ts, "IMPLICIT_SIGNAL_KINDS")) == set(get_args(ImplicitSignalKind))

    # 5. 1:1 Parity: Stage 2-4 fields and literals between core/extension_contracts.py and futureStages.ts
    assert set(_extract_ts_const_object_values(future_ts, "DISCIPLINE_CATEGORIES")) == set(get_args(DisciplineCategory))
    assert set(_extract_ts_const_object_values(future_ts, "PROJECT_SELECTION_MODES")) == set(get_args(ProjectSelectionMode))
    assert set(_extract_ts_const_object_values(future_ts, "PROJECT_DIFFICULTIES")) == set(get_args(ProjectDifficulty))
    assert set(_extract_ts_const_object_values(future_ts, "BG_EXTRACTION_STATUSES")) == set(get_args(BgExtractionStatus))
    assert set(_extract_ts_const_object_values(future_ts, "PROJECT_MILESTONE_STATUSES")) == set(get_args(ProjectMilestoneStatus))
    assert set(_extract_ts_const_object_values(future_ts, "CONCEPT_READINESS_STATUSES")) == set(get_args(ConceptReadinessStatus))
    assert set(_extract_ts_const_object_values(future_ts, "CRITERION_VERDICT_STATUSES")) == set(get_args(CriterionVerdictStatus))
    assert set(_extract_ts_const_object_values(future_ts, "PROJECT_BUILDING_BLOCK_KINDS")) == set(get_args(ProjectBuildingBlockKind))
    assert set(_extract_ts_const_object_values(future_ts, "BUILDING_BLOCK_SOURCE_SURFACES")) == set(get_args(BuildingBlockSourceSurface))
    assert set(_extract_ts_const_object_values(future_ts, "MILESTONE_TEMPLATE_KINDS")) == set(get_args(MilestoneTemplateKind))
    assert set(_extract_ts_const_object_values(future_ts, "SUPPORTED_CODE_LANGUAGES")) == set(get_args(SupportedCodeLanguage))
    assert set(_extract_ts_const_object_values(future_ts, "PR_REVIEW_SEVERITIES")) == set(get_args(PRReviewSeverity))
    assert set(_extract_ts_const_object_values(future_ts, "CODE_REVIEW_VERDICTS")) == set(get_args(CodeReviewVerdict))

    model_pairs = [
        ("DisciplineProfile", DisciplineProfile),
        ("IngestionModeConfig", IngestionModeConfig),
        ("LosslessModeSwitchRequest", LosslessModeSwitchRequest),
        ("LosslessModeSwitchResult", LosslessModeSwitchResult),
        ("ProjectSuggestion", ProjectSuggestion),
        ("CourseModeState", CourseModeState),
        ("CourseProjectState", CourseProjectState),
        ("MilestoneConceptBadge", MilestoneConceptBadge),
        ("DeliverableCitation", DeliverableCitation),
        ("ProjectBuildingBlock", ProjectBuildingBlock),
        ("CriterionReviewResult", CriterionReviewResult),
        ("ProjectSubmissionRevision", ProjectSubmissionRevision),
        ("ProjectDeliverable", ProjectDeliverable),
        ("ProjectMilestone", ProjectMilestone),
        ("ChapterProjectLink", ChapterProjectLink),
        ("ProjectStudioWorkspace", ProjectStudioWorkspace),
        ("CodeFileBuffer", CodeFileBuffer),
        ("SymbolicTraceStep", SymbolicTraceStep),
        ("SymbolicDryRunTrace", SymbolicDryRunTrace),
        ("PRReviewComment", PRReviewComment),
        ("InlinePRReview", InlinePRReview),
        ("CodeWorkbenchSession", CodeWorkbenchSession),
    ]
    for ts_name, py_model in model_pairs:
        assert _extract_ts_interface_fields(future_ts, ts_name) == set(py_model.model_fields.keys()), (
            f"Field mismatch for {ts_name}"
        )


# ------------------------------------------------------------------------------
# 5. Iteration 2 Adversarial Hardening Tests (C1-C6)
# ------------------------------------------------------------------------------


def test_c1_ui_action_tier2_assignment_and_model_copy_cannot_bypass():
    # Post-init attribute assignment cannot downgrade a Tier-2 destructive op
    action = UIAction(action_id="uia_del", op="delete_course")
    action.autonomy_tier = "auto_undo"
    action.requires_confirmation = False
    action.reversible = True
    assert action.autonomy_tier == "confirm_required"
    assert action.requires_confirmation is True
    assert action.reversible is False

    # Mutating a Tier-1 op to a Tier-2 op enforces Tier-2 invariants immediately
    escalated = UIAction(action_id="uia_nav", op="switch_omni_tab")
    escalated.op = "delete_llm_key"
    assert escalated.autonomy_tier == "confirm_required"
    assert escalated.requires_confirmation is True
    assert escalated.reversible is False

    # model_copy(update=...) re-validates and blocks Tier-2 bypass
    copied_downgrade = action.model_copy(
        update={
            "autonomy_tier": "auto_undo",
            "requires_confirmation": False,
            "reversible": True,
        }
    )
    assert copied_downgrade.autonomy_tier == "confirm_required"
    assert copied_downgrade.requires_confirmation is True
    assert copied_downgrade.reversible is False

    copied_deep = UIAction(
        action_id="uia_tab",
        op="switch_omni_tab",
        params={"nested": [1, 2]},
    ).model_copy(
        update={"op": "delete_course", "autonomy_tier": "auto_undo"},
        deep=True,
    )
    assert copied_deep.autonomy_tier == "confirm_required"
    assert copied_deep.requires_confirmation is True
    assert copied_deep.reversible is False

    # Invalid literal assignment is rejected at assignment time
    with pytest.raises(ValidationError):
        action.autonomy_tier = "invalid_tier"  # type: ignore[assignment]


def test_c2_ui_action_bidirectional_escalation_sync():
    # Setting requires_confirmation=True on a Tier-1/dynamic op escalates autonomy_tier
    act_from_flag = UIAction(
        action_id="uia_start",
        op="start_lesson",
        requires_confirmation=True,
    )
    assert act_from_flag.autonomy_tier == "confirm_required"
    assert act_from_flag.requires_confirmation is True

    # Setting autonomy_tier="confirm_required" forces requires_confirmation=True
    act_from_tier = UIAction(
        action_id="uia_quiz",
        op="generate_quiz",
        autonomy_tier="confirm_required",
    )
    assert act_from_tier.autonomy_tier == "confirm_required"
    assert act_from_tier.requires_confirmation is True

    # Escalation via model_copy(update={"requires_confirmation": True}) also syncs
    copied = UIAction(action_id="uia_sim", op="generate_simulation").model_copy(
        update={"requires_confirmation": True}
    )
    assert copied.autonomy_tier == "confirm_required"
    assert copied.requires_confirmation is True


def test_c3_telemetry_numeric_fields_bounded_and_finite():
    invalid_snapshots = [
        {"captured_at_ms": -1},
        {"subsection_idx": -1},
    ]
    for kwargs in invalid_snapshots:
        with pytest.raises(ValidationError):
            WorkspaceTelemetrySnapshot(**kwargs)

    invalid_reader = [
        {"page_number": -1},
        {"zoom_pct": -1},
        {"dwell_seconds": -0.1},
        {"dwell_seconds": float("nan")},
        {"dwell_seconds": float("inf")},
    ]
    for kwargs in invalid_reader:
        with pytest.raises(ValidationError):
            ReaderTelemetry(**kwargs)

    with pytest.raises(ValidationError):
        BoardTelemetry(sheets_count=-1)
    with pytest.raises(ValidationError):
        BoardTelemetry(items_count=-1)

    invalid_quiz = [
        {"total_questions": -1},
        {"answered_count": -1},
        {"current_question_idx": -1},
        {"answer_change_count": -1},
        {"score": -0.1},
        {"score": float("nan")},
        {"score": float("inf")},
        {"due_fsrs_count": -1},
    ]
    for kwargs in invalid_quiz:
        with pytest.raises(ValidationError):
            QuizTelemetry(**kwargs)

    with pytest.raises(ValidationError):
        LessonTelemetry(current_step_idx=-1)
    with pytest.raises(ValidationError):
        LessonTelemetry(total_steps=-1)

    with pytest.raises(ValidationError):
        ImplicitObservationPayload(
            observation_id="obs_bad",
            kind="difficult_page_dwell",
            cooldown_until_ms=-1,
        )


def test_c4_telemetry_text_fields_reject_non_strings():
    for bad_value in ({"evil": 1}, ["list"], 12345, 0, False):
        with pytest.raises(ValidationError):
            ReaderTelemetry(highlighted_text=bad_value)  # type: ignore[arg-type]
        with pytest.raises(ValidationError):
            QuizTelemetry(current_question_text=bad_value)  # type: ignore[arg-type]


def test_c5_crop_box_and_extension_contract_bounds():
    for bad_box in (
        [],
        [1.0],
        [1.0, 2.0, 3.0],
        [1.0, 2.0, 3.0, 4.0, 5.0],
        [float("nan"), 0.0, 1.0, 1.0],
        [float("inf"), 0.0, 1.0, 1.0],
        [True, False, True, False],
        [True, 0.0, 1.0, 2.0],
    ):
        with pytest.raises(ValidationError):
            ReaderTelemetry(crop_box=bad_box)

    with pytest.raises(ValidationError):
        ReaderTelemetry.model_validate_json('{"crop_box": [true, false, true, false]}')

    assert ReaderTelemetry(crop_box=None).crop_box is None
    assert ReaderTelemetry(crop_box=[0.0, 0.0, 100.0, 200.0]).crop_box == [0.0, 0.0, 100.0, 200.0]

    # PRReviewComment bounds and ordering
    assert PRReviewComment(comment_id="c1", file_path="a.py", start_line=5, end_line=5, body="ok").end_line == 5
    assert PRReviewComment(comment_id="c2", file_path="a.py", start_line=5, body="single").end_line is None

    for bad_comment in (
        {"start_line": 0},
        {"start_line": -5},
        {"start_line": 1, "end_line": 0},
        {"start_line": 1, "end_line": -2},
        {"start_line": 10, "end_line": 5},
    ):
        with pytest.raises(ValidationError):
            PRReviewComment(comment_id="c_bad", file_path="a.py", body="bad", **bad_comment)

    with pytest.raises(ValidationError):
        CodeFileBuffer(file_id="f1", path="a.py", cursor_line=0)
    with pytest.raises(ValidationError):
        SymbolicTraceStep(step_index=-1, line_number=1)
    with pytest.raises(ValidationError):
        SymbolicTraceStep(step_index=0, line_number=0)
    with pytest.raises(ValidationError):
        ProjectMilestone(milestone_id="m1", title="M1", order_index=-1)


def test_c6_map_runtime_event_handles_none_without_stringifying():
    evt_none = map_runtime_event({"type": "ui_action", "message": None, "content": None})
    assert evt_none.kind is EventKind.UI_ACTION
    assert evt_none.message == ""
    assert evt_none.content == ""

    evt_falsy_non_none = map_runtime_event({"type": "ui_action", "message": 0, "content": False})
    assert evt_falsy_non_none.message == "0"
    assert evt_falsy_non_none.content == "False"

