"""Exercise the opt-in synthetic start sweep through the real Python scheduler."""

import json
from contextvars import Context
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.engine.max.optimizer import slots, sweep_trial
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.native import PROTOCOL
from focus.policy import load_policy_set
from tests.native.test_ledger import SEEDS, PythonLedger, compare_ledger, snapshot
from tests.native.test_sweep import kernel, synthetic_sweeps
from tests.unit.test_saturated_slots import _packed

__all__ = ["kernel", "snapshot"]


def _requests(*, n=1, seed=SEEDS[0], fragmented=False):
    for args in synthetic_sweeps(seed, cases=n, fragmented=fragmented):
        ctx, ledger, phase = args[:3]
        ctx.snapshot = SimpleNamespace(namespace="FIXTURE")
        if n == 1:
            ledger.pool_caps["pool"] = 24
            phase.role_demands[0].count = 1
        yield args


def _starts(args):
    return tuple(slots._possible(*args))


@pytest.mark.parametrize("seed", SEEDS)
def test_trace_matches_exhaustive_and_falls_back_only_as_recorded(snapshot, kernel, seed):
    with sweep_trial.enabled(kernel) as trial:
        compare_ledger(snapshot, seed, PythonLedger)
    receipt = trial.receipt()
    assert receipt["used"] == "native" and receipt["calls"]["rust"] > 0
    assert receipt["fallbacks"] == 0
    assert json.loads(json.dumps(receipt)) == receipt


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
def test_demo_twenty_moves_identical_canonical_candidate_and_final_validation(
    snapshot, kernel, purpose
):
    def run():
        # Hold diagnostic timings fixed since these are included in candidate receipts.
        ctx = EngineContext.from_snapshot(snapshot, purpose)
        return solve(ctx, max_moves=20, solver_enabled=False, clock=lambda: 0)

    control, plan, check = run()
    with sweep_trial.enabled(kernel) as trial:
        actual, candidate, validation = run()
    assert actual.moves == control.moves == 20
    assert actual.accepted_moves == control.accepted_moves
    assert canonical_bytes(candidate) == canonical_bytes(plan)
    assert check == validation and validation.valid
    assert not validation.violations and not validation.required_skips
    assert trial.calls["rust"] and trial.receipt()["fallbacks"] == 0
    assert candidate.receipt["engine"]["used"] == "python"


@pytest.mark.parametrize("seed", SEEDS)
def test_start_and_early_return_parity(kernel, seed):
    args = tuple(_requests(n=128, seed=seed, fragmented=True))
    reference = [_starts(case) for case in args]
    with sweep_trial.enabled(kernel) as trial:
        assert [_starts(case) for case in args] == reference
    assert trial.calls["rust"] > 100
    assert trial.receipt()["fallbacks"] == 0


def test_no_wheel_no_protocol_wrong_protocol_or_no_function_use_python():
    args = next(_requests())
    expected = _starts(args)
    assert expected
    for module, reason in (
        (None, "NATIVE_UNAVAILABLE"),
        (SimpleNamespace(), "NATIVE_PROTOCOL_MISMATCH"),
        (SimpleNamespace(PROTOCOL=PROTOCOL + 1), "NATIVE_PROTOCOL_MISMATCH"),
        (SimpleNamespace(PROTOCOL=float(PROTOCOL)), "NATIVE_PROTOCOL_MISMATCH"),
        (SimpleNamespace(PROTOCOL=PROTOCOL), "NATIVE_UNAVAILABLE"),
    ):
        with sweep_trial.enabled(module) as trial:
            assert _starts(args) == expected
        receipt = trial.receipt()
        assert receipt["used"] == "python" and not receipt["available"]
        assert receipt["reason"] == reason and receipt["calls"] == {"unavailable": 1}


