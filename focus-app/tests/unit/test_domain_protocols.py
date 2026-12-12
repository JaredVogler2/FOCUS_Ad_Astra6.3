"""Stage 02 service boundaries, including the reviewed signatures in P02-16 and P02-25–27."""

import subprocess
import sys
from collections.abc import Iterable, Mapping
from contextlib import AbstractContextManager
from datetime import datetime
from inspect import Parameter, signature
from pathlib import Path
from typing import Protocol, get_type_hints

import pytest

from focus import domain
from focus.contracts import services


def test_service_import_needs_no_domain_implementation_or_site_packages():
    code = """
import sys
import focus.contracts.services
assert {name for name in sys.modules if name.startswith("focus.")} == {
    "focus.contracts", "focus.contracts.services"
}
"""
    subprocess.run(
        [sys.executable, "-B", "-E", "-S", "-c", code],
        cwd=Path(__file__).resolve().parents[2],
        check=True,
        timeout=10,
    )


@pytest.mark.parametrize(
    "protocol,methods",
    [
        (services.Eligibility, "check"),
        (services.CalendarService, "eligible"),
        (services.Graph, "release_requirements"),
        (services.Duration, "resolve"),
        (services.DutyLedger, "plan commit book remove swap transaction"),
        (services.CrewSelector, "choose_crew"),
        (services.EconomicsRegistry, "derive_priority_weights"),
        (services.EconomicsEvaluator, "aircraft_completions line_costs summarize objective_status"),
        (services.MaxOptimizer, "run"),
        (services.Orchestrator, "plan"),
        (services.IndependentValidator, "validate"),
        (services.Publisher, "publish recover"),
        (services.Dispatch, "assess_action dispatch_check"),
        (services.Performance, "evaluate"),
    ],
)
def test_public_services_are_typed_protocols(protocol, methods):
    assert Protocol in protocol.__bases__
    # Resolve the TYPE_CHECKING references here, keeping domain imports out of
    # the services module. This catches stale records and missing return types.
    names = {name: getattr(domain, name) for name in domain.__all__}
    names.update({t.__name__: t for t in (Iterable, Mapping, AbstractContextManager, datetime)})
    parameters = {t.__name__: t for t in protocol.__type_params__}
    for name in methods.split():
        method = getattr(protocol, name)
        hints = get_type_hints(method, globalns=vars(services) | names, localns=parameters)
        assert hints.keys() == (signature(method).parameters.keys() - {"self"}) | {"return"}


def test_calendar_and_duration_use_their_admitted_inputs():
    assert tuple(signature(services.CalendarService.eligible).parameters) == ("self", "line", "shift")
    duration = signature(services.Duration.resolve)
    assert tuple(duration.parameters) == ("self", "job", "policy", "snapshot")
    assert duration.return_annotation == "DurationEstimate | Unavailable"


def test_crew_can_plan_without_committing():
    plan = signature(services.DutyLedger.plan)
    assert plan == signature(services.DutyLedger.book)
    assert (
        plan.return_annotation == signature(services.DutyLedger.commit).parameters["booking"].annotation
    )
    choose = signature(services.CrewSelector.choose_crew)
    assert choose.parameters["exact_crew"].kind is Parameter.KEYWORD_ONLY
    assert choose.return_annotation == "tuple[CrewChoice | None, str]"


def test_planning_and_validation_bind_policy_and_purpose():
    plan = signature(services.Orchestrator.plan)
    plan.bind(None, "ctx", "services", purpose="FORECAST", requested_mode="full", budget=30)
    assert plan.return_annotation == "tuple[CandidatePlan, ValidationReceipt, PlanningDecision]"
    validate = signature(services.IndependentValidator.validate)
    bound = validate.bind(None, "snapshot", "policy", "candidate", purpose="FORECAST")
    bound.apply_defaults()
    assert bound.arguments["policy"] == "policy"
    assert bound.arguments["kind"] == "FINAL"
    with pytest.raises(TypeError):
        validate.bind(None, "snapshot", "candidate", "FORECAST", "FINAL")


def test_publisher_requires_an_explicit_role_boundary():
    publish = signature(services.Publisher.publish)
    args = (None, "candidate", "EXECUTABLE", "key")
    for until in ("readback", "accepted"):
        publish.bind(*args, until=until)
    with pytest.raises(TypeError):
        publish.bind(*args)
    with pytest.raises(TypeError):
        publish.bind(*args, "accepted")
