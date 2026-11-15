# Prompt 05 — Source contracts, discovery and the complete WIP census

> Stage 05 of 31 · Needs: 04 (SQL persistence, allowlist, repositories, fixture store) · Produces:
> `focus/data/datasets.py` (dataset registry, SQL and fixture readers, `CaptureResult`), `focus/data/discovery.py`,
> `focus/data/scope.py` (census, status classes, scope receipt, reconciliation), `focus/data/sourcetime.py`, extensions to
> `focus/data/sql.py` (read-only guard, batched fetch, SNAPSHOT-isolation landing transaction) and
> `focus/data/repositories.py` (`DiscoveryRepository`), `tools/write_source_queries.py`, `tools/load_source_replica.py`,
> `queries/source_inputs/*.sql`, `queries/landing/*.sql`, CLI `source-discover --read-only` and `census --dry-run`, tests ·
> Requirement IDs: C46, C59, C60, C70 · Acceptance cases: A03, A04, A78, A203, A205, A208, A210

## 1. Why this stage matters

Everything FOCUS decides starts from what it reads. The fleet FOCUS plans is **whichever aircraft lines have any
non-complete job at the data cut** — not a list, not a customer set, not a count (D-32). The first build began with a
fixed top-50 cap and a hand-kept line list, so aircraft silently vanished from the plan; its WIP filter compared
`SHOP_ORDER_STATUS <> 'COMPLETE'` in SQL (which ignores trailing spaces and, under the server collation, case) while
Python compared bytes, so lines appeared in one layer and not the other; it read some tables with `SELECT *` and broke
when a column was added; it kept the first row of a duplicated job key and planned from values nobody had verified; and
it kept two hand-copied versions of the source contracts that drifted apart.

This stage builds the foundation that makes those failures impossible: one dataset registry generated from the schema
authority, explicit allowlisted read-only projections, schema discovery that names every drift, lossless identity, an
exact time policy, and a complete census that always reconciles. No source run is written here (stage 06 does that); this
stage produces the readers, the contracts and the census that stage 06 composes into an atomic run.

## 2. Read first (exact files and sections in this repository)

- `docs/reference/09_DATA_SOURCES.md` — §1, §2 (all), §3 (dataset index), §4 (every dataset), §5.2–§5.3, §8, §10 (DC-01,
  DC-02, DC-03, DC-14, DC-17, DC-18, DC-19), §11. This is the normative text; implement it exactly.
- `docs/sql/01_source_web_app.md` (the 28 verified `WEB_APP` contracts) and `schema/tables/01_source_web_app.yaml`.
- `docs/sql/02_landing_supplemental_feeds.md` and `schema/tables/02_landing_supplemental_feeds.yaml` (15 planning landing
  feeds, 8 observation feeds, `focus_stage.ProducerReceipt`).
- `docs/sql/04_focus_source_runs.md` — `focus.DiscoveryRun`, `focus.DiscoveryFinding` (written here).
- `docs/sql/00_SCHEMA_GUIDE.md` §2 (placement, allowlist), §4 (id prefixes).
- `docs/reference/03_POLICY_REGISTRY.md` — `scope.*`, `admission.*`, `shift.timezone`, `shift.nonexistent_local_time`,
  `shift.ambiguous_local_time`, `support.virtual_teams`.
- `docs/reference/04_DECISIONS_AND_LESSONS.md` — D-07 (exact identity), D-32 (all WIP), OD-13 (status semantics), the
  owner decision of 2026-10-31 (database UTC, application local).
- `docs/reference/14_SYNTHETIC_FIXTURES.md` — the `manufacturing_demo` scenario (file layout, receipts, expected census).
- `docs/reference/13_ACCEPTANCE_CATALOG.md` — C46, C59, C60, C70; A03, A04, A78.

## 3. Inputs you can rely on (from earlier stages)

- Stage 02: `JobKey`, `PersonKey`, `transport_id(prefix, canonical_key)` (`PREFIX-<sha256>`), canonical JSON + SHA-256,
  exact `Decimal`/`Fraction` money helpers, UTC minute helpers.
- Stage 01: the policy registry loader (`focus.policy.load_policy(path) -> Policy`) with authority labels; settings
  loader (`FOCUS_SITE`, `FOCUS_PROGRAM`, `FOCUS_SOURCE_TIMEZONE_MAP_JSON`, `FOCUS_SQL_READ_TIMEOUT_SECONDS`,
  `FOCUS_SQL_PLACEMENT`).
- Stage 04: `SqlConnectionFactory`, allowlisted object resolution (`resolve_object(name)`), `schema/object_allowlist.json`,
  the repository protocol pattern and the fixture store, a disposable SQL Server 2022 with the full schema installed by
  `tools/verify_sql_server.sh`.

## 4. Deliverables (modules, functions, tables, CLI commands — exact names)

