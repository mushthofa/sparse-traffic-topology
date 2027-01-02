"""Live road-measurement passes: manifest, collection, route alignment and block coverage."""

from __future__ import annotations

import http.client
import json
import math
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import pairwise
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from traffic_thi.graphs import Road
from traffic_thi.quality import EDGE_KEY, apply_observation_qc
from traffic_thi.sampling import directed_strand
from traffic_thi.support import project_xy

PROVIDER_FIELDS = ["google_distance_m", "google_time_s", "route_ratio", "route_confidence",
                   "log_stress"]


@dataclass(frozen=True)
class Reply:
    """Outcome of one attempt. ``technical`` marks failures that may be retried."""

    status: str
    technical: bool = False
    fatal: bool = False
    distance_m: float = math.nan
    time_s: float = math.nan
    route: np.ndarray | None = None


def reverse_circuit(circuit: Sequence[int]) -> list[int]:
    """Return the same closed circuit travelled the other way, from the same start node."""
    return [circuit[0], *circuit[:0:-1]]


def query_order(roads: Sequence[Road], circuit: Sequence[int]) -> list[Road]:
    """Put the circuit's forward then reverse roads first, then the rest by ID."""
    first: list[Road] = []
    for nodes in (circuit, reverse_circuit(circuit)):
        strand = directed_strand(roads, nodes)
        if strand is None:
            raise ValueError("The road list lacks a direction of the selected circuit")
        first += strand
    return first + sorted(set(roads) - set(first))


def planned_queries(
    roads: pd.DataFrame, circuit: Sequence[int], passes: Sequence[Mapping[str, str]],
    day: date, timezone: str,
) -> pd.DataFrame:
    """Build one row per directed road per pass, in the same order for every pass."""
    if roads.duplicated(EDGE_KEY).any():
        raise ValueError("Duplicate directed road IDs in the road list")
    table = roads.set_index(EDGE_KEY)
    order = query_order([tuple(map(int, r)) for r in roads[EDGE_KEY].to_numpy()], circuit)
    on_circuit = {frozenset(p) for p in zip(circuit, [*circuit[1:], circuit[0]], strict=True)}
    rows = []
    for item in passes:
        start = datetime.fromisoformat(f"{day}T{item['start']}:00").replace(
            tzinfo=ZoneInfo(timezone))
        for position, road in enumerate(order, 1):
            data = table.loc[road]
            line = data["geometry_wkt"].removeprefix("LINESTRING (").removesuffix(")").split(",")
            (o_lon, o_lat), (d_lon, d_lat) = (line[i].split() for i in (0, -1))
            rows.append({
                "pass_id": item["name"], "regime": item["regime"],
                "timestamp_label": f"{day:%Y%m%d}_{item['name']}_preflight",
                "query_order": position, "u": road[0], "v": road[1], "key": road[2],
                "name": data["name"], "blocks": data["blocks"],
                "on_selected_circuit": frozenset(road[:2]) in on_circuit,
                "osm_length_m": data["osm_length_m"], "osm_time_s": data["osm_time_s"],
                "origin_lat": float(o_lat), "origin_lon": float(o_lon),
                "destination_lat": float(d_lat), "destination_lon": float(d_lon),
                "scheduled_pass_start": start.isoformat(),
            })
    return pd.DataFrame(rows)


def request_body(query: Mapping[str, object], settings: Mapping[str, object]) -> dict:
    """Return a departure-now request between the road's two OSM nodes."""
    def point(end: str) -> dict:
        return {"location": {"latLng": {"latitude": query[f"{end}_lat"],
                                        "longitude": query[f"{end}_lon"]}}}

    return {"origin": point("origin"), "destination": point("destination"), **settings}


