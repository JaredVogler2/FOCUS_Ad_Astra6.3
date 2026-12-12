"""Disposable SQL Server permission rehearsal for A89 and the grant side of A98.

Use a fresh, dedicated, non-autocommit connection from the synthetic runner.
Never installs grants. Temporary principals and role memberships are rolled back.
"""

import json
import re
from contextlib import closing
from pathlib import Path

import yaml

from focus.data.catalog import SqlCatalog
from tools import schema_tool

_WEB = ("focus_app_reader", "focus_app_command")
_ACCEPT = "focus.usp_AcceptPlan"
_FINALIZE = "focus.usp_FinalizePlanAcceptance"
_USER = "focus_rehearsal_"
_GRANT = re.compile(
    r"GRANT (SELECT|INSERT|UPDATE|DELETE|EXECUTE) ON \[(\w+)\]\.\[(\w+)\]"
    r"(?: \((\[\w+\](?:, \[\w+\])*)\))? TO \[(focus_[a-z_]+)\];"
)
# (qualified object, permission, column or empty string for object-level grants)
type Permission = tuple[str, str, str]
type Grants = dict[str, set[Permission]]


def _matrix(root: Path) -> tuple[SqlCatalog, Grants, list[Permission]]:
    """Reuse the generator's expansion of role patterns and column exclusions."""
    if root.resolve() != schema_tool.ROOT:
        raise ValueError("Use the application root containing this schema generator")
    catalog = SqlCatalog(root)
    _, tables = schema_tool.load_spec()
    sql, warnings = schema_tool.render_grants(tables, catalog.spec_sha256)
    if warnings or sql != schema_tool.GRANTS_FILE.read_text(encoding="utf-8"):
        raise RuntimeError("Generated grants are stale or incomplete")
    roles = yaml.safe_load(schema_tool.ROLES.read_bytes())["roles"]
    if not roles or any(not re.fullmatch(r"focus_[a-z_]+", role) for role in roles):
        raise RuntimeError("Invalid role name in schema/roles.yaml")
    grants: Grants = {role: set() for role in sorted(roles)}
    limited = set()
    for line in sql.splitlines():
        if not line.startswith("GRANT "):
            continue
        match = _GRANT.fullmatch(line)
        if not match:
            raise RuntimeError("Unsupported generated permission")
        verb, schema, name, columns, role = match.groups()
        obj = f"{schema}.{name}"
        catalog.resolve(obj)
        if columns:
            limited.add((obj, verb))
            grants[role].update((obj, verb, col) for col in re.findall(r"\[(\w+)\]", columns))
        else:
            grants[role].add((obj, verb, ""))

    # Check individual columns where the YAML requires partial access. Object
    # grants alone are ambiguous when SQL Server grants only some columns.
    checks = set()
    for table in tables:
        for verb in ("SELECT", "INSERT", "UPDATE", "DELETE", "ALTER"):
            if (table.fq, verb) in limited:
                checks.update((table.fq, verb, col.name) for col in table.columns)
            else:
                checks.add((table.fq, verb, ""))
    for obj, kind in catalog.programmability.items():
        if kind != "TRIGGER":
            checks.add((obj, "SELECT" if kind == "VIEW" else "EXECUTE", ""))
    for obj in (_ACCEPT, _FINALIZE):
        if {r for r, perms in grants.items() if (obj, "EXECUTE", "") in perms} != {"focus_signer"}:
            raise RuntimeError(f"Acceptance must be signer-only on {obj}")
    return catalog, grants, sorted(checks)


def _check_direct(cursor, grants: Grants) -> int:
    # Compare *all* direct entries, including unexpected schema/database
    # grants, DENYs, REVOKEs, or grants with grant option.
    cursor.execute("""
        SELECT r.name, COALESCE(SCHEMA_NAME(o.schema_id) + '.' + o.name,
                                p.class_desc COLLATE DATABASE_DEFAULT),
               p.permission_name, ISNULL(c.name, ''), p.state
        FROM sys.database_permissions AS p
        JOIN sys.database_principals AS r ON r.principal_id = p.grantee_principal_id
        LEFT JOIN sys.objects AS o ON p.class = 1 AND p.major_id = o.object_id
        LEFT JOIN sys.columns AS c ON c.object_id = o.object_id AND c.column_id = p.minor_id
        WHERE r.type = 'R' AND r.name LIKE 'focus[_]%'
    """)
    actual = set(cursor.fetchall())
    expected = {(role, *perm, "G") for role, perms in grants.items() for perm in perms}
    if actual != expected:
        raise RuntimeError(
            f"Direct grant drift: missing {sorted(expected - actual)[:5]}, "
            f"unexpected {sorted(actual - expected)[:5]}"
        )
    return len(actual)


# The caller binds all object names as JSON data. A securable invisible to a
# role may yield NULL. Check every name as dbo first, before counting denials.
_EFFECTIVE = """
    SELECT CASE WHEN x.col = '' THEN HAS_PERMS_BY_NAME(x.obj, 'OBJECT', x.verb)
           ELSE HAS_PERMS_BY_NAME(x.obj, 'OBJECT', x.verb, x.col, 'COLUMN') END
    FROM OPENJSON(%s) AS j
    CROSS APPLY (VALUES (
        JSON_VALUE(j.value, '$[0]'), JSON_VALUE(j.value, '$[1]'), JSON_VALUE(j.value, '$[2]')
    )) AS x(obj, verb, col) ORDER BY CONVERT(int, j.[key])
"""


