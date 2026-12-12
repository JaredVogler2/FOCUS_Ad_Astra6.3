# Specification conflicts — the complete register

> **Status: complete (2026-12-12).** Requested by the owner on 2026-12-04 (decision A-07: pause the build, full report first). Checked against specification commit `d6ba4aaa7509`. No specification file has been edited and no application code has been written; stage 01 starts when the owner releases the build.

## 1. The result on one page

- **865 differences** are in the register: 684 confirmed, 181 confirmed in part. 1478 reports were filed in all; 550 repeated a difference already reported. The [63 refuted groups](spec_conflicts/REFUTED.md) cover 65 reports.
- **10 need the owner's decision** — nothing of higher authority in the specification settles them (section 2).
- **601 change what would be built** and are settled by the specification's own order of authority (section 3); **254 are editorial** — names, counts, references (section 5).
- **83 gates or tests cannot pass as written** (section 4).
- **110 are between two normative reference pages** — the case for which the repository rule says "report both (file and line) and stop": [`spec_conflicts/REFERENCE_PAGES.md`](spec_conflicts/REFERENCE_PAGES.md).
- Every difference was read twice: the reader who found it, and a second reader who tried to refute it. **536 differences were then judged a third time** by a final judge who had both earlier readings and re-opened the cited files — 481 of the 481 that need the owner, were disputed between readers, or change a plan, a score, a dollar figure, access or stored history.
- **369 more were read a third time** by a third reader working to the final judge's instructions: 173 differences that change an interface or other build detail, 156 editorial ones, and 40 findings the second reader had refuted, which the third reader also found not to stand. Where the third reader disagreed with the second, the difference went to the final judge and is counted above.
- The tool checked quoted passages against the files. The rendered citations correct one-line offsets. Claims of absence rely on reader checks.
- Proposed corrections, by file and line: [`spec_conflicts/CORRECTIONS.md`](spec_conflicts/CORRECTIONS.md). Nothing has been changed in the specification.

| What the difference affects | needs the owner | changes the build | editorial | total |
| --- | ---: | ---: | ---: | ---: |
| changes which plan is produced or accepted | 4 | 62 | 6 | 72 |
| changes a score, a grade or a ranking | 0 | 35 | 9 | 44 |
| changes a dollar figure | 0 | 11 | 1 | 12 |
| changes who may see or do something | 2 | 49 | 6 | 57 |
| changes what is stored, kept or may be altered | 4 | 114 | 8 | 126 |
| two parts of the build would not fit together (names, fields, codes, formats) | 0 | 327 | 74 | 401 |
| other effects or no operational change | 0 | 3 | 150 | 153 |
| **all** | **10** | **601** | **254** | **865** |

Files most often cited on a side proposed for correction. The [file index](spec_conflicts/CORRECTIONS.md) also counts references in correction text, including verification commands.

| file | direct entries |
| --- | ---: |
| [`docs/reference/10_PIPELINE_AND_OPERATIONS.md`](spec_conflicts/corrections/docs_reference_10_PIPELINE_AND_OPERATIONS_md.md) | 40 |
| [`docs/reference/03_POLICY_REGISTRY.md`](spec_conflicts/corrections/docs_reference_03_POLICY_REGISTRY_md.md) | 35 |
| [`docs/reference/09_DATA_SOURCES.md`](spec_conflicts/corrections/docs_reference_09_DATA_SOURCES_md.md) | 35 |
| [`docs/reference/11_UI_AND_API.md`](spec_conflicts/corrections/docs_reference_11_UI_AND_API_md.md) | 31 |
| [`prompts/20_PRESHIFT_PIPELINE.md`](spec_conflicts/corrections/prompts_20_PRESHIFT_PIPELINE_md.md) | 29 |
| [`prompts/02_CANONICAL_DOMAIN.md`](spec_conflicts/corrections/prompts_02_CANONICAL_DOMAIN_md.md) | 27 |
| [`prompts/03_RUNTIME_HOST_AND_SECURITY.md`](spec_conflicts/corrections/prompts_03_RUNTIME_HOST_AND_SECURITY_md.md) | 27 |
| [`docs/reference/12_GRIDIRON.md`](spec_conflicts/corrections/docs_reference_12_GRIDIRON_md.md) | 25 |
| [`prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md`](spec_conflicts/corrections/prompts_01_PROGRAM_SETUP_AND_POLICY_REGISTRY_md.md) | 24 |
| [`prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md`](spec_conflicts/corrections/prompts_06_SOURCE_RUNS_AND_SNAPSHOTS_md.md) | 23 |
| [`docs/reference/13_ACCEPTANCE_CATALOG.md`](spec_conflicts/corrections/docs_reference_13_ACCEPTANCE_CATALOG_md.md) | 22 |
| [`prompts/15_WHOLE_FLEET_SCHEDULER.md`](spec_conflicts/corrections/prompts_15_WHOLE_FLEET_SCHEDULER_md.md) | 22 |
| [`prompts/19_PUBLICATION_AND_DISPATCH.md`](spec_conflicts/corrections/prompts_19_PUBLICATION_AND_DISPATCH_md.md) | 21 |
| [`schema/tables/14_gridiron.yaml`](spec_conflicts/corrections/schema_tables_14_gridiron_yaml.md) | 21 |
| [`prompts/11_PRECEDENCE_REWORK_AND_PARTS.md`](spec_conflicts/corrections/prompts_11_PRECEDENCE_REWORK_AND_PARTS_md.md) | 20 |

### What this means for the build

- **The build stays paused** until the owner releases it (decision A-07). Nothing in this register has been applied to the specification.
- **To correct the specification first:** answer the 10 questions in section 2, then work through [`spec_conflicts/CORRECTIONS.md`](spec_conflicts/CORRECTIONS.md), which lists every proposed correction under the file that would change, in line order, with the wording. After the edits, `python3 spec_conflicts/tools/sc.py recheck` reports which recorded passages no longer stand at their lines, that is, which entries have been closed or need another look.
- **To release the build without correcting first:** each stage follows the recommended reading of every difference that touches it and, for the questions in section 2, the default in the last column; each is recorded in `DECISIONS.md` as a default, not as a decision. A stage whose gate cannot pass as written (section 4) stops and reports rather than weakening the gate.
- **Where the weight is:** 281 of the 865 differences change a plan, a score, a dollar figure, access or stored history, or wait for the owner. 327 affect interfaces and 3 affect other build details. 254 are editorial.
- [Owner decisions and build release](OWNER_REVIEW.md) brings together the register, the brief and the economics addendum.
- [15-minute timing review](OPTIMIZER_TIMING_REVIEW.md) separates independent plan validation from publication and lists the measurements needed before making a performance claim.
- [End-to-end performance](END_TO_END_PERFORMANCE.md) covers isolated SQL measurements and scheduling counterexamples. [Performance grading](PERFORMANCE_GRADING.md) distinguishes current scoring rules from proposed intraday collection.
- **When applying corrections**, make each shared edit once. Quote YAML text containing a colon followed by a space. After a schema edit, run `python3 tools/schema_tool.py check` and `python3 tools/schema_tool.py generate`. Regenerate SQL and the data dictionary from the schema.