| Module / file | Contents |
| --- | --- |
| `focus/data/datasets.py` | `DatasetSpec` (frozen dataclass: `name`, `layer` ∈ {`SOURCE`, `LANDING`, `DERIVED`, `FEED`}, `source_object`, `projection: tuple[str, ...]`, `not_projected: tuple[str, ...]`, `key_columns`, `required: bool`, `capabilities: frozenset[str]`, `cutoff_column`, `row_clock_column`, `freshness_key`, `feed_kind` ∈ {`SNAPSHOT`, `EVENT`, None}, `source_filter_sql`, `order_by`, `revision_key` (EVENT feeds)); `REGISTRY: Mapping[str, DatasetSpec]` (44 planning datasets + 8 feeds, §3 of the reference); `planning_datasets()`, `observation_feeds()`, `required_datasets()`; `reference_query(spec) -> str`; `CaptureResult` (frozen: `dataset`, `status` ∈ {`ROWS`, `CERTIFIED_EMPTY`, `EMPTY_UNCERTIFIED`, `FAILED`, `NOT_PROBED`}, `rows: tuple[dict, ...]`, `columns`, `observed_schema`, `query_sha`, `schema_sha`, `content_sha`, `captured_at_utc`, `receipt: dict`, `error_code`, `error_detail`, `conversions`); `SqlDatasetReader.capture(spec, conn, cutoff_utc, stage_entry=None) -> CaptureResult`; `FixtureDatasetReader.capture(spec, scenario_dir, cutoff_utc) -> CaptureResult` |
| `focus/data/sql.py` (extend stage 04) | `assert_read_only(sql: str) -> None` (raises `NotReadOnly`), `fetch_batches(conn, sql, params, batch_size=5000) -> Iterator[list[tuple]]`, `describe_result(cursor) -> tuple[ObservedColumn, ...]`, `landing_snapshot_transaction(conn) -> ContextManager` (`SET TRANSACTION ISOLATION LEVEL SNAPSHOT; BEGIN TRANSACTION … COMMIT`) |
| `focus/data/sourcetime.py` | `TimezonePolicy.from_settings(map_json: str \| None, site_zone: str, fixture_zone: str \| None) -> TimezonePolicy` (validates every IANA name; raises `SourceTimezonePolicyInvalid`), `zone_for(dataset) -> ZoneInfo \| None`, `instant(dataset, column, value) -> datetime` (UTC, aware), `site_midnight(d: date) -> datetime`, `site_end_of_date(d: date) -> datetime`, `ConversionCounter` (`{dataset: {"SHIFT_FORWARD": n, "FIRST_OCCURRENCE": m}}`) |
| `focus/data/scope.py` | `StatusClass` enum (`TERMINAL_COMPLETE`, `OPEN`, `IN_PROGRESS`, `OPEN_FORECAST_ONLY`, `BLOCKED_HOLD`, `BLOCKED_SOURCE_FAILED`, `BLOCKED_UNRELEASED`); `classify_status(text, policy) -> StatusClass \| None`; `ScopeConfig` (site, program, basis, excluded lines with reasons); `read_scope_receipt(capture, settings) -> tuple[ScopeConfig, list[Gap]]`; `wip_lines(master_rows) -> frozenset[int]`; `build_census(master_capture, scope, policy) -> Census`; `CensusJob`, `Census` (lines, rows, jobs by `JobKey`, duplicate counts, raw status counts per line); `reconcile(census, dispositions) -> Reconciliation` |
| `focus/data/discovery.py` | `load_contracts(schema_dir) -> ContractSet` (from `schema/tables/01_source_web_app.yaml` and `02_landing_supplemental_feeds.yaml` — the only copy), `observe_catalog(conn, objects) -> CatalogObservation`, `compare(contracts, observed) -> list[Finding]`, `collision_check(conn, allowlist) -> list[Finding]`, `discover(conn, scope_key, mode) -> DiscoveryResult` |
| `focus/data/repositories.py` (extend) | `DiscoveryRepository.record(result: DiscoveryResult) -> str` (fixture + SQL stores) |
| `tools/write_source_queries.py` | Writes `queries/source_inputs/<dataset>.sql` (SOURCE) and `queries/landing/<dataset>.sql` (LANDING, FEED) from `REGISTRY`; `--check` exits 1 when a checked-in file differs |
| `tools/load_source_replica.py` | Test databases only: loads `fixtures/inputs/<scenario>/*.json` into the `WEB_APP` replica and `focus_stage` tables (with producer receipts); refuses unless `FOCUS_ENV` is `test` or `ci` |
| CLI `python -m focus.cli source-discover --read-only [--mode live\|fixture]` | Runs discovery; records `focus.DiscoveryRun`/`DiscoveryFinding`; prints one JSON object (`10_PIPELINE_AND_OPERATIONS.md` §6); exit 0 `MATCH`, 2 `DRIFT` or collision (invalid result), 3 `NOT_PROBED` (SQL not configured — unavailable), 1 `FAILED` (error) |
| CLI `python -m focus.cli census --dry-run [--mode live\|fixture] [--scenario NAME] [--cutoff TS]` | Reads `master_task_list` (+ `scope_receipt`) only, prints the census and per-line status counts; writes nothing |

## 5. Rules (normative)

1. **MUST** read every SOURCE dataset through its registered explicit projection — the exact column list and order of
   §4 of the reference — with no `SELECT *`, no `TOP`, no `OFFSET … FETCH` limit and no row cap; all pages of one capture
   belong to one statement (C46, C70).
2. **MUST** route every live statement through `assert_read_only` (pattern `^\s*(?:--[^\n]*\n\s*)*(SELECT|WITH)\b`, and
   none of `INSERT UPDATE DELETE MERGE DROP ALTER CREATE TRUNCATE EXEC EXECUTE GRANT REVOKE` as whole words) and resolve
   every object through the allowlist (`OBJECT_NOT_ALLOWLISTED`); values are bound parameters; login and query timeouts
   come from settings (C59).
