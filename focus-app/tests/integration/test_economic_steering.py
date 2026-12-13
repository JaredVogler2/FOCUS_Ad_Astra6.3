"""A44 / T16. Price two competing aircraft from one admitted, synthetic pre-shift cut."""

from dataclasses import replace
from datetime import timedelta
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import pytest

from focus.clock import FIXTURE_CLOCK, FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.registry import REGISTRY
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.engine.max.optimizer.comparator import improved_level
from focus.engine.model import EngineContext
from focus.engine.projections import build_candidate, decision_digest
from focus.policy import load_policy_set
from focus.validation.plan import validate

DEMO = Path(__file__).resolve().parents[2] / "fixtures/inputs/manufacturing_demo"
# Leave room for one transfer inside the first continuous work window in both orders.
MINUTES = {"DEMO-1301-A1": 60, "DEMO-1301-A2": 45, "DEMO-1302-B1": 30}
PEOPLE = {"DEMO-A1-01", "DEMO-A1-02"}
DAILY_USD = {1301: 10, 1302: 100}
CUT = FIXTURE_CLOCK.now() - timedelta(minutes=20)


def _steering_cut(path):
    """One pure team, two people on its roster, one activation and one qualified person."""
    path.mkdir(parents=True)
    for source in sorted(DEMO.glob("*.json")):
        document = strict_loads(source.read_bytes())
        base = document["rows"]
        name = source.stem
        if name in {"master_task_list", "buyoff_plan"}:
            rows = [r for r in base if r["SHOP_ORDER_IDENTIFIER"] in MINUTES]
        elif name == "flow_budget":
            rows = [
                dict(r, TOTAL_MECHANICS=1, TOTAL_LABOR_MINUTES=minutes, CRITICAL_FLOW_MINUTES=minutes)
                for r in base
                if (minutes := MINUTES.get(r["JOB_NUMBER"]))
            ]
        elif name == "pnet_dag":
            rows = [
                r for r in base if r["PREDECESSOR_SOI"] in MINUTES and r["SUCCESSOR_SOI"] in MINUTES
            ]
        elif name == "shift_roster":
            rows = [r for r in base if r["PERSON_KEY"] in PEOPLE]
        elif name == "person_team_map":
            rows = [r for r in base if r["BEMS_ID"] in PEOPLE]
        elif name == "mechanic_certs":
            rows = [r for r in base if r["BEMS_ID"] == "DEMO-A1-01" and r["CERT_CODE"] == "A"]
        elif name == "soi_cert_requirements":
            rows = [r for r in base if r["SOI_ID"] in MINUTES and r["CERT_CODE"] == "A"]
        elif name in {"scope_receipt", "cday_op_plan"}:
            rows = [r for r in base if r["LINE_NUMBER"] is None or r["LINE_NUMBER"] in DAILY_USD]
        elif name == "cs_windows":
            # Due at the beginning of Oct 26 EDT after two full local grace days.
            rows = [
                dict(r, CS_OP_LOAD="2026-10-23", CS_OP_UNLOAD="2026-10-23")
                for r in base
                if r["LINE_NUMBER"] in DAILY_USD
            ]
        elif name == "econ_term":
            rows = [
                dict(
                    base[0],
                    SelectorType="AIRCRAFT_OVERRIDE",
                    SelectorLength=4,
                    CustomerCode="BA" if line == 1301 else "AC",
                    MinorModel=10 if line == 1301 else 8,
                    LineNumber=line,
                    TermId=str(uuid5(NAMESPACE_URL, f"focus:synthetic:A44:{line}")),
                    DailyRate=f"{rate}.0000",
                    Methodology="Synthetic economics steering case",
                    SourceReference=f"A44 synthetic line {line}",
                )
                for line, rate in DAILY_USD.items()
            ]
        elif name.startswith("econ_") or name == "inspection_standards":
            # The aircraft register can cover more aircraft than open WIP.
            rows = base
        else:
            rows = []
        document["rows"] = rows
        document["receipt"]["captured_at_utc"] = CUT.isoformat()
        document["receipt"]["certified_empty"] = not rows
        spec = REGISTRY[name]
        if spec.feed_kind in ("EVENT", "SNAPSHOT"):
            document["receipt"]["covered_through_utc"] = CUT.isoformat()
        if spec.row_clock_column and spec.layer == "SOURCE" and not spec.cutoff_column:
            for row in rows:
                row[spec.row_clock_column] = "2026-10-26T05:35:00"
        (path / source.name).write_bytes(canonical_bytes(document))


