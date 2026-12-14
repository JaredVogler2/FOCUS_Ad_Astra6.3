"""One frozen Python engine, two ledger versions, one shared synthetic team."""

import gc
import io
import json
import os
import resource
import subprocess
import sys
import tarfile
from collections import Counter, defaultdict
from contextlib import chdir, contextmanager
from hashlib import sha256
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

BASE = "36fd15a12936cdf5088512fce2357c96cce17718"
APP = Path(__file__).resolve().parents[3]
LEDGER = "focus/engine/ledger.py"
INPUTS = (
    "focus",
    "tests",
    "fixtures",
    "schema",
    "sql",
    "pyproject.toml",
    "requirements.lock",
    "evidence/30/crew_next/compare.py",
    "evidence/30/free_geometry/compare.py",
    "evidence/30/saturated/compare.py",
    "evidence/30/horizon/parallel.py",
    "evidence/30/horizon/compare.py",
    "evidence/30/dated/reduced.py",
)
ABBA = ("before", "after", "after", "before")
SPEC = {
    "aircraft": 5,
    "baseline_tasks": 224,
    "rework_tasks": 128,
    "team_count": 1,
    "open_rework_percent": 100,
    "horizon_days": 48,
    "etrac_dates": "complete",
    "cs722_profile": True,
    "rework_weights": (1, 1, 4, 4),
    "seed": 2601027,
}


def require(ok):
    if not ok:
        raise RuntimeError("RANK_PARITY_FAILED")


def extract(folder):
    archive = subprocess.check_output(["git", "archive", BASE, *INPUTS], cwd=APP)
    with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
        bundle.extractall(folder, filter="data")
    digest = sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        name = path.relative_to(folder).as_posix()
        digest.update(name.encode() + b"\0" + sha256(path.read_bytes()).digest())
    return {
        "base": BASE,
        "inputs": INPUTS,
        "manifest_sha256": digest.hexdigest(),
        "driver_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "before": sha256((folder / LEDGER).read_bytes()).hexdigest(),
        "after": sha256((APP / LEDGER).read_bytes()).hexdigest(),
    }


@contextmanager
def counts(module):
    """Collect counts outside timings. Check=True calls remain authoritative for booking."""
    budget = module._budget
    read = module.DutyLedger.duty_minutes
    stats = Counter()
    trace = sha256()

    def observe_budget(window, rows, *, check, **kwargs):
        kind = "checked" if check else "unchecked"
        stats[kind] += 1
        stats[kind + "_rows"] += len(rows)
        return budget(window, rows, check=check, **kwargs)

    def observe_read(book, person, shift_id):
        result = read(book, person, shift_id)
        stats["reads"] += 1
        trace.update(repr((person, shift_id, result)).encode() + b"\n")
        return result

    with (
        patch.object(module, "_budget", observe_budget),
        patch.object(module.DutyLedger, "duty_minutes", observe_read),
    ):
        yield stats
    stats["trace_sha256"] = trace.hexdigest()


def compare(modules, factory, repetitions):
    from focus.codec import content_sha256
    from focus.engine import ledger

    control = None
    profiles, times = {}, []
    for arm, mod in modules.items():
        with patch.object(ledger, "DutyLedger", mod.DutyLedger):
            run = factory()
            with counts(mod) as stats:
                _, result = run()
            if control is None:
                control = result
            require(result == control)
            profiles[arm] = stats
    for key in ("reads", "trace_sha256", "checked", "checked_rows"):
        require(profiles["before"][key] == profiles["after"][key])
    require(0 < profiles["after"]["unchecked"] < profiles["before"]["unchecked"])
    for arm in ABBA * repetitions:
        with patch.object(ledger, "DutyLedger", modules[arm].DutyLedger):
            run = factory()
            gc.collect()
            (cpu, wall), result = run()
            require(result == control)
            times.append({"arm": arm, "cpu_ns": cpu, "wall_ns": wall})
            del result, run
    return control, {
        "state_sha256": content_sha256(control, stream=True),
        "profile": profiles,
        "samples": times,
        "median_ns": {
            arm: {k: median(t[k] for t in times if t["arm"] == arm) for k in ("cpu_ns", "wall_ns")}
            for arm in modules
        },
    }


