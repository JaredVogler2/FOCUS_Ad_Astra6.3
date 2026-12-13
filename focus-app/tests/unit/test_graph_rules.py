"""Typed constraint arithmetic, actual completion times and phase-level gate identities."""

from dataclasses import replace
from datetime import timedelta
from itertools import permutations

import pytest

from focus.codec import canonical_bytes, decode_canonical
from focus.contracts.runs import Edge, EvidenceRef
from focus.data.graph import (
    EdgeType,
    JobEdge,
    Topology,
    anchor_minute,
    concurrency_holds,
    edge_floors,
    edge_holds,
    materialize,
)
from focus.data.parts import PartLink
from focus.data.snapshot_builder import JobFacts
from focus.ids import digest_id
from focus.timebase import from_minute


@pytest.mark.parametrize(
    ("kind", "before", "target"), [("FS", 1000, 0), ("SS", 900, 0), ("FF", 1000, 1), ("SF", 900, 1)]
)
@pytest.mark.parametrize("lag", [0, 15, -30])
def test_typed_equations_and_signed_lag(kind, before, target, lag):
    floor = before + lag
    expected = (None, floor) if target else (floor, None)
    assert edge_floors(kind, lag, 900, 1000) == expected
    for delta in (-1, 0, 1):
        start = floor + delta - (45 if target else 0)
        assert edge_holds(kind, lag, (900, 1000), (start, start + 45)) == (delta >= 0)


def test_two_links_to_one_successor():
    preds = [("FS", 0, (800, 1000)), ("SS", 15, (900, 1020))]
    assert max(edge_floors(t, l, *p)[0] for t, l, p in preds) == 1000
    assert all(edge_holds(t, l, p, (1000, 1005)) for t, l, p in preds)
    assert not all(edge_holds(t, l, p, (999, 1005)) for t, l, p in preds)
    assert edge_holds("FS", -30, (800, 1000), (970, 1000))


def test_absent_predecessor_never_satisfies():
    with pytest.raises(ValueError, match="PREDECESSOR_UNRESOLVED"):
        edge_holds("FS", 0, None, (0, 10))
    with pytest.raises(ValueError, match="PREDECESSOR_UNRESOLVED"):
        concurrency_holds("SAME_START", None, (0, 10))
    with pytest.raises(ValueError, match="EDGE_TYPE_UNSUPPORTED"):
        edge_floors("CONCURRENT", 0, 30, 90)


def test_anchor_ceil_before_clamp_to_cutoff():
    anchor = JobFacts(None, (1,), None, None, None)
    assert anchor_minute(anchor, 100) == 100
    at = from_minute(90)
    assert anchor_minute(replace(anchor, actual_complete=at), 100) == 90
    assert anchor_minute(replace(anchor, actual_complete=at + timedelta(milliseconds=1)), 100) == 91
    assert anchor_minute(replace(anchor, actual_complete=from_minute(101)), 100) == 100


@pytest.mark.parametrize(
    ("mode", "allowed"),
    [("REQUIRED_OVERLAP", {10, 11, 19}), ("NO_OVERLAP", {20, 21}), ("SAME_START", {10})],
)
def test_concurrency_checks_partner_boundaries(mode, allowed):
    assert {
        t for t in (9, 10, 11, 19, 20, 21) if concurrency_holds(mode, (10, 20), (t, t + 12))
    } == allowed
    with pytest.raises(ValueError, match="CONCURRENCY_MODE_UNADMITTED"):
        concurrency_holds("UNKNOWN", (10, 20), (20, 22))


class _Phases:
    def start_node(self, job_id):
        return digest_id("PHS", (job_id, "WORK", 1))

    def finish_node(self, job_id):
        return digest_id("PHS", (job_id, "RELEASE", 1))


def _ref(i):
    return EvidenceRef(
        "DS-" + "d" * 64, i, None, "a" * 64, "b" * 64, "c" * 64, None, None, "RUN-" + "e" * 64
    )


