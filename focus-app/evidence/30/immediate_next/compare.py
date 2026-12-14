"""Compare immediate ordinary work with separate probe and commit on a pinned Python cut."""

import gc
import io
import json
import os
import resource
import subprocess
import sys
import tarfile
from collections import Counter
from contextlib import chdir
from hashlib import sha256
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

BASE = "7d1b4d7d38a408f9993a38710eeaebed73e3926e"
APP = Path(__file__).resolve().parents[3]
CREW, SLOTS = "focus/engine/crew_selection.py", "focus/engine/max/optimizer/slots.py"
INPUTS = (
    "focus",
    "tests",
    "fixtures",
    "schema",
    "sql",
    "pyproject.toml",
    "requirements.lock",
    "evidence/30/rank_next/compare.py",
    "evidence/30/crew_next/compare.py",
    "evidence/30/horizon/parallel.py",
    "evidence/30/horizon/compare.py",
    "evidence/30/dated/reduced.py",
)


def extract(root):
    archive = subprocess.check_output(["git", "archive", BASE, *INPUTS], cwd=APP)
    with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
        bundle.extractall(root, filter="data")
    digest = sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        name = path.relative_to(root).as_posix()
        digest.update(name.encode() + b"\0" + sha256(path.read_bytes()).digest())
    return {
        "base": BASE,
        "inputs": INPUTS,
        "manifest_sha256": digest.hexdigest(),
        "driver_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "before": {p: sha256((root / p).read_bytes()).hexdigest() for p in (CREW, SLOTS)},
        "after": {p: sha256((APP / p).read_bytes()).hexdigest() for p in (CREW, SLOTS)},
    }


def revised(path):
    spec = spec_from_file_location(f"revised_{Path(path).stem}", APP / path)
    module = module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def profile(search, run):
    """Count actual ledger operations and compare every completed slot probe off the clock."""
    from focus.codec import canonical_bytes
    from focus.engine.ledger import DutyLedger

    count_plans = import_module("evidence.30.crew_next.compare").count_plans
    slot, commit = search.book, DutyLedger.commit
    counts, trace = Counter(), sha256()

    def observed(*args, **kwargs):
        answer = slot(*args, **kwargs)
        counts["slot_attempts"] += 1
        counts["slot_successes"] += answer[0] is not None
        trace.update(canonical_bytes(answer) + b"\n")
        return answer

    def rechecked(*args):
        counts["separate_commits"] += 1
        return commit(*args)

    with (
        patch.object(search, "book", observed),
        patch.object(DutyLedger, "commit", rechecked),
        count_plans() as plans,
    ):
        _, state = run()
    return state, {**counts, "trace_sha256": trace.hexdigest(), "ledger": plans}


def timings(snapshot, searches, harness):
    from focus.codec import content_sha256
    from focus.engine.max.optimizer import greedy

    profiles, samples = {}, []
    control = None
    for arm, search in searches.items():
        with patch.object(greedy, "SlotSearch", search):
            result, profiles[arm] = profile(search, harness.forecast(snapshot))
        if control is None:
            control = result
        assert result == control
    a, b = profiles.values()
    assert all(a[k] == b[k] for k in ("slot_attempts", "slot_successes", "trace_sha256"))
    saved = a["separate_commits"] - b["separate_commits"]
    assert saved > 0 and saved == a["ledger"]["plan"] - b["ledger"]["plan"]
    assert saved == a["ledger"]["successful"] - b["ledger"]["successful"]
    for arm in harness.ABBA * 3:
        with patch.object(greedy, "SlotSearch", searches[arm]):
            run = harness.forecast(snapshot)
            gc.collect()
            (cpu, wall), result = run()
            assert result == control
            samples.append({"arm": arm, "cpu_ns": cpu, "wall_ns": wall})
            del run, result
    return {
        "state_sha256": content_sha256(control, stream=True),
        "duty": Counter(row.kind for row in control["duty"]),
        "profile": profiles,
        "samples": samples,
        "median_ns": {
            arm: {k: median(r[k] for r in samples if r["arm"] == arm) for k in ("cpu_ns", "wall_ns")}
            for arm in searches
        },
    }


