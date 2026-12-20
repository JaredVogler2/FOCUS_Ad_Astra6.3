"""Optional pooled CP-SAT job orders. Nothing here books a crew or publishes a placement."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from itertools import chain
from threading import Event, Thread
from time import monotonic
from typing import TYPE_CHECKING

from focus.engine.max.optimizer.neighborhoods import seed as default_seed

if TYPE_CHECKING:
    from focus.economics.types import WeightRecord
    from focus.engine.model import EngineContext

PROOF_SCOPE = "POOLED_RELAXATION_ORDER_ONLY"

# P15-01: retain the full reason in the receipt and map only the SQL projection.
_STORED = {
    "DISABLED": "DISABLED",
    "UNAVAILABLE": "UNAVAILABLE",
    "TIMEOUT": "TIMEOUT",
    "UNKNOWN": "TIMEOUT",
    "CANCELLED": "TIMEOUT",
    "INFEASIBLE": "INVALID",
    "MODEL_INVALID": "INVALID",
    "INVALID_CANDIDATE": "INVALID",
    "ERROR": "INVALID",
    "NOT_BETTER": "NO_IMPROVEMENT",
    "IMPROVED": "IMPROVED",
}


def policy_enabled(policy) -> bool:
    """The configured proposer setting, independent of a local invocation override."""
    return policy.bool("solver.enabled")


def max_probes(policy) -> int:
    return policy.int("solver.max_probes")


def stored_status(status: str) -> str:
    return _STORED[status]


@dataclass(frozen=True, slots=True)
class SolverResult:
    status: str
    reason: str
    orders: tuple[tuple[str, ...], ...] = ()
    proof_scope: str = PROOF_SCOPE


def _backend():
    from ortools.sat.python import cp_model

    return cp_model


class _Cancelled(Exception):
    pass


def _precedence(model, edge, predecessor, successor):
    start, end = predecessor
    target, finish = successor
    if edge.type in {"FS", "SS", "FF", "SF"}:
        floor = start if edge.type[0] == "S" else end
        model.add((target if edge.type[1] == "S" else finish) >= floor + edge.lag_minutes)
    elif edge.concurrency_mode == "SAME_START":
        model.add(target == start)
    elif edge.concurrency_mode == "NO_OVERLAP":
        model.add(target >= end)
    elif edge.concurrency_mode == "REQUIRED_OVERLAP":
        model.add(target >= start)
        model.add(target < end)
    else:
        raise ValueError("CONCURRENCY_UNMET")


def _objective(model, completions, weights, horizon):
    """Use bounded relative integer priorities only for ordering. Exact costing lives outside."""
    marginals = {
        line: w.marginal_cents
        for line in completions
        if (w := weights.get(line)) and w.status == "WEIGHTED" and w.marginal_cents
    }
    largest = max(marginals.values(), default=0)
    scale = min(1_000_000, (1 << 60) // max(1, horizon * len(completions)))
    terms = []
    for line, ends in sorted(completions.items()):
        last = model.new_int_var(0, horizon, "")
        model.add_max_equality(last, ends)
        if largest:
            if line not in marginals:
                continue
            coefficient = max(1, int(Fraction(scale * marginals[line], largest)))
        else:
            coefficient = 1
        terms.append(last * coefficient)
    model.minimize(sum(terms))


def _relax(model, ctx, decode, weights, check):
    """Only the incumbent's placed subgraph is proposed for reordering."""
    cutoff = ctx.cutoff_minute
    upper = {pid: p.end for pid, p in decode.placements.items()}
    upper.update({pid: t for pid, t in decode.milestones.items() if pid in ctx.phases})
    horizon = max(upper.values(), default=cutoff) - cutoff
    by_team = defaultdict(list)
    completions = defaultdict(list)
    jobs = defaultdict(list)
    times = {}
    for pid in sorted(upper):
        check()
        phase = ctx.phases[pid]
        start = model.new_int_var(max(0, ctx.job_floor(phase.job)[0] - cutoff), horizon, "")
        latest = ctx.job_latest(phase.job)
        end = model.new_int_var(0, horizon if latest is None else min(horizon, latest - cutoff), "")
        interval = model.new_interval_var(start, phase.elapsed_minutes, end, "")
        times[pid] = start, end
        completions[phase.line].append(end)
        jobs[phase.job].append((start, end))
        demands = Counter()
        for role in phase.role_demands:
            if role.count:
                demands[role.team] += role.count
        for team, n in demands.items():
            by_team[team].append((interval, n))

    caps = Counter()
    for pool in ctx.pools.values():
        caps[pool.team] = max(caps[pool.team], ctx.pool_caps[pool.id])
    for team, rows in by_team.items():
        check()
        intervals, demands = zip(*rows, strict=True)
        model.add_cumulative(intervals, demands, caps[team])

    for pid, successor in times.items():
        check()
        # The context stores hard concurrency partners in both directions,
        # separately from the four directed precedence types.
        partners = (e for e in ctx.partners[pid] if e.succ == pid)
        for edge in chain(ctx.preds[pid], partners):
            if not edge.hard:
                continue
            predecessor = times.get(edge.pred)
            if predecessor is None:
                anchor = decode.satisfied.get(edge.pred)
                if anchor is None:
                    anchor = decode.milestones.get(edge.pred)
                if anchor is None and edge.pred in ctx.releases:
                    anchor = ctx.release_floor(edge.pred)[0]
                if anchor is None:
                    raise ValueError("MISSING_PREDECESSOR")
                predecessor = anchor - cutoff, anchor - cutoff
            _precedence(model, edge, predecessor, successor)
    _objective(model, completions, weights, horizon)
    return jobs


