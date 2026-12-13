"""A236. Break one fact at a time, including mutations that conserve plausible totals."""

from copy import copy
from dataclasses import replace
from fractions import Fraction

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.config import load_settings
from focus.contracts.runs import DurationEstimate, Edge, RequirementBundle, Unavailable
from focus.data import phases
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.datasets import CaptureResult
from focus.data.fixture_store import FixtureStore
from focus.data.inspections import Hold, InspectionTrigger
from focus.data.phase_checks import check_phase_model
from focus.data.readiness import DispositionBook
from focus.data.scope import ScopeConfig, build_census
from focus.data.snapshot_builder import JobFacts
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.ids import digest_id
from focus.policy import load_policy_set


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _change(policy, key, value):
    return replace(policy, values={**policy.values, key: replace(policy.raw(key), value=value)})


def _model(policy, *, status="PLANNED", elapsed=100, labor=None, holds=True, unavailable=False):
    # A QA-owned production job still requires mechanics. Its production certificate is B.
    row = {
        "LINE_NUMBER": 1303,
        "SHOP_ORDER_IDENTIFIER": "ROOT3",
        "TEAM": "QA",
        "SHOP_ORDER_STATUS": status,
    }
    rows = [row]
    if status == "COMPLETE":
        # A completed job is retained only on a line with unfinished work.
        rows.append(dict(row, SHOP_ORDER_IDENTIFIER="OPEN", SHOP_ORDER_STATUS="PLANNED"))
    census = build_census(
        CaptureResult("master_task_list", "ROWS", tuple(rows)), ScopeConfig("DEMO", "787"), policy
    )
    job = census.job_index[1303, "ROOT3"]
    locations = (Hold(1, 40, 20, "first"), Hold(2, 80, 25, "second")) if holds else ()
    trigger = InspectionTrigger(
        job,
        True,
        True,
        True,
        ("QUALITY", "ODAUNITMEMBER"),
        locations,
        "SOURCED" if holds else "UNKNOWN_LOCATION",
        {},
        (),
    )
    durations = {}
    if status != "COMPLETE":
        durations[job] = (
            Unavailable(job, ("STANDARD_MISSING",), None)
            if unavailable
            else DurationEstimate(
                job,
                elapsed,
                Fraction(elapsed),
                2,
                labor or elapsed * 2,
                "REMAINING_ELAPSED" if status == "IN WORK" else "FLOW_CRITICAL_MINUTES",
                None,
                None,
                None,
                policy.policy_id,
                "a" * 64,
                (),
            )
        )
    params = {
        "policy": policy,
        "census": census,
        "durations": durations,
        "triggers": {job: trigger},
        "requirements": {job: RequirementBundle((("B",),), "MECHANIC", 0, "required", ())},
        "buyoff_minutes": {"ODAUNITMEMBER": 37},
        "progress": {job: 40} if status == "IN WORK" else {},
        "job_facts": {job: JobFacts(None, (0,), None, None, None)},
        "cutoff": FIXTURE_CLOCK.now(),
    }
    if status == "COMPLETE":
        other = census.job_index[1303, "OPEN"]
        durations[other] = Unavailable(other, ("STANDARD_MISSING",), None)
        params["triggers"][other] = replace(trigger, job_id=other)
    nodes, index, edges = phases.expand_phases(reasons=DispositionBook(census), **params)
    params.update(phases=nodes, index=index, edges=edges)
    assert check_phase_model(**params) == []
    return params


def _assert_error(model, code, **changes):
    issues = check_phase_model(**{**model, **changes})
    assert code in {entry.partition(":")[0] for entry in issues}, issues


def _alter(model, seq, **changes):
    nodes = list(model["phases"])
    nodes[seq] = replace(nodes[seq], **changes)
    return nodes


