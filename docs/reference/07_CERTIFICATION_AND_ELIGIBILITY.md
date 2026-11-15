# 07 — Certification and eligibility: certs-to-jobs, certs-to-people, eligible people per job

> **Status: normative.** This page settles which certifications every job needs (**certs-to-jobs**), which
> certifications every person holds and when (**certs-to-people**), who belongs to which team and pool, and therefore
> **which people are eligible for each job** in each shift. Prompts 07 (workforce, pools, team inference) and 08
> (certifications and eligibility) implement it; prompt 13 books crews on top of it; prompt 18's validator proves it
> independently; prompt 19 rechecks it at dispatch. Capture rules for the datasets are in
> [`09_DATA_SOURCES.md`](09_DATA_SOURCES.md) §4.8–§4.9; the SQL tables are generated from
> `schema/tables/06_focus_snapshot_workforce.yaml` (dictionary [`docs/sql/06_focus_snapshot_workforce.md`](../sql/06_focus_snapshot_workforce.md));
> the SQL procedure and views are `sql/programmability/07_workforce_eligibility.sql`, proved by
> `sql/tests/07_eligibility_test.sql`. Requirements C05, C06, C07, C14, C17, C22, C34, C35; acceptance cases A08–A14,
> A34, A37, A41, A64 and A241–A250 (§12).

## 0. One-screen model

```text
 WEB_APP.NEO_SOI_CERT_REQUIREMENTS ─┐                                   WEB_APP.FOCUS_MECHANIC_CERTS ─┐
 focus_stage.RequirementAlternative ├─► CERTS-TO-JOBS (per job)         focus_stage.HoldingEvent ─────┤
 focus_stage.RequirementCensus ─────┘   census REQUIRED | AFFIRMATIVELY_NONE | UNKNOWN (blocked)      ├─► CERTS-TO-PEOPLE
                                        bundle = AND of groups, OR inside a group                     │   status, validity
 FOCUS_FLOW_BUDGET.TOTAL_MECHANICS ──► role slots per phase: (team, role, count, bundle)              │   [from, to), revocations
 policy qa.inspector_*  ────────────► QA phases: (QA, INSPECTOR, 1, [["QA"]])                          ┘
                                                     │
 focus_stage.ShiftRoster (only way into a pool) ─┐   │      ┌── whole-interval coverage, per person, per cert (§8.1)
 WEB_APP.FOCUS_PERSON_TEAM_MAP (assignment) ─────┼─► POOLS (site, team, shift date, shift number, run)
 WEB_APP.FOCUS_ATTENDANCE_SHIFT (presence) ──────┤   members by purpose, N, cap = floor(85·N/100)
 focus_stage.AvailabilityException (leave) ──────┤   virtual MHE/PSC/TST support (forecast only)
 focus.TeamInference (SQL, labels only) ─────────┘                    │
                                                                       ▼
            ELIGIBLE PEOPLE PER JOB = members of the demand team's pool for that shift and purpose
                                      who INDIVIDUALLY hold the slot's full bundle over the WHOLE interval
            CREW = exactly `count` distinct eligible people per slot, booked by the duty ledger (prompt 13)
```