def decode_polyline(text: str) -> np.ndarray:
    """Decode an encoded polyline (precision 5) to lon/lat rows."""
    values, shift, chunk = [], 0, 0
    for char in text:
        byte = ord(char) - 63
        chunk |= (byte & 31) << shift
        shift += 5
        if byte < 32:
            values.append(~(chunk >> 1) if chunk & 1 else chunk >> 1)
            shift = chunk = 0
    return np.cumsum(np.array(values).reshape(-1, 2), axis=0)[:, ::-1] / 1e5


def parse_reply(payload: object) -> Reply:
    """Read the first route; missing, malformed or non-finite values never count as ok."""
    routes = payload.get("routes") if isinstance(payload, dict) else None
    if not routes:
        return Reply("no_route")
    try:
        distance = float(routes[0].get("distanceMeters", 0))  # zero is omitted in JSON
        duration = str(routes[0]["duration"])
        seconds = float(duration.removesuffix("s"))
        encoded = routes[0].get("polyline", {}).get("encodedPolyline")
        route = decode_polyline(encoded) if encoded else None
    except (KeyError, TypeError, ValueError, AttributeError):
        return Reply("malformed_response")
    if not (duration.endswith("s") and math.isfinite(distance) and math.isfinite(seconds)):
        return Reply("malformed_response")
    return Reply("ok", distance_m=distance, time_s=seconds, route=route)


def http_sender(
    endpoint: str, api_key: str, *, with_route: bool, timeout_s: float
) -> Callable[[dict], Reply]:
    """Return a function that posts one request. The key is sent only as a header."""
    mask = "routes.duration,routes.distanceMeters"
    headers = {
        "Content-Type": "application/json", "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": mask + (",routes.polyline.encodedPolyline" if with_route else ""),
    }

    def send(body: dict) -> Reply:
        request = urllib.request.Request(endpoint, json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout_s) as response:
                return parse_reply(json.load(response))
        except urllib.error.HTTPError as error:
            return Reply(f"http_{error.code}", technical=error.code == 429 or error.code >= 500,
                         fatal=error.code in (401, 403))
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError):
            return Reply("connection_error", technical=True)
        except ValueError:
            return Reply("malformed_response")

    return send


