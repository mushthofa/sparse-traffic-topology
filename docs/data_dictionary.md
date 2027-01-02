# Data dictionary (initial)

## Bandung Google samples
Expected key columns include:
- `edge_id`, `u`, `v`, `key`
- `timestamp_label`, `timestamp_iso`, `day_name`, `period`
- `osm_length_m`, `osm_time_s`
- `google_distance_m`, `google_time_s`
- `multiplier`, `status`, `source`

Derived analysis fields should never overwrite raw columns. Preferred additions include:
- `route_ratio = google_distance_m / osm_length_m`
- `route_confidence`
- `log_stress = log(google_time_s / osm_time_s)`
- explicit QC flags and exclusion reasons

## E00 audit output

`data/processed/bandung_observed_v1.csv` retains every source observation and adds:

- `route_ratio` and `route_confidence` (missing when either route length is non-positive)
- `log_stress` (missing when either travel time is non-positive)
- `qc_included`, a boolean inclusion decision
- `qc_exclusion_reasons`, a semicolon-delimited list that preserves overlapping reasons
- `value_provenance = observed_google`, distinguishing measurements from future imputed fields

The E00 soft route-consistency bounds come from `config/default.yaml`. Self-loops, invalid
lengths/times, non-OK statuses, duplicate directed-edge/time keys, and out-of-bound route
ratios are excluded explicitly; no row is dropped from the audit output.

`qc_profile` identifies the profile applied to the processed observations. The primary
`moderate` profile accepts route ratios from 0.7 through 1.5; the sensitivity report also
applies a `strict` range of 0.8 through 1.25. E00 additionally publishes integrity checks,
per-time-state log-stress summaries, and sampled-versus-population highway-class shares.

## E06 pilot outputs

`results/tables/e06_pilot_state_support.csv` is keyed by `state`, `domain`, `projection`, `view`.
`observed` uses accepted measurements only; `observed_plus_imputed` adds existing model values.
The full network is audited for `observed` only. All fractions state their denominator below.

| Column | Meaning |
|---|---|
| `status` | `computed`, or `empty` when no road is active; a failed view aborts the run |
| `n_domain_roads` | all directed roads in the domain, including self-loops; denominator of `fraction_domain_*` |
| `n_accepted`, `n_excluded`, `n_unsampled` | QC status; sums to `n_domain_roads` and is the same in both views |
| `n_self_loops` | roads with `u = v`; always without a usable value |
| `n_measured_values`, `n_imputed_values_used` | roads with a usable score in this view, before the threshold |
| `n_without_value_in_view` | roads with no score in this view; never treated as zero stress |
| `n_active_*` | roads with score at least `a`, by provenance; `fraction_active_imputed` uses `n_active_roads` |
| `n_active_adjacencies` | interaction-graph edges between active roads |
| `n_adjacencies_measured_measured`, `n_adjacencies_with_imputed` | those edges split by endpoint provenance |
| `score_min_active`, `score_max_active` | range of active scores; missing when no road is active |
| `n_distinct_active_scores`, `n_active_roads_in_ties`, `largest_tie_group` | exact floating-point ties among active roads; a tied road shares its score with at least one other |
| `components_at_a`, `cycle_rank_at_a`, `triangles_at_a` | components, raw graph cycle rank and triangles once all active roads have entered |
| `betti1_at_a` | H1 rank at `a` after filling triangles |
| `h0_positive_bars`, `h1_positive_bars` | clipped bars with positive length; tied births and deaths of zero length are not counted |
| `h1_essential_bars_at_a` | H1 bars still alive at `a`, clipped to end there |
| `h1_bars_born_at_imputed_level` | H1 bars whose birth equals an imputed score |
| `tp0`, `tp1` | summed clipped bar lengths, in natural-log travel-time ratio; `tp0` includes essential bars |
| `oracle_abs_error` | largest TP0/TP1 difference from an independent threshold integration |
| `h1_zero_reason` | why there is no positive H1: `no_active_roads`, `no_adjacent_active_roads`, `acyclic_interaction_graph` or `cycles_filled_or_zero_length`; blank when H1 exists |

