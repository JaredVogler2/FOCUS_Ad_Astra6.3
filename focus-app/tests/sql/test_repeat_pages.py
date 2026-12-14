"""IE candidates follow current, scoped team-shifts, with no unbounded result set."""

import os
from contextlib import contextmanager
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from focus.data import performance_store
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.performance import diagnostics, history, rollup
from tests.sql.test_pipeline_grants import principals

__all__ = ("principals",)
END = date(2026, 10, 26)
START = END - timedelta(days=13)
SCOPE = "Test IE"


class _Window(SqlStore):
    """Use the actual SQL data types under the installed application reader grant."""

    def __init__(self, reader):
        self.reader = reader

    def resolve(self, table):
        return {
            "focus.TeamShiftPerformance": "#Shifts",
            "focus.JobOutcome": "#Jobs",
            "focus.JobName": "#Names",
        }[table]

    @contextmanager
    def transaction(self):
        with self.reader.transaction() as cur:
            for source in ("focus.TeamShiftPerformance", "focus.JobOutcome", "focus.JobName"):
                cur.execute(
                    f"SELECT TOP (0) * INTO {self.resolve(source)} FROM {self.reader.resolve(source)}"
                )
            _seed(cur)
            yield cur


def _seed(cur):
    cur.execute(
        """INSERT #Shifts
        (ScopeKey,Team,ShiftId,ProductionDay,ShiftNumber,WindowStartUtc,WindowEndUtc,
         Superintendent,BusinessUnit,Status,EvaluationId,Revision,PolicySha,
         ComponentsPayload,EvaluatedAtUtc,Version)
        SELECT scope,team,shift_id,day_key,num,'20261026','20261027',owner,N'Plant','unknown',
               evaluation,2,'x',0x01,'20261027',2
        FROM (VALUES
         (N'Test IE',N'A','S1','20261026',1,N'North','E1'),
         (N'Test IE',N'A','S2','20261026',2,N'North','E2'),
         (N'Test IE',N'B','S1','20261026',1,NULL,'E3'),
         (N'Test IE',N'A','First','20261013',1,N'North','E4'),
         (N'Test IE',N'A','Old','20261012',1,N'North','E5'),
         (N'Test IE',N'A','New','20261027',1,N'North','E6'),
         (N'Test IE',N'C','S1','20261026',1,NULL,'E7'),
         (N'Test IE',N'D','S1','20261026',1,NULL,'E8'),
         (N'Test IE ',N'A','S1','20261026',1,N'North','E9')
        ) v(scope,team,shift_id,day_key,num,owner,evaluation);

        INSERT #Jobs (ScopeKey,EvaluationId,Seq,Team,ShiftId,ProductionDay,
                      Soi,LineNumber,Outcome,OutOfSequence,Causes,JobId)
        SELECT s.ScopeKey,s.EvaluationId,v.n,s.Team,s.ShiftId,s.ProductionDay,
               v.soi,v.line,v.outcome,0,v.causes,
               CASE WHEN DATALENGTH(v.soi)=0 OR v.soi IS NULL THEN 'JOB-'+REPLICATE('1',64) END
        FROM #Shifts s JOIN (VALUES
         ('E1',1,'A',1,'missed',NULL),
         ('E1',2,'A',2,'missed',NULL),
         ('E1',3,'A',2,'missed','DURATION_OVERRUN'),
         ('E1',4,'A ',1,'missed',NULL),
         ('E1',5,'a',1,'missed',NULL),
         ('E1',6,'Almost',1,'missed',NULL),
         ('E1',7,'Case',1,'missed',NULL),
         ('E1',8,'Token',1,'missed',NULL),
         ('E1',9,'History',1,'missed',NULL),
         ('E1',10,'',1,'missed',NULL),
         ('E2',1,'A',3,'missed',NULL),
         ('E2',2,'A ',1,'done','DURATION_OVERRUN,PART'),
         ('E2',3,'a',1,'done','OTHER,DURATION_OVERRUN'),
         ('E2',4,'Almost',1,'missed',NULL),
         ('E2',5,'Case',1,'missed',NULL),
         ('E2',6,'Token',1,'missed',NULL),
         ('E2',7,'History',1,'missed',NULL),
         ('E2',8,'',1,'missed',NULL),
         ('E3',1,'A',1,'excused','PART,DURATION_OVERRUN,OTHER'),
         ('E3',2,'A ',1,'excused','DURATION_OVERRUN'),
         ('E3',3,'Case',1,'done','duration_overrun'),
         ('E3',4,'Token',1,'done','NO_DURATION_OVERRUN,DURATION_OVERRUN_1,DURATION_OVERRUN '),
         ('E3',5,'',1,'missed',NULL),
         ('E4',1,'a',1,'missed',NULL),
         ('E5',1,'Almost',1,'missed',NULL),
         ('E6',1,'Almost',1,'missed',NULL),
         ('E7',1,NULL,9,'missed',NULL),
         ('E9',1,'Almost',1,'missed',NULL)
        ) v(evaluation,n,soi,line,outcome,causes) ON s.EvaluationId=v.evaluation;

        -- Superseded outcome for team B would push History over the threshold.
        INSERT #Jobs(ScopeKey,EvaluationId,Seq,Team,ShiftId,ProductionDay,Soi,Outcome,OutOfSequence)
        VALUES(N'Test IE','OLD-E3',1,N'B','S1','20261026','History','missed',0);

        -- More than one page qualifies. Each team-shift contributes only once per SOI.
        WITH numbers AS (
            SELECT 1 AS n UNION ALL SELECT n+1 FROM numbers WHERE n < 51
        )
        INSERT #Jobs(ScopeKey,EvaluationId,Seq,Team,ShiftId,ProductionDay,Soi,Outcome,OutOfSequence)
        SELECT s.ScopeKey,s.EvaluationId,100+n,s.Team,s.ShiftId,s.ProductionDay,
               'R'+RIGHT('00'+CONVERT(varchar(2),n),2),'missed',0
        FROM #Shifts s CROSS JOIN numbers WHERE s.EvaluationId IN ('E1','E3','E4');"""
    )


