"""Cross-pass reuse must leave the whole decision trace and fresh ledgers intact."""

from dataclasses import replace

import pytest

from focus.engine.max.optimizer import decode_trial
from focus.engine.max.optimizer.greedy import Decoder
from focus.engine.max.optimizer.neighborhoods import PriorityState
from focus.engine.max.optimizer.orchestrator import MaxOptimizer, solve
from focus.engine.model import EngineContext
from tests.integration.test_incumbent_defense import _people, _task
from tests.integration.test_repair_hints import DAY3, _job, fleet
from tests.unit.test_engine_context import _edge, _phase, _variant, snapshot

__all__ = ["fleet", "snapshot"]


def _trace(snapshot, purpose, **kwargs):
    ctx = EngineContext.from_snapshot(snapshot, purpose)
    run, plan, proof = solve(
        ctx, max_moves=3, max_repairs=1, solver_enabled=False, clock=lambda: 0, **kwargs
    )
    assert proof.valid and not proof.violations and not proof.required_skips
    assert run.validated >= 2 and not run.validator_rejections
    return (
        plan.id,
        plan.receipt["decision_digest"],
        proof.id,
        tuple((p.id, check.id) for p, check in run.retained),
        run.accepted_moves,
        run.best.summary,
        run.algorithm_status["planning"],
    )


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
def test_every_decode_and_final_proof_match(snapshot, purpose, monkeypatch):
    events = []
    original = MaxOptimizer._admit

    def record(self, run, ev, path, move=None):
        decision = original(self, run, ev, path, move)
        d = ev.decode
        events.append(
            (
                path,
                move,
                decision,
                ev.key.fields,
                tuple(d.placements.items()),
                tuple(d.deferred.items()),
                d.ledger.bookings(),
                d.ledger.all_items(),
                d.attempts,
            )
        )
        return decision

    monkeypatch.setattr(MaxOptimizer, "_admit", record)
    expected = _trace(snapshot, purpose)
    control = events.copy()
    events.clear()
    with decode_trial.enabled() as trial:
        assert _trace(snapshot, purpose) == expected
    assert events == control
    assert len(events) > 2
    assert trial.receipt() == {"builds": 1, "reuses": len(events) - 1, "non_fixture": 0}


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
def test_repair_rechecks_hints_and_conditional_material(fleet, purpose):
    ctx = EngineContext.from_snapshot(fleet, purpose)
    held = _job(ctx, 1304)
    hint = _task(held, ctx.shifts[DAY3], _people(ctx, 1, 2), 3)
    options = {"repair": True, "hints": {held.id: hint}}
    expected = _trace(fleet, purpose, **options)
    with decode_trial.enabled() as trial:
        assert _trace(fleet, purpose, **options) == expected
    assert trial.receipt() == {"builds": 1, "reuses": 1, "non_fixture": 0}
    assert expected[-1]["deferred" if purpose == "EXECUTABLE" else "rehomed"] == 1


def test_isolated_results_and_opt_in_scope(snapshot, monkeypatch):
    ctx = EngineContext.from_snapshot(snapshot, "FORECAST")
    optimizer = MaxOptimizer(ctx)
    state = PriorityState()
    ordinary = optimizer.decode(state)
    calls = []
    original = Decoder._seed

    def count(decoder, *args):
        calls.append(decoder.ctx.purpose)
        original(decoder, *args)

    monkeypatch.setattr(Decoder, "_seed", count)
    with decode_trial.enabled() as outer:
        first = optimizer.decode(state)
        assert first.milestones and first.satisfied
        first.milestones.clear()
        first.satisfied.clear()
        first.placements.clear()
        with decode_trial.enabled() as inner:
            optimizer.decode(state)
        assert inner.receipt()["builds"] == 1
        second = optimizer.decode(state)
        assert first.ledger is not second.ledger
        assert second.placements == ordinary.placements
        assert second.deferred == ordinary.deferred
        assert second.milestones == ordinary.milestones
        assert second.satisfied == ordinary.satisfied
        MaxOptimizer(ctx).decode(state)
        MaxOptimizer(EngineContext.from_snapshot(snapshot, "EXECUTABLE")).decode(state)
        assert outer.receipt() == {"builds": 3, "reuses": 1, "non_fixture": 0}
    optimizer.decode(state)
    assert calls == ["FORECAST", "FORECAST", "FORECAST", "EXECUTABLE", "FORECAST"]
    assert not outer.caches


def test_no_reuse_on_non_fixture(snapshot):
    optimizer = MaxOptimizer(EngineContext.from_snapshot(replace(snapshot, namespace="LIVE")))
    with decode_trial.enabled() as trial:
        for _ in range(2):
            optimizer.decode(PriorityState())
    assert trial.receipt() == {"builds": 0, "reuses": 0, "non_fixture": 2}


def test_parallel_types_concurrency_and_cycle_preserved(snapshot):
    ctx = EngineContext.from_snapshot(snapshot)
    a, b = _phase(ctx, 1301, "A1"), _phase(ctx, 1303, "PU3")
    graph = snapshot.sections["graph"]
    extra = (_edge(a, b, "SS"), _edge(a, b, "CONCURRENT", mode="SAME_START"), _edge(b, a, "FS"))
    variant = _variant(snapshot, graph=replace(graph, edges=graph.edges + extra))
    optimizer = MaxOptimizer(EngineContext.from_snapshot(variant))
    state = PriorityState()
    reference = optimizer.decode(state)
    assert reference.deferred[a.id].startswith("PREDECESSOR_CYCLE_OR_UNRESOLVED")
    with decode_trial.enabled():
        optimizer.decode(state)
        repeated = optimizer.decode(state)
    assert repeated.deferred == reference.deferred
    assert repeated.placements == reference.placements


def test_only_qualification_facts_cross_passes(snapshot, monkeypatch):
    ctx = EngineContext.from_snapshot(snapshot)
    optimizer = MaxOptimizer(ctx)
    bound = []
    bind = decode_trial._Static.bind

    def observe(cache, search):
        bind(cache, search)
        bound.append(search._cache)

    monkeypatch.setattr(decode_trial._Static, "bind", observe)
    with decode_trial.enabled() as trial:
        optimizer.decode(PriorityState())
        optimizer.decode(PriorityState())
        # Replacing the authority invalidates even an otherwise identical cut.
        ctx.eligibility = EngineContext.from_snapshot(snapshot).eligibility
        optimizer.decode(PriorityState())
    first, second, changed = bound
    assert trial.receipt() == {"builds": 2, "reuses": 1, "non_fixture": 0}
    for name in ("_qualified", "_coverage", "_applicable"):
        assert getattr(first, name) is getattr(second, name)
        assert getattr(first, name) is not getattr(changed, name)
    for name in ("ledger", "_geometry", "_ranges", "_fits", "_empty", "_saturated"):
        assert getattr(first, name) is not getattr(second, name)
