# Prompt 00 — READ FIRST: mission, non-negotiables, and how to work

> Stage 00 of 31 · Needs: nothing · Produces: `docs/execution/PROGRESS.md`, `docs/execution/STATUS.json`,
> `docs/execution/OWNER_REQUIREMENTS.md`, `docs/execution/DECISIONS.md` (empty register), the self-check answers ·
> Requirement IDs: all (orientation) · Acceptance cases: none (orientation only)

## 1. Why this stage matters

You are about to build, from an empty folder, a production system that plans the work of an aircraft final-assembly
operation three times a day and judges each team's shift against that plan. Its outputs decide which mechanics work on
which aircraft, when an aircraft is expected to deliver, what a late delivery is expected to cost, and how a team's shift
is graded. Mistakes here are expensive and visible: an unsafe plan (an uncertified mechanic, an unreleased part, a
skipped inspection), a plan that silently ignores half the fleet, a cost that looks known but was invented, or a grade
that punishes a team for a missing part. The first build of this system taught many lessons; this series encodes them.
This stage makes sure you understand the system before you write code.

**The system has three jobs. If your build does not do all three, it is not finished.**

1. **Schedule every aircraft with open work, through delivery, at the lowest late-delivery cost, without breaking a
   constraint.** Named crews, certifications held over the whole work interval, pure team/shift pools, per-line
   calendars and shifts, typed precedence, rework, part shortages, quality holds, transfer time and the activation cap —
   shared across the whole fleet. The objective is exact late-delivery dollars, compared lexicographically after
   feasibility and kept commitments. The scheduler is deterministic and rule-based; there is no AI in it.
2. **Run before every shift — three times a day — in at most 20 minutes** from the data cut to the accepted executable
   plan and the dashboard data that shows it. A pipeline gathers, admits, schedules, validates independently, stages,
   reads back, signs, accepts and publishes; the web application only displays what the pipeline published.
3. **Score each team's shift** against the plan published before that shift started, in one formula, with a reviewed
   excusal process so a team is not marked down for causes outside its control. **Gridiron** — a football-league
   presentation of the same canonical facts — makes the results engaging without becoming a second score.

## 2. Read first (in this order, completely)

1. `AGENTS.md` — the brief.
2. `prompts/README.md` — the stages, gates and the template every prompt follows.
3. `docs/reference/00_INDEX.md`, then **every** reference page it lists. These are normative. In particular:
   `05_ECONOMIC_OBJECTIVE.md`, `06_SCHEDULING_CONSTRAINTS.md`, `07_CERTIFICATION_AND_ELIGIBILITY.md`,
   `08_SCORING_AND_PERFORMANCE.md` with `15_SCORING_POLICY_DECISION.md` (what is adopted and what is only proposed), `04_DECISIONS_AND_LESSONS.md`,
   `13_ACCEPTANCE_CATALOG.md`.
4. `docs/sql/00_SCHEMA_GUIDE.md` and `docs/sql/INDEX.md` — every table you will create, and why the schema is generated.
5. `fixtures/` — the owner's rate table (`fixtures/economics/airline_economic_proxy.csv`), the open-order mix and the
   reference policy bundles (`fixtures/policies/`).

Reading needs no approval. Do not start coding in this stage.

## 3. Inputs you can rely on

- This repository is your complete specification. You need no other code, document, conversation or donor application.
- Company data is reached later through documented, read-only source contracts. Until real feeds and credentials exist,
  everything is built and demonstrated on deterministic synthetic fixtures (`docs/reference/14_SYNTHETIC_FIXTURES.md`).
  Missing live feeds never block local building; they are reported as precise readiness gaps.
- A disposable SQL Server 2022 instance for tests (e.g. `mcr.microsoft.com/mssql/server:2022-latest` in a container)
  and Python 3.12. If you cannot start a container, say so in the progress file and use the fixture repository, but do
  not mark any SQL-dependent stage `fixture_verified` until its SQL objects have run on a real engine.

## 4. Deliverables of this stage

Create the application root (default: a new repository/folder `focus-app/`; record the absolute path in
`docs/execution/ROOTS.md`) containing:

