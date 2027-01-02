"""Analytic, oracle and provenance controls for the E06 Bandung support pilot."""

import math
from itertools import product
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
import pytest

from traffic_thi.criticality import widest_path_delta_tp1
from traffic_thi.graphs import (
    directed_movements,
    interaction_pairs,
    shared_intersection_pairs,
    symmetrize,
)
from traffic_thi.support import audit_view, build_provenance, select_corridor
from traffic_thi.tda import (
    flag_persistence,
    graph_betti,
    interaction_graph,
    threshold_total_persistence,
    total_persistence,
    wasserstein1_linf,
)

SQUARE = [(1, 2, 0), (2, 3, 0), (3, 4, 0), (4, 1, 0)]
SCORES = [0.9, 0.8, 0.7, 0.4]


def bars(roads, scores, projection="shared_intersection", a=0.0, b=1.0):
    return flag_persistence(scores, interaction_pairs(roads, projection), a=a, b=b)


def tp1(roads, scores, projection="shared_intersection", a=0.0, b=1.0):
    return total_persistence(bars(roads, scores, projection, a, b), 1)


def without(items, index):
    return [x for i, x in enumerate(items) if i != index]


def test_tree_has_no_h1() -> None:
    assert tp1([(1, 2, 0), (2, 3, 0), (2, 4, 0), (4, 5, 0)], [0.9, 0.8, 0.7, 0.4]) == 0


@pytest.mark.parametrize("scores", [SCORES, [0.5] * 4, [0.9, 0.4, 0.4, 0.8]])
def test_square_matches_widest_path_and_wasserstein(scores) -> None:
    full = bars(SQUARE, scores)
    assert total_persistence(full, 1) == pytest.approx(min(scores))
    graph = nx.Graph()
    for (u, v, _), score in zip(SQUARE, scores, strict=True):
        graph.add_edge(u, v, score=score)
    for i, (u, v, _) in enumerate(SQUARE):
        reduced = bars(without(SQUARE, i), without(scores, i))
        delta = total_persistence(full, 1) - total_persistence(reduced, 1)
        assert delta == pytest.approx(min(scores))
        assert widest_path_delta_tp1(graph, (u, v), a=0, b=1) == pytest.approx(delta)
        assert wasserstein1_linf(full, reduced, 1) == pytest.approx(delta / 2)


def test_window_clips_births_deaths_and_inactive_roads() -> None:
    assert tp1(SQUARE, SCORES, a=0.1, b=0.3) == pytest.approx(0.2)
    assert tp1(SQUARE, SCORES, a=0.4, b=1) == 0
    assert tp1(SQUARE, SCORES, a=0.5, b=1) == 0


def test_identity_on_random_triangle_free_graphs() -> None:
    rng = np.random.default_rng(42)
    checked = 0
    for _ in range(40):
        graph = nx.gnp_random_graph(9, 0.3, seed=int(rng.integers(1 << 30)))
        if any(nx.triangles(graph).values()) or graph.number_of_edges() < 4:
            continue
        roads = [(u, v, 0) for u, v in graph.edges]
        scores = rng.integers(-2, 8, len(roads)) / 8
        for (u, v, _), score in zip(roads, scores, strict=True):
            graph.edges[u, v]["score"] = float(score)
        for i, (u, v, _) in enumerate(roads):
            full, cut = bars(roads, scores), bars(without(roads, i), np.delete(scores, i))
            expected = widest_path_delta_tp1(graph, (u, v), a=0, b=1)
            assert total_persistence(full, 1) - total_persistence(cut, 1) == pytest.approx(expected)
            assert wasserstein1_linf(full, cut, 1) == pytest.approx(expected / 2)
            checked += 1
    assert checked > 50


def test_filled_triangle_has_raw_cycle_but_no_h1() -> None:
    roads = [(1, 2, 0), (2, 3, 0), (3, 1, 0)]
    pairs = shared_intersection_pairs(roads)
    betti = graph_betti(interaction_graph(range(3), pairs))
    assert (betti["cycle_rank"], betti["triangles"], betti["betti1"]) == (1, 1, 0)
    assert tp1(roads, [0.9, 0.8, 0.7]) == 0


