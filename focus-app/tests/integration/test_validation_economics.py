"""G27–G28. Re-sealed candidates must remain faithful to releases and admitted rates."""

from dataclasses import replace
from datetime import datetime, time, timedelta
from fractions import Fraction
from zoneinfo import ZoneInfo

import pytest

from focus.codec import canonical_bytes, decode_canonical
from focus.contracts.planning import CandidatePlan
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.timebase import to_minute
from focus.validation.plan import validate
from tests.integration.test_economic_steering import steering_context
from tests.unit.test_decoder import _admit, _small_source
from tests.unit.test_engine_context import snapshot
from tests.unit.test_validation_core import _change

__all__ = ["snapshot"]


def _trial(ctx):
    run, candidate, check = solve(ctx, max_moves=0, max_repairs=0, solver_enabled=False)
    for receipt in (check, *(r for _, r in run.retained)):
        assert receipt.valid and not receipt.required_skips and not receipt.violations, receipt
        assert receipt.check_counts["E_ECONOMICS"] == len(ctx.snapshot.census.lines)
    return ctx.snapshot, candidate


@pytest.fixture(scope="module")
def estimated(tmp_path_factory):
    return _trial(steering_context(tmp_path_factory.mktemp("economic-validation"), missing_model=9))


@pytest.fixture(scope="module")
def forecast(snapshot):
    return _trial(EngineContext.from_snapshot(snapshot, "FORECAST"))


def _alter(plan, line, **updates):
    rows = tuple({**row, **updates} if row["line"] == line else row for row in plan.aircraft_outcomes)
    return _change(plan, aircraft_outcomes=rows)


def _reject(cut, candidate, code="ECONOMICS_MISMATCH"):
    for kind in ("PATH", "FINAL"):
        check = validate(cut, cut.policy, candidate, kind=kind)
        assert not check.valid and check.required_skips == 0
        assert check.coverage["E_ECONOMICS"].status == "CHECKED"
        assert ("E_ECONOMICS", code) in {(v.check, v.code) for v in check.violations}
        assert "PLAN_HASH_MISMATCH" not in {v.code for v in check.violations}


def test_exact_d36_rate_prorates_by_minute_and_survives_opaque_reload(estimated):
    snap, plan = estimated
    row = next(r for r in plan.aircraft_outcomes if r["line"] == 1302)
    cost = row["cost"]
    term = snap.sections["economics"][1302]
    due = datetime.combine(
        term.cs744_unload + timedelta(days=3), time.min, ZoneInfo("America/New_York")
    )
    assert cost.due_minute == to_minute(due)
    assert cost.delay_minutes == row["completion"].finish_minute - cost.due_minute > 0
    assert cost.daily_rate_cents == Fraction(81716776, 13)
    assert cost.penalty_cents == cost.daily_rate_cents * cost.delay_minutes / 1440
    assert cost.unavoidable_cents + cost.controllable_cents == cost.penalty_cents
    restored = decode_canonical(canonical_bytes(plan), CandidatePlan)
    original = validate(snap, snap.policy, plan)
    assert original.valid and canonical_bytes(original) == canonical_bytes(
        validate(snap, snap.policy, restored)
    )


@pytest.mark.parametrize(
    "field",
    [
        "due_minute",
        "delay_minutes",
        "daily_rate_cents",
        "penalty_cents",
        "unavoidable_cents",
        "controllable_cents",
    ],
)
def test_tampered_price_or_due_is_rejected(estimated, field):
    snap, plan = estimated
    cost = plan.aircraft_outcomes[-1]["cost"]
    amount = getattr(cost, field)
    step = Fraction(1, 1440) if isinstance(amount, Fraction) else 1
    tampered = replace(cost, **{field: amount + step})
    _reject(snap, _alter(plan, cost.line, cost=tampered))


@pytest.mark.parametrize(
    "change",
    [
        {"customer": "BA"},
        {"operator": "British Airways"},
        {"minor_model": 10},
        {"source": "assumed without sample"},
        {"daily_rate_cents": Fraction(81716777, 13)},
    ],
)
def test_d36_estimate_must_match_minor_model_operator_and_provenance(estimated, change):
    snap, plan = estimated
    (estimate,) = plan.receipt["model_rate_estimates"]
    _reject(
        snap, _change(plan, receipt={**plan.receipt, "model_rate_estimates": ({**estimate, **change},)})
    )


