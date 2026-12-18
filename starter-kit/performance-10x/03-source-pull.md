# 03 · Pull only trustworthy changes and bound capture memory

Follow the [shared review rules](README.md#rules-shared-by-all-prompts). Review only unless implementation is requested separately.

Review the loader contract and identify work that can be avoided on consecutive shifts without changing what was knowable at the cut. Provide separate plans for cold start and a normal refresh.

## Inspect

- [Producer contract](../../focus-app/docs/execution/GITLAB_DATA_PIPELINE.md), [external invocation](../../focus-app/ops/pipeline_role.sh#L56-L67), [master order query](../../focus-app/queries/source_inputs/master_task_list.sql) and [PNET source](../../focus-app/queries/source_inputs/pnet_dag.sql). Establish the earliest actual pull, consistent source generation and authorized scope.
- [Dataset batches](../../focus-app/focus/data/datasets.py#L367-L396) fetch 5,000 rows at a time. Trace [retained rows](../../focus-app/focus/data/datasets.py#L117-L159), [capture ordering](../../focus-app/focus/data/acquisition.py#L290-L351) and [durable journal and readback](../../focus-app/focus/data/capture_journal.py#L22-L145). Bounded fetch size alone does not bound peak memory.
- [Master order history trial](../../focus-app/evidence/30/refresh_next/README.md) reduced exchange bytes by 94.66% for one input. It did not time all feeds or delivery to users.

## Design the experiment

1. Build a feed matrix with grain, join key, update volume, query and transfer time, revision, event time, observation time, corrections, removals, freshness and independent completeness evidence. Flag missing producer capabilities. Inspect predicates and plans for unnecessary scans or conversions. Keep contemporaneous reads in one consistent cut.
2. Compare full capture with a verified base plus changes for eligible feeds. Reconcile against an independent full census. Exercise a same-count replacement, backdated correction, reopening, disappearance, missed changes, changed calendar, revoked certification and a station-load update. Preserve completed anchors and released future work. Never infer a deletion from a partial pull.
3. Compare one canonical typed pass into a bounded spool and digest with current materialization and serialization. Preserve ordering, source timestamps, precision, drift detection, journal bytes and separate stored readback. Measure RSS, copy count and full worker wall time.
4. Specify when to reload a feed, rebuild the complete cut or block promotion. A warm-up that reads the target cut starts its clock. Account separately for continuous background collection, reconciliation and cold restart.

## Return

For each feed recommend verified changes, full read or blocked. Show exact parity checks, a failure-injection matrix and the portions of lead and manager time each change can affect. Do not infer a factory query cost from the synthetic staging database.
