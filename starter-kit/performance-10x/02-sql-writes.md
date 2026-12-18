# 02 · Reduce the cost of storing and checking the source cut

Follow the [shared review rules](README.md#rules-shared-by-all-prompts). Review only unless implementation is requested separately.

Find the largest removable SQL cost before any scheduler can start. Distinguish client preparation, driver time, SQL execution, transaction log and independent readback.

## Inspect

- [Full SQL capacity trace](../../focus-app/evidence/30/storage_sql/CAPACITY.md#where-the-time-went) and its table counters. Of 590.023 s storing the snapshot, 508.535 s went to projection batches. Edges took 197.941 s, phases 76.279 s, jobs 74.747 s and pool membership 67.535 s. These times are nested. Driver call time includes waiting and transfer.
- [Manifest and seal](../../focus-app/focus/data/acquisition.py#L579-L632), [locked insert](../../focus-app/focus/data/snapshot_store.py#L409-L429) and [write loop](../../focus-app/focus/data/projections.py#L893-L923). The normal path computes the manifest before sealing and rechecks it before consuming rows for insert. The [opt-in checked stream](../../focus-app/focus/data/projections.py#L38-L47) covers five tables, excluding jobs and pool membership.
- [Stored verification](../../focus-app/focus/data/projections.py#L1065-L1083) checks counts and then reads nonempty tables for the digest. [Readiness overlap](../../focus-app/evidence/30/parallel_sql/README.md) has only a small paired trial.

## Design the experiment

1. Extract per-table critical seconds, parameter sizes, logical reads, CPU, lock and log waits, conversions, index maintenance, batch count and commit time. Distinguish time in the client from server bottlenecks before choosing a transport. Review [gzip and pipelining](../../focus-app/evidence/30/transport_next/README.md) and [prior edge transfer](../../focus-app/evidence/30/edge_sql/README.md) to avoid repeating byte-only wins.
2. Compare the default with a bounded typed stream that checks each exact row while submitting batches and rolls back on any discrepancy. Evaluate jobs and pool membership separately for ordering, nullability, collation and identity. Test deriving nonempty counts from the independent readback stream while still proving absence on every empty or deferred table. Preserve duration parity and duplicate detection.
3. Measure readiness inserts overlapping CPU-only snapshot preparation as a separate arm. If the resulting floor is still too high, estimate a design using immutable shared blocks for unchanged data with a cut-specific manifest. Identify any ownership, schema, retention or recovery policy change before proposing it. No shortcut around stored verification.
4. Repeat with Unicode, trailing spaces, nulls, duplicate IDs, missing blocks, altered bytes and a crash between the final insert and commit. Check [rollback evidence](../../focus-app/evidence/30/recovery_next/README.md). Reject a partial promotion or any replay that duplicates rows.

## Return

Show all 35 reporting tables reconciled, readiness records and snapshot verified, head advancement and old-cut readback. Rank experiments by source-worker wall seconds and lead time, with disk headroom, transaction log and recovery costs. Report the remaining source floor after each candidate.
