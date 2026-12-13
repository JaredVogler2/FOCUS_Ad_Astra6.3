"""R15.7–R15.11. Search changes dispatch order only."""

from fractions import Fraction
from random import Random
from types import SimpleNamespace

import pytest

from focus.config import load_settings
from focus.engine.max.optimizer import solver
from focus.engine.max.optimizer.continuity import continuity_breaks
from focus.engine.max.optimizer.neighborhoods import (
    Competition,
    Move,
    PriorityState,
    generate,
    max_moves,
    seed,
)
from focus.engine.max.optimizer.repair import max_repairs, repairable_jobs
from focus.policy import load_policy_set


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def test_dispatch_keys_retain_stable_ties():
    ctx = SimpleNamespace(
        phases={pid: SimpleNamespace(job=pid[0]) for pid in ("A1", "A2", "B1", "C1")},
        tails={"A1": 80, "A2": 80, "B1": 80, "C1": 81},
        job_floor=lambda job: (30 if job == "B" else 40, ()),
    )
    neutral = PriorityState()
    assert sorted(ctx.phases, key=neutral.priority(ctx)) == ["C1", "B1", "A1", "A2"]
    urgency = {"A1": 4, "B1": 4}
    assert sorted(ctx.phases, key=neutral.priority(ctx, urgency)) == ["B1", "A1", "C1", "A2"]
    state = neutral.apply(Move("boost", ("A",)), Competition({"T": "ABC"}))
    assert sorted(ctx.phases, key=state.priority(ctx, urgency)) == ["A1", "A2", "B1", "C1"]
    assert not neutral.ranks


def test_moves_only_change_ranks_and_allow_competition_across_roles():
    peers = Competition({"production": "AB", "QA": "BC", "tools": "DE", None: "AC"})
    assert not peers.compete("A", "A")
    original = PriorityState({"A": -2, "B": -1, "C": -3, "D": -10})
    boost = original.apply(Move("boost", ("B",)), peers)
    assert dict(boost.ranks) == {"A": -2, "B": -4, "C": -3, "D": -10}
    swapped = boost.apply(Move("swap", ("B", "C")), peers)
    assert (swapped.rank("B"), swapped.rank("C")) == (-3, -4)
    assert swapped.apply(Move("swap", ("B", "C")), peers) == boost
    line = swapped.apply(Move("line", ("A", "E")), peers)
    assert line.rank("A") == line.rank("E") < min(swapped.ranks.values())
    with pytest.raises(ValueError, match="JOBS_DO_NOT_COMPETE"):
        line.apply(Move("swap", ("A", "C")), peers)
    with pytest.raises(TypeError):
        original.ranks["A"] = 9
    assert original.rank("A") == -2
    first = PriorityState().apply(Move("swap", ("B", "C")), peers)
    assert first.rank("B") < first.rank("C")


def test_draws_stable_under_reordered_teams_and_duplicated_memberships(policy):
    assert (max_moves(policy), max_repairs(policy)) == (400, 20)

    def draws(teams, lines):
        rng = Random(seed(policy))
        return [generate(rng, teams, lines, ["A"], ["C", "B"]) for _ in range(300)]

    peers = Competition({"T1": "ABC", "T2": "BD"})
    line_jobs = {1: "AD", 2: "BC"}
    moves = draws(peers, line_jobs)
    assert moves == draws({"T2": "DB", "T1": "CABA"}, {2: "CB", 1: "DA"})
    assert {move.kind for move in moves} == {"swap", "boost", "line"}
    waited = [move.jobs for move in moves if move.note == "long wait"]
    assert 120 < len(waited) < 180 and set(waited) == {("C",)}
    for move in moves:
        if move.kind == "swap":
            assert peers.compete(*move.jobs)
        if move.kind == "line":
            assert "".join(move.jobs) in line_jobs.values()
    assert generate(Random(0), {"T": "A", "Q": "B"}, line_jobs, [], []) is None


def test_repairs_select_only_primary_resource_blocks():
    repairable = {
        "A1": "NO_FEASIBLE_PLACEMENT",
        "B1": "CREW_NO_QUALIFIED_PERSON",
        "A2": "ACTIVATION_CAP: exhausted",
        "D1": "PERSON_OVERLAP",
        "C1": "TRAVEL_INFEASIBLE",
        "E1": "REGULAR_CAP",
        "F1": "NO_FEASIBLE_PLACEMENT: OT_CAP",
        "G1": "TOOL_UNAVAILABLE",
        "R1": "NO_FEASIBLE_PLACEMENT: WAIT_DUTY_INFEASIBLE",
        "S1": "NO_FEASIBLE_PLACEMENT: FINISH_FIT",
    }
    blocked = {
        "H1": "PREDECESSOR_UNPLACED: A1 (NO_FEASIBLE_PLACEMENT)",
        "I1": "PREDECESSOR_CYCLE_OR_UNRESOLVED: never became ready",
        "J1": "DURATION_UNAVAILABLE",
        "K1": "SAFETY_OVERRIDE: CREW_UNAVAILABLE",
        "L1": "CREW_DEMAND_UNAVAILABLE",
        "M1": "NO_FEASIBLE_PLACEMENT: PART_NO_ETA: P",
        "N1": "ROLE_DEMAND_MISSING",
        "O1": "UNKNOWN_HOLD_LOCATION",
        "P1": "NO_FEASIBLE_PLACEMENT: SAFETY_OVERRIDE (CREW_UNAVAILABLE)",
        "Q1": "NO_FEASIBLE_PLACEMENT: PREDECESSOR_UNPLACED: X (OT_CAP)",
    }
    reasons = blocked | repairable
    assert repairable_jobs(reasons, {p: p[0] for p in reasons}) == list("ABCDEFGRS")


