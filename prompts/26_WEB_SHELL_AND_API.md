# Prompt 26 — Web shell, API, identity scopes and commands

> Stage 26 of 31 · Needs: 03, 19, 22 (and 04 for SQL) · Produces: the complete `/api/v1` registry (every read and
> command of `docs/reference/11_UI_AND_API.md` §6–7), the read-model repository, envelope/pagination/caching,
> the iOS and Classic workspace shell, the view registry and client core, the complete MCP catalog · Requirement IDs:
> C52, C54, C56, C59, C68 · Acceptance cases: A68, A87, A161, A162, A169, A170 (A59/A63 groundwork for stage 27)

## 1. Why this stage matters

Team leads, mechanics, managers, IE, supply chain, quality and reviewers use FOCUS through this API and shell. Two
failure modes ruined the first build's web tier and must not return:

1. **The web loaded artifacts.** Before the display package, a dashboard request loaded a 7 GB snapshot; afterwards
   two paths still did (explanations, twin). In this rebuild the web reads **only** normalized read models written at
   acceptance and evaluation time (C56), enforced in code, by SQL column-level denial and by an instrumented test (A87,
   A161).
2. **Scores drifted between surfaces.** The legacy application had private JavaScript formulas, a local SQLite grade
   store and a file-mtime "current schedule". Every number here comes from stored canonical evaluations and accepted
   plan heads; aggregates are pooled server-side with the one formula (C52, C54).

This stage also completes the security model built in stage 03 — scope before fetch, server-owned grants, CSRF,
idempotency, expected versions and honest worker status for every command (A68) — and builds the shared shell both
layouts use, so stage 27 can implement each view without touching plumbing.

## 2. Read first

1. `docs/reference/11_UI_AND_API.md` — the whole page; §2.3–2.4 (what the web reads and never reads), §5 (envelope,
   errors, pagination, revision stamp, caching), §6 (commands), §7 (every read operation with its read models), §8
   (MCP), §9–11 (design system, states, shell, view registry), §15 (test matrix), §16 (lessons and requested schema
   additions).
2. `prompts/03_RUNTIME_HOST_AND_SECURITY.md` — the request pipeline, identity, CSRF and enqueue you extend.
3. `docs/sql/09_focus_publication.md`, `12_focus_performance.md`, `13_focus_analytics.md`, `10_focus_commitments.md`,
   `11_focus_observations.md`, `04_focus_source_runs.md`, `03_focus_control.md` and the snapshot projection pages
   `05_…`, `06_…`, `07_…` — the read models.
4. `docs/reference/08_SCORING_AND_PERFORMANCE.md` — what a score, status, pooled aggregate and job record are.
5. `docs/reference/05_ECONOMIC_OBJECTIVE.md` §8–9 — criticality and objective status (served by `/criticality` and
   `/objective`).
6. `docs/reference/12_GRIDIRON.md` — the reserved `/api/v1/gridiron/*` prefix and its policy gates.

## 3. Inputs you can rely on

- Stage 03: `create_app`, settings, identity providers, grants/scope, CSRF, request pipeline, `Operation`/`REGISTRY`,
  envelope, `enqueue`, MCP transport, base templates and `core.js`.
- Stage 04: SQL repositories and the fixture repository implementing the same protocol; generated grants.
- Stage 19: accepted plans, `focus.PlanHead`, the plan read model (`PlanAssignment`, `PlanCrewMember`, `PlanDuty`,
  `PlanJobDisposition`, `PlanAircraftOutcome`) and `PlanProjectionManifest`, written by the signer at acceptance;
  `DispatchCheck`/`RepairRequest`.
- Stage 22: `focus.Evaluation`, `EvaluationHead`, `vCurrentEvaluation`, `TeamShiftPerformance`, `JobOutcome`,
  `EvaluationEvidence`; `focus.performance.score.aggregate` (the one pooling function).
- Stages 06–14: snapshot projections (S05–S07), readiness gaps, objective status inputs.

## 4. Deliverables

