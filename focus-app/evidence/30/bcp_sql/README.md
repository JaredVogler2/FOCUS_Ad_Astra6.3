# Checked bulk copy into a temporary SQL table

**Keep the current projection writer.** In an isolated SQL Server 2022 trial, loading 36,940 synthetic rows through a temporary heap with protected text took 6.819 s on average. Inserting the same records with the existing binary OPENJSON trial took 5.771 s. Bulk copy added 18.2% to measured write time. A second trial avoiding the text rewrite was essentially tied on elapsed time and used 41.9% more worker CPU.

[Protected text](compare.py) · [First receipt](receipt.json) · [Guarded inputs](guarded.py) · [Second receipt](guarded.json) · [Offline checks](test_bcp.py)

## Why text needs special treatment

The pinned Python driver is pymssql 2.4.7. In a private temporary table on a restricted worker connection, unmodified bulk copy failed to preserve an empty string and a string ending in a space. The [probe](compare.py) reads SQL bytes to detect these changes. The first design appends a nonblank character to each non-null text value and removes exactly that last character during the indexed copy. This keeps trailing spaces, literal suffix characters and empty values separate from SQL NULL. Its six cases include supplementary Unicode characters and a long value. The study sends ISO text for dates and timestamps and explicitly converts on the server. An exploratory direct datetime2 binding failed. The six-case probe verifies microseconds.

Preliminary checks also found that this driver did not acknowledge the batch when the worker session used NOCOUNT ON. The experiment sets NOCOUNT OFF only during the private bulk copy, restores it on success, and checks the setting and transaction after each batch. SQL or driver errors must abort the enclosing transaction and discard its connection. Both experiments target an isolated synthetic database.

The second trial checks the text before sending a batch. It passes other validated values unchanged, omitting the added character and SQL text functions. When a non-null text field is empty or ends in whitespace, the experiment rolls back to the savepoint preceding heap creation, checks the original session and transaction, then sends the complete immutable table through the reference JSON writer. Only that input condition permits a retry. A SQL error, incorrect row count or changed transaction is fatal. Offline tests inject the fallback after a valid first batch. The JSON retry timer, if used, excludes abandoned work and cannot count as a successful bulk-copy timing.

## Trial design

Each run used one synthetic aircraft with 4,688 jobs, 10,248 phases and 22,004 edges, seed 2601027, complete synthetic material dates and forced dense representation. The direct path used the same [typed SQL comparison](../typed_sql/README.md) as the earlier JSON study. The source worker used its ordinary restricted login, without any grant for bulk loading FOCUS tables. Only the session-local temporary heap received bulk copy. A conventional INSERT SELECT applied the actual target indexes and constraints. The existing catalog, scope checks, converters and 10,000-row and 4 MiB logical JSON limits stayed in force. All nine batch boundaries are reconciled against the direct writer. The byte count measures the equivalent JSON, excluding protocol and network overhead.

For each table the direct writer ran first and last, with two bulk-copy trials between. Each time below sums the corresponding positions of the three table trials. It includes preparing checked bindings, loading data, checking acknowledgments, maintaining indexes, creating and removing the heap and copying to the target where applicable. Readback and rollback are timed separately. The aggregate is not a contiguous acquisition or planning clock.

| Isolated run and method | First sum, s | Second sum, s | Mean, s | Mean Python worker CPU, s |
| --- | ---: | ---: | ---: | ---: |
| Protected text trial, direct | 6.314 | 5.228 | 5.771 | 1.794 |
| Protected text trial, bulk copy | 6.653 | 6.986 | 6.819 | 3.145 |
| Guarded trial, direct | 6.674 | 6.207 | 6.440 | 2.094 |
| Guarded trial, bulk copy | 6.003 | 6.961 | 6.482 | 2.970 |

All six guarded bulk-copy table attempts used the intended transport. None fell back to JSON. Both experiments preserved all 36,940 records and yielded a combined 24 matching typed readbacks. Measured worker peaks were 421 MiB and 422 MiB respectively, excluding SQL Server. Compare paired timings within each run because the servers were freshly created and other host work differed.

In the first trial the bulk-copy calls and their count checks took 1.669 s on average. Copying to the indexed target and dropping the heap required another 3.415 s. Faster loading alone leaves significant costs in checked binding and the indexed write.

Each measurement read the actual target back in typed key order, required the exact precomputed table count and SHA-256 digest, and rolled back to zero rows in the same committable transaction. After the trials, the original writer alone committed and verified the source snapshot. Transient tables and the database disappear with the worker and disposable server. No runtime or production policy was changed. Cache order and concurrent host activity can affect these small samples. They cannot establish a full-density runtime.

## Reproduce

From the application directory with the locked Python environment, [protocol 3 native wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction), local Docker and a free port 16393, use new output directories. Each script installs and verifies its own SQL Server database.

```sh
bash evidence/30/bcp_sql/run.sh /tmp/focus-bcp
bash evidence/30/bcp_sql/guarded.sh /tmp/focus-bcp-guarded
python -B -m pytest -q -p no:cacheprovider evidence/30/bcp_sql
```
