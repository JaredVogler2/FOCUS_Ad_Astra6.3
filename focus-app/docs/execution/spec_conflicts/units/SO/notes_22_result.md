# chunk 22 results
1. ADDED AS SO-06 (no step order / step definition in prompts 09-16; stage-numbered comment collides with pools = 11).
2. RECORDED AS P11-11, P12-12 (also P06-01).
3. RECORDED AS P26-14, X-API-08, R11a-04, R11b-02, Y12-11, P27-14 (page 11) and P29-01 (prompt 29); prompt 26 lines 258-260 only says "confirm they exist in the schema", not that they are missing.
4. NOT A DIFFERENCE - omission only: prompt 07 lines 320-321 describe PoolsStep's own behaviour when its requires are absent; prompt 06 states no rule that it contradicts.
5. NOT A DIFFERENCE - prompt 15 line 394 is an in-process engine unit test (stop_reason, repeatable); nothing in it stores a CandidatePlan, and the command/stored budget fractional-vs-int question is recorded as P03-10 / R11a-13 / X-API-03.
6. NOT A DIFFERENCE - page 12 line 570 does not say the CLI enqueue runs under the Gridiron login (page 12 line 568 and roles.yaml say that role never writes focus tables); the CLI login is unspecified and focus_pipeline_worker / focus_app_command may insert WorkerRun. Execution of gridiron_rebuild_week by the gridiron role is recorded as R10-24 / P20-28 / Y03-07.
7. RECORDED AS P20-03 (late-risk check in dispatcher). Writer of plan.accepted: NOT A DIFFERENCE - prompt 20 rule 10 has each completed step write one outbox event; the sign_accept step's event can carry topic plan.accepted; no text requires another writer.
8. RECORDED AS P20-01 (claim_step classifies BLOCKED/EXHAUSTED without persisting; dependents never terminal) and R10-01 / Y03-05 (EXHAUSTED not a storable status). The crash-on-last-attempt path is the same gap; P20-01's correction should also cover claim_step's EXHAUSTED outcome (persist failed/EXHAUSTED and cascade).
9. ADDED AS SO-07.
10. NOT A DIFFERENCE - the two DEC-31 texts describe complementary effects on each bundle's own key (scores / ratings); 03 §5 is declared an abbreviation not compared with the bundles (03 line 655). The duplicate-gap consequence is noted in SO-07's depends.
