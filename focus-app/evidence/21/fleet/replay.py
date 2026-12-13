"""Exercise the observation worker against one sealed synthetic 50-aircraft fixture."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import UTC, datetime
from importlib import import_module
from itertools import pairwise
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from shutil import copytree
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from zoneinfo import ZoneInfo

from focus.calendar import ShiftPolicy
from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.observation_store import ObservationHistory, Observations
from focus.data.runtime_store import Pipelines, RuntimeRepositories
from focus.orchestration import PLAN_STEPS
from focus.performance.actuals import FEEDS, coverage_reasons
from focus.performance.collection import collect_observations
from focus.performance.context import plan_inputs, registry_with_history
from focus.performance.lifecycle import credit_completions, credit_deadline, unit_facts
from focus.runtime import Services
from focus.timebase import to_minute

fleet = import_module("evidence.20.fleet.trial")
REFERENCE = Path(__file__).resolve().parents[2] / "20/fleet/fixture.json"
TEAM = "PROD-B"
SHIFT = "DEMO:2026-10-26:S1"
MID = datetime(2026, 10, 26, 13, 10, tzinfo=UTC)
AFTER = datetime(2026, 10, 26, 20, 0, tzinfo=UTC)
REPEAT = datetime(2026, 10, 26, 20, 5, tzinfo=UTC)


def stamp(t):
    return t.isoformat().replace("+00:00", "Z")


def setup(root, existing):
    """Fresh stage 20 pipeline by default. Never write to an existing plan directory."""
    started = perf_counter_ns()
    if existing:
        cold = strict_loads((existing / "cold.json").read_bytes())
        assert cold["synthetic"] and cold["backend"] == "fixture"
        copytree(existing / "runtime/manufacturing_demo", root / "runtime/manufacturing_demo")
        copytree(existing / "runtime/.publication", root / "runtime/.publication")
    cfg, policies, store, cuts = fleet.base.setup(root / "runtime")
    assert cfg.mode == "fixture" and cfg.scenario_id == "manufacturing_demo"
    cfg = replace(cfg, app_root=root)
    if not existing:
        zone = ZoneInfo(ShiftPolicy.from_policy(policies.planning).timezone)
        fixture, _ = fleet.base.inputs(cuts[0], zone, {}, None)
        fixture.write(root / "fixtures" / "inputs" / cfg.scenario_id)
        stores = dict.fromkeys({s.role for s in PLAN_STEPS} | {"reader"}, store)
        cold = fleet.run(cfg, policies, stores, cuts[0], None, fleet.elapsed(started))
    assert cold["scope"] == cfg.scope_key and cold["aircraft"] == 50 and cold["jobs"] == 800
    reference = strict_loads(REFERENCE.read_bytes())
    for purpose in ("EXECUTABLE", "FORECAST"):
        assert (
            cold["results"][purpose]["decision_digest"]
            == reference["results"][purpose]["decision_digest"]
        )
    svc = Services(
        replace(cfg, role="evaluator"), FixedClock(MID), RuntimeRepositories(store), policies
    )
    return svc, cold


def grouping(plan, goal):
    assignments = [a for a in plan.assignments if a.shift_id == SHIFT]
    assert len(assignments) == len(goal.units) == 14
    active = {a.phase for a in assignments}
    assert all(a.shift_id == SHIFT for a in plan.assignments if a.phase in active)
    phases = defaultdict(list)
    for a in sorted(assignments, key=lambda a: (a.start, a.phase.id)):
        assert a.pool.team == TEAM and a.phase.kind == "WORK"
        assert goal.window.start <= a.start < a.end < goal.window.end
        assert len(a.crew) == 2 and all(c.person.namespace == "fixture-demo" for c in a.crew)
        phases[a.phase].append(a)
    assert len(phases) == 12 and Counter(map(len, phases.values())) == {1: 10, 2: 2}
    for rows in phases.values():
        assert [a.segment for a in rows] == list(range(1, len(rows) + 1))
        assert all(l.end <= MID < r.start for l, r in pairwise(rows))
    return phases


def make_feeds(phases):
    events, intervals = [], []
    for phase, rows in phases.items():
        base = {
            "SOURCE_REVISION": "1",
            "LINE_NUMBER": phase.job.line,
            "SOI": phase.job.native_id,
            "PHASE_KIND": phase.kind,
            "PHASE_ORDINAL": phase.ordinal,
        }

        def event(kind, when, key, *, person=None, segment=None, base=base):
            verified = kind != "STARTED"
            events.append(
                dict(
                    base,
                    SOURCE_EVENT_KEY=key,
                    KIND=kind,
                    PERSON_KEY=person,
                    SEGMENTS=json.dumps([segment]) if segment is not None else None,
                    EFFECTIVE_AT_UTC=stamp(when),
                    RECORDED_AT_UTC=stamp(when),
                    OBSERVED_AT_UTC=stamp(when),
                    VERIFIED=verified,
                    VERIFIED_BY="synthetic-inspector" if verified else None,
                    DIRECTIVE_REF=None,
                    SUPERSEDES_EVENT_KEY=None,
                    EVIDENCE_REF=key,
                    DETAIL=None,
                )
            )

        first = rows[0]
        event("STARTED", first.start, first.id + "-start", person=first.crew[0].person.native_id)
        for a in rows:
            for index, c in enumerate(a.crew):
                key = a.id + "-clock-" + str(index)
                intervals.append(
                    dict(
                        base,
                        SOURCE_EVENT_KEY=key,
                        PERSON_KEY=c.person.native_id,
                        START_UTC=stamp(a.start),
                        END_UTC=stamp(a.end),
                        IS_VOIDED=False,
                        OBSERVED_AT_UTC=stamp(a.end),
                        EVIDENCE_REF=key,
                    )
                )
            if a is rows[-1]:
                event("COMPLETED", a.end, a.id + "-done")
            else:
                event("PROGRESS", a.end, a.id + "-progress", segment=a.segment)
    events.sort(key=lambda r: (r["OBSERVED_AT_UTC"], r["SOURCE_EVENT_KEY"]))
    for index, row in enumerate(events, 1):
        row["SOURCE_SEQUENCE"] = index
    return {"lifecycle_events": events, "actual_intervals": intervals}


def write_cut(directory, feeds, at):
    directory.mkdir(parents=True, exist_ok=True)
    for spec in FEEDS:
        rows = [r for r in feeds.get(spec.name, ()) if r["OBSERVED_AT_UTC"] <= stamp(at)]
        assert all(set(r) == set(spec.columns) for r in rows)
        doc = {
            "dataset": spec.name,
            "schema_version": 1,
            "columns": list(spec.columns),
            "rows": rows,
            "receipt": {
                "captured_at_utc": stamp(at),
                "covered_through_utc": stamp(at),
                "complete": True,
                "dataset": spec.name,
                "certified_empty": not rows,
                "row_clock_column": None,
                "source_timezone": "UTC",
            },
        }
        (directory / (spec.name + ".json")).write_bytes(canonical_bytes(doc))


def audit_work(reg, goal, history, phases, at):
    """Independently reconcile every admitted fact to the exact crew, time and earning unit."""
    assert not any(
        (
            history.claims,
            history.decisions,
            history.defects,
            history.amendments,
            history.holdings,
            history.attendance,
            history.violations,
        )
    ), history.violations
    actions = [a for rows in phases.values() for a in rows if a.end <= at]
    expected_intervals = Counter((a.phase, c.person, a.start, a.end) for a in actions for c in a.crew)
    assert Counter((e.work, e.person, e.start, e.end) for e in history.intervals) == expected_intervals
    people = defaultdict(list)
    for fact in history.intervals:
        assert not fact.is_voided and fact.evidence_sha
        people[fact.person].append((fact.start, fact.end))
    for intervals in people.values():
        assert all(l[1] <= r[0] for l, r in pairwise(sorted(intervals)))
    expected_events = Counter()
    for phase, rows in phases.items():
        if rows[0].start <= at:
            expected_events[phase, "STARTED", rows[0].start, False, ()] += 1
        for a in rows:
            if a.end <= at:
                complete = a.segment == len(rows)
                expected_events[
                    phase,
                    "COMPLETED" if complete else "PROGRESS",
                    a.end,
                    True,
                    () if complete else (a.segment,),
                ] += 1
    assert (
        Counter((e.work, e.kind, e.effective_at, e.verified, e.segments) for e in history.events)
        == expected_events
    )
    assert all(e.origin == "SOURCE" and e.evidence_sha for e in history.events)
    credits = credit_completions(reg, history.events, as_of=at)
    assert not credits.unplanned
    for phase, rows in phases.items():
        if rows[0].start <= at:
            assert credits.phases[phase].completed_at == (rows[-1].end if rows[-1].end <= at else None)
    units = {(u.phase, u.segment): u for u in goal.units}
    expected_earned = {}
    for a in actions:
        unit = units[a.phase, a.segment if len(phases[a.phase]) > 1 else None]
        expected_earned[unit.id] = a.end
    assert {key: event.effective_at for key, event in credits.earned.items()} == expected_earned
    facts = unit_facts(reg, goal, credits)
    assert all(f.status == ("EARNED" if f.unit_id in expected_earned else "PENDING") for f in facts)
    earned = sum(f.standard_person_minutes for f in facts if f.status == "EARNED")
    labor = sum(to_minute(i.end) - to_minute(i.start) for i in history.intervals)
    assert labor == earned == (540 if at == MID else 1248)
    assert len(expected_earned) == (6 if at == MID else 14)
    return {
        "started_phases": sum(e.kind == "STARTED" for e in history.events),
        "progress_events": sum(e.kind == "PROGRESS" for e in history.events),
        "completed_phases": sum(e.kind == "COMPLETED" for e in history.events),
        "distinct_mechanics": len(people),
        "labor_intervals": len(history.intervals),
        "observed_lines": sorted({e.work.job.line for e in history.events}),
        "verified_person_minutes": labor,
        "earned_standard_minutes": int(earned),
        "earned_units": len(expected_earned),
        "pending_units": len(facts) - len(expected_earned),
        "sequence_violations": len(history.violations),
        "claims": len(history.claims),
        "offplan_events": len(credits.unplanned),
    }


def trial(svc, cold):
    cfg = svc.settings
    store = svc.repositories.plans.store
    scope = cfg.scope_key
    obs = Observations(store)
    assert obs.head(scope) is None
    reg, history = registry_with_history(svc, MID)
    assert history == ObservationHistory()
    (goal,) = [g for g in reg.goals.values() if g.shift_id == SHIFT]
    assert goal.b0 == 1248 and goal.team == TEAM and credit_deadline(goal) < AFTER
    pub = cold["results"]["EXECUTABLE"]
    assert goal.plan_id == pub["published"]["plan_id"]
    assert not reg.plan_of_record(TEAM, SHIFT).stand_in
    plan, snap = plan_inputs(svc, goal.plan_id)
    assert plan.id == pub["candidate_id"] and plan.receipt["decision_digest"] == pub["decision_digest"]
    assert len(snap.census.by_id) == len(plan.dispositions) == 800
    lines = {j.key.line for j in snap.census.by_id.values()}
    phases = grouping(plan, goal)
    active = {p.job.line for p in phases}
    assert len(lines) == 50 and len(active) == 12 and len(lines - active) == 38
    assert {u.job.line for u in goal.units} == active
    feeds = make_feeds(phases)
    directory = cfg.app_root / "fixtures" / "inputs" / cfg.scenario_id / "observations"
    frozen = content_sha256(reg.finalized_executable)
    version = store.revision_id("publication:" + scope)
    assert version
    plan_headers = store.publication_headers(scope)
    assert set(plan_headers) == {"EXECUTABLE", "FORECAST"}
    source = svc.repositories.sources.head(scope)
    assert source.run_id == snap.source_run_id
    history_by_time = {}
    cuts = []
    prior = {}
    for version_number, at in enumerate((MID, AFTER, REPEAT), 1):
        write_cut(directory, feeds, at)
        svc = replace(svc, clock=FixedClock(at))
        start = perf_counter_ns()
        result = collect_observations(svc, at)
        collection = fleet.elapsed(start)
        assert not result.quarantine, result.quarantine
        assert result.graph_snapshot_id == snap.id
        assert len(result.receipts) == 8
        audit = {}
        for receipt in result.receipts:
            assert receipt.complete and receipt.covered_through_utc == at
            assert receipt.status == ("ROWS" if receipt.feed in feeds else "CERTIFIED_EMPTY")
            assert receipt.duplicates == prior.get(receipt.feed, 0)
            assert receipt.admitted + receipt.duplicates == receipt.rows_seen
            assert not receipt.quarantined
            prior[receipt.feed] = receipt.rows_seen
            if receipt.rows_seen:
                audit[receipt.feed] = {
                    "new": receipt.admitted,
                    "duplicates": receipt.duplicates,
                    "seen": receipt.rows_seen,
                }
        reasons = coverage_reasons(result, credit_deadline(goal))
        assert bool(reasons) == (at == MID)
        assert all(r.endswith("_BEHIND") for r in reasons)
        registry, history = registry_with_history(svc, at)
        assert content_sha256(registry.finalized_executable) == frozen
        assert registry.goal_of_record(TEAM, SHIFT) == goal
        assert prior["lifecycle_events"] == len(history.events)
        assert prior["actual_intervals"] == len(history.intervals)
        work = audit_work(registry, goal, history, phases, at)
        assert set(work["observed_lines"]) <= active
        if at >= AFTER:
            assert set(work["observed_lines"]) == active
        if at == REPEAT:
            assert history_by_time[AFTER] == history
        history_by_time[at] = history
        assert store.publication_headers(scope) == plan_headers
        assert store.revision_id("publication:" + scope) == version
        assert svc.repositories.sources.head(scope) == source
        assert content_sha256(Pipelines(store).status(scope, cold["pipeline_id"])) == cold["report_sha"]
        assert collect_observations(svc, at) == result
        assert obs.head(scope) == (version_number, result)
        cuts.append(
            {
                "as_of": stamp(at),
                "collect_ms": collection,
                "collect_and_check_ms": fleet.elapsed(start),
                "feeds": audit,
                "certified_empty": len(FEEDS) - len(audit),
                "quarantined": len(result.quarantine),
                "coverage_reasons": list(reasons),
                **work,
            }
        )
        fleet.progress(stamp(at), collection, "ms", work["earned_units"], "earned")
    for t, h in history_by_time.items():
        assert obs.history(scope, t) == h
    return {
        "synthetic": True,
        "backend": "fixture",
        "official_grade": None,
        "schedule_decision_sha256": pub["decision_digest"],
        "accepted_plan": goal.plan_id,
        "frozen_plan_registry_sha256": frozen,
        "frozen_minutes": int(goal.b0),
        "frozen_units": len(goal.units),
        "team": TEAM,
        "shift": SHIFT,
        "credit_deadline": stamp(credit_deadline(goal)),
        "aircraft": len(lines),
        "jobs": len(plan.dispositions),
        "first_shift_aircraft": len(active),
        "lines_without_first_shift_assignments_or_observations": len(lines - active),
        "split_phases": sum(len(rows) > 1 for rows in phases.values()),
        "certified_empty_feeds": [s.name for s in FEEDS if s.name not in feeds],
        "cuts": cuts,
        "same_cut_replay_unchanged": True,
        "earlier_as_of_preserved": True,
        "late_repeat_history_unchanged": True,
        "publication_revision_unchanged": True,
        "first_shift_pipeline_status_unchanged": True,
        "source_head_unchanged": True,
        "peak_process_kib": getrusage(RUSAGE_SELF).ru_maxrss,
    }


def main():
    if not __debug__:
        raise ValueError("Evidence checks require assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--copy-plan", type=Path, help="Trusted pristine fixture directory with cold.json and runtime/"
    )
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        svc, cold = setup(Path(temp), args.copy_plan)
        receipt = trial(svc, cold)
    receipt["plan_setup"] = "copied_pristine_fixture" if args.copy_plan else "fresh_stage20_fixture"
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