| File | Content |
| --- | --- |
| `docs/execution/PROGRESS.md` | The progress file (template in §6.1). Every session starts by reading it and ends by updating it. |
| `docs/execution/STATUS.json` | One entry per stage 00–31 (schema in §6.2), all `not_started` except 00. |
| `docs/execution/OWNER_REQUIREMENTS.md` | The owner's requirements **in the owner's own words, with dates** (copy from `docs/reference/04_DECISIONS_AND_LESSONS.md` and §5.3 below). |
| `docs/execution/DECISIONS.md` | Your decisions register (empty table: id, date, question, decision, alternatives, why, affected files). |
| `docs/execution/SELF_CHECK.md` | Your written answers to §6.3, each citing the reference section it comes from. |

## 5. Rules (normative)

### 5.1 Non-negotiables

1. **Correct first, then complete, then fast** (owner). Constraints, objective and scores before coverage; coverage before speed.
2. **Unknown stays unknown** (C43, C58 and throughout). Never fill a missing rate, duration, crew size, date, calendar
   day, requirement, attendance or completion with an average, median, default or zero. Report counts by reason code and
   work the cause with its owner.
3. **One authority per rule** (D-02). Calendar/shift windows `focus/calendar.py`; eligibility `focus/eligibility.py`;
   graph `focus/data/graph.py`; duty accounting `focus/engine/ledger.py`; economics `focus/economics/`; scoring
   `focus/performance/score.py`. Everything else consumes them. **One score formula**; nothing computes a score in SQL,
   in the browser, in Gridiron or in a second module.
4. **The validator is independent** (C37). It reconstructs every constraint from the immutable snapshot plus the plan;
   it never reads the scheduler's feasibility flags. Zero violations with a required check skipped is a failure.
5. **Forecast is not executable** (D-01 capabilities). Conditional part ETAs, inferred home teams and virtual support
   people may appear only in labeled FORECAST or SCENARIO plans; an EXECUTABLE plan uses confirmed facts and real
   named, rostered, present, qualified people only.
6. **History is immutable.** Accepted plans, frozen goals, events, claims, decisions and evaluations are append-only;
   corrections append; heads move by optimistic version, last.
7. **The fleet is whichever aircraft have open tasks at the cut** (D-32, C46). No list of aircraft, customers or count
   is configured anywhere. Fifty is a planning size, not a limit.
8. **The schema is generated** (C59). Edit `schema/*.yaml` (copied into your app), regenerate, and install on a real
   SQL Server 2022 in CI. Never hand-edit generated DDL or the data dictionary.
9. **Security by construction.** Scope before fetch; server-owned grants; least-privilege SQL roles (the app principal
   never stages, signs or accepts); secrets only from the environment or a secret store; no personal data in logs,
   explanations, prompts, evidence files or public artifacts.
10. **Honesty.** Never claim an install, signature, acceptance, deployment or review that did not happen. `implemented`
    ≠ `fixture_verified` ≠ `live_verified`. When the code and a document disagree, report both with file and line and
    change nothing until the owner decides.
11. **No donor code.** The first build is described in `docs/reference/04_DECISIONS_AND_LESSONS.md` so you can avoid its
    mistakes; do not try to obtain or copy it.

### 5.2 How to work, every session

1. Read `PROGRESS.md` and `STATUS.json`. Resume the earliest stage that is not `fixture_verified` and whose needs are met.
2. Re-read the stage prompt and the reference sections it cites.
3. Write the tests named in the prompt's §9 first, from the reference documents' expected values (not from your code).
4. Implement until the tests pass; then run the stage's acceptance gate (§11 of the prompt) exactly.
5. Save evidence in `evidence/<NN>/REPORT.md`: changed paths, commands with their output summaries, acceptance case IDs
   with expected and observed values, hashes of policy/snapshot/plan artifacts used, remaining gaps (fixture vs live).
6. Update `STATUS.json` and `PROGRESS.md` (done, measured, blocked and on whom). Commit with a message naming the stage.

### 5.3 The owner's requirements in the owner's words (record them verbatim)