def _compare(profile, checks, rows, expected):
    allowed = 0
    for key, (actual,) in zip(checks, rows, strict=True):
        obj, verb, _ = key
        want = key in expected or (obj, verb, "") in expected
        if (actual == 1) != want:
            raise RuntimeError(f"{profile}: {key} expected {int(want)}, got {actual}")
        allowed += want
    if not 0 < allowed < len(checks):
        raise RuntimeError(f"Missing positive or negative coverage for {profile}")
    return {"allowed": allowed, "denied": len(checks) - allowed}


def _deny_web(cursor, catalog):
    # Exercise both procedures as the actual pair of web roles. NULL arguments
    # are deliberately unusable. Only permission denial (229) is evidence.
    denied = {}
    for proc, count in ((_ACCEPT, 17), (_FINALIZE, 4)):
        args = ", ".join(["NULL"] * count)
        cursor.execute(f"""
            BEGIN TRY
                EXEC {catalog.resolve(proc)} {args};
                SELECT 0;
            END TRY
            BEGIN CATCH
                SELECT ERROR_NUMBER();
            END CATCH
        """)
        code = cursor.fetchone()[0]
        if code != 229:
            raise RuntimeError(f"Web principal {proc} expected SQL denial 229, got {code}")
        denied[proc] = code
    return denied


def _signer_gaps(perms):
    """Keep reviewed policy conflicts distinct from installed YAML parity."""
    issues = {}
    if ("focus.usp_ReadPlanStage", "EXECUTE", "") in perms:
        issues["P04-12"] = "Signer has EXECUTE on focus.usp_ReadPlanStage"
    needed = (
        "PlanAssignment",
        "PlanCrewMember",
        "PlanDuty",
        "PlanJobDisposition",
        "PlanAircraftOutcome",
        "CommitmentResult",
        "PlanProjectionManifest",
    )
    missing = [f"focus.{obj}" for obj in needed if (f"focus.{obj}", "SELECT", "") not in perms]
    if missing:
        issues["Q03-04"] = {"missing_recovery_select": missing}
    return issues


def check_roles(conn, root: Path) -> dict:
    """Compare the installed matrix and exercise each role on a disposable DB."""
    catalog, grants, checks = _matrix(root)
    profiles = {role: (role,) for role in grants}
    profiles["web"] = _WEB
    report = {"role_count": len(grants), "profiles": {}}
    payload = json.dumps(checks, separators=(",", ":"))
    with closing(conn.cursor()) as cursor:
        cursor.execute("SELECT DB_NAME(), USER_NAME(), @@TRANCOUNT, XACT_STATE()")
        name, user, depth, state = cursor.fetchone()
        if name not in {"FOCUS_VERIFY", "FOCUS_REVIEW_3B9E694"} or (user, depth, state) != (
            "dbo",
            1,
            1,
        ):
            raise RuntimeError("A fresh transaction on a disposable test database is required")
        try:
            report["direct_grants"] = _check_direct(cursor, grants)
            cursor.execute(_EFFECTIVE, (payload,))
            for key, (granted,) in zip(checks, cursor.fetchall(), strict=True):
                if granted != 1:
                    raise RuntimeError(f"Installer cannot verify {key}: got {granted}")
            for index, (profile, memberships) in enumerate(profiles.items()):
                principal = f"{_USER}{index}"
                cursor.execute(f"CREATE USER [{principal}] WITHOUT LOGIN")
                for role in memberships:
                    cursor.execute(f"ALTER ROLE [{role}] ADD MEMBER [{principal}]")
                cursor.execute("EXECUTE AS USER = %s", (principal,))
                try:
                    cursor.execute(
                        "SELECT USER_NAME(), IS_MEMBER('db_owner'), "
                        "HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'CREATE TABLE')"
                    )
                    if cursor.fetchone() != (principal, 0, 0):
                        raise RuntimeError(f"Unexpected identity or DDL privilege for {profile}")
                    cursor.execute(_EFFECTIVE, (payload,))
                    expected = set().union(*(grants[role] for role in memberships))
                    report["profiles"][profile] = _compare(profile, checks, cursor.fetchall(), expected)
                    if profile == "web":
                        report["web_denials"] = _deny_web(cursor, catalog)
                finally:
                    cursor.execute("REVERT")
        finally:
            conn.rollback()
        cursor.execute(
            "SELECT COUNT(*) FROM sys.database_principals WHERE name LIKE 'focus[_]rehearsal[_]%'"
        )
        report["probe_users_after_rollback"] = cursor.fetchone()[0]
        if report["probe_users_after_rollback"]:
            raise RuntimeError("Rehearsal users remain after rollback")
    report["signer_policy_gaps"] = _signer_gaps(grants["focus_signer"])
    return report
