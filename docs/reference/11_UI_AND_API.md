# 11 — UI and API

> **Status: normative.** Prompts 03, 26, 27, 28 and 29 implement exactly what this page says. It was written from the
> first build's operation registry (55 operations, generated from its code), its 23 view renderers, its security module,
> its UI coverage report and the master specification §S15–S16, then corrected wherever the first build was later found
> wrong (listed in §16). Where this page and code disagree, report both with file and line; do not guess.
>
> Related pages: architecture and process boundaries `02_ARCHITECTURE.md`; settings and policy keys
> `03_POLICY_REGISTRY.md`; pipeline and operations `10_PIPELINE_AND_OPERATIONS.md`; the score `08_SCORING_AND_PERFORMANCE.md`;
> the objective `05_ECONOMIC_OBJECTIVE.md`; Gridiron `12_GRIDIRON.md`; SQL read models `docs/sql/09_focus_publication.md`,
> `docs/sql/12_focus_performance.md`, `docs/sql/13_focus_analytics.md`.

## 1. Principles

1. **The web application only displays what the pipeline published.** It never acquires sources, schedules, validates,
   stages, signs, accepts, evaluates or grades. GET requests and page navigation never write anything (A01, A68).
2. **The web reads read models, never artifacts (C56).** Every view is served from normalized read-model tables, heads,
   receipts and views (§2.3). No request decodes a planning snapshot, a candidate payload, a staged/accepted plan
   payload or a source dataset payload. This is enforced three ways: the repository used by the web has no method that
   returns those payloads; the SQL principal of the web is denied SELECT on those columns (§2.4); and an instrumented
   test runs every GET operation with the payload decoders patched to raise (A87).
3. **One score, one formula.** Every number labeled score, grade, attainment or adherence comes from a stored canonical
   evaluation (`focus.vCurrentEvaluation`, `focus.TeamShiftPerformance`). Aggregates pool exact components server-side
   with `focus.performance.score.aggregate`. No browser, SQL or template computes a score (C52, C54, A59).
4. **Unknown stays unknown.** Null means unknown or not applicable, never zero. Money that is unknown renders
   "unknown", never "$0". A missing evaluation renders "no score" with its status (`neutral` or `unknown`), never 0.
5. **Scope before fetch.** The caller's scope is resolved from server-owned grants before any repository read; an
   out-of-scope resource is indistinguishable from a missing one (same 404).
6. **One backend, two layouts.** The iOS and Classic layouts share one template set, one set of view modules and one API.
   They show the same facts; only presentation differs (A63, A69).
7. **Commands are requests, not results.** A POST command validates scope, CSRF, idempotency and expected version, then
   enqueues a durable worker run and returns HTTP 202. A queued run is never shown as a schedule, publication or grade.

## 2. Hosts, routes and the process boundary

### 2.1 Hosts

| Host | Role | Entry point | Identity provider |
| --- | --- | --- | --- |
| Local development | fixture demo and tests | `python app.py` (Waitress, `FOCUS_BIND`:`FOCUS_PORT`, default 127.0.0.1:5055) | `fixture` |
| Posit Connect (first) | production display | WSGI `app:app`, served under `/content/<guid>/` | `posit_connect` (only when the platform is detected as Connect) |
| VMware Tanzu / Cloud Foundry (second) | production display | `Procfile` `web: python app.py` on `$PORT` | `trusted_header` behind the SSO route service |

