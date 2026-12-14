# Recovering the next day's SQL snapshot after an interrupted write

**Both source versions passed full readback.** For one synthetic aircraft the October 27 cut added 188 repairs, verified one completion and revised another job's labor and elapsed duration. Interruptions at three points exercised rollback and recovery. The earlier October 26 cut stayed readable throughout. All 30,833 readiness records from the second cut matched their expected values and sequence numbers after a worker restart. The restarted process wrote zero new readiness records.

[Measurements](receipt.json) · [Study](compare.py) · [Archived checks](test_seal.py) · [Transaction coordination](../../../focus/data/gap_writer.py) · [Timing comparison](../parallel_sql/README.md) · [Source updates](../reuse_sql/README.md)

## How the transaction works

The source worker finishes reconciliation and reads the metadata required to construct the manifest before taking a SQL update lock. One thread opens its own connection, locks the capturing run, checks for previous rows and sends the immutable readiness sequence. The caller prepares the snapshot and reporting manifest without touching SQL while the thread holds the lock. The thread receives a completed manifest only after successful exit from preparation. It validates the manifest bytes, scope, run, fixture namespace and skew. It calls the ordinary completion procedure inside the same outer transaction and commits once. A failure before commit rolls back the entire change. All pending work finishes before the caller rejects, retries, verifies or promotes the run.

This path is available only through an explicit synthetic trial for a fresh fixture SQL source run. A replay keeps the ordinary input checks. A sealed run rebuilds from the captured datasets, checking snapshot identity, reporting manifest and exact readiness values before storing the new snapshot. The source head moves only after independent verification of the committed reporting rows. Fixture file and live paths keep their previous order. The main cutoff, eligibility, economic, snapshot and promotion rules are unchanged.

## Evidence

| Event | SQL readiness records | Reporting rows in new snapshot | Current source version |
| --- | ---: | ---: | ---: |
| October 26 admission complete | 30,732 | 78,956 | 1 |
| October 27 preparation cancelled | 0 | 0 | 1 |
| Completion procedure returned, outer transaction interrupted | 0 | 0 | 1 |
| Source seal committed, reporting write interrupted | 30,833 | 0 | 1 |
| New process reconstructed and verified October 27 | 30,833 | 80,260 | 2 |

The first two cancellations are controlled rollback probes inside a real second-day capture. The first cancels a pending manifest and the second uses a minimal synthetic marker to exercise the procedure then forces an exception before commit. Both writes acknowledged all 30,833 rows in seven batches. Neither probe stored a seal, readiness records or a snapshot. Both left the capture open. A real admission rejection can be terminal and can require a new key. These probes do not imply that every error is retryable.

With the real manifest the source seal and gaps committed together. Then the reporting writer raised a transient SQL error after sending all 80,260 rows but before committing the snapshot. No new snapshot or reporting rows remained. The step was pending with one attempt. Another restricted source process used the same pipeline, cutoff, stage receipt, source ID and sealed manifest. It recorded the second attempt, promoted version 2 and preserved the previous version. The control reread all 35 reporting tables of version 1 following each process. The final same-key replay did no inserts and left all step records unchanged.

The first cut reached the end of acquisition in 41.265 s. The second cut reported the injected failure at 34.920 s and the recovered step at 68.868 s on a common timer, including extra probes and independent checks between processes. Peak source RSS was 430 MiB. Timing excludes fixture setup, final external checks and pipeline shutdown. Both cuts were acquisition-only. The app and retention roles intentionally stopped remaining work through ordinary failure procedures. No accepted plan or display resulted.

The [unit checks](../../../tests/unit/test_gap_writer.py) cover cancellation before and after handoff, failures on either thread, duplicate delivery, thread termination and observer context. [Repository tests](../../../tests/unit/test_sql_source_seal.py) check invalid stamps, scope, role and transaction rollback. A process loss at the exact commit boundary can still have an ambiguous outcome. A restart must always read the durable source state before deciding which path applies. These probes simulate exceptions and a process restart, without disrupting the SQL Server host or network.

## Reproduce

Use the locked Python 3.12 environment with the synthetic protocol 3 wheel and Docker. Choose a fresh output folder. The launcher creates and removes a dedicated local SQL Server. The installer stays outside worker processes.

```sh
bash evidence/30/seal_sql/run.sh /tmp/next-snapshot
python -m pytest -q evidence/30/seal_sql tests/unit/test_gap_writer.py tests/unit/test_sql_source_seal.py
```
