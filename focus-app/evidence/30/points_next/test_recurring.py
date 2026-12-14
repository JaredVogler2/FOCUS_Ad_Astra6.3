"""Reconstruct both shift menus and verify every terminal assignment and score."""

import json
from collections import defaultdict
from fractions import Fraction
from importlib import import_module
from itertools import combinations, pairwise, product
from pathlib import Path

import pytest

from tools.scoring_lab.fleet_choice import Withheld
from tools.scoring_lab.period import Period, Window

model = import_module("evidence.30.points_next.recurring")
HERE = Path(__file__).parent
SOURCE = json.loads((HERE / "slots.json").read_bytes())
OUT = json.loads((HERE / "recurring.json").read_bytes())
MINUTES = {line["key"]: line["spm"] for line in SOURCE["lines"] if line["spm"]} | {"G": 20}


def effort(jobs):
    return sum(MINUTES[j] for j in jobs)


def local_score(prices, goal, done):
    # Shift comparison independent of the implementation's interval table.
    minimum, maximum = min(prices.values()), max(prices.values())
    assert prices[goal] == minimum
    centers = sorted({100 * (maximum - v) / (maximum - minimum) for v in prices.values()})
    midpoint = 100 * (maximum - prices[done]) / (maximum - minimum)
    k = centers.index(midpoint)
    low = (centers[k - 1] + midpoint) / 2 if k else 0
    high = (centers[k + 1] + midpoint) / 2 if k + 1 < len(centers) else 100
    d = effort(goal)
    credit = 4 * min(d, effort(done)) + effort(set(done) & set(goal))
    return low + (high - low) * Fraction(credit, 5 * d)


def test_enumerate_seven_decisions_and_binding_gate():
    valid = set()
    blocked = 0
    for flags in product((False, True), repeat=7):
        done = frozenset(key for key, keep in zip("ABCDEFG", flags, strict=True) if keep)
        a, b = done & set("BCG"), done & set("ADEF")
        if effort(a) <= 60 and effort(b) <= 80:
            if "A" in b and "G" not in a:
                blocked += 1
                continue
            valid.add((a, b))
    assert blocked == 15
    assert valid == set(model.histories()) == set(model.certificates())
    assert len(valid) == len(list(model.histories())) == 57
    assert OUT["job_minutes"] == MINUTES
    line = SOURCE["lines"][0]
    assert line["key"] == "A" and line["line"] == 1201
    assert OUT["first_shift"]["window"] == [-60, 0]
    assert OUT["second_shift"]["window"] == [0, 80]
    assert OUT["gate"]["backup"] == [500, line["backup_finish"] - line["spm"]] == [500, 520]
    study = model.Study()
    with pytest.raises(Withheld, match="INFEASIBLE_HISTORY"):
        study.evaluate(frozenset("B"), frozenset("A"))
    with pytest.raises(Withheld, match="INFEASIBLE_HISTORY"):
        study.evaluate(frozenset("BG"), frozenset("ADE"))
    with pytest.raises(Withheld, match="INFEASIBLE_HISTORY"):
        study.evaluate(None, frozenset())
    # The original period composer must still reject two views of the very same deliveries.
    deliveries = frozenset(str(line["line"]) for line in SOURCE["lines"])
    windows = [
        Window("early", deliveries, study.first),
        Window("late", deliveries, study.next[study.first.plan]),
    ]
    with pytest.raises(Withheld, match="UNRESOLVED_DELIVERY_EXPOSURE"):
        Period(windows, required=frozenset(("early", "late")), independent=True)


def test_independent_matching_and_dual_bound_on_every_history():
    starts = SOURCE["qa_starts"]
    assert len({row["line"] for row in SOURCE["lines"]}) == 50
    assert len(set(starts)) == len(starts) == 56
    assert all(a + 20 <= b for a, b in pairwise(starts))
    for a, b in SOURCE["protected_qa"]:
        assert all(t + 20 <= a or t >= b for t in starts)
    certs = OUT["certificates"]
    assert len(certs) == 36
    assert OUT["units_per_cent"] == SOURCE["units_per_cent"]
    for history in OUT["rows"]:
        early, late = history["first"], history["second"]
        key = "".join(sorted((early + late).replace("G", "")))
        assert history["certificate"] == key
        proof = certs[key]
        match, rows, cols = proof["slots"], proof["u"], proof["v"]
        assert len(set(match)) == len(match) == len(rows) == 50
        assert len(cols) == 56 and max(cols) <= 0
        total = 0
        for row, col, u in zip(SOURCE["lines"], match, rows, strict=True):
            key = row["key"]
            finish = 0 if key in early else 80 if key in late else row["backup_finish"]
            release = max(finish, row["ready"])
            assert 0 <= col < 56 and starts[col] >= release
            rate = Fraction(row["daily_cents"]) * OUT["units_per_cent"] / 1440
            assert rate.denominator == 1 and rate > 0
            for j, t in enumerate(starts):
                if t < release:
                    continue
                cost = rate.numerator * max(0, t + 20 + row["tail"] - row["due"])
                assert u + cols[j] <= cost
                if j == col:
                    total += cost
        assert total == sum(rows) + sum(cols)
        assert Fraction(total, OUT["units_per_cent"]) == Fraction(proof["cents"])


