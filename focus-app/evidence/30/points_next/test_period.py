"""Independent parity, incentives and refusal checks for the period experiment."""

import json
from dataclasses import replace
from fractions import Fraction
from importlib import import_module
from itertools import pairwise, product
from pathlib import Path

import pytest

from tools.scoring_lab.fleet_choice import Comparison, Withheld
from tools.scoring_lab.period import Period, Window

study = import_module("evidence.30.points_next.period_study")
archive = json.loads(Path(__file__).with_name("period.json").read_bytes())
required = frozenset(("early", "late"))
EMPTY, A, B, AB = map(frozenset, ("", "A", "B", "AB"))


def test_replay_all_cost_comparisons():
    assert study.report() == archive
    assert archive["methods"]["average"]["reversed"] == 11323
    assert archive["methods"]["weighted"]["reversed"] == 23203
    assert archive["methods"]["pooled"] == {"reversed": 0, "tied": 0}
    assert archive["methods"]["displayed"] == {"reversed": 0, "tied": 53}
    assert archive["pairs"] == {"different_cost": 715738, "equal_cost": 3662}


def test_one_window_matches_and_two_windows_match_explicit_combinations():
    first, second = study.cohorts()
    for item in (first, second):
        one = Period([item], required=frozenset([item.key]), independent=True)
        for done in item.table.costs:
            assert one.points({item.key: done}, unchanged=True) == item.table.points(done)

    # Fully expand the two problems, including the common job names A through F.
    def tag(s, w):
        return frozenset(f"{w.key}-{k}" for k in s)

    menus = product(first.table.costs, second.table.costs)
    costs = {
        tag(a, first) | tag(b, second): first.table.costs[a] + second.table.costs[b] for a, b in menus
    }
    expanded = Comparison(
        plan=tag(first.table.plan, first) | tag(second.table.plan, second),
        minutes={f"{w.key}-{k}": v for w in (first, second) for k, v in w.table.minutes.items()},
        feasible=set(costs),
        costs=costs,
        cleared=True,
        certified=True,
    )
    period = Period([second, first], required=required, independent=True)
    assert expanded.expected == period.expected == 220
    assert len(costs) == 1200 and len(period.bands) == 228
    assert expanded.bands == period.bands
    last = {}
    for a, b in product(first.table.costs, second.table.costs):
        points = period.points({"early": a, "late": b}, unchanged=True)
        assert points == expanded.points(tag(a, first) | tag(b, second))
        last.setdefault(points.cost_above_plan_cents, []).append(points)
    levels = sorted(last)
    for x, y in pairwise(levels):
        assert min(r.exact for r in last[x]) > max(r.exact for r in last[y])


def simple(key, unit=1, relief=EMPTY):
    costs = {EMPTY: 2 * unit, A: unit, B: unit, AB: 0}
    return Window(
        key,
        frozenset([key + "-plane"]),
        Comparison(
            plan=AB,
            minutes={"A": 1, "B": 2},
            feasible=set(costs),
            costs=costs,
            approved=relief,
            certified=True,
            cleared=True,
        ),
    )


def test_approved_removals_hold_scale_and_retain_monotonicity():
    one = simple("early")
    two = simple("late", unit=11)
    a = Period([one, two], required=required, independent=True)
    b = Period([one, simple("late", unit=11, relief=A)], required=required, independent=True)
    assert a.bands == b.bands and a.ceiling > b.ceiling
    for first, second in product(one.table.costs, [B, EMPTY]):
        done = {"early": first, "late": second}
        assert b.points(done, unchanged=True).exact >= a.points(done, unchanged=True).exact
    assert b.points({"early": AB, "late": B}, unchanged=True).exact == 100
    assert b.points({"early": EMPTY, "late": EMPTY}, unchanged=True).exact == 0
    with pytest.raises(Withheld, match="INFEASIBLE"):
        b.points({"early": AB, "late": AB}, unchanged=True)


