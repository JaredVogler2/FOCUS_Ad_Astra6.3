"""Rework and continuation releases retain the exact line, lifecycle, and source evidence."""

from dataclasses import replace
from pathlib import Path

import pytest

from focus.codec import strict_loads
from focus.config import load_settings
from focus.contracts.runs import EvidenceRef
from focus.data.datasets import CaptureResult
from focus.data.graph_rework import in_progress_holds, resolve_rework
from focus.data.graph_types import EdgeType, Side
from focus.data.readiness import DispositionBook
from focus.data.scope import ScopeConfig, build_census
from focus.ids import digest_id
from focus.policy import PolicyError, load_policy_set
from tests.unit.test_durations import _admit

LINE = 1303
DEMO = Path(__file__).resolve().parents[2] / "fixtures/inputs/manufacturing_demo"
RUN = digest_id("RUN", ("demo", "rework"))
HASH = "c" * 64


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _evidence(name, ordinal, revision=None):
    return EvidenceRef(
        digest_id("DS", (RUN, name)), ordinal, revision, HASH, HASH, HASH, None, None, RUN
    )


def _job(soi, *, status="AVAILABLE", line=LINE, parent=None, start=None):
    return {
        "SHOP_ORDER_IDENTIFIER": soi,
        "LINE_NUMBER": line,
        "PARENT_SOI": parent,
        "SHOP_ORDER_STATUS": status,
        "ACT_START": start,
        "TEAM": "PROD-B",
    }


def _neo(child="child", parent="root", status="OPEN", line=LINE):
    return {"LINE_NUMBER": line, "PARENT_SOI": parent, "CHILD_SOI": child, "CHILD_STATUS": status}


def _class(child="child", root="root", kind="NC", origin=None, line=LINE):
    return {
        "LINE_NUMBER": line,
        "CHILD_SOI": child,
        "ROOT_SOI": root,
        "REWORK_CLASS": kind,
        "DEFECT_ORIGIN_TEAM": origin,
    }


def _census(policy, *jobs):
    return build_census(
        CaptureResult("master_task_list", "ROWS", jobs), ScopeConfig("DEMO", "787"), policy
    )


def _resolve(census, policy, neo=(), classes=(), incoming=None):
    book = DispositionBook.from_census(census)
    edges, links, info = resolve_rework(census, policy, neo, classes, incoming or {}, book, _evidence)
    return edges, links, info, book


def _hold_policy(policy, hold):
    key = "rework.started_root_hold"
    return replace(policy, values={**policy.values, key: replace(policy.raw(key), value=hold)})


def test_rework_injection_multiplicity(policy):
    census = _census(policy, _job("root"), _job("nc"), _job("pu"))
    classes = [_class("nc", origin="PROD-A"), _class("pu", kind="PU", origin="SUPPLIER-DEMO")]
    edges, links, info, book = _resolve(census, policy, [_neo("pu"), _neo("nc"), _neo("pu")], classes)
    assert [(l.child_soi, l.rework_class, l.defect_origin_team) for l in links] == [
        ("nc", "NC", "PROD-A"),
        ("pu", "PU", "SUPPLIER-DEMO"),
    ]
    assert not info and len(edges) == 2
    assert {e.pred_job for e in edges} == {census.job_index[LINE, s] for s in ("nc", "pu")}
    for edge, link in zip(edges, links, strict=True):
        assert edge.succ_job == census.job_index[LINE, "root"]
        assert edge.rule == link.injection_basis == "REWORK_INJECTED"
        assert edge.type == EdgeType.FS and edge.hard and edge.lag_minutes == 0
        assert edge.sides == (Side.FINISH, Side.START)
        assert edge.evidence == link.evidence
        assert not book.executable_only_any(link.root_job)
    assert links[1].evidence == (
        _evidence("neo_graph_rework", 0),
        _evidence("neo_graph_rework", 2),
        _evidence("rework_classification", 1),
    )


