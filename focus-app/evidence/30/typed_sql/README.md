# JSON shape and batch size in SQL Server

**Keep the current array format.** On one synthetic aircraft, naming each JSON field increased payload size by 15.1% and raised mean write time at both batch sizes. Reducing the array batch limit to 1,024 rows saved 0.254 s across the three tables, while driver time increased by 0.254 s. Two observations per mode give little confidence in the smaller batch advantage.

[Receipt](receipt.json) · [Driver](compare.py) · [Offline checks](test_shape.py) · [Earlier insert order study](../index_next/README.md)

| Row encoding | Row limit | Batches | JSON bytes | First sum, s | Second sum, s | Mean sum, s | Mean driver, s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Array | 10,000 | 9 | 28,131,226 | 5.576 | 5.775 | 5.676 | 4.761 |
| Named fields | 10,000 | 9 | 32,378,346 | 6.027 | 6.999 | 6.513 | 5.688 |
| Named fields | 1,024 | 38 | 32,378,375 | 6.294 | 7.302 | 6.798 | 6.233 |
| Array | 1,024 | 38 | 28,131,255 | 5.536 | 5.307 | 5.422 | 5.015 |

A restricted source worker wrote 4,688 jobs, 10,248 phases and 22,004 dependency edges in a disposable SQL Server. Each table ran the modes in the listed order and then in reverse. Each time column sums corresponding observations across the three tables. The 4 MiB JSON limit applied to every batch. The driver interval is part of write time, which includes checking, preparing and submitting rows. Savepoints, verification, rollback and the final commit were timed separately or excluded.

## Integrity and limits

The worker bound the snapshot ID separately and used the same typed OPENJSON columns for each mode. Named rows used strict paths such as `strict $.k0` in place of `strict $[0]`. Every path mapped to exactly one column. All 24 full typed reads matched the expected table counts and SHA-256 digests. Each rollback left zero rows for that snapshot in the tested table. The worker checked the same active transaction ID, session, transaction depth and role after rollback. The final binary write reported 109,688 rows in 45 batches across the acquisition. Worker peak RSS was 421 MiB.

The offline tests check the driver hash, paths, typed values, nulls, batch boundaries, readback digests and timing arithmetic. They reject layout and scope changes, missing or duplicated paths and invalid values. Simulated rollback faults cover leftover rows, a new transaction and a changed session.

The trial forced dense encoding for this single line and reused one transaction. Cache warmth, execution order and shared-host contention could affect timing. The receipt marks the working tree as modified. The trial measured acquisition writes only. Scheduling, dashboard readiness and full-fleet performance remain separate checks.

## Reproduce

Run the offline tests from the application directory. The second command repeats the SQL trial with Docker, the [protocol 3 wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction) and a new output directory.

```sh
python -m pytest -q evidence/30/typed_sql
bash evidence/30/typed_sql/run.sh /tmp/focus-typed-sql
```
