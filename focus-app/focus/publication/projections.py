"""Build a deterministic, scoped relational display from the accepted bytes alone."""

from __future__ import annotations

from collections import Counter
from fractions import Fraction

from focus.codec import strict_loads
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.fixture_access import fixture_store
from focus.data.plan_store import _PROJECTION_KEYS, Projection, projection_sha
from focus.data.publication_projections import check_rows, current_ids
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.economics.evaluator import outcome_states
from focus.ids import require_id
from focus.money import display_cents, display_decimal
from focus.runtime import Services, WorkerRun, build_services
from focus.timebase import from_minute, to_minute


def _instant(minute):
    return None if minute is None else from_minute(minute)


def _cents(value):
    return None if value is None else display_cents(value)


def _weight(value):
    return None if value is None else display_decimal(value)


def _dispositions(plan, jobs, opened, unplaced):
    if len(plan.dispositions) != len(jobs):
        raise ValueError("INCOMPLETE_JOB_INVENTORY")
    for record in plan.dispositions:
        job = record["job"]
        label = jobs[job]
        line = label["line"]
        disposition = record["disposition"]
        reason = record["reason"]
        if disposition != "VERIFIED_COMPLETE":
            opened[line] += 1
            if disposition not in ("SCHEDULED", "CONDITIONAL"):
                if not reason:
                    raise ValueError("MISSING_DISPOSITION_REASON")
                unplaced[line] += 1
        code, _, detail = (reason or "").partition(":")
        if disposition == "CONDITIONAL" and not code:
            raise ValueError("CONDITIONAL_LABEL_MISSING")
        yield {
            "JobId": job,
            "LineNumber": line,
            "Soi": label["soi"],
            "Team": label["team"],
            "Disposition": disposition,
            "ReasonCode": code or None,
            "ReasonDetail": detail.lstrip() or None,
            "ReleaseUtc": _instant(record["release_minute"]),
        }


def _aircraft(plan, labels, criticality, opened, unplaced):
    economics = {row.line: row for row in labels["economics"]}
    if (
        len(economics) != len(labels["economics"])
        or len(plan.aircraft_outcomes) != len(economics)
        or economics.keys() != criticality.keys()
        or not opened.keys() <= economics.keys()
    ):
        raise ValueError("INCOMPLETE_AIRCRAFT_INVENTORY")
    for row in plan.aircraft_outcomes:
        line = row["line"]
        finish, cost = row["completion"], row["cost"]
        term, fact = economics[line], criticality[line]
        if cost.line != line or finish.line != line:
            raise ValueError("COST_LINE_MISMATCH")
        marginal = fact["cost_per_day_usd"]
        yield {
            "LineNumber": line,
            "CustomerCode": term.customer_code,
            "MinorModel": None if term.minor_model is None else str(term.minor_model),
            "DueUtc": _instant(term.due_minute),
            "FinishUtc": _instant(finish.finish_minute),
            "MinutesLate": cost.delay_minutes,
            "RateAuthority": None if term.authority == "UNKNOWN" else term.authority,
            "DailyRateCentsDisplay": _cents(term.daily_rate_cents),
            **outcome_states(cost, finish),
            "ControllableCostCentsDisplay": _cents(cost.controllable_cents),
            "UnavoidableCostCentsDisplay": _cents(cost.unavoidable_cents),
            "MarginalDayCostCentsDisplay": _cents(None if marginal is None else marginal * 100),
            "CriticalityState": fact["state"],
            "CriticalityDisplay": _weight(fact["weight"]),
            "OpenJobs": opened[line],
            "UnplannedOpenJobs": unplaced[line],
        }


