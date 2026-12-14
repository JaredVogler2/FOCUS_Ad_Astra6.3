"""Audit two successive gates for the same 50 deliveries. Offline synthetic research."""

import json
from dataclasses import dataclass
from fractions import Fraction
from functools import cache
from hashlib import sha256
from itertools import combinations
from math import lcm
from pathlib import Path
from types import MappingProxyType

from tools.scoring_lab.fleet_choice import Choice, Comparison, Withheld, _intervals, _points

from . import slots
from .decision import label
from .joint_study import dollars

FIRST = "BCG"
NEXT = "ADEF"
GATE = "G"
MINUTES = MappingProxyType(dict(zip("ABCDEFG", (*slots.SPM, 20), strict=True)))
FIRST_LIMIT = 60
NEXT_LIMIT = 80
GATE_BACKUP = (500, 520)


def work(jobs):
    return sum(MINUTES[j] for j in jobs)


def menu(keys, limit):
    return tuple(
        frozenset(choice)
        for n in range(len(keys) + 1)
        for choice in combinations(keys, n)
        if work(choice) <= limit
    )


def available(first):
    return NEXT if GATE in first else NEXT.replace("A", "")


def histories():
    for first in menu(FIRST, FIRST_LIMIT):
        for second in menu(available(first), NEXT_LIMIT):
            yield first, second


@dataclass(frozen=True)
class Certificate:
    total: Fraction
    slots: tuple[int, ...]
    rows: tuple[int, ...]
    columns: tuple[int, ...]
    scale: int


@cache
def certificates():
    source = slots.inputs()
    anchor = next(row for row in source if row.job.key == "A")
    if (
        GATE_BACKUP[1] - GATE_BACKUP[0] != MINUTES[GATE]
        or GATE_BACKUP[1] != anchor.backup_finish - MINUTES["A"]
        or GATE_BACKUP[0] < NEXT_LIMIT
    ):
        raise Withheld("GATE_BACKUP_CONFLICT")
    scale = lcm(*(row.job.rate_cents.denominator for row in source))
    by_release = {}
    result = {}
    for first, second in histories():
        # G is a prerequisite, not a seventh delivery. Its backup finishes
        # exactly when A's reserved work starts. A missed G therefore still
        # leaves the downstream fallback schedule intact.
        released = (first | second) - {GATE}
        if released not in by_release:
            matrix = slots.matrix(source, released, scale)
            value, matching, u, v = slots.certify(matrix)
            unit = scale * 1440
            by_release[released] = Certificate(
                Fraction(value, unit), tuple(matching), tuple(u), tuple(v), unit
            )
        result[first, second] = by_release[released]
    return MappingProxyType(result)


def freeze(keys, costs):
    plan = min(costs, key=lambda choice: (costs[choice], -work(choice), label(choice)))
    return Comparison(
        plan=plan,
        minutes={j: MINUTES[j] for j in keys},
        feasible=set(costs),
        costs=costs,
        certified=True,
        cleared=True,
    )


class Study:
    """Each frozen window is a Comparison. A whole history need not be subset-closed."""

    def __init__(self):
        self.evidence = certificates()
        next_shift = {}
        forecasts = {}
        for first in menu(FIRST, FIRST_LIMIT):
            costs = {
                second: self.evidence[first, second].total
                for second in menu(available(first), NEXT_LIMIT)
            }
            table = freeze(available(first), costs)
            next_shift[first] = table
            forecasts[first] = costs[table.plan]
        self.next = MappingProxyType(next_shift)
        self.first = freeze(FIRST, forecasts)
        self.reference = forecasts[self.first.plan]
        self.bands = MappingProxyType(_intervals(proof.total for proof in self.evidence.values()))

    def evaluate(self, first: Choice, second: Choice):
        if (
            type(first) is not frozenset
            or type(second) is not frozenset
            or (first, second) not in self.evidence
        ):
            raise Withheld("INFEASIBLE_HISTORY")
        early, late = self.first, self.next[first]
        if early.policy.policy_id != late.policy.policy_id:
            raise Withheld("MIXED_GRADING_POLICIES")
        x, y = early.points(first), late.points(second)
        terminal = self.evidence[first, second].total
        excess = terminal - self.reference
        if x.cost_above_plan_cents + y.cost_above_plan_cents != excess:
            raise Withheld("FORECAST_DISCONTINUITY")
        planned = early.plan | late.plan
        done = first | second
        # Each job belongs to only one assessed shift. The second obligation
        # is its issued plan, never the previous shift's indicative schedule.
        points = _points(
            early.policy,
            early.expected + late.expected,
            work(done & planned),
            work(done - planned),
            self.bands[terminal],
            self.bands[self.reference][1],
            excess,
        )
        return {
            "first": label(first),
            "second": label(second),
            "certificate": label(done - {GATE}),
            "next_plan": label(late.plan),
            "expected": early.expected + late.expected,
            "planned": work(done & planned),
            "extra": work(done - planned),
            "first_score": x.exact,
            "second_score": y.exact,
            "first_delta": x.cost_above_plan_cents,
            "second_delta": y.cost_above_plan_cents,
            "terminal_delta": excess,
            "summed_delta": x.cost_above_plan_cents + excess,
            "mean": (x.exact + y.exact) / 2,
            "weighted": (x.exact * early.expected + y.exact * late.expected)
            / (early.expected + late.expected),
            "execution": points.execution,
            "period": points.exact,
            "display": points.displayed,
        }


