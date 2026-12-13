"""A42, A43 and C24. Exercise mapped incumbents against admitted synthetic cuts.

The incumbent lookup, time conversion and position mapping have their own tests.
Here DefendedTask is the decoder boundary, including the previous plan's ASG id.
"""

from dataclasses import replace

import pytest

from focus.engine.max.optimizer.comparator import COMMITMENT_OUTCOMES, better, improved_level
from focus.engine.max.optimizer.greedy import Decoder, DefendedTask
from focus.engine.max.optimizer.neighborhoods import PriorityState
from focus.engine.max.optimizer.orchestrator import MaxOptimizer
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.timebase import from_minute
from tests.integration.test_economic_steering import steering_context
from tests.unit.test_decoder import _admit, _check, _small_source
from tests.unit.test_engine_context import S1, _edge, _person, _phase, _variant, snapshot

__all__ = ["snapshot"]


@pytest.fixture(scope="module")
def fleet(tmp_path_factory):
    """Five lines share one team with two fully qualified mechanics at the first start.

    The roster ends after the third day. One absence is known before the cutoff,
    two certificates are expired or unknown and one revocation falls inside work.
    """
    fixture, rows = _small_source([f"FX-{line}-J01" for line in range(1301, 1306)])
    people = [f"FX-A1-{i:03}" for i in range(1, 7)]
    for name, col in (("shift_roster", "PERSON_KEY"), ("person_team_map", "BEMS_ID")):
        rows[name][:] = [r for r in rows[name] if r[col] in people]
    for r in rows["shift_roster"]:
        r.update(EFFECTIVE_TO="2026-10-29")
    rows["attendance_shift"].append(
        {
            "BEMS_ID": people[2],
            "PRODUCTION_DAY": "2026-10-26",
            "SHIFT_NUMBER": 1,
            "PRESENT": False,
            "HOURS": None,
            "LOAD_TIMESTAMP": "2026-10-26T05:35:00",
            "SOURCE": "DEMO",
        }
    )
    rows["mechanic_certs"][:] = [
        dict(rows["mechanic_certs"][0], BEMS_ID=person, CERT_EXP_DATE=expiry)
        for person, expiry in zip(
            people,
            ("2027/01/01", "2027/01/01", "2026/10/26", "2026/10/25", None, "2027/01/01"),
            strict=True,
        )
    ]
    rows["holding_events"].append(
        {
            "BEMS_ID": people[5],
            "CERT_CODE": "BASE",
            "EFFECTIVE_AT_UTC": "2026-10-26T10:25:00Z",
            "EVENT": "REVOKED",
            "EVIDENCE_REF": "DURING-WORK",
            "HOLDING_EVENT_KEY": "DURING-WORK",
            "IS_VOIDED": False,
            "OBSERVED_AT_UTC": "2026-10-26T09:35:00Z",
            "SOURCE_REVISION": "1",
        }
    )
    reqs = rows["soi_cert_requirements"]
    reqs[:] = [r for r in reqs if r["CERT_CODE"] == "BASE"]
    for r in rows["master_task_list"]:
        r.update(SHOP_ORDER_STATUS="AVAILABLE")
    rows["flow_budget"].append(dict(rows["flow_budget"][0], LINE_NUMBER=1305, JOB_NUMBER="FX-1305-J01"))
    for r in rows["flow_budget"]:
        count, minutes = {1305: (3, 95), 1304: (2, 40)}.get(r["LINE_NUMBER"], (2, 30))
        r.update(
            TOTAL_MECHANICS=count, CRITICAL_FLOW_MINUTES=minutes, TOTAL_LABOR_MINUTES=count * minutes
        )
    for r in rows["cday_op_plan"]:
        if r["LINE_NUMBER"] == 1305 and r["CALENDAR_DATE"] == "2026-10-27":
            r.update(DAY_STATUS="NONWORKING")
    return _admit(tmp_path_factory.mktemp("defense"), fixture).snapshot


@pytest.fixture
def ctx(fleet):
    return EngineContext.from_snapshot(fleet)


def _work(ctx, line):
    return next(p for p in ctx.open_phases if p.line == line and p.kind == "WORK")


def _people(ctx, *ids):
    index = ctx.snapshot.sections["workforce"].by_native
    return tuple(index["fixture-demo", f"FX-A1-{i:03}"] for i in ids)


