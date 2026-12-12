"""A one-shift test vector can prove SQL replay and small assignment decisions only."""

import json
from copy import deepcopy
from datetime import date, datetime
from fractions import Fraction
from importlib import import_module
from itertools import permutations
from pathlib import Path
from random import Random

import pytest

from focus.money import format_usd
from focus.policy import load_policy
from focus.timebase import from_minute

trial = import_module("evidence.04.assignment_trial")
sql = import_module("evidence.04.assignment_sql")
ROOT = Path(__file__).resolve().parents[2]


def test_rectangular_match_against_exhaustive_enumeration():
    rng = Random(20261026)
    for n in range(1, 6):
        for _ in range(16):
            costs = [
                [None if rng.random() < 0.35 else rng.randrange(10) for _ in range(n + 1)]
                for _ in range(n)
            ]

            def cost(choice, costs=costs):
                return sum(row[j] for row, j in zip(costs, choice, strict=True))

            valid = [
                p
                for p in permutations(range(n + 1), n)
                if all(row[j] is not None for row, j in zip(costs, p, strict=True))
            ]
            if not valid:
                with pytest.raises(ValueError, match="complete matching"):
                    trial.match(costs)
            else:
                actual = tuple(trial.match(costs))
                assert actual in valid
                assert cost(actual) == min(map(cost, valid))
    assert trial.match([]) == []
    with pytest.raises(ValueError, match="Invalid slot"):
        trial.match([[1], [2]])


def test_two_aircraft_trade_one_hour_and_the_same_named_people():
    out = trial.run("pair")
    result = out["result"]
    ac, ba = result["rows"]
    assert result["assigned"] == result["known"] == 2
    assert ba["mechanics"] == ac["mechanics"] == ["9100001", "9100002"]
    assert ba["inspector"] == ac["inspector"] == "9100003"
    assert result["neutral_rows"][0]["start"] == ba["start"] == ac["start"] - 60
    assert [from_minute(row["finish"]).isoformat() for row in (ba, ac)] == [
        "2026-10-26T11:30:00+00:00",
        "2026-10-26T12:30:00+00:00",
    ]
    assert from_minute(ac["due"]).isoformat() == "2026-10-26T04:00:00+00:00"
    assert result["travel_minutes"] == 45
    assert Fraction(result["difference_cents"]) == Fraction(8437207 - 5526443, 24)
    assert out["modeled_reduction_usd"] == "$1,212.82"
    assert Fraction(result["unavoidable_cents"]) == Fraction((8437207 + 5526443) * 340, 1440)
    assert out["publishable"] is False


def test_daylight_saving_last_day_and_minute_proration():
    job = {"customer": "BA", "model": 10, "unload": date(2026, 10, 30).isoformat()}
    term = trial._terms(job, trial.rate_table(), load_policy(ROOT, "rebuild-v1"))
    due = term[0]
    assert from_minute(due) == datetime.fromisoformat("2026-11-02T05:00:00+00:00")
    assert trial._amount(term, due) == 0
    assert trial._amount(term, due + 1) == Fraction(8437207, 1440)
    assert trial._amount(term, due + 1440 * 100) == 843720700


@pytest.mark.parametrize("customer", ["TK", "QR", "NO_MAPPING"])
def test_missing_rate_never_backfilled(customer):
    source = trial.fixture("pair")
    source["jobs"][1]["customer"] = customer
    result = trial.calculate(source, trial.rate_table())
    assert result["assigned"] == 2 and result["unknown"] == 1
    assert result["rows"][1]["penalty_cents"] is None
    assert result["rows"] == result["neutral_rows"]


def test_no_order_dependence_for_assignments_and_no_mutation():
    case = trial.fixture("fleet")
    saved = deepcopy(case)
    rates = trial.rate_table()
    result = trial.calculate(case, rates)
    assert case == saved
    for key in ("jobs", "people", "crews"):
        case[key].reverse()
    shuffled = trial.calculate(case, rates)
    assert result["rows"] == shuffled["rows"]
    assert result["source_sha256"] != shuffled["source_sha256"]
    assert result["assigned"] == result["known"] == 50
    assert len({p for r in result["rows"] for p in r["mechanics"]}) == 20
    assert len({r["inspector"] for r in result["rows"]}) == 10
    assert sum(r["penalty_cents"] == "0" for r in result["rows"]) == 10
    assert Fraction(result["difference_cents"]) > 0


