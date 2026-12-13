"""Reconcile one synthetic, signed 50-aircraft first shift and a late correction.

From focus-app, use "python -m evidence.23.fleet --out evidence/23/fleet.json" for
a fresh fixture. Optionally pass --copy-plan with a pristine Stage 20 synthetic
fixture directory including its private test signer. Every write is isolated
under a temporary root except the requested, bounded evidence file.
"""

import argparse
import json
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from fractions import Fraction
from importlib import import_module
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from shutil import copytree
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.analytics.recognition_worker import after_evaluation, reconcile
from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data import publication_store
from focus.data.recognition_store import RecognitionStore
from focus.data.runtime_store import RuntimeRepositories
from focus.performance import history
from focus.performance.collection import collect_observations
from focus.performance.evaluation import evaluate_cut
from focus.performance.registry import load_registry
from focus.publication import projections, service, signing
from focus.runtime import Services

stage22 = import_module("evidence.22.fleet")
fleet = stage22.fleet
LATER = fleet.REPEAT + timedelta(minutes=5)


def _elapsed(start):
    return (perf_counter_ns() - start) // 1_000_000


def _services(root, existing):
    runtime = root / "runtime"
    if existing:
        # Keep even a missing or invalid test key confined to the scratch copy.
        copytree(existing / "runtime/.focus-signer", runtime / ".focus-signer", symlinks=True)
    cfg, policies, store, _ = fleet.fleet.base.setup(runtime)
    assert cfg.mode == "fixture"
    return Services(
        replace(cfg, app_root=root, role="evaluator"),
        FixedClock(fleet.REPEAT),
        RuntimeRepositories(store),
        policies,
    )


def _verify_plan(svc, pid):
    signer = replace(svc, settings=replace(svc.settings, role="signer"))
    plans, scope = signer.repositories.plans, signer.settings.scope_key
    plan = publication_store.accepted_plan(plans, scope, pid)
    assert plan.purpose == "EXECUTABLE" and plan.key_id.startswith("TEST-")
    assert publication_store.finalization(plans, scope, plan.purpose, pid)
    stage = publication_store.find_stage(plans, scope, stage_id=plan.stage_id)
    doc, envelope = service._signed_input(signer, stage)
    key = signing.KeyProvider(signer.settings, signer.policies.planning).get()
    service._authenticated(plan, stage, envelope, key)
    assert projections.verify(signer, pid) == (
        plan.projection_manifest_sha,
        plan.projection_manifest_sha,
        True,
    )
    assert len(doc["plan"].dispositions) == 800 and len(doc["plan"].aircraft_outcomes) == 50
    return plan.content_sha


def _void_one(svc, goal):
    directory = svc.settings.app_root / "fixtures/inputs" / svc.settings.scenario_id / "observations"
    path = directory / "lifecycle_events.json"
    rows = strict_loads(path.read_bytes())["rows"]
    # Reverse one complete, unsplit phase. Leave actual labor intervals intact.
    target = min((u for u in goal.units if u.segment is None), key=lambda u: u.job.line)
    (original,) = [
        r
        for r in rows
        if r["KIND"] == "COMPLETED"
        and (r["LINE_NUMBER"], r["SOI"], r["PHASE_KIND"], r["PHASE_ORDINAL"])
        == (target.job.line, target.job.native_id, target.phase.kind, target.phase.ordinal)
    ]
    rows.append(
        {
            **original,
            "KIND": "VOIDED",
            "SOURCE_SEQUENCE": max(r["SOURCE_SEQUENCE"] for r in rows) + 1,
            "SOURCE_EVENT_KEY": "LATE-FLEET-VOID",
            "SUPERSEDES_EVENT_KEY": original["SOURCE_EVENT_KEY"],
            "RECORDED_AT_UTC": fleet.stamp(LATER - timedelta(minutes=3)),
            "OBSERVED_AT_UTC": fleet.stamp(LATER - timedelta(minutes=1)),
            "EVIDENCE_REF": "fixture-audit-retraction",
        }
    )
    labor = strict_loads((directory / "actual_intervals.json").read_bytes())["rows"]
    fleet.write_cut(directory, {"lifecycle_events": rows, "actual_intervals": labor}, LATER)
    receipt = collect_observations(svc, LATER)
    assert not receipt.quarantine
    assert all(r.complete and r.covered_through_utc == LATER for r in receipt.receipts)
    assert sum(r.admitted for r in receipt.receipts) == 1
    assert sum(r.duplicates for r in receipt.receipts) == len(labor) + len(rows) - 1
    (saved,), orphans = evaluate_cut(svc, LATER)
    assert saved.appended and not orphans
    return target, saved.evaluation


