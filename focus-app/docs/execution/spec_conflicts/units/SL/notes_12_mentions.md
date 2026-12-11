# chunk 12 mentions
M1 judge:056 - prompt 19 outline calls freeze_goals(back, policy) with no plan id, though GoalId/UnitId need the plan id (prompt 19 l.43/122 vs schema 09 l.158).
M2 judge:056 - prompt 19 records commitments/delivery observations before finalize; page 10 step 10 and prompt 20 l.193 put them after finalize.
M3 judge:057 - CandidatePlan "others 90 days", immutable, no retention_delete (schema 08 l.13) vs retention.candidate_keep_days=90 "may be deleted" (03 l.203).
M4 judge:057 - 14_SYNTHETIC_FIXTURES l.131 build_production_fixture in fullscale_fixture.py vs prompt 30 §4 production_fixture.py.
M5 judge:064 - prompt 01 l.256/259-260 PolicyId is the semantic id vs schema 03 l.45 "POL-<content sha>".
M6 judge:064 - FOCUS_SCOPE_KEY default DEMO-787 (prompt 03 l.90) vs SITE=DEMO;PROGRAM=787 (03 registry l.452).
M7 judge:063(59ee) - WorkerRun YAML Kind lists evaluate/acquire/retention no page enqueues; Role values source/stager/retention with no worker in page 10.
M8 judge:062 - prompt 31 l.45/420 OPT-01..OPT-05 vs its own §6.7 table and 10:257-259 OPT-06.
M9 judge:069(5b4c) - page 11 §7.7 gives no names, data keys or grants for the eleven /sim/* operations (may deserve own entry).
M10 judge:068 - 12_GRIDIRON l.48 collect_week_evidence(repo, league, week, policy) vs prompt 24 l.66 (repo, league, season, week, policy, *, identity_key=None).
M11 judge:031(6f13) - schema 05 l.619 CS zone "dataset policy" vs prompt 10 and 09 §2.4 site zone (shift.timezone).
M12 judge:031(6f13) - policy key observations.plan_of_record_rule named by R-15 not found in rebuild-v1.json.
M13 mopup:SK - page 10 l.149 handler worker_scenario vs prompt 29 l.59 run_scenario(services, run).
M14 third:011 - bundles mark extra open-decision gaps INFO while 09 says BLOCKS_EXECUTABLE for all.
M15 third:014 - prompt 29 l.180-184 services.repos vs prompt 03 Services.repositories.
