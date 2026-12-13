"""Read-only comparison of physical source metadata and installed FOCUS definitions.

The caller owns the connection and records the returned receipt independently.
Neither table contents nor module bodies are fetched from the database.
"""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from focus.clock import Clock, SystemClock
from focus.codec import canonical_bytes, content_sha256
from focus.data import schema_diff
from focus.data.discovery_store import (
    CatalogExcerpt,
    DiscoveryResult,
    Finding,
    ObservedColumn,
)
from focus.data.sql import SqlCatalog, SqlError, assert_read_only, sql_error

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "schema"
_VIEWS = {"focus.vActiveEconomicRate", "focus.vActiveCustomerOperator"}


@dataclass(frozen=True, slots=True)
class ContractSet:
    objects: CatalogExcerpt

    @property
    def sha256(self) -> str:
        return content_sha256(self.objects)


@dataclass(frozen=True, slots=True)
class CatalogObservation:
    objects: CatalogExcerpt


def load_contracts(schema_dir: Path = SCHEMA_DIR) -> ContractSet:
    """Both physical contracts, including ProducerReceipt and unprojected columns.

    Section 6.4 covers WEB_APP and focus_stage. Optional IE787 references are
    not planning inputs. Their absence must not block a matching source cut.
    """
    from focus.data.registry import load_columns

    columns = load_columns(Path(schema_dir))
    return ContractSet(
        MappingProxyType(
            {
                name: tuple(ObservedColumn(c.name, c.sql_type, c.nullable) for c in group)
                for name, group in columns.items()
                if name.startswith(("WEB_APP.", "focus_stage."))
            }
        )
    )


class _MetadataCursor:
    """Enforce the source read guard even on the shared Stage 04 catalog queries."""

    def __init__(self, cursor):
        self.cursor = cursor

    def execute(self, statement, *params):
        assert_read_only(statement)
        self.cursor.execute(statement, *params)

    def fetchone(self):
        return self.cursor.fetchone()

    def fetchall(self):
        return self.cursor.fetchall()


@contextmanager
def _cursor(conn):
    # The source reader can supply its own cursor in an existing snapshot.
    try:
        owned = hasattr(conn, "cursor")
        cur = conn.cursor() if owned else conn
        try:
            yield _MetadataCursor(cur)
        finally:
            if owned:
                cur.close()
    except SqlError:
        raise
    except Exception as exc:  # noqa: BLE001 - sanitize DB-API failures at the metadata boundary
        raise sql_error(exc) from None


def _type(schema, name, length, precision, scale) -> str:
    if schema != "sys":
        return f"{schema}.{name}"
    name = name.lower()
    if name in ("char", "varchar", "binary", "varbinary", "nchar", "nvarchar"):
        if length == -1:
            return f"{name}(max)"
        if name.startswith("n"):
            if length % 2:
                raise SqlError("INVALID_CATALOG_LENGTH")
            length //= 2
        return f"{name}({length})"
    if name in ("decimal", "numeric"):
        return f"{name}({precision},{scale})"
    if name in ("datetime2", "datetimeoffset", "time"):
        return f"{name}({scale})"
    if name == "float":
        return f"float({precision})"
    return name


_COLUMNS = """SELECT s.name, o.name, o.type, c.column_id, c.name, SCHEMA_NAME(t.schema_id),
                     t.name, c.max_length, c.precision, c.scale, c.is_nullable
                FROM sys.objects o
                JOIN sys.schemas s ON s.schema_id=o.schema_id
                JOIN sys.columns c ON o.object_id=c.object_id
                JOIN sys.types t ON t.user_type_id=c.user_type_id
                JOIN OPENJSON(%s) WITH (wanted_schema nvarchar(128) '$[0]',
                                         wanted_name nvarchar(128) '$[1]') w
                  ON w.wanted_schema=s.name AND w.wanted_name=o.name
               WHERE o.type IN ('U','V') AND o.is_ms_shipped=0
               ORDER BY s.name, o.name, c.column_id"""


def observe_catalog(
    conn, objects: Iterable[str], *, catalog: SqlCatalog | None = None
) -> CatalogObservation:
    """Observe only allowlisted tables and the two economic views, in physical order."""
    catalog = catalog or SqlCatalog(SCHEMA_DIR.parent)
    requested = {}
    allowed = catalog.source_tables | catalog.landing_tables | _VIEWS
    for name in objects:
        if name not in allowed:
            raise SqlError("OBJECT_NOT_ALLOWLISTED")
        parts = tuple(catalog.resolve(name)[1:-1].split("].["))
        requested[parts] = name
    result = {}
    if requested:
        with _cursor(conn) as cur:
            cur.execute(_COLUMNS, (canonical_bytes(sorted(requested)).decode(),))
            for (
                schema,
                table,
                kind,
                ordinal,
                column,
                owner,
                typ,
                size,
                p,
                s,
                nullable,
            ) in cur.fetchall():
                # SQL string equality can match a differently cased or padded identifier.
                logical = requested.get((schema, table))
                if logical is None or kind.strip() != ("V" if logical in _VIEWS else "U"):
                    continue
                group = result.setdefault(logical, {})
                if ordinal in group:
                    raise SqlError("AMBIGUOUS_CATALOG_COLUMN")
                group[ordinal] = ObservedColumn(column, _type(owner, typ, size, p, s), bool(nullable))
    return CatalogObservation(
        MappingProxyType(
            {name: tuple(group[i] for i in sorted(group)) for name, group in sorted(result.items())}
        )
    )


