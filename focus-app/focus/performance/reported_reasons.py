"""Preserve My Day explanations separately from demonstrated causes and relief."""

import re
from collections import defaultdict
from dataclasses import replace

from focus.codec import CodecError, strict_loads
from focus.ids import digest_id
from focus.performance.lifecycle import _offplan_window

_WORKER_KEY = re.compile(r"WRK-[0-9a-f]{64}:[0-9a-f]{64}")
_SOURCE = re.compile(r"RUN-[0-9a-f]{64}")
_MORE = "REPORTED_MORE"


def index(registry, scope, events, as_of):
    """Accept only observations bound to a persisted evaluator command in this scope.

    Index by obligation and exact aircraft job. Deliberately discard notes, reference
    numbers, predecessor details and worker identity before building the projection.
    """
    from focus.performance.commands import REPORT_ROUTES

    result = defaultdict(lambda: defaultdict(dict))
    for event in events:
        if (
            event.kind != "REPORTED_BLOCKER"
            or event.origin != "REPORTED"
            or event.feed != "reported_observations"
            or event.verified
            or event.source_revision != "1"
            or not event.job
            or (event.work and event.work.job != event.job)
            or not event.effective_at <= event.recorded_at <= event.ingested_at <= as_of
            or not _WORKER_KEY.fullmatch(event.source_key)
            or event.id != digest_id("EVT", (scope, f"{event.feed}:{event.source_key}#1"))
        ):
            continue
        try:
            detail = strict_loads(event.detail)
        except CodecError:
            continue
        if not isinstance(detail, dict):
            continue
        reason, team, source = (detail.get(k) for k in ("reason", "team", "source_run_id"))
        if not (
            isinstance(reason, str)
            and reason in REPORT_ROUTES
            and isinstance(team, str)
            and isinstance(source, str)
            and _SOURCE.fullmatch(source)
        ):
            continue
        shift = _offplan_window(registry, None, event.effective_at)
        if shift is None:
            continue
        plan = registry.plan_of_record(team, shift)
        if not plan or plan.stand_in or detail.get("plan_id") != plan.plan_id:
            continue
        goal_id = digest_id("GOAL", (plan.plan_id, team, shift.shift_id))
        if goal_id not in registry.goals:
            continue
        key = (event.job, event.work)
        codes = result[goal_id][key]
        codes[reason] = max(codes.get(reason, event.effective_at), event.effective_at)
    return result


def _bounded(base, codes):
    """Keep verified causes intact within the permanent 256-character job field."""
    available = 256 - len(",".join(base)) - bool(base)
    if len(",".join(codes)) <= available:
        return codes
    remaining = available - len(_MORE)
    if remaining < 0:
        return ()
    kept = [_MORE]
    for code in codes:
        if len(code) + 1 <= remaining:
            kept.append(code)
            remaining -= len(code) + 1
    return tuple(kept)


def explain(units, facts, claims, reports, effective):
    """Attach reasons only after the independent credit and relief decisions.

    Return all reasons for signed evidence and a bounded copy for job history.
    A job-only report cannot distinguish multiple phases on the same goal.
    """
    if not reports:
        return facts, facts
    by_unit = {unit.id: unit for unit in units}
    phases = defaultdict(set)
    for unit in units:
        phases[unit.job].add(unit.phase)
    claim_reasons = defaultdict(set)
    for claim in claims:
        if claim.status != "WITHDRAWN":
            for uid in claim.units:
                claim_reasons[uid].add(claim.cause)
    evidence, jobs = [], []
    for fact in facts:
        unit = by_unit[fact.unit_id]
        reported = set()
        if fact.status == "MISSED":
            keys = (unit.phase, None) if len(phases[unit.job]) == 1 else (unit.phase,)
            for phase in keys:
                for code, at in reports.get((unit.job, phase), {}).items():
                    if effective.get(unit.id, at) <= at:
                        reported.add("REPORTED_" + code)
        if not reported:
            evidence.append(fact)
            jobs.append(fact)
            continue
        kept = tuple(reason for reason in fact.reasons if reason != "NO_REASON_ON_RECORD")
        codes = tuple(sorted(reported))
        updated = replace(fact, reasons=kept + codes)
        evidence.append(updated)
        base = claim_reasons[unit.id].union(kept)
        if unit.tier is None:
            base.add("TIER_UNKNOWN")
        short = _bounded(base, codes)
        jobs.append(updated if short == codes else replace(fact, reasons=kept + short))
    return tuple(evidence), tuple(jobs)
