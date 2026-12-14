"""Compare the offline binary bulk trial against the existing bound JSON transport."""

import gzip
from threading import current_thread
from unittest.mock import Mock

import pytest

from focus.codec import strict_loads
from focus.data import sql, sql_binary
from focus.data.projections import _catalog
from tests.unit.test_dense_sql_binding import _raw
from tests.unit.test_fixture_projection_fastpath import SID
from tests.unit.test_scalar_manifest import TABLE, _edge
from tests.unit.test_sql_bulk import DATA, TARGET, ParameterCursor

PID = DATA["PlanId"]


@pytest.fixture
def rpc(monkeypatch):
    """Keep the real transaction probe. Compare the exact values given to the RPC adapter."""
    cursor = ParameterCursor()
    cursor.execute = Mock(wraps=cursor.execute)
    owner = current_thread()
    active = {}
    sent = []

    def create(cur, statement, shared, compressed):
        assert current_thread() is owner and cur is cursor
        assert cursor.answer == (1, 1)
        assert compressed not in active and type(shared) is type(compressed) is bool
        assert not any(s in statement for s in (SID, PID, "O'Brien", "野"))
        assert ("DECOMPRESS(" in statement) is compressed
        active[compressed] = shared

    def send(cur, common_id, data, size, compressed):
        assert current_thread() is owner and cur is cursor
        assert active[compressed] is (common_id is not None)
        assert type(data) is bytes
        raw = gzip.decompress(data) if compressed else data
        assert raw.isascii() and len(strict_loads(raw)) == size
        sent.append((common_id, raw, size, compressed))

    def drop(cur, compressed):
        assert current_thread() is owner and cur is cursor
        del active[compressed]

    for function in (create, send, drop):
        monkeypatch.setattr(sql_binary, function.__name__, Mock(side_effect=function))
    return cursor, sent, active


@pytest.mark.parametrize("compressed", [False, True])
@pytest.mark.parametrize("scope", [None, PID])
def test_parameter_and_byte_limit_parity(rpc, compressed, scope):
    cursor, sent, active = rpc
    rows = [DATA | {"JobId": f"JOB-{i:064x}", "Team": "😀" * 40} for i in range(7)]
    reference = ParameterCursor()
    one = sql.bulk_insert(ParameterCursor(), _catalog(), TARGET, rows[:1], common_id=scope)
    options = {
        "common_id": scope,
        "compressed": compressed,
        "batch_rows": 4,
        "max_json_bytes": 2 * one.json_bytes - 1,
    }
    expected = sql.bulk_insert(reference, _catalog(), TARGET, rows, **options)
    with sql.binary_insert_trial(), sql.observe_bulk_inserts() as log:
        result = sql.bulk_insert(cursor, _catalog(), TARGET, iter(rows), **options)
    assert result == expected and result.batches == 4
    assert sent == [(scope, data, len(items), compressed) for _, _, data, items in reference.batches]
    assert not active and not cursor.batches
    sql_binary.create.assert_called_once_with(
        cursor, reference.batches[0][0], scope is not None, compressed
    )
    sql_binary.drop.assert_called_once_with(cursor, compressed)
    assert log[0]["json_bytes"] == result.json_bytes and PID not in repr(log)
    with sql.binary_insert_trial(), pytest.raises(sql.SqlError, match="ROW_TOO_LARGE"):
        sql.bulk_insert(
            cursor, _catalog(), TARGET, rows[:1], **(options | {"max_json_bytes": one.json_bytes - 1})
        )
    assert len(sent) == 4


def test_unicode_and_binary_hash_are_lossless(rpc):
    cursor, sent, active = rpc
    row = {"Alias": "旅客 😀 O'Brien  ", "IdentityTokenHash": bytes(range(32))}
    with sql.binary_insert_trial():
        sql.bulk_insert(cursor, _catalog(), "gridiron.Player", [row], columns=row)
        with pytest.raises(sql.SqlError, match="INVALID_BINARY"):
            sql.bulk_insert(
                cursor, _catalog(), "gridiron.Player", [row | {"IdentityTokenHash": b""}], columns=row
            )
    assert not active and len(sent) == 1
    assert strict_loads(sent[0][1]) == [[row["Alias"], row["IdentityTokenHash"].hex()]]


