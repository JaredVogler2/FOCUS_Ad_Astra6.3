# Scalar projection manifest comparison

The new manifest path holds one previously validated row per active table. Unchanged fields reuse their validation only within that column, for exact matching immutable types and values. Changed fields pass through the usual SQL converters. Every row still has its column set, snapshot ID and ordered key checked, and contributes the same canonical JSON line to the digest. Dates, instants, decimal and identifier conversions stay on the general path. Every readback starts from scratch.

## Measurements

The [paired run](paired.json) covers one synthetic aircraft with complete eTRAC dates. The five tables contain 42,688 rows, including 22,004 edges, 10,248 phases, 5,560 role demands, 4,688 job requirements and 188 rework links. Both implementations independently verified the saved fixture pages. All 40 timed manifests matched the complete canonical control manifest.

| Input | Median process CPU, control → candidate | Median wall, control → candidate | Pairs with lower candidate CPU |
| --- | --- | --- | --- |
| Materialized dictionaries | 734.873 → 654.574 ms | 816.969 → 769.657 ms | 9 of 10 |
| Stored fixture pages | 1,563.132 → 1,432.747 ms | 1,695.115 → 1,498.776 ms | 9 of 10 |

The harness alternates execution order, compares the same inputs and runs on one CPU in a shared environment. The median CPU times above fell by 10.9% and 8.3% respectively. The JSON also records medians of individual pair reductions, a different statistic. Variability was substantial, including one paged candidate trial using about 95% more CPU than its control. All observations are retained. Peak RSS including input preparation was 421,884 KiB.

The timers cover warm `projection_manifest` calls, including page loading and checks in the second case. Snapshot generation, page creation and the independent `verify_projections` calls were outside the timers. This is a component benchmark. It provides no live SQL, scheduling, full-fleet or end-to-end timing claim.

## Reproduction

Run from `focus-app/` with the verification dependencies installed on Linux and commit `8ea0a68695eac9fbde5766109148cc60de69f990` in local Git history. The harness checks the control source hash before loading the earlier projection module.

```bash
(ulimit -v 660000 && .venv/bin/python -m evidence.30.manifest_next.compare > /tmp/manifest-repeat.json)
(ulimit -v 660000 && .venv/bin/python -m pytest -q --tb=short tests/unit/test_{scalar_manifest,projection_manifest_speed,dense_projection_stream,projections,snapshot_projection_bulk,fixture_projection_fastpath,dense_fixture_pages,fixture_page_speed}.py)
```

The targeted suite passed 115 tests. [Additional checks](../../../tests/unit/test_scalar_manifest.py) include type aliases, column widths, nullability, full-width unexpected fields, changed valid values on readback and reversed or repeated keys across a page boundary.
