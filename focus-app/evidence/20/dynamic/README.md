# A staggered fleet at one pre-shift cut

**A single 50-aircraft source now contains 375,000 tasks, including 202,471 still open.** We separately acquired, replayed and scheduled three smaller cuts through the normal application path. The full source has an identified size blocker before a single production-density V1 snapshot can be accepted. No full-density fleet schedule, publication, live pipeline or display is claimed here.

## Evidence by experiment

| Synthetic run | Inventory | Historically complete | Scheduled | Blocked | Deferred | Known deliveries | Wall seconds¹ | Peak KiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [50 aircraft × 100](fleet.json) | 5,000 | 2,354 | 2,644 | 2 | 0 | 48 | 86.129 | 386,076 |
| [50 aircraft × 100, membership changed](rotated.json) | 5,000 | 2,404 | 2,594 | 2 | 0 | 48 | 81.307 | 384,340 |
| [4 aircraft × 7,500](dense.json) | 30,000 | 15,013 | 7,242 | 2 | 7,743 | 1 | 493.064 | 1,966,348 |
| [50 aircraft × 7,500, source only](source-only.json) | 375,000 | 172,529 | — | — | — | — | 26.982² | 55,676 |

¹ Sum of elapsed stage counters rounded down to milliseconds. Covers one fixture acquisition through extra post-solve checks. Excludes source generation, interpreter and policy setup, final result writing, store removal, SQL, staging, publication, dashboard and shift-start readiness. The timers use real monotonic time. The fixture cutoff clock is fixed for source consistency. Each run used a separate temporary store, one CPU core at nice +15, a shared host and a 2.8-billion-byte address-space cap. Host contention varied. The second row changes membership at the same timestamp in a fresh store. It cannot establish identical-input repeat latency or recovery.

² Source generation and file hashing only. The [separate source audit](source-audit.json) took 22.518 seconds wall and 21.933 CPU with peak 46,460 KiB. Both source-only processes had a 185,000,000-byte address-space cap. All peak values are process high-water marks.

### Measured path

| Wall seconds | 50 × 100 | Changed 50 × 100 | 4 × 7,500 |
| --- | ---: | ---: | ---: |
| Fixture generation, excluded from ¹ | 0.420 | 0.907 | 7.614 |
| Acquisition, admission, snapshot and projection persistence, verification and promotion | 48.826 | 44.448 | 306.116 |
| Authorized snapshot replay from the sealed journal with input files removed | 11.363 | 14.425 | 59.763 |
| Executable context, solve, PATH and FINAL | 23.709 | 19.711 | 114.234 |
| Repeated independent FINAL and decision digest check | 1.898 | 2.393 | 11.215 |
| Additional source, inventory and release checks | 0.333 | 0.330 | 1.736 |

[The trial](trial.py) requires successful capture and promotion of one 46-dataset run, including the derived input, per scenario. It calls the ordinary scoped replay before building one executable context. All aircraft compete for the same workers. Python runs neutral and economic dispatch, with local moves, boost repairs and the optional solver disabled. There is no optimality claim. All three runs retained the **FIRST_PASS_OVER_BUDGET** warning against the configured share of 30 seconds. Dense first pass alone took 100.688 seconds. The 30,000-job acquisition also exceeded the 240-second acquisition budget. A reduced run finishing here within 900 seconds does not establish the end-to-end target.

Each executable run recorded two validated passes, no validator rejections, zero FINAL violations and zero required skips. Fourteen required groups were checked. E_COMMITMENT was vacuous because no prior plan existed in these first-cut experiments. A fresh validator call had to reproduce the FINAL receipt exactly. [Further checks](checks.py) reconcile inventory, start floors, every rework link, team/shift activation, exact source completion times, dated windows, remaining durations, releases, and delivery arithmetic. All three cuts preserved a shop hold and an ETA without a confirmed parts receipt as blockers. One additional line has a confirmed receipt in the initial fleet. A late release on line 1304 preserves 425 minutes of lateness in both reduced runs. Any line with unresolved work has unknown delivery time and cost. Known costs use exact rational cents per minute after two full local days following CS744 unload. These are synthetic planning estimates.

