"""Accepted fixture handoff for repair. Candidate metadata never selects a head."""

import os
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timedelta
from importlib import import_module
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from focus.codec import strict_loads
from focus.engine.commitments import (
    defended_tasks,
    incumbent_from_candidate,
    repair_hints,
)
from focus.engine.max.optimizer.orchestrator import SchedulingError, plan
from focus.engine.max.optimizer.planning import target_shift
from focus.engine.model import EngineContext
from focus.ids import require_id
from focus.runtime import build_services
from focus.timebase import to_minute

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module", params=["EXECUTABLE", "FORECAST"])
def pair(tmp_path_factory, request):
    path = tmp_path_factory.mktemp("prior")
    return import_module("evidence.17.previous_shift").trial(path, request.param)


def test_prior_assignment_artifact_covers_every_segment_including_qa_and_midnight(pair):
    ctx = EngineContext.from_snapshot(pair.previous_cut, pair.candidate.purpose)
    draft = incumbent_from_candidate(ctx, pair.candidate)
    assert draft.id == ""
    assert replace(draft, id=pair.prior.id) == pair.prior
    assert draft.origin == "FIXTURE" and draft.namespace == "fixture-demo"
    assert draft.previous_cutoff == pair.previous_cut.cutoff < pair.cut.cutoff
    assert len(draft.assignments) == len(pair.candidate.assignments) == len(draft.positions)
    assert any(a.segment > 1 for a in pair.candidate.assignments)
    assert any(a.phase_kind == "IP_QA" for a in draft.assignments)
    assert any(a.shift == 3 and a.start_local == "00:00" for a in draft.assignments)
    zone = ZoneInfo(ctx.shift_policy.timezone)
    for row, item, remaining in zip(
        draft.assignments, pair.candidate.assignments, draft.positions, strict=True
    ):
        key = item.phase
        assert row.assignment_id == item.id
        assert (row.line, row.soi, row.phase_kind, row.ordinal) == (
            key.job.line,
            key.job.native_id,
            key.kind,
            key.ordinal,
        )
        local = item.start.astimezone(zone)
        assert row.start_utc_minute == to_minute(item.start)
        assert row.start_local == local.strftime("%H:%M")
        assert (row.day, row.shift) == (item.pool.shift_date, item.pool.shift_number)
        if row.shift == 3 and row.start_local == "00:00":
            assert row.day + timedelta(days=1) == local.date()
        assert row.crew == tuple(member.person.native_id for member in item.crew)
        nodes = ctx.job_phases[key.job.id]
        index = next(i for i, p in enumerate(nodes) if p.id == key.id)
        assert remaining == sum(p.elapsed_minutes for p in nodes[index:] if p.kind == "WORK")
    virtual = any(person.startswith("VIRTUAL-") for row in draft.assignments for person in row.crew)
    assert virtual == (draft.purpose == "FORECAST")


def test_full_prior_slots_fit_across_distinct_admitted_cuts(pair):
    prior, fresh = pair.prior, pair.cut
    assert pair.previous_cut.source_run_id != fresh.source_run_id
    assert pair.previous_cut.sections["incumbent"][prior.purpose] is None
    assert fresh.sections["incumbent"][prior.purpose] == prior.id
    assert not fresh.sections["workforce"].attendance
    assert target_shift(fresh.cutoff, fresh.policy).number == 2
    require_id(prior.id, "PLN")
    ctx = EngineContext.from_snapshot(fresh, prior.purpose)
    services = build_services(pair.services.settings)
    defense = defended_tasks(services, ctx)
    assert defense.status == "LOADED" and not defense.head_moved
    assert defense.plan == prior and defense.head_id == defense.incumbent_id == prior.id
    hints = repair_hints(ctx, defense.plan, defense.defended)
    assert hints and defense.defended and not hints.keys() & defense.defended.keys()
    assignments = {item.id: item for item in pair.candidate.assignments}
    assert set(assignments) == (
        {row.incumbent_assignment_id for row in defense.other_results}
        | {task.incumbent_assignment_id for task in defense.defended.values()}
    )
    for task in (*defense.defended.values(), *hints.values()):
        item = assignments[task.incumbent_assignment_id]
        assert task.phase_id == item.phase.id
        assert task.start == to_minute(item.start)
        assert task.shift_id == item.shift_id
        assert task.crew == tuple(seat.person.id for seat in item.crew)
    assert {r.outcome for r in defense.other_results} == {"MERGED", "OUT_OF_HORIZON"}
    with pytest.raises(ValueError, match="INCUMBENT_CANDIDATE_MISMATCH"):
        incumbent_from_candidate(ctx, pair.candidate)