def test_triangle_can_fill_a_cycle_at_a_finite_death() -> None:
    # Square a-b-c-d with a later hub adjacent to every road.
    pairs = [(0, 1), (1, 2), (2, 3), (0, 3), (0, 4), (1, 4), (2, 4), (3, 4)]
    h1 = [x for x in flag_persistence([0.9, 0.8, 0.7, 0.6, 0.2], pairs, a=0, b=1) if x[0] == 1]
    assert [(x.birth, x.death, x.essential_at_a) for x in h1] == [(0.6, 0.2, False)]


def test_reverse_and_parallel_roads_keep_identity_without_adding_loops() -> None:
    reverse, parallel = (2, 1, 0), (1, 2, 1)
    roads = [*SQUARE, reverse, parallel]
    pairs = shared_intersection_pairs(roads)
    assert {(0, 4), (0, 5), (4, 5)} <= set(pairs)
    assert tp1(roads, [*SCORES, 0.9, 0.9]) == pytest.approx(0.4)
    # A parallel road is a substitute, so deleting one leaves the loop.
    assert tp1(roads[1:], [*SCORES[1:], 0.9, 0.9]) == pytest.approx(0.4)
    with pytest.raises(ValueError, match="unique"):
        shared_intersection_pairs([reverse, reverse])


def test_directed_movements_respect_one_way_and_uturn_policy() -> None:
    roads = [(1, 2, 0), (2, 3, 0), (3, 2, 0), (2, 1, 0)]
    assert directed_movements(roads) == [(0, 1), (2, 3)]
    assert (0, 3) in directed_movements(roads, allow_uturn=True)
    head_to_head = [(1, 2, 0), (3, 2, 0)]
    assert shared_intersection_pairs(head_to_head) == [(0, 1)]
    assert directed_movements(head_to_head) == []
    assert symmetrize([(3, 1), (1, 3)]) == [(1, 3)]


@pytest.mark.parametrize(("legs", "loops"), [(3, 1), (4, 5)])
def test_one_two_way_intersection_makes_movement_loops(legs, loops) -> None:
    """Movement-projection H1 can live inside one junction, with no street block."""
    roads = [r for i in range(1, legs + 1) for r in ((i, 0, 0), (0, i, 0))]
    assert tp1(roads, [0.5] * len(roads), "directed_movement") == pytest.approx(0.5 * loops)
    assert tp1(roads, [0.5] * len(roads)) == 0


def test_ph_matches_independent_threshold_checks_on_random_multigraphs() -> None:
    rng = np.random.default_rng(7)
    for _ in range(25):
        possible = [(u, v, k) for u, v, k in product(range(7), range(7), range(2)) if u != v]
        chosen = rng.choice(len(possible), 16, replace=False)
        roads = [possible[i] for i in chosen]
        scores = rng.integers(-1, 6, 16) / 5
        for projection in ("shared_intersection", "directed_movement"):
            pairs = interaction_pairs(roads, projection)
            result = flag_persistence(scores, pairs, a=0, b=1)
            tp = [total_persistence(result, d) for d in (0, 1)]
            assert threshold_total_persistence(scores, 0, 1, pairs=pairs) == pytest.approx(tp)
            if projection == "shared_intersection":
                assert threshold_total_persistence(scores, 0, 1, roads=roads) == pytest.approx(tp)


def test_invalid_scores_and_graphs_are_rejected() -> None:
    with pytest.raises(ValueError, match="finite"):
        flag_persistence([0.2, np.nan], [], a=0, b=1)
    triangle = nx.cycle_graph(3)
    nx.set_edge_attributes(triangle, 0.5, "score")
    with pytest.raises(ValueError, match="triangle-free"):
        widest_path_delta_tp1(triangle, (0, 1), a=0, b=1)


