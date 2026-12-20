# Checked job bindings and readback

Synthetic experiment 02 • disabled by default • unverified SQL performance

The direct writer still checks the entire manifest before insert. The trial binds immutable layouts to the catalog revision, exact DDL fields, fresh snapshot scope and sealed table digest. `stream_projection_trial(scalars=False, jobs=True)` checks the joined job provider once in typed key order. It includes nullable columns and uses the canonical JSON Lines framing independently of transport. Missing EOF, a different row count, bad values or a mismatched digest abort the caller's transaction. Only explicitly checked job bindings enter the optional one-batch lookahead. Ordinary mappings retain their original path. Pool membership remains on preflight until the provider proves full DDL coverage and typed order.

`readback=True` uses the independent readback count on each nonempty table and explicitly counts absent and empty tables. It retains the header, duration and empty-hash checks and binary-order fallback. Disable each context to restore the direct writer. Never switch inside an insert. The source head may advance only after successful independent readback.

## Reproduction

From a locked Python 3.12 environment in `focus-app`, first run the unit and fixture checks. The last command requires local Docker and the native wheel. Its instance is removed on exit. Use one such job at a time.

```sh
python -m pytest -q tests/unit/test_projection_stream_check.py tests/unit/test_snapshot_projection_bulk.py tests/unit/test_projection_index_read.py tests/unit/test_gap_writer.py tests/unit/test_sql_source_seal.py tests/unit/test_sql_lookahead.py tests/unit/test_sql_bulk.py tests/unit/test_dense_sql_binding.py tests/unit/test_dense_projection_stream.py tests/integration/test_snapshot_projection_sql.py
PYTHONHASHSEED=42 bash evidence/30/checked_jobs/run.sh "$(mktemp -d)/jobs"
```

The first command passed 164 tests including fixture-store replay. The [comparison](compare.py) holds the source, header, manifest and transaction owner constant, rotates direct, scalar, job, job with lookahead and count-only trials in forward and reverse order. It checks each complete inventory through the stored-value reader, then rolls back and verifies absence. The final direct insert goes through ordinary commit and independent readback. [Recovery](recovery.py) repeats the existing two-cut seal drill with all six providers and the readback change. Both use the restricted synthetic source role.

A savepoint timing is a component measurement. SQL log, locks, waits, producer, final commit, head advancement, prior cut and signed-in display times require separate evidence. Without matched full-source and endpoint improvements, leave the incumbent enabled.
