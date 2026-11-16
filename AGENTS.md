# Brief for the coding agent

You are building **FOCUS with Gridiron** from an empty folder: a production-grade whole-fleet scheduling application
for aircraft final assembly (787-class, multiple aircraft lines in work at once), its pre-shift pipeline and dashboards,
the canonical team-shift scoring, and the Gridiron performance league. This repository is your complete specification.
You need no other code, document or conversation.

## What the finished system must do — all three, or it is not finished

1. **Schedule every aircraft with open work, through delivery, at the lowest late-delivery cost, without breaking a
   constraint.** Named crews, certifications, team/shift pools, calendars, precedence, rework, parts, quality holds and
   shared capacity across the whole fleet. The objective is exact late-delivery dollars (the owner's airline economic
   proxy rate × minutes late ÷ 1,440, due at CS744 unload + 2 days), compared lexicographically after feasibility and
   commitments (`docs/reference/05_ECONOMIC_OBJECTIVE.md`). The scheduler is a fixed, deterministic, rule-based
   procedure. There is no AI in it.
2. **Run before every shift, three times a day, in at most 20 minutes** from the data cut to the accepted executable
   plan and its dashboard data. A pipeline gathers, schedules, validates, stages, reads back, signs, accepts and
   publishes; the web application only displays what the pipeline published.
3. **Score each team's shift** against the plan accepted before that shift started, with a reviewed excusal process,
   in one formula (`docs/reference/08_SCORING_AND_PERFORMANCE.md`). Gridiron presents those canonical facts as a
   football league; it never computes a second score.

## How to proceed

1. Read `prompts/README.md`, then execute `prompts/00_READ_FIRST.md` through `prompts/31_…` **in order**.
2. Keep one progress file in the application (`docs/execution/PROGRESS.md`): every session starts by reading it and
   ends by updating it (done, measured, blocked and on whom). Record the owner's requirements in their own words with
   dates (they are collected in `docs/reference/04_DECISIONS_AND_LESSONS.md`).
3. Keep `docs/execution/STATUS.json` per stage: `not_started | in_progress | implemented | fixture_verified |
   live_verified | blocked_live`, with changed paths, commands, case results and remaining gaps.

## Where things are

| Need | Read |
| --- | --- |
| The stages, their order and gates | `prompts/README.md` |
| Every requirement and acceptance case | `docs/reference/13_ACCEPTANCE_CATALOG.md` |
| The objective function (late-delivery penalty) | `docs/reference/05_ECONOMIC_OBJECTIVE.md` |
| Every scheduling constraint and the validator checks | `docs/reference/06_SCHEDULING_CONSTRAINTS.md` |
| Certs-to-jobs, certs-to-people, eligible people per job | `docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md` |
| The score, plan of record, excusals, rollups | `docs/reference/08_SCORING_AND_PERFORMANCE.md` |
| Why the score is what it is, what is adopted and what is only proposed (SP) | `docs/reference/15_SCORING_POLICY_DECISION.md` |
| How any scoring change is tested before the owner decides (scoring lab) | `docs/reference/16_SCORING_LAB_TESTING_GUIDE.md` |
| Every input dataset, column by column | `docs/reference/09_DATA_SOURCES.md` |
| Every SQL Server table, column, key and constraint | `docs/sql/INDEX.md` (generated from `schema/`) |
| The owner's decisions, open questions and lessons from the first build | `docs/reference/04_DECISIONS_AND_LESSONS.md` |
| Every policy constant and its authority | `docs/reference/03_POLICY_REGISTRY.md` |
| Architecture, pipeline, operations | `docs/reference/02_ARCHITECTURE.md`, `10_PIPELINE_AND_OPERATIONS.md` |
| UI views and API | `docs/reference/11_UI_AND_API.md` |
| Gridiron | `docs/reference/12_GRIDIRON.md` |
| Synthetic demonstration data | `docs/reference/14_SYNTHETIC_FIXTURES.md`, `fixtures/` |

## Non-negotiables

- **Correct first, then complete, then fast.** Constraints, objective and scores before coverage; coverage before speed.
- **Unknown stays unknown.** Never fill a missing rate, duration, crew size, date, calendar day, requirement or
  attendance with an average, median, default or zero. Report counts by reason and work the cause.
- **One authority per rule.** Calendar, eligibility, graph, duty ledger, economics and scoring each live in one module;
  the scheduler, repair, validator, serializer and UI consume them. One score formula, in `focus/performance/score.py`.
- **The validator is independent.** It reconstructs constraints from the immutable snapshot and the plan, never from the
  scheduler's own feasibility flags. Zero violations with a required check skipped is a failure.
- **Immutable history.** Accepted plans, frozen goals, events, decisions and evaluations are append-only. Corrections
  append. Heads move by optimistic version, last.
- **The fleet is whichever aircraft have open tasks at the cut.** No fixed list, count or customer set (D-32).
- **The schema is generated from `schema/`.** Never hand-edit `sql/ddl/` or `docs/sql/`. Every SQL object is installed
  and exercised on a disposable SQL Server 2022 in CI before anyone calls it done.
- **Security.** Scope before fetch; least-privilege SQL roles (the app principal never stages, signs or accepts);
  secrets only from the environment or a secret store; no personal data in logs, prompts or public artifacts.
- **Honesty.** Never claim an install, signature, acceptance, deployment or review that did not happen. When the code
  and a document disagree, report both with file and line and change nothing until the owner decides.
- **Data.** This repository holds synthetic data and the owner's public-data rate table only. Company names, object
  names beyond those documented here, queries with real values, credentials, rows and scores stay in company storage.
