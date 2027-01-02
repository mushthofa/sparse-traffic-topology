"""Observation-support audit: provenance, corridor selection and per-state topology (E06)."""

from __future__ import annotations

import gc
import gzip
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd

from traffic_thi.graphs import Pair, Road, shared_intersection_pairs
from traffic_thi.quality import EDGE_KEY
from traffic_thi.tda import (
    Interval,
    flag_persistence,
    graph_betti,
    interaction_graph,
    threshold_total_persistence,
    total_persistence,
)

EARTH_RADIUS_M = 6_371_008.8
STATE_KEY = [*EDGE_KEY, "timestamp_label"]
VIEWS = ("observed", "observed_plus_imputed")


def load_osm_graph(
    path: str | Path, *, road_tags: Sequence[str] = (), node_tags: Sequence[str] = ()
) -> nx.MultiDiGraph:
    """Read the compressed OSMnx snapshot with integer node IDs and directed road keys.

    ``road_tags`` and ``node_tags`` copy further OSM attributes as raw strings (or None).
    """
    # Cyclic collection repeatedly scans the growing XML tree and dominates the parse time.
    collecting = gc.isenabled()
    gc.disable()
    try:
        with gzip.open(path) as stream:
            raw = nx.read_graphml(stream, force_multigraph=True)
    finally:
        if collecting:
            gc.enable()
    graph = nx.MultiDiGraph(crs=raw.graph.get("crs"))
    for node, data in raw.nodes(data=True):
        graph.add_node(int(node), lon=float(data.get("x", "nan")), lat=float(data.get("y", "nan")),
                       **{t: data.get(t) for t in node_tags})
    for u, v, key, data in raw.edges(keys=True, data=True):
        graph.add_edge(
            int(u), int(v), int(key), time=float(data["travel_time"]), wkt=data.get("geometry"),
            **{t: data.get(t) for t in road_tags},
        )
    return graph


def build_provenance(
    audited: pd.DataFrame, dynamic: pd.DataFrame, *, imputed_source: str
) -> pd.DataFrame:
    """Combine QC status and the origin of the usable score for every road and state.

    ``qc_status`` is accepted, excluded or unsampled. ``value_source`` is measured, imputed or
    unavailable, and ``score`` is missing exactly when unavailable. A rejected Google value
    copied into the dynamic table is never used. Self-loops are always unavailable.
    """
    for name, frame in (("audited", audited), ("dynamic", dynamic)):
        if frame.duplicated(STATE_KEY).any():
            raise ValueError(f"Duplicate road-state keys in {name} table")
    merged = dynamic.merge(
        audited[[*STATE_KEY, "qc_included", "log_stress", "qc_exclusion_reasons"]],
        on=STATE_KEY,
        how="left",
        validate="one_to_one",
        indicator=True,
    )
    if int(merged["_merge"].eq("both").sum()) != len(audited):
        raise ValueError("Sampled road-states are missing from the dynamic table")
    sampled = merged["_merge"].eq("both")
    accepted = sampled & merged["qc_included"].eq(True)
    loop = merged["u"].eq(merged["v"])
    valid = merged["dynamic_time_s"].gt(0) & merged["osm_time_s"].gt(0)
    imputed = ~accepted & merged["source"].eq(imputed_source) & valid & ~loop
    measured = accepted & merged["log_stress"].notna() & ~loop
    out = merged[STATE_KEY].copy()
    out["qc_status"] = np.select([accepted, sampled], ["accepted", "excluded"], "unsampled")
    out["value_source"] = np.select([measured, imputed], ["measured", "imputed"], "unavailable")
    out["score"] = np.nan
    out.loc[measured, "score"] = merged.loc[measured, "log_stress"]
    # Use the stored multiplier: recomputing time / baseline adds ~1e-16 noise that breaks ties.
    ratio = merged.loc[imputed, "dynamic_time_s"] / merged.loc[imputed, "osm_time_s"]
    multiplier = merged.loc[imputed, "multiplier_used"]
    if not np.allclose(ratio, multiplier, rtol=1e-9, atol=0):
        raise ValueError("Imputed times disagree with their stored multipliers")
    out.loc[imputed, "score"] = np.log(multiplier)
    out["qc_exclusion_reasons"] = merged["qc_exclusion_reasons"].fillna("")
    out["self_loop"] = loop
    return out


def project_xy(lon: np.ndarray, lat: np.ndarray, origin: tuple[float, float]) -> np.ndarray:
    """Project WGS84 degrees to local equirectangular metres about ``origin`` (lon, lat)."""
    lon0, lat0 = origin
    x = np.radians(np.asarray(lon) - lon0) * EARTH_RADIUS_M * np.cos(np.radians(lat0))
    return np.column_stack([x, np.radians(np.asarray(lat) - lat0) * EARTH_RADIUS_M])


