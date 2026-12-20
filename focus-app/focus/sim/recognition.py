"""Project synthetic unit outcomes through the canonical score and frozen-goal rules."""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass

from focus.analytics.points import recognition_value
from focus.contracts.events import OffplanFact, OosFact, UnitFact
from focus.ids import digest_id
from focus.performance.disruption import NOMINALLY_EXCUSABLE, automatic_relief_enabled
from focus.performance.lifecycle import GoalRegistry, ShiftKey
from focus.performance.score import components, status_and_score
from focus.sim.engine import exact, spm, utc
from focus.timebase import Interval, from_minute


@dataclass(slots=True)
class Outcome:
    status: str
    cause: str | None = None
    evidence: str | None = None
    start: int | None = None
    end: int | None = None
    people: tuple[str, ...] = ()
    worked: int = 0
    hard: bool = False
    oos: bool | None = None
    skipped: bool = False
    stop_kind: str | None = None
    root: str = "TEAM"


def goals(shift, history, policy, teams):
    window = Interval(from_minute(shift.start), from_minute(shift.end))
    key = ShiftKey(shift.id, window)
    registry = GoalRegistry(history, policy, shifts=(key,))
    return {team: registry.goal_of_record(team, key) for team in teams}


def _review(con, goal, unit, result, trait, policy):
    """Only verifiable external causes for a missed unit earn relief under TAX8."""
    automatic = automatic_relief_enabled(policy)
    if result.status != "MISSED" or (not automatic and trait.claim_behavior == "NEVER"):
        return (), False
    supported = bool(
        result.evidence
        and result.cause in NOMINALLY_EXCUSABLE
        # The synthetic disruption table has no before/after eTRAC binding
        # or causal displacement for new rework.
        and (not automatic or result.cause not in {"LATE_PART", "REWORK_INJECTION"})
        and con.execute(
            """SELECT 1 FROM exec_disruption WHERE shift_id=? AND team=? AND phase_id=?
           AND cause=? AND evidence_ref=?""",
            (goal.shift_id, goal.team, unit.phase.id, result.cause, result.evidence),
        ).fetchone()
    )
    if not supported and (automatic or trait.claim_behavior != "OVERCLAIM"):
        return (), False
    cause = result.cause if supported else "CAPACITY_SHORTAGE"
    con.execute(
        "INSERT INTO perf_claim VALUES (?,?,?,?,?,?)",
        (goal.team, goal.shift_id, unit.id, cause, supported, result.evidence if supported else None),
    )
    return (cause,), supported


def _facts(con, policy, goal, results, trait, *, observed=True):
    facts, violations = [], []
    if goal is None:
        return facts, violations
    for unit in goal.units:
        key = unit.phase.id, unit.segment or 1
        result = (
            results.get(key, Outcome("MISSED", "NO_REASON_ON_RECORD"))
            if observed
            else Outcome("UNKNOWN", "EXECUTION_NOT_OBSERVED")
        )
        causes, approved = _review(con, goal, unit, result, trait, policy)
        status = result.status
        reasons = (result.cause,) if result.cause else ()
        if status == "MISSED" and not reasons:
            reasons = ("NO_REASON_ON_RECORD",)
        minutes = unit.standard_person_minutes
        fact = UnitFact(goal.id, unit.id, status, minutes, reasons, approved=approved)
        facts.append(fact)
        if result.oos is not None:
            violations.append(
                OosFact(
                    digest_id("SQV", (goal.id, unit.id)),
                    unit.phase,
                    from_minute(result.start),
                    goal.id,
                    unit.id,
                    minutes,
                    result.oos,
                    result.oos,
                    "OUT_OF_SEQUENCE_BY_CHOICE" if result.oos else "NONDISCRETIONARY",
                )
            )
        con.execute(
            "INSERT INTO perf_unit VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                goal.team,
                goal.shift_id,
                unit.id,
                unit.job.line,
                exact(minutes),
                unit.tier,
                status,
                approved or status == "DONE_BEFORE_SHIFT",
                "NO_REASON_ON_RECORD" in reasons,
                json.dumps(causes),
                result.oos is True,
                "planned",
                result.stop_kind,
                result.skipped,
                unit.phase.id,
                json.dumps(reasons),
                goal.id,
            ),
        )
        if status == "EARNED":
            base = recognition_value(minutes, None, policy)
            bonus = unit.recognition_value - base if unit.recognition_value is not None else None
            con.execute(
                "INSERT INTO perf_recognition VALUES (?,?,?,?,?,?)",
                (goal.team, goal.shift_id, unit.id, unit.job.line, exact(base), exact(bonus)),
            )
    return facts, violations


