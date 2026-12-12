# X-NUM — counts and totals

Checked: read completely. Findings recorded: 5 (confirmed 4, confirmed in part 1, refuted 0, not yet second-read 0).

**What was read:** Census script X-NUM.py (953 occurrences, 370 identities, 56 candidate groups, all reviewed) plus targeted recounts: tables per schema/kind (186 = 31+24+131; 28 WEB_APP, 3 IE787, 24 focus_stage, 26 gridiron), columns 2304, programmability (gridiron 12 views/9 procedures/22 triggers, THROW 52001-52045), roles 12, SQL tests 12, programmability files; policy bundles 161/16/51/60 = 288, crosswalk 164 (121/15/28) and 126 new keys (162+126=288), 17+43 gridiron keys, fixture/demo label count; economics CSVs (94 rates, 63 operators, 12 customer codes, 26 CUSTOMER_MODEL rows, 92 caveats, 509/90 open orders, 2.16x spread); datasets (09 index 46 vs 44), 23 landing feed ids, 8 observation feeds, 15 landing planning feeds, 14 new identity columns; UI 17+7 views, 8 Gridiron views, 11 Gridiron reads, 11 sim reads, 10 commands; acceptance catalog C01-C70, A-section ranges, no A-id used outside the catalog; X-01..X-28; C-01..C-54; validator V1-V9 + 7 E checks; 7 coverage checks; T1-T16; 27 box-stat codes; 8 causes/5 excusable; 6 objective levels; 12 self-check questions; payload-column grants.

**Not covered:** Counts inside prose of docs/reference/15 and 16 (scoring-lab experiment sizes) were only scanned by the script, not recomputed; S3 exception 'six cases' (prompt 10 §6.5, table has 7 rows incl. a non-S3 hole row) judged not a contradiction.

<a id="x-num-04"></a>
## X-NUM-04 — Stage 04's deliverables row says the hand-written database scripts are numbered 02-09; the specification ships 02-12 plus a seed file

*editorial — other effects or no operational change; final judgment: stands; a printed count is out of date*

The database stage's list of deliverables says the hand-written database procedures are numbered 02 to 09. The specification actually ships 02 to 12 (the later three cover scenarios, duration statistics and the airline rate table) plus a seed file that loads the rate table for the checks. The whole folder is copied unchanged in the first stage, so the build receives every file; only the description is out of date.

