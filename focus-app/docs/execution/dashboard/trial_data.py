"""Publish only verified counts, timing, and public rollups from the dated trials."""

import json
import sys
from decimal import Decimal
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


def render(source):
    local = json.loads((STUDY / "reduced.json").read_bytes())
    original = STUDY / "pipeline/50/python.json"
    updated = STUDY / "pipeline-repeat/50/python.json"
    # Both runs must have independently scoped evidence for the same cuts and decisions.
    sys.path.insert(0, str(dated_data.ROOT))
    try:
        audit = import_module("evidence.30.dated.sql_audit")
        audit.audit(original, updated)
        attempts = import_module("evidence.30.dated.deadline").trials()
    finally:
        sys.path.pop(0)
    result = {"sql": sql_summary(original, local), "repeat": sql_summary(updated, local)}
    # The verified full-fleet receipt is now required for this release.
    full = STUDY / "50/native.json"
    result["full"] = full_data.payload(full)
    fleet = result["full"]
    baseline = sum(t[2] for row in fleet["rows"] for t in row["stations"])
    rework = sum(t[3] for row in fleet["rows"] for t in row["stations"])
    waiting = sum(
        t[2] + t[3] for row in fleet["rows"] for t in row["stations"] if t[1] > "2026-10-26"
    )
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
    return prefix + START + payload + "</script>" + suffix


if __name__ == "__main__":
    source = dated_data.HTML.read_text(encoding="utf8")
    result = render(source)
    if sys.argv[1:] == ["--embed"]:
        dated_data.HTML.write_text(result, encoding="utf8")
    elif source != result:
        raise SystemExit("Stale trial summary")