def steering_context(root, *, missing_model=None):
    cfg = load_settings({})
    policies = load_policy_set(cfg)
    store = FixtureStore(root / "journal")
    sources = Sources(store, clock=FixedClock(CUT))
    deps = Dependencies(replace(cfg, app_root=root), policies, sources, Snapshots(store))
    request = AcquireRequest("fixture", cfg.scope_key, CUT, "steering-v1", scenario="steering")
    path = root / "fixtures" / "inputs" / request.scenario
    _steering_cut(path)
    if missing_model is not None:
        # Model a genuinely new customer, without any term or operator mapping.
        for dataset in ("econ_term", "econ_aircraft_mapping", "master_task_list"):
            file = path / (dataset + ".json")
            doc = strict_loads(file.read_bytes())
            if dataset == "econ_term":
                doc["rows"] = [r for r in doc["rows"] if r["LineNumber"] != 1302]
            for row in doc["rows"]:
                if row.get("LineNumber") == 1302:
                    row.update(CustomerCode="NEW", MinorModel=missing_model)
                elif row.get("LINE_NUMBER") == 1302:
                    row.update(CUSTOMER_CODE="NEW", MINOR_MODEL_IDENT=str(missing_model))
            file.write_bytes(canonical_bytes(doc))
    result = acquire_admit(request, deps)
    assert result.outcome == "PROMOTED", result
    snapshot = rebuild_from_run(
        result.run_id, sources, deps.policy, request.code_ref, settings=cfg, policy_set=policies
    )
    assert snapshot.id == result.snapshot_id
    assert snapshot.payload.raw == deps.snapshots.get(snapshot.id).payload.raw
    return EngineContext.build(snapshot, snapshot.policy)


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory):
    return steering_context(tmp_path_factory.mktemp("steering")).snapshot


def test_a44_economic_redispatch_improves_exact_fleet_cost(snapshot):
    from focus.engine.max.optimizer.orchestrator import MaxOptimizer

    ctx = EngineContext.build(snapshot, snapshot.policy)
    assert set(snapshot.census.lines) == DAILY_USD.keys()
    assert len(ctx.jobs) == 3
    assert not snapshot.sections["workforce"].attendance
    assert snapshot.gaps_summary == {"ATTENDANCE_FEED_EMPTY": 1, "ASSUMED_PLANNING_TERM": 2}
    economics = snapshot.sections["economics"]
    assert {line: e.daily_rate_cents for line, e in economics.items()} == {1301: 1000, 1302: 10000}
    assert all(
        e.selector == "AIRCRAFT_OVERRIDE" and e.authority == "ASSUMED" for e in economics.values()
    )
    run = MaxOptimizer(ctx, budget_seconds=30, max_moves=0).run()
    assert run.weights[1302].normalized == 1 and run.weights[1301].normalized == Fraction(1, 10)
    assert not run.moves and not run.validator_rejections
    assert run.algorithm_status["weights"] == {
        str(line): record for line, record in run.weights.items()
    }
    assert run.algorithm_status["baseline_comparison"]["improved_level"] == "controllable_known_cents"
    for plan, expected in ((run.baseline, [1301, 1301, 1302]), (run.best, [1302, 1301, 1301])):
        assert not plan.decode.deferred and plan.summary.known_lines == set(DAILY_USD)
        work = sorted(
            (p for p in plan.decode.placements.values() if p.kind == "WORK"), key=lambda p: p.start
        )
        assert [p.line for p in work] == expected
        assert len({p.crew for p in work}) == 1 and len(work[0].crew) == 1
        assert ctx.pool_caps[work[0].pool_id] == 1
        assert all(
            a.end + ctx.travel.minutes(a.line, True, b.line) == b.start for a, b in pairwise(work)
        )
        for line, rate in DAILY_USD.items():
            finish = max(p.end for p in work if p.line == line)
            assert plan.completions[line].finish_minute == finish
            assert plan.costs[line].penalty_cents == Fraction(
                (finish - economics[line].due_minute) * rate * 100, 1440
            )
            assert plan.costs[line].controllable_cents == Fraction(
                (finish - ctx.cutoff_minute) * rate * 100, 1440
            )
    assert run.best.summary.controllable_known_cents < run.baseline.summary.controllable_known_cents
    assert improved_level(run.best.key, run.baseline.key) == "controllable_known_cents"


