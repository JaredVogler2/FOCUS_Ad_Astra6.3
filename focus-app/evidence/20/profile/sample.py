"""Sample only the first two Stage 20 steps using independent synthetic fixture journals."""

from __future__ import annotations

import argparse
import json
import os
import resource
import signal
import subprocess
import sys
from collections import Counter
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, process_time
from unittest.mock import patch

LIMIT = 990_000_000
INTERVAL = 0.002
JOBS = (300, 1200, 2400)
CUT = "2026-10-26T09:40:00Z"
STEPS = ("acquire_admit", "schedule_executable")

# Count each matching stack once in each category. Categories can overlap.
CATEGORIES = {
    "codec": ("codec.py:canonical_bytes", "codec.py:strict_loads", "codec.py:canonical_chunks"),
    "fixture_store": ("fixture_store.py:",),
    "admission": ("snapshot_builder.py:admit",),
    "projection_manifest": ("projections.py:projection_manifest",),
    "snapshot_validation": ("snapshot_store.py:_validate",),
    "snapshot_read_and_rebuild": ("snapshot_store.py:for_run", "snapshot_builder.py:rebuild_from_run"),
    "candidate_projection": ("projections.py:project_candidate",),
    "decoder": ("orchestrator.py:decode",),
    "crew_selection": ("crew_selection.py:choose_crew",),
    "persist_candidates": ("schedule_cli.py:persist",),
}


def summarize(stacks):
    result = {}
    for category, matches in CATEGORIES.items():
        result[category] = sum(
            count
            for trace, count in stacks.items()
            if any(name in matches or name.partition(":")[0] + ":" in matches for name in trace)
        )
    return {"samples": sum(stacks.values()), "inclusive_samples": result}


def sample_step(flow, name, *, enabled):
    stacks = Counter()

    def capture(_signum, frame):
        trace = []
        while frame:
            code = frame.f_code
            path = code.co_filename
            if "/focus/" in path and "/.venv/" not in path:
                trace.append(path.rsplit("/", 1)[-1] + ":" + code.co_name)
            frame = frame.f_back
        stacks[tuple(trace)] += 1

    if enabled:
        signal.signal(signal.SIGPROF, capture)
    wall, cpu = monotonic(), process_time()
    if enabled:
        signal.setitimer(signal.ITIMER_PROF, INTERVAL, INTERVAL)
    try:
        result = flow.run_role(step=name)
    finally:
        if enabled:
            signal.setitimer(signal.ITIMER_PROF, 0)
    wall, cpu = monotonic() - wall, process_time() - cpu
    if result["status"] != "ok" or result["completed"] != [name]:
        raise RuntimeError("STEP_FAILED", name)
    return {
        "cpu_s": round(cpu, 4),
        "wall_s": round(wall, 4),
        "peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        **summarize(stacks),
    }


