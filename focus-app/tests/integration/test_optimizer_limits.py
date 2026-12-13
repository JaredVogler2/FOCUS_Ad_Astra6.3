"""R15.11–12. Same-cut replay, speculative ordering and pre-shift budget boundaries."""

import subprocess
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.engine.max.optimizer import neighborhoods
from focus.engine.max.optimizer.orchestrator import MaxOptimizer, solve
from focus.engine.model import EngineContext
from focus.engine.projections import decision_digest
from focus.policy import load_policy_set

ROOT = Path(__file__).resolve().parents[2]
# This seed accepts a move before the end of a speculative batch on the demo.
SEARCH_SEED = 0


@pytest.fixture(scope="module")
def admitted(tmp_path_factory):
    root = tmp_path_factory.mktemp("optimizer-bounds")
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(root)})
    store = FixtureStore(root / cfg.scenario_id)
    deps = Dependencies(
        cfg, load_policy_set(cfg), Sources(store, clock=FIXTURE_CLOCK), Snapshots(store)
    )
    request = AcquireRequest("fixture", cfg.scope_key, FIXTURE_CLOCK.now(), "repeat-limit")
    result = acquire_admit(request, deps)
    assert result.outcome == "PROMOTED"
    snapshot = rebuild_from_run(
        result.run_id,
        deps.repo,
        deps.policy,
        request.code_ref,
        settings=cfg,
        policy_set=deps.policy_set,
    )
    assert result.snapshot_id == snapshot.id
    return root, snapshot


def _schedule(root, snapshot, hash_seed):
    command = [
        sys.executable,
        "-m",
        "focus.cli",
        "schedule",
        "--source-run",
        snapshot.source_run_id,
        "--policy",
        snapshot.policy_id,
        "--purpose",
        "EXECUTABLE",
        "--budget-seconds",
        "30",
        "--max-moves",
        "20",
        "--planning",
        "full",
        "--solver",
        "off",
        "--seed",
        str(SEARCH_SEED),
    ]
    run = subprocess.run(
        command,
        cwd=ROOT,
        env={"FOCUS_ROLE": "app", "FOCUS_RUNTIME_DIR": str(root), "PYTHONHASHSEED": str(hash_seed)},
        capture_output=True,
        timeout=90,
        check=False,
    )
    assert run.returncode == 0, (run.stdout[:512], run.stderr[:256])
    result = strict_loads(run.stdout)
    assert result["status"] == "ok" and result["schema_version"] == 1
    assert result["snapshot_id"] == snapshot.id and result["source_run_id"] == snapshot.source_run_id
    assert result["stop_reason"] == "MOVE_LIMIT" and result["repeatable"]
    assert result["moves"] == result["max_moves"] == 20 and result["seed"] == SEARCH_SEED
    assert result["solver"]["status"] == "DISABLED"
    assert result["validation"]["valid"] and result["validation"]["required_skips"] == 0
    assert result["validation"]["candidate_id"] == result["candidate_id"]
    assert result["accepted_moves"] and not result["validator_rejections"]
    assert len(result["dispositions"]) == len(snapshot.census.jobs)
    return result


def test_runs_repeat_under_the_move_bound(admitted):
    """Launch separate interpreters. No inherited settings or cached result from a prior worker."""
    first, second = (_schedule(*admitted, hash_seed) for hash_seed in (1, 2136))
    assert first["worker_run_id"] != second["worker_run_id"]
    assert first["candidate_id"] != second["candidate_id"]
    assert first["validation"]["id"] != second["validation"]["id"]
    assert len(first["decision_digest"]) == 64
    for key in (
        "decision_digest",
        "accepted_moves",
        "baseline_comparison",
        "aircraft_outcomes",
        "dispositions",
    ):
        assert canonical_bytes(first[key]) == canonical_bytes(second[key]), key


def _verified(snapshot, **kwargs):
    ctx = EngineContext.build(snapshot, snapshot.policy)
    run, plan, check = solve(ctx, solver_enabled=False, seed=SEARCH_SEED, **kwargs)
    assert check.valid and not check.required_skips and not check.violations
    assert not run.validator_rejections
    assert run.stages[0].name == "neutral_seed" and run.stages[1].name == "economic_redispatch"
    assert run.stages[0].candidates == run.stages[1].candidates == 1
    assert len(run.best.dispositions) == len(ctx.jobs)
    assert run.stop_reason == plan.receipt["stop_reason"]
    assert plan.receipt["decision_digest"] == decision_digest(plan)
    return run, plan


