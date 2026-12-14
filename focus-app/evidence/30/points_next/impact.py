"""Hold first-shift repair orders back one shift in a reduced 50-line contention study."""

import json
import platform
from collections import defaultdict
from dataclasses import replace
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from zoneinfo import ZoneInfo

from focus.calendar import site_timezone
from focus.clock import FixedClock
from focus.codec import content_sha256
from focus.config import load_settings
from focus.data.fullscale_fixture import build_fleet
from focus.data.snapshot_builder import build_snapshot
from focus.engine.commitments import incumbent_from_candidate, record_accepted_incumbent
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.runtime import build_services
from focus.sim.engine import _history
from focus.simulation.benchmark_receipts import fleet_counts, peak_rss_mb, provenance
from focus.timebase import from_minute, to_minute
from focus.valuation.priority import _next_work
from tests.unit.test_fullscale_fixture import _read_and_admit

from ..horizon.compare import require
from ..horizon.parallel import verify
from .backfill import FLEET

SPEC = replace(FLEET, staffing="control", team_count=1)
JOBS = {"A": (1202, "R-1202-00005"), "B": (1202, "R-1202-00002"), "C": (1203, "R-1203-00005")}


def capture(held, floor):
    fixture = build_fleet(SPEC)
    for row in fixture.datasets["flow_budget"]["rows"]:
        row["CRITICAL_FLOW_MINUTES"] *= 10
        row["TOTAL_LABOR_MINUTES"] = row["CRITICAL_FLOW_MINUTES"] * row["TOTAL_MECHANICS"]
    # Fingerprint the unperturbed source every time, then change only the chosen floors.
    signature = content_sha256({k: list(fixture.iter_rows(k)) for k in fixture.datasets})
    keys = {JOBS[name] for name in held}
    for row in fixture.datasets["master_task_list"]["rows"]:
        key = row["LINE_NUMBER"], row["SHOP_ORDER_IDENTIFIER"]
        require(row["FIRST_AVAILABLE"] is None)
        if key in keys:
            row["FIRST_AVAILABLE"] = floor
            keys.remove(key)
    require(not keys)
    with TemporaryDirectory() as tmp:
        snap = build_snapshot(_read_and_admit(fixture, Path(tmp)))
    require(snap.namespace == "FIXTURE" and not any(snap.sections["incumbent"].values()))
    return snap, signature


def plan(snap, purpose):
    begin = perf_counter_ns()
    ctx = EngineContext.from_snapshot(snap, purpose)
    run, candidate, check = solve(
        ctx, solver_enabled=False, max_moves=0, max_repairs=0, seed=SPEC.seed, clock=lambda: 0
    )
    elapsed = perf_counter_ns() - begin
    facts = verify(snap, purpose, run, candidate, check)
    receipt = {
        k: facts[k]
        for k in (
            "decision_digest",
            "proof_sha",
            "required_skips",
            "violations",
            "assignments",
            "dispositions",
            "unpriced",
        )
    }
    receipt.update(snapshot=snap.id, solve_ns=elapsed)
    return ctx, run.best, candidate, receipt


def outcomes(best):
    result = {}
    require(len(best.costs) == 50 and not best.summary.unknown_lines)
    for line, c in sorted(best.costs.items()):
        finish = best.completions[line].finish_minute
        require(c.status == "CONDITIONAL" and c.daily_rate_cents > 0)
        require(c.penalty_cents == max(0, finish - c.due_minute) * c.daily_rate_cents / 1440)
        result[line] = (finish, c.due_minute, c.daily_rate_cents, c.penalty_cents)
    require(
        sum(t[-1] for t in result.values())
        == best.summary.controllable_known_cents + best.summary.unavoidable_known_cents
    )
    return result


def free_slack(ctx, candidate, phase):
    """Earliest effective FS limit from the original executable plan across hard release gates."""
    planned = bookings(candidate)
    end = planned[phase][-1][2]
    gaps = []
    for link in _next_work(phase, ctx.phases, ctx.succs):
        require(link is not None)
        succ, left, right, lag = link
        require(ctx.phases[succ].line == ctx.phases[phase].line and left + right == "FS")
        if succ in planned:
            gaps.append(planned[succ][0][1] - lag - end)
    return min(gaps, default=None)


def selections(snap, ctx, candidate, forecast, shift):
    with TemporaryDirectory() as tmp:
        app = build_services(
            load_settings({"FOCUS_RUNTIME_DIR": tmp, "FOCUS_ROLE": "app"}),
            clock=FixedClock(from_minute(shift.start)),
        )
        pid = record_accepted_incumbent(app, incumbent_from_candidate(ctx, candidate))
        goals = _history(candidate, snap, pid, from_minute(shift.start)).goals
    (goal,) = [g for g in goals if g.shift_id == shift.id and g.team == "PROD-01"]
    rows = {}
    for name, key in JOBS.items():
        units = [u for u in goal.units if (u.job.line, u.job.native_id) == key]
        (unit,) = units
        require(unit.phase.kind == "WORK" and unit.segment is None)
        for current in (candidate, forecast):
            a = min((a for a in current.assignments if a.phase == unit.phase), key=lambda a: a.start)
            require(a.shift_id == shift.id and a.pool.team == goal.team)
        rows[name] = {
            "line": key[0],
            "soi": key[1],
            "units": [unit.id],
            "slack_minutes": free_slack(ctx, candidate, unit.phase.id),
            "tier": unit.tier,
            "spm": str(unit.standard_person_minutes),
            "phase": unit.phase.id,
        }
    return {
        "plan": pid,
        "goal": goal.id,
        "team": goal.team,
        "shift": goal.shift_id,
        "goal_spm": str(goal.b0),
        "jobs": rows,
    }


