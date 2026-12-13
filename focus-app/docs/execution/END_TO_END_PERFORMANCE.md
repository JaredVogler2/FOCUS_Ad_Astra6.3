# Where the pre-shift run can save time

[The full-density storage trial](../../evidence/20/scale/README.md) packed **375,000 jobs on 50 aircraft** in 322.89 MiB. Reconstructing each line verified every original byte. Of these jobs, 755 were blocked and stayed visible. All aircraft had a daily rate, including 16 clearly marked minor-model estimates. The two workers took 951.76 seconds including a 62.17-second stagger. They processed separate synthetic captures before any global solve. The 900-second target remains open.

[The calendar and staffing trial](../../evidence/20/horizon/README.md) found that the calendar ended before 49 deadlines. Adding five explicit synthetic work dates cleared those warnings without changing due dates. Three ordinary dense aircraft alone needed 1,544,340 mechanic minutes. The entire extended roster could supply at most 678,840. Keep this case for overload testing. A representative shift also needs a mix of completed, started and remaining work and a dated roster.

## Cut through authorized display

[Two 50-aircraft SQL and browser measurements](../../evidence/26/fleet/README.md) used 100 jobs per aircraft. Elapsed time to management display was 243.041 seconds cold and 203.609 seconds with signer recovery. The executable solve step, including its preparation, took 22.9 and 21.9 seconds based on the cumulative checkpoints. This leaves most of the end-to-end elapsed time in other steps. These two results do not predict the split at 7,500 jobs per aircraft.

The [manifest benchmark](../../evidence/26/projection/README.md) reduced median process CPU by 30.59% for one encoding step with equal digests. The next scaling test needs to preserve independent readback while bounding memory for typed projections, replay, the combined candidate, and publication. The browser must still show personal assignments, current readiness reasons and every aircraft, with costs restricted by grant.

## What the pre-shift pipeline measured

The [stage 20 SQL trials](../../evidence/20/fleet/README.md) used a synthetic replica with 50 aircraft and 800 jobs. The two runs scheduled in 9.701 and 12.705 seconds, or 21.9% and 18.8% of elapsed time through executable verification. Admission took 13.852 and 15.898 seconds. Validation took 9.040 and 17.322 seconds. First-pass runs with no improvement moves do not establish the bottleneck at full density. See the [dashboard comparison](dashboard/README.md) and [compact data study](../../evidence/20/packing/README.md).

**Current target** · Time from the earlier of first pull or cut through verified, authorized display must be within 900 seconds and the plan must be ready at shift start. The separate cut-to-finalize policy budget remains 20 minutes. Earlier proposals below are retained as engineering history.

## Initial study

> Stage 00 review. For implementation and current evidence see [progress](PROGRESS.md) and [application setup](../../README.md).

**Measure data movement first, alongside a full solve on exactly the same cut.** One synthetic SQL table took about 139 seconds to write and verify using JSON. The entire acquisition and admission step has 240 seconds. Loading the first build's snapshot more efficiently once saved 103 seconds. These are strong reasons to examine what happens before and after search. The live bottleneck remains unknown. The company loader and rebuilt scheduler have no comparable end-to-end timing yet.

**Protect the result.** One production cycle before each shift must deliver a plan ready at shift start. No mid-shift replan. [Observe changes independently](PERFORMANCE_GRADING.md), recheck dispatch and reconcile the next cut. Keep all current constraints, the complete dynamic fleet, exact objective, independent checks and full evidence. Use the [33-group test matrix](CONSTRAINT_OPTIMIZATION.md) for every change. The review found six more [specification issues](SPEC_CONFLICTS.md), including two ways an apparent optimization could hide a wrong answer. This is engineering advice under A-10 and A-11. No application, policy or SQL changes have been made.

**Workplace preference.** Use [GitLab with Python and JSON](GITLAB_DATA_PIPELINE.md) as the first deployment profile to test. A restricted SQL login successfully transferred and checked 5,000 rows without `pyodbc`. The ODBC timings below are historical comparison evidence.

