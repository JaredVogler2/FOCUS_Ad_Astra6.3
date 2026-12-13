"""S18. Every verdict binds an independent proof to the exact applicable path."""

import os
import subprocess
import sys
from dataclasses import replace
from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.engine.max.optimizer import orchestrator
from focus.engine.model import EngineContext
from focus.engine.schedule_cli import _launch
from focus.validation.input import ValidationInput
from focus.validation.plan import GATE_CHECKS, REQUIRED_CHECKS, validate, validate_stored
from tests.integration.validator_cases import change, prepare


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    services, cut = prepare(tmp_path_factory.mktemp("coverage"))
    run, plan, receipt = orchestrator.solve(
        EngineContext.from_snapshot(cut, "EXECUTABLE"), max_moves=0, max_repairs=0, solver_enabled=False
    )
    assert receipt.valid, receipt
    return services, cut, run, plan, receipt


def test_gate_checks_exclude_only_e_commitment(demo):
    _, _, run, _, receipt = demo
    assert set(REQUIRED_CHECKS) == {f"V{i}" for i in range(1, 10)} | {
        "E_INVENTORY",
        "E_LINEAGE",
        "E_CS",
        "E_ECONOMICS",
        "E_COMMITMENT",
        "E_CAPABILITY",
    }
    assert set(GATE_CHECKS) == set(REQUIRED_CHECKS) - {"E_COMMITMENT"}
    assert set(receipt.coverage) == set(REQUIRED_CHECKS)
    assert run.retained
    for _, proof in run.retained:
        assert set(proof.coverage) == set(GATE_CHECKS) and proof.kind == "PATH" and proof.valid


def test_coverage_nonzero_on_the_demo(demo):
    _, cut, _, plan, receipt = demo
    assert receipt.check_counts["E_INVENTORY"] == len(cut.census.jobs)
    assert receipt.check_counts["E_ECONOMICS"] == len(cut.census.lines)
    assert receipt.check_counts["V1"] == len(plan.assignments)
    assert all(
        receipt.coverage[k].status == "CHECKED" and receipt.check_counts[k] > 0 for k in GATE_CHECKS
    )
    assert (
        receipt.coverage["E_COMMITMENT"].status == "VACUOUS" and receipt.coverage["E_COMMITMENT"].reason
    )


def test_modes_and_retained_search_candidates_cannot_be_relabelled(demo):
    _, cut, run, plan, _ = demo
    path, _ = run.retained[0]
    assert plan.mode == "FULL_SOLVE"
    for broken, code in (
        (change(plan, mode="REPAIR"), "MODE_MISMATCH"),
        (change(plan, receipt={**plan.receipt, "planning": {"ran": "REPAIR"}}), "MODE_MISMATCH"),
        (path, "PATH_NOT_PUBLISHABLE"),
    ):
        proof = validate(cut, cut.policy, broken)
        assert not proof.valid and not proof.required_skips
        assert ("E_LINEAGE", code) in {(v.check, v.code) for v in proof.violations}


def test_receipt_bytes_are_deterministic(demo):
    _, cut, _, plan, receipt = demo
    diagnostics = {}
    again = validate(cut, cut.policy, plan, diagnostics=diagnostics)
    assert canonical_bytes(again) == canonical_bytes(receipt)
    assert all(v >= 0 for v in diagnostics.values())
    assert "hash_plan" in diagnostics and "E_ECONOMICS" in diagnostics
    assert set("+".join(diagnostics).split("+")) >= set(REQUIRED_CHECKS)


def test_snapshot_hash_mismatch_skips_everything(demo):
    _, cut, _, plan, _ = demo
    payload = replace(cut.payload, raw=cut.payload.raw + b" ")
    object.__setattr__(payload, "content_sha", cut.content_sha)
    receipt = validate(replace(cut, payload=payload), cut.policy, plan)
    assert not receipt.valid and receipt.required_skips == len(REQUIRED_CHECKS) - 1
    assert {v.code for v in receipt.violations} == {"SNAPSHOT_HASH_MISMATCH"}


def test_validator_exception_is_invalid(demo, monkeypatch):
    _, cut, _, plan, _ = demo

    def failure(*_args):
        raise RuntimeError("do not include private row values")

    monkeypatch.setattr("focus.validation.capability.check_cs", failure)
    receipt = validate(cut, cut.policy, plan, required=())
    assert receipt.required_skips == 1 and not receipt.violations and not receipt.valid
    assert receipt.coverage["E_CS"].reason == "RuntimeError"
    assert b"private row" not in canonical_bytes(receipt)


