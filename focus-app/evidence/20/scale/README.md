# Does a full synthetic 375,000-job inventory fit?

**The full synthetic inventory fit the 512 MiB sizing envelope. The processing time still exceeds the goal.** Fifty distinct aircraft, each with its own fixture capture and admission, used 322.89 MiB combined. The two workers took 951.76 seconds from the first start to the last finish, including a 62.17-second launch gap. No single fleet cut was sealed. No solver, schedule, prices payable, acceptance, performance grades, production feeds or live display were tested here.

[Measurements and per-line receipts](result.json) · [Typed readback](readback.json) · [Rate and deadline checks](prices.json) · [Earlier direct encoding](../direct/README.md) · [Candidate and publication risks](../../19/manifest/CAPACITY.md)

## Measured results

| Size or workload | Result |
| --- | ---: |
| V1 canonical documents, sum across 50 lines | 5,716,270,799 bytes |
| Direct frames, including Base64 | 338,546,369 bytes |
| Ordered JSON framing and manifest | 24,597 bytes |
| **Complete sizing envelope** | **338,570,966 bytes** |
| Remaining below 536,870,912 bytes | 198,299,946 bytes |
| Typed scalar events | 146,037,620 |
| Distinct job IDs | 375,000 |
| Baseline and rework job dependencies | 770,451 + 150,000 |
| Distinct phase IDs | 750,400 |
| Distinct phase-edge IDs | 1,295,853 |
| Phase-edge provenance references | 1,070,454 |

The measured reduction is **94.08%**, averaging 903 bytes per job for the complete envelope. The earlier one-line multiplication was 338,328,800 bytes. The new result is 242,166 bytes higher. Neither is an upper bound for a production cut with different identifiers, calendar horizons, commitments or evidence.

The census reconciled **374,245 admitted and 755 blocked jobs**. No jobs were quarantined or excluded. The hold on 1350 and dependent work account for those 755 blocked jobs. The dated shortage on 1349 resulted in 14,047 conditional-predecessor and 14,047 non-executable-predecessor gap records. Gaps overlap and do not count unique jobs. Admitted jobs need further eligibility, resource and timing checks. The fixture reports empty actual attendance on all lines and calendar coverage ending before the economic due instant on 49 lines. A usable through-delivery schedule requires sufficient calendar coverage and labor.

### Economic coverage

| Minor model | Lines | Exact operator and model | Model mean | Distinct operator rates in mean source |
| --- | ---: | ---: | ---: | ---: |
| 8 | 16 | 11 | 5 | 31 |
| 9 | 17 | 17 | 0 | 52 |
| 10 | 17 | 6 | 11 | 11 |
| **All lines** | **50** | **34** | **16** | |

All 50 aircraft had an assumed daily rate and due minute. The 300 hypothetical boundary probes matched exact fractional-cent arithmetic. The first instant after both local grace days fell at midnight on November 13, 2026 for one line and November 16 for 49 lines in America/New_York. A separate check kept all 50 unknown finishes unpriced at the outcome level despite the known daily rates. This fixture did not exercise the model 9 fallback, caps, prior accruals, DST transitions within the grace period or contractual term authority.

### Processing costs

| Work across all lines | Sum of CPU seconds | Sum of elapsed seconds |
| --- | ---: | ---: |
| Generate per-line fixture data | 4.61 | 7.00 |
| Write fixture, capture data, read journal and remove source files | 319.10 | 476.93 |
| Admit | 273.96 | 332.61 |
| Build reference V1 | 191.41 | 235.94 |
| Assemble typed views and encode direct frames | 301.62 | 380.74 |
| Restore and compare every V1 byte | 80.16 | 104.20 |

Line measurements overlap in wall time. Summed elapsed seconds are useful for comparing stages only. Total worker CPU was 1,182.23 seconds, including setup, additional assertions, frame writes and garbage collection. The monotonic worker span starts after imports, includes common fixture preparation in each worker, and ends just before the final metadata write. The two processes ran for 665.24 and 889.59 seconds. They started 62.17 seconds apart. The subsequent aggregate, repeat hash, readback and rate probes are separate timings.

The three largest CPU costs were fixture capture and journal readback, direct encoding, and admission. Together they used 894.68 CPU seconds. Even dividing that by four gives 223.67 seconds under ideal scaling, close to the 240-second acquisition target without projection persistence, source sealing, verification, SQL or promotion. This is a sensitivity check. A single fleet capture should avoid repeated shared work, and direct V2 encoding should eliminate the V1 reference build. The cost of any replacement integrity checks must be measured. The trial cannot establish a live acquisition latency or the full execution time.

The shared Linux host reported a Xeon Platinum 8573C, four CPUs of quota and 16 GiB of memory. CPython 3.12.14 ran at nice 15 on two pinned cores with 1,300,000,000 bytes of address space per process. Worker RSS high-water marks summed to 710,480 KiB (693.83 MiB), an upper bound on their simultaneous RSS. The largest transient line input plus journal was 18,644,553 bytes. Retained temporary data at the end occupied about 324 MiB. Worker launch was based on `56b50c9`, with the new offline scripts and concurrent unrelated changes in the shared checkout. The receipt records the aggregation host, package versions, planning policy and file digests for the relevant scripts and sources. Caches and other workloads were uncontrolled.

