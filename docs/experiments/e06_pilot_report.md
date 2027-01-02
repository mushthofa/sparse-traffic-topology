# E06 pilot: does the Bandung sample support measured congestion cycles?

Issue [#7](https://github.com/mushthofa/sparse-traffic-topology/issues/7) · scope: [roadmap at a6cc991](https://github.com/mushthofa/sparse-traffic-topology/blob/a6cc9912bc350fd3406ac51b4ef180d27496e448/docs/research/roadmap.md)

## Answer

**No. The accepted measurements contain no congestion cycle in any of the 21 states, and this sample could not have shown one.** No two of the 100 sampled roads share an intersection, so there is no adjacency between measured roads in either projection. The result does not depend on the QC profile, the clipping window, or how congested the roads were.

**Adding the imputed values produces H1 in all 21 states, but those cycles describe the street layout.** The existing model assigns one number per state to every unsampled road. In the primary projection, TP1 is exactly 414 (loops in the corridor's street layout) times that number. The measured scores do not affect it.

**Recommendation: collect targeted data before full E06, or narrow the empirical claim.** The PI decides.

| Domain and view | Projection | H1-positive states | Positive H1 bars | TP1 range |
|---|---|---|---|---|
| Full network, observed | shared intersection | 0 / 21 | 0 | 0 |
| Full network, observed | directed movement | 0 / 21 | 0 | 0 |
| Corridor, observed (A) | shared intersection | 0 / 21 | 0 | 0 |
| Corridor, observed (A) | directed movement | 0 / 21 | 0 | 0 |
| Corridor, observed + imputed (B) | shared intersection | 21 / 21 | 414 | 160.37–212.91 |
| Corridor, observed + imputed (B) | directed movement | 21 / 21 | 3,908–3,911 | 1,513.62–2,009.41 |

TP is in natural-log units of travel time over OSM reference time. All 126 views were computed; none was empty or failed.

## Reproduce

```bash
pip install -e ".[dev]"
python scripts/audit_e06_bandung.py                 # full audit, under a minute
python scripts/audit_e06_bandung.py --domain-only   # corridor definition only
ruff check src tests scripts && pytest -q
```

| Artifact | Content |
|---|---|
| [`config/e06_bandung.yaml`](../../config/e06_bandung.yaml) | masking, projections, window, corridor rule |
| [`e06_pilot_state_support.csv`](../../results/tables/e06_pilot_state_support.csv) | one row per state × domain × projection × view ([dictionary](../data_dictionary.md#e06-pilot-outputs)) |
| [`e06_pilot_road_support.csv`](../../results/tables/e06_pilot_road_support.csv) | alternatives, isolation and temporal variation of each sampled road |
| [`e06_pilot_audit.json`](../../results/metrics/e06_pilot_audit.json) | hashes, software, reconciliation, joins, fixtures, traces, summaries |
| [`e06_pilot_intervals.csv`](../../results/metrics/e06_pilot_intervals.csv) | every positive H0/H1 bar, with multiplicity |
| [`e06_pilot_domain.json`](../../results/metrics/e06_pilot_domain.json) | corridor rule, boundary and road IDs |
| [`e06_pilot_support.svg`](../../results/figures/e06_pilot_support.svg) | support map |

![Observation support map](../../results/figures/e06_pilot_support.svg)

## Inputs and reconciliation

- Recomputing E00 from the raw samples reproduces the archived table: 2,100 records, **1,661 accepted, 439 excluded**, 100 roads, 21 states.
- Exclusions: 313 route ratio above 1.5, 105 below 0.7, and 21 from one self-loop that also has zero distance and time.
- 80 roads are ever accepted: 79 in all 21 states, and one only in `wed_07` and `fri_07`.
- The OSM graph and dynamic table hold the same 58,199 directed roads. All 2,100 sampled road-states match on `(u, v, key, state)`. No coordinates are missing.
- The network has 64 self-loops, 379 node pairs with parallel roads, and 53,810 roads with a reverse. No sampled road has its reverse sampled.
- **All 439 excluded road-states have no model value.** The dynamic table repeats the rejected Google value there. This audit treats them as unavailable.

## Method choices

**Projections.** The primary graph joins directed roads that share an endpoint, so direction is lost. The secondary graph joins consecutive movements `(u,v,k)→(v,w,l)`, forbids immediate U-turns (`w = u`), and is weakly symmetrized. Legal turn restrictions are unknown.

**Filtration.** Roads activate in descending log-stress and ties enter together. H0/H1 are computed on the flag complex over GF(2). The common window is [0, ln 10]. At 0 the Google time equals the OSM reference; ln 10 lies above the largest accepted score (2.200). Bars alive at 0 are clipped there and flagged essential. The window excludes 154 accepted measurements with negative stress.

**Corridor.** A 2.5 km square is centred on an always-accepted road, chosen to contain the most always-accepted roads. It holds 7; the runner-up holds 6. The side is the smallest of five scanned (1.0, 1.5, 2.0, 2.5, 3.0 km) with a unique best window. The corridor is reproducible from geography and QC coverage alone. Its configuration and membership were committed before the Bandung PH results were committed. Git history establishes this commit order (`327faaa`, then `b2a58a5`). The timing of the first local run or exploratory inspection remains unverified.

**Correction after the first run.** Recomputing imputed stress as `log(time / reference)` introduced differences near 1e-16 that split tied roads and created spurious bars. Scores now use the stored multiplier, with a regression test. The corridor, window and rules did not change.

## One state from QC to H1: `mon_17`, corridor

1. The corridor has 4,774 directed roads: 8 sampled and 4,766 unsampled.
2. QC accepts 7 sampled roads. Road `(5460962209, 4116932146, 0)` is excluded: Google's route is 14.9 times the OSM length.
3. Example of an accepted road: `(4681201089, 4681201088, 0)` takes 47 s against a 25.22 s reference, so its stress is ln(47 / 25.22) = 0.6226.
4. Five accepted roads have stress of at least 0: 0.6226, 0.5215, 0.4589, 0.2470 and 0.0515. The other two are faster than the reference.
5. **View A:** the five roads have no adjacency. They form five components, TP0 = 1.9015, cycle rank 0 and **TP1 = 0**.
6. **View B:** 4,758 unsampled roads enter together at 0.4989. Eight self-loops and the excluded road have no value. Of 4,763 active roads, 99.9% are imputed.
7. The raw cycle rank is 15,128. Filling triangles leaves 414 H1 bars, all from 0.4989 to 0, so **TP1 = 414 × 0.4989 = 206.54**.

## What imputation changes

A and B share the same boundary, but B adds roads as well as values. The difference is therefore a joint coverage-and-imputation effect.

- **The imputed field has no spatial variation.** Its within-state range is 0. TP1 differences between states in the primary projection only rescale one constant.
- **Every H1 bar in the primary mixed view is born at the imputed level.** None can be called a measured cycle.
- **Any cycle in B is at least half imputed**, because no two measured roads are adjacent.
- In the directed-movement view a few bars are born at measured scores (8 of 3,911 in `mon_17`), but each still needs imputed neighbours.

**The movement projection admits junction-local cycles, including cycles that do not correspond to a physical street block.** One isolated two-way four-leg intersection already gives five H1 bars, with no street block present. Its H1 should not be read as alternative routes without a different complex or turn model.

## Where the support is, and what is missing

- The map shows accepted roads spread across the study area. The median accepted road is 14.5 streets from the next one.
- A uniform random sample of 100 roads would be expected to contain only 0.67 adjacent pairs. Finding none is unsurprising; more random sampling is an inefficient fix.
- 48 of the 80 accepted roads have the same stress in every accepted state, which limits any peak/off-peak analysis (RQ2).
- No accepted full-network scores tie. All active imputed roads tie.
- 53 of 80 accepted roads have another directed route if closed, with a median static detour of 4.0 times the road's own OSM time. The other 27 have none in this graph.

**Candidate corridors.** For 18 accepted roads, three more streets would complete a four-street loop, and all 18 have a directed alternative. Four of these also vary over time. Inside the audited corridor, roads `(2255977972, 2255977947, 0)` and `(2255977974, 2255977984, 0)` are one street apart, which makes that area a natural place to start.

**To select OD pairs later**, the team needs a connected measured domain, OD points outside the closed road, verified turn restrictions, and demand weights or an explicit uniform-weight assumption.

## Limitations

- **"Observed" may mean predicted by Google.** `mon_01` was queried for 8 June although labelled 1 June, while the other 20 states match their labels. This pattern would fit requests for future departure times. The repository does not settle it.
- The origin of the imputed constant is undocumented. Simple means and medians of the sample do not reproduce it, so its use of rejected measurements cannot be ruled out.
- "Reference time" is the OSM travel time, not verified free flow.
- The corridor result describes one window. The zero for measured roads covers the whole sample.
- Detours use fixed OSM times and are not closure-impact estimates.
- `quality.py` has an unused constant, `QC_RATIO_PROFILES`, that calls 0.5–2.0 "moderate". This audit uses the configured E00 range, 0.7–1.5.

## Options for the PI

1. **Collect targeted data (recommended).** Choose one compact area and measure every directed road on complete street blocks. At the current acceptance rate of about 79%, all four roads of a one-way block would pass only about 39% of the time if failures were independent, so plan for repeats. Rerun this audit before starting full E06.
2. **Narrow the claim.** Keep the mathematical results and controls, and present Bandung as a documented case of insufficient support.
3. **Proceed conditionally on imputation.** Not supported with the current model, because a constant field cannot locate congestion. This needs a spatially varying, validated reconstruction (E02–E05).