Three rules carry everything: **no borrowing** (a slot draws only from its own team's pool for that shift and day),
**no pooling of certificates** (every member holds the whole bundle personally), and **unknown stays unknown** (no
requirement rows, an unparseable date, an unknown status or a missing feed never becomes "allowed").

## 1. Ownership: one authority per concern (D-02)

| Concern | Single authority | Writes | Never |
| --- | --- | --- | --- |
| Team inference (C07) | `focus.usp_InferMechanicTeams` (SQL Server, inside the CAPTURING run) | `focus.TeamInference` | Live runs always use the procedure; `reference_inference` (Python) serves only the fixture store and is contract-tested against the procedure |
| People, assignments, roster, attendance, conflicts, org chart, pools, availability | `focus/data/workforce.py`, `focus/data/org.py`, `focus/data/pools.py`, `focus/simulation/pools.py` (virtual support) | snapshot sections `workforce`, `pools` → S06 workforce projections | SQL never decides membership |
| Requirements, holdings, revocations, cert catalog | `focus/data/qualifications.py` | snapshot section `qualifications` → S06 cert projections | — |
| Whole-interval coverage, bundles, held intervals, role matching | `focus/eligibility.py` | `focus.SnapshotQualification(Reason)` via the eligibility projection | SQL views never re-derive a decision |
| Crew choice and duty | `focus/engine/crew_selection.py`, `focus/engine/ledger.py` (prompt 13) | plans | re-implementing coverage |
| Independent proof | `focus/validation/*` (prompt 18, re-derived from raw snapshot facts) | validation receipts | trusting stored decisions |

Every module that needs a decision calls the authority; nothing re-implements a rule "for speed". The SQL projections
exist so that people, the dashboards and SQL users can **read** the authority's answers; they are never inputs to a
decision.

## 2. Source tables and the exact columns used

Types are the verified contracts (`schema/tables/01_source_web_app.yaml`, `02_landing_supplemental_feeds.yaml`).

### 2.1 Certs-to-jobs inputs

| Table | Column (type) | Used for | Rule |
| --- | --- | --- | --- |
| `WEB_APP.NEO_SOI_CERT_REQUIREMENTS` (no PK) | `LINE_NUMBER` int NOT NULL, `SOI_ID` varchar(30) NOT NULL | job key | exact (`LINE_NUMBER`, `SOI_ID`) bytes = a census job; no trim, no case fold, no prefix rule (D-07) |
| | `CERT_CODE` varchar(100) NOT NULL | required code | first appearance per job wins; duplicates counted, not repeated |
| | `REQ_CERT` char(1) NULL | keep/drop | exactly `'Y'` or NULL keeps; `'N'`, `'y'`, `''`, `' '` drop the row (note `REQ_CERT_NOT_Y`) |
| | `CRITICAL_PROCESS_NAME` varchar(200) NULL, `CERT_TYPE` varchar(20) NULL | explanation | never form OR groups; never change a rule |
| | `SNAPSHOT_TS` datetime NULL | freshness (48 h) | — |
| `focus_stage.RequirementAlternative` | `LineNumber` int, `SoiId` varchar(50), `GroupId` varchar(32), `CertCode` varchar(100), `ApprovalRef` nvarchar(256) NULL | approved OR groups | rows sharing `GroupId` for one job = one OR group; groups ordered by `GroupId` bytes; a row without `ApprovalRef` is ignored (`ALTERNATIVE_UNAPPROVED`) |
| `focus_stage.RequirementCensus` | `LineNumber`, `SoiId`, `Status` varchar(24), `Applicability` varchar(24) NULL, `EvidenceRef` nvarchar(256) NULL | affirmative no-cert receipt (OD-09) | only `Status` exactly `AFFIRMATIVELY_NONE` **with** non-empty `EvidenceRef` has an effect; without evidence → note `CENSUS_EVIDENCE_MISSING`, no effect |
| `WEB_APP.NEO_CERT_COURSE_MAP` | `CRITICAL_PROCESS_NAME`, `CERT_CODE` varchar(100), `CERT_TYPE`, `BAC_SPEC`, `BAC_VERB` | explanations | creates no requirement and no alternative |
| `WEB_APP.FOCUS_FLOW_BUDGET` | `JOB_NUMBER` varchar(30), `LINE_NUMBER` int, `TOTAL_MECHANICS` int NULL | crew count (OD-01) | simultaneous distinct people; NULL/≤ 0 → `FLOW_CREW_INVALID`; no row → `STANDARD_MISSING` (prompt 09) |
| `WEB_APP.FOCUS_MASTER_TASK_LIST` | `TEAM` varchar(30) NULL | demand team of WORK | NULL → job blocked `TEAM_UNKNOWN` (prompt 05) |

### 2.2 Certs-to-people inputs

| Table | Column (type) | Rule |
| --- | --- | --- |
| `WEB_APP.FOCUS_MECHANIC_CERTS` (no PK) | `BEMS_ID` varchar(10) NOT NULL | holder; must be a known person (§5.1) else note `HOLDING_PERSON_UNKNOWN`, row dropped |
| | `CERT_CODE` varchar(20) NULL | NULL, `''` or whitespace-only → `HOLDING_CERT_BLANK`, row dropped; otherwise exact bytes |
| | `STATUS` varchar(10) NULL | §4.2 |
| | `LAST_CERT_DATE` varchar(10) NULL, `CERT_EXP_DATE` varchar(10) NULL | **text**, parsed strictly (§4.3) |
| | `SNAPSHOT_TS` datetime NULL | freshness (48 h) |
| `focus_stage.HoldingEvent` | `HoldingEventKey`, `SourceRevision`, `BemsId` varchar(64), `CertCode` varchar(100), `EventKind` varchar(16), `EffectiveAtUtc`, `ObservedAtUtc`, `IsVoided`, `EvidenceRef` | latest visible revision per key (`ObservedAtUtc` ≤ cut), voided excluded; `REVOKED`/`REINSTATED` only (else `HOLDING_EVENT_UNKNOWN`); the only revocation source |
| `WEB_APP.FOCUS_CERT_ELIGIBILITY` | `TEAM`, `JOB_SOI`, `LINE_NUMBER`, `BEMS_ID` **bigint**, `SHIFT`, `ELIGIBLE`, `PCT_CERTS_HELD`, `CERTS_REQUIRED`, `CERTS_HELD`, `SUBSTITUTION` | **display/diagnostic only** (§8.9): never grants, denies, substitutes, ranks or sets membership |

### 2.3 People, teams and availability inputs

| Table | Column (type) | Rule |
| --- | --- | --- |
| `focus_stage.ShiftRoster` (SNAPSHOT feed, current batch) | `PersonKey` varchar(64), `Team` nvarchar(80) NULL, `Role` varchar(32) NULL, `Site` varchar(16) NULL, `ShiftNumber` tinyint, `EffectiveFromDate` date, `EffectiveToDate` date NULL, `Basis`, `EvidenceRef` | the **only** way into a pool; dates site-local, to-date exclusive; shift ∉ {1,2,3} → `ROSTER_SHIFT_UNDEFINED`; NULL team → `ROSTER_TEAM_MISSING`; site ≠ scope site → `ROSTER_SITE_MISMATCH` (row not admitted) |
| `WEB_APP.FOCUS_PERSON_TEAM_MAP` | `BEMS_ID` varchar(10), `ROLE` varchar(10), `TEAM` varchar(40) NULL, `SUPERINTENDENT` varchar(50) NULL, `IN_SCOPE` bit, `BASIS` varchar(30), `EFFECTIVE_FROM` datetime2(0), `EFFECTIVE_TO` datetime2(0) NULL | effective assignment `[FROM, TO)` converted with the dataset's declared zone; `IN_SCOPE` strict bit; NULL team → person-scope note `TEAM_UNKNOWN`, row not admitted; `SUPERINTENDENT` feeds the org chart (D-25) |
| `WEB_APP.FOCUS_ATTENDANCE_SHIFT` | `PRODUCTION_DAY` date, `SHIFT_NUMBER` tinyint, `BEMS_ID` varchar(10), `PRESENT` bit, `HOURS`, `SOURCE`, `LOAD_TIMESTAMP` datetime2(3) | visible when `LOAD_TIMESTAMP` ≤ cut; `PRESENT` strict bit (text `'0'` is `BAD_BOOLEAN`, never present) |
| `focus_stage.AvailabilityException` | `ExceptionKey`, `SourceRevision`, `PersonKey`, `ProductionDay`, `ShiftNumber`, `Kind`, `StartLocal`, `EndLocal`, `LocalTimeZone`, `IsVoided`, `ObservedAtUtc` | latest visible revision; `Kind` exactly `LEAVE` removes the person from that shift's pool; other kinds with both local times → locked OTHER duty (prompt 13); without both → `AVAILABILITY_EXCEPTION_UNUSABLE` |
| `focus_stage.OvertimeAuthorization` | `Team`, `ShiftNumber`, `FromDate`, `ToDate` (inclusive), `Minutes`, `Authority`, `EvidenceRef` | per team/shift; max of covering rows (never a sum); capped at `shift.maximum_ot_minutes` (`OT_MINUTES_CAPPED`); no row → no OT |
| `focus_stage.CarryIn` | `CarryInKey`, `PersonKey`, `Kind`, `StartUtc`, `EndUtc`, `LineNumber`, `Soi` | locked duty across the cut (prompt 13); unknown person → `CARRY_IN_PERSON_UNKNOWN` |
| `focus_stage.PeopleDirectory` | `PersonKey`, `DisplayName`, `Origin` | display names for scoped views only; never creates a person; never in logs or gaps |
| `focus_stage.ClockObservation` (EVENT feed) | `SourceEventKey`, `SourceRevision`, `PersonKey` varchar(64), `Team` nvarchar(80) NULL, `StartUtc`, `EndUtc`, `IsVoided`, `ObservedAtUtc` | team-inference evidence (§5.5) |
| `WEB_APP.FOCUS_MECH_TEAM_INFERRED` | `BEMS_ID` **bigint**, `INFERRED_TEAM` varchar(30), `SOURCE` varchar(15), `LABOR_RECORDS` int | legacy inference: evidence in the payload only, never decides |
| `WEB_APP.FOCUS_DEPT_TEAM_SKILL_REF` | `ACCTG_DEPT_CD` varchar(10) PK, `PRIMARY_TEAM` varchar(30) NULL | department → team fallback; `PRIMARY_TEAM` trimmed, blank = unmapped |
| `IE787.BERT_DAILY` (optional HR reference) | `BEMS_ID` **int**, `ACCTG_DEPT_CD` nvarchar(4), `EFFDT` date NULL, `EMPL_STAT_CD` nchar(1) | department of a person (§5.5 step 6); never proof of attendance |

### 2.4 Type and key mismatches (design around them; never "fix" by normalizing)

| Concept | Types seen | Rule |
| --- | --- | --- |
| Person key | varchar(10) (`FOCUS_MECHANIC_CERTS`, `FOCUS_PERSON_TEAM_MAP`, `FOCUS_ATTENDANCE_SHIFT`); **bigint** (`FOCUS_CERT_ELIGIBILITY`, `FOCUS_MECH_TEAM_INFERRED`); **int** (`IE787.BERT_DAILY`); varchar(64) (landing feeds, `focus.TeamInference`) | FOCUS stores person keys as text varchar(64). Numeric columns convert to decimal text without leading zeros (`CONVERT(varchar(64), n)`). A text key that equals a numeric key only after removing leading zeros is a mismatch: note `PERSON_KEY_NUMERIC_MISMATCH`, never forced. |
| Cert code | varchar(100) requirements/alternatives/course map vs **varchar(20)** holdings | Compared at full width, exact bytes. A required code longer than 20 characters can never be held: note `CERT_CODE_TOO_LONG_TO_HOLD` (`SnapshotCertification.IsHoldable = 0`); its slots are `CREW_UNQUALIFIED`, never cert-free. |
| Team | varchar(30) master/ref/legacy, varchar(40) person map, nvarchar(80) landing and FOCUS tables | Exact text; roster team must equal the demand team byte for byte. Only team inference trims surrounding spaces of clock teams and `PRIMARY_TEAM` (documented normalization of evidence labels). |
| SOI | varchar(30) master/requirements, varchar(50) landing, varchar(40) `SnapshotJob.Soi` | exact bytes |
| Department | varchar(10) ref vs nvarchar(4) HR | compared as exact UTF-16 bytes after `CONVERT(nvarchar(10), …)` |
| Shift | tinyint (attendance, roster), varchar(5) (matrix), nchar(1) (`BERT_DAILY.SHIFT_CD`) | 1, 2, 3 only; matrix and HR shift codes are never read for membership |
| Time | varchar(10) cert dates, `datetime` `SNAPSHOT_TS`, datetime2(0) effective dates, datetime2(3) `LOAD_TIMESTAMP`, datetime2(6) FOCUS | dates are site-local calendar dates (§4.4); naive datetimes use the dataset's declared zone (`SOURCE_TIMEZONE_POLICY_MISSING` without one) |
| Equality in SQL | `=` ignores trailing spaces under every collation and letter case under the default CI collation | every SQL predicate on native text compares `CAST(x AS varbinary(n))`; joins between FOCUS tables use hash ids |

## 3. Certs-to-jobs

### 3.1 Matching

Requirement rows, alternatives and census rows match a census job on exactly (`LINE_NUMBER`, SOI) bytes. A row for
an unknown job is ignored and counted in the dataset receipt (no gap). The same SOI on two lines is two jobs.

### 3.2 Bundle construction — exact order

For **every** census job (COMPLETE anchors included):

1. **Positive codes.** In source row order, keep rows with `REQ_CERT` exactly `'Y'` or NULL; append `CERT_CODE` if not
   already listed for the job (first appearance wins). Count kept rows (`PositiveRowsKept`, duplicates included) and
   dropped rows (`PositiveRowsDropped`, note `REQ_CERT_NOT_Y`).
2. **Approved alternatives.** Rows with a non-empty `ApprovalRef`, grouped by `GroupId`; inside a group, codes in row
   order with exact repeats removed. Rows without `ApprovalRef` → `ALTERNATIVE_UNAPPROVED` (ignored).
3. **Affirmative census.** True iff an admitted census row has `Status` exactly `AFFIRMATIVELY_NONE` and evidence.
4. **Groups** = approved groups in `GroupId` byte order, then each positive code **not contained in any approved group**
   as its own one-code group, in first-appearance order. Consequences:
   - an approved group that **contains** a positive code replaces that code's single group (true substitution: positive
     {A, B} + approved G1 {B, B2} → `(B OR B2) AND (A)`);
   - an approved group that contains **no** positive code adds a new AND group (positive {A} + G1 {B, C} →
     `(B OR C) AND (A)`, fixture ROOT5);
   - approved groups alone make a job REQUIRED.
5. **Census state.** ≥ 1 group → `REQUIRED`; else affirmative → `AFFIRMATIVELY_NONE` (empty bundle); else `UNKNOWN`.
   Positive rows and approved groups always win over the census.
6. **Construction guards.** An empty group (`EMPTY_GROUP`), a blank code or a duplicate alternative inside one group is
   rejected at construction; it cannot reach a bundle.

The bundle id is `BND-<sha256(canonical ordered groups)>`; identical bundles share one id. The canonical text is
`(c1 OR c2) AND (c3)`.

### 3.3 Census states and their effects

| State | Snapshot effect | Eligibility | Validator V5 |
| --- | --- | --- | --- |
| `REQUIRED` | none | each crew member must hold every AND group over the interval (§8.3) | `NOT_QUALIFIED` per member lacking it |
| `AFFIRMATIVELY_NONE` | none — **the crew is still required**; only the certificate check is waived | allowed `AFFIRMATIVELY_NONE` | crew size, pool and availability checks still apply |
| `UNKNOWN` | job **BLOCKED in every purpose**: `REQUIREMENTS_UNKNOWN: no positive requirement rows and no affirmative census (never cert-free)` | unknown `REQUIREMENTS_UNKNOWN` | `REQUIREMENTS_UNKNOWN` for any assignment |

