"""Individual qualification, exact crew cardinality and bounded role search."""

from itertools import permutations
from pathlib import Path
from random import Random

import pytest

from focus.eligibility import RoleSlot, match_crew, match_max_nodes
from focus.policy import load_policy
from tests.unit.test_eligibility import bundle, example


def _seat(name, *codes):
    return RoleSlot(name, "MECHANIC", bundle(*((c,) for c in codes)))


def _crew(slots, people, **kwargs):
    e = example()
    return match_crew(slots, people, lambda p, slot: e.check_bundle(p, slot.bundle, 10, 20), **kwargs)


def test_a12_union_across_two_people_is_rejected():
    slots = (_seat("role#1", "A", "B"), _seat("role#2", "A", "B"))
    people = ["a_only", "b_only", "abc"]
    result = _crew(slots, people, max_nodes=10)
    assert result.status == "INFEASIBLE" and result.code == "CREW_CARDINALITY" and result.people is None
    assert result.candidates == (("role#1", 1), ("role#2", 1))
    assert _crew(slots[:1], people, max_nodes=1).people == ("abc",)


def test_a245_match_crew_most_constrained_first_and_bounded():
    max_nodes = match_max_nodes(load_policy(Path(__file__).resolve().parents[2], "rebuild-v1"))
    assert max_nodes == 20_000
    slots = (_seat("R_A", "A"), _seat("R_C", "A", "C"))
    people = ("abc", "a_only", "a_b2")

    def rank(p):
        return (p != "abc",)

    first = _crew(slots, reversed(people), preference=rank, max_nodes=max_nodes)
    assert first.people == ("a_b2", "abc") and first.nodes == 2
    assert first.candidates == (("R_A", 3), ("R_C", 1))
    veto = _crew(
        slots, people, preference=rank, max_nodes=3, feasible=lambda crew: crew != first.people
    )
    assert veto.people == ("a_only", "abc") and veto.nodes == 3
    bounded = _crew(slots, people, preference=rank, max_nodes=2, feasible=lambda _: False)
    assert (bounded.status, bounded.code, bounded.people, bounded.nodes) == (
        "UNKNOWN",
        "SEARCH_BOUND",
        None,
        3,
    )
    exhausted = _crew(slots, people, preference=rank, max_nodes=3, feasible=lambda _: False)
    assert (exhausted.status, exhausted.code, exhausted.people, exhausted.nodes) == (
        "INFEASIBLE",
        "NO_DISTINCT_FEASIBLE_CREW",
        None,
        3,
    )


def test_a34_count_seats_are_distinct_people():
    slots = tuple(_seat(f"R_A#{i}", "A") for i in (1, 2, 3))
    people = ("a_only", "abc", "abc")
    result = _crew(slots, people, max_nodes=5)
    assert result.code == "CREW_CARDINALITY" and result.nodes == 0
    assert result.people is None and result.detail == "3 distinct people needed"
    matched = _crew(slots, (*people, "a_b2"), max_nodes=3)
    assert matched.status == "MATCHED" and matched.people == ("a_b2", "a_only", "abc")


def test_no_candidate_and_unknown_census_never_match():
    slots = (_seat("A", "A"), RoleSlot("unknown", "INSPECTOR", None))
    result = _crew(slots, ["abc"], max_nodes=10)
    assert result.code == "SLOT_NO_ELIGIBLE_PERSON" and result.detail == "unknown (INSPECTOR)"
    assert result.candidates == (("A", 1), ("unknown", 0)) and result.nodes == 0
    with pytest.raises(ValueError, match="DUPLICATE_ROLE_SLOT"):
        _crew(slots * 2, ["abc"], max_nodes=10)
    assert _crew([], ["abc"], max_nodes=10).code == "CREW_DEMAND_UNAVAILABLE"


def test_global_cardinality_can_hide_infeasible_subset():
    slots = (_seat("A", "A"), _seat("C1", "C"), _seat("C2", "C"))
    result = _crew(slots, ["abc", "a_b2", "a_only"], max_nodes=10)
    assert result.code == "NO_DISTINCT_FEASIBLE_CREW" and result.people is None and result.nodes == 1


def test_matcher_agrees_with_exhaustive_feasibility_on_small_cases():
    rng = Random(244)
    people = ("a_only", "abc", "b_only", "a_b2")
    e = example()
    for _ in range(150):
        slots = tuple(
            _seat(str(i), rng.choice(("A", "B", "B2", "C", "X"))) for i in range(rng.randint(1, 4))
        )
        choices = {
            s.slot_id: {p for p in people if e.check_bundle(p, s.bundle, 10, 20).status == "allowed"}
            for s in slots
        }

        def feasible(crew):
            return crew[0] != "abc"

        valid = {
            crew
            for crew in permutations(people, len(slots))
            if feasible(crew) and all(p in choices[s.slot_id] for p, s in zip(crew, slots, strict=True))
        }
        result = _crew(slots, people, feasible=feasible, max_nodes=100)
        assert result.status == ("MATCHED" if valid else "INFEASIBLE")
        assert result.people in valid if valid else result.people is None
