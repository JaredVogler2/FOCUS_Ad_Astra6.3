# Projection page checks

The [50-aircraft sample](snapshot.json) covers 7,168 rows on 28 pages, totaling 6,049,991 bytes. Its synthetic source had 375,000 jobs and 14,381 projection pages. The script read four pages each from the edge, phase, job, role demand, rework link, job requirement and pool member tables. The pages came from offsets of 0, 25, 50 and 75 percent of each table's page count, rounded down.

[Generated layouts](generated.json) provide a second run with the same tables, page counts and row counts. Those rows exercise field types and include non-ASCII strings. They are independent examples of column values, without aircraft or predecessor semantics.

Each result retains all ten alternating timing pairs and source hashes. Medians below measure process CPU in milliseconds. The page read and manifest measurement already includes reading the pages. Writer preparation covers sorting, column conversion and SQL wire normalization of previously materialized rows. It excludes source providers, actual disk writes and sync.

| Input | Operation | Control | Revised | Change | Pairs faster |
| --- | --- | ---: | ---: | ---: | ---: |
| Fleet sample | Page read | 241.684 | 159.580 | −33.97% | 9/10 |
| Fleet sample | Page read and manifest | 366.851 | 287.994 | −21.50% | 10/10 |
| Fleet sample | Writer preparation | 105.970 | 82.938 | −21.73% | 9/10 |
| Generated layouts | Page read | 157.447 | 179.968 | +14.30% | 7/10 |
| Generated layouts | Page read and manifest | 386.583 | 365.419 | −5.47% | 6/10 |
| Generated layouts | Writer preparation | 157.102 | 134.121 | −14.63% | 10/10 |

Page reads alone were slower by median on the generated layouts, despite being faster in seven individual pairs. Host load varied. Neither measurement predicts the wall time of reading all 14,381 pages. Peak RSS was 46,384 KiB for the fleet sample and 52,796 KiB for generated layouts, including controls. Neither run scheduled work, connected to SQL Server, published a plan or checked a production environment.

## Integrity

The [comparison](compare.py) verifies page hashes, byte counts, row equality, canonical serialization, index equality, SQL-normalized manifests and the independent projection checks before timing. Both readers produced the same sample digest. The revision header and page files are read directly, without a fixture transaction or changes to the source directory.

The reader retains the byte limit and file checks. Flat ASCII pages use a per-thread decoder that rejects floating-point and non-finite values. The decoded rows must serialize to the original canonical bytes before the first row is exposed. A duplicate field name cannot pass this check because an object decoded to a dictionary has only one entry per name. Unicode and nested fields retain the general strict decoder. Every row on the page must match the expected snapshot identity. Writers and readers continue to use the SQL type, length, range and nullability checks. Each SQL row is still hashed as an independent JSON array plus one newline, so text containing `],[` cannot affect row boundaries.

The [focused tests](../../../tests/unit/test_fixture_page_speed.py) include rehashed malformed pages, duplicate fields, invalid Unicode, aliased escapes, invalid numbers, late-row identity changes, detached concurrent reads and parity with the SQL validators.

## Reproduce

Use this application directory with its virtual environment active. Supply a separate checkout of `aa2143e` for the control. The script checks the hashes of both control modules before loading them. Run the generated workload without needing a full snapshot.

```bash
(ulimit -v 490000 && PYTHONPATH=. PYTHONHASHSEED=42 nice -n 15 python -B \
  evidence/30/page_speed/compare.py /path/to/aa2143e/focus-app)
python -m pytest -q tests/unit/test_fixture_page_speed.py tests/unit/test_dense_fixture_pages.py \
  tests/unit/test_projection_manifest_speed.py tests/unit/test_snapshot_projection_bulk.py
```

To sample a synthetic production-density fixture with 50 aircraft and seed 2601027, append `--snapshot-directory /path/to/journal/<snapshot-slot>` to the comparison command. Supply the snapshot directory containing its `HEAD`, worker revision and immutable row pages. The complete journal is separate from this evidence. The script records the selected index digest, sample manifest digest and source revision digest for comparison. Different source runs can produce different identifiers and hashes.