def test_completion_requires_actual_assignment_and_not_a_declared_release(estimated):
    snap, plan = estimated
    final = plan.aircraft_outcomes[0]["completion"]
    missing = tuple(a for a in plan.assignments if a.phase.job.id != final.last_job)
    assert len(missing) < len(plan.assignments)
    _reject(snap, _change(plan, assignments=missing), "COMPLETION_MISMATCH")
    _reject(
        snap,
        _alter(plan, final.line, completion=replace(final, finish_minute=final.finish_minute + 1)),
        "COMPLETION_MISMATCH",
    )


def test_every_aircraft_appears_exactly_once(estimated):
    snap, plan = estimated
    first, second = plan.aircraft_outcomes
    for rows in ((first,), (first, first), (first, second, second), (first, {**second, "line": 9090})):
        _reject(snap, _change(plan, aircraft_outcomes=rows), "COMPLETION_MISMATCH")


def test_exact_operator_conditional_and_unknown_do_not_collapse_to_known_or_zero(forecast):
    snap, plan = forecast
    exact = snap.sections["economics"][1301]
    assert (exact.customer_code, exact.operator_name, exact.minor_model) == (
        "BA",
        "British Airways",
        10,
    )
    rows = {r["line"]: r for r in plan.aircraft_outcomes}
    assert rows[1301]["cost"].daily_rate_cents == Fraction(8437207)
    other = rows[1302]["cost"].daily_rate_cents
    _reject(snap, _alter(plan, 1301, cost=replace(rows[1301]["cost"], daily_rate_cents=other)))
    conditional = rows[1305]["completion"]
    assert conditional.state == "CONDITIONAL"
    # Also remove the candidate's labels. The source ETA still makes this a conditional finish.
    assignments = tuple(
        replace(a, conditional_reasons=()) if a.phase.job.line == 1305 else a for a in plan.assignments
    )
    no_labels = _change(plan, assignments=assignments)
    _reject(
        snap,
        _alter(no_labels, 1305, completion=replace(conditional, state="KNOWN")),
        "COMPLETION_MISMATCH",
    )
    unresolved = rows[1306]
    assert unresolved["completion"].first_unplaced
    assert (
        unresolved["cost"].reason == "COMPLETION_UNKNOWN" and unresolved["cost"].penalty_cents is None
    )
    _reject(snap, _alter(plan, 1306, cost=replace(unresolved["cost"], penalty_cents=Fraction(0))))
    _reject(
        snap,
        _alter(plan, 1306, completion=replace(unresolved["completion"], first_unplaced=None)),
        "COMPLETION_MISMATCH",
    )


def test_missing_due_stays_unknown_even_with_completed_work_and_an_estimated_rate(tmp_path):
    source, rows = _small_source(["FX-1301-J01"])
    rows["cs_windows"][0]["CONTROL_STATION"] = 743
    rows["master_task_list"][0]["CURRENT_CONTROL_STATION"] = "0743"
    snap, plan = _trial(_admit(tmp_path, source))
    (row,) = plan.aircraft_outcomes
    assert row["completion"].state == "KNOWN"
    assert row["cost"].reason == "DUE_UNKNOWN" and row["cost"].penalty_cents is None
    (estimate,) = plan.receipt["model_rate_estimates"]
    assert (estimate["operator"], estimate["minor_model"]) == ("Qatar Airways", 10)
    _reject(
        snap, _alter(plan, 1301, cost=replace(row["cost"], status="KNOWN", penalty_cents=Fraction(0)))
    )


def test_objective_and_comparison_metadata_are_recomputed(estimated):
    snap, plan = estimated
    receipt = plan.receipt
    comparison = receipt["baseline_comparison"]
    for name, replacement in (
        ("objective", {**receipt["objective"], "cost_known": 0}),
        ("criticality", {**receipt["criticality"], "highest_cost_per_day_usd": None}),
        ("baseline_comparison", {**comparison, "final_costs": comparison["baseline_costs"]}),
        ("baseline_comparison", {**comparison, "final_key": comparison["baseline_key"]}),
        ("baseline_comparison", {**comparison, "improved_level": "signature"}),
        ("baseline_comparison", {**comparison, "baseline_costs": comparison["final_costs"]}),
        ("disposition_counts", {}),
        ("readiness_gaps", {}),
        ("jobs", receipt["jobs"] + 1),
        ("phases", receipt["phases"] + 1),
    ):
        _reject(snap, _change(plan, receipt={**receipt, name: replacement}))


