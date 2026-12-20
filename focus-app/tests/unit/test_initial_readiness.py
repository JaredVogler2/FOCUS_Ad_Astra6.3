"""Reuse only initial readiness. Prove that every decode still owns all dynamic state."""

from dataclasses import FrozenInstanceError, replace

import pytest

from focus.engine.max.optimizer import decode_trial, greedy
from focus.engine.max.optimizer.neighborhoods import PriorityState
from focus.engine.max.optimizer.orchestrator import MaxOptimizer
from focus.engine.model import EngineContext
from tests.integration.test_incumbent_defense import _people, _task
from tests.integration.test_repair_hints import DAY2, DAY3, _job, fleet
from tests.unit.test_decode_trial import _trace
from tests.unit.test_engine_context import _edge, _phase, _variant, snapshot

__all__ = ["fleet", "snapshot"]


def _fingerprint(result):
    return (
        tuple(result.satisfied.items()),
        tuple(result.milestones.items()),
        tuple(result.placements.items()),
        tuple(result.deferred.items()),
        tuple(result.commitment_results),
        result.ledger.bookings(),
        result.ledger.all_items(),
        result.paths_used,
        result.attempts,
    )


@pytest.mark.parametrize("purpose", ("EXECUTABLE", "FORECAST"))
def test_replays_every_ready_pop_and_gated_path_with_the_same_final_decision(
    snapshot, purpose, monkeypatch
):
    events = []
    pop, gate = greedy.heappop, MaxOptimizer._gate

    def ordered(heap):
        item = pop(heap)
        events.append(("pop", item))
        return item

    def checked(optimizer, run, ev, path):
        proof = gate(optimizer, run, ev, path)
        assert proof and proof[1].kind == "PATH" and proof[1].valid
        assert not proof[1].required_skips and not proof[1].violations
        events.append((path, _fingerprint(ev.decode), ev.key.fields, proof[1].coverage))
        return proof

    monkeypatch.setattr(greedy, "heappop", ordered)
    monkeypatch.setattr(MaxOptimizer, "_gate", checked)
    expected = _trace(snapshot, purpose)
    raw = events.copy()
    events.clear()
    with decode_trial.readiness_only() as trial:
        assert _trace(snapshot, purpose) == expected
        assert trial.builds == 1 and trial.reuses > 1 and not trial.over_budget
        assert not trial.caches and trial.peak_charge <= trial.limit
    assert events == raw


@pytest.mark.parametrize("purpose", ("EXECUTABLE", "FORECAST"))
def test_initial_release_state_and_counts_cannot_be_changed_by_results(snapshot, purpose, monkeypatch):
    ctx = EngineContext.from_snapshot(snapshot, purpose)
    optimizer = MaxOptimizer(ctx)
    ordinary = optimizer.decode(PriorityState())
    bound = []
    run = greedy.Decoder.run

    def inspect(decoder):
        result = run(decoder)
        bound.append(decoder)
        return result

    monkeypatch.setattr(greedy.Decoder, "run", inspect)
    with decode_trial.readiness_only() as trial:
        first = optimizer.decode(PriorityState())
        template = trial.caches[optimizer].frontier
        assert template.satisfied and template.remaining
        assert dict(template.satisfied) == first.satisfied
        assert bool(template.conditional) == (purpose == "FORECAST")
        assert bool(template.causes) == (purpose == "EXECUTABLE")
        assert template.roots == tuple(p for p, n in template.remaining if not n)
        with pytest.raises(FrozenInstanceError):
            template.causes = ()
        with pytest.raises(TypeError):
            template.remaining[0] = ("other", 0)
        first.satisfied.clear()
        first.milestones.clear()
        first.deferred.clear()
        bound[0].part_floor.clear()
        bound[0].conditional.clear()
        second = optimizer.decode(PriorityState())
        assert trial.builds == trial.reuses == 1 and first.ledger is not second.ledger
        assert _fingerprint(second) == _fingerprint(ordinary)
        assert bound[1].part_floor is not second.milestones
        assert not any(decoder._static for decoder in bound)
        for field in ("_qualified", "_coverage", "_applicable"):
            assert getattr(bound[0].search._cache, field) is not getattr(bound[1].search._cache, field)


def test_parallel_typed_edges_partner_tokens_and_unresolved_cycle(snapshot):
    ctx = EngineContext.from_snapshot(snapshot)
    a, b = _phase(ctx, 1301, "A1"), _phase(ctx, 1303, "PU3")
    graph = snapshot.sections["graph"]
    extra = (_edge(a, b, "SS", lag=-2), _edge(a, b, "CONCURRENT", mode="SAME_START"), _edge(b, a, "FS"))
    changed = _variant(snapshot, graph=replace(graph, edges=graph.edges + extra))
    optimizer = MaxOptimizer(EngineContext.from_snapshot(changed))
    reference = optimizer.decode(PriorityState())
    assert "CYCLE" in reference.deferred[a.id]
    with decode_trial.readiness_only() as trial:
        optimizer.decode(PriorityState())
        assert dict(trial.caches[optimizer].frontier.remaining)[b.id] >= 2
        assert _fingerprint(optimizer.decode(PriorityState())) == _fingerprint(reference)