def _along(points: np.ndarray, line: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return each point's distance to a polyline and its position along it, in metres."""
    best, where, walked = np.full(len(points), np.inf), np.zeros(len(points)), 0.0
    for a, b in pairwise(line):
        step = b - a
        length = float(np.linalg.norm(step))
        if not length:
            continue
        t = np.clip((points - a) @ step / length**2, 0, 1)
        gap = np.linalg.norm(points - (a + t[:, None] * step), axis=1)
        closer = gap < best
        best[closer], where[closer] = gap[closer], (walked + t * length)[closer]
        walked += length
    return best, where


def route_alignment(
    route: np.ndarray | None, road: np.ndarray, *, tolerance_m: float
) -> tuple[str, str]:
    """Compare a returned route with the intended directed road, both as lon/lat rows.

    ``confirmed`` needs every route point near the road, both ends near the matching road ends,
    and no backtracking. Without a route the verdict is ``unverified``.
    """
    if route is None or len(route) < 2:
        return "unverified", "no_route_evidence"
    origin = tuple(road.mean(axis=0))
    path, line = (project_xy(x[:, 0], x[:, 1], origin) for x in (route, road))
    dense = [path[:1]]
    for a, b in pairwise(path):
        n = max(1, math.ceil(float(np.linalg.norm(b - a)) / 5))
        dense.append(a + (b - a) * (np.arange(1, n + 1) / n)[:, None])
    gap, where = _along(np.concatenate(dense), line)
    length = float(np.linalg.norm(np.diff(line, axis=0), axis=1).sum())
    if np.linalg.norm(path[0] - line[0]) > tolerance_m or np.linalg.norm(
        path[-1] - line[-1]
    ) > tolerance_m:
        return "mismatch", "ends_differ_or_reversed"
    if gap.max() > tolerance_m:
        return "mismatch", "leaves_road"
    if np.abs(np.diff(where)).sum() > length + 2 * tolerance_m:
        return "mismatch", "backtracks"
    return "confirmed", ""


def collect_pass(
    queries: pd.DataFrame,
    send: Callable[[dict], Reply],
    *,
    settings: Mapping[str, object],
    max_attempts: int,
    max_retries_per_query: int,
    hard_stop_s: float,
    retry_wait_s: float = 0.0,
    now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[pd.DataFrame, pd.DataFrame, list[Reply | None]]:
    """Query each road once in order; return records, attempts and in-memory replies.

    Every scheduled road yields a record, ``unattempted`` if the pass stops early. Only technical
    failures are retried, and never at the expense of a road still waiting for its first query.
    """
    records = queries.assign(status="unattempted", request_timestamp_iso="", attempts=0)
    replies: list[Reply | None] = [None] * len(queries)
    log: list[dict] = []
    begun = now()
    try:
        for i, query in enumerate(queries.to_dict("records")):
            waiting = len(queries) - i - 1
            for attempt in range(1, max_retries_per_query + 2):
                at = now()
                if len(log) >= max_attempts or at - begun > timedelta(seconds=hard_stop_s):
                    break
                try:
                    reply = send(request_body(query, settings))
                except KeyboardInterrupt:  # the request may have been billed, so log it
                    reply = Reply("interrupted", fatal=True)
                replies[i] = reply
                log.append({
                    "pass_id": query["pass_id"], **{k: query[k] for k in EDGE_KEY},
                    "attempt": attempt, "request_timestamp_iso": at.isoformat(),
                    "elapsed_s": round((now() - at).total_seconds(), 3),
                    "status": reply.status,
                    "retry_reason": "" if attempt == 1 else log[-1]["status"],
                })
                row = records.index[i]
                records.loc[row, ["status", "request_timestamp_iso", "attempts"]] = [
                    reply.status, at.isoformat(), attempt]
                if not reply.technical or len(log) + waiting >= max_attempts:
                    break
                if attempt <= max_retries_per_query:
                    sleep(retry_wait_s)
            if replies[i] is not None and replies[i].fatal:
                break
    except KeyboardInterrupt:
        pass  # keep what was collected; the rest stays unattempted
    return records, pd.DataFrame(log), replies


def evaluate_pass(
    records: pd.DataFrame,
    replies: Sequence[Reply | None],
    lines: Mapping[Road, np.ndarray],
    *,
    bounds: Mapping[str, float],
    tolerance_m: float,
    compare_route: bool,
    store_values: bool,
) -> pd.DataFrame:
    """Apply E00 QC and route alignment, then drop provider values that may not be stored."""
    table = records.copy()
    table["google_distance_m"] = [r.distance_m if r else math.nan for r in replies]
    table["google_time_s"] = [r.time_s if r else math.nan for r in replies]
    table = apply_observation_qc(table, **bounds, remove_self_loops=True)
    verdicts = []
    for road, reply in zip(table[EDGE_KEY].itertuples(index=False, name=None), replies,
                           strict=True):
        if not compare_route:
            verdicts.append(("unverified", "comparison_not_approved"))
        else:
            verdicts.append(route_alignment(reply.route if reply else None, lines[road],
                                            tolerance_m=tolerance_m))
    table["route_alignment"] = [v for v, _ in verdicts]
    table["route_alignment_reason"] = [why for _, why in verdicts]
    table["usable"] = table["qc_included"] & table["route_alignment"].eq("confirmed")
    table["provider_values_stored"] = store_values
    if not store_values:
        table[PROVIDER_FIELDS] = math.nan
    return table


def block_coverage(observations: pd.DataFrame, circuit: Sequence[int], block: str) -> pd.DataFrame:
    """Return one row per pass and physical segment with both directions' verdicts."""
    rows = []
    for pass_id, group in observations.groupby("pass_id", sort=False):
        by_pair = {(r["u"], r["v"]): r for r in group.to_dict("records")}
        for number, (a, b) in enumerate(
            zip(circuit, [*circuit[1:], circuit[0]], strict=True), 1
        ):
            row = {"pass_id": pass_id, "block": block, "segment": number}
            for side, pair in (("forward", (a, b)), ("reverse", (b, a))):
                item = by_pair[pair]
                row |= {
                    f"{side}_road": "-".join(str(item[k]) for k in EDGE_KEY),
                    f"{side}_status": item["status"], f"{side}_qc": bool(item["qc_included"]),
                    f"{side}_qc_reasons": item["qc_exclusion_reasons"],
                    f"{side}_alignment": item["route_alignment"],
                    f"{side}_usable": bool(item["usable"]),
                }
            row["segment_usable"] = row["forward_usable"] or row["reverse_usable"]
            row["missing_directions"] = " ".join(
                row[f"{s}_road"] for s in ("forward", "reverse") if not row[f"{s}_usable"])
            rows.append(row)
    return pd.DataFrame(rows)


def summarize_block(coverage: pd.DataFrame, passes: Sequence[str]) -> dict[str, object]:
    """Summarize coverage and full strands per pass and over all passes."""
    result: dict[str, object] = {"passes": {}}
    for name in passes:
        rows = coverage[coverage["pass_id"].eq(name)]
        result["passes"][name] = {
            "usable_segments": int(rows["segment_usable"].sum()), "segments": len(rows),
            "covered": bool(len(rows) and rows["segment_usable"].all()),
            "forward_strand_complete": bool(len(rows) and rows["forward_usable"].all()),
            "reverse_strand_complete": bool(len(rows) and rows["reverse_usable"].all()),
        }
    each = list(result["passes"].values())
    for key in ("covered", "forward_strand_complete", "reverse_strand_complete"):
        result[f"{key}_in_every_pass"] = all(x[key] for x in each)
    return result


def disposition(blocks: Mapping[str, Mapping[str, object]], selected: str, *,
                evidence_complete: bool) -> str:
    """Recommend one next step for the PI from block coverage in every pass."""
    if blocks[selected]["covered_in_every_pass"]:
        return f"retain {selected}"
    if not evidence_complete:
        return "inconclusive: records or route evidence are missing"
    others = [k for k, v in blocks.items() if k != selected and v["covered_in_every_pass"]]
    return f"evaluate block {others[0]}" if others else "consider A1"


def compare_osm_ways(roads: pd.DataFrame, elements: Sequence[Mapping]) -> pd.DataFrame:
    """Flag direction, access or topology changes of each listed road in current OSM data."""
    ways = {e["id"]: e for e in elements if e["type"] == "way"}
    rows = []
    for road in roads.to_dict("records"):
        way, flags = ways.get(int(road["osm_way_id"])), []
        tags = way["tags"] if way else {}
        if way is None:
            flags.append("way_missing")
        elif not {road["u"], road["v"]} <= set(way["nodes"]):
            flags.append("nodes_no_longer_on_way")
        else:
            forward = way["nodes"].index(road["u"]) < way["nodes"].index(road["v"])
            oneway = tags.get("oneway", "no")
            if (oneway in ("yes", "true", "1") and not forward) or (oneway == "-1" and forward):
                flags.append("direction_now_prohibited")
        if tags.get("highway") != (road["highway"] if way else None):
            flags.append("highway_class_changed")
        flags += [f"{k}={tags[k]}" for k in ("access", "vehicle", "motor_vehicle", "construction")
                  if k in tags and tags[k] not in ("yes", "permissive")]
        flags += [f"{k}={v}" for k, v in tags.items() if k.endswith(":conditional")]
        rows.append({**{k: road[k] for k in EDGE_KEY}, "name": road["name"],
                     "osm_way_id": int(road["osm_way_id"]),
                     "way_version": way["version"] if way else None,
                     "way_last_edited": way["timestamp"] if way else None,
                     "oneway_tag": tags.get("oneway", ""), "discrepancies": ";".join(flags)})
    return pd.DataFrame(rows)
