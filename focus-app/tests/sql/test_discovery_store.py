"""Identical discovery receipt behavior on local files and disposable SQL Server."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import pytest

from focus.codec import canonical_bytes
from focus.data import discovery_store
from focus.data.discovery_store import (
    Discoveries,
    DiscoveryRepository,
    DiscoveryResult,
    Finding,
    ObservedColumn,
)
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError
from focus.ids import digest_id

START = datetime(2026, 10, 30, 13, 40, 7, 102639, tzinfo=UTC)
OBJECT = "WEB_APP.FOCUS_DEMO"
COLUMNS = (
    ObservedColumn("Col 'a'", "decimal(9,2)", True),
    ObservedColumn("équipe", "nvarchar(16)", False),
)
FINDINGS = (
    Finding("SCHEMA_DRIFT", OBJECT, "Col 'a'", "int", "decimal(9,2)"),
    Finding("COLUMN_MISSING", OBJECT, "LoadUtc", "datetime2(6)"),
    Finding("COLUMN_UNEXPECTED", OBJECT, "équipe", observed="nvarchar(16)"),
    Finding("OBJECT_MISSING", "focus_stage.Absent"),
    Finding("NAME_COLLISION", "focus.Démonstration"),
)
DRIFT = DiscoveryResult(
    "SITE=DEMO;PROGRAM=787",
    "FIXTURE",
    "DRIFT",
    "1" * 64,
    START,
    START + timedelta(microseconds=527),
    {OBJECT: COLUMNS},
    FINDINGS,
)


@pytest.mark.parametrize("outcome", ["MATCH", "NOT_PROBED", "FAILED", "DRIFT"])
def test_round_trip_and_replay(store, outcome):
    repository: DiscoveryRepository = Discoveries(store)
    result = replace(
        DRIFT,
        scope="SITE=Démonstration;TEST=" + outcome,
        outcome=outcome,
        mode="LIVE" if outcome == "NOT_PROBED" else "FIXTURE",
        findings=FINDINGS if outcome == "DRIFT" else (),
        payload={} if outcome in ("NOT_PROBED", "FAILED") else DRIFT.payload,
    )
    run_id = repository.record(result)
    assert run_id == digest_id("DSC", (result.scope, START))
    copy = Discoveries(store).read(run_id)
    assert copy == result
    assert (
        repository.record(
            replace(result, started_at_utc=START.astimezone(timezone(timedelta(hours=-7))))
        )
        == run_id
    )
    if isinstance(store, FixtureStore):
        assert store.get("discovery:" + run_id)["outcome"] == outcome
    else:
        with store.transaction() as cur:
            cur.execute(
                f"SELECT FindingCount,Payload FROM {store.resolve('focus.DiscoveryRun')} WHERE DiscoveryRunId=%s",
                (run_id,),
            )
            assert cur.fetchone() == (len(result.findings), canonical_bytes(result.payload))


def test_replay_cannot_change_facts(store):
    repository = Discoveries(store)
    run_id = repository.record(DRIFT)
    for change in (
        {"contracts_sha": "b" * 64},
        {"mode": "LIVE"},
        {"finished_at_utc": START},
        {"findings": tuple(reversed(FINDINGS))},
        {"payload": {OBJECT: COLUMNS[::-1]}},
    ):
        with pytest.raises(SqlError, match="DISCOVERY_ID_CONFLICT"):
            repository.record(replace(DRIFT, **change))
    assert repository.read(run_id) == DRIFT


def test_concurrent_replay_serializes(store):
    repository = Discoveries(store)
    result = replace(DRIFT, scope="DISCOVERY_CONCURRENT")
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(repository.record, [result] * 2)) == [result.id] * 2
    assert repository.read(result.id) == result


def test_failure_before_commit_leaves_no_header_or_findings(store, monkeypatch):
    repository = Discoveries(store)
    result = replace(DRIFT, scope="DISCOVERY_TRANSACTION")
    transaction = store.transaction

    @contextmanager
    def fail(*args):
        with transaction(*args) as unit:
            yield unit
            raise SqlError("SIMULATED_ABORT")

    with monkeypatch.context() as patch:
        patch.setattr(store, "transaction", fail)
        with pytest.raises(SqlError, match="SIMULATED_ABORT"):
            repository.record(result)
    with pytest.raises(SqlError, match="DISCOVERY_RUN_NOT_FOUND"):
        repository.read(result.id)
    with pytest.raises(ValueError):
        repository.read(digest_id("RUN", (result.scope, START)))


def test_reject_invalid_evidence():
    for change in (
        {"scope": "𐐀" * 65},
        {"contracts_sha": "no hash"},
        {"outcome": "MATCH"},
        {"outcome": "NOT_PROBED"},
        {"outcome": "INVALID"},
        {"findings": ()},
        {"finished_at_utc": START - timedelta(microseconds=1)},
        {"started_at_utc": START.replace(tzinfo=None)},
        {"payload": {OBJECT: ({"source_value": 123},)}},
        {"mode": "TEST"},
    ):
        with pytest.raises(ValueError):
            replace(DRIFT, **change)
    with pytest.raises(ValueError):
        Finding("OTHER_CODE", OBJECT)
    with pytest.raises(ValueError):
        Finding("SCHEMA_DRIFT", OBJECT, "x" * 129)
    with pytest.raises(TypeError):
        DRIFT.payload[OBJECT] = ()


@pytest.mark.parametrize("case", ["count", "key", "sequence", "encoding", "shape"])
def test_reject_inconsistent_sql_receipt(case):
    raw = canonical_bytes(DRIFT.payload)
    if case == "encoding":
        raw += b" "
    elif case == "shape":
        raw = b'{"table":[{"row_value":"private"}]}'

    class Script:
        def resolve(self, name):
            assert name in ("focus.DiscoveryRun", "focus.DiscoveryFinding")
            return name

        def execute(self, sql, values):
            assert "WHERE DiscoveryRunId=%s" in sql and values == (DRIFT.id,)

        def fetchone(self):
            return (
                DRIFT.id,
                DRIFT.scope,
                DRIFT.mode,
                DRIFT.outcome,
                DRIFT.contracts_sha,
                0 if case == "count" else 1,
                START,
                START,
                raw,
            )

        def fetchall(self):
            return [
                (
                    "wrong" if case == "key" else DRIFT.id,
                    2 if case == "sequence" else 1,
                    "OBJECT_MISSING",
                    OBJECT,
                    None,
                    None,
                    None,
                )
            ]

    fake = Script()
    with pytest.raises(SqlError, match="DISCOVERY_RECEIPT_CORRUPT"):
        discovery_store._fetch(fake, fake, DRIFT.id)
