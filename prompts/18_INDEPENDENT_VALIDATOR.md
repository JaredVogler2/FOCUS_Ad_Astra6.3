# Prompt 18 — Independent validator and mutation corpus

> Stage 18 of 31 · **Needs:** 06–17 (snapshot, workforce, eligibility, durations, calendars, graph, phases, ledger,
> economics, scheduler, commitments, repair) · **Produces:** `focus/validation/{input,plan,duty,publication}.py`, the
> `validate` CLI and `tools/validate_plan.py`, `focus.ValidationReceipt`/`focus.ValidationViolation` rows, the mutation corpus
> `tests/integration/test_validator_mutations.py` · **Requirement IDs:** C37, C38 (and the proof side of every constraint
> group in `06_SCHEDULING_CONSTRAINTS.md`) · **Acceptance cases:** A26, A38, A47, A48 (detached part), A64

## 1. Why this stage matters

Nothing FOCUS publishes may break a rule, and "the scheduler says it is feasible" is not evidence. The independent validator
is a second, deliberately separate implementation that rebuilds every constraint from the **immutable source snapshot** and
the **final plan's assignments** — never from the scheduler's own feasibility flags, caps, evidence ids or labels — and
issues a receipt that the publication protocol, the dispatch check and the pipeline require. It runs on every path: the
seed, every search move, the solver, repairs, the final candidate, the detached serialization, the staged bytes read back
from SQL Server before signing, and the current-action dispatch recheck. A receipt is valid only with **zero violations and
zero required skips**; a "zero violations" verdict produced by skipping a check is a failure. The first build found real
defects this way (an in-progress phase scheduled before an incomplete predecessor; a ninth person activated past the 85% cap
by a repair move); the mutation corpus keeps them from ever coming back.

## 2. Read first

| Read | Why |
| --- | --- |
| `docs/reference/06_SCHEDULING_CONSTRAINTS.md` (all; §5 is the check map) | What each check proves and from which inputs |
| `docs/reference/05_ECONOMIC_OBJECTIVE.md` §3–§4, §13 | E_ECONOMICS recomputes completion and cost exactly |
| `docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md` | V5 whole-interval qualification from raw holdings |
| `prompts/13_DUTY_LEDGER_AND_CREW_SELECTION.md` §6.1–§6.2 | The duty rules V6/V7/V8 re-derive independently |
| `prompts/16_COMMITMENTS.md` §5, §6.1 | E_COMMITMENT re-derivation |
| `prompts/19_PUBLICATION_AND_DISPATCH.md` (stage, readback, sign; dispatch) | Where DETACHED, READBACK and DISPATCH kinds are used |
| `docs/sql/08_focus_planning.md` | Receipt storage |

## 3. Inputs you can rely on

- The admitted snapshot (with its content hash), the policy revision, the candidate (canonical payload), its declared
  purpose, and — for E_COMMITMENT — the accepted incumbent loaded from the accepted head (stage 16), never from the candidate.
