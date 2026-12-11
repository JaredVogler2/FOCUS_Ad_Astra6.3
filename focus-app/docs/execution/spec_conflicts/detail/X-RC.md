# X-RC — reason codes, error codes and SQL error numbers

Checked: read completely. Findings recorded: 24 (confirmed 22, confirmed in part 2, refuted 0, not yet second-read 0).

**What was read:** Census script spec_conflicts/tools/census/X-RC.py over AGENTS/CLAUDE/README, prompts, docs/reference, 00_SCHEMA_GUIDE, schema, sql/programmability (incl. generated triggers), sql/tests, sql/seed, fixtures/policies, fixtures/economics, tools, .github: 8473 occurrences (7714 code, 643 THROW, 40 THROW ranges, 74+ HTTP), 1914 distinct things, catalogs parsed (09 s8 133 codes, 07 s10 70, 11 s5.2 36, 06 183). 215 candidates in 11 groups (T1 number two meanings, T2 cited not raised, T4 cited with other code, T5 ranges vs raised, C1 two effects, C2 gap-context code not in catalog, C3 listed never used, C4 near alias, C6 HTTP code not in 11 s5.2, C7 stated counts, C8 table gap code not in 09 s8, C9 disposition vs 09 s8 = 0). Manual reads: every THROW number cited by a page/prompt checked against the SQL message (all consistent); prompts 05-14 section 8 failure tables vs 09 s8/07 s10/06; run rejection codes (09 s2.2 vs prompt 06 vs YAML); dispatch, crew and V5 codes vs 07 s10; HTTP statuses vs 11 s5.2; CLI exit codes vs the 10 s6 exit map; SQL header error ranges vs 00_SCHEMA_GUIDE s6 and schema_tool.py.

<a id="x-rc-03"></a>
## X-RC-03 — Precedence-cycle quarantine code: CYCLE in 09 and prompt 11 (with tests), CYCLE_DETECTED in 06 and a schema column description

*behavior — two parts of the build would not fit together (names, fields, codes, formats); third reading: stands*

When jobs depend on each other in a loop they are set aside, never scheduled, with a reason. The data-sources page and the stage that builds this call the reason 'cycle'; the constraints page and an example in the plan-record description call it 'cycle detected'. Two spellings would make dashboards or reports that look for set-aside loop jobs miss some of them.

