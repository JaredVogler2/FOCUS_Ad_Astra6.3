# Where the 375,000-job cut first exceeds the current format

**The version 1 snapshot exceeds the default 512 MiB raw limit before scheduling.** This is a lower bound for the [all-open 50-aircraft network](../../15/volume/line-network-50-open.json), which has been tested through topology only.

## A structural lower bound

Count only a census row, WORK, RELEASE and one edge into RELEASE per job. Keep canonical JSON field names, key structure and required 68-character IDs. Budget just one byte per other value, excluding record separators, all inter-job links and all other facts.

| Required record | Minimum bytes counted | Records per job |
| --- | ---: | ---: |
| Census with `job_id` | 162 | 1 |
| Phase including nested PhaseKey and JobKey, with `id` and `job` | 601 | 2 |
| Release edge with `id`, `pred` and `succ` | 369 | 1 |

The floor is **375,000 × 1,733 = 649,875,000 bytes**. The default limit is 536,870,912 bytes. See [phase construction](../../../focus/data/phases.py#L59), [record fields](../../../focus/contracts/runs.py#L322), [keys](../../../focus/ids.py#L125), [census](../../../focus/data/snapshot_builder.py#L442) and [encoding](../../../focus/codec.py#L170).

The [encoder](../../../focus/data/snapshot_builder.py) now enforces the repository's raw byte limit during large writes and just after small writes. [Admission](../../../focus/data/acquisition.py) records a rejected run before computing projections or sealing it. The prior source head remains unchanged. The repository checks the limit again on insertion. [Boundary tests](../../../tests/unit/test_snapshot_streaming.py) cover exact fit, overflow and early termination. [Recovery tests](../../../tests/unit/test_acquisition.py) cover repeat rejection and head preservation. Earlier work can still exhaust memory before encoding.

## Raw bytes, transport and replay

- The limit and SHA-256 apply to **uncompressed canonical UTF-8 bytes**. Large snapshots use [gzip level 3](../../../focus/data/payloads.py#L48). Stronger gzip or SQL row compression cannot pass this check. Candidates and staged artifacts have [separate size checks](../../../focus/data/plan_store.py#L592), including [detached validation](../../../focus/validation/publication.py#L71).
- [SQL source history](../../../schema/tables/04_focus_source_runs.yaml#L48) retains each captured dataset as gzip-compressed canonical JSON Lines plus its receipt, schema, ordinal order and hashes. The [source repository](../../../focus/data/source_store.py#L245) has a distinct default **2,147,483,647 raw bytes per dataset**. [Reconstruction](../../../focus/data/snapshot_builder.py#L501) reads retained `varbinary(max)` captures and checks the rebuilt hash without upstream queries.
- [Current SQL grants](../../../schema/roles.yaml#L20) allow source and pipeline workers to read source payloads. The stager can read the snapshot and source-run header but lacks source dataset access. Version 1 snapshot JSON omits [master-derived job facts](../../../focus/data/snapshot_builder.py#L270) such as earliest times used by [validation](../../../focus/validation/assignments.py#L168). Stage readback needs scoped, sealed-run replay or self-contained validation inputs. Preserve signer and web isolation.

## Priorities for lossless reductions

[One synthetic aircraft](volume.json) used 113,549,466 raw snapshot bytes. RSS peaked at 742.5 MiB during the cut. Acquisition and admission took 35.042 s, rebuild and verification 39.752 s, solve including FINAL 30.372 s and independent recheck 1.730 s. Publication and display were outside scope.

1. **Reduce duplicate representations.** The [earlier section audit](../../15/volume/line-aircraft-1-open.json) for this profile measured graph 41.1 MB, quality 36.9 MB, durations 15.9 MB and qualifications 14.3 MB. Extend [job-edge dictionary encoding](../../../focus/data/graph_encoding.py) to phase keys, evidence, role bundles and repeated identifiers. Use exact string tables and checked integer references. Derive redundant [role demand](../../../focus/data/quality.py#L139) and [hard-edge](../../../focus/data/graph_admission.py#L108) indexes on read. Version the format, keep old cuts readable and verify identical decoded values, ordering, projections and decisions.
2. **Bound working memory.** The [batched encoder](../../../focus/data/snapshot_builder.py#L419) still collects all bytes in memory. [Readback](../../../focus/data/snapshot_store.py#L135) parses a whole JSON tree and [projection generation](../../../focus/data/projections.py#L288) holds all tables. Stream to bounded storage, hash incrementally and verify projections in deterministic key order per table. If a compact cut still exceeds one payload, store independently bounded chunks behind one ordered, hashed manifest with atomic promotion. Keep a single global scheduling graph and resource ledger.
3. **Retain one verified read per worker.** [Dataset readback](../../../focus/data/source_store.py) now passes each verified buffer to the [journal](../../../focus/data/capture_journal.py) for immediate decoding. A substituted record must pass verification again. The [stored validator](../../../focus/validation/stored.py) checks the exact scope before inflating the snapshot once and compares the independent reconstruction against it. [Adversarial tests](../../../tests/unit/test_verified_capture.py) cover changed captures, CRC errors and trailing bytes. These changes preserve the original format and limit. The timing above predates them.

No identifier, description, evidence field or source value needs truncation. Measure peak memory, elapsed time, byte integrity and recovery again before changing any size ceiling.
