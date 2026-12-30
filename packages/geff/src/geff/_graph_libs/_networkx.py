from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

import networkx as nx
import numpy as np

from geff.core_io import write_dicts
from geff_spec.utils import create_or_update_metadata, update_metadata_axes

from ._backend_protocol import Backend
from ._graph_adapter import GraphAdapter

if TYPE_CHECKING:
    from collections.abc import Sequence

    from numpy.typing import NDArray
    from zarr.storage import StoreLike

    from geff._typing import PropDictNpArray
    from geff_spec import AxisType, GeffMetadata

import logging

logger = logging.getLogger(__name__)


def _build_property_dicts(
    n_items: int,
    props: dict[str, PropDictNpArray],
) -> list[dict[str, Any]]:
    """Build per-node or per-edge attribute dictionaries from GEFF property arrays.

    Filters missing values and converts non-varlength arrays to Python scalars or lists
    in NumPy before populating per-item attribute dictionaries.

    Args:
        n_items (int): Number of nodes or edges.
        props (dict[str, PropDictNpArray]): Mapping of property names to dictionaries
            containing a ``"values"`` array and an optional ``"missing"`` boolean array.

    Returns:
        list[dict[str, Any]]: A list of length ``n_items`` where each dictionary holds
            the non-missing attributes for the corresponding node or edge.
    """
    props_per_item: list[dict[str, Any]] = [{} for _ in range(n_items)]
    if n_items == 0 or not props:
        return props_per_item

    for name, prop_dict in props.items():
        values = prop_dict["values"]
        missing = prop_dict["missing"]
        varlength = np.issubdtype(values.dtype, np.object_)

        if missing is None:
            # If varlength, store numpy arrays on the graph; otherwise convert the
            # full array to native Python scalars or lists in one call.
            python_values: list[Any] = list(values) if varlength else values.tolist()
            for item_props, value in zip(props_per_item, python_values, strict=True):
                item_props[name] = value
        else:
            valid_mask = ~np.asarray(missing, dtype=bool)
            valid_indices = np.flatnonzero(valid_mask)
            if len(valid_indices) == 0:
                continue
            valid_values = values[valid_mask]
            python_values = list(valid_values) if varlength else valid_values.tolist()
            for idx, value in zip(valid_indices.tolist(), python_values, strict=True):
                props_per_item[idx][name] = value

    return props_per_item


# NOTE: see _api_wrapper.py read/write/construct for docs
class NxBackend(Backend):
    @property
    def GRAPH_TYPES(self) -> tuple[type[nx.Graph], type[nx.DiGraph]]:
        return nx.Graph, nx.DiGraph

    @staticmethod
    def construct(
        metadata: GeffMetadata,
        node_ids: NDArray[Any],
        edge_ids: NDArray[Any],
        node_props: dict[str, PropDictNpArray],
        edge_props: dict[str, PropDictNpArray],
    ) -> nx.Graph | nx.DiGraph:
        graph: nx.Graph[Any] = nx.DiGraph() if metadata.directed else nx.Graph()

        if len(node_ids) > 0:
            py_node_ids = node_ids.tolist()
            if node_props:
                props_per_node = _build_property_dicts(len(py_node_ids), node_props)
                graph.add_nodes_from(zip(py_node_ids, props_per_node, strict=True))
            else:
                graph.add_nodes_from(py_node_ids)

        if len(edge_ids) > 0:
            py_edge_ids = edge_ids.tolist()
            if edge_props:
                props_per_edge = _build_property_dicts(len(py_edge_ids), edge_props)
                graph.add_edges_from(
                    (source, target, props)
                    for (source, target), props in zip(py_edge_ids, props_per_edge, strict=True)
                )
            else:
                graph.add_edges_from(py_edge_ids)

        return graph

    @staticmethod
    def write(
        graph: nx.Graph | nx.DiGraph,
        store: StoreLike,
        metadata: GeffMetadata | None = None,
        axis_names: list[str] | None = None,
        axis_units: list[str | None] | None = None,
        axis_types: list[AxisType | None] | None = None,
        axis_scales: list[float | None] | None = None,
        scaled_units: list[str | None] | None = None,
        axis_offset: list[float | None] | None = None,
        zarr_format: Literal[2, 3] = 3,
        structure_validation: bool = True,
        metadata_validation: bool = True,
    ) -> None:
        directed = isinstance(graph, nx.DiGraph)
        metadata = create_or_update_metadata(metadata=metadata, is_directed=directed)
        if axis_names is not None:
            metadata = update_metadata_axes(
                metadata, axis_names, axis_units, axis_types, axis_scales, scaled_units, axis_offset
            )
        node_props = list({k for _, data in graph.nodes(data=True) for k in data})

        edge_data = [((u, v), data) for u, v, data in graph.edges(data=True)]
        edge_props = list({k for _, _, data in graph.edges(data=True) for k in data})
        write_dicts(
            store,
            graph.nodes(data=True),
            edge_data,
            node_props,
            edge_props,
            metadata,
            zarr_format=zarr_format,
            structure_validation=structure_validation,
            metadata_validation=metadata_validation,
        )

    @staticmethod
    def graph_adapter(graph: Any) -> NxGraphAdapter:
        return NxGraphAdapter(graph)


class NxGraphAdapter(GraphAdapter):
    def __init__(self, graph: nx.Graph | nx.DiGraph) -> None:
        self.graph = graph

    def get_node_ids(self) -> Sequence[int]:
        return list(self.graph.nodes)

    def get_edge_ids(self) -> Sequence[tuple[int, int]]:
        return list(self.graph.edges)

    def has_node_prop(self, name: str, node: int, metadata: GeffMetadata) -> bool:
        return name in self.graph.nodes[node]

    def get_node_prop(
        self,
        name: str,
        node: int,
        metadata: GeffMetadata,
    ) -> Any:
        return self.graph.nodes[node][name]

    def has_edge_prop(self, name: str, edge: tuple[int, int], metadata: GeffMetadata) -> bool:
        return name in self.graph.edges[edge]

    def get_edge_prop(
        self,
        name: str,
        edge: tuple[int, int],
        metadata: GeffMetadata,
    ) -> Any:
        return self.graph.edges[edge][name]
