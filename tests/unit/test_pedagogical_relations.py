"""Unit tests for pedagogical relations and concept schemas.

Verifies:
- ConceptExtract and Concept Pydantic schemas.
- PedagogicalRelationType enum.
- Neo4jManager knowledge graph persistence for EXEMPLIFIES and APPLIED_IN.
"""

from unittest.mock import MagicMock
import pytest
from pydantic import ValidationError

from core.schemas import (
    Concept,
    ConceptExtract,
    PedagogicalRelation,
    PedagogicalRelationType,
)
from database.semantic_dag import Neo4jManager


def test_concept_extract_schema_validation():
    extract = ConceptExtract(
        name_en="Convolutional Neural Network",
        name_vn="Mạng nơ-ron tích chập",
        acronym="CNN",
        context_snippet="CNNs are widely used in computer vision.",
        source_location="slide:12",
    )
    assert extract.name_en == "Convolutional Neural Network"
    assert extract.name_vn == "Mạng nơ-ron tích chập"
    assert extract.acronym == "CNN"
    assert extract.source_location == "slide:12"


def test_concept_extract_minimal_and_invalid():
    # Only name_en is required
    minimal = ConceptExtract(name_en="Support Vector Machine")
    assert minimal.name_en == "Support Vector Machine"
    assert minimal.name_vn is None
    assert minimal.acronym is None

    # Missing name_en should raise ValidationError
    with pytest.raises(ValidationError):
        ConceptExtract()  # type: ignore


def test_concept_model_canonical_and_aliases():
    concept = Concept(
        id="cnn_node",
        canonical_name="Convolutional Neural Network",
        aliases=["CNN", "ConvNet", "Mạng nơ-ron tích chập"],
        source_locators=["lecture1.pdf::p4"],
        type="architecture",
        description="A specialized neural network for grid-like data.",
    )
    assert concept.canonical_name == "Convolutional Neural Network"
    assert len(concept.aliases) == 3
    assert "CNN" in concept.aliases
    assert concept.source_locators == ["lecture1.pdf::p4"]


def test_pedagogical_relation_type_enum():
    expected_relations = {
        "PREREQUISITE_OF",
        "RELATES_TO",
        "PART_OF",
        "DESCRIBES",
        "VERSUS",
        "EXEMPLIFIES",
        "APPLIED_IN",
    }
    actual_relations = {r.value for r in PedagogicalRelationType}
    assert actual_relations == expected_relations
    assert PedagogicalRelation == PedagogicalRelationType


def test_neo4j_save_knowledge_graph_persists_new_relations():
    manager = Neo4jManager.__new__(Neo4jManager)
    manager.is_connected = True
    manager.driver = MagicMock()

    mock_session = MagicMock()
    manager.driver.session.return_value.__enter__.return_value = mock_session

    nodes = [
        {
            "name": "Convolutional Neural Network",
            "canonical_name": "Convolutional Neural Network",
            "aliases": ["CNN", "ConvNet"],
            "type": "architecture",
            "description": "Grid processing network",
        },
        {
            "name": "Image Classification",
            "canonical_name": "Image Classification",
            "aliases": [],
            "type": "task",
            "description": "Visual task",
        },
        {
            "name": "ResNet",
            "canonical_name": "Residual Network",
            "aliases": ["ResNet"],
            "type": "model",
            "description": "Deep residual network",
        },
    ]

    edges = [
        {
            "source": "Convolutional Neural Network",
            "target": "Image Classification",
            "relation": "APPLIED_IN",
        },
        {
            "source": "ResNet",
            "target": "Convolutional Neural Network",
            "relation": "EXEMPLIFIES",
        },
        {
            "source": "ResNet",
            "target": "Image Classification",
            "relation": "NON_STANDARD_RELATION",  # Should fallback to RELATES_TO
        },
    ]

    manager.save_knowledge_graph(
        nodes=nodes,
        edges=edges,
        file_name="vision.md",
        chapter_name="Chapter 1",
        section_title="CNNs",
        main_entities=["Convolutional Neural Network"],
    )

    # Verify session run calls
    executed_queries = [call.args[0] for call in mock_session.run.call_args_list]

    # Verify nodes with canonical_name and aliases were merged
    assert any("canonical_name = $canonical_name" in q for q in executed_queries)
    assert any("aliases = [a IN coalesce(n.aliases, [])" in q for q in executed_queries)

    # Verify edges were created with allowed relations
    edge_queries = [q for q in executed_queries if "MERGE (c1)-[rel:" in q]
    assert len(edge_queries) == 3

    assert any("rel:APPLIED_IN" in q for q in edge_queries)
    assert any("rel:EXEMPLIFIES" in q for q in edge_queries)
    assert any("rel:RELATES_TO" in q for q in edge_queries)


