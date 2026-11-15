# Prompt 04 — SQL Server persistence: schema, migrations, roles and repositories

> Stage 04 of 31 · Needs: 02, 03 · Produces: `schema/` (copied), `tools/schema_tool.py`, `sql/` (generated +
> programmability + tests), `focus/migrations.py`, `focus/data/sql.py`, `focus/data/repositories.py`,
> `focus/data/fixture_store.py`, `focus/data/sql_store.py`, CI job `sql-verify` · Requirement IDs: C59, C60, C68, C70 ·
> Acceptance cases: A89, A90, A98, A100 (groundwork), A05/A07 (repository part)

## 1. Why this stage matters

SQL Server is the system of record: every source run, snapshot, plan, goal, event, decision, evaluation and Gridiron
week lives there, and the database itself enforces the protocol rules that make the system safe (a run completes only
with its mandatory datasets; a plan is accepted only with a clean readback of exactly its bytes; history is append-only;
heads move last by version; each role can do exactly its job). The first build wrote its migrations by hand and never ran
them; the schema review then found a reserved word that would have failed the first install, ids of the wrong type,
tables without writers, a trigger that blocked an owner-approved purge, duplicate error numbers, sixteen runtime
collections with no table and an allowlist that named tables that did not exist. This stage makes all of that
impossible by construction: one schema authority, generated artifacts, a migration runner with a checksum ledger, and
every object executed on a real SQL Server 2022 in CI.

## 2. Read first

- `docs/sql/00_SCHEMA_GUIDE.md` (all sections) and `docs/sql/INDEX.md`, then every dictionary page you will use.
- `schema/focus_schema.yaml`, `schema/tables/*.yaml`, `schema/roles.yaml` and `tools/schema_tool.py` in this repository.
- `sql/programmability/*.sql` and `sql/tests/*.sql` in this repository (they are part of the specification).
- `docs/reference/02_ARCHITECTURE.md` (repository protocol) and `docs/reference/04_DECISIONS_AND_LESSONS.md` (R-02 … R-15).

## 3. Inputs you can rely on

The domain contracts and id scheme from stage 02; settings, secrets handling and the CLI skeleton from stages 01/03.
A disposable SQL Server 2022 (container `mcr.microsoft.com/mssql/server:2022-latest`, Developer edition) reachable
from CI and from your workstation; `sqlcmd` (mssql-tools18) and ODBC Driver 18 for SQL Server.

## 4. Deliverables

| Path | Contents |
| --- | --- |
| `schema/`, `tools/schema_tool.py`, `tools/verify_sql_server.sh` | Copied unchanged from this repository; the generator is the only way DDL, the data dictionary, lifecycle triggers, grants and `schema/object_allowlist.json` are produced. |
| `sql/ddl/`, `sql/programmability/`, `sql/tests/` | Generated DDL (01–14, 99), generated `01_append_only_triggers.sql` and `90_roles_and_grants.sql`, hand-written procedures/views 02–09, engine tests. |
| `sql/migrations/0001_baseline.sql` … | Versioned migration files produced by `python -m focus.cli migrate build --version 1 --name baseline` (concatenates the generated DDL, programmability and grants in install order with `GO` batches) and later hand-reviewed change migrations. |
| `focus/migrations.py` | Migration runner: `plan`, `dry_run`, `apply`, `rollback_latest`, `verify_catalog`; checksum ledger in `focus.SchemaVersion`. |
| `focus/data/sql.py` | DB-API adapter (`SqlConnectionFactory`), driver selection, retries, allowlisted object-name resolution, bulk insert helpers, payload encoding helpers. |
| `focus/data/repositories.py` | One protocol per table family (source runs, snapshots, candidates, validations, publication, commitments, observations, evaluations, rollups, analytics, Gridiron). |
| `focus/data/fixture_store.py` / `sql_store.py` | Two implementations of the same protocols. |
| `tests/integration/test_repository_contract.py` | One contract suite parametrized over both stores. |
| CI job `sql-verify` | Starts SQL Server 2022 as a service container, runs `tools/schema_tool.py generate --check --strict`, `tools/verify_sql_server.sh`, the migration replay test and the repository contract suite against SQL. |

## 5. Rules

1. **MUST** treat `schema/*.yaml` as the only schema authority. `sql/ddl/`, `docs/sql/*.md` (except `00_SCHEMA_GUIDE.md`),
   `sql/programmability/01_append_only_triggers.sql`, `90_roles_and_grants.sql` and `schema/object_allowlist.json` are
   generated; CI fails if they are stale (`generate --check`) or if the generator warns (`--strict`) (C59).
