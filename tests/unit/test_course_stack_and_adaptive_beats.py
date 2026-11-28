"""Unit tests for v3.1 Adaptive Syllabus Beats, Dual-Depth Teaching & 3-Tier Course Call-Stack."""

import json
from unittest.mock import MagicMock
import uuid

from agents.professor_agent import ProfessorAgent
from application.contracts import IngestDocumentRequest, LessonRequest, QuestionRequest
from application.facade import LearningApplication
from application.ingestion_service import IngestionService
from core.schemas import BlackboardState
from database.semantic_dag import Neo4jManager
from database.structural_db import QdrantVectorStore
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import RuntimeEngine, SupportAgent
from runtime.protocols import fallback_slice_markdown_beats, slice_section_into_beats


def _pid(key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, key))


class _TopicEmbedder:
    def embed_query(self, text: str) -> list[float]:
        low = str(text).lower()
        vec = [0.0] * 384
        if "svd" in low or "suy biến" in low or "singular" in low:
            for i in range(0, 128):
                vec[i] = 1.0
        else:
            for i in range(128, 256):
                vec[i] = 1.0
        return vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(t) for t in texts]


def test_fallback_and_semantic_beat_slicer_never_cuts_math_or_code_and_preserves_all_content():
    part_1 = (
        "## Mở đầu trực giác hình học\n\n"
        + ("Phép biến đổi tuyến tính kéo giãn không gian theo các phương đặc trưng riêng biệt. " * 42)
    )
    math_block = (
        "\n\n$$\n\\begin{aligned}\n"
        "A v &= \\lambda v \\\\\n"
        "(A - \\lambda I) v &= 0 \\\\\n"
        "\\det(A - \\lambda I) &= 0\n"
        "\\end{aligned}\n$$\n\n"
    )
    part_2 = (
        "## Chứng minh điều kiện suy biến\n\n"
        + ("Để phương trình thuần nhất có nghiệm không tầm thường $v \\neq 0$, ma trận phải suy biến. " * 42)
    )
    code_block = (
        "\n\n```python\n"
        "def power_iteration(A, num_iters=20):\n"
        "    b_k = [1.0, 0.5]\n"
        "    return b_k\n"
        "```\n\n"
    )
    part_3 = (
        "## Ví dụ số cụ thể\n\n"
        + ("Xét ma trận $A = \\begin{pmatrix} 4 & 1 \\\\ 2 & 3 \\end{pmatrix}$, đa thức đặc trưng có nghiệm $\\lambda_1=5, \\lambda_2=2$. " * 35)
    )
    full_md = f"[Pedagogical Context: Ch1 > Eigenvalues]\n\n{part_1}{math_block}{part_2}{code_block}{part_3}"

    beats = fallback_slice_markdown_beats(full_md, target_chars=3200, start_page=10, end_page=18)
    assert len(beats) >= 3
    for b in beats:
        assert b["markdown"].count("$$") % 2 == 0
        assert b["markdown"].count("```") % 2 == 0

    joined = "\n\n".join(b["markdown"] for b in beats)
    assert "\\det(A - \\lambda I)" in joined
    assert "def power_iteration" in joined
    assert "\\lambda_1=5, \\lambda_2=2" in joined

    semantic_specs = [
        {"beat_id": "beat_1", "title": "Trực giác co giãn", "archetype": "intuition", "start_anchor": "## Mở đầu trực giác hình học"},
        {"beat_id": "beat_2", "title": "Chứng minh định thức", "archetype": "derivation_proof", "start_anchor": "## Chứng minh điều kiện suy biến"},
        {"beat_id": "beat_3", "title": "Ví dụ tính trị riêng", "archetype": "worked_example", "start_anchor": "## Ví dụ số cụ thể", "needs_simulation": True},
    ]
    sliced = slice_section_into_beats(full_md, semantic_specs, start_page=10, end_page=18)
    assert len(sliced) == 3
    assert [b["archetype"] for b in sliced] == ["intuition", "derivation_proof", "worked_example"]
    assert sliced[2]["needs_simulation"] is True
    assert "def power_iteration" in sliced[1]["markdown"]
    assert "\\lambda_1=5" in sliced[2]["markdown"]


