"""Exercise actual phase demands and named pools rebuilt from two sealed synthetic cuts."""

from datetime import timedelta
from random import Random

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.config import load_settings
from focus.data import datasets
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.engine.crew_selection import choose_crew
from focus.engine.duty_types import LedgerError
from focus.engine.model import EngineContext
from focus.ids import PersonKey
from focus.policy import load_policy_set

S1 = "DEMO:2026-10-26:S1"
S3 = "DEMO:2026-10-26:S3"
THURSDAY = "DEMO:2026-10-29:S1"


def _person(code):
    return PersonKey("DEMO-" + code, "fixture-demo").transport_id


def _acquire(root, run_key):
    cfg = load_settings({})
    store = FixtureStore(root)
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), repo, Snapshots(store))
    cut = FIXTURE_CLOCK.now() - timedelta(minutes=20)
    request = AcquireRequest("fixture", cfg.scope_key, cut, run_key)
    result = acquire_admit(request, deps)
    assert result.outcome == "PROMOTED", result.reject_code
    snapshot = rebuild_from_run(
        result.run_id, repo, deps.policy, request.code_ref, settings=cfg, policy_set=deps.policy_set
    )
    assert snapshot.id == result.snapshot_id
    assert snapshot.payload.raw == deps.snapshots.get(snapshot.id).payload.raw
    return snapshot


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory):
    return _acquire(tmp_path_factory.mktemp("crew-demo"), "crew-demo")


@pytest.fixture(scope="module")
def authorized(tmp_path_factory):
    """Before capture, add an OT receipt, one prior-shift duty and a known future revocation."""
    read = datasets.read_fixture

    def variant(directory, spec):
        receipt, rows = read(directory, spec)
        if spec.name in ("person_team_map", "shift_roster", "mechanic_certs"):
            column = "PERSON_KEY" if spec.name == "shift_roster" else "BEMS_ID"
            seed = next(row for row in rows if row[column] == "DEMO-A1-01")
            if spec.name == "shift_roster":
                rows.append(seed.copy())
            for i in (9, 10, 11):
                row = {**seed, column: f"DEMO-A1-{i:02d}"}
                if spec.name == "shift_roster":
                    row["EVIDENCE_REF"] = row[column]
                rows.append(row)
        elif spec.name == "attendance_shift":
            # One absence visible before the cut. All other clock marks arrive too late.
            absent = next(r for r in rows if r["BEMS_ID"] == "DEMO-A1-03")
            absent["LOAD_TIMESTAMP"] = "2026-10-26T05:35:00"
        elif spec.name == "ot_authorizations":
            rows.append(
                {
                    "TEAM": "PROD-A",
                    "SHIFT_NUMBER": 1,
                    "DATE_FROM": "2026-10-26",
                    "DATE_TO": "2026-10-26",
                    "MINUTES": 60,
                    "AUTHORITY": "DEMO",
                    "EVIDENCE_REF": "OT-60",
                }
            )
        elif spec.name == "carry_in":
            rows.append(
                {
                    "PERSON_KEY": "DEMO-A1-11",
                    "KIND": "OTHER",
                    "LINE_NUMBER": 1301,
                    "SOI": None,
                    "START_UTC": "2026-10-26T09:35:00Z",
                    "END_UTC": "2026-10-26T10:25:00Z",
                    "EVIDENCE_REF": "DEMO-CARRY",
                    "CARRY_IN_KEY": "DEMO-CARRY",
                }
            )
        elif spec.name == "holding_events":
            rows.append(
                dict(
                    rows[0],
                    BEMS_ID="DEMO-A1-09",
                    CERT_CODE="A",
                    OBSERVED_AT_UTC="2026-10-26T09:30:00Z",
                    EFFECTIVE_AT_UTC="2026-10-26T11:00:00Z",
                    EVIDENCE_REF="DEMO-REVOKE",
                    HOLDING_EVENT_KEY="DEMO-REVOKE",
                )
            )
        if spec.name in ("ot_authorizations", "carry_in"):
            receipt = {**receipt, "certified_empty": False}
        return receipt, rows

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(datasets, "read_fixture", variant)
        return _acquire(tmp_path_factory.mktemp("crew-ot"), "crew-ot")


