"""Deterministic whole-census scheduling. Every proposed change crosses the same gate."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from random import Random
from time import monotonic_ns

from focus.contracts.planning import CandidatePlan, ValidationReceipt
from focus.economics.evaluator import (
    JobDisposition,
    aircraft_completions,
    line_costs,
    objective_status,
    readiness_gaps,
    summarize,
)
from focus.economics.model_rates import ESTIMATE
from focus.economics.registry import EconomicsRegistry
from focus.economics.repository import build_economics
from focus.economics.types import Completion, CostSummary, LineCost, ObjectiveKey, WeightRecord
from focus.engine.max.optimizer import decode_trial, neighborhoods, planning, solver
from focus.engine.max.optimizer import repair as delay_repair
from focus.engine.max.optimizer.comparator import (
    better,
    continuity_breaks,
    evaluate_key,
    improved_level,
)
from focus.engine.max.optimizer.greedy import Decoder, DecodeResult
from focus.engine.max.optimizer.neighborhoods import Competition, Move, PriorityState
from focus.engine.max.optimizer.urgency import cost_of_delay, long_waits
from focus.engine.projections import build_candidate, decision_digest, inventory, project_candidate
from focus.validation.input import ValidationInput
from focus.validation.plan import GATE_CHECKS, REQUIRED_CHECKS, validate
from focus.valuation.criticality import aircraft_criticality, report

__all__ = [
    "Evaluation",
    "MaxOptimizer",
    "MaxRun",
    "StageMetric",
    "build_candidate",
    "decision_digest",
    "plan",
    "receipt",
    "run_plan",
    "solve",
    "worker_schedule",
]

ALGORITHM = "FOCUS-rich-MAX"
VERSION = "1.1"
PROOF = "HEURISTIC_NO_PROOF"
SPECULATION = 3
_MS = 1_000_000
_SEC = 1_000_000_000


class SchedulingError(ValueError):
    def __init__(self, code, *, rejections=()):
        super().__init__(code)
        self.code = code
        self.rejections = tuple(rejections)


@dataclass(slots=True)
class Evaluation:
    decode: DecodeResult
    purpose: str
    dispositions: Mapping[str, JobDisposition]
    completions: Mapping[int, Completion]
    costs: Mapping[int, LineCost]
    summary: CostSummary
    key: ObjectiveKey


@dataclass(frozen=True, slots=True)
class StageMetric:
    name: str
    ms: int
    candidates: int
    accepted: int
    note: str = ""


@dataclass(slots=True)
class MaxRun:
    baseline: Evaluation
    best: Evaluation
    weights: Mapping[int, WeightRecord]
    mode: str = "FULL_SOLVE"
    stages: list[StageMetric] = field(default_factory=list)
    stop_reason: str = ""
    moves: int = 0
    accepted_moves: list = field(default_factory=list)
    validated: int = 0
    validator_rejections: list = field(default_factory=list)
    retained: list[tuple[CandidatePlan, ValidationReceipt]] = field(default_factory=list)
    first_pass_ms: int = 0
    search_ms: int = 0
    final_ms: int = 0
    assembly_ms: int = 0
    algorithm_status: dict = field(default_factory=dict)


def _immutable(value):
    if isinstance(value, Mapping):
        return {k: _immutable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return tuple(_immutable(v) for v in value)
    return value


def _accepted(candidate, check, required, *, kind, snapshot_sha, policy_sha):
    return (
        check.valid
        and not check.violations
        and not check.required_skips
        and check.kind == kind
        and check.stage_id is None
        and check.snapshot_sha == snapshot_sha
        and check.policy_sha == policy_sha
        and check.candidate_id == candidate.id
        and check.plan_sha == candidate.sha
        and all(
            k in check.coverage
            and check.coverage[k].required
            and check.coverage[k].status in ("CHECKED", "VACUOUS")
            for k in required
        )
    )


def receipt(ctx, run, *, budget, seed, bound, share, solver_status, solver_reason, grading_policy=None):
    best, base = run.best, run.baseline
    objective = objective_status(best, ctx.snapshot, ctx.cutoff_minute)
    total = run.first_pass_ms + run.search_ms
    ratio = Decimal(run.search_ms) / max(1, total)
    over = run.first_pass_ms > budget * share * 1000
    warnings = []
    if over and run.mode == "FULL_SOLVE":
        warnings.append("FIRST_PASS_OVER_BUDGET")
    if objective["cost_steering"] == "none":
        warnings.append("NO_COST_STEERING")
    estimates = [
        {
            "line": line,
            "customer": e.customer_code,
            "operator": e.operator_name,
            "minor_model": e.minor_model,
            "daily_rate_cents": e.daily_rate_cents,
            "source": e.rate_source_reference,
        }
        for line, e in sorted(ctx.snapshot.sections["economics"].items())
        if ESTIMATE in e.reasons
    ]
    return _immutable(
        {
            "algorithm": ALGORITHM,
            "version": VERSION,
            "proof": PROOF,
            "global_optimality_proven": False,
            "mode": run.mode,
            "stop_reason": run.stop_reason,
            "repeatable": run.stop_reason in {"MOVE_LIMIT", "NO_IMPROVING_MOVE", "REPAIR"}
            and solver_status not in {"TIMEOUT", "CANCELLED", "UNKNOWN", "ERROR"},
            "seed": seed,
            "budget_seconds": int(budget) if budget == int(budget) else str(budget),
            "max_moves": bound,
            "first_pass_budget_share": str(share),
            "first_pass_ms": run.first_pass_ms,
            "search_ms": run.search_ms,
            "search_share": format(ratio, ".6f"),
            "warnings": warnings,
            "stages": run.stages,
            "moves": run.moves,
            "accepted_moves": run.accepted_moves,
            "validated": run.validated,
            "validator_rejections": run.validator_rejections,
            "path_validations": [
                {"candidate_id": p.id, "validation_id": r.id, "checks": r.check_counts}
                for p, r in run.retained
            ],
            "paths_used": sorted(best.decode.paths_used),
            "solver": {
                "status": solver_status,
                "reason": solver_reason,
                "proof_scope": "POOLED_RELAXATION_ORDER_ONLY",
            },
            "engine": {"requested": "python", "available": True, "used": "python", "reason": None},
            "baseline_comparison": {
                "baseline_key": base.key.fields,
                "final_key": best.key.fields,
                "improved_level": improved_level(best.key, base.key),
                "baseline_costs": base.summary,
                "final_costs": best.summary,
            },
            "weights": {str(k): v for k, v in sorted(run.weights.items())},
            "objective": objective,
            "model_rate_estimates": estimates,
            "readiness_gaps": readiness_gaps(ctx.snapshot),
            "criticality": report(
                aircraft_criticality(
                    best.costs, best.completions, ctx.cutoff_minute, grading_policy=grading_policy
                )
            ),
            "commitment_outcomes": dict(best.key.commitment_outcomes),
            "disposition_counts": dict(Counter(d.disposition for d in best.dispositions.values())),
            "deferred_by_reason": dict(
                Counter(s.partition(":")[0] for s in best.decode.deferred.values())
            ),
            "jobs": len(best.dispositions),
            "phases": len(ctx.phases),
        }
    )


def _budget(policy, purpose, override=None):
    if override is None:
        override = policy.map("optimizer.budget_seconds_by_purpose").get(
            purpose, policy.int("optimizer.budget_seconds")
        )
    try:
        seconds = Decimal(str(override))
    except ArithmeticError:
        raise SchedulingError("INVALID_BUDGET") from None
    if not seconds.is_finite() or not 0 < seconds < 2**31:
        raise SchedulingError("INVALID_BUDGET")
    return seconds


class MaxOptimizer:
    def __init__(
        self,
        ctx,
        *,
        budget_seconds=None,
        max_moves=None,
        seed=None,
        max_repairs=None,
        speculation=SPECULATION,
        solver_enabled=None,
        cancelled=None,
        defended=None,
        committed=None,
        defense=None,
        hints=None,
        repair=False,
        decision=None,
        deadline_ns=None,
        grading_policy=None,
        worker_run_id=None,
        clock=monotonic_ns,
    ):
        self.worker_run_id = worker_run_id
        self.repair = repair
        self.deadline_ns = deadline_ns
        self.decision = decision or (
            planning.PlanningDecision("repair", "REPAIR", "REQUESTED_REPAIR")
            if repair
            else planning.PlanningDecision("full", "FULL_SOLVE", "REQUESTED_FULL")
        )
        if self.decision.ran != ("REPAIR" if repair else "FULL_SOLVE"):
            raise SchedulingError("PLANNING_MODE_MISMATCH")
        if repair and hints is None:
            hints = {}
        self.ctx = ctx
        self.clock = clock
        self.budget = _budget(ctx.policy, ctx.purpose, budget_seconds)
        self.share = ctx.policy.decimal("optimizer.first_pass_budget_share")
        self.bound = neighborhoods.max_moves(ctx.policy) if max_moves is None else max_moves
        self.seed = neighborhoods.seed(ctx.policy) if seed is None else seed
        self.limit = delay_repair.max_repairs(ctx.policy) if max_repairs is None else max_repairs
        if (
            not 0 < self.share <= 1
            or type(speculation) is not int
            or speculation < 1
            or any(
                type(k) is not int or k < 0 or k >= 2**31 for k in (self.seed, self.bound, self.limit)
            )
        ):
            raise SchedulingError("INVALID_SEARCH_BOUND")
        self.speculation = speculation
        self.cancelled = cancelled or (lambda: False)
        self.solver_enabled = solver_enabled
        self.defense = defense
        if defense is not None:
            if defended is not None or committed is not None:
                raise SchedulingError("DUPLICATE_COMMITMENT_INPUTS")
            defended, committed = defense.defended, defense.other_results
        if hints and defended and not hints.keys().isdisjoint(defended):
            hints = {pid: hint for pid, hint in hints.items() if pid not in defended}
        self.defended, self.committed, self.hints = defended, committed, hints
        self.expected_commitments = {
            task.incumbent_assignment_id for task in (defended or {}).values()
        } | {row.incumbent_assignment_id for row in committed or ()}
        if len(self.expected_commitments) != len(defended or {}) + len(committed or ()):
            raise SchedulingError("COMMITMENT_RESULT_DUPLICATE")
        self.grading_policy = grading_policy
        self.registry = EconomicsRegistry(build_economics(ctx.snapshot, ctx.policy), ctx.policy)
        self.inp = ValidationInput.build(ctx.snapshot, ctx.policy, ctx.purpose)
        teams, lines = defaultdict(set), defaultdict(set)
        self.phase_job = {}
        for p in ctx.open_phases:
            self.phase_job[p.id] = p.job
            lines[p.line].add(p.job)
            for role in p.role_demands:
                if role.team:
                    teams[role.team].add(p.job)
        self.peers = Competition(teams)
        self.lines = {line: tuple(sorted(jobs)) for line, jobs in lines.items()}

    def decode(self, state, urgency=None):
        try:
            return Decoder(
                self.ctx,
                state.priority(self.ctx, urgency),
                defended=self.defended,
                committed=self.committed,
                hints=self.hints,
                _reuse=decode_trial._for_optimizer(self),
            ).run()
        except BaseException:
            decode_trial._failed(self)
            raise

    def evaluate(self, decode):
        ctx = self.ctx
        dispositions, releases = inventory(ctx, decode)
        completions = aircraft_completions(
            ctx.jobs.values(), ctx.dispositions, releases, ctx.snapshot.census.lines
        )
        costs = line_costs(self.registry, completions, ctx.cutoff_minute)
        summary = summarize(costs)
        key = evaluate_key(ctx.policy, decode, summary, decode.commitment_results, decode.ledger)
        if (
            self.defense is not None or self.expected_commitments
        ) and key.commitment_outcomes.keys() != self.expected_commitments:
            raise SchedulingError("COMMITMENT_RESULT_MISSING")
        return Evaluation(decode, ctx.purpose, dispositions, completions, costs, summary, key)

    def _planning_report(self, decode):
        count = len(self.hints or {})
        deferred = decode.hints_deferred if self.repair else 0
        if self.repair and decode.kept + decode.rehomed + deferred != count:
            raise SchedulingError("REPAIR_HINT_COUNT_MISMATCH")
        return {
            "mode": self.decision.ran,
            "requested": self.decision.requested,
            "ran": self.decision.ran,
            "reason": self.decision.reason,
            "hints": count,
            "kept": decode.kept,
            "rehomed": decode.rehomed,
            "deferred": deferred,
            "deferred_phases": len(decode.deferred),
        }

    def _candidate(self, evaluation, path):
        return project_candidate(
            self.ctx,
            evaluation,
            mode=self.decision.ran,
            receipt={
                "planning": self._planning_report(evaluation.decode),
                "algorithm": ALGORITHM,
                "version": VERSION,
                "path": path,
                "incumbent_id": self.defense.incumbent_id if self.defense else None,
                "worker_run_id": self.worker_run_id,
                "proof": PROOF,
                "global_optimality_proven": False,
                "objective": _immutable(
                    objective_status(evaluation, self.ctx.snapshot, self.ctx.cutoff_minute)
                ),
            },
        )

    def _gate(self, run, ev, path):
        plan = self._candidate(ev, path)
        check = validate(
            self.ctx.snapshot,
            self.ctx.policy,
            plan,
            purpose=self.ctx.purpose,
            kind="PATH",
            required=GATE_CHECKS,
            incumbent=self.defense.plan if self.defense else None,
            inp=self.inp,
        )
        run.validated += 1
        if not _accepted(
            plan,
            check,
            GATE_CHECKS,
            kind="PATH",
            snapshot_sha=self.ctx.snapshot.content_sha,
            policy_sha=self.ctx.policy.semantic_sha,
        ):
            run.validator_rejections.append(
                {
                    "path": path,
                    "candidate_id": plan.id,
                    "required_skips": check.required_skips,
                    "violations": len(check.violations),
                    "sample": check.violations[:6],
                }
            )
            return None
        return plan, check

    def _admit(self, run, ev, path, move=None):
        retained = self._gate(run, ev, path)
        if retained is None:
            return False
        level = None
        if run.retained:
            if not better(ev.key, run.best.key):
                return False
            level = improved_level(ev.key, run.best.key)
            if path == "solver_probe" and level == "signature":
                return False
        run.retained.append(retained)
        run.best = ev
        if move is not None:
            run.accepted_moves.append({"path": path, "move": move, "level": level, "number": run.moves})
        return True

    def _elapsed(self, start):
        return (self.clock() - start) // _MS

    def _first_pass(self, started):
        """Gate both alternatives before comparison, including the two repair paths."""
        state = PriorityState()
        first, second = (
            ("repair", "repair_redispatch") if self.repair else ("neutral_seed", "economic_redispatch")
        )
        base = self.evaluate(self.decode(state))
        weights = self.registry.derive_priority_weights(base.completions)
        urgency = cost_of_delay(self.ctx, self.registry, base.decode, weights)
        run = MaxRun(base, base, weights, mode=self.decision.ran)
        accepted = self._admit(run, base, first)
        run.stages.append(
            StageMetric(first, self._elapsed(started), 1, int(accepted), self._note(base))
        )
        when = self.clock()
        redispatch = self.evaluate(self.decode(state, urgency))
        accepted = self._admit(run, redispatch, second)
        run.stages.append(
            StageMetric(second, self._elapsed(when), 1, int(accepted), self._note(redispatch))
        )
        if not run.retained:
            raise SchedulingError("NO_VALID_BASELINE", rejections=run.validator_rejections)
        return run, state, urgency if accepted else None

    def _note(self, evaluation):
        if not self.repair:
            return ""
        d = evaluation.decode
        return (
            f"{d.kept} of {len(self.hints)} kept at slot and crew, {d.rehomed} re-placed, "
            f"{len(d.placements)} placed, {len(d.deferred)} deferred"
        )

    def _run_repair(self):
        started = self.clock()
        run, _, _ = self._first_pass(started)
        run.first_pass_ms = self._elapsed(started)
        run.stop_reason = "CANCELLED" if self.cancelled() else "REPAIR"
        return self._finish(run, "DISABLED", "repair mode")

    @decode_trial._one_run
    def run(self):
        if self.repair:
            return self._run_repair()
        started = self.clock()
        deadline = started + int(self.budget * _SEC)
        if self.deadline_ns is not None:
            deadline = min(deadline, self.deadline_ns)
        run, state, best_urgency = self._first_pass(started)
        searching = self.clock()
        run.first_pass_ms = (searching - started) // _MS

        def stopped():
            if self.cancelled():
                run.stop_reason = "CANCELLED"
            elif self.clock() >= deadline:
                run.stop_reason = "DEADLINE"
            return bool(run.stop_reason)

        def propose(move, path):
            nonlocal state
            alternative = state.apply(move, self.peers)
            trial = self.evaluate(self.decode(alternative, best_urgency))
            if self._admit(run, trial, path, move):
                state = alternative
                return True
            return False

        attempts = 0
        for job in delay_repair.repairable_jobs(run.best.decode.deferred, self.phase_job)[: self.limit]:
            if stopped():
                break
            attempts += 1
            propose(Move("boost", (job,), "resource deferral"), "delay_repair")
        run.stages.append(
            StageMetric("delay_repair", self._elapsed(searching), attempts, len(run.accepted_moves))
        )
        when = self.clock()
        rng = Random(self.seed)
        initial = len(run.accepted_moves)
        refresh = True
        while run.moves < self.bound and not stopped():
            if refresh:
                dec = run.best.decode
                waits = deque(dict.fromkeys(self.phase_job[p] for p in long_waits(dec)))
                focus = delay_repair.repairable_jobs(dec.deferred, self.phase_job)
                focus.extend(sorted(job for job, n in continuity_breaks(dec.placements).items() if n))
                refresh = False
            # Draw ahead without committing randomness past the first accepted move.
            # Python evaluates lazily so stale candidates never reserve any duty.
            batch = []
            for _ in range(min(self.speculation, self.bound - run.moves)):
                move = neighborhoods.generate(rng, self.peers, self.lines, focus, waits)
                if move is None:
                    break
                if move.note == "long wait":
                    waits.rotate(-1)
                batch.append((move, rng.getstate()))
            if not batch:
                run.stop_reason = "NO_IMPROVING_MOVE"
                break
            for move, after in batch:
                if stopped():
                    break
                run.moves += 1
                if propose(move, move.kind):
                    rng.setstate(after)
                    refresh = True
                    break
        run.stages.append(
            StageMetric(
                "neighborhoods", self._elapsed(when), run.moves, len(run.accepted_moves) - initial
            )
        )
        if not run.stop_reason:
            run.stop_reason = "CANCELLED" if self.cancelled() else "MOVE_LIMIT"
        when = self.clock()
        status, reason, probes, ok = self._solver_stage(run, best_urgency, when, deadline)
        if status == "CANCELLED":
            run.stop_reason = "CANCELLED"
        run.stages.append(StageMetric("solver", self._elapsed(when), probes, ok, status))
        run.search_ms = self._elapsed(searching)
        return self._finish(run, status, reason)

    def _solver_stage(self, run, urgency, started, deadline):
        """Keep the pre-solver winner if any optional order fails or overruns.

        Retained plans and evaluations are immutable during decoding. Remember
        their positions instead of copying the whole fleet. Keep validation
        counts and rejection evidence even if a later probe rolls the stage back.
        """
        incumbent = run.best
        kept, moves = len(run.retained), len(run.accepted_moves)
        probes = 0

        def rollback(status, reason):
            run.best = incumbent
            del run.retained[kept:]
            del run.accepted_moves[moves:]
            return status, reason, probes, 0

        def bound():
            if self.cancelled():
                return rollback("CANCELLED", "cancelled")
            if self.clock() >= deadline:
                run.stop_reason = "DEADLINE"
                return rollback("TIMEOUT", "Probe bound reached")
            return None

        try:
            proposed = solver.propose(
                self.ctx,
                enabled=self.solver_enabled,
                remaining_seconds=max(0, deadline - started) / _SEC,
                cancelled=self.cancelled,
                seed=self.seed,
                decode=incumbent.decode,
                weights=run.weights,
            )
            if not proposed.orders:
                return proposed.status, proposed.reason, 0, 0
            if (
                proposed.status not in {"NOT_BETTER", "FEASIBLE"}
                or proposed.proof_scope != solver.PROOF_SCOPE
                or len(proposed.orders) > solver.max_probes(self.ctx.policy)
            ):
                return rollback("INVALID_CANDIDATE", "Invalid pooled order result")
            for order in proposed.orders:
                if stopped := bound():
                    return stopped
                probes += 1
                if not order or len(set(order)) != len(order) or not set(order) <= self.ctx.jobs.keys():
                    return rollback("INVALID_CANDIDATE", "Invalid job order")
                trial = self.evaluate(
                    self.decode(
                        PriorityState({job: i for i, job in enumerate(order, start=-len(order))}),
                        urgency,
                    )
                )
                rejected = len(run.validator_rejections)
                self._admit(run, trial, "solver_probe", {"kind": "solver", "probe": probes})
                if len(run.validator_rejections) > rejected:
                    return rollback("INVALID_CANDIDATE", "Proposed order failed the gate")
                # The last named decode and validator can themselves cross the
                # deadline. A pre-probe check alone would miss this overrun.
                if stopped := bound():
                    return stopped
        except TimeoutError:
            return rollback("TIMEOUT", "Solver probe timed out")
        except Exception as exc:  # noqa: BLE001 - isolate optional orders from the validated incumbent
            return rollback("ERROR", type(exc).__name__)
        accepted = len(run.retained) - kept
        if accepted:
            return "IMPROVED", "A validated order improved the fleet objective", probes, accepted
        return "NOT_BETTER", "The validated incumbent was retained", probes, 0

    def _finish(self, run, status, reason):
        run.algorithm_status = receipt(
            self.ctx,
            run,
            budget=self.budget,
            seed=self.seed,
            bound=0 if self.repair else self.bound,
            share=self.share,
            solver_status=status,
            solver_reason=reason,
            grading_policy=self.grading_policy,
        )
        run.algorithm_status["worker_run_id"] = self.worker_run_id
        info = self._planning_report(run.best.decode)
        run.algorithm_status["planning"] = info
        run.algorithm_status["baseline_comparison"]["planning"] = info
        return run


def solve(ctx, *, created_at=None, incumbent_id=None, **options):
    """Build and independently recheck a single purpose. No writes or publication."""
    optimizer = MaxOptimizer(ctx, **options)
    return _finalize(optimizer, optimizer.run(), created_at, incumbent_id)


def _finalize(optimizer, run, created_at, incumbent_id=None, *, _capture=None):
    ctx = optimizer.ctx
    defense = optimizer.defense
    if defense is not None:
        if incumbent_id is not None and incumbent_id != defense.incumbent_id:
            raise SchedulingError("INCUMBENT_ID_MISMATCH")
        incumbent_id = defense.incumbent_id
        from focus.engine.commitments import commitment_report

        run.algorithm_status["incumbent"] = commitment_report(
            ctx, defense, run.best.decode.commitment_results
        )
        if defense.head_moved:
            run.algorithm_status["warnings"] += ("HEAD_MOVED_SINCE_ADMISSION",)
    started = monotonic_ns()
    # _admit updates best and retained together. Solver rollback restores both.
    # Reuse only the exact winning projection, after its complete PATH gate.
    winner, proof = run.retained[-1]
    if (
        winner.snapshot_id != ctx.snapshot.id
        or winner.purpose != ctx.purpose
        or winner.mode != run.mode
        or winner.objective_key != run.best.key.fields
        or not _accepted(
            winner,
            proof,
            GATE_CHECKS,
            kind="PATH",
            snapshot_sha=ctx.snapshot.content_sha,
            policy_sha=ctx.policy.semantic_sha,
        )
    ):
        raise SchedulingError("VALIDATION_COVERAGE_MISMATCH")
    candidate = build_candidate(
        ctx, run, created_at or ctx.snapshot.cutoff, incumbent_id, _winner=winner
    )
    run.assembly_ms = (monotonic_ns() - started) // _MS
    started = monotonic_ns()
    sink = _capture.start(candidate, ctx.snapshot, ctx.purpose) if _capture is not None else None
    check = validate(
        ctx.snapshot,
        ctx.policy,
        candidate,
        purpose=ctx.purpose,
        kind="FINAL",
        required=REQUIRED_CHECKS,
        incumbent=(defense.plan or (defense if defense.head_id else None)) if defense else None,
        inp=optimizer.inp,
        **({"_capture": sink} if sink is not None else {}),
    )
    run.final_ms = (monotonic_ns() - started) // _MS
    if check.valid and not _accepted(
        candidate,
        check,
        REQUIRED_CHECKS,
        kind="FINAL",
        snapshot_sha=ctx.snapshot.content_sha,
        policy_sha=ctx.policy.semantic_sha,
    ):
        raise SchedulingError("VALIDATION_COVERAGE_MISMATCH")
    if sink is not None:
        sink.bind(check)
    return run, candidate, check


def _verified(optimizer, run, created_at, audit=None, *, probe=False, _capture=None):
    result = _finalize(optimizer, run, created_at, _capture=None if probe else _capture)
    _, candidate, check = result
    if audit is not None and (probe or not check.valid):
        # The worker must retain FINAL evidence even if this plan is discarded.
        audit(run, candidate, check)
    if not check.valid:
        raise SchedulingError(
            "FINAL_VALIDATION_FAILED",
            rejections=(
                {
                    "path": "FINAL",
                    "candidate_id": candidate.id,
                    "validation_id": check.id,
                    "required_skips": check.required_skips,
                    "violations": len(check.violations),
                    "sample": check.violations[:6],
                },
            ),
        )
    return result


def run_plan(
    ctx,
    services,
    *,
    purpose=None,
    requested_mode=None,
    budget=None,
    created_at=None,
    audit=None,
    _capture=None,
    **options,
):
    """Select a mode for one scope and one purpose. Never change the accepted head."""
    from focus.engine.commitments import defended_tasks, repair_hints

    if (purpose is not None and purpose != ctx.purpose) or ctx.purpose not in {
        "EXECUTABLE",
        "FORECAST",
        "SCENARIO",
    }:
        raise SchedulingError("INVALID_PURPOSE")
    if (ctx.purpose == "SCENARIO") != (ctx.snapshot.namespace == "SCENARIO"):
        raise SchedulingError("INVALID_PURPOSE")
    if services.settings.scope_key != ctx.snapshot.scope:
        raise SchedulingError("SCOPE_MISMATCH")
    if services.policies.planning.semantic_sha != ctx.policy.semantic_sha:
        raise SchedulingError("POLICY_MISMATCH")
    if {
        "defense",
        "defended",
        "committed",
        "hints",
        "repair",
        "decision",
        "incumbent_id",
        "deadline_ns",
    } & options.keys():
        raise SchedulingError("UNTRUSTED_PLANNING_INPUT")
    if budget is not None and "budget_seconds" in options:
        raise SchedulingError("DUPLICATE_BUDGET")
    budget = _budget(ctx.policy, ctx.purpose, options.pop("budget_seconds", budget))
    defense = defended_tasks(services, ctx)
    shift = planning.target_shift(ctx.snapshot.cutoff, ctx.policy)
    decision = planning.choose_mode(
        requested_mode, ctx.policy, defense.plan, shift.number, ctx.snapshot.cutoff
    )
    clock = options.get("clock", monotonic_ns)
    deadline = clock() + int(budget * _SEC)
    kwargs = dict(options, defense=defense, budget_seconds=budget, deadline_ns=deadline)
    automatic_comparison = (
        decision.requested == "auto"
        and decision.ran == "FULL_SOLVE"
        and defense.plan is not None
        and planning.drift_enabled(ctx.policy)
    )
    comparison = None
    rejected = None
    prior_ms = None
    if decision.ran == "REPAIR" or automatic_comparison:
        probe = (
            decision
            if not automatic_comparison
            else planning.PlanningDecision("auto", "REPAIR", "AUTO_REPAIR")
        )
        started = clock()
        hints = repair_hints(ctx, defense.plan, defense.defended)
        optimizer = MaxOptimizer(ctx, repair=True, hints=hints, decision=probe, **kwargs)
        attempted = None
        try:
            attempted = optimizer.run()
            attempted.algorithm_status["planning"]["target_shift"] = shift
            if attempted.stop_reason == "CANCELLED":
                raise SchedulingError("CANCELLED")
            if not automatic_comparison:
                return (
                    *_verified(optimizer, attempted, created_at, audit, _capture=_capture),
                    decision,
                )
            _verified(optimizer, attempted, created_at, audit, probe=True)
            comparison = (
                planning.DriftInput.capture(attempted.best),
                Fraction(attempted.first_pass_ms, 1000),
            )
        except ValueError as exc:
            if _capture is not None:
                _capture.close()
            # Fail closed on source or policy problems. Only a rejected alternative
            # permits another attempt on this same immutable input and head.
            code = exc.code if isinstance(exc, SchedulingError) else str(exc)
            if code not in {
                "INVALID_REPAIR_HINT",
                "REPAIR_HINTS_UNACCOUNTED",
                "NO_VALID_BASELINE",
                "FINAL_VALIDATION_FAILED",
                "VALIDATION_COVERAGE_MISMATCH",
                "REPAIR_HINT_COUNT_MISMATCH",
            }:
                raise
            rejected = {
                "code": code,
                "rejections": getattr(exc, "rejections", ()),
                "elapsed_ms": (clock() - started) // _MS,
            }
            if not automatic_comparison:
                decision = planning.PlanningDecision(decision.requested, "FULL_SOLVE", "REPAIR_INVALID")
        del optimizer, hints, attempted
        prior_ms = (clock() - started) // _MS
    optimizer = MaxOptimizer(ctx, decision=decision, **kwargs)
    run = optimizer.run()
    info = run.algorithm_status["planning"]
    info["target_shift"] = shift
    if prior_ms is not None:
        info["prior_attempt_ms"] = prior_ms
    if comparison is not None:
        repaired, seconds = comparison
        info["drift"] = planning.drift(repaired, run.best, seconds)
    if rejected is not None:
        info["repair_rejection"] = rejected
    if run.stop_reason == "CANCELLED":
        raise SchedulingError("CANCELLED")
    return (*_verified(optimizer, run, created_at, audit, _capture=_capture), decision)


def plan(ctx, services, *, purpose=None, requested_mode=None, budget=None, **options):
    """Return the validated winner and its decision without persisting any artifacts."""
    _, candidate, check, decision = run_plan(
        ctx, services, purpose=purpose, requested_mode=requested_mode, budget=budget, **options
    )
    return candidate, check, decision


def worker_schedule(services, run):
    from focus.engine.schedule_cli import execute_worker

    return execute_worker(services, run)