3. **MUST** capture the complete WIP census: every row of every line that has at least one row whose status is not
   byte-for-byte `COMPLETE`, including that line's COMPLETE rows (they are anchors for successors). The SQL predicate
   compares bytes: `CAST(SHOP_ORDER_STATUS AS varbinary(40)) <> CAST('COMPLETE' AS varbinary(40))` (DC-17, C46, A78).
4. **MUST** refuse to load a policy whose `scope.fixed_line_cap` is not null or whose `scope.default_basis` is not
   `ALL_WIP` (`SCOPE_LINE_CAP_FORBIDDEN`); nothing anywhere may cap, sample or list the fleet (C46, A03).
5. **MUST** narrow the census only through an admitted `scope_receipt` line row with `ADMISSION = 'EXCLUDE'`; the jobs of
   an excluded line stay in the census with disposition `EXCLUDED` and reason `SCOPE_EXCLUDED: <REASON>`. An economics
   mapping, a customer list or a configured line list never narrows anything (C46).
6. **MUST** key jobs by `JobKey(site, program, LINE_NUMBER, SOI)` with the SOI text exactly as read — no trim, no case
   fold, no padding, no prefix rule; the same SOI on two lines is two jobs; transport ids are `JOB-<sha256(canonical
   key)>` and a collision is a hard error (C60, A04, D-07).
7. **MUST** classify `SHOP_ORDER_STATUS` by exact lookup in `scope.status_classes`; any other text (`Complete`,
   `COMPLETE `, `In Work`) quarantines the job `UNKNOWN_STATUS` and is counted per line (OD-13, DC-17).
8. **MUST** turn a repeated job key into ONE census job with quarantine `DUPLICATE_SOURCE_KEY`, the row count, and **no
   field values from any of the rows**; reconciliation counts n − 1 extra rows (DC-14, A208).
9. **MUST** provide `reconcile(census, dispositions)` that proves `census rows = Σ dispositions + Σ (n − 1) duplicate
   rows` and that every census job has exactly one disposition; stage 06 rejects a run that fails it with
   `CENSUS_NOT_RECONCILED` (C46, A03).
10. **MUST** generate the registry's projections, keys and types from `schema/tables/01_source_web_app.yaml` and
    `02_landing_supplemental_feeds.yaml` (no second hand-kept copy of a contract anywhere in code or fixtures) and check
    that the checked-in reference queries are current (`tools/write_source_queries.py --check`) (C59).
11. **MUST** compare a capture's observed columns (name, order, type, length, precision, scale, nullability) with the
    projection; any difference is capture status `FAILED` with code `SCHEMA_DRIFT` naming the column (never a partial or
    renamed read).
12. **MUST** run discovery read-only and record every outcome — `MATCH`, `DRIFT`, `NOT_PROBED`, `FAILED` — as one
    `focus.DiscoveryRun` with one `focus.DiscoveryFinding` per difference (`SCHEMA_DRIFT`, `COLUMN_MISSING`,
    `COLUMN_UNEXPECTED`, `OBJECT_MISSING`, `NAME_COLLISION`). Columns FOCUS does not project are reported only when they
    appear or disappear relative to the contract, never read.
13. **MUST** validate the timezone map when the policy object is built: an unknown IANA name raises
    `SourceTimezonePolicyInvalid` (stage 06 rejects the run with `SOURCE_TIMEZONE_POLICY_INVALID` before any capture)
    (DC-01).
14. **MUST** convert instants exactly as §2.4 of the reference: `…_UTC`/`…Utc` columns are UTC by name (naive = UTC,
    offset honored); other datetimes use the dataset's zone from the map (`"*"` default); every date-only column is a
    **site-local** calendar date in `shift.timezone`, whatever the dataset zone; DST resolutions follow policy and are
    counted (DC-02, DC-03, DC-19).
15. **MUST** parse strictly: `bit` only from a SQL bit or JSON boolean (`BAD_BOOLEAN` otherwise), integers only from
    integers, decimals exactly from text, dates `YYYY-MM-DD`; an unparseable value makes the row unusable
    (`SOURCE_ROW_INVALID` with dataset, ordinal, column, code) and only an unparseable key column of a required dataset
    stops the run (`SOURCE_VALUE_INVALID`) (DC-18).
16. **MUST** read a landing feed's `focus_stage.ProducerReceipt` row and its rows inside one transaction at SNAPSHOT
    isolation: SNAPSHOT feeds by `CurrentBatchId` only; EVENT feeds `WHERE ObservedAtUtc <= @CutoffUtc`, latest
    `SourceRevision` per key (whole-number revisions outrank text, then larger), voided latest excluded (§5.3).
17. **MUST** make the SQL reader and the fixture reader return identical `CaptureResult` content (rows, column order,
    content hash) for identical data, so a live port changes adapters only (C70).
18. **MUST NOT** write to `WEB_APP` or `focus_stage` from FOCUS code; the replica loader is a test tool that refuses to
    run outside `test`/`ci` (C59).
19. **SHOULD** stream large captures in batches of 5,000 rows and hash incrementally; never hold two copies of a large
    dataset in memory.

## 6. Algorithms and data flow

### 6.1 Registry entries (excerpt — generate all 52 from the YAML and §3–§4 of the reference)

