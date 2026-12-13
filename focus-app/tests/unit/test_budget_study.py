"""A96. Exact budget decisions on synthetic receipts. No scheduler or live sources."""

from datetime import UTC, datetime, timedelta
from fractions import Fraction
from itertools import product
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.policy import load_policy_set
from focus.simulation.budget_study import PURPOSES, SEED, Fleet, _window, doubling_rule
from tools import search_budget_study as tool


def _receipts(
    costs,
    *,
    purpose="FORECAST",
    rotations=3,
    bounds=((3, 2), (10, 5)),
    ceiling_ms=420_000,
    first_pass_ms=10_000,
):
    fleets = [{"fleet": "production_50", "seed": i, "mix_sha": f"mix-{i}"} for i in range(rotations)]
    rows = []
    for fleet, (i, cents), (moves, repairs) in product(fleets, enumerate(costs), bounds):
        # Only the first rotation has a price response, and only with the
        # clock-stopped search. The other measured bounds repeat identically.
        fixed = fleet["seed"] != 0 or moves == 3
        cost = costs[0] if fixed else cents
        budget = 30 * 2**i
        rows.append(
            {
                "fleet": fleet["fleet"],
                "seed": fleet["seed"],
                "aircraft": 50,
                "shape": "production",
                "snapshot_id": "SNP-" + str(fleet["seed"]),
                "purpose": purpose,
                "budget_seconds": budget,
                "budget_ceiling_ms": ceiling_ms,
                "first_pass_ms": first_pass_ms,
                "first_pass_budget_share": "0.5",
                "search_ms": 100 if fixed else max(0, 1000 * budget - first_pass_ms),
                "max_moves": moves,
                "max_repairs": repairs,
                "controllable_known_cents": cost,
                "cost_steering": "full",
                "completion_unknown_lines": [],
                "cost_unknown_lines": [],
                "warnings": ["FIRST_PASS_OVER_BUDGET"] if first_pass_ms > budget * 500 else [],
                "stop_reason": "MOVE_LIMIT" if fixed else "DEADLINE",
                "repeatable": fixed,
                "decision_digest": str(cost),
            }
        )
    return rows, fleets


def _proposal(rows, fleets):
    return doubling_rule(rows, fleets)["by_purpose"][rows[0]["purpose"]]


def test_doubling_rule_on_synthetic_costs():
    costs = [Fraction(100000, 7)]
    savings = [Fraction(3, 100), Fraction(15, 1000), Fraction(8, 1000)]
    for saving in savings:
        costs.append(costs[-1] * (1 - saving))
    rows, fleets = _receipts(costs)
    # Exercise the same exact rational representation as the persisted receipt.
    result = doubling_rule(strict_loads(canonical_bytes(rows)), fleets)
    assert result["decision_ref"] == "DEC-34" and result["authority"] == "open_decision"
    assert result["forecast_budget_seconds"] == 120 and result["executable_budget_seconds"] is None
    assert (result["max_moves"], result["max_repairs"]) == (3, 2)
    proposal = result["by_purpose"]["FORECAST"]
    assert proposal["eligible_fleets"] == 3
    assert proposal["plateau_measured"] and proposal["reason"] == "SAVING_BELOW_ONE_PERCENT"
    assert [r["max_saving"] for r in proposal["comparisons"]] == savings


def test_one_percent_is_not_a_plateau_and_a_fraction_below_is():
    # Binary float cannot distinguish the endpoints.
    n = 10**24
    for epsilon, expected in ((0, 60), (1, 30)):
        rows, fleets = _receipts([100 * n, 99 * n + epsilon, 99 * n])
        result = _proposal(rows, fleets)
        assert result["budget_seconds"] == expected
        assert result["comparisons"][0]["max_saving"] == Fraction(n - epsilon, 100 * n)


@pytest.mark.parametrize(
    ("ceiling", "selected", "reason"),
    [
        (29999, None, "NO_BUDGET_WITHIN_CEILING"),
        (59999, 30, "WINDOW_LIMIT"),
        (60000, 60, "WINDOW_LIMIT"),
        (240000, 120, "MEASUREMENT_LIMIT"),
    ],
)
def test_no_extrapolation_past_evidence_or_ceiling(ceiling, selected, reason):
    rows, fleets = _receipts([100, 95, 90], ceiling_ms=ceiling)
    result = _proposal(rows, fleets)
    assert result["budget_seconds"] == selected and result["reason"] == reason
    assert not result["plateau_measured"]
    assert all(p["to_seconds"] * 1000 <= ceiling for p in result["comparisons"])


def test_actual_next_cut_and_ten_minute_reserve_cross_fall_back():
    policy = load_policy_set(load_settings({})).planning
    # A Saturday third shift followed by the Sunday DST fall-back.
    window = _window(SimpleNamespace(policy=policy, cutoff=datetime(2026, 11, 1, 2, 40, tzinfo=UTC)))
    start = window["assumed_forecast_start_utc"]
    assert start == datetime(2026, 11, 1, 3, tzinfo=UTC)
    assert window["next_cut_utc"] == datetime(2026, 11, 1, 10, 40, tzinfo=UTC)
    assert window["next_cut_utc"] - start - timedelta(
        milliseconds=window["forecast_window_ms"]
    ) == timedelta(minutes=10)
    assert window["schedule_executable_ms"] == 420000


