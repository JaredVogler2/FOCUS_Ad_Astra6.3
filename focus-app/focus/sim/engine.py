"""Plan at a synthetic cut, accept only independently checked results, and freeze obligations."""

import json
from dataclasses import dataclass, replace
from fractions import Fraction

from focus.calendar import site_timezone
from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256
from focus.engine.commitments import incumbent_from_candidate, record_accepted_incumbent
from focus.engine.max.optimizer.orchestrator import SchedulingError, run_plan
from focus.engine.max.optimizer.repair import max_repairs as configured_repairs
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.performance.lifecycle import PlanHistory
from focus.publication.goals import freeze_document, goal_drafts
from focus.publication.serializer import obligation_dates
from focus.sim.state import stamp
from focus.timebase import from_minute, to_minute
from focus.valuation.priority import unit_tiers


def exact(value):
    if value is None:
        return None
    value = Fraction(value)
    return f"{value.numerator}/{value.denominator}"


def utc(minute):
    return stamp(from_minute(minute)) if minute is not None else None


def spm(ctx, a):
    phase = ctx.phases[a.phase.id]
    elapsed = to_minute(a.end) - to_minute(a.start)
    return Fraction(phase.standard_person_minutes * elapsed, phase.elapsed_minutes)


@dataclass
class Executable:
    ctx: EngineContext
    assignments: tuple
    history: PlanHistory


def _history(candidate, snapshot, plan_id, accepted):
    grading = snapshot.grading_policy
    days = obligation_dates(snapshot)
    drafts = goal_drafts(candidate, snapshot, unit_tiers(candidate, snapshot))
    goals = freeze_document(
        {
            "plan": candidate,
            "purpose": "EXECUTABLE",
            "grading_policy_id": grading.policy_id,
            "grading_policy_sha": grading.semantic_sha,
            "timezone": site_timezone(snapshot.policy),
            "obligation_dates": [d.isoformat() for d in days],
            "goal_drafts": drafts,
        },
        plan_id,
        accepted,
        grading,
    )
    return PlanHistory(
        plan_id,
        accepted,
        goals,
        days,
        source_cutoff=snapshot.cutoff,
        snapshot_id=snapshot.id,
        source_run_id=snapshot.source_run_id,
    )


def _record(con, shift, ctx, fixture, plan_id, run, candidate, check, decision, history):
    # The production VAL id hashes timing-bearing candidate bytes. This research key
    # binds the actual FINAL evidence to the decisions and their immutable inputs instead.
    coverage = canonical_bytes(check.coverage).decode()
    # An empty daily WIP interval can produce identical decisions for both
    # purposes. New release studies bind the purpose even for idle plans.
    purpose = (ctx.purpose,) if fixture.spec.release_lead_days is not None else ()
    validation = "SIM-FINAL-" + content_sha256(
        (
            *purpose,
            check.kind,
            check.snapshot_sha,
            check.policy_sha,
            check.validator_version,
            candidate.receipt["decision_digest"],
            coverage,
            check.violations,
            check.required_skips,
            check.valid,
        )
    )
    con.execute(
        "INSERT INTO plan_validation VALUES (?,?,?,?,?,?,?)",
        (
            validation,
            plan_id,
            check.snapshot_sha,
            check.policy_sha,
            check.validator_version,
            coverage,
            candidate.receipt["repeatable"],
        ),
    )
    con.executemany(
        "INSERT INTO plan_job VALUES (?,?,?,?,?,?,?)",
        (
            (
                plan_id,
                d["job"],
                ctx.jobs[d["job"]].key.line,
                ctx.jobs[d["job"]].key.native_id,
                d["disposition"],
                d["reason"],
                utc(d["release_minute"]),
            )
            for d in candidate.dispositions
        ),
    )
    con.executemany(
        "INSERT INTO plan_commitment VALUES (?,?,?,?,?,?,?)",
        (
            (
                plan_id,
                c.incumbent_assignment_id,
                c.new_assignment_id,
                c.phase,
                c.day_offset,
                c.outcome,
                c.reason,
            )
            for c in candidate.commitment_results
        ),
    )
    costs = run.best.costs
    totals = [cost.penalty_cents for cost in costs.values()]
    total = exact(sum(totals)) if all(c is not None for c in totals) else None
    con.execute(
        "INSERT INTO plan_run VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            plan_id,
            shift.id,
            ctx.purpose,
            candidate.receipt["decision_digest"],
            1,
            decision.ran,
            len(check.violations),
            check.required_skips,
            len(candidate.assignments),
            sum(
                d["disposition"] not in {"SCHEDULED", "CONDITIONAL", "VERIFIED_COMPLETE"}
                for d in candidate.dispositions
            ),
            total,
            candidate.receipt["incumbent_id"],
            utc(shift.start),
            validation,
            exact(run.best.summary.controllable_known_cents)
            if not run.best.summary.unknown_lines
            else None,
            run.stop_reason,
        ),
    )
    for line, cost in costs.items():
        completion = run.best.completions[line]
        con.execute(
            "INSERT INTO plan_aircraft VALUES (?,?,?,?,?,?,?,?,?)",
            (
                plan_id,
                line,
                *fixture.aircraft[line],
                utc(cost.due_minute),
                utc(completion.finish_minute),
                cost.delay_minutes,
                exact(cost.penalty_cents),
                cost.reason,
            ),
        )
    if history:
        con.executemany(
            "INSERT INTO plan_goal VALUES (?,?,?,?,?,?,?)",
            (
                (g.id, plan_id, g.team, g.shift_id, exact(g.b0), g.membership_sha, g.grading_policy_id)
                for g in history.goals
            ),
        )
        con.executemany(
            "INSERT INTO plan_goal_unit VALUES (?,?,?,?,?,?,?,?,?)",
            (
                (
                    g.id,
                    u.id,
                    u.phase.id,
                    u.segment,
                    u.job.line,
                    exact(u.standard_person_minutes),
                    u.tier,
                    u.tier_reason,
                    exact(u.recognition_value),
                )
                for g in history.goals
                for u in g.units
            ),
        )
    tiers = (
        {(u.phase.id, u.segment or 1): u.tier for g in history.goals for u in g.units}
        if history
        else {}
    )
    con.executemany(
        "INSERT INTO plan_assignment VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            (
                plan_id,
                a.id,
                a.shift_id,
                a.pool.team,
                a.phase.id,
                a.phase.job.id,
                a.phase.job.native_id,
                a.phase.job.line,
                stamp(a.start),
                stamp(a.end),
                json.dumps([seat.person.native_id for seat in a.crew]),
                rank,
                tiers.get((a.phase.id, a.segment)),
                exact(spm(ctx, a)),
                a.phase.kind,
            )
            for rank, a in enumerate(candidate.assignments, 1)
        ),
    )


