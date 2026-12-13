"""Offline checks on archived results. Requires neither a database nor a signing key."""

from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

from focus.codec import strict_loads
from focus.validation.plan import ARTIFACT_CHECKS, REQUIRED_CHECKS

APP = Path(__file__).resolve().parents[3]
FILES = APP / "fixtures" / "economics"
PURPOSES = ("executable", "forecast")
CASES = ("cold", "repeat")


def _fraction(value):
    return Fraction(value["num"], value["den"])


def _prices():
    with (FILES / "customer_operator_map.csv").open(encoding="utf-8") as fd:
        mapping = {r["CustomerCode"]: r["RateCustomer"] for r in csv.DictReader(fd)}
    rates = {}
    by_model = defaultdict(list)
    with (FILES / "airline_economic_proxy.csv").open(encoding="utf-8") as fd:
        for row in csv.DictReader(fd):
            model = int(row["minor_model"].split("-")[1])
            price = 100 * Fraction(row["daily_airline_economic_proxy_usd"])
            assert price > 0 and price.denominator == 1
            rates[row["operator"], model] = price
            by_model[model].append(price)
    assert len(rates) == 94
    return mapping, rates, {m: sum(v) / len(v) for m, v in by_model.items()}


def validate_economics(result):
    mapping, rates, means = _prices()
    actual = Counter()
    total = Fraction()
    unknown = []
    assert len(result["lines"]) == len({row["line"] for row in result["lines"]}) == 50
    for row in result["lines"]:
        operator = mapping[row["customer"]]
        assert operator == row["operator"]
        model = row["model"]
        price = rates.get((operator, model))
        assert row["pricing"] == ("model_estimate" if price is None else "exact_rate")
        actual[row["pricing"]] += 1
        price = price if price is not None else means[model]
        assert _fraction(row["daily_cents"]) == price
        due_day = date.fromisoformat(row["cs744_unload"]) + timedelta(days=3)
        due = datetime.combine(due_day, time.min, ZoneInfo("America/New_York"))
        assert row["due_local"] == due.isoformat()
        if row["finish_minute"] is None:
            assert row["delay_minutes"] is None and row["penalty_cents"] is None
            unknown.append(row["line"])
        else:
            seconds = (due.astimezone(UTC) - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(seconds=1)
            late = max(0, row["finish_minute"] - seconds // 60)
            penalty = price * late / 1440
            assert late == row["delay_minutes"]
            assert penalty == _fraction(row["penalty_cents"])
            total += penalty
    assert actual == {"exact_rate": 34, "model_estimate": 16}
    assert total == _fraction(result["known_subtotal_cents"]) > 0
    assert len(unknown) == result["unknown_completions"]
    return sorted(unknown)


def validate_timing(case):
    window = case["pipeline"]["window"]
    cut = datetime.fromisoformat(window["data_cut_utc"])
    shift = datetime.fromisoformat(window["target_shift_start_utc"])
    assert shift - cut == timedelta(minutes=20)
    assert not window["late"] and case["pipeline"]["engineering"]["within_target"] is None
    assert case["timed"]["wall_through_browser_shutdown_ms"] <= 900_000
    for role in ("lead", "manager"):
        obs = case["timed"][role]
        assert obs["within_target"] and obs["display_by_shift_start"] and not obs["reason"]
        instant = datetime.fromisoformat(obs["authorized_display_utc"])
        assert instant == datetime.fromisoformat(case["browser"][role]["observed_utc"])
        start = min(cut, datetime.fromisoformat(obs["first_pull_utc"]))
        assert start == datetime.fromisoformat(obs["earlier_pull_or_cut_utc"])
        assert start < instant <= shift and instant - start <= timedelta(seconds=900)
        elapsed = (instant - start) // timedelta(microseconds=1)
        assert elapsed == Decimal(obs["elapsed_seconds"]) * 1_000_000
    assert (
        case["timed"]["lead"]["authorized_display_utc"]
        < case["timed"]["manager"]["authorized_display_utc"]
    )


def validate_case(case, recover):
    validate_timing(case)
    assert case["synthetic"] is True and case["recovered"] is recover
    audit = case["verification"]
    source = audit["source"]
    assert len(source["datasets"]) == 46
    assert sum(item["rows"] for item in source["datasets"].values()) == 33_667
    assert all((v["status"] == "ROWS") == (v["rows"] > 0) for v in source["datasets"].values())
    assert source["datasets"]["master_task_list"]["rows"] == 5000
    assert all(v["status"] in {"ROWS", "CERTIFIED_EMPTY"} for v in source["datasets"].values())
    assert source["census"]["lines"] == 50 and source["census"]["rows"] == 5000
    assert source["source_run_id"] == case["pipeline"]["source_run_id"]
    assert len(case["pipeline"]["steps_sha"]) == len(case["same_key_replay"]["steps"]) == 12
    for stage, step in case["timed"]["steps"].items():
        assert step["attempts"] == 1 + int(recover and stage == "sign_accept_executable")
    assert audit["executable"]["signed"]["recovered_from"] == ("READ_MODEL" if recover else None)
    for purpose in PURPOSES:
        result = audit[purpose]
        signed = result["signed"]
        solved = result["solved"]
        assert signed["head_version"] == 1 and signed["current"]
        assert signed["manifest_sha"] == result["verified_projection"]["rehashed_sha"]
        assert signed["plan_id"] == result["verified_projection"]["plan_id"]
        assert result["verified_projection"]["verified"] and result["plan_and_display_hmac_verified"]
        assert solved["source_run_id"] == source["source_run_id"]
        assert solved["jobs"] == sum(solved["dispositions"].values()) == 5000
        assert signed["row_counts"]["PlanJobDisposition"] == 5000
        assert signed["row_counts"]["PlanAircraftOutcome"] == 50
        assert signed["row_counts"]["PlanCrewMember"] >= solved["assignments"] > 0
        assert solved["objective"]["rate_known"] == 50 and not solved["global_optimality_proven"]
        coverage = solved["validation"]["coverage"]
        assert set(coverage) == set(REQUIRED_CHECKS)
        assert solved["validation"]["valid"] and not solved["validation"]["violations"]
        assert not solved["validation"]["required_skips"]
        for name, item in coverage.items():
            expected = "VACUOUS" if name == "E_COMMITMENT" else "CHECKED"
            assert item["required"] and item["status"] == expected
            if expected == "VACUOUS":
                assert item["reason"]
        assert set(result["checks"]) == {"candidate", "serialized", "detached", "readback"}
        for stage, proof in result["checks"].items():
            assert not proof["required_skips"] and not proof["violations"]
            assert proof["groups"] == len(REQUIRED_CHECKS if stage == "candidate" else ARTIFACT_CHECKS)
    assert audit["executable"]["solved"]["dispositions"] == {
        "BLOCKED": 2,
        "SCHEDULED": 2644,
        "VERIFIED_COMPLETE": 2354,
    }
    assert audit["forecast"]["solved"]["dispositions"] == {
        "BLOCKED": 1,
        "CONDITIONAL": 2645,
        "VERIFIED_COMPLETE": 2354,
    }
    assert audit["executable"]["signed"]["goals"] == 14
    assert audit["executable"]["signed"]["units"] == 397 and audit["frozen_goals_sha"]
    assert audit["forecast"]["signed"]["delivery_observations"] == 50
    assert validate_economics(audit["dynamic"]["economics"]) == [1302, 1303]
    assert validate_economics(audit["forecast_economics"]) == [1303]
    assert audit["dynamic"]["dependencies"]["cross_line_edges"] == 0
    assert audit["dynamic"]["resources"]["workers_across_lines"] == 95
    assert case["browser"]["denied_http"] == {"anonymous": 401, "other_team": 403}
    lead = case["browser"]["lead"]
    assert lead["counts"] == {"actions": 36, "blocked": 12, "dispatchable": 24, "unchecked": 0}
    assert lead["named_people"] == 6
    assert audit["dispatch"]["permitted"] == 24 and not audit["dispatch"]["required_skips"]
    assert audit["dispatch"]["reasons"] == {
        "PREDECESSOR_INCOMPLETE": 5,
        "INSUFFICIENT_REMAINING_TIME": 7,
    }
    manager = case["browser"]["manager"]
    assert len(set(manager["rendered_lines"])) == 50
    assert manager["totals"]["aircraft"] == 50 and manager["totals"]["jobs"] == 5000
    assert manager["totals"]["completion_conditional"] == 49
    assert manager["totals"]["completion_unknown"] == 1


def compare(root):
    cases = []
    for name in CASES:
        directory = root / name
        case = strict_loads((directory / "result.json").read_bytes())
        validate_case(case, name == "repeat")
        assert set(case["images"]) == {"team-lead.png", "management.png"}
        for image, digest in case["images"].items():
            assert sha256((directory / image).read_bytes()).hexdigest() == digest
        cases.append(case)
    cold, repeat = cases
    assert cold["pipeline"]["id"] != repeat["pipeline"]["id"]
    assert cold["pipeline"]["source_run_id"] != repeat["pipeline"]["source_run_id"]
    assert cold["policy_sha"] == repeat["policy_sha"]
    a, b = cold["verification"], repeat["verification"]
    prior = strict_loads((APP / "evidence/20/dynamic/fleet.json").read_bytes())["result"]
    assert a["executable"]["solved"]["decision_digest"] == prior["decision_digest"]
    assert a["dynamic"]["economics"] == b["dynamic"]["economics"]
    assert a["forecast_economics"] == b["forecast_economics"]
    for purpose in PURPOSES:
        assert a[purpose]["signed"]["plan_id"] != b[purpose]["signed"]["plan_id"]
        assert a[purpose]["solved"]["decision_digest"] == b[purpose]["solved"]["decision_digest"]
        assert a[purpose]["signed"]["row_counts"] == b[purpose]["signed"]["row_counts"]
        assert (
            a[purpose]["solved"]["validation"]["coverage"]
            == b[purpose]["solved"]["validation"]["coverage"]
        )
    return cases


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    cases = compare(parser.parse_args().results)
    for name, case in zip(CASES, cases, strict=True):
        print(
            name,
            "cut to team lead",
            case["timed"]["lead"]["elapsed_seconds"],
            "seconds, cut to manager",
            case["timed"]["manager"]["elapsed_seconds"],
            "seconds",
        )
    print("Both synthetic 50-aircraft, 5000-job rehearsals reconciled.")


if __name__ == "__main__":
    main()