def test_stitch_then_segment_multi_window_ingestion_invokes_plan_section_beats_and_retires_group_vectors():
    class _FakeVDB:
        def __init__(self):
            self.sections = {}
            self.groups = []
            self.questions = []

        def upsert_section(self, text, metadata, parent_id):
            self.sections[metadata["section"]] = {"text": text, "metadata": metadata, "parent_id": parent_id}

        def upsert_curriculum_group(self, **kwargs):
            self.groups.append(kwargs)

        def upsert_questions(self, qa_pairs, parent_id, source_file):
            self.questions.extend(qa_pairs)

    class _FakeGDB:
        def save_table_of_contents(self, file_name, toc):
            pass

        def get_all_concepts(self):
            return []

        def save_knowledge_graph(self, **kwargs):
            pass

    long_section_md = (
        "Khởi đầu bằng định nghĩa không gian con bất biến. " * 50
        + "\n\nChứng minh định lý Cayley-Hamilton từng bước chi tiết. " * 55
        + "\n\nVí dụ áp dụng tính lũy thừa bậc cao của ma trận vuông. " * 50
    )

    class _FakeDocProc:
        def process_document(self, *, content="", filename="", file_bytes=None):
            return (
                [
                    {
                        "page_content": long_section_md,
                        "metadata": {
                            "Chapter": "Ch 3",
                            "Section": "3.1 Cayley-Hamilton",
                            "seq_id": 0,
                            "start_page": 1,
                            "end_page": 8,  # 8 pages -> 2 <=4-page windows, 0 subsections!
                        },
                    }
                ],
                {"Ch 3": ["3.1 Cayley-Hamilton"]},
            )

    plan_calls: list[str] = []

    class _FakeLLM:
        def extract_section_curriculum_and_dag(self, text, existing_nodes=None):
            return {
                "main_entities": ["Cayley-Hamilton Theorem"],
                "teaching_beats": [],
                "knowledge_graph": {
                    "nodes": [{"name": "Cayley-Hamilton Theorem", "name_vn": "Định lý Cayley-Hamilton", "type": "theorem", "description": "p(A)=0"}],
                    "edges": [],
                },
            }

        def generate_hypothetical_questions(self, text, num_questions=5):
            return [{"question": "Định lý Cayley-Hamilton phát biểu gì?", "key_knowledge": "Mọi ma trận vuông thỏa mãn đa thức đặc trưng của chính nó."}]

        def plan_section_beats(self, full_section_text, section_title=""):
            plan_calls.append(full_section_text)
            return [
                {
                    "beat_id": "beat_1",
                    "title": "Không gian con bất biến",
                    "archetype": "intuition",
                    "start_anchor": "Khởi đầu bằng định nghĩa không gian con bất biến.",
                },
                {
                    "beat_id": "beat_2",
                    "title": "Chứng minh Cayley-Hamilton",
                    "archetype": "derivation_proof",
                    "start_anchor": "Chứng minh định lý Cayley-Hamilton từng bước chi tiết.",
                },
                {
                    "beat_id": "beat_3",
                    "title": "Ví dụ tính lũy thừa ma trận",
                    "archetype": "worked_example",
                    "start_anchor": "Ví dụ áp dụng tính lũy thừa bậc cao của ma trận vuông.",
                },
            ]

    vdb = _FakeVDB()
    gdb = _FakeGDB()
    svc = IngestionService(
        vector_store=vdb,
        graph_store=gdb,
        llm_service=_FakeLLM(),
        document_processor=_FakeDocProc(),
        entity_resolver=MagicMock(
            resolve_section_entities=lambda nodes, edges, source_locator: (nodes, edges, {})
        ),
    )
    events = list(svc.ingest(IngestDocumentRequest(file_name="algebra.pdf", content=long_section_md)))
    assert any(ev.kind.value == "final" for ev in events)
    assert len(plan_calls) == 1
    assert len(vdb.groups) == 0  # Redundant curriculum_group vectors retired!

    stored_meta = vdb.sections["3.1 Cayley-Hamilton"]["metadata"]
    stored_beats = json.loads(stored_meta["teaching_beats_json"])
    assert len(stored_beats) == 3
    assert [b["title"] for b in stored_beats] == [
        "Không gian con bất biến",
        "Chứng minh Cayley-Hamilton",
        "Ví dụ tính lũy thừa ma trận",
    ]


