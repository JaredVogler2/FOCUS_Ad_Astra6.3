# Prompt 19 — Publication: stage, readback, sign, accept, frozen goals, read model and dispatch

> Stage 19 of 31 · Needs: 16, 18 · Produces: `focus/publication/{serializer,signing,goals,projections,service,dispatch,repository}.py`,
> `focus/valuation/priority.py` (dependency tiers, SP-A1), CLI `publish`, `dispatch-check`, the plan read model, tests ·
> Requirement IDs: C04, C12, C23, C25, C26, C37, C38, C56, C57, C68 · Acceptance cases: A48, A51, A52, A53, A87, A98,
> A128, A143

## 1. Why this stage matters

Publication turns a validated candidate into the plan crews are dispatched from and teams are scored against. Every step
exists because something can go wrong between computing a plan and trusting it: serialization can change a crew or a
timezone; storage can corrupt bytes; a crash can leave a signed-but-unaccepted artifact; a stale plan can look current;
a test key can sign a live plan; a cert can be revoked after acceptance. This stage implements the canonical acceptance
protocol so that only exactly-validated bytes are signed and accepted, the dashboard data provably equals the signed
plan, the head moves last, history never changes, and every current action is rechecked against current facts.

## 2. Read first

- `docs/reference/02_ARCHITECTURE.md` (protocol diagram) and `docs/reference/10_PIPELINE_AND_OPERATIONS.md` (steps
  `stage_readback_*`, `sign_accept_*`, `project_*`, roles and the 20-minute window).
- `docs/sql/09_focus_publication.md`, `docs/sql/08_focus_planning.md`, `docs/sql/10_focus_commitments.md`,
  `docs/sql/13_focus_analytics.md` (DispatchCheck, RepairRequest).
- `sql/programmability/03_publication.sql` and `sql/tests/02_publication_test.sql` — the database enforces the order you implement.
- `docs/reference/08_SCORING_AND_PERFORMANCE.md` (what a frozen goal and an earning unit must contain; D-26 plan of record).
- `docs/reference/15_SCORING_POLICY_DECISION.md` §5.1 (SP-A1: the dependency tier MUST / PLAN / FILL of every earning
  unit, its exact algorithm and its tests). The tier is reported only; no score reads it.
- `docs/reference/06_SCHEDULING_CONSTRAINTS.md` (the dispatch recheck list) and `docs/reference/04_DECISIONS_AND_LESSONS.md`
  (D-12, D-18, D-23, D-24, D-26, D-28, R-05, DEC-11).

## 3. Inputs you can rely on

A candidate from stage 15 (or 17), its commitment results from stage 16, the independent validator from stage 18
(FINAL, DETACHED, READBACK, DISPATCH kinds), the SQL repositories and procedures from stage 04, the snapshot and current
source head from stage 06.

## 4. Deliverables

