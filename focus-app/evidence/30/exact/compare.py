"""Isolate the three scheduler changes on the same sealed synthetic cut and base tree."""

from __future__ import annotations

import argparse
import cProfile
import io
import json
import os
import platform
import pstats
import resource
import statistics
import subprocess
import sys
import tarfile
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns

BASE = "24278e49767f00695f75a0ddf0f3335b1253c18f"
AFTER = "59d0a9587201f4c22031ee17c4a0efd5423d2157"
APP = Path(__file__).resolve().parents[3]
FILES = (
    "focus/engine/crew_selection.py",
    "focus/engine/model.py",
    "focus/engine/max/optimizer/slots.py",
)
SNAPSHOT = "SNP-65ba00f913a54e59be8dbed67540cc3f00a80b5350fa291f9548796e753cbdb9"
DECODE = "d69080cdba14e83502a7729036a361bb2de67309c1a2c1bace70c596e5664b2d"


def _host():
    cpu = Path("/proc/cpuinfo").read_text().partition("model name")[2].splitlines()[0]
    return {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu": cpu.partition(":")[2].strip(),
        "logical": os.cpu_count(),
        "cpu_max": Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
        "memory_max": Path("/sys/fs/cgroup/memory.max").read_text().strip(),
    }


def _profile(profiler):
    wanted = {
        "choose_crew",
        "qualifies_within",
        "bundle_intervals",
        "_possible",
        "_fit",
        "_advance",
        "plan",
        "run",
    }
    stats = pstats.Stats(profiler)
    calls = {}
    for (path, _, name), (_, n, _, cumulative, _) in stats.stats.items():
        source = Path(path)
        if name in wanted and source.stem in {
            "model",
            "greedy",
            "crew_selection",
            "slots",
            "eligibility",
            "calendar",
            "ledger",
        }:
            calls[f"{source.stem}.{name}"] = {"calls": n, "cumulative_s": round(cumulative, 5)}
    return {"total_calls": stats.total_calls, "hot_functions": calls}


def _measure(root):
    sys.path.insert(0, str(root))
    from focus.codec import content_sha256
    from focus.engine.max.optimizer.greedy import Decoder
    from focus.engine.max.optimizer.neighborhoods import PriorityState
    from focus.engine.max.optimizer.orchestrator import solve
    from focus.engine.model import EngineContext
    from focus.simulation.position_trial import load_position_cut
    from focus.simulation.production_workload import WorkloadProfile

    if Path(sys.modules["focus"].__file__).resolve().parent.parent != root:
        raise RuntimeError("Not using the temporary source tree")
    trial = WorkloadProfile(
        baseline_tasks=1080, rework_tasks=720, open_rework_percent=100, network="interwoven"
    )
    with TemporaryDirectory() as path:
        snap = load_position_cut(Path(path), 1, profile=trial)
    if snap.id != SNAPSHOT:
        raise RuntimeError("Synthetic input drift")
    cpu, wall = [], []
    profile = cProfile.Profile()
    for i in range(4):
        ctx = EngineContext.from_snapshot(snap)
        decoder = Decoder(ctx, PriorityState().priority(ctx))
        if i == 3:
            result = profile.runcall(decoder.run)
        else:
            started = process_time_ns(), monotonic_ns()
            result = decoder.run()
            cpu.append((process_time_ns() - started[0]) / 1e9)
            wall.append((monotonic_ns() - started[1]) / 1e9)
        fingerprint = content_sha256(
            [
                result.placements,
                result.deferred,
                result.satisfied,
                result.milestones,
                result.waits,
                result.ledger.all_items(),
                result.commitment_results,
            ]
        )
        if fingerprint != DECODE:
            raise RuntimeError("Decoder output drift")
        counts = (len(result.placements), len(result.deferred), result.attempts)
        if counts != (3608, 0, 2780):
            raise RuntimeError("Changed placement, deferral or attempt count")
        del decoder, result, ctx
    ctx = EngineContext.from_snapshot(snap)
    run, plan, receipt = solve(ctx, max_moves=0, max_repairs=0, solver_enabled=False)
    if not receipt.valid or receipt.required_skips or receipt.violations or run.validator_rejections:
        raise RuntimeError("Invalid executable candidate")
    if len(plan.dispositions) != 1800:
        raise RuntimeError("Inventory mismatch")
    return {
        "scope": "SYNTHETIC_INTERWOVEN_SINGLE_AIRCRAFT_EXECUTABLE",
        "base": BASE,
        "sha256": {p: sha256((root / p).read_bytes()).hexdigest() for p in FILES},
        "host": _host(),
        "snapshot": snap.id,
        "policy_sha": snap.policy.semantic_sha,
        "profile": trial.parameters(),
        "decode": {
            "fingerprint": fingerprint,
            "attempts": counts[2],
            "placements": counts[0],
            "deferred": counts[1],
            "cpu_s": cpu,
            "median_cpu_s": statistics.median(cpu),
            "wall_s": wall,
            "median_wall_s": statistics.median(wall),
            "profile": _profile(profile),
        },
        "executable": {
            "decision_digest": plan.receipt["decision_digest"],
            "assignments": len(plan.assignments),
            "duties": len(plan.duties),
            "dispositions": len(plan.dispositions),
            "checks": dict(receipt.check_counts),
            "valid": receipt.valid,
            "required_skips": receipt.required_skips,
            "violations": len(receipt.violations),
        },
        "process_high_water_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=["before", "after", "compare", "measure"])
    args = parser.parse_args()
    if args.case == "measure":
        print(json.dumps(_measure(Path.cwd().resolve()), indent=2, sort_keys=True))
        return
    if args.case == "compare":
        docs = [json.loads((Path.cwd() / f"{case}.json").read_bytes()) for case in ("before", "after")]
        left, right = docs
        for key in ("scope", "base", "host", "policy_sha", "profile", "snapshot", "executable"):
            if left[key] != right[key]:
                raise RuntimeError("Difference in " + key)
        for key in ("fingerprint", "placements", "deferred", "attempts"):
            if left["decode"][key] != right["decode"][key]:
                raise RuntimeError("Difference in " + key)
        print("Identical decoder, executable decision and validation results.")
        return
    # Archive only the code and input dependencies. Never alter a user's checkout.
    with TemporaryDirectory() as tmp:
        data = subprocess.check_output(
            [
                "git",
                "archive",
                BASE,
                "focus-app/focus",
                "focus-app/fixtures",
                "focus-app/schema",
                "focus-app/sql",
                "focus-app/pyproject.toml",
            ],
            cwd=APP.parent,
        )
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
            archive.extractall(tmp, filter="data")
        root = Path(tmp) / "focus-app"
        if args.case == "after":
            expected = json.loads(Path(__file__).with_name("after.json").read_bytes())["sha256"]
            for path in FILES:
                content = subprocess.check_output(["git", "show", f"{AFTER}:focus-app/{path}"], cwd=APP)
                if sha256(content).hexdigest() != expected[path]:
                    raise RuntimeError("Revised source hash mismatch")
                (root / path).write_bytes(content)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("FOCUS_", "PYTHON"))}
        env.update(PYTHONHASHSEED="0", OPENBLAS_NUM_THREADS="1")
        subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve()), "measure"],
            cwd=root,
            env=env,
            check=True,
        )


if __name__ == "__main__":
    main()