| Date | Ref | Words |
| --- | --- | --- |
| 2026-10-31 | OD-01 | TOTAL_MECHANICS is the number of mechanics that must be on the job at once to work it. |
| 2026-11-01 | D-22, D-23 | The pipeline publishes the executable plan first; dashboards read small precomputed data, never the whole plan. |
| 2026-11-02 | OD-06 | The delivery due date is the planned unload at control station 744 plus a 2-day grace, as a whole local day. |
| 2026-11-02 | D-26 | Each shift is scored against its own plan, the one accepted before the shift starts (the rebuild reads "accepted" as *finalized*: published with the head moved). "Adherence is job identity, not timing." |
| 2026-11-02 | D-25 | Performance for any team, superintendent or the business unit over any period; keep the jobs behind each score; per-unit evidence 90 days. |
| 2026-11-10 | D-27 | "The teams should get credit because they burned energy getting the work done, but it shouldn't be as rewarded as working the right jobs. If they aren't rewarded they would rather sit stagnant than work ahead, and that isn't acceptable." Extra work earns 80%. |
| 2026-11-10 | D-28 | "The scheduling is for production prior to each shift to set the plan. The data gathering and scheduling and dashboard should be ready to go within 20 minutes." |
| 2026-11-10 | D-29 | "Criticality should be a function of how critical that job is toward the objective function of global minimization of penalty costs." |
| 2026-11-11 | D-31 | "Column should be 'daily_airline_economic_proxy_usd' for daily lateness penalty cost." "Assume deliveries are 744 unload + 2 days." "No cap on penalty costs." "Lateness begins at 744 unload plus 2 days." |
| 2026-11-11 | D-32 | "a dynamic 50 aircraft only depending on what tasks are open … a schedule derived a year from now will be different from the 50 aircraft of a schedule made today." |
| (this rebuild) | — | Production-grade, world-class application for aircraft manufacturing systems; Gridiron incorporated; SQL Server tables and columns fully documented, including certs-to-jobs, certs-to-people and eligible people per job. |

### 5.4 What production-grade means in this series

| Quality | Concretely |
| --- | --- |
| Correctness | Every rule has one authority, named tests with expected values from the reference docs, and an independent validator. |
| Integrity | Canonical bytes, SHA-256 content hashes, signed acceptance, immutable history, idempotent replays, optimistic heads. |
| Reliability | Durable step receipts, leases with takeover, outbox, crash recovery at every protocol boundary, honest degraded states. |
| Performance | The 20-minute window met at the planning size with headroom; the improvement search gets measurable time (C66). |
| Security | Scoped reads, CSRF/idempotency/version on commands, least-privilege roles tested positively and negatively, no secrets in code. |
| Observability | Pipeline status with `objective`, `readiness_gaps`, `criticality`, `window`; structured logs without personal data; alerts. |
| Accessibility | WCAG 2.2 AA, keyboard, reduced motion, 375/390/tablet/desktop layouts, contrast measured on real colors. |
| Auditability | Every number traces to evidence ids; every decision is recorded; every correction appends. |
| Maintainability | Generated schema, operation registry → routes/OpenAPI/MCP, policy registry with authority labels, no hard-coded constants. |

## 6. Templates and the self-check

### 6.1 `PROGRESS.md` template

```markdown
# Progress
## Current stage: NN — <title> (status)
## Last session (<date>)
- Done:
- Measured: (commands, timings, counts)
- Blocked (on whom):
- Next:
## Open questions for the owner (id, question, default in force)
## Deviations from the specification (none without an entry in DECISIONS.md)
```

### 6.2 `STATUS.json` schema

```json
{
  "schema_version": 1,
  "app_root": "<absolute path>",
  "spec_repository_commit": "<commit of this specification repository>",
  "stages": {
    "00": {"title": "READ FIRST", "status": "fixture_verified", "fixture_verified": true, "live_verified": false,
            "changed_paths": [], "interfaces": [], "case_results": [], "commands": [],
            "evidence": ["evidence/00/REPORT.md"], "remaining_gaps": []}
  }
}
```

