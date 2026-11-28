"""Unit tests for Phase 8 Pillar 3: In-process SleepTimeConsolidator & 0ms Anticipatory Bridge."""

import time
from types import SimpleNamespace

from database.semantic_dag import Neo4jManager
from runtime.agent_runtime import MultiAgentRuntime
from runtime.sleep_consolidator import SleepTimeConsolidator


def test_sleep_consolidator_updates_profile_builds_bridge_and_prunes_cycles():
    gdb = Neo4jManager.__new__(Neo4jManager)
    gdb.is_connected = False
    gdb.driver = None

    gdb.save_table_of_contents(
        "ml.pdf",
        {"Chapter 1": ["1.1 Gradient Descent", "1.2 Stochastic Gradient Descent"]},
    )
    gdb.save_knowledge_graph(
        nodes=[
            {"name": "Gradient Descent", "name_vn": "Hạ Gradient"},
            {"name": "Chain Rule", "name_vn": "Quy tắc dây chuyền"},
        ],
        edges=[
            {"source": "Chain Rule", "target": "Chain Rule", "relation": "PREREQUISITE_OF"},  # self-loop
            {"source": "Gradient Descent", "target": "Chain Rule", "relation": "PREREQUISITE_OF"},
            {"source": "Chain Rule", "target": "Gradient Descent", "relation": "PREREQUISITE_OF"},  # 2-cycle
        ],
        file_name="ml.pdf",
        chapter_name="Chapter 1",
        section_title="1.1 Gradient Descent",
        main_entities=["Gradient Descent"],
    )
    gdb.mark_concept_misconception("Learning Rate", "Confused eta divergence threshold", user_id="u1")
    gdb.save_section_handover(
        "u1",
        "ml.pdf",
        "1.1 Gradient Descent",
        {"summary_text": "Đã hoàn thành Gradient Descent cơ bản.", "key_formulas": ["w_{t+1}=w_t-\\eta\\nabla L"]},
    )

    class _FakeVDB:
        def get_section_exact(self, target_file, target_section):
            return [
                {
                    "page_content": "1.2 Stochastic Gradient Descent updates parameters using single minibatches.",
                    "metadata": {"section": "1.2 Stochastic Gradient Descent", "type": "section_anchor"},
                }
            ]

    worker = SleepTimeConsolidator(graph_db=gdb, vector_db=_FakeVDB(), llm_service=None, debounce_seconds=0.05)
    result = worker.consolidate_now(
        user_id="u1",
        target_file="ml.pdf",
        current_section="1.1 Gradient Descent",
        reason="lesson_complete",
    )

    # 1. LearnerCognitiveProfile persisted
    profile = gdb.get_learner_profile("u1")
    assert profile["updated_reason"] == "lesson_complete"
    assert any("Learning Rate" in m for m in profile["recurring_misconceptions"])

    # 2. AnticipatoryBridgeNote pre-computed for sequential next section
    bridge = gdb.get_anticipatory_bridge("u1", "ml.pdf", "1.2 Stochastic Gradient Descent")
    assert bridge is not None
    assert "1.2 Stochastic Gradient Descent" in bridge["bridge_note"]
    assert result["anticipatory_bridge"]["target_section"] == "1.2 Stochastic Gradient Descent"

    # 3. PREREQUISITE_OF self-loop + 2-cycle pruned cleanly (2 edges removed: self-loop + back-edge)
    assert result["pruned_cycles"] >= 2
    remaining_prereq = [e for e in gdb._edges_store() if e.get("relation") == "PREREQUISITE_OF"]
    assert all(e["source"] != e["target"] for e in remaining_prereq)
    pairs = {(e["source"], e["target"]) for e in remaining_prereq}
    assert not any((tgt, src) in pairs for (src, tgt) in pairs)


def test_sleep_consolidator_debounce_and_zero_ms_runtime_injection():
    gdb = Neo4jManager.__new__(Neo4jManager)
    gdb.is_connected = False
    gdb.driver = None
    gdb.save_table_of_contents("dl.pdf", {"Ch1": ["Sec A", "Sec B"]})

    worker = SleepTimeConsolidator(graph_db=gdb, llm_service=None, debounce_seconds=0.08)
    worker.schedule(user_id="u1", target_file="dl.pdf", current_section="Sec A", reason="idle_90s")
    worker.schedule(user_id="u1", target_file="dl.pdf", current_section="Sec A", reason="ws_disconnect")

    for _ in range(30):
        if len(worker.completed_runs) >= 1:
            break
        time.sleep(0.03)

    assert len(worker.completed_runs) == 1
    assert worker.completed_runs[0]["reason"] == "ws_disconnect"

    # Inject bridge + profile into ProfessorAgent on next lesson start with 0 extra LLM calls
    captured_prompts = []

    class _SpyProfessorLLM:
        def invoke(self, messages):
            captured_prompts.append(str(messages[1][1]))
            return SimpleNamespace(content="Mở đầu Sec B liền mạch.[[LESSON_COMPLETE]]")

    rt = MultiAgentRuntime(
        llm_service=SimpleNamespace(chat_llm=_SpyProfessorLLM()),
        graph_db=gdb,
        critic_enabled=False,
    )
    list(
        rt.execute_learning(
            user_id="u1",
            target_file="dl.pdf",
            target_section="Sec B",
            step_data={"step_title": "Sec B"},
            macro_context="Sec B content.",
            interactive_checkpoints=False,
        )
    )
    assert "[SLEEP-TIME ANTICIPATORY BRIDGE NOTE" in captured_prompts[0]
    assert "[LEARNER COGNITIVE PROFILE]" in captured_prompts[0]
