# 10 · Overlap independent work without delaying checked assignments

[Implementation rules](README.md) · [Original review](../10-orchestration.md)

**Build an opt-in scheduling experiment on a disposable replica.** Use prompt 01 to separate runner startup, approval, board observation and computation. Preserve the current serial path as the fallback. Do not enable speculative scheduling or modify the protected CI workflow in this experiment.

## Choose the safe boundary

Compare `PLAN_STEPS` and `Pipeline._run_selected` in `focus-app/focus/orchestration.py`, `focus-app/.gitlab-ci.yml` and `focus-app/tools/benchmark_cycle.py`. The benchmark waits for the lead's browser before starting the forecast when the board is observed. GitLab waits for executable projection. The application distinguishes successful prerequisites from terminal predecessors. Preserve all existing checks, including the exceptional path in `focus-app/focus/publication/service.py` for a failed executable.

First, measure the maximum recoverable time between completed dispatch checks and completion of the lead browser. If that accounts for little time, report that limit. Separate any gain from removing a benchmark-only dependency from gains possible on the protected runner.

## Implement a separate timed experiment

Create a fixture-only coordinator alongside the prompt 01 harness. Keep the serial harness intact. Use separate authorized processes and connections for the reader and app. Never pass a signer credential, SQL handle, mutable ledger or unverified snapshot across roles. Keep both arms under the same combined CPU and memory limits.

```text
run the existing source, executable, proof, stage, sign and project steps
verify current source and executable head
complete authorized board_dispatch and retain its expected checks
if resource headroom and isolated workers are available:
    start the lead reader using the bound executable and checked actions
    start the existing forecast scheduling worker on the same admitted cut
    record each result independently, prioritizing the lead
else:
    use the original sequential path
before advancing forecast, recheck scope, policy, heads, lease and deadline
join the required proofs, audit, then observe the matching manager view
```

Use the existing paired validation option. Respect the next-cut reserve in `focus-app/focus/pipeline_schedule.py`. Never share a resident app session concurrently. Keep all audit work and charge its time to the same endpoint as the baseline. A failed forecast must leave the accepted executable intact. Record an incomplete lead observation as a failed trial even if management succeeds.

The serial board validator in `focus-app/focus/simulation/benchmark_pipeline.py` asserts that the forecast starts after the lead browser. Add a distinct experiment-specific timing validator that permits only this overlap. Reuse the full identity, authorization, coverage, proof and ordering checks. Test the original validator still rejects the concurrent trace. Record both branches' spans with a constant number of workers. The ideal saved interval is at most the shorter overlapping task before contention and coordination costs.

## Between shifts and at cutoff

Prepare only pinned runtime images, dependency caches and disposable worker capacity ahead of time. Recheck installed revision, preflight, role and scope for every invocation in `focus-app/ops/pipeline_role.sh`. Count any target-cut read and account for warm capacity. Keep scope locking, actual approval waits, retries and late-risk alerts. If the external wait alone exceeds the target, report that floor.

## Verify and roll back

```sh
python -m pytest -q tests/integration/test_pipeline_ci.py tests/integration/test_pipeline_schedule.py tests/integration/test_terminal_leases.py evidence/30/horizon/test_parallel.py
```

Add cases for failed reader, stale source, duplicate trigger, expired lease, interrupted signer, memory pressure and delayed approval. Compare matched serial and concurrent runs. Disable the experiment on lead regression, increased failures or changed plans. Report benchmark savings separately from any verified deployment benefit.
