"""V1, V3, V4 and V5 from phase, shift, roster and individual holding evidence."""

from datetime import timedelta

from focus.calendar import parse_shift_id
from focus.codec import content_sha256
from focus.contracts.runs import DurationEstimate
from focus.ids import digest_id
from focus.timebase import ceil_minute, from_minute, to_minute


def _evidence(inp, person, groups, start, end):
    """Each AND group needs one individual holding covering the entire phase."""
    ids = []
    for group in groups:
        for code in group:
            match = next(
                (
                    h.id
                    for h in inp.holdings.get((person, code), ())
                    if h.valid_from is not None
                    and h.valid_from <= start
                    and (
                        (h.validity == "PERPETUAL" and h.valid_to is None)
                        or (h.validity == "BOUNDED" and h.valid_to is not None and h.valid_to >= end)
                    )
                    and (h.revoked_at is None or h.revoked_at >= end)
                    and not any(a < end and b > start for a, b in h.revoked_windows)
                ),
                None,
            )
            if match is not None:
                ids.append(match)
                break
        else:
            return None
    return tuple(ids)


def _crew(inp, phase, group, run):
    run.counts["V5"] += len(group)
    snap = inp.snapshot
    first, last = group[0], group[-1]
    if not phase.role_demands:
        run.report("V5", "ROLE_DEMAND_MISSING", "PHASE", phase.id)
        return
    (demand,) = phase.role_demands
    facts = snap.sections["qualifications"]
    if phase.kind == "WORK":
        req = facts.requirements.get(phase.job)
        bundle = req.bundle if req else None
        bundle_id = req.bundle_id if req else None
        team, role = snap.census.by_id[phase.job].team, "MECHANIC"
        estimate = snap.sections["durations"].estimates[phase.job]
        count = estimate.crew_size or 0
    else:
        bundle, bundle_id = facts.inspector, inp.inspector_id
        team, role, count = inp.rules.inspector_team, "INSPECTOR", 1
    if count <= 0 or demand.count <= 0:
        run.report("V5", "CREW_DEMAND_UNAVAILABLE", "PHASE", phase.id)
    if (team, role, count) != (demand.team, demand.role, demand.count):
        run.report("V5", "ROLE_MISMATCH", "PHASE", phase.id)
    known = bundle is not None and bundle.census != "unknown" and bundle_id is not None
    if not known:
        run.report("V5", "REQUIREMENTS_UNKNOWN", "PHASE", phase.id)
    for a in group:
        if len(a.crew) != count:
            run.report("V5", "CREW_SIZE_MISMATCH", "ASSIGNMENT", a.id)
        if len({m.person for m in a.crew}) != len(a.crew):
            run.report("V5", "CREW_DUPLICATE_PERSON", "ASSIGNMENT", a.id)
        if a.crew != first.crew:
            run.report("V5", "ROLE_MISMATCH", "ASSIGNMENT", a.id, "crew changed within a phase")
        pool_id = run.pool(a.pool)
        pool = inp.pools.get(pool_id)
        shift = inp.shifts.get(a.shift_id)
        if pool is None:
            run.report("V5", "POOL_MISSING", "ASSIGNMENT", a.id)
        if (
            not shift
            or a.pool.team != team
            or a.pool.site != snap.site
            or a.pool.source_run_id != snap.source_run_id
            or a.pool.shift_date != shift.start_date
            or a.pool.shift_number != shift.number
            or not pool
            or pool.shift_id != a.shift_id
            or a.pool != pool.key
        ):
            run.report("V5", "POOL_KEY_MISMATCH", "ASSIGNMENT", a.id)
        for seat in a.crew:
            person = run.person(seat.person)
            if seat.role != role:
                run.report("V5", "ROLE_MISMATCH", "PERSON", person, a.id)
            if inp.purpose == "EXECUTABLE" and (
                person in inp.synthetic or seat.person.namespace.startswith("virtual:")
            ):
                run.report("V5", "SYNTHETIC_IN_EXECUTABLE", "PERSON", person, a.id)
            if person not in inp.members.get(pool_id, ()):
                run.report("V5", "NOT_POOL_MEMBER", "PERSON", person, a.id)
            if person not in snap.sections["workforce"].people and person not in inp.synthetic:
                run.report("V5", "CANDIDATE_ONLY_ROSTER", "PERSON", person, a.id)
            member = inp.windows.get((person, a.shift_id))
            if (
                not member
                or member.availability_id != seat.availability_id
                or member.pool_id != pool_id
            ):
                run.report("V5", "NO_AVAILABILITY", "PERSON", person, a.id)
            if member and inp.purpose != "EXECUTABLE" and member.basis != "ATTENDANCE_CONFIRMED":
                label = "VIRTUAL_SUPPORT_POOL" if person in inp.synthetic else member.basis
                run.require_labels(phase.id, (label,))
            if not known:
                continue
            ids = _evidence(inp, person, bundle.groups, first.start, last.end)
            if ids is None:
                run.report("V5", "NOT_QUALIFIED", "PERSON", person, a.id)
            code = "CERT_BUNDLE_HELD" if bundle.groups else "AFFIRMATIVELY_NONE"
            if ids is None or seat.qualification_sha != content_sha256(
                {
                    "person": person,
                    "bundle": bundle_id,
                    "start": to_minute(first.start),
                    "end": to_minute(last.end),
                    "holdings": ids,
                    "code": code,
                }
            ):
                run.report("V5", "CERT_EVIDENCE_FORGED", "PERSON", person, a.id)


