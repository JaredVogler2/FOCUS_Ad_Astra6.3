# chunk 16 mentions
M1 reconcile:005 - prompt 20 s6.4 runs late_risk_check from the dispatcher process and inserts an outbox event, but focus_outbox_dispatcher has only SELECT/delivered columns on Outbox and no read of PipelineRun/PipelineStep (roles.yaml 61-64).
M2 reconcile:005 - the stager must supply the accepted incumbent for READBACK (prompt 18 lines 95-97, E_COMMITMENT required, SKIPPED=invalid) but focus_stager cannot read vIncumbentAtHead or PublishedPlan (roles.yaml 36; prompt 20:258 "pipeline role only").
M3 reconcile:005 - ArtifactBindings used once (prompt 18:70) and defined nowhere.
M4 reconcile:005 - NeedsJson: JSON array in schema 03_focus_control.yaml:191 vs object {needs, after} in prompt 20:95.
M5 reconcile:005 - prompt 19:109 calls canonical_plan_bytes(cand) while its deliverable is canonical_plan_bytes(candidate, tiers).
M6 reconcile:005 - WorkerRun.Kind (schema 03:86) lists evaluate/acquire/retention kinds page 10 s5 does not, omits twin_build, dispatch_check, disruption_claim, reported_observation.
Spot-checked ids named as already recorded (all exist): SL-01 SL-02 X-FIX-08 R14-10 X-FIX-05 X-FIX-06 P30-04 P14-22 R05-06 P14-08 P14-01 Q06-14 R07b-10 P08-06 P07-02 Q03-04 P03-11 R12b-02 R11a-01 X-FIX-12 P09-10.
Not listed: notes:11-14 entries (results of earlier gap closers, all mentions resolved there); reconcile:006/009/010 collision and bookkeeping remarks (part of existing entries).