def unproject_xy(x: float, y: float, origin: tuple[float, float]) -> tuple[float, float]:
    """Invert :func:`project_xy` for one point, returning (lon, lat)."""
    lon0, lat0 = origin
    lon = lon0 + np.degrees(x / (EARTH_RADIUS_M * np.cos(np.radians(lat0))))
    return float(lon), float(lat0 + np.degrees(y / EARTH_RADIUS_M))


def select_corridor(
    positions: dict[int, np.ndarray],
    roads: Sequence[Road],
    always_accepted: Sequence[Road],
    *,
    side_m: float,
) -> dict[str, object]:
    """Choose a square window from geometry and QC coverage only.

    Candidate centres are chord midpoints of always-accepted roads. The winner contains most
    always-accepted roads (both endpoints in the closed window); ties use the smaller summed
    midpoint distance and then the road ID.
    """
    half = side_m / 2
    ordered = sorted(always_accepted)
    if not ordered:
        raise ValueError("No always-accepted road is available to centre a corridor")

    def contains(road: Road, centre: np.ndarray) -> bool:
        return all(bool((np.abs(positions[n] - centre) <= half).all()) for n in road[:2])

    middle = {r: (positions[r[0]] + positions[r[1]]) / 2 for r in ordered}
    ranked = []
    for road in ordered:
        members = [r for r in ordered if contains(r, middle[road])]
        spread = sum(float(np.linalg.norm(middle[r] - middle[road])) for r in members)
        ranked.append((-len(members), spread, road))
    ranked.sort()
    count, spread, anchor = ranked[0]
    centre = middle[anchor]
    return {
        "anchor_road": anchor,
        "centre_xy_m": centre.tolist(),
        "bounds_xy_m": [*(centre - half).tolist(), *(centre + half).tolist()],
        "always_accepted_inside": -count,
        "candidates_with_same_count": sum(r[0] == count for r in ranked),
        "runner_up_count": max((-r[0] for r in ranked if r[0] != count), default=0),
        "summed_midpoint_distance_m": spread,
        "roads": sorted(r for r in roads if contains(r, centre)),
    }


def zero_h1_reason(active: int, adjacencies: int, cycle_rank: int, positive: int) -> str:
    """Explain a view without positive H1; blank when at least one bar exists."""
    if positive:
        return ""
    if not active:
        return "no_active_roads"
    if not adjacencies:
        return "no_adjacent_active_roads"
    if not cycle_rank:
        return "acyclic_interaction_graph"
    return "cycles_filled_or_zero_length"


def audit_view(
    state: pd.DataFrame,
    pairs: Sequence[Pair],
    *,
    projection: str,
    view: str,
    a: float,
    b: float,
    field: int = 2,
    tolerance: float = 1e-9,
) -> tuple[dict[str, object], list[Interval]]:
    """Audit one state x domain x projection x view and verify PH by threshold integration.

    ``state`` has one row per domain road, in the order indexed by ``pairs``.
    """
    if view not in VIEWS:
        raise ValueError(f"Unknown view: {view}")
    allowed = ["measured"] if view == "observed" else ["measured", "imputed"]
    used = state["value_source"].isin(allowed).to_numpy()
    index = np.flatnonzero(used)
    position = {int(old): new for new, old in enumerate(index)}
    scores = state["score"].to_numpy()[index]
    source = state["value_source"].to_numpy()[index]
    roads: list[Road] = [tuple(r) for r in state[EDGE_KEY].to_numpy()[index].tolist()]
    local = [(position[i], position[j]) for i, j in pairs if i in position and j in position]

    bars = flag_persistence(scores, local, a=a, b=b, field=field)
    active = np.flatnonzero(scores >= a)
    graph = interaction_graph(active.tolist(), local)
    betti = graph_betti(graph)
    tp = [total_persistence(bars, d) for d in (0, 1)]
    check = threshold_total_persistence(
        scores, a, b, **({"roads": roads} if projection == "shared_intersection" else
                         {"pairs": local})
    )
    error = max(abs(tp[0] - check[0]), abs(tp[1] - check[1]))
    if error > tolerance:
        raise ArithmeticError(f"PH disagrees with threshold integration by {error}")

    h1 = [i for i in bars if i.dimension == 1]
    ties = Counter(scores[active].tolist())
    imputed_levels = set(scores[source == "imputed"].tolist())
    measured_active = set(active[source[active] == "measured"].tolist())
    status = state["qc_status"].value_counts()
    values = state["value_source"].value_counts()
    n = len(state)
    n_measured, n_active = len(measured_active), len(active)
    row = {
        "status": "computed" if n_active else "empty",
        "n_domain_roads": n,
        "n_accepted": int(status.get("accepted", 0)),
        "n_excluded": int(status.get("excluded", 0)),
        "n_unsampled": int(status.get("unsampled", 0)),
        "n_self_loops": int(state["self_loop"].sum()),
        "n_measured_values": int(values.get("measured", 0)),
        "n_imputed_values_used": int((source == "imputed").sum()),
        "n_without_value_in_view": n - len(index),
        "n_active_roads": n_active,
        "n_active_measured": n_measured,
        "n_active_imputed": n_active - n_measured,
        "fraction_domain_measured": int(values.get("measured", 0)) / n,
        "fraction_domain_active": n_active / n,
        "fraction_active_imputed": (n_active - n_measured) / n_active if n_active else np.nan,
        "n_active_adjacencies": graph.number_of_edges(),
        "n_adjacencies_measured_measured": sum(
            i in measured_active and j in measured_active for i, j in graph.edges
        ),
        "n_adjacencies_with_imputed": sum(
            i not in measured_active or j not in measured_active for i, j in graph.edges
        ),
        "score_min_active": float(scores[active].min()) if n_active else np.nan,
        "score_max_active": float(scores[active].max()) if n_active else np.nan,
        "n_distinct_active_scores": len(ties),
        "n_active_roads_in_ties": sum(c for c in ties.values() if c > 1),
        "largest_tie_group": max(ties.values(), default=0),
        "components_at_a": betti["components"],
        "cycle_rank_at_a": betti["cycle_rank"],
        "triangles_at_a": betti["triangles"],
        "betti1_at_a": betti["betti1"],
        "h0_positive_bars": len(bars) - len(h1),
        "h1_positive_bars": len(h1),
        "h1_essential_bars_at_a": sum(i.essential_at_a for i in h1),
        "h1_bars_born_at_imputed_level": sum(i.birth in imputed_levels for i in h1),
        "tp0": tp[0],
        "tp1": tp[1],
        "oracle_abs_error": error,
        "h1_zero_reason": zero_h1_reason(
            n_active, graph.number_of_edges(), betti["cycle_rank"], len(h1)
        ),
    }
    return row, bars


