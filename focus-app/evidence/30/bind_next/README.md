# Dense snapshot SQL binding

For five dense snapshot tables, the provider already supplies every field. The SQL writer can read the values in the complete schema order directly from that provider. It avoids creating a second row dictionary, copying values back into a list and repeating validation for identical, previously validated scalar values within the same column. It retains one previous row. Only exact built-in types qualify. Boolean and integer values cannot inherit one another’s validation.

This applies to edges, phases, role demands, job requirements and rework links. Other tables, reordered schemas and layouts requiring conversions retain the mapping route. Both routes use the same JSON encoder, SQL statement, transaction checks, row and byte limits, optional compression and count checks. The manifest precheck and independent verification remain in place.

## Synthetic CPU measurement

The [eight pairs](paired.json) used the same dense providers, synthetic aircraft with complete eTRAC dates, 42,688 rows and capture cursor. Order alternated. Every timed pass matched the control SQL, parameters, ten batch boundaries, row counts and 26,323,035 JSON bytes. The source manifest matched before and after. Seven of eight pairs used less CPU. The host was shared and one pair was slower.

| Median per pass | Mapping route | Direct tuple route | Reduction |
| --- | ---: | ---: | ---: |
| Process CPU | 1,802.394 ms | 1,506.582 ms | 16.4% |
| Elapsed | 1,808.126 ms | 1,510.267 ms | 16.5% |

The timed region includes dense provider replay, field validation, encoding, SQL construction and capture. The cursor simulates transaction and row-count responses. Fixture creation, the manifest comparison and payload equality checks ran outside the timers. The trial used no SQL Server or network and measures no database, scheduling or end-to-end throughput. Peak process RSS including setup was 420,520 KiB. Synthetic fixture files totaled 13,694,339 bytes.

## Reproduction

Run from `focus-app/` with verification dependencies on Linux. Substitute an available CPU index if CPU 3 is unavailable.

```bash
(ulimit -v 775000 && nice -n 15 taskset -c 3 .venv/bin/python -B -m evidence.30.bind_next.compare > /tmp/bind-repeat.json)
(ulimit -v 775000 && nice -n 15 taskset -c 3 .venv/bin/python -B -m pytest -q --tb=short tests/unit/test_{dense_sql_binding,sql_bulk,snapshot_projection_bulk,dense_projection_stream,projections,scalar_manifest,fixture_projection_fastpath,projection_manifest_speed,dense_fixture_pages,fixture_page_speed}.py)
```

The targeted suite passed 160 tests. [Binding tests](../../../tests/unit/test_dense_sql_binding.py) include changes after the manifest precheck, missing or unexpected fields, exact scope and schema checks, invalid types, byte and row boundaries, compressed payloads, transaction state and mismatched write counts.