| Module | Functions |
| --- | --- |
| `focus/valuation/priority.py` | `unit_tiers(candidate, snapshot) -> dict[unit_id, TierFact]` — pure and deterministic, exactly as `15` §5.1 defines it (`TIER_RULE_VERSION = "tiers-1"`, horizon 1,440 min, one-shift slip probe 420 min; commitment units MUST; unknown → null with `TIER_UNKNOWN`; amendment units are added later, in stage 21, with tier PLAN). |
| `focus/publication/serializer.py` | `canonical_plan_bytes(candidate, tiers) -> bytes` — the payload is **self-contained for projection**: besides the transport ids it carries every label the read model shows and every input `freeze_goals` needs (earning units with their `tier`, `tier_reason` and `tier_rule_version`, frozen standard person-minutes, shift and overtime windows, membership hash, recognition basis), so the signer never needs the snapshot (A143); `decode_plan(bytes, snapshot) -> CandidatePlan` (detached decode for validation: rebuilds every reference from the snapshot's transport index; unknown ids are errors). |
| `focus/publication/signing.py` | `plan_envelope(scope, purpose, source_sha, policy_sha, payload_sha) -> bytes`; `sign(envelope, key) -> bytes`; `verify(...)`; `display_envelope(plan_id, manifest_sha)`; `KeyProvider` (secret store / env, never source code). |
| `focus/publication/goals.py` | `freeze_goals(plan_payload: bytes, policy) -> tuple[FrozenGoal, ...]` with earning units and frozen recognition basis — computed from the signed payload alone, never from a snapshot (A143). |
| `focus/publication/projections.py` | `read_model_rows(plan_payload: bytes) -> ReadModel` (rows for PlanAssignment, PlanCrewMember, PlanDuty, PlanJobDisposition, PlanAircraftOutcome, CommitmentResult) and `manifest(read_model) -> (row_counts, manifest_sha)` — deterministic, computed from the signed payload alone; the signer is denied SELECT on `focus.Snapshot.PayloadGzip` and never loads a snapshot (A143). |
| `focus/publication/service.py` | `Publisher.publish(candidate_id, purpose, idempotency_key) -> PublishResult` orchestrating §6.1 with role-separated steps; `recover(idempotency_key)`. |
| `focus/publication/dispatch.py` | `assess_action(assignment, current) -> RuleDecision` (pure; the one dispatch rule, shared with the Team Lead ranking) and `dispatch_check(plan_id, assignment_id) -> DispatchCheck` (records the check and, when blocked, a RepairRequest). |
| CLI | `python -m focus.cli publish --candidate <id> --until readback|accepted --mode fixture|live`, `python -m focus.cli dispatch-check --plan <id> [--action <assignment id>]` |

## 5. Rules

1. **MUST** follow this order with no shortcut (C37, A48):
   FINAL validation → canonical serialization → DETACHED decode + independent validation of the decoded plan → private
   unsigned stage (`usp_StagePlan`) → exact byte readback (`usp_ReadPlanStage`) while the previous head is unchanged →
   independent READBACK validation of the read-back bytes from source (`usp_RecordValidation`, stager) → sign exactly the
   readback-validated bytes → verify the signature → accept (`usp_AcceptPlan`: PublishedPlan + FrozenGoal + GoalUnit) →
   write the read model and its signed manifest (bulk inserts, signer) → finalize (`usp_FinalizePlanAcceptance`: manifest
   and row counts verified, a `focus.PlanHeadHistory` row appended with `FinalizedAtUtc`, head moved LAST by expected
   version, forward-only in acceptance time). The publication window (C49) ends at finalize, not at acceptance.
2. **MUST** separate roles: the pipeline/app role validates and serializes; the **stager** stages, reads back and records
   READBACK; the **signer** signs, accepts, writes the read model and finalizes. The app principal can never stage, sign,
   accept or finalize (C68, A98). Signing never happens in SQL and never in the web process.
3. **MUST** sign a domain-separated, unambiguous envelope: `b"FOCUS_PLAN_V1\0" + canonical_bytes({"scope", "purpose",
   "source_sha", "policy_sha", "payload_sha"})` with HMAC-SHA256 (bootstrap) and a tracked key id; the read-model manifest
   is signed under `FOCUS_DISPLAY_V1`. Fixture keys start with `TEST-` and can never accept a LIVE executable plan (the
   database refuses; A52). An asymmetric scheme may replace HMAC later as a separately versioned change; do not claim
   verify-only custody with a symmetric key.
4. **MUST** freeze goals only from EXECUTABLE plans: one `FrozenGoal` per (team, shift) the plan covers with its exact
   earning units, frozen standard person-minutes (B0), shift window and authorized-overtime window, membership hash and
   frozen recognition basis (gate basis, effective gate date, behind factor, value). B0 never shrinks on exit, replan or
   cancel. Which plan is a shift's **plan of record** is decided at evaluation time (D-26: the last EXECUTABLE plan
   **finalized** — head moved, `focus.PlanHeadHistory.FinalizedAtUtc` — at or before the shift start, else the first
   finalized plan covering the day) — publication freezes every accepted executable plan's goals; evaluation chooses,
   and a plan whose finalize never happened is never a plan of record.
5. **MUST** compute the read model and frozen goals deterministically from the signed payload alone (never the snapshot:
   the signer verifies the staged SHA-256 and the clean READBACK receipt bound to exactly those bytes instead, A143), write it with bulk paths,
   and finalize only when the stored row counts equal the manifest. The web reads only the read model, manifests, heads
   and receipts — never a snapshot or plan payload (C56, A87). The app reader role cannot even select payload columns.
6. **MUST** make every step idempotent and recoverable: a crash after stage, readback, signing, acceptance, read-model
   write, finalize or a client timeout is reconciled from durable receipts by the same idempotency key; the previous head
   stays current until finalize commits; an accepted artifact is never overwritten (A51).
