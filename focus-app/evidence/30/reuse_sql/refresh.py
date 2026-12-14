"""Advance just the dated one-aircraft producer fixture after its first admitted cut."""

import os
import re
from collections import Counter
from datetime import timedelta

from focus.data.fullscale_fixture import build_staggered_fixture
from focus.data.registry import planning_datasets
from focus.data.scale_fixture import CUTOFF, SEED
from focus.data.source_values import canonical_row, capture_converter, row_bytes
from focus.data.sql import SqlConnectionFactory
from focus.data.sql_store import SqlStore
from tools.benchmark_replica import _certified_empty, _target
from tools.load_source_replica import _insert_rows, _require_replica, _source, _stamp

# The only mutable WEB_APP relations in this specific pair of generated cuts.
_CHANGED = frozenset(
    {
        "master_task_list",
        "pnet_dag",
        "neo_graph_rework",
        "flow_budget",
        "cday_op_plan",
        "cs_windows",
        "buyoff_plan",
        "etracs_active",
        "soi_cert_requirements",
        "mechanic_certs",
        "person_team_map",
        "attendance_shift",
    }
)
_SECOND = CUTOFF + timedelta(days=1)
_SCENARIO = "manufacturing_demo"


def _check(ok, label):
    if not ok:
        raise ValueError("DISPOSABLE_REFRESH_MISMATCH", label)


def _guard(cfg, cut):
    _check(
        cfg.mode == "fixture"
        and cfg.scenario_id == _SCENARIO
        and cut == CUTOFF
        and SEED == 2601027
        and re.fullmatch(r"SITE=DEMO;PROGRAM=787:dated-1-2601027:[0-9a-f]{32}:0", cfg.scope_key)
        and re.fullmatch(
            r"docker --host=unix:///var/run/docker.sock exec -i [0-9a-f]{64} /opt/mssql-tools18/bin/sqlcmd",
            os.environ.get("SQLCMD", ""),
        ),
        "fixture",
    )


def _changes(name, rows):
    # B-10-00002 is an unconstrained, released 20-minute CS700 job. Times are site local.
    if name in ("master_task_list", "buyoff_plan"):
        (job,) = (
            r for r in rows if (r["LINE_NUMBER"], r["SHOP_ORDER_IDENTIFIER"]) == (1201, "B-10-00002")
        )
        _check(job["SHOP_ORDER_STATUS"] == "AVAILABLE", name)
        job["SHOP_ORDER_STATUS"] = "COMPLETE"
        if name == "master_task_list":
            job.update(ACT_START="2026-10-26T06:15:00", ACT_COMP="2026-10-26T06:35:00")
    if name == "flow_budget":
        (job,) = (r for r in rows if (r["LINE_NUMBER"], r["JOB_NUMBER"]) == (1201, "B-10-00003"))
        _check(
            (job["CRITICAL_FLOW_MINUTES"], job["TOTAL_LABOR_MINUTES"], job["TOTAL_MECHANICS"])
            == (25, 25, 1),
            name,
        )
        job.update(CRITICAL_FLOW_MINUTES=40, TOTAL_LABOR_MINUTES=40)


def _inventory(catalog, fixture):
    _check(fixture.synthetic is True and fixture.cutoff in (CUTOFF, _SECOND), "source")
    entries = {}
    for spec in planning_datasets():
        if spec.layer == "DERIVED" or spec.source_object in catalog.programmability:
            continue
        if spec.feed_kind:
            _check(
                spec.source_object in catalog.landing_tables
                and spec.feed_kind in ("SNAPSHOT", "EVENT"),
                spec.name,
            )
        else:
            _check(
                spec.source_object in catalog.source_tables
                and spec.source_object.startswith("WEB_APP."),
                spec.name,
            )
        receipt, source = _source(fixture, None, spec)
        rows = [dict(r) for r in source]
        _check(receipt["certified_empty"] == (not rows), spec.name)
        if fixture.cutoff == _SECOND:
            _changes(spec.name, rows)
        entries[spec] = rows
    return entries


def _batch(spec, second):
    if spec.feed_kind == "SNAPSHOT":
        return ("fixture-next-" if second else "fixture-") + spec.name
    return None


def _receipts(cur, table, inventory, fixture):
    expected = {}
    for spec, rows in inventory.items():
        if spec.feed_kind:
            stamp = fixture.cutoff.replace(tzinfo=None)
            batch = _batch(spec, fixture.cutoff == _SECOND)
            expected[spec.name] = (
                spec.feed_kind,
                True,
                not rows,
                batch,
                len(rows) if batch else None,
                stamp,
                "synthetic",
                _SCENARIO,
                "v1",
                stamp,
            )
    cur.execute(
        "SELECT Feed,FeedKind,Complete,CertifiedEmpty,CurrentBatchId,RowsPublished,"
        f"CoveredThroughUtc,Producer,UpstreamRevision,MappingVersion,UpdatedAtUtc FROM {table} WITH (TABLOCKX,HOLDLOCK)"
    )
    observed = {name: tuple(values) for name, *values in cur}
    _check(observed == expected, "receipts")