def paired(snapshot, searches, seed):
    """Compare complete full-planning solves, including projection and independent validation."""
    from focus.codec import canonical_bytes
    from focus.engine.max.optimizer import greedy
    from focus.engine.max.optimizer.orchestrator import solve
    from focus.engine.model import EngineContext

    verify = import_module("evidence.30.horizon.parallel").verify
    records = {}
    for purpose in ("EXECUTABLE", "FORECAST"):
        results, samples = {}, []
        order = tuple(searches) if purpose == "EXECUTABLE" else tuple(reversed(searches))
        for arm in order:
            with patch.object(greedy, "SlotSearch", searches[arm]):
                gc.collect()
                cpu, wall = process_time_ns(), monotonic_ns()
                ctx = EngineContext.build(snapshot, snapshot.policy, purpose)
                run, plan, proof = solve(
                    ctx, clock=lambda: 0, solver_enabled=False, max_moves=0, max_repairs=0, seed=seed
                )
                elapsed, used = monotonic_ns() - wall, process_time_ns() - cpu
                samples.append({"arm": arm, "cpu_ns": used, "wall_ns": elapsed})
                results[arm] = verify(snapshot, purpose, run, plan, proof)
                del ctx, run, plan, proof
        assert results["before"] == results["after"]
        records[purpose] = {
            "samples": samples,
            "matched": json.loads(canonical_bytes(results["after"])),
        }
    return records


def measure(root, source):
    from focus.data.fullscale_fixture import FleetSpec, build_fleet
    from focus.data.snapshot_builder import build_snapshot
    from focus.engine.benchmark import _hardware, _peak_rss_kib
    from focus.engine.max.optimizer import slots
    from focus.simulation.benchmark_receipts import fleet_counts
    from tests.unit.test_fullscale_fixture import _read_and_admit

    assert Path(slots.__file__).resolve() == root / SLOTS
    harness = import_module("evidence.30.rank_next.compare")
    updated = revised(SLOTS)
    updated.choose_crew = revised(CREW).choose_crew
    searches = {"before": slots.SlotSearch, "after": updated.SlotSearch}
    specs = {
        "shared": harness.SPEC,
        "staggered": {
            "aircraft": 50,
            "baseline_tasks": 32,
            "rework_tasks": 20,
            "team_count": 3,
            "horizon_days": 90,
            "release_lead_days": 30,
            "etrac_dates": "complete",
            "cs722_profile": True,
            "rework_weights": (1, 1, 4, 4),
            "seed": 2601028,
        },
    }
    cases = {}
    for name, spec in specs.items():
        fixture = build_fleet(FleetSpec(**spec))
        snapshot = build_snapshot(_read_and_admit(fixture, root / name))
        assert snapshot.namespace == "FIXTURE" and len(snapshot.census.lines) == spec["aircraft"]
        cases[name] = {
            "spec": spec,
            "fleet": fleet_counts(snapshot),
            "snapshot": snapshot.id,
            "policy_sha256": snapshot.policy.semantic_sha,
            "forecast": timings(snapshot, searches, harness),
            "paired": paired(snapshot, searches, spec["seed"]),
        }
        del snapshot, fixture
        gc.collect()
    return {
        "source": source,
        "hardware": _hardware(),
        "hashseed": 42,
        "synthetic": True,
        "engine": "python",
        "cases": cases,
        "peak_rss_kib": _peak_rss_kib(),
    }


def main():
    if os.environ.get("PYTHONHASHSEED") != "42" or not __debug__:
        raise RuntimeError("Run with PYTHONHASHSEED=42 and assertions enabled")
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
