"""Predeclared booking requests against a single ledger for the whole synthetic cut.

The fixture specifies offsets. It neither searches candidate starts nor calculates
delivery or verifies all constraint groups. All choices of people use choose_crew.
"""

from collections import Counter, defaultdict
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.codec import canonical_bytes, content_sha256
from focus.engine.crew_selection import choose_crew
from focus.engine.inspection_duty import commit_inspection
from focus.engine.model import EngineContext
from focus.ids import digest_id

load_cut = import_module("evidence.13.crew_cut").load_cut


def trial(snapshot):
    ctx = EngineContext.from_snapshot(snapshot, tool_capacity={"TEST-STAND": 1})
    ledger = ctx.new_ledger()
    phases = {
        (p.line, p.key.job.native_id.split("-")[-1], p.kind, p.ordinal): p
        for p in ctx.phases.values()
        if p.kind != "RELEASE"
    }
    assert len(phases) == sum(p.kind != "RELEASE" for p in ctx.phases.values())
    blocked = defaultdict(list)
    for gap in snapshot.gaps:
        if gap.effect in {"BLOCKS_EXECUTABLE", "BLOCKS_ALL_PLANS"}:
            assert gap.scope == "JOB", gap
            blocked[gap.entity_key].append(gap.code)
    shifts = [q for q in ctx.line_shifts(1303) if q.start >= ctx.cutoff_minute]
    roster = snapshot.sections["workforce"]
    names = {p.id: p.bems_id for p in roster.people.values()}
    placed, failures, sample = {}, Counter(), []
    lines = sorted({p.line for p in phases.values() if p.key.job.native_id.endswith("-ROOT3")})
    assert len(lines) == len(shifts) + 1 == 45

    def probe(line, job, slot, offset, kind="WORK", i=0, *, stand=False, reject=None):
        p = phases[line, job, kind, i]
        shift = shifts[slot]
        assert ctx.dispositions[p.job] == "ADMITTED" and p.job not in blocked
        assert ctx.calendar.eligible(line, shift).status == "allowed"
        start = shift.start + offset
        assert shift.valid_start(start), (line, job, shift.id, offset)
        end, spans = shift.advance(start, p.elapsed_minutes, 0)
        (role,) = p.role_demands
        pool = ctx.pool_for(role.team, shift)
        ctx.set_ready(shift.id, (p.id,))
        assignment = digest_id("ASG", (snapshot.id, p.id, start))
        choice, reason = choose_crew(
            ctx,
            ledger,
            phase_id=p.id,
            assignment_id=assignment,
            line=line,
            team=role.team,
            shift_id=shift.id,
            pool_id=pool.id,
            count=role.count,
            bundle=role.bundle,
            segments=spans,
            tools=("TEST-STAND",) if stand else (),
            window=(shift.start, shift.end),
        )
        if reject:
            assert choice is None and reason.partition(":")[0] == reject, (line, job, reason)
            assert ledger.booking(assignment) is None
            failures[reject] += 1
            return
        assert choice is not None, (line, job, kind, shift.id, offset, reason)
        assert p.id not in placed
        if kind == "IP_QA":
            commit_inspection(ledger, p, choice.booking, shift, placed)
        else:
            ledger.commit(choice.booking)
        placed[p.id] = assignment
        if slot < 2:
            sample.append(
                dict(
                    line=line,
                    job=job,
                    kind=kind,
                    shift=shift.id,
                    offset=offset,
                    end_offset=end - shift.start,
                    crew=[names[c] for c in choice.crew],
                )
            )

    def rework(line, slot, offset):
        probe(line, "NC3", slot, offset, stand=True)
        end, _ = shifts[slot].advance(
            shifts[slot].start + offset, phases[line, "NC3", "WORK", 0].elapsed_minutes, 0
        )
        probe(line, "PU3", slot, end - shifts[slot].start, stand=True)

    def root(line, slot, offsets):
        for (kind, i), offset in zip(
            (
                ("WORK", 0),
                ("IP_QA", 0),
                ("WORK", 1),
                ("IP_QA", 1),
                ("WORK", 2),
                ("FINAL_QA", 0),
                ("OTHER_BUYOFF", 0),
            ),
            offsets,
            strict=True,
        ):
            probe(line, "ROOT3", slot, offset, kind, i)

    # This synthetic stand is common to PROD-A and PROD-B. First occupy it
    # with the two repairs, then verify rejection for an otherwise free team.
    rework(lines[0], 0, 15)
    probe(1301, "A1", 0, 15, stand=True, reject="TOOL_UNAVAILABLE")
    probe(1301, "A1", 0, 119, stand=True)
    probe(1302, "B1", 0, 15)
    probe(1302, "B2", 0, 135)
    probe(1302, "FGI", 0, 275)
    probe(1301, "A2", 1, 15)
    probe(1301, "FGI", 1, 105)
    probe(1304, "PRE4", 1, 15)
    probe(1304, "ROOT4", 1, 75)
    root(lines[0], 0, [119, 159, 200, 240, 265, 330, 330])
    rework(lines[1], 0, 345)
    for slot, line in enumerate(lines[1:-1], start=1):
        # Night shift QA may only activate one person. Its two final
        # inspections are sequential, even though the branches are parallel.
        branch = 225 if shifts[slot].number == 3 else 160
        root(line, slot, [15, 55, 75, 115, 140, 160, branch])
        if slot == 1:
            probe(1304, "ROOT4", slot, 160, "FINAL_QA", reject="CREW_UNAVAILABLE")
            probe(1304, "ROOT4", slot, 330, "FINAL_QA")
        if slot + 1 < len(shifts):
            rework(lines[slot + 1], slot, 200)
    # The last root uses spare late-shift capacity. Resume the last
    # segment in a later label, respecting the regular start cutoff.
    last = lines[-1]
    rework(last, 1, 350)
    probe(last, "ROOT3", 3, 350)
    probe(last, "ROOT3", 3, 390, "IP_QA")
    probe(last, "ROOT3", 3, 410, "WORK", 1)
    probe(last, "ROOT3", 3, 450, "IP_QA", 1)
    probe(last, "ROOT3", 4, 350, "WORK", 2)
    probe(last, "ROOT3", 4, 370, "FINAL_QA")
    probe(last, "ROOT3", 4, 370, "OTHER_BUYOFF")
    assert not ledger.problems and not roster.attendance
    assert {p.id for p in phases.values() if p.job not in blocked} == placed.keys()
    return audit(ctx, ledger, placed, blocked, dict(failures), sample)


