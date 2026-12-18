# 07 · Capture the FINAL candidate byte stream during independent hashing

[Implementation rules](README.md) · [Original review](../07-validation.md)

Implement one reversible experiment inside the scheduling worker. Eliminate a second canonical encoding of the same immutable FINAL candidate when persisting it. Keep every independent validation, the hash checks at persistence and the full durable readback. Leave retained PATH candidates on the original route so rejected proposals never allocate buffers.

## Capture only one candidate

Start at `execute_worker` and `persist` in `focus-app/focus/engine/schedule_cli.py`. Trace the worker’s winning `_finalize` in `focus-app/focus/engine/max/optimizer/orchestrator.py`. In `focus-app/focus/validation/plan.py`, `_hashes` already computes the unsigned payload digest and the full logical record digest while supporting a bounded output stream.

Give the worker a private, optional, single-use buffer. Thread it explicitly to the scheduler’s FINAL validation only. Do not expose it as a request parameter or include it in deterministic receipts. Keep dispatch, stored validation, serialized artifacts, probe audits and detached checks independent. Verify deep immutability and that the current persistence contract permits reuse before enabling the branch.

```text
during candidate FINAL:
    tee the normal unsigned chunks into a capped worker buffer
    if local capture budget exceeded: discard buffer and finish hashing
    after successful validation bind exact candidate, receipt, worker,
        scope, purpose, snapshot, policy, encoding, length and both digests
at persistence:
    run existing whole-batch lineage checks
    if no capture: use existing bounded encoder
    else:
        consume once and verify all bindings and size limit
        recompute payload SHA from captured bytes
        compare payload SHA with candidate and capture, check full digest against receipt
    write original payload and receipt and independently read both back
finally:
    release all captured bytes
```

Use a capped sink that stops retaining chunks on local overflow without interrupting the validator’s digest calculation. Respect the separate repository payload limit. Preserve normal rejection of oversized candidates. Fail closed on a mismatched binding, mutated input or corrupted buffer. Object identity alone cannot establish immutability. If any contributing value may change after validation, or independent re-encoding is required, keep the original implementation.

## Measure the tradeoff

A payload of S bytes still requires O(S) hashing and database transfer. This removes one structured encoding pass for eligible candidates, at the cost of up to the capture cap in earlier live memory. Start in memory without disk spill. Count bytes retained while PATH candidates are stored. Clear on repair probe, cancellation, validation failure, retry or worker exit. No captured state crosses authorization boundaries or shifts. Between shifts retain only timing and resource statistics.

From `focus-app` run both modes.

```sh
python -m pytest -q tests/unit/test_candidate_seal.py tests/unit/test_plan_batches.py tests/unit/test_validation_coverage.py tests/integration/test_candidate_decode.py tests/integration/test_plan_wire.py tests/integration/test_pipeline_schedule.py tests/integration/test_validation_artifact.py
```

Add ordinary and framed cases, cap boundaries, altered bytes, mismatched scope, rejected repair, duplicate consumption and interrupted persistence. Compare exact bytes for the same candidate, proof coverage, rejection codes, SQL readbacks and retry behavior. Record encoding CPU, full worker wall seconds and peak memory on both purposes. Revert to the original encoder if integrity, memory headroom or net elapsed time regresses.
