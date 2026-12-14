# Recovering a failed SQL snapshot write

**Both five-aircraft trials recovered the same source cut they started with.** After an injected failure, zero projection rows remained for the attempted snapshot. A second worker rebuilt all 280,140 rows, verified the stored data and promoted the source head once. With SQL Server accelerated database recovery (ADR) enabled, the sampled log file peaked at 328 MiB and the failed step returned in 0.774 s after injection. With ADR disabled those figures were 1,096 MiB and 16.536 s. Both trials took about 199 s through successful source recovery. Neither produced a schedule.

[ADR on](on.json) · [ADR off](off.json) · [Trial driver](compare.py) · [Archive checks](test_recovery.py)

## Failure and retry

Each fresh SQL Server 2022 instance used SIMPLE recovery and a separate synthetic scope. Seed 2601027 produced 21,376 open jobs, including 3,376 repairs, 46,465 phases and 93,970 dependency edges. The dated fixture had 297 rostered people and 90 virtual support records.

The restricted source worker completed the capture and wrote the readiness gaps. It then uploaded the snapshot and inserted all 35 projection tables in one transaction. The driver injected `SQL_UNAVAILABLE` immediately before commit, after checking transaction depth and state. The step returned to pending with no snapshot, no projection rows and no source head. This exercised application rollback. The SQL Server process stayed up.

The retry read the completed source, repeated admission and checked the rebuilt snapshot, projections and gaps against the original evidence. It committed the snapshot, verified the stored rows and promoted source version 1. A same-key replay left the steps and head unchanged. Pipeline ID, snapshot ID and both manifest hashes matched across workers within each trial. The two scopes had distinct identities and hashes.

| Elapsed seconds | ADR on | ADR off |
| --- | ---: | ---: |
| Start through failed step | 94.158 | 107.693 |
| Of which injection through failed step return | 0.774 | 16.536 |
| Failed step return through recovered step return | 105.185 | 90.793 |
| Of which snapshot storage | 62.597 | 45.494 |
| Of which stored verification, separate from storage | 12.421 | 13.294 |
| **Start through recovered step return** | **199.343** | **198.486** |

The common clock starts after replica setup. Subtract the first worker's `cumulative_ms` from the second's for the recovery interval, which includes process handoff. The injection interval includes error handling and step bookkeeping. Replay and the additional timed reads below occurred after the recovered step returned.

## Storage and transfer counters

| Peak or counter | ADR on | ADR off |
| --- | ---: | ---: |
| Allocated data files, MiB | 776 | 776 |
| Allocated transaction log, MiB | 328 | 1,096 |
| Used log space, MiB | 280.25 | 1,092.73 |
| Allocated tempdb files, MiB | 368 | 368 |
| Combined allocated files, MiB | 1,472 | 2,240 |
| Source worker peak RSS, MiB | 780 | 781 |
| Compressed snapshot bytes per attempt, 24 blocks | 24,453,904 | 24,453,850 |
| First worker rows / batches | 398,272 / 89 | 398,272 / 89 |
| Retry rows / batches | 280,140 / 65 | 280,140 / 65 |
| First worker JSON bytes | 178,120,191 | 178,120,191 |
| Retry JSON bytes | 157,097,669 | 157,097,669 |

The monitor sampled file sizes at startup, roughly every four seconds and after each process, including the extra reads. It issued checkpoints during sampling. Combined allocation sums data, log and tempdb at the same observation. Used log space is already inside the allocated log. Sampling can miss short peaks. These measurements exclude other host files and cannot size the [full 50-aircraft run](../board_next/README.md#full-cs722-deadline).

The 118,132-row difference is the single [readiness gap write](../../../focus/data/source_store.py). Its 24 batches used 21,022,522 JSON bytes and took 6.550 s with ADR on and 4.784 s with ADR off. The [bulk writer](../../../focus/data/sql.py) checks each row's 68-character source run ID and binds it once per batch. Repeating that ID inside each row would add 71 ASCII bytes including quotes and a comma, or 8,387,372 bytes overall. This is a calculated 28.5% reduction from 29,409,894 bytes with the same batch boundaries. It excludes parameter overhead and transport framing. Both trials used the shorter format. Recovery avoided a second gap write because the original source was complete.

## Checked reads after recovery

For each table the [reader](../../../focus/data/projections.py) used the original binary sort (A), direct ordering on the clustered key (B), B again, then A. Every read checked the count and full typed digest. B additionally checked scope, fixed-prefix IDs and strictly increasing byte order. No read needed the binary fallback. Each column below sums the same position across jobs, phases and edges in seconds.

| Trial | A first | B first | B second | A second |
| --- | ---: | ---: | ---: | ---: |
| ADR on | 8.815 | 8.758 | 8.837 | 9.066 |
| ADR off | 6.706 | 7.069 | 7.530 | 8.115 |

Results were mixed. In both trials the two indexed reads averaged less time for edges and more for jobs and phases. The summed averages differed by less than 2%. Each ADR setting ran once, on first and off second. A [smaller Python garbage collection study](../collection_next/README.md) ran concurrently on the shared machine. Cache state, checkpoints and competing work limit attribution. These runs establish recovery for this fixture. Production recovery settings and the full-volume deadline remain open.

## Reproduce

Both receipts record a modified checkout based on `7d1b4d7`, the same Python source fingerprint and individual SHA-256 values for the driver and three storage modules. The host ran Linux on a Xeon Platinum 8573C with 4 vCPUs and 16 GiB, Python 3.12.14, pymssql 2.4.7 and SQL Server 2022 Developer 16.0.4335.5.

From `focus-app/`, activate the project environment with the matching [protocol 3 native wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction) and its `checked_ascii_group` export. Use the [disposable SQL prerequisites](../../../docs/execution/SYNTHETIC_DEVELOPMENT.md#what-works-today) with local Docker and free loopback port 16393. The verifier recreates the private test database. Each subshell starts and removes its own instance.

```bash
set -euo pipefail
export FOCUS_CONTRACT_SQL=1
for mode in on off; do
  (
    source tools/disposable_sql.sh
    bash tools/verify_sql_server.sh
    python -B -m evidence.30.recovery_next.compare --adr "$mode" --aircraft 5 > "/tmp/$mode.json"
    if [[ "$mode" == off ]]; then
      python -m pytest -q tests/sql/test_repository_contract.py tests/sql/test_binary_snapshot.py
    fi
  )
done
```

All 30 disposable repository and binary snapshot tests passed before the second instance stopped. Separately, `python -m pytest -q evidence/30/recovery_next/test_recovery.py` passed all three offline checks on the archived receipts. Fresh runs have new scope IDs, hashes and timings.
