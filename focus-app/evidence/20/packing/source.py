"""Prepare the same one-aircraft snapshot as the stage 19 capacity study."""

import json
from hashlib import sha256
from pathlib import Path
from resource import RLIMIT_AS, RUSAGE_SELF, getrusage, setrlimit
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

HERE = Path(__file__).resolve().parent
CACHE = HERE / "__pycache__"
INPUT = CACHE / "synthetic-snapshot.json"


def main():
    setrlimit(RLIMIT_AS, (1_950_000_000, 1_950_000_000))
    from focus.simulation.position_trial import load_position_cut
    from focus.simulation.production_workload import WorkloadProfile

    profile = WorkloadProfile(
        baseline_tasks=4500, rework_tasks=3000, open_rework_percent=100, network="interwoven"
    )
    timings = {}
    CACHE.mkdir(exist_ok=True)
    start = perf_counter_ns()
    cpu = process_time_ns()
    with TemporaryDirectory(dir=CACHE) as folder:
        snap = load_position_cut(Path(folder), 1, profile=profile, timings=timings)
        raw = snap.payload.raw
        if sha256(raw).hexdigest() != snap.content_sha:
            raise ValueError("SNAPSHOT_MISMATCH")
        INPUT.write_bytes(raw)
    record = {
        "synthetic": True,
        "snapshot_id": snap.id,
        "raw_bytes": len(raw),
        "raw_sha256": snap.content_sha,
        "source_run_id": snap.source_run_id,
        "profile": profile.parameters(),
        "counts": dict(snap.counts),
        "phase_count": len(snap.sections["phases"]),
        "edge_count": len(snap.sections["graph"].edges),
        "timing_ms": timings,
        "wall_ns": perf_counter_ns() - start,
        "cpu_ns": process_time_ns() - cpu,
        "peak_rss_kib": getrusage(RUSAGE_SELF).ru_maxrss,
    }
    text = json.dumps(record, indent=2, sort_keys=True)
    (HERE / "source.json").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
