# Bandung connected sampling: which roads to measure together

Issue [#10](https://github.com/mushthofa/sparse-traffic-topology/issues/10) · follows the [E06 pilot](e06_pilot_report.md) · design only, no traffic was measured

## Recommendation

**Measure corridor B5: 24 directed roads on 12 streets around Jalan Ambon, Halmahera, Banda, L.L. RE. Martadinata, Ternate, Saparua and Aceh.** They enclose three adjoining street blocks. If all 24 roads are equally congested, the list gives β₁ = 3 in the shared-intersection projection, one class per block.

B5 is also the PI's preferred candidate. Acquisition approval is still pending.

**Fallback: corridor A1**, 18 directed roads on 9 streets around Jalan Ciumbuleuit, Gunung Agung, Gunung Kareumbi and Rancabentang (two blocks, β₁ = 2).

**Measure the five streets of block B1 together, in both directions.** These are Halmahera, Martadinata (east), Banda (north) and two segments of Ambon. If one street has no usable value in either direction, B1 cannot be observed in that window.

This shows that the sample *could* reveal a congestion cycle. Whether one exists must come from the measurements. The PI approves the corridor and schedule before collection.

![Proposed corridors](../../results/figures/sampling_corridors.svg)

## Reproduce

```bash
pip install -e ".[dev]"
python scripts/design_bandung_sampling.py    # under a minute
ruff check src tests scripts && pytest -q
```

Source: `bandung_itb_rect_with_dynamic.graphml.xml.gz`, created 2026-02-07 with OSMnx 2.0.0, SHA-256 `57046d94c5bbd4e783e594bc3298b5c6592cd63bfa3a46ea6296d0d56b90c0f2`. The script stops if the hash differs.

| Artifact | Content |
|---|---|
| [`bandung_sampling.yaml`](../../config/bandung_sampling.yaml) | every rule, threshold and the schedule |
| [`sampling_candidates.csv`](../../results/tables/sampling_candidates.csv) | shortlist comparison |
| [`sampling_screening.csv`](../../results/tables/sampling_screening.csv) | all 277 candidates with pass/fail per gate |
| [`sampling_road_list.csv`](../../results/tables/sampling_road_list.csv) | directed `(u,v,key)`, geometry, role, priority, caveats |
| [`sampling_turns.csv`](../../results/tables/sampling_turns.csv) | each listed movement, with angle and legal status |
| [`sampling_schedule.csv`](../../results/tables/sampling_schedule.csv) | proposed passes |
| [`sampling_topology.json`](../../results/metrics/sampling_topology.json) | H₁ results, circuits, hashes, software, effort |
| [`sampling_missing_links.csv`](../../results/metrics/sampling_missing_links.csv) | removal tests |
| [`sampling_synthetic_intervals.csv`](../../results/metrics/sampling_synthetic_intervals.csv) | synthetic bars |

Columns are defined in the [data dictionary](../data_dictionary.md#connected-sampling-outputs).

## How the shortlist was made

Selection used OSM geometry and tags. From E00 it used only whether a road passed QC, never its stress.

1. **Eligible streets.** Trunk to residential class, no restricted access tag, no roundabout, no parallel road in the same direction, and at least 50 m long. E00 sampled nothing shorter, so QC success below 50 m is unknown. This leaves 11,966 streets.
2. **Candidates.** Three routes between one entry and one exit that share no other node, forming two circuits of at least four streets. Three-street blocks are excluded because the triangle is filled. This gives 277 candidates.
3. **Gates.** Five candidates passed all of these:

| Gate | Failed (overlapping) | Why it matters |
|---|---|---|
| At least two routes mostly on through roads | 219 | otherwise the "alternative" runs through housing streets |
| Slowest route at most 4× the fastest | 164 | 4.0 was the median static detour in the E06 pilot; fails if a direction is missing |
| Each block at least 1 ha | 90 | removes trivial blocks |
| Every street two-way in OSM | 77 | all routes usable both ways; also removes divided roads drawn as one-way pairs |
| Compact block shape | 23 | removes slivers between carriageways |
| At most 30 directed roads | 13 | keeps one pass short |
| No crossing without a shared node | 0 | would mark a flyover or underpass |
| At least one street circuit in the shared-intersection complex | 0 | the exact road list must support H₁ after triangles are filled |

4. **Merge.** Four of the five overlap around Jalan Ambon. Their union passed the same gates and was added as B5. The shortlist therefore has six entries in two areas.
5. **Choice.** Highest chance that at least one full circuit passes QC, then fewer roads. The fallback is the best candidate in another area.

**Topology gate.** Only the shared-intersection projection decides eligibility. Directed movement is reported as a diagnostic. An earlier version also required a movement street circuit, but only after shortlisting:

| Candidates | Movement also required | Shared intersection only |
|---|---|---|
| Enumerated | 277 | 277 |
| Admitted by the topology rule alone | 266 | 277 |
| Passing every gate, before grouping | 5 | 5 |
| Shortlist after grouping and merging | 6 (A1, B1–B5) | 6 (A1, B1–B5) |
| Recommended / fallback | B5 / A1 | B5 / A1 |

The 11 extra candidates all contain one-way streets and fail the two-way and route-ratio gates. The change cannot affect a fully two-way list: each of its circuits is complete in both directions, so both projections have the same street-circuit rank.

**The through-road gate drives this result.** It is the only failed gate for 68 candidates, whose routes run mainly on residential-class streets. The thresholds are design judgements made after exploring the snapshot, and were not preregistered.

| | A1 fallback | B1 | B2 | B3 | B4 | **B5 recommended** |
|---|---|---|---|---|---|---|
| Streets / directed roads | 9 / 18 | 9 / 18 | 9 / 18 | 10 / 20 | 11 / 22 | **12 / 24** |
| Blocks | 2 | 2 | 2 | 2 | 2 | **3** |
| β₁ shared intersection | 2 | 2 | 2 | 2 | 2 | **3** |
| β₁ directed movement | 7 | 7 | 7 | 7 | 7 | **13** |
| … of which street circuits | 2 | 2 | 2 | 2 | 2 | **3** |
| Slowest / fastest route | 2.7 | 3.9 | 2.7 | 3.0 | 3.6 | **2.7** |
| β₁ (shared) after losing any one street | 1 | 1 | 1 | 1 | 1 | **2** |
| Street pairs whose loss leaves no circuit | 24 / 36 | 26 / 36 | 24 / 36 | 31 / 45 | 39 / 55 | **0 / 66** |
| Chance of a full circuit, shared intersection | 0.97 | 0.96 | 0.97 | 0.96 | 0.95 | **0.99** |
| Chance of a full one-direction loop | 0.78 | 0.75 | 0.78 | 0.71 | 0.64 | **0.88** |
| Requests: per pass / campaign | 18 / 1,728 | 18 / 1,728 | 18 / 1,728 | 20 / 1,920 | 22 / 2,112 | **24 / 2,304** |

The chances assume each road passes QC independently with probability 0.8, the E00 share. They are planning figures, not forecasts. No listed road was sampled in E00.

### Routes

- **B5:** entry at Ambon/Halmahera (`1857128511`), exit at Martadinata/Halmahera (`2520649156`). Route 1 goes west by Ambon, Ternate and Martadinata. Route 2 is Halmahera. Route 3 goes east by Ambon, Banda and Martadinata. Saparua, Aceh and southern Banda add block B3.
- **A1:** entry at Kareumbi/Rancabentang (`479720019`), exit at Gunung Agung/Rancabentang (`479720022`). Route 1 goes west by Kareumbi, Ciumbuleuit and Gunung Agung. Route 2 is the four-segment eastern alternative by Kareumbi, Rancabentang and Gunung Agung, through `479720017`, `479720015` and `5867480754`. Route 3 is the direct Rancabentang segment `(479720019, 479720022, 0)`.

Route numbers match `route_role` in the road list and `routes` in the topology file. Use those fields when collecting.

## Road and turn conventions

- **Projections:** unchanged from E06. Shared intersection joins roads with a common endpoint. Directed movement joins `(u,v,k)→(v,w,l)`, excludes U-turns (`w = u`) and is weakly symmetrized.
- **Turns:** all movements between listed roads (36 in B5, 24 in A1) are inferred from OSM direction. **None is verified as legal**, because the snapshot has no turn restrictions. None turns by more than 150°.
- **Divided and parallel roads:** none in the shortlist. Parallel roads in one direction would collapse to one street and add no circuit.
- **Grade separation:** no listed road crosses another road without a shared node, and none is tagged as a bridge. An untagged, unmapped structure would not be detected.
- **Direction:** OSM codes every listed street as two-way. Check this on site first. If a street is now one-way, its opposite road will probably fail route QC.

## Worked example: block B1 of corridor B5

1. **Circuit.** Ambon → Halmahera → Martadinata → Banda, 5 streets, 2.3 ha:

| Step | Road `(u,v,key)` | Street | Length |
|---|---|---|---|
| 1 | `(1849525862, 5852587375, 0)` | Jalan Ambon | 61 m |
| 2 | `(5852587375, 1857128511, 0)` | Jalan Ambon | 78 m |
| 3 | `(1857128511, 2520649156, 0)` | Jalan Halmahera | 169 m |
| 4 | `(2520649156, 11727886518, 0)` | Jalan L.L. RE. Martadinata | 160 m |
| 5 | `(11727886518, 1849525862, 0)` | Jalan Banda | 140 m |

2. **Continuity.** Each road starts at the node where the previous one ends, and the last returns to the first. The loop is continuous in OSM direction. Legal turns are unverified.
3. **Graph.** These five roads give 5 vertices and 5 adjacencies in both projections: one component, cycle rank 1, no triangles, so **β₁ = 1**.
4. **Synthetic stress.** Every road gets ln 2 = 0.693 (twice the reference time) inside the E06 window [0, ln 10]. The bar runs from 0.693 to 0.
5. **Removal.** Removing any one of the five roads gives β₁ = 0 in both projections.
6. **Full list.** All 24 roads have 84 shared-intersection adjacencies, cycle rank 61 and 104 triangles. Filling the triangles leaves **β₁ = 3**.

## Reading the movement projection

Its β₁ of 13 for B5 does not mean 13 street blocks. The split below is exact over GF(2):

| Source | B5 | A1 | Meaning |
|---|---|---|---|
| Junction-local | 4 | 2 | cycles among turns at one three-way junction |
| Out-and-back | 6 | 3 | loops that leave a junction and return along the same streets |
| Street circuits | 3 | 2 | classes that survive in the shared-intersection complex |

**Shared intersection is the qualifying projection**, because all of its H₁ here comes from street blocks. The movement result is a diagnostic and should be reported with this split. The movement graph is contained in the shared one, so a class counts as a street circuit when it stays nonzero there.

## Missing links

| Removed from B5 | β₁ shared | β₁ movement (street circuits) | Block B1 |
|---|---|---|---|
| Nothing | 3 | 13 (3) | both directions intact |
| One directed B1 road | 3 | 10 or 11 (3) | one directed loop lost, the other intact |
| Any one street, both directions | 2 | 7, 9 or 11 (2) | lost if the street is in B1 |
| Any two streets | at least 1 | not tested | – |

- **Priority 1:** the ten directed roads of B1. Each of its streets is needed.
- **Most important streets:** Halmahera and the three Ambon segments between Saparua and Banda. Each borders two blocks.
- **Replacement:** if a B1 street fails, another circuit remains. Losing Halmahera merges B1 and B2 into one larger circuit. Use B2 if B1 fails elsewhere.

## Proposed measurement

**Preflight first.** In E00, 79 of 100 roads passed QC in all 21 states, 20 never passed and one passed twice. Failure is a property of the road, so repeats will rarely rescue one. Send two passes (48 requests), one peak and one off-peak. Proceed if every B1 street has at least one usable direction, which is what the qualifying projection needs. Otherwise use another complete B5 circuit, then A1. Record whether a full one-direction loop is also available, as a diagnostic.

| Item | Proposal |
|---|---|
| Days | Tuesday to Thursday for 4 weeks, 12–14 January to 2–4 February 2027 |
| Windows | 07:00 peak with 10:00 off-peak; 17:00 peak with 21:00 off-peak (WIB) |
| Repeats | 2 passes per window, 15 minutes apart; each pass finished within 5 minutes |
| Effort | 48 requests per window, 192 per day, 2,304 in total plus 48 preflight |

- **Calendar.** These dates avoid the [official holidays](https://setneg.go.id/baca/index/inilah_skb_3_menteri_libur_nasional_dan_cuti_bersama_2027) of 5 January and 5–6 February. If approval comes later, start on 30 March, after Idulfitri and the 25–26 March holidays. Ramadan would fall roughly between those periods; its official start is not yet set. Check local school holidays.
- **Comparability.** Peak hours match E00. The off-peak hours are new and assumed quieter. The E00 01:00 state is not repeated.
- **Identity.** Keep the E00 columns, one row per `(u, v, key, timestamp_label)`. Labels include date, window and pass, because E00 QC rejects duplicate labels.
- **Live queries.** Record the actual request time and query for departure now. The pilot could not tell whether E00 values were measurements or forecasts.
- **QC.** Apply `apply_observation_qc` with the E00 range 0.7–1.5 and keep every rejected row with its reason. Also save the returned route, if allowed, to confirm it follows the listed road.
- **Failures.** Retry technical errors within the pass. Do not re-query a value because it failed QC.
- **Missing roads.** Leave them missing. Do not impute them to complete a circuit. Compare windows on the roads accepted in both, since a missing road changes β₁ by itself.

## Limitations

- **Equal stress is the best case.** A measured H₁ bar needs every street of a circuit above the threshold at once, so the least congested street sets the limit. Off-peak H₁ may well be zero.
- Three blocks in one neighbourhood are one case study. They cannot support held-out corridor tests (E09) or city-wide claims.
- 48 passes per regime are not independent: passes, windows and days are correlated.
- Short roads have coarse times. If Google times are whole seconds, rounding alone is about ±6% on the shortest B5 road (8.3 s reference) and ±9% on A1 (5.5 s).
- Traffic can use streets outside the list. Closure impacts need the wider network.
- "Through road" follows OSM class, which may not match actual use. OSM may also have changed since February 2026.
- Provider quota, cost and terms of use were not checked.

## Decisions for the PI

1. Approve B5, the preferred candidate, for acquisition?
2. Approve the dates, windows and two passes, subject to the preflight?
