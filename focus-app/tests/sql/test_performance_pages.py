"""Check SQL page membership, exact totals and per-job detail against the full fold."""

import os
from contextlib import contextmanager
from datetime import date
from fractions import Fraction

import pytest

from focus.data import performance_pages, performance_store
from focus.data.sql_store import SqlStore
from focus.ids import digest_id
from focus.performance.rollup import job_patterns
from tests.sql.test_pipeline_grants import principals

__all__ = ("principals",)
DAY = date(2026, 10, 26)
SCOPE = "Page Test"


class _SeededReader(SqlStore):
    """Use the installed reader and the exact column types, without modifying replica history."""

    def __init__(self, reader):
        self.reader = reader

    def resolve(self, name):
        return {
            "focus.TeamShiftPerformance": "#TestShifts",
            "focus.JobOutcome": "#TestJobs",
            "focus.JobName": "#TestNames",
        }[name]

    @contextmanager
    def transaction(self):
        with self.reader.transaction() as cur:
            for name in ("focus.TeamShiftPerformance", "focus.JobOutcome", "focus.JobName"):
                cur.execute(
                    f"SELECT TOP (0) * INTO {self.resolve(name)} FROM {self.reader.resolve(name)}"
                )
            _insert(cur)
            yield cur


def _insert(cur):
    cur.execute(
        """INSERT #TestShifts
        (ScopeKey,Team,ShiftId,ProductionDay,ShiftNumber,WindowStartUtc,WindowEndUtc,
         Superintendent,BusinessUnit,Status,EvaluationId,Revision,PolicySha,
         ComponentsPayload,EvaluatedAtUtc,Version)
        VALUES
        (N'Page Test',N'A','S1','20261026',1,'20261026','20261027',N'North',N'Plant','unknown','E1',1,'x',0x01,'20261027',1),
        (N'Page Test',N'A','S2','20261026',2,'20261026','20261027',NULL,N'Plant','unknown','E2',1,'x',0x01,'20261027',1),
        (N'Page Test',N'B','S1','20261026',1,'20261026','20261027',N'North',N'Plant','unknown','E3',1,'x',0x01,'20261027',1),
        (N'Page Test',N'A','S3','20261025',3,'20261025','20261026',N'North',N'Plant','unknown','E4',1,'x',0x01,'20261027',1),
        (N'Page Test ',N'A','S1','20261026',1,'20261026','20261027',N'North',N'Plant','unknown','E5',1,'x',0x01,'20261027',1);
        INSERT #TestNames(ScopeKey,Soi,Description,UpdatedAtUtc)
        VALUES(N'Page Test','ABC',N'Vérifier','20261027');
        INSERT #TestJobs
        (ScopeKey,EvaluationId,Seq,Team,ShiftId,ProductionDay,Soi,JobId,LineNumber,
         Minutes,Outcome,OutOfSequence,Causes,PriorityTier)
        SELECT s.ScopeKey,s.EvaluationId,v.Seq,s.Team,s.ShiftId,s.ProductionDay,
               v.Soi,v.JobId,v.LineNumber,v.Minutes,v.Outcome,v.Oos,v.Causes,'MUST'
        FROM #TestShifts s JOIN (VALUES
        ('E1',1,'ABC',NULL,11,0.000001,'done',0,NULL),
        ('E1',2,'ABC',NULL,11,1.000011,'missed',0,'PART,PART,TOOL'),
        ('E1',3,'ABC ',NULL,11,5.000001,'excused',0,'PART'),
        ('E1',4,'abc',NULL,11,2.333333,'unplanned',1,NULL),
        ('E1',5,NULL,%s,NULL,9999999999999.999999,'done',0,NULL),
        ('E1',6,NULL,%s,NULL,9999999999999.999999,'done',0,NULL),
        ('E2',1,'ABC',NULL,12,0.400001,'done',0,NULL),
        ('E2',2,'ABC',NULL,11,0.100002,'open',0,NULL),
        ('E2',3,'ABC',NULL,NULL,NULL,'no_plan',1,NULL),
        ('E3',1,'OTHER',NULL,7,NULL,'missed',0,'OTHER'),
        ('E4',1,'PRIOR',NULL,7,300,'missed',0,NULL),
        ('E5',1,'HIDDEN',NULL,7,600,'done',0,NULL)
        ) v(EvaluationId,Seq,Soi,JobId,LineNumber,Minutes,Outcome,Oos,Causes)
        ON v.EvaluationId=s.EvaluationId;""",
        ("JOB-" + "1" * 64, "JOB-" + "1" * 63 + "2"),
    )


@pytest.mark.sqlserver
@pytest.mark.skipif(os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL required")
def test_pages_equal_authorized_current_job_stream(principals):
    store = _SeededReader(principals["reader"])
    for filters in (
        {},
        {"teams": ("A",)},
        {"teams": ("A",), "shift_number": 1},
        {"superintendent": "UNASSIGNED"},
        {"teams": ("A ",)},
    ):
        all_rows = tuple(performance_store.jobs(store, SCOPE, DAY, DAY, **filters))
        assert not {"PRIOR", "HIDDEN"} & {row.job.soi for row in all_rows}
        for group in ("job", "job_aircraft"):
            for number in (1, 2, 3, 4, 5):
                options = {"group": group, "job_page": number, "limit": 2}
                expected = job_patterns(all_rows, **options)
                rows, totals = performance_store.job_page(store, SCOPE, DAY, DAY, **options, **filters)
                actual = job_patterns(rows, group=group, limit=500)
                assert actual["jobs"] == expected["jobs"]
                assert totals == expected["totals"]
                assert totals["done"] is not None
                if not filters:
                    assert totals["missed"] is totals["planned_minutes"] is None
                    assert totals["no_plan"] is totals["out_of_sequence"] is None
                    assert totals["done"] > 10**13


def test_driver_keeps_exact_decimals_and_streams_units_after_totals():
    raw = "19999999999999.999999"
    f = performance_store._Filter(SCOPE, DAY, DAY, teams=("A",))
    stored = []

    class Cursor:
        def execute(self, query, args):
            assert f.sql()[0] in query and args == (*f.sql()[1], 3, 4)

        def fetchone(self):
            return (3, None, raw, None, "0", "0", "0", "0", raw)

        def nextset(self):
            return True

        def __iter__(self):
            stored.append("read")
            yield (
                "E1",
                "A",
                "S1",
                DAY.isoformat(),
                None,
                None,
                digest_id("JOB", ("job",)),
                "done",
                1,
                True,
                2,
                None,
                None,
                None,
                "planned",
                "TOOL",
                "MUST",
                None,
            )

    class Store:
        resolve = staticmethod(str)

        @contextmanager
        def transaction(self):
            yield Cursor()
            stored.append("closed")

    stream, totals = performance_pages.page(Store(), f, group="job_aircraft", limit=2, job_page=2)
    assert totals["groups"] == 3 and totals["done"] == Fraction(raw)
    assert totals["missed"] is totals["planned_minutes"] is None
    assert not stored
    (unit,) = stream
    assert unit.job.causes == "TOOL" and unit.job.out_of_sequence
    assert stored == ["read", "closed"]
