# Sparse Traffic Topology and Road Criticality

Reproducible research repository for sparse urban traffic reconstruction, persistent topology (THI/pTHI), and road vulnerability analysis using:

1. **METR-LA** as a controlled dense benchmark.
2. **Bandung Google Maps + OSM** as the sparse real-world case study.

## Core research question

When does persistent congestion topology add information about road-segment closure impacts beyond traffic intensity, percolation, and classical route redundancy?

## Repository layout

- `data/raw/` immutable source snapshots.
- `data/external/` third-party public benchmark files (METR-LA).
- `data/interim/` reproducible intermediate artifacts; not versioned.
- `data/processed/` final model-ready datasets; not versioned.
- `src/traffic_thi/` reusable research code.
- `notebooks/` thin experiment/report notebooks; logic should live in `src/`.
- `scripts/` command-line entry points for reproducible pipelines.
- `results/` saved metrics, tables, and publication figures.
- `paper/` LaTeX manuscript.
- `config/` experiment configuration.
- `tests/` unit and regression tests.

## Bandung data snapshot

The latest uploaded Bandung snapshot is stored in `data/raw/bandung/`:

- `sampled_edges.csv` — 100 sampled directed OSM edges.
- `google_edge_samples.csv` — 2,100 successful Google observations (100 edges × 21 time states).
- `full_dynamic_edges.csv.gz` — compressed dense dynamic edge table.
- `bandung_itb_rect_with_dynamic.graphml.xml.gz` — compressed dynamic OSMnx graph snapshot.

Raw files are immutable. Any cleaning, QC filtering, reconstruction, or topology transformation must write to `data/interim/` or `data/processed/`.

## Research stages

E00 and E01 provide the audited data foundations. The active paper follows the Bandung feasibility pilot (E06), segment criticality (E07), closure outcomes (E08), incremental value (E09), sensitivity (E10), and publication (E11). E02–E05 remain available for targeted reconstruction questions. See the [research roadmap](docs/research/roadmap.md) for scientific acceptance criteria and team responsibilities.

## Reproducibility rules

- No analysis depends on notebook execution order.
- Every experiment has a fixed random seed and a config file/CLI arguments.
- Every final figure/table must be regenerable from code.
- Never hand-edit generated CSVs, figures, or LaTeX result tables.
- API keys live in `.env` only and are never committed.
- Large derived data are reproducible outputs, not the canonical scientific record.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .venv\\Scripts\\Activate.ps1
pip install -e ".[dev]"
python scripts/audit_bandung.py
pytest
```

The E00 audit command reads, but never changes, the raw Bandung snapshot. It writes the
row-preserving `data/processed/bandung_observed_v1.csv`, publication-ready summaries to
`results/tables/`, machine-readable configuration and counts to `results/metrics/`, and
route-ratio and stress distributions as SVG files in `results/figures/`. Every excluded
observation has one or more explicit reasons; its directed `(u, v, key)` identity and
observed-data provenance remain in the output.

E00 reports both moderate (`0.7–1.5`) and strict (`0.8–1.25`) route-ratio QC profiles,
using the moderate profile for `bandung_observed_v1.csv`. It also checks raw-file hashes,
schema and edge/time-grid integrity, summarizes temporal log-stress variability, and
compares the sampled road-class distribution with all directed edges in the full snapshot.

See `AGENTS.md` for Codex/agent instructions and `docs/experiment_registry.md` for the planned experiment IDs.

## E01 METR-LA benchmark preparation

E01 implements local DCRNN HDF5/CSV ingestion, explicit graph-ID alignment and
quality audits, chronological 70/10/20 partitions, five nested sparse-sensor mask
repetitions, and algorithm-independent held-out metrics. It does not fit models.
The `tables` dependency reads the original pandas HDF5 format.

```bash
pip install -e ".[dev]"
# First obtain metr-la.h5 from the publisher-linked Drive folder (see documentation).
python scripts/download_metrla.py --measurements /absolute/path/to/metr-la.h5
python scripts/prepare_metr_la.py --config config/metr_la.yaml --trust-graph-pickle
python scripts/audit_metr_la.py --config config/metr_la.yaml --trust-graph-pickle
# Offline software demonstration with explicitly synthetic fixtures:
python scripts/prepare_metr_la.py --config config/metr_la_synthetic.yaml
python scripts/audit_metr_la.py --config config/metr_la_synthetic.yaml
```

See [the E01 benchmark contract](docs/metr_la_benchmark.md) for exact download
sources/checksums, trusted-file requirements, zero-speed/timezone policies, graph
semantics, Protocol A/B leakage rules, outputs, tests, and E02 candidates.
The real-data audit and benchmark cover 34,272 timestamps and 207 sensors.
Outputs prefixed with `e01_synthetic_` are separate software fixtures.
METR-LA covers instrumented sensors only. E00 outputs remain unchanged.

## E06 Bandung feasibility pilot

```bash
python scripts/audit_e06_bandung.py
```

The pilot audits whether accepted Bandung measurements support H1 analysis. They do not: no two
sampled roads share an intersection, so measured H1 is zero in all 21 states. See the
[pilot report](docs/experiments/e06_pilot_report.md) for the paired imputation comparison and options.

## Bandung connected sampling design

```bash
python scripts/design_bandung_sampling.py
```

Selects connected road lists for future measurement and checks, with equal synthetic stress, that
they could support H1. It collects no data. See the
[sampling design](docs/experiments/bandung_sampling_design.md) for the recommended corridor.

## B5 preflight

`python scripts/run_b5_preflight.py` plans two measurement passes and sends nothing. Live passes need
a recorded PI approval. See the [protocol](docs/experiments/b5_preflight_protocol.md).
