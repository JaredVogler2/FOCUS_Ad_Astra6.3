"""Reduced synthetic through-delivery audit. Run from focus-app with python -m evidence.30.dated.reduced."""

from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.codec import canonical_bytes
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.engine.benchmark import _peak_rss_kib
from focus.engine.max.optimizer import sweep_trial
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.native import _trial_kernel
from focus.simulation.benchmark_receipts import fleet_counts, provenance
from focus.timebase import from_minute, next_local_midnight, to_minute
from focus.validation.plan import REQUIRED_CHECKS
from tests.unit.test_decoder import _admit

SPEC = FleetSpec(
    aircraft=50,
    baseline_tasks=64,
    rework_tasks=40,
    release_lead_days=30,
    horizon_days=90,
    etrac_dates="complete",
)


def _check_parts(snapshot, forecast, forecast_starts, blocked):
    """Reconcile dated source obligations and line-local finish-to-start edges against actual job spans."""
    census = snapshot.census.by_id
    shortages = snapshot.sections["parts"].shortages
    floors = {}
    for part in shortages:
        assert part.ecd and part.scope_keys and part.received_at is None and part.eta_at is None
        floor = to_minute(next_local_midnight(part.ecd, snapshot.sections["calendars"].timezone))
        for job in part.scope_keys:
            assert census[job].key.line == part.line and forecast_starts[job] >= floor
            assert job in blocked
            if job not in floors or floor > floors[job][0]:
                floors[job] = floor, part
    releases = {d["job"]: d["release_minute"] for d in forecast.dispositions}
    edges = snapshot.sections["graph"].topology.edges
    counts = Counter()
    trace = None
    for edge in edges:
        pred, succ = edge.pred_job, edge.succ_job
        assert census[pred].key.line == census[succ].key.line == edge.line
        if not edge.hard or edge.type != "FS":
            continue
        counts["hard_fs"] += 1
        assert releases[pred] + edge.lag_minutes <= forecast_starts[succ]
        if pred not in floors:
            continue
        counts["hard_fs_from_dated_job"] += 1
        floor, part = floors[pred]
        if floor > to_minute(snapshot.cutoff) and part.used_on_job == pred and trace is None:
            trace = {
                "line": edge.line,
                "item": part.item_number,
                "ecd": part.ecd,
                "release_floor": from_minute(floor),
                "predecessor": census[pred].key.native_id,
                "start": from_minute(forecast_starts[pred]),
                "release": from_minute(releases[pred]),
                "lag_minutes": edge.lag_minutes,
                "successor": census[succ].key.native_id,
                "successor_start": from_minute(forecast_starts[succ]),
            }
    assert trace and counts["hard_fs_from_dated_job"]
    return {
        "dated_shortages": len(shortages),
        "direct_scope_jobs": len(floors),
        **counts,
        "example": trace,
    }


def _plan(snapshot, purpose, kernel):
    start = perf_counter_ns()
    ctx = EngineContext.build(snapshot, snapshot.policy, purpose)
    with sweep_trial.enabled(kernel) as trial:
        run, plan, gate = solve(ctx, solver_enabled=False, max_moves=0, seed=SPEC.seed)
    elapsed_ms = (perf_counter_ns() - start) // 1_000_000
    assert (
        plan.snapshot_id == snapshot.id and gate.candidate_id == plan.id and gate.plan_sha == plan.sha
    )
    assert gate.kind == "FINAL" and gate.valid and not gate.violations and not gate.required_skips
    for name in REQUIRED_CHECKS:
        check = gate.coverage[name]
        assert check.required and (
            check.status == "CHECKED"
            and gate.check_counts[name] > 0
            or (
                name == "E_COMMITMENT"
                and check.status == "VACUOUS"
                and check.reason
                and not snapshot.sections["incumbent"].get(purpose)
            )
        )
    census = snapshot.census.by_id
    status = {d["job"]: d["disposition"] for d in plan.dispositions}
    assert len(plan.dispositions) == len(census) and status.keys() == census.keys()
    roster = {p.key for p in snapshot.sections["workforce"].people.values()}
    workers = defaultdict(set)
    starts = {}
    for a in plan.assignments:
        job = a.phase.job.id
        starts[job] = min(to_minute(a.start), starts.get(job, to_minute(a.start)))
        for seat in a.crew:
            assert seat.person in roster
            workers[seat.person].add(a.phase.job.line)
    assert {job for job, value in status.items() if value != "BLOCKED"} == starts.keys()
    shared = sum(len(lines) > 1 for lines in workers.values())
    assert shared > 0
    evidence = {
        "plan_id": plan.id,
        "final_validation": gate,
        "timed_ms": elapsed_ms,
        "validation_ms": run.final_ms,
        "decision_digest": plan.receipt["decision_digest"],
        "dispositions": dict(Counter(status.values())),
        "named_crew": len(workers),
        "crew_working_multiple_lines": shared,
        "assignments": len(plan.assignments),
        "start_searches": dict(trial.calls),
        "objective": plan.receipt["objective"],
        "stop": plan.receipt["stop_reason"],
        "warnings": plan.receipt["warnings"],
        "algorithm": plan.receipt["algorithm"],
        "budget_seconds": plan.receipt["budget_seconds"],
    }
    return evidence, plan, starts