def test_undated_material_preserves_existing_blocker_on_both_decodes(snapshot):
    ctx = EngineContext.from_snapshot(snapshot, "FORECAST")
    (part,) = ctx.releases
    ctx._release_floors[part] = (None, False, "PART_RELEASE_UNKNOWN")
    optimizer = MaxOptimizer(ctx)
    reference = optimizer.decode(PriorityState())
    with decode_trial.readiness_only() as trial:
        optimizer.decode(PriorityState())
        cache = trial.caches[optimizer].frontier
        assert dict(cache.causes) == {part: "PART_RELEASE_UNKNOWN"} and not cache.conditional
        assert cache.blocked_by and cache.blocked_by[0][1] == part
        assert _fingerprint(optimizer.decode(PriorityState())) == _fingerprint(reference)


def test_defended_work_and_conflicting_repair_hints_remain_pass_local(fleet):
    ctx = EngineContext.from_snapshot(fleet)
    a, b = _job(ctx, 1301), _job(ctx, 1302)
    crew = _people(ctx, 1, 2)
    defended = _task(a, ctx.shifts[DAY2], crew, 2)
    hints = {p.id: _task(p, ctx.shifts[DAY3], crew, 3) for p in (a, b)}
    optimizer = MaxOptimizer(ctx, hints=hints, defended={a.id: defended}, repair=True)
    states = (PriorityState(), PriorityState({b.job: -1}))
    control = [_fingerprint(optimizer.decode(s)) for s in states]
    with decode_trial.readiness_only() as trial:
        for i, state in enumerate(states):
            result = optimizer.decode(state)
            assert _fingerprint(result) == control[i]
            assert result.placements[a.id].start == defended.start and result.kept == 1
            assert result.commitment_results[0].outcome == "KEPT"
        assert trial.builds == trial.reuses == 1


def test_cancelled_or_failed_run_never_warms_a_retry(snapshot, monkeypatch):
    opt = MaxOptimizer(EngineContext.from_snapshot(snapshot), max_moves=1, cancelled=lambda: True)
    with decode_trial.readiness_only() as trial:
        assert opt.run().stop_reason == "CANCELLED" and not trial.caches
        assert trial.builds == trial.reuses == 1
        reference = opt.decode(PriorityState())
        assert trial.builds == 2
        with monkeypatch.context() as m:

            def fail(*args):
                raise InterruptedError

            m.setattr(greedy, "heappop", fail)
            with pytest.raises(InterruptedError):
                opt.decode(PriorityState())
            assert not trial.caches
        assert _fingerprint(opt.decode(PriorityState())) == _fingerprint(reference)
        assert trial.builds == 3


@pytest.mark.parametrize("key", ("decision", "policy", "snapshot", "hints", "eligibility"))
def test_replacing_an_authority_starts_cold(snapshot, key):
    ctx = EngineContext.from_snapshot(snapshot)
    opt = MaxOptimizer(ctx)
    with decode_trial.readiness_only() as trial:
        opt.decode(PriorityState())
        if key == "decision":
            opt.decision = replace(opt.decision)
        elif key == "policy":
            ctx.policy = replace(ctx.policy)
        elif key == "snapshot":
            ctx.snapshot = replace(ctx.snapshot)
        elif key == "hints":
            opt.hints = {}
        else:
            ctx.eligibility = EngineContext.from_snapshot(snapshot).eligibility
        opt.decode(PriorityState())
        assert trial.builds == 2 and trial.reuses == 0


def test_overflow_direct_calls_and_non_fixture_use_original_path(snapshot):
    for limit in (True, 0, -1, 129 << 20):
        with pytest.raises(ValueError):
            decode_trial.readiness_only(limit=limit)
    ctx = EngineContext.from_snapshot(snapshot)
    opt = MaxOptimizer(ctx)
    ordinary = opt.decode(PriorityState())
    with decode_trial.readiness_only(limit=1) as trial:
        for _ in range(2):
            assert _fingerprint(opt.decode(PriorityState())) == _fingerprint(ordinary)
        assert trial.over_budget == 2 and not trial.peak_charge and not trial.reuses
    with decode_trial.readiness_only() as trial:
        foreign = MaxOptimizer(EngineContext.from_snapshot(replace(snapshot, namespace="LIVE")))
        foreign.decode(PriorityState())
        greedy.Decoder(ctx, PriorityState().priority(ctx, None), exhaustive=True).run()
        assert not trial.caches and trial.non_fixture == 1
