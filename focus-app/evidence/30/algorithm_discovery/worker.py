"""One private synthetic process. Never schedule a service request or publish a result."""

import argparse
import os
import shutil
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, content_sha256
from focus.engine.commitments import defended_tasks
from focus.engine.max.optimizer import neighborhoods, orchestrator, repair
from focus.engine.model import EngineContext
from focus.engine.projections import decision_digest
from focus.simulation.benchmark_receipts import peak_rss_mb
from focus.validation.decode import decode_candidate
from focus.validation.plan import GATE_CHECKS, REQUIRED_CHECKS, validate

from .method import weighted_critical_ratio
from .sources import require, restore, write

TRIAL = "OFFLINE-weighted-critical-ratio"
ARMS = ("control", "ratio")


def _proof(snap, plan, check, kind):
    required = GATE_CHECKS if kind == "PATH" else REQUIRED_CHECKS
    require(
        orchestrator._accepted(
            plan,
            check,
            required,
            kind=kind,
            snapshot_sha=snap.content_sha,
            policy_sha=snap.policy.semantic_sha,
        )
        and all(
            check.coverage[k].items == check.check_counts[k]
            and (
                check.coverage[k].status == "CHECKED"
                if check.check_counts[k]
                else check.coverage[k].status == "VACUOUS" and check.coverage[k].reason
            )
            for k in required
        ),
        f"INCOMPLETE_{kind}",
    )


def _observed(arm, trace, hints):
    """Same observer for both arms. The ordered trace excludes run identities and clock time."""
    proposal = orchestrator.cost_of_delay if arm == "control" else weighted_critical_ratio

    def priorities(*args):
        result = proposal(*args)
        hints.append(result)
        return result

    class Observed(orchestrator.MaxOptimizer):
        def _admit(self, run, ev, path, move=None):
            rejections = len(run.validator_rejections)
            accepted = super()._admit(run, ev, path, move)
            trace.append(
                {
                    "path": path,
                    "move": move,
                    "key": ev.key,
                    "accepted": accepted,
                    "rejected": len(run.validator_rejections) != rejections,
                }
            )
            return accepted

    return {
        "MaxOptimizer": Observed,
        "cost_of_delay": priorities,
        "ALGORITHM": orchestrator.ALGORITHM if arm == "control" else TRIAL,
        "VERSION": orchestrator.VERSION if arm == "control" else "1",
    }


def _readback(snap, candidate, directory, prior):
    path = directory / "candidate.json"
    with path.open("xb") as output:
        output.write(canonical_bytes(candidate))
        output.flush()
        os.fsync(output.fileno())
    rebuilt = decode_candidate(path.read_bytes(), candidate_id=candidate.id)
    require(
        rebuilt.sha == candidate.sha and canonical_bytes(rebuilt) == canonical_bytes(candidate),
        "WIRE_CHANGE",
    )
    proof = validate(
        snap,
        snap.policy,
        rebuilt,
        purpose=candidate.purpose,
        kind="FINAL",
        required=REQUIRED_CHECKS,
        incumbent=prior,
    )
    _proof(snap, rebuilt, proof, "FINAL")
    digest = decision_digest(rebuilt)
    require(
        digest == rebuilt.receipt["decision_digest"] == decision_digest(candidate), "DIGEST_MISMATCH"
    )
    return digest, proof


def _inventory(snap, plan):
    require(
        plan.snapshot_id == snap.id
        and len(plan.dispositions) == len(snap.census.by_id)
        and {d["job"] for d in plan.dispositions} == snap.census.by_id.keys()
        and len(plan.aircraft_outcomes) == len(snap.census.lines)
        and {r["line"] for r in plan.aircraft_outcomes} == set(snap.census.lines)
        and (plan.purpose == "FORECAST" or all(not a.conditional_reasons for a in plan.assignments)),
        "COVERAGE_OR_PURPOSE",
    )


