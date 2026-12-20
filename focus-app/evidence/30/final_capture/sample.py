"""One clean-process worker observation. All timing probes are outside the receipt."""

import os
import sys
from collections import Counter
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from types import SimpleNamespace
from unittest.mock import patch

from focus import plan_wire
from focus.codec import canonical_bytes, content_sha256
from focus.engine import schedule_cli as cli
from focus.engine.final_capture import FinalCapture
from focus.engine.max.optimizer import orchestrator
from focus.engine.projections import decision_digest
from focus.simulation.benchmark_failures import config, error_code
from focus.simulation.benchmark_receipts import experiment, peak_rss_mb, provenance
from focus.validation import plan as check
from tests.integration.validator_cases import prepare

CAP = 32 << 20
GUARD = 300


def require(ok):
    if not ok:
        raise ValueError("INCOMPLETE_MEASUREMENT")


@contextmanager
def measure(plans, arm, metrics):
    totals = Counter()
    calls = Counter()
    sizes = Counter()
    metrics.update(cpu_ns=totals, calls=calls, bytes=sizes)
    launch = cli.execute_worker
    take = FinalCapture.take
    validate = orchestrator.validate
    persist = cli.persist

    def worker(services, run):
        return launch(services, run, _capture_limit=CAP if arm == "capture" else None)

    def proposed(self, *args):
        sizes["live_while_retaining_paths"] += self.length
        sizes["guard_list"] += sys.getsizeof(self.leaves) if self.leaves is not None else 0
        start = process_time_ns()
        result = take(self, *args)
        totals["take"] += process_time_ns() - start
        calls["hit" if result is not None else "fallback"] += 1
        return result

    def validate_plan(*args, **kwargs):
        diag = {}
        kind = kwargs["kind"]
        require("diagnostics" not in kwargs)
        result = validate(*args, **kwargs, diagnostics=diag)
        totals.update({kind + "/" + name: t for name, t in diag.items()})
        calls[kind] += 1
        return result

    def retained(*args, **kwargs):
        run, plan, proof = args[2:5]
        require(not kwargs.get("audit_only") and not metrics.get("winner"))
        metrics["winner"] = (plan, proof)
        calls["retained_paths"] = len(run.retained)
        return persist(*args, **kwargs)

    def timed(owner, name, label):
        original = getattr(owner, name)

        def call(*args, **kwargs):
            key = label
            if name == "_hashes":
                key += "/PATH" if "path" in args[0].receipt else "/FINAL"
            calls[key] += 1
            start = process_time_ns()
            result = original(*args, **kwargs)
            totals[key] += process_time_ns() - start
            if name == "read_candidate":
                sizes["read_candidate"] += len(result)
            elif name == "put_candidate":
                sizes["put_candidate"] += len(args[2].raw)
            return result

        return patch.object(owner, name, call)

    with ExitStack() as stack:
        stack.enter_context(patch.object(cli, "execute_worker", worker))
        stack.enter_context(patch.object(cli, "persist", retained))
        stack.enter_context(patch.object(FinalCapture, "take", proposed))
        stack.enter_context(patch.object(orchestrator, "validate", validate_plan))
        for name in ("put_candidate", "read_candidate", "record_validation", "validation"):
            stack.enter_context(timed(type(plans), name, name))
        for name in ("start", "bind"):
            stack.enter_context(timed(FinalCapture, name, name))
        stack.enter_context(timed(cli, "_hashes", "persist"))
        yield