def test_speculative_moves_accept_exactly_the_sequential_sequence(admitted, monkeypatch):
    """Compare *all* evaluated moves after accepting mid-batch, including rejected proposals."""
    _, snapshot = admitted
    original = MaxOptimizer._admit
    trace = []

    def record(self, run, ev, path, move=None):
        accepted = original(self, run, ev, path, move)
        if move is not None:
            trace.append((run.moves, move, accepted, ev.key.fields))
        return accepted

    monkeypatch.setattr(MaxOptimizer, "_admit", record)

    def search(size):
        trace.clear()
        run, plan = _verified(snapshot, max_moves=20, speculation=size, budget_seconds=30)
        assert run.stop_reason == "MOVE_LIMIT" and run.moves == 20
        assert any(0 < n < 20 and n % 3 and accepted for n, _, accepted, _ in trace)
        return tuple(trace), run.accepted_moves, decision_digest(plan)

    assert search(3) == search(1)


@dataclass
class _Clock:
    """Advance only at test-selected gate boundaries, independently of machine load."""

    now_ns: int = 0

    def __call__(self):
        return self.now_ns


def _timed_gates(monkeypatch, first_ms, search_ms=0):
    clock = _Clock()
    original = MaxOptimizer._gate

    def measured(self, run, ev, path):
        result = original(self, run, ev, path)
        if path == "economic_redispatch":
            clock.now_ns += first_ms * 1_000_000
        elif path != "neutral_seed":
            clock.now_ns += search_ms * 1_000_000
        return result

    monkeypatch.setattr(MaxOptimizer, "_gate", measured)
    return clock


def test_deadline_runs_are_labeled_not_repeatable(admitted, monkeypatch):
    clock = _timed_gates(monkeypatch, first_ms=11)
    run, plan = _verified(admitted[1], max_moves=20, budget_seconds="0.01", clock=clock)
    assert run.stop_reason == "DEADLINE" and plan.receipt["repeatable"] is False
    assert run.moves == 0 and run.validated == 2
    assert "FIRST_PASS_OVER_BUDGET" in plan.receipt["warnings"]


@pytest.mark.parametrize(("first_ms", "warning"), [(4, False), (5, False), (6, True)])
def test_a96_search_split_warns_only_above_the_policy_share(admitted, monkeypatch, first_ms, warning):
    clock = _timed_gates(monkeypatch, first_ms, search_ms=1)
    run, plan = _verified(admitted[1], max_moves=2, budget_seconds="0.01", clock=clock)
    receipt = plan.receipt
    assert run.stop_reason == "MOVE_LIMIT" and run.moves == 2
    assert receipt["first_pass_ms"] == first_ms and receipt["search_ms"] == 2
    assert receipt["search_share"] == format(Decimal(2) / (first_ms + 2), ".6f")
    assert Decimal(receipt["first_pass_budget_share"]) == Decimal("0.5")
    assert ("FIRST_PASS_OVER_BUDGET" in receipt["warnings"]) is warning


def test_deadline_ends_search_before_the_next_speculative_move(admitted, monkeypatch):
    clock = _timed_gates(monkeypatch, first_ms=4, search_ms=3)
    run, plan = _verified(admitted[1], max_moves=20, budget_seconds="0.01", clock=clock)
    assert run.stop_reason == "DEADLINE" and not plan.receipt["repeatable"]
    assert run.moves == 2 and run.validated == 4
    assert "FIRST_PASS_OVER_BUDGET" not in plan.receipt["warnings"]


def test_cancel_during_search_preserves_last_validated_candidate(admitted, monkeypatch):
    clock = _timed_gates(monkeypatch, first_ms=1, search_ms=1)
    run, plan = _verified(
        admitted[1],
        max_moves=20,
        budget_seconds=30,
        clock=clock,
        cancelled=lambda: clock.now_ns >= 3_000_000,
    )
    assert run.stop_reason == "CANCELLED" and not plan.receipt["repeatable"]
    assert run.moves == 2 and run.validated == 4
    assert decision_digest(plan) == decision_digest(run.retained[-1][0])


def test_no_proposals_stops_without_spending_move_bound(admitted, monkeypatch):
    monkeypatch.setattr(neighborhoods, "generate", lambda *args: None)
    run, plan = _verified(admitted[1], max_moves=20, budget_seconds=30)
    assert run.stop_reason == "NO_IMPROVING_MOVE" and plan.receipt["repeatable"]
    assert not run.moves and run.validated == 2
