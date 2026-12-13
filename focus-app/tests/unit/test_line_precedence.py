"""Shared baseline SOIs identify templates. A job and its release belong to one line."""

import pytest

from focus.data.datasets import CaptureResult
from focus.data.graph import (
    build_topology,
    edge_floors,
    edge_holds,
    materialize,
    propagate,
    unresolved_predecessors,
)
from focus.data.phases import JobPhaseIndex
from focus.data.readiness import DispositionBook
from focus.data.scope import ScopeConfig, build_census
from focus.ids import PhaseKey
from tests.unit.test_template import _evidence, planning, relation


@pytest.fixture(scope="module")
def policy():
    return planning()


def _graph(policy, aircraft, links, statuses=None):
    """Run the same line census, dependency construction and hold propagation as admission."""
    statuses = statuses or {}
    rows = tuple(
        {
            "LINE_NUMBER": line,
            "SHOP_ORDER_IDENTIFIER": soi,
            "SHOP_ORDER_STATUS": statuses.get((line, soi), "AVAILABLE"),
            "MINOR_MODEL_IDENT": model,
            "TEAM": "PROD-A",
        }
        for line, (model, tasks) in aircraft.items()
        for soi in tasks
    )
    census = build_census(
        CaptureResult("master_task_list", "ROWS", rows), ScopeConfig("DEMO", "787"), policy
    )
    book = DispositionBook.from_census(census)
    ref = _evidence("pnet_dag", 0)
    graph = build_topology(
        census,
        policy,
        "FIXTURE",
        links,
        (),
        (),
        book,
        {"pnet_dag": ref.dataset_id},
        ref.source_run_id,
        evidence=_evidence,
    )
    propagate(graph, book, census.verified_complete, census.label)
    for edge in graph.edges:
        assert census.by_id[edge.pred_job].key.line == edge.line
        assert census.by_id[edge.succ_job].key.line == edge.line
    return census, graph, book


def test_identical_baseline_ids_do_not_share_completion_hold_or_release(policy):
    census, graph, book = _graph(
        policy,
        {line: ("9", "AB") for line in (1301, 1302, 1303)},
        [relation("A", "B")],
        {(1301, "A"): "COMPLETE", (1303, "A"): "ON HOLD"},
    )
    ids = census.job_index
    assert len({ids[line, "A"] for line in census.lines}) == 3
    assert census.verified_complete == {ids[1301, "A"]}
    assert len(graph.edges) == 3
    for line in census.lines:
        assert graph.hard_preds[ids[line, "B"]] == {ids[line, "A"]}
    done = census.verified_complete
    assert unresolved_predecessors(graph, ids[1301, "B"], (), done) == ()
    assert unresolved_predecessors(graph, ids[1302, "B"], (), done) == (ids[1302, "A"],)
    assert unresolved_predecessors(graph, ids[1302, "B"], {ids[1302, "A"]}, done) == ()
    assert unresolved_predecessors(graph, ids[1303, "B"], {ids[1302, "A"]}, done) == (ids[1303, "A"],)
    assert book.final(ids[1301, "B"]) == book.final(ids[1302, "B"]) == "ADMITTED"
    assert book.final(ids[1303, "B"]) == "BLOCKED"
    assert book.reasons(ids[1303, "B"]) == ("PREDECESSOR_NOT_SCHEDULABLE: 1303/A",)


@pytest.mark.parametrize(
    ("source", "kind", "floor"), [("FINISH <= START", "FS", 155), ("START <= START", "SS", 95)]
)
def test_direct_rules_bind_local_work_or_release_and_enforce_lag(policy, source, kind, floor):
    census, graph, _ = _graph(
        policy, {1301: ("9", "AB"), 1302: ("9", "AB")}, [relation("A", "B", source, lag=5)]
    )
    ids = census.job_index
    index = JobPhaseIndex(
        {k: PhaseKey(job.key, "WORK", 1).id for k, job in census.by_id.items()},
        {k: PhaseKey(job.key, "RELEASE", 1).id for k, job in census.by_id.items()},
    )
    phase_edges = materialize(graph, (), index, ())
    pred = index.finish_node if kind == "FS" else index.start_node
    assert {(e.pred, e.succ) for e in phase_edges} == {
        (pred(ids[line, "A"]), index.start_node(ids[line, "B"])) for line in census.lines
    }
    for e in phase_edges:
        assert e.type == kind and e.hard and e.rule == "SOURCE_PNET"
        assert edge_floors(e.type, e.lag_minutes, 90, 150) == (floor, None)
        assert not edge_holds(e.type, e.lag_minutes, (90, 150), (floor - 1, floor + 10))
        assert edge_holds(e.type, e.lag_minutes, (90, 150), (floor, floor + 10))


