"""Synthetic four-position trial. The small sample exercises the actual planning path.

Station 700 is supplied for position zero. The other station numbers are test
identifiers only. Station 744 is a separate delivery milestone without dwell.
No test calendar, roster or rate table is installed on a production system.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from zoneinfo import ZoneInfo

from focus.calendar import CalendarService, ShiftPolicy, admit_line_calendars
from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.projections import projection_manifest, projection_rows
from focus.data.scale_fixture import FixtureSources, _mapping, _shortage, build_scale_fixture
from focus.data.snapshot_builder import Snapshot, rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.economics.model_rates import ESTIMATE
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.policy import load_policy_set
from focus.simulation.production_workload import WorkloadProfile, build_workload, position_targets
from focus.timebase import to_minute
from focus.validation.plan import REQUIRED_CHECKS

TRIAL_STATIONS = (700, 9901, 9902, 9903)
_SAMPLE = WorkloadProfile(
    baseline_tasks=12,
    rework_tasks=4,
    workdays_per_position=4,
    open_rework_percent=100,
    network="stress",
)
_FIRST = 1301


def _station_map(station_ids, profile):
    if (
        len(station_ids) != 4
        or station_ids[0] != 700
        or 744 in station_ids
        or any(type(i) is not int or not 1 <= i <= 2**31 - 1 for i in station_ids)
        or len(set(station_ids)) != 4
        or any(
            hint is not None and str(code) != hint
            for code, hint in zip(station_ids, profile.station_hints, strict=True)
        )
    ):
        raise ValueError("INVALID_POSITION_STATIONS")
    return tuple(station_ids)


def _calendar(rows, base, aircraft, profile, stations):
    """Build source dates from the admitted line calendar, preserving its horizon."""
    # The first line has two explicitly worked weekend days. It starts earlier,
    # leaving a feasible working day after the local delivery grace ends.
    for entry in base["cday_op_plan"]:
        line = entry["LINE_NUMBER"]
        if line not in aircraft:
            continue
        if line == _FIRST and entry["CALENDAR_DATE"] in ("2026-11-07", "2026-11-08"):
            entry = dict(entry, DAY_STATUS="WORKING")
        rows["cday_op_plan"].append(entry)
    policy = load_policy_set(load_settings({})).planning
    calendars = admit_line_calendars(rows["cday_op_plan"], policy, aircraft)
    svc = CalendarService(calendars, ShiftPolicy.from_policy(policy), "DEMO")
    targets = {}
    positions = {}
    for line in aircraft:
        start = date(2026, 10, 24 if line == _FIRST else 26)
        ts = position_targets(svc, line, start, profile=profile)
        targets[line] = ts
        for t in ts:
            for day in t.workdays:
                positions[line, day.isoformat()] = str(t.position)
            rows["cs_windows"].append(
                dict(
                    base["cs_windows"][0],
                    LINE_NUMBER=line,
                    CONTROL_STATION=stations[t.position],
                    CS_OP_LOAD=t.first_day.isoformat(),
                    CS_OP_UNLOAD=t.last_day.isoformat(),
                    LOAD_REF_POS=str(t.position),
                    UNLOAD_REF_POS=str(t.position),
                )
            )
        rollout = ts[-1].last_day.isoformat()
        rows["cs_windows"].append(
            dict(
                base["cs_windows"][0],
                LINE_NUMBER=line,
                CONTROL_STATION=744,
                CS_OP_LOAD=rollout,
                CS_OP_UNLOAD=rollout,
            )
        )
    for row in rows["cday_op_plan"]:
        row["POSITION"] = positions.get((row["LINE_NUMBER"], row["CALENDAR_DATE"]))
    return targets


def _populate(rows, base, aircraft, workload, targets, stations):
    rows["pnet_dag"].extend(workload.iter_pnet_rows())
    rows["neo_graph_rework"].extend(workload.iter_rework_rows())
    hold_line = max(aircraft) if len(aircraft) >= 2 else None
    eta_line = max(aircraft) - 1 if len(aircraft) >= 3 else None
    for line, (customer, model) in aircraft.items():
        ordinal = Counter()
        for i, job in enumerate(workload.iter_jobs(line), 1):
            position = job.position
            soi = job.native_id
            if not job.rework:
                ordinal[position] += 1
            first = not job.rework and ordinal[position] == 1
            hold = line == hold_line and position == 3 and first
            status = "ON HOLD" if hold else ("AVAILABLE" if job.open else "COMPLETE")
            team = "PROD-B" if job.rework else f"PROD-{'ABCD'[(i - 1) % 4]}"
            earliest = None
            if first and position == 3 and line == _FIRST:
                # Intentional late release after the last gate and two grace days.
                day = targets[line][-1].last_day + timedelta(days=3)
                earliest = f"{day.isoformat()}T06:15:00"
            if first and position == 0 and line in (_FIRST, eta_line):
                _shortage(rows, base, line, model, soi, int(line == eta_line))
            rows["master_task_list"].append(
                dict(
                    base["master_task_list"][0],
                    LINE_NUMBER=line,
                    SHOP_ORDER_IDENTIFIER=soi,
                    SHOP_ORDER_DESCRIPTION=f"Synthetic position {position} {'rework' if job.rework else 'baseline'}",
                    CUSTOMER_CODE=customer,
                    MINOR_MODEL_IDENT=str(model),
                    CURRENT_CONTROL_STATION=str(stations[position]),
                    TEAM=team,
                    RECORD_KEY=line * 100000 + i,
                    SHOP_ORDER_STATUS=status,
                    IS_REWORK=job.rework,
                    PARENT_SOI=job.parent_soi,
                    FIRST_AVAILABLE=earliest,
                )
            )
            if job.rework:
                rows["rework_classification"].append(
                    dict(
                        base["rework_classification"][0],
                        LINE_NUMBER=line,
                        CHILD_SOI=soi,
                        ROOT_SOI=job.parent_soi,
                        REWORK_CLASS="NC",
                        EVIDENCE_REF=soi,
                    )
                )
            # Insert real source inputs for standard, role, certificates and inspection.
            # Every model's common SOI has the same requirements on each line.
            ip = first and position == 1
            crew = 2 if first or job.rework else 1
            elapsed = 100 if ip else 30 + (i % 7) * 5
            rows["flow_budget"].append(
                dict(
                    base["flow_budget"][0],
                    LINE_NUMBER=line,
                    JOB_NUMBER=soi,
                    TOTAL_MECHANICS=crew,
                    CRITICAL_FLOW_MINUTES=elapsed,
                    TOTAL_LABOR_MINUTES=crew * elapsed,
                    DURATION_SOURCE="SYNTHETIC_POSITION",
                )
            )
            for code in ("BASE", "SKILL", "RARE")[: 1 + i % 3]:
                rows["soi_cert_requirements"].append(
                    dict(base["soi_cert_requirements"][0], LINE_NUMBER=line, SOI_ID=soi, CERT_CODE=code)
                )
            rows["buyoff_plan"].append(
                dict(
                    base["buyoff_plan"][0],
                    LINE_NUMBER=line,
                    SHOP_ORDER_IDENTIFIER=soi,
                    SHOP_ORDER_STATUS=status,
                    IN_PROCESS_QUALITY_INSP=2 if ip else 0,
                    FINAL_QUALITY_INSP=int(first),
                )
            )
            if ip:
                for source in base["inspection_holds"][:2]:
                    rows["inspection_holds"].append(
                        dict(
                            source,
                            LINE_NUMBER=line,
                            SOI=soi,
                            EVIDENCE_REF=f"IP-{line}-{soi}-{source['SEQUENCE']}",
                        )
                    )


def build_position_fixture(
    n: int = 50, *, profile: WorkloadProfile | None = None, station_ids=TRIAL_STATIONS
) -> FixtureSources:
    """Produce fixture source documents only. All downstream decisions use normal admission."""
    if type(n) is not int or n < 1:
        raise ValueError("INVALID_POSITION_FLEET")
    profile = profile or _SAMPLE
    stations = _station_map(station_ids, profile)
    # Retain roster, effective certificates, NC duration history, scenario
    # and prices from the existing fixture. Replace its entire job network.
    fx = build_scale_fixture(max(5, n), profile.seed)
    base = {k: doc["rows"] for k, doc in fx.datasets.items()}
    aircraft = {
        row["LineNumber"]: (row["CustomerCode"], row["MinorModel"])
        for row in base["econ_aircraft_mapping"][:n]
    }
    rows = {
        k: []
        for k in (
            "master_task_list",
            "flow_budget",
            "pnet_dag",
            "neo_graph_rework",
            "rework_classification",
            "buyoff_plan",
            "soi_cert_requirements",
            "inspection_holds",
            "cs_windows",
            "cday_op_plan",
            "etracs_active",
            "part_events",
            "econ_aircraft_mapping",
            "econ_mapping_revision",
        )
    }
    rows["scope_receipt"] = [
        r for r in base["scope_receipt"] if r["LINE_NUMBER"] is None or r["LINE_NUMBER"] in aircraft
    ]
    _mapping(rows, base, aircraft)
    templates = build_workload({line: model for line, (_, model) in aircraft.items()}, profile)
    targets = _calendar(rows, base, aircraft, profile, stations)
    _populate(rows, base, aircraft, templates, targets, stations)
    for name, replacements in rows.items():
        doc = fx.datasets[name]
        doc["rows"] = replacements
        doc["receipt"]["certified_empty"] = not replacements
    return replace(fx, size=n)


def load_position_cut(
    root: Path,
    n: int = 50,
    *,
    profile: WorkloadProfile | None = None,
    station_ids=TRIAL_STATIONS,
    timings: dict[str, int] | None = None,
) -> Snapshot:
    """Acquire ordinary source documents and rebuild from the sealed journal alone."""
    started = perf_counter_ns()
    cfg = load_settings({})
    policies = load_policy_set(cfg)
    profile = profile or _SAMPLE
    fx = build_position_fixture(n, profile=profile, station_ids=station_ids)
    store = FixtureStore(root)
    repo = Sources(store, clock=FixedClock(fx.cutoff))
    snapshots = Snapshots(store)
    scenario = f"positions_{n}"
    key = content_sha256((n, profile.parameters(), tuple(station_ids)))
    req = AcquireRequest("fixture", cfg.scope_key, fx.cutoff, key, scenario=scenario)
    with TemporaryDirectory() as directory:
        fx.write(Path(directory) / "fixtures" / "inputs" / scenario)
        del fx
        deps = Dependencies(replace(cfg, app_root=Path(directory)), policies, repo, snapshots)
        pull = perf_counter_ns()
        result = acquire_admit(req, deps)
        replay = perf_counter_ns()
    if result.outcome not in ("PROMOTED", "ALREADY_ADMITTED"):
        raise ValueError("POSITION_ADMISSION_FAILED", result.reject_code, result.reject_detail)
    snap = rebuild_from_run(
        result.run_id, repo, deps.policy, req.code_ref, settings=cfg, policy_set=policies
    )
    manifest = projection_manifest(projection_rows(snap))
    original = snapshots.get_verified(snap.id, manifest)
    if original is None or snap.id != result.snapshot_id or snap.payload.raw != original.payload.raw:
        raise ValueError("POSITION_REPLAY_MISMATCH")
    del original
    if (
        len(snap.census.lines) != n
        or len(snap.census.jobs) != n * (profile.baseline_tasks + profile.rework_tasks)
        or snap.counts["QuarantinedJobs"]
        or snap.counts["ExcludedJobs"]
        or "SOURCE_ROW_INVALID" in snap.gaps_summary
    ):
        raise ValueError("POSITION_CENSUS_MISMATCH", snap.counts, snap.gaps_summary)
    if timings is not None:
        timings.update(
            fixture_setup=(pull - started) // 1_000_000,
            acquire_admit=(replay - pull) // 1_000_000,
            rebuild_and_verify=(perf_counter_ns() - replay) // 1_000_000,
        )
    return snap


def _windows(snapshot, stations, profile):
    """Recount working days from the admitted source, independently of position_targets."""
    cs = snapshot.sections["cs_facts"].cs_facts
    calendars = snapshot.sections["calendars"].calendars
    groups = defaultdict(list)
    for line in snapshot.census.lines:
        days = calendars[line].days
        loads = [cs[line, station] for station in stations]
        working = [d for d in days if d.status == "WORKING" and d.day >= loads[0].cs_op_load]
        schedule = []
        length = profile.workdays_per_position
        for position, fact in enumerate(loads):
            span = working[position * length : (position + 1) * length]
            if (
                len(span) != length
                or any(d.position != str(position) for d in span)
                or span[0].day != fact.cs_op_load
                or span[-1].day != fact.cs_op_unload
                or fact.hard_latest_at is not None
            ):
                raise ValueError("POSITION_CALENDAR_MISMATCH", line, position)
            schedule.append(tuple(d.day for d in span))
        if cs[line, "744"].cs_op_unload != schedule[-1][-1]:
            raise ValueError("POSITION_DELIVERY_MILESTONE", line)
        groups[tuple(schedule), days[-1].day].append(line)
    return [
        {"lines": sorted(lines), "workdays_by_position": schedule, "coverage_end": horizon}
        for (schedule, horizon), lines in sorted(groups.items())
    ]


def _placements(snapshot, plan, stations, profile):
    site_zone = ZoneInfo("America/New_York")
    """Check the actual assignment times against the source windows and recorded holds."""
    jobs = snapshot.census.by_id
    cs = snapshot.sections["cs_facts"].cs_facts
    rows = {r["job"]: r for r in plan.dispositions}
    if rows.keys() != jobs.keys() or len(plan.dispositions) != len(rows):
        raise ValueError("POSITION_MISSING_DISPOSITION")
    starts = {}
    named = set()
    teams = Counter()
    by_station = {st: Counter() for st in stations}
    examples = {}
    carry = set()
    for a in plan.assignments:
        key = a.phase.job
        job_id = key.id
        job = jobs[job_id]
        fact = cs[key.line, job.station]
        floor = datetime.combine(fact.cs_op_load, datetime.min.time(), site_zone)
        if a.start < max(snapshot.cutoff, floor, snapshot.job_facts[job_id].earliest or floor):
            raise ValueError("POSITION_EARLY_START", job_id)
        if not a.crew:
            raise ValueError("POSITION_CREW_ABSENT", job_id)
        starts[job_id] = min(starts.get(job_id, a.start), a.start)
        people = [r.person.native_id for r in a.crew]
        named.update(people)
        teams[f"{a.pool.team}/{a.pool.shift_number}"] += 1
        by_station[job.station]["assignments"] += 1
        if a.start.astimezone(site_zone).date() > fact.cs_op_unload:
            carry.add(job_id)
        if key.line == _FIRST and not job.is_rework and a.phase.kind == "WORK":
            examples.setdefault(
                job.station,
                {
                    "line": key.line,
                    "soi": key.native_id,
                    "team": a.pool.team,
                    "people": people,
                    "start": a.start,
                    "end": a.end,
                },
            )
    blocked = Counter()
    definitions = set()
    rework = set()
    for job_id, job in jobs.items():
        st = job.station
        if job.is_rework:
            if job.key.native_id in rework:
                raise ValueError("POSITION_SHARED_REWORK", job_id)
            rework.add(job.key.native_id)
            by_station[st]["rework"] += 1
        else:
            definitions.add((job.model, job.key.native_id))
            by_station[st]["baseline"] += 1
        row = rows[job_id]
        outcome = row["disposition"]
        by_station[st][outcome] += 1
        if job_id in carry:
            by_station[st]["jobs_starting_segments_after_unload"] += 1
        if outcome == "BLOCKED":
            reasons = snapshot.dispositions.reasons(job_id) + snapshot.dispositions.reasons(
                job_id, "executable_only"
            )
            if row["reason"] not in reasons or job_id in starts or row["release_minute"] is not None:
                raise ValueError("POSITION_BLOCKER_MISMATCH", job_id)
            blocked[row["reason"].split(":", 1)[0]] += 1
        if (outcome == "VERIFIED_COMPLETE") != (job.status == "COMPLETE") or (
            outcome == "VERIFIED_COMPLETE" and job_id in starts
        ):
            raise ValueError("POSITION_COMPLETION_MISMATCH", job_id)
    models = {job.model for job in jobs.values()}
    if len(definitions) != profile.baseline_tasks * len(models):
        raise ValueError("POSITION_TEMPLATE_MISMATCH")
    topology = snapshot.sections["graph"].topology
    injected = set()
    for edge in topology.edges:
        if jobs[edge.pred_job].key.line != edge.line or jobs[edge.succ_job].key.line != edge.line:
            raise ValueError("POSITION_CROSS_LINE_EDGE")
        if edge.rule == "REWORK_INJECTED" and edge.hard and edge.type == "FS":
            injected.add((edge.pred_job, edge.succ_job))
    if len(topology.rework_links) != len(rework):
        raise ValueError("POSITION_REWORK_LINK_COUNT")
    for link in topology.rework_links:
        child = jobs[link.child_job]
        parent = jobs[link.root_job]
        if (
            child.parent_soi != parent.key.native_id
            or child.key.line != parent.key.line
            or child.station != parent.station
            or link.child_source_status != child.status
            or ((link.child_job, link.root_job) in injected) != (child.status != "COMPLETE")
        ):
            raise ValueError("POSITION_REWORK_LINK", link.child_job)
        if link.root_job in starts and child.status != "COMPLETE":
            released = rows[link.child_job]["release_minute"]
            if released is None or released > to_minute(starts[link.root_job]):
                raise ValueError("POSITION_PARENT_BEFORE_REWORK", link.root_job)
    return {
        "inventory": snapshot.counts,
        "common_definitions_by_model_total": len(definitions),
        "aircraft_specific_repairs": len(rework),
        "injected_rework_edges": len(injected),
        "edge_counts": Counter(e.rule for e in topology.edges),
        "assignments": len(plan.assignments),
        "by_phase": Counter(a.phase.kind for a in plan.assignments),
        "named_synthetic_workers": len(named),
        "by_team_and_shift": teams,
        "station_counts": by_station,
        "assignment_examples": examples,
        "dispositions": Counter(row["disposition"] for row in rows.values()),
        "blocked_reasons": blocked,
        "deferred_reasons": plan.receipt["deferred_by_reason"],
    }


def _economics(snapshot, plan):
    site_zone = ZoneInfo("America/New_York")
    lines = []
    total = Fraction()
    estimates = 0
    incomplete = 0
    releases = defaultdict(list)
    for disposition in plan.dispositions:
        job = snapshot.census.by_id[disposition["job"]]
        if job.status != "COMPLETE":
            releases[job.key.line].append(disposition["release_minute"])
    for row in plan.aircraft_outcomes:
        line = row["line"]
        term = snapshot.sections["economics"][line]
        unload = snapshot.sections["cs_facts"].cs_facts[line, "744"].cs_op_unload
        due = datetime.combine(unload + timedelta(days=3), datetime.min.time(), site_zone)
        cost = row["cost"]
        finish = row["completion"].finish_minute
        expected_finish = None if None in releases[line] else max(releases[line])
        if finish != expected_finish:
            raise ValueError("POSITION_FINISH_MISMATCH", line)
        if unload != term.cs744_unload or to_minute(due) != term.due_minute:
            raise ValueError("POSITION_DUE_DATE", line)
        late = None if finish is None else max(0, finish - to_minute(due))
        estimated = ESTIMATE in term.reasons
        estimates += int(estimated)
        if late is None:
            incomplete += 1
            if cost.penalty_cents is not None:
                raise ValueError("POSITION_UNKNOWN_COST", line)
        else:
            expected = term.daily_rate_cents * Fraction(late, 1440)
            if late != cost.delay_minutes or expected != cost.penalty_cents:
                raise ValueError("POSITION_PENALTY", line)
            total += expected
        lines.append(
            {
                "line": line,
                "customer": term.customer_code,
                "model": term.minor_model,
                "operator": term.operator_name,
                "pricing": "model_estimate" if estimated else "exact_rate",
                "source": term.rate_source_reference,
                "daily_cents": term.daily_rate_cents,
                "cs744_unload": unload,
                "due_local": due.isoformat(),
                "finish_minute": finish,
                "delay_minutes": late,
                "penalty_cents": cost.penalty_cents,
                "reason": cost.reason,
            }
        )
    if sorted(r["line"] for r in lines) != sorted(snapshot.census.lines):
        raise ValueError("POSITION_INCOMPLETE_ECONOMICS")
    return {
        "unknown_completions": incomplete,
        "known_subtotal_cents": total,
        "model_estimates": estimates,
        "lines": lines,
    }


def run_position_trial(
    n: int = 50, *, profile: WorkloadProfile | None = None, station_ids=TRIAL_STATIONS
):
    """Time one isolated fixture acquisition, replay, executable planning and validation."""
    profile = profile or _SAMPLE
    timings = {}
    with TemporaryDirectory() as root:
        snapshot = load_position_cut(
            Path(root), n, profile=profile, station_ids=station_ids, timings=timings
        )
    start = perf_counter_ns()
    ctx = EngineContext.build(snapshot, snapshot.policy)
    _, plan, validation = solve(ctx, max_moves=0, solver_enabled=False, seed=profile.seed)
    checked = perf_counter_ns()
    if (
        not validation.valid
        or plan.purpose != "EXECUTABLE"
        or validation.kind != "FINAL"
        or validation.required_skips
        or validation.violations
        or validation.candidate_id != plan.id
        or validation.plan_sha != plan.sha
        or any(
            not validation.coverage[k].required
            or validation.coverage[k].status != ("VACUOUS" if k == "E_COMMITMENT" else "CHECKED")
            or (k == "E_COMMITMENT" and not validation.coverage[k].reason)
            for k in REQUIRED_CHECKS
        )
    ):
        raise ValueError("POSITION_VALIDATION_FAILED", validation)
    stations = tuple(map(str, station_ids))
    result = {
        "scope": "Synthetic position sample through final candidate checks. No publication or live data.",
        "aircraft": n,
        "profile": profile.parameters(),
        "station_ids": stations,
        "source_run": snapshot.source_run_id,
        "snapshot_id": snapshot.id,
        "plan_sha": plan.sha,
        "decision_digest": plan.receipt["decision_digest"],
        "policy_sha": validation.policy_sha,
        "cutoff": snapshot.cutoff,
        "purpose": plan.purpose,
        "mode": plan.mode,
        "gaps": snapshot.gaps_summary,
        "windows": _windows(snapshot, stations, profile),
        "scheduling": _placements(snapshot, plan, stations, profile),
        "economics": _economics(snapshot, plan),
        "validation": {
            "id": validation.id,
            "coverage": validation.coverage,
            "violations": len(validation.violations),
            "required_skips": validation.required_skips,
        },
    }
    timings["context_solve_validate"] = (checked - start) // 1_000_000
    timings["source_comparisons"] = (perf_counter_ns() - checked) // 1_000_000
    result["timings_ms"] = timings
    return result


if __name__ == "__main__":
    print(canonical_bytes(run_position_trial()).decode())
