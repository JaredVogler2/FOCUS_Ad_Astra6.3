"""Independent labor enumeration, exact repricing and QA optimality bounds."""

import json
from fractions import Fraction
from importlib import import_module
from itertools import product
from pathlib import Path

model = import_module("evidence.30.points_next.team_slots")
SOURCE = json.loads(Path(__file__).with_name("slots.json").read_bytes())


def test_every_joint_choice_and_no_labor_transfers():
    teams, budgets, minutes, plan, costs = model.study()
    assert teams == {"T1": frozenset("ABC"), "T2": frozenset("DEF")}
    assert budgets == {"T1": 60, "T2": 60}
    assert minutes == {row["key"]: row["spm"] for row in SOURCE["lines"] if row["spm"]}
    possible = set()
    for mask in product((False, True), repeat=6):
        done = frozenset(k for k, bit in zip("ABCDEF", mask, strict=True) if bit)
        if all(sum(minutes[j] for j in done & team) <= 60 for team in teams.values()):
            possible.add(done)
    assert len(possible) == 6 * 5 == len(model.certificates())
    assert costs.keys() == possible and frozenset() in costs
    # BC costs only 70 minutes globally but T2 cannot complete either job for T1.
    assert frozenset("BC") not in costs and frozenset("DE") not in costs
    assert plan == frozenset("ABD") and costs[plan] == Fraction(59003524747, 1056)
    assert all(costs[plan] < value for done, value in costs.items() if done != plan)
    assert all(sum(minutes[k] for k in plan & teams[t]) == budgets[t] for t in teams)
    costs.clear()
    assert model.study()[-1].keys() == possible


def test_reprice_each_inspector_assignment_and_independent_lower_bound():
    # Use the original stored 50 rows rather than the study's matrix or solver.
    rows, starts = SOURCE["lines"], SOURCE["qa_starts"]
    assert len(rows) == 50 and len(starts) == 56 and SOURCE["qa_minutes"] == 20
    for done, total, assignment, u, v in model.certificates():
        assert len(assignment) == len(set(assignment)) == len(u) == 50
        assert len(v) == 56 and max(v) <= 0
        charged = Fraction()
        for row, col, dual in zip(rows, assignment, u, strict=True):
            release = max(row["ready"], 100 if row["key"] in done else row["backup_finish"])
            assert 0 <= col < 56 and starts[col] >= release
            per_minute = Fraction(row["daily_cents"]) / 1440
            for j, start in enumerate(starts):
                if start < release:
                    continue
                price = per_minute * max(0, start + 20 + row["tail"] - row["due"])
                assert dual + v[j] <= price
                if j == col:
                    charged += price
        assert charged == total == sum(u) + sum(v)
        key = "".join(sorted(done))
        if key in SOURCE["alternatives"]:
            assert total == Fraction(SOURCE["alternatives"][key]["cents"])


def test_interactions_can_understate_or_overstate_joint_loss():
    _, _, _, plan, costs = model.study()

    def loss(keys):
        return costs[frozenset(keys)] - costs[plan]

    assert loss("ACE") == Fraction(63471913, 88) < loss("ACD") + loss("ABE")
    assert loss("BE") == Fraction(5001939737, 1584) > loss("BD") + loss("ABE")
    # Completing AC instead of AB helps if T2 does E, but hurts if T2 does D.
    assert loss("ACE") < loss("ABE") and loss("ACD") > loss("ABD")
