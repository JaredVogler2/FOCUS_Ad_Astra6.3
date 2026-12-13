"""Same-cut ledger shortcuts must not change even rejected search moves."""

from focus.engine.ledger import DutyLedger
from focus.engine.max.optimizer import slots
from focus.engine.max.optimizer.orchestrator import MaxOptimizer
from tests.integration.test_optimizer_limits import _verified, admitted

__all__ = ["admitted"]


def test_shortcuts_preserve_search_and_acceptance_order(admitted, monkeypatch):
    _, snapshot = admitted
    trace = []
    admit = MaxOptimizer._admit

    def record(self, run, ev, path, move=None):
        accepted = admit(self, run, ev, path, move)
        if move is not None:
            trace.append((run.moves, move, accepted, ev.key.fields))
        return accepted

    def search():
        trace.clear()
        run, plan = _verified(snapshot, max_moves=20, speculation=3, budget_seconds=30)
        assert run.stop_reason == "MOVE_LIMIT" and run.moves == 20
        assert any(step[2] for step in trace)
        return tuple(trace), run.accepted_moves, plan.receipt["decision_digest"]

    monkeypatch.setattr(MaxOptimizer, "_admit", record)
    accelerated = search()
    monkeypatch.setattr(slots, "_REUSE_LIMIT", 0)
    monkeypatch.setattr(DutyLedger, "fits_without_transfer", lambda *args: False)
    assert accelerated == search()
