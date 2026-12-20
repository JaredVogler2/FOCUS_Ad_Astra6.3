"""Admit only complete, validated synthetic plan/evaluation pairs to lab analyses."""

import json
import sqlite3
from contextlib import closing
from fractions import Fraction as F

from focus.codec import content_sha256, strict_loads
from focus.ids import digest_id
from focus.validation.plan import REQUIRED_CHECKS, VALIDATOR_VERSION
from tools.scoring_lab.history import Execution, PlanHistory, check_orphans
from tools.scoring_lab.history import require as _require
from tools.scoring_lab.report import plain


def _behavior(db, reduced):
    """Report observed decisions, never impute a desired behavior from a trait label."""
    planned = skips = F()
    eligible = chosen = other = violations = out_of_order = escapes = 0
    for s in db.execute("""SELECT team,shift_id,archetype,defect_escapes FROM perf_team_shift
                     WHERE archetype IN ('TB2','TB3','TB4','TB8')"""):
        if s["archetype"] == "TB8":
            escapes += s["defect_escapes"]
            continue
        unchosen_must = nonmust = 0
        for u in db.execute(
            """SELECT spm, skipped_by_choice, tier, status, oos_charged
                FROM perf_unit WHERE team=? AND shift_id=?""",
            (s["team"], s["shift_id"]),
        ):
            if s["archetype"] == "TB2":
                planned += F(u["spm"])
                if u["skipped_by_choice"]:
                    skips += F(u["spm"])
            elif s["archetype"] == "TB4":
                out_of_order += u["oos_charged"]
            elif u["tier"] == "MUST" and u["status"] != "DONE_BEFORE_SHIFT":
                eligible += 1
                chosen += u["skipped_by_choice"]
                unchosen_must += not u["skipped_by_choice"]
            elif u["skipped_by_choice"]:
                nonmust += 1
        other += nonmust
        violations += bool(unchosen_must and nonmust)
    share = skips / planned if planned else None
    checks = {
        "TB2": share is not None and F(24, 100) <= share <= F(30, 100),
        "TB3": chosen > 0 and not violations,
        "TB4": out_of_order > 0,
        "TB8": escapes > 0,
    }
    return {
        "checks": checks,
        "passed": None if reduced else all(checks.values()),
        "TB2_planned_spm": planned,
        "TB2_skipped_spm": skips,
        "TB2_skip_share": share,
        "TB3_must_eligible": eligible,
        "TB3_must_skipped": chosen,
        "TB3_other_skipped": other,
        "TB3_priority_inversions": violations,
        "TB4_discretionary": out_of_order,
        "TB8_escapes": escapes,
    }


def _check_work_log(log, plans, policy):
    """A monotonic deadline cannot qualify as completed work, even if the plan was safe."""
    from focus.engine.max.optimizer import neighborhoods, repair

    limit = neighborhoods.max_moves(policy)
    repairs = repair.max_repairs(policy)
    _require(type(log) is list and len(log) == len(plans))
    for item, plan in zip(log, plans, strict=True):
        _require(
            item["purpose"] == plan["purpose"]
            and item["mode"] == plan["mode"]
            and item["decision_digest"] == plan["decision_digest"]
            and item["stop"] == plan["stop_reason"]
            and item["solver"] == "DISABLED"
            and item["limit"] == (0 if item["mode"] == "REPAIR" else limit)
            and item["repair_limit"] == repairs
            and type(item["moves"]) is int
            and 0 <= item["moves"] <= limit
            and type(item["repairs"]) is int
            and 0 <= item["repairs"] <= repairs
            and item["validated"] >= 1
            and 0 <= item["rejected"] <= item["validated"]
        )
        if item["mode"] == "REPAIR":
            _require(item["stop"] == "REPAIR" and item["moves"] == item["repairs"] == 0)
        else:
            _require(
                item["mode"] == "FULL_SOLVE"
                and (
                    item["stop"] == "NO_IMPROVING_MOVE"
                    or item["stop"] == "MOVE_LIMIT"
                    and item["moves"] == limit
                )
                and [s[1] for s in item["stages"] if s[0] == "neighborhoods"] == [item["moves"]]
                and [s[1] for s in item["stages"] if s[0] == "delay_repair"] == [item["repairs"]]
            )