## 2. Decisions needed from the owner (10)

Each row is one question. Both readings with file and line, what depends on the choice and the reasoning are behind
the id, in [`spec_conflicts/OWNER_DECISIONS.md`](spec_conflicts/OWNER_DECISIONS.md). Until a question is answered the build
does what the last column says — the reading that withholds rather than guesses — and records it as a default,
not as a decision.

### 2.1 Decisions about how the plan, the scores, the money, access and the records work (7)

Only the owner can answer these: the answer changes what the plant sees or what is kept.

| id | affects | question | recommended | until decided, the build would |
| --- | --- | --- | --- | --- |
| [P09-02](spec_conflicts/OWNER_DECISIONS.md#p09-02) | plan | In live operation, when the database's own recomputation of the rework duration statistics disagrees with the planner's exact figures for a data load, should the system (a) refuse to adopt that data load - planning continues from the previous load and an alert is raised; (b) adopt the load but withhold executable (floor-ready) plans and publish forecasts only; or (c) adopt the load, plan normally and only report the mismatch? | neither as written | (a) in every mode: a data load whose check finds a mismatch is not adopted - the previous load stays current, the step fails with an alert, and the demonstration and CI checks fail. It withholds plans rather than guessing and is the only reading the installed database procedures allow without change; P09-01 writes exactly this into the instructions and marks it, for live operation, as the default until this question is answered. |
| [P09-08](spec_conflicts/OWNER_DECISIONS.md#p09-08) | plan | When a job's flow standard has empty, zero or negative flow minutes but a valid crew size, should the system (a) block the job in every case, including a job already in progress and NC/PU/CI rework whose duration comes from elsewhere, or (b) block it only when the job's duration actually comes from the flow minutes (a normal, not-yet-started job), and plan in-progress and rework jobs normally? | neither as written | (a) block the job in every case (reason STANDARD_INVALID) until the owner answers: this withholds work rather than planning on a partly invalid standard. |
| [P10-08](spec_conflicts/OWNER_DECISIONS.md#p10-08) | plan | In live operation, when the control-station date feed holds a second active load for an aircraft beside the one the loader declared: (a) reject the whole data run, so no new plan is produced for any aircraft until the feed is fixed, or (b) accept the run and hold back only the jobs of the affected station on that aircraft (and treat that aircraft's due date as unknown if its last station is affected)? | neither as written | (a) Reject the whole run (CS_GENERATION_MISMATCH), exactly as the rejection rule is written; the station-level block remains for runs without a loader receipt (the demonstration data). This is the reading that withholds every plan rather than guessing which load is right. |
| [Y01-04](spec_conflicts/OWNER_DECISIONS.md#y01-04) | plan | When the certification feed holds an older active record and a newer expired, revoked, suspended or inactive record for the same mechanic and certificate, is the mechanic qualified for a job that falls inside the older record's dates? (a) Yes - every record stands on its own and any active record whose dates cover the job counts; or (b) No - the most recent record decides, so a newer non-active record cancels the older active one. | neither as written | (b), the cautious reading, until the owner answers: a mechanic is not counted as holding a certificate when a record for the same certificate with a later certification date carries a non-active status (expired, revoked, suspended, inactive or unknown); where no such newer record exists, the any-active-record rule of the eligibility page applies unchanged. Engine, validator, dispatch and the stored reason use this one rule. |
| [R12c-12](spec_conflicts/OWNER_DECISIONS.md#r12c-12) | access | When personal player cards are switched on for a live league (OD-19), which do you want: (a) the web server may hold the identity key, so a person can open their own card and team leads see their team's cards; or (b) the key stays only in the background worker, so the web server can never link a signed-in person to a player - team leads still see their team's cards, and a person's own-card view stays unavailable until a separately approved way to recognise the person is specified? | neither as written | (b): the key is never given to a web process; in live mode every player endpoint answers blocked PLAYER_CARDS_DISABLED (as it does today while OD-19 is open); fixture mode uses the built-in demo key so the demo own-card view works. |
| [Q08-02](spec_conflicts/OWNER_DECISIONS.md#q08-02) | access | When a person in a personal league asks for their game evidence to be erased: (a) only the work-derived ratings and receipts are removed, and their generated call sign stays on past lineups, plays and box scores; or (b) the call sign is also replaced with a fresh generated one, so past games no longer show the name colleagues knew? | neither as written | (a): the installed behaviour - the erase routine removes the person's ratings, attributes, position fits and receipts and leaves the generated call sign unchanged. No real person is affected meanwhile, because a personal league cannot be created while OD-19 is open. |
| [R10-10](spec_conflicts/OWNER_DECISIONS.md#r10-10) | stored history | Must the retention job be able to keep records that are under a legal hold? (a) Yes - a hold list is added to the retention command and to every deletion routine, and listed records are never deleted; or (b) No - the sentence about legal holds is removed and retention deletes exactly what was already approved (display caches, and per-job scoring evidence after 90 days). | neither as written | (b) until answered: no legal-hold option is built (it exists in no command list, procedure or build stage), the sentence is treated as not in force, and deletion stays limited to what the owner already approved in D-24 and D-25. |

### 2.2 Choices about the specification and its demonstration data (3)

Two places of equal authority say different things and either would work, as long as one is chosen. The build proposes the reading in the last column and proceeds on it unless told otherwise.

| id | affects | question | recommended | until decided, the build would |
| --- | --- | --- | --- | --- |
| [R12c-11](spec_conflicts/OWNER_DECISIONS.md#r12c-11) | stored history | For the demonstration league only, how should the named test key be turned into key bytes: (a) keep the 32-byte rule everywhere and use the SHA-256 digest of the text TEST-GRIDIRON-IDENTITY as the demo key, or (b) exempt the demonstration from the length rule and use the 22 characters of the name as the key (still refused in live operation)? | neither as written | (a): the demo key is the 32-byte SHA-256 digest of the ASCII text TEST-GRIDIRON-IDENTITY, used only in fixture mode when FOCUS_GRIDIRON_IDENTITY_KEY_REF is unset, and refused in live mode; the 32-byte rule of the settings page stays unchanged. |
| [Y06-02](spec_conflicts/OWNER_DECISIONS.md#y06-02) | stored history | When two jobs need exactly the same certificates but under different approvals or sources, should the system (a) store a separate requirement record for each distinct combination of certificates plus source and approval, so every approval stays traceable on the record, or (b) keep one shared record per certificate combination and store each job's source and approval reference with the job instead? | neither as written | (a): the bundle identifier is computed from the certificate groups together with their source, alternative-group id and approval reference, so records are shared only when all of these are identical. No table changes; only the identifier recipe changes in three places. |
| [Y07-06](spec_conflicts/OWNER_DECISIONS.md#y07-06) | stored history | When the system cannot price an aircraft, what should the permanent plan record keep as the reason? (a) the precise cause, exactly as the step that works it out records it (one of sixteen; the place that stores it has to be made a little wider; a screen can still group causes under broad headings), or (b) one of six broad headings (then the specification must also say which heading each of the sixteen causes falls under, which it does not say today). | as written in schema/tables/07_focus_snapshot_economics.yaml | (a): the precise cause is stored in the plan record and no translation into headings is invented. This is also the recommended reading. |

### Settled without a question, but shown to the owner (2)

No question is asked on these: the specification's own order of authority settles them, and the entries say how.
They are shown here because the correction removes or changes something that the specification labels as set by
hand, or because the judge who ruled asked that the owner be shown it.

| id | what the correction does | why it is shown |
| --- | --- | --- |
| [Q06-05](spec_conflicts/detail/Q06.md#q06-05) | Removes the policy key `retention.minimum_keep_days` (30 days) from the registry page and the policy bundle. | The policy defaults to 14 days for eligible snapshot working copies. The installed procedure takes `@KeepDays` with a seven-day minimum. The 30-day key has no reader. A higher floor would require a new rule. |
| [P05-22](spec_conflicts/detail/P05.md#p05-22) | Withhold a SQL batch of in-progress work when the published count differs after filtering out late rows. Fixture files only filter the late rows. | No passage states it. The ruling takes it from the owner's standing instruction to prefer, where a data rule is ambiguous, the reading that withholds work (page 04, section 0.2) and from lesson L-31. The judge names another reading with support in the text: count the batch before the filter and hold out only the late jobs, which would still plan the other in-progress jobs. The choice changes what is planned in live operation on a day when the feed runs ahead of the cut, and the judge wrote that it could be put to the owner. |

Questions that a reader or an earlier ruling wanted to put to the owner, and that the ruling now in force settles from
the specification, are listed at the end of [`spec_conflicts/OWNER_DECISIONS.md`](spec_conflicts/OWNER_DECISIONS.md), so
that the owner can overrule any of them.

## 3. Differences that change the build, settled by the order of authority (601)

The recommended reading follows the order: dated owner decisions; the schema; the SQL procedures and their tests;
the policy bundles; the reference pages; the acceptance catalog; the stage prompts. One page per kind of effect:

| what the difference affects | differences | with a final judgment | with a third reading | list |
| --- | ---: | ---: | ---: | --- |
| changes which plan is produced or accepted | 62 | 62 | 0 | [`spec_conflicts/BEHAVIOR_PLAN.md`](spec_conflicts/BEHAVIOR_PLAN.md) |
| changes a score, a grade or a ranking | 35 | 35 | 0 | [`spec_conflicts/BEHAVIOR_SCORE.md`](spec_conflicts/BEHAVIOR_SCORE.md) |
| changes a dollar figure | 11 | 11 | 0 | [`spec_conflicts/BEHAVIOR_MONEY.md`](spec_conflicts/BEHAVIOR_MONEY.md) |
| changes who may see or do something | 49 | 49 | 0 | [`spec_conflicts/BEHAVIOR_ACCESS.md`](spec_conflicts/BEHAVIOR_ACCESS.md) |
| changes what is stored, kept or may be altered | 114 | 114 | 0 | [`spec_conflicts/BEHAVIOR_HISTORY.md`](spec_conflicts/BEHAVIOR_HISTORY.md) |
| two parts of the build would not fit together (names, fields, codes, formats) | 327 | 155 | 172 | [`spec_conflicts/BEHAVIOR_INTERFACE.md`](spec_conflicts/BEHAVIOR_INTERFACE.md) |
| other effects or no operational change | 3 | 2 | 1 | [`spec_conflicts/BEHAVIOR_NONE.md`](spec_conflicts/BEHAVIOR_NONE.md) |

"Changes the build" means that an implementer who follows one passage builds something observably different from one who follows the other: a computed value, a stored column, an id or hash, a name other code depends on, a refusal or reason code, or what a test expects. Where a recommendation goes against the literal order of authority (for example a schema description that the installed SQL contradicts), the entry says so and gives the reason.

## 4. Gates and tests that cannot pass as written (83)

A stage whose gate cannot pass cannot be closed as its prompt is written. The list with the correction for each:
[`spec_conflicts/CANNOT_PASS.md`](spec_conflicts/CANNOT_PASS.md). By stage:

| stage | cannot pass | entries |
| --- | ---: | --- |
| 01 | 3 | [X-MOD-14](spec_conflicts/detail/X-MOD.md#x-mod-14), [WB-01](spec_conflicts/detail/WB.md#wb-01), [WB-34](spec_conflicts/detail/WB.md#wb-34) |
| 02 | 2 | [SJ-07](spec_conflicts/detail/SJ.md#sj-07), [Q05-09](spec_conflicts/detail/Q05.md#q05-09) |
| 03 | 2 | [P03-22](spec_conflicts/detail/P03.md#p03-22), [P03-25](spec_conflicts/detail/P03.md#p03-25) |
| 04 | 6 | [P04-07](spec_conflicts/detail/P04.md#p04-07), [P04-16](spec_conflicts/detail/P04.md#p04-16), [R03-08](spec_conflicts/detail/R03.md#r03-08), [R10-26](spec_conflicts/detail/R10.md#r10-26), [Q90-08](spec_conflicts/detail/Q90.md#q90-08), [Y09-05](spec_conflicts/detail/Y09.md#y09-05) |
| 05 | 2 | [P05-16](spec_conflicts/detail/P05.md#p05-16), [Q02-07](spec_conflicts/detail/Q02.md#q02-07) |
| 06 | 3 | [SO-02](spec_conflicts/detail/SO.md#so-02), [P06-12](spec_conflicts/detail/P06.md#p06-12), [Y02-09](spec_conflicts/detail/Y02.md#y02-09) |
| 07 | 1 | [P07-07](spec_conflicts/detail/P07.md#p07-07) |
| 08 | 2 | [P08-06](spec_conflicts/detail/P08.md#p08-06), [Y06-02](spec_conflicts/detail/Y06.md#y06-02) |
| 09 | 2 | [P09-01](spec_conflicts/detail/P09.md#p09-01), [Y02-10](spec_conflicts/detail/Y02.md#y02-10) |
| 10 | 1 | [P10-03](spec_conflicts/detail/P10.md#p10-03) |
| 11 | 2 | [P11-01](spec_conflicts/detail/P11.md#p11-01), [P11-21](spec_conflicts/detail/P11.md#p11-21) |
| 12 | 1 | [P12-09](spec_conflicts/detail/P12.md#p12-09) |
| 13 | 3 | [P13-01](spec_conflicts/detail/P13.md#p13-01), [P13-02](spec_conflicts/detail/P13.md#p13-02), [P13-03](spec_conflicts/detail/P13.md#p13-03) |
| 14 | 3 | [P14-12](spec_conflicts/detail/P14.md#p14-12), [P14-13](spec_conflicts/detail/P14.md#p14-13), [R14-07](spec_conflicts/detail/R14.md#r14-07) |
| 15 | 2 | [P15-20](spec_conflicts/detail/P15.md#p15-20), [P15-25](spec_conflicts/detail/P15.md#p15-25) |
| 16 | 2 | [P16-01](spec_conflicts/detail/P16.md#p16-01), [P16-11](spec_conflicts/detail/P16.md#p16-11) |
| 18 | 4 | [SM-01](spec_conflicts/detail/SM.md#sm-01), [P18-06](spec_conflicts/detail/P18.md#p18-06), [P18-10](spec_conflicts/detail/P18.md#p18-10), [P18-12](spec_conflicts/detail/P18.md#p18-12) |
| 19 | 4 | [SL-01](spec_conflicts/detail/SL.md#sl-01), [P19-02](spec_conflicts/detail/P19.md#p19-02), [P19-11](spec_conflicts/detail/P19.md#p19-11), [Q03-03](spec_conflicts/detail/Q03.md#q03-03) |
| 20 | 8 | [P20-01](spec_conflicts/detail/P20.md#p20-01), [P20-02](spec_conflicts/detail/P20.md#p20-02), [P20-03](spec_conflicts/detail/P20.md#p20-03), [X-CLI-07](spec_conflicts/detail/X-CLI.md#x-cli-07), [R10-01](spec_conflicts/detail/R10.md#r10-01), [R10-03](spec_conflicts/detail/R10.md#r10-03), [R13b-01](spec_conflicts/detail/R13b.md#r13b-01), [Q03-04](spec_conflicts/detail/Q03.md#q03-04) |
| 21 | 2 | [R11a-01](spec_conflicts/detail/R11a.md#r11a-01), [Y12-01](spec_conflicts/detail/Y12.md#y12-01) |
| 22 | 5 | [P22-01](spec_conflicts/detail/P22.md#p22-01), [P22-10](spec_conflicts/detail/P22.md#p22-10), [P22-11](spec_conflicts/detail/P22.md#p22-11), [P22-12](spec_conflicts/detail/P22.md#p22-12), [Y12-08](spec_conflicts/detail/Y12.md#y12-08) |
| 23 | 1 | [P23-02](spec_conflicts/detail/P23.md#p23-02) |
| 24 | 1 | [P24-12](spec_conflicts/detail/P24.md#p24-12) |
| 25 | 4 | [SP-01](spec_conflicts/detail/SP.md#sp-01), [P25-02](spec_conflicts/detail/P25.md#p25-02), [P25-19](spec_conflicts/detail/P25.md#p25-19), [Q08-08](spec_conflicts/detail/Q08.md#q08-08) |
| 26 | 5 | [P26-02](spec_conflicts/detail/P26.md#p26-02), [P26-11](spec_conflicts/detail/P26.md#p26-11), [P26-12](spec_conflicts/detail/P26.md#p26-12), [Y12-04](spec_conflicts/detail/Y12.md#y12-04), [Y12-14](spec_conflicts/detail/Y12.md#y12-14) |
| 27 | 2 | [SK-02](spec_conflicts/detail/SK.md#sk-02), [P27-01](spec_conflicts/detail/P27.md#p27-01) |
| 28 | 3 | [P28-01](spec_conflicts/detail/P28.md#p28-01), [P28-05](spec_conflicts/detail/P28.md#p28-05), [P28-12](spec_conflicts/detail/P28.md#p28-12) |
| 29 | 3 | [P29-04](spec_conflicts/detail/P29.md#p29-04), [X-API-20](spec_conflicts/detail/X-API.md#x-api-20), [Q06-11](spec_conflicts/detail/Q06.md#q06-11) |
| 30 | 2 | [P30-11](spec_conflicts/detail/P30.md#p30-11), [R16-03](spec_conflicts/detail/R16.md#r16-03) |
| 31 | 2 | [P31-02](spec_conflicts/detail/P31.md#p31-02), [X-ACC2-06](spec_conflicts/detail/X-ACC2.md#x-acc2-06) |

## 5. Editorial differences (254)

Names, counts, section numbers and references that disagree without changing what is built:
[`spec_conflicts/EDITORIAL.md`](spec_conflicts/EDITORIAL.md).

## 6. What was checked

**How the check was done.** The specification was cut into 104 units, so that every file was read in full by a reader with one question: 32 stage prompts, each checked against everything it names (`P00`–`P31`); 25 reference pages or parts of pages (`R…`); 10 schema files (`Y…`); 8 units of hand-written SQL and its tests (`Q…`); 11 censuses, each following one kind of name or number through every file (`X-…`: settings, policy keys, CLI commands, reason codes, API operations, acceptance ids, decision ids, numbers, module names, test names, fixtures); and 18 smaller units (the repository's own tools and CI, the first cross-check of 2026-12-04 re-established with exact quotes, the parts three censuses had reported as not reached, and the differences found along the way).

1. **First reading.** A reader recorded each difference with quotations or an explicit claim of absence. A program checked quotations within one line of the cited ranges. The render resolves these offsets. 1478 reports were recorded.
2. **Second reading.** A second reader tried to refute each report by opening the files again: 1175 were confirmed, 243 confirmed in part and 60 refuted. 27 of the reports were added by second readers themselves.
3. **Folding.** Reports that cite the same two passages are one difference. A further 305 sets of reports were folded because a judge, a third reader or a checker found them to be the same difference, and 8 reports were kept apart because one of them found they were not. That leaves 865 differences that stand and 63 groups that do not.
4. **Final judgment.** 559 differences and refuted groups were ruled on by a final judge given both earlier readings and told to re-open the files and overturn where warranted: every difference a second reader said needs the owner, every one the readers disagreed on, every one that changes a plan, a score, a dollar figure, access or stored history, random samples of the rest (5% of the standing ones, 20% of the refuted ones), and every one on which the third reader disagreed with the second.
5. **Third reading.** The other 369 differences and refuted groups were read a third time, by a reader of the first kind working to the final judge's instructions. In all, the third reader ruled on 529 and disagreed with the second reader on 74 (14%); each of those went to the final judge, who sided with the third reader in 32, with the second in 5 and with neither in 37.
6. **Completeness.** Readers and judges often mention a difference in their closing notes without recording it. The original 670 closing notes were read again, in 8 passes: 290 mentions. Of the resulting dispositions, 203 were already in the register, 57 were not differences when checked against the files, and 32 were real and missing; those were recorded and went through the same readings (units `SJ`, `SK`, `SL`, `SM`, `SN`, `SO` and `SP`). The passes found 12, 5, 2, 3, 1, 7, 2 and 0 new differences in turn. The historical categories overlap. They total 292 for 290 mentions because some SK items cover several issues. One further difference (`SL-03`) was named by the second and third readers of unit `SL` in their own notes; it was recorded with checked quotes and read the same way. The final three passes account for 140 notes in aggregate. Their individual counts could not be verified. The [review after SQ](spec_conflicts/out/consistency/POST_SQ.md) found no additional difference in the available notes. A separate timing check added `SR-01`. A focused performance review added two qualification and search findings in `SS` and four SQL and source findings in `ST`. These are separate from the historical mentions.
7. **Consistency.** Rulings are made one packet at a time, so two rulings can be right alone and wrong together. Three kinds of checks covered folded reports, letter choices and edits across differences. Each disagreement went back for judgment.
   - **Inside one difference.** 146 folded differences carried several rulings written apart. In 95 the rulings decide alike; 48 received one reconciling ruling (47 rulings: 42 by a final judge, 5 by a third reader); 3 reports turned out to be a different difference and were split off.
   - **The recommended side against the entry's own text** (does "A" point at the passage the reasoning says is right?). 741 entries were read; 3 were reported and corrected. After each reconciliation the entries it had changed were read again (127, then 29); none was reported.
   - **Across differences.** What the judges had asked to be kept in agreement (145 cases), and every proposed correction against every other correction of the same file (105 pages, one per file). The first round found 289 collisions and 112 cases to reconcile, which form 57 families of linked differences. A final judge ruled on 31 families (every family in which a difference waits for the owner, changes a plan, a score, a dollar figure, access or stored history, or in which two or more differences carry a final ruling); a third reader bound by the family's one final ruling on 18; a third reader on 8. In five cases the bound reader found that the final ruling itself had to change, and a final judge ruled on them. 151 rulings were rewritten in that round, and 149 differences changed.
   - **Confirming round.** The register as it stood after those rulings was checked again from the start. Of 246 cases (every first-round case, every first-round set of shared edits that touched a changed difference, and what the reconciling judges had asked for in their notes) 104 agree, 137 are shared or repeated edits that are marked in the entries, and 5 still disagreed. The per-file check, run afresh over all 106 pages, reported 195 collisions: 22 pairs of corrections that cannot stand together, 104 edits of the same lines that have to be made as one, and 69 repeats of one edit under two ids. The 21 cases that disagreed (18 families) went to judges again: 21 rulings by final judges (one of them on a case that a bound reader had sent on) and 5 by third readers; 26 differences changed.
   - **Closing check.** Those 26 differences and the 9 recorded after the per-file check were checked once more, in 90 cases: every case of the confirming round that had gone to a judge, every set of shared or repeated edits that touches one of the 35, each new entry against the entries that edit the same or neighbouring lines, and what the judges of the second reconciliation had asked for in their notes. 32 agree, 51 are shared or repeated edits that are marked in the entries, and 7 disagreed. These seven cases span five families. The latest ruling on SM-01 already leaves prompt 18 line 100 to P15-18. The other four families received revised rulings on admission, duration parity, publication checks and weekly close. No third full per-file check was run.
   - **Follow-up checks.** Round 4 covered 27 changed or new entries, including SR-01. The side check covered 26 entries with a letter. Of 41 linked cases, 14 agreed, 17 needed combined edits, 8 repeated an edit and 2 disagreed about the order of propagation and the writer of `graph`. The four affected rulings were revised. Round 5 checked all four letters and six linked cases. Two agreed and four required combined edits. No disagreement remained in this check.
   - **Performance review.** Round 6 checked the letters of all six new entries and five linked cases. Four agreed. One exposed a status rule missing from the proposed qualification shortcut. A judge revised `SS-01` and `Y01-04` together. Round 7 checked their linked case and the one remaining letter. Both checks passed. Apply the shared qualification edit once. Apply the common cleanup edit for `ST-01` and `ST-02` once as well. These two instructions are additional to the historical sets below.
   - **Applying the result.** The final lists mark 153 sets of edits to apply together and 118 possible duplicate sets. Each ruling remains attached to its own report. Apply a repeated edit only once.

**Current final rulings by report ID.** Of 488 ordinary rulings, 366 upheld the report, 99 upheld it in part and 23 rejected it. The recommended side changed in 124. A folded difference may have several report IDs.

**Historical selection breakdown.** These 490 judgments predate the latest reconciliations. Recorded in report_meta.json at 2bf8f95. Selection packets for these original judgments were not committed. The reliability command groups unattributed judgments under `other`. It cannot reconstruct these samples.

| sent to the final judge because | judged | stands | stands in part | does not stand | recommended reading changed | owner question removed | owner question added |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| a reader asked for the owner, or readers disagreed | 149 | 125 | 23 | 1 | 81 | 88 | 0 |
| the third reader disagreed with the second | 54 | 35 | 11 | 8 | 17 | 0 | 0 |
| it changes a plan, a score or a dollar figure | 135 | 97 | 35 | 3 | 16 | 7 | 1 |
| it changes access or stored history | 115 | 88 | 25 | 2 | 7 | 7 | 0 |
| random sample of the other standing differences | 27 | 22 | 5 | 0 | 3 | 1 | 0 |
| random sample of the refuted reports | 9 | 0 | 0 | 9 | 0 | 0 | 0 |
| other (ruled together with a related difference) | 1 | 1 | 0 | 0 | 0 | 0 | 0 |

The two samples are the measure of what was *not* sent to the judge. Of 27 standing differences drawn at random, the judge found 0 that do not stand, narrowed 5 to a part and changed the recommended reading in 3. Of 9 refuted reports drawn at random, 9 stayed refuted and 0 were reinstated at least in part.

178 rulings are reconciling rulings: written after earlier rulings on the same or on linked differences were compared and found not to agree. They replace the rulings they name and are marked in the entries.

| unit | what | first reading | reports | stand | did not stand | not second-read | detail |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| SA | differences noticed while answering the owner's economics addendum of 2026-12-04 | complete | 2 | 2 | 0 | 0 | [detail](spec_conflicts/detail/SA.md) |
| SC | the two conflicts recorded on 2026-12-04 before the full check (SC-01, SC-02) | complete | 2 | 2 | 0 | 0 | [detail](spec_conflicts/detail/SC.md) |
| SJ | differences that readers and judges mentioned in their notes but had not recorded (completeness pass) | complete | 12 | 12 | 0 | 0 | [detail](spec_conflicts/detail/SJ.md) |
| SK | differences that later judges and readers mentioned in their notes but had not recorded (second completeness p | complete | 5 | 5 | 0 | 0 | [detail](spec_conflicts/detail/SK.md) |
| SL | differences that the last judges and third readers mentioned in their notes but had not recorded (third comple | complete | 3 | 3 | 0 | 0 | [detail](spec_conflicts/detail/SL.md) |
| SM | differences that the reconciling judges, the group checkers and the last readers mentioned in their notes but  | complete | 3 | 3 | 0 | 0 | [detail](spec_conflicts/detail/SM.md) |
| SN | differences that the cross-difference checkers and the last judges mentioned in their notes but had not record | complete | 1 | 1 | 0 | 0 | [detail](spec_conflicts/detail/SN.md) |
| SO | differences that the reconciling judges mentioned in their notes but had not recorded (sixth completeness pass | complete | 7 | 7 | 0 | 0 | [detail](spec_conflicts/detail/SO.md) |
| SP | differences that the checkers of the confirming round and the readers of unit SO mentioned in their notes but  | complete | 2 | 2 | 0 | 0 | [detail](spec_conflicts/detail/SP.md) |
| SQ | differences that the judges of the second reconciliation round and the last readers mentioned in their notes b | complete | 0 | 0 | 0 | 0 | [detail](spec_conflicts/detail/SQ.md) |
| SR | elapsed-time thresholds and permanent window reporting in the pre-shift pipeline | complete | 1 | 1 | 0 | 0 | [detail](spec_conflicts/detail/SR.md) |
| SS | continuous qualification and coverage of feasible starts | complete | 2 | 2 | 0 | 0 | [detail](spec_conflicts/detail/SS.md) |
| ST | source ordering, inference and snapshot retention under load | complete | 4 | 4 | 0 | 0 | [detail](spec_conflicts/detail/ST.md) |
| P00 | stage prompt `prompts/00_READ_FIRST.md` | complete | 7 | 7 | 0 | 0 | [detail](spec_conflicts/detail/P00.md) |
| P01 | stage prompt `prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md` | complete | 31 | 28 | 3 | 0 | [detail](spec_conflicts/detail/P01.md) |
| P02 | stage prompt `prompts/02_CANONICAL_DOMAIN.md` | complete | 36 | 34 | 2 | 0 | [detail](spec_conflicts/detail/P02.md) |
| P03 | stage prompt `prompts/03_RUNTIME_HOST_AND_SECURITY.md` | complete | 29 | 29 | 0 | 0 | [detail](spec_conflicts/detail/P03.md) |
| P04 | stage prompt `prompts/04_SQL_SERVER_PERSISTENCE.md` | complete | 22 | 21 | 1 | 0 | [detail](spec_conflicts/detail/P04.md) |
| P05 | stage prompt `prompts/05_SOURCE_CONTRACTS_AND_WIP_CENSUS.md` | complete | 24 | 22 | 2 | 0 | [detail](spec_conflicts/detail/P05.md) |
| P06 | stage prompt `prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md` | complete | 20 | 19 | 1 | 0 | [detail](spec_conflicts/detail/P06.md) |
| P07 | stage prompt `prompts/07_WORKFORCE_AND_POOLS.md` | complete | 22 | 21 | 1 | 0 | [detail](spec_conflicts/detail/P07.md) |
| P08 | stage prompt `prompts/08_CERTIFICATIONS_AND_ELIGIBILITY.md` | complete | 23 | 21 | 2 | 0 | [detail](spec_conflicts/detail/P08.md) |
| P09 | stage prompt `prompts/09_DURATIONS_AND_CREW_DEMAND.md` | complete | 12 | 12 | 0 | 0 | [detail](spec_conflicts/detail/P09.md) |
| P10 | stage prompt `prompts/10_CALENDARS_SHIFTS_AND_CS_WINDOWS.md` | complete | 15 | 15 | 0 | 0 | [detail](spec_conflicts/detail/P10.md) |
| P11 | stage prompt `prompts/11_PRECEDENCE_REWORK_AND_PARTS.md` | complete | 26 | 26 | 0 | 0 | [detail](spec_conflicts/detail/P11.md) |
| P12 | stage prompt `prompts/12_QUALITY_AND_PHASES.md` | complete | 16 | 16 | 0 | 0 | [detail](spec_conflicts/detail/P12.md) |
| P13 | stage prompt `prompts/13_DUTY_LEDGER_AND_CREW_SELECTION.md` | complete | 13 | 12 | 1 | 0 | [detail](spec_conflicts/detail/P13.md) |
| P14 | stage prompt `prompts/14_ECONOMIC_OBJECTIVE.md` | complete | 23 | 23 | 0 | 0 | [detail](spec_conflicts/detail/P14.md) |
| P15 | stage prompt `prompts/15_WHOLE_FLEET_SCHEDULER.md` | complete | 26 | 25 | 1 | 0 | [detail](spec_conflicts/detail/P15.md) |
| P16 | stage prompt `prompts/16_COMMITMENTS.md` | complete | 12 | 11 | 1 | 0 | [detail](spec_conflicts/detail/P16.md) |
| P17 | stage prompt `prompts/17_PLAN_REPAIR_AND_SEARCH_BUDGET.md` | complete | 14 | 11 | 3 | 0 | [detail](spec_conflicts/detail/P17.md) |
| P18 | stage prompt `prompts/18_INDEPENDENT_VALIDATOR.md` | complete | 15 | 12 | 3 | 0 | [detail](spec_conflicts/detail/P18.md) |
| P19 | stage prompt `prompts/19_PUBLICATION_AND_DISPATCH.md` | complete | 24 | 22 | 2 | 0 | [detail](spec_conflicts/detail/P19.md) |
| P20 | stage prompt `prompts/20_PRESHIFT_PIPELINE.md` | complete | 38 | 38 | 0 | 0 | [detail](spec_conflicts/detail/P20.md) |
| P21 | stage prompt `prompts/21_OBSERVATIONS_AND_EXCUSALS.md` | complete | 15 | 15 | 0 | 0 | [detail](spec_conflicts/detail/P21.md) |
| P22 | stage prompt `prompts/22_SCORING_AND_ROLLUPS.md` | complete | 22 | 22 | 0 | 0 | [detail](spec_conflicts/detail/P22.md) |
| P23 | stage prompt `prompts/23_RECOGNITION_AND_PROGRESSION.md` | complete | 12 | 12 | 0 | 0 | [detail](spec_conflicts/detail/P23.md) |
| P24 | stage prompt `prompts/24_GRIDIRON_DOMAIN_AND_RATINGS.md` | complete | 25 | 23 | 2 | 0 | [detail](spec_conflicts/detail/P24.md) |
| P25 | stage prompt `prompts/25_GRIDIRON_SIMULATION_AND_LEAGUE.md` | complete | 20 | 19 | 1 | 0 | [detail](spec_conflicts/detail/P25.md) |
| P26 | stage prompt `prompts/26_WEB_SHELL_AND_API.md` | complete | 21 | 19 | 2 | 0 | [detail](spec_conflicts/detail/P26.md) |
| P27 | stage prompt `prompts/27_OPERATIONAL_DASHBOARDS.md` | complete | 15 | 15 | 0 | 0 | [detail](spec_conflicts/detail/P27.md) |
| P28 | stage prompt `prompts/28_GRIDIRON_UI.md` | complete | 18 | 17 | 1 | 0 | [detail](spec_conflicts/detail/P28.md) |
| P29 | stage prompt `prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md` | complete | 19 | 17 | 2 | 0 | [detail](spec_conflicts/detail/P29.md) |
| P30 | stage prompt `prompts/30_SIMULATION_SCALE_PERFORMANCE.md` | complete | 17 | 16 | 1 | 0 | [detail](spec_conflicts/detail/P30.md) |
| P31 | stage prompt `prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md` | complete | 13 | 11 | 2 | 0 | [detail](spec_conflicts/detail/P31.md) |
| X-ACC | requirements and acceptance cases across stages | complete | 18 | 17 | 1 | 0 | [detail](spec_conflicts/detail/X-ACC.md) |
| X-ACC2 | the case register of the release stage, case by case (the part the acceptance census did not reach) | complete | 7 | 6 | 1 | 0 | [detail](spec_conflicts/detail/X-ACC2.md) |
| X-API | API operations, MCP tools and UI views | complete | 23 | 23 | 0 | 0 | [detail](spec_conflicts/detail/X-API.md) |
| X-API2 | the data keys of every read operation against the stored columns they are served from (the part the API census | complete | 6 | 5 | 1 | 0 | [detail](spec_conflicts/detail/X-API2.md) |
| X-CLI | command line across stages | complete | 19 | 18 | 1 | 0 | [detail](spec_conflicts/detail/X-CLI.md) |
| X-DEC | decisions and open questions wherever cited | complete | 16 | 16 | 0 | 0 | [detail](spec_conflicts/detail/X-DEC.md) |
| X-FIX | fixtures and test data across stages | in part | 15 | 14 | 1 | 0 | [detail](spec_conflicts/detail/X-FIX.md) |
| X-FIX2 | synthetic fixtures against the stage prompts that use them (the part the fixtures census X-FIX did not reach) | complete | 7 | 6 | 1 | 0 | [detail](spec_conflicts/detail/X-FIX2.md) |
| X-MOD | application modules and files across stages | complete | 25 | 24 | 1 | 0 | [detail](spec_conflicts/detail/X-MOD.md) |
| X-NUM | counts and totals | complete | 5 | 5 | 0 | 0 | [detail](spec_conflicts/detail/X-NUM.md) |
| X-POL | policy keys and restated policy values | complete | 14 | 14 | 0 | 0 | [detail](spec_conflicts/detail/X-POL.md) |
| X-RC | reason codes, error codes and SQL error numbers | complete | 24 | 24 | 0 | 0 | [detail](spec_conflicts/detail/X-RC.md) |
| X-SET | settings and environment variables | complete | 17 | 16 | 1 | 0 | [detail](spec_conflicts/detail/X-SET.md) |
| X-TEST | tests, gates and evidence conventions | complete | 21 | 21 | 0 | 0 | [detail](spec_conflicts/detail/X-TEST.md) |
| WB | earlier cross-check of the reference pages (to be re-established with exact quotes) | complete | 36 | 36 | 0 | 0 | [detail](spec_conflicts/detail/WB.md) |
| R00 | index, glossary and the top-level guides | complete | 6 | 2 | 4 | 0 | [detail](spec_conflicts/detail/R00.md) |
| R02 | architecture | complete | 7 | 7 | 0 | 0 | [detail](spec_conflicts/detail/R02.md) |
| R03 | policy registry | complete | 14 | 14 | 0 | 0 | [detail](spec_conflicts/detail/R03.md) |
| R04 | decisions and lessons | complete | 13 | 12 | 1 | 0 | [detail](spec_conflicts/detail/R04.md) |
| R05 | economic objective | complete | 7 | 7 | 0 | 0 | [detail](spec_conflicts/detail/R05.md) |
| R06 | scheduling constraints | complete | 13 | 11 | 2 | 0 | [detail](spec_conflicts/detail/R06.md) |
| R07a | certification and eligibility, sections 0-7 | complete | 10 | 10 | 0 | 0 | [detail](spec_conflicts/detail/R07a.md) |
| R07b | certification and eligibility, sections 8-14 | complete | 14 | 14 | 0 | 0 | [detail](spec_conflicts/detail/R07b.md) |
| R08 | scoring and performance | complete | 5 | 5 | 0 | 0 | [detail](spec_conflicts/detail/R08.md) |
| R09a | data sources, sections 1-4 (first part) | complete | 14 | 14 | 0 | 0 | [detail](spec_conflicts/detail/R09a.md) |
| R09b | data sources, section 4 (rest) | complete | 9 | 9 | 0 | 0 | [detail](spec_conflicts/detail/R09b.md) |
| R09c | data sources, sections 5-11 | complete | 16 | 16 | 0 | 0 | [detail](spec_conflicts/detail/R09c.md) |
| R10 | pipeline and operations | complete | 26 | 26 | 0 | 0 | [detail](spec_conflicts/detail/R10.md) |
| R11a | UI and API, sections 1-7 | complete | 16 | 16 | 0 | 0 | [detail](spec_conflicts/detail/R11a.md) |
| R11b | UI and API, sections 8-16 | complete | 9 | 9 | 0 | 0 | [detail](spec_conflicts/detail/R11b.md) |
| R12a | Gridiron, sections 1-8 | complete | 16 | 16 | 0 | 0 | [detail](spec_conflicts/detail/R12a.md) |
| R12b | Gridiron, sections 9-12 | complete | 15 | 15 | 0 | 0 | [detail](spec_conflicts/detail/R12b.md) |
| R12c | Gridiron, sections 13-18 | complete | 13 | 13 | 0 | 0 | [detail](spec_conflicts/detail/R12c.md) |
| R13a | acceptance catalog, requirements C01-C70 | complete | 5 | 3 | 2 | 0 | [detail](spec_conflicts/detail/R13a.md) |
| R13b | acceptance catalog, cases A01-A100 | complete | 2 | 2 | 0 | 0 | [detail](spec_conflicts/detail/R13b.md) |
| R13c | acceptance catalog, cases A101-A250 | complete | 8 | 8 | 0 | 0 | [detail](spec_conflicts/detail/R13c.md) |
| R14 | synthetic fixtures | complete | 10 | 8 | 2 | 0 | [detail](spec_conflicts/detail/R14.md) |
| R15 | scoring policy decision record | complete | 7 | 6 | 1 | 0 | [detail](spec_conflicts/detail/R15.md) |
| R16 | scoring lab testing guide | complete | 9 | 8 | 1 | 0 | [detail](spec_conflicts/detail/R16.md) |
| RSG | schema guide and dictionary index | complete | 10 | 10 | 0 | 0 | [detail](spec_conflicts/detail/RSG.md) |
| Q02 | source runs and snapshot work procedures | complete | 15 | 15 | 0 | 0 | [detail](spec_conflicts/detail/Q02.md) |
| Q03 | publication and commitments procedures | complete | 14 | 14 | 0 | 0 | [detail](spec_conflicts/detail/Q03.md) |
| Q05 | observation procedures | complete | 13 | 12 | 1 | 0 | [detail](spec_conflicts/detail/Q05.md) |
| Q06 | evaluation, analytics and retention procedures | complete | 17 | 17 | 0 | 0 | [detail](spec_conflicts/detail/Q06.md) |
| Q07 | workforce, eligibility and duration procedures | complete | 11 | 11 | 0 | 0 | [detail](spec_conflicts/detail/Q07.md) |
| Q08 | Gridiron procedures | complete | 17 | 17 | 0 | 0 | [detail](spec_conflicts/detail/Q08.md) |
| Q12 | economics rate table procedures and seed | complete | 7 | 6 | 1 | 0 | [detail](spec_conflicts/detail/Q12.md) |
| Q90 | roles, grants and append-only guards | complete | 15 | 15 | 0 | 0 | [detail](spec_conflicts/detail/Q90.md) |
| Y01 | source tables (WEB_APP, IE787) | complete | 15 | 13 | 2 | 0 | [detail](spec_conflicts/detail/Y01.md) |
| Y02 | landing tables for supplemental feeds | complete | 16 | 16 | 0 | 0 | [detail](spec_conflicts/detail/Y02.md) |
| Y03 | control and source-run tables | complete | 26 | 26 | 0 | 0 | [detail](spec_conflicts/detail/Y03.md) |
| Y05 | snapshot work tables | complete | 10 | 10 | 0 | 0 | [detail](spec_conflicts/detail/Y05.md) |
| Y06 | snapshot workforce tables | complete | 14 | 13 | 1 | 0 | [detail](spec_conflicts/detail/Y06.md) |
| Y07 | economics, planning and commitment tables | complete | 8 | 8 | 0 | 0 | [detail](spec_conflicts/detail/Y07.md) |
| Y09 | publication and read-model tables | complete | 15 | 15 | 0 | 0 | [detail](spec_conflicts/detail/Y09.md) |
| Y11 | observation tables | complete | 9 | 9 | 0 | 0 | [detail](spec_conflicts/detail/Y11.md) |
| Y12 | performance and analytics tables | complete | 14 | 14 | 0 | 0 | [detail](spec_conflicts/detail/Y12.md) |
| Y14 | Gridiron tables | complete | 21 | 21 | 0 | 0 | [detail](spec_conflicts/detail/Y14.md) |
| T01 | the specification's own tools, CI workflow and data files, against what the pages and prompts say about them | complete | 5 | 5 | 0 | 0 | [detail](spec_conflicts/detail/T01.md) |

### Limits of this register

- **It lists disagreements, not gaps.** A difference is recorded where two passages say different things about the same object, or where a gate or test cannot pass as written. A rule that is merely missing is recorded only where one place says the thing exists and the place that would have to contain it does not. The register does not judge whether the design is good.
- **The recommended reading is a proposal.** It follows the specification's own order of authority; where nothing of higher rank settles a difference the entry says NEITHER and, if the choice matters to the plant, asks the owner.
- **Expected error in what was not sent to the final judge.** The sample above is small (27 standing differences, 9 refuted reports). On it, no standing difference was overturned outright, about one in 5 was narrowed to a part, and the recommended reading changed in about one in 9. The third reading was added to catch these cases; it disagreed with the second reader on 14% of what it read, and those went to the judge. Some wrong details will remain among the entries marked "third reading" or "second reader" in the lists.
- **Line numbers** are those of specification commit `d6ba4aaa7509`. After any edit, `sc.py recheck` finds the entries whose passages have moved or changed.
- **The owner's brief** (2026-12-04) differs from the specification in several places (fleet cap, cycle handling, the 15-minute limit, when the run starts, per-job points, retention). Those are not differences inside the specification and are not listed here; they are in `BRIEF_RECONCILIATION.md` and, for the economics, in `BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md`, next to this page.
- **A fault in the register's own tool was found and repaired during the check.** The step that stores rulings used to move a ruling saved under the id of a folded report onto the first report of its group without translating "A" and "B"; two reports of one difference often label the sides the other way round, so the recommended side could point at the wrong passage. A judge noticed it. 14 final rulings and 5 third readings were affected; their ids were restored, the rewrite was removed. The resumed review checked all 44 final rulings and 4 third readings in its work folders with `tools/checksaved.py`. All were stored under the IDs submitted. Historical work folders are unavailable. The performance follow-up checked eight more final rulings across six new entries and one reconciliation. All eight were saved under the submitted IDs.
- **Scope of the follow-up checks.** Rounds 3–7 examined changed entries and related corrections. An unchanged pair missed in both full per-file checks could still conflict. Use the per-file pages under `spec_conflicts/corrections/` in line order and check the linked entries before making any shared edit.
- **Possible duplicates remain separately numbered.** The 118 sets may overlap. Subtracting 118 from the entry count would give an unreliable estimate of distinct issues.
- **Completeness depends on the records that survived.** The eight original passes found 12, 5, 2, 3, 1, 7, 2 and 0 new differences. A further review of the available notes and closing verdicts found none. Some closing summaries and the original journals are missing. See [what could be verified](spec_conflicts/out/consistency/POST_SQ.md).
- **Silence is not recorded.** Judges also noted places where the specification says nothing (for example: no dispatch code for a certificate that is no longer held once `CERT_NOT_HELD` is removed; `FixtureSources` and `ArtifactBindings` are named and defined nowhere; which reason a slot with several defects carries; which of `NO_OPEN_WORK` and `NO_RATE_OR_DUE_DATE` an aircraft with neither open work nor a rate shows). These are gaps for the stage that builds the part, not differences, and are only in the readers' notes (`spec_conflicts/out/reader_notes.txt`).
- **Two things came from the orchestrator, not from a reader.** The owner question `Y07-06` was flagged when two final rulings were found to assume opposite answers to it; a final judge then confirmed the question and its default. And `P05-22` was put on the list "settled without a question, but shown to the owner" because its judge wrote that the choice could be put to the owner; the judge did not make it a question. All other owner questions were raised by readers or judges.

## 7. How to re-run

The ledger, the rulings and the tools are in [`spec_conflicts/`](spec_conflicts/README.md); the instructions each kind of reader received are in [`spec_conflicts/METHOD_READER_INSTRUCTIONS.md`](spec_conflicts/METHOD_READER_INSTRUCTIONS.md).

```bash
python3 focus-app/docs/execution/spec_conflicts/tools/sc.py status      # every unit: reports, second readings, refuted
python3 focus-app/docs/execution/spec_conflicts/tools/sc.py recheck     # which recorded quotes no longer stand at their lines
python3 focus-app/docs/execution/spec_conflicts/tools/consolidate.py merge        # counts by class and by what a difference affects
python3 focus-app/docs/execution/spec_conflicts/tools/consolidate.py reliability  # current report-level counts
python3 focus-app/docs/execution/spec_conflicts/tools/meta.py                    # refresh report metadata
python3 focus-app/docs/execution/spec_conflicts/tools/consolidate.py render focus-app/docs/execution   # re-render these pages
```