7. **MUST** refuse SCENARIO candidates (`PURPOSE_NOT_PUBLISHABLE`), candidates with synthetic people in an EXECUTABLE
   plan, and anything whose bytes differ from the validated bytes at any step.
8. **MUST** recheck every current action before dispatch against the **current** source head: whole-interval cert
   validity and revocation, roster/attendance/full crew, graph/QA/parts release (own and ancestor), line calendar and
   shift fit, CS window, duty overlap, source freshness (policy `dispatch.max_source_age_hours`) and capability
   (EXECUTABLE only; forecast and virtual support are never dispatchable). A failed check blocks the action, records a
   `focus.DispatchCheck` with reasons and a `focus.RepairRequest`, and leaves history unchanged (A53). An accepted plan is
   never "currently executable" just because it is the head.
9. **MUST** publish the executable plan first; the forecast follows on the same snapshot through the same protocol
   (D-22, C47). The executable plan's finalize ends the 20-minute window (stage 20 measures it).
10. **MUST** write `focus.CommitmentResult` rows and record delivery observations (`usp_RecordDeliveryObservation`, then
    `usp_RecordDeliveryReceipt`) for the plan purpose that drives commitments (policy `forecast.delivery_commitment_purpose`,
    fixture `FORECAST`, OD-14), on the signer path.
11. **MUST NOT** let a stale accepted plan become executable after recovery or rollback without current revalidation.
12. **MUST** compute every earning unit's dependency tier once, for EXECUTABLE candidates, in the pipeline role that still
    holds the snapshot: `tiers = unit_tiers(candidate, snapshot)` immediately before `canonical_plan_bytes(candidate,
    tiers)` (SP-A1, A128). The tier travels inside the signed payload; `freeze_goals` copies it into the goal payload
    (`focus.FrozenGoal.Payload`; no schema change) and **never computes it** (A143). A later plan never changes a frozen tier. Forecast candidates carry no tiers.

## 6. Algorithms and data flow

### 6.1 The publish orchestration (pipeline steps `stage_readback_<purpose>` then `sign_accept_<purpose>` then `project_<purpose>`)

```python
def publish(candidate_id, purpose, key):                                  # role boundaries marked
    cand  = repo.candidate(candidate_id)                                  # app role
    final = validator.validate(snapshot, cand, purpose, kind="FINAL")     # app role
    require(final.valid)
    raw   = canonical_plan_bytes(cand); sha = sha256(raw)
    det   = validator.validate(snapshot, decode_plan(raw, snapshot), purpose, kind="DETACHED")
    require(det.valid and det.content_sha == sha)
    # ---- stager ----
    stage = repo.stage(stage_id(scope, key), cand.id, scope, purpose, policy_sha, key, sha, gzip.compress(raw, mtime=0))
    back  = gzip.decompress(repo.read_stage(stage.id).payload_gz); require(back == raw)
    rb    = validator.validate(snapshot, decode_plan(back, snapshot), purpose, kind="READBACK", stage_id=stage.id)
    require(rb.valid)
    # ---- signer ----
    env   = plan_envelope(scope, purpose, snapshot.source_sha, policy_sha, sha)
    sig   = sign(env, signer_key); require(verify(env, sig, signer_key))
    # the signer never loads the snapshot (A143): it projects from the signed bytes alone
    model = read_model_rows(back); counts, msha = manifest(model)
    goals = freeze_goals(back, policy) if purpose == "EXECUTABLE" else ()
    repo.accept(plan_id, stage.id, rb.id, scope, purpose, sha, "FOCUS_PLAN_V1", key_id, sig, msha, accepted_by,
                receipt, shift_date, shift_number, goals)                  # usp_AcceptPlan (no head move)
    repo.write_read_model(plan_id, model)                                 # bulk inserts
    repo.write_manifest(plan_id, counts, msha, sign(display_envelope(plan_id, msha), signer_key))
    repo.record_commitments(plan_id, ...)                                 # CommitmentResult + delivery observations
    return repo.finalize(plan_id, expected_head_version)                  # usp_FinalizePlanAcceptance — history row, head LAST
```

### 6.2 Recovery

`recover(key)` looks up, in order: stage by (scope, key) → READBACK receipt for the stage → PublishedPlan by plan id →
manifest → head. It resumes at the first missing step with identical inputs (deterministic ids make every replay a no-op
on completed steps). A signed envelope without an accepted plan is not "published"; it is re-accepted only after its
READBACK receipt is confirmed.