def test_validation_input_built_once_per_run(demo, monkeypatch):
    _, cut, _, _, _ = demo
    calls = []
    build = ValidationInput.build

    def count(*args):
        calls.append(args[0].id)
        return build(*args)

    monkeypatch.setattr(ValidationInput, "build", staticmethod(count))
    run, _, receipt = orchestrator.solve(
        EngineContext.from_snapshot(cut, "EXECUTABLE"),
        max_moves=20,
        budget_seconds=60,
        max_repairs=0,
        solver_enabled=False,
    )
    assert calls == [cut.id] and receipt.valid and run.validated >= 20


def test_validator_never_imports_engine():
    code = """
import importlib,pkgutil,sys
import focus.validation
for row in pkgutil.walk_packages(focus.validation.__path__,"focus.validation."):
    importlib.import_module(row.name)
assert not [name for name in sys.modules if name.startswith("focus.engine")]
"""
    subprocess.run([sys.executable, "-c", code], check=True, cwd=Path(__file__).resolve().parents[2])


def _options(snapshot):
    return {
        "purpose": "EXECUTABLE",
        "source_run": snapshot.source_run_id,
        "planning": "auto",
        "max_moves": 0,
        "solver_enabled": False,
    }


def test_failed_final_persists_evidence_before_fallback(tmp_path, monkeypatch):
    services, prior, cut = import_module("evidence.17.previous_shift").prepare(
        tmp_path, purpose="EXECUTABLE"
    )
    build = orchestrator.build_candidate

    def damaged(*args, **kwargs):
        plan = build(*args, **kwargs)
        if plan.mode == "REPAIR":
            i = next(n for n, a in enumerate(plan.assignments) if len(a.crew) > 1)
            row = plan.assignments[i]
            return change(
                plan,
                assignments=(
                    *plan.assignments[:i],
                    replace(row, crew=row.crew[:-1]),
                    *plan.assignments[i + 1 :],
                ),
            )
        return plan

    monkeypatch.setattr(orchestrator, "build_candidate", damaged)
    result = _launch(services, _options(cut))
    assert result["status"] == "ok" and result["planning"]["reason"] == "REPAIR_INVALID"
    (entry,) = result["planning"]["repair_rejection"]["rejections"]
    failed = services.repositories.plans.validation(cut.scope, entry["validation_id"])
    assert failed.kind == "FINAL" and not failed.valid and failed.candidate_id != result["candidate_id"]
    assert "CREW_SIZE_MISMATCH" in {v.code for v in failed.violations}
    assert services.repositories.plans.head(cut.scope, prior.purpose).plan_id == prior.id
    assert validate_stored(services, failed.candidate_id)[1] == failed


def test_recheck_against_scoped_store_and_cli(demo):
    services, cut, _, _, _ = demo
    result = _launch(services, _options(cut))
    assert result["status"] == "ok", result
    plan, proof, reason = validate_stored(services, result["candidate_id"])
    assert proof == result["validation"] and proof.valid and reason is None
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "FOCUS_ROLE": "app", "FOCUS_RUNTIME_DIR": str(services.settings.runtime_dir)}
    args = ["--candidate", plan.id, "--all-required"]
    first = subprocess.run(
        [sys.executable, "-m", "focus.cli", "validate", *args],
        cwd=root,
        env=env,
        capture_output=True,
        check=True,
    )
    second = subprocess.run(
        [sys.executable, "tools/validate_plan.py", *args],
        cwd=root,
        env=env,
        capture_output=True,
        check=True,
    )
    assert first.stdout == second.stdout and strict_loads(first.stdout)["id"] == proof.id
    deny = subprocess.run(
        [sys.executable, "tools/validate_plan.py", *args],
        cwd=root,
        env={**env, "FOCUS_ROLE": "web"},
        capture_output=True,
        check=False,
    )
    assert deny.returncode != 0 and strict_loads(deny.stdout)["code"] == "APP_ROLE_REQUIRED"


def test_scoped_snapshot_verified_once_before_rebuild(demo, monkeypatch):
    from focus.data.plan_store import Plans
    from focus.data.snapshot_store import Snapshots
    from focus.data.sql import SqlError
    from focus.validation.stored import load_cut

    services, cut, *_ = demo
    plans = services.repositories.plans
    store = Snapshots(plans.store)
    calls = []
    inflate = Snapshots._inflate

    def count(self, state, digest):
        calls.append(digest)
        return inflate(self, state, digest)

    monkeypatch.setattr(Snapshots, "_inflate", count)
    monkeypatch.setattr(Plans, "read_snapshot", lambda *_: pytest.fail("redundant read"))
    for scope in ("", "foreign", cut.scope.swapcase()):
        assert scope != cut.scope
        with pytest.raises(SqlError, match="SNAPSHOT_NOT_FOUND"):
            store.get_scoped(scope, cut.id)
    assert calls == []
    rebuilt = load_cut(services, cut.id, "EXECUTABLE")
    assert rebuilt.snapshot.payload.raw == cut.payload.raw
    assert calls == [cut.content_sha]
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        Snapshots(plans.store, max_payload_bytes=10).get_scoped(cut.scope, cut.id)
