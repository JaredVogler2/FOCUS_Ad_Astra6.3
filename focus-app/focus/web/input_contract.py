"""Input contracts for reference 11 §§6–7. The web cannot submit server facts."""

from focus.performance.disruption import TAXONOMY

from .schema import object_schema


def _choice(values: str) -> dict:
    return {"type": "string", "enum": values.split()}


def _integer(low: int, high: int) -> dict:
    return {"type": "integer", "minimum": low, "maximum": high}


def _text(length: int) -> dict:
    return {"type": "string", "minLength": 1, "maxLength": length}


def _id(prefix: str) -> dict:
    return {"type": "string", "pattern": rf"^{prefix}-[0-9a-f]{{64}}$"}


def _ids(prefix: str, max_count: int, minimum: int = 1) -> dict:
    return {
        "type": "array",
        "items": _id(prefix),
        "minItems": minimum,
        "maxItems": max_count,
        "uniqueItems": True,
    }


_LINE = {"type": "string", "pattern": r"^[1-9][0-9]{0,5}$"}
_TEAM = {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}$"}
_DATE = {"type": "string", "format": "date"}
_TIMESTAMP = {"type": "string", "format": "date-time"}
_SHIFT = _integer(1, 3)
_SHIFT_ID = {
    "type": "string",
    "pattern": r"^[A-Za-z0-9._-]{1,32}:[0-9]{4}-[0-9]{2}-[0-9]{2}:S[1-3]$",
}
_PURPOSE = _choice("EXECUTABLE FORECAST")
_PERIOD = _choice("shift day week rolling30 month quarter year custom")
_ID_FIELDS = {
    "line": _LINE,
    "plan_id": _id("PLN"),
    "job_id": _id("JOB"),
    "scenario_id": _id("SCN"),
    "explanation_id": _id("XPL"),
}
_FILTERS = {
    "twin_key": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
    "date": _DATE,
    "from": _DATE,
    "to": _DATE,
    "shift": _SHIFT,
    "shift_id": _SHIFT_ID,
    "include_units": _choice("true false"),
    "repeat_miss_page": _integer(1, 1000000),
    "job_page": _integer(1, 1000000),
    "soi": _text(128),
    "team": _TEAM,
    "person": _text(128),
    "level": _choice("team superintendent business_unit"),
    "node": _text(128),
    "target": _integer(0, 100),
    "period": _PERIOD,
    "by": _choice("none shift day week month quarter"),
    "group": _choice("job job_aircraft"),
    "outcome": _choice(
        "all done missed excused open unplanned out_of_sequence no_plan unexplained_must"
    ),
    "line": _LINE,
    "purpose": _PURPOSE,
    "limit": _integer(1, 500),
    "cursor": _text(2048),
    "source_run_id": _id("RUN"),
    "code": _text(64),
    "scope": _choice("RUN DATASET POLICY LINE JOB PERSON TEAM AIRCRAFT"),
    "disposition": _choice(
        "admitted scheduled blocked quarantined excluded verified_complete conditional deferred"
    ),
}


def path_schema(names: list[str]) -> dict:
    return object_schema({k: _ID_FIELDS[k] for k in names}, names)


def query_schema(fields: str) -> dict:
    return object_schema({k: _FILTERS[k] for k in fields.split()})


# The scenario worker must revalidate these exact change variants. The discriminator
# carries no authority to modify an issued plan. All changes target a scenario copy.
SCENARIO_FIELDS = {
    "virtual_staffing": {"team": _TEAM, "date": _DATE, "shift": _SHIFT, "add": _integer(1, 10)},
    "eta_forecast": {"release_id": _id("REL"), "forecast_at": _TIMESTAMP},
    "duration_statistic": {"statistic": _choice("P50 P55 MEAN P75 P90")},
    "daily_cost": {"line": _integer(1, 999999), "daily_rate_cents": _integer(0, 10**12)},
    "calendar_day": {
        "line": _integer(1, 999999),
        "date": _DATE,
        "status": _choice("WORKING NONWORKING"),
    },
    "travel_minutes": {"changed_aircraft_minutes": _integer(0, 240)},
    "task_priority": {"job_id": _id("JOB"), "rank": _integer(1, 20)},
}
_CHANGES = {
    "type": "array",
    "minItems": 1,
    "maxItems": 20,
    "items": {
        "oneOf": [
            object_schema({"type": _choice(kind), **fields}, ("type", *fields))
            for kind, fields in SCENARIO_FIELDS.items()
        ]
    },
}
_AMENDMENT = {
    "kind": _choice("ADD_EMERGENCY_WORK"),
    "team": _TEAM,
    "shift_id": _SHIFT_ID,
    "phase_id": _id("PHS"),
}
_VERSION = _integer(0, 2**31 - 1)
_BUDGET = {
    "type": "integer",
    "minimum": 1,
    "description": "Whole seconds up to the active policy limit. Excess budgets return BUDGET_TOO_LARGE.",
}
IDEMPOTENCY_KEY = {"type": "string", "pattern": "^[A-Za-z0-9._:-]{8,128}$"}