def test_exact_period_scale_frozen_shift_obligations_and_no_repeated_exposure():
    assert model.report() == OUT
    assert OUT["shift_one_plan"] == "BG" and OUT["next_forecast"] == "AD"
    assert OUT["histories"] == 57 and OUT["matched_release_sets"] == 36
    assert OUT["strict_pairs"] == 1533 and OUT["equal_pairs"] == 63
    assert OUT["methods"]["summed_delta"]["reversed"] == 174
    assert OUT["methods"]["mean"]["reversed"] == 114
    assert OUT["methods"]["weighted"]["reversed"] == 94
    assert OUT["methods"]["period"] == {"reversed": 0, "tied": 0}
    assert OUT["double_counted"] == 45
    terminal = {(model.label(a), model.label(b)): p.total for (a, b), p in model.certificates().items()}
    conditional = defaultdict(dict)
    for (a, b), value in terminal.items():
        conditional[a][b] = value
    frozen = {a: min(costs.values()) for a, costs in conditional.items()}
    best = min(terminal.values())
    assert Fraction(OUT["reference_cents"]) == best == terminal["BG", "AD"]
    levels = sorted({v - best for v in terminal.values()})
    assert len(levels) == 21
    centers = [100 * (1 - v / levels[-1]) for v in levels]
    rows = OUT["rows"]
    for row in rows:
        a, b = row["first"], row["second"]
        forecast = min(conditional[a].values())
        plan = row["next_plan"]
        assert plan == ("AD" if "G" in a else "DE")
        assert conditional[a][plan] == forecast
        x = local_score(frozen, "BG", a)
        y = local_score(conditional[a], plan, b)
        assert x == Fraction(row["first_score"])
        assert y == Fraction(row["second_score"])
        assert (x + y) / 2 == Fraction(row["mean"])
        assert (60 * x + effort(plan) * y) / (60 + effort(plan)) == Fraction(row["weighted"])
        assert Fraction(row["first_delta"]) == forecast - best
        assert Fraction(row["second_delta"]) == terminal[a, b] - forecast
        gap = terminal[a, b] - best
        assert (
            gap
            == Fraction(row["terminal_delta"])
            == Fraction(row["first_delta"]) + Fraction(row["second_delta"])
        )
        assert Fraction(row["summed_delta"]) - gap == forecast - best

        d = effort("BG") + effort(plan)
        p = effort(set("BG") & set(a)) + effort(set(plan) & set(b))
        u = effort(a + b) - p
        assert [int(row[k]) for k in ("expected", "planned", "extra")] == [d, p, u]
        base = Fraction(80 * min(d, p + u) + 20 * p, d)
        assert base == Fraction(row["execution"])
        j = levels.index(gap)
        low = (centers[j] + centers[j + 1]) / 2 if j + 1 < len(centers) else 0
        high = (centers[j - 1] + centers[j]) / 2 if j else 100
        assert Fraction(row["period"]) == low + (high - low) * base / 100
    for a, b in combinations(rows, 2):
        if a["first"] == b["first"]:
            assert a["first_score"] == b["first_score"]
            assert a["first_delta"] == b["first_delta"]
        if Fraction(a["terminal_delta"]) < Fraction(b["terminal_delta"]):
            assert Fraction(a["period"]) > Fraction(b["period"])
    by_job = {frozenset(r["first"] + r["second"]): Fraction(r["period"]) for r in rows}
    assert len(by_job) == 57
    comparisons = [(x, y) for a, x in by_job.items() for b, y in by_job.items() if a < b]
    assert len(comparisons) == 393 and all(x <= y for x, y in comparisons)
    example = OUT["largest_false_preference"]
    a, b = (rows[example[key]] for key in ("cheaper", "costlier"))
    assert (a["first"], a["second"], a["display"]) == ("G", "AD", "69.0")
    assert (b["first"], b["second"], b["display"]) == ("BG", "E", "39.5")
    assert example["gap_usd"] == "15,291.28"
