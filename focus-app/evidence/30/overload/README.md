# Shared-crew overload test

The [study](study.py) holds 6,200 open synthetic orders across 50 aircraft, using a single production team and a separate inspection team. Each arm has 800 baseline orders and 5,400 written repairs, all available at the initial cut, with no initial part shortages. Use all configured search limits and automatic intra-day repairs. The reference roster has 30 mechanics per shift. The constrained roster has ten. Both have four inspectors per shift. The question is how unreleased work, deferrals, prior commitments and unknown delivery prices survive three successive cuts under inadequate capacity. This extreme case is excluded from timing baselines, scoring comparisons and estimates of actual factory demand.

The [design check](test_overload_design.py) read 32,500 baseline and 561,600 repair person-minutes. Even assuming full activation, no leave, every day open, every person qualified and the full overtime limit, the smaller crew could provide at most 386,400 person-minutes across the 28-day calendar. Actual eligible time will be lower. The reference ceiling is 1,159,200 person-minutes. That upper bound alone proves no particular order is feasible.

Initially the comparison omitted the person-to-team relation from the expected roster changes. Checking it exposed another problem. Rebuilding a smaller roster changed the generated expiry dates of retained people. The isolated input factory now takes the exact subset of reference certifications and checks all four personnel relations. Only roster, team mapping, scheduled attendance and holdings vary. The remaining 41 source digests agree. Pre-shift admission excludes shift-start attendance. Downstream completion, absence, disruption and rework feedback can differ. The same planner, validator and policy run in both arms.

From a clean `focus-app/` checkout, select a new private directory with `out`. Run the reference first. A failed arm keeps its existing files.

```sh
mkdir "$out" || exit 1
export PYTHONHASHSEED=42
nice -n 8 python -m evidence.30.overload.study "$out" reference || exit 1
nice -n 8 python -m evidence.30.overload.study "$out" overload || exit 1
```

Retain partial failures, cold input digests, both purposes, every commitment outcome and every reason for unresolved jobs. A deadline invalidates repeatability. The study may describe independently validated deferrals even on such a run. Do not use that run as a timing, score or deterministic replay control.

## Observed capacity stress

Clean `6708ede` ran a [reference](reference.json) and a [constrained arm](overload.json) on the same four-vCPU host. Elapsed times were 234.150 s and 211.616 s with worker peaks of 288 MiB and 251 MiB. **Both full solves in each arm stopped at their deadlines.** All eight later plans used repair. Each of the 12 plans passed independent FINAL with all 15 groups accounted for, zero violations and zero required skips. All 600 aircraft observations lacked a finish and retained null minutes and penalties. Neither arm can establish an economy, throughput or performance claim.

| Seats, shift | Census | Verified complete | Executable scheduled | Executable blocked | Executable deferred | Forecast conditional | Forecast blocked | Forecast deferred |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 30, 1 | 6,200 | 0 | 4,192 | 0 | 2,008 | 4,192 | 0 | 2,008 |
| 30, 2 | 6,200 | 32 | 4,077 | 4 | 2,087 | 4,077 | 4 | 2,087 |
| 30, 3 | 6,201 | 65 | 3,979 | 4 | 2,153 | 3,979 | 0 | 2,157 |
| 10, 1 | 6,200 | 0 | 1,329 | 0 | 4,871 | 1,329 | 0 | 4,871 |
| 10, 2 | 6,200 | 14 | 1,308 | 4 | 4,874 | 1,308 | 4 | 4,874 |
| 10, 3 | 6,200 | 33 | 1,278 | 4 | 4,885 | 1,278 | 0 | 4,889 |

At the first constrained cut, 4,221 orders lacked a feasible placement, 647 depended on an unplaced predecessor and three had no eligible shift. Both runs saw one unknown part release and three blocked successors on shift two. On shift three a date became available but receipt was missing. All four remained blocked for execution. The reference history gained one job by the third cut. The [review](review.json) checks the distinct job sets at each cut. All 298 reference and 98 constrained floor results trace to executable assignments.

For both purposes combined, the reference had 24,098 commitment outcomes and the constrained arm had 8,494. Each prior assignment had exactly one outcome in the next plan of its purpose. Among these, 362 and 52 were unsafe. In the reference, 158 prior starts had passed the feasible start boundary and 204 successors had an unplaced predecessor. The constrained counts were 48 and four. No unsafe commitment was carried over as a kept assignment.

From the current branch after reproducing both runs, run `python -m evidence.30.overload.review "$out" > "$out/review.json"` and `python -m pytest -q --tb=short evidence/30/overload`. The [read-only audit](review.py) reopens both databases, checks integrity and hashes before and after, replays the retained checks and reconciles each floor observation and override. The tests bind the committed reports to their validation digests. Deadline-bound replays may produce different results.
