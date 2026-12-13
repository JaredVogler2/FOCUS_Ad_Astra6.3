"""Ordered fixture upgrades from the immutable v1 migration and catalog."""

from copy import deepcopy
from hashlib import sha256

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.sql import SqlError
from focus.migrations import (
    _COMMITMENT_ROLES,
    _GRIDIRON_ROLES,
    _ORIGIN_OPTIONAL,
    _PIPELINE_ROLES,
    _TWIN_ROLES,
    _UPGRADES,
    Migration,
    _check_sources,
    _install,
    _installer,
    _lock,
    _reference,
    plan,
    split_on_go,
    verify_catalog,
)

_NAME = "0002_duration_groups.sql"
_FILE_SHA = "7234c66e6cf6b1b9bdc21c9639b5b1cc95bb5e01fdd4d5e58c7baee78827946b"
_MODULES = {"focus.vDurationStatisticSql": "VIEW", "focus.usp_CheckDurationParity": "PROCEDURE"}


def duration_update(root, baseline):
    # Derive the expected metadata independently of the target being inspected.
    expected = _reference(root, baseline)
    path = root / "sql/migrations" / _NAME
    source = root / "sql/programmability/11_durations.sql"
    for item in (path, source):
        if item.resolve() != item or not item.is_file():
            raise SqlError("MIGRATION_OBJECTS_MISSING")
    script = path.read_bytes()
    if sha256(script).hexdigest() != _FILE_SHA or script != source.read_bytes():
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    batches = split_on_go(script)
    # SQL Server preserves the batch (including comments) with this substitution.
    for name, kind in _MODULES.items():
        declaration = f"CREATE OR ALTER {kind} {name}".encode()
        (batch,) = (part for part in batches if declaration in part)
        normalized = batch.decode().replace("CREATE OR ALTER", "CREATE  ", 1)
        expected["modules"][name][-1] = sha256(normalized.encode("utf-16-le")).hexdigest().upper()
    manifest = {
        "version": 2,
        "name": _NAME,
        "prior_manifest": baseline.manifest_sha,
        "catalog_sha256": content_sha256(expected),
        "objects": _MODULES,
        "script_sha256": _FILE_SHA,
        "batches": len(batches),
    }
    return Migration(2, script, canonical_bytes(manifest)), expected


def _travel_update(root, prior, previous_catalog):
    name = "0003_travel_origin.sql"
    key = "focus.PlanDuty.CK_PlanDuty_Travel"
    path = root / "sql/migrations" / name
    if path.resolve() != path or not path.is_file():
        raise SqlError("MIGRATION_OBJECTS_MISSING")
    script = path.read_bytes()
    digest = sha256(script).hexdigest()
    if (
        digest != "d9f08e526050a1211615fa736ea6946eac85806ba9792cbd37ab67b1bd16bca2"
        or script.count(_ORIGIN_OPTIONAL) != 1
    ):
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    # SQL Server 2022 normalizes identifiers and removes redundant parentheses.
    normalized = (
        "([Kind]<>'TRAVEL' OR [ToLine] IS NOT NULL AND ([FromLine] IS NULL OR [FromLine]<>[ToLine]))"
    )
    expected = deepcopy(previous_catalog)
    expected["checks"][key][-1] = sha256(normalized.encode("utf-16-le")).hexdigest().upper()
    manifest = {
        "version": 3,
        "name": name,
        "prior_manifest": prior.manifest_sha,
        "catalog_sha256": content_sha256(expected),
        "objects": {key: "CHECK"},
        "script_sha256": digest,
        "batches": len(split_on_go(script)),
    }
    return Migration(3, script, canonical_bytes(manifest)), expected


