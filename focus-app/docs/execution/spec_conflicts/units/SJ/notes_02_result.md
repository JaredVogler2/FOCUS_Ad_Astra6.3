# chunk_02 results
1. verify:X-FIX/1 SOI key style ROOT5 vs DEMO-<line>-<code> - RECORDED AS P08-06, R07b-10, R14-06
2. sweep:R11a WB-10/11/26/28 - RECORDED AS WB-10, WB-11, WB-26, WB-28 (ids exist)
3. sweep:R11a page 11 "55 operations" - NOT A DIFFERENCE (11_UI_AND_API.md:4 describes the first build's registry as a historical source; no file claims 55 for the rebuild)
4. sweep:R10 WB-02/04/05/10/11/14/18/32/33 - RECORDED AS those WB ids (all exist)
5. sweep:R11b reported-observation kind COMPLETED vs REPORTED_COMPLETION - ADDED AS SJ-01
6. verify:R11a/1 budget 600 vs 1800, INVALID_BODY vs BUDGET_TOO_LARGE - RECORDED AS WB-10, WB-11 (also X-API-02, Y03-20)
7. verify:R10/1 unreferenced_source_rows_keep_days cites D-21 - RECORDED AS R03-12
8. verify:Q07/1 sql/tests/08 reuses 59101-59123 of sql/tests/02 - NOT A DIFFERENCE (no specification file requires failure numbers to be unique across test files; the only no-collision claim is 07's own, recorded as Q07-03)
