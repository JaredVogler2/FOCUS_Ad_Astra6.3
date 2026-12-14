"""Measure CS722 with four times the SQL demonstration volume on a new disposable replica."""

import json
import os
import sys
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data import gap_writer
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.data.scale_fixture import SEED
from focus.data.source_store import Sources
from focus.data.sql import SqlConnectionFactory
from focus.data.sql_store import SqlStore
from focus.policy import load_policy_set
from focus.publication.signing import KeyProvider
from focus.simulation import benchmark_pipeline as audit
from focus.simulation.benchmark import _child
from focus.simulation.benchmark_failures import Progress, config
from focus.simulation.benchmark_receipts import provenance
from focus.simulation.release_window import expected
from tools import benchmark_cycle as cycle
from tools import benchmark_replica as source
from tools.benchmark_cycle import _require
from tools.load_source_replica import load

from ..board_next.audit import _proofs, _timeline

PROFILE = FleetSpec(
    aircraft=50,
    baseline_tasks=256,
    rework_tasks=160,
    release_lead_days=30,
    horizon_days=90,
    etrac_dates="complete",
    cs722_profile=True,
    rework_weights=(1, 1, 4, 4),
)
OPTIONS = {
    "size": 50,
    "solver": "off",
    "max_moves": 0,
    "budget_seconds": None,
    "engine": "native",
    "binary_source": True,
    "resident_app": True,
    "observe_board": True,
    "sample": 0,
}


def inventory(fixture):
    # For this particular profile each station has 64 standard jobs and
    # 4/4/16/16 repairs per day. The release calendar is unchanged.
    actual = fixture.inventory_summary()
    ref = expected(50, dated=True, demo=True, cs722=True)
    for line, row in zip(actual["lines"], ref["lines"], strict=True):
        _require(line["line"] == row["line"])
        for pos, (code, day, base, extra) in zip(line["stations"], row["stations"], strict=True):
            _require(
                (pos["station"], pos["load_date"], pos["baseline_jobs"], pos["rework_jobs"])
                == (code, day, 4 * base, 4 * extra)
            )
    _require(actual["all_jobs"] == actual["open_jobs"] == 4 * ref["visible_jobs"] == 11588)
    return {
        k: ref[k] * 4
        for k in (
            "lifetime_stress_jobs",
            "visible_baseline",
            "visible_rework",
            "visible_jobs",
            "station_loaded",
            "awaiting_station_load",
        )
    }


@contextmanager
def replica(root):
    target = source._target()
    fixture = build_fleet(PROFILE)
    release = inventory(fixture)
    cfg = load_settings(
        {"FOCUS_MODE": "fixture", "FOCUS_ROLE": "app", "FOCUS_RUNTIME_DIR": str(root / "runtime")}
    )
    cfg = replace(cfg, scope_key=f"{cfg.scope_key}:dense722-50-{SEED}:{uuid4().hex}:0")
    policies = load_policy_set(cfg)
    KeyProvider(replace(cfg, role="signer"), policies.planning).get()
    counts = load(target, cfg.scenario_id, fixture=fixture)
    _require(counts["master_task_list"] == 11588 and counts["econ_aircraft_mapping"] == 50)
    empty = source._certified_empty(fixture, counts)
    cut = fixture.cutoff
    del fixture
    admin = SqlStore(SqlConnectionFactory(target))
    source._rates(admin, cfg)
    with source._logins(admin, target, cfg) as stores:
        yield cfg, policies, stores, cut, empty, release, counts["etracs_active"]


def isolated(request, home, timeout, observe, *, module, env):
    if request["role"] == "source" and request["step"] == "acquire_admit" and not request.get("replay"):
        _require(module == "tools.benchmark_cycle")
        module = "evidence.30.denser_sql.compare"
    return _child(request, home, timeout, observe, module=module, env=env)


def writer():
    prior = Sources.write_and_seal

    def observed(repo, *args):
        prior(repo, *args)
        Path(os.environ["HOME"], "source-sealed").touch(exist_ok=False)

    with gap_writer.trial(), patch.object(Sources, "write_and_seal", observed):
        cycle._main()


def verify(doc):
    sample = doc["sample"]
    fleet = sample["fleet_counts"]
    _require(
        fleet
        == {
            "aircraft": 50,
            "all_jobs": 11588,
            "open_jobs": 11588,
            "people": 918,
            "virtual_people": 90,
            "phases": 25347,
            "edges": 43229,
        }
    )
    audit._check_app_reuse(sample)
    audit._check_binary_source(sample)
    audit._check_steps(sample)
    audit._check_inserts(sample)
    audit._check_timing(sample)
    audit.validate_board(sample)
    audit._check_dated(sample, {"status": "ROWS", "rows": doc["shortages"]})
    for purpose in audit.PURPOSES:
        audit._check_plan(sample, purpose, doc["config"])
    _proofs(sample, set())
    _timeline(sample)
    _require(
        sample["frozen"]["units"] > 0
        and sample["engineering"]["within_target"]
        and sample["engineering"]["display_by_shift_start"]
        and doc["seal_observed"]
    )


def run(out):
    progress = Progress(out / "progress.json")
    start = perf_counter_ns()
    with (
        TemporaryDirectory() as tmp,
        replica(Path(tmp)) as (cfg, policies, stores, cut, empty, release, shortages),
    ):
        setup = perf_counter_ns() - start
        seals = []

        def launch(request, home, timeout, observe, *, module, env):
            result = isolated(request, home, timeout, observe, module=module, env=env)
            if request["role"] == "source" and (home / "source-sealed").is_file():
                seals.append(request["step"])
            return result

        with patch.object(cycle, "_child", launch):
            sample = cycle.execute(
                cfg, policies, stores, cut, empty, runtime_limit=900, progress=progress, options=OPTIONS
            )
        _require(seals == ["acquire_admit"])
        options = config(SimpleNamespace(**OPTIONS, max_repairs=None), policies.planning)
        doc = {
            "synthetic": True,
            "config": options,
            "trial": OPTIONS,
            "seal_observed": True,
            "driver_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
            "setup_ns": setup,
            "release": release,
            "shortages": shortages,
            "sample": sample,
            **provenance(),
        }
        doc = strict_loads(canonical_bytes(doc))
        (out / "raw.json").write_bytes(canonical_bytes(doc))
        verify(doc)
        return doc


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        writer()
    else:
        print(json.dumps(run(Path(sys.argv[1])), indent=2, sort_keys=True))