def report():
    study = Study()
    rows = [study.evaluate(a, b) for a, b in study.evidence]
    rows.sort(key=lambda row: (row["terminal_delta"], row["first"], row["second"]))
    scores = ("summed_delta", "mean", "weighted", "execution", "period", "display")
    counts = {m: {"reversed": 0, "tied": 0} for m in scores}
    equal = different = 0
    example = None
    for i, j in combinations(range(len(rows)), 2):
        a, b = rows[i], rows[j]
        gap = b["terminal_delta"] - a["terminal_delta"]
        if not gap:
            equal += 1
            if (a["execution"] - b["execution"]) * (a["period"] - b["period"]) < 0:
                raise ValueError("TIE_BREAK_REVERSED")
            continue
        different += 1
        for metric in scores:
            delta = a[metric] - b[metric]
            if metric == "summed_delta":
                delta = -delta
            counts[metric]["reversed"] += delta < 0
            counts[metric]["tied"] += not delta
        if a["summed_delta"] > b["summed_delta"] and (example is None or gap > example[0]):
            example = gap, i, j
    gap, i, j = example
    proofs = {
        label((a | b) - {GATE}): {
            "slots": list(proof.slots),
            "u": list(proof.rows),
            "v": list(proof.columns),
            "cents": str(proof.total),
        }
        for (a, b), proof in study.evidence.items()
    }
    # The compact integer proofs use the same common denominator as slots.json.
    scales = {proof.scale for proof in study.evidence.values()}
    if len(scales) != 1:
        raise Withheld("MIXED_PRICE_SCALES")
    return {
        "synthetic": True,
        "adopted": False,
        "aircraft": len(slots.LINES),
        "job_minutes": dict(MINUTES),
        "first_shift": {"window": [-FIRST_LIMIT, 0], "qualified": FIRST},
        "second_shift": {"window": [0, NEXT_LIMIT], "qualified": NEXT},
        "gate": {"line": 1201, "predecessor": GATE, "successor": "A", "backup": list(GATE_BACKUP)},
        "inputs_sha256": sha256(Path(__file__).with_name("slots.json").read_bytes()).hexdigest(),
        "shift_one_plan": label(study.first.plan),
        "next_forecast": label(study.next[study.first.plan].plan),
        "reference_cents": str(study.reference),
        "reference_usd": dollars(study.reference),
        "policy": study.first.policy.policy_id,
        "matched_release_sets": len(proofs),
        "units_per_cent": scales.pop(),
        "certificates": proofs,
        "distinct_prices": len(study.bands),
        "histories": len(rows),
        "double_counted": sum(r["summed_delta"] > r["terminal_delta"] for r in rows),
        "equal_pairs": equal,
        "strict_pairs": different,
        "methods": counts,
        "largest_false_preference": {
            "cheaper": i,
            "costlier": j,
            "gap_usd": dollars(gap),
            "cheaper_usd": dollars(rows[i]["terminal_delta"]),
            "costlier_usd": dollars(rows[j]["terminal_delta"]),
            "cheaper_summed_usd": dollars(rows[i]["summed_delta"]),
            "costlier_summed_usd": dollars(rows[j]["summed_delta"]),
        },
        "rows": [{key: str(value) for key, value in row.items()} for row in rows],
    }


if __name__ == "__main__":
    print(json.dumps(report(), sort_keys=True, separators=(",", ":")))
