"""Two consecutive synthetic executable cuts with a released hold and a simulated part receipt."""

import argparse
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from zoneinfo import ZoneInfo

from focus.calendar import ShiftPolicy, build_shift
from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.projections import projection_manifest, projection_rows
from focus.data.registry import REGISTRY
from focus.data.runtime_store import RuntimeRepositories
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.engine.commitments import incumbent_from_candidate, record_accepted_incumbent
from focus.engine.max.optimizer.orchestrator import run_plan
from focus.engine.model import EngineContext
from focus.policy import load_policy_set
from focus.runtime import build_services
from focus.simulation.position_trial import (
    TRIAL_STATIONS,
    _economics,
    _placements,
    _windows,
    build_position_fixture,
)
from focus.simulation.production_workload import WorkloadProfile
from focus.timebase import from_minute
from focus.validation.plan import REQUIRED_CHECKS

DAY = date(2026, 10, 26)
PROFILE = WorkloadProfile(12, 4, open_rework_percent=100)
STATIONS = tuple(map(str, TRIAL_STATIONS))
PURPOSE = "EXECUTABLE"


def inputs(cutoff, zone, completed, absent):
    """Generate complete source documents. Timing, capacity, qualifications and rate inputs stay intact."""
    variant = build_position_fixture(50, profile=PROFILE)
    rows = {dataset: doc["rows"] for dataset, doc in variant.datasets.items()}
    stamp = cutoff.isoformat().replace("+00:00", "Z")
    refresh = (cutoff - timedelta(minutes=5)).astimezone(zone).replace(tzinfo=None).isoformat()
    for name, doc in variant.datasets.items():
        receipt = doc["receipt"]
        spec = REGISTRY[name]
        receipt["captured_at_utc"] = stamp
        if "covered_through_utc" in receipt:
            receipt["covered_through_utc"] = stamp
        if spec.layer == "SOURCE" and spec.row_clock_column and not spec.cutoff_column:
            for row in rows[name]:
                row[spec.row_clock_column] = refresh

    # A physically received part on line 1349 has dated event evidence, even though
    # its old estimated arrival in the shortage listing is later. Keep both records.
    record = next(r["RECORD_ID"] for r in rows["etracs_active"] if r["LINE_NUMBER"] == 1349)
    event = dict(
        rows["part_events"][0],
        RECORD_ID=record,
        EVENT="RECEIVED",
        EFFECTIVE_AT_UTC="2026-10-26T09:31:00Z",
        OBSERVED_AT_UTC="2026-10-26T09:34:00Z",
        EVIDENCE_REF=f"synthetic-dock-{record}",
        PART_EVENT_KEY=f"synthetic-receipt-{record}",
    )
    rows["part_events"].append(event)
    # The fixture's work-order and buyoff sources agree on the released status.
    # First-position jobs with final QA start in S2 after a synthetic document
    # release. This keeps a WORK-done / QA-only handoff out of this trial.
    gated = {
        (r["LINE_NUMBER"], r["SHOP_ORDER_IDENTIFIER"])
        for r in rows["buyoff_plan"]
        if r["FINAL_QUALITY_INSP"]
    }
    gate_count = 0
    for r in rows["master_task_list"]:
        if (
            r["CURRENT_CONTROL_STATION"] == "700"
            and (r["LINE_NUMBER"], r["SHOP_ORDER_IDENTIFIER"]) in gated
        ):
            assert r["FIRST_AVAILABLE"] is None
            r["FIRST_AVAILABLE"] = "2026-10-26T14:30:00"
            gate_count += 1
    assert gate_count == 50
    releases = []
    for name in ("master_task_list", "buyoff_plan"):
        for r in rows[name]:
            key = r["LINE_NUMBER"], r["SHOP_ORDER_IDENTIFIER"]
            if r["SHOP_ORDER_STATUS"] == "ON HOLD":
                releases.append(key)
                r["SHOP_ORDER_STATUS"] = "AVAILABLE"
            if key in completed:
                r["SHOP_ORDER_STATUS"] = "COMPLETE"
                if name == "master_task_list":
                    first, last = completed[key]
                    r["ACT_START"] = first.astimezone(zone).replace(tzinfo=None).isoformat()
                    r["ACT_COMP"] = last.astimezone(zone).replace(tzinfo=None).isoformat()
    assert len(releases) == 2 and releases[0] == releases[1] and releases[0][0] == 1350
    for row in rows["neo_graph_rework"]:
        if (row["LINE_NUMBER"], row["CHILD_SOI"]) in completed:
            row["CHILD_STATUS"] = "COMPLETE"
    rows["attendance_shift"].clear()
    if absent:
        rows["attendance_shift"].append(
            {
                "BEMS_ID": absent,
                "PRODUCTION_DAY": DAY.isoformat(),
                "SHIFT_NUMBER": 2,
                "PRESENT": False,
                "HOURS": None,
                "LOAD_TIMESTAMP": refresh,
                "SOURCE": "DEMO",
            }
        )
    for doc in variant.datasets.values():
        doc["receipt"]["certified_empty"] = not doc["rows"]
    facts = {
        "received_event": event,
        "p0_inspection_jobs_released_1430": gate_count,
        "status_release": {
            "line": releases[0][0],
            "soi": releases[0][1],
            "status": "AVAILABLE",
            "sources": ("master_task_list", "buyoff_plan"),
            "loaded_local": refresh,
        },
        "attendance": rows["attendance_shift"],
        "complete": len(completed),
    }
    return variant, facts


