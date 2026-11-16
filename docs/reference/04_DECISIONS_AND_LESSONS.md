# 04 — Decisions, open questions and lessons learned

> **Status: normative register.** It carries forward every decision of the first FOCUS build (D-01 … D-32), every
> semantic gap (OD-01 … OD-21), every item of the first build's decision playbook (DEC-00 … DEC-35, plus the rebuild's
> DEC-36 … DEC-39), the decisions taken for this rebuild (R-01 … R-16, D-33), the lessons the first build, its investigation and this rebuild's own verification
> taught (L-01 … L-57), the defects its reviews found, the questions still waiting for the owner, and the register of
> conflicts between the first build's documents with the resolution this rebuild adopts. **A decision recorded here is
> not reopened without the owner.** When code and a document disagree, report both with file and line and change nothing
> until the owner says which is right.

## 0. How to use this register

### 0.1 Authority labels (every policy value carries one; `docs/reference/03_POLICY_REGISTRY.md`)

| Label | Meaning |
| --- | --- |
| `user_requirement` | A constant the owner specified for the product (e.g. 430/430/340 regular minutes, floor(85%·N), 45 + 45 QA minutes). Never changed by code; not re-approved. |
| `owner_decision` | A live semantic the owner has decided; its `ref` names the decision and date (e.g. OD-01, OD-06, D-27 weights, D-28 budget, D-31 rate). |
| `manual_specified` | A value the original specification fixes explicitly. |
| `fixture_default` | An explicit demonstration choice, valid in fixture mode only. |
| `demo_default` | A proposed grading/recognition demonstration value — never an approved labor grade. |
| `open_decision` | A live semantic with no owner decision yet. The fixture value is recorded; in live mode the gap is reported in every snapshot by its OD id and the affected work is withheld exactly as §3 says. Never relabel `open_decision` → `owner_decision` without the owner: that label is the switch that lets an unconfirmed meaning drive live executable plans. |

### 0.2 The owner's standing instruction (first build's playbook)

"Proceed with the recommendation now where no data is needed. Make the data-dependent decisions once real data is wired,
using the rules below. The few decisions marked **OWNER** need the owner's sign-off even so: prepare the evidence, build
the change behind a switch, and ask." Authority levels: **ENGINEERING** = decide and implement now; **DATA** = decide from
the stated rule once real data is wired, default until then; **OWNER** = prepare evidence and a recommendation, implement
behind a switch that is off, the owner signs. When a data rule is ambiguous, take the safer option — the one that
withholds work from EXECUTABLE plans or scores UNKNOWN rather than guessing.

### 0.3 Guardrails that apply to every decision

| Guardrail | Rule |
| --- | --- |
| Reading needs no approval | Read the whole repository, run tests and read-only commands freely; approval is for writes and OWNER decisions. |
| Confidentiality | The public repository holds synthetic data and the owner's public-data rate table only. Real system names beyond those documented, query text with values, mappings, credentials, rows, team scores and calibration outputs stay in company storage. |
| No unauthorized writes | Never install migrations, apply grants, publish live plans or enable dispatch without the authorized installer and the owner's approvals. |
| Unknown stays unknown | "Never fill a missing rate, duration, crew size, date or calendar day with an average, a median, a neighbor's value or a default. A known number built on a guess is wrong and looks right." Count affected rows by reason; a fallback is an owner decision recorded with its label. |
| Never self-approve the OFFICIAL score policy | `score.policy_status` stays DEMONSTRATION until the owner's receipt exists (OD-16); personal grades stay disabled. |
| Policy changes change the policy hash | Any edit makes period rollups spanning it `MIXED_POLICY`. Batch policy decisions and apply them at a period boundary (Monday 00:00 site time, or a month start). |
| One canonical formula | Scores only from `focus/performance/score.py`. A scoring change updates code, simulation, reference views, docs and tests in one change. |
| Report honestly | Never claim an install, a signature, an acceptance, a deployment or a review that did not happen. |

### 0.4 Recording a new decision

Next free number is **D-34** (the first build's playbook text that says "record as D-27/D-28" is stale — those numbers
were taken by owner decisions). Template:

```
- **D-NN <title> (<date>, <authority: engineering | data | owner>).**
  - Decision: …
  - Evidence: … (company values stay in company storage)
  - Rule applied: DEC-xx …
  - Changes: files, policy keys old → new, migration version
  - Tests: …
  - Revisit when: …
```

An OD becomes decided only when the owner confirms: set the policy value with evidence in `ref`, set its authority to
`owner_decision`, move the item from `open_decisions` to `decided_decisions` (`id`, `topic`, `decision`, `decided_by`,
`decided_on`, `policy_key`), update the policy-config test and the data reference pages, apply at a period boundary.

## 1. Capabilities — four products kept apart

| Capability | Allowed inputs | Never allowed |
| --- | --- | --- |
| Complete inventory | Every census job, including blocked, quarantined and excluded jobs, each with a reason | Silent exclusion; a fixed line cap |
| `FORECAST` plan | Conditional part ETAs (precision-aware floors), virtual MHE/PSC/TST support pools (10 synthetic people per team/shift), inferred nominal availability — every such fact labeled conditional | Claiming a part is received or a named mechanic is present |
| `SCENARIO` plan | As forecast, inside an isolated namespace copied from an immutable snapshot | Writing source/plan heads, goals, commitments, actuals or official grades |
| `EXECUTABLE` plan | Real named people with admitted roster/attendance availability, confirmed part releases, known requirements, sourced QA hold locations | Synthetic or virtual people; conditional ETAs; unknown requirement census |
| Current dispatch | An accepted EXECUTABLE plan rechecked against current certs, attendance, graph, QA, parts, calendar, CS and source freshness | Treating a stale accepted plan as executable |

Inferred home team is nominal forecast evidence, never current attendance. A conditional ETA is never physical receipt.

## 2. First-build decisions D-01 … D-32 (carried forward; superseded parts marked)

- **D-01 One package, one host.** One installable `focus` package (Python 3.12) and one Flask app built by
  `create_app(settings, repositories, clock)`. Importing it is side-effect free: no database, acquisition, file write,
  solver or port action. *Kept.*
- **D-02 One rule authority per concern.** Calendar/shift windows in `focus/calendar.py`, eligibility in
  `focus/eligibility.py`, graph in `focus/data/graph.py`, duty accounting in `focus/engine/ledger.py`, economics in
  `focus/economics/`, scoring in `focus/performance/score.py`. The optimizer, repair, validator, serializer and UI consume
  them; none re-implements a rule with different units. *Kept.*
- **D-03 Independent validator.** `focus/validation/` reconstructs duty, crews, windows, graph releases and parts floors
  from the immutable snapshot plus the candidate's assignments; it never reads optimizer feasibility flags or
  candidate-declared hashes; it shares only the pure rule authorities and re-implements duty reconstruction separately.
  *Kept.*
- **D-04 Integer UTC minutes inside the engine.** Contracts carry aware UTC datetimes (half-open); the engine converts
  once to integer minutes since the epoch; DST is handled by actual instants, never by a packed day; source timestamps
  with seconds become "not before" floors by ceiling to the minute. *Kept.*
- **D-05 Exact money.** Integer cents or `Fraction` cents; floats are never an authority; a decimal daily rate that
  converts to a fractional cent stays an exact rational. *Kept.*
- **D-06 Canonical JSON.** UTF-8, sorted keys, compact separators, `allow_nan=False`; decimals as strings, fractions as
  `{num, den}`, dates ISO, datetimes RFC 3339 UTC with preserved precision; decoding rejects duplicate keys, unknown fields
  and non-finite numbers; hashes cover the canonical payload excluding its own hash/signature. *Kept; extended by R-04
  (deterministic ids) and by the rule that SQL never converts JSON `nvarchar` to `varbinary` (UTF-16).*
- **D-07 Lossless identity.** `JobKey(site, program, line, native_id, revision, operation, effectivity)` keeps native text
  byte for byte; transport ids are SHA-256 digests mapped reversibly in the snapshot index; construction rejects
  collisions; the same SOI on two lines or in two revisions gives two keys. *Kept.*
- **D-08 Phases.** Each job expands into typed phases: WORK segments, IP_QA holds, FINAL_QA, OTHER_BUYOFF branches and a
  zero-work RELEASE (AND) milestone; successors depend on RELEASE; work longer than `duration.max_segment_minutes` (240)
  is split into chained segments that sum back to the parent's elapsed time and standard effort. *Kept.*
- **D-09 Duty ledger with derived transfers.** The ledger stores anchor duties (WORK/WAIT/TOOL/OTHER/carry-in) per
  person; TRAVEL is derived from each consecutive anchor pair inside a shift; insert, remove and swap re-derive both
  neighbors; a failed mutation leaves nothing behind. *Kept.*