def audit_run(path, row, summary):
    """Reconcile the solver receipt against every shift, plan and grade in the run."""
    row, summary = plain(row), plain(summary)
    reduced = row["reduced_diagnostic"]
    purposes = ["EXECUTABLE"] if reduced else ["EXECUTABLE", "FORECAST"]
    fleet = row["fleet"]
    expected = {
        "status": "COMPLETE",
        "status_label": "DEMONSTRATION",
        "seed": row["run_seed"],
        "fleet_seed": row["fleet_seed"],
        "planning": "auto",
        "twin_pair_id": row["pair_id"],
        "days": row["days"],
        "aircraft": fleet["aircraft"],
    }
    profile = {
        "fleet": fleet,
        "floor": row["floor"],
        "traits_enabled": True,
        "max_moves": 0 if reduced else None,
        "max_repairs": 0 if reduced else None,
    }
    if "work_guard_seconds" in row:
        from focus.engine.max.optimizer.orchestrator import _budget
        from focus.engine.max.optimizer.solver import policy_enabled
        from tools.scoring_lab.facts import control_policies

        policy = control_policies().planning
        guard = row["work_guard_seconds"]
        _require(
            not reduced
            and type(guard) is int
            and max(_budget(policy, p) for p in purposes) <= guard < 2**31
            and not policy_enabled(policy)
        )
        profile["budget_seconds"] = guard
    else:
        _require("fixed_work" not in summary)
    _require(summary.get("synthetic") is True and summary.get("repeatable") is True)
    _require(
        all(
            summary.get(k) == v
            for k, v in {
                **expected,
                "purposes": purposes,
                "optimizer_clock": "MONOTONIC",
                "shift_times": "SIMULATED",
                "invalid_plans": 0,
                "profile": profile,
                "traits": row["assignment"],
                "disruptions": row["disruptions"],
                "shifts": row["days"] * 3,
            }.items()
        )
    )
    _require({summary["planning_policy_sha"], summary["policy_sha"]} == set(row["policy"].values()))
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        runs = list(db.execute("SELECT * FROM sim_run"))
        _require(len(runs) == 1)
        _require(
            all(
                runs[0][k] == v
                for k, v in {
                    **expected,
                    "synthetic": 1,
                    "purposes": ",".join(purposes),
                    "run_id": summary["run_id"],
                    "policy_sha": summary["policy_sha"],
                }.items()
            )
            and json.loads(runs[0]["profile"]) == profile
        )
        teams = set()
        for t in db.execute("SELECT * FROM method_trait"):
            team = t["team"]
            trait = row["assignment"].get(team)
            _require(
                json.loads(t["traits"]) == trait
                and t["archetype"] == (trait and trait["name"])
                and t["disruption"] == row["disruptions"].get(team)
            )
            teams.add(team)
        _require(teams == {*row["assignment"], "QA"} and len(teams) == fleet["team_count"] + 1)
        proof = check_measurements(db, runs[0], policy_sha=summary["planning_policy_sha"])
        plans = proof.pop("records")
        _require(summary["decision_digests"] == [p["decision_digest"] for p in plans])
        if "work_guard_seconds" in row:
            _check_work_log(summary.get("fixed_work"), plans, policy)
        return plain(
            {
                **proof,
                "behavior": _behavior(db, reduced) if row["experiment"] in ("tiny", "smoke") else None,
            }
        )