@pytest.mark.parametrize(
    ("seq", "changes", "code"),
    [
        (0, {"elapsed_minutes": 39}, "WORK_NOT_CONSERVED"),
        (2, {"standard_person_minutes": 79}, "PARENT_NOT_CONSERVED"),
        (3, {"hold_after_work_minutes": 81}, "IP_POSITION_MISMATCH"),
        (1, {"hold_evidence": "other source"}, "IP_ALLOCATION_MISMATCH"),
        (1, {"elapsed_minutes": 45, "standard_person_minutes": 45}, "IP_ALLOCATION_MISMATCH"),
        (5, {"elapsed_minutes": 46, "standard_person_minutes": 46}, "FINAL_QA_MISMATCH"),
        (6, {"buyoff_kind": "ODAUNITMEMBER"}, "BUYOFF_MISMATCH"),
        (7, {"elapsed_minutes": 20, "standard_person_minutes": 20}, "BUYOFF_MISMATCH"),
        (7, {"sequence_in_job": 3}, "PHASE_SEQUENCE_INVALID"),
        (8, {"parent_elapsed_minutes": 101}, "PARENT_NOT_CONSERVED"),
        (8, {"status": "COMPLETE"}, "COMPLETE_PHASE_REPLANNED"),
    ],
)
def test_bad_phase_rejected(policy, seq, changes, code):
    model = _model(policy)
    _assert_error(model, code, phases=_alter(model, seq, **changes))


def test_demand_mutations(policy):
    model = _model(policy)
    nodes = model["phases"]
    work, qa = nodes[0].role_demands[0], nodes[1].role_demands[0]
    for i, wrong, code in (
        (0, replace(work, team="ASSEMBLY"), "ROLE_MISMATCH"),
        (0, replace(work, count=1, bundle=replace(work.bundle, count=1)), "CREW_SIZE_MISMATCH"),
        (0, replace(work, bundle=None), "REQUIREMENT_MISMATCH"),
        (1, replace(qa, bundle=None), "ROLE_MISMATCH"),
        (3, replace(qa, team="ASSEMBLY"), "ROLE_MISMATCH"),
        (5, replace(qa, bundle=replace(qa.bundle, groups=(("B",),))), "ROLE_MISMATCH"),
    ):
        _assert_error(model, code, phases=_alter(model, i, role_demands=(wrong,)))
    # Bypass construction-time checks to prove the independent audit also catches an invalid release.
    bad = copy(nodes[-1])
    object.__setattr__(bad, "role_demands", (work,))
    _assert_error(model, "RELEASE_HAS_CREW", phases=(*nodes[:-1], bad))


def test_missing_duplicate_and_foreign_gates(policy):
    model = _model(policy)
    nodes, edges = model["phases"], model["edges"]
    for i, edge in enumerate(edges):
        _assert_error(model, f"MISSING_{edge.rule}", edges=edges[:i] + edges[i + 1 :])
    _assert_error(model, "INVALID_PHASE_EDGE", edges=(*edges, edges[0]))
    _assert_error(model, "INVALID_PHASE_EDGE", edges=(replace(edges[0], hard=False), *edges[1:]))
    _assert_error(model, "RELEASE_MISMATCH", phases=nodes[:-1])
    _assert_error(model, "PHASE_COVERAGE_MISMATCH", phases=())
    _assert_error(model, "TRIGGER_COVERAGE_MISMATCH", triggers={})
    _assert_error(
        model, "PHASE_INDEX_MISMATCH", index=replace(model["index"], starts={nodes[0].job: nodes[1].id})
    )
    pred, succ = nodes[5].id, nodes[0].id  # FINAL cannot satisfy an outgoing FS.
    key = digest_id("EDG", (pred, succ, "FS", 0, "SOURCE_PNET"))
    wrong = Edge(key, pred, succ, "FS", 0, True, "TEMPLATE", "SOURCE_PNET", None, None, None, None, ())
    _assert_error(model, "INVALID_PHASE_ENDPOINT", edges=(*edges, wrong))


def test_even_a_matching_ip_schedule_must_agree_with_the_policy_budget(policy):
    model = _model(policy)
    ((job, trigger),) = model["triggers"].items()
    # The trigger and both phase lengths match each other but charge 45 per hold.
    doubled = replace(
        trigger, ip_holds=tuple(replace(h, inspector_minutes=45) for h in trigger.ip_holds)
    )
    wrong = tuple(
        replace(p, elapsed_minutes=45, standard_person_minutes=45) if p.kind == "IP_QA" else p
        for p in model["phases"]
    )
    _assert_error(model, "IP_ALLOCATION_MISMATCH", phases=wrong, triggers={job: doubled})


