"""Pinned before/after protected-break search, including full candidate checks."""

import gc
import hashlib
import importlib.util
import json
import os
import resource
import sys
from contextlib import chdir
from importlib import import_module
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = "5d2f9f924a41dfb5ee509f171c24cf9ad8d847a9"


def driver():
    # Reuse the earlier archive, isolated engine loader and paired proof checker.
    source = HERE.parent / "immediate_next/compare.py"
    spec = importlib.util.spec_from_file_location("paired", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.BASE = BASE
    return module


def timings(snapshot, searches):
    from focus.codec import content_sha256
    from focus.engine.max.optimizer import greedy

    harness = import_module("evidence.30.rank_next.compare")
    control = None
    attempts = {}
    rows = []
    for arm in [*searches, *harness.ABBA, *harness.ABBA]:
        with patch.object(greedy, "SlotSearch", searches[arm]):
            run = harness.forecast(snapshot)
            gc.collect()
            (cpu, wall), state = run()
            count = state.pop("attempts")
            if control is None:
                control = state
            assert state == control
            if arm not in attempts:
                attempts[arm] = count  # First visit per arm is warm-up.
            else:
                assert attempts[arm] == count
                rows.append({"arm": arm, "cpu_ns": cpu, "wall_ns": wall})
            del state, run
    return {
        "attempts": attempts,
        "placements": len(control["bookings"]),
        "state_sha256": content_sha256(control, stream=True),
        "samples": rows,
        "median_ns": {
            arm: {k: median(r[k] for r in rows if r["arm"] == arm) for k in ("cpu_ns", "wall_ns")}
            for arm in searches
        },
    }


def measure(root, harness):
    from focus.data.fullscale_fixture import FleetSpec, build_fleet
    from focus.data.snapshot_builder import build_snapshot
    from focus.engine.benchmark import _hardware, _peak_rss_kib
    from focus.engine.max.optimizer import slots, sweep_trial
    from focus.native import _trial_kernel
    from focus.simulation.benchmark_receipts import fleet_counts
    from tests.unit.test_fullscale_fixture import _read_and_admit

    assert Path(slots.__file__).resolve() == root / harness.SLOTS
    updated = harness.revised(harness.SLOTS)
    assert slots.choose_crew is updated.choose_crew
    searches = {"before": slots.SlotSearch, "after": updated.SlotSearch}
    kernel = _trial_kernel()
    assert kernel is not None
    cases = {}
    for mode, team_count in [("shared", 1), ("demand", None)]:
        spec = {
            "aircraft": 50,
            "baseline_tasks": 128,
            "rework_tasks": 80,
            "open_rework_percent": 30,
            "team_count": team_count,
            "horizon_days": 90,
            "release_lead_days": 30,
            "etrac_dates": "complete",
            "cs722_profile": True,
            "rework_weights": (1, 1, 4, 4),
            "seed": 2601027,
        }
        fixture = build_fleet(FleetSpec(**spec))
        snapshot = build_snapshot(_read_and_admit(fixture, root / mode))
        assert snapshot.namespace == "FIXTURE" and len(snapshot.census.lines) == 50
        print(mode, "forecast decoder", file=sys.stderr, flush=True)
        decoder = timings(snapshot, searches)
        print(mode, decoder["attempts"], decoder["median_ns"], file=sys.stderr, flush=True)
        with sweep_trial.enabled(kernel) as trial:
            paired = harness.paired(snapshot, searches, spec["seed"])
        proof = trial.receipt()
        assert proof["used"] == "native" and proof["fallbacks"] == 0
        cases[mode] = {
            "spec": spec,
            "fleet": fleet_counts(snapshot),
            "snapshot": snapshot.id,
            "policy_sha256": snapshot.policy.semantic_sha,
            "decoder_python": decoder,
            "full_native_trial": paired,
            "trial": proof,
        }
        del snapshot, fixture
        gc.collect()
        print(mode, "passed", file=sys.stderr, flush=True)
    return {"cases": cases, "hardware": _hardware(), "peak_rss_kib": _peak_rss_kib()}


def main():
    if not __debug__ or os.environ.get("PYTHONHASHSEED") != "42":
        raise RuntimeError("Use PYTHONHASHSEED=42 with assertions enabled")
    limit = 1200 << 20
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    paired = driver()
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        source = paired.extract(root)
        source["paired_driver_sha256"] = source.pop("driver_sha256")
        source["driver_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        # Crew selection and all other code stay pinned in both arms.
        assert source["before"][paired.CREW] == source["after"][paired.CREW]
        assert source["before"][paired.SLOTS] != source["after"][paired.SLOTS]
        sys.path.insert(0, str(root))
        with chdir(root):
            report = measure(root, paired)
    report.update(source=source, synthetic=True, hashseed=42, limit=limit)
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