2. **MUST** execute every DDL file, programmability script and SQL test on a fresh SQL Server 2022 database in CI before a
   change is merged (C59, A89). A stage that depends on SQL is not `fixture_verified` until its objects have run there.
3. **MUST NOT** run DDL on application import, on a web request, or implicitly from any CLI command other than
   `migrate apply`. `migrate apply` requires an installer principal, `--confirm-manifest <sha256>` equal to the reviewed
   manifest, and CREATE TABLE permission; it is never run by the pipeline.
4. **MUST** apply each migration version in one transaction under `sp_getapplock('FOCUS_MIGRATIONS')`, splitting batches
   on `GO` lines, verifying every object the version declares exists before writing the `focus.SchemaVersion` row last.
   A rerun compares `ScriptSha`; a mismatch blocks every later version (`MIGRATION_CHECKSUM_MISMATCH`). Only the latest,
   data-free version may be rolled back, through its generated rollback (drop in reverse dependency order).
5. **MUST** verify after every apply that the live catalog equals the catalog the YAML describes (tables, columns, types,
   lengths, nullability, constraints, indexes, triggers, procedures, views, role grants). `migrate verify` reports
   `SCHEMA_DRIFT` findings and exits non-zero on any difference. CI also proves that replaying all migrations on an empty
   database produces exactly the generated baseline.
6. **MUST** resolve every SQL object name through `schema/object_allowlist.json` plus the placement setting
   `FOCUS_SQL_PLACEMENT=schemas|webapp_prefix` (`docs/sql/00_SCHEMA_GUIDE.md` §2). A name not in the allowlist raises
   `OBJECT_NOT_ALLOWLISTED`; names are never interpolated from user input.
7. **MUST** use parameterized statements only; never string-format values into SQL.
8. **MUST** connect through one DB-API 2.0 adapter: `FOCUS_SQL_DRIVER=pyodbc` (recommended: ODBC Driver 18, `Encrypt=yes`,
   `TrustServerCertificate=no` outside disposable test instances, integrated/Entra/Kerberos or SQL authentication with the
   secret from the environment or secret store) or `pymssql` (supported; it was proven against the company server in
   the first build). Login and query timeouts come from settings. Deadlock (1205) and transient errors are retried with
   bounded backoff **only** for idempotent operations.
9. **MUST** write large row sets with bulk paths that fit the 20-minute window: `pyodbc` `fast_executemany` in batches
   of at most 10,000 rows, or `INSERT … SELECT … FROM OPENJSON(@batch)` for drivers without fast bulk; measure and record
   rows/second (target: ≥ 50,000 rows/s for read-model inserts on the CI instance) (R-14).
10. **MUST** pass payloads to procedures as base64 of the exact canonical UTF-8 bytes (`PayloadB64`) or as `varbinary`
    parameters, and gzip with `gzip.compress(data, mtime=0)` (deterministic bytes, T-SQL `DECOMPRESS`-compatible).
    Never convert `nvarchar` JSON to `varbinary` (that stores UTF-16 and breaks every hash).
11. **MUST** implement every repository protocol twice — fixture and SQL — with identical behavior, proved by one contract
    suite. The fixture store keeps canonical immutable records under `fixtures/runtime/<scenario>/` with atomic writes
    (temp file + `os.replace`), idempotency indexes, scoped lock files and heads written last. **Production never falls
    back to the fixture store** after a SQL error; it reports `SQL_UNAVAILABLE` (C70).
12. **MUST** grant exactly the matrix in `schema/roles.yaml`; the app login is a member of `focus_app_reader` and
    `focus_app_command` only; the installer is a DBA principal; no role receives DDL. Grants are tested positively and
    negatively by executing as a member of each role (A89, A98).
13. **MUST** keep THROW numbers unique and within the domain ranges of `docs/sql/00_SCHEMA_GUIDE.md` §6; the generator
    enforces this for generated triggers and code review enforces it for procedures.
14. **SHOULD** enable Query Store and `READ_COMMITTED_SNAPSHOT` on the FOCUS database (readers never block the pipeline);
    record the setting in the install runbook.

## 6. Algorithms and data flow

### 6.1 The migration runner

```python
def apply(version: Migration, conn, installer: str, confirm_manifest: str) -> None:
    if sha256(version.manifest_bytes) != confirm_manifest: raise ManifestNotConfirmed
    with conn.transaction():
        lock = conn.exec_scalar("DECLARE @r int; EXEC @r = sp_getapplock @Resource=N'FOCUS_MIGRATIONS', "
                                "@LockMode='Exclusive', @LockOwner='Transaction', @LockTimeout=60000; SELECT @r")
        if lock < 0: raise MigrationLockUnavailable
        ledger = conn.query("SELECT Version, ScriptSha FROM focus.SchemaVersion")      # absent table = empty ledger
        if version.number in ledger:
            if ledger[version.number] != version.sha: raise MigrationChecksumMismatch
            return                                                                      # idempotent rerun
        for batch in split_on_go(version.text):                                          # GO alone on a line
            conn.execute(batch)
        missing = [o for o in version.declared_objects if not conn.object_exists(o)]
        if missing: raise MigrationObjectsMissing(missing)                              # rolls back everything
        conn.execute("INSERT focus.SchemaVersion (...) VALUES (...)", ...)               # LAST
```