def verify(services, cut, doc, result, metrics):
    purpose = doc["purpose"]
    plans = services.repositories.plans
    require(result["status"] == "ok")
    plan, proof = metrics.pop("winner")
    scope = cut.scope
    require(
        result["candidate_id"] == plan.id
        and proof == result["validation"] == plans.validation(scope, proof.id)
    )
    raw = plans.read_candidate(scope, plan.id)
    with BytesIO() as stream:
        payload, full = check._hashes(plan, payload_stream=stream, limit=plans.limit)
        require(
            stream.getvalue() == raw
            and payload == sha256(raw).hexdigest() == plan.sha
            and full == proof.content_sha
        )
    require(raw.startswith(plan_wire.CANDIDATE_START) == (doc["wire"] == "framed"))
    # Independent stored decode, reconstruction and validation after the worker.
    begin = perf_counter_ns()
    stored, receipt, reason = check.validate_stored(services, plan.id, persist=False)
    metrics["stored_recheck_ns"] = perf_counter_ns() - begin
    require(reason is None and receipt == proof and canonical_bytes(stored) == canonical_bytes(plan))
    require(
        proof.valid
        and proof.required_skips == 0
        and not proof.violations
        and set(proof.coverage) == set(check.REQUIRED_CHECKS)
    )
    require(
        all(
            item.required
            and (
                item.status == "CHECKED" and item.items > 0 or item.status == "VACUOUS" and item.reason
            )
            for item in proof.coverage.values()
        )
    )
    require(
        decision_digest(plan) == result["decision_digest"]
        and plan.purpose == purpose
        and plan.snapshot_id == cut.id
        and len(plan.dispositions) == len(cut.census.jobs)
    )
    require(result["max_moves"] == 400 and result["budget_seconds"] == GUARD)
    counts = metrics["calls"]
    require(
        counts["FINAL"] == 1
        and counts["PATH"] > 0
        and counts["persist/PATH"] == counts["retained_paths"] > 0
    )
    require(
        counts["hit"] + counts["persist/FINAL"] == 1
        and counts["hit"] + counts["fallback"] == int(doc["arm"] == "capture")
    )
    require(
        counts["put_candidate"] == counts["read_candidate"] == counts["retained_paths"] + 1
        and metrics["bytes"]["put_candidate"] == metrics["bytes"]["read_candidate"] >= len(raw)
    )
    if counts["hit"]:
        require(metrics["bytes"]["live_while_retaining_paths"] == len(raw))
    metrics["bytes"]["winner"] = len(raw)
    metrics["worker_stage_ms"] = result["timings_ms"]
    doc["proof"] = {
        "id": proof.id,
        "candidate": plan.id,
        "content_sha": proof.content_sha,
        "validator_version": proof.validator_version,
        "violations": len(proof.violations),
        "required_skips": proof.required_skips,
        "valid": proof.valid,
    }
    doc["fixed"] = {
        "snapshot": cut.id,
        "policy": cut.policy_id,
        "purpose": purpose,
        "assignments": len(plan.assignments),
        "duties": len(plan.duties),
        "dispositions": result["disposition_counts"],
        "objective": result["objective"],
        "commitments": result["commitment_outcomes"],
        "costs": plan.aircraft_outcomes,
        "decision_digest": result["decision_digest"],
        "coverage": proof.coverage,
        "decisions_sha": content_sha256(
            (
                plan.assignments,
                plan.duties,
                plan.dispositions,
                plan.aircraft_outcomes,
                plan.commitment_results,
                plan.objective_key,
                plan.receipt["assignment_commitments"],
            )
        ),
        "search": {
            k: result[k]
            for k in (
                "max_moves",
                "moves",
                "accepted_moves",
                "validated",
                "seed",
                "stop_reason",
                "repeatable",
                "validator_rejections",
            )
        },
        "paths": counts["retained_paths"],
    }
    doc["fixed_valid"] = result["repeatable"] and result["stop_reason"] in (
        "MOVE_LIMIT",
        "NO_IMPROVING_MOVE",
    )


def sample(folder, arm, purpose, wire):
    require(
        arm in ("reference", "capture")
        and purpose in ("EXECUTABLE", "FORECAST")
        and wire in ("ordinary", "framed")
    )
    origin = provenance()
    require(not origin["dirty"])
    record = {
        "synthetic": True,
        "hash_seed": os.environ.get("PYTHONHASHSEED"),
        "origin": origin,
        "arm": arm,
        "wire": wire,
        "purpose": purpose,
        "cap_bytes": CAP,
        "fixed_valid": False,
    }
    try:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            services, cut = prepare(root)
            options = {
                "source_run": cut.source_run_id,
                "planning": "full",
                "purpose": purpose,
                "solver_enabled": False,
                "budget_seconds": GUARD,
            }
            settings = config(
                SimpleNamespace(
                    engine="python",
                    solver="off",
                    max_moves=None,
                    max_repairs=None,
                    budget_seconds=GUARD,
                ),
                cut.policy,
            )
            record.update(
                config=settings,
                experiment=experiment(cut.policy, settings),
                jobs=len(cut.census.jobs),
                aircraft=len(cut.census.lines),
            )
            metrics = {}
            with ExitStack() as context:
                if wire == "framed":
                    context.enter_context(patch.object(plan_wire, "MIN_JOBS", 1))
                    context.enter_context(patch.object(plan_wire, "_FRAME_BYTES", 4096))
                with measure(services.repositories.plans, arm, metrics):
                    start = perf_counter_ns()
                    cpu = process_time_ns()
                    result = cli._launch(services, options)
                    metrics["worker_cpu_ns"] = process_time_ns() - cpu
                    metrics["worker_wall_ns"] = perf_counter_ns() - start
                    metrics["peak_mib"] = peak_rss_mb()
                verify(services, cut, record, result, metrics)
                metrics["through_review_ns"] = perf_counter_ns() - start
                metrics["peak_with_review_mib"] = peak_rss_mb()
                metrics["fixture_file_bytes"] = sum(
                    p.stat().st_size for p in root.rglob("*") if p.is_file()
                )
                record["measurements"] = metrics
    except Exception as exc:
        record["fixed_valid"] = False
        record["failure"] = error_code(exc)
        raise
    finally:
        with folder.open("xb") as fp:
            fp.write(canonical_bytes(record))


if __name__ == "__main__":
    sample(Path(sys.argv[1]), *sys.argv[2:])
