"""Adversarial checks for the second cut. Equal counts alone are insufficient."""

from importlib import import_module
from types import SimpleNamespace

import pytest

s = import_module("evidence.30.shift_refresh.safety")
v = import_module("evidence.30.shift_refresh.verify")


def deferred(job, phase, parent):
    reason = s.ROOT if parent is None else f"{s.BLOCKED}: {parent} ({s.ROOT})"
    return {
        "job": job,
        "disposition": "DEFERRED",
        "deferred": ((phase, reason),),
        "reason": reason,
        "release_minute": None,
    }


def example():
    rows = [deferred("j1", "q", "p"), deferred("j0", "p", None), deferred("j2", "r", "q")]
    commitment = SimpleNamespace(
        job="j0", phase="p", outcome="UNSAFE", reason=s.ROOT, new_assignment_id=None
    )
    completion = {
        "line": 1201,
        "state": "UNKNOWN",
        "finish_minute": None,
        "first_unplaced": ("j0", s.ROOT),
    }
    return rows, commitment, completion


def test_holds_reconcile_chain_and_earliest_job():
    rows, c, completion = example()
    plan = SimpleNamespace(
        dispositions=rows, aircraft_outcomes=[{"line": 1201, "completion": completion}]
    )
    assert s.chains(rows, [c])["jobs"] == {s.ROOT: 1, s.BLOCKED: 2}
    assert s.coverage(plan, dict.fromkeys(("j0", "j1", "j2"), 1201))["unknown"] == [1201]
    for change in (
        {"first_unplaced": ("j1", rows[0]["reason"])},
        {"state": "CONDITIONAL"},
        {"finish_minute": 0},
    ):
        plan.aircraft_outcomes[0]["completion"] = completion | change
        with pytest.raises(ValueError, match="UNEXPLAINED_FORECAST_HOLD"):
            s.coverage(plan, dict.fromkeys(("j0", "j1", "j2"), 1201))
    plan.aircraft_outcomes[0]["completion"] = completion
    for wrong in ({"j0": 1201, "j1": 1201, "j2": 1202}, {"j0": 1201, "j1": 1201, "absent": 1201}):
        with pytest.raises(ValueError, match="UNEXPLAINED_FORECAST_HOLD"):
            s.coverage(plan, wrong)


@pytest.mark.parametrize(
    "corruption",
    [
        "dropped",
        "cycle",
        "duplicate",
        "unsafe",
        "authority",
        "reassigned",
        "reason",
        "release",
        "hidden",
    ],
)
def test_reject_invalid_holds(corruption):
    rows, c, _ = example()
    match corruption:
        case "dropped":
            rows.pop(0)
        case "cycle":
            rows[0] = deferred("j1", "q", "r")
        case "duplicate":
            rows.append(rows[0])
        case "unsafe":
            c.outcome = "KEPT"
        case "authority":
            c.phase = "q"
        case "reassigned":
            c.new_assignment_id = "assignment"
        case "reason":
            rows[0]["reason"] = "MISSING"
        case "release":
            rows[1]["release_minute"] = 20
        case "hidden":
            rows[2]["disposition"] = "CONDITIONAL"
    with pytest.raises(ValueError, match="UNEXPLAINED_FORECAST_HOLD"):
        s.chains(rows, [c])


def successor():
    hashes = {"history_sha": "b" * 64, "state_sha": "a" * 64}
    before = dict(hashes, active=[*range(1201, 1250), 1251], unknown=[])
    now = dict(hashes, active=list(range(1201, 1251)), exits=[1251], unknown=[1201])
    rows, c, _ = example()
    trial = s.chains(rows, [c]) | {"unknown": [1201], "first_sha": "0" * 64}
    objective = {
        "unplanned_open_jobs_by_reason": dict(trial["jobs"]),
        "unplanned_open_jobs": 3,
        "aircraft_without_finish": [1201],
        "finish_conditional": 49,
        "cost_known": 49,
        "finish_unknown": 1,
    }
    counts = {"VERIFIED_COMPLETE": 1, "CONDITIONAL": 49, "DEFERRED": 3}
    source = {"datasets": {"etracs_active": {"status": "ROWS", "rows": 2}}, "readiness_gaps": {}}
    executable = {
        "objective": {"unplanned_open_jobs_by_reason": {}},
        "dispositions": {"VERIFIED_COMPLETE": 1},
    }
    receipts = {
        "acquire_admit": source,
        "schedule_executable": executable,
        "schedule_forecast": {"objective": objective, "dispositions": counts},
    }
    return {
        "receipts": receipts,
        "fleet_counts": {"open_jobs": 52, "all_jobs": 53, "aircraft": 50},
        "decision_review": {"FORECAST": {"holds": trial}},
        "delivery_history": [before, now],
    }


@pytest.mark.parametrize(
    "corruption",
    [
        "prior",
        "exit",
        "unknown",
        "incoming",
        "completion",
        "wrong_reason",
        "missing",
        "dispatch",
        "counter",
        "source",
    ],
)
def test_advanced_cut(corruption):
    sample = successor()
    previous = sample["delivery_history"][0].copy()
    v._advanced(sample, previous)
    before, now = sample["delivery_history"]
    receipts = sample["receipts"]
    f = receipts["schedule_forecast"]
    match corruption:
        case "prior":
            before["state_sha"] = "f" * 64
        case "exit":
            now["exits"] = []
        case "unknown":
            now["unknown"] = []
        case "incoming":
            now["active"][-1] = 1251
        case "completion":
            f["objective"]["cost_known"] = 50
        case "wrong_reason":
            f["objective"]["unplanned_open_jobs_by_reason"] = {"SOURCE_ROW_INVALID": 3}
        case "missing":
            f["dispositions"].pop("DEFERRED")
        case "dispatch":
            receipts["schedule_executable"]["dispositions"]["CONDITIONAL"] = 1
        case "counter":
            sample["decision_review"]["FORECAST"]["holds"]["roots"] = 0
        case "source":
            receipts["acquire_admit"]["readiness_gaps"]["PART_RELEASE_UNKNOWN"] = 1
    with pytest.raises(ValueError, match="UNEXPLAINED_FORECAST_HOLD|DELIVERY_HISTORY_MISMATCH"):
        v._advanced(sample, previous)
