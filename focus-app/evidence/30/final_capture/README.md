# Single-use FINAL candidate bytes

Brief 07 is a fixture-only experiment. It is disabled unless a direct in-process test requests a private byte cap. No request field or setting enables it. The normal encoder remains the fallback. Remove the explicit test option to roll back.

The [capture](../../../focus/engine/final_capture.py) recognizes only the worker's closed set of frozen record types. It pins the types, boundaries, keys and immutable values of the entire candidate before validation. A frozen record in an opaque field can contain a mutable list. The [regression test](../../../tests/integration/test_final_capture.py) demonstrates that change and rejects reuse. Unknown types and excessive guard space use the existing encoder. The raw byte cap is separate from a bound of 16,777,216 pinned references. Both consume memory. There is no spill.

Only an accepted candidate FINAL can supply bytes. The validator reconstructs both hashes while streaming. PATH, rejected repair, probe, independent stored decode, serialized FINAL, DETACHED, READBACK and DISPATCH retain their own checks. At storage the whole batch passes lineage first. For the winning plan, the experiment checks every pinned value, proof, scope, worker, snapshot, policy, length and encoding, then consumes once. Payload construction recomputes SHA-256. Both candidate and validation receipt still require exact durable readback. A failure, cancellation or worker exit releases the temporary state.

## Correctness checks

On the working diff against clean `fa23387`, the seven named controls passed 132 tests before the change. The selection below including the schedule budget yielded 143 passes with capture enabled. Of 24 worker entries 18 captured 1,026,304 bytes in total and two fell back to the original encoder because the full winner recorded a rejected repair's validation violations. Four entries did not reach the final capture read. Four targeted repair and probe tests confirmed those fallbacks. The disabled run plus new tests, settings and policy registry passed 299 tests. Of those, 33 new cases cover cap boundaries, both wire formats, proof mutations, interruptions, coverage omissions and worker identity. Recheck clean revisions before any promotion.

```sh
cases="tests/unit/test_candidate_seal.py tests/unit/test_plan_batches.py tests/unit/test_validation_coverage.py tests/integration/test_candidate_decode.py tests/integration/test_plan_wire.py tests/integration/test_pipeline_schedule.py tests/integration/test_validation_artifact.py tests/integration/test_schedule_budget.py"
python -m pytest -q --tb=short $cases -p evidence.30.final_capture.trial -rP
python -m pytest -q --tb=short $cases tests/integration/test_final_capture.py tests/unit/test_settings.py tests/unit/test_policy_registry.py
```

## Matched measurement protocol

The [preflight control](first-484f2a6.json) on clean 484f2a6 used the ordinary wire and the unchanged executable worker for the validator fixture with 19 jobs across six lines. It reached 400 moves, 402 PATH validations, one FINAL validation and three retained paths. All four persisted artifacts matched on readback. The winner occupied 58,730 bytes and the worker took 9.128 s including 0.458 s for persistence and checks. This preflight establishes the [observer](sample.py) on one path. It cannot contribute half of a pair.

Run `nice -n 12 taskset -c 4 python -m evidence.30.final_capture.study /path/to/new/private/study` on a clean Linux checkout, choosing an available CPU in advance. Keep that same CPU for all observations on a host. The [trial](study.py) uses three noise controls then five alternating pairs per purpose and wire. Each worker is a fresh process. The 300-second guard is experimental. Both arms keep 400 moves and allow 20 repairs. The sample verifies its own full canonical bytes and readback before releasing the worker. Cross-worker comparisons bind objective, dispositions, exact per-aircraft economics, commitments, accepted moves, coverage and decision digest. Timing, candidate and validation IDs can vary across workers. Each matched pair uses the same hash seed.

Run the same command on the pinned checkout to resume. Only whole linked groups count. Private attempts stay available after interruption or failure. A speed claim requires a lower median beyond the reference range and at least three paired wins. Report memory, disk, capture hits and elapsed times independently. Concurrent studies share the host. This fixture has no SQL publication or display path. Keep the incumbent pending larger trials, SQL readback, full proof matrix and both display comparisons.
