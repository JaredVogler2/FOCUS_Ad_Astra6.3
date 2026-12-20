# FOCUS with Gridiron

[Prepare the Kiro GovCloud handoff](../starter-kit/kiro/05-govcloud-handoff.md) with a blank registry worksheet, proposed mapping owners, private replay steps and the live approval checklist. All workplace checks are pending.

**Normal pre-shift timing** runs from the earlier of first pull or cutoff through the first verified lead board. The target is 900 seconds. [Initial construction, exceptional recovery and the delivery forecast](evidence/30/shift_refresh/README.md) are timed separately. The 20-minute operating window remains a separate check. The full-size normal cycle is unverified.

FOCUS is being built to plan all open aircraft work across shared resources before each shift and compare actual work with the accepted plan. [Progress](docs/execution/PROGRESS.md) and the [stage register](docs/execution/STATUS.json) distinguish tested features from planned ones.

**[Benchmark the released fleet](evidence/30/released_fleet/README.md)** across 50 synthetic aircraft. Start at 135,000 released jobs including rework. Compare 120,000, 150,000 and 200,000 using the same admission and validation rules. The experimental scheduler remains off by default.

[Open the 50-aircraft forecast](https://focus-ad-astra.vercel.app/#fleet) · [Review technical results](#technical-optimization-and-performance) · [View the full evidence](evidence/30/dated/README.md#full-density)

**All 214,697 released jobs received a conditional placement** when each shortage had a synthetic eTRAC date. The executable plan kept 144,554 holds. Both independent final checks passed. The full-volume file trial took 86 minutes 40 seconds including setup. Three initial SQL builds on that cut and [another with 204,675 jobs at CS722](evidence/30/board_next/README.md#full-cs722-deadline) stopped at the observer limit in input preparation. The latter also filled the shared disk. The dashboard uses synthetic summaries, with no live workplace data.

[The signed-in lead and manager screens](evidence/30/board_time/README.md) showed **44 crew assignments in 1.424 s** and **50 aircraft in 3.241 s** from navigation. From the data cut, those screens were verified at 296.420 s and 453.339 s. This synthetic cycle covered 11,588 released jobs, including 1,646 dated shortages. The full-density deadline remains open.

[Gridiron verification](evidence/30/sql_recheck/README.md#gridiron-grading-policy-regression) now checks all nine rating digests against the current grading v2 fixture. The six teams retained their exact scores. The old v1 receipts remain available.

[All 212 Chromium tests](evidence/30/role_matrix/README.md#clean-browser-run) passed on clean `802f0c7`. Across 760 signed-in visits, the same 95 role and view combinations agreed at four widths in iOS and Classic. These synthetic checks include delayed job details and revoked access. The full-fleet display timing targets remain open.

**Dashboard speed after publication.** In [120 signed-in Chromium visits](evidence/30/browser_overlap/README.md) across three approaches, the selected design showed the quarter grade in **0.69 s**, the first 50 jobs in **1.62 s** and page two in **0.15 s** at the median. The slowest of ten first visits took 0.97 s for the grade and 2.04 s for the rows. This was one local SQL Server with 375,000 synthetic outcomes on 50 lines. Production latency and simultaneous distinct users remain unmeasured.

**Incremental data loading.** One full master-order snapshot followed by 9,225 inserts, 500 updates and three removals matched an independent full export of 213,897 orders. [Three local trials](evidence/30/refresh_next/README.md) cut exchange bytes by 94.66%. The opt-in history keeps prior versions. Production feeds still need reliable change and removal evidence.

**Three shifts, one execution grade.** The active [60/40 demonstration](docs/execution/PERFORMANCE_GRADING.md) recognizes verified blockers automatically. A reported problem routes to the appropriate support teams. Managers can see the share of promised jobs touched separately from standard minutes earned. [Compare twelve examples](evidence/30/grade_examples/shift-score.html) by downloading and opening the HTML file.

[Two larger SQL runs](evidence/30/double_sql/README.md) placed **23,176 released jobs across 50 aircraft** in each conditional forecast. The lead saw checked assignments in **6 min 20 s** and **7 min**. The manager saw both plans in **10 min 30 s** and **11 min 29 s**, including signing recovery on the second run. The executable plan kept 8,724 holds. This cut reached 11.3% of full CS722 volume.

[Two 50-aircraft SQL runs](evidence/30/repeat_sql/README.md) reached the manager in **9 min 23 s** from a fresh server and **7 min 31 s** on a repeat with an interrupted signer. Each forecast placed all 11,588 released jobs. The executable plans held 3,203 jobs. The reduced volume is 5.66% of the full CS722 cut. [An earlier single run](evidence/30/denser_sql/README.md) took 7 min 26 s.

[Performance over time](evidence/30/dashboard_sql/README.md) uses the latest authorized shift revisions. The quarter benchmark covers 8,280 team-shifts in SQL Server. No request runs a fleet solve. [Earlier baseline](evidence/30/grade_sql/README.md).

[One formula, different shift plans](docs/execution/PERFORMANCE_GRADING.md). A job can have 431 minutes of slack on one shift and none on the next. Reading the latest priority would mislabel 75 earlier units in two six-shift simulations. The [dashboard](evidence/30/priority_view/README.md) highlights missed MUST work without a recorded reason, even when the team earns an A. The [formula](docs/execution/PERFORMANCE_GRADING.md#how-the-grade-is-calculated) gives **60% to throughput and 40% to plan adherence**, less any sequencing deduction. [Find a job behind the grade](evidence/30/job_pages/README.md).

[A fresh SQL trial](evidence/30/stage_sql/README.md) showed the lead board in **4 min 47 s** and both plans to management in **7 min 23 s**. A dedicated staging worker rechecked the entire SQL input before reusing the decoded snapshot. The 11,588-job forecast matched both previous runs. The full-volume deadline remains open.

[From 364,138 events to one grade](evidence/30/credit_next/README.md) took a median **17.145 s** for 375,000 frozen units, down from 26.730 s. Six synthetic runs agreed on every credit record, the review evidence and the pooled 93.2 demonstration score. This includes resolving corrections and reopenings in memory. It excludes data retrieval and publication. Grading never calls the fleet scheduler.

[One score at fleet scale](evidence/30/points_next/SCALE.md) explains how to evaluate a frozen plan separately from scheduling. At 375,000 synthetic facts, the median full pass took 2.108 s and 3,713 revised facts took 0.171 s. [Explore 145 work choices](evidence/30/points_next/checkpoints.html) or [review how partial credit works](evidence/30/points_next/CHECKPOINTS.md).

[Full 50-aircraft SQL acquisition](evidence/30/storage_sql/CAPACITY.md) committed and checked all 204,675 released jobs in the CS722 scenario. The worker took 1,140.253 s. A separate replay changed no records. The longer lease was limited to this diagnostic. There was no schedule or display in this run.

[Two shifts, one score](evidence/30/points_next/CREDIT.md) explains how to count a forecast delay once and share credit for interdependent jobs. Try the [offline comparison](evidence/30/points_next/period.html). This historical comparison covers two of the three daily shifts.

[Readiness writes during snapshot preparation](evidence/30/parallel_sql/README.md) cut the elapsed time for that pair of operations by 31.5% on one aircraft. Each experimental write rolled back. The normal serial commit passed an ordered check of all 30,732 records.

[The 30-team placement test](evidence/30/solver_next/README.md) reduced median placement CPU by 29.1% on a reduced 50-aircraft cut. [Two consecutive SQL pulls](evidence/30/reuse_sql/README.md) reconciled a new completion and 188 new repairs. Copying unchanged rows was slower overall. [Evidence checks](evidence/30/admit_next/README.md) measured the cost of validating source references.

[Check shift readiness](https://focus-ad-astra.vercel.app/#readiness) for two reduced 50-aircraft [SQL trials](evidence/30/board_next/README.md). With CS722 at position 2, one lead saw the checked team board after 131–150 seconds and a manager saw both plans after 197–217 seconds. The forecast placed all 2,897 jobs. Interrupted publication and replay preserved the frozen shift goals. This profile contains about 1.4% of the orders in the full-density CS722 cut.

[Staggered job release](evidence/30/staggered/README.md) models jobs appearing ahead of each aircraft’s station load. The source determines what exists at the cut. The [GitLab guide](docs/execution/GITLAB_DATA_PIPELINE.md#released-jobs-at-each-pre-shift-cut) describes how to handle early, late and new work. Aircraft Detail shows released jobs by station at the accepted plan cutoff. A future load limits the earliest start. The first 50-aircraft synthetic cut includes 214,697 jobs, with 141,750 awaiting station load. New work can change projected finish dates and delivery costs.

[Six shifts across 50 aircraft](evidence/30/staggered/README.md#six-shifts-with-new-work) passed 12 independent validations and reconciled 536 frozen work units at reduced volume. In the earlier five-missing-date study the [released cut](evidence/30/staggered/50/replay.json) needed 32 minutes 13 seconds before scheduling and reached [executable validation](evidence/30/staggered/50/executable.json) after 43 minutes 30 seconds. The [complete released-work trial](evidence/30/staggered/README.md#both-plans-validated-on-50-aircraft) validated both plans in 75 minutes 51 seconds including fixture setup. The separate [375,000-job stress test](evidence/30/production/50/executable.json) reached executable validation after 74 minutes 19 seconds. The 15-minute objective remains open. [Check the optimization results](#technical-optimization-and-performance) or [review the full trial history](evidence/30/REPORT.md).

[Job dependencies by minor model](docs/execution/GITLAB_DATA_PIPELINE.md#model-level-job-dependencies) covers the approved `FINISH <= START` convention, an optional Python producer, and [how to test pre-shift reuse](evidence/30/pnet_reuse/README.md). The graph is resolved separately on each aircraft. People and other shared resources are scheduled across the fleet.

[Open the dashboard](#open-the-dashboard) for a published synthetic plan and its shift results. The [50-aircraft SQL test](evidence/26/fleet/README.md) checks the elapsed time to real, authorized browser views. The [offline dashboard prototype](docs/execution/dashboard/README.md) shows proposed workflows for additional roles.

Start with the [step-by-step scheduling plan](docs/execution/SCHEDULING_DELIVERY.md) and [synthetic crew assignment test](evidence/04/ASSIGNMENTS.md). For storage and handoff, see the [synthetic development guide](docs/execution/SYNTHETIC_DEVELOPMENT.md) and [measured SQL rehearsal](evidence/04/REHEARSAL.md).

For the optional team game, [open the league, inspect a correction and replay a game](evidence/28/REPORT.md#try-the-league). To reproduce the weekly results, use the [weekly worker guide](evidence/25/REPORT.md). It includes a 12-week run, correction, retained replay and the limits on synthetic participation. The [full-fleet pull](evidence/20/pull/README.md) and [schedule timings](evidence/20/dynamic/README.md) are separate benchmarks.

![FOCUS demo landing page](evidence/03/landing.png)

See [independent validation](evidence/18/REPORT.md) and the [50-aircraft staffing scenarios](evidence/18/fleet/README.md) for the checks before publication. The [plan repair trials](evidence/17/REPORT.md) describe the solver budget. The [6,000-job trial](evidence/16/positions/README.md) and [profiling experiments](evidence/16/profiling/README.md) document what the current synthetic workload can establish.

[Hosted design preview](https://focus-ad-astra.vercel.app/) · [eTRAC forecast](https://focus-ad-astra.vercel.app/#forecast) · [Export and verify the hosted HTML](docs/execution/dashboard/README.md#rebuild-and-check-the-public-copy)

The public preview has simulated roles and synthetic data only. A [separate SQL test](evidence/30/REPORT.md) measures authenticated display after publication.

## Run a complete synthetic pre-shift cycle

After [installation](#install-from-this-directory), run these commands from `focus-app`. The first exercise uses an isolated temporary runtime, separate role processes, a deliberately early signing attempt and an idempotent retry. It checks the executable and forecast publications, frozen evidence, reports and eight observation feeds before any events arrive.

```sh
python -m evidence.20.replay --out /tmp/focus-cycle
python -m evidence.20.fleet.trial > /tmp/focus-fleet.json
python -m evidence.20.fleet.audit
```

The second command builds a separate 50-aircraft case with 16 jobs per aircraft. The audit checks the [archived fleet results](evidence/20/fleet/README.md). To keep a local plan available for inspection, use a new fixture directory and one key for the whole shift.

```sh
export FOCUS_RUNTIME_DIR="$(mktemp -d)"
python -m focus.cli demo-bootstrap --scenario manufacturing_demo
python -m focus.cli pipeline --key first-shift --role all --max-moves 0 --solver off
python -m focus.cli pipeline --key first-shift --status
python -m focus.cli status
```

The `all` driver is local to synthetic file storage. It runs children with a restricted set of settings and no SQL or signing credentials. The short example disables neighborhood search. Omit the two tuning flags for the demonstration policy. Reported costs are forecasts. Verify the actual job again immediately before dispatch.

See the [pipeline report](evidence/20/REPORT.md) for the clocks and failure cases and [operations guide](ops/schedules.md) for GitLab, individual roles and recovery. Live schedules are disabled. The fixture clock is fixed in the CLI. Use the recorded process measurements to assess run time.

## Replay six synthetic shifts

From the application directory with the verification environment activated, create a fresh study. The reduced example keeps the experiment separate from the operational journal. Its [six-shift receipt](evidence/30/simulation/trial.json) covers twelve plans and 42 team evaluations.

```sh
export FOCUS_MODE=fixture
export FOCUS_RUNTIME_DIR="$(mktemp -d)"
export FOCUS_SIM_DB="$FOCUS_RUNTIME_DIR/reduced.db"
python -m focus.sim.runner --aircraft 3 --team-count 6 --days 2 --db "$FOCUS_SIM_DB" --seed 3 --baseline-tasks 16 --rework-tasks 8 --horizon-days 38 --max-moves 0 --max-repairs 0
python -m focus.cli serve --bind 127.0.0.1 --port 5055
```

Sign in as the demo manager and open [Floor simulation](http://127.0.0.1:5055/simulation#performance). Choose a shift, then select a team to inspect planned work and actual results, or open its excusals. The [desktop](evidence/30/simulation/team-performance.png) and [mobile](evidence/30/simulation/team-performance-mobile.png) views distinguish a zero score from a neutral evaluation. All eleven simulation operations require building-wide team access. The application reads the SQLite study in read-only mode. To repeat, use a new directory. The [scoring lab](evidence/30/scoring_lab/README.md) explains the calibration checks.

### Try CS722 at position 2

Run [six shifts with changing work](evidence/30/horizon/SHIFTS.md#reproduce) using `--release-lead-days 30 --cs722 --rework-weights 1 1 4 4 --complete-etrac`. The four weights give an illustrative 10%, 10%, 40%, 40% repair split. Baseline shares stay independent. Omit the weights to retain the baseline distribution. Omit `--cs722` to reproduce older station codes. The date option supplies initial estimates. Newly discovered shortages can still lack a date.

[Explore the results](https://focus-ad-astra.vercel.app/#risk). The [order census and five disruption tests](evidence/30/horizon/CS722.md) and [rolling horizon comparison](evidence/30/horizon/README.md) have different workloads. The simulator includes only released work at each cut.

## Compare a shift with the plan crews received

[Open the fleet points lab](https://focus-ad-astra.vercel.app/#choice). Compare 40 combinations under a shared QA calendar for 50 aircraft. The [single-score experiment](evidence/30/points_next/DECISION.md) uses exact fleet costs, then execution within each cost range. It attributes a share of the result to each completed job. Reproduce the offline comparison with `python -m evidence.30.points_next.decision`. For incomplete comparisons or when a better plan exists, hold the result for review. These research calculations run outside scheduling, signing and official evaluation.

Historical v1 preview. [Open the team points lab](https://focus-ad-astra.vercel.app/#points) to compare nine synthetic shifts. Output and adherence receive 80 and 20 points respectively before sequence charges. The [example of lower credit for replacing critical work](docs/execution/dashboard/README.md#compare-team-points) is an unapproved alternative. The dashboard does not recalculate stored scores.

For the historical v1 replay, run `FOCUS_GRADING_POLICY_ID=grading-demo-v1 python -m evidence.22.replay --out /tmp/focus-evaluations.json` for a [signed shift, late observations and scoped performance comparisons](evidence/22/REPORT.md). The [fleet check](evidence/22/fleet.json) is reproducible with `python -m evidence.22.fleet --out /tmp/focus-fleet-results.json`.

For the historical v1 replay, run `FOCUS_GRADING_POLICY_ID=grading-demo-v1 python -m evidence.21.replay --out /tmp/focus-observations` for the [complete example](evidence/21/REPORT.md). It creates a fresh file runtime and checks three successive observation cuts without running the scheduler again. In the temporary runtime from the pre-shift example above, inspect an individual team with these commands.

```sh
export FOCUS_ROLE=evaluator
scope='SITE=DEMO;PROGRAM=787'
python -m focus.cli collect-observations --scope "$scope" --mode fixture --as-of 2026-10-26T20:00:00Z
python -m focus.cli plan-of-record --scope "$scope" --team PROD-A --shift-id DEMO:2026-10-26:S1
# V2 has no manual review queue.
python -m focus.cli evaluate --scope "$scope" --closed --as-of 2026-10-26T20:00:00Z
python -m focus.cli performance-ledger --scope "$scope" --from 2026-10-26 --to 2026-10-27
FOCUS_ROLE=retention python -m focus.cli performance-details --scope "$scope"
unset FOCUS_ROLE
```

The [dashboard preview](docs/execution/dashboard/README.md) includes **Shift evidence** and **Shift results**. Choose the building director to view both examples. Scores are for demonstration only. The first team started with 550 standard person-minutes. One approved addition raised the workload to 730. Verified work earned 240 and an independent decision excused a separate 240. The original plan stays unchanged.

[Explore a shared mechanic](evidence/30/points_next/crew.html). In [three travel scenarios](evidence/30/points_next/LOAN.md), the score favored lower projected fleet penalties in all 1,783 unequal-cost pairs. The [period study](evidence/30/points_next/PERIOD.md) found that averaging scores could reverse those preferences. The studies leave D-27, assignments and the frozen plan unchanged.

[Compare two teams sharing QA](evidence/30/points_next/JOINT.md). The offline [interactive study](evidence/30/points_next/joint.html) explains job contributions and shows which team comparisons need review. It makes no changes to scoring or dispatch.

## Inspect the synthetic fleet

After installation, run the following command from this directory. It reads the master task list and scope receipt without making a schedule or writing any records.

```sh
python -m focus.cli census --dry-run --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T10:00:00Z
```

Expect six aircraft, 19 jobs and one completed predecessor. [Source and census verification](evidence/05/REPORT.md) explains how to reproduce the SQL and JSON comparison.

## Save and replay a synthetic input cut

Run the same command twice. With the default fixture configuration, the first invocation stores an input snapshot on disk. The second reuses its identity without reading new data.

```sh
FOCUS_ROLE=source python -m focus.cli acquire --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T10:00:00Z --idempotency-key gate-06
```

[Input recovery and rate verification](evidence/06/REPORT.md) lists the current readiness gaps. [Memory and compression measurements](evidence/06/COMPRESSION.md) compare exact string sharing, SQL Server ROW compression and PAGE compression.

## Price every supported aircraft model

[The pricing rule](evidence/14/d36/REPORT.md) uses an approved override, contract or exact airline rate first. For an absent pair, it uses the arithmetic mean of all distinct operator rates in that same 787 minor model. Each operator counts once. The scheduler keeps the exact fraction through the minute-by-minute cost calculation and identifies each estimate in `model_rate_estimates`. A missing finish keeps the actual penalty unknown.

To build the three-model table and review source hashes, see `build_receipt.json` under the output directory. Add `--exact-only` to audit original source coverage.

```sh
python tools/build_economics_rows.py --rates fixtures/economics/airline_economic_proxy.csv --customers fixtures/economics/customer_operator_map.csv --aircraft tests/data/aircraft_with_unpriced.csv --out /tmp/FOCUS-D36 --scenario-key AIRLINE-PROXY-2026-11 --effective-from 2026-11-11T00:00:00Z --owner synthetic
```

## Publish and recover on synthetic data

Run these commands from `focus-app` on Linux after installing dependencies. Each replay uses a new temporary fixture directory. The first command invokes separate application, stager and signer processes, verifies both display projections, exercises a dispatch check and replays the original requests. The second interrupts publication at eight different points. The third checks archived fleet evidence and pricing.

```sh
python -m evidence.19.replay cli
python -m evidence.19.replay recovery
python -m evidence.19.fleet.verify
```

See the [fleet trial](evidence/19/fleet/README.md) to generate new 50-aircraft cuts. The [permission and recovery tests](evidence/19/REPORT.md) explain synthetic signing, frozen goals, protection of earlier published plans and current source checks.

## Recheck a schedule independently

Use the application environment in this directory. The first command verifies the saved evidence, then creates an isolated two-shift demo and reruns all 49 altered cases. The second checks the twelve saved 50-aircraft cuts against one another and the earlier decisions.

```sh
python -m evidence.18.replay --out "$(mktemp -d)/trial"
python -m evidence.18.fleet.verify
```

For an existing candidate set `FOCUS_RUNTIME_DIR` to its fixture root and run `FOCUS_ROLE=app python -m focus.cli validate --candidate "$candidate_id" --all-required`. The application reads the scoped candidate, reconstructs the snapshot and checks the incumbent. A failed check or a skipped required check exits with an error. Passing this command does not publish the plan.

## Run the scheduler on synthetic work

The [production-volume trials](evidence/15/volume/REPORT.md) use 4,500 baseline tasks per aircraft and 3,000 line-specific repairs. Baseline definitions are shared within a minor model. Progress, blockers and releases stay with the aircraft. Each of four positions has four working dates. The 50-aircraft network trial checks 375,000 tasks. The single-aircraft test also schedules the work. The [four-position trial](evidence/15/positions/README.md) assigns crews across 50 aircraft using a smaller sample. All fixtures use synthetic station, roster and task details.

```sh
python -m evidence.15.network_trial --aircraft 50 --open-percent 100
python -m evidence.15.volume_trial
python -m focus.simulation.position_trial
```

The [fleet trial](evidence/15/REPORT.md) creates a fresh cut 20 minutes before shift start. The 50-aircraft template has 700 jobs, including deliberate shortages. Each run uses a disposable fixture store. The first command schedules and verifies the executable candidate. The second measures the separate executable and forecast calculations.

```sh
python -m evidence.15.worker_trial
FOCUS_ROLE=app python -m focus.cli benchmark --suite template --sizes 50 --solver off --out /tmp/focus-template
```

For the six-aircraft demo, use the run_id returned by acquisition in the same fixture directory.

```sh
FOCUS_ROLE=app python -m focus.cli schedule --source-run "$run_id" --purpose EXECUTABLE --budget-seconds 30
FOCUS_ROLE=app python -m focus.cli schedule --source-run "$run_id" --purpose FORECAST --budget-seconds 30
```

## Check roster capacity and qualifications

[Pre-shift planning](evidence/07/REPORT.md) uses real assigned rosters and the configured team activation fraction. An attendance feed may arrive later. Known absences and leave reduce capacity before the cap is applied.

For the [certification demonstration](evidence/08/REPORT.md), use the snapshot_id returned by acquisition. The last command should return exit 1 because the mechanic lacks B and C is revoked.

```sh
export FOCUS_ROLE=source
python -m focus.cli workforce person --snapshot "$snapshot_id" --person DEMO-A1-08
python -m focus.cli eligibility person --snapshot "$snapshot_id" --person DEMO-A1-08
python -m focus.cli eligibility explain --snapshot "$snapshot_id" --person DEMO-A1-08 --job 1305/DEMO-1305-ROOT5 --start 2026-10-29T10:00:00Z --end 2026-10-29T12:00:00Z
```

Run `python -m evidence.10.roster` for [the pre-shift demonstration](evidence/10/REPORT.md). It compares the assigned roster with a separate test of later availability and reports 171 job and shift combinations using the current crew demand. Calendar eligibility and individual candidates do not reserve labor or authorize work.

Use the run_id and snapshot_id from the same acquisition to inspect the [duration calculation](evidence/09/REPORT.md) and roster. For the 05:40 pre-shift example, acquire with `--cutoff 2026-10-26T09:40:00Z` and a fresh idempotency key.

```sh
python -m focus.cli workforce pools --snapshot "$snapshot_id" --date 2026-10-26 --team PROD-A --json
python -m focus.cli duration-stats --source-run "$run_id" --json
python -m focus.cli duration-stats --source-run "$run_id" --episode UNION-DEMO --json
```

## Install from this directory

Use CPython 3.12. On Linux or macOS run

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[verify,dev]" -c requirements.lock
```

On Windows PowerShell run

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[verify,dev]" -c requirements.lock
```

The [SQL transfer check](evidence/04/REPORT.md) exercises a disposable database only. Live Python SQL connections through `pymssql` are disabled until the certificate and hostname verification profile is proven. The default SQL Server driver is `pymssql`. Use `python -m pip install -e ".[producer]" -c requirements.lock` for `teradatasql` on a producer host. Neither installation needs ODBC. The optional ODBC and solver extras have separate prerequisites and remain unverified. Use [.env.example](.env.example) as a reference for process variables. No file is automatically sourced.

## Inspect an assignment decision

Each synthetic SQL test case has a single shift, five fixed starts and one remaining job per aircraft. The local test exercises a cost-based crew decision. It cannot publish a plan or issue a grade. The optional output file must be new.

~~~sh
python -m evidence.04.assignment_trial --case pair
python -m evidence.04.assignment_trial --case fleet --output fleet.json
python -m evidence.04.assignment_trial --case disruption
python -m focus.cli migrate --dry-run --catalog fixture
~~~

The last command previews the installation manifest against an empty test ledger without contacting SQL Server. Use the [test instructions](evidence/04/ASSIGNMENTS.md#reproduce) to compare the assignment cases with disposable SQL Server.

## Open the dashboard

Use a new directory for the demo. This keeps any earlier journal intact and builds the latest display indexes. From this directory, with the [environment installed](#install-from-this-directory), run the following commands.

```sh
export FOCUS_MODE=fixture
export FOCUS_RUNTIME_DIR="$(mktemp -d)"
python -m focus.cli demo-run
FOCUS_ROLE=evaluator python -m focus.cli twin --build
export FOCUS_GRIDIRON_ENABLED=false
python -m focus.cli serve --closed-demo --bind 127.0.0.1 --port 5055
```

The demo publishes an executable plan and forecast, then collects and evaluates the closed shift separately. The optional fixture-only flag `--closed-demo` sets the review clock to 20:00 UTC. Omit it for the original 10:00 UTC clock. The example keeps the six-aircraft review separate from the [optional 12-week league](evidence/28/REPORT.md#try-the-league).

For command processing, use two additional terminals with the same fixture environment and runtime directory. Start `FOCUS_ROLE=app python -m focus.cli worker --role app --loop --closed-demo` and `FOCUS_ROLE=evaluator python -m focus.cli worker --role evaluator --loop --closed-demo`. They process different authorized commands. The evaluator refreshes the [digital twin](evidence/29/REPORT.md). The app handles [staffing scenarios](evidence/29/screenshots/Scenario-desktop.png) and [job explanations](evidence/29/screenshots/Explanation-desktop.png).

Visit [the local app](http://127.0.0.1:5055/) and sign in as the demo manager. Both [iOS](http://127.0.0.1:5055/dashboard) and [Classic](http://127.0.0.1:5055/dashboard/classic) use the same published data. The examples use **October 26, 2026, shift 1**. The closed demo shows the later evidence against the same frozen shift goal.

* In **Team Lead**, select PROD-A. Follow an assigned name to see duty and travel time. A planned assignment still needs a current worker dispatch decision. Queued commands require a worker. The six-aircraft fixture can hold work for uncertain source freshness.
* In **Management**, inspect completion, priced exposure, and aircraft with an unknown finish. The pre-shift run uses two separate accepted plans. Only the executable plan can support dispatch.
* In **Shift Performance**, select PROD-A to see the frozen goal, amendments, verified minutes, relief, misses and a demonstration score of 49.0. In **Performance Over Time**, choose the business unit and the week of October 26. The official result is withheld because one team has incomplete evidence. The two scored teams have a pooled partial score of 40.0.
* Repeat with a team lead for a narrower scope. Managers can view both costs and their calculation basis. Scoped leads can see priority and assigned work. Sign in as a mechanic for your own assignments, or use IE to propose a standards review. See the [24-view browser report](evidence/27/REPORT.md) for details and remaining gaps.

The six-aircraft demo is separate from the [50-aircraft SQL rehearsal](evidence/26/fleet/README.md). Repeating `demo-run` in the same marked runtime reuses the shift key. The web process never signs a plan or reruns scheduling. See [verification and screenshots](evidence/26/REPORT.md) and the [long-range prototype](docs/execution/dashboard/README.md).

## Try the fixture checks

```sh
python -m focus.cli status
python -m focus.cli preflight --role web
python -m focus.cli policy verify --policy rebuild-v1
python -m focus.cli policy show --policy grading-demo-v1
python -m focus.cli policy diff --policy gridiron-v1 --against gridiron-v1
python -m evidence.01.check_shift_timing --policy rebuild-v1 --target-minutes 15
```

Each ordinary application command prints one JSON object. The optional `mcp-stdio` transport uses one response per JSON-RPC request. Exit code 0 indicates success, 1 a blocked or failed operation, 2 invalid input or result, and 3 an unavailable operation. `status --init` creates missing execution files and preserves existing history. Fixture preflight warns about the temporary session key. `--probe-sql` is unavailable until persistence is built.

The engineering check returns `unknown` without observation data. For the fields and exit codes run `python -m evidence.01.check_shift_timing --help`. Add `--receipt path.json` to compare one supplied trace, including waits, from the earlier of pull and cut through the first usable display. It checks fleet counts and required validation flags. It cannot verify the truth of a trace or authorize a plan. The current step budgets total 900 seconds to validation and 1,080 to acceptance. The 900-second display objective requires saving at least 180 seconds plus waits and display latency.

## Verify locally

```sh
python -m ruff check .
python tools/check_imports.py
python tools/schema_tool.py generate --check --strict
python tools/economics_seed.py --check
python -m pytest -q tests
```

Generate synthetic storage rows without any database or credentials. This prints only the manifest and measurements.

```sh
python -m evidence.04.rehearse --aircraft 1
```

For a fresh SQL Server 2022 Developer container, see the [Linux prerequisites](docs/execution/SYNTHETIC_DEVELOPMENT.md#what-works-today) before running `bash tools/rehearse_sql.sh 1`. For the larger test, use the memory and storage settings in the guide. Both runs use test data only.

The [GitLab file](.gitlab-ci.yml) runs verification jobs only. An optional `sql_server` job runs the full [disposable rehearsal](evidence/04/PERSISTENCE.md) on a protected SQL test runner. Select `focus-app/.gitlab-ci.yml` as the CI configuration path in a parent checkout. The GitHub parent workflow also runs the application SQL scripts, JSON transfers, permission checks and intraday replay in an isolated disposable container. GitLab generates the single-aircraft workload offline, compares it with a checked-in SQL receipt and checks that both Python drivers import without ODBC. Never run the reset script against a shared database.

## Technical optimization and performance

See the [application-wide comparison](../README.md#technical-optimization-and-performance) for elapsed time, CPU, encoded size, peak memory and the checks that protected scheduling and grading decisions. The normal pre-shift target is **900 seconds** from the earlier of first pull or cutoff until an authorized lead can use the verified board. One run starts 20 minutes before each shift. Counting only the scheduler would omit the largest measured costs on the released-work fixture.

### One pre-shift cycle and one performance grade

Run once before each of three shifts. Preserve the accepted plan while collecting changes throughout the day. Reconcile completions, blockers, additions and corrections against the original promise. [The daily test](docs/execution/PERFORMANCE_GRADING.md#a-complete-production-day) combines 32.9, 60.0 and 100.0 into 51.7 by pooling minutes before scoring. Missing required evidence withholds the result.

### Time from publication to a usable screen

1. Read the published, permission-filtered assignments and team-shift results. Keep the planning network, full artifact and evidence bodies off the summary request.
2. Show the grade first and load job detail separately. Only combine a matching revision, grading policy and team-shift count. When a correction changes the revision, invalidate the mixed view. A detail request can be retried independently.
3. Reuse dated reads in a [bounded application cache](focus/web/serializers.py) keyed by viewer, grants, scope, filters, policy and revision. Retained response bytes and keys are capped at 16 MiB per application cache. This cap excludes worker memory and browser use.
4. Measure from navigation through a drawable result. Our proposed p95 targets are under 2 s for useful data and under 1 s for page changes. In the [SQL-backed browser comparison](evidence/30/browser_overlap/README.md), the score took 0.97 s and the next 50 jobs took 0.25 s at p95. Each has ten observations, so p95 is the slowest visit. A [separate API trial](evidence/30/dashboard_sql/README.md) with 8,280 team-shifts still needs work.

**SQL Server and large histories.** [Five paired trials](evidence/30/dashboard_sql/README.md) over 8,280 team-shifts reduced the median uncached quarter-grade request from 5.072 s to 3.354 s. A repeat took 66 ms. In a [375,000-outcome test](evidence/30/dashboard_jobs/README.md), the first 50 job and aircraft groups took 1.469 s, down from 13.309 s. All eight outcome filters now select matching groups in SQL while preserving every attempt and exact totals. [Four filtered requests](evidence/30/filter_sql/README.md) took 0.936–1.852 s, down from 11.768–17.564 s. These measurements exclude browser rendering.

**Signed-in navigation.** A single HTTP request can reuse its own idle connection between transactions. The [controlled comparison](evidence/30/browser_overlap/README.md) cut SQL logins from 210 to 55 over 20 visits. Waiting for the score before requesting jobs gave the fastest median grade. For adjacent 50-row pages, one 100-group query supplies both pages and the browser gets just the selected half. A quarter's first screen used 81,805 decoded API bytes. A direct bookmark to page 7,500 took 1.576 s at the median. The [IE repeat-miss query](focus/data/repeat_pages.py) counts distinct team-shifts over 14 production dates, returning at most 50 job numbers plus a count.

**Simultaneous opens.** Identical in-flight requests in the same application worker can share a result only under the same viewer, grants, scope, filters, policy and revision. A waiting reader checks freshness again. In [20 cold four-session trials](evidence/30/dashboard_speed/BURST.md) the median time until the last response fell from 1.509 s to 0.360 s. These were separate sessions for one synthetic manager. Distinct authorized users still require separate work.

### Source refresh and validation

[Two successive SQL snapshots](evidence/30/write_sql/README.md) passed all 35 table checks with no new writes on replay. A separate reader could still verify the first snapshot during all eight experimental writes to the second. A table lock saved 21.9% across two insert operations on one aircraft. The regular writer remains in use pending multi-writer tests.

[Worker transfers](evidence/30/ledger_fast/README.md) now skip calendar searches for gaps too short even with zero travel. Median placement CPU fell 9.5% on a 6,000-job case, with unchanged crew and tool reservations. [Grouped JSON validation](evidence/30/publication_frame/README.md) reduced isolated parser CPU by 24.2–32.6%. Full-reader results varied, including two slower Python forecast tests. These percentages cover separate operations and cannot be added to estimate end-to-end time.

The [local order history](tools/order_history.md) accepts trusted, contiguous cuts keyed by aircraft line and shop order. It records when each version became active and when it left the current set. Each refresh validates all active bytes locally before commit. The median was **1.164 s** to apply and check changes versus **17.633 s** for reimport. Generating the independent producer check cost **8.007 s** separately. Neither time includes workplace extraction. Reconcile periodically against independent complete data. Recover missing changes or reseed if the source loses its change history.

[SQL bulk-copy trials](evidence/30/bcp_sql/README.md) found unsafe text conversions and no repeatable benefit from guarded copies. The existing writer stays in place. [Assignment decoding](evidence/30/incumbent_decode/README.md) reused the schema per publication and reduced median CPU for the incumbent section by roughly half. Whole-document improvements were smaller.

[In the larger 23,176-job trial](evidence/30/double_sql/README.md), the first cycle spent 140.880 s in scheduling workers and 300.714 s in validation, staging, readback and signing. [Subsequent changes to strict plan reading](evidence/30/plan_decode/README.md) reduced median decode CPU by 24.6–36.9% on two small synthetic plans. The full cycle still needs timing with this version.

[In two 11,588-job runs](evidence/30/repeat_sql/README.md), scheduling workers took 116.521 s and 72.884 s. Staging with readback took 146.326 s and 116.617 s. The lead saw checked actions in 343.620 s and 274.821 s. Both forecasts matched the same independent calculation of $6,774,996.32 across 28 late lines. Ten lines use a same-model mean. [Economic redispatch](evidence/30/feasible_next/README.md) reduced the conditional forecast penalty by $115,937.58 compared with the first feasible pass. No proof of global optimality is required for the execution score.

[Rebooking changed inspections](evidence/30/points_next/REBOOK.md) matched all 145 exact alternatives in a reduced shared-QA study. Fixed slot prices alone reversed 352 comparisons. Keep economic attribution in the lab. [Reusing staging inputs](evidence/30/stager_next/README.md) reduced a second file load to 12.954 ms in a six-aircraft trial. Full SQL and memory effects are unmeasured.

### Recent controlled checks

[Comparing two cuts](evidence/30/edge_next/README.md) showed that all 16,444 matched edges with changes had new evidence only. Rebinding current evidence in an offline experiment reduced raw bytes by 97.16%. [A separate SQL Server test](evidence/30/typed_sql/README.md) kept the array encoding after all 24 typed readbacks matched. The existing SQL writer remains in use.

[Updating corrected unit facts](evidence/30/points_next/SCALE.md) took a median 0.171 s for 3,713 replacements versus 1.887 s to rescan all 375,000 revised dispositions. All 30 team totals matched. [Grouping overlapping qualification windows](evidence/30/placement_next/README.md) saved 9.1% of median placement CPU on the 30-team profile. [Overlapping readiness writes](evidence/30/seal_sql/README.md) passed rollback and restart tests and [one larger SQL cycle](evidence/30/denser_sql/README.md) reached both dashboards in 446.470 s. These measurements have different scopes.

[SQL page compression](evidence/30/storage_sql/README.md) saved 273.45 MiB across 398,272 rows and 77 indexes. Acquisition took 125.0 s with compression and 116.6 s without. Both source processes peaked at 777 MiB. In a [separate insert test](evidence/30/index_next/README.md) a table lock shortened the median by 28.3%. Concurrent reader impact is unknown. Both settings remain experimental.

[Break-aware crew searches](evidence/30/slot_next/README.md) used 32.2% less median forecast placement CPU with a single shared team. At 30 teams the median was nearly unchanged and a full forecast took more CPU. [Tuple encoding](evidence/30/cut_next/README.md) preserved every canonical byte of a 5,794-job input. Elapsed snapshot time increased despite a lower median CPU time.

Two [SQL interruption trials](evidence/30/recovery_next/README.md) recovered 21,376 released jobs and verified 280,140 reporting rows each. Reusing the run ID cut gap JSON by 28.5% relative to the calculated repeated form. [Immediate crew booking](evidence/30/immediate_next/README.md) reduced median forecast placement CPU by 6.9% on two small workloads. [Two reduced 50-aircraft comparisons](evidence/30/collection_next/README.md) measured less CPU with less frequent cyclic collection in isolated workers. The application's collection settings remain unchanged. These timings cannot be combined into a pre-shift result.

### Full-volume results

The [complete-date study](evidence/30/dated/README.md#full-density) combined 189,000 baseline jobs and 25,697 written repairs. The 50 aircraft share crew capacity. Each dependency stays on its aircraft. All 214,697 released jobs received a conditional slot with 2,852 named crew and no virtual assignments. Of 50 priced finishes, 33 were late. Minute-level exposure reached $12,533,252.70. The executable kept 35,427 direct part holds and 109,127 predecessor holds.

| Measured interval in file worker | Seconds |
| --- | ---: |
| Acquisition and verified replay | 1,881.247 |
| Executable including final validation | 871.415 |
| Additional forecast including final validation | 2,404.488 |
| Worker including setup and overhead | 5,199.561 |

The process peaked at 6,154 MiB. Python coordinates the plan and validation. Rust ran 873,809 start searches combined. The archived result covers a first cut with no prior commitments or individual tool feed. No improvement moves were enabled. Both first passes exceeded their budgets.

[Three SQL trials with 214,697 jobs](evidence/30/dated/README.md#sql-deadline-at-full-density) stopped in acquisition at the original 900 s observer limit for initial builds. The [third run](evidence/30/dated/README.md#where-the-third-full-sql-run-stopped) spent 444.324 s before storage, 196.655 s preparing and uploading the snapshot, then 257.932 s writing reporting rows through the last acknowledged batch. Only 375,602 of 956,932 edges had reached that point. No verified snapshot, acceptance or authenticated display followed. The 15-minute end-to-end requirement remains open.

Read the [scale report](docs/execution/SCALE_REPORT.md) for the timing requirements, why a 14- or 21-day limit hides delivery exposure, and where further improvement is needed. Reproduce the [concurrent scheduling study](evidence/30/horizon/PARALLEL.md), [SQL Server transport tests](evidence/30/transport_next/README.md) and [crew selection comparison](evidence/30/crew_next/README.md) separately. Component savings cannot be added to forecast a publication time.

The [CS722 window comparison](evidence/30/horizon/README.md#cs722-and-shorter-windows) tests both limits against each of five disruption scenarios. All 30 plans passed validation. The 14-day forecasts changed between eight and 41 shared phases in the first three local dates.

The [CS722 deadline attempt](evidence/30/board_next/README.md#full-cs722-deadline) recorded 386.959 seconds through source completion plus 115.742 seconds before reporting writes. The host filled its disk before the deadline. The [indexed insert comparison](evidence/30/set_insert/README.md) produced no consistent improvement. The [optional Rust check](evidence/30/fragment_next/README.md) reduced generic read time on the separate lifetime envelope from 107.007 to 50.047 seconds. A [per-stream timestamp cache](evidence/30/times_next/README.md) reduced validator hash CPU by 10.4% and 19.6% on smaller executable and forecast samples.

The [offline missed-start study](evidence/30/tail_next/README.md) recovered 671 conditional dates without changing commitments or duties. It kept a finish at every cut for 48 rather than 28 aircraft in the six-shift sample. An undated part still prevents a fleet total on four shifts.

### Delivery dates and throughput

The [dated benchmark](evidence/30/dated/README.md) requires a conditional placement for every released job. A forecast requires all expected releases and a known price on every aircraft. Unknown or missing obligations remain visible. A date-only eTRAC estimate allows the forecast to start at the next local midnight. Only a verified receipt clears the dispatch hold. A [two-aircraft regression](tests/integration/test_etrac_through_delivery.py) checks minute precision, local finish-to-start dependencies and the penalty clock.

The [published one-aircraft trial](evidence/30/dated/README.md#published-one-aircraft-control) reached the authorized browser in 227.320, 330.579 and 273.210 seconds. Scheduling accounted for 19.9% of the first run. The [private snapshot trial](evidence/30/storage_next/README.md) reduced local page persistence time 40–45%. The [crew search comparison](evidence/30/solve_next/README.md) improved forecast time with a slower executable sample. Neither comparison measures a full-fleet SQL speedup.

For the [3,040-job end-to-end test](evidence/30/dated/README.md#published-50-aircraft-study), open [the forecast](https://focus-ad-astra.vercel.app/#forecast) and select **SQL timing & recovery**. Select **First trial** to see three verified displays in 288.217, 343.077 and 307.940 seconds. The manager saw all 50 aircraft. The forecast covered 3,040 jobs and the executable plan kept 741 holds. Full density took [1,881.247 s to prepare inputs alone](evidence/30/dated/50/replay.json).

The [second SQL trial](evidence/30/dated/README.md#repeat-after-optimization) used a fresh database and the same inventory after changes to crew search, projection and signing. Cold, recovered and repeat displays took **316.949, 262.425 and 265.120 seconds**. Scheduling used 16.7%–20.7% of elapsed time. Both trials matched the file study across all 12 decisions. Use the comparison below to check timings and frozen counts. The [three-shift integration case](evidence/30/dated/shift_changes.md) also demonstrates how the same on-time work can retain an older, late forecast after repair.

The [Rust trial](evidence/30/dated/README.md#sql-trial-with-rust-and-verified-input-reuse) reached the manager in **196.006, 201.173 and 239.011 seconds**. It reused verified input between adjacent app steps, kept the validation lease separate and matched all six file decisions for these three runs. The synthetic and SQL clocks still differ.

The [SQL timing breakdown](evidence/30/dated/README.md#what-costs-time-in-acquisition) covers the first six samples. The benchmark now keeps completed source timings if a worker times out before returning its receipt. Only the completed, independently checked plan can count toward a successful run.

The [dense SQL writer](evidence/30/bind_next/README.md) avoids copying each record into an extra dictionary when five snapshot tables have the exact expected column order. Eight paired trials on 42,688 rows reduced median preparation CPU by 16.4%. Database time was outside this test.

[One app worker per reduced cut](evidence/30/board_next/README.md#three-reduced-cycles-with-a-resident-app-process) rechecked stored evidence before reuse and preserved both scheduling decisions. Cold, recovery and repeat SQL trials on 2,897 released jobs reached the checked lead board in 123–132 seconds and manager view in 186–205 seconds. The authenticated application used separate signer, stager and web credentials.

### Check the recorded results locally

After [installing the project](#install-from-this-directory), use the activated CPython 3.12 environment in `focus-app/`. These checks read only synthetic evidence. They require no database, Rust build, browser or workplace credentials.

```sh
python -m evidence.30.check_performance
python -m evidence.30.dated.audit --expect-engine native
python -m evidence.30.dated.deadline
python -m pytest -q evidence/30/horizon evidence/30/transport_next evidence/30/delta_next tests/unit/test_order_delta.py docs/execution/dashboard/test_risk_data.py
python -m evidence.30.dated.sql_audit evidence/30/dated/pipeline-repeat/50/python.json evidence/30/dated/pipeline-native/50/native.json
python -m evidence.30.dated.sql_audit evidence/30/dated/pipeline/50/python.json evidence/30/dated/pipeline-repeat/50/python.json
python -m evidence.20.pull.verify
python -m evidence.22.range.trial --check
python -m evidence.26.fleet.compare evidence/26/fleet/results
```

The [performance check](evidence/30/check_performance.py) reconciles the released inventory by station, compares completed intervals across checkpoints and verifies that the stress timeout preserved the prior executable result. It also recalculates SQL-to-browser times, scheduler shares, snapshot sizes, crew-search timings, report memory, date-range query timings and UI percentiles. Independent validation of a plan requires the sealed inputs and the [validator](#recheck-a-schedule-independently).

| Question | How to read the evidence |
| --- | --- |
| How long until scheduling can begin? | On the [214,697-job cut](evidence/30/staggered/50/replay.json) add `acquire_admit` and `rebuild_and_verify`. Together they took 1,933.050 s. Storage is part of acquisition. Exclude `fixture_setup`. |
| How long until an executable passes validation? | Add `acquire_admit`, `schedule` and `final_validation` once. The scheduling timer already includes replay. The [released cut](evidence/30/staggered/50/executable.json) took 2,609.991 s and the [stress cut](evidence/30/production/50/executable.json) took 4,458.811 s. Signing and display were unmeasured. |
| How long for both plans? | Use the [50-aircraft worker receipt](evidence/30/staggered/50/native.json) field `elapsed_ms` for 4,550.856 s including setup. Adding the two `schedule` values would count replay twice. The forecast added 1,908.443 s including validation. |
| How long until a user sees the plan? | Use each [SQL sample’s](evidence/30/staggered/pipeline/1/python.json) `engineering.elapsed_seconds`. For scheduler share, sum both scheduling workers’ `wall_ms` and divide by the display interval in milliseconds. A peak RSS value covers one process. |

### Repeat a measurement

Run these two independent trials on Linux with fresh output paths. The first command computes and independently checks executable and forecast plans for one aircraft with released jobs. It uses local fixtures and no optional solver or neighborhood moves. The second measures reporting in fresh worker processes.

```sh
python -m focus.cli benchmark --suite staggered --sizes 1 --engine python --solver off --max-moves 0 --out /tmp/focus-released-1
python -m evidence.22.range.trial > /tmp/focus-range.json
```

The [one-aircraft repeat](evidence/30/readme/python.md) took **75.807 s** including fixture setup. All 4,688 jobs and both decision hashes matched the [earlier Python run](evidence/30/staggered/1/python.md). Both plans passed independent validation with zero violations and zero required skips. This timing ends before publication.

The [reporting repeat](evidence/30/readme/range.json) matched the reference for all five cases. The 400-day report took 19.427 s including row generation and 3.191 s outside it. Peak process memory was 42,876 KiB. These repeats ran on the shared host during the fleet trial. Keep the earlier paired measurements for comparisons.

- For the fleet and SQL studies, follow [the reproduction steps](evidence/30/staggered/README.md#reproduce). The file-backed benchmark ends before publication. The SQL suite uses a disposable local SQL Server 2022 instance and Chromium. Choose `--workload staggered` for released orders. Its default workload includes all lifetime jobs.
- For [Rust comparisons](docs/execution/NATIVE_DECISION.md#reproduction), record which engine ran, its frame and sweep counts, and the decision hashes for both purposes. A native request can fall back to Python. The SQL pipeline uses Python.
- For the [SQLite range prototype](docs/execution/dashboard/ranges/README.md#reproduce), compare the same scope, revision and dates. Save new measurements separately to keep the original result available.
- For [performance over time](evidence/22/range/README.md), compare exact minutes, response hashes and process peaks for the same range and team scope. Separate synthetic row generation, SQL retrieval and browser rendering from aggregation.

When the full SQL and display trial finishes, retain the receipt, revision, hardware, release counts, search settings, skipped checks, failure reasons and clock boundaries. Update the [main comparison](../README.md#technical-optimization-and-performance) and [stage report](evidence/30/REPORT.md) together. Keep failed trials available for comparison.

## Design and evidence

- [Build order and conditions for Rust acceleration](docs/execution/BUILD_PLAN.md)
- [One pre-shift plan and independent intraday observation](docs/execution/PERFORMANCE_GRADING.md)
- [Constraint coverage and optimization safeguards](docs/execution/CONSTRAINT_OPTIMIZATION.md)
- [SQL schema](docs/sql/INDEX.md) and [Python transfer experiment](docs/execution/GITLAB_DATA_PIPELINE.md)
- [Foundation verification](evidence/01/REPORT.md) and [source checksums](docs/execution/ROOTS.md)
