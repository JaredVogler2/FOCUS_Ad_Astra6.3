"""Project the real worker wire for two different purposes at the second shift.

The synthetic source includes late parts, split work, support, changed shifts
and an accepted prior plan with assignments to account for in the new shift.
"""

from collections import Counter
from datetime import timedelta
from fractions import Fraction
from importlib import import_module
from itertools import groupby
from operator import itemgetter

import pytest

from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_store import Snapshots
from focus.engine.model import EngineContext
from focus.engine.schedule_cli import _launch
from focus.money import display_cents, display_decimal
from focus.publication.projections import (
    _commitments,
    manifest,
    read_model_rows,
    rows_from_document,
)
from focus.publication.serializer import prepare_plan, read_document
from focus.timebase import from_minute
from focus.validation.decode import decode_candidate


@pytest.fixture(params=["EXECUTABLE", "FORECAST"], scope="module")
def second_shift(tmp_path_factory, request):
    scene = import_module("evidence.17.previous_shift")
    services, prior, cut = scene.prepare(
        tmp_path_factory.mktemp("read-model"), purpose=request.param, late_part=True
    )
    result = _launch(
        services,
        {
            "source_run": cut.source_run_id,
            "purpose": request.param,
            "budget_seconds": 30,
            "max_moves": 0,
            "solver_enabled": False,
        },
    )
    assert result["status"] == "ok"
    plans = services.repositories.plans
    candidate = decode_candidate(plans.read_candidate(cut.scope, result["candidate_id"]))
    raw, _ = prepare_plan(candidate, cut, incumbent=prior)
    return cut, prior, candidate, raw, read_model_rows(raw)


def test_no_secondary_reads_or_search(second_shift, monkeypatch):
    cut, prior, candidate, raw, expected = second_shift

    def forbidden(*args, **kwargs):
        pytest.fail("Projection attempted to retrieve facts outside the publication")

    monkeypatch.setattr(FixtureStore, "get", forbidden)
    monkeypatch.setattr(Snapshots, "_get", forbidden)
    monkeypatch.setattr(EngineContext, "from_snapshot", forbidden)
    doc = read_document(raw)
    assert rows_from_document(doc) == expected == read_model_rows(raw)
    plan_id = "PLN-" + "c" * 64
    counts, digest = manifest(plan_id, expected)
    assert counts == {
        "PlanAssignment": len(candidate.assignments),
        "PlanCrewMember": sum(len(a.crew) for a in candidate.assignments),
        "PlanDuty": len(candidate.duties),
        "PlanJobDisposition": len(cut.census.jobs),
        "PlanAircraftOutcome": len(cut.census.lines),
        "CommitmentResult": len(prior.assignments),
    }
    assert all(counts.values())
    assert manifest(plan_id, {k: rows[::-1] for k, rows in expected.items()}) == (counts, digest)


def test_complete_inventory_and_reasons(second_shift):
    cut, _, candidate, _, model = second_shift
    inventory = {row["JobId"]: row for row in model["PlanJobDisposition"]}
    assert inventory.keys() == cut.census.by_id.keys()
    assert {"BLOCKED", "VERIFIED_COMPLETE"} <= {row["Disposition"] for row in inventory.values()}
    for fact in candidate.dispositions:
        job = cut.census.by_id[fact["job"]]
        projected = inventory[fact["job"]]
        assert projected["LineNumber"] == job.key.line and projected["Soi"] == job.key.native_id
        assert projected["Team"] == job.team
        assert projected["Disposition"] == fact["disposition"]
        if fact["disposition"] not in {"SCHEDULED", "VERIFIED_COMPLETE"}:
            assert projected["ReasonCode"] == fact["reason"].partition(":")[0]
        minute = fact["release_minute"]
        assert projected["ReleaseUtc"] == (from_minute(minute) if minute is not None else None)
    for outcome in model["PlanAircraftOutcome"]:
        opened = [
            row
            for row in inventory.values()
            if row["LineNumber"] == outcome["LineNumber"] and row["Disposition"] != "VERIFIED_COMPLETE"
        ]
        assert outcome["OpenJobs"] == len(opened)
        assert outcome["UnplannedOpenJobs"] == sum(
            row["Disposition"] not in {"SCHEDULED", "CONDITIONAL"} for row in opened
        )


