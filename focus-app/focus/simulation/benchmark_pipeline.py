"""Stage 30, SQL-backed cold run and two repeats with a separate timing target for display."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from statistics import median
from types import SimpleNamespace

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import disposable_benchmark_environment, load_settings
from focus.engine.max.optimizer import neighborhoods, repair
from focus.engine.max.optimizer.orchestrator import VERSION
from focus.ids import digest_id
from focus.native import resolve_engine
from focus.orchestration import PLAN_STEPS
from focus.pipeline_status import _engineering, step_budgets
from focus.policy import load_policy_set
from focus.simulation import benchmark_delivery, snapshot_timing
from focus.simulation.benchmark_failures import config
from focus.simulation.benchmark_receipts import (
    PURPOSES,
    STAGES,
    _digest,
    _integer,
    _search,
    _validity,
    experiment,
    provenance,
)
from focus.simulation.released_fleet import SQL_WORKLOADS
from focus.simulation.scheduler_benchmark import ACQUISITION_STAGES
from focus.validation.plan import ARTIFACT_CHECKS, REQUIRED_CHECKS
from focus.web.api import command_budget_allowed

_SIGN = "sign_accept_executable"
BOARD_TEAM = "PROD-01"
BOARD_PERSONA = "lead-prod-01"
_RSS_LIMITS = {"scheduler": 8192, "stager": 4096, "signer": 1024, "web": 1024}


def _require(ok):
    if not ok:
        raise ValueError("BENCHMARK_INVALID")


def _measure(args, size, policy):
    args.progress(stage="prepare_replica")
    request = {
        "size": size,
        "workload": args.workload,
        "engine": args.engine,
        "progress": str(args.progress.path),
        "policy": policy,
        **({"binary_source": True} if getattr(args, "binary_source", False) else {}),
        **({"observe_board": True} if getattr(args, "observe_board", False) else {}),
        **({"resident_app": True} if getattr(args, "resident_app", False) else {}),
        **{
            k: getattr(args, k)
            for k in ("seed", "solver", "budget_seconds", "max_moves", "runtime_limit")
        },
    }
    child = subprocess.run(
        [sys.executable, "-m", "tools.benchmark_sql"],
        input=canonical_bytes(request),
        capture_output=True,
        check=False,
        cwd=Path(__file__).resolve().parents[2],
        env={
            "PATH": os.defpath,
            "LANG": "C.UTF-8",
            "HOME": str(args.progress.path.parent),
            **disposable_benchmark_environment(),
        },
    )
    if child.returncode:
        raise ValueError(
            f"BENCHMARK_SIGNAL_{-child.returncode}"
            if child.returncode < 0
            else "BENCHMARK_WORKER_FAILED"
        )
    response = strict_loads(child.stdout)
    _require(type(response) is dict)
    if response.get("error"):
        raise ValueError(response["error"])
    return response


def _distribution(values):
    values = list(values)
    _require(len(values) == 3 and all(type(x) is int and x >= 0 for x in values))
    return {"median": median(values), "max": max(values)}


def _tables(samples):
    return [
        {
            "sample": s["sample"],
            "step": step,
            **entry,
            "seconds": format(Decimal(entry["elapsed_ns"]) / 1_000_000_000, ".9f"),
        }
        for s in samples
        for step, rows in sorted(s["table_inserts"].items())
        for entry in rows
    ]


def _aggregate(samples):
    cold = samples[0]
    wall = {}
    steps = {}
    for spec in PLAN_STEPS:
        name = spec.name
        steps[name] = _distribution(
            next(r["duration_ms"] for r in s["report"]["steps"] if r["name"] == name) for s in samples
        )
        # Retain the pipeline timer. Separately include process startup and
        # the interrupted first attempt on the recovery sample.
        wall[name] = _distribution(
            s["timings"][name]["wall_ms"]
            + (s["timings"]["interrupted_signer"]["wall_ms"] if s["recovered"] and name == _SIGN else 0)
            for s in samples
        )
    peaks = {k: _distribution(s["peak_rss_mb"][k] for s in samples) for k in cold["peak_rss_mb"]}
    defects = []
    for s in samples:
        flags = []
        if not s["engineering"]["within_target"]:
            flags.append("DISPLAY_OVER_TARGET")
        if not s["engineering"]["display_by_shift_start"]:
            flags.append("DISPLAY_LATE")
        if not s["window"]["within_budget"] or s["window"]["late"]:
            flags.append("FINALIZE_LATE")
        flags.extend("OVER_STEP_BUDGET:" + name for name in s["window"]["over_step_budget"])
        flags.extend(
            "RSS_OVER_TARGET:" + role for role, n in _RSS_LIMITS.items() if s["peak_rss_mb"][role] > n
        )
        for purpose in PURPOSES:
            search = s["receipts"]["schedule_" + purpose.lower()]["search"]
            flags.extend(f"{flag}:{purpose}" for flag in search["flags"])
        if flags:
            defects.append({"sample": s["sample"], "flags": flags})
    return {
        "table_inserts": _tables(samples),
        "step_ms": steps,
        "step_wall_ms": wall,
        "role_peak_rss_mb": peaks,
        "peak_rss_mb": {k: v["max"] for k, v in peaks.items()},
        "performance_defects": defects,
        "all_displays_on_time": all(
            s["engineering"]["within_target"] and s["engineering"]["display_by_shift_start"]
            for s in samples
        ),
    }


def _headline(sample):
    receipts = sample["receipts"]
    return {
        **{
            k: sample[k]
            for k in (
                "validity",
                "decision_digest",
                "window",
                "engineering",
                "fleet_counts",
                "stages_ms",
                "search",
            )
        },
        "aircraft": sample["fleet_counts"]["aircraft"],
        **({"acceleration": sample["acceleration"]} if "acceleration" in sample else {}),
        "purposes": {
            purpose: {
                "validity": sample["validity"],
                "stages_ms": sample["stages_ms" if purpose == "EXECUTABLE" else "forecast_stages_ms"],
                **{
                    k: receipts["schedule_" + purpose.lower()][k] for k in ("decision_digest", "search")
                },
            }
            for purpose in PURPOSES
        },
    }


def run_pipeline(args, size):
    policies = load_policy_set(load_settings({}))
    planning = policies.planning
    settings = config(args, planning)
    # The CLI seed controls the source fixture. Real pipeline workers always
    # obtain the neighborhood RNG seed from the signed planning policy.
    settings.update(
        optimizer_seed=neighborhoods.seed(planning),
        step_budget_seconds=dict(step_budgets(planning)),
    )
    if not command_budget_allowed(args.budget_seconds, planning):
        raise ValueError("BUDGET_TOO_LARGE")
    if settings["max_repairs"] != repair.max_repairs(planning) or settings[
        "max_moves"
    ] > neighborhoods.max_moves(planning):
        raise ValueError("INVALID_SEARCH_BOUND")
    active = (planning, policies.grading)
    policy = {p.policy_key: p.semantic_sha for p in active}
    base = {
        **provenance(),
        "schema_version": 1,
        "pipeline_revision": 3,
        "synthetic": True,
        "suite": "pipeline",
        "fleet": f"{args.workload}_{size}",
        "seed": args.seed,
        "policy": policy,
        "policy_id": planning.policy_id,
        "policy_ids": {p.policy_key: p.policy_id for p in active},
        "config": settings,
        "experiment": experiment(planning, settings),
        "engine": resolve_engine(args.engine),
        "algorithm_version": VERSION,
        "global_optimality_proven": False,
        "headline_sample": 0,
        "sample_order": ["cold", "warm_recovery", "warm"],
        "runtime_limit_seconds_per_sample": args.runtime_limit,
    }
    result = _measure(args, size, policy)
    if args.workload != "production":
        base["release_window"] = result["release_window"]
    samples = result["samples"]
    _sample_ids(samples)
    _require(
        all(
            (field in sample) == getattr(args, flag, False)
            for sample in samples
            for field, flag in (
                ("binary_source", "binary_source"),
                ("app_reuse", "resident_app"),
                ("executable_board", "observe_board"),
            )
        )
    )
    if args.engine == "native" and any(
        calls.get("rust") for calls in samples[0]["acceleration"]["sweeps"].values()
    ):
        base["engine"].update(used="native", available=True, reason=None)
    return {
        **base,
        "setup_ms": result["setup_ms"],
        "elapsed_ms": result["elapsed_ms"],
        "samples": samples,
        **_headline(samples[0]),
        **_aggregate(samples),
    }


def _sample_ids(samples):
    _require(len(samples) == 3)
    for i, sample in enumerate(samples):
        _require(sample["sample"] == i and sample["synthetic"] is True)
        _require(sample["recovered"] is (i == 1))
        _require({r["name"] for r in sample["report"]["steps"]} == {spec.name for spec in PLAN_STEPS})


def display_engineering(report, receipts, observed):
    """Join a browser observation to a copy, leaving durable receipts untouched."""
    window = report["window"]
    request = SimpleNamespace(
        cutoff=datetime.fromisoformat(window["data_cut_utc"]),
        shift_start=datetime.fromisoformat(window["target_shift_start_utc"]),
    )
    project = dict(receipts["project_executable"], authorized_display_utc=observed)
    return _engineering(
        request, dict(receipts, project_executable=project), report["projection_status"]["EXECUTABLE"]
    )


def board_identity(scope):
    """Register the reduced shift pilot separately. The plan never selects the lead."""
    if re.fullmatch(r"SITE=DEMO;PROGRAM=787:shift-389:lead09:[0-9a-f]{32}:0", scope):
        return "PROD-09", "lead-prod-09"
    return BOARD_TEAM, BOARD_PERSONA


def validate_board(sample):
    """Reconcile the separate board deadline and the one shared monotonic clock."""
    b = sample["executable_board"]
    report, receipts, timings = sample["report"], sample["receipts"], sample["timings"]
    sign = receipts["sign_accept_executable"]
    counts = b["counts"]
    team, persona = board_identity(report["scope"])
    _require(
        b["synthetic"] is True
        and b["persona"] == persona
        and b["team"] == team
        and b["shift_id"] == report["window"]["target_shift_id"]
        and b["plan_id"] == report["executable_plan_id"] == sign["plan_id"]
        and b["manifest_sha"] == sign["manifest_sha"]
        and b["source_run_id"] == report["source_run_id"]
        and all(_digest(b[k]) for k in ("actions_sha", "goal_sha"))
        and counts.keys() == {"actions", "dispatchable", "blocked", "unchecked"}
        and all(_integer(n) for n in counts.values())
        and all(_integer(b[k], 1) for k in ("checked", "named_people", "goal_units"))
        and all(_integer(n, 1) for n in b["reasons"].values())
        and b["goal_units"] <= sign["units"]
        and counts["unchecked"] == b["required_skips"] == 0
        and counts["actions"] == b["checked"] == counts["dispatchable"] + counts["blocked"] > 0
        and sum(b["reasons"].values()) >= counts["blocked"],
    )
    cut = datetime.fromisoformat(report["window"]["data_cut_utc"])
    observed = (datetime.fromisoformat(b["observed_utc"]) - cut) // timedelta(milliseconds=1)
    dispatch = timings["board_dispatch"]
    browser = timings["board_display"]
    forecast = timings["schedule_forecast"]
    _require(
        dispatch["role"] == "app"
        and browser["role"] == "reader"
        and all(_integer(t[k], 1) for t in (browser, dispatch) for k in ("wall_ms", "cumulative_ms"))
        and timings["project_executable"]["cumulative_ms"]
        <= dispatch["cumulative_ms"] - dispatch["wall_ms"] + 1
        and dispatch["cumulative_ms"] <= browser["cumulative_ms"] - browser["wall_ms"] + 1
        and browser["cumulative_ms"] - browser["wall_ms"] - 1
        <= observed
        <= browser["cumulative_ms"]
        <= forecast["cumulative_ms"] - forecast["wall_ms"] + 1
        and forecast["cumulative_ms"] <= timings["display"]["cumulative_ms"] <= sample["total_ms"]
        and b["engineering"] == display_engineering(report, receipts, b["observed_utc"])
        and b["engineering"]["reason"] is None,
    )


def _check_timing(sample):
    receipts = sample["receipts"]
    source, signed = receipts["acquire_admit"], receipts[_SIGN]
    window, display, actual = sample["window"], sample["display"], sample["engineering"]
    cut = datetime.fromisoformat(window["data_cut_utc"])
    shift = datetime.fromisoformat(window["target_shift_start_utc"])
    final = datetime.fromisoformat(signed["finalized_at_utc"])
    observed = datetime.fromisoformat(display["observed_utc"])
    first = datetime.fromisoformat(source["first_pull_utc"])
    start = min(first, cut)
    elapsed = observed - start
    _require(
        window == sample["report"]["window"]
        and sample["plan_and_dashboard_ready_utc"]
        == window["plan_and_dashboard_ready_utc"]
        == signed["finalized_at_utc"]
        and datetime.fromisoformat(source["cutoff"]) == cut
        and cut
        <= final
        <= datetime.fromisoformat(receipts["sign_accept_forecast"]["finalized_at_utc"])
        <= observed
        and first <= final
        and window["budget_minutes"] == 20
        and shift == cut + timedelta(minutes=20)
        and window["late"] is (final > shift)
        and window["within_budget"] is (final <= shift)
        and window["step_seconds"]["stage_sources"] == source["stage_sources_seconds"]
        and window["minutes_used"]
        == str(
            (Decimal((final - cut) // timedelta(microseconds=1)) / 60_000_000).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        )
    )
    _require(
        display["synthetic"] is True
        and display["rows"] == sample["fleet_counts"]["aircraft"]
        and display["plan_id"] == signed["plan_id"]
        and display["manifest_sha"] == signed["manifest_sha"]
        and actual["reason"] is None
        and actual["target_seconds"] == 900
        and datetime.fromisoformat(actual["first_pull_utc"]) == first
        and datetime.fromisoformat(actual["earlier_pull_or_cut_utc"]) == start
        and datetime.fromisoformat(actual["authorized_display_utc"]) == observed
        and Decimal(actual["elapsed_seconds"]) * 1_000_000 == elapsed // timedelta(microseconds=1)
        and actual["within_target"] is (elapsed <= timedelta(seconds=900))
        and actual["display_by_shift_start"] is (observed <= shift)
        and sample["report"]["engineering"]["within_target"] is None
    )


def _check_acquisition(sample, budgets):
    """Keep the observed SQL lease clock distinct from synthetic elapsed time."""
    stages = sample["acquisition_stages_ms"]
    _require(set(ACQUISITION_STAGES) <= stages.keys() and all(_integer(n) for n in stages.values()))
    basis = sample["clock_basis"]
    window = sample["window"]
    cut = datetime.fromisoformat(window["data_cut_utc"])
    final = datetime.fromisoformat(window["plan_and_dashboard_ready_utc"])
    before = datetime.fromisoformat(basis["before_claim_utc"])
    after = datetime.fromisoformat(basis["after_claim_utc"])
    first_step = sample["report"]["steps"][0]
    _require(
        basis["timeline"] == "SYNTHETIC_CUT_PLUS_MONOTONIC_ELAPSED"
        and basis["step_timestamps"] == "SQL_SERVER_UTC"
        and first_step["name"] == "acquire_admit"
        and datetime.fromisoformat(basis["recorded_start_utc"])
        == datetime.fromisoformat(first_step["started_utc"])
        and cut <= before <= after <= final
        and basis["cut_to_claim_lower_us"] == (before - cut) // timedelta(microseconds=1)
        and basis["cut_to_claim_upper_us"] == (after - cut) // timedelta(microseconds=1)
    )
    _require(all(_integer(v, 1) for v in budgets.values()))
    over = {
        name for name, seconds in window["step_seconds"].items() if Decimal(seconds) > budgets[name]
    }
    _require(
        over == set(window["over_step_budget"])
        and bool(over) == ("OVER_STEP_BUDGET" in window["flags"])
    )


def _check_proofs(proofs, ids, fleet):
    _require(proofs.keys() == ids.keys() and len(set(ids.values())) == len(ids))
    for name, proof in proofs.items():
        expected = REQUIRED_CHECKS if name == "candidate" else ARTIFACT_CHECKS
        counts = proof["checks"]
        empty = proof["vacuous"]
        _require(
            ids[name] == proof["id"]
            and proof["valid"] is True
            and proof["violations"] == proof["required_skips"] == 0
            and counts.keys() == set(expected)
            and counts["E_INVENTORY"] == fleet["all_jobs"]
            and counts["E_ECONOMICS"] == fleet["aircraft"]
            and empty.keys() == {k for k, count in counts.items() if count == 0}
            and all(_integer(n) for n in counts.values())
            and (not empty or (empty.keys() == {"E_COMMITMENT"} and empty["E_COMMITMENT"]))
        )


def _check_objective(solved, counts, purpose):
    # Every full-density fixture line has backlog, a supported model price and a
    # CS744 due date. Missing finishes must remain visible as unknown costs.
    objective = solved["objective"]
    dispositions = solved["dispositions"]
    missing = objective["finish_unknown"]
    _require(
        all(_integer(n) for n in dispositions.values())
        and dispositions.get("VERIFIED_COMPLETE", 0) == counts["all_jobs"] - counts["open_jobs"]
        and objective["unplanned_open_jobs"]
        == sum(objective["unplanned_open_jobs_by_reason"].values())
        == counts["open_jobs"] - dispositions.get("SCHEDULED", 0) - dispositions.get("CONDITIONAL", 0)
        and objective["plan"] == purpose
        and objective["aircraft"]
        == counts["aircraft"]
        == objective["due_date_known"]
        == objective["rate_known"]
        == objective["cost_known"] + missing
        == objective["finish_known"] + objective["finish_conditional"] + missing
        and not objective["aircraft_without_rate"]
        and not objective["aircraft_without_due_date"]
        and len(set(objective["aircraft_without_finish"])) == missing
        and objective["cost_unknown_by_reason"] == ({"COMPLETION_UNKNOWN": missing} if missing else {})
    )


def _check_dated(sample, expected_shortages, *, verified_complete=0):
    """All visible work must have a conditional forecast. Delivery dates never authorize dispatch."""
    receipts = sample["receipts"]
    source = receipts["acquire_admit"]
    shortages = source["datasets"]["etracs_active"]
    executable = receipts["schedule_executable"]
    forecast = receipts["schedule_forecast"]
    objective = forecast["objective"]
    counts = sample["fleet_counts"]
    dispositions = {"CONDITIONAL": counts["open_jobs"]}
    if verified_complete:
        dispositions["VERIFIED_COMPLETE"] = verified_complete
    _require(
        _integer(verified_complete)
        and counts["open_jobs"] + verified_complete == counts["all_jobs"]
        and shortages == expected_shortages
        and shortages["status"] == "ROWS"
        and _integer(shortages["rows"], 1)
        and not source["readiness_gaps"].get("PART_RELEASE_UNKNOWN")
        and not executable["objective"]["unplanned_open_jobs_by_reason"].get("PART_RELEASE_UNKNOWN")
        and not executable["dispositions"].get("CONDITIONAL")
        and forecast["dispositions"] == dispositions
        and not objective["unplanned_open_jobs_by_reason"]
        and objective["unplanned_open_jobs"] == objective["finish_unknown"] == 0
        and objective["finish_conditional"] == objective["cost_known"] == counts["aircraft"]
    )


def _check_plan(sample, purpose, cfg, *, expected_mode="FULL_SOLVE", expected_version=1):
    _require(expected_mode in ("FULL_SOLVE", "REPAIR") and expected_version in (1, 2))
    suffix = purpose.lower()
    receipts = sample["receipts"]
    counts = sample["fleet_counts"]
    source = receipts["acquire_admit"]
    solved = receipts["schedule_" + suffix]
    validated = receipts["validate_" + suffix]
    staged = receipts["stage_readback_" + suffix]
    signed = receipts["sign_accept_" + suffix]
    projected = receipts["project_" + suffix]
    rows = signed["row_counts"]
    _require(
        solved["status"] == "ok"
        and solved["purpose"] == purpose
        and solved["global_optimality_proven"] is False
        and solved["mode_ran"] == expected_mode
        and solved["source_run_id"] == source["source_run_id"]
        and solved["snapshot_id"] == source["snapshot_id"]
        and solved["jobs"]
        == sum(solved["dispositions"].values())
        == rows["PlanJobDisposition"]
        == counts["all_jobs"]
        and solved["phases"] == counts["phases"]
        and solved["duties"] == rows["PlanDuty"] > 0
        and rows["PlanCrewMember"] >= rows["PlanAssignment"] == solved["assignments"] > 0
        and rows["PlanAircraftOutcome"] == counts["aircraft"]
        and solved["candidate_id"] == validated["candidate_id"] == staged["candidate_id"]
        and staged["status"] == "READBACK"
        and staged["content_sha"] == validated["content_sha"] == signed["content_sha"]
        and signed["current"] is True
        and signed["head_version"] == expected_version
        and signed["plan_id"] == projected["plan_id"] == sample["report"][suffix + "_plan_id"]
        and signed["manifest_sha"] == projected["manifest_sha"] == projected["rehashed_sha"]
        and projected["verified"] is True
        and sample["report"]["projection_status"][purpose] == "READ_MODEL_VERIFIED"
        and _digest(solved["decision_digest"])
        and _digest(sample["acceptance"][purpose])
    )
    if purpose == "EXECUTABLE":
        _require(signed["goals"] and signed["units"])
        _require(
            solved["decision_digest"] == sample["decision_digest"]
            and solved["search"] == sample["search"]
        )
    else:
        expected = counts["aircraft"]
        if expected_version == 2:
            expected = benchmark_delivery.checked_count(
                sample["delivery_history"], signed["plan_id"], expected
            )
        _require(
            signed["delivery_observations"] == expected
            and signed["delivery_receipt"] == "RECORDED"
            and signed["goals"] == signed["units"] == 0
        )
    _check_objective(solved, counts, purpose)
    for proof in (solved["validation"], validated):
        _require(proof["valid"] is True and proof["violations"] == proof["required_skips"] == 0)
    candidate = sample["validation"][purpose]["candidate"]
    coverage = solved["validation"]["coverage"]
    _require(coverage.keys() == candidate["checks"].keys())
    for group, check in coverage.items():
        _require(
            check["required"] is True
            and check["items"] == candidate["checks"][group]
            and check["status"] == ("CHECKED" if check["items"] else "VACUOUS")
        )
    _check_proofs(
        sample["validation"][purpose],
        {
            "candidate": solved["validation"]["id"],
            "serialized": validated["validation_id"],
            "detached": validated["detached_validation_id"],
            "readback": staged["readback_validation_id"],
        },
        counts,
    )
    stats = solved["search"]
    _search(stats)
    allowance = Decimal(stats["budget_seconds"]) * Decimal(stats["first_pass_budget_share"]) * 1000
    fraction = Decimal(stats["search_ms"]) / max(1, stats["first_pass_ms"] + stats["search_ms"])
    _require(
        (expected_mode == "FULL_SOLVE" and stats["first_pass_ms"] > allowance)
        == ("FIRST_PASS_OVER_BUDGET" in stats["flags"])
        and (expected_mode == "REPAIR") == (stats["stop_reason"] == "REPAIR")
        and stats["search_share"] == format(fraction, ".6f")
        and (cfg["solver"] != "off" or solved["solver"]["status"] == "DISABLED")
    )
    stages = sample["stages_ms" if purpose == "EXECUTABLE" else "forecast_stages_ms"]
    _require(
        stats["moves"] <= stats["max_moves"] == cfg["max_moves"]
        and stats["max_repairs"] == cfg["max_repairs"]
        and stats["requested_budget_seconds"] == cfg["budget_seconds"][purpose]
        and stages["first_pass"] == stats["first_pass_ms"]
        and stages["search"] == stats["search_ms"]
        and set(STAGES) <= stages.keys()
        and all(_integer(x) for x in stages.values())
        and all(stages[k] == v for k, v in solved["timings_ms"].items())
    )


def _check_binary_source(sample):
    """Every reported source batch must have a matching verified wire acknowledgement."""
    from focus.data.snapshot_store import _SQL_CHUNK_BYTES

    counts = sample["binary_source"]
    inserts = sample["table_inserts"]["acquire_admit"]
    size = sample["snapshot_storage"]["uploaded_bytes"]
    sent = size if size > _SQL_CHUNK_BYTES else 0
    _require(
        counts
        == {
            "blocks": (sent + _SQL_CHUNK_BYTES - 1) // _SQL_CHUNK_BYTES,
            "upload_bytes": sent,
            "inserts": sum(r["batches"] for r in inserts),
            "rows": sum(r["rows"] for r in inserts),
            "batch_bytes": sum(r["json_bytes"] for r in inserts),
        }
        and all(_integer(x) for x in counts.values())
        and counts["inserts"] > 0
    )


def _check_inserts(sample):
    counts = sample["fleet_counts"]
    by_step = {}
    for name, entries in sample["table_inserts"].items():
        batches = by_step[name] = {}
        for row in entries:
            elapsed, rows = row["elapsed_ns"], row["rows"]
            _require(
                _integer(elapsed, 1)
                and _integer(rows)
                and _integer(row["batches"])
                and _integer(row["json_bytes"])
                and bool(row["batches"]) == bool(rows)
                and row["rows_per_second"]
                == (f"{rows * 1_000_000_000 / elapsed:.2f}" if rows else None)
            )
            batches[row["table"]] = batches.get(row["table"], 0) + rows
    snapshot = by_step["acquire_admit"]
    if "snapshot_storage" in sample:
        _require(
            snapshot_timing.valid(
                sample["snapshot_storage"],
                sample["acquisition_stages_ms"]["store_snapshot"],
                sample["table_inserts"]["acquire_admit"],
            )
        )
    for table, metric in (
        ("Aircraft", "aircraft"),
        ("Job", "all_jobs"),
        ("Phase", "phases"),
        ("Edge", "edges"),
        ("TeamAuthority", "people"),
    ):
        _require(snapshot["focus.Snapshot" + table] == counts[metric])
    for name in (_SIGN, "sign_accept_forecast"):
        for table, count in sample["receipts"][name]["row_counts"].items():
            _require(by_step[name].get("focus." + table, 0) == count)


def _check_steps(sample):
    report = sample["report"]
    steps = {s["name"]: s for s in report["steps"]}
    outbox = {e["step"]: e["output_sha"] for e in report["outbox"]}
    _require(
        report["state"] == "completed"
        and report["pipeline_id"]
        == sample["pipeline_id"]
        == digest_id("PIP", (report["scope"], report["key"]))
        and _digest(sample["request_sha"])
        and _digest(sample["outbox_sha"])
        and len(report["steps"]) == len(report["outbox"]) == len(PLAN_STEPS)
        and {s.name for s in PLAN_STEPS} == steps.keys() == sample["receipts"].keys() == outbox.keys()
    )
    stages = {
        "sign_accept": "sign_accept_finalize",
        "stage_readback": "stage_readback",
        "schedule": "schedule",
        "validate": "validate",
        "project": "project",
    }
    for spec in PLAN_STEPS:
        name = spec.name
        step = steps[name]
        action, _, suffix = name.rpartition("_")
        if action in stages:
            key = "stages_ms" if suffix == "executable" else "forecast_stages_ms"
            _require(sample[key][stages[action]] == step["duration_ms"])
        _require(
            step["role"] == sample["timings"][name]["role"] == spec.role
            and step["status"] == "completed"
            and step["attempts"] == 1 + (name == _SIGN and sample["recovered"])
            and step["output_sha"] == outbox[name] == content_sha256(sample["receipts"][name])
            and Decimal(sample["step_seconds"][name]) * 1000 == step["duration_ms"]
        )
        if spec.in_window:
            _require(sample["window"]["step_seconds"][name] == sample["step_seconds"][name])
    _require(
        steps["acquire_admit"]["duration_ms"]
        == sample["stages_ms"]["acquire_admit"]
        == sample["forecast_stages_ms"]["acquire_admit"]
        and sample["receipts"]["retention"]["applied"] is True
        and sample["receipts"]["retention"]["kind"] == "ALL"
    )
    paired = sample.get("paired_input_reuse", False)
    _require(type(paired) is bool)
    for purpose in PURPOSES:
        name = "schedule_" + purpose.lower()
        first = sample["timings"][name]
        second = sample["timings"]["validate_" + purpose.lower()]
        if paired:
            _require(
                first.get("process") == second.get("process") == name
                and all(
                    _integer(timing[k], 0)
                    for timing in (first, second)
                    for k in ("wall_ms", "cumulative_ms", "peak_rss_mb")
                )
                and first["wall_ms"] <= first["cumulative_ms"] <= second["cumulative_ms"]
                and 0 < first["peak_rss_mb"] <= second["peak_rss_mb"]
                and abs(second["cumulative_ms"] - first["cumulative_ms"] - second["wall_ms"]) <= 2
            )
        else:
            _require("process" not in first and "process" not in second)
    for timing in sample["timings"].values():
        key = {"app": "scheduler", "reader": "web"}.get(timing["role"], timing["role"])
        _require(sample["peak_rss_mb"][key] >= timing["peak_rss_mb"] > 0)
    # The browser reports the observed instant before shutdown. It must be
    # inside the browser worker's measured interval, even on a late run.
    browser = sample["timings"]["display"]
    cut = datetime.fromisoformat(sample["window"]["data_cut_utc"])
    seen = datetime.fromisoformat(sample["display"]["observed_utc"])
    observed_ms = (seen - cut) // timedelta(milliseconds=1)
    _require(
        browser["role"] == "reader"
        and sample["timings"]["audit"]["cumulative_ms"] <= observed_ms
        and browser["cumulative_ms"] - browser["wall_ms"] - 1
        <= observed_ms
        <= browser["cumulative_ms"]
        <= sample["wall_through_browser_shutdown_ms"]
        <= sample["total_ms"]
    )
    signed = sample["receipts"][_SIGN]
    if sample["recovered"]:
        audit = {k: sample[k] for k in ("report", "receipts", "acceptance", "validation", "outbox_sha")}
        if "frozen" in sample:
            audit["frozen"] = sample["frozen"]
        replay = sample["same_key_replay"]
        _require(
            signed["recovered_from"] == "READ_MODEL"
            and sample["interruption"]["plan_id"] == signed["plan_id"]
            and sample["interruption"]["acceptance_sha"] == sample["acceptance"]["EXECUTABLE"]
            and replay["unchanged"] is True
            and replay["evidence_sha"] == content_sha256(audit)
            and all("replay_" + name in sample["timings"] for name in steps)
        )
    else:
        _require(
            signed["recovered_from"] is None
            and sample["interruption"] is sample["same_key_replay"] is None
        )


def _check_app_reuse(sample):
    """One private app worker and one original reconstruction per synthetic cut."""
    board = "executable_board" in sample
    initial = {"rebuilt": 1, "dispatch": 0, "schedule": 0}
    after_board = dict(initial, dispatch=int(board))
    expected = {
        "schedule_executable": initial,
        **({"board_dispatch": after_board} if board else {}),
        "schedule_forecast": dict(after_board, schedule=1),
    }
    data = sample.get("app_reuse")
    _require(
        sample.get("paired_input_reuse") is True
        and data == expected
        and all(type(n) is int for counts in data.values() for n in counts.values())
        and all(sample["timings"][label]["role"] == "app" for label in expected)
    )


def _check_scopes(doc, revision):
    """Prevent relabeling a historical run or substituting another sample's fleet."""
    size = doc["fleet_counts"]["aircraft"]
    profile = doc["fleet"].removesuffix(f"_{size}")
    released = profile in SQL_WORKLOADS
    if profile.startswith("released-"):
        _require(released and size == 50 and SQL_WORKLOADS[profile] == doc["fleet_counts"]["all_jobs"])
    dated = profile.startswith("dated")
    prefix = doc["samples"][0]["report"]["scope"].rsplit(":", 1)[0]
    for sample in doc["samples"]:
        scope = sample["report"]["scope"]
        _require((":released-" in scope) == released and (":dated-" in scope) == dated)
        if released or dated:
            _require(
                revision >= 2
                and scope.rsplit(":", 2)[0].endswith(f":{profile}-{size}-{doc['seed']}")
                and scope == f"{prefix}:{sample['sample']}"
            )
    return released or dated


