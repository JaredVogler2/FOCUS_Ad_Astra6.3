"""Publish only verified counts, timing, and public rollups from the dated trials."""

import json
import sys
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from importlib import import_module

if __package__:
    from . import dated_data, full_data
else:
    import dated_data
    import full_data

STUDY = dated_data.ROOT / "evidence/30/dated"
START = '<script type="application/json" id="trial-data">'


def sql_summary(path, local):
    sys.path.insert(0, str(dated_data.ROOT))
    try:
        from focus.simulation.benchmark_receipts import read_receipt
    finally:
        sys.path.pop(0)
    doc = read_receipt(path)
    if doc["fleet"] != "dated-demo_50" or doc["fleet_counts"] != local["fleet"]:
        raise ValueError("WRONG_FLEET")
    measurements = []
    for sample in doc["samples"]:
        for mode in ("executable", "forecast"):
            plan = sample["receipts"]["schedule_" + mode]
            ref = local[mode]
            if (
                plan["decision_digest"] != ref["decision_digest"]
                or plan["dispositions"] != ref["dispositions"]
                or plan["objective"] != ref["objective"]
            ):
                raise ValueError("DIFFERENT_PLAN")
        if sample["display"]["rows"] != 50 or not sample["validity"]["valid"]:
            raise ValueError("UNVERIFIED_SAMPLE")
        timers = sample["timings"]

        def ms(*names, timers=timers):
            return sum(timers[name]["wall_ms"] for name in names)

        clock = sample["engineering"]
        measurements.append(
            {
                "time": f"{Decimal(clock['elapsed_seconds']):.3f}",
                "inWindow": clock["within_target"] and clock["display_by_shift_start"],
                "input": ms("acquire_admit"),
                "schedule": ms("schedule_executable", "schedule_forecast"),
                "validate": ms("validate_executable", "validate_forecast"),
                "stage": ms("stage_readback_executable", "stage_readback_forecast"),
                "peak": sample["peak_rss_mb"]["scheduler"],
                "units": sample["frozen"]["units"],
                "goals": sample["frozen"]["goals"],
            }
        )
    if not doc["samples"][1]["same_key_replay"]["unchanged"]:
        raise ValueError("CHANGED_REPLAY")
    return measurements


def board_summary(doc):
    """Release only anonymous trial totals, never a plan, action or individual."""
    runs = []
    roster = None
    for sample in doc["samples"]:
        board = sample["executable_board"]
        counts = board["counts"]
        reasons = board["reasons"]
        allowed = {
            "predecessors": "PREDECESSOR_INCOMPLETE",
            "quality": "QA_HOLD_OPEN",
            "time": "INSUFFICIENT_REMAINING_TIME",
        }
        if reasons.keys() - set(allowed.values()):
            raise ValueError("UNKNOWN_BOARD_REASON")
        current = {
            "mechanics": board["named_people"],
            "checked": board["checked"],
            "ready": counts["dispatchable"],
            "held": counts["blocked"],
            "units": sample["frozen"]["units"],
            "goals": sample["frozen"]["goals"],
            **{key: reasons.get(value, 0) for key, value in allowed.items()},
        }
        if (
            not all(type(n) is int and n >= 0 for n in current.values())
            or current["checked"] != current["ready"] + current["held"]
            or current["checked"] != counts["actions"]
            or counts["unchecked"]
            or (roster is not None and current != roster)
        ):
            raise ValueError("INCONSISTENT_BOARD")
        roster = current
        lead, manager = board["engineering"], sample["engineering"]
        runs.append(
            {
                "lead": f"{Decimal(lead['elapsed_seconds']):.3f}",
                "manager": f"{Decimal(manager['elapsed_seconds']):.3f}",
                "onTime": all(
                    c["within_target"] and c["display_by_shift_start"] for c in (lead, manager)
                ),
            }
        )
    if roster is None or len(runs) != 3:
        raise ValueError("MISSING_BOARD")
    return {"jobs": doc["fleet_counts"]["all_jobs"], "runs": runs, **roster}


