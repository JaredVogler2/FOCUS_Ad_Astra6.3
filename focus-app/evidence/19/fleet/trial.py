"""Measure synthetic 50-aircraft publication on the Stage 18 relief case."""

from __future__ import annotations

import subprocess
import sys
from base64 import b64decode
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import datetime, timedelta
from importlib import import_module
from itertools import pairwise
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from types import SimpleNamespace
from unittest.mock import patch

from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.dispatch_store import DispatchStore
from focus.data.publication_store import accepted_plan
from focus.data.runtime_store import RuntimeRepositories
from focus.engine.schedule_cli import _launch
from focus.publication import signing
from focus.publication.dispatch import worker_dispatch_check
from focus.publication.goals import freeze_document
from focus.publication.serializer import read_document
from focus.publication.service import Publisher, prepare_publication
from focus.runtime import build_services
from focus.validation.plan import ARTIFACT_CHECKS, REQUIRED_CHECKS
from tests.integration.test_dispatch_accepted import _request
from tests.integration.test_publication_service import role
from tests.integration.test_publication_web import _manifest

base = import_module("evidence.17.fleet.trial")
relief = import_module("evidence.17.fleet.contingency")


def measure(timings, name, fn, *args, **kwargs):
    started, cpu = perf_counter_ns(), process_time_ns()
    result = fn(*args, **kwargs)
    timings[name] = {
        "wall_ms": (perf_counter_ns() - started) // 1_000_000,
        "cpu_ms": (process_time_ns() - cpu) // 1_000_000,
        "peak_kib": getrusage(RUSAGE_SELF).ru_maxrss,
    }
    print(name, timings[name]["wall_ms"], file=sys.stderr, flush=True)
    return result


def check(receipt, required, candidate):
    assert receipt.valid and not receipt.violations and not receipt.required_skips
    assert receipt.candidate_id == candidate and set(receipt.coverage) == set(required)
    assert all(
        c.required and (c.status == "CHECKED" or (c.status == "VACUOUS" and c.reason))
        for c in receipt.coverage.values()
    )
    return {
        "id": receipt.id,
        "groups": len(receipt.coverage),
        "violations": len(receipt.violations),
        "required_skips": receipt.required_skips,
        "vacuous": {name: c.reason for name, c in receipt.coverage.items() if c.status == "VACUOUS"},
    }


def verify(app, snap, transfer, done, prior_count):
    plans = app.repositories.plans
    scope = snap.scope
    manifest = _manifest(app, done)
    raw = plans.read_stage(scope, done.stage_id)
    assert raw == transfer.raw
    doc = read_document(raw)
    plan = doc["plan"]
    assert plan.id == done.candidate_id and plan.snapshot_id == snap.id
    assert doc["prior_plan_id"] == snap.sections["incumbent"][plan.purpose]
    assert doc["prior_plan_id"] == plan.receipt["incumbent"]["head_at_schedule"]
    assert len(plan.commitment_results) == prior_count == done.counts["CommitmentResult"]
    assert plans.head(scope, plan.purpose).plan_id == done.plan_id
    accepted = accepted_plan(plans, scope, done.plan_id)
    key = signing.KeyProvider(role(app, "signer").settings, app.policies.planning).get()
    bound = transfer.expected
    envelope = signing.plan_envelope(
        scope, plan.purpose, bound.source_sha, bound.policy_sha, bound.content_sha
    )
    assert signing.verify(envelope, b64decode(accepted.signature, validate=True), key)
    checks = {}
    for kind, ident in (
        ("FINAL", done.validation_id),
        ("DETACHED", done.detached_validation_id),
        ("READBACK", done.readback_validation_id),
    ):
        proof = plans.validation(scope, ident)
        assert proof.kind == kind and proof.content_sha == bound.content_sha
        assert proof.stage_id == (done.stage_id if kind == "READBACK" else None)
        assert proof.coverage["E_COMMITMENT"].items == prior_count
        checks[kind] = check(proof, ARTIFACT_CHECKS, plan.id)
    state = plans.store.get("publication:" + scope)
    goals = (
        freeze_document(doc, done.plan_id, done.accepted_at, app.policies.grading)
        if plan.purpose == "EXECUTABLE"
        else ()
    )
    assert len(goals) == done.goals and sum(len(g.units) for g in goals) == done.units
    assert state["goals_sha"][done.plan_id] == content_sha256(goals)
    assert all(canonical_bytes(state["goals"][g.id]) == canonical_bytes(g) for g in goals)
    assert (done.delivery is None) == (plan.purpose == "EXECUTABLE")
    scheduling = base._placements(snap, plan, base.STATIONS, base.PROFILE)
    report = {
        "scheduling": scheduling,
        "facts": {"complete": len(snap.census.verified_complete)},
        "economics": base._economics(snap, plan),
        "planning": plan.receipt["planning"],
        "commitments": plan.receipt["incumbent"],
        "manifest": manifest,
        "plan_signature_verified": True,
        "stage_equals_transfer": True,
        "goals_sha": state["goals_sha"][done.plan_id],
        "frozen_goals_verified": len(goals),
        "validation": checks,
        "publication": done,
        "raw_plan_bytes": len(raw),
        "readback_coverage": proof.coverage,
    }
    if plan.purpose == "EXECUTABLE":
        base.inspect(report, SimpleNamespace(snapshot=snap), plan)
    else:
        by_person = defaultdict(list)
        for a in plan.assignments:
            for person in base._crew(a):
                by_person[person].append((a.start, a.end, a.phase.job.line))
        assert all(x[1] <= y[0] for slots in by_person.values() for x, y in pairwise(sorted(slots)))
        report["crew_overlaps"] = report["cross_aircraft_dependencies"] = 0
        report["conditional_reasons"] = Counter(
            r["reason"] for r in plan.dispositions if r["disposition"] == "CONDITIONAL"
        )
        counts = scheduling["dispositions"]
        assert (
            sum(counts.values()) == 800 and counts["VERIFIED_COMPLETE"] == report["facts"]["complete"]
        )
        assert counts["CONDITIONAL"] == sum(report["conditional_reasons"].values())
        assert len(done.delivery.decisions) == done.delivery.aircraft_observed == 50
    assert scheduling["assignments"] == done.counts["PlanAssignment"]
    assert len(snap.census.by_id) == done.counts["PlanJobDisposition"]
    assert sum(len(a.crew) for a in plan.assignments) == done.counts["PlanCrewMember"]
    assert len(plan.duties) == done.counts["PlanDuty"] and done.counts["PlanAircraftOutcome"] == 50
    return plan, report


