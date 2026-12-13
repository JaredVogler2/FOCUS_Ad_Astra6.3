"""Removal of an empty v1 install in the disposable migration rehearsal only.

The installer owns the connection, target checks, manifest approval, transaction,
migration applock, and final catalog check. Never commit individual statements.
"""

from __future__ import annotations

import re
from pathlib import Path

from focus.data.catalog import SqlCatalog
from focus.data.schema_diff import Catalog

_ROOT = Path(__file__).resolve().parents[2]
_SCHEMAS = {"focus", "focus_stage", "gridiron"}
_LEDGER = "focus.SchemaVersion"


def _remove_statements(catalog: SqlCatalog, expected: Catalog) -> list[str]:
    """Resolve and validate the complete reversal before executing any DDL."""
    import yaml

    roles = set(yaml.safe_load((catalog.app_root / "schema/roles.yaml").read_bytes())["roles"])
    tables = catalog.app_tables | catalog.landing_tables
    if (
        set(expected["tables"]) != tables
        or set(expected["modules"]) != set(catalog.programmability)
        or set(expected["roles"]) != roles
        or set(expected["schemas"]) != _SCHEMAS
        or any(not re.fullmatch(r"focus_[a-z_]+", name) for name in roles)
        or expected["role_inheritance"]
    ):
        raise ValueError("SCHEMA_DRIFT")

    statements = []
    for kind in ("TRIGGER", "VIEW", "PROCEDURE", "FUNCTION"):
        for name, actual in sorted(catalog.programmability.items()):
            if kind == actual:
                statements.append(f"DROP {kind} {catalog.resolve(name)}")
    # Break cycles before dropping any table. The remaining checks, defaults,
    # unique constraints and indexes belong to the table itself.
    for fk in sorted(expected["foreign_keys"]):
        source, _, name = fk.rpartition(".")
        if source not in tables or not re.fullmatch(r"FK_[A-Za-z0-9_]{1,125}", name):
            raise ValueError("SCHEMA_DRIFT")
        statements.append(f"ALTER TABLE {catalog.resolve(source)} DROP CONSTRAINT [{name}]")
    statements += [f"DROP TABLE {catalog.resolve(t)}" for t in sorted(tables - {_LEDGER})]
    statements.append(f"DROP TABLE {catalog.resolve(_LEDGER)}")
    statements += [f"DROP ROLE [{name}]" for name in sorted(roles)]
    statements += [f"DROP SCHEMA [{name}]" for name in sorted(_SCHEMAS)]
    return statements


def rollback_empty(cursor, expected: Catalog) -> None:
    """Drop only trusted managed objects of a verified, data-free v1 baseline."""
    catalog = SqlCatalog(_ROOT)
    statements = _remove_statements(catalog, expected)
    cursor.execute("SELECT XACT_STATE(), @@TRANCOUNT")
    if cursor.fetchone() != (1, 1):
        raise ValueError("ROLLBACK_TRANSACTION_REQUIRED")
    cursor.execute(f"SELECT Version FROM {catalog.resolve(_LEDGER)} WITH (TABLOCKX,HOLDLOCK)")
    if cursor.fetchall() != [(1,)]:
        raise ValueError("ROLLBACK_VERSION")
    cursor.execute("""
        SELECT COUNT_BIG(*) FROM sys.database_role_members rm
        JOIN sys.database_principals r ON rm.role_principal_id=r.principal_id
        JOIN sys.database_principals m ON rm.member_principal_id=m.principal_id
        WHERE r.name LIKE N'focus[_]%' OR (m.type='R' AND m.name LIKE N'focus[_]%')
    """)
    if cursor.fetchone() != (0,):
        raise ValueError("ROLLBACK_ROLE_MEMBERS")
    for table in sorted(set(expected["tables"]) - {_LEDGER}):
        # Keep every emptiness check protected up to the caller's commit.
        cursor.execute(f"SELECT TOP (1) 1 FROM {catalog.resolve(table)} WITH (TABLOCKX,HOLDLOCK)")
        if cursor.fetchone() is not None:
            raise ValueError("ROLLBACK_NONEMPTY")
    for statement in statements:
        cursor.execute(statement)
