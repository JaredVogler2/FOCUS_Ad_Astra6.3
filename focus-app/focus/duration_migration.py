"""Version 2 updates only the two duration modules. The original ledger stays immutable."""

from hashlib import sha256

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.sql import SqlError
from focus.migrations import (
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


def _row(migration):
    manifest = strict_loads(migration.manifest_bytes)
    return (
        migration.number,
        manifest["name"],
        migration.sha,
        migration.manifest_sha,
        len(manifest["objects"]),
    )


def verify_installed(cur, table, root, baseline, update, expected):
    cur.execute(
        f"SELECT Version,Name,ScriptSha,ManifestSha,ObjectsVerified FROM {table} ORDER BY Version"
    )
    rows = list(cur.fetchall())
    if not rows or rows != [_row(baseline), _row(update)][: len(rows)]:
        raise SqlError("MIGRATION_CHECKSUM_MISMATCH")
    pending = plan((baseline, update), {r[0]: r[2] for r in rows})
    verify_catalog(cur, _reference(root, baseline) if pending else expected)
    return pending


def run_update(settings, baseline, args):
    update, expected = duration_update(settings.app_root, baseline)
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
        pending = verify_installed(cur, table, settings.app_root, baseline, update, expected)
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