def test_first_pass_share_and_search_room_are_separate_requirements():
    rows, fleets = _receipts([100, 100, 100, 100], first_pass_ms=15_000)
    assert _proposal(rows, fleets)["budget_seconds"] == 30
    rows[0]["first_pass_ms"] += 1
    with pytest.raises(ValueError, match="INCONSISTENT_FIRST_PASS_WARNING"):
        _proposal(rows, fleets)
    rows[0]["warnings"] = ["FIRST_PASS_OVER_BUDGET"]
    assert _proposal(rows, fleets)["budget_seconds"] == 60
    rows, fleets = _receipts([100, 100, 100, 100], purpose="EXECUTABLE", first_pass_ms=90_000)
    result = _proposal(rows, fleets)
    assert result["budget_seconds"] == 240
    assert result["timing"][-1]["minimum_search_room_ms"] == result["required_search_room_ms"] == 150000
    for row in rows:
        row["first_pass_ms"] += 1
    assert _proposal(rows, fleets)["reason"] == "INSUFFICIENT_SEARCH_ROOM"


def test_exact_95_percent_move_limit_and_window_overrun():
    rows, fleets = _receipts([100, 100], rotations=20)
    result = _proposal(rows, fleets)
    assert result["max_moves"] == 10
    assert result["bounds"][-1]["on_time_move_limit"] == 19
    # A single wall-clock stop is acceptable in 20, but an observed window
    # overrun still excludes the bound even if it reaches the 95% threshold.
    deadline = next(r for r in rows if not r["repeatable"])
    deadline["search_ms"] = 421000
    assert _proposal(rows, fleets)["max_moves"] == 3
    rows, fleets = _receipts([100, 100], rotations=19)
    assert _proposal(rows, fleets)["max_moves"] == 3
    for row in rows:
        row.update(repeatable=False, stop_reason="DEADLINE")
    assert _proposal(rows, fleets)["reason"] == "NO_REPEATABLE_BOUND_FITS"


def test_shared_bound_must_pass_for_both_purposes():
    runs = []
    for purpose, allowed in zip(PURPOSES, ({3, 10}, {3, 5}), strict=True):
        rows, fleets = _receipts([100] * 4, purpose=purpose, bounds=((3, 0), (5, 1), (10, 2)))
        for row in rows:
            row.update(search_ms=500, repeatable=row["max_moves"] in allowed)
            row["stop_reason"] = "MOVE_LIMIT" if row["repeatable"] else "DEADLINE"
        runs.extend(rows)
    result = doubling_rule(runs, fleets)
    assert [result["by_purpose"][p]["max_moves"] for p in PURPOSES] == [10, 5]
    assert (result["max_moves"], result["max_repairs"]) == (3, 0)
    for row in runs:
        if row["max_moves"] == 3:
            row.update(repeatable=False, stop_reason="DEADLINE")
    result = doubling_rule(runs, fleets)
    assert result["max_moves"] is None and result["reason"] == "NO_COMMON_REPEATABLE_BOUND"


def test_incomplete_or_invalid_experiment_cannot_set_a_bound():
    rows, fleets = _receipts([100, 95])
    with pytest.raises(ValueError, match="UNPAIRED_BUDGET_TRIALS"):
        _proposal(rows[:-1], fleets)
    with pytest.raises(ValueError, match="DUPLICATE_STUDY_CELL"):
        _proposal(rows + rows[:1], fleets)
    for key, value in (("valid", False), ("required_skips", 1), ("inventory_complete", False)):
        with pytest.raises(ValueError, match="STUDY_INVALID_FINAL"):
            _proposal([dict(rows[0], **{key: value}), *rows[1:]], fleets)
    assert _proposal(*_receipts([100, 95], rotations=1))["reason"] == "INSUFFICIENT_FLEET_VARIETY"
    assert _proposal(*_receipts([0, 0]))["eligible_fleets"] == 0


def test_production_rotations_request_three_distinct_cuts_per_size(monkeypatch, tmp_path):
    captured = {}

    def inspect(**options):
        captured.update(options)
        return {"decision": {}, "runs": [], "elapsed_ms": 0}

    monkeypatch.setattr(tool, "study", inspect)
    tool.main(
        [
            "--shape",
            "production",
            "--fleets",
            "rotating_fleets",
            "--aircraft",
            "1,10,25,50",
            "--out",
            str(tmp_path / "receipt.json"),
        ]
    )
    assert set(captured["fleets"]) == {
        Fleet(f"production_{size}", seed)
        for size, seed in product((1, 10, 25, 50), range(SEED, SEED + 3))
    }
    assert all(f.shape == "production" and f.aircraft in (1, 10, 25, 50) for f in captured["fleets"])