@pytest.mark.parametrize(
    ("hold", "kind", "codes"),
    [
        ("CONTINUATION", "FS", ["SEQUENCE_VIOLATION", "IN_PROGRESS_CONTINUATION_HOLD"]),
        ("CLOSURE", "FF", ["IN_PROGRESS_CLOSURE_HOLD"]),
    ],
)
def test_started_root_holds(policy, hold, kind, codes):
    census = _census(policy, _job("root", status="IN WORK", start="2026-10-26T05:00:00"), _job("child"))
    (edge,), (link,), _, _ = _resolve(census, _hold_policy(policy, hold), [_neo()])
    assert edge.rule == link.injection_basis == f"REWORK_{hold}_HOLD"
    assert edge.hard and edge.type == kind and edge.lag_minutes == 0
    pred, succ = edge.pred_job, edge.succ_job
    holds = in_progress_holds(census, {succ: {pred}}, {(pred, succ): {edge.type}})
    assert [h.code for h in holds] == codes
    assert all(h.effect == "INFO" and h.entity_key == succ and h.line == LINE for h in holds)
    if hold == "CONTINUATION":
        assert "2026-10-26T05:00:00" in holds[0].detail


def test_invalid_hold_does_not_replace_a_missing_policy(policy):
    census = _census(policy, _job("root"), _job("child"))
    with pytest.raises(PolicyError) as err:
        _resolve(census, _hold_policy(policy, "ASSUME_DONE"), [_neo()])
    assert err.value.code == "POLICY_VALUE_FORBIDDEN"


@pytest.mark.parametrize(
    ("jobs", "parent", "requested", "code", "state"),
    [
        ([_job("child"), _job("root", parent="child")], "root", "root", "REWORK_CYCLE", "QUARANTINED"),
        (
            [_job("child"), _job("root", parent="loop"), _job("loop", parent="root")],
            "root",
            "root",
            "REWORK_CYCLE",
            "QUARANTINED",
        ),
        (
            [_job("child"), _job("root"), _job("other")],
            "other",
            "root",
            "REWORK_LINK_CONFLICT",
            "QUARANTINED",
        ),
        (
            [_job("child"), _job("root", line=1304)],
            "root",
            "root",
            "REWORK_ROOT_UNRESOLVED",
            "UNRESOLVED",
        ),
        ([_job("child"), _job("root")], "root ", "root ", "REWORK_ROOT_UNRESOLVED", "UNRESOLVED"),
        ([_job("child")], "child", "child", "REWORK_CYCLE", "QUARANTINED"),
    ],
)
def test_rework_conflicts(policy, jobs, parent, requested, code, state):
    census = _census(policy, *jobs)
    edges, (link,), _, book = _resolve(census, policy, [_neo(parent=parent)], [_class(root=requested)])
    assert not edges and link.injection_basis == "NONE"
    assert link.link_status == state and link.reasons[-1].startswith(code + ":")
    assert book.final(link.child_job) == "QUARANTINED"
    if state == "UNRESOLVED":
        assert link.root_job is None and link.root_soi is None
        assert requested in link.reasons[-1]
        assert all(book.final(j) == "ADMITTED" for j in book if j != link.child_job)
    else:
        assert book.final(link.root_job) == "QUARANTINED"


def test_nearest_ancestor_is_same_line_and_child_joins_by_union(policy):
    census = _census(
        policy,
        _job("classified"),
        _job("neo"),
        _job("both"),
        _job("intermediate", parent="root"),
        _job("root"),
        _job("root", line=1305),
        _job("absent", line=1305),
    )
    edges, links, info, _ = _resolve(
        census,
        policy,
        [_neo("neo"), _neo("both", "intermediate"), _neo("absent")],
        [_class("classified", kind="CI"), _class("both")],
    )
    assert len(edges) == len(links) == 3
    assert {e.succ_job for e in edges} == {census.job_index[LINE, "root"]}
    assert [l.child_soi for l in links] == ["both", "classified", "neo"]
    assert [l.parent_soi for l in links] == ["intermediate", None, "root"]
    assert [l.rework_class for l in links] == ["NC", "CI", None]
    assert all(l.defect_origin_team is None for l in links)
    assert [n.code for n in info] == ["REWORK_CHILD_NOT_IN_CENSUS"]