def validate_pipeline(doc):
    """Reconcile stored SQL artifacts, timer boundaries, retries and aggregate results."""
    samples = doc["samples"]
    _sample_ids(samples)
    if any("app_reuse" in s for s in samples):
        for sample in samples:
            _check_app_reuse(sample)
    if any("binary_source" in s for s in samples):
        for sample in samples:
            _check_binary_source(sample)
    if any(
        "executable_board" in s or {"board_dispatch", "board_display"} & s["timings"].keys()
        for s in samples
    ):
        for sample in samples:
            validate_board(sample)
    revision = doc.get("pipeline_revision", 1)
    _require(_integer(revision, 1) and revision <= 3)
    for sample in samples:
        _require(sample.get("paired_input_reuse", False) is (revision >= 3))
    _require(
        doc["config"]["planning"] == "full"
        and doc["algorithm_version"]
        and _digest(doc["source_sha"])
        and doc["headline_sample"] == 0
        and doc["sample_order"] == ["cold", "warm_recovery", "warm"]
        and _integer(doc["setup_ms"], 1)
        and doc["elapsed_ms"] >= doc["setup_ms"] + sum(s["total_ms"] for s in samples)
        and len({s["pipeline_id"] for s in samples})
        == len({s["report"]["scope"] for s in samples})
        == 3
        and len({s["window"]["data_cut_utc"] for s in samples}) == 1
    )
    variant = doc["experiment"]
    overrides = variant["overrides"]
    _require(
        variant["base_policy_id"] == doc["policy_id"] and doc["policy_id"] in doc["policy_ids"].values()
    )
    key = next(k for k, v in doc["policy_ids"].items() if v == doc["policy_id"])
    _require(variant["revision_sha"] == content_sha256((doc["policy"][key], overrides)))
    _require(all(doc["config"][k] == v for k, v in overrides.items()))
    _require(variant["mode"] == ("RESEARCH_OVERRIDE" if overrides else "POLICY_DEFAULTS"))
    demo = doc["fleet"] in ("dated-demo_50", "dated-722-demo_50")
    cs722 = doc["fleet"] in ("dated-722_50", "dated-722-demo_50")
    dated = _check_scopes(doc, revision)
    decisions = {}
    for sample in samples:
        # Revision 1 measured goal and unit counts. Revision 2 additionally
        # verifies the signed frozen membership and records the pacing policy.
        if revision >= 2:
            frozen = sample["frozen"]
            signed = sample["receipts"][_SIGN]
            _require(
                _digest(frozen["goals_sha"])
                and frozen["units"] == signed["units"] > 0
                and frozen["goals"] == signed["goals"] > 0
                and _integer(doc["config"]["optimizer_seed"])
            )
            _check_acquisition(sample, doc["config"]["step_budget_seconds"])
        else:
            _require("frozen" not in sample)
        _validity(sample["validity"])
        source = sample["receipts"]["acquire_admit"]
        census = source["census"]
        counts = sample["fleet_counts"]
        _require(
            counts == doc["fleet_counts"]
            and census["lines"] == counts["aircraft"]
            and sum(census["dispositions"].values()) == counts["all_jobs"]
            and counts["all_jobs"] + census["duplicate_rows"]
            == census["rows"]
            == source["datasets"]["master_task_list"]["rows"]
            and counts["open_jobs"]
            == counts["all_jobs"] - census["dispositions"].get("VERIFIED_COMPLETE", 0)
            and not census["dispositions"].get("EXCLUDED")
            and not census["dispositions"].get("QUARANTINED")
            and not source["readiness_gaps"].get("SOURCE_ROW_INVALID")
            and source["snapshot_id"] == "SNP-" + source["snapshot_sha"]
            and source["source_run_id"] == sample["report"]["source_run_id"]
        )
        _check_steps(sample)
        _check_timing(sample)
        _check_inserts(sample)
        for purpose in PURPOSES:
            _check_plan(sample, purpose, doc["config"])
            plan = sample["receipts"]["schedule_" + purpose.lower()]
            if plan["search"]["repeatable"]:
                digest = plan["decision_digest"]
                _require(decisions.setdefault(purpose, digest) == digest)
        if demo:
            _require(source["datasets"]["etracs_active"]["rows"] == (405 if cs722 else 485))
        if dated:
            _check_dated(sample, samples[0]["receipts"]["acquire_admit"]["datasets"]["etracs_active"])
    for name, expected in (_headline(samples[0]) | _aggregate(samples)).items():
        _require(doc[name] == expected)