def _replay(svc, store, expected_xp, evaluation):
    scope, at = svc.settings.scope_key, svc.clock.now()
    start = perf_counter_ns()
    result = reconcile(svc, at)
    elapsed = _elapsed(start)
    assert result["status"] == "COMPLETED" and result["events_appended"] > 0
    saved = store.snapshot(scope)
    events = saved.events
    assert saved.xp == {fleet.TEAM: expected_xp}
    assert all(e.team == fleet.TEAM and e.scope_key == scope for e in events)
    assert len(events) == len({e.dedupe_key for e in events})
    assert sum(e.value for e in events) == expected_xp
    assert all(
        e.value == 0
        for e in events
        if e.event_type not in {"completion_credited", "gate_recovery", "correction_applied"}
    )
    retry_start = perf_counter_ns()
    retry = reconcile(svc, at)
    retry_ms = _elapsed(retry_start)
    assert retry["status"] == "COMPLETED" and retry["events_appended"] == retry["badges_appended"] == 0
    assert saved == store.snapshot(scope)
    assert history.canonical(svc, fleet.TEAM, fleet.SHIFT) == evaluation
    proof = history.evidence(svc, evaluation)
    assert content_sha256(proof) == evaluation.evidence_sha
    return saved, {
        "as_of": fleet.stamp(at),
        "revision": evaluation.revision,
        "demo_score": str(evaluation.score),
        "verified_standard_minutes": int(evaluation.components.Cp),
        "unit_counts": dict(sorted(Counter(f["status"] for f in proof["unit_facts"]).items())),
        "team_xp_exact": str(expected_xp),
        "events_by_type_cumulative": dict(sorted(Counter(e.event_type for e in events).items())),
        "badges_by_type_cumulative": dict(sorted(Counter(b.badge for b in saved.badges).items())),
        "events_appended": result["events_appended"],
        "badges_appended": result["badges_appended"],
        "reasons": result["reasons"],
        "reconcile_ms": elapsed,
        "replay_ms": retry_ms,
        "replay_events_appended": retry["events_appended"],
        "replay_badges_appended": retry["badges_appended"],
        "evaluation_id": evaluation.evaluation_id,
        "stream_sha256": content_sha256((saved.events, saved.badges)),
    }


def _corrections(before, after, target):
    original = {e.recognition_event_id: e for e in before.events}
    assert all(e in after.events for e in before.events)
    assert all(b in after.badges for b in before.badges)
    added = [e for e in after.events if e.recognition_event_id not in original]
    reverse = [e for e in added if e.event_type == "correction_applied"]
    assert len(reverse) == len({e.supersedes for e in reverse})
    assert sum(e.value for e in reverse) == -target.recognition_value
    for event in reverse:
        source = original[event.supersedes]
        assert event.value == -source.value and event.earning_unit_ids == source.earning_unit_ids
        if source.event_type != "badge_earned":
            assert target.id in source.earning_unit_ids
    return dict(sorted(Counter(original[e.supersedes].event_type for e in reverse).items()))


