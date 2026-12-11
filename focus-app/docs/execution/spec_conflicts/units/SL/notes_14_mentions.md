# chunk 14 mentions
1. third:033 - code COMPLETION_UNVERIFIED in docs/reference/06_SCHEDULING_CONSTRAINTS.md:92 defined nowhere else (pages, prompts, schema, policies).
2. third:075 - other page-10 worker handlers (twin_build, explanation, dispatch_check, rebuild) may, like worker_schedule (SK-03), never be delivered by any prompt.
3. judge:071 - PERFORMED: schema/tables/10_focus_commitments.yaml:23 'actually started; physical carry-in' vs prompts/16_COMMITMENTS.md:92 'done since acceptance' (position beyond remaining work).
4. judge:071 - schema/tables/10_focus_commitments.yaml:27 NewAssignmentId NULL only for DEFERRED/UNSAFE/COMPLETED, while CHECK (line 34) allows NULL also for OUT_OF_HORIZON/PERFORMED/MERGED.
5. judge:071 - CYCLE_DETECTED in schema 09 YAML line 374 example (and 06 line 132) vs gap-catalog code CYCLE (09_DATA_SOURCES:907).
6. third:022 - prompts/14_ECONOMIC_OBJECTIVE.md:490 DAILY_RATE_INVALID effect UNKNOWN vs docs/reference/09_DATA_SOURCES.md:651 negative rate UNSUPPORTED.
7. judge:066 - prompt 11 line 49 census jobs keyed by JOB- transport id from stage 06 vs prompt 05 keying Census.jobs by JobKey ("may deserve its own entry").
8. judge:059 - sql/programmability/09_retention.sql:122-125 keeps evidence while a GOAL evaluation has no JobOutcome rows, so evidence of a legitimately empty job record (team-shift with no jobs) is never purged.
(spot-check only, not counted: P14-17 cited by third:022 exists.)