- The pure rule authorities you may share: `focus.calendar.build_shift` (shift geometry), the canonical codec, the domain
  types, the eligibility date parsing of stage 08, and the economics registry/evaluator of stage 14 **as pure functions**.
  You may **not** import anything from `focus.engine` (ledger, crew selection, decoder, optimizer, commitments' decoder parts).

## 4. Deliverables

```python
# focus/validation/input.py
class ValidationInput:            # independent, immutable indexes built once per (snapshot, policy, purpose)
    @classmethod
    def build(cls, snapshot, policy, purpose) -> "ValidationInput"
    # phases/jobs/identity; hard typed edges with lags; anchors; purpose release floors and statuses; concurrency modes;
    # per-line admitted calendar generations and bounds; shifts (build_shift); pools with purpose members and the DISTINCT
    # admitted denominator N; activation_cap(pool) = (85*N)//100 recomputed; person windows and OT authorizations;
    # raw holdings → validity intervals; requirement bundles and census status; carry-in; same-run raw CS rows; economics
    # terms and due instants; snapshot integrity verified ONCE (content hash) and memoized.

# focus/validation/duty.py
@dataclass(frozen=True) class ReconstructedDuty: person, shift_id, items: tuple[(start, end, kind, line, origin_line, assignment_id, locked)]
def reconstruct(inp: ValidationInput, plan: CandidatePlan) -> dict[(person, shift_id), ReconstructedDuty]
def check_duty(inp, plan, run) -> None          # V6, V7, V8 violations into run

# focus/validation/plan.py
VALIDATOR_VERSION = "focus-validator-2.0"
REQUIRED_CHECKS = ("V1","V2","V3","V4","V5","V6","V7","V8","V9","E_INVENTORY","E_LINEAGE","E_CS","E_COMMITMENT","E_ECONOMICS","E_CAPABILITY")
GATE_CHECKS = tuple(c for c in REQUIRED_CHECKS if c != "E_COMMITMENT")     # in-search gate; the incumbent is proven on the final plan
def validate(snapshot, policy, plan, *, purpose=None, kind="FINAL", required=REQUIRED_CHECKS, incumbent=None, inp=None) -> ValidationReceipt
def receipt_summary(receipt, limit=50) -> dict
def persist_receipt(repositories, receipt, plan, stage_id=None) -> None
def validate_stored(services, candidate_id, *, kind="FINAL", persist=True) -> (plan, receipt, reason)
def cli_validate(services, args) -> dict

# focus/validation/publication.py
def validate_artifact(raw_bytes: bytes, *, kind: "DETACHED" | "READBACK", expected: ArtifactBindings, snapshot, policy,
                      incumbent=None) -> ValidationReceipt        # strict decode + every required check + E_ARTIFACT
def publication_capability(plan, receipt) -> list[str]            # every reason the plan cannot be staged/signed/accepted
```

`ValidationReceipt`: `id`, `candidate_id`, `stage_id`, `kind` (PATH, FINAL, DETACHED, READBACK, DISPATCH), `snapshot_sha`,
`policy_sha`, `plan_sha`/`content_sha`, `validator_version`, `check_counts` {check: items}, `coverage` {check: {items,
status: CHECKED | VACUOUS | SKIPPED, required, reason}}, `required_skips`, `violations` (sorted by check, code, entity id,
detail), `valid`.

```bash
python -m focus.cli validate --candidate <id> --all-required [--kind FINAL]      # exit 0 only when valid
python tools/validate_plan.py --candidate <id>
```

## 5. Rules

- **R18.1 (C37)** Independence: `focus/validation/` never imports `focus.engine` (an import-graph test enforces it). It
  shares only pure authorities (calendar geometry, codec, domain types, eligibility date parsing, economics pure functions).
- **R18.2 (C37)** Reconstruct, never trust: certificate evidence ids, estimate ids, release ids, caps, conditional and
  committed flags, pool caps and duty totals declared by a candidate are recomputed from source; a mismatch with a declaration
  is itself a violation (`CERT_EVIDENCE_FORGED`, `ESTIMATE_MISMATCH`, `OT_MISREPORTED`, `CONDITIONAL_MISLABELLED`, …).
- **R18.3 (C37)** Coverage: every check reports items checked and a status — `CHECKED` (items > 0), `VACUOUS` (legitimately
  nothing to check, e.g. no part shortages), or `SKIPPED` (could not run). **Valid ⇔ zero violations ∧ zero required
  skips.** A required `SKIPPED` check makes the receipt invalid even with zero violations.
- **R18.4 (C37)** `E_LINEAGE` runs first; `SNAPSHOT_HASH_MISMATCH` skips every other check (so the receipt is invalid).
  `E_COMMITMENT` is required on FINAL/DETACHED/READBACK and is `SKIPPED` (→ invalid) when the accepted incumbent is needed but
  not supplied; it is excluded from the in-search gate (`GATE_CHECKS`).
- **R18.5 (C38)** In-progress phases are **never** skipped by any check: their remaining work (V1), every incoming incomplete
  predecessor (V2), their parts (V9) and their crews (V5) are validated like any phase.
- **R18.6 (C37)** Every path calls the validator: neutral seed (`GATE_CHECKS`), economic redispatch / delay repair /
  each neighbourhood move / solver probe (`GATE_CHECKS` via `_admit`, rejections rolled back and logged), the FINAL candidate
  (all `REQUIRED_CHECKS`, incumbent from the accepted head), the CLI, detached serialization and pre-sign readback (all checks
  + `E_ARTIFACT`), and the dispatch recheck (current facts). Cache hydration is never a substitute for a run.
- **R18.7** Determinism: violations sorted by (check, code, entity id, detail); receipt hashes over canonical bytes; the same
  inputs produce the same receipt bytes.
- **R18.8** Persistence: FINAL, DETACHED, READBACK and DISPATCH receipts are always persisted (`focus.ValidationReceipt` +
  `focus.ValidationViolation`); PATH receipts are persisted for retained candidates, and rejected PATH candidates are
  summarized in the candidate's `validator_rejections`. A READBACK receipt always names its `StageId`.
- **R18.9 (C59)** `publication_capability(plan, receipt)` lists every reason a plan cannot be staged, signed or accepted
  (purpose not publishable, missing/foreign/invalid receipt, required skips, kind mismatch). A corrupted plan always has at
  least one reason (asserted for every corpus entry).

## 6. Algorithms — what each check reconstructs and asserts

All times are integer UTC minutes; derived times come from the plan's segments, never from declared start/end fields.

**V1 duration / identity.** For each assignment: its phase exists in the snapshot (`UNKNOWN_PHASE`); job, line, kind and
ordinal match (`IDENTITY_MISMATCH`); a RELEASE phase has no crew (`RELEASE_HAS_CREW`); a verified-complete phase is not
re-planned (`COMPLETE_PHASE_REPLANNED`); segments are positive, ordered, non-overlapping and inside the assignment envelope
(`SEGMENT_INVALID`, `SEGMENT_ENVELOPE_MISMATCH`); Σ active segment minutes = the phase's work minutes (remaining minutes for
in-progress work; no restart fiction) (`WORK_NOT_CONSERVED`); declared work minutes equal the snapshot
(`WORK_DECLARATION_MISMATCH`); the declared estimate equals the duration authority's resolution (`ESTIMATE_MISMATCH` — catches
rework estimated as effort ÷ crew); at most one assignment per phase (`DUPLICATE_PHASE_ASSIGNMENT`); split segments sum to the
parent's elapsed and standard effort (`PARENT_NOT_CONSERVED`).

