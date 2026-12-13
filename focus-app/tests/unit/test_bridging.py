"""A230. Unequal customer options preserve precedence between carried jobs."""

from itertools import pairwise
from random import Random

import pytest

from focus.data.graph_template import bridge_frontier
from tests.unit.test_template import census_for, instantiate, override, planning, relation


@pytest.fixture(scope="module")
def policy():
    return planning()


def test_bridging_vectors(policy):
    census = census_for(policy, L1=("9", "AC"))
    rows = [relation("A", "B", lag=10), relation("B", "C", "START <= START", lag=5)]
    (edge,), notes, counts, _ = instantiate(policy, census, rows)
    assert (edge.type, edge.lag_minutes, edge.hard) == ("FS", 15, True)
    assert edge.rule == "BRIDGED_PNET" and edge.bridged_task_count == 1 and not notes
    assert counts["template_bridged"] == 1 and counts["template_pred_absent"] == 1
    assert [e.ordinal for e in edge.evidence] == [0, 1]
    advisory = [{**rows[0], "IS_HARD": "N"}, rows[1]]
    assert not instantiate(policy, census, advisory)[0][0].hard
    assert instantiate(override(policy, "edges.advisory_mandatory", True), census, advisory)[0][0].hard
    rows.extend([relation("A", "B2", lag=30), relation("B2", "C", "START <= START")])
    (edge,), _, _, _ = instantiate(policy, census, rows)
    assert (edge.type, edge.lag_minutes, edge.hard) == ("FS", 30, True)
    assert [e.ordinal for e in edge.evidence] == [2, 3]


def test_composed_type_and_hardness_remain_independent(policy):
    census = census_for(policy, L1=("9", "AC"))
    rows = [
        relation("A", "P", lag=-20),
        relation("A", "P", lag=-10),
        relation("A", "P", lag=50, hard="N"),
        relation("P", "C", "START <= FINISH", lag=-3),
        relation("A", "Q", "START <= FINISH", lag=-30),
        relation("Q", "C", "FINISH <= FINISH", lag=20),
    ]
    edges, notes, counts, _ = instantiate(policy, census, rows)
    actual = {(e.type, e.hard): (e.lag_minutes, tuple(r.ordinal for r in e.evidence)) for e in edges}
    assert actual == {
        ("FF", True): (-13, (1, 3)),
        ("FF", False): (47, (2, 3)),
        ("SF", True): (-10, (4, 5)),
    }
    assert counts["template_bridged"] == 3 and counts["advisory_edges"] == 1 and not notes


def test_binding_tie_uses_smallest_ordinal_sequence(policy):
    census = census_for(policy, L1=("9", "AC"))
    rows = [
        relation("A", "Z", lag=10),
        relation("A", "D", lag=2),
        relation("D", "C", lag=10),
        relation("Z", "C", lag=2),
    ]
    (edge,), _, _, _ = instantiate(policy, census, rows)
    assert edge.lag_minutes == 12
    assert [e.ordinal for e in edge.evidence] == [0, 3]


def test_first_carried_job_stops_bridge_on_its_own_line(policy):
    census = census_for(policy, L1=("9", "ABCD"), L2=("10", "AD"), L3=("9", "ACD"), L4=("9", "AD"))
    rows = [relation("A", "B", lag=1), relation("B", "C", lag=2, sm="9"), relation("C", "D", lag=3)]
    edges, _, _, _ = instantiate(policy, census, rows)

    def describe(edge):
        return (
            edge.line,
            census.by_id[edge.pred_job].key.native_id,
            census.by_id[edge.succ_job].key.native_id,
            edge.bridged_task_count,
            edge.lag_minutes,
        )

    assert sorted(map(describe, edges)) == [
        (1, "A", "B", None, 1),
        (1, "B", "C", None, 2),
        (1, "C", "D", None, 3),
        (3, "A", "C", 1, 3),
        (3, "C", "D", None, 3),
        (4, "A", "D", 2, 6),
    ]


