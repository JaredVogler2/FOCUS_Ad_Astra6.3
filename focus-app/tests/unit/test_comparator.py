"""C27, C43. Compare exact costs, defended incumbents and aircraft visibility."""

import json
from dataclasses import replace
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from shutil import copytree
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from focus.data.cs_windows import build_cs_facts
from focus.economics.evaluator import line_costs, summarize
from focus.economics.registry import EconomicsRegistry
from focus.economics.types import AircraftEconomics, Completion, CostSummary
from focus.engine.ledger import DutyLedger, PersonWindow, counted_duty_kinds
from focus.engine.max.optimizer.comparator import (
    better,
    continuity_breaks,
    evaluate_key,
    improved_level,
    key_fields,
    key_levels,
)
from focus.engine.travel import TravelPolicy
from focus.ids import digest_id
from focus.policy import PolicyError, load_policy
from focus.timebase import to_minute

ROOT = Path(__file__).resolve().parents[2]
PLAN = "rebuild-v1"
ZONE = "America/New_York"


@pytest.fixture(scope="module")
def policy():
    return load_policy(ROOT, PLAN)


def _ledger(policy):
    windows = {
        (p, "S"): PersonWindow(p, "S", "team", ((0, 120),), ((120, 180),), 120, 60) for p in ("P", "Q")
    }
    return DutyLedger(
        windows, TravelPolicy.from_policy(policy), {"team": 2}, counted_duty_kinds(policy)
    )


def _summary(cents=0, unknown=()):
    return CostSummary(
        Fraction(cents),
        Fraction(0),
        frozenset({1301, 1304, 1305, 1306}).difference(unknown),
        frozenset(),
        frozenset(unknown),
        {"COMPLETION_UNKNOWN": len(unknown)} if unknown else {},
    )


def _key(policy, cents=0, unknown=(), outcomes=(), deferred=(), signature="A", breaks=0):
    decode = SimpleNamespace(signature=signature, continuity_breaks=breaks, deferred=deferred)
    return evaluate_key(policy, decode, _summary(cents, unknown), outcomes, _ledger(policy))


def test_t09_fewer_unknown_wins(policy):
    best = _key(policy, 1_000, {1305})
    candidate = _key(policy, 100_000_000)
    assert improved_level(candidate, best) == "unknown_completion_aircraft"
    assert better(candidate, best)
    assert not better(best, candidate)


def test_t10_different_unknown_sets_not_better(policy):
    best = _key(policy, 1_000, {1305})
    candidate = _key(policy, 900, {1306})
    assert improved_level(candidate, best) == "controllable_known_cents"
    assert not better(candidate, best)
    assert not better(best, candidate)


@pytest.mark.parametrize("loss", [{}, {"x": "MOVED"}, {"x": "DEFERRED"}, {"x": "CREW_CHANGED"}])
def test_t11_kept_commitment_never_lost(policy, loss):
    best = _key(policy, 1_000, outcomes={"x": "KEPT"})
    assert not better(_key(policy, 900, outcomes=loss), best)


def test_a75_comparator_vectors(policy):
    one = _key(policy, 1_000, {1305})
    two = _key(policy, 1_000, {1305, 1306})
    assert better(_key(policy, 100_000_000), one)
    assert not better(_key(policy, 900, {1306}), one)
    assert not better(_key(policy, 900, {1304}), two)
    assert better(_key(policy, 100_000_000, {1305}), two)
    kept = _key(policy, 1_000, outcomes={"x": "KEPT"})
    assert not better(_key(policy, 900, outcomes={"x": "MOVED"}), kept)


def _term(policy, line, dollars, unload=10, cap=None):
    row = {
        "LINE_NUMBER": line,
        "CONTROL_STATION": 744,
        "IS_ACTIVE": True,
        "LOAD_ID": 1,
        "CS_OP_LOAD": "2026-03-09",
        "CS_OP_UNLOAD": f"2026-03-{unload:02}",
    }
    key = line, "744"
    fact = build_cs_facts([row], {key}, None, policy, ZONE, {}, digest_id("DS", row))[key]
    return AircraftEconomics(
        line=line,
        status="KNOWN",
        authority="ASSUMED",
        customer_code="AB",
        minor_model=9,
        selector="AIRCRAFT_OVERRIDE",
        term_id=f"test-{line}",
        term_version=1,
        contract_key=None,
        daily_rate_text=str(dollars),
        daily_rate_cents=Fraction(100 * dollars),
        curve="LINEAR_DAILY",
        cap_cents=Fraction(100 * cap) if cap is not None else None,
        accrued_floor_cents=None,
        cs744_unload=fact.cs_op_unload,
        due_proxy_date=fact.due_proxy,
        due_minute=to_minute(fact.due_at),
        reasons=(),
    )