**V2 precedence.** Topologically derive every phase's start/end and every RELEASE/AND milestone time from placements, verified
anchors and purpose release floors (EXECUTABLE: confirmed receipts only; FORECAST: precision floors). For each hard edge:
FS `pred.end + lag ≤ succ.start`, SS `pred.start + lag ≤ succ.start`, FF `pred.end + lag ≤ succ.end`, SF `pred.start + lag ≤
succ.end` (`PRECEDENCE_VIOLATION`); a placed successor whose hard predecessor is neither placed nor satisfied →
`PREDECESSOR_UNRESOLVED`; an endpoint outside the snapshot → `UNKNOWN_ENDPOINT`; a cycle among phases → `PRECEDENCE_CYCLE`;
an admitted concurrency mode violated (REQUIRED_OVERLAP / NO_OVERLAP / SAME_START) → `CONCURRENCY_VIOLATION`.

**V3 workday.** Shift id syntax and existence (`SHIFT_ID_INVALID`); the line's calendar generation admitted
(`CALENDAR_NOT_ADMITTED`); the shift date inside the bounds (`OUTSIDE_CALENDAR_BOUNDS`) with a known status
(`CALENDAR_DATE_UNKNOWN`); S1/S2 on a nonworking date (`NONWORKING_DAY`); S3 on a nonworking date without the same line's
next date working (`S3_NONWORKING`).

**V4 shift fit.** Rebuild the shift with `build_shift` (DST from real instants): shift known (`SHIFT_UNKNOWN`); every
segment inside open regular/authorized OT windows (`SEGMENT_OUTSIDE_SHIFT_WINDOWS`); the start inside a regular window
(`START_NOT_IN_REGULAR_WINDOW`); start ≤ no-start cutoff, equality allowed (`NO_START_CUTOFF`); start ≥ source cutoff
(`BEFORE_CUTOFF`), ≥ the job's earliest (`BEFORE_JOB_EARLIEST`), ≥ the same-run CS earliest (`BEFORE_CS_EARLIEST`); end ≤ a
declared CS hard latest (`AFTER_CS_HARD_LATEST`); per-person OT ≤ maximum (`OT_EXCEEDS_MAXIMUM`) and only with authorization
(`OT_NOT_AUTHORIZED`); declared regular/OT minutes truthful (`OT_MISREPORTED`).

**V5 full crew.** Requirement status known or affirmatively none (`REQUIREMENTS_UNKNOWN`); a sourced role demand exists
(`ROLE_DEMAND_MISSING`) and is positive (`CREW_DEMAND_UNAVAILABLE`); crew size equals demand (`CREW_SIZE_MISMATCH`); distinct
people (`CREW_DUPLICATE_PERSON`); roles match (`ROLE_MISMATCH`); the pool exists (`POOL_MISSING`) and its key equals (site,
team, shift start date, shift number, source run) for this phase and shift (`POOL_KEY_MISMATCH`); no synthetic person in an
EXECUTABLE plan, decided by origin evidence, never by a flag (`SYNTHETIC_IN_EXECUTABLE`); each member is in the pool for the
purpose (`NOT_POOL_MEMBER`), has an admitted availability window (`NO_AVAILABILITY`), is not rostered only by the candidate
(`CANDIDATE_ONLY_ROSTER`), and individually holds the full bundle over the whole interval from raw holdings (`NOT_QUALIFIED`);
declared holding evidence hashes equal the recomputed ones (`CERT_EVIDENCE_FORGED`).

