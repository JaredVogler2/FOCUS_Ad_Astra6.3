# Shift repair across 50 synthetic aircraft

**The inspector absence left all 50 aircraft with a delivery time. The mechanic absence left 42.** Both tests start with the same schedule for 800 jobs, the same 12 completed repairs and the same 105 named workers assigned across three shifts. The only changed input between the two second-shift scenarios is which person reported an absence.

| Executable candidate | Scheduled jobs | Complete | Deferred | Assignments | People on multiple aircraft | Known finishes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Shift 1 full solve | 800 | 0 | 0 | 1,416 | 104 | 50 |
| Shift 2 inspector absent | 788 | 12 | 0 | 1,403 | 104 | 50 |
| Shift 2 mechanic absent | 700 | 12 | 88 | 1,235 | 103 | 42 |

Every run passed all 11 required checks with zero violations and zero required skips. A separate interval scan found no overlapping assignments per worker. Each aircraft received assignments. Every dependency stayed within one aircraft, including 1,275 baseline links and 200 initial rework links. Completing 12 repairs reduced the rework links to 188.

## Inputs and decisions

- On October 26, 2026 the first cut is 05:40 Eastern for the 06:00 shift and the second is 14:10 for the 14:30 shift. Each independently acquires fixture sources, rebuilds from the journal, verifies snapshot bytes and projections, then calls the planner in automatic mode.
- The sample uses 12 baseline jobs and four repairs per aircraft with four working dates at each of four positions. CS700 is provisional and the other three station codes are synthetic. CS744 is a separate delivery milestone. A dated receipt for part 501349 and matching work-order and buyoff release records for 1350/B-9-00010 resolve the sample’s two intentional blockers. Neither the original fixtures nor resource or policy limits change.
- The test adds a 14:30 availability floor to 50 position-zero jobs requiring final inspection. This avoids handing over work with all production done but inspection still open. That scenario needs separate coverage. Without the floor, five jobs in an exploratory cut had started without a final release by the progress observation. The duration rules reject zero production minutes remaining on in-progress work.
- The fixture repository accepts the full solve’s assignment artifact. The second cut references that exact head. The test simulates first-shift work completed as planned only for whole jobs released by 14:05. It supplies actual start and finish fields and matching rework, work-order and buyoff statuses. It verifies that no elapsed assignment is omitted. The planner leaves the prior head unchanged.
- No attendance list is assumed. Within each test team, the assigned worker with the fewest shift-2 segments is selected, breaking ties by identifier. A single 14:05 absence report applies only to October 26 shift 2. Returning for a later shift is allowed. The two cases differ in workload and cannot establish a general comparison of inspector and mechanic risk.

## What changed on shift 2

**Inspector FX-Q2-003** had four assigned inspection segments. One changed crew at the same time and three moved. Across the defended assignments, 231 were kept, three changed crew and four moved. The repair retained all 950 later phase hints. Both cuts had 40 exact operator/model rate matches and ten same-model estimates. Aircraft 1301 was 520 minutes beyond the two full local grace days after planned CS744 unload. Its estimated 787-10 daily rate was 70,874,150/11 cents. The fleet late cost was exactly 460,681,975/198 cents, or **$23,266.77** for display.

**Mechanic FX-A2-001** had ten assigned segments on eight jobs. All eight jobs moved. Their final inspections became unsafe at the previously committed times. For example, work on 1343/B-10-00001 moved by 1,440 minutes and its original inspection now precedes production completion. The decoder records the unsafe commitment and leaves the inspection unplaced. Eight jobs have `FLOOR_AFTER_COMMITTED_START` and 80 dependent jobs have `PREDECESSOR_UNPLACED`. This reveals a recovery limitation. An invalid original slot alone does not establish that all later slots are infeasible. Eight delivery costs remain unknown. The remaining subtotal cannot be compared with the complete fleet cost.

## Measurements and reproduction

| Receipt | Full solve through validation | Fixture prior accepted separately | Repair through validation |
| --- | ---: | ---: | ---: |
| inspector.json | 15.612 s | 0.563 s | 15.915 s |
| repeat.json | 17.046 s | 0.718 s | 14.521 s |
| mechanic.json | 19.127 s | 0.639 s | 13.687 s |

Times include input generation, local acquisition, admission, journal replay, projection verification, context construction and final candidate validation. They exclude the extra reporting checks. The inspector repeat reproduced the source and snapshot IDs, decision digests, accepted head, commitments, schedule summaries and exact costs on both shifts. Variable timing fields change candidate hashes.

From the application directory, run each command in its own process.

```sh
. .venv/bin/activate
python -m evidence.17.fleet.trial --role inspector > /tmp/inspector.json
python -m evidence.17.fleet.trial --role inspector > /tmp/repeat.json
python -m evidence.17.fleet.trial --role mechanic > /tmp/mechanic.json
```

This sample stops at an independently validated second candidate. The fixture acceptance checks only the prior assignment artifact. The optional solver is disabled and there are zero improvement moves. No tool feed was supplied, and 49 calendars end before their due dates. Live acquisition, publication, authorized display and throughput at 6,500–7,500 jobs per aircraft remain outside this test.