def admit(cfg, policies, store, cutoff, completed, absent, prior):
    zone = ZoneInfo(ShiftPolicy.from_policy(policies.planning).timezone)
    source = Sources(store, clock=FixedClock(cutoff))
    fixture, facts = inputs(cutoff, zone, completed, absent)
    with TemporaryDirectory() as tmp:
        target = Path(tmp) / "fixtures" / "inputs" / cfg.scenario_id
        fixture.write(target)
        key = content_sha256((cutoff, fixture.datasets, prior))
        req = AcquireRequest("fixture", cfg.scope_key, cutoff, key, scenario=cfg.scenario_id)
        deps = Dependencies(replace(cfg, app_root=Path(tmp)), policies, source, Snapshots(store))
        result = acquire_admit(req, deps)
    if result.outcome != "PROMOTED":
        raise ValueError(result.outcome, result.reject_code, result.reject_detail)
    snap = rebuild_from_run(
        result.run_id, source, deps.policy, req.code_ref, settings=cfg, policy_set=policies
    )
    verified = deps.snapshots.get_verified(snap.id, projection_manifest(projection_rows(snap)))
    assert verified and snap.id == result.snapshot_id and snap.payload.raw == verified.payload.raw
    assert snap.sections["incumbent"][PURPOSE] == prior
    assert len(snap.census.lines) == 50 and len(snap.census.by_id) == 800
    assert len(snap.census.verified_complete) == len(completed)
    return snap, facts


def setup(root):
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(root), "FOCUS_ROLE": "app"})
    policies = load_policy_set(cfg)
    store = FixtureStore(root / cfg.scenario_id)
    shifts = ShiftPolicy.from_policy(policies.planning)
    cuts = [
        from_minute(build_shift(DAY, n, shifts, cfg.site).start) - timedelta(minutes=20) for n in (1, 2)
    ]
    return cfg, policies, store, cuts