def test_deep_multi_beat_progression_vs_express_mode_and_cross_chapter_rollover(monkeypatch, tmp_path):
    monkeypatch.setattr("database.structural_db.LocalFastEmbedder", _TopicEmbedder)
    vector = QdrantVectorStore(host="127.0.0.1", port=19998, local_data_dir=str(tmp_path))
    graph = Neo4jManager(uri="bolt://127.0.0.1:19999", user="neo4j", password="unused", local_data_dir=str(tmp_path))
    try:
        graph.save_table_of_contents(
            "course.pdf",
            {
                "Chương 1: Trị riêng": ["1.1 Trực giác", "1.2 Đa thức đặc trưng"],
                "Chương 2: Phân rã ma trận": ["2.1 Phân rã SVD"],
            },
        )
        three_beats = [
            {"beat_id": "beat_1", "title": "Định nghĩa trị riêng", "archetype": "definition_formula", "markdown": "Định nghĩa chuẩn: $A v = \\lambda v$ với $v \\neq 0$."},
            {"beat_id": "beat_2", "title": "Chứng minh đa thức đặc trưng", "archetype": "derivation_proof", "markdown": "Biến đổi tương đương $(A - \\lambda I)v = 0 \\iff \\det(A - \\lambda I) = 0$."},
            {"beat_id": "beat_3", "title": "Ví dụ ma trận 2x2", "archetype": "worked_example", "markdown": "Ví dụ tính nghiệm $\\lambda_1 = 5, \\lambda_2 = 2$ cho ma trận cụ thể."},
        ]
        vector.upsert_section(
            "\n\n".join(b["markdown"] for b in three_beats),
            {
                "source": "course.pdf",
                "Chapter": "Chương 1: Trị riêng",
                "section": "1.2 Đa thức đặc trưng",
                "seq_id": 1,
                "main_entities": "Characteristic Polynomial",
                "teaching_beats_json": json.dumps(three_beats, ensure_ascii=False),
            },
            _pid("sec_1_2"),
        )

        seen_micros: list[str] = []

        class _SpyProf(ProfessorAgent):
            def run(self, task, blackboard: BlackboardState):
                seen_micros.append(blackboard.micro_context)
                active_b = blackboard.artifacts.get("active_beat") or {}
                b_idx = int(active_b.get("beat_idx", 0))
                total_b = int(active_b.get("total_beats", 1))
                is_last = task.metadata.get("depth_mode") == "express" or b_idx >= total_b - 1
                meta = {
                    "board_actions": [
                        {
                            "op": "write_eq",
                            "id": f"eq_b{b_idx + 1}",
                            "latex": f"\\lambda_{b_idx + 1} = {b_idx + 1}",
                            "narration": f"Giải thích dòng {b_idx + 1}",
                        }
                    ],
                }
                if is_last:
                    meta["lesson_complete"] = True
                else:
                    meta["checkpoint"] = {
                        "question": f"Kiểm tra chặng {b_idx + 1}?",
                        "concept": "Characteristic Polynomial",
                        "blank": {"prompt_latex": "\\det(A-\\lambda I)=[?]", "expected": "0", "choices": ["0", "1"]},
                    }
                return self._build_result(task, f"Giảng xong nhịp {b_idx + 1}.", confidence=0.95, metadata=meta)

        llm_svc = MagicMock()
        llm_svc.chat_llm = None
        rt = MultiAgentRuntime(llm_service=llm_svc, vector_db=vector, graph_db=graph, critic_enabled=False)
        rt.agents["professor"] = _SpyProf(llm_svc, tools={"vector_db": vector, "graph_db": graph})
        engine = RuntimeEngine(multi_agent_runtime=rt, vector_db=vector, graph_db=graph, support_agent=MagicMock(), llm_service=llm_svc)
        facade = LearningApplication(ingestion=MagicMock(), runtime_engine=engine, vector_store=vector, graph_store=graph)

        # Beat 1/3 -> pauses at Socratic Checkpoint 1/3
        ev1 = list(
            facade.stream_lesson(
                LessonRequest(
                    user_id="guest_01",
                    target_file="course.pdf",
                    target_section="1.2 Đa thức đặc trưng",
                    step_data={"step_title": "1.2 Đa thức đặc trưng", "prerequisite_mode": "skip", "interactive_checkpoints": True, "depth_mode": "deep"},
                )
            )
        )
        ckpt1 = next(e for e in ev1 if e.kind.value == "socratic_checkpoint")
        assert ckpt1.payload["session"]["current_step_idx"] == 1
        assert ckpt1.payload["session"]["total_steps"] == 3
        assert "Định nghĩa chuẩn" in seen_micros[0]

        # Parked sessions visible on Course Stack state!
        stack_mid = facade.list_course_stack_state("guest_01", "course.pdf")
        assert len(stack_mid["parked_sessions"]) == 1
        assert stack_mid["parked_sessions"][0]["section"] == "1.2 Đa thức đặc trưng"

        # Beat 2/3 -> opens new sheet & pauses at Socratic Checkpoint 2/3 (does NOT terminate prematurely!)
        from application.contracts import ResumeLessonRequest

        ev2 = list(
            facade.resume_lesson(
                ResumeLessonRequest(
                    user_id="guest_01",
                    target_file="course.pdf",
                    target_section="1.2 Đa thức đặc trưng",
                    board_answer="0",
                )
            )
        )
        ckpt2 = next(e for e in ev2 if e.kind.value == "socratic_checkpoint")
        assert ckpt2.payload["session"]["current_step_idx"] == 2
        assert ckpt2.payload["session"]["total_steps"] == 3
        assert "Biến đổi tương đương" in seen_micros[1]

        # Beat 3/3 -> completes section, POPs Section Frame with Handover + Cross-Chapter next_section '2.1 Phân rã SVD'!
        ev3 = list(
            facade.resume_lesson(
                ResumeLessonRequest(
                    user_id="guest_01",
                    target_file="course.pdf",
                    target_section="1.2 Đa thức đặc trưng",
                    board_answer="0",
                )
            )
        )
        final_ev = next(e for e in ev3 if e.kind.value == "final")
        assert final_ev.payload["stack_event"] == "section_popped"
        assert final_ev.payload["summary_card"]["next_section"] == "2.1 Phân rã SVD"
        assert "Ví dụ tính nghiệm" in seen_micros[2]

        stack_after = facade.list_course_stack_state("guest_01", "course.pdf")
        assert len(stack_after["parked_sessions"]) == 0
        assert len(stack_after["handovers"]) == 1
        assert stack_after["handovers"][0]["from_section"] == "1.2 Đa thức đặc trưng"

        # Express mode synthesizes onto 1 executive sheet in a single pass
        ev_exp = list(
            facade.stream_lesson(
                LessonRequest(
                    user_id="guest_01",
                    target_file="course.pdf",
                    target_section="1.2 Đa thức đặc trưng",
                    step_data={"step_title": "1.2 Đa thức đặc trưng", "prerequisite_mode": "skip", "interactive_checkpoints": True, "depth_mode": "express"},
                )
            )
        )
        final_exp = next(e for e in ev_exp if e.kind.value == "final")
        assert final_exp.payload["summary_card"]["depth_mode"] == "express"
        assert "Tờ tổng hợp" in final_exp.payload["board_state"]["sheets"][0]["title"]
    finally:
        vector.close()


