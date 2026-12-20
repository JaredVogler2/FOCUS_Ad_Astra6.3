# Resident fixture worker

Stage 30, brief 04. Keep the default isolated pairs. The draft resident worker remains a synthetic experiment. For comparison, retain f9c9a32 for the prior resident session. [The application binding](../../../focus/data/snapshot_store.py) is a frozen record. Each [pipeline invocation](../../../focus/orchestration.py) gets new purpose-specific state and each step still claims a lease. The executable pair may seed one cut only after both its independently committed operations succeed. A blocked or partial pair evicts it even if input authentication already succeeded. The forecast pair expires it.

| Consumer | Always required | Eligible reuse |
| --- | --- | --- |
| Source | Landing capture, ordered journal readback, admission, projections and committed verification | None of the app worker |
| Executable schedule | Scope, promoted source, bounded payload, complete reconstruction, canonical bytes and current commitments | Cold |
| Adjacent validation | Separate lease, persisted candidate, scoped header and seal, payload digest, all source rows and receipts, final and detached checks | Same verified cut within the pair |
| Stage and sign | Distinct credentials, independent committed reads, proofs and readbacks | None of the application binding |
| Dispatch | Current authority, head and evidence checks, dispatch eligibility for each action | Original verified facts only. A newer cut gets its own check |
| Forecast | Fresh purpose, new ledgers and validation state, reauthenticated scope, source, payload and all datasets | Only the immutable executable input. No prior assignments or decisions |
| Next cut | New process and current source evidence | No application object |

The decoded-index audit found two mutable children. The census index now freezes its map reference. Sealing the disposition book detaches the original maps, freezes reasons in insertion order and blocks reassignment or deletion. The [recursive test](../../../tests/integration/test_resident_binding.py) traverses the retained admission, including derived indexes and policy values. Closing the cycle, an error, interrupted worker, changed privilege, new source version, process or worker change ends reuse. A new authorized worker starts cold. The 512 MiB default payload ceiling still applies. A compressed digest can avoid a second SQL decompression. Fixture file reads still authenticate the full member. The test changes a gzip timestamp while preserving uncompressed bytes.

Run from the candidate checkout with locked dependencies

```sh
python -m pytest -q --tb=short tests/unit/test_scope.py tests/unit/test_readiness.py tests/unit/test_snapshot_builder.py
python -m pytest -q --tb=short tests/unit/test_snapshot_replay.py tests/unit/test_admission_readback.py tests/unit/test_template_reuse.py tests/integration/test_paired_replay.py tests/integration/test_cycle_replay.py tests/integration/test_scoped_sql_payload.py tests/integration/test_resident_binding.py tests/bench/test_benchmark_session.py
python -m ruff check .
python tools/check_imports.py
```

The first group passed 51 checks. The second initially passed 121 with three child-session failures because the pipe test supplied only a role and mode. Using a complete fixture service restored all 39 session checks. The full second group then passed 124 checks in 217.90 s on a shared host. The successful fixture sequence observed one reconstruction, reauthenticated dispatch reads and a forecast input hit. Fault cases retain the original evidence and cannot publish a forecast. The [worker tests](../../../tests/integration/test_cycle_replay.py) cover post-executable corruption and the [SQL cursor tests](../../../tests/integration/test_scoped_sql_payload.py) exercise scope and digest checks. They cannot establish SQL wall time or lower memory use.

Next compare paired SQL workers, resident workers and a source-only direct template trial. Require the lead and manager observations, rendered values, all decisions, validation coverage and memory by role. A deadline difference cannot be used as parity. Remove `--resident-app` to return to ordinary isolated workers.
