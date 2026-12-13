"""V6–V8 reconstruct duty from the assignments and the frozen workforce facts."""

from collections import defaultdict
from dataclasses import dataclass

from focus.calendar import shift_containing
from focus.timebase import ceil_minute, from_minute, to_minute

type Item = tuple[int, int, str, int | None, int | None, str | None, bool]


@dataclass(frozen=True, slots=True)
class ReconstructedDuty:
    person: str
    shift_id: str
    items: tuple[Item, ...]


def _open(member):
    if member is None:
        return ()
    spans = list(member.regular_windows)
    if member.ot_window:
        spans.append(member.ot_window)
    merged = []
    for start, end in sorted(spans):
        if merged and start == merged[-1][1]:
            merged[-1] = merged[-1][0], end
        else:
            merged.append((start, end))
    return tuple(merged)


def _fixed(inp, plan, run):
    rows = defaultdict(list)
    snapshot = inp.snapshot
    policy = snapshot.sections["calendars"].shift_policy
    for carry in snapshot.sections["workforce"].locked_duty:
        start = to_minute(carry.start)
        shift = shift_containing(start, policy, snapshot.site)
        rows[carry.person, shift.id if shift else "UNASSIGNED"].append(
            (start, ceil_minute(carry.end), carry.kind, carry.line, None, None, True)
        )
    groups = run.groups
    standalone = not groups
    for a in plan.assignments:
        if standalone:
            groups[run.ident(a.phase)].append(a)
        item = (to_minute(a.start), to_minute(a.end), "WORK", a.phase.job.line, None, a.id, False)
        for seat in a.crew:
            rows[run.person(seat.person), a.shift_id].append(item)
    for key, group in groups.items():
        phase = inp.phases.get(key)
        if not phase or not phase.retained_crew_from:
            continue
        prior = groups.get(phase.retained_crew_from)
        first = min(group, key=lambda a: a.segment)
        shift = inp.shifts.get(first.shift_id)
        if not shift or not prior or any(a.shift_id != first.shift_id for a in prior):
            run.report("V7", "WAIT_DUTY_INFEASIBLE", "PHASE", key)
            continue
        previous = max(prior, key=lambda a: a.end)
        start, end = to_minute(previous.end), to_minute(max(a.end for a in group))
        if previous.end > first.start or previous.phase.job.line != phase.line:
            run.report("V7", "WAIT_DUTY_INFEASIBLE", "PHASE", key)
        for left, right in (*shift.regular_windows, *shift.ot_windows):
            if start < right and left < end:
                wait = (max(start, left), min(right, end), "WAIT", phase.line, None, first.id, False)
                for seat in previous.crew:
                    rows[run.person(seat.person), first.shift_id].append(wait)
    return rows


def _rebuild(inp, plan, run):
    result = {}
    for key, fixed in _fixed(inp, plan, run).items():
        person, shift_id = key
        openings = _open(inp.windows.get(key))
        previous = None
        items = []
        for item in sorted(fixed, key=lambda x: x[:2]):
            start, _, _, line, _, _, locked = item
            if previous and not locked and line is not None:
                origin = previous[3]
                minutes = (
                    inp.rules.unknown
                    if origin is None
                    else inp.rules.same
                    if origin == line
                    else inp.rules.changed
                )
                if minutes is None:
                    run.report("V7", "TRAVEL_ORIGIN_UNKNOWN", "PERSON", person, shift_id)
                elif minutes:
                    for left, right in openings:
                        depart = max(previous[1], left)
                        if depart + minutes <= min(start, right):
                            items.append(
                                (depart, depart + minutes, "TRAVEL", line, origin, None, False)
                            )
                            break
                    else:
                        run.report("V7", "TRANSFER_MISSING", "PERSON", person, shift_id)
            items.append(item)
            previous = item
        result[key] = ReconstructedDuty(person, shift_id, tuple(items))
    return result


def reconstruct(inp, plan):
    from focus.validation.plan import _Run

    return _rebuild(inp, plan, _Run(plan))