The Python enum follows stage 02 (`required`, `affirmatively_none`, `unknown`); every projection, API and UI shows the
upper-case code from one mapping function. Comparisons always use the enum, never strings (the first build's review
queue compared lower-case values with upper-case constants and listed every job).

### 3.4 Rework, applicability, QA

- **Rework (NC/PU/CI)** jobs need their own exact rows, census receipt or approved groups. They never inherit a
  parent's or root's requirements and are never cleared because they are rework (A14).
- **Applicability** is the exact job key only. Every valid holding of a code satisfies that code on every job that
  requires it (`Applicability = ALL_JOBS_REQUIRING_CODE`) until an approved applicability source exists (DEC-38,
  §14). Metadata (`CRITICAL_PROCESS_NAME`, `CERT_TYPE`, course map, census `Applicability`) never restricts or extends it.
- **QA phases** (`IP_QA`, `FINAL_QA`, `OTHER_BUYOFF`) never use NEO rows: one INSPECTOR slot of 1 person from team
  `qa.inspector_team` holding bundle `qa.inspector_cert_groups` (`[["QA"]]`, census REQUIRED). An empty policy bundle is
  rejected at policy load (`QA_BUNDLE_EMPTY`). A WORK job whose team is the QA team uses its own NEO bundle with role
  MECHANIC (label only).

### 3.5 Role slots

`RoleDemand(team, role, count, bundle)` per crewed phase (prompt 12 builds them; `focus.SnapshotRoleDemand` projects
them): WORK → one MECHANIC slot, `count = TOTAL_MECHANICS` (simultaneous distinct people, OD-01), the job's bundle and
team; QA → one INSPECTOR slot as above; RELEASE → none. `count ≤ 0` is `CREW_DEMAND_UNAVAILABLE` — never clamped to 1.
The data model allows several slots per phase (different roles or bundles); every slot is filled by **distinct** people
and, when a phase has more than one slot, by the backtracking matcher of §8.6. Today no source defines extra slots
(open decision, §13), so every crewed phase has exactly one.

## 4. Certs-to-people

### 4.1 Which rows become holdings

Every `FOCUS_MECHANIC_CERTS` row of a known person with a non-blank code becomes exactly one holding with evidence
`mechanic_certs#<ordinal>` and id `HLD-<sha256(source run, ordinal)>`. Raw status and date texts are kept. No event
ever creates a holding.

### 4.2 Status mapping

`status_text = "" if STATUS is NULL else STATUS` (no trim). Exactly in `qualifications.active_statuses`
(`ACTIVE`, `CURRENT`, `VALID`) → `ACTIVE`; exactly in `qualifications.inactive_statuses` (`EXPIRED`, `REVOKED`,
`SUSPENDED`, `INACTIVE`) → that text; anything else (other letter case, NULL, blank, `PENDING`, …) → `UNKNOWN`. Only
`ACTIVE` can qualify; a static `REVOKED` status fails at every instant.

### 4.3 Strict date parsing (`parse_cert_date`) — order of checks

1. NULL → `BLANK`. 2. `strip(text) == ""` → `BLANK`. 3. text ≠ strip(text) (surrounding whitespace) → `MALFORMED`.
4. Forms in `qualifications.accepted_date_forms` order: `YYYY/MM/DD` (`SLASH`), `YYYY-MM-DD` (`ISO`), `YYYYMMDD`
   (`COMPACT`); the first regex that matches builds `date(y, m, d)`; an impossible date (e.g. `2027/13/45`) →
   `OUT_OF_RANGE`. 5. For the **expiry** only: if the parsed date equals the parsed `qualifications.perpetual_sentinel`
   (`9999/12/31` in any accepted form, compared **by value**) → `SENTINEL`. 6. Nothing matched → `MALFORMED`.

`LAST_CERT_DATE` never uses the sentinel (a 9999 start is a real date).

### 4.4 Validity interval

Certificate dates are **site-local calendar dates in `shift.timezone` (America/New_York)** — always, whatever the
datetime map of the dataset says (the first build used the live `{"*":"UTC"}` map and made every expiry end 4–5 h early,
so an S2 shift on the expiry day failed).

| Case | Validity | `ValidFromUtc` | `ValidToUtc` (exclusive) |
| --- | --- | --- | --- |
| start parsed, expiry parsed | `BOUNDED` | `start_of_local_day(start)` | `next_local_midnight(expiry)` (inclusive expiry) |
| start parsed, expiry `SENTINEL` | `PERPETUAL` | `start_of_local_day(start)` | none |
| start parsed, expiry = 9999-12-31 without sentinel policy | `UNKNOWN` (`UNREPRESENTABLE`) | — | — (no year-10000 arithmetic) |
| any start or expiry problem | `UNKNOWN` | — | — |
| from ≥ to | `UNKNOWN` (`RANGE_INVALID`) | — | — |

An unknown start can never prove validity at any instant. Notes: `HOLDING_START_<BLANK|MALFORMED|OUT_OF_RANGE>`,
`HOLDING_EXPIRY_<BLANK|MALFORMED|OUT_OF_RANGE|UNREPRESENTABLE>`, `HOLDING_RANGE_INVALID` (one per holding, keys only).

### 4.5 Revocations and reinstatements

Events (latest visible revision per `HoldingEventKey`, not voided, `ObservedAtUtc` ≤ cut) are applied per
(person, cert) in order of (`EffectiveAtUtc`, `EvidenceRef` bytes): `REVOKED` opens a window if none is open (a second
`REVOKED` changes nothing); `REINSTATED` with an open window closes it as `[revoked, reinstated)` when
reinstated > revoked, and removes it when reinstated ≤ revoked; `REINSTATED` without an open window is ignored. A
window applies to **every** holding row of that (person, cert). Effective time drives validity: a revocation observed
before the cut but effective later blocks only intervals that end after its effective instant.

## 5. People, teams, team inference and the org chart

### 5.1 The people universe

A person exists in a snapshot only if they appear in the roster, in any `FOCUS_PERSON_TEAM_MAP` row (in scope or
not), in the run's `focus.TeamInference`, in attendance (any day), or is one of the policy's virtual support people.
`PersonKey(native_id, namespace)` with namespace `BEMS` (live), `fixture-demo` (fixtures) or `virtual:<team>`;
`PersonId = PER-<sha256(namespace, native id)>`. The directory never creates a person; holdings and carry-in of unknown
people are dropped with a note.

### 5.2 Authority layers (strongest first)

| Layer | Source | Proves | Never proves |
| --- | --- | --- | --- |
| Effective assignment | `FOCUS_PERSON_TEAM_MAP` (`IN_SCOPE` = 1) | team and role from its exact instant | presence |
| Scheduled roster | `ShiftRoster` | membership of a team's shift pool | presence; a team without an assignment |
| Attendance, leave, other duty | attendance, exceptions, carry-in | presence or absence for a shift; blocked intervals | team membership |
| SQL inference | `focus.TeamInference` | a nominal home-team **label** | membership, capacity, presence, an assignment |
| Department fallback | HR department → `PRIMARY_TEAM` | a labeled nominal team when there is no team evidence | anything executable |

### 5.3 Admission conflicts (decided before any pool exists)

- **Assignments:** in-scope rows; spec = (from, to, team, role); exact repeats deduplicated; two overlapping specs that
  differ in team or role → `ASSIGNMENT_CONFLICT: overlapping <T1>/<R1> and <T2>/<R2>`.
- **Roster:** spec = (from, to, team, shift, role); exact repeats deduplicated; overlapping specs differing in team or
  shift → `ROSTER_CONFLICT`; a role difference never conflicts.
- **Agreement:** for every horizon day and roster spec covering it, an in-scope assignment active at that shift's
  **start instant** whose team differs from the roster team → `ROSTER_ASSIGNMENT_MISMATCH: roster <T> vs assignment
  <A> at <date> S<n>`.