```python
REGISTRY["master_task_list"] = DatasetSpec(
    name="master_task_list", layer="SOURCE", source_object="WEB_APP.FOCUS_MASTER_TASK_LIST",
    projection=("SHOP_ORDER_IDENTIFIER", "SHOP_ORDER_DESCRIPTION", "LINE_NUMBER", "SHOP_ORDER_STATUS", "TEAM",
                "CURRENT_CONTROL_STATION", "MINOR_MODEL_IDENT", "CUSTOMER_CODE", "PARENT_SOI", "SUPERINTENDENT",
                "FIRST_AVAILABLE", "ACT_START", "ACT_COMP", "LOAD_TIMESTAMP", "PLANNING_SYSTEM_NAME", "IS_REWORK",
                "RECORD_KEY"),
    key_columns=("LINE_NUMBER", "SHOP_ORDER_IDENTIFIER"), required=True, capabilities=frozenset({"inventory"}),
    cutoff_column=None, row_clock_column="LOAD_TIMESTAMP", freshness_key="master_task_list",
    source_filter_sql="WIP_LINES_CTE", order_by=("LINE_NUMBER", "SHOP_ORDER_IDENTIFIER"))
REGISTRY["work_progress"] = DatasetSpec(
    name="work_progress", layer="LANDING", source_object="focus_stage.WorkProgress", feed_kind="SNAPSHOT",
    projection=("LINE_NUMBER", "SOI", "PERFORMED_ELAPSED_MINUTES", "REMAINING_ELAPSED_MINUTES", "AS_OF_UTC",
                "EVIDENCE_REF"),
    key_columns=("LINE_NUMBER", "SOI"), required=False, capabilities=frozenset({"forecast", "executable"}),
    cutoff_column="AS_OF_UTC", row_clock_column=None, freshness_key="work_progress", ...)
REGISTRY["part_events"] = DatasetSpec(
    name="part_events", layer="LANDING", source_object="focus_stage.PartEvent", feed_kind="EVENT",
    projection=("RECORD_ID", "EVENT", "EFFECTIVE_AT_UTC", "OBSERVED_AT_UTC", "EVIDENCE_REF",
                "PART_EVENT_KEY", "SOURCE_REVISION", "IS_VOIDED"),
    key_columns=("PART_EVENT_KEY",), revision_key="SOURCE_REVISION", cutoff_column="OBSERVED_AT_UTC", ...)
```

The landing canonical names (UPPER_SNAKE) map 1:1 to the PascalCase landing columns listed in each table's notes in
`schema/tables/02_landing_supplemental_feeds.yaml` (`PerformedElapsedMinutes AS PERFORMED_ELAPSED_MINUTES`).

### 6.2 Reference-query generation

```python
def reference_query(spec):
    cols = ", ".join(spec.projection)
    if spec.layer == "SOURCE":
        if spec.source_filter_sql == "WIP_LINES_CTE":
            return ("WITH WipLines AS (SELECT DISTINCT LINE_NUMBER FROM WEB_APP.FOCUS_MASTER_TASK_LIST\n"
                    "  WHERE CAST(SHOP_ORDER_STATUS AS varbinary(40)) <> CAST('COMPLETE' AS varbinary(40)))\n"
                    f"SELECT {prefixed(cols, 'm')} FROM WEB_APP.FOCUS_MASTER_TASK_LIST AS m\n"
                    "JOIN WipLines AS w ON w.LINE_NUMBER = m.LINE_NUMBER ORDER BY m.LINE_NUMBER, m.SHOP_ORDER_IDENTIFIER;")
        where = f" WHERE {spec.source_filter_sql}" if spec.source_filter_sql else ""   # cday/cs: IS_ACTIVE = 1
        return f"SELECT {cols} FROM {spec.source_object}{where};"
    if spec.feed_kind == "SNAPSHOT":
        return (f"SELECT {aliased(spec)} FROM {spec.source_object} AS s JOIN focus_stage.ProducerReceipt AS r "
                f"ON r.Feed = @Feed AND r.CurrentBatchId = s.BatchId{cutoff_filter(spec)} ORDER BY {order(spec)};")
    return (f"WITH v AS (SELECT s.*, ROW_NUMBER() OVER (PARTITION BY {key(spec)} ORDER BY "
            "TRY_CONVERT(bigint, s.SourceRevision) DESC, s.SourceRevision COLLATE Latin1_General_BIN2 DESC) AS rn "
            f"FROM {spec.source_object} AS s WHERE s.ObservedAtUtc <= @CutoffUtc) "
            f"SELECT {aliased(spec, 'v')} FROM v WHERE v.rn = 1 ORDER BY {order(spec)};")
```

Feeds without a revision column (most observation feeds: one row per key) skip the window. Voided latest revisions are
returned with `IS_VOIDED = 1` and excluded by the consumer (so the exclusion is visible in counts). The generated files
are checked in; reviewers read SQL, not Python string building.

### 6.3 Capture (SQL reader)

```python
def capture(self, spec, conn, cutoff_utc, stage_entry=None):
    sql = reference_query(spec); assert_read_only(sql); resolve_object(spec.source_object)
    try:
        with (landing_snapshot_transaction(conn) if spec.layer in ("LANDING", "FEED") else nullcontext()):
            receipt = read_producer_receipt(conn, spec) if spec.layer in ("LANDING", "FEED") else None
            if receipt is None and spec.layer in ("LANDING", "FEED"):
                return failed(spec, "RECEIPT_MISSING")
            if receipt and not receipt.complete:
                return failed(spec, "RECEIPT_INCOMPLETE")
            cur = conn.execute(sql, params(spec, cutoff_utc))
            observed = describe_result(cur)
            if observed.names != spec.projection or not types_match(observed, contract(spec)):
                return failed(spec, "SCHEMA_DRIFT", first_difference(observed, spec))
            rows, hasher = [], RowHasher(spec.projection)                # canonical JSON Lines, streaming SHA-256
            for batch in fetch_batches(cur, batch_size=5000):
                for raw in batch: rows.append(hasher.add(canonical_row(spec, raw)))
    except DriverError as e:
        return failed(spec, "SOURCE_QUERY_FAILED", inner_code(e))     # never an empty result (A05)
    return CaptureResult(status=status_for(spec, rows, receipt, stage_entry, cutoff_utc), rows=tuple(rows), ...)
```

