# B5 preflight: protocol and readiness

Issue [#10](https://github.com/mushthofa/sparse-traffic-topology/issues/10) · follows the [sampling design](bandung_sampling_design.md)

## Status

**Not run. No provider request has been sent, so there is no preflight result yet.** The plan, collector and checks are ready. Live requests are refused until the PI's decisions are recorded in [`b5_preflight.yaml`](../../config/b5_preflight.yaml).

**The provider's terms need a decision first.** As published, they do not clearly allow two things this study needs: storing travel times and distances, and comparing returned routes with OSM. Without the comparison, no road can be confirmed, so the preflight could only end as inconclusive.

## Decisions for the PI

| # | Decision | Proposal |
|---|---|---|
| 1 | Provider terms | Get written clarification or permission from Google, or choose a provider whose terms allow storage and OSM comparison |
| 2 | Date | Thursday 7 January 2027, 07:00 and 10:00 WIB, if decision 1 is settled by then |
| 3 | Budget | At most 60 requests: 48 scheduled and up to 12 retries |
| 4 | Retry cap | One retry per road per pass, technical failures only |

An API key is also needed. `GOOGLE_MAPS_API_KEY` was not found in the environment or in a `.env` file of the local checkouts.

## Provider facts

Read from official pages on 2 January 2027. This is a reading of the terms, not legal advice.

| Topic | Finding | Source |
|---|---|---|
| Product | Routes API, Compute Routes: `POST https://routes.googleapis.com/directions/v2:computeRoutes` | [guide](https://developers.google.com/maps/documentation/routes/compute_route_directions) |
| Departure now | Omit `departureTime`; it then defaults to the request time. Past times are only for transit | [reference](https://developers.google.com/maps/documentation/routes/reference/rest/v2/TopLevel/computeRoutes) |
| Live traffic | `TRAFFIC_AWARE_OPTIMAL`; `duration` then accounts for traffic | same |
| Billing | Per successful request, one SKU each. Traffic-aware routing uses Compute Routes Pro | [SKUs](https://developers.google.com/maps/billing-and-pricing/sku-details/routes) |
| Price | 5,000 free Pro requests a month, then US$10 per 1,000 (global list; other regions differ) | [pricing](https://developers.google.com/maps/billing-and-pricing/pricing) |
| Quota | 3,000 queries per minute | [usage](https://developers.google.com/maps/documentation/routes/usage-and-billing) |
| Storage | No caching "except as expressly permitted" (3.2.3(b)). For Routes API, latitude and longitude may be cached for up to 30 days (20.3). No similar allowance was found for durations, distances or polylines | [terms](https://cloud.google.com/maps-platform/terms), [service terms](https://cloud.google.com/maps-platform/terms/maps-service-terms) |
| Derived content | "Customer will not create content based on Google Maps Content" (3.2.3(c)) | terms |
| Other maps | Routes content must not be used "in conjunction with a non-Google map" (20.2) | service terms |

60 requests would cost nothing if the account's free Pro allowance is unused, and about US$0.60 otherwise. The account's actual quota, region and usage were not checked.

## Dry run

- **48 queries:** 24 distinct directed roads in each of two passes, in the same order. The ten B1 roads come first, forward loop then reverse.
- **Same settings throughout:** origin and destination are the road's two OSM nodes; driving mode; no alternatives; no departure time.
- **Current OSM check:** 0 of 24 roads flagged. All 12 streets are still two-way with unchanged class, no access tag and no turn restriction (OSM data of 2 January 2027). This does not replace a site check.
- **Rehearsal:** the full live path ran against a fake local server, not the provider. It logged a retry, rejected a reversed route and a detour, and stored no provider values.

## Rules during a pass

1. A pass starts only on the approved date, from its scheduled time to 10 minutes later. It cannot be repeated or overwritten.
2. Each road gets one scheduled query. HTTP 429, HTTP 5xx and connection failures may be retried. A missing route, a QC failure or a refused key is never retried.
3. Retries cannot use requests reserved for roads still waiting, in this pass or the next.
4. The target is 5 minutes. After 10 minutes, or on interruption, remaining roads are recorded as `unattempted`. Every pass yields 24 records.
5. QC is the E00 `apply_observation_qc`, ratio 0.7–1.5 inclusive, self-loops excluded. It runs in memory before restricted values are dropped.

**Route alignment** is separate from QC. `confirmed` needs every route point within 20 m of the OSM road, both ends at the matching nodes, and no backtracking. Otherwise it is `mismatch`, or `unverified` when comparison is not approved or no route is available. The 20 m tolerance is a design judgement. A road is usable only if QC passes and alignment is confirmed.

**B1 check.** Each of the five segments needs at least one usable direction, in both passes. Full forward and reverse loops are reported as diagnostics. The report then suggests keeping B1, evaluating B2 or B3, or considering A1. If evidence is missing, it says inconclusive. The PI decides.

## Commands

```bash
pip install -e ".[dev]"
python scripts/run_b5_preflight.py                      # dry run; sends nothing
python scripts/run_b5_preflight.py --check-osm          # compare roads with current OSM
python scripts/run_b5_preflight.py --live am_peak       # only after approval, at 07:00 WIB
python scripts/run_b5_preflight.py --live late_morning  # only after approval, at 10:00 WIB
python scripts/run_b5_preflight.py --report             # rebuild coverage and decision files
ruff check src tests scripts && pytest -q
```

| File | Content |
|---|---|
| [`b5_preflight_plan.json`](../../results/metrics/b5_preflight_plan.json) | base SHA, input hashes, settings, counts |
| [`b5_preflight_planned_queries.csv`](../../results/tables/b5_preflight_planned_queries.csv) | the 48 queries |
| [`b5_preflight_osm_check.csv`](../../results/tables/b5_preflight_osm_check.csv) | OSM comparison, © OpenStreetMap contributors, ODbL |
| `b5_preflight_observations_<pass>.csv`, `_attempts_<pass>.csv`, `b5_preflight_run_<pass>.json` | created by a live pass |
| `b5_preflight_b1_coverage.csv`, `b5_preflight_decision.json` | created after both passes |

## Limitations

- If times and distances may not be stored, Codex can check counts, flags and coverage, but cannot recompute QC from the repository.
- Even stored QC flags derive from provider content. Decision 1 should cover them too.
- Queries between junction nodes may snap to a crossing street. That is part of what the preflight tests.
- Two passes on one day say nothing about usual traffic.