- **Effect:** a conflicted person is in **no pool on any day** of the snapshot (no double headcount, no double booking,
  A10) and gets one `WORKFORCE_CONFLICT` gap (detail = sorted distinct problems). Their effective team label is
  `CONFLICTED` (not the assignment's team).
- **Feed health:** `person_team_map` with no in-scope row (empty, or only `IN_SCOPE = 0`) → `ASSIGNMENT_FEED_EMPTY`
  (`BLOCKS_EXECUTABLE`); the first build raised it only for zero rows and silently lost executable capacity.

### 5.4 Effective assignment and membership instant

An assignment is effective on `[EFFECTIVE_FROM, EFFECTIVE_TO)` converted with the dataset's declared zone. Membership
is decided at the **shift start instant**: an assignment effective at 06:00 local governs S1 starting then; one
effective at 06:01 does not (A09).

### 5.5 SQL team inference (`focus.usp_InferMechanicTeams`, algorithm `S07-plurality-v2`, C07)

Called by the source worker **inside the CAPTURING run**, after `clock_observations` is captured:
`EXEC focus.usp_InferMechanicTeams @SourceRunId, @CutoffLocalDate, @WindowDays = workforce.inference_window_days,
@AlgorithmVersion = 'S07-plurality-v2', @RowsWritten OUTPUT, @ResultSha OUTPUT`. Steps, exactly:

0. **Guards:** window days 1–366 (`51201`), algorithm version present (`51202`), cutoff local date present and within one
   day of the UTC cutoff date (`51207`); run exists (`51203`) and is `CAPTURING` (`51204`, read `WITH (UPDLOCK,
   HOLDLOCK)` so completion waits); scope applock `FOCUS_TEAM_INFERENCE:<scope>` (`51205`); then delete this run's
   rows (run isolation; recomputation is idempotent).
1. **Admitted evidence:** per `SourceEventKey` bytes, the latest revision **visible at the cut** (`ObservedAtUtc` ≤
   cutoff) ordered by `TRY_CONVERT(bigint, SourceRevision) DESC` (whole numbers outrank text; 10 beats 9), then
   revision bytes DESC; drop the event if that revision is voided; keep `StartUtc ∈ [cutoff − window, cutoff)`.
   `Team = NULLIF(LTRIM(RTRIM(Team)), '')`; NULL = team-less evidence. Two keys equal under the column collation but
   different in bytes → `51206 TEAM_INFERENCE_PERSON_KEY_AMBIGUOUS` (never merged).
2. **Count** per (person, team): `n = COUNT_BIG(*)` of team-bearing records. **The count decides.**
3. **Effort** per (person, team): running-max islands ordered by (start, end) — a record starts a new island iff no
   earlier record or `start > running max end` (touching intervals merge); effort = Σ island microseconds ÷ 60,000,000,
   computed once in `decimal(38,12)` and rounded half away from zero to 6 dp. Effort never decides.
4. **Rank** per person: `n DESC`, then team name **code point** ASC (BIN2). Runner-up = next in the same order.
5. **LABOR_PLURALITY** row for every person with team evidence: `EvidenceCount = n`, `TotalEvidenceCount = Σ n`,
   `TopShare = ROUND(n / Σ n, 8)`, `IsTie = (runner-up n = n)`, first/last evidence, legacy top row (by
   `LABOR_RECORDS DESC`, team bytes ASC) in the payload only.
6. **Department** of a person: `IE787.BERT_DAILY` rows with `EFFDT ≤ @CutoffLocalDate` (or NULL); the latest `EFFDT`
   wins (an undated row only when no dated row exists); several different (department, status) values at that rank →
   ambiguous → no department. **Mapped** = `EMPL_STAT_CD` exactly `'A'` and a non-blank trimmed `PRIMARY_TEAM` for the
   exact department. Outcomes for people **without team evidence**: team-less evidence + mapped → `DEPT_FALLBACK`;
   team-less evidence + not mapped → `UNKNOWN` (no team); no evidence + mapped → `DEPT_FALLBACK`; no evidence + not
   mapped → **no row** (no team is invented).
7. **Payload** = UTF-8 JSON (method, counts, runner-up, first/last, window, department, legacy, clock-feed coverage);
   `EvidenceSha = SHA-256(payload bytes)` computed in SQL. The first build stored UTF-16.
8. **Readback digest** and result set (§5.6). The procedure returns the run's rows as its only result set (callers need
   EXECUTE only — no SELECT grant on the table).

After `usp_CompleteSourceRun`, the rows are sealed with the run (generated trigger `51250`); recomputation of a
COMPLETE run is refused (`51204`). The app reads `focus.vTeamInferenceAtHead` (COMPLETE head run only).

### 5.6 Readback digest (`@ResultSha`)

One line per row ordered by `PersonKey` bytes: `PersonKey|InferredTeam|Basis|EvidenceCount|TotalEvidenceCount|
TeamlessEvidenceCount|EffortMinutes|TopShare|IsTie|RunnerUpTeam|RunnerUpCount|AlgorithmVersion` (NULL → empty
string; `EffortMinutes` with 6 decimals, `TopShare` with 8, `IsTie` `0`/`1`), lines joined by LF (no trailing LF),
encoded UTF-8, SHA-256 lowercase hex. The source worker stores the result set as dataset `team_inference` and
recomputes this digest from the rows it received; a difference fails the capture (`DATASET_HASH_MISMATCH`).

### 5.7 Team authority labels (review queue only)

Per non-synthetic person: inference basis/team/tie of the same run; **stale** when the clock feed coverage
(`EvidenceCoveredThroughUtc`) is missing or more than `workforce.inference_stale_after_days` (7, strictly) before the
cut; effective team = the first in-scope assignment active at the cut (`EFFECTIVE_ASSIGNMENT`), else the non-stale
inferred team (`INFERRED_NOMINAL`), else none; conflicted → `CONFLICTED`. Review reasons: `TIE`, `STALE`,
`NO_EFFECTIVE_TEAM`, `CONFLICTED`, `ASSIGNMENT_DISAGREES_WITH_INFERENCE`. Labels never change a pool.

### 5.8 Org chart (D-25)

For each team, split time at every start/end of its members' in-scope assignments; per interval the superintendent
named by the most members wins (ties → first by name, status `MIXED_SUPERINTENDENT` with counts); none named →
`NO_SUPERINTENDENT` (rolls up as `UNASSIGNED`). Team-shift performance rows are attributed to the superintendent at the
shift start, fixed at first write (prompt 22). The planner never reads the org chart.

## 6. Pools and availability

### 6.1 Which pools exist

`PoolKey(site, team, shift start date, shift number, source run)` → `POOL-<sha256>`. A pool exists for every rostered
team and every configured virtual support team, for every shift built by the calendar authority (prompt 10
`build_shift`) that **ends after the cut** (shift end or OT window end), from the shift open at the cut through the
latest admitted calendar date. No admitted calendar on any line → `HORIZON_UNKNOWN` and no pools. Past shifts are
not projected (the first build reported N and caps for past days).

### 6.2 Membership and availability, in this exact order (per person, date d, shift n, start instant t)

| # | Condition | Result |
| ---: | --- | --- |
| 1 | person conflicted (§5.3) | no membership |
| 2 | no admitted roster span covers d with shift n | no membership — **a roster row is the only way in** |
| 3 | `LEAVE` exception for (person, d, n) | excluded `LEAVE` (no availability, not counted) |
| 4 | attendance row (d, n, person) with `PRESENT = 0` | excluded `ABSENT` |
| 5 | in-scope assignment active at t | `ASSIGNED` (team agreement already verified) |
| 6 | else inference team = roster team (exact bytes) and not stale | `INFERRED` |
| 7 | else | `ROSTER_ONLY` |

Availability basis: `INFERRED`/`ROSTER_ONLY` → `INFERRED_NOMINAL` (presence not admitted); `ASSIGNED` with
`PRESENT = 1` for (d, n) → `ATTENDANCE_CONFIRMED` (admitted presence); `ASSIGNED` otherwise → `SCHEDULED_ROSTER`.
Inference therefore never changes membership or basis — `INFERRED` and `ROSTER_ONLY` differ only as a review label.

### 6.3 Purposes

- **EXECUTABLE member** iff basis ∈ `workforce.executable_availability_bases` (`ATTENDANCE_CONFIRMED`,
  `SCHEDULED_ROSTER`), the person is not synthetic, and (d is after the production day **or** the attendance feed has at
  least one row for d). An empty day of attendance on or before the production day (normally the production day; also
  the previous day when its S3 is still open at the cut) makes nobody executable that day (`ATTENDANCE_FEED_EMPTY`,
  `BLOCKS_EXECUTABLE`, detail names the day); assigned people of that day are counted in `UnknownAvailabilityCount`,
  never in N.
- **FORECAST member** iff basis ∈ `workforce.forecast_availability_bases` (adds `INFERRED_NOMINAL`, `SYNTHETIC`).
- The production day is the cut's site-local date. Live attendance and assignment feeds are empty today (OD-10): live
  executable crews are unready, honestly.

### 6.4 Availability windows and overtime

Per member: regular windows = the shift's open regular windows; `regular_cap` = the shift's DST-correct regular cap;
`ot_cap` = min(`shift.maximum_ot_minutes`, max of the authorizations covering (team, n, d)) when the shift has an OT
window, else 0; `ot_intervals = [(ot_window.start, ot_window.start + ot_cap)]`. Synthetic people get `ot_cap = 0`. The
availability id is `AVL-<sha256(pool, person)>`; a plan's `CrewRole.availability_id` must equal it (V5
`CANDIDATE_ONLY_ROSTER`). A person is in at most one pool per shift (enforced by `UX_SnapshotPoolMember_OnePoolPerShift`).

### 6.5 N and the activation cap (C17)

`N(purpose)` = the number of **distinct admitted members** of the pool for that purpose (duplicates, excluded people,
unknown availability and candidate lists never count; FORECAST N of a virtual pool counts its 10 synthetic members).
`cap(purpose) = (activation.fraction_numerator × N) // activation.fraction_denominator` = floor(85·N/100), **no
minimum-one** (`activation.minimum_one_exception` must be false; true is refused at policy load), **no second 15%
derate** of minutes.

| N | 0 | 1 | 2 | 3 | 4 | 7 | 8 | 10 | 20 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| cap | 0 | 0 | 1 | 2 | 3 | 5 | 6 | 8 | 17 |

What the cap limits: the number of **distinct people with any counted duty** (`activation.counted_duty_kinds`, locked
carry-in of a counted kind included) **in that pool's shift** — not simultaneous presence. Reusing an already-active
person adds no head. A crew of k needs `cap ≥ k`, so a demand of 3 needs a pool of at least 4 (pool 3 → cap 2 is
intentionally insufficient). The ledger (prompt 13) enforces it on every mutation; V8 recomputes N and never reads the
stored cap; `CK_SnapshotPool_Caps` makes SQL reject any other stored value.

## 7. Virtual support pools — MHE, PSC, TST (C35)

