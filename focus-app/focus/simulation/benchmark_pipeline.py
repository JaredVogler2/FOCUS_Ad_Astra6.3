"""Stage 30, SQL-backed cold run and two repeats with a separate timing target for display."""

from __future__ import annotations

import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from statistics import median

from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.engine.max.optimizer import neighborhoods, repair
from focus.engine.max.optimizer.orchestrator import VERSION
from focus.native import resolve_engine
from focus.orchestration import PLAN_STEPS
from focus.policy import load_policy_set
from focus.simulation.benchmark_failures import config
from focus.simulation.benchmark_receipts import PURPOSES, experiment, provenance

_SIGN = "sign_accept_executable"
_RSS_LIMITS = {"scheduler": 8192, "stager": 4096, "signer": 1024, "web": 1024}
_ENV = ("SQLCMD", "FOCUS_CONTRACT_SQL", "FOCUS_VERIFY_PASSWORD", "FOCUS_VERIFY_DB", "FOCUS_VERIFY_PORT")


def _require(ok):
    if not ok:
        raise ValueError("BENCHMARK_INVALID")


def _measure(args, size, policy):
    args.progress(stage="prepare_replica")
    request = {
        "size": size,
        "progress": str(args.progress.path),
        "policy": policy,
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
            **{k: os.environ[k] for k in _ENV if k in os.environ},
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
    if settings["max_repairs"] != repair.max_repairs(planning) or settings[
        "max_moves"
    ] > neighborhoods.max_moves(planning):
        raise ValueError("INVALID_SEARCH_BOUND")
    active = (planning, policies.grading)
    policy = {p.policy_key: p.semantic_sha for p in active}
    base = {
        **provenance(),
        "schema_version": 1,
        "synthetic": True,
        "suite": "pipeline",
        "fleet": f"production_{size}",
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
    samples = result["samples"]
    validate_samples(samples)
    return {
        **base,
        "setup_ms": result["setup_ms"],
        "elapsed_ms": result["elapsed_ms"],
        "samples": samples,
        **_headline(samples[0]),
        **_aggregate(samples),
    }


def validate_samples(samples):
    _require(len(samples) == 3)
    for i, sample in enumerate(samples):
        _require(sample["sample"] == i and sample["synthetic"] is True)
        _require(sample["recovered"] is (i == 1))
        _require(sample["report"]["state"] == "completed")
        _require(
            sample["window"]["plan_and_dashboard_ready_utc"]
            == sample["receipts"][_SIGN]["finalized_at_utc"]
        )
        _require({r["name"] for r in sample["report"]["steps"]} == {spec.name for spec in PLAN_STEPS})


def validate_pipeline(doc):
    samples = doc["samples"]
    validate_samples(samples)
    for name, expected in (_headline(samples[0]) | _aggregate(samples)).items():
        _require(doc[name] == expected)