def _phase(ctx, line, code, kind="WORK"):
    (phase,) = (
        p
        for p in ctx.phases.values()
        if p.line == line
        and p.key.job.native_id == f"DEMO-{line}-{code}"
        and p.kind == kind
        and p.ordinal == 0
    )
    return phase


def _try(ctx, ledger, phase, shift, offset, *, exact=None, tools=(), ot=0):
    """Ask only the calendar and crew authorities. The decoder owns predecessor placement."""
    start = shift.start + offset
    assert ctx.calendar.eligible(phase.line, shift).status == "allowed"
    assert shift.valid_start(start)
    _, segments = shift.advance(start, phase.elapsed_minutes, ot)
    (demand,) = phase.role_demands
    pool = ctx.pool_for(demand.team, shift)
    return choose_crew(
        ctx,
        ledger,
        phase_id=phase.id,
        assignment_id=phase.id,
        line=phase.line,
        team=demand.team,
        shift_id=shift.id,
        pool_id=pool.id,
        count=demand.count,
        bundle=demand.bundle,
        segments=segments,
        exact_crew=exact,
        tools=tools,
        window=(shift.start, max([shift.end, *(b for _, b in shift.ot_windows)])),
    )


def _book(ctx, ledger, phase, shift, offset, **options):
    choice, reason = _try(ctx, ledger, phase, shift, offset, **options)
    assert choice is not None, reason
    assert reason == ("EXACT_CREW" if options.get("exact") else "SELECTED")
    assert len(set(choice.crew)) == phase.role_demands[0].count
    ledger.commit(choice.booking)
    return choice


def _reject(expected, result):
    choice, reason = result
    assert choice is None and reason.split(":", 1)[0] == expected, reason


def test_a34_rostered_mechanics_need_no_early_clock_marks(snapshot):
    ctx = EngineContext.from_snapshot(snapshot)
    shift = ctx.shifts[S1]
    pool = ctx.pool_for("PROD-A", shift)
    assert not snapshot.sections["workforce"].attendance
    assert pool.basis == "ROSTER"
    assert ctx.pool_members(pool.id) == {_person(f"A1-{n:02d}") for n in range(1, 9)}
    book = snapshot.sections["pools"].book
    for person in ctx.pool_members(pool.id):
        row = book.member(pool.id, person)
        assert row.basis == "SCHEDULED_ROSTER" and not row.admitted_presence
        assert ctx.windows[person, S1].regular_cap == 430
    ledger = ctx.new_ledger()
    a, b = _phase(ctx, 1301, "A1"), _phase(ctx, 1302, "B1")
    first = _book(ctx, ledger, a, shift, 15)
    _reject("PERSON_OVERLAP", _try(ctx, ledger, b, shift, 15, exact=first.crew))
    second = _book(ctx, ledger, b, shift, 15)
    assert set(first.crew).isdisjoint(second.crew)
    assert ledger.active(pool.id) == set(first.crew + second.crew)
    assert all(ledger.duty_minutes(p, S1) == (120, 0) for p in ledger.active(pool.id))


def test_a34_three_qualified_or_wait_and_no_borrowing(snapshot):
    # ROOT5 has a conditional material floor on Oct 28. Evaluate its forecast crew on Oct 29.
    ctx = EngineContext.from_snapshot(snapshot, "FORECAST")
    shift = ctx.shifts[THURSDAY]
    root = _phase(ctx, 1305, "ROOT5")
    qualified = tuple(_person(f"A1-{i:02d}") for i in (5, 6, 7))
    ledger = ctx.new_ledger()
    for code, proposal in (
        ("CREW_SIZE_MISMATCH", qualified[:2]),
        ("CREW_DUPLICATE_PERSON", (*qualified[:2], qualified[0])),
        ("NOT_POOL_MEMBER", (*qualified[:2], _person("B1-01"))),
        ("NOT_POOL_MEMBER", (*qualified[:2], _person("A2-05"))),
        ("NOT_QUALIFIED", (*qualified[:2], _person("A1-08"))),
    ):
        _reject(code, _try(ctx, ledger, root, shift, 15, exact=proposal))
    assert not ledger.all_items()
    other = _book(ctx, ledger, _phase(ctx, 1301, "FGI"), shift, 15, exact=qualified[:1])
    _reject("CREW_UNAVAILABLE", _try(ctx, ledger, root, shift, 15))
    assert list(ledger.bookings()) == [other.booking.assignment_id]
    selected = _book(ctx, ledger, root, shift, 60)
    assert set(selected.crew) == set(qualified) and selected.qualified == 3
    assert selected.booking.segments == ((shift.start + 60, shift.start + 150, False),)


