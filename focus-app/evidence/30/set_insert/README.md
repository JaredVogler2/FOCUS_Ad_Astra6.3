# Testing one indexed insert per projection

This disposable SQL Server study measures whether SQL Server can maintain indexes faster when it receives a full table at once. The common input is a single synthetic aircraft with 4,688 released jobs, 10,248 phases and 22,004 edges. It uses seed 2601027, complete eTRAC dates and the same one-job dense representation thresholds as the [binary transfer study](../binary_next/README.md).

## Result

**Keep direct batches.** [Two order-balanced pairs](paired.json) on a shared host showed almost no overall difference. The temporary heap saved 20 ms on a median of 8.410 seconds (0.24%). One pair favored the heap and the other favored direct writes. Both paid the full destination index and constraint costs. A smaller driver counter in the heap arm omits its final indexed insert.

| Method | First summed insert | Second summed insert | Median |
| --- | ---: | ---: | ---: |
| Direct | 9.453 s | 7.367 s | 8.410 s |
| Temporary heap then indexed insert | 8.573 s | 8.206 s | 8.390 s |

Each arm wrote the same 36,940 rows. All twelve typed target digests matched and all twelve savepoint rollbacks left zero rows for this snapshot. Readback took a further 2.675–4.085 seconds per three-table run. The final source write reported 109,688 rows across 45 calls and a five-block snapshot. Peak worker RSS was 452 MiB. The [test](test_set_insert.py) checks the recorded study hash, batch boundaries, verification and timing arithmetic. A larger transaction could behave differently.

## What the comparison holds constant

A restricted source worker builds and seals the normal snapshot and checks the complete projection manifest. At each target table it runs two pairs in opposite order, with direct, heap, heap and direct writes. Both arms use the same 10,000-row and 4 MiB limits, source iterator, type and range checks, JSON encoding, explicit large binary binding, scope parameter once per batch, byte count, SHA-256, typed OPENJSON and transaction checks. Each trial starts empty for this snapshot.

* **Direct** inserts each checked batch into the indexed destination.
* **Heap** creates a session-local temporary table with the full catalog-approved column list selected from the empty destination. It loads the same batches there, then copies every column and row to the destination with one INSERT SELECT. The copy must return the expected row count, original session, transaction depth and committable state. The worker then drops the temporary table.

Both arms write through all target indexes, keys and checks. Each trial reads back the complete target in typed key order and compares its independently reconstructed count and digest with the frozen manifest. The savepoint must roll back to zero target rows on the same restricted session with one active, committable transaction and no temporary heap left. Any mismatch aborts the owner transaction. After the trials, the worker writes all tables directly using the original iterators and completes the ordinary commit and verification.

## Reading the receipt

The measured interval includes table setup, binding and insertion, procedure creation and cleanup, final indexed copy and temporary table removal when applicable. The bulk driver counter includes the checked parameter calls within the load. It excludes the separate set copy, which appears in the finish interval. Compare total wall time across methods. Process CPU covers the Python worker alone. Full target readback is timed separately. Savepoints, guard queries, rollback and the final committed acquisition are outside the comparison intervals.

For each run position sum the three table times, then take the median of the two sums for each arm. The receipt includes the individual intervals, cumulative row and JSON byte counts at each batch boundary, target digests, post-rollback counts, committed write counters, source worker peak RSS, source and experiment fingerprints. Database caches and tempdb usage can change at larger scales. This experiment cannot establish end-to-end fleet timing.

## Reproduce

Run from focus-app on a machine with the [disposable SQL prerequisites](../../../docs/execution/SYNTHETIC_DEVELOPMENT.md#what-works-today), locked Python dependencies and free loopback port 16393. The verifier recreates its own disposable database.

```bash
python -m pytest -q evidence/30/set_insert
(
  set -euo pipefail
  export FOCUS_CONTRACT_SQL=1
  source tools/disposable_sql.sh
  bash tools/verify_sql_server.sh
  python -B -m evidence.30.set_insert.compare > /tmp/set-insert.json
)
```
