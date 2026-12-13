"""R17.2. Hint attempts on real admitted source cuts, separate from mode selection."""

from dataclasses import replace

import pytest

from focus.engine.defense import defense_for, repair_hints
from focus.engine.max.optimizer.greedy import Decoder
from focus.engine.max.optimizer.neighborhoods import PriorityState
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from tests.integration.test_incumbent_defense import _people, _task
from tests.unit.test_commitments import _plan, _row
from tests.unit.test_decoder import _admit, _check, _small_source
from tests.unit.test_engine_context import S1, _edge, _variant

DAY2 = "DEMO:2026-10-28:S1"
DAY3 = "DEMO:2026-10-29:S1"


@pytest.fixture(scope="module")
def fleet(tmp_path_factory):
    """Five aircraft share one roster and compete for two eligible mechanics.

    Day 3 has a known absence, a certificate expired the night before, and
    a revocation ten minutes after the first opening. Line 1304 has a new
    shortage. Line 1303 requires three qualified people from this team.
    """
    fixture, rows = _small_source([f"FX-{line}-J01" for line in range(1301, 1306)] + ["FX-1301-J02"])
    people = [f"FX-A1-{i:03}" for i in range(1, 6)]
    for name, col in (("shift_roster", "PERSON_KEY"), ("person_team_map", "BEMS_ID")):
        rows[name][:] = [r for r in rows[name] if r[col] in people]
    for row in rows["shift_roster"]:
        if row["PERSON_KEY"] == people[2]:
            row["EFFECTIVE_TO"] = "2026-10-30"  # final roster day is the known absence
    rows["mechanic_certs"][:] = [
        dict(
            rows["mechanic_certs"][0],
            BEMS_ID=person,
            CERT_EXP_DATE="2026/10/28" if person == people[3] else "2027/01/01",
        )
        for person in people
    ]
    rows["attendance_shift"].append(
        {
            "BEMS_ID": people[2],
            "PRODUCTION_DAY": "2026-10-29",
            "SHIFT_NUMBER": 1,
            "PRESENT": False,
            "HOURS": None,
            "LOAD_TIMESTAMP": "2026-10-26T05:35:00",
            "SOURCE": "DEMO",
        }
    )
    rows["holding_events"].append(
        {
            "BEMS_ID": people[4],
            "CERT_CODE": "BASE",
            "EFFECTIVE_AT_UTC": "2026-10-29T10:25:00Z",
            "EVENT": "REVOKED",
            "EVIDENCE_REF": "REPAIR-REVOKED",
            "HOLDING_EVENT_KEY": "REPAIR-REVOKED",
            "IS_VOIDED": False,
            "OBSERVED_AT_UTC": "2026-10-26T09:35:00Z",
            "SOURCE_REVISION": "1",
        }
    )
    reqs = rows["soi_cert_requirements"]
    reqs[:] = [r for r in reqs if r["CERT_CODE"] == "BASE"]
    for r in rows["master_task_list"]:
        r.update(TEAM="PROD-A", SHOP_ORDER_STATUS="AVAILABLE")
        if r["LINE_NUMBER"] == 1303:
            r.update(FIRST_AVAILABLE="2026-10-29T06:15:00")
    rows["flow_budget"].append(dict(rows["flow_budget"][0], LINE_NUMBER=1305, JOB_NUMBER="FX-1305-J01"))
    for r in rows["flow_budget"]:
        count = 3 if r["LINE_NUMBER"] == 1303 else 2
        r.update(TOTAL_MECHANICS=count, CRITICAL_FLOW_MINUTES=30, TOTAL_LABOR_MINUTES=30 * count)
    rows["etracs_active"].append(
        {
            "ETRAC_CREATED_DT": None,
            "ETRAC_ECD": "2026-10-29",
            "ITEM_NUMBER": None,
            "LINE_NUMBER": 1304,
            "LOAD_TIMESTAMP": "2026-10-26T05:35:00",
            "MINOR_MODEL_IDENT": "9",
            "REASON_CODE": None,
            "RECORD_ID": 501304,
            "TEAM": "PROD-A",
            "USED_ON": "FX-1304-J01",
        }
    )
    return _admit(tmp_path_factory.mktemp("hints"), fixture).snapshot


def _job(ctx, line, number=1):
    job = ctx.snapshot.census.job_index[line, f"FX-{line}-J{number:02}"]
    return ctx.job_phases[job][0]


def _repair(ctx, *hints, defended=(), ranks=None, urgency=None):
    protected = {task.phase_id: task for task in defended}
    listed = {hint.phase_id: hint for hint in hints}
    priority = PriorityState(ranks or {}).priority(ctx, urgency)
    decoded = Decoder(ctx, priority, defended=protected, hints=listed).run()
    assert "repair_hints" in decoded.paths_used
    assert len(decoded.commitment_results) == len(protected)
    kept = rehomed = deferred = 0
    for pid in listed.keys() - protected.keys():
        hint = listed[pid]
        if pid in decoded.deferred:
            assert pid not in decoded.placements
            deferred += 1
            continue
        placed = decoded.placements[pid]
        assert not placed.committed and not placed.commitment_outcome
        if (placed.shift_id, placed.start, placed.crew) == (hint.shift_id, hint.start, hint.crew):
            kept += 1
        else:
            rehomed += 1
    assert (decoded.kept, decoded.rehomed, decoded.hints_deferred) == (kept, rehomed, deferred)
    check = _check(ctx, decoded)
    assert check.valid and not check.violations and not check.required_skips, check.violations
    return decoded


