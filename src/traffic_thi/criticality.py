"""Persistence-based road-segment perturbation criticality and its analytic control."""

from __future__ import annotations

from collections.abc import Hashable

import networkx as nx


def widest_path_delta_tp1(
    graph: nx.Graph, edge: tuple[Hashable, Hashable], *, a: float, b: float
) -> float:
    """Return ``max(0, min(b, s_e, r_e) - a)`` for deletion of one physical road.

    ``r_e`` is the best bottleneck score over alternative paths between the ends of ``edge``.
    Valid only for simple undirected triangle-free graphs under shared-intersection adjacency;
    other graphs are rejected. Edge scores are read from the ``score`` attribute.
    """
    if graph.is_directed() or graph.is_multigraph() or nx.number_of_selfloops(graph):
        raise ValueError("The widest-path identity requires a simple undirected graph")
    if any(nx.triangles(graph).values()):
        raise ValueError("The widest-path identity requires a triangle-free graph")
    u, v = edge
    remaining = graph.copy()
    remaining.remove_edge(u, v)
    if not nx.has_path(remaining, u, v):
        return 0.0
    tree = nx.maximum_spanning_tree(remaining, weight="score")
    path = nx.shortest_path(tree, u, v)
    widest = min(tree.edges[e]["score"] for e in nx.utils.pairwise(path))
    return max(0.0, min(b, graph.edges[u, v]["score"], widest) - a)
