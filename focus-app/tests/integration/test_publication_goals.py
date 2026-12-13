"""A128/A143, A61. Exact signed inputs and per-plan ownership through acceptance."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction
from hashlib import sha256
from types import SimpleNamespace

import pytest

from focus.analytics.points import (
    behind_factor,
    effective_gate_date,
    freeze_recognition,
    recognition_value,
    validate_recognition_policy,
)
from focus.codec import canonical_bytes, content_sha256, decode_canonical, strict_loads
from focus.contracts.planning import FrozenGoal
from focus.data.plan_store import _goal_rows
from focus.engine.schedule_cli import _launch
from focus.ids import digest_id
from focus.publication.goals import freeze_document, freeze_goals, goal_drafts, tier_facts
from focus.publication.serializer import obligation_dates, prepare_plan, read_document
from focus.timebase import from_minute, to_minute
from focus.validation.bindings import goals_match
from focus.validation.decode import decode_candidate
from focus.valuation.priority import TierFact, unit_tiers, validate_tiers
from tests.integration.validator_cases import change, prepare


def _fixture_plan(tmp_path_factory, purpose):
    services, snap = prepare(tmp_path_factory.mktemp("freeze"))
    result = _launch(
        services,
        {
            "source_run": snap.source_run_id,
            "purpose": purpose,
            "budget_seconds": 30,
            "max_moves": 0,
            "solver_enabled": False,
        },
    )
    assert result["status"] == "ok", result
    payload = services.repositories.plans.read_candidate(snap.scope, result["candidate_id"])
    return decode_candidate(payload), snap


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return _fixture_plan(tmp_path_factory, "EXECUTABLE")


def _payload(plan, snap):
    return prepare_plan(plan, snap)[0]


def _plan_id(raw):
    return digest_id("PLN", sha256(raw).hexdigest())


def _freeze(raw, snapshot):
    return freeze_goals(raw, _plan_id(raw), snapshot.cutoff, snapshot.grading_policy)


def _unit_rows(goals):
    return [unit for g in goals for unit in g.units]


def test_tiers_frozen_at_acceptance_from_plan_only(demo, monkeypatch):
    plan, snap = demo
    tiers = unit_tiers(plan, snap)
    raw = _payload(plan, snap)
    assert tiers and tier_facts(strict_loads(raw)["goal_drafts"]) == tiers
    assert _payload(plan, snap) == raw
    assert b"UNIT-" not in raw and b"GOAL-" not in raw

    def no_recompute(*args, **kwargs):
        pytest.fail("signer consulted source facts")

    monkeypatch.setattr("focus.valuation.priority.unit_tiers", no_recompute)
    monkeypatch.setattr("focus.publication.goals._station_gate", no_recompute)
    monkeypatch.setattr("focus.data.snapshot_store.Snapshots.get", no_recompute)
    goals = _freeze(raw, snap)
    assert freeze_document(read_document(raw), _plan_id(raw), snap.cutoff, snap.grading_policy) == goals
    assert goals_match(snap, plan, obligation_dates(snap), goals)
    assert len(goals) == 3
    assert len(_unit_rows(goals)) == 21 < len(plan.assignments)
    assert all(g.shift_id == "DEMO:2026-10-26:S1" for g in goals)
    assert [(g.team, g.b0) for g in goals] == [("PROD-A", 910), ("PROD-B", 408), ("QA", 175)]
    assert goals[0].ot_window.start == goals[0].window.end
    assert goals[0].ot_window.end - goals[0].ot_window.start == timedelta(hours=1)
    assert goals[1].ot_window is goals[2].ot_window is None
    for g in goals:
        assert g.membership_sha == content_sha256(tuple(u.id for u in g.units))
        assert decode_canonical(canonical_bytes(g), FrozenGoal) == g
        assert g.grading_policy_id == snap.grading_policy.policy_id
    assert {
        (u.phase.id, u.segment): TierFact(u.tier, u.tier_reason, u.tier_rule_version)
        for u in _unit_rows(goals)
    } == tiers
    frozen = canonical_bytes(goals)
    later = freeze_goals(
        raw, digest_id("PLN", "later"), snap.cutoff + timedelta(days=5), snap.grading_policy
    )
    assert later != goals
    assert canonical_bytes(goals) == frozen == canonical_bytes(_freeze(raw, snap))
    assert {u.id for u in _unit_rows(goals)}.isdisjoint(u.id for u in _unit_rows(later))


def test_signer_wrappers_require_typed_canonical_inputs(demo):
    plan, snap = demo
    raw = _payload(plan, snap)
    doc = strict_loads(raw)
    with pytest.raises(TypeError, match="INVALID_PLAN_DOCUMENT"):
        freeze_document(doc, _plan_id(raw), snap.cutoff, snap.grading_policy)
    with pytest.raises(TypeError, match="INVALID_PLAN_PAYLOAD"):
        freeze_goals(doc, _plan_id(raw), snap.cutoff, snap.grading_policy)
    with pytest.raises(ValueError):
        _freeze(raw + b" ", snap)
    doc["goal_hashes"][0] = "0" * 64
    with pytest.raises(ValueError):
        _freeze(canonical_bytes(doc), snap)


def test_b0_never_shrinks_on_replan_or_cancel(demo):
    plan, snap = demo
    original = _freeze(_payload(plan, snap), snap)
    shortened = change(plan, assignments=tuple(a for a in plan.assignments if a.pool.team != "PROD-A"))
    replacement = _freeze(_payload(shortened, snap), snap)
    assert all(g.team != "PROD-A" for g in replacement)
    assert sum(g.b0 for g in replacement) < sum(g.b0 for g in original) == 1493
    with pytest.raises(FrozenInstanceError):
        original[0].b0 = Fraction(0)
    assert original[0].b0 == sum(u.standard_person_minutes for u in original[0].units) == 910


def test_goals_frozen_from_executable_only(demo, tmp_path_factory):
    plan, snap = demo
    forecast, cut = _fixture_plan(tmp_path_factory, "FORECAST")
    assert unit_tiers(forecast, cut) == {}
    assert goal_drafts(forecast, cut, {}) == ()
    with pytest.raises(ValueError, match="GOALS_ARE_FROZEN_ONLY_FROM_EXECUTABLE_PLANS"):
        goal_drafts(forecast, cut, unit_tiers(plan, snap))
    with pytest.raises(ValueError, match="GOALS_ARE_FROZEN_ONLY_FROM_EXECUTABLE_PLANS"):
        _freeze(_payload(forecast, cut), cut)


def test_goal_and_unit_identities_preserve_exact_crew_effort_at_sql_boundary(demo):
    plan, snap = demo
    goals = _freeze(_payload(plan, snap), snap)
    header = SimpleNamespace(id=goals[0].plan_id, purpose="EXECUTABLE")
    _, _, rows, units = _goal_rows(header, goals)
    assert {r["GoalId"] for r in strict_loads(rows)} == {g.id for g in goals}
    assert [u["UnitId"] for u in strict_loads(units)] == [u.id for u in _unit_rows(goals)]
    pieces = [u for u in _unit_rows(goals) if u.job.native_id == "DEMO-1302-B2"]
    assert len(pieces) == 2 and [u.segment for u in pieces] == [1, 2]
    assert sum(u.standard_person_minutes for u in pieces) == 90 * 2
    assert any(u.segment is None for u in _unit_rows(goals))
    assert all(u.phase.kind != "RELEASE" for u in _unit_rows(goals))


def test_split_units_exactly_divide_nonintegral_effort(demo):
    plan, snap = demo
    source = next(a.phase for a in plan.assignments if a.phase.job.native_id == "DEMO-1302-B2")
    sections = dict(snap.sections)
    sections["phases"] = tuple(
        replace(p, standard_person_minutes=101) if p.key == source else p for p in sections["phases"]
    )
    cut = replace(snap, sections=sections)
    goals = _freeze(_payload(plan, cut), cut)
    pieces = [u for u in _unit_rows(goals) if u.phase == source]
    assert [u.standard_person_minutes for u in pieces] == [Fraction(808, 9), Fraction(101, 9)]
    assert goals_match(cut, plan, obligation_dates(cut), goals)


def test_overnight_shift_uses_the_start_date_and_multiple_shifts_are_preserved(demo):
    plan, snap = demo
    shifted = []
    for a in plan.assignments:
        if a.pool.shift_number == 3:
            pool = replace(a.pool, shift_date=a.pool.shift_date - timedelta(days=1))
            shifted.append(
                replace(
                    a,
                    pool=pool,
                    shift_id="DEMO:2026-10-26:S3",
                    start=a.start - timedelta(days=1),
                    end=a.end - timedelta(days=1),
                )
            )
        else:
            shifted.append(a)
    other = change(plan, assignments=tuple(shifted))
    goals = _freeze(_payload(other, snap), snap)
    assert len(_unit_rows(goals)) == len(plan.assignments)
    assert len({g.shift_id for g in goals}) == 2
    s3 = next(g for g in goals if g.shift_id.endswith("S3"))
    assert s3.window.start == datetime(2026, 10, 27, 3, tzinfo=UTC)
    assert s3.window.end == datetime(2026, 10, 27, 10, tzinfo=UTC)
    header = SimpleNamespace(id=goals[0].plan_id, purpose="EXECUTABLE")
    _, _, rows, units = _goal_rows(header, goals)
    assert {r["ShiftNumber"] for r in strict_loads(rows)} == {1, 3}
    assert len(strict_loads(units)) == len(plan.assignments)


def _probe(demo, *, kind="FS", slack=400, lag=0, gate=False, hard=True, planned=True):
    plan, snap = demo
    a, b = plan.assignments[:2]
    # Deliberately different work lengths so each choice of endpoint matters.
    assert a.phase != b.phase and (a.end - a.start) != (b.end - b.start)
    origin = to_minute(a.start if kind[0] == "S" else a.end)
    duration = to_minute(b.end) - to_minute(b.start)
    start = origin + lag + slack - (duration if kind[1] == "F" else 0)
    b = replace(b, start=from_minute(start), end=from_minute(start + duration))
    sections = dict(snap.sections)
    edges = []
    left = a.phase.id
    if gate:
        release = next(
            p for p in sections["phases"] if p.key.job == a.phase.job and p.kind == "RELEASE"
        )
        edges.append(SimpleNamespace(pred=left, succ=release.id, type="FS", hard=True, lag_minutes=7))
        left = release.id
        lag -= 7
    edges.append(SimpleNamespace(pred=left, succ=b.phase.id, type=kind, hard=hard, lag_minutes=lag))
    sections["graph"] = SimpleNamespace(edges=edges)
    cut = replace(snap, sections=sections)
    candidate = change(plan, assignments=(a, b) if planned else (a,))
    facts = unit_tiers(candidate, cut)
    assert validate_tiers(candidate, cut, facts)
    return facts[a.phase.id, None], b.phase.id


@pytest.mark.parametrize("kind", ["FS", "SS", "FF", "SF"])
@pytest.mark.parametrize("lag", [0, 35, -35])
def test_tier_gating_by_one_shift_slip(demo, kind, lag):
    gated, successor = _probe(demo, kind=kind, slack=400, lag=lag)
    assert gated == TierFact("MUST", "GATES:" + successor)
    assert _probe(demo, kind=kind, slack=419, lag=lag)[0] == gated
    for slack in (420, 500):
        assert _probe(demo, kind=kind, slack=slack, lag=lag)[0] == TierFact(
            "PLAN", "SUCCESSOR_WITH_SLACK"
        )


def test_horizon_is_exclusive_and_walks_through_release(demo):
    assert _probe(demo, gate=True, slack=419, lag=30)[0].tier == "MUST"
    assert _probe(demo, gate=True, slack=1439)[0].tier == "PLAN"
    expected = TierFact("FILL", "NO_SUCCESSOR_IN_HORIZON")
    assert _probe(demo, gate=True, slack=1440)[0] == expected
    assert _probe(demo, hard=False)[0] == expected
    assert _probe(demo, planned=False)[0] == expected


def test_far_future_segment_preserves_local_split_identity(demo):
    plan, snap = demo
    one, two = sorted(
        (a for a in plan.assignments if a.phase.job.native_id == "DEMO-1302-B2"),
        key=lambda a: a.segment,
    )
    later = replace(
        two,
        pool=replace(two.pool, shift_date=two.pool.shift_date + timedelta(days=7)),
        start=two.start + timedelta(days=7),
        end=two.end + timedelta(days=7),
    )
    partial = change(plan, assignments=(one, later))
    tiers = unit_tiers(partial, snap)
    assert set(tiers) == {(one.phase.id, 1)}
    assert tier_facts(goal_drafts(partial, snap, tiers)) == tiers


def test_overnight_successor_informs_tier_without_becoming_a_goal(demo):
    plan, snap = demo
    one, two = plan.assignments[:2]
    later = replace(
        two,
        pool=replace(two.pool, shift_date=two.pool.shift_date + timedelta(days=1)),
        start=one.end + timedelta(minutes=900),
        end=one.end + timedelta(minutes=910),
    )
    edge = SimpleNamespace(pred=one.phase.id, succ=two.phase.id, type="FS", hard=True, lag_minutes=600)
    graph = SimpleNamespace(edges=(edge,))
    cut = replace(snap, sections={**snap.sections, "graph": graph})
    partial = change(plan, assignments=(one, later))
    tiers = unit_tiers(partial, cut)
    assert tiers == {(one.phase.id, None): TierFact("MUST", "GATES:" + two.phase.id)}
    assert tier_facts(goal_drafts(partial, cut, tiers)) == tiers


def test_tier_follows_parallel_buyoffs_to_next_planned_work(demo):
    plan, snap = demo
    tiers = unit_tiers(plan, snap)
    b2 = next(a.phase.id for a in plan.assignments if a.phase.job.native_id == "DEMO-1302-B2")
    buyoffs = {
        a.phase.id
        for a in plan.assignments
        if a.phase.job.native_id == "DEMO-1302-B1" and a.phase.kind != "WORK"
    }
    assert len(buyoffs) == 2
    assert all(tiers[phase, None] == TierFact("MUST", "GATES:" + b2) for phase in buyoffs)


@pytest.mark.parametrize("outcome", ["KEPT", "CREW_CHANGED"])
def test_commitment_units_are_must(demo, outcome):
    plan, snap = demo
    assigned = [a for a in plan.assignments if a.phase.job.native_id == "DEMO-1302-B2"]
    phase = assigned[0].phase.id
    candidate = change(
        plan,
        commitment_results=({"phase": phase, "outcome": outcome, "new_assignment_id": assigned[0].id},),
    )
    facts = unit_tiers(candidate, snap)
    assert facts[phase, 1] == facts[phase, 2] == TierFact("MUST", "COMMITMENT")
    assert validate_tiers(candidate, snap, facts)
    assert not validate_tiers(
        candidate, snap, {**facts, (phase, 2): TierFact("FILL", "NO_SUCCESSOR_IN_HORIZON")}
    )
    assert not validate_tiers(candidate, snap, {**facts, (phase, None): facts[phase, 1]})
    assert not validate_tiers(candidate, snap, {})


def test_unknown_tier_is_null_with_reason(demo):
    plan, snap = demo
    cut = replace(snap, sections={**snap.sections, "graph": None})
    tiers = unit_tiers(plan, cut)
    assert tiers and set(tiers.values()) == {TierFact(None, "TIER_UNKNOWN")}
    assert tier_facts(goal_drafts(plan, cut, tiers)) == tiers
    first = plan.assignments[0].phase.id
    broken = SimpleNamespace(
        edges=(SimpleNamespace(pred=first, succ="missing", hard=True, type="SS", lag_minutes=0),)
    )
    cut = replace(snap, sections={**snap.sections, "graph": broken})
    assert unit_tiers(plan, cut)[first, None] == TierFact(None, "TIER_UNKNOWN")


@pytest.mark.parametrize(
    "edit",
    [
        lambda g: g.update(membership_sha="0" * 64),
        lambda g: g.update(b0={"num": 0, "den": 1}),
        lambda g: g["units"][0].update(tier_rule_version="tiers-other"),
        lambda g: g["units"][0].update(tier="MUST", tier_reason="invented"),
        lambda g: g["units"][0].update(tier=None, tier_reason="NO_SUCCESSOR_IN_HORIZON"),
        lambda g: g["units"][0].update(extra=False),
        lambda g: g["units"][0].update(segment=True),
        lambda g: g["units"][0].update(standard_person_minutes={"num": 2, "den": 2}),
        lambda g: g.update(extra=42),
    ],
)
def test_rejects_wrong_membership_effort_or_malformed_tier_inputs(demo, edit):
    plan, snap = demo
    drafts = goal_drafts(plan, snap, unit_tiers(plan, snap))
    edit(drafts[0])
    with pytest.raises(ValueError):
        tier_facts(drafts)


@pytest.mark.parametrize("key", ["grading_policy_id", "grading_policy_sha"])
def test_rejects_a_different_grading_revision(demo, key):
    plan, snap = demo
    data = strict_loads(_payload(plan, snap))
    data[key] = ("POL-" if key == "grading_policy_id" else "") + "0" * 64
    with pytest.raises(ValueError, match="GRADING_POLICY_MISMATCH"):
        _freeze(canonical_bytes(data), snap)


def test_preserves_unload_gate_when_station_load_is_a_gap(demo):
    plan, snap = demo
    a = plan.assignments[0]
    job = snap.census.by_id[a.phase.job.id]
    key = a.phase.job.line, job.station
    sections = dict(snap.sections)
    stations = sections["cs_facts"]
    facts = dict(stations.cs_facts)
    fact = facts[key]
    facts[key] = replace(
        fact, status="GAP", reason="CS_EARLIEST_MISSING", earliest_at=None, gate_date=date(2026, 10, 24)
    )
    sections["cs_facts"] = replace(stations, cs_facts=facts)
    cut = replace(snap, sections=sections)
    goals = _freeze(_payload(plan, cut), cut)
    unit = next(u for u in _unit_rows(goals) if u.phase == a.phase)
    assert (unit.behind_factor, unit.effective_gate_date) == (Fraction(2, 5), date(2026, 10, 24))
    facts[key] = replace(facts[key], gate_date=None)
    absent = _freeze(_payload(plan, cut), cut)
    unavailable = next(u for u in _unit_rows(absent) if u.phase == a.phase)
    assert unavailable.effective_gate_date is unavailable.behind_factor is None
    assert unavailable.recognition_value == unavailable.standard_person_minutes / 5


def test_recognition_uses_exact_grading_policy_and_acceptance_date(demo):
    _, snap = demo
    policy = snap.grading_policy
    validate_recognition_policy(policy)
    source = date(2026, 10, 24)
    adjusted = source + timedelta(days=2)
    assert effective_gate_date("baseline_proxy", source, policy) == adjusted
    assert effective_gate_date("already_grace_adjusted_proxy", adjusted, policy) == adjusted
    assert effective_gate_date("actual_cs_gate", source, policy) == source
    assert effective_gate_date("actual_cs_gate", None, policy) is None
    assert [behind_factor(source + timedelta(days=k), source, policy) for k in (-1, 0, 2, 3, 5, 7)] == [
        Fraction(),
        Fraction(),
        Fraction(2, 5),
        Fraction(3, 5),
        Fraction(1),
        Fraction(1),
    ]
    assert behind_factor(source, None, policy) is None
    assert recognition_value(100, None, policy) == 20
    assert recognition_value(Fraction(100, 3), Fraction(1), policy) == 9
    unit = SimpleNamespace(
        standard_person_minutes=Fraction(100),
        gate_basis="actual_cs_gate",
        gate_date=source,
        timezone="America/New_York",
    )
    accepted = datetime(2026, 10, 27, 3, 10, tzinfo=UTC)
    result = freeze_recognition(unit, accepted, policy)
    assert result.behind_factor == Fraction(2, 5) and result.value == Fraction(114, 5)
    unit.gate_date = None
    missing = freeze_recognition(unit, accepted, policy)
    assert missing.behind_factor is None and missing.reasons == ("GATE_UNAVAILABLE",)
    assert missing.value == 20
    unit.gate_basis = "baseline_proxy"
    with pytest.raises(ValueError, match="GATE_BASIS_MISMATCH"):
        freeze_recognition(unit, accepted, policy)