def _task(phase, shift, crew, day=0, start=None):
    return DefendedTask(
        phase.id,
        digest_id("ASG", ("accepted", phase.id)),
        shift.id,
        shift.regular_windows[0][0] if start is None else start,
        crew,
        day,
    )


def _decode(ctx, *tasks, priority=(), expect_cycle=False):
    state = PriorityState({p.job: i for i, p in enumerate(priority, -len(priority))})
    defended = {t.phase_id: t for t in tasks}
    d = Decoder(ctx, state.priority(ctx), defended=defended).run()
    assert "commitment_defense" in d.paths_used
    assert len(d.commitment_results) == len(defended)
    assert {r.phase for r in d.commitment_results} == set(defended)
    for result in d.commitment_results:
        task = defended[result.phase]
        assert result.incumbent_assignment_id == task.incumbent_assignment_id
        assert result.day_offset == task.day_offset
        assert result.job == ctx.phases[task.phase_id].job
        assert result.outcome in COMMITMENT_OUTCOMES and result.outcome != "PENDING_MOVE"
        if result.outcome in {"KEPT", "CREW_CHANGED", "MOVED"}:
            placement = d.placements[result.phase]
            assert result.new_assignment_id == placement.assignment_id
            assert placement.committed and placement.commitment_outcome == result.outcome
            assert (placement.start != task.start) == (result.outcome == "MOVED")
        else:
            assert result.new_assignment_id is None and result.phase in d.deferred
            assert result.phase not in d.placements
    # Independent stage-15 path gate, separate from the later E_COMMITMENT check.
    check = _check(ctx, d)
    if expect_cycle:
        assert not check.valid and "PRECEDENCE_CYCLE" in {v.code for v in check.violations}
    else:
        assert check.valid and not check.violations and not check.required_skips, check.violations
    return d


def test_a42_ready_commitments_dispatched_first(ctx):
    competitor = _work(ctx, 1304)
    crew = _people(ctx, 1, 2)
    tasks = [
        _task(_work(ctx, 1301 + i), ctx.shifts[f"DEMO:2026-10-{26 + i}:S1"], crew, i) for i in range(3)
    ]
    d = _decode(ctx, *tasks, priority=(competitor,))
    placed = [p for p in d.placements.values() if p.kind == "WORK"]
    assert {p.phase_id for p in placed[:3]} == {t.phase_id for t in tasks}
    assert [r.outcome for r in d.commitment_results] == ["KEPT"] * 3
    assert (
        d.placements[competitor.id].start == tasks[0].start + 30 + ctx.travel.changed_aircraft_minutes
    )


def test_a42_attempt1_exact_slot_and_crew(ctx):
    shift = ctx.shifts[S1]
    a = _work(ctx, 1301)
    # A slot crossing a protected break remains a single decision for the full crew.
    start = shift.regular_windows[0][1] - 10
    task = _task(a, shift, _people(ctx, 2, 1), start=start)
    d = _decode(ctx, task)
    (row,) = d.commitment_results
    assert (row.outcome, row.attempt1, row.attempt2) == ("KEPT", "OK", "NOT_TRIED")
    placed = d.placements[a.id]
    assert placed.crew == task.crew and placed.shift_id == task.shift_id
    assert placed.segments == shift.advance(task.start, a.elapsed_minutes)[1]
    assert len(placed.segments) == 2


def test_a42_attempt2_alternate_full_crew(ctx):
    a = _work(ctx, 1301)
    task = _task(a, ctx.shifts[S1], _people(ctx, 1, 3))
    d = _decode(ctx, task)
    (row,) = d.commitment_results
    placed = d.placements[a.id]
    pool = ctx.pool_for("PROD-A", S1)
    assert task.crew[1] not in ctx.pool_members(pool.id)
    assert (row.outcome, row.attempt2) == ("CREW_CHANGED", "OK")
    assert row.attempt1 == f"NOT_POOL_MEMBER: exact crew outside {pool.id}"
    assert set(placed.crew) == set(_people(ctx, 1, 2)) and placed.shift_id == task.shift_id
    assert not ctx.windows.get((task.crew[1], S1))


