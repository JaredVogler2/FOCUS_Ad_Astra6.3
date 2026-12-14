"""One operation registry for Flask, OpenAPI and the read-only MCP catalog."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from focus.config import GRANTS, SUPPORT_GRANTS

from .envelope import ApiError
from .input_contract import COMMAND_BODIES, IDEMPOTENCY_KEY, path_schema, query_schema
from .output_contract import DATA
from .schema import check_inputs, object_schema, validate


@dataclass(frozen=True, slots=True)
class Operation:
    name: str
    method: Literal["GET", "POST"]
    path: str
    grants: frozenset[str] | None
    read_only: bool
    path_schema: dict
    query_schema: dict
    body_schema: dict | None
    data_schema: dict
    read_models: tuple[str, ...]
    tags: tuple[str, ...]
    mcp_tool: bool
    mcp_resource: str | None
    success_status: int
    handler: str


# The worker mapping is deliberately separate from HTTP metadata (P26-13).
# Cancellation updates the existing request and never creates a worker run.
WORKER_KINDS = MappingProxyType(
    {
        "create_schedule_run": ("schedule", "app"),
        "create_scenario": ("scenario", "app"),
        "create_amendment": ("amendment", "evaluator"),
        "create_disruption_claim": ("disruption_claim", "evaluator"),
        "create_excusal_decision": ("excusal_decision", "evaluator"),
        "create_ie_review": ("ie_review", "app"),  # R11a-01
        "create_reported_observation": ("reported_observation", "evaluator"),
        "create_explanation": ("explanation", "app"),
        "create_dispatch_check": ("dispatch_check", "app"),
        "test_enqueue": ("test", "app"),  # P03-25, only in an injected test registry
    }
)

ALL_READERS = GRANTS - {"installer"}
_VARIABLE = re.compile(r"\{([a-z][a-z0-9_]*)\}")


def page_limits(policy) -> tuple[int, int]:
    return policy.int("api.page_default"), policy.int("api.page_max")


def cache_entries(policy) -> int:
    return policy.int("api.cache_entries")


class Registry:
    """Reject ambiguous routes and inconsistent permissions before serving."""

    def __init__(self, iterable: Iterable[Operation] = ()):
        self._operations: dict[str, Operation] = {}
        self._routes: set[tuple[str, str]] = set()
        self._resources: set[str] = set()
        for operation in iterable:
            self.register(operation)

    def __iter__(self) -> Iterator[Operation]:
        return iter(self._operations.values())

    def __len__(self) -> int:
        return len(self._operations)

    def __getitem__(self, name: str) -> Operation:
        return self._operations[name]

    def register(self, op: Operation) -> None:
        route = (op.method, _VARIABLE.sub("{}", op.path))
        if not op.name or op.name in self._operations or route in self._routes:
            raise ValueError("Operation names and method/path pairs must be unique")
        if op.method not in ("GET", "POST") or op.read_only is not (op.method == "GET"):
            raise ValueError("GET must be read-only and POST must be a command")
        if op.grants is None and op.name != "get_context":
            raise ValueError("Only context may be public")
        if op.grants and not op.grants <= GRANTS:
            raise ValueError("Operation requires an unrecognized grant")
        if not op.read_models or not all(op.read_models):
            raise ValueError("Read models are required")
        if not op.path.startswith("/") or re.search(r"[{}<>?#]", _VARIABLE.sub("", op.path)):
            raise ValueError("Invalid operation path")
        variables = _VARIABLE.findall(op.path)
        check_inputs(op.path_schema)
        # In this operation only, "scope" filters the gap category and never
        # selects the caller's access scope.
        check_inputs(op.query_schema, allow_scope=op.name == "list_readiness_gaps")
        if (
            len(variables) != len(set(variables))
            or set(variables) != op.path_schema.get("properties", {}).keys()
            or set(variables) != set(op.path_schema.get("required", ()))
            or set(variables).intersection(op.query_schema.get("properties", {}))
        ):
            raise ValueError("Path and parameter declarations disagree")

        if op.read_only:
            if op.body_schema is not None or op.success_status != 200:
                raise ValueError("Reads return 200 and accept no request body")
            if op.mcp_tool is not (not op.path.startswith("/gridiron/")):
                raise ValueError("Only FOCUS reads are MCP tools")
            if op.mcp_resource is not None:
                # A template must supply every path parameter exactly once.
                # Reject ambiguous templates before the RPC resolver sees them.
                resource = _VARIABLE.sub("{}", op.mcp_resource)
                if (
                    not op.mcp_tool
                    or not re.fullmatch(
                        r"focus://[A-Za-z0-9._~-]+(?:/(?:[A-Za-z0-9._~-]+|\{\}))*", resource
                    )
                    or sorted(_VARIABLE.findall(op.mcp_resource)) != sorted(variables)
                    or resource in self._resources
                ):
                    raise ValueError("Invalid or duplicate MCP resource")
                self._resources.add(resource)
        else:
            if op.mcp_tool or op.mcp_resource is not None:
                raise ValueError("Commands cannot be exposed over MCP")
            check_inputs(op.body_schema, body=True)
            if op.name == "cancel_run":
                if op.success_status != 200 or "idempotency_key" in op.body_schema.get(
                    "properties", {}
                ):
                    raise ValueError("Cancellation updates an existing run")
            elif op.success_status != 202 or "idempotency_key" not in op.body_schema.get(
                "required", ()
            ):
                raise ValueError("Enqueue commands require idempotency and return 202")

        self._operations[op.name] = op
        self._routes.add(route)


def validate_parameters(op: Operation, path: Mapping, query: Mapping) -> dict:
    if hasattr(query, "getlist") and any(len(query.getlist(name)) > 1 for name in query):
        raise ApiError("REPEATED_PARAMETER", "Query parameters cannot repeat.", 400)
    try:
        return validate(op.path_schema, path, parameter=True) | validate(
            op.query_schema, query, parameter=True
        )
    except ValueError:
        raise ApiError("INVALID_PARAMETER", "Invalid path or query parameter.", 400) from None


def validate_body(op: Operation, body: object) -> dict:
    try:
        if op.body_schema is None or type(body) is not dict:
            raise ValueError
        if body.keys() & (
            op.path_schema.get("properties", {}).keys() | op.query_schema.get("properties", {}).keys()
        ):
            raise ValueError
        if op.name == "create_explanation":
            candidates = body.get("candidate_ids")
            if type(candidates) is list and len(candidates) > 20:
                raise ApiError("TOO_MANY_CANDIDATES", "Select at most 20 candidates.", 422)
        if op.name == "create_scenario":
            try:
                validate(op.body_schema["properties"]["changes"], body.get("changes"))
            except ValueError:
                raise ApiError("UNSUPPORTED_CHANGE", "Invalid scenario change.", 422) from None
        result = validate(op.body_schema, body)
        if "idempotency_key" in result:
            validate(IDEMPOTENCY_KEY, result["idempotency_key"])
        return result
    except ValueError:
        raise ApiError(
            "INVALID_BODY", "Request body does not match the operation schema.", 422
        ) from None


_RUN_ID = {"type": "string", "pattern": "^WRK-[a-f0-9]{64}$"}
_RUN_FIELDS = {
    "run_id": _RUN_ID,
    "kind": {"type": "string"},
    "status": {"type": "string"},
    "created_at": {"type": "string", "format": "date-time"},
    "updated_at": {"type": "string", "format": "date-time"},
    "attempts": {"type": "integer", "minimum": 0},
    "budget_seconds": {"type": ["integer", "null"]},
    "result_receipt": {"type": ["object", "null"]},
    "error": {"type": ["string", "null"]},
    "replayed": {"type": "boolean"},
}
RUN_VIEW = object_schema(_RUN_FIELDS, _RUN_FIELDS)
_CANCEL_FIELDS = {**_RUN_FIELDS, "cancel_requested": {"type": "boolean"}}
_CONTEXT = object_schema(
    {
        "choices": {"type": "object"},
        "identity": {"type": "object"},
        "scope": {"type": "object"},
        "site": {"type": "string"},
        "csrf_token": {"type": ["string", "null"]},
        "mode": {"type": "string", "enum": ["fixture", "live"]},
        "platform": {"type": "string"},
        "scope_key": {"type": "string"},
        "source": {"type": ["object", "null"]},
        "plans": {"type": "object"},
        "policy": {"type": ["object", "null"]},
        "shift": {"type": ["object", "null"]},
        "evidence": {"type": ["object", "null"]},
        "capabilities": {"type": "object"},
        "views": {"type": "array"},
        "demo_personas": {"type": "array"},
    },
    ("identity", "mode", "platform", "csrf_token"),
)


def _record(shape):
    return object_schema(shape, shape)


def _list_of(shape):
    return {"type": "array", "items": _record(shape)}


_TEXT = {"type": "string"}
_INTEGER = {"type": "integer"}
_MAYBE_TEXT = {"type": ["string", "null"]}
_MAYBE_BOOL = {"type": ["boolean", "null"]}
_COUNTS = {"type": "object", "additionalProperties": _INTEGER}
_PIPELINE_DATA = _record(
    {
        "steps": _list_of(
            {
                "step": _TEXT,
                "role": _TEXT,
                "status": _TEXT,
                "attempts": _INTEGER,
                "duration_ms": {"type": ["integer", "null"]},
                "error_code": _MAYBE_TEXT,
            }
        ),
        "window": _record(
            {
                "budget_minutes": _INTEGER,
                "data_cut_utc": _TEXT,
                "plan_and_dashboard_ready_utc": _MAYBE_TEXT,
                "minutes": _MAYBE_TEXT,
                "within_budget": _MAYBE_BOOL,
                "late": _MAYBE_BOOL,
                "step_seconds": {
                    "type": "object",
                    "additionalProperties": {"type": ["string", "integer", "null"]},
                },
            }
        ),
        "status_report_summary": _record(
            {
                "state": _TEXT,
                "version": _INTEGER,
                "readiness_gaps": _COUNTS,
                "projection_status": _record({"EXECUTABLE": _MAYBE_TEXT, "FORECAST": _MAYBE_TEXT}),
                "engineering": _record(
                    {
                        "target_seconds": _INTEGER,
                        "elapsed_seconds": {"type": ["string", "integer", "null"]},
                        "within_target": _MAYBE_BOOL,
                        "display_by_shift_start": _MAYBE_BOOL,
                        "reason": _MAYBE_TEXT,
                    }
                ),
                "cost_steering": _record({"EXECUTABLE": _MAYBE_TEXT, "FORECAST": _MAYBE_TEXT}),
            }
        ),
    }
)
_SOURCE_DATA = _record(
    {
        "datasets": _list_of(
            {
                "name": _TEXT,
                "source_object": _TEXT,
                "mandatory": {"type": "boolean"},
                "receipt_status": _TEXT,
                "rows": _INTEGER,
                "freshness_hours": _MAYBE_TEXT,
                "source_timezone": _MAYBE_TEXT,
            }
        ),
        "gap_counts": _COUNTS,
    }
)


REGISTRY = Registry(
    (
        Operation(
            name="get_context",
            method="GET",
            path="/context",
            grants=None,
            read_only=True,
            path_schema=object_schema(),
            query_schema=object_schema(),
            body_schema=None,
            data_schema=_CONTEXT,
            read_models=(
                "SourceHead",
                "SourceRun",
                "SourceDataset",
                "PlanHead",
                "PublishedPlan",
                "PlanProjectionManifest",
                "Policy",
                "ObservationHead",
                "ObservationFeedReceipt",
            ),
            tags=("Context",),
            mcp_tool=True,
            mcp_resource="focus://context",
            success_status=200,
            handler="focus.web.api.get_context",
        ),
        Operation(
            name="get_run",
            method="GET",
            path="/runs/{run_id}",
            grants=frozenset(),
            read_only=True,
            path_schema=object_schema({"run_id": _RUN_ID}, ("run_id",)),
            query_schema=object_schema(),
            body_schema=None,
            data_schema=RUN_VIEW,
            read_models=("WorkerRun",),
            tags=("Runs",),
            mcp_tool=True,
            mcp_resource="focus://runs/{run_id}",
            success_status=200,
            handler="focus.web.api.get_run",
        ),
        Operation(
            name="get_pipeline_run",
            method="GET",
            path="/pipeline-runs/{pipeline_id}",
            grants=frozenset({"manager", "source_worker", "signer", "IE"}),
            read_only=True,
            path_schema=_record({"pipeline_id": {"type": "string", "pattern": "^PIP-[0-9a-f]{64}$"}}),
            query_schema=object_schema(),
            body_schema=None,
            data_schema=_PIPELINE_DATA,
            read_models=("PipelineRun", "PipelineStep"),
            tags=("Runs",),
            mcp_tool=True,
            mcp_resource=None,
            success_status=200,
            handler="focus.web.api.get_pipeline_run",
        ),
        Operation(
            name="get_source_run",
            method="GET",
            path="/source-runs/{source_run_id}",
            grants=frozenset({"manager", "source_worker", "IE", "supply_chain", "QA"}),
            read_only=True,
            path_schema=_record({"source_run_id": {"type": "string", "pattern": "^RUN-[0-9a-f]{64}$"}}),
            query_schema=object_schema(),
            body_schema=None,
            data_schema=_SOURCE_DATA,
            read_models=("SourceRun", "SourceDataset", "ReadinessGap"),
            tags=("Runs",),
            mcp_tool=True,
            mcp_resource=None,
            success_status=200,
            handler="focus.web.api.get_source_run",
        ),
        Operation(
            name="cancel_run",
            method="POST",
            path="/runs/{run_id}/cancel",
            grants=frozenset(),
            read_only=False,
            path_schema=object_schema({"run_id": _RUN_ID}, ("run_id",)),
            query_schema=object_schema(),
            body_schema=object_schema({"reason": {"type": "string", "maxLength": 200}}),
            data_schema=object_schema(_CANCEL_FIELDS, _CANCEL_FIELDS),
            read_models=("WorkerRun",),
            tags=("Runs",),
            mcp_tool=False,
            mcp_resource=None,
            success_status=200,
            handler="focus.web.api.cancel_run",
        ),
    )
)


def _command(name: str, path: str, grants: str | frozenset, models: str):
    REGISTRY.register(
        Operation(
            name=name,
            method="POST",
            path=path,
            grants=frozenset(grants.split()) if isinstance(grants, str) else grants,
            read_only=False,
            path_schema=object_schema(),
            query_schema=object_schema(),
            body_schema=COMMAND_BODIES[name],
            data_schema=RUN_VIEW,
            read_models=("WorkerRun", *models.split()),
            tags=("Commands",),
            mcp_tool=False,
            mcp_resource=None,
            success_status=202,
            handler="focus.web.api.submit_command",
        )
    )


_command(
    "create_schedule_run",
    "/schedule-runs",
    "manager source_worker scenario_planner",
    "SourceRun Policy",
)
_command("create_scenario", "/scenarios", "scenario_planner manager", "SourceRun")
_command(
    "create_amendment",
    "/amendments",
    "team_lead manager",
    "PlanHead PlanHeadHistory PublishedPlan SourceRun FrozenGoal GoalAmendment SnapshotPhase SnapshotJob",
)
_command(
    "create_disruption_claim",
    "/disruption-claims",
    "team_lead manager",
    "FrozenGoal GoalUnit GoalAmendment DisruptionClaim ClaimUnit SnapshotJob",
)
_command(
    "create_excusal_decision",
    "/excusal-decisions",
    "excusal_decider",
    "FrozenGoal DisruptionClaim ClaimUnit ExcusalDecision DecisionUnit DecisionClaim",
)
_command("create_ie_review", "/ie-reviews", "IE", "PlanHead SnapshotJob")
_command(
    "create_reported_observation",
    "/reported-observations",
    "mechanic team_lead",
    "SourceHead PlanHead SnapshotJob SnapshotPhase PlanAssignment PlanCrewMember",
)
_command("create_explanation", "/explanations", ALL_READERS, "PlanHead PlanAssignment")
_command("create_dispatch_check", "/dispatch-checks", "team_lead manager", "PlanHead PlanAssignment")


def _read(
    name: str,
    path: str,
    group: str,
    filters: str,
    models: str,
    *,
    grants=ALL_READERS,
    resource=False,
):
    REGISTRY.register(
        Operation(
            name=name,
            method="GET",
            path=path,
            grants=grants,
            read_only=True,
            path_schema=path_schema(_VARIABLE.findall(path)),
            query_schema=query_schema(filters),
            body_schema=None,
            data_schema=DATA[name],
            read_models=tuple(models.split()),
            tags=(group,),
            mcp_tool=True,
            mcp_resource="focus:/" + path if resource else None,
            success_status=200,
            handler="focus.web.api.read_view",
        )
    )


# Reference 11 §7.1–7.2. Run detail handlers above are also used for pipeline recovery.
_read(
    "get_plan",
    "/plans/{plan_id}",
    "Plans",
    "",
    "PublishedPlan PlanHead PlanHeadHistory FrozenGoal PlanProjectionManifest ValidationReceipt CandidatePlan",
    resource=True,
)
_read(
    "list_pipeline_runs",
    "/pipeline-runs",
    "Runs",
    "limit cursor",
    "PipelineRun",
    grants=REGISTRY["get_pipeline_run"].grants,
)
_read(
    "list_source_runs",
    "/source-runs",
    "Runs",
    "limit cursor",
    "SourceRun SourceDataset",
    grants=REGISTRY["get_source_run"].grants,
)
_read(
    "get_objective",
    "/objective",
    "Plans",
    "",
    "CandidatePlan PlanAircraftOutcome PlanJobDisposition PipelineRun PipelineStep",
    resource=True,
)
_read("get_criticality", "/criticality", "Plans", "purpose", "PlanAircraftOutcome")
_read(
    "list_readiness_gaps",
    "/readiness-gaps",
    "Plans",
    "source_run_id code scope limit cursor",
    "ReadinessGap",
)

# §7.3. A shared path with a command is intentionally represented by two operations.
_read(
    "get_fleet",
    "/fleet",
    "Fleet",
    "",
    "PlanAircraftOutcome PlanJobDisposition ReadinessGap SnapshotAircraft SourceRun SourceDataset",
    resource=True,
)
_read(
    "get_aircraft",
    "/aircraft/{line}",
    "Fleet",
    "",
    "PlanAircraftOutcome PublishedPlan PlanAssignment PlanJobDisposition SnapshotAircraft SnapshotJob "
    "SnapshotControlStationFact SnapshotCalendarDay SnapshotPartShortage SnapshotAircraftEconomics "
    "PlanHeadHistory SnapshotShift SnapshotReleaseMilestone ReadinessGap",
    resource=True,
)
_read(
    "list_jobs",
    "/jobs",
    "Fleet",
    "line team disposition limit cursor",
    "SnapshotJob PlanJobDisposition",
)
_read(
    "get_job",
    "/jobs/{job_id}",
    "Fleet",
    "",
    "SnapshotJob SnapshotPhase SnapshotEdge SnapshotReworkLink SnapshotReleaseMilestone "
    "SnapshotDurationStatistic SnapshotPartShortage SnapshotJobRequirement SnapshotRequirementBundle "
    "SnapshotRequirementGroup SnapshotRequirementOption SnapshotCertification PlanAssignment PlanJobDisposition",
    resource=True,
)
_read(
    "get_standards",
    "/standards",
    "Fleet",
    "line soi limit cursor",
    "SnapshotRequirementOption SnapshotCertification SnapshotTeamAuthority "
    "SnapshotJob SnapshotDurationStatistic SnapshotJobRequirement SnapshotRequirementGroup TeamInference IEReview ReadinessGap",
)
_read(
    "list_ie_reviews",
    "/ie-reviews",
    "Fleet",
    "",
    "IEReview",
    grants=frozenset({"IE", "manager", "team_lead"}),
)

# §7.4. Operate.
_read(
    "get_support_inbox",
    "/support-inbox",
    "Operate",
    "date shift line cursor limit",
    "TeamShiftPerformance Evaluation vCurrentEvaluation Event",
    grants=SUPPORT_GRANTS,
)
_read(
    "get_team_lead",
    "/team-lead",
    "Operate",
    "team date shift",
    "PlanAssignment PlanCrewMember DispatchCheck CommitmentResult FrozenGoal GoalUnit GoalAmendment "
    "AdditionProposal PlanHeadHistory PublishedPlan SourceRun SnapshotJob SnapshotPerson SnapshotTeamAuthority PlanAircraftOutcome",
)
_read(
    "get_shiftbook",
    "/shiftbook",
    "Operate",
    "team date shift",
    "PlanAssignment PlanCrewMember FrozenGoal GoalUnit GoalAmendment vCurrentEvaluation PlanHeadHistory "
    "PublishedPlan SourceRun SnapshotJob SnapshotPerson SnapshotTeamAuthority",
)
_read(
    "get_myday",
    "/myday",
    "Operate",
    "person date",
    "PlanDuty PlanAssignment PlanCrewMember DispatchCheck SnapshotPersonHolding SnapshotHoldingRevocation SnapshotEdge "
    "SnapshotPerson SnapshotTeamAuthority SnapshotCertification SnapshotJob SnapshotShift",
)
_read(
    "get_gantt",
    "/gantt",
    "Operate",
    "date team purpose",
    "PlanDuty PlanAssignment SnapshotShift SnapshotTeamAuthority SnapshotPerson PlanCrewMember",
)
_read(
    "get_turnover",
    "/turnover",
    "Operate",
    "team date shift",
    "GoalUnit FrozenGoal GoalAmendment vCurrentEvaluation EvaluationEvidence DisruptionClaim "
    "ExcusalDecision PlanAssignment PlanDuty SnapshotPool SnapshotPoolMember SnapshotShift",
)

# §7.5. Plan.
_POOLS = "SnapshotPool SnapshotPoolMember"
_SKILLS = (
    f"{_POOLS} PlanAssignment SnapshotRoleDemand SnapshotRequirementOption SnapshotCertification "
    "SnapshotQualificationReason"
)
_read(
    "get_workforce",
    "/workforce",
    "Plan",
    "date shift",
    f"{_SKILLS} SnapshotPoolExclusion PlanDuty",
)
_read("get_capacity", "/capacity", "Plan", "date purpose", f"{_POOLS} PlanDuty PlanJobDisposition")
_read(
    "get_budget",
    "/budget",
    "Plan",
    "date purpose line limit cursor",
    f"{_POOLS} PlanAssignment PlanDuty SnapshotJob",
)
_read(
    "get_shortages",
    "/shortages",
    "Plan",
    "line limit cursor",
    "SnapshotPartShortage SnapshotReleaseMilestone PlanJobDisposition SnapshotEdge PlanAircraftOutcome",
)
_read(
    "get_quality",
    "/quality",
    "Plan",
    "",
    f"{_POOLS} SnapshotPhase PlanAssignment SnapshotJob SnapshotRoleDemand SnapshotQualification "
    "DispatchCheck PlanAircraftOutcome PlanJobDisposition",
)
_read(
    "get_commitments",
    "/commitments",
    "Plan",
    "",
    "vDeliveryCommitmentState DeliveryCommitmentObservation CommitmentResult",
)
_read(
    "get_economics",
    "/economics",
    "Plan",
    "",
    "PlanAircraftOutcome CandidatePlan SnapshotAircraftEconomics SnapshotEconomicsSummary",
    grants=frozenset({"manager", "scenario_planner"}),
)
_read("list_scenarios", "/scenarios", "Plan", "", "Scenario WorkerRun")
_read(
    "get_scenario",
    "/scenarios/{scenario_id}",
    "Plan",
    "",
    "Scenario WorkerRun",
    resource=True,
)

# §7.6. Official evaluation results, attribution and supporting history.
_OBLIGATIONS = (
    "PlanHeadHistory PublishedPlan SourceRun FrozenGoal GoalAmendment "
    "SnapshotOrgChartEntry SnapshotShift"
)
_read(
    "get_performance",
    "/performance",
    "Perform",
    "shift_id team",
    f"vCurrentEvaluation EvaluationEvidence TeamShiftPerformance {_OBLIGATIONS}",
    resource=True,
)
_read(
    "get_performance_history",
    "/performance/history",
    "Perform",
    "team",
    "TeamShiftPerformance Evaluation",
)
_read(
    "get_performance_rollup",
    "/performance/rollup",
    "Perform",
    "level node period date shift by target from to repeat_miss_page",
    f"TeamShiftPerformance JobOutcome JobName {_OBLIGATIONS}",
)
_read(
    "get_performance_jobs",
    "/performance/jobs",
    "Perform",
    "level node period date shift group outcome limit job_page from to",
    f"TeamShiftPerformance JobOutcome JobName {_OBLIGATIONS}",
)
_read(
    "list_disruption_claims",
    "/disruption-claims",
    "Perform",
    "shift_id team include_units",
    "DisruptionClaim ClaimUnit ExcusalDecision DecisionUnit DecisionClaim FrozenGoal GoalAmendment",
)
_read("get_recognition", "/recognition", "Perform", "team", "RecognitionEvent")
_read("get_progression", "/progression", "Perform", "team", "vTeamXp BadgeAward RecognitionEvent")
_read(
    "get_arena",
    "/arena",
    "Perform",
    "period",
    f"TeamShiftPerformance RecognitionEvent BadgeAward {_OBLIGATIONS}",
)
_read(
    "get_development",
    "/development",
    "Perform",
    "",
    f"IEReview {_SKILLS} SnapshotPersonHolding vTeamXp",
)
_read(
    "get_history",
    "/history",
    "Perform",
    "limit cursor",
    "PublishedPlan PlanHeadHistory Evaluation DeliveryCommitmentObservation",
)
_read(
    "get_twin",
    "/twin",
    "Perform",
    "team date shift line twin_key",
    "TwinCell TwinBuild SourceHead PlanHead PublishedPlan PlanProjectionManifest vCurrentEvaluation",
    resource=True,
)
_read(
    "get_explanation",
    "/explanations/{explanation_id}",
    "Perform",
    "",
    "Explanation PlanHead PublishedPlan PlanProjectionManifest PlanAssignment DispatchCheck",
    resource=True,
)

# Reference 11 §7.7. These reads use an isolated synthetic database and require
# all-team visibility as well as a reader grant, including when called via MCP.
_SIMULATION = {
    "overview": ("purpose", "plan_run"),
    "aircraft": ("purpose shift_id line", "plan_run plan_aircraft"),
    "performance": ("shift_id team", "perf_team_shift"),
    "excusals": ("shift_id team line", "perf_claim perf_unit"),
    "recognition": ("shift_id team line", "perf_recognition"),
    "dispatch": ("shift_id team line", "plan_run plan_assignment exec_work"),
    "gantt": ("shift_id team line", "plan_run plan_assignment exec_work"),
    "capacity": ("shift_id team", "plan_capacity"),
    "supply": ("shift_id line", "exec_supply"),
    "methods": ("shift_id", "method_source"),
    "profile": ("team", "method_trait"),
}
_SIMULATION_DATA = object_schema(
    {
        "synthetic": {"type": "boolean", "const": True},
        "status_label": {"type": "string", "const": "DEMONSTRATION"},
        "run": {"type": "object"},
        "shift": {"type": ["object", "null"]},
        "shifts": {"type": "array", "items": {"type": "object"}},
        "teams": {"type": "array", "items": _TEXT},
        "rows": {"type": "array", "items": {"type": "object"}},
        "profile": {"type": "object"},
        "summary": {"type": "object"},
        "build_command": _TEXT,
        "earlier_shifts": {"type": "boolean"},
    },
    ["synthetic", "status_label"],
)
for view, (filters, tables) in _SIMULATION.items():
    REGISTRY.register(
        Operation(
            name=f"get_sim_{view}",
            method="GET",
            path=f"/sim/{view}",
            grants=ALL_READERS,
            read_only=True,
            path_schema=object_schema(),
            query_schema=query_schema(filters + " limit cursor"),
            body_schema=None,
            data_schema=_SIMULATION_DATA,
            read_models=(
                "sim_run",
                "sim_shift",
                "method_trait",
                *tuple(t for t in tables.split() if t != "method_trait"),
            ),
            tags=("Simulation",),
            mcp_tool=True,
            mcp_resource=None,
            success_status=200,
            handler="focus.web.api.get_simulation",
        )
    )
