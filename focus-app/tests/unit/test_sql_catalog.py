"""Stage 04 local resolution. No credentials, driver or SQL server required."""

import json
from dataclasses import FrozenInstanceError
from hashlib import sha256
from pathlib import Path
from shutil import copytree

import pytest

from focus.data.catalog import Column, SqlCatalog
from focus.data.connection import SqlError

ROOT = Path(__file__).resolve().parents[2]
DISPOSITION = "focus.PlanJobDisposition"


@pytest.fixture(scope="module")
def catalog():
    return SqlCatalog(ROOT)


@pytest.mark.parametrize(
    "name",
    [
        "focus.Missing",
        "PlanJobDisposition",
        "FOCUS.PlanJobDisposition",
        "focus.PlanJobDisposition ",
        "[focus].[PlanJobDisposition]",
        "db.focus.PlanJobDisposition",
        "WEB_APP.FOCUS_FN_PlanJobDisposition",
        "focus.PlanJobDisposition AS p",
    ],
)
def test_object_allowlist_enforced(catalog, name):
    with pytest.raises(SqlError) as exc:
        catalog.resolve(name)
    assert exc.value.code == "OBJECT_NOT_ALLOWLISTED"


def test_catalog_and_placements_cover_all_generated_objects(catalog):
    allow = json.loads((ROOT / "schema/object_allowlist.json").read_bytes())
    assert catalog.tables == set(allow["tables"])
    assert catalog.app_tables == set(allow["app_tables"])
    assert catalog.programmability == allow["programmability"]
    assert catalog.spec_sha256 == allow["spec_sha256"]
    fallback = SqlCatalog(ROOT, "webapp_prefix")
    prefixes = {"focus": "FOCUS_FN_", "focus_stage": "FOCUS_STG_", "gridiron": "FOCUS_GR_"}
    for name in (*allow["tables"], *allow["programmability"]):
        schema, local = name.split(".")
        assert catalog.resolve(name) == f"[{schema}].[{local}]"
        if schema in prefixes:
            assert fallback.resolve(name) == f"[WEB_APP].[{prefixes[schema]}{local}]"
        else:
            assert fallback.resolve(name) == catalog.resolve(name)
    assert fallback.bulk_columns(DISPOSITION) == catalog.bulk_columns(DISPOSITION)
    with pytest.raises(SqlError) as exc:
        SqlCatalog(ROOT, "dbo")
    assert exc.value.code == "SQL_PLACEMENT_INVALID"


def test_sources_and_landing_are_readable_but_not_bulk_targets(catalog):
    assert catalog.resolve("WEB_APP.FOCUS_MASTER_TASK_LIST") == "[WEB_APP].[FOCUS_MASTER_TASK_LIST]"
    assert catalog.resolve("IE787.BERT_DAILY") == "[IE787].[BERT_DAILY]"
    assert catalog.resolve("focus_stage.ShiftRoster") == "[focus_stage].[ShiftRoster]"
    assert catalog.resolve("focus.vCurrentPlan") == "[focus].[vCurrentPlan]"
    assert catalog.resolve("focus.usp_RecordValidation") == "[focus].[usp_RecordValidation]"
    for name in (
        *catalog.source_tables,
        *catalog.landing_tables,
        *catalog.programmability,
        "focus.Fake",
    ):
        with pytest.raises(SqlError) as exc:
            catalog.bulk_columns(name)
        assert exc.value.code == "OBJECT_NOT_ALLOWLISTED"


def test_bulk_projection_preserves_input_order_and_exact_sql_types(catalog):
    assert catalog.bulk_columns(DISPOSITION) == (
        Column("PlanId", "varchar(80)", False),
        Column("JobId", "varchar(80)", False),
        Column("LineNumber", "int", False),
        Column("Soi", "varchar(40)", False),
        Column("Team", "nvarchar(80)", True),
        Column("Disposition", "varchar(20)", False),
        Column("ReasonCode", "varchar(64)", True),
        Column("ReasonDetail", "nvarchar(400)", True),
        Column("ReleaseUtc", "datetime2(6)", True),
    )
    selected = catalog.bulk_columns(DISPOSITION, iter(["Team", "LineNumber"]))
    assert [c.quoted for c in selected] == ["[Team]", "[LineNumber]"]
    assert catalog.bulk_columns("focus.Policy", ["CreatedAtUtc"])[0].has_default
    assert all(c.name != "OutboxId" for c in catalog.bulk_columns("focus.Outbox"))
    with pytest.raises(FrozenInstanceError):
        selected[0].sql_type = "int"
    with pytest.raises(TypeError):
        catalog.programmability["focus.Unknown"] = "VIEW"


@pytest.mark.parametrize(
    ("table", "columns"),
    [
        (DISPOSITION, []),
        (DISPOSITION, "JobId"),
        (DISPOSITION, ["JobId", "JobId"]),
        (DISPOSITION, ["jobid"]),
        (DISPOSITION, ["[JobId]"]),
        (DISPOSITION, ["JobId AS id"]),
        (DISPOSITION, ["JobId", "JobId, LineNumber"]),
        (DISPOSITION, ["focus.PlanJobDisposition.JobId"]),
        (DISPOSITION, ["ApprovalRef"]),
        (DISPOSITION, [None]),
        ("focus.Outbox", ["OutboxId"]),
    ],
)
def test_column_authority_is_bound_to_one_table(catalog, table, columns):
    with pytest.raises(SqlError) as exc:
        catalog.bulk_columns(table, columns)
    assert exc.value.code == "COLUMN_NOT_ALLOWLISTED"


@pytest.mark.parametrize(
    "sql_type", [None, "float", "datetime", "int NULL", "nvarchar(5000)", "char(max)", "decimal(5,6)"]
)
def test_invalid_bulk_type_rejected(sql_type):
    with pytest.raises(SqlError) as exc:
        Column("Field", sql_type, True)
    assert exc.value.code == "SCHEMA_DRIFT"


@pytest.mark.parametrize("fault", ["stale_sha", "misclassified", "object", "column", "type"])
def test_local_schema_drift_blocks_resolution(tmp_path, fault):
    schema = copytree(ROOT / "schema", tmp_path / "schema")
    manifest = schema / "object_allowlist.json"
    doc = json.loads(manifest.read_bytes())
    if fault == "stale_sha":
        doc["spec_sha256"] = "0" * 64
    elif fault == "misclassified":
        doc["app_tables"].append(doc["source_tables"].pop())
    elif fault == "object":
        doc["programmability"]["focus.vCurrentPlan AS p"] = "VIEW"
    else:
        path = schema / "tables/09_focus_publication.yaml"
        replacement = "Plan.Id varchar(80)" if fault == "column" else "PlanId nvarchar(9000)"
        raw = path.read_bytes()
        patched = raw.replace(b"PlanId varchar(80)", replacement.encode(), 1)
        assert patched != raw
        path.write_bytes(patched)
        # Recompute the hash so validation also exercises the column parser.
        files = [schema / "focus_schema.yaml", *sorted((schema / "tables").glob("*.yaml"))]
        doc["spec_sha256"] = sha256(b"\n".join(p.read_bytes() for p in files)).hexdigest()
    manifest.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(SqlError) as exc:
        SqlCatalog(tmp_path)
    assert exc.value.code == "SCHEMA_DRIFT"
