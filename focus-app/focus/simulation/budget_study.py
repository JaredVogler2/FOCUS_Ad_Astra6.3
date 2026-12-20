"""Synthetic search budget measurements. No writes to shared policies or publication heads."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid5

from focus.clock import FIXTURE_CLOCK, FixedClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.scale_fixture import SEED, FixtureSources, build_scale_fixture
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.max.optimizer.planning import target_shift
from focus.engine.model import EngineContext
from focus.pipeline_schedule import _FORECAST_RESERVE
from focus.pipeline_source import next_cut_utc
from focus.pipeline_status import step_budgets
from focus.policy import load_policy_set
from focus.simulation.benchmark_receipts import fleet_counts, peak_rss_mb, provenance
from focus.simulation.budget_checkpoint import checkpoint
from focus.validation.plan import REQUIRED_CHECKS

PURPOSES = ("EXECUTABLE", "FORECAST")
FLAT_USD = 100_000  # synthetic positive control for the order of dispatch, per aircraft-day


@dataclass(frozen=True, slots=True)
class Fleet:
    name: str
    seed: int = SEED

    @property
    def aircraft(self) -> int:
        if self.name == "demo":
            return 6
        prefix, _, number = self.name.partition("_")
        minimum = {"scale": 5, "production": 1}.get(prefix)
        if minimum is None or not number.isdecimal() or int(number) < minimum:
            raise ValueError("INVALID_STUDY_FLEET")
        return int(number)

    @property
    def shape(self):
        return "production" if self.name.startswith("production_") else "template"


def _sources(fleet: Fleet) -> FixtureSources:
    if fleet.shape == "production":
        from focus.data.fullscale_fixture import build_production_fixture

        return build_production_fixture(fleet.aircraft, fleet.seed)
    if fleet.name != "demo":
        return build_scale_fixture(fleet.aircraft, fleet.seed)
    # The demo has a fixed mix. Different seeds affect search only.
    directory = load_settings({}).app_root / "fixtures/inputs/manufacturing_demo"
    docs = {p.stem: strict_loads(p.read_bytes()) for p in sorted(directory.glob("*.json"))}
    return FixtureSources(fleet.aircraft, fleet.seed, FIXTURE_CLOCK.now(), docs)


def _flat_control(fixture: FixtureSources):
    """Admit explicit per-aircraft terms. Keep every operator, model and due date intact."""
    docs = fixture.datasets
    terms = docs["econ_term"]["rows"]
    for row in docs["econ_aircraft_mapping"]["rows"]:
        line = row["LineNumber"]
        terms.append(
            dict(
                terms[0],
                SelectorType="AIRCRAFT_OVERRIDE",
                SelectorLength=4,
                LineNumber=line,
                CustomerCode=row["CustomerCode"],
                MinorModel=row["MinorModel"],
                TermId=str(uuid5(NAMESPACE_URL, f"focus:flat-control:{FLAT_USD}:{line}")),
                DailyRate=f"{FLAT_USD}.0000",
                Methodology="Uniform synthetic dispatch control",
                SourceReference="DEC-34 flat-rate control",
            )
        )


def _admit(root: Path, fleet: Fleet, fixture: FixtureSources, rates: str, *, timings=None):
    """Replay independently from the sealed source cut, once per worker and fleet."""
    cfg = load_settings({})
    policies = load_policy_set(cfg)
    store = FixtureStore(root / "journal")
    sources = Sources(store, clock=FixedClock(fixture.cutoff))
    snapshots = Snapshots(store)
    request = AcquireRequest(
        "fixture",
        cfg.scope_key,
        fixture.cutoff,
        f"study-{fleet.name}-{fleet.seed}-{rates}",
        scenario="manufacturing_demo" if fleet.name == "demo" else fleet.name,
    )
    fixture.write(root / "fixtures/inputs" / request.scenario)
    deps = Dependencies(replace(cfg, app_root=root), policies, sources, snapshots)
    started = perf_counter_ns()
    result = acquire_admit(request, deps)
    replay = perf_counter_ns()
    if result.outcome != "PROMOTED":
        raise ValueError("STUDY_ACQUISITION_FAILED", result.reject_code, result.reject_detail)
    # Match the application worker's scoped, verified snapshot load. Charge
    # the cost to each isolated solve, never the fixture generator or admission.
    snapshot = snapshots.replay_run(
        cfg.scope_key, result.run_id, sources, settings=cfg, policies=policies
    )
    if timings is not None:
        timings.update(
            acquire_admit_ms=(replay - started) // 1_000_000,
            snapshot_load_ms=(perf_counter_ns() - replay + 999_999) // 1_000_000,
        )
    if snapshot is None or result.snapshot_id != snapshot.id:
        raise ValueError("STUDY_REPLAY_MISMATCH")
    expected = (
        fleet.aircraft * fixture.spec.jobs_per_line
        if fleet.shape == "production"
        else 14 * fleet.aircraft
        if fleet.name != "demo"
        else len(fixture.datasets["master_task_list"]["rows"])
    )
    if len(snapshot.census.lines) != fleet.aircraft or len(snapshot.census.jobs) != expected:
        raise ValueError("STUDY_INCOMPLETE_FLEET")
    return snapshot


def study_cut(fleet: Fleet, rates: str, *, timings=None):
    if rates not in ("owner", "flat"):
        raise ValueError("INVALID_STUDY_RATES")
    fixture = _sources(fleet)
    if rates == "flat":
        _flat_control(fixture)
    with TemporaryDirectory() as root:
        snapshot = _admit(Path(root), fleet, fixture, rates, timings=timings)
    if rates == "flat" and any(
        e.selector != "AIRCRAFT_OVERRIDE" or e.daily_rate_text != f"{FLAT_USD}.0000"
        for e in snapshot.sections["economics"].values()
    ):
        raise ValueError("FLAT_RATE_NOT_APPLIED")
    return snapshot


def _window(snapshot):
    """Budget ceilings for a full solve whose forecast can start at shift start.

    The pre-shift cut and following cut use the same local calendar as the
    pipeline, including changes of civil offset. Forecast start is a planning
    assumption, not a measurement of publication or the end-to-end window.
    """
    policy = snapshot.policy
    shift = target_shift(snapshot.cutoff, policy)
    request = SimpleNamespace(shift_date=shift.date, shift_start=shift.start_utc)
    following = next_cut_utc(request, policy)
    available = following - _FORECAST_RESERVE - shift.start_utc
    return {
        "schedule_executable_ms": 1000 * step_budgets(policy)["schedule_executable"],
        "assumed_forecast_start_utc": shift.start_utc,
        "next_cut_utc": following,
        "forecast_reserve_seconds": _FORECAST_RESERVE // timedelta(seconds=1),
        "forecast_window_ms": max(0, available // timedelta(milliseconds=1)),
    }


def measure(snapshot, fleet: Fleet, purpose: str, budget, moves: int, repairs: int):
    """Every cell gets its own context, search, candidate and independent FINAL check."""
    started = perf_counter_ns()
    ctx = EngineContext.build(snapshot, snapshot.policy, purpose)
    built = perf_counter_ns()
    run, candidate, check = solve(
        ctx,
        budget_seconds=budget,
        max_moves=moves,
        seed=fleet.seed,
        max_repairs=repairs,
        solver_enabled=False,
    )
    elapsed = perf_counter_ns() - started
    if (
        check.kind != "FINAL"
        or not check.valid
        or check.required_skips
        or check.violations
        or check.candidate_id != candidate.id
        or check.plan_sha != candidate.sha
        or any(
            name not in check.coverage
            or not check.coverage[name].required
            or check.coverage[name].status not in ("CHECKED", "VACUOUS")
            for name in REQUIRED_CHECKS
        )
    ):
        raise ValueError("STUDY_INVALID_FINAL")
    best = run.best
    if (
        candidate.snapshot_id != snapshot.id
        or candidate.purpose != purpose
        or len(candidate.dispositions) != len(snapshot.census.jobs)
        or {row["job"] for row in candidate.dispositions} != snapshot.census.by_id.keys()
        or best.costs.keys() != set(snapshot.census.lines)
        or {row["line"] for row in candidate.aircraft_outcomes} != set(snapshot.census.lines)
        or len(candidate.aircraft_outcomes) != fleet.aircraft
    ):
        raise ValueError("STUDY_INCOMPLETE_INVENTORY")
    receipt = candidate.receipt
    if receipt["global_optimality_proven"] is not False or receipt["mode"] != "FULL_SOLVE":
        raise ValueError("STUDY_INVALID_SOLVE")
    objective = receipt["objective"]
    key = dict(best.key.fields)
    late = [cost.delay_minutes for cost in best.costs.values() if cost.delay_minutes is not None]
    # A displayed number of days is rounded. Minutes and cents remain exact.
    days = Decimal(sum(late)) / 1440
    return {
        "fleet": fleet.name,
        "shape": fleet.shape,
        "inventory_complete": True,
        "peak_rss_mb": peak_rss_mb(),
        "seed": fleet.seed,
        "aircraft": fleet.aircraft,
        "purpose": purpose,
        "snapshot_id": snapshot.id,
        "candidate_id": candidate.id,
        "validation_id": check.id,
        "jobs": len(candidate.dispositions),
        "assignments": len(candidate.assignments),
        "engine": dict(receipt["engine"]),
        **{
            k: receipt[k]
            for k in (
                "global_optimality_proven",
                "budget_seconds",
                "max_moves",
                "first_pass_budget_share",
                "first_pass_ms",
                "search_ms",
                "search_share",
                "moves",
                "stop_reason",
                "repeatable",
                "decision_digest",
                "warnings",
            )
        },
        "max_repairs": repairs,
        "repair_attempts": next(
            stage.candidates for stage in run.stages if stage.name == "delay_repair"
        ),
        "accepted_moves": len(run.accepted_moves),
        "stages": run.stages,
        "elapsed_ms": elapsed // 1_000_000,
        "context_ms": (built - started + 999_999) // 1_000_000,
        "assembly_ms": run.assembly_ms,
        "final_validation_ms": run.final_ms,
        "controllable_known_cents": best.summary.controllable_known_cents,
        "unavoidable_known_cents": best.summary.unavoidable_known_cents,
        "late_days": format(days, ".8f").rstrip("0").rstrip("."),
        "late_minutes": sum(late),
        "late_aircraft": sum(m > 0 for m in late),
        "cost_unknown_aircraft": len(best.summary.unknown_lines),
        "cost_unknown_lines": sorted(best.summary.unknown_lines),
        "cost_unknown_by_reason": dict(best.summary.unknown_by_reason),
        "completion_unknown_lines": sorted(objective["aircraft_without_finish"]),
        "rate_unknown_lines": sorted(objective["aircraft_without_rate"]),
        "conditional_lines": sorted(best.summary.conditional_lines),
        "cost_steering": objective["cost_steering"],
        "travel_wait_minutes": key["travel_plus_wait_minutes"],
        "ot_minutes": key["ot_minutes"],
        "deferred_phases": key["deferred_phases"],
        "valid": check.valid,
        "violations": len(check.violations),
        "required_skips": check.required_skips,
        "check_counts": dict(check.check_counts),
        # The frozen record contains read-only mappings. Ship its exact wire form to a parent process.
        "validation": strict_loads(canonical_bytes(check)),
        "validated_candidates": run.validated,
        "rejected_candidates": len(run.validator_rejections),
    }


def _trials(spec, paired=False):
    _, _, purposes, budgets, moves, repairs = spec
    if paired:
        # Keep the two purposes adjacent on long, interruptible studies.
        for b, m, r, p in product(budgets, moves, repairs, purposes):
            yield p, b, m, r
    else:
        yield from product(purposes, budgets, moves, repairs)


def _batch(spec, journal=None):
    fleet, rates, *_ = spec
    key = (fleet.name, fleet.seed)
    trials = tuple(_trials(spec, paired=journal is not None))
    if journal and all((*key, *trial) in journal.rows for trial in trials):
        return (journal.cuts[key], journal.loads[key], [journal.rows[(*key, *t)] for t in trials])
    start = perf_counter_ns()
    timings = {}
    snapshot = study_cut(fleet, rates, timings=timings)
    window = _window(snapshot)
    load_ms = (perf_counter_ns() - start) // 1_000_000
    economics = snapshot.sections["economics"]
    distribution = Counter((e.customer_code, e.minor_model) for e in economics.values())
    mix = [
        {"customer": code, "model": model, "count": count}
        for (code, model), count in sorted(distribution.items(), key=lambda item: str(item[0]))
    ]
    meta = {
        "fleet": fleet.name,
        "seed": fleet.seed,
        "aircraft": fleet.aircraft,
        "mix": mix,
        "window": window,
        "counts": fleet_counts(snapshot),
        "cutoff_utc": snapshot.cutoff,
        "source_run_id": snapshot.source_run_id,
        "grading_policy_id": snapshot.grading_policy.policy_id,
        "mix_sha": content_sha256(mix),
        "snapshot_id": snapshot.id,
        "snapshot_sha": snapshot.content_sha,
        "grading_sha": snapshot.grading_policy.semantic_sha,
        "policy_hash": snapshot.policy.semantic_sha,
        "policy_id": snapshot.policy_id,
        "rates": [
            {
                "line": line,
                "customer": e.customer_code,
                "operator": e.operator_name,
                "model": e.minor_model,
                "cs744_unload": e.cs744_unload,
                "daily_rate_cents": e.daily_rate_cents,
                "selector": e.selector,
                "status": e.status,
                "reasons": e.reasons,
                "due_minute": e.due_minute,
            }
            for line, e in sorted(economics.items())
        ],
    }
    if journal:
        journal.append("cut", meta=meta, load_ms=load_ms)
    runs = []
    for trial in trials:
        if journal and (*key, *trial) in journal.rows:
            runs.append(journal.rows[(*key, *trial)])
            continue
        row = measure(snapshot, fleet, *trial)
        step = window[
            "schedule_executable_ms" if row["purpose"] == "EXECUTABLE" else "forecast_window_ms"
        ]
        load = timings["snapshot_load_ms"] + row["context_ms"]
        row.update(
            **timings,
            load_ms=load,
            budget_ceiling_ms=max(0, step - load),
            step_ms=load + row["first_pass_ms"] + row["search_ms"],
        )
        if journal:
            journal.append("result", row=row)
            row = journal.rows[(*key, *trial)]
        runs.append(row)
    return meta, journal.loads[key] if journal else [load_ms], runs


def _fraction(value):
    if isinstance(value, dict):
        return Fraction(value["num"], value["den"])
    return Fraction(value)


def _saving(left, right):
    if (
        left["completion_unknown_lines"] != right["completion_unknown_lines"]
        or left["cost_unknown_lines"] != right["cost_unknown_lines"]
    ):
        return None
    before, after = (_fraction(row["controllable_known_cents"]) for row in (left, right))
    if min(before, after) < 0:
        raise ValueError("NEGATIVE_CONTROLLABLE_COST")
    if not before:
        return Fraction(0) if not after else None
    return (before - after) / before


def _bounds(rows):
    """Keep the numerator and denominator for every candidate policy pair."""
    counts = Counter()
    qualified = Counter()
    overrun = Counter()
    for row in rows:
        key = row["max_moves"], row["max_repairs"]
        counts[key] += 1
        duration = row["first_pass_ms"] + row["search_ms"]
        if duration > row.get("budget_ceiling_ms", duration):
            overrun[key] += 1
        if (
            row["stop_reason"] == "MOVE_LIMIT"
            and row["repeatable"]
            and duration <= 1000 * row["budget_seconds"]
        ):
            qualified[key] += 1
    return [
        {
            "max_moves": key[0],
            "max_repairs": key[1],
            "runs": counts[key],
            "on_time_move_limit": qualified[key],
            "window_overruns": overrun[key],
            "fits": not overrun[key] and 100 * qualified[key] >= 95 * counts[key],
        }
        for key in sorted(counts)
    ]


def _eligible_bounds(proposal):
    return {(b["max_moves"], b["max_repairs"]) for b in proposal["bounds"] if b["fits"]}


def _share_fits(row):
    # Re-evaluate the warning from the recorded share, including its exact
    # boundary. Earlier synthetic study vectors carry only the warning.
    warning = "FIRST_PASS_OVER_BUDGET" in row["warnings"]
    if "first_pass_budget_share" in row:
        share = _fraction(row["first_pass_budget_share"])
        over = row["first_pass_ms"] > 1000 * row["budget_seconds"] * share
        if warning != over or not 0 < share <= 1:
            raise ValueError("INCONSISTENT_FIRST_PASS_WARNING")
    return not warning


def _matrix(rows, mixes):
    """Demand complete paired observations before treating a small saving as evidence."""
    matrix = defaultdict(dict)
    snapshots = {}
    bounds = set()
    for trial in rows:
        if (
            trial.get("valid", True) is not True
            or trial.get("violations")
            or trial.get("required_skips")
            or trial.get("inventory_complete", True) is not True
            or trial.get("global_optimality_proven", False) is not False
        ):
            raise ValueError("STUDY_INVALID_FINAL")
        fleet = trial["fleet"], trial["seed"]
        if snapshots.setdefault(fleet, trial["snapshot_id"]) != trial["snapshot_id"]:
            raise ValueError("MISMATCHED_BUDGET_INPUTS")
        bound = trial["max_moves"], trial["max_repairs"]
        bounds.add(bound)
        key = (*fleet, *bound)
        group = matrix[trial["budget_seconds"]]
        if key in group:
            raise ValueError("DUPLICATE_STUDY_CELL")
        group[key] = trial
    expected = {(*fleet, *bound) for fleet in mixes for bound in bounds}
    if any(group.keys() != expected for group in matrix.values()):
        raise ValueError("UNPAIRED_BUDGET_TRIALS")
    return matrix


def _compare(budget, matrix, eligible):
    before, after = matrix[budget], matrix[2 * budget]
    savings = []
    identical = 0
    for key, left in before.items():
        if key[:2] not in eligible:
            continue
        right = after[key]
        saving = _saving(left, right)
        same = left["decision_digest"] == right["decision_digest"]
        identical += int(same)
        if same and saving != 0:
            raise ValueError("INCONSISTENT_DECISION_OUTCOME")
        if left["repeatable"] and right["repeatable"] and not same:
            raise ValueError("NONREPEATABLE_MOVE_BOUND")
        savings.append(saving)
    comparable = [s for s in savings if s is not None]
    return {
        "from_seconds": budget,
        "to_seconds": 2 * budget,
        "pairs": len(savings),
        "identical_decisions": identical,
        "incomparable_pairs": len(savings) - len(comparable),
        "max_saving": max(comparable, default=None),
    }


def _proposal(rows, mixes):
    # Zero exposure is not a percentage. Every cohort still enters the timing
    # and repeatability checks, even if its costs cannot inform the decision.
    matrix = _matrix(rows, mixes)
    by_fleet = defaultdict(list)
    for row in rows:
        by_fleet[row["fleet"], row["seed"]].append(row)
    exclusions = []
    eligible = set()
    for key, trials in by_fleet.items():
        reason = None
        if all(r["cost_steering"] == "none" for r in trials):
            reason = "NO_COST_STEERING"
        elif all(_fraction(r["controllable_known_cents"]) == 0 for r in trials):
            reason = "NO_CONTROLLABLE_EXPOSURE"
        if reason:
            exclusions.append({"fleet": key[0], "seed": key[1], "reason": reason})
        else:
            eligible.add(key)

    # Reserve at least 150 seconds of improvement time on the production
    # 50-aircraft executable path. Shorter controls are still measured.
    reserve = (
        150_000
        if any(
            r.get("shape") == "production" and r["aircraft"] >= 50 and r["purpose"] == "EXECUTABLE"
            for r in rows
        )
        else 0
    )
    ceilings = [r["budget_ceiling_ms"] for r in rows if "budget_ceiling_ms" in r]
    if ceilings and len(ceilings) != len(rows):
        raise ValueError("MISSING_STUDY_WINDOW")
    ceiling = min(ceilings, default=None)
    timing = []
    choices = []
    for budget, trials in sorted(matrix.items()):
        fits = [_share_fits(t) for t in trials.values()]
        worst = max(r["first_pass_ms"] for r in trials.values())
        room = 1000 * budget - worst
        within = ceiling is None or 1000 * budget <= ceiling
        timing.append(
            {
                "budget_seconds": budget,
                "max_first_pass_ms": worst,
                "first_pass_over_budget": fits.count(False),
                "minimum_search_room_ms": room,
                "within_ceiling": within,
            }
        )
        if all(fits) and room >= reserve and within:
            choices.append(budget)

    result = {
        "excluded": exclusions,
        "eligible_fleets": len(eligible),
        "budget_ceiling_ms": ceiling,
        "required_search_room_ms": reserve,
        "timing": timing,
        "comparisons": [],
        "budget_seconds": None,
        "max_moves": None,
        "max_repairs": None,
        "bounds": [],
        "reason": "INSUFFICIENT_FLEET_VARIETY",
        "plateau_measured": False,
    }
    # Three different 50-aircraft rotations are a legitimate cohort even
    # though the aircraft count never changes.
    if len({k[1] for k in eligible}) < 2 or len({mixes[k] for k in eligible}) < 2:
        return result
    if not choices:
        in_window = [r for r in timing if r["within_ceiling"]]
        if not in_window:
            result["reason"] = "NO_BUDGET_WITHIN_CEILING"
        elif all(r["first_pass_over_budget"] for r in in_window):
            result["reason"] = "FIRST_PASS_OVER_BUDGET"
        else:
            result["reason"] = "INSUFFICIENT_SEARCH_ROOM"
        return result
    budget = choices[0]
    while True:
        if ceiling is not None and 2000 * budget > ceiling:
            result["reason"] = "WINDOW_LIMIT"
            break
        if 2 * budget not in matrix:
            result["reason"] = "MEASUREMENT_LIMIT"
            break
        if 2 * budget not in choices:
            result["reason"] = "DOUBLING_FAILED_TIMING"
            return result
        trial = _compare(budget, matrix, eligible)
        result["comparisons"].append(trial)
        if trial["incomparable_pairs"]:
            result["reason"] = "INCOMPARABLE_COSTS"
            return result
        if trial["max_saving"] >= Fraction(1, 100):
            budget *= 2
            continue
        result["plateau_measured"] = True
        result["reason"] = (
            "IDENTICAL_DECISIONS"
            if trial["identical_decisions"] == trial["pairs"]
            else "SAVING_BELOW_ONE_PERCENT"
        )
        break

    result["bounds"] = _bounds(matrix[budget].values())
    valid = _eligible_bounds(result)
    if not valid:
        result["reason"] = "NO_REPEATABLE_BOUND_FITS"
        return result
    result["budget_seconds"] = budget
    result["max_moves"], result["max_repairs"] = max(valid)
    return result


def doubling_rule(rows, fleets, rates="owner"):
    """Compare only matched fleet, seed, purpose and search bounds, never rate regimes."""
    if rates not in {"owner", "flat"} or any(r["purpose"] not in PURPOSES for r in rows):
        raise ValueError("INVALID_STUDY_CONFIGURATION")
    mixes = {(f["fleet"], f["seed"]): f["mix_sha"] for f in fleets}
    decision = {
        "rule": "stop when doubling saves < 1% on every fleet; prefer a move bound",
        "authority": "open_decision",
        "decision_ref": "DEC-34",
        "executable_budget_seconds": None,
        "forecast_budget_seconds": None,
        "max_moves": None,
        "max_repairs": None,
        "by_purpose": {},
    }
    for purpose in PURPOSES:
        trials = [r for r in rows if r["purpose"] == purpose]
        if not trials:
            continue
        if rates == "flat":
            decision["by_purpose"][purpose] = {"reason": "FLAT_RATE_CONTROL"}
            continue
        proposal = _proposal(trials, mixes)
        decision["by_purpose"][purpose] = proposal
        decision[purpose.lower() + "_budget_seconds"] = proposal["budget_seconds"]
    # The policy has one move limit and one repair limit for both purposes.
    # Taking the smaller of two winners does not establish that both tested it.
    proposed = list(decision["by_purpose"].values())
    if proposed and all(p.get("max_moves") is not None for p in proposed):
        common = set.intersection(*(_eligible_bounds(p) for p in proposed))
        if common:
            decision["max_moves"], decision["max_repairs"] = max(common)
        else:
            decision["reason"] = "NO_COMMON_REPEATABLE_BOUND"
    return decision


def study(
    *, fleets, purposes, budgets, moves, repairs=(0,), rates="owner", workers=1, checkpoint_path=None
):
    started = perf_counter_ns()
    if rates not in ("owner", "flat") or workers < 1 or not set(purposes) <= set(PURPOSES):
        raise ValueError("INVALID_STUDY_CONFIGURATION")
    for dimension in (fleets, purposes, budgets, moves, repairs):
        if not dimension or len(set(dimension)) != len(dimension):
            raise ValueError("EMPTY_OR_DUPLICATE_STUDY_AXIS")
    shapes = {f.shape for f in fleets}
    if (
        len(shapes) != 1
        or any(
            type(v) is not int or v < 0 or v >= 2**31
            for v in (*budgets, *moves, *repairs, *(f.seed for f in fleets))
        )
        or 0 in budgets
    ):
        raise ValueError("INVALID_STUDY_CONFIGURATION")
    config = {
        "fleets": [{"fleet": f.name, "seed": f.seed} for f in fleets],
        "purposes": purposes,
        "budgets": budgets,
        "moves": moves,
        "repairs": repairs,
        "rates": rates,
        "planning": "full",
        "solver": "off",
        "engine_requested": "python",
        "load": "Measured once per worker cut, charged to every solve",
        "peak_rss": "Process high water including admission and earlier cells",
    }
    source = provenance()
    # Avoid duplicate cuts in serial mode. Independent processes never share a
    # mutable engine, clock, ledger or journal. Preserve a stable report order.
    tasks = [
        (fleet, rates, batch, budgets, moves, repairs)
        for fleet in sorted(fleets, key=lambda f: -f.aircraft)
        for batch in ([(p,) for p in purposes] if workers > 1 else [purposes])
    ]
    recovery = None
    if checkpoint_path is not None:
        if workers != 1:
            raise ValueError("STUDY_CHECKPOINT_REQUIRES_SERIAL")
        tasks = [(f, rates, purposes, budgets, moves, repairs) for f in fleets]
        keys = [
            (task[0].name, task[0].seed, *trial)
            for task in tasks
            for trial in _trials(task, paired=True)
        ]
        config.update(
            load="Fresh verified cut on every unfinished fleet, each cell charged its own session load",
            order="Fleet list, budget, moves, repairs, purpose",
        )
        with checkpoint(checkpoint_path, source, config, keys) as journal:
            results = [_batch(task, journal) for task in tasks]
            recovery = journal.finish()
    elif workers == 1:
        results = list(map(_batch, tasks))
    else:
        from concurrent.futures import ProcessPoolExecutor

        with ProcessPoolExecutor(max_workers=min(workers, len(tasks))) as pool:
            results = list(pool.map(_batch, tasks))
    rows = []
    meta = {}
    for fleet, load_ms, batch in results:
        key = fleet["fleet"], fleet["seed"]
        prior = meta.setdefault(key, {**fleet, "acquisition_replay_ms": []})
        if prior["snapshot_id"] != fleet["snapshot_id"]:
            raise ValueError("PURPOSES_DID_NOT_SHARE_CUT")
        prior["acquisition_replay_ms"].extend(load_ms)
        rows.extend(batch)
    if len(rows) != len(fleets) * len(purposes) * len(budgets) * len(moves) * len(repairs):
        raise ValueError("INCOMPLETE_STUDY")
    (policy_hash,) = {f["policy_hash"] for f in meta.values()}
    return {
        "schema_version": 1,
        "synthetic": True,
        "shape": next(iter(shapes)),
        **source,
        "config": config,
        "experiment_sha": content_sha256((policy_hash, config)),
        "policy_hash": policy_hash,
        "rates": "airline_economic_proxy (D-31)" if rates == "owner" else "flat",
        "flat_daily_usd": FLAT_USD if rates == "flat" else None,
        "solver": "DISABLED",
        "peak_rss_mb": max(r["peak_rss_mb"] for r in rows),
        "workers": min(workers, len(tasks)),
        "elapsed_ms": (
            (perf_counter_ns() - started) // 1_000_000
            if not recovery
            else sum(s["observed_ms"] for s in recovery["sessions"])
        ),
        **({"checkpoint": recovery} if recovery else {}),
        "fleets": list(meta.values()),
        "runs": rows,
        "decision": doubling_rule(rows, meta.values(), rates),
    }
