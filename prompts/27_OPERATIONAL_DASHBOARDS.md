# Prompt 27 — Operational dashboards (17 views and the supplementary panels)

> Stage 27 of 31 · Needs: 26 (and the data stages 13–23 whose read models the views show) · Produces: the 17
> operational view modules, the 7 supplementary panels, `charts.js`, the Gantt, formatters, the browser test matrix,
> contrast verification and screenshot evidence · Requirement IDs: C31, C33, C45, C52, C54, C56, C65 · Acceptance
> cases: A59, A63, A69, A95 (FOCUS palette), A165, A166 (and the UI side of A54, A57, A60, A61, A84, A85, A129, A130)

## 1. Why this stage matters

This is what people on the floor and in the offices actually use, three shifts a day:

- a **team lead** must see, before the shift starts, exactly which jobs the team can start now, with which full crew,
  and why anything else waits (parts, predecessor, inspection, certification, attendance);
- a **mechanic** must see their own ordered duty — aircraft, crewmates, travel, overtime — and certification readiness;
- **managers** must see whole-fleet completion, late-delivery cost and whether the cost objective is actually steering
  the plan;
- **IE, supply chain, quality and reviewers** need their queues;
- everyone sees the **same canonical score** in iOS and Classic layouts.

Every view is a thin renderer over the stage-26 API: no browser formula, no hidden "Ready", no empty tab. The first
build reached 23 working views with 220 browser checks; this stage reaches all 24 FOCUS views (17 + 7 supplementary)
in both layouts at four widths with automated contrast checks — and fixes the contrast failures the first build shipped.

## 2. Read first

1. `docs/reference/11_UI_AND_API.md` — §9 (design system, corrected tokens, charts, Gantt, shells, breakpoints), §10
   (data states), §11 (landing, workspace, view registry and count), §12 (every operational view: audience, reads,
   commands, widgets, states, drill-downs), §13 (supplementary panels), §14 (accessibility), §15 (test matrix).
2. `prompts/26_WEB_SHELL_AND_API.md` — operations, envelope, placeholders you replace, client core.
3. `docs/reference/08_SCORING_AND_PERFORMANCE.md` — components, statuses, D-27 formula text shown in "How the score is
   formed", rollups and job outcomes. `docs/reference/15_SCORING_POLICY_DECISION.md` §5.2–§5.3 — the swap watch and plan
   executability shown beside the score (diagnostics: never ranked, never part of the score).
4. `docs/reference/05_ECONOMIC_OBJECTIVE.md` §8–9 — criticality states and the objective status shown in Management,
   Economics and the Objective & Readiness panel.
5. `docs/reference/13_ACCEPTANCE_CATALOG.md` — A59, A63, A69, A95 and the A161–A170 proposals in §9 below.

## 3. Inputs you can rely on

The complete `/api/v1` from stage 26 (every read operation in `11_UI_AND_API.md` §7, every command in §6), the
workspace shell with routing, state rendering, formatters and polling, and a fixture runtime produced by
`python -m focus.cli demo-run` containing accepted executable and forecast plans, evaluations, claims, decisions,
recognition, commitments, scenarios, readiness gaps, twin cells and pipeline runs for the `manufacturing_demo`
scenario (`docs/reference/14_SYNTHETIC_FIXTURES.md`).

## 4. Deliverables

| Path | Contents |
| --- | --- |
| `focus/web/static/js/views/<id>.js` × 24 | One module per view id, each `export async function render(host, params, api)`; replaces the stage-26 placeholder. Ids: `team-lead`, `management`, `mechanic`, `ie`, `staffing`, `supply`, `scenario`, `performance`, `project`, `budget`, `gantt`, `development`, `commitments`, `economics`, `shiftbook`, `myday`, `capacity`, `quality`, `twin`, `arena`, `turnover`, `history`, `rollups`, `objective`. |
| `focus/web/static/js/charts.js` | `barChart`, `lineChart`, `stackedBars`, `heatmap`, `gantt` (SVG; title, axes, text summary, "Values (n)" details; series palette `11_UI_AND_API.md` §9.2). |
| `focus/web/static/js/views/widgets.js` | Metric card, data table (sticky header, caption, sorting by keyboard, paging "Show N more" at 50 rows), state card, badge (status text + color), shift picker, team picker, period picker, command form, run-status line. |
| `focus/web/static/css/focus.css` (extend) | Component styles for both layouts; corrected tokens; Gantt and chart styles; breakpoints ≤ 1,100 / ≤ 860 / ≤ 760 px; reduced motion. |
| `tests/ui/check_workflows.py` | Playwright runner (pre-installed Chromium; never `playwright install`) for the browser matrix and workflows; writes `evidence/27/check_workflows.json` and screenshots. |
| `tests/ui/test_views.py`, `test_layout_parity.py`, `test_contrast.py`, `test_workflows.py`, `tests/unit/test_view_formatters.py` | Tests of §9. |