def road_support(
    graph: nx.MultiDiGraph, sampled: Sequence[Road], accepted: set[Road]
) -> pd.DataFrame:
    """Describe route alternatives and isolation of each sampled road on the OSM network.

    ``detour_time_s`` is a static OSM-reference path after deleting only that directed road.
    ``extra_roads_for_loop`` is the fewest further streets that, with this one, form a loop
    of at least four streets without a chord (the smallest loop not filled as a triangle).
    """
    streets = nx.Graph((u, v) for u, v in graph.edges() if u != v)
    simple = nx.DiGraph()
    for u, v, data in graph.edges(data=True):
        if u != v and data["time"] < simple.get_edge_data(u, v, {"time": np.inf})["time"]:
            simple.add_edge(u, v, time=data["time"])
    accepted_ends = {n: r for r in sorted(accepted) for n in r[:2]}
    records = []
    for road in sampled:
        u, v, key = road
        record: dict[str, object] = {"u": u, "v": v, "key": key, "ever_accepted": road in accepted}
        if u != v:
            own = graph.edges[road]["time"]
            others = [d["time"] for k, d in graph[u][v].items() if k != key]
            original = simple.edges[u, v]["time"]
            simple.remove_edge(u, v)
            if others:
                simple.add_edge(u, v, time=min(others))
            try:
                detour = nx.dijkstra_path_length(simple, u, v, weight="time")
            except nx.NetworkXNoPath:
                detour = np.nan
            simple.add_edge(u, v, time=original)
            common = set(streets[u]) & set(streets[v])
            reduced = nx.restricted_view(streets, common, [(u, v)])
            loop = (
                nx.shortest_path_length(reduced, u, v) if nx.has_path(reduced, u, v) else np.nan
            )
            hops = nx.multi_source_dijkstra_path_length(streets, {u, v}, weight=None, cutoff=60)
            gaps = [d for n, d in hops.items() if n in accepted_ends and accepted_ends[n] != road]
            record |= {
                "osm_time_s": own,
                "has_directed_alternative": bool(np.isfinite(detour)),
                "detour_time_s": detour,
                "detour_ratio": detour / own,
                "extra_roads_for_loop": loop,
                "streets_to_nearest_accepted_road": min(gaps, default=np.nan),
            }
        records.append(record)
    return pd.DataFrame(records)


def expected_adjacent_pairs(roads: Sequence[Road], sample_size: int) -> float:
    """Expected shared-intersection pairs when ``sample_size`` roads are drawn uniformly."""
    n = len(roads)
    total = len(shared_intersection_pairs(roads))
    return total * sample_size * (sample_size - 1) / (n * (n - 1))
