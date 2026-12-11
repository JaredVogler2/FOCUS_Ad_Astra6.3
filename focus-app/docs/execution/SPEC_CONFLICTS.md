# Specification conflicts — the complete register

> **Draft — the check is still running (2026-12-11).** This page is a checkpoint, written so that the work so far is kept in the repository. Final judgments and third readings are still being made, and the rulings have not yet been checked against one another. The counts, the recommended readings and the list of decisions for the owner can still change. The finished register replaces this page and says so here. So far: 382 of the 1037 differences have a final judgment, 348 a third reading, 307 have been read twice only.

## 1. The result on one page

- **977 differences** are in the register: 770 confirmed, 207 confirmed in part. 1455 reports were filed in all; 418 repeated a difference already reported; 60 did not stand and are listed in [`spec_conflicts/REFUTED.md`](spec_conflicts/REFUTED.md).
- **16 need the owner's decision** — nothing of higher authority in the specification settles them (section 2).
- **653 change what would be built** and are settled by the specification's own order of authority (section 3); **308 are editorial** — names, counts, references (section 5).
- **87 gates or tests cannot pass as written** (section 4).
- **139 are between two normative reference pages** — the case for which the repository rule says "report both (file and line) and stop": [`spec_conflicts/REFERENCE_PAGES.md`](spec_conflicts/REFERENCE_PAGES.md).
- Every difference was read twice: the reader who found it, and a second reader who tried to refute it. **368 differences were then judged a third time** by a final judge who had both earlier readings and re-opened the cited files — 344 of the 414 that need the owner, were disputed between readers, or change a plan, a score, a dollar figure, access or stored history.
- **348 more were read a third time** by a third reader working to the final judge's instructions: 223 differences that change only a name, path, code or count that other parts depend on, 89 editorial ones, and 36 findings the second reader had refuted, which the third reader also found not to stand. Where the third reader disagreed with the second, the difference went to the final judge and is counted above.
- 297 differences have been read twice only (no final judgment and no third reading).
- Every quoted passage was checked by a program against the cited file and lines before it was accepted.
- Proposed corrections, by file and line: [`spec_conflicts/CORRECTIONS.md`](spec_conflicts/CORRECTIONS.md). Nothing has been changed in the specification.

| What the difference affects | needs the owner | changes the build | editorial | total |
| --- | ---: | ---: | ---: | ---: |
| changes which plan is produced or accepted | 4 | 60 | 6 | 70 |
| changes a score, a grade or a ranking | 1 | 37 | 13 | 51 |
| changes a dollar figure | 1 | 12 | 1 | 14 |
| changes who may see or do something | 3 | 48 | 6 | 57 |
| changes what is stored, kept or may be altered | 5 | 115 | 14 | 134 |
| two parts of the build would not fit together (names, fields, codes, formats) | 2 | 378 | 104 | 484 |
| no effect on what is built | 0 | 3 | 164 | 167 |
| **all** | **16** | **653** | **308** | **977** |

Files with the most proposed corrections (all files: [`spec_conflicts/CORRECTIONS.md`](spec_conflicts/CORRECTIONS.md)):