def test_same_totals_wrong_allocations(policy):
    model = _model(_change(policy, "duration.standard_effort_basis", "TOTAL_LABOR_MINUTES"), labor=101)
    wrong = _alter(model, 0, standard_person_minutes=40)
    wrong[2] = replace(wrong[2], standard_person_minutes=41)
    _assert_error(model, "PARENT_NOT_CONSERVED", phases=wrong)
    wrong = _alter(model, 1, elapsed_minutes=25, standard_person_minutes=25)
    wrong[3] = replace(wrong[3], elapsed_minutes=20, standard_person_minutes=20)
    _assert_error(model, "IP_ALLOCATION_MISMATCH", phases=wrong)
    model = _model(policy, elapsed=500, holds=False)
    wrong = _alter(model, 0, elapsed_minutes=166, standard_person_minutes=332)
    wrong[2] = replace(wrong[2], elapsed_minutes=167, standard_person_minutes=334)
    _assert_error(model, "SEGMENT_INVALID", phases=wrong)


def test_progress_wait_and_embedded_minutes(policy):
    wait = _change(policy, "qa.crew_during_ip", "WAIT")
    model = _model(wait, status="IN WORK")
    assert [p.hold_after_work_minutes for p in model["phases"] if p.kind == "IP_QA"] == [80]
    _assert_error(model, "INVALID_RETAINED_CREW", phases=_alter(model, 1, retained_crew_from=None))
    _assert_error(model, "IP_ALLOCATION_MISMATCH", progress={})
    embedded = _change(policy, "qa.standard_includes_inspection_minutes", True)
    _model(embedded, elapsed=190)
    _model(embedded, status="IN WORK")
    blocked = _model(embedded, elapsed=80)
    assert [p.kind for p in blocked["phases"]] == ["WORK", "RELEASE"]
    _assert_error(blocked, "WORK_NOT_CONSERVED", phases=_alter(blocked, 0, elapsed_minutes=79))


def test_anchor_and_unavailable_cannot_be_replanned(policy):
    anchor = _model(policy, status="COMPLETE")
    pos = next(i for i, p in enumerate(anchor["phases"]) if p.status == "COMPLETE")
    _assert_error(anchor, "ANCHOR_TIME_MISMATCH", phases=_alter(anchor, pos, actual_end=None))
    _assert_error(anchor, "COMPLETE_PHASE_REPLANNED", phases=_alter(anchor, pos, status="OPEN"))
    missing = _model(policy, unavailable=True)
    _assert_error(missing, "INVALID_PLACEHOLDER", phases=_alter(missing, 0, elapsed_minutes=1))


def test_invariants_reject_bad_model(tmp_path, monkeypatch):
    cfg = load_settings({})
    store = FixtureStore(tmp_path)
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), repo, Snapshots(store))
    request = AcquireRequest("fixture", cfg.scope_key, FIXTURE_CLOCK.now(), "phase-check")
    expand = phases.expand_phases

    def lose_minute(*args, **kwargs):
        nodes, index, edges = expand(*args, **kwargs)
        seq = next(
            i
            for i, p in enumerate(nodes)
            if p.key.job.native_id == "DEMO-1303-ROOT3" and p.kind == "WORK" and p.elapsed_minutes == 40
        )
        return (*nodes[:seq], replace(nodes[seq], elapsed_minutes=39), *nodes[seq + 1 :]), index, edges

    monkeypatch.setattr(phases, "expand_phases", lose_minute)
    result = acquire_admit(request, deps)
    assert result.status == "REJECTED" and result.reject_code == "SNAPSHOT_INVARIANT_FAILED"
    assert result.reject_detail and "JOB-" in result.reject_detail
    assert not result.snapshot_id and not result.head_moved and repo.head(cfg.scope_key) is None
    assert repo.read_run(result.run_id).status == "REJECTED"