def _edge(**kwargs):
    row = JobEdge(
        "A",
        "B",
        1,
        EdgeType.FS,
        -7,
        True,
        "SOURCE_PNET",
        "FINISH <= START",
        "Y",
        None,
        None,
        (_ref(1),),
    )
    return replace(row, **kwargs)


def _topology(*edges):
    return Topology(tuple(edges), (), {}, {}, {}, (), ("A", "B"), (), {})


@pytest.mark.parametrize(
    ("kind", "mode", "pred", "succ"),
    [
        (EdgeType.FS, None, "RELEASE", "WORK"),
        (EdgeType.SS, None, "WORK", "WORK"),
        (EdgeType.FF, None, "RELEASE", "RELEASE"),
        (EdgeType.SF, None, "WORK", "RELEASE"),
        (EdgeType.CONCURRENT, "REQUIRED_OVERLAP", "WORK", "WORK"),
        (EdgeType.NONCONCURRENT, "NO_OVERLAP", "WORK", "WORK"),
    ],
)
def test_materialize_binds_phase_sides_and_keeps_advisory_metadata(kind, mode, pred, succ):
    row = _edge(type=kind, concurrency_mode=mode, hard=False, raw_hard="N", raw_type=kind.value)
    (edge,) = materialize(_topology(row), (), _Phases(), ())
    assert edge.pred == digest_id("PHS", ("A", pred, 1))
    assert edge.succ == digest_id("PHS", ("B", succ, 1))
    assert edge.concurrency_mode == mode
    assert not edge.hard and edge.lag_minutes == -7
    assert edge.id == digest_id("EDG", (edge.pred, edge.succ, kind.value, -7, "SOURCE_PNET"))
    assert edge.raw_hard == "N" and edge.raw_type == kind.value
    assert decode_canonical(canonical_bytes(edge), Edge) == edge


def test_materialize_retains_hard_rows_provenance_across_duplicate_paths():
    hard = _edge(rule="BRIDGED_PNET", bridged_task_count=2)
    advisory = replace(hard, hard=False, raw_hard="N", bridged_task_count=3, evidence=(_ref(3),))
    for perm in permutations([advisory, hard, hard]):
        (edge,) = materialize(_topology(*perm), (), _Phases(), ())
        assert edge.basis == "TEMPLATE" and edge.rule == "BRIDGED_PNET"
        assert edge.hard and edge.raw_hard == "Y" and edge.bridged_task_count == 2
        assert edge.evidence == (_ref(1), _ref(3))


def test_materialize_includes_chain_rework_and_part_evidence_without_coalescing_rules():
    nodes = _Phases()
    identity = (nodes.start_node("A"), nodes.finish_node("A"), "FS", 0, "AND_RELEASE")
    chain = Edge(
        digest_id("EDG", identity), *identity[:4], True, "QA", identity[4], None, None, None, None, ()
    )
    part = PartLink(digest_id("REL", ("PART", 1, 50501)), "B", (_ref(2),))
    rework = _edge(rule="REWORK_INJECTED", raw_type=None, raw_hard=None, lag_minutes=0)
    topology = _topology(_edge(lag_minutes=0), rework)
    all_edges = materialize(topology, [part, part], nodes, [chain, chain])
    assert [e.id for e in all_edges] == sorted({e.id for e in all_edges})
    by_basis = {e.basis: e for e in all_edges}
    assert by_basis.keys() == {"PART", "QA", "TEMPLATE", "REWORK"}
    assert by_basis["QA"] == chain
    assert by_basis["REWORK"].rule == "REWORK_INJECTED"
    assert by_basis["REWORK"].pred == by_basis["TEMPLATE"].pred
    gate = by_basis["PART"]
    assert gate.pred == part.milestone_id and gate.succ == nodes.start_node("B")
    assert gate.hard and gate.evidence == (_ref(2),)
    assert gate.type == "FS" and gate.rule == "PART_RELEASE" and gate.lag_minutes == 0
