"""Reprice a later ETA and preserve frozen goals across three pre-shift publications."""

from dataclasses import replace
from datetime import date, timedelta
from fractions import Fraction

import pytest

from focus.calendar import ShiftPolicy, build_shift
from focus.clock import FixedClock
from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.publication_store import accepted_plan
from focus.data.registry import REGISTRY
from focus.data.runtime_store import RuntimeRepositories
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.engine.schedule_cli import _launch
from focus.performance.registry import load_registry
from focus.publication.dispatch import dispatch_check
from focus.publication.service import Publisher, prepare_publication
from focus.runtime import build_services
from focus.timebase import from_minute, to_minute
from focus.validation.decode import decode_candidate
from tests.integration.test_dispatch_accepted import _checked
from tests.integration.test_etrac_through_delivery import DUE, ECD, SITE, _source
from tests.integration.test_publication_service import role, schedule

RATE = 7_947_004  # UA, model 10, in cents per day


def _admit_shift(root, shift):
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(root.resolve()), "FOCUS_ROLE": "app"})
    store = FixtureStore(root / cfg.scenario_id)
    app = build_services(cfg, repositories=RuntimeRepositories(store))
    day = date(2026, 10, 26)
    start = from_minute(
        build_shift(day, shift, ShiftPolicy.from_policy(app.policies.planning), cfg.site).start
    )
    cutoff = start - timedelta(minutes=20)
    clock = FixedClock(cutoff + timedelta(minutes=10))
    app = replace(app, clock=clock)
    fixture = _shift_input(shift, cutoff)
    location = root / f"input-{shift}"
    fixture.write(location / "fixtures/inputs" / cfg.scenario_id)
    request = AcquireRequest(
        "fixture", cfg.scope_key, cutoff, f"etrac-{shift}", scenario=cfg.scenario_id
    )
    sources = Sources(store, clock=FixedClock(cutoff))
    deps = Dependencies(replace(cfg, app_root=location), app.policies, sources, Snapshots(store))
    result = acquire_admit(request, deps)
    assert result.outcome == "PROMOTED" and result.head_moved, result
    snapshot = rebuild_from_run(
        result.run_id, sources, deps.policy, request.code_ref, settings=cfg, policy_set=app.policies
    )
    assert (
        snapshot.id == result.snapshot_id
        and snapshot.payload.raw == deps.snapshots.get(snapshot.id).payload.raw
    )
    return app, snapshot


def _shift_input(shift, cutoff):
    fixture = _source(ECD, "ETA")
    if shift > 1:
        for name in ("master_task_list", "buyoff_plan"):
            for row in fixture.datasets[name]["rows"]:
                if row["LINE_NUMBER"] == 1301:
                    row["SHOP_ORDER_STATUS"] = "COMPLETE"
                    if name == "master_task_list":
                        finish = {"A": "06:35", "B": "06:55", "C": "07:15"}[
                            row["SHOP_ORDER_IDENTIFIER"]
                        ]
                        row["ACT_COMP"] = f"2026-10-26T{finish}:00"
    # Every input includes the entire event stream, including future observations.
    # The reader must select by observation time and revision, independently of ETA.
    events = fixture.datasets["part_events"]["rows"]
    events.extend(
        [
            dict(
                events[0],
                SOURCE_REVISION="2",
                OBSERVED_AT_UTC="2026-10-26T18:09:00Z",
                EFFECTIVE_AT_UTC="2026-10-30T04:10:05Z",
            ),
            dict(
                events[0],
                PART_EVENT_KEY="received",
                EVENT="RECEIVED",
                OBSERVED_AT_UTC="2026-10-27T02:39:00Z",
                EFFECTIVE_AT_UTC="2026-10-27T02:35:00Z",
            ),
        ]
    )
    # Refresh the snapshot feeds' capture clocks, leaving event clocks untouched.
    for name, doc in fixture.datasets.items():
        receipt = doc["receipt"]
        receipt.update(captured_at_utc=cutoff.isoformat(), certified_empty=not doc["rows"])
        if "covered_through_utc" in receipt:
            receipt["covered_through_utc"] = cutoff.isoformat()
        spec = REGISTRY[name]
        if spec.layer == "SOURCE" and spec.row_clock_column and not spec.cutoff_column:
            for row in doc["rows"]:
                row[spec.row_clock_column] = (
                    (cutoff - timedelta(minutes=5)).astimezone(SITE).replace(tzinfo=None).isoformat()
                )
    return fixture