`plan`/`dry_run` print the versions to apply, the objects each creates, the collision check (`FOCUS%`, `focus.*`,
`gridiron.*`, `focus_stage.*` objects that already exist with a different definition) and the catalog diff, and never
write.

### 6.2 Repository protocol (one interface, two stores)

```python
class SourceRunRepository(Protocol):
    def begin(self, run: SourceRun) -> BeginResult: ...                 # usp_BeginSourceRun; replay-safe
    def put_dataset(self, ds: SourceDataset, rows_gz: bytes | None) -> None: ...
    def put_gaps(self, run_id: str, gaps: Sequence[ReadinessGap]) -> None: ...
    def complete(self, run_id: str, manifest: bytes, skew_minutes: Decimal) -> None: ...   # usp_CompleteSourceRun
    def reject(self, run_id: str, code: str, detail: bytes) -> None: ...
    def promote(self, scope: str, run_id: str, expected_version: int) -> int: ...          # usp_PromoteSourceHead
    def head(self, scope: str) -> SourceHead | None: ...
```

Every other family follows the same pattern (publication: `record_validation`, `stage`, `read_stage`, `accept`,
`write_read_model`, `finalize`; commitments: `record_delivery_observation`, `record_delivery_receipt`; evaluations:
`append_evaluation`, `upsert_team_shift`; …). The SQL store calls the procedures in `sql/programmability/`; the fixture
store implements the same checks in Python so both fail with the same error codes (for example `CS_WINDOWS_NOT_IN_RUN`,
`NO_CLEAN_READBACK_VALIDATION_FOR_THESE_BYTES`, `PLAN_HEAD_MOVED`).

### 6.3 Error mapping

SQL errors with numbers in the FOCUS ranges map to typed exceptions carrying the stable code from the THROW message
(`IDEMPOTENCY_CONFLICT`, `SOURCE_HEAD_VERSION_CONFLICT`, `STAGE_IDEMPOTENCY_CONFLICT`, …). Permission errors 229/230 map to
`SQL_PERMISSION_DENIED` with the object name. Unknown errors are re-raised with the SQL number; nothing is swallowed.

## 7. SQL Server objects

All of them (`docs/sql/INDEX.md`). This stage installs the whole schema and proves the cross-cutting protocol procedures
(`sql/tests/01_source_runs_test.sql`, `02_publication_test.sql`, `03_commitments_outbox_test.sql`,
`04_grants_test.sql`) and runs every domain test file already in the repository (`05`–`10`, listed in
`docs/sql/00_SCHEMA_GUIDE.md` §8) — each against a fresh restore of the installed database, with prerequisites only
where a header line `-- requires:` declares them. Later stages *use* their tables; schema changes go through YAML →
generate → migration → CI.

## 8. Failure behavior and reason codes

`SQL_UNAVAILABLE`, `SQL_PERMISSION_DENIED`, `OBJECT_NOT_ALLOWLISTED`, `MIGRATION_LOCK_UNAVAILABLE`,
`MIGRATION_CHECKSUM_MISMATCH`, `MIGRATION_OBJECTS_MISSING`, `MANIFEST_NOT_CONFIRMED`, `SCHEMA_DRIFT`, plus every
procedure code (e.g. `MANDATORY_DATASET_NOT_CAPTURED`, `CS_WINDOWS_NOT_IN_RUN`, `HEAD_REQUIRES_COMPLETE_RUN_OF_THIS_SCOPE`,
`NO_VALID_DETACHED_VALIDATION_FOR_THESE_BYTES`, `TEST_KEY_CANNOT_ACCEPT_LIVE_EXECUTABLE_PLAN`,
`READ_MODEL_ROW_COUNTS_DO_NOT_MATCH_THE_MANIFEST`). The host still starts when SQL is unavailable and `/health/ready`
explains why.

## 9. Tests to write

- `test_generated_artifacts_are_current` — `schema_tool.py generate --check --strict` exits 0 (C59).
- `test_install_on_fresh_sql_server` — runs `tools/verify_sql_server.sh`; every DDL/programmability file installs and every
  `sql/tests` assertion prints PASS (A89).
- `test_migration_replay_equals_baseline` — apply all migrations to an empty database, then `migrate verify` reports no
  drift against the YAML.