## Which clock is tight?

| Milestone for the 50-aircraft planning case | Step target | Cumulative | Principal risk to measure |
| --- | ---: | ---: | --- |
| Company sources published at a consistent cut | 180 s | 3 min | Slowest producer, queueing, retries and atomic switch |
| Snapshot admitted, projections verified | 240 s | 7 min | Capture, evidence, graph construction, SQL writes and full readback |
| Executable selected | 420 s | 14 min | Load and verification, crew and time search, improvement, drift and fallback |
| App validation complete | 60 s | **15 min** | FINAL, tiers, serialization, hash and DETACHED |
| Staged and independently read back | 120 s | 17 min | Loading proof inputs and checking returned bytes with READBACK |
| Signed, published and committed | 60 s | **18 min** | Read model, concurrency and commit latency plus any approval wait |

The [policy targets](../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#L104) allocate **660 of 1,080 seconds outside the scheduling step**. Some of those seconds are for correctness checks. The 420-second scheduling step itself includes loading data. These percentages describe the budget. Actual shares are unmeasured. The older [timing review](OPTIMIZER_TIMING_REVIEW.md) defines the separate acceptance tests and required workloads.

- **900 seconds from the earlier of pull and cut through independent app validation.** Intake and scheduling each receive 420 seconds. There is zero slack for waits. As a trial, 120 seconds of staging and 180 of admission would leave two minutes of slack here. This trial is demanding given the measured edge table alone.
- **900 seconds through publication as the stretch goal.** The same trial would still take 960 seconds before extra waits. Holding scheduling, validation, staging for readback and signing at target leaves only 240 seconds total for source publication, admission and extra waits. A faster solver alone would have to save 180 seconds plus waits, leaving at most 240 seconds even for load, first pass and improvement together.
- **D-28 remains 1,200 seconds from cut through finalize commit.** The 120 seconds remaining at target must absorb all extra waits, including manual approval pending DEC-11. The shift-start deadline still applies. With the current 20-minute lead the five-minute risk alert is due by minute 15 if unpublished. Record later content verification and first usable scoped dashboard response separately. Also test actual floor readiness at shift start.

## New SQL measurements

| Synthetic 1,258,325 edges, ordered, 5,000 per batch | Sort and explicit encoding | Submit and commit | Count, read and verify | Total | Share of admission target |
| --- | ---: | ---: | ---: | ---: | ---: |
| pymssql with OPENJSON | 4.89 s | 102.44 s | 31.62 s | **138.96 s** | 57.9% |
| pyodbc with fast_executemany | 0.90 s | 148.81 s | 16.67 s | **166.37 s** | 69.3% |

The same edge digest came back both times. Submission dominated. ODBC's faster readback did not offset its longer submission in this trial. Only 101.04 or 73.63 seconds of the 240-second target would remain for the rest of admission if this cost held on the critical path. Capture server waits and client work separately before changing drivers. ODBC binding is in submission. Rounding each component independently can shift the sum by 0.01 seconds.

| 100,000 edges, median total of three runs | 1,000 per batch | 5,000 | 10,000 |
| --- | ---: | ---: | ---: |
| OPENJSON, generation order | 11.43 s | 9.00 s | 9.14 s |
| OPENJSON, key order | 10.92 s | 9.37 s | 8.94 s |
| ODBC, generation order | 10.05 s | 8.89 s | 9.28 s |
| ODBC, key order | 9.20 s | 9.05 s | 9.04 s |

Batches of 5,000 and 10,000 are both worth testing on the real distribution. Preordering helped some conditions and hurt others. The small trials alone would have given little warning of the larger ODBC submission cost.

[Reproduction, samples and limits](../../evidence/00/performance/README.md). The test uses the installed [SnapshotEdge](../../../sql/ddl/05_focus_snapshot_work.sql#L172) schema, its indexes and a source-role user. Both clients write one transaction and read back all 16 columns in edge-key order, checking counts and a full-stream SHA-256. The 1,258,325-row size comes from the [first build's 50-aircraft case](../../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md#L111). Only the row count and storage shape are shared. No company data, valid fleet or scheduler was involved. A single large trial per method and three smaller repetitions per condition cannot establish tail latency or a production driver choice.

The historical job, phase and edge counts alone imply 298,009 + 445,688 + 1,258,325 = **2,002,022 projection rows**, at least 201 batches at 10,000 per table and 4,004,044 row transfers with one readback. The average floor for those transfers alone in 240 seconds is 16,684 rows/s, rounded up. Other tables, source reads and transformations need time too. Signer sizing is separate. About 40,000 assignments, 115,000 duties and one disposition per job would imply about 453,009 rows, 46 batches and 7,551 rows/s even with all 60 seconds available. Crews, outcomes, commitments and manifests increase this. These floors establish minimum throughput for that hypothetical load. [P04's read-model insert test](../../../prompts/04_SQL_SERVER_PERSISTENCE.md#L74) is a different workload.

**The first trial also filled the disposable server's log.** Under full recovery without log backups, repeated writes and cleanup accumulated until SQL reported 9002 (`LOG_BACKUP`) during teardown. That series is excluded. The controlled rerun used a fresh disposable database with simple recovery and bounded, checkpointed teardown outside timing. The timed write remained atomic. A real recovery policy belongs to the database owner. Measure log bytes per cut, backup cadence, available space, growth, version store, waits and rollback time under normal recovery and a missed backup. Provision for a failed full transaction and retry.

## First experiments and their acceptance tests

### 1. Producer and source capture

Measure each feed's upstream extraction, transfer, publication, freshness, row and byte counts, schema version, first and last row, required coverage and retries. [DEC-08](../../../docs/reference/04_DECISIONS_AND_LESSONS.md#L289) sets two minutes p95 **per dataset**. That cannot certify the entire 180-second loader. Try bounded concurrency only for independent sources pinned to the same extraction instant. Compare the critical path with serial collection under realistic SQL contention.

Use producer deltas in shadow staging with nightly full reconciliation. For a missed sequence, changed schema or unreliable removals, reseed from the authoritative full set. Verify count, keys, multiset, content and effective time before atomic switch. Only the five named slow inputs are candidates for T−40 preload (`cday_op_plan`, `cs_windows`, `pnet_dag`, `cert_course_map`, `dept_team_skill_ref`). Reconfirm them at the cut. Never preload completions, WIP, shortages, rosters or attendance in place of current facts. Reconcile every row on every open line, including completed work. A [historical source](../../../docs/reference/09_DATA_SOURCES.md#L291) had 150 open lines and 192,525 master rows. Line count alone is a poor scale variable.

- [ST-03](spec_conflicts/detail/ST.md#st-03) identifies an unordered generic source query. Define identical total row order in both readers, including nulls and tie-breakers by projected bytes. Preserve duplicates. Source ordinals can alter certificate evidence even when values are unchanged. Measure sort cost and SQL spills against a matching index. Never rely on physical insertion order.
- [ST-04](spec_conflicts/detail/ST.md#st-04) concerns a clock correction between saved evidence and SQL team inference. The [two-session test](../../evidence/00/performance/inference.jsonl) captured team A in both cases. A later read in a separate transaction inferred team B. Holding the original SNAPSHOT transaction through inference gave team A, and B became visible after commit. This demonstrates the race on synthetic facts. Its frequency in production is unknown. Keep receipt, source rows and dependent inference on one consistent generation. Bound and measure transaction lifetime and version-store use. Parallel readers on separate connections do not automatically share a database snapshot.

### 2. Admission, memory and storage

Stream the [5,000-row reads](../../../prompts/05_SOURCE_CONTRACTS_AND_WIP_CENSUS.md#L116) through canonical serialization, hashing and compression. Persist capture evidence immediately. Build admission from verified stored bytes. Avoid simultaneous full row dictionaries, text, encoded blobs and graph copies. Measure decompression, parsing, object count, peak resident memory and CPU separately. Reuse immutable indexes only for matching inputs, cut-sensitive rules, scope, purpose and policy. Keep a full rebuild until incremental admission matches it on additions, withdrawals, corrections and time-only changes.

Test transport, batch size and preordering independently against real row widths, long evidence, Unicode, duplicate rows, nulls, mixed edge types and cross-line fan-out. Capture server execution plans, sort spills, logical reads, log flushes, lock waits and client encode/decode. Keep the [one transaction, dependency order, count and byte-ordered digest per table](../../../prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md#L309). A failed table rolls back the snapshot write. A digest mismatch prevents head promotion. Do not remove indexes or reduce checks on the strength of the single-table timings.

[ST-01 and ST-02](spec_conflicts/detail/ST.md) expose two independent cleanup failures. On a 21-day-old test snapshot the retention principal saw one candidate snapshot, zero visible tables and zero eligible rows even on apply. The administrator saw 35 tables and three eligible rows, then hit foreign-key error 547. Test one shared correction using statically named child-first operations under the restricted role. Verify dry-run and actual counts, protected heads and plans, grace periods, retries and rebuild hashes. Track retained bytes by age after many shifts. Schedule maintenance away from planning and record overlap if it occurs.

### 3. Load, validation and publication

The [first build](../../../docs/reference/04_DECISIONS_AND_LESSONS.md#L390) reduced a 1.7 GB snapshot load from 224 seconds and 12.1 GB peak to 121 seconds and 7 GB. The lean load alone would exceed both the 120-second and 4 GB stager targets. [R02-06](spec_conflicts/detail/R02.md#r02-06) identifies a missing compact-input contract. Test reconstructing only the necessary proof inputs by streaming verified bytes, including incumbent obligations under [SM-01](spec_conflicts/detail/SM.md#sm-01). Validate independent reconstruction against the full input. Preserve process and privilege boundaries. The 1 GB signer should never reload the snapshot.

Build immutable validator indexes once per validating process and verified input. Check every retained candidate independently. Use one topological pass for inherited parts restrictions. Two passes at the historical 44.1 seconds apiece would cost 88.2 seconds before sealing. Time FINAL and DETACHED individually under the 60-second app target, plus the separate stager READBACK. Measure the validation actually required for each path. A cache of solver feasibility answers cannot substitute for [independent proof](../../../prompts/18_INDEPENDENT_VALIDATOR.md#L268).

Batch read-model writes outside the long publication lock, check manifests, then move the head last. Rehearse corruption with unchanged counts, a competing publisher and a lost commit acknowledgement. Measure lock entry, durable completion and acknowledgement separately. Respect the approval gate. After commit rehash the stored display data. For the web, authorize before fetch, page by indexed stable keys, bound caches by scope and revision, and invalidate on head, grant or evaluation change. Load test concurrent shift-start reads and quarter comparisons. Keep grading, league work, twin and forecast from competing with the next cut. [Pipeline](../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#L38) · [Dashboard](../../../docs/reference/11_UI_AND_API.md#L362)

### 4. Make search faster without losing feasible work

A historical five-aircraft profile spent 65% in scheduling passes with about 69 crew attempts per phase. Another 18% went to validation, two thirds of that to rehashing. The [profile](../../../prompts/15_WHOLE_FLEET_SCHEDULER.md#L404) means search can dominate some workloads. Time load, graph preparation, first feasible decode, cost redispatch, improvement and each validation separately on the same fleet. Count attempts and reasons per phase. Include scarce specialists, contention across lines, long dependency chains, shortages, QA forks and carry-in. Test both of these baseline corrections **before** using parity as an acceptance criterion.

- **[SS-01](spec_conflicts/detail/SS.md#ss-01).** Certificate A ends at midnight and B starts then. The same person qualifies at every minute, but neither option covers the entire 23:30–00:30 booking. Never merge touching alternatives into a whole-window yes. Apply the [status decision](spec_conflicts/OWNER_DECISIONS.md#y01-04) and revocations first. For each person and AND group, index the furthest continuous end among valid alternative pieces starting at or before the proposed start. Take the earliest of those group ends. The booking must fit by that instant. This tests feasibility only. Resolve actual evidence and tie-breaks over the booking itself. The small [enumeration](../../evidence/00/performance/check_windows.py) found agreement for all 146,410 Boolean comparisons.
- **[SS-02](spec_conflicts/detail/SS.md#ss-02).** A 60-minute job on S3 had just one fit, midnight to 01:00. Of 311 valid start minutes, 281 allowed enough work time. Only midnight also met the qualification. The listed first opening, duty boundaries and cutoff missed it. On tiny cases enumerate every valid start, including release, end-floor, transfer, break, overtime, midnight and DST boundaries. Skip an interval only with proof that no earlier feasible choice is lost. Preserve the last refusal reason. A validator can reject bad assignments and still miss a needless deferral.

Use typed adjacency and a deterministic ready queue, prefix sums of open duty time, indexed UTC intervals, exact crew and activation bounds, and reversible updates limited to affected ledger entries. Check adjacent transfers on both sides. Three seats among 25 people have 2,300 possible combinations. Exhausting the current 2,000 trial bound means `CREW_SEARCH_BOUND`, never a proof of infeasibility. Preserve ordered preferences and the complete crew. Record how often a bound changes coverage.

Under a 420-second schedule step, let L be load, F first pass, H other overhead and B the optimizer budget. To reserve at least 150 seconds of improvement and keep the first pass within half of B, test `max(2F, F + 150) ≤ B ≤ 420 − L − H`. Pairing historical L = 121 and F = 143 solely as a stress example gives 293–299 seconds before H. More than six seconds of other work would exhaust that range. Run trials near the measured feasible interval. Budget whole moves and report overshoot. A fixture budget of 30 seconds can leave zero improvement.

Keep Python as the reference. Pursue compiled slot, crew or hashing work only after [stage 30's measured gate and parity tests](../../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md#L185). Overlap seed validation and independent decoding only where the result is consumed in the same order. Every move still requires the full named decode. Accept speculative moves in sequential order and discard stale work. Compare exact commitments, placed work, unknown aircraft, cost, travel, churn and overtime under equal move limits. Do not reward a lower dollar sum obtained by losing pricing or completion coverage.

## How to identify the limiting step

1. Record one trace per scheduled scope and shift, including missing runs. Start with scheduled trigger, actual start and pull. Reconcile wall time to the critical path, including unassigned gaps, instead of adding overlapping spans, percentiles or cumulative overhead fields. Record resource use and waits independently. Keep inputs, plan digest, incumbent, policy, seed, engine, approvals and outcomes linked to that trace without logging personal data.
2. Run the [stage 30 suite](../../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md#L250) on a cold and two warm cuts per size, then shadow all three shifts for at least two weeks on representative company non-production data. Compare full solve with drift, ordinary repair and failed repair followed by full solve without restarting the clock. Include concurrent collection, evaluation and user load. Report cut-level median, p95, maximum and every miss by mode. With few samples, publish the raw observations.
3. Change one thing at a time on paired inputs. Prioritize by measured reductions in end-to-end wall time and missed starts. Compare daily resource consumption too. A change that speeds one step while delaying another has to improve the whole run. Require the [constraint matrix](CONSTRAINT_OPTIMIZATION.md), complete inventory, zero violations and zero required skips. Any proposed change in feasible choices belongs in rule review first.
