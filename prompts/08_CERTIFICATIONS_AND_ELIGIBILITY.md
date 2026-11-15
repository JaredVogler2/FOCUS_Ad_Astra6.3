# Prompt 08 — Certifications and eligibility

> Stage 08 of 31 · Needs: 06 (admission and projection framework), 07 (people, `by_native`, pools, virtual support) ·
> Produces: `focus/data/qualifications.py` (requirement census and bundles, holdings, revocations, the certification
> catalog, matrix notes; admission step `qualifications`), `focus/eligibility.py` (whole-interval coverage, `holds`,
> bundle checks, held intervals, `usable_applicable`, rare-bundle holders, `match_crew`, `qualification_sha`, the
> `Eligibility` service), `focus/data/eligibility_projection.py` (S06 certification and eligibility projections), the
> SQL views of `sql/programmability/07_workforce_eligibility.sql` exercised end to end, CLI
> `eligibility explain|job|person`, tests · Requirement IDs: C05, C06, C14, C22, C34, C35 · Acceptance cases: A11, A12,
> A13, A14, A34, A41, A64, A243, A244, A245, A246, A248, A249

## 1. Why this stage matters

Aircraft work is certificate-controlled. A mechanic without a valid certificate for the critical process cannot
legally perform the job, and an inspector without the inspection certificate cannot buy it off. FOCUS must therefore
know, for every job, exactly which certificates are required (and that "no rows" is not "no requirement"), for every
person exactly which certificates are valid at every minute (inclusive expiry, revocation, not-yet-valid, unparseable
dates), and from both, exactly which people are eligible for each job in each shift. A crew is only real when **each**
member holds the **whole** bundle over the **whole** interval — never a union across people, never a percentage, never a
"SUBST" label from a matrix.

The owner asked for this to be visible in SQL Server: certs-to-jobs, certs-to-people and therefore eligible people per
job. This stage writes those projections from the one Python authority and proves, on the engine, that the views return
only individual supersets and never a borrowed person.

## 2. Read first (exact files and sections in this repository)

| Read | Why |
| --- | --- |
| `docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md` — all of it (§3 certs-to-jobs, §4 certs-to-people, §7 virtual support holdings, §8 eligibility, §9 SQL, §10 codes, §11 vectors, §13 resolutions) | The normative rules; every number and code here comes from it |
| `docs/reference/09_DATA_SOURCES.md` §2.3–§2.5, §4.8 (`soi_cert_requirements`, `cert_course_map`, `mechanic_certs`, `cert_eligibility_matrix`, `requirement_census`, `requirement_alternatives`, `holding_events`) | Capture rules, exact text, strict values, as-of visibility |
| `docs/reference/06_SCHEDULING_CONSTRAINTS.md` G13, G14, G15, G24 | The constraint groups this stage owns and their proofs |
| `docs/reference/03_POLICY_REGISTRY.md` rows `qualifications.*`, `qa.inspector_*`, `crew.*`, `support.virtual_cert_union`, `shift.timezone`; new keys `crew.match_max_nodes`, `qualifications.projection_horizon_days` | Values and authority labels |
| `docs/reference/13_ACCEPTANCE_CATALOG.md` A11–A14, A34, A41, A64 and reference §12 (A243–A246, A248, A249) | Exact acceptance wording |
| `docs/sql/06_focus_snapshot_workforce.md`, `schema/tables/06_focus_snapshot_workforce.yaml` | The certification and eligibility tables and their CHECK constraints |
| `sql/programmability/07_workforce_eligibility.sql`, `sql/tests/07_eligibility_test.sql` | The views and the A/B/C proof (already engine-verified — install, do not rewrite) |
| `prompts/02_CANONICAL_DOMAIN.md` §6.1–§6.4 | `RequirementBundle`, `Holding`, `RuleDecision`, `CrewRole.qualification_sha`, the `Eligibility.check` protocol, time helpers |
| `prompts/07_WORKFORCE_AND_POOLS.md` §4 | `WorkforceFacts`, `PoolBook`, `VirtualSupport`, `RequirementsView`, `eligibility_projection_end` |
| `prompts/12_QUALITY_AND_PHASES.md` §4.2, R12.13–R12.14; `prompts/13_DUTY_LEDGER_AND_CREW_SELECTION.md` §3–§4, R13.10–R13.16; `prompts/18_INDEPENDENT_VALIDATOR.md` V5 | Who consumes your bundles, decisions and matcher |

## 3. Inputs you can rely on (from earlier stages)

- **Stage 02:** `RequirementBundle(groups, role, count, census, evidence)`, `Holding`, `RuleDecision(code, status,
  reason, evidence)`, `CrewRole(person, role, qualification_sha, availability_id)`, `digest_id`, canonical JSON,
  integer UTC minutes, `start_of_local_day` / `next_local_midnight` (zone = `shift.timezone`).
- **Stage 05/06:** the captures `soi_cert_requirements` (required), `mechanic_certs` (required), `cert_course_map`,
  `cert_eligibility_matrix`, `requirement_census`, `requirement_alternatives`, `holding_events` (as of the cut, latest
  revision, voided removed), the census `job_index` (exact `(line, SOI)` bytes), the admission framework and projection
  writer, `DispositionBook` (block / executable-only with reasons), `Gap`.
- **Stage 07:** `WorkforceFacts.people` and `by_native` (a holding or event is admitted only for a known person),
  `PoolBook` (pools, purpose members, windows), `VirtualSupport(people, union_codes, validity)`, `is_synthetic_person`,
  `eligibility_projection_end(cutoff, policy)`, the `RequirementsView` protocol you implement.

## 4. Deliverables (modules, functions, tables, CLI commands, endpoints — exact names)

### 4.1 `focus/data/qualifications.py` — admission step `qualifications` (order 8)

