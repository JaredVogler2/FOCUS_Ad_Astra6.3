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

## Disposable SQL results at 50065a7

Six SQL and fixture checks passed, including the precommit interruption. [Two passes](compare.json) read back all 78,956 rows on 35 tables before each rollback. Each submitted 40,700,714 uncompressed parameter bytes in 38 batches. Jobs used two batches. Peak source RSS was 452 MiB on a shared four-vCPU, 16 GiB machine. The two observations per arm were collected in reverse order on the second pass.

| Arm | First seconds | Second seconds | Median write | Median readback | Median total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direct | 16.969 | 20.078 | 14.226 | 4.297 | 18.524 |
| Checked scalar | 13.870 | 20.673 | 13.118 | 4.153 | 17.271 |
| Checked jobs | 20.298 | 16.532 | 13.470 | 4.944 | 18.415 |
| Jobs and lookahead | 21.023 | 15.465 | 14.630 | 3.613 | 18.244 |
| Count reuse | 19.722 | 22.815 | 16.535 | 4.734 | 21.269 |

**Retain the direct path.** Each apparent gain was smaller than the direct range. The count trial lost both observations. Driver times include transfer and wait. Other synthetic work overlapped these runs. These are neither full acquisitions nor matched signed-in displays.

[Two-cut restart](recovery.json) measured a 32.521-second initial acquisition and 81.167 seconds for the interrupted cut through a fresh process and successful retry. Each preparation and seal abort acknowledged 30,833 readiness records and left zero. The interrupted projection run left the head at version 1. Retry preserved the sealed run, reconciled 80,260 rows, advanced to version 2 and inserted no extra rows on replay. The previous 35 tables were independently readable after every step. Peak worker RSS reached 431 MiB. This composite drill uses the native frame and binary SQL experiments in the original harness. It cannot isolate any one timing effect.
