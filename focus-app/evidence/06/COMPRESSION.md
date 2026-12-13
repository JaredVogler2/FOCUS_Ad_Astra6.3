# Memory and compression measurements

December 13, 2026 · synthetic aircraft data

**Keep exact identifiers. Share repeated strings in memory. Leave the active SQL write path unchanged.** Shortening a maximum length does little for an already short value. Cutting a shop order or mechanic identifier can merge two distinct records. Overlong text fails validation. Values too large to share remain intact.

## Where the bytes go

Of the 300 character columns in 35 snapshot tables, 219 are variable-width varchar and 74 are variable-width nvarchar. Seven use fixed char, including codes and hashes. A varchar(50) allows 50 bytes. Ten ASCII characters take ten payload bytes plus record overhead. An nvarchar(50) allows 50 UTF-16 code units. Some characters need two units. A declared limit may still affect SQL Server memory estimates for sorts and joins.

In the SQL sample, the six variable-width identity fields on each dependency record used 68 bytes per non-null identifier, despite an 80-byte limit. Together they used 12,133,920 of the 13,657,040 logical text bytes on that table. Converting its single fixed one-byte flag would affect at most 22,000 payload bytes before offset overhead. Preserving 68-byte public IDs and testing compact internal references during scheduling is a higher-value experiment.

## Python memory

[Four fresh Python processes](census-memory.json) alternated independent strings and bounded reuse. Each retained 375,050 orders across 50 lines with four fields per order, including repeated teams and statuses. All row, job identity and disposition digests matched. These are medians on Linux with Python 3.12.

| Memory measure | Independent strings | Exact string reuse | Reduction |
| --- | ---: | ---: | ---: |
| Resident after creating rows | 151.34 MiB | 89.38 MiB | 40.94% |
| Resident after indexing the census | 446.73 MiB | 391.51 MiB | 12.36% |
| Peak through reconciliation | 462.57 MiB | 407.36 MiB | 11.94% |

The reader and saved-data decoder use one temporary dictionary per dataset, bounded to 8,192 distinct strings up to 64 characters each. They share only exact matches. The dictionary goes away after the read. Every longer value and every unmatched value beyond capacity passes through unchanged. Capture also releases each dataset's rows after persistence instead of keeping the first full collection alongside readback. The test isolates string reuse. Unique text, larger rows and the full solve will have different costs.

## SQL Server 2022

[Two trials in opposite orders](compression.json) compared equal temporary copies of 7,500 job, 13,440 phase and 29,920 dependency records, with 12 indexes. All 18 table readbacks matched the expected hashes. Each line below is the mean total across the three tables per trial. Storage includes clustered and secondary indexes. Rebuilding all indexes in every mode controls for partially filled pages.

| Mode | After insert | After rebuild | Insert | Rebuild | Read and hash |
| --- | ---: | ---: | ---: | ---: | ---: |
| None | 73,288 KiB | 59,472 KiB | 2.872 s | 0.574 s | 1.056 s |
| ROW | 70,636 KiB | 56,872 KiB | 2.956 s | 0.697 s | 1.184 s |
| PAGE | 40,412 KiB | 33,528 KiB | 3.916 s | 1.468 s | 1.063 s |

PAGE saved 43.6% after rebuild but added 36.3% to insert time. ROW saved 4.4% after rebuild. The test measured allocated SQL pages and wall time. It did not measure SQL Server's peak RAM. The temporary tables omit triggers, foreign keys and application transactions. The sample covers one aircraft's three busiest projections. No schema or compression settings were changed on the application tables. Consider PAGE for older snapshots if repeated full-pipeline tests show a benefit.

## Reproduce

Run `python -m evidence.06.census_memory --pairs 2` from the application directory. For SQL use `python -m evidence.06.compression --repeat 2` inside the disposable SQL harness after the replica is installed. The [script](compression.py) checks the local test target, uses session-local tables and rolls back each trial. The [memory script](census_memory.py) needs no database.