**V6 non-overlap** (`duty.py`). Rebuild each person's duty: WORK/WAIT/TOOL/OTHER items from assignments, locked carry-in from
the snapshot, TRAVEL re-derived from the policy (§V7). Any overlap across all shift and day labels → `PERSON_OVERLAP`. Tool
overlap is checked when a tool source is mapped; otherwise the item is reported `VACUOUS` with reason "no tool source".

**V7 load.** Re-derive transfers between consecutive located duties in each shift (same aircraft 0, changed aircraft per
policy, A→B→A twice, a contiguous open slot ending by the next start, never across a protected break; after an unknown
location `travel.unknown_origin_minutes` or impossible): missing room → `TRANSFER_MISSING`; unknown origin without policy →
`TRAVEL_ORIGIN_UNKNOWN`. A person with duty in a shift without an admitted window → `NO_ADMITTED_WINDOW`; duty outside open
windows → `OUTSIDE_ADMITTED_WINDOW`; regular sum > cap → `REGULAR_CAP`; OT sum > authorized cap → `OT_CAP`.

**V8 activation.** Recompute N per pool = distinct admitted available members for the purpose (duplicates and absent rows
never inflate it; synthetic people never count in an EXECUTABLE pool); cap = (85·N)//100; activated = union of people
with counted duty in the pool; |activated| > cap → `ACTIVATION_CAP`. The one exception is a FORECAST **virtual support**
pool (MHE/PSC/TST): its N is its 10 synthetic people, so its cap is 8 (A64). The pool's stored cap is never read.

**V9 parts.** In **one topological pass** compute, for every phase, the latest own-and-ancestor part release floor and its
status. EXECUTABLE: an unreceived required part → `PART_NOT_RECEIVED`; a start before the confirmed release →
`BEFORE_PART_RELEASE`. FORECAST: a start before the precision floor (timestamp → ceiling minute; date-only → end of local
date) → `BEFORE_PART_FLOOR`; a conditional placement without its label → `PART_CONDITIONAL_UNLABELLED`. The purpose
split follows DC-04 exactly (`09_DATA_SOURCES.md` §4.6, §10): an `UNKNOWN_ECD` release (including a reopened part with
no ETA/ECD) blocks **every** plan → `PART_RELEASE_UNKNOWN` in both purposes; a `REOPENED` or `REVOKED` release blocks
the **EXECUTABLE** plan only → `PART_RELEASE_BLOCKED` (in FORECAST it is a conditional placement at its floor, labeled);
a blocking shortage with unknown linkage → `PART_SHORTAGE_BLOCKED` in both. All statuses included; the validator
re-derives each status from the snapshot facts and never trusts the candidate's labels.

**E_INVENTORY.** Exactly one disposition per census job (`INVENTORY_MISSING`, `INVENTORY_DUPLICATE`, `INVENTORY_UNKNOWN_JOB`);
admission dispositions respected (`DISPOSITION_CONFLICT`); scheduled jobs admitted (`SCHEDULED_NOT_ADMITTED`), complete in
every phase (`SCHEDULED_INCOMPLETE`) and released (`SCHEDULED_UNRELEASED`); conditional labels consistent
(`CONDITIONAL_LABEL_MISMATCH`); every deferral has a cause (`DEFERRED_WITHOUT_REASON`).

**E_LINEAGE.** Snapshot integrity (`SNAPSHOT_HASH_MISMATCH` → skip all others); bindings to snapshot, source run, scope,
policy and purpose (`SNAPSHOT_MISMATCH`, `SOURCE_RUN_MISMATCH`, `SCOPE_MISMATCH`, `POLICY_MISMATCH`, `PURPOSE_MISMATCH`); plan
hash (`PLAN_HASH_MISMATCH`); truthful proof status — a heuristic run claiming optimality → `UNTRUTHFUL_PROOF`.

**E_CS.** Each placed aircraft's station fact against the active same-run raw `FOCUS_CS_WINDOWS` row (run id, load id, raw
offsets and reference positions): `CS_FACT_MISSING`, `CS_FACT_NOT_ADMITTED`, `CS_FACT_FOREIGN_RUN`, `CS_RAW_ROW_MISSING`,
`CS_RAW_FIELD_MISMATCH`.

