# GitLab data pipelines using Python and JSON

Use the [GovCloud handoff](../../../starter-kit/kiro/05-govcloud-handoff.md) for the field worksheet, Oracle and Teradata review, private replay gates and proposed owners.

> Stage 00 review. For implementation and current evidence see [progress](PROGRESS.md) and [application setup](../../README.md).

**Preferred path for the workplace trial.** Run Python on an approved internal GitLab runner. Use `teradatasql` where the company loader reads Teradata. Use `pymssql` for SQL Server, sending bounded JSON batches to typed `OPENJSON` statements. This path needs no ODBC installation. JSON carries the records. The Python packages provide the database connections. The target SQL Server must support `OPENJSON` with database compatibility level 130 or higher.

The owner expressed a preference for GitLab and Python packages on December 12. We interpreted “mymssql” as `pymssql`, the SQL Server package already supported by [stage 04](../../../prompts/04_SQL_SERVER_PERSISTENCE.md#L69). This is a proposed deployment profile. The repository runs synthetic verification. The workplace loader, credentials and schedule remain outside this test.

## Released jobs at each pre-shift cut

The owner reports that jobs usually first appear roughly one month before their own station loads. That lead varies. Use the complete [released master inventory](../../queries/source_inputs/master_task_list.sql) for the cut, with its completed anchors on open lines. Derive the fleet from work in progress. Preserve earlier unfinished work and future station rows even if actual lead time differs from 30 days. The [synthetic release experiment](../../evidence/30/staggered/README.md) uses a configurable lead for generation only.

Keep actual source arrival, the resolved load of the aircraft’s station, and job availability separate. In particular, a refreshed LOAD_TIMESTAMP documents a pull. It cannot replace CS_OP_LOAD or establish the first release of an order. Use the producer history for first observation. Resolve every dependency against this cut on the same aircraft. A PNET row is a model rule and cannot add a job. Include rework and linked facts when written. Retain the accepted shift baseline when later work appears.

During the shift, process additions, corrections, deletions and reopenings as observations. Reconcile the next full cut, including the active station calendar generation, against the producer’s coverage. Record any gap. Confirm whether the live load field is a working date or an exact time before production use. The current date-only test applies site-local midnight.

### Reconstruct an order list from changes

The [offline Python producer](../../evidence/30/delta_next/README.md#producer-contract) verifies one sorted master-order change file against a protected, independent confirmation of the complete next list. In a synthetic CS722 trial, 9,225 inserts, 500 corrections and three removals used 94.66% fewer exchange bytes. Verification and writing took 8.358 s before independent readback. This proves a smaller file on one feed. The current schedule still reads the complete staged input.

For GitLab, retain the base version and raw changes in controlled producer storage. Require a consistent source revision, complete change history including removals, a separate authenticated confirmation and the actual source timestamps. Include changes to work-in-progress membership and review dependent feeds together. Never infer completeness from the number of changes, a maximum timestamp or a hash calculated by the consumer alone. If these guarantees fail, stop reuse and obtain a fresh full cut. Keep prior accepted artifacts immutable. Synthetic tests run on code changes, without access to company data.

## Model-level job dependencies

The upstream producer can [export and audit a full PNET query](../../evidence/30/pnet_export/README.md) with Python and `teradatasql` or ingest JSON Lines. Map approved source columns explicitly. The simplified input takes model strings `8`, `9` and `10` and expands the model to both endpoints. The full projection keeps separate endpoint effectivity. For example, a hard `FINISH <= START` pair with zero lag permits B to start exactly when A finishes. A signed offset applies to that boundary. Supply lag and enforcement from the source or from an explicit, reviewed profile when the fields are absent. Never infer that every row is mandatory.

Use a nightly full extraction plus [change coverage at each pre-shift cut](../../evidence/30/pnet_reuse/README.md) if the feed supports a trustworthy revision. Otherwise extract the full current set at the cut. The former refresh cadence is unknown. A weekly-only pull can exceed the 36-hour freshness allowance. Preserve new and removed rows, empty or mismatched models, unknown terms, and duplicates in the complete projection. Do not send raw production exchanges to GitHub or public CI artifacts.

The company loader owns atomic publication to SQL Server and stage-receipt integrity. The FOCUS source worker uses `pymssql` for its [read-only query](../../queries/source_inputs/pnet_dag.sql) at each cut. If declared, the new generation check rejects even a one-lag mismatch in the same-size table. Each run still records a fresh dataset and evidence references. [Direct rules](../../evidence/30/template_reuse/README.md) may be compiled once per effective model within a run. Each line gets its own endpoints, rework and options. Hard cycles are identified and quarantined during graph admission. The scheduler needs no separately serialized NetworkX graph.

Store local exchanges and source confirmations in protected, immutable producer storage. The JSON tools supply no stage writer or authorization. The [sample steps](../../evidence/30/pnet_reuse/README.md#example-using-the-four-synthetic-pairs) can run on an isolated GitLab runner with no ODBC installation. Only the local and disposable SQL paths have been tested.

## What is proven

A [local test](../../evidence/00/performance/python-only.jsonl) ran a separate Python 3.12 job process with `pymssql` 2.3.13 (FreeTDS 1.4.27) and `teradatasql` 20.0.0.76. `pyodbc` was absent. A non-admin SQL login with only SELECT and INSERT on one synthetic table sent 5,000 rows, checked all values including nulls, decimals, Unicode and apostrophes and rolled back. The table returned to zero rows. The larger [JSON throughput experiment](END_TO_END_PERFORMANCE.md#new-sql-measurements) separately committed and checked up to 1,258,325 synthetic rows.

The package import did not connect to Teradata. The local test used SQL authentication and required encrypted transport. It did not certify enterprise identity, certificate validation, DNS, firewall rules, private package access or GitLab scheduling. The earlier ODBC sample is retained as comparison evidence only. [Reproduction](../../evidence/00/performance/README.md#python-only-test-on-a-separate-disposable-instance)

## Keep each job's responsibility clear

| Work | Where the connection belongs | What crosses to the next step |
| --- | --- | --- |
| Company loader | Internal producer job. Read approved Teradata sources using `teradatasql`. Keep the existing Oracle extract with its authorized producer if required. Write SQL Server landing data using `pymssql` under the appropriate producer identity. | One atomically published generation, its extraction instant and certified receipt. Never hand off a partially loaded batch. |
| Intraday observation | Collect changed records and preserve the source history with a producer position and coverage receipt. Keep the evaluator separate. | Provisional progress and changes, with their as-of times. No scheduling command, plan promotion or grade from a poll. |
| Pre-shift production run | Once before each shift, verify the full current census and consistent cut. The FOCUS source role reads SQL Server landing tables and writes its own captured evidence. Separate application, stager and signer jobs validate and publish. | Frozen executable goals ready at shift start. Forecast follows in the same cycle. Current dispatch checks still apply. |
| Closed shifts and comparisons | The evaluator reconciles all eight feeds after the credit window. Recalculate affected results under the canonical rules as corrections arrive. | Current team-shift revisions, period totals, job outcomes, causes and coverage. The web reads scoped results. |

[The existing GitLab stages](../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#L218) use protected refs, environments and separate identities. The company loader remains outside FOCUS by default ([BR-09](OWNER_REVIEW.md)). If the company already publishes SQL Server tables, start at that handoff. The scheduler does not need Teradata credentials. Only the signer needs signing keys. Avoid transporting source extracts between GitLab jobs as artifacts, logs or caches. Use an approved internal receipt handoff and pass a run reference. A job-local path alone cannot connect different runners.

## Prove the route before relying on it

1. **Runner and packages.** Use an internal protected runner with the actual DNS, route, SQL port, firewall approval, private CA trust and supported service identity for each target. Restrict secrets to the job environment and protected ref. Prebuild and scan a pinned Linux or Windows image for the runner architecture using approved wheels. Binary libraries ship with these packages. Test the final image, including the Teradata driver connection, under the actual service identity. Record package and image versions. No installs during the shift run.
2. **Source first.** Test an approved non-production query and record only counts, elapsed time and a safe run identifier. Confirm the producer can deliver consistent extraction times, full business keys, replacements, removals and replayable event revisions. Where no change history exists, document the limit on explaining transient conditions. A new loader owner, feed or grant requires the existing source review.
3. **SQL Server next.** Confirm a permitted TLS connection with server identity verification. Prove an untrusted chain and a wrong hostname both fail using controlled test endpoints. Verify the selected FreeTDS build, trust configuration and authentication mode, including compatibility with workplace SSO restrictions. Encryption alone does not establish server identity. If the approved identity or TLS policy cannot work on the runner, keep loading inside the approved company service and use its authorized handoff. Do not disable verification or distribute a personal password.
4. **Exercise a narrow write.** On a DBA-provided non-production test table or approved stored procedure, verify one bound JSON row and rollback. Then test a representative batch and committed replay. A successful login or a write to a temporary table does not prove permission on the intended destination. Verify that unrelated tables, updates and deletes are denied. Never give a live pipeline installer or administrator rights.
5. **Measure the actual cycle.** Record queue and image start, extraction, batch encode, transfer, SQL execution, commit, readback, approval delay and time to the first verified display. Retain [the 15-minute tests and the shift deadline](OPTIMIZER_TIMING_REVIEW.md). Deduplicate repeated GitLab triggers by scope and target shift. Keep one active production cycle per scope. Keep intraday evidence separate and give planning priority if they contend. Verify schedules over daylight saving changes.

### Safe first GitLab check

This example checks only the two imports. It has no network calls, deployment steps, credentials or scheduling trigger. It assumes a protected, tagged runner configured with the prebuilt environment. Replace the example tag with the approved runner tag. CI Lint and execution in the target GitLab instance are still needed. The block is a review example to use after release.

```yaml
verify_python_drivers:
  tags: [internal-python]
  rules:
    - if: '$CI_COMMIT_REF_PROTECTED == "true" && $CI_PIPELINE_SOURCE == "web"'
      when: manual
  script:
    - python3 -I -c "import pymssql, teradatasql, importlib.util as u; assert u.find_spec('pyodbc') is None; print(pymssql.__version__, teradatasql.__version__)"
```

[Stage 01](../../../prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md#L66) currently puts `pyodbc` in the base dependencies and `pymssql` in an extra. [Stage 03](../../../prompts/03_RUNTIME_HOST_AND_SECURITY.md#L91) defaults to `pyodbc`. Set `FOCUS_SQL_DRIVER=pymssql` explicitly in the proposed profile. That selects the runtime adapter only. To omit `pyodbc` entirely from application installs, reconcile the base and optional dependency lists, locks and import tests in stages 01, 03 and 04 before the build. The loader image can be independent. The repository's disposable verification job separately uses `sqlcmd`. Keep its dependencies out of the production transfer image.

### What to preserve in each JSON batch

- Stream bounded result sets, map dates, time zones, exact decimals, Unicode, nulls, binary values and identifiers explicitly. Reject malformed data, overlong strings, non-finite numbers and unsupported schema changes before publication. Use exact decimal text with typed conversion and range checks. Keep raw evidence distinct from transport encoding.
- Start with 5,000 rows as an experiment and cap bytes too. Bind the complete payload as a parameter. Use an allowlisted target and explicit SQL types and paths. Check key counts, duplicates, converted values and digests after readback. Fail the batch on truncation, rejected rows or count mismatch. Keep run, feed, batch, input digest and receipt together so a timeout after commit can be reconciled without duplicating work.
- For replacement data, fill a shadow generation and verify it before switching the receipt. For append-only feeds, preserve revisions and corrections. Use the [producer contract](../../../docs/reference/09_DATA_SOURCES.md#L689) and [intraday evidence tests](PERFORMANCE_GRADING.md#capture-the-changes-that-explain-a-miss). For the separate snapshot projection write, retain its single transaction and independent readback. Avoid one commit per row.
