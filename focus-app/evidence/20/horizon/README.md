# Calendar and staffing pressure at production inventory density

This synthetic experiment isolates the source calendar and the roster needed to model a delivery horizon. **No scheduler, publication, validation pass, SQL, or live sources ran here.** It exercises the ordinary fixture source capture, immutable journal readback, 46 datasets, admission, workforce pools, job reconciliation, graph and phase construction, calendar logic and price lookup. The source scenario deliberately stresses a shared roster.

## Reproduce

From the application directory on Linux with the project virtual environment installed, run in order

```sh
.venv/bin/python -m evidence.20.horizon.trial
.venv/bin/python -m evidence.20.horizon.report
```

The first command writes six `line-*.json` files. The second reads those results and writes `report.json`. Both processes use one core, a 950,000,000-byte address-space limit, nice priority at least 15, and disposable fixture stores. Each input variant has a distinct key. The harness reads all sources before releasing its isolated store. Compare semantic values across runs, allowing for clocks, memory usage and run-specific identities. Read [the evidence generator](trial.py) and [capacity checks](report.py) for the exact calculations.

## Two distinct measurements

1. **Calendar and resource coverage** uses two admissions of the same 50 aircraft, with 16 jobs per line to include all positions and representative hold, part and inspection cases. Each aircraft has four working days per position. Stations 9901, 9902 and 9903 are synthetic identifiers after 700. Station 744 is the delivery milestone. Only the `cday_op_plan` content hash changes between the two input sets. Both retain identical aircraft economics, target dates, unloads and deadlines. The site timezone is America/New_York. The cut is 05:40 local on October 26, 2026.
2. **Position demand** uses six separate 7,500-job admissions on the longer source calendar. Every line has 4,500 baseline tasks and 3,000 aircraft-specific open rework tasks, 15,008 phases, the scale trial's interwoven graph, three minor models across the sample and 1,125 baseline plus 750 rework tasks per position. Each measured position counts the actual admitted phase elapsed minutes times required headcount. This includes work with outstanding holds or release dependencies. It excludes travel, setup outside phase standards, waiting and fragmentation. Nominal capacity is counted once across the fleet, never multiplied by line count.

Line 1301 has two extra worked weekend days and an intentional late release. Line 1349 has an ETA without receipt. Line 1350 has a hold. Each retains weight one. The other 47 lines use the observed demand for the corresponding ordinary model on lines 1302, 1303 and 1304. These weights project a 375,000-task staffing load. They do not replicate graph or release decisions or constitute a 375,000-job admission. Full-density graphs are local to each sampled line. No aircraft is omitted from the two calendar admissions.

## Why coverage fails

The last original calendar date is Sunday November 15. For lines 1302–1350, the CS744 unload is Friday November 13, with November 14 and 15 as full grace days. The due instant is **November 16 at 00:00 local**. The source lacks Monday's status, so the Sunday-night nonworking-day shift cannot use the next-working-day exception. The last eligible shift on each of these 49 lines ends before its deadline. The resulting `CALENDAR_ENDS_BEFORE_DUE` warning is informational. It does not justify changing the grace rule or moving a station.

The second input supplies November 16–20 as explicit synthetic working dates on all lines, with no added position or altered station window. This resolves all 49 warnings and admits the overnight exception. Shift geometry includes potential overtime, while the roster grants none. Line 1301's earlier November 10 unload keeps its November 13 deadline. Its first-available constraint plus uninterrupted finish-to-start precedence alone already implies at least 1,370 late minutes. That lower bound ignores shift interruptions, crews, parts and holds. A zero lower bound on another line guarantees nothing about actual completion.


## Staffing result

**The three ordinary aircraft alone require 1,544,340 mechanic minutes.** Assigning them every available regular minute in the entire extended fleet roster would still leave a shortfall of 865,500 minutes. This check uses the 22,500 directly admitted jobs on lines 1302–1304 and requires no extrapolation. Staff cannot close this gap by rearranging those jobs.

