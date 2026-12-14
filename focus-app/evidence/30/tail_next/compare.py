"""Read-only repair experiments after each incomplete synthetic forecast."""

import json
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from focus.clock import FixedClock
from focus.data.fullscale_fixture import FleetSpec
from focus.data.incumbent_store import head_references
from focus.engine.max.optimizer.orchestrator import _accepted, run_plan
from focus.engine.model import EngineContext
from focus.sim import engine, runner
from focus.simulation.release_window import _day
from focus.timebase import from_minute
from focus.validation.plan import REQUIRED_CHECKS

from ..dated.audit import _midnight, _prices
from ..horizon.shifts import LINES, SEED, study
from .retain import pinned_repair

REFERENCE = Path(__file__).resolve().parents[1] / "horizon/shifts.json"
ROOT = "FLOOR_AFTER_COMMITTED_START"


def final(ctx, candidate, check):
    assert ctx.snapshot.namespace == "FIXTURE"
    assert candidate.snapshot_id == ctx.snapshot.id
    assert candidate.purpose == ctx.purpose == "FORECAST"
    assert candidate.receipt["repeatable"]
    assert _accepted(
        candidate,
        check,
        REQUIRED_CHECKS,
        kind="FINAL",
        snapshot_sha=ctx.snapshot.content_sha,
        policy_sha=ctx.policy.semantic_sha,
    )
    return {
        "decision_digest": candidate.receipt["decision_digest"],
        "mode": candidate.mode,
        "kind": check.kind,
        "validator": check.validator_version,
        "coverage": {k: check.coverage[k].status for k in REQUIRED_CHECKS},
        "violations": len(check.violations),
        "required_skips": check.required_skips,
    }


def jobs(candidate):
    rows = {d["job"]: d for d in candidate.dispositions}
    assert len(rows) == len(candidate.dispositions)
    return rows


def deferred_jobs(candidate):
    """Accept only deferrals caused by a missed commitment or its hard successors."""
    unsafe = {
        r.phase for r in candidate.commitment_results if r.outcome == "UNSAFE" and r.reason == ROOT
    }
    eligible = set()
    for row in candidate.dispositions:
        if row["disposition"] != "DEFERRED":
            continue
        assert row["release_minute"] is None and row["deferred"]
        for phase, reason in row["deferred"]:
            if reason == ROOT:
                assert phase in unsafe
            else:
                assert reason.startswith("PREDECESSOR_UNPLACED: ") and reason.endswith(f"({ROOT})")
        eligible.add(row["job"])
    return eligible


def changes(old, new):
    prior, proposed = jobs(old), jobs(new)
    assert prior.keys() == proposed.keys()
    return {
        "assignments_lost": sum((Counter(old.assignments) - Counter(new.assignments)).values()),
        "duties_lost": dict(
            Counter(r.kind for r in (Counter(old.duties) - Counter(new.duties)).elements())
        ),
        "releases_changed": sum(
            row["release_minute"] is not None
            and proposed[job]["release_minute"] != row["release_minute"]
            for job, row in prior.items()
        ),
    }


def verify_extension(old, new, eligible):
    if any(changes(old, new).values()):
        raise ValueError("PRIOR_WORK_CHANGED")
    prior, proposed = jobs(old), jobs(new)
    added = Counter(new.assignments) - Counter(old.assignments)
    assert {a.phase.job.id for a in added} == eligible
    assert {r.outcome for r in new.commitment_results} <= {"KEPT", "MERGED", "OUT_OF_HORIZON"}
    assert len(new.commitment_results) == len(old.assignments)
    for job, row in prior.items():
        after = proposed[job]
        if job in eligible:
            assert row["disposition"] == "DEFERRED" and after["disposition"] == "CONDITIONAL"
            assert after["release_minute"] is not None
        else:
            # A blocked job can have more than one upstream obstacle. Keep its
            # original disposition, primary reason and unknown release intact.
            assert all(after[k] == row[k] for k in ("disposition", "reason", "release_minute"))
    return {
        "added_jobs": len(eligible),
        "added_assignments": dict(Counter(a.phase.kind for a in added.elements())),
        "added_duties": dict(
            Counter(d.kind for d in (Counter(new.duties) - Counter(old.duties)).elements())
        ),
        "commitments": dict(Counter(r.outcome for r in new.commitment_results)),
    }


