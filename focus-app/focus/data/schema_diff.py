"""Read-only SQL Server 2022 catalog comparison for the schema-placement installer.

The reference is captured on a separate fresh installation of the checked-in
generated SQL and reviewed programmability. Never derive it from the target.
Capture does not read application rows, identity counters, timestamps, login
membership or environment-specific object IDs. Grant coverage includes sources.
"""

from __future__ import annotations

from hashlib import sha256

from focus.data.connection import SqlError, sql_error

# Each entry declares its identity width, remaining field names in SELECT order
# and a metadata-only query. IDs are always resolved to stable object names.
_SCHEMAS = "(N'focus', N'focus_stage', N'gridiron')"
_SCOPE = f"SCHEMA_NAME(o.schema_id) IN {_SCHEMAS} AND o.is_ms_shipped = 0"
_QUERIES = {
    "schemas": (
        1,
        "owner",
        f"SELECT name, USER_NAME(principal_id) FROM sys.schemas WHERE name IN {_SCHEMAS}",
    ),
    "objects": (
        2,
        "type parent owner",
        f"""SELECT SCHEMA_NAME(o.schema_id), o.name, o.type, OBJECT_NAME(o.parent_object_id),
                   USER_NAME(o.principal_id)
              FROM sys.objects o
             WHERE {_SCOPE} AND o.type NOT IN ('IT','ST')""",
    ),
    "tables": (
        2,
        "temporal_type memory_optimized durability lock_escalation",
        f"""SELECT SCHEMA_NAME(o.schema_id), o.name, o.temporal_type, o.is_memory_optimized,
                   o.durability, o.lock_escalation
              FROM sys.tables o WHERE {_SCOPE}""",
    ),
    "columns": (
        3,
        (
            "ordinal type_schema type bytes precision scale nullable collation ansi_padded "
            "rowguid sparse hidden masked generated encryption identity seed increment "
            "not_for_replication computed persisted expression_sha"
        ),
        f"""SELECT SCHEMA_NAME(o.schema_id), o.name, c.name, c.column_id,
                   SCHEMA_NAME(t.schema_id), t.name, c.max_length, c.precision, c.scale, c.is_nullable,
                   c.collation_name, c.is_ansi_padded, c.is_rowguidcol, c.is_sparse, c.is_hidden,
                   c.is_masked, c.generated_always_type, c.encryption_type, c.is_identity,
                   CONVERT(varchar(64), i.seed_value), CONVERT(varchar(64), i.increment_value),
                   i.is_not_for_replication, c.is_computed, cc.is_persisted,
                   CONVERT(char(64), HASHBYTES('SHA2_256',cc.definition),2)
              FROM sys.objects o
              JOIN sys.columns c ON c.object_id=o.object_id
              JOIN sys.types t ON c.user_type_id=t.user_type_id
              LEFT JOIN sys.identity_columns i ON i.object_id=o.object_id AND i.column_id=c.column_id
              LEFT JOIN sys.computed_columns cc ON cc.object_id=o.object_id AND cc.column_id=c.column_id
             WHERE {_SCOPE}""",
    ),
    "defaults": (
        3,
        "column expression_sha",
        f"""SELECT SCHEMA_NAME(o.schema_id), OBJECT_NAME(o.parent_object_id), o.name,
                   COL_NAME(o.parent_object_id, o.parent_column_id),
                   CONVERT(char(64), HASHBYTES('SHA2_256',o.definition),2)
              FROM sys.default_constraints o WHERE {_SCOPE}""",
    ),
    "checks": (
        3,
        "column disabled untrusted not_for_replication expression_sha",
        f"""SELECT SCHEMA_NAME(o.schema_id), OBJECT_NAME(o.parent_object_id), o.name,
                   COL_NAME(o.parent_object_id, o.parent_column_id), o.is_disabled,
                   o.is_not_trusted, o.is_not_for_replication,
                   CONVERT(char(64), HASHBYTES('SHA2_256',o.definition),2)
              FROM sys.check_constraints o WHERE {_SCOPE}""",
    ),
    "indexes": (
        3,
        (
            "type primary unique unique_constraint disabled ignore_dup_key filtered filter_sha "
            "fill_factor padded row_locks page_locks"
        ),
        f"""SELECT SCHEMA_NAME(o.schema_id), o.name, i.name, i.type, i.is_primary_key,
                   i.is_unique, i.is_unique_constraint, i.is_disabled, i.ignore_dup_key,
                   i.has_filter, CONVERT(char(64), HASHBYTES('SHA2_256',i.filter_definition),2),
                   i.fill_factor, i.is_padded, i.allow_row_locks, i.allow_page_locks
              FROM sys.objects o JOIN sys.indexes i ON i.object_id=o.object_id
             WHERE {_SCOPE} AND i.index_id>0 AND i.is_hypothetical=0""",
    ),
    "index_columns": (
        4,
        "column key_ordinal descending included partition_ordinal",
        f"""SELECT SCHEMA_NAME(o.schema_id), o.name, i.name, c.index_column_id,
                   COL_NAME(o.object_id,c.column_id), c.key_ordinal, c.is_descending_key,
                   c.is_included_column, c.partition_ordinal
              FROM sys.objects o JOIN sys.indexes i ON i.object_id=o.object_id
              JOIN sys.index_columns c ON c.object_id=i.object_id AND c.index_id=i.index_id
             WHERE {_SCOPE} AND i.index_id>0 AND i.is_hypothetical=0""",
    ),
    "foreign_keys": (
        3,
        "reference_schema reference_table on_delete on_update disabled untrusted not_for_replication",
        f"""SELECT SCHEMA_NAME(o.schema_id), OBJECT_NAME(o.parent_object_id), o.name,
                   OBJECT_SCHEMA_NAME(o.referenced_object_id), OBJECT_NAME(o.referenced_object_id),
                   o.delete_referential_action, o.update_referential_action, o.is_disabled,
                   o.is_not_trusted, o.is_not_for_replication
              FROM sys.foreign_keys o WHERE {_SCOPE}""",
    ),
    "foreign_key_columns": (
        4,
        "column references",
        f"""SELECT SCHEMA_NAME(o.schema_id), OBJECT_NAME(o.parent_object_id), o.name,
                   c.constraint_column_id, COL_NAME(c.parent_object_id, c.parent_column_id),
                   COL_NAME(c.referenced_object_id, c.referenced_column_id)
              FROM sys.foreign_keys o
              JOIN sys.foreign_key_columns c ON c.constraint_object_id=o.object_id WHERE {_SCOPE}""",
    ),
    "modules": (
        2,
        "ansi_nulls quoted_identifier schema_bound execute_as body_sha",
        f"""SELECT SCHEMA_NAME(o.schema_id), o.name, m.uses_ansi_nulls, m.uses_quoted_identifier,
                   m.is_schema_bound, CASE WHEN m.execute_as_principal_id=-2 THEN N'<OWNER>'
                                     ELSE USER_NAME(m.execute_as_principal_id) END,
                   CONVERT(char(64), HASHBYTES('SHA2_256',m.definition),2)
              FROM sys.objects o JOIN sys.sql_modules m ON m.object_id=o.object_id WHERE {_SCOPE}""",
    ),
    "triggers": (
        2,
        "disabled instead_of not_for_replication",
        f"""SELECT SCHEMA_NAME(o.schema_id), o.name, t.is_disabled, t.is_instead_of_trigger,
                   t.is_not_for_replication
              FROM sys.objects o JOIN sys.triggers t ON t.object_id=o.object_id WHERE {_SCOPE}""",
    ),
    "roles": (
        1,
        "owner",
        """SELECT name, USER_NAME(owning_principal_id)
             FROM sys.database_principals WHERE type='R' AND name LIKE N'focus[_]%'""",
    ),
    "role_inheritance": (
        2,
        "",
        """SELECT m.name, p.name
             FROM sys.database_role_members x
             JOIN sys.database_principals m ON m.principal_id=x.member_principal_id
             JOIN sys.database_principals p ON p.principal_id=x.role_principal_id
            WHERE m.type='R' AND (m.name LIKE N'focus[_]%' OR p.name LIKE N'focus[_]%')""",
    ),
    "permissions": (
        6,
        "state grantor",
        f"""SELECT CASE WHEN g.type='R' THEN g.name
                        ELSE CONVERT(char(64), HASHBYTES('SHA2_256',g.name),2) END,
                   p.class_desc,
                   CASE WHEN p.class=3 THEN SCHEMA_NAME(p.major_id)
                        ELSE COALESCE(SCHEMA_NAME(o.schema_id), N'') END,
                   CASE WHEN p.class IN (0,3) THEN N''
                        WHEN p.class=1 THEN o.name
                        ELSE CONVERT(nvarchar(20),p.major_id) END,
                   COALESCE(c.name, N''), p.permission_name, p.state,
                   CONVERT(char(64), HASHBYTES('SHA2_256', USER_NAME(p.grantor_principal_id)),2)
              FROM sys.database_permissions p
              JOIN sys.database_principals g ON g.principal_id=p.grantee_principal_id
              LEFT JOIN sys.objects o ON p.class=1 AND p.major_id=o.object_id
              LEFT JOIN sys.columns c ON c.object_id=o.object_id AND c.column_id=p.minor_id
             WHERE (g.type='R' AND g.name LIKE N'focus[_]%')
                OR SCHEMA_NAME(o.schema_id) IN {_SCHEMAS}
                OR (p.class=3 AND SCHEMA_NAME(p.major_id) IN {_SCHEMAS})""",
    ),
}