def _economic_update(root, prior, previous_catalog):
    name = "0004_economic_reasons.sql"
    path = root / "sql/migrations" / name
    if path.resolve() != path or not path.is_file():
        raise SqlError("MIGRATION_OBJECTS_MISSING")
    script = path.read_bytes()
    digest = sha256(script).hexdigest()
    if digest != "456f74ca2f924a479f2df7579f4438a7f07c9e908604b0c983c761fa60f73128":
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    expected = deepcopy(previous_catalog)
    key = "focus.PlanAircraftOutcome.CostUnknownReason"
    column = expected["columns"][key]
    if column[2:4] != ["varchar", 32]:
        raise SqlError("SCHEMA_DRIFT")
    column[3] = 48
    manifest = {
        "version": 4,
        "name": name,
        "prior_manifest": prior.manifest_sha,
        "catalog_sha256": content_sha256(expected),
        "objects": {
            key: "COLUMN",
            "focus.SnapshotAircraftEconomics.RateSourceReference": "DESCRIPTION",
            "focus.CandidatePlan.UnplacedForCapacity": "DESCRIPTION",
        },
        "script_sha256": digest,
        "batches": len(split_on_go(script)),
    }
    return Migration(4, script, canonical_bytes(manifest)), expected


def _commitment_update(root, prior, previous_catalog):
    name = "0005_commitment_access.sql"
    path = root / "sql/migrations" / name
    if path.resolve() != path or not path.is_file():
        raise SqlError("MIGRATION_OBJECTS_MISSING")
    script = path.read_bytes()
    digest = sha256(script).hexdigest()
    if digest != "e00b10d4d966438500c52b17005185cc8b2435812a9b20af29cf47aff1ad6413":
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    batches = split_on_go(script)
    expected = deepcopy(previous_catalog)
    # The definition includes the corrected access comment. SQL Server stores
    # the same normalized CREATE batch on a new install and an upgrade.
    view = "focus.vIncumbentAtHead"
    normalized = batches[1].decode().replace("CREATE OR ALTER", "CREATE  ", 1)
    expected["modules"][view][-1] = sha256(normalized.encode("utf-16-le")).hexdigest().upper()
    permissions = expected["permissions"]
    # A column grant creates one catalog entry per column and no object grant.
    grants = (
        "focus_stager.OBJECT_OR_COLUMN.focus.vIncumbentAtHead..SELECT",
        "focus_source_worker.OBJECT_OR_COLUMN.focus.PlanHead.ScopeKey.SELECT",
        "focus_source_worker.OBJECT_OR_COLUMN.focus.PlanHead.Purpose.SELECT",
        "focus_source_worker.OBJECT_OR_COLUMN.focus.PlanHead.PlanId.SELECT",
    )
    for key in grants:
        if key in permissions:
            raise SqlError("SCHEMA_DRIFT")
        permissions[key] = ["G", sha256("dbo".encode("utf-16-le")).hexdigest().upper()]
    manifest = {
        "version": 5,
        "name": name,
        "prior_manifest": prior.manifest_sha,
        "roles_sha256": _COMMITMENT_ROLES,
        "catalog_sha256": content_sha256(expected),
        "objects": {
            view: "VIEW",
            "focus.Event.EventType": "DESCRIPTION",
            **dict.fromkeys(grants, "GRANT"),
        },
        "script_sha256": digest,
        "batches": len(batches),
    }
    return Migration(5, script, canonical_bytes(manifest)), expected


def _validation_update(root, prior, previous_catalog):
    """P18-06 and X-RC-15 only affect SQL column descriptions."""
    name = "0006_validation_descriptions.sql"
    path = root / "sql/migrations" / name
    if path.resolve() != path or not path.is_file():
        raise SqlError("MIGRATION_OBJECTS_MISSING")
    script = path.read_bytes()
    digest = sha256(script).hexdigest()
    if digest != "25db131f8986d3feffca9457f90cf7e5aad7cfb767d757bc73744337afecbd95":
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    manifest = {
        "version": 6,
        "name": name,
        "prior_manifest": prior.manifest_sha,
        "catalog_sha256": content_sha256(previous_catalog),
        "objects": {
            "focus.ValidationReceipt.ValidationId": "DESCRIPTION",
            "focus.ValidationViolation.Code": "DESCRIPTION",
        },
        "script_sha256": digest,
        "batches": len(split_on_go(script)),
    }
    return Migration(6, script, canonical_bytes(manifest)), previous_catalog


