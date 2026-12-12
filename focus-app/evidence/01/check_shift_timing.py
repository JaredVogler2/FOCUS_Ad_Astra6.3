"""Compare one pre-shift engineering trace with the active budget.

Without --receipt, print configured seconds only. A receipt is a local JSON
object for one run. Its statements are supplied by the caller. This comparison
cannot certify scope, validate a schedule, sign a receipt or publish a plan.

Use schema_version 1, the exact policy_id printed by the budget report,
and these UTC timestamps (YYYY-MM-DDTHH:MM:SS[.ffffff]Z or +00:00):

  pull_started_utc, data_cut_utc (either may come first),
  sources_published_utc, admitted_utc, scheduled_utc, validated_utc,
  readback_utc, finalized_at_utc, usable_display_utc, target_shift_start_utc.

Use durable executable acceptance for finalized_at_utc and the first usable,
authorized display of that accepted plan for usable_display_utc. Supply integer
counts open_aircraft, accounted_aircraft, violations, skipped_required_checks
and JSON booleans inventory_reconciled and independent_validation_complete.
No fixed fleet size is assumed. Omit unknown values or use null.

Exit 0 for budget-only or a complete trace meeting all limits and checks,
1 for an incomplete, missed or disqualified trace, 2 for invalid input.
"""

import argparse
import re
from datetime import datetime, timedelta
from pathlib import Path

from focus.codec import canonical_bytes, strict_loads
from focus.policy import Policy, PolicyError, load_policy

ROOT = Path(__file__).resolve().parents[2]
MILESTONES = {
    "stage_sources": "sources_published_utc",
    "acquire_admit": "admitted_utc",
    "schedule_executable": "scheduled_utc",
    "validate_executable": "validated_utc",
    "stage_readback_executable": "readback_utc",
    "sign_accept_executable": "finalized_at_utc",
}
TIMES = (
    "pull_started_utc",
    "data_cut_utc",
    *MILESTONES.values(),
    "usable_display_utc",
    "target_shift_start_utc",
)
COUNTS = ("open_aircraft", "accounted_aircraft", "violations", "skipped_required_checks")
FLAGS = ("inventory_reconciled", "independent_validation_complete")
FIELDS = {"schema_version", "policy_id", *TIMES, *COUNTS, *FLAGS}
UTC_PATTERN = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|\+00:00)"
)
MICROSECOND = timedelta(microseconds=1)


def _read_trace(trace: dict, policy_id: str) -> dict[str, datetime]:
    if not isinstance(trace, dict) or trace.keys() - FIELDS:
        raise ValueError("TRACE_FIELDS_INVALID")
    if type(trace.get("schema_version")) is not int or trace["schema_version"] != 1:
        raise ValueError("TRACE_VERSION_INVALID")
    if trace.get("policy_id") != policy_id:
        raise ValueError("TRACE_POLICY_MISMATCH")
    for key in COUNTS:
        if trace.get(key) is not None and (type(trace[key]) is not int or trace[key] < 0):
            raise ValueError("TRACE_COUNT_INVALID")
    for key in FLAGS:
        if trace.get(key) is not None and type(trace[key]) is not bool:
            raise ValueError("TRACE_FLAG_INVALID")

    stamps = {}
    for key in TIMES:
        value = trace.get(key)
        if value is None:
            continue
        if not isinstance(value, str) or not UTC_PATTERN.fullmatch(value):
            raise ValueError("TRACE_TIMESTAMP_INVALID")
        try:
            stamps[key] = datetime.fromisoformat(value)
        except ValueError:
            raise ValueError("TRACE_TIMESTAMP_INVALID") from None
    # The deadline may be missed, so it is not part of the ordered chain.
    for start in TIMES[:2]:
        chain = [stamps[key] for key in (start, *TIMES[2:-1]) if key in stamps]
        if chain != sorted(chain):
            raise ValueError("TRACE_ORDER_INVALID")
    return stamps


