"""Offline controls for the B5 preflight. No test sends a request."""

import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from traffic_thi.collection import (
    Reply,
    block_coverage,
    collect_pass,
    compare_osm_ways,
    decode_polyline,
    disposition,
    evaluate_pass,
    parse_reply,
    planned_queries,
    request_body,
    route_alignment,
    summarize_block,
)
from traffic_thi.sampling import parse_line

ROOT = Path(__file__).resolve().parents[1]
BOUNDS = {"route_ratio_min": 0.7, "route_ratio_max": 1.5}
PASSES = [{"name": "am_peak", "start": "07:00", "regime": "peak"},
          {"name": "late_morning", "start": "10:00", "regime": "off_peak"}]
CIRCUIT = json.loads((ROOT / "results/metrics/sampling_topology.json").read_text())[
    "candidates"]["B5"]["selected_circuit"]


@pytest.fixture(scope="module")
def roads():
    table = pd.read_csv(ROOT / "results/tables/sampling_road_list.csv")
    return table[table["candidate"].eq("B5")].reset_index(drop=True)


@pytest.fixture(scope="module")
def plan(roads):
    return planned_queries(roads, CIRCUIT, PASSES, date(2027, 1, 7), "Asia/Jakarta")


@pytest.fixture(scope="module")
def lines(roads):
    return {(r["u"], r["v"], r["key"]): parse_line(r["geometry_wkt"])
            for r in roads.to_dict("records")}


def one_pass(plan, name="am_peak"):
    return plan[plan["pass_id"].eq(name)].reset_index(drop=True)


def run(queries, send, **changes):
    clock = {"t": datetime(2027, 1, 7, 7).astimezone()}

    def now():
        clock["t"] += timedelta(seconds=1)
        return clock["t"]

    options = {"settings": {}, "max_attempts": 30, "max_retries_per_query": 1,
               "hard_stop_s": 600, "now": now, "sleep": lambda s: None} | changes
    return collect_pass(queries, send, **options)


def good(queries, lines):
    """Return perfect replies for every query."""
    return [Reply("ok", distance_m=q["osm_length_m"], time_s=30.0,
                  route=lines[q["u"], q["v"], q["key"]]) for q in queries.to_dict("records")]


def evaluate(records, replies, lines, **changes):
    return evaluate_pass(records, replies, lines, **({
        "bounds": BOUNDS, "tolerance_m": 20, "compare_route": True, "store_values": True,
    } | changes))


def test_plan_has_48_queries_in_one_order_with_b1_first(plan):
    first, second = one_pass(plan), one_pass(plan, "late_morning")
    assert len(plan) == 48
    assert not plan.duplicated(["u", "v", "key", "timestamp_label"]).any()
    assert first[["u", "v", "key"]].equals(second[["u", "v", "key"]])
    assert first["on_selected_circuit"].tolist() == [True] * 10 + [False] * 14
    assert first["scheduled_pass_start"].unique().tolist() == ["2027-01-07T07:00:00+07:00"]


def test_request_has_no_departure_time(plan):
    body = request_body(plan.iloc[0].to_dict(), {"travelMode": "DRIVE"})
    assert "departureTime" not in body
    assert body["origin"]["location"]["latLng"] == {
        "latitude": plan.loc[0, "origin_lat"], "longitude": plan.loc[0, "origin_lon"]}


