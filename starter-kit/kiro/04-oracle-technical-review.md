# Kiro IDE | Read-only Oracle technical review for FOCUS

Use this prompt in the approved internal FOCUS workspace before the [historical shift replay](02-replay.md). The report belongs in company storage.

## Prompt

Perform a read-only technical assessment of the Oracle source tables required for FOCUS. Identify existing indexes, partitioning, accessible execution plans, row counts, refresh frequencies, change timestamps, unique keys, deletion handling, historical availability and data freshness.

Determine the fastest reliable extraction strategy for each dataset without modifying the source database.

Evaluate incremental loading, query optimization, server-side filtering, Python fetch batch sizes, approved parallel extraction and local SQL Server staging.

Classify each source as requiring full refresh, supporting verified incremental refresh, or suitable for between-shift caching.

Design a benchmark measuring connection time, query queue time where observable, time to first row, total extraction time, records per second, throughput, memory consumption and destination ingestion time.

Preserve complete scheduling constraint coverage and point-in-time consistency. Do not modify Oracle objects or production data.

## Review instructions

- Start with the [FOCUS source contracts](../../docs/reference/09_DATA_SOURCES.md), [pipeline design](../../focus-app/docs/execution/GITLAB_DATA_PIPELINE.md) and [source pull review](../performance-10x/03-source-pull.md). Verify actual mappings internally. Treat Oracle as a candidate upstream source and identify any gaps.
- Use only approved read-only access, available metadata, existing execution plans and bounded aggregate checks. Label estimated counts with their statistics date. Do not run `EXPLAIN PLAN` into a plan table, create objects, change privileges, run load tests or write to SQL Server during this review. If access is unavailable, list the missing evidence and proposed checks.
- For every table, view or materialized view, distinguish upstream refresh lag from query latency. Compare business event time, first recorded time and last successful load. Document time zones, actual refresh behavior and whether prior states are retained. Flag any Oracle empty-string and null semantics that affect keys or evidence.
- Determine whether related reads can share one consistent source version. Oracle's default read consistency is per statement. Evaluate a single read-only transaction for serial reads or a common System Change Number (SCN) for supported, authorized Flashback queries across sessions. Verify that upstream batches are complete at that point. Describe how to reject mixed versions and restart after expired undo.
- Require evidence for corrections, reopenings and removals before recommending incremental extraction. A timestamp or `ORA_ROWSCN` alone cannot prove completeness. Reconcile against an independent census, including completed predecessor anchors and future released work. State the fallback when history or freshness cannot be verified.
- Keep credentials, raw rows, identifiers, internal object names, query text and production results out of public artifacts and model prompts. Use approved aggregate evidence for the review.

## Return an internal decision table and benchmark plan

| Feed | Key and grain | Refresh lag and history | Consistency and removal evidence | Recommended strategy | Fallback | Confidence |
| --- | --- | --- | --- | --- | --- | --- |
| One row per FOCUS feed | | | | | | |

For each recommendation, distinguish measured facts, estimates and unknowns. Specify what can be prepared between shifts and what must be rechecked at cutoff. Flag any feed unable to support a defensible scheduling decision.

For a future authorized benchmark, compare a full read with the proposed method on equivalent cuts and network conditions. Vary one factor at a time, including projected columns, bind predicates, `python-oracledb` arraysize and prefetch settings, and bounded concurrency. Separate query and fetch time from conversion, transfer, SQL Server staging and verification. Include cold starts, changed shifts and a failed refresh. Require identical reconciled inputs before ranking results by elapsed time from first pull to verified availability. Report unobserved queue time as unknown.

Finish with the three highest-priority changes available under existing permissions and a separate list of issues requiring a source owner or DBA.
