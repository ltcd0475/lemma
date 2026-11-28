"""Unit tests for Stage 0 ReAct Hardening: FSRS retrievability scale normalization, gap severity ranking, and Append-Only Multi-Turn Prefix Caching."""

from unittest.mock import MagicMock

from agents.professor_agent import ProfessorAgent
from core.fsrs_scheduler import DAY_MS, create_initial_fsrs_card
from core.schemas import AgentTask, BlackboardState
from database.semantic_dag import Neo4jManager
from runtime.engine import SupportAgent
from runtime.react_tools import ReActToolExecutor


class _Chunk:
    def __init__(self, content: str):
        self.content = content


def test_normalize_retrievability_handles_percentage_and_ratio_scales():
    norm = ReActToolExecutor._normalize_retrievability

    # Integer percentage scale [0..100] as emitted by Neo4jManager.get_due_fsrs_cards
    assert norm(0) == 0.0
    assert norm(1) == 0.01
    assert norm(45) == 0.45
    assert norm(69) == 0.69
    assert norm(70) == 0.70
    assert norm(95) == 0.95
    assert norm(100) == 1.0

    # Float ratio scale [0.0..1.0] and float > 1.0 percentages
    assert norm(0.0) == 0.0
    assert norm(0.45) == 0.45
    assert norm(0.70) == 0.70
    assert norm(1.0) == 1.0
    assert norm(45.0) == 0.45
    assert norm("55%") == 0.55
    assert norm("0.35") == 0.35
    assert norm(None, default=1.0) == 1.0


def test_diagnose_gap_catches_decayed_percentage_fsrs_cards_and_ranks_severity(tmp_path):
    graph = Neo4jManager(
        uri="bolt://127.0.0.1:19999",
        user="neo4j",
        password="unused",
        local_data_dir=str(tmp_path),
    )
    now_ms = 1_800_000_000_000

    graph.save_knowledge_graph(
        file_name="la.md",
        chapter_name="Ch2",
        section_title="SVD",
        nodes=[
            {"id": "Matrix Multiplication", "canonical_name": "Matrix Multiplication", "type": "concept"},
            {"id": "Orthogonal Matrix", "canonical_name": "Orthogonal Matrix", "type": "concept"},
            {"id": "Eigenvalue", "canonical_name": "Eigenvalue", "type": "concept"},
            {"id": "SVD", "canonical_name": "SVD", "type": "concept"},
        ],
        edges=[
            {"source": "Matrix Multiplication", "target": "SVD", "relation": "PREREQUISITE_OF"},
            {"source": "Orthogonal Matrix", "target": "SVD", "relation": "PREREQUISITE_OF"},
            {"source": "Eigenvalue", "target": "SVD", "relation": "PREREQUISITE_OF"},
        ],
        main_entities=["SVD"],
    )

    # Mark all 3 prerequisites learned initially
    for cid in ("Matrix Multiplication", "Orthogonal Matrix", "Eigenvalue"):
        graph.mark_concept_as_learned(cid, user_id="u1")

    # Matrix Multiplication is fresh (R ~ 96%), Eigenvalue decayed moderately (R ~ 52%), Orthogonal Matrix severely decayed (R ~ 24%)
    fsrs = graph._fsrs_store()
    fsrs[("u1", "Matrix Multiplication")] = {
        **create_initial_fsrs_card(rating=4, now_ms=now_ms - 1 * DAY_MS),
        "stability": 30.0,
        "last_review_ms": now_ms - 1 * DAY_MS,
        "next_review_ms": now_ms - 1000,
    }
    fsrs[("u1", "Eigenvalue")] = {
        **create_initial_fsrs_card(rating=3, now_ms=now_ms - 25 * DAY_MS),
        "stability": 3.0,
        "last_review_ms": now_ms - 25 * DAY_MS,
        "next_review_ms": now_ms - DAY_MS,
    }
    fsrs[("u1", "Orthogonal Matrix")] = {
        **create_initial_fsrs_card(rating=2, now_ms=now_ms - 90 * DAY_MS),
        "stability": 3.0,
        "last_review_ms": now_ms - 90 * DAY_MS,
        "next_review_ms": now_ms - 10 * DAY_MS,
    }
    # Also mark target concept SVD itself with a misconception to ensure self-reference is excluded from weak_prerequisites
    graph.mark_concept_misconception("SVD", "Confused dimensions of Sigma", user_id="u1")

    orig_due = graph.get_due_fsrs_cards
    graph.get_due_fsrs_cards = lambda uid="guest_01", file_name="", limit=30: orig_due(
        user_id=uid, file_name=file_name, limit=limit, now_ms=now_ms
    )

    executor = ReActToolExecutor(graph_db=graph)
    res = executor.execute(
        "diagnose_gap",
        {"concept": "SVD"},
        {"user_id": "u1", "target_file": "la.md", "anchor_nodes": ["SVD"]},
    )

    assert res["ok"] is True
    assert res["has_prerequisite_gap"] is True
    assert "SVD" not in res["weak_prerequisites"]
    assert "Matrix Multiplication" not in res["weak_prerequisites"]
    # Both decayed prerequisites (< 70%) are caught despite 0..100 int scale, ordered most-decayed first
    assert res["weak_prerequisites"] == ["Orthogonal Matrix", "Eigenvalue"]
    assert res["root_concept"] == "Orthogonal Matrix"
    assert res["prerequisite_retrievability"]["Orthogonal Matrix"] < res["prerequisite_retrievability"]["Eigenvalue"] < 0.70

    # Now add an active misconception on Eigenvalue -> severity tier 0 promotes Eigenvalue above pure decay
    graph.mark_concept_misconception("Eigenvalue", "Forgot det(A - lambda I) = 0 sign", user_id="u1")
    res_misc = executor.execute(
        "diagnose_gap",
        {"concept": "SVD"},
        {"user_id": "u1", "target_file": "la.md", "anchor_nodes": ["SVD"]},
    )
    assert res_misc["root_concept"] == "Eigenvalue"
    assert res_misc["weak_prerequisites"][0] == "Eigenvalue"


