# 01 · Build a measurement harness for both signed-in views

[Implementation rules](README.md) · [Original review](../01-baseline.md)

**Deliver a repeatable baseline before optimizing anything.** Add a fixture-only Python harness under `focus-app/evidence/30/pull_to_display/` with an importer, timeline report and tests. Keep production requests, archived evidence, proof bytes and database schema unchanged. Use this same harness revision for both arms of every subsequent experiment.

## Build the observation record

1. Trace `focus-app/tools/benchmark_cycle.py` in `execute` and its nested `call`. Use existing sample output first. Accept the single-sample wrapper from `focus-app/evidence/30/double_sql/compare.py` and the pipeline sample list as separate input adapters. Validate the shape and invoke the applicable existing receipt checks before extracting timings.
2. Capture `pair_id`, arm, revision, observer version, resource limits, workload fingerprint, seed, incumbent, planner options, cache state, recovery mode and attempt. Fingerprint normalized input facts separately from run-specific IDs. Keep the original receipt digest and compare semantic content with an explicit allowlist of volatile metadata.
3. Read cut and first pull from the window and acquisition receipt. For a staged producer require its authenticated pull time. Include any earlier work fetching data for this cut. The local, pre-seeded SQL harness cannot certify company loader latency. Distinguish synthetic monotonic elapsed time from real SQL lease timestamps. Preserve clock warnings.
4. Use `focus-app/focus/simulation/benchmark_pipeline.py` functions `display_engineering`, `validate_board` and `_check_timing` on their supported fixtures. Bind the lead observation to the executable and checked actions, the manager observation to both accepted plans on that source and the expected fleet rows. Record navigation separately using the visible-row observer in `focus-app/evidence/30/board_time/compare.py`. Do not write display times into signed receipts.

```text
if first_pull is missing or clocks cannot be reconciled for this path:
    mark timing unverified and retain the raw evidence
else:
    start = min(first_pull, cutoff)
    for endpoint in [lead, manager]:
        require the endpoint's matching proofs and correct rendered rows
        elapsed_us = observed_utc[endpoint] - start, in integer microseconds
        reject negative, premature or mismatched observations
        retain elapsed_us, shift deadline and check result separately
```

## Account for the whole interval

Build spans keyed by role, step and attempt. Convert each outer end and duration to a start and end in the same clock domain. Sort boundaries and sweep them in O(n log n) time with O(n) storage for n spans. Show overlapping wall time once, nested CPU time separately, plus uncovered waits. Clip at each verified display. Include the interrupted signer and recovery. Keep post-display shutdown and replay as diagnostics. Report timeout phase and last committed state even when no display exists.

## Prove and hand off

Run from `focus-app/` in the locked development environment.

```sh
python -m pytest -q tests/unit/test_benchmark_observer.py tests/integration/test_pipeline_status.py evidence/30/board_time evidence/30/double_sql
```

Add importer tests for an early pull, missing first pull, mixed cuts, stale board, no checked actions, overlapping spans, a retry and a missing manager timestamp. Reproduce the archived 379.641 s and 630.347 s fresh control to displayed precision. Then capture fresh baseline pairs using the [acceptance procedure](12-acceptance.md). Report the observer's own overhead against identical runs. If instrumentation changes decisions or distorts timing, remove it and use the offline importer. Deliver two reconciled timelines and the three largest removable intervals.