def test_absent_predecessor_bridges_only_to_nearest_ancestor_carried_on_that_line(policy):
    census, graph, book = _graph(
        policy,
        {
            1301: ("9", "XYAB"),
            1302: ("9", "XYB"),
            1303: ("9", "XB"),
            1304: ("9", "B"),
            1305: ("9", "XA"),
        },
        [
            relation("X", "Y", lag=3),
            relation("Y", "A", lag=7),
            relation("A", "B", "START <= START", lag=11),
        ],
        {(1301, "A"): "COMPLETE", (1302, "Y"): "ON HOLD"},
    )
    ids = census.job_index
    into_b = {
        e.line: (
            census.label(e.pred_job),
            e.type,
            e.lag_minutes,
            e.rule,
            tuple(r.ordinal for r in e.evidence),
        )
        for e in graph.edges
        if census.by_id[e.succ_job].key.native_id == "B"
    }
    assert into_b == {
        1301: ("1301/A", "SS", 11, "SOURCE_PNET", (2,)),
        1302: ("1302/Y", "FS", 18, "BRIDGED_PNET", (1, 2)),
        1303: ("1303/X", "FS", 21, "BRIDGED_PNET", (0, 1, 2)),
    }
    assert graph.hard_preds[ids[1302, "B"]] == {ids[1302, "Y"]}
    assert book.final(ids[1302, "B"]) == "BLOCKED"
    assert book.final(ids[1303, "B"]) == "ADMITTED"
    assert (1304, "A") not in ids and (1305, "B") not in ids
    assert ids[1304, "B"] not in graph.hard_preds
    assert book.final(ids[1304, "B"]) == "ADMITTED"
    assert census.verified_complete == {ids[1301, "A"]}


def test_absent_family_has_no_phantom_jobs_or_cross_line_fallback(policy):
    census, graph, book = _graph(
        policy,
        {1301: ("9", "A"), 1302: ("9", ("B", "a", "A ")), 1303: ("9", "C")},
        [relation("A", "B"), relation("NO-SUCH-A", "NO-SUCH-B")],
    )
    assert len(census.by_id) == 5
    assert not graph.edges and not graph.hard_preds and not census.verified_complete
    assert graph.counts["template_absent"] == graph.counts["template_pred_absent"] == 1
    assert all(book.final(job) == "ADMITTED" for job in census.by_id)


def test_minor_model_filters_apply_on_every_direct_and_bridged_hop(policy):
    census, graph, _ = _graph(
        policy,
        {1301: ("9", "XAB"), 1302: ("10", "XAB"), 1303: ("9", "XB"), 1304: ("10", "XB")},
        [
            relation("X", "A", pm="9", sm="9", lag=3),
            relation("A", "B", pm="9", sm="9", lag=7),
            relation("X", "A", "START <= START", pm="10", sm="10", lag=13),
            relation("A", "B", pm="10", sm="10", lag=21),
            relation("X", "A", pm="9", sm="10", lag=1000),
            relation("A", "B", pm="10", sm="9", lag=2000),
        ],
    )
    assert {
        (
            e.line,
            census.by_id[e.pred_job].key.native_id,
            census.by_id[e.succ_job].key.native_id,
            e.type,
            e.lag_minutes,
        )
        for e in graph.edges
    } == {
        (1301, "X", "A", "FS", 3),
        (1301, "A", "B", "FS", 7),
        (1302, "X", "A", "SS", 13),
        (1302, "A", "B", "FS", 21),
        (1303, "X", "B", "FS", 10),
        (1304, "X", "B", "SS", 34),
    }


@pytest.mark.parametrize("width", [5, 7])
def test_interwoven_dependencies_keep_every_source_link_and_isolate_holds(policy, width):
    """Five is a workload example. The seventh predecessor can still block the entire branch."""
    before = [f"A{i}" for i in range(1, width + 1)]
    after = [f"C{i}" for i in range(1, width + 1)]
    tasks = [*before, "B", *after, "D"]
    # The last predecessor feeds only B. Each C also needs a separate upstream
    # operation and all C jobs must finish before D can start.
    pairs = [
        *((a, "B") for a in before),
        *(("B", c) for c in after),
        *((before[i % (width - 1)], c) for i, c in enumerate(after)),
        *((c, "D") for c in after),
    ]
    census, graph, book = _graph(
        policy,
        {1301: ("9", tasks), 1302: ("9", tasks)},
        [relation(a, b, pm="9", sm="9") for a, b in pairs],
        {(1301, before[-1]): "ON HOLD"},
    )
    ids = census.job_index
    assert not graph.cycles
    assert len(graph.edges) == 2 * len(pairs)
    assert {(e.pred_job, e.succ_job, tuple(r.ordinal for r in e.evidence)) for e in graph.edges} == {
        (ids[line, a], ids[line, b], (ordinal,))
        for line in census.lines
        for ordinal, (a, b) in enumerate(pairs)
    }
    for line in census.lines:
        assert graph.hard_preds[ids[line, "B"]] == {ids[line, a] for a in before}
        assert graph.hard_preds[ids[line, "D"]] == {ids[line, c] for c in after}
        for i, c in enumerate(after):
            assert graph.hard_preds[ids[line, c]] == {
                ids[line, "B"],
                ids[line, before[i % (width - 1)]],
            }

    held = ids[1301, before[-1]]
    assert {k for k in census.by_id if book.final(k) == "BLOCKED"} == {
        held,
        ids[1301, "B"],
        *(ids[1301, c] for c in after),
        ids[1301, "D"],
    }
    assert book.reasons(ids[1301, "B"]) == (f"PREDECESSOR_NOT_SCHEDULABLE: 1301/{before[-1]}",)
    assert all(book.final(ids[1302, task]) == "ADMITTED" for task in tasks)
    placed = {ids[1302, a] for a in before} | {ids[1301, a] for a in before[:-1]}
    assert unresolved_predecessors(graph, ids[1301, "B"], placed, ()) == (held,)
    assert unresolved_predecessors(graph, ids[1302, "B"], placed, ()) == ()
    for c in after:
        assert unresolved_predecessors(graph, ids[1302, c], placed, ()) == (ids[1302, "B"],)
    placed.add(ids[1302, "B"])
    placed.update(ids[1302, c] for c in after[:-1])
    assert unresolved_predecessors(graph, ids[1302, "D"], placed, ()) == (ids[1302, after[-1]],)