def compare(policy: Policy, target_minutes: int, trace: dict | None = None) -> dict:
    if type(target_minutes) is not int or target_minutes <= 0:
        raise ValueError("TARGET_INVALID")
    steps = policy.map("pipeline.step_budget_seconds")
    if (
        steps.keys() != MILESTONES.keys()
        or policy.str("pipeline.window_start") != "SOURCE_RUN_CUTOFF"
        or policy.str("pipeline.window_end") != "EXECUTABLE_FINALIZE_COMMIT"
    ):
        raise ValueError("UNSUPPORTED_BUDGET")
    d28 = policy.int("pipeline.pre_shift_budget_minutes") * 60
    target = target_minutes * 60
    total = sum(steps.values())
    report = {
        "schema_version": 1,
        "policy_id": policy.policy_id,
        "engineering_target_seconds": target,
        "d28_limit_seconds": d28,
        "configured_seconds": {
            "steps": steps,
            "through_validation": total
            - steps["stage_readback_executable"]
            - steps["sign_accept_executable"],
            "through_acceptance": total,
            "d28_margin_before_extra_waits": d28 - total,
            "target_margin_before_extra_waits_and_display": target - total,
        },
        "status": "unknown",
        "source": "budget_only" if trace is None else "unverified_local_trace",
        "observed": None,
    }
    if trace is None:
        return report

    stamps = _read_trace(trace, policy.policy_id)
    missing = sorted(key for key in FIELDS if trace.get(key) is None)
    if missing:
        return {**report, "missing": missing}

    start = min(stamps["pull_started_utc"], stamps["data_cut_utc"])
    display = stamps["usable_display_utc"]
    elapsed = (display - start) // MICROSECOND
    accepted = (stamps["finalized_at_utc"] - stamps["data_cut_utc"]) // MICROSECOND
    margin = (stamps["target_shift_start_utc"] - display) // MICROSECOND
    # Disjoint milestone spans include waits, retries and approval latency.
    previous = start
    spans = {}
    for phase, key in (*MILESTONES.items(), ("display", "usable_display_utc")):
        spans[phase] = (stamps[key] - previous) // MICROSECOND
        previous = stamps[key]
    checks = {
        "within_engineering_target": elapsed <= target * 1_000_000,
        "within_d28": accepted <= d28 * 1_000_000,
        "display_ready_by_shift_start": margin >= 0,
        "whole_fleet_accounted": 0 < trace["open_aircraft"] == trace["accounted_aircraft"],
        "no_violations": trace["violations"] == 0,
        "no_required_skips": trace["skipped_required_checks"] == 0,
        **{key: trace[key] for key in FLAGS},
    }
    report["observed"] = {
        "open_aircraft": trace["open_aircraft"],
        "earlier_of_pull_or_cut_to_display_us": elapsed,
        "cut_to_acceptance_us": accepted,
        "display_margin_to_shift_us": margin,
        "milestone_spans_including_waits_us": spans,
        "checks": checks,
    }
    report["status"] = "meets" if all(checks.values()) else "missed"
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--policy", required=True)
    parser.add_argument("--target-minutes", type=int, required=True)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args(argv)
    try:
        policy = load_policy(ROOT, args.policy)
        trace = None
        if args.receipt is not None:
            trace = strict_loads(args.receipt.read_bytes())
            if trace is None:
                raise ValueError("TRACE_FIELDS_INVALID")
        report = compare(policy, args.target_minutes, trace)
        code = 0 if trace is None or report["status"] == "meets" else 1
    except (ValueError, PolicyError, OSError) as exc:
        reason = getattr(exc, "code", None)
        if reason is None:
            reason = str(exc) if isinstance(exc, ValueError) else "TRACE_READ_FAILED"
        report = {"schema_version": 1, "status": "invalid", "code": reason}
        code = 2
    print(canonical_bytes(report).decode("utf-8"))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