def _publication_update(root, prior, previous_catalog):
    """Retain the full grading basis through OPENJSON, storage and the read-only view."""
    name = "0007_publication.sql"
    path = root / "sql/migrations" / name
    if path.resolve() != path or not path.is_file():
        raise SqlError("MIGRATION_OBJECTS_MISSING")
    script = path.read_bytes()
    digest = sha256(script).hexdigest()
    if digest != "2cf87ec5ad63ed719693509a6d8e9e8701eab2b9c5427cffbe3d5463a9b392b7":
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    batches = split_on_go(script)
    expected = deepcopy(previous_catalog)
    columns = ("focus.GoalUnit.GateBasis", "gridiron.vCanonicalGoalUnit.GateBasis")
    for key in columns:
        column = expected["columns"][key]
        if column[2:4] != ["varchar", 24]:
            raise SqlError("SCHEMA_DRIFT")
        column[3] = 32
    procedure = "focus.usp_AcceptPlan"
    normalized = batches[4].decode().replace("CREATE OR ALTER", "CREATE  ", 1)
    expected["modules"][procedure][-1] = sha256(normalized.encode("utf-16-le")).hexdigest().upper()
    manifest = {
        "version": 7,
        "name": name,
        "prior_manifest": prior.manifest_sha,
        "catalog_sha256": content_sha256(expected),
        "objects": {
            **dict.fromkeys(columns, "COLUMN"),
            procedure: "PROCEDURE",
            "focus.PipelineRun.TargetShiftStartUtc": "DESCRIPTION",
            "focus.PipelineRun.AcceptedAfterShiftStart": "DESCRIPTION",
            "focus.PublishedPlan.AcceptedAtUtc": "DESCRIPTION",
            "focus.PlanHead.Version": "DESCRIPTION",
            "focus.FrozenGoal": "DESCRIPTION",
            "focus.FrozenGoal.Payload": "DESCRIPTION",
            "focus.FrozenGoal.CreatedAtUtc": "DESCRIPTION",
            "focus.PlanProjectionManifest": "DESCRIPTION",
            "focus.PlanProjectionManifest.RowCountsJson": "DESCRIPTION",
            "focus.PlanAssignment.CommitmentOutcome": "DESCRIPTION",
        },
        "script_sha256": digest,
        "batches": len(batches),
    }
    return Migration(7, script, canonical_bytes(manifest)), expected


def _pipeline_update(root, prior, previous_catalog):
    """Role-scoped pipeline control, protected retention and exact elapsed-time metadata."""
    name = "0008_pipeline.sql"
    path = root / "sql/migrations" / name
    programs = (
        root / "schema/migration_inputs/0008/09_retention.sql",
        root / "schema/migration_inputs/0008/13_pipeline_control.sql",
    )
    for item in (path, *programs):
        if item.resolve() != item or not item.is_file():
            raise SqlError("MIGRATION_OBJECTS_MISSING")
    script = path.read_bytes()
    digest = sha256(script).hexdigest()
    if (
        digest != "7c012d80e5aeab18c1c33242670a359c54afedaf1994dc8d94e25f890485f74e"
        or not script.startswith(b"".join(p.read_bytes() for p in programs))
    ):
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    expected = deepcopy(previous_catalog)
    batches = split_on_go(script)
    objects = {}
    for batch in batches:
        normalized = batch.decode().replace("CREATE OR ALTER", "CREATE  ", 1)
        if "CREATE   PROCEDURE " in normalized:
            proc = normalized.partition("CREATE   PROCEDURE ")[2].split()[0]
            expected["modules"][proc][-1] = sha256(normalized.encode("utf-16-le")).hexdigest().upper()
            objects[proc] = "PROCEDURE"
    permission = "focus_pipeline_worker.OBJECT_OR_COLUMN.focus.RetentionRun..INSERT"
    if len(objects) != 10 or permission not in expected["permissions"]:
        raise SqlError("SCHEMA_DRIFT")
    del expected["permissions"][permission]
    manifest = {
        "version": 8,
        "name": name,
        "prior_manifest": prior.manifest_sha,
        "roles_sha256": _PIPELINE_ROLES,
        "catalog_sha256": content_sha256(expected),
        "objects": {
            **objects,
            permission: "REVOKE",
            "focus.PipelineRun.WindowMinutesUsed": "DESCRIPTION",
            "focus.PipelineRun.WithinBudget": "DESCRIPTION",
        },
        "script_sha256": digest,
        "batches": len(batches),
    }
    return Migration(8, script, canonical_bytes(manifest)), expected


