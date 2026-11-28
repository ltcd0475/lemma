"""Unit tests for Phase 8 Pillar 1 & 2: ProfessorAgent directives, Parallel Context Fetch, Call-Stack (PUSH/POP), Auto-Compaction, Section Handover, and 1-hop Lookup."""

import time
from types import SimpleNamespace
from unittest.mock import MagicMock

from starlette.testclient import TestClient

from agents.base import BaseAgent
from agents.professor_agent import ProfessorAgent
from api.app import create_app
from api.dependencies import get_learning_app
from application.facade import LearningApplication
from core.schemas import AgentTask, BlackboardState, PedagogicalStackFrame
from database.semantic_dag import Neo4jManager
from runtime.agent_runtime import MultiAgentRuntime
from runtime.engine import RuntimeEngine
from runtime.protocols import StreamingBeatExtractor, extract_professor_directives


def test_streaming_extractor_parses_all_professor_directives_without_leakage():
    raw = (
        "Bắt đầu nhịp giảng. "
        '[[BOARD:{"op":"write_eq","id":"eq_p","latex":"E = mc^2"}]]'
        '[[CHECKPOINT:{"question":"Đại lượng c là gì?","concept":"Speed of Light","blank":{"prompt_latex":"c = [?]","expected":"Tốc độ ánh sáng","choices":["Tốc độ ánh sáng","Khối lượng"]}}]]'
        '[[SPAWN_SIMULATION:{"focus":"Relativistic energy"}]]'
        '[[LOOKUP_SECTION:{"query":"Newton momentum"}]]'
        "Em hãy trả lời câu hỏi này nhé."
        "[[LESSON_COMPLETE]]"
    )
    ext = StreamingBeatExtractor()
    events = []
    for i in range(0, len(raw), 5):
        events.extend(ext.feed(raw[i : i + 5]))
    events.extend(ext.flush())

    spoken = "".join(ev["content"] for ev in events if ev["type"] == "token_delta")
    assert "[[" not in spoken
    assert "CHECKPOINT" not in spoken
    assert "LESSON_COMPLETE" not in spoken
    assert "Bắt đầu nhịp giảng." in spoken
    assert "Em hãy trả lời câu hỏi này nhé." in spoken

    parsed = extract_professor_directives(raw)
    assert parsed["checkpoint"]["concept"] == "Speed of Light"
    assert parsed["spawn_simulation"]["focus"] == "Relativistic energy"
    assert parsed["lookup_section"]["query"] == "Newton momentum"
    assert parsed["lesson_complete"] is True
    assert parsed["board_actions"][0]["op"] == "write_eq"


