"""The batch optimization cannot change a byte of a DISPATCH receipt."""

from datetime import timedelta
from time import perf_counter

from focus.codec import canonical_bytes
from focus.data.scale_fixture import build_scale_fixture
from focus.engine.max.optimizer.orchestrator import solve
from focus.validation.dispatch import validate_dispatch_batch
from focus.validation.input import ValidationInput
from focus.validation.plan import validate
from tests.integration.test_validation_dispatch import _source, scheduled, stored
from tests.unit.test_decoder import _admit

__all__ = ["scheduled", "stored"]


def _parity(snap, plan, current, ids, at):
    inp = ValidationInput.build(current, snap.policy, plan.purpose)
    options = {"current_snapshot": current, "at": at, "inp": inp}
    start = perf_counter()
    reference = [
        validate(snap, snap.policy, plan, kind="DISPATCH", assignment_id=k, **options) for k in ids
    ]
    reference_seconds = perf_counter() - start
    start = perf_counter()
    batch = list(validate_dispatch_batch(snap, snap.policy, plan, assignment_ids=ids, **options))
    batch_seconds = perf_counter() - start
    assert canonical_bytes(batch) == canonical_bytes(reference)
    return {
        "seconds": str(round(reference_seconds, 4)),
        "batch_seconds": str(round(batch_seconds, 4)),
        "actions": len(ids),
        "allowed": sum(proof.valid for proof in batch),
        "required_skips": sum(proof.required_skips for proof in batch),
    }


def test_batch_checks_same_receipts_across_shifts_and_team_sizes(tmp_path):
    ctx = _admit(tmp_path, build_scale_fixture(9))
    snap = ctx.snapshot
    _, plan, _ = solve(ctx, max_moves=0, solver_enabled=False)
    assert len(plan.assignments) >= 50
    step = len(plan.assignments) // 50
    actions = plan.assignments[::step][:50]
    assert len({r.shift_id for r in actions}) > 1
    at = snap.cutoff + timedelta(minutes=20)
    results = [_parity(snap, plan, snap, [a.id for a in actions[:size]], at) for size in (1, 7, 50)]
    assert results[-1]["required_skips"] == 0
    assert 0 < results[-1]["allowed"] < 50
    print("S19_DISPATCH_BATCH", canonical_bytes(results).decode())


def test_batch_proofs_never_cross_current_sources(scheduled, tmp_path):
    snap, plan = scheduled
    ids = [a.id for a in plan.assignments]
    at = plan.assignments[0].start
    for key, changes in [
        ("done", {"done": True, "drop_edge": True}),
        ("revoked", {"revoked": True, "adverse": True}),
    ]:
        current = _source(tmp_path / key, **changes)
        _parity(snap, plan, current, ids, at)