def _march(day, hour=0):
    return to_minute(datetime(2026, 3, day, hour, tzinfo=ZoneInfo(ZONE)))


def _schedule(registry, finishes, *, outcome="KEPT"):
    completions = {
        line: Completion(line, "KNOWN", finish, f"J{line}", None)
        if finish is not None
        else Completion(line, "UNKNOWN", None, None, (f"J{line}", "NO_CREW"))
        for line, finish in finishes.items()
    }
    costs = line_costs(registry, completions, _march(10))
    deferred = {f"P{k}": "NO_CREW" for k, v in finishes.items() if v is None}
    decode = SimpleNamespace(placements={}, deferred=deferred)
    key = evaluate_key(
        registry.policy, decode, summarize(costs), {"X": outcome}, _ledger(registry.policy)
    )
    return key, costs


def test_owner_example_three_schedules(policy):
    registry = EconomicsRegistry(
        {1: _term(policy, 1, 76_000), 2: _term(policy, 2, 53_400, unload=12)}, policy
    )
    assert registry.economics[1].due_minute == _march(13)
    assert registry.economics[2].due_minute == _march(15)
    one, _ = _schedule(registry, {1: _march(14, 12), 2: _march(14, 18)})
    finishes = {1: _march(13, 12), 2: _march(15, 6)}
    two, costs = _schedule(registry, finishes)
    three, unplaced = _schedule(registry, {1: _march(12, 20), 2: None})
    assert dict(one.fields)["controllable_known_cents"] == 11_400_000
    assert dict(two.fields)["controllable_known_cents"] == 5_135_000
    assert (costs[1].penalty_cents, costs[2].penalty_cents) == (3_800_000, 1_335_000)
    assert three.unknown == {2} and unplaced[2].penalty_cents is None
    assert better(two, one) and improved_level(two, one) == "controllable_known_cents"
    for complete in (one, two):
        assert (
            better(complete, three) and improved_level(complete, three) == "unknown_completion_aircraft"
        )
    moved, _ = _schedule(registry, finishes, outcome="MOVED")
    assert better(one, moved) and improved_level(one, moved) == "commitments_defended"


def _capped_counterexample(policy, *, include_unknown):
    # P14-07 permits the explicit cap on a test-only in-memory term.
    terms = {1: _term(policy, 1, 100, cap=80), 2: _term(policy, 2, 50)}
    due = _march(13)
    x, y = {1: due, 2: _march(15)}, {1: _march(15), 2: due}
    if include_unknown:
        terms[3] = _term(policy, 3, 10)
        x[3] = y[3] = None
    registry = EconomicsRegistry(terms, policy)
    weights = registry.derive_priority_weights({line: None for line in terms})
    # At due, the marginal day costs $80 and $50. The same two-day delay
    # costs $80 and $100 respectively, reversing the search preference.
    assert (weights[1].normalized, weights[2].normalized) == (1, Fraction(5, 8))
    assert weights[2].normalized * (x[2] - due) < weights[1].normalized * (y[1] - due)
    key_x, costs_x = _schedule(registry, x)
    key_y, costs_y = _schedule(registry, y)
    assert dict(key_x.fields)["controllable_known_cents"] == 10_000
    assert dict(key_y.fields)["controllable_known_cents"] == 8_000
    assert better(key_y, key_x) and not better(key_x, key_y)
    return (key_x, costs_x), (key_y, costs_y)


def test_t12_exact_evaluator_beats_weighted_tardiness(policy):
    _capped_counterexample(policy, include_unknown=False)


def test_a45_exact_evaluator_beats_weighted_tardiness_and_keeps_unknowns(policy):
    for key, costs in _capped_counterexample(policy, include_unknown=True):
        assert key.unknown == {3}
        assert dict(key.fields)["unknown_completion_aircraft"] == 1
        assert costs[3].reason == "COMPLETION_UNKNOWN"
        assert costs[3].penalty_cents is costs[3].controllable_cents is None
        assert summarize(costs).unknown_by_reason == {"COMPLETION_UNKNOWN": 1}


def test_money_outranks_the_deferred_count(policy):
    best = _key(policy, 20_000, {1305})
    candidate = _key(policy, 10_000, {1305}, deferred={"A": "NO_CREW", "B": "PART_SHORTAGE"})
    assert dict(candidate.fields)["deferred_phases"] == 2
    assert improved_level(candidate, best) == "controllable_known_cents"
    assert better(candidate, best)