def publish(app, snap, purpose, prior_count):
    timings = {}
    opts = {
        "source_run": snap.source_run_id,
        "purpose": purpose,
        "budget_seconds": 90,
        "max_moves": 0,
        "solver_enabled": False,
        "planning": "auto",
    }
    result = measure(timings, "schedule", _launch, app, opts)
    assert result["status"] == "ok", result.get("code")
    candidate = result["candidate_id"]
    first = check(result["validation"], REQUIRED_CHECKS, candidate)
    args = (candidate, purpose, "publication-" + candidate)
    transfer = measure(timings, "prepare", prepare_publication, app, candidate, purpose)
    stager = Publisher(role(app, "stager"), prepared=transfer)
    staged = measure(timings, "stage_and_readback", stager.publish, *args, until="readback")
    signer = Publisher(role(app, "signer"), accepted_by="fixture-admin")
    publication_reads = 0
    store = app.repositories.plans.store
    real_get = store.get

    def counted(slot):
        nonlocal publication_reads
        if slot == "publication:" + snap.scope:
            publication_reads += 1
        return real_get(slot)

    with patch.object(store, "get", counted):
        done = measure(timings, "sign_accept_finalize", signer.publish, *args, until="accepted")
    timings["sign_accept_finalize"]["full_publication_get_calls"] = publication_reads
    assert staged.stage_id == done.stage_id and done.current and done.finalized_at
    plan, report = measure(timings, "verify", verify, app, snap, transfer, done, prior_count)
    report.update(candidate_check=first, worker_ms=result["timings_ms"], timings=timings)
    return plan, report


def dispatch(app, snap, plan, done, shift):
    """Probe first and last target shift production work from the same authorized team."""
    # In S1 the released work is rework on PROD-B. In S2 sample the team
    # affected by the reported absence and the newly qualified relief worker.
    team = "PROD-B" if shift == 1 else "PROD-A"
    assigned = sorted(
        (
            a
            for a in plan.assignments
            if a.pool.shift_date == base.DAY and a.pool.shift_number == shift and a.pool.team == team
        ),
        key=lambda a: (a.start, a.id),
    )
    assert len(assigned) >= 2
    selected = [assigned[0], assigned[-1]]
    lead = replace(app, clock=FixedClock(snap.cutoff + timedelta(minutes=20)))
    query = _request(lead, done.plan_id, selected, selected[0].pool.team)
    result = worker_dispatch_check(lead, query)
    assert result["status"] == "ok" and len(result["checks"]) == 2
    result.update(team=team, available_segments=len(assigned))
    registry = DispatchStore(app.repositories.plans.store, snap.scope)
    for row, action in zip(result["checks"], selected, strict=True):
        saved, repair = registry.read(row["id"])
        assert saved.assignment_id == action.id and row["source_run_id"] == snap.source_run_id
        assert saved.allowed == row["allowed"] == (repair is None) and row["validation_persisted"]
        proof = app.repositories.plans.validation(snap.scope, row["validation_id"])
        assert proof.kind == "DISPATCH" and proof.valid == saved.allowed and not proof.required_skips
        row.update(
            line=action.phase.job.line,
            job=action.phase.job.native_id,
            scheduled_start=action.start,
            crew=base._crew(action),
            required_skips=proof.required_skips,
            groups=len(proof.coverage),
            violations=tuple(v.code for v in proof.violations),
            repair_stored=repair is not None,
        )
    return result


