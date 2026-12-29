"""Physical-road and road-segment interaction graph construction.

Interaction graphs have one vertex per directed road ID ``(u, v, key)``. Adjacency is
returned as sorted index pairs into the supplied road sequence, so parallel and reverse
roads always remain distinct vertices.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from itertools import combinations

Road = tuple[int, int, int]
Pair = tuple[int, int]


def _require_unique(roads: Sequence[Road]) -> None:
    if len(set(roads)) != len(roads):
        raise ValueError("Directed road IDs (u, v, key) must be unique")


def shared_intersection_pairs(roads: Sequence[Road]) -> list[Pair]:
    """Join roads sharing an endpoint. Direction is lost: head-to-head roads also join."""
    _require_unique(roads)
    incident: dict[int, set[int]] = defaultdict(set)
    for index, (u, v, _) in enumerate(roads):
        incident[u].add(index)
        incident[v].add(index)
    return sorted({p for group in incident.values() for p in combinations(sorted(group), 2)})


def directed_movements(roads: Sequence[Road], *, allow_uturn: bool = False) -> list[Pair]:
    """Return ordered movements ``(u,v,k) -> (v,w,l)`` implied by endpoint orientation.

    ``allow_uturn=False`` omits every movement returning to its origin (``w == u``), also at
    dead ends. Legal turn restrictions are unknown here and are not represented.
    """
    _require_unique(roads)
    outgoing: dict[int, list[int]] = defaultdict(list)
    for index, (u, _, _) in enumerate(roads):
        outgoing[u].append(index)
    return sorted(
        (i, j)
        for i, (u, v, _) in enumerate(roads)
        for j in outgoing[v]
        if i != j and (allow_uturn or roads[j][1] != u)
    )


def symmetrize(movements: Iterable[Pair]) -> list[Pair]:
    """Weakly symmetrize movements: one undirected pair if either order is present."""
    return sorted({(min(p), max(p)) for p in movements})


def interaction_pairs(roads: Sequence[Road], projection: str) -> list[Pair]:
    """Build undirected adjacency for a named E06 projection."""
    if projection == "shared_intersection":
        return shared_intersection_pairs(roads)
    if projection == "directed_movement":
        return symmetrize(directed_movements(roads, allow_uturn=False))
    raise ValueError(f"Unknown projection: {projection}")