def _calendar(db, run, planning):
    from datetime import date, timedelta

    from focus.calendar import ShiftPolicy, shifts_between, site_timezone
    from focus.config import load_settings
    from focus.pipeline_source import cut_lead_minutes
    from focus.sim.engine import utc

    shifts = list(db.execute("SELECT * FROM sim_shift ORDER BY rowid"))
    _require(
        shifts
        and run["status_label"] == "DEMONSTRATION"
        and run["scope"] == load_settings({}).scope_key
        and run["timezone"] == site_timezone(planning)
        and type(run["days"]) is int
        and 0 < run["days"] <= len(shifts)
    )
    start = date.fromisoformat(shifts[0]["production_day"])
    dates = shifts_between(
        start,
        start + timedelta(days=run["days"] - 1),
        ShiftPolicy.from_policy(planning),
        planning.scope,
    )
    _require(len(shifts) == len(dates))
    lead = cut_lead_minutes(planning)
    for row, shift in zip(shifts, dates, strict=True):
        _require(
            row["plan_status"] == "ACCEPTED"
            and row["shift_id"] == shift.id
            and row["production_day"] == shift.start_date.isoformat()
            and row["shift_number"] == shift.number
            and row["cutoff"] == utc(shift.start - lead)
            and row["start"] == utc(shift.start)
            and row["end"] == utc(shift.end)
        )
    return shifts


def _final(p, planning, previous, staggered):
    _require(
        p["valid"] == p["repeatable"] == 1
        and p["violations"] == p["required_skips"] == 0
        and p["policy_sha"] == planning.semantic_sha
        and p["validator_version"] == VALIDATOR_VERSION
        and p["incumbent_id"] == previous.get(p["purpose"])
        and (p["mode"], p["stop_reason"])
        in {("REPAIR", "REPAIR"), ("FULL_SOLVE", "MOVE_LIMIT"), ("FULL_SOLVE", "NO_IMPROVING_MOVE")}
    )
    for field in ("snapshot_sha", "decision_digest"):
        text = p[field]
        _require(isinstance(text, str) and len(text) == 64 and bytes.fromhex(text).hex() == text)
    # Released studies include purpose even when the WIP window is empty.
    prefix = (p["purpose"],) if staggered else ()
    _require(
        p["validation_id"]
        == "SIM-FINAL-"
        + content_sha256(
            (
                *prefix,
                "FINAL",
                p["snapshot_sha"],
                p["policy_sha"],
                p["validator_version"],
                p["decision_digest"],
                p["coverage"],
                (),
                0,
                True,
            )
        )
    )
    coverage = strict_loads(p["coverage"])
    _require(set(coverage) == set(REQUIRED_CHECKS))
    for key in REQUIRED_CHECKS:
        c = coverage[key]
        _require(
            c["required"] is True
            and type(c["items"]) is int
            and (
                c["status"] == "CHECKED"
                and c["items"] > 0
                or c["status"] == "VACUOUS"
                and c["items"] == 0
                and isinstance(c["reason"], str)
                and c["reason"].strip()
            )
        )
    previous[p["purpose"]] = p["plan_id"]
    return coverage


def _inventory(db, p, coverage, fleet):
    key = (p["plan_id"],)
    jobs = dict(db.execute("SELECT line,count(*) FROM plan_job WHERE plan_id=? GROUP BY line", key))
    lines = {r[0] for r in db.execute("SELECT line FROM plan_aircraft WHERE plan_id=?", key)}
    _require(
        sum(jobs.values()) == coverage["E_INVENTORY"]["items"]
        and len(lines) == coverage["E_ECONOMICS"]["items"]
        and lines == jobs.keys()
        and all(fleet.first_line <= line < fleet.first_line + fleet.aircraft for line in lines)
        and p["assignments"]
        == coverage["V1"]["items"]
        == db.execute("SELECT count(*) FROM plan_assignment WHERE plan_id=?", key).fetchone()[0]
    )
    if fleet.release_lead_days is None:
        _require(len(jobs) == fleet.aircraft and min(jobs.values()) >= fleet.jobs_per_line)


