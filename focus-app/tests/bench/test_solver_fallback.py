"""A70. The optional pooled ordering cannot displace a validated plan on failure."""

from dataclasses import fields, replace
from random import Random

import pytest

from focus import pipeline_cli
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.engine.max.optimizer import solver
from focus.engine.max.optimizer.orchestrator import MaxOptimizer, solve
from focus.engine.model import EngineContext
from focus.engine.projections import decision_digest
from focus.runtime import build_services
from focus.validation.plan import REQUIRED_CHECKS
from tests.integration.test_optimizer_limits import admitted

__all__ = ("admitted",)


def _solve(snapshot, *, enabled, purpose="EXECUTABLE", budget=30, **options):
    ctx = EngineContext.from_snapshot(snapshot, purpose)
    run, plan, check = solve(
        ctx, budget_seconds=budget, max_moves=0, max_repairs=0, solver_enabled=enabled, **options
    )
    assert check.kind == "FINAL" and check.valid and check.candidate_id == plan.id
    assert not check.violations and not check.required_skips
    assert all(check.coverage[k].status in {"CHECKED", "VACUOUS"} for k in REQUIRED_CHECKS)
    assert len(plan.dispositions) == len(ctx.jobs) and len(plan.aircraft_outcomes) == len(
        ctx.snapshot.census.lines
    )
    assert all(a.crew for a in plan.assignments) and plan.assignments
    assert plan.receipt["solver"]["proof_scope"] == "POOLED_RELAXATION_ORDER_ONLY"
    assert not plan.global_optimality_proven and not plan.receipt["global_optimality_proven"]
    return run, plan


def _same_input(reference, fallback, status):
    first, baseline = reference
    actual, plan = fallback
    assert baseline.receipt["solver"]["status"] == "DISABLED"
    assert plan.receipt["solver"]["status"] == status
    assert actual.stages[-1].name == "solver" and actual.stages[-1].accepted == 0
    assert actual.accepted_moves == first.accepted_moves
    # Whole PATH candidates include their evidence and remain byte-identical.
    assert canonical_bytes(actual.retained) == canonical_bytes(first.retained)

    # FINAL hashes necessarily cover different solver status and elapsed-time
    # receipts. Compare every decision byte, including duties, costs, inventory,
    # commitments and named crews, without rewriting either final record.
    def decisions(item):
        return canonical_bytes(
            {
                f.name: getattr(item, f.name)
                for f in fields(item)
                if f.name not in {"receipt", "id", "sha"}
            }
        )

    assert decisions(plan) == decisions(baseline)
    assert decision_digest(plan) == decision_digest(baseline)


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
def test_timeout_returns_same_input_baseline(admitted, monkeypatch, purpose):
    _, snapshot = admitted
    # The mandatory first pass is non-interruptible. Charge exactly 1 ms
    # through its real second gate, independent of the test runner's load.
    clock = [0]
    original = MaxOptimizer._gate

    def gate(self, run, ev, path):
        result = original(self, run, ev, path)
        if path == "economic_redispatch":
            clock[0] += 1_000_000
        return result

    def forbidden():
        pytest.fail("CP-SAT was loaded after the schedule deadline")

    monkeypatch.setattr(MaxOptimizer, "_gate", gate)
    monkeypatch.setattr(solver, "_backend", forbidden)
    options = {"purpose": purpose, "budget": "0.001", "clock": lambda: clock[0]}
    baseline = _solve(snapshot, enabled=False, **options)
    expired = _solve(snapshot, enabled=True, **options)
    _same_input(baseline, expired, "TIMEOUT")
    assert expired[0].first_pass_ms == 1
    assert expired[0].validated == 2 and not expired[1].receipt["repeatable"]


def _orders(ctx, decode):
    """Two placed-job orders on this admitted cut. The first reduces travel."""
    jobs = sorted({ctx.phases[pid].job for pid in decode.placements})
    return tuple(tuple(Random(seed).sample(jobs, len(jobs))) for seed in (0, 1))