def test_no_tolerance_or_unavoidable_cost_in_objective(policy):
    decode = SimpleNamespace(placements={}, deferred={})
    summary = replace(_summary(10), unavoidable_known_cents=Fraction(2_000_000))
    candidate = evaluate_key(policy, decode, summary, (), _ledger(policy))
    assert better(candidate, _key(policy, 10 + Fraction(1, 1_440)))
    assert candidate == _key(policy, 10, signature=digest_id("SIG", []))
    assert not better(candidate, candidate)
    assert improved_level(candidate, candidate) is None


def test_aggregate_defense_cannot_hide_one_downgrade(policy):
    for outcome, worse in (("KEPT", "CREW_CHANGED"), ("CREW_CHANGED", "MOVED")):
        best = _key(policy, 1_000, outcomes={"a": outcome, "b": "MOVED", "c": "MOVED"})
        for new in ({"a": worse}, {}):
            candidate = _key(policy, 1, outcomes={**new, "b": "KEPT", "c": "KEPT"})
            assert improved_level(candidate, best) == "commitments_defended"
            assert not better(candidate, best)
    exact = _key(policy, 5_000, {1306}, outcomes={"a": "KEPT"})
    alternate = _key(policy, 1_000, outcomes={"a": "CREW_CHANGED"})
    assert improved_level(exact, alternate) == "commitments_exact"
    assert better(exact, alternate)


def test_outcomes_are_immutable_complete_and_final(policy):
    outcomes = {"x": "KEPT", "y": "CREW_CHANGED"}
    key = _key(policy, outcomes=SimpleNamespace(outcomes=outcomes))
    outcomes.clear()
    assert key.commitment_outcomes == {"x": "KEPT", "y": "CREW_CHANGED"}
    with pytest.raises(TypeError):
        key.commitment_outcomes["x"] = "MOVED"
    for invalid in ("LOST", "PENDING_MOVE", "UNKNOWN"):
        with pytest.raises(ValueError, match="COMMITMENT_OUTCOME_INVALID"):
            _key(policy, outcomes={"x": invalid})
    row = SimpleNamespace(incumbent_assignment_id="x", outcome="MOVED")
    with pytest.raises(ValueError, match="COMMITMENT_RESULT_DUPLICATE"):
        _key(policy, outcomes=[row, row])


def test_physical_duty_deferred_and_crew_changes_in_key(policy):
    ledger = _ledger(policy)
    ledger.book("a", ("P", "Q"), 1, "S", "team", ((0, 30, False),))
    ledger.book("b", ("P", "Q"), 2, "S", "team", ((45, 90, False),))
    ledger.book("c", ("P", "Q"), 2, "S", "team", ((90, 110, False),), "WAIT")
    ledger.book("d", ("P", "Q"), 2, "S", "team", ((110, 120, False), (120, 130, True)))
    placements = {
        name: SimpleNamespace(phase_id=name, start=start, job=job, crew=crew, kind=kind)
        for name, start, job, crew, kind in [
            ("z", 10, "J", ("Q", "P"), "WORK"),
            ("i", 5, "J", ("R",), "IP_QA"),
            ("m", 20, "J", ("R", "P"), "WORK"),
            ("a", 0, "J", ("P", "Q"), "WORK"),
            ("x", 0, "K", ("T",), "WORK"),
        ]
    }
    assert continuity_breaks(placements) == {"J": 1, "K": 0}
    decode = SimpleNamespace(placements=placements, deferred={"p": "NO_CREW", "q": "MISSING_PART"})
    outcomes = [
        "KEPT",
        "CREW_CHANGED",
        "MOVED",
        "DEFERRED",
        "UNSAFE",
        "OUT_OF_HORIZON",
        "COMPLETED",
        "PERFORMED",
        "MERGED",
    ]
    results = [
        SimpleNamespace(incumbent_assignment_id=str(i), outcome=o) for i, o in enumerate(outcomes)
    ]
    key = evaluate_key(policy, decode, _summary(123, {1305}), results, ledger)
    signature = digest_id("SIG", sorted((p.phase_id, p.start, p.crew) for p in placements.values()))
    assert key.fields == (
        ("commitments_defended", -2),
        ("commitments_exact", -1),
        ("unknown_completion_aircraft", 1),
        ("controllable_known_cents", Fraction(123)),
        ("travel_plus_wait_minutes", 2 * (15 + 20)),
        ("ot_minutes", 2 * 10),
        ("continuity_breaks", 1),
        ("deferred_phases", 2),
        ("signature", signature),
    )
    assert set(key.commitment_outcomes.values()) == set(outcomes)
    decode.placements = dict(reversed(placements.items()))
    assert evaluate_key(policy, decode, _summary(123, {1305}), reversed(results), ledger) == key


