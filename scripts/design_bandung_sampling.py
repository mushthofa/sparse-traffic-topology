"""Shortlist connected Bandung corridors and verify H1 on the exact proposed road lists."""

from __future__ import annotations

import argparse
import json
import math
import platform
from collections import Counter
from datetime import date, datetime, timedelta
from importlib.metadata import version
from itertools import combinations, pairwise
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
import yaml

from traffic_thi.graphs import Road, directed_movements, interaction_pairs
from traffic_thi.io import load_sha256_manifest, sha256_file
from traffic_thi.plotting import save_corridor_map
from traffic_thi.quality import EDGE_KEY
from traffic_thi.sampling import (
    Street,
    block_circuits,
    circuit_streets,
    circuit_survives,
    decompose_h1,
    directed_strand,
    eligible_streets,
    parse_line,
    passes_topology_gate,
    polygon_area_perimeter,
    probability_any_complete,
    select_corridors,
    street_circuits,
    three_route_candidates,
    turn_angle,
    unconnected_crossings,
)
from traffic_thi.support import load_osm_graph, project_xy
from traffic_thi.tda import flag_persistence, graph_betti, physical_graph, total_persistence

ROOT = Path(__file__).resolve().parents[1]
ROAD_TAGS = ("highway", "name", "length", "access", "junction", "bridge", "tunnel", "lanes",
             "oneway", "osmid")
PROJECTIONS = ("shared_intersection", "directed_movement")
H1_KEYS = ("components", "adjacencies", "cycle_rank", "triangles", "betti1", "junction_local",
           "connector", "physical")


def write_csv(path: Path, records: list[dict]) -> None:
    """Write rows with stable line endings."""
    pd.DataFrame(records).to_csv(path, index=False, lineterminator="\n")


def street_name(graph: nx.MultiDiGraph, street: Street) -> str:
    """Return the OSM name of a street, or its class when unnamed."""
    u, v = sorted(street)
    road = (u, v, 0) if graph.has_edge(u, v, 0) else (v, u, 0)
    return graph.edges[road]["name"] or f"unnamed {graph.edges[road]['highway']}"


class Design:
    """Snapshot, geometry and rules shared by every step of the design."""

    def __init__(self, config: dict, graph: nx.MultiDiGraph, window: dict, field: int) -> None:
        self.config, self.graph, self.field = config, graph, field
        self.a, self.b = window["a"], window["b"]
        nodes = list(graph)
        lonlat = np.array([[graph.nodes[n]["lon"], graph.nodes[n]["lat"]] for n in nodes])
        self.origin = tuple(float(x) for x in (lonlat.min(axis=0) + lonlat.max(axis=0)) / 2)
        self.xy = dict(zip(nodes, project_xy(*lonlat.T, self.origin), strict=True))
        self.lonlat = {
            r: parse_line(w) if (w := graph.edges[r]["wkt"]) else
            np.array([[graph.nodes[n]["lon"], graph.nodes[n]["lat"]] for n in r[:2]])
            for r in graph.edges(keys=True)
        }
        self.streets, self.dropped = eligible_streets(graph, **config["eligibility"])
        self.crossings: dict[Road, list[Road]] = {}

    def roads(self, streets) -> list[Road]:
        """Return every directed road on the given streets, sorted."""
        return sorted(r for s in streets for r in self.streets.edges[tuple(s)]["roads"])

    def route_time(self, nodes: list[int]) -> float:
        """OSM reference time along a node path; missing directions make it infinite."""
        return sum(
            self.graph.edges[u, v, 0]["time"] if self.graph.has_edge(u, v, 0) else math.inf
            for u, v in pairwise(nodes)
        )

    def through_share(self, nodes: list[int]) -> float:
        """Share of route length on classes that carry through traffic."""
        through = self.config["gates"]["through_highway"]
        data = [self.graph.edges[self.streets.edges[p]["roads"][0]] for p in pairwise(nodes)]
        length = [float(d["length"]) for d in data]
        return sum(x for x, d in zip(length, data, strict=True) if d["highway"] in through) / sum(
            length
        )