```python
class CensusState(StrEnum):                       # stage 02 values
    REQUIRED = "required"; AFFIRMATIVELY_NONE = "affirmatively_none"; UNKNOWN = "unknown"
def census_code(state: CensusState) -> str: ...   # "REQUIRED" | "AFFIRMATIVELY_NONE" | "UNKNOWN" — the ONLY mapping used by
                                                  # projections, API payloads and UI filters; comparisons use the enum

@dataclass(frozen=True) class DateParse: value: date | None; form: str | None; problem: str | None; sentinel: bool
def parse_cert_date(raw: str | None, forms: Sequence[str], sentinel: str | None) -> DateParse: ...
def map_status(raw: str | None, active: Sequence[str], inactive: Sequence[str]) -> str: ...

@dataclass(frozen=True) class RevocationWindow: start: datetime; end: datetime | None; revoke_ref: str | None
                                                reinstate_ref: str | None
@dataclass(frozen=True) class Holding:            # stage 02 Holding + the fields reference §4 requires
    id: str; person: str; cert: str; status: str; validity: str          # BOUNDED | PERPETUAL | UNKNOWN
    valid_from: datetime | None; valid_to: datetime | None
    revoked_at: datetime | None; revoked_windows: tuple[tuple[datetime, datetime], ...]
    raw_status: str | None; raw_start: str | None; raw_expiry: str | None
    start_form: str | None; start_problem: str | None; expiry_form: str | None; expiry_problem: str | None
    applicability: str; source_ordinal: int | None; date_timezone: str; evidence: EvidenceRef | None

def build_revocations(events, by_native: Mapping[tuple[str, str], str]) -> Mapping[tuple[str, str], tuple[RevocationWindow, ...]]: ...
def build_holdings(rows, by_native, revocations, policy: Policy, run_id: str) -> tuple[tuple[Holding, ...], tuple[Note, ...]]: ...
def synthetic_holdings(support: VirtualSupport, run_id: str, tz: str) -> tuple[Holding, ...]: ...   # SYNTHETIC_TEAM_UNION

@dataclass(frozen=True) class JobRequirement:
    job: str; line: int; soi: str; state: CensusState; bundle: RequirementBundle | None; basis: str
    positive_rows_kept: int; positive_rows_dropped: int; distinct_positive_codes: int
    approved_groups: int; unapproved_alternative_rows: int; has_affirmative_census: bool
    census_evidence: str | None; rework_class: str | None; text: str | None

def build_requirements(census, requirement_rows, alternative_rows, census_rows, policy: Policy
                       ) -> tuple[Mapping[str, JobRequirement], tuple[Note, ...]]: ...
def bundle_with_count(bundle: RequirementBundle | None, count: int) -> RequirementBundle | None: ...   # used by stage 12
def inspector_bundle(policy: Policy) -> RequirementBundle: ...      # qa.inspector_cert_groups, role INSPECTOR, count 1, REQUIRED
def bundle_id(groups: tuple[tuple[str, ...], ...]) -> str: ...      # digest_id("BND", groups)
def cert_id(code: str) -> str: ...                                  # digest_id("CRT", code)  (exact UTF-8 bytes)
def build_catalog(requirements, holdings, course_rows, policy) -> tuple[CatalogEntry, ...]: ...
def matrix_label_notes(matrix_rows, by_native, job_index, eligibility: "Eligibility", cutoff_minute: int) -> tuple[Note, ...]: ...

@dataclass(frozen=True) class QualificationsFacts:                 # implements prompt 07's RequirementsView
    requirements: Mapping[str, JobRequirement]; holdings: tuple[Holding, ...]
    revocations: Mapping[tuple[str, str], tuple[RevocationWindow, ...]]; catalog: tuple[CatalogEntry, ...]
    inspector: RequirementBundle; notes: tuple[Note, ...]
    def required_codes(self) -> Mapping[str, frozenset[str]]: ...

class QualificationsStep:          # AdmissionStep
    name = "qualifications"; order = 8; requires = ("workforce",)
    def apply(self, ctx: AdmissionContext) -> StepResult: ...       # section "qualifications"; blocks UNKNOWN jobs
```

### 4.2 `focus/eligibility.py` — the one eligibility authority

```python
class Reason(StrEnum):
    VALID = "VALID"; NOT_HELD = "NOT_HELD"; STATUS_EXPIRED = "STATUS_EXPIRED"; STATUS_REVOKED = "STATUS_REVOKED"
    STATUS_SUSPENDED = "STATUS_SUSPENDED"; STATUS_INACTIVE = "STATUS_INACTIVE"; STATUS_UNKNOWN = "STATUS_UNKNOWN"
    VALIDITY_UNKNOWN = "VALIDITY_UNKNOWN"; NOT_YET_VALID = "NOT_YET_VALID"
    EXPIRES_DURING_INTERVAL = "EXPIRES_DURING_INTERVAL"; EXPIRED = "EXPIRED"; REVOKED = "REVOKED"

class HoldingIndex:
    def __init__(self, holdings: Iterable[Holding]): ...                       # minutes: start ceil, end floor (§6.5)
    def covers(self, h: "IndexedHolding", s: int, e: int) -> Reason: ...       # reference §8.1, in order
    def holds(self, person: str, cert: str, s: int, e: int) -> tuple[bool, Reason, str | None]: ...   # (held, reason, holding id)
    def held_intervals(self, person: str, cert: str, window: tuple[int, int]) -> tuple[tuple[int, int], ...]: ...
    def usable_certs(self, person: str, s: int, e: int, applicable: frozenset[str] | None = None) -> frozenset[str]: ...

@dataclass(frozen=True) class GroupResult: ordinal: int; satisfied_by: str | None; holding: str | None
                                           reasons: tuple[tuple[str, Reason], ...]        # per option, in option order
@dataclass(frozen=True) class WindowDecision: decision: str; code: str                     # reference §8.3–§8.4
                                              pieces: tuple[tuple[int, int], ...]; missing: str | None
                                              groups: tuple[GroupResult, ...]

class Eligibility:
    def __init__(self, snapshot_id: str, policy_sha: str, index: HoldingIndex,
                 requirements: Mapping[str, JobRequirement], team_demand: Mapping[str, frozenset[str]]): ...
    def check(self, person: str, role: "RoleDemand", phase: "Phase", interval: Interval, snapshot=None) -> RuleDecision: ...
    def check_bundle(self, person: str, bundle: RequirementBundle | None, start: int, end: int) -> RuleDecision: ...
    def explain(self, person: str, bundle: RequirementBundle | None, start: int, end: int) -> tuple[GroupResult, ...]: ...
    def bundle_intervals(self, person: str, bundle: RequirementBundle, window: tuple[int, int]) -> tuple[tuple[int, int], ...]: ...
    def decide_window(self, person: str, bundle: RequirementBundle | None, window: tuple[int, int]) -> WindowDecision: ...
    def evidence(self, person: str, bundle: RequirementBundle, start: int, end: int) -> tuple[str, ...]: ...   # covering holding ids per group
    def usable_applicable(self, person: str, team: str, start: int, end: int) -> int: ...
    def rare_holders(self, members: Iterable[str], bundle: RequirementBundle, window: tuple[int, int],
                     rare_max: int) -> frozenset[str] | None: ...   # holders when 0 < count ≤ rare_max, else None

@dataclass(frozen=True) class RoleSlot: slot_id: str; role: str; bundle: RequirementBundle | None
@dataclass(frozen=True) class MatchResult: status: str                 # MATCHED | INFEASIBLE | UNKNOWN
                                           code: str; detail: str; people: tuple[str, ...] | None
                                           candidates: tuple[tuple[str, int], ...]; nodes: int
def match_crew(slots: Sequence[RoleSlot], people: Iterable[str], qualifies: Callable[[str, RoleSlot], RuleDecision], *,
               preference: Callable[[str], tuple] | None = None, feasible: Callable[[tuple[str, ...]], bool] | None = None,
               max_nodes: int) -> MatchResult: ...                     # max_nodes = policy crew.match_max_nodes
def qualification_sha(person_id: str, bundle_id: str, start: int, end: int, holding_ids: Sequence[str], code: str) -> str: ...
```