| file | corrections |
| --- | ---: |
| [`docs/reference/10_PIPELINE_AND_OPERATIONS.md`](spec_conflicts/corrections/docs_reference_10_PIPELINE_AND_OPERATIONS_md.md) | 48 |
| [`docs/reference/03_POLICY_REGISTRY.md`](spec_conflicts/corrections/docs_reference_03_POLICY_REGISTRY_md.md) | 47 |
| [`docs/reference/09_DATA_SOURCES.md`](spec_conflicts/corrections/docs_reference_09_DATA_SOURCES_md.md) | 39 |
| [`docs/reference/11_UI_AND_API.md`](spec_conflicts/corrections/docs_reference_11_UI_AND_API_md.md) | 39 |
| [`prompts/03_RUNTIME_HOST_AND_SECURITY.md`](spec_conflicts/corrections/prompts_03_RUNTIME_HOST_AND_SECURITY_md.md) | 32 |
| [`prompts/20_PRESHIFT_PIPELINE.md`](spec_conflicts/corrections/prompts_20_PRESHIFT_PIPELINE_md.md) | 32 |
| [`docs/reference/13_ACCEPTANCE_CATALOG.md`](spec_conflicts/corrections/docs_reference_13_ACCEPTANCE_CATALOG_md.md) | 28 |
| [`prompts/02_CANONICAL_DOMAIN.md`](spec_conflicts/corrections/prompts_02_CANONICAL_DOMAIN_md.md) | 28 |
| [`docs/reference/06_SCHEDULING_CONSTRAINTS.md`](spec_conflicts/corrections/docs_reference_06_SCHEDULING_CONSTRAINTS_md.md) | 27 |
| [`docs/reference/12_GRIDIRON.md`](spec_conflicts/corrections/docs_reference_12_GRIDIRON_md.md) | 27 |
| [`schema/tables/14_gridiron.yaml`](spec_conflicts/corrections/schema_tables_14_gridiron_yaml.md) | 27 |
| [`prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md`](spec_conflicts/corrections/prompts_01_PROGRAM_SETUP_AND_POLICY_REGISTRY_md.md) | 26 |
| [`prompts/15_WHOLE_FLEET_SCHEDULER.md`](spec_conflicts/corrections/prompts_15_WHOLE_FLEET_SCHEDULER_md.md) | 25 |
| [`prompts/05_SOURCE_CONTRACTS_AND_WIP_CENSUS.md`](spec_conflicts/corrections/prompts_05_SOURCE_CONTRACTS_AND_WIP_CENSUS_md.md) | 24 |
| [`prompts/19_PUBLICATION_AND_DISPATCH.md`](spec_conflicts/corrections/prompts_19_PUBLICATION_AND_DISPATCH_md.md) | 22 |

### What this means for the build

- **The build stays paused** until the owner releases it (decision A-07). Nothing in this register has been applied to the specification.
- **To correct the specification first:** answer the 16 questions in section 2, then work through [`spec_conflicts/CORRECTIONS.md`](spec_conflicts/CORRECTIONS.md), which lists every proposed correction under the file that would change, in line order, with the wording. After the edits, `python3 spec_conflicts/tools/sc.py recheck` reports which recorded passages no longer stand at their lines, that is, which entries have been closed or need another look.
- **To release the build without correcting first:** each stage follows the recommended reading of every difference that touches it and, for the questions in section 2, the default in the last column; each is recorded in `DECISIONS.md` as a default, not as a decision. A stage whose gate cannot pass as written (section 4) stops and reports rather than weakening the gate.
- **Where the weight is:** 288 of the 977 differences change a plan, a score, a dollar figure, access or stored history, or wait for the owner; 381 change only a name, a path, a code or a count that other parts depend on; 308 are editorial.

## 2. Decisions needed from the owner (16)

Each row is one question. Both readings with file and line, what depends on the choice and the reasoning are behind
the id, in [`spec_conflicts/OWNER_DECISIONS.md`](spec_conflicts/OWNER_DECISIONS.md). Until a question is answered the build
does what the last column says — the reading that withholds rather than guesses — and records it as a default,
not as a decision.

### 2.1 Decisions about how the plan, the scores, the money, access and the records work (10)

Only the owner can answer these: the answer changes what the plant sees or what is kept.

