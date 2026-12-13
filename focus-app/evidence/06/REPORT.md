# Stage 06 · One input cut, saved and checked before use

December 13, 2026 · Local fixtures and disposable SQL Server 2022. Live acquisition remains `not_run`.

The [first run](acquire-1.json) saved the 46 planning inputs, recorded the six-aircraft inventory, and made the verified input snapshot current. [Repeating the key](acquire-2.json) reused the same run and snapshot at version 1. The [manifest](manifest.json) from a separate fresh replay has the same snapshot digest and contains per-step timings in milliseconds. Stored data and input receipts are read back before admission. The worker releases initial row collections after writing each dataset.

**Eight gaps prevent executable planning.** Team inference is unregistered until stage 07. Producer coverage is unknown for shift rosters, progress, rework classification, inspection holds, requirement census, alternatives and the scope receipt. [Gap records](gaps.json) preserve the reason and effect for each dataset. A current source snapshot is distinct from an accepted plan. The [projection manifest](projections.json) defers 35 tables until later stages can populate the required columns. The rollback tests supplied test providers for two real tables.

## Reproduction

Use a new fixture runtime directory for the two runs. The commands below assume the verified Python 3.12 dependencies. The SQL rehearsal requires a dedicated Docker host and uses an isolated installer account.

```sh
python -m ruff check .
python tools/check_imports.py
python -m pytest -q --tb=short
python -m pytest -q --tb=short tests/unit/test_acquisition.py tests/unit/test_freshness.py tests/unit/test_readiness.py tests/unit/test_snapshot_builder.py tests/unit/test_projections.py tests/unit/test_rate_file.py tests/unit/test_snapshot_store.py tests/unit/test_text_pool.py tests/unit/test_rate_table_store.py
bash tools/rehearse_sql.sh 1
python -m evidence.06.replay --out evidence/06
export FOCUS_RUNTIME_DIR=$(mktemp -d)
export FOCUS_ROLE=source
python -m focus.cli acquire --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T10:00:00Z --idempotency-key gate-06
python -m focus.cli acquire --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T10:00:00Z --idempotency-key gate-06
export FOCUS_ROLE=rates
python -m focus.cli rates build --rates fixtures/economics/airline_economic_proxy.csv --customers fixtures/economics/customer_operator_map.csv --aircraft tests/data/aircraft_with_unpriced.csv --out "$FOCUS_RUNTIME_DIR/econ" --scenario-key AIRLINE-PROXY-2026-11 --effective-from 2026-11-11T00:00:00Z --owner fixture-owner
python -m focus.cli rates load --rates fixtures/economics/airline_economic_proxy.csv --customers fixtures/economics/customer_operator_map.csv --scope 'SITE=DEMO;PROGRAM=787' --key AIRLINE-PROXY-2026-11 --decision D-31 --activate --expected-version 0
python -m focus.cli rates load --rates fixtures/economics/airline_economic_proxy.csv --customers fixtures/economics/customer_operator_map.csv --scope 'SITE=DEMO;PROGRAM=787' --key AIRLINE-PROXY-2026-11 --decision D-31 --activate --expected-version 0
python -m focus.cli rates verify --rate-table RTB-d2d1230e68b6975e8840335415602ed349011d5f5f59d0be991618490f061c99
```

The [offline](offline.txt) and [targeted tests](targeted.txt) are separate from the [SQL transcript extract](sql.txt). The final SQL rehearsal ran all 13 SQL files, 147 repository and migration cases and 27 source integration cases including paired fixture checks. It also verified the [single-aircraft storage regression](sql-storage.json) against the offline generator, with 56,021 matching rows across seven tables and zero trial rows after rollback. No hosted jobs, enterprise sources or production service accounts were used.

The [build](rates-build.json) intentionally returned 2 for incomplete pricing. The first [load](rates-load-1.json) stored the exact input bytes, the [repeat](rates-load-2.json) reused the revision and [verification](rates-verify.json) matched. On a seeded SQL installation both load attempts may return replayed. The rate file is effective November 11, after the October 26 sample cut. Pricing for that earlier cut is not inferred. A changed existing export directory requires Linux atomic exchange support. Failure leaves its previous files intact.

## Case evidence

| Case | Expected | Observed |
| --- | --- | --- |
| A05 | A mandatory timeout must preserve the previous head | A flow budget timeout stored FAILED, rejected the run and preserved the head. |
| A06 | Station evidence must belong to this run and active load | A foreign receipt failed. The wrong LOAD_ID rejected the cut. Missing cs_windows triggered SQL 51107. |
| A07 | Crash recovery must expose exactly one complete input snapshot | Interruptions after ten captures, after sealing and before verification recovered once. Changed receipts stopped resume. Partial projection inserts rolled back. |
| A48 | Every captured dataset must retain traceable evidence | The snapshot binds every dataset ID, status and content hash. SQL refused edits after sealing. |
| A73 | Missing customer and model rates must remain visible | 26 assumed terms built. QR and TK 787-10 remained unpriced and the build returned 2. |
| A201 | A concurrent producer must never split one batch | The saved progress row and receipt stayed on B1. Only the next run saw B2. |
| A202 | Missing, incomplete, certified empty and unverified empty must differ | All seven status tests passed, including event coverage boundaries and mismatched batch counts. |
| A204 | Invalid source timezone must stop capture | The invalid New York zone produced a rejected run with zero datasets and no head change. |
| A206 | An invalid economic value must remain identifiable | A comma in DailyRate generated a gap naming the dataset, column and ordinal. All six aircraft remained. |
| A207 | Refuse contradictory amounts, require exact operator match | Duplicate conflicting BA amount rejected. Trimmed operator matched and lower-case variant failed. |
| A211 | Reproduce immutable rate revision from supplied files | Stored and verified 94 rates, 63 operators and 12 customer mappings with byte checks. |
| A212 | Capture the two active views together | SQL captured 94 and 12 rows with a single revision ID. No active revision produced two empty results. |

[Rejected runs](rejections.json) preserve the first failure and dataset counts. Tests include [acquisition](../../tests/unit/test_acquisition.py), [concurrent SQL captures](../../tests/integration/test_source_run_sql.py), [atomic projections](../../tests/integration/test_snapshot_projection_sql.py) and [rate revisions](../../tests/integration/test_rate_table_sql.py).

[Memory and compression](COMPRESSION.md) covers the 50-aircraft in-memory census and the separate SQL storage experiment. The 240-second source allocation and 900-second end-to-end target remain unverified. This stage has no full-fleet solve, independent validation, publication or team scoring.
