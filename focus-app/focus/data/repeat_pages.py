"""Page exact IE repeat-miss candidates without transferring the full jobs window."""

from focus.data.performance_store import CURRENT_JOB_JOIN
from focus.data.sql import SqlError


def page(store, selection, *, minimum, offset, limit):
    """Return (SOIs, total). None for total means there was no job evidence.

    TeamShiftPerformance is keyed by (scope, team, shift). Pin one integer per
    selected current revision before reading append-only JobOutcome. Multiple
    aircraft, units or causes within that team-shift still count only once.
    """
    where, args = selection.sql()
    shifts = store.resolve("focus.TeamShiftPerformance")
    outcomes = store.resolve("focus.JobOutcome")
    with store.transaction() as cur:
        cur.execute(
            f"""
            SELECT IDENTITY(int,1,1) AS ShiftKey,s.ScopeKey,s.EvaluationId
            INTO #RepeatShifts FROM {shifts} s WHERE {where};

            SELECT CONVERT(varbinary(40),j.Soi) AS SoiKey
            INTO #RepeatCandidates
            FROM #RepeatShifts s JOIN {outcomes} j {CURRENT_JOB_JOIN}
            WHERE DATALENGTH(j.Soi)>0 AND (
                CONVERT(varbinary(12),j.Outcome)=CONVERT(varbinary(12),'missed')
                OR CHARINDEX(',DURATION_OVERRUN,',
                    (',' + j.Causes + ',') COLLATE Latin1_General_BIN2)>0
            )
            GROUP BY CONVERT(varbinary(40),j.Soi)
            HAVING COUNT_BIG(DISTINCT s.ShiftKey)>=%s;

            SELECT CASE WHEN COUNT_BIG(*)>0 OR EXISTS (
                SELECT 1 FROM #RepeatShifts s JOIN {outcomes} j {CURRENT_JOB_JOIN}
            ) THEN COUNT_BIG(*) END FROM #RepeatCandidates;

            SELECT CONVERT(varchar(40),SoiKey) FROM #RepeatCandidates
            ORDER BY SoiKey OFFSET %s ROWS FETCH NEXT %s ROWS ONLY;
            """,
            (*args, minimum, offset, limit),
        )
        count = cur.fetchone()[0]
        if not cur.nextset():
            raise SqlError("REPEAT_PAGE_MISSING")
        return [row[0] for row in cur], count