def test_a33_a37_inspectors_shared_across_aircraft_and_parallel_buyoffs(snapshot):
    ctx = EngineContext.from_snapshot(snapshot)
    ledger = ctx.new_ledger()
    shift = ctx.shifts[THURSDAY]
    pool = ctx.pool_for("QA", shift)
    assert len(ctx.pool_members(pool.id)) == 4 and ctx.pool_caps[pool.id] == 3
    final = _book(ctx, ledger, _phase(ctx, 1303, "ROOT3", "FINAL_QA"), shift, 15)
    branch = _book(ctx, ledger, _phase(ctx, 1303, "ROOT3", "OTHER_BUYOFF"), shift, 15)
    assert final.qualified == branch.qualified == 2
    assert ledger.active(pool.id) == {_person("Q1-01"), _person("Q1-02")}
    next_final = _phase(ctx, 1304, "ROOT4", "FINAL_QA")
    _reject("CREW_UNAVAILABLE", _try(ctx, ledger, next_final, shift, 15))
    _reject("PERSON_OVERLAP", _try(ctx, ledger, next_final, shift, 15, exact=final.crew))
    _reject("TRAVEL_INFEASIBLE", _try(ctx, ledger, next_final, shift, 49, exact=branch.crew))
    following = _book(ctx, ledger, next_final, shift, 50)
    assert following.crew == branch.crew
    assert ledger.duty_minutes(following.crew[0], shift.id) == (20 + 15 + 45, 0)
    assert len(ledger.active(pool.id)) == 2


def test_a22_cutoff_equality_allowed_plus_one_rejected(authorized):
    ctx = EngineContext.from_snapshot(authorized)
    ledger = ctx.new_ledger()
    shift = ctx.shifts[S1]
    assert shift.cutoff_coord == 400 and shift.cutoff_instant == shift.start + 465
    assert shift.valid_start(shift.cutoff_instant - 1)
    assert shift.valid_start(shift.cutoff_instant)
    assert not shift.valid_start(shift.cutoff_instant + 1)
    assert not shift.valid_start(shift.start + 180)  # protected break
    fgi = _phase(ctx, 1301, "FGI")
    choice = _book(ctx, ledger, fgi, shift, 465)
    assert ledger.duty_minutes(choice.crew[0], S1) == (30, 0)


def test_a22_ot_does_not_move_cutoff(snapshot, authorized):
    ctx = EngineContext.from_snapshot(authorized)
    shift = ctx.shifts[S1]
    person = _person("A1-01")
    assert ctx.windows[person, S1].ot_cap == 60
    normal = EngineContext.from_snapshot(snapshot)
    assert normal.windows[person, S1].ot_cap == 0
    assert normal.shifts[S1].cutoff_instant == shift.cutoff_instant
    late = shift.cutoff_instant + 1
    assert shift.advance(late, 40, 60) is not None and not shift.valid_start(late)
    ledger = ctx.new_ledger()
    _book(ctx, ledger, _phase(ctx, 1302, "FGI"), shift, 465, exact=(person,), ot=60)
    assert ledger.duty_minutes(person, S1) == (30, 10)


def test_a35_count_both_transfers_once_against_authorized_minutes(snapshot, authorized):
    def book_day(source):
        ctx = EngineContext.from_snapshot(source)
        ledger = ctx.new_ledger()
        shift = ctx.shifts[S1]
        pool = ctx.pool_for("PROD-A", shift)
        person = _person("A1-01")

        def reserve(label, line, *spans):
            slots = tuple((shift.start + a, shift.start + b, a >= 510) for a, b in spans)
            ledger.book(label, (person,), line, S1, pool.id, slots)

        reserve("first", 1301, (15, 165))
        reserve("second", 1302, (200, 285))
        reserve("return", 1301, (330, 495), (510, 530))
        return ledger, person

    ledger, person = book_day(authorized)
    items = ledger.shift_items(person, S1)
    assert [i.minutes for i in items if i.kind == "TRAVEL"] == [15, 15]
    assert sum(i.minutes for i in items if i.kind == "WORK") == 420
    assert ledger.duty_minutes(person, S1) == (430, 20)
    with pytest.raises(LedgerError, match="OUTSIDE_ADMITTED_WINDOW"):
        book_day(snapshot)


