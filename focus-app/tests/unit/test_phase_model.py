"""Sourced production effort, inspection demand and release dependencies across a cut."""

from dataclasses import replace
from datetime import timedelta

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.config import load_settings
from focus.data.calendar_admission import CalendarsStep
from focus.data.datasets import REGISTRY, FixtureDatasetReader
from focus.data.durations import DurationsStep
from focus.data.graph import build_topology, chain_edges, edge_holds, expand_phases, materialize
from focus.data.graph_admission import GraphPartsStep
from focus.data.pools import PoolsStep
from focus.data.qualifications import QualificationsStep
from focus.data.quality import QualityStep
from focus.data.readiness import DispositionBook
from focus.data.snapshot_builder import admit
from focus.data.workforce import WorkforceStep
from focus.ids import digest_id
from focus.policy import PolicyError
from tests.unit.test_durations import _admit, _flow, _job, _progress
from tests.unit.test_graph_topology import edge
from tests.unit.test_phase_plan import _change, _trigger
from tests.unit.test_rework import _evidence
from tests.unit.test_workforce import CUT, _context


@pytest.fixture(scope="module")
def demo():
    cfg = load_settings({})
    directory = cfg.app_root / "fixtures" / "inputs" / "manufacturing_demo"
    reader = FixtureDatasetReader(scope_key=cfg.scope_key, clock=FIXTURE_CLOCK)
    captures = {
        path.stem: reader.capture(REGISTRY[path.stem], directory, CUT)
        for path in sorted(directory.glob("*.json"))
        if path.stem in REGISTRY
    }
    return admit(
        _context(captures),
        steps=(
            WorkforceStep(),
            QualificationsStep(),
            DurationsStep(),
            CalendarsStep(),
            PoolsStep(),
            GraphPartsStep(),
            QualityStep(),
        ),
    )


def _expand(admission, trigger=None, policy=None, progress=None):
    job = admission.census.job_index.get((1301, "FGI"))
    book = DispositionBook(admission.census)
    notes = []
    phases, index, edges = expand_phases(
        admission.census,
        admission.sections["durations"].estimates,
        {j: req.bundle for j, req in admission.sections["qualifications"].requirements.items()},
        {job: replace(trigger, job_id=job)} if trigger is not None else {},
        {},
        policy or admission.ctx.policy,
        book,
        progress=progress,
        cutoff=admission.ctx.cutoff,
        job_facts=admission.ctx.job_facts,
        diagnostics=notes,
    )
    return phases, index, edges, book, notes


def _nodes(phases, job):
    return tuple(p for p in phases if p.job == job)


