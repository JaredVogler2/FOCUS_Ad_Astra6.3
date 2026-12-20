# Resident fixture worker

Stage 30, brief 04. Keep the default isolated pairs. The draft resident worker remains a synthetic experiment. For comparison, retain f9c9a32 for the prior resident session. [The application binding](../../../focus/data/snapshot_store.py) is a frozen record. Each [pipeline invocation](../../../focus/orchestration.py) gets new purpose-specific state and each step still claims a lease. The executable pair may seed one cut only after both its independently committed operations succeed. A blocked or partial pair evicts it even if input authentication already succeeded. The forecast pair expires it.

| Consumer | Always required | Eligible reuse |
| --- | --- | --- |
| Source | Landing capture, ordered journal readback, admission, projections and committed verification | None of the app worker |
| Executable schedule | Scope, promoted source, bounded payload, complete reconstruction, canonical bytes and current commitments | Cold |
| Adjacent validation | Separate lease, persisted candidate, scoped header and seal, payload digest, all source rows and receipts, final and detached checks | Same verified cut within the pair |
| Stage and sign | Distinct credentials, independent committed reads, proofs and readbacks | None of the application binding |
| Dispatch | Current authority, head and evidence checks, dispatch eligibility for each action | Original verified facts only. A newer cut gets its own check |
| Forecast | Fresh purpose, new ledgers and validation state, reauthenticated scope, source, payload and all datasets | Only the immutable executable input. No prior assignments or decisions |
| Next cut | New process and current source evidence | No application object |

The decoded-index audit found two mutable children. The census index now freezes its map reference. Sealing the disposition book detaches the original maps, freezes reasons in insertion order and blocks reassignment or deletion. The [recursive test](../../../tests/integration/test_resident_binding.py) traverses the retained admission, including derived indexes and policy values. Closing the cycle, an error, interrupted worker, changed privilege, new source version, process or worker change ends reuse. A new authorized worker starts cold. The 512 MiB default payload ceiling still applies. A compressed digest can avoid a second SQL decompression. Fixture file reads still authenticate the full member. The test changes a gzip timestamp while preserving uncompressed bytes.

Run from the candidate checkout with locked dependencies

```sh
python -m pytest -q --tb=short tests/unit/test_scope.py tests/unit/test_readiness.py tests/unit/test_snapshot_builder.py
python -m pytest -q --tb=short tests/unit/test_snapshot_replay.py tests/unit/test_admission_readback.py tests/unit/test_template_reuse.py tests/integration/test_paired_replay.py tests/integration/test_cycle_replay.py tests/integration/test_scoped_sql_payload.py tests/integration/test_resident_binding.py tests/bench/test_benchmark_session.py
python -m ruff check .
python tools/check_imports.py
```

The first group passed 51 checks. The second initially passed 121 with three child-session failures because the pipe test supplied only a role and mode. Using a complete fixture service restored all 39 session checks. The full second group then passed 124 checks in 217.90 s on a shared host. The successful fixture sequence observed one reconstruction, reauthenticated dispatch reads and a forecast input hit. Fault cases retain the original evidence and cannot publish a forecast. The [worker tests](../../../tests/integration/test_cycle_replay.py) cover post-executable corruption and the [SQL cursor tests](../../../tests/integration/test_scoped_sql_payload.py) exercise scope and digest checks. They cannot establish SQL wall time or lower memory use.

Next compare paired SQL workers, resident workers and a source-only direct template trial. Require the lead and manager observations, rendered values, all decisions, validation coverage and memory by role. A deadline difference cannot be used as parity. Remove `--resident-app` to return to ordinary isolated workers.

## Direct precedence between two cuts

The [new experiment](../../../tools/template_pair.py) is private to one fixture source process and thread. It accepts the [authenticated exchange](../verified_refresh/README.md), requires a fresh successful head promotion and matches the next shift using the site calendar. The next authenticated revision must link to the original producer proof. Every read still checks current order and ordered PNET digests. Key version 1 includes the business scope, producer generation, network revision, query and schema, admission revision, planning policy and effective edge rules, plus the model and successor. Changes, a full fallback, missing proof, failed acquisition or an intervening shift cause a cold read or rejection. A third use is forbidden.

The only reused values are tuples of direct precedence rules with source ordinals. Each line resolves its own jobs, signs and lag, and every source reference binds to the new evidence. Ambiguous rules, cycles, missing endpoints and rework keep the existing independent logic. All subsequent readbacks reconstruct through the original path. [The two-cut fixture test](../../../tests/integration/test_template_admission.py) checks the complete canonical reconstruction and projection ledger. [Fault tests](../../../tests/unit/test_template_pair.py) include reordered input, changed lag and blocked promotion. A first test used a temporary app root to load policies and failed. Loading the repository policies before redirecting disposable inputs fixed it. The combined 123-test scope then passed.

The default retained budget is 16 MiB, with an absolute ceiling of 32 MiB. Every entry includes a conservative charge for its key, tuple and dictionary capacity. Overflow discards the entire partial collection. [The separate memory probe](memory.py) records Python allocations through graph construction, counts the retained graph data including the map behind the read-only view and reports whole-process high water. The 512 MiB payload limit is a separate check. Allocation tracing stays outside the paired timing run.

From a clean candidate with the native wheel, locked dependencies, browser and disposable SQL Server 2022 available, run

