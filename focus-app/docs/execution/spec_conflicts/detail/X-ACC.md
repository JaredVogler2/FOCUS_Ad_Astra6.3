# X-ACC — requirements and acceptance cases across stages

Checked: read completely. Findings recorded: 18 (confirmed 14, confirmed in part 3, refuted 1, not yet second-read 0).

**What was read:** Census script tools/census/X-ACC.py over AGENTS/CLAUDE/README, prompts, docs/reference, 00_SCHEMA_GUIDE, schema YAML/JSON, sql/programmability, sql/tests, sql/seed, fixtures/policies, fixtures/economics, tools, .github: 5247 occurrences of 253 distinct C/A ids in 109 files. Compared catalog register (C01-C70 stages/cases) and case bullets (182 cases) against every prompt header (Needs / Requirement IDs / Acceptance cases), every prompt section 9, prompt 31 section 6.6 case register (182 rows), prompts/README stage table, reference-page case tables (12_GRIDIRON §16, 07_CERTIFICATION §12, prompt 09-12 case bullets: texts identical to the catalog), undefined ids, cases named by no stage prompt. 335 candidates in 190 groups all reviewed; expected values of numeric cases recomputed.

<a id="x-acc-03"></a>
## X-ACC-03 — Acceptance case A33 (one inspector, two aircraft): the release register names stage 12 only, the catalog stages 12 and 15

*behavior — two parts of the build would not fit together (names, fields, codes, formats); final judgment: stands*

The acceptance catalog says the case 'one inspector is never booked on two aircraft at once, and the waiting crew is charged' is proved in two stages: the quality stage and the scheduler stage. The release checklist lists only the quality stage, and the scheduler stage has no test for it. As written, the case could be recorded as passed on half its evidence, and a failure would be sent to the wrong stage. Two neighbouring cases (A143 and A212) have the same kind of slip.

