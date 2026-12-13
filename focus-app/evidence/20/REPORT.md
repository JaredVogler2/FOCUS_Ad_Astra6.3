# Stage 20 · One pre-shift run, two plans and a recoverable record

**Synthetic development evidence · December 13, 2026**

Two fresh SQL Server databases returned identical [50-aircraft schedules](fleet/README.md). The first verified the executable read model in **44.269 seconds** and the repeat in **67.410 seconds**. The paired forecasts were verified by **76.007** and **112.025 seconds** respectively. Those times start just before the request and include actual queries against a preloaded synthetic replica. Replaying the same key reused the plans in 1.976 and 1.911 seconds. Neither replay is a fresh solve.

**The full 15-minute goal remains open.** Each trial used 800 jobs and first-pass scheduling without improvement moves. An operating shift may need 325,000–375,000 jobs. Both runs exclude preparing upstream sources and observing a verified plan in an authorized display. The displayed dashboard preview remains separate. Peak Python RSS reached 184 MiB on the second SQL run, excluding SQL Server.

## What the plans contained

Both runs assigned all 800 jobs across 50 independent aircraft networks sharing 105 named workers. Each plan contained 1,416 assignment segments, 1,987 crew entries, 3,303 duties and 50 outcomes. The executable froze seven goals with 121 units. Forecast work was conditional. Each candidate passed 15 constraint groups. Artifact checks added a sixteenth group at FINAL, detached validation and readback. All reported **zero violations and zero required skips**.

The [independent cost comparison](fleet/audit.py) checks each decision digest against the earlier reference and reprices the 50 finishes. The grace period covers the two full local calendar days after planned CS744 unload. The charge is the daily rate times late minutes divided by 1,440. Forty prices used the exact customer and model. Ten used the documented average for that model. Line 1301 alone was 520 minutes late, for **$23,266.77**. These are projected synthetic costs. The trial has no prior commitments and does not exercise every possible disruption. [Stage 19](../19/REPORT.md) covers prior-plan recovery, substitution and dispatch denials.

Nine empty SQL feeds lacked upstream certification. The [run records](fleet/README.md) preserve those gaps, individual step times, search bounds, decision hashes, model verification and unknown display times. The first SQL record includes a spurious overhead from combining December server timestamps with an October simulated shift. The repeat detects the mismatch and withholds that calculation. Use the monotonic cumulative times above.

## Reproduce

Run from `focus-app` in the [Python environment](../../README.md). The CLI replay creates an isolated temporary fixture. Supply a new output directory if you want to retain a fresh copy of its receipts.

```sh
python -m evidence.20.replay --out "$(mktemp -d)"
python -m evidence.20.fleet.audit
python -m pytest -q tests/integration/test_pipeline_*.py tests/integration/test_workers.py tests/integration/test_terminal_leases.py
bash tools/rehearse_sql.sh 1 > /tmp/focus-projection.json
python -m evidence.04.rehearse --aircraft 1 --compact > /tmp/focus-offline.json
python -m evidence.04.compare_rehearsals /tmp/focus-offline.json /tmp/focus-projection.json
```

The SQL rehearsal requires Docker and uses a disposable SQL Server 2022. [Fleet instructions](fleet/README.md) reproduce the two separate databases. [Operational guidance](../../ops/schedules.md) explains the shift calendar, role order, retries and disabled CI templates.

The [18 CLI invocations](roles.json) used six aircraft and 19 jobs, including a deliberately early signer, separate processes for each role, status reads and evaluation. Both solves attempted 400 moves and accepted one each. The fixed fixture clock produced zero elapsed simulated minutes. Real elapsed time from before bootstrap through the first successful signer was 32.394 seconds and through retention 64.269 seconds. Do not use a fixed clock to infer throughput. The [published status](status.json) includes both objectives, readiness gaps, criticality, search splits, twelve completed steps and one completion event per step.

## Acceptance checks

| Case | Expected | Observed |
| --- | --- | --- |
| A71 | Serialize runs, reject premature signing and preserve retries. | An early signer exited 1 and waited for executable readback. Concurrent requests serialized by scope. Replaying the same key kept receipts. A new trigger could not replace the shift's finalized plan. |
| A79 | Protect the executable when the forecast fails. | The executable head and frozen goals survived a rejected forecast. The window ends at executable finalization. |
| A80 | Preserve repair safeguards in the pipeline. | Tests exercised missing incumbent, invalid repair and fallback to full solve. Prior-plan change accounting is covered in [stage 19](../19/fleet/README.md). |
| A81 | Use the cut and the committed head move for shift readiness. | A simulated cut at 05:40, acceptance at 05:57:58 and finalize at 05:58:12 returned 18.2 minutes even when projection verification ran at 06:01. Finalizing at 06:00 is on time. Later publication is flagged. |
| A82 | Ignore unfinished acceptance. | Accepted but unfinalized plans could not become current. Choosing the earlier covering plan for grading belongs to stage 21. |
| A98 | Restrict publication to the signing principal. | SQL denied app acceptance and finalization. Separate database users exercised the real synthetic role calls, including a separate read connection for the source. |
| A99 | Keep missing observation evidence explicit. | The [evaluation receipt](evaluate.json) lists eight unprobed feeds and five unknown required feeds. No grades were issued. The full observation matrix belongs to stage 21. |
| A141 | Reject a substituted cutoff and preserve the first pull. | A mismatched loader cutoff failed before publication. The end-to-end metric requires the first pull, verified projection and authorized display. A missing upstream start stays unknown. |
| A142 | Permit a same-cut forecast after executable failure. | A forced FINAL violation stopped executable staging with EXECUTABLE_INVALID. Independent forecast validation, signing and projection still succeeded. |
| A143 | Keep the signer separate from input and solve duties. | The signer used signed plan content to publish and freeze goals. Snapshot payload reads were denied. |
| A147 | Issue one warning in the final five minutes if still unpublished. | Repeated checks deduplicated the event, including a failed intake alongside an evaluation. A replacement plan for that same shift suppressed the stale warning. Delivery outside the outbox was not tested. |