def _activity(plan, labels, criticality, crew):
    synthetic = set(labels["synthetic"])
    commitments = plan.receipt["assignment_commitments"]
    for a in plan.assignments:
        job = a.phase.job
        phase_id = a.phase.id
        phase = labels["phases"][phase_id]
        elapsed = to_minute(a.end) - to_minute(a.start)
        standard = Fraction(phase["standard_person_minutes"] * elapsed, phase["elapsed_minutes"])
        for member in a.crew:
            person_id = member.person.id
            virtual = person_id in synthetic or member.person.namespace.startswith("virtual:")
            if virtual and plan.purpose == "EXECUTABLE":
                raise ValueError("SYNTHETIC_PERSON_IN_EXECUTABLE_PLAN")
            crew.append(
                {
                    "AssignmentId": a.id,
                    "PersonId": person_id,
                    "RoleCode": member.role,
                    "IsSynthetic": virtual,
                    "QualificationSha": member.qualification_sha,
                }
            )
        yield {
            "AssignmentId": a.id,
            "JobId": job.id,
            "PhaseId": phase_id,
            "PhaseKind": a.phase.kind,
            "SegmentOrdinal": a.segment,
            "LineNumber": job.line,
            "Soi": job.native_id,
            "Team": a.pool.team,
            "ShiftId": a.shift_id,
            "ShiftDate": a.pool.shift_date,
            "ShiftNumber": a.pool.shift_number,
            "StartUtc": a.start,
            "EndUtc": a.end,
            "ElapsedMinutes": elapsed,
            "StandardPersonMinutesDisplay": display_decimal(standard),
            "DurationBasis": phase["basis"],
            "CrewSize": len(a.crew),
            "Conditional": bool(a.conditional_reasons),
            "ConditionalReasons": ";".join(a.conditional_reasons) or None,
            "CommitmentOutcome": commitments.get(a.id),
            # No per-phase search rank is preserved by the current optimizer.
            "CostOfDelayRankDisplay": None,
            # D-29 defines job criticality only from its aircraft's forecast.
            "CriticalityDisplay": (
                _weight(criticality[job.line]["weight"]) if plan.purpose == "FORECAST" else None
            ),
        }


def _duties(plan):
    # Duties for a person cannot overlap. Count all kinds, including locked carry-in.
    person = None
    for d in sorted(plan.duties, key=lambda d: (d.person.id, d.start, d.end)):
        ident = d.person.id
        if ident != person:
            seq = 0
            person = ident
        seq += 1
        yield {
            "PersonId": ident,
            "DutySeq": seq,
            "Kind": d.kind,
            "StartUtc": d.start,
            "EndUtc": d.end,
            "ShiftId": d.shift_id,
            "AssignmentId": d.assignment_id,
            "FromLine": d.from_line,
            "ToLine": d.to_line,
            "RegularMinutes": d.regular_minutes,
            "OvertimeMinutes": d.ot_minutes,
        }


def _commitments(plan, labels):
    jobs = labels["jobs"]
    records = sorted(plan.commitment_results, key=lambda r: r.incumbent_assignment_id)
    for i, item in enumerate(records, 1):
        # Withdrawn work has no row in the current census. Its line is independently
        # bound to the prior assignment before signing, never inferred from an ID.
        line = jobs[item.job]["line"] if item.job in jobs else labels["prior_lines"][item.job]
        yield {
            "Ordinal": i,
            "LineNumber": line,
            "JobId": item.job,
            "PhaseId": item.phase,
            "IncumbentAssignmentId": item.incumbent_assignment_id,
            "DayOffset": item.day_offset,
            "Outcome": item.outcome,
            "Attempt1Result": item.attempt1,
            "Attempt2Result": item.attempt2,
            "Reason": item.reason,
            "NewAssignmentId": item.new_assignment_id,
        }


def read_model_rows(plan_payload: bytes) -> Projection:
    """No source replay, optimization, data access, clock or mutable head lookup."""
    from focus.publication.serializer import read_document

    return rows_from_document(read_document(plan_payload))


def rows_from_document(doc: dict) -> Projection:
    """Reuse an already decoded publication document on the signer's hot path."""
    plan, labels = doc["plan"], doc["labels"]
    if plan.purpose not in ("EXECUTABLE", "FORECAST") or plan.purpose != doc["purpose"]:
        raise ValueError("PURPOSE_NOT_PUBLISHABLE")
    # E_ECONOMICS independently validated the whole, exact per-plan report.
    criticality = {row["line"]: row for row in plan.receipt["criticality"]["lines"]}
    opened, unplaced = Counter(), Counter()
    inventory = list(_dispositions(plan, labels["jobs"], opened, unplaced))
    crew = []
    return {
        "PlanAssignment": list(_activity(plan, labels, criticality, crew)),
        "PlanCrewMember": crew,
        "PlanDuty": list(_duties(plan)),
        "PlanJobDisposition": inventory,
        "PlanAircraftOutcome": list(_aircraft(plan, labels, criticality, opened, unplaced)),
        "CommitmentResult": list(_commitments(plan, labels)),
    }