`Eligibility.check` is the stage-02 protocol: it resolves the job's census state (`UNKNOWN` → unknown
`REQUIREMENTS_UNKNOWN`) and delegates to `check_bundle(person, role.bundle, interval.start, interval.end)`. Prompt 13's
calls `Eligibility.check(person, role_bundle, start, end)` and `qualifies(...)` map to `check_bundle`.

### 4.3 `focus/data/eligibility_projection.py` — S06 certification and eligibility projections

Registers and provides every NOT NULL column of `focus.SnapshotCertification`, `focus.SnapshotJobRequirement`,
`focus.SnapshotRequirementBundle`, `focus.SnapshotRequirementGroup`, `focus.SnapshotRequirementOption`,
`focus.SnapshotPersonHolding` (source and synthetic holdings), `focus.SnapshotHoldingRevocation`,
`focus.SnapshotRoleDemand` (from stage 12's `Phase.role_demands`), `focus.SnapshotQualification` and
`focus.SnapshotQualificationReason`; adds its notes to the `qualifications` section for prompt 07's note provider.
Tables whose inputs do not exist yet (role demands before stage 12, decisions before stage 10's pools) stay deferred.

### 4.4 SQL views (already in the repository — install, exercise, do not rewrite)

`focus.vCertsToJobs`, `focus.vCertsToPeople`, `focus.vEligiblePersonJobShift`, `focus.vEligiblePersonJob`,
`focus.vRoleSlotCoverage` (`sql/programmability/07_workforce_eligibility.sql`; reference §9.2). They only join what this
stage wrote. Granted to the app reader by the generated `90_roles_and_grants.sql` (pattern `focus.*`).

### 4.5 CLI (the authority, not SQL)

| Command | Output | Exit |
| --- | --- | --- |
| `python -m focus.cli eligibility explain --snapshot SNP-… --person <native key> --job <line>/<SOI> [--phase KIND:ORDINAL] --start RFC3339 --end RFC3339` | decision, code, per-group per-option reasons, covering holding ids, `qualification_sha` | 0 allowed, 1 denied/unknown, 2 bad input |
| `python -m focus.cli eligibility job --snapshot SNP-… --job <line>/<SOI> [--date YYYY-MM-DD] [--shift N] [--purpose EXECUTABLE\|FORECAST] [--compare-sql]` | eligible people per projected shift (keys only); with `--compare-sql` the diff against `vEligiblePersonJobShift` must be empty | 0; 1 parity difference |
| `python -m focus.cli eligibility person --snapshot SNP-… --person <native key>` | parsed holdings (status, validity, dates, revocations) and the slots the person qualifies for | 0; 2 unknown person |

## 5. Rules (numbered, normative MUST / MUST NOT, each tagged with its requirement ID)

**Certs-to-jobs (C05, C14)**

1. **R08.1 (C05)** MUST match requirement, alternative and census rows to census jobs on exact (`LINE_NUMBER`, SOI) bytes
   and MUST build bundles in the exact order of reference §3.2: positive codes (`REQ_CERT` exactly `'Y'` or NULL; first
   appearance; others → `REQ_CERT_NOT_Y`), approved groups by `GroupId` bytes (rows without `ApprovalRef` →
   `ALTERNATIVE_UNAPPROVED`), then remaining positive codes as one-code groups.
2. **R08.2 (C05, A14)** A job with no group and no affirmative census (`AFFIRMATIVELY_NONE` with evidence; without
   evidence → `CENSUS_EVIDENCE_MISSING`) is `UNKNOWN` and MUST be blocked in every purpose with `REQUIREMENTS_UNKNOWN`;
   absence of rows MUST NOT mean cert-free; rework MUST NOT inherit or clear requirements.
3. **R08.3 (C05)** `AFFIRMATIVELY_NONE` waives only the certificate check; the crew count, pool and availability rules
   still apply.
4. **R08.4 (C05)** `CRITICAL_PROCESS_NAME`, `CERT_TYPE`, the course map and census `Applicability` MUST NOT form OR groups
   or restrict holdings (`qualifications.group_by_critical_process` must be false); holdings apply to every job requiring
   the code (`ALL_JOBS_REQUIRING_CODE`).
5. **R08.5 (C14)** QA phases use `inspector_bundle(policy)` (one INSPECTOR, team `qa.inspector_team`); an empty policy
   bundle is refused at policy load (`QA_BUNDLE_EMPTY`). Crew counts come from stage 09 (`TOTAL_MECHANICS`, simultaneous);
   `count ≤ 0` is `CREW_DEMAND_UNAVAILABLE`, never 1.

**Certs-to-people (C34)**

6. **R08.6 (C34)** Holdings only for known people (`HOLDING_PERSON_UNKNOWN`); NULL, `''` or whitespace-only codes →
   `HOLDING_CERT_BLANK`; status mapping exactly reference §4.2 (only `ACTIVE` qualifies; other letter case → `UNKNOWN`).
7. **R08.7 (C34, A13)** Dates parsed strictly in the order of reference §4.3; equivalent encodings agree; the sentinel is
   compared by value and applies to the expiry only; problems make validity `UNKNOWN` (never unlimited); no year-10000
   arithmetic (`UNREPRESENTABLE`).
8. **R08.8 (C34, A243)** Certificate dates are site-local dates in `shift.timezone`: `valid_from =
   start_of_local_day(start)`, `valid_to = next_local_midnight(expiry)` (inclusive expiry), whatever datetime map the
   dataset uses.
9. **R08.9 (C34)** Revocations come only from `holding_events` (reference §4.5) and apply to every row of (person, cert);
   effective time drives validity; unknown event kinds → `HOLDING_EVENT_UNKNOWN`.

**Eligibility (C05, C06, C34)**

10. **R08.10 (C34)** `covers` MUST apply the seven checks of reference §8.1 in order with the exact boundaries
    (`valid_from = s` and `valid_to = e` pass; an open revocation exactly at `e` passes; a closed window touching at `s`
    passes). Engine, validator, dispatch and projection MUST produce identical reasons for identical inputs.
11. **R08.11 (C05, A12)** `holds` = VALID if any row covers, else the code-point-smallest reason (`NOT_HELD` without
    rows). A bundle is held only when **every** AND group has an option held **by the same person over the whole
    interval**; certificates MUST NOT be combined across people (`qualifications.full_bundle_every_member` must be true).
12. **R08.12 (C05)** Decisions: `CERT_BUNDLE_HELD`, `CERT_BUNDLE_NOT_HELD` with `missing (c:R OR …) AND (…)`,
    `AFFIRMATIVELY_NONE`, unknown `REQUIREMENTS_UNKNOWN`. `bundle_intervals` MUST be exact: `check_bundle(s, e)` is
    allowed iff `[s, e)` lies inside one returned piece.
13. **R08.13 (C06, A11)** Eligible people for a slot are only members of `PoolBook.pool_for(slot.team, shift)` for the
    purpose; EXECUTABLE excludes synthetic people and executable-ineligible jobs. No other pool is ever consulted.
14. **R08.14 (C14, A34, A245)** A slot's crew is exactly `count` distinct eligible people; several slots on one phase are
    filled by `match_crew` with distinct people; an exhausted search is `SEARCH_BOUND` (unknown) — never a relaxed role,
    a partial crew or a duplicate.
15. **R08.15 (C22, A41)** `usable_applicable(person, team, s, e)` counts only codes of the team's demanded union that the
    person holds over `[s, e)`; `rare_holders` returns the holders of a bundle when `0 < holders ≤ crew.rare_holders_max`
    over the shift window. These are the only scarcity inputs prompt 13 may use.
16. **R08.16 (C05)** `CrewRole.qualification_sha` MUST be `qualification_sha(...)` over the covering holdings of the
    satisfied options (reference §8.7); V5 recomputes it (`CERT_EVIDENCE_FORGED`).
17. **R08.17 (C05)** `FOCUS_CERT_ELIGIBILITY` MUST NOT grant, deny, substitute, rank or set membership; it only produces
    bounded notes (`ELIGIBILITY_MATRIX_DISAGREES`, `ELIGIBILITY_MATRIX_UNMATCHED`, keys only).
18. **R08.18 (C05, A249)** Codes compare as exact bytes everywhere (Python `==` on `str`; SQL `varbinary` casts; joins on
    `CertId`). A required code longer than 20 characters → note `CERT_CODE_TOO_LONG_TO_HOLD` (`IsHoldable = 0`); its slots
    are `CREW_UNQUALIFIED`, never cert-free (A248).
19. **R08.19 (C35, A64)** Virtual support people hold exactly their team's union codes (`support.virtual_cert_union` must
    be true) as `SYNTHETIC_TEAM_UNION` holdings over the horizon; they are eligible only for FORECAST/SCENARIO.
20. **R08.20** Caches are keyed by (snapshot id, policy SHA, person, bundle id, start, end). Only a whole-window **yes**
    may be reused for a sub-interval; everything else is recomputed exactly (D-20).
21. **R08.21** The projection stores decisions for pools with `EligibilityProjected = 1` (shift start before
    `eligibility_projection_end`), every member, every bundle demanded by a placeable slot of the pool's team, over
    `[shift start, max(shift end, OT window end))`. SQL never computes a decision.

## 6. Algorithms and data flow (pseudo-code, formulas, worked examples)

### 6.1 Where this stage runs

| When | What |
| --- | --- |
| admission order 8 | `QualificationsStep`: catalog, requirements (blocks `UNKNOWN` jobs in the `DispositionBook`), holdings, revocations, inspector bundle, notes, matrix notes (cut minute) |
| admission order 11 (prompt 07) | `PoolsStep` reads `required_codes()` for virtual support |
| projection | `eligibility_projection.py`: certs-to-jobs and certs-to-people tables; role demands from stage 12's phases; decisions for projected pools (needs stage 10's shifts through the pools) |
| engine (stages 13, 15–17) | `Eligibility.check_bundle` / `decide_window` / `usable_applicable` / `rare_holders` / `match_crew` |
| validator (18), dispatch (19) | independent re-derivation with the same rule text; the same code tables |