def audit(ctx, ledger, placed, blocked, failures, sample):
    # Inspect booking segments by individual and physical minute. Derive
    # headcounts, travel and stand occupancy without asking the ledger.
    occupied, heads, duties = defaultdict(set), defaultdict(set), Counter()
    stand_minutes = set()
    anchors, routes = defaultdict(list), defaultdict(list)
    expected_stand = set()
    for pid, ident in placed.items():
        b, p = ledger.booking(ident), ctx.phases[pid]
        (role,) = p.role_demands
        assert len(set(b.crew)) == len(b.crew) == role.count
        assert sum(end - start for start, end, _ in b.segments) == p.elapsed_minutes
        pool = ctx.pool_for(role.team, b.shift_id)
        assert pool.id == b.pool_id
        for person in b.crew:
            assert person in pool.purpose_members["EXECUTABLE"]
            assert (
                ctx.eligibility.check_bundle(
                    person, role.bundle, b.segments[0][0], b.segments[-1][1]
                ).status
                == "allowed"
            )
            heads[pool.id].add(person)
            for a, z, ot in b.segments:
                assert not ot
                assert occupied[person].isdisjoint(range(a, z))
                occupied[person].update(range(a, z))
                duties[person, b.shift_id] += z - a
                anchors[person, b.shift_id].append((a, z, p.line))
                assert any(l <= a < z <= r for l, r in ctx.windows[person, b.shift_id].regular)
        if b.tools:
            used = range(b.segments[0][0], b.segments[-1][1])
            assert stand_minutes.isdisjoint(used)
            stand_minutes.update(used)
            expected_stand.add((ident, "TEST-STAND", used.start, used.stop))
    travel = Counter()
    for row in ledger.all_items():
        if row.kind == "TRAVEL":
            assert row.end - row.start == 15 and row.origin_line != row.line
            assert occupied[row.person].isdisjoint(range(row.start, row.end))
            occupied[row.person].update(range(row.start, row.end))
            travel[row.person, row.shift_id] += 15
            routes[row.person, row.shift_id].append((row.start, row.end, row.origin_line, row.line))
    for key, work in duties.items():
        person, shift = key
        expected = []
        sequence = sorted(anchors[key])
        for (_, end, origin), (start, _, target) in zip(sequence, sequence[1:]):
            if origin == target:
                continue
            walk = next(
                max(end, left)
                for left, right in ctx.windows[key].regular
                if max(end, left) + 15 <= min(right, start)
            )
            expected.append((walk, walk + 15, origin, target))
        assert routes[key] == expected
        assert work + travel[key] <= ctx.shifts[shift].regular_cap
        assert ledger.duty_minutes(person, shift) == (work + travel[key], 0)
    for pool, people in heads.items():
        assert people == ledger.active(pool)
        assert len(people) <= 85 * len(ctx.pools[pool].purpose_members["EXECUTABLE"]) // 100
    planned = {ctx.phases[pid].job for pid in placed}
    completed = {job for job, status in ctx.dispositions.items() if status == "VERIFIED_COMPLETE"}
    assert not (set(blocked) & planned or completed & planned or set(blocked) & completed)
    assert set(ctx.jobs) == planned | completed | set(blocked)
    assert len(ledger.tools.reservations()) == 91
    assert set(ledger.tools.reservations()) == expected_stand
    assert set(travel) <= set(duties)
    assert failures == {"TOOL_UNAVAILABLE": 1, "CREW_UNAVAILABLE": 1}
    return dict(
        scope="Synthetic fixed booking probes only",
        snapshot_id=ctx.snapshot.id,
        attendance_marks=0,
        roster_people_used=len(occupied),
        pool_shifts=len(heads),
        aircraft=len(ctx.snapshot.census.lines),
        aircraft_with_bookings=len({ctx.phases[pid].line for pid in placed}),
        jobs=len(ctx.jobs),
        complete=len(completed),
        jobs_with_bookings=len(planned),
        blocked={ctx.jobs[job].key.native_id: sorted(codes) for job, codes in blocked.items()},
        phases=len(ctx.phases),
        bookings=len(placed),
        booked_by_kind=Counter(ctx.phases[pid].kind for pid in placed),
        shift_count=len({shift for person, shift in duties}),
        simulated_rejections=failures,
        work_person_minutes=sum(duties.values()),
        travel_person_minutes=sum(travel.values()),
        stand_minutes=len(stand_minutes),
        stand_reservations=len(ledger.tools.reservations()),
        duty_sha256=content_sha256(ledger.all_items()),
        sample=sample,
    )


def run():
    with TemporaryDirectory() as root:
        began = perf_counter_ns()
        cut = load_cut(Path(root))
        ready = perf_counter_ns()
        first = trial(cut)
        done = perf_counter_ns()
        assert trial(cut) == first
        again = perf_counter_ns()
        return {
            **first,
            "prepare_cut_and_replay_us": (ready - began) // 1000,
            "book_and_audit_us": (done - ready) // 1000,
            "repeat_book_and_audit_us": (again - done) // 1000,
        }


if __name__ == "__main__":
    print(canonical_bytes(run()).decode())
