"""Compare booking-only crew selection with ordinary selection in one pinned application."""

import gc
import io
import json
import os
import resource
import subprocess
import sys
import tarfile
from collections import Counter
from contextlib import chdir, contextmanager
from dataclasses import fields
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

REVISION = "79e8637769e5c3803b2eb8544916547317276dc2"
ROOT = Path(__file__).resolve().parents[3]
INPUTS = ("focus", "tests", "fixtures", "schema", "sql", "pyproject.toml", "requirements.lock")
DRIVER = Path(__file__).resolve()
CONTROL, SHORTCUT = "full", "booking_only"
ABBA = (CONTROL, SHORTCUT, SHORTCUT, CONTROL)
REPEATS = 200
SPEC = {
    "aircraft": 3,
    "baseline_tasks": 800,
    "rework_tasks": 400,
    "seed": 2601027,
    "team_count": 1,
    "release_lead_days": 30,
    "etrac_dates": "complete",
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def extract(folder):
    """Read code and fixtures directly from the commit, independent of working tree changes."""
    data = subprocess.check_output(["git", "archive", "--format=tar", REVISION, *INPUTS], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(folder, filter="data")
    paths = sorted(p for p in folder.rglob("*") if p.is_file())
    manifest = sha256()
    hashes = {}
    for path in paths:
        name = path.relative_to(folder).as_posix()
        digest = sha256(path.read_bytes())
        manifest.update(name.encode() + b"\0" + digest.digest())
        if name.startswith(("focus/engine/", "focus/validation/")) or name in {
            "focus/data/fullscale_fixture.py",
            "tests/unit/test_crew_selection.py",
            "tests/unit/test_eligibility.py",
            "tests/unit/test_fast_single_crew.py",
            "tests/unit/test_fullscale_fixture.py",
        }:
            hashes[name] = digest.hexdigest()
    return {
        "commit": REVISION,
        "driver_sha256": sha256(DRIVER.read_bytes()).hexdigest(),
        "inputs": INPUTS,
        "files": len(paths),
        "manifest_sha256": manifest.hexdigest(),
        "source_sha256": hashes,
    }


def measured(label, action):
    gc.collect()
    cpu, wall = process_time_ns(), monotonic_ns()
    result = action()
    elapsed, used = monotonic_ns() - wall, process_time_ns() - cpu
    return result, {"arm": label, "cpu_ns": used, "wall_ns": elapsed}


def samples(rows):
    return {
        "runs": rows,
        "median": {
            arm: {key: median(r[key] for r in rows if r["arm"] == arm) for key in ("cpu_ns", "wall_ns")}
            for arm in (CONTROL, SHORTCUT)
        },
    }


@contextmanager
def count_plans():
    """Count ledger operations only in separate untimed runs."""
    from focus.engine.duty_types import LedgerError
    from focus.engine.ledger import DutyLedger

    original, derive = DutyLedger.plan, DutyLedger._derive
    counts = Counter(plan=0, derive=0, successful=0)

    def plan(*args, **kw):
        counts["plan"] += 1
        try:
            result = original(*args, **kw)
        except LedgerError as exc:
            counts[exc.code] += 1
            raise
        counts["successful"] += 1
        return result

    def derived(*args, **kw):
        counts["derive"] += 1
        return derive(*args, **kw)

    with patch.object(DutyLedger, "plan", plan), patch.object(DutyLedger, "_derive", derived):
        yield counts


def comparable(choice, reason):
    # The internal shortcut can omit the unconsumed ranking of all alternatives.
    if choice is None:
        return None, reason
    return choice.crew, choice.booking, choice.considered, choice.qualified, reason


def micro(policy, seats, busy):
    from focus.codec import content_sha256
    from tests.unit.test_crew_selection import _book, _choose, _cut
    from tests.unit.test_fast_single_crew import _request

    people = tuple(f"m{i:02d}" for i in range(30))

    def request(label):
        cut = _cut(policy, people, cap=25)
        for p in people[:25]:
            _book(cut[1], p, end=60 if busy else 10, line=2)
        params = {**_request(cut), "count": seats, "_booking_only": label == SHORTCUT}
        return lambda: _choose(cut, **params)

    def batch(probe):
        return [probe() for _ in range(REPEATS)]

    rows, counters = [], {}
    for arm in (CONTROL, SHORTCUT):
        probe = request(arm)
        with count_plans() as counts:
            choice, reason = probe()
        counters[arm] = counts
        if arm == CONTROL:
            expected = comparable(choice, reason)
        require(comparable(choice, reason) == expected, "Microbenchmark decision mismatch")
        if busy:
            require(not choice and reason.startswith("ACTIVATION_CAP"), "Expected exhausted capacity")
        else:
            require(choice and choice.crew == people[:seats], "Expected transferring active heads")
            require(bool(choice.preference) == (arm == CONTROL), "Shortcut was not exercised")
    for arm in ABBA * 3:
        probe = request(arm)
        answers, sample = measured(arm, lambda probe=probe: batch(probe))
        require(all(comparable(*a) == expected for a in answers), "Repeated probe mismatch")
        rows.append(sample)
        del answers
    return {
        "seats": seats,
        "active": 25,
        "people": len(people),
        "busy": 25 if busy else 0,
        "requests_per_run": REPEATS,
        "result": reason,
        "decision_sha256": content_sha256(expected),
        "ledger_calls_per_request": counters,
        **samples(rows),
    }


def state(result):
    """Keep complete values, including each booking's original proposed shifts."""
    ledger = result.ledger
    state = {
        name: getattr(result, name) for name in (f.name for f in fields(result)) if name != "ledger"
    }
    state.update(
        paths_used=sorted(result.paths_used),
        placement_order=tuple(result.placements),
        bookings=ledger.bookings(),
        duty=ledger.all_items(),
        active={pool: ledger.active(pool) for pool in ledger.pool_caps},
        tools=ledger.tools.reservations(),
        problems=tuple(ledger.problems),
    )
    return state


def validate_candidate(ctx, result):
    """Independently reconstruct constraints on the projected first pass, outside timing."""
    from focus.engine.max.optimizer.orchestrator import MaxOptimizer
    from focus.engine.projections import project_candidate
    from focus.validation.plan import REQUIRED_CHECKS, validate

    evaluation = MaxOptimizer(ctx, max_moves=0).evaluate(result)
    plan = project_candidate(ctx, evaluation, receipt={})
    proof = validate(ctx.snapshot, ctx.policy, plan, kind="FINAL")
    require(
        proof.valid
        and not proof.required_skips
        and not proof.violations
        and proof.kind == "FINAL"
        and proof.plan_sha == plan.sha
        and len(plan.dispositions) == len(ctx.snapshot.census.jobs)
        and all(
            proof.coverage[k].required and proof.coverage[k].status in ("CHECKED", "VACUOUS")
            for k in REQUIRED_CHECKS
        ),
        f"Candidate validation failed, {proof.required_skips} skipped, {len(proof.violations)} violations",
    )
    return {
        "plan_sha256": plan.sha,
        "decision_sha256": plan.receipt["decision_digest"],
        "assignments": len(plan.assignments),
        "dispositions": len(plan.dispositions),
        "kind": proof.kind,
        "receipt_id": proof.id,
        "checks": dict(proof.check_counts),
        "coverage": {k: v.status for k, v in proof.coverage.items()},
        "violations": len(proof.violations),
        "required_skips": proof.required_skips,
    }


def decoder(snapshot, arm, *, profile):
    from focus.codec import canonical_bytes
    from focus.engine.crew_selection import choose_crew
    from focus.engine.max.optimizer import slots
    from focus.engine.max.optimizer.greedy import Decoder
    from focus.engine.max.optimizer.neighborhoods import PriorityState
    from focus.engine.model import EngineContext

    ctx = EngineContext.build(snapshot, snapshot.policy, "FORECAST")
    run = Decoder(ctx, PriorityState().priority(ctx)).run
    reasons, trace, shortcuts = Counter(), sha256(), 0

    def select(*args, **kw):
        require(kw.get("_booking_only") is True, "Slot search did not request booking-only selection")
        kw["_booking_only"] = arm == SHORTCUT
        return choose_crew(*args, **kw)

    def observe(*args, **kw):
        nonlocal shortcuts
        choice, reason = select(*args, **kw)
        reasons[reason.partition(":")[0]] += 1
        if choice and not choice.preference:
            shortcuts += 1
        payload = tuple((k, v) for k, v in sorted(kw.items()) if k not in ("_reuse", "_booking_only"))
        trace.update(canonical_bytes((payload, comparable(choice, reason))) + b"\n")
        return choice, reason

    if not profile:
        with patch.object(slots, "choose_crew", select):
            result, sample = measured(arm, run)
        return state(result), sample
    with patch.object(slots, "choose_crew", observe), count_plans() as counts:
        result = run()
    require((shortcuts > 0) == (arm == SHORTCUT), "Unexpected ranking omissions")
    require(not result.deferred and not result.ledger.problems, "Unexpected deferral or ledger issue")
    observed = state(result)
    proof = validate_candidate(ctx, result)
    return observed, {
        "ledger_calls": counts,
        "shortcuts": shortcuts,
        "trace_sha256": trace.hexdigest(),
        "crew_outcomes": reasons,
        "validation": proof,
    }


def forecast(folder):
    from focus.codec import content_sha256
    from focus.data.fullscale_fixture import FleetSpec, build_fleet
    from focus.data.snapshot_builder import build_snapshot
    from focus.simulation.benchmark_receipts import fleet_counts
    from tests.unit.test_fullscale_fixture import _read_and_admit

    snapshot = build_snapshot(_read_and_admit(build_fleet(FleetSpec(**SPEC)), folder))
    require(snapshot.namespace == "FIXTURE" and len(snapshot.census.jobs) == 2125, "Wrong fixture")
    control, reference = decoder(snapshot, CONTROL, profile=True)
    actual, shortcut = decoder(snapshot, SHORTCUT, profile=True)
    require(control == actual, "Profiled schedule or resource mismatch")
    for name in ("crew_outcomes", "trace_sha256", "validation"):
        require(reference[name] == shortcut[name], f"Unequal {name}")
    rows = []
    for arm in ABBA:
        actual, sample = decoder(snapshot, arm, profile=False)
        require(actual == control, "Timed schedule or resource mismatch")
        rows.append(sample)
    return {
        "spec": SPEC,
        "snapshot": snapshot.id,
        "fleet": fleet_counts(snapshot),
        "purpose": "FORECAST",
        "placements": Counter(p.kind for p in control["placements"].values()),
        "deferred": len(control["deferred"]),
        "attempts": control["attempts"],
        "bookings": len(control["bookings"]),
        "duty": Counter(row.kind for row in control["duty"]),
        "named_people_in_duty": len({row.person for row in control["duty"]}),
        "state_sha256": content_sha256(control, stream=True),
        "bookings_sha256": content_sha256(control["bookings"], stream=True),
        "duty_sha256": content_sha256(control["duty"], stream=True),
        "placement_sha256": content_sha256(control["placements"], stream=True),
        "profiles": {CONTROL: reference, SHORTCUT: shortcut},
        **samples(rows),
    }


def main():
    if os.environ.get("PYTHONHASHSEED") != "42" or not __debug__:
        raise SystemExit("Run with PYTHONHASHSEED=42 and assertions enabled")
    resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
    with TemporaryDirectory() as folder:
        root = Path(folder)
        sources = extract(root)
        sys.path.insert(0, str(root))
        with chdir(root):
            import focus
            from focus.config import load_settings
            from focus.engine.benchmark import _hardware, _peak_rss_kib
            from focus.policy import load_policy_set

            require(Path(focus.__file__).resolve().is_relative_to(root), "Wrong source root")
            policy = load_policy_set(load_settings({})).planning
            data = {
                "scope": "Synthetic Python crew probes and neutral FORECAST Decoder.run only",
                "source": sources,
                "hardware": _hardware(),
                "address_space_bytes": 1 << 30,
                "hash_seed": 42,
                "policy_sha256": policy.semantic_sha,
                "micro": [micro(policy, n, busy) for n, busy in ((1, False), (3, False), (1, True))],
                "forecast": forecast(root / "experiment"),
                "peak_rss_kib": _peak_rss_kib(),
            }
    print(json.dumps(data, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