def test_a36_full_budget_and_locked_history_cross_shift_labels(authorized):
    ctx = EngineContext.from_snapshot(authorized)
    ledger = ctx.new_ledger()
    shift = ctx.shifts[S1]
    pool = ctx.pool_for("PROD-A", shift)
    (locked,) = ledger.all_items()
    assert locked.locked and locked.person == _person("A1-11")
    assert locked.shift_id == "DEMO:2026-10-25:S3"
    assert (locked.start, locked.end) == (shift.start - 25, shift.start + 25)
    _reject(
        "PERSON_OVERLAP", _try(ctx, ledger, _phase(ctx, 1301, "FGI"), shift, 15, exact=(locked.person,))
    )
    assert ledger.all_items() == [locked]
    person = _person("A1-01")
    _, spans = shift.advance(shift.start + 15, 490, 60)
    a, b, ot = spans[-1]
    with pytest.raises(LedgerError, match="OUTSIDE_ADMITTED_WINDOW"):
        ledger.book("one-extra", (person,), 1301, S1, pool.id, (*spans[:-1], (a, b + 1, ot)))
    ledger.book("full", (person,), 1301, S1, pool.id, spans)
    assert ledger.duty_minutes(person, S1) == (430, 60)


def test_a37_a38_distinct_roster_with_absence_and_duplicate_caps_at_eight(authorized):
    ctx = EngineContext.from_snapshot(authorized)
    ledger = ctx.new_ledger()
    shift = ctx.shifts[S1]
    pool = ctx.pool_for("PROD-A", shift)
    expected = {_person(f"A1-{i:02d}") for i in range(1, 12) if i != 3}
    assert ctx.pool_members(pool.id) == expected
    assert [(person, reason) for person, reason, _ in pool.excluded] == [(_person("A1-03"), "ABSENT")]
    assert pool.cap_denominator_n["EXECUTABLE"] == 10 and ctx.pool_caps[pool.id] == 8
    crew = tuple(sorted(expected - {_person("A1-09"), _person("A1-11")}))
    ledger.book("eight", crew, 1301, S1, pool.id, ((shift.start + 15, shift.start + 45, False),))
    before = ledger.all_items()
    fgi = _phase(ctx, 1301, "FGI")
    _reject("ACTIVATION_CAP", _try(ctx, ledger, fgi, shift, 45, exact=(_person("A1-11"),)))
    assert ledger.active(pool.id) == set(crew) and ledger.all_items() == before
    reuse = _book(ctx, ledger, fgi, shift, 45)
    assert reuse.crew[0] in crew and ledger.active(pool.id) == set(crew)


def test_a37_virtual_support_is_never_selected_for_execution(snapshot):
    execution = EngineContext.from_snapshot(snapshot)
    forecast = EngineContext.from_snapshot(snapshot, "FORECAST")
    shift = execution.shifts[S1]
    phase = _phase(execution, 1306, "MHE6")
    pool = execution.pool_for("MHE", shift)
    assert execution.pool_caps[pool.id] == 0 and forecast.pool_caps[pool.id] == 8
    assignment = _book(forecast, forecast.new_ledger(), phase, shift, 15)
    assert assignment.qualified == 10 and assignment.crew[0] in forecast.pool_members(pool.id)
    ledger = execution.new_ledger()
    _reject("NOT_POOL_MEMBER", _try(execution, ledger, phase, shift, 15, exact=assignment.crew))
    _reject("CREW_UNQUALIFIED", _try(execution, ledger, phase, shift, 15))
    assert not ledger.all_items()