def test_context_nesting_exception_cleanup_and_fixture_only_calls():
    args = next(_requests())
    ctx = args[0]
    expected = _starts(args)
    answers = []

    def unsupported(*call):
        answers.append(call)

    module = SimpleNamespace(PROTOCOL=PROTOCOL, candidate_starts=unsupported)
    assert sweep_trial.current.get() is None
    with sweep_trial.enabled(module) as trial:
        assert _starts(args) == expected
        with pytest.raises(RuntimeError), sweep_trial.enabled(None) as inner:
            assert _starts(args) == expected
            raise RuntimeError("end inner benchmark")
        assert inner.calls == {"unavailable": 1}
        assert Context().run(_starts, args) == expected
        for namespace in ("LIVE", "SCENARIO", None):
            ctx.snapshot.namespace = namespace
            assert _starts(args) == expected
        ctx.snapshot.namespace = "FIXTURE"
        assert _starts(args) == expected
    assert sweep_trial.current.get() is None
    assert _starts(args) == expected
    assert len(answers) == 2
    assert trial.calls == {"unsupported_input": 2, "non_fixture": 3}
    assert trial.receipt()["fallbacks"] == 5


def test_untrusted_ranges_cannot_emit_partial_answers_or_write_cached_misses():
    args = next(_requests())
    first = args[5]
    end = args[3].regular_windows[0][1]
    expected = _starts(args)
    assert expected
    malformed = (
        (1, []),
        (False, [(first, end)]),
        (True, [(first, first + 1), (end, end + 1)]),
        (True, [(first, end + 1)]),
        (True, [(first - 1, end)]),
        (True, [(first, end), (first, end)]),
        (True, [(first, first)]),
        (True, [(first, float(end))]),
        (True, ()),
        (True, [None]),
    )
    for answer in malformed:
        module = SimpleNamespace(
            PROTOCOL=PROTOCOL, candidate_starts=lambda *unused, value=answer: value
        )
        with sweep_trial.enabled(module) as trial:
            assert _starts(args) == expected
        assert trial.calls == {"invalid_result": 1}
        assert trial.receipt()["used"] == "python"

    def fail(*unused):
        raise OverflowError

    with sweep_trial.enabled(SimpleNamespace(PROTOCOL=PROTOCOL, candidate_starts=fail)) as trial:
        assert _starts(args) == expected
    assert trial.calls == {"kernel_error": 1}


def test_oversized_qualifications_and_multi_role_return_to_reference(kernel):
    args = next(_requests())
    args[7].intervals = lambda *unused: ((args[5], args[6] + 1),) * 257
    expected = _starts(args)
    assert expected
    with sweep_trial.enabled(kernel) as trial:
        assert _starts(args) == expected
        args[2].role_demands *= 2
        assert _starts(args) == tuple(slots._minutes(args[3], args[5], args[6]))
    assert trial.calls == {"unsupported_input": 1, "unsupported_role": 1}
    assert trial.receipt()["used"] == "python"


def test_regular_break_only_does_not_write_negative_entry(kernel):
    args = next(_requests())
    cache = args[7]
    cache._remember = dict.__setitem__
    start = args[3].regular_windows[0][1]
    cache.free = lambda *unused: ((start, start + 10),)
    with sweep_trial.enabled(kernel) as trial:
        assert not _starts(args)
        assert not cache._empty
        cache.free = lambda *unused: ()
        assert not _starts(args)
        assert len(cache._empty) == 1
        assert not _starts(args)
    assert trial.calls == {"rust": 2, "cached_empty": 1}


def test_saturation_still_precedes_trial_and_no_cache_has_same_result(kernel):
    policy = load_policy_set(load_settings({})).planning
    search, phase, _ = _packed(policy)
    shift = search.shifts(1)[0]
    ctx = search.ctx
    ctx.snapshot = SimpleNamespace(namespace="FIXTURE")
    args = ctx, search.ledger, phase, shift, "team", shift.start, shift.cutoff_instant
    expected = _starts(args)
    assert expected
    with sweep_trial.enabled(kernel) as trial:
        assert _starts(args) == expected
        assert _starts((*args, search._cache)) == expected
        phase.elapsed_minutes = 31
        assert not _starts((*args, search._cache))
    assert trial.calls == {"rust": 2, "crew_gate": 1}