**E_COMMITMENT.** For each accepted incumbent assignment: a result exists (`COMMITMENT_RESULT_MISSING`); its day offset is
recomputed (`COMMITMENT_OFFSET_MISMATCH`); the reported outcome matches the placed slot and crew — KEPT = same start and same
crew, CREW_CHANGED = same start and a different full crew, MOVED = a different start, DEFERRED/UNSAFE = not placed, and
OUT_OF_HORIZON/COMPLETED/PERFORMED/MERGED by their definitions (`COMMITMENT_MISREPORTED`, `COMMITMENT_OUTCOME_UNKNOWN`); a
result without an incumbent (`COMMITMENT_WITHOUT_INCUMBENT`); the candidate's incumbent id equals the accepted head's
(`INCUMBENT_MISMATCH`).

**E_ECONOMICS.** Recompute aircraft completions from the derived release times (every required job counts; one unresolved
→ unknown; forecast-only evidence → conditional) and costs through the economics pure functions; any difference with the
candidate → `COMPLETION_MISMATCH` / `ECONOMICS_MISMATCH`.

**E_CAPABILITY.** Placeability for the purpose (`NOT_PLACEABLE_FOR_PURPOSE`); EXECUTABLE plans carry no conditional evidence
(`CONDITIONAL_IN_EXECUTABLE`); FORECAST plans label it (`CONDITIONAL_UNLABELLED`) correctly (`CONDITIONAL_MISLABELLED`).

**E_ARTIFACT** (DETACHED and READBACK kinds; `publication.py`). Strict canonical decode — duplicate keys, unknown fields and
non-finite numbers rejected (`ARTIFACT_UNDECODABLE`), canonical re-encoding equals the bytes (`NON_CANONICAL`), artifact type
(`ARTIFACT_TYPE`), scope/purpose/capability (`SCOPE_MISMATCH`, `PURPOSE_MISMATCH`, `CAPABILITY_MISMATCH`), source run,
snapshot hash and manifest (`SOURCE_RUN_MISMATCH`, `SOURCE_HASH_MISMATCH`, `MANIFEST_MISMATCH`), policy and timezone
(`POLICY_MISMATCH`, `TIMEZONE_MISMATCH`), the full hard-edge graph lineage (`GRAPH_LINEAGE_MISMATCH`), same-run CS lineage
(`CS_LINEAGE_MISMATCH`), obligation dates (`OBLIGATION_DATES_MISMATCH`), frozen goals and their hashes (`GOALS_MISMATCH`,
`GOAL_HASH_MISMATCH`). Then every required check runs on the decoded plan.

**Coverage bookkeeping.**

```text
run.counts[check] += items examined;  run.skipped.add(check) when it cannot run (with reason)
coverage[c] = {"items": counts[c], "status": "SKIPPED" if c in skipped else ("CHECKED" if counts[c] else "VACUOUS"),
               "required": c in required, "reason": …}
required_skips = |{c in required : coverage[c].status == "SKIPPED"}|
valid = (len(violations) == 0) and (required_skips == 0)
```

### 6.1 Building `ValidationInput` (independently, once per snapshot × policy × purpose)

1. Verify the snapshot's content hash once (memoized by snapshot id) — a mismatch short-circuits to `E_LINEAGE`.
2. Index phases by transport id with identity, kind, ordinal, work minutes (remaining for in-progress), status and parent;
   index jobs with dispositions; index hard typed edges (pred → succ, type, signed lag) and verified anchors.
3. Purpose release floors: for EXECUTABLE only confirmed receipts and released milestones; for FORECAST also ETA floors
   (timestamp → ceiling minute, date-only → end of local date) with a conditional flag; revoked/reopened → blocked.
4. Calendars: per line the admitted generation, bounds and per-date status; shifts via `build_shift` (the one shared
   authority) with regular windows, protected windows, OT windows, cutoff instant and DST-correct instants.
5. Workforce: pools by key with purpose members (origin evidence decides synthetic vs real — never a `mock_data` flag), the
   distinct admitted denominator N, `activation_cap = (85·N)//100`; person windows with regular/OT caps and authorizations;
   locked carry-in.
6. Qualifications: raw holdings parsed with the stage 08 date rules into validity intervals (status, revocation, inclusive
   expiry → exclusive next local midnight, sentinel only by explicit policy); requirement bundles (AND groups of OR
   alternatives) and census status per job role.
7. Same-run raw CS rows by (line, station, load id); economics terms and due instants for E_ECONOMICS.

