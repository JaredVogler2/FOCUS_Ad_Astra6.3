"""Reconcile synthetic full-volume SQL deadline misses separately from accepted runs."""

from pathlib import Path

from focus.codec import strict_loads
from focus.simulation import snapshot_timing
from focus.simulation.benchmark_receipts import frame_counts_valid
from focus.simulation.release_window import expected
from focus.simulation.scheduler_benchmark import ACQUISITION_STAGES

HERE = Path(__file__).resolve().parent


def inspect(path, *, detailed):
    doc = strict_loads(path.read_bytes())
    progress = doc["progress"]
    if not (
        doc["kind"] == "benchmark_failure"
        and doc["synthetic"] is True
        and doc["dirty"] is False
        and doc["suite"] == "pipeline"
        and doc["workload"] == "dated"
        and doc["aircraft"] == 50
        and doc["passed"] is False
        and doc["reason"] == ("SQL_UNAVAILABLE" if detailed else "BENCHMARK_TIMEOUT")
        and doc["runtime_limit_seconds"] == 900
        and doc["decision_digest"] is doc["validity"] is doc["fleet_counts"] is None
        and doc["stage"] == progress["stage"] == "acquire_admit"
        and progress["sample"] == 0
        and progress["completed_samples"] == []
        and not any(v is not None for v in doc["stages_ms"].values())
        and doc["elapsed_ms"] >= progress["setup_ms"] + 900_000
        and doc["peak_rss_mb"]["source"] == progress["peak_rss_mb"]["source"] > 0
    ):
        raise ValueError("Unexpected SQL deadline evidence")
    intervals = progress.get("acquisition_stages_ms", {})
    if detailed:
        prefix = ACQUISITION_STAGES[: len(intervals)]
        if not (
            progress["replica_released_jobs"] == expected(50, dated=True)["visible_jobs"]
            and prefix
            and intervals.keys() == set(prefix)
            and progress["last_completed_acquisition_stage"] == prefix[-1]
            and all(type(ms) is int and ms >= 0 for ms in intervals.values())
            and sum(intervals.values()) <= 900_000 <= progress["elapsed_ms"]
        ):
            raise ValueError("Invalid SQL stage timing")
    elif intervals:
        raise ValueError("Unexpected partial timings on earlier build")
    return doc


def trials():
    docs = [
        inspect(HERE / name / "50/python.failure.json", detailed=i == 1)
        for i, name in enumerate(("pipeline-full", "pipeline-full-repeat"))
    ]
    first, second = docs
    if first["commit"] == second["commit"] or any(
        first[k] != second[k] for k in ("seed", "config", "policy", "experiment")
    ):
        raise ValueError("Mismatched SQL deadline trials")
    return docs


def native_trial(path=HERE / "pipeline-full-native/50/native.failure.json"):
    doc = inspect(path, detailed=True)
    detail = doc["progress"]
    prior = trials()[1]
    storage = detail["snapshot_storage"]
    frames = detail["source_frame_calls"]
    intervals = detail["acquisition_stages_ms"]
    if not (
        doc["commit"] != prior["commit"]
        and doc["config"] == dict(prior["config"], engine_requested="native")
        and all(doc[k] == prior[k] for k in ("seed", "policy", "experiment"))
        and doc["engine"]["requested"] == "native"
        and doc["engine"]["used"] == "python"
        and detail["sample_failure"] == "BENCHMARK_TIMEOUT"
        and detail["last_completed_acquisition_stage"] == "complete"
        and frame_counts_valid(frames)
        and frames["encode"] > 0
        and frames.get("json", 0) > 0
        and snapshot_timing.valid(storage, 900_000 - sum(intervals.values()))
        and storage["phase"] == "projections"
        and storage["acknowledged"]["focus.SnapshotJob"]["rows"] == detail["replica_released_jobs"]
        and storage["acknowledged"]["focus.SnapshotPhase"]["rows"] == 467005
        and 0 < storage["acknowledged"]["focus.SnapshotEdge"]["rows"] < 956932
    ):
        raise ValueError("Invalid partial SQL storage evidence")
    return doc


if __name__ == "__main__":
    for run in [*trials(), native_trial()]:
        detail = run["progress"]
        times = detail.get("acquisition_stages_ms", {})
        print(
            f"{run['commit'][:7]} missed 900 s during acquisition ({run['reason']}). "
            f"Setup {detail['setup_ms'] / 1000:.3f} s excluded. "
            f"Source RSS {detail['peak_rss_mb']['source']:,} MiB. "
            "No verified input, published plan or display."
        )
        if times:
            for step in ACQUISITION_STAGES:
                if step not in times:
                    break
                print(f"  {step} {times[step] / 1000:.3f} s")
            print(f"  Completed steps {sum(times.values()) / 1000:.3f} s.")
        if "snapshot_storage" in detail:
            storage = detail["snapshot_storage"]
            rows = storage["acknowledged"].values()
            print(f"  Storage before projections {sum(storage['completed_ms'].values()) / 1000:.3f} s")
            print(
                f"  {sum(r['rows'] for r in rows):,} rows acknowledged in "
                f"{sum(r['elapsed_ms'] for r in rows) / 1000:.3f} s, including "
                f"{sum(r['driver_ms'] for r in rows) / 1000:.3f} s in driver calls."
            )
