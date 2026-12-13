# Published shifts and dashboard verification

December 13, 2026 · Synthetic development only

[Run a local shift](../../README.md#open-the-dashboard) · [SQL fleet trial](fleet/README.md) · [Manifest benchmark](projection/README.md) · [Check output](checks.txt)

## What a user can see

The manager's browser showed **50 aircraft in 243.041 seconds** from the synthetic pre-shift cut. A separate full run recovered an interrupted signing step and displayed all 50 in **203.609 seconds**. The team lead saw the shift earlier in both cases. The browser checked 36 assignments for the selected team, including names, aircraft, times, dispatch decisions and blocking reasons. Seven had insufficient time remaining and five had unfinished predecessors. The other 24 passed their current dispatch checks.

[Manager](fleet/results/cold/management.png) · [Team lead](fleet/results/cold/team-lead.png) · [Classic layout](screens/team-lead-classic.png) · [Personal duty on mobile](screens/my-day-mobile.png) · [Shift performance](screens/team-performance.png) · [Business-unit comparison](screens/rollups.png)

The fleet cut includes 5,000 jobs, 2,354 verified complete, 2,644 scheduled and two held. The executable plan has 48 known aircraft finishes. Of the 50 model-specific rates, 34 have exact mapped operator prices and 16 use labeled same-model estimates. Repricing independently used the local CS744 unload date plus two whole calendar days, then each late minute at the daily rate divided by 1,440. An unknown finish has no calculated charge. Signatures, projections, frozen goals, validation and same-key retries were checked independently of the rendered page.

**Limits.** The fixture uses Python, two deterministic passes, no improvement moves, and no incumbent. It has planned four-day station windows, 316 jobs with work after scheduled unload, 34 unknown in-process hold locations, and no equipment contention feed. Protected commitments have [separate checks](../19/fleet/README.md). The 900-second result applies to the 5,000-job synthetic sample. The [375,000-job pull](../20/pull/README.md) measured acquisition and readback only. See the [clock and workload boundaries](fleet/README.md) for upstream setup, database clock mismatch, process memory and coverage. No company data, single sign-on, GitLab runner or production verification is represented here.

## What was checked

| Check | Observation |
| --- | --- |
| Registry | [Reference 11](../../../docs/reference/11_UI_AND_API.md) and its [extracted fixture](../../tests/fixtures/api_operations.json) matched [the registry](../../focus/web/operations.py) on method, route, name, grants and success status. 52 entries, 42 reads and ten writes. Missing, extra and changed entries were all empty. The MCP catalog exports 42 read tools and 11 resources or templates. |
| A68 access before fetch | Thirteen explicit team or group filters and a different person's day returned 403 with zero repository calls. Hidden and absent jobs returned matching 404s apart from request IDs. The lead saw scoped people and no cost amounts. HTTP writes enforce origin, CSRF, body schema, server grants and version checks. |
| A87 read boundary | All 42 reads across 11 personas generated 375 HTTP 200, 48 expected 404 and 39 expected 403 responses. The instrumented requests triggered zero forbidden artifact or signing calls. No planning journal was opened. |
| A161 database grants | SQL Server 2022 denied the reader all four payloads. Snapshot, CandidatePlan and SourceDataset returned column error 230. PlanStage returned object error 229 under [P26-02](../../docs/execution/spec_conflicts/detail/P26.md#p26-02). All 42 GETs returned the expected response through the actual reader grants. Separate command grants were added only for the command test. |
| A162 signed pages | Concatenated job pages equaled the whole ordered list. Changing identity or filter produced CURSOR_SCOPE_MISMATCH, a damaged signature produced BAD_CURSOR, and changing the underlying revision produced CURSOR_STALE. The cache rejected oversized entries, isolated users, evicted by recency and bounded retained payloads at 16 MiB by default. |
| A169 dispatch | An app worker persisted a decision per assignment. The board kept the same frozen goal. Once the permitted age elapsed, current clearance became unknown, the board became stale and the previous verdict remained historical. |
| A170 publication | Missing rows, invalid manifests or inconsistent validation evidence blocked display and readiness. SQL immutability guards rejected direct edits to protected fields, so those faults were injected at readback. Actual detail deletion, purge and unfinalized plans were also tested. |
| Command path | Nine command types enqueue under their worker roles. Cancellation requests a stop. A duplicate submission returned the original run. Conflicting requests, stale decisions and self-review failed. The IE worker persisted a proposal once after a simulated crash, leaving issued goals intact. Explanation, scenario and twin computation remain later work. |
| Browser | Fourteen Chromium tests covered both layouts, authenticated fixture navigation, screen changes during slow responses, shift dispatch, personal work, team and job drilldown, mobile scope restrictions, custom dates and mismatched performance revisions. Some states use controlled HTTP envelopes. The [fleet trial](fleet/README.md) exercised the actual SQL-backed web server. |

## Performance and support queues

The connected performance views use the same server formula for a shift, production day, week, rolling 30 days, month, quarter, year or custom interval of up to 400 days. Select team, superintendent or business unit. Scores pool exact components. For 200 of 400 minutes and 100 of 100 minutes the combined result is 60.0. A missing shift score withholds the official figure and labels the partial figure. The screen checks the revision on the rollup and job breakdown before showing them together.

The fixture writer now prepares [indexed history pages](../../focus/data/history_reads.py). The reader streams relevant pages in group order and loads retained detail only when requested. SQL filters scope and period before returning rows. The [page tests](../../tests/integration/test_history_reads.py) cover a 1,024-outcome, four-page series, out-of-period skips and missing detail. Writes still sort the local sample. These checks bound particular queries and caches. They do not establish a peak-memory guarantee for all dates or every view.

The shortage API uses the verified forecast from the same snapshot where available. It orders outstanding records by published aircraft criticality, then deadline and record ID. The impact trace follows the release chain and local hard precedence links among visible open jobs, with a visited set and capped job samples. Counts describe exposed work. Multiple shortages can share a downstream job. Aircraft exposure is not an incremental savings estimate for a part. Unpriced information remains null under the user's grants. The QA endpoint separates projected calls, dispatch checks, whole-window qualifications and activation capacity. Missing hold locations remain explicit.

The released screens at this checkpoint are Team Lead, personal duties, Management, Shift Performance and Performance Over Time. Mechanic shares the personal-duty view. The remaining operational views, full mechanic reporting, position and building attribution, broader manager hierarchy, dedicated LSCC and engineering queues, twin and league screens still need implementation or integration. The [role prototype](../../docs/execution/dashboard/README.md) is a separate design exercise.

## Repeat the checks

Run the following from the installed application directory. The SQL script requires the disposable SQL Server 2022 Docker harness. The browser tests require Playwright and Chromium. No live credentials are needed.

```sh
python -m ruff check .
python tools/check_imports.py
python -m pytest -q -s --tb=short tests/integration/test_api_registry.py tests/integration/test_api_scope.py tests/integration/test_api_commands.py tests/integration/test_api_pagination.py tests/integration/test_no_artifact_decode.py tests/integration/test_read_model_binding.py tests/ui/test_shell.py tests/integration/test_api_capacity.py tests/integration/test_api_quality.py tests/integration/test_history_reads.py tests/integration/test_plan_views.py tests/integration/test_publication_web.py tests/integration/test_supply_flow.py tests/integration/test_host.py tests/unit/test_registry.py tests/unit/test_mcp.py
bash evidence/26/verify_sql.sh
python -m evidence.26.fleet.compare evidence/26/fleet/results
python -m pytest -q evidence/26/fleet/test_trial.py
```

The independent [two-run script](fleet/sql.sh) builds a fresh disposable replica. Give it a new output directory. Use a fresh demo runtime to build the file indexes locally. No fixture reset is required for an ordinary same-key retry.