## 5. Rules

1. **API only (C56).** A view reads only `/api/v1` operations listed for it in `11_UI_AND_API.md` §12–13 and writes
   only through the listed commands. No view computes a score, grade, readiness, eligibility, cost, criticality or
   assignment; no view keeps state in `localStorage` other than the chosen layout and filters.
2. **Seven states everywhere.** Every view renders loading, ready, empty, unknown, blocked, stale and error with the
   envelope's reasons and next actions (`11_UI_AND_API.md` §10). No view is ever an empty tab or a blank card.
3. **Unknown stays unknown.** Null renders "unknown" or "—"; null money renders "unknown" (never "$0"); a `neutral`
   evaluation renders "no score — neutral"; an `unknown` one renders "no score — unknown (<reason>)". No hard-coded
   "Ready", "100", "optimal", or demo values anywhere.
4. **Same facts in both layouts (A63, A59).** iOS and Classic render the same numbers from the same responses; only
   presentation differs. Pooled numbers come from the API (never averaged in the client).
5. **Score explanation is canonical (C52).** "How the canonical score is formed" shows the D-27 formula with the
   evaluation's own components as returned (A, H, base, O share, final) — text, not computation.
6. **XP is not certification (C31).** Development and Arena say so; no badge or level is shown as a qualification.
7. **Criticality is reported only (C45).** Shown as a label and a 0–1 weight with its state; never used to sort a
   score table or presented as a points multiplier.
8. **Behind-station value (C33)** is shown only as frozen recognition context (Twin, Arena), labeled
   FROZEN AT PUBLICATION with its date basis.
9. **Accessibility (C65, A69).** WCAG 2.2 AA: semantic headings, labeled controls, visible focus never obscured,
   keyboard operation, `aria-live`/`aria-busy`, contrast ≥ 4.5:1 text and ≥ 3:1 large text/graphics/UI components,
   targets ≥ 24 × 24 px (bottom tabs 56 × 44), information never by color alone, reduced motion honored, charts and
   Gantt with text alternatives, text inserted only with `textContent`.
10. **Corrected tokens.** Use `--muted #5b6b82` and `--warning-ink #8a5300` for text; `--warning #b06b00` only for
    marks; series color `#b35c00` replaces the first build's `#f08c00` (2.48:1).
11. **No page-level horizontal scroll** at 375, 390, 820 and 1,280 px; wide tables scroll inside their card.
12. **Site time.** All times render in the site zone from `<meta name="focus-site-tz">`; durations in minutes or
    `h:mm`; dates ISO in data attributes for tests.
13. **Commands show honest progress.** After a command: "Queued — run <id>; not a result yet", polling until
    completed/failed/cancelled; the view then reloads its read operation (never patches local state optimistically).

## 6. Algorithms and data flow — the views

Each subsection lists the operations, the exact widgets, and the view's own test. Data keys are those of
`11_UI_AND_API.md` §7.

### 6.1 Team Lead (`team-lead`)
- Reads `GET /team-lead?team&date&shift`; `GET /explanations/{id}` after an explanation run completes.
- Metric cards: **Actions** (count, shift id), **Dispatchable now** (count, "assessed at <time>" from the latest
  dispatch check), **Blocked** (count), **Goal B0** (person-minutes of the frozen goal).
- "Ranked actions" table (server order): rank, job (SOI, description), phase kind, line, start–end, crew (in-scope
  names, others counted), readiness badge (Dispatchable / Waiting) with reasons (PART_NOT_RECEIVED,
  PREDECESSOR_INCOMPLETE, IP_HOLD_UNKNOWN_LOCATION, CERT_EXPIRES_DURING_WORK, ATTENDANCE_UNKNOWN, …), checked-at time,
  commitment outcome, criticality label.
