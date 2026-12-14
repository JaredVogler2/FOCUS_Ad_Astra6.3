# Can the next shift reuse an earlier SQL snapshot?

**Two different days passed readback. Bulk copying was slower overall.** On one synthetic aircraft, the proposed writer transferred 33.5% fewer JSON bytes across five reporting tables. Its mean combined write time grew from 5.193 to 5.688 seconds, before counting the first day's 1.226 seconds to build a 6,072,816-byte index. Keep the direct writer. A data transfer reduction alone is insufficient to meet the pre-shift deadline.

[Raw measurements](receipt.json) · [Test harness](compare.py) · [Producer](refresh.py) · [Copy logic](transfer.py) · [Full-density starting point](../storage_sql/CAPACITY.md)

## Two different source cuts

A new disposable SQL Server 2022 instance started with one staggered aircraft and synthetic eTRAC dates. On October 26, 2026, the restricted source worker retrieved 4,688 open jobs, 10,248 phases and 22,004 edges. The control replayed the same request with no extra inserts. A preliminary attempt to start the next day's pipeline while the first had pending steps returned `CONTENDED`. This is the expected protection against overlapping runs.

For the recorded comparison, after replay the app and retention roles intentionally terminated their pending steps through the ordinary lease and failure procedures. No schedule or publication occurred. The fixture producer then checked the source head, receipts and every dataset against the expected starting inventory in one transaction. It refreshed the fixture, including 188 newly written repairs, verified completion of B-10-00002 on line 1201 and a duration revision from 25 to 40 minutes for B-10-00003. The October 27 cut had 4,876 jobs, 4,875 open, 10,623 phases and 22,387 edges. The second request replay again wrote zero rows.

All 35 tables matched the stored manifests. Version 1 had 78,956 reporting rows, version 2 had 80,260. The control verified version 1 again after version 2 completed. The only source mutations are confined to the guarded synthetic producer. Both commits used the ordinary direct binary trial. This tests retention of source history. Neither pipeline produced a frozen work plan.

## What changed under the same key

The worker compares ordered primary keys and SHA-256 hashes of every validated field except the snapshot ID. For the second cut it inserts new and revised rows in bounded batches. To copy unchanged rows it excludes changed and removed keys from the older version via a temporary indexed table. The prototype limits this list to 32,768 keys per table. It rejects excess changes. A general deployment would need a safe full-write fallback and independent checks of cache lifecycle and scale.

| Table | Copied | Added | Revised | Removed | Direct s | Copy s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Edges | 5,559 | 384 | 16,444 | 1 | 2.445 | 3.317 |
| Phases | 10,168 | 376 | 79 | 1 | 1.641 | 1.300 |
| Role demand | 5,559 | 188 | 0 | 1 | 0.709 | 0.717 |
| Job requirements | 4,688 | 188 | 0 | 0 | 0.366 | 0.315 |
| Rework links | 188 | 188 | 0 | 0 | 0.033 | 0.039 |
| **Total** | **26,162** | **1,324** | **16,523** | **3** | **5.193** | **5.688** |

Revised means at least one field changed, which can include refreshed evidence. A stable key alone would have silently carried over 16,523 stale values. The uncompressed JSON total per attempt fell from 26,947,751 to 17,908,612 bytes including exclusions. These are payload sizes, excluding protocol and database overhead. Edges dominated the result. Their extra work outweighed all savings elsewhere.

Each table ran direct, copy, copy, direct in the same source transaction, with the destination initially empty for the new snapshot ID. Every attempt checked the typed SQL digest of the complete destination against the independently generated manifest, rolled back to a savepoint and verified zero remaining rows and the same transaction owner. Timings include row preparation, local index reads for copy, conversion and inserts. They exclude verification, rollback, the subsequent direct commit and replay. The mean sums of the separate readbacks were 2.115 and 1.756 seconds. Two observations per arm on a shared host are insufficient for conclusions about small differences. The instrumented second worker includes all 20 extra attempts.

## Reproduction

Use the locked Python 3.12 environment, the protocol 3 synthetic Rust wheel and Docker from the application directory. Use a new output directory each time. The script creates and removes its own SQL Server, installs and tests the schema and sends disposable login details only to the role process through its input pipe.

```sh
bash evidence/30/reuse_sql/run.sh /tmp/two-cuts
python -m pytest -q evidence/30/reuse_sql
```

The offline tests include 729 combinations of insertions, changes and deletions across three slots. The archived worker records the source tree and driver hashes. Database replay creates new source IDs, timings and evidence hashes. No production database or external credentials are involved.
