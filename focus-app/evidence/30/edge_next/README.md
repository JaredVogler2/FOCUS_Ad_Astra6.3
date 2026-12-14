# Which dependency fields can the next shift reuse?

**All 16,444 revised edges kept the same dependency fields. Only their evidence changed.** The next cut could reuse the structure of 22,003 out of 22,387 edges (98.28%). Copying every field except the snapshot ID would be safe for just 5,559 edges (24.83%). All 22,387 target records were reconstructed exactly, including the current evidence and snapshot ID.

[Measurements](receipt.json) · [Input construction](inputs.py) · [Comparison](compare.py) · [Tests](test_edges.py) · [Earlier SQL result](../reuse_sql/README.md)

## Reconstructing the two cuts

The file-backed test used one staggered synthetic aircraft, line 1201, seed 2601027, a 30-day release lead and complete eTRAC dates. The October 26 and 27, 2026 cuts were both at 09:40 UTC. The second cut used the [same changes](../reuse_sql/refresh.py) as the SQL study. It added 188 repairs, completed B-10-00002 and changed the duration of B-10-00003 from 25 to 40 minutes. The inventory grew from 4,688 to 4,876 jobs. Each day used a separate local capture and source run. The test forced dense V3 encoding and used the application admission and projection writers. The two file manifests have their own source identities and digests. The counts below match the prior SQL comparison.

| Edges with the same EdgeId | Identical except snapshot ID | Refreshed evidence, same ordinals | Refreshed evidence, changed ordinals |
| --- | ---: | ---: | ---: |
| SOURCE_PNET | 0 | 15,365 | 0 |
| PART_RELEASE | 0 | 887 | 4 |
| REWORK_INJECTED | 0 | 1 | 187 |
| AND_RELEASE | 4,687 | 0 | 0 |
| PHASE_CHAIN | 872 | 0 | 0 |
| Total | 5,559 | 16,253 | 191 |

Of 22,004 earlier edges, one disappeared. The new cut added 384. The remaining 22,003 had matching IDs. The [edge ID](../../../focus/contracts/runs.py) covers the predecessor and successor nodes, relation, lag and rule. It does not establish equality of hardness, line, raw source values or evidence. We compared all 14 columns from EdgeId through BridgedTaskCount before allowing a reference to an old row.

The [graph admission reader](../../../focus/data/graph_admission.py) binds each reference to its captured dataset, row position, clock and source run. Every revised edge changed at least one reference's dataset content hash, dataset ID, source clock and run ID. On 191 edges even the row ordinal changed. Copying yesterday's ordinals would have broken traceability. We always read the target ordinals, including duplicates and the order of multiple references on a single edge.

## Lossless representation

The direct comparison sends the target snapshot ID once and the rest of each row as an ordered JSON array. The shared variant sends the prior table digest, the new snapshot ID and an ordered list of all target edges. A structural match uses the old row's zero-based slot in primary-key order. New or revised structures carry all 14 fields. Removed rows have no slot in the target list. For the evidence dictionary, only exact matches across every field except ordinal can share a group. The 17,016 current references fit four groups in this example. Each edge still carries its ordered list of group indexes and current ordinals.

| Second cut representation | UTF-8 bytes | Gzip level 3 bytes |
| --- | ---: | ---: |
| All rows with original evidence | 18,710,268 | 4,850,588 |
| Current evidence dictionary, all structures sent | 9,514,128 | 4,327,901 |
| Prior structure slots, original evidence sent | 9,771,576 | 391,913 |
| Prior structure slots and current evidence dictionary | **530,662** | **201,982** |

The combined representation used 97.16% fewer raw bytes and 95.84% fewer compressed bytes than the direct array. The middle rows isolate how much each change contributes to size. Only the combined representation has an experimental decoder. These are local JSON sizes. They exclude the retained prior table, independently supplied manifest, SQL indexes, protocol overhead, log writes and database reconstruction.

Both source tables passed the existing ordered projection stream checks. The decoder verified all 16 columns of the prior table and of the reconstructed target against their independently supplied manifest digests, with exact snapshot IDs, strict ascending keys, types, counts and newline-delimited SHA-256 input. The driver compared the decoded tuples directly with the target as well. The previous table was checked again after reconstruction.

On a shared Linux host with CPython 3.12.14, one packing pass took 1.023 s and one unpacking pass took 0.665 s. These times include manifest checks and exclude input construction, diagnostics and gzip. Whole-process peak RSS was 449,836 KiB. There was no SQL writer, scheduling, publication or live data. This study establishes a size reduction only. The earlier SQL copy was slower than direct inserts. Retain the direct path pending a measured SQL trial with independent readback, rollback, retention and full-scale memory checks.

## Reproduce

From the application directory with verification dependencies installed, select an available CPU. The offline trial is limited to 32,768 rows per cut, a 32 MiB packed payload and a 64 MiB reference expansion budget. It assumes trusted, independently admitted source manifests. An operational design would need an authenticated prior-version lookup and a full-write fallback.

```sh
ulimit -v 1363148
export PYTHONHASHSEED=42 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD"
taskset -c 3 nice -n 12 python -B -m evidence.30.edge_next.compare
taskset -c 3 nice -n 12 python -B -m pytest -q evidence/30/edge_next
```

The tests rebuild both cuts and compare the archived results, excluding timing and peak memory. They cover all 729 pairs of edits across three edge slots, including changed hardness under a stable key. Corruption cases include stale evidence, reordered or missing references, invalid ordinals, wrong prior data, changed literals, duplicate or missing records and incorrect target digests.
