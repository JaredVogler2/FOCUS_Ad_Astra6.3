"""Two consecutive synthetic admissions, one accepted plan and a new pre-shift cut."""

import os
import subprocess
import sys
from dataclasses import fields, replace
from datetime import datetime, time, timedelta
from fractions import Fraction
from importlib import import_module
from zoneinfo import ZoneInfo

import pytest

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.engine.commitments import defended_tasks, repair_hints
from focus.engine.max.optimizer import orchestrator
from focus.engine.max.optimizer.greedy import Decoder
from focus.engine.model import EngineContext
from focus.timebase import from_minute, to_minute
from focus.validation.plan import GATE_CHECKS, REQUIRED_CHECKS

previous_shift = import_module("evidence.17.previous_shift")
ZONE = ZoneInfo("America/New_York")
A1 = "DEMO-1301-A1"
A2 = "DEMO-1301-A2"
B1 = "DEMO-1302-B1"


def _cut(root, **options):
    services, prior, snap = previous_shift.prepare(root, **options)
    ctx = EngineContext.from_snapshot(snap, prior.purpose)
    defense = defended_tasks(services, ctx)
    assert defense.plan == prior
    hints = repair_hints(ctx, prior, defense.defended)
    assert hints and hints.keys().isdisjoint(defense.defended)
    return services, ctx, defense, hints


@pytest.fixture(scope="module")
def current(tmp_path_factory):
    return _cut(tmp_path_factory.mktemp("forecast"))


def _valid(candidate, check, kind="FINAL"):
    assert check.valid and not check.required_skips and not check.violations
    assert check.kind == kind and check.candidate_id == candidate.id
    assert check.plan_sha == candidate.sha
    for key in REQUIRED_CHECKS if kind == "FINAL" else GATE_CHECKS:
        assert check.coverage[key].required and check.coverage[key].status != "SKIPPED"


def _run(cut, mode="repair", **options):
    services, ctx, defense, hints = cut
    options = {"max_moves": 0, "max_repairs": 0, "solver_enabled": False, **options}
    run, candidate, check, decision = orchestrator.run_plan(
        ctx, services, requested_mode=mode, budget=30, **options
    )
    _valid(candidate, check)
    for path, gate in run.retained:
        _valid(path, gate, "PATH")
    assert candidate.snapshot_id == ctx.snapshot.id
    assert candidate.receipt["incumbent_id"] == defense.plan.id
    assert len(candidate.dispositions) == len(ctx.jobs)
    assert {d["job"] for d in candidate.dispositions} == set(ctx.jobs)
    assert tuple(r["line"] for r in candidate.aircraft_outcomes) == tuple(
        sorted(ctx.snapshot.census.lines)
    )
    assert candidate.receipt["decision_digest"] == orchestrator.decision_digest(candidate)
    info = candidate.receipt["planning"]
    assert info == candidate.receipt["baseline_comparison"]["planning"]
    assert info["requested"] == mode == decision.requested
    assert info["ran"] == candidate.mode == run.mode == decision.ran
    assert info["reason"] == decision.reason
    if candidate.mode == "REPAIR":
        assert info["hints"] == len(hints) == info["kept"] + info["rehomed"] + info["deferred"]
        assert info["deferred"] == len(hints.keys() & run.best.decode.deferred.keys())
    return run, candidate


def _work(candidate, soi):
    rows = [a for a in candidate.assignments if a.phase.job.native_id == soi and a.phase.kind == "WORK"]
    assert rows
    return sorted(rows, key=lambda a: a.start)


def _price(candidate, ctx):
    """Independently price the exact elapsed minutes, including an autumn clock change."""
    row = next(row for row in candidate.aircraft_outcomes if row["line"] == 1301)
    term = ctx.snapshot.sections["economics"][1301]
    finish = row["completion"].finish_minute
    assert finish == to_minute(_work(candidate, A2)[-1].end)
    midnight = datetime.combine(term.cs744_unload + timedelta(days=3), time.min, ZONE)
    cost = row["cost"]
    assert cost.due_minute == to_minute(midnight)
    assert cost.delay_minutes == max(0, finish - cost.due_minute)
    assert cost.unavoidable_cents == 0
    assert (
        cost.controllable_cents
        == cost.penalty_cents
        == term.daily_rate_cents * Fraction(cost.delay_minutes, 1440)
    )
    return finish, cost.controllable_cents


def _edit(target, dataset, change):
    path = target / (dataset + ".json")
    doc = strict_loads(path.read_bytes())
    change(doc["rows"])
    doc["receipt"]["certified_empty"] = not doc["rows"]
    path.write_bytes(canonical_bytes(doc))


