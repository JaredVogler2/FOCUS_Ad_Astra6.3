# FOCUS + Gridiron rebuild — the prompt series

This folder is a complete, ordered series of build prompts. A coding agent with **no prior context** builds the whole
production application — the FOCUS whole-fleet aircraft-manufacturing scheduler, its pre-shift pipeline and dashboards,
the canonical team-shift scoring, and the Gridiron performance league — **from an empty folder**, using only this
repository.

## How to use it

1. Give the agent this repository and say: *"Read `AGENTS.md`, then execute `prompts/00_READ_FIRST.md`, then the
   prompts in order. Do not skip a gate."*
2. Each prompt is one **stage**. A stage is finished only when its **acceptance gate** passes and the agent has updated
   `docs/execution/STATUS.json` and `evidence/<NN>/REPORT.md` in the application it is building.
3. A fresh session resumes from the application's `STATUS.json` and progress file; it never needs chat memory.
4. Reference documents in `docs/reference/` and the SQL data dictionary in `docs/sql/` are **normative**. Prompts point
   to the exact sections to read. When a prompt and a reference document disagree, stop and report both (file and
   line) — do not guess.

## The stages

| # | Prompt | Builds | Needs |
| ---: | --- | --- | --- |
| 00 | [READ FIRST — mission, non-negotiables, how to work](00_READ_FIRST.md) | Progress file, owner requirements register, self-check answers | — |
| 01 | [Program setup, toolchain, execution register, policy registry](01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md) | Repo scaffold, Python 3.12 package, lockfile, CI skeleton, STATUS.json, policy JSON with authority labels | 00 |
| 02 | [Canonical domain, identity, time, money, serialization](02_CANONICAL_DOMAIN.md) | Frozen contracts, deterministic ids, UTC minutes, exact money, canonical JSON + hashing | 01 |
| 03 | [Runtime host, configuration, identity and security baseline](03_RUNTIME_HOST_AND_SECURITY.md) | Flask app factory, settings, identity providers, grants, CSRF, operation registry (OpenAPI/MCP), health | 02 |
| 04 | [SQL Server persistence: schema, migrations, roles, repositories](04_SQL_SERVER_PERSISTENCE.md) | Migration runner, schema install from `sql/ddl`, programmability, grants, SQL + fixture repository protocol | 02, 03 |
| 05 | [Source contracts, discovery and the complete WIP census](05_SOURCE_CONTRACTS_AND_WIP_CENSUS.md) | Readers with explicit projections, schema drift, scope, census reconciliation | 04 |
| 06 | [Source runs, supplemental feeds, admission and planning snapshots](06_SOURCE_RUNS_AND_SNAPSHOTS.md) | Atomic acquisition, landing feeds + receipts, readiness gaps, immutable snapshot + projections | 05 |
| 07 | [Workforce: people, teams, org chart, pools, availability, team inference](07_WORKFORCE_AND_POOLS.md) | SQL team inference, effective assignment, attendance, pure pools, virtual support pools | 06 |
| 08 | [Certifications and eligibility](08_CERTIFICATIONS_AND_ELIGIBILITY.md) | Certs-to-jobs, certs-to-people, eligible people per job (whole-interval), role matching | 06, 07 |
| 09 | [Durations, crew demand and SQL statistics](09_DURATIONS_AND_CREW_DEMAND.md) | Flow standards, TOTAL_MECHANICS, rework P75 elapsed, interval unions, percentiles | 06, 08 |
| 10 | [Calendars, shifts, control-station windows and due dates](10_CALENDARS_SHIFTS_AND_CS_WINDOWS.md) | Line calendars, S1/S2/S3, breaks, DST, no-start cutoff, OT, CS facts, CS744 due, coverage gaps | 06, 09 |
| 11 | [Precedence, rework and parts graph](11_PRECEDENCE_REWORK_AND_PARTS.md) | Typed edges, cycles, in-progress rule, rework injection, part milestones, ETA floors | 06, 08–10 |
| 12 | [Quality inspections, buyoffs and the phase model](12_QUALITY_AND_PHASES.md) | IP 45 total, final 45, parallel buyoffs, AND release, inspector pools, segments | 08–11 |
| 13 | [Duty ledger, travel, capacity, activation and crew selection](13_DUTY_LEDGER_AND_CREW_SELECTION.md) | Per-person ledger, transfers, regular+OT caps, floor(85%·N), full crews, crew preference | 08–12 |
| 14 | [Economics: the late-delivery penalty objective](14_ECONOMIC_OBJECTIVE.md) | Rate file loader, term resolution, exact penalty, comparator, weights, criticality, objective status | 06, 10, 11, 13 |
| 15 | [Whole-fleet scheduler (rich MAX)](15_WHOLE_FLEET_SCHEDULER.md) | Seed, economic redispatch, delay repair, neighborhoods, executable + forecast plans, receipts | 11–14 |
| 16 | [Incumbent defense and delivery commitments](16_COMMITMENTS.md) | Two-attempt task defense (3-day horizon), delivery hysteresis | 13–15 |
| 17 | [Plan repair between full solves and the search budget](17_PLAN_REPAIR_AND_SEARCH_BUDGET.md) | Repair mode, fallback to full solve, budget split, shadow comparison | 15, 16 |
| 18 | [Independent validator and mutation corpus](18_INDEPENDENT_VALIDATOR.md) | V1–V9 + E-checks reconstructed from source, mutation corpus over every path | 06–17 |
| 19 | [Publication, acceptance, frozen goals, read model and dispatch](19_PUBLICATION_AND_DISPATCH.md) | Stage → readback → revalidate → sign → accept → head last; goals with frozen dependency tiers; plan read model; dispatch check | 16, 18 |
| 20 | [Pre-shift pipeline, workers and the 20-minute window](20_PRESHIFT_PIPELINE.md) | Orchestration, leases, outbox, roles, executable-first, status report, CI/CD | 06–19 |
| 21 | [Observations: actuals, plan of record, disruptions and excusals](21_OBSERVATIONS_AND_EXCUSALS.md) | Eight feeds + receipts, lifecycle, D-26 plan of record, claims, reviewed decisions, OOS facts | 19, 20 |
| 22 | [Canonical team-shift scoring, rollups and job outcomes](22_SCORING_AND_ROLLUPS.md) | score.py (D-27), evaluations, pooled rollups (D-25), job records, evidence retention, swap watch and plan executability, guardrail property tests | 21 |
| 23 | [Recognition, XP, badges and progression](23_RECOGNITION_AND_PROGRESSION.md) | Gate recognition (35/5/2), XP streams, badges, levels — supplementary only | 22 |
| 24 | [Gridiron I: league domain, canonical evidence and team ratings](24_GRIDIRON_DOMAIN_AND_RATINGS.md) | League/franchise/roster model, evidence receipts from canonical facts, team ratings | 22, 23 |
| 25 | [Gridiron II: game simulation, weekly worker and persistence](25_GRIDIRON_SIMULATION_AND_LEAGUE.md) | Deterministic game engine, schedule/standings, weekly worker, SQL persistence | 24 |
| 26 | [Web shell, API, identity scopes and commands](26_WEB_SHELL_AND_API.md) | iOS/Classic shell, typed API envelope, scope-before-fetch, commands → 202 worker runs | 19, 22 |
| 27 | [Operational dashboards (17 views)](27_OPERATIONAL_DASHBOARDS.md) | Every view with real states, parity iOS/Classic, accessibility, screenshots | 26 |
| 28 | [Gridiron III: cards, gamecenter and standings UI](28_GRIDIRON_UI.md) | Team cards, policy-gated player cards, drilldowns, gamecenter, standings | 25–27 |
| 29 | [Digital twin, scenarios and grounded explanations](29_TWIN_SCENARIOS_EXPLANATIONS.md) | Twin cells, isolated what-ifs, deterministic + mock/recorded/BCAI explanations | 19, 22, 27 |
| 30 | [Floor simulation, calibration, scale and performance](30_SIMULATION_SCALE_PERFORMANCE.md) | Shift simulator, calibration tools, 51/100/150/300-aircraft benchmarks, optional solver, the scoring lab (phases 0–3) | 15–22 |
| 31 | [Acceptance, release review, deployment and operations](31_ACCEPTANCE_RELEASE_OPERATIONS.md) | All acceptance cases, traceability, review artifacts, deployment, runbooks, monitoring | all |