def _tables() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Square with one accepted, one excluded, one unsampled road, one replaced, one loop."""
    roads = [*SQUARE, (4, 4, 0)]
    dynamic = pd.DataFrame(roads, columns=["u", "v", "key"]).assign(
        timestamp_label="t",
        osm_time_s=1.0,
        dynamic_time_s=[2.0, 9.0, 1.5, 1.5, 1.5],
        multiplier_used=[2.0, 9.0, 1.5, 1.5, 1.5],
        source=["google", "google", "model", "model", "model"],
    )
    audited = dynamic.iloc[[0, 1, 3]][["u", "v", "key", "timestamp_label"]].assign(
        qc_included=[True, False, False],
        log_stress=[math.log(2), math.log(9), math.log(7)],
        qc_exclusion_reasons=["", "route_ratio_above_max", "route_ratio_above_max"],
    )
    return audited, dynamic


def test_provenance_never_scores_rejected_or_missing_values() -> None:
    audited, dynamic = _tables()
    out = build_provenance(audited, dynamic, imputed_source="model")
    assert out["qc_status"].tolist() == [
        "accepted", "excluded", "unsampled", "excluded", "unsampled"
    ]
    assert out["value_source"].tolist() == [
        "measured", "unavailable", "imputed", "imputed", "unavailable"
    ]
    assert np.isnan(out.loc[1, "score"]) and np.isnan(out.loc[4, "score"])
    assert out.loc[3, "score"] == pytest.approx(math.log(1.5))
    with pytest.raises(ValueError, match="missing"):
        build_provenance(audited, dynamic.iloc[1:], imputed_source="model")


def test_constant_imputation_stays_exactly_tied() -> None:
    audited, dynamic = _tables()
    baseline = np.random.default_rng(1).uniform(1, 30, 500)
    extra = pd.DataFrame({"u": range(100, 600), "v": range(1100, 1600), "key": 0}).assign(
        timestamp_label="t", osm_time_s=baseline, dynamic_time_s=baseline * 1.646903,
        multiplier_used=1.646903, source="model",
    )
    ratio = extra["dynamic_time_s"] / extra["osm_time_s"]
    assert ratio.nunique() > 1  # the hazard: division alone splits the tie
    out = build_provenance(audited, pd.concat([dynamic, extra]), imputed_source="model")
    assert out["score"].iloc[5:].nunique() == 1
    extra["multiplier_used"] = 1.7
    with pytest.raises(ValueError, match="disagree"):
        build_provenance(audited, pd.concat([dynamic, extra]), imputed_source="model")


def test_sparse_and_mixed_views_count_provenance() -> None:
    audited, dynamic = _tables()
    dynamic.loc[1, "source"] = "model"
    state = build_provenance(audited, dynamic, imputed_source="model")
    pairs = shared_intersection_pairs([tuple(r) for r in state[["u", "v", "key"]].to_numpy()])
    options = {"projection": "shared_intersection", "a": 0.0, "b": 3.0}
    observed, _ = audit_view(state, pairs, view="observed", **options)
    assert observed["h1_zero_reason"] == "no_adjacent_active_roads"
    assert (observed["n_active_measured"], observed["n_active_imputed"]) == (1, 0)
    mixed, _ = audit_view(state, pairs, view="observed_plus_imputed", **options)
    assert (mixed["n_active_measured"], mixed["n_active_imputed"]) == (1, 3)
    assert mixed["tp1"] == pytest.approx(math.log(1.5))
    assert mixed["n_adjacencies_measured_measured"] == 0
    empty, intervals = audit_view(state.iloc[[1]].assign(value_source="unavailable", score=np.nan),
                                  [], view="observed", **options)
    assert empty["status"] == "empty" and intervals == []


def test_corridor_requires_both_endpoints_and_breaks_ties_by_road() -> None:
    points = {i: np.array([x, 0.0]) for i, x in enumerate([0, 10, 20, 30, 1000, 1010])}
    roads = [(0, 1, 0), (2, 3, 0), (4, 5, 0), (3, 4, 0)]
    result = select_corridor(points, roads, roads[:3], side_m=60)
    assert result["anchor_road"] == (0, 1, 0)
    assert result["always_accepted_inside"] == 2
    assert result["roads"] == [(0, 1, 0), (2, 3, 0)]


def test_committed_bandung_sample_has_no_adjacent_roads() -> None:
    root = Path(__file__).resolve().parents[1]
    observed = pd.read_csv(root / "data/processed/bandung_observed_v1.csv")
    assert observed["qc_included"].value_counts().to_dict() == {True: 1661, False: 439}
    key = ["u", "v", "key"]
    roads = [tuple(r) for r in observed[key].drop_duplicates().to_numpy().tolist()]
    assert len(roads) == 100
    assert shared_intersection_pairs(roads) == []
    assert directed_movements(roads, allow_uturn=True) == []
