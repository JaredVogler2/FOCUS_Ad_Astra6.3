"""One full-size cold SQL observation, preserving each completed boundary on interruption."""

import sys
from contextlib import contextmanager
from pathlib import Path
from shutil import disk_usage
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from types import SimpleNamespace
from unittest.mock import patch

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.scale_fixture import CUTOFF, SEED
from focus.pipeline_status import step_budgets
from focus.simulation import benchmark_pipeline as checks
from focus.simulation.benchmark_failures import Progress, config, error_code
from focus.simulation.benchmark_receipts import PURPOSES, experiment, provenance
from focus.simulation.released_fleet import expected_window
from tools import benchmark_cycle as cycle
from tools.benchmark_cycle import _require
from tools.benchmark_replica import replica

from ..pull_to_display import timeline
from ..verified_refresh.scope import fixed_scope

LIMIT = 14400
VOLUME = 135000
FLEET = "released-135000_50"
OPTIONS = {
    "sample": 0,
    "engine": "native",
    "solver": "off",
    "size": 50,
    "budget_seconds": None,
    "max_moves": None,
    "max_repairs": None,
    "observe_board": True,
}


def save(path, data):
    with path.open("xb") as stream:
        stream.write(canonical_bytes(data))


@contextmanager
def observe(out):
    launch, call = cycle._child, cycle._call

    def child(request, home, timeout, observe, *, module, env):
        _require(module == "tools.benchmark_cycle")
        if request["role"] == "source" and request["step"] == "acquire_admit":
            module = "evidence.30.released_fleet.observe_source"
        elif request["role"] == "reader":
            _require(request["step"] in ("board_display", "display"))
            module = "evidence.30.board_time.compare"
        return launch(request, home, timeout, observe, module=module, env=env)

    def record(store, role, payload, *args, **kwargs):
        result = call(store, role, payload, *args, **kwargs)
        step = payload["step"]
        if "error" not in result:
            data = result["data"]
            if step == "acquire_admit":
                save(out / "pull.json", data.pop("observed_pull"))
            if role == "reader" and step in ("board_display", "display"):
                # Even a completed visible frame is provisional until the full audit returns.
                save(out / (step + ".json"), {"verified_cycle": False, "frame": data})
        return result

    with patch.object(cycle, "_child", child), patch.object(cycle, "_call", record):
        yield


def verify(doc):
    sample = doc["sample"]
    options = doc["config"]
    _require(doc["synthetic"] is True and not doc["dirty"] and doc["options"] == OPTIONS)
    _require(
        doc["fleet"] == FLEET and doc["seed"] == SEED and doc["release"] == expected_window(VOLUME)
    )
    _require(doc["experiment"]["mode"] == "POLICY_DEFAULTS" and not doc["experiment"]["overrides"])
    _require(
        options["max_moves"] == 400
        and options["max_repairs"] == 20
        and options["planning"] == "full"
        and options["engine_requested"] == "native"
        and options["solver"] == "off"
    )
    _require(
        sample["sample"] == 0
        and sample["paired_input_reuse"]
        and "app_reuse" not in sample
        and not sample["recovered"]
    )
    counts = sample["fleet_counts"]
    _require(counts["open_jobs"] == counts["all_jobs"] == VOLUME and counts["aircraft"] == 50)
    _require(
        checks._check_scopes(
            {"samples": [sample], "fleet_counts": counts, "fleet": FLEET, "seed": SEED}, 3
        )
    )
    checks._validity(sample["validity"])
    checks._check_acquisition(sample, doc["step_budgets"])
    checks._check_steps(sample)
    checks._check_inserts(sample)
    receipts = sample["receipts"]
    admission = receipts["acquire_admit"]
    pull = doc["pull"]
    feeds = pull["feeds"]
    _require(pull["first_pull_utc"] == admission["first_pull_utc"] and len(feeds) == 46)
    _require(
        feeds["master_task_list"][0] == VOLUME == admission["datasets"]["master_task_list"]["rows"]
    )
    _require(
        admission["snapshot_id"] == "SNP-" + admission["snapshot_sha"]
        and not admission["readiness_gaps"].get("SOURCE_ROW_INVALID")
    )
    census = admission["census"]
    _require(
        census["rows"] == sum(census["dispositions"].values()) == VOLUME
        and census["lines"] == 50
        and not census["duplicate_rows"]
        and not census["dispositions"].get("QUARANTINED")
        and not census["dispositions"].get("EXCLUDED")
    )
    for purpose in PURPOSES:
        checks._check_plan(sample, purpose, options)
    checks._check_dated(sample, admission["datasets"]["etracs_active"])
    frozen = sample["frozen"]
    signed = receipts["sign_accept_executable"]
    _require(
        frozen["units"] == signed["units"] > 0
        and frozen["goals"] == signed["goals"] > 0
        and checks._digest(frozen["goals_sha"])
    )
    summary = timeline._sample(doc, sample, "cold")
    summary["source_rows_sha"] = content_sha256(feeds)
    return summary


def run(out):
    started = perf_counter_ns()
    initial = provenance()
    _require(not initial["dirty"])
    progress = Progress(out / "progress.json")
    initial.update(
        synthetic=True, seed=SEED, fleet=FLEET, options=OPTIONS, observer_limit_seconds=LIMIT
    )
    save(out / "checkout.json", initial)

    def tick(**updates):
        free = disk_usage(out).free
        progress(
            **updates,
            free_bytes=free,
            min_free_bytes=min(free, progress.state.get("min_free_bytes", free)),
        )

    tick(stage="prepare_replica")
    release = {}
    try:
        with (
            TemporaryDirectory() as tmp,
            fixed_scope(),
            replica(
                Path(tmp), 50, SEED, release=release, dated=True, cs722=True, released_jobs=VOLUME
            ) as prepared,
        ):
            cfg, policies, stores, cut, empty = prepared
            _require(cut == CUTOFF and release == expected_window(VOLUME))
            planning = policies.planning
            settings = config(SimpleNamespace(**OPTIONS), planning)
            meta = dict(
                **initial,
                release=release,
                config=settings,
                policies={p.policy_key: p.semantic_sha for p in (planning, policies.grading)},
                step_budgets=dict(step_budgets(planning)),
                experiment=experiment(planning, settings),
                setup_ns=perf_counter_ns() - started,
            )
            _require(meta["experiment"]["mode"] == "POLICY_DEFAULTS")
            save(out / "input.json", meta)
            with observe(out):
                sample = cycle.execute(
                    cfg,
                    policies,
                    stores,
                    cut,
                    empty,
                    runtime_limit=LIMIT,
                    progress=tick,
                    options=dict(OPTIONS),
                )
            doc = {
                **meta,
                "sample": sample,
                "pull": strict_loads((out / "pull.json").read_bytes()),
                "elapsed_ns": perf_counter_ns() - started,
            }
            save(out / "raw.json", doc)
        tick(stage="independent_review")
        summary = verify(strict_loads((out / "raw.json").read_bytes()))
        save(out / "verified.json", summary)
        tick(stage="checked")
    except Exception as exc:
        save(
            out / "failure.json",
            dict(
                **initial,
                failed=True,
                validity=None,
                reason=error_code(exc),
                progress=progress.read(),
                elapsed_ns=perf_counter_ns() - started,
            ),
        )
        raise


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    folder.mkdir(mode=0o700)
    run(folder)
