"""Exercise the two-cut producer, binders and mutation guards entirely in memory."""

from datetime import timedelta
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from focus.data.catalog import SqlCatalog
from focus.data.registry import REGISTRY
from focus.data.scale_fixture import CUTOFF
from focus.data.source_values import canonical_row

m = import_module("evidence.30.reuse_sql.refresh")
SCOPE = "SITE=DEMO;PROGRAM=787:dated-1-2601027:" + "f" * 32 + ":0"
ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def sources():
    catalog = SqlCatalog(ROOT)
    cuts = [m.build_staggered_fixture(1, etrac_dates="complete", cutoff=t) for t in (CUTOFF, m._SECOND)]
    return catalog, cuts[1], *(m._inventory(catalog, fixture) for fixture in cuts)


def test_guard(monkeypatch):
    cfg = SimpleNamespace(mode="fixture", scenario_id="manufacturing_demo", scope_key=SCOPE)
    monkeypatch.delenv("SQLCMD", raising=False)
    with pytest.raises(ValueError, match="fixture"):
        m._guard(cfg, CUTOFF)
    monkeypatch.setenv(
        "SQLCMD",
        "docker --host=unix:///var/run/docker.sock exec -i "
        + "f" * 64
        + " /opt/mssql-tools18/bin/sqlcmd",
    )
    m._guard(cfg, CUTOFF)
    with pytest.raises(ValueError, match="fixture"):
        m._guard(cfg, CUTOFF + timedelta(days=1))
    for key, value in (("scope_key", SCOPE[:-1] + "1"), ("mode", "live"), ("scenario_id", "other")):
        with pytest.raises(ValueError, match="fixture"):
            m._guard(SimpleNamespace(**(vars(cfg) | {key: value})), CUTOFF)


def test_fresh_scope_locked(sources):
    cur = Mock()
    good = (SCOPE, 1, SCOPE, "FIXTURE", "COMPLETE", CUTOFF.replace(tzinfo=None), "FIXTURE", 4688)
    for changes in (
        {},
        {0: SCOPE.lower()},
        {1: 2},
        {3: "LIVE"},
        {4: "CAPTURING"},
        {6: "SCENARIO"},
        {7: 4876},
    ):
        head = tuple(changes.get(i, v) for i, v in enumerate(good))
        cur.fetchone.side_effect = [("FOCUS_VERIFY", "dbo", 16, 1), (1,), (1,), (1,), head]
        if not changes:
            m._head(cur, sources[0], SCOPE)
        else:
            with pytest.raises(ValueError, match="head"):
                m._head(cur, sources[0], SCOPE)
    assert all(call.args[0].startswith("SELECT") for call in cur.execute.call_args_list)


def test_coherent_changes(sources):
    _, second, old, new = sources
    assert second.cutoff == CUTOFF + timedelta(days=1)
    assert {s.name for s in new if not s.feed_kind and old[s] != new[s]} == m._CHANGED
    assert all(old[s] == new[s] for s in new if s.feed_kind == "EVENT")
    counts = {s.name: len(rows) for s, rows in new.items()}
    assert "attendance_shift" in m._certified_empty(second, counts)
    master = REGISTRY["master_task_list"]
    assert (len(old[master]), len(new[master])) == (4688, 4876)
    assert all(r["SHOP_ORDER_STATUS"] == "AVAILABLE" for r in old[master])
    (completed,) = (r for r in new[master] if r["SHOP_ORDER_STATUS"] == "COMPLETE")
    job = completed["SHOP_ORDER_IDENTIFIER"]
    assert (job, completed["CURRENT_CONTROL_STATION"]) == ("B-10-00002", "700")
    assert (completed["ACT_START"], completed["ACT_COMP"]) == (
        "2026-10-26T06:15:00",
        "2026-10-26T06:35:00",
    )
    assert all(r["SUCCESSOR_SOI"] != job for r in new[REGISTRY["pnet_dag"]])
    assert all(r["USED_ON"] != job for r in new[REGISTRY["etracs_active"]])
    assert all(r["PARENT_SOI"] != job for r in new[master])
    for data, minutes in ((old, 25), (new, 40)):
        flow = {r["JOB_NUMBER"]: r for r in data[REGISTRY["flow_budget"]]}
        revised = flow["B-10-00003"]
        assert revised["TOTAL_LABOR_MINUTES"] == revised["CRITICAL_FLOW_MINUTES"] == minutes
        assert flow[job]["CRITICAL_FLOW_MINUTES"] == 20


