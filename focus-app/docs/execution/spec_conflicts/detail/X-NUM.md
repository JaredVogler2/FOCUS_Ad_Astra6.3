# X-NUM — counts and totals

Checked: read completely. Findings recorded: 5 (confirmed 4, confirmed in part 1, refuted 0, not yet second-read 0).

**What was read:** Census script X-NUM.py (953 occurrences, 370 identities, 56 candidate groups, all reviewed) plus targeted recounts: tables per schema/kind (186 = 31+24+131; 28 WEB_APP, 3 IE787, 24 focus_stage, 26 gridiron), columns 2304, programmability (gridiron 12 views/9 procedures/22 triggers, THROW 52001-52045), roles 12, SQL tests 12, programmability files; policy bundles 161/16/51/60 = 288, crosswalk 164 (121/15/28) and 126 new keys (162+126=288), 17+43 gridiron keys, fixture/demo label count; economics CSVs (94 rates, 63 operators, 12 customer codes, 26 CUSTOMER_MODEL rows, 92 caveats, 509/90 open orders, 2.16x spread); datasets (09 index 46 vs 44), 23 landing feed ids, 8 observation feeds, 15 landing planning feeds, 14 new identity columns; UI 17+7 views, 8 Gridiron views, 11 Gridiron reads, 11 sim reads, 10 commands; acceptance catalog C01-C70, A-section ranges, no A-id used outside the catalog; X-01..X-28; C-01..C-54; validator V1-V9 + 7 E checks; 7 coverage checks; T1-T16; 27 box-stat codes; 8 causes/5 excusable; 6 objective levels; 12 self-check questions; payload-column grants.

**Not covered:** Counts inside prose of docs/reference/15 and 16 (scoring-lab experiment sizes) were only scanned by the script, not recomputed; S3 exception 'six cases' (prompt 10 §6.5, table has 7 rows incl. a non-S3 hole row) judged not a contradiction.

<a id="x-num-01"></a>
## X-NUM-01 — The policy registry says 90 values are demonstration-only defaults; the four policy files actually hold 123 (86 fixture + 37 demo)

*editorial — no effect on what is built; third reading: stands; a printed count is out of date*

The policy registry says 90 settings are placeholder values used only for the demonstration and must be confirmed before live use. The policy files themselves hold 123 such placeholders. Only the stated number is wrong: each setting carries its own label, and the label (not the number) decides what must be confirmed before go-live, so a checklist sized from the page would look 33 items short.

