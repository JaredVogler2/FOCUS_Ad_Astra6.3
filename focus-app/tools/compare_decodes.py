"""Measure decoder reuse offline. No schedule selection or publication authority."""

import argparse
import os
import sys
from contextlib import nullcontext
from pathlib import Path
from statistics import median_high, median_low
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.data.scale_fixture import SEED
from focus.engine.benchmark import _schedule
from focus.engine.max.optimizer import decode_trial, neighborhoods, repair
from focus.simulation.benchmark import _child, load_production_cut
from focus.simulation.benchmark_receipts import PURPOSES, fleet_counts, peak_rss_mb, provenance
from focus.simulation.release_window import verify_dated_plans
from focus.simulation.released_fleet import TARGETS
from focus.simulation.scheduler_benchmark import load_cut

_HASH_SEEDS = (1, 2136, 17)


def _scope(request):
    if not request["reuse"]:
        return nullcontext()
    strategy = request.get("trial", "combined")
    if strategy == "combined":
        return decode_trial.enabled()
    if strategy == "readiness":
        return decode_trial.readiness_only()
    raise ValueError("UNKNOWN_DECODE_TRIAL")


def _run(request):
    target = request["released_jobs"]
    stages = {}
    with TemporaryDirectory() as root:
        if target is None:
            snap = load_cut(Path(root), 50, timings=stages)
        else:
            snap = load_production_cut(Path(root), 50, SEED, timings=stages, released_jobs=target)
    counts = fleet_counts(snap)
    moves = request["max_moves"]
    repairs = request["max_repairs"]
    if moves is None:
        moves = neighborhoods.max_moves(snap.policy)
    if repairs is None:
        repairs = repair.max_repairs(snap.policy)
    plans = {}
    with _scope(request) as trial:
        for purpose in PURPOSES:
            plans[purpose] = _schedule(
                snap,
                purpose,
                False,
                moves,
                SEED,
                template=target is None,
                max_repairs=repairs,
                budget_seconds=request["budget_seconds"],
                audit_trace=True,
            )
    if target is not None:
        verify_dated_plans(plans, counts)
    # Exclude the fresh source run ID. Bind to the cut content and both policies.
    evidence = {
        "snapshot_sha": snap.content_sha,
        "cutoff": snap.cutoff,
        "policy_sha": snap.policy.semantic_sha,
        "grading_sha": snap.grading_policy.semantic_sha,
        "fleet_counts": counts,
        "max_moves": moves,
        "max_repairs": repairs,
        "purposes": {},
    }
    for purpose, p in plans.items():
        if not (
            p["valid"]
            and p["inventory_complete"]
            and p["coverage_nonzero"]
            and not p["violations"]
            and not p["required_skips"]
            and p["repeatable"]
            and p["stop_reason"] in ("MOVE_LIMIT", "NO_IMPROVING_MOVE")
        ):
            raise ValueError("INCOMPLETE_OR_UNVERIFIED_PLAN")
        evidence["purposes"][purpose] = {
            key: p[key]
            for key in (
                "version",
                "validator_version",
                "budget_seconds",
                "moves",
                "accepted_moves",
                "validated",
                "validator_rejections",
                "stop_reason",
                "decision_digest",
                "trace_sha",
                "objective",
                "cost_summary",
                "checks",
                "disposition_counts",
                "violations",
                "required_skips",
                "assignments",
                "valid",
                "inventory_complete",
                "coverage_nonzero",
            )
        }
        evidence["purposes"][purpose]["deliveries_sha"] = content_sha256(p["deliveries"])
    reuse = trial.receipt() if trial else None
    if reuse and (
        reuse["builds"] != len(PURPOSES)
        or reuse["reuses"] < len(PURPOSES)
        or reuse["non_fixture"]
        or reuse.get("over_budget", 0)
    ):
        raise ValueError("TRIAL_NOT_EXERCISED")
    return {
        "evidence": evidence,
        "elapsed_ns": {name: p["elapsed_ns"] for name, p in plans.items()},
        "acquisition_ms": stages,
        "peak_rss_mb": peak_rss_mb(),
        "reuse": reuse,
    }


def _isolated(request, seed, limit):
    with TemporaryDirectory() as tmp:
        code, output = _child(
            request,
            Path(tmp),
            limit,
            lambda peak: None,
            module="tools.compare_decodes",
            env={
                "HOME": tmp,
                "PATH": os.defpath,
                "LANG": "C.UTF-8",
                "PYTHONHASHSEED": str(seed),
                "FOCUS_COMPARISON_CHILD": "1",
            },
        )
    if code:
        raise ValueError("WORKER_FAILED")
    result = strict_loads(output)
    if "error" in result:
        raise ValueError(result["error"])
    return result


