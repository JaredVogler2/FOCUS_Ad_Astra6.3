# Operational dashboards · December 13, 2026

**Synthetic verification only.** A six-aircraft manufacturing fixture supplies a signed executable plan, a forecast and three team evaluations. One observation is quarantined. The first run appended three evaluations. Reusing the same shift key appended zero and retained the original observation run and both plan IDs.

[Open the demo](../../README.md#open-the-dashboard) · [Browser results](check_workflows.json) · [Text contrast](contrast.json) · [122 screenshots](screenshots/) · [Role requirements](../../docs/execution/ROLE_DASHBOARDS.md)

## What a shift can see

| Starting point | Decision and evidence |
|---|---|
| [Team Lead](screenshots/manager-team-lead-ios-1280.png) and [Mechanic](screenshots/mechanic-a05-mechanic-ios-390.png) | Inspect published crew, duties, certification and the latest dispatch check. Record a completion or identify a blocker. An unfinished predecessor requires a specific job on the same line. Reports alone leave earned minutes unchanged. |
| [Factory performance](screenshots/manager-performance-ios-1280.png) and [history](screenshots/manager-history-classic-1280.png) | Compare frozen obligations, later additions, verified work and reviewed relief. PROD-A has a demonstration result of 49.0. The pooled factory result remains unknown because one team lacks evidence. Two scored teams contribute a separately labeled partial result of 40.0. History includes superseded values and correction counts. |
| [Performance over time](screenshots/manager-rollups-ios-1280.png) | Select a shift, day, week, quarter or custom date range, then drill into jobs. Current organization levels are team, superintendent and business unit. The [long history trial](../22/range/README.md) measures aggregation separately. |
| [Supply Chain](screenshots/manager-supply-ios-1280.png), [Quality](screenshots/manager-quality-ios-1280.png) and [IE](screenshots/manager-ie-ios-1280.png) | Trace affected jobs and downstream work, review projected and held inspections, and propose standards reviews. Aircraft exposure is the whole line's exposure. Recoverable savings from expediting a specific part require a fresh comparison. |
| [Management](screenshots/manager-management-ios-1280.png), [project](screenshots/manager-project-classic-1280.png) and [economics](screenshots/manager-economics-ios-1280.png) | Inspect the aircraft, selected job, deadline, rate authority and controllable cost. A missing completion stays unknown. The commitment ledger returns up to 100 recent observations per line and flags truncation. Confirmed changes and evaluation revisions page through History. |
| [Shift Book](screenshots/manager-shiftbook-ios-1280.png), [Gantt](screenshots/manager-gantt-ios-1280.png) and [Turnover](screenshots/manager-turnover-ios-1280.png) | Export the displayed work, inspect travel and overtime, and carry open work and claims to the next shift. |

## Observations

| Case | Measured result |
|---|---|
| A59 | The stored two-team example has 200 of 400 and 100 of 100 minutes. Both server endpoints and both layouts show the pooled 300 of 500 result, 60.0. An unrelated second shift is excluded. |
| A63 | iOS and Classic match on metrics and marked table cells for each persona, selection and width. The matrix stores the count and SHA-256 of each ordered text sequence. |
| A69 | 192 manager visits across 24 views at 375, 390, 820 and 1280 pixels, 24 lead and four mechanic visits at 390 pixels. **220 passed** with no page overflow, browser errors or missing headings. A separate response harness exercises seven states for all 24 screens. A manager without a linked mechanic sees an access message on Mechanic. The mechanic session reads its own work. |
| A95 and A165 | 41,843 rendered text samples across 36 color and size combinations. Minimum ordinary text contrast was 4.766 to 1. Separate tests verify semantic tokens, chart colors, keyboard access and chart alternatives. A formal accessibility audit remains open. |
| A166 | Objective counts, unknown costs, readiness gaps and unplanned work agree with authorized responses. The no-steering notice uses an explicit test variant following [P27-02](../../docs/execution/spec_conflicts/detail/P27.md#p27-02). |

The local matrix took a median of **117 ms** per navigation, with 306 ms at the 95th percentile and 1,382 ms maximum. The interval begins at navigation and ends with the requested view mounted and no longer busy. Browser launch, authentication, screenshot capture and the pre-shift pipeline are outside this number. The [50-aircraft timings](../26/fleet/README.md) cover 5,000 jobs. Full-density scheduling and display at 325,000–375,000 jobs remain open.

The stage gate passed 25 tests. Separate runs passed 135 focused integration and policy checks and 20 disposable SQL Server checks including restricted app reads. Earlier testing caught a private-day request from a lead, an obsolete placeholder assertion, a layout-specific keyboard expectation and an IE screen changing during a test. The refreshed matrix and acceptance run used the same completed screens on both layouts.

## Reproduce from focus-app

```sh
export FOCUS_MODE=fixture FOCUS_RUNTIME_DIR="$(mktemp -d)"
python -m focus.cli demo-run
python -m pytest -q tests/ui/test_views.py tests/ui/test_layout_parity.py tests/ui/test_contrast.py tests/ui/test_workflows.py tests/unit/test_view_formatters.py
python tests/ui/check_workflows.py --widths 375,390,820,1280 --layouts ios,classic --out /tmp/focus-views
python -m pytest -q tests/ui
bash evidence/26/verify_sql.sh
```

Use an installed Chromium and the project verification dependencies. The SQL harness starts an isolated disposable SQL Server on loopback. Reuse the same marked runtime to test replay. Use the fixture-only `--closed-demo` flag to review the closed shift at 20:00 UTC. Leaving it out preserves the pre-shift fixture clock.

## Boundaries

* [P27-01](../../docs/execution/spec_conflicts/detail/P27.md#p27-01) separates the browser from the stage 29 result workers. The browser sends real queued scenario and explanation requests. Result shapes and failed twin reconciliation are tested using controlled responses. The real demo reports `TWIN_NOT_BUILT`. It has no completed what-if, explanation or twin result.
* Role checks use synthetic identities. Reviewed disruption decisions are versioned. Unrestricted free text is withheld from the claim summary. The demo stores routing destinations for reports. Dedicated LSCC and liaison ownership, acknowledgment and closure queues, and historical position and building attribution are outstanding.
* The optional Gridiron season domain has separate [synthetic checks](../25/REPORT.md). Its eight user views belong to stage 28. XP is recognition only and grants no work qualification.
