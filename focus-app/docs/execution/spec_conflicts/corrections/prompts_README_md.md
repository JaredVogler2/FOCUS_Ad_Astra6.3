# Corrections involving or referring to `prompts/README.md` (3)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`prompts/README.md`](../../../../../prompts/README.md). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| 50 | [X-API-22](../detail/X-API.md#x-api-22) | third reading | docs/reference/00_INDEX.md line 20: '17 views' -> '24 views (17 operational + 7 supplementary)'; prompts/README.md line 50: '(17 views)' -> '(24 views: 17 operational + 7 supplementary)'. |
| 53 | [P15-07](../detail/P15.md#p15-07) | final judgment | prompts/30_SIMULATION_SCALE_PERFORMANCE.md line 50: '\| `focus/engine/max/optimizer/solver.py` \| Optional CP-SAT ordering stage (§6.6), default off \|' -> '\| `focus/engine/max/optimizer/solver.py` (built in stage 15; not rebuilt here) \| This stage measures the optional CP-SAT ordering stage at scale and adds `tests/bench/test_solver_fallback.py` (§6.6); default off \|'. Same file lines 5-6: 'the optional CP-SAT ordering stage' -> 'scale measurements of the optional CP-SAT ordering stage (stage 15's module)'. prompts/README.md line 53: 'optional solver' -> 'optional-solver measurements'. |
| 58 | [P15-20](../detail/P15.md#p15-20) | third reading | prompts/README.md line 58: append 'Exception: the V1–V9 core of stage 18's validator (`focus/validation/plan.py`) is built during stage 15 (prompt 15 §3) and completed in stage 18.'; prompts/18_INDEPENDENT_VALIDATOR.md line 3: after 'repair)' add '(its V1–V9 core is built early, during stage 15)'. |
