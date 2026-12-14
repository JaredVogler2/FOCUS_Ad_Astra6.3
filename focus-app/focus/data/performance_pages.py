"""Read one job page and exact all-outcome totals on SQL Server."""

from datetime import date
from fractions import Fraction

from focus.data.history_store import JobOutcome
from focus.data.performance_store import StoredJob
from focus.data.sql import SqlError

_METRICS = {
    "planned_minutes": "Outcome NOT IN ('unplanned','no_plan')",
    "done": "Outcome='done'",
    "missed": "Outcome='missed'",
    "excused": "Outcome='excused'",
    "open": "Outcome='open'",
    "unplanned": "Outcome='unplanned'",
    "no_plan": "Outcome='no_plan'",
    "out_of_sequence": "OutOfSequence=1",
}


def _total(condition):
    # SQL SUM ignores NULL, but a single unmeasured unit makes *its* metrics
    # unknown. Preserve decimal(38,6) sums as text across the driver boundary.
    return f"""CASE WHEN MAX(CASE WHEN {condition} AND Minutes IS NULL THEN 1 ELSE 0 END)=1
         THEN NULL ELSE CONVERT(varchar(48),
             COALESCE(SUM(CASE WHEN {condition} THEN Minutes ELSE 0 END),0)) END"""


_SUMS = ",\n".join(map(_total, _METRICS.values()))


def _read(store, f, group, first, last):
    where, args = f.sql()
    shifts = store.resolve("focus.TeamShiftPerformance")
    outcomes = store.resolve("focus.JobOutcome")
    names = store.resolve("focus.JobName")
    line = ",j.LineNumber" if group == "job_aircraft" else ""
    # Pin current evaluation membership once. JobOutcome is append-only, so
    # corrections cannot replace a selected revision between totals and detail.
    # Only narrow keys and numeric facts participate in the period-wide sort.
    with store.transaction() as cur:
        cur.execute(
            f"""
            SELECT IDENTITY(int,1,1) AS ShiftKey,s.ScopeKey,s.EvaluationId,s.Team,
                   s.ShiftId,s.ProductionDay,s.Superintendent
            INTO #SelectedShifts FROM {shifts} s WHERE {where};

            SELECT s.ShiftKey,j.Seq,j.Outcome,j.Minutes,j.OutOfSequence,
                   DENSE_RANK() OVER (ORDER BY CONVERT(varbinary(80),
                       CASE WHEN DATALENGTH(j.Soi)>0 THEN j.Soi ELSE j.JobId END){line}) AS GroupNo
            INTO #RankedUnits
            FROM #SelectedShifts s JOIN {outcomes} j
              ON j.ScopeKey=s.ScopeKey AND j.EvaluationId=s.EvaluationId
             AND CONVERT(varbinary(256),j.ScopeKey)=CONVERT(varbinary(256),s.ScopeKey);

            SELECT COALESCE(MAX(GroupNo),0),{_SUMS} FROM #RankedUnits;

            SELECT s.EvaluationId,s.Team,s.ShiftId,CONVERT(char(10),s.ProductionDay,23),
                   s.Superintendent,j.Soi,j.JobId,j.Outcome,j.Minutes,j.OutOfSequence,
                   j.LineNumber,j.UnitId,j.PhaseKind,j.PhaseOrdinal,j.Origin,j.Causes,
                   j.PriorityTier,n.Description
            FROM #RankedUnits r JOIN #SelectedShifts s ON s.ShiftKey=r.ShiftKey
            JOIN {outcomes} j ON j.ScopeKey=s.ScopeKey AND j.EvaluationId=s.EvaluationId
             AND j.Seq=r.Seq
             AND CONVERT(varbinary(256),j.ScopeKey)=CONVERT(varbinary(256),s.ScopeKey)
            LEFT JOIN {names} n ON n.ScopeKey=s.ScopeKey AND n.Soi=j.Soi
             AND CONVERT(varbinary(256),n.ScopeKey)=CONVERT(varbinary(256),s.ScopeKey)
             AND CONVERT(varbinary(40),n.Soi)=CONVERT(varbinary(40),j.Soi)
            WHERE r.GroupNo BETWEEN %s AND %s
            ORDER BY r.GroupNo,j.LineNumber,CONVERT(varbinary(160),s.Team),s.ShiftId,j.Seq;
            """,
            (*args, first, last),
        )
        groups, *values = cur.fetchone()
        totals = {
            key: Fraction(value) if value is not None else None
            for key, value in zip(_METRICS, values, strict=True)
        }
        if not cur.nextset():
            raise SqlError("JOB_PAGE_MISSING")
        yield dict(totals, groups=groups)
        for row in cur:
            ident, team, shift, day, owner, soi, job_id, result, minutes, oos, *rest = row
            amount = Fraction(minutes) if minutes is not None else None
            job = JobOutcome(soi, job_id, result, amount, bool(oos), *rest[:-1])
            yield StoredJob(ident, team, shift, date.fromisoformat(day), owner, job, rest[-1])


def page(store, f, *, group, limit, job_page):
    """Return a single-use detail stream and totals, even for an out-of-range page."""
    if group not in ("job", "job_aircraft"):
        raise SqlError("INVALID_GROUP")
    offset = (job_page - 1) * limit
    rows = _read(store, f, group, offset + 1, offset + limit)
    totals = next(rows)
    return rows, totals
