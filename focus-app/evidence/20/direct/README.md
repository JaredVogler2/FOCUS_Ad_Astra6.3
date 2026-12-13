# Encoding an admitted 7,500-job aircraft directly

**The entire synthetic snapshot fits one aircraft’s share of 512 MiB.** Both direct encodings and a text-scanning control produced the same 6,766,576-byte document, including JSON metadata and Base64. The reader reproduced all 114,237,609 original bytes and the original SHA-256 twice. The application still emits V1. [Result](result.json) · [Reader and earlier control](../packing/README.md)

| Raw payload | One measured line | Fifty copies for sizing only |
| --- | ---: | ---: |
| Admitted V1 | 114,237,609 B | 5,711,880,450 B |
| Direct dictionary encoding | 6,766,576 B | 338,328,800 B |

That is a 94.1% reduction to 902 bytes per job. Multiplication leaves 198,542,112 bytes below the 536,870,912-byte limit. A single global fleet cut would contain shared resources, distinct lines, variable text, source evidence, commitments and incumbent data. The 50× column is neither a measured fleet size nor an upper bound. Gzip does not affect this comparison.

## What ran

1. [trial.py](trial.py) creates a new synthetic fixture with the [same parameters](../packing/source.py) as the earlier snapshot. The application acquires and admits it, deletes the fixture inputs, then reconstructs the cut from its sealed journal and verifies every projection. The source run, census, size, snapshot identity and hash must agree with the archived input. The trial also checks the binding to the new run manifest.
2. [codec_trial.py](codec_trial.py) takes the typed facts from that recovered cut and the 46 dataset records from the run. It assembles the revision-10 census and section views using the existing application projection for sections. The direct emitter visits dataclass fields, ordered mappings, collections and exact scalars. It assigns indexes to distinct encoded literals and structure patterns while visiting them. Integer arrays carry pattern order and value references. It never parses the V1 text or constructs a full text copy. The first pass computes even the original length and digest directly from the event stream, flushing approximately 512 KiB at a time.
3. The encoder reuses the earlier dictionary and series codecs. A repeated pass uses the already verified V1 length and digest as header metadata to isolate that cost. The independent reader checks the header, payload SHA, sizes and references, then compares each restored buffer with the admitted V1 reference including EOF. A control builds the same document from the V1 bytes with the previous scanner. All packed bytes must match, including the historical encoding digest.
4. The reference stream covers **2,917,769 scalar events**, 103,175 distinct values and 483 structure patterns. This includes 7,500 job IDs, 15,008 phase IDs, 25,874 edge IDs and provenance for the stored snapshot facts. The [section counts](result.json) include census, graph, inspections, requirements, durations, pools, workforce, parts, calendars, control stations, economics and incumbent references. “New scalars” counts first appearances in sorted traversal order. The original source rows remain in their own journal.
5. [check.py](check.py) tests exact decimal scale, fractions, nulls, Boolean and integer distinctions, Unicode, repeated local times in a DST fold and identical digests in distinct namespaces. Changing the evidence ordinal, source timestamp or dataset ID while retaining the declared source SHA must fail. It also repeats 12 malformed-input checks and reconciles the receipts.

## Measurements

| Operation | Wall seconds | CPU seconds |
| --- | ---: | ---: |
| Fixture, V1 acquisition, verification and trial setup | 55.019 | 53.466 |
| Assemble the typed section views | 0.048 | 0.048 |
| Pack and derive original byte count and SHA | 5.546 | 5.546 |
| Restore and compare with admitted V1 | 1.238 | 1.238 |
| Repack with original count and SHA supplied | 4.712 | 4.712 |
| Restore and compare the repeat | 1.272 | 1.272 |
| Control scanning already encoded V1, including hash | 5.292 | 5.277 |

The full direct path took **5.594 seconds** to assemble, encode and hash, 5.7% longer than scanning previously prepared bytes. This comparison gives the control a ready-made 114 MB input. Timing begins after admission in both cases. No paired result measures the cost avoided by removing V1 creation during admission. Providing the source digest and length instead only makes sense if they are already verified.

At 50 times the first direct pass, encoding and hashing alone would take about 280 seconds on one core. That exceeds the entire 240-second acquisition and admission allowance before queries or storage. The next trial should target fewer scalar visits and direct emission of fixed records. Multiplication is only a sensitivity check, with no allowance for parallelism or fleet-specific data.

The Linux process ran on one CPU at nice 18 with a 1,950,000,000-byte address-space limit and CPython 3.12.14. The peak of 664,080 KiB (648.5 MiB) occurred during setup and did not increase during packing. Peak RSS is cumulative and cannot isolate codec memory. The shared host and filesystem cache were uncontrolled. This was one paired observation, with the text scanner run last.

## What remains

Test direct per-section emission during admission and independent typed reconstruction, starting with graph and quality. Those sections account for roughly 69% of the events here. The current experiment still builds a whole line’s dictionary and index arrays and the ordinary V1 application path runs first to obtain a trusted reference. It is an offline comparison. Reader limits and input assumptions are inherited from the [earlier trial](../packing/README.md). This cannot establish memory limits at 50 lines, query speed, operational scheduling, SQL publication, display, or the 900-second complete cycle.

## Reproduce

Use Linux and the project verification environment from `focus-app`. Only a temporary fixture journal is created, with no application or SQL changes. Compare stable counters and digests across machines. CPU and wall times can differ.

```sh
PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 .venv/bin/python -B -m evidence.20.direct.trial > /tmp/focus-direct.json
.venv/bin/python -B -m evidence.20.direct.check
```