def test_upward_global_qa_delegation_keeps_section_pop_unpolluted_and_persists_on_course_trunk(monkeypatch, tmp_path):
    monkeypatch.setattr("database.structural_db.LocalFastEmbedder", _TopicEmbedder)
    vector = QdrantVectorStore(host="127.0.0.1", port=19998, local_data_dir=str(tmp_path))
    graph = Neo4jManager(uri="bolt://127.0.0.1:19999", user="neo4j", password="unused", local_data_dir=str(tmp_path))
    try:
        vector.upsert_section(
            "Trị riêng thỏa mãn A v = lambda v.",
            {"source": "math.md", "section": "Sec 1: Eigenvalues", "Chapter": "Ch1", "seq_id": 0, "main_entities": "Eigenvalue"},
            _pid("d_sec1"),
        )
        vector.upsert_section(
            "Phân rã SVD tách ma trận thành U Sigma V^T dựa trên giá trị suy biến.",
            {"source": "math.md", "section": "Sec 2: SVD", "Chapter": "Ch2", "seq_id": 1, "main_entities": "SVD"},
            _pid("d_sec2"),
        )
        vector.upsert_questions(
            [{"question": "Phân rã SVD và giá trị suy biến là gì?", "key_knowledge": "M = U Sigma V^T."}],
            _pid("d_sec2"),
            "math.md",
        )

        class _Chunk:
            def __init__(self, content: str):
                self.content = content

        class _DelegationLLM:
            def __init__(self):
                self.calls = 0

            def stream(self, messages):
                self.calls += 1
                if self.calls == 1:
                    yield _Chunk(
                        'Mở đầu trị riêng [[BOARD:{"op":"write_eq","id":"eq_eig","latex":"Av=\\lambda v"}]] '
                        '[[CHECKPOINT:{"question":"v khác gì?","concept":"Eigenvalue"}]]'
                    )
                    return
                if self.calls == 2:
                    yield _Chunk("Trên Mạch chính: SVD ở Chương 2 mở rộng trị riêng cho ma trận chữ nhật.")
                    return
                if self.calls == 3:
                    # Layer 2 sentinel trigger when Layer 1 stayed local
                    yield _Chunk('[[ESCALATE_GLOBAL:{"query":"SVD","scope":"file"}]]')
                    return
                yield _Chunk("Giải đáp từ Mạch chính qua sentinel: SVD dùng giá trị suy biến.")

            def invoke(self, messages):
                return _Chunk("Tóm tắt ngắn.")

        fake_llm = _DelegationLLM()
        llm_service = MagicMock()
        llm_service.chat_llm = fake_llm
        llm_service.llm = fake_llm
        rt = MultiAgentRuntime(llm_service=llm_service, graph_db=graph, vector_db=vector, critic_enabled=False)
        engine = RuntimeEngine(
            multi_agent_runtime=rt,
            vector_db=vector,
            graph_db=graph,
            support_agent=SupportAgent(llm=fake_llm, stream_llm=fake_llm),
            llm_service=llm_service,
        )
        facade = LearningApplication(ingestion=MagicMock(), runtime_engine=engine, vector_store=vector, graph_store=graph)

        # 1. Start Section Pop on Sec 1 -> pauses at checkpoint
        list(
            facade.stream_lesson(
                LessonRequest(
                    user_id="guest_01",
                    target_file="math.md",
                    target_section="Sec 1: Eigenvalues",
                    step_data={"step_title": "Sec 1: Eigenvalues", "prerequisite_mode": "skip", "interactive_checkpoints": True},
                )
            )
        )

        # 2. Ask cross-chapter SVD question (Layer 1 Vector Probe hits Sec 2) -> delegated upward to Course Trunk!
        qa_layer1 = list(
            facade.stream_ask(
                QuestionRequest(
                    user_id="guest_01",
                    query="Phân rã SVD và giá trị suy biến ở chương sau liên hệ gì?",
                    mode="AUTO_QA",
                    target_file="math.md",
                    target_section="Sec 1: Eigenvalues",
                )
            )
        )
        fin_1 = next(e for e in qa_layer1 if e.kind.value == "final")
        assert fin_1.payload["frame_tier"] == "course"
        assert fin_1.payload["delegated_from_section"] == "Sec 1: Eigenvalues"

        # 3. Ask subtle global question triggering Layer 2 [[ESCALATE_GLOBAL]] -> also delegated to Course Trunk!
        qa_layer2 = list(
            facade.stream_ask(
                QuestionRequest(
                    user_id="guest_01",
                    query="Liên hệ khái niệm này với phần nâng cao cuối sách?",
                    mode="AUTO_QA",
                    target_file="math.md",
                    target_section="Sec 1: Eigenvalues",
                )
            )
        )
        fin_2 = next(e for e in qa_layer2 if e.kind.value == "final")
        assert fin_2.payload["frame_tier"] == "course"
        assert fin_2.payload["delegated_from_section"] == "Sec 1: Eigenvalues"

        # Section Pop's LessonSession call_stack remains 100% unpolluted (only frame_main, no side detour)!
        active_sess = facade.get_active_session("guest_01", "math.md", "Sec 1: Eigenvalues")
        assert active_sess is not None
        assert len(active_sess["call_stack"]) == 1
        assert active_sess["call_stack"][0]["frame_type"] == "main"

        # Course Trunk history (target_section="") holds both global turns with section == ""!
        all_turns = graph.get_chat_history("guest_01", "math.md", "")
        assert len(all_turns) == 2
        assert all(t["section"] == "" for t in all_turns)
    finally:
        vector.close()