def compare(contracts: ContractSet, observed: CatalogObservation) -> list[Finding]:
    """Report every missing, added, reordered or changed field without cascading ordinals."""
    findings = []
    for name, columns in sorted(contracts.objects.items()):
        if name not in observed.objects:
            findings.append(Finding("OBJECT_MISSING", name))
            continue
        expected = {c.name: c for c in columns}
        actual = {c.name: c for c in observed.objects[name]}
        common = expected.keys() & actual.keys()
        left = [key for key in expected if key in common]
        right = [key for key in actual if key in common]
        moved = {a for a, b in zip(left, right, strict=True) if a != b}
        positions = {key: i for i, key in enumerate(actual, 1)}
        for ordinal, (key, col) in enumerate(expected.items(), 1):
            if key not in actual:
                findings.append(Finding("COLUMN_MISSING", name, key, col.sql_type))
                continue
            other = actual[key]
            before, after = col.sql_type, other.sql_type
            if col.nullable != other.nullable:
                before += " NULL" if col.nullable else " NOT NULL"
                after += " NULL" if other.nullable else " NOT NULL"
            if key in moved:
                before += f" ordinal={ordinal}"
                after += f" ordinal={positions[key]}"
            if before != after:
                findings.append(Finding("SCHEMA_DRIFT", name, key, before, after))
        for key, col in actual.items():
            if key not in expected:
                findings.append(Finding("COLUMN_UNEXPECTED", name, key, observed=col.sql_type))
    return findings


def _collisions(expected: schema_diff.Catalog, actual: schema_diff.Catalog) -> set[str]:
    # Missing objects are allowed prior to installation. A missing column,
    # constraint or index *of an existing table* changes its definition.
    collisions = set()
    for section in (
        "tables",
        "columns",
        "modules",
        "triggers",
        "checks",
        "defaults",
        "foreign_keys",
        "foreign_key_columns",
        "indexes",
        "index_columns",
    ):
        left, right = expected[section], actual[section]
        for key in left.keys() | right.keys():
            owner = ".".join(key.split(".")[:2])
            if owner in actual["objects"] and left.get(key) != right.get(key):
                collisions.add(owner)
    return collisions


_NAMES = """SELECT s.name, o.name, o.type FROM sys.objects o
             JOIN sys.schemas s ON s.schema_id=o.schema_id
            WHERE o.is_ms_shipped=0 AND o.type NOT IN ('IT','ST')
              AND (s.name IN (N'focus', N'focus_stage', N'gridiron') OR o.name LIKE N'FOCUS%')"""


def collision_check(conn, allowlist: SqlCatalog) -> list[Finding]:
    """Detect occupied names and changed FOCUS definitions against the approved baseline."""
    from focus import migrations
    from focus.duration_migration import duration_update

    if allowlist.placement != "schemas":
        # The reviewed module definitions and constraint names are schema-qualified.
        raise SqlError("UNVERIFIED_PLACEMENT")
    root = allowlist.app_root
    _, expected = duration_update(root, migrations.build_baseline(root))
    with _cursor(conn) as cur:
        actual = schema_diff.capture(cur)
        cur.execute(_NAMES)
        occupied = cur.fetchall()
    names = _collisions(expected, actual)
    for schema, local, kind in occupied:
        name = f"{schema}.{local}"
        if name in allowlist.source_tables and kind.strip() == "U":
            continue
        if (
            expected["objects"].get(name) != actual["objects"].get(name)
            or name not in expected["objects"]
        ):
            names.add(name)
    return [Finding("NAME_COLLISION", name) for name in sorted(names)]


def discover(
    conn,
    scope_key: str,
    mode: str,
    *,
    schema_dir: Path = SCHEMA_DIR,
    clock: Clock | None = None,
    catalog: SqlCatalog | None = None,
    failed: bool = False,
) -> DiscoveryResult:
    """Probe metadata without mutating or committing the caller's transaction."""
    clock = clock or SystemClock()
    start = clock.now()
    contracts = load_contracts(schema_dir)
    observed = CatalogObservation({})
    findings = []
    outcome = "FAILED" if failed else "NOT_PROBED"
    if conn is not None and not failed:
        try:
            catalog = catalog or SqlCatalog(Path(schema_dir).parent)
            observed = observe_catalog(conn, contracts.objects, catalog=catalog)
            findings = compare(contracts, observed)
            findings.extend(collision_check(conn, catalog))
            outcome = "DRIFT" if findings else "MATCH"
        except SqlError:
            # Even a partial probe is recorded as failed. Raw server errors,
            # connection strings and SQL statements never enter receipts.
            outcome = "FAILED"
    return DiscoveryResult(
        scope_key,
        mode.upper(),
        outcome,
        contracts.sha256,
        start,
        clock.now(),
        observed.objects,
        tuple(findings),
    )