def test_parallel_prefetch_handover_and_bounded_1hop_lookup():
    gdb = Neo4jManager.__new__(Neo4jManager)
    gdb.is_connected = False
    gdb.driver = None
    gdb.save_knowledge_graph(
        nodes=[
            {"name": "Chain Rule", "name_vn": "Quy tắc dây chuyền"},
            {"name": "Backpropagation", "name_vn": "Lan truyền ngược"},
        ],
        edges=[{"source": "Chain Rule", "target": "Backpropagation", "relation": "PREREQUISITE_OF"}],
        file_name="dl.pdf",
        chapter_name="Ch1",
        section_title="Sec 1",
        main_entities=["Backpropagation"],
    )
    gdb.save_section_handover(
        "u1",
        "dl.pdf",
        "Sec 1",
        {"summary_text": "Hoàn thành Sec 1: nắm vững đạo hàm hợp.", "key_formulas": ["(f∘g)'=f'g'"]},
    )
    gdb.save_anticipatory_bridge(
        "u1",
        "dl.pdf",
        "Sec 2",
        {"target_section": "Sec 2", "bridge_note": "Từ đạo hàm hợp Sec 1 ta nối thẳng sang lan truyền ngược Sec 2."},
    )

    class _FakeVDB:
        def search_semantic_memory(self, user_id, query, limit=5):
            return []

        def upsert_user_memory(self, *args, **kwargs):
            pass

        def get_section_exact(self, target_file, target_section):
            return [
                {"page_content": "Chapter 1 Chain Rule exact proof: dy/dx = dy/du * du/dx.", "metadata": {"section": "Sec 1", "type": "section_anchor"}},
                {"page_content": "Chapter 2 Backprop uses Chain Rule.", "metadata": {"section": "Sec 2", "type": "section_anchor"}},
            ]

    seen_prompts = []

    class _LookupLLM:
        def invoke(self, messages):
            prompt_txt = str(messages[1][1])
            seen_prompts.append(prompt_txt)
            if len(seen_prompts) == 1:
                return SimpleNamespace(
                    content=(
                        '[[LOOKUP_SECTION:{"query":"Chain Rule exact proof"}]]'
                        "Để thầy lật lại chứng minh Sec 1."
                    )
                )
            return SimpleNamespace(
                content=(
                    '[[BOARD:{"op":"write_eq","id":"bp1","latex":"\\\\delta_l = W^T \\\\delta_{l+1}"}]]'
                    "Dựa trên mục Sec 1 vừa đối chiếu, đây là công thức lan truyền ngược.[[LESSON_COMPLETE]]"
                )
            )

    rt = MultiAgentRuntime(
        llm_service=SimpleNamespace(chat_llm=_LookupLLM(), llm=None),
        vector_db=_FakeVDB(),
        graph_db=gdb,
        critic_enabled=False,
    )

    events = list(
        rt.execute_learning(
            user_id="u1",
            target_file="dl.pdf",
            target_section="Sec 2",
            step_data={"step_title": "Backprop", "main_entities": ["Backpropagation"]},
            macro_context="Backprop propagates errors layer by layer.",
            interactive_checkpoints=True,
        )
    )

    assert len(seen_prompts) == 2
    assert "[PREVIOUS SECTION HANDOVER DIGEST" in seen_prompts[0]
    assert "[SLEEP-TIME ANTICIPATORY BRIDGE NOTE" in seen_prompts[0]
    assert "[LOOKUP_SECTION VERBATIM EXCERPT]" in seen_prompts[1]
    assert "dy/dx = dy/du * du/dx" in seen_prompts[1]
    final_ev = next(e for e in events if e.get("type") == "final")
    assert "SectionHandover" or "handover_digest" in final_ev["summary_card"]
    # Handover for Sec 2 should now be saved
    assert gdb.get_latest_section_handover("u1", "dl.pdf", exclude_section="Sec 99")["from_section"] == "Sec 2"


