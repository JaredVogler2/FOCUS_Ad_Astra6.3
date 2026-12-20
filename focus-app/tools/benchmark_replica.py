"""Seed one disposable SQL Server for three independent synthetic pipeline samples.

Install the schema first with tools/disposable_sql.sh and tools/verify_sql_server.sh.
This helper never recreates a database, replaces a source or accepts a live connection.
"""

from __future__ import annotations

import os
import secrets
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from focus.config import Secret, load_settings
from focus.data.registry import planning_datasets
from focus.data.sql import SqlConnectionFactory
from focus.data.sql_store import SqlStore
from focus.economics.rate_table_store import RateTableStore
from focus.economics.rates_cli import _load
from focus.orchestration import PLAN_STEPS
from focus.policy import load_policy_set
from focus.publication.signing import KeyProvider
from tools.load_source_replica import load

_ROLE_NAMES = {
    "source": "focus_source_worker",
    "app": "focus_pipeline_worker",
    "stager": "focus_stager",
    "signer": "focus_signer",
    "retention": "focus_retention",
    "reader": "focus_app_reader",
}


def _target():
    if (
        os.environ.get("FOCUS_CONTRACT_SQL") != "1"
        or not os.environ.get("SQLCMD", "").startswith(
            "docker --host=unix:///var/run/docker.sock exec -i "
        )
        or os.environ.get("FOCUS_VERIFY_DB") != "FOCUS_VERIFY"
        or os.environ.get("FOCUS_VERIFY_PORT") != "16393"
        or not os.environ.get("FOCUS_VERIFY_PASSWORD")
    ):
        raise ValueError("DISPOSABLE_REPLICA_REQUIRED")
    return load_settings(
        {
            "FOCUS_ENV": "test",
            "FOCUS_MODE": "fixture",
            "FOCUS_SQL_DATABASE": "FOCUS_VERIFY",
            "FOCUS_SQL_HOST": "127.0.0.1",
            "FOCUS_SQL_PORT": "16393",
            "FOCUS_SQL_DRIVER": "pymssql",
            "FOCUS_SQL_USER": "sa",
            "FOCUS_SQL_PASSWORD": os.environ["FOCUS_VERIFY_PASSWORD"],
            "FOCUS_SQL_TRUST_SERVER_CERTIFICATE": "true",
            "FOCUS_SQL_READ_TIMEOUT_SECONDS": "1800",
        }
    )


def sample_config(cfg, sample: int):
    """Select sample 0 (cold), 1 or 2 (warm) without sharing any operational heads."""
    stem, _, suffix = cfg.scope_key.rpartition(":")
    if type(sample) is not int or sample not in (0, 1, 2) or suffix != "0" or cfg.mode != "fixture":
        raise ValueError("INVALID_BENCHMARK_SAMPLE")
    return replace(cfg, scope_key=f"{stem}:{sample}")


def _rates(admin, cfg):
    rates = RateTableStore(admin)
    directory = cfg.app_root / "fixtures/economics"
    for sample in range(3):
        scope = sample_config(cfg, sample).scope_key
        args = SimpleNamespace(
            scope=scope,
            activate=True,
            expected_version=0,
            effective_from=None,
            owner="synthetic benchmark",
            decision="D-31",
            key="AIRLINE-PROXY-2026-11",
            rates=directory / "airline_economic_proxy.csv",
            customers=directory / "customer_operator_map.csv",
        )
        result = _load(rates, cfg, args)
        if (
            result["version"] != 1
            or result["outcome"] != "stored"
            or not rates.verify(result["rate_table_id"])
        ):
            raise ValueError("BENCHMARK_RATE_TABLE_INVALID")


@contextmanager
def _logins(admin, target, cfg):
    if set(_ROLE_NAMES) != {step.role for step in PLAN_STEPS} | {"reader"}:
        raise ValueError("BENCHMARK_ROLE_MISMATCH")
    names = {role: "trial30_" + uuid4().hex for role in _ROLE_NAMES}
    stores = {}
    with admin.transaction() as cursor:
        for role, name in names.items():
            secret = secrets.token_hex(32) + "Mj7!"
            cursor.execute(f"CREATE LOGIN [{name}] WITH PASSWORD=%s", (secret,))
            cursor.execute(
                f"CREATE USER [{name}] FOR LOGIN [{name}]; "
                f"ALTER ROLE [{_ROLE_NAMES[role]}] ADD MEMBER [{name}]"
            )
            config = replace(
                target,
                role="web" if role == "reader" else role,
                runtime_dir=cfg.runtime_dir,
                scope_key=cfg.scope_key,
                sql_user=name,
                sql_password=Secret(secret),
            )
            stores[role] = SqlStore(SqlConnectionFactory(config), admin.catalog)
    try:
        for role, store in stores.items():
            with store.transaction() as cursor:
                cursor.execute(
                    "SELECT USER_NAME(),IS_SRVROLEMEMBER('sysadmin'),IS_MEMBER('db_owner'),"
                    "IS_ROLEMEMBER(%s)",
                    (_ROLE_NAMES[role],),
                )
                if cursor.fetchone() != (names[role], 0, 0, 1):
                    raise ValueError("BENCHMARK_ROLE_MISMATCH")
        yield stores
    finally:
        with admin.transaction() as cursor:
            for name in names.values():
                cursor.execute(f"DROP USER [{name}]; DROP LOGIN [{name}]")


