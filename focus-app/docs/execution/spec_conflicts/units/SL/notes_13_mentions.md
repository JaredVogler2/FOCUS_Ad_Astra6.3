# chunk 13 mentions
1. third:074 - schema/focus_schema.yaml line 8 says hand-written programmability objects are listed under `programmability`, but the lists (lines 182-186) are empty while sql/programmability 02-12 define many views.
2. third:058 - prompts/10 lines 442, 445, 454 use helper local_midnight, which no stage delivers (stage 02 gives next_local_midnight / start_of_local_day).
3. judge:055 - PlanAircraftOutcome.CostUnknownReason varchar(32) with six codes (schema/tables/09 line 411) vs prompt 14 first causes (MULTIPLE_CURRENT_MAPPING_REVISIONS, 34 chars; TERM_VERSION_CONFLICT etc.).
4. judge:055 - whether superseded episode revisions are stored as SnapshotDurationEpisode rows: schema says duplicates are distinct rows and reported, no exclusion reason for them; prompt 09 R9.14 admits only latest revision.
5. judge:054 - prompts/06 line 73 `rates load` exit 1 for invalid input vs page 10 exit map 2 (rates build exit 2 "the one exception").
6. judge:054 - prompts/09 line 411 1306/TST6B blocked (TOTAL_MECHANICS=0) vs '1 blocked' in 14_SYNTHETIC_FIXTURES line 93, prompts/05 line 255, prompts/06 line 305.
7. judge:054 - 12_GRIDIRON lines 61-63 lack --as-of, gridiron-evidence, gridiron-erase that prompts 24 line 75 / 25 line 54 build (judge: included in R10-14 correction).
8. third:031 - caveat: prompt 30 first-build reference timings (1.25x rule) may have been measured on the holds-on-every-aircraft variant (P30-09).
Spot-checked ids named as recorded: Q05-03, R10-14, WB-05, P11-20, P09-03, P30-09, P14-22, P14-23 all exist.