@pytest.mark.parametrize(
    ("member", "denial"), [(4, "EXPIRED"), (5, "VALIDITY_UNKNOWN"), (6, "REVOKED")]
)
def test_a43_entire_slot_qualification_overrides_one_member(ctx, member, denial):
    a = _work(ctx, 1301)
    task = _task(a, ctx.shifts[S1], _people(ctx, 1, member))
    if member == 6:
        assert ctx.qualifies(task.crew[1], a.role_demands[0].bundle, task.start, task.start + 10)
    d = _decode(ctx, task)
    (row,) = d.commitment_results
    assert (row.outcome, row.attempt2) == ("CREW_CHANGED", "OK")
    assert row.attempt1 == "NOT_QUALIFIED: exact crew lacks whole-interval qualification"
    assert row.reason == f"SAME_SLOT_ALTERNATE_CREW ({denial})"
    assert set(d.placements[a.id].crew) == set(_people(ctx, 1, 2))


def test_a42_minimal_audited_move_then_defer(ctx):
    first, rival, kept, impossible = (_work(ctx, line) for line in (1301, 1302, 1303, 1305))
    shift = ctx.shifts[S1]
    crew = _people(ctx, 1, 2)
    gap = first.elapsed_minutes + ctx.travel.changed_aircraft_minutes
    a = _task(first, shift, crew)
    b = _task(rival, shift, crew)
    c = _task(kept, shift, crew, start=a.start + gap)
    blocked = _task(impossible, shift, _people(ctx, 1, 2, 4))
    # The first alternative for B is C's promised time. Requeue reserves it for C.
    d = _decode(ctx, a, b, c, blocked, priority=(first, rival, kept))
    rows = {r.phase: r for r in d.commitment_results}
    assert rows[first.id].outcome == rows[kept.id].outcome == "KEPT"
    moved = rows[rival.id]
    assert moved.outcome == "MOVED" and moved.attempt1.startswith("PERSON_OVERLAP")
    assert moved.attempt2 == "CREW_UNAVAILABLE: 0 of 2 free"
    assert moved.reason == f"MOVED: {2 * gap:+d} minutes"
    assert d.placements[rival.id].start == a.start + 2 * gap
    failed = rows[impossible.id]
    assert failed.outcome == "DEFERRED" and failed.attempt1.startswith("NOT_QUALIFIED")
    assert failed.attempt2.startswith("CREW_UNQUALIFIED: 2 qualified of 3 demanded")
    assert "EXPIRED" in failed.reason and "CREW_UNQUALIFIED" in failed.reason
    assert set(d.ledger.active(ctx.pool_for("PROD-A", S1).id)) == set(crew)


def test_last_slot_collision_audits_earlier_fallback(ctx):
    first, rival = _work(ctx, 1301), _work(ctx, 1302)
    last = ctx.shifts["DEMO:2026-10-28:S1"]
    crew = _people(ctx, 1, 2)
    a, b = (_task(p, last, crew, 2, start=last.cutoff_instant) for p in (first, rival))
    d = _decode(ctx, a, b, priority=(first, rival))
    kept, moved = d.commitment_results
    assert kept.outcome == "KEPT" and moved.outcome == "MOVED"
    earliest = ctx.shifts[S1].regular_windows[0][0]
    assert d.placements[rival.id].start == earliest
    assert moved.reason == f"MOVED: {earliest - b.start:+d} minutes"


def _unsafe(ctx, task, expected, **kwargs):
    d = _decode(ctx, task, **kwargs)
    (r,) = d.commitment_results
    assert (r.outcome, r.attempt1, r.attempt2) == ("UNSAFE", "NOT_TRIED", "NOT_TRIED")
    assert r.reason == expected
    return d


def test_a43_safety_overrides_defense(snapshot):
    # The same unreceived part gates both the child and a later job on this aircraft.
    for purpose in ("EXECUTABLE", "FORECAST"):
        ctx = EngineContext.from_snapshot(snapshot, purpose)
        jobs = (_phase(ctx, 1305, "CHILD5"), _phase(ctx, 1305, "NEXT5"))
        crew = (_person(snapshot, "A1-01"), _person(snapshot, "A1-04"))
        tasks = tuple(_task(p, ctx.shifts[S1], crew[: p.role_demands[0].count]) for p in jobs)
        d = _decode(ctx, *tasks)
        for r in d.commitment_results:
            assert (r.outcome, r.attempt1, r.attempt2) == ("UNSAFE", "NOT_TRIED", "NOT_TRIED")
            if purpose == "EXECUTABLE":
                assert r.reason.startswith("SAFETY_OVERRIDE: PREDECESSOR_UNPLACED")
                assert "PART_NOT_RECEIVED" in r.reason and "50501" in r.reason
            else:
                assert r.reason == "FLOOR_AFTER_COMMITTED_START"