def test_candidate_cannot_supply_or_authorize_a_defense(pair):
    other = "FORECAST" if pair.prior.purpose == "EXECUTABLE" else "EXECUTABLE"
    ctx = EngineContext.from_snapshot(pair.cut, other)
    services = build_services(pair.services.settings)
    before = services.repositories.heads(pair.cut.scope)
    assert defended_tasks(services, ctx).status == "NO_INCUMBENT"
    fresh, check, decision = plan(
        ctx, services, requested_mode="repair", solver_enabled=False, max_moves=0
    )
    assert check.valid and decision.reason == "REPAIR_NO_INCUMBENT"
    unaccepted = incumbent_from_candidate(ctx, fresh)
    assert unaccepted.assignments and not unaccepted.id
    with pytest.raises(SchedulingError, match="UNTRUSTED_PLANNING_INPUT"):
        plan(ctx, services, requested_mode="repair", incumbent_id=fresh.id)
    assert services.repositories.heads(pair.cut.scope) == before
    assert defended_tasks(build_services(pair.services.settings), ctx).status == "NO_INCUMBENT"
    with pytest.raises(ValueError, match="INCUMBENT_CANDIDATE_MISMATCH"):
        incumbent_from_candidate(EngineContext.from_snapshot(pair.cut, pair.prior.purpose), fresh)


def _command(root, *args):
    proc = subprocess.run(
        [sys.executable, "-m", *args],
        cwd=ROOT,
        capture_output=True,
        check=True,
        timeout=60,
        env={"PATH": os.environ["PATH"], "FOCUS_RUNTIME_DIR": str(root), "FOCUS_ROLE": "app"},
    )
    return strict_loads(proc.stdout)


def test_next_worker_loads_prior_forecast_and_preserves_the_head(tmp_path):
    seed = _command(tmp_path, "evidence.17.previous_shift", str(tmp_path), "--purpose", "FORECAST")
    assert seed["synthetic"] and seed["hints"] > 0
    assert datetime.fromisoformat(seed["previous_accepted_at"]) < datetime.fromisoformat(seed["cutoff"])
    assert seed["previous_source_run"] != seed["source_run"]
    params = (
        "focus.cli",
        "schedule",
        "--source-run",
        seed["source_run"],
        "--policy",
        seed["policy"],
        "--purpose",
        "FORECAST",
        "--planning",
        "repair",
        "--solver",
        "off",
        "--max-moves",
        "0",
    )
    first = _command(tmp_path, *params)
    second = _command(tmp_path, *params)
    assert first["decision_digest"] == second["decision_digest"]
    assert first["candidate_id"] != second["candidate_id"]
    for result in (first, second):
        assert result["status"] == "ok" and result["stop_reason"] == "REPAIR"
        assert result["planning"]["kept"] == seed["hints"]
        assert result["incumbent"]["head_at_schedule"] == seed["accepted"]
        assert result["incumbent"]["head_at_admission"] == seed["accepted"]
        assert not result["incumbent"]["head_moved"]
        assert result["incumbent"]["assignments_considered"] == seed["assignments"]
        assert result["validation"]["valid"] and not result["validation"]["required_skips"]
        assert not result["validation"]["violations"]