def _checked_rows(cur, table, spec, old, new=None):
    """Compare the complete physical population as a multiset, preserving duplicates."""
    names = [spec.physical[key] for key in spec.projection]
    if spec.feed_kind == "SNAPSHOT":
        names.append("BatchId")
    if spec.name == "scope_receipt":
        names.append("RowOrdinal")
    # On every replaceable source, a non-NULL value in an unseeded column is foreign.
    if spec.name in _CHANGED:
        names.extend(c.name for c in spec.columns if c.name not in names)
    quoted = {c.name: c.quoted for c in spec.columns}
    fields = ",".join(quoted[k] for k in names)
    width = len(spec.projection)
    convert = capture_converter()

    def key(raw, extra):
        row, issues = canonical_row(spec, raw, convert=convert)
        _check(not issues, spec.name)
        return row_bytes(row), extra

    expected = Counter()
    groups = [(old, False)]
    if new is not None:
        groups = (groups if spec.feed_kind == "SNAPSHOT" else []) + [(new, True)]
    for rows, second in groups:
        for i, row in enumerate(rows):
            extra = (None,) * (len(names) - width)
            if spec.feed_kind == "SNAPSHOT":
                extra = (
                    (_batch(spec, second), i)
                    if spec.name == "scope_receipt"
                    else (_batch(spec, second),)
                )
            expected[key(row, extra)] += 1
    cur.execute(f"SELECT {fields} FROM {table} WITH (TABLOCKX,HOLDLOCK)")
    for values in cur:
        k = key(values[:width], values[width:])
        _check(expected[k] > 0, spec.name)
        expected[k] -= 1
    _check(not any(expected.values()), spec.name)


def _head(cur, store, scope):
    cur.execute(
        "SELECT DB_NAME(),USER_NAME(),CONVERT(int,SERVERPROPERTY('ProductMajorVersion')),@@TRANCOUNT"
    )
    _check(cur.fetchone() == ("FOCUS_VERIFY", "dbo", 16, 1), "server")
    heads, runs, snaps = (store.resolve("focus." + k) for k in ("SourceHead", "SourceRun", "Snapshot"))
    for table in (heads, runs, snaps):
        cur.execute(f"SELECT COUNT_BIG(*) FROM {table} WITH (TABLOCKX,HOLDLOCK)")
        _check(cur.fetchone() == (1,), "fresh")
    cur.execute(
        f"SELECT h.ScopeKey,h.Version,r.ScopeKey,r.Mode,r.Status,r.CutoffUtc,s.Namespace,s.CensusJobs "
        f"FROM {heads} h JOIN {runs} r ON h.SourceRunId=r.SourceRunId "
        f"JOIN {snaps} s ON s.SourceRunId=r.SourceRunId"
    )
    _check(
        cur.fetchone()
        == (scope, 1, scope, "FIXTURE", "COMPLETE", CUTOFF.replace(tzinfo=None), "FIXTURE", 4688),
        "head",
    )


def _write(cur, store, receipts, spec, old, new, fixture):
    table = store.resolve(spec.source_object)
    if spec.name in _CHANGED:
        _check(spec.layer == "SOURCE" and not spec.feed_kind and spec.row_clock_column, spec.name)
        clock = spec.row_clock_column
        (original,) = {row[clock] for row in old}
        field = next(c.quoted for c in spec.columns if c.name == spec.physical[clock])
        cur.execute(f"DELETE FROM {table} WHERE {field}=%s; SELECT @@ROWCOUNT", (original,))
        _check(cur.fetchone() == (len(old),), spec.name)
    batch = _batch(spec, True)
    if batch or spec.name in _CHANGED:
        _check(_insert_rows(cur, table, spec, new, batch) == len(new), spec.name)
        _checked_rows(cur, table, spec, old, new)
    if spec.feed_kind:
        receipt = fixture.receipt(spec.name)
        values = (_stamp(receipt["covered_through_utc"]), _stamp(receipt["captured_at_utc"]))
        fields = "CoveredThroughUtc=%s,UpdatedAtUtc=%s"
        if batch:
            fields += ",CurrentBatchId=%s,RowsPublished=%s,CertifiedEmpty=%s"
            values += (batch, len(new), not new)
        cur.execute(
            f"UPDATE {receipts} SET {fields} WHERE Feed=%s AND Producer='synthetic'; SELECT @@ROWCOUNT",
            (*values, spec.name),
        )
        _check(cur.fetchone() == (1,), spec.name)


def refresh(cfg, cut):
    """Replace only verified fixture inputs. All changes commit together or roll back."""
    target = _target()
    _require_replica(target)
    _guard(cfg, cut)
    store = SqlStore(SqlConnectionFactory(target))
    first, second = (
        build_staggered_fixture(1, SEED, etrac_dates="complete", cutoff=t) for t in (cut, _SECOND)
    )
    old, new = (_inventory(store.catalog, fixture) for fixture in (first, second))
    _check(old.keys() == new.keys(), "datasets")
    changed = {spec.name for spec in old if spec.feed_kind != "SNAPSHOT" and old[spec] != new[spec]}
    _check(changed == _CHANGED, "changed inputs")
    counts = {spec.name: len(rows) for spec, rows in new.items()}
    _check(counts["master_task_list"] == 4876 and counts["econ_aircraft_mapping"] == 1, "inventory")
    empty = _certified_empty(second, counts)
    receipts = store.resolve("focus_stage.ProducerReceipt")
    with store.transaction() as cur:
        _head(cur, store, cfg.scope_key)
        _receipts(cur, receipts, old, first)
        for spec, rows in old.items():
            _checked_rows(cur, store.resolve(spec.source_object), spec, rows)
        for spec, rows in new.items():
            _write(cur, store, receipts, spec, old[spec], rows, second)
        _receipts(cur, receipts, new, second)
        _head(cur, store, cfg.scope_key)
    return second.cutoff, empty, counts