@pytest.mark.parametrize("purpose", ["FORECAST", "EXECUTABLE"])
def test_a80_repair_keeps_valid_placements(current, tmp_path, purpose):
    cut = current if purpose == "FORECAST" else _cut(tmp_path, purpose=purpose)
    services, ctx, _, hints = cut
    before = services.repositories.heads(ctx.snapshot.scope)
    run, candidate = _run(cut, "auto")
    assert candidate.mode == run.stop_reason == candidate.receipt["stop_reason"] == "REPAIR"
    assert candidate.receipt["repeatable"] is True
    info = candidate.receipt["planning"]
    assert info["reason"] == "AUTO_REPAIR" and info["kept"] == len(hints)
    assert "drift" not in info
    for ident, task in hints.items():
        placed = run.best.decode.placements[ident]
        assert (placed.shift_id, placed.start, placed.crew) == (task.shift_id, task.start, task.crew)
        assert not placed.committed
    replay, check, decision = orchestrator.plan(ctx, services, purpose=purpose, budget=30)
    _valid(replay, check)
    assert decision.ran == "REPAIR" and decision.reason == "AUTO_REPAIR"
    assert replay.receipt["decision_digest"] == candidate.receipt["decision_digest"]
    assert services.repositories.heads(ctx.snapshot.scope) == before


def test_a80_late_part_removes_a_kept_slot(current, tmp_path):
    _, initial = _run(current)
    late = _cut(tmp_path, late_part=True)
    _, candidate = _run(late)
    assert late[2].plan.assignments == current[2].plan.assignments
    assert candidate.receipt["planning"]["rehomed"] == 2
    a1, a2 = _work(candidate, A1), _work(candidate, A2)
    assert a1[0].start.astimezone(ZONE) == datetime(2026, 11, 3, tzinfo=ZONE)
    assert a2[0].start >= a1[-1].end
    assert a2[0].start > _work(initial, A2)[0].start
    old_finish, old_cost = _price(initial, current[1])
    finish, cost = _price(candidate, late[1])
    assert finish > old_finish and cost > old_cost == 0


def _withdraw(soi):
    def absent(target, prior):
        shift = next(a for a in prior.assignments if a.soi == soi)
        mark = {
            "BEMS_ID": shift.crew[0],
            "PRODUCTION_DAY": shift.day.isoformat(),
            "SHIFT_NUMBER": shift.shift,
            "PRESENT": False,
            "HOURS": None,
            "LOAD_TIMESTAMP": "2026-10-27T14:05:00",
            "SOURCE": "DEMO",
        }
        _edit(target, "attendance_shift", lambda rows: rows.append(mark))

    return absent


def test_repair_rehomes_when_crew_member_absent(tmp_path):
    cut = _cut(tmp_path, change=_withdraw(B1))
    _, candidate = _run(cut)
    old = next(a for a in cut[2].plan.assignments if a.soi == B1)
    assert candidate.receipt["planning"]["rehomed"] == 1
    work = _work(candidate, B1)
    assert to_minute(work[0].start) == old.start_utc_minute
    for active in work:
        crew = {seat.person.native_id for seat in active.crew}
        assert len(crew) == len(old.crew) == 2
        assert old.crew[0] not in crew


def test_repair_recomputes_delivery_and_cost_every_shift(current, tmp_path):
    def progress(target, prior):
        # Production reports partial work and a much larger amount still to do.
        # The remaining work still requires the part before it can resume.
        def started(rows):
            row = next(r for r in rows if r["SHOP_ORDER_IDENTIFIER"] == A1)
            row["SHOP_ORDER_STATUS"] = "IN WORK"
            if "ACT_START" in row:
                row["ACT_START"] = "2026-10-27T06:15:00"

        _edit(target, "master_task_list", started)
        _edit(target, "buyoff_plan", started)
        record = {
            "LINE_NUMBER": 1301,
            "SOI": A1,
            "PERFORMED_ELAPSED_MINUTES": 60,
            "REMAINING_ELAPSED_MINUTES": 1400,
            "AS_OF_UTC": "2026-10-27T17:40:00Z",
            "EVIDENCE_REF": A1,
        }
        _edit(target, "work_progress", lambda rows: rows.append(record))

    _, baseline = _run(current)
    updated = _cut(tmp_path, change=progress)
    _, candidate = _run(updated)
    work = _work(candidate, A1)
    assert len({a.shift_id for a in work}) > 1
    assert sum(to_minute(a.end) - to_minute(a.start) for a in work) == 1400
    assert _work(candidate, A2)[0].start >= work[-1].end
    original, old_cost = _price(baseline, current[1])
    revised, new_cost = _price(candidate, updated[1])
    assert from_minute(revised).astimezone(ZONE).date() > from_minute(original).astimezone(ZONE).date()
    assert new_cost > old_cost == 0