| id | affects | question | recommended | until decided, the build would |
| --- | --- | --- | --- | --- |
| [P09-02](spec_conflicts/OWNER_DECISIONS.md#p09-02) | plan | In live operation, when the database's own recomputation of the rework duration statistics disagrees with the planner's exact figures for a data load, should the system (a) refuse to adopt that data load - planning continues from the previous load and an alert is raised; (b) adopt the load but withhold executable (floor-ready) plans and publish forecasts only; or (c) adopt the load, plan normally and only report the mismatch? | neither as written | (a) in every mode: a data load whose check finds a mismatch is not adopted - the previous load stays current, the step fails with an alert, and the demonstration and CI checks fail. It withholds plans rather than guessing and is the only reading the installed database procedures allow without change (see P09-01). |
| [P09-08](spec_conflicts/OWNER_DECISIONS.md#p09-08) | plan | When a job's flow standard has empty, zero or negative flow minutes but a valid crew size, should the system (a) block the job in every case, including a job already in progress and NC/PU/CI rework whose duration comes from elsewhere, or (b) block it only when the job's duration actually comes from the flow minutes (a normal, not-yet-started job), and plan in-progress and rework jobs normally? | neither as written | (a) block the job in every case (reason STANDARD_INVALID) until the owner answers: this withholds work rather than planning on a partly invalid standard. |
| [P10-08](spec_conflicts/OWNER_DECISIONS.md#p10-08) | plan | In live operation, when the control-station date feed holds a second active load for an aircraft beside the one the loader declared: (a) reject the whole data run, so no new plan is produced for any aircraft until the feed is fixed, or (b) accept the run and hold back only the jobs of the affected station on that aircraft (and treat that aircraft's due date as unknown if its last station is affected)? | neither as written | (a) Reject the whole run (CS_GENERATION_MISMATCH), exactly as the rejection rule is written; the station-level block remains for runs without a loader receipt (the demonstration data). This is the reading that withholds every plan rather than guessing which load is right. |
| [Y01-04](spec_conflicts/OWNER_DECISIONS.md#y01-04) | plan | When the certification feed holds an older active record and a newer expired, revoked, suspended or inactive record for the same mechanic and certificate, is the mechanic qualified for a job that falls inside the older record's dates? (a) Yes - every record stands on its own and any active record whose dates cover the job counts (what the eligibility rules say; recommended if the feed keeps history rows that do not cancel each other); or (b) No - the most recent record decides, so a newer non-active record cancels the older active one. | reading B (docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md) | (b), the cautious reading, until the owner answers: a mechanic is not counted as holding a certificate when a record for the same certificate with a later certification date carries a non-active status (expired, revoked, suspended, inactive or unknown); where no such newer record exists, the any-active-record rule of the eligibility page applies unchanged. Engine, validator, dispatch and the stored reason use this one rule. |
| [R09b-03](spec_conflicts/OWNER_DECISIONS.md#r09b-03) | money | When one aircraft has two rate terms of the same kind in effect at the same time, with version numbers 1 and 2, should the system (a) use the higher version automatically and price the aircraft with it (only two terms with the same top version number leave it unpriced), or (b) treat any two terms in effect at once as a conflict and leave the aircraft unpriced until the older one is ended? | neither as written | (b): any two effective terms at the winning selector leave the aircraft's cost UNKNOWN with reason TERM_VERSION_CONFLICT. It is the reading that withholds a price rather than choosing one (04 section 0.2, the safer option), and it never produces a wrong rate. |
| [R12c-12](spec_conflicts/OWNER_DECISIONS.md#r12c-12) | access | When personal player cards are switched on for a live league (OD-19), which do you want: (a) the web server may hold the identity key, so a person can open their own card and team leads see their team's cards; or (b) the key stays only in the background worker, so the web server can never link a signed-in person to a player - team leads still see their team's cards, and a person's own-card view stays unavailable until a separately approved way to recognise the person is specified? | neither as written | (b): the key is never given to a web process; in live mode every player endpoint answers blocked PLAYER_CARDS_DISABLED (as it does today while OD-19 is open); fixture mode uses the built-in demo key so the demo own-card view works. |
| [Q08-02](spec_conflicts/OWNER_DECISIONS.md#q08-02) | access | When a person in a personal league asks for their game evidence to be erased: (a) only the work-derived ratings and receipts are removed, and their generated call sign stays on past lineups, plays and box scores; or (b) the call sign is also replaced with a fresh generated one, so past games no longer show the name colleagues knew? | neither as written | (a): the installed behaviour - the erase routine removes the person's ratings, attributes, position fits and receipts and leaves the generated call sign unchanged. No real person is affected meanwhile, because a personal league cannot be created while OD-19 is open. |
| [R02-04](spec_conflicts/OWNER_DECISIONS.md#r02-04) | stored history | When a data pull was never used by any accepted plan, may the system delete its captured source data (and the team-inference and duration evidence derived from it) after 400 days? (a) No - keep all captured source data for good; only display caches and the 90-day per-unit scoring detail are ever deleted, as your decisions of 2026-11-02 say; or (b) Yes - delete it after 400 days when no accepted plan used it, keeping the pull's summary record and receipts. | reading A (docs/reference/02_ARCHITECTURE.md) | (a) Keep: no clean-up job for captured source data, team inference or duration evidence is built or run; nothing beyond display caches, snapshot projections and the 90-day per-unit evidence is deleted until the owner answers. |
| [R03-08](spec_conflicts/OWNER_DECISIONS.md#r03-08) | stored history | Should the system ever delete these working records: candidate plans that were never staged (after 90 days), what-if scenarios and explanations (after 90 days), worker-run records not tied to any plan (after 400 days) and delivered notifications (after 400 days)? (a) No - keep them for good, as decision D-21 says; or (b) Yes - delete them after those periods (say which ones if not all); this becomes a new dated decision and the database is changed to allow it. | reading B (schema/tables/03_focus_control.yaml) | (a) Keep: no clean-up is built for candidates, worker runs, notifications, scenarios or explanations; only the installed twin-cell clean-up uses the 90-day analytics period. |
| [R10-10](spec_conflicts/OWNER_DECISIONS.md#r10-10) | stored history | Must the retention job be able to keep records that are under a legal hold? (a) Yes - a hold list is added to the retention command and to every deletion routine, and listed records are never deleted; or (b) No - the sentence about legal holds is removed and retention deletes exactly what was already approved (display caches, and per-job scoring evidence after 90 days). | neither as written | (b) until answered: no legal-hold option is built (it exists in no command list, procedure or build stage), the sentence is treated as not in force, and deletion stays limited to what the owner already approved in D-24 and D-25. |

### 2.2 Choices about the specification and its demonstration data (6)

Two places of equal authority say different things and either would work, as long as one is chosen. The build proposes the reading in the last column and proceeds on it unless told otherwise.

| id | affects | question | recommended | until decided, the build would |
| --- | --- | --- | --- | --- |
| [P25-08](spec_conflicts/OWNER_DECISIONS.md#p25-08) | score | In the demonstration league (invented players only), with the individual leaderboard switched off, should a player still receive the 'MVP points leader' game award? (a) No - no MVP award anywhere until the individual leaderboard is switched on by an owner decision; or (b) Yes - the demonstration league names an MVP among its invented players even while the leaderboard is off. | reading B (prompts/25_GRIDIRON_SIMULATION_AND_LEAGUE.md) | (a): no MVP_POINTS_LEADER award is written while gridiron.individual_leaderboard.enabled is false, in demonstration leagues too; the schema purpose text is corrected to say so. |
| [P20-02](spec_conflicts/OWNER_DECISIONS.md#p20-02) | access | How should pipeline step progress be recorded: (a) each service account (acquisition, staging, signing, evaluation, clean-up, league) may claim and finish only its own steps and post its own step-done notice, through a narrow added permission, or (b) one orchestration account records progress for every step and the other accounts only do the work handed to them? | neither as written | (a): the permission list gains narrow claim/complete procedures that each role may execute for its own steps only (the caller's role must equal the step's Role; the procedure also inserts the outbox event). This keeps one login per process and the step design of pages 02 and 10 and prompt 20 unchanged and touches the fewest files. |
| [R12c-11](spec_conflicts/OWNER_DECISIONS.md#r12c-11) | stored history | For the demonstration league only, how should the named test key be turned into key bytes: (a) keep the 32-byte rule everywhere and use the SHA-256 digest of the text TEST-GRIDIRON-IDENTITY as the demo key, or (b) exempt the demonstration from the length rule and use the 22 characters of the name as the key (still refused in live operation)? | neither as written | (a): the demo key is the 32-byte SHA-256 digest of the ASCII text TEST-GRIDIRON-IDENTITY, used only in fixture mode when FOCUS_GRIDIRON_IDENTITY_KEY_REF is unset, and refused in live mode; the 32-byte rule of the settings page stays unchanged. |
| [Y06-02](spec_conflicts/OWNER_DECISIONS.md#y06-02) | stored history | When two jobs need exactly the same certificates but under different approvals or sources, should the system (a) store a separate requirement record for each distinct combination of certificates plus source and approval, so every approval stays traceable on the record, or (b) keep one shared record per certificate combination and store each job's source and approval reference with the job instead? | neither as written | (a): the bundle identifier is computed from the certificate groups together with their source, alternative-group id and approval reference, so records are shared only when all of these are identical. No table changes; only the identifier recipe changes in three places. |
| [P07-01](spec_conflicts/OWNER_DECISIONS.md#p07-01) | fit between parts | In the demonstration data, how many people are on the PROD-A third shift? (a) 4 people (at most 3 active) - the fixture page is corrected to match the certification page and the stage 07 tests; or (b) 3 people (at most 2 active) - the certification page and the stage 07 instructions are rewritten, including which people qualify for the three-person job. | neither as written | (a) 4 people, cap 3: the fixture generator writes four PROD-A shift-3 people (A3-01 to A3-04, of whom only A3-03 and A3-04 hold B or C); page 07 and prompt 07 stand and one line of page 14 changes. |
| [X-FIX-05](spec_conflicts/OWNER_DECISIONS.md#x-fix-05) | fit between parts | Which build stage should deliver the generator of the invented 51/100/150/300-aircraft benchmark fleets: (a) stage 06, the stage that builds source runs and planning snapshots, as the performance stage already assumes, or (b) stage 01, the set-up stage, as the search-budget stage assumes? | neither as written | (a): stage 06 delivers `build_scale_fixture(n)` under the name prompt 30 already uses; prompt 17's comment is read as pointing to it. This changes two files (prompt 17 line 74, prompt 06 deliverables) and stage 06 is the first stage that has the dataset contracts the generator must emit. |

## 3. Differences that change the build, settled by the order of authority (653)

The recommended reading follows the order: dated owner decisions; the schema; the SQL procedures and their tests;
the policy bundles; the reference pages; the acceptance catalog; the stage prompts. One page per kind of effect:

| what the difference affects | differences | with a final judgment | with a third reading | list |
| --- | ---: | ---: | ---: | --- |
| changes which plan is produced or accepted | 60 | 57 | 0 | [`spec_conflicts/BEHAVIOR_PLAN.md`](spec_conflicts/BEHAVIOR_PLAN.md) |
| changes a score, a grade or a ranking | 37 | 32 | 0 | [`spec_conflicts/BEHAVIOR_SCORE.md`](spec_conflicts/BEHAVIOR_SCORE.md) |
| changes a dollar figure | 12 | 11 | 0 | [`spec_conflicts/BEHAVIOR_MONEY.md`](spec_conflicts/BEHAVIOR_MONEY.md) |
| changes who may see or do something | 48 | 42 | 0 | [`spec_conflicts/BEHAVIOR_ACCESS.md`](spec_conflicts/BEHAVIOR_ACCESS.md) |
| changes what is stored, kept or may be altered | 115 | 84 | 0 | [`spec_conflicts/BEHAVIOR_HISTORY.md`](spec_conflicts/BEHAVIOR_HISTORY.md) |
| two parts of the build would not fit together (names, fields, codes, formats) | 378 | 87 | 222 | [`spec_conflicts/BEHAVIOR_INTERFACE.md`](spec_conflicts/BEHAVIOR_INTERFACE.md) |
| no effect on what is built | 3 | 2 | 1 | [`spec_conflicts/BEHAVIOR_NONE.md`](spec_conflicts/BEHAVIOR_NONE.md) |

"Changes the build" means that an implementer who follows one passage builds something observably different from one who follows the other: a computed value, a stored column, an id or hash, a name other code depends on, a refusal or reason code, or what a test expects. Where a recommendation goes against the literal order of authority (for example a schema description that the installed SQL contradicts), the entry says so and gives the reason.

## 4. Gates and tests that cannot pass as written (87)

A stage whose gate cannot pass cannot be closed as its prompt is written. The list with the correction for each:
[`spec_conflicts/CANNOT_PASS.md`](spec_conflicts/CANNOT_PASS.md). By stage:

| stage | cannot pass | entries |
| --- | ---: | --- |
| 01 | 3 | [X-MOD-14](spec_conflicts/detail/X-MOD.md#x-mod-14), [WB-01](spec_conflicts/detail/WB.md#wb-01), [WB-34](spec_conflicts/detail/WB.md#wb-34) |
| 02 | 2 | [SJ-07](spec_conflicts/detail/SJ.md#sj-07), [Q05-09](spec_conflicts/detail/Q05.md#q05-09) |
| 03 | 2 | [P03-22](spec_conflicts/detail/P03.md#p03-22), [P03-25](spec_conflicts/detail/P03.md#p03-25) |
| 04 | 8 | [P04-07](spec_conflicts/detail/P04.md#p04-07), [P04-16](spec_conflicts/detail/P04.md#p04-16), [R03-08](spec_conflicts/detail/R03.md#r03-08), [R10-26](spec_conflicts/detail/R10.md#r10-26), [RSG-06](spec_conflicts/detail/RSG.md#rsg-06), [Q90-08](spec_conflicts/detail/Q90.md#q90-08), [Y07-03](spec_conflicts/detail/Y07.md#y07-03), [Y09-05](spec_conflicts/detail/Y09.md#y09-05) |
| 05 | 4 | [P05-16](spec_conflicts/detail/P05.md#p05-16), [P05-20](spec_conflicts/detail/P05.md#p05-20), [P05-21](spec_conflicts/detail/P05.md#p05-21), [Q02-07](spec_conflicts/detail/Q02.md#q02-07) |
| 06 | 3 | [P06-12](spec_conflicts/detail/P06.md#p06-12), [Q02-V01](spec_conflicts/detail/Q02.md#q02-v01), [Y02-09](spec_conflicts/detail/Y02.md#y02-09) |
| 07 | 1 | [P07-07](spec_conflicts/detail/P07.md#p07-07) |
| 08 | 2 | [P08-06](spec_conflicts/detail/P08.md#p08-06), [Y06-02](spec_conflicts/detail/Y06.md#y06-02) |
| 09 | 2 | [P09-01](spec_conflicts/detail/P09.md#p09-01), [Y02-10](spec_conflicts/detail/Y02.md#y02-10) |
| 10 | 1 | [P10-03](spec_conflicts/detail/P10.md#p10-03) |
| 11 | 2 | [P11-01](spec_conflicts/detail/P11.md#p11-01), [P11-21](spec_conflicts/detail/P11.md#p11-21) |
| 12 | 1 | [P12-09](spec_conflicts/detail/P12.md#p12-09) |
| 13 | 3 | [P13-01](spec_conflicts/detail/P13.md#p13-01), [P13-02](spec_conflicts/detail/P13.md#p13-02), [P13-03](spec_conflicts/detail/P13.md#p13-03) |
| 14 | 4 | [P14-12](spec_conflicts/detail/P14.md#p14-12), [P14-13](spec_conflicts/detail/P14.md#p14-13), [P15-04](spec_conflicts/detail/P15.md#p15-04), [R14-07](spec_conflicts/detail/R14.md#r14-07) |
| 15 | 2 | [P15-20](spec_conflicts/detail/P15.md#p15-20), [P15-25](spec_conflicts/detail/P15.md#p15-25) |
| 16 | 2 | [P16-01](spec_conflicts/detail/P16.md#p16-01), [P16-11](spec_conflicts/detail/P16.md#p16-11) |
| 18 | 3 | [P18-06](spec_conflicts/detail/P18.md#p18-06), [P18-10](spec_conflicts/detail/P18.md#p18-10), [P18-12](spec_conflicts/detail/P18.md#p18-12) |
| 19 | 3 | [P19-02](spec_conflicts/detail/P19.md#p19-02), [P19-11](spec_conflicts/detail/P19.md#p19-11), [Q03-03](spec_conflicts/detail/Q03.md#q03-03) |
| 20 | 8 | [P20-01](spec_conflicts/detail/P20.md#p20-01), [P20-02](spec_conflicts/detail/P20.md#p20-02), [P20-03](spec_conflicts/detail/P20.md#p20-03), [X-CLI-07](spec_conflicts/detail/X-CLI.md#x-cli-07), [R10-01](spec_conflicts/detail/R10.md#r10-01), [R10-03](spec_conflicts/detail/R10.md#r10-03), [R13b-01](spec_conflicts/detail/R13b.md#r13b-01), [Q03-04](spec_conflicts/detail/Q03.md#q03-04) |
| 21 | 2 | [R11a-01](spec_conflicts/detail/R11a.md#r11a-01), [Y12-01](spec_conflicts/detail/Y12.md#y12-01) |
| 22 | 6 | [P22-01](spec_conflicts/detail/P22.md#p22-01), [P22-10](spec_conflicts/detail/P22.md#p22-10), [P22-11](spec_conflicts/detail/P22.md#p22-11), [P22-12](spec_conflicts/detail/P22.md#p22-12), [X-ACC-02](spec_conflicts/detail/X-ACC.md#x-acc-02), [Y12-08](spec_conflicts/detail/Y12.md#y12-08) |
| 23 | 1 | [P23-02](spec_conflicts/detail/P23.md#p23-02) |
| 24 | 2 | [P24-12](spec_conflicts/detail/P24.md#p24-12), [R12a-06](spec_conflicts/detail/R12a.md#r12a-06) |
| 25 | 3 | [P25-02](spec_conflicts/detail/P25.md#p25-02), [P25-19](spec_conflicts/detail/P25.md#p25-19), [Q08-08](spec_conflicts/detail/Q08.md#q08-08) |
| 26 | 5 | [P26-02](spec_conflicts/detail/P26.md#p26-02), [P26-11](spec_conflicts/detail/P26.md#p26-11), [P26-12](spec_conflicts/detail/P26.md#p26-12), [Y12-04](spec_conflicts/detail/Y12.md#y12-04), [Y12-14](spec_conflicts/detail/Y12.md#y12-14) |
| 27 | 2 | [SK-02](spec_conflicts/detail/SK.md#sk-02), [P27-01](spec_conflicts/detail/P27.md#p27-01) |
| 28 | 3 | [P28-01](spec_conflicts/detail/P28.md#p28-01), [P28-05](spec_conflicts/detail/P28.md#p28-05), [P28-12](spec_conflicts/detail/P28.md#p28-12) |
| 29 | 3 | [P29-04](spec_conflicts/detail/P29.md#p29-04), [X-API-20](spec_conflicts/detail/X-API.md#x-api-20), [Q06-11](spec_conflicts/detail/Q06.md#q06-11) |
| 30 | 2 | [P30-11](spec_conflicts/detail/P30.md#p30-11), [R16-03](spec_conflicts/detail/R16.md#r16-03) |
| 31 | 2 | [P31-02](spec_conflicts/detail/P31.md#p31-02), [X-ACC2-06](spec_conflicts/detail/X-ACC2.md#x-acc2-06) |

## 5. Editorial differences (308)

Names, counts, section numbers and references that disagree without changing what is built:
[`spec_conflicts/EDITORIAL.md`](spec_conflicts/EDITORIAL.md).

## 6. What was checked

**How the check was done.** The specification was cut into 96 units, so that every file was read in full by a reader with one question: 32 stage prompts, each checked against everything it names (`P00`–`P31`); 26 reference pages or parts of pages (`R…`); 10 schema files (`Y…`); 8 units of hand-written SQL and its tests (`Q…`); 11 censuses, each following one kind of name or number through every file (`X-…`: settings, policy keys, CLI commands, reason codes, API operations, acceptance ids, decision ids, numbers, module names, test names, fixtures); and 9 smaller units (the repository's own tools and CI, the first cross-check of 2026-12-04 re-established with exact quotes, the parts three censuses had reported as not reached, and the differences found along the way).

1. **First reading.** A reader recorded each difference with both passages quoted exactly. A program accepted a report only if both quotes stood at the cited lines of the cited files. 1455 reports were recorded.
2. **Second reading.** A second reader tried to refute each report by opening the files again: 1155 were confirmed, 240 confirmed in part and 60 refuted. 27 of the reports were added by second readers themselves.
3. **Folding.** Reports that cite the same two passages are one difference. A further 152 sets of reports were folded because a judge ruled them to be the same difference, and 5 reports were kept apart because a judge ruled they were not. That leaves 977 differences that stand and 60 reports that do not.
4. **Final judgment.** 382 differences and refuted reports were ruled on by a final judge — a stronger reader than the first three, given both earlier readings and told to re-open the files and overturn where warranted: every difference a second reader said needs the owner, every one the readers disagreed on, every one that changes a plan, a score, a dollar figure, access or stored history, random samples of the rest (5% of the standing ones, 20% of the refuted ones), and every one on which the third reader disagreed with the second.
5. **Third reading.** The other 348 differences and refuted reports were read a third time, by a reader of the first kind working to the final judge's instructions. In all, the third reader ruled on 355 and disagreed with the second reader on 26 (7%); each of those went to the final judge, who sided with the third reader in 0, with the second in 0 and with neither in 1.
   307 differences or refuted reports have been read twice only.
6. **Completeness.** Readers and judges often mention a difference in their closing notes without recording it. All 301 closing notes were therefore read again, in 2 passes: 172 mentions, of which 127 were already in the register, 30 were not differences when checked against the files, and 17 were real and missing; those were recorded and went through the same readings (units `SJ` and `SK`).

**What the final judgment changed** (measured, by why a difference was sent to the judge):

| sent to the final judge because | judged | stands | stands in part | does not stand | recommended reading changed | owner question removed | owner question added |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| a reader asked for the owner, or readers disagreed | 154 | 124 | 29 | 1 | 98 | 110 | 0 |
| it changes a plan, a score or a dollar figure | 148 | 110 | 36 | 2 | 17 | 7 | 1 |
| it changes access or stored history | 112 | 88 | 22 | 2 | 7 | 4 | 0 |
| random sample of the other standing differences | 31 | 23 | 8 | 0 | 4 | 1 | 0 |
| random sample of the refuted reports | 10 | 0 | 1 | 9 | 0 | 0 | 0 |

The two samples are the measure of what was *not* sent to the judge. Of 31 standing differences drawn at random, the judge found 0 that do not stand, narrowed 8 to a part and changed the recommended reading in 4. Of 10 refuted reports drawn at random, 9 stayed refuted and 1 were reinstated at least in part.

| unit | what | first reading | reports | stand | did not stand | not second-read | detail |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| SA | differences noticed while answering the owner's economics addendum of 2026-12-04 | complete | 2 | 2 | 0 | 0 | [detail](spec_conflicts/detail/SA.md) |
| SC | the two conflicts recorded on 2026-12-04 before the full check (SC-01, SC-02) | complete | 2 | 2 | 0 | 0 | [detail](spec_conflicts/detail/SC.md) |
| SJ | differences that readers and judges mentioned in their notes but had not recorded (completeness pass) | complete | 12 | 12 | 0 | 0 | [detail](spec_conflicts/detail/SJ.md) |
| SK | differences that later judges and readers mentioned in their notes but had not recorded (second completeness p | complete | 5 | 5 | 0 | 0 | [detail](spec_conflicts/detail/SK.md) |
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
| R13 | R13 | not finished | 0 | 0 | 0 | 0 | [detail](spec_conflicts/detail/R13.md) |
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
- **Expected error in what was not sent to the final judge.** The sample above is small (31 standing differences, 10 refuted reports). On it, no standing difference was overturned outright, about one in 4 was narrowed to a part, and the recommended reading changed in about one in 8. The third reading was added to catch these cases; it disagreed with the second reader on 7% of what it read, and those went to the judge. Some wrong details will remain among the entries marked "third reading" or "second reader" in the lists.
- **Line numbers** are those of specification commit `d6ba4aaa7509`. After any edit, `sc.py recheck` finds the entries whose passages have moved or changed.
- **The owner's brief** (2026-12-04) differs from the specification in several places (fleet cap, cycle handling, the 15-minute limit, when the run starts, per-job points, retention). Those are not differences inside the specification and are not listed here; they are in `BRIEF_RECONCILIATION.md` and, for the economics, in `BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md`, next to this page.
- **Open at the time of rendering:** 25 difference(s) where the third reader disagrees and the final judge has not ruled yet; 28 folded difference(s) whose rulings still differ in a detail; 0 report(s) not yet second-read.

## 7. How to re-run

The ledger, the rulings and the tools are in [`spec_conflicts/`](spec_conflicts/README.md); the instructions each kind of reader received are in [`spec_conflicts/METHOD_READER_INSTRUCTIONS.md`](spec_conflicts/METHOD_READER_INSTRUCTIONS.md).

```bash
python3 focus-app/docs/execution/spec_conflicts/tools/sc.py status      # every unit: reports, second readings, refuted
python3 focus-app/docs/execution/spec_conflicts/tools/sc.py recheck     # which recorded quotes no longer stand at their lines
python3 focus-app/docs/execution/spec_conflicts/tools/consolidate.py merge        # counts by class and by what a difference affects
python3 focus-app/docs/execution/spec_conflicts/tools/consolidate.py reliability  # the table above, recomputed
python3 focus-app/docs/execution/spec_conflicts/tools/consolidate.py render focus-app/docs/execution   # re-render these pages
```