def dates(ctx, candidate, evaluation):
    """Rebuild each finish from every open order, then reprice by local due date."""
    prices = _prices(SEED, LINES)
    releases = {line: [] for line in LINES}
    for row in candidate.dispositions:
        if row["disposition"] != "VERIFIED_COMPLETE":
            releases[ctx.jobs[row["job"]].key.line].append(row["release_minute"])
    finishes = []
    costs = []
    for line, minutes in releases.items():
        assert minutes
        finish = None if None in minutes else max(minutes)
        assert evaluation.completions[line].finish_minute == finish
        outcome = evaluation.costs[line]
        due = _midnight(_day(3 + 34 * (line - 1201) // 49) + timedelta(days=3))
        rate = prices[line][-1]
        assert (outcome.due_minute, outcome.daily_rate_cents) == (due, rate)
        if finish is None:
            assert outcome.delay_minutes is outcome.penalty_cents is None
            assert outcome.reason == "COMPLETION_UNKNOWN"
        else:
            delay = max(0, finish - due)
            assert outcome.delay_minutes == delay and outcome.penalty_cents == rate * delay / 1440
        finishes.append(finish)
        costs.append(outcome.penalty_cents)
    return {
        "finish_minutes_utc": finishes,
        "priced": sum(f is not None for f in finishes),
        "known_subtotal_cents": str(sum(c for c in costs if c is not None)),
        "fleet_cents": str(sum(costs)) if None not in costs else None,
    }


def experiment(services, ctx, plan_id, accepted, previous, proof, options):
    assert services.settings.mode == "fixture" and options == {"max_moves": 0, "max_repairs": 0}
    snapshot = ctx.snapshot
    store = services.repositories.plans.store
    revision = store.revision_id("publication:" + snapshot.scope)
    heads = head_references(store, snapshot.scope)
    assert revision is not None and heads["FORECAST"] == plan_id
    assert heads["EXECUTABLE"] is not None
    assert jobs(previous).keys() == ctx.jobs.keys()
    original = final(ctx, previous, proof)
    base = dates(ctx, previous, accepted.best)
    result = {
        "plan_id": plan_id,
        "original": original,
        "assignments": len(previous.assignments),
        "duties": len(previous.duties),
        "known_releases": sum(d["release_minute"] is not None for d in previous.dispositions),
        "original_priced": base["priced"],
        "snapshot_sha": proof.snapshot_sha,
    }
    eligible = deferred_jobs(previous)
    if not eligible:
        return dict(result, **base)

    def trial(pinned):
        context = EngineContext.from_snapshot(snapshot, "FORECAST")
        if pinned:
            run, candidate, check, mode = pinned_repair(
                context, services, accepted.best.decode, options
            )
        else:
            run, candidate, check, mode = run_plan(
                context, services, requested_mode="repair", **options
            )
        assert store.revision_id("publication:" + snapshot.scope) == revision
        assert head_references(store, snapshot.scope) == heads
        assert mode.ran == candidate.mode == "REPAIR"
        assert candidate.receipt["incumbent_id"] == plan_id
        report = final(context, candidate, check)
        report.update(changes(previous, candidate), incumbent_id=candidate.receipt["incumbent_id"])
        if pinned:
            result.update(verify_extension(previous, candidate, eligible))
            proposed = dates(context, candidate, run.best)
            for old, new in zip(
                base["finish_minutes_utc"], proposed["finish_minutes_utc"], strict=True
            ):
                assert old is None or new == old
            result.update(proposed)
        return report

    result["ordinary"] = trial(False)
    result["pinned"] = trial(True)
    return result


def run_study():
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    cuts = []
    original = engine._record

    def schedule(con, services, snapshot, fixture, shift, purpose, planning, options):
        if purpose != "FORECAST":
            return engine.schedule(con, services, snapshot, fixture, shift, purpose, planning, options)

        def record(db, s, ctx, source, plan_id, run, candidate, proof, decision, history):
            original(db, s, ctx, source, plan_id, run, candidate, proof, decision, history)
            writes = db.total_changes
            assert ctx.snapshot is snapshot and history is None
            now = replace(services, clock=FixedClock(from_minute(s.start)))
            row = experiment(now, ctx, plan_id, run, candidate, proof, options)
            assert db.total_changes == writes
            cuts.append(dict(row, shift_id=s.id))

        with patch.object(engine, "_record", record):
            return engine.schedule(con, services, snapshot, fixture, shift, purpose, planning, options)

    spec = FleetSpec(
        aircraft=50,
        seed=SEED,
        baseline_tasks=16,
        rework_tasks=10,
        release_lead_days=30,
        horizon_days=70,
        cs722_profile=True,
        rework_weights=(1, 1, 4, 4),
        etrac_dates="complete",
    )
    with TemporaryDirectory() as tmp, patch.object(runner, "schedule", schedule):
        path = Path(tmp) / "floor.db"
        receipt = runner.simulate(path, days=2, fleet=spec, seed=SEED, max_moves=0, max_repairs=0)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            audit = study(db, receipt)
            reference = REFERENCE.read_bytes()
            assert (
                json.dumps(audit, sort_keys=True, separators=(",", ":")) + "\n"
            ).encode() == reference
            for row, cut in zip(cuts, audit["shifts"], strict=True):
                assert row["shift_id"] == cut["shift_id"]
                assert row["original"]["decision_digest"] == cut["plans"]["FORECAST"]["decision_digest"]
                plan = db.execute(
                    "SELECT * FROM plan_run WHERE plan_id=?", (row["plan_id"],)
                ).fetchone()
                assert plan["purpose"] == "FORECAST" and plan["shift_id"] == row["shift_id"]
    return {
        "synthetic": True,
        "status": "UNPUBLISHED_RESEARCH_ONLY",
        "reference_sha256": sha256(reference).hexdigest(),
        "run_id": receipt["run_id"],
        "cuts": cuts,
    }


if __name__ == "__main__":
    print(json.dumps(run_study(), sort_keys=True, separators=(",", ":")))
