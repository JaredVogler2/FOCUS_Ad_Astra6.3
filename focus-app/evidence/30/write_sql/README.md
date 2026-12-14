# Can FOCUS keep the previous snapshot readable during a faster insert?

**Yes, in this two-day, one-aircraft SQL Server experiment.** A second connection rechecked the complete previous table while the next snapshot's rows were uncommitted. It saw zero new rows in all eight checks. The two tables took 4.014 seconds to insert with a table lock compared with 5.136 seconds using ordinary inserts, averaging two samples per table and method. This is a local 21.9% reduction in those two operations. The application writer remains unchanged.

[Measurements](receipt.json) · [Driver](compare.py) · [Archive checks](test_write_sql.py) · [Previous two-cut study](../reuse_sql/README.md)

## How the test worked

The source worker acquired two independent synthetic cuts on October 26 and 27. The inventory grew from 4,688 jobs to 4,876, one completed. All 35 tables passed manifest verification at both cuts, covering 78,956 and 80,260 rows respectively. Replaying each key inserted zero rows. Rechecking the first manifest after committing the second returned the same counts and hashes.

On day two the experiment used the generated insert and changed just the SQL Server table hint. Each pair of tables used identical payloads, batching, transactions, JSON checks and typed readback. For each table the order was ordinary, table lock, table lock, ordinary. Each sample had a savepoint. The writer checked every row against the new manifest, rolled the trial back to zero new rows and confirmed the same healthy transaction before the normal write.

| Table | Rows | JSON bytes | Ordinary insert (s) | With TABLOCK (s) | Read prior table (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Dependency edges | 22,387 | 18,710,199 | 3.744, 3.060 | 2.736, 2.612 | 1.081–1.375 |
| Job phases | 10,623 | 5,141,014 | 1.976, 1.492 | 1.326, 1.353 | 0.564–0.841 |

The reader was a separate restricted source worker with a three-second lock timeout and read-committed snapshot isolation. Its timing includes connection startup, role checks, checking for partial results and reconstructing the full prior table. It was outside the insert timer. Dashboard viewers do not have source worker permissions.

These samples share a transaction and warmed database. SQL Server can retain escalated locks beyond a savepoint rollback. The first ordinary insert for both tables was slower than the last. Multiple writers, cleanup and concurrent publication at fleet volume still need testing before changing the writer. The driver deliberately stops after acquisition. No solve or dashboard time is included.

## Reproduce

From the application directory with the locked environment, a free loopback port 16393 and Docker, choose a fresh output path.

```bash
PATH="$PWD/.venv/bin:$PATH" bash evidence/30/write_sql/run.sh /tmp/focus-write-check
.venv/bin/python -m pytest -q evidence/30/write_sql
```