def test_named_crew_conditions_and_segment_effort(second_shift):
    cut, _, candidate, _, model = second_shift
    forecast = candidate.purpose == "FORECAST"
    crew = model["PlanCrewMember"]
    assert any(r["IsSynthetic"] for r in crew) == forecast
    assert {(r["AssignmentId"], r["PersonId"], r["RoleCode"], r["QualificationSha"]) for r in crew} == {
        (a.id, m.person.id, m.role, m.qualification_sha) for a in candidate.assignments for m in a.crew
    }
    phases = {p.id: p for p in cut.sections["phases"]}
    terms = {r["LineNumber"]: r for r in model["PlanAircraftOutcome"]}
    rows = model["PlanAssignment"]
    assert max(Counter(row["PhaseId"] for row in rows).values()) > 1
    assert {
        "REWORK_P75",
        "FLOW_STANDARD",
        "REMAINING_ACTUAL",
        "QA_POLICY_IP",
        "QA_POLICY_FINAL",
        "BUYOFF_POLICY",
    } <= {r["DurationBasis"] for r in rows}
    if forecast:
        assert any("PART_CONDITIONAL" in (r["ConditionalReasons"] or "") for r in rows)
    for item, row in zip(candidate.assignments, rows, strict=True):
        phase = phases[row["PhaseId"]]
        elapsed = (item.end - item.start) // timedelta(minutes=1)
        assert row["ElapsedMinutes"] == elapsed
        assert row["StandardPersonMinutesDisplay"] == display_decimal(
            Fraction(phase.standard_person_minutes) * elapsed / phase.elapsed_minutes
        )
        assert row["CrewSize"] == len(item.crew)
        assert row["Conditional"] == bool(item.conditional_reasons)
        assert row["ConditionalReasons"] == (";".join(item.conditional_reasons) or None)
        assert row["CommitmentOutcome"] == candidate.receipt["assignment_commitments"].get(item.id)
        weight = terms[item.phase.job.line]["CriticalityDisplay"]
        assert row["CriticalityDisplay"] == (weight if forecast else None)
    for _, duties in groupby(model["PlanDuty"], itemgetter("PersonId")):
        ordered = list(duties)
        assert [r["DutySeq"] for r in ordered] == list(range(1, len(ordered) + 1))
        assert ordered == sorted(ordered, key=itemgetter("StartUtc"))
    if forecast:
        assert any(row["Kind"] == "TRAVEL" for row in model["PlanDuty"])


def test_money_is_rounded_only_for_display_and_unknown_is_distinct(second_shift):
    cut, _, candidate, _, model = second_shift
    terms = cut.sections["economics"]
    rows = model["PlanAircraftOutcome"]
    assert {r["LineNumber"] for r in rows} == set(terms)
    assert any(r["CostState"] == "UNKNOWN" and r["CostUnknownReason"] for r in rows)
    if candidate.purpose == "FORECAST":
        assert any(r["MinutesLate"] and r["MinutesLate"] % 1440 for r in rows)
    for row in rows:
        term = terms[row["LineNumber"]]
        assert row["CustomerCode"] == term.customer_code
        assert row["MinorModel"] == str(term.minor_model)
        assert row["DailyRateCentsDisplay"] == display_cents(term.daily_rate_cents)
        assert row["RateAuthority"] == term.authority
        assert row["DueUtc"] == from_minute(term.due_minute)
        if row["FinishUtc"] is None:
            assert row["MinutesLate"] is row["ControllableCostCentsDisplay"] is None
            assert row["CostState"] == "UNKNOWN"
        else:
            minutes = max(0, (row["FinishUtc"] - row["DueUtc"]) // timedelta(minutes=1))
            assert row["MinutesLate"] == minutes
            assert row["ControllableCostCentsDisplay"] == display_cents(
                term.daily_rate_cents * Fraction(minutes, 1440)
            )


def test_prior_assignment_audit_including_withdrawn_work(second_shift):
    _, prior, candidate, _, model = second_shift
    rows = model["CommitmentResult"]
    assert [r["Ordinal"] for r in rows] == list(range(1, len(rows) + 1))
    assert {"KEPT", "OUT_OF_HORIZON", "MERGED"} <= {r["Outcome"] for r in rows}
    results = {item.incumbent_assignment_id: item for item in candidate.commitment_results}
    assert len(rows) == len(results) == len(prior.assignments)
    assert [r["IncumbentAssignmentId"] for r in rows] == sorted(results)
    for row in rows:
        item = results[row["IncumbentAssignmentId"]]
        assert row["JobId"] == item.job and row["PhaseId"] == item.phase
        assert row["Outcome"] == item.outcome and row["Reason"] == item.reason
        assert row["Attempt1Result"] == item.attempt1 and row["Attempt2Result"] == item.attempt2
        assert row["NewAssignmentId"] == item.new_assignment_id

    # A withdrawn job no longer has its own current inventory label.
    one = candidate.commitment_results[0]
    labels = {
        "jobs": {row["JobId"]: {"line": row["LineNumber"]} for row in model["PlanJobDisposition"]},
        "prior_lines": {one.job: 901},
    }
    del labels["jobs"][one.job]
    assert all(
        row["LineNumber"] == 901 for row in _commitments(candidate, labels) if row["JobId"] == one.job
    )
