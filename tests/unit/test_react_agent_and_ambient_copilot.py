"""Unit & integration tests for Phase 15: Streaming ReAct Tools, Struggle Auto-Remediation, and Ambient Co-Pilot."""

from unittest.mock import MagicMock
import uuid

import pytest

from agents.professor_agent import ProfessorAgent
from application.contracts import LessonRequest, QuestionRequest, ResumeLessonRequest
from application.facade import LearningApplication
from core.schemas import AgentTask, BlackboardState
from database.semantic_dag import Neo4jManager
from database.structural_db import QdrantVectorStore
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import RuntimeEngine, SupportAgent
from runtime.protocols import extract_professor_directives
from runtime.react_tools import ReActToolExecutor, check_math_equivalence, safe_eval_math


def _pid(key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, key))


class _DummyEmbedder:
    def embed_query(self, text: str) -> list[float]:
        return [0.1] * 384

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[0.1] * 384 for _ in texts]


def test_react_verify_math_sandbox_sympy_numpy_and_ast_security():
    # SymPy eigenvalues & calculus
    eig = safe_eval_math("Matrix([[4, 1], [2, 3]]).eigenvals()")
    assert eig == {5: 1, 2: 1}
    deriv = safe_eval_math("diff(Symbol('x')**3 + 2*Symbol('x'), Symbol('x'))")
    assert str(deriv) == "3*x**2 + 2"

    # Multi-line matrix calculation + NumPy numerical check
    num_det = safe_eval_math("M = array([[2, 1], [1, 3]]); round(float(np.linalg.det(M)), 2)")
    assert num_det == 5.0

    # LaTeX / symbolic / unordered equivalence
    assert check_math_equivalence("\\frac{1}{2}", "0.5") is True
    assert check_math_equivalence("\\lambda = 3", "3") is True
    assert check_math_equivalence("2, 5", "\\lambda_1=5, \\lambda_2=2") is True
    assert check_math_equivalence("(x+1)^2", "x**2 + 2*x + 1") is True
    assert check_math_equivalence("7", "5") is False

    # Security: block imports, file I/O, dunder traversal
    for unsafe in (
        "__import__('os').system('echo pwn')",
        "open('secret.txt').read()",
        "(1).__class__.__base__.__subclasses__()",
        "lambda x: x + 1",
    ):
        with pytest.raises(ValueError):
            safe_eval_math(unsafe)

    executor = ReActToolExecutor()
    obs = executor.execute("verify_math", {"expr": "det(Matrix([[4, 2], [1, 3]]))"})
    assert obs["ok"] is True
    assert obs["result"] == "10"


