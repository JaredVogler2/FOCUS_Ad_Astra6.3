"""Routed floor reports and independent, verified IE feedback for a production day."""

from dataclasses import asdict
from datetime import date
from heapq import nlargest

from focus.calendar import ShiftPolicy, build_shift, local_date_of, shift_containing
from focus.codec import strict_loads
from focus.contracts.evaluation import MAX_IE_SIGNALS
from focus.data.command_reads import CommandReads
from focus.performance import history
from focus.performance.commands import REPORT_ROUTES
from focus.performance.ie_feedback import read_signals
from focus.timebase import from_minute, to_minute
from focus.web.envelope import ApiError


def _reports(ctx, source, windows, line, now, after, limit):
    rows = source.reported_blockers(windows[0][0], windows[-1][1], now, line)
    if rows is None:
        return [], None, None
    grants = ctx.identity.grants
    # Older tooling and material routes only name LSCC.
    if "fulfillment" in grants:
        grants = grants | {"LSCC"}
    total = 0

    def visible():
        nonlocal total
        for event in rows:
            job = event.job
            if (
                event.feed != "reported_observations"
                or event.kind != "REPORTED_BLOCKER"
                or event.origin != "REPORTED"
                or event.verified
                or event.ingested_at > now
                or not job
                or (line is not None and job.line != line)
            ):
                continue
            shift = next((s for a, b, s in windows if a <= event.recorded_at < b), None)
            if shift is None:
                continue
            detail = strict_loads(event.detail)
            team = detail["team"]
            routes = REPORT_ROUTES.get(detail["reason"], ())
            if grants.isdisjoint(routes) or (source.teams is not None and team not in source.teams):
                continue
            total += 1
            key = (event.recorded_at.isoformat(), event.id)
            if after and key >= tuple(after):
                continue
            yield (
                key,
                {
                    "event_id": event.id,
                    "reported_at": key[0],
                    "effective_at": event.effective_at.isoformat(),
                    "shift": shift,
                    "team": team,
                    "line": job.line,
                    "job": job.id,
                    "soi": job.native_id,
                    "revision": job.revision,
                    "phase": event.work.id if event.work else None,
                    "plan_id": detail["plan_id"],
                    "reason": detail["reason"],
                    "item_ref": detail.get("item_ref"),
                    "predecessor_job_id": detail.get("predecessor_job_id"),
                    "predecessor_soi": detail.get("predecessor_soi"),
                    "notes": detail["notes"],
                    "routes": routes,
                },
            )

    # Apply grants before counting and paging. A high-volume queue must not
    # hide another department's reports or leak counts to other readers.
    page = nlargest(limit + 1, visible(), key=lambda item: item[0])
    marker = page[limit - 1][0] if len(page) > limit else None
    return [row for _, row in page[:limit]], total, marker


def _overruns(services, teams, day, shift, line):
    counts = {"covered": 0, "unavailable": 0, "total": 0, "omitted": 0}

    def candidates():
        for row in history.iter_rows(services, day, day, teams=teams, shift_number=shift):
            signals = read_signals(row)
            if signals is None:
                counts["unavailable"] += 1
                continue
            counts["covered"] += 1
            # A truncated team-shift has no line breakdown for the tail.
            counts["omitted"] += signals.total - len(signals.items)
            for signal in signals.items:
                if line is None or line == signal.line:
                    counts["total"] += 1
                    rank = (
                        signal.gap_elapsed or 0,
                        signal.gap_person_minutes or 0,
                        signal.phase,
                        row.shift_id,
                        row.team,
                    )
                    yield rank, signal, row.shift.shift_number, row.evaluation.evaluation_id

    top = nlargest(MAX_IE_SIGNALS, candidates(), key=lambda item: item[0])
    if line is None:
        counts["total"] += counts["omitted"]
    items = [
        dict(asdict(signal), team=rank[-1], shift=number, evaluation_id=evaluation_id)
        for rank, signal, number, evaluation_id in top
    ]
    return dict(counts, items=items)


def inbox(ctx, store, params, teams, after, limit):
    now = ctx.services.clock.now()
    policy = ShiftPolicy.from_policy(ctx.services.policies.planning)
    site = ctx.settings.site
    shift = params.get("shift")
    line = int(params["line"]) if "line" in params else None
    # Keep an implicit production day fixed across a midnight/shift rollover.
    if after or "date" in params:
        day = date.fromisoformat(after[0] if after else params["date"])
    else:
        minute = to_minute(now)
        current = shift_containing(minute, policy, site)
        day = current.start_date if current else local_date_of(minute, policy)
    try:
        shifts = (build_shift(day, n, policy, site) for n in ((shift,) if shift else (1, 2, 3)))
        windows = sorted((from_minute(s.start), from_minute(s.end), s.number) for s in shifts)
    except (OverflowError, ValueError):
        raise ApiError("INVALID_PARAMETER", "Choose a valid production date.", 400) from None
    reports, total, marker = _reports(
        ctx, CommandReads(store, ctx.scope_key, teams), windows, line, now, after and after[1:], limit
    )
    data = {
        "date": day.isoformat(),
        "shift": shift,
        "line": line,
        "reports": reports,
        "report_total": total,
        "overruns": _overruns(ctx.services, teams, day, shift, line)
        if "IE" in ctx.identity.grants
        else None,
    }
    return {"data": data, "next_key": [day.isoformat(), *marker] if marker else None}