[Flow](../../tests/integration/test_pipeline_flow.py), [alerts](../../tests/integration/test_pipeline_alert.py), [window](../../tests/integration/test_pipeline_status.py), [workers](../../tests/integration/test_workers.py), [recovery](../../tests/integration/test_terminal_leases.py) and [grant checks](../../tests/sql/test_pipeline_grants.py) exercise role boundaries, blocked dependencies, retries, timeouts, cancellation and recovery. [SQL receipts](sql-checks.txt) summarize the disposable checks. The [projection comparison](parity.json) covers seven tables and 56,021 rows, including [the SQL result](sql-1.json).

## Verification record

The focused local regression had **229 passing tests** and three skips requiring the disposable SQL environment. A late change to evaluation retries and the refreshed projection comparison were checked in a separate 51-test run including the history lab. The disposable rehearsal applied, verified and retried migration 8 with no drift. **188 SQL and parity checks passed**, including denied privileges and a forced third-attempt crash after the head moved. The next signer restored the step receipt without a fourth signing, a second head move, a solve or a snapshot read. Exactly one acceptance event survived replay. A crash before finalize remained unpublished.

The earlier broad run had 2,959 passes, 36 skips and two failures from stale route parameters and a mismatched projection reference. Both affected files passed again after correction. A long SQL test run crossed a change to the lease interface and reported one signer failure. Both signer paths passed in fresh processes on the revised tree. The focused results above are the basis for this checkpoint. The full workflow runs again on push.

To repeat the SQL subset above from an activated shell at the application root, run the following in a subshell. It uses a disposable database only. The parenthesized shell ensures cleanup at exit.

```bash
(
  set -euo pipefail
  source tools/disposable_sql.sh
  bash tools/verify_sql_server.sh
  bash tools/replay_migration.sh
  export FOCUS_ENV=ci FOCUS_MODE=fixture FOCUS_ROLE=source FOCUS_SQL_DRIVER=pymssql
  export FOCUS_SQL_HOST=127.0.0.1 FOCUS_SQL_PORT=16393 FOCUS_SQL_DATABASE=FOCUS_VERIFY
  export FOCUS_SQL_USER=sa FOCUS_SQL_PASSWORD="${FOCUS_VERIFY_PASSWORD:?}"
  export FOCUS_SQL_TRUST_SERVER_CERTIFICATE=true FOCUS_CONTRACT_SQL=1
  python tools/load_source_replica.py --scenario manufacturing_demo
  python -m pytest -q --tb=short tests/integration/test_pipeline_sql.py \
    tests/integration/test_pipeline_source.py::test_disposable_sql_source_retrieval_pipeline \
    tests/integration/test_pipeline_status.py::test_sql_source_run_status \
    tests/integration/test_pipeline_status.py::test_sr01_stored_flags_agree \
    tests/integration/test_workers.py::test_scoped_worker_selection_and_null_cancellation \
    tests/integration/test_pipeline_evaluate.py::test_collection_survives_head_advance_and_never_creates_a_grade tests/sql
  python -m focus.cli source-discover --read-only --mode fixture
  python -m focus.cli census --dry-run --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T10:00:00Z
  python -m evidence.04.rehearse --sql --aircraft 1 --compact --profile > /tmp/focus-projection.json
)
```

## Remaining work

* The [offline packing study](packing/README.md) restored a 7,500-job aircraft snapshot byte for byte from 6.77 MB, down from 114.24 MB before gzip. A second experiment streamed job, phase and dependency records for 50 distinct lines into 130.57 MB. Both encodings produced the same digest over 375,000 jobs, 750,400 phases and 1,295,851 links. The remaining input sections still need full-fleet measurement. Prove direct creation, bounded reads and independent validation across the complete fleet before adopting a new format.
* The [Fleet delivery preview](../../docs/execution/dashboard/README.md) uses the archived timings and matching reference pricing. The role dashboard still needs trusted publication, verified data access and observed timing. The fixture pipeline journal loads the scope's run history. It is unsuitable as the historical reporting store. Use scoped summaries and measure query latency and memory separately.
* Stage 21 must tie dated observations, reasons, blockers and reviewed relief to the correct frozen goals. Stage 22 computes grades. Gridiron remains a recorded placeholder until stage 25.
* **Live verification is blocked** on the database and staging owners for LG-02, publication and security owners for LG-05 and CI administrators for LG-13. The synthetic SQL tests impersonated isolated database users within a test harness. The protected CI templates are disabled and live execution refuses unavailable services. No company data, production login, protected runner, dispatch authorization or live signature was used.