def execute(cfg, policies, store, cutoff, completed, absent=None, prior=None):
    started = perf_counter_ns()
    snap, facts = admit(cfg, policies, store, cutoff, completed, absent, prior)
    admitted = perf_counter_ns()
    services = build_services(
        cfg, repositories=RuntimeRepositories(store), clock=FixedClock(cutoff + timedelta(minutes=10))
    )
    ctx = EngineContext.from_snapshot(snap, PURPOSE)
    run, plan, check, decision = run_plan(
        ctx, services, purpose=PURPOSE, requested_mode="auto", max_moves=0, solver_enabled=False
    )
    validated = perf_counter_ns()
    assert check.valid and check.kind == "FINAL" and not check.violations and not check.required_skips
    assert check.candidate_id == plan.id and check.plan_sha == plan.sha
    assert all(
        check.coverage[k].status == ("VACUOUS" if k == "E_COMMITMENT" and prior is None else "CHECKED")
        and check.coverage[k].required
        for k in REQUIRED_CHECKS
    )
    summary = {
        "decision": decision,
        "stop_reason": run.stop_reason,
        "stages": run.stages,
        "coverage": check.coverage,
        "purpose": plan.purpose,
        "mode": plan.mode,
        "first_pass_ms": run.first_pass_ms,
        "search_ms": run.search_ms,
        "source_run": snap.source_run_id,
        "candidate": plan.id,
        "snapshot": snap.id,
        "run_id": snap.source_run_id,
        "cutoff": cutoff,
        "policy_sha": check.policy_sha,
        "decision_digest": plan.receipt["decision_digest"],
        "validation_id": check.id,
        "violations": len(check.violations),
        "required_skips": check.required_skips,
        "planning": plan.receipt["planning"],
        "commitments": plan.receipt["incumbent"],
        "gaps": snap.gaps_summary,
        "facts": facts,
        "economics": _economics(snap, plan),
        "windows": _windows(snap, STATIONS, PROFILE),
        "scheduling": _placements(snap, plan, STATIONS, PROFILE),
        "timings_ms": {
            "source_setup_through_verified_replay": (admitted - started) // 1_000_000,
            "context_through_final_validation": (validated - admitted) // 1_000_000,
            "cut_through_final_validation": (validated - started) // 1_000_000,
        },
    }
    return services, ctx, plan, summary


def _crew(a):
    return tuple(role.person.native_id for role in a.crew)


def inspect(summary, ctx, plan):
    by_person = defaultdict(list)
    by_line = Counter()
    for assignment in plan.assignments:
        line = assignment.phase.job.line
        by_line[line] += 1
        for person in _crew(assignment):
            by_person[person].append((assignment.start, assignment.end, line))
    for entries in by_person.values():
        assert all(x[1] <= y[0] for x, y in pairwise(sorted(entries)))
    counts = summary["scheduling"]["dispositions"]
    assert sum(counts.values()) == 800 and counts["VERIFIED_COMPLETE"] == summary["facts"]["complete"]
    assert not counts["BLOCKED"]
    terms = summary["economics"]
    assert all(row["daily_cents"] is not None for row in terms["lines"])
    assert terms["unknown_completions"] == sum(row["penalty_cents"] is None for row in terms["lines"])
    assert (
        sum(row["penalty_cents"] for row in terms["lines"] if row["penalty_cents"] is not None)
        == terms["known_subtotal_cents"]
    )
    if not terms["unknown_completions"]:
        assert terms["known_subtotal_cents"] > 0
        assert counts["SCHEDULED"] + counts["VERIFIED_COMPLETE"] == 800
        assert set(by_line) == set(ctx.snapshot.census.lines)
    deferred = [
        {"job": ctx.snapshot.census.label(r["job"]), "reason": r["reason"]}
        for r in plan.dispositions
        if r["disposition"] == "DEFERRED"
    ]
    summary["job_deferral_reasons"] = Counter(r["reason"].partition(":")[0] for r in deferred)
    summary["deferred_jobs"] = deferred
    summary["cross_aircraft_dependencies"] = 0  # _placements checked both endpoints for every link.
    summary["assignments_per_aircraft"] = {
        str(line): by_line[line] for line in ctx.snapshot.census.lines
    }
    summary["workers_on_multiple_lines"] = sum(
        1 for slots in by_person.values() if len({t[2] for t in slots}) > 1
    )
    summary["crew_overlaps"] = 0
    summary["aircraft_with_assignments"] = len(by_line)
    assert summary["workers_on_multiple_lines"] > 0