def test_solver_unavailable_returns_validated_baseline(snapshot, monkeypatch):
    from focus.engine.max.optimizer import solver
    from focus.engine.max.optimizer.orchestrator import MaxOptimizer

    def no_package():
        raise ModuleNotFoundError("ortools")

    monkeypatch.setattr(solver, "_backend", no_package)
    decisions = []
    for status in ("DISABLED", "UNAVAILABLE", "TIMEOUT"):
        ctx = EngineContext.build(snapshot, snapshot.policy)
        if status == "TIMEOUT":
            # Simulate a timeout at the optional backend boundary.
            def timeout():
                raise TimeoutError

            monkeypatch.setattr(solver, "_backend", timeout)
        run = MaxOptimizer(
            ctx, budget_seconds=30, max_moves=0, solver_enabled=status != "DISABLED"
        ).run()
        assert run.algorithm_status["solver"]["status"] == status
        plan = build_candidate(ctx, run, FIXTURE_CLOCK.now())
        check = validate(snapshot, ctx.policy, plan)
        assert check.valid and not check.required_skips and not check.violations
        assert plan.receipt["global_optimality_proven"] is False
        assert len({a.phase for a in plan.assignments}) == 3 and len(plan.aircraft_outcomes) == 2
        decisions.append(decision_digest(plan))
    assert len(set(decisions)) == 1


@pytest.mark.parametrize(
    "model,cents,samples",
    [
        (8, Fraction(155363442, 31), 31),
        (9, Fraction(81716776, 13), 52),
        (10, Fraction(70874150, 11), 11),
    ],
)
def test_new_airline_model_estimate_steers_named_crew_and_exact_penalty(
    tmp_path, model, cents, samples
):
    """D-36. A missing airline is priced before dispatch, including the new -9 case."""
    from focus.engine.max.optimizer.orchestrator import solve

    ctx = steering_context(tmp_path, missing_model=model)
    run, candidate, check = solve(ctx, max_moves=0, budget_seconds=30, solver_enabled=False)
    assert check.valid and not check.required_skips and not check.violations
    assert candidate.receipt["objective"]["aircraft_without_rate"] == ()
    assert candidate.receipt["objective"]["cost_known"] == 2
    (estimate,) = candidate.receipt["model_rate_estimates"]
    assert estimate["line"] == 1302 and estimate["customer"] == "NEW" and estimate["operator"] is None
    assert estimate["minor_model"] == model and estimate["daily_rate_cents"] == cents
    assert f"787-{model} n={samples} " in estimate["source"]
    assert run.weights[1302].raw_rate_cents == cents
    assert run.best.costs[1301].daily_rate_cents == 1000
    assert run.baseline.completions[1301].finish_minute < run.baseline.completions[1302].finish_minute
    assert run.best.completions[1302].finish_minute < run.best.completions[1301].finish_minute
    cost = run.best.costs[1302]
    assert cost.delay_minutes > 0 and cost.penalty_cents == cents * cost.delay_minutes / 1440
    assert run.best.summary.controllable_known_cents < run.baseline.summary.controllable_known_cents