```sh
python -m pytest -q tests/unit/test_template_pair.py tests/integration/test_template_admission.py tests/unit/test_template_reuse.py tests/unit/test_order_refresh.py tests/unit/test_acquisition.py tests/unit/test_admission_readback.py tests/unit/test_snapshot_replay.py tests/unit/test_template.py
python -m pytest -q evidence/30/resident_cut
python -m evidence.30.resident_cut.memory > "$out/memory.json"
bash evidence/30/resident_cut/run.sh "$out/resident"
```

The [runner](runner.py) uses six fresh SQL restores in forward and reverse order. It retains all 50 aircraft in the dated CS722 demo with 2,774 orders at the previous cut and 2,897 at this cut. This small workload tests the mechanism only. A prior observation at the same producer revision supplies PNET row timestamps to every arm. The first preparation attempt accessed the generated cutoff before fixture initialization. Checking the producer stamp directly fixed the fixture. The successful preparation compiled 102 rulesets and charged 192,782 bytes. Each SQL arm pays even the prior fixture setup, the verified order exchange and the current full capture. The synthetic cut starts before these operations. Additional database setup is reported separately. Independent logins, worker boundaries, payload and publication checks remain in force. Counters travel outside the domain receipts. A failed comparison retains the process counts and available progress in the private output directory. Keep logs private.

Control uses isolated application pairs, then a resident session, then a resident session with direct template reuse. Configured search remains at 400 moves and 20 repairs. Compare exact decision evidence and independent checks before considering speed. Any deadline stop, integrity mismatch, uncovered path or missing display leaves the comparison unverified. For rollback omit both experiment contexts and use isolated processes. No live loader or operational selection uses this code.

The [separate memory probe](memory-45e0c5c.json) from clean `45e0c5c` traced a peak 1,062,924 bytes during graph instantiation, with 979,844 bytes live on return. The 102 entries retained 65,653 bytes with shared scalars counted once. Their conservative charge was 192,813 bytes, including the longer matched scope key. The retained limit is 16,777,216 bytes. Even charging this again on top of the graph peak stayed below the payload ceiling. Separate process RSS reached 747 MiB. These figures are for the small fixture. They exclude other workers and cannot establish a fleet-scale memory bound.
## Six SQL trials on December 20

Clean `45e0c5c` ran the command above with 4,096 MiB for the disposable SQL Server 2022 instance. [Installation](installation.json) verified 15 DDL files, 14 programmability files, the seed and 14 SQL test scripts from separate restores. The service exited after the study. [All six raw receipts](sql/) use the same current feed hashes, input profile and snapshot content. The order below includes the reverse sequence. Times in seconds include the previous-cut preparation in each arm, publication checks and signed-in Chromium. The earlier of first pull and cutoff was the cutoff every time. Database setup outside the timed cut took 3.7–5.5 seconds.

| Run | App worker | Acquisition and admission | Accepted and dashboard ready | Lead usable | Manager usable | Scheduler peak MiB | Executable / forecast moves |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Isolated | 194.470 | 328.741 | 378.523 | 550.120 | 433 | 5 / 5 |
| 2 | Resident | 200.571 | 329.510 | 360.169 | 516.525 | 437 | 5 / 4 |
| 3 | Resident with templates | 188.394 | 358.350 | 397.270 | 585.817 | 440 | 7 / 4 |
| 4 | Resident with templates | 206.660 | 337.471 | 367.507 | 529.626 | 428 | 5 / 4 |
| 5 | Resident | 198.436 | 343.861 | 380.862 | 529.090 | 424 | 5 / 3 |
| 6 | Isolated | 165.453 | 301.380 | 343.773 | 517.499 | 424 | 6 / 3 |

The two displays each landed within 900 seconds and acceptance within 1,200 seconds on this **2,897-job** cut. All six retain `ACQUISITION_CLOCK_MISMATCH`. The display timeline uses the synthetic October cutoff and elapsed monotonic time. SQL step timestamps use the server's UTC clock. Pipeline overhead across those clocks remains unknown. The [summary](summary.json) also records browser navigation separately, worker memory by role and raw and verified receipt hashes. These measurements do not qualify the 135,000-job targets.

Reconstruction, graph building, policy setup and snapshot inflation each fell from three calls to one. Each run made five scoped journal reads and authenticated 230 capture entries (46 datasets per read). Both template runs hit all 102 entries, charged 192,813 bytes and had no fallback or eviction. No source check was removed.

Every plan had all candidate, serialized, detached and committed readback checks with zero violations and zero required skips. Each validation counted all 2,897 jobs and all 50 lines. No previous accepted assignment existed to protect here. The lead saw 36 checked actions with 14 dispatchable and 22 blocked. Six QA holds, 20 incomplete predecessors and four insufficient-time findings overlap. All 2,207 scheduled jobs and 690 blocked jobs remain in the executable result. All 2,897 forecast dispositions remain conditional. Management received 50 rows.

**Keep isolated pairs.** All 12 searches stopped at the deadline. The executable decision digest was constant. The last two forecast digests differed from the first four. The six action and goal receipts each have distinct hashes. Equal counts alone cannot establish identical rendered facts. Two observations per arm, variable work and the shared host preclude speed, replay or economic parity claims.

To replay the [offline receipt checks](audit.py) and 13 damage cases without SQL, run

```sh
python -m evidence.30.resident_cut.audit | cmp - evidence/30/resident_cut/summary.json
python -m pytest -q --tb=short evidence/30/resident_cut
```

The audit reproduced the six original verification hashes. All 21 tests passed.
