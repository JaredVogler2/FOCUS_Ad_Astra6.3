"""One larger released cut through both authorized views, with a 20 minute outer timeout."""

import json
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
from focus.simulation.benchmark_failures import Progress, config
from focus.simulation.benchmark_receipts import provenance
from tools import benchmark_cycle as cycle
from tools.benchmark_cycle import _require

from ..denser_sql import compare as base
from ..repeat_sql.compare import evidence
from ..stage_sql import compare as stage

PROFILE = replace(base.PROFILE, baseline_tasks=512, rework_tasks=320)
OPTIONS = dict(stage.OPTIONS, trial_gc=70000)
HERE = Path(__file__).resolve().parent


def inventory(fixture):
    actual = fixture.inventory_summary()
    ref = base.expected(50, dated=True, demo=True, cs722=True)
    for line, row in zip(actual["lines"], ref["lines"], strict=True):
        _require(line["line"] == row["line"])
        for pos, (code, day, count, extra) in zip(line["stations"], row["stations"], strict=True):
            _require(
                (pos["station"], pos["load_date"], pos["baseline_jobs"], pos["rework_jobs"])
                == (code, day, 8 * count, 8 * extra)
            )
    _require(actual["all_jobs"] == actual["open_jobs"] == 8 * ref["visible_jobs"] == 23176)
    return {
        key: 8 * ref[key]
        for key in (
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
    target = base.source._target()
    fixture = base.build_fleet(PROFILE)
    release = inventory(fixture)
    cfg = base.load_settings(
        {"FOCUS_MODE": "fixture", "FOCUS_ROLE": "app", "FOCUS_RUNTIME_DIR": str(root / "runtime")}
    )
    cfg = replace(cfg, scope_key=f"{cfg.scope_key}:double722-50-{base.SEED}:{uuid4().hex}:0")
    policies = base.load_policy_set(cfg)
    base.KeyProvider(replace(cfg, role="signer"), policies.planning).get()
    counts = base.load(target, cfg.scenario_id, fixture=fixture)
    _require(
        counts["master_task_list"] == release["visible_jobs"] and counts["econ_aircraft_mapping"] == 50
    )
    empty = base.source._certified_empty(fixture, counts)
    cut = fixture.cutoff
    del fixture
    admin = base.SqlStore(base.SqlConnectionFactory(target))
    base.source._rates(admin, cfg)
    with base.source._logins(admin, target, cfg) as stores:
        yield cfg, policies, stores, cut, empty, release, counts["etracs_active"]


def hashes():
    root = HERE.parents[2]
    paths = [
        Path(__file__).resolve(),
        Path(base.__file__),
        Path(stage.__file__),
        HERE.parent / "repeat_sql/compare.py",
        *(
            root / "tools" / f"benchmark_{name}.py"
            for name in ("cycle", "session", "stager", "replica")
        ),
    ]
    return {str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest() for p in paths}


def run(out):
    progress = Progress(out / "progress.json")
    origin, files = provenance(), hashes()
    start = perf_counter_ns()
    with TemporaryDirectory() as tmp, replica(Path(tmp)) as prepared:
        cfg, policies, stores, cut, empty, release, shortages = prepared
        setup = perf_counter_ns() - start
        seals = []

        def launch(request, home, timeout, observe, *, module, env):
            result = base.isolated(request, home, timeout, observe, module=module, env=env)
            if request["role"] == "source" and (home / "source-sealed").is_file():
                seals.append(request["step"])
            return result

        with patch.object(cycle, "_child", launch):
            sample = cycle.execute(
                cfg,
                policies,
                stores,
                cut,
                empty,
                runtime_limit=1200,
                progress=progress,
                options=OPTIONS,
            )
        _require(seals == ["acquire_admit"] and files == hashes())
        doc = {
            "synthetic": True,
            "driver_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
            "harness": files,
            "setup_ns": setup,
            "trial": OPTIONS,
            "release": release,
            "shortages": shortages,
            "config": config(SimpleNamespace(**OPTIONS, max_repairs=None), policies.planning),
            "seal_observed": True,
            "sample": sample,
            **origin,
        }
        doc = strict_loads(canonical_bytes(doc))
        (out / "raw.json").write_bytes(canonical_bytes(doc))
        doc["external_readback"] = evidence(stores["reader"], cfg.scope_key, sample)
        for purpose in base.audit.PURPOSES:
            base.audit._check_plan(doc["sample"], purpose, doc["config"])
        base.audit.validate_board(doc["sample"])
        base.audit._check_dated(doc["sample"], {"status": "ROWS", "rows": shortages})
        base._proofs(doc["sample"], set())
        return doc


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1])), indent=2, sort_keys=True))
