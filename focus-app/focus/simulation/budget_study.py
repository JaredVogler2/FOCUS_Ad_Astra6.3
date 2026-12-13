"""Synthetic search budget measurements. No writes to shared policies or publication heads."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal
from fractions import Fraction
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from uuid import NAMESPACE_URL, uuid5

from focus.clock import FIXTURE_CLOCK, FixedClock
from focus.codec import content_sha256, strict_loads
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.scale_fixture import SEED, FixtureSources, build_scale_fixture
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.policy import load_policy_set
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
        if prefix != "scale" or not number.isdecimal() or int(number) < 5:
            raise ValueError("INVALID_TEMPLATE_FLEET")
        return int(number)


def _sources(fleet: Fleet) -> FixtureSources:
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


def _admit(root: Path, fleet: Fleet, fixture: FixtureSources, rates: str):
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
    result = acquire_admit(request, deps)
    if result.outcome != "PROMOTED":
        raise ValueError("STUDY_ACQUISITION_FAILED", result.reject_code, result.reject_detail)
    snapshot = rebuild_from_run(
        result.run_id, sources, deps.policy, request.code_ref, settings=cfg, policy_set=policies
    )
    stored = snapshots.get(snapshot.id)
    if (
        stored is None
        or result.snapshot_id != snapshot.id
        or stored.payload.raw != snapshot.payload.raw
    ):
        raise ValueError("STUDY_REPLAY_MISMATCH")
    if len(snapshot.census.lines) != fleet.aircraft:
        raise ValueError("STUDY_INCOMPLETE_FLEET")
    return snapshot


def study_cut(fleet: Fleet, rates: str):
    if rates not in ("owner", "flat"):
        raise ValueError("INVALID_STUDY_RATES")
    fixture = _sources(fleet)
    if rates == "flat":
        _flat_control(fixture)
    with TemporaryDirectory() as root:
        snapshot = _admit(Path(root), fleet, fixture, rates)
    if rates == "flat" and any(
        e.selector != "AIRCRAFT_OVERRIDE" or e.daily_rate_text != f"{FLAT_USD}.0000"
        for e in snapshot.sections["economics"].values()
    ):
        raise ValueError("FLAT_RATE_NOT_APPLIED")
    return snapshot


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
            or check.coverage[name].status == "SKIPPED"
            for name in REQUIRED_CHECKS
        )
    ):
        raise ValueError("STUDY_INVALID_FINAL")
    best = run.best
    if (
        candidate.snapshot_id != snapshot.id
        or candidate.purpose != purpose
        or len(candidate.dispositions) != len(snapshot.census.jobs)
        or best.costs.keys() != set(snapshot.census.lines)
        or len(candidate.aircraft_outcomes) != fleet.aircraft
    ):
        raise ValueError("STUDY_INCOMPLETE_INVENTORY")
    receipt = candidate.receipt
    objective = receipt["objective"]
    key = dict(best.key.fields)
    late = [cost.delay_minutes for cost in best.costs.values() if cost.delay_minutes is not None]
    # A displayed number of days is rounded. Minutes and cents remain exact.
    days = Decimal(sum(late)) / 1440
    return {
        "fleet": fleet.name,
        "seed": fleet.seed,
        "aircraft": fleet.aircraft,
        "purpose": purpose,
        "snapshot_id": snapshot.id,
        "candidate_id": candidate.id,
        "validation_id": check.id,
        "jobs": len(candidate.dispositions),
        "assignments": len(candidate.assignments),
        **{
            k: receipt[k]
            for k in (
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
        "context_ms": (built - started) // 1_000_000,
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
        "validated_candidates": run.validated,
        "rejected_candidates": len(run.validator_rejections),
    }


def _batch(spec):
    fleet, rates, purposes, budgets, moves, repairs = spec
    start = perf_counter_ns()
    snapshot = study_cut(fleet, rates)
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
        "mix_sha": content_sha256(mix),
        "snapshot_id": snapshot.id,
        "policy_hash": snapshot.policy.semantic_sha,
        "policy_id": snapshot.policy_id,
        "rates": [
            {
                "line": line,
                "customer": e.customer_code,
                "model": e.minor_model,
                "daily_rate_cents": e.daily_rate_cents,
                "selector": e.selector,
                "status": e.status,
                "reasons": e.reasons,
                "due_minute": e.due_minute,
            }
            for line, e in sorted(economics.items())
        ],
    }
    runs = [measure(snapshot, fleet, *trial) for trial in product(purposes, budgets, moves, repairs)]
    return meta, load_ms, runs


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
    if not before:
        return Fraction(0) if not after else None
    return (before - after) / before


def _fit(rows):
    """Largest tested repeatable bound fitting at least 95% of trials."""
    bound = Counter()
    qualified = Counter()
    for row in rows:
        key = row["max_moves"], row["max_repairs"]
        bound[key] += 1
        if (
            row["stop_reason"] == "MOVE_LIMIT"
            and row["repeatable"]
            and row["first_pass_ms"] + row["search_ms"] <= 1000 * row["budget_seconds"]
        ):
            qualified[key] += 1
    return max(
        (key for key, count in bound.items() if 100 * qualified[key] >= 95 * count),
        default=(None, None),
    )


def _proposal(rows, mixes):
    # A zero-exposure trial cannot contribute a percentage saving. Retain it
    # in the report (and the timing checks) without dividing by zero.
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
    comparisons = []
    result = {
        "excluded": exclusions,
        "eligible_fleets": len(eligible),
        "comparisons": comparisons,
        "budget_seconds": None,
        "max_moves": None,
        "max_repairs": None,
        "reason": "INSUFFICIENT_FLEET_VARIETY",
    }
    if (
        min(
            len({by_fleet[k][0]["aircraft"] for k in eligible}),
            len({k[1] for k in eligible}),
            len({mixes[k] for k in eligible}),
        )
        < 2
    ):
        return result
    by_budget = defaultdict(dict)
    for trial in rows:
        key = (trial["fleet"], trial["seed"], trial["max_moves"], trial["max_repairs"])
        group = by_budget[trial["budget_seconds"]]
        if key in group:
            raise ValueError("DUPLICATE_STUDY_CELL")
        group[key] = trial
    choices = sorted(
        budget
        for budget, trials in by_budget.items()
        if all("FIRST_PASS_OVER_BUDGET" not in r["warnings"] for r in trials.values())
    )
    if not choices:
        result["reason"] = "FIRST_PASS_OVER_BUDGET"
        return result
    budget = choices[0]
    while True:
        if 2 * budget not in choices:
            result["reason"] = "NO_FURTHER_DOUBLING_MEASURED"
            return result
        before, after = by_budget[budget], by_budget[2 * budget]
        if before.keys() != after.keys():
            raise ValueError("UNPAIRED_BUDGET_TRIALS")
        savings = []
        identical = 0
        for key, left in before.items():
            if key[:2] not in eligible:
                continue
            right = after[key]
            if left["snapshot_id"] != right["snapshot_id"]:
                raise ValueError("MISMATCHED_BUDGET_INPUTS")
            saving = _saving(left, right)
            same = left["decision_digest"] == right["decision_digest"]
            identical += int(same)
            if same and saving != 0:
                raise ValueError("INCONSISTENT_DECISION_OUTCOME")
            if left["repeatable"] and right["repeatable"] and not same:
                raise ValueError("NONREPEATABLE_MOVE_BOUND")
            savings.append(saving)
        comparable = [s for s in savings if s is not None]
        maximum = max(comparable, default=None)
        comparisons.append(
            {
                "from_seconds": budget,
                "to_seconds": 2 * budget,
                "pairs": len(savings),
                "identical_decisions": identical,
                "incomparable_pairs": len(savings) - len(comparable),
                "max_saving": maximum,
            }
        )
        if maximum is not None and maximum >= Fraction(1, 100):
            budget *= 2
            continue
        if len(comparable) != len(savings):
            result["reason"] = "INCOMPARABLE_COSTS"
            return result
        moves, repairs = _fit(before.values())
        if moves is None:
            result["reason"] = "NO_REPEATABLE_BOUND_FITS"
            return result
        result.update(
            budget_seconds=budget,
            max_moves=moves,
            max_repairs=repairs,
            reason="IDENTICAL_DECISIONS" if identical == len(savings) else "SAVING_BELOW_ONE_PERCENT",
        )
        return result


def doubling_rule(rows, fleets, rates="owner"):
    """Compare only matched fleet, seed, purpose and search bounds, never rate regimes."""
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
    bounds = []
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
        if proposal["max_moves"] is not None:
            bounds.append((proposal["max_moves"], proposal["max_repairs"]))
    if len(bounds) == len(decision["by_purpose"]) and bounds:
        decision["max_moves"], decision["max_repairs"] = min(bounds)
    return decision


def study(*, fleets, purposes, budgets, moves, repairs=(0,), rates="owner", workers=1):
    started = perf_counter_ns()
    if rates not in ("owner", "flat") or workers < 1 or not set(purposes) <= set(PURPOSES):
        raise ValueError("INVALID_STUDY_CONFIGURATION")
    for dimension in (fleets, purposes, budgets, moves, repairs):
        if not dimension or len(set(dimension)) != len(dimension):
            raise ValueError("EMPTY_OR_DUPLICATE_STUDY_AXIS")
    # Avoid duplicate cuts in serial mode. Independent processes never share a
    # mutable engine, clock, ledger or journal. Preserve a stable report order.
    tasks = [
        (fleet, rates, batch, budgets, moves, repairs)
        for fleet in sorted(fleets, key=lambda f: -f.aircraft)
        for batch in ([(p,) for p in purposes] if workers > 1 else [purposes])
    ]
    if workers == 1:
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
        prior["acquisition_replay_ms"].append(load_ms)
        rows.extend(batch)
    if len(rows) != len(fleets) * len(purposes) * len(budgets) * len(moves) * len(repairs):
        raise ValueError("INCOMPLETE_STUDY")
    (policy_hash,) = {f["policy_hash"] for f in meta.values()}
    return {
        "schema_version": 1,
        "synthetic": True,
        "shape": "template",
        "policy_hash": policy_hash,
        "rates": "airline_economic_proxy (D-31)" if rates == "owner" else "flat",
        "flat_daily_usd": FLAT_USD if rates == "flat" else None,
        "solver": "DISABLED",
        "workers": min(workers, len(tasks)),
        "elapsed_ms": (perf_counter_ns() - started) // 1_000_000,
        "fleets": list(meta.values()),
        "runs": rows,
        "decision": doubling_rule(rows, meta.values(), rates),
    }