def _evaluation_update(root, prior, previous_catalog):
    """Y12-01, Y12-07, Y12-08 and P22-05. Preserve every earlier reviewed migration."""
    name = "0009_evaluation.sql"
    path = root / "sql/migrations" / name
    evaluation = root / "sql/programmability/06_evaluation.sql"
    retention = root / "sql/programmability/09_retention.sql"
    for item in (path, evaluation, retention):
        if item.resolve() != item or not item.is_file():
            raise SqlError("MIGRATION_OBJECTS_MISSING")
    script = path.read_bytes()
    digest = sha256(script).hexdigest()
    batches = split_on_go(script)
    if (
        digest != "dd967b1c6f10399d70eefaf0d5b6e607278577bd5e111fd5cee7a5b4e179200e"
        or sha256(evaluation.read_bytes()).hexdigest()
        != "abafdc89a2701f2b8fbfc9b10db6e4b0be70a75157dd47d8ca69cab15708c895"
        or sha256(retention.read_bytes()).hexdigest()
        != "faa8fb8a0228196a45766c973acf2d576fc578e2500184bdb2db2213e3bdb395"
        or batches[2] != split_on_go(evaluation.read_bytes())[2]
        or batches[3] != split_on_go(retention.read_bytes())[3]
    ):
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    expected = deepcopy(previous_catalog)
    key = "focus.TeamShiftPerformance.CK_TeamShiftPerformance_Plan"
    normalized = (
        "([PlanOfRecordId] IS NULL AND [PlanFinalizedAfterShiftStart] IS NULL AND [GoalId] IS NULL OR "
        "[PlanOfRecordId] IS NOT NULL AND [PlanFinalizedAfterShiftStart] IS NOT NULL)"
    )
    expected["checks"][key][-1] = sha256(normalized.encode("utf-16-le")).hexdigest().upper()
    procedures = ("focus.usp_AppendEvaluation", "focus.usp_PurgeEvaluationEvidence")
    for name_in_catalog, batch in zip(procedures, batches[2:4], strict=True):
        definition = batch.decode().replace("CREATE OR ALTER", "CREATE  ", 1)
        expected["modules"][name_in_catalog][-1] = (
            sha256(definition.encode("utf-16-le")).hexdigest().upper()
        )
    manifest = {
        "version": 9,
        "name": name,
        "prior_manifest": prior.manifest_sha,
        "catalog_sha256": content_sha256(expected),
        "objects": {
            key: "CHECK",
            **dict.fromkeys(procedures, "PROCEDURE"),
            "focus.Evaluation.GoalId": "DESCRIPTION",
            "focus.TeamShiftPerformance.GoalId": "DESCRIPTION",
        },
        "script_sha256": digest,
        "batches": len(batches),
    }
    return Migration(9, script, canonical_bytes(manifest)), expected


