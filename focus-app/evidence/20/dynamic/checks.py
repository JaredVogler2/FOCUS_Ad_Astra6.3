"""Additional evidence from verified plans. No substitution for the PLAN validator."""

from collections import Counter, defaultdict

from focus.calendar import CalendarService
from focus.codec import content_sha256
from focus.simulation.position_trial import _economics, _placements
from focus.simulation.production_workload import build_workload
from focus.timebase import to_minute

from .source import DAY, STATIONS, TEAMS, age


def _windows(snap):
    """Admitted CS facts are needed only where a job remains open. Reconcile history to raw CS rows."""
    stations = snap.sections["cs_facts"]
    raw = {(row["LINE_NUMBER"], str(row["CONTROL_STATION"])): row for row in stations.raw_cs_rows}
    assert len(raw) == len(stations.raw_cs_rows) == 5 * len(snap.census.lines)
    open_stations = {
        (j.key.line, j.station) for j in snap.census.by_id.values() if j.status != "COMPLETE"
    }
    groups = defaultdict(list)
    for line, cal in snap.sections["calendars"].calendars.items():
        working = tuple(d.day for d in cal.days if d.status == "WORKING")
        start = working.index(DAY) - age(line)
        assert start >= 0
        schedule = []
        for p, st in enumerate(STATIONS):
            days = tuple(d.day for d in cal.days if d.position == str(p))
            assert len(days) == 4 and days == working[start + 4 * p : start + 4 * p + 4]
            row = raw[line, st]
            assert (row["CS_OP_LOAD"], row["CS_OP_UNLOAD"]) == (
                days[0].isoformat(),
                days[-1].isoformat(),
            )
            if (line, st) in open_stations:
                fact = stations.cs_facts[line, st]
                assert (fact.cs_op_load, fact.cs_op_unload) == (
                    days[0],
                    days[-1],
                ) and fact.hard_latest_at is None
            schedule.append(days)
        assert stations.cs_facts[line, "744"].cs_op_unload == schedule[-1][-1]
        groups[tuple(schedule)].append(line)
    return [
        {"lines": sorted(lines), "workdays_by_position": days} for days, lines in sorted(groups.items())
    ]


def _resources(snap, plan):
    """Cap each person and shared activation once per pool/shift, never by aircraft."""
    demand = Counter()
    for phase in snap.sections["phases"]:
        if phase.status == "OPEN":
            for role in phase.role_demands:
                demand[role.team] += role.count * phase.elapsed_minutes
    facts = snap.sections["calendars"]
    assert set(facts.coverage.values()) == {None}
    service = CalendarService(facts.calendars, facts.shift_policy, snap.site)
    start = to_minute(snap.cutoff)
    cutoff = max(facts.last_eligible.values())
    shifts = {s.id for line in snap.census.lines for s in service.line_shifts(line, start, cutoff)}
    found = set()
    regular = Counter()
    roster = {}
    book = snap.sections["pools"].book
    for pool in book.pools():
        if pool.shift_id not in shifts or pool.team not in (*TEAMS, "QA"):
            continue
        team = pool.team
        members = pool.purpose_members["EXECUTABLE"]
        cap = pool.activation_cap["EXECUTABLE"]
        detail = {"rostered": len(members), "activation_cap": cap}
        assert roster.setdefault(team, detail) == detail
        assert cap == len(members) * 85 // 100
        windows = []
        for person in members:
            member = book.member(pool.id, person)
            assert member.executable and member.basis == "SCHEDULED_ROSTER" and not member.ot_cap
            assert (person, pool.shift_id) not in found
            found.add((person, pool.shift_id))
            length = sum(
                max(0, min(end, cutoff) - max(begin, start)) for begin, end in member.regular_windows
            )
            windows.append(min(length, member.regular_cap))
        regular[team] += sum(sorted(windows, reverse=True)[:cap])
    use = defaultdict(set)
    for a in plan.assignments:
        for seat in a.crew:
            use[seat.person].add(a.phase.job.line)
    assert set(roster) == {*TEAMS, "QA"}, roster
    assert any(len(lines) > 1 for lines in use.values()), len(use)
    return {
        "per_shift_roster": roster,
        "all_shifts_ceiling": regular,
        "all_open_person_minutes": demand,
        "workers_across_lines": sum(len(lines) > 1 for lines in use.values()),
        "max_lines_per_worker": max(map(len, use.values())),
    }


