"""Connected sampling design: street circuits, H1 provenance and missing-link tests (issue #10).

A *street* is the unordered node pair of one or more directed roads ``(u, v, key)``. Streets are
used to find circuits; every output and every topology calculation uses the directed roads.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from itertools import combinations, pairwise

import networkx as nx
import numpy as np

from traffic_thi.graphs import (
    Pair,
    Road,
    directed_movements,
    interaction_pairs,
    shared_intersection_pairs,
)
from traffic_thi.tda import gf2_rank, graph_betti, interaction_graph

Street = frozenset


def circuit_streets(nodes: Sequence[int]) -> list[Street]:
    """Return the streets of a closed node sequence, in travel order."""
    return [Street(p) for p in zip(nodes, [*nodes[1:], nodes[0]], strict=True)]


def eligible_streets(
    graph: nx.MultiDiGraph,
    *,
    highway: Iterable[str],
    access: Iterable[str | None],
    min_length_m: float,
) -> tuple[nx.Graph, dict[str, int]]:
    """Keep streets whose directed roads all qualify; count dropped streets by first reason."""
    classes, allowed = set(highway), set(access)
    grouped: dict[Street, list[Road]] = {}
    for road in sorted(graph.edges(keys=True)):
        grouped.setdefault(Street(road[:2]), []).append(road)
    streets, dropped = nx.Graph(), Counter()
    for street, roads in grouped.items():
        data = [graph.edges[r] for r in roads]
        checks = {
            "self_loop": len(street) == 1,
            "highway_class": any(d["highway"] not in classes for d in data),
            "access_restricted": any(d["access"] not in allowed for d in data),
            "roundabout": any(d["junction"] is not None for d in data),
            "parallel_roads": len({r[:2] for r in roads}) < len(roads),
            "too_short": any(float(d["length"]) < min_length_m for d in data),
        }
        reason = next((k for k, failed in checks.items() if failed), None)
        if reason:
            dropped[reason] += 1
        else:
            streets.add_edge(*sorted(street), roads=tuple(roads),
                             length=float(data[0]["length"]))
    return streets, dict(dropped)


def three_route_candidates(
    streets: nx.Graph, *, min_circuit_streets: int, max_circuit_streets: int, max_streets: int
) -> list[dict[str, object]]:
    """Enumerate pairs of chordless circuits that share exactly one path.

    Their union has two degree-three nodes (entry and exit) joined by three internally
    disjoint routes, so losing any one street leaves one circuit.
    """
    core = nx.k_core(streets, 2)
    circuits = [
        (c, frozenset(circuit_streets(c)))
        for c in nx.chordless_cycles(core, length_bound=max_circuit_streets)
        if len(c) >= min_circuit_streets
    ]
    found: dict[frozenset, dict[str, object]] = {}
    for (_, left), (_, right) in combinations(circuits, 2):
        union = left | right
        if not left & right or len(union) > max_streets or union in found:
            continue
        local = nx.Graph([tuple(s) for s in union])
        ends = sorted(n for n, d in local.degree if d == 3)
        if len(union) - len(local) != 1 or len(ends) != 2 or not nx.is_connected(local):
            continue
        routes = sorted(nx.all_simple_paths(local, *ends))
        found[union] = {"streets": union, "entry": ends[0], "exit": ends[1], "routes": routes}
    return sorted(found.values(), key=lambda c: sorted(map(sorted, c["streets"])))


def polygon_area_perimeter(points: np.ndarray) -> tuple[float, float]:
    """Return shoelace area and perimeter of a closed polygon given in metres."""
    following = np.roll(points, -1, axis=0)
    area = abs(np.sum(points[:, 0] * following[:, 1] - following[:, 0] * points[:, 1])) / 2
    return float(area), float(np.linalg.norm(following - points, axis=1).sum())


def street_circuits(streets: nx.Graph) -> list[list[int]]:
    """Return every simple circuit as a node sequence starting at its smallest node."""
    circuits = []
    for nodes in nx.simple_cycles(streets):
        start = nodes.index(min(nodes))
        nodes = nodes[start:] + nodes[:start]
        circuits.append(nodes if nodes[1] < nodes[-1] else [nodes[0], *nodes[:0:-1]])
    return sorted(circuits, key=lambda c: (len(c), c))


def block_circuits(
    circuits: Sequence[Sequence[int]], positions: Mapping[int, np.ndarray]
) -> list[list[int]]:
    """Return the smallest-area independent circuits: the street blocks of the list."""
    def area(nodes: Sequence[int]) -> float:
        return polygon_area_perimeter(np.array([positions[n] for n in nodes]))[0]

    index = {s: i for i, s in enumerate(sorted({s for c in circuits for s in circuit_streets(c)},
                                               key=sorted))}
    rows: list[int] = []
    blocks = []
    for nodes in sorted(circuits, key=lambda c: (area(c), list(c))):
        bits = sum(1 << index[s] for s in circuit_streets(nodes))
        if gf2_rank([*rows, bits]) > len(rows):
            rows.append(bits)
            blocks.append(list(nodes))
    return blocks


def directed_strand(roads: Iterable[Road], nodes: Sequence[int]) -> list[Road] | None:
    """Return directed roads following ``nodes`` as a closed loop, or None if one is missing."""
    lookup = {r[:2]: r for r in sorted(roads, reverse=True)}
    strand = [lookup.get(p) for p in zip(nodes, [*nodes[1:], nodes[0]], strict=True)]
    return None if None in strand else strand


def parse_line(wkt: str) -> np.ndarray:
    """Parse a WKT LINESTRING into an array of lon/lat rows."""
    body = re.fullmatch(r"\s*LINESTRING\s*\((.*)\)\s*", wkt)
    if body is None:
        raise ValueError(f"Unsupported geometry: {wkt[:40]}")
    return np.array([[float(x) for x in p.split()] for p in body[1].split(",")])


def unconnected_crossings(
    lines: Mapping[Road, np.ndarray], targets: Iterable[Road]
) -> dict[Road, list[Road]]:
    """Find roads whose interiors cross a target road without sharing an OSM node with it.

    Such a crossing is grade separated or a mapping error; either way no turn exists there.
    """
    roads = list(lines)
    start = np.concatenate([lines[r][:-1] for r in roads])
    end = np.concatenate([lines[r][1:] for r in roads])
    owner = np.repeat(np.arange(len(roads)), [len(lines[r]) - 1 for r in roads])
    low, high = np.minimum(start, end), np.maximum(start, end)

    def side(p: np.ndarray, q: np.ndarray, r: np.ndarray) -> np.ndarray:
        return (q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1]) - (
            q[..., 1] - p[..., 1]
        ) * (r[..., 0] - p[..., 0])

    result = {}
    for road in targets:
        hits: set[Road] = set()
        west, south = lines[road].min(axis=0)
        east, north = lines[road].max(axis=0)
        near = np.flatnonzero((low[:, 0] <= east) & (high[:, 0] >= west)
                              & (low[:, 1] <= north) & (high[:, 1] >= south))
        for p, q in pairwise(lines[road]):
            a, b = start[near], end[near]
            proper = (side(p, q, a) * side(p, q, b) < 0) & (side(a, b, p) * side(a, b, q) < 0)
            hits |= {roads[i] for i in owner[near[proper]]}
        result[road] = sorted(r for r in hits if not set(r[:2]) & set(road[:2]))
    return result


def _cycle_bits(graph: nx.Graph, index: Mapping[Pair, int]) -> list[int]:
    """Return fundamental cycles as bitsets over ``index``."""
    rows = []
    for cycle in nx.cycle_basis(graph):
        rows.append(sum(1 << index[tuple(sorted(p))]
                        for p in zip(cycle, [*cycle[1:], cycle[0]], strict=True)))
    return rows


def _triangle_bits(graph: nx.Graph, index: Mapping[Pair, int]) -> list[int]:
    return [
        sum(1 << index[tuple(sorted(p))] for p in ((u, v), (u, w), (v, w)))
        for u, v in (sorted(e) for e in graph.edges)
        for w in set(graph[u]) & set(graph[v])
        if w > v
    ]


def decompose_h1(roads: Sequence[Road], projection: str) -> dict[str, int]:
    """Split H1 of an all-active road list by what supports it, over GF(2).

    The movement graph is a subgraph of the shared-intersection graph on the same roads, so its
    flag complex includes into the shared one. ``physical`` is the rank of the induced H1 map:
    classes that survive as street circuits. ``junction_local`` is the dimension spanned by
    cycles through a single junction. ``connector`` is the rest: loops that leave a junction
    and return along the same streets in the other direction. The three add up to ``betti1``.
    """
    shared = interaction_graph(range(len(roads)), shared_intersection_pairs(roads))
    graph = interaction_graph(range(len(roads)), interaction_pairs(roads, projection))
    index = {tuple(sorted(e)): i for i, e in enumerate(sorted(map(sorted, shared.edges)))}
    betti = graph_betti(graph)
    filled = _triangle_bits(graph, index)
    filled_shared = _triangle_bits(shared, index)
    physical = gf2_rank(filled_shared + _cycle_bits(graph, index)) - gf2_rank(filled_shared)
    local_rows: list[int] = []
    if projection == "directed_movement":
        at_node: dict[int, list[Pair]] = {}
        for i, j in directed_movements(roads):
            at_node.setdefault(roads[i][1], []).append((i, j))
        for pairs in at_node.values():
            local_rows += _cycle_bits(nx.Graph(pairs), index)
    local = gf2_rank(filled + local_rows) - gf2_rank(filled)
    return betti | {
        "adjacencies": graph.number_of_edges(),
        "junction_local": local,
        "physical": physical,
        "connector": betti["betti1"] - local - physical,
    }


def passes_topology_gate(
    h1: Mapping[str, Mapping[str, int]],
    *,
    qualifying_projection: str,
    min_street_circuit_rank: int,
) -> bool:
    """Require street-circuit rank in the qualifying projection only.

    ``h1`` maps projection names to :func:`decompose_h1` results. Other projections are
    diagnostics and never affect eligibility.
    """
    return h1[qualifying_projection]["physical"] >= min_street_circuit_rank


def select_corridors(
    shortlist: Sequence[Mapping[str, object]],
) -> tuple[Mapping[str, object] | None, Mapping[str, object] | None]:
    """Return the recommended corridor and a fallback from another area.

    Only items whose every gate in ``checks`` passed are considered. Preference: highest chance
    of one full circuit in the qualifying projection, then fewer roads, then ID.
    """
    ranked = sorted(
        (x for x in shortlist if all(x["checks"].values())),
        key=lambda x: (-x["p_shared"], len(x["roads"]), x["id"]),
    )
    recommended = next(iter(ranked), None)
    fallback = next((x for x in ranked if x["area"] != recommended["area"]), None)
    return recommended, fallback


def circuit_survives(strand: Sequence[Road], roads: Sequence[Road], projection: str) -> bool:
    """Test whether a closed chain of roads is a nonzero street-circuit class.

    Consecutive roads must be present and adjacent in ``projection``, and the chain must not
    bound filled triangles in the shared-intersection complex.
    """
    position = {r: i for i, r in enumerate(roads)}
    if any(r not in position for r in strand):
        return False
    allowed = set(interaction_pairs(roads, projection))
    chain = [
        tuple(sorted((position[r], position[s])))
        for r, s in zip(strand, [*strand[1:], strand[0]], strict=True)
    ]
    if not set(chain) <= allowed:
        return False
    shared = interaction_graph(range(len(roads)), shared_intersection_pairs(roads))
    index = {tuple(sorted(e)): i for i, e in enumerate(shared.edges)}
    filled = _triangle_bits(shared, index)
    bits = sum(1 << index[p] for p in chain)
    return gf2_rank([*filled, bits]) > gf2_rank(filled)


def probability_any_complete(
    groups: Sequence[frozenset], pass_probability: float, *, redundancy: int = 1
) -> float:
    """Probability that every member of at least one group is usable, by inclusion-exclusion.

    Members fail independently. ``redundancy`` is how many interchangeable roads back a member
    (2 for a two-way street that needs only one measured direction).
    """
    if not 0 <= pass_probability <= 1:
        raise ValueError("pass_probability must lie in [0, 1]")
    p = 1 - (1 - pass_probability) ** redundancy
    return float(sum(
        (-1) ** (size + 1) * p ** len(frozenset().union(*chosen))
        for size in range(1, len(groups) + 1)
        for chosen in combinations(groups, size)
    ))


def turn_angle(incoming: np.ndarray, outgoing: np.ndarray) -> float:
    """Signed heading change in degrees at a junction (left positive), from metric polylines."""
    a, b = incoming[-1] - incoming[-2], outgoing[1] - outgoing[0]
    return float(np.degrees(np.arctan2(a[0] * b[1] - a[1] * b[0], a @ b)))
