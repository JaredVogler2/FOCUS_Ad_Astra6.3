"""Stage 02 source and scheduling records, with adjudicated stage 08–12 contracts."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest

from focus.codec import NaiveDatetimeError, canonical_bytes, decode_canonical
from focus.contracts.runs import (
    Availability,
    CSFact,
    DurationEstimate,
    Edge,
    EvidenceRef,
    Holding,
    Job,
    Phase,
    PlanningSnapshot,
    ReleaseMilestone,
    RequirementBundle,
    ReworkLink,
    RoleDemand,
    Shift,
    SourceDataset,
    SourceRun,
    Unavailable,
)
from focus.ids import JobKey, PersonKey, PhaseKey, PoolKey, TransportIndex, digest_id
from focus.timebase import Interval

_CUT = datetime(2026, 10, 26, 9, 40, tzinfo=UTC)
_SCOPE = "SITE=DEMO;PROGRAM=787"
_RUN = digest_id("RUN", (_SCOPE, "fixture-1"))
_DS = digest_id("DS", (_RUN, "cs_windows"))
_SHA = "c" * 64
_JOB = JobKey("DEMO", "787", 1301, "Order ", None, None, None, None)
_POLICY = "POL-" + _SHA


def test_run_receipts_are_immutable_and_scoped():
    dataset = SourceDataset(
        _DS, _RUN, "cs_windows", "demo", True, "ROWS", 2, _SHA, _SHA, _SHA, _CUT, None, Decimal("0.02")
    )
    run = SourceRun(
        _RUN, _SCOPE, "fixture-1", "FIXTURE", "COMPLETE", _CUT, _CUT, _CUT, (dataset,), _SHA
    )
    assert decode_canonical(canonical_bytes(run), SourceRun) == run
    with pytest.raises(FrozenInstanceError):
        dataset.name = "other"
    with pytest.raises(ValueError):
        replace(dataset, rows_captured=0)
    with pytest.raises(ValueError):
        replace(run, datasets=(dataset, dataset))
    with pytest.raises(ValueError):
        replace(run, manifest_sha=None)
    with pytest.raises(ValueError):
        replace(run, capture_end=_CUT - timedelta(seconds=1))
    other = digest_id("RUN", (_SCOPE, "other"))
    wrong_cut = replace(dataset, id=digest_id("DS", (other, dataset.name)), run_id=other)
    with pytest.raises(ValueError):
        replace(run, datasets=(wrong_cut,))


def test_evidence_zero_based_ordinal_and_utc_clock():
    ref = EvidenceRef(_DS, 0, None, _SHA, _SHA, _SHA, _CUT, None, _RUN)
    assert decode_canonical(canonical_bytes(ref), EvidenceRef) == ref
    with pytest.raises(NaiveDatetimeError):
        replace(ref, source_clock=_CUT.replace(tzinfo=None))
    with pytest.raises(ValueError):
        replace(ref, ordinal=-1)


def test_bundle_and_holding_keep_unknown_distinct():
    required = RequirementBundle((("C1", "C2"), ("C3",)), "MECHANIC", 0, "required", ())
    with pytest.raises(ValueError):
        replace(required, groups=())
    none = replace(required, groups=(), census="affirmatively_none")
    assert canonical_bytes(none) != canonical_bytes(replace(none, census="unknown"))
    holding = Holding(
        "PER-" + _SHA, "C1", "ACTIVE", _CUT, None, None, "UNKNOWN", None, "BAD_EXPIRY", None
    )
    assert decode_canonical(canonical_bytes(holding), Holding) == holding
    with pytest.raises(ValueError):
        replace(holding, validity="BOUNDED", valid_to=_CUT, expiry_problem=None)


def test_shift_natural_key_and_physical_bounds():
    shift = Shift(
        "DEMO:2026-10-26:S1",
        "DEMO",
        date(2026, 10, 26),
        1,
        100,
        200,
        ((100, 150), (160, 200)),
        ((150, 160, "BREAK"),),
        ((200, 220),),
        90,
        90,
        90,
        80,
        190,
        20,
        False,
    )
    assert decode_canonical(canonical_bytes(shift), Shift) == shift
    with pytest.raises(ValueError):
        replace(shift, id="bad")
    with pytest.raises(ValueError):
        replace(shift, end=100)
    with pytest.raises(ValueError):
        replace(shift, regular_windows=((100, 150), (140, 180)))


def test_jobs_preserve_invalid_source_values_and_unknowns():
    job = Job(
        _JOB,
        "OPEN",
        None,
        "007",
        None,
        None,
        None,
        None,
        -1,
        0,
        _CUT,
        None,
        None,
        None,
        None,
        "BLOCKED",
        ("FLOW_CREW_INVALID",),
    )
    restored = decode_canonical(canonical_bytes(job), Job)
    assert restored.key.native_id == "Order "
    assert (restored.team, restored.flow_standard, restored.total_mechanics) == (None, -1, 0)
    with pytest.raises(ValueError):
        replace(job, remaining_elapsed=0)


def test_duration_is_per_job_and_elapsed_is_exact():
    estimate = DurationEstimate(
        _JOB.transport_id,
        41,
        Fraction(81, 2),
        2,
        82,
        "ELAPSED_ACTIVE_EPISODES",
        "P75",
        "DUR-" + _SHA,
        "EXACT",
        _POLICY,
        _SHA,
        (),
    )
    assert decode_canonical(canonical_bytes(estimate), DurationEstimate) == estimate
    with pytest.raises(ValueError):
        replace(estimate, elapsed_minutes=40)
    with pytest.raises(ValueError):
        replace(estimate, crew_size=0)
    missing = Unavailable(_JOB.transport_id, ("FLOW_CREW_INVALID",), None)
    assert missing.crew_size is None
    with pytest.raises(ValueError):
        replace(missing, reasons=())


def test_phase_release_has_no_work_or_crew():
    key = PhaseKey(_JOB, "RELEASE", 0)
    release = Phase(
        key,
        key.transport_id,
        _JOB.transport_id,
        _JOB.line,
        "RELEASE",
        0,
        0,
        0,
        0,
        0,
        (),
        "COMPLETE",
        None,
        _CUT,
        False,
        None,
        None,
        None,
        None,
        "Complete",
    )
    assert decode_canonical(canonical_bytes(release), Phase) == release
    with pytest.raises(ValueError):
        replace(release, elapsed_minutes=1)
    with pytest.raises(ValueError):
        replace(release, line=1302)


def test_edge_preserves_signed_lag_and_raw_hardness_outside_identity():
    pred, succ = "PHS-" + "1" * 64, "PHS-" + "2" * 64
    identity = (pred, succ, "FS", -3, "BRIDGED_PNET")
    edge = Edge(
        digest_id("EDG", identity),
        pred,
        succ,
        "FS",
        -3,
        False,
        "TEMPLATE",
        "BRIDGED_PNET",
        "F-S",
        "N",
        None,
        2,
        (),
    )
    assert decode_canonical(canonical_bytes(edge), Edge) == edge
    assert replace(edge, hard=True, raw_hard="Y").id == edge.id
    with pytest.raises(ValueError):
        replace(edge, bridged_task_count=0)
    with pytest.raises(ValueError):
        replace(edge, lag_minutes=0)


def test_reopened_without_ecd_has_no_floor():
    milestone = ReleaseMilestone(
        digest_id("REL", ("PART", 1301, 7)),
        "R:PART:7",
        "PART",
        1301,
        "Part 7",
        "UNKNOWN",
        "NONE",
        None,
        None,
        _CUT,
        (_JOB.transport_id,),
        ("UNKNOWN_ECD",),
        (),
        7,
    )
    assert decode_canonical(canonical_bytes(milestone), ReleaseMilestone) == milestone
    with pytest.raises(ValueError):
        replace(milestone, status="unknown")
    with pytest.raises(ValueError):
        replace(milestone, status="REVOKED")
    with pytest.raises(ValueError):
        replace(milestone, status="CONFIRMED", ready_at=_CUT)


def test_due_station_keeps_proxy_day_and_due_instant_separate():
    fact = CSFact(
        1301,
        "744",
        744,
        True,
        "ADMITTED",
        None,
        9,
        (9,),
        "A",
        None,
        None,
        _CUT.date(),
        None,
        None,
        date(2026, 10, 28),
        "RESOLVED",
        "CONFIRMED",
        _CUT,
        _CUT.date(),
        None,
        date(2026, 10, 30),
        datetime(2026, 10, 31, 4, tzinfo=UTC),
        _DS,
        (0,),
    )
    assert decode_canonical(canonical_bytes(fact), CSFact) == fact
    with pytest.raises(ValueError):
        replace(fact, is_due_station=False)


def test_snapshot_keeps_separate_immutable_incumbent_references():
    heads = {"EXECUTABLE": "PLN-" + _SHA, "FORECAST": None}
    snapshot = PlanningSnapshot(
        id="SNP-" + _SHA,
        source_run_id=_RUN,
        policy_id=_POLICY,
        namespace="FIXTURE",
        census=(),
        jobs=(),
        phases=(),
        edges=(),
        durations=(),
        role_demands=(),
        requirements=(),
        holdings=(),
        pools=(),
        availability=(),
        calendars=(),
        shifts=(),
        raw_cs_rows=(),
        cs_facts=(),
        shortages=(),
        release_milestones=(),
        rework_links=(),
        economics=(),
        carry_in=(),
        incumbent_plan_id=heads,
        readiness_gaps=(),
        transport_index=TransportIndex(),
        sha=_SHA,
    )
    assert decode_canonical(canonical_bytes(snapshot), PlanningSnapshot) == snapshot
    heads["EXECUTABLE"] = None
    assert snapshot.incumbent_plan_id["EXECUTABLE"] == "PLN-" + _SHA
    with pytest.raises(TypeError):
        snapshot.incumbent_plan_id["FORECAST"] = "other"
    with pytest.raises(ValueError):
        replace(snapshot, incumbent_plan_id={"EXECUTABLE": None})


def test_availability_keeps_unknown_presence_separate_from_absent():
    member = Availability(
        PersonKey("0000001", "fixture-demo"),
        PoolKey("DEMO", "T1", _CUT.date(), 1, _RUN),
        (Interval(_CUT, _CUT + timedelta(minutes=60)),),
        (),
        (),
        60,
        0,
        None,
        "SCHEDULED_ROSTER",
        (),
    )
    assert decode_canonical(canonical_bytes(member), Availability) == member
    assert canonical_bytes(member) != canonical_bytes(replace(member, presence=False))
    with pytest.raises(ValueError):
        replace(member, ot_cap=-1)


def test_role_demand_requires_a_matching_bundle():
    bundle = RequirementBundle((("A",),), "MECHANIC", 2, "required", ())
    demand = RoleDemand("T1", "MECHANIC", 2, bundle)
    assert decode_canonical(canonical_bytes(demand), RoleDemand) == demand
    with pytest.raises(ValueError):
        replace(demand, count=1)


def test_unresolved_rework_cannot_inject_an_edge():
    link = ReworkLink(
        1301,
        _JOB.transport_id,
        _JOB.native_id,
        None,
        None,
        None,
        None,
        None,
        "UNRESOLVED",
        "NONE",
        None,
        ("REWORK_ROOT_UNRESOLVED",),
        (),
    )
    assert decode_canonical(canonical_bytes(link), ReworkLink) == link
    with pytest.raises(ValueError):
        replace(link, injection_basis="REWORK_INJECTED")
