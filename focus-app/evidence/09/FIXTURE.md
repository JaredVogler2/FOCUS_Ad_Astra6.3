# Manufacturing demo duration inputs

Run `python tools/generate_census_fixture.py --check` from `focus-app` to reproduce
the raw bytes in memory and compare them to the 45 checked-in inputs. Running the
same command without `--check` regenerates the inputs. The stage 09 changes affect
`flow_budget`, `master_task_list`, `work_progress`, `duration_episodes` and
`clock_observations`. The six aircraft and 19 orders stay in scope.

## Standards

Reference 14 §§5–6, prompt 09 §6.6 and correction P09-10 define the worked
examples. The table lists every order. The last column identifies additional
scenario choices where the worked examples leave values open. The generator
marks all 18 flow records `SYNTHETIC_DEMO`. These test data provide no authority
for filling gaps in other datasets.

| Line | Order suffix | Flow minutes | Simultaneous crew | Labor minutes | Additional scenario data or resolution |
| ---: | --- | ---: | ---: | ---: | --- |
| 1301 | A1 | 120 | 2 | 240 | |
| 1301 | A2 | 90 | 2 | 180 | |
| 1301 | DONE1 | — | — | — | Verified complete, no flow or estimate |
| 1301 | FGI | 30 | 1 | 30 | Crew chosen for demo |
| 1302 | B1 | 120 | 2 | 240 | |
| 1302 | B2 | 90 | 2 | 180 | |
| 1302 | FGI | 40 | 1 | 40 | Crew chosen for demo |
| 1303 | NC3 | 100 | 2 | 200 | Synthetic flow, scheduled from NC episodes |
| 1303 | PU3 | 100 | 2 | 200 | Synthetic flow, retained demo crew, scheduled from PU episodes |
| 1303 | ROOT3 | 100 | 2 | 200 | |
| 1304 | PRE4 | 60 | 2 | 120 | Crew chosen for demo |
| 1304 | ROOT4 | 100 | 2 | 200 | 40 performed plus 60 remaining |
| 1305 | CHILD5 | 45 | 1 | 45 | Synthetic flow and crew |
| 1305 | NEXT5 | 60 | 2 | 120 | Synthetic flow and crew |
| 1305 | ROOT5 | 90 | 3 | 270 | Two primary and one assist |
| 1306 | MHE6 | 25 | 1 | 25 | Synthetic flow and crew |
| 1306 | PSC6 | 30 | 1 | 30 | Synthetic flow, retained demo crew |
| 1306 | TST6A | 35 | 1 | 35 | Synthetic flow and crew |
| 1306 | TST6B | 30 | 0 | — | Synthetic minutes, deliberately invalid crew |

CHILD5, NEXT5, MHE6 and TST6A gained flow records. Both FGI records and PRE4
gained crew counts. NC3, PU3, PSC6 and TST6B gained critical flow minutes.
The original stage 08 eligibility rehearsal used isolated one-person test slots
for the seven orders without sourced crew. Stage 09 duration resolution uses
the explicit flow data above. TST6B remains the one blocked job, with invalid
crew and unknown certification requirements. The expected census is 17 admitted,
one blocked and one verified complete. Admission alone does not make support
work executable.

The generator supplies total labor as full flow minutes times positive crew and
leaves it null for the zero-crew case. With the fixture policy the scheduled
effort is 104 person-minutes on each of NC3 and PU3 and 120 on ROOT4. The
aggregate actual labor and labor shift inputs remain certified empty.

## Time and evidence

The first synthetic shift starts at 10:00 UTC on 2026-10-26. The planning cut
is 09:40 UTC (05:40 in New York). ROOT4 starts at 05:00 local and its progress
is effective at exactly the cut. DONE1 completes at 05:35 local. The flow rows
are stamped 05:35 local. The fixture file receipts and the existing source
snapshot timestamps retain the 10:00 UTC capture convention. These tests check
visibility of the duration events at the cut. They do not measure ingestion
latency or establish the availability of every upstream snapshot at 09:40.

NC, PU and CI each have 30 unique verified completions, one a day from
2026-09-25 through 2026-10-24 at 15:00, 18:00 and 12:00 UTC respectively,
observed one minute later. Each group uses PROD-B, model 9 and crew 2. Elapsed
times increase from 30 through 59 minutes, person effort is twice elapsed and
cycle is elapsed plus ten minutes. Each group's expected P75 is 51.75 minutes,
rounded up to 52 for scheduling.

The five line 1303 clocks for `UNION-DEMO` form a separate diagnostic episode
outside the 90 comparable completions. Relative to 07:40 UTC on 2026-10-26,
P1 owns CLK-1 [0,60) and CLK-3 [60,90). P2 owns CLK-2 [10,20) and CLK-4
[100,110). CLK-5 [90,100) belongs to P1 and is voided, leaving the ten-minute
gap. All five records are observed at 09:35 UTC. Expected active elapsed,
person effort and cycle are 100, 110 and 110 minutes respectively. P1 and P2
supply team inference evidence only. The roster remains 41 people.