@pytest.fixture(scope="module")
def ahead(tmp_path_factory):
    def freed(target, prior):
        def earlier_part(rows):
            next(row for row in rows if row["USED_ON"] == A1)["ETRAC_ECD"] = "2026-10-27"

        def earlier_task(rows):
            next(row for row in rows if row["SHOP_ORDER_IDENTIFIER"] == B1)["FIRST_AVAILABLE"] = None

        def tighter_date(rows):
            next(row for row in rows if row["LINE_NUMBER"] == 1301)["CS_OP_UNLOAD"] = "2026-10-26"

        _edit(target, "etracs_active", earlier_part)
        _edit(target, "master_task_list", earlier_task)
        _edit(target, "cs_windows", tighter_date)

    cut = _cut(tmp_path_factory.mktemp("ahead"), shift=1, change=freed)
    return cut, _run(cut), _run(cut, "auto")


def test_kept_placements_never_move_earlier(ahead):
    cut, (repair, repaired), (full, rebuilt) = ahead
    assert repaired.receipt["planning"]["reason"] == "REQUESTED_REPAIR"
    assert rebuilt.receipt["planning"]["reason"] == "FULL_SOLVE_SHIFT"
    for ident, hint in cut[3].items():
        kept = repair.best.decode.placements[ident]
        assert kept.start == hint.start and kept.crew == hint.crew
        assert full.best.decode.placements[ident].start < hint.start
    assert _price(rebuilt, cut[1])[1] == 0 < _price(repaired, cut[1])[1]
    assert rebuilt.receipt["planning"]["drift"]["controllable_delta_cents"] > 0


def test_drift_record_on_auto_full_solve(ahead):
    _, (repair, _), (full, candidate) = ahead
    assert candidate.mode == "FULL_SOLVE" and candidate.receipt["planning"]["requested"] == "auto"
    drift = candidate.receipt["baseline_comparison"]["planning"]["drift"]
    assert drift["repair_seconds"] >= 0
    assert drift["costs_comparable"] is True
    for side, ev in (("repair", repair.best), ("full", full.best)):
        unknown = tuple(sorted(line for line, c in ev.completions.items() if c.state == "UNKNOWN"))
        assert unknown and drift[side + "_unknown_aircraft"] == unknown
        assert drift[side + "_deferred_phases"] == len(ev.decode.deferred)
        total = sum(c.controllable_cents for c in ev.costs.values() if c.controllable_cents is not None)
        assert drift[side + "_controllable_known_cents"] == total
    assert drift["controllable_delta_cents"] == (
        repair.best.summary.controllable_known_cents - full.best.summary.controllable_known_cents
    )
    deltas = [
        abs(old.finish_minute - full.best.completions[line].finish_minute)
        for line, old in repair.best.completions.items()
        if old.finish_minute is not None and full.best.completions[line].finish_minute is not None
    ]
    assert drift["aircraft_completion_moved"] == sum(bool(d) for d in deltas) > 0
    assert drift["max_completion_days_moved"] == Fraction(max(deltas), 1440)


def test_repair_redispatch_kept_only_if_strictly_better(current, monkeypatch):
    evaluations = []
    evaluate = orchestrator.MaxOptimizer.evaluate

    def trace(self, decode):
        result = evaluate(self, decode)
        evaluations.append(result)
        return result

    monkeypatch.setattr(orchestrator.MaxOptimizer, "evaluate", trace)
    run, _ = _run(current)
    first, second = evaluations
    assert first.key == second.key
    assert run.best is first and run.validated == 2 and not run.validator_rejections
    assert [s.accepted for s in run.stages] == [1, 0]
    assert [p.receipt["path"] for p, _ in run.retained] == ["repair"]