### 6.2 `build_requirements`

```python
for job in census.jobs:                                             # every census job, COMPLETE anchors included
    rows = [r for r in requirement_rows if (r.LINE_NUMBER, bytes(r.SOI_ID)) == job.key_bytes]
    kept = [r for r in rows if r.REQ_CERT is None or r.REQ_CERT == "Y"]          # exact; ' ' and '' drop
    dropped = len(rows) - len(kept)                                                # note REQ_CERT_NOT_Y (count)
    positives = list(dict.fromkeys(r.CERT_CODE for r in kept))                    # first appearance wins
    alt = rows of requirement_alternatives for the job
    unapproved = [a for a in alt if not a.ApprovalRef]                             # note ALTERNATIVE_UNAPPROVED
    groups_by_id = {}
    for a in alt if a.ApprovalRef: groups_by_id.setdefault(a.GroupId, []).append(a.CertCode)
    approved = [tuple(dict.fromkeys(codes)) for gid, codes in sorted(groups_by_id.items(), key=lambda kv: kv[0].encode())]
    in_groups = {c for g in approved for c in g}
    groups = tuple(approved) + tuple((c,) for c in positives if c not in in_groups)
    affirmative = any(c.Status == "AFFIRMATIVELY_NONE" and c.EvidenceRef for c in census rows of the job)
    state = REQUIRED if groups else AFFIRMATIVELY_NONE if affirmative else UNKNOWN
    bundle = RequirementBundle(groups, "MECHANIC", 0, state, evidence) if state is not UNKNOWN else None
    if state is UNKNOWN: ctx.book.add(job, "BLOCKED", "REQUIREMENTS_UNKNOWN: no positive requirement rows and no affirmative census (never cert-free)")
```

### 6.3 `parse_cert_date` and `build_holdings`

```python
FORMS = {"YYYY/MM/DD": (r"^(\d{4})/(\d{2})/(\d{2})$", "SLASH"), "YYYY-MM-DD": (r"^(\d{4})-(\d{2})-(\d{2})$", "ISO"),
         "YYYYMMDD": (r"^(\d{4})(\d{2})(\d{2})$", "COMPACT")}
def parse_cert_date(raw, forms, sentinel):
    if raw is None or raw.strip() == "": return DateParse(None, None, "BLANK", False)
    if raw != raw.strip(): return DateParse(None, None, "MALFORMED", False)
    for f in forms:
        rx, name = FORMS[f]
        if m := re.fullmatch(rx, raw):
            try: d = date(int(m[1]), int(m[2]), int(m[3]))
            except ValueError: return DateParse(None, name, "OUT_OF_RANGE", False)
            if sentinel is not None and d == parse_cert_date(sentinel, forms, None).value:
                return DateParse(None, "SENTINEL", None, True)
            return DateParse(d, name, None, False)
    return DateParse(None, None, "MALFORMED", False)

for ordinal, row in enumerate(mechanic_certs):                       # dataset order; ordinal is the evidence
    person = by_native.get((namespace, row.BEMS_ID))
    if person is None: note("HOLDING_PERSON_UNKNOWN", row.BEMS_ID); continue
    if row.CERT_CODE is None or row.CERT_CODE.strip() == "": note("HOLDING_CERT_BLANK", row.BEMS_ID); continue
    status = map_status(row.STATUS, active, inactive)
    start = parse_cert_date(row.LAST_CERT_DATE, forms, None); exp = parse_cert_date(row.CERT_EXP_DATE, forms, sentinel_text)
    tz = policy["shift.timezone"]
    if start.problem or (exp.problem and not exp.sentinel): validity, vf, vt = "UNKNOWN", None, None
    elif exp.sentinel: validity, vf, vt = "PERPETUAL", start_of_local_day(start.value, tz), None
    elif exp.value == date.max: validity, vf, vt = "UNKNOWN", None, None     # UNREPRESENTABLE (no sentinel policy)
    else: vf, vt = start_of_local_day(start.value, tz), next_local_midnight(exp.value, tz)
          validity = "BOUNDED" if vf < vt else "UNKNOWN"                      # RANGE_INVALID
    windows = revocations.get((person, row.CERT_CODE), ())
    Holding(id=digest_id("HLD", (run_id, ordinal)), ..., revoked_at=open window start or None,
            revoked_windows=closed windows, applicability="ALL_JOBS_REQUIRING_CODE", source_ordinal=ordinal, date_timezone=tz)
```