def test_continuity_uses_only_consecutive_work_crews():
    phases = {
        pid: SimpleNamespace(phase_id=pid, job=pid[0], start=int(pid[1]), kind=kind, crew=tuple(crew))
        for pid, kind, crew in (
            ("A4", "WORK", "PR"),
            ("A2", "IP", "X"),
            ("B1", "WORK", "PR"),
            ("A1", "WORK", "PQ"),
            ("A3", "WORK", "QP"),
        )
    }
    assert continuity_breaks(phases) == {"A": 1, "B": 0}


def test_solver_off_and_exhaustion_prevent_optional_import(policy, monkeypatch):
    attempts = []

    def unavailable():
        attempts.append(True)
        raise ModuleNotFoundError

    monkeypatch.setattr(solver, "_backend", unavailable)
    ctx = SimpleNamespace(policy=policy)
    assert solver.propose(ctx).status == "DISABLED"
    assert solver.propose(ctx, enabled=True, cancelled=lambda: True).status == "CANCELLED"
    assert solver.propose(ctx, enabled=True, remaining_seconds=0).status == "TIMEOUT"
    assert not attempts
    result = solver.propose(ctx, enabled=True)
    assert result.status == "UNAVAILABLE" and not result.orders and attempts == [True]


def test_receipt_solver_statuses_map_to_six_sql_values():
    mapping = {
        "DISABLED": ["DISABLED"],
        "UNAVAILABLE": ["UNAVAILABLE"],
        "IMPROVED": ["IMPROVED"],
        "TIMEOUT": ["UNKNOWN", "CANCELLED", "TIMEOUT"],
        "INVALID": ["INFEASIBLE", "MODEL_INVALID", "ERROR", "INVALID_CANDIDATE"],
        "NO_IMPROVEMENT": ["NOT_BETTER"],
    }
    for stored, details in mapping.items():
        assert {solver.stored_status(detail) for detail in details} == {stored}
    with pytest.raises(KeyError):
        solver.stored_status("OPTIMAL")


@pytest.mark.parametrize(
    ("kind", "lag", "mode", "at", "before"),
    [
        ("FS", -4, None, (16, 23), (15, 22)),
        ("SS", 2, None, (12, 19), (11, 18)),
        ("FF", 5, None, (18, 25), (17, 24)),
        ("SF", -2, None, (1, 8), (0, 7)),
        ("NONCONCURRENT", 0, "NO_OVERLAP", (20, 27), (19, 26)),
        ("CONCURRENT", 0, "SAME_START", (10, 17), (11, 18)),
        ("CONCURRENT", 0, "REQUIRED_OVERLAP", (19, 26), (20, 27)),
    ],
)
def test_pooled_relaxation_keeps_signed_lags_and_overlap_semantics(kind, lag, mode, at, before):
    edge = SimpleNamespace(type=kind, lag_minutes=lag, concurrency_mode=mode)
    tests = []
    model = SimpleNamespace(add=tests.append)
    solver._precedence(model, edge, (10, 20), at)
    assert tests and all(tests)
    tests.clear()
    solver._precedence(model, edge, (10, 20), before)
    assert tests and not all(tests)