def test_overtime_counts_each_shift_once_including_locked_duty(policy):
    windows = {
        ("P", "A"): PersonWindow("P", "A", "a", ((0, 120),), ((120, 135),), 120, 15),
        ("P", "B"): PersonWindow("P", "B", "b", ((200, 320),), ((320, 350),), 120, 30),
    }
    ledger = DutyLedger(
        windows, TravelPolicy.from_policy(policy), {"a": 1, "b": 1}, counted_duty_kinds(policy)
    )
    ledger.add_locked("carry", "P", 100, 130, "WAIT", 1, "A", "a")
    ledger.book("b", ("P",), 1, "B", "b", ((300, 320, False), (320, 345, True)))
    key = evaluate_key(policy, SimpleNamespace(placements={}, deferred={}), _summary(), (), ledger)
    assert dict(key.fields)["ot_minutes"] == 35
    assert dict(key.fields)["travel_plus_wait_minutes"] == 30


def test_signature_and_continuity_break_ties_without_losing_aircraft(policy):
    best = _key(policy, 1, {1305}, signature="B", breaks=1)
    for changes, level in (
        ({"signature": "A", "breaks": 1}, "signature"),
        ({"signature": "Z"}, "continuity_breaks"),
    ):
        candidate = _key(policy, 1, {1305}, **changes)
        assert improved_level(candidate, best) == level
        assert better(candidate, best)
        assert not better(_key(policy, 1, {1306}, **changes), best)


@pytest.fixture
def policy_path(tmp_path):
    directory = Path("fixtures/policies")
    copytree(ROOT / directory, tmp_path / directory)
    return tmp_path / directory / f"{PLAN}.json"


def _set(path, key, value):
    content = json.loads(path.read_text(encoding="utf-8"))
    content["values"][key]["value"] = value
    path.write_text(json.dumps(content), encoding="utf-8")


def test_objective_order_policy_validation(policy, tmp_path, policy_path):
    levels = key_levels(policy)
    for bad in (levels[:-1], levels + levels[:1], levels + ("NEW",), levels[:-1] + levels[:1]):
        _set(policy_path, "objective.order", bad)
        with pytest.raises(PolicyError, match="OBJECTIVE_ORDER_INVALID"):
            load_policy(tmp_path, PLAN)
    _set(policy_path, "objective.order", levels)
    _set(policy_path, "economics.monetary_tolerance_cents", 1)
    with pytest.raises(PolicyError, match="POLICY_VALUE_FORBIDDEN"):
        load_policy(tmp_path, PLAN)


def test_the_key_follows_the_policy_order(policy, tmp_path, policy_path):
    levels = key_levels(policy)
    order = levels[:3] + (levels[4], levels[3], levels[5])
    _set(policy_path, "objective.order", order)
    revised = load_policy(tmp_path, PLAN)
    assert key_levels(revised) == order
    names = key_fields(order)
    assert names[4:7] == ("ot_minutes", "continuity_breaks", "travel_plus_wait_minutes")
    candidate = _key(revised)
    assert tuple(k for k, _ in candidate.fields) == names
    with pytest.raises(ValueError, match="OBJECTIVE_ORDER_MISMATCH"):
        better(candidate, _key(policy, 1))
    waits = _ledger(policy)
    waits.book("wait", ("P",), 1, "S", "team", ((0, 15, False),), "WAIT")
    overtime = _ledger(policy)
    overtime.book("ot", ("P",), 1, "S", "team", ((40, 120, False), (120, 125, True)))
    decode = SimpleNamespace(placements={}, deferred={})
    for active, favors_wait in ((policy, False), (revised, True)):
        wait_key = evaluate_key(active, decode, _summary(), (), waits)
        ot_key = evaluate_key(active, decode, _summary(), (), overtime)
        assert better(wait_key, ot_key) is favors_wait
        assert better(ot_key, wait_key) is not favors_wait


@pytest.mark.parametrize("a,b", [(0, 1), (1, 2), (2, 3), (2, 4), (2, 5)])
def test_revised_policy_cannot_trade_away_protected_priorities(policy, tmp_path, policy_path, a, b):
    levels = list(key_levels(policy))
    levels[a], levels[b] = levels[b], levels[a]
    _set(policy_path, "objective.order", levels)
    with pytest.raises(PolicyError, match="OBJECTIVE_ORDER_INVALID"):
        load_policy(tmp_path, PLAN)
    with pytest.raises(PolicyError, match="OBJECTIVE_ORDER_INVALID"):
        key_levels(SimpleNamespace(seq=lambda key: tuple(levels)))