### 6.4 `build_revocations`

```python
events = sorted(latest visible non-voided holding events, key=lambda e: (e.EffectiveAtUtc, (e.EvidenceRef or "").encode()))
for e in events:
    key = (by_native.get((ns, e.BemsId)), e.CertCode)
    if key[0] is None: continue                                   # unknown person: counted, ignored
    if e.EventKind == "REVOKED":    open.setdefault(key, (e.EffectiveAtUtc, e.EvidenceRef))
    elif e.EventKind == "REINSTATED" and key in open:
        start, ref = open.pop(key)
        if e.EffectiveAtUtc > start: closed[key].append(RevocationWindow(start, e.EffectiveAtUtc, ref, e.EvidenceRef))
    elif e.EventKind not in ("REVOKED", "REINSTATED"): note("HOLDING_EVENT_UNKNOWN", ...)
```

### 6.5 Coverage, `holds` and the bundle

Holdings are indexed in integer minutes: `start = ceil_minute(valid_from)`, `end = floor(valid_to)` (BOUNDED) or
`+∞` (PERPETUAL); revocation start = floor, reinstatement = ceil (never a longer valid window than the source).

```python
def covers(h, s, e):
    if h.status != "ACTIVE": return Reason(f"STATUS_{h.status}")
    if h.validity == "UNKNOWN": return VALIDITY_UNKNOWN
    if h.start > s: return NOT_YET_VALID
    if h.end < e: return EXPIRED if h.end <= s else EXPIRES_DURING_INTERVAL
    if h.revoked is not None and h.revoked < e: return REVOKED
    if any(a < e and s < b for a, b in h.windows): return REVOKED
    return VALID

def holds(person, cert, s, e):
    rows = index[(person, cert)]
    if not rows: return False, NOT_HELD, None
    valid = sorted(h.id for h in rows if covers(h, s, e) is VALID)
    if valid: return True, VALID, valid[0]
    return False, min((covers(h, s, e) for h in rows), key=lambda r: r.value), None   # code point order

def check_bundle(person, bundle, s, e):
    if bundle is None: return RuleDecision("REQUIREMENTS_UNKNOWN", "unknown", "requirements unknown (never cert-free)", ())
    if not bundle.groups: return RuleDecision("AFFIRMATIVELY_NONE", "allowed", "affirmative no-certificate census", ev)
    failed = []
    for group in bundle.groups:
        results = [(c, *holds(person, c, s, e)) for c in group]
        if not any(held for _, held, _, _ in results):
            failed.append("(" + " OR ".join(f"{c}:{r.value}" for c, _, r, _ in results) + ")")
    if failed: return RuleDecision("CERT_BUNDLE_NOT_HELD", "denied", "missing " + " AND ".join(failed), ev)
    return RuleDecision("CERT_BUNDLE_HELD", "allowed", "every AND group held by this person for the whole interval", ev)
```

### 6.6 Held intervals and the projection decision

```python
def held_intervals(person, cert, window):
    pieces = []
    for h in index[(person, cert)] if h.status == "ACTIVE" and h.validity != "UNKNOWN":
        iv = [(h.start, h.end)]
        if h.revoked is not None: iv = subtract(iv, (h.revoked, INF))
        for a, b in h.windows: iv = subtract(iv, (a, b))
        pieces += iv
    return merge_touching(clip(pieces, window))

def bundle_intervals(person, bundle, window):
    group_sets = [merge_touching(⋃ held_intervals(person, c, window) for c in g) for g in bundle.groups]
    return reduce(intersect, group_sets, [window])                  # empty bundle → [window]

def decide_window(person, bundle, window):
    if bundle is None: raise NotPlaceable                            # UNKNOWN jobs are never projected
    if not bundle.groups: return WindowDecision("NO_REQUIREMENTS", "AFFIRMATIVELY_NONE", (window,), None, ())
    pieces = bundle_intervals(person, bundle, window)
    if pieces == (window,):  return WindowDecision("QUALIFIED_WHOLE_WINDOW", "CERT_BUNDLE_HELD", pieces, None, groups)
    missing = check_bundle(person, bundle, *window).reason            # reasons over the WHOLE window
    if pieces:               return WindowDecision("QUALIFIED_PART_WINDOW", "CERT_BUNDLE_PARTLY_HELD", pieces, missing, groups)
    return WindowDecision("NOT_QUALIFIED", "CERT_BUNDLE_NOT_HELD", (), missing, groups)
```

Projection rows: for every pool with `EligibilityProjected = 1`, every bundle demanded by a placeable slot of the pool's
team (blocked slots and `UNKNOWN` jobs excluded), every member → one `SnapshotQualification` row (window =
`[shift start, max(shift end, OT window end))`, first piece in `QualifiedFrom/ToUtc`, all pieces in
`QualifiedIntervalsJson` when more than one) and one `SnapshotQualificationReason` row per (group, option) with the
whole-window reason and, for `VALID`, the covering `HoldingId`.

### 6.7 `match_crew` (reference §8.6)

