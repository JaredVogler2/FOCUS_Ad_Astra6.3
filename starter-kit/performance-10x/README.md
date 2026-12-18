# FOCUS performance review · From first pull to usable schedules

**Start with the SQL snapshot path. Then measure the repeated work between scheduling, independent validation and publication.** The current evidence cannot establish a full-volume end-to-end speedup. It does show why tuning the dashboard alone will miss the goal.

**Ready to implement?** Open the [12 implementation prompts](implementation/README.md) for algorithms, test commands, performance budgets and rollback steps. The review queue below remains read-only.

This is a read-only review of [JaredVogler2/FOCUS_Ad_Astra6.3 at d8315ba](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/tree/d8315ba4fc42cdcb5c17c8190cd4fe677eba66b0). All timings below come from earlier synthetic studies in the repository, across different revisions and configurations. No new benchmarks ran for this review. This backlog supplements [Stage 30](../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md). It changes no application behavior, policy, stage status or historical evidence.

## What would count as 10×

Start both clocks at the **earlier of first upstream pull and data cutoff**. Count queueing, transfer, computation, approval waits, recovery, publication, API calls and rendering. Use two independent finish points.

- **Lead** — A signed-in team lead sees the current accepted executable shift, with the correct assignments, ranks, checked readiness and hold reasons. An unchecked row cannot stand in for a checked action.
- **Manager** — An authorized manager sees that same executable and the matching through-delivery forecast, with all aircraft, known and unknown outcomes, and the correct economic visibility.