def check_measurements(db, run, *, policy_sha):
    """Check the same immutable SQLite view that the caller will read."""
    try:
        return _measurements(db, run, policy_sha)
    except (
        ArithmeticError,
        AttributeError,
        sqlite3.DatabaseError,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        OverflowError,
    ):
        raise ValueError("UNVALIDATED_SIMULATION") from None


def _goal(db, grade, execution):
    """Rebuild one frozen goal in publication order from its executable assignments."""
    from collections import defaultdict, deque

    key = (grade["plan_id"], grade["shift_id"], grade["team"])
    units = defaultdict(deque)
    for u in db.execute(
        """SELECT * FROM plan_goal_unit WHERE goal_id=?
                           ORDER BY phase_id,segment""",
        (grade["goal_id"],),
    ):
        _require(u["unit_id"] == digest_id("UNIT", (grade["goal_id"], u["phase_id"], u["segment"])))
        units[u["phase_id"]].append(u)
    members, minutes = [], F()
    for assignment in db.execute(
        """SELECT assignment_id, phase_id, line, spm, tier FROM plan_assignment
            WHERE plan_id=? AND shift_id=? AND team=? ORDER BY start,assignment_id""",
        key,
    ):
        work = execution.work.pop(assignment["assignment_id"])
        effort = F(assignment["spm"])
        if not effort:
            continue
        unit = units[assignment["phase_id"]].popleft()
        _require(effort > 0 and all(unit[k] == assignment[k] for k in ("line", "spm", "tier")))
        execution.bind(unit, work)
        minutes += effort
        members.append(unit["unit_id"])
    execution.complete()
    _require(not any(units.values()) and minutes == F(strict_loads(grade["stored"])["B0"]))
    # A team with no work may have a lazily generated neutral goal.
    if members or grade["frozen"] is not None:
        _require(
            minutes == F(grade["b0"]) and content_sha256(tuple(members)) == grade["membership_sha"]
        )


