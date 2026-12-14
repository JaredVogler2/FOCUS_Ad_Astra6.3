# Can a new cut reuse yesterday’s order list?

**The new orders occupied 4.12 MB against 95.11 MB for the complete next cut.** Sending just those rows could reduce this feed's uncompressed JSON volume by 95.66% under an append-only assumption. The [trial](measure.py) still reads the entire next cut independently. It proves an exact reconstruction in this fixture. A real change feed also has to cover deletions and updates such as completions, reopens and revised durations.

The [CS722 example](../horizon/CS722.md) assumes 4,500 baseline tasks and 3,000 potential repairs per aircraft with 80% of repairs at positions 2 and 3. This experiment models new releases only, with no work completed. It measures the master order list separately from linked datasets and scheduling.

| Stream | Aircraft | Rows | Repairs included | Bytes |
| --- | ---: | ---: | ---: | ---: |
| Oct 26, 2026 at 05:40 Eastern | 50 | 204,675 | 15,675 | 90,988,020 |
| New through Oct 27 at 05:40 Eastern | 26 | 9,225 | 3,600 | 4,123,800 |
| Next complete pull | 50 | 213,900 | 19,275 | 95,111,820 |

The [receipt](results.json) records SHA-256, clocks and counts. Each record is canonical UTF-8 JSON plus a newline. Both merge paths matched the complete next pull's SHA-256, byte count and row count. The parsed version also checked the repair and aircraft counts. Byte totals exclude framing outside the files, producer evidence, compression and all other feeds.

## One measured run

| Work | Elapsed seconds | CPU seconds |
| --- | ---: | ---: |
| Build first synthetic source | 3.268 | 3.251 |
| Stream, hash and store the initial list | 3.940 | 3.892 |
| Capture, hash and store new orders | 1.361 | 1.361 |
| Build next synthetic source independently | 1.755 | 1.754 |
| Read and hash the complete next list | 2.363 | 2.363 |
| Verify, parse, merge and re-encode cached rows | 4.385 | 4.347 |
| Alternative verification using encoded records | 0.824 | 0.824 |

Capturing new orders, checking the complete independent pull and verifying the encoded merge totaled **4.548 s**, excluding both fixture setups and the previous cache. This exceeds the independent pull alone. The two merge variants ran in the order shown and may benefit from warm files. The trial used one pinned CPU and 60 MiB peak process RSS on a shared Linux host. File streams buffer a bounded number of records, with an aircraft set for the counts. The temporary raw files are removed on exit. No SQL execution, network transfer, durable publication, source admission, scheduler or browser was timed.

## Why a change count alone is insufficient

- The [generator](../../../focus/data/fullscale_fixture.py) streams arrivals across related tables. Filtering that iterator to master orders still incurs work for other tables. The fresh next cut uses a separate fixture and complete iterator.
- In this fixture each record has a unique increasing lifetime number across lines. Both merge paths order by that number and reject duplicates. Production identity remains the line and shop order identifier. A model-level job identifier on its own cannot identify an order.
- Both input files keep their original values and hashes. The original fixture emits new rows with its own Oct 26 load clock. The independent next fixture explicitly sets **all** load clocks to the Oct 27 cut. The two projections reproduce that specific generator behavior in memory, including the new clock in the final digest. Real load times must come from the producer. Never manufacture freshness by resetting them. The encoded check assumes the flat canonical fixture schema and a uniform clock. It cannot replace typed validation.
- The [tests](test_delta.py) reject a same-count correction, a deletion, a missing arrival, a duplicate key, damaged cached content and a changed source clock. Those corrections are detected by comparison to a separately obtained complete reference. Without a trusted revision covering the whole interval, including removals and corrections, retain the full pull. See the [producer coverage requirements](../pnet_reuse/README.md) for an analogous dependency feed.

## Reproduce

From `focus-app/` run the offline tests, then the optional measurement under Linux. Replace CPU 2 with an allowed CPU on the host. The temporary directory needs about 100 MB free. Compare stream evidence across runs. Timings, revision and host can differ.

```sh
.venv/bin/python -m pytest -q evidence/30/delta_next
(ulimit -v 1400000 && taskset -c 2 .venv/bin/python -B -m evidence.30.delta_next.measure) > /tmp/orders-next.json
```