def _gridiron_update(root, prior, previous_catalog):
    """P24-10, R12b-01 and RSG-03. Limit direct writes and preserve scoped evidence."""
    name = "0010_gridiron.sql"
    path = root / "sql/migrations" / name
    source = root / "sql/programmability/08_gridiron.sql"
    for item in (path, source):
        if item.resolve() != item or not item.is_file():
            raise SqlError("MIGRATION_OBJECTS_MISSING")
    script = path.read_bytes()
    digest = sha256(script).hexdigest()
    program = source.read_bytes()
    if (
        digest != "181c371ae29bbe7062a8f5a851fbf9ee43ed81ad1396f1a45e41b06d245cddf1"
        or sha256(program).hexdigest()
        != "0c511244431860a42246cd4a98ed422cef6d0d1a75be9abf01db764457c2aa61"
    ):
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    batches = split_on_go(script)
    definitions = split_on_go(program)
    expected = deepcopy(previous_catalog)
    # Include comment-only changes. SQL Server stores the whole batch in sys.sql_modules.
    modules = {
        "gridiron.vCanonicalTeamShift": "VIEW",
        "gridiron.usp_AddRosterEntry": "PROCEDURE",
        "gridiron.usp_PurgePlayerEvidence": "PROCEDURE",
        "gridiron.usp_PurgeGameReplays": "PROCEDURE",
        "gridiron.usp_ErasePlayerEvidence": "PROCEDURE",
    }
    for (key, kind), batch in zip(modules.items(), batches[1:-2], strict=True):
        if batch not in definitions or f"CREATE OR ALTER {kind} {key}".encode() not in batch:
            raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
        definition = batch.decode().replace("CREATE OR ALTER", "CREATE  ", 1)
        expected["modules"][key][-1] = sha256(definition.encode("utf-16-le")).hexdigest().upper()

    prefix = "focus_gridiron_worker.OBJECT_OR_COLUMN.gridiron."
    permissions = expected["permissions"]
    revoked = {key for key in permissions if key.startswith(prefix) and key.endswith("..UPDATE")} - {
        prefix + "StandingRow..UPDATE",
        prefix + "WeekRun..UPDATE",
    }
    revoked.update({prefix + "Franchise..INSERT", prefix + "RosterEntry..INSERT"})
    granted = (
        prefix + "League.RetiredAtUtc.UPDATE",
        prefix + "Season.ClosedAtUtc.UPDATE",
        prefix + "Player.RetiredAtUtc.UPDATE",
    )
    if (
        len(revoked) != 26
        or not revoked <= permissions.keys()
        or not permissions.keys().isdisjoint(granted)
    ):
        raise SqlError("SCHEMA_DRIFT")
    for key in revoked:
        del permissions[key]
    for key in granted:
        permissions[key] = ["G", sha256("dbo".encode("utf-16-le")).hexdigest().upper()]
    manifest = {
        "version": 10,
        "name": name,
        "prior_manifest": prior.manifest_sha,
        "roles_sha256": _GRIDIRON_ROLES,
        "catalog_sha256": content_sha256(expected),
        "objects": {
            **modules,
            **dict.fromkeys(revoked, "REVOKE"),
            **dict.fromkeys(granted, "GRANT"),
            "gridiron.Enrollment": "DESCRIPTION",
            "gridiron.Enrollment.PlayerId": "DESCRIPTION",
            "gridiron.Audit.AuditId": "DESCRIPTION",
            "gridiron.Audit.EntityKind": "DESCRIPTION",
        },
        "script_sha256": digest,
        "batches": len(batches),
    }
    return Migration(10, script, canonical_bytes(manifest)), expected


def _week_events_update(root, prior, previous_catalog):
    """R12b-02. Allow literal hyphens in the existing domain event key guard."""
    name = "0011_week_events.sql"
    path = root / "sql/migrations" / name
    source = root / "sql/programmability/13_pipeline_control.sql"
    for item in (path, source):
        if item.resolve() != item or not item.is_file():
            raise SqlError("MIGRATION_OBJECTS_MISSING")
    script = path.read_bytes()
    program = source.read_bytes()
    digest = sha256(script).hexdigest()
    if (
        digest != "3e612173a2fee6c3e8056e65d29746697234daf0b5c13c32a8041c60fda592fb"
        or sha256(program).hexdigest()
        != "d99cfb197c71a39bd1a55a5ceed3209892adab2ddb090561a9b00136c8eeee8e"
    ):
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    batches = split_on_go(script)
    procedure = "focus.usp_CompletePipelineStep"
    if (
        batches[1] not in split_on_go(program)
        or f"CREATE OR ALTER PROCEDURE {procedure}".encode() not in batches[1]
    ):
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    expected = deepcopy(previous_catalog)
    definition = batches[1].decode().replace("CREATE OR ALTER", "CREATE  ", 1)
    expected["modules"][procedure][-1] = sha256(definition.encode("utf-16-le")).hexdigest().upper()
    manifest = {
        "version": 11,
        "name": name,
        "prior_manifest": prior.manifest_sha,
        "catalog_sha256": content_sha256(expected),
        "objects": {procedure: "PROCEDURE"},
        "script_sha256": digest,
        "batches": len(batches),
    }
    return Migration(11, script, canonical_bytes(manifest)), expected