def test_adaptive_mixed_payloads_with_one_batch_ahead(rpc):
    cursor, sent, active = rpc
    rows = [_edge(i) | {"FromJobId": None, "Basis": "O'Brien  "} for i in range(9)]
    reference = ParameterCursor()
    control = sql.bulk_insert(reference, _catalog(), TABLE, rows, common_id=SID, batch_rows=4)
    with sql.binary_insert_trial(), sql.snapshot_insert_trial(lookahead=True, adaptive_gzip=True):
        assert (
            sql.bulk_insert(cursor, _catalog(), TABLE, _raw(rows), common_id=SID, batch_rows=4)
            == control
        )
    assert not active and not cursor.batches
    assert [item[1] for item in sent] == [batch[2] for batch in reference.batches]
    assert [item[0] for item in sent] == [SID] * 3
    assert [item[3] for item in sent] == [True, True, False]
    assert sql_binary.create.call_count == sql_binary.drop.call_count == 2


@pytest.mark.parametrize("transaction", [None, (0, 0), (1, -1)])
def test_no_procedure_before_verified_transaction_or_on_empty(rpc, transaction):
    cursor, sent, active = rpc
    cursor.transaction = transaction
    with sql.binary_insert_trial():
        assert sql.bulk_insert(cursor, _catalog(), TARGET, []) == sql.BulkResult(0, 0, 0)
        cursor.execute.assert_not_called()
        with pytest.raises(sql.SqlError, match="TRANSACTION_REQUIRED"):
            sql.bulk_insert(cursor, _catalog(), TARGET, [DATA])
    assert not sent and not active
    sql_binary.create.assert_not_called()


@pytest.mark.parametrize(
    "change,code",
    [
        ({"PlanId": PID + " "}, "BATCH_SCOPE_MISMATCH"),
        ({"Team": "😀" * 41}, "INVALID_LENGTH"),
        ({"LineNumber": False}, "INVALID_INTEGER"),
        ({"JobId": None}, "REQUIRED_VALUE_MISSING"),
        ({"Soi": "野"}, "UNVERIFIED_CODEPAGE"),
        ({"Other": 0}, "ROW_SHAPE_MISMATCH"),
    ],
)
def test_keep_source_checks(rpc, change, code):
    cursor, sent, active = rpc
    with sql.binary_insert_trial(), pytest.raises(sql.SqlError, match=code):
        sql.bulk_insert(cursor, _catalog(), TARGET, [DATA, DATA | change], common_id=PID)
    assert not sent and not active
    sql_binary.create.assert_not_called()


@pytest.mark.parametrize(
    "code,number",
    [("INSERT_COUNT_MISMATCH", None), ("SQL_UNAVAILABLE", 1205), ("ROLE_MISMATCH", 51003)],
)
def test_no_retry_or_fallback_after_partial_send(rpc, code, number):
    cursor, _sent, _ = rpc
    failure = sql.SqlError(code, number)
    sql_binary.send.side_effect = [None, failure]
    with (
        sql.binary_insert_trial(),
        sql.observe_bulk_inserts() as log,
        pytest.raises(sql.SqlError, match=code),
    ):
        sql.bulk_insert(cursor, _catalog(), TARGET, [DATA] * 6, batch_rows=2)
    assert sql_binary.send.call_count == 2
    assert not log and not cursor.batches
    cursor.execute.assert_called_once_with("SELECT @@TRANCOUNT, XACT_STATE()")


def test_context_restores_after_nested_error(rpc):
    cursor, sent, active = rpc
    with sql.binary_insert_trial():
        with pytest.raises(sql.SqlError, match="BATCH_ROW_LIMIT"), sql.binary_insert_trial():
            sql.bulk_insert(cursor, _catalog(), TARGET, [DATA], batch_rows=0)
        sql.bulk_insert(cursor, _catalog(), TARGET, [DATA])
    assert len(sent) == 1 and not cursor.batches and not active
    sql.bulk_insert(cursor, _catalog(), TARGET, [DATA])
    assert len(sent) == len(cursor.batches) == 1


def test_late_scope_failure_stops_prefetch_without_success_record(rpc):
    cursor, sent, _ = rpc
    rows = [_edge(i) for i in range(5)]
    rows[-1]["SnapshotId"] = SID + " "
    with (
        sql.binary_insert_trial(),
        sql.snapshot_insert_trial(lookahead=True),
        sql.observe_bulk_inserts() as log,
        pytest.raises(sql.SqlError, match="BATCH_SCOPE_MISMATCH"),
    ):
        sql.bulk_insert(cursor, _catalog(), TABLE, _raw(rows), common_id=SID, batch_rows=2)
    assert [batch[2] for batch in sent] == [2]
    assert not cursor.batches and not log