## Updates, deletions and a verified file for staging

The [offline utility](../../../tools/order_delta.py) accepts net changes for each **aircraft line and order identifier**. The [mixed trial](mixed.py) starts with the same 204,675 orders. It applies 9,225 inserts, 500 completions and three removals. The [result](mixed.json) matched a separately generated set of **213,897 rows** including the original load times for unchanged work. The resulting file also matched the expected SHA-256 on disk. This trial uses canonical database timestamps, a different clock assumption and SQL key order. Its digests differ from the append-only experiment above.

| Measured work on one pinned CPU | Elapsed |
| --- | ---: |
| Set up both dated fixtures and original station counts | 4.181 s |
| Generate the old file and the change file together | 6.293 s |
| Generate and hash the independent current list | 4.951 s |
| Validate records, merge, verify digests and write the file | 8.358 s |
| Read the stored file and check SHA-256 | 0.119 s |

The change file occupied 5,127,079 bytes against 95,982,576 for the complete new list, **94.66% fewer bytes**. The prior file was 91,806,720 bytes. The process peaked at 69 MiB RSS. The time to verify and write alone exceeded the time for a complete local generation and hash. This could help a network-bound exchange where the producer can confirm the current list efficiently. No production savings or SQL transaction times are implied.

The experiment uses the cut at October 27 with a source load five minutes earlier for newly written and updated rows. It marks the first 50 baseline orders on each of the first ten lines complete and removes one later baseline order from each of the first three lines. These are data changes to test a transfer. No work, removal or completion is authorized. The separate reference uses the new full fixture and the original station counts to reconstruct which orders were already visible. Both paths use the same synthetic rules for edits. This only exercises the master list. A real change to scope or work in progress can affect **all** orders on a line and the associated feeds.

### Producer contract

Run on a protected Linux runner in a private directory. Provide the following inputs from the same consistent revision. The upstream system must independently attest scope, exact coverage through the cut, the digest of the original file, the digest of the change file, and the expected content digest and count for the complete current list. Keep the confirmation in separate trusted storage. A checksum by itself grants no authority.

- Supply canonical UTF-8 JSON Lines with LF endings, ordered by numeric line and then the order identifier as UTF-16LE bytes, matching the registered source query. Both input files require unique business keys. The prior file contains complete typed [master rows](../../../queries/source_inputs/master_task_list.sql). Each change contains exactly `op`, `line`, `soi`, `before_sha` and `row`. Require the source to resolve successive edits to the same key into one net operation. Retain raw events separately for audit.
- For `INSERT`, send a null prior hash and a complete new row. For `UPDATE`, send the complete replacement and the SHA-256 of the prior canonical row excluding LF. For `DELETE`, send that prior hash and a null row. A key change requires a delete and an insert. Keep producer load times intact. Reject oversize records above 16 KiB, invalid values and duplicates. Never shorten the order number to fit a field.
- The `confirmation` object in [mixed.json](mixed.json) illustrates the required fields. Whole-file hashes include every newline. Bind both UTC cutoffs, the scope and the dataset to the authenticated producer run. If change coverage, a unique key or a trusted current digest is unavailable, use the complete extract with its full duplicate audit. The utility rejects errors and creates a fresh local output using an atomic hard link after verification. It cannot overwrite an existing file. The company loader must still enforce freshness, authenticate input and reconcile all related tables before staging. No output from this command is an approved stage receipt.

```sh
python -m tools.order_delta --scope "$SCOPE" --cutoff-utc "$CUT_UTC" \
  --prior "$PRIOR_FILE" --changes "$CHANGE_FILE" --confirmation "$PROTECTED_CONFIRMATION" \
  --output "$NEW_FILE"
```

### Reproduce with no database

The instrumented runs used a shared Linux worker and a development checkout. The archived results identify the parent commits and source hashes. No order files are in the repository. Use a CPU available to the process.

```sh
python -m pytest -q tests/unit/test_order_delta.py evidence/30/delta_next
(ulimit -v 1400000 && taskset -c 2 python -B -m evidence.30.delta_next.mixed) > /tmp/mixed-orders.json
```