- `test_migration_rerun_is_idempotent_and_checksum_guarded` — second apply is a no-op; a modified script raises
  `MIGRATION_CHECKSUM_MISMATCH`.
- `test_no_ddl_on_import_or_get` — importing `focus` and serving `/` with SQL configured issues no DDL (SQL Profiler-free
  check: wrap the connection and assert no `CREATE`/`ALTER`/`DROP` statements).
- `test_role_matrix_positive_and_negative` — for each role, one allowed and one denied operation (A89); the app principal
  cannot execute `usp_AcceptPlan`/`usp_FinalizePlanAcceptance` (A98).
- `test_repository_contract[fixture|sql]` — the same suite passes on both stores: source run begin/replay/complete/reject/
  promote (A05, A07), publication protocol order, commitment replay, evaluation append no-op on identical evidence.
- `test_deterministic_ids_no_duplicate_rows` — rerunning acquisition, scheduling and acceptance on identical inputs yields
  identical ids and row counts (A90).
- `test_object_allowlist_enforced` — a repository asked for an object outside the allowlist raises `OBJECT_NOT_ALLOWLISTED`.
- `test_bulk_insert_throughput` — 100,000 read-model rows insert in the budget recorded in evidence (R-14).
- `test_payload_bytes_survive_round_trip` — stage → readback returns byte-identical canonical bytes; a goal payload
  passed as base64 hashes to the same SHA-256 in SQL and Python.

## 10. Lessons from the first build

| What happened | What this stage does |
| --- | --- |
| Migrations were never executed; latent defects survived to review. | CI installs everything on SQL Server 2022 and runs engine tests. |
| `RowCount` (a reserved word) unquoted in migration 001. | The generator rejects reserved words; DDL brackets every identifier. |
| Code ids were digests; SQL ids were `uniqueidentifier`. | One id format, `varchar(80)` `PREFIX-<sha256>`. |
| The Python allowlist named tables no migration created and missed 29. | The allowlist is generated from the YAML and programmability files. |
| Two tables had no writer; no role could mark outbox delivery; worker roles lacked SELECT. | The role matrix is generated and coverage-checked; grants are tested by executing as each role. |
| A trigger blocked the owner-approved 90-day evidence purge. | Lifecycle triggers are generated with explicit `retention_delete` exceptions honored only inside purge procedures. |
| Two triggers threw the same error number. | Unique, range-checked THROW numbers. |
| Sixteen runtime collections had no table. | Every collection the code stores has a table (R-07). |
| FINAL validation receipts could not be stored before a stage existed (NOT NULL StageId). | `ValidationReceipt.StageId` is NULL-able except for READBACK, enforced by a CHECK. |
| Procedures stored JSON payloads as UTF-16. | Base64 of canonical UTF-8 bytes; byte round-trip tests. |
| Display parts grew 5.9 GB per shift at 50 aircraft. | Normalized read model with a signed manifest and retention of rebuildable rows (R-05). |

## 11. Acceptance gate

```bash
python tools/schema_tool.py generate --check --strict
docker run -d --name focus-sql -e ACCEPT_EULA=Y -e MSSQL_SA_PASSWORD="$FOCUS_VERIFY_PASSWORD" -p 14333:1433 mcr.microsoft.com/mssql/server:2022-latest
FOCUS_VERIFY_PASSWORD=... tools/verify_sql_server.sh                 # every PASS line, then OK
python -m focus.cli migrate build --version 1 --name baseline
python -m focus.cli migrate dry-run --target test                    # lists objects; no writes
python -m focus.cli migrate apply --target test --installer ci --confirm-manifest <sha256>
python -m focus.cli migrate verify --target test                      # no drift
python -m pytest -q tests/integration/test_repository_contract.py tests/integration/test_sql_*.py
```

Evidence: the object inventory (tables/views/procedures/triggers per schema), the PASS lines, the drift report, the
bulk-insert rows/second and the grant test matrix. Mark stage 04 `fixture_verified` (live installation is a separate,
authorized operational step recorded in stage 31).

## 12. Do not

- Do not hand-edit generated files or create tables outside the YAML.
- Do not grant the app login any role beyond reader and command, and never `db_owner`.
- Do not let the pipeline or the web process run DDL.
- Do not add a "temporary" fallback from SQL to the fixture store.
- Do not use `NOLOCK` hints on protocol reads; use the procedures and `READ_COMMITTED_SNAPSHOT`.

## 13. Hand-off

Stages 05–31 persist through these repositories and procedures. Any schema change a later stage needs is made in YAML,
regenerated, added as a reviewed migration, verified on the engine in CI and recorded in `DECISIONS.md`.
