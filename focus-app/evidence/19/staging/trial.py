"""Synthetic Stage 19 stager input profile. Run as a module from focus-app."""

from __future__ import annotations

import json
import platform
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

CASES = {"aircraft": (1, 4500, 3000), "fleet": (50, 80, 40)}


def prepare(root, name):
    """Separate process for building one real candidate and a reference FINAL receipt."""
    from focus.codec import canonical_bytes
    from focus.engine.max.optimizer.orchestrator import solve
    from focus.engine.model import EngineContext
    from focus.simulation.position_trial import load_position_cut
    from focus.simulation.production_workload import WorkloadProfile

    n, baseline, rework = CASES[name]
    profile = WorkloadProfile(
        baseline_tasks=baseline, rework_tasks=rework, open_rework_percent=100, network="interwoven"
    )
    snap = load_position_cut(root, n, profile=profile)
    _, plan, final = solve(
        EngineContext.from_snapshot(snap, "EXECUTABLE"),
        budget_seconds=180,
        max_moves=0,
        max_repairs=0,
        solver_enabled=False,
    )
    if not final.valid or final.required_skips or final.violations:
        raise ValueError("REFERENCE_VALIDATION_FAILED")
    (root / "candidate").write_bytes(canonical_bytes(plan))
    (root / "reference").write_bytes(canonical_bytes(final))
    return {
        "snapshot_id": snap.id,
        "profile": profile.parameters(),
        "lines": n,
        "candidate_id": plan.id,
        "reference_final_id": final.id,
        "jobs": len(snap.census.jobs),
        "edges": len(snap.sections["graph"].edges),
        "raw_bytes": len(snap.payload.raw),
    }


def read(root, sid):
    from focus.codec import canonical_bytes
    from focus.config import load_settings
    from focus.data.fixture_store import FixtureStore
    from focus.data.runtime_store import RuntimeRepositories
    from focus.data.staging_snapshot import load_staging_snapshot
    from focus.runtime import build_services
    from focus.validation.decode import decode_candidate
    from focus.validation.input import ValidationInput
    from focus.validation.plan import REQUIRED_CHECKS, validate

    services = build_services(
        replace(load_settings({}), role="stager"), repositories=RuntimeRepositories(FixtureStore(root))
    )
    timings = {}

    def step(key, fn, *args, **kwargs):
        start = perf_counter_ns()
        cpu = process_time_ns()
        value = fn(*args, **kwargs)
        timings[key] = {
            "wall_ms": (perf_counter_ns() - start) // 1_000_000,
            "cpu_ms": (process_time_ns() - cpu) // 1_000_000,
            "process_peak_kib": getrusage(RUSAGE_SELF).ru_maxrss,
        }
        return value

    cut = step("load", load_staging_snapshot, services, sid)
    inp = step("index", ValidationInput.build, cut, cut.policy, "EXECUTABLE")
    plan = step("candidate", lambda: decode_candidate((root / "candidate").read_bytes()))
    final = step("validate", validate, cut, cut.policy, plan, kind="FINAL", inp=inp)
    if any(k == "focus.engine" or k.startswith("focus.engine.") for k in sys.modules):
        raise RuntimeError("IMPORTED_ENGINE")
    if (
        not final.valid
        or final.required_skips
        or final.violations
        or set(final.coverage) != set(REQUIRED_CHECKS)
        or canonical_bytes(final) != (root / "reference").read_bytes()
    ):
        raise ValueError("STAGER_VALIDATION_MISMATCH")
    return {
        "snapshot_id": cut.id,
        "candidate_id": plan.id,
        "reference_final_id": final.id,
        "jobs": len(cut.census.by_id),
        "edges": len(cut.sections["graph"].edges),
        "lines": len(cut.census.lines),
        "raw_bytes": len(cut.payload.raw),
        "required_groups": len(final.coverage),
        "violations": len(final.violations),
        "required_skips": final.required_skips,
        "timings": timings,
    }


def child(which, root, arg):
    command = [sys.executable, "-m", "evidence.19.staging.trial", which, str(root), arg]
    return json.loads(subprocess.check_output(command, text=True))


def profile_case(name):
    with TemporaryDirectory() as folder:
        expected = child("prepare", folder, name)
        attempts = []
        for _ in range(2):
            run = child("read", folder, expected["snapshot_id"])
            attempts.append(run.pop("timings"))
            for key, value in run.items():
                if expected.setdefault(key, value) != value:
                    raise ValueError("INPUT_CHANGED", key)
        expected["processes"] = attempts
        return expected


if __name__ == "__main__":
    if platform.system() != "Linux":
        raise RuntimeError("Requires Linux ru_maxrss")
    if len(sys.argv) == 4:
        op, directory, value = sys.argv[1:]
        result = {"prepare": prepare, "read": read}[op](Path(directory), value)
    else:
        result = {
            "platform": platform.system(),
            "python": platform.python_version(),
            "fixture_only": True,
            "purpose": "EXECUTABLE",
            "kind": "FINAL",
            "cases": {key: profile_case(key) for key in (sys.argv[1:] or CASES)},
        }
    print(json.dumps(result, sort_keys=True, indent=2))
