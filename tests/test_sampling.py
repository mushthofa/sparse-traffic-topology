"""Controls for the connected sampling design (issue #10)."""

from itertools import product
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
import pytest

from traffic_thi.graphs import interaction_pairs
from traffic_thi.sampling import (
    block_circuits,
    circuit_survives,
    decompose_h1,
    directed_strand,
    eligible_streets,
    passes_topology_gate,
    probability_any_complete,
    select_corridors,
    street_circuits,
    three_route_candidates,
    turn_angle,
    unconnected_crossings,
)
from traffic_thi.tda import flag_persistence, graph_betti, physical_graph

ROOT = Path(__file__).resolve().parents[1]
SQUARE = [(1, 2, 0), (2, 3, 0), (3, 4, 0), (4, 1, 0)]
# Two square blocks sharing street 2-5: nodes 1-2-3 over 4-5-6.
LADDER = [(1, 2), (2, 3), (3, 6), (6, 5), (5, 4), (4, 1), (2, 5)]


def two_way(streets):
    return sorted(r for u, v in streets for r in ((u, v, 0), (v, u, 0)))


def split(roads, projection):
    h1 = decompose_h1(roads, projection)
    return tuple(h1[k] for k in ("betti1", "junction_local", "connector", "physical"))


def test_one_way_square_has_one_physical_class_in_both_projections():
    assert split(SQUARE, "shared_intersection") == (1, 0, 0, 1)
    assert split(SQUARE, "directed_movement") == (1, 0, 0, 1)
    for road in SQUARE:
        rest = [r for r in SQUARE if r != road]
        assert split(rest, "shared_intersection")[0] == split(rest, "directed_movement")[0] == 0


def test_junction_star_has_only_junction_local_movement_cycles():
    star = two_way([(0, i) for i in range(1, 5)])
    assert split(star, "directed_movement") == (5, 5, 0, 0)
    assert split(star, "shared_intersection") == (0, 0, 0, 0)


def test_out_and_back_between_junctions_is_not_a_street_block():
    # A tree: two three-leg junctions joined by one street of two parts. No block exists.
    tree = two_way([(1, 2), (1, 3), (1, 9), (9, 4), (4, 5), (4, 6)])
    betti1, local, connector, physical = split(tree, "directed_movement")
    assert (local, physical) == (2, 0)
    assert connector == betti1 - 2 == 1


def test_two_block_ladder_separates_every_source():
    roads = two_way(LADDER)
    assert split(roads, "shared_intersection") == (2, 0, 0, 2)
    assert split(roads, "directed_movement") == (7, 2, 3, 2)
    for projection in ("shared_intersection", "directed_movement"):
        bars = flag_persistence([0.5] * len(roads), interaction_pairs(roads, projection),
                                a=0, b=1)
        assert sum(x.dimension == 1 for x in bars) == split(roads, projection)[0]
    for street in LADDER:
        rest = [r for r in roads if set(r[:2]) != set(street)]
        assert split(rest, "shared_intersection")[3] == 1


def test_triangular_block_is_filled_and_does_not_qualify():
    triangle = [(1, 2, 0), (2, 3, 0), (3, 1, 0)]
    assert split(triangle, "shared_intersection") == (0, 0, 0, 0)
    assert not circuit_survives(triangle, triangle, "directed_movement")


def test_opposing_one_way_roads_keep_shared_but_lose_movement_support():
    opposed = [(1, 2, 0), (3, 2, 0), (3, 4, 0), (4, 1, 0)]
    assert split(opposed, "shared_intersection")[3] == 1
    assert split(opposed, "directed_movement")[3] == 0
    assert directed_strand(opposed, [1, 2, 3, 4]) is None


def _item(name, area, roads, *, p_shared=0.9, **checks):
    h1 = {p: decompose_h1(roads, p) for p in ("shared_intersection", "directed_movement")}
    gate = passes_topology_gate(h1, qualifying_projection="shared_intersection",
                                min_street_circuit_rank=1)
    return {"id": name, "area": area, "roads": roads, "h1": h1, "p_shared": p_shared,
            "checks": {"gate_other": True, "gate_street_circuit": gate} | checks}


def test_zero_movement_rank_does_not_block_an_otherwise_eligible_candidate():
    # Every road runs from nodes 1, 3, 5 to nodes 2, 4, 6, so no movement joins two roads.
    opposed = [(u, v, 0) if u % 2 else (v, u, 0) for u, v in LADDER]
    item = _item("X1", "X", opposed)
    assert item["h1"]["shared_intersection"]["physical"] == 2
    assert item["h1"]["directed_movement"]["physical"] == 0
    assert item["checks"]["gate_street_circuit"]
    assert select_corridors([item]) == (item, None)


def test_topology_gate_and_other_gates_still_reject():
    triangle = _item("T1", "T", [(1, 2, 0), (2, 3, 0), (3, 1, 0)], p_shared=1.0)
    assert not triangle["checks"]["gate_street_circuit"]
    failed = _item("F1", "F", SQUARE, p_shared=1.0, gate_other=False)
    best = _item("G2", "G", two_way(LADDER), p_shared=0.95)
    same_area = _item("G1", "G", SQUARE, p_shared=0.94)
    other_area = _item("H1", "H", SQUARE, p_shared=0.5)
    assert select_corridors([triangle, failed, other_area, same_area, best]) == (best, other_area)
    assert select_corridors([triangle, failed]) == (None, None)


def test_two_way_lists_have_equal_street_circuit_rank_in_both_projections():
    for streets in (LADDER, [(1, 2), (2, 3), (3, 4), (4, 1)]):
        roads = two_way(streets)
        assert split(roads, "shared_intersection")[3] == split(roads, "directed_movement")[3] > 0