def test_pooled_orders_preserve_edges_capacity_and_omit_person_assignments(policy, monkeypatch):
    """A recording backend checks the model boundary. No claim of solving CP-SAT here."""
    fixed = iter((0, 30, 5, 15, 30, 30, 30, 15))
    intervals = []
    constraints = []
    objective = []

    def variable(lower, upper, name):
        value = next(fixed)
        assert lower <= value <= upper
        return value

    def interval(start, duration, end, name):
        assert duration == end - start
        return start, end

    model = SimpleNamespace(
        new_int_var=variable,
        new_interval_var=interval,
        add=constraints.append,
        add_max_equality=lambda v, x: constraints.append(v == max(x)),
        add_cumulative=lambda rows, counts, cap: intervals.append((rows, counts, cap)),
        minimize=objective.append,
    )
    backend = SimpleNamespace(parameters=SimpleNamespace(), solve=lambda _: 1, value=lambda x: x)
    cp = SimpleNamespace(CpModel=lambda: model, CpSolver=lambda: backend, FEASIBLE=1, OPTIMAL=2)
    monkeypatch.setattr(solver, "_backend", lambda: cp)

    def role(n):
        return SimpleNamespace(team="T", count=n)

    phases = {
        "AA": SimpleNamespace(job="A", line=1, elapsed_minutes=30, role_demands=(role(1), role(1))),
        "B": SimpleNamespace(job="B", line=2, elapsed_minutes=10, role_demands=(role(1),)),
        "R": SimpleNamespace(job="A", line=1, elapsed_minutes=0, role_demands=()),
    }

    def edge(pred, lag=0):
        return SimpleNamespace(hard=True, pred=pred, type="FS", lag_minutes=lag)

    concurrent = SimpleNamespace(
        hard=True, pred="AA", succ="B", type="CONCURRENT", concurrency_mode="REQUIRED_OVERLAP"
    )
    ctx = SimpleNamespace(
        policy=policy,
        phases=phases,
        cutoff_minute=60,
        pools={"S1": SimpleNamespace(id="S1", team="T"), "S2": SimpleNamespace(id="S2", team="T")},
        pool_caps={"S1": 3, "S2": 2},
        partners={"AA": (concurrent,), "B": (concurrent,), "R": ()},
        job_floor=lambda job: (65 if job == "B" else 60, ()),
        job_latest=lambda job: 120,
        preds={"AA": (edge("COMPLETE", 1),), "B": (edge("PART"), edge("AA", -25)), "R": (edge("AA"),)},
    )
    decode = SimpleNamespace(
        placements={"AA": SimpleNamespace(end=110), "B": SimpleNamespace(end=80)},
        milestones={"PART": 65, "R": 110},
        satisfied={"COMPLETE": 59},
    )
    weights = {
        line: SimpleNamespace(status="WEIGHTED", marginal_cents=Fraction(n, 3))
        for line, n in ((1, 1), (2, 4))
    }
    result = solver.propose(
        ctx, enabled=True, remaining_seconds=5, decode=decode, weights=weights, seed=3
    )
    assert result.status == "NOT_BETTER"
    assert result.orders == (("A", "B"), ("B", "A"))
    assert result.proof_scope == "POOLED_RELAXATION_ORDER_ONLY"
    assert backend.parameters.num_search_workers == 1 and backend.parameters.random_seed == 3
    assert backend.parameters.max_memory_in_mb == 2048
    assert 0 < backend.parameters.max_time_in_seconds <= 5
    assert len(constraints) == 8 and all(constraints)
    assert intervals == [(((0, 30), (5, 15)), (2, 1), 3)]
    assert objective == [30 * 250000 + 15 * 1000000]


def test_optional_backend_failure_cannot_publish_a_probe_or_private_message(policy, monkeypatch):
    def broken_backend():
        raise RuntimeError("private backend detail")

    monkeypatch.setattr(solver, "_backend", broken_backend)
    result = solver.propose(SimpleNamespace(policy=policy), enabled=True)
    assert result.status == "ERROR" and result.reason == "RuntimeError"
    assert not result.orders


@pytest.mark.parametrize("status", ["INFEASIBLE", "MODEL_INVALID", "UNKNOWN"])
def test_solver_failures_produce_no_job_order(policy, monkeypatch, status):
    backend = SimpleNamespace(parameters=SimpleNamespace(), solve=lambda _: status)
    cp = SimpleNamespace(
        CpModel=object,
        CpSolver=lambda: backend,
        FEASIBLE="FEASIBLE",
        OPTIMAL="OPTIMAL",
        UNKNOWN="UNKNOWN",
        INFEASIBLE="INFEASIBLE",
        MODEL_INVALID="MODEL_INVALID",
    )
    monkeypatch.setattr(solver, "_backend", lambda: cp)
    monkeypatch.setattr(solver, "_relax", lambda *args: {"A": [], "B": []})
    result = solver.propose(SimpleNamespace(policy=policy), enabled=True)
    assert result.status == status and not result.orders


def test_cancellation_or_deadline_during_model_assembly_yields_no_probe(policy, monkeypatch):
    cp = SimpleNamespace(CpModel=object)
    monkeypatch.setattr(solver, "_backend", lambda: cp)
    ctx = SimpleNamespace(policy=policy)
    now = 0

    def slow_model(*args):
        nonlocal now
        now = 30
        args[-1]()
        return {}

    monkeypatch.setattr(solver, "monotonic", lambda: now)
    monkeypatch.setattr(solver, "_relax", slow_model)
    timeout = solver.propose(ctx, enabled=True)
    assert timeout.status == "TIMEOUT" and not timeout.orders
    now = 0
    cancelled = solver.propose(ctx, enabled=True, cancelled=lambda: now > 0)
    assert cancelled.status == "CANCELLED" and not cancelled.orders
