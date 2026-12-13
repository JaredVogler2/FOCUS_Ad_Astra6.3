# Persisting private fixture pages

In two synthetic trials, median elapsed time to persist 56 prebuilt pages fell by **40.2% and 44.7%**. The larger transaction showed mixed results. These measurements isolate local fixture storage. They cannot determine how much of the [515.499 s snapshot storage interval](../staggered/README.md#full-50-aircraft-pre-shift-timing) went to disk or predict SQL Server performance.

## What changed

The [fixture writer](../../../focus/data/fixture_store.py) creates the first snapshot inside a new private directory. A reader only sees its contents after a directory rename. During this step the writer creates each immutable projection page exclusively at its final name with mode 0600. It checks the write length, flushes and synchronizes every new file, and verifies the stored projection manifest. A single directory synchronization persists the page names before the worker revision and HEAD are created. The outer directory is still synchronized after the rename.

This removes an extra temporary file name, hard link, unlink and directory synchronization on every new page in the private directory. Outside this step the original publication path remains in use. A failed write, synchronization or verification aborts the transaction. Readers still validate the descriptor, file type and length, hash, canonical JSON, snapshot identity, SQL types, keys and ordering.

## Results

The [first trial](results.json) and [repeat](repeat.json) each alternate eight timed pairs after one warm-up pair. The [comparison](compare.py) uses the prior immutable writer from `0519416` by disabling only the private staging context. The two variants write to fresh directories on the same shared Linux host, pinned to one logical CPU. The receipts include Python 3.12.14, Xeon Platinum 8573C, CPU quota, source hashes, individual timings, peak process RSS and output hashes.

| Trial and timed operation | Median CPU, original → revised | Median elapsed, original → revised | Revised elapsed faster |
| --- | ---: | ---: | ---: |
| First, persist pages | 52.407 → 39.235 ms | 139.006 → 83.169 ms | 8 of 8 |
| Repeat, persist pages | 45.184 → 26.589 ms | 147.115 → 81.325 ms | 7 of 8 |
| First, entire table transaction | 835.368 → 949.830 ms | 913.642 → 1,085.532 ms | 2 of 8 |
| Repeat, entire table transaction | 1,342.357 → 1,289.058 ms | 1,448.852 → 1,350.484 ms | 7 of 8 |

Both runs used 2,048 generated rows for each of seven projection layouts covering jobs, dependencies, phases, demand, rework links, job requirements and pool members. The 14,336 synthetic rows used 8,173,624 bytes in 56 projection pages. Their output file hashes, page indexes, manifest, revision, display and HEAD matched every time. The fully checked transaction includes ordering, type validation, page encoding, writes, independent manifest verification, a small display index and atomic publication within the fixture journal. The comparison also verifies each committed snapshot outside the timer. Worker inputs, compressed snapshot transport, acquisition, scheduling, accepted plan publication and browser delivery are outside this trial.

The [failure tests](../../../tests/unit/test_fixture_page_staging.py) cover file and directory synchronization, page permissions, HEAD and rename interruptions, retry, existing files and staging scope. The targeted suite passed 126 tests.

## Reproduce

From `focus-app/` using the verification environment on Linux, keep a separate output path for new samples.

```sh
python -m evidence.30.storage_next.compare > /tmp/fixture-page-writes.json
python -m pytest -q --tb=short tests/unit/test_fixture_page_staging.py tests/unit/test_fixture_page_speed.py \
  tests/unit/test_dense_fixture_pages.py tests/unit/test_fixture_gzip.py tests/unit/test_fixture_projection_fastpath.py \
  tests/unit/test_dense_projection_stream.py tests/unit/test_fixture_seal.py tests/unit/test_fixture_decode.py
```
