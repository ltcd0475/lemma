"""Unit tests for Phase 8 Pillar 4: Canonical English ID, Sibling Contrast Guard, VERSUS edges & Bilingual Neo4j UI."""

from database.entity_resolver import AnchorEntityResolver, has_sibling_contrast
from database.semantic_dag import Neo4jManager


def test_has_sibling_contrast_catches_distinct_academic_variants():
    assert has_sibling_contrast("L1 Regularization", "L2 Regularization") is True
    assert has_sibling_contrast("1D Convolution", "2D Convolution") is True
    assert has_sibling_contrast("Type I Error", "Type II Error") is True
    assert has_sibling_contrast("Gaussian Elimination", "Gauss-Jordan Elimination") is True
    assert has_sibling_contrast("Gradient Descent", "Stochastic Gradient Descent") is True
    assert has_sibling_contrast("Forward Propagation", "Backward Propagation") is True
    assert has_sibling_contrast("Local Minimum", "Global Minimum") is True
    assert has_sibling_contrast("Pointwise Convergence", "Uniform Convergence") is True
    assert has_sibling_contrast("Discrete Distribution", "Continuous Distribution") is True
    assert has_sibling_contrast("Primal Problem", "Dual Problem") is True
    assert has_sibling_contrast("Supervised Learning", "Unsupervised Learning") is True

    # True acronyms and exact translations must NOT trigger false sibling contrast
    assert has_sibling_contrast("CNN", "Convolutional Neural Network") is False
    assert has_sibling_contrast("SGD", "Stochastic Gradient Descent") is False
    assert has_sibling_contrast("Gradient Descent", "Gradient Descent Algorithm") is False
    assert has_sibling_contrast("L1 Regularization", "Điều chuẩn L1") is False


def test_sibling_guard_blocks_high_cosine_false_merge_and_emits_versus_edge():
    class _FixedSimilarEmbedder:
        def embed_query(self, text):
            # Force nearly identical vectors (>= 0.99 cosine) across distinct concepts to stress-test guard
            low = text.lower()
            if "convolution" in low or "gauss" in low or "regularization" in low or "gradient" in low:
                return [1.0, 0.01, 0.0, 0.0]
            return [0.0, 0.0, 1.0, 0.0]

    resolver = AnchorEntityResolver(embed_model=_FixedSimilarEmbedder())
    raw_nodes = [
        {"name": "L1 Regularization", "name_vn": "Điều chuẩn L1", "type": "method", "description": "Sparsity penalty"},
        {"name": "L2 Regularization", "name_vn": "Điều chuẩn L2", "type": "method", "description": "Weight decay"},
        {"name": "Gaussian Elimination", "name_vn": "Phép khử Gauss", "type": "algorithm", "description": "Row echelon"},
        {"name": "Gauss-Jordan Elimination", "name_vn": "Phép khử Gauss-Jordan", "type": "algorithm", "description": "Reduced RREF"},
    ]

    final_nodes, final_edges, _ = resolver.resolve_section_entities(
        nodes=raw_nodes,
        edges=[],
        source_locator="la.pdf::ch1::sec1",
    )

    canonical_ids = {n["canonical_name"] for n in final_nodes}
    assert "L1 Regularization" in canonical_ids
    assert "L2 Regularization" in canonical_ids
    assert "Gaussian Elimination" in canonical_ids
    assert "Gauss-Jordan Elimination" in canonical_ids

    # Pre-filter step 0 against existing anchors also blocks cosine >= 0.99 auto-absorb for siblings
    unresolved, _, updated, name_map = resolver.pre_filter_with_existing_graph(
        entities=[{"name": "2D Convolution", "aliases": [], "description": "2D filter", "source_locators": []}],
        existing_anchors=[{"canonical_name": "1D Convolution", "aliases": [], "description": "1D filter", "source_locators": []}],
    )
    assert len(unresolved) == 1
    assert "2D Convolution" not in name_map

    # Auto-VERSUS edges connect co-occurring contrasting siblings
    versus_pairs = {
        tuple(sorted([e["source"], e["target"]]))
        for e in final_edges
        if e.get("relation") == "VERSUS"
    }
    assert ("L1 Regularization", "L2 Regularization") in versus_pairs
    assert ("Gauss-Jordan Elimination", "Gaussian Elimination") in versus_pairs


def test_neo4j_bilingual_node_preserves_canonical_english_id_and_vietnamese_label():
    gdb = Neo4jManager.__new__(Neo4jManager)
    gdb.is_connected = False
    gdb.driver = None

    gdb.save_knowledge_graph(
        nodes=[
            {
                "name": "Stochastic Gradient Descent",
                "canonical_name": "Stochastic Gradient Descent",
                "display_label": "Hạ Gradient Ngẫu Nhiên",
                "aliases": ["SGD"],
                "type": "algorithm",
                "description": "Minibatch gradient optimization",
            },
            {
                "name": "Regularization",
                "aliases": ["Điều chuẩn mô hình"],
                "type": "concept",
                "description": "Prevents overfitting",
            },
        ],
        edges=[{"source": "Regularization", "target": "Stochastic Gradient Descent", "relation": "RELATES_TO"}],
        file_name="ml.pdf",
        chapter_name="Ch2",
        section_title="2.1",
        main_entities=["Stochastic Gradient Descent"],
    )

    vis = gdb.get_global_visual_graph("u1", "ml.pdf")
    by_id = {n["id"]: n for n in vis["nodes"]}
    assert by_id["Stochastic Gradient Descent"]["canonical_name"] == "Stochastic Gradient Descent"
    assert by_id["Stochastic Gradient Descent"]["label"] == "Hạ Gradient Ngẫu Nhiên"
    assert "SGD" in by_id["Stochastic Gradient Descent"]["aliases"]
    # Fallback automatically promotes Vietnamese alias when explicit display_label omitted
    assert by_id["Regularization"]["canonical_name"] == "Regularization"
    assert by_id["Regularization"]["label"] == "Điều chuẩn mô hình"
