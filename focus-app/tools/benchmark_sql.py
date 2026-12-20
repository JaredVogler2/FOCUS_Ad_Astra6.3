"""Drive one synthetic size on a freshly installed disposable SQL replica.

The parent owns receipt validation. This installer may use the disposable SA
credential. benchmark_cycle provides each worker only its own restricted login.
"""

from __future__ import annotations

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.simulation.benchmark_failures import Progress, error_code
from focus.simulation.released_fleet import SQL_WORKLOADS
from tools.benchmark_cycle import execute
from tools.benchmark_replica import replica, sample_config


def measure(options):
    started = perf_counter_ns()
    path = Path(options["progress"])
    progress = Progress(path)
    progress(stage="prepare_replica")
    samples = []
    completed = []
    workload = options.get("workload", "production")
    if workload not in (
        "production",
        "staggered",
        "dated",
        "dated-demo",
        "dated-722",
        "dated-722-demo",
        *SQL_WORKLOADS,
    ):
        raise ValueError("BENCHMARK_INVALID")
    release = {}
    kwargs = {}
    if workload != "production":
        kwargs = {"release": release, "dated": workload != "staggered"}
        if workload in ("dated-722", "dated-722-demo"):
            kwargs["cs722"] = True
        if workload in ("dated-demo", "dated-722-demo"):
            kwargs["demo"] = True
        if workload in SQL_WORKLOADS:
            kwargs.update(cs722=True, released_jobs=SQL_WORKLOADS[workload])
    with (
        TemporaryDirectory(dir=path.parent) as root,
        replica(Path(root), options["size"], options["seed"], **kwargs) as (
            cfg,
            policies,
            stores,
            cut,
            empty,
        ),
    ):
        setup_ms = (perf_counter_ns() - started) // 1_000_000
        policy = {p.policy_key: p.semantic_sha for p in (policies.planning, policies.grading)}
        if policy != options["policy"]:
            raise ValueError("POLICY_MISMATCH")
        for sample in range(3):
            progress = Progress(path)
            progress(
                stage="prepare_cycle",
                sample=sample,
                setup_ms=setup_ms,
                completed_samples=completed,
                **({"replica_released_jobs": release["visible_jobs"]} if release else {}),
            )
            current = sample_config(cfg, sample)
            params = {k: options[k] for k in ("size", "solver", "max_moves", "budget_seconds")}
            params["engine"] = options.get("engine", "python")
            if options.get("binary_source") is True:
                params["binary_source"] = True
            if options.get("resident_app") is True:
                params["resident_app"] = True
            if options.get("observe_board") is True:
                params["observe_board"] = True
            try:
                output = execute(
                    current,
                    policies,
                    stores,
                    cut,
                    empty,
                    runtime_limit=options["runtime_limit"],
                    progress=progress,
                    options=dict(params, sample=sample),
                )
            except Exception as exc:
                # An interrupted transaction can also prevent SQL login cleanup.
                # Preserve the original bounded code before leaving the replica.
                progress(sample_failure=error_code(exc))
                raise
            samples.append(output)
            completed.append(
                {
                    "sample": sample,
                    "total_ms": output["total_ms"],
                    "peak_rss_mb": output["peak_rss_mb"],
                    "window": output["window"],
                    "engineering": output["engineering"],
                    "decision_digest": output["decision_digest"],
                    "sample_sha": content_sha256(output),
                }
            )
            progress(stage="sample_complete", sample=sample, completed_samples=completed)
    progress(stage="receipt")
    return {
        "setup_ms": setup_ms,
        "elapsed_ms": (perf_counter_ns() - started) // 1_000_000,
        "samples": samples,
        **({"release_window": release} if kwargs else {}),
    }


def main():
    try:
        result = measure(strict_loads(sys.stdin.buffer.read()))
    except Exception as exc:  # noqa: BLE001 - SQL errors can contain the login or a host
        result = {"error": error_code(exc)}
    sys.stdout.buffer.write(canonical_bytes(result))


if __name__ == "__main__":
    main()