def assess(design: Design, candidate: dict) -> dict:
    """Measure one candidate and evaluate every gate."""
    gates = design.config["gates"]
    local = design.streets.edge_subgraph([tuple(s) for s in candidate["streets"]])
    circuits = street_circuits(local)
    blocks = block_circuits(circuits, design.xy)
    shapes = [polygon_area_perimeter(np.array([design.xy[n] for n in b])) for b in blocks]
    roads = design.roads(candidate["streets"])
    times = [design.route_time(list(p)[::d]) for p in candidate["routes"] for d in (1, -1)]
    slowest, fastest = max(times), min(times)
    shares = [design.through_share(p) for p in candidate["routes"]]
    h1 = {p: decompose_h1(roads, p) for p in PROJECTIONS}
    checks = {
        "gate_two_way": all(len(design.streets.edges[tuple(s)]["roads"]) == 2
                            for s in candidate["streets"]),
        "gate_block_area": min(a for a, _ in shapes) >= gates["min_block_area_ha"] * 1e4,
        "gate_block_shape": min(4 * math.pi * a / p**2 for a, p in shapes)
        >= gates["min_compactness"],
        "gate_route_ratio": slowest <= gates["max_route_time_ratio"] * fastest < math.inf,
        "gate_through_routes": sum(x >= gates["min_through_share"] for x in shares)
        >= gates["min_through_routes"],
        "gate_no_unconnected_crossing": not any(design.crossings[r] for r in roads),
        "gate_effort": len(roads) <= gates["max_directed_roads"],
        "gate_street_circuit": passes_topology_gate(h1, **design.config["topology_gate"]),
    }
    return candidate | {
        "roads": roads, "circuits": circuits, "blocks": blocks, "checks": checks,
        "passed": all(checks.values()),
        "street_circuit_rank": {f"{p}_physical": h1[p]["physical"] for p in PROJECTIONS},
        "summary": {
            "entry_node": candidate["entry"], "exit_node": candidate["exit"],
            "n_streets": len(candidate["streets"]), "n_directed_roads": len(roads),
            "n_one_way_streets": 2 * len(candidate["streets"]) - len(roads),
            "length_m": sum(float(design.graph.edges[r]["length"]) for r in roads),
            "min_road_length_m": min(float(design.graph.edges[r]["length"]) for r in roads),
            "n_blocks": len(blocks), "min_block_area_ha": min(a for a, _ in shapes) / 1e4,
            "min_block_compactness": min(4 * math.pi * a / p**2 for a, p in shapes),
            "fastest_route_s": fastest, "slowest_route_s": slowest,
            "route_time_ratio": slowest / fastest if math.isfinite(slowest) else math.nan,
            "routes_mostly_through": sum(x >= gates["min_through_share"] for x in shares),
            "n_bridge_roads": sum(design.graph.edges[r]["bridge"] is not None for r in roads),
        },
    }


def gate_summary(assessed: list[dict]) -> dict[str, int]:
    """Count candidates under the qualifying rule and the earlier both-projections rule."""
    def others(c: dict) -> bool:
        return all(ok for k, ok in c["checks"].items() if k != "gate_street_circuit")

    def both(c: dict) -> bool:
        return all(rank > 0 for rank in c["street_circuit_rank"].values())

    return {
        "admitted": sum(c["checks"]["gate_street_circuit"] for c in assessed),
        "admitted_if_movement_also_required": sum(both(c) for c in assessed),
        "passing_every_other_gate": sum(others(c) for c in assessed),
        "passing_all_gates": sum(c["passed"] for c in assessed),
        "passing_all_gates_if_movement_also_required": sum(
            c["passed"] and both(c) for c in assessed),
    }


def merge_overlapping(design: Design, passed: list[dict]) -> list[dict]:
    """Group passing candidates that share a street and add the union of each group.

    The union keeps the entry, exit and routes of its member with the lowest route-time ratio.
    """
    links = nx.Graph()
    links.add_nodes_from(range(len(passed)))
    links.add_edges_from((i, j) for i, j in combinations(range(len(passed)), 2)
                         if passed[i]["streets"] & passed[j]["streets"])
    groups = []
    for members in nx.connected_components(links):
        group = [passed[i] for i in sorted(members)]
        if len(group) > 1:
            lead = min(group, key=lambda c: (c["summary"]["route_time_ratio"], c["roads"]))
            union = frozenset().union(*(c["streets"] for c in group))
            if union not in {c["streets"] for c in group}:
                merged = assess(design, {k: lead[k] for k in ("entry", "exit", "routes")}
                                | {"streets": union})
                group += [merged | {"merged": True}] if merged["passed"] else []
        groups.append(sorted(group, key=lambda c: (len(c["roads"]), c["roads"])))
    return sorted(groups, key=lambda g: g[0]["roads"])


