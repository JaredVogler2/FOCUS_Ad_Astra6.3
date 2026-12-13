"""Stage 05, source reference §§3–4 and P05-01/02.

Only WEB_APP and active-view select lists live here. Physical column types,
keys and landing projections come from the checked-in schema. Reading a
specification never opens a database or loads a driver.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import Literal

from focus.data.catalog import Column, source_columns
from focus.data.connection import SqlError

type Layer = Literal["SOURCE", "LANDING", "DERIVED", "FEED"]
type FeedKind = Literal["SNAPSHOT", "EVENT"]


@dataclass(frozen=True, slots=True)
class DatasetSpec:
    name: str
    layer: Layer
    source_object: str
    projection: tuple[str, ...]
    not_projected: tuple[str, ...]
    key_columns: tuple[str, ...]
    required: bool
    capabilities: frozenset[str]
    cutoff_column: str | None
    row_clock_column: str | None
    freshness_key: str | None
    feed_kind: FeedKind | None
    source_filter_sql: str | None
    order_by: tuple[str, ...]
    revision_key: str | None
    physical: Mapping[str, str] = field(repr=False, hash=False)
    types: Mapping[str, str] = field(repr=False, hash=False)
    nullable: Mapping[str, bool] = field(repr=False, hash=False)
    columns: tuple[Column, ...] = field(repr=False)
    filter_scope: bool = False
    timezone: str | None = None
    required_for_evaluation: bool = False


# §3 order is also the capture order. The flags concern the planning run;
# required evaluator feeds do not reject an otherwise valid data cut.
_CAPABILITIES = {
    "master_task_list": "inventory",
    "scope_receipt": "inventory",
    "pnet_dag": "forecast executable",
    "neo_graph_rework": "forecast executable",
    "rework_classification": "forecast executable",
    "flow_budget": "forecast executable",
    "work_progress": "forecast executable",
    "cday_op_plan": "forecast executable",
    "cs_windows": "forecast executable",
    "buyoff_plan": "forecast executable",
    "inspection_counts": "forecast",
    "inspection_standards": "forecast executable",
    "inspection_holds": "forecast executable",
    "etracs_active": "forecast executable",
    "etracs_history": "",
    "part_events": "executable",
    "clock_observations": "duration",
    "duration_episodes": "duration",
    "actual_labor": "",
    "labor_shift": "",
    "econ_mapping_revision": "economics",
    "econ_aircraft_mapping": "economics",
    "econ_scenario": "economics",
    "econ_contract_assignment": "economics",
    "econ_term": "economics",
    "econ_original_sale_basis": "economics",
    "econ_liability_checkpoint": "economics",
    "econ_rate_table": "economics",
    "econ_customer_operator": "economics",
    "soi_cert_requirements": "forecast executable",
    "cert_course_map": "forecast",
    "mechanic_certs": "forecast executable",
    "cert_eligibility_matrix": "projection",
    "mech_team_inferred": "forecast",
    "dept_team_skill_ref": "forecast",
    "person_team_map": "executable",
    "attendance_shift": "executable",
    "team_inference": "forecast",
    "shift_roster": "executable",
    "availability_exceptions": "executable",
    "ot_authorizations": "executable",
    "requirement_census": "executable",
    "requirement_alternatives": "executable",
    "holding_events": "executable",
    "carry_in": "executable",
    "people_directory": "inventory",
    "lifecycle_events": "performance",
    "actual_intervals": "performance",
    "defect_evidence": "performance",
    "goal_amendments": "performance",
    "disruption_claims": "performance",
    "excusal_decisions": "performance",
    "attendance_evidence": "performance",
    "holding_evidence": "performance",
}
_REQUIRED = {
    "master_task_list",
    "pnet_dag",
    "neo_graph_rework",
    "etracs_active",
    "mechanic_certs",
    "buyoff_plan",
    "soi_cert_requirements",
    "cday_op_plan",
    "cs_windows",
    "flow_budget",
    "inspection_standards",
}
_EVALUATION = {
    "goal_amendments",
    "actual_intervals",
    "lifecycle_events",
    "excusal_decisions",
    "disruption_claims",
}
_NO_CLOCK_LIMIT = {
    "cert_eligibility_matrix",
    "mech_team_inferred",
    "inspection_standards",
    "team_inference",
}

# Explicit, ordered select lists from §4, validated against the authority at load.
_PROJECTIONS = {
    "master_task_list": (
        "SHOP_ORDER_IDENTIFIER SHOP_ORDER_DESCRIPTION LINE_NUMBER SHOP_ORDER_STATUS TEAM "
        "CURRENT_CONTROL_STATION MINOR_MODEL_IDENT CUSTOMER_CODE PARENT_SOI SUPERINTENDENT "
        "FIRST_AVAILABLE ACT_START ACT_COMP LOAD_TIMESTAMP PLANNING_SYSTEM_NAME IS_REWORK "
        "RECORD_KEY"
    ),
    "pnet_dag": (
        "PREDECESSOR_SOI SUCCESSOR_SOI RELATIONSHIP_TYPE IS_HARD PRED_MINOR_MODEL "
        "SUC_MINOR_MODEL ORIGINAL_PRED_JOBNUMBER ORIGINAL_SUC_JOBNUMBER OFFSET_MINUTES "
        "LOAD_TIMESTAMP"
    ),
    "neo_graph_rework": ("LINE_NUMBER PARENT_SOI CHILD_SOI CHILD_STATUS SNAPSHOT_TS"),
    "flow_budget": (
        "JOB_NUMBER LINE_NUMBER CRITICAL_FLOW_MINUTES TOTAL_MECHANICS "
        "PRIMARY_MECHANIC_COUNT PRIMARY_MECHANIC_DURATION ASSIST_COUNT "
        "ASSIST_LABOR_MINUTES TOTAL_LABOR_MINUTES DURATION_SOURCE LOAD_TIMESTAMP"
    ),
    "buyoff_plan": (
        "SHOP_ORDER_IDENTIFIER LINE_NUMBER SHOP_ORDER_STATUS MANUFACTURING_INSP "
        "QUALITY_INSP CC_INSP ODAUNITMEMBER_INSP PARTNER_QT_INSP FINAL_QUALITY_INSP "
        "IN_PROCESS_QUALITY_INSP LOAD_TIMESTAMP"
    ),
    "inspection_counts": (
        "SHOP_ORDER_IDENTIFIER LINE_NUMBER MANUFACTURING_INSPECTIONS QUALITY_INSPECTIONS "
        "FINAL_QUALITY_INSPECTIONS IN_PROCESS_QUALITY_INSPECTIONS CC_INSPECTIONS "
        "ODAUNITMEMBER_INSPECTIONS PARTNER_QT_INSPECTIONS LOAD_TIMESTAMP"
    ),
    "inspection_standards": ("INSPECTION_TYPE DURATION_MINUTES SCHEDULING_RELATIONSHIP DESCRIPTION"),
    "cday_op_plan": (
        "LINE_NUMBER LINE CALENDAR_DATE POSITION DAY_STATUS LAST_MODIFIED_DT LOAD_ID LOAD_TS IS_ACTIVE"
    ),
    "cs_windows": (
        "MBU CONTROL_STATION LINE_NUMBER LOAD_REF_POS LOAD_OFFSET CS_OP_LOAD "
        "UNLOAD_REF_POS UNLOAD_OFFSET CS_OP_UNLOAD LAST_MODIFIED_DT LOAD_ID LOAD_TS "
        "IS_ACTIVE"
    ),
    "etracs_active": (
        "RECORD_ID LINE_NUMBER MINOR_MODEL_IDENT USED_ON ETRAC_ECD TEAM REASON_CODE "
        "ETRAC_CREATED_DT ITEM_NUMBER LOAD_TIMESTAMP"
    ),
    "etracs_history": (
        "RECORD_ID LINE_NUMBER USED_ON PARENT_SOI PRIMARY_JOB ETRAC_ECD "
        "ACTUAL_CLOSURE_DATE LOAD_TIMESTAMP"
    ),
    "actual_labor": (
        "SHOP_ORDER_IDENTIFIER LINE_NUMBER SHOP_ORDER_STATUS LABOR_RECORDS "
        "ACTUAL_MINUTES_BURNED ACTUAL_HOURS_BURNED LOAD_TIMESTAMP"
    ),
    "labor_shift": (
        "PRODUCTION_DAY SHIFT_NUMBER LINE_NUMBER SOI BEMS_ID MINUTES FIRST_ON_ET "
        "LAST_OFF_ET LOAD_TIMESTAMP"
    ),
    "econ_mapping_revision": (
        "MappingRevisionId SourceName SourcePredicate QuerySha256 ContentSha256 RowCount "
        "ImportedAtUtc CoverageJson IsCurrent"
    ),
    "econ_aircraft_mapping": (
        "MappingRevisionId LineNumber CustomerCode MinorModel SourceStart SourceEnd "
        "RevisionDate ShopCompleteDate AssemblyLocation SourceContentSha256 ImportedAtUtc"
    ),
    "econ_scenario": (
        "ScenarioRevisionId ScenarioKey ScenarioRevision Provenance Methodology "
        "OwnerSubject EffectiveFromUtc EffectiveToUtc Currency CapFraction PriorityWeight "
        "CreatedAtUtc IsActive"
    ),
    "econ_contract_assignment": (
        "AssignmentId LineNumber MappingRevisionId ScenarioRevisionId ContractKey "
        "Provenance EffectiveFromUtc EffectiveToUtc OwnerSubject ApprovedBy "
        "SourceReference CreatedAtUtc IsActive"
    ),
    "econ_term": (
        "TermId ScenarioRevisionId SelectorType SelectorLength CustomerCode MinorModel "
        "LineNumber ContractKey OriginalSalePrice DailyRate Currency EffectiveFromUtc "
        "EffectiveToUtc Provenance Methodology SourceReference OwnerSubject ApprovedBy "
        "TermVersion CreatedAtUtc"
    ),
    "econ_original_sale_basis": (
        "OriginalBasisId LineNumber ContractKey ScenarioRevisionId AssignmentId "
        "OriginalSalePrice Currency Provenance TermId SourceReference CreatedAtUtc"
    ),
    "econ_liability_checkpoint": (
        "CheckpointId OriginalBasisId SequenceNumber AsOfUtc ElapsedLateDays "
        "AssessedAmount CumulativeAccounted AssessmentCoverage AssessmentReference "
        "CheckpointKind CreatedAtUtc"
    ),
    "econ_rate_table": (
        "ScopeKey RateTableId HeadVersion RateTableKey FileSha EffectiveFromUtc "
        "OperatorName MinorModel MinorModelText DailyRateText DailyRate SourceRowOrdinal"
    ),
    "econ_customer_operator": ("ScopeKey RateTableId CustomerCode OperatorName SourceRowOrdinal"),
    "soi_cert_requirements": (
        "SOI_ID LINE_NUMBER CRITICAL_PROCESS_NAME CERT_CODE CERT_TYPE REQ_CERT SNAPSHOT_TS"
    ),
    "cert_course_map": ("CRITICAL_PROCESS_NAME CERT_CODE CERT_TYPE BAC_SPEC BAC_VERB SNAPSHOT_TS"),
    "mechanic_certs": ("BEMS_ID CERT_CODE STATUS LAST_CERT_DATE CERT_EXP_DATE SNAPSHOT_TS"),
    "cert_eligibility_matrix": (
        "TEAM JOB_SOI LINE_NUMBER BEMS_ID SHIFT ELIGIBLE PCT_CERTS_HELD CERTS_REQUIRED "
        "CERTS_HELD SUBSTITUTION LOAD_TIMESTAMP"
    ),
    "mech_team_inferred": ("BEMS_ID INFERRED_TEAM SOURCE LABOR_RECORDS LOAD_TIMESTAMP"),
    "dept_team_skill_ref": ("ACCTG_DEPT_CD PRIMARY_TEAM DOMINANT_SKILL LABOR_RECORDS LOAD_TIMESTAMP"),
    "person_team_map": (
        "BEMS_ID ROLE TEAM SUPERINTENDENT IN_SCOPE BASIS EFFECTIVE_FROM EFFECTIVE_TO "
        "RUN_ID EVIDENCE_COUNT LOOKBACK_DAYS LOAD_TIMESTAMP"
    ),
    "attendance_shift": ("PRODUCTION_DAY SHIFT_NUMBER BEMS_ID PRESENT HOURS SOURCE LOAD_TIMESTAMP"),
}


# P05-03. The installed 02 notes list the canonical side only. Use explicit
# physical names for exceptions to the one-to-one spelling rule. No matching
# by position or approximate names. Future paired notes must agree exactly.
_EXCEPTIONS = {
    ("shift_roster", "EFFECTIVE_FROM"): "EffectiveFromDate",
    ("shift_roster", "EFFECTIVE_TO"): "EffectiveToDate",
    ("ot_authorizations", "DATE_FROM"): "FromDate",
    ("ot_authorizations", "DATE_TO"): "ToDate",
    ("inspection_holds", "SEQUENCE"): "HoldSequence",
    ("part_events", "EVENT"): "EventKind",
    ("holding_events", "EVENT"): "EventKind",
    ("holding_evidence", "EVENT"): "EventKind",
    ("duration_episodes", "SOURCE"): "SourceLabel",
    ("lifecycle_events", "SEGMENTS"): "SegmentsJson",
    ("lifecycle_events", "KIND"): "EventKind",
    ("goal_amendments", "WORK_REF"): "WorkRefJson",
    ("disruption_claims", "WORK_REFS"): "WorkRefsJson",
    ("disruption_claims", "EVIDENCE_REFS"): "EvidenceRefsJson",
    ("disruption_claims", "STATUS"): "ClaimStatus",
    ("excusal_decisions", "CLAIM_KEYS"): "ClaimKeysJson",
    ("excusal_decisions", "APPROVED_WORK_REFS"): "ApprovedWorkRefsJson",
}

# Safe to consult at module import, before any schema files are opened.
DERIVED_SOURCES = MappingProxyType({"focus.TeamInference": "team_inference"})
_SOURCE_FILES = ("01_source_web_app", "02_landing_supplemental_feeds")
_VIEWS = {
    "econ_rate_table": ("focus.vActiveEconomicRate", "focus.EconomicRate"),
    "econ_customer_operator": ("focus.vActiveCustomerOperator", "focus.EconomicCustomerOperator"),
}


def _check(value):
    if not value:
        raise SqlError("SCHEMA_DRIFT")


def _tables(schema_dir: Path, files: tuple[str, ...]):
    import yaml

    result = {}
    for file in files:
        try:
            raw = (schema_dir / "tables" / (file + ".yaml")).read_bytes()
            doc = yaml.load(raw, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
        except (OSError, yaml.YAMLError, RecursionError):
            raise SqlError("SCHEMA_DRIFT") from None
        _check(isinstance(doc, dict) and isinstance(doc.get("tables"), list))
        for table in doc["tables"]:
            _check(isinstance(table, dict) and type(table.get("name")) is str)
            _check(table["name"] not in result and isinstance(table.get("columns"), list))
            result[table["name"]] = table
    return result


def _columns(table: dict) -> tuple[Column, ...]:
    columns = source_columns(table["columns"])
    _check(len(columns) == len(table["columns"]))
    return columns


def load_columns(schema_dir: Path) -> Mapping[str, tuple[Column, ...]]:
    """Full physical catalog of 01/02, including the three IE787 references and ProducerReceipt."""
    return MappingProxyType(
        {name: _columns(t) for name, t in _tables(schema_dir, _SOURCE_FILES).items()}
    )


def _landing(table: dict):
    notes = [
        s for s in table.get("notes", ()) if isinstance(s, str) and s.startswith("Canonical projection")
    ]
    _check(len(notes) == 1)
    note = re.fullmatch(r"Canonical projection \((dataset|feed) (\w+)\) — (.+)\.", notes[0])
    _check(note)
    kind, name, labels = note.groups()
    physical = {}
    for label in labels.split(","):
        pair = label.strip().removeprefix("plus ").removesuffix(" (new)").split(" ← ")
        key = pair[0]
        _check(len(pair) <= 2 and re.fullmatch("[A-Z][A-Z0-9_]*", key) and key not in physical)
        column = _EXCEPTIONS.get((name, key), "".join(word.title() for word in key.split("_")))
        _check(len(pair) == 1 or pair[1] == column)
        physical[key] = column
    return name, "FEED" if kind == "feed" else "LANDING", physical


def _view_columns(tables, base, name):
    # Resolve 12_economics.sql's output names to their physical base columns.
    head = {c.name: c for c in _columns(tables["focus.EconomicRateTableHead"])}
    fields = {c.name: c for c in _columns(tables[base])}
    fields.update(
        {
            "ScopeKey": head["ScopeKey"],
            "RateTableId": head["RateTableId"],
            "HeadVersion": replace(head["Version"], name="HeadVersion"),
        }
    )
    if name == "econ_rate_table":
        for col in _columns(tables["focus.EconomicRateTable"]):
            if col.name in {"RateTableKey", "FileSha", "EffectiveFromUtc"}:
                fields[col.name] = col
    selected = _PROJECTIONS[name].split()
    _check(set(selected) <= fields.keys())
    return tuple(fields[n] for n in selected)


def _spec(name, layer, source, columns, physical, pk):
    by_name = {col.name: col for col in columns}
    inverse = {v: k for k, v in physical.items()}
    _check(name in _CAPABILITIES and len(inverse) == len(physical) and inverse.keys() <= by_name.keys())
    projected = tuple(physical)
    landing = layer in ("LANDING", "FEED")
    feed_kind = ("SNAPSHOT" if "BatchId" in pk else "EVENT") if landing else None
    skip = {"BatchId", "SourceRevision"} if landing else set()
    if layer == "DERIVED":
        # The procedure scopes rows by run. The dataset header carries its identity.
        skip.add("SourceRunId")
    keys = tuple(inverse.get(k, k) for k in pk if k not in skip)
    _check(keys and all(k in by_name for k in pk))
    _check(all(key in physical or (name == "scope_receipt" and key == "RowOrdinal") for key in keys))
    _check("SourceRevision" not in pk or "SourceRevision" in inverse)
    if name == "master_task_list":
        # §6.1 census walks lines before job IDs, independently of SQL key order.
        keys = tuple(sorted(keys, key=lambda key: key != "LINE_NUMBER"))
    if landing:
        _check("LoadedAtUtc" in by_name)
        _check(layer == "LANDING" or feed_kind == "EVENT")
    order = tuple(dict.fromkeys((*keys, *projected)))
    if name == "scope_receipt":
        order = keys  # the unprojected RowOrdinal is unique per published batch
    cutoff = {"attendance_shift": "LOAD_TIMESTAMP", "work_progress": "AS_OF_UTC"}.get(name)
    if feed_kind == "EVENT":
        cutoff = "OBSERVED_AT_UTC"
    revision = inverse.get("SourceRevision")
    _check(not cutoff or cutoff in projected)
    clock = next(
        (field for field in ("LOAD_TIMESTAMP", "SNAPSHOT_TS", "LOAD_TS") if field in physical), None
    )
    no_limit = name in _NO_CLOCK_LIMIT or name.startswith("econ_") or layer == "FEED"
    return DatasetSpec(
        name=name,
        layer=layer,
        source_object=source,
        projection=projected,
        not_projected=tuple(c for c in by_name if c not in inverse),
        key_columns=keys,
        required=name in _REQUIRED,
        capabilities=frozenset(_CAPABILITIES[name].split()),
        cutoff_column=cutoff,
        row_clock_column=clock,
        freshness_key=None if no_limit else name,
        feed_kind=feed_kind,
        source_filter_sql={
            "master_task_list": "WIP_LINES_CTE",
            "cs_windows": "IS_ACTIVE = 1",
            "cday_op_plan": "IS_ACTIVE = 1",
        }.get(name),
        order_by=order,
        revision_key=revision,
        physical=MappingProxyType(physical),
        types=MappingProxyType({k: by_name[v].sql_type for k, v in physical.items()}),
        nullable=MappingProxyType({k: by_name[v].nullable for k, v in physical.items()}),
        columns=columns,
        filter_scope=name in _VIEWS,
        # Availability exceptions use the row's LocalTimeZone for wall-clock
        # bounds. Named UTC columns are always resolved by the time policy.
        timezone="UTC"
        if (landing and "LOCAL_TIME_ZONE" not in physical)
        or name.startswith("econ_")
        or layer == "DERIVED"
        else None,
        required_for_evaluation=name in _EVALUATION,
    )


def load_registry(schema_dir: Path) -> Mapping[str, DatasetSpec]:
    tables = _tables(
        schema_dir, (*_SOURCE_FILES, "06_focus_snapshot_workforce", "07_focus_snapshot_economics")
    )
    specs = {}
    for source, table in tables.items():
        if source.startswith("WEB_APP."):
            names = re.findall(r"\(dataset (\w+)", " ".join(table["readers"]))
            _check(len(names) == 1 and names[0] in _PROJECTIONS)
            name = names[0]
            layer = "SOURCE"
            columns = _columns(table)
            selection = _PROJECTIONS[name].split()
            physical = {k: k for k in selection}
            _check(len(physical) == len(selection))
        elif source.startswith("focus_stage.") and source != "focus_stage.ProducerReceipt":
            columns = _columns(table)
            name, layer, physical = _landing(table)
        elif source in DERIVED_SOURCES:
            name, layer = DERIVED_SOURCES[source], "DERIVED"
            columns = _columns(table)
            # The procedure grants EXECUTE. EvidencePayload and CreatedAtUtc stay on the server.
            selection = [
                "PersonKey",
                "InferredTeam",
                "Basis",
                "EvidenceCount",
                "TotalEvidenceCount",
                "TeamlessEvidenceCount",
                "EffortMinutes",
                "TopShare",
                "IsTie",
                "RunnerUpTeam",
                "RunnerUpCount",
                "WindowStartUtc",
                "WindowEndUtc",
                "FirstEvidenceUtc",
                "LastEvidenceUtc",
                "AcctgDeptCd",
                "EvidenceCoveredThroughUtc",
                "LegacyTeam",
                "LegacySource",
                "AlgorithmVersion",
                "EvidenceSha",
            ]
            physical = {k: k for k in selection}
            _check(
                {c.name for c in columns} - physical.keys()
                == {"SourceRunId", "EvidencePayload", "CreatedAtUtc"}
            )
        else:
            continue
        _check(name not in specs and isinstance(table.get("pk"), list))
        specs[name] = _spec(name, layer, source, columns, physical, table["pk"])
    for name, (view, base) in _VIEWS.items():
        _check(name not in specs and base in tables)
        columns = _view_columns(tables, base, name)
        keys = [k for k in tables[base]["pk"] if k != "RateTableId"]
        specs[name] = _spec(name, "SOURCE", view, columns, {c.name: c.name for c in columns}, keys)
    _check(specs.keys() == _CAPABILITIES.keys())
    return MappingProxyType({name: specs[name] for name in _CAPABILITIES})


@cache
def _default():
    return load_registry(Path(__file__).resolve().parents[2] / "schema")


class _Registry(Mapping[str, DatasetSpec]):
    def __getitem__(self, key: str) -> DatasetSpec:
        return _default()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(_default())

    def __len__(self) -> int:
        return len(_default())


REGISTRY: Mapping[str, DatasetSpec] = _Registry()


def planning_datasets() -> tuple[DatasetSpec, ...]:
    return tuple(spec for spec in REGISTRY.values() if spec.layer != "FEED")


def observation_feeds() -> tuple[DatasetSpec, ...]:
    return tuple(spec for spec in REGISTRY.values() if spec.layer == "FEED")


def required_datasets() -> tuple[DatasetSpec, ...]:
    return tuple(spec for spec in planning_datasets() if spec.required)