def test_a80_invalid_repair_falls_back_to_full_solve(current, monkeypatch):
    build = orchestrator.build_candidate
    rejected = []

    def short_crew(*args, **kwargs):
        candidate = build(*args, **kwargs)
        if candidate.mode != "REPAIR":
            return candidate
        # Two good PATH gates, then one real crew violation on the hinted assignment.
        # Reseal the candidate so validation goes beyond a transport hash check.
        first = _work(candidate, A1)[0]
        assert first.phase.id in current[3] and len(first.crew) == 2
        payload = {
            f.name: getattr(candidate, f.name)
            for f in fields(candidate)
            if f.name not in candidate.__hash_exclude__
        }
        payload["assignments"] = tuple(
            replace(a, crew=a.crew[:1]) if a.id == first.id else a for a in candidate.assignments
        )
        sha = content_sha256(payload)
        damaged = replace(candidate, id="CND-" + sha, sha=sha, **payload)
        rejected.append(damaged.id)
        return damaged

    monkeypatch.setattr(orchestrator, "build_candidate", short_crew)
    run, candidate = _run(current)
    info = candidate.receipt["planning"]
    assert candidate.mode == "FULL_SOLVE" and info["reason"] == "REPAIR_INVALID"
    error = info["repair_rejection"]
    assert error["code"] == "FINAL_VALIDATION_FAILED"
    (failure,) = error["rejections"]
    assert failure["path"] == "FINAL" and [failure["candidate_id"]] == rejected
    assert "CREW_SIZE_MISMATCH" in {v.code for v in failure["sample"]}
    assert candidate.id not in rejected and info["hints"] == 0
    assert all(p.mode == "FULL_SOLVE" for p, _ in run.retained)
    _, forced = _run(current, "full")
    assert forced.receipt["decision_digest"] == candidate.receipt["decision_digest"]


def test_repair_runs_no_search_and_no_solver(current, monkeypatch):
    validate = orchestrator.validate
    paths = []

    def checked(snap, policy, candidate, **kwargs):
        check = validate(snap, policy, candidate, **kwargs)
        _valid(candidate, check, kwargs["kind"])
        paths.append(candidate.receipt.get("path", check.kind))
        return check

    def unexpected(*args, **kwargs):
        pytest.fail("Search or solver invoked during repair")

    monkeypatch.setattr(orchestrator, "validate", checked)
    monkeypatch.setattr(orchestrator.neighborhoods, "generate", unexpected)
    monkeypatch.setattr(orchestrator.delay_repair, "repairable_jobs", unexpected)
    monkeypatch.setattr(orchestrator.solver, "propose", unexpected)
    run, candidate = _run(current, max_moves=5, max_repairs=5, solver_enabled=True)
    assert paths == ["repair", "repair_redispatch", "FINAL"]
    assert [s.name for s in run.stages] == paths[:2]
    receipt = candidate.receipt
    assert receipt["search_ms"] == receipt["max_moves"] == receipt["moves"] == 0
    assert not receipt["accepted_moves"]
    assert "repair_hints" in receipt["paths_used"]
    assert {"delay_repair", "neighborhoods"}.isdisjoint(receipt["paths_used"])
    assert receipt["solver"]["status"] == "DISABLED"


def test_repair_respects_commitments_first(tmp_path, monkeypatch):
    soi = "DEMO-1301-FGI"
    current = _cut(tmp_path, change=_withdraw(soi))
    affected = next(a for a in current[2].plan.assignments if a.soi == soi)
    keep = Decoder._keep
    visits = []

    def trace(self, phase, hint, bounds, assignment_id):
        protected = {d.incumbent_assignment_id for d in self.defended.values()}
        outcomes = {
            r.incumbent_assignment_id: r
            for r in self.result.commitment_results
            if r.incumbent_assignment_id in protected
        }
        assert protected and protected == outcomes.keys()
        assert all(
            r.day_offset < 3 and (r.attempt1 == "OK" or r.attempt2 == "OK") for r in outcomes.values()
        )
        changed = outcomes[affected.assignment_id]
        assert changed.outcome == "CREW_CHANGED" and changed.attempt2 == "OK"
        assert changed.attempt1.startswith("NOT_POOL_MEMBER")
        assert hint.day_offset >= 3 and hint.incumbent_assignment_id not in protected
        visits.append(phase.id)
        return keep(self, phase, hint, bounds, assignment_id)

    monkeypatch.setattr(Decoder, "_keep", trace)
    _, candidate = _run(current)
    assert sorted(visits) == sorted(list(current[3]) * 2)
    assert {r.incumbent_assignment_id for r in candidate.commitment_results} == {
        row.assignment_id for row in current[2].plan.assignments
    }


