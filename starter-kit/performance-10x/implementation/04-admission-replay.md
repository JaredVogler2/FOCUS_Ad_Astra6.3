# 04 · Reuse one immutable cut across paired application steps

[Implementation rules](README.md) · [Original review](../04-admission-replay.md)

Extend the existing fixture-only resident application experiment in `focus-app/tools/benchmark_session.py` and `focus-app/tools/benchmark_cycle.py`. Use the existing `resident_app` option as a control. Compare three arms on the same workload. Run isolated schedule-to-validation pairs, the current resident session, then a resident session with verified cross-shift template reuse. Preserve each lease, committed-input read, independent proof and failure path.

## Limit lifetime to one cut

Use `cycle_replay`, `paired_replay` and `_AppReplay.recheck` in `focus-app/focus/data/snapshot_store.py`. Preserve the fixture-only restriction. Invoke `Pipeline.run_role` in `focus-app/focus/orchestration.py` with `through_validation=True` for each purpose when its dependencies allow. Keep the source, stager, signer and dispatch responsibilities separate.

Extend the existing single entry in `_CycleReplay`. Make the retained input binding immutable. Check process and service identity, authorized scope, run, snapshot ID, seal, compressed digest, policy and schema revisions, code reference and permitted application use. Bind purpose-specific pair state afresh. Audit mutable children of the decoded snapshot before sharing it. Put mutable indexes, crew ledgers, solver state and validation workspaces in each consumer.

```text
authorize the requested step and current source
if no eligible entry:
    reconstruct via rebuild_from_run and compare canonical bytes
else:
    re-read the scoped header, seal and compressed payload digest
    recheck every dataset and receipt against the manifest
    require unchanged authenticated inputs
run the step using fresh decision and validation state
retain input only after successful paired verification
```

Use `_read_bound` and `_sql_read` for the scoped SQL checks. Keep `rebuild_from_run` in `focus-app/focus/data/snapshot_builder.py` as the cold reference. Evict on contention, supersession, changed authorization, restart, lease loss, exception or cycle exit. Rebuild an authorized cache miss. Reject tampering or unauthorized use immediately.

## Separate cross-shift reuse

Pass a bounded, versioned template bundle between two consecutive fixture cuts in the source role only. Never pass an application worker or its decoded snapshot to the next cut. Between shifts, cache only immutable direct precedence templates from `_direct_template` in `focus-app/focus/data/graph_template.py`. Key by scope, ordered PNET content digest, model, successor, effective rules and policy revision. At cutoff require prompt 03’s verified generation. Rebind source ordinals to current evidence and call `_instantiate_direct` against current line-local endpoints. Use the general path for ambiguous rows, rework and missing endpoints. Never reuse an earlier evidence reference.

Authentication remains linear in source bytes. Template hits avoid compilation but still require linear endpoint work. Measure retained memory plus peak temporary allocations against existing payload limits. Evict before exceeding the worker budget.

## Run from `focus-app/`

```sh
python -m pytest -q tests/unit/test_snapshot_replay.py tests/unit/test_admission_readback.py tests/unit/test_template_reuse.py tests/integration/test_paired_replay.py tests/integration/test_cycle_replay.py
```

Add changed-lag, reordered evidence, same-count correction, post-executable tampering, worker death and privilege-loss tests. Require identical snapshot, census, graph, gaps, eligibility, decisions and independent checks. Count reconstructions, decompressions and peak memory per role. Retain reuse only when total paired SQL time to management falls without delaying the lead. Roll back by closing the resident context, clearing templates and returning to isolated pairs.
