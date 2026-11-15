# 02 — Architecture

> **Normative.** This page fixes the components, their process boundaries, the module map, the data flow of one shift,
> what the web application may read, the repository protocol and the security boundaries. Stage prompts implement it;
> they do not re-decide it. Related: [10 Pipeline and operations](10_PIPELINE_AND_OPERATIONS.md) (steps, window, CLI, CI,
> deployment), [03 Policy registry](03_POLICY_REGISTRY.md), [`docs/sql/00_SCHEMA_GUIDE.md`](../sql/00_SCHEMA_GUIDE.md)
> (schemas, roles, ids), [05 Economic objective](05_ECONOMIC_OBJECTIVE.md), [08 Scoring](08_SCORING_AND_PERFORMANCE.md),
> [11 UI and API](11_UI_AND_API.md), [12 Gridiron](12_GRIDIRON.md).

## 1. What the system is

One installable Python 3.12 package, `focus`, provides:

1. a **pre-shift pipeline** that runs three times a day: it cuts the data, builds one immutable planning snapshot, schedules
   every aircraft with open work through delivery at the lowest late-delivery cost, validates the plan independently, stages
   and reads it back, signs and accepts it, and publishes the plan's read model — within 20 minutes of the cut (D-28);
2. an **evaluation pipeline** that runs after each shift's credit window closes: it collects verified observations and scores
   every team-shift against the plan finalized before that shift started (D-26, D-27), then updates the Gridiron league;
3. a **web application** (Flask, iOS and Classic layouts, typed JSON API, optional read-only MCP) that **only displays** what the
   pipelines published, and enqueues commands (scenarios, amendments, claims, decisions, IE reviews, explanations) as durable
   worker runs.

The scheduler is a fixed, deterministic, rule-based procedure. There is no AI in it. Optional explanation providers only
narrate validated facts.

## 2. Processes and boundaries

Each process runs with **one role** and **its own SQL login** (least privilege, schema guide §5). No process holds another
role's credentials. The web process never schedules, stages, signs, accepts, acquires or evaluates.

| Process (`FOCUS_ROLE`) | Runs | Does | SQL role | Holds secrets |
| --- | --- | --- | --- | --- |
| `web` | Posit Connect (first), VMware Tanzu (second), Waitress on Windows/Linux | Serves pages, `/api/v1`, `/health/*`, optional `/mcp`; scope-before-fetch reads of read models; enqueues commands (202) | `focus_app_reader` + `focus_app_command` | session secret only |
| `source` | Pipeline runner (GitLab job / Tanzu task / scheduler) | Staging receipt check, acquisition, admission, readiness gaps, team inference, duration statistics, snapshot + snapshot projections, source head | `focus_source_worker` | source read login |
| `app` | Pipeline runner (≥ 4 vCPU, 16 GB) and the compute worker | Scheduling (full solve / repair), in-search validation, FINAL validation, read-model re-hash and twin trigger (`project_*`), scenarios (snapshots only through `focus.usp_InsertScenarioSnapshot`), explanations, dispatch checks | `focus_pipeline_worker` | — |
| `stager` | Pipeline runner | Private unsigned stage, exact readback, independent READBACK validation | `focus_stager` | — |
| `signer` | Pipeline runner (protected environment) | Verifies stage bytes + clean READBACK receipt, signs, accepts (`usp_AcceptPlan`: plan + goals, no head move), writes the read model + signed manifest, finalizes (`usp_FinalizePlanAcceptance`: rows = manifest, head last), records commitment results and delivery observations | `focus_signer` | **signing key** (only here) |
| `evaluator` | Pipeline runner and the evaluator worker | Observation collection, lifecycle facts, claims/decisions/amendments, canonical evaluations, rollup rows, job records, recognition | `focus_evaluator` | — |
| `gridiron` | Pipeline runner (after `evaluate`) | Weekly Gridiron evidence, ratings, games, standings | `focus_gridiron_worker` | — |
| `retention` | Scheduled job (off the critical path) | Purges only rebuildable projections and owner-approved expired evidence through purge procedures | `focus_retention` | — |
| `dispatcher` | Small daemon or scheduled job | Delivers outbox events (notifications, BI refresh, Gridiron trigger) | `focus_outbox_dispatcher` | — |
| `rates` | Operator CLI session under an owner decision (rare) | `rates load` / `rates verify` / `rates show`: stores and activates a revision of the owner's airline rate table in SQL Server (exact file bytes + SHA-256) | `focus_rate_loader` | — |
| `installer` | DBA session | Migration runner (`migrate --apply`), grants | DBA principal | installer identity |
| producers | Company data team | Staging loader for `WEB_APP`/`focus_stage` feeds and observation landing tables + receipts | `focus_observation_producer` (landing only) | source credentials (company) |