def test_root3_phase_model(demo):
    root = demo.census.job_index[1303, "DEMO-1303-ROOT3"]
    phases = demo.sections["phases"]
    assert [(p.job, p.sequence_in_job) for p in phases] == sorted(
        (p.job, p.sequence_in_job) for p in phases
    )
    nodes = _nodes(phases, root)
    assert [p.sequence_in_job for p in nodes] == list(range(8))
    assert [(p.kind, p.ordinal, p.elapsed_minutes, p.standard_person_minutes) for p in nodes] == [
        ("WORK", 0, 40, 80),
        ("IP_QA", 0, 20, 20),
        ("WORK", 1, 40, 80),
        ("IP_QA", 1, 25, 25),
        ("WORK", 2, 20, 40),
        ("FINAL_QA", 0, 45, 45),
        ("OTHER_BUYOFF", 0, 20, 20),
        ("RELEASE", 0, 0, 0),
    ]
    assert all(p.status == "OPEN" and p.parent_elapsed_minutes == 100 for p in nodes)
    assert [(p.hold_after_work_minutes, p.hold_evidence) for p in nodes if p.kind == "IP_QA"] == [
        (40, "FIXTURE-OP-0040"),
        (80, "FIXTURE-OP-0080"),
    ]
    assert [p.buyoff_kind for p in nodes if p.is_parallel_branch] == ["ODAUNITMEMBER"]
    assert not nodes[-1].role_demands
    for p in nodes:
        assert p.id == digest_id("PHS", (demo.census.by_id[root].key, p.kind, p.ordinal))
        assert p.role_demands == demo.sections["role_demands"][p.id]
        if p.kind == "WORK":
            (demand,) = p.role_demands
            assert (demand.team, demand.role, demand.count) == ("PROD-B", "MECHANIC", 2)
            assert demand.bundle.groups == (("B",),) and demand.bundle.count == 2
    seq = {p.id: p.sequence_in_job for p in nodes}
    graph = demo.sections["graph"]
    actual = [e for e in graph.edges if e.pred in seq and e.succ in seq]
    assert sorted((seq[e.pred], seq[e.succ], e.rule) for e in actual) == [
        (0, 1, "PHASE_CHAIN"),
        (1, 2, "PHASE_CHAIN"),
        (2, 3, "PHASE_CHAIN"),
        (3, 4, "PHASE_CHAIN"),
        (4, 5, "PHASE_CHAIN"),
        (4, 6, "QA_PARALLEL_BRANCH"),
        (5, 7, "AND_RELEASE"),
        (6, 7, "AND_RELEASE"),
    ]
    for e in actual:
        assert (e.type, e.hard, e.lag_minutes) == ("FS", True, 0)
        assert e.basis == ("SEGMENT" if e.rule == "PHASE_CHAIN" else "QA")
        assert e.id == digest_id("EDG", (e.pred, e.succ, "FS", 0, e.rule))


def test_index_and_materialize(demo):
    phases, index = demo.sections["phases"], demo.sections["phase_index"]
    root3 = demo.census.job_index[1303, "DEMO-1303-ROOT3"]
    root4 = demo.census.job_index[1304, "DEMO-1304-ROOT4"]
    for job in demo.census.by_id:
        nodes = _nodes(phases, job)
        assert index.start_node(job) == nodes[0].id
        assert index.finish_node(job) == nodes[-1].id
        assert nodes[-1].kind == "RELEASE"
        assert nodes[0].kind == ("RELEASE" if job in demo.census.verified_complete else "WORK")
    assert [(p.kind, p.elapsed_minutes, p.standard_person_minutes) for p in _nodes(phases, root4)] == [
        ("WORK", 60, 120),
        ("FINAL_QA", 45, 45),
        ("RELEASE", 0, 0),
    ]
    repairs = {demo.census.job_index[1303, f"DEMO-1303-{soi}"] for soi in ("NC3", "PU3")}
    assert {(e.pred, e.succ) for e in demo.sections["graph"].edges if e.rule == "REWORK_INJECTED"} == {
        (index.finish_node(job), index.start_node(root3)) for job in repairs
    }


def test_final_separate_and_release():
    jobs = ("FGI", "a", "b")
    admission, _, _ = _admit(
        jobs=[_job(s) for s in jobs], flow=[_flow(s, CRITICAL_FLOW_MINUTES=100) for s in jobs]
    )
    trigger = _trigger((40, 20), (80, 25), final=True, buyoffs=("ODAUNITMEMBER",))
    phases, index, chain, book, _ = _expand(admission, trigger)
    topology = build_topology(
        admission.census,
        admission.ctx.policy,
        "FIXTURE",
        [edge("FGI", s) for s in ("a", "b")],
        (),
        (),
        book,
        {},
        admission.ctx.run.id,
        evidence=_evidence,
    )
    edges = materialize(topology, (), index, chain)
    job, a, b = (admission.census.job_index[1301, s] for s in jobs)
    nodes = _nodes(phases, job)
    assert sum(p.elapsed_minutes for p in nodes if p.kind in ("IP_QA", "FINAL_QA")) == 90
    release = index.finish_node(job)
    assert {e.pred for e in edges if e.succ == release} == {nodes[5].id, nodes[6].id}
    assert {e.succ for e in edges if e.pred == release} == {index.start_node(a), index.start_node(b)}


