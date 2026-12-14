# Sending JSON to SQL Server as a checked binary parameter

A restricted source worker wrote the same 42,688 synthetic reporting rows four ways. The [binary adapter](../../../focus/data/sql_binary.py) reduced median summed insertion time **9.8%** and cut the separate 4.57 MB snapshot upload **85.3%**. The edge table alone was slightly slower. This is a one-aircraft experiment. The 15-minute fleet deadline remains open.

[Recorded intervals](paired.json) · [Comparison driver](compare.py) · [Arithmetic and coverage check](test_binary_receipt.py) · [Full SQL deadline profile](../dated/README.md#where-the-third-full-sql-run-stopped)

## Transfer and verification

The default path uses pymssql parameter quoting. The trial creates a session-private procedure from the catalog-approved column layout on the transaction owner's connection. It sends the identical ASCII JSON to a varbinary(max) parameter and keeps the typed OPENJSON conversion, constraints, target indexes, restricted account and committed readback. If compressed, SQL Server decompresses the JSON first. For the snapshot blob the trial appends to the same private row in bounded chunks and checks the whole compressed hash before writing the immutable snapshot.

With pymssql 2.4.7, a separate **read-only** callproc(bytes) probe delivered only 8,000 bytes for inputs of 8,001 and 4,000,000 bytes. The default application insert does not use that call. The trial binds the driver's large-value SQLIMAGE wire type to varbinary(max). All three lengths and hashes matched, including exactly 8,000. Check the driver version again before any change. The adapter uses a private driver interface and remains disabled by default.

Every procedure call must return one result with the row count, byte count, SHA-256, open transaction and committable state, and the exact common ID when one was supplied. On any discrepancy the owning repository must abort and close the connection. A [fault injection](compare.py) changed the returned hash after SQL inserted 5,040 edges. The adapter rejected it. A savepoint rollback in the test left zero edges. Production and ordinary application runs do not use trial savepoints or partial retries.

## Measurements

One released aircraft had 4,688 open jobs, 10,248 phases and 22,004 edges. The seed was 2601027 with complete material dates. As in the [previous study](../transport_next/README.md), both dense representation thresholds were lowered to one job. The five tables were Phase, Edge, ReworkLink, JobRequirement and RoleDemand.

| Parameter mode | Median elapsed, s | Median Python process CPU, s | Payload bytes across 10 batches |
| --- | ---: | ---: | ---: |
| Quoted JSON | 5.211 | 1.054 | 26,323,035 |
| Binary JSON | 4.701 | 1.145 | 26,323,035 |
| Quoted gzip | 5.387 | 1.145 | 6,426,177 |
| Binary gzip | 5.129 | 0.980 | 6,426,177 |

Each mode occupied each position once per table. Sum the five corresponding intervals per mode and round, then take the median of four sums. Binary JSON beat quoted JSON in all four sums. The individual median for phases fell from 1.626 to 1.203 s and the edge median rose from 2.780 to 2.803 s. CPU covers the Python process only. Payload figures exclude driver quoting, scope ID, SQL, transport framing and responses. Timers include preparation, binding, procedure creation and cleanup. Each trial read every column back in typed key order, checked the table digest and rolled back to zero outside timing.

A separate alternating upload test timed the full snapshot insert, including internal verification of 4,573,889 compressed bytes. Medians of four trials were 593.820 and 87.107 ms. Each upload also underwent independent length and digest readback and rollback outside the timer. The worker then wrote the real snapshot and all projections with binary binding, committed, verified and completed acquisition. Peak worker RSS was 451 MiB. Shared host effects and warm database caches limit comparisons. The [two board experiments](../board_next/README.md) use standard transport for the control and binary transfer for the CS722 trial.

## Reading long Unicode values

A separate readback test with supplementary Unicode characters exposed a DB-Lib 20047 connection failure while fetching a long sequence of nvarchar(max) fields. This affected both insert methods. Snapshot projection reads now request the stored bytes as varbinary(max) and decode them with strict UTF-16LE. No shorter column width or truncation is involved. The [SQL regression](../../../tests/sql/test_binary_snapshot.py) checked the digest of 20,000 edges, including trailing spaces and a final JSON value with 12,000 supplementary characters, with both insert methods. The [reader tests](../../../tests/unit/test_wide_projection_read.py) cover malformed fields and nulls.

## Reproduce

Use the [disposable SQL prerequisites](../../../docs/execution/SYNTHETIC_DEVELOPMENT.md#what-works-today) and a clean checkout of `6346428df383cfd16639ad841c0d70275a8a5958` with locked dependencies. The verifier recreates its own test database. Run from focus-app on a test machine with Docker and free loopback port 16393. Keep results outside the worktree. Identifiers, compression lengths and timing can vary.

```bash
(
  set -euo pipefail
  export FOCUS_CONTRACT_SQL=1
  source tools/disposable_sql.sh
  bash tools/verify_sql_server.sh
  python -B -m evidence.30.binary_next.compare > /tmp/binary-next.json
)
```

On a current checkout, run `python -m pytest -q evidence/30/binary_next tests/unit/test_sql_binary*.py` for the archive and offline adapter checks.