def test_empty_hint_set_marks_repair_and_keeps_full_scope(fleet):
    ctx = EngineContext.from_snapshot(fleet)
    repair = _repair(ctx)
    normal = Decoder(ctx, PriorityState().priority(ctx)).run()
    assert "repair_hints" not in normal.paths_used
    assert normal.deferred == repair.deferred and normal.placements == repair.placements
    assert set(normal.placements) | set(normal.deferred) == ctx.phases.keys()


def test_eligible_hint_never_moves_earlier_even_with_economic_pressure(fleet):
    ctx = EngineContext.from_snapshot(fleet)
    phase = _job(ctx, 1301)
    shift = ctx.shifts[DAY3]
    crew = _people(ctx, 2, 1)
    hint = _task(phase, shift, crew, 3, start=shift.regular_windows[0][1] - 10)
    rival = _job(ctx, 1302)
    d = _repair(ctx, hint, urgency={rival.id: 10**9})
    p = d.placements[phase.id]
    assert d.kept == 1 and len(p.segments) == 2
    assert p.start == hint.start and p.crew == crew
    assert d.placements[rival.id].start < hint.start
    assert next(iter(d.placements)) == phase.id


@pytest.mark.parametrize("member", [3, 4, 5])
def test_hint_rehomes_absent_expired_and_mid_slot_revoked_member(fleet, member):
    ctx = EngineContext.from_snapshot(fleet)
    p = _job(ctx, 1301)
    old = _task(p, ctx.shifts[DAY3], _people(ctx, 1, member), 3)
    person = old.crew[1]
    if member == 3:
        assert person not in ctx.pool_members(ctx.pool_for("PROD-A", DAY3).id)
    else:
        req = p.role_demands[0].bundle
        assert not ctx.qualifies(person, req, old.start, old.start + p.elapsed_minutes)
        if member == 5:
            assert ctx.qualifies(person, req, old.start, old.start + 10)
    d = _repair(ctx, old)
    placed = d.placements[p.id]
    assert d.rehomed == 1 and placed.start == ctx.shifts[S1].regular_windows[0][0]
    assert len(set(placed.crew)) == 2
    assert all(
        ctx.qualifies(k, p.role_demands[0].bundle, placed.start, placed.end) for k in placed.crew
    )


def test_overlapping_hints_follow_incumbent_order_and_rehome_before_new_work(fleet):
    ctx = EngineContext.from_snapshot(fleet)
    a, b, rival = (_job(ctx, n) for n in (1301, 1302, 1305))
    shift = ctx.shifts[DAY3]
    crew = _people(ctx, 1, 2)
    first = _task(a, shift, crew, 3)
    second = _task(b, shift, crew, 3, start=first.start + 10)
    d = _repair(ctx, second, first, ranks={rival.job: -3, b.job: -2})
    assert list(d.placements)[:2] == [a.id, b.id]
    assert d.kept == d.rehomed == 1
    assert d.placements[a.id].start == first.start
    assert d.placements[b.id].start == ctx.shifts[S1].regular_windows[0][0]


def test_hint_yields_to_defended_slot_and_no_double_count(fleet):
    ctx = EngineContext.from_snapshot(fleet)
    a, b = _job(ctx, 1301), _job(ctx, 1302)
    defended = _task(a, ctx.shifts[DAY2], _people(ctx, 1, 2), 2)
    rogue = _task(a, ctx.shifts[DAY3], _people(ctx, 1, 2), 3)
    valid = _task(b, ctx.shifts[DAY3], _people(ctx, 1, 2), 3)
    d = _repair(ctx, valid, rogue, defended=(defended,), ranks={b.job: -1})
    assert next(iter(d.placements)) == a.id
    assert d.placements[a.id].start == defended.start
    assert d.commitment_results[0].outcome == "KEPT" and d.kept == 1
    assert d.placements[b.id].start == valid.start


def test_changed_part_floor_and_insufficient_crew_are_different_outcomes(fleet):
    for purpose in ("EXECUTABLE", "FORECAST"):
        ctx = EngineContext.from_snapshot(fleet, purpose)
        large, held = _job(ctx, 1303), _job(ctx, 1304)
        crew = _people(ctx, 1, 2)
        first = _task(large, ctx.shifts[DAY3], (*crew, _people(ctx, 4)[0]), 3)
        second = _task(held, ctx.shifts[DAY3], crew, 3)
        d = _repair(ctx, first, second)
        assert "CREW_UNQUALIFIED" in d.deferred[large.id]
        assert len(d.deferred) > d.hints_deferred  # includes downstream release phases
        if purpose == "EXECUTABLE":
            assert d.hints_deferred == 2 and "PART_NOT_RECEIVED" in d.deferred[held.id]
        else:
            assert d.hints_deferred == d.rehomed == 1
            (release,) = d.milestones.values()
            assert d.placements[held.id].start >= release > second.start
            assert "DATE_ONLY_ECD_FLOOR" in d.placements[held.id].notes


