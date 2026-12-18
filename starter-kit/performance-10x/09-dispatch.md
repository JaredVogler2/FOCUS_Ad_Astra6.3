# 09 · Reduce the time to checked actions for the team lead

Follow the [shared review rules](README.md#rules-shared-by-all-prompts). Review only unless implementation is requested separately.

Explain the gap between a finalized executable and a team board with checked, usable assignments. Attribute the cost to the actual application, the benchmark observer and the browser separately.

## Inspect

- [Lead-board timeline](../../focus-app/evidence/30/board_time/README.md#where-the-time-went) had 18.251 s in the dispatch verification interval for 44 assignments. This includes audit work. Separate it from the 1.424 s navigation observation.
- [Board harness](../../focus-app/tools/benchmark_board.py#L50-L175) verifies rows and stored checks. Trace which reads are measurement-only, which the signed-in view requires, and which runner actually initiates dispatch checks in each environment.
- [Original and current cuts](../../focus-app/focus/publication/dispatch.py#L515-L545), [per-action persistence and ranking](../../focus-app/focus/publication/dispatch.py#L548-L664) and [action freshness](../../focus-app/focus/web/plan_views.py#L89-L142). The synthetic batching helper is scoped to one team. Live callers require independent authorization.

## Design the experiment

1. Count snapshot loads, team-wide ranking passes, SQL connections, transactions, per-action writes, proof readbacks and repair-proposal lookups for 1, 44, 50 and more than 50 actions. Keep authorized batches at or below the existing limit. Rank against the entire team-shift even for a partial request.
2. Explore bounded set-based writes or reads within one authorized batch, preserving an individual receipt, decision, latest-source binding and reason per assignment. Preserve partial failure, idempotency and recovery semantics. Compare one unusual or blocked action among many valid ones.
3. Between batches change the source head, eligibility, material release, hold status or accepted plan. Test a stale check, access revocation, duplicate request and another team. Require a fresh decision or explicit refusal. Never reuse a positive dispatch result just because the plan ID stayed constant.
4. Verify the signed-in view shows the same assignments, names within permitted scope, rank, readiness and reasons as independent stored evidence. Deny anonymous access, another team’s data, forecast dispatch and unauthorized costs.

## Return

Deliver the actual sequence from finalization to checked rows, a per-batch round-trip count and estimated or measured savings on the lead clock. Report whether dispatch work delays the manager in the benchmark and whether it also does so in the protected runner. Do not remove independent audit work merely to improve a benchmark.