```python
def match_crew(slots, people, qualifies, *, preference=None, feasible=None, max_nodes):
    pool = sorted(set(people), key=str.encode)
    eligible = {s.slot_id: sorted((p for p in pool if qualifies(p, s).status == "allowed"),
                                  key=lambda p: ((preference(p) if preference else ()), p.encode())) for s in slots}
    candidates = tuple((s.slot_id, len(eligible[s.slot_id])) for s in slots)
    for s in slots:
        if not eligible[s.slot_id]: return MatchResult("INFEASIBLE", "SLOT_NO_ELIGIBLE_PERSON", f"{s.slot_id} ({s.role})", None, candidates, 0)
    if len({p for v in eligible.values() for p in v}) < len(slots):
        return MatchResult("INFEASIBLE", "CREW_CARDINALITY", f"{len(slots)} distinct people needed", None, candidates, 0)
    order = sorted(slots, key=lambda s: (len(eligible[s.slot_id]), s.slot_id.encode()))
    nodes = 0; chosen = {}; used = set()
    def dfs(i):
        nonlocal nodes
        if i == len(order):
            crew = tuple(chosen[s.slot_id] for s in slots)               # ORIGINAL slot order
            return feasible is None or feasible(crew)
        for p in eligible[order[i].slot_id]:
            if p in used: continue
            nodes += 1
            if nodes > max_nodes: raise SearchBound
            chosen[order[i].slot_id] = p; used.add(p)
            if dfs(i + 1): return True
            used.discard(p)
        return False
    try: found = dfs(0)
    except SearchBound: return MatchResult("UNKNOWN", "SEARCH_BOUND", f"more than {max_nodes} nodes; no crew asserted", None, candidates, nodes)
    if found: return MatchResult("MATCHED", "MATCHED", "every slot has a distinct qualified person", tuple(chosen[s.slot_id] for s in slots), candidates, nodes)
    return MatchResult("INFEASIBLE", "NO_DISTINCT_FEASIBLE_CREW", "no assignment of distinct people satisfies every slot", None, candidates, nodes)
```

A slot with `count = k` is expanded into k seats `"<slot>#1" … "<slot>#k"` with the same bundle before matching.

### 6.8 Scarcity inputs (C22)

```python
team_demand[team] = ⋃ codes of every bundle demanded by a placeable slot whose team == team (exact bytes)
usable_applicable(person, team, s, e) = |{c ∈ team_demand[team] : holds(person, c, s, e)[0]}|
rare_holders(members, bundle, window, rare_max) = H if 0 < |H| ≤ rare_max else None,
    where H = {m ∈ members : check_bundle(m, bundle, *window).status == "allowed"}
```

### 6.9 `qualification_sha` and matrix notes

```python
def qualification_sha(person_id, bundle_id, start, end, holding_ids, code):
    return sha256(canonical_bytes({"bundle": bundle_id, "code": code, "end": end, "holdings": list(holding_ids),
                                   "person": person_id, "start": start})).hexdigest()
# holding_ids = Eligibility.evidence(...): for each group in order, the covering holding id of the option that satisfied it

matrix_label_notes: for each FOCUS_CERT_ELIGIBILITY row: native = str(BEMS_ID) (bigint → decimal text);
    person = by_native.get(...); job = job_index.get((LINE_NUMBER, JOB_SOI bytes))
    unmatched → key ("ELIGIBILITY_MATRIX_UNMATCHED", labels); else decision = check_bundle at [cut minute, cut minute + 1)
    if labels say ELIGIBLE but decision denied/unknown (or the reverse) → key ("ELIGIBILITY_MATRIX_DISAGREES", labels, decision.code)
    one note per key: count + at most 5 examples "<native> <JOB_SOI>@<line> PCT=<PCT_CERTS_HELD>" (keys, never names)
```

### 6.10 Worked examples (assert exactly; reference §11)

- **A12.** Bundle (A) AND (B), crew 2, members a_only, b_only, abc → only abc qualifies; `CREW_UNQUALIFIED: 1 qualified of
  2 demanded`; `match_crew` with two seats of that bundle → `CREW_CARDINALITY`/`INFEASIBLE`; one seat → (abc).
- **A244.** Positive {A, B} + approved G1 {B, B2} → `(B OR B2) AND (A)`; a_b2 allowed via B2; the same person on a job
  without G1 denied `missing (B:NOT_HELD)`; an alternative row without `ApprovalRef` → ignored, note.
- **A13.** Expiry `2026/10/27` (slash, ISO and compact agree) → `valid_to` 2026-10-28T04:00Z; an interval ending exactly
  then is VALID; 22:00–01:00 local is `EXPIRES_DURING_INTERVAL`; the next morning `EXPIRED`; `2027/13/45` →
  `VALIDITY_UNKNOWN`; blank start → `VALIDITY_UNKNOWN`; `9999-12-31` with the sentinel policy → PERPETUAL, without it →
  `VALIDITY_UNKNOWN` (`UNREPRESENTABLE`).
- **A243.** Live map `{"*":"UTC"}`: the S2 shift of 2026-10-27 (18:30Z–03:00Z) is VALID for that expiry.
- **Revocation.** C revoked effective 2026-10-29T12:00Z (observed 10-25): 10-28 S1 VALID via C; 10-29 S1 `(B:NOT_HELD OR
  C:REVOKED)`; reinstated 10-29T18:00Z → `bundle_intervals` for 10-29 S2 starts at 18:00Z (`QUALIFIED_PART_WINDOW` if S2
  started earlier).
- **A14.** Rework NC with no rows → `UNKNOWN`, blocked; PSC6 affirmed → `AFFIRMATIVELY_NONE`, crew 1 still required; a
  matrix row `SUBSTITUTION = SUBST` grants nothing (`ELIGIBILITY_MATRIX_DISAGREES`).
- **A245.** Slots R_C ((A) AND (C)) and R_A ((A)); abc preferred → R_C = abc, R_A = a_b2; veto → R_A = a_only;
  `max_nodes = 2` with an always-false veto → `SEARCH_BOUND`, no people.
- **A41 inputs.** PROD-A demanded union {A, B, C}: `usable_applicable` = 3 for A1-07 (A, B, C valid), 1 for A1-01 (A only);
  an expired X never counts. B holders in a pool with ≤ 2 holders of a ready B bundle are `rare_holders`.

## 7. SQL Server objects (tables/views/procedures used, with docs/sql links)

| Object | Use | Docs |
| --- | --- | --- |
| `focus.SnapshotCertification`, `SnapshotJobRequirement`, `SnapshotRequirementBundle`, `SnapshotRequirementGroup`, `SnapshotRequirementOption` | certs-to-jobs (written by the projection) | `docs/sql/06_focus_snapshot_workforce.md` |
| `focus.SnapshotPersonHolding`, `SnapshotHoldingRevocation` | certs-to-people | same |
| `focus.SnapshotRoleDemand`, `SnapshotQualification`, `SnapshotQualificationReason` | eligible people per job | same |
| `focus.vCertsToJobs`, `vCertsToPeople`, `vEligiblePersonJobShift`, `vEligiblePersonJob`, `vRoleSlotCoverage` | read models for the app, SQL users and the `--compare-sql` parity check | `sql/programmability/07_workforce_eligibility.sql`, reference §9 |
| `WEB_APP.NEO_SOI_CERT_REQUIREMENTS`, `NEO_CERT_COURSE_MAP`, `FOCUS_MECHANIC_CERTS`, `FOCUS_CERT_ELIGIBILITY`; `focus_stage.RequirementCensus`, `RequirementAlternative`, `HoldingEvent` | captured by stage 06 | `docs/sql/01_source_web_app.md`, `docs/sql/02_landing_supplemental_feeds.md` |