def test_three_step_append_only_prefix_cache_invariance_in_professor_and_support():
    class _ThreeStepLLM:
        def __init__(self):
            self.recorded_calls: list[list[tuple]] = []

        def stream(self, messages):
            snapshot = [(m[0], m[1]) for m in messages]
            self.recorded_calls.append(snapshot)
            step = len(self.recorded_calls)
            if step == 1:
                yield _Chunk('Bước 1 kiểm tra vết ma trận: [[TOOL_CALL:{"tool":"verify_math","args":{"expr":"2 + 5"}}]] nháp sai 999')
            elif step == 2:
                yield _Chunk('Tổng vết bằng 7, giờ tính tích: [[TOOL_CALL:{"tool":"verify_math","args":{"expr":"2 * 5 - 1 * 2"}}]] nháp sai 888')
            else:
                yield _Chunk('Định thức bằng 8! [[BOARD:{"op":"write_eq","id":"eq_ok","latex":"\\det(A)=8"}]] [[LESSON_COMPLETE]]')

        def invoke(self, messages):
            snapshot = [(m[0], m[1]) for m in messages]
            self.recorded_calls.append(snapshot)
            step = len(self.recorded_calls)
            if step == 1:
                return _Chunk('Bước 1: [[TOOL_CALL:{"tool":"verify_math","args":{"expr":"3 + 4"}}]] bỏ đoạn này')
            return _Chunk('Kết quả chuẩn là 7. [[LESSON_COMPLETE]]')

    # 1. ProfessorAgent.stream_run (3-step chain)
    stream_llm = _ThreeStepLLM()
    svc = MagicMock()
    svc.chat_llm = stream_llm
    svc.llm = stream_llm
    prof = ProfessorAgent(llm_service=svc, tools={"react_tools": ReActToolExecutor()})
    bb = BlackboardState(user_id="guest_01", target_file="la.md", target_section="Eigen", macro_context="2x2 Eigenvalues.")
    task = AgentTask(task_id="s0_stream", agent_name="professor", instruction="Tính vết và định thức.")

    evs = list(prof.stream_run(task, bb))
    assert len(stream_llm.recorded_calls) == 3
    c1, c2, c3 = stream_llm.recorded_calls
    assert len(c1) == 2
    assert len(c2) == 4
    assert len(c3) == 6
    # Prefix KV-cache invariance: messages[0:2] on call 2 and messages[0:4] on call 3 never mutate!
    assert c2[:2] == c1
    assert c3[:4] == c2
    assert c2[2][0] == "assistant" and "999" not in c2[2][1]
    assert c2[3][0] == "human" and '"result": "7"' in c2[3][1]
    assert c3[4][0] == "assistant" and "888" not in c3[4][1]
    assert c3[5][0] == "human" and '"result": "8"' in c3[5][1]

    spoken = "".join(e["content"] for e in evs if e.get("type") == "token_delta")
    assert "999" not in spoken and "888" not in spoken and "8!" in spoken

    # 2. ProfessorAgent.run (sync path)
    sync_llm = _ThreeStepLLM()
    svc_sync = MagicMock()
    svc_sync.chat_llm = sync_llm
    svc_sync.llm = sync_llm
    prof_sync = ProfessorAgent(llm_service=svc_sync, tools={"react_tools": ReActToolExecutor()})
    res_sync = prof_sync.run(task, bb)
    assert res_sync.success is True
    assert res_sync.message.metadata["react_steps"] == 2
    assert sync_llm.recorded_calls[1][:2] == sync_llm.recorded_calls[0]
    assert "bỏ đoạn này" not in sync_llm.recorded_calls[1][2][1]

    # 3. SupportAgent.stream_answer (3-step Q&A chain)
    sup_llm = _ThreeStepLLM()
    sup = SupportAgent(llm=sup_llm, stream_llm=sup_llm, tool_executor=ReActToolExecutor())
    sup_evs = list(
        sup.stream_answer(
            query="Tính vết và định thức ma trận giúp em",
            semantic_memory=[],
            recent_history=[],
            target_file="la.md",
            target_section="Eigen",
        )
    )
    assert len(sup_llm.recorded_calls) == 3
    assert sup_llm.recorded_calls[1][:2] == sup_llm.recorded_calls[0]
    assert sup_llm.recorded_calls[2][:4] == sup_llm.recorded_calls[1]
    done = next(e for e in sup_evs if e.get("type") == "answer_done")
    assert "8!" in done["content"]
