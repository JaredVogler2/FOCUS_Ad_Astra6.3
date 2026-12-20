"""Resource and stage evidence for an aborted measurement, never a passing receipt."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from time import perf_counter_ns

from focus.codec import canonical_bytes, strict_loads
from focus.engine.max.optimizer import neighborhoods, repair
from focus.engine.max.optimizer.orchestrator import _budget
from focus.native import resolve_engine
from focus.simulation.benchmark_receipts import (
    PURPOSES,
    ROLES,
    STAGES,
    experiment,
    peak_rss_mb,
    provenance,
)


def error_code(exc):
    name = getattr(exc, "code", None) or (
        str(exc) if isinstance(exc, ValueError) else type(exc).__name__
    )
    return name if re.fullmatch("[A-Z][A-Z0-9_]{0,79}", name) else "BENCHMARK_FAILED"


def config(args, policy):
    return {
        "purposes": PURPOSES,
        "planning": "full",
        "engine_requested": args.engine,
        "solver": args.solver,
        "max_moves": args.max_moves if args.max_moves is not None else neighborhoods.max_moves(policy),
        "max_repairs": args.max_repairs if args.max_repairs is not None else repair.max_repairs(policy),
        "budget_seconds": {p: int(_budget(policy, p, args.budget_seconds)) for p in PURPOSES},
    }


class Progress:
    """Durable breadcrumbs outside the process that may be killed for memory."""

    def __init__(self, path: Path):
        self.path = path
        self.state = {}
        self.observed_rss_mb = 0

    def __call__(self, **updates):
        for k, v in updates.items():
            if isinstance(v, Mapping):
                self.state.setdefault(k, {}).update(v)
            else:
                self.state[k] = v
        temp = self.path.with_suffix(".writing")
        temp.write_bytes(canonical_bytes(self.state))
        temp.replace(self.path)

    def worker(self, **updates):
        self(peak_rss_mb={"scheduler": peak_rss_mb()}, **updates)

    def observe(self, rss_mb):
        self.observed_rss_mb = max(self.observed_rss_mb, rss_mb)

    def read(self):
        state = strict_loads(self.path.read_bytes()) if self.path.exists() else {}
        if self.observed_rss_mb:
            peaks = state.setdefault("peak_rss_mb", {})
            peaks["scheduler"] = max(peaks.get("scheduler") or 0, self.observed_rss_mb)
        return state


def write_failure(args, size, exc, target, started, policies):
    state = args.progress.read()
    stage = state.get("stage", "startup")
    observed = state.get("peak_rss_mb", {})
    reason = error_code(exc)
    completed = state.get("stages_ms", {})
    info = {
        "schema_version": 1,
        "kind": "benchmark_failure",
        "synthetic": True,
        "passed": False,
        "suite": args.suite,
        "aircraft": size,
        "seed": args.seed,
        "config": config(args, policies.planning),
        "engine": state.get("engine") or resolve_engine(args.engine),
        "policy": {p.policy_key: p.semantic_sha for p in (policies.planning, policies.grading)},
        "policy_ids": {p.policy_key: p.policy_id for p in (policies.planning, policies.grading)},
        "runtime_limit_seconds": args.runtime_limit,
        "elapsed_ms": (perf_counter_ns() - started) // 1_000_000,
        "stage": stage,
        "reason": reason,
        "fleet_counts": state.get("fleet_counts"),
        "stages_ms": dict.fromkeys(STAGES) | completed,
        "peak_rss_mb": dict.fromkeys(ROLES) | observed,
        "peak_rss_basis": "last observed process high-water mark",
        "validity": None,
        "decision_digest": None,
        "progress": state,
        **provenance(),
    }
    if args.suite == "released":
        info["requested_released_jobs"] = args.released_jobs
    if args.suite == "pipeline":
        info["workload"] = args.workload
        # A kill can predate the first successful RPC or browser checkpoint.
        # Record the request separately. It proves neither transport nor visibility.
        info["requested_options"] = {
            key: getattr(args, key, False) is True
            for key in ("binary_source", "observe_board", "resident_app")
        }
    if args.engine == "native":
        info["engine_basis"] = (
            "last observed worker checkpoint" if "engine" in state else "no worker dispatch confirmed"
        )
    info["experiment"] = experiment(policies.planning, info["config"])
    target = target.with_suffix(".failure.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(canonical_bytes(info))
    hardware = info["hardware"]
    details = ""
    if args.suite == "pipeline":
        details = (
            f"Workload `{args.workload}`. Requested options "
            f"`{canonical_bytes(info['requested_options']).decode()}`.\n\n"
        )
        primary = state.get("sample_failure")
        if primary and primary != reason:
            details += f"The sample first reported `{primary}` before replica cleanup.\n\n"
    target.with_suffix(".md").write_text(
        f"# Incomplete synthetic {args.suite} benchmark\n\n"
        f"The {size}-aircraft run stopped at `{stage}` with `{reason}`. "
        "There is no validated complete benchmark result. Missing measurements are null.\n\n"
        f"Commit `{info['commit']}`, dirty tree {info['dirty']}.\n\n"
        f"Runner {hardware['cpu_model']}, {hardware['vcpu']} vCPU, {hardware['ram_gb']} GiB.\n\n"
        f"Configuration `{canonical_bytes(info['config']).decode()}`.\n\n"
        f"{details}Elapsed before failure {info['elapsed_ms']} ms. See the adjacent JSON file for checkpoints.\n",
        encoding="utf-8",
    )
    return {"aircraft": size, "file": str(target), "reason": reason, "passed": False}