def pipeline_report(doc):
    """Summarize the recorded role processes. The JSON retains every table write and replay."""
    receipts = doc["samples"][0]["receipts"]
    signed = receipts[_SIGN]
    fleet = doc["fleet_counts"]
    lines = [
        "",
        "## Work and pricing",
        "",
        (
            f"The cold cut contains {fleet['all_jobs']:,} jobs, including {fleet['open_jobs']:,} open. "
            f"The published shift has {signed['units']:,} frozen units in {signed['goals']:,} goals."
        ),
        "",
        "| Plan | Scheduled | Conditional | Unplanned | Rates known | CS744 dates known | Unknown finishes |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for purpose in PURPOSES:
        plan = receipts["schedule_" + purpose.lower()]
        dispositions, obj = plan["dispositions"], plan["objective"]
        lines.append(
            f"| {purpose} | {dispositions.get('SCHEDULED', 0)} | {dispositions.get('CONDITIONAL', 0)} "
            f"| {obj['unplanned_open_jobs']} | {obj['rate_known']} | {obj['due_date_known']} "
            f"| {obj['finish_unknown']} |"
        )
    lines += [
        "",
        (
            "Unknown finishes leave costs unknown. The JSON records each plan's reasons for "
            "unplanned work and all four validation results per plan and sample."
        ),
        "",
        "## End-to-end timing",
        "",
        (
            "The stages above describe the cold sample. The SQL window ends at executable "
            "finalization. The 900-second display clock starts at the earlier of the first pull or cut "
            "and includes both plans, audit and the restricted manager's rendered fleet."
        ),
        "",
        "| Sample | Finalized in minutes | Display in seconds | Within 900 s | Ready by shift start |",
        "| --- | ---: | ---: | --- | --- |",
    ]
    for name, sample in zip(("Cold", "Warm with recovery", "Warm"), doc["samples"], strict=True):
        display = sample["engineering"]
        lines.append(
            f"| {name} | {sample['window']['minutes_used']} | {display['elapsed_seconds']} "
            f"| {display['within_target']} | {display['display_by_shift_start']} |"
        )
    if "app_reuse" in doc["samples"][0]:
        lines.append(
            "\nOne app worker per cut reused the original reconstruction after checking the sealed "
            "source again for each step. The other roles used separate credentials and processes."
        )
    if "binary_source" in doc["samples"][0]:
        lines.extend(
            [
                "",
                "The source experiment used checked binary JSON, one batch of lookahead for dense scalar rows and ordered manifest verification during eligible writes. Other roles used the ordinary transport.",
            ]
        )
    if "executable_board" in doc["samples"][0]:
        lines.extend(
            [
                "",
                "## Team lead before forecast",
                "",
                (
                    "A separate browser session for the PROD-01 lead uses the restricted SQL reader. "
                    "Timing starts at the earlier pull or cut and includes checking every assignment "
                    "for this team and shift. The manager measurement above includes both lead processes."
                ),
                "",
                "| Sample | Lead seconds | Dispatch worker ms | Lead browser worker ms | Checked | Dispatchable | Blocked | Named people |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for name, sample in zip(("Cold", "Warm with recovery", "Warm"), doc["samples"], strict=True):
            board = sample["executable_board"]
            counts, timings = board["counts"], sample["timings"]
            lines.append(
                f"| {name} | {board['engineering']['elapsed_seconds']} | {timings['board_dispatch']['wall_ms']} "
                f"| {timings['board_display']['wall_ms']} | {board['checked']} | {counts['dispatchable']} "
                f"| {counts['blocked']} | {board['named_people']} |"
            )
    lines.extend(
        [
            "",
            (
                "The recovery sample interrupted the signer after durable acceptance, resumed the "
                "publication and replayed the same request. The replay left the evidence unchanged. "
                "Replay time follows the observed display."
            ),
            "",
            "## Pipeline steps",
            "",
            (
                "Process wall time includes startup and any interrupted attempt. The step duration "
                "stored in SQL covers the completed attempt. Values are in milliseconds."
            ),
            "",
            "| Step | Median step | Max step | Median wall | Max wall |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for item in doc["samples"][0]["report"]["steps"]:
        name = item["name"]
        server, wall = doc["step_ms"][name], doc["step_wall_ms"][name]
        lines.append(
            f"| {name} | {server['median']} | {server['max']} | {wall['median']} | {wall['max']} |"
        )
    lines.extend(
        [
            "",
            "## Peak process memory",
            "",
            "| Role | Median MiB | Max MiB |",
            "| --- | ---: | ---: |",
        ]
    )
    for role, stats in doc["role_peak_rss_mb"].items():
        lines.append(f"| {role} | {stats['median']} | {stats['max']} |")
    lines.extend(
        [
            "",
            "## Bulk paths",
            "",
            "The adjacent JSON records each table's row count, batches, seconds and throughput.",
            "",
            "| Step | Cold rows | Batches | Cold seconds | Median seconds | Max seconds |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for step in ("acquire_admit", "sign_accept_executable", "sign_accept_forecast"):
        rows = [r for r in doc["table_inserts"] if r["step"] == step]
        cold = [r for r in rows if r["sample"] == 0]
        count = sum(r["rows"] for r in cold)
        batches = sum(r["batches"] for r in cold)
        times = [sum(Decimal(r["seconds"]) for r in rows if r["sample"] == i) for i in range(3)]
        lines.append(
            f"| {step} | {count} | {batches} | {times[0]:.3f} | {sorted(times)[1]:.3f} | {max(times):.3f} |"
        )
    if any("ACQUISITION_CLOCK_MISMATCH" in s["window"]["flags"] for s in doc["samples"]):
        lines += [
            "",
            (
                "The SQL server clock and the simulated cut use separate dates. "
                "ACQUISITION_CLOCK_MISMATCH leaves SQL-start overhead unknown. "
                "The fixture cut, first pull, finalization and display use one monotonic timeline."
            ),
        ]
    if "clock_basis" in doc["samples"][0]:
        lines += [
            "",
            "## Source acquisition",
            "",
            "The cut clock brackets the SQL claim in microseconds. Each acquisition stage below is in milliseconds.",
            "",
            "| Sample | Earliest claim after cut (µs) | Latest claim after cut (µs) |",
            "| --- | ---: | ---: |",
        ]
        for sample in doc["samples"]:
            clock = sample["clock_basis"]
            name = doc["sample_order"][sample["sample"]].replace("_", " ")
            lines.append(
                f"| {name} | {clock['cut_to_claim_lower_us']} | {clock['cut_to_claim_upper_us']} |"
            )
        lines += ["", "| Stage | Median ms | Max ms |", "| --- | ---: | ---: |"]
        for stage in sorted(doc["samples"][0]["acquisition_stages_ms"]):
            stats = _distribution(s["acquisition_stages_ms"][stage] for s in doc["samples"])
            lines.append(f"| {stage} | {stats['median']} | {stats['max']} |")
    if doc["performance_defects"]:
        lines += ["", "## Timing and search flags", ""]
        for item in doc["performance_defects"]:
            name = doc["sample_order"][item["sample"]].replace("_", " ")
            lines.append(f"- The {name} sample recorded {', '.join(item['flags'])}.")
    return lines
