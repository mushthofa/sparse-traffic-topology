"""Run the E06 pilot audit of observed support for congestion cycles in Bandung."""

from __future__ import annotations

import argparse
import json
import platform
import re
from collections import Counter
from importlib.metadata import version
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
import yaml

from traffic_thi.criticality import widest_path_delta_tp1
from traffic_thi.graphs import Road, interaction_pairs, shared_intersection_pairs
from traffic_thi.io import (
    bandung_integrity_report,
    load_bandung_google,
    load_sampled_edges,
    load_sha256_manifest,
    sha256_file,
)
from traffic_thi.plotting import save_support_map
from traffic_thi.quality import EDGE_KEY, apply_observation_qc, exclusion_counts
from traffic_thi.support import (
    VIEWS,
    audit_view,
    build_provenance,
    expected_adjacent_pairs,
    load_osm_graph,
    project_xy,
    road_support,
    select_corridor,
    unproject_xy,
)
from traffic_thi.tda import (
    flag_persistence,
    graph_betti,
    interaction_graph,
    total_persistence,
    wasserstein1_linf,
)

ROOT = Path(__file__).resolve().parents[1]
MAJOR = {"motorway", "trunk", "primary", "secondary", "tertiary"}


def write_json(path: Path, payload: object) -> None:
    """Write stable, strict JSON."""
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
    )


def keys(frame: pd.DataFrame) -> list[Road]:
    """Return directed road IDs in row order."""
    return [tuple(row) for row in frame[EDGE_KEY].to_numpy().tolist()]


def reconcile(audited: pd.DataFrame, raw: pd.DataFrame, base: dict, expected: dict) -> dict:
    """Recompute E00 from raw data and require the archived table and totals to agree."""
    bounds = base["qc"]["profiles"][base["qc"]["primary_profile"]]
    rebuilt = apply_observation_qc(
        raw, **bounds, remove_self_loops=base["qc"]["remove_self_loops"]
    )
    key = [*EDGE_KEY, "timestamp_label"]
    left = audited.set_index(key).sort_index()
    right = rebuilt.set_index(key).sort_index()
    included = left["qc_included"]
    actual = {
        "records": len(audited),
        "included": int(included.sum()),
        "excluded": int((~included).sum()),
        "sampled_roads": len(audited.drop_duplicates(EDGE_KEY)),
        "states": audited["timestamp_label"].nunique(),
    }
    checks = {
        "totals_match_issue": actual == expected,
        "same_road_state_keys_as_raw": left.index.equals(right.index),
        "qc_included_matches_recomputation": bool(
            np.array_equal(included.to_numpy(dtype=bool), right["qc_included"].to_numpy(dtype=bool))
        ),
        "exclusion_reasons_match_recomputation": bool(
            left["qc_exclusion_reasons"].fillna("").eq(right["qc_exclusion_reasons"]).all()
        ),
        "log_stress_matches_recomputation": bool(
            np.allclose(left["log_stress"], right["log_stress"], atol=1e-12, equal_nan=True)
        ),
    }
    if not all(checks.values()):
        raise ValueError(f"E00 reconciliation failed: {checks}, {actual}")
    combinations = audited.loc[~audited["qc_included"], "qc_exclusion_reasons"].value_counts()
    return {
        "actual": actual,
        "checks": checks,
        "exclusion_reason_counts_overlapping": dict(
            exclusion_counts(audited).itertuples(index=False, name=None)
        ),
        "exclusion_reason_combinations": {k: int(v) for k, v in combinations.items()},
        "accepted_by_state": {
            k: int(v)
            for k, v in audited.groupby("timestamp_label", sort=False)["qc_included"].sum().items()
        },
    }


