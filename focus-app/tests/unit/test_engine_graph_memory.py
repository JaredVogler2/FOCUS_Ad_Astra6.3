"""Exact engine graph indexes with sparse partners and immutable per-job views."""

from collections.abc import Mapping
from dataclasses import replace
from random import Random
from types import MappingProxyType, SimpleNamespace

import pytest

from focus.engine.model import EngineContext, _index_edges
from tests.unit.test_engine_context import _variant
from tests.unit.test_engine_context import snapshot as fixture_snapshot


@pytest.fixture(scope="module")
def cut(tmp_path_factory):
    return fixture_snapshot.__wrapped__(tmp_path_factory)


def _reference(phases, releases, edges):
    # Independent dense reference for the prior engine's stable global sort.
    nodes = (*phases, *releases)
    incoming, outgoing, paired = ({k: [] for k in nodes} for _ in range(3))
    notes = []
    for edge in sorted(edges, key=lambda e: e.id):
        if not edge.hard:
            notes.append(edge)
        elif edge.type in {"CONCURRENT", "NONCONCURRENT"}:
            paired[edge.succ].append(edge)
            paired[edge.pred].append(edge)
        else:
            incoming[edge.succ].append(edge)
            outgoing[edge.pred].append(edge)
    return (
        *({k: tuple(v) for k, v in m.items()} for m in (incoming, outgoing, paired)),
        tuple(notes),
    )


def _same_mapping(actual, expected):
    assert isinstance(actual, Mapping)
    assert actual == expected
    assert list(actual.items()) == list(expected.items())
    assert list(reversed(actual)) == list(reversed(expected))
    assert actual.get("unknown") is None and "unknown" not in actual
    with pytest.raises(KeyError):
        actual["unknown"]
    with pytest.raises(TypeError):
        actual["new"] = ()
    detached = actual.copy()
    detached.clear()
    assert len(actual) == len(expected)


@pytest.mark.parametrize("paired", [True, False])
def test_sparse_pairs_keep_all_empty_nodes_and_stable_local_edge_order(paired):
    phases = dict.fromkeys(["Z", "A", "C", "B", "isolated"])
    releases = dict.fromkeys(["release-2", "release-1"])
    kinds = ["FS", "SS", "FF", "SF"]
    if paired:
        kinds.extend(["CONCURRENT", "NONCONCURRENT"])
    rng = Random(2601027)
    # Include ties and duplicates to check the same stable ordering by ID,
    # even when several kinds and advisory relationships share endpoints.
    edges = []
    for i in range(120):
        pred, succ = rng.sample("ZACB", k=2)
        edges.append(
            SimpleNamespace(
                id=f"E-{i % 13}",
                pred=pred,
                succ=succ,
                type=rng.choice(kinds),
                hard=i % 7 != 0,
                ordinal=i,
            )
        )
    edges.append(SimpleNamespace(id="E-0", pred="release-1", succ="Z", type="FS", hard=True))
    edges.append(edges[3])
    rng.shuffle(edges)
    expected = _reference(phases, releases, edges)
    actual = _index_edges(phases, releases, iter(edges))
    phases.clear()
    releases.clear()
    edges.clear()
    for view, control in zip(actual[:3], expected[:3], strict=True):
        _same_mapping(view, control)
        assert view["isolated"] == view["release-2"] == ()
        assert all(type(group) is tuple for group in view.values())
    assert actual[3] == expected[3]


@pytest.mark.parametrize("kind,hard", [("CONCURRENT", True), ("SS", False), ("FS", True)])
@pytest.mark.parametrize("pred,succ", [("missing", "A"), ("A", "release"), ("A", "missing")])
def test_every_relationship_checks_both_endpoints(kind, hard, pred, succ):
    edge = SimpleNamespace(id="id", pred=pred, succ=succ, type=kind, hard=hard)
    with pytest.raises(ValueError, match="EDGE_ENDPOINT_MISSING"):
        _index_edges({"A": None}, {"release": None}, (edge,))


def test_reversed_inventory_matches_frozen_sorted_job_and_edge_indexes(cut):
    graph = cut.sections["graph"]
    phases = tuple(reversed(cut.sections["phases"]))
    edges = tuple(reversed(graph.edges))
    changed = _variant(cut, phases=phases, graph=replace(graph, edges=edges))
    ctx = EngineContext.from_snapshot(changed)
    reference = EngineContext.from_snapshot(cut)
    expected = {key: [] for key in sorted(ctx.jobs)}
    for phase in phases:
        expected[phase.job].append(phase)
    jobs = {j: tuple(sorted(group, key=lambda p: p.sequence_in_job)) for j, group in expected.items()}
    _same_mapping(ctx.job_phases, jobs)
    _same_mapping(ctx.job_chain, {j: tuple(p.id for p in group) for j, group in jobs.items()})
    assert ctx.open_phases == reference.open_phases
    assert ctx.tails == reference.tails
    assert list(ctx._placeability.items()) == list(reference._placeability.items())
    assert list(ctx._anchors.items()) == list(reference._anchors.items())
    incoming, outgoing, paired, advisory = _reference(ctx.phases, ctx.releases, edges)
    _same_mapping(ctx.preds, incoming)
    _same_mapping(ctx.succs, outgoing)
    _same_mapping(ctx.partners, paired)
    assert ctx.advisory_edges == advisory


@pytest.mark.parametrize("damage", ["foreign", "missing"])
def test_inventory_cannot_gain_or_lose_a_job(cut, damage):
    ctx = EngineContext.from_snapshot(cut)
    job = next(iter(ctx.jobs))
    if damage == "foreign":
        ctx.jobs = MappingProxyType({k: v for k, v in ctx.jobs.items() if k != job})
    else:
        ctx.phases = MappingProxyType({k: p for k, p in ctx.phases.items() if p.job != job})
    with pytest.raises(ValueError, match="PHASE_INVENTORY_MISMATCH"):
        ctx._init_graph()
