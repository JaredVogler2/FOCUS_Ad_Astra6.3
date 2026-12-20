"""One disposable SQL Server 2022. Restore the same accepted synthetic history for each arm."""

import os
import re
from contextlib import closing, contextmanager
from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4

from focus.config import load_settings
from focus.data.registry import planning_datasets
from focus.data.sql import SqlConnectionFactory
from focus.data.sql_store import SqlStore
from focus.policy import load_policy_set
from focus.publication.signing import KeyProvider
from tools.benchmark_cycle import _require
from tools.benchmark_replica import _certified_empty, _logins, _rates, _target
from tools.load_source_replica import _require_replica, _source, load

from ..reuse_sql import refresh as seeded
from ..reuse_sql.refresh import _CHANGED, _checked_rows, _receipts, _write
from .scenario import CUTOFF, NEXT, PILOT, PRIMARY, Cut


def _arm_scope(size):
    return "shift-389:lead09" if size == PILOT else f"shift-{size}"


def _guard(cfg, size):
    target = _target()
    _require_replica(target)
    _require(
        cfg.mode == "fixture"
        and cfg.scenario_id == "manufacturing_demo"
        and type(size) is int
        and size in (PILOT, PRIMARY)
        and re.fullmatch(rf"SITE=DEMO;PROGRAM=787:{_arm_scope(size)}:[0-9a-f]{{32}}:0", cfg.scope_key)
        and re.fullmatch(
            r"docker --host=unix:///var/run/docker.sock exec -i [0-9a-f]{64} /opt/mssql-tools18/bin/sqlcmd",
            os.environ.get("SQLCMD", ""),
        ),
        "DISPOSABLE_REPLICA_REQUIRED",
    )
    return target


def _prior(cur, admin, cfg, size):
    cur.execute(
        "SELECT DB_NAME(),USER_NAME(),CONVERT(int,SERVERPROPERTY('ProductMajorVersion')),@@TRANCOUNT"
    )
    _require(cur.fetchone() == ("FOCUS_VERIFY", "dbo", 16, 1))
    heads, runs, snaps = (admin.resolve("focus." + k) for k in ("SourceHead", "SourceRun", "Snapshot"))
    for table in (heads, runs, snaps):
        cur.execute(f"SELECT COUNT_BIG(*) FROM {table} WITH (TABLOCKX,HOLDLOCK)")
        _require(cur.fetchone() == (1,), "UNEXPECTED_DATABASE_CONTENT")
    cur.execute(
        f"SELECT h.ScopeKey,h.Version,r.ScopeKey,r.Mode,r.Status,r.CutoffUtc,s.Namespace,s.CensusJobs "
        f"FROM {heads} h JOIN {runs} r ON h.SourceRunId=r.SourceRunId "
        f"JOIN {snaps} s ON s.SourceRunId=r.SourceRunId"
    )
    _require(
        cur.fetchone()
        == (
            cfg.scope_key,
            1,
            cfg.scope_key,
            "FIXTURE",
            "COMPLETE",
            CUTOFF.replace(tzinfo=None),
            "FIXTURE",
            size,
        ),
        "PRIOR_SOURCE_MISMATCH",
    )
    history = admin.resolve("focus.PlanHeadHistory")
    cur.execute(f"SELECT ScopeKey,Purpose,Version FROM {history} ORDER BY Purpose")
    _require(
        list(cur) == [(cfg.scope_key, p, 1) for p in ("EXECUTABLE", "FORECAST")], "PRIOR_HEAD_MISMATCH"
    )


def _inventory(fixture, spec):
    receipt, source = _source(fixture, None, spec)
    rows = list(source)
    _require(receipt["certified_empty"] == (not rows), "INVALID_FIXTURE_FEED")
    return rows