The [receipt comparison](verify.py) checks the changed census independently. The source drops 1301, introduces 1351 and preserves the 49 retained lines' recorded ages, positions and status counts. It also verifies the archived timing sums, status totals, unknown handling, grace arithmetic, rate proration, activation limits and dependency examples. Rerun the trials to reproduce full computations. The receipt comparison cannot independently validate raw candidates after the temporary stores have been removed.

## Production-density inputs

The [source generator](source.py) keeps 4,500 common baseline tasks and 3,000 line-specific repairs per aircraft. At each position the nominal package is 1,125 baseline and 750 rework tasks. The compact scenario uses 60 and 40 per aircraft. Station 700 is followed by synthetic 9901, 9902, 9903. Station 744 is a separately supplied rollout date. Positions target four source working days apiece. Calendar dates run from September 28 through November 20, 2026, retaining the fixture's weekend exceptions and daylight-saving transition. WIP age ranges from zero to 15 completed working days as of October 26 at 05:40 America/New_York. There are 13, 13, 12 and 12 aircraft in positions zero through three at the full cut.

Application admission discovers membership from these source facts. The experiment cycles models 10, 9, 8 across sampled public customers. All master records and closed repairs remain in inventory. The raw template parameter `open_rework_percent=100` is a generation seed before historical status assignment. Baseline status follows a topologically ordered daily prefix. Historical timestamps enforce predecessor completion before successor start. Repairs of completed or started parents have earlier completion times. In-progress work at eligible frontiers supplies 15 performed minutes and a positive measured remainder. Master, buyoff, rework feed and progress evidence agree. Historical timestamps model ordering only. There is no reconstruction of earlier crews or proof that the shared future roster could have executed this history.

Unlike the earlier PROD-B overload case, synthetic repairs belong to the parent team. Synthetic NC episodes cover each team and model using the same demo distribution and distinct keys. This is an experimental ownership assumption. The roster remains eight effective-dated people on each of four mechanic teams per shift and four QA inspectors. The configured activation rule allows six per mechanic team and three inspectors. Attendance is unavailable at this pre-shift cut. No second labor-loss deduction, overtime capacity or per-aircraft workforce multiplier is applied. The `--mechanics` option permits sensitivity experiments without changing application defaults.

At four full-density aircraft the demand of open production phases totals 1,028,146 mechanic minutes including blocked work. The generous shared regular capacity ceiling through the last eligible shift is 629,400 minutes, based on clipped availability and individual shift limits with each activation cap applied once. It ignores travel, qualification overlap and fragmentation. Every production team exceeds its own ceiling. Of 90 scheduled named fixture workers, 80 serve multiple aircraft. In the first reduced 50-aircraft run all 95 scheduled workers serve multiple aircraft and one serves 38. The application retains historical IP_HOLD_UNKNOWN_LOCATION gaps for completed inspection work where open-job duration estimates are unavailable. Those records remain completed anchors. Their counts are 3 in the four-line cut and 34 and 35 respectively in the 50-line cuts.

### Dependencies and release

The reduced 50-aircraft run checks 8,982 job edges and 11,783 phase edges. The four-line dense run checks 67,581 job edges and 82,580 phase edges. Endpoints stay on the same line. Each required template predecessor is present on that line. The audit compares anchored completion to the exact disposition release minute, verifies every assigned successor's start against its own predecessor releases and checks historical starts. In the reduced fleet 1,341 edges illustrate a completed predecessor followed by an assigned successor while another aircraft has yet to release the identical predecessor SOI. These are edge counts, not unique jobs.

For example, line 1301 finished B-10-00007 on October 24 at 07:30 local. Its successor B-10-00013 starts October 28 at 04:19. Line 1313 releases B-10-00007 at 20:45 that day, 986 minutes later. In the dense run line 1304 starts B-10-04179 after its own completed B-10-03655 while 1301's B-10-03655 is deferred.

## Full cut and the V1 size blocker

