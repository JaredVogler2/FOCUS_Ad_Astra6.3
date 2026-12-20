"""Full search and publication on a dated 50-line demo. One fresh SQL restore per arm."""

import argparse
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from types import SimpleNamespace
from unittest.mock import patch

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.scale_fixture import CUTOFF, SEED
from focus.pipeline_status import step_budgets
from focus.simulation import benchmark_pipeline as checks
from focus.simulation.benchmark_failures import Progress, config
from focus.simulation.benchmark_receipts import PURPOSES, experiment, provenance
from tools import benchmark_cycle as cycle
from tools.benchmark_cycle import _require
from tools.benchmark_replica import replica

from ..pull_to_display import timeline
from ..verified_refresh.scope import fixed_scope
from .prepare import stable_network

ARMS = ("isolated", "resident", "templates")


@contextmanager
def observers(counts):
    launch, ordinary, resident = cycle._child, cycle._call, cycle.AppSession.call

    def child(request, home, timeout, observe, *, module, env):
        _require(module == "tools.benchmark_cycle")
        if request["role"] == "reader":
            _require(request["step"] in ("board_display", "display"))
            module = "evidence.30.board_time.compare"
        else:
            module = "evidence.30.resident_cut.observe"
        return launch(request, home, timeout, observe, module=module, env=env)

    def receive(handler):
        def call(store, role, payload, *args, **kwargs):
            result = handler(store, role, payload, *args, **kwargs)
            name = payload["step"]
            _require(name not in counts)
            if "error" in result:
                # No exception strings, login, request or source rows in this diagnostic.
                counts[name] = {"error": result["error"], "frames": result.get("frames", [])}
            elif role != "reader":
                counts[name] = result["data"].pop("outside_receipt")
            return result

        return call

    def buffered(session, *args, **kwargs):
        return receive(resident.__get__(session))(*args, **kwargs)

    with (
        patch.object(cycle, "_child", child),
        patch.object(cycle, "_call", receive(ordinary)),
        patch.object(cycle.AppSession, "module", "evidence.30.resident_cut.app"),
        patch.object(cycle.AppSession, "call", buffered),
    ):
        yield


def verify(doc):
    s = doc["sample"]
    _require(doc["synthetic"] and doc["arm"] in ARMS and not doc["dirty"])
    _require(doc["experiment"]["mode"] == "POLICY_DEFAULTS" and not doc["experiment"]["overrides"])
    _require(doc["config"]["max_moves"] == 400 and doc["config"]["max_repairs"] == 20)
    _require(
        s["paired_input_reuse"]
        and s["fleet_counts"]["aircraft"] == 50
        and s["fleet_counts"]["all_jobs"] == 2897
    )
    _require(
        s["validity"]["valid"] and s["validity"]["violations"] == s["validity"]["required_skips"] == 0
    )
    checks._check_acquisition(s, doc["step_budgets"])
    checks._check_steps(s)
    checks._check_inserts(s)
    for purpose in PURPOSES:
        checks._check_plan(s, purpose, doc["config"])
    if doc["arm"] != "isolated":
        checks._check_app_reuse(s)
    else:
        _require("app_reuse" not in s)
    data = doc["observations"]
    origin = data["acquire_admit"]["producer"]
    _require(len(origin["current_feeds"]) == 46 and origin["prior"]["entries"] > 0)
    if doc["arm"] == "templates":
        _require(origin["target"]["hits"] > 0 and not origin["target"]["evicted"])
    else:
        _require(origin["target"] is None)
    _require(data["schedule_executable"]["calls"]["rebuilds"] == 1)
    summary = timeline._sample(doc, s, doc["arm"])
    summary["source_rows_sha"] = content_sha256(origin["current_feeds"])
    return summary


def study(arm, out):
    progress = Progress(out / "progress.json")
    progress(stage="prepare")
    counts = {}
    origin = provenance()
    _require(not origin["dirty"] and arm in ARMS)
    started = perf_counter_ns()
    release = {}
    try:
        with (
            TemporaryDirectory() as tmp,
            stable_network(),
            fixed_scope(),
            replica(
                Path(tmp), 50, SEED, release=release, dated=True, cs722=True, demo=True
            ) as prepared,
        ):
            cfg, policies, stores, cut, empty = prepared
            _require(cut == CUTOFF)
            args = SimpleNamespace(
                engine="native", max_moves=None, max_repairs=None, budget_seconds=None, solver="off"
            )
            planning = policies.planning
            settings = config(args, planning)
            setup_ns = perf_counter_ns() - started
            options = {
                "sample": 0,
                "engine": "native",
                "solver": "off",
                "size": 50,
                "budget_seconds": None,
                "max_moves": None,
                "observe_board": True,
                "resident_app": arm != "isolated",
                "template_arm": arm == "templates",
            }
            with observers(counts):
                sample = cycle.execute(
                    cfg,
                    policies,
                    stores,
                    cut,
                    empty,
                    runtime_limit=1800,
                    progress=progress,
                    options=options,
                )
        doc = {
            **origin,
            "arm": arm,
            "synthetic": True,
            "seed": SEED,
            "fleet": "dated-722-demo_50",
            "release": release,
            "sample": sample,
            "observations": counts,
            "config": settings,
            "policies": {p.policy_key: p.semantic_sha for p in (planning, policies.grading)},
            "step_budgets": dict(step_budgets(planning)),
            "experiment": experiment(planning, settings),
            "setup_ns": setup_ns,
            "elapsed_ns": perf_counter_ns() - started,
        }
        raw = canonical_bytes(doc)
        (out / "raw.json").write_bytes(raw)
        result = verify(strict_loads(raw))
        (out / "verified.json").write_bytes(canonical_bytes(result))
        progress(stage="checked")
    finally:
        (out / "calls.json").write_bytes(canonical_bytes(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arm", choices=ARMS)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir()
    study(args.arm, args.out)