def advance(cfg, size, scenario):
    """Create the next external business state. No application snapshot or plan is edited."""
    _require(scenario in ("quiet", "high"))
    admin = SqlStore(SqlConnectionFactory(_guard(cfg, size)))
    before, after = Cut(size, "prior"), Cut(size, scenario)
    cat = admin.catalog
    counts, changed = {}, set()
    with admin.transaction() as cur, patch.object(seeded, "_SECOND", NEXT):
        _prior(cur, admin, cfg, size)
        feeds = [s for s in planning_datasets() if s.feed_kind and s.layer != "DERIVED"]
        table = admin.resolve("focus_stage.ProducerReceipt")
        _receipts(cur, table, {s: _inventory(before, s) for s in feeds}, before)
        for spec in planning_datasets():
            if spec.layer == "DERIVED" or spec.source_object in cat.programmability:
                continue
            if spec.feed_kind:
                _require(spec.source_object in cat.landing_tables)
            else:
                _require(
                    spec.source_object in cat.source_tables
                    and spec.source_object.startswith("WEB_APP.")
                )
            old, new = (_inventory(f, spec) for f in (before, after))
            if spec.feed_kind != "SNAPSHOT" and old != new:
                changed.add(spec.name)
                _require(spec.name in _CHANGED, "UNEXPECTED_CHANGE")
            counts[spec.name] = len(new)
            _checked_rows(cur, admin.resolve(spec.source_object), spec, old)
            _write(cur, admin, table, spec, old, new, after)
            del old, new
        _receipts(cur, table, {s: _inventory(after, s) for s in feeds}, after)
        _require(changed == _CHANGED and counts["master_task_list"] == size)
        _prior(cur, admin, cfg, size)
    return _certified_empty(after, counts)


class Images:
    """VM reset for matched controls. Only restore copies this instance made during this study."""

    def __init__(self, cfg, size):
        self.cfg = cfg
        self.size = size
        self.saved = {}
        self.instance = os.environ["SQLCMD"]

    def _execute(self, statement, path):
        cfg = _guard(self.cfg, self.size)
        _require(self.instance == os.environ["SQLCMD"])
        admin = SqlConnectionFactory(replace(cfg, sql_database="master"))
        with closing(admin.connect_reader()) as conn, closing(conn.cursor()) as cur:
            cur.execute(
                "SELECT DB_NAME(),USER_NAME(),CONVERT(int,SERVERPROPERTY('ProductMajorVersion')),@@TRANCOUNT"
            )
            _require(cur.fetchone() == ("master", "dbo", 16, 0))
            cur.execute(statement, (path,))
            while cur.nextset():
                pass

    def save(self, label):
        _require(label in ("prior", "quiet", "high") and label not in self.saved)
        admin = SqlStore(SqlConnectionFactory(_guard(self.cfg, self.size)))
        with admin.transaction() as cur:
            _prior(cur, admin, self.cfg, self.size)
        path = "/var/opt/mssql/data/shift_" + uuid4().hex + ".bak"
        self._execute(
            "BACKUP DATABASE [FOCUS_VERIFY] TO DISK=%s WITH COPY_ONLY,COMPRESSION,CHECKSUM", path
        )
        self._execute("RESTORE VERIFYONLY FROM DISK=%s WITH CHECKSUM", path)
        self.saved[label] = path

    def restore(self, label):
        path = self.saved[label]
        _require(re.fullmatch(r"/var/opt/mssql/data/shift_[0-9a-f]{32}\.bak", path))
        self._execute("RESTORE DATABASE [FOCUS_VERIFY] FROM DISK=%s WITH REPLACE,CHECKSUM", path)
        admin = SqlStore(SqlConnectionFactory(_guard(self.cfg, self.size)))
        with admin.transaction() as cur:
            _prior(cur, admin, self.cfg, self.size)


@contextmanager
def replica(folder, size):
    cfg = load_settings(
        {"FOCUS_MODE": "fixture", "FOCUS_ROLE": "app", "FOCUS_RUNTIME_DIR": str(folder / "runtime")}
    )
    cfg = replace(cfg, scope_key=f"{cfg.scope_key}:{_arm_scope(size)}:{uuid4().hex}:0")
    target = _guard(cfg, size)
    policies = load_policy_set(cfg)
    KeyProvider(replace(cfg, role="signer"), policies.planning).get()
    first = Cut(size, "prior")
    counts = load(target, cfg.scenario_id, fixture=first)
    _require(counts["master_task_list"] == size and counts["econ_aircraft_mapping"] == 51)
    empty = _certified_empty(first, counts)
    del first
    admin = SqlStore(SqlConnectionFactory(target))
    _rates(admin, cfg)
    with _logins(admin, target, cfg) as stores:
        yield cfg, policies, stores, empty, Images(cfg, size)