def test_changed_calendar_no_start_missing_pool_and_insufficient_fit(ctx):
    a, large = _work(ctx, 1301), _work(ctx, 1305)
    first, next_day, second = (ctx.shifts[k] for k in (S1, "DEMO:2026-10-27:S1", "DEMO:2026-10-26:S2"))
    crew = _people(ctx, 1, 2)
    _unsafe(ctx, _task(large, next_day, crew, 1), "CALENDAR: NONWORKING_DAY")
    _unsafe(ctx, _task(a, first, crew, start=first.cutoff_instant + 1), "NO_START_RULE")
    _unsafe(ctx, _task(a, first, crew, start=first.protected_windows[1][0]), "NO_START_RULE")
    _unsafe(ctx, _task(a, second, crew), "POOL_MISSING")
    _unsafe(ctx, _task(large, first, crew, start=first.cutoff_instant), "FINISH_FIT")


def test_elapsed_shift_is_cutoff_failure_not_calendar_change(ctx):
    first = ctx.shifts[S1]
    # Isolate an end-of-shift rollover without changing the admitted line calendar.
    later = EngineContext.from_snapshot(replace(ctx.snapshot, cutoff=from_minute(first.end + 61)))
    assert first not in later.line_shifts(1301)
    assert later.calendar.eligible(1301, first).status == "allowed"
    task = _task(_work(later, 1301), first, _people(later, 1, 2))
    _unsafe(later, task, "FLOOR_AFTER_COMMITTED_START")


def test_station_hard_latest_blocks_both_attempts(ctx):
    a = _work(ctx, 1301)
    task = _task(a, ctx.shifts[S1], _people(ctx, 1, 2))
    stations = ctx.snapshot.sections["cs_facts"]
    pair = (a.line, ctx.jobs[a.job].station)
    fact = replace(
        stations.cs_facts[pair], hard_latest_at=from_minute(task.start + a.elapsed_minutes - 1)
    )
    changed = replace(stations, cs_facts={**stations.cs_facts, pair: fact})
    tightened = EngineContext.from_snapshot(_variant(ctx.snapshot, cs_facts=changed))
    _unsafe(tightened, task, "AFTER_CS_HARD_LATEST")


def test_hard_cone_precedes_competitor_and_failed_attempt_never_bypasses_parent(tmp_path):
    pair = steering_context(tmp_path)
    a, b, rival = (_phase(pair, line, soi) for line, soi in ((1301, "A1"), (1301, "A2"), (1302, "B1")))
    shift = pair.shifts[S1]
    person = pair.snapshot.sections["workforce"].by_native["fixture-demo", "DEMO-A1-01"]
    first = shift.regular_windows[0][0]
    task = _task(b, shift, (person,), start=first + a.elapsed_minutes)
    d = _decode(pair, task, priority=(rival,))
    assert next(iter(d.placements)) == a.id
    assert d.placements[a.id].end == task.start and d.commitment_results[0].outcome == "KEPT"
    assert d.placements[rival.id].start > d.placements[b.id].end
    _unsafe(pair, replace(task, start=task.start - 1), "FLOOR_AFTER_COMMITTED_START", priority=(rival,))


def test_concurrency_and_unreached_defenses_always_report(ctx):
    a, b = _work(ctx, 1301), _work(ctx, 1302)
    graph = ctx.snapshot.sections["graph"]

    def with_edges(*edges):
        changed = replace(graph, edges=graph.edges + edges)
        return EngineContext.from_snapshot(_variant(ctx.snapshot, graph=changed))

    first = ctx.shifts[S1]
    crew = _people(ctx, 1, 2)
    concurrent = with_edges(_edge(a, b, "CONCURRENT", mode="SAME_START"))
    task = _task(b, first, crew, start=first.regular_windows[0][0] + 1)
    _unsafe(concurrent, task, "CONCURRENCY_UNMET")

    cyclic = with_edges(_edge(a, b, "FS"), _edge(b, a, "FS"))
    d = _decode(cyclic, _task(a, first, crew), task, expect_cycle=True)
    for row in d.commitment_results:
        assert (row.outcome, row.attempt1, row.attempt2) == ("UNSAFE", "NOT_TRIED", "NOT_TRIED")
        assert row.reason.startswith("SAFETY_OVERRIDE: PREDECESSOR_CYCLE_OR_UNRESOLVED")


