"""Join real signed synthetic obligations, credentials and verified observations."""

from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from focus.analytics.recognition_inputs import inputs, prepare_inputs
from focus.clock import FixedClock
from focus.contracts.planning import CommitmentResult
from focus.ids import digest_id
from focus.performance.collection import collect_observations
from focus.performance.context import plan_inputs, registry_with_history
from tests.integration.test_pipeline_flow import progress, setup
from tests.integration.test_publication_service import role

AT = datetime(2026, 10, 26, 20, tzinfo=UTC)
SHIFT = "DEMO:2026-10-26:S1"


@pytest.fixture(scope="module")
def accepted(tmp_path_factory):
    ctx = setup(tmp_path_factory.mktemp("recognition"))
    progress(ctx, "source", "app", "stager", "signer")
    evaluator = replace(role(ctx[0], "evaluator"), clock=FixedClock(AT))
    collect_observations(evaluator, AT)
    registry, history = registry_with_history(evaluator, AT)
    goal = registry.goal_of_record("PROD-A", SHIFT)
    candidate, snapshot = plan_inputs(evaluator, goal.plan_id)
    return registry, history, candidate, snapshot


def _unit(goal, name, kind="WORK", segment=None):
    return next(
        u
        for u in goal.units
        if u.job.native_id.endswith("-" + name) and u.phase.kind == kind and u.segment == segment
    )


def _phase(snapshot, name, kind="WORK"):
    return next(
        p
        for p in snapshot.sections["phases"]
        if p.key.job.native_id.endswith("-" + name) and p.kind == kind and p.ordinal == 0
    )


def _event(history, work, minute, *, kind="COMPLETED", observed=AT):
    source = next(e for e in history.events if e.source_key == "A1-DONE")
    key = f"{work.id}-{kind}-{minute}"
    return replace(
        source,
        id=digest_id("EVT", (key,)),
        source_key=key,
        work=work,
        job=work.job,
        kind=kind,
        effective_at=AT.replace(hour=11, minute=minute),
        observed_at=observed,
        recorded_at=observed,
        ingested_at=observed,
    )


def test_replay_signed_facts_and_guard_original_binding(accepted):
    reg, history, _, snapshot = accepted
    goal = reg.goal_of_record("PROD-A", SHIFT)
    project = prepare_inputs(*accepted, AT)
    assert project(goal) == {
        "unlocks": {
            _unit(goal, "A1").id: (
                _phase(snapshot, "A1", "RELEASE").id,
                snapshot.id,
                (_phase(snapshot, "A2").job,),
            )
        },
        "kept": {},
        "eligible": frozenset(),
        "scarce": frozenset(),
    }
    # B1 was merely reported. The split work on ROOT3 has progress only.
    assert not project(reg.goal_of_record("PROD-B", SHIFT))["unlocks"]
    assert project(goal) == inputs(*accepted, goal, AT)
    with pytest.raises(ValueError, match="ACCEPTED_PLAN_MISMATCH"):
        prepare_inputs(reg, history, SimpleNamespace(purpose="FORECAST"), snapshot, AT)
    with pytest.raises(ValueError, match="PLAN_NOT_OF_RECORD"):
        project(replace(goal, grading_policy_id=digest_id("POL", ("other",))))


def test_unlock_requires_last_missing_mandatory_predecessor(accepted):
    reg, hist, candidate, snapshot = accepted
    goal = reg.goal_of_record("PROD-B", SHIFT)
    pu, nc = _unit(goal, "PU3"), _unit(goal, "NC3")
    first = _event(hist, pu.phase, 1)
    second = _event(hist, nc.phase, 2)

    def award(*events):
        h = replace(hist, events=events, intervals=())
        return inputs(reg, h, candidate, snapshot, goal, AT)["unlocks"]

    assert award(first) == {}
    assert (
        award(second, first)
        == award(first, second)
        == {
            nc.id: (
                _phase(snapshot, "NC3", "RELEASE").id,
                snapshot.id,
                (_phase(snapshot, "ROOT3").job,),
            )
        }
    )
    assert award(first, replace(second, verified=False)) == {}
    assert award(first, replace(second, effective_at=first.effective_at)) == {}
    assert award(first, _event(hist, nc.phase, 2, observed=AT + timedelta(minutes=1))) == {}
    assert award(first, second, _event(hist, nc.phase, 3, kind="REOPENED")) == {}
    assert award(first, second, _event(hist, _phase(snapshot, "ROOT3").key, 0, kind="STARTED")) == {}


