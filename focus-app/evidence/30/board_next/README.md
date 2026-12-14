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
