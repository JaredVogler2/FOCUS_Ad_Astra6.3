"""Compare direct typed packing and complete V1 bytes from a fresh, admitted synthetic line."""

import json
import os
import platform
import sys
from hashlib import sha256
from pathlib import Path
from resource import RLIMIT_AS, RUSAGE_SELF, getrusage, setrlimit
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

HERE = Path(__file__).resolve().parent
LIMIT = 1_950_000_000


def timed(fn, *args):
    wall = perf_counter_ns()
    cpu = process_time_ns()
    value = fn(*args)
    return value, {
        "wall_ns": perf_counter_ns() - wall,
        "cpu_ns": process_time_ns() - cpu,
        "peak_rss_kib_so_far": getrusage(RUSAGE_SELF).ru_maxrss,
    }


def admitted():
    from focus.data.fixture_store import FixtureStore
    from focus.data.source_store import Sources
    from focus.simulation.position_trial import load_position_cut
    from focus.simulation.production_workload import WorkloadProfile

    profile = WorkloadProfile(
        baseline_tasks=4500, rework_tasks=3000, open_rework_percent=100, network="interwoven"
    )
    times = {}
    cache = HERE / "__pycache__"
    cache.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=cache) as d:
        snap = load_position_cut(Path(d), 1, profile=profile, timings=times)
        run = Sources(FixtureStore(Path(d))).read_run(snap.source_run_id)
        ref = json.loads((HERE.parent / "packing" / "source.json").read_bytes())
        if not (
            run.id == ref["source_run_id"]
            and run.manifest_sha == snap.source_manifest_sha
            and snap.id == ref["snapshot_id"]
            and sha256(snap.payload.raw).hexdigest() == ref["raw_sha256"]
            and len(snap.payload.raw) == ref["raw_bytes"]
            and snap.counts == ref["counts"]
        ):
            raise ValueError("wrong source")
        return snap, run, times, profile.parameters()


def main():
    setrlimit(RLIMIT_AS, (LIMIT, LIMIT))
    os.nice(18)
    core = max(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {core})
    (snap, run, stages, profile), measurement = timed(admitted)
    from .codec_trial import experiment

    result = experiment(snap, run, timed)
    result.update(
        {
            "source_setup": measurement,
            "source_stages_ms": stages,
            "profile": profile,
            "python": sys.version,
            "cpu": platform.machine(),
            "one_core": core,
            "nice": os.nice(0),
            "address_space_limit": LIMIT,
            "synthetic": True,
        }
    )
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