@pytest.mark.parametrize("bad", ["CONCURRENT", "NON-CONCURRENT", None, "n/a"])
@pytest.mark.parametrize("position", [0, 1])
def test_nonbridgeable_rows_are_diagnosed(policy, bad, position):
    census = census_for(policy, L1=("9", "AC"))
    source = [relation("A", "B"), relation("B", "C")]
    source[position]["RELATIONSHIP_TYPE"] = bad
    edges, notes, _, _ = instantiate(policy, census, source)
    assert not edges and [n.code for n in notes] == ["EDGE_NOT_BRIDGEABLE"]
    assert notes[0].line == 1 and notes[0].effect == "INFO"


def test_unknown_hardness_also_diagnosed_and_no_default_lag(policy):
    census = census_for(policy, L1=("9", "AC"))
    for bad in ({"IS_HARD": None}, {"OFFSET_MINUTES": "UNKNOWN"}):
        edges, notes, _, _ = instantiate(
            policy, census, [{**relation("A", "B"), **bad}, relation("B", "C")]
        )
        assert not edges and [n.code for n in notes] == ["EDGE_NOT_BRIDGEABLE"]
    rows = [relation("A", "B", lag=2**31 - 1), relation("B", "C", lag=1)]
    edges, _, _, book = instantiate(policy, census, rows)
    assert not edges and book.reasons(census.job_index[1, "C"])[0].startswith("EDGE_LAG_INVALID:")


def test_missing_cycle_does_not_hide_alternate_entry_or_inflate_lag(policy):
    census = census_for(policy, L1=("9", "ACD"))
    source = [
        relation("A", "X", lag=1),
        relation("Y", "X", lag=200),
        relation("X", "Y", lag=2),
        relation("Y", "C", lag=3),
        relation("X", "D", lag=4),
    ]
    rng = Random(101)
    for _ in range(12):
        rng.shuffle(source)
        edges, _, _, _ = instantiate(policy, census, source)
        assert sorted((census.label(e.succ_job), e.lag_minutes) for e in edges) == [
            ("1/C", 6),
            ("1/D", 5),
        ]
    assert not instantiate(
        policy, census, [relation("Y", "X"), relation("X", "Y"), relation("X", "C")]
    )[0]


def test_cycle_through_carried_job_is_quarantined(policy):
    census = census_for(policy, L1=("9", "A"))
    edges, _, _, book = instantiate(policy, census, [relation("A", "X"), relation("X", "A")])
    assert not edges
    assert book.reasons(census.job_index[1, "A"])[0].startswith("CYCLE_SELF_EDGE:")


def test_iterative_option_chain_and_shared_ancestry(policy):
    census = census_for(policy, L1=("9", "ACD"))
    tasks = ["A", *(f"X{n}" for n in range(3000))]
    rows = [relation(a, b, lag=-1) for a, b in pairwise(tasks)]
    rows.extend([relation(tasks[-1], "C", lag=12), relation(tasks[-1], "D", lag=10)])
    edges, _, counts, _ = instantiate(policy, census, rows)
    assert counts["template_bridged"] == 2
    assert sorted(edge.lag_minutes for edge in edges) == [-2990, -2988]
    assert all(edge.bridged_task_count == 3000 and len(edge.evidence) == 3001 for edge in edges)
    assert edges[0].evidence[0] is edges[1].evidence[0]


def test_memoized_public_frontier():
    memo = {}
    incoming = {
        "C": [(1, "B", "FS", "HARD", 10, "9", "9")],
        "B": [(0, "A", "SF", "HARD", -1, None, None)],
    }

    def carried(soi):
        return {1, 2} if soi == "A" else set()

    assert bridge_frontier(1, "9", "C", incoming, carried, memo) == [("A", "S", 9, True, (0, 1))]
    assert (1, "B") in memo and (1, "C") in memo
    assert bridge_frontier(2, "10", "C", incoming, carried, memo) == []
