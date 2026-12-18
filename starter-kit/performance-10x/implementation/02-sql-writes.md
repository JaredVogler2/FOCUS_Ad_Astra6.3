# 02 · Stream verified projections into one snapshot transaction

[Implementation rules](README.md) · [Original review](../02-sql-writes.md)

Implement an opt-in SQL writer that verifies the rows consumed by the driver in the same traversal. Start with edges and phases. Compare each change independently with the default writer. Keep the pre-seal manifest and the independent post-commit digest. Focus on elapsed source time because less JSON alone made the previous edge experiment slower.

## Build the write path

1. Extend the trial around `_stream_checks` and `write_projections` in `focus-app/focus/data/projections.py`. Start from its existing five scalar table providers. Add a per-table plan with catalog signature, ordered key extractor, field normalizers, expected count and digest. Between shifts cache immutable layouts by schema revision. At the cut, compare the actual catalog and bind a fresh snapshot ID and manifest. Keep unsupported layouts on the existing preflight path.
2. Implement a separate checked mapping stream for `_job_rows`. Preserve the lockstep provider joins. Normalize once using `_manifest_layout`, hash canonical wire values and prepare SQL bindings using `_bound_rows` semantics. Keep exact decimal and local timestamp behavior. Qualify pool membership separately only after proving stable typed key order and full column coverage.
3. In `focus-app/focus/data/sql.py`, use `bulk_insert` with a single transaction owner. Benchmark one prepared batch ahead independently. Enforce both row and uncompressed byte caps. Preserve transaction checks and driver acknowledgements.

```text
for table in original write order:
    stream = checked_iterator(table, current_manifest)
    result = bulk_insert(stream)
    require stream.exhausted and result.rows == stream.count == expected.rows
    require stream.digest == expected.digest
commit through Snapshots.insert_with_projections
verify stored values independently before promotion
```

Reject nonincreasing keys, foreign scope or premature exhaustion. A failure after any submitted batch must abort the whole transaction. Restart from the sealed run through `focus-app/focus/data/snapshot_store.py`. Never switch writers halfway through a transaction.

## Isolate two follow-ups

In `_verify_sql`, use the count already checked by `_verify_projection_table` for nonempty tables. Check absence explicitly on every empty and deferred table. Keep header, empty digest, duration and binary-order fallback checks. Separately exercise `gap_writer.pending_seal` in `focus-app/focus/data/acquisition.py` during CPU-only preparation. Keep the fixture restriction, independent writer ownership and cancellation on preparation failure.

After ordering, validation is linear in encoded bytes with at most two batch buffers plus provider state. Count provider sorting, SQL log flushes, lock waits, index costs and readback separately.

## Verify and decide

Run from `focus-app/`. Use the second command only in the configured disposable SQL Server 2022 job.

```sh
python -m pytest -q tests/unit/test_projection_stream_check.py tests/unit/test_snapshot_projection_bulk.py tests/unit/test_projection_index_read.py tests/unit/test_gap_writer.py tests/unit/test_sql_source_seal.py
FOCUS_CONTRACT_SQL=1 python -m pytest -q tests/integration/test_snapshot_projection_sql.py
```

Add Unicode, trailing spaces, nulls, duplicate keys, a corrupted final tuple, missing EOF and precommit interruption. Reconcile all 35 tables, readiness ordering, prior snapshot readability and zero extra inserts on retry. Keep only changes reducing paired source wall time without worsening recovery or either display. Disable the trial to restore the direct writer.
