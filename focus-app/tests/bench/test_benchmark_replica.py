"""No SQL required. Test the guarded, single-transaction synthetic source loader."""

from collections import defaultdict
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.data.registry import REGISTRY, planning_datasets
from focus.data.source_values import canonical_row
from focus.data.sql import SqlCatalog
from focus.economics.rate_table_store import RateTableStore
from tools import benchmark_replica as replica
from tools import load_source_replica as loader


class _Cursor:
    def __init__(self):
        self.commands = []
        self.values = defaultdict(list)
        self.receipts = {}
        self.answer = None

    def execute(self, sql, params=()):
        self.commands.append((sql, params))
        if sql.startswith("SELECT DB_NAME()"):
            self.answer = ("FOCUS_VERIFY", "dbo", 16, 1)
        elif sql.startswith("SELECT TOP (1) 1"):
            assert "WITH (TABLOCKX,HOLDLOCK)" in sql
            self.answer = None
        elif sql.startswith("SELECT COUNT_BIG(*)"):
            self.answer = (len(self.values[sql.split()[-1]]),)
        elif sql.startswith("INSERT INTO [focus_stage].[ProducerReceipt]"):
            self.receipts[params[0]] = params
        else:
            assert sql.startswith("INSERT INTO [")
            assert "OPENJSON(%s)" in sql and "SELECT @@ROWCOUNT" in sql
            assert len(params) == 1 and params[0].isascii()
            rows = strict_loads(params[0])
            assert len(rows) <= loader._MAX_ROWS and len(params[0]) <= loader._MAX_BYTES
            self.values[sql.split()[2]].extend(rows)
            self.answer = (len(rows),)

    def fetchone(self):
        return self.answer


class _Store:
    def __init__(self):
        self.catalog = SqlCatalog(Path(__file__).resolve().parents[2])
        self.resolve = self.catalog.resolve
        self.cursors = []

    @contextmanager
    def transaction(self):
        cur = _Cursor()
        self.cursors.append(cur)
        yield cur


@pytest.fixture
def target(tmp_path, monkeypatch):
    store = _Store()
    cfg = replace(
        load_settings({}),
        env="test",
        app_root=tmp_path,
        sql_user="sa",
        sql_database="FOCUS_VERIFY",
        sql_host="127.0.0.1",
        sql_port=16393,
    )
    monkeypatch.setattr(loader, "SqlStore", lambda _: store)
    return cfg, store


def test_all_streams_match_exact_canonical_fixture_values_and_file_route(target, monkeypatch):
    cfg, store = target
    fixture = build_fleet(FleetSpec(aircraft=2, baseline_tasks=12, rework_tasks=8))
    fixture.write(cfg.app_root / "fixtures/inputs" / cfg.scenario_id)
    # Each route must split tables, including a cross-batch scope ordinal.
    monkeypatch.setattr(loader, "_MAX_ROWS", 2)
    counts = loader.load(cfg, cfg.scenario_id, fixture=fixture)
    files = loader.load(cfg, cfg.scenario_id)
    assert counts == files and len(counts) == 43
    sql, from_files = store.cursors
    assert sql.commands == from_files.commands
    assert "econ_rate_table" not in counts and "team_inference" not in counts
    assert counts["master_task_list"] == 40
    assert set(replica._certified_empty(fixture, counts)) == {
        name for name, count in counts.items() if not count and REGISTRY[name].layer == "SOURCE"
    }
    for spec in planning_datasets():
        if spec.name not in counts:
            continue
        records = sql.values[store.resolve(spec.source_object)]
        assert len(records) == counts[spec.name]
        batch = "fixture-" + spec.name if spec.feed_kind == "SNAPSHOT" else None
        if spec.feed_kind:
            assert sql.receipts[spec.name][2:5] == (not records, batch, len(records) if batch else None)
        for i, (raw, observed) in enumerate(zip(fixture.iter_rows(spec.name), records, strict=True)):
            row, issues = canonical_row(spec, raw, i)
            assert not issues
            expected = [row[k] for k in spec.projection]
            if spec.name in ("econ_mapping_revision", "econ_scenario", "econ_term"):
                expected.append(b"synthetic-planning-actor".hex())
            if spec.name == "econ_term":
                expected.append(row["CustomerCode"].encode("ascii").hex())
            if batch:
                expected.append(batch)
            if spec.name == "scope_receipt":
                expected.append(i)
            assert observed == expected


