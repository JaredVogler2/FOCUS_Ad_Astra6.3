"""Stage 05 contracts. Exercise the installed authorities, including the two rate views."""

import re
import subprocess
import sys
from collections import Counter
from dataclasses import FrozenInstanceError
from pathlib import Path
from shutil import copytree

import pytest
import yaml

from focus.data.catalog import SqlCatalog
from focus.data.connection import SqlError
from focus.data.registry import (
    REGISTRY,
    load_columns,
    load_registry,
    observation_feeds,
    planning_datasets,
    required_datasets,
)
from focus.policy import load_policy

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "schema"


def test_registry_generated_from_yaml():
    contracts = load_columns(SCHEMA)
    assert Counter(name.partition(".")[0] for name in contracts) == {
        "WEB_APP": 28,
        "IE787": 3,
        "focus_stage": 24,
    }
    catalog = SqlCatalog(ROOT)
    assert set(contracts) == catalog.source_tables | catalog.landing_tables
    assert Counter(s.layer for s in REGISTRY.values()) == {
        "SOURCE": 30,
        "LANDING": 15,
        "DERIVED": 1,
        "FEED": 8,
    }
    assert len(planning_datasets()) == 46
    assert len(observation_feeds()) == 8
    assert len(required_datasets()) == 11
    assert tuple(REGISTRY.values()) == planning_datasets() + observation_feeds()
    assert sum(s.required_for_evaluation for s in observation_feeds()) == 5
    assert not any(s.required for s in observation_feeds())
    assert len({s.source_object for s in REGISTRY.values()}) == 54
    for name, spec in REGISTRY.items():
        assert spec.name == name
        assert catalog.resolve(spec.source_object)
        columns = contracts.get(spec.source_object, spec.columns)
        assert columns == spec.columns
        all_fields = {col.name: col for col in columns}
        assert tuple(spec.physical) == tuple(spec.types) == tuple(spec.nullable) == spec.projection
        assert set(spec.physical.values()).isdisjoint(spec.not_projected)
        assert set(spec.physical.values()).union(spec.not_projected) == set(all_fields)
        for key, physical in spec.physical.items():
            assert spec.types[key] == all_fields[physical].sql_type
            assert spec.nullable[key] is all_fields[physical].nullable
        assert spec.order_by[: len(spec.key_columns)] == spec.key_columns
        if spec.layer == "SOURCE":
            assert set(spec.order_by) == set(spec.projection)
        if spec.feed_kind == "EVENT":
            assert spec.cutoff_column == "OBSERVED_AT_UTC"
            assert spec.revision_key not in spec.key_columns
            assert (spec.revision_key is not None) == ("SourceRevision" in all_fields)


def test_projection_case_order_filters_and_restricted_columns():
    master = REGISTRY["master_task_list"]
    assert master.source_filter_sql == "WIP_LINES_CTE"
    assert master.key_columns == ("LINE_NUMBER", "SHOP_ORDER_IDENTIFIER")
    assert master.projection[3:5] == ("SHOP_ORDER_STATUS", "TEAM")
    assert master.capabilities == frozenset({"inventory"})
    assert REGISTRY["attendance_shift"].cutoff_column == "LOAD_TIMESTAMP"
    assert REGISTRY["work_progress"].cutoff_column == "AS_OF_UTC"
    assert REGISTRY["scope_receipt"].order_by == ("RowOrdinal",)
    assert REGISTRY["scope_receipt"].feed_kind == "SNAPSHOT"
    assert {s.name for s in REGISTRY.values() if s.source_filter_sql == "IS_ACTIVE = 1"} == {
        "cday_op_plan",
        "cs_windows",
    }
    assert {"MECHANIC", "DESCRIPTION", "MISSING_CERTS"} <= set(
        REGISTRY["cert_eligibility_matrix"].not_projected
    )
    assert "BUS_PARTNER_NAME" in REGISTRY["etracs_active"].not_projected
    assert "SelectorKey" in REGISTRY["econ_term"].not_projected
    assert REGISTRY["mechanic_certs"].types["SNAPSHOT_TS"] == "datetime"
    assert REGISTRY["econ_aircraft_mapping"].types["SourceStart"] == "datetimeoffset(6)"
    policy = load_policy(ROOT, "rebuild-v1")
    assert {s.freshness_key for s in REGISTRY.values() if s.freshness_key} == set(
        policy.map("admission.max_source_age_hours")
    )