def shift_inputs(ctx, plan, cutoff, role):
    # Simulate only whole jobs released before the synthetic observation clock.
    observed = cutoff - timedelta(minutes=5)
    by_job = defaultdict(list)
    for a in plan.assignments:
        by_job[a.phase.job.id].append(a)
    completed = {}
    for row in plan.dispositions:
        release = from_minute(row["release_minute"])
        key = ctx.snapshot.census.by_id[row["job"]].key
        if release <= observed:
            completed[key.line, key.native_id] = (min(a.start for a in by_job[row["job"]]), release)
    assert all(
        (a.phase.job.line, a.phase.job.native_id) in completed
        for a in plan.assignments
        if a.start < cutoff
    ), [
        (a.phase.job.native_id, a.start, a.end)
        for a in plan.assignments
        if a.start < cutoff and (a.phase.job.line, a.phase.job.native_id) not in completed
    ]
    # Deterministic choice by fewest prior assignment segments, then by person key.
    # Compare one inspector and one mechanic from the same shift and head.
    on_shift = [a for a in plan.assignments if a.pool.shift_date == DAY and a.pool.shift_number == 2]
    counts = Counter(
        p
        for a in on_shift
        if (a.pool.team == "QA" if role == "inspector" else a.pool.team == "PROD-A")
        for p in _crew(a)
    )
    person = min(counts, key=lambda k: (counts[k], k))
    affected = sorted([a for a in on_shift if person in _crew(a)], key=lambda a: a.start)
    assert affected and completed
    return completed, person, affected


def trial(root, role):
    cfg, policies, store, cuts = setup(root)
    services, ctx, plan, r1 = execute(cfg, policies, store, cuts[0], {})
    inspect(r1, ctx, plan)
    assert r1["economics"]["unknown_completions"] == 0
    assert r1["decision"].ran == "FULL_SOLVE" and r1["planning"]["target_shift"].number == 1
    started = perf_counter_ns()
    prior = incumbent_from_candidate(ctx, plan)
    assert len(prior.assignments) == len(plan.assignments)
    plan_id = record_accepted_incumbent(services, prior)
    r1["timings_ms"]["fixture_prior_record"] = (perf_counter_ns() - started) // 1_000_000
    complete, person, affected = shift_inputs(ctx, plan, cuts[1], role)
    services, current, repaired, r2 = execute(cfg, policies, store, cuts[1], complete, person, plan_id)
    inspect(r2, current, repaired)
    assert r2["decision"].ran == "REPAIR" and r2["decision"].reason == "AUTO_REPAIR"
    assert r2["planning"]["target_shift"].number == 2
    assert r2["commitments"]["head_at_schedule"] == r2["commitments"]["head_at_admission"] == plan_id
    assert not r2["commitments"]["head_moved"]
    assert services.repositories.plans.head(current.snapshot.scope, PURPOSE).plan_id == plan_id
    if role == "inspector":
        assert r2["economics"]["unknown_completions"] == 0
    assert all(
        person not in _crew(a)
        for a in repaired.assignments
        if a.pool.shift_date == DAY and a.pool.shift_number == 2
    )
    replacements = []
    commitments = {r.incumbent_assignment_id: r for r in repaired.commitment_results}
    rows = {a.id: a for a in plan.assignments}
    details = [
        {
            "line": rows[key].phase.job.line,
            "soi": rows[key].phase.job.native_id,
            "phase": rows[key].phase.kind,
            "outcome": r.outcome,
            "reason": r.reason,
            "previous_start": rows[key].start,
        }
        for key, r in sorted(commitments.items())
        if r.outcome in ("MOVED", "UNSAFE", "DEFERRED", "CREW_CHANGED")
    ]
    for a in affected:
        replacement = next((b for b in repaired.assignments if b.phase.id == a.phase.id), None)
        replacements.append(
            {
                "line": a.phase.job.line,
                "job": a.phase.job.native_id,
                "phase": a.phase.kind,
                "previous_start": a.start,
                "previous_crew": _crew(a),
                "new_start": replacement.start if replacement else None,
                "outcome": commitments[a.id].outcome,
                "new_crew": _crew(replacement) if replacement else (),
            }
        )
    return {
        "scope": "Synthetic 50-aircraft staged commitments, final candidates only. No live reads or publication.",
        "profile": PROFILE.parameters(),
        "accepted_prior": plan_id,
        "absence": person,
        "role": role,
        "affected": replacements,
        "commitment_changes": details,
        "prior_assignment_count": len(plan.assignments),
        "full": r1,
        "repair": r2,
        "progress_digest": content_sha256(
            [(line, native, start, end) for (line, native), (start, end) in sorted(complete.items())]
        ),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", choices=("inspector", "mechanic"), default="inspector")
    with TemporaryDirectory() as tmp:
        print(canonical_bytes(trial(Path(tmp), parser.parse_args().role)).decode())
