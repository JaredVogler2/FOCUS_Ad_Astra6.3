"""Fixture only. Measure independent plan purposes over one verified, inherited cut."""

import gc
import os
import sys
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns, sleep

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.fullscale_fixture import build_fleet
from focus.engine.max.optimizer import sweep_trial
from focus.engine.max.optimizer.orchestrator import _accepted, solve
from focus.engine.model import EngineContext
from focus.engine.projections import decision_digest
from focus.native import _trial_kernel
from focus.simulation.benchmark_receipts import PURPOSES, fleet_counts, peak_rss_mb, provenance
from focus.validation.plan import GATE_CHECKS, REQUIRED_CHECKS
from tests.unit.test_decoder import _admit

from ..dated.reduced import SPEC
from .compare import REFERENCE, require


def verify(snapshot, purpose, run, plan, proof):
    require(
        run.validated == 2
        and not run.validator_rejections
        and not run.accepted_moves
        and plan.purpose == purpose
        and len(plan.dispositions) == len(snapshot.census.jobs)
        and {r["job"] for r in plan.dispositions} == snapshot.census.by_id.keys()
        and proof.check_counts["V2"] == len(snapshot.sections["graph"].edges)
        and decision_digest(plan) == plan.receipt["decision_digest"]
    )
    if purpose == "FORECAST":
        require(not run.best.summary.unknown_lines and not run.best.decode.deferred)
    for candidate, check in [*run.retained, (plan, proof)]:
        final = candidate is plan
        require(
            candidate.snapshot_id == snapshot.id
            and candidate.purpose == purpose
            and _accepted(
                candidate,
                check,
                REQUIRED_CHECKS if final else GATE_CHECKS,
                kind="FINAL" if final else "PATH",
                snapshot_sha=snapshot.content_sha,
                policy_sha=snapshot.policy.semantic_sha,
            )
        )
    summary = run.best.summary
    return {
        "candidate_sha": plan.sha,
        "decision_digest": plan.receipt["decision_digest"],
        "retained": [(p.sha, content_sha256(v)) for p, v in run.retained],
        "proof_sha": content_sha256(proof),
        "checks": proof.check_counts,
        "required_skips": proof.required_skips,
        "violations": len(proof.violations),
        "assignments": len(plan.assignments),
        "duties": len(plan.duties),
        "dispositions": len(plan.dispositions),
        "unpriced": len(summary.unknown_lines),
        "known_cents": summary.controllable_known_cents + summary.unavoidable_known_cents,
    }


def worker(snapshot, purpose, path):
    cpu = process_time_ns()
    wall = perf_counter_ns()
    ctx = EngineContext.build(snapshot, snapshot.policy, purpose)
    with sweep_trial.enabled(_trial_kernel()) as trial:
        # Fix only receipt/search accounting for byte comparisons. Outer clocks run continuously.
        run, plan, proof = solve(
            ctx, clock=lambda: 0, solver_enabled=False, max_moves=0, max_repairs=0, seed=SPEC.seed
        )
    elapsed = perf_counter_ns() - wall
    used = process_time_ns() - cpu
    receipt = trial.receipt()
    require(receipt["used"] == "native" and not receipt["fallbacks"])
    facts = verify(snapshot, purpose, run, plan, proof)
    path.write_bytes(
        canonical_bytes(
            {
                "facts": facts,
                "engine": receipt,
                "cpu_ns": used,
                "solve_ns": elapsed,
                "assembly_ms": run.assembly_ms,
                "final_ms": run.final_ms,
                "peak_mib": peak_rss_mb(),
            }
        )
    )


def pss(pid):
    try:
        for row in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
            if row.startswith("Pss:"):
                return int(row.split()[1])
    except (FileNotFoundError, ProcessLookupError):
        return 0  # child exited during the sample
    return 0


def pair(snapshot, parallel, directory):
    require(snapshot.namespace == "FIXTURE" and len(os.listdir("/proc/self/task")) == 1)
    context = get_context("fork")
    peak = samples = 0
    results = {}
    started = perf_counter_ns()
    for group in [PURPOSES] if parallel else [(purpose,) for purpose in PURPOSES]:
        workers = []
        try:
            for purpose in group:
                proc = context.Process(target=worker, args=(snapshot, purpose, directory / purpose))
                proc.start()
                workers.append(proc)
            while any(proc.is_alive() for proc in workers):
                total = pss(os.getpid()) + sum(pss(proc.pid) for proc in workers if proc.is_alive())
                peak = max(peak, total)
                samples += 1
                require(perf_counter_ns() - started < 900 * 10**9)
                sleep(0.1)
            for proc in workers:
                proc.join()
                require(proc.exitcode == 0)
        finally:
            for proc in workers:
                if proc.is_alive():
                    proc.kill()
                proc.join()
                proc.close()
        for purpose in group:
            results[purpose] = strict_loads((directory / purpose).read_bytes())
    return {
        "parallel": parallel,
        "elapsed_ns": perf_counter_ns() - started,
        "sampled_pss_kib": peak,
        "samples": samples,
        "results": results,
    }


def main():
    data = provenance()
    require(sys.platform == "linux" and os.environ.get("PYTHONHASHSEED") == "42")
    control = strict_loads(REFERENCE.read_bytes())
    start = perf_counter_ns()
    with TemporaryDirectory() as tmp:
        snapshot = _admit(Path(tmp), build_fleet(SPEC)).snapshot
    setup = perf_counter_ns() - start
    require(fleet_counts(snapshot) == control["fleet"])
    gc.collect()
    gc.freeze()
    trials = []
    try:
        for parallel in (False, True, True, False):
            with TemporaryDirectory() as tmp:
                result = pair(snapshot, parallel, Path(tmp))
            for purpose in PURPOSES:
                facts = result["results"][purpose]["facts"]
                require(facts["decision_digest"] == control[purpose.lower()]["decision_digest"])
                if trials:
                    require(facts == trials[0]["results"][purpose]["facts"])
            trials.append(result)
            print(
                parallel, result["elapsed_ns"], result["sampled_pss_kib"], file=sys.stderr, flush=True
            )
    finally:
        gc.unfreeze()
    return {
        **data,
        "synthetic": True,
        "published": False,
        "fleet": fleet_counts(snapshot),
        "spec": SPEC,
        "snapshot": snapshot.id,
        "policy": snapshot.policy_id,
        "cut": snapshot.cutoff,
        "max_repairs": 0,
        "max_moves": 0,
        "solver": False,
        "setup_ns": setup,
        "parent_peak_mib": peak_rss_mb(),
        "trials": trials,
    }


if __name__ == "__main__":
    sys.stdout.buffer.write(canonical_bytes(main()) + b"\n")