def bookings(candidate):
    groups = defaultdict(list)
    for a in candidate.assignments:
        groups[a.phase.id].append(
            (
                a.phase.job.line,
                to_minute(a.start),
                to_minute(a.end),
                tuple(sorted(role.person.id for role in a.crew)),
            )
        )
    return {p: sorted(v) for p, v in groups.items()}


def envelope(runs):
    """Any plan meeting stricter floors also meets every subset of those floors.

    Keep the lowest forecast inside this limited portfolio. This bounds cost from
    above for each held set individually. Differences are not bounds on true loss.
    """
    raw = {"": Fraction(), **{k: Fraction(v["net_cents"]) for k, v in runs.items()}}
    lowest = min(raw.values())
    result = {}
    for held in raw:
        feasible = (k for k in raw if set(held) <= set(k))
        name = min(feasible, key=lambda k: (raw[k], len(k), k))
        result[held] = {"best": name, "loss_cents": str(raw[name] - lowest)}
    return result


def study():
    start, cpu = perf_counter_ns(), process_time_ns()
    snap, signature = capture("", None)
    ctx, _, executable, first = plan(snap, "EXECUTABLE")
    shift, second = sorted(
        (s for s in ctx.shifts.values() if s.start >= ctx.cutoff_minute), key=lambda s: s.start
    )[:2]
    local = (
        from_minute(second.start)
        .astimezone(ZoneInfo(site_timezone(snap.policy)))
        .replace(tzinfo=None)
        .isoformat()
    )
    _, best, forecast, base = plan(snap, "FORECAST")
    baseline = outcomes(best)
    frozen = selections(snap, ctx, executable, forecast, shift)
    original = bookings(forecast)
    runs = {}
    for size in range(1, len(JOBS) + 1):
        for subset in combinations(JOBS, size):
            held = "".join(subset)
            changed, control = capture(held, local)
            require(signature == control and snap.cutoff == changed.cutoff)
            loc, r, candidate, proof = plan(changed, "FORECAST")
            prices = outcomes(r)
            require(
                prices.keys() == baseline.keys()
                and all(prices[k][1:3] == baseline[k][1:3] for k in prices)
            )
            after = bookings(candidate)
            require(original.keys() == after.keys())
            require(
                all(
                    changed.job_facts[j].earliest
                    == (
                        from_minute(second.start)
                        if (job.key.line, job.key.native_id) in {JOBS[i] for i in held}
                        else None
                    )
                    for j, job in loc.jobs.items()
                )
            )
            for name in held:
                unit = frozen["jobs"][name]
                pid = unit["phase"]
                require(
                    loc.job_floor(loc.phases[pid].job)[0] == second.start
                    and after[pid][0][1] >= second.start
                )
            lines = {JOBS[k][0] for k in held}
            changed_phases = [p for p in after if original[p] != after[p]]
            other = [p for p in changed_phases if after[p][0][0] not in lines]
            delta = {k: prices[k][0] - baseline[k][0] for k in prices if prices[k][0] != baseline[k][0]}
            cost = sum(prices[k][-1] - baseline[k][-1] for k in prices)
            runs[held] = {
                "proof": proof,
                "start_minutes": {k: after[v["phase"]][0][1] for k, v in frozen["jobs"].items()},
                "other_qa_phases": sum(loc.phases[p].kind in ("IP_QA", "FINAL_QA") for p in other),
                "other_crew_changes": sum(
                    {m for row in original[p] for m in row[-1]}
                    != {m for row in after[p] for m in row[-1]}
                    for p in other
                ),
                "finish_delta_minutes": delta,
                "net_cents": str(cost),
                "changed_phases": len(changed_phases),
                "other_line_phases": len(other),
                "other_lines_rebooked": sorted({after[p][0][0] for p in other}),
            }
    portfolio = envelope(runs)
    require(any(portfolio[k]["best"] != k for k in portfolio))
    return {
        "synthetic": True,
        "economic_grade": "WITHHELD",
        "envelope": portfolio,
        "settings": {
            "seed": SPEC.seed,
            "team_count": 1,
            "staffing": "control",
            "max_moves": 0,
            "max_repairs": 0,
            "flow_budget_multiplier": 10,
        },
        "policy": snap.policy.semantic_sha,
        "shift2_start": second.start,
        "cutoff": ctx.cutoff_minute,
        "source": signature,
        "fleet": fleet_counts(snap),
        "executable": first,
        "forecast": base,
        "frozen": frozen,
        "baseline": {k: [a, b, str(c), str(d)] for k, (a, b, c, d) in baseline.items()},
        "runs": runs,
        "runtime": dict(
            wall_ns=perf_counter_ns() - start,
            cpu_ns=process_time_ns() - cpu,
            peak_mib=peak_rss_mb(),
            python=platform.python_version(),
            **provenance(),
        ),
    }


if __name__ == "__main__":
    print(json.dumps(study(), sort_keys=True, indent=2))