`status_for` implements §2.1 of the reference exactly: `ROWS` when rows exist; otherwise `CERTIFIED_EMPTY` only with a
certification (stage receipt `PUBLISHED` + `rows = 0` for WEB_APP; producer receipt `CertifiedEmpty = 1`, or EVENT
`CoveredThroughUtc ≥ cutoff`, for landing; file receipt `certified_empty` for fixtures), else `EMPTY_UNCERTIFIED`. A
landing row count ≠ `RowsPublished` (SNAPSHOT feeds) is `FAILED` `RECEIPT_ROWCOUNT_MISMATCH`.

### 6.4 Discovery

```python
def discover(conn, scope_key, mode):
    contracts = load_contracts(SCHEMA_DIR)                      # 28 WEB_APP + 24 focus_stage objects
    if conn is None: return DiscoveryResult(outcome="NOT_PROBED", findings=[])
    observed = observe_catalog(conn, contracts.objects)         # sys.schemas/tables/columns/types, no data values
    findings = compare(contracts, observed) + collision_check(conn, ALLOWLIST)
    return DiscoveryResult(outcome="MATCH" if not findings else "DRIFT", findings=findings,
                           contracts_sha=contracts.sha256, payload=canonical(observed))
```

Type normalization: `sys.columns.max_length` is bytes — `nvarchar(n)` reports 2n, `-1` means `max`; `datetime2(p)`,
`datetimeoffset(p)` and `decimal(p,s)` compare precision/scale; `uniqueidentifier`, `bit`, `int`, `bigint`, `tinyint`,
`smallint`, `date`, `datetime` compare by name. `NAME_COLLISION` is a `FOCUS%`, `focus.*`, `focus_stage.*` or
`gridiron.*` object that exists with a definition different from the generated one. Discovery reads catalog metadata only;
it never selects data rows.

### 6.5 Census

```python
def build_census(master, scope, policy):
    if master.status not in ("ROWS", "CERTIFIED_EMPTY"): raise CensusUnavailable(master.status)
    groups = group_by(master.rows, key=lambda r: (int_strict(r["LINE_NUMBER"]), r["SHOP_ORDER_IDENTIFIER"]))
    jobs = {}
    for (line, soi), rows in groups.items():
        key = JobKey(scope.site, scope.program, line, soi)
        if len(rows) > 1:
            jobs[key] = CensusJob.duplicate(key, row_count=len(rows))            # DUPLICATE_SOURCE_KEY, no values
            continue
        r = rows[0]; cls = classify_status(r["SHOP_ORDER_STATUS"], policy)
        jobs[key] = CensusJob.from_row(key, r, status_class=cls)                 # cls None → UNKNOWN_STATUS
    lines = sorted({k.line for k in jobs})
    excluded = {line: reason for line, reason in scope.excluded.items() if line in lines}
    return Census(lines=lines, jobs=jobs, excluded=excluded, rows=len(master.rows),
                  status_counts=count_raw_status_per_line(master.rows))
```

The census-level dispositions decided here are: `EXCLUDED` (scope receipt), `QUARANTINED` (`DUPLICATE_SOURCE_KEY`,
`UNKNOWN_STATUS`, `BAD_SOURCE_DATETIME`), `VERIFIED_COMPLETE` (TERMINAL_COMPLETE), `BLOCKED` (`TEAM_UNKNOWN`,
`STATUS_ON_HOLD`, `STATUS_SOURCE_FAILED`, `STATUS_UNRELEASED`) and the executable-only flags `STATUS_FORECAST_ONLY` and
`SUPPORT_RESOURCE_UNAVAILABLE`; stages 06–14 add the rest. Precedence `VERIFIED_COMPLETE > EXCLUDED > QUARANTINED >
BLOCKED > ADMITTED`. Worked fixture example (authority: `14_SYNTHETIC_FIXTURES.md`): the `manufacturing_demo` census has
19 rows on lines 1301–1306 at cut 2026-10-26T10:00:00Z; after stage 06's full admission it reconciles as 17 admitted,
1 blocked and 1 verified complete, with no duplicate rows.

### 6.6 Time examples (site zone `America/New_York`)

| Input | Map | Result |
| --- | --- | --- |
| `CS_OP_LOAD = 2026-10-26` (date) | any | earliest start `site_midnight` = 2026-10-26T04:00:00Z (EDT) |
| `ETRAC_ECD = 2026-10-27` (date) | `{"*": "UTC"}` | forecast floor `site_end_of_date` = 2026-10-28T04:00:00Z (not 2026-10-28T00:00Z) |
| `CS_OP_UNLOAD = 2026-10-28`, grace 2 days | any | due proxy 2026-10-30 → due 2026-10-31T04:00:00Z |
| `FIRST_AVAILABLE = 2026-10-26 06:00:00` (naive) | `{"*": "UTC"}` | 2026-10-26T06:00:00Z |
| same value | fixture receipt `America/New_York` | 2026-10-26T10:00:00Z |
| `LOAD_TIMESTAMP` naive, map has no entry and no `"*"` | — | `SOURCE_TIMEZONE_POLICY_MISSING` for that dataset |
| `2026-03-08 02:30` local (nonexistent) | `America/New_York` | `SHIFT_FORWARD` → 03:00 EDT = 07:00Z; counter +1 |
| `2026-11-01 01:30` local (ambiguous) | `America/New_York` | `FIRST_OCCURRENCE` → 05:30Z; counter +1 |

