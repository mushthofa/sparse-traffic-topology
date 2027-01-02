# Experiment registry

The [post-DR-02 roadmap](research/roadmap.md) defines execution order and acceptance criteria. E00–E01 are complete. E02–E05 are deferred unless the feasibility audit identifies a data need. Begin with the E06 Bandung observation-support pilot, then proceed through E07–E11 following PI review. RQ1 and RQ3 are primary. RQ2 supports interpretation across traffic regimes.

| ID | Experiment | Primary outputs |
|---|---|---|
| E00 | Bandung data audit + route QC | QC table, exclusion report, distributions |
| E01 | METR-LA sparse-observation benchmark preparation | source/graph audit, chronological partitions, nested sensor masks, evaluation contract |
| E02 | Bandung baseline reconstruction | Model-A benchmark metrics |
| E03 | Graph reconstruction CV | MAE/RMSE/R2 by sample density |
| E04 | Spatial-block / road-class CV | generalization metrics |
| E05 | Topology fidelity under sparse sensing | diagram distances, Betti curves, pTHI error |
| E06 pilot | Bandung observed-support audit ([report](experiments/e06_pilot_report.md)); merged in [PR #8](https://github.com/mushthofa/sparse-traffic-topology/pull/8) | state support table, intervals, support map |
| Sampling design | Connected Bandung corridors for future measurement ([report](experiments/bandung_sampling_design.md)); merged in [PR #11](https://github.com/mushthofa/sparse-traffic-topology/pull/11) | candidate table, road list, synthetic H1, missing-link tests, schedule |
| B5 preflight | Two-pass check of road measurements and B1 coverage ([protocol](experiments/b5_preflight_protocol.md)); not run, awaiting PI decisions | query plan, OSM check, observation and coverage tables |
| E06 | Bandung 21-state persistent topology | D0/D1, TP0/TP1, pTHI, distance matrix |
| E07 | Topological road criticality | C_topo rankings/maps |
| E08 | Blockage validation | OD delay, efficiency loss, rank metrics |
| E09 | Incremental-value models | CV gain from adding C_topo |
| E10 | Sensitivity / ablation | robustness tables |
| E11 | Publication regeneration | final figures/tables |

## Active milestone

**B5 preflight** — prepared for [Issue #10](https://github.com/mushthofa/sparse-traffic-topology/issues/10) after the sampling design. No request has been sent. It needs PI decisions on provider terms, date, budget and retry cap. Record those decisions and the next action here.

Every experiment must save its configuration, seed, metrics, and software version information.
