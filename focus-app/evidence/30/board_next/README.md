# How soon could a team lead see the work?

[Shift readiness](https://focus-ad-astra.vercel.app/#readiness) shows aggregate results from two reduced synthetic workloads. Both cover 50 aircraft. The full-volume 15-minute target remains open. The public page cannot release work or connect to a database.

## Time to each view

Elapsed seconds start at the earlier of first pull and cutoff. The simulated cutoff was October 26, 2026 at 05:40 Eastern. The shift began at 06:00. The first column times finalization of the executable plan. Each subsequent column includes all earlier work.

| Workload and run | Finalized | Lead with dispatch checks | Manager after forecast |
| --- | ---: | ---: | ---: |
| [Control](control/native.md) cold | 107.632 | 136.725 | 217.307 |
| Control recovery | 143.948 | 175.667 | 247.394 |
| Control repeat | 122.085 | 146.721 | 217.546 |
| [CS722](cs722/native.md) cold | 127.135 | 149.998 | 217.228 |
| CS722 recovery | 109.362 | 131.294 | 197.431 |
| CS722 repeat | 107.135 | 131.857 | 197.255 |

The lead signed into Chromium with access to one team. The test compared every displayed assignment with the authorized result, including crew, dispatch checks and blocking reasons. The manager used a separate authenticated session after the forecast, and saw 50 matched aircraft. A lead can see work before a new delivery forecast is available. All forecast placements are conditional. Dispatch always needs current evidence.

The second sample interrupted the signer after durable acceptance and before finalization. It checked for premature visibility, resumed the same acceptance, then checked the authorized screens. A separate same-key replay after those displays preserved the acceptance, frozen goals and proof history. That extra verification took 9.708 s in the control and 8.550 s in the CS722 study. Cold and repeat are separate cycles. Summing all three samples does not measure one shift.

## What the crews received

The [control](control/native.json) used the historical code 9902 at position 2 with possible rework distributed evenly. Of 3,040 released jobs, the executable scheduled 2,299 and held 741. The forecast placed all 3,040 with 485 dated eTRAC shortages. The lead saw 39 checked assignments for eight mechanics. Of these, 13 were ready and 26 were waiting. There were 23 incomplete predecessors, six open QA holds and six findings of insufficient remaining time. Reasons overlap. The frozen fleet baseline covered 1,074 work units in 92 goals.

The [CS722 study](cs722/native.json) placed CS722 at position 2. Codes 9901 and 9903 remain placeholders. It assumes positions 2 and 3 generate 80% of potential rework. Of 2,897 released jobs, 2,688 were baseline work and 209 were written repairs. The executable scheduled 2,207 jobs and held 690. With 405 dated shortages the conditional forecast covered all 2,897 jobs and priced all 50 finishes. The 3,790 assignments, 6,572 duties, 10,521 graph edges and forecast decision digest matched the [independent horizon control](../horizon/CS722.md). That control calculated $4,364,175.69 in projected cost on 18 late aircraft. The matching SQL receipts report rate coverage and criticality, with no separate total-dollar field.

The CS722 lead saw 36 checked assignments for eight mechanics. Fourteen were ready and 22 were waiting. Twenty had an incomplete predecessor, six an open QA hold and four insufficient time left. All three cycles preserved 906 frozen units across 89 goals. Neither profile left an unchecked assignment. Both had complete job inventories, zero violations and zero required skips in every sample.

The CS722 source used the [binary parameter experiment](../binary_next/README.md) for 42 batches containing 161,784 rows and 51,642,454 uncompressed JSON bytes per sample. Its snapshot upload had 19 blocks. SQL returned lengths, hashes and transaction checks. This reduced fixture was below the shared dictionary threshold. At the cold cut acquisition used 62.589 s, both scheduling workers used 40.110 s, independent validation used 21.670 s and staging with readback used 47.245 s. Dispatch and the lead browser together took 21.729 s. Peak RSS across the three samples was 752 MiB for the source worker, 413 for the scheduler, 640 for staging, 119 for the signer and 66 for the web worker.

The [archive verifier](audit.py) checks timing order, source scope, roster, validation proofs and reference decisions. Each sample has two plans with four independent validation records apiece, covering the candidate, serialized bytes, detached artifact and stored readback. For each workload this gives 24 distinct records. The browser and signing checks ran on the disposable system. Offline verification can compare digests and inventories, without reproducing an authenticated session or the original private keys.

## Reusing one verified cut in the app worker

The optional `--resident-app` study shares one app process for the executable pair, dispatch checks and forecast pair. It starts fresh on each cut. Input reconstruction remains independent of the source worker. Before any reuse the worker checks scoped SQL bytes against the original compressed hash, reconciles the source manifest and rereads every captured dataset. The process uses a fixed role, policy, scope, cut and pipeline request. Each scheduling and validation step still obtains its own lease. Dispatch reruns the authorization and readiness checks. The signer, stager and browser retain separate processes and credentials. At step failure or timeout the private process ends and the next invocation starts cold.

The [session tests](../../../tests/bench/test_benchmark_session.py) exercise identity, order, input bounds, timeout and teardown. The [reconstruction tests](../../../tests/integration/test_cycle_replay.py) cover a changed dataset, a changed snapshot count and a mismatched service or process. The [ordinary adjacent validation feature](../../../docs/execution/PERFORMANCE.md#reusing-verified-input-for-adjacent-app-steps) remains separate. No live worker uses the new session.

### Three reduced cycles with a resident app process

The [third study](resident/native.md) at `183644d` used the same 2,897 released CS722 jobs as the second. The shared Linux machine reported 4 vCPU, 16 GiB, a Xeon Platinum 8573C and Python 3.12.14. Starting at the earlier of first pull or cutoff, the [receipt](resident/native.json) records these cumulative times in seconds.

| Sample | Finalized | Lead with checked work | Manager after forecast |
| --- | ---: | ---: | ---: |
| Cold | 114.744 | 131.781 | 205.065 |
| Signer recovery | 109.198 | 125.295 | 185.903 |
| Repeat | 106.108 | 123.331 | 189.605 |

The independent [archive tests](test_boards.py) matched both plan decisions, assignment counts, duties, job dispositions, objectives, lead status counts and blocking reasons to the earlier CS722 study. Each cut recorded one initial reconstruction, one dispatch reuse and one forecast scheduling reuse. All 24 validation records passed. Both validation leases rechecked input as well. The interrupted acceptance used the same durable signer record and the extra 9.773 s replay preserved frozen evidence. All three lead views showed 14 ready and 22 waiting. Peak scheduler worker RSS reached 419 MiB. Published work and 906 frozen units did not depend on a forecast finish.

Median dispatch checks took 10.373 s here and 16.834 s in the previous CS722 trial. Median forecast scheduling took 11.084 s here and 17.817 s previously. Source and host conditions also varied. The ordinary benchmark comparator flags the worker change as a configuration mismatch. These observations do not isolate the effect on fleet run time. The public Shift readiness tab shows the earlier two studies. The full workload still requires a complete trial.

Use the same disposable instructions below at `183644d` and insert `--resident-app` after `--cs722 reduced`. A matching protocol-3 extension must be installed in the child interpreter. Leave SQL installer time and simulated clock mismatch visible in the report.

## Full CS722 deadline

**The full-volume attempt did not reach scheduling.** At `e355352` the [cold trial](cs722-full/native.failure.json) exceeded 900 seconds with no complete input transaction, accepted plan or authorized display demonstrated. The workspace reached zero available disk space during the reporting writes. Teardown returned about 18 GiB. This is evidence of a failed run on a storage-constrained shared host. It cannot establish sustainable SQL throughput or isolate the benefit of the new wire format. The [three earlier deadline misses](../dated/README.md#sql-deadline-at-full-density) used a different cut with 214,697 jobs.

The [release census](../horizon/CS722.md) gives 204,675 visible jobs from 375,000 lifetime jobs. It includes 189,000 baseline jobs and 15,675 written repairs. Of the open jobs, 62,925 had reached load and 141,750 were awaiting their station. Potential repair weights were 1, 1, 4 and 4 across positions 0 through 3, with CS722 at position 2. The volume of later repairs is an assumption.

| Consecutive interval | Seconds |
| --- | ---: |
| Capture and source readback | 55.023 + 18.262 |
| Admission | 112.073 |
| Snapshot and reporting rows | 84.837 + 56.621 |
| Complete the source run | 60.143 |
| Seal, validate and lock | 0.041 + 77.050 + 0.064 |
| Compress, upload and prepare manifest | 11.585 + 6.422 + 20.580 |
| Acknowledged reporting batches only | 358.530 |

The first five substeps through row preparation already used 326.816 seconds of a 240-second input allowance. Before reporting inserts the measured intervals totaled 502.701 seconds. SQL acknowledged 333 batches containing 1,997,897 rows, including 204,675 jobs, 445,949 phases, 930,452 edges and 28,867 shortage rows. The inserts included 335.020 seconds inside driver calls. The 861.231-second sum excludes the outstanding batch, gaps and worker overhead. An acknowledgement does not prove commit or stored readback. The last observed source high-water mark was 3,486 MiB.

The [JSON](cs722-full/native.failure.json) reports the original `BENCHMARK_TIMEOUT` at 900.242 seconds. Replica cleanup surfaced `SQL_UNAVAILABLE` in the [outer report](cs722-full/native.failure.md). The outer 940.687 seconds include 38.980 seconds of fixture setup. The checkpoint recorded 31 native frame encodings and 1,921,468 initial JSON calls. No scheduling kernel ran. This version did not persist requested board or binary options on failure. The command requested both. There are no completed binary transfer counters for this run.

Use the reproduction below at `e355352` with `--cs722 full --binary-source --engine native` and a new output directory. Allow ample space for SQL data, transaction log, tempdb and recovery. Avoid rerunning on a 32 GiB overlay shared with the toolchain. Keep production capacity planning separate from these temporary files. The [archive test](test_deadline.py) binds the raw receipt, admission phases, table counts and missing outcomes.

A later [full-density source diagnostic](../storage_sql/CAPACITY.md) completed the same CS722 inventory under an extended lease. It verified 204,675 jobs, using 1,140.253 seconds for acquisition alone. The original deadline attempt remains a failure.

## Test conditions

The [runner](run.py) queries a seeded local SQL Server 2022 replica through restricted roles. It admits the released jobs, writes and reads back the snapshot, runs both plan purposes, independently validates, stages, verifies stored artifacts, signs, accepts, freezes the executable goals and observes the browsers. The measured calls include SQL reads. Replica installation, synthetic source preparation and an enterprise upstream loader are outside this test. The elapsed clock advances from a synthetic cutoff while SQL leases use the actual server date. The receipts preserve `ACQUISITION_CLOCK_MISMATCH` and leave the overhead estimate unknown.

Both workloads use 912 rostered people and 90 virtual support records, the 90-day calendar, shared resources and aircraft-specific dependencies. Each is an initial cut without prior commitments or an individual tool feed. They use the optional Rust start search, a 30-second research budget per purpose, zero improvement moves and no optional solver. No optimum is claimed. Both the job mix and implementation changed between the trials, and other activity varied on the shared four-vCPU, 16 GiB host. Differences between the times cannot isolate a speedup.

## Reproduce

Follow the [disposable SQL instructions](../../../docs/execution/SYNTHETIC_DEVELOPMENT.md#what-works-today). Use Python 3.12, the locked package versions, the matching [Rust extension](../../../docs/execution/NATIVE_DECISION.md), headless Chromium and Docker. Start from a clean checkout in `focus-app`. Use a new directory outside the checkout and a fresh disposable instance per workload. The installer creates its own database on loopback port 16393.

```bash
(
  set -euo pipefail
  export FOCUS_CONTRACT_SQL=1
  source tools/disposable_sql.sh
  bash tools/verify_sql_server.sh
  python -m evidence.30.board_next.run --cs722 reduced --binary-source --engine native --out /tmp/board-cs722
)
```

Use commit `e355352` for the CS722 run. For the control at `6346428`, replace `--cs722 reduced --binary-source` with `--dated-demo=true`. Change the output directory as well. Repeating the trials produces new timestamps and identifiers. To verify the **archived** observations on the current branch run `python -m pytest -q evidence/30/board_next docs/execution/dashboard/test_risk_data.py`.