def _links(snap, ctx, plan, profile):
    jobs = snap.census.by_id
    complete = snap.census.verified_complete
    graph = snap.sections["graph"]
    topology = graph.topology
    assert not topology.cycles
    assert not any(d.code == "SEQUENCE_VIOLATION" for d in topology.diagnostics)
    phase_lines = {p.id: p.line for p in snap.sections["phases"]}
    phase_lines.update({p.id: p.line for p in graph.release_milestones})
    for e in graph.edges:
        assert phase_lines[e.pred] == phase_lines[e.succ]
    starts = {}
    for a in plan.assignments:
        job = a.phase.job.id
        starts[job] = min(starts.get(job, a.start), a.start)
    rows = {d["job"]: d for d in plan.dispositions}
    releases = {k: v["release_minute"] for k, v in rows.items()}
    for job in complete:
        source = snap.job_facts[job]
        assert source.actual_start < source.actual_complete < snap.cutoff
        assert to_minute(source.actual_complete) == releases[job] == ctx.anchor_minute(job)
    for link in topology.rework_links:
        if link.root_job in complete or jobs[link.root_job].status == "IN WORK":
            assert link.child_job in complete
            assert releases[link.child_job] <= to_minute(snap.job_facts[link.root_job].actual_start)
    models = {line: int(model) for line, model in snap.census.model_by_line.items()}
    expected = build_workload(models, profile)
    # Check membership of every generated FS relationship in each actual predecessor
    # set. Exact source edge count + unique pair membership rule out silent extras.
    expected_counts = Counter()
    for line in models:
        for edge in expected.iter_edges(line):
            assert edge.predecessor.id in topology.hard_preds[edge.successor.id]
            expected_counts[line] += 1
    carriers = snap.census.carriers_by_soi()
    seen = Counter()
    anchored = Counter()
    started = Counter()
    other_lines = Counter()
    examples = {}
    for e in topology.edges:
        pred, succ = e.pred_job, e.succ_job
        line = e.line
        assert jobs[pred].key.line == jobs[succ].key.line == line
        assert e.hard and e.type == "FS" and e.lag_minutes == 0
        if e.rule == "REWORK_INJECTED":
            continue
        assert e.rule == "SOURCE_PNET"
        seen[line] += 1
        if succ in complete or jobs[succ].status == "IN WORK":
            assert pred in complete and releases[pred] <= to_minute(snap.job_facts[succ].actual_start)
        if succ in starts:
            assert releases[pred] is not None and releases[pred] <= to_minute(starts[succ])
        if pred not in complete or succ in complete:
            continue
        anchored[line] += 1
        if succ not in starts:
            continue
        started[line] += 1
        soi = jobs[pred].key.native_id
        for other, k in carriers[soi]:
            if other == line or k in complete:
                continue
            at = to_minute(starts[succ])
            if releases[k] is None or releases[k] > at:
                other_lines[line] += 1
                if line not in examples:
                    examples[line] = {
                        "line": line,
                        "pred_soi": soi,
                        "succ_soi": jobs[succ].key.native_id,
                        "pred_actual_finish": releases[pred],
                        "successor_start": at,
                        "other_line": other,
                        "other_pred_disposition": rows[k]["disposition"],
                        "other_pred_release": releases[k],
                    }
                break
    assert seen == expected_counts and started and other_lines
    return {
        "phase_edges": len(graph.edges),
        "template_edges": sum(seen.values()),
        "job_edges": len(topology.edges),
        "cross_line_edges": 0,
        "completed_to_open": sum(anchored.values()),
        "completed_to_started": sum(started.values()),
        "started_before_other_release": sum(other_lines.values()),
        "paired_examples": list(examples.values()),
        "lines_with_started_successor": sorted(started),
    }


def audit(snap, ctx, plan, profile, expected):
    assert snap.counts["CensusJobs"] == len(snap.census.lines) * (
        profile.baseline_tasks + profile.rework_tasks
    )
    assert not snap.counts["ExcludedJobs"] and not snap.counts["QuarantinedJobs"]
    assert "SOURCE_ROW_INVALID" not in snap.gaps_summary
    windows = _windows(snap)
    assert sorted(line for w in windows for line in w["lines"]) == sorted(snap.census.lines)
    by_line = {line: Counter() for line in snap.census.lines}
    accepted = Counter()
    progress = {}
    for j in snap.census.by_id.values():
        line = j.key.line
        by_line[line]["rework" if j.is_rework else "baseline"] += 1
        by_line[line][j.status] += 1
        if j.status == "IN WORK":
            estimate = snap.sections["durations"].estimates[j.job_id]
            assert estimate.basis == "REMAINING_ELAPSED"
            progress[line, j.key.native_id] = estimate.elapsed_minutes
        if j.status == "COMPLETE":
            accepted["repair" if j.is_rework else "baseline"] += 1
    assert progress == expected
    lines = []
    for line, counts in by_line.items():
        assert counts["baseline"] == profile.baseline_tasks and counts["rework"] == profile.rework_tasks
        day = next(d for d in snap.sections["calendars"].calendars[line].days if d.day == DAY)
        assert day.status == "WORKING" and day.position == str(age(line) // 4)
        lines.append({"line": line, "age": age(line), "position": day.position, "counts": counts})
    search = {
        k: plan.receipt[k]
        for k in (
            "mode",
            "max_moves",
            "first_pass_ms",
            "budget_seconds",
            "stop_reason",
            "warnings",
            "engine",
        )
    }
    return {
        "gaps": snap.gaps_summary,
        "search": search,
        "historical": accepted,
        "continuations": len(progress),
        "remaining_minutes": sum(progress.values()),
        "lines": lines,
        "windows": windows,
        "inventory": _placements(snap, plan, STATIONS, profile),
        "economics": _economics(snap, plan),
        "resources": _resources(snap, plan),
        "dependencies": _links(snap, ctx, plan, profile),
        "membership_sha": content_sha256(tuple(sorted(by_line))),
    }