def test_no_candidate_may_downgrade_a_kept_commitment(tmp_path):
    # Two promises for one mechanic collide. The higher-delay-cost order needs
    # that mechanic again on 1302 and incurs a transfer if 1301 dispatches first.
    fixture, rows = _small_source(["FX-1301-J01", "FX-1302-J01", "FX-1302-J02"])
    people = ("FX-A1-001", "FX-A1-002", "FX-A1-003")
    for name, col in (("shift_roster", "PERSON_KEY"), ("person_team_map", "BEMS_ID")):
        rows[name][:] = [r for r in rows[name] if r[col] in people]
    rows["mechanic_certs"][:] = [
        r
        for r in rows["mechanic_certs"]
        if r["BEMS_ID"] in people
        and (r["CERT_CODE"] == "BASE" or (r["CERT_CODE"] == "RARE" and r["BEMS_ID"] == people[0]))
    ]
    reqs = rows["soi_cert_requirements"]
    reqs[:] = [
        dict(r, CERT_CODE="RARE" if r["SOI_ID"].endswith("J02") else "BASE")
        for r in reqs
        if r["CERT_CODE"] == "BASE"
    ]
    for r in rows["master_task_list"]:
        r.update(TEAM="PROD-A")
    for r in rows["cs_windows"]:
        r.update(CS_OP_LOAD="2026-10-23", CS_OP_UNLOAD="2026-10-23")
    for r in rows["flow_budget"]:
        minutes = 40 if r["LINE_NUMBER"] == 1301 else 30
        r.update(TOTAL_MECHANICS=1, CRITICAL_FLOW_MINUTES=minutes, TOTAL_LABOR_MINUTES=minutes)
    ctx = _admit(tmp_path, fixture)
    a = _work(ctx, 1301)
    b = next(p for p in ctx.open_phases if p.kind == "WORK" and p.key.job.native_id == "FX-1302-J01")
    tasks = {p.id: _task(p, ctx.shifts[S1], _people(ctx, 1)) for p in (a, b)}
    optimizer = MaxOptimizer(ctx, defended=tasks, max_moves=3, solver_enabled=False)
    run = optimizer.run()
    base = run.baseline
    cheaper = optimizer.evaluate(optimizer.decode(PriorityState({b.job: -1})))
    assert _check(ctx, cheaper.decode).valid and not cheaper.decode.deferred
    assert cheaper.summary.controllable_known_cents < base.summary.controllable_known_cents
    assert cheaper.key.commitment_outcomes == {
        tasks[a.id].incumbent_assignment_id: "CREW_CHANGED",
        tasks[b.id].incumbent_assignment_id: "KEPT",
    }
    assert base.key.commitment_outcomes == {
        tasks[a.id].incumbent_assignment_id: "KEPT",
        tasks[b.id].incumbent_assignment_id: "CREW_CHANGED",
    }
    # Equal aggregate counts and a strictly lower cost would otherwise win.
    assert improved_level(cheaper.key, base.key) == "controllable_known_cents"
    assert not better(cheaper.key, base.key)
    assert run.best.key.commitment_outcomes == base.key.commitment_outcomes
    assert not run.validator_rejections
    for plan, check in run.retained:
        assert check.valid and not check.required_skips
        assert {
            r.incumbent_assignment_id: r.outcome for r in plan.commitment_results
        } == base.key.commitment_outcomes


def test_malformed_defense_cannot_hide_an_unreached_result(ctx):
    a, b = _work(ctx, 1301), _work(ctx, 1302)
    task = _task(a, ctx.shifts[S1], _people(ctx, 1, 2))
    with pytest.raises(ValueError, match="INVALID_DEFENDED_PHASE"):
        Decoder(ctx, lambda pid: (pid,), defended={b.id: task}).run()
    duplicate = replace(task, phase_id=b.id)
    with pytest.raises(ValueError, match="COMMITMENT_RESULT_DUPLICATE"):
        Decoder(ctx, lambda pid: (pid,), defended={a.id: task, b.id: duplicate}).run()


