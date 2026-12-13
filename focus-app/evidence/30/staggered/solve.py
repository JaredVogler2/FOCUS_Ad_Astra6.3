"""Two plans for a small per-line load on 50 synthetic aircraft, separate from the stress measurement."""

from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.codec import canonical_bytes
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.engine import benchmark
from focus.engine.max.optimizer import sweep_trial
from focus.native import _trial_kernel
from focus.simulation.benchmark_receipts import fleet_counts, provenance
from tests.unit.test_decoder import _admit


def measure():
    started = perf_counter_ns()
    origin = provenance()
    fleet = build_fleet(
        FleetSpec(
            aircraft=50, baseline_tasks=64, rework_tasks=40, release_lead_days=30, horizon_days=90
        )
    )
    population = fleet.inventory_summary()
    with TemporaryDirectory() as folder:
        snapshot = _admit(Path(folder), fleet).snapshot
    counts = fleet_counts(snapshot)
    assert (
        counts["aircraft"] == 50 and counts["open_jobs"] == counts["all_jobs"] == population["all_jobs"]
    )
    assert set(snapshot.census.lines) == set(fleet.aircraft)
    timings = {"fixture_admit_rebuild": (perf_counter_ns() - started) // 1_000_000}
    plans = {}
    for purpose in ("EXECUTABLE", "FORECAST"):
        with sweep_trial.enabled(_trial_kernel()) as stats:
            detail = benchmark._schedule(snapshot, purpose, False, 0, fleet.seed, template=False)
        assert stats.calls["rust"] > 0
        assert detail["valid"] and detail["inventory_complete"] and detail["coverage_nonzero"]
        assert not detail["required_skips"] and not detail["violations"]
        assert detail["dispositions"] == counts["all_jobs"]
        timings[purpose] = detail["elapsed_ms"]
        plans[purpose] = {
            "rust_start_sweeps": stats.calls["rust"],
            "reference_plan_receipt": detail,
        }
    timings["through_forecast"] = (perf_counter_ns() - started) // 1_000_000
    print(
        canonical_bytes(
            {
                **origin,
                "synthetic": True,
                "scope": "Reduced released work only, 64 baseline and 40 rework per line. No SQL or publication.",
                "seed": fleet.seed,
                "cut": snapshot.cutoff,
                "snapshot_id": snapshot.id,
                "timings_ms": timings,
                "peak_rss_kib": benchmark._peak_rss_kib(),
                "fleet": counts,
                "inventory": population,
                "plans": plans,
            }
        ).decode()
    )


if __name__ == "__main__":
    measure()
