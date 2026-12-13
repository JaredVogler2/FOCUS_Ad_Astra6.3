# Stage 30 snapshot binding and readback CPU

The [receipt](results.json) compares the old and current Python paths on 9,338 synthetic rows sampled from seven snapshot tables. It contains the source revision, module hashes, generator policy, seed, hardware, package versions, table sizes, process peak RSS and all timings. The measured program neither connects to SQL Server nor runs the scheduler. It omits driver work, storage, transaction logging and commits. These results cannot establish SQL throughput or a shift deadline.

| Median process CPU over three paired runs | Control, ms | Current, ms |
| --- | ---: | ---: |
| Manifest precheck, binding and parameter construction | 254.204 | 206.995 |
| Independent hash over simulated readback | 165.827 | 90.134 |
| Combined | 420.031 | 295.823 |

The new writer preserves the full manifest check before the first insert. Complete rows with SQL-native text, integer and Boolean columns can pass directly to the common bulk writer, which checks types, required columns, ranges, lengths, snapshot identity and batch limits. Dates, wall clocks, instants, identifiers and decimals keep their typed conversions. The readback digest now encodes validated row values directly in schema order. It continues to check every field and independently compare counts and hashes before promotion.

[The experiment](measure.py) takes every sixth row from each of the stage 04 synthetic line 1201 tables, fills missing nullable fields and uses DDL column order. This selection can separate related rows. A capture cursor compares each parameterized command and all bound JSON bytes. The independent reader hashes all fields in primary-key order and compares every table against its manifest. Both paths run once before timing and alternate order across the three pairs. The [unit tests](../../../tests/unit/test_snapshot_projection_bulk.py) cover all 35 snapshot layouts, Unicode, invalid data, nullable values, time precision, scope and nested or concurrent timing observers.

The optional `focus.data.sql.observe_bulk_inserts()` context manager records counts, bytes, batches and elapsed time for successful bulk calls, including encoding and driver work. Check transaction completion separately. There is no row data or connection material in these metrics.

Reproduce in the development environment from `focus-app` with assertions enabled.

```sh
nice -n 15 .venv/bin/python -B -m evidence.30.projection.measure
nice -n 15 .venv/bin/python -B -m pytest -q tests/unit/test_snapshot_projection_bulk.py tests/unit/test_projections.py tests/unit/test_sql_bulk.py tests/unit/test_projection_manifest_speed.py tests/unit/test_fixture_projection_fastpath.py tests/unit/test_work_projection.py
```