def schedule(con, services, snapshot, fixture, shift, purpose, planning, options, *, work_log=None):
    """A synthetic incumbent repository is isolated from the operational publication namespace."""
    ctx = EngineContext.from_snapshot(snapshot, purpose)
    try:
        run, candidate, check, decision = run_plan(ctx, services, requested_mode=planning, **options)
        if not check.valid or check.violations or check.required_skips or check.kind != "FINAL":
            raise SchedulingError("FINAL_VALIDATION_FAILED")
    except SchedulingError as error:
        if error.code not in {
            "FINAL_VALIDATION_FAILED",
            "NO_VALID_BASELINE",
            "VALIDATION_COVERAGE_MISMATCH",
        }:
            raise
        failed = digest_id("PLN", (snapshot.id, purpose, error.code))
        con.execute(
            """INSERT INTO plan_run(plan_id,shift_id,purpose,valid,mode,assignments,
                     violations,required_skips,incumbent_id) VALUES (?,?,?,0,?,0,?,?,?)""",
            (
                failed,
                shift.id,
                purpose,
                error.code,
                sum(row.get("violations", 0) for row in error.rejections),
                sum(row.get("required_skips", 0) for row in error.rejections),
                snapshot.sections["incumbent"][purpose],
            ),
        )
        return None
    if work_log is not None:
        # Exclude elapsed metrics and volatile candidate/validation identifiers.
        work_log.append(
            {
                "purpose": purpose,
                "mode": decision.ran,
                "stop": run.stop_reason,
                "decision_digest": candidate.receipt["decision_digest"],
                "moves": run.moves,
                "limit": candidate.receipt["max_moves"],
                "repairs": sum(s.candidates for s in run.stages if s.name == "delay_repair"),
                "repair_limit": configured_repairs(ctx.policy),
                "solver": candidate.receipt["solver"]["status"],
                "validated": run.validated,
                "rejected": len(run.validator_rejections),
                "stages": [[s.name, s.candidates, s.accepted] for s in run.stages],
            }
        )
    accepted = from_minute(shift.start)
    plan_id = record_accepted_incumbent(
        replace(services, clock=FixedClock(accepted)), incumbent_from_candidate(ctx, candidate)
    )
    history = _history(candidate, snapshot, plan_id, accepted) if purpose == "EXECUTABLE" else None
    _record(con, shift, ctx, fixture, plan_id, run, candidate, check, decision, history)
    if history is None:
        criticality = {
            str(row["line"]): exact(Fraction(row["weight"]["num"], row["weight"]["den"]))
            for row in candidate.receipt["criticality"]["lines"]
            if row["weight"] is not None
        }
        return criticality
    return Executable(ctx, candidate.assignments, history)