| Path | Contents |
| --- | --- |
| `focus/web/operations.py` (extend) | Register every operation of `11_UI_AND_API.md` §6–7 with exact names, paths, grants, schemas, `data_schema`, `read_models`, MCP flags. |
| `focus/web/schema.py` | Minimal strict JSON Schema validator (types, enum, pattern, min/max, minLength/maxLength, required, `additionalProperties: false`, items, `format: date|date-time`) — no third-party dependency. |
| `focus/data/read_models.py` | `ReadModelRepository` protocol: one method per read model query used by the web (§6.2). Implemented by `SqlReadModels` (stage 04 connection layer) and `FixtureReadModels`. **No method returns a snapshot, candidate, stage or dataset payload.** |
| `focus/web/serializers.py` | One function per read operation turning read-model rows into `data` (e.g. `team_lead(ctx, team, date, shift)`); `revision_stamp(ctx)`; `ProjectionCache`; economics redaction; person redaction. |
| `focus/web/pagination.py` | Signed keyset cursors: `encode_cursor(ctx, op, filters, revision, keyset) -> str`, `decode_cursor(ctx, op, filters, token) -> keyset`. |
| `focus/web/api.py` | Handlers: one per operation, each calling serializers or `enqueue`; command-specific validation (§6.4). |
| `focus/web/read_model_guard.py` | `PlanBinding` check (§6.3) used by every plan-backed handler. |
| `focus/web/views.py` | `VIEWS` (17 operational), `SUPPLEMENTARY` (7), `MOBILE_TABS`, `view_registry(settings)` (adds Gridiron views when `FOCUS_GRIDIRON_ENABLED`); served to the client in `/api/v1/context` `data.views`. |
| `focus/web/templates/workspace.html` and partials `header.html`, `side_nav.html`, `view_selector.html`, `view_host.html`, `bottom_nav.html` | The shared shell (`11_UI_AND_API.md` §11.2). |
| `focus/web/static/js/workspace.js`, `views/common.js`, `views/registry.js` | Hash routing, render tokens, state cards, bindings line, formatters (`fmtRational`, `fmtMinutes`, `fmtUtcAsSite`, `fmtMoneyOrUnknown`), command polling, one placeholder module per view id that renders a typed `blocked` card "Built in stage 27" until stage 27 replaces it. |
| `focus/mcp/catalog.py` (extend) | Every read operation as a tool; resources and templates of `11_UI_AND_API.md` §8. |
| `tests/integration/test_api_registry.py`, `test_api_scope.py`, `test_api_commands.py`, `test_api_pagination.py`, `test_no_artifact_decode.py`, `test_read_model_binding.py`, `tests/sql/test_app_reader_denials.py`, `tests/ui/test_shell.py` | Tests of §9. |

## 5. Rules

1. **Read models only (C56).** Every read operation MUST be served from the objects named in its `read_models`.
   Handlers MUST NOT call any function that decodes `Snapshot.PayloadGzip`, `CandidatePlan.PayloadGzip`,
   `PlanStage.PayloadGzip` or `SourceDataset.PayloadGzip`, and MUST NOT query `WEB_APP`, `IE787` or `focus_stage`.
2. **Engine-enforced denial (A161).** The generated grants (stage 04) MUST include, for `focus_app_reader`, column-level
   `DENY SELECT` on those four payload columns. The web's queries MUST name columns explicitly (no `SELECT *`), so the
   denial never breaks a legitimate read.
3. **Plan binding (A87, A170).** A plan-backed response MUST check that the plan's read model is the one bound at
   acceptance (§6.3) before returning data; a mismatch makes the response `blocked` with `READ_MODEL_NOT_VERIFIED`.
   The web MUST NOT hold a signing key and MUST NOT claim to verify an HMAC signature (HMAC verification requires the
   key that also forges). Signature verification is a worker's job (stages 19 and 20).
4. **One score (C52, C54).** Score, grade, attainment, adherence and components MUST come from `vCurrentEvaluation` /
   `TeamShiftPerformance`. Group or period results MUST be pooled with `focus.performance.score.aggregate` over exact
   components (the `ComponentsPayload`), never averaged. A neutral or unknown evaluation has no score.
5. **Scope before fetch (A68).** Every operation MUST resolve scope first, check explicit `team`/`person` parameters,
   and filter or redact rows by scope inside the repository query (never after loading everything). Out-of-scope
   resources MUST return the same 404 as missing ones. Group rollups open only when every team of the group is in scope.
6. **Economics restriction.** Cost fields (`*Cents*`, rates, terms, marginal costs) MUST be `null` with reason
   `ECONOMICS_RESTRICTED` unless the caller holds `manager` or `scenario_planner`. Criticality states and weights are
   visible to all readers (they carry no dollar amount); `cost_per_day_usd` needs the grant.
