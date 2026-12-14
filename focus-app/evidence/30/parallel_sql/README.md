# Does writing readiness records during snapshot preparation save time?

[Timing and checks](receipt.json) · [Paired study](compare.py) · [Thread timing](join.py) · [Recovery tests](test_join.py) · [Full acquisition baseline](../storage_sql/CAPACITY.md)

**The paired interval fell from 5.837 to 3.998 seconds on average**, a 31.5% reduction across the two measured operations only. Both concurrent trials finished sooner than either sequential trial. All four trials produced the same 6,153,687-byte snapshot identity and reporting manifest. Each acknowledged all 30,732 readiness records in seven batches totaling 5,453,028 JSON bytes and left no durable rows. The ordinary commit matched the input one record at a time in a separate 0.509-second read. Peak source worker RSS was 428 MiB.

| Arm, in order | Prepare s | Insert including rollback s | Overlap s | Elapsed s |
| --- | ---: | ---: | ---: | ---: |
| Sequential | 4.665 | 1.699 | 0 | 6.363 |
| Concurrent | 4.535 | 2.633 | 2.632 | 4.537 |
| Concurrent | 3.457 | 2.086 | 2.086 | 3.459 |
| Sequential | 3.649 | 1.663 | 0 | 5.312 |

The writer took longer when the CPU was also preparing a snapshot. The pair still finished sooner because nearly its entire write interval coincided with preparation. This single small series on a shared host includes cache and load variation. Its absolute duration and percentage cannot be extrapolated to all 50 aircraft.

The [full-scale source baseline](../storage_sql/CAPACITY.md) spent 91.475 s writing gaps and 137.068 s building the snapshot and preparing projections. Even hiding the full 91.475 seconds with no other changes would leave 1,048.778 s in acquisition. The 900 s cut-to-display goal still requires larger reductions throughout the pipeline.

## Boundaries

Run a restricted source worker on one fresh, fully dated synthetic aircraft, starting from the same reconciled inventory of 4,688 jobs in every comparison. At the end of admission, FOCUS has already sorted all its readiness records into an immutable sequence. Each member is a frozen record. Preparing the snapshot uses this same sequence and summary.

1. The calling thread builds the snapshot, reporting rows and projection manifest. It uses the protocol 3 trial wheel. The writer opens a fresh connection, takes the normal capture lock and uses the existing source repository to send all readiness records through checked binary SQL batches. Each SQL acknowledgement checks the byte count, digest, row count, source ID and transaction status.
2. In the control the writer begins after preparation. In the other arm the writer starts on its own thread. Both arms include connection, lock, insert, forced rollback and cleanup. A worker exception must reach the caller. Cancellation drains the writer. If both functions fail, the caller receives both errors.
3. Each trial forces rollback on its own connection. The control checks that the source run remains open and has zero readiness records. Four trials use the same run in sequential, parallel, parallel, sequential order. The snapshot ID, encoded size, projection manifest and acknowledged transfer totals must match. Preparation and write durations may overlap. The pair's elapsed time includes thread setup and teardown.
4. The normal serial path then runs once through source promotion. It checks typed reporting data and must commit the identical manifest and snapshot. A separate read compares the one-based ordinal and every field for every committed readiness record, including duplicates and nulls, through end of stream. That read is outside the paired timings.

The comparison tests overlap on a common in-memory admission. The concurrent arm always rolls back. It establishes neither commit safety in a concurrent pipeline nor a full acquisition time. Any adoption must hold a successful writer transaction until snapshot and manifest creation both succeed, avoid a producer wait while holding a lock required by the other operation and handle ambiguous commits by readback. Recheck worker loss, cancellation, source rejection and reconciliation at scale. No extra shift scheduling is involved.

## Reproduce

From a locked Python 3.12 environment with the protocol 3 wheel and Docker, run these commands inside the application directory. Choose a new output directory. The launcher installs, tests and removes its own local SQL Server.

```sh
bash evidence/30/parallel_sql/run.sh /tmp/gap-overlap
python -m pytest -q evidence/30/parallel_sql
```
