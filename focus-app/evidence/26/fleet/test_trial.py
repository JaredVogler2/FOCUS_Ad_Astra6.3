"""Regressions for the independent archived timing, pricing and browser checks."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import strict_loads

compare = import_module("evidence.26.fleet.compare")
display = import_module("evidence.26.fleet.display")
HERE = Path(__file__).resolve().parent


def _sample():
    return strict_loads((HERE / "results/cold/result.json").read_bytes())


def test_archived_cases():
    compare.compare(HERE / "results")


@pytest.mark.parametrize("kind", ["overrun", "stamp", "unobserved", "prior_pull"])
def test_timer_rejects_inconsistent_or_late_observations(kind):
    case = _sample()
    record = case["timed"]["manager"]
    if kind == "overrun":
        late = datetime.fromisoformat(record["earlier_pull_or_cut_utc"]) + timedelta(
            minutes=15, microseconds=1
        )
        case["browser"]["manager"]["observed_utc"] = record["authorized_display_utc"] = late.isoformat()
        record["elapsed_seconds"] = "900.000001"
    elif kind == "stamp":
        record["authorized_display_utc"] = record["first_pull_utc"]
    elif kind == "unobserved":
        record["within_target"] = None
    else:
        record["first_pull_utc"] = "2026-10-26T09:20:00Z"
    with pytest.raises(AssertionError):
        compare.validate_timing(case)


@pytest.mark.parametrize("kind", ["estimate", "direct", "unknown", "due", "minute"])
def test_offline_prices_reject_corrupt_economics(kind):
    econ = _sample()["verification"]["dynamic"]["economics"]
    exact = next(r for r in econ["lines"] if r["line"] == 1304)
    if kind == "estimate":
        est = next(r for r in econ["lines"] if r["pricing"] == "model_estimate")
        est["daily_cents"]["num"] += 1
    elif kind == "direct":
        exact["daily_cents"]["num"] += 1
    elif kind == "unknown":
        unpriced = next(r for r in econ["lines"] if r["finish_minute"] is None)
        unpriced["penalty_cents"] = {"num": 0, "den": 1}
    elif kind == "due":
        exact["due_local"] = "2026-10-29T00:00:00-04:00"
    else:
        exact["delay_minutes"] += 1
    with pytest.raises(AssertionError):
        compare.validate_economics(econ)


def test_rendered_row_has_to_match_signed_work_and_persisted_decision():
    row = _sample()["browser"]["lead"]["first_visible"]
    crew = [{"person_id": p, "display_name": n} for p, n in row["crew"]]
    ident = row["id"]
    data = {
        "team": display.TEAM,
        "date": "2026-10-26",
        "shift": 1,
        "actions": [{"assignment_id": ident, "crew": crew}],
        "counts": {"actions": 1},
    }
    assignments = [
        {
            "Team": display.TEAM,
            "ShiftDate": data["date"],
            "ShiftNumber": 1,
            "AssignmentId": ident,
            "JobId": row["job"],
            "Soi": row["soi"],
            "LineNumber": row["line"],
            "StartUtc": row["times"][0],
            "EndUtc": row["times"][1],
            "CrewSize": len(crew),
        }
    ]
    model = {
        "PlanAssignment": assignments,
        "PlanCrewMember": [{"AssignmentId": ident, "PersonId": p} for p, _ in row["crew"]],
    }
    checks = [{"assignment_id": ident, "allowed": True, "reasons": ()}]
    assert display.verify_rows(data, [row], model, checks)["first_visible"] == row
    for field, altered in (("line", -1), ("state", "waiting"), ("times", []), ("crew", [])):
        invalid = deepcopy(row)
        invalid[field] = altered
        with pytest.raises(AssertionError):
            display.verify_rows(data, [invalid], model, checks)


@pytest.mark.parametrize(
    "kind", ["required_skip", "no_commitment_reason", "missing_feed", "unverified"]
)
def test_offline_audit_rejects_incomplete_case(kind):
    case = _sample()
    audit = case["verification"]
    if kind == "required_skip":
        audit["executable"]["checks"]["detached"]["required_skips"] = 1
    elif kind == "no_commitment_reason":
        audit["forecast"]["solved"]["validation"]["coverage"]["E_COMMITMENT"]["reason"] = ""
    elif kind == "missing_feed":
        del audit["source"]["datasets"]["labor_shift"]
    else:
        audit["forecast"]["verified_projection"]["verified"] = False
    with pytest.raises(AssertionError):
        compare.validate_case(case, False)