### 6.3 Dispatch check

```python
def assess_action(a: Assignment, current: CurrentFacts) -> RuleDecision:
    for check in (capability, source_freshness, roster_attendance_full_crew, whole_interval_certs,
                  graph_qa_parts_release, calendar_shift_fit, cs_window, duty_overlap):
        decision = check(a, current)
        if decision.status != "allowed":
            return decision                                               # first blocking reason, with evidence
    return RuleDecision("DISPATCH_OK", "allowed", "", ())
```

The Team Lead ranking (stage 27) calls the same `assess_action`, so the view and the check can never disagree.

## 7. SQL Server objects

Procedures `focus.usp_RecordValidation`, `usp_StagePlan`, `usp_ReadPlanStage`, `usp_AcceptPlan`,
`usp_FinalizePlanAcceptance`, `usp_RecordDeliveryObservation`, `usp_RecordDeliveryReceipt`; tables
`focus.ValidationReceipt`, `ValidationViolation`, `PlanStage`, `PublishedPlan`, `PlanHead`, `PlanHeadHistory` (append-only;
the plan-of-record source for stage 21), `FrozenGoal`, `GoalUnit`,
`PlanProjectionManifest`, `PlanAssignment`, `PlanCrewMember`, `PlanDuty`, `PlanJobDisposition`, `PlanAircraftOutcome`,
`CommitmentResult`, `DeliveryCommitment*`, `DeliveryReceipt`, `DispatchCheck`, `RepairRequest`; views
`focus.vCurrentPlan` (web) and `focus.vIncumbentAtHead` (pipeline only). Payloads cross as gzip/base64 of canonical bytes.

## 8. Failure behavior and reason codes

`NO_VALID_FINAL_VALIDATION_FOR_THESE_BYTES`, `NO_VALID_DETACHED_VALIDATION_FOR_THESE_BYTES`, `STAGE_PAYLOAD_SHA_MISMATCH`,
`STAGE_IDEMPOTENCY_CONFLICT`, `READBACK_BYTES_DIFFER`, `NO_CLEAN_READBACK_VALIDATION_FOR_THESE_BYTES`,
`SIGNATURE_VERIFY_FAILED`, `TEST_KEY_CANNOT_ACCEPT_LIVE_EXECUTABLE_PLAN`, `PURPOSE_NOT_PUBLISHABLE`,
`SYNTHETIC_PERSON_IN_EXECUTABLE_PLAN`, `GOALS_ARE_FROZEN_ONLY_FROM_EXECUTABLE_PLANS`,
`READ_MODEL_ROW_COUNTS_DO_NOT_MATCH_THE_MANIFEST`, `PLAN_HEAD_MOVED`, `PLAN_HEAD_ONLY_MOVES_FORWARD_IN_ACCEPTANCE_TIME`;
dispatch: `CERT_REVOKED`, `CERT_EXPIRES_DURING_WORK`, `ATTENDANCE_WITHDRAWN`, `CREW_INCOMPLETE`, `PREDECESSOR_INCOMPLETE`,
`SHORTAGE_REOPENED`, `PART_NOT_RECEIVED`, `QA_HOLD_OPEN`, `CALENDAR_NOT_WORKING`, `CS_WINDOW_CLOSED`, `PERSON_OVERLAP`,
`SOURCE_STALE`, `NOT_EXECUTABLE_CAPABILITY`.

## 9. Tests to write

- `test_a48_serialization_and_readback_tampering_rejected` — mutate crew, root edge, timezone, station/load, offset or
  source hash in the canonical bytes and separately in the staged bytes → DETACHED/READBACK reject; nothing signed (A48).
- `test_a51_crash_at_every_boundary_recovers` — inject a crash after each step (stage, readback, sign, accept, read model,
  manifest, finalize, client timeout) → `recover` completes exactly once; the previous head stays until finalize (A51).
- `test_a52_tamper_replay_wrong_scope_skipped_check_synthetic_unauthorized` — each refused with its code (A52).
- `test_a53_adverse_facts_after_acceptance_block_dispatch` — revoke a cert, reopen a shortage, reopen a predecessor,
  withdraw attendance → `dispatch_check` blocks with the reason, records a RepairRequest; history unchanged (A53).
