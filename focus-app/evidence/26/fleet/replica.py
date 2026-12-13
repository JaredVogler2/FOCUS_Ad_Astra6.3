"""Generate the bounded dynamic workload and isolate workers in a fresh local SQL instance."""

from __future__ import annotations

import os
import secrets
from contextlib import contextmanager
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from shutil import copytree
from time import perf_counter_ns
from uuid import uuid4

from focus.codec import canonical_bytes, strict_loads
from focus.config import Secret
from focus.data.registry import REGISTRY
from focus.data.sql import SqlConnectionFactory
from focus.data.sql_store import SqlStore
from focus.economics.rate_table_store import RateTableStore
from focus.orchestration import PLAN_STEPS
from focus.simulation.production_workload import WorkloadProfile
from tests.integration.test_rate_table_sql import _load
from tests.sql.test_pipeline_grants import _ROLES
from tools.load_source_replica import load

dynamic = import_module("evidence.20.dynamic.source")
base = import_module("evidence.20.fleet.trial")
PROFILE = WorkloadProfile(60, 40, open_rework_percent=100)
LINES = 50
ROLE_NAMES = {step.role: _ROLES[step.role] for step in PLAN_STEPS} | {"reader": "focus_app_reader"}


def prepare(root: Path, *, rotate=0):
    cfg, policies, files, cuts = base.base.setup(root / "runtime")
    fx = dynamic.source(LINES, PROFILE, policies.planning, rotate=rotate)
    assert fx.cutoff == cuts[0] and len(fx.datasets) == 45
    directory = root / "fixtures" / "inputs" / cfg.scenario_id
    fx.write(directory)
    progress = {
        (r["LINE_NUMBER"], r["SOI"]): r["REMAINING_ELAPSED_MINUTES"]
        for r in fx.datasets["work_progress"]["rows"]
    }
    return replace(cfg, app_root=root), policies, files, cuts[0], progress


@contextmanager
def _logins(admin, target):
    """Per-role SQL logins. Only setup and teardown use the disposable administrator."""
    names = {role: "trial26_" + uuid4().hex for role in ROLE_NAMES}
    stores = {}
    with admin.transaction() as cursor:
        for role, name in names.items():
            secret = secrets.token_hex(32) + "Mj7!"
            cursor.execute(f"CREATE LOGIN [{name}] WITH PASSWORD=%s", (secret,))
            cursor.execute(
                f"CREATE USER [{name}] FOR LOGIN [{name}]; "
                f"ALTER ROLE [{ROLE_NAMES[role]}] ADD MEMBER [{name}]"
            )
            config = replace(target, sql_user=name, sql_password=Secret(secret))
            stores[role] = SqlStore(SqlConnectionFactory(config), admin.catalog)
    try:
        for role, store in stores.items():
            with store.transaction() as cursor:
                cursor.execute(
                    "SELECT USER_NAME(),IS_SRVROLEMEMBER('sysadmin'),IS_MEMBER('db_owner'),"
                    "IS_ROLEMEMBER(%s)",
                    (ROLE_NAMES[role],),
                )
                assert cursor.fetchone() == (names[role], 0, 0, 1)
        yield stores
    finally:
        with admin.transaction() as cursor:
            for name in names.values():
                cursor.execute(f"DROP USER [{name}]; DROP LOGIN [{name}]")


@contextmanager
def replica(cfg, cut, *, reuse=False):
    if os.environ.get("FOCUS_CONTRACT_SQL") != "1" or not os.environ.get("SQLCMD", "").startswith(
        "docker --host=unix:///var/run/docker.sock exec -i "
    ):
        raise ValueError("DISPOSABLE_REPLICA_REQUIRED")
    target = import_module("evidence.04.rehearse").settings(os.environ)
    copytree(target.app_root / "schema", cfg.app_root / "schema")
    if not reuse:
        counts = load(replace(target, app_root=cfg.app_root, env="test"), cfg.scenario_id)
        assert counts["master_task_list"] == LINES * (PROFILE.baseline_tasks + PROFILE.rework_tasks)
        base.progress("replica populated", sum(counts.values()), "rows")
    cfg = replace(cfg, scope_key=cfg.scope_key + ":" + uuid4().hex)
    admin = SqlStore(SqlConnectionFactory(target))
    rates = RateTableStore(admin)
    table = _load(rates, cfg.scope_key)
    assert rates.activate(cfg.scope_key, table.rate_table_id, 0, "D-31") == 1
    with _logins(admin, target) as stores:
        # The producer must certify every intentionally empty SOURCE relation,
        # including optional labor and reference feeds. Missing receipts block dispatch.
        clock = base.TrialClock(cut)
        first = clock.now()
        entries = []
        with stores["source"].transaction() as cursor:
            for name, spec in sorted(REGISTRY.items()):
                if spec.layer != "SOURCE":
                    continue
                fixture = cfg.app_root / "fixtures/inputs" / cfg.scenario_id / (name + ".json")
                doc = strict_loads(fixture.read_bytes())
                if doc["rows"]:
                    continue
                assert doc["receipt"]["certified_empty"]
                relation = stores["source"].resolve(spec.source_object)
                cursor.execute(f"SELECT COUNT_BIG(*) FROM {relation}")
                assert cursor.fetchone() == (0,)
                entries.append(
                    {"dataset": name, "extraction_instant_utc": cut, "status": "PUBLISHED", "rows": 0}
                )
        assert len(entries) == 11
        path = cfg.app_root / "stage.json"
        path.write_bytes(
            canonical_bytes(
                {
                    "extraction_instant_utc": cut,
                    "datasets": entries,
                    "first_pull_utc": first,
                    "duration_seconds": f"{(perf_counter_ns() - clock.start) / 1_000_000_000:.6f}",
                }
            )
        )
        yield cfg, stores, clock, path