def _retarget(edge, dst):
    key = digest_id("EDG", (edge.pred, dst, edge.type, edge.lag_minutes, edge.rule))
    return replace(edge, id=key, succ=dst)


def _extra_edges(snapshot, *extra):
    graph = snapshot.sections["graph"]
    sections = {**snapshot.sections, "graph": replace(graph, edges=(*graph.edges, *extra))}
    return replace(snapshot, sections=sections)


def test_firebreak_needs_an_earned_planned_release(accepted):
    reg, hist, candidate, snapshot = accepted
    goal = reg.goal_of_record("PROD-A", SHIFT)
    # Controlled graph surgery isolates a fan-out from a real planned release.
    # A second line with repeated task identifiers is never an eligible target.
    graph = snapshot.sections["graph"]
    a1, a2 = _phase(snapshot, "A1", "RELEASE"), _phase(snapshot, "A2")
    raw = next(e for e in graph.edges if e.pred == a1.id and e.succ == a2.id)
    with pytest.raises(ValueError, match="CROSS_AIRCRAFT_PRECEDENCE"):
        inputs(
            reg,
            hist,
            candidate,
            _extra_edges(snapshot, _retarget(raw, _phase(snapshot, "B2").id)),
            goal,
            AT,
        )

    # Manufacture two distinct successor identities on line 1301 using the
    # same shape as A2. A second edge to an existing job cannot inflate the count.
    phases = snapshot.sections["phases"]
    extra = []
    for name in ("1301-COPY1", "1301-COPY2"):
        key = replace(a2.key, job=replace(a2.key.job, native_id=name))
        extra.append(replace(a2, key=key, id=key.id, job=key.job.id))
    copy = replace(snapshot, sections={**snapshot.sections, "phases": (*phases, *extra)})
    fan = _extra_edges(copy, raw, *(_retarget(raw, p.id) for p in extra))
    assert inputs(reg, hist, candidate, fan, goal, AT)["unlocks"] == {
        _unit(goal, "A1").id: (a1.id, snapshot.id, tuple(sorted({a2.job, *(p.job for p in extra)})))
    }
    original = next(e for e in hist.events if e.source_key == "A1-DONE")
    offplan = replace(
        original,
        effective_at=(goal.ot_window or goal.window).end,
        recorded_at=AT,
        observed_at=AT,
        ingested_at=AT,
    )
    assert not inputs(reg, replace(hist, events=(offplan,), intervals=()), candidate, fan, goal, AT)[
        "unlocks"
    ]


def _candidate(candidate, **updates):
    return SimpleNamespace(
        **{
            "snapshot_id": candidate.snapshot_id,
            "purpose": candidate.purpose,
            "assignments": candidate.assignments,
            "commitment_results": candidate.commitment_results,
            **updates,
        }
    )