def test_projection_aliases_from_landing_notes():
    for table in yaml.safe_load((SCHEMA / "tables/02_landing_supplemental_feeds.yaml").read_text())[
        "tables"
    ]:
        if table["name"] == "focus_stage.ProducerReceipt":
            continue
        spec = next(s for s in REGISTRY.values() if s.source_object == table["name"])
        labels = table["notes"][0].split("—", 1)[1]
        canonical = tuple(re.findall(r"\b[A-Z][A-Z0-9_]*\b", labels))
        assert canonical == spec.projection
        assert tuple(spec.physical[k] for k in spec.key_columns if k != "RowOrdinal") == tuple(
            k for k in table["pk"] if k not in {"BatchId", "RowOrdinal", "SourceRevision"}
        )
    assert REGISTRY["part_events"].physical["EVENT"] == "EventKind"
    assert REGISTRY["shift_roster"].physical["EFFECTIVE_TO"] == "EffectiveToDate"
    assert REGISTRY["disruption_claims"].physical["STATUS"] == "ClaimStatus"
    assert REGISTRY["lifecycle_events"].physical["KIND"] == "EventKind"
    assert REGISTRY["lifecycle_events"].physical["SEGMENTS"] == "SegmentsJson"
    assert REGISTRY["availability_exceptions"].projection[-4:] == (
        "EXCEPTION_KEY",
        "SOURCE_REVISION",
        "LOCAL_TIME_ZONE",
        "IS_VOIDED",
    )


def test_derived_and_active_views_use_schema_types_and_view_order():
    derived = REGISTRY["team_inference"]
    proc = (ROOT / "sql/programmability/07_workforce_eligibility.sql").read_text()
    readback = (
        proc.split("-- 8. Readback:", 1)[1]
        .split("SELECT ", 1)[1]
        .split("FROM focus.TeamInference", 1)[0]
    )
    assert derived.projection == tuple(v.strip().removeprefix("t.") for v in readback.split(","))
    assert derived.key_columns == ("PersonKey",)
    assert set(derived.not_projected) == {"SourceRunId", "EvidencePayload", "CreatedAtUtc"}
    assert derived.layer == "DERIVED"
    assert {x.name for x in REGISTRY.values() if x.filter_scope} == {
        "econ_rate_table",
        "econ_customer_operator",
    }
    views = (ROOT / "sql/programmability/12_economics.sql").read_text()
    for spec in REGISTRY.values():
        if not spec.filter_scope:
            continue
        selected = (
            views.split("CREATE OR ALTER VIEW " + spec.source_object + "\n", 1)[1]
            .split("SELECT ", 1)[1]
            .split("FROM ", 1)[0]
        )
        assert (
            tuple(token.strip().split()[-1].split(".")[-1] for token in selected.split(","))
            == spec.projection
        )
        assert "RateTableId" not in spec.key_columns
    assert REGISTRY["econ_rate_table"].types["HeadVersion"] == "bigint"
    assert REGISTRY["econ_rate_table"].types["DailyRate"] == "decimal(19,4)"


def test_yaml_projection_key_and_type_changes_follow_authority(tmp_path):
    copytree(SCHEMA / "tables", tmp_path / "tables")
    company = tmp_path / "tables/01_source_web_app.yaml"
    landing = tmp_path / "tables/02_landing_supplemental_feeds.yaml"
    company.write_text(
        company.read_text()
        .replace("TOTAL_MECHANICS int ", "TOTAL_MECHANICS decimal(9,2) ", 1)
        .replace("pk: [JOB_NUMBER, LINE_NUMBER]", "pk: [LINE_NUMBER, JOB_NUMBER]", 1)
    )
    landing.write_text(
        landing.read_text().replace(
            "SITE, PROGRAM, SCOPE_BASIS", "PROGRAM ← Program, SITE ← Site, SCOPE_BASIS", 1
        )
    )
    alternate = load_registry(tmp_path)
    assert alternate["flow_budget"].types["TOTAL_MECHANICS"] == "decimal(9,2)"
    assert alternate["flow_budget"].key_columns == REGISTRY["flow_budget"].key_columns[::-1]
    assert alternate["scope_receipt"].projection[:2] == ("PROGRAM", "SITE")
    assert REGISTRY["flow_budget"].types["TOTAL_MECHANICS"] == "int"
    landing.write_text(landing.read_text().replace("PROGRAM ← Program", "PROGRAM ← Site", 1))
    with pytest.raises(SqlError, match="SCHEMA_DRIFT"):
        load_registry(tmp_path)


def test_unknown_or_missing_contract_fails_closed(tmp_path):
    with pytest.raises(SqlError, match="SCHEMA_DRIFT"):
        load_registry(tmp_path)
    copytree(SCHEMA / "tables", tmp_path / "tables")
    company = tmp_path / "tables/01_source_web_app.yaml"
    company.write_text(company.read_text().replace("TOTAL_MECHANICS int ", "TOTAL_CHANGED int ", 1))
    with pytest.raises(SqlError, match="SCHEMA_DRIFT"):
        load_registry(tmp_path)


def test_registry_read_only_and_no_eager_loading():
    with pytest.raises(FrozenInstanceError):
        REGISTRY["flow_budget"].required = False
    with pytest.raises(TypeError):
        REGISTRY["flow_budget"].types["TOTAL_MECHANICS"] = "bigint"
    with pytest.raises(TypeError):
        REGISTRY["extra"] = REGISTRY["flow_budget"]
    program = "from focus.data.registry import _default; assert _default.cache_info().currsize==0"
    subprocess.run([sys.executable, "-c", program], cwd=ROOT, check=True)
