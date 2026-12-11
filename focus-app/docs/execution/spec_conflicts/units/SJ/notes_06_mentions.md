# chunk_06 mentions
1. sweep:01 - consequences of SC-01: prompt 01 l.256 PolicyId = policy_id (semantic); §7 column list omits SemanticSha; A144 (13 l.262) says a ref edit changes only the content hash
2. sweep:01 obs1 - policy_id names both the bundle name (prompt 01 l.90, 152-153, FOCUS_POLICY_ID default) and the POL- id (l.85)
3. sweep:01 obs2a - app.py calls create_app()/serve (prompt 01 l.50) that stage 03 builds
4. sweep:01 obs2b - focus/codec.py required by prompt 01 l.164-165, 349 but absent from the deliverables tree
5. sweep:01 obs3 - tools/economics_seed.py (schema guide l.162, prompt 06 l.403) not in the copy list
6. sweep:01 obs4a - prompt 04 copies schema/ and tools again, describes sql/ as generated (l.3, 37-38)
7. sweep:01 obs4b - CI job sql-verify (prompt 04 l.45) vs sql_server (10 l.211)
8. sweep:01 obs5 - prompt 02 l.245 check_imports.py --pure not in prompt 01 §6.4
9. sweep:01 obs6 - prompt 01 lesson 4 (l.308) "every name is a Settings field" cites FOCUS_DISPLAY_CACHE_MB, removed per registry l.476
10. sweep:01 obs7a - registry l.380 nothing tracked only in prose vs l.411-419 DEC-23/34/35 in no open_decisions list
11. sweep:01 obs7b - 04 l.266 OD-18 "tracked here only" vs rebuild-v1.json l.1261
12. sweep:01 obs8 - registry rule 5 (l.46) four toggle values vs available_statistics (l.98) / prompt 09 l.366 with P50
13. sweep:01 obs9 - live snapshot raises ODs of planning bundle only (prompt 06 l.224) vs every open OD (04 l.243); DEC-31 in grading and Gridiron bundles
14. sweep:01 obs10a - prompt 06 l.157 deps.policy.site_zone not in prompt 01 getter API
15. sweep:01 obs10b - Services(settings, clock, repositories, policies) 02 l.59 vs Services(settings, clock, policy, repositories) prompt 03 l.58
16. sweep:01 obs11 - example-v1 has no required-key/registry-key set
17. sweep:01 obs12 - 10 l.286 OD-01..OD-20 in bundles; bundles hold OD-21 and DEC ids
18. investigate:spec (a) - 12_economics.sql:37 unpriced QR 787-10, TK 787-8 and 787-10 vs 05:33 / 13:292; recount gives 10 pairs
19. investigate:spec (b) - 10:176 only rates build vs prompt 06 load/verify/show
20. investigate:spec (c) - seed 2601027 (14:13) vs 20261026 (prompt 30:127, 230)
21. investigate:decisions - 04 X-23 (l.563) 1.8x over pairs with open orders; recomputed 1.575x
22. self-check:write 1 - ambiguous term: 05 l.34, 234 vs 09 l.651, 839 (highest TermVersion; TERM_VERSION_CONFLICT)
23. self-check:write 2 - two reason-code vocabularies: 05 l.197, docs/sql/09 l.471 vs 09 l.919, docs/sql/07 l.50
24. self-check:write 4 - CERT_EXPIRES_DURING_WORK (06 l.205) vs EXPIRES_DURING_INTERVAL (07 l.428, 617)
25. self-check:write 5 - 14 l.74 holding expiring 2026-10-26 "expires during shift-2 work" vs inclusive expiry (07 l.433-434)
26. self-check:write 6 - 03 l.264 "round half-up once after every sum" vs 08 l.223 "ONCE, at the very end"
27. self-check:write 7 - 13 l.183 "US DST starts that night" (change is 02:00 on the unload date)
28. self-check:write 8 - 02 l.79 / 13 l.203 Gridiron reads canonical evaluations, verified events, accepted plans vs 12 l.201-218 (verified events allowed but unused)
29. self-check:write 10 - 13 l.269 error 230/229 vs 11 l.674 error 229
30. cross-check:facts 1 - prompt 01 l.213/291 open_decision label vs gridiron-v1 OD-20 key gridiron.enabled fixture_default
31. cross-check:facts 2 - data_cut_utc / plan_and_dashboard_ready_utc (10 l.97-98, prompt 20 l.207) vs data_cut / plan_and_dashboard_ready_at (11 l.309)
32. cross-check:facts 3 - usp_PurgeTwinCells writes Kind PLAN_READ_MODEL; no twin kind in CK_RetentionRun_Kind
33. cross-check:facts 4 - prompt 09 l.366 P50 vs 03 l.46 four toggle values
34. sweep:Y11 - prompt 16 l.273 commitment event types vs YAML l.121
35. sweep:Y11 - 'data owners' listed as reader of quarantine table but is not a role
36. sweep:Y11 - DisruptionClaim writer text mentions only auto-attributed PROPOSED claims
37. sweep:Y12 - EvaluationId hash inputs YAML l.15 vs prompt 22 l.250
38. sweep:Y14 not_covered - WeekRun 400-day retention with no purge procedure (WorkerRun same gap)
39. sweep:R00 - AGENTS.md accepted vs finalized "already WB-16" (spot-check)
40. sweep:R02 - Services field order in prompt 03 vs 02 (left to prompt sweeps)
41. sweep:R02 - module of ReadModelRepository in prompt 26 vs 02 (left to prompt sweeps)
42. verify:R02/added - rates role missing from 03:439 / 10:170 vs 02:42, rejected as duplicate of R02-01
43. verify:R04/added - prompt 21 quarantine list lacks ORIGIN_EVIDENCE_REQUIRED (left to R04-02 / other units)
44. verify:R03/added - registry FOCUS_ROLE list lacks rates, rejected as duplicate of R03-05
45. sweep:R13a - most prompt headers disagree with the register's stage lists (left to prompt sweeps)
46. sweep:RSG - outbox trigger name TR_Outbox_AppendOnly (YAML rule) vs TR_Outbox_Immutable (generated)
47. sweep:RSG - prompt 16 uses unregistered id prefixes DEV- and INCA-
48. sweep:R13b - 05 l.139 / T15 last COD_DECAY entry (index 58) = 1, but note says round(exp(-14.5)*1e6) = 0
49. sweep:R13b - 12 l.7/827 call A101-A110 proposed, 13 lists them as cases