def test_split_slot_uses_all_original_segments_and_the_verified_crew(accepted):
    reg, hist, candidate, snapshot = accepted
    qa = reg.goal_of_record("QA", SHIFT)
    planned = _unit(qa, "ROOT3", "FINAL_QA", 1)
    ids = {u.id for u in qa.units if u.phase == planned.phase}
    assert len(ids) == 2
    a = next(a for a in candidate.assignments if a.phase == planned.phase and a.segment == 1)
    incumbent = digest_id("ASG", ("earlier",))
    result = CommitmentResult(a.phase.id, a.phase.job.id, incumbent, 0, "KEPT", "", "", "", a.id)
    for outcome in ("KEPT", "CREW_CHANGED", "MOVED", "DEFERRED"):
        body = asdict(replace(result, outcome=outcome))
        view = inputs(reg, hist, _candidate(candidate, commitment_results=(body,)), snapshot, qa, AT)
        protected = ids if outcome in {"KEPT", "CREW_CHANGED"} else set()
        assert view["eligible"] == protected
        assert view["kept"] == dict.fromkeys(protected, incumbent)
        assert view["scarce"] == {u.id for u in qa.units}

    # A matching incumbent phase without the new assignment link cannot qualify.
    broken = replace(result, new_assignment_id=incumbent)
    seats = tuple(replace(c, qualification_sha="0" * 64) for c in a.crew)
    assignments = tuple(
        replace(r, crew=seats) if r.phase == a.phase else r for r in candidate.assignments
    )
    changed = _candidate(candidate, commitment_results=(broken,), assignments=assignments)
    view = inputs(reg, hist, changed, snapshot, qa, AT)
    assert not view["eligible"] and not view["kept"]
    assert view["scarce"] == {u.id for u in qa.units} - ids


def test_parallel_buyoffs_require_both_verified_and_a_unique_winner(accepted):
    reg, hist, candidate, snapshot = accepted
    goal = reg.goal_of_record("QA", SHIFT)
    final = _unit(goal, "ROOT3", "FINAL_QA", 2)
    other = _unit(goal, "ROOT3", "OTHER_BUYOFF", 2)
    graph = snapshot.sections["graph"]
    release = _phase(snapshot, "ROOT3", "RELEASE")
    template = next(e for e in graph.edges if e.rule == "SOURCE_PNET")
    # Add a downstream job to observe the real parallel release gate.
    job = _phase(snapshot, "ROOT3")
    key = replace(job.key, job=replace(job.key.job, native_id="DEMO-1303-NEXT"))
    target = replace(job, key=key, id=key.id, job=key.job.id)
    link = replace(
        template,
        pred=release.id,
        succ=target.id,
        id=digest_id(
            "EDG", (release.id, target.id, template.type, template.lag_minutes, template.rule)
        ),
    )
    extra = _extra_edges(snapshot, link)
    extra = replace(extra, sections={**extra.sections, "phases": (*extra.sections["phases"], target)})

    def award(*events):
        h = replace(hist, events=events, intervals=())
        return inputs(reg, h, candidate, extra, goal, AT)["unlocks"]

    done = _event(hist, final.phase, 5)
    assert award(done) == {}
    assert award(done, _event(hist, other.phase, 5)) == {}
    assert award(done, _event(hist, other.phase, 6)) == {
        other.id: (release.id, snapshot.id, (target.job,)),
    }


def test_confirmed_material_gate_can_block_or_precede_the_last_completion(accepted):
    reg, hist, candidate, snapshot = accepted
    goal = reg.goal_of_record("PROD-A", SHIFT)
    a2 = _phase(snapshot, "A2")
    graph = snapshot.sections["graph"]
    template = next(e for e in graph.edges if e.rule == "PART_RELEASE")
    milestone = next(m for m in graph.release_milestones if m.id == template.pred)
    mid = digest_id("REL", ("PART", a2.line, milestone.record_id))
    link = replace(
        template,
        pred=mid,
        succ=a2.id,
        id=digest_id("EDG", (mid, a2.id, template.type, template.lag_minutes, template.rule)),
    )

    def award(hour, status):
        ready = AT.replace(hour=hour)
        material = replace(
            milestone,
            id=mid,
            line=a2.line,
            status=status,
            precision="TIMESTAMP",
            forecast_at=ready,
            ready_at=ready if status == "CONFIRMED" else None,
            reopened_at=None,
        )
        update = replace(
            graph, edges=(*graph.edges, link), release_milestones=(*graph.release_milestones, material)
        )
        snap = replace(snapshot, sections={**snapshot.sections, "graph": update})
        return inputs(reg, hist, candidate, snap, goal, AT)["unlocks"]

    assert not award(11, "CONDITIONAL")
    assert not award(13, "CONFIRMED")
    assert award(11, "CONFIRMED") == inputs(*accepted, goal, AT)["unlocks"]