def _edit_key(plan, key, **changes):
    comparison = {**plan.receipt["baseline_comparison"], "final_key": key}
    return _change(
        plan, objective_key=key, receipt={**plan.receipt, "baseline_comparison": comparison}, **changes
    )


def test_resealed_key_must_match_actual_crew_duty_and_inventory(forecast):
    snap, plan = forecast
    for field, value in plan.objective_key:
        altered = value + 1 if field != "signature" else "SIG-" + "0" * 64
        key = tuple((k, altered if k == field else v) for k, v in plan.objective_key)
        _reject(snap, _edit_key(plan, key))
    # Lower comparison levels can be reordered by policy, never by a plan.
    reordered = list(plan.objective_key)
    reordered[4], reordered[7] = reordered[7], reordered[4]
    _reject(snap, _edit_key(plan, tuple(reordered)))


def test_deferred_counts_come_from_phases_not_jobs_or_repair_hints(forecast):
    snap, plan = forecast
    receipt = plan.receipt
    deferred = sum(len(row["deferred"]) for row in plan.dispositions)
    assert deferred > 0 and deferred == dict(plan.objective_key)["deferred_phases"]
    assert deferred == sum(receipt["deferred_by_reason"].values())
    _reject(snap, _change(plan, receipt={**receipt, "deferred_by_reason": {"FABRICATED": deferred}}))
    planning = {**receipt["planning"], "deferred_phases": deferred - 1}
    comparison = {**receipt["baseline_comparison"], "planning": planning}
    for declared in (receipt["planning"], planning):
        modified = {**receipt, "planning": declared, "baseline_comparison": comparison}
        _reject(snap, _change(plan, receipt=modified))


def test_locked_wait_spanning_overtime_contributes_to_both_totals(tmp_path):
    source, rows = _small_source(["FX-1301-J01"])
    rows["ot_authorizations"].append(
        {
            "TEAM": "PROD-A",
            "SHIFT_NUMBER": 1,
            "DATE_FROM": "2026-10-26",
            "DATE_TO": "2026-10-26",
            "MINUTES": 60,
            "AUTHORITY": "DEMO",
            "EVIDENCE_REF": "OT-60",
        }
    )
    rows["carry_in"].append(
        {
            "PERSON_KEY": "FX-A1-008",
            "KIND": "WAIT",
            "LINE_NUMBER": 1301,
            "SOI": None,
            "START_UTC": "2026-10-26T18:15:00Z",
            "END_UTC": "2026-10-26T18:45:00Z",
            "EVIDENCE_REF": "DEMO-CARRY",
            "CARRY_IN_KEY": "DEMO-CARRY",
        }
    )
    snap, plan = _trial(_admit(tmp_path, source))
    (carry,) = [item for item in plan.duties if item.kind == "CARRY_IN"]
    key = dict(plan.objective_key)
    assert key["travel_plus_wait_minutes"] == 30
    assert key["ot_minutes"] == carry.ot_minutes == 15
    key["ot_minutes"] = 0
    duties = tuple(
        replace(d, regular_minutes=30, ot_minutes=0) if d is carry else d for d in plan.duties
    )
    # Also forge the duty row to match both reported keys. The authorized
    # OT window is still frozen in the snapshot and V4 reconstructs the split.
    _reject(snap, _edit_key(plan, tuple(key.items()), duties=duties))


def test_forged_path_marker_cannot_remove_final_metadata(estimated):
    snap, plan = estimated
    receipt = {k: v for k, v in plan.receipt.items() if k != "model_rate_estimates"}
    forged = _change(plan, receipt={**receipt, "path": "neutral_seed"})
    check = validate(snap, snap.policy, forged)
    assert not check.valid and any(
        v.check == "E_ECONOMICS" and v.detail == "model_rate_estimates" for v in check.violations
    )