def _calendar(inp, phase, group, run):
    run.counts["V3"] += 1
    run.counts["V4"] += len(group)
    first = group[0]
    snap = inp.snapshot
    cal = snap.sections["calendars"].calendars.get(phase.line)
    shift = inp.shifts.get(first.shift_id)
    try:
        _, day, number = parse_shift_id(first.shift_id)
    except ValueError:
        day = number = None
    if not shift or day is None:
        run.report("V3", "SHIFT_ID_INVALID", "ASSIGNMENT", first.id)
        run.report("V4", "SHIFT_UNKNOWN", "ASSIGNMENT", first.id)
    if not cal or cal.status != "ADMITTED":
        run.report("V3", "CALENDAR_NOT_ADMITTED", "PHASE", phase.id)
    elif day is not None:
        status = inp.days.get((phase.line, day))
        if not cal.min_date <= day <= cal.max_date:
            run.report("V3", "OUTSIDE_CALENDAR_BOUNDS", "PHASE", phase.id)
        elif status in (None, "UNKNOWN"):
            run.report("V3", "CALENDAR_DATE_UNKNOWN", "PHASE", phase.id)
        elif status != "WORKING":
            if number != 3:
                run.report("V3", "NONWORKING_DAY", "PHASE", phase.id)
            elif inp.days.get((phase.line, day + timedelta(days=1))) != "WORKING":
                run.report("V3", "S3_NONWORKING", "PHASE", phase.id)
    if not shift:
        return
    start = to_minute(first.start)
    end = to_minute(group[-1].end)
    if not any(left <= start < right for left, right in shift.regular_windows):
        run.report("V4", "START_NOT_IN_REGULAR_WINDOW", "PHASE", phase.id)
    if start > shift.cutoff_instant:
        run.report("V4", "NO_START_CUTOFF", "PHASE", phase.id)
    if start < inp.cutoff:
        run.report("V4", "BEFORE_CUTOFF", "PHASE", phase.id)
    earliest = snap.job_facts[phase.job].earliest
    if earliest and start < ceil_minute(earliest):
        run.report("V4", "BEFORE_JOB_EARLIEST", "PHASE", phase.id)
    job = snap.census.by_id[phase.job]
    fact = snap.sections["cs_facts"].cs_facts.get((phase.line, job.station or ""))
    if fact and fact.earliest_at and start < ceil_minute(fact.earliest_at):
        run.report("V4", "BEFORE_CS_EARLIEST", "PHASE", phase.id)
    if fact and fact.hard_latest_at and end > to_minute(fact.hard_latest_at):
        run.report("V4", "AFTER_CS_HARD_LATEST", "PHASE", phase.id)
    total_ot = 0
    envelope = []
    for left, right in (*shift.regular_windows, *shift.ot_windows):
        if start < right and left < end:
            envelope.append((max(left, start), min(end, right)))
    if envelope != [(to_minute(a.start), to_minute(a.end)) for a in group]:
        run.report("V1", "SEGMENT_ENVELOPE_MISMATCH", "PHASE", phase.id)
    for a in group:
        left, right = to_minute(a.start), to_minute(a.end)
        if a.shift_id != first.shift_id or not any(
            l <= left and right <= r for l, r in (*shift.regular_windows, *shift.ot_windows)
        ):
            run.report("V4", "SEGMENT_OUTSIDE_SHIFT_WINDOWS", "ASSIGNMENT", a.id)
        ot = sum(max(0, min(right, b) - max(left, s)) for s, b in shift.ot_windows)
        total_ot += ot
        if ot:
            for seat in a.crew:
                m = inp.windows.get((run.person(seat.person), a.shift_id))
                if not m or not m.ot_window or m.ot_window[0] > left or m.ot_window[1] < right:
                    run.report("V4", "OT_NOT_AUTHORIZED", "ASSIGNMENT", a.id)
    if total_ot > inp.rules.max_ot:
        run.report("V4", "OT_EXCEEDS_MAXIMUM", "PHASE", phase.id)


