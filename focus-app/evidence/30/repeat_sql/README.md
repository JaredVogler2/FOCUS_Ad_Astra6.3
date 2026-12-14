# Two pre-shift runs from the same 50-aircraft cut

**The forecast assigned all 11,588 released jobs.** The executable plan assigned 8,385. It held 1,702 for material and 1,501 for predecessors. All 50 aircraft have conditional finishes. Forty executable finishes remain unknown. A dispatch decision still requires fresh clearance.

[Cold receipt](receipt-0.json) · [Recovery receipt](receipt-1.json) · [Compared results](summary.json) · [Driver](compare.py) · [Independent checks](audit.py) · [Earlier single run](../denser_sql/README.md)

## Readiness at shift start

| Cumulative seconds from cut | Fresh server | Repeat with recovery |
| --- | ---: | ---: |
| Source worker returned | 115.141 | 86.769 |
| Executable scheduling and validation returned | 214.436 | 158.177 |
| Executable staged and read back | 284.244 | 215.744 |
| Executable signing worker returned | 305.814 | 244.808 |
| **Lead saw assignments** | **343.620** | **274.821** |
| Forecast scheduling and validation returned | 448.257 | 353.070 |
| Forecast staged and read back | 524.785 | 412.125 |
| Both read models, retention and audit complete | 557.499 | 445.254 |
| **Manager saw both plans** | **562.861** | **450.575** |
| Browser shutdown and any additional replay complete | 563.091 | 460.738 |

The manager had 10 min 37 s and 12 min 29 s respectively before shift start. The second cycle included a 10.391 s interrupted signer. After the display, the additional same-key replay took 9.917 s. All 16 independent validation receipts have distinct identities, and both runs made identical scheduling decisions. The pre-shift cycle need run only once. The repeat checks reproducibility and recovery.

Combined scheduling worker time was 116.521 s and 72.884 s, about 21% and 16% of elapsed time to the manager. Staging and readback together took 146.326 s and 116.617 s. Peak individual worker RSS was 1,345 MiB for source, 907 / 911 MiB for the app scheduler, 1,258 MiB for staging and 65 MiB for web. These are sampled process peaks, excluding SQL Server and Chromium. They cannot be added to obtain simultaneous memory use.

Each run used 22,271 executable and 30,800 forecast Rust start searches. Both first passes in each run flagged `FIRST_PASS_OVER_BUDGET`. They took 32.330 and 33.782 s on the fresh run, and 16.413 and 23.689 s on repeat. The internal first-pass target is 15 s of the 30 s demonstration search budget. The cold passes also exceeded the whole search allowance. These internal warnings did not cause a pre-shift step or display deadline miss. The optional improvement move limit was zero in all four cases.

The cut was 09:40 UTC, 20 minutes before the modeled shift, and slightly earlier than the first source query. Each clock ran continuously to the authorized Chromium view. The manager view follows the lead board, forecast, read models, retention and application audit. The repeat also interrupts signing after durable executable acceptance, checks that the head has not advanced, resumes from the read model and replays every pipeline step after display. It requires identical audited results and one finalized version per purpose. Replay is additional test time. It is independent of the comparison queries below.

The first run used a new disposable SQL Server 2022 instance. The repeat used the same database, fixture and rates under a new scope. Both queried the source. Neither copied the previous plan. These are two independent initial publications of the same cut. They do not simulate a new shift inheriting commitments. The [multi-shift study](../staggered/README.md) exercises changing work separately. Provisioning, schema checks, restore and 3.272 s of fixture and role setup preceded the clocks. SQL and OS caches were left alone. Earlier concurrent studies on the shared host affected the resources available for the first run. The SQL server used its own calendar date for leases. Each receipt preserves ACQUISITION_CLOCK_MISMATCH. Elapsed time uses the benchmark monotonic clock.

## What each run checked

* The restricted source queried all 50 lines. It admitted 10,752 baseline jobs and 836 repairs without a duplicate. Of the 11,588 jobs, 8,064 awaited their position load. The work includes 43,229 same-line dependency edges, 25,347 phases and 1,646 shortages with eTRAC estimates. The distribution concentrates new repairs at CS722 in position 2 and later. Lead time is 30 calendar days. The simulation uses four working days per position, four positions and a 90-day forecast horizon.
* The source used the fixture [overlap trial](../seal_sql/README.md) for readiness writes. The planner used native placement acceleration, verified input reuse, no neighborhood moves and no external solver. Each purpose runs a feasible pass and economic redispatch. Both retain the same hard constraints. The [file comparison](../feasible_next/README.md) measured how much fleet exposure changes in the second pass. There is no proof of global optimality.
* The validator examined both plans as candidates, serialized bytes, detached artifacts and staged readbacks. Checks cover the same jobs, assignments, duty records and dependency inventory as the separate [file run](../collection_next/denser.json). The eight checks per run returned zero violations and zero required skips. Commitment checks were vacuous on this cut. Identity, number of attempts, chronological order, acceptance, signed publication, replay and allowed views were checked separately.
* The lead saw 44 checked actions for eight named people, evenly divided between dispatchable and blocked. The manager saw both plans and all 50 aircraft. Signed history preserved 93 goals containing 3,185 units against which later shift evidence can be reconciled. This count spans the published goal horizon. The work is synthetic and does not include a floor evaluation.

## SQL checks after display

The reader checked the head history and scope, source run, accepted snapshot and both plan IDs. It compared assignment crew sizes with member counts, then grouped job dispositions by line and joined them to outcomes and source economics. This additional read runs after each timed sample. No personal IDs are exported.

| Published result | Executable | Forecast |
| --- | ---: | ---: |
| Assignments | 10,763 | 14,770 |
| Named crew entries, including repeat assignments | 14,200 | 19,249 |
| Distinct named synthetic workers | 814 | 824 |
| Virtual crew entries | 0 | 0 |
| Lines with assignments | 50 | 50 |
| Known or conditional finishes | 10 | 50 |
| Late lines among those priced | 0 | 28 |

The [offline audit](audit.py) reconstructs station loads and counts independently. For each known or conditional finish, the latest released completion must match the aircraft finish. The audit regenerates customer, operator, minor model and exact rates from the source tables. Ten lines use the same-model average. The final position's fourth working date is the synthetic CS744 unload date. The two complete local calendar days following it are free. Pricing starts at local midnight on the next day, converted to UTC before counting minutes. A rate is multiplied by late minutes and divided by 1,440 with exact fractions. Display figures are rounded only at the end.

The forecast has 142,112 late minutes and **$6,774,996.32** of conditional penalties across 50 aircraft. The exact total agrees with the earlier file run. The executable subset has zero late minutes on ten priced finishes. Its fleet total is unknown. No figure estimates a team's realized savings.

**Volume limit.** The 20,800 potential jobs are a deliberately smaller profile. The released cut is 5.66% of the [204,675-job CS722 workload](../storage_sql/CAPACITY.md). That larger input took 1,140.253 s in source processing alone on an extended lease. The full-density end-to-end target remains open.

## Reproduce

Run in the locked Python 3.12 application environment with the protocol 3 wheel, local Docker and Chromium. Choose an unused directory. The script creates a restricted disposable SQL replica and removes it after the two runs. The archived receipts include timings and generated publication identities, so fresh files will differ.

```sh
bash evidence/30/repeat_sql/run.sh /tmp/focus-fleet-pair
python -m evidence.30.repeat_sql.audit
python -m pytest -q evidence/30/repeat_sql
```