The input is immutable and shared across PATH validations of one optimizer run (built once, reused) — that alone removed most
of the first build's re-hashing cost.

### 6.2 The receipt (canonical JSON, stored in `ReceiptPayload`)

```json
{"schema_version": 1, "id": "VAL-…", "candidate_id": "CND-…", "stage_id": null, "kind": "FINAL",
 "validator_version": "focus-validator-2.0", "snapshot_sha": "…", "policy_sha": "…", "content_sha": "…",
 "check_counts": {"V1": 1709, "V2": 2380, "…": 0},
 "coverage": {"V9": {"items": 0, "status": "VACUOUS", "required": true, "reason": "no part releases in scope"},
              "E_COMMITMENT": {"items": 12, "status": "CHECKED", "required": true, "reason": ""}},
 "required_skips": 0,
 "violations": [{"check": "V7", "code": "TRANSFER_MISSING", "entity_kind": "PERSON", "entity_id": "PER-…",
                 "detail": "no 15-minute open slot between ASG-… (line 1301) ending 600 and ASG-… (line 1302) starting 605"}],
 "valid": false}
```

### 6.3 The DISPATCH kind (used by stage 19's current-action recheck)

A DISPATCH validation rechecks **one accepted assignment** against the **current** source run rather than the plan's
snapshot: the crew members' current certs over the remaining interval (V5), current attendance/roster (V5), the graph and QA
release state of its predecessors (V2), its parts (V9), its shift/line/calendar and CS facts (V3/V4/E_CS), and source
freshness (`dispatch.max_source_age_hours`, 24, fixture_default). Its receipt names the plan, the assignment, the current
source run and every blocking reason (`CERT_REVOKED`, `SHORTAGE_REOPENED`, `PREDECESSOR_INCOMPLETE`,
`ATTENDANCE_WITHDRAWN`, `SOURCE_STALE`, …); a blocked action records a repair request (stage 19, `focus.DispatchCheck` /
`focus.RepairRequest`). It never mutates the accepted plan.

### 6.4 Performance budget

Validation runs on every retained search candidate and three more times per published plan (FINAL, DETACHED, READBACK), so
its cost is multiplied. Targets on the benchmark fleets: build `ValidationInput` once per run; each full validation at
51 aircraft in seconds and at 50 production-shaped aircraft within the 1-minute FINAL budget of stage 17 §6.6; V9 in one
topological pass; no per-violation recomputation of shared indexes. Measure and record per-check timings in the receipt's
diagnostics (not in the hashed payload).

## 7. SQL Server objects