def test_contingency_effects_keep_every_line_and_unknown_cost_in_both_choices():
    out = trial.run("disruption")
    result = out["result"]
    assert result["blocked"] == 2 and result["deferred"] == 3
    assert result["assigned"] == result["known"] == 45 and result["unknown"] == 5
    source = out["source"]
    for chosen, neutral, job in zip(
        result["rows"], result["neutral_rows"], source["jobs"], strict=True
    ):
        assert chosen["reason"] == neutral["reason"]
        assert chosen["inspector"] != "9100003"
        if job["skill"] == "B" and "9100011" in chosen["mechanics"]:
            assert chosen["start"] + 30 <= source["shift_start"] + 90
        if chosen["reason"]:
            assert chosen["penalty_cents"] is None and chosen["finish"] is None
        if not job["received"]:
            assert chosen["reason"] == "PART_NOT_RECEIVED"


def test_missing_skill_and_absent_people():
    source = trial.fixture("pair")
    source["jobs"][0]["skill"] = "MISSING"
    rates = trial.rate_table()
    first = trial.calculate(source, rates)
    assert first["rows"][0]["reason"] == "NO_QUALIFIED_SLOT"
    # One remaining inspector gives a zero activation cap in this two-person pool.
    source["people"][2]["present"] = False
    out = trial.calculate(source, rates)
    assert out["assigned"] == 0 and out["unknown"] == 2


@pytest.mark.parametrize(
    "change",
    [
        "missing",
        "duplicate",
        "expiry",
        "absent",
        "early",
        "collision",
        "bad_due",
        "bad_price",
        "unconfirmed",
        "travel",
        "cost",
        "tool",
        "missing_member",
        "no_inspector",
        "zero_stop",
        "neutral",
        "binding",
        "difference",
    ],
)
def test_independent_checker_rejects_tampering(change):
    out = trial.run("pair")
    source, result = out["source"], out["result"]
    ac, ba = result["rows"]
    if change == "missing":
        result["rows"].pop()
    elif change == "duplicate":
        result["rows"].append(ac)
    elif change == "expiry":
        source["people"][0]["certs"]["A"] = ac["start"] + 29
    elif change == "absent":
        source["people"][0]["present"] = False
    elif change == "early":
        source["jobs"][0]["ready"] = ac["start"] + 1
    elif change == "collision":
        ac.update(start=ba["start"], finish=ba["finish"])
        ac["penalty_cents"] = str(Fraction(5526443 * (ac["finish"] - ac["due"]), 1440))
    elif change == "bad_due":
        ac["due"] -= 1
    elif change == "bad_price":
        ac["penalty_cents"] = "0"
    elif change == "unconfirmed":
        source["jobs"][1]["received"] = False
    elif change == "travel":
        result["travel_minutes"] = 0
    elif change == "cost":
        result["unavoidable_cents"] = "0"
    elif change == "tool":
        ba["tool"] = "OTHER"
    elif change == "missing_member":
        ba["mechanics"] = [ba["mechanics"][0]]
    elif change == "no_inspector":
        ba["inspector"] = None
    elif change == "zero_stop":
        ba["finish"] = ba["start"]
    elif change == "neutral":
        result["neutral_rows"][0]["penalty_cents"] = "0"
    elif change == "binding":
        result["source_sha256"] = "0" * 64
    elif change == "difference":
        result["difference_cents"] = "9999999999"
    if change != "binding":
        result["source_sha256"] = trial.encode_payload(source).content_sha
    with pytest.raises(ValueError):
        trial.check(source, trial.rate_table(), result)


def test_receipts_match_actual_sql_readback():
    reports = [
        json.loads(r) for r in (ROOT / "evidence/04/assignment-sql.jsonl").read_text().splitlines()
    ]
    assert [r["case"] for r in reports] == ["pair", "fleet", "disruption"]
    for recorded in reports:
        run = trial.run(recorded["case"])
        actual = run["result"]
        assert recorded["sql"]["candidate_sha256"] == run["candidate_sha256"]
        assert recorded["sql"]["source_sha256"] == actual["source_sha256"]
        assert recorded["sql"]["rows_after_rollback"] == 0
        assert recorded["sql"]["rate_pairs"] == len(trial.rate_table()) == 36
        assert recorded["sql"]["unpriced_pairs"] == 10
        assert recorded["modeled_reduction_usd"] == format_usd(Fraction(actual["difference_cents"]))
        for field in ("known", "unknown", "assigned", "blocked", "deferred"):
            assert recorded[field] == actual[field]


def test_sql_guard_and_census():
    with pytest.raises(ValueError, match="Synthetic"):
        sql.exercise({"synthetic": False}, {}, trial.calculate)
    candidate = trial.run("pair")["result"]
    candidate["assigned"] = 3
    with pytest.raises(ValueError, match="census"):
        sql._candidate("test", 2, candidate, None, 0)
