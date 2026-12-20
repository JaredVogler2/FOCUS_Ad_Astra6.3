"""Run under run.sh with a new output directory and the dedicated disposable replica."""

import sys
import traceback
from contextlib import contextmanager
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from types import SimpleNamespace
from unittest.mock import patch

from focus.codec import strict_loads
from focus.pipeline_status import step_budgets
from focus.simulation.benchmark_failures import Progress, config, error_code
from focus.simulation.benchmark_receipts import experiment, provenance
from tools import benchmark_cycle as cycle
from tools.benchmark_cycle import _require

from ..released_fleet.extended import LIMIT, OPTIONS, save
from .orders import NORMAL, RECOVERY
from .replica import advance, replica
from .scenario import CUTOFF, NEXT, PILOT, PRIMARY, SCENARIOS
from .verify import compare, history, verify


@contextmanager
def observe(out, study, heads):
    launch, call = cycle._child, cycle._call

    def child(request, home, timeout, observe, *, module, env):
        _require(module == "tools.benchmark_cycle")
        if request["role"] == "source":
            request["study"] = study
            module = "evidence.30.shift_refresh.worker"
        elif request["role"] == "app" and request["step"] in ("audit", "board_dispatch"):
            request["prior"] = heads
            module = "evidence.30.shift_refresh.worker"
        elif request["role"] == "reader":
            module = "evidence.30.shift_refresh.reader"
        return launch(request, home, timeout, observe, module=module, env=env)

    def record(store, role, payload, *args, **kwargs):
        result = call(store, role, payload, *args, **kwargs)
        if "error" in result:
            save(
                out / "failed_step.json",
                {"step": payload["step"], "error": result["error"], "where": result.get("where")},
            )
        elif role == "reader":
            save(out / (payload["step"] + ".json"), {"verified_cycle": False, "frame": result["data"]})
        elif role == "source":
            save(out / "source.json", result["data"])
        return result

    with patch.object(cycle, "_child", child), patch.object(cycle, "_call", record):
        yield


def measure(root, state, env, identity, empty, scenario, arm, base=None):
    out = root / (scenario + "-" + arm)
    out.mkdir()
    cfg, policies, stores = env
    prior = scenario == "prior"
    study = {
        "arm": arm,
        "scenario": scenario,
        "jobs": identity["jobs"],
        "root": str(state),
        "previous": None if prior else base["previous"],
    }
    progress = Progress(out / "progress.json")
    settings = config(SimpleNamespace(**OPTIONS), policies.planning)
    settings["planning"] = "full" if prior else "auto"
    meta = {
        **identity,
        "scenario": scenario,
        "arm": arm,
        "options": OPTIONS,
        "config": settings,
        "policies": {p.policy_key: p.semantic_sha for p in (policies.planning, policies.grading)},
        "experiment": experiment(policies.planning, settings),
        "step_budgets": dict(step_budgets(policies.planning)),
        "base": base,
    }
    save(out / "meta.json", meta)
    print(scenario, arm, "started", flush=True)
    try:
        with observe(out, study, None if prior else base["heads"]):
            sample = cycle.execute(
                cfg,
                policies,
                stores,
                CUTOFF if prior else NEXT,
                empty,
                runtime_limit=LIMIT,
                progress=progress,
                options=dict(OPTIONS),
            )
        save(out / "raw.json", {**meta, "sample": sample})
        progress(stage="review")
        doc = strict_loads((out / "raw.json").read_bytes())
        summary = verify(doc)
        save(out / "verified.json", summary)
        progress(stage="checked")
        print(scenario, arm, "checked", summary["timeline"]["lead"]["elapsed_us"], flush=True)
        return summary, history(doc["sample"])
    except Exception as exc:  # noqa: BLE001 - redact private child data
        save(
            out / "failure.json",
            {
                "failed": True,
                "reason": error_code(exc),
                "stage": progress.read(),
                "where": [
                    [Path(f.filename).name, f.lineno]
                    for f in traceback.extract_tb(exc.__traceback__)[-5:]
                ],
            },
        )
        print(scenario, arm, "failed", error_code(exc), flush=True)
        return None, None


def run(root, jobs):
    started = perf_counter_ns()
    root.mkdir(mode=0o700)
    info = provenance()
    _require(jobs in (PILOT, PRIMARY) and info["dirty"] is False)
    info.update(synthetic=True, jobs=jobs, fleet=f"shift-{jobs}_50", observer_limit_seconds=LIMIT)
    save(root / "checkout.json", info)
    failures, comparisons = [], []
    with TemporaryDirectory() as tmp, replica(Path(tmp), jobs) as prepared:
        cfg, policies, stores, empty, db = prepared
        env = cfg, policies, stores
        state = Path(tmp) / "previous"
        state.mkdir(mode=0o700)
        save(
            root / "replica.json", {"synthetic_origin_setup_us": (perf_counter_ns() - started) // 1000}
        )
        _, base = measure(root, state, env, info, empty, "prior", "prior")
        _require(base is not None, "PRIOR_SHIFT_UNVERIFIED")
        db.save("prior")
        for scenario in SCENARIOS[1:]:
            before = perf_counter_ns()
            db.restore("prior")
            empty = advance(cfg, jobs, scenario)
            db.save(scenario)
            save(
                root / (scenario + "-origin.json"),
                {"reset_generate_backup_us": (perf_counter_ns() - before) // 1000},
            )
            control = None
            for arm in (*NORMAL, RECOVERY):
                before = perf_counter_ns()
                db.restore(scenario)
                with TemporaryDirectory(dir=tmp) as run_dir:
                    trial = copytree(state, Path(run_dir) / "copy")
                    save(
                        root / (scenario + "-" + arm + "-reset.json"),
                        {"reset_prior_us": (perf_counter_ns() - before) // 1000},
                    )
                    row, _ = measure(root, trial, env, info, empty, scenario, arm, base)
                if row is None:
                    failures.append([scenario, arm])
                elif arm == "full":
                    control = row
                elif control is not None:
                    comparison = compare(control, row)
                    comparisons.append(comparison)
                    save(root / (scenario + "-" + arm + "-comparison.json"), comparison)
    save(root / "comparisons.json", {"observations": comparisons, "failures": failures})
    _require(
        not failures and len(comparisons) == 6 and all(not r["differences"] for r in comparisons),
        "INCOMPLETE_SHIFT_COMPARISON",
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]), int(sys.argv[2]))
