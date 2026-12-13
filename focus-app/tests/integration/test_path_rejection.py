"""A38, A47. Re-seal forged path candidates without replacing the independent gate."""

from dataclasses import fields, replace
from datetime import timedelta
from pathlib import Path

import pytest

from focus.clock import FIXTURE_CLOCK, FixedClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.contracts.planning import CandidatePlan
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.registry import REGISTRY
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.eligibility import qualification_sha
from focus.engine.max.optimizer import solver
from focus.engine.max.optimizer.orchestrator import MaxOptimizer, SchedulingError, solve
from focus.engine.model import EngineContext
from focus.engine.projections import decision_digest
from focus.ids import digest_id
from focus.policy import load_policy_set
from focus.timebase import to_minute
from focus.validation.plan import GATE_CHECKS, validate

DEMO = Path(__file__).resolve().parents[2] / "fixtures/inputs/manufacturing_demo"
CUT = FIXTURE_CLOCK.now() - timedelta(minutes=20)
DEMAND = {"DEMO-1301-A1": 8, "DEMO-1301-A2": 1, "DEMO-1302-B1": 9}
PATHS = ("economic_redispatch", "delay_repair", "boost", "line", "swap", "solver_probe")


def _source_rows(name, rows):
    # A1 precedes A2. The first phase needs eight people simultaneously and
    # the second can reuse one. B1 needs nine, a real resource deferral.
    if name in ("master_task_list", "buyoff_plan"):
        return [r for r in rows if r["SHOP_ORDER_IDENTIFIER"] in DEMAND]
    if name == "flow_budget":
        return [
            dict(r, TOTAL_MECHANICS=count, TOTAL_LABOR_MINUTES=30 * count, CRITICAL_FLOW_MINUTES=30)
            for r in rows
            if (count := DEMAND.get(r["JOB_NUMBER"]))
        ]
    if name == "pnet_dag":
        return [r for r in rows if r["PREDECESSOR_SOI"] in DEMAND and r["SUCCESSOR_SOI"] in DEMAND]
    if name in ("shift_roster", "person_team_map", "mechanic_certs"):
        key = "PERSON_KEY" if name == "shift_roster" else "BEMS_ID"
        template = next(r for r in rows if r[key] == "DEMO-A1-01" and r.get("CERT_CODE", "A") == "A")
        people = [{**template, key: f"DEMO-A1-{n:02d}"} for n in range(10)]
        if name == "shift_roster":
            for r in people:
                r["EVIDENCE_REF"] = r[key]
        return people
    if name == "soi_cert_requirements":
        return [dict(rows[0], LINE_NUMBER=int(job[5:9]), SOI_ID=job, CERT_CODE="A") for job in DEMAND]
    if name in ("scope_receipt", "cday_op_plan", "cs_windows"):
        return [r for r in rows if r["LINE_NUMBER"] in (None, 1301, 1302)]
    if name.startswith("econ_") or name == "inspection_standards":
        return rows
    return []


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory):
    root = tmp_path_factory.mktemp("path-rejection")
    scenario = "gate"
    path = root / "fixtures" / "inputs" / scenario
    path.mkdir(parents=True)
    for source in sorted(DEMO.glob("*.json")):
        document = strict_loads(source.read_bytes())
        rows = _source_rows(source.stem, document["rows"])
        spec = REGISTRY[source.stem]
        document["rows"] = rows
        document["receipt"]["captured_at_utc"] = CUT.isoformat()
        document["receipt"]["certified_empty"] = not rows
        if spec.feed_kind in ("EVENT", "SNAPSHOT"):
            document["receipt"]["covered_through_utc"] = CUT.isoformat()
        if spec.row_clock_column and spec.layer == "SOURCE" and not spec.cutoff_column:
            for r in rows:
                r[spec.row_clock_column] = "2026-10-26T05:35:00"
        (path / source.name).write_bytes(canonical_bytes(document))
    cfg = load_settings({})
    store = FixtureStore(root / "journal")
    sources = Sources(store, clock=FixedClock(CUT))
    deps = Dependencies(replace(cfg, app_root=root), load_policy_set(cfg), sources, Snapshots(store))
    req = AcquireRequest("fixture", cfg.scope_key, CUT, "path-rejection", scenario=scenario)
    result = acquire_admit(req, deps)
    assert result.outcome == "PROMOTED", result
    snap = rebuild_from_run(
        result.run_id, sources, deps.policy, req.code_ref, settings=cfg, policy_set=deps.policy_set
    )
    assert snap.id == result.snapshot_id
    return snap


