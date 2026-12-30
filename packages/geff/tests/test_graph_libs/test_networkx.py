from __future__ import annotations

from typing import TYPE_CHECKING, Any

import networkx as nx
import numpy as np
import pytest
import zarr

from geff import read, write
from geff._graph_libs._networkx import NxBackend, _build_property_dicts
from geff_spec.utils import create_or_update_metadata

if TYPE_CHECKING:
    from geff._typing import PropDictNpArray


@pytest.mark.parametrize("directed", [True, False])
def test_construct_missing_node_and_edge_props(directed: bool) -> None:
    """Verify sparse, dense, all-missing, none-missing, multi-dim, and string props."""
    metadata = create_or_update_metadata(metadata=None, is_directed=directed)
    node_ids = np.array([10, 20, 30, 40], dtype=np.uint16)
    edge_ids = np.array([[10, 20], [20, 30], [30, 40]], dtype=np.uint16)

    node_props: dict[str, PropDictNpArray] = {
        "dense_int": {"values": np.array([1, 2, 3, 4], dtype=np.int32), "missing": None},
        "partial_float": {
            "values": np.array([1.5, 2.5, 3.5, 4.5], dtype=np.float64),
            "missing": np.array([False, True, False, True], dtype=np.bool_),
        },
        "all_missing": {
            "values": np.array([9, 9, 9, 9], dtype=np.int64),
            "missing": np.array([True, True, True, True], dtype=np.bool_),
        },
        "none_missing": {
            "values": np.array(["a", "bb", "ccc", "dddd"], dtype="<U4"),
            "missing": np.array([False, False, False, False], dtype=np.bool_),
        },
        "vec2d": {
            "values": np.array([[0.0, 1.0], [2.0, 3.0], [4.0, 5.0], [6.0, 7.0]], dtype=np.float32),
            "missing": np.array([True, False, True, False], dtype=np.bool_),
        },
    }
    edge_props: dict[str, PropDictNpArray] = {
        "dense_weight": {"values": np.array([0.1, 0.2, 0.3], dtype=np.float64), "missing": None},
        "sparse_label": {
            "values": np.array(["e0", "e1", "e2"], dtype="<U2"),
            "missing": np.array([False, True, False], dtype=np.bool_),
        },
        "all_missing_edge": {
            "values": np.array([1, 2, 3], dtype=np.uint8),
            "missing": np.array([True, True, True], dtype=np.bool_),
        },
        "edge_vec": {
            "values": np.array([[1, 2], [3, 4], [5, 6]], dtype=np.int16),
            "missing": np.array([True, False, False], dtype=np.bool_),
        },
    }

    graph = NxBackend.construct(metadata, node_ids, edge_ids, node_props, edge_props)

    assert isinstance(graph, nx.DiGraph if directed else nx.Graph)
    assert list(graph.nodes) == [10, 20, 30, 40]
    assert all(type(n) is int for n in graph.nodes)

    # Dense and none-missing node props
    for nid, expected_int, expected_str in zip(
        [10, 20, 30, 40], [1, 2, 3, 4], ["a", "bb", "ccc", "dddd"], strict=True
    ):
        assert graph.nodes[nid]["dense_int"] == expected_int
        assert type(graph.nodes[nid]["dense_int"]) is int
        assert graph.nodes[nid]["none_missing"] == expected_str
        assert type(graph.nodes[nid]["none_missing"]) is str
        assert "all_missing" not in graph.nodes[nid]

    # Partial float & 2D vector node props
    assert graph.nodes[10]["partial_float"] == 1.5
    assert type(graph.nodes[10]["partial_float"]) is float
    assert "partial_float" not in graph.nodes[20]
    assert graph.nodes[30]["partial_float"] == 3.5
    assert "partial_float" not in graph.nodes[40]

    assert "vec2d" not in graph.nodes[10]
    assert graph.nodes[20]["vec2d"] == [2.0, 3.0]
    assert type(graph.nodes[20]["vec2d"]) is list
    assert "vec2d" not in graph.nodes[30]
    assert graph.nodes[40]["vec2d"] == [6.0, 7.0]

    # Edge props
    assert graph.edges[10, 20]["dense_weight"] == pytest.approx(0.1)
    assert graph.edges[10, 20]["sparse_label"] == "e0"
    assert "edge_vec" not in graph.edges[10, 20]
    assert "all_missing_edge" not in graph.edges[10, 20]

    assert graph.edges[20, 30]["dense_weight"] == pytest.approx(0.2)
    assert "sparse_label" not in graph.edges[20, 30]
    assert graph.edges[20, 30]["edge_vec"] == [3, 4]
    assert type(graph.edges[20, 30]["edge_vec"]) is list

    assert graph.edges[30, 40]["dense_weight"] == pytest.approx(0.3)
    assert graph.edges[30, 40]["sparse_label"] == "e2"
    assert graph.edges[30, 40]["edge_vec"] == [5, 6]

    # Verify NxGraphAdapter reflects present vs missing properties
    adapter = NxBackend.graph_adapter(graph)
    assert adapter.get_node_ids() == [10, 20, 30, 40]
    assert adapter.get_edge_ids() == [(10, 20), (20, 30), (30, 40)]
    assert adapter.has_node_prop("partial_float", 10, metadata)
    assert adapter.get_node_prop("partial_float", 10, metadata) == 1.5
    assert not adapter.has_node_prop("partial_float", 20, metadata)
    assert adapter.has_edge_prop("sparse_label", (10, 20), metadata)
    assert adapter.get_edge_prop("sparse_label", (10, 20), metadata) == "e0"
    assert not adapter.has_edge_prop("sparse_label", (20, 30), metadata)


