"""Review a baseline offline, or explicitly rehearse it in the disposable SQL database."""

from __future__ import annotations

import gzip
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic_ns

from focus.codec import CodecError, canonical_bytes, strict_loads
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import Settings, load_settings
from focus.data.schema_diff import Catalog, capture, compare
from focus.data.sql import SqlCatalog, SqlConnectionFactory, SqlError
from focus.data.sql_store import SqlStore

_BASELINE = "0001_baseline.sql"
_BASELINE_SCHEMA = "281d3f8f382113a202b88a1409f2de34842c2c32789ef589c9b4ed7e4c448bf1"
_BASELINE_ROLES = "e7ed2e78b9d7caa36566463f3d882ff09be815d984d093b401ed3dc1541c5075"
_COMMITMENT_ROLES = "5a57ad0fab58adefdcd6dc3e5f81a4cb285f2e218eddab5cd89a279905137edd"
_PIPELINE_ROLES = "8e0c7f80288d43c1ac23994b4f8f4810a9e8967da75db080851a1932df0e592e"
_GRIDIRON_ROLES = "1f24dce1534b8f8a1b2e59baf680aa2e183a59454f86dd2a28765206f8a3c5f1"
_TWIN_ROLES = "7f3a9123d29d454069cc54a0693b2f7643ac0753753db96c2dabc4f28d78840c"
_UPGRADES = ("2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12")
_ORIGIN_NOTE = b" NULL when the previous duty''s location is unknown (travel.unknown_origin_minutes)."
_ORIGIN_REQUIRED = b"(FromLine IS NOT NULL AND ToLine IS NOT NULL AND FromLine <> ToLine)"
_ORIGIN_OPTIONAL = b"(ToLine IS NOT NULL AND (FromLine IS NULL OR FromLine <> ToLine))"
# Reverse only reviewed v4 through v12 differences for the signed v1 script.
_BASELINE_REVERSE = {
    "03_focus_control": (
        (b" Round the original interval half up to two decimal places for reporting only.", b""),
        (
            b"Elapsed time from CutoffUtc to executable finalize is at most BudgetMinutes, compared before rounding.",
            b"WindowMinutesUsed <= BudgetMinutes.",
        ),
        (
            b"a finalize after it makes the plan a proposal for that shift, or the stand-in plan of record when no earlier finalized plan covers the day (D-26, R-15).",
            b"acceptance after it makes the plan a proposal for that shift (D-26).",
        ),
        (
            b"1 when the executable plan''s finalize commit (usp_FinalizePlanAcceptance, head moved) happened after TargetShiftStartUtc (late; D-26/R-15 score the shift against an earlier finalized plan covering the day, else this plan stands in). The column name is kept.",
            b"1 when executable acceptance happened after TargetShiftStartUtc (late; D-26 scores the shift against the previous plan).",
        ),
    ),
    "07_focus_snapshot_economics": (
        (
            b'Term SourceReference (e.g. "airline_economic_proxy.csv sha256=<hex>; operator=<name>").',
            b'Term SourceReference (e.g. "airline_economic_proxy.csv, owner decision 2026-11-11").',
        ),
    ),
    "08_focus_planning": (
        (
            b"Deferred phases - every phase the plan leaves unplaced, whatever the deferral reason (comparator key deferred_phases). Order 6.",
            b"Jobs left unplaced for lack of capacity. Order 6.",
        ),
        (
            b"Stable violation code, e.g. PERSON_OVERLAP, ACTIVATION_CAP, or on a DISPATCH receipt CERT_EXPIRES_DURING_WORK.",
            b"Stable violation code, e.g. PERSON_OVERLAP, CERT_EXPIRES_DURING_WORK, ACTIVATION_CAP_EXCEEDED.",
        ),
        (
            b"VAL-<sha256(candidate|kind|content sha|validator version[|stage id for READBACK][|assignment id|current source run id for DISPATCH])>.",
            b"VAL-<sha256(candidate|kind|content sha|validator version)>.",
        ),
    ),
    "09_focus_publication": (
        (
            b"Acceptance instant (usp_AcceptPlan); not used to choose the plan of record - that is PlanHeadHistory.FinalizedAtUtc (R-15).",
            b"Acceptance instant; compared with shift starts for the plan of record (D-26).",
        ),
        (
            b"+1 per head move (each successful usp_FinalizePlanAcceptance).",
            b"+1 per acceptance.",
        ),
        (
            b"Canonical goal: units, standard effort, due ownership, frozen recognition basis, and `grading_policy_id` (the grading revision whose keys froze the recognition values; the planning revision is PublishedPlan.PolicyId).",
            b"Canonical goal: units, standard effort, due ownership, frozen recognition basis.",
        ),
        (
            b"Written in the acceptance transaction (or, for a team-shift with B0 = 0, by usp_RecordAmendment at the first amendment); never updated.",
            b"Written in the acceptance transaction; never updated.",
        ),
        (
            b"Acceptance time; for a zero-minute goal created by usp_RecordAmendment, the amendment''s ingestion time.",
            b"Acceptance time.",
        ),
        (
            b"PlanAircraftOutcome) and its CommitmentResult rows. The signer computes",
            b"PlanAircraftOutcome). The signer computes",
        ),
        (
            b"PlanAircraftOutcome) and its CommitmentResult rows. The signer compute\xe2\x80\xa6",
            b"PlanAircraftOutcome). The signer computes it from the signed payload, \xe2\x80\xa6",
        ),
        (
            b"JSON object of row counts per projection table; keys PlanAssignment, PlanCrewMember, PlanDuty, PlanJobDisposition, PlanAircraftOutcome and CommitmentResult are all required (usp_FinalizePlanAcceptance, 51617).",
            b"JSON object of row counts per projection table.",
        ),
        (
            b"Outcome of the focus.CommitmentResult row whose NewAssignmentId is this assignment: KEPT, CREW_CHANGED or MOVED for a defended commitment, OUT_OF_HORIZON for a re-planned incumbent task outside the window; NULL when no incumbent task maps to this assignment (DEFERRED, UNSAFE, COMPLETED and PERFORMED have no assignment; a MERGED piece is shown by the outcome of the earlier piece).",
            b"KEPT, CREW_CHANGED, MOVED, DEFERRED, UNSAFE, OUT_OF_HORIZON or NULL when not defended.",
        ),
        (
            b"[GateBasis] varchar(32) NULL",
            b"[GateBasis] varchar(24) NULL",
        ),
        (b"[CostUnknownReason] varchar(48) NULL,", b"[CostUnknownReason] varchar(32) NULL,"),
        (
            b"First cause: the line''s S07 FirstUnknownReason code (focus.SnapshotAircraftEconomics) when its economics are UNKNOWN or UNSUPPORTED, otherwise COMPLETION_UNKNOWN when only the finish is unknown.",
            b"First cause: ECONOMICS_MISSING, NO_EFFECTIVE_TERM, AIRCRAFT_NOT_MAPPED, DUE_UNKNOWN, COMPLETION_UNKNOWN, UNSUPPORTED_TERM.",
        ),
    ),
    "12_focus_performance": (
        (
            b"(PlanOfRecordId IS NULL AND PlanFinalizedAfterShiftStart IS NULL AND GoalId IS NULL) OR (PlanOfRecordId IS NOT NULL AND PlanFinalizedAfterShiftStart IS NOT NULL)",
            b"(GoalId IS NULL AND PlanOfRecordId IS NULL AND PlanFinalizedAfterShiftStart IS NULL) OR (GoalId IS NOT NULL AND PlanOfRecordId IS NOT NULL AND PlanFinalizedAfterShiftStart IS NOT NULL)",
        ),
        (
            b"The goal of record of the team-shift (D-26). NULL for an aggregate, a team-shift without a plan, or a plan with no original units and no approved addition for the team.",
            b"For Kind = GOAL: the goal of record of the team-shift (D-26); NULL for a team-shift no plan covered (neutral NO_PLAN) and for AGGREGATE.",
        ),
        (
            b"Goal of record. NULL without a plan (work listed as no_plan) or with a plan that froze no units and has no additions for the team (neutral NO_PLAN, unplanned work, PlanOfRecordId retained).",
            b"Goal of record (NULL when no accepted executable plan covered the shift: the row is neutral NO_PLAN and its work is listed as no_plan).",
        ),
    ),
    "06_evaluation": (
        (
            b"IF @Kind = 'GOAL' AND (@TeamShiftRowJson IS NULL OR @JobOutcomesJson IS NULL)",
            b"IF @Kind = 'GOAL' AND @TeamShiftRowJson IS NULL",
        ),
    ),
    "11_focus_observations": (
        (
            b"COMMITMENT_CHANGED (a confirmed date change), COMMITMENT_BAD_NEWS, COMMITMENT_SAFETY_ALERT, COMMITMENT_COHORT_EXIT, COMMITMENT_COHORT_REENTRY.",
            b"COMMITMENT_CHANGED, COMMITMENT_BAD_NEWS, COMMITMENT_COHORT_EXIT.",
        ),
    ),
    "03_publication": (
        (
            b"GateBasis varchar(32),",
            b"GateBasis varchar(24),",
        ),
        (
            b"-- What the scheduler reads to defend commitments and the validator reads for E_COMMITMENT: the accepted incumbent with its exact signed bytes (worker roles per schema/roles.yaml; never the web reader).",
            b"-- What the scheduler reads to defend commitments: the accepted incumbent with its exact signed bytes (pipeline role only).",
        ),
    ),
    "14_gridiron": (
        (
            b"-- gridiron.Enrollment: Append-only consent events of person players (SYNTHETIC_PERSON in FIXTURE leagues, ENROLLED_PERSON in LIVE_PERSONAL leagues). Participation requires explicit consent. The latest ef",
            b"-- gridiron.Enrollment: Append-only consent events of ENROLLED_PERSON players (LIVE_PERSONAL leagues only). Nobody is opted in by default; the latest effective event decides. An opted-out person is never ",
        ),
        (
            b"N'Append-only consent events of person players (SYNTHETIC_PERSON in FIXTURE leagues, ENROLLED_PERSON in LIVE_PERSONAL leagues). Participation requires explicit consent. The latest effective event determines eligibility. The rating engine excludes people who have opted out (C-54).'",
            b"N'Append-only consent events of ENROLLED_PERSON players (LIVE_PERSONAL leagues only). Nobody is opted in by default; the latest effective event decides. An opted-out person is never delivered to, nor computed by, the rating engine (C-54).'",
        ),
        (
            b"N'Person player (SYNTHETIC_PERSON or ENROLLED_PERSON). Avatars cannot enroll.'",
            b"N'ENROLLED_PERSON player.'",
        ),
        (
            b"N'GAU-<sha256(event kind|entity id|discriminator)>. Franchise and week procedures use the new version. Roster events omit the discriminator. Purges use the retention run ID as the entity ID, with run time and keep days as the discriminator. Erasure and worker events use the request ID.'",
            b"N'GAU-<sha256(scope|event kind|entity|request id|created)>.'",
        ),
        (
            b"N'Week, RatingRun, GameResult, Enrollment, RosterEntry, Franchise, Player, Policy, Award, Retention.'",
            b"N'Week, RatingRun, GameResult, Enrollment, RosterEntry, Franchise, Policy, Award, Retention.'",
        ),
    ),
    "13_focus_analytics": (
        (b"    [DisplayPayload] varbinary(max) NOT NULL,\n", b""),
        (
            b"EXEC sys.sp_addextendedproperty @name = N'MS_Description', @value = N'Canonical display facts for GET /twin without full artifacts. Frozen recognition by team, shift and line including base, bonus and gate basis, inventory by line and layer, gate date, basis, grace days, effective date, date aging stopped and cap. Empty lists when no goal is available.', @level0type = N'SCHEMA', @level0name = N'focus', @level1type = N'TABLE', @level1name = N'TwinBuild', @level2type = N'COLUMN', @level2name = N'DisplayPayload';\n",
            b"",
        ),
    ),
    "90_roles_and_grants": (
        (
            b"GRANT INSERT ON [focus].[PlanProjectionManifest] TO [focus_signer];\n",
            (
                b"GRANT INSERT ON [focus].[PlanProjectionManifest] TO [focus_signer];\n"
                b"GRANT INSERT ON [focus].[TwinCell] TO [focus_signer];\n"
            ),
        ),
        (
            b"GRANT INSERT ON [focus].[RepairRequest] TO [focus_pipeline_worker];\n",
            (
                b"GRANT INSERT ON [focus].[RepairRequest] TO [focus_pipeline_worker];\n"
                b"GRANT INSERT ON [focus].[RetentionRun] TO [focus_pipeline_worker];\n"
            ),
        ),
        (
            b"GRANT SELECT ON [focus].[PlanHead] ([ScopeKey], [Purpose], [PlanId]) TO [focus_source_worker];\n",
            b"",
        ),
        (b"GRANT SELECT ON [focus].[vIncumbentAtHead] TO [focus_stager];\n", b""),
    ),
}
_REFERENCE = "b2dbd41640ebfd0abd7e35edfa0f02dd6a86f92d9c38a214484b872a0addd956"
_TEST_DATABASE = "FOCUS_MIGRATION_TEST"
# Only the reviewed programmability files, in tools/verify_sql_server.sh order.
_PROGRAMS = (
    "01_append_only_triggers",
    "02_source_runs",
    "03_publication",
    "04_commitments",
    "05_observations",
    "06_evaluation",
    "07_workforce_eligibility",
    "08_gridiron",
    "09_retention",
    "10_analytics",
    "11_durations",
    "12_economics",
    "13_pipeline_control",
    "90_roles_and_grants",
)
# Match the repository's generated table names and schema_tool.py's programmable objects.
_DECLARATION = re.compile(
    r"^CREATE (?:OR ALTER )?(TABLE|VIEW|PROCEDURE|FUNCTION|TRIGGER) "
    r"\[?(\w+)\]?\.\[?(\w+)\]?",
    re.MULTILINE | re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Migration:
    number: int
    script: bytes
    manifest_bytes: bytes

    @property
    def sha(self) -> str:
        return sha256(self.script).hexdigest()

    @property
    def manifest_sha(self) -> str:
        return sha256(self.manifest_bytes).hexdigest()

    def verify_checksum(self) -> None:
        try:
            manifest = strict_loads(self.manifest_bytes)
            if (
                type(manifest["version"]) is int
                and manifest["version"] == self.number
                and manifest["script_sha256"] == self.sha
            ):
                return
        except (CodecError, TypeError, KeyError):
            pass
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")

    def confirm(self, expected_sha: str) -> None:
        if self.manifest_sha != expected_sha:
            raise SqlError("MANIFEST_NOT_CONFIRMED")
        self.verify_checksum()


def split_on_go(script: bytes) -> tuple[bytes, ...]:
    """The reviewed inputs use bare GO separators, no sqlcmd variables or repeat counts."""
    parts = re.split(rb"^[ \t]*GO[ \t]*(?:\r?\n|$)", script, flags=re.MULTILINE | re.IGNORECASE)
    return tuple(part for part in parts if part.strip())


def _restore_gridiron_grants(raw: bytes, catalog: SqlCatalog) -> bytes:
    """Reconstruct the v1–9 wildcard block only after verifying its v10 replacement."""
    tables = sorted(
        name.split(".", 1)[1] for name in catalog.app_tables if name.startswith("gridiron.")
    )

    def grant(verb, table):
        return f"GRANT {verb} ON [gridiron].[{table}] TO [focus_gridiron_worker];\n".encode()

    current = (
        b"".join(grant("INSERT", t) for t in tables if t not in {"Franchise", "RosterEntry"})
        + grant("UPDATE", "StandingRow")
        + grant("UPDATE", "WeekRun")
        + (
            b"GRANT UPDATE ON [gridiron].[League] ([RetiredAtUtc]) TO [focus_gridiron_worker];\n"
            b"GRANT UPDATE ON [gridiron].[Season] ([ClosedAtUtc]) TO [focus_gridiron_worker];\n"
            b"GRANT UPDATE ON [gridiron].[Player] ([RetiredAtUtc]) TO [focus_gridiron_worker];\n"
        )
    )
    if len(tables) != 26 or raw.count(current) != 1:
        raise SqlError("SCHEMA_DRIFT")
    original = b"".join(grant(verb, t) for verb in ("INSERT", "UPDATE") for t in tables)
    return raw.replace(current, original)


def build_baseline(root: Path) -> Migration:
    """Assemble v1 in memory. Source replicas, tests and rate data are never migrated."""
    root = root.resolve()
    catalog = SqlCatalog(root)
    if sha256((root / "schema/roles.yaml").read_bytes()).hexdigest() != _TWIN_ROLES:
        raise SqlError("SCHEMA_DRIFT")
    # The DDL and table-domain files share stems. Domain 01 is disposable only (P04-08).
    domains = sorted(p.stem for p in (root / "schema/tables").glob("*.yaml"))
    if domains[0:1] != ["01_source_web_app"] or any(
        not re.fullmatch(r"[0-9]{2}_[a-z_]+", name) for name in domains
    ):
        raise SqlError("SCHEMA_DRIFT")
    ddl = [*domains[1:], "99_deferred_foreign_keys"]
    # Do not silently omit new inputs from a baseline review.
    for folder, stems in (("ddl", domains + [ddl[-1]]), ("programmability", _PROGRAMS)):
        if any(p.stem not in stems for p in (root / "sql" / folder).glob("*.sql")):
            raise SqlError("SCHEMA_DRIFT")
    files = {}
    for folder, stems in (("ddl", ddl), ("programmability", _PROGRAMS)):
        for stem in stems:
            path = root / "sql" / folder / f"{stem}.sql"
            if not path.is_file() or path.resolve() != path:
                raise SqlError("MIGRATION_OBJECTS_MISSING")
            raw = path.read_bytes()
            if not raw.endswith((b"\nGO\n", b"\nGO\r\n")):
                raise SqlError("SCHEMA_DRIFT")
            generated = folder == "ddl" or stem in (_PROGRAMS[0], _PROGRAMS[-1])
            if (
                generated
                and f"-- Spec SHA-256: {catalog.spec_sha256}".encode() not in raw.splitlines()[:5]
            ):
                raise SqlError("SCHEMA_DRIFT")
            # Keep the signed v1 inputs byte-for-byte, including the old generator
            # headers. Version 3 changes one constraint in the current DDL.
            if generated:
                raw = raw.replace(catalog.spec_sha256.encode(), _BASELINE_SCHEMA.encode(), 1)
            if stem == "90_roles_and_grants":
                raw = _restore_gridiron_grants(raw, catalog)
            for new, original in _BASELINE_REVERSE.get(stem, ()):
                if raw.count(new) != 1:
                    raise SqlError("SCHEMA_DRIFT")
                raw = raw.replace(new, original)
            if stem == "09_focus_publication":
                if raw.count(_ORIGIN_OPTIONAL) != 1 or raw.count(_ORIGIN_NOTE) != 1:
                    raise SqlError("SCHEMA_DRIFT")
                raw = raw.replace(_ORIGIN_OPTIONAL, _ORIGIN_REQUIRED).replace(_ORIGIN_NOTE, b"")
            if stem in ("09_retention", "11_durations", "13_pipeline_control"):
                # The signed v1 install predates revisions to these procedures.
                # Retain its original input name and bytes in the v1 manifest.
                archived = root / "schema/migration_inputs/0001" / path.name
                if not archived.is_file() or archived.resolve() != archived:
                    raise SqlError("MIGRATION_OBJECTS_MISSING")
                raw = archived.read_bytes()
            if stem == "08_gridiron":
                # These definitions first change in v10. The v9 copy is also the original v1 input.
                archived = root / "schema/migration_inputs/0009" / path.name
                if not archived.is_file() or archived.resolve() != archived:
                    raise SqlError("MIGRATION_OBJECTS_MISSING")
                raw = archived.read_bytes()
                if (
                    sha256(raw).hexdigest()
                    != "2d3334d99c486b2698ddafbc9b1e40b2d5cc2f4078b524ff80af9381c66accf9"
                ):
                    raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
            files[path.relative_to(root).as_posix()] = raw
    script = b"".join(files.values())
    objects = dict.fromkeys(catalog.tables - catalog.source_tables, "TABLE") | dict(
        catalog.programmability
    )
    found = [(f"{s}.{n}", kind.upper()) for kind, s, n in _DECLARATION.findall(script.decode("utf-8"))]
    if len(found) != len(objects) or dict(found) != objects:
        raise SqlError("SCHEMA_DRIFT")
    manifest = {
        "version": 1,
        "name": _BASELINE,
        "schema_sha256": _BASELINE_SCHEMA,
        "catalog_sha256": _REFERENCE,
        "roles_sha256": _BASELINE_ROLES,
        "script_sha256": sha256(script).hexdigest(),
        "inputs": [(name, sha256(data).hexdigest()) for name, data in files.items()],
        "batches": len(split_on_go(script)),
        "objects": objects,
        "external_sources": sorted(catalog.source_tables),
    }
    return Migration(1, script, canonical_bytes(manifest))


def plan(versions: Sequence[Migration], ledger: Mapping[int, str]) -> tuple[Migration, ...]:
    """A SchemaVersion ledger must be an exact prefix before ANY later version is proposed."""
    if any(type(key) is not int for key in ledger):
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    if set(ledger) != set(range(1, len(ledger) + 1)) or len(ledger) > len(versions):
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    for number, version in enumerate(versions, 1):
        version.verify_checksum()
        if (
            type(version.number) is not int
            or version.number != number
            or (number in ledger and ledger[number] != version.sha)
        ):
            raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    return tuple(versions[len(ledger) :])


def _check_file(target: Path, baseline: Migration) -> bool:
    if target.is_symlink() or target.parent.is_symlink():
        raise SqlError("SCHEMA_DRIFT")
    if not target.exists():
        return False
    if not target.is_file() or target.read_bytes() != baseline.script:
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    return True


def _publish_file(target: Path, baseline: Migration) -> None:
    """Atomically create a complete file. Never replace an existing migration."""
    target.parent.mkdir(exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete_on_close=False) as tmp:
        tmp.write(baseline.script)
        tmp.close()
        try:
            target.hardlink_to(tmp.name)
        except FileExistsError:
            if not _check_file(target, baseline):
                raise


def dry_run(migration: Migration, ledger: Mapping[int, str]) -> dict:
    """Compare v1 to a supplied fixture ledger without reading or writing files."""
    return {
        "status": "ok",
        "catalog": "fixture",
        "database_probed": False,
        "state": "PENDING" if plan((migration,), ledger) else "APPLIED",
        "manifest": strict_loads(migration.manifest_bytes),
        "manifest_sha256": migration.manifest_sha,
    }


def _reference(root: Path, migration: Migration) -> Catalog:
    # Captured independently from the SQLCMD install. Never learn the expected
    # definition from the database that is being verified.
    path = root / "schema/sql2022_catalog.json.gz"
    if path.is_symlink() or not path.is_file():
        raise SqlError("MIGRATION_OBJECTS_MISSING")
    try:
        data = gzip.decompress(path.read_bytes())
    except (OSError, EOFError):
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH") from None
    if sha256(data).hexdigest() != _REFERENCE:
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    record = strict_loads(data)
    if record["script_sha256"] != migration.sha:
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    return record["catalog"]


class Drift(SqlError):
    def __init__(self, locations: list[str]):
        super().__init__("SCHEMA_DRIFT")
        self.locations = locations


def verify_catalog(cursor, expected: Catalog) -> None:
    differences = compare(expected, capture(cursor))
    if differences:
        raise Drift(differences)


def _installer(settings: Settings) -> SqlStore:
    if not (
        settings.mode == "fixture"
        and settings.sql_placement == "schemas"
        and settings.role == "installer"
        and settings.sql_host == "127.0.0.1"
        and settings.sql_port == 16393
        and settings.sql_database == _TEST_DATABASE
        and settings.sql_auth == "sql"
        and settings.sql_user == "sa"
        and settings.sql_configured
    ):
        raise SqlError("MIGRATION_TEST_INSTALLER_REQUIRED")
    return SqlStore(SqlConnectionFactory(settings))


def _lock(cursor, *, writing: bool) -> None:
    cursor.execute(
        """SELECT DB_NAME(), USER_NAME(), ORIGINAL_LOGIN(), @@TRANCOUNT,
                  CONVERT(int,SERVERPROPERTY('ProductMajorVersion')),
                  HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','CREATE TABLE'),
                  HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','VIEW DEFINITION'),
                  compatibility_level, snapshot_isolation_state, is_read_committed_snapshot_on
             FROM sys.databases WHERE database_id=DB_ID()"""
    )
    if cursor.fetchone() != (_TEST_DATABASE, "dbo", "sa", 1, 16, 1, 1, 160, 1, 1):
        raise SqlError("MIGRATION_TEST_INSTALLER_REQUIRED")
    cursor.execute(
        """DECLARE @r int;
           EXEC @r=sp_getapplock @Resource=N'FOCUS_MIGRATIONS', @LockMode=%s,
                @LockOwner='Transaction', @LockTimeout=60000;
           SELECT @r""",
        ("Exclusive" if writing else "Shared",),
    )
    if cursor.fetchone()[0] < 0:
        raise SqlError("MIGRATION_LOCK_UNAVAILABLE")


def _check_sources(cursor, store: SqlStore) -> None:
    missing = []
    for external in sorted(store.catalog.source_tables):
        cursor.execute("SELECT OBJECT_ID(%s, 'U')", (store.resolve(external),))
        if cursor.fetchone()[0] is None:
            missing.append("missing " + external)
    if missing:
        raise Drift(missing)


def _ledger(cursor, store: SqlStore, migration: Migration, expected: Catalog) -> bool:
    table = store.resolve("focus.SchemaVersion")
    cursor.execute("SELECT OBJECT_ID(%s, 'U')", (table,))
    if cursor.fetchone()[0] is None:
        # Refuse adoption of partial installs or leftover grants.
        verify_catalog(cursor, {section: {} for section in expected})
        return False
    verify_catalog(cursor, expected)
    cursor.execute(f"SELECT Version,Name,ScriptSha,ManifestSha,ObjectsVerified FROM {table}")
    rows = cursor.fetchall()
    count = len(strict_loads(migration.manifest_bytes)["objects"])
    if rows != [(1, _BASELINE, migration.sha, migration.manifest_sha, count)]:
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    return True


def _install(cursor, store, migration, expected, subject):
    started = monotonic_ns()
    for batch in split_on_go(migration.script):
        cursor.execute(batch.decode("utf-8"))
        while cursor.nextset():
            pass
    verify_catalog(cursor, expected)
    duration = (monotonic_ns() - started) // 1_000_000
    count = len(strict_loads(migration.manifest_bytes)["objects"])
    table = store.resolve("focus.SchemaVersion")
    cursor.execute(
        f"""INSERT {table}
            (Version,Name,ScriptSha,ManifestSha,ObjectsVerified,DurationMs,InstallerSubject,InstalledAtUtc)
            VALUES (%s,%s,%s,%s,%s,%s,%s,SYSUTCDATETIME())""",
        (
            migration.number,
            strict_loads(migration.manifest_bytes)["name"],
            migration.sha,
            migration.manifest_sha,
            count,
            duration,
            subject,
        ),
    )


def _execute(settings, migration, action, subject=None, confirmation=None):
    from focus.data.rollback import rollback_empty

    writing = action in ("apply", "rollback")
    store = _installer(settings)
    if writing:
        if subject not in ("ci", "sa"):
            raise SqlError("MIGRATION_TEST_INSTALLER_REQUIRED")
        migration.confirm(confirmation)
        if not _check_file(settings.app_root / "sql/migrations" / _BASELINE, migration):
            raise SqlError("MIGRATION_OBJECTS_MISSING")
    expected = _reference(settings.app_root, migration)
    with store.transaction() as cursor:
        _lock(cursor, writing=writing)
        _check_sources(cursor, store)
        if not writing:
            table = store.resolve("focus.SchemaVersion")
            cursor.execute("SELECT OBJECT_ID(%s, 'U')", (table,))
            if cursor.fetchone()[0] is not None:
                cursor.execute(f"SELECT MAX(Version) FROM {table}")
                version = cursor.fetchone()[0] or 0
                if version >= 2:
                    from focus.duration_migration import update_chain, verify_installed

                    chain = update_chain(settings.app_root, migration, version)
                    verify_installed(cursor, table, chain)
                    update = chain[-1][0]
                    return {
                        "status": "ok",
                        "catalog": "disposable",
                        "database_probed": True,
                        "manifest": strict_loads(update.manifest_bytes),
                        "manifest_sha256": update.manifest_sha,
                        "state": "APPLIED",
                        "changed": False,
                        "drift": [],
                    }
        applied = _ledger(cursor, store, migration, expected)
        changed = False
        if action == "rollback":
            if not applied:
                raise SqlError("ROLLBACK_VERSION")
            try:
                rollback_empty(cursor, expected)
            except ValueError as exc:
                raise SqlError(str(exc)) from None
            verify_catalog(cursor, {section: {} for section in expected})
            _check_sources(cursor, store)
            applied, changed = False, True
        elif action == "apply" and not applied:
            _install(cursor, store, migration, expected, subject)
            applied, changed = True, True
        elif action == "verify" and not applied:
            raise SqlError("MIGRATION_OBJECTS_MISSING")
    return {
        **dry_run(migration, {1: migration.sha} if applied else {}),
        "catalog": "disposable",
        "database_probed": True,
        "changed": changed,
        "drift": [],
    }


def apply(settings: Settings, migration: Migration, installer: str, confirm_manifest: str) -> dict:
    return _execute(settings, migration, "apply", installer, confirm_manifest)


def rollback_latest(
    settings: Settings, migration: Migration, installer: str, confirm_manifest: str
) -> dict:
    return _execute(settings, migration, "rollback", installer, confirm_manifest)


@_guard
def migrate(argv: list[str]) -> dict:
    if argv and argv[0] in ("build", "plan", "dry-run", "apply", "verify", "rollback"):
        argv = ["--" + argv[0], *argv[1:]]
    parser = _Parser("migrate")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--build", action="store_true")
    action.add_argument("--plan", "--dry-run", action="store_true")
    action.add_argument("--apply", action="store_true")
    action.add_argument("--rollback", choices=("1",))
    action.add_argument("--verify", action="store_true")
    parser.add_argument("--version", choices=("1", *_UPGRADES))
    parser.add_argument("--name", choices=("baseline",))
    parser.add_argument("--installer", choices=("ci", "sa"))
    parser.add_argument("--confirm-manifest")
    catalog = parser.add_mutually_exclusive_group()
    catalog.add_argument("--catalog", choices=("fixture", "disposable"))
    catalog.add_argument("--target", choices=("test",))
    args = parser.parse_args(argv)
    patch = args.version in _UPGRADES and not (args.build or args.rollback)
    if not patch and (args.version, args.name) != (("1", "baseline") if args.build else (None, None)):
        raise InvalidArguments()
    if patch and args.name is not None:
        raise InvalidArguments()
    writing = bool(args.apply or args.rollback)
    if writing != bool(args.installer) or writing != (args.confirm_manifest is not None):
        raise InvalidArguments()
    if (args.catalog == "fixture" and (writing or args.verify)) or (
        args.build and args.catalog == "disposable"
    ):
        raise InvalidArguments()
    settings = load_settings()
    if settings.mode != "fixture" or settings.sql_placement != "schemas":
        return {"status": "unavailable", "code": "MIGRATION_FIXTURE_ONLY"}
    try:
        baseline = build_baseline(settings.app_root)
        target = settings.app_root / "sql/migrations" / _BASELINE
        exists = _check_file(target, baseline)
        if patch:
            from focus.duration_migration import run_update

            if not exists:
                raise SqlError("MIGRATION_OBJECTS_MISSING")
            return run_update(settings, baseline, args)
        if writing:
            run = apply if args.apply else rollback_latest
            return run(settings, baseline, args.installer, args.confirm_manifest)
        if args.verify or args.catalog == "disposable":
            return _execute(settings, baseline, "verify" if args.verify else "plan")
        result = dry_run(baseline, {})
        if args.build and not exists:
            _publish_file(target, baseline)
        return {**result, "file": "present" if exists or args.build else "in_memory"}
    except Drift as exc:
        return {
            "status": "blocked",
            "code": exc.code,
            "count": len(exc.locations),
            "drift": exc.locations[:20],
        }
    except SqlError as exc:
        return {"status": "blocked", "code": exc.code, "number": exc.number}
    except (OSError, UnicodeError):
        return {"status": "blocked", "code": "MIGRATION_FILE_ERROR"}
