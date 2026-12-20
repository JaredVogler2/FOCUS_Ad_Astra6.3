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

The [worker profiler](sample.py) is pending verification. Run `PYTHONHASHSEED=42 python -m evidence.30.final_capture.sample "$out/reference.json" reference EXECUTABLE ordinary` from a clean checkout in the locked environment after the normal refresh study. Include both purposes and wire modes, three noise controls and five alternating pairs with the 300-second experimental guard and unchanged 400/20 work limits. Keep SQL readback, memory, both displays, mutation coverage and the full proof matrix open. No speed or release conclusion.