def test_cross_aircraft_move_reserves_transfers_for_both_mechanics(ctx):
    a, b = _work(ctx, 1301), _work(ctx, 1302)
    crew = _people(ctx, 1, 2)
    first = _task(a, ctx.shifts[S1], crew)
    second = _task(b, ctx.shifts[S1], crew, start=first.start + a.elapsed_minutes)
    d = _decode(ctx, first, second, priority=(a, b))
    kept, moved = d.commitment_results
    assert kept.outcome == "KEPT" and moved.outcome == "MOVED"
    assert moved.attempt1.startswith("TRAVEL_INFEASIBLE:")
    assert moved.attempt2 == "CREW_UNAVAILABLE: 0 of 2 free"
    transfer = ctx.travel.changed_aircraft_minutes
    assert d.placements[b.id].start == second.start + transfer
    walks = [
        item
        for item in d.ledger.all_items()
        if item.kind == "TRAVEL" and item.assignment_id == moved.new_assignment_id
    ]
    assert {(x.person, x.start, x.end) for x in walks} == {
        (p, second.start, second.start + transfer) for p in crew
    }


def test_shift_overtime_without_individual_authority_cannot_be_kept(ctx):
    job = _work(ctx, 1304)
    shift = ctx.shifts[S1]
    crew = _people(ctx, 1, 2)
    task = _task(job, shift, crew, start=shift.cutoff_instant)
    assert not shift.advance(task.start, job.elapsed_minutes)
    assert shift.advance(task.start, job.elapsed_minutes, shift.maximum_ot_minutes)
    assert all(not ctx.windows[p, S1].ot_cap for p in crew)
    d = _decode(ctx, task)
    (moved,) = d.commitment_results
    assert moved.outcome == "MOVED" and moved.attempt1.startswith("OUTSIDE_ADMITTED_WINDOW:")
    assert moved.attempt2 == "CREW_UNAVAILABLE: 0 of 2 free"
    assert d.placements[job.id].start == ctx.shifts["DEMO:2026-10-27:S1"].regular_windows[0][0]


def test_both_attempts_and_move_obey_shift_activation_cap(tmp_path):
    fixture, rows = _small_source(["FX-1301-J01", "FX-1302-J01"])
    people = [f"FX-A1-{i:03}" for i in range(1, 5)]
    for name, col in (("shift_roster", "PERSON_KEY"), ("person_team_map", "BEMS_ID")):
        rows[name][:] = [r for r in rows[name] if r[col] in people]
    rows["mechanic_certs"][:] = [
        dict(rows["mechanic_certs"][0], BEMS_ID=person, CERT_CODE="BASE" if i < 2 else "OTHER")
        for i, person in enumerate(people)
    ]
    reqs = rows["soi_cert_requirements"]
    reqs[:] = [
        dict(r, CERT_CODE="BASE" if r["LINE_NUMBER"] == 1301 else "OTHER")
        for r in reqs
        if r["CERT_CODE"] == "BASE"
    ]
    ctx = _admit(tmp_path, fixture)
    a, b = _work(ctx, 1301), _work(ctx, 1302)
    shift = ctx.shifts[S1]
    first = _task(a, shift, _people(ctx, 1, 2))
    second = _task(b, shift, _people(ctx, 3, 4))
    d = _decode(ctx, first, second, priority=(a, b))
    pool = ctx.pool_for("PROD-A", S1)
    assert ctx.pool_caps[pool.id] == 3
    assert d.ledger.active(pool.id) == set(first.crew)
    kept, moved = d.commitment_results
    assert kept.outcome == "KEPT" and moved.outcome == "MOVED"
    assert moved.attempt1 == moved.attempt2 == f"ACTIVATION_CAP: {pool.id}"
    nxt = ctx.shifts["DEMO:2026-10-27:S1"]
    assert d.placements[b.id].start == nxt.regular_windows[0][0]
    assert d.ledger.active(ctx.pool_for("PROD-A", nxt).id) == set(second.crew)