def _proposals(ctx, *, decode, **kwargs):
    return solver.SolverResult("NOT_BETTER", "pooled order test", _orders(ctx, decode))


def test_proposed_order_must_improve_a_substantive_level(admitted, monkeypatch):
    _, snapshot = admitted
    monkeypatch.setattr(solver, "propose", _proposals)
    run, plan = _solve(snapshot, enabled=True)
    assert run.validated == 4 and run.stages[-1].candidates == 2
    assert plan.receipt["solver"]["status"] == "IMPROVED"
    assert run.stages[-1].accepted == 1
    assert run.accepted_moves[-1]["path"] == "solver_probe"
    assert run.accepted_moves[-1]["level"] == "travel_plus_wait_minutes"
    assert run.retained[-1][1].valid
    assert decision_digest(plan) == decision_digest(run.retained[-1][0])


@pytest.mark.parametrize("status", ["INVALID_CANDIDATE", "ERROR", "CANCELLED", "TIMEOUT"])
def test_second_probe_failure_discards_first_improvement(admitted, monkeypatch, status):
    _, snapshot = admitted
    baseline = _solve(snapshot, enabled=False)
    clock = [0]
    cancelled = [False]
    attempts = []
    gate = MaxOptimizer._gate

    def changed(self, run, ev, path):
        proof = gate(self, run, ev, path)
        if path == "solver_probe":
            attempts.append(path)
            assert proof and proof[1].valid
            if len(attempts) == 2:
                assert run.accepted_moves[-1]["level"] == "travel_plus_wait_minutes"
                if status == "ERROR":
                    raise RuntimeError("private backend diagnostics")
                if status == "INVALID_CANDIDATE":
                    run.validator_rejections.append({"path": path, "candidate_id": proof[0].id})
                    return None
                if status == "CANCELLED":
                    cancelled[0] = True
                else:
                    clock[0] = 30_000_000_000
        return proof

    monkeypatch.setattr(solver, "propose", _proposals)
    monkeypatch.setattr(MaxOptimizer, "_gate", changed)
    result = _solve(snapshot, enabled=True, clock=lambda: clock[0], cancelled=lambda: cancelled[0])
    assert len(attempts) == 2 and result[0].validated == 4
    _same_input(baseline, result, status)
    assert b"private backend diagnostics" not in canonical_bytes(result[1])
    if status == "INVALID_CANDIDATE":
        assert result[1].receipt["validator_rejections"][-1]["path"] == "solver_probe"


def test_optional_backend_unavailable_never_changes_named_plan(admitted, monkeypatch):
    _, snapshot = admitted

    def unavailable():
        raise ModuleNotFoundError("optional package not installed")

    monkeypatch.setattr(solver, "_backend", unavailable)
    _same_input(_solve(snapshot, enabled=None), _solve(snapshot, enabled=True), "UNAVAILABLE")


@pytest.mark.parametrize(
    ("switch", "flag", "expected"),
    [("false", None, None), ("true", None, True), ("true", "off", False), ("false", "on", True)],
)
def test_cli_freezes_solver_selection_before_replay(tmp_path, switch, flag, expected):
    cfg = load_settings(
        {
            "FOCUS_RUNTIME_DIR": str(tmp_path),
            "FOCUS_ROLE": "source",
            "FOCUS_SOLVER_ENABLED": switch,
        }
    )
    services = build_services(cfg)
    args = pipeline_cli._parse(["--key", "solver-choice", *(["--solver", flag] if flag else [])])
    request = pipeline_cli._request(services, None, args)
    assert strict_loads(request.payload)["solver_enabled"] is expected
    flipped = replace(services, settings=replace(cfg, solver_enabled=not cfg.solver_enabled))
    assert pipeline_cli._request(flipped, request, args) == request
