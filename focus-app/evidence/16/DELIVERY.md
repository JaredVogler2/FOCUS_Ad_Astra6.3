# Delivery recovery and authority

The recorder uses the finalized plan's aircraft outcomes. It checks exact scope, the configured FORECAST purpose, the planning policy's semantic hash and the aircraft count against both the candidate and the accepted projection manifest. It converts each known or conditional finish to the site's local date. A row with an unknown finish remains present. A missing row in the caller's map fails the comparison before any observation is written.

The publication tests use the stage 04 repository protocol with synthetic validation receipts and test signatures. They exercise the mechanics of acceptance and finalization. They do not establish production signer, scheduler or live verification.

## Reproduce the fixture checks

Run from the application directory in its virtual environment.

```sh
python -m pytest -q tests/integration/test_delivery_commitments.py -k '[fixture] and not sql_procedure'
python -m pytest -q tests/integration/test_delivery_commitments.py -k 'crash or dedupe or conflict'
```

The first command exercises all eleven fixture cases. The second isolates the four crash, deduplication and version conflict cases.

| Interruption or hazard | Verified recovery |
| --- | --- |
| Crash after the first of two aircraft commits | A fresh recorder finds the first observation but no receipt. It records only the second aircraft, seals both decisions and returns the same receipt on another run with status REPLAY. Both state versions remain 1. |
| Crash after events but before receipt | The safety alert and immediate seven-day delay both remain visible. Recovery seals one BAD_NEWS observation at source version 1. The original date remains December 10, 2026. Each event keeps its own scope-bound identifier. |
| Another accepted plan commits during a write | The first attempt derives PENDING from version 1. The write loses the version race. The re-read sees one confirmation, derives CONFIRMED from version 2 and commits it. Three consecutive version conflicts raise error 51420 without a receipt. |
| Unknown finish before any date is committed | The observation carries risk and safety evidence at version zero. Reading this evidence on the next run prevents repeating an unchanged safety alert. The first actual projection establishes the date. |
| Aircraft leaves and returns with unknown finish | The exit changes membership once. Reentry restores the date and prior evidence and reports the missing forecast. |
| Finalization times tie | History versions order the publications. Earlier finalized forecasts can finish recovery until a later forecast has recorded evidence. A stale unreconciled plan then fails with DELIVERY_PLAN_SUPERSEDED. Completed plans can still replay. |
| Legacy evidence for a different purpose or an unfinalized plan | Low-level stage 04 rows remain stored. The delivery service does not expose them as current commitments or eligible replay receipts. |

## Reproduce the disposable SQL Server checks

Use the stage 04 disposable SQL Server 2022 rehearsal environment with the installed schema and smoke inputs. Its settings enforce the isolated fixture database. The bracket filter selects the SQL parameter of each case.

```sh
FOCUS_CONTRACT_SQL=1 python -m pytest -q --tb=short tests/integration/test_delivery_commitments.py -k '[sql]'
```

The SQL-only case calls the observation procedure twice before writing the receipt. It checks the two OUTPUT values, a single observation, the unchanged state version and the hashes and identities of the two derived event rows. It prints an `S16SQL` receipt with these results. The application reads the event copies embedded in the atomically persisted observations, so the signer does not need a broad event-log read grant.
