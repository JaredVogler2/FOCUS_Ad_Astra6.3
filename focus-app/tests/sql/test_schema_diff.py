"""Catalog inspection is independent of the scheduler, application rows and fixture identities."""

import gzip
import json
import os
from copy import deepcopy
from hashlib import sha256
from importlib import import_module
from pathlib import Path

import pytest

from focus import migrations
from focus.codec import canonical_bytes, strict_loads
from focus.data import schema_diff
from focus.data.catalog import SqlCatalog
from focus.data.connection import SqlError
from focus.data.rollback import rollback_empty

ROOT = Path(__file__).resolve().parents[2]


class MetadataCursor:
    """A scripted DB-API cursor with only metadata permissions and no application data."""

    def __init__(self, rows, permission=1):
        self.permission = permission
        self.rows = rows
        self.queries = {sql: key for key, (_, _, sql) in schema_diff._QUERIES.items()}

    def execute(self, statement):
        assert statement.startswith("SELECT ")
        if "HAS_PERMS_BY_NAME" in statement:
            self.section = "permission check"
        else:
            assert "FROM sys." in statement
            self.section = self.queries[statement]

    def fetchone(self):
        assert self.section == "permission check"
        return (self.permission,)

    def fetchall(self):
        return self.rows.get(self.section, [])


def test_round_trip_stable_independent_of_row_order():
    rows = {
        "schemas": [("gridiron", "dbo"), ("focus", "dbo")],
        "permissions": [
            ("focus_source_worker", "OBJECT_OR_COLUMN", "WEB_APP", "Src", "", "SELECT", "G", "xyz")
        ],
        "index_columns": [("focus", "Policy", "PK", 1, "PolicyId", 1, False, False, 0)],
    }
    a = schema_diff.capture(MetadataCursor(rows))
    rows["schemas"].reverse()
    b = schema_diff.capture(MetadataCursor(rows))
    assert canonical_bytes(a) == canonical_bytes(b)
    assert list(a["schemas"]) == ["focus", "gridiron"]
    assert a["index_columns"]["focus.Policy.PK.1"] == ["PolicyId", 1, False, False, 0]
    assert a["permissions"]["focus_source_worker.OBJECT_OR_COLUMN.WEB_APP.Src..SELECT"] == ["G", "xyz"]
    assert schema_diff.compare(json.loads(canonical_bytes(a)), b) == []


def test_sanitized_drift_diagnostics_and_injective_keys():
    left = schema_diff.capture(
        MetadataCursor(
            {
                "modules": [("focus", "process", True, True, False, None, "old")],
                "foreign_key_columns": [("focus", "Child", "FK", 1, "PlanId", "PlanId")],
                "roles": [("focus_source_worker", "dbo")],
            }
        )
    )
    right = deepcopy(left)
    right["modules"]["focus.process"][-1] = "secret"
    right["foreign_key_columns"]["focus.Child.FK.1"][-1] = "secret"
    right["permissions"]["public.SCHEMA.focus...SELECT"] = ["G", "secret"]
    right["roles"].clear()
    assert schema_diff.compare(left, right) == [
        "changed foreign_key_columns/focus.Child.FK.1/references",
        "changed modules/focus.process/body_sha",
        "missing roles/focus_source_worker",
        "unexpected permissions/public.SCHEMA.focus...SELECT",
    ]
    a = schema_diff._key(("focus", "Table.Column", "segment\nfoo"))
    b = schema_diff._key(("focus", "Table", "Column.segment\nfoo"))
    assert a != b and "foo" not in a + b


@pytest.mark.parametrize("section", schema_diff._QUERIES)
def test_change_and_missing_section_are_visible(section):
    width, fields, _ = schema_diff._QUERIES[section]
    row = ("component",) * width + ("before",) * len(fields.split())
    expected = schema_diff.capture(MetadataCursor({section: [row]}))
    changed = deepcopy(expected)
    key = next(iter(expected[section]))
    if fields:
        changed[section][key][0] = "after"
        assert schema_diff.compare(expected, changed) == [
            f"changed {section}/{key}/{fields.split()[0]}"
        ]
    else:
        changed[section].clear()
        assert schema_diff.compare(expected, changed) == [f"missing {section}/{key}"]
    del changed[section]
    assert schema_diff.compare(expected, changed) == [f"missing section {section}"]