For each endpoint and workload, the target is **one tenth of its own measured baseline elapsed time** on equivalent resources. Keep the [900-second lead display goal and actual shift deadline](../../focus-app/docs/execution/SCALE_REPORT.md#what-must-be-ready) as separate tests. A 900-second timeout gives no completed baseline. A 90-second finish would be promising, but the exact ratio would still be unknown.

| Existing evidence | Lead | Manager | How to use it |
| --- | ---: | ---: | --- |
| [11,588 jobs, fresh SQL with browser timing](../../focus-app/evidence/30/board_time/README.md) | 296.420 s | 453.339 s | Illustrative tenth targets of 29.642 s and 45.334 s |
| [23,176 jobs, fresh SQL](../../focus-app/evidence/30/double_sql/README.md) | 379.641 s | 630.347 s | Illustrative tenth targets of 37.964 s and 63.035 s |
| [23,176 jobs, interrupted signer on a separate server](../../focus-app/evidence/30/double_sql/README.md) | 419.597 s | 689.377 s | Compare recovery with recovery |
| [204,675 jobs, full CS722 SQL](../../focus-app/evidence/30/storage_sql/CAPACITY.md) | Unobserved | Unobserved | Source alone took 1,140.253 s with an extended diagnostic lease |
| [214,697 jobs, dated file trial](../../focus-app/docs/execution/SCALE_REPORT.md#where-the-time-goes) | Unobserved | Unobserved | 5,157.150 s through both validations, excluding SQL publication and display |

These are individual observations. Remeasure on the reviewed revision with the same benchmark for both alternatives. Report the original synthetic harness and the full upstream-to-browser path separately. The external company loader and human approval latency are not established by the synthetic results.

## What the code review found

| Priority | Finding | Consequence |
| --- | --- | --- |
| 1 | [Admission](../../focus-app/focus/data/acquisition.py#L534-L632) prepares a manifest, seals, writes the snapshot, verifies SQL and only then promotes. [Projection insertion](../../focus-app/focus/data/projections.py#L893-L923) normally recomputes the manifest. | Of the 1,140.253 s source diagnostic, projection writes used 508.535 s and readiness inserts 91.475 s. Even eliminating both leaves 540.243 s of source work. Test changes to how much is built, copied and verified, as well as transport. |
| 2 | [The optimizer](../../focus-app/focus/engine/max/optimizer/orchestrator.py#L432-L512) decodes neutral and economic schedules, then decodes proposals again. [The decoder](../../focus-app/focus/engine/max/optimizer/greedy.py#L213-L269) initializes readiness across the fleet per pass. | The dated file forecast spent 1,025.443 s and 1,057.404 s on its first two passes even with zero improvement moves. Optimize the common path while keeping both economic alternatives. |
| 3 | [Candidate persistence](../../focus-app/focus/engine/schedule_cli.py#L105-L157), [artifact checks](../../focus-app/focus/publication/service.py#L210-L249) and [staging](../../focus-app/focus/publication/service.py#L284-L371) process large representations across trust boundaries. | In the 23,176-job fresh cycle, validation, staging, readback and signing used 300.714 s versus 140.880 s in the two scheduling workers. Even instantaneous scheduling would leave 489.467 s to the manager. Preserve the independent proofs. |
| 4 | [Pipeline status](../../focus-app/focus/pipeline_status.py#L173-L208) requires an observed display time. [Project completion](../../focus-app/focus/pipeline_publication.py#L137-L158) returns a verified manifest without that timestamp. [The benchmark](../../focus-app/tools/benchmark_cycle.py#L820-L869) observes the browser separately. | A successful backend step cannot prove that the user saw the plan. Attribute benchmark-only audits, display time and actual runner waits separately, with no change to comparison boundaries. |
| 5 | [Browser boot](../../focus-app/focus/web/static/js/workspace.js#L194-L259) requests context before rendering. [Dispatch](../../focus-app/focus/publication/dispatch.py#L598-L640) checks the current cut and records each action. | On the 11,588-job trial, signed-in navigation was 1.424 s and 3.241 s, each under 1% of its total. The dispatch and audit interval was 18.251 s. Measure them separately. |

## Prompt queue

Each link opens a task to give an agent. Use the order below for a single agent. After 01, independent investigations can run in parallel. Give one reviewer ownership of the final comparison. Check off a task only when its requested evidence or a specific blocker is recorded.

- [ ] [01 · Establish the two clocks and comparable baseline](01-baseline.md)
- [ ] [02 · Reduce SQL projection and readiness write time](02-sql-writes.md)
- [ ] [03 · Reconcile incremental pulls and bound capture memory](03-source-pull.md)
- [ ] [04 · Reuse verified admission and snapshot work](04-admission-replay.md)
- [ ] [05 · Reduce repeated graph work in both scheduling passes](05-scheduling.md)
- [ ] [06 · Accelerate exact crew and shared-resource searches](06-crew-search.md)
- [ ] [07 · Reduce repeated plan encoding and validation overhead](07-validation.md)
- [ ] [08 · Shorten staging, signing and read-model publication](08-publication.md)
- [ ] [09 · Get checked assignments to the lead sooner](09-dispatch.md)
- [ ] [10 · Find safe overlap and remove avoidable runner delays](10-orchestration.md)
- [ ] [11 · Reduce signed-in queries and time to correct rows](11-user-display.md)
- [ ] [12 · Decide whether the integrated path is 10× faster](12-acceptance.md)

For a first session, paste this into Kiro or Codex from the repository root.

> Read starter-kit/performance-10x/README.md and execute prompt 01 in review-only mode. Inspect current code and existing evidence. Return the two timing maps, missing measurements and first three experiments ranked by possible seconds saved. Make no changes. Stop at the evidence boundary.

## Rules shared by all prompts

1. **Default to review only.** Read [AGENTS.md](../../AGENTS.md), [current goals](../../focus-app/docs/execution/GOALS.md), [progress](../../focus-app/docs/execution/PROGRESS.md) and [stage status](../../focus-app/docs/execution/STATUS.json). Check for changes since the reviewed revision. Report findings in the response. Each experiment below is a specification for a future authorized engineering session. Do not edit files, run jobs, query business systems or deploy from a review request. If asked to implement later, isolate one reversible experiment at a time and run the named controls.
2. Keep the complete dynamic fleet, full horizon, all input facts and [hard constraints](../../docs/reference/06_SCHEDULING_CONSTRAINTS.md). Preserve the [economic comparator](../../docs/reference/05_ECONOMIC_OBJECTIVE.md), protected assignments, unknown sets, hold reasons, exact costs, deterministic choices and canonical evidence. Keep executable and conditional outputs distinct. A faster but different decision goes to a separate quality study.
3. Require independent validation with zero violations and zero required skips for accepted outputs. Preserve rejection of invalid inputs, role separation, atomicity, immutable history, signatures, recovery and access controls. No smaller workload, relaxed checks, reduced search, extra hardware or hidden preparation in a speed comparison.
4. **Return for every task** the revision, relevant source lines, observed versus inferred costs, proposed change, tests, failure cases, measured or still-unmeasured seconds, resource tradeoffs and keep/reject decision. Rank by wall seconds removed from each endpoint. Never add isolated percentage improvements. Keep real rows, internal schemas, identifiers, credentials, queries and results in approved company storage.
