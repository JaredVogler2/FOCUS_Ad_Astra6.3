"""Synthetic, isolated whole-fleet measurements and repeatable benchmark tooling."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from time import perf_counter_ns

from focus import frame_kernel
from focus.clock import FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.scale_fixture import SEED
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.engine import benchmark as reference
from focus.engine.max.optimizer import neighborhoods, repair, sweep_trial
from focus.native import _trial_kernel, resolve_engine
from focus.policy import load_policy_set
from focus.simulation import release_window, released_fleet
from focus.simulation.benchmark_failures import Progress, error_code, write_failure
from focus.simulation.benchmark_receipts import (
    PURPOSES,
    baseline,
    compare,
    experiment,
    fleet_counts,
    provenance,
    read_receipt,
    released_repeatable,
    validate_receipt,
    write_receipt,
)
from focus.simulation.scheduler_benchmark import acquisition_progress, load_cut

_PROJECT = Path(__file__).resolve().parents[2]


def _ms(start):
    return (perf_counter_ns() - start) // 1_000_000


def load_production_cut(
    root: Path,
    aircraft: int,
    seed: int,
    *,
    timings: dict,
    progress=None,
    staggered=False,
    dated=False,
    released_jobs=None,
):
    """Admit through normal fixture capture, then independently replay the sealed inputs."""
    from focus.data.fullscale_fixture import build_production_fixture

    started = perf_counter_ns()
    window = None
    if released_jobs is not None:
        from focus.data.fullscale_fixture import build_fleet

        if aircraft != 50 or seed != SEED or dated or staggered:
            raise ValueError("BENCHMARK_INVALID")
        fixture = build_fleet(released_fleet.fleet_spec(released_jobs))
        window = released_fleet.expected_window(released_jobs)
        expected = released_jobs
        profile = f"released_{released_jobs}"
    elif dated or staggered:
        from focus.data.fullscale_fixture import build_staggered_fixture

        options = {"etrac_dates": "complete"} if dated else {}
        fixture = build_staggered_fixture(aircraft, seed, **options)
        window = release_window.expected(aircraft, dated=dated)
        expected = window["visible_jobs"]
        profile = "dated" if dated else "staggered"
    else:
        fixture = build_production_fixture(aircraft, seed)
        expected = aircraft * (fixture.spec.baseline_tasks + fixture.spec.rework_tasks)
        profile = "production"
    cfg = load_settings({})
    policies = load_policy_set(cfg)
    store = FixtureStore(root / "journal")
    sources = Sources(store, clock=FixedClock(fixture.cutoff))
    snapshots = Snapshots(store)
    request = AcquireRequest(
        "fixture",
        cfg.scope_key,
        fixture.cutoff,
        f"{profile}-{aircraft}-{seed}",
        scenario=f"{profile}_{aircraft}",
    )
    with TemporaryDirectory(dir=root) as folder:
        fixture.write(Path(folder) / "fixtures" / "inputs" / request.scenario)
        del fixture
        deps = Dependencies(
            replace(cfg, app_root=Path(folder)),
            policies,
            sources,
            snapshots,
            timing_callback=acquisition_progress(progress),
        )
        timings["fixture_setup"] = _ms(started)
        if progress:
            progress(stage="capture", stages_ms=timings)
        pull = perf_counter_ns()
        result = acquire_admit(request, deps)
        timings.update(result.timings_ms)
        timings["acquire_admit"] = _ms(pull)
    if progress:
        progress(stage="replay" if result.outcome == "PROMOTED" else "acquire_admit", stages_ms=timings)
    if result.outcome != "PROMOTED":
        raise ValueError(result.reject_code or "PRODUCTION_ACQUISITION_FAILED")
    replay = perf_counter_ns()
    snap = snapshots.replay_verified(
        result.run_id, sources, request.code_ref, settings=cfg, policies=policies
    )
    if (
        snap is None
        or snap.id != result.snapshot_id
        or len(snap.census.lines) != aircraft
        or len(snap.census.jobs) != expected
        or snap.counts["QuarantinedJobs"]
        or snap.counts["ExcludedJobs"]
        or "SOURCE_ROW_INVALID" in snap.gaps_summary
    ):
        raise ValueError("PRODUCTION_REPLAY_MISMATCH")
    if window is not None:
        release_window.reconcile(snap, window)
    timings["rebuild_and_verify"] = _ms(replay)
    return snap


def _details(p, engine, acquisition):
    stages = {stage.name: stage.ms for stage in p["stages"]}
    # Shared input replay is measured once. Include it in each standalone
    # scheduling estimate and retain the actual two-purpose wall separately.
    stages.update(
        load=acquisition["rebuild_and_verify"] + p["context_ms"],
        acquire_admit=acquisition["acquire_admit"],
        first_pass=p["first_pass_ms"],
        search=p["search_ms"],
        assembly=p["assembly_ms"],
        final_validation=p["final_validation_ms"],
        schedule=acquisition["rebuild_and_verify"] + p["elapsed_ms"] - p["final_validation_ms"],
        stage_readback=None,
        sign_accept_finalize=None,
    )
    search = {
        k: p[k]
        for k in (
            "first_pass_ms",
            "search_ms",
            "search_share",
            "moves",
            "accepted_moves",
            "stop_reason",
            "repeatable",
        )
    }
    search["flags"] = p["warnings"]
    p.update(stages_ms=stages, search=search, engine=engine)


def run_size(
    size: int,
    *,
    suite="template",
    seed=SEED,
    engine="python",
    solver="off",
    max_moves=None,
    max_repairs=None,
    budget_seconds=None,
    progress=None,
    released_jobs=None,
) -> dict:
    """Run in a new interpreter for an uncontaminated scheduler RSS high-water mark."""
    if suite == "released":
        if size != 50 or seed != SEED:
            raise ValueError("BENCHMARK_INVALID")
        released_fleet.fleet_spec(released_jobs)
    elif released_jobs is not None or suite not in ("production", "template", "staggered", "dated"):
        raise ValueError("BENCHMARK_INVALID")
    if solver not in ("on", "off"):
        raise ValueError("BENCHMARK_INVALID")
    backend = resolve_engine(engine)
    kernel = _trial_kernel() if engine == "native" else None
    with frame_kernel.benchmark(kernel) if engine == "native" else nullcontext() as frames:
        return _run_size(
            size,
            suite,
            seed,
            backend,
            kernel,
            frames,
            solver,
            max_moves,
            max_repairs,
            budget_seconds,
            progress,
            released_jobs,
        )


def _run_size(
    size,
    suite,
    seed,
    backend,
    kernel,
    frames,
    solver,
    max_moves,
    max_repairs,
    budget_seconds,
    progress,
    released_jobs=None,
):
    origin = provenance()
    engine = backend["requested"]
    sweeps = {}
    overall = backend

    start = perf_counter_ns()

    def observe(**updates):
        # Intermediate frame counters belong to the step that just finished.
        # The scheduler engine can only be credited after placement attempts.
        if frames is not None:
            updates["engine"] = overall
            updates["acceleration"] = {"frames": dict(frames), "sweeps": dict(sweeps)}
        progress(worker_elapsed_ms=_ms(start), **updates)

    timings = {}
    with TemporaryDirectory() as root:
        if progress:
            observe(stage="fixture_setup")
        if suite == "template":
            snapshot = load_cut(
                Path(root), size, seed, timings=timings, progress=observe if progress else None
            )
        else:
            snapshot = load_production_cut(
                Path(root),
                size,
                seed,
                timings=timings,
                progress=observe if progress else None,
                staggered=suite == "staggered",
                dated=suite == "dated",
                released_jobs=released_jobs,
            )
    acquire_ms = _ms(start)
    plans = {}
    policy = snapshot.policy
    grading = snapshot.grading_policy or load_policy_set(load_settings({})).grading
    if max_moves is None:
        max_moves = neighborhoods.max_moves(policy)
    if max_repairs is None:
        max_repairs = repair.max_repairs(policy)
    window = None
    if suite == "released":
        window = released_fleet.expected_window(released_jobs)
    elif suite in ("staggered", "dated"):
        window = release_window.expected(size, dated=suite == "dated")
    if progress:
        observe(
            stage="replay_verified",
            fleet_counts=fleet_counts(snapshot),
            stages_ms=timings,
            **({"release_window": window} if window is not None else {}),
        )
    for purpose in PURPOSES:
        if progress:
            observe(stage="schedule_" + purpose.lower())
        with sweep_trial.enabled(kernel) if frames is not None else nullcontext() as trial:
            actual = backend
            try:
                p = reference._schedule(
                    snapshot,
                    purpose,
                    solver == "on",
                    max_moves,
                    seed,
                    template=suite == "template",
                    budget_seconds=budget_seconds,
                    max_repairs=max_repairs,
                )
            finally:
                if trial is not None:
                    sweeps[purpose] = dict(trial.calls)
                    if trial.calls["rust"]:
                        actual = overall = dict(backend, available=True, used="native", reason=None)
                    if progress:
                        observe(stage="schedule_" + purpose.lower())
        _details(p, actual, timings)
        plans[purpose] = p
        if progress:
            observe(
                stage="validation_" + purpose.lower(),
                purposes={
                    purpose: {
                        "stages_ms": p["stages_ms"],
                        "valid": p["valid"],
                        "violations": p["violations"],
                        "required_skips": p["required_skips"],
                        "inventory_complete": p["inventory_complete"],
                        "decision_digest": p["decision_digest"],
                    }
                },
                stages_ms=p["stages_ms"] if purpose == "EXECUTABLE" else {},
            )
    elapsed = _ms(start)
    peak = reference._peak_rss_kib()
    counts = fleet_counts(snapshot)
    main = plans["EXECUTABLE"]
    validity = {
        "valid": all(p["valid"] for p in plans.values()),
        "coverage_nonzero": all(p["coverage_nonzero"] for p in plans.values()),
        "inventory_complete": all(p["inventory_complete"] for p in plans.values()),
        "violations": sum(p["violations"] for p in plans.values()),
        "required_skips": sum(p["required_skips"] for p in plans.values()),
    }
    doc = {
        "schema_version": 1,
        "synthetic": True,
        "suite": suite,
        "seed": seed,
        "fleet": ("scale_" if suite == "template" else suite + "_") + str(size),
        **origin,
        "engine": overall,
        "config": {
            "purposes": PURPOSES,
            "planning": "full",
            "solver": solver,
            "engine_requested": engine,
            "max_moves": max_moves,
            "max_repairs": max_repairs,
            "budget_seconds": {k: p["budget_seconds"] for k, p in plans.items()},
        },
        "policy_id": policy.policy_id,
        "policy": {p.policy_key: p.semantic_sha for p in (policy, grading)},
        "policy_ids": {p.policy_key: p.policy_id for p in (policy, grading)},
        "source_run_id": snapshot.source_run_id,
        "snapshot_id": snapshot.id,
        "cutoff": snapshot.cutoff,
        "algorithm_version": main["version"],
        "headline_purpose": "EXECUTABLE",
        "fleet_counts": counts,
        "jobs": counts["all_jobs"],
        **counts,
        "admission": dict(snapshot.counts),
        "readiness_gaps": dict(snapshot.gaps_summary),
        "acquire_ms": acquire_ms,
        "acquisition_stages_ms": timings,
        "elapsed_ms": elapsed,
        "stages_ms": main["stages_ms"],
        "search": main["search"],
        "peak_rss_kib": peak,
        "peak_rss_mb": {
            "scheduler": (peak + 1023) // 1024,
            "stager": None,
            "signer": None,
            "web": None,
        },
        "purposes": plans,
        "validity": validity,
        "decision_digest": main["decision_digest"],
        "global_optimality_proven": any(p["global_optimality_proven"] for p in plans.values()),
        "passed": validity["valid"]
        and validity["inventory_complete"]
        and validity["coverage_nonzero"]
        and not validity["violations"]
        and not validity["required_skips"],
    }
    if suite == "released":
        doc["fleet"] = f"released_{released_jobs}_{size}"
    if window is not None:
        doc["release_window"] = window
    if suite in ("dated", "released"):
        release_window.verify_dated_plans(plans, counts)
    if frames is not None:
        doc["acceleration"] = {"frames": dict(frames), "sweeps": sweeps}
    doc["experiment"] = experiment(policy, doc["config"])
    normalized = strict_loads(canonical_bytes(doc))
    validate_receipt(normalized)
    return normalized


def _worker():
    try:
        args = strict_loads(sys.stdin.buffer.read())
        progress = Progress(Path(gettempdir()) / "progress.json")
        doc = run_size(**args, progress=progress.worker)
    except (ValueError, SqlError, KeyError, ImportError, OSError, MemoryError) as exc:
        doc = {"error": error_code(exc), "synthetic": True}
    sys.stdout.buffer.write(canonical_bytes(doc))


def _child(request, tmpdir, runtime_limit, observe, *, module="focus.simulation.benchmark", env=None):
    """Run a role in isolation and retain RSS evidence even if it dies mid-stage.

    SQL roles provide their entire environment. Their credentials never enter the
    command line or child environment, only the one-use stdin pipe.
    """
    started = perf_counter_ns()
    timeout = runtime_limit * 1000 if runtime_limit is not None else None
    payload = canonical_bytes(request)
    with subprocess.Popen(
        [sys.executable, "-m", module],
        cwd=_PROJECT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={
            **({"PATH": os.defpath, "HOME": str(tmpdir), "LANG": "C.UTF-8"} if env is None else env),
            "TMPDIR": str(tmpdir),
        },
    ) as process:
        status = Path("/proc") / str(process.pid) / "status"
        try:
            while True:
                remaining = timeout - _ms(started) if timeout is not None else 1000
                if remaining <= 0:
                    raise ValueError("BENCHMARK_TIMEOUT")
                try:
                    stdout, _ = process.communicate(input=payload, timeout=min(remaining, 1000) / 1000)
                    return process.returncode, stdout
                except subprocess.TimeoutExpired:
                    payload = None  # communicate resumes its previous writes on retry
                    peak_mb = None
                    try:
                        for row in status.read_text(encoding="ascii", errors="ignore").splitlines():
                            if row.startswith("VmHWM:"):
                                peak_mb = (int(row.split()[1]) + 1023) // 1024
                                break
                    except (OSError, ValueError, IndexError):
                        pass  # /proc is optional, e.g. on a macOS worker
                    # An observer failure must abort the worker even if it
                    # raises the same exception as a missing or malformed sample.
                    if peak_mb is not None:
                        observe(peak_mb)
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()


def _isolated(args, size):
    request = {
        k: getattr(args, k)
        for k in ("suite", "seed", "engine", "solver", "max_moves", "max_repairs", "budget_seconds")
    }
    if args.suite == "released":
        request["released_jobs"] = args.released_jobs
    args.progress(stage="worker_start")
    code, stdout = _child(
        {"size": size, **request}, args.progress.path.parent, args.runtime_limit, args.progress.observe
    )
    if code:
        raise ValueError(f"BENCHMARK_SIGNAL_{-code}" if code < 0 else "BENCHMARK_WORKER_FAILED")
    doc = strict_loads(stdout)
    if not isinstance(doc, dict) or not doc:
        raise ValueError("BENCHMARK_INVALID")
    if doc.get("error"):
        raise ValueError(doc["error"])
    if doc.get("suite") != args.suite or doc.get("aircraft") != size or doc.get("seed") != args.seed:
        raise ValueError("BENCHMARK_INVALID")
    return doc


def _args(argv):
    parser = _Parser("benchmark")
    parser.add_argument(
        "--suite",
        choices=["template", "production", "staggered", "dated", "released", "pipeline"],
        required=True,
    )
    parser.add_argument(
        "--workload",
        choices=[
            "production",
            "staggered",
            "dated",
            "dated-demo",
            "dated-722",
            "dated-722-demo",
            *released_fleet.SQL_WORKLOADS,
        ],
    )
    parser.add_argument("--sizes", required=True)
    parser.add_argument(
        "--observe-board",
        action="store_true",
        help="Check the signed-in lead display before the forecast (SQL pipeline only)",
    )
    parser.add_argument("--released-jobs", type=int, choices=released_fleet.TARGETS)
    parser.add_argument("--engine", choices=["python", "native", "both"])
    parser.add_argument("--solver", choices=["on", "off", "both"])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--max-moves", type=int)
    parser.add_argument("--max-repairs", type=int)
    parser.add_argument("--budget-seconds", type=int)
    parser.add_argument("--runtime-limit", type=int)
    args = parser.parse_args(argv)
    if (args.workload is not None or args.observe_board) and args.suite != "pipeline":
        raise InvalidArguments()
    args.workload = args.workload or "production"
    if not re.fullmatch("[1-9][0-9]{0,2}(,[1-9][0-9]{0,2})*", args.sizes):
        raise InvalidArguments()
    args.sizes = [int(size) for size in args.sizes.split(",")]
    if (
        len(set(args.sizes)) != len(args.sizes)
        or (args.released_jobs is not None) != (args.suite == "released")
        or (args.suite == "released" and (args.sizes != [50] or args.seed != SEED))
        or (
            args.workload
            in ("dated-demo", "dated-722", "dated-722-demo", *released_fleet.SQL_WORKLOADS)
            and (args.sizes != [50] or args.seed != SEED)
        )
        or (args.suite == "template" and min(args.sizes) < 5)
        or any(
            v is not None and not 0 <= v < 2**31
            for v in (
                args.seed,
                args.max_moves,
                args.max_repairs,
                args.budget_seconds,
                args.runtime_limit,
            )
        )
        or args.budget_seconds == 0
        or args.runtime_limit == 0
    ):
        raise InvalidArguments()
    # Preserve the existing stage-15 flat output convention and zero-move
    # correctness run only when the invocation uses the old template options.
    args.legacy = (
        args.suite == "template"
        and args.engine is None
        and args.max_repairs is None
        and args.budget_seconds is None
        and args.solver != "both"
    )
    if args.legacy and args.max_moves is None:
        args.max_moves = 0
    args.engine = args.engine or "python"
    args.solver = args.solver or ("both" if args.suite == "template" and not args.legacy else "off")
    return args


def _tools(argv):
    parser = _Parser("benchmark " + argv[0])
    if argv[0] == "baseline":
        parser.add_argument("--from", dest="source", type=Path, required=True)
        parser.add_argument("--out", type=Path, required=True)
        parser.add_argument("--reason", default="Initial synthetic measurement, subject to review.")
        args = parser.parse_args(argv[1:])
        return baseline(args.source, args.out, args.reason)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    args = parser.parse_args(argv[1:])
    return compare(read_receipt(args.baseline), read_receipt(args.run))


def _measure(args, size):
    if args.suite == "pipeline":
        from focus.simulation.benchmark_pipeline import run_pipeline

        doc = strict_loads(canonical_bytes(run_pipeline(args, size)))
    else:
        doc = _isolated(args, size)
    validate_receipt(doc)
    if (
        doc["fleet_counts"]["aircraft"] != size
        or doc["suite"] != args.suite
        or doc["engine"]["requested"] != args.engine
        or doc["config"]["solver"] != args.solver
        or (args.suite == "released" and doc["fleet"] != f"released_{args.released_jobs}_{size}")
        or (args.suite == "pipeline" and doc["fleet"] != f"{args.workload}_{size}")
    ):
        raise ValueError("BENCHMARK_INVALID")
    return doc


def _paired(args, size, engines, reports):
    prior = None
    for engine in engines:
        args.engine = engine
        suffix = "-solver" if args.solver == "on" else ""
        folder = args.out
        if args.suite == "released":
            folder /= f"released_{args.released_jobs}"
        elif args.suite == "pipeline" and args.workload in released_fleet.SQL_WORKLOADS:
            folder /= args.workload
        target = (
            args.out / f"benchmark_{size}.json"
            if args.legacy
            else folder / str(size) / (engine + suffix + ".json")
        )
        started = perf_counter_ns()
        with TemporaryDirectory() as tmp:
            args.progress = Progress(Path(tmp) / "progress.json")
            try:
                doc = _measure(args, size)
                if prior is not None:
                    if not released_repeatable(prior) or not released_repeatable(doc):
                        raise ValueError("NONREPEATABLE_SEARCH")
                    for purpose, plan in prior.get("purposes", {"EXECUTABLE": prior}).items():
                        current = doc.get("purposes", {"EXECUTABLE": doc})[purpose]
                        # Different deadline-driven move counts are not a parity trial.
                        if (
                            plan["search"]["repeatable"]
                            and current["search"]["repeatable"]
                            and plan["decision_digest"] != current["decision_digest"]
                        ):
                            raise ValueError("PARITY_FAILURE")
                report = write_receipt(doc, target)
                if not released_repeatable(doc):
                    report["diagnostic_only"] = "NONREPEATABLE_SEARCH"
                reports.append(report)
            except (
                ValueError,
                SqlError,
                KeyError,
                ImportError,
                OSError,
                subprocess.SubprocessError,
            ) as exc:
                reports.append(
                    write_failure(args, size, exc, target, started, load_policy_set(load_settings({})))
                )
                raise ValueError(error_code(exc)) from None
        prior = doc


@_guard
def benchmark(argv):
    reports = []
    try:
        if argv[:1] in (["baseline"], ["compare"]):
            return _tools(argv)
        args = _args(argv)
        cfg = load_settings()
        if cfg.mode != "fixture":
            return {"status": "unavailable", "code": "FIXTURE_ONLY", "synthetic": True}
        if cfg.role_configured and cfg.role != "app":
            return {"status": "unavailable", "code": "APP_ROLE_REQUIRED"}
        engines = ("python", "native") if args.engine == "both" else (args.engine,)
        solvers = ("off", "on") if args.solver == "both" else (args.solver,)
        for size in args.sizes:
            for solver in solvers:
                args.solver = solver
                _paired(args, size, engines, reports)
        return {"status": "ok", "suite": args.suite, "synthetic": True, "reports": reports}
    except InvalidArguments:
        raise
    except (ValueError, SqlError, KeyError, OSError) as exc:
        reason = getattr(exc, "code", None) or str(exc)
        if not re.fullmatch("[A-Z][A-Z0-9_]{0,79}", reason):
            reason = "BENCHMARK_FAILED"
        return {
            "status": "invalid",
            "code": "BENCHMARK_INVALID",
            "reason": reason,
            "synthetic": True,
            "reports": reports,
        }


if __name__ == "__main__":
    _worker()