### 6.7 Canonical rows and hashes (what stage 06 stores and re-verifies)

Each captured row is one canonical JSON object whose keys are the projection names **in projection order**, encoded
with the stage 02 canonical encoder (UTF-8, no insignificant whitespace, `ensure_ascii=False`):

| SQL type | Canonical value |
| --- | --- |
| `int`, `bigint`, `smallint`, `tinyint` | JSON integer |
| `bit` | JSON `true` / `false` (a non-boolean is `BAD_BOOLEAN`, row unusable) |
| `decimal(p,s)` | JSON string of the exact decimal as read (`"84372.0700"`), never a float |
| `varchar`, `nvarchar`, `char` | JSON string, byte-for-byte (trailing spaces kept) |
| `date` | `"YYYY-MM-DD"` |
| `datetime`, `datetime2(p)` | ISO-8601 **as read**, naive (`"2026-10-26T06:00:00.000"`); conversion to UTC happens in admission with the recorded zone, so the stored row is the source fact |
| `datetimeoffset(p)` | ISO-8601 with its offset |
| `uniqueidentifier` | lower-case canonical UUID text |
| NULL | JSON `null` |

`content_sha` = SHA-256 over the canonical JSON Lines (one row per line, `\n` after each, capture order);
`query_sha` = SHA-256 of the exact reference query text; `schema_sha` = SHA-256 of the canonical observed column
contract (name, type, length, precision, scale, nullability, in order). An evidence reference to a source fact is
`(SourceDatasetId, ordinal)` where ordinal is the 0-based capture position. Two captures of identical data produce
identical hashes from either reader (rule 17).

### 6.8 Fixture files and receipts

`fixtures/inputs/<scenario>/<dataset>.json` = `{"receipt": {"dataset": "...", "source_timezone": "America/New_York",
"certified_empty": false, "captured_at_utc": "...", "row_clock_column": "LOAD_TIMESTAMP"}, "columns": [...], "rows":
[{...}, ...]}` (`observations/<feed>.json` for feeds, with `covered_through_utc`). `columns` must equal the projection
(else `SCHEMA_DRIFT`); a missing file is `FAILED`/`DATASET_MISSING`; unreadable JSON is `FAILED`/`DATASET_INVALID`; a
naive value in a `…_UTC` cutoff column is `FAILED`/`NAIVE_DATETIME`; rows whose cutoff column is after the cut are not
visible (all rows after the cut with `certified_empty` → `CERTIFIED_EMPTY`). The replica loader writes the same files
into the replica tables and producer receipts, which is how `test_sql_and_fixture_readers_agree` proves rule 17.

## 7. SQL Server objects

| Object | Use | Dictionary |
| --- | --- | --- |
| `WEB_APP.*` (28 tables) | read through projections; replica DDL `sql/ddl/01_source_web_app.sql` exists only in test databases | `docs/sql/01_source_web_app.md` |
| `focus_stage.*` (24 tables incl. `ProducerReceipt`) | read at SNAPSHOT isolation; written only by producers (`focus_observation_producer`) and the replica loader in tests | `docs/sql/02_landing_supplemental_feeds.md` |
| `focus.DiscoveryRun`, `focus.DiscoveryFinding` | inserted by `source-discover` (role `focus_source_worker`; immutable, trigger errors 51151/51152) | `docs/sql/04_focus_source_runs.md` |
| `sys.schemas`, `sys.tables`, `sys.columns`, `sys.types`, `sys.objects` | discovery metadata | — |

The FOCUS database needs `ALTER DATABASE … SET ALLOW_SNAPSHOT_ISOLATION ON` (and `READ_COMMITTED_SNAPSHOT ON`, stage 04);
the install runbook records both. `focus_source_worker` holds `SELECT` on `WEB_APP.*`, `IE787.*`, `focus_stage.*`
(`schema/roles.yaml`); a grant failure surfaces as `SQL_PERMISSION_DENIED` naming the object.

## 8. Failure behavior and reason codes

