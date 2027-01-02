"""Clipped superlevel flag persistence and independent Betti-number checks."""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

import gudhi
import networkx as nx
import numpy as np
from scipy.optimize import linear_sum_assignment

from traffic_thi.graphs import Pair, Road


class Interval(NamedTuple):
    """A superlevel bar with ``birth > death``, clipped to the window ``[a, b]``."""

    dimension: int
    birth: float
    death: float
    essential_at_a: bool


def _validate(scores: Sequence[float], a: float, b: float) -> np.ndarray:
    values = np.asarray(scores, dtype=float)
    if not np.isfinite(values).all():
        raise ValueError("Scores must be finite; omit roads with missing stress")
    if not (np.isfinite([a, b]).all() and a < b):
        raise ValueError("Clipping window requires finite a < b")
    return values


def flag_persistence(
    scores: Sequence[float], pairs: Sequence[Pair], *, a: float, b: float, field: int = 2
) -> list[Interval]:
    """Return positive-length H0/H1 bars of the descending vertex filtration.

    A road is active at threshold ``t`` when its score is at least ``t``; equal scores enter
    together. An edge or triangle enters with its lowest-scoring road. Roads below ``a``
    never enter. Classes alive at ``a`` die there and are marked ``essential_at_a``.
    """
    values = _validate(scores, a, b)
    active = np.flatnonzero(values >= a)
    if not len(active):
        return []
    keep = set(active.tolist())
    tree = gudhi.SimplexTree()
    for i in active:
        tree.insert([int(i)], filtration=-values[i])
    for i, j in pairs:
        if i in keep and j in keep:
            tree.insert([i, j], filtration=-min(values[i], values[j]))
    tree.expansion(2)
    # persistence_dim_max is required: a complex without triangles would lose its H1 bars.
    bars = tree.persistence(
        homology_coeff_field=field, min_persistence=0, persistence_dim_max=True
    )
    result = []
    for dimension, (start, end) in bars:
        birth, essential = min(-start, b), bool(np.isinf(end))
        death = a if essential else min(-end, b)
        if dimension <= 1 and birth > death:
            result.append(Interval(dimension, float(birth), float(death), essential))
    return sorted(result, key=lambda x: (x.dimension, -x.birth, x.death, x.essential_at_a))


def total_persistence(intervals: Sequence[Interval], dimension: int) -> float:
    """Sum clipped bar lengths in one homology dimension."""
    return float(sum(i.birth - i.death for i in intervals if i.dimension == dimension))


def gf2_rank(rows: Sequence[int]) -> int:
    """Return the GF(2) rank of integer bitset rows."""
    pivots: dict[int, int] = {}
    for row in rows:
        while row:
            lead = row.bit_length()
            if lead not in pivots:
                pivots[lead] = row
                break
            row ^= pivots[lead]
    return len(pivots)


def graph_betti(graph: nx.Graph) -> dict[str, int]:
    """Count components, raw cycle rank, triangles, and flag-complex H1 rank over GF(2)."""
    order = {node: i for i, node in enumerate(graph)}
    edges = {frozenset(e): i for i, e in enumerate(graph.edges)}
    triangles = [
        (1 << edges[frozenset((u, v))]) | (1 << edges[frozenset((u, w))])
        | (1 << edges[frozenset((v, w))])
        for u, v in graph.edges
        for w in set(graph[u]) & set(graph[v])
        if order[w] > max(order[u], order[v])
    ]
    components = nx.number_connected_components(graph)
    cycle_rank = graph.number_of_edges() - graph.number_of_nodes() + components
    return {
        "components": components,
        "cycle_rank": cycle_rank,
        "triangles": len(triangles),
        "betti1": cycle_rank - gf2_rank(triangles),
    }


def interaction_graph(active: Sequence[int], pairs: Sequence[Pair]) -> nx.Graph:
    """Return the interaction graph induced on active road indices."""
    keep = set(active)
    graph = nx.Graph()
    graph.add_nodes_from(active)
    graph.add_edges_from((i, j) for i, j in pairs if i in keep and j in keep)
    return graph


def physical_graph(roads: Sequence[Road]) -> nx.Graph:
    """Collapse directed, reverse and parallel roads to a simple undirected street graph.

    The flag complex of the shared-intersection graph has the H0/H1 of this graph with its
    triangles filled, which gives a check that never builds the interaction graph.
    """
    if any(u == v for u, v, _ in roads):
        raise ValueError("Self-loops must be removed before the physical check")
    return nx.Graph([(u, v) for u, v, _ in roads])


def threshold_total_persistence(
    scores: Sequence[float],
    a: float,
    b: float,
    *,
    pairs: Sequence[Pair] | None = None,
    roads: Sequence[Road] | None = None,
) -> tuple[float, float]:
    """Integrate Betti numbers over thresholds, independently of the PH reduction.

    Supply ``roads`` for the physical-street check of the shared-intersection projection,
    or ``pairs`` for a direct GF(2) rank calculation on any interaction graph.
    """
    if (pairs is None) == (roads is None):
        raise ValueError("Supply exactly one of pairs or roads")
    values = _validate(scores, a, b)
    levels = sorted({min(float(s), b) for s in values if s >= a}, reverse=True)
    if not levels:
        return 0.0, 0.0
    tp0 = tp1 = 0.0
    for upper, lower in zip(levels, [*levels[1:], a], strict=True):
        active = np.flatnonzero(values >= upper).tolist()
        graph = (
            physical_graph([roads[i] for i in active])
            if roads is not None
            else interaction_graph(active, pairs)
        )
        betti = graph_betti(graph)
        tp0 += betti["components"] * (upper - lower)
        tp1 += betti["betti1"] * (upper - lower)
    return tp0, tp1


def wasserstein1_linf(left: Sequence[Interval], right: Sequence[Interval], dimension: int) -> float:
    """Exact order-one diagram distance with L-infinity point cost and free diagonal."""
    x = [(i.birth, i.death) for i in left if i.dimension == dimension]
    y = [(i.birth, i.death) for i in right if i.dimension == dimension]
    n, m = len(x), len(y)
    if n + m == 0:
        return 0.0
    cost = np.zeros((n + m, n + m))
    for i, p in enumerate(x):
        cost[i, :m] = [max(abs(p[0] - q[0]), abs(p[1] - q[1])) for q in y]
        cost[i, m:] = (p[0] - p[1]) / 2
    for j, q in enumerate(y):
        cost[n:, j] = (q[0] - q[1]) / 2
    return float(cost[linear_sum_assignment(cost)].sum())
