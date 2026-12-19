# Implementing a faster FOCUS scheduling cycle

**Goal** — Reduce the time from the first data pull to correct schedules on both signed-in screens by a factor of ten. This is the implementation companion to the [performance review](../README.md), anchored at [112b858](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/tree/112b858a0344defe1a89559da8ed9351934d5a32). These are future engineering instructions. Opening this folder starts no work and adds no calls to the scheduling cycle. All speed targets are unproven.

For a method that deliberately changes scheduling decisions, use [algorithm discovery](../../codex/02-algorithm-discovery.md) and its [deterministic replay gate](../../codex/03-deterministic-replay.md). This performance series keeps the same decisions to isolate speed gains.

## Start one implementation session

Paste the following from the repository root into Codex or Kiro when ready to implement.

> Read AGENTS.md and starter-kit/performance-10x/implementation/README.md. Implement only 01-baseline.md from that folder on an isolated branch using synthetic inputs. Inspect current code first. Build the two-clock measurement harness, verify archived controls and run fresh disposable tests where supported. Return the diff, reproducible commands, results and missing evidence. Keep production defaults and release status unchanged. Stop after this prompt.

For later sessions substitute the chosen filename and give the agent the baseline report and accepted predecessor revisions. Run the [review prompts](../README.md#prompt-queue) when you want analysis only. No model, agent loop, external AI service or interactive approval added by these instructions belongs in the scheduler. Existing human approvals remain part of the measured workflow.

## Work queue

| Order | Implementation prompt | Hand off |
| --- | --- | --- |
| 01 | [Measure actual first pull and both displays](01-baseline.md) | Pinned control and two timelines |
| 02 | [Stream checked SQL projections](02-sql-writes.md) | Verified insert, readback and rollback results |
| 03 | [Reconcile changes and encode source rows once](03-source-pull.md) | Complete, versioned cut and independent census |
| 04 | [Reuse verified input and model templates](04-admission-replay.md) | Reauthentication and invalidation tests |
| 05 | [Share initial readiness work across decodes](05-scheduling.md) | Equivalent neutral, economic and repair decisions |
| 06 | [Accelerate constrained crew searches](06-crew-search.md) | Exhaustive parity and measured hit rate |
| 07 | [Capture final candidate bytes during hashing](07-validation.md) | Verified payload, proof and memory results |
| 08 | [Prepare signed display rows once](08-publication.md) | Matching signed manifests and recovery |
| 09 | [Reduce dispatch SQL round trips](09-dispatch.md) | Checked actions and failure behavior |
| 10 | [Overlap independent work safely](10-orchestration.md) | Endpoint timings and dependency proof |
| 11 | [Render the fleet before secondary panels](11-user-display.md) | First useful frame and all panels complete |
| 12 | [Measure the combined result and decide](12-acceptance.md) | Reproducible verdict and rollback record |

Start with 01. After that, use separate worktrees for the input tasks 02–04, optimizer tasks 05–06, publication tasks 07–09 and browser task 11. Use one owner per shared file. Run 10 after the sequential results are stable and 12 after integration. Prioritize observed wall seconds, so a costly but low-frequency path can be rejected before implementation.

## What happens when

| Between shifts | At the cut and before display |
| --- | --- |
| Keep a verified source history where revisions and removals are trustworthy. Prepare static schema and dependency templates. | Freeze a consistent upper revision, reconcile the complete census, bind current evidence, rebuild invalid entries and reject untrusted data. |
| Index versioned qualification holdings and calendars if the source permits. Keep mutable scheduling state out of the cache. | Verify current roster, attendance evidence, eligibility across the entire assignment, resource capacity, parts, QA, rework and protected work. |
| Prepare pinned worker images and static web assets. Keep the existing accepted plan available. | Acquire fresh leases, run the deterministic scheduler and independent checks, stage and read back, obtain authorization, publish and verify both screens. |

Background collection never starts another solve or grants dispatch authority. Measure its CPU, storage, network and effect on concurrent users. Any advance read specifically for the measured cut starts the pull clock. Track the age of every reused fact, the last complete revision and its fallback cost. No work may be hidden by moving it outside a stopwatch.

## One integrated performance budget

Keep the [repository's engineering allocation](../../../focus-app/docs/execution/SCALE_REPORT.md#next-engineering-tests) separate from the 10× comparison. These are provisional diagnostic allocations for the lead path. They do not change policy, approval or lease settings.

| Nonoverlapping lead interval | Seconds | Cumulative seconds |
| --- | ---: | ---: |
| Producer, transport, admission and verified SQL snapshot | 180 | 180 |
| Load and compute executable assignments | 360 | 540 |
| Independent final checks | 60 | 600 |
| Stage and read back | 120 | 720 |
| Sign and publish | 60 | 780 |
| Dispatch checks and usable lead display | 30 | 810 |
| Waiting and recovery reserve across the cycle | 90 | 900 |

Count each interval once, including waits for approvals. A wait already measured inside a stage cannot also consume elapsed time a second time in the reserve. Measure the additional forecast and manager path from the same start. The 900-second lead target and the shift-start deadline both stand independently of the relative speedup.

For each endpoint set its 10× target to its own baseline divided by ten. On the [23,176-job fresh synthetic example](../../../focus-app/evidence/30/double_sql/README.md), the lead would need 37.964 s and the manager 63.035 s, rounded. Those are examples only. The full 204,675-job SQL workload lacks a completed reference through both displays. Never substitute a timeout, reduced fleet or file-only run. Separately explore 20–50× for a changed shift against its matched full recomputation, and under two seconds from navigation for an already published view. Neither stretch goal replaces the two end-to-end comparisons.

## Implementation rules

1. Read [project instructions](../../../AGENTS.md), [goals](../../../focus-app/docs/execution/GOALS.md), [current status](../../../focus-app/docs/execution/STATUS.json), [progress](../../../focus-app/docs/execution/PROGRESS.md) and the linked review before editing. Stay within Stage 30. Recheck current names and active experiments. Follow the generated-schema workflow if SQL objects change. Keep the old implementation available, default to it and separate each experimental option. Do not deploy, alter live systems or publish plans.
2. Use synthetic data and disposable services. Keep company source mappings, real data, credentials, workplace results and logs inside approved systems. Paths start at the repository root. Run commands from `focus-app/` with locked dependencies and the documented test prerequisites. A missing service or skipped test is an evidence gap. Report it precisely.
3. Match inputs, search effort, resource limits and observers. Keep the entire fleet, full horizon, protected commitments, [exact economics](../../../docs/reference/05_ECONOMIC_OBJECTIVE.md), all [constraints](../../../docs/reference/06_SCHEDULING_CONSTRAINTS.md) and independent validation. Accepted results require zero violations and zero skipped required checks. Preserve rejection semantics, purpose isolation, authorization, signatures, append-only history, deadline behavior and recovery.
4. Measure the full cost of invalidation, cache misses, spills, cold starts, checks and retries. Require identical canonical bytes for the same bound artifact. Compare decision digests, cost fractions, unknown sets, roster choices, hold reasons and rendered values across independent runs. Explain legitimate volatile differences. Any changed decision belongs in a separate optimization-quality study.
5. For every prompt deliver one reviewable diff, baseline and candidate revisions, reproducible test commands, measured hit counts, stage and endpoint wall seconds, peak memory and disk, failure cases, rollback steps and a keep, reject or unverified decision. If the benefit disappears end to end, leave the change disabled. Do not claim live verification from synthetic results.