def test_fs_means_at_or_after():
    admission, _, _ = _admit()
    _, _, (first, _), _, _ = _expand(admission, _trigger(final=True))
    assert first.rule == "PHASE_CHAIN"
    for start in (30, 60):
        assert edge_holds(first.type, first.lag_minutes, (0, 30), (start, start + 45))
    assert not edge_holds(first.type, first.lag_minutes, (0, 30), (29, 74))


def test_inspector_demand_contract():
    # Production work owned by team QA still has a mechanic demand (P12-01).
    admission, _, _ = _admit(jobs=[_job(TEAM="QA")])
    trigger = _trigger((20, 45), final=True, buyoffs=("QUALITY", "PARTNER_QT"))
    phases, *_ = _expand(admission, trigger)
    assert [p.kind for p in phases] == [
        "WORK",
        "IP_QA",
        "WORK",
        "FINAL_QA",
        "OTHER_BUYOFF",
        "OTHER_BUYOFF",
        "RELEASE",
    ]
    for p in phases[:-1]:
        (demand,) = p.role_demands
        assert demand.team == "QA"
        if p.kind == "WORK":
            assert (demand.role, demand.count, demand.bundle.census) == (
                "MECHANIC",
                2,
                "affirmatively_none",
            )
        else:
            assert (demand.role, demand.count, demand.bundle.census) == ("INSPECTOR", 1, "required")
            assert demand.bundle.groups == (("QA",),)
    with pytest.raises(PolicyError) as exc:
        _expand(admission, trigger, _change(admission.ctx.policy, "qa.inspector_cert_groups", ()))
    assert exc.value.code == "QA_BUNDLE_EMPTY"


def test_wait_policy_retained_crew():
    admission, _, _ = _admit(flow=[_flow(CRITICAL_FLOW_MINUTES=480)])
    trigger = _trigger((245, 20), (420, 25), final=True)
    phases, *_ = _expand(admission, trigger)
    assert all(p.retained_crew_from is None for p in phases)
    key = "qa.crew_during_ip"
    waiting, *_ = _expand(admission, trigger, _change(admission.ctx.policy, key, "WAIT"))
    assert [p.id for p in waiting] == [p.id for p in phases]
    assert [p.retained_crew_from for p in waiting if p.retained_crew_from] == [
        phases[1].id,
        phases[3].id,
    ]
    assert [p.kind for p in waiting if p.retained_crew_from] == ["IP_QA", "IP_QA"]
    with pytest.raises(PolicyError) as exc:
        _expand(admission, trigger, _change(admission.ctx.policy, key, "ASSUME_FREE"))
    assert exc.value.code == "POLICY_VALUE_FORBIDDEN"


def test_anchor_and_unavailable_phases():
    admission, _, _ = _admit(
        jobs=[
            _job(
                "A",
                SHOP_ORDER_STATUS="COMPLETE",
                ACT_START="2026-10-26T04:00:00",
                ACT_COMP="2026-10-26T05:00:00",
            ),
            _job("B", SHOP_ORDER_STATUS="COMPLETE"),
            _job("C"),
            _job("D"),
            _job("E"),
        ],
        flow=[_flow("C", CRITICAL_FLOW_MINUTES=0, TOTAL_MECHANICS=3), _flow("E", TOTAL_MECHANICS=0)],
    )
    phases, index, edges, *_ = _expand(admission)
    assert len(phases) == 8 and len(edges) == 3
    for soi in "AB":
        job = admission.census.job_index[1301, soi]
        (anchor,) = _nodes(phases, job)
        assert (anchor.kind, anchor.status, anchor.role_demands) == ("RELEASE", "COMPLETE", ())
        assert index.start_node(job) == index.finish_node(job) == anchor.id
        assert not chain_edges([anchor])
        if soi == "A":
            assert (anchor.actual_start, anchor.actual_end) == (
                CUT - timedelta(hours=2),
                CUT - timedelta(hours=1),
            )
        else:
            assert anchor.actual_start is None and anchor.actual_end == CUT
    for soi, crew in (("C", 3), ("D", 0), ("E", 0)):
        work, release = _nodes(phases, admission.census.job_index[1301, soi])
        assert (work.kind, release.kind) == ("WORK", "RELEASE")
        assert work.label.endswith("work (duration unavailable)")
        assert work.elapsed_minutes == work.standard_person_minutes == work.parent_elapsed_minutes == 0
        assert work.role_demands[0].count == work.role_demands[0].bundle.count == crew