def measure():
    origin = provenance()
    kernel = _trial_kernel()
    start = perf_counter_ns()
    fleet = build_fleet(SPEC)
    inventory = fleet.inventory_summary()
    with TemporaryDirectory() as folder:
        snapshot = _admit(Path(folder), fleet).snapshot
    admitted_ms = (perf_counter_ns() - start) // 1_000_000
    counts = fleet_counts(snapshot)
    assert counts["aircraft"] == 50 and set(snapshot.census.lines) == set(fleet.aircraft)
    assert counts["all_jobs"] == counts["open_jobs"] == inventory["all_jobs"]
    executable, _, released = _plan(snapshot, "EXECUTABLE", kernel)
    blocked = set(snapshot.census.by_id) - released.keys()
    assert blocked and executable["dispositions"]["BLOCKED"] == len(blocked)
    forecast, plan, starts = _plan(snapshot, "FORECAST", kernel)
    assert forecast["dispositions"] == {"CONDITIONAL": counts["all_jobs"]}
    assert len(plan.aircraft_outcomes) == 50
    delivery = []
    for row in plan.aircraft_outcomes:
        line = row["line"]
        econ, completion, cost = snapshot.sections["economics"][line], row["completion"], row["cost"]
        assert completion.state == "CONDITIONAL" and completion.finish_minute is not None
        late = max(0, completion.finish_minute - econ.due_minute)
        assert late == cost.delay_minutes and cost.penalty_cents == econ.daily_rate_cents * late / 1440
        delivery.append(
            {
                "line": line,
                "due": from_minute(econ.due_minute),
                "finish": from_minute(completion.finish_minute),
                "delay_minutes": late,
                "penalty_cents": cost.penalty_cents,
                "daily_rate_cents": econ.daily_rate_cents,
            }
        )
    late = sum(row["delay_minutes"] > 0 for row in delivery)
    assert late and {row["line"] for row in delivery} == set(fleet.aircraft)
    audit = _check_parts(snapshot, plan, starts, blocked)
    assert audit["dated_shortages"] == len(fleet.datasets["etracs_active"]["rows"])
    return {
        **origin,
        "synthetic": True,
        "scope": "Reduced density, local fixture admission and replay, two plans and audit. No SQL, publication or display.",
        "spec": SPEC,
        "policy_id": snapshot.policy_id,
        "policy_sha": snapshot.policy.semantic_sha,
        "solver": False,
        "max_moves": 0,
        "global_optimality_proven": plan.global_optimality_proven,
        "cut": snapshot.cutoff,
        "snapshot_id": snapshot.id,
        "fleet": counts,
        "visible_baseline": inventory["baseline_jobs"],
        "visible_rework": inventory["rework_jobs"],
        "executable": executable,
        "forecast": forecast,
        "material_and_precedence": audit,
        "deliveries": delivery,
        "late_aircraft": late,
        "total_conditional_penalty_cents": sum(row["penalty_cents"] for row in delivery),
        "fixture_admission_and_replay_ms": admitted_ms,
        "through_audit_ms": (perf_counter_ns() - start) // 1_000_000,
        "peak_rss_kib": _peak_rss_kib(),
    }


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions to run the dated fleet audit")
    print(canonical_bytes(measure()).decode())