- **A** [`docs/reference/13_ACCEPTANCE_CATALOG.md:130`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L130): `**A33 · 12, 15**`
- **B** [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:216`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L216): `| A33 | 12 | U, I | — |`
  - also (A) [`prompts/15_WHOLE_FLEET_SCHEDULER.md:7`](../../../../../prompts/15_WHOLE_FLEET_SCHEDULER.md#L7): `A33 (scheduling side: stage 12 builds the QA phases; the inspector-overlap and retained-crew`
  - also (A) [`prompts/12_QUALITY_AND_PHASES.md:563`](../../../../../prompts/12_QUALITY_AND_PHASES.md#L563): `A33 marked *partial (demand side; ledger half at stage 15)*`
- **What depends on it:** focus/release/case_register.json is generated from the prompt 31 table; with stage 12 only, the runner never requires the inspector-overlap / retained-crew WAIT half at stage 15, and A33 can be judged passed on stage 12's partial evidence. Prompt 15 §9 (L370-401) names no A33 test although its header says the case is proved there.
- **If the wrong side is built:** The generated case register never requires the inspector-overlap and waiting-crew half at stage 15, so A33 can be called passed on the stage 12 evidence alone, and the acceptance report names the wrong owning stage for a failing A33, A143 or A212.
- **Recommended reading:** reading A (docs/reference/13_ACCEPTANCE_CATALOG.md). docs/reference/13_ACCEPTANCE_CATALOG.md line 130 (rank 6) over the table of prompts/31 (rank 7); prompts 12 and 15, the stages that build the two halves, agree with the catalog. For A212 the catalog's own requirement row C40 (line 51) and prompt 06 decide.
- **Smallest correction:** prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md line 216: '| A33 | 12 | U, I | — |' -> '| A33 | 12, 15 | U, I | — |'; line 312: '| A143 | 20 | I | — |' -> '| A143 | 19, 20 | I, S | — |'. prompts/15_WHOLE_FLEET_SCHEDULER.md section 9: add the row '| `test_a33_one_inspector_never_overlaps_and_wait_duty_booked` | two aircraft need the one qualified inspector at once, `qa.crew_during_ip = WAIT` -> no inspector overlap; the retained crew carries WAIT duty until the inspection ends, booked atomically | A33 |'. docs/reference/13_ACCEPTANCE_CATALOG.md line 293: '**A212 · 14**' -> '**A212 · 14, 06**'.
- **Second reader:** Catalog L130 gives A33 to stages 12 and 15. Prompt 12 L514-515 and L563 record A33 as partial at 12 and say to re-observe it at the stage 15 gate. Prompt 15's header (L7) claims the scheduling side, but its §9 has no A33-tagged test (grep: A33 appears only at L7; L235 states the WAIT-duty rule untested). Prompt 31 L216 gives stage 12 only, and case_register.json is generated from that table (L177-178).
- **Final judgment:** Checked 13 line 130 (A33 belongs to stages 12 and 15), prompts/12 lines 514-515 and 563 (A33 is recorded as partial at stage 12 and re-observed at the stage 15 gate), prompts/15 lines 7-8 and 234-235 (the header claims the scheduling side of A33; the WAIT-crew rule is stated; section 9 has no test tagged A33), and prompts/31 lines 177-180 and 216 (case_register.json is generated from the prompt's own table, which gives A33 stage 12 only; the catalog is consulted only for cases added later). The three reports agree on A33 once their side labels are aligned: the catalog is right. They also carry two neighbouring slips in the same table: A143 (13 line 261: 19, 20; prompts/19 line 6 claims it; register line 312: 20) where the catalog is right, and A212 (13 line 293: 14; register line 338: 14, 06) where the register is right, because the catalog's own requirement row C40 (13 line 51) lists stages 14, 06 and prompts/06 line 9 claims the capture side.
- reported 3 times (X-ACC-03, X-TEST-09, P31-09); related: X-ACC-10

<a id="x-acc-05"></a>
## X-ACC-05 — Case A212 (stored rate table captured and enforced) is stage 14 only in its catalog entry, but stages 06 and 14 everywhere else

*editorial — two parts of the build would not fit together (names, fields, codes, formats); third reading: stands*

The check that every data run captures the owner's stored airline rate table, and that an aircraft is priced only when its rate matches that table, is listed in one place as belonging to the cost stage only. Everywhere else it is shared between the data-capture stage and the cost stage, and the data-capture stage already tests its half. Nothing changes in the plant; only which stage reports the check.

- **A** [`docs/reference/13_ACCEPTANCE_CATALOG.md:293`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L293): `**A212 · 14**`
- **B** [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:338`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L338): `| A212 | 14, 06 | U, S | LG-06 |`
  - also (B) [`prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md:9`](../../../../../prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md#L9): `A212 (capture side)`
  - also (B) [`docs/reference/13_ACCEPTANCE_CATALOG.md:51`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L51): `| 14, 06 | A73, A211, A212 |`
- **What depends on it:** Whether stage 06's gate must observe A212 (every source run captures the active stored rate revision) or only stage 14's; case_register.json differs.
- **If the wrong side is built:** If the bullet is read alone, stage 06's capture-side proof of A212 may go unrecorded in evidence/06.
- **Recommended reading:** reading B (prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md). Within the acceptance catalog (rank 6) its own C40 register row says 14, 06; prompt 31 (which generates the case register) and prompt 06, the stage that builds the capture, agree. Only the bullet is stale.
- **Smallest correction:** docs/reference/13_ACCEPTANCE_CATALOG.md L293: '**A212 · 14**' -> '**A212 · 06, 14**'.
- **Second reader:** Catalog bullet L293 says 'A212 · 14'. The same catalog's C40 row (L51, stages '14, 06', cases including A212), prompt 31 L338 ('14, 06') and prompt 06 L9 ('A212 (capture side)') all add stage 06. Prompt 06 L186 builds the capture of econ_rate_table / econ_customer_operator, the first half of A212. Prompt 14 L9 and L138/L544 cover the pricing half.
- **Third reader:** Catalog bullet L293 says 'A212 · 14'; the same catalog's C40 row (L51, stages '14, 06', cases A73, A211, A212), prompt 31's register L338 ('14, 06'), prompt 06 L9 ('A212 (capture side)') and prompt 06's test L467 (tagged A212) give it to stage 06 as well. Only the bullet differs; the neighbouring A206 bullet uses the two-stage form.
- related: Q12-01

<a id="x-acc-06"></a>
## X-ACC-06 — Case A136 (proposed substitution credit) is assigned to stage 22 by the catalog and release register, but stage 22 neither claims nor tests it

*behavior — two parts of the build would not fit together (names, fields, codes, formats); confirmed in part; final judgment: stands in part*

One of the three scoring proposals still waiting for your decision has an acceptance test that the catalogue and the release checklist assign to the scoring stage as well as to the later scoring-lab stage. The scoring stage's own instructions do not mention that test, and the scoring decision page keeps it in the lab until you decide. Nothing changes for any team's score; the only effect is that the release check would look for a test result that the scoring stage never produces.

- **A** [`docs/reference/13_ACCEPTANCE_CATALOG.md:255`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L255): `**A136 · 22, 30 (22 after OD-21c)**`
- **B** [`docs/reference/13_ACCEPTANCE_CATALOG.md:244-245`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L244): `` A134–A136 are proven by their `tools/` tests until the owner decides OD-21; on approval ``
  - also (A) [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:309`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L309): `| A136 | 22, 30 | U | OPT-06 |`
  - also (B) [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:99`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L99): `` Until the owner decides OD-21, A134–A136 are proven by their `tools/` tests ``
  - also (B) [`docs/reference/15_SCORING_POLICY_DECISION.md:577`](../../../../../docs/reference/15_SCORING_POLICY_DECISION.md#L577): `A134–A136 move into stages 21–23`
- **What depends on it:** Whether stage 22's gate must observe SP-B3 tiered substitution credit (a proposed, undecided score rule) before OD-21c, or only stage 30's lab tests do; prompt 22 names A136 nowhere, so a stage-22 requirement cannot be met as written.
- **If the wrong side is built:** Stage 31's register expects an A136 result in stage 22's evidence that stage 22 is never asked to produce, so the release check fails or the builder adds an unspecified test; if instead A136 were added to stage 22, page 15's stage table and prompt 22 would both need changing for no gain, since the same vectors are proven in stage 30.
- **Recommended reading:** reading B (docs/reference/13_ACCEPTANCE_CATALOG.md). docs/reference/15_SCORING_POLICY_DECISION.md section 9 (stage 22 cases are A129-A131; A134-A136 move into stages 21-23 only on OD-21) and docs/reference/16_SCORING_LAB_TESTING_GUIDE.md section 12 (the A136 tests are lab tests), both rank 5, outrank the catalog bullet (rank 6) and the register in prompt 31 (rank 7); prompt 22, the stage concerned, agrees with them.
- **Smallest correction:** docs/reference/13_ACCEPTANCE_CATALOG.md line 255: '**A136 · 22, 30 (22 after OD-21c)**' -> '**A136 · 30 (22 after OD-21c)**'. prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md line 309: '| A136 | 22, 30 | U | OPT-06 |' -> '| A136 | 30 (22 after OD-21c) | U | OPT-06 |'. No change to prompt 22.
- **Second reader:** Refuted part: putting A136 at stage 22 does not let an undecided rule into production. Stage 22 builds tools/right_work_score.py with the SP-B3 variant `--variant must-only` outside focus/ (prompt 22 L53; 15_SCORING_POLICY_DECISION §9 row 22, L572). A136 tests exactly that tool ('right_work_score.py --variant must-only'). So a stage-22 proof is a tools/ test, as catalog L244-245 and prompt 31 L99 require. Prompt 22 L159-160 keeps SP-B3 out of focus/. Part that stands: prompt 22's header (L7-8) and §9 never name A136. Its only related test (L392, tagged A131) checks reproduction at w_M 0.80, not the §6.3 table vectors A136 asks for. Stage 22 therefore cannot record A136, which the catalog and the prompt 31 register (L309) give it.
- **Final judgment:** The conflict as first stated does not stand: the section rule (13_ACCEPTANCE_CATALOG.md:244-245, 'A134-A136 are proven by their tools/ tests until the owner decides OD-21') is not broken by a stage-22 proof, because stage 22 builds tools/right_work_score.py with the SP-B3 variant outside focus/ (prompts/22_SCORING_AND_ROLLUPS.md:53; 15_SCORING_POLICY_DECISION.md section 9, row 22) and prompt 22 rule 19 (lines 159-160) keeps SP-B3 out of focus/. The part that stands: the catalog bullet (13:255, 'A136 · 22, 30 (22 after OD-21c)') and the release register (prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:309, 'A136 | 22, 30') give A136 to stage 22 now, while prompt 22 neither claims it (header lines 7-8: A129, A130, A131) nor tests its vectors (line 392 only checks equality with the stored score at w_M 0.80, under A131) nor reports it (line 427), and the stage table of page 15 (section 9, row 22) lists 'A129-A131' for stage 22 and moves A134-A136 into stages 21-23 only 'on OD-21a/b/c'. Page 16 section 12 (lines 619-621) places the three A136 tests in the scoring lab, which prompt 30 builds (prompts/30:8 and :309). I overturn the second reader's recommendation: he cited row 22 of page 15 section 9 for adding A136 to stage 22, but that row's case column reads 'A129-A131'; the higher-ranked pages put A136's proof in stage 30 until OD-21c, exactly like A134 and A135. Matter corrected from SCORE to INTERFACE: SP-B3 stays outside the product under either reading and no score changes.
- related: R15-02

<a id="x-acc-09"></a>
## X-ACC-09 — Prompt 07 claims and tests case A37 (activation caps); the catalog and the release case register give A37 to stage 13 only

*editorial — no effect on what is built; third reading: stands*

The workforce stage says it proves the acceptance case 'a team of 0, 1, 2 or 10 available people may activate exactly 0, 0, 1 or 8', and it has a check for exactly that; the master case list and the release checklist say only the duty-ledger stage proves it. Nothing in the plant changes; only which stage's evidence report holds the result.

- **A** [`prompts/07_WORKFORCE_AND_POOLS.md:10`](../../../../../prompts/07_WORKFORCE_AND_POOLS.md#L10): `A08, A09, A10, A37, A64, A241, A242, A247, A250`
- **B** [`docs/reference/13_ACCEPTANCE_CATALOG.md:134`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L134): `**A37 · 13**`
  - also (A) [`prompts/07_WORKFORCE_AND_POOLS.md:520`](../../../../../prompts/07_WORKFORCE_AND_POOLS.md#L520): `` | `test_a37_caps_on_deduplicated_admitted_denominator` | ``
  - also (B) [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:220`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L220): `| A37 | 13 | U | — |`
  - also (B) [`docs/reference/13_ACCEPTANCE_CATALOG.md:28`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L28): `| 13, 15, 18 | A37, A38 |`
- **What depends on it:** Only where the A37 result is recorded (evidence/07 vs evidence/13) and which stage gate holds it; prompt 07 computes N and the cap (R07.15) so its test is real, but the catalog does not list 07 for A37 or C17.
- **If the wrong side is built:** Only whether evidence/07 or evidence/13 holds the A37 result; the release runner's case register would not expect stage 07's record.
- **Recommended reading:** both readings can stand together once the wording is aligned. Both texts stand once the catalog (rank 6) and the case register list both stages, as the catalog does for other shared cases; prompt 07 genuinely tests the case.
- **Smallest correction:** docs/reference/13_ACCEPTANCE_CATALOG.md line 134: '**A37 · 13**' -> '**A37 · 07, 13**'; prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md line 220: '| A37 | 13 | U | — |' -> '| A37 | 07, 13 | U | — |'
- **Second reader:** Prompt 07's header (L10) claims A37 without a qualifier and its §9 has test_a37_caps_on_deduplicated_admitted_denominator (L520). The catalog (L134, and C17 at L28) and prompt 31 L220 give A37 to stage 13 only. Prompt 07 does build the activation caps (focus/data/pools.py, L7), so its test is real. The two texts disagree only on where the case is recorded. Nothing is built differently.
- **Third reader:** Prompt 07's header (line 10) claims A37 without qualification, tests it (line 520 test_a37_caps_on_deduplicated_admitted_denominator, exactly the catalog's N = 0, 1, 2, 10 -> 0, 0, 1, 8) and records it in its evidence report (line 568); the catalog (line 134 'A37 · 13') and the prompt-31 case register (line 220) give A37 to stage 13 only. Other shared cases are written with several stages (A206 · 06, 14), so the catalog line is incomplete rather than a rule against stage 07. Only where the result is recorded differs.
- related: P07-16

<a id="x-acc-10"></a>
## X-ACC-10 — Stage 08 lists cases A34, A41, A64 and requirement C14 as its own; the catalog's stage tags give them to other stages

*editorial — no effect on what is built; final judgment: stands*

The certification step lists three acceptance cases and one requirement as its own, while the acceptance list assigns them to the crew-selection step and the stand-in support steps. The certification step only checks the certificate half of each. Nothing in the plant or in any plan changes; the only effect is which stage's progress report records the result.

- **A** [`prompts/08_CERTIFICATIONS_AND_ELIGIBILITY.md:10`](../../../../../prompts/08_CERTIFICATIONS_AND_ELIGIBILITY.md#L10): `A13, A14, A34, A41, A64, A243`
- **B** [`docs/reference/13_ACCEPTANCE_CATALOG.md:131`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L131): `**A34 · 13**`
  - also (B) [`docs/reference/13_ACCEPTANCE_CATALOG.md:138`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L138): `**A41 · 13**`
  - also (B) [`docs/reference/13_ACCEPTANCE_CATALOG.md:170`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L170): `**A64 · 07, 18, 29**`
  - also (A) [`prompts/08_CERTIFICATIONS_AND_ELIGIBILITY.md:524`](../../../../../prompts/08_CERTIFICATIONS_AND_ELIGIBILITY.md#L524): `` `test_a34_count_seats_are_distinct_people` ``
- **What depends on it:** Only which stage gate records A34/A41/A64; prompt 08 tests the eligibility halves (distinct seats, usable-cert counts, virtual holdings) while the catalog places the cases at crew selection (13) and the virtual-pool stages.
- **If the wrong side is built:** Only which stage report records these cases; at worst stage 08 is held open for observations that belong to stage 13.
- **Recommended reading:** both readings can stand together once the wording is aligned. The catalog (rank 6) keeps case ownership over a prompt header (rank 7); a qualifier in prompt 08's header, in the form prompts 06, 13 and 14 already use, makes both true and leaves the stage 31 case register unchanged.
- **Smallest correction:** prompts/08_CERTIFICATIONS_AND_ELIGIBILITY.md lines 9-10: 'Requirement IDs: C05, C06, C14, C22, C34, C35' -> 'Requirement IDs: C05, C06, C14 (crew-count input; owned by 09, 12, 13, 18), C22, C34, C35'; 'A34, A41, A64,' -> 'A34 and A41 (eligibility side; owned by 13), A64 (eligibility side; owned by 07, 18, 29),'.
- **Second reader:** Prompt 08's header (L10) claims A34, A41 and A64 without qualification and tests the eligibility halves (for example L524). The catalog gives A34 (L131) and A41 (L138) to stage 13 and A64 (L170) to stages 07, 18 and 29. This is a difference of attribution only.
- **Final judgment:** prompts/08 lines 9-10 list C14 and A34, A41, A64 without qualification. docs/reference/13_ACCEPTANCE_CATALOG.md tags A34 and A41 with stage 13 only (lines 131, 138), A64 with 07, 18, 29 (line 170) and C14 with 09, 12, 13, 18 (line 25); prompts/31 lines 217, 224, 247 follow the catalog. I overturn the REFUTED verdict on P08-22: the catalog's stage tags are meant to list every contributing stage (A33 - 12, 15; A206 - 06, 14; A22 - 10, 13), and the other prompts mark a partial contribution to a case owned elsewhere with a qualifier (prompt 06 'A48 (lineage groundwork), A73 (row builder)'; prompt 13 'A22 (the ledger part)'; prompt 14 'A206 (with 06)'), so prompt 08's bare claim does differ from the catalog. But it is attribution only: prompt 08 really tests the eligibility half (lines 511, 524-526, 530), and the catalog's own requirement register links stage 08 to these cases (C06 - 07, 08, 13, 18 with A34, line 17; C22 - 08, 13, 15 with A41, line 33; C35 - 07, 08, 18, 29 with A64, line 46). Nothing built or computed changes. Both reports are the same difference; P08-22 adds C14.
- reported 2 times (X-ACC-10, P08-22); related: R10-15, X-ACC-03

<a id="x-acc-11"></a>
## X-ACC-11 — The scheduler stage claims the exact-cost case and the large benchmark case outright; the catalog gives them to the economics and benchmark stages

*editorial — no effect on what is built; third reading: stands*

The scheduler stage lists as its own the test case proving that exact dollars beat a weighted shortcut, and the large 51/100/150/300-aircraft benchmark; the acceptance register gives the first to the economics stage and the second to the later benchmark stage. The scheduler only shows part of each. Nothing in the plant changes; marking them as partial keeps the scheduler checkpoint from waiting on a benchmark that is built later.

- **A** [`prompts/15_WHOLE_FLEET_SCHEDULER.md:6-7`](../../../../../prompts/15_WHOLE_FLEET_SCHEDULER.md#L6): `A26, A38, A44, A45, A47`
- **B** [`docs/reference/13_ACCEPTANCE_CATALOG.md:145`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L145): `**A45 · 14**`
  - also (A) [`prompts/15_WHOLE_FLEET_SCHEDULER.md:7`](../../../../../prompts/15_WHOLE_FLEET_SCHEDULER.md#L7): `A70, A79, A96`
  - also (B) [`docs/reference/13_ACCEPTANCE_CATALOG.md:176`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L176): `**A70 · 30**`
  - also (B) [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:253`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L253): `| A70 | 30 | N | — |`
- **What depends on it:** Stage 15 would hold the whole-WIP 51/100/150/300 benchmark (A70) at its own gate before stage 30 builds the benchmark suites, and record A45 although the exact evaluator is stage 14's; the register never asks stage 15 for either.
- **If the wrong side is built:** Stage 15 might try to pass the full benchmark before stage 30 builds the suites, or record A70 as passed on the smoke run alone.
- **Recommended reading:** reading B (docs/reference/13_ACCEPTANCE_CATALOG.md). The acceptance catalog (rank 6) and its register in prompt 31 own case-to-stage assignment over prompt 15 (rank 7); the header already uses qualifiers for partial observations.
- **Smallest correction:** prompts/15_WHOLE_FLEET_SCHEDULER.md lines 6-7: 'A45' -> 'A45 (scheduler side)' and 'A70' -> 'A70 (51-aircraft smoke; full benchmark at stage 30)' (same edit as in group P15-21).
- **Second reader:** Prompt 15's header (L6-7) claims A45 and A70 without qualification and has tests tagged with both: L383 for A45, and L399-400 for A70, where the 51-aircraft case runs in the default suite and the others are marked benchmark. The catalog gives A45 to 14 (L145) and A70 to 30 (L176); prompt 31 L253 gives A70 to 30. Stage 15 provides the benchmark CLI, so these are partial observations. Only attribution differs.
- **Third reader:** Prompt 15 header (lines 6-7) claims A45 and A70 without qualification and tags tests with them (lines 383, 399-400); the catalog gives A45 to stage 14 (line 145) and A70 to stage 30 (line 176), and the register in prompt 31 agrees (lines 228, 253). Prompt 30 builds the benchmark suites including the 51-aircraft default case (lines 295-297); stage 15 only runs the 51-aircraft smoke (line 430). The exact evaluator of A45 is stage 14's; stage 15 observes it from the scheduler side, the same way the header already qualifies A47 '(search paths)' and A33 '(scheduling side)'. Attribution only.
- related: P14-12, P15-07, P15-21, X-ACC-18

<a id="x-acc-12"></a>
## X-ACC-12 — Prompt 04 claims acceptance case A98 (app cannot accept a plan) outright; the catalog and prompt 31 assign it to stages 19 and 20

*editorial — no effect on what is built; third reading: stands*

The storage step claims the check that the web application can never approve a plan, while the acceptance list gives that check to the two plan-approval steps. The storage step does set up the database permissions behind the check, so both are true once the storage step's claim is marked as its part only; nothing in operation changes.

- **A** [`prompts/04_SQL_SERVER_PERSISTENCE.md:6`](../../../../../prompts/04_SQL_SERVER_PERSISTENCE.md#L6): `A89, A90, A98, A100 (groundwork)`
- **B** [`docs/reference/13_ACCEPTANCE_CATALOG.md:210`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L210): `**A98 · 19, 20**`
  - also (B) [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:281`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L281): `| A98 | 19, 20 | S | LG-03 |`
  - also (B) [`docs/reference/13_ACCEPTANCE_CATALOG.md:79`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L79): `| 19, 20 | A98 |`
- **What depends on it:** Only where A98 is recorded; stage 04 can test the grant (prompt 04 §9 test_role_matrix_positive_and_negative) but the register/catalog do not list stage 04 for A98 or C68.
- **If the wrong side is built:** Only where A98 evidence is recorded in the traceability matrix.
- **Recommended reading:** both readings can stand together once the wording is aligned. The catalog (rank 6) owns the stage assignment; the schema guide's grant test line shows stage 04 proves the grant side, so a qualifier reconciles both.
- **Smallest correction:** prompts/04_SQL_SERVER_PERSISTENCE.md line 6: 'A89, A90, A98, A100 (groundwork)' -> 'A89, A90, A98 (grant side; owned by 19, 20), A100 (groundwork)'.
- **Second reader:** Prompt 04's header (L6) claims A98, while A100 in the same list carries '(groundwork)'. The catalog (L210, C68 at L79) and prompt 31 L281 give A98 to stages 19 and 20. Stage 04 installs the grants and can test the denial, so only attribution differs.
- **Third reader:** Prompt 04 line 6 lists A98 without a qualifier, while catalog line 210 (and C68 at line 79) and prompt 31 line 281 assign A98 to stages 19 and 20. Stage 04 does install the acceptance procedure and runs sql/tests/04_grants_test.sql, which the schema guide (line 148) says proves A89 and A98, so stage 04 legitimately observes the grant side; only the attribution differs. Distinct from P04-20 (requirement ids, not acceptance cases).
- related: P04-20, P22-12, X-ACC-14

<a id="x-acc-13"></a>
## X-ACC-13 — Prompt 27 lists acceptance case A59 (pooled 60, not the 75 average) as its own, but the catalog and stage 31 give it to stage 22 only

*editorial — no effect on what is built; final judgment: stands*

One acceptance check proves that a score over several team-shifts is pooled (60) and not averaged (75), and that every screen shows the same number. The master list of checks gives it to the scoring stage only; the dashboard stage lists it as its own. Nothing computed or shown changes; the dashboard stage should list it as a screen-side follow-on, as it already does for the other scoring checks.

- **A** [`prompts/27_OPERATIONAL_DASHBOARDS.md:6`](../../../../../prompts/27_OPERATIONAL_DASHBOARDS.md#L6): `cases: A59, A63, A69`
- **B** [`docs/reference/13_ACCEPTANCE_CATALOG.md:162`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L162): `**A59 · 22**`
  - also (A) [`prompts/26_WEB_SHELL_AND_API.md:6`](../../../../../prompts/26_WEB_SHELL_AND_API.md#L6): `(A59/A63 groundwork for stage 27)`
  - also (B) [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:242`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L242): `| A59 | 22 | U, I | LG-08 |`
- **What depends on it:** Whether the pooled-60-not-75 surface parity (team, factory, history surfaces agree) is a stage-27 gate item or only stage 22's; the register never asks stage 27 for A59.
- **If the wrong side is built:** Only which stage's evidence report is counted as the proof of A59 in the release traceability table.
- **Recommended reading:** reading B (docs/reference/13_ACCEPTANCE_CATALOG.md). The acceptance catalog (rank 6), mirrored by the stage-31 table, assigns A59 to stage 22; prompts 26 and 27 (rank 7) follow. Prompt 27's existing 'UI side of' list is the pattern for stage-22 cases it re-checks on screen.
- **Smallest correction:** prompts/27_OPERATIONAL_DASHBOARDS.md line 6: 'cases: A59, A63, A69, A95 (FOCUS palette), A165, A166 (and the UI side of A54, A57, A60,' -> 'cases: A63, A69, A95 (FOCUS palette), A165, A166 (and the UI side of A54, A57, A59, A60,'; prompts/26_WEB_SHELL_AND_API.md line 6: '(A59/A63 groundwork for stage 27)' -> '(groundwork for stage 27: A63 and the UI side of A59)'.
- **Second reader:** Prompt 27's header (L6) claims A59 outright, and prompt 26 (L6) calls A59/A63 'groundwork for stage 27'. The catalog (L162) and prompt 31 L242 give A59 to 22 only. A59's text ('team, factory and history surfaces agree') reaches the UI. Prompt 27 already qualifies A54, A57 and A60 as 'UI side' but not A59.
- **Final judgment:** docs/reference/13_ACCEPTANCE_CATALOG.md line 162 ('A59 · 22') and the stage-31 table (prompts/31 line 242, 'A59 | 22') give A59 to stage 22 only, and prompt 22 lines 7 and 360 claim and test it. prompts/27 line 6 lists A59 among its own cases (also lines 35 and 352) and prompts/26 line 6 calls it 'groundwork for stage 27'. Stage 27 legitimately checks the screen side (its test_layout_parity is tagged A63, A59, as is docs/reference/11_UI_AND_API.md line 678), but that is exactly what prompt 27's own 'UI side of' list is for: it already holds A57 and A60, which the catalog also gives to stage 22 only, whereas the cases it claims outright (A63, A69, A95, A165, A166) all carry 27 in the catalog. So only the header list is out of step. I change the second reader's BOTH_COMPATIBLE to B: the catalog is right as written and only the prompts move. The related R08-04 is a different difference (rule-to-case mapping in page 08).
- related: R08-04

<a id="x-acc-14"></a>
## X-ACC-14 — The requirement register assigns about 22 requirements to stages whose prompt headers do not list them (e.g. C07 at 04, C28 at 20, C50/C51 at 22)

*editorial — no effect on what is built; third reading: stands*

The acceptance list says which build stage delivers each requirement. The instructions for several stages leave some of those requirements out of their own summary line, for example the stage that builds the database does not mention the home-team inference it is listed for. The work itself is still described in the stages, so nothing in the plant changes; the traceability report may miss a label for a stage.

- **A** [`docs/reference/13_ACCEPTANCE_CATALOG.md:18`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L18): `| C07 | Mechanic home-team inference computed in SQL Server | 07, 04 | A08, A09 |`
- **B** [`prompts/04_SQL_SERVER_PERSISTENCE.md:5`](../../../../../prompts/04_SQL_SERVER_PERSISTENCE.md#L5): `Requirement IDs: C59, C60, C68, C70`
  - also (A) [`docs/reference/13_ACCEPTANCE_CATALOG.md:39`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L39): `| C28 | Two-day delivery hysteresis and distinct-run persistence | 16, 20 | A49, A50 |`
  - also (B) [`prompts/20_PRESHIFT_PIPELINE.md:5`](../../../../../prompts/20_PRESHIFT_PIPELINE.md#L5): `Requirement IDs: C44, C47, C48, C49, C68, C69, C66 (receipt fields)`
  - also (A) [`docs/reference/13_ACCEPTANCE_CATALOG.md:61`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L61): `| 21, 22 | A82 |`
  - also (B) [`prompts/22_SCORING_AND_ROLLUPS.md:7`](../../../../../prompts/22_SCORING_AND_ROLLUPS.md#L7): `C31, C39, C52, C53, C54, C55, C67`
- **What depends on it:** Prompt 31's TRACEABILITY.md maps C-id -> rule modules -> tests per stage; a stage whose header omits a requirement the register gives it writes no tagged rule or test for it. Full list (register stage, header lacks): 04 C07 C09; 12 C02 C14; 15 C08 C11 C13 C17 C20 C21 C22 C38; 19 C34; 20 C28; 22 C30 C50 C51; 26 C31 C39; 27 C32. (Prompt 02 and 18 headers cover every requirement by an explicit catch-all and are not counted.)
- **If the wrong side is built:** Per-stage traceability rows lack a requirement tag the register gives that stage.
- **Recommended reading:** reading A (docs/reference/13_ACCEPTANCE_CATALOG.md). The register in 13 (rank 6) is the requirement authority; prompt headers (rank 7) are summaries and must carry the register's ids (13 line 3).
- **Smallest correction:** Add to the Requirement IDs headers: prompts/04 line 5 'C07, C09'; prompts/12 line 12 'C02, C14'; prompts/15 line 6 'C08, C11, C13, C17, C20, C21, C22, C38'; prompts/19 line 5 'C34'; prompts/20 line 5 'C28'; prompts/22 line 7 'C30, C50, C51'; prompts/26 lines 5-6 'C31, C39'; prompts/27 line 5 'C32'.
- **Second reader:** Sampled the pairs. C07 is registered for 04 (L18) but prompt 04's header (L5) lacks it. C28 is registered for 20 (L39) but prompt 20's header (L5) lacks it. C50 is registered for 21 and 22 (L61) but prompt 22's header (L7) lacks it. Prompt 31's traceability (L43, L115) works from code and tests, so a missing header tag only weakens per-stage tagging. The rules themselves are still built.
- **Third reader:** Spot-checked: register 13:18 gives C07 to stage 04, prompt 04:5 lists C59, C60, C68, C70; 13:13 and 13:25 give C02 and C14 to stage 12, prompt 12:12 lists C10, C11; 13:45 gives C34 to 19, prompt 19:5 lacks it; 13:61-62 give C50/C51 to 22, prompt 22:7 lacks them; 13:43 gives C32 to 27, prompt 27:5 lacks it; prompt 15:6 lacks C08, C11, C13, C17, C20-C22, C38. The register says a requirement is built at a stage and that stage's header, which 13:3 says must tag rules with C-ids from the register, omits it. Prompt 31 traceability works from code and test markers (31:34, 31:113), so only tagging is weakened. Agree with both earlier readers.
- related: P04-20, X-ACC-12

<a id="x-acc-15"></a>
## X-ACC-15 — Stage headers claim requirement numbers (e.g. C59 in stages 03, 05, 06, 09, 20, 26) that the requirement register lists under other stages only

*editorial — no effect on what is built; final judgment: stands*

Each stage instruction opens with the list of requirement numbers it works on, and the requirement register has a column naming the stages for each requirement. About twenty-five of those pairings appear in a stage header but not in the register. Nothing that is built, tested or stored depends on the register's stage column, so this is a bookkeeping mismatch only.

- **A** [`prompts/05_SOURCE_CONTRACTS_AND_WIP_CENSUS.md:9`](../../../../../prompts/05_SOURCE_CONTRACTS_AND_WIP_CENSUS.md#L9): `Requirement IDs: C46, C59, C60, C70`
- **B** [`docs/reference/13_ACCEPTANCE_CATALOG.md:70`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L70): `| 04, 31 | A89 |`
  - also (A) [`prompts/07_WORKFORCE_AND_POOLS.md:9`](../../../../../prompts/07_WORKFORCE_AND_POOLS.md#L9): `Requirement IDs: C06, C07, C17, C35`
  - also (B) [`docs/reference/13_ACCEPTANCE_CATALOG.md:28`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L28): `| 13, 15, 18 | A37, A38 |`
- **What depends on it:** Traceability rows (prompt 31 §4 traceability.py) list different owning stages for the same requirement depending on which source is read. Unqualified claims not in the register: 03 C59 C68; 04 C68 C70; 05 C59 C60 C70; 06 C59; 07 C17; 08 C14; 09 C59; 14 C46; 15 C46; 17 C47 C49; 20 C59 C66 C69; 22 C31; 26 C52 C54 C59 C68; 27 C52; 29 C33 C56. Claims the header itself qualifies (groundwork, consumers, timing, 'with') are not counted.
- **If the wrong side is built:** None in the build or in operation; a reviewer comparing the register with the stage headers finds different stage lists for the same requirement.
- **Recommended reading:** both readings can stand together once the wording is aligned. Neither source is wrong about behavior; the register (rank 6) outranks the prompt headers (rank 7), and one sentence in the register that the column names the owning stages reconciles every pair.
- **Smallest correction:** docs/reference/13_ACCEPTANCE_CATALOG.md, after the Part 1 heading (line 8), add: 'The Stages column names the stages that own a requirement; other stages may tag rules and tests with a requirement they contribute to.' (Alternative, larger: add the claiming stages to each row, e.g. line 70 C59 '04, 31' -> '03, 04, 05, 06, 09, 20, 26, 31'; line 28 C17 '13, 15, 18' -> '07, 13, 15, 18'.)
- **Second reader:** This is the inverse of X-ACC-14. Prompt 05's header (L9) claims C59, C60 and C70, while the register gives C59 to 04 and 31 only (L70). Prompt 07's header (L9) claims C17, while the register gives C17 to 13, 15 and 18 (L28). The claims are true contributions, so only attribution differs.
- **Final judgment:** The two lists describe one relation (which stage works on which requirement) and differ: prompts/05 line 9 claims C59, C60 and C70 while docs/reference/13 lines 70, 71 and 81 list stages 04/31, 02/04 and 31; prompts/07 line 9 claims C17 while 13 line 28 lists 13, 15, 18; the first reader lists about 25 such pairs. The refuting reader is right that nothing observable depends on it: 13 line 3 only requires prompts to tag rules with C-IDs from the page, the Stages column is nowhere declared exhaustive, and prompt 31's judgment (lines 108-120) derives requirement coverage from tagged tests and call paths, never from the Stages column. But no passage states that the column lists owners only, so the two lists do read as inconsistent; it stands as an editorial difference only. P06-14 and P18-15 (C59 used for readiness gaps and publication capability) are different: they question whether the id itself is the right one.
- reported 2 times (X-ACC-15, P05-23); related: P06-14, P18-15

<a id="x-acc-17"></a>
## X-ACC-17 — Catalog assigns case A203 (date-only columns stay site-local) to stage 10 too, but the stage-10 prompt never names or records it

*editorial — two parts of the build would not fit together (names, fields, codes, formats); confirmed in part; third reading: stands in part; something referred to is not there*

The acceptance list says one check (dates without a time still become local plant times, even when a data set is marked as UTC) must be proven both when the data is read in and when calendars and control-station windows are built. The calendar stage instructions never mention that check; they prove the same value under another check number. Nothing in the plant changes; only the calendar stage's completion report would be missing one check the list expects there.

- **A** [`docs/reference/13_ACCEPTANCE_CATALOG.md:284`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L284): `**A203 · 05, 10**`
- **B** [`prompts/10_CALENDARS_SHIFTS_AND_CS_WINDOWS.md`](../../../../../prompts/10_CALENDARS_SHIFTS_AND_CS_WINDOWS.md): *(not there — grep -n 'A203' prompts/10_CALENDARS_SHIFTS_AND_CS_WINDOWS.md finds nothing (header L8-9 lists A19-A24, A74, A88, A225-A228; §9 tests name A225 for the same date-only rule))*
  - also (A) [`docs/reference/13_ACCEPTANCE_CATALOG.md:247`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L247): `**A128 · 19, 21, 22**`
  - also (B) [`prompts/22_SCORING_AND_ROLLUPS.md:7-8`](../../../../../prompts/22_SCORING_AND_ROLLUPS.md#L7): `A129, A130, A131`
  - also (A) [`docs/reference/13_ACCEPTANCE_CATALOG.md:185`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L185): `**A76 · 14, 20**`
  - also (B) [`prompts/20_PRESHIFT_PIPELINE.md:6-7`](../../../../../prompts/20_PRESHIFT_PIPELINE.md#L6): `A141, A142,`
- **What depends on it:** Only the stage evidence lists: prompt 22 does test and record A128 (L385, L428) and prompt 20 tests A76 (L315) but neither header names them; prompt 10 never records A203, so evidence/10 lacks a case the catalog and prompt 31 register (L329 '05, 10') require at stage 10.
- **If the wrong side is built:** evidence/10/REPORT.md omits A203, so a stage-10 completeness check against the catalog fails, or A203 is judged only from stage 05; release itself is not blocked because stage 05 records A203.
- **Recommended reading:** reading A (docs/reference/13_ACCEPTANCE_CATALOG.md). The acceptance catalog (rank 6) assigns cases to stages and defines stage completion; prompt 10 (rank 7) must follow it. Prompt 31's register agrees with the catalog.
- **Smallest correction:** prompts/10_CALENDARS_SHIFTS_AND_CS_WINDOWS.md L8-9 header: add 'A203 (with 05)'; tests-table row tagged A225 for the CS-load date-only conversion: 'A225' -> 'A203, A225'; L571-572 report list: add A203. Optional, header only: prompts/22_SCORING_AND_ROLLUPS.md L7-8 add A128; prompts/20_PRESHIFT_PIPELINE.md L6-7 add A76.
- **Second reader:** A203 part stands: catalog L284 and prompt 31 L329 assign A203 to stages 05 and 10, and catalog L5-6 says a stage is not done until its cases are recorded in evidence/<NN>/REPORT.md; prompt 10 never names A203 (header L8-9, tests table L529 and report list L572 name only A225, which tests the same CS-load value). Stage 10's evidence would therefore lack a case the catalog requires there. A128 and A76 parts are header-only omissions: prompt 22 tests A128 (L385) and records it in its report (L428); prompt 20 tests A76 (L315). The body covers them, so nothing different is built or recorded for those two. The runner (prompt 31 L179-180) takes evidence kind from the owning prompt's tests table; A203 has one in prompt 05 L352, so the runner does not refuse it.
- **Third reader:** A203 part stands: catalog L284 and prompt 31 L329 assign A203 to stages 05 and 10, and catalog L5-6 says a stage is not done until its cases are recorded in evidence/<NN>/REPORT.md; prompt 10 never names A203 (header L8-9, tests table, report list L571-572 name A225 for the same CS-load value). The release runner (prompt 31 judge, L105-113) judges per case from any receipt, and prompt 05 L352 tags A203, so the release criterion is not blocked; only stage 10's own evidence lacks the case. The A128 (prompt 22) and A76 (prompt 20) parts do not stand: those prompts test and record the cases in their bodies; only the header summaries omit them, which changes nothing.

<a id="x-acc-18"></a>
## X-ACC-18 — The scheduler stage claims the 'in-progress task keeps its unfinished predecessor' case, which the catalog's case line omits for that stage though its requirement rows include it

*editorial — no effect on what is built; third reading: stands*

The test case where a task already under way still waits for an unfinished task before it is credited to three other stages in the case list, while the scheduler stage also tests it and the register's own requirement rows include the scheduler. Adding the scheduler stage to that case line makes the register agree with itself. Nothing in the plant, schedule or scores changes.

- **A** [`prompts/15_WHOLE_FLEET_SCHEDULER.md:6`](../../../../../prompts/15_WHOLE_FLEET_SCHEDULER.md#L6): `**Acceptance cases:** A26, A38`
- **B** [`docs/reference/13_ACCEPTANCE_CATALOG.md:123`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L123): `**A26 · 11, 18, 21**`
  - also (B) [`prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:209`](../../../../../prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md#L209): `| A26 | 11, 18, 21 | U, I | — |`
  - also (A) [`docs/reference/13_ACCEPTANCE_CATALOG.md:49`](../../../../../docs/reference/13_ACCEPTANCE_CATALOG.md#L49): `| 11, 15, 18, 19, 21 | A26, A47, A53 |`
- **What depends on it:** Only whether stage 15 records A26 at its gate (prompt 15 §9 test_a26_in_progress_keeps_incoming_edge exists); the case register never asks stage 15 for it although C38, whose case it is, lists stage 15.
- **If the wrong side is built:** None observable: at worst stage 15's A26 result is not consulted by the release runner, or a traceability check flags it.
- **Recommended reading:** both readings can stand together once the wording is aligned. The catalog (rank 6) owns case-to-stage assignment and its own C01 and C38 rows already put stage 15 on A26's requirements; adding 15 to the A26 line (and the prompt 31 register) aligns both.
- **Smallest correction:** docs/reference/13_ACCEPTANCE_CATALOG.md line 123: '**A26 · 11, 18, 21**' -> '**A26 · 11, 15, 18, 21**'; prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md line 209: '| A26 | 11, 18, 21 |' -> '| A26 | 11, 15, 18, 21 |' (same edit as in group P15-21).
- **Second reader:** Prompt 15 L6 lists A26 as its acceptance case, tests it (L384) and records it in its report (L435); the catalog case line L123 and the case register prompt 31 L209 give A26 only to stages 11, 18, 21, while the catalog's own requirement rows C01 (L12: stages 11, 15, 18; cases A25, A26) and C38 (L49: 11, 15, 18, 19, 21) include stage 15. The inconsistency is real but harmless: stage 15 recording an extra case breaks nothing, and the runner uses the register's stages only.
- **Third reader:** Prompt 15 header (line 6) claims A26, tests it (line 384, B never placed before A's release on any path) and records it (line 435); the catalog case line 123 and the prompt 31 register line 209 give A26 to stages 11, 18, 21 only, while the catalog's own requirement rows C01 (line 12: 11, 15, 18; cases A25, A26) and C38 (line 49: 11, 15, 18, 19, 21) include stage 15. The catalog disagrees with itself; widening the A26 line aligns it with its C rows and with prompt 15. Harmless attribution.
- related: P14-12, P15-07, P15-21, X-ACC-11

## Reports folded into another entry

- X-ACC-01 — Acceptance cases A79 and A81 measure the pre-shift window to executable ACCEPTANCE, while C49, A141, A147, the pipeline page and prompt 20 end it at the executable FINALIZE commit → see [P20-10](P20.md#p20-10)
- X-ACC-02 — Prompt 22 claims and tests A97 (simulator scores equal score.py) although the catalog gives A97 only to stage 30, which builds the simulator, so stage 22 cannot observe it → see [P22-12](P22.md#p22-12)
- X-ACC-04 — A143 belongs to stages 19 and 20 in the catalog and prompt 19 claims it, but prompt 31's case register gives stage 20 only → see [X-ACC2-03](X-ACC2.md#x-acc2-03)
- X-ACC-07 — The catalog gives the storage-guard cases A121-A127 to stages 21-23 ('the Python side by prompts 21-23'), but no prompt 21, 22 or 23 names, tests or records any of them → see [X-TEST-18](X-TEST.md#x-test-18)
- X-ACC-08 — Prompts 09-12, 24, 25, 28 and the Gridiron page still call A221-A237 and A101-A110 'proposed' cases whose numbers are 'to be confirmed', while the catalog lists them as numbered, normative cases → see [R12a-09](R12a.md#r12a-09)
- X-ACC-16 — The stage table of prompts/README.md lists fewer Needs than the prompt headers for stages 14, 23, 26 and 29 → see [R00-06](R00.md#r00-06)