7. **Null means unknown.** Every `data_schema` declares which fields may be null; serializers MUST never substitute
   0, "", `[]` or a default for an unknown value. Unknown money is `null` and renders "unknown".
8. **Commands enqueue only.** Every POST in `11_UI_AND_API.md` §6 MUST validate and enqueue one `focus.WorkerRun` with
   the right kind and role, return 202 with the run view, and do nothing else in the web process — in particular
   `create_explanation` and `create_scenario` MUST NOT load snapshots, plans or call providers in the request.
9. **Expected versions.** `create_amendment` uses the goal's amendment count; `create_excusal_decision` uses the goal's
   decision count; a mismatch is 409 `STALE_VERSION`. The current versions are returned by `/shiftbook`
   (`goal.versions.amendments`) and `/disruption-claims` (`decision_version`).
10. **Pagination (A162).** Lists MUST page with signed keyset cursors bound to subject, scope, filters and revision
    stamp; `limit` 1–500 (default 100); never SQL `OFFSET` over large tables.
11. **Caching.** Only read-model results MAY be cached, keyed by (operation, scope key, normalized filters, revision
    stamp); never across scopes; bounded LRU (policy `api.cache_entries`, default 256).
12. **Stale and dispatch freshness (A169).** The Team Lead and My Day readiness MUST come from the latest
    `focus.DispatchCheck` per assignment with its `CheckedAtUtc`; when older than policy `dispatch.max_source_age_hours`
    the response is `stale`. The client never computes readiness.
13. **Registry completeness.** The registered set MUST equal the operation list of `11_UI_AND_API.md` §6–7 (plus
    Gridiron operations from `12_GRIDIRON.md` when enabled, plus `/sim/*` from stage 30). A test compares them.
14. **MCP.** Read operations only; same identity, grants, scope; disabled unless `FOCUS_MCP_ENABLED=true`.
15. **Shell.** iOS and Classic MUST share templates and view modules; routing renders into detached containers and
    swaps only the latest render; the client never computes a score, readiness, eligibility, cost or assignment.

## 6. Algorithms and data flow

### 6.1 Registration example

```python
REGISTRY.register(Operation(
    name="get_team_lead", method="GET", path="/team-lead",
    grants=ALL_READERS, read_only=True,
    path_schema={}, query_schema={"type": "object", "additionalProperties": False, "properties": {
        "team": {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}$"},
        "date": {"type": "string", "format": "date"},
        "shift": {"type": "integer", "minimum": 1, "maximum": 3}}},
    body_schema=None, data_schema=TEAM_LEAD_DATA,          # nullability declared per field
    read_models=("focus.PlanAssignment", "focus.PlanCrewMember", "focus.DispatchCheck", "focus.CommitmentResult",
                 "focus.FrozenGoal", "focus.GoalUnit", "focus.GoalAmendment", "focus.AdditionProposal"),
    tags=("operate",), mcp_tool=True, mcp_resource=None, success_status=200,
    handler="focus.web.api.get_team_lead"))
```

### 6.2 Read-model repository (examples of the protocol)