def _solve(solver, model, cancelled):
    if cancelled is None:
        return solver.solve(model)
    finished = Event()

    def watch():
        while not finished.wait(0.05):
            if cancelled():
                solver.stop_search()
                return

    monitor = Thread(target=watch, daemon=True)
    monitor.start()
    try:
        return solver.solve(model)
    finally:
        finished.set()
        monitor.join()


def propose(
    ctx: EngineContext,
    *,
    enabled: bool | None = None,
    remaining_seconds: float | None = None,
    cancelled: Callable[[], bool] | None = None,
    seed: int | None = None,
    decode=None,
    weights: Mapping[int, WeightRecord] | None = None,
) -> SolverResult:
    """Bound the entire optional stage, including imports. Every failure retains the incumbent."""
    started = monotonic()
    try:
        if enabled is None:
            enabled = policy_enabled(ctx.policy)
        if not enabled:
            return SolverResult("DISABLED", "solver.enabled is false")
        budget = ctx.policy.int("solver.budget_seconds")
        probes = max_probes(ctx.policy)
        memory = ctx.policy.int("solver.max_memory_mb")
        workers = ctx.policy.int("solver.num_workers")
        if probes < 0 or memory <= 0 or workers != 1:
            return SolverResult("MODEL_INVALID", "invalid solver bounds")
        deadline = started + (budget if remaining_seconds is None else min(remaining_seconds, budget))

        def check():
            if cancelled and cancelled():
                raise _Cancelled
            if monotonic() >= deadline:
                raise TimeoutError

        check()
        if not probes:
            return SolverResult("NOT_BETTER", "probe limit is zero")
        try:
            cp = _backend()
        except TimeoutError:
            raise
        except (ImportError, OSError):
            return SolverResult("UNAVAILABLE", "OR-Tools CP-SAT unavailable")
        check()
        model = cp.CpModel()
        jobs = _relax(model, ctx, decode, weights or {}, check)
        if len(jobs) < 2:
            return SolverResult("NOT_BETTER", "fewer than two placed jobs")
        solver = cp.CpSolver()
        solver.parameters.num_search_workers = workers
        solver.parameters.max_memory_in_mb = memory
        solver.parameters.random_seed = (
            default_seed(ctx.policy) if seed is None else seed
        ) & 0x7FFFFFFF
        check()
        solver.parameters.max_time_in_seconds = max(0, deadline - monotonic())
        result = _solve(solver, model, cancelled)
        check()
        if result not in (cp.FEASIBLE, cp.OPTIMAL):
            status = {
                cp.UNKNOWN: "UNKNOWN",
                cp.INFEASIBLE: "INFEASIBLE",
                cp.MODEL_INVALID: "MODEL_INVALID",
            }
            return SolverResult(status.get(result, "ERROR"), "no usable pooled solution")

        # No solver times or pooled allocations escape to the candidate. The named
        # decoder, independent validation and exact comparator must admit each order.
        starts = {job: min(solver.value(s) for s, _ in times) for job, times in jobs.items()}
        ends = {job: max(solver.value(e) for _, e in times) for job, times in jobs.items()}
        orders = tuple(
            dict.fromkeys(
                tuple(sorted(values, key=lambda j: (values[j], j))) for values in (starts, ends)
            )
        )[:probes]
        check()
        return SolverResult("NOT_BETTER", "pooled orders require named evaluation", orders)
    except _Cancelled:
        return SolverResult("CANCELLED", "cancelled")
    except TimeoutError:
        return SolverResult("TIMEOUT", "solver budget exhausted")
    except (ValueError, OverflowError):
        return SolverResult("MODEL_INVALID", "invalid pooled model")
    except Exception as exc:  # noqa: BLE001 - isolate optional backend errors from named planning
        return SolverResult("ERROR", type(exc).__name__)