@pytest.mark.parametrize(
    "purpose,requested,ran,reason",
    [
        ("FORECAST", "auto", "REPAIR", "AUTO_REPAIR"),
        ("FORECAST", "full", "FULL_SOLVE", "REQUESTED_FULL"),
        ("FORECAST", "repair", "REPAIR", "REQUESTED_REPAIR"),
        ("EXECUTABLE", "repair", "FULL_SOLVE", "REPAIR_NO_INCUMBENT"),
    ],
)
def test_worker_saves_verified_planning_decision_without_changing_head(
    current, purpose, requested, ran, reason
):
    services, ctx, defense, _ = current
    snap = ctx.snapshot
    repos = services.repositories
    before = repos.heads(snap.scope)
    command = [
        sys.executable,
        "-m",
        "focus.cli",
        "schedule",
        "--source-run",
        snap.source_run_id,
        "--policy",
        snap.policy_id,
        "--purpose",
        purpose,
        "--planning",
        requested,
        "--max-moves",
        "0",
        "--budget-seconds",
        "30",
        "--solver",
        "off",
    ]
    env = dict(os.environ, FOCUS_ROLE="app", FOCUS_RUNTIME_DIR=str(services.settings.runtime_dir))
    proc = subprocess.run(command, env=env, capture_output=True, timeout=60, check=False)
    assert proc.returncode == 0, (proc.stdout[:160], proc.stderr[:80])
    result = strict_loads(proc.stdout)
    assert result["status"] == "ok" and result["mode"] == ran
    assert result["incumbent_id"] == (defense.plan.id if purpose == "FORECAST" else None)
    info = result["planning"]
    assert (info["requested"], info["ran"], info["reason"]) == (requested, ran, reason)
    assert "drift" not in info
    raw = repos.plans.read_candidate(snap.scope, result["candidate_id"])
    saved = strict_loads(raw)
    assert saved["mode"] == ran and saved["purpose"] == purpose
    assert info == saved["receipt"]["planning"] == saved["receipt"]["baseline_comparison"]["planning"]
    assert saved["receipt"]["worker_run_id"] == result["worker_run_id"]
    assert saved["receipt"]["created_at"] == result["created_at"]
    assert datetime.fromisoformat(result["created_at"]) >= snap.cutoff
    assert saved["aircraft_outcomes"] == result["aircraft_outcomes"]
    final = repos.plans.validation(snap.scope, result["validation"]["id"])
    assert final.kind == "FINAL" and final.valid and not final.required_skips and not final.violations
    assert final.candidate_id == result["candidate_id"] == "CND-" + final.plan_sha
    assert result["path_validations"]
    for entry in result["path_validations"]:
        path = repos.plans.validation(snap.scope, entry["validation_id"])
        assert path.kind == "PATH" and path.valid and not path.required_skips
        assert path.candidate_id == entry["candidate_id"]
    assert repos.heads(snap.scope) == before


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "PATH"},
        {"snapshot_sha": "0" * 64},
        {"policy_sha": "0" * 64},
        {"stage_id": "STG-" + "0" * 64},
    ],
)
def test_wrong_lineage_cannot_authorize_repair(current, monkeypatch, bad):
    validate = orchestrator.validate

    def mismatched(snapshot, policy, candidate, **kwargs):
        check = validate(snapshot, policy, candidate, **kwargs)
        if kwargs["kind"] == "FINAL" and candidate.mode == "REPAIR":
            return replace(check, **bad)
        return check

    monkeypatch.setattr(orchestrator, "validate", mismatched)
    _, candidate = _run(current)
    info = candidate.receipt["planning"]
    assert candidate.mode == "FULL_SOLVE" and info["reason"] == "REPAIR_INVALID"
    assert info["repair_rejection"]["code"] == "VALIDATION_COVERAGE_MISMATCH"
    assert info["prior_attempt_ms"] >= info["repair_rejection"]["elapsed_ms"]


def test_an_invalid_repair_cannot_contribute_to_drift(ahead, monkeypatch):
    validate = orchestrator.validate
    finals = []

    def mismatched(snapshot, policy, candidate, **kwargs):
        check = validate(snapshot, policy, candidate, **kwargs)
        if kwargs["kind"] == "FINAL":
            finals.append(candidate.mode)
            if candidate.mode == "REPAIR":
                return replace(check, kind="PATH")
        return check

    monkeypatch.setattr(orchestrator, "validate", mismatched)
    _, candidate = _run(ahead[0], "auto")
    info = candidate.receipt["planning"]
    assert finals == ["REPAIR", "FULL_SOLVE"]
    assert "drift" not in info
    assert info["reason"] == "FULL_SOLVE_SHIFT"
    assert info["repair_rejection"]["code"] == "VALIDATION_COVERAGE_MISMATCH"
    assert info["prior_attempt_ms"] >= info["repair_rejection"]["elapsed_ms"]
