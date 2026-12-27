"""Recheck the prepared E01 reference archive and benchmark on real data only."""

import json
from pathlib import Path

import numpy as np

from traffic_thi.splits import permitted_measurements, protocol_masks, training_normalization


def main():
    if not __debug__:
        raise RuntimeError("Run without -O to enable validation")
    root = Path(__file__).resolve().parents[1]
    metrics = root / "results/metrics"
    manifest = json.loads((metrics / "e01_benchmark.json").read_text())
    audit = json.loads((metrics / "e01_audit.json").read_text())
    assert audit["prepared"] and not manifest["synthetic"]
    assert audit["source_sha256"] == manifest["source_sha256"]
    with np.load(root / "data/processed/metr-la/e01_evaluator_targets.npz") as data:
        x = data["targets"]
        ids = data["sensor_ids"]
        valid = data["valid"]
        times = data["timestamps"].astype("datetime64[s]")
    assert x.shape == (34272, 207) and np.all(np.diff(times) == np.timedelta64(5, "m"))
    assert ids.tolist() == manifest["sensor_ids"] == audit["alignment"]["source_graph_ids"]
    assert np.array_equal(valid, np.isfinite(x) & (x > 0))
    parts = {
        "train": slice(0, 23990),
        "validation": slice(23990, 27417),
        "test": slice(27417, 34272),
    }
    for name, sl in parts.items():
        record = manifest["partitions"][name]
        assert (record["start_inclusive"], record["stop_exclusive"]) == (sl.start, sl.stop)
    runs = manifest["runs"]
    assert len(runs) == 40
    seen = {}
    isolated = []
    for run in runs:
        seed, f, protocol = run["seed"], run["requested_observation_fraction"], run["protocol"]
        selected = set(run["observed_sensor_ids"])
        assert len(selected) == int(f * len(ids)) == run["observed_sensor_count"]
        assert set(ids) - selected == set(run["withheld_sensor_ids"])
        seen[seed, f, protocol] = selected
        obs = np.isin(ids, list(selected))
        inputs, held = protocol_masks(valid, obs, parts, protocol=protocol)
        for name, sl in parts.items():
            expected = valid[sl] if name == "train" and protocol == "B" else valid[sl] & obs
            assert np.array_equal(inputs[sl], expected)
            assert not np.any(held[name][: sl.start]) and not np.any(held[name][sl.stop :])
            assert np.array_equal(held[name][sl], valid[sl] & ~expected)
            assert expected.sum() == run["permitted_entries"][name]
            assert held[name].sum() == run["valid_heldout_entries"][name]
        altered = x.copy()
        altered[~inputs] = 99999
        assert np.array_equal(
            permitted_measurements(x, inputs),
            permitted_measurements(altered, inputs),
            equal_nan=True,
        )
        altered[parts["validation"].start :] = 88888
        assert training_normalization(altered, inputs, parts["train"]) == run["normalization"]
        if protocol == "A" and "717804" not in selected:
            isolated.append([seed, f])
    for seed in range(42, 47):
        prev = set()
        for f in (0.2, 0.4, 0.6, 0.8):
            assert prev < seen[seed, f, "A"] == seen[seed, f, "B"]
            prev = seen[seed, f, "A"]
    rates = valid.mean(axis=0)
    result = {
        "checked_runs": len(runs),
        "isolated_sensor_717804_hidden": isolated,
        "least_complete_sensor": str(ids[rates.argmin()]),
        "completeness_min_median_max": [rates.min(), np.median(rates), rates.max()],
        "sensors_below_90_percent": int((rates < 0.9).sum()),
        "invalid_fraction": {k: float((~valid[v]).mean()) for k, v in parts.items()},
        "no_valid_sensor_rows": {k: int((~valid[v].any(axis=1)).sum()) for k, v in parts.items()},
    }
    (metrics / "e01_review.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    main()