def risk_summary():
    # Pin the audited artifact, including its exact costs, coverage and scenario definitions.
    raw = (STUDY.parent / "horizon/cs722.json").read_bytes()
    if sha256(raw).hexdigest() != "8397a53dd2dd5ee0a1d16ab5335ba868738796ffa30fdfc4d05645cc6f3b0dfe":
        raise ValueError("RECHECK_CS722_TRIAL")
    data = json.loads(raw)
    baseline = data["scenarios"][0]
    cases = {}
    for row in data["scenarios"]:
        cost = sum(dated_data.amount(x[4]) for x in row["outcomes"])
        proof = row["facts"]
        if (
            proof["violations"]
            or proof["required_skips"]
            or proof["unpriced"]
            or len(row["outcomes"]) != 50
            or dated_data.amount(proof["known_cents"]) != cost
        ):
            raise ValueError("UNVERIFIED_RISK")
        differences = [b[2] - a[2] for a, b in zip(baseline["outcomes"], row["outcomes"], strict=True)]
        cases[row["case"]] = {
            "jobs": row["fleet"]["all_jobs"],
            "repairs": row["repairs"],
            "minutes": row["all_person_minutes"],
            "delay": row["late_minutes"],
            "cost": dated_data.usd(cost),
            "late": row["late_aircraft"],
            "later": sum(n > 0 for n in differences),
            "earlier": sum(n < 0 for n in differences),
            "maxSlip": max(differences),
            "changed": row["starts"]["first_shift"]["changed"],
            "crew": row["starts"]["first_shift"]["crew_changed"],
            "added": row["starts"]["first_shift"]["added"],
            "removed": row["starts"]["first_shift"]["missing"],
        }
    patterns = {}
    for item in data["census"]:
        distribution = item["lifetime_per_aircraft"]
        share = sum(distribution[2:]) * 100 // sum(distribution)
        patterns[str(share)] = {
            "split": distribution,
            "written": item["written"],
            "jobs": item["released"],
            "arrivals": {day: item["future_cumulative_additions"][day] for day in ("7", "14", "21")},
        }
    return {"patterns": patterns, "cases": cases}


def shift_summary():
    """Only publish a total for a cut with every aircraft accounted for."""
    raw = (STUDY.parent / "horizon/shifts.json").read_bytes()
    if sha256(raw).hexdigest() != "3857b6cfc80cd27a2c8b2ffa26e5cd127bf6fe397feab9170a6bfc529ad20849":
        raise ValueError("RECHECK_CS722_SHIFTS")
    result = []
    for cut in json.loads(raw)["shifts"]:
        f = cut["plans"]["FORECAST"]
        count = f["known_finish"]
        cents = cut["forecast_cents"]
        missing = cut["forecast_unplaced"]
        blocked = f["dispositions"].get("BLOCKED", 0)
        deferred = f["dispositions"].get("DEFERRED", 0)
        if (
            count != f["known_late_cost"]
            or (count == cut["active_aircraft"]) != (cents is not None)
            or blocked + deferred != sum(missing.values())
            or any(p["violations"] or p["required_skips"] for p in cut["plans"].values())
        ):
            raise ValueError("UNVERIFIED_SHIFT")
        result.append(
            {
                "known": count,
                "cost": dated_data.usd(Fraction(cents)) if cents is not None else None,
                "jobs": cut["source_jobs"],
                "open": cut["source_open"],
                "parts": missing.get("PART_RELEASE_UNKNOWN", 0),
                "timing": missing.get("FLOOR_AFTER_COMMITTED_START", 0),
                "waiting": missing.get("PREDECESSOR_NOT_SCHEDULABLE", 0)
                + missing.get("PREDECESSOR_UNPLACED", 0),
            }
        )
    return result