- **A** [`prompts/04_SQL_SERVER_PERSISTENCE.md:38`](../../../../../prompts/04_SQL_SERVER_PERSISTENCE.md#L38): `hand-written procedures/views 02–09, engine tests.`
- **B** [`docs/sql/00_SCHEMA_GUIDE.md:135`](../../../../../docs/sql/00_SCHEMA_GUIDE.md#L135): `` | `12_economics.sql` | The owner's airline rate table in SQL Server: `usp_LoadEconomicRateTable` ``
  - also (B) [`docs/sql/00_SCHEMA_GUIDE.md:133`](../../../../../docs/sql/00_SCHEMA_GUIDE.md#L133): `` | `10_analytics.sql` | `usp_InsertScenarioSnapshot` ``
  - also (B) [`prompts/04_SQL_SERVER_PERSISTENCE.md:24`](../../../../../prompts/04_SQL_SERVER_PERSISTENCE.md#L24): `` - `sql/programmability/*.sql` and `sql/tests/*.sql` in this repository (they are part of the specification). ``
- **What depends on it:** Stage 04 copies the programmability set and builds sql/migrations/0001_baseline.sql by concatenating DDL, programmability and grants: taking '02–09' literally leaves usp_InsertScenarioSnapshot, vDurationStatisticSql/usp_CheckDurationParity and the rate-table procedures/views out of the baseline (and out of its checksum), while the generated grants in 90_roles_and_grants.sql reference them, so the install would fail or the baseline checksum would differ.
- **Recomputed:** printed 02–09; files present in sql/programmability: 02_source_runs … 12_economics (hand-written 02–12, 11 files) plus generated 01 and 90
- **If the wrong side is built:** A reader who took the row literally could leave scripts 10-12 or the rate-table seed out; the generated grants would then name missing objects and the rate-table engine test would fail. Unlikely, because the folder is copied whole.
- **Recommended reading:** reading B (docs/sql/00_SCHEMA_GUIDE.md). The shipped sql/programmability files (rank 3) and the schema guide list 02-12; prompt 04 line 24 itself makes those files the specification. The deliverables row of prompt 04 (rank 7) is a stale count.
- **Smallest correction:** prompts/04_SQL_SERVER_PERSISTENCE.md line 38: '| `sql/ddl/`, `sql/programmability/`, `sql/tests/` |' -> '| `sql/ddl/`, `sql/programmability/`, `sql/seed/`, `sql/tests/` |' and 'hand-written procedures/views 02–09, engine tests.' -> 'hand-written procedures/views 02–12, the rate-table seed (applied by `tools/verify_sql_server.sh`; production uses `rates load`), engine tests.'
- **Second reader:** sql/programmability holds hand-written 02 through 12 (10_analytics, 11_durations, 12_economics) besides the generated 01 and 90. The schema guide (lines 133-135) describes all of them, and prompt 04 line 24 makes the repository's sql/programmability/*.sql part of the specification. Line 38's '02–09' is the only place in the spec with that range.
- **Final judgment:** prompts/04_SQL_SERVER_PERSISTENCE.md line 38 describes sql/programmability as 'hand-written procedures/views 02–09'; the directory holds hand-written files 02 to 12 (10_analytics.sql, 11_durations.sql, 12_economics.sql) besides the generated 01 and 90, exactly as docs/sql/00_SCHEMA_GUIDE.md lines 133-135 list them. The same row leaves out sql/seed/ (one file, 01_airline_economic_proxy.sql), which tools/verify_sql_server.sh applies and sql/tests/12 needs (schema guide lines 163-166). The count is stale, so the difference stands, but I overturn the BEHAVIOR / INTERFACE class of the first report (the second report T01-03 had it right): prompts/01 line 56 and rule 10 (line 136) copy the whole sql/ tree unchanged, prompt 04 line 24 makes the repository's sql/programmability/*.sql part of the specification, and line 39 builds the baseline from 'the generated DDL, programmability and grants' without a file range, so an implementer receives and installs every file whatever the row says. Same difference as P04-04.
- reported 3 times (X-NUM-04, P04-04, T01-03); related: P04-06, P04-08, P04-19, Q06-11, R02-04

<a id="x-num-05"></a>
## X-NUM-05 — The source-domain summary says two HR reference tables; the schema defines three

*editorial — other effects or no operational change; third reading: stands; a printed count is out of date*

The summary of the company source tables mentions two human-resources reference tables, but three are defined (a daily HR table and two staff-analyst employee lists). Nothing in operation changes; a reader of the data dictionary could overlook the daily HR table, which holds private fields the system must not extract.

- **A** [`schema/focus_schema.yaml:92`](../../../../../schema/focus_schema.yaml#L92): `two HR reference tables. Columns, types, lengths and nullability are exactly as verified on 2026-10-27.`
- **B** [`schema/tables/01_source_web_app.yaml:805`](../../../../../schema/tables/01_source_web_app.yaml#L805): `- name: IE787.StaffAnalyst_Employees_FA_23`
  - also (B) [`schema/tables/01_source_web_app.yaml:760`](../../../../../schema/tables/01_source_web_app.yaml#L760): `- name: IE787.BERT_DAILY`
  - also (B) [`schema/tables/01_source_web_app.yaml:782`](../../../../../schema/tables/01_source_web_app.yaml#L782): `- name: IE787.StaffAnalyst_Employees_FA_01`
- **What depends on it:** Nothing is built differently (the table list drives generation); the generated data dictionary for S01 repeats the wrong count to readers sizing the HR reference reads.
- **Recomputed:** printed two; schema/tables/01_source_web_app.yaml has 3 IE787 tables (31 tables = 28 WEB_APP + 3 IE787; object_allowlist source_tables = 31)
- **If the wrong side is built:** Only the generated data dictionary repeats the wrong count.
- **Recommended reading:** reading B (schema/tables/01_source_web_app.yaml). Within the schema authority the table definitions are the content; the domain description is a summary of them.
- **Smallest correction:** schema/focus_schema.yaml lines 91-92: 'plus the two HR reference tables.' -> 'plus the three IE787 HR reference tables.'; then run python tools/schema_tool.py generate (docs/sql/01_source_web_app.md line 5 follows).
- **Second reader:** schema/tables/01_source_web_app.yaml has 31 tables, 28 WEB_APP and 3 IE787. Line 763 gives IE787.BERT_DAILY the purpose 'HR daily reference', page 07 line 99 calls it 'optional HR reference', and focus_schema.yaml line 61-63 speaks of 'HR reference tables' in the plural. So there are three HR reference tables, not two. The generated docs/sql/01_source_web_app.md line 5 repeats 'two'.
- **Third reader:** schema/tables/01_source_web_app.yaml defines three IE787 tables (BERT_DAILY line 760, StaffAnalyst_Employees_FA_01 line 782, _FA_23 line 805); BERT_DAILY's purpose is 'HR daily reference' and focus_schema.yaml lines 60-63 describe IE787 as 'HR reference tables'. The S01 description (line 92) says 'two'. Stale count; nothing generated from it except the dictionary text. Both reports agree.
- reported 2 times (X-NUM-05, Y03-24)

## Reports folded into another entry

- X-NUM-01 — The policy registry page says 90 values are fixture_default or demo_default, but the four bundles it mirrors hold 123 such values (86 fixture_default + 37 demo_default). → see [P01-25](P01.md#p01-25)
- X-NUM-02 — Prompt 26 and the UI page require a column-level DENY SELECT on the payload columns for focus_app_reader, but schema/roles.yaml and the generated grants give that role a column-scoped GRANT that omits → see [P04-22](P04.md#p04-22)
- X-NUM-03 — The data-sources page and prompt 05 count 44 planning datasets (28 SOURCE) and seven economics datasets, but the same page's dataset index and the §4.7 table list 46 planning datasets (30 SOURCE) incl → see [P05-01](P05.md#p05-01)
