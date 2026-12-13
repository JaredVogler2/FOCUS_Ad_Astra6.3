# Local PNET producer and verification

This optional Python tool converts one complete set of model-level dependency pairs into the existing ten-column `pnet_dag` JSON contract. It runs upstream of FOCUS. The scheduler continues to instantiate dependencies for matching jobs on each aircraft separately. A dependency between two jobs on one aircraft never connects that aircraft to another line.

**The local receipt confers no stage approval.** The tool makes no SQL writes, updates no head, triggers no shift and makes no claim of coverage beyond its input. Production handoff, source confirmation, stage approval, freshness, graph admission and validation remain separate. See [the existing pipeline guidance](../../../docs/execution/GITLAB_DATA_PIPELINE.md).

## Try the four-row synthetic sample

From `focus-app` in the prepared Python environment, write to a fresh directory. The last command binds the manifest to the known sample digest.

```sh
out="$(mktemp -d)/local"
.venv/bin/python -m tools.pnet_export export \
  --input-jsonl evidence/30/pnet_export/pairs.jsonl \
  --output "$out" --source-timezone America/New_York \
  --captured-at-utc 2026-10-26T09:40:00Z --expected-rows 4
.venv/bin/python -m tools.pnet_export verify "$out" \
  --manifest-sha e351ecd78056c520e00196de5ac7a78e27865536e5c468db80f284ecca04bc88
```

The sample includes two identical model 9 dependencies with different enforcement flags. Both ordinals survive transport. On admission the existing graph policy reconciles duplicate hardness evidence.

## Supply one consistent input schema

**Simplified pairs** use these exact uppercase columns. Values are case-sensitive. Text remains untrimmed, with no identifier truncation or substitution.

| Column | Input rule |
| --- | --- |
| `PREDECESSOR_SOI`, `SUCCESSOR_SOI` | Two nonblank job identifiers, each up to 30 characters. |
| `MINOR_MODEL` | Text `"8"`, `"9"` or `"10"`. Copied to both endpoint model fields. |
| `RELATIONSHIP_TYPE` | Literal `FINISH <= START`, `START <= START`, `FINISH <= FINISH`, `START <= FINISH`, `CONCURRENT` or `NON-CONCURRENT`. Abbreviations and aliases fail the simplified input check. |
| `IS_HARD` | Literal `Y` or `N`, or omit the column under a declared profile. |
| `OFFSET_MINUTES` | Signed 32-bit integer minutes, including negative lag. Omit only under a declared profile. |
| `LOAD_TIMESTAMP` | Actual producer load time, with millisecond precision or coarser. Naive times use the supplied IANA source timezone. The exporter never advances an unchanged timestamp. |
| `ORIGINAL_PRED_JOBNUMBER`, `ORIGINAL_SUC_JOBNUMBER` | Optional source text of up to 50 characters per side. Missing values are null. |

For a source that lacks an enforcement or lag column, `--profile PATH` accepts a named JSON declaration such as the synthetic example below. The reference should identify a reviewed upstream rule. The declaration may supply one or both absent fields. A declared field overlapping an input column, even a null value, fails. No hardness or lag is inferred.

```json
{"version":"pairs-profile-v1","reference":"DEMO/IE-042","is_hard":"Y","offset_minutes":0}
```

**Existing ten-column PNET** uses the exact [registry projection](../../../queries/source_inputs/pnet_dag.sql) instead of the simplified fields. Profiles are prohibited. Registry types, widths and nullability apply. Raw relationship strings, unrecognized flags, wildcard or differing endpoint models, null lag, exact identifiers and duplicates remain available to current graph diagnostics. Only the approved graph rules determine semantics.

Input JSON Lines must contain one UTF-8 object per line, at most 16 KiB per record. The strict decoder rejects duplicate keys and floating-point values. Supply `--captured-at-utc` from the actual producer cut, independently of the row clocks. The manifest includes the maximum converted load time and daylight-saving resolution counts. A zero-row extract fails as uncertified. Supply `--expected-rows` from the source control total for that same cut when available. Without it, reading through the end of the result proves no independent count or model completeness.

## Optional operator-managed Teradata read

A protected internal GitLab producer may substitute `--query /approved/path/to/query.sql` for `--input-jsonl`. The prepared producer image needs the existing `teradatasql` extra. There is no runtime install or ODBC dependency. Supply `PNET_TD_HOST`, `PNET_TD_USER` and `PNET_TD_PASSWORD` through protected job settings, and optionally `PNET_TD_SSLCA` for the CA file. The adapter requests `VERIFY-FULL`. Use an approved SELECT-only service identity with access restricted to the intended sources. Keep credentials, raw files and operator SQL out of logs, caches, GitLab artifacts and this repository.

Review the complete query externally. Return a single consistent full result with explicit projected names using the column rules above. The adapter executes the reviewed query once and calls `fetchmany` until exhaustion. The local SQL checks reject obvious writes, multiple statements and common row limits. Only the database can enforce the account's permissions. Query correctness, approved objects, actual endpoint TLS, identity, network access, row counts and coverage still require workplace validation. The tests used a fake driver and made no network connections.

The Python interface is `export_rows(rows, output, **options)`, `export_cursor(cursor, output, **options)` for a caller-owned executed cursor, and `export_query(query, output, **options)` for a managed read. Required options are `source_timezone` and `captured_at_utc`. Optional controls include `profile=Profile(...)`, `expected_rows` and `batch_size` (1–5,000, default 4,096). The output parent must already exist. Use protected local storage with space for the sorted spill files, exchange and audit. The external merge reads at most 32 sorted runs at once. A complete local replay precedes directory publication. A failed read leaves the prior exchange intact.

## Verify the exchange

* `pnet_dag.json` contains the standard projection, fixture-compatible receipt and ordered canonical rows. The manifest `content_sha` is the reader's `RowHasher` SHA-256 over canonical rows with one LF each. Ordering follows the registry across all ten columns, with nulls first, UTF-16LE byte ordering for text and numeric signed lag. Canonical raw-input bytes break exact ties.
* `audit.jsonl` retains the raw fields and per-row raw and canonical hashes at each zero-based output ordinal. The raw digest covers canonical JSON Lines of the input values in output order. It is insensitive to input order or JSON whitespace. Driver datetime values are represented as ISO text.
* `manifest.json` identifies `PNET_PRODUCER_LOCAL_V1` with `approved_stage_receipt=false` and carries counts, source clocks, profile, query digest when applicable, raw and canonical hashes and both file hashes. The `other` count covers wildcard, differing or unrecognized model pairs on the ten-column path.

`validate_export(output, manifest_sha=...)` replays the raw audit, checks ordering and recomputes the complete exchange digests. Preserve the manifest SHA through a separate trusted handoff. Local consistency alone cannot authenticate a replaced bundle.

## Measured synthetic replay

[The recorded run](results.json) exported 46,227 dependencies from the three synthetic model templates used by the 50-line workload. Export, sorting, auditing and local replay took 11.37 seconds wall time. Peak process RSS through export was 33,576 KiB. A subsequent application fixture read returned every row with matching `content_sha` and no reader errors. The timing excludes initial template generation and the separate fixture read. This experiment did not retrieve production data, schedule an aircraft, run GitLab, test a live database or measure the full shift cycle.

```sh
.venv/bin/python -m evidence.30.pnet_export.replay > /tmp/pnet-results.json
.venv/bin/python -m pytest -q tests/unit/test_pnet_export.py tests/unit/test_template.py \
  tests/unit/test_source_sql.py tests/unit/test_policy_registry.py::test_every_key_has_one_consumer_module_that_reads_it
```

The targeted suite passed 98 tests.