def test_bad_hint_identity_cannot_book_another_aircraft(fleet):
    ctx = EngineContext.from_snapshot(fleet)
    task = _task(_job(ctx, 1301), ctx.shifts[DAY3], _people(ctx, 1, 2), 3)
    with pytest.raises(ValueError, match="INVALID_REPAIR_HINT"):
        Decoder(ctx, PriorityState().priority(ctx), hints={_job(ctx, 1302).id: task}).run()


@pytest.mark.parametrize(
    ("kind", "lag", "hard", "expect_keep"),
    [
        ("FS", -1470, True, True),
        ("FS", -1469, True, False),
        ("FS", 0, True, False),
        ("FS", 0, False, True),
        ("FF", -1440, True, True),
        ("FF", -1439, True, False),
        ("SS", -1470, True, True),
        ("SS", -1469, True, False),
        ("SF", -1440, True, True),
        ("SF", -1439, True, False),
    ],
)
def test_hint_moves_only_for_proven_commitment_conflict(fleet, kind, lag, hard, expect_keep):
    initial = EngineContext.from_snapshot(fleet)
    a, b = _job(initial, 1301), _job(initial, 1301, 2)
    graph = fleet.sections["graph"]
    release = initial.job_phases[a.job][-1]
    edge = _edge(release, b, kind, lag, hard=hard)
    snapshot = _variant(fleet, graph=replace(graph, edges=graph.edges + (edge,)))
    ctx = EngineContext.from_snapshot(snapshot)
    crew = _people(ctx, 1, 2)
    hinted = _task(a, ctx.shifts[DAY3], crew, day=3)
    defended = _task(b, ctx.shifts[DAY2], crew, day=2)
    assert hinted.start + a.elapsed_minutes - defended.start == 1470
    d = _repair(ctx, hinted, defended=(defended,))
    assert d.placements[b.id].start == defended.start
    assert (d.placements[a.id].start == hinted.start) is expect_keep
    assert (d.kept, d.rehomed, d.hints_deferred) == (int(expect_keep), int(not expect_keep), 0)


def test_kept_reassigned_and_unfilled_hints_count_once_in_final_receipt(fleet):
    ctx = EngineContext.from_snapshot(fleet)
    rows = []
    for line, wall, people in (
        (1301, "06:15", (1, 2)),
        (1302, "06:45", (1, 4)),
        (1303, "07:15", (1, 2, 3)),
    ):
        row = _row(line, day=ctx.shifts[DAY3].start_date, wall=wall, soi=f"FX-{line}-J01", line=line)
        rows.append(replace(row, crew=tuple(f"FX-A1-{n:03}" for n in people)))
    previous = _plan(ctx, rows)
    mapped = defense_for(ctx, previous)
    assert not mapped.defended
    assert len(mapped.other_results) == 3
    assert all(r.outcome == "OUT_OF_HORIZON" for r in mapped.other_results)
    hints = repair_hints(ctx, previous, mapped.defended)
    assert len(hints) == 3
    run, candidate, check = solve(ctx, defense=mapped, repair=True, hints=hints)
    assert check.valid and not check.violations and not check.required_skips, check.violations
    info = candidate.receipt["planning"]
    assert info == run.algorithm_status["planning"]
    assert info["hints"] == 3
    assert info["kept"] == info["rehomed"] == info["deferred"] == 1
    assert info["deferred_phases"] > 1
    decoded = run.best.decode
    assert _job(ctx, 1303).id in decoded.deferred
    a, b = (_job(ctx, line).id for line in (1301, 1302))
    assert decoded.placements[a].start == hints[a].start
    assert decoded.placements[b].start < hints[b].start


@pytest.mark.parametrize("mode", ["SAME_START", "REQUIRED_OVERLAP"])
def test_rehomed_hint_preserves_required_overlap_with_commitment(fleet, mode):
    initial = EngineContext.from_snapshot(fleet)
    a, b = _job(initial, 1301), _job(initial, 1301, 2)
    graph = fleet.sections["graph"]
    edge = _edge(a, b, "CONCURRENT", mode=mode)
    ctx = EngineContext.from_snapshot(
        _variant(fleet, graph=replace(graph, edges=graph.edges + (edge,)))
    )
    hinted = _task(a, ctx.shifts[DAY3], _people(ctx, 1, 2), day=3)
    shift = ctx.shifts[DAY2]
    defended = _task(b, shift, _people(ctx, 4, 5), day=2, start=shift.regular_windows[0][0] + 40)
    d = _repair(ctx, hinted, defended=(defended,))
    assert d.rehomed == 1
    assert d.placements[b.id].start == defended.start
    assert d.placements[a.id].start <= defended.start < d.placements[a.id].end
    if mode == "SAME_START":
        assert d.placements[a.id].start == defended.start