class MemoryRows:
    def __init__(self, rows):
        self.rows = rows
        self.execute = Mock()

    def __iter__(self):
        return iter(self.rows)


def test_prior_row_comparison_rejects_corruption_and_duplicates(sources):
    catalog, _, old, _ = sources
    spec = REGISTRY["flow_budget"]
    table = catalog.resolve(spec.source_object)
    original = old[spec][:2]
    extras = (None,) * len(spec.not_projected)
    a, b = (tuple(canonical_row(spec, r)[0].values()) + extras for r in original)
    m._checked_rows(MemoryRows([b, a]), table, spec, original)
    for rows in ([a], [a, a], [a, b, b], [a, b[:-1] + ("foreign",)]):
        with pytest.raises(ValueError, match="flow_budget"):
            m._checked_rows(MemoryRows(rows), table, spec, original)


def test_snapshot_batches_cannot_mix(sources):
    catalog, _, old, new = sources
    spec = REGISTRY["scope_receipt"]
    table = catalog.resolve(spec.source_object)
    rows = [
        tuple(canonical_row(spec, r)[0].values()) + (batch, i)
        for batch in ("fixture-scope_receipt", "fixture-next-scope_receipt")
        for i, r in enumerate(old[spec])
    ]
    m._checked_rows(MemoryRows(rows), table, spec, old[spec], new[spec])
    with pytest.raises(ValueError, match="scope_receipt"):
        m._checked_rows(MemoryRows(rows[:2] * 2), table, spec, old[spec], new[spec])


def test_events_advance_only_receipt_clocks(sources):
    catalog, second, old, new = sources
    cur = Mock()
    cur.fetchone.return_value = (1,)
    receipts = catalog.resolve("focus_stage.ProducerReceipt")
    for spec in old:
        if spec.feed_kind != "EVENT":
            continue
        m._write(cur, catalog, receipts, spec, old[spec], new[spec], second)
        sql, params = cur.execute.call_args.args
        assert sql.startswith(f"UPDATE {receipts} SET CoveredThroughUtc=%s,UpdatedAtUtc=%s WHERE")
        assert params == ("2026-10-27T09:40:00.000000",) * 2 + (spec.name,)
    assert cur.execute.call_count == 5


def test_complete_inventory_matches_installer_transport(sources):
    """Consume both real fixture generators through the installer's in-memory JSON binder."""
    import json

    class Sink(MemoryRows):
        def __init__(self):
            self.rows = []

        def execute(self, statement, args):
            assert statement.startswith("INSERT INTO [")
            batch = json.loads(args[0])
            self.n = len(batch)
            self.rows.extend(tuple(row) for row in batch)

        def fetchone(self):
            return (self.n,)

    catalog, _, old, new = sources
    for spec in old:
        table = catalog.resolve(spec.source_object)
        physical = []
        for index, group in enumerate((old, new)):
            sink = Sink()
            batch = m._batch(spec, index == 1)
            assert m._insert_rows(sink, table, spec, group[spec], batch) == len(group[spec])
            if not batch:
                physical.clear()
            for row in sink:
                if spec.name in m._CHANGED:
                    row += (None,) * len(spec.not_projected)
                elif not batch:
                    row = row[: len(spec.projection)]
                physical.append(row)
            m._checked_rows(MemoryRows(physical), table, spec, old[spec], new[spec] if index else None)