def test_a39_a40_common_arrival_middle_insertion_and_tool_rollback(snapshot):
    ctx = EngineContext.from_snapshot(snapshot, tool_capacity={"TEST-STAND": 1})
    ledger = ctx.new_ledger()
    shift = ctx.shifts[S1]
    a, b, c = _phase(ctx, 1301, "A1"), _phase(ctx, 1302, "B1"), _phase(ctx, 1301, "A2")
    pair = (_person("A1-05"), _person("A1-06"))
    _book(ctx, ledger, a, shift, 15, exact=pair, tools=("TEST-STAND",))
    _book(ctx, ledger, c, shift, 345, exact=pair)
    original = ledger.all_items()
    _reject("TOOL_UNAVAILABLE", _try(ctx, ledger, b, shift, 15, tools=("TEST-STAND",)))
    _reject("TRAVEL_INFEASIBLE", _try(ctx, ledger, b, shift, 149, exact=pair))
    assert ledger.all_items() == original
    middle = _book(ctx, ledger, b, shift, 150, exact=pair, tools=("TEST-STAND",))
    assert middle.booking.segments == (
        (shift.start + 150, shift.start + 180, False),
        (shift.start + 200, shift.start + 290, False),
    )
    # Ten minutes before lunch cannot hold a transfer. Both people travel after lunch.
    for person in pair:
        transfers = [i for i in ledger.shift_items(person, S1) if i.kind == "TRAVEL"]
        assert [
            (t.origin_line, t.line, t.start - shift.start, t.end - shift.start) for t in transfers
        ] == [(1301, 1302, 135, 150), (1302, 1301, 330, 345)]
        assert ledger.duty_minutes(person, S1) == (120 + 120 + 90 + 30, 0)
    ledger.remove(middle.booking.assignment_id)
    assert ledger.all_items() == original
    _book(ctx, ledger, b, shift, 150, exact=pair, tools=("TEST-STAND",))


def test_a41_ready_scarcity_then_same_aircraft_affinity(snapshot):
    ctx = EngineContext.from_snapshot(snapshot)
    shift = ctx.shifts[S3]
    ledger = ctx.new_ledger()
    a, specialist = _phase(ctx, 1301, "A1"), _phase(ctx, 1302, "B2")
    ctx.set_ready(S3, (a.id, specialist.id))
    assert ctx.crew_reserve() == {(_person("A3-03"), S3): 1}
    _book(ctx, ledger, _phase(ctx, 1301, "FGI"), shift, 15, exact=(_person("A3-01"),))
    choice = _book(ctx, ledger, a, shift, 45)
    assert choice.crew == (_person("A3-01"), _person("A3-02"))
    keys = dict(choice.preference)
    assert keys[_person("A3-01")][:4] == (0, 1, 0, 30)
    assert keys[_person("A3-02")][:4] == (0, 1, 1, 0)
    assert keys[_person("A3-03")][:2] == (1, 2)
    ctx.set_ready(S3, (a.id,))
    assert not ctx.crew_reserve()

    # S1 has enough activation room for a fresh pair. Prior affinity now wins
    # over lower duty even without the active-first fallback used by S3.
    ledger = ctx.new_ledger()
    shift = ctx.shifts[S1]
    same = _person("A1-01")
    _book(ctx, ledger, _phase(ctx, 1301, "FGI"), shift, 15, exact=(same,))
    selected = _book(ctx, ledger, a, shift, 45)
    assert selected.crew[0] == same
    assert all(dict(selected.preference)[p][1] == 1 for p in selected.crew)


def test_whole_shift_memo_matches_captured_revocation_boundaries(authorized):
    ctx = EngineContext.from_snapshot(authorized)
    shift = ctx.shifts[S1]
    window = shift.start, shift.end + 60
    demand = _phase(ctx, 1301, "A1").role_demands[0]
    person = _person("A1-09")
    assert not ctx.qualifies(person, demand.bundle, *window)
    assert ctx.qualifies_within(person, demand.bundle, window, shift.start + 15, shift.start + 60)
    assert not ctx.qualifies_within(person, demand.bundle, window, shift.start + 15, shift.start + 61)
    rng = Random(13017)
    members = sorted(ctx.pool_members(ctx.pool_for("PROD-A", shift).id))
    roles = [
        demand,
        _phase(ctx, 1301, "A2").role_demands[0],
        _phase(ctx, 1305, "ROOT5").role_demands[0],
    ]
    for _ in range(500):
        member, role = rng.choice(members), rng.choice(roles)
        start, end = sorted(rng.sample(range(window[0], window[1] + 1), 2))
        assert ctx.qualifies_within(member, role.bundle, window, start, end) == ctx.qualifies(
            member, role.bundle, start, end
        )
