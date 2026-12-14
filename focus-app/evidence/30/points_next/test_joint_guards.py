"""Independent small, non-additive games for credit and review."""

import json
from fractions import Fraction
from hashlib import sha256
from importlib import import_module
from itertools import permutations
from math import factorial
from pathlib import Path

import pytest

from tools.scoring_lab.joint import JointWindow, Withheld

ROOT = Path(__file__).parent
EMPTY, A, B, BOTH = map(frozenset, ("", "A", "B", "AB"))


def two(prices=(100, 70, 80, 0), **changes):
    params = {
        "plan": BOTH,
        "minutes": {"A": 60, "B": 60},
        "menus": {"T1": {EMPTY, A}, "T2": {EMPTY, B}},
        "costs": dict(zip((EMPTY, A, B, BOTH), prices, strict=True)),
        "certified": True,
        "cleared": True,
    }
    return JointWindow(**(params | changes))


@pytest.mark.parametrize(
    ("prices", "shares"),
    [
        ((100, 100, 100, 0), (50, 50)),  # both necessary
        ((100, 0, 0, 0), (50, 50)),  # either sufficient
        ((100, 100, 0, 0), (0, 100)),  # A has no marginal economic effect
        ((42, 42, 42, 42), (0, 0)),  # flat price
    ],
)
def test_non_additive_games(prices, shares):
    w = two(prices)
    earned = w.explain(BOTH).earned
    assert [earned[k].cents for k in "AB"] == list(shares)
    assert w.team_points("T1", BOTH).exact == w.team_points("T2", BOTH).exact == 100
    if shares[0] == shares[1]:
        assert earned["A"].points == earned["B"].points == 50
    if prices[1] == 0:
        assert w.explain(A).earned["A"].cents == 100
    reversed_owners = two(prices, menus={"red": {EMPTY, B}, "blue": {EMPTY, A}})
    assert reversed_owners.explain(BOTH).earned == earned


@pytest.mark.parametrize(
    "changes",
    [
        {"cleared": False},
        {"pending": True},
        {"certified": False},
        {"menus": {"1": {EMPTY, A, B}, "2": {EMPTY, B}}},
        {"menus": {"1": {A}, "2": {EMPTY, B}}},
        {"menus": {"1": {EMPTY, A}}},
        {"menus": {"1": {EMPTY}, "2": {EMPTY, A, B, BOTH}}},
        {"menus": {"": {EMPTY, A}, "2": {EMPTY, B}}},
        {"costs": {A: 1, B: 1, BOTH: 0}},
        {"costs": {EMPTY: None, A: 1, B: 1, BOTH: 0}},
        {"costs": {EMPTY: 10, A: 0, B: 1, BOTH: 2}},
        {"minutes": {str(i): 10 for i in range(11)}},
        {"approved": BOTH},
    ],
)
def test_no_unverified_menu_or_obligation(changes):
    with pytest.raises(Withheld):
        two(**changes)


def test_frozen_inputs_and_excusals():
    costs = {EMPTY: 100, A: 70, B: 80, BOTH: 0}
    w = two(costs=costs, approved=A)
    costs.clear()
    assert w.team_points("T2", B).exact == 100
    assert w.explain(B).earned["B"].points == 100
    assert w.explain(B).missed == {}
    with pytest.raises(Withheld, match="NEUTRAL"):
        w.team_points("T1", B)
    with pytest.raises(Withheld):
        w.team_points("UNKNOWN", B)
    with pytest.raises(Withheld):
        w.explain(BOTH)


def test_job_shares_from_every_permutation_including_substitutions():
    lab = import_module("evidence.30.points_next.joint_study")
    w, *_ = lab.window()
    table = w.comparison
    for choice in table.costs:
        result = w.explain(choice)
        common = choice & table.plan
        for shares, start, goal in (
            (result.earned, EMPTY, choice),
            (result.missed, common, table.plan),
            (result.recovered, common, choice),
        ):
            jobs = goal - start
            points = dict.fromkeys(jobs, Fraction(0))
            cents = points.copy()
            for order in permutations(jobs):
                prev = start
                for job in order:
                    after = prev | {job}
                    points[job] += table.points(after).exact - table.points(prev).exact
                    cents[job] += table.costs[prev] - table.costs[after]
                    prev = after
            assert shares.keys() == jobs
            for job, share in shares.items():
                assert share.points == points[job] / factorial(len(jobs)) >= 0
                assert share.cents == cents[job] / factorial(len(jobs)) >= 0


def test_offline_export_and_browser_binding():
    preview = import_module("evidence.30.points_next.preview")
    study = json.loads((ROOT / "joint.json").read_bytes())
    data = (ROOT / "joint.html").read_bytes()
    assert preview.render(study).encode() == data
    receipt = json.loads((ROOT / "joint-browser.json").read_bytes())
    assert receipt["offline"] and receipt["choices_per_width"] == 30
    assert receipt["widths"] == [320, 375, 430, 768, 960, 1280, 1600]
    assert receipt["sha256"] == sha256(data).hexdigest()
    for key in ("synthetic", "adopted"):
        with pytest.raises(ValueError):
            preview.render(study | {key: not study[key]})