- "Emergency additions (proposals)": feasible proposals with reasons; outside the shift window the card states
  `SHIFT_NOT_STARTED` or `SHIFT_ENDED` and offers nothing; "Propose" opens the amendment form (`POST /amendments` with
  the goal's amendment count as `expected_version`).
- "Why this order?": button explains the top five (`POST /explanations`), then shows each item's summary, claims with
  evidence ids, uncertainty, outcome (DETERMINISTIC / VALIDATED / FALLBACK) and audit hashes.
- "Recheck now": `POST /dispatch-checks` for the visible actions.
- Test `test_team_lead_view`: dispatchable first; blocked reasons visible; stale banner when the check is old; no
  proposals outside the shift; a lead without team scope sees blocked `NO_TEAM_SCOPE`.

### 6.2 Management (`management`)
- Reads `/fleet`, `/capacity`, `/objective`, `/readiness-gaps?limit=10`, `/performance/rollup?level=business_unit&period=day`.
- Metrics: Aircraft (jobs in WIP), Verified complete jobs, Completion known / conditional / unknown, Cost steering
  (forecast) badge with the one-sentence message, Economics visible / withheld.
- Cards: Fleet table (line, model · customer, open jobs, finish state, finish, due, minutes late, cost state,
  controllable cost — or "withheld" — criticality label); Burndown line chart (remaining jobs by day; "never finishing"
  count called out); Capacity summary; Readiness gaps (code, effect, count, decision ref); "Is the objective working?"
  (lines without rate / due / finish, linking to the Objective panel); Plan executability (pooled adherence, unexcused
  shortfall share, excused share by cause and by causing team, plan-quality alarm, swap-watch flags), labeled as
  diagnostics.
- Test `test_management_view`: unknown completion counted, never hidden; economics withheld for non-managers; plan
  executability equals `diagnostics.executability` of the rollup.

### 6.3 Mechanic (`mechanic`)
- Reads `/myday` for the signed-in person; command `POST /reported-observations`.
- Shows the My Day content (6.16) plus certification readiness for upcoming duties (valid / expiring within 30 days /
  expired) and "Report a completion" (job, phase, time, notes ≤ 400) with the sentence "A report is recorded as a claim.
  It never earns credit."
- Test `test_mechanic_view`: report enqueues a run; the evaluation does not change from a report alone.

### 6.4 Industrial Engineering (`ie`)
- Reads `/standards` (paged), `/ie-reviews`, `/performance/rollup` (`diagnostics.executability.repeat_miss_jobs`); command
  `POST /ie-reviews`.
- Cards: Duration standards (job, basis FLOW_STANDARD / REWORK_P75 / ENGINEERED, statistic, n, sample window, crew
  demand), Certificate requirements (census state required / affirmatively none / unknown; groups), Team authority
  (inference basis, ties, department fallbacks), Review queue (weak durations, unknown requirements, team ties, data
  gaps) with provenance; Repeat-miss jobs (SOIs missed unexcused or claimed `DURATION_OVERRUN` by ≥ 3 distinct
  team-shifts in 14 days) as review candidates, each with a "Propose review" action that opens the proposal form; proposal
  form (kind, correction, reason). FOCUS never opens a review on its own.
- Test `test_ie_view`: unknown requirement shown as unknown (never "none"); proposal enqueues an IE review; a repeat-miss
  job is listed but no review exists until a person proposes one.

### 6.5 Staffing (`staffing`)
- Reads `/workforce?date&shift`, `/capacity`.
- Metrics: Executable N / cap (floor(85·N/100)), Forecast N / cap (nominal + virtual), Unknown attendance,
  Activated / cap. Table per pool: team, shift, date, present / absent / unknown, virtual count (badge VIRTUAL —
  FORECAST ONLY), skill demand vs qualified people per certificate.
- Test `test_staffing_view`: N = 0, 1, 2, 10 pools show caps 0, 0, 1, 8 as returned; virtual people never counted in the
  executable N.

### 6.6 Supply Chain (`supply`)
- Reads `/shortages` (paged).
- Metric: Shortages by status. Table: record, line, item, used-on, root job, blocked descendants (count + link),
  ECD, receipt status (RECEIVED, ETA_CONDITIONAL, UNKNOWN, REOPENED), forecast floor, release status. A past ECD
  without a receipt reads "ECD passed — no receipt".
- Test `test_supply_view`: unknown ECD/used-on rows appear (never dropped); date-only ECD shows the end-of-day floor.

### 6.7 Scenario (`scenario`)
- Reads `/scenarios`, `/scenarios/{id}`; commands `POST /scenarios`, `POST /runs/{id}/cancel`.
- Cards: Stored scenarios; New scenario — a typed change builder for the seven change types with their ranges (only for
  `scenario_planner`/`manager`; others see "needs the scenario planner or manager grant"); Result — status, changes,
  baseline valid, scenario valid, notes, completion and cost by aircraft (baseline vs scenario, delta), travel, OT,
  commitments; banner SCENARIO ONLY — NOT A PLAN.
- Test `test_scenario_view`: invalid change rejected with the API's 422 message; cancel shows `cancelled`.

### 6.8 Shift Performance (`performance`)
- Reads `/performance?shift_id&team`, `/disruption-claims?shift_id`; commands `POST /disruption-claims`,
  `POST /excusal-decisions`.
- Shift picker; pooled card ("Factory (pooled)" for broad scope, "Your scope (pooled)" otherwise).
- Per goal: metrics Score (status official / demonstration / neutral / unknown), Grade, Base (before OOS), Attainment A,
  Adherence H; components table B0, B, E, D, Cp, U, Uc, O, base, final (person-minutes, exact); units table (work,
  origin planned/added, minutes, outcome done/missed/excused/open, causes incl. DONE_BEFORE_SHIFT and
  NO_REASON_ON_RECORD, verified at); `DETAILS_EXPIRED` note after 90 days; off-plan output (credited at 80% / not
  credited — out of sequence by choice); OOS (charged once / evidence only).
- "Disruption claims and excusal decisions": claims are evidence; Approve / Reject only for `excusal_decider` and never
  on their own claims (the API returns `SELF_REVIEW`); notes required for same-team predecessor and overrun.
- "How the canonical score is formed": the D-27 formula with this goal's returned values.
- Beside the score: "Swap watch" (possible-swap minutes, the silently missed units, `SWAP_WATCH` / `SWAP_WATCH_MUST`
  flags) and "Plan executability", labeled diagnostics; each unit row shows its frozen tier and tier reason. No rank,
  position or league-table ordering of teams anywhere on the view.
- Tests `test_performance_view` (A84 numbers render as returned: 96.0 / 100.0 / 80.0; worked example 87.1 B),
  `test_claim_then_review_workflow` (A54 UI path), `test_swap_shown_beside_score` (the `15` §5.2 worked example renders
  30% of Uc and the flag, A129) and `test_no_rank_fields` (no rank or ordinal is rendered for scores, swap watch or
  executability).

### 6.9 Project (`project`)
- Reads `/aircraft/{line}` (line picker from context).
- Metrics: Line (model · customer), CS gate (station 744 gate, due instant), Forecast completion (state, time),
  Modeled cost (or withheld).
- Cards: Timeline (job bars by control station, conditional bars hatched), Jobs (disposition, reason), Completion
  history (each accepted plan's projected finish — line chart), Shortages, Line calendar (status, admitted min–max,
  coverage gaps CALENDAR_ENDS_BEFORE_DUE / CALENDAR_NO_DAYS_LEFT).
- Test `test_project_view`: conditional finish labeled; calendar gap visible.

### 6.10 Schedule Budget (`budget`)
- Reads `/budget?date&purpose&line` (paged by aircraft).
- Cards: Team-shifts (standard person effort vs planned duty, NVA travel+wait, OT, capacity) as stacked bars + table;
  Jobs (flow budget elapsed vs planned elapsed; crew demand vs crew).
- Test `test_budget_view`: OT never exceeds 60 per person per shift in the displayed rows; units shown.

### 6.11 Worker Gantt (`gantt`)
- Reads `/gantt?date&team&purpose`.
- One row per person; bars WORK / TRAVEL / WAIT / inspection / TOOL / OTHER / CARRY_IN (§9.2 colors + patterns); OT
  underline; dashed shift starts; shaded protected breaks; 3-hour ticks; legend; a keyboard-navigable list alternative
  ("Show as list"); each bar has an accessible name.
- Test `test_gantt_view`: A→B→A shows two travel bars per member (A39 visible); list alternative equals bars.

### 6.12 Development (`development`)
- Reads `/development`.
- Cards: Skill gaps and training candidates (certificate, demanded slots, qualified people, expiring within 30 days);
  IE proposals; Team progression (XP, level, next threshold) with the statement "XP is never certification".
- Test `test_development_view`.

### 6.13 Commitments (`commitments`)
- Reads `/commitments`.
- Cards: Delivery commitments (line, original, current, raw projection, pending date, confirmations, last decision
  HOLD/PENDING/CONFIRMED/BAD_NEWS, raw risk, safety alert, change ledger); Task commitments (plan, line, job, day offset,
  outcome KEPT / CREW_CHANGED / MOVED / DEFERRED / UNSAFE / OUT_OF_HORIZON / COMPLETED, attempt 1, attempt 2, reason) with
  outcome counts.
- Test `test_commitments_view` (A49 states render as returned).

### 6.14 Economics (`economics`)
- Reads `/economics` (manager / scenario_planner) and `/criticality`.
- Metrics: Known total (complete fleet / incomplete — says which), Conditional total, Controllable known, Unknown lines.
  Card Terms (rate authority ASSUMED vs ACTUAL; "the owner's airline economic proxy per customer airline and minor
  model"); per-line table (rate, due, finish, minutes late, unavoidable, controllable, marginal one-day cost, cost
  state, reason); criticality table (state, cost per day, weight; "reported only").
- For other readers: blocked card "Economics are withheld for your grants" (never $0).
- Test `test_economics_view`: unknown lines listed with reasons; totals labeled incomplete when any line is unknown.

### 6.15 Shift Book (`shiftbook`)
- Reads `/shiftbook?team&date&shift`.
- Metrics: Assignments, People (distinct crew), Goal B0 (frozen units). Card Assignments (chronological, full crews,
  phase, line, start–end) with "Export CSV" → `shiftbook-<team>-<shift_id>.csv` built from the response (UTF-8, header
  row, ISO times in site zone, no names outside scope). Card "Canonical evaluation of this goal".
- Test `test_shiftbook_export`: the CSV rows equal the table rows.

### 6.16 My Day (`myday`)
- Reads `/myday?person&date`.
- Metrics: Person (teams), First arrival, Work (travel · wait), OT (regular). Cards: Duties in order (kind, start–end,
  aircraft, from → to for travel, crewmates, readiness from the latest dispatch check, OT minutes), Carry-in duty,
  Certificates held (code, valid from, valid to, status).
- Test `test_myday_view`: a mechanic sees only their own day; travel and OT shown as duty.

### 6.17 Capacity (`capacity`)
- Reads `/capacity?date&purpose`; command `POST /scenarios` (virtual_staffing add 1).
- Cards: Pools (activation vs cap — distinct from utilization, OT, unknown attendance); "Weighted bottlenecks
  (unscheduled reason codes)" bar chart; "+1 virtual person" what-if that creates a scenario and links to its result.
- Test `test_capacity_what_if_workflow`.

### 6.18 Supplementary panels

| Panel | Reads | Must show | Test |
| --- | --- | --- | --- |
| Quality (`quality`) | `/quality` | Holds (IP 45 total, final 45, other buyoffs), scheduled vs blocked, `IP_HOLD_UNKNOWN_LOCATION`, inspector competition by shift (demand vs qualified inspectors). | `test_quality_view` |
| Digital Twin (`twin`) | `/twin` | Layers OBSERVED / PLANNED / FORECAST / UNKNOWN never mixed; totals; reconciliation checks (a failure renders the twin unknown); behind-station value labeled FROZEN AT PUBLICATION; `TWIN_NOT_BUILT` state. | `test_twin_view` |
| Arena & Recognition (`arena`) | `/arena`, `/recognition`, `/progression` | Standings pooled exactly as returned; recent events; badges with earning events; "XP is never certification". | `test_arena_view` |
| Turnover (`turnover`) | `/turnover` | Open frozen units, next-shift actions, claims awaiting review, open QA holds, carry-in next shift. | `test_turnover_view` |
| History (`history`) | `/history` | Accepted plans with head versions; evaluation revisions with superseded values; corrections; delivery changes. | `test_history_view` |
| Performance Over Time (`rollups`) | `/performance/rollup`, `/performance/jobs` | Level/node/period controls; official result (or unknown with labeled partial); team spread (at target, lowest, highest, range, grades); breakdown series; jobs behind the score. | `test_rollups_view` (A85 UI) |
| Objective & Readiness (`objective`) | `/objective`, `/criticality`, `/readiness-gaps`, `/pipeline-runs` | Per plan cost-steering badge + message; counts; lines without rate/due/finish; cost-unknown reasons; unplanned open jobs by reason (largest first); readiness gaps by code with effect and decision ref; criticality table; window history (minutes vs 20, within budget, late). | `test_objective_view` (A166) |

### 6.19 Navigation copy and empty-state text (single dictionary)

| Situation | Text (exact) |
| --- | --- |
| Not signed in | "Sign in to see your scoped views." |
| No team scope on a team view | "Your access covers aggregates only. Ask an administrator for a team scope." |
| No accepted plan for the shift | "No accepted plan covers this shift yet. The pre-shift run publishes the next plan before the shift starts." |
| Plan accepted after the shift started | "This plan was accepted after the shift started; it is a proposal for this shift. The shift is judged against the previous plan." |
| Certified empty list | "None — the source certified an empty result." |
| JavaScript disabled | "The scheduling workspace needs JavaScript; the JSON API at /api/v1 stays available." |
| Demonstration data | "DEMONSTRATION: invented fixture data and demo personas, not real people or live feeds." |

All copy lives in `views/common.js` (`TEXT`, `REASON_TEXT`) so tests can assert it and translations can replace it later.

### 6.20 Charts and formatters (`charts.js`, `views/common.js`)

- `fmtRational({num, den}, digits)` renders exact values with stated precision; `fmtMinutes(n)` → "430 min" or "7:10";
  `fmtMoneyOrUnknown(cents | null)` → "$1,234.56" or "unknown"; `fmtUtcAsSite(iso)` via `Intl.DateTimeFormat` with the
  site zone; `fmtStatus(status)` → text plus badge class (never color alone).
- Charts: SVG with `<title>`, `<desc>`, labeled axes, a summary sentence, and `<details><summary>Values (n)</summary>`
  table; series palette from §9.2 with markers/patterns; `heatmap` cells carry their numbers.

## 7. SQL Server objects

None directly: views use only the stage-26 API, which reads the read models of `11_UI_AND_API.md` §2.3. If a view needs
a fact that no operation returns, add it to the operation (and its read model through the schema YAML) in stage 26's
modules — never compute it in the browser.

## 8. Failure behavior and reason codes

Views render the envelope reasons verbatim with human text from a single client dictionary
(`views/common.js` `REASON_TEXT`), e.g. `NO_ACCEPTED_PLAN` "No accepted plan covers this shift yet",
`READ_MODEL_NOT_VERIFIED` "The plan's display data does not match the accepted plan — contact the operator",
`DISPATCH_CHECK_STALE` "Readiness was last checked at <time>; recheck before dispatch", `ECONOMICS_RESTRICTED`
"Withheld for your grants", `DETAILS_EXPIRED` "Job-level evidence is kept 90 days", `TWIN_NOT_BUILT`,
`AGGREGATES_ONLY`, `NO_TEAM_SCOPE`, `SHIFT_NOT_STARTED`, `SHIFT_ENDED`. An unknown code renders the code itself (never
hidden). HTTP errors render the alert card with the request id.

## 9. Tests to write

- **`test_every_view_every_state` (A69)** — GIVEN stubbed API responses for each of the seven states WHEN each view
  renders THEN the matching card/banner appears with reason and next action; no view renders blank.
- **`test_browser_matrix` (A69)** — Playwright opens all 24 views (plus Gridiron views when registered) in iOS and
  Classic at 375, 390, 820 and 1,280 px (height 900, `reduced_motion="reduce"`), as `manager`, and the scoped lead
  views as `lead-prod-a` at 390 px. Each must reach `main#main[aria-busy='false']`, have one `h1`, no console or page
  error, no error card, no horizontal page overflow (`document.documentElement.scrollWidth - clientWidth > 0` fails).
- **`test_layout_parity` (A63, A59)** — for every view, the numbers in elements marked `data-metric` and table cells
  marked `data-value` are identical between iOS and Classic for the same persona and parameters; the pooled factory
  score in Shift Performance equals `/performance/rollup` for the same shift (60.0 for the A59 fixture, never 75.0).
- **`test_objective_panel_matches_api` (A166)** — GIVEN the demo plans (executable `cost_steering = full`, a forecast
  variant with `none`) WHEN Objective & Readiness renders in both layouts THEN every number marked `data-metric` equals
  the corresponding field of `/objective`, `/criticality` and `/readiness-gaps` (lines without rate/due/finish,
  cost-unknown reasons, unplanned open jobs by reason in descending count, gaps by code with effect), and the forecast
  shows the one-sentence `cost_steering = none` notice.
- **`test_contrast_tokens` (A95, A165)** — compute WCAG contrast for every token pair used for text (text, muted,
  warning-ink, success, error, primary, primary-ink on their backgrounds) ≥ 4.5:1, and every chart/Gantt color ≥ 3:1 on
  white; then in the browser sample every visible text node's computed color/background ≥ its threshold.
- **`test_keyboard`** — Tab reaches the skip link, nav, view selector and the first control of each view; focus is
  visible and never hidden behind the sticky header; Escape closes the mobile drawer.
- **`test_no_hardcoded_truths`** — static scan of templates and JS for literal "Ready", "100", "optimal" outside the
  reason dictionary and tests.
- **`test_unknown_money_never_zero`** — every view rendering a null cost shows "unknown"/"withheld", never "$0".
- **Per-view tests** listed in §6.1–6.18.
- **Workflows (`test_workflows.py`)**: claim then reviewer approval (and self-review refused); +1 virtual what-if from
  Capacity; mechanic report + IE proposal; Team Lead emergency addition during the shift; Team Lead explanation of the
  top five; rollup → jobs drill-down; Management gap → Objective panel; Shift Book CSV export.

## 10. Lessons from the first build

1. **Coverage numbers drifted** (a report said 22 views while the code had 23). The view list is generated from
   `focus/web/views.py`, and the browser matrix iterates that list, so a new view cannot escape testing.
2. **Contrast failures shipped**: muted text was 4.39:1 on the app background, warning text 4.24:1, one chart color
   2.48:1. Tokens are corrected and contrast is tested from computed colors, not from a declared palette.
3. **Detached rendering mattered**: overlapping hash changes once interleaved content; render tokens fixed it — keep them.
4. **The twin view was usually an "unknown — needs full load" card** because its data required loading whole snapshots.
   It now renders precomputed cells.
5. **What worked and is kept**: the shared iOS/Classic modules, metric cards with evidence states, the bindings line,
   "Values (n)" tables under charts, the claim/decision flow with server-enforced self-review refusal, the CSV export
   built from the response, and the rule that a report is a claim and never credit.

## 11. Acceptance gate

```bash
python -m focus.cli demo-run
python -m pytest -q tests/ui/test_views.py tests/ui/test_layout_parity.py tests/ui/test_contrast.py \
    tests/ui/test_workflows.py tests/unit/test_view_formatters.py
python tests/ui/check_workflows.py --widths 375,390,820,1280 --layouts ios,classic --out evidence/27
```

Evidence in `evidence/27/`: `check_workflows.json` (views × layouts × widths with pass/fail and reasons; zero failures),
screenshots of all 24 views at 390 and 1,280 px in both layouts plus Team Lead, My Day, Management, Shift Performance,
Gantt and Objective at 375 and 820 px, the contrast report, and `REPORT.md` with A59, A63, A69, A95, A165, A166
observed. Stage 27 is `fixture_verified` only with zero failures.

## 12. Do not

- Do not compute anything in the browser that the API does not return.
- Do not ship an empty tab, a blank card or a hard-coded "Ready"/"100".
- Do not show $0 for unknown money or 0 for a missing score.
- Do not use color as the only carrier of meaning, or the old muted/warning/orange colors for text.
- Do not let any view scroll the page horizontally at 375 px.
- Do not label XP, badges or criticality as qualifications or score multipliers.

## 13. Hand-off

Stage 28 adds the Gridiron views to the same registry and matrix. Stage 29's twin, scenario and explanation workers fill
the data these views display. Stage 31 re-runs the full browser matrix and workflows as part of final acceptance.