def _command(required: dict, **optional) -> dict:
    return object_schema(
        {"idempotency_key": IDEMPOTENCY_KEY, **required, **optional}, ("idempotency_key", *required)
    )


COMMAND_BODIES = {
    "create_schedule_run": _command(
        {"source_run_id": _id("RUN"), "policy_id": _id("POL"), "budget_seconds": _BUDGET},
        purpose=_PURPOSE,
    ),
    "create_scenario": _command(
        {"source_run_id": _id("RUN"), "changes": _CHANGES, "budget_seconds": _BUDGET}
    ),
    "create_amendment": _command(
        {
            "plan_id": _id("PLN"),
            "expected_version": _VERSION,
            "change": object_schema(_AMENDMENT, _AMENDMENT),
            "reason": _text(2000),
        }
    ),
    "create_disruption_claim": _command(
        {
            "goal_id": _id("GOAL"),
            "unit_ids": _ids("UNIT", 200),
            "cause": {"type": "string", "enum": sorted(TAXONOMY)},
            "evidence_ids": {
                "type": "array",
                "maxItems": 50,
                "uniqueItems": True,
                "items": {"type": "string", "pattern": "^(?:DEF-|EVT-|AIV-|DEFECT:)?[0-9a-f]{64}$"},
            },
            "notes": {"type": "string", "maxLength": 2000},
        },
        origin_team=_TEAM,
        executing_team=_TEAM,
        supersedes=_id("CLM"),
        predecessor_job_id=_id("JOB"),
    ),
    "create_excusal_decision": _command(
        {
            "claim_ids": _ids("CLM", 200),
            "decision": _choice("APPROVED REJECTED PENDING"),
            "unit_ids": _ids("UNIT", 200, minimum=0),
            "notes": _text(2000),
            "expected_version": _VERSION,
        },
        review_track=_choice("STANDARD PLAN_CHURN"),
        supersedes=_id("DEC"),
    ),
    "create_ie_review": _command(
        {
            "job_id": _id("JOB"),
            "standard_revision": _text(64),  # R11a-03
            "proposal_kind": _choice("DURATION CREW_DEMAND CERT_REQUIREMENT PRECEDENCE DATA_DEFECT"),
            "proposed_correction": _text(2000),
            "reason": _text(2000),
        }
    ),
    # A-57. A report is evidence only. A reported predecessor must name a job on the same line.
    "create_reported_observation": _command(
        {
            "job_id": _id("JOB"),
            "kind": _choice("COMPLETED BLOCKED"),
            "effective_at": _TIMESTAMP,
            "notes": _text(400),
        },
        phase_id=_id("PHS"),
        reason=_choice(
            "PREDECESSOR WRONG_PREDECESSOR MISSING_PREDECESSOR UNKNOWN_PREDECESSOR "
            "MISSING_TOOL MISSING_KIT MISSING_PART LATE_PART SEARCHING_FOR_PARTS LOST_PART "
            "WRONG_ETRAC_JOB MECHANIC_DAMAGE QA LIAISON"
        ),
        predecessor_soi=_text(40),
        predecessor_job_id=_id("JOB"),
        item_ref=_text(160),
    ),
    "create_explanation": _command(
        {"plan_id": _id("PLN"), "candidate_ids": _ids("ASG", 20)}, locale=_choice("en-US")
    ),
    "create_dispatch_check": _command({"plan_id": _id("PLN"), "assignment_ids": _ids("ASG", 50)}),
}
