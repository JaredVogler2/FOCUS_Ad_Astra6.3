# Stage 19 display manifest and publication sizing

Both experiments use synthetic data. They measure two separate parts of publication. Neither experiment times a full shift cycle or verifies the production database.

## Rehashing an ordered stream

The [recorded samples](digest.json) use one job disposition for each synthetic job and one outcome per line. Every job in this storage-only generator has a parts block and every finish is unknown. Assignment, crew, duty and commitment arrays are empty. A generator supplies rows in primary key order, the same interface as the SQL cursor. No database calls were made.

| Aircraft | Job rows | Outcome rows | Wall seconds | CPU seconds | Peak traced Python bytes |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 7,500 | 1 | 0.047 | 0.045 | 603,812 |
| 50 | 375,000 | 50 | 2.768 | 2.745 | 605,044 |

[The driver](digest.py) starts fresh Python processes for timing and for memory tracing at each size. Timings include row generation. The separate traced runs use `tracemalloc` around generation and hashing. Both runs at each size must give identical counts and digests. A smaller 514-job reference checks agreement with a fully materialized canonical JSON digest across two 256-row boundaries.

The storage reader processes at most 256 rows per batch. The 50-line timing process reported 15,992 KiB resident before hashing and 16,440 KiB after. Its process high-water mark was 19,828 KiB both before and after. The high-water mark includes startup. The resident measurements are endpoint samples. Traced bytes measure Python allocations during the operation, excluding native buffers and memory already resident. This experiment covers the digest loop alone. The current encoder, decoder, projection builder and pre-insert validation still materialize sizable objects.

## Sizing one aircraft's first forecast

The [wire experiment](wire.py) builds the synthetic four-position fixture, admits and replays its sealed sources, runs a full forecast search with a 180-second budget, zero optional moves or repairs and the optional solver disabled, and checks the candidate with FINAL. The search produced **2,146 conditional jobs and 5,354 deferrals**. Validation found zero violations and zero required skips. The inventory includes all 4,500 baseline and 3,000 rework jobs. The read side produced 2,687 assignment rows, 4,017 crew members attached to assignments, 4,017 duties, 7,500 job dispositions, one aircraft outcome and zero commitment results on this first cut.

The [result](wire.json) records synthetic worker and plan identifiers for sizing. The experiment bypasses worker registration. The app serializes the candidate and its accompanying facts with the publication encoder. A fresh process checks the document structure, builds rows and computes the relational digest. Both processes must agree on the raw content hash. No READBACK receipt, HMAC, acceptance, delivery observation, SQL transaction, head change or user display is claimed.

| Encoded section | Raw bytes |
| --- | ---: |
| Hard edges | 21,751,460 |
| Rework links | 4,326,781 |
| Candidate | 8,458,383 |
| Display labels | 1,387,212 |
| Outgoing incumbent | 704,148 |
| Entire publication | **36,631,919** |
| Gzip level 6 of entire publication | **5,892,510** |

The raw document limit is 536,870,912 bytes. For a size sensitivity check, 50 repetitions of the measured document would total 1,831,595,950 bytes. A real fleet's network, staffing, prior commitments, signable plans and assignment densities differ. Gzip helps storage and transport. Decoding still enforces the raw limit. This synthetic snapshot alone took 114,237,609 bytes before compression.

Hard edges and rework links account for 71.2% of the raw publication. The next sizing trial should encode these ordered facts once with compact line-scoped references, retaining independent verification of edge identities, counts and order. Even removing both sections entirely leaves 10,553,678 bytes per aircraft here, near one fiftieth of the raw limit with little room for commitments or more scheduled work. A versioned, bounded method of reading and verifying signed chunks would also address memory pressure from materializing multiple full representations. The current format and limits remain unchanged.

| Measured operation | Wall seconds |
| --- | ---: |
| Synthetic cut including replay | 84.808 |
| Scheduling context | 0.458 |
| Solve and FINAL | 20.123 |
| Prepare publication | 1.366 |
| Decode in fresh process | 3.719 |
| Build six row groups | 0.108 |
| Validate row types, sort and hash | 0.417 |

The high-water mark was 730,708 KiB through wire preparation and 180,916 KiB in the separate read process. Timings exclude other overhead such as diagnostic size calculations, writing the temporary file, reading it back into memory and launching processes. They cannot establish end-to-end readiness.

See the [lossless capacity experiment](CAPACITY.md) for a measured comparison of alternative encodings and the verification work required before adoption.

## Reproduce

Run from `focus-app` under Linux. The commands replace both JSON files.

```bash
. .venv/bin/activate
PYTHONHASHSEED=0 python -m evidence.19.manifest.digest > evidence/19/manifest/digest.json
PYTHONHASHSEED=0 python -m evidence.19.manifest.wire > evidence/19/manifest/wire.json
```

Timings and memory vary with the host. The candidate includes timing metadata, so fresh candidate and payload IDs can change. Input profiles, counts, stage timings, byte lengths and digests are recorded for each experiment.
