"""Bound the actual pymssql hex literal, including all-ASCII boundaries and failed staging."""

from hashlib import sha256
from types import SimpleNamespace

import pytest
from pymssql import _mssql

from focus.data import snapshot_store as store
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore

_TARGET = "[focus].[Snapshot]"
_CONTENT = "b" * 64
_SID = "SNP-" + _CONTENT
_FIELDS = dict(
    zip(store._FIELDS, ("RUN-a", "POL-a", "FIXTURE", 1, 9, 8, 1, 0, 0, "f" * 64), strict=True)
)


class _Connection:
    """Exercise SqlStore.transaction against a private, per-connection staging row."""

    def __init__(self, fault=None):
        self.fault = fault
        self.chunks = []
        self.inserted = False
        self.answers = []
        self.pending = self.durable = self.tmp = None
        self.committed = self.rolled_back = self.closed = False

    def cursor(self):
        return SimpleNamespace(
            execute=self.execute,
            fetchone=lambda: self.answers.pop(0) if self.answers else None,
            close=lambda: None,
        )

    def commit(self):
        self.committed = True
        self.durable = self.pending

    def rollback(self):
        self.rolled_back = True
        self.pending = None

    def close(self):
        self.closed = True

    def execute(self, sql, params=()):
        if sql.startswith("SET NOCOUNT"):
            return
        if sql.startswith("CREATE TABLE #SnapshotGzip"):
            assert "varbinary(max) NOT NULL" in sql
        elif sql.startswith("INSERT INTO #SnapshotGzip"):
            assert "VALUES (0x)" in sql
            self.tmp = bytearray()
        elif sql.startswith("UPDATE #SnapshotGzip"):
            assert sql.endswith("PayloadGzip.WRITE(%s,NULL,0)")
            (part,) = params
            assert type(part) is bytearray
            assert 0 < len(part) <= store._SQL_CHUNK_BYTES
            wire = _mssql.substitute_params(sql, params)
            assert wire == sql.encode().replace(b"%s", b"0x" + part.hex().encode())
            assert len(wire) <= 2 * store._SQL_CHUNK_BYTES + 128
            self.chunks.append(len(part))
            if self.fault == "interrupted" and len(self.chunks) == 2:
                raise RuntimeError("interrupted")
            self.tmp.extend(part)
        elif sql.startswith("SELECT DATALENGTH"):
            assert "HASHBYTES('SHA2_256',PayloadGzip) FROM #SnapshotGzip" in sql
            if self.fault == "truncate":
                self.tmp.pop()
            elif self.fault == "flip":
                self.tmp[-1] ^= 1
            self.answers = [(len(self.tmp), sha256(self.tmp).digest())]
            if self.fault == "length":
                self.answers = [(len(self.tmp) - 1, sha256(self.tmp).digest())]
            if self.fault == "duplicate":
                self.answers *= 2
            if self.fault == "missing":
                self.answers.clear()
        elif sql.startswith(f"INSERT INTO {_TARGET} "):
            assert not self.inserted
            self.inserted = True
            if self.chunks:
                assert " SELECT " in sql and sql.endswith(",PayloadGzip FROM #SnapshotGzip")
                data = self.tmp
            else:
                assert " VALUES " in sql
                *params, data = params
                assert type(data) is bytearray
            assert tuple(params) == (_SID, *_FIELDS.values(), _CONTENT)
            self.pending = bytes(data)
        elif sql == "DROP TABLE #SnapshotGzip":
            assert self.pending is not None
            self.tmp = None
        else:
            pytest.fail(sql)


def _insert(conn, data):
    factory = SimpleNamespace(settings=SimpleNamespace(sql_driver="pymssql"), connect=lambda: conn)
    catalog = SimpleNamespace(resolve={"focus.Snapshot": _TARGET}.__getitem__)
    repo = store.Snapshots(SqlStore(factory, catalog))
    with repo.store.transaction() as cur:
        repo._sql_insert(cur, _SID, _FIELDS, _CONTENT, data)
        if conn.fault == "projection":
            assert conn.pending == data and conn.tmp is None
            raise RuntimeError("projection")


@pytest.mark.parametrize("extra", [-1, 0, 1, 1024])
def test_small_path_and_one_byte_ascii_tail_are_exact(extra):
    step = store._SQL_CHUNK_BYTES
    wire = bytes(range(256)) * (step // 256) + b"'" * max(extra, 0)
    data = wire[: step + extra]
    conn = _Connection()
    _insert(conn, data)
    assert conn.chunks == ([] if extra <= 0 else [step, extra])
    assert conn.closed and conn.committed and not conn.rolled_back
    assert conn.durable == data and conn.tmp is None


@pytest.mark.parametrize(
    "fault", ["length", "truncate", "flip", "duplicate", "missing", "interrupted", "projection"]
)
def test_partial_or_ambiguous_rows_fail_closed(monkeypatch, fault):
    monkeypatch.setattr(store, "_SQL_CHUNK_BYTES", 5)
    conn = _Connection(fault)
    if fault in {"interrupted", "projection"}:
        with pytest.raises(RuntimeError, match=fault):
            _insert(conn, b"valid'a\x00b'AAAAA")
    else:
        with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
            _insert(conn, b"valid'a\x00b'AAAAA")
    assert conn.closed and conn.rolled_back and not conn.committed
    assert conn.pending is conn.durable is None
    assert conn.inserted == (fault == "projection")
