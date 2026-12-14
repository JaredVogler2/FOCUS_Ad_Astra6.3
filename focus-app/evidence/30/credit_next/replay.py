"""Synthetic, in-memory replay of typed completions against frozen goals, with real scoring."""

import json
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from time import perf_counter_ns
from types import SimpleNamespace

from focus.codec import content_sha256
from focus.contracts.events import DisruptionClaim, ExcusalDecision, LifecycleEvent
from focus.contracts.planning import EarningUnit, FrozenGoal
from focus.ids import JobKey, PhaseKey, digest_id
from focus.performance import diagnostics, disruption, evaluation, lifecycle, score
from focus.policy import load_policy
from focus.timebase import Interval

START = datetime(2026, 10, 26, 10, tzinfo=UTC)
END = START + timedelta(hours=8)
CLOSED = END + timedelta(minutes=30)
SHIFT = "SITE:2026-10-26:S1"
LINES = 50
TEAMS = 30
PLAN = digest_id("PLN", ("credit-replay", SHIFT))
DURATION = Fraction(15, 2)


def event(phase, i, kind, minute, revision="1", *, source="work"):
    key = f"{source}-{i}"
    at = START + timedelta(minutes=minute)
    return LifecycleEvent(
        digest_id("EVT", (key, revision)),
        "lifecycle_events",
        "SOURCE",
        kind,
        phase,
        None,
        at,
        at,
        at,
        at,
        i,
        revision,
        kind == "COMPLETED",
        None,
        (),
        source_key=key,
    )


def fixture(size, policy):
    """A stress envelope, not a proposed physical shift capacity."""
    if type(size) is not int or size < 2 * TEAMS or size % LINES:
        raise ValueError("INVALID_SIZE")
    goals, events, claims, decisions = [], [], [], []
    for team in range(TEAMS):
        name = f"TEAM-{team}"
        gid = digest_id("GOAL", (PLAN, name, SHIFT))
        units, missing = [], []
        for i in range(team, size, TEAMS):
            number, line = divmod(i, LINES)
            job = JobKey("SITE", "A", 1201 + line, f"B-{number}", None, None, None, None)
            phase = PhaseKey(job, "WORK", 1)
            uid = digest_id("UNIT", (gid, phase.id, None))
            units.append(
                EarningUnit(
                    uid, job, phase, None, DURATION, None, None, None, None, "PLAN", "TEST", "v1"
                )
            )
            if i % 11 == 0:
                missing.append(uid)
                continue
            events.append(event(phase, i, "COMPLETED", 1 + i % 420))
            if i % 17 == 0:
                events.append(event(phase, i, "REOPENED", 421, source="reopen"))
            elif i % 101 == 0:
                events.append(event(phase, i, "STARTED", 422, "2"))
        goals.append(
            FrozenGoal(
                gid,
                PLAN,
                name,
                SHIFT,
                Interval(START, END),
                None,
                tuple(units),
                len(units) * DURATION,
                content_sha256(tuple(u.id for u in units)),
                policy.policy_id,
            )
        )
        if missing:
            cid = digest_id("CLM", gid)
            claims.append(
                DisruptionClaim(
                    cid,
                    gid,
                    tuple(missing),
                    "LATE_PART",
                    "SUBMITTED",
                    "MANUAL",
                    name,
                    name,
                    "Synthetic material review",
                    "lead",
                    END,
                )
            )
            decisions.append(
                ExcusalDecision(
                    digest_id("DEC", gid),
                    gid,
                    (cid,),
                    tuple(missing),
                    "APPROVED",
                    "STANDARD",
                    "reviewer",
                    "excusal_decider",
                    CLOSED,
                    None,
                    unit_claims=tuple((uid, cid) for uid in missing),
                )
            )
    plan = lifecycle.PlanHistory(
        PLAN, START - timedelta(minutes=1), tuple(goals), (START.date(),), head_version=1
    )
    return plan, SimpleNamespace(events=events, claims=claims, decisions=decisions)


def run(size):
    policy = load_policy(Path(__file__).resolve().parents[3], "grading-demo-v1")
    begin = perf_counter_ns()
    plan, facts = fixture(size, policy)
    start = perf_counter_ns()
    registry = lifecycle.GoalRegistry((plan,), policy)
    credits = lifecycle.credit_completions(registry, facts.events, as_of=CLOSED)
    credited = perf_counter_ns()
    by_goal, relief = evaluation._shift_inputs(registry, facts, CLOSED, credits)
    reviewed = perf_counter_ns()
    if lifecycle.offplan_facts(
        registry, credits, teams={}, efforts={}, relieved=relief
    ) or lifecycle.oos_facts(registry, credits, ()):
        raise ValueError("UNEXPECTED_EXTRA")
    components, details = [], []
    for rows, active, reviews, *_ in by_goal.values():
        components.append(score.components(rows, (), (), policy))
        details.append(diagnostics.shift_executability(rows, active, reviews))
    team_scores = [score.score_trace(c, policy) for c in components]
    pooled = score.pooled(components)
    state, result, _ = score.score_trace(pooled, policy)
    stop = perf_counter_ns()
    counts = Counter(f.status for items in by_goal.values() for f in items[0])
    expected = Counter(
        "relieved" if i % 11 == 0 else "missed" if i % 17 == 0 or i % 101 == 0 else "earned"
        for i in range(size)
    )
    if not (
        len(team_scores) == TEAMS
        and state == "demonstration"
        and all(s == state for s, _, _ in team_scores)
        and counts
        == {"EARNED": expected["earned"], "MISSED": expected["relieved"] + expected["missed"]}
        and len(relief) == expected["relieved"]
        and len(credits.earned) == expected["earned"]
        and (pooled.B0, pooled.E, pooled.Cp)
        == (size * DURATION, len(relief) * DURATION, len(credits.earned) * DURATION)
    ):
        raise ValueError("WRONG_CREDIT")
    files = (evaluation, lifecycle, disruption, diagnostics, score)
    return {
        "synthetic": True,
        "units": size,
        "teams": TEAMS,
        "lines": LINES,
        "events": len(facts.events),
        "counts": dict(expected),
        "score": str(result.score),
        "policy": policy.policy_id,
        "facts_sha": content_sha256(by_goal),
        "score_sha": content_sha256((components, details, team_scores, pooled)),
        "fixture_ns": start - begin,
        "credit_ns": credited - start,
        "review_ns": reviewed - credited,
        "score_ns": stop - reviewed,
        "elapsed_ns": stop - start,
        "peak_kib": getrusage(RUSAGE_SELF).ru_maxrss,
        "files": {
            Path(p).name: sha256(Path(p).read_bytes()).hexdigest()
            for p in (__file__, *(m.__file__ for m in files))
        },
    }


if __name__ == "__main__":
    print(json.dumps(run(int(sys.argv[1])), sort_keys=True))