- `test_a87_web_never_decodes_payloads` — instrument `decode_plan`/snapshot loaders; serve every dashboard endpoint → zero
  calls; the read-model manifest hash equals the signed manifest (A87).
- `test_a98_app_principal_cannot_accept` — executing as `focus_app_reader`/`focus_app_command` fails with
  `SQL_PERMISSION_DENIED` (A98).
- `test_goals_frozen_from_executable_only` and `test_b0_never_shrinks_on_replan_or_cancel`.
- `test_read_model_is_deterministic` — same payload → identical rows and manifest sha.
- `test_executable_first_forecast_second_same_snapshot` (C47).
- `test_head_moves_last_and_forward_only` — concurrent finalize attempts → one wins, the other gets `PLAN_HEAD_MOVED`.
- `test_a143_signer_projects_from_signed_payload_only` — instrument the snapshot repository; run sign → accept → read
  model → finalize → zero snapshot payload reads; the read model and goals equal those computed by the validator side
  from the same bytes; connecting as `focus_signer` and selecting `focus.Snapshot.PayloadGzip` fails (A143).
- `test_finalize_appends_head_history` — each finalize appends exactly one `PlanHeadHistory` row (version = head
  version, `FinalizedAtUtc` = commit time, previous plan id); a failed finalize appends nothing.
- `test_assess_action_shared_with_team_lead_ranking` — the same inputs give the same decision in both callers.
- `test_tiers_frozen_at_acceptance_from_plan_only` — the same candidate and snapshot give the same tiers; the tiers are in
  the signed payload; `freeze_goals` copies them without reading a snapshot; a later accepted plan leaves earlier goals'
  tiers unchanged (A128).
- `test_tier_gating_by_one_shift_slip` — a planned successor whose free slack is 400 min → MUST; 500 min → PLAN; no
  planned hard successor within 1,440 min → FILL; SS, FF and SF edges use the free-slack formulas of `15` §5.1 (A128).
- `test_commitment_units_are_must` and `test_unknown_tier_is_null_with_reason`.

## 10. Lessons from the first build

- A candidate-declared hash was once trusted instead of the source evidence; validators now reconstruct from source at
  FINAL, DETACHED and READBACK.
- Signed local bytes looked like publication without a durable acceptance; acceptance is a database transaction with
  receipts, and the head moves last.
- `FOCUS_FN_Validation.StageId` was NOT NULL, so FINAL receipts had nowhere to go; the rebuild's receipts carry
  `CandidateId` and a NULL-able `StageId` (required for READBACK).
- Display parts were blob files that grew 5.9 GB per shift at 50 aircraft and needed their own retention rules; the
  normalized read model with a signed manifest replaces them (R-05), and the database refuses a head move until the read
  model matches.
- The draft pipeline's signing step waited for a person three times a day inside the 20-minute window; who accepts is
  still the owner's decision (DEC-11). Build automatic acceptance behind a policy switch that is off by default, with the
  same protocol and an audited acceptor identity.
- Fixture key ids used two conventions (`TEST-` vs `fixture-test-key-v1`); only `TEST-…` is valid for fixtures and the
  database enforces the live restriction.

## 11. Acceptance gate

```bash
python -m pytest -q tests/integration/test_publication_*.py tests/integration/test_dispatch_*.py
python -m focus.cli publish --candidate <fixture executable candidate> --until accepted --mode fixture
python -m focus.cli dispatch-check --plan <accepted plan id>
FOCUS_VERIFY_PASSWORD=... tools/verify_sql_server.sh        # includes sql/tests/02_publication_test.sql
```

Evidence: the step-by-step receipt ids and hashes of one executable and one forecast publication, the recovery matrix,
the dispatch-check results before and after an injected cert revocation, and the A87 instrumentation output. Mark stage
19 `fixture_verified`.

## 12. Do not

- Do not sign anything that was not read back and revalidated.
- Do not move a head outside `usp_FinalizePlanAcceptance`.
- Do not let the web process decode plan or snapshot payloads, or hold signing keys.
- Do not treat the latest file, newest row or head as currently executable without the dispatch recheck.

## 13. Hand-off

Stage 20 orchestrates these steps inside the pre-shift window and reports them; stage 21 reads frozen goals and decides
each shift's plan of record; stages 26–29 read the read model, heads, manifests, dispatch checks and repair requests.