```python
class ReadModelRepository(Protocol):
    def heads(self, scope_key: str) -> Heads: ...                                  # SourceHead, PlanHead x2, ObservationHead
    def revision_stamp(self, scope_key: str, teams: Scope) -> RevisionStamp: ...   # one indexed query (§5.4 of 11)
    def plan_binding(self, plan_id: str) -> PlanBindingRow | None: ...            # PublishedPlan header + manifest + counts
    def assignments(self, plan_id: str, *, team: str, shift_id: str, scope: Scope) -> list[AssignmentRow]: ...
    def crew(self, plan_id: str, assignment_ids: Sequence[str], scope: Scope) -> list[CrewRow]: ...   # redacts out-of-scope people
    def duties(self, plan_id: str, *, person_id: str | None, team: str | None, shift_id: str | None) -> list[DutyRow]: ...
    def dispositions(self, plan_id: str, *, line: int | None, team: str | None, disposition: str | None,
                     after: Keyset | None, limit: int, scope: Scope) -> Page[DispositionRow]: ...
    def aircraft_outcomes(self, plan_id: str, *, lines: Sequence[int] | None = None) -> list[AircraftOutcomeRow]: ...
    def latest_dispatch_checks(self, plan_id: str, assignment_ids: Sequence[str]) -> dict[str, DispatchCheckRow]: ...
    def current_evaluations(self, scope_key: str, *, shift_id: str | None, team: str | None, scope: Scope) -> list[EvaluationRow]: ...
    def team_shift_rows(self, scope_key: str, *, teams: Sequence[str], days: DateRange, shift: int | None) -> list[TeamShiftRow]: ...
    def job_outcomes(self, scope_key: str, *, teams: Sequence[str], days: DateRange, shift: int | None,
                     outcome: str | None, after: Keyset | None, limit: int) -> Page[JobOutcomeRow]: ...
    def readiness_gaps(self, source_run_id: str, *, code: str | None, after: Keyset | None, limit: int) -> Page[GapRow]: ...
    def twin_cells(self, twin_key: str, *, team: str | None, shift_id: str | None, line: int | None) -> TwinView: ...
    # … one method per remaining read model; none returns a PayloadGzip column of Snapshot/CandidatePlan/PlanStage/SourceDataset
```

`EvaluationEvidence.PayloadGzip` (per team-shift, ≤ 90 days) and `TeamShiftPerformance.ComponentsPayload` are allowed:
they are evaluation evidence, not planning artifacts.

### 6.3 Plan binding check (every plan-backed response)

```python
def bind_plan(ctx, purpose) -> PlanBinding:
    heads = repo.heads(ctx.scope_key)
    plan_id = heads.plan(purpose)                      # None → status unknown, NO_ACCEPTED_PLAN
    b = repo.plan_binding(plan_id)                     # header columns only
    ok = (b.manifest_sha is not None
          and b.manifest_sha == b.published_projection_manifest_sha     # written by the signer in the same unit of work
          and b.counted_rows == b.manifest_row_counts                   # COUNT(*) per read-model table, cached by plan_id
          and b.readback_valid and b.readback_content_sha == b.content_sha
          and b.manifest_purged_at is None)
    if b.manifest_purged_at is not None: return PlanBinding(plan_id, status="unknown", reason="READ_MODEL_PURGED")
    return PlanBinding(plan_id, status="ready" if ok else "blocked", reason=None if ok else "READ_MODEL_NOT_VERIFIED")
```

Counts are cached per `plan_id` (immutable after acceptance). A purged (retention) read model of a historical plan is
`unknown` with `READ_MODEL_PURGED` and next action "rebuild with `python -m focus.cli read-model --rebuild <plan_id>`
(signer role)".

### 6.4 Command-specific validation (in addition to stage 03's pipeline)

Implement every row of `11_UI_AND_API.md` §6 exactly: kinds and roles (`schedule`/app, `scenario`/app,
`amendment`/evaluator, `disruption_claim`/evaluator, `excusal_decision`/evaluator, `ie_review`/evaluator,
`reported_observation`/evaluator, `explanation`/app, `dispatch_check`/app); server facts under `_server` (requester
teams, reviewer `authority_role`, privacy scope for explanations, economics visibility); `SELF_REVIEW`,
`STALE_VERSION`, `PLAN_NOT_CURRENT`, `MIXED_TEAM_SHIFT`, `TOO_MANY_CANDIDATES`, `SHIFT_NOT_STARTED`, `SHIFT_ENDED`,
`PLAN_NOT_OF_RECORD`, `UNSUPPORTED_CHANGE`; `cancel_run` returns 200 with `cancel_requested`.

### 6.5 Pooled rollups (server-side)

```python
rows = repo.team_shift_rows(scope_key, teams=group_teams, days=period, shift=shift)
if any(r.status == "unknown" for r in rows):
    official = {"status": "unknown", "score": None, "reason": "UNSCORED_TEAM_SHIFTS"}
    partial = aggregate([r.components for r in rows if r.status in ("official", "demonstration")])   # labeled, never official
else:
    official = aggregate([r.components for r in rows if r.status != "neutral"])
if len({r.policy_sha for r in rows}) > 1: official = {"status": "unknown", "reason": "MIXED_POLICY"}
```

`aggregate` is `focus.performance.score.aggregate`; this module only selects rows and labels results.

### 6.6 Shell routing (client)