| Code | Where | Effect |
| --- | --- | --- |
| `NOT_READ_ONLY`, `OBJECT_NOT_ALLOWLISTED`, `SQL_NOT_CONFIGURED`, `SOURCE_QUERY_FAILED`, `SCHEMA_DRIFT`, `RECEIPT_MISSING`, `RECEIPT_INCOMPLETE`, `RECEIPT_ROWCOUNT_MISMATCH`, `DATASET_MISSING`, `DATASET_INVALID`, `NAIVE_DATETIME` | capture | status `FAILED` with this inner code (never an empty `ROWS`) |
| `SourceTimezonePolicyInvalid` | `TimezonePolicy.from_settings` | stage 06 rejects the run `SOURCE_TIMEZONE_POLICY_INVALID` before capture |
| `SOURCE_TIMEZONE_POLICY_MISSING` | conversion | gap; master/calendar/CS: `BLOCKS_ALL_PLANS` and affected jobs quarantined |
| `BAD_BOOLEAN`, `BAD_SOURCE_DATETIME`, `SOURCE_ROW_INVALID` | parsing | row unusable; the precise fact code of §4 of the reference applies |
| `SOURCE_VALUE_INVALID` | key column of a required dataset | stage 06 rejects the run (detail: dataset, ordinal, column) |
| `UNKNOWN_STATUS`, `DUPLICATE_SOURCE_KEY` | census | job quarantined |
| `TEAM_UNKNOWN`, `STATUS_ON_HOLD`, `STATUS_SOURCE_FAILED`, `STATUS_UNRELEASED` | census | job blocked |
| `STATUS_FORECAST_ONLY`, `SUPPORT_RESOURCE_UNAVAILABLE` | census | job executable-only |
| `SCOPE_EXCLUDED`, `SCOPE_ADMISSION_UNKNOWN` | scope receipt | job excluded / INFO gap |
| `CensusUnavailable` → `CENSUS_UNAVAILABLE`; `CENSUS_NOT_RECONCILED` | census / reconcile | stage 06 rejects the run |
| `SCOPE_LINE_CAP_FORBIDDEN` | policy load | the policy is refused; nothing runs |
| `COLUMN_MISSING`, `COLUMN_UNEXPECTED`, `OBJECT_MISSING`, `NAME_COLLISION`, `SCHEMA_DRIFT` | discovery | findings; outcome `DRIFT`, exit 2 |

## 9. Tests to write

| Test | GIVEN / WHEN / THEN | Case |
| --- | --- | --- |
| `test_registry_generated_from_yaml` | GIVEN the schema YAML WHEN the registry loads THEN 44 planning datasets + 8 feeds exist, every projection column exists in its contract with the verified type, and no contract text exists anywhere else in the package | C59 |
| `test_reference_queries_current` | WHEN `tools/write_source_queries.py --check` runs THEN exit 0; editing one generated file makes it exit 1 | C59 |
| `test_read_only_guard` | GIVEN `SELECT 1; DROP TABLE x`, `EXEC sp_who`, `WITH x AS (…) DELETE …` THEN each raises `NotReadOnly`; a leading comment line before `SELECT` passes | C59 |
| `test_allowlist_enforced` | GIVEN a projection naming `WEB_APP.SOMETHING_ELSE` THEN `OBJECT_NOT_ALLOWLISTED` before any SQL is sent | C59 |
| `test_capture_failure_is_not_empty` | GIVEN a driver timeout WHEN `master_task_list` is captured THEN status `FAILED`/`SOURCE_QUERY_FAILED`, rows empty, never `ROWS` or `EMPTY_UNCERTIFIED` | A05 (groundwork) |
| `test_schema_drift_names_column` | GIVEN the replica with `FOCUS_FLOW_BUDGET.TOTAL_MECHANICS` altered to `decimal(9,2)` WHEN captured THEN `FAILED`/`SCHEMA_DRIFT` naming the column; discovery reports `SCHEMA_DRIFT` with expected `int` and observed `decimal(9,2)` and exits 2 | C59 |
| `test_census_all_wip_no_cap` | GIVEN 51 lines with open work (one fully blocked, one without standards) WHEN `build_census` runs THEN all 51 lines and every row are present; a policy with `scope.fixed_line_cap = 50` is refused `SCOPE_LINE_CAP_FORBIDDEN` | A03 |
| `test_census_follows_the_cut` | GIVEN cut 1 with 50 open lines and cut 2 where two lines are all COMPLETE and three new lines open WHEN censused THEN 50 then 51 lines; no configuration changed | A78 |
| `test_wip_filter_is_byte_exact` | GIVEN line A whose only non-`COMPLETE` rows say `Complete` and line B with `COMPLETE ` (trailing space) WHEN the SQL reference query runs on SQL Server THEN both lines are captured (all rows) and those rows are quarantined `UNKNOWN_STATUS`; the Python filter agrees row for row | A205 |
| `test_lossless_identity` | GIVEN SOI `A2` on lines 1301 and 1302, and SOIs `A2` and `A2 ` on one line WHEN censused THEN three distinct `JobKey`s and transport ids; nothing trimmed | A04 |
| `test_duplicate_master_key_quarantined_without_values` | GIVEN two rows for (1303, ROOT3) with different TEAM and FIRST_AVAILABLE WHEN censused THEN one job `DUPLICATE_SOURCE_KEY`, `row_count = 2`, team/earliest/status all absent; `reconcile` counts one extra row | A208 |
| `test_status_classes_exact` | GIVEN every status of `scope.status_classes` plus `In Work` THEN the documented class each; `In Work` → `UNKNOWN_STATUS`; raw counts per line kept | OD-13 |
| `test_scope_receipt_exclude_only_narrowing` | GIVEN an EXCLUDE row for line 1306 THEN line 1306 jobs stay in the census as `EXCLUDED` with the reason; an `ADMISSION = 'MAYBE'` row → INFO `SCOPE_ADMISSION_UNKNOWN`; no receipt → `ALL_WIP` | C46 |
| `test_reconciliation_invariant` | GIVEN a census and dispositions missing one job THEN `reconcile` fails naming the job; with duplicates it accounts n − 1 rows | A03 |
| `test_timezone_map_invalid_name` | GIVEN `{"*": "Mars/Olympus"}` WHEN `TimezonePolicy.from_settings` runs THEN `SourceTimezonePolicyInvalid` naming the entry | A204 (groundwork) |
| `test_date_only_columns_are_site_local` | GIVEN map `{"*": "UTC"}` WHEN converting the §6.6 table THEN every row matches, including ECD 2026-10-27 → 2026-10-28T04:00:00Z and CS load 2026-10-26 → 2026-10-26T04:00:00Z | A203 |
| `test_dst_counters` | GIVEN the two DST examples THEN the instants of §6.6 and counters `{SHIFT_FORWARD: 1, FIRST_OCCURRENCE: 1}` | DC-02 |
| `test_strict_boolean` | GIVEN `IS_REWORK = "0"` (text) in a fixture file and `IS_ACTIVE = 'false'` THEN `BAD_BOOLEAN` → row `SOURCE_ROW_INVALID`; the value is never truthy | A210 |
| `test_landing_snapshot_batch_isolation` | GIVEN a producer that inserts batch B2 and flips the receipt while a capture of batch B1 is open THEN the capture returns exactly B1's rows and B1's receipt | A201 (groundwork) |
| `test_event_feed_latest_revision_visible_at_cut` | GIVEN revisions 1, 2, 10 and `x` of one key, revision 10 observed after the cut THEN revision 2 is returned; a voided latest revision is returned flagged and excluded by consumers | §5.3 |
| `test_sql_and_fixture_readers_agree` | GIVEN `manufacturing_demo` loaded into the replica WHEN every dataset is captured by both readers THEN identical rows, column order and content hashes | C70 |
| `test_discovery_records_every_outcome` | GIVEN no SQL configured / matching replica / dropped column THEN `NOT_PROBED` (exit 3) / `MATCH` (exit 0) / `DRIFT` with `COLUMN_MISSING` (exit 2), each a `focus.DiscoveryRun` row | C59 |