def _inspections(inp, job, phases, estimate, trigger, run):
    """Reconcile required QA and crew retention against the remaining work clock."""
    if not trigger:
        run.report("V1", "INSPECTION_FACT_MISSING", "JOB", job)
        return
    if not (
        trigger.ip_required
        or trigger.final_required
        or trigger.other_buyoffs
        or any(p.kind not in ("WORK", "RELEASE") for p in phases)
    ):
        return
    key = inp.snapshot.census.by_id[job].key
    performed = 0
    if estimate.basis == "REMAINING_ELAPSED":
        latest = inp.snapshot.sections["durations"].progress.get((key.line, key.native_id))
        if latest and latest.performed_elapsed_minutes is not None:
            performed = max(0, latest.performed_elapsed_minutes)
    expected = []
    if trigger.ip_required:
        if (
            trigger.ip_hold_status != "SOURCED"
            or sum(h.inspector_minutes for h in trigger.ip_holds) != inp.rules.ip
        ):
            run.report("V1", "IP_HOLD_ALLOCATION_MISMATCH", "JOB", job)
        expected.extend(
            ("IP_QA", h.inspector_minutes, h.after_work_minutes, h.evidence)
            for h in trigger.ip_holds
            if h.after_work_minutes > performed
        )
    if trigger.final_required:
        expected.append(("FINAL_QA", inp.rules.final, None, None))
    standards = inp.snapshot.sections["inspections"].buyoff_minutes
    expected.extend(("OTHER_BUYOFF", standards.get(k), None, k) for k in trigger.other_buyoffs)
    cursor = performed
    actual = []
    previous = None
    for p in phases:
        if p.kind == "WORK":
            cursor += p.elapsed_minutes
        elif p.kind != "RELEASE":
            if p.kind == "IP_QA" and cursor != p.hold_after_work_minutes:
                run.report("V1", "IP_POSITION_MISMATCH", "PHASE", p.id)
            if p.standard_person_minutes != p.elapsed_minutes:
                run.report("V1", "QA_EFFORT_MISMATCH", "PHASE", p.id)
            actual.append(
                (
                    p.kind,
                    p.elapsed_minutes,
                    p.hold_after_work_minutes,
                    p.buyoff_kind if p.kind == "OTHER_BUYOFF" else p.hold_evidence,
                )
            )
        retained = previous if inp.rules.wait_for_inspection and p.kind == "IP_QA" else None
        if p.retained_crew_from != retained:
            run.report("V1", "INVALID_RETAINED_CREW", "PHASE", p.id)
        previous = p.id
    if actual != expected:
        run.report("V1", "INSPECTION_MISMATCH", "JOB", job)