@pytest.mark.parametrize(
    "rows",
    [
        {"roles": [("focus_source_worker", "dbo"), ("focus_source_worker", "other")]},
        {"schemas": [("focus",)]},
        {"modules": [("focus", "Encrypted", True, True, True, None, None)]},
        {"indexes": [("focus", "tab", None) + (0,) * 12]},
    ],
)
def test_fail_closed_when_not_all_metadata_can_be_captured(rows):
    with pytest.raises(SqlError, match="SCHEMA_DRIFT"):
        schema_diff.capture(MetadataCursor(rows))


@pytest.mark.parametrize("permission", [0, None])
def test_permission_failure_is_not_an_empty_schema(permission):
    with pytest.raises(SqlError, match="SQL_PERMISSION_DENIED"):
        schema_diff.capture(MetadataCursor({}, permission))


def test_error_payload_is_not_returned():
    class Fault(MetadataCursor):
        def execute(self, statement):
            raise RuntimeError(229, "secret")

    with pytest.raises(SqlError, match="SQL_PERMISSION_DENIED") as err:
        schema_diff.capture(Fault({}))
    assert "secret" not in str(err.value)


def test_reject_partial_or_malformed_catalog_metadata():
    state = schema_diff.capture(MetadataCursor({"schemas": [("focus", "dbo")]}))
    assert schema_diff.compare([], state)
    for invalid in (None, [], 1, {"focus": "dbo"}, {"focus": [["dbo"]]}, {"focus": [None, None]}):
        changed = {**state, "schemas": invalid}
        assert schema_diff.compare(state, changed)
    assert schema_diff.compare(state, {**state, "unexpected": {}})


@pytest.fixture(scope="module")
def reference():
    data = gzip.decompress((ROOT / "schema/sql2022_catalog.json.gz").read_bytes())
    doc = strict_loads(data)
    assert canonical_bytes(doc) == data
    return doc


def _assert_declared_objects_and_grants(state):
    roles = import_module("evidence.04.check_roles")
    catalog, grants, _ = roles._matrix(ROOT)
    assert set(state["tables"]) == (catalog.app_tables | catalog.landing_tables)
    assert set(state["modules"]) == set(catalog.programmability)
    assert set(state["triggers"]) == {
        key for key, kind in catalog.programmability.items() if kind == "TRIGGER"
    }
    assert set(state["roles"]) == set(grants)
    expected = {
        f"{role}.OBJECT_OR_COLUMN.{obj}.{col}.{verb}"
        for role, perms in grants.items()
        for obj, verb, col in perms
    }
    assert set(state["permissions"]) == expected
    assert all(values[0] == "G" for values in state["permissions"].values())
    assert not state["role_inheritance"]


def test_reference_matches_compiled_migration_and_generated_role_matrix(reference):
    from focus.duration_migration import current_catalog

    baseline = migrations.build_baseline(ROOT)
    assert reference["script_sha256"] == baseline.sha
    state = reference["catalog"]
    assert schema_diff.compare(state, state) == []
    # The independent v1 capture predates the v5 incumbent grants. Compare
    # today's role matrix with the catalog derived from that exact capture.
    _assert_declared_objects_and_grants(current_catalog(ROOT, baseline))
    # SQL Server 2022 stores CREATE OR ALTER as CREATE followed by three
    # spaces. Preserve comments and leading/trailing whitespace, too.
    normalized = {
        sha256(batch.decode().replace("CREATE OR ALTER", "CREATE  ", 1).encode("utf-16le"))
        .hexdigest()
        .upper()
        for batch in migrations.split_on_go(baseline.script)
    }
    assert {values[-1] for values in state["modules"].values()} <= normalized


if os.environ.get("FOCUS_CONTRACT_SQL") == "1":

    def test_sql_objects_and_column_grants_match_checked_schema(_disposable, reference):
        with _disposable.transaction() as cursor:
            state = schema_diff.capture(cursor)
        _assert_declared_objects_and_grants(state)
        from focus.duration_migration import current_catalog

        updated = current_catalog(ROOT, migrations.build_baseline(ROOT))
        assert not schema_diff.compare(updated, state)
        with _disposable.transaction() as cursor:
            assert not schema_diff.compare(state, schema_diff.capture(cursor))