def test_professor_and_support_inline_streaming_react_loop():
    class _Chunk:
        def __init__(self, content: str):
            self.content = content

    class _ReActProfLLM:
        def __init__(self):
            self.calls = 0

        def stream(self, messages):
            self.calls += 1
            if self.calls == 1:
                self._prefix = list(messages[:2])
                yield _Chunk("Để tìm định thức ma trận $A$, ta tính: ")
                yield _Chunk('[[TOOL_CALL:{"tool":"verify_math","args":{"expr":"Matrix([[4,2],[1,3]]).det()"}}]] ')
                yield _Chunk("giả sử nhẩm bừa là 99")  # Must be discarded after tool pause!
                return
            assert list(messages[:2]) == self._prefix
            assert messages[-2][0] == "assistant"
            assert "99" not in str(messages[-2][1])
            hum = str(messages[-1][1])
            assert '"result": "10"' in hum
            yield _Chunk('Kết quả chính xác là 10! [[BOARD:{"op":"write_eq","id":"eq_det","latex":"\\det(A)=10","narration":"Khớp hoàn toàn với kiểm chứng SymPy."}]] [[LESSON_COMPLETE]]')

        def invoke(self, messages):
            return _Chunk("")

    prof_llm_svc = MagicMock()
    prof_llm_svc.chat_llm = _ReActProfLLM()
    prof_llm_svc.llm = prof_llm_svc.chat_llm

    prof = ProfessorAgent(llm_service=prof_llm_svc, tools={"react_tools": ReActToolExecutor()})
    bb = BlackboardState(
        user_id="guest_01",
        target_file="la.md",
        target_section="Determinant",
        macro_context="Determinant of 2x2 matrix.",
    )
    task = AgentTask(task_id="t1", agent_name="professor", instruction="Tính định thức mẫu.")
    events = list(prof.stream_run(task, bb))

    statuses = [e["message"] for e in events if e.get("type") == "status"]
    deltas = "".join(e["content"] for e in events if e.get("type") == "token_delta")
    board_evts = [e["board_action"] for e in events if e.get("type") == "board_action"]
    prof_res = next(e["result"] for e in events if e.get("type") == "_professor_result")

    assert any("SymPy" in s for s in statuses)
    assert "99" not in deltas
    assert "10" in deltas
    assert len(board_evts) == 1
    assert board_evts[0]["latex"] == "\\det(A)=10"
    assert prof_res.message.metadata["react_steps"] == 2
    assert prof_res.message.metadata["lesson_complete"] is True

    # Verify SupportAgent inline streaming ReAct as well
    class _ReActSupportLLM:
        def __init__(self):
            self.calls = 0

        def stream(self, messages):
            self.calls += 1
            if self.calls == 1:
                self._prefix = list(messages[:2])
                yield _Chunk('Kiểm tra vế phương trình: [[TOOL_CALL:{"tool":"verify_math","args":{"lhs":"(2+3)*2","rhs":"10"}}]]')
                return
            assert list(messages[:2]) == self._prefix
            assert messages[-2][0] == "assistant"
            hum = str(messages[-1][1])
            assert '"equivalent": true' in hum.lower()
            yield _Chunk("Chính xác, kết quả đúng bằng 10!")

        def invoke(self, messages):
            return _Chunk("OK")

    sup_llm = _ReActSupportLLM()
    sup = SupportAgent(llm=sup_llm, stream_llm=sup_llm, tool_executor=ReActToolExecutor())
    s_evs = list(
        sup.stream_answer(
            query="Kiểm tra giúp em (2+3)*2 có bằng 10 không?",
            semantic_memory=[],
            recent_history=[],
            target_file="la.md",
            target_section="Determinant",
        )
    )
    assert any(e.get("type") == "status" and "SymPy" in str(e.get("message")) for e in s_evs)
    done = next(e for e in s_evs if e.get("type") == "answer_done")
    assert "10" in done["content"]


def test_ambient_scratchpad_watch_silent_emerald_check_vs_error_hint(monkeypatch, tmp_path):
    monkeypatch.setattr("database.structural_db.LocalFastEmbedder", _DummyEmbedder)
    vector = QdrantVectorStore(host="127.0.0.1", port=19998, local_data_dir=str(tmp_path))
    graph = Neo4jManager(uri="bolt://127.0.0.1:19999", user="neo4j", password="unused", local_data_dir=str(tmp_path))
    try:
        vector.upsert_section(
            "Trị riêng thỏa mãn \\det(A - \\lambda I) = 0.",
            {"source": "la.md", "section": "Eigen", "seq_id": 0},
            _pid("amb_sec1"),
        )

        class _JudgeLLM:
            def __init__(self, valid: bool):
                self.valid = valid

            def invoke(self, prompt):
                if self.valid:
                    return MagicMock(content='{"verdicts":[{"id":"stu_step_1","valid":true,"reason":"","hint":""}],"ink_hint":""}')
                return MagicMock(content='{"verdicts":[{"id":"stu_step_2","valid":false,"reason":"Nhầm dấu hạng tử tự do","hint":"Kiểm tra lại dấu trừ khi nhân chéo (2-λ)(3-λ)."}],"ink_hint":""}')

        rt = MultiAgentRuntime(graph_db=graph, vector_db=vector, critic_enabled=False)

        # 1. Valid step -> silent emerald check, zero ChatTurns persisted!
        sup_ok = SupportAgent(llm=_JudgeLLM(True))
        eng_ok = RuntimeEngine(multi_agent_runtime=rt, vector_db=vector, graph_db=graph, support_agent=sup_ok)
        res_ok = eng_ok.observe_student_scratchpad(
            user_id="guest_01",
            target_file="la.md",
            target_section="Eigen",
            sheet_id="stu_sheet_1",
            items=[{"op": "write_eq", "id": "stu_step_1", "latex": "(2-\\lambda)(3-\\lambda)=0", "source_kind": "student"}],
            board_context={
                "active_sheet_id": "stu_sheet_1",
                "sheets": [
                    {
                        "sheet_id": "stu_sheet_1",
                        "sheet_kind": "student",
                        "title": "Nháp của em 1",
                        "items": [{"op": "write_eq", "id": "stu_step_1", "latex": "(2-\\lambda)(3-\\lambda)=0", "source_kind": "student"}],
                    }
                ],
            },
        )
        assert res_ok["has_error"] is False
        assert res_ok["summary_hint"] == ""
        assert res_ok["board_actions"][0]["op"] == "emphasize"
        assert res_ok["board_actions"][0]["color"] == "emerald"
        assert res_ok["board_actions"][0]["label"] == "✓ Hợp lệ"
        assert graph.get_chat_history("guest_01", "la.md", "") == []

        # 2. Erroneous step -> strike_out + Socratic hint note directly on sheet
        sup_bad = SupportAgent(llm=_JudgeLLM(False))
        eng_bad = RuntimeEngine(multi_agent_runtime=rt, vector_db=vector, graph_db=graph, support_agent=sup_bad)
        res_bad = eng_bad.observe_student_scratchpad(
            user_id="guest_01",
            target_file="la.md",
            target_section="Eigen",
            sheet_id="stu_sheet_1",
            items=[{"op": "write_eq", "id": "stu_step_2", "latex": "\\lambda^2 - 5\\lambda - 6 = 0", "source_kind": "student"}],
            board_context={
                "active_sheet_id": "stu_sheet_1",
                "sheets": [
                    {
                        "sheet_id": "stu_sheet_1",
                        "sheet_kind": "student",
                        "title": "Nháp của em 1",
                        "items": [{"op": "write_eq", "id": "stu_step_2", "latex": "\\lambda^2 - 5\\lambda - 6 = 0", "source_kind": "student"}],
                    }
                ],
            },
        )
        assert res_bad["has_error"] is True
        ops = [a["op"] for a in res_bad["board_actions"]]
        assert ops == ["strike_out", "note"]
        assert res_bad["board_actions"][1]["insert_after"] == "stu_step_2"
        assert "Kiểm tra lại dấu" in res_bad["summary_hint"]
        assert graph.get_chat_history("guest_01", "la.md", "") == []
    finally:
        vector.close()


