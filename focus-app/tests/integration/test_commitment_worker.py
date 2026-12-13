"""Accepted fixture plans through a fresh CLI, including mutable head vs sealed cut."""

import os
import subprocess
import sys
from dataclasses import replace
from importlib import import_module

import pytest

from focus.codec import strict_loads
from focus.data.snapshot_builder import rebuild_from_run
from focus.engine.commitments import defended_tasks, record_accepted_incumbent
from focus.engine.max.optimizer.orchestrator import MaxOptimizer, SchedulingError
from focus.engine.model import EngineContext
from focus.ids import digest_id


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    root = tmp_path_factory.mktemp("previous_shift")
    services, prior, snap = import_module("evidence.16.previous_shift").prepare(root)
    return root, services, prior, snap


def _schedule(root, snap, purpose):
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
        "--budget-seconds",
        "30",
        "--max-moves",
        "3",
        "--solver",
        "off",
    ]
    env = dict(os.environ, FOCUS_ROLE="app", FOCUS_RUNTIME_DIR=str(root))
    proc = subprocess.run(command, check=False, env=env, capture_output=True, timeout=60)
    assert proc.returncode == 0, (proc.stdout[:120], proc.stderr[:80])
    return strict_loads(proc.stdout)


def test_fresh_cli_retains_each_assignment_and_protects_the_accepted_head(example):
    root, services, previous, snap = example
    repos = services.repositories
    before = repos.heads(snap.scope)
    current = before.executable.plan_id
    assert before.forecast is None
    assert current == snap.sections["incumbent"]["EXECUTABLE"]
    result = _schedule(root, snap, "EXECUTABLE")
    assert result["incumbent_id"] == current
    info = result["incumbent"]
    assert info["head_at_admission"] == info["head_at_schedule"] == current
    assert info["status"] == "LOADED" and not info["head_moved"]
    assert info["outcomes"] == {
        "KEPT": 3,
        "CREW_CHANGED": 1,
        "UNSAFE": 1,
        "MERGED": 1,
        "OUT_OF_HORIZON": 1,
    }
    assert len(previous.assignments) == info["assignments_considered"] == 7
    candidate = strict_loads(repos.plans.read_candidate(snap.scope, result["candidate_id"]))
    outcomes = result["commitment_results"]
    assert candidate["commitment_results"] == outcomes
    assert len(outcomes) == len(previous.assignments)
    assert {o["incumbent_assignment_id"] for o in outcomes} == {
        a.assignment_id for a in previous.assignments
    }
    assert all(o["attempt1"] and o["attempt2"] and o["reason"] for o in outcomes)
    assert result["validation"]["valid"] and not result["validation"]["required_skips"]
    assert "commitment_defense" in result["paths_used"]
    for saved in result["path_validations"]:
        path = strict_loads(repos.plans.read_candidate(snap.scope, saved["candidate_id"]))
        assert path["receipt"]["incumbent_id"] == current
        assert len(path["commitment_results"]) == len(outcomes)
    forecast = _schedule(root, snap, "FORECAST")
    assert forecast["incumbent"]["status"] == "NO_INCUMBENT"
    assert forecast["commitment_results"] == []
    assert repos.heads(snap.scope) == before


def test_missing_commitment_result_is_not_a_cost_saving(example):
    _, services, _, snap = example
    ctx = EngineContext.from_snapshot(snap)
    defense = defended_tasks(services, ctx)
    optimizer = MaxOptimizer(ctx, defense=defense, max_moves=0)
    result = optimizer.run().best.decode
    result.commitment_results.pop()
    with pytest.raises(SchedulingError, match="COMMITMENT_RESULT_MISSING"):
        optimizer.evaluate(result)


def test_moved_head_changes_the_defense_and_preserves_snapshot_bytes(tmp_path):
    services, previous, snap = import_module("evidence.16.previous_shift").prepare(tmp_path)
    changed = replace(
        previous,
        id=digest_id("PLN", "revised"),
        assignments=previous.assignments[:1],
        positions=previous.positions[:1],
    )
    active = record_accepted_incumbent(services, changed)
    source = services.repositories.sources
    replay = rebuild_from_run(
        snap.source_run_id,
        source,
        snap.policy,
        source.read_evidence(snap.source_run_id).code_ref,
        settings=services.settings,
        policy_set=services.policies,
    )
    assert replay.payload.raw == snap.payload.raw
    result = _schedule(tmp_path, replay, "EXECUTABLE")
    assert result["incumbent"]["head_at_admission"] == snap.sections["incumbent"]["EXECUTABLE"]
    assert result["incumbent"]["head_at_schedule"] == result["incumbent_id"] == active
    assert "HEAD_MOVED_SINCE_ADMISSION" in result["warnings"]
    assert [o["incumbent_assignment_id"] for o in result["commitment_results"]] == [
        changed.assignments[0].assignment_id
    ]
