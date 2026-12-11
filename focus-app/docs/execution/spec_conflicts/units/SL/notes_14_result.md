# chunk 14 results
1. RECORDED AS SJ-05 (COMPLETION_UNVERIFIED in 06 G03 absent from 09 section 8 catalog).
2. RECORDED AS P19-08 (worker_rebuild / worker_dispatch_check not delivered by prompt 19), P29-07 and X-MOD-25 (worker_twin_build / worker_explanation vs prompt 29's run_scenario/build_twin/explain); SK-03 covers worker_schedule.
3. RECORDED AS P16-02 (REFUTED, same two passages).
4. NOT A DIFFERENCE - the column description lists cases where NULL occurs but does not say non-NULL otherwise; the CHECK is permissive (requires non-NULL only for KEPT/CREW_CHANGED/MOVED) and does not conflict; no implementer behaviour depends on it.
5. RECORDED AS X-RC-03 (CYCLE vs CYCLE_DETECTED incl. the PlanJobDisposition.ReasonCode YAML description), also P11-14, WB-13.
6. RECORDED AS P14-02 (prompt 14:490 vs 09:651).
7. RECORDED AS P11-25 (prompt 11 census keyed by JOB- id vs stage 05 Census.jobs keyed by JobKey); related P07-21, P08-14.
8. NOT A DIFFERENCE - D-25 (04:185-191), registry 03:288, page 08:319, prompt 22:145, schema 12 YAML:91 and 09_retention.sql all state the same condition (purge only once the job record carries the current evaluation); what an empty job record means is an unspecified edge, not two passages disagreeing; whether a GOAL revision may lack a job record at all is already Y12-08 (and Y12-07 / P22-05 / Q06-13 cover the purge test).