def test_construct_varlength_props_with_missing() -> None:
    """Variable-length (object dtype) props keep numpy arrays and honor missing masks."""
    metadata = create_or_update_metadata(metadata=None, is_directed=True)
    node_ids = np.array([0, 1, 2], dtype=np.int64)
    edge_ids = np.array([[0, 1], [1, 2]], dtype=np.int64)

    jagged = np.empty(3, dtype=np.object_)
    jagged[0] = np.array([1, 2], dtype=np.int32)
    jagged[1] = np.array([3, 4, 5], dtype=np.int32)
    jagged[2] = np.array([], dtype=np.int32)

    # Uniform-shape object array produces a multi-dimensional object ndarray
    uniform = np.array([np.ones((2, 2), dtype=np.uint8) * i for i in range(3)], dtype=np.object_)

    edge_vlen = np.empty(2, dtype=np.object_)
    edge_vlen[0] = np.array([10.0, 20.0], dtype=np.float64)
    edge_vlen[1] = np.array([30.0], dtype=np.float64)

    node_props: dict[str, PropDictNpArray] = {
        "jagged": {"values": jagged, "missing": np.array([False, True, False], dtype=np.bool_)},
        "uniform": {"values": uniform, "missing": np.array([True, False, True], dtype=np.bool_)},
        "all_missing_vlen": {
            "values": jagged,
            "missing": np.array([True, True, True], dtype=np.bool_),
        },
    }
    edge_props: dict[str, PropDictNpArray] = {
        "edge_vlen": {"values": edge_vlen, "missing": None},
    }

    graph = NxBackend.construct(metadata, node_ids, edge_ids, node_props, edge_props)

    assert isinstance(graph.nodes[0]["jagged"], np.ndarray)
    np.testing.assert_array_equal(graph.nodes[0]["jagged"], np.array([1, 2], dtype=np.int32))
    assert "jagged" not in graph.nodes[1]
    assert isinstance(graph.nodes[2]["jagged"], np.ndarray)
    np.testing.assert_array_equal(graph.nodes[2]["jagged"], np.array([], dtype=np.int32))

    assert "uniform" not in graph.nodes[0]
    assert isinstance(graph.nodes[1]["uniform"], np.ndarray)
    np.testing.assert_array_equal(graph.nodes[1]["uniform"], np.ones((2, 2), dtype=np.uint8))
    assert "uniform" not in graph.nodes[2]

    for nid in (0, 1, 2):
        assert "all_missing_vlen" not in graph.nodes[nid]

    assert isinstance(graph.edges[0, 1]["edge_vlen"], np.ndarray)
    np.testing.assert_array_equal(graph.edges[0, 1]["edge_vlen"], np.array([10.0, 20.0]))
    assert isinstance(graph.edges[1, 2]["edge_vlen"], np.ndarray)
    np.testing.assert_array_equal(graph.edges[1, 2]["edge_vlen"], np.array([30.0]))