[The bounded writer](stream.py) emits a common PNET once per model and all associated task feeds in source order one aircraft at a time. It writes the shared roster, calendars, rates and authority rows once. It produces 45 ordinary fixture JSON files totaling 574,127,340 bytes, with the largest file 174,155,781 bytes. The aggregate input size is **not** the application's snapshot-size check. A [rotated 50 × 100 parity run](stream-parity.json) compared all 45 files byte for byte with the materialized generator before source files were removed.

[The source audit](source_audit.py) checks every file size and SHA-256. It separately reads ten relevant synthetic feeds in bounded groups with a parser specific to the fixture grammar. It verifies 225,000 baseline records, 150,000 unique line-specific repairs, 750,000 requirement rows and exact progress evidence. Of 202,471 open records, 202,432 are available, 38 in work and one on hold. Availability here is the recorded shop status before any planning restrictions. Each model has 65 roots and 64 sinks. All other applicable predecessor and successor counts are two through five. The 46,227 distinct model edges instantiate 770,451 line-local finish-to-start relationships at source level. Of these 20,779 lead from completed to open work. The audit enforces predecessor chronology and same-line repair identities. No application capture, admission, phase graph, candidate or validator is inferred from that source audit.

**V1 cannot carry the unchanged graph for this cut under the current 536,870,912-byte limit.** This is a conditional lower bound. It requires the application to admit every carried SOI and preserve the audited model effectivity, direct hard zero-lag FS rules, all unique pairs, complete anchors and normal evidence under the current V1 encoding. If source reconciliation or another admission step fails first, the size argument does not assert admission succeeded.

1. [Template instantiation](../../../focus/data/graph_template.py) retains a direct edge per carried pair and at least one evidence reference. [Phase materialization](../../../focus/data/graph_rules.py) maps each predecessor finish to its successor start. Distinct job pairs have distinct endpoints even for completed anchors. [V1 graph serialization](../../../focus/data/graph_admission.py) writes each typed phase edge in full.
2. [The size calculation](verify.py) uses the real Edge and EvidenceRef records with fixed-width valid IDs and hashes, zero ordinal, null revision and null source clock and zone. The actual nonempty zone and timestamp are longer. The one-reference SOURCE_PNET record with these minimal fields is 903 canonical bytes.
3. **770,451 × 903 = 695,717,253 bytes**, exceeding the raw cap by 158,846,341 bytes before array commas, job edges, repairs, phases, roster, source lineage or any other section. The [builder](../../../focus/data/snapshot_builder.py) and [snapshot repository](../../../focus/data/snapshot_store.py) enforce the limit before storage compression. No limit was increased.

A bounded versioned representation must retain evidence references, source ordinals, line identity, commitments and exact digest verification across the writer, replay, staging and validator. It must support one global scheduling ledger. The [prior compact encoding experiment](../scale/README.md) measured distinct per-line cuts. A single joined admission and end-to-end timing remain open.

## Reproduction

From `focus-app` with the Linux project Python 3.12 environment and assertions enabled, verify the archived counters and size floor without regenerating inputs.

```sh
.venv/bin/python -B -m evidence.20.dynamic.verify
```

For a fresh isolated run, write results outside the archive. Keep the source directory for subsequent input tests if needed.

```sh
set -eu
work=$(mktemp -d)
py=.venv/bin/python
"$py" -B -m evidence.20.dynamic.stream --lines 50 --rotate 1 --compare > "$work/parity.json"
"$py" -B -m evidence.20.dynamic.stream --lines 50 --density dense --keep "$work/fixtures/inputs/dynamic" > "$work/source-only.json"
"$py" -B -m evidence.20.dynamic.source_audit "$work/fixtures/inputs/dynamic" --receipt "$work/source-only.json" > "$work/source-audit.json"
"$py" -B -m evidence.20.dynamic.trial --lines 50 > "$work/fleet.json"
"$py" -B -m evidence.20.dynamic.trial --lines 50 --rotate 1 > "$work/rotated.json"
"$py" -B -m evidence.20.dynamic.trial --lines 4 --density dense > "$work/dense.json"
```

The trial's 30,000-job V1 test guard limits this harness on the shared host. Source generation separately supports the full density. Reruns may differ in timings, high-water marks and timing-dependent receipt identities. No credentials, production data or external services are required.