- Teams = `support.virtual_teams` (`MHE`, `PSC`, `TST`); exactly `support.virtual_people_per_team_shift` (10) people
  per team and shift number: native `VIRTUAL-<team>-S<n>-<ii>` (ii = 01…10), namespace `virtual:<team>`, origin
  `SYNTHETIC_VIRTUAL`, synthetic, purpose scope `FORECAST_ONLY`; the same 10 identities serve every day of that shift.
- Holdings (`support.virtual_cert_union` = true): the union of all codes of `REQUIRED` bundles of census jobs whose team
  equals the virtual team (exact bytes), whatever the job status; `AFFIRMATIVELY_NONE` and `UNKNOWN` jobs add nothing
  (fixture: MHE {MHE-OP}, TST {TST-1}, PSC {}). Each holding: `ACTIVE`, `BOUNDED` from `start_of_local_day(first horizon
  day)` to `next_local_midnight(last horizon day)`, applicability `SYNTHETIC_TEAM_UNION`, raw status `SYNTHETIC`.
- Pools: no real pool with that key → a synthetic pool (executable N 0, cap 0; forecast N 10, cap 8; basis
  `SYNTHETIC_VIRTUAL_SUPPORT`); a real pool exists → forecast members ∪ the 10, executable members unchanged, basis
  `…+SYNTHETIC_VIRTUAL_SUPPORT`. Availability basis `SYNTHETIC`, OT 0.
- A job of a virtual team with no real executable member in any of that team's pools → executable-only
  `SUPPORT_RESOURCE_UNAVAILABLE` and conditional label `VIRTUAL_SUPPORT_POOL`; it stays in the inventory (never dropped).
- **Synthetic is decided by evidence, never by a payload flag:** `is_synthetic(person)` = origin `SYNTHETIC_VIRTUAL`
  **or** synthetic flag **or** namespace starting `virtual:` **or** purpose scope `FORECAST_ONLY` (the validator also
  treats an unknown person as synthetic). A spoofed `mock_data=false` changes nothing (A64). Every layer excludes them
  from EXECUTABLE: engine pool view, ledger, V5 `SYNTHETIC_IN_EXECUTABLE`, dispatch `SYNTHETIC_RESOURCE`, and SQL
  (`CK_SnapshotPoolMember_Basis`).

## 8. Eligibility

All instants are integer UTC minutes (stage 02). Source instants convert conservatively: a validity start or
reinstatement rounds **up** to the minute, a validity end or revocation start rounds **down** (never a longer valid
window than the source gives). Date-derived boundaries are exact minutes already.

### 8.1 Per-certificate coverage of an interval `[s, e)` — checks in this exact order (`covers(h, s, e)`)

| # | Check | Reason |
| ---: | --- | --- |
| 1 | status ≠ `ACTIVE` | `STATUS_<status>` (`STATUS_EXPIRED`, `STATUS_REVOKED`, `STATUS_SUSPENDED`, `STATUS_INACTIVE`, `STATUS_UNKNOWN`) |
| 2 | validity `UNKNOWN` | `VALIDITY_UNKNOWN` |
| 3 | `valid_from > s` | `NOT_YET_VALID` |
| 4 | `valid_to < e` (BOUNDED) | `EXPIRED` if `valid_to ≤ s`, else `EXPIRES_DURING_INTERVAL` |
| 5 | open revocation with `revoked < e` | `REVOKED` (a revocation exactly at `e` passes) |
| 6 | a closed window `[a, b)` with `a < e and s < b` | `REVOKED` (touching at `b = s` passes) |
| 7 | otherwise | `VALID` |

Boundaries: `valid_from = s` passes; `valid_to = e` passes (an expiry date 2026-10-27 covers work until
2026-10-28T00:00 local exactly). The validator, dispatch and the projection use this same ordered table — the first
build's validator reported `EXPIRED` for both expiry cases.

### 8.2 `holds(person, cert, s, e)`

No holding row → `NOT_HELD`. Any row `VALID` → held (`VALID`, with that row's `HoldingId`; several → the smallest id).
Otherwise not held with the **code-point-smallest** reason across the person's rows for that cert.

### 8.3 The bundle — individual superset over the whole interval (C05, C34)

For each AND group in order, try its OR options in order; the first held option satisfies the group. A failed group
renders `(c1:R1 OR c2:R2)`. Any failed group → denied `CERT_BUNDLE_NOT_HELD`, reason `missing (…) AND (…)`; all held →
allowed `CERT_BUNDLE_HELD`. Empty bundle of an `AFFIRMATIVELY_NONE` job → allowed `AFFIRMATIVELY_NONE`; `UNKNOWN`
census → unknown `REQUIREMENTS_UNKNOWN`. The interval is `[first segment start, last segment end)` of the whole booking.
**Certificates are never combined across people**: an A-only and a B-only person together never satisfy (A) AND (B).

### 8.4 Held intervals (for part-window answers)

`held_intervals(person, cert)` = ⋃ over the person's rows with status `ACTIVE` and known validity of
`[valid_from, valid_to or ∞)` minus every revocation window; a group's set = ⋃ of its options; the bundle's set = ∩ of
its groups; clipped to the window and merged where touching. Property (pinned by tests): `check_bundle(s, e)` is
allowed **iff** `[s, e)` lies inside one maximal piece. Validity is interval-monotone: allowed over `[a, b)` ⇒ allowed
over every sub-interval.

### 8.5 Eligible person for job J (phase φ, slot k) in shift σ for purpose P — all of:

1. J is placeable for P: admitted (not blocked, quarantined or excluded; never `REQUIREMENTS_UNKNOWN`); EXECUTABLE also
   needs J executable-eligible (no executable-only reason such as `SUPPORT_RESOURCE_UNAVAILABLE`).
2. The person is a P-member of **the** pool `(slot team, σ.date, σ.number)` — no other pool is ever considered; EXECUTABLE
   also excludes synthetic people.
3. The person individually holds slot k's full bundle over the proposed interval (§8.3).
4. The person has an admitted window in σ and the duty ledger can book them (overlap, travel, budgets, cap) — prompt 13.

The projection `focus.SnapshotQualification` stores 1–3 for every member of every pool whose shift starts before
cut + `qualifications.projection_horizon_days`, for every bundle demanded by a placeable slot of that pool's team,
over the window `[shift start, max(shift end, OT window end))`; 4 is never projected.

### 8.6 Crews and role matching (C14)

A slot demanding N people gets exactly N **distinct** eligible people or none; never a clamp, a loan, an anonymous
filler or a duplicate id. A phase with several slots is filled by `match_crew` (most-constrained-first backtracking):

1. People sorted and deduplicated; per slot the eligible list sorted by `(preference(person), person id)`.
2. A slot with no candidate → `SLOT_NO_ELIGIBLE_PERSON: <slot> (<role>)`; fewer distinct candidates than seats in
   total → `CREW_CARDINALITY: <n> distinct people needed`.
3. Slot order: fewest candidates first, then slot id; depth-first search skipping used people; each person tried is one
   node; more than `crew.match_max_nodes` (20,000) nodes → `SEARCH_BOUND` (unknown, **never a relaxed role**).
4. At full depth an optional feasibility veto (activation room, duty) must accept the crew.
5. Found → `MATCHED`, people returned in the **original slot order**; exhausted → `NO_DISTINCT_FEASIBLE_CREW`.

With one slot, prompt 13's `choose_crew` (combinations in preference order, bounded by
`crew.search_bound_combinations`) is the production path; with several slots it calls `match_crew`. Preference among
eligible people (prompt 13): incumbent defense and economic opportunity act **above** the person key (exact-crew
attempt; economic dispatch order of jobs), then (rare-bundle reserve, fewer usable applicable certs, aircraft affinity,
booked duty, stable id). `usable_applicable(person, team, s, e)` counts only codes of the team's demanded union that
the person holds validly over `[s, e)` — expired, revoked or irrelevant certificates never create scarcity (C22).

### 8.7 Qualification evidence on a crew role

`CrewRole.qualification_sha = sha256(canonical_bytes({"bundle": BND-id, "code": decision code, "end": e, "holdings":
[HoldingId of the covering row of the option that satisfied each group, in group order], "person": PER-id,
"start": s}))`. The validator recomputes it from raw holdings with §8.1–§8.3 and reports `CERT_EVIDENCE_FORGED` on any
difference; `focus.SnapshotQualificationReason.HoldingId` exposes the same covering rows.

### 8.8 Caching and exactness

Decisions are cached by (snapshot id, policy SHA, person, bundle id, start, end); the snapshot id already pins the run,
holdings, revocations, requirements, roster and assignments. The engine may reuse a **whole-window yes** for any
sub-interval (monotone); every other answer is rechecked exactly. A shortcut that is not exact is a defect.

### 8.9 The eligibility matrix (`FOCUS_CERT_ELIGIBILITY`) is display only

It may be compared with FOCUS's decision for the cut minute and profiled in bounded notes (`ELIGIBILITY_MATRIX_DISAGREES`,
`ELIGIBILITY_MATRIX_UNMATCHED`: one note per label key, a count and at most five examples of keys — never names). It
never grants (`ELIGIBLE`), never substitutes (`SUBSTITUTION`/`SUBST`), never ranks (`PCT_CERTS_HELD`, `CERTS_*`) and
never sets team or shift membership.

## 9. SQL Server: tables, views and example queries

### 9.1 Tables (`schema/tables/06_focus_snapshot_workforce.yaml`)