def _publish(app, snapshot, purpose, shift):
    args = schedule(app, snapshot, purpose, key=f"etrac-{shift}")
    ready = prepare_publication(app, *args[:2])
    Publisher(role(app, "stager"), prepared=ready).publish(*args, until="readback")
    done = Publisher(role(app, "signer"), accepted_by="fixture-admin").publish(*args, until="accepted")
    assert done.current and done.head_version == shift
    assert done.finalized_at < snapshot.cutoff + timedelta(minutes=20)
    plans = app.repositories.plans
    for rid in (done.validation_id, done.detached_validation_id, done.readback_validation_id):
        receipt = plans.validation(snapshot.scope, rid)
        assert receipt.valid and not receipt.required_skips and not receipt.violations
    candidate = decode_candidate(plans.read_candidate(snapshot.scope, done.candidate_id))
    assert candidate.mode == ("FULL_SOLVE" if shift == 1 else "REPAIR")
    assert candidate.receipt.get("incumbent_id") == snapshot.sections["incumbent"][purpose]
    assert len(candidate.dispositions) == len(snapshot.census.by_id)
    return done, candidate


def _chain(plan, line):
    jobs = {a.phase.job.native_id: a for a in plan.assignments if a.phase.job.line == line}
    assert set(jobs) == set("ABC")
    a, b, c = (jobs[key] for key in "ABC")
    for task in (a, b, c):
        assert task.end - task.start == timedelta(minutes=20)
        assert len(task.crew) == 1 and task.crew[0].person.namespace == "fixture-demo"
        assert task.crew[0].role == "MECHANIC" and task.crew[0].person.native_id
    assert a.end == b.start and b.end == c.start
    return a, b, c


def _priced_chain(plan, start, late):
    chain = _chain(plan, 1302)
    assert chain[0].start == start
    outcome = next(row for row in plan.aircraft_outcomes if row["line"] == 1302)
    assert outcome["completion"].finish_minute == to_minute(chain[-1].end)
    cost = outcome["cost"]
    assert cost.status == ("CONDITIONAL" if plan.purpose == "FORECAST" else "KNOWN")
    assert cost.due_minute == to_minute(DUE) and cost.delay_minutes == late
    assert cost.daily_rate_cents == RATE and cost.penalty_cents == Fraction(RATE * late, 1440)
    return chain


def _held(snapshot, plan):
    dispositions = {row["job"]: row for row in plan.dispositions}
    for job in "ABC":
        row = dispositions[snapshot.census.job_index[1302, job]]
        assert row["disposition"] == "BLOCKED"
        assert row["reason"].startswith(
            "PART_NOT_RECEIVED" if job == "A" else "PREDECESSOR_NOT_EXECUTABLE"
        )
    outcome = next(row for row in plan.aircraft_outcomes if row["line"] == 1302)
    assert outcome["completion"].finish_minute is None
    assert outcome["cost"].status == "UNKNOWN" and outcome["cost"].penalty_cents is None


def _frozen(app, first):
    plans, scope = app.repositories.plans, app.settings.scope_key
    goals = load_registry(app, app.clock.now()).goals
    original = {k: g for k, g in goals.items() if g.plan_id == first.plan_id}
    assert len(original) == 3 and all(g.b0 == 20 for g in original.values())
    assert {u.job.line for g in original.values() for u in g.units} == {1301}
    return (
        accepted_plan(plans, scope, first.plan_id),
        plans.read_stage(scope, first.stage_id),
        canonical_bytes(original),
    )