def test_construct_empty_and_no_props() -> None:
    """Handle empty graphs, nodes without edges, and graphs without property dicts."""
    metadata = create_or_update_metadata(metadata=None, is_directed=True)

    # Completely empty graph
    empty = NxBackend.construct(
        metadata,
        node_ids=np.empty((0,), dtype=np.int64),
        edge_ids=np.empty((0, 2), dtype=np.int64),
        node_props={},
        edge_props={},
    )
    assert empty.number_of_nodes() == 0
    assert empty.number_of_edges() == 0
    assert _build_property_dicts(0, {}) == []

    # Nodes and edges with no properties
    no_props = NxBackend.construct(
        metadata,
        node_ids=np.array([1, 2], dtype=np.int64),
        edge_ids=np.array([[1, 2]], dtype=np.int64),
        node_props={},
        edge_props={},
    )
    assert list(no_props.nodes(data=True)) == [(1, {}), (2, {})]
    assert list(no_props.edges(data=True)) == [(1, 2, {})]


def test_write_read_roundtrip_sparse_props() -> None:
    """Round-trip sparse node and edge attributes through Zarr with backend='networkx'."""
    original: nx.DiGraph[Any] = nx.DiGraph()
    original.add_node(0, x=0.0, y=1.0, t=0, tag="start")
    original.add_node(1, x=1.0, y=2.0, t=1)
    original.add_node(2, x=2.0, y=3.0, t=2, tag="end")
    original.add_edge(0, 1, score=0.75)
    original.add_edge(1, 2)

    store = zarr.storage.MemoryStore()
    write(original, store, axis_names=["x", "y", "t"])

    loaded, _metadata = read(store, backend="networkx")
    assert dict(loaded.nodes(data=True)) == dict(original.nodes(data=True))
    assert list(loaded.edges(data=True)) == list(original.edges(data=True))


def test_construct_matches_rustworkx_on_sparse_props() -> None:
    """NxBackend.construct produces the same node/edge attributes as RxBackend.construct."""
    pytest.importorskip("rustworkx")
    from geff._graph_libs._rustworkx import RxBackend

    metadata = create_or_update_metadata(metadata=None, is_directed=True)
    node_ids = np.array([100, 200, 300, 400], dtype=np.int64)
    edge_ids = np.array([[100, 200], [200, 300], [300, 400]], dtype=np.int64)
    node_props: dict[str, PropDictNpArray] = {
        "x": {"values": np.array([0.1, 0.2, 0.3, 0.4]), "missing": None},
        "sparse": {
            "values": np.array([10, 20, 30, 40], dtype=np.int64),
            "missing": np.array([True, False, True, False], dtype=np.bool_),
        },
    }
    edge_props: dict[str, PropDictNpArray] = {
        "w": {
            "values": np.array([1.0, 2.0, 3.0]),
            "missing": np.array([False, True, False], dtype=np.bool_),
        },
    }

    nx_graph = NxBackend.construct(metadata, node_ids, edge_ids, node_props, edge_props)
    rx_graph = RxBackend.construct(metadata, node_ids, edge_ids, node_props, edge_props)

    to_rx = rx_graph.attrs["to_rx_id_map"]
    for nid in node_ids.tolist():
        assert nx_graph.nodes[nid] == rx_graph[to_rx[nid]]
    for src, dst in edge_ids.tolist():
        assert nx_graph.edges[src, dst] == rx_graph.get_edge_data(to_rx[src], to_rx[dst])