def choice_summary():
    """Publish just six synthetic work options and their independently priced results."""
    sys.path.insert(0, str(dated_data.ROOT))
    try:
        from focus.performance.score import round_half_up

        model = import_module("evidence.30.points_next.decision")
        case = model.slots.fleet()
        sample = model.ledger(case)
    finally:
        sys.path.pop(0)
    archive = json.loads((STUDY.parent / "points_next/decision.json").read_bytes())
    if not archive["synthetic"] or archive["adopted"] or sample != archive["examples"]["qa50"]:
        raise ValueError("RECHECK_FLEET_CHOICE")
    rows = []
    for key, outcome in sample["outcomes"].items():
        # Allocate tenths by largest remainder, so the displayed breakdown also adds up.
        raw = {k: Fraction(v) * 10 for k, v in outcome["contributions"].items()}
        target = int(Decimal(outcome["candidate"]) * 10)
        tenths = {k: int(v) for k, v in raw.items()}
        rank = sorted(raw, key=lambda k: (tenths[k] - raw[k], k))
        for k in rank[: target - sum(tenths.values())]:
            tenths[k] += 1
        if sum(tenths.values()) != target or set(key) != tenths.keys():
            raise ValueError("CONTRIBUTIONS_MISMATCH")
        rows.append(
            {
                "key": key,
                "score": outcome["candidate"],
                "planned": int(outcome["planned_spm"]),
                "extra": int(outcome["extra_spm"]),
                "loss": format(round_half_up(Fraction(outcome["loss_cents"]) / 100, 2), ",.2f"),
                "credit": [{"key": k, "points": f"{v // 10}.{v % 10}"} for k, v in tenths.items()],
            }
        )
    return {
        "synthetic": True,
        "approved": False,
        "plan": sample["plan"],
        "goal": sum(j.spm for j in case.jobs if j.key in case.plan),
        "lines": len(case.finishes[case.plan]),
        "capacity": case.capacity,
        "jobs": [
            {"key": j.key, "spm": j.spm, "planned": j.key in case.plan, "line": j.line}
            for j in case.jobs
        ],
        "rows": rows,
    }


def render(source):
    local = json.loads((STUDY / "reduced.json").read_bytes())
    original = STUDY / "pipeline/50/python.json"
    updated = STUDY / "pipeline-repeat/50/python.json"
    native = STUDY / "pipeline-native/50/native.json"
    sys.path.insert(0, str(dated_data.ROOT))
    try:
        audit = import_module("evidence.30.dated.sql_audit")
        audit.audit(original, updated)
        audit.audit(updated, native)
        board = import_module("evidence.30.board_next.audit")
        boards = {name: board_summary(board.audit(name)) for name in ("cs722", "control")}
        deadline = import_module("evidence.30.dated.deadline")
        attempts = [*deadline.trials(), deadline.native_trial()]
    finally:
        sys.path.pop(0)
    result = {"sql": sql_summary(original, local), "repeat": sql_summary(updated, local)}
    result["native"] = sql_summary(native, local)
    result["boards"] = boards
    result["risk"] = risk_summary()
    result["shifts"] = shift_summary()
    full = STUDY / "50/native.json"
    result["full"] = full_data.payload(full)
    fleet = result["full"]
    baseline = sum(t[2] for row in fleet["rows"] for t in row["stations"])
    rework = sum(t[3] for row in fleet["rows"] for t in row["stations"])
    waiting = sum(t[2] + t[3] for row in fleet["rows"] for t in row["stations"] if t[1] > "2026-10-26")
    if (
        baseline + rework != fleet["jobs"]
        or sum(fleet["reasons"].values()) != fleet["jobs"] - fleet["scheduled"]
    ):
        raise ValueError("INVENTORY_MISMATCH")
    fleet.update(baseline=baseline, rework=rework, waiting=waiting, sqlAttempts=len(attempts))
    payload = json.dumps(result, separators=(",", ":"), sort_keys=True)
    if "<" in payload:
        raise ValueError("UNSAFE_EXPORT")
    prefix, rest = source.split(START)
    _, suffix = rest.split("</script>", 1)
    source = prefix + START + payload + "</script>" + suffix
    sys.path.insert(0, str(dated_data.ROOT))
    try:
        from tools.scoring_lab.points import examples

        points = json.dumps(examples(), separators=(",", ":"), sort_keys=True)
    finally:
        sys.path.pop(0)
    choices = json.dumps(choice_summary(), separators=(",", ":"), sort_keys=True)
    for name, payload in (("points", points), ("choice", choices)):
        if "<" in payload:
            raise ValueError("UNSAFE_POINTS")
        marker = f'<script type="application/json" id="{name}-data">'
        prefix, rest = source.split(marker)
        _, suffix = rest.split("</script>", 1)
        source = prefix + marker + payload + "</script>" + suffix
    return source


if __name__ == "__main__":
    source = dated_data.HTML.read_text(encoding="utf8")
    result = render(source)
    if sys.argv[1:] == ["--embed"]:
        dated_data.HTML.write_text(result, encoding="utf8")
    elif source != result:
        raise SystemExit("Stale trial summary")