`results/metrics/e06_pilot_intervals.csv` stores bars as `birth > death`, clipped to `[a, b]`, with
identical bars combined in `multiplicity`.

`results/tables/e06_pilot_road_support.csv` has one row per sampled road. `detour_time_s` is the
shortest OSM-reference path after deleting only that directed road. `extra_roads_for_loop` is the
fewest further streets needed for a chordless loop of at least four streets.
`streets_to_nearest_accepted_road` counts streets between the closest endpoints. Missing values
mean that no such path exists, or that the road is a self-loop.

## Connected sampling outputs

Design files for issue #10. Topology uses equal synthetic stress; no file contains a new traffic
measurement. `candidate` is the area letter plus a number. `(u, v, key)` is the directed OSM road.

`results/tables/sampling_candidates.csv` has one row per shortlisted candidate and
`sampling_screening.csv` one per enumerated candidate.

| Column | Meaning |
|---|---|
| `merged` | union of overlapping candidates that passed |
| `n_streets`, `n_directed_roads` | unordered node pairs, and directed roads on them |
| `n_blocks`, `min_block_area_ha`, `min_block_compactness` | independent street blocks; smallest area and 4πA/P², from node-to-node chords |
| `fastest_route_s`, `slowest_route_s`, `route_time_ratio` | OSM reference times over the three routes and both directions; ratio blank when a direction is missing |
| `*_components`, `*_adjacencies`, `*_cycle_rank`, `*_triangles`, `*_betti1` | interaction graph with every road active; `betti1` after filling triangles, over GF(2) |
| `*_junction_local` | H1 dimension spanned by cycles through one junction |
| `*_physical` | rank of the H1 map into the shared-intersection complex: street circuits; the directed-movement value is diagnostic |
| `*_connector` | remainder: loops out and back along the same streets |
| `street_pairs_whose_loss_leaves_no_circuit` | of `street_pairs`, those whose joint loss breaks every circuit |
| `p_any_circuit_shared_intersection` | chance that every street of some circuit has a usable direction |
| `p_any_complete_directed_strand` | chance that some circuit is complete in one direction; both assume independent road passes at the E00 rate |
| `gate_*`, `failed_gates` | screening result per rule; `gate_street_circuit` uses `shared_intersection_physical` only |
| `decision` | `recommended`, `fallback` or `not_selected` |

`sampling_road_list.csv`: `route_role` gives the route number and direction (`outbound` is entry to
exit). `blocks` names the street blocks. `measurement_priority` is 1 for the selected circuit.
`sampling_turns.csv`: `angle_deg` is positive to the left; `legal_status` is always
`inferred_from_osm_direction`. `sampling_schedule.csv`: one row per proposed pass.

`results/metrics/sampling_missing_links.csv`: `circuit_only` keeps one directed loop of the selected
circuit and `full_list` keeps every road. `forward_strand_intact` and `reverse_strand_intact` test the
selected circuit in each direction. `other_physical_support` counts other complete circuits.
`sampling_synthetic_intervals.csv`: clipped bars with `multiplicity`.

## B5 preflight outputs

`b5_preflight_observations_<pass>.csv` has one row per scheduled road, keyed by
`(u, v, key, timestamp_label)`, including errors and `unattempted` roads.

| Column | Meaning |
|---|---|
| `status` | `ok`, `no_route`, `malformed_response`, `http_<code>`, `connection_error`, `interrupted` or `unattempted` |
| `attempts`, `request_timestamp_iso` | attempts made, and time of the last one |
| `google_*`, `route_ratio`, `route_confidence`, `log_stress` | blank when `provider_values_stored` is false |
| `qc_included`, `qc_exclusion_reasons` | E00 QC, computed before restricted values are dropped |
| `route_alignment`, `route_alignment_reason` | `confirmed`, `mismatch` or `unverified`, independent of QC |
| `usable` | QC passed and alignment confirmed |

`b5_preflight_attempts_<pass>.csv` has one row per request, with `retry_reason` naming the failure
that caused a retry. `b5_preflight_b1_coverage.csv` has one row per pass and B1 segment;
`segment_usable` needs one usable direction. `b5_preflight_osm_check.csv`: `discrepancies` is blank
when direction, access, class and way membership are unchanged.