The same `app:app` object serves every host. All URLs are prefix-safe: server side through `request.script_root`;
client side through `<meta name="focus-base">`. The web process needs ≥ 1.5 GB on production hosts until measured
otherwise (the first build's 1 GB Tanzu manifest was insufficient at 50 aircraft).

### 2.2 Non-API routes

| Method | Path | Auth | Behaviour |
| --- | --- | --- | --- |
| GET | `/` | none | Landing page (§11.1). |
| GET | `/dashboard` | session or header identity; fixture redirects to `/` when unauthenticated | iOS workspace (`data-layout="ios"`). |
| GET | `/dashboard/classic` | same | Classic workspace (`data-layout="classic"`). |
| GET | `/simulation`, `/simulation/ios` | same | Floor-simulation dashboard (owned by prompt 30; synthetic, labeled DEMONSTRATION). |
| GET | `/api/docs` | none | HTML table of operations generated from the registry. |
| GET | `/api/v1/openapi.json` | none | OpenAPI 3.1 generated from the registry. |
| GET | `/health/live` | none | 200 `{"status":"live","service":"focus","mode","platform"}` whenever the process runs. |
| GET | `/health/ready` | none | 200 `ready` or 503 `not_ready` with `checks` and `reasons` (§2.5). |
| POST | `/auth/demo-login` | fixture mode only (404 otherwise); same-origin | Form/JSON `persona`, optional prefix-safe `next`. |
| POST | `/auth/logout` | same-origin | Clears the session. |
| POST | `/mcp` | as REST; only when `FOCUS_MCP_ENABLED=true` | JSON-RPC 2.0 (§8). `GET /mcp` → 405. |
| GET | `/static/<path>` | none | Versioned CSS/JS (cacheable; everything else `Cache-Control: no-store`). |

### 2.3 What the web reads (and only this)

| Read model / view (schema `focus`) | Written by | Serves |
| --- | --- | --- |
| `SourceHead`, `PlanHead`, `ObservationHead`, `EvaluationHead` | source worker, signer, evaluator | context, revision stamp, staleness |
| `Policy` (header columns) | source worker | context, policy status (DEMONSTRATION / OFFICIAL) |
| `PublishedPlan` (header columns), `PlanProjectionManifest` | signer | plan identity, signature binding, manifest verification |
| `PlanAssignment`, `PlanCrewMember`, `PlanDuty`, `PlanJobDisposition`, `PlanAircraftOutcome` | signer (projection step) | every plan-backed view |
| `FrozenGoal`, `GoalUnit`, `GoalAmendment` | signer, evaluator | Shift Book, Team Lead goal, Turnover |
| `vCurrentEvaluation`, `Evaluation` (header), `EvaluationEvidence` (per team-shift drill-down, ≤ 90 days) | evaluator | Shift Performance, Twin observed layer |
| `TeamShiftPerformance`, `JobOutcome`, `JobName` | evaluator | Performance Over Time, job patterns, Arena standings |
| `RecognitionEvent`, `BadgeAward`, `vTeamXp` | evaluator | Arena & Recognition, Development |
| `DisruptionClaim`, `ClaimUnit`, `ExcusalDecision`, `DecisionUnit`, `SequenceViolation` | evaluator | claims and decisions, OOS evidence |
| `CommitmentResult`, `DeliveryCommitment`, `DeliveryCommitmentObservation`, `vDeliveryCommitmentState` | signer | Commitments |
| `DispatchCheck`, `RepairRequest` (and `AdditionProposal`, requested — §16) | app role (dispatch_check step / command) | Team Lead readiness, emergency additions |
| `ReadinessGap`, `SourceRun` / `SourceDataset` (header columns), `PipelineRun`, `PipelineStep` | source worker, pipeline worker | Objective & Readiness panel, operations |
| `CandidatePlan` (header columns), `ValidationReceipt` (header columns) | app role | plan page, scenario comparison, objective status |
| `TwinCell` (and `TwinBuild`, requested — §16) | evaluator / signer | Digital Twin |
| `Scenario`, `Explanation`, `WorkerRun`, `IEReview` | app role / command role | Scenario, explanations, run status, IE |
| Snapshot projections in `docs/sql/05_…`, `06_…`, `07_…` (aircraft census, jobs, phases, edges, durations, requirements, holdings, pools, availability, calendars, CS facts, shortages, part milestones, economics terms) | source worker | Project, Jobs, Standards, Supply, Quality, Staffing, Capacity, My Day certificates |

### 2.4 What the web never reads

The web never decodes `focus.Snapshot.PayloadGzip`, `focus.CandidatePlan.PayloadGzip`, `focus.PlanStage.PayloadGzip` or
`focus.SourceDataset.PayloadGzip`, and never queries `WEB_APP`, `IE787` or `focus_stage`. The SQL grants for
`focus_app_reader` include column-level `DENY SELECT` on those four payload columns, so a regression fails at the
engine, not only in review. The web holds **no signing key** (plan signatures are HMAC-SHA256, and verifying an HMAC
needs the key that also forges it), so it never claims to verify a signature. Instead every plan-backed response checks
the **binding** written by the signer in the acceptance unit of work: `PublishedPlan.ProjectionManifestSha` equals
`PlanProjectionManifest.ManifestSha`, the read-model row counts equal the manifest's `RowCountsJson`, and the plan has a
clean READBACK receipt for its `ContentSha`. Signature verification happens in workers (stages 19–20); if the owner
adopts public-key signatures later, the web adds a public-key check. The first build broke the never-read rule twice
(explanations and the twin loaded whole snapshots inside web requests); both now run in workers or read precomputed
projections (§16).

### 2.5 Readiness

`GET /health/ready` returns 503 with the first failing reasons, any of:
`REPOSITORY_UNAVAILABLE`, `POLICY_UNAVAILABLE`, `SCHEMA_VERSION_MISMATCH` (installed `focus.SchemaVersion` checksums
differ from the shipped manifest), `NO_SOURCE_RUN`, `NO_ACCEPTED_PLAN`, `READ_MODEL_MISSING` (a current plan head has no
`PlanProjectionManifest` or its row counts do not match), and `IDENTITY_MISCONFIGURED` (live mode with `fixture`/`none`
provider). `checks` reports `repository{kind, available}`, `policy{id, status}`, `schema{version, matches}`,
`source_head{run_id, version}`, `executable_plan_head{plan_id, version, manifest_ok}`, `forecast_plan_head{…}`. It never
leaks settings values beyond the public view.

## 3. Identity, grants and scope

### 3.1 Identity providers (`FOCUS_IDENTITY_PROVIDER`)

| Provider | Where | Subject | Rules |
| --- | --- | --- | --- |
| `fixture` | fixture mode only | `demo:<persona>` | Demo login form; every page shows the DEMONSTRATION banner; refused in live mode (`FIXTURE_IDENTITY_IN_LIVE`). |
| `posit_connect` | Posit Connect | `posit:<user>` | Header `RStudio-Connect-Credentials` JSON `{"user", "groups"}`; malformed → 400 `BAD_IDENTITY_HEADER`. **Accepted only when the platform is detected as Connect** (`RSTUDIO_PRODUCT=CONNECT` or `CONNECT_CONTENT_GUID` present); otherwise startup fails `IDENTITY_PROVIDER_PLATFORM_MISMATCH`. API callers use `Authorization: Key <api-key>` (Connect resolves it to the same header). |
| `trusted_header` | Tanzu behind SSO route service / oauth2-proxy | `sso:<user>` | User header `FOCUS_TRUSTED_USER_HEADER` (default `X-Forwarded-User`), optional groups header `FOCUS_TRUSTED_GROUPS_HEADER`. When `FOCUS_TRUSTED_PROXY_SECRET_REF` is set, requests must carry `X-Focus-Proxy-Auth` equal to that secret (constant-time compare) or are 401 `UNTRUSTED_PROXY`. The route must never be exposed without the proxy. |
| `none` | any | — | Unauthenticated; only public routes and `GET /api/v1/context`. |

### 3.2 Grants (server-owned, `FOCUS_GRANTS_JSON`)

`{"subjects": {...}, "groups": {...}, "default": [...], "scopes": {...}}`. Effective grants = default ∪ subjects[subject]
∪ subjects[bare user] ∪ groups[each group]. A client can never send grants.

| Grant | Meaning |
| --- | --- |
| `reader` | Read projections within scope. |
| `team_lead` | Team views for scoped teams; emergency-addition and claim commands; reported observations. |
| `mechanic` | Own person's My Day / Mechanic view; reported observations for own work. |
| `IE` | Standards, requirements, inference review; IE review command. |
| `ME` | Manufacturing engineering support inbox across teams. |
| `fulfillment` | Fulfillment support inbox across teams. |
| `supply_chain` | Shortage and part views fleet-wide. |
| `QA` | Quality holds and inspector competition fleet-wide. |
| `excusal_decider` | Historical grading v1 only. Review other people's claims. Under v2 this grant cannot issue decisions. |
| `scenario_planner` | Run scenarios; see economics. |
| `manager` | Fleet-wide views including economics; schedule-run command; cancel any run. |
| `source_worker`, `signer`, `installer` | Operator identities (pipeline status, runs); the web never performs their actions. |

**Broad grants** (`manager`, `IE`, `ME`, `fulfillment`, `supply_chain`, `QA`, `excusal_decider`, `scenario_planner`, `source_worker`,
`signer`, `installer`) scope to all teams. Otherwise scope is `scopes[subject]` or `scopes[bare user]`:
`{"teams": [...] | "*", "person": "<native id>"}` (`person` only for mechanic/team_lead). With no scope the caller sees
aggregates only (`AGGREGATES_ONLY`). Economics (cost columns, terms, rates) requires `manager` or `scenario_planner`;
otherwise cost fields are `null` with reason `ECONOMICS_RESTRICTED`, never zero.

### 3.3 Scope rules (applied before any fetch)

- Explicit `team` or `person` parameters are checked against scope first: out of scope → 403 `OUT_OF_SCOPE`.
- A resource (job, goal, plan unit, person) outside scope → 404 `NOT_FOUND`, identical to a missing one.
- People outside scope are redacted to counts; a mechanic sees only their own day (403 otherwise); team-scoped views
  require one team when scope covers several (400 `TEAM_REQUIRED`); My Day requires a person (400 `PERSON_REQUIRED`).
- A group rollup (superintendent, business unit) opens only when every team in it is in scope.
- Gridiron player cards follow their own policy gate and visibility rules (`12_GRIDIRON.md`); team cards follow team scope.

### 3.4 Demo personas (fixture mode only)

| Persona | Grants | Scope |
| --- | --- | --- |
| `manager` | reader, manager, scenario_planner | all teams |
| `lead-prod-a` | reader, team_lead | PROD-A |
| `lead-prod-b` | reader, team_lead | PROD-B |
| `mechanic-a05` | reader, mechanic | PROD-A, person `DEMO-A1-05` |
| `ie` | reader, IE | all |
| `me` | reader, ME | all |
| `fulfillment` | reader, fulfillment | all |
| `supply` | reader, supply_chain | all |
| `quality` | reader, QA | all |
| `excusal` | reader, excusal_decider, manager | all |
| `operator` | reader, manager, source_worker, signer, scenario_planner | all |
| `gr-player` | reader, mechanic | a synthetic Riveters person of the Gridiron demo league (team `DEMO-RIV`); sees only their own player card when cards are enabled (OD-19) |
| `gr-lead` | reader, team_lead | `DEMO-RIV` (Gridiron demo league, `12_GRIDIRON.md` §15) |

### 3.5 Sessions, CSRF and headers

- Session cookie `focus_session`: HttpOnly, SameSite=Lax, Secure (= `FOCUS_SECURE_COOKIES`, true on every non-local
  platform), lifetime 12 h, signed with `FOCUS_SESSION_SECRET` (live preflight fails when the secret is ephemeral).
- CSRF token = HMAC-SHA256(key = SHA-256(`FOCUS_CSRF_V1\0` + session secret), `subject \0 nonce \0 bucket`), bucket =
  12 h (current or previous accepted); nonce = session nonce (fixture) or `header-identity` (header providers). Token
  from `GET /api/v1/context` (`data.csrf_token`) and `<meta name="focus-csrf">`; sent as `X-CSRF-Token`.
- Every POST: same-origin (`Sec-Fetch-Site: cross-site` → 403 `CROSS_SITE_REQUEST`; `Origin` ≠ scheme://host → 403
  `ORIGIN_MISMATCH`), `Content-Type: application/json` (415 `UNSUPPORTED_MEDIA_TYPE`), valid CSRF (403 `CSRF_INVALID`).
- Response headers on every response: `X-Request-ID` (incoming if `^[A-Za-z0-9._-]{8,64}$`, else new), `X-Content-Type-
  Options: nosniff`, `Referrer-Policy: same-origin`, `Cross-Origin-Opener-Policy: same-origin`, CSP `default-src 'self';
  img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'` (`'self'` on
  Connect) `; base-uri 'self'; form-action 'self'`, `X-Frame-Options: DENY` (not on Connect), `Cache-Control: no-store`
  except `/static`. No inline scripts or styles (styles are set through CSSOM), no external fonts, scripts or images.
- Logs carry request id, subject hash, operation and status; never person names, secrets, cookies, tokens or payloads.

## 4. The operation registry

`focus/web/operations.py` declares every `/api/v1` operation **once**:

```python
@dataclass(frozen=True)
class Operation:
    name: str                       # e.g. "get_team_lead" — also the MCP tool name
    method: Literal["GET", "POST"]
    path: str                       # e.g. "/team-lead" (mounted under /api/v1)
    grants: frozenset[str] | None   # None = public (only get_context)
    read_only: bool                 # GET ⇔ read_only; POST ⇔ command
    path_schema: dict               # JSON Schema (draft 2020-12) of path parameters
    query_schema: dict              # JSON Schema of query parameters (scalars only, no repeats)
    body_schema: dict | None        # JSON Schema of the command body (additionalProperties: false)
    data_schema: dict               # JSON Schema of envelope.data
    read_models: tuple[str, ...]    # SQL objects that serve it (documentation + no-decode test fixture)
    tags: tuple[str, ...]
    mcp_tool: bool                  # every read operation is an MCP tool; commands never are
    mcp_resource: str | None        # e.g. "focus://fleet" or "focus://jobs/{job_id}"
    success_status: int             # 200 for reads, 202 for commands (cancel_run: 200)
    handler: str                    # dotted path of the handler in focus/web/api.py
```

Flask routes (`focus/web/routes.py`), OpenAPI 3.1 (`focus/web/openapi.py`, title "FOCUS Manufacturing Scheduling API",
extensions `x-focus-grants`, `x-focus-read-only`, `x-focus-read-models`, `x-mcp-tool`, `x-mcp-resource`; security
schemes `positConnectKey`, `trustedSso`, `csrf`), the MCP catalog (`focus/mcp/catalog.py`) and `/api/docs` are
**generated** from it. A unit test fails when any route exists outside the registry, when an operation lacks
`read_models`, or when OpenAPI and the registry disagree.

## 5. Envelope, errors, status, pagination and caching

### 5.1 Success envelope (every read and every command reply)

```json
{"schema_version": 1,
 "status": "ready | unknown | blocked | stale | empty",
 "source_run_id": "RUN-…", "plan_id": "PLN-…", "policy_id": "POL-…", "evaluation_id": "EVL-…" ,
 "as_of_utc": "2026-10-26T10:00:00Z",
 "purpose": "EXECUTABLE | FORECAST | SCENARIO | null",
 "coverage": {"admitted": 0, "blocked": 0, "quarantined": 0, "excluded": 0},
 "manifest": {"plan_projection_manifest_sha": "…", "verified": true},
 "data": {},
 "reasons": [{"code": "…", "message": "…", "next_action": "…", "facts": {}}],
 "next_cursor": null}
```

- `status`: `ready` = complete for the request; `unknown` = required facts missing (reasons say which and the next
  action); `blocked` = a precondition is not met (no scope, display/manifest not verified, feature disabled); `stale` =
  data is shown but a newer head exists or the source is older than the freshness policy; `empty` = a certified empty
  result. The browser adds `loading` and `error` (§10).
- `manifest` is present on every plan-backed response: the read model's manifest SHA and whether its binding to the
  accepted plan holds (§2.4: manifest SHA equals the plan's bound SHA, row counts match, clean readback). A mismatch
  makes the response `blocked` with `READ_MODEL_NOT_VERIFIED`; a purged historical read model is `unknown` with
  `READ_MODEL_PURGED`.
- Null fields mean unknown/not applicable; the schema of each `data` key says which fields may be null.

### 5.2 Errors

`{"error": {"code": "…", "message": "…", "request_id": "…"}}`. Codes: 400 `BAD_REQUEST`, `INVALID_PARAMETER`,
`REPEATED_PARAMETER`, `BAD_JSON`, `MISSING_BODY`, `BAD_CURSOR`, `CURSOR_SCOPE_MISMATCH`, `TEAM_REQUIRED`,
`PERSON_REQUIRED`, `BAD_IDENTITY_HEADER`; 401 `UNAUTHENTICATED`, `UNTRUSTED_PROXY`; 403 `FORBIDDEN`, `OUT_OF_SCOPE`,
`CSRF_INVALID`, `CROSS_SITE_REQUEST`, `ORIGIN_MISMATCH`, `SELF_REVIEW`; 404 `NOT_FOUND` (and resource-specific
`*_NOT_FOUND`); 405 `METHOD_NOT_ALLOWED`; 409 `IDEMPOTENCY_CONFLICT`, `STALE_VERSION`, `CURSOR_STALE`,
`POLICY_MISMATCH`, `SOURCE_RUN_NOT_COMPLETE`, `PLAN_NOT_CURRENT`, `RUN_NOT_CANCELLABLE`; 413 `PAYLOAD_TOO_LARGE`; 415
`UNSUPPORTED_MEDIA_TYPE`; 422 `INVALID_BODY`, `TOO_MANY_CANDIDATES`, `MIXED_TEAM_SHIFT`, `UNSUPPORTED_CHANGE`; 500
`INTERNAL_ERROR` (no stack trace or payload in the body); 503 `REPOSITORY_UNAVAILABLE`, `STORAGE_BUSY`. Non-API paths
render `error.html` for 401/403/404.

### 5.3 Pagination

Lists that can exceed one page take `limit` (1–500, policy `api.page_default` = 100, `api.page_max` = 500) and
`cursor` (≤ 2,048 chars). A cursor is base64url of `{op, subject, scope, filters, revision, keyset}` plus a 16-byte
HMAC-SHA256 tag (key = SHA-256(`FOCUS_CURSOR_V1\0` + session secret)). Keyset pagination (the last row's ordered key),
never SQL `OFFSET`. A cursor from another subject/scope/filter is 400 `CURSOR_SCOPE_MISMATCH`; a cursor whose revision
no longer matches the current revision stamp is 409 `CURSOR_STALE`.

### 5.4 Revision stamp and caching

The SQL revision stamp includes source, executable plan, forecast plan and observation head versions, the sum of evaluation head versions for that scope and the planning policy ID. The sum advances even when a corrected shift is below the highest version in the group. Dated performance reads additionally bind the grading policy, amendment evidence and clock minute for deadlines. An undated period never reuses a cached response.

Application caches use a bounded LRU with a 16 MiB serialized key and response budget per worker. Cache keys include subject, permission scope, grants, operation, filters and revision. Identical simultaneous requests for a dated summary or job page within that worker can wait up to five seconds for one result. A waiter checks freshness again and rejects a changed revision. Errors never enter the cache. Live dispatch remains uncached.

Performance Over Time presents the summary before loading its first 50 job groups. Mismatched policy, team-shift count or revision invalidates the view. A transient job lookup failure permits independent retry. For all outcomes SQL ranks complete groups and returns selected units plus full-period totals with unknown amounts preserved. Filtered reads still use the scoped streaming fold. No period request loads a planning artifact or invokes the scheduler.

## 6. Commands

Common rules for every POST: grants checked; scope checked before fetch; body validated against `body_schema`
(`additionalProperties: false`, so a client can never send server facts); `idempotency_key` required
(`^[A-Za-z0-9._:-]{8,128}$`); a durable `focus.WorkerRun` row is inserted (`Kind`, `ScopeKey`, `IdempotencyKey`,
`Role`, `RequestedBy`, `RequestSha`, `RequestPayload` with server-derived facts under `_server`, `BudgetSeconds`);
reply 202 with the run view `{run_id, kind, status, created_at, updated_at, attempts, budget_seconds,
result_receipt, error, replayed}` and reason `QUEUED` ("poll /api/v1/runs/{run_id}"). Same key with a different request
→ 409 `IDEMPOTENCY_CONFLICT`. Budgets are validated against the schema range and **never silently clamped**: a request
above the configured maximum is 422 `INVALID_BODY` naming the maximum (the first build clamped silently).

| Method | Path | Operation | Grants | Body (* required) | Worker kind / role | Specific rules |
| --- | --- | --- | --- | --- | --- | --- |
| POST | `/schedule-runs` | `create_schedule_run` | manager, source_worker, scenario_planner | source_run_id\*, policy_id\*, budget_seconds\* (0.1–600), purpose (EXECUTABLE/FORECAST), idempotency_key\* | `schedule` / app | Policy must be active (409 `POLICY_MISMATCH`); run must exist in scope (404 `SOURCE_RUN_NOT_FOUND`) and be COMPLETE (409 `SOURCE_RUN_NOT_COMPLETE`). The worker never stages, signs or promotes. |
| POST | `/scenarios` | `create_scenario` | scenario_planner, manager | source_run_id\*, changes\* (1–20 typed items), budget_seconds\* (1–600), idempotency_key\* | `scenario` / app | Changes per `29` and `focus/analytics/scenarios.py`; unknown type → 422 `UNSUPPORTED_CHANGE`; result purpose SCENARIO, never publishable. |
| POST | `/amendments` | `create_amendment` | team_lead, manager | plan_id\*, expected_version\*, change\* `{kind: ADD_EMERGENCY_WORK, team, shift_id, phase_id}`, reason\*, idempotency_key\* | `amendment` / evaluator | Team in scope first; goal of record must exist (404 `GOAL_NOT_FOUND`); expected_version = goal's amendment count (409 `STALE_VERSION`); refused outside the shift (`SHIFT_NOT_STARTED`, `SHIFT_ENDED`) and for a plan that is not the shift's plan of record (`PLAN_NOT_OF_RECORD`). |
| POST | `/disruption-claims` | `create_disruption_claim` | team_lead, manager | goal_id\*, unit_ids\* (1–200 unique), cause\* (8 codes), evidence_ids\* (≤ 50), notes\* (≤ 2,000), origin_team, executing_team, supersedes, idempotency_key\* | `disruption_claim` / evaluator | Notes ≥ 10 characters for SAME_TEAM_PREDECESSOR and DURATION_OVERRUN. A claim is evidence, never relief. |
| POST | `/excusal-decisions` | `create_excusal_decision` | excusal_decider | claim_ids\*, decision\* (APPROVED/REJECTED/PENDING), unit_ids\*, notes\*, expected_version\*, review_track (STANDARD/PLAN_CHURN), supersedes, idempotency_key\* | `excusal_decision` / evaluator | Grading v2 rejects all manual decisions with HTTP 403 `MANUAL_REVIEW_DISABLED`. The worker also rejects previously queued decisions. V1 requires claims on one goal (404 `CLAIM_NOT_FOUND`), independent review (403 `SELF_REVIEW`) and the current decision count as expected_version. |
| POST | `/ie-reviews` | `create_ie_review` | IE | job_id\*, standard_revision\* (≤ 160), proposal_kind\* (DURATION/CREW_DEMAND/CERT_REQUIREMENT/PRECEDENCE/DATA_DEFECT), proposed_correction\* (≤ 2,000), reason\* (≤ 2,000), idempotency_key\* | `ie_review` / evaluator | Never rewrites an issued goal (`AffectsIssuedGoals` = 0). |
| POST | `/reported-observations` | `create_reported_observation` | mechanic, team_lead | job_id\*, phase_id, kind\* (COMPLETED/BLOCKED), effective_at\*, notes\* (≤ 400), idempotency_key\*, reason, predecessor_job_id, predecessor_soi, item_ref | `reported_observation` / evaluator | Job in scope (404 `JOB_NOT_FOUND`). Mechanics can report only assigned work. Both kinds remain unverified and grant no credit or relief. See §12.3 for blocker fields and routing. |
| POST | `/explanations` | `create_explanation` | all readers | plan_id\*, candidate_ids\* (≤ 20), locale (en-US), idempotency_key\* | `explanation` / app | Plan must be the current EXECUTABLE head (409 `PLAN_NOT_CURRENT`); candidates in scope (404 `CANDIDATE_NOT_FOUND`); one team-shift (422 `MIXED_TEAM_SHIFT`). **The web only enqueues**; the worker builds fact rows (prompt 29). |
| POST | `/dispatch-checks` | `create_dispatch_check` | team_lead, manager | plan_id\*, assignment_ids\* (1–50), idempotency_key\* | `dispatch_check` / app | Rechecks current facts for the listed actions and writes `focus.DispatchCheck` (+ `RepairRequest` when blocked). |
| POST | `/runs/{run_id}/cancel` | `cancel_run` | requester or manager | reason (≤ 200) | — | Queued → cancelled; running → durable cancel request (`CancelRequestedAtUtc`); finished → 409 `RUN_NOT_CANCELLABLE`. Returns 200. |

## 7. Read operations

All reads require one of the reader grants unless noted (`ALL` = every grant except `installer`). Params are query
parameters unless shown in the path; every list operation pages (§5.3). "Read models" names the SQL objects in schema
`focus` (S05–S07 projections are named by their dictionary pages).

### 7.1 Context, plans, runs and operations

| Path | Operation | Grants | Params | `data` keys | Read models |
| --- | --- | --- | --- | --- | --- |
| `/context` | `get_context` | public | — | choices{teams, lines, obligation_dates, default_date}, identity{authenticated, subject, display_name, provider, demo, persona, grants}, scope{all_teams, teams, person, label}, csrf_token, mode, platform, scope_key, source{run_id, head_version, cutoff_utc, updated_at, freshness_hours}, plans{EXECUTABLE, FORECAST: {plan_id, head_version, accepted_at, manifest_ok}}, policy{policy_id, status, hash_prefix}, shift{now, current_shift_id, next_shift_start_utc}, evidence{observation_run_id, as_of, feeds}, capabilities{forecast, executable_plan, dispatch, explanations{deterministic, provider}, solver, mcp, observations, economics, gridiron{enabled, player_cards}}, demo_personas[] | SourceHead, SourceRun, PlanHead, PublishedPlan, PlanProjectionManifest, Policy, ObservationHead, ObservationFeedReceipt |
| `/plans/{plan_id}` | `get_plan` | ALL | plan_id | plan_id, accepted, verified, current, purpose, capability, accepted_at, accepted_by_role, key_id, signature_domain, head_version, source_run_id, snapshot_id, policy_id, policy_sha, planned_for_shift, frozen_goal_ids, validations{final, detached, readback: {valid, checks_run, required_skips, violations}}, candidate{algorithm_version, stop_reason, solver_status, global_optimality_proven, cost_steering, objective_summary}, manifest{sha, row_counts, verified} | PublishedPlan, PlanHead, PlanProjectionManifest, ValidationReceipt, CandidatePlan (header) |
| `/runs/{run_id}` | `get_run` | requester or manager/source_worker/signer | run_id | the run view | WorkerRun |
| `/pipeline-runs` | `list_pipeline_runs` | manager, source_worker, signer, IE | limit, cursor | runs[{pipeline_id, target_shift, mode, status, cutoff_utc, window_minutes_used, within_budget, accepted_after_shift_start, cost_steering{executable, forecast}}] | PipelineRun |
| `/pipeline-runs/{pipeline_id}` | `get_pipeline_run` | same | pipeline_id | steps[{step, role, status, attempts, duration_ms, error_code}], window{budget_minutes, data_cut, plan_and_dashboard_ready_at, minutes, within_budget, late, step_seconds}, status_report_summary | PipelineRun, PipelineStep |
| `/source-runs` | `list_source_runs` | manager, source_worker, IE, supply_chain, QA | limit, cursor | runs[{source_run_id, status, mode, cutoff_utc, capture_skew_minutes, datasets{ROWS, CERTIFIED_EMPTY, EMPTY_UNCERTIFIED, FAILED, NOT_PROBED}, reject_reason}] | SourceRun, SourceDataset (header) |
| `/source-runs/{source_run_id}` | `get_source_run` | same | source_run_id | datasets[{name, source_object, mandatory, receipt_status, rows, freshness_hours, source_timezone}], gap_counts | SourceRun, SourceDataset (header), ReadinessGap |

### 7.2 Objective, criticality and readiness (new in the rebuild)

| Path | Operation | Grants | Params | `data` keys | Read models |
| --- | --- | --- | --- | --- | --- |
| `/objective` | `get_objective` | ALL (cost fields need economics) | — | per purpose EXECUTABLE and FORECAST: plan_id, cost_steering (full/partial/none), message, aircraft, cost_known, rate_known, aircraft_without_rate[], due_date_known, aircraft_without_due_date[], past_due_when_planned, finish_known, finish_conditional, finish_unknown, aircraft_without_finish[], cost_unknown_by_reason{}, unplanned_open_jobs, unplanned_open_jobs_by_reason{} (largest first); window{…} of the pipeline that accepted the executable head | CandidatePlan (header), PlanAircraftOutcome, PlanJobDisposition, PipelineRun |
| `/criticality` | `get_criticality` | ALL (cost per day needs economics; weights and states visible to all) | purpose (default FORECAST) | aircraft, known, unknown, states{LATE, PAST_DUE, ON_TIME, NO_OPEN_WORK, FINISH_UNKNOWN, NO_RATE_OR_DUE_DATE}, highest_cost_per_day_usd, lines[{line, state, cost_per_day_usd, weight}] — weight `null` for unknown states, never 0 | PlanAircraftOutcome |
| `/readiness-gaps` | `list_readiness_gaps` | ALL (person-level entity keys redacted outside broad grants) | source_run_id (default head), code, scope, limit, cursor | totals_by_code[{code, effect, decision_ref, count}] (largest first), gaps[{seq, code, scope, effect, dataset, decision_ref, line, entity_key, detail}] | ReadinessGap |

### 7.3 Fleet, aircraft, jobs and standards

| Path | Operation | Params | `data` keys | Read models |
| --- | --- | --- | --- | --- |
| `/fleet` | `get_fleet` | — | aircraft[{line, model, customer, open_jobs, dispositions{…}, finish_state, finish_utc, due_utc, minutes_late, cost_state, controllable_cost_cents, criticality_state}], totals{aircraft, jobs, verified_complete, completion_known, completion_conditional, completion_unknown}, cutoff, forecast_plan_id, executable_plan_id, economics_visible, burndown[{day, finishing, remaining}], gaps (top 10 codes) | PlanAircraftOutcome, PlanJobDisposition, ReadinessGap, S05 aircraft census |
| `/aircraft/{line}` | `get_aircraft` | line (`^[1-9][0-9]{0,5}$`) | line, census, jobs (out-of-scope teams counted, not listed), cs{station, earliest, gate, due}, calendar{min, max, statuses}, forecast_completion, executable_completion, cost (economics grant), economics{rate_authority, rate_cents, due_basis}, shortages, timeline[{assignment…}], completion_history[{plan_id, accepted_at, finish_utc, finish_state}] | PlanAircraftOutcome (all accepted plans), PlanAssignment, PlanJobDisposition, S05 jobs/CS/calendar/shortages, S07 economics |
| `/jobs` | `list_jobs` | line, team, disposition (admitted/scheduled/blocked/quarantined/excluded/verified_complete/conditional/deferred), limit, cursor | jobs[{job_id, line, soi, description, team, status, disposition, reason_code, release_utc}], total | S05 jobs, PlanJobDisposition |
| `/jobs/{job_id}` | `get_job` | job_id | job, phases, predecessors, successors, internal_edges, releases, inspection, duration{basis, statistic, n, elapsed, crew_demand}, requirement{census_state, groups}, actual{start, complete, performed_elapsed, remaining_elapsed}, shortages, plan_outcome, assignments | S05 jobs/phases/edges/durations/shortages, S06 requirements, PlanAssignment, PlanJobDisposition |
| `/standards` | `get_standards` | line, limit, cursor | durations, requirements, inference, review_queue (weak durations, unknown requirements, team ties, data gaps), lines | S05 durations, S06 requirements/team inference, IEReview, ReadinessGap |
| `/ie-reviews` | `list_ie_reviews` (IE, manager, team_lead) | — | reviews | IEReview |

### 7.4 Operate, shift handoffs and support requests

| Path | Operation | Params | `data` keys | Read models |
| --- | --- | --- | --- | --- |
| `/support-inbox` | `get_support_inbox` (IE, ME, QA, fulfillment, supply_chain) | date, shift, line, cursor, limit | date, shift, line, reports, report_total, overruns | TeamShiftPerformance, Evaluation, Event, vCurrentEvaluation |
| `/team-lead` | `get_team_lead` | team, date, shift (1–3; defaults: only scoped team, current shift) | team, date, shift, shift_id, assessed_at (latest DispatchCheck), actions[{assignment_id, rank, job, phase_kind, line, start, end, crew[{person_id, role}], dispatchable, reasons[], checked_at, commitment_outcome, criticality}], counts{actions, dispatchable, blocked}, goal{goal_id, b0, units, versions{amendments}}, proposals[{job, phase, feasible, reasons}], proposal_reasons, commitment_outcomes | PlanAssignment, PlanCrewMember, DispatchCheck, CommitmentResult, FrozenGoal, GoalUnit, GoalAmendment, AdditionProposal |
| `/shiftbook` | `get_shiftbook` | team, date, shift | team, date, shift, shift_id, assignments (chronological, full crews), goal{b0, units, versions}, evaluation (current canonical), crew_count | PlanAssignment, PlanCrewMember, FrozenGoal, GoalUnit, vCurrentEvaluation |
| `/myday` | `get_myday` | person, date | person, teams, date, duties[{seq, kind, start, end, line, from_line, to_line, assignment, crewmates, regular_minutes, ot_minutes, readiness}], carry_in, totals_minutes{work, travel, wait, tool, other, ot}, current_duty_id, first_arrival, last_release, certifications[{cert_code, valid_from, valid_to, status}] | PlanDuty, PlanAssignment, PlanCrewMember, DispatchCheck, S06 holdings |
| `/gantt` | `get_gantt` | date, team, purpose (EXECUTABLE default) | date, team, purpose, shifts[{shift_id, start, end, protected[]}], people[{person_id, rows[{kind, start, end, line, phase_kind, ot}]}] | PlanDuty, PlanAssignment |
| `/turnover` | `get_turnover` | team, date, shift | team, shift_id, next_shift_id, goal_id, evaluation, open_units, automatic_relief, disruption_reports (current reports and detections under v2), pending_claims (v1 only, empty under v2), next_shift_actions, open_quality_holds, carry_in_next_shift | GoalUnit, vCurrentEvaluation, DisruptionClaim, PlanAssignment (next plan), PlanDuty (CARRY_IN) |

The support inbox defaults to the current production date or the local date outside an active shift.
It includes all three shifts and all aircraft in scope unless filtered. Reports use the server-recorded
shift and appear newest first. Each caller sees only reports routed to their support grants. Report totals
are null if the report history is unavailable. Fulfillment also receives LSCC routes. Only IE can
see elapsed and labor overruns, limited to the top 50 with coverage and omission counts. Other roles
receive `null` for `overruns`.

### 7.5 Plan: workforce, capacity, budget, supply, quality, commitments, economics, scenarios

| Path | Operation | Grants | Params | `data` keys | Read models |
| --- | --- | --- | --- | --- | --- |
| `/workforce` | `get_workforce` | ALL | date, shift | pools[{team, shift, date, n_executable, cap_executable (floor(85·N/100)), n_forecast, cap_forecast, virtual_count, activated, unknown_attendance, skill_demand[{cert, demanded, qualified}]}] | S06 pools/availability/eligibility, PlanCrewMember, PlanDuty |
| `/capacity` | `get_capacity` | ALL | date, purpose | pools[{team, shift, activated vs cap, utilization (duty ÷ available), ot_minutes, unknown_attendance}], unscheduled_reason_codes{} | S06 pools, PlanDuty, PlanJobDisposition |
| `/budget` | `get_budget` | ALL | date, purpose, line, limit, cursor | team_shifts[{team, shift, standard_person_minutes, planned_duty_minutes, nva_minutes, ot_minutes, capacity_minutes}], jobs[{job, flow_budget_minutes, planned_elapsed, crew}], lines | PlanAssignment, PlanDuty, S05 durations |
| `/shortages` | `get_shortages` | ALL | line, limit, cursor | shortages[{record_id, line, item, used_on, root_job, descendants, ecd, receipt_status (RECEIVED/ETA_CONDITIONAL/UNKNOWN/REOPENED), forecast_floor_utc, release_status, blocked_jobs}], by_status, total | S05 shortages/part milestones, PlanJobDisposition |
| `/quality` | `get_quality` | ALL | — | holds[{job, phase_kind (IP_QA/FINAL_QA/OTHER_BUYOFF), minutes, location_known, scheduled, inspector_pool}], demand_minutes_by_shift, qa_pools, competition[{shift, demand, qualified_inspectors}], counts{total, scheduled, blocked} | S05 phases, S06 QA pools, PlanAssignment |
| `/commitments` | `get_commitments` | ALL | — | delivery[{line, original_date, current_date, pending_date, confirmation_count, last_decision, raw_projection, risk, safety_alert}], tasks[{plan_id, line, job, day_offset, outcome, attempt1, attempt2, reason}], task_outcomes{KEPT, CREW_CHANGED, MOVED, DEFERRED, UNSAFE, OUT_OF_HORIZON, COMPLETED} | vDeliveryCommitmentState, DeliveryCommitmentObservation, CommitmentResult |
| `/economics` | `get_economics` | manager, scenario_planner | — | plans{EXECUTABLE, FORECAST: {known_total_cents, conditional_total_cents, controllable_known_cents, unavoidable_cents, unknown_lines[], complete_fleet (bool)}}, lines[{line, rate_authority, daily_rate_cents, due_utc, finish_utc, minutes_late, controllable_cents, unavoidable_cents, marginal_day_cents, cost_state, reason}], terms_note | PlanAircraftOutcome, CandidatePlan (header), S07 economics |
| `/scenarios` | `list_scenarios` | ALL | — | scenarios[{scenario_id, status, created_at, changes_summary, baseline_valid, scenario_valid}], inputs (allowed change types and ranges) | Scenario |
| `/scenarios/{scenario_id}` | `get_scenario` | ALL | scenario_id | status, capability (SCENARIO_ONLY), changes, baseline_valid, scenario_valid, notes, comparison{lines[{line, baseline_finish, scenario_finish, delta_minutes, baseline_cost, scenario_cost}], travel, ot, commitments, check_receipts} | Scenario, CandidatePlan (header), ValidationReceipt (header) |

### 7.6 Perform: scores, claims, rollups, recognition, history, twin

| Path | Operation | Params | `data` keys | Read models |
| --- | --- | --- | --- | --- |
| `/performance` | `get_performance` | shift_id (`^[A-Za-z0-9._-]{1,32}:[0-9]{4}-[0-9]{2}-[0-9]{2}:S[1-3]$`), team | shift_id, team, goals[{goal_id, team, status, score, grade, components{b0, b, e, d, cp, u, uc, o, base, final}, attainment_a, adherence_h, units[{unit_id, job, origin, minutes, outcome, causes, verified_at}] (DETAILS_EXPIRED after 90 days), offplan[], oos[]}], pooled{status, score, grade, components}, diagnostics{swap, executability} (`15` §5.2–§5.3: exact text plus display decimals; never ranked; change no score), policy{policy_id, status} | vCurrentEvaluation, EvaluationEvidence, TeamShiftPerformance |
| `/performance/history` | `get_performance_history` | team | series[{shift_id, score, status, revision}] | TeamShiftPerformance, Evaluation (header) |
| `/performance/rollup` | `get_performance_rollup` | level (team/superintendent/business_unit, default business_unit), node, period (shift/day/week/rolling30/month/quarter/year/custom, default day), date, shift, by (none/shift/day/week/month/quarter), target (0–100, default 80), from, to (custom ≤ 400 days) | level, node, choices, team_shifts, unscored, official{status, score, grade, components}, partial{score, scored, missing} (labeled, never official), children[], series[], spread{teams, at_or_above_target, lowest, highest, range, grades}, diagnostics{swap, executability} (pooled by sums, `15` §5.2–§5.3; never ranked), attribution_notes, period{start, end, kind} | TeamShiftPerformance (pooled in Python), JobOutcome |
| `/performance/jobs` | `get_performance_jobs` | level, node, period, date, shift, group (job/job_aircraft), outcome (all/done/missed/excused/open/unplanned/out_of_sequence/no_plan), limit (default 50), from, to | jobs[{soi, description, line?, planned_minutes, done, missed, excused, unplanned, out_of_sequence, causes{}}], team_shifts, totals | JobOutcome, JobName |
| `/disruption-claims` | `list_disruption_claims` | shift_id, team, include_units | automatic_relief, goals[{goal_id, claims[], decisions[], decision_version, of_record?, units?}], known_at | DisruptionClaim, ClaimUnit, ExcusalDecision, DecisionUnit, FrozenGoal |
| `/recognition` | `get_recognition` | team | events[{type, team, value, units, created_at, revision}] | RecognitionEvent |
| `/progression` | `get_progression` | team | teams[{team, xp, level, next_threshold, badges}], inflation{awards_per_team_week} | vTeamXp, BadgeAward, RecognitionEvent |
| `/arena` | `get_arena` | period (week default) | standings[{team, pooled score, status, team_shifts}] (pooled exactly), recent_events | TeamShiftPerformance, RecognitionEvent, BadgeAward |
| `/development` | `get_development` | — | proposals, skill_gaps[{cert, demanded_slots, qualified_people, expiring_30d}], progression (XP is never certification) | IEReview, S06 eligibility, vTeamXp |
| `/history` | `get_history` | limit, cursor | plans[{plan_id, purpose, accepted_at, head_version}], evaluation_series[{series, revisions}], corrections, delivery_changes | PublishedPlan, Evaluation (header), DeliveryCommitmentObservation |
| `/twin` | `get_twin` | team, date, shift, line | twin_key, built_at, reconciliation{ok, checks[]}, cells[{team, shift_id, line, layer, person_minutes, duty_minutes, jobs}], totals{layer…}, unknown{…}; missing build → status unknown `TWIN_NOT_BUILT` | TwinCell, TwinBuild |
| `/explanations/{explanation_id}` | `get_explanation` | explanation_id | items (deterministic rank), outcome (DETERMINISTIC/VALIDATED/FALLBACK), provider, audit{request_sha, prompt_sha, response_sha}; costed facts need economics | Explanation |

### 7.7 Simulation and Gridiron

- `/api/v1/sim/*` (11 read operations: overview, aircraft, performance, excusals, recognition, dispatch, gantt, capacity,
  supply, methods, profile) belong to the floor simulation (prompt 30). Every payload is labeled `synthetic: true` and
  `status_label: "DEMONSTRATION"`; all-teams scope required. They are registered through the same registry and follow
  this page's envelope, but they read the simulator's own store, never production read models.
- `/api/v1/gridiron/*` is reserved for Gridiron (prompts 24, 25, 28). Its operations, `data` keys, policy gates
  (player cards off in live mode until the owner decides) and read models are defined in `12_GRIDIRON.md`; they are
  registered in the same registry, are read-only, and are MCP tools only if `12_GRIDIRON.md` says so.

## 8. MCP (read-only, off by default)

Protocol version `2025-06-18`; server info `{"name": "focus-scheduling", "title": "FOCUS Manufacturing Scheduling",
"version": "<package version>"}`. Transports: Streamable HTTP `POST /mcp` (one JSON-RPC message per request; batches →
400; notifications → 202) only when `FOCUS_MCP_ENABLED=true`, with the same identity, grants, scope and same-origin
checks as REST; stdio `python -m focus.cli mcp-stdio [--persona …]`. Methods: `initialize` (instructions: "Read-only
access to canonical FOCUS projections. Null means unknown, never zero. Scheduling, signing, promotion and grading are
not available through MCP."), `ping`, `tools/list`, `tools/call`, `resources/list`, `resources/templates/list`,
`resources/read`. Tools = every read operation (annotations readOnlyHint true, idempotentHint true, destructiveHint
false, openWorldHint false); commands are never tools. Resources: `focus://context`, `focus://fleet`,
`focus://performance`, `focus://twin`, `focus://objective`; templates `focus://aircraft/{line}`,
`focus://jobs/{job_id}`, `focus://plans/{plan_id}`, `focus://runs/{run_id}`, `focus://scenarios/{scenario_id}`,
`focus://explanations/{explanation_id}`. JSON-RPC errors −32600, −32601, −32602, −32603, −32700.

## 9. Design system

### 9.1 Tokens (`focus/web/static/css/focus.css`, `:root`)

| Token | Value | Use | Contrast (verified) |
| --- | --- | --- | --- |
| `--bg` | `#f3f6fb` | app background | — |
| `--surface` | `#ffffff` | cards, tables | — |
| `--text` | `#17243b` | body text | 14.3:1 on `--bg`, 15.6:1 on `--surface` |
| `--muted` | **`#5b6b82`** | secondary text | 5.0:1 on `--bg`, 5.4:1 on `--surface` |
| `--primary` | `#1764df` (hover `#1153bd`) | links, primary buttons, focus ring | 5.35:1 on white; white text on it 5.35:1 |
| `--primary-ink` | `#ffffff` | text on primary | — |
| `--border` | `#dce5f0` | borders (decorative only; never the only boundary of an input) | — |
| `--success` | `#177a4b` | success text and marks | 5.35:1 on white |
| `--warning` | `#b06b00` | warning **marks and fills only** (icons, bars, badges with text in `--warning-ink`) | 4.24:1 on white — non-text only (≥ 3:1) |
| `--warning-ink` | **`#8a5300`** | warning text | 6.3:1 on white, 5.7:1 on `--warning-bg` |
| `--error` | `#b42335` | error text and marks | 6.5:1 on white |
| `--info-bg`, `--success-bg`, `--warning-bg`, `--error-bg` | `#eaf1fd`, `#e7f5ee`, `#fdf3e2`, `#fbe9ec` | state card backgrounds | text on them uses `--text` or the matching ink |
| `--font` | `system-ui, -apple-system, "Segoe UI", sans-serif` | all text | — |
| `--mono` | `ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` | ids, codes | — |
| `--radius` / `--gutter` / `--gap` | `12px` / `16px` / `8px` | cards, page gutters, grid gaps | — |
| `--shadow` | `0 3px 12px rgba(23,36,59,0.08)` | iOS cards (Classic: none) | — |
| `--header-h` / `--nav-w` | `56px` (Classic 48 px) / `240px` | header, side nav | — |

Two corrections to the first build's palette (both measured): `--muted #64748b` gave 4.39:1 on `--bg` (fails AA for
normal text) and is replaced by `#5b6b82`; warning text in `#b06b00` gave 4.24:1 on white and now uses `--warning-ink`.
Type: body 14 px / 1.45; h1 24 px, h2 20 px, h3 16 px; metric label 12 px uppercase; metric value 22 px (Classic 18 px;
19 px ≤ 760 px); code 12.5 px. Never smaller than 12 px.

### 9.2 Charts and Gantt

- Charts are inline SVG built by `static/js/charts.js` (`barChart`, `lineChart`, `stackedBars`, `heatmap`, `gantt`),
  each with a title, labeled axes, a one-sentence text summary and a collapsed "Values (n)" `<details>` table (≤ 600
  values). Values are never shown only as color: every series also has a label, pattern or shape.
- Series palette (each ≥ 3:1 on white, verified by test): `#1764df, #d9480f, #2b8a3e, #ae3ec9, #e8590c, #1098ad,
  #5c940d, #c2255c, #3b5bdb, #b35c00, #0b7285, #862e9c` (the first build's `#f08c00` measured 2.48:1 and is replaced by
  `#b35c00`).
- Gantt bars: WORK = `--primary`, TRAVEL `#7c8aa5` (3.5:1), WAIT = `--warning`, inspection work = `--success`, TOOL/OTHER
  `#5b6476`, CARRY_IN hatched `--muted`, overtime = inset `--error` underline; dashed shift starts; 3-hour ticks;
  protected breaks shaded; every bar has an accessible name ("WORK 06:15–08:15 line 1301 job A1").

### 9.3 Shells and breakpoints

- **iOS layout** — rounded 16 px cards with shadow; horizontally scrollable chip view selector (`role=tablist`);
  collapsible 240 px side nav on desktop (max content width 1,440 px); bottom tab bar ≤ 760 px with tabs Team Lead,
  My Day, Fleet (Management), Performance, More (min 56 × 44 px targets, safe-area inset, content padding-bottom 84 px).
- **Classic layout** — persistent 240 px sidebar on desktop; compact 48 px header; flat 6 px cards without shadow;
  table-focused content; mobile drawer with the same views and API.
- **Breakpoints** — ≤ 1,100 px: three-column grids → two; ≤ 860 px: nav becomes an off-canvas drawer, toggle shown,
  layout switch hidden, single-column grids; ≤ 760 px: metric grid two columns, score metric full width, bottom nav,
  second components column hidden. Verified widths: **375, 390, 820, 1,280** px.
- Tables: sticky header, `max-height: 70vh`, horizontal overflow contained inside the card (`overflow-x: auto`), visually
  hidden caption, `scope="col"` headers. The page itself never scrolls horizontally.
- `prefers-reduced-motion: reduce` sets every animation/transition to 0.01 ms.

## 10. Data states

| State | Source | Treatment |
| --- | --- | --- |
| loading | client | Skeleton card; view host `aria-busy="true"`; no numbers. |
| ready | `status: ready` | Content plus the bindings line under the title: "source <id> · plan <id> · <purpose> · policy <id> · evaluation <id> · as of <site time>" (`data-testid="bindings"`). |
| empty | `status: empty` | Dashed card with the reason ("No shortages are active for this aircraft"). Only for certified-empty results. |
| unknown | `status: unknown` | Info card listing typed reasons and each `next_action`; known parts still shown and labeled. |
| blocked | `status: blocked` | Warning card with reason and next action (sign in, scope, disabled feature, unverified read model). |
| stale | `status: stale` | Warning banner above visible data with the newer head or source age. |
| error | HTTP error | Alert card (`role="alert"`) with status, code, message and request id. |

Times render in the site zone (`<meta name="focus-site-tz">`, policy `shift.timezone`). Exact rationals render through
one formatter (`fmtRational`) with stated precision; money null → "unknown"; a score with status `neutral` renders
"no score — neutral (no plan or all excused)", `unknown` renders "no score — unknown (<reason>)". No hard-coded
"Ready", "100" or "optimal" anywhere in templates or scripts.

## 11. Pages, navigation and the view registry

### 11.1 Landing page

Title "FOCUS Manufacturing Scheduling" and subtitle; readiness grid (`aria-busy`, `aria-live="polite"`) with metric
cards Source run, Accepted executable plan, Accepted forecast plan, Policy (status DEMONSTRATION/OFFICIAL); primary
button "Open scheduling workspace" (→ `/dashboard`); "API reference" (→ `/api/docs`); fixture-only "Demo sign-in" form;
fixed bottom-right `nav.layout-chooser` with buttons "New iOS Design" (→ `/dashboard`) and "Classic View"
(→ `/dashboard/classic`). Both lead to the same data and controls.

### 11.2 Workspace and routing

`workspace.html` = header partial (brand, "Source <run> · Plan <id> · as of <time> · <scope>", user chip, sign in/out,
layout switch) + `.shell` (side nav grouped Operate / Plan / Perform / Improve / Supplementary / Gridiron + content:
view selector + view host) + bottom nav. `static/js/workspace.js` loads `/api/v1/context` first (CSRF, header meta);
unauthenticated → blocked card "Sign in to see your scoped views." Hash routing `#<view-id>?params` opens `team-lead`
by default. ME and fulfillment open `inbox` by default. Unknown views fall back to `team-lead`. The
`#more` list includes the inbox only for identities with a support inbox grant. Each render goes into a detached container and only the
latest render token is swapped in; `aria-current="page"` on the nav link; chip `aria-selected`; the first `h1` receives
focus. Commands poll `GET /api/v1/runs/{id}` every 800 ms for up to 120 s and say "queued — not a result yet" meanwhile.

### 11.3 View count (reconciled)

The first build's coverage report said 22 views; its code registered 23 (17 operational + 6 supplementary; the report
predated `rollups`). The rebuild registers **25 FOCUS views, 17 operational and 8 supplementary** (including the restricted `inbox`)
plus the Gridiron views registered by prompt 28 (ids prefixed `gridiron-`, defined in `12_GRIDIRON.md`). The UI test
matrix covers every registered view × 2 layouts × 4 widths.

| Group | View ids |
| --- | --- |
| Operate | `team-lead`, `mechanic`, `supply`, `gantt`, `shiftbook`, `myday` |
| Plan | `management`, `staffing`, `scenario`, `project`, `budget`, `commitments`, `economics`, `capacity` |
| Perform | `performance` |
| Improve | `ie`, `development` |
| Supplementary | `inbox`, `quality`, `twin`, `arena`, `turnover`, `history`, `rollups`, `objective` |
| Gridiron | defined in `12_GRIDIRON.md` |

## 12. The 17 operational views

Each view module is `focus/web/static/js/views/<id>.js`, exports `render(host, params, api)`, uses only `/api/v1`
reads and commands, and supports all seven states. Metric cards show a value plus its evidence state, never a
decorative zero.

### 12.1 Team Lead (`team-lead`) — Operate
- **Audience:** team leads (one scoped team); managers choose a team.
- **Reads:** `/team-lead?team&date&shift`, `/explanations/{id}`. **Commands:** `POST /amendments`, `POST /explanations`,
  `POST /dispatch-checks`.
- **Widgets:** metrics Actions (shift id), Dispatchable now (assessed at), Blocked, Goal B0 (person-minutes); card
  "Ranked actions" — server rank (dispatchable first, then the one ranking `ranked_actions`), each with job, phase kind,
  line, start–end, exact crew (names only for in-scope people), current dispatch reasons from the latest DispatchCheck
  with its checked-at time, commitment outcome and aircraft criticality (reported only); card "Emergency additions
  (proposals)" — feasible proposals with reasons, none outside the shift (`SHIFT_NOT_STARTED` / `SHIFT_ENDED`); card
  "Why this order?" — explanation of the top five (validated provider text or the deterministic explanation, grounded
  facts, audit hashes); button "Recheck now" (dispatch-check command).
- **States:** blocked `NO_TEAM_SCOPE`; stale when the latest DispatchCheck is older than the source freshness policy;
  unknown when no executable plan covers the shift.
- **Drill-downs:** action → Job detail (`/jobs/{id}`); crew member → My Day (in scope only); proposal → amendment form.

### 12.2 Management (`management`) — Plan
- **Audience:** managers. **Reads:** `/fleet`, `/capacity`, `/objective`, `/readiness-gaps`, `/performance/rollup`
  (business unit, day).
- **Widgets:** metrics Aircraft (jobs in WIP), Verified complete jobs, Completion known / conditional / unknown,
  Economics visible or withheld, Cost steering (forecast) badge; cards Fleet (per aircraft: finish state, due, minutes
  late, cost state, criticality), Burndown (remaining jobs by day), Capacity summary, Readiness gaps (code, scope,
  effect, count, decision ref), "Is the objective working?" (cost_steering message, lines without rate/due/finish),
  Plan executability (pooled adherence, unexcused shortfall share, excused share by cause and causing team, the
  plan-quality alarm, swap-watch flags; `15` §5.2–§5.3; diagnostics, never ranked).
- **States:** unknown with reasons when the forecast head is missing; economics withheld → `ECONOMICS_RESTRICTED`.
- **Drill-downs:** aircraft → Project; gap code → Objective & Readiness panel filtered by code.

### 12.3 Mechanic (`mechanic`) — Operate
- **Audience:** mechanics (own person only). **Reads:** `/myday`. **Commands:** `POST /reported-observations`.
- **Widgets:** the My Day content for the signed-in person plus "Report a completion or blocker" (job, phase, time, notes) with the
  sentence "A report is recorded as a claim. It never earns credit."; certification readiness (valid / expiring within
  30 days / expired) for the person's upcoming duties.
- **States:** blocked `PERSON_REQUIRED` when the identity maps to no person.

All reports require nonblank notes. With `kind=COMPLETED`, omit blocker fields.
With `kind=BLOCKED`, supply a reason and the details below. Reports go to the
support inbox. They do not change the network, lift a hold or establish an excuse.

| Reason | Required details | Recipients |
|---|---|---|
| `PREDECESSOR` | Identify the unfinished job. | ME and IE |
| `MISSING_PREDECESSOR` | Identify the missing prerequisite and explain why it must finish first. | ME and IE |
| `WRONG_PREDECESSOR` | Identify the incorrect prerequisite and describe the correction. | ME and IE |
| `UNKNOWN_PREDECESSOR` | Describe the work and location in notes. Omit predecessor fields. | ME and IE |
| `MECHANIC_DAMAGE` | Describe the damage and location in notes. Follow the site's formal damage procedure. | QA, ME and IE |
| `SEARCHING_FOR_PARTS`, `LOST_PART` | Enter the part number in `item_ref` and describe where it was sought or last seen. | Fulfillment, LSCC and Supply Chain |
| `WRONG_ETRAC_JOB` | Enter the eTRAC reference in `item_ref` and include it in notes. My Day includes it automatically. | Fulfillment, LSCC, Supply Chain, ME and IE |
| `MISSING_TOOL` | Enter the tool number in `item_ref`. | LSCC |
| `MISSING_KIT`, `MISSING_PART`, `LATE_PART` | Enter the kit or part number in `item_ref`. A late part remains a scheduling constraint. | LSCC and Supply Chain |
| `QA`, `LIAISON` | Describe the support needed. The reference is optional. | QA or Liaison Engineering respectively |

For an identified predecessor, send exactly one of `predecessor_job_id` (full ID)
or `predecessor_soi` (exact job number, up to 40 characters). The job must differ
from the affected job and exist on the same aircraft. Numbers with multiple
matching revisions require the full ID. The API pins that identity when it
queues the request. The evaluator rechecks the ID and aircraft before recording
a report. The direct Python command requires the full ID. The reference limit
is 160 characters and the notes limit includes the eTRAC reference.

### 12.4 Industrial Engineering (`ie`) — Improve
- **Audience:** IE. **Reads:** `/standards`, `/ie-reviews`, `/performance/rollup` (repeat-miss jobs). **Commands:**
  `POST /ie-reviews`.
- **Widgets:** cards Duration standards (basis FLOW_STANDARD/REWORK_P75/…, statistic, n, sample window, crew demand),
  Certificate requirements (census state required / affirmatively none / unknown), Team authority (inference basis,
  ties, department fallbacks), review queue (weak durations, unknown requirements, team ties, data gaps) with
  provenance; repeat-miss jobs (SOIs missed unexcused or claimed `DURATION_OVERRUN` by ≥ 3 distinct team-shifts in 14
  days, `15` §5.3) as review candidates; proposal form (kind, correction, reason). Issued goals are never changed by a
  proposal, and FOCUS never opens a review on its own.

### 12.5 Staffing (`staffing`) — Plan
- **Audience:** managers. **Reads:** `/workforce?date&shift`, `/capacity`.
- **Widgets:** metrics Executable N / cap, Forecast N / cap (including nominal and virtual), Unknown attendance,
  Activated / activation cap; per pool table (team, shift, date, members present/absent/unknown, skill demand vs
  qualified people); virtual support people always labeled VIRTUAL — FORECAST ONLY.

### 12.6 Supply Chain (`supply`) — Operate
- **Audience:** supply chain. **Reads:** `/shortages` (paged).
- **Widgets:** metric Shortages (by status); table: record, line, item, used-on, root job, descendant impact (blocked
  jobs), ECD versus confirmed receipt (RECEIVED, ETA_CONDITIONAL, UNKNOWN, REOPENED), forecast floor (end of ECD local
  day for date-only), release status. A past ECD without receipt is shown as "ECD passed — no receipt", never received.

### 12.7 Scenario (`scenario`) — Plan
- **Audience:** scenario_planner / manager (others read results). **Reads:** `/scenarios`, `/scenarios/{id}`.
  **Commands:** `POST /scenarios`, `POST /runs/{id}/cancel`.
- **Widgets:** cards Stored scenarios, New scenario (typed change builder with allowed ranges; otherwise "needs the
  scenario planner or manager grant"); result metrics Status, Changes, Baseline valid, Scenario valid; Notes;
  Completion and cost by aircraft (baseline vs scenario, delta); every result labeled SCENARIO ONLY — not a plan.

### 12.8 Shift Performance (`performance`) — Perform
- **Audience:** everyone in scope. **Reads:** `/performance?shift_id&team`, `/disruption-claims?shift_id`.
  **Commands:** `POST /disruption-claims`. Only historical grading v1 allows `POST /excusal-decisions`.
- Under v2 the disruption panel distinguishes reports entered by people from automatically detected events.
  The evaluator excuses eligible missed work only from verified evidence. Reports alone never grant relief.
  Ordinary late or lost parts, parts searches and mechanic damage are ineligible. A verified correction of
  an eTRAC hold applied to the wrong job may qualify. Long flows help Industrial Engineering assess standards.
- **Widgets:** shift picker; pooled card "Factory (pooled)" / "Your scope (pooled)" from the stored aggregate; per goal:
  metrics Score (with status official/demonstration/neutral/unknown), Grade, Base (before OOS), Attainment A, Adherence
  H; components table (B0, B, E, D, Cp, U, Uc, O, base, final, person-minutes); units table (work, origin, minutes,
  outcome, causes including DONE_BEFORE_SHIFT and NO_REASON_ON_RECORD, verified at; DETAILS_EXPIRED after 90 days);
  off-plan output (credited / not credited — out of sequence by choice), OOS (charged once / evidence only),
  "Disruption reports" (v1 shows independent review), "How the canonical score is formed"
  (the D-27 formula with this goal's numbers, read from the evaluation),
  beside the score, the swap watch (possible-swap minutes, the silently missed units, `SWAP_WATCH` / `SWAP_WATCH_MUST`
  flags) and plan executability (`15` §5.2–§5.3), labeled diagnostics and never ranked; each unit shows its frozen tier
  and tier reason.
- **Parity:** iOS and Classic show identical numbers (A63).

### 12.9 Project (`project`) — Plan
- **Audience:** everyone. **Reads:** `/aircraft/{line}`.
- **Widgets:** metrics Line (model · customer), CS gate (station, gate date, due instant), Forecast completion (state),
  Modeled cost (withheld without grant); cards Timeline (job bars by station), Jobs, Completion history (each accepted
  plan's projected finish), Shortages, Line calendar (status, admitted min–max dates, coverage gaps).

### 12.10 Schedule Budget (`budget`) — Plan
- **Audience:** IE and managers. **Reads:** `/budget?date&purpose&line` (paged by aircraft).
- **Widgets:** cards Team-shifts (standard person effort vs planned duty, NVA travel+wait, OT, capacity), Jobs (flow
  budget elapsed vs planned elapsed, crew demand vs crew).

### 12.11 Worker Gantt (`gantt`) — Operate
- **Audience:** leads and managers. **Reads:** `/gantt?date&team&purpose`.
- **Widgets:** one row per person; bars WORK / TRAVEL / WAIT / inspection / TOOL / OTHER / CARRY_IN per §9.2; OT
  underline; dashed shift starts; protected breaks; legend; keyboard-navigable list alternative.

### 12.12 Development (`development`) — Improve
- **Audience:** everyone. **Reads:** `/development`.
- **Widgets:** cards Skill gaps and training candidates (cert, demanded slots, qualified people, expiring in 30 days),
  IE proposals, Team progression (XP and level; "XP is never certification").

### 12.13 Commitments (`commitments`) — Plan
- **Audience:** everyone. **Reads:** `/commitments`.
- **Widgets:** card Delivery commitments (original / current / raw projection / pending date, confirmations, raw risk,
  safety alerts, change ledger); card Task commitments (three-day defense: attempt 1 exact slot + crew, attempt 2 same
  slot alternate crew, then minimal move; outcome counts and reasons).

### 12.14 Economics (`economics`) — Plan
- **Audience:** manager, scenario_planner only (others see "withheld", never $0). **Reads:** `/economics`, `/criticality`.
- **Widgets:** metrics Known total (complete fleet or incomplete), Conditional total, Controllable known, Unknown lines;
  card Terms (rate authority ASSUMED vs ACTUAL, the owner's airline economic proxy per customer airline and minor model);
  per-line unavoidable / controllable / marginal one-day cost, cost state and reason; criticality table (state, cost per
  day, weight; reported only).

### 12.15 Shift Book (`shiftbook`) — Operate
- **Audience:** leads. **Reads:** `/shiftbook?team&date&shift`.
- **Widgets:** metrics Assignments, People (distinct crew), Goal B0 (frozen units); card Assignments (chronological, full
  crews) with "Export CSV" (`shiftbook-<team>-<shift_id>.csv`, built client-side from the response); card "Canonical
  evaluation of this goal".

### 12.16 My Day (`myday`) — Operate
- **Audience:** mechanics (own) and leads (team). **Reads:** `/myday?person&date`.
- **Widgets:** metrics Person (teams), First arrival, Work (travel · wait), OT (regular); cards Duties (WORK / TRAVEL /
  WAIT / TOOL with OT, aircraft, crewmates, readiness), Carry-in duty, Certificates held (valid from/to, status).

### 12.17 Capacity (`capacity`) — Plan
- **Audience:** managers. **Reads:** `/capacity?date&purpose`. **Commands:** `POST /scenarios` (+1 virtual person).
- **Widgets:** card Pools (activation vs cap, distinct from utilization; OT; unknown attendance); "Weighted bottlenecks
  (unscheduled reason codes)" bar chart; "+1 virtual person" what-if button that creates a scenario (explicitly a
  scenario, never a plan change).

## 13. Supplementary panels

| Panel | Audience | Reads | Content |
| --- | --- | --- | --- |
| Support inbox (`inbox`) | IE, ME, QA, fulfillment, supply chain | `/support-inbox?date&shift&line` | Requests routed to the caller’s support roles for the selected shift and aircraft. |
| Quality (`quality`) | QA | `/quality` | Metrics Holds, Scheduled, Blocked; cards Inspection holds (IP 45 total / final 45 / other buyoffs; location known or `IP_HOLD_UNKNOWN_LOCATION`), Inspector competition by shift. |
| Digital Twin (`twin`) | team-scoped or all | `/twin?team&date&shift&line` | Metrics Observed earned (Cp) of goal (B), Planned standard, Forecast standard (conditional, virtual), Frozen recognition, Unknown jobs; cards Revision and cutoffs, Observed, Planned, Forecast, Inventory by line, Unknown, Behind-station value, Reconciliation checks (a failed check makes the twin unknown). |
| Arena & Recognition (`arena`) | everyone | `/arena`, `/recognition`, `/progression` | Standings pooled exactly from canonical components; recent recognition events; badges with the verified events that earned them. |
| Turnover (`turnover`) | leads | `/turnover?team&date&shift` | Open units, disruption reports, next-shift actions, open QA holds and carry-in work. Only v1 shows claims awaiting review. |
| History (`history`) | everyone | `/history` | Accepted plans (head versions), evaluation revisions (with superseded values), corrections, delivery changes. |
| Performance Over Time (`rollups`) | everyone (every team of a group in scope) | `/performance/rollup`, `/performance/jobs` | Controls Level, Team/Superintendent, Period, Date or From/To, Shift, Breakdown; cards Result (official status, score, grade, A, H, team-shifts, unscored; labeled partial), How the teams compare (at target of scored, lowest, highest, range, grades), Breakdown (rows with score bars), Jobs behind the score (done as planned, missed, excused, unplanned, out of sequence). |
| Objective & Readiness (`objective`) | managers, operators, IE, data owners | `/objective`, `/criticality`, `/readiness-gaps`, `/pipeline-runs` | Per plan: cost-steering badge and message, counts (aircraft, cost known, rate/due/finish known), lists of lines without rate / due / finish, cost-unknown reasons, unplanned open jobs by reason; readiness gaps by code (largest first, effect, decision ref); criticality table (forecast); window history (minutes used vs 20, within budget, late). |

## 14. Accessibility (WCAG 2.2 AA)

Requirements: semantic landmarks and headings; every control labeled; visible focus (`:focus-visible` 3 px
`--primary` outline, offset 2 px) never obscured by sticky headers (2.4.11); full keyboard operation with a skip link
"Skip to content" → `#main`; `aria-current`, `aria-busy`, `aria-live="polite"` on the view host and header meta;
state cards `role="status"` (error `role="alert"`); contrast ≥ 4.5:1 for text and ≥ 3:1 for large text, UI components
and graphics (C65); targets ≥ 24 × 24 CSS px (bottom tabs 56 × 44); no information by color alone; charts and the Gantt
have text alternatives; text inserted only through `textContent` (no `innerHTML`); reduced motion honored; zoom to
200 % without loss; `lang="en"`.

Verification: Playwright (the pre-installed Chromium; never `playwright install` in the build container) opens every
view in both layouts at 375, 390, 820 and 1,280 px with `reduced_motion="reduce"`; each must reach
`main#main[aria-busy='false']` with an `h1`, no console or page error, no error card, no horizontal page overflow
(`scrollWidth − clientWidth > 0` fails), and every visible text node must meet its contrast threshold (computed from
the rendered colors). Keyboard test: Tab reaches the skip link, the nav and the first control of every view.

## 15. Test matrix (what prompts 26, 27 and 29 must prove)

| Test | Proves |
| --- | --- |
| `test_registry_is_the_only_route_source` | Every `/api/v1` route comes from the registry; OpenAPI and MCP match it (26). |
| `test_no_request_decodes_an_artifact` | Every GET with payload decoders patched to raise succeeds (A87, C56). |
| `test_app_reader_cannot_select_payload_columns` | On SQL Server 2022, `focus_app_reader` gets error 229 on each payload column; every GET still succeeds (A161). |
| `test_scope_before_fetch_*` | Out-of-scope → 403/404 with no repository read (A68). |
| `test_cursor_*` | Scope-bound, revision-bound cursors (A162). |
| `test_commands_*` | CSRF, same-origin, idempotency replay/conflict, expected version, 202 run view (A68). |
| `test_layout_parity` | iOS and Classic show identical facts for every view (A63, A59). |
| `test_browser_matrix` | Every view × 2 layouts × 375/390/820/1,280, reduced motion, no overflow, contrast (A69, A95). |
| `test_objective_panel` | Panel equals `/objective`; unknown never $0 (A166). |
| `test_twin_from_cells` / `test_explanations_enqueue_only` | No full load in the web (A167, A168). |

## 16. Lessons from the first build and resolved conflicts

| # | First build | Rebuild |
| --- | --- | --- |
| 1 | Blob "display parts" (up to 5.9 GB per shift at 50 aircraft) read by a 192 MB LRU cache. | Normalized read models written at acceptance, verified by a signed manifest; no display parts, no `FOCUS_DISPLAY_CACHE_MB`. |
| 2 | `POST /api/v1/explanations` loaded the whole current snapshot and re-verified the artifact inside the web request (7 GB at 50 aircraft). | The command only enqueues; the explanation worker builds fact rows (prompt 29). |
| 3 | The twin needed `FOCUS_TWIN_FULL_LOAD=true` (whole snapshot in the web) and otherwise returned `TWIN_NEEDS_FULL_LOAD`. | Twin cells are precomputed (`focus.TwinCell` + `TwinBuild`); the web reads cells. |
| 4 | `FOCUS_DISPLAY_CACHE_MB` and `FOCUS_SIM_DB` were read through `os.environ` outside the settings allowlist. | Every `FOCUS_*` read goes through `focus/config.py`; a static test forbids `os.environ` reads elsewhere (A164). |
| 5 | The Posit Connect identity header was trusted whenever the provider was set, on any platform. | Accepted only on a detected Connect platform (A163). |
| 6 | Command budgets were clamped silently to 4 × the worker budget. | Out-of-range budgets are rejected with 422. |
| 7 | The in-process worker executed every run kind (including evaluator kinds) in the web process. | The in-process worker (fixture/dev only) runs app-role kinds only; evaluator kinds need the evaluator worker. |
| 8 | UI coverage said 22 views; the code had 23. | 25 FOCUS views (17 + 8) plus Gridiron views, all in the test matrix. |
| 9 | Muted text and warning text failed AA contrast; one chart color was 2.48:1. | Tokens corrected (§9.1, §9.2) and checked automatically. |
| 10 | A monitoring doc referenced `/api/v1/source-runs`, which did not exist. | `/source-runs`, `/pipeline-runs`, `/objective`, `/criticality`, `/readiness-gaps` exist. |
| 11 | Local SQLite grade store, file-mtime "current schedule", private JavaScript score formulas (removed from the original legacy app by the first build). | Never reintroduced: one stored evaluation per surface; plan heads only; no client formulas. |

**Requested schema additions** (not yet in the YAML; owners must add them before prompts 26–29 complete):
`focus.AdditionProposal` (Team Lead emergency-addition proposals written by the `dispatch_check` step);
`focus.TwinBuild` (one row per `TwinKey` with the reconciliation proof); `DispatchCheck.ShiftId`, `.Team` and `.Rank`;
`PlanAssignment.StandardPersonMinutesDisplay` and `.DurationBasis`. Column-level `DENY SELECT` for `focus_app_reader` on
`Snapshot.PayloadGzip`, `CandidatePlan.PayloadGzip`, `PlanStage.PayloadGzip` and `SourceDataset.PayloadGzip` belongs in
the generated grant matrix.
