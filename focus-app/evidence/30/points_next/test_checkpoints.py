"""Independent feasibility, price and incentive checks on mixed job progress."""

import json
from fractions import Fraction as F
from importlib import import_module
from itertools import combinations, permutations, product
from math import factorial
from pathlib import Path

import pytest

from tools.scoring_lab.fleet_choice import Withheld

HERE = Path(__file__).parent
study = import_module("evidence.30.points_next.checkpoints")
SOURCE = json.loads((HERE / "slots.json").read_bytes())
OUT = json.loads((HERE / "checkpoints.json").read_bytes())
ROWS = {tuple(r["verified"]): r for r in OUT["rows"]}


def test_all_partial_qa_matchings_and_independent_cost_bounds():
    choices = ((0, 20), (0, 20, 40), (0, 10, 30), (0, 30, 60), (0, 15), (0, 10))
    assert set(ROWS) == {r for r in product(*choices) if sum(r) <= 100}
    assert len(ROWS) == len(OUT["rows"]) == 145
    starts, scale = SOURCE["qa_starts"], SOURCE["units_per_cent"]
    assert len(starts) == 56 and len(set(starts)) == 56
    assert all(t + 20 <= a or t >= b for t in starts for a, b in SOURCE["protected_qa"])
    for earned, row in ROWS.items():
        match, u, v = row["slots"], row["u"], row["v"]
        assert len(set(match)) == len(match) == len(u) == 50
        assert len(v) == 56 and max(v) <= 0
        total = 0
        for i, line in enumerate(SOURCE["lines"]):
            finish = 0
            if i < 6:
                assert line["key"] == "ABCDEF"[i] and line["line"] == 1201 + i
                remainder = line["spm"] - earned[i]
                finish = (line["backup_finish"] - line["spm"] + remainder) if remainder else 100
            ready = max(line["ready"], finish)
            assert 0 <= match[i] < len(starts) and starts[match[i]] >= ready
            rate = F(line["daily_cents"]) * scale / 1440
            assert rate > 0 and rate.denominator == 1
            for j, t in enumerate(starts):
                if t < ready:
                    continue
                amount = rate.numerator * max(0, t + 20 + line["tail"] - line["due"])
                assert u[i] + v[j] <= amount
                if match[i] == j:
                    total += amount
        assert sum(u) + sum(v) == total
        assert F(total, scale) == F(OUT["best_cents"]) + F(row["extra_cents"])


def test_ledger_incentives_and_price_order():
    assert not OUT["adopted"] and OUT["synthetic"]
    assert json.loads(json.dumps(study.report())) == OUT
    assert OUT["goal"] == [20, 40, 30, 0, 0, 10]
    assert OUT["counts"]["partial"] == 105
    assert OUT["counts"]["lower_cost"] == 49
    assert OUT["counts"]["same_cost"] == 56
    assert OUT["counts"]["completed_only_reversed"] == 89
    assert OUT["counts"]["execution_reversed"] == 2449
    assert OUT["counts"]["different_cost"] == 10083
    assert OUT["counts"]["exact_reversed"] == OUT["counts"]["exact_tied"] == 0
    assert OUT["counts"]["display_reversed"] == OUT["counts"]["display_tied"] == 0
    assert OUT["equal_effort"]["gap_usd"] == "697.90"
    for a, b in combinations(ROWS, 2):
        r, s = ROWS[a], ROWS[b]
        cost = F(r["extra_cents"]) - F(s["extra_cents"])
        difference = F(r["exact"]) - F(s["exact"])
        if cost:
            assert cost * difference < 0
        else:
            assert difference * (F(r["execution"]) - F(s["execution"])) >= 0
        if all(x <= y for x, y in zip(a, b, strict=True)):
            assert difference < 0
    assert [list(r) for r, v in ROWS.items() if F(v["exact"]) == 100] == [OUT["goal"]]


def test_duplicate_cumulative_reports_and_verified_prefixes():
    for row, ledger in ROWS.items():
        reports = [(1201 + i, "ABCDEF"[i], v) for i, v in enumerate(row) if v]
        milestones = [
            (line, job, point)
            for line, job, v in reports
            for point in OUT["steps"][line - 1201]
            if point <= v
        ]
        assert study.observed(reports, closed=True) == row
        assert study.observed(reversed(milestones * 3), closed=True) == row
        # Direct permutation of jobs, never progress reports.
        contributions = {job: F() for _, job, _ in reports}
        for order in permutations(reports):
            prefix = [0] * 6
            previous = F()
            for line, job, v in order:
                prefix[line - 1201] = v
                after = F(ROWS[tuple(prefix)]["exact"])
                contributions[job] += (after - previous) / factorial(len(reports))
                previous = after
        assert contributions == {job: F(x) for job, x in ledger["shares"].items()}
        assert sum(contributions.values()) == F(ledger["exact"])


def test_unreviewed_or_unverifiable_claims_are_withheld():
    with pytest.raises(Withheld, match="REVIEW_OPEN"):
        study.observed([], closed=False)
    for invalid in [(1201, "B", 20), (1202, "B", 39), (1201, "A", 20.0), (1250, "A", 20)]:
        with pytest.raises(Withheld, match="INVALID_CHECKPOINT"):
            study.observed([invalid], closed=True)
    with pytest.raises(Withheld, match="CAPACITY"):
        study.observed([(1201, "A", 20), (1202, "B", 40), (1204, "D", 60)], closed=True)


def test_mixed_progress_adherence_tradeoffs_and_rounding():
    planned = {}
    for row, outcome in ROWS.items():
        planned[row] = sum(row[i] for i in (0, 1, 2, 5))
        assert F(outcome["execution"]) == F(4 * sum(row) + planned[row], 5)
    equal_work = fewer_planned = hidden = 0
    for a, b in combinations(ROWS, 2):
        x, y = ROWS[a], ROWS[b]
        difference = F(x["extra_cents"]) - F(y["extra_cents"])
        if not difference:
            hidden += x["execution"] != y["execution"] and x["display"] == y["display"]
            continue
        if sum(a) != sum(b) or planned[a] == planned[b]:
            continue
        if not any(r[1] == 20 or r[2] == 10 or r[3] == 30 for r in (a, b)):
            continue
        equal_work += 1
        fewer_planned += difference * (planned[a] - planned[b]) > 0
    assert (equal_work, fewer_planned, hidden) == (352, 65, 9)