def run(root, existing):
    first = stage22.run(root, existing)
    svc = _services(root, existing)
    plans, scope = svc.repositories.plans, svc.settings.scope_key
    store = RecognitionStore(plans.store, role="evaluator")
    assert store.snapshot(scope).version == (0, 0)
    head = plans.head(scope, "EXECUTABLE")
    revision = plans.store.revision_id("publication:" + scope)
    assert head.plan_id == first["plan_id"] and revision
    raw_sha = _verify_plan(svc, head.plan_id)
    reg = load_registry(svc, fleet.REPEAT)
    original = canonical_bytes(reg.goals)
    assert content_sha256(reg.goals) == first["goals_sha"]
    goal = reg.goal_of_record(fleet.TEAM, fleet.SHIFT)
    assert goal.plan_id == head.plan_id and len(goal.units) == 14
    v1 = history.canonical(svc, fleet.TEAM, fleet.SHIFT)
    assert v1.evaluation_id == first["evaluation_id"] and v1.revision == 1
    xp = sum((u.recognition_value for u in goal.units), Fraction())
    saved, before = _replay(svc, store, xp, v1)
    credited = [e for e in saved.events if e.event_type == "completion_credited"]
    assert sorted(e.earning_unit_ids for e in credited) == sorted((u.id,) for u in goal.units)
    assert before["unit_counts"] == {"EARNED": 14}
    assert before["events_by_type_cumulative"] == {
        "completion_credited": 14,
        "dependency_unlocked": 12,
    }

    later = replace(svc, clock=FixedClock(LATER))
    target, v2 = _void_one(later, goal)
    assert v2.revision == 2 and v2.supersedes == v1.evaluation_id and v2.goal_set_sha == v1.goal_set_sha
    assert (
        v2.components.B0 == v1.components.B0
        and v2.components.Cp == v1.components.Cp - target.standard_person_minutes
    )
    revised, after = _replay(later, store, xp - target.recognition_value, v2)
    corrections = _corrections(saved, revised, target)
    assert corrections == {"completion_credited": 1, "dependency_unlocked": 1}
    assert after["events_appended"] == 2 and after["unit_counts"] == {"EARNED": 13, "MISSED": 1}
    stale = after_evaluation(svc, fleet.REPEAT)
    assert stale["status"] == "RETRY" and stale["reasons"] == ["RECOGNITION_CONTEXT_MISMATCH"]
    assert store.snapshot(scope) == revised
    assert (
        plans.head(scope, "EXECUTABLE") == head
        and plans.store.revision_id("publication:" + scope) == revision
    )
    assert canonical_bytes(load_registry(later, LATER).goals) == original
    assert _verify_plan(later, head.plan_id) == raw_sha
    revisions = history.revisions(later, fleet.TEAM, fleet.SHIFT)
    assert {row.evaluation.revision: row.evaluation for row in revisions} == {1: v1, 2: v2}
    assert content_sha256(history.evidence(later, v1)) == v1.evidence_sha
    return {
        "synthetic": True,
        "fixture_source": first["fixture_source"],
        "boundaries": [
            "Synthetic fixture only. No live data, SQL, production grading or new schedule during recognition.",
            "The first shift covers one team and 12 lines in an 800-job fleet. The 375,000-job scheduling target remains untested here.",
            "Verified completions and a late void are generated test evidence. Timestamps are simulated.",
            "Reconcile and replay timings include plan and evidence reads. They exclude prior scheduling, observation collection, scoring and independent authentication.",
        ],
        "aircraft": first["aircraft"],
        "jobs": first["jobs"],
        "first_shift_aircraft": first["lines_with_assignments"],
        "team": goal.team,
        "shift": goal.shift_id,
        "frozen_units": len(goal.units),
        "frozen_standard_minutes": int(goal.b0),
        "plan_id": head.plan_id,
        "content_sha256": raw_sha,
        "goals_sha256": first["goals_sha"],
        "signature_and_manifest_verified_before_and_after": True,
        "unchanged_publication_and_frozen_goals": True,
        "retained_original_grade_and_events": True,
        "late_void_standard_minutes": int(target.standard_person_minutes),
        "reversed_xp_exact": str(target.recognition_value),
        "corrected_event_types": corrections,
        "stale_cut_blocked": True,
        "initial": before,
        "after_void": after,
        "process_peak_kib": getrusage(RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--copy-plan", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        result = run(Path(tmp), args.copy_plan)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print("Verified the signed fixture, one shift, a late void and two idempotent recognition retries.")