All six samples have equal synthetic effort, 514,780 mechanic minutes and 225 inspector minutes per aircraft. Together they cover 45,000 census jobs. A hold leaves 755 jobs blocked on line 1350. Line 1349 retains conditional and non-executable predecessor warnings. All pricing uses the synthetic planning term, including same-model estimates for 16 aircraft of the 50. The two calendar admissions differ only in the coverage warning count among the recorded gaps.

| Position | Station | Mechanic minutes per aircraft | Inspector minutes per aircraft | Average active mechanics per aircraft per shift at target |
| --- | --- | ---: | ---: | ---: |
| 0 | 700 | 128,660 | 45 | 26.804 |
| 1 | 9901 | 128,750 | 90 | 26.823 |
| 2 | 9902 | 128,680 | 45 | 26.808 |
| 3 | 9903 | 128,690 | 45 | 26.810 |

The last column divides mechanic minutes by 4,800 minutes, the time a single continuously staffed slot provides over the 12 nominal shifts in four working days. The admitted shifts cap regular duty at 430, 430 and 340 minutes, respectively. This normalization expresses work intensity for one fully open aircraft. It does not prescribe staffing levels, assume a worker covers all three shifts, account for overlapping position dates, or turn target unloads into hard deadlines. In particular, line 1301 has already passed the first of its position-zero workdays at the cut.

The roster has eight people on each of four mechanic teams per shift, plus four inspectors. The admitted 85% activation rule limits distinct active workers to six per mechanic team and three inspectors. The harness applies these caps once with no second utilization or labor-loss adjustment. Attendance is unavailable at the cut. All counted members are scheduled-roster members, with no overtime authorization. For each team and eligible physical shift it clips member regular windows to the calculation interval, applies individual regular caps, then sums the largest allowed number of member budgets. The shift union across aircraft prevents counting a shared person repeatedly. This intentionally generous ceiling ignores travel and competition between duties. Rare-skill ceilings in the JSON use actual holding intervals and overlap the corresponding team ceilings. They cannot be added to those totals.

| Calendar interval from cut | Shared mechanic-minute ceiling | Projected mechanic demand / ceiling |
| --- | ---: | ---: |
| Original, through final eligible shift | 526,680 | 48.870× |
| Supplied, through latest deadline | 527,760 | 48.770× |
| Supplied, through final eligible shift | 678,840 | 37.916× |

The extra source week supplies just 1,080 extra mechanic minutes before the latest deadline via the Sunday exception. The remaining added availability allows late work. Even with those shifts the 50-aircraft projection of 25,739,000 mechanic minutes exceeds the ceiling by 25,060,160. The synthetic source sends all rework to PROD-B. That team alone requires a projected 18,138,250 minutes against 169,710 available, or 106.878×. Projected inspector demand of 11,250 minutes fits an aggregate 84,855-minute ceiling. This cannot establish that an inspector will be present and qualified at the precise release time of each inspection.

## Next experiment

1. Retain both calendar cases as regression inputs. Require source-supplied daily statuses through at least one eligible shift beyond each last due instant. Add enough dated source coverage to include projected spillover and re-run admission if a partial plan exhausts it. Preserve unresolved dates and report incomplete delivery coverage when no more authoritative dates are available. The application must never invent eligibility beyond the source.
2. Keep the fully open workload as an overload test. For an operating scenario, supply a dated line-by-position arrival profile, original and remaining work, verified completed jobs, repair status, actual task ownership, and the named shift roster with effective qualifications. Use known workload and activation budgets to report the required capacity by team and skill before optimization. This experiment changes no staffing defaults. Verify roster-based planning assumptions against measured labor loss before adding any further derate.
3. Use a single shared fleet pool in a future full-density solve. Retain hard holds and conditional parts. Check capacity exceptions, unplaced work, source gaps and price unknowns separately. A successful schedule claim still needs independent validation, publication, dispatch access and cold and repeat end-to-end timings.

The archived six per-line measurement windows sum to 279.34 seconds wall time and 122.51 seconds CPU, with 163.69 MiB process peak resident memory. The separate two-calendar comparison and report used 7.81 seconds wall time and 55.20 MiB peak resident memory. These are local synthetic admission diagnostics, excluding a shared full-density solve, persistence and display. The per-line clocks exclude initial shared fixture setup and final result-file writes. They cannot establish the 15-minute service objective.