def test_deep_rework_tree_reuses_ancestry_without_losing_conflicts(policy):
    # Repeated long walks would require over half a million parent lookups.
    class Parents(dict):
        visits = 0

        def get(self, *args):
            self.visits += 1
            return super().get(*args)

    jobs = [_job("base")]
    rows = []
    for i in range(1100):
        child, parent = f"c{i:04}", jobs[-1]["SHOP_ORDER_IDENTIFIER"]
        jobs.append(_job(child, parent=parent))
        rows.append(_neo(child, parent))
    census = _census(
        policy,
        *jobs,
        _job("sibling", parent="base"),
        _job("z-good"),
        _job("z-off-path"),
        _job("z-reversed"),
        _job("below", parent="z-reversed"),
        _job("z-loop"),
        _job("a", parent="b"),
        _job("b", parent="a"),
    )
    parents = Parents(census.parent_of)
    rows += [
        _neo("z-good", child),
        _neo("z-off-path", child),
        _neo("z-reversed", "below"),
        _neo("z-loop", "a"),
    ]
    classes = [_class("z-good", "c0001"), _class("z-off-path", "sibling")]
    edges, links, _, _ = _resolve(replace(census, parent_of=parents), policy, rows, classes)
    assert len(edges) == 1101
    assert {link.child_soi: link.reasons[-1].split(":")[0] for link in links if link.reasons} == {
        "z-off-path": "REWORK_LINK_CONFLICT",
        "z-reversed": "REWORK_CYCLE",
        "z-loop": "REWORK_CYCLE",
    }
    assert parents.visits < 10 * len(parents)


def test_conflicting_duplicate_cannot_silently_pick_a_root(policy):
    census = _census(policy, _job("child"), _job("a"), _job("b"), _job("other"))
    classes = [_class(root="a"), _class(root="b")]
    for order in (classes, classes[::-1]):
        edges, (link,), _, book = _resolve(census, policy, classes=order)
        assert not edges and link.root_job is None and link.link_status == "UNRESOLVED"
        assert len(link.evidence) == 2
        for name in ("child", "a", "b"):
            job = census.job_index[LINE, name]
            assert book.final(job) == "QUARANTINED"
            assert any(r.startswith("REWORK_LINK_CONFLICT:") for r in book.reasons(job))
        assert book.final(census.job_index[LINE, "other"]) == "ADMITTED"


def test_reopened_rework_completion(policy):
    census = _census(
        policy, _job("root", status="COMPLETE"), _job("child"), _job("a"), _job("b"), _job("other")
    )
    root = census.job_index[LINE, "root"]
    targets = [census.job_index[LINE, k] for k in ("a", "b")]
    incoming = {j: frozenset({root}) for j in targets}
    edges, (link,), notes, book = _resolve(census, policy, [_neo(status="COMPLETE")], incoming=incoming)
    assert [n.code for n in notes] == ["ROOT_CLOSURE_REOPENED"]
    assert [e.succ_job for e in edges] == sorted(targets)
    assert all(
        e.pred_job == link.child_job and e.hard and e.type == "FS" and e.rule == "REWORK_REOPENED_ROOT"
        for e in edges
    )
    assert book.final(root) == "VERIFIED_COMPLETE"
    assert book.reasons(root, "executable_only") == link.reasons
    assert link.reasons[0].startswith("REWORK_STATUS_CONFLICT:")
    assert incoming == {j: frozenset({root}) for j in targets}


@pytest.mark.parametrize(
    ("status", "conflict"), [("OPEN", True), ("COMPLETE", False), (None, False), ("complete", True)]
)
def test_census_completion_is_authoritative(policy, status, conflict):
    census = _census(policy, _job("root"), _job("child", status="COMPLETE"))
    edges, (link,), notes, book = _resolve(census, policy, [_neo(status=status)])
    assert not edges and not notes and link.injection_basis == "NONE"
    assert book.executable_only_any(link.root_job) == conflict