- **D-10 Rich MAX = list scheduling + exact-cost local search.** Neutral named seed = serial schedule generation over
  the ready frontier (committed first, then critical-path urgency, then FIFO availability, then stable key);
  `EconomicsRegistry.derive_priority_weights` reorders dispatch; delay repair, continuity and bounded neighborhoods are
  kept only when the exact complete-fleet lexicographic comparison improves and the independent validator passes;
  `global_optimality_proven` is always false for the heuristic. *Kept; comparator order per R-09.*
- **D-11 Fixture repository = the same protocol as SQL.** `fixtures/runtime/<scenario>/` stores canonical immutable
  envelopes with atomic writes, idempotency indexes, scoped lock directories and versioned heads written last; the SQL
  repository implements the same interface; production never falls back to fixture storage. *Kept; R-02 makes SQL the
  system of record and tests both.*
- **D-12 Test signing keys are fixture-only.** HMAC-SHA256 with domain separation `FOCUS_PLAN_V1\0`; a fixture key id
  starts with `TEST-` and cannot accept an executable live plan. *Kept; the read-model manifest is signed under
  `FOCUS_DISPLAY_V1`.*
- **D-13 Operation registry.** `focus/web/operations.py` declares every API operation once; Flask routes,
  `/api/v1/openapi.json` (OpenAPI 3.1) and the MCP catalog are generated from it; reads are safe idempotent GETs;
  commands are POSTs requiring trusted scope, CSRF token, idempotency key and expected version, returning `202` with a
  worker run id. *Kept.*
- **D-14 Hosting.** Posit Connect first, then VMware Tanzu; WSGI entrypoint `app:app`; prefix-safe URLs
  (`request.script_root` + `<meta name="focus-base">`); identity providers `fixture` (visibly labeled demo login),
  `posit_connect` (trusted `RStudio-Connect-Credentials` header) and `trusted_header` (Tanzu SSO / oauth2-proxy header
  named by `FOCUS_TRUSTED_USER_HEADER`); grants always server-owned (`FOCUS_GRANTS_JSON`); `$PORT` and `VCAP_SERVICES`
  read only by `focus/config.py`. *Kept.*
- **D-15 Python 3.12.** Development, lock and test interpreter CPython 3.12; `requires-python = ">=3.12"`. *Kept.*
- **D-16 Performance semantics.** Bands apply to the displayed one-decimal score, rounded once after every sum; planned
  OOS work keeps its frozen XP (the OOS charge lives once, in O: "no second charge in bonus/XP"); off-plan output never
  earns XP. *Kept.* **Superseded parts:** "B0 comes from the first accepted executable plan of each obligation day" and
  "a completion credits … then early" — replaced by D-26 (per-shift plan of record; never early).
- **D-17 Scoped canonical API.** Reads load the admitted snapshot read-only and end-to-end verified accepted plans;
  explicit team/person parameters are checked against server-owned scope before any read; people outside scope are
  redacted; a job or goal outside scope is "not found"; cost and contract terms need an economics grant (`manager`,
  `scenario_planner`) or are withheld as null with `ECONOMICS_RESTRICTED`, never zero; caches hold only content-addressed
  objects; commands store server-derived authority under `_server` and reject unknown fields; amendments use the goal's
  amendment count as the optimistic version and excusal decisions its decision count; knowledge time is the clock, never
  before the latest collected observations. *Kept; reads now come from the plan read model (R-05).*
- **D-18 Operational views and scenarios.** One dispatch rule (`publication.dispatch.assess_action`) shared by the Team
  Lead ranking and the dispatch check (only `dispatch_check` records repair requests); one amendment rule
  (`performance.amendments.assess_addition`); scenarios copy the admitted snapshot into their own namespace with typed,
  allowlisted changes and run baseline and changed copy through the same optimizer and validator with purpose SCENARIO;
  publication refuses SCENARIO candidates (`PURPOSE_NOT_PUBLISHABLE`); `demo-run` is idempotent (a rerun leaves the
  runtime byte-identical); incumbent heads only move forward in acceptance time; views render into detached containers so
  overlapping navigations never interleave. *Kept.*
- **D-19 Twin, scenario completion and grounded explanations.** Twin cells keyed by source run, accepted plans, policy and
  evaluation revision plus team, shift start date, shift number and line, with separate observed/planned/forecast/unknown
  layers and reconciliation checks returned with every response (a failed check makes the twin unknown); scenario changes
  include `travel_minutes` and `task_priority` (refused for EXECUTABLE and FORECAST); cooperative cancellation; one
  ranking shared by Team Lead and explanations; explanation pipeline = deterministic candidates → privacy-minimized fact
  rows → data-only versioned prompt → provider (none/mock/recorded/BCAI) → strict validation of schema, every claim and
  every narrative word → immutable record; any failure returns the complete deterministic explanation in unchanged rank.
  *Kept; twin cells precomputed (`focus.TwinCell`).*
- **D-20 Complete-scope scale and the optional solver.** Scale shortcuts must be exact (never prune the only feasible
  rare-role crew), each pinned by tests to the rule it replaces; outputs verified identical at 51 and 150 aircraft; the
  CP-SAT stage solves a pooled relaxation and only **proposes job orders** judged by the same named decoder, validator and
  exact comparison; off by default (`solver.enabled`, `FOCUS_SOLVER_ENABLED`); bounded by wall clock, probes, memory, one
  seeded worker and cancellation; `global_optimality_proven` stays false; benchmarks run each size in its own process.
  *Kept.*
- **D-21 Migrations, roles, pipeline and retention.** One versioned migration set with checksums, lint, plan against the
  catalog, one transaction per version under an application lock, rollback only of the latest data-free version, live
  apply only with an installer subject plus the reviewed manifest SHA-256; query files stay authorities (run as
  parameterized batches, never copied into procedures); roles app/source/stager/signer/evaluator/observation
  producer/retention with separation of duties (only the signer accepts, only the stager stages and reads back, only the
  source worker promotes, the app reader executes nothing; the installer is a DBA); pipeline steps durable, needs-gated,
  optimistic leases with expiry takeover, at most three attempts, exactly one outbox event per completed step;
  `publish(until="readback")` splits stager from signer; retention never deletes except the two owner-directed
  exceptions (display caches, D-24; per-unit evaluation evidence after 90 days, D-25). *Kept; R-02/R-06/R-13 fix how.*
- **D-22 Shift-cycle speed (owner, 2026-11-01).** Publish the executable plan first; the forecast follows on the same
  admitted snapshot so dispatch never waits; pipelines repair the accepted plan between daily full solves (`planning.*`,
  default `auto`): a repair keeps each accepted placement whose slot and crew still hold, re-places the rest over the whole
  horizon and redispatches by cost of delay; FINAL validation gates it; a failed or impossible repair falls back to the full
  solve; each scheduled full solve records how far the repair would have landed. *Kept.*
- **D-23 Display package (owner, 2026-11-01).** The web reads small, partitioned display data that the pipeline publishes
  and never loads a snapshot or decodes a plan artifact; the signer writes each plan's display data and signs its manifest
  (`FOCUS_DISPLAY_V1`) before the plan head moves. *Kept in intent; implemented as the SQL plan read model with a signed
  projection manifest (R-05).*
- **D-24 Display retention (owner, 2026-11-02).** Display data is deleted once nothing reads it — it is a cache rebuilt from
  records kept forever and must hash to its (signed) manifest; manifests, receipts and candidate digests are never deleted;
  kept whole: current packages, any package that can still become current, and every package of a head that moved less
  than the grace period ago (60 minutes); kept forever: each accepted plan's summary and goals. Without it every shift
  added up to 5.9 GB at 50 aircraft. *Kept for read-model rows (lifecycle `mutable_projection`).*
- **D-25 Performance over any period, and the jobs behind each score (owner, 2026-11-02).** One light row per team-shift
  with the canonical components (seven since D-27, with Uc) and the superintendent as of the shift (fixed at first write;
  `UNASSIGNED` when none); any group (team, superintendent, business unit) over any period (shift, day, ISO week, rolling
  30 days, month, quarter, year, custom ≤ 400 days) by summing components and applying the formula once; strict official
  result with a labeled partial; team spread with target 80; the jobs behind each score kept for good (~107 per team-shift
  at 50 aircraft, < 0.2 GB/year); per-unit evidence (~58 KB per team-shift) deleted after the owner's 90 days only once the
  job record carries the current evaluation (views say `DETAILS_EXPIRED`). *Kept.*
- **D-26 Each shift is scored against its own plan (owner, 2026-11-02).** A team-shift's goal of record is the last
  EXECUTABLE plan covering the day accepted at or before the shift starts; if none, the first accepted plan covering the
  day stands in (the rebuild reads "accepted" as *finalized* — head moved, recorded in `focus.PlanHeadHistory` — because
  an accepted plan whose read model never finalized was never visible to the floor); later plans are proposals; adherence is job identity, not timing; no early credit;
  `DONE_BEFORE_SHIFT` for whole-phase completions verified before the shift start (in B0, counts in E, never earned twice);
  amendments only during the shift; late events captured after the fact (scores computed once the window and overtime
  close, revised when data arrives late). Measured: plan-following work counted off-plan 2,335 → 0 spm; predecessor-
  blocked misses 16,800 → 635 spm; mean team-shift score 98.6 → 99.8. *Kept.*
