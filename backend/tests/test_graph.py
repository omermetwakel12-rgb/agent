import math
from pathlib import Path

import pytest

from jarvis.core.graph import PHI, CycleError, Graph, decay

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"


def build_diamond() -> Graph:
    graph = Graph("test")
    for node in ("a", "b", "c", "d"):
        graph.add_node(node, kind="module")
    graph.add_edge("a", "b", 1.0, "imports")
    graph.add_edge("a", "c", 1.0, "imports")
    graph.add_edge("b", "d", 1.0, "imports")
    graph.add_edge("c", "d", 0.5, "imports")
    return graph


def test_phi_constant_matches_golden_ratio():
    assert abs(PHI - (1 + math.sqrt(5)) / 2) < 1e-12
    assert abs(decay(1.0, 1) - 0.6180339887) < 1e-9
    assert abs(decay(1.0, 2) - 0.3819660112) < 1e-9
    assert decay(2.0, 0) == 2.0


def test_decay_rejects_negative_hops():
    with pytest.raises(ValueError):
        decay(1.0, -1)


def test_add_node_merges_metadata_without_losing_weight():
    graph = Graph()
    graph.add_node("x", kind="module", weight=0.5, meta={"path": "a.py"})
    graph.add_node("x", kind="module", weight=0.9, meta={"sha": "abc"})
    node = graph.node("x")
    assert node.weight == 0.9
    assert node.meta == {"path": "a.py", "sha": "abc"}


def test_topological_order_puts_dependencies_first():
    graph = build_diamond()
    order = graph.topological_order()
    assert order.index("a") < order.index("b") < order.index("d")
    assert order.index("c") < order.index("d")
    assert len(order) == 4


def test_layers_group_parallel_work():
    layers = build_diamond().layers()
    assert layers[0] == ["a"]
    assert layers[-1] == ["d"]
    assert sorted(layers[1]) == ["b", "c"]


def test_cycle_detection_reports_the_path():
    graph = Graph()
    graph.add_edge("a", "b", 1.0, "imports")
    graph.add_edge("b", "c", 1.0, "imports")
    graph.add_edge("c", "a", 1.0, "imports")
    assert not graph.is_acyclic()
    cycles = graph.find_cycles()
    assert cycles and cycles[0][0] == cycles[0][-1]
    with pytest.raises(CycleError) as err:
        graph.topological_order()
    assert "a" in str(err.value)


def test_dependents_and_dependencies_are_directional():
    graph = build_diamond()
    assert graph.dependencies("a") == ["b", "c"]
    assert graph.dependents("d") == ["b", "c"]


def test_relevance_decays_by_one_phi_step_per_hop():
    graph = build_diamond()
    ranked = dict(graph.relevance("a", max_depth=2))
    assert abs(ranked["b"] - 0.618034) < 1e-5
    assert abs(ranked["c"] - 0.618034) < 1e-5
    assert ranked["d"] < ranked["b"]


def test_relevance_respects_depth_limit():
    ranked = dict(build_diamond().relevance("a", max_depth=1))
    assert set(ranked) == {"b", "c"}


def test_relevance_is_deterministic():
    assert build_diamond().relevance("a") == build_diamond().relevance("a")


def test_heavier_edge_wins_at_equal_depth():
    graph = Graph()
    graph.add_node("a")
    graph.add_node("heavy")
    graph.add_node("light")
    graph.add_edge("a", "heavy", 1.0)
    graph.add_edge("a", "light", 0.4)
    ranked = graph.relevance("a")
    assert ranked[0][0] == "heavy"


def test_route_prefers_a_connected_path():
    graph = build_diamond()
    assert graph.route("a", "d") == ["a", "b", "d"]
    graph.add_node("island")
    assert graph.route("a", "island") is None


def test_unknown_origin_raises():
    with pytest.raises(KeyError):
        build_diamond().relevance("nope")


def test_serialisation_roundtrip_keeps_everything():
    graph = build_diamond()
    clone = Graph.from_json(graph.to_json())
    assert clone.to_dict() == graph.to_dict()
    assert clone.fingerprint() == graph.fingerprint()


def test_fingerprint_changes_when_an_edge_appears():
    graph = build_diamond()
    before = graph.fingerprint()
    graph.add_edge("b", "c", 0.3, "calls")
    assert graph.fingerprint() != before


def test_merge_adds_missing_parts_only():
    left = Graph()
    left.add_edge("a", "b", 1.0, "imports")
    right = Graph()
    right.add_edge("a", "b", 1.0, "imports")
    right.add_edge("b", "c", 1.0, "imports")
    report = left.merge(right)
    assert report == {"nodes": 1, "edges": 1}
    assert left.has_edge("b", "c")


def test_remove_node_cleans_both_directions():
    graph = build_diamond()
    assert graph.remove_node("b")
    assert not graph.has_node("b")
    assert graph.dependencies("a") == ["c"]


def test_stats_describe_the_graph():
    stats = build_diamond().stats()
    assert stats["nodes"] == 4
    assert stats["edges"] == 4
    assert stats["acyclic"] is True
    assert stats["edge_kinds"] == {"imports": 4}


@pytest.mark.skipif(not BACKEND.exists(), reason="backend tree not present")
def test_index_codebase_maps_modules_functions_and_imports():
    graph = Graph("code")
    report = graph.index_codebase(str(BACKEND), include_tests=False)
    assert report["files_scanned"] > 20
    assert report["errors"] == []
    assert graph.has_node("mod:jarvis.core.graph")
    assert graph.has_node("cls:jarvis.core.graph.Graph")
    assert graph.has_node("fn:jarvis.core.graph.decay")
    assert graph.has_node("fn:jarvis.core.graph.Graph.add_node")
    assert graph.has_edge("mod:jarvis.core.graph", "ext:json")
    assert graph.has_edge("mod:jarvis.storage.persistent_memory", "mod:jarvis.core.graph")
    kinds = report["node_kinds"]
    assert kinds["module"] > 10 and kinds["class"] > 5


@pytest.mark.skipif(not BACKEND.exists(), reason="backend tree not present")
def test_indexed_code_graph_is_traversable():
    graph = Graph("code")
    graph.index_codebase(str(BACKEND), include_tests=False)
    ranked = graph.relevance("mod:jarvis.core.graph", max_depth=2, limit=10)
    assert ranked
    assert all(node_id for node_id, _ in ranked)
    assert any("jarvis." in node_id for node_id, _ in ranked)


def test_index_codebase_skips_syntax_errors(tmp_path):
    (tmp_path / "good.py").write_text("def ok():\n    return 1\n")
    (tmp_path / "bad.py").write_text("def broken(:\n")
    graph = Graph()
    report = graph.index_codebase(str(tmp_path))
    assert report["files_scanned"] == 1
    assert report["errors"] and "bad.py" in report["errors"][0]["path"]
    assert graph.has_node("fn:good.ok")