```js
// workspace.js
const ctx = await api.get("/context");                       // CSRF, identity, scope, views, heads
let token = 0;
async function route() {
  const { view, params } = parseHash(location.hash, ctx.data.views);   // default "team-lead"; unknown → default
  const mine = ++token;
  const container = document.createElement("div");
  host.setAttribute("aria-busy", "true"); renderLoading(host);
  await registry[view].render(container, params, api);       // never touches the live host directly
  if (mine !== token) return;                                // a newer navigation won
  host.replaceChildren(container); host.setAttribute("aria-busy", "false");
  setCurrent(view); focusFirstHeading(host);
}
```

`views/common.js` renders the seven states, the bindings line and command polling (`GET /runs/{id}` every 800 ms up
to 120 s; "queued — not a result yet").

### 6.7 Revision stamp (one round trip)

```sql
-- focus/data/read_models.py: SqlReadModels.revision_stamp (parameters: @ScopeKey)
SELECT
  (SELECT Version FROM focus.SourceHead      WHERE ScopeKey = @ScopeKey)                         AS SourceVersion,
  (SELECT Version FROM focus.PlanHead        WHERE ScopeKey = @ScopeKey AND Purpose = 'EXECUTABLE') AS ExecutableVersion,
  (SELECT Version FROM focus.PlanHead        WHERE ScopeKey = @ScopeKey AND Purpose = 'FORECAST')   AS ForecastVersion,
  (SELECT Version FROM focus.ObservationHead WHERE ScopeKey = @ScopeKey)                         AS ObservationVersion,
  (SELECT MAX(UpdatedAtUtc) FROM focus.EvaluationHead WHERE ScopeKey = @ScopeKey)                AS EvaluationsUpdatedUtc;
```

The stamp is `(SourceVersion, ExecutableVersion, ForecastVersion, ObservationVersion, EvaluationsUpdatedUtc, PolicyId)`;
NULLs are kept as NULL (a missing head is part of the identity). It is computed once per request and reused by the
cache and by cursor encoding.

### 6.8 Context composition (`GET /context`, public)

1. Identity and scope from stage 03 (`authenticated=false` → only `identity`, `mode`, `platform`, `demo_personas` in
   fixture mode, and `csrf_token: null`).
2. Heads and bindings: source run (`cutoff_utc`, `freshness_hours` from `SourceDataset.FreshnessHours` max), both plan
   heads with `accepted_at` and `manifest_ok` (§6.3), policy header (`status` DEMONSTRATION/OFFICIAL, hash prefix),
   observation head with feed receipt statuses.
3. `shift`: `now` from the injected clock (knowledge time never before the latest collected observation), the current
   shift id and the next shift start from the calendar policy.
4. `choices`: scoped teams, lines with open work at the source head, obligation dates of the executable head.
5. `views`: `view_registry(settings)` filtered by grants (e.g. Economics shown as "withheld" for non-economics grants,
   Gridiron views only when `FOCUS_GRIDIRON_ENABLED`).
6. `capabilities`: forecast/executable/dispatch availability, explanation provider (`none|mock|recorded|bcai`), solver,
   MCP, observations coverage, economics visibility, `gridiron{enabled, player_cards}` from policy.
Status `ready` only when a source head and an executable head with a verified binding exist; otherwise `unknown` with
the reasons. The response never includes settings values beyond `public_view`.

## 7. SQL Server objects

Read (role `focus_app_reader`, explicit column lists): every object in `11_UI_AND_API.md` §2.3. Insert/update (role
`focus_app_command`): `focus.WorkerRun` (INSERT; UPDATE `CancelRequestedAtUtc` only). Denied: SELECT on
`focus.Snapshot.PayloadGzip`, `focus.CandidatePlan.PayloadGzip`, `focus.PlanStage.PayloadGzip`,
`focus.SourceDataset.PayloadGzip`; everything in `WEB_APP`, `IE787`, `focus_stage`. Required (requested in
`11_UI_AND_API.md` §16 — confirm they exist in the schema before finishing): `focus.AdditionProposal`,
`focus.TwinBuild`, `DispatchCheck.ShiftId/Team/Rank`, `PlanAssignment.StandardPersonMinutesDisplay/DurationBasis`.
Recommended supporting indexes (add through the schema YAML if missing): `PlanAssignment (PlanId, Team, ShiftDate,
ShiftNumber, StartUtc)`, `PlanDuty (PlanId, PersonId, DutySeq)`, `DispatchCheck (PlanId, AssignmentId, CheckedAtUtc DESC)`,
`TeamShiftPerformance (ScopeKey, ProductionDay)`, `JobOutcome (ScopeKey, ProductionDay)`, `ReadinessGap (SourceRunId, GapCode)`.