- **D-27 Extra work earns credit, below the same planned work (owner, 2026-11-10).** A = min(1, (Cp + Uc)/D),
  H = min(1, Cp/D), base = 100(0.80·A + 0.20·H), the OOS charge and clamp unchanged; Uc = every verified off-plan
  completion except work started out of sequence by choice (an unclassified violation makes the credit unknown); a missed
  planned unit costs points on its own; `NO_REASON_ON_RECORD` is information only; one shift's score stops at 100, extra
  minutes count in pooled periods; weights 0.80/0.20 labeled `owner_decision`. Supersedes the manual's `H = Cp/(Cp+U)`
  and 70/30 split (examples become B200/Cp100 → 50; B200/Cp100/U100 → 90; pooled D400/Cp200 + D100/Cp100 → 60).
  The owner accepted the swap risk (DEC-20 watches it). *Kept.*
- **D-28 The pre-shift run takes 20 minutes at most (owner, 2026-11-10).** "The data gathering and scheduling and
  dashboard should be ready to go within 20 minutes." Measured from the data cut (the source run's cutoff) to the end of
  executable acceptance, which also writes the dashboard data; staging at the cut counts, a preload before the cut does
  not; the forecast is outside the window; the report gives minutes, within-budget, seconds per step and `late`; test
  suites run on merge requests and the default branch, and live runs use only code from a protected ref
  (`FOCUS_LIVE_VERIFY=full` restores suites in every run). *Kept.*
- **D-29 A job's criticality comes from the cost objective (owner, 2026-11-10).** Criticality = the modeled cost of one
  more day late for the job's aircraft in the accepted forecast, as a share of the fleet's highest (0–1); states LATE,
  ON_TIME, PAST_DUE, FINISH_UNKNOWN, NO_RATE_OR_DUE_DATE, NO_OPEN_WORK; reported only — no plan, goal or score reads it
  (DEC-31). *Kept; `docs/reference/05_ECONOMIC_OBJECTIVE.md` §8.*
- **D-30 A run says what kept it from optimizing cost (engineering, 2026-11-10).** Every pipeline status reports
  `objective` (per plan), `readiness_gaps`, `criticality` and `window`; admission reports `CALENDAR_NO_DAYS_LEFT` and
  `CALENDAR_ENDS_BEFORE_DUE`; `tools/build_economics_rows.py` lists unpriced aircraft and exits 2; no estimate fills a
  missing value. *Kept.*
- **D-31 The daily late-delivery rate is the airline economic proxy (owner, 2026-11-11).** Column
  `daily_airline_economic_proxy_usd` of the owner's rate table ($39,010.36–$84,372.07/day; 94 rows, 63 airlines); lateness
  begins at CS744 planned unload + 2 days (end of that local day); no other grace; no cap (`economics.cap_policy =
  EXPLICIT_ONLY`); rates are ASSUMED planning values, never contract liability; pairs the table lacks stay unpriced and
  listed (DEC-35). *Kept; `05_ECONOMIC_OBJECTIVE.md`.*
- **D-32 The fleet is whichever aircraft have open tasks (owner, 2026-11-11).** No list of aircraft, customers or count is
  fixed; 50 is a planning size; nothing is tuned to one fleet. *Kept.*
- **D-33 Recognition values for amendment units and zero-value stream events (rebuild, 2026-11-15, engineering).**
  - Decision: an amendment unit (added during its shift, so absent from the published goal) earns its base recognition
    (frozen added standard person-minutes ÷ `recognition.base_divisor`) and **no** gate bonus (`GATE_NOT_FROZEN_FOR_AMENDMENT`),
    because no behind factor was frozen for it; `dependency_unlocked`, `commitment_kept`, `excusal_decided` and
    `badge_earned` carry 0 XP and are listed in `xp.zero_value_events` (recognition, not points).
  - Evidence: the first build valued only goal units and named no value for the other stream types; inventing a value
    would be a code constant (forbidden by S14).
  - Rule applied: DEC-xx none; authority `demo_default` (not an owner decision; recognition never changes a score).
  - Changes: `grading-demo-v1` key `xp.zero_value_events` (new); prompt 23 rules 13 and 16.
  - Tests: `test_amendment_unit_earns_base_without_gate_bonus` (A62); `test_zero_value_events_carry_no_xp`.
  - Revisit when: the owner values any of these events — a new grading revision with a value key.
  *Rebuild default; the owner may overrule.*

## 3. Semantic gaps OD-01 … OD-21

In live mode every OD still open appears in every snapshot as a readiness gap named by its id (scope `policy`, effect
`BLOCKS_EXECUTABLE` unless stated). The column "Live effect" is the corrected text (the first build's policy-file
`live_effect` strings for OD-02/03/05/08 were wrong — DEC-27).