type Catalog = dict[str, dict[str, list]]


def _key(parts: tuple) -> str:
    # All generated schema components are simple identifiers. Retain injectivity
    # for unexpected names containing delimiters, spaces or control characters.
    components = []
    for part in parts:
        text = str(part)
        if text and not (text.isascii() and text.replace("_", "").isalnum()):
            text = "~" + sha256(text.encode()).hexdigest()
        components.append(text)
    return ".".join(components)


def capture(cursor) -> Catalog:
    """Read with installer visibility and return a canonical JSON-compatible catalog."""
    snapshot = {}
    try:
        cursor.execute("SELECT HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'VIEW DEFINITION')")
        if cursor.fetchone() != (1,):
            raise SqlError("SQL_PERMISSION_DENIED")
        for section, (width, fields, statement) in _QUERIES.items():
            cursor.execute(statement)
            entries = {}
            for row in cursor.fetchall():
                if len(row) != width + len(fields.split()) or None in row[:width]:
                    raise SqlError("SCHEMA_DRIFT")
                key = _key(row[:width])
                if key in entries or (section == "modules" and row[-1] is None):
                    raise SqlError("SCHEMA_DRIFT")
                entries[key] = list(row[width:])
            snapshot[section] = dict(sorted(entries.items()))
    except SqlError:
        raise
    except Exception as exc:  # noqa: BLE001 - sanitize DB-API error messages at the cursor boundary
        raise sql_error(exc) from None
    return snapshot