- **A** [`docs/reference/03_POLICY_REGISTRY.md:423`](../../../../../docs/reference/03_POLICY_REGISTRY.md#L423): `` 90 values are `fixture_default` or `demo_default`. They make the synthetic demonstration complete; none is an approved live value. ``
- **B** [`fixtures/policies/rebuild-v1.json`](../../../../../fixtures/policies/rebuild-v1.json): *(not there — Counted the authority field of every value in the four bundles (python json): rebuild-v1 fixture_default 66; shift-fixture-v1 fixture_default 6; grading-demo-v1 fixture_default 4 + demo_default 15; gridiron-v1 fixture_default 10 + demo_default 22 = 123 of 288. No subset gives 90 (planning bundles 72; planning + grading 91).)*
- **What depends on it:** The live pilot checklist (10 §8) and the stage-31 confirmation list are sized from this page; an implementer or reviewer counting confirmations against '90' would think 33 values are missing or extra. The registry-page test does not compare this sentence.
- **Recomputed:** printed 90; recomputed 123 (fixture_default 86, demo_default 37) across rebuild-v1, shift-fixture-v1, grading-demo-v1, gridiron-v1
- **If the wrong side is built:** A reader or a stage-31 reviewer sizing the live confirmation list from the page expects 33 fewer confirmations than the labels require; no computed value changes.
- **Recommended reading:** reading B (fixtures/policies/rebuild-v1.json). fixtures/policies/*.json (rank 4) are the authority for every authority label; the registry page (rank 5) mirrors them and its own tables also give 123.
- **Smallest correction:** docs/reference/03_POLICY_REGISTRY.md line 423: '90 values are `fixture_default` or `demo_default`.' -> '123 values (86 `fixture_default`, 37 `demo_default`, across the four bundles) are `fixture_default` or `demo_default`.'
- **Second reader:** Recounted authority labels in all four bundles: rebuild-v1 66 fixture_default; shift-fixture-v1 6; grading-demo-v1 4 fixture + 15 demo; gridiron-v1 10 fixture + 22 demo = 123. Counting unique keys across bundles also gives 123 of 288. No reading yields 90. Nothing in 04_DECISIONS restates the count; prompt 31 line 24 cites §6 as the list that gates live use.
- **Third reader:** Recounted the authority labels of all four bundles: rebuild-v1 66 fixture_default; shift-fixture-v1 6; grading-demo-v1 4 fixture_default + 15 demo_default; gridiron-v1 10 + 22 = 86 + 37 = 123. No subset gives 90 (planning bundles 72, without Gridiron 91). Same object: the size of the fixture-only list of 03 section 6. Nothing in 04 restates the count. Stale count only; the labels themselves (which drive live gaps and the go-live confirmations) are right. Both reports in the group (X-NUM-01, X-POL-08) are this same count.
- reported 2 times (X-NUM-01, X-POL-08); related: P01-25, R03-13, WB-19

<a id="x-num-04"></a>
## X-NUM-04 — Prompt 04's deliverables list the hand-written programmability scripts as 02–09, but the repository and the schema guide hold hand-written scripts 02–12 (10_analytics, 11_durations, 12_economics).

*behavior — two parts of the build would not fit together (names, fields, codes, formats); third reading: stands; a printed count is out of date*

- **A** [`prompts/04_SQL_SERVER_PERSISTENCE.md:38`](../../../../../prompts/04_SQL_SERVER_PERSISTENCE.md#L38): `hand-written procedures/views 02–09, engine tests.`
- **B** [`docs/sql/00_SCHEMA_GUIDE.md:135`](../../../../../docs/sql/00_SCHEMA_GUIDE.md#L135): `` | `12_economics.sql` | The owner's airline rate table in SQL Server: `usp_LoadEconomicRateTable` ``
  - also (B) [`docs/sql/00_SCHEMA_GUIDE.md:133`](../../../../../docs/sql/00_SCHEMA_GUIDE.md#L133): `` | `10_analytics.sql` | `usp_InsertScenarioSnapshot` ``
  - also (B) [`prompts/04_SQL_SERVER_PERSISTENCE.md:24`](../../../../../prompts/04_SQL_SERVER_PERSISTENCE.md#L24): `` - `sql/programmability/*.sql` and `sql/tests/*.sql` in this repository (they are part of the specification). ``
- **What depends on it:** Stage 04 copies the programmability set and builds sql/migrations/0001_baseline.sql by concatenating DDL, programmability and grants: taking '02–09' literally leaves usp_InsertScenarioSnapshot, vDurationStatisticSql/usp_CheckDurationParity and the rate-table procedures/views out of the baseline (and out of its checksum), while the generated grants in 90_roles_and_grants.sql reference them, so the install would fail or the baseline checksum would differ.
- **Recomputed:** printed 02–09; files present in sql/programmability: 02_source_runs … 12_economics (hand-written 02–12, 11 files) plus generated 01 and 90
- **If the wrong side is built:** Read literally, the stage-04 baseline migration leaves out 10-12, and the grants and later stages that reference those objects fail.
- **Recommended reading:** reading B (docs/sql/00_SCHEMA_GUIDE.md). The verified programmability files (rank 3) and the schema guide outrank the deliverables table in prompt 04 (rank 7). Prompt 04 line 24 settles it itself.
- **Smallest correction:** prompts/04_SQL_SERVER_PERSISTENCE.md line 38: 'hand-written procedures/views 02–09' -> 'hand-written procedures/views 02–12'.
- **Second reader:** sql/programmability holds hand-written 02 through 12 (10_analytics, 11_durations, 12_economics) besides the generated 01 and 90. The schema guide (lines 133-135) describes all of them, and prompt 04 line 24 makes the repository's sql/programmability/*.sql part of the specification. Line 38's '02–09' is the only place in the spec with that range.
- **Third reader:** Prompt 04 l.38 says hand-written procedures/views 02-09; sql/programmability holds hand-written 02-12 (10_analytics, 11_durations, 12_economics), as the schema guide l.133-135 lists; the row also omits sql/seed/, which verify_sql_server.sh applies and sql/tests/12 needs. It is a stale count, not a behavior change: prompt 01 l.56 and rule 10 (l.136) copy the whole sql/ tree unchanged, prompt 04 l.24 makes the repository's programmability part of the specification, and l.39 concatenates all programmability into the baseline. Overturning the first report's BEHAVIOR/INTERFACE class: nothing observable changes; the second report (T01-03) classed it right.
- reported 2 times (X-NUM-04, T01-03); related: P04-04, P04-06, P04-08, P04-19

<a id="x-num-05"></a>
## X-NUM-05 — The S01 domain description in focus_schema.yaml says the source domain holds 'the two HR reference tables', but schema/tables/01_source_web_app.yaml defines three IE787 tables (BERT_DAILY, StaffAnalyst_Employees_FA_01, StaffAnalyst_Employees_FA_23).

*editorial — no effect on what is built; a printed count is out of date*

- **A** [`schema/focus_schema.yaml:92`](../../../../../schema/focus_schema.yaml#L92): `two HR reference tables. Columns, types, lengths and nullability are exactly as verified on 2026-10-27.`
- **B** [`schema/tables/01_source_web_app.yaml:805`](../../../../../schema/tables/01_source_web_app.yaml#L805): `- name: IE787.StaffAnalyst_Employees_FA_23`
  - also (B) [`schema/tables/01_source_web_app.yaml:760`](../../../../../schema/tables/01_source_web_app.yaml#L760): `- name: IE787.BERT_DAILY`
  - also (B) [`schema/tables/01_source_web_app.yaml:782`](../../../../../schema/tables/01_source_web_app.yaml#L782): `- name: IE787.StaffAnalyst_Employees_FA_01`
- **What depends on it:** Nothing is built differently (the table list drives generation); the generated data dictionary for S01 repeats the wrong count to readers sizing the HR reference reads.
- **Recomputed:** printed two; schema/tables/01_source_web_app.yaml has 3 IE787 tables (31 tables = 28 WEB_APP + 3 IE787; object_allowlist source_tables = 31)
- **If the wrong side is built:** Readers of the data dictionary could miss BERT_DAILY as an HR reference read, which holds private fields. Generation is unaffected.
- **Recommended reading:** reading B (schema/tables/01_source_web_app.yaml). Both sides are in the schema authority. The table definitions are the data; the domain description is prose summarizing them.
- **Smallest correction:** schema/focus_schema.yaml lines 91-92: 'plus the two HR reference tables' -> 'plus the three IE787 HR reference tables'; then regenerate (docs/sql/01_source_web_app.md line 5 follows).
- **Second reader:** schema/tables/01_source_web_app.yaml has 31 tables, 28 WEB_APP and 3 IE787. Line 763 gives IE787.BERT_DAILY the purpose 'HR daily reference', page 07 line 99 calls it 'optional HR reference', and focus_schema.yaml line 61-63 speaks of 'HR reference tables' in the plural. So there are three HR reference tables, not two. The generated docs/sql/01_source_web_app.md line 5 repeats 'two'.
- reported 2 times (X-NUM-05, Y03-24)

## Reports folded into another entry

- X-NUM-02 — Prompt 26 and the UI page require a column-level DENY SELECT on the payload columns for focus_app_reader, but schema/roles.yaml and the generated grants give that role a column-scoped GRANT that omits → see [P04-22](P04.md#p04-22)
- X-NUM-03 — The data-sources page and prompt 05 count 44 planning datasets (28 SOURCE) and seven economics datasets, but the same page's dataset index and the §4.7 table list 46 planning datasets (30 SOURCE) incl → see [P05-01](P05.md#p05-01)
