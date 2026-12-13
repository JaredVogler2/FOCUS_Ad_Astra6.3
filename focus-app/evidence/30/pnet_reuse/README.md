# Reusing model-level job pairs between shifts

Use the [producer](../pnet_export/README.md) to read a complete, consistent snapshot of the job-pair relation. Keep the three files together in immutable storage controlled by the producer. Keep the manifest hash and the revision binding separately under access control. Both commands below operate on the stored files. Neither command changes SQL Server, signs a stage receipt or schedules work.

## Example using the four synthetic pairs

Run the [sample export](../pnet_export/README.md#try-the-four-row-synthetic-sample) first and keep the same shell. The source revision and [confirmation](confirmation.json) are test inputs. Substitute a trusted upstream revision and independently supplied confirmation in a real integration.

```sh
.venv/bin/python -m tools.pnet_preload prepare "$out" \
  --scope 'SITE=DEMO;PROGRAM=787' --upstream-revision synthetic-1 \
  --manifest-sha e351ecd78056c520e00196de5ac7a78e27865536e5c468db80f284ecca04bc88

.venv/bin/python -m tools.pnet_preload check "$out" \
  --scope 'SITE=DEMO;PROGRAM=787' --cutoff-utc 2026-10-26T17:40:00Z \
  --binding-sha 3e3befbb66535904fed17892cf8efac66976e201576863c3c8b779decb3a88ee \
  --confirmation evidence/30/pnet_reuse/confirmation.json
```

1. **At refresh**, `prepare` replays the complete raw audit and verifies every output row against the protected manifest digest. It returns the digest of the manifest identity, scope and immutable revision together. A later job must use this saved value.
2. **At each cut**, obtain proof of coverage through the exact extraction instant from the producer. It must account for additions, replacements, deletions and duplicate multiplicity, including corrections that preserve both count and maximum load time. The trusted revision must describe the same relation and projection as the original extraction. It can refer to persistent source metadata if the owner guarantees these properties. If the source has no such facility, take a fresh consistent full extract. Do not manufacture confirmation from the cached file, a row count or a clock.
3. **If unchanged**, `check` compares the revision, scope, cutoff, row count and canonical ordered content digest, verifies both file hashes by streaming, and leaves every original clock intact. An older revision, changed digest, late load, expired load or missing artifact stops reuse. A new complete exchange and binding are needed if the data changed. The 36-hour policy applies to the newest original load clock. It is independent of change coverage.
4. **At publication**, the authorized external loader must ensure the published generation matches the verified rows, including during concurrency and retries. Only after successful publication may it include the returned `pnet_generation` object in the `pnet_dag` entry of its protected stage receipt alongside `status=PUBLISHED`, integer `rows`, and the matching `extraction_instant_utc`. The producer output carries `approved_stage_receipt=false`. Digests provide integrity, never authorization. Pair the stored exchange and pin with the same approved query, mapping and profile. Rebuild them when those inputs change.
5. **At admission**, FOCUS still queries the complete SQL projection, persists it, and verifies fresh readback. A declared marker must match the scope, cut, effective time zone, count, load clock and ordered row digest. A mismatch rejects the run before promotion. The full stage receipt is bound into the request and sealed evidence. Legacy stage receipts without this optional marker keep the existing full capture path. An operator opting into reuse must require the marker through the external loader.

A nightly full extract and a change check for each cut are proposed. The actual feed cadence and revision guarantees have yet to be confirmed. Use one pre-shift scheduling run. Observe changes during the shift without rewriting the accepted plan. A producer that takes a long time to obtain a complete upstream snapshot may start earlier if operationally approved. Include all shift-specific pulls and checks when measuring end-to-end latency.

## Finish-to-start at the exact minute

The [integration test](../../../tests/integration/test_line_precedence_decoder.py) exports one hard model 9 pair, admits it on two synthetic aircraft and checks both executable and forecast results. An equivalent full model 10 row is a control. Line 1301 has A on hold, so B remains blocked. On 1302, A runs from 23:15 to 00:15 local and B starts at 00:15, after the predecessor release. Moving B to 00:14 and rehashing the plan triggers the independent `V2 / PRECEDENCE_VIOLATION` check.

The GitLab `producer_imports` verification job now runs the example from the local checkout without a database or credentials. Both job scripts passed locally with Python 3.12, `pymssql` and `teradatasql` installed, and `pyodbc` absent. The job uses only the four synthetic rows. It installs no schedule and performs no stage writes.

## Local measurements

The [50-line template workload](results.json) contains 46,227 job pairs. The [separate export](../pnet_export/results.json) took 11.369 s. A second, independent full audit during preparation took 9.079 s. The median of 11 subsequent checks was 49.55 ms. They read and hashed the warm local files with a simulated source confirmation eight hours after the original extract. Peak process RSS through the entire second experiment was 33,628 KiB.

The [second volume test](volume.json) generated **294,941 synthetic rows** matching the [source schema's observed relationship and hardness counts](../../../schema/tables/01_source_web_app.yaml). The full export including generation and validation took 104.606 s. The independent preparation took 33.130 s. Five warm checks had a median of 229.51 ms. Peak RSS was 28,456 KiB. The generated identifiers have no production meaning. This exercise tests transport volume and does not assert that all these rules would apply to a 50-aircraft schedule.

The disposable SQL Server 2022 run passed all nine selected tests for source capture, pipeline input and graph diagnostics. In the new check, four rows exported from the independent demo fixture matched the `pymssql` query and a replay. A separately prepared generation with one changed lag and unchanged row count was rejected. The previous source head remained active. Run `bash tools/rehearse_sql.sh 1` only in an isolated environment with Docker available to include these tests in the full SQL rehearsal.

Run from `focus-app` with the prepared Python 3.12 environment.

```sh
.venv/bin/python -m evidence.30.pnet_reuse.compare
.venv/bin/python -m evidence.30.pnet_reuse.volume
.venv/bin/python -m pytest -q tests/unit/test_pnet_generation.py
```

These measurements exclude Teradata, change-feed reconciliation, external staging, approvals, SQL capture, graph construction, scheduling, verification and display. [Graph timing](../template_reuse/README.md) measures a different step. The [SQL handoff test](../../../tests/integration/test_source_run_sql.py) exercises fresh acquisition using a small, disposable synthetic replica.
