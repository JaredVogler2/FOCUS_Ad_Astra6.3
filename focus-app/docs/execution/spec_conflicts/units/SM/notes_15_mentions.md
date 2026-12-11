# chunk 15 mentions
1. reconcile:001 - prompts/03 line 94(95) FOCUS_SQL_USER: "one login per process role (web, source, stager, signer, evaluator)", incomplete next to the ten FOCUS_ROLE values.
2. reconcile:002 - page 11 error list (lines 245-252) lacks SHIFT_NOT_STARTED, SHIFT_ENDED, PLAN_NOT_OF_RECORD used at line 286.
3. third:077 / mopup:SL - prompt 25 lines 220-227 reads services.gridiron_policy/scope/idempotency_key absent from Services (prompt 03 line 58).
4. mopup:SL - 02_ARCHITECTURE line 59 field 'policies' vs prompt 03 line 58 'policy'.
5. mopup:SL - prompt 19 line 115 canonical_plan_bytes(cand) vs line 41 (candidate, tiers).
6. reconcile:004 - FixtureSources named only at prompts/30 line 46, defined nowhere.
7. reconcile:004 - prompts/30 line 230 seed 20261026 for scale_51 vs page 14 seed 2601027.
8. reconcile:004 - prompts/17 line 303 "scale51, scale100" vs page 14 scale_51, scale_100.
9. reconcile:004 - page 14 line 131 fullscale_fixture.py vs prompts/30 line 46 production_fixture.py for build_production_fixture.
10. reconcile:008 - schema 12 line 15 EvaluationId sha256(scope|series|revision|evidence) vs prompt 22 line 250.
11. reconcile:008 - sql/tests/09 lines 204-255 series key GOAL:PROD-A:DEMO:2026-10-26:S1 (no policy segment) vs prompt 22 line 248 <grading policy key> (term undefined).
12. reconcile:008 - prompt 22 line 248 AGG segment "<key>" vs line 295 (section 6.4a) "<node>".
13. reconcile:007 - MCP initialize instructions "canonical FOCUS projections" (11 line 389) while sim reads remain MCP tools.
14. reconcile:011 - common idempotency_key rule at 11 l.273-274 said to be group WB-28 (spot-check).