def compare(expected: Catalog, actual: Catalog) -> list[str]:
    """Return deterministic drift locations without returning SQL bodies or values."""
    if not isinstance(expected, dict) or not isinstance(actual, dict):
        return ["invalid catalog"]
    results = []
    for section, (_, fields, _) in _QUERIES.items():
        if section not in expected or section not in actual:
            results.append(f"missing section {section}")
            continue
        left, right = expected[section], actual[section]
        if not all(
            isinstance(section_data, dict) and all(isinstance(key, str) for key in section_data)
            for section_data in (left, right)
        ):
            results.append(f"invalid section {section}")
            continue
        for key in sorted(left.keys() | right.keys()):
            path = f"{section}/{key}"
            if key not in left:
                results.append(f"unexpected {path}")
            elif key not in right:
                results.append(f"missing {path}")
            elif not all(
                isinstance(values, list)
                and len(values) == len(fields.split())
                and all(type(value) in (str, int, bool, type(None)) for value in values)
                for values in (left[key], right[key])
            ):
                results.append(f"invalid shape {path}")
            else:
                for field, old, new in zip(fields.split(), left[key], right[key], strict=True):
                    if old != new or type(old) is not type(new):
                        results.append(f"changed {path}/{field}")
    if (expected.keys() | actual.keys()) - _QUERIES.keys():
        results.append("unknown section")
    return sorted(results)