def verify(design: Design, item: dict) -> tuple[dict, list[dict]]:
    """Compute H1 for the full list and cross-check it with PH and the street graph."""
    stress = design.config["verification"]["synthetic_stress"]
    roads, result, intervals = item["roads"], {}, []
    street_betti = graph_betti(physical_graph(roads))["betti1"]
    for projection in PROJECTIONS:
        h1 = decompose_h1(roads, projection)
        bars = flag_persistence([stress] * len(roads), interaction_pairs(roads, projection),
                                a=design.a, b=design.b, field=design.field)
        count = sum(x.dimension == 1 for x in bars)
        if count != h1["betti1"] or not math.isclose(
            total_persistence(bars, 1), h1["betti1"] * (stress - design.a), abs_tol=1e-9
        ):
            raise ArithmeticError(f"PH and GF(2) rank disagree for {item['id']} {projection}")
        if projection == "shared_intersection" and h1["betti1"] != street_betti:
            raise ArithmeticError(f"Interaction and street graphs disagree for {item['id']}")
        result[projection] = h1
        intervals += [
            {"candidate": item["id"], "projection": projection, **bar._asdict(),
             "multiplicity": n, "stress_source": "synthetic_equal"}
            for bar, n in Counter(bars).items()
        ]
    return result, intervals


def primary_block(item: dict) -> list[int]:
    """Choose the block sharing most streets with other blocks; then fewest streets, node IDs."""
    use = Counter(s for b in item["blocks"] for s in circuit_streets(b))
    return min(item["blocks"],
               key=lambda b: (-sum(use[s] > 1 for s in circuit_streets(b)), len(b), b))


def missing_links(item: dict, circuit: list[int]) -> list[dict]:
    """Remove each circuit road, then each listed street, and recompute H1 support.

    ``circuit_only`` keeps one directed strand of the circuit: the least that can show it.
    """
    strands = {"forward": directed_strand(item["roads"], circuit),
               "reverse": directed_strand(item["roads"], [circuit[0], *circuit[:0:-1]])}
    rows = []

    def record(roads: list[Road], scope: str, unit: str, removed: list[Road]) -> None:
        kept = [r for r in roads if r not in removed]
        streets = {Street(r[:2]) for r in kept}
        for projection in PROJECTIONS:
            h1 = decompose_h1(kept, projection)
            rows.append({
                "candidate": item["id"], "road_list": scope, "removed_unit": unit,
                "removed_roads": " ".join("-".join(map(str, r)) for r in removed),
                "removed_from_selected_circuit": any(
                    Street(r[:2]) in circuit_streets(circuit) for r in removed),
                "projection": projection, "n_roads_left": len(kept),
                **{k: h1[k] for k in H1_KEYS},
                "all_circuit_streets_observed": set(circuit_streets(circuit)) <= streets,
                "forward_strand_intact": circuit_survives(strands["forward"], kept, projection),
                "reverse_strand_intact": circuit_survives(strands["reverse"], kept, projection),
                "other_physical_support": sum(
                    set(circuit_streets(c)) <= streets for c in item["circuits"]
                    if c != circuit),
            })

    for scope, roads in (("circuit_only", strands["forward"]), ("full_list", item["roads"])):
        record(roads, scope, "none", [])
        for road in roads:
            if Street(road[:2]) in circuit_streets(circuit):
                record(roads, scope, "road", [road])
    for street in sorted(item["streets"], key=sorted):
        record(item["roads"], "full_list", "street",
               [r for r in item["roads"] if Street(r[:2]) == street])
    return rows