def frozen(store, scope, plan_id):
    state = store.get("publication:" + scope)
    record = state["plans"][plan_id]
    return content_sha256(
        (
            record,
            state["stages"][record["stage_id"]],
            state["models"][plan_id],
            state["goals_sha"][plan_id],
            {k: v for k, v in state["goals"].items() if v["plan_id"] == plan_id},
        )
    )


def run(root, shift):
    cfg, policies, store, cuts = base.setup(root)
    completed, absent, prior = {}, None, None
    prior_count = 0
    prior_hash, affected = None, []
    cutoff = cuts[shift - 1]
    handoff = root / "handoff"
    if shift == 2:
        info = strict_loads(handoff.read_bytes())
        prior, prior_hash, prior_count = info["plan"], info["digest"], info["count"]
        completed = {
            (line, job): (datetime.fromisoformat(start), datetime.fromisoformat(end))
            for line, job, start, end in info["completed"]
        }
        absent, affected = info["absent"], info["affected"]
    elapsed = {}
    started = perf_counter_ns()
    with patch.object(base, "inputs", relief.inputs):
        snap, facts = measure(
            elapsed,
            "acquire_admit_replay",
            base.admit,
            cfg,
            policies,
            store,
            cutoff,
            completed,
            absent,
            prior,
        )
    app = build_services(
        cfg,
        repositories=RuntimeRepositories(store),
        clock=FixedClock(cutoff + timedelta(minutes=10)),
    )
    exe, first = publish(app, snap, "EXECUTABLE", prior_count)
    elapsed["through_verified_executable_ms"] = (perf_counter_ns() - started) // 1_000_000
    second = None
    if shift == 2:
        _, second = publish(app, snap, "FORECAST", 0)
        elapsed["through_verified_pair_ms"] = (perf_counter_ns() - started) // 1_000_000
    done = first["publication"]
    before = frozen(store, snap.scope, done.plan_id)
    checks = measure(elapsed, "dispatch", dispatch, app, snap, exe, done, shift)
    assert before == frozen(store, snap.scope, done.plan_id)
    if prior:
        assert prior_hash == frozen(store, snap.scope, prior)
        assert all(
            absent not in base._crew(a)
            for a in exe.assignments
            if a.pool.shift_date == base.DAY and a.pool.shift_number == shift
        )
    payload = {
        "synthetic": True,
        "shift": shift,
        "cutoff": cutoff,
        "source": snap.source_run_id,
        "snapshot": snap.id,
        "snapshot_bytes": len(snap.payload.raw),
        "profile": base.PROFILE.parameters(),
        "facts": facts,
        "timings": elapsed,
        "executable": first,
        "forecast": second,
        "dispatch": checks,
        "frozen_executable_digest": before,
        "rechecked_prior_digest": prior_hash,
    }
    if prior:
        changes = {c.incumbent_assignment_id: c.outcome for c in exe.commitment_results}
        replacements = {a.phase.id: a for a in reversed(exe.assignments)}
        by_line = []
        for action in affected:
            if changes[action["id"]] != "CREW_CHANGED":
                continue
            row = replacements[action["phase"]]
            assert row.start == datetime.fromisoformat(action["start"]) and relief.SPARE in base._crew(
                row
            )
            by_line.append(
                {
                    "line": row.phase.job.line,
                    "job": row.phase.job.native_id,
                    "previous_start": action["start"],
                    "start": row.start,
                    "previous_crew": action["crew"],
                    "crew": base._crew(row),
                }
            )
        assert len({r["line"] for r in by_line}) == len(by_line) == 8
        payload["relief"] = by_line
    print(canonical_bytes(payload).decode(), flush=True)
    if shift == 1:
        progress, worker, affected = base.shift_inputs(
            SimpleNamespace(snapshot=snap), exe, cuts[1], "mechanic"
        )
        handoff.write_bytes(
            canonical_bytes(
                {
                    "plan": done.plan_id,
                    "digest": before,
                    "count": len(exe.assignments),
                    "completed": [
                        (line, job, *times) for (line, job), times in sorted(progress.items())
                    ],
                    "absent": worker,
                    "affected": [
                        {"id": a.id, "phase": a.phase.id, "start": a.start, "crew": base._crew(a)}
                        for a in affected
                    ],
                }
            )
        )


if __name__ == "__main__":
    if len(sys.argv) == 3:
        run(Path(sys.argv[1]), int(sys.argv[2]))
    else:
        with TemporaryDirectory() as tmp:
            for shift in ("1", "2"):
                subprocess.run(
                    [sys.executable, "-m", "evidence.19.fleet.trial", tmp, shift], check=True
                )