| Separate read and verification probes | CPU seconds | Wall seconds | Process peak KiB |
| --- | ---: | ---: | ---: |
| Stream all frames, check IDs and hash envelope | 14.55 | 17.48 | 321,024 |
| Stream the same frames and rehash | 0.65 | 0.83 | Same process |
| Read and hydrate line 1301 through V1 | 13.18 | 17.13 | 544,928 |
| Extract and check economic inputs across 50 frames | 30.66 | 32.98 | 84,780 |

The V1 hydration probe recovered all 7,500 job requirements and duration estimates, 15,008 phases, 25,874 edges, 108 roster identities and 180 holdings in the 12 typed staging views. In that probe 10.59 wall seconds went to typed conversion of the census and sections. This makes a text bridge useful for compatibility tests but expensive for routine readback. The full-fleet economic check instead materialized only the economic objects. It still reads the entire compressed stream. Direct section offsets would reduce the work.

The first aggregate receipt omitted the per-line phase-edge count, which prevented downstream summary verification. The corrected emitter reran both envelope passes over the same 50 verified frames with unchanged hashes. The archived checks passed for all 50 lines, all 300 price probes, 12 malformed-codec cases, 11 packet rejections and 13 manifest rejections. Examples include duplicate line IDs, swapped lines, duplicate cross-frame identities, trailing bytes, source mismatches, invalid counts and exceeding an exact-fit test limit by one byte.

## Inventory and source evidence

* At a fixed 2026-10-26 09:40 UTC cutoff, [fleet.py](fleet.py) builds 50 lines numbered 1301–1350. Each has 4,500 baseline jobs and 3,000 line-specific open repairs. The synthetic run assigns models 10, 9, 8 cyclically to the 50 sampled customer records. The fixture originally used 10 and 9 only. Model 8 gets 30 synthetic NC episodes with the model 9 distribution and distinct keys. Prices retain the same mapping revision and term table across these admissions.
* The [position fixture](../../../focus/simulation/position_trial.py) supplies four equal work packages of 1,125 baseline and 750 rework jobs, each targeting four working days. Only position zero’s station 700 was specified. Stations 9901–9903 are placeholders. CS744 has a separate unload fact. Inputs exercise an observed parts receipt, a dated shortage, a shop hold, an intentionally late release, one- and two-person demands, certificate combinations, in-process inspection and buyoff. Roster and certificates are repeated with identical source digests. These copies confer no additional capacity.
* The [interwoven template generator](../../../focus/simulation/production_workload.py) uses the same baseline SOIs across aircraft of each model and an independent deterministic repair-parent stream per line. In each model’s network the baseline has 65 roots and 64 sinks. Other jobs have 2–5 links in the corresponding direction. All baseline links in this profile are finish-to-start. The per-model predecessor and successor histograms are in the receipt. Checks compare every line’s admitted template edge count to these generated counts and the phase-edge count to [the earlier projection](../packing/fleet.json), allowing for the two part milestones outside that projection.
* Each line uses a distinct run key, 46 actual JSON fixture captures, a fixture journal readback, source coverage checks, the application’s `admit`, census reconciliation and V1 `build_snapshot`. The check requires a complete topological order and same-line endpoints for job and phase dependencies, verifies each repair’s parent SOI and hard predecessor relation, and checks phase-edge provenance for valid dataset IDs, ordinals and content hashes. Separate checks require non-null economic rates and due minutes.
* The [direct emitter](../direct/codec_trial.py) consumes the typed admission views and uses the V1 reference size and digest as metadata. It retains exact scalar bytes, digests, structure, order, dataset references, calendar and policy data, dispositions, qualifications, durations, graph, releases, roster, pools, economics and incumbent references. It never clips text. The [reader](../packing/pack.py) restores each V1 in approximately 512 KiB blocks, comparing every byte, EOF and SHA-256. V1 bytes are released between lines. The ordinary V1 build was included to provide the reference.
* [aggregate.py](aggregate.py) hashes a canonical JSON object with the 50 ordered frame documents, including Base64, delimiters and manifest. It checks each frame’s header and payload, the seven shared capture digests, per-model template identity, unique source runs and ID namespaces across frames. A second streaming pass must reproduce the same length and SHA-256. The repeated pass reuses the stored frames. It does **not** repeat source acquisition or encoding. Only per-line receipts and summaries are archived.
* [bridge.py](bridge.py) takes line 1301’s packed frame and receipt without the original V1 buffer. It verifies lengths and hashes, reconstructs the exact V1 bytes, parses with `strict_loads` and calls the existing [staging](../../../focus/data/staging_snapshot.py) census and section converters. It checks line membership, policy and dataset references, economic inputs, edges, phases, requirements and duration coverage. This exercises the shape of the independently read typed views. It omits the authorized database read, seal, projection checks and independent plan validation.
* [economics.py](economics.py) reads only the economics array into typed objects from each trusted frame, scanning the packed value streams without reconstructing the complete V1. It regenerates the synthetic reference inputs, matches the exact mapped operator and model or computes the unweighted mean across the model’s distinct operators. The checks use rational cents without rounding and require the estimate flag to match. Local dates come from the generated CS744 records. The due minute is midnight immediately after the unload date and two full local days, with the first minute of penalty at due + 1 minute. Test probes cover offsets −1, 0, 1, 719, 1,440 and 1,441. They compare the [economics registry](../../../focus/economics/registry.py) to `daily rate × max(offset, 0) / 1,440` for these uncapped assumed terms. A separate case supplies unknown completion on every line. No individual prices or customer names are archived.

