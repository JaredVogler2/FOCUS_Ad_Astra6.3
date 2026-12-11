# chunk 09 mentions
1. sweep:X-ACC2 — register lists S for A05, A07, A17, A49, A65, A85 though owning stage has no SQL-marked test (prompt 31 §6.6)
2. sweep:X-ACC2 — register omits S for A62, A92, A99, A229/A230/A232 though SQL tests carry them
3. sweep:X-ACC2 — LG-05 closing evidence (prompt 31:375) does not name A201, A202, A205, which wait on LG-05
4. verify:X-ACC2/1 + judge:053 — OPT-01…OPT-05 (prompt 31 lines 45, 420) stale vs OPT-06 row (said to be in P31 / X-ACC2)
5. write:addendum — X-23 spread at 04:563: 1.5750x over 17 priced pairs with open orders, not 1.8x
6. read:S01 — PipelineRun.AcceptedAfterShiftStart stores ready > shift start; 10 line 120 / AGENTS.md line 19 say 'accepted'
7. read:S01 — 02 §1 says plan finalized 'before' shift start; glossary, 10 §3, policy enum say 'at or before'
8. read:S01 — rates subcommands: build in 10 §6 vs load/verify/show in 02 §2
9. read:S02 — economics COD step and decay table are policy keys and also in the 'not policy keys' engine-constants table
10. read:S02 — 03 §6 says 90 fixture/demo values; bundles hold 123
11. read:S02 — duration.default_statistic toggle list P55/MEAN/P75/P90 vs available_statistics with P50
12. read:S02 — DEC-31 in two bundles' open_decisions lists (one POLICY gap per decision needs de-dup)
13. read:S02 — due keys' consumer modules split across focus/data/cs_windows.py and focus/economics/repository.py
14. read:S04 — 03 line 181 example cuts 13:50/22:20 vs line 187 crons 14:10/22:40
15. read:S04/S08 — cost_unknown_by_reason six codes (05:197) omit RATE_TABLE_MISMATCH/UNAVAILABLE (05:33, 05:276); 09 §8 gap catalog lacks RATE_TABLE_*; QA_RECONCILIATION_INVALID, PART_SHORTAGE_REOPENED only in §8
16. read:S03 — 04 §3 open ODs default BLOCKS_EXECUTABLE vs policy files mark OD-11/12/14/18/19 INFO
17. read:S03 — scope spelled both `policy` and POLICY
18. read:S03 — D-21 lists seven roles, LG-03 eight logins (adds Gridiron; app called web)
19. read:S06 — 08 §3 prose and A82 example say 'accepted' vs FINALIZE-time plan of record
20. read:S07 — page 16 OOS charge 100*O/D vs O including score.oos_rate (08 line 39)
21. read:S08 — dataset registry 44 vs 46 rows (27a, 27b); prompt 05 expects 44, prompt 06 expects the two captured
22. read:S09 — command budget refusal 422 INVALID_BODY <=600 s (page 11) vs BUDGET_TOO_LARGE 1800 s (03/10/policy)
23. read:S09 — API period names week/rolling30 vs policy ISO_WEEK/ROLLING_30_DAYS
24. read:S09 — PERSON_REQUIRED both HTTP 400 code and Mechanic blocked-state reason
25. read:S09 — AdditionProposal, TwinBuild, DispatchCheck/PlanAssignment columns said not yet in schema YAML
26. read:S09 — contrast --text on --surface computes 15.53:1, page prints 15.6:1
27. read:S10 — 12 §7.3 names three attributes capped at 75.0, arithmetic caps all five
28. read:S10 — seed_derivation policy label omits engine version vs 12 §9.1 formula
29. read:S10 — reason codes UNAVAILABLE_DEC_32/... vs policy map values DEC-32/DEC-31/NO_PRODUCER
30. read:S11 — A79/A81 say 'accepted' vs finalize (C49, A141, A147)
31. read:S11 — register not a complete index: 87 cases in no C row
32. read:S12 — schema guide THROW table: 51700-51799 reserved but 51701-51703, 51750-51755 used
33. read:S12 — schema guide role table vs roles.yaml (evaluator has no direct INSERT on observation tables; pipeline worker also INSERTs IEReview, RetentionRun)
34. judge:052 — WorkerRun retention sibling R03-08; 'only projections may be deleted' (focus_schema.yaml 41-45, D-21) contradicted more widely (candidates, source runs, analytics tables)
35. mopup:Q02 — 09_retention.sql 65-69 never excludes current source-head snapshot vs 05 yaml 24 / registry 201
