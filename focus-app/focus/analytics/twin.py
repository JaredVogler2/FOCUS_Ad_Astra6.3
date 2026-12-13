"""Reconcile immutable operational projections in the evaluator. No plan or grade writes."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from focus.analytics.points import effective_gate_date, gate_basis, recognition_value
from focus.calendar import parse_shift_id, site_timezone
from focus.codec import canonical_bytes, content_sha256, decode_canonical, strict_loads
from focus.contracts.events import OffplanFact, OosFact, UnitFact
from focus.data import twin_inputs as inputs
from focus.data.sql import SqlError
from focus.data.twin_store import TwinBuildResult, behind_station, load_twin, store_twin
from focus.ids import require_id
from focus.money import display_decimal
from focus.performance import lifecycle, score
from focus.performance.registry import load_registry
from focus.publication.serializer import obligation_dates

__all__ = ("TwinBuildResult", "behind_station", "build_twin", "execute", "store_twin", "twin_key")


def twin_key(source_run_id, executable_plan_id, forecast_plan_id, policy_id, evaluation_set_sha):
    return inputs.TwinIdentity(
        source_run_id, executable_plan_id, forecast_plan_id, policy_id, evaluation_set_sha
    ).key


def _cell(group, team, shift, line, layer):
    key = team, shift, line, layer
    if key not in group:
        group[key] = {
            "team": team,
            "shift_id": shift,
            "line": line,
            "layer": layer,
            "basis": "CONDITIONAL_FORECAST" if layer == "FORECAST" else layer,
            "_ids": set(),
            "person_minutes": Fraction(),
            "duty_minutes": 0,
            "duty_by_kind": Counter(),
            "ot_minutes": 0,
            "virtual_duty_minutes": 0,
        }
    return group[key]


def _totals_match(group, effort, duty):
    """Compare independent source accumulators with the cell sums on each axis."""
    checks = (("team",), ("shift_id",), ("line",), ("team", "shift_id", "line"), ())
    for fields in checks:
        expected = defaultdict(Fraction)
        actual = defaultdict(Fraction)
        for key, value in effort.items():
            expected[tuple(key[("team", "shift_id", "line").index(k)] for k in fields)] += value
        for row in group.values():
            actual[tuple(row[k] for k in fields)] += row["person_minutes"]
        if any(expected[k] != actual[k] for k in expected.keys() | actual.keys()):
            return False
    return sum(r["duty_minutes"] for r in group.values()) == duty


def _plan(store, scope, binding, phases, checks, layer):
    with inputs.plan_rows(store, scope, binding) as streams:
        return _plan_cells(*streams, phases, checks, layer)


def _plan_cells(placements, crew, duty, states, phases, checks, layer):
    cells = {}
    assignments = {}
    effort = defaultdict(Fraction)
    source = Counter()
    locations = {}
    units = defaultdict(Fraction)
    synthetic = set()
    valid = True
    for a in placements:
        phase = phases[a["PhaseId"]]
        job = a["JobId"]
        team, shift, line = a["Team"], a["ShiftId"], a["LineNumber"]
        assignments[a["AssignmentId"]] = team, shift, line
        spm = Fraction(phase["StandardPersonMinutes"] * a["ElapsedMinutes"], phase["ElapsedMinutes"])
        valid &= (
            phase["JobId"] == job
            and phase["LineNumber"] == line
            and display_decimal(spm) == Decimal(a["StandardPersonMinutesDisplay"])
        )
        row = _cell(cells, team, shift, line, layer)
        row["_ids"].add(job)
        row["person_minutes"] += spm
        effort[team, shift, line] += spm
        if spm and layer == "PLANNED":
            units[team, shift, a["PhaseId"]] += spm
    checks[layer.lower() + "_phase_effort"] = valid
    for row in crew:
        team, shift, line = assignments[row["AssignmentId"]]
        pid = row["PersonId"]
        locations[pid, shift, line] = team
        if row["IsSynthetic"]:
            synthetic.add(pid)
    checks[layer.lower() + "_capability"] = not synthetic or layer == "FORECAST"
    for d in duty:
        pid, shift = d["PersonId"], d["ShiftId"]
        a = assignments.get(d["AssignmentId"])
        line = d["ToLine"] or (a[2] if a else d["FromLine"])
        team = a[0] if a else locations.get((pid, shift, line))
        minutes = d["RegularMinutes"] + d["OvertimeMinutes"]
        source[d["Kind"]] += minutes
        if line is None or team is None:
            # No invented owner for unlocated carry-in. Reconciliation will fail closed.
            continue
        row = _cell(cells, team, shift, line, layer)
        row["duty_minutes"] += minutes
        row["duty_by_kind"][d["Kind"]] += minutes
        row["ot_minutes"] += d["OvertimeMinutes"]
        if pid in synthetic:
            row["virtual_duty_minutes"] += minutes
    ledger = Counter()
    for row in cells.values():
        ledger.update(row["duty_by_kind"])
    checks["duty_equals_ledger" if layer == "PLANNED" else "forecast_duty_equals_ledger"] = (
        ledger == source
    )
    checks[layer.lower() + "_sums"] = _totals_match(cells, effort, source.total())
    return cells, {r["JobId"]: r["Disposition"] for r in states}, units


def planned_cells(store, scope, binding, phases, checks):
    return _plan(store, scope, binding, phases, checks, "PLANNED")


def forecast_cells(store, scope, binding, phases, checks):
    if not binding:
        return {}, {}, {}
    return _plan(store, scope, binding, phases, checks, "FORECAST")


def _recognition(services, plan, units, checks, now):
    registry = load_registry(services, now)
    policy = services.policies.grading
    days = obligation_dates(SimpleNamespace(cutoff=plan.cutoff_utc, policy=services.policies.planning))
    expected = defaultdict(Fraction)
    frozen = {}
    valid = True
    b0 = Fraction()
    for goal in registry.goals.values():
        if parse_shift_id(goal.shift_id)[1] not in days or not registry.is_of_record(goal):
            continue
        b0 += goal.b0
        for u in goal.units:
            if goal.plan_id == plan.plan_id:
                expected[goal.team, goal.shift_id, u.phase.id] += u.standard_person_minutes
            base = u.standard_person_minutes / policy.int("recognition.base_divisor")
            valid &= u.recognition_value == recognition_value(
                u.standard_person_minutes, u.behind_factor, policy
            )
            key = goal.team, goal.shift_id, u.job.line
            entry = frozen.setdefault(
                key,
                {
                    "team": goal.team,
                    "shift_id": goal.shift_id,
                    "line": u.job.line,
                    "base": Fraction(),
                    "bonus": Fraction(),
                    "bases": set(),
                },
            )
            entry["base"] += base
            entry["bonus"] += u.recognition_value - base
            entry["bases"].add(u.gate_basis)
    eligible = {}
    for key, value in units.items():
        team, shift, _ = key
        record = registry.plan_of_record(team, shift)
        if record and record.plan_id == plan.plan_id:
            eligible[key] = value
    checks["planned_equals_b0"] = expected == eligible and plan.plan_id in registry.plans
    checks["recognition_base"] = valid and sum(r["base"] for r in frozen.values()) == b0 / policy.int(
        "recognition.base_divisor"
    )
    return [dict(row, bases=sorted(row["bases"])) for _, row in sorted(frozen.items())]


def _as_facts(data, name, kind):
    return decode_canonical(canonical_bytes(data[name]), tuple[kind, ...])


def observed_cells(services, scope, identity, jobs, checks, now):
    """Count only measured output. The B and Cp trace retains missed and relieved obligations."""
    repo = services.repositories.plans
    policy = services.policies.grading
    events = inputs.sealed_events(repo.store, scope, now)
    cells = {}
    known = set()
    measured = defaultdict(Fraction)
    proof = []
    valid = True
    attendance = []
    last_cut = None
    verified = {}
    for ev, data in inputs.evaluations(repo.store, scope, repo.limit):
        if not data or content_sha256(data) != ev.evidence_sha:
            raise ValueError("MISSING_EVALUATION_EVIDENCE")
        proof.append((ev.series_key, ev.revision, ev.evidence_sha))
        facts = _as_facts(data, "unit_facts", UnitFact)
        extras = _as_facts(data, "offplan", OffplanFact)
        oos = _as_facts(data, "oos", OosFact)
        valid &= (
            ev.policy_id == policy.policy_id
            and ev.policy_sha == policy.semantic_sha
            and score.components(facts, extras, oos, policy) == ev.components
        )
        team, shift = ev.team, ev.shift_id
        if data["shift"]["hours_available"] is None:
            attendance.append({"team": team, "shift_id": shift, "count": None})
        # Evaluations for the same cut share one source replay. Keep at most
        # one replay in memory, even for a long revision history.
        if ev.knowledge_time_utc != last_cut:
            last_cut = ev.knowledge_time_utc
            verified = {
                e.id: e
                for e in lifecycle.effective_events(events, as_of=last_cut)
                if e.origin == "SOURCE" and e.verified and e.kind in ("COMPLETED", "PROGRESS")
            }
        rows = data["shift"]["jobs"]
        valid &= len(rows) == len(facts) + len(extras)
        planned = {f.unit_id: f for f in facts}
        off = iter(extras)
        cp = b = Fraction()
        for item in rows:
            job, line = item["job_id"], item["line_number"]
            unit = item["unit_id"]
            fact = planned.pop(unit) if unit else next(off)
            minutes = fact.standard_person_minutes
            valid &= canonical_bytes(minutes) == canonical_bytes(item["minutes"])
            if unit:
                output = fact.status == "EARNED"
                valid &= (item["outcome"] == "done") == output and fact.goal_id == ev.goal_id
                expected = (
                    minutes
                    if not fact.is_added or score.approved_addition_raises_expected(policy)
                    else Fraction()
                )
            else:
                output = True
                expected = Fraction()
                valid &= fact.phase.job.id == job and fact.team == team and fact.shift_id == shift
            if output:
                event = verified.get(fact.event_id)
                source_job = (event.work.job if event.work else event.job) if event else None
                valid &= bool(source_job and source_job.id == job and source_job.line == line)
            earned = minutes if output and unit else Fraction()
            b += expected
            cp += earned
            row = _cell(cells, team, shift, line, "OBSERVED")
            row["b"] = row.get("b", Fraction()) + expected
            row["cp"] = row.get("cp", Fraction()) + earned
            if output and minutes is not None:
                row["_ids"].add(job)
                row["person_minutes"] += minutes
                measured[team, shift, line] += minutes
                known.add(job)
        valid &= not planned and cp == ev.components.Cp and b == ev.components.B
    checks["observed_equals_evaluations"] = (
        valid and content_sha256(sorted(proof)) == identity.evaluation_set_sha
    )
    checks["observed_sums"] = _totals_match(cells, measured, 0)
    states = {
        j: (
            "VERIFIED_COMPLETE"
            if r["Disposition"] == "VERIFIED_COMPLETE"
            else "MEASURED"
            if j in known
            else "NO_OUTPUT_OBSERVED"
        )
        for j, r in jobs.items()
    }
    return cells, states, attendance, events


def unknown_cells(jobs, planned, forecast, observed, target):
    cells = {}
    states = {}
    for job, r in jobs.items():
        if observed.get(job) != "NO_OUTPUT_OBSERVED":
            state = "OBSERVED"
        elif planned.get(job) == "SCHEDULED":
            state = "PLANNED"
        elif forecast.get(job) in ("SCHEDULED", "CONDITIONAL"):
            state = "FORECAST_ONLY"
        else:
            state = "UNPLACED"
            row = _cell(cells, r["Team"] or "UNASSIGNED", target, r["LineNumber"], "UNKNOWN")
            row["basis"] = "UNPLACED_AT_CUT"
            row["_ids"].add(job)
        states[job] = state
    return cells, states


def inventory(jobs, layers, checks, cells):
    """Count each census job once per layer, irrespective of segment or team handoffs."""
    counts = defaultdict(Counter)
    for name, states in layers.items():
        checks[name.lower() + "_partition"] = states.keys() == jobs.keys()
        for job, state in states.items():
            item = jobs[job]
            counts[item["Team"] or "UNASSIGNED", item["LineNumber"], name][state] += 1
    # A QA assignment belongs to its inspection team. Its underlying job
    # belongs to the production census exactly once across all team views.
    effort = defaultdict(Fraction)
    for c in cells:
        key = (c["team"], c["line"], c["layer"])
        effort[key] += c["person_minutes"]
        counts.setdefault(key, Counter())
    return [
        {
            "team": team,
            "line": line,
            "layer": layer,
            "states": dict(v),
            "jobs": v.total(),
            "person_minutes": effort[team, line, layer],
        }
        for (team, line, layer), v in sorted(counts.items())
    ]


def _gates(services, gates, jobs, phases, events):
    policy = services.policies.grading
    zone = ZoneInfo(site_timezone(services.policies.planning))
    basis = gate_basis(policy)
    grace = policy.int("gate.proxy_grace_days") if basis == "baseline_proxy" else 0
    work = defaultdict(list)
    for e in lifecycle.effective_events(events):
        if e.work:
            work[e.work.id].append(e)
    finished = {k: lifecycle.phase_lifecycle(rows, policy).completed_at for k, rows in work.items()}
    by_job = defaultdict(list)
    for pid, phase in phases.items():
        if phase["PhaseKind"] != "RELEASE":
            by_job[phase["JobId"]].append(pid)
    stops = defaultdict(list)
    for job, item in jobs.items():
        when = None
        if item["Disposition"] == "VERIFIED_COMPLETE" and item["ActualCompleteUtc"]:
            when = datetime.fromisoformat(item["ActualCompleteUtc"])
        elif by_job[job] and all(finished.get(k) for k in by_job[job]):
            when = max(finished[k] for k in by_job[job])
        stops[item["LineNumber"], item["ControlStation"]].append(
            when.astimezone(zone).date() if when else None
        )
    result = []
    for row in gates:
        line, station = row["LineNumber"], row["StationText"]
        times = stops[line, station]
        gate = (
            date.fromisoformat(row["GateDate"])
            if row["GateDate"] and row["FactStatus"] in ("ADMITTED", "GAP")
            else None
        )
        result.append(
            {
                "line": line,
                "station": station,
                "basis": basis,
                "gate_date": gate,
                "grace_days": grace,
                "effective_gate_date": effective_gate_date(basis, gate, policy),
                "cap_days": policy.int("gate.cap_days"),
                "stopped": max(times) if times and all(times) else None,
            }
        )
    return sorted(result, key=lambda r: (r["line"], r["station"]))


def _reconcile(services, scope, identity, executable, forecast, now, checks, check):
    store = services.repositories.plans.store
    checks["accepted_projections"] = inputs.projected(services, scope, executable) and (
        not identity.forecast_plan_id
        or inputs.projected(services, scope, forecast)
        and forecast.snapshot_id == executable.snapshot_id
    )
    if not checks["accepted_projections"]:
        return {}
    jobs, phases, gates, pools = inputs.census(store, scope, executable)
    planned, states, units = planned_cells(store, scope, executable, phases, checks)
    conditional, predicted, _ = forecast_cells(store, scope, forecast, phases, checks)
    check()
    frozen = _recognition(services, executable, units, checks, now)
    try:
        observed, measured, attendance, events = observed_cells(
            services, scope, identity, jobs, checks, now
        )
    except (ValueError, TypeError, KeyError, StopIteration, SqlError) as exc:
        if isinstance(exc, SqlError) and exc.code in (
            "SQL_TRANSIENT",
            "SQL_PERMISSION_DENIED",
            "SQL_UNAVAILABLE",
            "REPOSITORY_UNAVAILABLE",
        ):
            raise
        checks["observed_equals_evaluations"] = False
        return {}
    check()
    day, shift = executable.target_shift
    target = services.settings.site + ":" + str(day) + ":S" + str(shift)
    unknown, unplaced = unknown_cells(jobs, states, predicted, measured, target)
    checks["unknown_sums"] = _totals_match(unknown, {}, 0)
    layers = {
        "PLANNED": states,
        "OBSERVED": measured,
        "UNKNOWN": unplaced,
        "FORECAST": predicted if forecast else dict.fromkeys(jobs, "NO_FORECAST"),
    }
    attendance.extend(
        {"team": r["Team"], "shift_id": r["ShiftId"], "count": r["UnknownAvailabilityCount"]}
        for r in pools
        if r["UnknownAvailabilityCount"] and not r["IsSynthetic"]
    )
    # Only distinct counts are needed on the read side. Compact ordinals
    # deduplicate split work across a filtered set of cells without job identities.
    cells = []
    job_index = {
        job: i
        for i, job in enumerate(sorted(set(jobs).union(*(row["_ids"] for row in observed.values()))))
    }
    for group in (planned, conditional, observed, unknown):
        for _, row in sorted(group.items()):
            cells.append(
                dict(
                    row,
                    _ids=sorted(job_index[job] for job in row["_ids"]),
                    jobs=len(row["_ids"]),
                    duty_by_kind=dict(row["duty_by_kind"]),
                )
            )
    return {
        "cells": cells,
        "inventory": inventory(jobs, layers, checks, cells),
        "attendance": attendance,
        "frozen": frozen,
        "frozen_label": "FROZEN_AT_PUBLICATION",
        "frozen_total": {k: sum((v[k] for v in frozen), Fraction()) for k in ("base", "bonus")},
        "gates": _gates(services, gates, jobs, phases, events),
    }


def build_twin(repos, clock=None, policy=None, *, scope_key=None, check=lambda: None):
    """Accept the evaluator service or its repositories with clock and PolicySet."""
    if hasattr(repos, "settings"):
        services = repos
        scope_key = scope_key or services.settings.scope_key
    else:
        settings = SimpleNamespace(
            scope_key=scope_key, site=scope_key.split(";")[0].removeprefix("SITE="), role="evaluator"
        )
        services = SimpleNamespace(settings=settings, clock=clock, policies=policy, repositories=repos)
    if services.settings.role != "evaluator" or services.settings.scope_key != scope_key:
        raise SqlError("ROLE_MISMATCH")
    store = services.repositories.plans.store
    identity, executable, forecast = inputs.inputs(services, scope_key)
    saved = load_twin(store, scope_key, identity.key)
    if saved:
        return saved
    now = services.clock.now()
    checks = {}
    try:
        data = _reconcile(services, scope_key, identity, executable, forecast, now, checks, check)
    except (ValueError, KeyError, TypeError, SqlError) as exc:
        if isinstance(exc, SqlError) and exc.code in (
            "SQL_TRANSIENT",
            "SQL_PERMISSION_DENIED",
            "SQL_UNAVAILABLE",
            "REPOSITORY_UNAVAILABLE",
        ):
            raise
        checks["projection_inputs"] = False
        data = {}
    if inputs.current_identity(store, scope_key, executable) != identity:
        raise SqlError("HEAD_MOVED")
    result = TwinBuildResult(
        identity,
        now,
        tuple({"code": k, "ok": v} for k, v in checks.items()),
        data if all(checks.values()) else {},
    )
    check()
    return store_twin(store, scope_key, result)


def execute(services, run):
    from focus.workers import WorkerError, checkpoint

    request = strict_loads(run.request_payload)
    if (
        run.kind != "twin_build"
        or run.role != "evaluator"
        or run.scope_key != services.settings.scope_key
        or type(request) is not dict
        or set(request) not in (set(), {"plan_id"}, {"observation_run_id"}, {"revision_sha"})
    ):
        raise WorkerError("INVALID_TWIN_REQUEST")
    if request:
        key, value = next(iter(request.items()))
        try:
            if key == "revision_sha":
                if not isinstance(value, str) or not re.fullmatch("[a-f0-9]{64}", value):
                    raise ValueError
                value = "ev:" + value
            else:
                require_id(value, "PLN" if key == "plan_id" else "OBR")
        except ValueError:
            raise WorkerError("INVALID_TWIN_REQUEST") from None
        if run.requested_by != "pipeline" or run.idempotency_key != "twin:" + value:
            raise WorkerError("INVALID_TWIN_REQUEST")
    elif run.requested_by != "demo:operator":
        raise WorkerError("INVALID_TWIN_REQUEST")
    result = build_twin(services, check=lambda: checkpoint(services, run))
    return {
        "status": "ok",
        "twin_key": result.twin_key,
        "ok": result.ok,
        "cells": len(result.cells),
        "checks": result.checks,
    }