def solve(directory, ref, arm, speculation=3):
    require(arm in ARMS and speculation in (1, 3), "UNKNOWN_METHOD")
    trace, hints = [], []
    start, cpu = perf_counter_ns(), process_time_ns()
    data, snap, services = restore(directory, ref)
    purpose = data["purpose"]
    before = services.repositories.heads(snap.scope)
    ctx = EngineContext.from_snapshot(snap, purpose)
    prior = defended_tasks(services, ctx).plan
    require((prior.id if prior else None) == data["input"]["accepted"], "INCUMBENT_MISMATCH")
    if prior:
        require(content_sha256(prior.assignments) == data["prior"]["assignments"], "CHANGED_PRIOR")
    mode = "auto" if prior else "full"
    with ExitStack() as stack:
        for key, value in _observed(arm, trace, hints).items():
            stack.enter_context(patch.object(orchestrator, key, value))
        run, plan, check, choice = orchestrator.run_plan(
            ctx, services, requested_mode=mode, speculation=speculation
        )
    _inventory(snap, plan)
    _proof(snap, plan, check, "FINAL")
    for path, gate in run.retained:
        _proof(snap, path, gate, "PATH")
    digest, proof = _readback(snap, plan, directory, prior)
    require(services.repositories.heads(snap.scope) == before, "HEAD_MOVED")
    elapsed, used = perf_counter_ns() - start, process_time_ns() - cpu
    facts = plan.receipt
    require(
        neighborhoods.max_moves(ctx.policy) == 400
        and facts["max_moves"] == (0 if plan.mode == "REPAIR" else 400)
        and facts["budget_seconds"] == 30
        and facts["seed"] == neighborhoods.seed(ctx.policy)
        and repair.max_repairs(ctx.policy) == 20
        and facts["engine"]["used"] == "python"
        and facts["solver"]["status"] == "DISABLED"
        and not plan.global_optimality_proven
        and facts["algorithm"] == (orchestrator.ALGORITHM if arm == "control" else TRIAL)
        and plan.purpose == purpose,
        "UNEXPECTED_POLICY",
    )
    require(len(trace) == run.validated and len(hints) == 1 and len(trace) >= 2, "TRACE_INCOMPLETE")
    summary = {
        "algorithm": facts["algorithm"],
        "version": facts["version"],
        "mode": plan.mode,
        "reason": choice.reason,
        "seed": facts["seed"],
        "max_moves": facts["max_moves"],
        "max_repairs": 0 if plan.mode == "REPAIR" else 20,
        "configured_moves": 400,
        "configured_repairs": 20,
        "guard": facts["budget_seconds"],
        "solver": facts["solver"]["status"],
        "engine": facts["engine"]["used"],
        "prior": data["prior"],
        "first_passes": trace[:2],
        "priority_sha": content_sha256(hints),
        "weighted": len(hints[0]),
        "trace_sha": content_sha256(trace),
        "moves": run.moves,
        "accepted": run.accepted_moves,
        "validated": run.validated,
        "path_rejections": sum(t["rejected"] for t in trace),
        "retained": [decision_digest(c) for c, _ in run.retained],
        "stages": [(e.name, e.candidates, e.accepted, e.note) for e in run.stages],
        "repeatable": facts["repeatable"],
        "stop": run.stop_reason,
        "digest": digest,
        "key": run.best.key,
        "costs": run.best.summary,
        "aircraft": plan.aircraft_outcomes,
        "checks": proof.check_counts,
        "coverage": proof.coverage,
        "validator": proof.validator_version,
        "violations": len(proof.violations),
        "required_skips": proof.required_skips,
        "assignments": len(plan.assignments),
        "dispositions": facts["disposition_counts"],
        "changes": [
            [a.phase.id, a.segment, a.start, a.end, a.shift_id, [r.person.id for r in a.crew]]
            for a in plan.assignments
        ],
    }
    write(directory / "trace.json", {"proposals": trace, "priority": hints})
    completed = (
        facts["repeatable"]
        and not run.validator_rejections
        and (
            (plan.mode == "REPAIR" and run.stop_reason == "REPAIR" and run.moves == 0)
            or (
                plan.mode == "FULL_SOLVE"
                and run.stop_reason in {"MOVE_LIMIT", "NO_IMPROVING_MOVE"}
                and (run.stop_reason != "MOVE_LIMIT" or run.moves == 400)
            )
        )
    )
    return {
        "ref": ref,
        "case": data["case"],
        "purpose": purpose,
        "arm": arm,
        "complete": bool(completed),
        "summary": summary,
        "summary_sha": content_sha256(summary),
        "elapsed_ns": elapsed,
        "cpu_ns": used,
        "peak_rss_mb": peak_rss_mb(),
        "speculation": speculation,
        "hashseed": os.environ.get("PYTHONHASHSEED"),
        "validation_id": check.id,
        "readback_validation_id": proof.id,
        "candidate_id": plan.id,
        "synthetic": True,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("ref")
    parser.add_argument("arm", choices=ARMS)
    parser.add_argument("out", type=Path)
    parser.add_argument("--serial", action="store_true")
    parser.add_argument("--warm", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(mode=0o700)
    for name in ("warmup", "sample") if args.warm else ("sample",):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp) / "evidence"
            shutil.copytree(args.source, directory)
            result = solve(directory, args.ref, args.arm, 1 if args.serial else 3)
            for file in ("trace.json", "candidate.json"):
                shutil.copyfile(directory / file, args.out / (name + "-" + file))
            write(args.out / (name + ".json"), result)
            if not result["complete"]:
                return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