def _compare_full(app, snapshot, executable):
    # Diagnostic control only. Never replace either accepted head with a second plan.
    plans = app.repositories.plans
    before = plans.head(snapshot.scope, "FORECAST")
    result = _launch(
        app,
        {
            "source_run": snapshot.source_run_id,
            "purpose": "FORECAST",
            "planning": "full",
            "solver_enabled": False,
            "max_moves": 0,
            "budget_seconds": 30,
        },
    )
    assert result["status"] == "ok", result.get("code")
    check = result["validation"]
    assert check.valid and not check.required_skips and not check.violations
    full = decode_candidate(plans.read_candidate(snapshot.scope, result["candidate_id"]))
    assert full.mode == "FULL_SOLVE" and full.snapshot_id == snapshot.id
    assert full.receipt["incumbent_id"] == snapshot.sections["incumbent"]["FORECAST"]
    assert len(full.assignments) == 3
    _priced_chain(full, executable[0].start, 0)
    assert plans.head(snapshot.scope, "FORECAST") == before


def test_revised_eta_receipt_and_frozen_performance_across_shifts(tmp_path):
    heads = {"EXECUTABLE": None, "FORECAST": None}
    for shift in (1, 2, 3):
        app, snapshot = _admit_shift(tmp_path, shift)
        assert snapshot.census.lines == ((1301, 1302) if shift == 1 else (1302,))
        assert snapshot.sections["incumbent"] == heads
        accepted, executable = _publish(app, snapshot, "EXECUTABLE", shift)
        if shift == 3:
            # Use the shift 2 forecast as incumbent for both comparisons.
            _compare_full(app, snapshot, _chain(executable, 1302))
        forecast_head, forecast = _publish(app, snapshot, "FORECAST", shift)
        heads = {"EXECUTABLE": accepted.plan_id, "FORECAST": forecast_head.plan_id}
        assert forecast_head.goals == forecast_head.units == 0
        assert len(forecast.assignments) == len(snapshot.census.by_id)
        assert (
            accepted.goals == accepted.units == len(executable.assignments) == (0 if shift == 2 else 3)
        )
        if shift == 1:
            first = accepted
            frozen = _frozen(app, first)
            assert _checked(app, first.plan_id, _chain(executable, 1301)[0]).allowed
            assert _chain(forecast, 1301)[-1].end < DUE
        else:
            assert _frozen(app, first) == frozen

        # The later ETA invalidates shift 1 slots. Early receipt leaves the
        # revised slots feasible. R17.4 keeps those until a full solve.
        late = 71 if shift == 1 else 1511
        start = DUE + timedelta(minutes=late - 60)
        chain = _priced_chain(forecast, start, late)
        with pytest.raises(SqlError, match="NOT_EXECUTABLE_CAPABILITY"):
            dispatch_check(app, forecast_head.plan_id, chain[0].id)
        if shift < 3:
            _held(snapshot, executable)
            assert all("TIMED_ETA" in task.conditional_reasons for task in chain)
            assert all("PREDECESSOR_CONDITIONAL" in task.conditional_reasons for task in chain[1:])
            previous = chain
            continue

        assert all(task.conditional_reasons == ("SCHEDULED_ROSTER",) for task in chain)
        # Availability and qualification proofs are refreshed on each cut.
        for kept, prior in zip(chain, previous, strict=True):
            assert (kept.start, kept.crew[0].person) == (prior.start, prior.crew[0].person)
        released = _priced_chain(executable, snapshot.cutoff + timedelta(minutes=35), 0)
        assert _checked(app, accepted.plan_id, released[0]).allowed
        waiting = _checked(app, accepted.plan_id, released[1])
        assert not waiting.allowed and "PREDECESSOR_INCOMPLETE" in waiting.reasons
        goals = load_registry(app, app.clock.now()).goals
        assert len(goals) == 6 and {g.plan_id for g in goals.values()} == {
            first.plan_id,
            accepted.plan_id,
        }
        assert _frozen(app, first) == frozen
