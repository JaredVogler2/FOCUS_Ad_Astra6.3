"""Synthetic template benchmark. Each size runs in a fresh interpreter with an isolated store."""

from __future__ import annotations

import os
import platform
import re
import subprocess
import sys
from collections import Counter
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import perf_counter_ns

from focus.codec import canonical_bytes, strict_loads
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.scale_fixture import SEED
from focus.economics.model_rates import ESTIMATE
from focus.engine.model import EngineContext
from focus.simulation.scheduler_benchmark import assert_template_plan, load_cut
from focus.validation.plan import REQUIRED_CHECKS

_ROOT = Path(__file__).resolve().parents[2]
_PURPOSES = ("EXECUTABLE", "FORECAST")
_TEMPLATE_SIZES = {5, 50, 51, 100, 150, 300}


def _ms(started):
    return (perf_counter_ns() - started) // 1_000_000


def _revision():
    """Include a source fingerprint when benchmarking a dirty development checkout."""

    def git(*args):
        return subprocess.check_output(
            ["git", *args], cwd=_ROOT, stderr=subprocess.DEVNULL, timeout=10
        ).strip()

    try:
        commit = git("rev-parse", "HEAD").decode("ascii")
        dirty = bool(git("status", "--porcelain"))
    except (subprocess.SubprocessError, OSError):
        commit = dirty = None
    digest = sha256()
    for p in sorted((_ROOT / "focus").rglob("*.py")):
        digest.update(
            p.relative_to(_ROOT).as_posix().encode() + b"\0" + sha256(p.read_bytes()).digest()
        )
    return {"commit": commit, "dirty": dirty, "source_sha": digest.hexdigest()}


def _read(path):
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _hardware():
    # A GitLab runner may see the host's full /proc from a restricted container.
    model = next(
        (
            r.partition(":")[2].strip()
            for r in _read("/proc/cpuinfo").splitlines()
            if r.startswith("model name")
        ),
        platform.machine(),
    )
    vcpu = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()
    quota = _read("/sys/fs/cgroup/cpu.max").split()
    if len(quota) == 2 and quota[0].isdigit() and int(quota[1]) > 0:
        capacity = (int(quota[0]) + int(quota[1]) - 1) // int(quota[1])
        vcpu = min(vcpu or capacity, capacity)
    memory = next(
        (
            int(r.split()[1]) * 1024
            for r in _read("/proc/meminfo").splitlines()
            if r.startswith("MemTotal:")
        ),
        None,
    )
    limit = _read("/sys/fs/cgroup/memory.max")
    if limit.isdigit():
        memory = min(memory or int(limit), int(limit))
    lock = (_ROOT / "requirements.lock").read_bytes()
    packages = {}
    for name in [r.partition("==")[0] for r in lock.decode().splitlines() if "==" in r] + ["ortools"]:
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    return {
        "cpu_model": model,
        "vcpu": vcpu,
        "ram_bytes": memory,
        "os": platform.platform(),
        "python": platform.python_version(),
        "packages_sha": sha256(lock).hexdigest(),
        "packages": packages,
    }


def _peak_rss_kib():
    # Linux reports KiB. macOS reports bytes.
    import resource

    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return (rss + 1023) // 1024 if sys.platform == "darwin" else rss


