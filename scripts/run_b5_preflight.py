"""Plan, run and report the B5 preflight. The default is a dry run that sends nothing."""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yaml

from traffic_thi.collection import (
    block_coverage,
    collect_pass,
    compare_osm_ways,
    disposition,
    evaluate_pass,
    http_sender,
    planned_queries,
    request_body,
    summarize_block,
)
from traffic_thi.io import sha256_file
from traffic_thi.quality import EDGE_KEY
from traffic_thi.sampling import parse_line

ROOT = Path(__file__).resolve().parents[1]
METRICS, TABLES = ROOT / "results/metrics", ROOT / "results/tables"


def write_json(path: Path, payload: object) -> None:
    """Write stable, strict JSON."""
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n",
                    encoding="utf-8")


def write_csv(path: Path, table: pd.DataFrame) -> None:
    """Write a table with stable line endings."""
    table.to_csv(path, index=False, lineterminator="\n")


def git(*args: str) -> str:
    """Return the output of a read-only git command."""
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True,
                          text=True).stdout.strip()


def credential(name: str) -> str:
    """Read the API key from the environment or the untracked .env file; never print it."""
    if os.environ.get(name):
        return os.environ[name]
    path = ROOT / ".env"
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        key, _, value = line.partition("=")
        if key.strip() == name and value.strip():
            return value.strip().strip("'\"")
    raise SystemExit(f"{name} is not set in the environment or .env")


def check_approval(config: dict, pass_id: str, now: datetime) -> datetime:
    """Stop unless the PI decision is recorded and this pass is due now; return its start."""
    approval = config["approval"]
    missing = [k for k, v in approval.items() if v is None]
    if missing:
        raise SystemExit(f"Live requests refused. Missing PI approval fields: {missing}")
    scheduled = 24 * len(config["schedule"]["passes"])
    if approval["max_requests"] < scheduled:
        raise SystemExit(f"The approved budget is below the {scheduled} scheduled queries")
    item = next(p for p in config["schedule"]["passes"] if p["name"] == pass_id)
    start = datetime.fromisoformat(f"{approval['date']}T{item['start']}:00").replace(
        tzinfo=ZoneInfo(config["schedule"]["timezone"]))
    late = now - start
    if not timedelta(0) <= late <= timedelta(minutes=config["schedule"]["start_tolerance_min"]):
        raise SystemExit(f"Pass {pass_id} is approved for {start.isoformat()}, not now")
    return start