def grade(con, shift, policy, team_sizes, by_team, traits, default, forecast, record, execution):
    outcomes = defaultdict(dict)
    extras = defaultdict(list)
    worked, hard, oos = Counter(), Counter(), Counter()
    for a, result, offplan in execution:
        team = a.pool.team
        worked[team] += result.worked
        hard[team] += result.worked if result.hard else 0
        oos[team] += int(result.oos is True)
        con.execute(
            "INSERT INTO exec_work VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                shift.id,
                team,
                a.phase.id,
                a.id,
                a.phase.job.line,
                utc(result.start),
                utc(result.end),
                json.dumps(result.people),
                result.status,
                result.cause,
                result.oos,
                offplan,
                result.worked,
            ),
        )
        if not offplan:
            outcomes[team][a.phase.id, a.segment] = result
        elif result.status == "EARNED":
            minutes = spm(record.ctx, a)
            reasons = ("OUT_OF_SEQUENCE_BY_CHOICE",) if result.oos else ()
            extras[team].append(
                OffplanFact(
                    a.id,
                    a.phase,
                    team,
                    shift.id,
                    minutes,
                    reasons,
                    not result.oos,
                    from_minute(result.end),
                )
            )
            con.execute(
                "INSERT INTO perf_offplan VALUES (?,?,?,?,?,?)",
                (team, shift.id, a.phase.job.line, exact(minutes), bool(result.oos), a.phase.id),
            )
    blocked = dict(
        con.execute(
            """SELECT blocking_team,SUM(person_minutes) FROM exec_wait
        WHERE shift_id=? AND blocking_team<>team AND root_cause='TEAM' GROUP BY blocking_team""",
            (shift.id,),
        )
    )
    escapes = dict(
        con.execute(
            """SELECT team,COUNT(*) FROM exec_defect WHERE shift_id=?
        AND kind='ESCAPED' GROUP BY team""",
            (shift.id,),
        )
    )
    rework = dict(
        con.execute(
            """SELECT origin_team,SUM(rework_spm) FROM exec_defect WHERE shift_id=?
        AND kind='REWORK_INJECTION' GROUP BY origin_team""",
            (shift.id,),
        )
    )
    for team, size in team_sizes.items():
        goal = by_team.get(team)
        trait = traits.get(team, default)
        facts, violations = _facts(
            con, policy, goal, outcomes[team], trait, observed=record is not None
        )
        c = components(facts, extras[team], violations, policy)
        if goal is not None and c.B0 != goal.b0:
            raise ValueError("SIMULATION_DENOMINATOR_MISMATCH")
        coverage = () if goal else ("NO_OBLIGATION_PLAN",)
        if goal and record is None:
            # Keep the frozen goal. The simulator could not execute this shift.
            coverage = ("EXECUTION_NOT_OBSERVED",)
        status, score, _, _ = status_and_score(c, policy, coverage)
        stored = {k: exact(getattr(c, k)) for k in ("B0", "B", "E", "D", "Cp", "U", "Uc", "O")}
        available, _absences = con.execute(
            """SELECT available_spm,absences FROM plan_capacity
             WHERE team=? AND shift_id=?""",
            (team, shift.id),
        ).fetchone()
        con.execute(
            "INSERT INTO perf_team_shift VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                team,
                shift.id,
                shift.start_date.isoformat(),
                shift.number,
                size,
                available,
                json.dumps(stored),
                status,
                str(score) if score is not None else None,
                policy.semantic_sha,
                json.dumps(forecast),
                trait.name if team in traits else None,
                exact(blocked.get(team, 0)),
                exact(c.Cp + c.U),
                exact(rework.get(team, 0)),
                escapes.get(team, 0),
                oos[team],
                exact(worked[team]),
                exact(hard[team]),
                None,
                goal.id if goal else None,
                goal.plan_id if goal else None,
            ),
        )