| Table | Grain | Holds |
| --- | --- | --- |
| `focus.TeamInference` | (run, person key) | SQL inference (sealed with the run) |
| `focus.SnapshotPerson` | (snapshot, person) | people universe, origin, synthetic flags |
| `focus.SnapshotTeamAuthority` | (snapshot, person) | inference/effective-team labels, review reason |
| `focus.SnapshotPersonAssignment` / `SnapshotRosterSpan` / `SnapshotAttendanceMark` | per person | admitted assignment, roster and attendance facts |
| `focus.SnapshotWorkforceConflict` | (snapshot, person, seq) | admission conflicts |
| `focus.SnapshotOrgChartEntry` | (snapshot, team, interval) | D-25 org chart |
| `focus.SnapshotPool` | (snapshot, pool) | N and caps per purpose (`CK_SnapshotPool_Caps`) |
| `focus.SnapshotPoolMember` / `SnapshotPoolExclusion` | (snapshot, pool, person) | availability and exclusions |
| `focus.SnapshotCertification` | (snapshot, cert) | catalog, holdable flag |
| `focus.SnapshotJobRequirement` | (snapshot, job) | **certs-to-jobs** header, census state |
| `focus.SnapshotRequirementBundle` / `Group` / `Option` | bundle → AND groups → OR options | the requirement logic |
| `focus.SnapshotRoleDemand` | (snapshot, phase, slot) | role, count, demand team, bundle |
| `focus.SnapshotPersonHolding` / `SnapshotHoldingRevocation` | holding / window | **certs-to-people** |
| `focus.SnapshotQualification` / `SnapshotQualificationReason` | (snapshot, pool, bundle, person[, group, option]) | **eligible people per job** decisions and reasons |
| `focus.SnapshotWorkforceNote` | (snapshot, seq) | bounded acquisition notes |

Constraints that encode rules: `CK_SnapshotPool_Caps` (floor 85%), `UX_SnapshotPoolMember_OnePoolPerShift`,
`CK_SnapshotPoolMember_Basis` (synthetic never executable), `CK_SnapshotJobRequirement_State` (UNKNOWN never has a
bundle), `CK_SnapshotPersonHolding_Validity` (unknown dates never bounded), `CK_SnapshotQualification_Decision` (whole
window means the whole window), `CK_SnapshotQualificationReason_Reason` (VALID cites its holding),
`CK_TeamInference_*` (basis/evidence coherence).

### 9.2 Views (`sql/programmability/07_workforce_eligibility.sql`)

| View | One row per | Purpose |
| --- | --- | --- |
| `focus.vCertsToJobs` | (job, AND group, OR option); jobs without groups once | what each job requires and why |
| `focus.vCertsToPeople` | holding | what each person holds, parsed |
| `focus.vEligiblePersonJobShift` | (job phase slot, projected shift, qualified person) | eligible people per job per shift, with purpose flags |
| `focus.vEligiblePersonJob` | (job phase slot, person) | eligible people per job over the projected shifts |
| `focus.vRoleSlotCoverage` | (job phase slot, projected pool) | qualified vs demanded, cap vs crew: `CREW_UNQUALIFIED`, `ACTIVATION_CAP_BELOW_CREW`, `JOB_NOT_EXECUTABLE`, `QUALIFIED_AND_CAP_OK` (necessary conditions only) |
| `focus.vTeamInferenceAtHead` | (scope, person) | the head run's inference |

### 9.3 Example queries (read models only; never inputs to a decision)

```sql
-- the admitted head snapshot of a scope
DECLARE @scope nvarchar(128) = N'SITE=DEMO;PROGRAM=787';
DECLARE @snp varchar(80) = (SELECT s.SnapshotId FROM focus.vSourceHead AS h
                            JOIN focus.Snapshot AS s ON s.SourceRunId = h.SourceRunId AND s.Namespace <> 'SCENARIO'
                            WHERE h.ScopeKey = @scope);

-- 1. certs-to-jobs: what does job 1305/ROOT5 require?
SELECT CensusState, RequirementText, GroupOrdinal, GroupOrigin, OptionOrdinal, CertCode, IsHoldable, ApprovalRef
FROM focus.vCertsToJobs
WHERE SnapshotId = @snp AND LineNumber = 1305 AND CAST(Soi AS varbinary(40)) = CAST('ROOT5' AS varbinary(40))
ORDER BY GroupOrdinal, OptionOrdinal;

-- 2. certs-to-people: one person's certificates
SELECT CertCode, Status, Validity, ValidFromUtc, ValidToUtc, RevokedAtUtc, RevocationWindows, ExpiryProblem
FROM focus.vCertsToPeople
WHERE SnapshotId = @snp AND CAST(BemsId AS varbinary(64)) = CAST('DEMO-A1-08' AS varbinary(64))
ORDER BY CertCode;

-- 3. eligible people per job per shift (executable)
SELECT ShiftDate, ShiftNumber, BemsId, AvailabilityBasis, Decision, QualifiedFromUtc, QualifiedToUtc
FROM focus.vEligiblePersonJobShift
WHERE SnapshotId = @snp AND LineNumber = 1305 AND CAST(Soi AS varbinary(40)) = CAST('ROOT5' AS varbinary(40))
  AND EligibleExecutable = 1
ORDER BY ShiftDate, ShiftNumber, BemsId;

-- 4. the jobs one person is eligible for
SELECT LineNumber, Soi, PhaseKind, RoleCode, CrewCount, QualifiedShifts, ExecutableShifts
FROM focus.vEligiblePersonJob
WHERE SnapshotId = @snp AND CAST(BemsId AS varbinary(64)) = CAST('DEMO-A1-07' AS varbinary(64));

-- 5. skill gaps: slots whose pool cannot field the crew (work waits; nobody is borrowed)
SELECT LineNumber, Soi, PhaseKind, DemandTeam, ShiftDate, ShiftNumber, CrewCount,
       QualifiedExecutableWhole, CapExecutable, ExecutableShortfall, ExecutableCheck
FROM focus.vRoleSlotCoverage
WHERE SnapshotId = @snp AND ExecutableCheck <> 'QUALIFIED_AND_CAP_OK'
ORDER BY ShiftDate, ShiftNumber, LineNumber;

-- 6. why is a person not qualified for a slot's bundle in a pool?
SELECT q.Decision, q.MissingDetail, g.GroupOrdinal, c.CertCode, r.Reason
FROM focus.SnapshotQualification AS q
JOIN focus.SnapshotQualificationReason AS r
  ON r.SnapshotId = q.SnapshotId AND r.PoolId = q.PoolId AND r.BundleId = q.BundleId AND r.PersonId = q.PersonId
JOIN focus.SnapshotRequirementGroup AS g ON g.SnapshotId = r.SnapshotId AND g.BundleId = r.BundleId AND g.GroupOrdinal = r.GroupOrdinal
JOIN focus.SnapshotRequirementOption AS o
  ON o.SnapshotId = r.SnapshotId AND o.BundleId = r.BundleId AND o.GroupOrdinal = r.GroupOrdinal AND o.OptionOrdinal = r.OptionOrdinal
JOIN focus.SnapshotCertification AS c ON c.SnapshotId = o.SnapshotId AND c.CertId = o.CertId
WHERE q.SnapshotId = @snp AND q.PoolId = @pool AND q.BundleId = @bundle AND q.PersonId = @person
ORDER BY g.GroupOrdinal, r.OptionOrdinal;

-- 7. pools, denominators and caps for a day
SELECT Team, ShiftNumber, NExecutable, CapExecutable, NForecast, CapForecast, ExcludedCount, Basis
FROM focus.SnapshotPool WHERE SnapshotId = @snp AND ShiftDate = '2026-10-26' ORDER BY Team, ShiftNumber;

-- 8. inference ties to review
SELECT PersonKey, InferredTeam, RunnerUpTeam, EvidenceCount, RunnerUpCount, TopShare
FROM focus.vTeamInferenceAtHead WHERE ScopeKey = @scope AND IsTie = 1 ORDER BY PersonKey;
```

## 10. Reason codes