def _seal(candidate, **changes):
    payload = {
        f.name: getattr(candidate, f.name)
        for f in fields(candidate)
        if f.name not in candidate.__hash_exclude__
    }
    payload.update(changes)
    sha = content_sha256(payload)
    return CandidatePlan(id="CND-" + sha, sha=sha, **payload)


def _forge(ctx, candidate, violation):
    a, b = candidate.assignments
    people = {m.person.id for m in a.crew}
    assert len(people) == 8 and len(b.crew) == 1 and b.crew[0].person.id in people
    assert a.pool == b.pool and a.end <= b.start
    duties = candidate.duties
    (role,) = b.crew
    if violation == "ACTIVATION_CAP":
        members = ctx.pool_members(a.pool.id)
        assert len(members) == 10 and ctx.pool_caps[a.pool.id] == 8
        person = min(members - people)
        key = ctx.snapshot.sections["workforce"].people[person].key
        req = ctx.snapshot.sections["qualifications"].requirements[b.phase.job.id]
        start, end = to_minute(b.start), to_minute(b.end)
        evidence = ctx.eligibility.evidence(person, req.bundle, start, end)
        sha = qualification_sha(person, req.bundle_id, start, end, evidence, "CERT_BUNDLE_HELD")
        alternate = replace(
            role,
            person=key,
            qualification_sha=sha,
            availability_id=ctx.snapshot.sections["pools"]
            .book.member(a.pool.id, person)
            .availability_id,
        )
        duties = tuple(replace(d, person=key) if d.assignment_id == b.id else d for d in duties)
    else:
        assert violation == "CERT_EVIDENCE_FORGED"
        alternate = replace(role, qualification_sha="0" * 64)
    changed = _seal(candidate, assignments=(a, replace(b, crew=(alternate,))), duties=duties)
    receipt = {**candidate.receipt, "decision_digest": decision_digest(changed)}
    if violation == "ACTIVATION_CAP":
        # This fixture has two single-segment phases, each followed by its own
        # immediate release. Give the edited plan a consistent signature so
        # the sole reason for rollback remains the extra activated mechanic.
        placements = []
        for row in changed.assignments:
            release = ctx.job_phases[row.phase.job.id][-1]
            assert release.kind == "RELEASE"
            placements.append(
                (row.phase.id, to_minute(row.start), tuple(seat.person.id for seat in row.crew))
            )
            placements.append((release.id, to_minute(row.end), ()))
        signature = digest_id("SIG", sorted(placements))
        updated = tuple((k, signature if k == "signature" else v) for k, v in candidate.objective_key)
        if "baseline_comparison" in receipt:
            comparison = receipt["baseline_comparison"]
            receipt["baseline_comparison"] = {
                **comparison,
                "final_key": updated,
                "improved_level": "signature",
            }
        return _seal(changed, objective_key=updated, receipt=receipt)
    return _seal(changed, receipt=receipt)


def _intercept(monkeypatch, violation, *, include_seed=False):
    original = MaxOptimizer._candidate
    checked = {}

    def mutate(self, evaluation, path):
        candidate = original(self, evaluation, path)
        if path == "neutral_seed" and not include_seed:
            return candidate
        altered = _forge(self.ctx, candidate, violation)
        assert altered.id != candidate.id
        checked[path] = altered.id
        return altered

    # Supply one valid ordering at the optional solver boundary. The real
    # decoder, evaluation, candidate population, validation and rollback run.
    def proposal(ctx, **options):
        return solver.SolverResult("FEASIBLE", "synthetic probe", (tuple(sorted(ctx.jobs)),))

    monkeypatch.setattr(MaxOptimizer, "_candidate", mutate)
    monkeypatch.setattr(solver, "propose", proposal)
    return checked


