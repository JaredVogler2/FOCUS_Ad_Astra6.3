"""Bounded-memory replay of reviewed earning units through the canonical scorer.

No scheduler, search or alternative pricing. Each synthetic row already has a
reviewed disposition. The update stream is ordered by accepted unit ordinal.
"""

import json
import resource
import sys
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns

from focus.codec import content_sha256
from focus.contracts.events import UnitFact
from focus.performance import score
from tools.scoring_lab.facts import grading

LINES = 50
TEAMS = 30
CLOCK = perf_counter_ns
MINUTES = tuple(Fraction(20 + i, 3) for i in range(37))


def prior(ordinal):
    if ordinal % 23 == 0:
        return "DONE_BEFORE_SHIFT"
    if ordinal % 11 == 0:
        return "APPROVED"
    return "MISSED" if ordinal % 7 == 0 else "EARNED"


def correction(ordinal):
    return "MISSED" if prior(ordinal) == "EARNED" else "EARNED"


def unit(i, status):
    # Distinct identity even for the same job number on neighboring lines.
    number, line = divmod(i, LINES)
    return UnitFact(
        f"goal-{i % TEAMS}",
        f"unit-{1201 + line}-{number}",
        "MISSED" if status == "APPROVED" else status,
        MINUTES[i % len(MINUTES)],
        (),
        approved=status == "APPROVED",
    )


def full(size, policy, *, revised=False):
    # Disjoint streams stand for one frozen obligation per team. No materialized fleet.
    def stream(team):
        for i in range(team, size, TEAMS):
            yield unit(i, correction(i) if revised and i % 101 == 0 else prior(i))

    return [score.components(stream(team), (), (), policy) for team in range(TEAMS)]


def refresh(totals, changes, policy, size):
    """Reconciled before/after rows only. Reject duplicate or unbound revisions."""
    from dataclasses import replace

    changed = {}
    last = -1
    for i, before, after in changes:
        if (
            type(i) is not int
            or not last < i < size
            or before.unit_id != after.unit_id
            or before.goal_id != after.goal_id
            or before.goal_id != f"goal-{i % TEAMS}"
            or before.standard_person_minutes != after.standard_person_minutes
            or before.standard_person_minutes != MINUTES[i % len(MINUTES)]
            or before != unit(i, prior(i))
            or before.unit_id != f"unit-{1201 + i % LINES}-{i // LINES}"
            or before.is_added
            or after.is_added
            or {before.status, after.status} & {"UNKNOWN", "PENDING"}
        ):
            raise ValueError("REBUILD_REQUIRED")
        last = i
        team = i % TEAMS
        old = score.components((before,), (), (), policy)
        new = score.components((after,), (), (), policy)
        e, cp = changed.get(team, (totals[team].E, totals[team].Cp))
        changed[team] = e + new.E - old.E, cp + new.Cp - old.Cp
    result = list(totals)
    for team, (e, cp) in changed.items():
        c = totals[team]
        if c.reasons or c.B != c.B0 or cp > c.B - e:
            raise ValueError("REBUILD_REQUIRED")
        result[team] = replace(c, E=e, D=c.B - e, Cp=cp)
    return result


def summarize(totals, policy):
    statuses = [score.score_trace(c, policy) for c in totals]
    pooled = score.pooled(totals)
    state, result, _ = score.score_trace(pooled, policy)
    if state != "demonstration" or any(s != state for s, _, _ in statuses):
        raise ValueError("UNEXPECTED_COVERAGE")
    return {
        "team_sha": content_sha256(totals),
        "display": str(result.score),
        "planned": str(pooled.B0),
        "relieved": str(pooled.E),
        "earned": str(pooled.Cp),
    }


def run(size):
    if size < TEAMS:
        raise ValueError("UNEXPECTED_SIZE")
    policy = grading()

    def revisions():
        for i in range(0, size, 101):
            yield i, unit(i, prior(i)), unit(i, correction(i))

    start = CLOCK()
    initial = full(size, policy)
    baseline = summarize(initial, policy)
    first = CLOCK()
    revised = refresh(initial, revisions(), policy, size)
    updated = summarize(revised, policy)
    second = CLOCK()
    rebuilt = full(size, policy, revised=True)
    expected = summarize(rebuilt, policy)
    end = CLOCK()
    if revised != rebuilt or updated != expected:
        raise ValueError("INCREMENTAL_MISMATCH")
    return {
        "synthetic": True,
        "lines": LINES,
        "teams": TEAMS,
        "units": size,
        "changes": len(range(0, size, 101)),
        "initial": baseline,
        "revised": updated,
        "verified_rebuild": True,
        "initial_ns": first - start,
        "refresh_ns": second - first,
        "independent_rescan_ns": end - second,
        "peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "driver_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
        "policy": policy.policy_id,
    }


if __name__ == "__main__":
    print(json.dumps(run(int(sys.argv[1])), sort_keys=True))