def road_rows(design: Design, item: dict, circuit: list[int], sampled: set[Road]) -> list[dict]:
    """List every directed road with its role, priority, geometry and mapping caveats."""
    use = Counter(s for b in item["blocks"] for s in circuit_streets(b))
    first = set(circuit_streets(circuit))
    strand = directed_strand(item["roads"], circuit)
    rows = []
    for road in item["roads"]:
        data, street = design.graph.edges[road], Street(road[:2])
        roles = [f"route_{i}_{'outbound' if road[:2] in set(pairwise(p)) else 'return'}"
                 for i, p in enumerate(item["routes"], 1)
                 if street in {Street(x) for x in pairwise(p)}]
        caveats = ["turns_inferred_from_osm_direction", "direction_needs_field_check"]
        if float(data["length"]) < 75:
            caveats.append("short_road_coarse_time_resolution")
        if data["bridge"] is not None:
            caveats.append("bridge")
        rows.append({
            "candidate": item["id"], "u": road[0], "v": road[1], "key": road[2],
            "name": street_name(design.graph, street), "highway": data["highway"],
            "osm_way_id": data["osmid"], "osm_length_m": float(data["length"]),
            "osm_time_s": data["time"],
            "route_role": ";".join(roles) or "additional_circuit",
            "blocks": ";".join(f"B{i}" for i, b in enumerate(item["blocks"], 1)
                               if street in circuit_streets(b)),
            "n_blocks_on_street": use[street],
            "selected_circuit_strand": ("" if street not in first
                                        else "forward" if road in strand else "reverse"),
            "measurement_priority": 1 if street in first else 2,
            "reverse_road_listed": (road[1], road[0]) in {r[:2] for r in item["roads"]},
            "previously_sampled_in_e00": road in sampled,
            "mapping_caveats": ";".join(caveats),
            "geometry_wkt": data["wkt"] or "LINESTRING ({0[0]} {0[1]}, {1[0]} {1[1]})".format(
                *design.lonlat[road]),
        })
    return rows


def turn_rows(design: Design, item: dict) -> list[dict]:
    """List every listed-road movement with its angle; no legal status is available."""
    rows = []
    for i, j in directed_movements(item["roads"]):
        a, b = item["roads"][i], item["roads"][j]
        lines = [project_xy(*design.lonlat[r].T, design.origin) for r in (a, b)]
        angle = turn_angle(*lines)
        kind = ("near_uturn" if abs(angle) > 150 else "left" if angle > 30
                else "right" if angle < -30 else "through")
        rows.append({
            "candidate": item["id"], "via_node": a[1],
            "from_u": a[0], "from_v": a[1], "from_key": a[2],
            "to_u": b[0], "to_v": b[1], "to_key": b[2],
            "angle_deg": round(angle, 1), "turn": kind,
            "osm_node_control": design.graph.nodes[a[1]]["highway"] or "",
            "legal_status": "inferred_from_osm_direction",
        })
    return rows


def schedule_rows(config: dict, candidate: str, n_roads: int) -> list[dict]:
    """Expand the proposed schedule; labels are unique per pass, as E00 duplicate QC needs."""
    plan = config["schedule"]
    days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    start, rows = date.fromisoformat(plan["start_date"]), []
    for offset in range(7 * plan["weeks"]):
        day = start + timedelta(days=offset)
        if days[day.weekday()] not in plan["weekdays"]:
            continue
        for window in plan["windows"]:
            for k in range(plan["passes_per_window"]):
                at = datetime.fromisoformat(f"{day}T{window['start']}:00{plan['utc_offset']}")
                at += timedelta(minutes=k * plan["minutes_between_passes"])
                rows.append({
                    "candidate": candidate, "date": day.isoformat(),
                    "week": offset // 7 + 1, "day_name": days[day.weekday()],
                    "window": window["name"], "regime": window["regime"],
                    "paired_window": window["paired_with"], "pass": k + 1,
                    "query_timestamp_iso": at.isoformat(),
                    "timestamp_label": f"{day:%Y%m%d}_{window['name']}_p{k + 1}",
                    "directed_roads": n_roads,
                })
    return rows


