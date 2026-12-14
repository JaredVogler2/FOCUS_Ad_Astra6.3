"""Reconstruct the crew combinations separately from the 50-aircraft cost model."""

import json
from fractions import Fraction
from importlib import import_module
from itertools import combinations, product
from pathlib import Path

import pytest

from tools.scoring_lab.fleet_choice import Withheld

model = import_module("evidence.30.points_next.loan")
ROOT = Path(__file__).parent
SOURCE = json.loads((ROOT / "slots.json").read_bytes())
RESULT = json.loads((ROOT / "loan.json").read_bytes())


def independent(menu, walk):
    minutes = {r["key"]: r["spm"] for r in SOURCE["lines"] if r["spm"]}
    return {
        "".join(work)
        for n in range(len(menu) + 1)
        for work in combinations(menu, n)
        if sum(minutes[k] for k in work) + max(n - 1, 0) * walk <= 60
    }


@pytest.mark.parametrize("walk", [0, 5, 10])
def test_independent_assignments(walk):
    for flexible, menu in [(True, "ABCDEF"), (False, "DEF")]:
        valid = {
            (a, b)
            for a, b in product(independent("ABC", walk), independent(menu, walk))
            if set(a).isdisjoint(b)
        }
        observed = model.assignments(flexible=flexible, walk=walk)
        assert sum(map(len, observed.values())) == len(valid)
        for done, staffing in observed.items():
            for crew in staffing:
                assert frozenset(crew["M1"] + crew["M2"]) == done
                valid.remove((crew["M1"], crew["M2"]))
        assert not valid
    shared = model.assignments(flexible=True, walk=walk)
    table = model.make(shared)
    original = model.make(model.assignments(flexible=False, walk=walk))
    with pytest.raises(Withheld, match="BETTER_THAN_PLAN"):
        model.make(shared, original.plan)
    assert len(set(table.costs)) == len(shared)
    for done in shared:
        points = table.points(done)
        assert sum(table.allocate(done).values()) == points.exact
    for a, b in combinations(shared, 2):
        if table.costs[a] != table.costs[b]:
            cheaper, costlier = sorted((a, b), key=table.costs.get)
            assert table.points(cheaper).exact > table.points(costlier).exact
            assert table.points(cheaper).displayed > table.points(costlier).displayed


def test_all_matching_certificates():
    starts = SOURCE["qa_starts"]
    assert len(model.certificates()) == 38
    for done, (price, slots, u, v) in model.certificates().items():
        assert len(slots) == len(set(slots)) == len(u) == len(SOURCE["lines"]) == 50
        assert len(v) == len(starts) == 56 and max(v) <= 0
        charged = Fraction()
        for row, col, dual in zip(SOURCE["lines"], slots, u, strict=True):
            ready = max(row["ready"], 100 if row["key"] in done else row["backup_finish"])
            assert 0 <= col < len(starts) and starts[col] >= ready
            rate = Fraction(row["daily_cents"]) / 1440
            for j, start in enumerate(starts):
                if start >= ready:
                    cost = rate * max(0, start + 20 + row["tail"] - row["due"])
                    assert dual + v[j] <= cost
                    if j == col:
                        charged += cost
        assert charged == price == sum(u) + sum(v)


def test_loan_changes_plan_and_does_not_create_duplicate_credit():
    assert model.report() == RESULT
    zero, five, ten = RESULT["experiments"]
    assert [r["shared_plan"] for r in (zero, five, ten)] == ["ABCEF", "ABCE", "ABCF"]
    assert five["fixed_plan"] == "ACD"
    assert five["fixed_plan_overhead_dollars"] == "7,916.47"
    assert five["outcomes"]["ABCE"]["choices"] == [{"M1": "AC", "M2": "BE"}]
    assert "AB" not in five["outcomes"]["ABCE"]["choices"][0].values()
    assert len(five["outcomes"]["A"]["choices"]) == 2
    assert sum(r["exact_cheaper_wins"] for r in RESULT["experiments"]) == 1783


def test_offline_view_rebuilds_exactly():
    from hashlib import sha256

    viewer = import_module("evidence.30.points_next.crew_view")
    receipt = json.loads((ROOT / "crew-browser.json").read_bytes())
    output = (ROOT / "crew.html").read_bytes()
    assert output == viewer.render().encode()
    assert receipt["html_sha256"] == sha256(output).hexdigest()
    assert receipt["offline"] and receipt["synthetic"] and not receipt["failures"]
    assert receipt["widths"] == [320, 375, 430, 768, 960, 1280, 1600]
    assert receipt["assignments_per_width"] == [189] * 7
