"""Industrial engineering feedback from verified work clocks, independent of scoring."""

from collections import defaultdict
from datetime import timedelta
from fractions import Fraction
from heapq import heappush, heapreplace

from focus.codec import canonical_bytes, decode_canonical
from focus.contracts.evaluation import MAX_IE_SIGNALS, Overruns, Signal

_MICROSECOND = timedelta(microseconds=1)


def _gap(actual, standard):
    return max(Fraction(), actual - standard) if standard else None


def phase_overruns(window, intervals, *, elapsed, labor, owners, phases):
    """Compare effective intervals, sorted by start, with this shift's snapshot.

    Count the union of active clock time once for elapsed flow and once per
    person for labor. Never count breaks between charges as slow work. The wall
    shift bounds both measures because a later plan can quote remaining time.
    """
    through = {}
    flow, effort = defaultdict(int), defaultdict(int)
    for row in intervals:
        key = row.work
        if not owners.get(key) or not (elapsed.get(key) or labor.get(key)):
            continue
        start, end = max(row.start, window.start), min(row.end, window.end)
        state = phases.get(key)
        if state and state.completed_at:
            end = min(end, state.completed_at)
        elif state and (state.withdrawn or state.disposition_unknown):
            continue
        if end <= start:
            continue
        for identity, totals in ((key, flow), ((key, row.person), effort)):
            lo = max(start, through.get(identity, start))
            if lo < end:
                totals[key] += (end - lo) // _MICROSECOND
                through[identity] = end

    counts, queues = defaultdict(int), defaultdict(list)
    for key, micros in flow.items():
        active = Fraction(micros, 60_000_000)
        people = Fraction(effort[key], 60_000_000)
        standard = elapsed.get(key)
        budget = labor.get(key)
        extra_flow, extra_labor = _gap(active, standard), _gap(people, budget)
        if not (extra_flow or extra_labor):
            continue
        owner = owners[key]
        counts[owner] += 1
        queue = queues[owner]
        rank = (extra_flow or 0, extra_labor or 0, key.id)
        if len(queue) == MAX_IE_SIGNALS and rank <= queue[0][0]:
            continue
        state = phases.get(key)
        done = state and state.completed_at and state.completed_at <= window.end
        signal = Signal(
            job=key.job.id,
            phase=key.id,
            line=key.job.line,
            soi=key.job.native_id,
            revision=key.job.revision,
            phase_kind=key.kind,
            ordinal=key.ordinal,
            status="COMPLETED" if done else "IN_PROGRESS",
            standard_elapsed=standard,
            actual_elapsed=active,
            gap_elapsed=extra_flow,
            standard_person_minutes=budget,
            actual_person_minutes=people,
            gap_person_minutes=extra_labor,
        )
        if len(queue) < MAX_IE_SIGNALS:
            heappush(queue, (rank, signal))
        else:
            heapreplace(queue, (rank, signal))
    return {
        team: Overruns(counts[team], tuple(s for _, s in sorted(queue, reverse=True)))
        for team, queue in queues.items()
    }


def read_signals(stored_shift):
    """Read a scoped TeamShift projection, including opaque replayed evidence."""
    value = (stored_shift.shift.loss_by_cause or {}).get("ie_feedback")
    if value is None or isinstance(value, Overruns):
        return value
    return decode_canonical(canonical_bytes(value), Overruns)