def _certified_empty(fixture, counts):
    empty = []
    for spec in planning_datasets():
        if spec.layer == "SOURCE" and counts.get(spec.name) == 0:
            if fixture.receipt(spec.name)["certified_empty"] is not True:
                raise ValueError("EMPTY_UNCERTIFIED", spec.name)
            empty.append(spec.name)
    return tuple(sorted(empty))


@contextmanager
def replica(
    root: Path,
    size: int,
    seed: int,
    *,
    release=None,
    dated=False,
    demo=False,
    cs722=False,
    released_jobs=None,
):
    """Keep fixture seeding outside the clock. The producer confirms empties on each timed pull."""
    target = _target()
    from focus.data.fullscale_fixture import build_production_fixture

    if (demo or cs722) and (not dated or size != 50):
        raise ValueError("BENCHMARK_INVALID")
    if released_jobs is not None:
        from focus.data.fullscale_fixture import build_fleet
        from focus.data.scale_fixture import CUTOFF, SEED
        from focus.simulation.released_fleet import check_inventory, expected_window, fleet_spec

        if (
            type(size) is not int
            or type(seed) is not int
            or seed != SEED
            or not cs722
            or demo
            or release is None
        ):
            raise ValueError("BENCHMARK_INVALID")
        spec = fleet_spec(released_jobs)
        fixture = build_fleet(spec)
        if fixture.spec != spec or fixture.cutoff != CUTOFF:
            raise ValueError("RELEASE_CENSUS_MISMATCH")
        check_inventory(released_jobs, fixture.inventory_summary())
        release.update(expected_window(released_jobs))
        expected_rows = released_jobs
    elif release is None:
        if dated:
            raise ValueError("BENCHMARK_INVALID")
        fixture = build_production_fixture(size, seed=seed)
        expected_rows = size * fixture.spec.jobs_per_line
    else:
        from focus.data.fullscale_fixture import build_staggered_fixture
        from focus.simulation.release_window import verify_source

        if demo or cs722:
            from focus.data.fullscale_fixture import FleetSpec, build_fleet

            fixture = build_fleet(
                FleetSpec(
                    aircraft=size,
                    seed=seed,
                    baseline_tasks=64 if demo else 4500,
                    rework_tasks=40 if demo else 3000,
                    release_lead_days=30,
                    horizon_days=90 if demo else 120,
                    cs722_profile=True if cs722 else None,
                    rework_weights=(1, 1, 4, 4) if cs722 else None,
                    etrac_dates="complete",
                )
            )
        else:
            fixture = build_staggered_fixture(
                size, seed=seed, etrac_dates="complete" if dated else None
            )
        release.update(verify_source(fixture, dated=dated, demo=demo, cs722=cs722))
        expected_rows = release["visible_jobs"]
    cfg = load_settings(
        {"FOCUS_MODE": "fixture", "FOCUS_ROLE": "app", "FOCUS_RUNTIME_DIR": str(root / "runtime")}
    )
    # One-line staggered and dated fixtures can have identical row counts and dates.
    # Bind this opt-in profile to the pipeline identity throughout all three samples.
    profile = "dated-demo" if demo else "dated"
    if cs722:
        profile = "dated-722-demo" if demo else "dated-722"
    if released_jobs is not None:
        profile = f"released-{released_jobs}"
    marker = f":{profile}-{size}-{seed}" if dated else ""
    cfg = replace(cfg, scope_key=f"{cfg.scope_key}{marker}:{uuid4().hex}:0")
    policies = load_policy_set(cfg)
    # The fixture signer creates and verifies the private test key using its
    # normal safe path. No key bytes go into a worker config or receipt.
    KeyProvider(replace(cfg, role="signer"), policies.planning).get()
    counts = load(target, cfg.scenario_id, fixture=fixture)
    if counts["master_task_list"] != expected_rows or counts["econ_aircraft_mapping"] != size:
        raise ValueError("BENCHMARK_INVENTORY_MISMATCH")
    empty = _certified_empty(fixture, counts)
    cutoff = fixture.cutoff
    del fixture
    admin = SqlStore(SqlConnectionFactory(target))
    _rates(admin, cfg)
    with _logins(admin, target, cfg) as stores:
        yield cfg, policies, stores, cutoff, empty