| OD | Topic | Status | Live effect until decided | Recommended answer (how to decide) |
| --- | --- | --- | --- | --- |
| OD-01 | `TOTAL_MECHANICS` meaning | **Decided 2026-10-31**: simultaneous crew (`duration.total_mechanics_semantics = SIMULTANEOUS`) | none (any other policy value blocks every job: `FLOW_SEMANTICS_<value>`) | — |
| OD-02 | Raw clock intervals for elapsed rework P75 | Open | P75 comes only from `duration_episodes`; rework jobs without remaining work blocked `DURATION_UNAVAILABLE` (clock observations feed only the duration-statistics report) | A `duration_episodes` producer from raw intervals; P75 of verified comparable episodes; a cohort below the policy minimum stays unavailable |
| OD-03 | QA hold locations, inspector roles | Open | Jobs with in-process inspections blocked in **every** plan (`IP_HOLD_UNKNOWN_LOCATION`) | An `inspection_holds` producer; never infer locations from counts |
| OD-04 | Labor breaks and OT authority | Open | Live OT = 0 | An `ot_authorizations` producer; protected windows stay policy |
| OD-05 | CS offsets / date basis | Open — **highest priority** | **Every live job kept out of EXECUTABLE plans** (`CS_DATE_SEMANTICS_UNCONFIRMED`); conflicting active loads `CS_LOAD_CONFLICT` | `cs.date_mode = RESOLVED` if dates are present and stable per load, else `OFFSET_FROM_REFERENCE` with `cs.offset_day_basis` |
| OD-06 | Commercial due date | **Decided 2026-11-02**: CS744 planned unload + 2-day grace, whole local day | none; an aircraft without the date still has unknown cost | — |
| OD-07 | Concurrent / non-concurrent edges | Open | Both jobs of a hard CONCURRENT/NON-CONCURRENT edge quarantined (`CONCURRENCY_SEMANTICS_UNRESOLVED`) | Confirm `REQUIRED_OVERLAP` / `NO_OVERLAP` if ≥ 95% of historical pairs agree; else ask the engineering owner |
| OD-08 | Rework classification source | Open | Open `IS_REWORK` jobs blocked `REWORK_CLASS_UNKNOWN` (unflagged rework uses the flow standard) | A `rework_classification` producer with root and defect-origin team |
| OD-09 | Affirmative no-certificate census | Open | Jobs without requirement rows blocked `REQUIREMENTS_UNKNOWN` | A `requirement_census` producer; absence is never proof |
| OD-10 | Assignment and attendance feeds | Open (both tables empty on 2026-10-27) | No executable crews | Load `person_team_map` (with `SUPERINTENDENT`) and `attendance_shift` from HR/timekeeping, plus `shift_roster`; inference stays forecast-only |
| OD-11 | Travel origin at shift start | Open | Muster at the first assignment, 0 minutes | Keep unless supervisors report material travel |
| OD-12 | Economics terms, caps, checkpoints | Partly decided (rate and no-cap by D-31) | Cost unknown where a term is missing; approved contract terms and booked liability stay open | Build rows from the owner's table; ask for missing rows; leave unknown unknown |
| OD-13 | Master shop-order status meanings | Open | PREVIEW, FORECASTED forecast-only; unknown statuses quarantined | Confirm `scope.status_classes` with the planning-system owner, adding any new status explicitly |
| OD-14 | Which accepted plan purpose drives delivery commitments | Open | FORECAST (fixture) | FORECAST |
| OD-15 | Live observation producers | Open | Official evaluation unknown (`COVERAGE_<FEED>_NOT_PROBED`) | Producers for the eight feeds into `focus_stage` with receipts; `OBSERVED_AT_UTC` = when the producer first knew |
| OD-16 | OFFICIAL score policy; personal grades | **Owner only** | DEMONSTRATION; personal grades disabled | After DEC-20…DEC-25 are settled and ≥ 2 weeks of pilot scores look right to supervisors |
| OD-17 | Excusal reviewer identity | Open | No live decision admitted; relief 0 | Map reviewers' SSO groups to `excusal_decider` in server-owned grants; a claimant never decides their own claim |
| OD-18 | Explanation provider | Open (tracked here only) | Deterministic explanations (`FOCUS_LLM_PROVIDER=none`) | An approved https endpoint returning the `focus-explain-v1` contract, validated like any provider |
| OD-19 | **Gridiron personal player cards** (new) | Open — owner only | Live: player cards off (`gridiron.player_cards.enabled = false`, `PLAYER_CARDS_DISABLED`); team cards on; fixture/demo mode shows synthetic players | The owner adopts (or not) a personal-card policy with its own approval, privacy scope (a person sees their own card; leads their team's), opt-in and no public individual leaderboard — and the labor-relations review the site requires |
| OD-20 | **Confirm the live Gridiron team league** (new) | Open — owner only | Live: the `gridiron_week` step returns `not_due` `GRIDIRON_LIVE_NOT_CONFIRMED` and the API answers `blocked` with the same reason (gap OD-20, scope POLICY, **INFO** — planning, scoring and publication are unaffected); fixture/demo leagues run | The owner confirms a live team league in a new `gridiron-v1` revision that relabels `gridiron.enabled` with `owner_decision` and a `ref` to the decision; live observation producers (OD-15) must be certified first or every franchise stays `UNKNOWN` |
| OD-21 | **Scoring proposals SP-B1 … SP-B3** (new; `15_SCORING_POLICY_DECISION.md` §6) | Open — owner only | None live: the taxonomy stays eight causes, no safety hold, no `capacity_recovered` event, D-27 unchanged; the proposals exist only in `tools/` and the scoring lab (gap OD-21, scope POLICY, **INFO**; key `score.sp_part_b_adopted = []`) | Decide each part on the scoring lab's decision report (`16` §10): (a) SP-B1 — `QUALITY_OR_SAFETY_STOP` and `TOOL_OR_EQUIPMENT_DOWN` as excusable causes with evidence, and a pending safety claim holds the evaluation unknown; recommended first, whatever the lab finds on (c). (b) SP-B2 — `capacity_recovered` recognition, level b1 (0 XP) then b2 (valued, an exception to `xp.offplan_earns`). (c) SP-B3 — tiered substitution credit, w_M from {0.30, 0.40, 0.50}, only after (a) and on lab and pilot evidence. Apply each approved part through its adoption steps (`15` §6) in a new grading revision at a period boundary; record a rejection the same way. |

Suggested order to work the data ODs once data is wired read-only: **OD-05 first**, then OD-10, OD-13, OD-03, OD-07,
OD-08, OD-09, OD-04.

## 4. The decision playbook DEC-00 … DEC-39

Authority: E = engineering (decide now), D = data (decide from the rule when real data is wired), O = owner. There is no
DEC-14…DEC-18 (that slot is the OD list).

| DEC | Decision | Auth. | Status / default in force | What the rebuild must do |
| --- | --- | --- | --- | --- |
| DEC-00 | First full read with the scoring check | E | Process | Start every engagement with a read-and-reconcile pass and a progress file; report every difference between a documented rule and the code with file and line; change nothing until the owner rules. (The first build's last check found about 60 documentation errors and four code gaps.) |
| DEC-01 | Live store adapter and the missing tables | E | Not built in the first build (`SqlStore` refused every write; no migration 011) | **Done by design here:** every runtime collection has a table (R-07); the SQL repository is built in stage 04 and tested on SQL Server 2022 (R-02). |
| DEC-02 | Code ids vs `uniqueidentifier` columns | E | First build recommended a uuid5 mapping | **Resolved differently (R-04):** deterministic `PREFIX-<sha256>` `varchar(80)` ids in code and SQL alike; no mapping layer. |
| DEC-03 | Signer path vs separation of duties | E | Signer re-reads the stager's bytes, re-validates in memory, signs, calls `AcceptPlan`; never calls stage/readback procedures | Implement exactly that (stage 19) and test that the signer role never stages or reads back. |
| DEC-04 | Where delivery commitments are recorded | E | Inside acceptance | Record the delivery observation in the acceptance unit of work; `DeliveryReceipt` and `CommitmentResult` have the signer as writer (stage 16/19). |
| DEC-05 | Read grants for worker roles | E | Least privilege per step | Grants generated from one matrix; positive and negative grant tests on the engine (A89, A98). |
| DEC-06 | Live observe and evaluate | E | First build raised `LIVE_OBSERVATIONS_UNAVAILABLE` | Live path = `collect_observations(as_of = now)` with the SQL reader, then evaluation, with the accepted-plan-current check (stages 21–22). |
| DEC-07 | Certified-empty and `loaded_at` for live captures | E | First build marked every zero-row live read `EMPTY_UNCERTIFIED` | Producer receipt table (`focus_stage.ProducerReceipt`): zero rows + a certified-empty receipt for the same load → `CERTIFIED_EMPTY`; the receipt's load instant → freshness. |
| DEC-08 | Staging loader design | E (company code) | Per the staging contract: one extraction instant, atomic publication (shadow + swap), row clocks UTC, complete census, append-only observation history, deltas with nightly full reconciliation | Each dataset's load p95 must fit a 2-minute budget; if not, move only slowly changing datasets (`cday_op_plan`, `cs_windows`, `pnet_dag`, `cert_course_map`, `dept_team_skill_ref`) to a T−40 preload; never preload completions, WIP, shortages, rosters or attendance. |
| DEC-09 | Order of supplemental producers | E | `work_progress` first | Producer order: 1 `work_progress`, 2 `shift_roster`, 3 `ot_authorizations`, 4 `availability_exceptions`, 5 `carry_in`, 6 `requirement_census`, 7 `holding_events`, 8 `rework_classification`, 9 `inspection_holds`, 10 `part_events`, 11 `duration_episodes`, 12 `scope_receipt`, `requirement_alternatives`, `people_directory`. |
| DEC-10 | Test suite inside the live window | Settled by D-28 | Suites on merge; live runs from a protected ref only; `FOCUS_LIVE_VERIFY=full` escape hatch | Implement in CI (stage 20); import check, migration dry-run, preflights and staged-schema check stay in every run. |
| DEC-11 | Who accepts the plan before each shift | O | Manual (`FOCUS_AUTO_SIGN=false`; the rebuild's switch is `FOCUS_AUTO_ACCEPT` + `publication.auto_accept`): a person accepts three times a day inside the 20 minutes; a plan accepted after its shift starts is a proposal for that shift | Build automatic acceptance **switched off**: only when FINAL and READBACK are clean, from a scheduled run on a protected ref, in the protected signer environment; the forecast always manual until decided. Recommendation (b), or (c) automatic executable + manual forecast. Evidence rule: any stale plan in a week of shadow → recommend automatic. |
| DEC-12 | Cut-off lead and schedule times | D | Plan crons 05:40, 14:10, 22:40; score crons 15:35, 00:05, 07:05 (site time) | Report `window` every run; start each run as late as p95 + 3 minutes allows, never more than 20 minutes before the shift; a run that cannot finish in 20 minutes is a defect to fix, not a reason to start earlier. |
| DEC-13 | Freshness limits | D | Fixture limits 18–240 h per dataset; capture skew 30 min | Limit = 2 × p95 load interval (whole hours, ≥ 6 h for per-shift loads), one policy batch with evidence. |
| DEC-19 | Validate the score on real data before any grade counts | D → O | No grade counts | Pilot (teams dispatched from FOCUS's plan), ≥ 4 weeks and ~1,000 team-shifts; measure spread, noise, fairness, supervisor agreement, sensitivity. Rules of thumb: rank correlation across weights ≥ 0.95 → keep defaults; weekly between-team share of variance < ~0.3 → do not rank weekly; supervisors disagree on > ~¼ → fix the cause first. |
| DEC-20 | Swap watch | D | Reported; changes no score | Keep `swap_watch` in the calibration tool; possible-swap minutes < ~5% of unplanned minutes → nothing; above and confirmed → owner decides (lower rate or no credit beside an unexcused miss). The swap watch is also a first-class diagnostic beside the score (SP-A2, `15` §5.2); the lab measures the remedy as candidate SC3 (`16` §3). |
| DEC-21 | Rate for extra work | **Decided 2026-11-10: 80%** | `score.attainment_weight = 0.80`, `score.adherence_weight = 0.20` (`owner_decision`) | Ship as policy values; revisit only on DEC-20 evidence with the owner, at a period boundary. |
| DEC-22 | Extra-work credit | **Decided and built (D-27)** | "Unplanned work must earn credit, below the same planned work, and must never make a team prefer idling to working ahead. Do not reopen it." | Port exactly; store Uc everywhere; one formula. |
| DEC-23 | Grade bands | O (with data) | Demo 90/80/70/60, DEMONSTRATION | Bands = tolerances on unexcused shortfall; proposal A ≤ 2%, B ≤ 5%, C ≤ 10%, D ≤ 20% → 98/95/90/80; choose the set with flip rate ≤ 5% and supervisor agreement ≥ 9 in 10 within one grade; label ≥ 20 shifts per grade; tie recognition to pooled days/weeks. |
| DEC-24 | Late-plan protection | O | Status quo; option (b) not built in the first build | Build (b) — automatic evidence-only `PLAN_CHURN` claims for frozen units a late plan moved out — **switched off** behind `FOCUS_AUTO_PLAN_CHURN=false`; report `stale_plans.share`; > 1% → ask the owner about (c) neutral or (d) late plan within N minutes. |
| DEC-25 | Overtime credit | O (with data) | Shift window before overtime window | Keep; measure the share of goal minutes completed in the previous shift's overtime; < 1% → keep; else offer (b) `DONE_IN_PREVIOUS_OVERTIME` relief. |
| DEC-26 | Approved additions and extra-work credit | O | Additions are obligations (raise B) | Keep; make option (b) — an approved addition done counts as planned work without raising expected — a switchable rule (prerequisite for a strict right-work score). Example: expected 2,100, done 1,800, one 300-spm job: approved 87.5 vs unapproved credited 97.1. |
| DEC-27 | Policy `live_effect` text corrections | E | First build's texts wrong for OD-02/03/05/08 | Write the corrected texts from the start (§3). |
| DEC-28 | Calendar days after the last control station | D → O | The producer must send working days through the horizon; FOCUS never adds days | Report `CALENDAR_NO_DAYS_LEFT` / `CALENDAR_ENDS_BEFORE_DUE`; ask the owner which calendar applies after roll-out (line's, site's or delivery center's) and how far the horizon runs. |
| DEC-29 | Make the cost objective steer on live data | E + D | Count unknowns every run; work them before speed | Report `objective` for executable and forecast every run; the forecast is ready when no aircraft has an unknown cost or each remaining one has an accepted reason; never substitute a rate or duration. |
| DEC-30 | Completed jobs in the planning snapshot | E | Keep them; fix writes first | Completed jobs mark satisfied predecessors, OOS starts and blockers; reconsider trimming only if the window is still missed after batching writes, and only with a test that a reopened or voided completion yields the same OOS findings. |
| DEC-31 | Should criticality weight a team's score | O (with data) | Reported only | Report per aircraft; no plan, goal or score reads it. Measured: k = 1 moves attainment 0.05 points on average (max 2.84; 0.46% of team-shifts ≥ 1 point; rank agreement 0.9996). `15` §7 recommends against it: for k ≥ 0.25 it also breaks SP-P10 (extra work on a critical aircraft would out-earn the planned minute it replaces). |
| DEC-32 | Which measures, at which level | O | Score only | Store hours worked, hours available and the causing team per excused minute with each team-shift row so efficiency, work beyond plan and loss by owner can be added without changing scores; never rank teams on throughput, points, output per available hour or work beyond plan; grade over ≥ 5 days. |
| DEC-33 | Right-work score (credit for work in place of planned work; priority tiers) | O | Today's rule (80%, no tiers) | Keep the proposal outside `focus/` (`tools/right_work_score.py`); freeze a per-unit tier (MUST/PLAN/FILL) at acceptance and carry it into the job record, reported only, so adoption is a policy change. Never reintroduce job counts. The tier algorithm is defined in `15` §5.1 (SP-A1); the narrow variant SP-B3 is proposed under OD-21c; the full proposal breaks SP-P10 at ρ = 0.50 (`15` §7). |
| DEC-34 | How long the scheduler may improve a plan | D (inside 20 min) | Shipped 30 s / 400 moves — consumed by the first pass (50 aircraft: first pass median 143 s executable, 340 s forecast) | Budgets are policy data; measure several fleets; stop raising a budget when doubling it saves < 1% of late cost on every fleet; receipts carry `stop_reason`, `repeatable`, `HEURISTIC_NO_PROOF` (R-12). |
| DEC-35 | Aircraft the rate table does not cover | O | Unpriced and listed; cost unknown | Rate tool lists unpriced aircraft and exits 2. Options for the owner: add rows (recommended for Qatar Airways 787-10 and Turkish Airlines 787-10); a marked stand-in from the same airline's nearest minor model (787-9: $66,908 Qatar, $65,404 Turkish; across ten airlines the 787-10 rate is 0.83–1.19× the 787-9, median 0.99); a model average ($64,431 for a 787-10); or leave unpriced. |
| DEC-36 | Plan and manifest signature scheme | O (with security) | HMAC-SHA256, domain-separated (`FOCUS_PLAN_V1`, `FOCUS_DISPLAY_V1`); the key exists only in the signer environment, so the web cannot verify a signature and checks the head → plan → manifest binding instead | Keep HMAC for the first release (it is what the database tests prove). Recommended next step: an asymmetric scheme (Ed25519) so the web, auditors and retention rebuilds verify with a public key while only the signer can sign. Rules: a new algorithm arrives as new key ids plus a schema change that records the algorithm per signature (never inferred from the key id), history is never re-signed, and both schemes verify during the overlap. |
| DEC-37 | A census job with no `buyoff_plan` row | D (data owner confirms) | No QA phases; INFO `BUYOFF_ROW_MISSING`, counted per line (§4 of `09_DATA_SOURCES.md`) | Keep the INFO rule until the data owner confirms what a missing row means. If the table holds a row for every job with inspections (the expected case), a missing row means none are required and the rule stands. If rows can be missing for jobs that do need buyoffs, the missing row becomes a blocking job gap (`BUYOFF_ROW_MISSING` → job blocked, successors `PREDECESSOR_NOT_SCHEDULABLE`) through a policy revision — never a guessed QA duration. Evidence: count missing rows per line against `inspection_counts` for two weeks. |
| DEC-38 | Requirement applicability source | D (data owner) | Holdings apply to every job requiring the code (`Applicability = ALL_JOBS_REQUIRING_CODE`); requirements are matched on exact (line, SOI) only | Keep the default until an approved applicability feed exists (which positions, effectivities or configurations a certificate covers); when it does, it arrives as a new landing feed with a receipt and a policy revision, and the eligibility views gain the applicability predicate. Never infer applicability from job metadata (`07_CERTIFICATION_AND_ELIGIBILITY.md` §3.4). |
| DEC-39 | Multi-slot role definitions per phase | D (data owner) | One slot per crewed phase: `count` people (TOTAL_MECHANICS, OD-01) who each hold the full bundle | Keep until a sourced role-phase table states several roles per phase (e.g. one lead plus helpers with different bundles); then the engine fills them with `match_crew` (most-constrained first, distinct people, `crew.match_max_nodes`) and the validator checks each slot's bundle. Never split one bundle across people (C05). |
| OD-16 | OFFICIAL score policy | O only | DEMONSTRATION | Never self-approve; OFFICIAL needs `score.policy_approval_ref`. |

## 5. Decisions taken for this rebuild (R-01 … R-16)

| R | Decision | Why (evidence) |
| --- | --- | --- |
| R-01 | A modular prompt series (32 stages) plus normative reference documents, instead of one 287 KB manual | The single manual was terse and dense; later owner decisions (D-22…D-32) and investigation results lived only in separate documents the manual never absorbed. |
| R-02 | SQL Server is the system of record from stage 04; a fixture repository implements the identical protocol for offline tests; a disposable SQL Server 2022 in CI runs every migration, procedure and repository test | The first build reached "local build complete" without ever executing its migrations; a later review found latent defects (reserved word `RowCount` unquoted in migration 001, missing writers and grants, a trigger blocking the approved purge, duplicate error numbers, 16 runtime collections with no table, a stale allowlist). |
| R-03 | Schema per domain: `WEB_APP`/`IE787` read-only sources, `focus_stage` producer landing, `focus` application, `gridiron` application — with a documented `WEB_APP.FOCUS_*` prefix fallback resolved through one placement setting | Clear ownership and least-privilege grants at schema level; no code change if a DBA cannot create schemas. |
| R-04 | Deterministic content-derived ids `PREFIX-<64 hex>` as `varchar(80)` in code and SQL | The first build used digest ids in code and `uniqueidentifier` columns in SQL, needing a mapping layer (DEC-02); deterministic ids make replays idempotent by construction. |
| R-05 | A normalized plan read model (assignments, crews, duties, dispositions, aircraft outcomes) with a signed projection manifest replaces blob "display parts"; the web still never decodes a snapshot or plan payload | Display parts reached up to 5.9 GB per shift at 50 aircraft and needed a special retention regime; indexed relational read models serve scoped queries directly and stay provably equal to the signed plan. |
| R-06 | One YAML schema authority generates the DDL, the data dictionary (with `MS_Description` properties) and the SQL object allowlist; lifecycle triggers and role grants are generated from the same authority | Hand-kept migrations, ledger and allowlist drifted apart in the first build. |
| R-07 | Every runtime collection has a table (candidates, snapshots, org chart, read models, scenarios, explanations, retention runs, observation head, attendance and holding evidence, …) | Sixteen collections had no table in the first build. |
| R-08 | Scoring is D-27 (80/20 with Uc); the manual's 70/30 and `H = Cp/(Cp+U)` are superseded | Owner decision; acceptance figures recorded under the old formula are stale. |
| R-09 | The comparator follows `05_ECONOMIC_OBJECTIVE.md` §5 (money before the deferred-phase count; strict-subset rule for unknown aircraft) | It is the order the first build's tests pinned after review finding B1; an older constraints document listed deferred phases before money. |
| R-10 | Database access through one DB-API adapter: pyodbc + ODBC Driver 18 recommended (fast_executemany, integrated auth), pymssql 2.3 supported (proven against the verified server) | Bulk writes must fit the 20-minute window; enterprise authentication. |
| R-11 | Gridiron is a consumer-only `focus/gridiron` subpackage; team cards by default; personal player cards policy-gated (OD-19); it never computes a score of record and nothing reads it | FOCUS has one canonical score and personal grades are disabled; the prototype rated individuals and averaged ratings. |
| R-12 | Search-budget engineering: the first pass must fit a policy share of the budget so the improvement search gets real time; receipts report first-pass time, search time and moves | DEC-34: the shipped 30 s budget was consumed by the first pass while three search moves took 24% off late cost on a 10-aircraft forecast. |
| R-13 | Unique `THROW` numbers by domain range; a T-SQL reserved-word lint; base64 (or `varbinary`) payload transport with SHA-256 re-check in SQL | Two triggers shared error 51700; `RowCount` unquoted; JSON `nvarchar` → `varbinary` produced UTF-16 bytes that no longer matched canonical UTF-8 hashes. |
| R-14 | Read-model and projection writes use bulk paths (`fast_executemany` or batched `OPENJSON` ≤ 10,000 rows) inside the window | Row-by-row writes were the main avoidable cost in the first build's shift cycle (DEC-30). |
| R-15 | A shift's plan of record (D-26) is chosen by **finalize** time — `focus.PlanHeadHistory.FinalizedAtUtc`, appended by `usp_FinalizePlanAcceptance` in the same transaction that moves the head — not by acceptance time; an accepted plan that never finalized is never a plan of record | Acceptance happens before the read model is written; a plan accepted at 05:58 whose read model finished at 06:02 (or failed) was not on the floor when the 06:00 shift began. The owner's D-26 wording ("accepted before the shift starts") is kept: in this rebuild a plan is *published* when it finalizes. The owner may overrule this reading; the policy key `observations.plan_of_record_rule` names it. |
| R-16 | Adopt Part A of the scoring policy decision record (`15_SCORING_POLICY_DECISION.md`, SP-A1 … SP-A5): a dependency tier per earning unit with a defined algorithm, computed before serialization and frozen in the signed payload; the swap watch and plan executability as diagnostics beside the score; property-based guardrail tests of D-27; and the scoring lab (`16_SCORING_LAB_TESTING_GUIDE.md`). None changes a score. Part B goes to the owner as OD-21. | D-27 is confirmed (SP-0), but it has measured weaknesses (L-17, L-18, L-20) and untested incentive assumptions. These items measure them without changing the owner's decided score, and give the owner evidence from the source that can decide each question (L-22, L-23). Checking the proposals found that the first form of the MUST-shortfall credit could let an approved excusal lower a score; `15` §6.3 records the corrected rule. |

## 6. Lessons learned (L-01 … L-57)

Each: what happened → numbers → what the rebuild does. Sources: the first build's task-valuation reports (R01–R12),
reviews, decisions register, playbook and schema ledger.

1. **L-01 The old adherence term punished helpful work.** `H = Cp/(Cp+U)` gave 30 free points to any team with no
   off-plan work (H = 1 on all 1,053 such team-shifts); the most productive simulated floor (+9.9% output) scored below the
   floor that did nothing extra (97.88 vs 98.63); it followed production direction in 2 of 16 runs. → D-27.
2. **L-02 Freezing goals per production day charged plan-following teams twice.** 7,070 spm of plan-following work
   counted off-plan; 765 spm of misses for work the plan moved; 46 of 69 swaps credited as early completions. → D-26.
3. **L-03 Per-shift goals make the off-plan rule matter more.** With heavy pull-ahead all pulled-ahead work became
   off-plan (80,302 vs 27,850 min). → the 80% credit.
4. **L-04 Flat credit without classification is exploitable.** At δ = 1 an equal swap costs nothing; at δ = ½ swapping
   2 h planned for 5 h unplanned is free. Credit must be strictly between 0 and 1.
5. **L-05 The first build of D-27 was wrong and corrected the same day** (extra work first covered unexcused misses). Every
   extra job is credited; a miss costs its own points. Re-introducing the old variant needs the owner.
6. **L-06 Approval can score worse than not asking** (87.5 vs 97.1). Open: DEC-26.
7. **L-07 Classifying off-plan work is hard; simulation flatters classifiers.** P1 misread 38% of pull-ahead; P2 limited to
   goal units missed 15% of swaps. The built rule does not classify; it relies on the 20% share plus the swap watch.
8. **L-08 Pulling work ahead into idle time is valuable; swapping is harmful.** +1.92 to +2.21 minutes of output per
   off-plan minute; each displaced planned minute cost 0.33–0.35 minutes of output and blocked 0.20 minutes of others' work.
9. **L-09 Per-task dollar valuation failed and was not built.** `cost_of_delay` rank agreement 0.49–0.58 with the exact
   counterfactual; impact non-additive (same-aircraft sets over-claimed 2.2–6.2×); near-term work had $0 one-shift impact
   (378/378 at 5 aircraft); the exact counterfactual costs ~70 h per shift at 50 aircraft; pre-registered test T8 failed.
   → spm is the only earned currency; criticality per aircraft, reported only.
10. **L-10 The executable plan carries no money.** Unknown completions in executable plans (5/5, 9/10, 20/20 aircraft);
    judge costs on the forecast.
11. **L-11 A run can publish without ever comparing a dollar.** → mandatory `objective` status (D-30).
12. **L-12 Calendars that end at the last control station silence the cost objective** (`CALENDAR_ENDS_BEFORE_DUE`).
13. **L-13 Rates steer the plan; the shipped search budget was too small.** First pass with the owner's rates 30% dearer
    than a single-rate first pass; 3 moves + 2 repairs −24.1% ($1,779,625 → $1,351,099); 10 + 5 −25.1%; savings depend on
    the fleet (1% on the pre-D-31 fleet). → R-12.
14. **L-14 The penalty rate was replaced and old dollar figures were not re-run** (ticket revenue 2.7–5.2× the proxy; rank
    agreement 0.70). Dollar figures in reports before 2026-11-11 are superseded.
15. **L-15 Unknown must stay unknown everywhere.** First-build defects: simulation counted unknown penalties as zero;
    malformed values raised out of snapshot building; in-progress rework got its full P75 again.
16. **L-16 Volume measures rank head count and plan load.** Throughput/summed points repeat 0.99 and follow team size 1.00;
    found a 10%-worse team 61% of the time in 14 days. The plan-based score found a 2% shortfall 99.7% of the time in 5 days.
17. **L-17 The score is blind above the plan** (fast teams efficiency 1.32 and always-ahead teams 112% work beyond plan both
    scored ≈ 100; a 40% slower team lost only 6 points). Efficiency and work beyond plan must sit beside it (DEC-32).
18. **L-18 Excusing is right for teams but hides loss from higher levels.** 84% of lost planned minutes excused; 42% of
    excused minutes caused by another production team.
19. **L-19 A shift cannot be graded on delivery** (correlation 0.26; forecasts moved −4.2 to +5.4 late days per shift).
20. **L-20 Crews that choose easy work defeat counts and the flat score.** Leaving ~27% of planned effort: jobs +0.9% to
    +3.0%, today's score ~93; leaving gating jobs blocked 13,300 min of others' work vs 955. Only tiers followed the harm
    (−0.71 to −0.78). Pending DEC-33.
21. **L-21 Late plans hurt teams more than any floor behavior** (p95 unexcused shortfall 6% → 13%; cross-team relief 25–28×).
    → DEC-11, DEC-24, acceptance inside the window.
22. **L-22 The synthetic floor cannot set bands** (all 1,302 team-shifts graded A at 50 aircraft).
23. **L-23 Real data cannot pick weights but must set bands; shadow data measures the plan, not the teams.**
24. **L-24 Weighting by criticality changed almost nothing** (k = 1: 0.05 points mean).
25. **L-25 Speed problems came from memory and repeated parsing, not the rules.** Loading a 1.7 GB 50-aircraft snapshot
    peaked at 12.1 GB / 224 s (lean load 7.0 GB / 121 s); every page loaded the whole snapshot and both accepted artifacts
    (370 MB + 599 MB JSON). → read models; reuse a verified snapshot across steps.
26. **L-26 Test suites do not fit in the 20-minute window** (~10.5 min). → suites on merge, protected refs.
27. **L-27 Do not trim completed jobs to go faster**; fix row-by-row writes first (one simulated 50-aircraft shift took
    3.6–5.2 min).
28. **L-28 Store every component from day one** (adding Uc made old rows unknown; weight change → `MIXED_POLICY`).
29. **L-29 Exact arithmetic, sums before division, round once** (pooled 60, not the 75 average).
30. **L-30 The simulation must score with the canonical formula** (the first simulation invented 0.6/0.4, served stored
    grades, skipped `status_and_score`).
31. **L-31 Write-back clocks must match the cut** (`work_progress` stamped after the next cutoff blocked every in-progress
    job for a shift; progress written only at whole-job completion credited completions again).
32. **L-32 Blame must walk through RELEASE nodes** (all 19 cross-team claims in a 6-aircraft run blamed team "?" and were
    approved).
33. **L-33 Commitment defense broke on time and identity details** (S3 starts after midnight rebuilt 24 h early: ~116
    UNSAFE per shift → 14 after the fix; phases renumbered by write-back; positions in id order, not chain order, made every
    accepted in-process QA hold UNSAFE).
34. **L-34 Missing template prerequisites must be bridged, never dropped** (customer options leave tasks off some aircraft;
    bridge to the nearest carried ancestors: composed type, summed lag, hard only if every edge is).
35. **L-35 Overtime windows overlap the next shift** (510 + 510 + 420 = 1,440); OT completions are credited to the next
    shift's plan when it holds the work (DEC-25).
36. **L-36 Adherence is job identity, not timing**; OOS is judged against other jobs, never against planned times.
37. **L-37 Synthetic evidence shows internal consistency only.** The reviews were implementer self-checks; investigation
    scripts used first-pass-only planning; one calibration pairing was invalid.
38. **L-38 Start order is not importance** (crew/capacity waits set 91% of start-order inversions).
39. **L-39 Standard effort is a schedule estimate** (`ELAPSED_TIMES_CREW`), not an engineered labor standard.
40. **L-40 Acceptance claims go stale after rule changes** (pre-D-27 demo scores 80.9/97.7/61.5, pooled 77.6). Re-run and
    re-record acceptance after any scoring change.
41. **L-41 Delivery classes cannot be frozen with the executable goal** (they need the forecast, published later);
    dependency tiers can be.
42. **L-42 Relief shrinks the denominator; always show components** (1,800 planned, 1,400 relieved, 400 done → 100.0).
43. **L-43 Never ship unexecuted DDL.** Migration 001 declared `RowCount bigint NOT NULL CHECK(RowCount>=0)` unquoted — a
    reserved word — and would have failed on first install; nobody noticed because nothing ran it. → R-02, R-13.
44. **L-44 One authority for every table.** The first build's allowlist named two tables no migration created and lacked 29
    created objects; the reader would have refused views the app was granted. → R-06.
45. **L-45 Every table needs a writer and every reader needs a grant.** `DeliveryReceipt` and `CommitmentResult` had no
    writer; worker roles had no SELECT; no role could mark outbox events delivered or advance a producer watermark.
46. **L-46 Retention must be possible where the owner approved it.** The evidence trigger blocked every DELETE, so the
    90-day purge could never run. → generated trigger with a session-context bypass used only by the purge procedure.
47. **L-47 Error numbers must be unique** (51700 in two triggers made failures ambiguous).
48. **L-48 Validation receipts must not require a stage.** `Validation.StageId` was NOT NULL while FINAL validations happen
    before any stage. → `CandidateId` NOT NULL, `StageId` nullable, READBACK requires it.
49. **L-49 Quarantine keys must include the revision** (two revisions of one event failing with the same code collided).
50. **L-50 Receipts for every feed.** The receipt CHECK allowed six feeds, so attendance and holding evidence could never be
    certified.
51. **L-51 Canonical bytes stay UTF-8 in SQL.** `CONVERT(varbinary(max), @nvarchar)` produced UTF-16 bytes whose hash no
    longer matched the canonical payload. → R-13.
52. **L-52 A zero-row live read is not a certified empty set** (DEC-07). → producer receipts.
53. **L-53 IDs must be one scheme** (DEC-02). → R-04.
54. **L-54 The signer must not run the stager's steps** (DEC-03); separation of duties is enforced by grants and tested.
55. **L-55 Live paths must exist from day one.** Live observe/evaluate raised an error and the live store refused writes;
    "local build complete" hid that live scoring could never run. Build and test the live adapters against a disposable
    SQL Server in CI.
56. **L-56 Gridiron's prototype contradicted FOCUS rules.** It rated individuals from work evidence (personal grades are
    disabled), averaged player ratings into team OVR (FOCUS pools sums), filled missing values with 0, served any player's
    evidence publicly, computed a browser-side "impact" ordering, and its engine had bugs (a fumble after a scoring run
    cancelled the touchdown; the last play always showed Q4 15:00; the playoff home-seed tie-break favored the wrong
    team). → R-11 and the Gridiron stages' rules.
57. **L-57 A UNIQUE constraint on a NULL-able column admits exactly one NULL in SQL Server.** This rebuild's first draft
    declared "an excusal decision is superseded at most once" as `UNIQUE (SupersedesDecisionId)`; every original decision
    has NULL there, so the second original decision in the database was refused. It was caught only because the
    procedure smoke test recorded two independent decisions. → "At most once" rules over NULL-able references are
    filtered unique indexes (`WHERE col IS NOT NULL`); the schema tool should refuse a `unique:` entry whose columns are
    NULL-able unless the table says NULLs are meant to collide; tests always insert at least two rows with NULL there.

## 7. First-build defects and gates to avoid

### 7.1 Release gates the first build could not pass (REVIEW-001/002; implementer self-checks, not independent)

| Gate | Missing | Resolution in this rebuild |
| --- | --- | --- |
| LG-01 | Migrations never installed | Stage 04 installs and tests them on SQL Server 2022 in CI; live install by the DBA from the reviewed manifest |
| LG-02 | No SQL repository (writes refused) | Built in stage 04, exercised by every stage |
| LG-03 | Grants not applied; no login per process | Generated grants; one login per role (web, source, stager, signer, evaluator, producer, retention, Gridiron) |
| LG-04 | No production signing key reference | Signer environment only (`FOCUS_SIGN_KEY_REF`); stage 19 |
| LG-05 | Pre-sign SQL readback never run | Rehearsed on SQL Server 2022 in CI; stage 19 |
| LG-06 | Empty workforce feeds; ODs open | Readiness gaps by code; owners populate feeds and decide |
| LG-07 | Observation producers not approved | Eight feeds + receipts (stage 21); OD-15 |
| LG-08 | No OFFICIAL score approval | DEMONSTRATION until OD-16 |
| LG-09 | Excusal reviewers not mapped | OD-17 |
| LG-10 | Identity provider and grants not configured | Stage 03/26 |
| LG-11 | Nothing deployed | Stage 31 deployment runbook (Posit Connect, then Tanzu) |
| LG-12 | Only self-checks | A real release needs an independent verdict on the same hashes |
| LG-13 | CI never activated | Stage 20 CI with protected environments per role |
| OPT-01…04 | Solver off; no BCAI; MCP off; only LINEAR_DAILY curves | Remain optional and explicit |

### 7.2 Defects found by the first build's own conformance review (fixed there; regression-test them here)

- **A (engine, simulation, dashboard):** urgency used raw rates instead of registry weights (A1); rejected redispatch order
  leaked into repairs (A2); simulation invented a formula, had no excuse engine, served stored grades, ran the forecast
  plan and invalid plans (A3, A5, A6); simulation reads were open to any reader (A4); unknown penalties counted as zero,
  hard-coded shift minutes, utilization computed in the browser (A7); RELEASE-node blame (A8); double credit (A9); per-day
  goal freeze (A10, superseded by D-26); random absences not written to attendance and automatic approvals (A11); OOS
  first-blocker/FS-only/finish-only (A12); no recognition in simulation (A13); missing `status_and_score`, no aircraft
  scores (A14); real airline names kept by owner decision (A15); simulation shell gaps (A16); write-back clock (A17); closed
  rework link written as an unmapped status (A18); rework found after goals froze counted against adherence (A19).
- **B (pre-existing gaps):** comparator ranked deferred phases above money and compared costs across different unknown sets
  (B1); hard concurrency edges dropped before placement (B2); no rare-certification preservation (B3); reinstatement erased
  a revocation window (B4); empty attendance did not block executable crews (B5); inference read another scope's head (B6);
  no freshness/skew checks (B7); reported observations without scope check (B8); no automatic capacity/skill attribution
  (B9); CPM tails on packed days (B10); accrued exposure floor never applied (B11); dispatch did not recheck crew size
  (B12); in-progress rework rescheduled for its full P75 (B13); rework comparison groups too coarse (B14); missing
  template prerequisites dropped (B15); CS hard latest not enforced in search (B16); CI ordering and wheel provenance
  (B17); unbounded retries (B18); twin lacked gate basis (B19); badges lacked earning units (B20); S3 defense 24 h early
  (B21); incumbent matched by renumbered ordinals (B22).
- **C (data reference):** query errors escaped acquisition and left runs CAPTURING (C1); empty mandatory datasets other
  than the census accepted (C2); unreadable values raised out of snapshot building (C3); in-progress rework without
  `work_progress` got full P75 (C4); UTC economics columns read as local, checkpoints after cutoff, tie by row order (C5);
  empty-attendance guard checked the whole feed instead of per production day (C6); UTC shown in the dashboard (C7).
- **D (shift-cycle speed):** incumbent located by id order (D1); every step re-parsed the snapshot (D2); snapshot load
  memory (D3); every page loaded the whole snapshot and both artifacts (D4).
- **Final-acceptance fixes:** pages carrying the CSRF token lacked `Cache-Control: no-store`; CLI help described the wrong
  `--changes` shape; two traceability receipts named the wrong callee.

## 8. Open questions for the owner (restatable)

| # | Question | Default in force |
| --- | --- | --- |
| Q1 | Who accepts the plan before each shift (DEC-11)? | Manual, inside the 20 minutes; automatic built switched off |
| Q2 | Grade bands from pilot data (DEC-23)? | 90/80/70/60 demonstration |
| Q3 | Late-plan protection (DEC-24)? | Status quo; (b) built switched off |
| Q4 | Overtime credit to the completing crew (DEC-25)? | Shift window first |
| Q5 | Should an approved addition raise what is expected (DEC-26)? "Approval must never score worse than not asking." | Obligations |
| Q6 | Which calendar applies after roll-out, and how far the horizon runs (DEC-28)? | Producer sends days; FOCUS adds none |
| Q7 | Should criticality weight a team's score (DEC-31)? | Reported only |
| Q8 | Which measures at which level (DEC-32)? | Score only |
| Q9 | Right-work credit ρ (DEC-33)? | 0.80 |
| Q10 | Right-work tiers (DEC-33)? | None (tier stored, reported only) |
| Q11 | Unpriced airline/minor-model pairs (DEC-35)? | Unpriced and listed |
| Q12 | OFFICIAL score policy and personal grades (OD-16)? | DEMONSTRATION; disabled |
| Q13 | Confirm each data-derived OD meaning (OD-02…OD-17), OD-05 first | Fixture meaning; live work withheld |
| Q14 | Approved contract terms, sale bases, booked liability (OD-12)? | Planning rate ASSUMED; liability unknown |
| Q15 | A carrying cost for early aircraft? | None (early = $0, criticality 0) |
| Q16 | Who sees modeled dollars; a management delay-cost ledger? | Not built; no modeled dollars shown to teams |
| Q17 | Working ahead: recognized beside a capped score, or a score that can pass 100? | Single-shift score capped at 100; extra counts in pooled periods |
| Q18 | Is the hours-worked feed (efficiency) in the first live scope? | Not built |
| Q19 | Knock-on losses charged to the causing group at superintendent level? | Not built |
| Q20 | Show rework traced to the team that caused it beside the score? | Not built |
| Q21 | Response if the swap watch fires (DEC-20)? | 80%, every extra job credited |
| Q22 | Pilot before any grade counts (DEC-19)? | No grade counts |
| Q23 | Gridiron personal player cards (OD-19)? | Off in live; team cards only |
| Q24 | Scoring proposals (OD-21): (a) excuse safety, quality and tool-down stops and hold a pending safety claim as unknown; (b) recognize work done with capacity an approved excusal freed; (c) lower credit (w_M) for extra work matched to a missed MUST unit? Decide on the scoring lab's report (`16`). | None adopted; D-27 unchanged |

Already decided — do not ask again: extra-work rate 0.80 (D-27); adherence = planned jobs worked, no timing test; each
shift against its own plan (D-26); 20-minute window (D-28); criticality definition (D-29); rate column, lateness start,
no cap (D-31); dynamic fleet (D-32); OD-01; OD-06; airline names kept.

## 9. Conflicts register — both sides and the rebuild's resolution

| # | Conflict | Side A | Side B | Resolution here |
| --- | --- | --- | --- | --- |
| X-01 | Objective levels | Policy `objective.order` has 6 names | Docs describe orders 0–7 | Both are right: CONTROLLABLE_COST holds two key fields (unknown count, then dollars); `05_ECONOMIC_OBJECTIVE.md` §5 lists all fields. |
| X-02 | Deferred phases vs money | An older constraints document put deferred phases before dollars | Tests pin money first | Money first (R-09). |
| X-03 | DEC-24 switch | Playbook: build (b) behind `FOCUS_AUTO_PLAN_CHURN=false` | Not in the first build's code or CI | Build it switched off (stage 21). |
| X-04 | Acceptance figures | Final acceptance recorded 80.9/97.7/61.5, pooled 77.6 | Tests expect D-27 values | D-27 values; re-record acceptance (L-40). |
| X-05 | Policy `live_effect` texts | Policy file (OD-02/03/05/08) | Decisions register | Decisions register (§3). |
| X-06 | Decision numbering | Playbook says record as D-27/D-28 | Those numbers are owner decisions | Next free number is D-34 (D-33 is a rebuild default). |
| X-07 | Search budget authority | Playbook: 30 s / 400 moves are fixture values | Policy labeled 30 s `manual_specified` | Both are fixture values pending DEC-34; label them `fixture_default`. |
| X-08 | Migration range in gate LG-01 | 001–009 | 001–010 | Moot: one generated schema, installed in CI. |
| X-09 | OD status text | Older acceptance text lists OD-01…OD-14 open | OD-01 and OD-06 decided | §3. |
| X-10 | Pooled S14 example | Conformance review: pooled 72 | D-27: 60 | 60. |
| X-11 | `cost_of_delay` rank agreement | 0.49–0.58 | 0.47–0.58 | Report 0.47–0.58 as the range; it is a search aid either way. |
| X-12 | Share of positive cost of delay | 99% of units (61% no impact) | 97.4% of one first-shift sample | Different samples; both say the heuristic is not a valuation. |
| X-13 | AW50 description | "every aircraft late" | 2,061 LATE and 39 FINISH_UNKNOWN aircraft-shifts; pre-D-31 rates | Treat AW50 as indicative only; re-measure on pilot data (DEC-31). |
| X-14 | No-change bands | ±2.0 day / ±0.9 five days | ±1.9 / ±1.0 | ±1.9 / ±1.0 (the report's own tables). |
| X-15 | Extra-work rate | Decided 0.80 | Report 12 recommends 0.30/0.50 | 0.80 until the owner decides DEC-33. |
| X-16 | Where a priority label is frozen | In the frozen goal | Classes need the forecast | Dependency tiers frozen per unit at acceptance; delivery classes not built. |
| X-17 | U vs Uc in the right-work derivation | Report uses U | Code uses Uc | Uc. |
| X-18 | OOS charge basis in the proposal | Minutes | Tier-weighted points | Canonical: minutes; the proposal stays outside `focus/`. |
| X-19 | Off-plan classification | Reports recommended classifying | Built rule credits every extra job | Every extra job credited except OOS by choice (D-27). |
| X-20 | Superseded report statements | Ticket-revenue rates; per-day B0; early credit; 70/30 | D-31, D-26, D-27 | The decisions win; reports are historical. |
| X-21 | Timing figures at 50 aircraft | 9.6 min admission + plan; 371.5 s forecast | 3.6–5.2 min per simulated shift | Different scopes (staging/signing excluded in one); measure the whole window (`window`) on real data. |
| X-22 | Search budget vs stored run | Shipped clock leaves no search time | The stored 50-aircraft run used 3 moves and 2 repairs | It ran with other bounds; R-12 makes the split explicit. |
| X-23 | Rate spread | Highest rate 1.8× the lowest | 2.16× across the whole table | 1.8× over the customer pairs with open orders; 2.16× across the table. |
| X-24 | Sensitivity grid | 60/40, 70/30, 80/20 | w = 0.7/0.8/0.9 | The calibration tool's grid 0.5–1.0 covers both. |
| X-25 | Old-formula examples in older reports | Quoted without saying so | Current examples | `08_SCORING_AND_PERFORMANCE.md` §15 is authoritative. |
| X-26 | Gridiron attribute model | Prototype code: 5 weighted categories | Gridiron docs/DDL: 8 football attributes, no mapping | `12_GRIDIRON.md` defines the one mapping from canonical FOCUS measures. |
| X-27 | Gridiron team rating | Mean of player ratings | FOCUS pools sums | Team ratings from pooled team-level canonical facts. |
| X-28 | `EVIDENCE_REF` nullability | Some feed specs require an evidence reference | Landing column nullable (DC-09) | Landing column nullable, so absence never fails the producer's insert; admission records an evidence gap, and quarantines the row only where the feed requires evidence (`ATTENDANCE_EVIDENCE_REQUIRED`, `CLAIM_EVIDENCE_REQUIRED`; `09_DATA_SOURCES.md` §7). A claim with no evidence citation cannot be SUBMITTED (except `SAME_TEAM_PREDECESSOR` and `DURATION_OVERRUN`, which need notes), so it can never be approved. |