Statuses: `not_started`, `in_progress`, `implemented`, `fixture_verified`, `live_verified`, `blocked_live`.
`case_results` entries: `{"case": "A57", "expected": "50.0", "observed": "50.0", "pass": true, "evidence": "..."}`.

### 6.3 Self-check — answer each in `SELF_CHECK.md`, citing the section you used

1. In what order are two candidate schedules compared, and where does money come in that order? What extra rule applies
   when two candidates leave *different* aircraft with unknown cost? (`05` §5)
2. What makes an aircraft's cost unknown, and what does the scheduler do with an unknown cost? (`05` §3, §9)
3. How is the due instant computed for an aircraft whose CS744 unload date is 2026-03-08, and what does one minute of
   lateness cost at $58,282.43/day? (`05` §4, A74)
4. A team was expected to do 900 minutes, did 720 planned and 80 extra. What is its score, and why? What if one planned
   100-minute job was started out of sequence by choice? (`08`, A84)
5. Which plan is a shift scored against, and what happens to a job finished just before the shift starts? (`08`, A82, A83)
6. A job requires certifications A AND B. Three people: A-only, B-only, A+B+C. Who can be on the crew, and why can the
   first two not combine? What if A+B+C's B expires halfway through the work? (`07`, A12, A13)
7. A pool has 10 admitted people; how many distinct people may be activated? With 2? With 1? (`06`, A37)
8. What does the web application read, and what does it never read? (`02`, C56)
9. What is the difference between a FORECAST and an EXECUTABLE plan, and which one decides delivery dates and costs? (`05` §7)
10. What may Gridiron read, what may it never do, and what happens to player cards in live mode? (`12`, C61–C63)
11. Name three defects of the first build that this series prevents, and the mechanism that prevents each. (`04`)
12. What must every pipeline run report, and how do you know the cost objective actually steered the plan? (`05` §9)

## 7. SQL Server objects

None created in this stage. Read `docs/sql/00_SCHEMA_GUIDE.md` §1–§9 and skim every dictionary page so that later
names are familiar.

## 8. Failure behavior

If any reference page is missing, unreadable or contradicts another, stop and record the conflict (both files and
lines) in `PROGRESS.md` under *Open questions*; do not guess. Continue with the parts that are unambiguous.

## 9. Tests to write

None in this stage. Your self-check answers are reviewed against the reference pages; any wrong answer means re-reading
before stage 01.

## 10. Lessons from the first build

- The first build's specification was one 287 KB file of dense shorthand; agents skimmed it and missed rules. Read the
  reference pages completely.
- Its migrations were never executed; ten latent schema defects survived until review. Every SQL object here runs on a
  real engine before it is called done.
- Owner decisions changed the scoring formula, the due date, the rate source and the plan of record **after** the first
  build. The reference pages already contain them; do not reintroduce the superseded rules from memory or from older
  material (`04_DECISIONS_AND_LESSONS.md` lists what is superseded).
- A run once published a plan that never compared a dollar. Read `05` §9 until you can explain how that happens.

## 11. Acceptance gate

- [ ] The five files of §4 exist; `STATUS.json` validates against §6.2 and lists stages 00–31.
- [ ] `SELF_CHECK.md` answers all twelve questions with citations; the answers to Q3 (due 2026-03-11T04:00Z;
      5,828,243/1,440 cents per minute), Q4 (87.1, then 86.0) and Q7 (8, 1, 0) are exactly right.
- [ ] `OWNER_REQUIREMENTS.md` holds §5.3 verbatim.
- [ ] Stage 00 marked `fixture_verified` with `evidence/00/REPORT.md` listing what was read.

## 12. Do not

- Do not write application code in this stage.
- Do not treat any number in a prompt as a constant to hard-code; constants come from the policy registry.
- Do not seek, request or copy the first build's code.
- Do not invent owner approval for anything listed as open in `04_DECISIONS_AND_LESSONS.md`.

## 13. Hand-off

Stage 01 expects the application root, `ROOTS.md`, `PROGRESS.md`, `STATUS.json`, `OWNER_REQUIREMENTS.md` and
`DECISIONS.md` to exist, and your self-check to be complete.
