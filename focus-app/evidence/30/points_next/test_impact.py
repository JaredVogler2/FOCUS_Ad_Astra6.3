"""Re-price all alternatives, check scope and validate nesting without solving again in CI."""

import json
from fractions import Fraction
from itertools import combinations
from pathlib import Path

from focus.ids import digest_id

DATA = json.loads(Path(__file__).with_name("impact.json").read_bytes())


def test_exact_costs_and_verified_first_shift_membership():
    data = DATA
    assert data["synthetic"] and data["fleet"]["aircraft"] == 50
    assert data["fleet"]["open_jobs"] == data["fleet"]["all_jobs"] == 728
    f = data["frozen"]
    assert f["goal"] == digest_id("GOAL", (f["plan"], f["team"], f["shift"]))
    assert f["shift"].endswith(":S1") and f["team"] == "PROD-01"
    assert f["goal_spm"] == "2798"
    assert [v["tier"] for v in f["jobs"].values()] == ["MUST", "FILL", "MUST"]
    for v in f["jobs"].values():
        assert v["units"] == [digest_id("UNIT", (f["goal"], v["phase"], None))]
        assert v["spm"] == "104"
        if v["tier"] == "MUST":
            assert 0 <= v["slack_minutes"] < 420
        else:
            assert v["slack_minutes"] is None or v["slack_minutes"] >= 1440
    prices = data["baseline"]
    assert {int(k) for k in prices} == set(range(1201, 1251))
    plans = [data["executable"], data["forecast"], *(s["proof"] for s in data["runs"].values())]
    assert plans[0]["snapshot"] == plans[1]["snapshot"]
    assert len({p["snapshot"] for p in plans}) == 8
    assert len({p["proof_sha"] for p in plans}) == len(plans) == 9
    assert all(p["dispositions"] == 728 and p["violations"] == p["required_skips"] == 0 for p in plans)
    assert all(p["unpriced"] == 0 for p in plans[1:])
    assert plans[0]["unpriced"] > 0
    for held, r in data["runs"].items():
        assert all(r["start_minutes"][k] >= data["shift2_start"] for k in held)
        assert r["other_line_phases"] > 0 and r["other_line_phases"] < r["changed_phases"]
        assert not ({f["jobs"][k]["line"] for k in held} & set(r["other_lines_rebooked"]))
        assert r["finish_delta_minutes"].keys() <= prices.keys()
        delta = Fraction()
        for line, (finish, due, rate, original) in prices.items():
            assert Fraction(rate) > 0
            assert Fraction(original) == Fraction(rate) * max(0, finish - due) / 1440
            new = finish + r["finish_delta_minutes"].get(line, 0)
            delta += Fraction(rate) * max(0, new - due) / 1440 - Fraction(original)
        assert Fraction(r["net_cents"]) == delta


def test_negative_forecast_is_a_veto_and_joint_loss_is_not_additive():
    raw = {k: Fraction(v["net_cents"]) for k, v in DATA["runs"].items()}
    assert set(raw) == {"".join(c) for n in (1, 2, 3) for c in combinations("ABC", n)}
    assert raw["B"] == 0 and raw["A"] == raw["C"] < 0
    assert raw["AC"] == raw["ABC"] < raw["A"] and raw["AC"] != raw["A"] + raw["C"]
    ac = DATA["runs"]["AC"]
    assert (
        len(ac["finish_delta_minutes"]) == 27
        and not {"1202", "1203"} & ac["finish_delta_minutes"].keys()
    )
    assert ac["other_qa_phases"] > 0 and ac["other_crew_changes"] > 0
    assert DATA["economic_grade"] == "WITHHELD"
    raw[""] = Fraction()
    assert raw.keys() == DATA["envelope"].keys()
    for held, entry in DATA["envelope"].items():
        assert set(held) <= set(entry["best"])
        assert raw[entry["best"]] == min(x for k, x in raw.items() if set(held) <= set(k))
        assert Fraction(entry["loss_cents"]) == raw[entry["best"]] - min(raw.values()) == 0


def test_envelope_only_uses_schedules_that_cover_the_held_set():
    from importlib import import_module

    envelope = import_module("evidence.30.points_next.impact").envelope
    result = envelope({k: {"net_cents": n} for k, n in [("A", "-2"), ("B", "3"), ("AB", "5")]})
    assert result == {
        "": {"best": "A", "loss_cents": "0"},
        "A": {"best": "A", "loss_cents": "0"},
        "B": {"best": "B", "loss_cents": "5"},
        "AB": {"best": "AB", "loss_cents": "7"},
    }
