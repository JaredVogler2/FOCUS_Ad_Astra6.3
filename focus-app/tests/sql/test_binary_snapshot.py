"""Read a large result stream with supplementary characters on SQL Server 2022."""

import os
from contextlib import nullcontext
from hashlib import sha256

import pytest

from focus.data import projections as p
from focus.data import sql, sql_binary
from tests.unit.test_scalar_manifest import TABLE, _edge

pytestmark = [
    pytest.mark.sqlserver,
    pytest.mark.skipif(os.getenv("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL only"),
]


class _Local:
    @staticmethod
    def bulk_columns(target, columns):
        assert target == TABLE and columns is None
        return p._fields(TABLE)

    @staticmethod
    def resolve(target):
        assert target == TABLE
        return "[#WideEdges]"


@pytest.mark.parametrize("binary", [False, True])
def test_projection_unicode_round_trip(_disposable, binary):
    fields = p._fields(TABLE)
    spec = ",".join(f"{c.quoted} {c.sql_type}" for c in fields)
    names, _ = p._stored_layout(TABLE)
    rows = [_edge(i) | {"EvidenceRefsJson": '["😅Ж", "' + str(i) * 5 + '"]  '} for i in range(20000)]
    rows[-1]["EvidenceRefsJson"] = '["' + "🛩" * 12000 + '"]'
    manifest = p.projection_manifest({TABLE: rows}).tables[0]
    with _disposable.transaction() as cur, sql.binary_insert_trial() if binary else nullcontext():
        cur.execute(f"CREATE TABLE #WideEdges ({spec})")
        result = sql.bulk_insert(
            cur,
            _Local(),
            TABLE,
            rows,
            batch_rows=10000,
            compressed=True,
            common_id=rows[0]["SnapshotId"],
        )
        assert result.rows == len(rows) and result.batches >= 2
        cur.execute(f"SELECT {names} FROM #WideEdges ORDER BY CONVERT(varbinary(max),EdgeId)")
        assert p._digest_sql_rows(cur, TABLE, stored=True) == (len(rows), manifest.sha256)


def test_exact_blocks_and_transaction(_disposable):
    with _disposable.transaction() as cur:
        cur.execute("CREATE TABLE #SnapshotGzip (PayloadGzip varbinary(max) NOT NULL)")
        cur.execute("INSERT INTO #SnapshotGzip VALUES(0x)")
        blocks = [
            bytes(range(256)) * (n // 256) + bytes(range(n % 256)) for n in (1, 8000, 8001, 4194304)
        ]
        with sql_binary.appender(cur) as append:
            for data in blocks:
                append(data)
        cur.execute(
            "SELECT DATALENGTH(PayloadGzip),HASHBYTES('SHA2_256',PayloadGzip),@@TRANCOUNT,XACT_STATE() FROM #SnapshotGzip"
        )
        raw = b"".join(blocks)
        assert cur.fetchall() == [(len(raw), sha256(raw).digest(), 1, 1)]