def test_in_progress_keeps_incoming_edge():
    def data(name):
        return [
            r
            for r in strict_loads((DEMO / f"{name}.json").read_bytes())["rows"]
            if r["LINE_NUMBER"] == 1304
        ]

    result, durations, _ = _admit(
        jobs=data("master_task_list"), flow=data("flow_budget"), progress=data("work_progress")
    )
    census = result.census
    pre, root = (census.job_index[1304, f"DEMO-1304-{name}4"] for name in ("PRE", "ROOT"))
    pred = {root: {pre}}
    kinds = {(pre, root): {"FS"}}
    notes = in_progress_holds(census, pred, kinds)
    assert [d.code for d in notes] == ["SEQUENCE_VIOLATION", "IN_PROGRESS_CONTINUATION_HOLD"]
    assert pred == {root: {pre}} and kinds == {(pre, root): {"FS"}}
    assert census.by_id[root].actual_start == "2026-10-26T05:00:00"
    assert census.by_id[pre].earliest == "2026-10-28T00:00:00"
    assert durations.estimates[root].elapsed_minutes == 60
    assert durations.progress[1304, "DEMO-1304-ROOT4"].performed_elapsed_minutes == 40


@pytest.mark.parametrize(
    ("types", "codes"),
    [
        ({"FF"}, ["IN_PROGRESS_CLOSURE_HOLD"]),
        ({"SF"}, ["IN_PROGRESS_CLOSURE_HOLD"]),
        (
            {"SS", "SF"},
            ["SEQUENCE_VIOLATION", "IN_PROGRESS_CONTINUATION_HOLD", "IN_PROGRESS_CLOSURE_HOLD"],
        ),
    ],
)
def test_in_progress_closure_hold_for_ff(policy, types, codes):
    census = _census(
        policy, _job("root", status="IN WORK"), _job("child"), _job("anchor", status="COMPLETE")
    )
    child, root, anchor = (census.job_index[LINE, s] for s in ("child", "root", "anchor"))
    notes = in_progress_holds(
        census, {root: {child, anchor}}, {(child, root): types, (anchor, root): {"FS"}}
    )
    assert [note.code for note in notes] == codes
    if "SS" in types:
        assert "unrecorded time" in notes[0].detail


def test_invalid_optional_record_never_supplies_a_classification(policy):
    census = _census(policy, _job("root"), _job("child"))
    bad_class = _class(origin=42)
    missing_key = _class(child=None, origin="SUPPLIER")
    edges, (link,), _, book = _resolve(census, policy, classes=[missing_key, bad_class])
    assert not edges and link.link_status == "UNRESOLVED"
    assert link.rework_class is None and link.defect_origin_team is None
    assert link.evidence == (_evidence("rework_classification", 1),)
    assert book.final(link.child_job) == "QUARANTINED"


def test_template_and_rework_types_on_one_started_root(policy):
    from focus.data.graph import build_topology

    census = _census(policy, _job("pre"), _job("child"), _job("root", status="IN WORK"))
    rows = [
        {
            "PREDECESSOR_SOI": "pre",
            "SUCCESSOR_SOI": "root",
            "RELATIONSHIP_TYPE": "FINISH <= START",
            "IS_HARD": "Y",
            "OFFSET_MINUTES": 0,
        }
    ]
    root, pre, child = (census.job_index[LINE, n] for n in ("root", "pre", "child"))
    topology = build_topology(
        census,
        _hold_policy(policy, "CLOSURE"),
        "FIXTURE",
        rows,
        [_neo()],
        [_class()],
        DispositionBook.from_census(census),
        {},
        RUN,
        evidence=_evidence,
    )
    assert topology.hard_preds[root] == {pre, child}
    assert topology.edge_types[child, root] == {"FF"}
    assert topology.edge_types[pre, root] == {"FS"}
    assert not topology.cycles
    assert {n.code for n in topology.diagnostics} == {
        "IN_PROGRESS_CONTINUATION_HOLD",
        "SEQUENCE_VIOLATION",
        "IN_PROGRESS_CLOSURE_HOLD",
    }
