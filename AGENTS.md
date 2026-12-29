# AGENTS.md — Research Repository Instructions

## Mission
Study when persistent congestion topology adds information about road-segment closure impacts in Bandung. RQ1 and RQ3 are primary; RQ2 supports interpretation across traffic regimes. METR-LA supports controlled observation studies.

Use the [research roadmap](docs/research/roadmap.md) for scientific scope and the [experiment registry](docs/experiment_registry.md) for the active issue. Claude Code implements the issue. Codex designs technical contracts and independently reviews all Claude changes at a recorded SHA. ChatGPT evaluates scientific conclusions. The PI decides acceptance and merge. Record evidence and decisions on the issue or PR; recheck affected findings after revisions.

## Non-negotiable rules
1. **Never modify files under `data/raw/`.** Treat them as immutable evidence.
2. Put reusable logic in `src/traffic_thi/`; notebooks should orchestrate and visualize only.
3. Every experiment must save machine-readable metrics to `results/metrics/` and publication tables/figures to `results/tables/` and `results/figures/`.
4. Use deterministic random seeds unless an experiment explicitly studies stochasticity.
5. Do not silently drop observations. QC exclusions must be reported with counts and reasons.
6. Preserve directed OSM edge identity `(u, v, key)` throughout the pipeline.
7. Separate observed Google values from imputed/reconstructed values with explicit provenance fields.
8. Never commit credentials or API keys.
9. Add or update tests when changing mathematical/reconstruction logic.
10. Before claiming a result in the paper, ensure it is produced by a committed script/notebook and saved in `results/`.

## Mathematical conventions
- Physical road graph: `G_R=(V,E)`.
- Road-segment interaction/line graph: `H=L(G_R)`; preserve directed form for propagation and explicitly document any symmetrization used for clique-complex PH.
- Baseline OSM edge travel time: `b_e`.
- Google-observed time: `g_{e,t}`.
- Preferred stress variable: `y_{e,t}=log(g_{e,t}/b_e)` after QC.
- Reconstruction field: `X in R^{|E| x T}`.
- Compute persistence diagrams before scalar summaries such as pTHI.
- Report `TP_0`, `TP_1` separately in addition to any weighted pTHI.
- Topological criticality should preferentially use persistence-diagram distance under edge/segment perturbation; delta-pTHI is secondary.

## Coding style
- Python 3.11+.
- Type hints for public functions.
- Small pure functions where practical.
- `ruff` for linting/formatting, `pytest` for tests.
- Use pandas/NumPy/SciPy/NetworkX for data/graph work; GUDHI for PH unless a benchmark justifies another library.
- Avoid notebook-only helper functions.

## Generated artifacts

- Do not include new binary-generated artifacts in routine PRs unless explicitly requested.
- Prefer CSV/JSON for tabular experiment results.
- Prefer SVG for reviewable figures where practical.
- Keep committed Jupyter notebooks free of execution outputs.
- Parquet, PNG, PDF, checkpoints, and other binary outputs should be reproducible from committed code/config and stored as external/CI artifacts or Git LFS when required.

## Before finishing any task
Run:

```bash
ruff check src tests scripts
pytest -q
```

If dependencies or commands change, update `README.md` and `pyproject.toml`.