def test_checkpoint_two_wrong_tries_runs_diagnose_gap_and_pushes_side_frame(monkeypatch, tmp_path):
    monkeypatch.setattr("database.structural_db.LocalFastEmbedder", _DummyEmbedder)
    vector = QdrantVectorStore(host="127.0.0.1", port=19998, local_data_dir=str(tmp_path))
    graph = Neo4jManager(uri="bolt://127.0.0.1:19999", user="neo4j", password="unused", local_data_dir=str(tmp_path))
    try:
        # Graph prerequisite: Matrix Determinant -> Eigenvalue (unlearned!)
        graph.save_knowledge_graph(
            file_name="la.md",
            chapter_name="Ch1",
            section_title="Eigenvalue",
            nodes=[
                {"id": "Matrix Determinant", "canonical_name": "Matrix Determinant", "display_label": "Định thức ma trận", "type": "concept"},
                {"id": "Eigenvalue", "canonical_name": "Eigenvalue", "display_label": "Trị riêng", "type": "concept"},
            ],
            edges=[
                {"source": "Matrix Determinant", "target": "Eigenvalue", "relation": "PREREQUISITE_OF"},
            ],
            main_entities=["Eigenvalue"],
        )
        vector.upsert_section(
            "Trị riêng thỏa mãn \\det(A - \\lambda I) = 0.",
            {"source": "la.md", "section": "Eigenvalue", "seq_id": 0, "main_entities": "Eigenvalue"},
            _pid("gap_sec1"),
        )

        class _StubGapProf(ProfessorAgent):
            def run(self, task, blackboard: BlackboardState):
                return self._build_result(
                    task,
                    'Giải thích nhanh nền tảng: [[BOARD:{"op":"write_eq","id":"eq_det_base","latex":"\\det(A)=ad-bc","narration":"Nhớ lại định thức 2x2."}]] [[CHECKPOINT:{"question":"Tính nghiệm phương trình đặc trưng?","concept":"Eigenvalue","blank":{"id":"blank_1","prompt_latex":"\\det(A-\\lambda I)=[?]","expected":"0","choices":["0","1","5"]}}]]',
                    confidence=0.95,
                    metadata={
                        "board_actions": [{"op": "fill_blank", "id": "blank_1", "prompt_latex": "\\det(A-\\lambda I)=[?]", "expected": "0", "choices": ["0", "1", "5"]}],
                        "checkpoint": {"question": "Định thức bằng mấy?", "concept": "Eigenvalue", "blank": {"id": "blank_1", "prompt_latex": "\\det(A-\\lambda I)=[?]", "expected": "0", "choices": ["0", "1", "5"]}},
                    },
                )

        llm_svc = MagicMock()
        llm_svc.chat_llm = None
        llm_svc.llm = None
        rt = MultiAgentRuntime(llm_service=llm_svc, vector_db=vector, graph_db=graph, critic_enabled=False)
        rt.agents["professor"] = _StubGapProf(llm_svc, tools={"vector_db": vector, "graph_db": graph, "react_tools": rt.react_tools})
        engine = RuntimeEngine(multi_agent_runtime=rt, vector_db=vector, graph_db=graph, support_agent=MagicMock(), llm_service=llm_svc)
        facade = LearningApplication(ingestion=MagicMock(), runtime_engine=engine, vector_store=vector, graph_store=graph)

        # Start -> Checkpoint at step 1
        list(
            facade.stream_lesson(
                LessonRequest(
                    user_id="guest_01",
                    target_file="la.md",
                    target_section="Eigenvalue",
                    step_data={"step_title": "Eigenvalue", "prerequisite_mode": "skip", "interactive_checkpoints": True},
                )
            )
        )

        # 1st wrong answer -> stays on checkpoint WITHOUT spoiling '0'
        try1 = list(
            facade.resume_lesson(
                ResumeLessonRequest(
                    user_id="guest_01",
                    target_file="la.md",
                    target_section="Eigenvalue",
                    action="answer",
                    board_answer="5",
                )
            )
        )
        ckpt1 = next(e for e in try1 if e.kind.value == "socratic_checkpoint")
        assert ckpt1.payload["session"]["active_frame"]["frame_type"] == "main"
        strike1 = next(e for e in try1 if e.kind.value == "board_action" and e.payload["board_action"]["op"] == "strike_out")
        assert "0" not in strike1.payload["board_action"]["reason"]

        # 2nd wrong answer -> diagnose_gap finds Matrix Determinant unlearned & auto-PUSHES Frame 2 (Nhánh phụ)!
        try2 = list(
            facade.resume_lesson(
                ResumeLessonRequest(
                    user_id="guest_01",
                    target_file="la.md",
                    target_section="Eigenvalue",
                    action="answer",
                    board_answer="1",
                )
            )
        )
        ckpt2 = next(e for e in try2 if e.kind.value == "socratic_checkpoint")
        sess2 = ckpt2.payload["session"]
        assert sess2["active_frame"]["frame_type"] == "side"
        assert "Matrix Determinant" in sess2["active_frame"]["topic"]
        assert len(sess2["call_stack"]) == 2
    finally:
        vector.close()


