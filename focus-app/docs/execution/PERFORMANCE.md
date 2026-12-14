# Full-density performance and storage

The [current report](../../evidence/30/REPORT.md) links measured results, source fingerprints, configurations, hardware and replay instructions. The target is 900 seconds from first pull or cut, whichever comes first, to an authorized view before the shift. Fixture timing includes a different storage path from SQL Server.

The [scale report](SCALE_REPORT.md) compares full and rolling horizons, the timing gap, tested optimizations and coverage under CS722 disruptions. It separates the 20-minute acceptance limit from the 15-minute display target.

## Latest full-volume trials with all material dates

On [214,697 released jobs](../../evidence/30/dated/README.md#full-density), the file worker took 1,881.247 s for input, 871.415 s for the executable and 2,404.488 s for forecast including independent checks. It used 6,154 MiB peak RSS. All 214,697 jobs had forecasts. Separate [SQL deadline tests](../../evidence/30/dated/README.md#sql-deadline-at-full-density) reached 900 s without finishing acquisition. The second recorded 615.499 s through source completion. The [third trial](../../evidence/30/dated/README.md#where-the-third-full-sql-run-stopped) recorded 444.324 s before storage, 196.655 s through the manifest check and 257.932 s through the last acknowledged inserts. The transaction did not reach commit. The nine smaller [database cycles](../../evidence/30/dated/README.md#sql-trial-with-rust-and-verified-input-reuse) recorded both successful and interrupted publication at 3,040 jobs.

Driver calls used 210.637 s within 257.932 s of reporting inserts. Time inside the driver includes client preparation, transport and execution. Measure those costs separately before attributing them to SQL Server. Verify stored rows before promotion. A capture cursor measured [16.4% less CPU](../../evidence/30/bind_next/README.md) for five providers. The cold runs do not establish the effect of this change on SQL elapsed time. See the [technical guide](../../../README.md#technical-optimization-and-performance) for comparisons and timing boundaries.

[SQL Server measurements](../../evidence/30/transport_next/README.md) now cover the same five tables with typed readback and rollback. Checking the second manifest as ordered values reach SQL, preparing one batch ahead and using adaptive gzip reduced the combined median from 9.579 to 8.594 s. These experimental paths are opt-in. A late digest failure rolled back all 20,112 rows already written. The [crew comparison](../../evidence/30/crew_next/README.md) reduced duty recomputations without changing candidate or validation results. The cost of a failed fast attempt can outweigh the gain in a saturated pool.

The separate [CS722 cut at full volume](../../evidence/30/board_next/README.md#full-cs722-deadline) exhausted the deadline in reporting inserts with 204,675 jobs. Available disk reached zero. The [single indexed insert trial](../../evidence/30/set_insert/README.md) found only a 0.24% median change in a controlled smaller comparison. Retain direct batches.

[Reusing exact UTC timestamp text](../../evidence/30/times_next/README.md) reduced median CPU for independent validator hashes by 10.4% for the executable and 19.6% for forecast on 800 jobs. [Checking discarded entries in Rust](../../evidence/30/fragment_next/README.md) reduced wall time for generic validation of one 47-block synthetic document by 53.2%. These measure different work and cannot be added.

### Reusing verified input for adjacent app steps

A protected app worker can [schedule and validate together](../../ops/schedules.md) with `--through-validation`. It reconstructs the cut from independent source evidence for scheduling. On the next lease it rechecks scope, the compressed payload hash, snapshot header, source seal, policy and the entire journal against the manifest. Only then may it reuse that immutable cut once. Each validation still computes its own checks on the committed candidate. The next purpose, a retry in a different worker and the stager require their own reads.

The [integration tests](../../tests/integration/test_paired_replay.py) count one rebuild per pair, reject changed evidence and exercise contention. The [SQL cursor checks](../../tests/integration/test_scoped_sql_payload.py) reject a changed payload even if it decompresses to the same content. Revision 3 of the pipeline benchmark splits process time at the validation lease attempt. Its validation peak is cumulative within the process. Do not add the two peak memory values together.

A separate [fixture-only app process](../../evidence/30/board_next/README.md#three-reduced-cycles-with-a-resident-app-process) reused the reconstructed input for the authorized dispatch review and the forecast after the executable pair. It rechecks all datasets, scope, SQL permissions and compressed bytes. All cold, recovery and repeat decisions matched the earlier reduced profile with 2,897 jobs. A new process starts on each cut. No runtime policy changed.

## Actual releases and lifetime volume

Run the [released-work experiment](../../evidence/30/staggered/README.md) separately from the upper-volume test. The fixture CLI uses `--suite staggered`. For the isolated SQL Server and browser cycle select `--suite pipeline --workload staggered`. The pipeline benchmark still defaults to the 7,500-job-per-aircraft stress workload. The two sources have distinct identities, censuses and receipts. The synthetic lead is an assumption for baseline jobs only. No time filter changes the live source query.

On the [50-aircraft staggered cut](../../evidence/30/staggered/README.md#full-50-aircraft-pre-shift-timing), the file-backed journal took 1,345.636 seconds through promotion and another 587.414 seconds for [independent replay](../../evidence/30/staggered/50/replay.json). The 1,933.050 seconds before scheduling already exceed the 900-second target. [Executable validation](../../evidence/30/staggered/50/executable.json) passed at 2,609.991 seconds with 4,377 MiB peak worker RSS. Scheduling after replay took 646.098 seconds, followed by 30.843 seconds of independent validation. On a [separate SQL Server run](../../evidence/30/staggered/pipeline/1/python.md), 4,688 jobs on one aircraft took 289.679–367.088 seconds to a restricted browser display, with the time-source caveat and limited search described in the report. Future trials should measure source readback, serialization, projection insert and independent verification separately on the same hardware. Preserve every released order and all safety checks.

The [full worker receipt](../../evidence/30/staggered/50/native.json) measured 4,550.856 seconds for fixture generation through both plans, including a 1,908.443 s forecast pass with independent validation. Both plans passed with complete inventory and no violations or required skips. Peak worker RSS reached 6,030 MiB. See [consecutive intervals and outcome counts](../../evidence/30/staggered/README.md#both-plans-validated-on-50-aircraft). Neither plan was published by this measurement.

## Where time went

The [five-aircraft run](../../evidence/30/production/5/python.json) spent 228.800 seconds acquiring and admitting the synthetic fixture, 126.480 seconds reconstructing the cut, 82.141 seconds in the executable first pass and 342.718 seconds in the forecast first pass. Verification, crew work, projection writes and replay all need attention. The largest remaining test is a complete, shared-resource 50-aircraft SQL run through display. A full run must preserve every job, exact commitments, predicate checks, unavailable facts and cost evidence.

The [later 50-aircraft CLI replay](../../evidence/30/production/50/replay.json) recovered all 375,000 jobs and 1,194,604 edges. The CLI took **2,974.459 seconds before scheduling** on the shared host. Full fixture generation took another 65.296 seconds outside that interval.

| Interval | Elapsed seconds |
| --- | ---: |
| Capture and readback | 148.382 |
| Admission | 316.656 |
| Build snapshot | 279.788 |
| Prepare projections | 185.660 |
| Complete the source run | 142.286 |
| Store snapshot and projections | 702.781 |
| Verify projections | 187.004 |
| Promotion and remaining acquisition overhead | 39.766 |
| Independent rebuild and verification | 972.136 |

[Executable FINAL on the sealed cut](../../evidence/30/production/50/executable.json) reached **4,458.811 seconds** from first pull with a peak scheduler RSS of 5,962 MiB. This adds 1,378.128 s of scheduling after replay and 106.224 s of independent FINAL. The reported schedule interval of 2,350.264 s already includes 972.136 s of replay. The executable decision hash is identical to the [separate diagnostic](../../evidence/30/decoder/executable50.jsonl). No SQL publication or browser display is included.

[Staggered arrivals](../../evidence/30/staggered/README.md) measure a different population at each cut. [Seeking past closed shifts](../../evidence/30/staggered/seek.log) and [reusing crew availability](../../evidence/30/free_geometry/README.md) reduce particular searches. [Empty projection reasons](../../evidence/30/projection_reasons/README.md) preserve the complete 35-table manifest, with mixed total timing. These changes were made after the sealed 50-aircraft test began.

Local checks on [28 projection pages](../../evidence/30/page_speed/README.md) and [seven collections of JSON rows](../../evidence/30/reader_speed/README.md) measured faster readers after this full run began. The results do not establish new end-to-end times. The full replay was a local synthetic fixture run. Production SQL transfers, GitLab scheduling and the authorized display are outside its measured interval.

The [50-aircraft failure receipt](../../evidence/30/production/50/python.failure.json) puts the source pull, readback and admission at 500.540 seconds before snapshot work. A later [source adapter trial](../../evidence/30/rows/README.md) measures smaller row containers and exact replay. The [optional Rust trial](NATIVE_DECISION.md) measures serialization separately from the Python scheduling engine.

The [50-aircraft executable](../../evidence/30/decoder/README.md#executable-final) passed independent FINAL at 6,041 MiB peak RSS but missed the first-pass, scheduling, FINAL and end-to-end budgets. The [specialized typed read](../../evidence/30/staging50/README.md#specialized-typed-reader) is 36.4% faster by wall time on the same input. It still exceeds the entire staging allowance.

The [7,000-second limit](../../evidence/30/production/50/python.aa2143e.failure.json) stopped the sealed 375,000-job measurement during forecast scheduling. This preserves the previously completed executable check but gives no forecast finish time. The 900-second display goal was missed.

## Snapshot format

The [V2 codec](../../focus/data/dense_snapshot.py) keeps a single globally ordered document for the scope. Repeated identifiers and content digests are stored exactly. No string is truncated. The admission revision stays separate from the storage encoding. An absent encoding marker binds historical source manifests to V1. Older scenarios keep V1. Every new V2 replay checks the exact snapshot identity, ordered frame offsets, counts, dataset receipts, canonical spellings, dictionary, expanded bytes, and content hashes. The SQL path assembles bounded chunks in a connection-local temporary row, verifies the compressed length and digest, and inserts one immutable artifact inside the existing projection transaction.

The maximum stored document is 512 MiB before SQL gzip. The maximum logical expansion is 8 GiB with 96 MiB per frame. The pull reader rejects oversized records and dispatches selected collection rows in groups of at most 256. It still holds the job census and the typed facts required by the independent validator. The [one-line check](../../evidence/30/snapshot/result.json) includes both representations in memory and measures exact readback. The test also checks phases, edges, economic inputs, commitments, qualifications and estimates. It uses the earlier workload with all rework open.

Remaining risks include Python object overhead, SQL transfer time, large projection tables, repeated digest computation and the need to reproduce compressed bytes exactly on a future zlib update. Recheck byte parity on the target runtime before upgrading. A mismatch rejects the cut. The same file size or a matching row count cannot substitute for a byte-level check. These experiments give no assurance of 50-aircraft memory compliance.

### Large dictionaries

V3 uses a [fixed 132 MiB window](../../focus/data/digest_window.py) across the ordered blocks. It applies to new revision 10 snapshots from 100,000 jobs. Each historical manifest selects its original decoder. The [full-size measurement](../../evidence/30/snapshot50/README.md) includes all 375,000 jobs. The stored limit and maximum logical expansion are unchanged. Peak memory for the entire SQL workflow is still unverified.

## Graph references in the published plan

At 20,000 job dispositions or more, new operational publications use version 2. The snapshot retains every original hard edge and rework link. Each signed graph field contains the number of rows and the SHA-256 of the canonical ordered array, including its evidence. FINAL, DETACHED and READBACK independently compare the counts and hashes to the relevant snapshot. A graph change invalidates the publication even if a caller supplies a matching new outer digest. Existing V1 publications keep the full arrays. Replay uses the stored version, independent of the writer threshold. The signer still receives all projection labels, crew decisions, incumbent declarations and frozen goals without access to the source.

[Single-aircraft measurements](../../evidence/30/artifact/README.md) and [full typed staging](../../evidence/30/staging50/README.md) show the remaining size, memory and time risks. No timing or payload limit changed.

### Large candidate and publication records

At 100,000 job dispositions the writer selects `focus-candidate-2` before hashing each PATH and FINAL proposal. The receipt records that encoding. Every field is retained. Each independent 8 MiB block uses the [same digest dictionary and expansion checks](../../focus/data/dense_snapshot.py) as V2 snapshot frames, with separate candidate and publication prefixes. The candidate ID remains the SHA-256 of the stored unsigned canonical document. FINAL still covers the full logical record including ID. The publication signature covers the exact framed envelope, with the candidate, labels, incumbent and goals inside. Neither historical version requires a new ID. Changing the threshold after a failure cannot change the existing stage bytes.

The [reader](../../focus/plan_wire.py) bounds documents to 512 MiB, logical expansion to 8 GiB and each collection to four million members. It uses [typed batches](../../focus/validation/decode.py) of up to 256 for candidate activities, dispositions and commitments. It requires complete frame order, UTF-8, exact JSON and dictionary spelling, and source-independent proof of each candidate and envelope digest. A read of a prior head consumes and checks every frame while retaining only the incumbent section. This implementation still holds the typed plan, many projection rows and an 8 MiB individual row limit. Version-sensitive zlib byte parity remains a deployment check.

[Fault tests](../../tests/integration/test_plan_wire.py) exercise both purposes with small forced frames, changed crew, bad hashes, wrong envelope types, truncated bytes, replay across threshold changes and prior head defense. [SQL Server tests](../../tests/integration/test_publication_sql.py) exercised both old-to-new format transitions through role-specific publication, projection verification, dispatch, commitment tampering and retry. These are synthetic contract tests. The single-aircraft size experiment above uses a different frame configuration. No full-density publication size or sign-off is inferred.

## Fixture journal

[Paired reads](../../evidence/30/fixture_seal/README.md) measured one authenticated revision for the run and its manifest during a fixture seal lookup. Median CPU fell from 661.884 to 282.876 ms on 31,837 readiness gaps. A subsequent lookup rereads the head. Independent reconstruction and all SQL read paths remain in place.

A [second trial](../../evidence/30/fixture_decode/README.md) measured a separate change to decoding one source revision. Median CPU fell from 451.400 to 390.179 ms across 16 alternating pairs. The full canonical comparison still runs before a revision is consumed. These isolated CPU results do not combine into a measured fleet speedup.

## Component measurements

* [Graph indexes](../../evidence/30/graph/results.json) kept twelve ordered results identical across 20,000 synthetic jobs. Peak traced Python allocations for building the graph fell from 26,653,064 to 11,537,512 bytes. Run `PYTHONHASHSEED=42 .venv/bin/python -B evidence/30/graph/compare.py`.
* [Six canonical sections](../../evidence/30/chunks/README.md) matched all bytes and chunk boundaries. Median CPU reductions were between 12.7% and 30.1% over eight alternating pairs.
* [Typed batches](../../evidence/30/snapshot50/typed30paths.json) used a 256-row sample from each of seven dense collections. Twelve conversions per reader took 2.559 seconds of process CPU for the reference and 1.006 for precomputed schemas. Each typed hash also matched the [separate control](../../evidence/30/snapshot50/typed30paths.d77b36b.json). Run `PYTHONPATH=. python evidence/30/snapshot50/typed30paths.py /tmp/measure30/50` after generating the [frames](../../evidence/30/snapshot50/README.md). This measurement used the codec at `d77b36b`, before the concurrent changes to canonical output batching. It excludes frame handling, JSON parsing, identifier sharing and publication.
* [Paired Rust and Python plans](../../evidence/30/native/PLANS.md) matched across six cases. The interval sweep showed mixed timings. The first dense fleet benchmark to enter the engine had a 541.915 second neutral decode alone, exceeding the entire 420 second executable scheduling allowance before economic redispatch.

## Decisions still open

The reference engine is Python. The [optional Rust kernels](NATIVE_DECISION.md#opt-in-benchmark) run only in explicitly requested synthetic benchmarks. Production qualification is outstanding. The [search budget study](../../tools/search_budget_study.py) retains DEC-34 as an owner decision. Zero-move trials measure feasibility with economic redispatch and do not establish optimality. The [scoring lab](../../evidence/30/scoring_lab/README.md) keeps experimental rules separate from operational grades.