@pytest.mark.sqlserver
@pytest.mark.skipif(os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL required")
def test_repeat_candidates_are_identical_to_current_authorized_history(principals):
    store = _Window(principals["reader"])
    for filters in (
        {},
        {"teams": ("A",)},
        {"teams": ("B", "A"), "shift_number": 1},
        {"teams": ("C",)},  # outcome evidence but no SOI
        {"teams": ("D",)},  # selected shift without any outcomes
        {"teams": ("A ",)},
        {"superintendent": "North"},
        {"superintendent": "UNASSIGNED"},
        {"business_unit": "Plant "},
    ):
        rows = tuple(performance_store.jobs(store, SCOPE, START, END, **filters))
        expected = list(diagnostics.repeat_miss_jobs(rows, END))
        if not filters:
            assert expected == ["A", "A ", *[f"R{i:02}" for i in range(1, 52)], "a"]
        for offset in (0, 50, 100):
            page, count = performance_store.repeat_page(
                store,
                SCOPE,
                START,
                END,
                minimum=diagnostics.REPEAT_MIN_SHIFTS,
                offset=offset,
                limit=50,
                **filters,
            )
            assert page == expected[offset : offset + 50]
            assert count == (len(expected) if rows else None)


@pytest.mark.parametrize(
    ("total", "reported", "pages"),
    [(None, None, None), (0, [], 0), (1, [], 1), (52, ["T", "Z"], 2)],
)
def test_repeat_page_reads_only_requested_results(monkeypatch, total, reported, pages):
    selection = performance_store._Filter(SCOPE, START, END, teams=("A",), shift_number=1)
    calls = []

    class Cursor:
        def execute(self, query, params):
            where, args = selection.sql()
            assert where in query
            assert params == (*args, diagnostics.REPEAT_MIN_SHIFTS, 50, 50)
            calls.append("execute")

        def fetchone(self):
            return (total,)

        def nextset(self):
            return True

        def __iter__(self):
            yield from ((soi,) for soi in (reported or []))

    class Reader(SqlStore):
        def __init__(self):
            pass

        def resolve(self, table):
            assert table in {"focus.JobOutcome", "focus.TeamShiftPerformance"}
            return table

        @contextmanager
        def transaction(self):
            yield Cursor()
            calls.append("close")

    def selection_for(*args):
        assert args[-3:] == (1, START, END)
        return SimpleNamespace(missing=(), filters=lambda: {"teams": ("A",), "shift_number": 1})

    monkeypatch.setattr(rollup, "_select", selection_for)
    monkeypatch.setattr(history, "jobs", lambda *_a, **_k: pytest.fail("unbounded stream"))
    services = SimpleNamespace(
        settings=SimpleNamespace(scope_key=SCOPE, role="web"),
        repositories=SimpleNamespace(plans=SimpleNamespace(store=Reader())),
    )
    result = rollup.repeat_miss_page(services, None, "team", "A", END, 1, 2)
    assert calls == ["execute", "close"]
    assert result == {
        "repeat_miss_count": total,
        "repeat_miss_jobs": reported,
        "repeat_miss_page": 2,
        "repeat_miss_pages": pages,
        "repeat_miss_start": START,
        "repeat_miss_end": END,
    }
    services.settings.role = "source"
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        rollup.repeat_miss_page(services, None, "team", "A", END, 1, 2)


def test_incomplete_obligations_withhold_repeat_diagnosis(monkeypatch):
    monkeypatch.setattr(rollup, "_select", lambda *_: SimpleNamespace(missing=("shift",)))
    service = SimpleNamespace()
    result = rollup.repeat_miss_page(service, None, "team", "A", END, 1, 1)
    assert all(result["repeat_miss_" + k] is None for k in ("count", "jobs", "pages"))
