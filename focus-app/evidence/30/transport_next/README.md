# Dense snapshot inserts on SQL Server

The [paired receipt](paired.json) covers **42,688 rows in five tables** from one synthetic aircraft. Preparing the next batch while SQL Server handled the current one and using adaptive gzip together reduced the median summed insert time from 7.425 to 6.589 seconds. Gzip alone measured 6.593 seconds. Four rounds on a shared host cannot distinguish those two results reliably. Both features remain opt-in.

| Mode | Median insert time | Median time in driver calls | Change in median insert time | Batch parameter bytes | Rounds faster than plain |
| --- | ---: | ---: | ---: | ---: | ---: |
| Plain JSON | 7.425 s | 6.004 s | Reference | 26,323,035 | — |
| Prepare one batch ahead | 6.634 s | 6.103 s | −10.65% | 26,323,035 | 3 of 4 |
| Adaptive gzip | 6.593 s | 5.347 s | −11.20% | 6,427,530 | 3 of 4 |
| Both | 6.589 s | 6.025 s | −11.26% | 6,427,530 | 3 of 4 |

Each round sums the corresponding trial for each table and mode. The table reports the median of four such sums. Trials ran table by table, with each mode first once per table. The sums therefore combine intervals recorded at different times. The [offline test](test_paired.py) checks the order, counts, byte totals and timing calculations.

## What was measured

[The experiment](compare.py) used a clean worktree at `30159edf3c5e2be65caa2961a39ba37b7c6515f2`, Python 3.12.14 and pymssql 2.4.7 on a shared 4-vCPU, 16 GiB host. Peak source worker RSS was 451 MiB. The dated release-window fixture used seed 2601027 with 4,688 released jobs and complete eTRAC delivery dates. The experiment lowered both dense encoding thresholds to one job to exercise the large-fleet code on this smaller input.

| Snapshot table | Rows | Batches |
| --- | ---: | ---: |
| Phase | 10,248 | 2 |
| Edge | 22,004 | 5 |
| ReworkLink | 188 | 1 |
| JobRequirement | 4,688 | 1 |
| RoleDemand | 5,560 | 1 |

The timed region includes row preparation, type and size checks, JSON encoding, optional compression, transaction checks and SQL submission through the returned row count. Driver time is included in insert time and can overlap preparation. Only the owner thread issues SQL. The limits remained 10,000 rows and 4 MiB of uncompressed ASCII JSON per batch. Adaptive gzip selected all ten batches and reduced the combined parameter size by 75.58%. This figure excludes SQL text, the shared snapshot ID, driver quoting, binary-to-hex expansion and network framing.

Each trial ran under `focus_source_worker` in the same source transaction. Outside the timer, the worker read every stored column in key order, compared counts and SHA-256 with the table manifest, rolled back to the savepoint and checked the table was empty for that snapshot. The regular insert then ran with the defaults. The 80 trial inserts shared caches and transaction history. Three of five tables had only one batch, leaving no opportunity to overlap work within those tables.

The measurements exclude setup, the rest of admission, readback, rollback, the regular insert, commit, scheduling, publication and display. They provide no 50-aircraft deadline or production throughput result.

## Reproduction

Run from `focus-app/` with the project's Python 3.12 environment active and [locked dependencies](../../../requirements.lock) installed. The archived receipt can be checked without Docker or SQL Server.

```bash
python -m pytest -q evidence/30/transport_next/test_paired.py
```

For a new measurement use a dedicated Linux test host with local Docker, OpenSSL and free loopback port 16393. **The verifier drops and recreates the test database.** Use the [disposable SQL helper](../../../tools/disposable_sql.sh) inside its own subshell. It starts SQL Server 2022 Developer, generates temporary credentials and stops the container at exit. [The replica helper](../../../tools/benchmark_replica.py) derives its fixture `FOCUS_SQL_*` settings from the disposable environment and creates restricted logins. Keep the output outside the clean worktree.

```bash
(
  set -euo pipefail
  trial=$(mktemp -d)
  git worktree add --detach "$trial/source" 30159edf3c5e2be65caa2961a39ba37b7c6515f2
  (
    cd "$trial/source/focus-app"
    unset FOCUS_ROLE
    source tools/disposable_sql.sh
    bash tools/verify_sql_server.sh
    export FOCUS_CONTRACT_SQL=1
    python -B -m evidence.30.transport_next.compare > "$trial/paired.json"
  )
  git worktree remove "$trial/source"
  printf '%s\n' "$trial/paired.json"
)
```

Each run uses a fresh scope and new evidence IDs. Expect different hashes, compression sizes and timings. The archived test pins the arithmetic of this particular measurement.

## Checking the manifest during upload

A [second experiment](stream.py) at `909ff25` measured the additional manifest check and upload together. The first manifest still covers the original projections. For five dense scalar tables the alternative hashes the ordered typed values again while feeding the same tuples into SQL. It must see the end of the stream, verify the count, strictly increasing keys, snapshot ID and digest, and pass independent SQL readback. Keep this trial disabled for production. A failed write must roll back the entire transaction.

[Three paired rounds](stream.json) under the disposable source role used the same one-aircraft shape. Median wall time sums the five tables within each round. These times include the second manifest check, which the first experiment excluded.

| Mode | Round 1 | Round 2 | Round 3 | Median |
| --- | ---: | ---: | ---: | ---: |
| Separate check and insert | 10.620 s | 9.579 s | 8.840 s | 9.579 s |
| Separate check, one batch ahead and adaptive gzip | 9.569 s | 8.368 s | 9.766 s | 9.569 s |
| Ordered check during upload, one batch ahead and adaptive gzip | 9.088 s | 7.824 s | 8.594 s | 8.594 s |

The last configuration reduced the median by 10.3% versus the first. Ordering and overlap changed together. The host was shared. On a deliberately corrupted edge digest, SQL held 20,112 uncommitted rows before the savepoint rollback. Zero rows remained for the snapshot in that table afterwards. Successful trials also read back all fields and rolled back outside the timer. The ordinary final insert and source checks still ran. Peak source RSS was 451 MiB. Reproduce with the same disposable procedure above at `909ff257fade0896fc37cf7b9d85dd18197eec63` and run `python -B -m evidence.30.transport_next.stream` in place of the first comparison.