def _parent(inp, job, run):
    phases = inp.by_job[job]
    work = [p for p in phases if p.kind == "WORK"]
    estimate = inp.snapshot.sections["durations"].estimates.get(job)
    if not isinstance(estimate, DurationEstimate):
        run.report("V1", "ESTIMATE_MISMATCH", "JOB", job)
        return
    elapsed = estimate.elapsed_minutes
    trigger = inp.snapshot.sections["inspections"].triggers.get(job)
    _inspections(inp, job, phases, estimate, trigger, run)
    if trigger and inp.rules.carve and estimate.basis == "FLOW_CRITICAL_MINUTES":
        elapsed -= inp.rules.final * trigger.final_required + inp.rules.ip * trigger.ip_required
    effort = (
        elapsed * estimate.crew_size
        if inp.rules.effort_basis == "ELAPSED_TIMES_CREW"
        else estimate.standard_person_minutes
    )
    if (
        sum(p.elapsed_minutes for p in work) != elapsed
        or sum(p.standard_person_minutes for p in work) != effort
        or any(p.parent_elapsed_minutes != elapsed for p in phases)
        or any(not 0 < p.elapsed_minutes <= inp.rules.max_segment for p in work)
    ):
        run.report("V1", "PARENT_NOT_CONSERVED", "JOB", job)


def check_assignments(inp, plan, run):
    snap = inp.snapshot
    seen, parents = set(), set()
    for a in plan.assignments:
        run.counts["V1"] += 1
        phase_id = run.ident(a.phase)
        phase = inp.phases.get(phase_id)
        # A changed line also changes the phase key. Check the segment's
        # binding even if the forged key no longer resolves in this cut.
        if a.id != digest_id("ASG", (snap.id, phase_id, a.segment)) or (
            phase is not None and a.phase != phase.key
        ):
            run.report("V1", "IDENTITY_MISMATCH", "ASSIGNMENT", a.id)
        if phase is None:
            run.report("V1", "UNKNOWN_PHASE", "ASSIGNMENT", a.id)
            continue
        if phase.status == "COMPLETE":
            run.report("V1", "COMPLETE_PHASE_REPLANNED", "PHASE", phase_id)
        if phase.kind == "RELEASE":
            run.report("V1", "RELEASE_HAS_CREW", "PHASE", phase_id)
            continue
        if a.purpose != inp.purpose:
            run.report("E_LINEAGE", "PURPOSE_MISMATCH", "ASSIGNMENT", a.id)
        if a.id in seen:
            run.report("V1", "DUPLICATE_PHASE_ASSIGNMENT", "ASSIGNMENT", a.id)
        seen.add(a.id)
        estimate = snap.sections["durations"].estimates.get(phase.job)
        expected = (
            estimate.statistic_id
            if phase.kind == "WORK" and isinstance(estimate, DurationEstimate)
            else None
        )
        if a.duration_estimate_id != expected:
            run.report("V1", "ESTIMATE_MISMATCH", "ASSIGNMENT", a.id)
        run.groups[phase_id].append(a)
        parents.add(phase.job)
    for job in parents:
        _parent(inp, job, run)
    for phase_id, group in run.groups.items():
        phase = inp.phases[phase_id]
        group.sort(key=lambda a: a.segment)
        start = to_minute(group[0].start)
        end = to_minute(group[-1].end)
        run.times[phase_id] = start, end
        total = 0
        for i, a in enumerate(group, 1):
            if a.segment != i:
                run.report("V1", "DUPLICATE_PHASE_ASSIGNMENT", "ASSIGNMENT", a.id)
            if (
                a.end <= a.start
                or (i > 1 and group[i - 2].end > a.start)
                or a.start != from_minute(to_minute(a.start))
                or a.end != from_minute(to_minute(a.end))
            ):
                run.report("V1", "SEGMENT_INVALID", "ASSIGNMENT", a.id)
            total += to_minute(a.end) - to_minute(a.start)
        if total != phase.elapsed_minutes:
            run.report(
                "V1",
                "WORK_NOT_CONSERVED",
                "PHASE",
                phase_id,
                f"{total} active minutes, expected {phase.elapsed_minutes}",
            )
        _calendar(inp, phase, group, run)
        _crew(inp, phase, group, run)
