# chunk 22 mentions
1. reconcile:041 (a) - admission step `order` stated only for workforce 7, qualifications 8, calendars_cs 10, pools 11 (prompts 07, 08); prompts 09, 11, 12, 14, 16 give no order/step class; prompt 06 line 225 needs pools before stage 11's step.
2. reconcile:041 (b) - prompt 06 line 229 propagate(book, hard_edges, topo_order) vs prompt 11 line 124 propagate(topology, reasons, anchors, labels) and prompt 12 §6.1 step 5 caller.
3. reconcile:041 (c) - page 11 lines 82, 699-701, prompt 29 lines 146, 236, prompt 26 lines 258-260 call focus.TwinBuild requested / not yet in YAML; 13_focus_analytics.yaml 2-31 defines it.
4. reconcile:041 (d) - behaviour when a step's `requires` are absent described only in prompt 07 lines 320-321, not in prompt 06.
5. reconcile:019 - prompt 15 line 394 tests engine budget 0.01 s; CandidatePlan.BudgetSeconds int NOT NULL (08_focus_planning.yaml line 27).
6. reconcile:018 (a) - 12_GRIDIRON line 570 `gridiron-week --enqueue` creates focus.WorkerRun; Gridiron role has no INSERT on it (roles.yaml 68-74).
7. reconcile:018 (b) - prompt 20 line 224 late_risk_check runs in the dispatcher, which has no INSERT on Outbox; writer of plan.accepted named nowhere.
8. reconcile:018 (c) - a step whose last attempt crashes stays 'running' with expired lease; claim_step returns EXHAUSTED and persists nothing; cascade never fires.
9. reconcile:020 (a) - prompt 06 lines 168, 224 pass only the planning policy to open_decision_gaps; prompt 01 line 286 tests planning bundle; 04 lines 243-244 and 03 lines 380-381, 657 expect every open decision (10 ids only in grading/Gridiron bundles).
10. reconcile:020 (b) - DEC-31 in open_decisions of grading-demo-v1.json and gridiron-v1.json with different live_effect texts; 03 line 388 one row.
(not listed: reconcile:018 (d)/(e) and reconcile:021 P14-23 observation - remarks on the corrections of existing entries P20-27, P20-02, P14-23, category (e).)