## 8. Failure behavior and reason codes

| Situation | Response |
| --- | --- |
| No accepted plan for the purpose | `unknown`, `NO_ACCEPTED_PLAN`, next action "wait for the pre-shift pipeline or check /api/v1/pipeline-runs". |
| Read model missing/mismatched for a current head | `blocked`, `READ_MODEL_NOT_VERIFIED`; `/health/ready` 503 `READ_MODEL_MISSING`. |
| Historical read model purged | `unknown`, `READ_MODEL_PURGED` with rebuild command. |
| Newer head than the data shown / old source | `stale` with the newer head or source age. |
| Latest dispatch check older than policy | `stale`, `DISPATCH_CHECK_STALE`, next action "Recheck now". |
| Evidence older than 90 days | units omitted, `DETAILS_EXPIRED` (scores and job records remain). |
| Economics not granted | cost fields `null`, `ECONOMICS_RESTRICTED`. |
| No team scope for a team view | `blocked`, `NO_TEAM_SCOPE`. |
| Aggregates-only scope | `blocked`, `AGGREGATES_ONLY` on team/person views; group results only where every team is in scope. |
| Repository unavailable | 503 `REPOSITORY_UNAVAILABLE`. |

## 9. Tests to write

- **`test_registry_matches_reference`** — GIVEN the operation list parsed from `11_UI_AND_API.md` §6–7 (a checked-in
  JSON copy `tests/fixtures/api_operations.json` generated from the page) WHEN compared with `REGISTRY` THEN names,
  methods, paths, grants and success statuses are equal; every operation declares `read_models`.
- **`test_no_request_decodes_an_artifact` (A87)** — GIVEN the fixture runtime after `demo-run` and the payload decoders
  (`decode_snapshot`, `decode_candidate`, `decode_stage`, `decode_dataset`) patched to raise `AssertionError` WHEN every
  GET operation is called with valid parameters for every demo persona THEN every call returns 200 and the decoders
  were never called.
- **`test_app_reader_cannot_select_payload_columns` (A161)** — GIVEN a disposable SQL Server 2022 with the schema and
  grants installed and a login in `focus_app_reader` WHEN it selects each of the four payload columns THEN error 229
  (permission denied); WHEN the API runs every GET through that login THEN all succeed.
- **`test_scope_before_fetch_everywhere` (A68)** — GIVEN a repository spy WHEN `lead-prod-b` requests every team-scoped
  operation for PROD-A THEN 403 `OUT_OF_SCOPE` with zero repository reads; WHEN it requests a PROD-A job id THEN 404
  identical to a nonexistent id; `mechanic-a05` asking for another person's day → 403.
- **`test_people_redacted_outside_scope`** — a manager-scoped call lists names; a lead sees only own-team people; crew
  members of other teams appear as counts.
- **`test_economics_withheld`** — `lead-prod-a` calling `/aircraft/{line}`, `/fleet`, `/economics`, `/criticality` gets
  `null` cost fields with `ECONOMICS_RESTRICTED` (403 for `/economics`), never 0; `manager` gets values.
- **`test_cursor_bound_to_subject_scope_and_revision` (A162)** — a cursor replayed by another subject →
  `CURSOR_SCOPE_MISMATCH`; with changed filters → `CURSOR_SCOPE_MISMATCH`; after a new plan head → `CURSOR_STALE`;
  tampered tag → `BAD_CURSOR`; pages concatenate to the full ordered list with no duplicates.
- **`test_commands_enqueue_only`** — for every command: valid body → 202 + run row with the right kind/role and
  `_server` facts; replay → `replayed: true`; conflicting replay → 409; and (instrumented) no snapshot/plan decode and
  no provider call happened in the request (A167 groundwork for stage 29).
- **`test_expected_versions`** — amendment with a stale amendment count → 409 `STALE_VERSION`; decision with stale
  decision count → 409; deciding one's own claim → 403 `SELF_REVIEW`.