def _schedule(
    snapshot,
    purpose,
    solver,
    max_moves,
    seed,
    *,
    template=True,
    budget_seconds=None,
    max_repairs=None,
    audit_trace=False,
):
    from focus.engine.max.optimizer.orchestrator import solve

    started = perf_counter_ns()
    ctx = EngineContext.build(snapshot, snapshot.policy, purpose)
    context_ms = _ms(started)
    run, plan, check = solve(
        ctx,
        solver_enabled=solver,
        max_moves=max_moves,
        seed=seed,
        budget_seconds=budget_seconds,
        max_repairs=max_repairs,
    )
    elapsed_ns = perf_counter_ns() - started
    trace = {}
    if audit_trace:
        # Outside the solve clock. Recompute from the actual FINAL candidate.
        from focus.engine.projections import decision_digest

        if decision_digest(plan) != plan.receipt["decision_digest"]:
            raise ValueError("BENCHMARK_DECISION_MISMATCH")
        trace = {
            "elapsed_ns": elapsed_ns,
            "cost_summary": run.best.summary,
            "trace_sha": sha256(
                canonical_bytes(
                    (
                        plan.objective_key,
                        plan.receipt["accepted_moves"],
                        [(s.name, s.candidates, s.accepted, s.note) for s in run.stages],
                        [
                            (r["path"], r["violations"], r["required_skips"])
                            for r in run.validator_rejections
                        ],
                    )
                )
            ).hexdigest(),
        }
    if template:
        assert_template_plan(snapshot, plan)
    elif (
        plan.snapshot_id != snapshot.id
        or plan.purpose != purpose
        or len(plan.dispositions) != len(snapshot.census.by_id)
        or {d["job"] for d in plan.dispositions} != snapshot.census.by_id.keys()
        or len(plan.aircraft_outcomes) != len(snapshot.census.lines)
        or {a["line"] for a in plan.aircraft_outcomes} != set(snapshot.census.lines)
    ):
        raise ValueError("BENCHMARK_INVENTORY_MISMATCH")
    covered = all(
        k in check.coverage
        and check.coverage[k].required
        and (
            (check.coverage[k].status == "CHECKED" and check.check_counts[k] > 0)
            or (
                k == "E_COMMITMENT"
                and not snapshot.sections["incumbent"].get(purpose)
                and check.coverage[k].status == "VACUOUS"
                and check.check_counts[k] == 0
                and check.coverage[k].reason
            )
        )
        for k in REQUIRED_CHECKS
    )
    if check.kind != "FINAL" or check.candidate_id != plan.id or check.plan_sha != plan.sha:
        raise ValueError("BENCHMARK_VALIDATION_MISMATCH")
    receipt = plan.receipt
    per_line = []
    for row in plan.aircraft_outcomes:
        cost, completion = row["cost"], row["completion"]
        rate = snapshot.sections["economics"][row["line"]]
        per_line.append(
            {
                "line": row["line"],
                "customer": rate.customer_code,
                "operator": rate.operator_name,
                "minor_model": rate.minor_model,
                "authority": rate.authority,
                "model_estimate": ESTIMATE in rate.reasons,
                "daily_rate_cents": rate.daily_rate_cents,
                "cs744_unload": rate.cs744_unload,
                "due_minute": rate.due_minute,
                "finish_minute": completion.finish_minute,
                "state": completion.state,
                "first_unplaced": completion.first_unplaced,
                "delay_minutes": cost.delay_minutes,
                "penalty_cents": cost.penalty_cents,
                "reason": cost.reason,
            }
        )
    roster = {p.key for p in snapshot.sections["workforce"].people.values()}
    support = {p.key for p in snapshot.sections["pools"].support.people}
    assigned = {role.person for a in plan.assignments for role in a.crew}
    if assigned - roster - support:
        raise ValueError("BENCHMARK_UNKNOWN_CREW")
    return {
        "candidate_id": plan.id,
        "validation_id": check.id,
        "validator_version": check.validator_version,
        "global_optimality_proven": plan.global_optimality_proven,
        **trace,
        "elapsed_ms": elapsed_ns // 1_000_000,
        "context_ms": context_ms,
        "assembly_ms": run.assembly_ms,
        "final_validation_ms": run.final_ms,
        **{
            key: receipt[key]
            for key in (
                "algorithm",
                "version",
                "proof",
                "engine",
                "solver",
                "budget_seconds",
                "first_pass_budget_share",
                "first_pass_ms",
                "search_ms",
                "search_share",
                "stages",
                "moves",
                "validated",
                "stop_reason",
                "repeatable",
                "decision_digest",
                "objective",
                "warnings",
                "disposition_counts",
                "deferred_by_reason",
                "baseline_comparison",
            )
        },
        "accepted_moves": len(receipt["accepted_moves"]),
        "validator_rejections": len(receipt["validator_rejections"]),
        "assignments": len(plan.assignments),
        "dispositions": len(plan.dispositions),
        "named_crew": len(assigned & roster),
        "virtual_crew": len(assigned & support),
        "duties": dict(Counter(d.kind for d in plan.duties)),
        "phases_assigned": dict(Counter(p.kind for p in {a.phase for a in plan.assignments})),
        "completion_states": dict(Counter(o["completion"].state for o in plan.aircraft_outcomes)),
        "deliveries": per_line,
        "inventory_complete": True,  # Reconciled by identity above for either fleet shape.
        "valid": check.valid,
        "violations": len(check.violations),
        "required_skips": check.required_skips,
        "violation_codes": dict(Counter(v.code for v in check.violations)),
        "coverage_nonzero": covered,
        "checks": dict(check.check_counts),
        "coverage": dict(check.coverage),
    }