SQL-backed tests carry the marker `sqlserver` and run in the CI job `sql-verify` against SQL Server 2022.

## 10. Lessons from the first build (what went wrong and what to do instead)

- **A top-50 cap and a hand-kept line list** hid aircraft from the plan and the dashboards. The census is all WIP, from
  the data, every run; a cap is refused at policy load.
- **Collation-sensitive WIP filter.** SQL said a line with `Complete` rows was complete; Python said it was open. Compare
  bytes in SQL, then let the status classifier quarantine the odd text so the owner sees it.
- **`SELECT *` and a second contract copy.** A new column broke readers and the contracts in code and fixtures drifted
  from the master specification. One YAML authority; generated projections and queries; drift is a named finding.
- **First row wins.** A duplicated job key silently planned from one row's values. Quarantine with no values.
- **Trimmed keys.** `LTRIM(RTRIM())` in a profile query and exact matching in code disagreed about which shortages
  matched jobs. Never trim; report mismatches.
- **Truthy text.** `'0'` meant "in scope" and "present". Strict booleans.
- **Zones.** Date-only columns were converted with the dataset zone (UTC live), moving every CS floor, part floor and
  due date by four or five hours; a bad zone name surfaced mid-capture. Site-local dates; validate the map first.
- **Empty versus unavailable.** A failed read returned an empty list and admission continued with "no shortages". A
  failure is `FAILED`, always.

## 11. Acceptance gate

```bash
python tools/write_source_queries.py --check
python -m pytest -q tests/unit/test_datasets.py tests/unit/test_sourcetime.py tests/unit/test_scope.py tests/unit/test_discovery.py
python tools/load_source_replica.py --scenario manufacturing_demo          # disposable SQL Server 2022 (FOCUS_ENV=ci)
python -m pytest -q -m sqlserver tests/integration/test_source_readers.py tests/integration/test_discovery_sql.py
python -m focus.cli source-discover --read-only --mode fixture ; echo "exit=$?"     # expect exit=0, MATCH
python -m focus.cli census --dry-run --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T10:00:00Z
```

Expected: all tests green; discovery `MATCH` with zero findings on the replica and `DRIFT` with the named column after the
drift test alters it (then restored); the census dry run prints 6 lines and 19 rows with per-line status counts and no
cap. Save to `evidence/05/`: the command transcript, the discovery JSON (match and drift), the census output, the list of
generated query files with SHA-256, and case results A03, A04, A78, A203, A205, A208, A210 (expected vs observed).
Update `docs/execution/STATUS.json` stage 05 to `fixture_verified` only when every item holds; record live discovery as
`not_run` until it is run against the company server with `--read-only`.

## 12. Do not

- Do not write `SELECT *`, `TOP`, a line list, a customer filter, a date window or a row limit into any source read.
- Do not trim, case-fold, pad or re-format SOIs, line numbers, BEMS ids or certificate codes.
- Do not keep a second copy of a source contract in Python, JSON or tests; generate from the YAML.
- Do not treat a failed or timed-out read as an empty result, or an empty result as certified.
- Do not convert date-only columns with the dataset's datetime zone, and do not guess a missing zone.
- Do not let a policy, setting or economics mapping narrow the fleet.
- Do not write to `WEB_APP` or `focus_stage` from application code, and do not run the replica loader outside tests.
- Do not decide planning facts (durations, edges, parts, eligibility) here; those belong to stages 06–14.

## 13. Hand-off to the next stage

Stage 06 composes these pieces into the atomic source run: `REGISTRY` and `required_datasets()`; `SqlDatasetReader` /
`FixtureDatasetReader` returning `CaptureResult` with hashes and receipts; `TimezonePolicy` (validated before capture)
and its conversion counters; `read_scope_receipt`, `build_census`, `reconcile`; `discover` and `DiscoveryRepository`;
the generated reference queries. Stages 07–14 read admitted rows only through the snapshot stage 06 builds, never through
these readers directly.