def check_osm(config: dict, roads: pd.DataFrame) -> None:
    """Compare the listed roads with current OpenStreetMap data (ODbL)."""
    ways = ",".join(str(w) for w in sorted(roads["osm_way_id"].astype(int).unique()))
    query = (f"[out:json][timeout:50];way(id:{ways})->.w;.w out meta;"
             'rel(bw.w)[type=restriction][restriction~"^(no|only)_.*(turn|straight|entry|exit)"];'
             "out meta;")
    request = urllib.request.Request(
        config["osm_check"]["endpoint"], urllib.parse.urlencode({"data": query}).encode(),
        {"User-Agent": "research-script/1.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = json.load(response)
    table = compare_osm_ways(roads, payload["elements"])
    table["osm_data_timestamp"] = payload["osm3s"]["timestamp_osm_base"]
    table["turn_restriction_relations_on_listed_ways"] = sum(
        e["type"] == "relation" for e in payload["elements"])
    write_csv(TABLES / "b5_preflight_osm_check.csv", table)
    print(f"OSM check: {table['discrepancies'].ne('').sum()} of {len(table)} roads flagged")


def report(config: dict, blocks: dict[str, list[int]]) -> None:
    """Build block coverage and the decision summary once every pass has records."""
    passes = [p["name"] for p in config["schedule"]["passes"]]
    paths = [TABLES / f"b5_preflight_observations_{p}.csv" for p in passes]
    if not all(p.exists() for p in paths):
        print("Report needs records from every pass")
        return
    observations = pd.concat([pd.read_csv(p, keep_default_na=False, na_values=[""])
                              for p in paths], ignore_index=True)
    observations["qc_exclusion_reasons"] = observations["qc_exclusion_reasons"].fillna("")
    if len(observations) != 24 * len(passes) or observations.duplicated(
        [*EDGE_KEY, "pass_id"]
    ).any():
        raise ValueError("Expected 24 unique road records per pass")
    coverage = {b: block_coverage(observations, c, b) for b, c in blocks.items()}
    summary = {b: summarize_block(t, passes) for b, t in coverage.items()}
    runs = [json.loads((METRICS / f"b5_preflight_run_{p}.json").read_text()) for p in passes]
    complete = bool(observations["status"].ne("unattempted").all()
                    and observations.loc[observations["qc_included"], "route_alignment"]
                    .ne("unverified").all())
    write_csv(TABLES / "b5_preflight_b1_coverage.csv", coverage["B1"])
    write_json(METRICS / "b5_preflight_decision.json", {
        "usable_roads": {p: int(observations.loc[observations["pass_id"].eq(p), "usable"].sum())
                         for p in passes},
        "roads_per_pass": 24, "blocks": summary,
        "requests": {"scheduled": len(observations),
                     "attempts": sum(r["attempts"] for r in runs),
                     "technical_retries": sum(r["technical_retries"] for r in runs)},
        "recommendation": disposition(summary, "B1", evidence_complete=complete),
        "decision_owner": "PI",
    })


def main() -> None:
    """Validate the plan; send requests only with --live and a recorded approval."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config/b5_preflight.yaml")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", metavar="PASS", help="run one approved pass now")
    mode.add_argument("--check-osm", action="store_true", help="compare roads with current OSM")
    mode.add_argument("--report", action="store_true", help="rebuild coverage and decision files")
    args = parser.parse_args()
    config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    base = yaml.safe_load((ROOT / config["base_config"]).read_text(encoding="utf-8"))
    qc = base["bandung"]["qc"]
    bounds = qc["profiles"][qc["primary_profile"]]
    if bounds != {"route_ratio_min": 0.7, "route_ratio_max": 1.5}:
        raise ValueError("The preflight requires the E00 route-ratio range 0.7-1.5")
    topology = json.loads((ROOT / config["inputs"]["topology"]).read_text(encoding="utf-8"))
    design = topology["candidates"][config["candidate"]]
    listed = pd.read_csv(ROOT / config["inputs"]["road_list"])
    roads = listed[listed["candidate"].eq(config["candidate"])].reset_index(drop=True)
    if sorted(roads[EDGE_KEY].to_numpy().tolist()) != sorted(design["roads"]):
        raise ValueError("The road list and topology file disagree")
    if args.check_osm:
        check_osm(config, roads)
        return
    if args.report:
        report(config, design["blocks"])
        return

    schedule, approval = config["schedule"], config["approval"]
    names = [p["name"] for p in schedule["passes"]]
    day = date.fromisoformat(str(approval["date"] or schedule["proposed_date"]))
    plan = planned_queries(roads, design["selected_circuit"], schedule["passes"], day,
                           schedule["timezone"])
    for _, group in plan.groupby("pass_id"):
        if len(group) != 24 or group.duplicated(EDGE_KEY).any() or (
            group["on_selected_circuit"].sum() != 10
        ) or not group["on_selected_circuit"].iloc[:10].all():
            raise ValueError("Each pass needs 24 distinct roads with the ten B1 roads first")
    settings = config["provider"]["body"]
    identity = {
        "experiment_id": config["experiment_id"], "issue": config["issue"], "config": config,
        "input_sha256": {p: sha256_file(ROOT / p) for p in config["inputs"].values()},
        "qc_bounds_inclusive": bounds, "seed": base["seed"],
        "seed_note": "no stochastic step",
        "software": {"python": platform.python_version(),
                     **{p: version(p) for p in ("numpy", "pandas")}},
    }
    if not args.live:
        write_csv(TABLES / "b5_preflight_planned_queries.csv", plan)
        write_json(METRICS / "b5_preflight_plan.json", identity | {
            "base_sha": git("merge-base", "HEAD", "origin/main"),
            "mode": "dry run: no request was sent",
            "date_is_approved": approval["date"] is not None,
            "scheduled_queries": len(plan),
            "distinct_roads_per_pass": {
                p: len(g.drop_duplicates(EDGE_KEY)) for p, g in plan.groupby("pass_id")},
            "b1_roads_per_pass": {
                p: int(g["on_selected_circuit"].sum()) for p, g in plan.groupby("pass_id")},
            "example_request_body": request_body(plan.iloc[0].to_dict(), settings),
        })
        print(f"Dry run: {len(plan)} queries planned for {day}; nothing was sent")
        return

    if args.live not in names:
        raise SystemExit(f"Unknown pass {args.live}; choose from {names}")
    output = TABLES / f"b5_preflight_observations_{args.live}.csv"
    if output.exists():
        raise SystemExit(f"{output.name} exists; a pass is never repeated or overwritten")
    zone = ZoneInfo(schedule["timezone"])
    start = check_approval(config, args.live, datetime.now(zone))
    used = sum(json.loads(p.read_text())["attempts"]
               for p in METRICS.glob("b5_preflight_run_*.json"))
    later = 24 * (len(names) - 1 - names.index(args.live))
    provider, retention = config["provider"], config["retention"]
    send = http_sender(provider["endpoint"], credential(provider["credential_variable"]),
                       with_route=retention["compare_route_with_osm"],
                       timeout_s=provider["timeout_s"])
    begun = datetime.now(zone)
    records, attempts, replies = collect_pass(
        plan[plan["pass_id"].eq(args.live)].reset_index(drop=True), send, settings=settings,
        max_attempts=approval["max_requests"] - used - later,
        max_retries_per_query=approval["max_retries_per_query"],
        hard_stop_s=60 * schedule["hard_stop_min"], retry_wait_s=provider["retry_wait_s"],
        now=lambda: datetime.now(zone))
    ended = datetime.now(zone)
    lines = {tuple(r[k] for k in EDGE_KEY): parse_line(r["geometry_wkt"])
             for r in roads.to_dict("records")}
    observed = evaluate_pass(
        records, replies, lines, bounds=bounds, tolerance_m=config["alignment"]["tolerance_m"],
        compare_route=retention["compare_route_with_osm"],
        store_values=retention["store_time_and_distance"])
    write_csv(output, observed)
    write_csv(TABLES / f"b5_preflight_attempts_{args.live}.csv", attempts)
    minutes = (ended - begun).total_seconds() / 60
    write_json(METRICS / f"b5_preflight_run_{args.live}.json", identity | {
        "pass_id": args.live, "code_sha": git("rev-parse", "HEAD"),
        "uncommitted_changes": bool(git("status", "--porcelain", "--untracked-files=no")),
        "scheduled_start": start.isoformat(), "actual_start": begun.isoformat(),
        "actual_end": ended.isoformat(), "duration_min": minutes,
        "within_target_duration": minutes <= schedule["target_duration_min"],
        "scheduled_queries": len(observed), "attempts": len(attempts),
        "technical_retries": int(attempts["attempt"].gt(1).sum()) if len(attempts) else 0,
        "unattempted": int(observed["status"].eq("unattempted").sum()),
        "status_counts": {k: int(v) for k, v in observed["status"].value_counts().items()},
    })
    print(f"{args.live}: {observed['status'].eq('ok').sum()} ok, {observed['usable'].sum()} usable")
    report(config, design["blocks"])


if __name__ == "__main__":
    main()