def test_decode_polyline_matches_published_example():
    expected = [[-120.2, 38.5], [-120.95, 40.7], [-126.453, 43.252]]
    assert np.allclose(decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@"), expected)


@pytest.mark.parametrize("payload, status", [
    ({}, "no_route"), ([], "no_route"), ({"routes": [{"distanceMeters": 5}]}, "malformed_response"),
    ({"routes": [{"distanceMeters": 5, "duration": "nans"}]}, "malformed_response"),
    ({"routes": [{"distanceMeters": 5, "duration": "12"}]}, "malformed_response"),
    ({"routes": [{"distanceMeters": 5, "duration": "12.5s"}]}, "ok"),
])
def test_parse_reply(payload, status):
    assert parse_reply(payload).status == status


def test_only_technical_failures_are_retried_and_logged(plan):
    answers = iter([Reply("http_503", technical=True), Reply("ok", distance_m=1, time_s=1),
                    Reply("no_route"), *[Reply("ok", distance_m=1, time_s=1)] * 22])
    records, attempts, _ = run(one_pass(plan), lambda body: next(answers))
    assert len(records) == 24 and len(attempts) == 25
    assert attempts.loc[attempts["attempt"].eq(2), "retry_reason"].tolist() == ["http_503"]
    assert records["attempts"].tolist()[:3] == [2, 1, 1]


def test_retries_never_use_budget_reserved_for_waiting_roads(plan):
    records, attempts, _ = run(one_pass(plan), lambda body: Reply("http_500", technical=True),
                               max_attempts=26, max_retries_per_query=3)
    assert len(attempts) == 26
    assert records["status"].eq("http_500").all()


def test_interrupted_refused_and_late_passes_keep_24_records(plan):
    calls = {"n": 0}

    def interrupted(body):
        calls["n"] += 1
        if calls["n"] == 4:
            raise KeyboardInterrupt
        return Reply("ok", distance_m=1, time_s=1)

    for send, options, attempted in [
        (interrupted, {}, 4), (lambda b: Reply("http_403", fatal=True), {}, 1),
        (lambda b: Reply("no_route"), {"hard_stop_s": 10}, 5),
    ]:
        records, attempts, replies = run(one_pass(plan), send, **options)
        assert len(records) == len(replies) == 24
        assert records["status"].ne("unattempted").sum() == len(attempts) == attempted


def test_route_alignment_verdicts(lines):
    road = lines[1857128511, 2520649156, 0]
    assert route_alignment(road, road, tolerance_m=20) == ("confirmed", "")
    assert route_alignment(road[::-1], road, tolerance_m=20)[0] == "mismatch"
    assert route_alignment(None, road, tolerance_m=20)[0] == "unverified"
    detour = np.vstack([road[:1], road[:1] + [0.001, 0], road[-1:]])
    assert route_alignment(detour, road, tolerance_m=20) == ("mismatch", "leaves_road")
    back = np.vstack([road, road[::-1], road])
    assert route_alignment(back, road, tolerance_m=20) == ("mismatch", "backtracks")


def test_qc_bounds_are_inclusive_and_usability_needs_alignment(plan, lines):
    queries = one_pass(plan).assign(osm_length_m=100.0)
    replies = good(queries, lines)
    for i, distance in enumerate([70, 150, 69.9, 150.1]):
        replies[i] = Reply("ok", distance_m=distance, time_s=30, route=replies[i].route)
    replies[4] = Reply("ok", distance_m=100, time_s=30, route=replies[4].route[::-1])
    replies[5] = None
    table = evaluate(queries.assign(status=["ok"] * 5 + ["unattempted"] + ["ok"] * 18), replies,
                     lines)
    assert table["qc_included"].tolist()[:6] == [True, True, False, False, True, False]
    assert table["usable"].tolist()[:6] == [True, True, False, False, False, False]
    assert table.loc[2, "qc_exclusion_reasons"] == "route_ratio_below_min"
    assert "status_not_ok" in table.loc[5, "qc_exclusion_reasons"]
    assert math.isnan(table.loc[5, "google_time_s"])


def test_default_retention_stores_no_provider_value_and_confirms_nothing(plan, lines):
    queries = one_pass(plan)
    table = evaluate(queries.assign(status="ok"), good(queries, lines), lines,
                     compare_route=False, store_values=False)
    assert table[["google_distance_m", "google_time_s", "route_ratio", "route_confidence",
                  "log_stress"]].isna().all(axis=None)
    assert table["qc_included"].all() and not table["usable"].any()
    assert set(table["route_alignment"]) == {"unverified"}


def test_b1_needs_one_direction_per_segment_in_every_pass(plan, lines):
    both = []
    for name, lost in (("am_peak", [0, 1]), ("late_morning", [0, 9])):
        queries = one_pass(plan, name)
        replies = good(queries, lines)
        for i in lost:
            replies[i] = Reply("no_route")
        both.append(evaluate(queries.assign(status=[r.status for r in replies]), replies, lines))
    names = ["am_peak", "late_morning"]
    coverage = block_coverage(pd.concat(both), CIRCUIT, "B1")
    result = summarize_block(coverage, names)
    assert len(coverage) == 10
    assert result["passes"]["am_peak"] == {
        "usable_segments": 5, "segments": 5, "covered": True,
        "forward_strand_complete": False, "reverse_strand_complete": True}
    # Query 10 is the reverse of query 1, so that segment is lost in the second pass.
    assert result["passes"]["late_morning"]["usable_segments"] == 4
    assert not result["covered_in_every_pass"]
    assert not result["reverse_strand_complete_in_every_pass"]


def test_disposition_order():
    yes, no = {"covered_in_every_pass": True}, {"covered_in_every_pass": False}
    assert disposition({"B1": yes, "B2": yes}, "B1", evidence_complete=False) == "retain B1"
    assert disposition({"B1": no, "B2": yes}, "B1", evidence_complete=True) == "evaluate block B2"
    assert disposition({"B1": no, "B2": no}, "B1", evidence_complete=True) == "consider A1"
    assert disposition({"B1": no}, "B1", evidence_complete=False).startswith("inconclusive")


def test_osm_comparison_flags_direction_and_access():
    roads = pd.DataFrame([{"u": a, "v": b, "key": 0, "name": "x", "highway": "tertiary",
                           "osm_way_id": w} for a, b, w in [(1, 2, 9), (2, 1, 9), (1, 2, 8)]])
    way = {"type": "way", "id": 9, "nodes": [1, 5, 2], "version": 2, "timestamp": "t",
           "tags": {"highway": "tertiary", "oneway": "yes", "access": "private"}}
    flags = compare_osm_ways(roads, [way])["discrepancies"].tolist()
    assert flags[0] == "access=private"
    assert flags[1] == "direction_now_prohibited;access=private"
    assert flags[2].startswith("way_missing")