def test_simulation_critical_point_gate_and_non_critical_zero_llm():
    llm = MagicMock()
    llm_svc = MagicMock()
    llm_svc.chat_llm = llm
    eng = RuntimeEngine(llm_service=llm_svc)

    sim_meta = {
        "simulation_id": "sim_gd",
        "title": "Hội tụ Gradient Descent",
        "target_param": "eta",
        "target_value": 0.2,
        "target_tolerance": 0.03,
        "parameters": [
            {"name": "eta", "min_val": 0.0, "max_val": 1.0, "default_val": 0.1},
        ],
    }

    # Non-critical value (0.45) -> returns None with 0 LLM calls!
    res_mid = eng.evaluate_simulation_critical_point(
        user_id="guest_01",
        target_file="opt.md",
        target_section="Gradient Descent",
        widget_id="sim_gd",
        values={"eta": 0.45},
        sim_meta=sim_meta,
        sim_card_id="sim_card_gd",
    )
    assert res_mid is None
    assert llm.invoke.call_count == 0

    # Degenerate zero boundary (eta = 0.0) -> triggers observation note pinned after simulation card
    llm.invoke.return_value = MagicMock(content="Khi eta = 0, trọng số đứng yên hoàn toàn.")
    res_zero = eng.evaluate_simulation_critical_point(
        user_id="guest_01",
        target_file="opt.md",
        target_section="Gradient Descent",
        widget_id="sim_gd",
        values={"eta": 0.0},
        sim_meta=sim_meta,
        sim_card_id="sim_card_gd",
        board_context={"active_sheet_id": "s1", "sheets": [{"sheet_id": "s1", "title": "Tờ 1", "items": [{"op": "pin_simulation", "id": "sim_card_gd"}]}]},
    )
    assert res_zero is not None
    assert llm.invoke.call_count == 1
    assert res_zero["board_actions"][0]["op"] == "note"
    assert res_zero["board_actions"][0]["insert_after"] == "sim_card_gd"
    assert "đứng yên" in res_zero["board_actions"][0]["text"]