def manifest(plan_id: str, model: Projection) -> tuple[dict[str, int], str]:
    """Bind every group, even when empty, to the same plan ID as the store."""
    return {name: len(model.get(name, ())) for name in _PROJECTION_KEYS}, projection_sha(plan_id, model)


def verify(services: Services, plan_id: str) -> tuple[str, str, bool]:
    """Worker-side row integrity. No signing secret or compressed artifact is read."""
    cfg = services.settings
    if cfg.role not in ("signer", "app"):
        raise SqlError("ROLE_MISMATCH")
    if services.policies.planning.str("publication.read_model_domain") != "FOCUS_DISPLAY_V1":
        raise SqlError("SIGNATURE_DOMAIN_INVALID")
    return check_rows(services.repositories.plans, cfg.scope_key, plan_id)


def _inspect(services, plan_id, rebuild):
    if rebuild:
        from focus.publication.service import rebuild_display

        result = rebuild_display(services, plan_id)
    else:
        result = verify(services, plan_id)
    saved, actual, matches = result
    return {
        "plan_id": plan_id,
        "manifest_sha": saved,
        "rehashed_sha": actual,
        "verified": matches,
        **({"status": "ok"} if matches else {"status": "error", "code": "READ_MODEL_MISMATCH"}),
    }


def worker_rebuild(services: Services, run: WorkerRun) -> dict:
    if (
        services.settings.role != "signer"
        or run.role != "signer"
        or run.kind != "rebuild_projection"
        or run.scope_key != services.settings.scope_key
    ):
        raise SqlError("ROLE_MISMATCH")
    if run.cancel_requested_at is not None:
        return {"status": "blocked", "code": "CANCELLED"}
    try:
        request = strict_loads(run.request_payload)
        if type(request) is not dict or request.keys() - {"plan_id", "_server"}:
            raise ValueError
        plan_id = require_id(request["plan_id"], "PLN")
    except (KeyError, ValueError):
        raise SqlError("INVALID_ARGUMENTS") from None
    return _inspect(services, plan_id, True)


@_guard
def command(argv):
    parser = _Parser("project")
    select = parser.add_mutually_exclusive_group(required=True)
    select.add_argument("--plan")
    select.add_argument("--current-plans", action="store_true")
    parser.add_argument("--rebuild", action="store_true")
    args = parser.parse_args(argv)
    if args.plan is not None:
        try:
            require_id(args.plan, "PLN")
        except ValueError:
            raise InvalidArguments() from None
    cfg = load_settings()
    expected_role = "signer" if args.rebuild else "app"
    if cfg.role != expected_role:
        return {"status": "unavailable", "code": expected_role.upper() + "_ROLE_REQUIRED"}
    store = fixture_store(cfg)
    if store is None:
        return {"status": "unavailable", "code": "DISPOSABLE_REPLICA_REQUIRED"}
    services = build_services(cfg, repositories=RuntimeRepositories(store))
    try:
        if args.plan is not None:
            return _inspect(services, args.plan, args.rebuild)
        plans = current_ids(services.repositories.plans, cfg.scope_key)
        if not plans:
            return {"status": "unavailable", "code": "NO_CURRENT_PLAN"}
        results = [_inspect(services, plan_id, args.rebuild) for plan_id in plans]
        if not all(item["verified"] for item in results):
            return {"status": "error", "code": "READ_MODEL_MISMATCH", "plans": results}
        return {"status": "ok", "plans": results}
    except (SqlError, ValueError) as exc:
        return {"status": "error", "code": getattr(exc, "code", "READ_MODEL_MISMATCH")}
