# Does SQL insert order help the checked snapshot write?

One synthetic line supplied 4,688 released jobs, 10,248 phases and 22,004 dependency edges. A restricted source worker wrote each of these three tables eight times. The [experiment](compare.py) used batched OPENJSON through the existing checked binary parameter. Every variant retained the same scope, column list, keys, indexes, constraints and byte limits. All 24 independent typed reads matched the sealed counts and digests. Each savepoint rollback left zero rows for its snapshot. The final normal acquisition then wrote and verified the snapshot.

| SQL statement | First sum, seconds | Second sum, seconds | Median sum, seconds |
| --- | ---: | ---: | ---: |
| Direct | 5.523 | 6.777 | 6.150 |
| Order by clustered key within the snapshot | 4.395 | 5.994 | 5.194 |
| Table lock | 4.359 | 4.465 | 4.412 |
| Both | 4.417 | 4.623 | 4.520 |

**Keep the existing statement for the application.** The fastest median was 28.3% lower, with table locking in a private single-writer test. Another worker or a dashboard reading an earlier scope may need those same tables. The trial cannot establish their latency or availability with that lock. Ordering alone was faster on both summed comparisons. Confirm the benefit on larger tables before adoption. No log growth was isolated in these savepoint trials. The [separate compression comparison](../storage_sql/README.md) observes whole database files.

## Reading the measurements

The existing streamed checks present dense edges and phases to the client in key order. The SQL trial also asks the server to order each batch. SQL Server chooses its own physical plan. Jobs use their normal provider order. The direct, ordered, locked and combined arms ran in this sequence and in reverse for each table. Each cell sums the same position across the three tables. With two observations, the median is the midpoint. The host also ran Python trials. Slower work can fall near either end of the sequence and the first and last positions are both direct. The experiment does not isolate caching, CPU contention or log pressure.

The timer includes preparing, checking, serializing and submitting the rows and checking the response. The reversible trials exclude savepoints, confirmation reads, rollback and final commit. The recorded driver intervals sit inside the total. The final unmodified write of all tables and readiness gaps reported 109,688 rows in 45 batches. It excludes the study writes. Peak RSS was 421 MiB. The marker for a shared dictionary and the dense encoding threshold were set to one job to exercise the large-input paths. The trial used seed 2601027 and one dated synthetic aircraft. No plan or publication was timed.

[Raw measurements](results.json) · [Offline tests](test_orders.py) · [Earlier heap comparison](../set_insert/README.md)

## Reproduce

In the project environment with the matching [protocol 3 wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction), Docker and a free local port 16393, run from the application directory

```bash
(
  set -euo pipefail
  export FOCUS_CONTRACT_SQL=1
  source tools/disposable_sql.sh
  bash tools/verify_sql_server.sh
  python -B -m evidence.30.index_next.compare > /tmp/index.json
)
python -m pytest -q evidence/30/index_next
```
