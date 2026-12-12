"""Synthetic counterexample for an intraday reader using only MAX(ObservedAtUtc).

One reader and producer on the installed schema. A single event feed and one
replacement-batch feed illustrate coverage limits. No grade or dispatch logic.
"""
import json
from sql_probe import DB, connect, scalar


def main():
    with connect() as source, connect() as reader:
        p, r = source.cursor(), reader.cursor()
        if scalar(p, "SELECT DB_NAME()") != DB or scalar(p, """SELECT COUNT(*) FROM
               focus_stage.ProducerReceipt WHERE Feed IN ('lifecycle_events','inspection_holds')"""):
            raise RuntimeError("Use the disposable review fixture only")
        p.execute("""CREATE USER bench_eval WITHOUT LOGIN;
                  ALTER ROLE focus_evaluator ADD MEMBER bench_eval""")
        p.execute("EXECUTE AS USER='bench_pub'; SET NOCOUNT ON; SET XACT_ABORT ON")
        r.execute("""EXECUTE AS USER='bench_eval'; SET NOCOUNT ON;
                  SET TRANSACTION ISOLATION LEVEL SNAPSHOT""")
        event = """INSERT focus_stage.LifecycleEvent
          (SourceEventKey,SourceRevision,SourceSequence,LineNumber,Soi,EventKind,
          EffectiveAtUtc,RecordedAtUtc,ObservedAtUtc,Verified)
          VALUES (%s,'1',1,1301,%s,'STARTED',%s,%s,%s,0)"""
        p.execute("BEGIN TRANSACTION")
        t = "2026-10-26T09:40:00"
        p.execute(event, ("K1", "TEST1", t, t, t))
        p.execute("""INSERT focus_stage.ProducerReceipt
          (Feed,FeedKind,Complete,CertifiedEmpty,RowsPublished,CoveredThroughUtc,
          Producer,UpstreamRevision,UpdatedAtUtc)
          VALUES ('lifecycle_events','EVENT',1,0,1,'2026-10-26T09:30:00','test','1',SYSUTCDATETIME()),
          ('inspection_holds','SNAPSHOT',1,1,0,'2026-10-26T09:30:00','test','1',SYSUTCDATETIME())""")
        p.execute("COMMIT TRANSACTION")
        holds = """SELECT COUNT(*) FROM focus_stage.InspectionHold h
                   JOIN focus_stage.ProducerReceipt pr ON h.BatchId=pr.CurrentBatchId
                   WHERE pr.Feed='inspection_holds' AND pr.Complete=1"""
        r.execute("BEGIN TRANSACTION")
        covered = scalar(r, """SELECT CoveredThroughUtc FROM focus_stage.ProducerReceipt
                         WHERE Feed='lifecycle_events'""")
        high = scalar(r, "SELECT MAX(ObservedAtUtc) FROM focus_stage.LifecycleEvent")
        initial = scalar(r, "SELECT COUNT(*) FROM focus_stage.LifecycleEvent")
        before = scalar(r, holds)
        r.execute("COMMIT TRANSACTION")

        # K2 was observed after the certified coverage time, but earlier than K1.
        p.execute("BEGIN TRANSACTION")
        t = "2026-10-26T09:37:00"
        p.execute(event, ("K2", "TEST2", t, t, t))
        p.execute("""UPDATE focus_stage.ProducerReceipt SET UpstreamRevision='2',
                  UpdatedAtUtc=SYSUTCDATETIME(),CoveredThroughUtc='2026-10-26T09:45:00'
                  WHERE Feed='lifecycle_events';
                  INSERT focus_stage.InspectionHold
                  (BatchId,LineNumber,Soi,HoldSequence,AfterWorkMinutes,InspectorMinutes)
                  VALUES ('B2',1301,'TEST1',1,30,45);
                  UPDATE focus_stage.ProducerReceipt SET CurrentBatchId='B2',RowsPublished=1,
                  UpstreamRevision='2',UpdatedAtUtc=SYSUTCDATETIME(),CertifiedEmpty=0,
                  CoveredThroughUtc='2026-10-26T09:45:00' WHERE Feed='inspection_holds';
                  COMMIT TRANSACTION""")
        middle = scalar(r, holds)
        p.execute("""UPDATE focus_stage.ProducerReceipt SET CurrentBatchId=NULL,RowsPublished=0,
                  UpstreamRevision='3',UpdatedAtUtc=SYSUTCDATETIME(),CertifiedEmpty=1,
                  CoveredThroughUtc='2026-10-26T10:00:00' WHERE Feed='inspection_holds'""")
        r.execute("BEGIN TRANSACTION")
        after = scalar(r, holds)
        total = scalar(r, "SELECT COUNT(*) FROM focus_stage.LifecycleEvent")
        r.execute("SELECT COUNT(*) FROM focus_stage.LifecycleEvent WHERE ObservedAtUtc > %s", (high,))
        new_by_high = r.fetchone()[0]
        r.execute("""SELECT SourceEventKey,SourceRevision FROM focus_stage.LifecycleEvent
                     WHERE ObservedAtUtc >= %s""", (covered,))
        replay = set(r.fetchall())
        r.execute("COMMIT TRANSACTION")
        assert (initial, total, new_by_high, replay) == (1, 2, 0, {("K1", "1"), ("K2", "1")})
        assert (before, middle, after) == (0, 1, 0)
        print(json.dumps(dict(covered=covered.isoformat(), high=high.isoformat(), initial=initial,
                              final=total, new_by_max_timestamp=new_by_high,
                              recovered_by_overlap=len(replay) - initial,
                              active_inspection_holds=[before, middle, after])))


if __name__ == "__main__":
    main()
