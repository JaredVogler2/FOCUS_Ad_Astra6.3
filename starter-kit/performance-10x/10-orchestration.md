# 10 · Find safe overlap without delaying the executable

Follow the [shared review rules](README.md#rules-shared-by-all-prompts). Review only unless implementation is requested separately.

Draw three dependency diagrams for the Python pipeline, protected GitLab runner and synthetic benchmark. Determine what actually serializes the work. Quantify gains available from reducing idle time or overlapping independent computation without weakening approval or acceptance.

## Inspect

- [Step declarations](../../focus-app/focus/orchestration.py#L32-L47) and [dependency evaluation](../../focus-app/focus/orchestration.py#L296-L346). A required completed step and a predecessor reaching a terminal state have different meanings. Forecast scheduling needs admitted input and waits for the executable signer to reach a terminal state.
- [Protected pipeline](../../focus-app/.gitlab-ci.yml#L167-L314) uses a scoped resource group, separate jobs, paired scheduling and validation, manual signers and an explicit project dependency for the forecast. [The role launcher](../../focus-app/ops/pipeline_role.sh#L56-L107) also checks the revision, preflights and obtains a verified approver. This is a nonproduction configuration.
- [Publication order](../../focus-app/focus/publication/service.py#L149-L207), [forecast time reserve](../../focus-app/focus/pipeline_schedule.py#L20-L69) and [benchmark call order](../../focus-app/tools/benchmark_cycle.py#L818-L874). The benchmark observes a board before computing the forecast when enabled. Its order is not evidence of every deployment dependency.
- [Earlier concurrent trial](../../focus-app/evidence/30/horizon/PARALLEL.md) showed parity under reduced load. Host contention prevents a reliable speedup estimate.

## Design the experiment

1. Mark time waiting for a worker, scope lock, process startup, preflight, approval, handoff, I/O, project verification, browser observation and background work. Determine the irreducible floor from approval and upstream waits. If that floor exceeds the tenth target, name the operational decision required.
2. First evaluate lower-risk options such as warm isolated role runners, prebuilt dependencies, faster attestations with fresh checks and preventing unrelated work from competing for the same resources. Keep one active production cycle per scope and role isolation. Never infer approval from the trigger.
3. Separately evaluate provisional forecast computation against the same verified cut in a sandbox if policy permits. Give the executable CPU, memory and SQL priority. Maintain separate ledgers and fresh source, policy, incumbent, deadline and head checks before any result can advance. Discard stale results. Keep existing signing order, failure exceptions and independent validation. List required policy changes instead of silently bypassing dependencies.
4. Compare equal-resource sequential and overlapped runs with identical work, isolated measurement and concurrent readers. Include delayed approval, duplicate trigger, expired lease, moved head, interrupted signer and forecast failure. Measure total memory including SQL and browsers.

## Return

Provide the three diagrams, critical-path seconds and expected upper bound from each independent overlap. Reject changes that delay checked work for the lead, mix revisions or allow an unauthorized transition. State which findings apply only to synthetic measurements.