## Gates between stages

- A stage may start only when every stage it **needs** is at least `fixture_verified` in `STATUS.json`.
- Every stage ends with: its tests green, its acceptance cases (IDs in `docs/reference/13_ACCEPTANCE_CATALOG.md`)
  observed and recorded, the SQL objects it uses installed and exercised on a disposable SQL Server 2022, and an
  honest evidence report (what ran, what was measured, what is blocked and on whom).
- `implemented` ≠ `fixture_verified` ≠ `live_verified`. Never claim a live install, signature, acceptance, deployment or
  review that did not happen.

## The template every prompt follows

```
# Prompt NN — <title>
> Stage NN of 31 · Needs: … · Produces: … · Requirement IDs: C… · Acceptance cases: A…

## 1. Why this stage matters
## 2. Read first (exact files and sections in this repository)
## 3. Inputs you can rely on (from earlier stages)
## 4. Deliverables (modules, functions, tables, CLI commands, endpoints — exact names)
## 5. Rules (numbered, normative MUST / MUST NOT, each tagged with its requirement ID)
## 6. Algorithms and data flow (pseudo-code, formulas, worked examples)
## 7. SQL Server objects (tables/views/procedures used, with docs/sql links)
## 8. Failure behavior and reason codes
## 9. Tests to write (named, GIVEN/WHEN/THEN, mapped to acceptance cases)
## 10. Lessons from the first build (what went wrong and what to do instead)
## 11. Acceptance gate (commands, expected results, evidence to save, STATUS.json update)
## 12. Do not
## 13. Hand-off to the next stage
```

## Writing rules used throughout

- Rules are written as **MUST / MUST NOT / SHOULD** and carry a requirement ID (C01–C70, see
  `docs/reference/13_ACCEPTANCE_CATALOG.md`).
- Every number has a unit and an authority label (`user_requirement`, `owner_decision`, `manual_specified`,
  `fixture_default`, `demo_default`, `open_decision`) from `docs/reference/03_POLICY_REGISTRY.md`. Code reads numbers
  from the policy registry, never from a prompt.
- "Unknown stays unknown": a missing rate, duration, crew size, date, calendar day, requirement or attendance is never
  filled with an average, a median, a default or zero. It is reported by reason code and its cause is worked.
- Exact names (modules, functions, tables, columns, reason codes, CLI flags) are given so that independently written
  stages fit together. Where a name is not given, choose one, record it in the decisions register, and use it
  consistently.