def test_neo4j_save_knowledge_graph_keys_on_canonical_name():
    manager = Neo4jManager.__new__(Neo4jManager)
    manager.is_connected = True
    manager.driver = MagicMock()
    mock_session = MagicMock()
    manager.driver.session.return_value.__enter__.return_value = mock_session

    nodes = [
        {
            "name": "CNN",
            "canonical_name": "Convolutional Neural Network",
            "type": "architecture",
            "description": "Deep network",
        }
    ]
    edges = [
        {
            "source": "Convolutional Neural Network",
            "target": "Computer Vision",
            "relation": "APPLIED_IN",
        }
    ]

    manager.save_knowledge_graph(
        nodes=nodes,
        edges=edges,
        file_name="vision.md",
        chapter_name="Chapter 1",
        section_title="CNNs",
        main_entities=[],
    )

    # Verify node creation was keyed on canonical_name
    node_run_calls = [
        call.kwargs for call in mock_session.run.call_args_list if "MERGE (n:Concept {id: $id})" in call.args[0]
    ]
    assert len(node_run_calls) == 1
    assert node_run_calls[0]["id"] == "Convolutional Neural Network"
    assert "CNN" in node_run_calls[0]["aliases"]


def test_neo4j_manager_get_all_concepts():
    manager = Neo4jManager.__new__(Neo4jManager)
    manager.is_connected = True
    manager.driver = MagicMock()
    mock_session = MagicMock()
    manager.driver.session.return_value.__enter__.return_value = mock_session

    mock_record = {
        "id": "Convolutional Neural Network",
        "canonical_name": "Convolutional Neural Network",
        "aliases": ["CNN"],
        "description": "Grid processing network",
        "type": "architecture",
        "source_locators": ["doc1::ch1::sec1"],
    }
    mock_session.run.return_value = [mock_record]

    concepts = manager.get_all_concepts()
    assert len(concepts) == 1
    assert concepts[0]["canonical_name"] == "Convolutional Neural Network"
    assert concepts[0]["aliases"] == ["CNN"]


def test_neo4j_socratic_session_and_misconception_lifecycle():
    # 1. Offline fallback mode verifies state persists via in-memory stores cleanly
    offline = Neo4jManager.__new__(Neo4jManager)
    offline.is_connected = False
    offline.driver = None

    offline.mark_concept_misconception("Backprop", "Confused chain rule sign", user_id="u1")
    assert offline._misconceptions_store()[("u1", "Backprop")] == "Confused chain rule sign"

    offline.save_lesson_session(
        user_id="u1",
        file_name="dl.md",
        section_title="Sec 1",
        session_data={
            "session_id": "s1",
            "status": "WAITING_SOCRATIC",
            "current_step_idx": 1,
            "total_steps": 2,
            "pending_question": "Why chain rule?",
            "blackboard_json": "{}",
        },
        paused_concept="Backprop",
    )
    loaded = offline.get_lesson_session("u1", "dl.md", "Sec 1")
    assert loaded is not None
    assert loaded["paused_concept"] == "Backprop"
    assert loaded["pending_question"] == "Why chain rule?"

    offline.mark_concept_as_learned("Backprop", user_id="u1")
    assert ("u1", "Backprop") not in offline._misconceptions_store()

    offline.clear_lesson_session("u1", "dl.md", "Sec 1")
    assert offline.get_lesson_session("u1", "dl.md", "Sec 1") is None

    # 2. Online mock driver verifies Cypher statements & 4-state _fetch_visual_graph fields
    online = Neo4jManager.__new__(Neo4jManager)
    online.is_connected = True
    online.driver = MagicMock()
    mock_session = MagicMock()
    online.driver.session.return_value.__enter__.return_value = mock_session

    online.mark_concept_misconception("Backprop", "Sign error", user_id="u1")
    online.save_lesson_session(
        user_id="u1",
        file_name="dl.md",
        section_title="Sec 1",
        session_data={"session_id": "s2", "status": "WAITING_SOCRATIC", "pending_question": "Q?"},
        paused_concept="Backprop",
    )
    online.mark_concept_as_learned("Backprop", user_id="u1")
    queries = [call.args[0] for call in mock_session.run.call_args_list]
    assert any("MERGE (u)-[m:HAS_MISCONCEPTION]->(c)" in q for q in queries)
    assert any("MERGE (u)-[:ACTIVE_SESSION]->(s)" in q for q in queries)
    assert any("MERGE (s)-[:PAUSED_AT]->(c)" in q for q in queries)
    assert any("DELETE m" in q and "MERGE (u)-[r:HAS_LEARNED]->(c)" in q for q in queries)

    mock_session.run.return_value = [
        {
            "id": "Backprop",
            "description": "Backward pass",
            "type": "algorithm",
            "is_main": True,
            "canonical_name": "Backpropagation",
            "aliases": ["Backprop"],
            "learned": False,
            "has_misconception": True,
            "misconception_detail": "Sign error",
            "is_paused_target": True,
            "paused_question": "Why gradient flows backwards?",
            "relations": [],
        }
    ]
    graph = online.get_global_visual_graph("u1", "dl.md")
    assert len(graph["nodes"]) == 1
    node = graph["nodes"][0]
    assert node["has_misconception"] is True
    assert node["misconception_detail"] == "Sign error"
    assert node["is_paused_target"] is True
    assert node["paused_question"] == "Why gradient flows backwards?"