def test_reject_duplicate_exposure_missing_windows_uncertain_or_changed_choices():
    one, two = simple("early"), simple("late")
    for reason, items in (
        ("INCOMPLETE_PERIOD", [one]),
        ("DUPLICATE_WINDOW", [one, one]),
        ("UNEXPECTED_WINDOW", [one, replace(two, key="third")]),
        ("MISSING_WINDOW_EVIDENCE", [one, replace(two, table=None)]),
        ("UNRESOLVED_DELIVERY_EXPOSURE", [one, replace(two, deliveries=one.deliveries)]),
        ("UNRESOLVED_DELIVERY_EXPOSURE", [one, replace(two, deliveries=EMPTY)]),
        ("UNRESOLVED_DELIVERY_EXPOSURE", [one, replace(two, deliveries=frozenset([" bad"]))]),
    ):
        with pytest.raises(Withheld, match=reason):
            Period(items, required=required, independent=True)
    with pytest.raises(Withheld, match="UNCERTIFIED_PERIOD"):
        Period([one, two], required=required, independent=1)
    period = Period([one, two], required=required, independent=True)
    for bad in ({}, {"early": AB}, {"early": AB, "late": A, "other": B}):
        with pytest.raises(Withheld, match="INCOMPLETE_PERIOD"):
            period.points(bad, unchanged=True)
    with pytest.raises(Withheld, match="INFEASIBLE"):
        period.points({"early": AB, "late": frozenset(["C"])}, unchanged=True)


def test_no_cartesian_blowup_or_price_rounding():
    # 4**90 outcomes collapse to 181 exact levels. Distinct aircraft per window.
    windows = [simple(str(i), unit=Fraction(1, 1440)) for i in range(90)]
    period = Period(windows, required=frozenset(w.key for w in windows), independent=True)
    assert len(period.bands) == 181
    points = period.points({w.key: A for w in windows}, unchanged=True)
    assert points.cost_above_plan_cents == Fraction(90, 1440)
    # Distinct triplets create 6561 different prices in eight windows. Withhold.
    windows = [simple(str(i), unit=3**i) for i in range(8)]
    with pytest.raises(Withheld, match="PERIOD_PRICE_LIMIT"):
        Period(windows, required=frozenset(w.key for w in windows), independent=True)
    windows = [simple(str(i)) for i in range(150)]
    with pytest.raises(Withheld, match="PERIOD_SEARCH_LIMIT"):
        Period(windows, required=frozenset(w.key for w in windows), independent=True)


def test_coverage_does_not_depend_on_input_order():
    windows = [simple(str(i), cost) for i, cost in enumerate([100, 300, 900, 2700] + [1] * 18)]
    keys = frozenset(item.key for item in windows)
    a = Period(windows, required=keys, independent=True)
    b = Period(reversed(windows), required=keys, independent=True)
    assert len(a.bands) == len(b.bands) == 2997 and a.bands == b.bands


def test_changed_costs_can_reverse_the_period_while_preserving_both_local_orders():
    x = simple("early")
    y = simple("late", 2)
    before = Period([x, y], required=required, independent=True)
    z = simple("early", 3)
    after = Period([z, y], required=required, independent=True)
    first_missed, second_missed = {"early": EMPTY, "late": AB}, {"early": AB, "late": EMPTY}
    for w in (x, y, z):
        assert w.table.points(AB).exact == 100 and w.table.points(EMPTY).exact == 0
    old = before.points(first_missed, unchanged=True)
    assert old.exact > before.points(second_missed, unchanged=True).exact
    assert (
        after.points(first_missed, unchanged=True).exact
        < after.points(second_missed, unchanged=True).exact
    )
    x.table.costs = z.table.costs
    assert before.points(first_missed, unchanged=True) == old
    with pytest.raises(Withheld, match="PERIOD_REVIEW_REQUIRED"):
        before.points(first_missed, unchanged=False)