def _twin_update(root, prior, previous_catalog):
    """P29-02 and P29-18. The evaluator owns the stored, reconciled display."""
    name = "0012_twin_display.sql"
    path = root / "sql/migrations" / name
    if path.resolve() != path or not path.is_file():
        raise SqlError("MIGRATION_OBJECTS_MISSING")
    script = path.read_bytes()
    digest = sha256(script).hexdigest()
    if digest != "09e827e919866b3638d2f3e8b42f8079bf273d25c849dc069ba6a689c2587136":
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    expected = deepcopy(previous_catalog)
    revoke = "focus_signer.OBJECT_OR_COLUMN.focus.TwinCell..INSERT"
    column = "focus.TwinBuild.DisplayPayload"
    if revoke not in expected["permissions"] or column in expected["columns"]:
        raise SqlError("SCHEMA_DRIFT")
    del expected["permissions"][revoke]
    # Same definition as ChecksPayload, appended after the original nine columns.
    expected["columns"][column] = [10, *expected["columns"]["focus.TwinBuild.ChecksPayload"][1:]]
    manifest = {
        "version": 12,
        "name": name,
        "prior_manifest": prior.manifest_sha,
        "roles_sha256": _TWIN_ROLES,
        "catalog_sha256": content_sha256(expected),
        "objects": {column: "COLUMN", revoke: "REVOKE"},
        "script_sha256": digest,
        "batches": len(split_on_go(script)),
    }
    return Migration(12, script, canonical_bytes(manifest)), expected


def update_chain(root, baseline, version):
    if str(version) not in _UPGRADES or type(version) is not int:
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    chain = [(baseline, _reference(root, baseline)), duration_update(root, baseline)]
    if version >= 3:
        chain.append(_travel_update(root, *chain[-1]))
    if version >= 4:
        chain.append(_economic_update(root, *chain[-1]))
    if version >= 5:
        chain.append(_commitment_update(root, *chain[-1]))
    if version >= 6:
        chain.append(_validation_update(root, *chain[-1]))
    if version >= 7:
        chain.append(_publication_update(root, *chain[-1]))
    if version >= 8:
        chain.append(_pipeline_update(root, *chain[-1]))
    if version >= 9:
        chain.append(_evaluation_update(root, *chain[-1]))
    if version >= 10:
        chain.append(_gridiron_update(root, *chain[-1]))
    if version >= 11:
        chain.append(_week_events_update(root, *chain[-1]))
    if version >= 12:
        chain.append(_twin_update(root, *chain[-1]))
    return chain


def current_catalog(root, baseline):
    return update_chain(root, baseline, int(_UPGRADES[-1]))[-1][1]


def _row(migration):
    manifest = strict_loads(migration.manifest_bytes)
    return (
        migration.number,
        manifest["name"],
        migration.sha,
        migration.manifest_sha,
        len(manifest["objects"]),
    )


def verify_installed(cur, table, chain):
    cur.execute(
        f"SELECT Version,Name,ScriptSha,ManifestSha,ObjectsVerified FROM {table} ORDER BY Version"
    )
    rows = list(cur.fetchall())
    versions = [migration for migration, _ in chain]
    if not rows or rows != [_row(migration) for migration in versions[: len(rows)]]:
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    pending = plan(versions, {r[0]: r[2] for r in rows})
    if len(pending) > 1:
        raise SqlError("MIGRATION_OBJECTS_MISSING")
    verify_catalog(cur, chain[len(rows) - 1][1])
    return pending


def run_update(settings, baseline, args):
    chain = update_chain(settings.app_root, baseline, int(args.version))
    update, expected = chain[-1]
    result = {
        "status": "ok",
        "catalog": "fixture",
        "database_probed": False,
        "manifest": strict_loads(update.manifest_bytes),
        "manifest_sha256": update.manifest_sha,
        "state": "PENDING",
    }
    if not (args.apply or args.verify or args.catalog == "disposable"):
        return result
    store = _installer(settings)
    if args.apply:
        update.confirm(args.confirm_manifest)
    with store.transaction() as cur:
        _lock(cur, writing=args.apply)
        _check_sources(cur, store)
        table = store.resolve("focus.SchemaVersion")
        cur.execute("SELECT OBJECT_ID(%s, 'U')", (table,))
        if cur.fetchone()[0] is None:
            raise SqlError("MIGRATION_OBJECTS_MISSING")
        pending = verify_installed(cur, table, chain)
        if pending and args.verify:
            raise SqlError("MIGRATION_OBJECTS_MISSING")
        if pending and args.apply:
            _install(cur, store, update, expected, args.installer)
        return {
            **result,
            "catalog": "disposable",
            "database_probed": True,
            "drift": [],
            "state": "PENDING" if pending and not args.apply else "APPLIED",
            "changed": bool(pending and args.apply),
        }