def _exercise(snapshot, monkeypatch, violation):
    ctx = EngineContext.from_snapshot(snapshot)
    checked = _intercept(monkeypatch, violation)
    run, plan, receipt = solve(
        ctx, max_moves=3, max_repairs=1, seed=6, solver_enabled=True, budget_seconds=30
    )
    assert tuple(checked) == PATHS, [run.stages, run.baseline.decode.deferred]
    assert run.validated == 1 + len(PATHS)
    assert run.best is run.baseline and not run.accepted_moves
    assert len(run.retained) == 1
    seed, proof = run.retained[0]
    assert proof.valid and not proof.required_skips and proof.kind == "PATH"
    assert all(proof.coverage[k].status != "SKIPPED" for k in GATE_CHECKS)
    assert receipt.valid and not receipt.required_skips and receipt.kind == "FINAL"
    assert decision_digest(seed) == decision_digest(plan)
    assert seed.assignments == plan.assignments and seed.duties == plan.duties
    assert run.algorithm_status["solver"]["status"] == "INVALID_CANDIDATE"
    assert tuple(row["path"] for row in run.validator_rejections) == PATHS
    assert tuple(row["path"] for row in plan.receipt["validator_rejections"]) == PATHS
    for row in plan.receipt["validator_rejections"]:
        assert row["candidate_id"] == checked[row["path"]]
        assert row["required_skips"] == 0 and row["violations"] == 1
        (error,) = row["sample"]
        assert (error.check, error.code) == ("V8" if violation == "ACTIVATION_CAP" else "V5", violation)
    return ctx, plan


def test_every_search_path_rolls_back_an_invalid_candidate(snapshot, monkeypatch):
    _exercise(snapshot, monkeypatch, "CERT_EVIDENCE_FORGED")


def test_a38_cap_breach_rejected_on_every_mutation_path(snapshot, monkeypatch):
    ctx, plan = _exercise(snapshot, monkeypatch, "ACTIVATION_CAP")
    forged = _forge(ctx, plan, "ACTIVATION_CAP")
    assert len({m.person for a in forged.assignments for m in a.crew}) == 9
    result = validate(snapshot, ctx.policy, forged, kind="FINAL")
    assert not result.valid and not result.required_skips
    assert [(v.check, v.code, v.detail) for v in result.violations] == [
        ("V8", "ACTIVATION_CAP", "9 > 8")
    ]


def test_no_valid_baseline_when_both_decodes_corrupt(snapshot, monkeypatch):
    checked = _intercept(monkeypatch, "CERT_EVIDENCE_FORGED", include_seed=True)
    with pytest.raises(SchedulingError, match="NO_VALID_BASELINE") as error:
        solve(EngineContext.from_snapshot(snapshot), max_moves=3)
    assert error.value.code == "NO_VALID_BASELINE"
    assert tuple(checked) == ("neutral_seed", "economic_redispatch")
    assert tuple(r["candidate_id"] for r in error.value.rejections) == tuple(checked.values())
    for row in error.value.rejections:
        assert row["violations"] == 1 and not row["required_skips"]
        assert row["sample"][0].code == "CERT_EVIDENCE_FORGED"


def test_valid_redispatch_replaces_invalid_seed_even_when_objectives_tie(snapshot, monkeypatch):
    original = MaxOptimizer._candidate

    def invalidate_seed(self, evaluation, path):
        candidate = original(self, evaluation, path)
        return _forge(self.ctx, candidate, "ACTIVATION_CAP") if path == "neutral_seed" else candidate

    monkeypatch.setattr(MaxOptimizer, "_candidate", invalidate_seed)
    run, plan, proof = solve(
        EngineContext.from_snapshot(snapshot), max_moves=0, max_repairs=0, solver_enabled=False
    )
    assert proof.valid and run.best is not run.baseline
    assert run.best.key == run.baseline.key
    ((retained, gate),) = run.retained
    assert gate.valid and retained.receipt["path"] == "economic_redispatch"
    assert decision_digest(plan) == decision_digest(retained)
    (failure,) = plan.receipt["validator_rejections"]
    assert failure["path"] == "neutral_seed" and failure["sample"][0].code == "ACTIVATION_CAP"
