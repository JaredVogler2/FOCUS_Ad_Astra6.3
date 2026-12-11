# chunk 26 mentions
1. judge:075, judge:076, mopup:SP - docs/reference/09_DATA_SOURCES.md line 917/918 lists ROSTER_TEAM_MISSING as a PERSON gap BLOCKS_EXECUTABLE; schema/tables/06 line 766, docs/reference/07 line 630 and prompts/07 line 499 make it an INFO workforce note.
2. judge:076 - 09 line 917 makes ASSIGNMENT_CONFLICT, ROSTER_CONFLICT, ROSTER_ASSIGNMENT_MISMATCH PERSON/BLOCKS_EXECUTABLE gaps; prompts/07 line 492 raises one WORKFORCE_CONFLICT gap PERSON/INFO.
3. judge:076 - 09 section-8 notes row (line 920) omits ROSTER_SITE_MISMATCH, OT_MINUTES_CAPPED, PERSON_KEY_NUMERIC_MISMATCH, CENSUS_EVIDENCE_MISSING, ELIGIBILITY_MATRIX_UNMATCHED, which 07 line 630 lists.
4. reconcile:045 - OD-20 in gridiron-v1 open_decisions with key gridiron.enabled labelled fixture_default (03 line 409), while prompts/01 lines 213 and 291 require every listed key to be open_decision.
5. third:082 - PoolsStep returns section 'pools' (prompts/07 line 183), which prompt 06's payload example (lines 296-297) does not list.
6. reconcile:045 - no source orders CriticalityState NO_OPEN_WORK against NO_RATE_OR_DUE_DATE for an unpriced aircraft with no open work.
(Spot-check only, not counted: SO-07 exists - OD-02..OD-19 stale range folded into it.)