def _stats(samples, purpose):
    # Three control runs precede all comparisons. Use their entire range as
    # the predeclared noise floor, even when that makes a result inconclusive.
    control, trial, noise = [], [], []
    for row in samples:
        value = row["elapsed_ns"][purpose]
        if row["pair"] == 0:
            noise.append(value)
        elif row["reuse"] is None:
            control.append(value)
        else:
            trial.append(value)
    if len(noise) != 3 or len(control) != len(trial) or len(control) < 5:
        raise ValueError("INCOMPLETE_PAIRS")
    wins = sum(b < a for a, b in zip(control, trial, strict=True))
    spread = max(noise) - min(noise)
    # Keep half-nanoseconds in the decision for even pair counts. Report whole ns.
    base = median_low(control) + median_high(control)
    reuse = median_low(trial) + median_high(trial)
    return {
        "control_median_ns": base // 2,
        "reuse_median_ns": reuse // 2,
        "control_range_ns": spread,
        "pairs_won": wins,
        "faster_beyond_noise": base - reuse > 2 * spread and 2 * wins > len(control),
    }


def compare(request, pairs, limit, *, records=None):
    report = {
        **provenance(),
        "synthetic": True,
        "scope": "FIXTURE_DECODE_ONLY",
        "seed": SEED,
        "request": request,
        "pairs": pairs,
        "worker_limit_seconds": limit,
        "samples": [],
        "complete": False,
        "recommendation": "RETAIN_INCUMBENT",
    }
    if records is not None:
        from tools.trial_records import PairRecords

        records = PairRecords(records, report)
    for i in range(pairs + 1):
        order = (False, False, False) if not i else (i % 2 == 0, i % 2 != 0)
        saved = records.read(i) if records is not None else None
        group = []
        if saved is not None and len(saved) != len(order):
            raise ValueError("INCOMPLETE_GROUP")
        for j, reuse in enumerate(order):
            seed = _HASH_SEEDS[(i if i else j) % len(_HASH_SEEDS)]
            entry = {"pair": i, "hash_seed": seed, "requested_reuse": reuse}
            report["samples"].append(entry)
            try:
                if saved is None:
                    started = perf_counter_ns()
                    result = _isolated(dict(request, reuse=reuse), seed, limit)
                    entry["worker_ns"] = perf_counter_ns() - started
                    group.append({**entry, "result": dict(result)})
                else:
                    cached = saved[j]
                    if any(cached[k] != v for k, v in entry.items()):
                        raise ValueError("REPLAY_MISMATCH")
                    entry["worker_ns"] = cached["worker_ns"]
                    result = dict(cached["result"])
                evidence = result.pop("evidence")
                entry.update(result)
                if (result["reuse"] is not None) != reuse:
                    raise ValueError("TRIAL_ARM_MISMATCH")
                if evidence != report.setdefault("evidence", evidence):
                    entry["divergent_evidence"] = evidence
                    raise ValueError("REPLAY_MISMATCH")
            except (ValueError, OSError) as exc:
                from focus.simulation.benchmark_failures import error_code

                entry["failure"] = error_code(exc)
                return report
        if saved is None and records is not None:
            records.write(i, group)
    report["statistics"] = {p: _stats(report["samples"], p) for p in PURPOSES}
    report["worker_statistics"] = _stats(
        [dict(row, elapsed_ns={"wall": row["worker_ns"]}) for row in report["samples"]], "wall"
    )
    report["complete"] = True
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    case = parser.add_mutually_exclusive_group(required=True)
    case.add_argument("--template", action="store_true", help="50 aircraft, 700 jobs for diagnostics")
    case.add_argument("--released-jobs", type=int, choices=TARGETS)
    parser.add_argument("--pairs", type=int, default=5)
    parser.add_argument("--trial", choices=("combined", "readiness"), default="combined")
    parser.add_argument("--records", type=Path, help="Private directory for complete matched groups")
    parser.add_argument("--max-moves", type=int)
    parser.add_argument("--max-repairs", type=int)
    parser.add_argument("--budget-seconds", type=int)
    parser.add_argument("--runtime-limit", type=int, required=True, help="seconds per fresh process")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    settings = load_settings()
    if (
        args.pairs < 5
        or args.runtime_limit < 1
        or settings.mode != "fixture"
        or (settings.role_configured and settings.role != "app")
        or any(v is not None and v < 0 for v in (args.max_moves, args.max_repairs))
        or (args.budget_seconds is not None and args.budget_seconds < 1)
    ):
        parser.error("Require fixture mode, at least five pairs and valid work limits")
    request = {
        k: vars(args)[k]
        for k in ("released_jobs", "max_moves", "max_repairs", "budget_seconds", "trial")
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.exists():
        parser.error("Use a new output file. Preserve every earlier attempt.")
    report = compare(request, args.pairs, args.runtime_limit, records=args.records)
    with args.out.open("xb") as output:
        output.write(canonical_bytes(report))
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    if os.environ.get("FOCUS_COMPARISON_CHILD") != "1":
        sys.exit(main())
    try:
        sample = _run(strict_loads(sys.stdin.buffer.read()))
    except ValueError as error:
        from focus.simulation.benchmark_failures import error_code

        sample = {"error": error_code(error)}
    sys.stdout.buffer.write(canonical_bytes(sample))