## Integration sequence

1. **One cut and one resource ledger.** Acquire the full scope once, reconcile the source census and preserve global dataset ordinals, clocks, rejections, terms, incumbent heads and exact unknowns. Partition only after binding the source manifest. Emit the roster, certificates, summary statistics, availability, overall policy and shared resources once. Use per-line references for jobs, graph and rework. Resolve all crew and shared-resource conflicts in a single fleet ledger. These 50 independent test run IDs and repeated common evidence are unsuitable as a production identity or a way to schedule lines independently.
2. **Version both write and read paths.** Add a closed V2 format to [snapshot construction](../../../focus/data/snapshot_builder.py), [validation and replay](../../../focus/data/snapshot_store.py) and the [stager](../../../focus/data/staging_snapshot.py). Hash the exact canonical versioned bytes. Preserve the independent admission revision, all V1 IDs and read paths, prior plans and frozen goals. Commit to scope, source run, cutoff, admission revision, policy, prior heads, projections, complete ordered section counts, key ranges, lengths and hashes. Reject duplicate, reordered, missing, noncanonical, truncated, over-limit or trailing data before use. Bound every scalar, array, decoded section and total expansion before allocating. The lab’s 32 MiB encoded and 160 MiB expanded frame limits are test controls. Keep the **512 MiB raw document cap**. The size comparison counts JSON before any gzip.
3. **Avoid a full text round trip.** Emit schema-specific arrays directly during admission and read only bounded typed blocks. Start with graph and quality. Keep evidence ordinals and type-sensitive exact values. A Rust kernel is an option after differential tests establish byte identity with the Python reference. Update the direct V1 readers in [duration](../../../focus/data/duration_cli.py), [eligibility](../../../focus/data/eligibility_cli.py), [graph](../../../focus/data/graph_cli.py) and [workforce](../../../focus/data/workforce_cli.py). Provide the stager with independently verified scoped snapshot blocks. Do not grant source access to the stager, signer or web tier.
4. **Keep transaction and recovery guarantees.** Stream [projections](../../../focus/data/projections.py) in typed primary-key order with duplicate rejection, exact UTC and scalar conversions, table counts and digests. Verify source seals and all reconstructed projections before [promotion](../../../focus/data/acquisition.py). If larger inputs exceed the cap, reject without moving a head. A separate generated-schema migration could support immutable bounded blocks and a hashed root. Exclude durable blocks from projection discovery and the [projection purge](../../../../sql/programmability/09_retention.sql) that selects `Snapshot[A-Z]%` tables by name. Test rollback, replay from sealed journals, independent readback under restricted roles and retention.
5. **Prove the actual cycle separately.** Re-measure full-source acquisition and admission against 240 seconds, then global solve including load, FINAL, DETACHED and READBACK validation, signing, publication and scoped display. Size candidate and publication packets under a sufficiently staffed mix, commitments, horizon changes, unknowns and dense shared-resource conflicts. Run cold and repeat cycles from first pull against the owner’s 900-second target, with no required skips. This probe establishes neither operational safety nor a timing pass.

## Reproduce

Use the project verification environment on Linux from `focus-app`. The archived checks need no raw packets. They reconcile counts, sizes, manifest hash and readback IDs, and exercise negative controls. They cannot regenerate the envelope digest without the frames.

```sh
.venv/bin/python -B -m evidence.20.scale.check
```

For a fresh run, use the two processes on the same host and boot, with both ranges regenerated. The commands write the transient frames and per-line metadata under the ignored local cache. Use a clean checkout for independent replays.

```sh
set -eu
export PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1
mkdir -p evidence/20/scale/__pycache__
.venv/bin/python -B -m evidence.20.scale.fleet 1301 1325 &
first=$!
.venv/bin/python -B -m evidence.20.scale.fleet 1326 1350 &
second=$!
wait "$first"
wait "$second"
.venv/bin/python -B -m evidence.20.scale.aggregate > /tmp/focus-scale.json
.venv/bin/python -B -m evidence.20.scale.bridge > /tmp/focus-readback.json
.venv/bin/python -B -m evidence.20.scale.economics /tmp/focus-scale.json > /tmp/focus-prices.json
.venv/bin/python -B -m evidence.20.scale.check /tmp/focus-scale.json /tmp/focus-readback.json /tmp/focus-prices.json
```

Compare stable packet hashes, sizes, counts and IDs. Timings, platform and working-set peaks vary. No database, network, roster credentials or deployed service are involved. All packet readers here assume the trusted synthetic fixture generated by these scripts.