def test_chain_never_admits_foreign_or_completed_work():
    admission, _, _ = _admit(jobs=[_job(), _job("other", SHOP_ORDER_STATUS="COMPLETE")])
    phases, *_ = _expand(admission)
    anchor = next(p for p in phases if p.status == "COMPLETE")
    work, release = (p for p in phases if p.status == "OPEN")
    with pytest.raises(ValueError, match="RELEASE_MISSING"):
        chain_edges([work])
    with pytest.raises(ValueError, match="COMPLETE_PHASE_REPLANNED"):
        chain_edges([work, anchor])
    with pytest.raises(ValueError, match="INVALID_PHASE_CHAIN"):
        chain_edges([work, anchor, release])


def test_unknown_requirements_are_not_waived():
    admission, _, _ = _admit(requirement_census=[])
    (work, _), *_ = _expand(admission)
    assert admission.book.final(work.job) == "BLOCKED"
    assert work.role_demands[0].bundle is None


def test_past_hold_preserves_both_restrictions():
    admission, _, (est,) = _admit(
        jobs=[_job(SHOP_ORDER_STATUS="IN WORK")],
        progress=[_progress(PERFORMED_ELAPSED_MINUTES=70, REMAINING_ELAPSED_MINUTES=130)],
    )
    phases, _, _, book, _ = _expand(admission, _trigger((50, 20), (120, 25)), progress={est.job_id: 70})
    assert [p.elapsed_minutes for p in phases] == [50, 25, 80, 0]
    assert phases[1].hold_after_work_minutes == 120
    reasons = book.reasons(est.job_id, "executable_only")
    assert reasons == book.reasons(est.job_id, "conditional")
    assert len(reasons) == 1 and reasons[0].startswith("IP_HOLD_STATUS_UNKNOWN:")


@pytest.mark.parametrize(
    ("basis", "efforts"), [("TOTAL_LABOR_MINUTES", [41, 40, 20]), ("ELAPSED_TIMES_CREW", [80, 80, 40])]
)
def test_carve_out_reports_and_conserves(basis, efforts):
    admission, _, (est,) = _admit(
        flow=[_flow(CRITICAL_FLOW_MINUTES=190, TOTAL_LABOR_MINUTES=101)],
        override=("duration.standard_effort_basis", basis),
    )
    policy = _change(admission.ctx.policy, "qa.standard_includes_inspection_minutes", True)
    phases, _, _, book, (note,) = _expand(admission, _trigger((40, 20), (80, 25), final=True), policy)
    assert all(p.parent_elapsed_minutes == 100 for p in phases)
    assert [p.standard_person_minutes for p in phases if p.kind == "WORK"] == efforts
    assert note.code == "QA_MINUTES_CARVED" and note.entity_key == est.job_id
    assert note.detail == "QA_MINUTES_CARVED: 90" and book.final(est.job_id) == "ADMITTED"


def test_reconciliation_failure_keeps_the_uncarved_placeholder():
    admission, _, (est,) = _admit(flow=[_flow(CRITICAL_FLOW_MINUTES=80)])
    policy = _change(admission.ctx.policy, "qa.standard_includes_inspection_minutes", True)
    phases, _, _, book, notes = _expand(admission, _trigger((40, 45), final=True), policy)
    assert not notes and book.final(est.job_id) == "BLOCKED"
    assert book.reasons(est.job_id)[0].startswith("QA_RECONCILIATION_INVALID:")
    assert [(p.kind, p.elapsed_minutes) for p in phases] == [("WORK", 80), ("RELEASE", 0)]