Constraints that must hold for every row you write: `CK_SnapshotJobRequirement_State`, `CK_SnapshotRequirementGroup_*`,
`CK_SnapshotPersonHolding_Validity` / `_Origin`, `CK_SnapshotCertification_Holdable`, `CK_SnapshotRoleDemand_*`,
`CK_SnapshotQualification_Decision` / `_Window` / `_Pieces`, `CK_SnapshotQualificationReason_Reason`,
`FK_SnapshotQualification_Member` (a decision only for a real pool member).

## 8. Failure behavior and reason codes

| Code | Effect | When |
| --- | --- | --- |
| `REQUIREMENTS_UNKNOWN` | job BLOCKED (every purpose); decision unknown | no group, no affirmative census |
| `CERT_BUNDLE_HELD` / `CERT_BUNDLE_NOT_HELD` / `CERT_BUNDLE_PARTLY_HELD` / `AFFIRMATIVELY_NONE` | decisions | §6.5–§6.6 |
| per-certificate reasons (§4.2 `Reason`) | explanation | §6.5 |
| `SLOT_NO_ELIGIBLE_PERSON`, `CREW_CARDINALITY`, `SEARCH_BOUND`, `NO_DISTINCT_FEASIBLE_CREW` | matcher result (unknown for the bound) | §6.7 |
| `QA_BUNDLE_EMPTY`, `POLICY_VALUE_FORBIDDEN` | policy load refused | empty inspector bundle; `full_bundle_every_member` false, `group_by_critical_process` true, `virtual_cert_union` false |
| `MANDATORY_DATASET_FAILED` / `MANDATORY_DATASET_EMPTY` | run rejected (prompt 06) | `soi_cert_requirements` or `mechanic_certs` not captured |
| notes: `REQ_CERT_NOT_Y`, `ALTERNATIVE_UNAPPROVED`, `CENSUS_EVIDENCE_MISSING`, `CERT_CODE_TOO_LONG_TO_HOLD`, `HOLDING_PERSON_UNKNOWN`, `HOLDING_CERT_BLANK`, `HOLDING_START_*`, `HOLDING_EXPIRY_*`, `HOLDING_RANGE_INVALID`, `HOLDING_EVENT_UNKNOWN`, `ELIGIBILITY_MATRIX_DISAGREES`, `ELIGIBILITY_MATRIX_UNMATCHED` | `SnapshotWorkforceNote` (INFO, bounded, keys only) | row-level problems |
| `PROJECTION_READBACK_MISMATCH` | head not moved (prompt 06) | projection rows differ from the manifest |

A bad holding row never rejects the run: the holding becomes `UNKNOWN` (or is dropped with a note) and every decision that
needed it says why.