def _minutes(member, item):
    if not member:
        return 0, 0
    start, end, *_, locked = item

    def overlap(span):
        return max(0, min(end, span[1]) - max(start, span[0]))

    ot = overlap(member.ot_window) if member.ot_window else 0
    if locked:
        windows = _open(member)
        return (overlap((windows[0][0], windows[-1][1])) - ot if windows else 0), ot
    return sum(map(overlap, member.regular_windows)), ot


def _compare(plan, run, expected):
    # A multiset check prevents duplicate declarations cancelling a missing duty.
    for d in plan.duties:
        person = run.person(d.person)
        key = (
            person,
            d.shift_id,
            to_minute(d.start),
            to_minute(d.end),
            d.kind,
            d.to_line,
            d.from_line,
            d.assignment_id,
        )
        if d.start != from_minute(key[2]) or d.end != from_minute(key[3]) or not expected.get(key):
            run.report("V6", "DUTY_MISMATCH", "PERSON", person, d.shift_id)
            continue
        regular, ot, count = expected[key]
        if (d.regular_minutes, d.ot_minutes) != (regular, ot):
            run.report("V4", "OT_MISREPORTED", "PERSON", person, d.shift_id)
        if count == 1:
            del expected[key]
        else:
            expected[key] = regular, ot, count - 1
    for person, shift_id, _, _, kind, *_ in expected:
        if kind == "TRAVEL":
            run.report("V7", "TRANSFER_MISSING", "PERSON", person, shift_id)
        run.report("V6", "DUTY_MISMATCH", "PERSON", person, shift_id)


def check_duty(inp, plan, run):
    expected = {}
    active = defaultdict(set)
    people = defaultdict(list)
    # Share only the reconstructed person-minutes with E_ECONOMICS. The
    # published CARRY_IN label hides the underlying kind of a locked duty.
    run.travel_plus_wait_minutes = 0
    run.ot_minutes = 0
    for key, row in _rebuild(inp, plan, run).items():
        person, shift_id = key
        member = inp.windows.get(key)
        regular = ot = 0
        run.counts["V6"] += len(row.items)
        run.counts["V7"] += 1
        for item in row.items:
            left, right, kind, line, origin, assignment, locked = item
            people[person].append((left, right))
            r, o = _minutes(member, item)
            regular += r
            ot += o
            if kind in ("WAIT", "TRAVEL"):
                run.travel_plus_wait_minutes += right - left
            run.ot_minutes += o
            declared = "CARRY_IN" if locked else kind
            identity = (person, shift_id, left, right, declared, line, origin, assignment)
            # An identical interval in the same window always has the same budget split.
            expected[identity] = (r, o, expected[identity][2] + 1 if identity in expected else 1)
            if not member:
                # A source carry-in can originate outside the planned shift horizon.
                if not locked:
                    run.report("V7", "NO_ADMITTED_WINDOW", "PERSON", person, shift_id)
                continue
            if not locked and r + o != right - left:
                run.report("V7", "OUTSIDE_ADMITTED_WINDOW", "PERSON", person, shift_id)
            if kind in inp.rules.counted:
                active[member.pool_id].add(person)
        if member:
            if regular > member.regular_cap:
                run.report("V7", "REGULAR_CAP", "PERSON", person, shift_id)
            if ot > member.ot_cap:
                run.report("V7", "OT_CAP", "PERSON", person, shift_id)
            if ot > inp.rules.max_ot:
                run.report("V4", "OT_EXCEEDS_MAXIMUM", "PERSON", person, shift_id)
    _compare(plan, run, expected)
    for person, rows in people.items():
        end = None
        for left, right in sorted(rows):
            if end is not None and left < end:
                run.report("V6", "PERSON_OVERLAP", "PERSON", person, f"overlap at {left}")
            end = right if end is None else max(end, right)
    for pool in inp.pools:
        run.counts["V8"] += 1
        cap = inp.activation_cap(pool)
        used = len(active.get(pool, ()))
        if used > cap:
            run.report("V8", "ACTIVATION_CAP", "POOL", pool, f"{used} > {cap}")