`focus.ValidationReceipt` (`docs/sql/08_focus_planning.md`): `ValidationId = VAL-<sha256(candidate | kind | content sha |
validator version)>`, `CandidateId`, `StageId` (required for READBACK; `CK_ValidationReceipt_Readback`), `Kind`,
`SnapshotSha`, `PolicySha`, `ContentSha`, `ValidatorVersion`, `ChecksRun` (# CHECKED), `ChecksVacuous`, `RequiredSkips`,
`Violations`, `Valid` (`CK_ValidationReceipt_Valid` enforces Valid ⇔ no violations and no required skips), `ReceiptPayload`.
`focus.ValidationViolation`: `(ValidationId, Seq)`, `CheckId` (V1…V9, E_*), `Code`, `EntityKind`, `EntityId`, `Detail`.
Writers: the app/pipeline compute role for PATH/FINAL/DETACHED/DISPATCH; the stager (`usp_RecordValidation`) for READBACK.
`usp_AcceptPlan` (stage 19) refuses acceptance without a clean READBACK receipt for exactly the staged bytes.

## 8. Failure behavior and reason codes

Every violation carries `(check, code, entity kind, entity id, detail)`; the full code list is §6 and
`06_SCHEDULING_CONSTRAINTS.md` §3. Operational outcomes: `valid = false` blocks staging, signing, acceptance and dispatch; the
CLI exits non-zero; `publication_capability` lists the reasons. A validator exception is never "valid": it produces a receipt
with the failing check `SKIPPED` (reason = exception class and message without personal data), hence invalid.

## 9. Tests to write

The mutation corpus (`tests/integration/test_validator_mutations.py`) takes a valid demo FINAL candidate, applies **one**
mutation per entry, and asserts the expected (check, code) is reported, the receipt is invalid and `publication_capability`
is non-empty — through **every** path entry point (in-search gate, FINAL `validate`, CLI, DETACHED `validate_artifact`, READBACK
on bytes staged in the fixture repository and, in CI, on SQL Server 2022).

| Corpus entry | Mutation | Expected |
| --- | --- | --- |
| `V1-work` | shorten a segment by 1 minute | V1 `WORK_NOT_CONSERVED` |
| `V1-restart-fiction` | give an in-progress phase its full original minutes | V1 `WORK_NOT_CONSERVED` |
| `V1-unknown-phase` / `V1-identity` | unknown phase id / wrong line on a phase | V1 `UNKNOWN_PHASE` / `IDENTITY_MISMATCH` |
| `V1-estimate` | replace a rework P75 estimate by effort ÷ crew | V1 `ESTIMATE_MISMATCH` |
| `V2-in-progress-before-predecessor` | place the in-progress successor before its incomplete predecessor's release (A26) | V2 `PRECEDENCE_VIOLATION` |
| `V2-omitted-predecessor` | drop a predecessor's assignment, keep the successor | V2 `PREDECESSOR_UNRESOLVED` |
| `V2-and-release` | start a successor before one branch of an AND release | V2 `PRECEDENCE_VIOLATION` |
| `V3-weekend` / `V3-s3-rule` / `V3-bounds` | S1 on a nonworking day / S3 on a nonworking day before a nonworking day / date outside bounds | V3 codes |
| `V4-break` / `V4-no-start` / `V4-backdate` / `V4-ot-misreported` | segment over a protected break / start at cutoff + 1 / start before the source cutoff / declared OT ≠ derived OT | V4 codes |
| `V5-short` / `V5-duplicate` / `V5-role` | crew of 2 for demand 3 / same person twice / wrong role | V5 codes |
| `V5-unqualified-forged-evidence` | swap in an unqualified person and forge the evidence hash | V5 `NOT_QUALIFIED`, `CERT_EVIDENCE_FORGED` |
| `V5-loan` / `V5-pool-key` / `V5-roster` | person from another team / wrong pool key / person only in the candidate roster | V5 codes |
| `V5-synthetic` | virtual TST person in an EXECUTABLE plan with a spoofed `mock_data=false` (A64) | V5 `SYNTHETIC_IN_EXECUTABLE` |
| `V5-qa-pool` | production person as inspector | V5 `NOT_POOL_MEMBER` / `ROLE_MISMATCH` |
| `V6-overlap` / `V6-carry-in` | overlapping assignments / overlap with locked carry-in in the previous shift's label | V6 `PERSON_OVERLAP` |
| `V7-transfer` | remove the room for an A→B transfer | V7 `TRANSFER_MISSING` |
| `V7-cap` | push a person to 491 duty minutes on 430 + 60 | V7 `OT_CAP` |
| `V8-cap` | add a ninth distinct person to a pool of 10 (A38) | V8 `ACTIVATION_CAP` |
| `V9-part-executable` | place work behind an unreceived part in EXECUTABLE | V9 `PART_NOT_RECEIVED` |
| `V9-forecast-floor` | FORECAST start before a date-only ECD's end-of-day floor; drop the conditional label | V9 `BEFORE_PART_FLOOR`, `PART_CONDITIONAL_UNLABELLED` |
| `E-inventory-missing` / `E-inventory-blocked` | drop a blocked job's disposition / schedule a blocked job | E_INVENTORY codes |
| `E-lineage-hash` / `-snapshot` / `-policy` / `-proof` | tamper snapshot hash / wrong snapshot / wrong policy / claim optimality | E_LINEAGE codes |
| `E-cs-forged` | forge station, load id and offset on a CS fact | E_CS `CS_RAW_FIELD_MISMATCH` |
| `E-commitment-misreported` / `-missing` | report KEPT for a moved task / drop a result | E_COMMITMENT codes |
| `E-economics-cost` / `-completion` | change a cost / a completion | E_ECONOMICS codes |
| `E-capability-conditional` | conditional assignment in an EXECUTABLE plan | E_CAPABILITY `CONDITIONAL_IN_EXECUTABLE` |
| `A48-detached-*` (6 entries) | in canonical bytes: change a crew, a root edge, the timezone, a station/load, an offset, the source hash | E_ARTIFACT codes (DETACHED and READBACK) |

Plus:

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_zero_violations_with_a_skipped_required_check_is_invalid` | FINAL validation without the incumbent where one is required → E_COMMITMENT `SKIPPED`, `required_skips = 1`, `valid = false` | A47 |
| `test_snapshot_hash_mismatch_skips_everything` | tampered snapshot → all other checks `SKIPPED`, invalid | A47 |
| `test_every_corpus_entry_has_a_publication_reason` | for every entry `publication_capability` non-empty | R18.9 |
| `test_validator_never_imports_engine` | import graph of `focus.validation` contains no `focus.engine` module | R18.1 |
| `test_coverage_nonzero_on_the_demo` | demo FINAL receipt: V1–V9 each `CHECKED` (items > 0) or justified `VACUOUS` | A47 |
| `test_receipt_bytes_are_deterministic` | validate twice → identical canonical receipt bytes | R18.7 |
| `test_every_search_path_rolls_back_an_invalid_candidate` (with stage 15) | forged violation on each path → rolled back, logged | A47 |
| `test_readback_receipt_requires_stage_id` (SQL, CI) | insert READBACK without StageId → `CK_ValidationReceipt_Readback` violation | C59 |
| `test_validation_time_at_scale` (benchmark) | 51/100/150 aircraft → validation time and peak memory recorded; V9 single pass | A70 |
| `test_validator_exception_is_invalid` | a check raises → that check `SKIPPED` with the exception reason, receipt invalid | R18.3 |
| `test_synthetic_decided_by_origin_not_flag` | spoofed `mock_data=false` on a virtual person in EXECUTABLE → `SYNTHETIC_IN_EXECUTABLE` | A64 |
| `test_stored_pool_cap_is_ignored` | candidate declares a larger pool cap → V8 uses (85·N)//100 recomputed | A38 |
| `test_dispatch_kind_blocks_revoked_cert` (with stage 19) | cert revoked after acceptance → DISPATCH receipt invalid with `CERT_REVOKED`; accepted plan unchanged | A53 |
| `test_gate_checks_exclude_only_e_commitment` | `GATE_CHECKS == REQUIRED_CHECKS − {E_COMMITMENT}` | R18.4 |
| `test_validation_input_built_once_per_run` | an optimizer run with 20 PATH validations → one snapshot integrity verification | R18.6 |

## 10. Lessons from the first build

1. **"Validator 0" without coverage was possible** in an early design (checks silently skipped). Coverage statuses and the
   required-skip rule make it impossible; keep `test_zero_violations_with_a_skipped_required_check_is_invalid` forever.
2. **Never trust declarations.** Forged evidence hashes, stored pool caps and candidate-declared conditional flags were the
   easiest way to fool a validator that read them. Recompute everything; flag mismatched declarations.
3. **Real defects caught**: an in-progress successor placed before its incomplete predecessor; a repair/continuity move
   activating a ninth person past the cap; a forged station/offset on a CS fact; a rework estimate computed as effort ÷ crew.
   Each is a corpus entry.
4. **Validation was 18% of plan time at 5 aircraft, two thirds of it re-hashing**; at 50 aircraft each validation took
   ≈ 45 s. Verify snapshot integrity once per `ValidationInput`, memoize transport ids, and compute V9 in one topological pass
   (the first build's per-shortage walks took minutes and ≈ 4 GB at 23,301 open late parts).
5. **Run it everywhere.** The detached-bytes and readback checks caught serialization bugs (timezone, root edge) that the
   in-memory check could not see.
6. **Exceptions are not passes.** A crashing check must yield an invalid receipt, never a missing violation.

## 11. Acceptance gate

```bash
python -m pytest -q tests/integration/test_validator_mutations.py tests/unit/test_validation_coverage.py
python -m focus.cli validate --candidate <demo final candidate> --all-required
```

Evidence (`evidence/18/REPORT.md`): the corpus table with each entry's observed (check, code) per path, the demo FINAL
coverage table, determinism proof, the import-graph test, validation timings at 51/100/150 aircraft, and A26, A38, A47, A48
(detached), A64 expected vs observed. STATUS.json stage 18 → `fixture_verified`.

## 12. Do not

- Do not import `focus.engine` or read any scheduler feasibility flag, cap, evidence id or label as truth.
- Do not report valid with a required check skipped; do not swallow exceptions.
- Do not skip in-progress phases, unresolved predecessors or unknown endpoints.
- Do not let a cached or hydrated receipt stand in for running the validator on the exact bytes in hand.

## 13. Hand-off

Stage 19 uses `validate_artifact(kind=DETACHED)` before staging and `validate_artifact(kind=READBACK)` on the exact staged
bytes (stager role, `usp_RecordValidation`), signs only bytes with a clean READBACK receipt, and uses the DISPATCH kind for
current-action rechecks. Stage 20 requires FINAL validity before staging. Stage 31 re-runs the whole corpus as part of
acceptance. The validator's codes are the vocabulary of explanations (stage 29) and of the Team Lead's blocked-action reasons
(stage 27).