## 9. Tests to write (named, GIVEN/WHEN/THEN, mapped to acceptance cases)

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_a12_only_an_individual_superset_qualifies` | job (A)(B); a_only, b_only, abc WHEN checked THEN abc allowed; a_only `missing (B:NOT_HELD)`; b_only `missing (A:NOT_HELD)` | A12 |
| `test_a12_union_across_two_people_is_rejected` | two seats of (A)(B) over a_only, b_only, abc THEN `INFEASIBLE`; one seat → (abc) | A12, A34 |
| `test_a12_approved_alternatives_checked_separately` | (A) AND (B OR B2) THEN a_b2 allowed via B2, abc via B, a_only `(B:NOT_HELD OR B2:NOT_HELD)` | A12 |
| `test_a244_true_substitution_and_unapproved_rows` | positive {A, B} + approved {B, B2} THEN `(B OR B2) AND (A)`; a row without `ApprovalRef` ignored with a note | A244 |
| `test_a13_encodings_agree_and_expiry_inclusive` | slash/ISO/compact `2026-10-27` THEN valid_to 2026-10-28T04:00Z; end-equal VALID; across midnight `EXPIRES_DURING_INTERVAL`; next day `EXPIRED` | A13 |
| `test_a13_unknown_dates_never_unlimited` | blank, `27/12/2027`, `' 2027/12/31'`, `2027/13/45`, blank start THEN `VALIDITY_UNKNOWN`; sentinel by value in three forms THEN PERPETUAL; 9999-12-31 without sentinel policy THEN `UNREPRESENTABLE` | A13 |
| `test_a13_future_revoked_and_status` | valid-from 2026-11-02 THEN `NOT_YET_VALID` before; open revocation before end THEN `REVOKED`; revocation exactly at end passes; closed window touching start passes; `active` (lower case) THEN `STATUS_UNKNOWN` | A13 |
| `test_a243_cert_dates_site_local_under_utc_map` | dataset map `{"*":"UTC"}`, expiry 2026/10/27 WHEN S2 2026-10-27 is checked THEN VALID | A243 |
| `test_a14_unknown_requirements_blocked_never_cleared` | rework NC without rows (parent requires B) THEN `UNKNOWN`, BLOCKED `REQUIREMENTS_UNKNOWN`; affirmed job `AFFIRMATIVELY_NONE`, crew still required; census without evidence → `UNKNOWN` + note | A14 |
| `test_a14_matrix_labels_grant_nothing` | matrix `ELIGIBLE`/`SUBST` for an unqualified person THEN decision denied and one `ELIGIBILITY_MATRIX_DISAGREES` note with ≤ 5 examples, no names | A14 |
| `test_a11_no_borrowing_from_other_team_or_shift` | a qualified PROD-B person, PROD-A slot THEN not eligible; the PROD-A pool short THEN `CREW_UNQUALIFIED` (work waits), never the PROD-B person | A11 |
| `test_bundle_intervals_exact_against_brute_force` | random holdings, revocations and windows (property test, 2,000 cases) THEN `check_bundle(s, e)` allowed iff `[s, e)` ⊆ one piece of `bundle_intervals` | A13, D-20 |
| `test_whole_window_yes_reusable_others_recomputed` | qualified over the shift window THEN every sub-interval allowed; denied/part THEN exact recheck | D-20 |
| `test_a245_match_crew_most_constrained_first_and_bounded` | slots R_C/R_A THEN R_C = abc, R_A = a_b2; veto → a_only; `max_nodes = 2` + false veto → `SEARCH_BOUND` | A245 |
| `test_a34_count_seats_are_distinct_people` | slot count 3 with 2 eligible people THEN `CREW_CARDINALITY`; duplicate ids never returned | A34 |
| `test_a41_usable_applicable_counts_valid_demanded_codes_only` | demanded {A, B, C}; person A, B, C, expired X THEN 3; person A THEN 1; revoked C THEN not counted | A41 |
| `test_a41_rare_holders_over_shift_window` | pool where 2 members hold ready bundle (B) THEN `rare_holders` = those 2; 3 holders with `rare_holders_max = 2` THEN None | A41 |
| `test_qualification_sha_recomputed_by_validator` | a crew role's sha WHEN recomputed from raw holdings THEN equal; a forged holding id THEN mismatch (`CERT_EVIDENCE_FORGED` in V5) | A12, C05 |
| `test_a248_long_code_unholdable` | a required 25-character code THEN `CERT_CODE_TOO_LONG_TO_HOLD`, `IsHoldable = 0`, slots `CREW_UNQUALIFIED` | A248 |
| `test_a249_exact_code_bytes_python_and_sql` | requirement `'A '`, holding `'A'` THEN not held in Python and absent from `vEligiblePersonJobShift` (marker `sqlserver`) | A249 |
| `test_a64_virtual_holdings_union_forecast_only` | virtual MHE people THEN holdings exactly {MHE-OP} over the horizon, `SYNTHETIC_TEAM_UNION`; eligible in FORECAST, never in EXECUTABLE (`EligibleExecutable = 0`) | A64 |
| `test_a246_views_return_only_supersets_sqlserver` (marker `sqlserver`) | the A/B/C projection THEN `vEligiblePersonJobShift`/`vEligiblePersonJob` return only abc; `vRoleSlotCoverage` = `CREW_UNQUALIFIED`; pools with `EligibilityProjected = 0` absent | A246 |
| `test_projection_matches_authority_parity` (marker `sqlserver`) | fixture snapshot THEN `eligibility job --compare-sql` empty diff for every projected job/shift | A246, A100 |
| `test_census_code_mapping_and_review_queue` | `CensusState` values lower case; projections upper case via `census_code`; a filter on non-REQUIRED returns only UNKNOWN/AFFIRMATIVELY_NONE jobs (not every job) | C05 |
| `test_sql_eligibility_test_file_passes` (marker `sqlserver`) | `tools/verify_sql_server.sh` THEN all `07_eligibility_test.sql` PASS lines | A12, A14, A34, A37, A64 |

## 10. Lessons from the first build (what went wrong and what to do instead)

1. **The matcher was only called by tests**; production handled one role per phase → role slots are real; `match_crew`
   runs for any phase with more than one slot (and count seats).
2. **Live certificate dates used the UTC datetime map**; expiries ended 4–5 h early and S2 on the expiry day failed →
   certificate dates are site-local, always.
3. **The validator reported `EXPIRED` where the engine said `EXPIRES_DURING_INTERVAL`** → one ordered table everywhere.
4. **Lower-case census statuses vs upper-case filters** listed every job in the review queue → enum comparisons, one
   mapping function.
5. **Approval of alternatives was never checked** → rows without `ApprovalRef` are ignored and reported.
6. **The tested scarcity function was not the one used** → one `usable_applicable` over the team's demanded union.
7. **Whitespace-only cert codes and `''` `REQ_CERT` slipped through** → exact rules for both.
8. **Six declared policy keys were never read** → every key read; rule-fixed values refused when changed.
9. **The fixture never exercised a true substitution** → A244 fixture case.
10. **Matrix labels tempted reuse** → display-only notes, enforced by a test that changes labels and sees no decision move.

## 11. Acceptance gate (commands, expected results, evidence to save, STATUS.json update)

```bash
python -m pytest -q tests/unit/test_qualifications.py tests/unit/test_eligibility.py tests/unit/test_role_matching.py tests/unit/test_eligibility_properties.py
python -m pytest -q -m sqlserver tests/integration/test_eligibility_projection_sql.py tests/integration/test_eligibility_views_sql.py
SQLCMD="docker exec -i focus-mssql /opt/mssql-tools18/bin/sqlcmd" FOCUS_VERIFY_PASSWORD='…' tools/verify_sql_server.sh
python -m focus.cli eligibility explain --snapshot <id> --person DEMO-A1-08 --job 1305/ROOT5 --start 2026-10-29T10:00:00Z --end 2026-10-29T12:00:00Z
python -m focus.cli eligibility job --snapshot <id> --job 1305/ROOT5 --purpose EXECUTABLE --compare-sql
```

Expected: tests green; the verify script prints every `07_eligibility_test.sql` PASS line and `OK`; `explain` reports
`missing (B:NOT_HELD OR C:REVOKED)`; `--compare-sql` reports no difference; the fixture requirement map equals reference
§11.1 (and the fixture table of the first build: ROOT5 `(B OR C) AND (A)`, PSC6 `AFFIRMATIVELY_NONE`, TST6B `UNKNOWN`).
Save to `evidence/08/REPORT.md`: commands and outputs, the certs-to-jobs and certs-to-people samples (keys only), the
eligible-people table per fixture job and shift, results for A11–A14, A34, A41, A64, A243–A246, A248, A249, and what is
blocked live (OD-09 census producer, OD-10 feeds, open applicability and role-slot sources). Set stage 08 to
`fixture_verified` in `STATUS.json` only when all of that is true.

## 12. Do not

- Do not treat "no requirement rows" as cert-free, and do not let rework inherit or clear requirements.
- Do not pool certificates across people, accept a percentage, or let `ELIGIBLE`/`SUBST`/`PCT_CERTS_HELD` decide anything.
- Do not guess a date (no day-first, no trimming, no defaults); an unknown date is unknown.
- Do not use the dataset's UTC datetime map for certificate dates.
- Do not compute or "fix up" eligibility in SQL; views only join the projection.
- Do not relax a role, shrink a crew, duplicate a person or borrow a person when matching fails.
- Do not compare codes, SOIs or person keys with SQL `=` on text; cast to `varbinary` or join on ids.
- Do not put names in notes, gaps, logs or CLI output.

## 13. Hand-off to the next stage

Stage 09 reads `JobRequirement` per job (team and bundle for its crew-demand checks) and `bundle_with_count`. Stage 12
builds `Phase.role_demands` with `bundle_with_count(requirements[job], crew)` and `inspector_bundle(policy)`; this stage's
projection then writes `SnapshotRoleDemand` and the decisions. Stage 13 uses `Eligibility.check_bundle` (its
`qualifies` / `qualifies_within`), `usable_applicable`, `rare_holders` (its `crew_reserve`), `match_crew` for multi-slot
phases and `qualification_sha` for every `CrewRole`. Stages 15–17 call only those functions. Stage 18 re-derives holdings,
revocations, bundles and coverage from raw snapshot facts with the same rule text and recomputes `qualification_sha`;
stage 19's dispatch check uses `check_bundle` against the current run (`CERT_NOT_HELD`). Stages 26–27 read the S06 tables
and the views (job detail, Standards/IE, Staffing skill demand, My Day); stage 29 explains eligibility with
`Eligibility.explain`.