def run(jobs, *, profile=True):
    from focus.codec import strict_loads
    from focus.simulation.position_trial import build_position_fixture
    from focus.simulation.production_workload import WorkloadProfile

    trial = import_module("evidence.20.fleet.trial")
    with TemporaryDirectory() as directory:
        root = Path(directory)
        cfg, policies, store, cuts = trial.base.setup(root / "runtime")
        cut = cuts[0]
        baseline = jobs * 3 // 5
        workload = WorkloadProfile(
            baseline, jobs - baseline, open_rework_percent=100, network="interwoven"
        )
        source = build_position_fixture(1, profile=workload)
        if cut != source.cutoff or cut.isoformat().replace("+00:00", "Z") != CUT:
            raise RuntimeError("CUTOFF_MISMATCH")
        source.write(root / "fixtures" / "inputs" / cfg.scenario_id)
        del source
        cfg = replace(cfg, app_root=root)
        clock = trial.TrialClock(cut)
        services = {
            role: trial.Services(
                replace(cfg, role=role), clock, trial.RuntimeRepositories(store), policies
            )
            for role in {s.role for s in trial.PLAN_STEPS}
        }
        request = trial.create_request(
            services["source"], "p20-dense", cutoff=cut, max_moves=0, solver_enabled=False
        )
        steps = {}
        for i, name in enumerate(STEPS):
            spec = trial.PLAN_STEPS[i]
            if spec.name != name:
                raise RuntimeError("STEP_ORDER_CHANGED")
            service = services[spec.role]
            saved = (
                request if not i else trial.Pipelines(store).request(request.scope, request.pipeline_id)
            )
            if saved != request:
                raise RuntimeError("REQUEST_CHANGED")
            flow = trial.Pipeline(service, saved)
            steps[name] = sample_step(flow, name, enabled=profile)
            receipt = strict_loads(flow.steps()[i].receipt)
            if not i:
                if (
                    receipt["census"]["lines"] != 1
                    or receipt["datasets"]["master_task_list"]["rows"] != jobs
                ):
                    raise RuntimeError("CENSUS_MISMATCH")
                snapshot = receipt["snapshot_id"]
            elif receipt["snapshot_id"] != snapshot or receipt["jobs"] != jobs:
                raise RuntimeError("SNAPSHOT_MISMATCH")
        validation = receipt["validation"]
        if not validation["valid"] or validation["violations"] or validation["required_skips"]:
            raise RuntimeError("INVALID_CANDIDATE")
        return {
            "jobs": jobs,
            "baseline": baseline,
            "rework": jobs - baseline,
            "assignment_segments": receipt["assignments"],
            "dispositions": receipt["dispositions"],
            "validation": {k: validation[k] for k in ("valid", "violations", "required_skips")},
            "steps": steps,
        }


def ledger_stats(ledger):
    bookings = ledger.bookings()
    duties = ledger.all_items()
    rows = [items for booking in bookings.values() for items in booking.new_shift_items.values()]
    return {
        "bookings": len(bookings),
        "live_duties": len(duties),
        "person_shifts": len({(d.person, d.shift_id) for d in duties}),
        "tuple_references": sum(map(len, rows)),
        "tuple_bytes": sum(map(sys.getsizeof, rows)),
        "largest_tuple": max(map(len, rows), default=0),
    }


def ledger_trial():
    from focus.config import load_settings
    from focus.engine.max.optimizer.greedy import Decoder
    from focus.policy import load_policy_set
    from tests.unit.test_ledger import _ledger

    original = Decoder.run
    passes = []

    def observe(decoder):
        result = original(decoder)
        passes.append(ledger_stats(result.ledger))
        return result

    with patch.object(Decoder, "run", observe):
        measured = run(1200, profile=False)
    policy = load_policy_set(load_settings({})).planning
    short = []
    for count in (50, 100, 200, 400):
        ledger = _ledger(policy)
        for i in range(count):
            ledger.book(str(i), ("P0",), 1, "S", "team", ((i, i + 1, False),))
        short.append(ledger_stats(ledger))
    return {"jobs": measured["jobs"], "decoder_passes": passes, "one_minute_bookings": short}


def settings():
    return {
        "synthetic": True,
        "aircraft": 1,
        "cut_utc": CUT,
        "backend": "fixture",
        "network": "interwoven",
        "open_rework_percent": 100,
        "max_moves": 0,
        "solver_enabled": False,
        "address_space_bytes": LIMIT,
        "requested_cpu_sample_interval_ms": int(INTERVAL * 1000),
        "nice_increment": 10,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=(*map(str, JOBS), "ledger"))
    args = parser.parse_args()
    if args.case:
        resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
        os.nice(10)
        data = ledger_trial() if args.case == "ledger" else run(int(args.case))
    else:

        def child(case):
            cmd = [sys.executable, "-B", "-m", "evidence.20.profile.sample", "--case", str(case)]
            return json.loads(
                subprocess.check_output(
                    cmd, env={**os.environ, "PYTHONHASHSEED": "0", "OPENBLAS_NUM_THREADS": "1"}
                )
            )

        data = {**settings(), "measurements": [child(n) for n in JOBS], "ledger": child("ledger")}
    print(json.dumps(data, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