def fixtures(field: int) -> dict:
    """Evaluate the analytical controls through the same PH pipeline."""
    square = [(1, 2, 0), (2, 3, 0), (3, 4, 0), (4, 1, 0)]

    def run(roads: list[Road], scores: list[float], projection: str = "shared_intersection"):
        return flag_persistence(
            scores, interaction_pairs(roads, projection), a=0.0, b=1.0, field=field
        )

    def square_case(scores: list[float]) -> dict:
        graph = nx.Graph()
        for (u, v, _), score in zip(square, scores, strict=True):
            graph.add_edge(u, v, score=score)
        full = run(square, scores)
        deletions = []
        for i, (u, v, _) in enumerate(square):
            cut = run(square[:i] + square[i + 1 :], scores[:i] + scores[i + 1 :])
            deletions.append(
                {
                    "deleted_road": [u, v],
                    "delta_tp1_ph": total_persistence(full, 1) - total_persistence(cut, 1),
                    "delta_tp1_widest_path": widest_path_delta_tp1(graph, (u, v), a=0, b=1),
                    "w1_linf": wasserstein1_linf(full, cut, 1),
                }
            )
        return {"scores": scores, "tp1": total_persistence(full, 1), "deletions": deletions}

    triangle = [(1, 2, 0), (2, 3, 0), (3, 1, 0)]
    betti = graph_betti(interaction_graph(range(3), shared_intersection_pairs(triangle)))
    junction = [r for i in range(1, 5) for r in ((i, 0, 0), (0, i, 0))]
    head_on = [(1, 2, 0), (3, 2, 0)]
    result = {
        "window": [0.0, 1.0],
        "tree_tp1": total_persistence(run([(1, 2, 0), (2, 3, 0), (2, 4, 0)], [0.9, 0.8, 0.7]), 1),
        "square": square_case([0.9, 0.8, 0.7, 0.4]),
        "square_all_tied": square_case([0.5] * 4),
        "filled_triangle": {
            "cycle_rank": betti["cycle_rank"],
            "tp1": total_persistence(run(triangle, [0.9, 0.8, 0.7]), 1),
        },
        "square_with_reverse_and_parallel_road_tp1": total_persistence(
            run([*square, (2, 1, 0), (1, 2, 1)], [0.9, 0.8, 0.7, 0.4, 0.9, 0.9]), 1
        ),
        "one_way_head_to_head_adjacencies": {
            p: len(interaction_pairs(head_on, p))
            for p in ("shared_intersection", "directed_movement")
        },
        "isolated_two_way_four_leg_junction_h1_bars": {
            p: sum(x.dimension == 1 for x in run(junction, [0.5] * 8, p))
            for p in ("shared_intersection", "directed_movement")
        },
    }
    for case, value in (("square", 0.4), ("square_all_tied", 0.5)):
        for item in result[case]["deletions"]:
            if not np.allclose(
                [item["delta_tp1_ph"], item["delta_tp1_widest_path"], item["w1_linf"]],
                [value, value, value / 2],
            ):
                raise ArithmeticError(f"Analytical control failed: {case} {item}")
    if result["tree_tp1"] or result["filled_triangle"] != {"cycle_rank": 1, "tp1": 0.0}:
        raise ArithmeticError("Tree or filled-triangle control failed")
    return result


def line_coordinates(graph: nx.MultiDiGraph, road: Road) -> np.ndarray:
    """Return a road polyline in lon/lat, or its chord when no geometry is stored."""
    wkt = graph.edges[road]["wkt"]
    if wkt:
        return np.array(
            [[float(x) for x in p.split()] for p in re.search(r"\((.*)\)", wkt)[1].split(",")]
        )
    return np.array([[graph.nodes[n]["lon"], graph.nodes[n]["lat"]] for n in road[:2]])


def trace(provenance: pd.DataFrame, audited: pd.DataFrame, dynamic: pd.DataFrame,
          roads: list[Road], state: str) -> dict:
    """Trace the first accepted, excluded and imputed road, preferring corridor members."""
    key = [*EDGE_KEY, "timestamp_label"]
    rows = provenance[provenance["timestamp_label"].eq(state)].copy()
    rows["in_corridor"] = pd.MultiIndex.from_frame(rows[EDGE_KEY]).isin(roads)
    rows = rows.sort_values(["in_corridor", *EDGE_KEY], ascending=[False, True, True, True])
    sources = {"accepted": ("accepted", "measured"), "excluded": ("excluded", "unavailable"),
               "imputed": ("unsampled", "imputed")}
    out = {}
    for name, (status, source) in sources.items():
        row = rows[rows["qc_status"].eq(status) & rows["value_source"].eq(source)].iloc[0]
        identity = tuple(row[key])
        model = dynamic.set_index(key).loc[identity]
        record = {
            "road": [int(x) for x in identity[:3]],
            "state": state,
            "in_corridor": bool(row["in_corridor"]),
            "qc_status": status,
            "value_source": source,
            "score_used": None if pd.isna(row["score"]) else float(row["score"]),
            "qc_exclusion_reasons": row["qc_exclusion_reasons"],
            "dynamic_table_source": model["source"],
            "dynamic_time_s": float(model["dynamic_time_s"]),
            "osm_time_s": float(model["osm_time_s"]),
        }
        if status != "unsampled":
            raw = audited.set_index(key).loc[identity]
            record |= {c: float(raw[c]) for c in ("google_time_s", "route_ratio", "log_stress")}
        out[name] = record
    return out