def main() -> None:
    """Run the design from the pinned snapshot and write every output."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config/bandung_sampling.yaml")
    args = parser.parse_args()
    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    base = yaml.safe_load((ROOT / config["base_config"]).read_text(encoding="utf-8"))
    e06 = yaml.safe_load((ROOT / config["e06_config"]).read_text(encoding="utf-8"))
    metrics, tables, figures = (ROOT / "results" / x for x in ("metrics", "tables", "figures"))
    source = config["inputs"]["graphml"]
    hashes = {p: sha256_file(ROOT / p) for p in config["inputs"].values()}
    if hashes[source] != load_sha256_manifest(ROOT / "data/raw/bandung/SHA256SUMS.txt")[source]:
        raise ValueError("The OSM snapshot does not match SHA256SUMS.txt")

    graph = load_osm_graph(ROOT / source, road_tags=ROAD_TAGS,
                           node_tags=("highway", "street_count"))
    design = Design(config, graph, e06["filtration"], base["ph"]["homology_coeff_field"])
    stress = config["verification"]["synthetic_stress"]
    if not design.a < stress < design.b:
        raise ValueError("Synthetic stress must lie strictly inside the test window")

    qc = pd.read_csv(ROOT / config["inputs"]["observed"], usecols=[*EDGE_KEY, "qc_included"])
    accepted = qc.groupby(EDGE_KEY)["qc_included"].sum()
    sampled = {tuple(map(int, k)) for k in accepted.index}
    pass_rate = float((accepted > 0).mean())

    found = three_route_candidates(design.streets, **config["enumeration"])
    targets = design.roads(frozenset().union(*(c["streets"] for c in found)))
    design.crossings = unconnected_crossings(design.lonlat, targets)
    assessed = [assess(design, c) for c in found]
    groups = merge_overlapping(design, [c for c in assessed if c["passed"]])
    shortlist = []
    for letter, group in zip("ABCDEFGHIJ", groups, strict=False):
        for number, item in enumerate(group, 1):
            shortlist.append(item | {"id": f"{letter}{number}", "area": letter})

    intervals, links, roads, turns, comparison = [], [], [], [], []
    for item in shortlist:
        item["h1"], bars = verify(design, item)
        intervals += bars
        item["primary"] = primary_block(item)
        links += missing_links(item, item["primary"])
        roads += road_rows(design, item, item["primary"], sampled)
        turns += turn_rows(design, item)
        streets = [frozenset(circuit_streets(c)) for c in item["circuits"]]
        strands = [frozenset(s) for c in item["circuits"]
                   for s in (directed_strand(item["roads"], c),
                             directed_strand(item["roads"], [c[0], *c[:0:-1]])) if s]
        item["p_shared"] = probability_any_complete(streets, pass_rate, redundancy=2)
        item["p_strand"] = probability_any_complete(strands, pass_rate)
        single = [r for r in links if r["candidate"] == item["id"] and r["removed_unit"] == "street"
                  and r["projection"] == "shared_intersection"]
        pairs_lost = [
            set(a) | set(b) for a, b in combinations(sorted(item["streets"], key=sorted), 2)
            if all({a, b} & s for s in streets)
        ]
        comparison.append({
            "candidate": item["id"], "area": item["area"], "merged": item.get("merged", False),
            "streets": "; ".join(sorted({street_name(graph, s) for s in item["streets"]})),
            **item["summary"],
            **{f"{p}_{k}": item["h1"][p][k] for p in PROJECTIONS for k in H1_KEYS},
            "min_betti1_after_one_street_lost": min(r["betti1"] for r in single),
            "street_pairs": math.comb(len(item["streets"]), 2),
            "street_pairs_whose_loss_leaves_no_circuit": len(pairs_lost),
            "p_any_circuit_shared_intersection": item["p_shared"],
            "p_any_complete_directed_strand": item["p_strand"],
            "previously_sampled_roads": len(set(item["roads"]) & sampled),
        })
    recommended, fallback = select_corridors(shortlist)
    decision = {x["id"]: n for x, n in ((recommended, "recommended"), (fallback, "fallback")) if x}
    for row in comparison:
        row["decision"] = decision.get(row["candidate"], "not_selected")

    for folder in (metrics, tables, figures):
        folder.mkdir(parents=True, exist_ok=True)
    ids = {x["streets"]: x["id"] for x in shortlist}
    write_csv(tables / "sampling_screening.csv", [
        {"candidate": ids.get(c["streets"], ""),
         "streets": "; ".join(sorted({street_name(graph, s) for s in c["streets"]})),
         **c["summary"], **c["street_circuit_rank"], **c["checks"], "passed": c["passed"],
         "failed_gates": ";".join(k.removeprefix("gate_") for k, ok in c["checks"].items()
                                  if not ok)}
        for c in assessed
    ])
    write_csv(tables / "sampling_candidates.csv", comparison)
    write_csv(tables / "sampling_road_list.csv", roads)
    write_csv(tables / "sampling_turns.csv", turns)
    write_csv(metrics / "sampling_missing_links.csv", links)
    write_csv(metrics / "sampling_synthetic_intervals.csv", intervals)

    payload: dict[str, object] = {
        "experiment_id": config["experiment_id"], "issue": config["issue"], "config": config,
        "seed": base["seed"], "seed_note": "no stochastic step",
        "evidence_type": "synthetic equal stress; no traffic measurement is used",
        "window": [design.a, design.b], "coefficient_field": design.field,
        "input_sha256": hashes,
        "software": {"python": platform.python_version(),
                     **{p: version(p) for p in ("gudhi", "networkx", "numpy", "pandas")}},
        "e00_qc_feasibility": {
            "sampled_roads": len(accepted), "roads_ever_accepted": int((accepted > 0).sum()),
            "roads_accepted_in_every_state": int((accepted == accepted.max()).sum()),
            "pass_rate_used": pass_rate,
        },
        "screening": {
            "eligible_streets": design.streets.number_of_edges(),
            "streets_dropped_by_first_reason": design.dropped,
            "candidates": len(assessed),
            "candidates_passed": sum(c["passed"] for c in assessed),
            "topology_gate": gate_summary(assessed),
            "areas_after_grouping": len(groups),
            "merged_candidates_added": sum(x.get("merged", False) for x in shortlist),
            "shortlist": [x["id"] for x in shortlist],
            "gate_failures_overlapping": {
                g: sum(not c["checks"][g] for c in assessed) for g in assessed[0]["checks"]},
        },
        "recommended": recommended and recommended["id"],
        "fallback": fallback and fallback["id"],
        "candidates": {
            x["id"]: {
                "entry": x["entry"], "exit": x["exit"], "routes": x["routes"],
                "blocks": {f"B{i}": b for i, b in enumerate(x["blocks"], 1)},
                "selected_circuit": x["primary"],
                "selected_circuit_forward_roads": directed_strand(x["roads"], x["primary"]),
                "roads": x["roads"], "h1": x["h1"],
            } for x in shortlist
        },
    }
    if recommended:
        plan = schedule_rows(config, recommended["id"], len(recommended["roads"]))
        write_csv(tables / "sampling_schedule.csv", plan)
        preflight = config["schedule"]["preflight_passes"]
        payload["effort"] = {
            x["id"]: {
                "requests_per_pass": len(x["roads"]),
                "requests_per_window": len(x["roads"]) * config["schedule"]["passes_per_window"],
                "preflight_requests": len(x["roads"]) * preflight,
                "campaign_passes": len(plan), "campaign_requests": len(x["roads"]) * len(plan),
            } for x in shortlist
        }
        context = [
            design.lonlat[r] for r in graph.edges(keys=True)
            if r[0] <= r[1] or not graph.has_edge(r[1], r[0])
        ]
        save_corridor_map(
            figures / "sampling_corridors.svg", context=context,
            panels=[{
                "title": f"{x['id']} ({decision[x['id']]}): {len(x['streets'])} streets, "
                         f"{len(x['roads'])} directed roads",
                "primary": [design.lonlat[r] for r in
                            directed_strand(x["roads"], x["primary"])],
                "roads": [design.lonlat[r] for r in x["roads"]],
                "labels": {
                    street_name(graph, s): design.lonlat[max(
                        (r for r in x["roads"] if street_name(graph, r[:2]) ==
                         street_name(graph, s)),
                        key=lambda r: (float(graph.edges[r]["length"]), r))]
                    for s in sorted(x["streets"], key=sorted)},
                "blocks": {f"B{i}": np.mean([[graph.nodes[n]["lon"], graph.nodes[n]["lat"]]
                                             for n in b], axis=0)
                           for i, b in enumerate(x["blocks"], 1)},
                "nodes": {n: (graph.nodes[n]["lon"], graph.nodes[n]["lat"])
                          for n in sorted({n for r in x["roads"] for n in r[:2]})},
                "gateways": {"Entry": x["entry"], "Exit": x["exit"]},
            } for x in (recommended, fallback) if x],
        )
    (metrics / "sampling_topology.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(payload["screening"], indent=2))
    shown = ["candidate", "decision", "n_directed_roads", "route_time_ratio",
             "shared_intersection_betti1", "directed_movement_betti1",
             "directed_movement_physical", "p_any_circuit_shared_intersection",
             "p_any_complete_directed_strand"]
    print(pd.DataFrame(comparison)[shown].to_string(index=False))


if __name__ == "__main__":
    main()