class RollbackCursor:
    def __init__(self, *, active=(1, 1), versions=(1,), members=0, occupied=None):
        self.active = active
        self.versions = versions
        self.members = members
        self.occupied = occupied
        self.locked = []
        self.ddl = []

    def execute(self, sql):
        self.sql = sql.strip()
        if "TABLOCKX,HOLDLOCK" in sql:
            self.locked.append(sql.split("FROM ")[1].split(" WITH ")[0])
        if not self.sql.startswith("SELECT"):
            self.ddl.append(self.sql)

    def fetchone(self):
        if "XACT_STATE()" in self.sql:
            return self.active
        if "sys.database_role_members" in self.sql:
            return (self.members,)
        assert "TABLOCKX,HOLDLOCK" in self.sql
        return (1,) if self.locked[-1] == self.occupied else None

    def fetchall(self):
        assert "SchemaVersion" in self.sql and "TABLOCKX,HOLDLOCK" in self.sql
        return [(v,) for v in self.versions]


@pytest.mark.parametrize(
    ("kw", "failure"),
    [
        ({"active": (0, 0)}, "ROLLBACK_TRANSACTION_REQUIRED"),
        ({"active": (-1, 1)}, "ROLLBACK_TRANSACTION_REQUIRED"),
        ({"versions": ()}, "ROLLBACK_VERSION"),
        ({"versions": (1, 2)}, "ROLLBACK_VERSION"),
        ({"members": 1}, "ROLLBACK_ROLE_MEMBERS"),
        ({"occupied": "[focus_stage].[ProducerReceipt]"}, "ROLLBACK_NONEMPTY"),
        ({"occupied": "[gridiron].[Week]"}, "ROLLBACK_NONEMPTY"),
    ],
)
def test_rollback_refuses_before_first_ddl(reference, kw, failure):
    cursor = RollbackCursor(**kw)
    with pytest.raises(ValueError, match=failure):
        rollback_empty(cursor, reference["catalog"])
    assert not cursor.ddl


@pytest.mark.parametrize(
    ("section", "extra"),
    [
        ("roles", "db_owner"),
        ("tables", "WEB_APP.FOCUS_MASTER_TASK_LIST"),
        ("schemas", "IE787"),
        ("modules", "dbo.userProcedure"),
        ("foreign_keys", "focus.Policy.FK_bad]"),
        ("foreign_keys", "WEB_APP.test.FK_test"),
    ],
)
def test_rollback_never_emits_sql_for_unapproved_identifiers(reference, section, extra):
    cursor = RollbackCursor()
    expected = deepcopy(reference["catalog"])
    expected[section][extra] = []
    with pytest.raises(ValueError, match="SCHEMA_DRIFT"):
        rollback_empty(cursor, expected)
    assert not cursor.ddl and not cursor.locked


def test_empty_rollback_order_and_lock_scope(reference):
    expected = reference["catalog"]
    catalog = SqlCatalog(ROOT)
    cursor = RollbackCursor()
    rollback_empty(cursor, expected)
    assert set(cursor.locked) == {catalog.resolve(k) for k in expected["tables"]}
    assert all("WEB_APP" not in x and "IE787" not in x for x in cursor.ddl)
    order = [
        "DROP TRIGGER",
        "DROP VIEW",
        "DROP PROCEDURE",
        "DROP FUNCTION",
        "ALTER TABLE",
        "DROP TABLE",
        "DROP ROLE",
        "DROP SCHEMA",
    ]
    ranks = [order.index(" ".join(x.split()[:2])) for x in cursor.ddl]
    assert sorted(ranks) == ranks and set(ranks) == set(range(len(order)))
    assert ranks.count(4) == len(expected["foreign_keys"])
    assert ranks.count(5) == len(expected["tables"])
    assert cursor.ddl[ranks.index(6) - 1] == "DROP TABLE [focus].[SchemaVersion]"
    assert len(cursor.ddl) == len(set(cursor.ddl))