| Code | Kind / effect | Where |
| --- | --- | --- |
| `REQUIREMENTS_UNKNOWN` | job blocked (every purpose); decision unknown; V5 | §3.3 |
| `AFFIRMATIVELY_NONE`, `CERT_BUNDLE_HELD`, `CERT_BUNDLE_NOT_HELD`, `CERT_BUNDLE_PARTLY_HELD` | decision codes | §8.3, §8.4 |
| `NOT_HELD`, `STATUS_*`, `VALIDITY_UNKNOWN`, `NOT_YET_VALID`, `EXPIRES_DURING_INTERVAL`, `EXPIRED`, `REVOKED`, `VALID` | per-certificate reasons | §8.1 |
| `CREW_DEMAND_UNAVAILABLE`, `TEAM_UNKNOWN`, `FLOW_CREW_INVALID`, `STANDARD_MISSING` | slot not staffable | §3.5 |
| `CREW_UNQUALIFIED`, `CREW_UNAVAILABLE`, `CREW_SIZE_MISMATCH`, `CREW_DUPLICATE_PERSON`, `NOT_POOL_MEMBER`, `NOT_QUALIFIED`, `ACTIVATION_CAP`, `CREW_SEARCH_BOUND`, `NO_FEASIBLE_CREW` | crew choice (prompt 13) | §8.6 |
| `SLOT_NO_ELIGIBLE_PERSON`, `CREW_CARDINALITY`, `SEARCH_BOUND`, `NO_DISTINCT_FEASIBLE_CREW`, `MATCHED` | role matcher | §8.6 |
| `ROLE_DEMAND_MISSING`, `ROLE_MISMATCH`, `POOL_MISSING`, `POOL_KEY_MISMATCH`, `SYNTHETIC_IN_EXECUTABLE`, `NO_AVAILABILITY`, `CANDIDATE_ONLY_ROSTER`, `CERT_EVIDENCE_FORGED` | validator V5 (prompt 18) | §8.5–§8.7 |
| `CREW_SIZE_CHANGED`, `SYNTHETIC_RESOURCE`, `ATTENDANCE_WITHDRAWN`, `CERT_NOT_HELD`, `DUTY_CONFLICT` | dispatch recheck (prompt 19) | §8 |
| `ASSIGNMENT_CONFLICT`, `ROSTER_CONFLICT`, `ROSTER_ASSIGNMENT_MISMATCH` → gap `WORKFORCE_CONFLICT` | person in no pool | §5.3 |
| `ASSIGNMENT_FEED_EMPTY`, `ATTENDANCE_FEED_EMPTY` | gaps, `BLOCKS_EXECUTABLE` | §5.3, §6.3 |
| `HORIZON_UNKNOWN` | gap, `BLOCKS_ALL_PLANS`; no pools | §6.1 |
| `ROSTER_SHIFT_UNDEFINED` | gap, `BLOCKS_EXECUTABLE`; row not admitted | §2.3 |
| `SUPPORT_RESOURCE_UNAVAILABLE` (+ label `VIRTUAL_SUPPORT_POOL`) | job executable-only | §7 |
| `TEAM_INFERENCE_STALE` | INFO gap when any label is stale | §5.7 |
| `51201`–`51207`, `51250` | team-inference procedure / seal errors | §5.5 |
| notes: `REQ_CERT_NOT_Y`, `ALTERNATIVE_UNAPPROVED`, `CENSUS_EVIDENCE_MISSING`, `CERT_CODE_TOO_LONG_TO_HOLD`, `HOLDING_PERSON_UNKNOWN`, `HOLDING_CERT_BLANK`, `HOLDING_START_*`, `HOLDING_EXPIRY_*`, `HOLDING_RANGE_INVALID`, `HOLDING_EVENT_UNKNOWN`, `PERSON_KEY_NUMERIC_MISMATCH`, `TEAM_UNKNOWN` (assignment row), `ROSTER_TEAM_MISSING`, `ROSTER_SITE_MISMATCH`, `AVAILABILITY_EXCEPTION_UNUSABLE`, `OT_MINUTES_CAPPED`, `CARRY_IN_PERSON_UNKNOWN`, `CARRY_IN_KIND_UNKNOWN`, `ELIGIBILITY_MATRIX_DISAGREES`, `ELIGIBILITY_MATRIX_UNMATCHED` | `focus.SnapshotWorkforceNote` (INFO, bounded, keys only) | §2–§8 |

## 11. Worked examples and test vectors (assert exactly)

### 11.1 Bundles

| Positive codes (row order) | Approved groups | Census | Groups | State |
| --- | --- | --- | --- | --- |
| A, A, B | — | — | (A) AND (B); kept 3, distinct 2 | REQUIRED |
| A | G1 {B, C} | — | (B OR C) AND (A) | REQUIRED (ROOT5) |
| A, B | G1 {B, B2} | — | (B OR B2) AND (A) — B2 substitutes for B | REQUIRED |
| — | G1 {X, Y} | — | (X OR Y) | REQUIRED |
| — | — | AFFIRMATIVELY_NONE + evidence | () | AFFIRMATIVELY_NONE (crew still required) |
| — | — | AFFIRMATIVELY_NONE, no evidence | — | UNKNOWN + `CENSUS_EVIDENCE_MISSING` |
| — (rework NC, parent requires B) | — | — | — | UNKNOWN (never inherited) |
| A with `REQ_CERT = 'N'` | — | — | — | UNKNOWN + `REQ_CERT_NOT_Y` |

### 11.2 Dates (site zone America/New_York; US DST ends 2026-11-01)

| Raw start / expiry | Validity | ValidFromUtc | ValidToUtc |
| --- | --- | --- | --- |
| `2026/01/01` / `2027/12/31` | BOUNDED | 2026-01-01T05:00Z | 2028-01-01T05:00Z |
| `20260101` / `2027-12-31` | BOUNDED (forms agree) | 2026-01-01T05:00Z | 2028-01-01T05:00Z |
| `2026/01/01` / `2026/10/27` | BOUNDED | 2026-01-01T05:00Z | 2026-10-28T04:00Z (EDT) |
| `2026/11/02` / `2027/12/31` | BOUNDED | 2026-11-02T05:00Z (EST) | 2028-01-01T05:00Z |
| `2026/01/01` / `9999/12/31`, `9999-12-31`, `99991231` | PERPETUAL | 2026-01-01T05:00Z | — |
| `2026/01/01` / `''` | UNKNOWN (`HOLDING_EXPIRY_BLANK`) | — | — |
| `2026/01/01` / `2027/13/45` | UNKNOWN (`OUT_OF_RANGE`) | — | — |
| `2026/01/01` / `27/12/2027` or `' 2027/12/31'` | UNKNOWN (`MALFORMED`) | — | — |
| `''` / `2027/12/31` | UNKNOWN (`HOLDING_START_BLANK`) | — | — |

### 11.3 Coverage (expiry 2026/10/27 → valid_to 2026-10-28T04:00Z)