def run_size(size: int, *, solver=False, max_moves=0, seed=SEED) -> dict:
    """Measure setup, acquisition, recovery and both FINAL-validated plans. No publication."""
    from focus.engine.max.optimizer.repair import max_repairs

    origin = _revision()
    hardware = _hardware()
    started = perf_counter_ns()
    timings = {}
    with TemporaryDirectory() as root:
        snapshot = load_cut(Path(root), size, seed, timings=timings)
    acquire_ms = _ms(started)
    purposes = {p: _schedule(snapshot, p, solver, max_moves, seed) for p in _PURPOSES}
    elapsed = _ms(started)
    sections = snapshot.sections
    rss = _peak_rss_kib()
    passed = bool(
        origin["commit"]
        and rss
        and all(
            p["valid"] and p["coverage_nonzero"] and not p["violations"] and not p["required_skips"]
            for p in purposes.values()
        )
    )
    return {
        "schema_version": 1,
        "synthetic": True,
        "suite": "template",
        "fleet": f"scale_{size}",
        **origin,
        "hardware": hardware,
        "seed": seed,
        "config": {
            "purposes": _PURPOSES,
            "planning": "full",
            "solver": "on" if solver else "off",
            "max_moves": max_moves,
            "max_repairs": max_repairs(snapshot.policy),
            "budget_seconds": {k: p["budget_seconds"] for k, p in purposes.items()},
            "engine_requested": "python",
        },
        "policy_id": snapshot.policy_id,
        "policy": {snapshot.policy.policy_key: snapshot.policy.semantic_sha},
        "source_run_id": snapshot.source_run_id,
        "snapshot_id": snapshot.id,
        "cutoff": snapshot.cutoff,
        "aircraft": len(snapshot.census.lines),
        "jobs": len(snapshot.census.jobs),
        "open_jobs": sum(v != "VERIFIED_COMPLETE" for v in snapshot.dispositions.values()),
        "phases": len(sections["phases"]),
        "edges": len(sections["graph"].edges),
        "people": len(sections["workforce"].people),
        "virtual_people": len(sections["pools"].support.people),
        "admission": dict(snapshot.counts),
        "readiness_gaps": dict(snapshot.gaps_summary),
        "acquire_ms": acquire_ms,
        "acquisition_stages_ms": timings,
        "elapsed_ms": elapsed,
        "peak_rss_kib": rss,
        "purposes": purposes,
        "passed": passed,
    }


def _isolated(size, solver, max_moves, seed):
    worker = subprocess.run(
        [sys.executable, "-m", "focus.engine.benchmark", str(size), solver, str(max_moves), str(seed)],
        cwd=_ROOT,
        capture_output=True,
        check=False,
    )
    if worker.returncode:
        raise ValueError("BENCHMARK_WORKER_FAILED")
    doc = strict_loads(worker.stdout)
    if (
        doc.get("aircraft") != size
        or not doc.get("synthetic")
        or set(doc["purposes"]) != set(_PURPOSES)
    ):
        raise ValueError("BENCHMARK_INVALID")
    return doc


@_guard
def benchmark(argv):
    parser = _Parser("benchmark")
    parser.add_argument("--suite", choices=["template"], required=True)
    parser.add_argument("--sizes", required=True)
    parser.add_argument("--solver", choices=["on", "off"], default="off")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--max-moves", type=int, default=0)
    args = parser.parse_args(argv)
    if not re.fullmatch("[1-9][0-9]{0,2}(,[1-9][0-9]{0,2})*", args.sizes):
        raise InvalidArguments()
    sizes = [int(n) for n in args.sizes.split(",")]
    if (
        len(sizes) != len(set(sizes))
        or not set(sizes) <= _TEMPLATE_SIZES
        or not 0 <= args.seed < 2**31
        or not 0 <= args.max_moves < 2**31
    ):
        raise InvalidArguments()
    cfg = load_settings()
    if cfg.role != "app":
        return {"status": "unavailable", "code": "APP_ROLE_REQUIRED"}
    reports = []
    for size in sizes:
        try:
            args.out.mkdir(parents=True, exist_ok=True)
            doc = _isolated(size, args.solver, args.max_moves, args.seed)
            payload = canonical_bytes(doc)
            target = args.out / f"benchmark_{size}.json"
            with NamedTemporaryFile(dir=args.out, delete_on_close=False) as temp:
                temp.write(payload)
                temp.close()
                Path(temp.name).replace(target)
            reports.append(
                {
                    "aircraft": size,
                    "file": str(target),
                    "sha256": sha256(payload).hexdigest(),
                    "passed": doc["passed"],
                }
            )
        except (ValueError, OSError, KeyError):
            return {
                "status": "error",
                "code": "BENCHMARK_FAILED",
                "aircraft": size,
                "synthetic": True,
                "reports": reports,
            }
    result = {"suite": "template", "synthetic": True, "reports": reports}
    if not all(r["passed"] for r in reports):
        return {**result, "status": "error", "code": "BENCHMARK_INVALID"}
    return {**result, "status": "ok"}


if __name__ == "__main__":
    n, mode, bound, seed = sys.argv[1:]
    sys.stdout.buffer.write(
        canonical_bytes(run_size(int(n), solver=mode == "on", max_moves=int(bound), seed=int(seed)))
    )
