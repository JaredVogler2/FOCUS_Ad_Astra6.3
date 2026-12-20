"""Offline synthetic receipt reader. No database connection or pipeline hooks."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns

from focus.codec import content_sha256, strict_loads
from focus.simulation import benchmark_pipeline as checks
from focus.simulation.benchmark_receipts import PURPOSES, validate_receipt

from ..double_sql import audit as single

VERSION = 1
US = timedelta(microseconds=1)
HERE = Path(__file__).resolve().parent


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def instant(value):
    date = datetime.fromisoformat(value)
    require(date.utcoffset() == timedelta(0), "UTC required")
    return date


def sweep(spans, stop):
    """Clip to [0, stop). Concurrent workers occupy wall time only once."""
    require(type(stop) is int and stop >= 0, "observation")
    events, included = Counter(), []
    for key, begin, end in spans:
        require(type(begin) is type(end) is int and 0 <= begin <= end, "worker bounds")
        end = min(stop, end)
        if end <= begin:
            continue
        included.append({"name": key, "start_us": begin, "end_us": end})
        events[begin] += 1
        events[end] -= 1
    active = last = covered = overlap = workers = 0
    for t, change in sorted(events.items()):
        duration = t - last
        covered += duration if active else 0
        overlap += duration if active > 1 else 0
        workers += active * duration
        active += change
        last = t
    return {
        "covered_us": covered,
        "uncovered_us": stop - covered,
        "overlap_us": overlap,
        "worker_us": workers,
        "spans": sorted(included, key=lambda item: item["start_us"]),
    }


def _input_profile(doc, s):
    # A reproducible generator profile is weaker than a digest of all input rows.
    # Never substitute a run-scoped snapshot id for cross-run content equality.
    source = s["receipts"]["acquire_admit"]
    return content_sha256(
        {
            "seed": doc.get("seed", single.SEED),
            "fleet": doc.get("fleet", doc.get("release")),
            "cut": source["cutoff"],
            "census": source["census"],
            "datasets": source["datasets"],
            "gaps": source["readiness_gaps"],
            "counts": s["fleet_counts"],
        }
    )


def _durations(s, offset):
    for name, row in s["timings"].items():
        end, duration = row["cumulative_ms"], row["wall_ms"]
        require(all(type(n) is int and n > 0 for n in (end, duration)), "worker timing")
        attempt = 2 if s["recovered"] and name == "sign_accept_executable" else 1
        key = f"{row['role']}/{name}/{attempt}"
        yield key, offset + (end - duration) * 1000, offset + end * 1000


def _endpoint(s, lead, cut, start, shift, spans):
    board, name, table = (
        ("executable_board", "board_display", "ranked-actions")
        if lead
        else ("display", "display", "fleet")
    )
    data = s[board]
    when = instant(data["observed_utc"])
    observed = (when - cut) // US
    elapsed = (when - start) // US
    timing = s["timings"][name]
    # Worker cumulative and wall clocks were independently truncated to milliseconds.
    require(
        0 <= observed
        and (timing["cumulative_ms"] - timing["wall_ms"] - 1) * 1000
        <= observed
        < (timing["cumulative_ms"] + 1) * 1000,
        "display outside worker",
    )
    nav = data.get("navigation")
    if nav is not None:
        path = "/api/v1/team-lead" if lead else "/api/v1/fleet"
        require(
            nav["table"] == table
            and nav["rows"] == min(50, data["checked" if lead else "rows"])
            and type(nav["visible_us"]) is int
            and 0 < nav["visible_us"] <= timing["wall_ms"] * 1000
            and nav["body_bytes"] > 0
            and nav["reader_connections"] > 0
            and len(nav["calls"]) == nav["requests"]
            and {"/api/v1/context", path} <= {url for url, ms in nav["calls"] if ms > 0},
            "navigation evidence",
        )
    return dict(
        elapsed_us=elapsed,
        observed_utc=data["observed_utc"],
        navigation_us=nav["visible_us"] if nav else None,
        within_900s=elapsed <= 900_000_000,
        by_shift=when <= shift,
        **sweep(spans, elapsed),
    )


def _sample(doc, s, cache):
    receipts, report = s["receipts"], s["report"]
    source = receipts["acquire_admit"]
    require(
        s["clock_basis"]["timeline"] == "SYNTHETIC_CUT_PLUS_MONOTONIC_ELAPSED"
        and s["clock_basis"]["step_timestamps"] == "SQL_SERVER_UTC",
        "unsupported clock",
    )
    cut = instant(s["window"]["data_cut_utc"])
    shift = instant(s["window"]["target_shift_start_utc"])
    start = min(cut, instant(source["first_pull_utc"]))
    for field in ("first_pull_utc", "earlier_pull_or_cut_utc"):
        require(
            instant(report["engineering"][field]) == instant(s["engineering"][field]),
            "pipeline and browser clocks differ",
        )
    checks._check_timing(s)
    checks.validate_board(s)
    require(
        report["state"] == "completed" and report["source_run_id"] == source["source_run_id"],
        "incomplete source",
    )
    decisions = {}
    for purpose in PURPOSES:
        suffix = purpose.lower()
        solve, signed, projection = (
            receipts[prefix + suffix] for prefix in ("schedule_", "sign_accept_", "project_")
        )
        require(
            solve["source_run_id"] == source["source_run_id"]
            and solve["snapshot_id"] == source["snapshot_id"]
            and report[suffix + "_plan_id"] == signed["plan_id"] == projection["plan_id"]
            and signed["manifest_sha"] == projection["manifest_sha"] == projection["rehashed_sha"]
            and signed["current"] is True
            and projection["verified"] is True
            and report["projection_status"][purpose] == "READ_MODEL_VERIFIED",
            "unverified publication",
        )
        decisions[purpose] = {
            k: solve[k]
            for k in ("decision_digest", "objective", "dispositions", "assignments", "duties")
        }
    spans = list(_durations(s, (cut - start) // US))
    require(
        instant(s["display"]["observed_utc"]) >= instant(s["executable_board"]["observed_utc"]),
        "reversed display sequence",
    )
    return dict(
        cache=cache,
        nested_cpu_us=None,
        source_rows_sha=None,
        search={p: receipts["schedule_" + p.lower()]["search"] for p in PURPOSES},
        fleet_counts=s["fleet_counts"],
        worker_spans_us=spans,
        projection_state=report["projection_status"],
        recovered=s["recovered"],
        sample=s["sample"],
        first_pull_utc=source["first_pull_utc"],
        start_utc=start.isoformat(),
        cutoff_utc=cut.isoformat(),
        shift_utc=shift.isoformat(),
        warnings=s["window"]["flags"],
        operational_window=s["window"]["within_budget"],
        input_profile_sha=_input_profile(doc, s),
        snapshot_sha=source["snapshot_sha"],
        decision_sha=content_sha256(decisions),
        decision_digest=s["decision_digest"],
        peak_rss_mb=s["peak_rss_mb"],
        stage_ms=s["stages_ms"],
        acquisition_ms=s["acquisition_stages_ms"],
        replay=s["same_key_replay"],
        total_ms=s["total_ms"],
        default_control=False,
        **{key: _endpoint(s, key == "lead", cut, start, shift, spans) for key in ("lead", "manager")},
    )


def _adapt(doc):
    if "samples" in doc:
        require("sample" not in doc and doc["suite"] == "pipeline", "ambiguous adapter")
        validate_receipt(doc)
        return [_sample(doc, s, c) for s, c in zip(doc["samples"], doc["sample_order"], strict=True)]
    profile = "stage" if "display_sha" in doc else "double"
    if profile == "stage":
        require(
            content_sha256(doc["display_sha"])
            == "d7d94b55e0f48de17ea14cf8da62f636d08ae6b7631e238f1d0798b6e6dd50bd",
            "unrecognized visible-row observer",
        )
    ref = "collection_next/denser.json" if profile == "stage" else "double_sql/reference.json"
    single.audit(doc, profile=profile, reference=strict_loads((HERE.parent / ref).read_bytes()))
    return [_sample(doc, doc["sample"], "isolated")]


def inspect_bytes(raw, *, pair, arm, attempt):
    begin = perf_counter_ns()
    result = {
        "observer": VERSION,
        "observer_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
        "receipt_sha": sha256(raw).hexdigest(),
        "pair_id": pair,
        "arm": arm,
        "attempt": attempt,
        "status": "unverified",
        "samples": [],
        "producer": "seeded SQL replica",
        "live_verified": False,
    }
    try:
        doc = strict_loads(raw)
        require(
            isinstance(doc, dict)
            and doc["synthetic"] is True
            and type(attempt) is int
            and attempt > 0
            and arm in ("control", "candidate")
            and isinstance(pair, str)
            and pair.strip(),
            "identity",
        )
        require(
            re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", doc["commit"])
            and type(doc["dirty"]) is bool
            and type(doc["hardware"]["vcpu"]) is int
            and type(doc["hardware"]["ram_gb"]) is int
            and re.fullmatch(r"[a-f0-9]{64}", doc["hardware"]["packages_sha"])
            and doc["hardware"]["vcpu"] > 0
            and doc["hardware"]["ram_gb"] > 0,
            "provenance",
        )
        result.update(
            revision=doc["commit"],
            dirty=doc["dirty"],
            hardware=doc["hardware"],
            options=doc["config"],
            seed=doc.get("seed", single.SEED),
            incumbent=None,
            source_sha=doc["source_sha"],
            trial=doc.get("trial"),
            policy_ids=doc.get("policy_ids"),
            setup_ns=doc["setup_ns"]
            if "setup_ns" in doc
            else doc.get("setup_ms", 0) * 1_000_000
            if "setup_ms" in doc
            else None,
        )
        if doc.get("kind") == "benchmark_failure" and doc["passed"] is False:
            require(type(doc["elapsed_ms"]) is int and doc["elapsed_ms"] >= 0, "failure clock")
            result.update(
                producer="file fixture" if doc["suite"] != "pipeline" else "seeded SQL replica",
                status="failed",
                stage=doc["stage"],
                reason=doc["reason"],
                elapsed_lower_bound_us=doc["elapsed_ms"] * 1000,
                last_committed_state=doc["progress"].get("last_committed_state"),
            )
        else:
            samples = _adapt(doc)
            result.update(status="synthetic", samples=samples)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError) as error:
        result["reason"] = type(error).__name__ + ": " + str(error)[:120]
    result["offline_import_ns"] = perf_counter_ns() - begin
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--pair", required=True)
    parser.add_argument("--arm", choices=["control", "candidate"], default="control")
    parser.add_argument("--attempt", type=int, default=1)
    args = parser.parse_args()
    report = inspect_bytes(
        args.receipt.read_bytes(), pair=args.pair, arm=args.arm, attempt=args.attempt
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    raise SystemExit(int(report["status"] != "synthetic"))