def forecast(snapshot):
    from focus.engine.max.optimizer.greedy import Decoder
    from focus.engine.max.optimizer.neighborhoods import PriorityState
    from focus.engine.model import EngineContext

    state = import_module("evidence.30.crew_next.compare").state
    ctx = EngineContext.build(snapshot, snapshot.policy, "FORECAST")
    decoder = Decoder(ctx, PriorityState().priority(ctx))

    def run():
        cpu, wall = process_time_ns(), monotonic_ns()
        result = decoder.run()
        elapsed = process_time_ns() - cpu, monotonic_ns() - wall
        require(not result.deferred and not result.ledger.problems)
        return elapsed, state(result)

    return run


def paired_plans(snapshot, modules):
    """Outside all timers, compare both passes plus the independent final validation."""
    from focus.engine import ledger
    from focus.engine.max.optimizer.orchestrator import solve
    from focus.engine.model import EngineContext

    verify = import_module("evidence.30.horizon.parallel").verify
    results = {}
    for arm, mod in modules.items():
        with patch.object(ledger, "DutyLedger", mod.DutyLedger):
            ctx = EngineContext.build(snapshot, snapshot.policy, "FORECAST")
            run, plan, proof = solve(
                ctx,
                clock=lambda: 0,
                max_moves=0,
                max_repairs=0,
                solver_enabled=False,
                seed=SPEC["seed"],
            )
            require(type(run.best.decode.ledger) is mod.DutyLedger)
            require(all(row["disposition"] == "CONDITIONAL" for row in plan.dispositions))
            results[arm] = verify(snapshot, "FORECAST", run, plan, proof)
            del run, plan, proof, ctx
    require(results["before"] == results["after"])
    return results


def measure(root, source):
    from focus.codec import canonical_bytes
    from focus.config import load_settings
    from focus.data.fullscale_fixture import FleetSpec, build_fleet
    from focus.data.snapshot_builder import build_snapshot
    from focus.engine import ledger
    from focus.engine.benchmark import _hardware, _peak_rss_kib
    from focus.policy import load_policy_set
    from focus.simulation.benchmark_receipts import fleet_counts
    from tests.unit.test_fullscale_fixture import _read_and_admit

    require(Path(ledger.__file__).resolve() == root / LEDGER)
    spec = spec_from_file_location("revised_ledger", APP / LEDGER)
    revised = module_from_spec(spec)
    spec.loader.exec_module(revised)
    modules = {"before": ledger, "after": revised}
    changing = import_module("evidence.30.free_geometry.compare").changing
    policy = load_policy_set(load_settings({})).planning
    # The shift helper imports DutyLedger directly. Bind its factory to each version as well.
    fixture = import_module("tests.unit.test_outgoing_transfer")

    def shift():
        with patch.object(fixture, "DutyLedger", ledger.DutyLedger):
            return changing(policy, 200)

    decision, requests = compare(modules, shift, 4)
    source_fleet = build_fleet(FleetSpec(**SPEC))
    snapshot = build_snapshot(_read_and_admit(source_fleet, root / "fixture"))
    require(snapshot.namespace == "FIXTURE" and len(snapshot.census.jobs) == 1760)
    result, decoder = compare(modules, lambda: forecast(snapshot), 3)
    by_shift = defaultdict(set)
    for item in result["duty"]:
        if item.kind == "WORK":
            by_shift[item.person, item.shift_id].add(item.line)
    require(max(map(len, by_shift.values())) >= 3)
    plans = paired_plans(snapshot, modules)
    return {
        "source": source,
        "hardware": _hardware(),
        "hashseed": 42,
        "synthetic": True,
        "engine": "python",
        "rank_limit": revised._RANK_CACHE_LIMIT,
        "shift": {**requests, "result": decision},
        "forecast": {
            **decoder,
            "spec": SPEC,
            "fleet": fleet_counts(snapshot),
            "snapshot": snapshot.id,
            "policy_sha256": snapshot.policy.semantic_sha,
            "attempts": result["attempts"],
            "duty": Counter(row.kind for row in result["duty"]),
            "person_shifts_by_distinct_lines": Counter(str(len(v)) for v in by_shift.values()),
            "paired_solve": json.loads(canonical_bytes(plans)),
        },
        "peak_rss_kib": _peak_rss_kib(),
    }


def main():
    require(os.environ.get("PYTHONHASHSEED") == "42" and __debug__)
    resource.setrlimit(resource.RLIMIT_AS, (670 << 20, 670 << 20))
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        source = extract(root)
        sys.path.insert(0, str(root))
        with chdir(root):
            report = measure(root, source)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