def test_batch_flush_before_requesting_more_input_and_size_limits(monkeypatch):
    spec = REGISTRY["scope_receipt"]
    fixture = build_fleet(FleetSpec(aircraft=1, baseline_tasks=12, rework_tasks=8))
    row = next(fixture.iter_rows(spec.name))
    cur = _Cursor()
    monkeypatch.setattr(loader, "_MAX_ROWS", 2)

    def source():
        for n in range(5):
            if n == 2:
                assert len(cur.commands) == 1
            yield dict(row, REASON="déjà vu  \n😀")

    table = "[focus_stage].[ScopeReceipt]"
    assert loader._insert_rows(cur, table, spec, source(), "test") == 5
    assert [x[-1] for x in cur.values[table]] == list(range(5))
    assert len(cur.commands) == 3
    first = cur.commands[-1][1][0]
    monkeypatch.setattr(loader, "_MAX_BYTES", len(first))
    second = _Cursor()
    assert (
        loader._insert_rows(second, table, spec, [dict(row, REASON="déjà vu  \n😀")] * 2, "test") == 2
    )
    assert len(second.commands) == 2
    monkeypatch.setattr(loader, "_MAX_BYTES", len(first) - 1)
    with pytest.raises(ValueError, match="ROW_TOO_LARGE"):
        loader._insert_rows(_Cursor(), table, spec, [dict(row, REASON="déjà vu  \n😀")], "test")


def test_incorrect_row_counts_and_source_corruption_stop_setup(target, monkeypatch):
    cfg, store = target
    fixture = build_fleet(FleetSpec(aircraft=1, baseline_tasks=12, rework_tasks=8))
    with pytest.raises(ValueError, match="SYNTHETIC_REQUIRED"):
        loader.load(cfg, cfg.scenario_id, fixture=object())
    assert not store.cursors
    immutable = fixture.receipt
    monkeypatch.setattr(fixture, "receipt", lambda name: immutable(name) | {"certified_empty": True})
    with pytest.raises(ValueError, match="DATASET_INVALID"):
        loader.load(cfg, cfg.scenario_id, fixture=fixture)
    with pytest.raises(ValueError, match="EMPTY_UNCERTIFIED"):
        # A false source certificate may never be inferred from the SQL count.
        replica._certified_empty(SimpleNamespace(receipt=immutable), {"master_task_list": 0})
    cur = _Cursor()
    monkeypatch.setattr(cur, "fetchone", lambda: (0,))
    spec = REGISTRY["master_task_list"]
    row = next(fixture.iter_rows(spec.name))
    table = store.resolve(spec.source_object)
    with pytest.raises(ValueError, match="INSERT_COUNT_MISMATCH"):
        loader._insert_rows(cur, table, spec, [row], None)
    for invalid in (
        dict(row, RECORD_KEY=True),
        dict(row, SHOP_ORDER_IDENTIFIER="A" * 31),
        dict(row, SHOP_ORDER_IDENTIFIER="☄"),
    ):
        with pytest.raises(ValueError, match="SOURCE_ROW_INVALID"):
            loader._insert_rows(cur, table, spec, [invalid], None)


def test_non_disposable_target_is_refused_before_lookup(tmp_path, monkeypatch):
    monkeypatch.delenv("FOCUS_CONTRACT_SQL", raising=False)
    with (
        pytest.raises(ValueError, match="DISPOSABLE_REPLICA_REQUIRED"),
        replica.replica(tmp_path, 1, 1),
    ):
        pytest.fail("Unexpected setup")
    assert not any(tmp_path.iterdir())


def test_sample_configs_separate_immutable_scopes():
    cfg = load_settings({"FOCUS_SCOPE_KEY": "SITE=DEMO;PROGRAM=787:run:0"})
    configs = [replica.sample_config(cfg, i) for i in range(3)]
    assert configs[0] == cfg
    assert [c.scope_key.rsplit(":", 1)[-1] for c in configs] == ["0", "1", "2"]
    assert set(replica._ROLE_NAMES) == {s.role for s in replica.PLAN_STEPS} | {"reader"}
    for invalid in (-1, 3, True):
        with pytest.raises(ValueError, match="INVALID_BENCHMARK_SAMPLE"):
            replica.sample_config(cfg, invalid)


def test_rate_activations_isolated_across_cold_and_warm_samples(tmp_path):
    cfg = load_settings({"FOCUS_SCOPE_KEY": "SITE=DEMO;PROGRAM=787:run:0"})
    store = FixtureStore(tmp_path)
    replica._rates(store, cfg)
    rates = RateTableStore(store)
    identities = set()
    for sample in range(3):
        scope = replica.sample_config(cfg, sample).scope_key
        head = rates.active(scope)
        assert head.version == 1 and head.scope == scope
        identities.add(head.rate_table_id)
        table = rates.coverage(scope)
        assert len(table) == 36
        assert {r["MinorModel"] for r in table} == {8, 9, 10}
        assert {r["PriceStatus"] for r in table} == {"MODEL_RATE_ESTIMATE", "PRICED"}
    assert len(identities) == 3