- **`test_plan_binding` (A170)** — corrupt `PlanProjectionManifest.ManifestSha`, delete one `PlanAssignment` row, or
  remove the manifest → plan-backed operations return `blocked READ_MODEL_NOT_VERIFIED` and `/health/ready` 503
  `READ_MODEL_MISSING`; a purged historical plan → `unknown READ_MODEL_PURGED`.
- **`test_dispatch_staleness` (A169)** — latest `DispatchCheck` older than the policy → Team Lead `stale`
  `DISPATCH_CHECK_STALE`; `POST /dispatch-checks` enqueues an app-role run.
- **`test_pooled_rollup_is_canonical` (A59 groundwork, C54)** — two team-shifts D400/Cp200 and D100/Cp100 → pooled 60.0,
  not 75.0; one unscored team-shift → official `unknown` with a labeled partial; two policy hashes → `MIXED_POLICY`.
- **`test_revision_stamp_cache`** — the same request twice hits the cache; a new evaluation revision for the scope
  changes the stamp and misses; two subjects with different scopes never share an entry.
- **`test_mcp_catalog_complete`** — tools == read operations; resources and templates as listed; `tools/call` returns
  the same envelope as REST for each tool under the same persona.
- **`test_shell_routing` (Playwright)** — `#team-lead` default; unknown hash → team-lead; rapid hash changes render
  only the last view; `aria-current` and `aria-busy` correct; both layouts load the same view list from context.

## 10. Lessons from the first build

1. **Display parts were a cache problem disguised as a design.** Up to 5.9 GB of blob parts per shift at 50 aircraft,
   a 192 MB LRU in the web and an 857 MB web peak. Normalized read models indexed for each view replace them.
2. **Two endpoints broke "never load a snapshot"** (explanations in the request; twin behind a flag). Commands now only
   enqueue, and the twin reads precomputed cells (stage 29).
3. **"Verified" was claimed with a symmetric key.** The web verified HMAC signatures, which requires the key that also
   signs. The rebuild's web holds no key; it checks bindings and counts and reports `verified` only in that sense.
4. **Silent clamps and missing routes.** Budgets were clamped silently; a documented `/source-runs` route did not
   exist. Out-of-range bodies are rejected; the registry test pins the operation list to the reference.
5. **Kept from the first build:** the envelope with typed reasons and next actions; signed, scope-bound cursors; the
   economics restriction (null, never zero); scope-before-fetch with identical 404s; the shared iOS/Classic shell with
   detached rendering; MCP generated from the registry.

## 11. Acceptance gate

```bash
python -m pytest -q tests/integration/test_api_registry.py tests/integration/test_api_scope.py \
    tests/integration/test_api_commands.py tests/integration/test_api_pagination.py \
    tests/integration/test_no_artifact_decode.py tests/integration/test_read_model_binding.py tests/ui/test_shell.py
SQLCMD=... FOCUS_VERIFY_PASSWORD=... tools/verify_sql_server.sh          # schema + grants on SQL Server 2022
python -m pytest -q tests/sql/test_app_reader_denials.py                  # against the same disposable instance
python -m focus.cli demo-run && python -m focus.cli serve &               # then open /dashboard and /dashboard/classic
```

Evidence in `evidence/26/REPORT.md`: registry count and diff against the reference (must be empty), the no-decode test
log, the SQL denial results, scope and cursor results, and A68/A87/A161/A162/A169/A170 observed. Stage 26 is
`fixture_verified` only when all pass on the fixture repository **and** on SQL Server 2022.

## 12. Do not

- Do not decode a snapshot, candidate, stage or dataset payload in the web process, ever.
- Do not compute a score, grade, readiness, eligibility, cost or criticality in the browser or in SQL.
- Do not average percentages; pool exact components with the one function.
- Do not return 0, "" or [] for unknown values; do not show "$0" for unknown money.
- Do not filter scope after loading rows; filter inside the query.
- Do not hold a signing key in the web process or claim signature verification there.
- Do not add an operation outside the registry, or a command that does work in the request.

## 13. Hand-off

Stage 27 replaces each placeholder view module with the real view using only these operations, and runs the browser
matrix. Stage 28 registers the Gridiron operations and views through the same registry and view registry. Stage 29
implements the explanation, scenario and twin workers whose results these operations read. Stage 31 runs the full
acceptance catalog including A68, A87 and A161–A170.
