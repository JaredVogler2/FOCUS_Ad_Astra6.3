"""Independent reconciliation of source, signed plans, goals and dispatch outcomes."""

from __future__ import annotations

from base64 import b64decode
from collections import Counter
from importlib import import_module

from focus.codec import canonical_bytes, content_sha256
from focus.data.dispatch_store import DispatchStore
from focus.data.publication_projections import _sql_header
from focus.data.publication_store import accepted_plan, find_stage
from focus.engine.model import EngineContext
from focus.publication import signing
from focus.publication.goals import freeze_document
from focus.publication.service import _signed_input
from focus.simulation.position_trial import _economics
from focus.validation.dispatch import DISPATCH_CHECKS
from focus.validation.plan import ARTIFACT_CHECKS, REQUIRED_CHECKS
from focus.validation.stored import load_cut

from .replica import LINES, PROFILE, base

JOBS = LINES * (PROFILE.baseline_tasks + PROFILE.rework_tasks)


def _authenticated(signer, signed):
    scope = signer.settings.scope_key
    plans = signer.repositories.plans
    pid = signed["plan_id"]
    plan = accepted_plan(plans, scope, pid)
    stage = find_stage(plans, scope, stage_id=plan.stage_id)
    doc, envelope = _signed_input(signer, stage)
    key = signing.KeyProvider(signer.settings, signer.policies.planning).get()
    assert signing.verify(envelope, b64decode(plan.signature, validate=True), key)
    header = _header(plans.store, scope, pid)
    assert header.key_id == key.key_id == header.display_key
    assert header.check(signed["row_counts"], plan.projection_manifest_sha)
    assert signing.verify(signing.display_envelope(pid, signed["manifest_sha"]), header.signature, key)
    assert plan.content_sha == signed["content_sha"]
    return doc, plan


def _header(store, scope, pid):
    with store.transaction() as cur:
        return _sql_header(cur, store, scope, pid)


def _checks(app, source, solved, validated, staged):
    scope = app.settings.scope_key
    result = {}
    for phase, kind, identity in (
        ("candidate", "FINAL", solved["validation"]["id"]),
        ("serialized", "FINAL", validated["validation_id"]),
        ("detached", "DETACHED", validated["detached_validation_id"]),
        ("readback", "READBACK", staged["readback_validation_id"]),
    ):
        proof = app.repositories.plans.validation(scope, identity)
        assert proof.kind == kind and proof.snapshot_sha == source["snapshot_sha"]
        assert proof.stage_id == (staged["stage_id"] if kind == "READBACK" else None)
        groups = REQUIRED_CHECKS if phase == "candidate" else ARTIFACT_CHECKS
        if phase != "candidate":
            assert proof.content_sha == staged["content_sha"]
        check = base.checks.check(proof, groups, solved["candidate_id"])
        result[phase] = dict(check, counts=proof.check_counts)
    return result


def _dispatch(app, report, checks):
    scope = app.settings.scope_key
    plans = app.repositories.plans
    store = DispatchStore(plans.store, scope)
    counts = Counter()
    denied = 0
    for row in checks:
        check, repair = store.read(row["id"])
        assert check.assignment_id == row["assignment_id"] and check.validation_persisted
        assert check.plan_id == report["executable_plan_id"]
        assert check.source_run_id == report["source_run_id"]
        proof = plans.validation(scope, check.validation_id)
        assert proof.kind == "DISPATCH" and not proof.required_skips
        assert set(proof.coverage) == set(DISPATCH_CHECKS)
        assert check.allowed == row["allowed"] and (repair is None) == check.allowed
        if check.allowed:
            assert proof.valid and not proof.violations
        else:
            assert repair.id == check.repair_request_id
            denied += 1
            counts.update(check.reasons)
    assert 0 < denied < len(checks)
    return {
        "checked": len(checks),
        "permitted": len(checks) - denied,
        "refused": denied,
        "reasons": counts,
        "required_skips": 0,
        "persisted_checks_sha": content_sha256(checks),
    }


def verify(roles, report, receipts, checks, progress):
    app, signer = roles["app"], roles["signer"]
    scope = report["scope"]
    source = receipts["acquire_admit"]
    assert source["census"]["lines"] == LINES
    assert source["datasets"]["master_task_list"]["rows"] == source["census"]["rows"] == JOBS
    assert not source["census"]["duplicate_rows"]
    assert all(r["status"] in ("ROWS", "CERTIFIED_EMPTY") for r in source["datasets"].values())
    assert set(report["projection_status"].values()) == {"READ_MODEL_VERIFIED"}
    snap = load_cut(app, source["snapshot_id"], "EXECUTABLE").snapshot
    results = {"source": source, "dispatch": _dispatch(app, report, checks)}
    for purpose in ("EXECUTABLE", "FORECAST"):
        suffix = purpose.lower()
        solved = receipts["schedule_" + suffix]
        pre = receipts["validate_" + suffix]
        stage = receipts["stage_readback_" + suffix]
        signed = receipts["sign_accept_" + suffix]
        project = receipts["project_" + suffix]
        assert solved["jobs"] == JOBS and solved["snapshot_id"] == source["snapshot_id"]
        assert solved["source_run_id"] == source["source_run_id"]
        assert pre["candidate_id"] == stage["candidate_id"] == solved["candidate_id"]
        assert pre["content_sha"] == stage["content_sha"] == signed["content_sha"]
        assert project["verified"] and project["rehashed_sha"] == signed["manifest_sha"]
        assert project["plan_id"] == signed["plan_id"] == report[suffix + "_plan_id"]
        assert signed["head_version"] == 1 and signed["current"] and not signed["late"]
        assert app.repositories.plans.head(scope, purpose).plan_id == signed["plan_id"]
        counts = signed["row_counts"]
        assert counts["PlanAssignment"] == solved["assignments"] > 0
        assert counts["PlanDuty"] == solved["duties"] > 0
        assert counts["PlanCrewMember"] >= counts["PlanAssignment"]
        assert counts["PlanJobDisposition"] == sum(solved["dispositions"].values()) == JOBS
        assert counts["PlanAircraftOutcome"] == solved["objective"]["aircraft"] == LINES
        doc, plan = _authenticated(signer, signed)
        assert plan.purpose == purpose and doc["plan"].id == solved["candidate_id"]
        results[suffix] = {
            "checks": _checks(app, source, solved, pre, stage),
            "solved": solved,
            "signed": signed,
            "verified_projection": project,
            "plan_and_display_hmac_verified": True,
        }
        if purpose == "EXECUTABLE":
            goals = freeze_document(doc, plan.id, plan.accepted_at, signer.policies.grading)
            assert len(goals) == signed["goals"] > 0
            assert sum(len(g.units) for g in goals) == signed["units"] > 0
            for goal in goals:
                original = app.repositories.plans.goal(scope, goal.id)
                assert canonical_bytes(original) == canonical_bytes(goal)
            results["frozen_goals_sha"] = content_sha256(goals)
            ctx = EngineContext.from_snapshot(snap, purpose)
            audit = import_module("evidence.20.dynamic.checks").audit
            results["dynamic"] = audit(snap, ctx, doc["plan"], PROFILE, progress)
        else:
            assert not signed["goals"] and not signed["units"]
            assert signed["delivery_observations"] == LINES
            results["forecast_economics"] = _economics(snap, doc["plan"])
        base.progress("reconciled", purpose)
    return results