| Interval | Reason |
| --- | --- |
| 2026-10-27 S2 14:30–23:00 local (18:30Z–03:00Z) | VALID (the first build's live UTC map failed it) |
| [2026-10-28T02:00Z, 2026-10-28T04:00Z) | VALID (end = valid_to) |
| 22:00–01:00 local across midnight | EXPIRES_DURING_INTERVAL |
| 2026-10-28 S1 | EXPIRED |
| C revoked effective 2026-10-29T12:00Z (observed 10-25), shift 10-28 S1 | VALID; 10-29 S1 → REVOKED |
| B valid from 2026-11-02, shift 2026-10-27 S2 | NOT_YET_VALID |

### 11.4 Individual superset (A12) and crews (A34)

Job bundle (A) AND (B), crew 2, pool members a_only {A}, b_only {B}, abc {A, B, C}: a_only → `missing (B:NOT_HELD)`,
b_only → `missing (A:NOT_HELD)`, abc → `CERT_BUNDLE_HELD`. Eligible = {abc}; a crew of 2 waits `CREW_UNQUALIFIED: 1
qualified of 2 demanded` — the union {a_only, b_only} is rejected. Bundle A AND (B OR B2): a_b2 {A, B2} allowed via B2;
on a job requiring (A) AND (B) without the approved group, a_b2 is denied. Proved in SQL by `sql/tests/07_eligibility_test.sql`.

### 11.5 Role matching

Slots R_C (bundle (A) AND (C)) and R_A (bundle (A)); people abc {A, B, C}, a_b2 {A, B2}, preference abc first →
R_C has one candidate (abc) so it is matched first: R_C = abc, R_A = a_b2. With a veto rejecting that crew and a_only
present → R_A = a_only. With `max_nodes = 2` and an always-false veto → `SEARCH_BOUND` (unknown), no people.

### 11.6 Pools (fixture, executable / forecast)

| Pool | Members | Exec cap | Forecast cap | Notes |
| --- | ---: | ---: | ---: | --- |
| PROD-A 2026-10-26 S1 | 7 | 5 | 5 | ROSTER+ATTENDANCE; A1-03 excluded ABSENT |
| PROD-A 2026-10-28 S1 | 7 | 5 | 5 | A1-06 excluded LEAVE |
| PROD-A S3 | 4 | 3 | 3 | ROOT5 (crew 3): only A3-03/A3-04 qualify → `CREW_UNQUALIFIED` |
| QA S3 | 2 | 1 | 1 | at most one activated inspector |
| MHE/PSC/TST any shift | 10 synthetic | 0 | 8 | SYNTHETIC_VIRTUAL_SUPPORT |

### 11.7 Team inference contract (window [2026-09-26, 2026-10-26)Z, cutoff local date 2026-10-25; `sql/tests/07_eligibility_test.sql`)

| Person | Evidence | Basis / team | n / total | Effort | TopShare | Tie / runner-up |
| --- | --- | --- | --- | --- | --- | --- |
| 7100 | A 10:00–11:00 + A 10:30–11:30; B×2; B rev 2 voided | LABOR_PLURALITY PROD-A | 2/4 | 90.000000 | 0.50000000 | tie, PROD-B 2 |
| 7200 | rev 2 corrects PROD-C → PROD-D | PROD-D | 3/4 | 60.000000 | 0.75000000 | PROD-C 1 |
| 7300 | start = window start in; start = window end and 1 s before start out | PROD-A | 1/1 | 30.000000 | 1.00000000 | — |
| 7400 | only team-less records (NULL, blanks); dept unmapped | UNKNOWN (no team) | 0/0 | 0 | — | teamless 2 |
| 7500 | no evidence; dept → `' QA '` | DEPT_FALLBACK `QA` (trimmed) | 0/0 | 0 | — | — |
| 7600 / 7602 / 7603 | unmapped / ambiguous latest HR rows / inactive | **no row** | | | | |
| 7604 / 7605 | latest EFFDT wins / EFFDT after the cut date ignored | DEPT_FALLBACK QA | | | | |
| 7700 | 1:1:1 tie | PROD-A | 1/3 | 10.000000 | 0.33333333 | tie, PROD-B 1 |
| 7800 | revision 10 beats 9; revision 11 observed after the cut is invisible | PROD-B | 1/1 | 45.000000 | 1.00000000 | — |
| 7801 | revision `1` beats `zz` | PROD-A | 1/1 | 15.000000 | 1.00000000 | — |
| 7900 / 7901 | 10 s / 30 µs | PROD-A | 1/1 | 0.166667 / 0.000001 | 1.00000000 | — |

## 12. Policy keys and acceptance cases

Policy keys read here (values and authority labels in [`03_POLICY_REGISTRY.md`](03_POLICY_REGISTRY.md)):
`qualifications.accepted_date_forms`, `qualifications.inclusive_expiry`, `qualifications.perpetual_sentinel`,
`qualifications.active_statuses`, `qualifications.inactive_statuses`, `qualifications.full_bundle_every_member` (must be
true), `qualifications.group_by_critical_process` (must be false), `qualifications.no_cert_census_source`,
`workforce.assignment_overrides_inference` (must be true), `workforce.inference_window_days`,
`workforce.inference_stale_after_days`, `workforce.inference_tie_break` (must be `TEAM_NAME_ASCENDING`),
`workforce.executable_availability_bases`, `workforce.forecast_availability_bases`,
`workforce.assignment_attendance_feeds`, `activation.*`, `support.*`, `qa.inspector_team`, `qa.inspector_cert_groups`,
`crew.rare_holders_max`, `crew.search_bound_combinations`, `shift.timezone`, `shift.maximum_ot_minutes`. Keys whose
value is fixed by a rule are still read: a different value is refused at policy load (`POLICY_VALUE_FORBIDDEN`) —
the first build declared six of these keys and never read them. **New keys** (to register): `crew.match_max_nodes`
(20,000 nodes, fixture_default) and `qualifications.projection_horizon_days` (3 calendar days, fixture_default).

Acceptance cases owned: A08–A14, A34, A37, A41, A64 ([`13_ACCEPTANCE_CATALOG.md`](13_ACCEPTANCE_CATALOG.md)) and:

- **A241 · 07** — Team inference runs inside the CAPTURING run; the snapshot of run R carries R's own rows; recomputation
  returns the same `@ResultSha`; after completion it cannot be recomputed (51204) or changed (51250).
- **A242 · 07** — Department fallback uses the latest HR row on or before the cut's local date, exact active status,
  trimmed primary team; an ambiguous latest row or an unmapped department invents no team; leading-zero keys are
  reported, never matched to numeric keys.
- **A243 · 08** — With the live datetime map `{"*":"UTC"}`, an inclusive expiry still covers the S2 shift of the expiry
  day (14:30–23:00 local): certificate dates are site-local.
- **A244 · 08** — An approved group containing a positive code substitutes for it; a group without `ApprovalRef` is
  ignored (`ALTERNATIVE_UNAPPROVED`); an affirmative census without evidence is not affirmative.
- **A245 · 08** — A two-slot phase is filled most-constrained-first with distinct people; an exhausted search is
  `SEARCH_BOUND` (unknown), never a relaxed role or a partial crew.
- **A246 · 08** — The SQL views return only individual supersets per job and shift, never another team's pool; role-slot
  coverage reports `CREW_UNQUALIFIED` / `ACTIVATION_CAP_BELOW_CREW`; a pool outside the projection horizon is never shown
  as "nobody qualified".
- **A247 · 07** — Overlapping assignments, overlapping rosters or roster ≠ assignment at a shift start exclude the person
  from every pool on every day; a person map with only `IN_SCOPE = 0` rows raises `ASSIGNMENT_FEED_EMPTY`.
- **A248 · 08** — A required code longer than 20 characters is reported `CERT_CODE_TOO_LONG_TO_HOLD`; its slots are
  `CREW_UNQUALIFIED`, never cert-free.
- **A249 · 08** — `'A'` and `'A '` (and `'a'`) are different certificate codes in Python and in every SQL predicate and
  view; a holding of one never satisfies the other.
- **A250 · 07** — Pools exist only for shifts ending after the cut; the S3 shift open at the cut is a pool (its day's
  attendance rule applies); no past-shift pool, N or cap is reported.

## 13. First-build conflicts and how the rebuild resolves them

| # | Topic | Resolution (normative here) |
| ---: | --- | --- |
| 1 | Requirement applicability | Exact (line, SOI) only; holdings apply to every job requiring the code; an applicability source is data decision DEC-38 (requirement applicability feed). Metadata never restricts. |
| 2 | Explicit role slots | Multi-slot model (`SnapshotRoleDemand.SlotOrdinal`); `match_crew` is the production path for > 1 slot; one slot per phase until a role source is approved (proposed OD: role-phase definitions). |
| 3 | Crew preference order | Incumbent defense (exact crew) and economic opportunity (job dispatch order) above the person key (reserve, usable, affinity, load, id); overrides are explained (§8.6). |
| 4 | Service interface | `Eligibility.check(person, role, phase, interval, snapshot)` (stage 02 protocol) delegates to `check_bundle(person, bundle, start, end)`; prompt 13's call maps to `check_bundle`. |
| 5 | Holding contract | Extended with validity, raw texts, revocation windows, applicability (§4). |
| 6 | Assignment columns | `SUPERINTENDENT` projected (D-25). |
| 7 | Unfetched person-map columns | Not projected; `BASIS` recorded; meaning under OD-10. |
| 8 | Matrix projection | As `09_DATA_SOURCES.md` §4.8 lists; display only. |
| 9 | Inference reference SQL | The latest-revision, voids, union and ROUND algorithm (§5.5) is normative (`S07-plurality-v2`). |
| 10 | Payload encoding | UTF-8 bytes; SHA-256 stored and tested. |
| 11 | What the app reads | `focus.vTeamInferenceAtHead` (COMPLETE head only), granted by `schema/roles.yaml`. |
| 12 | Grants vs the inference SQL | EXECUTE only (`focus.usp_Infer*`); ownership chaining covers reads and writes; the readback is the procedure's result set. |
| 13 | Which run's inference | The same run, computed while CAPTURING (C07). |
| 14 | "Inference-only membership" | Wrong: no roster row means no membership. |
| 15 | `INFERRED` vs `ROSTER_ONLY` | Same basis `INFERRED_NOMINAL`; the label stays for review only. |
| 16 | `ASSIGNMENT_FEED_EMPTY` | Raised when there is no in-scope row (empty or only `IN_SCOPE = 0`). |
| 17 | Activation cap semantics | Distinct activated people with counted duty in the pool's shift, never simultaneity (§6.5). |
| 18 | Effective team when conflicted | `CONFLICTED`, no team; still in no pool. |
| 19 | Expiry reason in the validator | One ordered table (§8.1) for engine, validator, dispatch and projection. |
| 20 | Synthetic test | The strict test (origin, flag, namespace, purpose scope; unknown person in V5) everywhere. |
| 21 | Minimum-one | Never; ledger and validator read the same key and policy load refuses `true`. |
| 22 | Counted kinds | Ledger and V8 count exactly `activation.counted_duty_kinds` (locked carry-in by its kind). |
| 23 | Declared, unread keys | Every key is read; rule-fixed values are refused when different (§12). |
| 24 | `REQ_CERT` blank | Only `'Y'` or NULL keep a row; `''`/`' '` drop it. |
| 25 | Blank cert code | NULL, `''` and whitespace-only all drop (`HOLDING_CERT_BLANK`). |
| 26 | Hand-entered fixture inference | Fixture inference is computed by the same procedure (SQL store) or the contract-tested mirror (fixture store); no hand-entered rows. |
| 27 | Live timezone vs local midnight | Certificate dates always use `shift.timezone`; assignment instants use the dataset's declared zone (never a silent `{"*":"UTC"}` default). |
| 28 | Review queue casing | Enum comparisons; upper-case codes in projections and APIs (§3.3). |
| 29 | Cache key content | (snapshot, policy SHA, person, bundle, interval) — the snapshot pins assignments and roster too (§8.8). |
| 30 | Scarcity definition | One function `usable_applicable(person, team, s, e)` over the team's demanded union; the job-bundle variant is removed. |
| 31 | Department fallback mirror | SQL is normative; the Python mirror implements EFFDT, status, ambiguity and trim identically; the contract covers them (§11.7). |
| 32 | Clock evidence grain | Counts per (person, team); line and job are not used (documented). |
| 33 | P05 file naming | `sql/programmability/07_workforce_eligibility.sql`. |
| 34 | Assignment grain | No site/shift in the person map; roster `Site` is checked (`ROSTER_SITE_MISMATCH`). |
| 35 | Fixture approved alternative | The fixture adds a true substitution case (A244). |
| 36 | QA-team WORK role label | MECHANIC for WORK phases, INSPECTOR for QA phases (label only). |
| 37 | Past-day pools | Not built (§6.1). |
| 38 | Person-key widths | varchar(64) in every FOCUS-owned table and landing feed. |
| 39 | Numeric person keys | Decimal text; leading-zero mismatches reported (`PERSON_KEY_NUMERIC_MISMATCH`). |
| 40 | Cert code widths | Full-width exact comparison; `CERT_CODE_TOO_LONG_TO_HOLD` (§2.4). |

## 14. Open decisions touching this page

| Decision | Live effect until decided |
| --- | --- |
| OD-01 `TOTAL_MECHANICS` (decided: simultaneous) | — |
| OD-04 OT authority | live OT = 0 |
| OD-09 affirmative no-cert census | jobs without positive rows are `REQUIREMENTS_UNKNOWN` (blocked) |
| OD-10 assignment and attendance feeds | no live executable crew; inference is forecast-only |
| DEC-38 requirement applicability source | holdings apply to every job requiring the code |
| DEC-39 role-phase (multi-slot) definitions | one slot per crewed phase |
