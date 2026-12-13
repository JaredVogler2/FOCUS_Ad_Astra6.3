# Snapshot projection digest measurements

The optimized manifest builder reduced median process CPU time by **30.59%** on 9,338 synthetic rows. The control and current implementations produced equal table digests, row counts, deferred tables and full manifest hashes in every pass.

| Implementation | Median CPU ms | CPU range ms | Median elapsed ms |
| --- | ---: | ---: | ---: |
| Previous | 151.249 | 139.373–175.341 | 151.263 |
| Current | 104.981 | 100.001–113.421 | 105.035 |

[Individual measurements](results.json) · [Reproduction script](measure.py) · [Implementation](../../../focus/data/projections.py) · [Parity tests](../../../tests/unit/test_projection_manifest_speed.py)

## What changed

A separate profiler pass recorded 18,676 calls to `_key` and 9,338 calls each to `_typed` and `_plain_row` in the control. These functions built key tuples twice and a temporary dictionary for every row. The new path compiles field positions for each catalog table, sorts source references using those positions, then validates each field into one list in DDL column order. Snapshot identity is still checked on every row.

SQL text order matters. The existing SQL validators accept only ASCII for non-Unicode text. Native string order agrees with binary ASCII order on that domain. Unicode key fields still compare as UTF-16LE bytes, preserving case and trailing spaces. The second comparison uses normalized key values before JSON formatting so duplicate instants and ordering drift still fail. SQL insertion checks and independent database readback are unchanged.

## Scope and reproduction

The input takes every sixth row of each of seven synthetic tables from [the Stage 04 storage generator](../../04/projections.py) for line 1201. This sampling isolates serialization and can separate parent and child rows. The benchmark ran on shared Linux using CPython 3.12.14 and nice 15. After warming both paths it timed six passes of each in alternating order on the same in-memory rows. Garbage collection, digest comparisons and profiling were outside the timers. Peak process RSS of 53,840 KiB includes the generator, both variants and the profiler. The experiment excludes source capture, admission, SQL I/O, scheduling, publication and display. It establishes no fleet runtime.

From the application directory, run the following commands with the development environment installed.

```bash
nice -n 15 .venv/bin/python -B -m evidence.26.projection.measure
nice -n 15 .venv/bin/python -B -m pytest -q tests/unit/test_*projection*.py \
  tests/integration/test_publication_projection*.py -m "not sqlserver"
```

The local projection test run passed 158 tests in 47.05 seconds. The filter excluded three SQL Server tests. Coverage includes typed and fixture order for all 35 layouts, duplicate and malformed keys, SQL wire hashes, mutation detection, and integrity of the display pointer.