**Why this split.** The first build proved the design works only if the heavy, privileged work never runs inside the web
process: one web request that loaded a 50-aircraft snapshot needed 7 GB (C11 in the first build's conflicts). The web
process at 50 aircraft must stay under 1 GB working set (deploy with ≥ 1.5 GB).

## 3. Module map of the `focus` package

One rule authority per concern (D-02). Everything else consumes it; nothing re-implements a rule with different units.

| Package / module | Responsibility (authority) | Stage |
| --- | --- | ---: |
| `focus/config.py` | Immutable allowlisted `FOCUS_*` settings, platform adapters (Connect, Tanzu), `Secret` wrapper | 03 |
| `focus/policy.py` | Policy bundles: load, validate, semantic + content hashes, overrides (new revision) | 01 |
| `focus/domain.py`, `focus/codec.py`, `focus/contracts/` | Frozen contracts, deterministic ids, UTC minutes, exact money, canonical JSON, hashing | 02 |
| `focus/runtime.py` | `build_services(settings) -> Services(settings, clock, repositories, policies)`; fixture vs SQL repositories; never a fallback | 03, 04 |
| `focus/migrations.py` | Migration runner over `sql/ddl` + `sql/programmability` (checksum ledger, applock, dry-run, collision check, rollback of latest data-free version) | 04 |
| `focus/data/sql.py` | DB-API adapter (pyodbc recommended, pymssql supported), allowlist from `schema/object_allowlist.json`, parameterized SQL only, bulk paths | 04 |
| `focus/data/repositories.py`, `fixture_store.py`, `sql_store.py` | The repository protocol and its two implementations (§6) | 04 |
| `focus/data/discovery.py`, `scope.py`, `datasets.py` | Source contracts, schema drift, explicit projections, WIP census (D-32) | 05 |
| `focus/data/acquisition.py`, `freshness.py`, `snapshot_builder.py`, `readiness.py`, `projections.py` | Atomic source runs, admission, readiness gaps, immutable snapshot, snapshot projections | 06 |
| `focus/data/workforce.py`, `org.py`, `focus/simulation/pools.py` | People, effective assignment, attendance/availability, pure pools, org chart, virtual support pools | 07 |
| `focus/eligibility.py`, `focus/data/qualifications.py` | Certs-to-jobs, certs-to-people, whole-interval eligibility (the only eligibility authority) | 08 |
| `focus/data/durations.py`, `duration_gauge.py` | Flow standards, crew demand, interval unions, percentiles (the only duration authority) | 09 |
| `focus/calendar.py`, `focus/data/cs_windows.py` | Line calendars, shift windows, DST, no-start cutoff, OT windows, CS facts, due instant | 10 |
| `focus/data/graph.py`, `parts.py`, `inspections.py` | Typed precedence, rework injection, part milestones, QA phases, AND release | 11, 12 |
| `focus/engine/ledger.py`, `travel.py`, `crew_selection.py`, `model.py` | Per-person duty ledger, transfers, capacity, activation cap, crew choice | 13 |
| `focus/economics/` (`rate_file`, `rate_table_store`, `repository`, `registry`, `evaluator`), `focus/valuation/criticality.py` | The owner's rate table stored in SQL Server (load, verify, activate), terms and their agreement with the stored table, exact penalty, priority weights, objective status, criticality | 06, 14 |
| `focus/engine/max/optimizer/` (`orchestrator`, `greedy`, `urgency`, `repair`, `continuity`, `neighborhoods`, `solver`) | Rich MAX: seed, economic redispatch, delay repair, neighborhoods, repair mode, optional CP-SAT probes, comparator | 15, 17 |
| `focus/engine/commitments.py` | Incumbent task defense and delivery hysteresis | 16 |
| `focus/validation/` (`input`, `plan`, `duty`, `publication`) | Independent validator V1–V9 + E-checks; never imports `focus.engine` | 18 |
| `focus/publication/` (`serializer`, `signing`, `service`, `projections`, `dispatch`) | Canonical artifacts, stage/readback/sign/accept protocol, read-model projection, current-action dispatch rule | 19 |
| `focus/orchestration.py`, `focus/workers.py` | Pipeline steps, leases, needs, input hashes, outbox; durable worker runs | 20 |
| `focus/performance/` (`actuals`, `lifecycle`, `disruption`, `amendments`, `score`, `history`, `rollup`, `details`) | Observations, plan of record, claims/decisions, **the one score formula** (`score.py`), revisions, rollups, job records | 21, 22 |
| `focus/analytics/` (`points`, `progression`, `twin`, `scenarios`) | Recognition/XP/badges, twin cells, isolated scenarios | 23, 29 |
| `focus/gridiron/` (`league`, `evidence`, `ratings`, `sim`, `cards`, `worker`) | Gridiron — **consumer only**: reads canonical evaluations, verified events, accepted-plan read models; nothing in FOCUS imports it | 24, 25, 28 |
| `focus/explanations/` (`provider`, `pipeline`, `validators`) | Deterministic explanations; mock/recorded/BCAI providers with strict validation | 29 |
| `focus/web/` (`app`, `security`, `operations`, `routes`, `api`, `serializers`, `openapi`, templates, static) | Flask app factory, identity, grants, operation registry → routes + OpenAPI + MCP, read-model serializers | 03, 26–28 |
| `focus/mcp/` | Read-only MCP catalog and transports generated from the operation registry | 26 |
| `focus/sim/` | Shift-by-shift floor simulation (calibration and scale evidence) — scores with `score.py` | 30 |
| `focus/release/` | Acceptance runner (A01–A100, C01–C70), review artifacts, release gates | 31 |
| `focus/retention.py` | Retention planning and purge orchestration (calls purge procedures) | 20, 31 |
| `focus/native.py` + optional `native/` | Optional native kernel (search + canonical codec), byte-identical to the Python reference, protocol-versioned | 30 |
| `focus/cli.py` | `python -m focus.cli <command>` — every operation; one JSON result per command; lazy handler imports | 01+ |

Import rules (enforced by `tools/check_imports.py`): importing `focus` or `app` has no side effects (no database, file
write, acquisition, solver or port action); optional packages (OR-Tools, Playwright, native wheel) import lazily;
`focus.validation` never imports `focus.engine`; `focus.gridiron` imports only `focus.domain`, `focus.codec`,
`focus.performance.score` (for pooling, `ratios` and `period_reasons`) and read-model repositories, and no FOCUS module
imports `focus.gridiron` except the web routes, the pipeline step registry and the lazy `gridiron-*` handlers of
`focus/cli.py`.

## 4. One shift, end to end

Site zone America/New_York; shifts S1 06:00–14:30, S2 14:30–23:00, S3 23:00–06:00 (policy `shift.*`). The plan pipeline's
data cut is 20 minutes before the target shift starts (`pipeline.cut_lead_before_shift_minutes`): 05:40, 14:10, 22:40.

```mermaid
sequenceDiagram
    autonumber
    participant P as Producers (staging loader)
    participant S as source role
    participant A as app role
    participant T as stager role
    participant G as signer role
    participant Q as SQL Server
    participant W as web (read only)
    participant E as evaluator + gridiron
    Note over P,Q: T−20 min: data cut (as-of instant = SourceRun.CutoffUtc)
    P->>Q: stage changed rows into WEB_APP / focus_stage (one as-of), write stage receipt
    S->>Q: BeginSourceRun (CAPTURING) · capture datasets · admit · gaps · snapshot + projections
    S->>Q: CompleteSourceRun · PromoteSourceHead (forward only)
    A->>Q: read snapshot · schedule EXECUTABLE (full solve or repair) · FINAL validation receipt
    T->>Q: StagePlan (exact bytes) · ReadPlanStage · independent READBACK validation receipt
    G->>Q: usp_AcceptPlan: PublishedPlan + FrozenGoal/GoalUnit (no head move)
    G->>Q: bulk insert read model + CommitmentResult + signed PlanProjectionManifest
    G->>Q: usp_FinalizePlanAcceptance: row counts = manifest, then PlanHead LAST
    Note over S,G: window ends at the finalize commit (≤ 20 min after the cut, D-28)
    W->>Q: dashboards read the new head's read model through vCurrentPlan (never the payload)
    A->>Q: project_executable: re-hash the read model to the manifest · enqueue twin_build
    A->>Q: schedule FORECAST on the same snapshot · validate
    T->>Q: stage + readback FORECAST
    G->>Q: accept + read model + finalize FORECAST · RecordDeliveryObservation per aircraft · RecordDeliveryReceipt
    Note over W: during the shift: Team Lead, My Day, Gantt; every action rechecked by dispatch_check
    Note over P,E: credit deadline + 5 min (wall end + authorized OT)
    P->>Q: stage observation feeds + producer receipts
    E->>Q: collect observations · evaluate team-shifts (plan of record, D-26/D-27) · rollup rows · job records · recognition
    E->>Q: gridiron_week (when the ISO week closes): evidence receipts · ratings · games · standings
```

Numbered narrative (each step's role, needs and failure behavior are in [10 §2](10_PIPELINE_AND_OPERATIONS.md)):

1. **Cut and staging (T−20).** The company loader extracts every planning dataset as of one instant and publishes atomically
   (shadow tables and a one-transaction swap). Its receipt records the extraction instant per dataset. That instant **is** the
   data cut: FOCUS passes it as `SourceRun.CutoffUtc` (`admission.live_requires_stage_receipt`). Staging at the cut counts toward
   the window; preloads of slow-changing data before the cut do not.
2. **Acquire and admit (source).** One CAPTURING run captures every dataset (rows stored compressed, hashed, counted), reconciles
   the census (every line with open work, D-32), checks freshness/skew/schema, computes team inference and duration statistics
   inside the run, builds the immutable snapshot and its projections, completes the run and moves the source head forward.
3. **Schedule executable (app).** Full solve before shift 1, repair before shifts 2 and 3 (D-22, `planning.*`); confirmed facts
   only; the comparator of [05 §5](05_ECONOMIC_OBJECTIVE.md); every retained candidate independently validated.
4. **Validate (app).** FINAL validation with every required check; zero violations and zero required skips or nothing is staged.
5. **Stage and read back (stager).** Exact canonical bytes staged privately; read back byte for byte; validated again from the
   snapshot (READBACK receipt). The previous head is untouched.
6. **Sign, accept, project, finalize (signer).** The signer verifies the staged bytes' hash and the clean READBACK receipt bound
   to them (it does not load the snapshot payload), signs (`FOCUS_PLAN_V1`) and verifies the signature; `usp_AcceptPlan` writes
   the published plan, frozen goals and earning units in one transaction **without moving the head**; the signer then
   bulk-inserts the plan read model, the commitment results and the signed manifest (`FOCUS_DISPLAY_V1`); finally
   `usp_FinalizePlanAcceptance` checks that the stored row counts equal the manifest and moves the plan head **last** (expected
   version, forward only). The 20-minute window ends at the finalize commit; until then the previous head stays current. A plan
   whose finalize commits after its shift started is a proposal for that shift (D-26).
7. **Forecast (app → stager → signer).** Same snapshot, conditional facts labeled; runs after the executable acceptance step is
   terminal (even when the executable plan failed); after its finalize the signer records the per-aircraft delivery
   observations (`usp_RecordDeliveryObservation`, optimistic version, THROW 51420 → re-read and re-derive) and one
   `usp_RecordDeliveryReceipt`. The app role's `project_*` steps re-hash each read model and enqueue the twin build.
8. **During the shift.** Leads and mechanics read the accepted plan; every action is rechecked against current facts
   (`dispatch_check`), and adverse facts block the action and raise a repair request.
9. **Evaluation (evaluator, after credit deadline + 5 min).** Observation feeds with producer receipts → lifecycle facts →
   plan of record per shift → unit facts → canonical evaluation revisions → team-shift rows and job records → recognition.
10. **Gridiron (gridiron).** After `evaluate`, when an ISO week closes: evidence receipts from canonical facts, ratings, games,
    standings — fail-closed reconciliation.

## 5. The four products (never mixed)

| Product | Built from | May contain | Never |
| --- | --- | --- | --- |
| **Complete inventory** | The admitted snapshot | Every census job with exactly one disposition and reason (scheduled, blocked, quarantined, excluded, verified complete, conditional, deferred) | Silent exclusion, a fixed line cap |
| **Forecast plan** (`FORECAST`) | Snapshot + conditional facts | Expected part dates (precision-aware floors), inferred/nominal crews, the 10 virtual MHE/PSC/TST people per team-shift — all labeled conditional | Claiming a part is received or a named mechanic is present |
| **Accepted executable plan** (`EXECUTABLE`) | Snapshot, confirmed facts only | Real named people with admitted availability, confirmed receipts, known requirements, located QA holds | Synthetic people, conditional ETAs, unknown requirement census |
| **Current executable action** | Accepted executable plan rechecked now | An action whose certs, attendance, crew, graph, QA, parts, calendar, CS and source freshness hold right now | Treating a stale accepted plan as executable |

A `SCENARIO` candidate is a fifth, isolated kind: it lives in its own snapshot namespace and can never be staged or accepted
(`PURPOSE_NOT_PUBLISHABLE`). Scenario snapshots are created **only** through `focus.usp_InsertScenarioSnapshot` (namespace
`SCENARIO`, copied from an existing immutable base snapshot, content hash checked); `focus_pipeline_worker` has no INSERT on
`focus.Snapshot`, so LIVE/FIXTURE snapshots come only from the source worker's admission.

## 6. Persistence and the repository protocol

**SQL Server is the system of record** (R-02). Every record type has a table (R-07; the first build had sixteen runtime
collections with no table). The schema is generated from `schema/` and verified on a real SQL Server 2022 in CI (C59).

| Record class | Tables (schema `focus`) | Lifecycle |
| --- | --- | --- |
| Control | `SchemaVersion`, `Policy`, `WorkerRun`, `PipelineRun`, `PipelineStep`, `Outbox`, `RetentionRun` | append-only / lease state |
| Sources | `SourceRun`, `SourceDataset`, `SourceHead`, `ReadinessGap`, `DiscoveryRun`, `DiscoveryFinding`, `Snapshot` + snapshot projections (S05–S07) | sealed with run / immutable / versioned head / projection |
| Owner economics | `EconomicRateTable` (the owner's rate file, exact bytes + SHA-256), `EconomicRate` (operator × minor model), `EconomicCustomerOperator`, `EconomicRateTableHead`, `EconomicRateTableActivation` | immutable / versioned head / append-only |
| Planning | `CandidatePlan`, `ValidationReceipt`, `ValidationViolation` | immutable |
| Publication | `PlanStage`, `PublishedPlan`, `PlanHead`, `FrozenGoal`, `GoalUnit`, `PlanProjectionManifest` + read model (`PlanAssignment`, `PlanCrewMember`, `PlanDuty`, `PlanJobDisposition`, `PlanAircraftOutcome`) | immutable / versioned head / projection |
| Commitments | `CommitmentResult`, `DeliveryCommitment`, `DeliveryCommitmentObservation`, `DeliveryReceipt` | immutable / versioned head |
| Observations | `ObservationRun`, `ObservationHead`, `ObservationFeedReceipt`, `ObservationQuarantine`, `Event`, `ActualInterval`, `DefectEvidence`, `GoalAmendment`, `DisruptionClaim`, `ClaimUnit`, `ExcusalDecision`, `DecisionUnit`, `SequenceViolation` | append-only |
| Performance | `Evaluation`, `EvaluationEvidence`, `EvaluationHead`, `TeamShiftPerformance`, `JobOutcome`, `JobName`, `RecognitionEvent`, `BadgeAward` | append-only / versioned head |
| Analytics | `TwinCell`, `Scenario`, `Explanation`, `RecordedExplanationResponse`, `DispatchCheck`, `RepairRequest`, `IEReview` | projection / immutable |
| Gridiron | schema `gridiron` ([12](12_GRIDIRON.md)) | per the Gridiron spec |

**Repository protocol.** `focus/data/repositories.py` declares typed interfaces (one per record class: `SourceRepository`,
`SnapshotRepository`, `PlanRepository`, `PublicationRepository`, `CommitmentRepository`, `ObservationRepository`,
`EvaluationRepository`, `WorkerRepository`, `PipelineRepository`, `ReadModelRepository`, `GridironRepository`). Two
implementations satisfy the **same contract tests**:

- `SqlStore` — the production implementation over the generated schema and the programmability procedures; parameterized SQL;
  object names only from `schema/object_allowlist.json`; bulk inserts through `fast_executemany` (pyodbc) or one
  `OPENJSON`-shredding procedure call per batch (≤ 10,000 rows) so read-model writes fit the window (R-14).
- `FixtureStore` — files under `fixtures/runtime/<scenario>/` with canonical immutable envelopes, atomic writes (temp file +
  `os.replace`), idempotency indexes, scoped lock directories and versioned heads written last. Used for offline tests and the
  synthetic demonstration.

`build_services` chooses exactly one. **Production never falls back to the fixture store after a SQL error**: a live process
without SQL reports one typed unavailability (`REPOSITORY_UNAVAILABLE`), `/health/live` stays 200 and `/health/ready` is 503
with the reason.

**Integrity chain.** Canonical payloads (UTF-8 canonical JSON, gzip where large) carry a SHA-256 `ContentSha`; ids are
deterministic (`PREFIX-<sha256>`, C60); heads move by optimistic version under `sp_getapplock`; history is append-only with
generated lifecycle triggers. Read models are projections bound to a signed manifest (the head moves only after the stored row
counts equal it); retention deletes only projections and owner-approved expired evidence (D-24, D-25).

## 7. What the web application reads — and never reads

| Reads (GET) | Never reads |
| --- | --- |
| Heads (`SourceHead`, `PlanHead`, `EvaluationHead`, `ObservationHead`) | Snapshot payloads (`focus.Snapshot.PayloadGzip`) |
| The current plan's read model (`PlanAssignment`, `PlanCrewMember`, `PlanDuty`, `PlanJobDisposition`, `PlanAircraftOutcome`) through `focus.vCurrentPlan`, after checking the binding head → `PublishedPlan.ProjectionManifestSha` = `PlanProjectionManifest.ManifestSha` | Plan payloads (`PlanStage.PayloadGzip`, candidate payloads) |
| Snapshot projections (S05–S07: jobs, readiness reasons, pools, eligibility, economics summary) of the head snapshot | Source tables (`WEB_APP.*`, `IE787.*`, `focus_stage.*`) |
| `CommitmentResult`, `DeliveryCommitment` state, `ReadinessGap`, `PipelineRun`/`PipelineStep` status | Signing keys or any secret |
| `vCurrentEvaluation`, `TeamShiftPerformance`, `JobOutcome`, `RecognitionEvent`, `BadgeAward` | Anything requiring a scheduler, validator or score computation |
| `TwinCell`, `Scenario`, `Explanation`, `DispatchCheck`, `RepairRequest`, `IEReview`, `WorkerRun` status | — |
| Gridiron read views ([12](12_GRIDIRON.md)) | — |

Rules: **scope before fetch** (a team or person outside the caller's server-owned scope is "not found"); cost and contract
columns only for economics grants (otherwise null with `ECONOMICS_RESTRICTED`, never zero); every list pages with signed,
scope-bound cursors (`api.page_default` 100, `api.page_max` 500); null means unknown, never zero; GET never acquires, solves,
writes, validates or grades. Commands that need a snapshot (scenarios, explanations, schedule runs) are worker runs (202) —
the first build's explanation endpoint loaded the whole snapshot inside the web request; that is forbidden (C56).

## 8. Read model instead of display parts (R-05)

The first build published small signed JSON "display parts" so the web never loaded a snapshot (D-23). It worked, but at 50
aircraft one shift wrote up to 5.9 GB of parts (D-24) and had no SQL tables at all. The rebuild keeps D-23's principle —
the web reads only small, pre-computed, signed projections — and makes them **relational**:

- The signer computes the read-model rows from the signed payload (the candidate payload carries every label the rows need, so
  no snapshot load is required), computes the manifest hash over the canonical rows in deterministic order, passes it to
  `usp_AcceptPlan` (`ProjectionManifestSha`), bulk-inserts rows + manifest (signed under `FOCUS_DISPLAY_V1`), and calls
  `usp_FinalizePlanAcceptance`, which refuses to move the head unless every stored row count equals the manifest
  (51616 `PROJECTION_MANIFEST_MISSING_OR_MISMATCHED`, 51617 `READ_MODEL_ROW_COUNTS_DO_NOT_MATCH_THE_MANIFEST`).
- The web **cannot** verify an HMAC signature (the symmetric key exists only in the signer environment; claiming verify-only
  custody would be false). It checks the binding (head → plan → manifest sha, scope, purpose, policy) through
  `focus.vCurrentPlan` once per head version and caches the verdict; row integrity rests on signer-only INSERT grants,
  immutability triggers and the `project_*` step, which re-hashes the stored rows to the manifest sha (`READ_MODEL_MISMATCH`
  → the plan is shown `DISPLAY_NOT_VERIFIED`). Queries are ordinary indexed SQL with pagination.
- Retention purges rows of superseded plans after `retention.plan_read_model_keep_days` (keeping current heads and heads
  moved less than `retention.plan_read_model_grace_minutes` ago); `PlanAircraftOutcome` and the manifest are kept forever.
  A purged read model can be rebuilt from the stage payload and must hash to the signed manifest (`python -m focus.cli project
  --plan <id>`).

## 9. Identity, grants and security boundaries

- **Identity providers:** `fixture` (visible demo personas; refused in live), `posit_connect` (trusted
  `RStudio-Connect-Credentials` header, accepted only when the platform is Posit Connect), `trusted_header` (SSO proxy header
  named by `FOCUS_TRUSTED_USER_HEADER`, Tanzu), `none`.
- **Grants (server-owned, `FOCUS_GRANTS_JSON`):** `reader, team_lead, mechanic, IE, supply_chain, QA, excusal_decider,
  scenario_planner, manager, source_worker, signer, installer`. Scopes: `{teams: [...] | "*", person: <native id>}`.
- **Commands:** same-origin, `application/json`, CSRF token, schema-validated body (unknown fields rejected), idempotency key,
  optimistic `expected_version` where state changes; server-derived authority stored under `_server`; reply 202 with a worker
  run id.
- **SQL:** one login per role; the app logins can never stage, sign or accept (grant tests A89, A98); only `focus_signer`
  executes `usp_AcceptPlan` and `usp_FinalizePlanAcceptance`; the compute role creates snapshots only through
  `usp_InsertScenarioSnapshot` (SCENARIO namespace).
- **Secrets:** environment or secret store only (`FOCUS_SESSION_SECRET`, `FOCUS_SQL_PASSWORD`, `FOCUS_SIGN_KEY_REF`,
  `FOCUS_BCAI_CREDENTIAL_REF`); never in logs, artifacts, prompts, cookies or receipts.
- **Personal data:** person transport ids (`PER-…`) in read models; names never; people outside scope redacted; Gridiron player
  cards policy-gated (OD-19, C62).
- **Headers:** CSP `default-src 'self'` (no external fonts or scripts), `X-Content-Type-Options: nosniff`, `Referrer-Policy:
  same-origin`, `Cache-Control: no-store` on every non-static response, frame-ancestors per host.

## 10. Performance architecture (what makes the 20-minute window possible)

| Lever | Rule |
| --- | --- |
| Snapshot loads | At most **two cold loads** on the executable path: the scheduler and the stager. The signer never reloads the snapshot (it verifies the READBACK receipt bound to the exact bytes). The stager loads a compact, hash-bound validation input written at admission, not the whole snapshot. |
| First pass vs search | The seed + economic redispatch must use at most `optimizer.first_pass_budget_share` (0.5) of the purpose's budget (`optimizer.budget_seconds_by_purpose`, fallback `optimizer.budget_seconds`), else the receipt flags `FIRST_PASS_OVER_BUDGET`; the improvement search must get real time (DEC-34, C66). |
| Repair mode | Shifts 2 and 3 repair the accepted plan (kept slots + cost-of-delay redispatch): at 50 aircraft the first build measured 51 s vs 174 s decode for +0.06% cost (D-22). |
| Bulk writes | Read-model and projection rows go through bulk paths (R-14): one short transaction for `usp_AcceptPlan`, batched row inserts, one short transaction for `usp_FinalizePlanAcceptance` — no long transaction holds the publication applock during the bulk insert. |
| Native kernel | Optional, byte-identical to the Python reference, protocol-versioned, prebuilt into the runner image (never compiled inside a live pipeline). Decision gate in stage 30. |
| Memory | Scheduler process ≤ 8 GB at 50 aircraft (16 GB runner); web ≤ 1 GB working set (deploy ≥ 1.5 GB). |
| Determinism | Fixed seed; move-bound stops; canonical ordering everywhere; the same inputs give byte-identical candidates and decision digests. |

## 11. Architectural decisions this page relies on

D-01 one package/one host · D-02 one rule authority per concern · D-03 independent validator · D-04 integer UTC minutes in the
engine · D-05 exact money · D-06 canonical JSON · D-07 lossless identity · D-08 phases · D-09 duty ledger with derived
transfers · D-10 rich MAX · D-11 fixture repository = same protocol · D-12 TEST signing keys fixture-only · D-13 operation
registry → routes/OpenAPI/MCP · D-14 hosting (Posit Connect, then Tanzu) · D-17 scoped canonical API · D-22 executable first and
repair between full solves · D-23 web reads pre-computed projections · D-24 projection retention · D-25 rollup rows and job
records · D-28 20-minute window · R-02 SQL system of record · R-03 schema per domain · R-04 deterministic ids · R-05 relational
read model · R-06 one schema authority · R-07 every collection has a table · R-10 DB-API adapter · R-11 Gridiron consumer-only ·
R-12 search budget · R-14 bulk writes · R-15 plan of record by finalize time. Full text: [04 Decisions and lessons](04_DECISIONS_AND_LESSONS.md).