def test_committed_routes_match_road_roles():
    listed = pd.read_csv(ROOT / "results/tables/sampling_road_list.csv")
    a1 = listed[listed["candidate"].eq("A1")]
    outbound = {n: {tuple(r) for r in a1.loc[a1["route_role"].eq(f"route_{n}_outbound"),
                                             ["u", "v", "key"]].to_numpy().tolist()}
                for n in (2, 3)}
    assert outbound[3] == {(479720019, 479720022, 0)}
    assert outbound[2] == {(479720019, 479720017, 0), (479720017, 479720015, 0),
                           (479720015, 5867480754, 0), (5867480754, 479720022, 0)}


def test_circuit_survives_needs_every_road_of_the_strand():
    roads = two_way(LADDER)
    strand = directed_strand(roads, [1, 2, 5, 4])
    assert strand == [(1, 2, 0), (2, 5, 0), (5, 4, 0), (4, 1, 0)]
    for projection in ("shared_intersection", "directed_movement"):
        assert circuit_survives(strand, roads, projection)
        assert not circuit_survives(strand, [r for r in roads if r != (2, 5, 0)], projection)


def test_candidate_enumeration_and_blocks():
    streets = nx.Graph(LADDER)
    found = three_route_candidates(streets, min_circuit_streets=4, max_circuit_streets=6,
                                   max_streets=10)
    assert len(found) == 1
    assert (found[0]["entry"], found[0]["exit"], len(found[0]["routes"])) == (2, 5, 3)
    xy = {1: (0, 1), 2: (1, 1), 3: (2, 1), 4: (0, 0), 5: (1, 0), 6: (2, 0)}
    circuits = street_circuits(streets)
    assert len(circuits) == 3
    blocks = block_circuits(circuits, {n: np.array(p, float) for n, p in xy.items()})
    assert sorted(map(sorted, blocks)) == [[1, 2, 4, 5], [2, 3, 5, 6]]


def test_eligibility_drops_whole_streets_with_reasons():
    graph = nx.MultiDiGraph()
    good = {"highway": "tertiary", "access": None, "junction": None, "length": "80"}
    for u, v, k, change in [
        (1, 2, 0, {}), (2, 1, 0, {}), (2, 3, 0, {}), (3, 2, 0, {"length": "20"}),
        (3, 4, 0, {}), (3, 4, 1, {}), (4, 4, 0, {}), (4, 5, 0, {"access": "no"}),
        (5, 6, 0, {"highway": "footway"}), (6, 7, 0, {"junction": "roundabout"}),
    ]:
        graph.add_edge(u, v, k, **(good | change))
    streets, dropped = eligible_streets(graph, highway=["tertiary"], access=[None],
                                        min_length_m=50)
    assert list(streets.edges) == [(1, 2)]
    assert streets.edges[1, 2]["roads"] == ((1, 2, 0), (2, 1, 0))
    assert dropped == {"too_short": 1, "parallel_roads": 1, "self_loop": 1,
                       "access_restricted": 1, "highway_class": 1, "roundabout": 1}


def test_crossing_without_shared_node_is_detected():
    lines = {
        (1, 2, 0): np.array([[0, 0], [2, 2]], float),
        (3, 4, 0): np.array([[0, 2], [2, 0]], float),     # crosses with no common node
        (2, 5, 0): np.array([[2, 2], [3, 0]], float),     # meets at node 2
        (6, 7, 0): np.array([[5, 5], [6, 6]], float),
    }
    found = unconnected_crossings(lines, [(1, 2, 0), (6, 7, 0)])
    assert found == {(1, 2, 0): [(3, 4, 0)], (6, 7, 0): []}


def test_probability_matches_exhaustive_enumeration():
    groups = [frozenset("abc"), frozenset("cde"), frozenset("abde")]
    for redundancy in (1, 2):
        q = 1 - 0.2**redundancy
        expected = 0.0
        for state in product([0, 1], repeat=5):
            up = {x for x, s in zip("abcde", state, strict=True) if s}
            if any(g <= up for g in groups):
                expected += q ** len(up) * (1 - q) ** (5 - len(up))
        assert probability_any_complete(groups, 0.8, redundancy=redundancy) == pytest.approx(
            expected)


def test_turn_angle_sign():
    east = np.array([[0, 0], [1, 0]], float)
    assert turn_angle(east, np.array([[1, 0], [1, 1]], float)) == pytest.approx(90)
    assert turn_angle(east, np.array([[1, 0], [2, 0]], float)) == pytest.approx(0)


def test_committed_recommendation_reproduces_from_its_road_list():
    table = pd.read_csv(ROOT / "results/tables/sampling_candidates.csv").set_index("decision")
    listed = pd.read_csv(ROOT / "results/tables/sampling_road_list.csv")
    for decision in ("recommended", "fallback"):
        row = table.loc[decision]
        roads = [tuple(r) for r in listed.loc[listed["candidate"].eq(row["candidate"]),
                                              ["u", "v", "key"]].to_numpy().tolist()]
        assert len(roads) == row["n_directed_roads"]
        assert graph_betti(physical_graph(roads))["betti1"] == row["shared_intersection_betti1"]
        for projection in ("shared_intersection", "directed_movement"):
            expected = tuple(row[f"{projection}_{k}"] for k in
                             ("betti1", "junction_local", "connector", "physical"))
            assert split(roads, projection) == expected


def test_schedule_labels_are_unique_per_pass():
    plan = pd.read_csv(ROOT / "results/tables/sampling_schedule.csv")
    assert plan["timestamp_label"].is_unique
    assert set(plan["regime"]) == {"peak", "off_peak"}
    assert plan.groupby("regime").size().nunique() == 1