def test_course_trunk_greeting_strips_parked_board_blank_and_injects_trunk_digest(monkeypatch, tmp_path):
    monkeypatch.setattr("database.structural_db.LocalFastEmbedder", _TopicEmbedder)
    vector = QdrantVectorStore(host="127.0.0.1", port=19998, local_data_dir=str(tmp_path))
    graph = Neo4jManager(uri="bolt://127.0.0.1:19999", user="neo4j", password="unused", local_data_dir=str(tmp_path))
    try:
        vector.upsert_section(
            "Phân rã SVD tách ma trận thành U Sigma V^T.",
            {"source": "math.md", "section": "2. Phân rã SVD", "Chapter": "Ch2", "seq_id": 1, "main_entities": "SVD"},
            _pid("trunk_sec2"),
        )
        graph.save_section_handover(
            "guest_01",
            "math.md",
            "1. Trị riêng",
            {
                "from_section": "1. Trị riêng",
                "key_formulas": ["$Av=\\lambda v$"],
                "student_insights": ["Eigenvalue"],
                "unresolved_notes": [],
                "summary_text": "Hoàn thành mục 1.",
            },
        )
        graph.save_lesson_session(
            "guest_01",
            "math.md",
            "2. Phân rã SVD",
            {
                "status": "WAITING_SOCRATIC",
                "current_step_idx": 1,
                "total_steps": 2,
                "pending_question": "SVD viết tắt của gì?",
                "blackboard": {"artifacts": {"depth_mode": "deep"}},
            },
        )

        captured_prompts: list[tuple[str, str]] = []

        class _Chunk:
            def __init__(self, content: str):
                self.content = content

        class _TrunkSpyLLM:
            def stream(self, messages):
                sys_p = str(messages[0][1])
                hum_p = str(messages[1][1])
                captured_prompts.append((sys_p, hum_p))
                yield _Chunk("Chào em! Em đã chốt mục 1 và đang tạm dừng ở Pop mục 2 (Chặng 1/2).")

            def invoke(self, messages):
                return _Chunk("Tóm tắt chào hỏi trên Mạch chính.")

        spy_llm = _TrunkSpyLLM()
        llm_service = MagicMock()
        llm_service.chat_llm = spy_llm
        llm_service.llm = spy_llm
        rt = MultiAgentRuntime(llm_service=llm_service, graph_db=graph, vector_db=vector, critic_enabled=False)
        engine = RuntimeEngine(
            multi_agent_runtime=rt,
            vector_db=vector,
            graph_db=graph,
            support_agent=SupportAgent(llm=spy_llm, stream_llm=spy_llm),
            llm_service=llm_service,
        )
        facade = LearningApplication(ingestion=MagicMock(), runtime_engine=engine, vector_store=vector, graph_store=graph)

        parked_board_with_blank = {
            "active_sheet_id": "s1",
            "sheets": [
                {
                    "sheet_id": "s1",
                    "title": "2. Phân rã SVD",
                    "items": [
                        {"op": "fill_blank", "id": "blank_step_1", "prompt_latex": "SVD = [?]", "expected": "Singular Value Decomposition"}
                    ],
                }
            ],
        }
        evs = list(
            facade.stream_ask(
                QuestionRequest(
                    user_id="guest_01",
                    query="hello",
                    mode="GLOBAL_QA",
                    target_file="math.md",
                    target_section="",
                    board_context=parked_board_with_blank,
                    focused_element_id="blank_step_1",
                )
            )
        )
        final_ev = next(e for e in evs if e.kind.value == "final")
        assert final_ev.payload["frame_tier"] == "course"
        assert "board_actions" not in final_ev.payload
        assert "board_state" not in final_ev.payload

        assert len(captured_prompts) == 1
        sys_prompt, hum_prompt = captured_prompts[0]
        assert "COURSE TRUNK MODE" in sys_prompt
        assert "BOARD EXERCISE GRADING MODE" not in sys_prompt
        assert "blank_step_1" not in hum_prompt
        assert "Pop đang mở/tạm dừng: 2. Phân rã SVD" in hum_prompt
        assert "1. Trị riêng" in hum_prompt
    finally:
        vector.close()