def _measurements(db, run, policy_sha):
    from focus.data.fullscale_fixture import FleetSpec
    from focus.sim.runner import _identity
    from tools.scoring_lab.facts import _team_rows, control_policies, simulation_policy

    planning = control_policies().planning
    _require(run["policy_id"] == planning.policy_id and policy_sha == planning.semantic_sha)
    purposes = run["purposes"].split(",")
    _require(
        "EXECUTABLE" in purposes
        and len(set(purposes)) == len(purposes)
        and set(purposes) <= {"EXECUTABLE", "FORECAST"}
    )
    profile = json.loads(run["profile"])
    fields = dict(profile["fleet"])
    fields["utilization"] = F(fields["utilization"])
    if fields.get("rework_weights") is not None:
        fields["rework_weights"] = tuple(fields["rework_weights"])
    fleet = FleetSpec(**fields)
    _require(
        fleet.aircraft == run["aircraft"]
        and fleet.seed == run["fleet_seed"]
        and run["days"] <= fleet.horizon_days
    )
    teams, assignments, disruptions = {}, {}, {}
    for member in db.execute("SELECT * FROM method_trait"):
        name = member["team"]
        trait = json.loads(member["traits"])
        _require(member["archetype"] == (trait and trait["name"]))
        teams[name] = member["archetype"]
        if trait is not None:
            assignments[name] = trait
        if member["disruption"] is not None:
            disruptions[name] = member["disruption"]
    _require(
        run["run_id"]
        == _identity(
            (
                run["seed"],
                run["days"],
                profile,
                run["twin_pair_id"],
                run["planning"],
                purposes,
                assignments,
                disruptions,
                planning.semantic_sha,
                run["policy_sha"],
            )
        )
    )
    _require(teams.keys() == {*fleet.teams, "QA"})
    shifts = _calendar(db, run, planning)
    plans = list(
        db.execute("""SELECT p.*, v.repeatable, v.coverage, v.policy_sha,v.snapshot_sha,v.validator_version
        FROM plan_run p LEFT JOIN plan_validation v USING (plan_id,validation_id)
        ORDER BY p.rowid""")
    )
    _require(
        [(p["shift_id"], p["purpose"]) for p in plans]
        == [(shift["shift_id"], purpose) for shift in shifts for purpose in purposes]
        and len(plans) == db.execute("SELECT count(*) FROM plan_validation").fetchone()[0]
    )
    previous = {}
    calendar = {s["shift_id"]: s for s in shifts}
    history = PlanHistory(db, run, planning, fleet)
    policy = simulation_policy(run["policy_sha"])
    for p in plans:
        _require(p["finalized_at"] == calendar[p["shift_id"]]["start"])
        coverage = _final(p, planning, previous, fleet.release_lead_days is not None)
        _inventory(db, p, coverage, fleet)
        history.check(db, p, calendar[p["shift_id"]], coverage)
    # Include empty goals, QA and every obligated unit. A missing unit must
    # not improve a pooled score by quietly shrinking the denominator.
    grades = list(
        db.execute("""SELECT t.team,t.shift_id,t.policy_sha,t.archetype,t.goal_id,t.plan_id,
          t.stored,t.worked_minutes,t.oos_starts,g.b0,g.membership_sha,g.goal_id AS frozen
         FROM perf_team_shift t JOIN plan_run p USING(plan_id,shift_id)
         LEFT JOIN plan_goal g USING(goal_id,team,shift_id,plan_id)
         WHERE p.purpose='EXECUTABLE'""")
    )
    _require(
        len(grades)
        == len(teams) * len(shifts)
        == db.execute("SELECT count(*) FROM perf_team_shift").fetchone()[0]
        and {(g["team"], g["shift_id"]) for g in grades}
        == {(t, s["shift_id"]) for t in teams for s in shifts}
    )
    check_orphans(db)
    for grade in grades:
        # GoalRegistry materializes an empty neutral goal lazily.
        _require(
            grade["goal_id"] == digest_id("GOAL", (grade["plan_id"], grade["team"], grade["shift_id"]))
            and grade["policy_sha"] == run["policy_sha"]
            and grade["archetype"] == teams[grade["team"]]
        )
        execution = Execution(
            db, grade, calendar[grade["shift_id"]], policy, assignments.get(grade["team"], {})
        )
        _goal(db, grade, execution)
    total, matched = db.execute("""SELECT count(*),count(u.unit_id) FROM perf_team_shift t
         JOIN plan_goal_unit g USING(goal_id)
         LEFT JOIN perf_unit u ON u.goal_id=g.goal_id AND u.unit_id=g.unit_id
         AND u.team=t.team AND u.shift_id=t.shift_id AND u.line=g.line
         AND u.phase_id=g.phase_id AND u.tier=g.tier AND u.spm=g.spm""").fetchone()
    _require(total == matched == db.execute("SELECT count(*) FROM perf_unit").fetchone()[0])
    # The performance projection counts actual escaped defect events.
    _require(
        not db.execute("""WITH escaped AS (
           SELECT team,shift_id,count(*) AS n FROM exec_defect
           WHERE kind='ESCAPED' GROUP BY team,shift_id)
        SELECT 1 FROM perf_team_shift t LEFT JOIN escaped e USING(team,shift_id)
        WHERE t.defect_escapes IS NOT coalesce(e.n,0) LIMIT 1""").fetchone()
    )
    # Check the entire grade series on the same read snapshot before the
    # caller can consume a prefix. Streaming twice bounds memory to one team.
    for row in _team_rows(db, run["scope"], policy):
        _require(row.stored_status in {"demonstration", "neutral"})
        _require(row.harm.output_spm == row.stored["Cp"] + row.stored["U"])
    return {
        "records": plans,
        "plans": len(plans),
        "shifts": len(shifts),
        "team_shifts": len(grades),
        "obligations": total,
        "required_groups": len(REQUIRED_CHECKS),
        "violations": 0,
        "required_skips": 0,
    }
