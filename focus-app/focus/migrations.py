"""Offline fixture migration review. This module never connects to a database."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from focus.codec import CodecError, canonical_bytes, strict_loads
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.sql import SqlCatalog, SqlError

_BASELINE = "0001_baseline.sql"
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


def build_baseline(root: Path) -> Migration:
    """Assemble v1 in memory. Source replicas, tests and rate data are never migrated."""
    root = root.resolve()
    catalog = SqlCatalog(root)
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
        "schema_sha256": catalog.spec_sha256,
        "roles_sha256": sha256((root / "schema/roles.yaml").read_bytes()).hexdigest(),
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


@_guard
def migrate(argv: list[str]) -> dict:
    if argv and argv[0] in ("build", "plan", "dry-run"):
        argv = ["--" + argv[0], *argv[1:]]
    parser = _Parser("migrate")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--build", action="store_true")
    action.add_argument("--plan", "--dry-run", action="store_true")
    parser.add_argument("--version", choices=("1",))
    parser.add_argument("--name", choices=("baseline",))
    catalog = parser.add_mutually_exclusive_group()
    catalog.add_argument("--catalog", choices=("fixture",))
    catalog.add_argument("--target", choices=("test",))
    args = parser.parse_args(argv)
    if (args.version, args.name) != (("1", "baseline") if args.build else (None, None)):
        raise InvalidArguments()
    settings = load_settings()
    if settings.mode != "fixture" or settings.sql_placement != "schemas":
        return {"status": "unavailable", "code": "MIGRATION_FIXTURE_ONLY"}
    try:
        baseline = build_baseline(settings.app_root)
        target = settings.app_root / "sql/migrations" / _BASELINE
        exists = _check_file(target, baseline)
        result = dry_run(baseline, {})
        if args.build and not exists:
            _publish_file(target, baseline)
        return {**result, "file": "present" if exists or args.build else "in_memory"}
    except SqlError as exc:
        return {"status": "blocked", "code": exc.code}
    except (OSError, UnicodeError):
        return {"status": "blocked", "code": "MIGRATION_FILE_ERROR"}