def test_call_stack_push_isolates_main_sheet_and_pop_returns_one_line_digest():
    gdb = Neo4jManager.__new__(Neo4jManager)
    gdb.is_connected = False
    gdb.driver = None

    class _SideAwareLLM:
        def invoke(self, messages):
            sys_txt = str(messages[0][1]) if isinstance(messages, list) else str(messages)
            if isinstance(messages, list) and "Frame 1" in sys_txt:
                return SimpleNamespace(
                    content=(
                        '[[BOARD:{"op":"write_eq","id":"side_eq","latex":"\\\\eta > 0"}]]'
                        "Hệ số học $\\eta$ điều chỉnh độ lớn mỗi bước nhảy gradient."
                    )
                )
            if isinstance(messages, list):
                return SimpleNamespace(
                    content=(
                        '[[BOARD:{"op":"write_eq","id":"main_eq","latex":"w_{t+1} = w_t - \\\\eta \\\\nabla L"}]]'
                        "Hãy quan sát công thức cập nhật trọng số chính."
                        '[[CHECKPOINT:{"question":"Dấu trừ mang ý nghĩa gì?","concept":"Gradient Descent"}]]'
                    )
                )
            # Return digest / evaluation prompt
            return SimpleNamespace(content="Đã làm rõ vai trò bước nhảy η giữ quá trình hội tụ ổn định.")

    rt = MultiAgentRuntime(
        llm_service=SimpleNamespace(chat_llm=_SideAwareLLM()),
        graph_db=gdb,
        critic_enabled=False,
    )
    engine = RuntimeEngine(multi_agent_runtime=rt, graph_db=gdb)

    # 1. Start lesson -> pauses at Frame 0 Socratic checkpoint with main sheet_1
    start_evts = list(
        rt.execute_learning(
            user_id="u1",
            target_file="opt.pdf",
            target_section="GD",
            step_data={"step_title": "Gradient Descent", "main_entities": ["Gradient Descent"]},
            macro_context="GD updates weights iteratively.",
            interactive_checkpoints=True,
        )
    )
    ckpt = next(e for e in start_evts if e.get("type") == "socratic_checkpoint")
    main_sheet_id = ckpt["session"]["board_state"]["active_sheet_id"]
    assert main_sheet_id == "sheet_1"

    # 2. Ask side question during lesson -> Engine routes into Call-Stack PUSH Frame 1
    side_res = engine.process_action(
        action_mode="LOCAL_QA",
        query="Thầy ơi tham số eta trên bảng là gì ạ?",
        target_file="opt.pdf",
        target_section="GD",
        user_id="u1",
        focused_element_id="main_eq",
    )
    assert side_res["active_frame"]["frame_type"] == "side"
    sheets = side_res["board_state"]["sheets"]
    assert len(sheets) == 2
    assert sheets[0]["sheet_id"] == "sheet_1"
    # Frame 0's main sheet must NOT contain side_eq!
    assert all(it.get("id") != "side_eq" for it in sheets[0]["items"])
    # Side sheet MUST contain side_eq!
    assert any(it.get("id") == "side_eq" for it in sheets[1]["items"])

    # 3. POP Frame 1 via POP_STACK_FRAME WebSocket endpoint
    facade = LearningApplication(
        ingestion=MagicMock(),
        runtime_engine=engine,
        vector_store=MagicMock(),
        graph_store=gdb,
    )
    app = create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade

    with TestClient(app) as client:
        with client.websocket_connect("/api/ws/session/ws_stack_test") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "CONNECTED"
            ws.send_json({
                "type": "POP_STACK_FRAME",
                "payload": {"user_id": "u1", "target_file": "opt.pdf", "target_section": "GD", "resume_lesson": False},
            })
            deadline = time.time() + 3.0
            popped_ev = None
            while time.time() < deadline:
                msg = ws.receive_json()
                extra = (msg.get("payload") or {}).get("payload") or {}
                if msg.get("type") == "LESSON_EVENT" and extra.get("stack_event") == "popped":
                    popped_ev = extra
                    break
            assert popped_ev is not None
            assert popped_ev["return_digest"]
            assert popped_ev["board_state"]["active_sheet_id"] == "sheet_1"
            assert popped_ev["session"]["active_frame"]["frame_type"] == "main"


def test_auto_compaction_preserves_section_text_board_state_and_last_4_turns():
    rt = MultiAgentRuntime(critic_enabled=False)
    bb = BlackboardState(
        user_id="u1",
        target_file="book.pdf",
        target_section="Linear Algebra",
        macro_context="VERBATIM TEXTBOOK CONTENT: Ax = b",
        artifacts={"board_state": {"active_sheet_id": "sheet_1", "sheets": [{"sheet_id": "sheet_1", "title": "Main", "items": [{"op": "write_eq", "id": "eq1", "latex": "Ax=b"}]}]}},
    )
    frame = PedagogicalStackFrame(
        frame_id="frame_main",
        depth=0,
        frame_type="main",
        topic="Linear Algebra",
        messages=[{"role": "user" if i % 2 == 0 else "assistant", "content": f"Turn #{i} detail"} for i in range(18)],
    )
    compacted = rt.compact_frame_if_needed(frame, bb, max_turns=14)
    assert compacted is True
    assert len(frame.messages) == 4
    assert frame.messages[0]["content"] == "Turn #14 detail"
    assert frame.messages[-1]["content"] == "Turn #17 detail"
    assert "Turn #0 detail" in frame.compacted_summary or "Turn #13 detail" in frame.compacted_summary
    assert bb.macro_context == "VERBATIM TEXTBOOK CONTENT: Ax = b"
    assert bb.artifacts["board_state"]["sheets"][0]["items"][0]["id"] == "eq1"