def main() -> None:
    """Select the corridor from geometry and coverage, then audit every view."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config/e06_bandung.yaml")
    parser.add_argument(
        "--domain-only", action="store_true", help="write the corridor definition and stop"
    )
    args = parser.parse_args()
    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    base_config = yaml.safe_load((ROOT / config["base_config"]).read_text(encoding="utf-8"))
    base = base_config["bandung"]
    field = base_config["ph"]["homology_coeff_field"]
    states = base["time_labels"]
    paths = {name: ROOT / p for name, p in config["inputs"].items()}
    metrics, tables, figures = (ROOT / "results" / x for x in ("metrics", "tables", "figures"))

    if not paths["observed"].exists():
        raise FileNotFoundError("Run `python scripts/audit_bandung.py` to reproduce E00 first")
    hashes = {config["inputs"][name]: sha256_file(path) for name, path in paths.items()}
    manifest = load_sha256_manifest(ROOT / "data/raw/bandung/SHA256SUMS.txt")
    if any(hashes[p] != digest for p, digest in manifest.items()):
        raise ValueError("Raw Bandung inputs do not match SHA256SUMS.txt")

    raw = load_bandung_google(paths["google_samples"])
    sampled = load_sampled_edges(paths["sampled_edges"])
    integrity = bandung_integrity_report(
        raw, sampled, expected_time_labels=states, raw_dir=ROOT / "data/raw/bandung"
    )
    if not integrity["passed"].all():
        raise ValueError("E00 source integrity checks failed")
    audited = pd.read_csv(paths["observed"])
    reconciliation = reconcile(audited, raw, base, config["expected"])
    graph = load_osm_graph(paths["graphml"])
    roads: list[Road] = sorted(graph.edges(keys=True))

    located = {n: d for n, d in graph.nodes(data=True) if np.isfinite([d["lon"], d["lat"]]).all()}
    lonlat = np.array([[d["lon"], d["lat"]] for d in located.values()])
    origin = tuple(float(x) for x in (lonlat.min(axis=0) + lonlat.max(axis=0)) / 2)
    xy = dict(zip(located, project_xy(lonlat[:, 0], lonlat[:, 1], origin), strict=True))
    accepted_count = audited.groupby(EDGE_KEY)["qc_included"].sum()
    always = [tuple(map(int, k)) for k, n in accepted_count.items() if n == len(states)]
    ever = {tuple(map(int, k)) for k, n in accepted_count.items() if n > 0}
    mappable = [r for r in roads if r[0] in xy and r[1] in xy]
    corridor = select_corridor(xy, mappable, always, side_m=config["corridor"]["side_m"])
    west, south = unproject_xy(*corridor["bounds_xy_m"][:2], origin)
    east, north = unproject_xy(*corridor["bounds_xy_m"][2:], origin)
    domain = {
        **corridor,
        "rule": "square centred on an always-accepted road, most always-accepted roads inside",
        "inputs_used": ["node coordinates", "road endpoints", "QC inclusion"],
        "side_m": config["corridor"]["side_m"],
        "projection": "local equirectangular metres about origin_lon_lat (WGS84)",
        "origin_lon_lat": origin,
        "bounds_lon_lat": [west, south, east, north],
        "always_accepted_roads_citywide": len(always),
        "ever_accepted_roads_citywide": len(ever),
        "n_roads": len(corridor["roads"]),
    }
    metrics.mkdir(parents=True, exist_ok=True)
    write_json(metrics / "e06_pilot_domain.json", domain)
    print(f"Corridor: {domain['n_roads']} roads, {domain['always_accepted_inside']} accepted")
    if args.domain_only:
        return

    dynamic = pd.read_csv(paths["dynamic_edges"])
    provenance = build_provenance(
        audited, dynamic, imputed_source=config["masking"]["imputed_source"]
    )
    dynamic_roads = set(keys(dynamic.drop_duplicates(EDGE_KEY)))
    sampled_roads = keys(sampled)
    joins = {
        "graph_roads": len(roads),
        "graph_nodes": graph.number_of_nodes(),
        "dynamic_roads": len(dynamic_roads),
        "dynamic_road_states": len(dynamic),
        "graph_roads_missing_from_dynamic": len(set(roads) - dynamic_roads),
        "dynamic_roads_missing_from_graph": len(dynamic_roads - set(roads)),
        "sampled_roads_missing_from_graph": len(set(sampled_roads) - set(roads)),
        "sampled_road_states_matched_in_dynamic": int(provenance["qc_status"].ne("unsampled").sum()),
        "nodes_missing_coordinates": graph.number_of_nodes() - len(located),
        "self_loops": sum(u == v for u, v, _ in roads),
        "sampled_self_loops": sum(u == v for u, v, _ in sampled_roads),
        "road_pairs_with_parallel_keys": sum(
            n > 1 for n in Counter((u, v) for u, v, _ in roads).values()
        ),
        "roads_with_reverse": sum(u != v and graph.has_edge(v, u) for u, v, _ in roads),
        "sampled_roads_with_sampled_reverse": sum(
            u != v and (v, u) in {r[:2] for r in sampled_roads} for u, v, _ in sampled_roads
        ),
        "value_source_road_states": {
            k: int(v) for k, v in provenance["value_source"].value_counts().items()
        },
        "excluded_road_states_with_model_value": int(
            (provenance["qc_status"].eq("excluded") & provenance["value_source"].eq("imputed")).sum()
        ),
    }

    a, b = config["filtration"]["a"], config["filtration"]["b"]
    domains = {"full_network": roads, "corridor": [tuple(r) for r in corridor["roads"]]}
    by_state = {
        s: g.set_index(EDGE_KEY).sort_index() for s, g in provenance.groupby("timestamp_label")
    }
    records, intervals = [], []
    for name, members in domains.items():
        # Full-network PH uses measurements only; the paired comparison is the corridor.
        views = VIEWS if name == "corridor" else VIEWS[:1]
        for projection in config["projections"]:
            pairs = interaction_pairs(members, projection)
            for state in states:
                frame = by_state[state].loc[pd.MultiIndex.from_tuples(members, names=EDGE_KEY)]
                frame = frame.reset_index()
                for view in views:
                    identity = {"state": state, "domain": name, "projection": projection,
                                "view": view}
                    row, bars = audit_view(
                        frame, pairs, projection=projection, view=view, a=a, b=b, field=field,
                        tolerance=config["oracle_tolerance"],
                    )
                    records.append(identity | row)
                    intervals += [
                        identity | bar._asdict() | {"multiplicity": n}
                        for bar, n in Counter(bars).items()
                    ]
    table = pd.DataFrame(records)
    unique = ["state", "domain", "projection", "view"]
    if table.duplicated(unique).any():
        raise ValueError("State-support rows are not uniquely keyed")
    tables.mkdir(parents=True, exist_ok=True)
    table.to_csv(tables / "e06_pilot_state_support.csv", index=False, lineterminator="\n")
    pd.DataFrame(intervals).to_csv(
        metrics / "e06_pilot_intervals.csv", index=False, lineterminator="\n"
    )

    support = road_support(graph, sampled_roads, ever)
    support["in_corridor"] = [r in set(domains["corridor"]) for r in sampled_roads]
    support["accepted_states"] = [int(accepted_count.loc[r]) for r in sampled_roads]
    included = audited[audited["qc_included"]]
    variation = included.groupby(EDGE_KEY)["log_stress"].agg(["nunique", "min", "max"])
    support["distinct_accepted_stress_values"] = [
        int(variation["nunique"].get(r, 0)) for r in sampled_roads
    ]
    support["accepted_stress_range"] = [
        variation["max"].get(r, np.nan) - variation["min"].get(r, np.nan) for r in sampled_roads
    ]
    support.to_csv(tables / "e06_pilot_road_support.csv", index=False, lineterminator="\n")

    imputed = provenance[provenance["value_source"].eq("imputed")]
    levels = imputed.groupby("timestamp_label")["score"].agg(["min", "max", "size"]).loc[states]
    usable = support[support["ever_accepted"]]
    mixed = table[table["view"].eq("observed_plus_imputed")]
    constant_field_gap = (
        mixed["tp1"] - mixed["betti1_at_a"] * mixed["state"].map(levels["max"])
    ).abs()
    summary = {}
    for (name, projection, view), group in table.groupby(["domain", "projection", "view"]):
        summary[f"{name}/{projection}/{view}"] = {
            "states_evaluated": len(group),
            "h1_positive_states": int(group["h1_positive_bars"].gt(0).sum()),
            **{
                f"{c}_{stat}": float(getattr(group[c], stat)())
                for c in ("h1_positive_bars", "tp0", "tp1", "cycle_rank_at_a", "n_active_roads",
                          "n_active_adjacencies")
                for stat in ("min", "max")
            },
        }
    write_json(
        metrics / "e06_pilot_audit.json",
        {
            "experiment_id": config["experiment_id"],
            "issue": 7,
            "seed": base_config["seed"],
            "seed_note": "no stochastic step in the runner",
            "config": config,
            "qc_profile": base["qc"]["profiles"][base["qc"]["primary_profile"]],
            "coefficient_field": field,
            "essential_bar_convention": "alive at a: clipped to die at a, flagged essential_at_a",
            "input_sha256": hashes,
            "software": {
                "python": platform.python_version(),
                **{p: version(p) for p in ("gudhi", "networkx", "numpy", "pandas", "scipy")},
            },
            "reconciliation": reconciliation,
            "joins": joins,
            "domain_file": "results/metrics/e06_pilot_domain.json",
            "intervals_file": "results/metrics/e06_pilot_intervals.csv",
            "fixtures": fixtures(field),
            "view_counts": {
                "computed": int(table["status"].eq("computed").sum()),
                "empty": int(table["status"].eq("empty").sum()),
                "failed": 0,
                "failure_policy": "any failed view aborts the run",
            },
            "max_oracle_abs_error": float(table["oracle_abs_error"].max()),
            "summary": summary,
            "observed_support": {
                "distinct_endpoints_of_sampled_roads": len({n for r in sampled_roads for n in r[:2]}),
                "adjacent_pairs_among_sampled_roads": len(shared_intersection_pairs(sampled_roads)),
                "expected_adjacent_pairs_uniform_sample": expected_adjacent_pairs(
                    roads, len(sampled_roads)
                ),
                "ever_accepted_roads": len(usable),
                "accepted_roads_without_temporal_variation": int(
                    usable["distinct_accepted_stress_values"].eq(1).sum()
                ),
                "accepted_measurements_below_a": int(included["log_stress"].lt(a).sum()),
                "accepted_log_stress_range": [
                    float(included["log_stress"].min()), float(included["log_stress"].max())
                ],
                "accepted_roads_with_directed_alternative": int(
                    usable["has_directed_alternative"].eq(True).sum()
                ),
                "median_detour_ratio": float(usable["detour_ratio"].median()),
                "extra_roads_for_loop_quantiles": {
                    str(q): float(usable["extra_roads_for_loop"].quantile(q))
                    for q in (0, 0.25, 0.5, 0.75, 1)
                },
                "accepted_roads_without_chordless_loop": int(
                    usable["extra_roads_for_loop"].isna().sum()
                ),
                "streets_to_nearest_accepted_road_quantiles": {
                    str(q): float(usable["streets_to_nearest_accepted_road"].quantile(q))
                    for q in (0, 0.25, 0.5, 0.75, 1)
                },
            },
            "imputed_field": {
                "log_stress_by_state": {s: float(v) for s, v in levels["min"].items()},
                "max_within_state_range": float((levels["max"] - levels["min"]).max()),
                "roads_per_state": int(levels["size"].iloc[0]),
                # Zero means mixed-view TP1 is (loops in the street layout) x (one scalar).
                "max_abs_tp1_minus_betti1_times_level": {
                    p: float(g.max()) for p, g in constant_field_gap.groupby(mixed["projection"])
                },
            },
            "query_timestamp_differs_from_label_states": sorted(
                raw.loc[raw["query_timestamp_iso"].ne(raw["timestamp_iso"]), "timestamp_label"]
                .unique().tolist()
            ),
            "traces": trace(
                provenance, audited, dynamic, domains["corridor"], config["worked_state"]
            ),
        },
    )

    worked = config["worked_state"]
    frame = by_state[worked].reset_index()
    status = {
        s: keys(frame[frame["qc_status"].eq(s)]) for s in ("accepted", "excluded")
    }
    inside = frame[pd.MultiIndex.from_frame(frame[EDGE_KEY]).isin(domains["corridor"])]
    groups = {
        "measured": inside["value_source"].eq("measured"),
        "excluded": inside["qc_status"].eq("excluded"),
        "imputed": inside["value_source"].eq("imputed"),
    }
    major = dynamic.drop_duplicates(EDGE_KEY)
    major = major[major["highway"].str.removesuffix("_link").isin(MAJOR)]
    streets = {tuple(sorted(r[:2])): r for r in keys(major)}
    figures.mkdir(parents=True, exist_ok=True)
    save_support_map(
        figures / "e06_pilot_support.svg",
        context=[
            np.array([[graph.nodes[n]["lon"], graph.nodes[n]["lat"]] for n in r[:2]])
            for r in streets.values()
        ],
        city_midpoints={
            s: np.array([
                np.mean([[graph.nodes[n]["lon"], graph.nodes[n]["lat"]] for n in r[:2]], axis=0)
                for r in members
            ])
            for s, members in status.items()
        },
        corridor={
            name: [line_coordinates(graph, r) for r in keys(inside[mask])]
            for name, mask in groups.items()
        },
        boundary=(west, south, east, north),
        state=worked,
        counts={s: len(members) for s, members in status.items()},
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