- **A** [`docs/reference/09_DATA_SOURCES.md:907`](../../../../../docs/reference/09_DATA_SOURCES.md#L907): `` `EDGE_LAG_INVALID`, `CYCLE`, `CYCLE_SELF_EDGE` ``
- **B** [`docs/reference/06_SCHEDULING_CONSTRAINTS.md:132`](../../../../../docs/reference/06_SCHEDULING_CONSTRAINTS.md#L132): `` - **Codes.** `PREDECESSOR_UNPLACED`, `PREDECESSOR_CYCLE_OR_UNRESOLVED`, `CYCLE_DETECTED` (quarantine), ``
  - also (A) [`prompts/11_PRECEDENCE_REWORK_AND_PARTS.md:637`](../../../../../prompts/11_PRECEDENCE_REWORK_AND_PARTS.md#L637): `` | `CYCLE` | every job of the component QUARANTINED | R11.8 | ``
  - also (A) [`docs/reference/09_DATA_SOURCES.md:338`](../../../../../docs/reference/09_DATA_SOURCES.md#L338): `` cycle is quarantined `CYCLE` ``
  - also (B) [`schema/tables/09_focus_publication.yaml:374`](../../../../../schema/tables/09_focus_publication.yaml#L374): `e.g. PART_NOT_RECEIVED, CERT_REQUIREMENTS_UNKNOWN, CYCLE_DETECTED.`
- **What depends on it:** The reason code stored on quarantined cycle members (SnapshotJob.FirstReasonCode, ReadinessGap.GapCode, PlanJobDisposition.ReasonCode) and the code tests and dashboards filter on. Prompt 11's alias row maps three page-06 group codes to its own but not CYCLE_DETECTED.
- **If the wrong side is built:** Cycle members stored under one spelling while dispositions, dashboards or tests filter on the other.
- **Recommended reading:** reading A (docs/reference/09_DATA_SOURCES.md). 09 owns the gap and reason codes (00_INDEX) and prompt 11, the building stage, fixes CYCLE in its code table and tests; the schema text is only an example in a description.
- **Smallest correction:** docs/reference/06_SCHEDULING_CONSTRAINTS.md line 132: '`CYCLE_DETECTED` (quarantine)' -> '`CYCLE` (quarantine)'; schema/tables/09_focus_publication.yaml line 374: 'CERT_REQUIREMENTS_UNKNOWN, CYCLE_DETECTED' -> 'REQUIREMENTS_UNKNOWN, CYCLE', then run python tools/schema_tool.py generate.
- **Second reader:** Same object (quarantine code for precedence-cycle members). 09 lines 338/907 and prompt 11 line 637 use CYCLE; page 06 line 132 and YAML 09 line 374 (e.g.) use CYCLE_DETECTED; prompt 11's alias row (647) does not map CYCLE_DETECTED.
- **Third reader:** Same object: the quarantine code on members of a hard precedence cycle. 09 lines 338 and 907 and prompt 11 lines 269, 637, 659-660 (the building stage, with tests asserting CYCLE) use CYCLE; 06 line 132 uses CYCLE_DETECTED, and the PlanJobDisposition.ReasonCode description in schema/tables/09_focus_publication.yaml line 374 gives CYCLE_DETECTED as an example. The YAML mention is an 'e.g.' in a free-text description with no list of allowed values, and the same example list also says CERT_REQUIREMENTS_UNKNOWN where the catalog code is REQUIREMENTS_UNKNOWN, so it is illustrative, not a schema rule; the schema rank therefore does not decide against CYCLE.
- related: P11-14, Q02-07, R06-03, WB-13

<a id="x-rc-04"></a>
## X-RC-04 — PlanJobDisposition.ReasonCode YAML gives CERT_REQUIREMENTS_UNKNOWN as an example code, but the certification code everywhere else (09 section 8, 07 section 10, 06) is REQUIREMENTS_UNKNOWN

*behavior — two parts of the build would not fit together (names, fields, codes, formats)*

- **A** [`schema/tables/09_focus_publication.yaml:374`](../../../../../schema/tables/09_focus_publication.yaml#L374): `e.g. PART_NOT_RECEIVED, CERT_REQUIREMENTS_UNKNOWN, CYCLE_DETECTED.`
- **B** [`docs/reference/09_DATA_SOURCES.md:915`](../../../../../docs/reference/09_DATA_SOURCES.md#L915): `` | `REQUIREMENTS_UNKNOWN` | JOB | BLOCKS_ALL_PLANS | B | certifications (§4.8) | ``
  - also (B) [`docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md:615`](../../../../../docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md#L615): `` | `REQUIREMENTS_UNKNOWN` | job blocked (every purpose); decision unknown; V5 | §3.3 | ``
- **What depends on it:** The string written to focus.PlanJobDisposition.ReasonCode for a job whose certification requirements are unknown; read models and views filtering the plan disposition by code would miss one spelling.
- **If the wrong side is built:** An implementer copying the YAML example writes a disposition code no read model or test matches.
- **Recommended reading:** reading B (docs/reference/09_DATA_SOURCES.md). Owning page 07 and the catalog agree; the YAML text is an illustrative example in a description that constrains no value.
- **Smallest correction:** schema/tables/09_focus_publication.yaml line 374: 'CERT_REQUIREMENTS_UNKNOWN' -> 'REQUIREMENTS_UNKNOWN' (regenerate).
- **Second reader:** CERT_REQUIREMENTS_UNKNOWN occurs only in the YAML 09 line 374 description (and its generated copies); 09 line 915, 07 line 615 and 06 line 205 use REQUIREMENTS_UNKNOWN.
- related: P11-12, Y09-15

<a id="x-rc-05"></a>
## X-RC-05 — Gap catalog omits CS_SOURCE_TIMEZONE_MISSING, a reason the schema allows and the calendar stage raises

*behavior — two parts of the build would not fit together (names, fields, codes, formats); final judgment: stands; something referred to is not there*

The list of allowed reasons for an unusable control-station date includes 'site time zone missing', and the calendar stage raises it, blocks the affected jobs and leaves the aircraft's due date unknown. The catalog of gap reasons on the data-source page does not list it, so how the gap is recorded, counted and shown on the pipeline status is not stated. The jobs are withheld either way; only the recording of the cause would be guessed. With the site time zone set, as it is today, the case does not arise.

- **A** [`schema/tables/05_focus_snapshot_work.yaml:636`](../../../../../schema/tables/05_focus_snapshot_work.yaml#L636): `'CS_CONVERSION_POLICY_MISSING','CS_SOURCE_TIMEZONE_MISSING','CS_STATION_UNPARSEABLE')`
- **B** [`docs/reference/09_DATA_SOURCES.md:900`](../../../../../docs/reference/09_DATA_SOURCES.md#L900): `` | `CS_WINDOW_GAP`, `CS_LOAD_CONFLICT`, `CS_ROW_CONFLICT`, `CS_ANCHOR_UNRESOLVED`, `CS_EARLIEST_MISSING`, `CS_STATION_UNPARSEABLE` | LINE | BLOCKS_ALL_PLANS | B | CS fact for a (line, station) not admitted (§4.4) | ``
  - also (A) [`prompts/10_CALENDARS_SHIFTS_AND_CS_WINDOWS.md:501`](../../../../../prompts/10_CALENDARS_SHIFTS_AND_CS_WINDOWS.md#L501): `` `CS_CONVERSION_POLICY_MISSING`, `CS_SOURCE_TIMEZONE_MISSING` | job BLOCKED (when `cs.required_for_scheduling`) ``
  - also (B) [`docs/reference/09_DATA_SOURCES.md:892`](../../../../../docs/reference/09_DATA_SOURCES.md#L892): `` | `SOURCE_TIMEZONE_POLICY_MISSING` | DATASET | BLOCKS_ALL_PLANS (master, calendar, CS) / BLOCKS_EXECUTABLE | Q | a needed zone is missing (§2.4) | ``
- **What depends on it:** Whether a CS fact with no usable zone produces a LINE gap and blocked jobs under its own code (CS_SOURCE_TIMEZONE_MISSING, scope LINE, disposition B) or only the DATASET gap SOURCE_TIMEZONE_POLICY_MISSING (disposition Q per the catalog); the gap rows written, their scope and effect, and the disposition (blocked vs quarantined) differ.
- **If the wrong side is built:** Without a catalog row the builder guesses the gap's scope and effect (LINE like the other CS fact codes, or POLICY like the conversion-policy code), so ReadinessGap rows and the pipeline status counts differ between builds; or the builder folds the case into SOURCE_TIMEZONE_POLICY_MISSING and quarantines jobs that prompt 10 blocks under the CS code.
- **Recommended reading:** reading A (schema/tables/05_focus_snapshot_work.yaml). The schema's allowed-value list (rank 2) contains the code and prompt 10, the stage that builds CS facts, defines when it is raised; the catalog page (rank 5) must carry it. Nothing has to be chosen by the owner: both readings withhold the same work.
- **Smallest correction:** docs/reference/09_DATA_SOURCES.md line 897: '| `CS_CONVERSION_POLICY_MISSING` | POLICY | BLOCKS_ALL_PLANS | B | CS offset mode without a day basis (§4.4) |' -> '| `CS_CONVERSION_POLICY_MISSING`, `CS_SOURCE_TIMEZONE_MISSING` | POLICY | BLOCKS_ALL_PLANS | B | CS offset mode without a day basis; no valid site zone `shift.timezone` for CS dates (§4.4) |'; line 509: 'policy problem first (`CS_CONVERSION_POLICY_MISSING`)' -> 'policy problem first (`CS_CONVERSION_POLICY_MISSING`; no valid site zone → `CS_SOURCE_TIMEZONE_MISSING`)'. Optional alignment: schema/tables/05_focus_snapshot_work.yaml line 619 '(dataset policy)' -> '(the site zone, policy shift.timezone)' and regenerate.
- **Second reader:** YAML CHECK (05 line 636) admits CS_SOURCE_TIMEZONE_MISSING and prompt 10 R10.15 (line 252) raises it (no valid site zone shift.timezone, status POLICY_MISSING, job BLOCKED, line 501). Catalog §8 line 900 lacks it, and 09 §2.4 (lines 106-109) instead says a cs_windows zone missing raises SOURCE_TIMEZONE_POLICY_MISSING with jobs quarantined; the catalog omits a stored code and states a competing code/disposition for an overlapping trigger.
- **Final judgment:** An omission of the kind that counts: the schema says the code exists and is stored (05_focus_snapshot_work.yaml 636 allowed-value list, 621 column text, 619 'NULL = CS_SOURCE_TIMEZONE_MISSING'), prompt 10 raises it (R10.15 line 252: no valid site zone shift.timezone, fact status POLICY_MISSING; line 501 job BLOCKED; R10.22 line 287 and line 504: a cause of DUE_UNKNOWN), and 09_DATA_SOURCES.md never mentions it - neither in section 4.4 (line 509 names only CS_CONVERSION_POLICY_MISSING as the 'policy problem') nor in the section 8 catalog (lines 897 and 900), which is the place that gives every stored gap code its scope, effect and disposition. 09 section 2.4 (lines 106-109) and line 892 describe a different trigger (a dataset with no declared zone for its naive date-times, SOURCE_TIMEZONE_POLICY_MISSING, jobs quarantined); CS dates are date-only and use the site zone (09 lines 99-103), so the two codes do not compete once this is said. The earlier readers' proposal to add the code to the LINE row (line 900) does not fit prompt 10, which treats it with CS_CONVERSION_POLICY_MISSING as a policy problem (status POLICY_MISSING); it belongs with the POLICY row (line 897). Side note for the same edit: the column comment on line 619 says the zone comes from 'dataset policy', while prompt 10 and 09 section 2.4 use the site zone for CS dates.
- related: P10-15

<a id="x-rc-11"></a>
## X-RC-11 — Team-inference feed not available: the gap is recorded as 'blocks executable plans' in the gap catalog but as 'information only' in the workforce prompt

*behavior — changes what is stored, kept or may be altered; final judgment: stands*

When the clock data behind the team labels is missing, the system records a gap. The catalog of gap codes gives that gap the effect 'blocks executable plans'; the workforce build instruction says it is recorded as information only, because team labels are used for forecasts only. No plan changes either way. What changes is the effect stored with the run and shown on the readiness list: managers would see either a blocking gap or an informational one for the same event.

- **A** [`docs/reference/09_DATA_SOURCES.md:890`](../../../../../docs/reference/09_DATA_SOURCES.md#L890): `` | `DATASET_NOT_PROBED` | DATASET | BLOCKS_EXECUTABLE | — | no registered reader in this deployment (§2.1) | ``
- **B** [`prompts/07_WORKFORCE_AND_POOLS.md:488`](../../../../../prompts/07_WORKFORCE_AND_POOLS.md#L488): `` | `DATASET_NOT_PROBED` (team_inference) | DATASET, INFO for forecast labels | clock feed not captured (R07.3) | ``
- **What depends on it:** The Effect stored on the ReadinessGap row when the clock feed behind team inference is not captured (INFO vs BLOCKS_EXECUTABLE) and whether readiness reports it as blocking executable plans; the catalog gives per-dataset effects for SOURCE_TIMEZONE_POLICY_MISSING but not for DATASET_NOT_PROBED.
- **If the wrong side is built:** If the prompt is followed, stage 07 writes an effect the catalog does not hold for that code (or the same gap is written twice with two effects) and tests of stage 06 and stage 07 expect different values; if the catalog is followed, the readiness list shows a forecast-only outage with the catalog's maximum effect, which the prompt's note should explain.
- **Recommended reading:** reading A (docs/reference/09_DATA_SOURCES.md). Page 09 (rank 5) owns the gap codes (00_INDEX.md:18) and outranks prompt 07 (rank 7); 09 section 2.7 defines the stored Effect as the code's maximum and prompt 06 line 66 builds the catalog exactly from 09 section 8, one effect per code.
- **Smallest correction:** prompts/07_WORKFORCE_AND_POOLS.md line 488: '| `DATASET_NOT_PROBED` (team_inference) | DATASET, INFO for forecast labels | clock feed not captured (R07.3) |' -> '| `DATASET_NOT_PROBED` (team_inference) | DATASET, BLOCKS_EXECUTABLE (the catalog maximum, 09 §8); it withholds nothing from executable plans because the dataset supplies forecast labels only | clock feed not captured (R07.3) |'; docs/reference/09_DATA_SOURCES.md line 890: 'no registered reader in this deployment (§2.1)' -> 'no registered reader in this deployment, or a derived dataset whose input was not captured (§2.1)'.
- **Second reader:** Stored Effect of DATASET_NOT_PROBED for team_inference: 09 line 890 gives one effect BLOCKS_EXECUTABLE for the code; prompt 07 line 488 gives INFO for team_inference. Page 09 gives per-dataset effects elsewhere (line 892) but not here. No gate keys on the Effect column (prompts 18-20, SQL), so only the stored/reported Effect differs.
- **Final judgment:** Same object: the Effect written on the focus.ReadinessGap row with code DATASET_NOT_PROBED for dataset team_inference when its clock feed was not captured (prompts/07:234-237, R07.3). docs/reference/09_DATA_SOURCES.md:890 gives the code one effect, BLOCKS_EXECUTABLE; prompts/07_WORKFORCE_AND_POOLS.md:488 says 'DATASET, INFO for forecast labels'. 09 section 2.7 (lines 161-165) does not reconcile them the way the second readers argued: it says the Effect of a gap is the maximum the gap can have and that admission applies it entity by entity through dispositions. That makes the stored Effect the catalog's value for the code, with the real consequence carried by dispositions; it does not license a different stored value per dataset. Where page 09 wants per-dataset effects it writes them in the catalog row (line 892, SOURCE_TIMEZONE_POLICY_MISSING), and it does not for line 890. prompts/06:66 builds GAP_CATALOG 'exactly §8', one entry per code. The schema (04_focus_source_runs.yaml:133-135) only lists the allowed values. No plan gate reads this column (the validator enforces only the freshness gaps and job dispositions, 09:165-166), so only the stored and displayed effect differs. Overturned: the second reader of X-RC-11 recommended the prompt against the page; the second reader of P07-11 called the two compatible. By rank the page wins and the prompt's cell is corrected.
- reported 2 times (X-RC-11, P07-11)

<a id="x-rc-15"></a>
## X-RC-15 — ValidationViolation.Code YAML example ACTIVATION_CAP_EXCEEDED, but the V8 activation violation code in prompt 18, prompt 13 and page 06 is ACTIVATION_CAP

*behavior — two parts of the build would not fit together (names, fields, codes, formats)*

- **A** [`schema/tables/08_focus_planning.yaml:116`](../../../../../schema/tables/08_focus_planning.yaml#L116): `Stable violation code, e.g. PERSON_OVERLAP, CERT_EXPIRES_DURING_WORK, ACTIVATION_CAP_EXCEEDED.`
- **B** [`prompts/18_INDEPENDENT_VALIDATOR.md:319`](../../../../../prompts/18_INDEPENDENT_VALIDATOR.md#L319): `` | `V8-cap` | add a ninth distinct person to a pool of 10 (A38) | V8 `ACTIVATION_CAP` | ``
  - also (B) [`docs/reference/06_SCHEDULING_CONSTRAINTS.md:257`](../../../../../docs/reference/06_SCHEDULING_CONSTRAINTS.md#L257): `` - **Codes.** `ACTIVATION_CAP`. **Proof.** V8 ``
  - also (B) [`prompts/18_INDEPENDENT_VALIDATOR.md:166`](../../../../../prompts/18_INDEPENDENT_VALIDATOR.md#L166): `` |activated| > cap → `ACTIVATION_CAP`. ``
- **What depends on it:** The Code stored in focus.ValidationViolation for a V8 failure and what the mutation test V8-cap and dashboards match.
- **If the wrong side is built:** V8 violations stored under a code the V8-cap mutation test and dashboards do not match.
- **Recommended reading:** reading B (prompts/18_INDEPENDENT_VALIDATOR.md). Prompt 18 builds the validator and page 06 owns the constraint; the YAML text is an illustrative e.g.
- **Smallest correction:** schema/tables/08_focus_planning.yaml line 116: 'ACTIVATION_CAP_EXCEEDED' -> 'ACTIVATION_CAP' (regenerate).
- **Second reader:** ACTIVATION_CAP_EXCEEDED occurs only in YAML 08 line 116 (and generated copies); prompt 18 lines 166/319, prompt 13 and page 06 line 257 use ACTIVATION_CAP for V8.
- related: P18-04, P18-11

<a id="x-rc-17"></a>
## X-RC-17 — THROW numbers are declared unique (schema guide section 6, focus_schema.yaml 'unique per object', lesson L-47), but the SQL reuses 51505 in five places across four procedures, 52001 in seven Gridiron procedures and 51620 in two publication procedures

*editorial — two parts of the build would not fit together (names, fields, codes, formats)*

- **A** [`schema/focus_schema.yaml:49-50`](../../../../../schema/focus_schema.yaml#L49): `THROW numbers are unique per object and registered in docs/sql/00_SCHEMA_GUIDE.md (the first build reused 51700`
- **B** [`sql/programmability/05_observations.sql:55`](../../../../../sql/programmability/05_observations.sql#L55): `THROW 51505, 'PAYLOAD_SHA_MISMATCH: an event payload does not hash to its declared content_sha', 1;`
  - also (A) [`docs/sql/00_SCHEMA_GUIDE.md:97`](../../../../../docs/sql/00_SCHEMA_GUIDE.md#L97): `` ## 6. Error-number ranges (`THROW` numbers are unique) ``
  - also (A) [`docs/reference/04_DECISIONS_AND_LESSONS.md:429`](../../../../../docs/reference/04_DECISIONS_AND_LESSONS.md#L429): `47. **L-47 Error numbers must be unique** (51700 in two triggers made failures ambiguous).`
  - also (B) [`sql/programmability/05_observations.sql:117`](../../../../../sql/programmability/05_observations.sql#L117): `THROW 51505, 'PAYLOAD_SHA_MISMATCH: an interval payload does not hash to its declared content_sha', 1;`
  - also (B) [`sql/programmability/08_gridiron.sql:227`](../../../../../sql/programmability/08_gridiron.sql#L227): `IF @lock < 0 THROW 52001, 'GRIDIRON_LOCK_UNAVAILABLE: roster lock not acquired', 1;`
  - also (B) [`sql/programmability/03_publication.sql:201`](../../../../../sql/programmability/03_publication.sql#L201): `IF @lock < 0 THROW 51620, 'PUBLICATION_LOCK_UNAVAILABLE', 1;`
  - also (B) [`docs/reference/12_GRIDIRON.md:594`](../../../../../docs/reference/12_GRIDIRON.md#L594): `` lock timeouts (`52001`) fail the attempt. ``
- **What depends on it:** Whether a caller can identify the failing object from the error number (the reason L-47 gives) or must map one number per condition shared across procedures; an implementer enforcing 'unique per object' would renumber the installed procedures and break the tests and pages that cite 51505 and 52001.
- **If the wrong side is built:** A stage-04 implementer or code reviewer applying 'unique' literally renumbers installed procedures, breaking pages 08/12/13, prompts 20/24/25 and tests that cite 51505, 51620 and 52001; or a lint written from the rule fails on the verified baseline.
- **Recommended reading:** reading B (sql/programmability/05_observations.sql). The SQL (rank 3) installs and passes, and the reference pages and prompts 20/24/25 consume the shared numbers; the reason behind L-47 (ambiguous failures) does not arise because each shared number names one condition and the THROW message carries the stable code that prompts/04 line 139 maps to a typed exception. The convention text in the YAML header is not a schema object, so the rule wording, not the code, should change.
- **Smallest correction:** schema/focus_schema.yaml line 50: 'THROW numbers are unique per object' -> 'Each THROW number names exactly one condition (procedures that detect the same condition may share it; a number is never reused for a different condition)'; docs/sql/00_SCHEMA_GUIDE.md line 97: '(`THROW` numbers are unique)' -> '(one `THROW` number per condition)'; prompts/04_SQL_SERVER_PERSISTENCE.md line 87: 'keep THROW numbers unique' -> 'keep each THROW number to one condition'.
- **Second reader:** focus_schema.yaml 49-50, 00_SCHEMA_GUIDE.md 97 (heading 'THROW numbers are unique'), L-47 (04 line 429), R-13 (04 line 334) and prompts/04 line 87 ('MUST keep THROW numbers unique ... code review enforces it for procedures') all demand unique numbers; the lesson's case (51700 in two different triggers) is exactly sharing across objects. The installed SQL shares numbers across procedures: 51505 in five procedures of 05_observations.sql (55, 117, 166, 214, 438), 52001 in seven Gridiron procedures, 51620 in two publication procedures (03_publication.sql 136, 201), 52019/52020 in two week procedures. Page 12 (594, 630), prompt 24 (295) and A122 deliberately cite one number per condition. Repeats inside one generated trigger (51010, 51658, 51754, 52051...) are the same object and do not count.
- related: RSG-01

<a id="x-rc-18"></a>
## X-RC-18 — Two SQL file headers claim overlapping error ranges: 02_source_runs.sql claims 51101–51149 while 12_economics.sql claims 51130–51149 (the guide gives 51130–51149 to the rate table)

*editorial — no effect on what is built*

- **A** [`sql/programmability/02_source_runs.sql:8`](../../../../../sql/programmability/02_source_runs.sql#L8): `-- Error numbers 51101–51149 (51110 is the generated SourceDataset sealed trigger).`
- **B** [`sql/programmability/12_economics.sql:13`](../../../../../sql/programmability/12_economics.sql#L13): `Error numbers 51130–51149.`
  - also (B) [`docs/sql/00_SCHEMA_GUIDE.md:103`](../../../../../docs/sql/00_SCHEMA_GUIDE.md#L103): `51130–51149 the owner rate table`
- **What depends on it:** Nothing observable today (02 throws only 51101–51113); a later allocation in 02_source_runs.sql following its header could collide with the rate-table numbers.
- **If the wrong side is built:** A later number added to 02_source_runs.sql following its header could collide with a rate-table number.
- **Recommended reading:** reading B (sql/programmability/12_economics.sql). The guide (the register named by focus_schema.yaml line 50) and 12_economics.sql agree; the 02 header is the outlier.
- **Smallest correction:** sql/programmability/02_source_runs.sql line 8: '51101–51149' -> '51101–51129'.
- **Second reader:** 02_source_runs.sql line 8 claims 51101-51149; 12_economics.sql line 13 and 00_SCHEMA_GUIDE.md line 103 give 51130-51149 to the rate table. 02 throws only 51101-51113 and 12 throws 51130-51147, so no collision exists today; the overlap is in header comments only.
- related: Q02-05

<a id="x-rc-19"></a>
## X-RC-19 — Prompt 12 rejects the source run with SNAPSHOT_INVARIANT_FAILED, but neither the closed rejection-code table of page 09 section 2.2 nor prompt 06's list of RejectReasonCode values contains it

*editorial — changes what is stored, kept or may be altered; confirmed in part; something referred to is not there*

- **A** [`prompts/12_QUALITY_AND_PHASES.md:485`](../../../../../prompts/12_QUALITY_AND_PHASES.md#L485): `` | `SNAPSHOT_INVARIANT_FAILED` | run REJECTED | R12.17 | ``
- **B** [`docs/reference/09_DATA_SOURCES.md`](../../../../../docs/reference/09_DATA_SOURCES.md): *(not there — searched docs/reference/09_DATA_SOURCES.md for SNAPSHOT_INVARIANT_FAILED (grep -n): no occurrence; the section 2.2 'Rejection code' table (lines 58-72) does not list it)*
  - also (B) [`prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md:436`](../../../../../prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md#L436): `` `CS_GENERATION_MISMATCH`, `CENSUS_NOT_RECONCILED`, `MANDATORY_DATASET_NOT_CAPTURED`, `CS_WINDOWS_NOT_IN_RUN` | run rejection (`SourceRun.RejectReasonCode`) | REJECTED; head unchanged; exit 1 | ``
  - also (A) [`prompts/12_QUALITY_AND_PHASES.md:309`](../../../../../prompts/12_QUALITY_AND_PHASES.md#L309): `` the run is rejected `SNAPSHOT_INVARIANT_FAILED: <detail>` ``
- **What depends on it:** Stage 06 owns run rejection and its RejectReasonCode values; an implementer of stage 06 following page 09/prompt 06 has no path that rejects a run with this code (and might instead fail the step or leave the run CAPTURING), while stage 12's test test_invariants_reject_bad_model expects a REJECTED run with this code.
- **If the wrong side is built:** A stage-06 implementer who only rejects on the listed codes may let an exception from build_snapshot leave the run CAPTURING or fail the step, so stage 12's test_invariants_reject_bad_model would need a rework of the stage-06 reject path.
- **Recommended reading:** reading A (prompts/12_QUALITY_AND_PHASES.md). Prompt 12 builds the invariant check and states the outcome; page 09 2.2 and prompt 06 section 8 are the lists an implementer reads for rejection codes and should carry it. Nothing of higher rank disagrees.
- **Smallest correction:** docs/reference/09_DATA_SOURCES.md after line 71: add '| `SNAPSHOT_INVARIANT_FAILED` | a phase/segment invariant failed when the snapshot was built (prompt 12 R12.17; a program defect, never admitted) |'; prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md line 436: add '`SNAPSHOT_INVARIANT_FAILED` (stage 12)' to the run-rejection list.
- **Second reader:** Prompt 12 (309, 485, 509) rejects the run SNAPSHOT_INVARIANT_FAILED; page 09 section 2.2 table (58-72) and prompt 06 line 436 do not list it. Rejection is mechanically possible: prompt 06 builds the snapshot before usp_CompleteSourceRun (06 lines 169-176) and usp_RejectSourceRun accepts any code from CAPTURING (02_source_runs.sql 70-80; RejectReasonCode is free varchar, no CHECK list). Page 09 2.2 does not declare its table closed. So what stands is an omission in the rejection-code lists, not two opposite behaviors: stage 12 is explicit and builds the check.
- related: P07-12, P07-18, P08-21, P09-02, P11-16, P13-06, P15-13, R07a-V01, SJ-05, X-RC-20

<a id="x-rc-20"></a>
## X-RC-20 — Prompt 11 raises codes that the 09 section 8 catalog lacks: CONCURRENCY_MODE_UNADMITTED (both jobs quarantined) and the INFO gaps EDGE_TYPE_UNSUPPORTED_ADVISORY, EDGE_NOT_BRIDGEABLE, REWORK_CHILD_NOT_IN_CENSUS, PART_EVENT_KIND_UNKNOWN, PART_REOPEN_WITHOUT_RECEIPT

*editorial — two parts of the build would not fit together (names, fields, codes, formats); something referred to is not there*

- **A** [`prompts/11_PRECEDENCE_REWORK_AND_PARTS.md:636`](../../../../../prompts/11_PRECEDENCE_REWORK_AND_PARTS.md#L636): `` | `CONCURRENCY_SEMANTICS_UNRESOLVED`, `CONCURRENCY_MODE_UNADMITTED` | both jobs QUARANTINED | R11.7 (live OD-07 / bad mode) | ``
- **B** [`docs/reference/09_DATA_SOURCES.md`](../../../../../docs/reference/09_DATA_SOURCES.md): *(not there — searched docs/reference/09_DATA_SOURCES.md (grep -n) for CONCURRENCY_MODE_UNADMITTED, EDGE_TYPE_UNSUPPORTED_ADVISORY, EDGE_NOT_BRIDGEABLE, REWORK_CHILD_NOT_IN_CENSUS, PART_EVENT_KIND_UNKNOWN, PART_REOPEN_WITHOUT_RECEIPT: none occurs; the precedence row (line 907) and the Notes row (line 920) of section 8 omit them)*
  - also (A) [`prompts/11_PRECEDENCE_REWORK_AND_PARTS.md:645`](../../../../../prompts/11_PRECEDENCE_REWORK_AND_PARTS.md#L645): `` `EDGE_TYPE_UNSUPPORTED_ADVISORY`, `EDGE_NOT_BRIDGEABLE` ``
  - also (A) [`docs/reference/06_SCHEDULING_CONSTRAINTS.md:142`](../../../../../docs/reference/06_SCHEDULING_CONSTRAINTS.md#L142): `` `CONCURRENCY_MODE_UNADMITTED`. **Proof.** V2 ``
- **What depends on it:** An implementer registering gap codes, scopes and effects from the catalog has no entry for a quarantine code and five INFO gaps that stage 11 writes as ReadinessGap rows; pipeline-status counts by code are incomplete.
- **If the wrong side is built:** A readiness registry built from section 8 lacks scope/effect for one quarantine code and five INFO notes, so stage 11 raises unregistered codes or a registry check rejects them.
- **Recommended reading:** reading A (prompts/11_PRECEDENCE_REWORK_AND_PARTS.md). Prompt 11 builds the graph and page 06 agrees; the catalog should be completed.
- **Smallest correction:** docs/reference/09_DATA_SOURCES.md line 907: add '`CONCURRENCY_MODE_UNADMITTED`' to the precedence row (JOB, BLOCKS_ALL_PLANS, Q); line 920: add '`EDGE_TYPE_UNSUPPORTED_ADVISORY`, `EDGE_NOT_BRIDGEABLE`, `REWORK_CHILD_NOT_IN_CENSUS`, `PART_EVENT_KIND_UNKNOWN`, `PART_REOPEN_WITHOUT_RECEIPT`' to the Notes row.
- **Second reader:** Page 09 section 8 (880-920) is the catalog that focus/data/readiness.py implements (09 line 968) and states job-level codes are stored as ReadinessGap rows and counted. Prompt 11 section 8 (636, 645) raises CONCURRENCY_MODE_UNADMITTED (both jobs quarantined; page 06 line 142 agrees) and INFO gaps EDGE_TYPE_UNSUPPORTED_ADVISORY, EDGE_NOT_BRIDGEABLE, REWORK_CHILD_NOT_IN_CENSUS, PART_EVENT_KIND_UNKNOWN, PART_REOPEN_WITHOUT_RECEIPT; none occurs in page 09. Omission in a registry that claims to hold the codes; no opposite behavior.
- related: P07-12, P07-18, P09-02, P11-14, P11-16, R07a-V01, SJ-05, X-RC-19

<a id="x-rc-21"></a>
## X-RC-21 — Rate-table reasons make an aircraft's cost unknown in the economics rules, but the reason catalog's aircraft row omits them

*editorial — two parts of the build would not fit together (names, fields, codes, formats); third reading: stands; something referred to is not there*

When the owner's stored rate table is missing or disagrees with an aircraft's contract rate, the system marks that aircraft's late cost as unknown. The master list of reason codes leaves out the two reasons used in that case. No dollar figure changes; the list needs the two names added.

- **A** [`docs/reference/09_DATA_SOURCES.md:843-844`](../../../../../docs/reference/09_DATA_SOURCES.md#L843): `` no captured revision → `RATE_TABLE_UNAVAILABLE`; no customer row, ``
- **B** [`docs/reference/09_DATA_SOURCES.md:918`](../../../../../docs/reference/09_DATA_SOURCES.md#L918): `` `DUE_UNKNOWN`, `UNSUPPORTED_CURRENCY`, `DAILY_RATE_INVALID`, `UNSUPPORTED_CURVE` | AIRCRAFT | INFO | — | economics (§4.7, §6.3): the aircraft's cost is unknown (objective status), never zero | ``
  - also (A) [`prompts/14_ECONOMIC_OBJECTIVE.md:493`](../../../../../prompts/14_ECONOMIC_OBJECTIVE.md#L493): `` | `RATE_TABLE_UNAVAILABLE` | no stored rate-table revision active for the scope ``
- **What depends on it:** The economics reason registry built from the catalog would lack two codes that the S07 resolution writes into AircraftEconomics.ReasonCodes; behavior follows section 6.3 and prompt 14.
- **If the wrong side is built:** A reason registry built from §8 lacks two codes that the S07 resolution writes into AircraftEconomics.ReasonCodes.
- **Recommended reading:** reading A (docs/reference/09_DATA_SOURCES.md). 09 §6.3, page 05 (owner of economics), prompt 14 and schema 07 YAML:27 (rank 2) agree; the catalog row is the incomplete side.
- **Smallest correction:** docs/reference/09_DATA_SOURCES.md l.919: after '`UNSUPPORTED_CURVE`' insert ', `RATE_TABLE_UNAVAILABLE`, `RATE_TABLE_MISMATCH`'
- **Second reader:** 09 section 6.3 (843-845), 09 lines 654-655, page 05 lines 33/276, prompt 14 (137-138, 493) and A212 all make a CUSTOMER_MODEL line UNKNOWN with RATE_TABLE_UNAVAILABLE / RATE_TABLE_MISMATCH; the AIRCRAFT economics row of the section 8 catalog (line 919, not 918 as cited) lists the other economics codes but not these two. Omission only; every behavioral source agrees.
- **Third reader:** 09 §6.3 (09:843-845), 09:654-655, prompt 14 (14:137-138, 14:493-494), schema 07 YAML:27 and A212 make a CUSTOMER_MODEL line UNKNOWN with RATE_TABLE_UNAVAILABLE / RATE_TABLE_MISMATCH; the AIRCRAFT economics row of the §8 catalog (09:919; the cited 918 is the adjacent ATTENDANCE_FEED_EMPTY row) omits both. The catalog is where they must be listed. Same difference as R09b-06; matter set to INTERFACE (a code list), since no dollar amount changes.
- related: P07-08, P07-09, P07-10, R09b-06, R09c-03

<a id="x-rc-22"></a>
## X-RC-22 — Rate file with bad rows: exit code 1 in every rate-loader passage, but the general exit-code map (and stage 01's test) says invalid input exits 2

*behavior — two parts of the build would not fit together (names, fields, codes, formats); third reading: stands*

The general rule for every command says a bad input file ends with code 2, and calls the rate tool's 'some aircraft unpriced' result the only exception. The rate tool's own rules, everywhere they appear, say a bad rate file (missing column, bad rate, conflicting rows) ends with code 1 and writes nothing. Nothing changes in the plant or in dollars; only scripts and tests that read the code would disagree.

- **A** [`docs/reference/10_PIPELINE_AND_OPERATIONS.md:162-164`](../../../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#L162): `` **0** ok/completed/served (including honest `unknown` evaluation outcomes); **1** error, blocked or busy; **2** invalid input or ``
- **B** [`docs/reference/09_DATA_SOURCES.md:800`](../../../../../docs/reference/09_DATA_SOURCES.md#L800): `6. Any problem in rules 1–5 → exit **1**, every problem listed, nothing written.`
  - also (A) [`prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md:142-143`](../../../../../prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md#L142): `ok/completed/served, 1 for error/blocked/busy, 2 for invalid, 3 for unavailable.`
  - also (B) [`docs/reference/10_PIPELINE_AND_OPERATIONS.md:176`](../../../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#L176): `a valid partial result, the one exception to the exit map above); **1** input error (missing column, invalid model or rate, conflicting rows; every problem listed, nothing written)`
  - also (B) [`prompts/14_ECONOMIC_OBJECTIVE.md:499-500`](../../../../../prompts/14_ECONOMIC_OBJECTIVE.md#L499): `1 input error (nothing written).`
  - also (B) [`prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md:440`](../../../../../prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md#L440): `| rate loader input | exit 1, nothing written`
- **What depends on it:** The exit code of `focus.cli rates build` / tools/build_economics_rows.py for a missing column, invalid rate or conflicting rows (1 or 2), which the CLI contract test (prompt 01 test_one_json_object_and_exit_codes: invalid inputs exit 2) and the rate-loader tests (prompt 06: RATE_CONFLICT exit 1) assert in opposite ways.
- **If the wrong side is built:** Stage 01's contract test (invalid -> 2) and stage 06's loader tests (RATE_CONFLICT -> 1) assert opposite codes for the same command; one stage's tests fail or the loader is built to the wrong code.
- **Recommended reading:** reading B (docs/reference/09_DATA_SOURCES.md). Page 09 section 6.2 owns the rate loader, and every rate-loader passage (pages 09 and 10's own rates row, prompts 06 and 14) agrees on exit 1; only the 'one exception' wording of page 10 and the general test description of prompt 01 need to name it.
- **Smallest correction:** docs/reference/10_PIPELINE_AND_OPERATIONS.md line 176: 'a valid partial result, the one exception to the exit map above' -> 'a valid partial result; together with exit 1 for input errors, the two exceptions to the exit map above'; prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md line 295: 'exit 0/2/3 respectively' -> 'exit 0/2/3 respectively (except `rates build`, whose input errors exit 1 per 10 §6)'.
- **Second reader:** Page 10 lines 162-164 and prompt 01 line 143 give invalid input exit 2 for every command, and prompt 01 line 295 tests 'each implemented command ... invalid ... exit 2'. Page 10's own rates row (176) calls exit 2 for a partial result 'the one exception to the exit map above' yet in the same cell gives input error exit 1; page 09 line 800, prompt 06 lines 440/469/470 and prompt 14 lines 499-500 all give exit 1. So the row is self-contradictory (two exceptions, not one) and the CLI contract test as written fails for rates build.
- **Third reader:** Page 10 line 162-164 gives invalid input exit 2 for every command and line 176 calls the rates partial result (exit 2) 'the one exception', yet the same cell gives input error exit 1; page 09 line 800, prompt 06 line 440 and prompt 14 lines 499-500 also give exit 1, while prompt 01 line 295 tests 'invalid -> exit 2' for each implemented command (rates build is implemented from stage 06 on, so the test then covers it). Two exceptions exist where the page names one; the test and the loader tests assert opposite codes. Agree with the second reader.
- related: P30-06, R13c-07, X-CLI-13, X-RC-23

<a id="x-rc-23"></a>
## X-RC-23 — Source-data lock held by another run: stage 06 exits 3 'unavailable', the general exit map says busy exits 1

*behavior — two parts of the build would not fit together (names, fields, codes, formats); third reading: stands*

When one data-capture run finds another already running for the same scope, one place says the command should report 'unavailable' (as if the database were down) and the general rule says it should report 'busy'. The automated pipeline treats 'unavailable' as a tolerated failure in some jobs, so the wrong code could hide two captures colliding. Plans and scores are not changed, only how the collision is reported.

- **A** [`docs/reference/10_PIPELINE_AND_OPERATIONS.md:163-164`](../../../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#L163): `**3** unavailable (missing store, credentials or feed).`
- **B** [`prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md:434`](../../../../../prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md#L434): `` | `SOURCE_LOCK_UNAVAILABLE` (51101), `SQL_UNAVAILABLE` | unavailable | exit 3; nothing changed | ``
  - also (A) [`prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md:143`](../../../../../prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md#L143): `1 for error/blocked/busy, 2 for invalid, 3 for unavailable.`
  - also (NEITHER) [`sql/programmability/02_source_runs.sql:23`](../../../../../sql/programmability/02_source_runs.sql#L23): `IF @lock < 0 THROW 51101, 'SOURCE_LOCK_UNAVAILABLE: another acquisition holds the scope lock', 1;`
- **What depends on it:** The exit code of `focus.cli acquire` when another acquisition holds the scope lock (1 busy vs 3 unavailable); the pipeline and CI treat exit 3 as an allowed 'unavailable' failure (page 10 C22) but exit 1 as error/blocked, so a concurrent acquisition is reported differently.
- **If the wrong side is built:** acquire returns 3 for a held lock, which CI and the pipeline read as 'unavailable', hiding contention; stage 01 and stage 06 tests disagree.
- **Recommended reading:** reading A (docs/reference/10_PIPELINE_AND_OPERATIONS.md). Page 10 section 6 (rank 5) defines the exit map for every command and prompt 01 builds it; prompt 06 (rank 7) is corrected; its own head-lock row already uses exit 1.
- **Smallest correction:** prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md line 434: '| `SOURCE_LOCK_UNAVAILABLE` (51101), `SQL_UNAVAILABLE` | unavailable | exit 3; nothing changed |' -> two rows '| `SOURCE_LOCK_UNAVAILABLE` (51101) | busy | exit 1; nothing changed |' and '| `SQL_UNAVAILABLE` | unavailable | exit 3; nothing changed |'.
- **Second reader:** Page 10 lines 163-164 and prompt 01 line 143: busy -> exit 1, exit 3 only for a missing store, credentials or feed. Prompt 06 line 434 puts SOURCE_LOCK_UNAVAILABLE (51101, 'another acquisition holds the scope lock', 02_source_runs.sql line 23) with SQL_UNAVAILABLE at exit 3. Prompt 06 is itself inconsistent: SOURCE_HEAD_LOCK_UNAVAILABLE (51109) exits 1 (line 437). Page 10 line 228/C22 treat exit 3 as an allowed failure, so the two readings report a concurrent acquisition differently.
- **Third reader:** Page 10 lines 162-164 and prompt 01 line 143 put busy at exit 1 and reserve exit 3 for unavailable (missing store, credentials or feed). Prompt 06 line 434 groups SOURCE_LOCK_UNAVAILABLE (51101, 'another acquisition holds the scope lock', sql/programmability/02_source_runs.sql line 23) with SQL_UNAVAILABLE at exit 3. A held lock is busy, not a missing store; prompt 06 itself gives the analogous head-lock code SOURCE_HEAD_LOCK_UNAVAILABLE exit 1 (line 437). No other page assigns this code an exit. Agree with the second reader.
- related: P06-10, P30-06, X-CLI-13, X-RC-22

<a id="x-rc-v01"></a>
## X-RC-V01 — Control-station dates: column note says dataset time zone, the building stage and the time rules say the site's zone

*behavior — changes which plan is produced or accepted; final judgment: stands*

A note on the stored control-station record says station dates become clock times through the time zone configured for the incoming data (UTC in live operation). The stage that builds these records and the time rules both say the plant's own zone is used for every calendar date. Taking the note literally would shift the earliest permitted start on every station by four to five hours in live operation, and the demonstration data would not reveal it.

- **A** [`schema/tables/05_focus_snapshot_work.yaml:619`](../../../../../schema/tables/05_focus_snapshot_work.yaml#L619): `Zone used to turn CS dates into instants (dataset policy); NULL = CS_SOURCE_TIMEZONE_MISSING.`
- **B** [`prompts/10_CALENDARS_SHIFTS_AND_CS_WINDOWS.md:252`](../../../../../prompts/10_CALENDARS_SHIFTS_AND_CS_WINDOWS.md#L252): `` no valid site zone `shift.timezone` → `CS_SOURCE_TIMEZONE_MISSING` ``
  - also (?) [`docs/reference/09_DATA_SOURCES.md:98`](../../../../../docs/reference/09_DATA_SOURCES.md#L98): `` date** in the site zone (policy `shift.timezone` = `America/New_York`), whatever the dataset's datetime zone. ``
  - also (B) [`docs/reference/09_DATA_SOURCES.md:937`](../../../../../docs/reference/09_DATA_SOURCES.md#L937): `Date-only columns were converted with each dataset's zone (UTC live), moving CS floors, part floors, due dates and cert validity by hours`
- **What depends on it:** Which zone stage 10 stores in SourceTimezone and uses to convert CS_OP_LOAD/CS_OP_UNLOAD into UTC floors and due proxies: the cs_windows dataset zone from the timezone map (UTC in live) or the site zone; CS floors and due instants move by hours, changing placement and cost of delay.
- **If the wrong side is built:** Live control-station floors computed at UTC midnight instead of local midnight: work placed up to five hours before the authorized start, SourceTimezone stores UTC, and the DC-03 regression returns without any fixture test failing.
- **Recommended reading:** reading B (prompts/10_CALENDARS_SHIFTS_AND_CS_WINDOWS.md). docs/reference/09_DATA_SOURCES.md section 2.4 with DC-03 (the page that owns time rules) and prompt 10, the stage that builds the facts; the schema text is free prose that contradicts its own neighbouring lines 622/626, so it carries no deciding weight here.
- **Smallest correction:** schema/tables/05_focus_snapshot_work.yaml line 619: 'Zone used to turn CS dates into instants (dataset policy); NULL = CS_SOURCE_TIMEZONE_MISSING.' -> 'Site zone (policy shift.timezone) used to turn CS dates into instants, never the dataset zone (09 section 2.4, DC-03); NULL = CS_SOURCE_TIMEZONE_MISSING.' Then regenerate (one correction serves Y05-02, P10-02 and this group).
- **Second reader:** Same object, same moment (stage 10 CS fact build). YAML 05_focus_snapshot_work.yaml:619 (and generated docs/sql/05_focus_snapshot_work.md:633) says the zone for CS dates is the 'dataset policy', i.e. the cs_windows zone from FOCUS_SOURCE_TIMEZONE_MAP_JSON (UTC in live per 09 §2.4 line 93-94). Page 09 §2.4 lines 96-101 and DC-03 (line 937) say every date-only column incl. CS_OP_LOAD/CS_OP_UNLOAD is a site-local date in shift.timezone 'whatever the dataset's datetime zone'; prompt 10 lines 186-187 (SourceTimezone <- the site zone) and 252 agree. In live runs the two readings differ (UTC vs America/New_York), shifting EarliestUtc/DueUtc by 4-5 hours; in fixture runs both are New_York so fixtures would not catch it. 04_DECISIONS_AND_LESSONS.md does not address it. The YAML is only a column description (type, nullability, constraints are identical either way), but an implementer following the schema authority could store/use the dataset zone - exactly the first-build bug DC-03 records.
- **Final judgment:** Identical to group Y05-02, reported from the prompt-10 side: schema/tables/05_focus_snapshot_work.yaml:619 ('dataset policy') against prompts/10 R10.15 line 252 and lines 186-187 (site zone shift.timezone) and docs/reference/09_DATA_SOURCES.md:96-101, 937 (DC-03). Same column, same stage, same moment; only live runs differ (dataset map = UTC). Nothing in 04_DECISIONS bears on it. The due instant itself is already stated in shift.timezone on line 626 of the same table, so what the wrong reading moves is chiefly the earliest-start floor; I therefore file it under PLAN, not MONEY.
- related: P10-02, Y05-02

## Reports folded into another entry

- X-RC-01 — Dispatch recheck reason codes: page 07 section 10 lists CREW_SIZE_CHANGED, SYNTHETIC_RESOURCE, CERT_NOT_HELD and DUTY_CONFLICT for prompt 19, but prompt 19, page 06 G31 and the DispatchCheck YAML use  → see [P08-V01](P08.md#p08-v01)
- X-RC-02 — The reopened-shortage gap code is PART_SHORTAGE_REOPENED in the 09 section 8 catalog but SHORTAGE_REOPENED in prompt 11 (which says to use its own codes in code and data), page 06, prompts 18/19 and t → see [P11-12](P11.md#p11-12)
- X-RC-06 — Workforce conflicts: the 09 section 8 catalog makes ASSIGNMENT_CONFLICT, ROSTER_CONFLICT and ROSTER_ASSIGNMENT_MISMATCH the PERSON gap codes, while page 07, prompt 07 and the workforce YAML raise one  → see [P07-08](P07.md#p07-08)
- X-RC-07 — Effect of the workforce-conflict gap: BLOCKS_EXECUTABLE in the 09 section 8 catalog but INFO in prompt 07's failure table → see [P07-08](P07.md#p07-08)
- X-RC-08 — ROSTER_TEAM_MISSING is a PERSON gap with effect BLOCKS_EXECUTABLE in the 09 section 8 catalog, but an INFO workforce note (SnapshotWorkforceNote) in page 07, prompt 07 and the workforce YAML → see [P07-09](P07.md#p07-09)
- X-RC-09 — The 09 section 8 gap catalog lacks gap codes that page 07 and prompt 07 raise as ReadinessGap rows: ASSIGNMENT_FEED_EMPTY (BLOCKS_EXECUTABLE) and TEAM_INFERENCE_STALE (INFO) → see [P07-12](P07.md#p07-12)
- X-RC-10 — DURATION_SQL_PARITY_DRIFT is a readiness gap with effect BLOCKS_RUN (CI/fixture) in prompt 09, but the 09 section 8 gap catalog lacks it and lists no BLOCKS_RUN gap at all → see [P09-02](P09.md#p09-02)
- X-RC-12 — IDEMPOTENCY_CONFLICT on source acquisition: page 09 section 2.2 lists it as a run rejection code (run REJECTED with RejectReasonCode), while prompt 06 says it writes nothing and exits 2 (invalid input → see [P06-10](P06.md#p06-10)
- X-RC-13 — SourceRun.RejectReasonCode YAML examples SCHEMA_DRIFT and CS_RUN_MISMATCH are not rejection codes in page 09 section 2.2 or prompt 06 (SCHEMA_DRIFT is the inner capture code of MANDATORY_DATASET_FAILE → see [Q02-03](Q02.md#q02-03)
- X-RC-14 — A command budget above the configured maximum is refused with 422 INVALID_BODY in page 11 and prompt 03, but with 422 BUDGET_TOO_LARGE in prompt 20, page 10 and the policy registry; BUDGET_TOO_LARGE i → see [Y03-20](Y03.md#y03-20)
- X-RC-16 — The error-number range table in docs/sql/00_SCHEMA_GUIDE.md marks 51700–51799 as reserved, but the analytics procedures throw 51701–51703, the generated S13 lifecycle triggers throw 51750–51755 and sc → see [P04-13](P04.md#p04-13)
