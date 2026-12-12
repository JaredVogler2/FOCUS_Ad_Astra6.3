"""Two-session synthetic replay of ST-04 in the local SQL review database."""
from hashlib import sha256
import gzip
import json

from sql_probe import DB, POLICY, connect, encode, scalar

VISIBLE = """SELECT TOP(1) SourceRevision,Team FROM focus_stage.ClockObservation
    WHERE SourceEventKey=%s AND ObservedAtUtc <= '2026-10-26T10:00:00'
    ORDER BY TRY_CONVERT(bigint,SourceRevision) DESC, SourceRevision COLLATE Latin1_General_BIN2 DESC"""
EVENT = """INSERT focus_stage.ClockObservation
    (SourceEventKey, SourceRevision, LineNumber, NativeSoi, PersonKey, Team, StartUtc,
     EndUtc, IsVoided, ObservedAtUtc)
    VALUES (%s, %s, 1301, 'TEST', %s, %s, '2026-10-26T07:00:00', '2026-10-26T08:00:00', 0, %s)"""


def experiment(held):
    # Synthetic two-field capture to isolate the SQL visibility question. No application code.
    suffix = "pinned" if held else "split"
    key, person = f"E-{suffix}", f"P-{suffix}"
    run = "RUN-" + sha256(suffix.encode()).hexdigest()
    with connect() as source, connect() as producer:
        a, b = source.cursor(), producer.cursor()
        a.execute("SET NOCOUNT ON; EXECUTE AS USER='bench_src'")
        b.execute("SET NOCOUNT ON; EXECUTE AS USER='bench_pub'")
        a.execute("""DECLARE @replayed bit; EXEC focus.usp_BeginSourceRun %s,
                   'SITE=DEMO;PROGRAM=787',%s,'FIXTURE','2026-10-26T10:00:00',%s,'review',
                   'synthetic',@replayed OUTPUT""", (run, suffix, POLICY))
        b.execute(EVENT, (key, "1", person, "PROD-A", "2026-10-26T09:10:00"))
        a.execute("SET TRANSACTION ISOLATION LEVEL SNAPSHOT; BEGIN TRANSACTION")
        receipt = scalar(a, """SELECT CAST(CoveredThroughUtc AS varchar(40)) FROM focus_stage.ProducerReceipt
                            WHERE Feed='clock_observations' AND Complete=1""")
        a.execute(VISIBLE, (key,))
        captured = a.fetchone()
        raw = (encode(captured) + "\n").encode()
        if not held:
            a.execute("COMMIT TRANSACTION")
        a.execute("""INSERT focus.SourceDataset (SourceDatasetId,SourceRunId,DatasetName,SourceObject,
            Mandatory,ReceiptStatus,RowsCaptured,QuerySha,SchemaSha,ContentSha,CapturedAtUtc,
            CompleteReceipt,PayloadGzip) VALUES (%s,%s,'clock_observations','focus_stage.ClockObservation',
            0,'ROWS',1,%s,%s,%s,SYSUTCDATETIME(),CONVERT(varbinary(max),%s,2),CONVERT(varbinary(max),%s,2))""",
                  ("DS-" + sha256(suffix.encode()).hexdigest(), run, sha256(VISIBLE.encode()).hexdigest(),
                   sha256(b"two-column probe").hexdigest(), sha256(raw).hexdigest(),
                   encode({"covered": receipt}).encode().hex(), gzip.compress(raw, mtime=0).hex()))
        b.execute("BEGIN TRANSACTION")
        b.execute(EVENT, (key, "2", person, "PROD-B", "2026-10-26T09:45:00"))
        b.execute("""UPDATE focus_stage.ProducerReceipt SET UpstreamRevision=%s, UpdatedAtUtc=SYSUTCDATETIME()
                  WHERE Feed='clock_observations'""", (suffix + "-2",))
        b.execute("COMMIT TRANSACTION")
        a.execute("""DECLARE @n int,@sha char(64); EXEC focus.usp_InferMechanicTeams %s,
                  '2026-10-26',30,'S07-plurality-v2',@n OUTPUT,@sha OUTPUT""", (run,))
        team = next(r[1] for r in a.fetchall() if r[0] == person)
        while a.nextset():
            pass
        if held:
            a.execute("COMMIT TRANSACTION")
        a.execute("SELECT PayloadGzip FROM focus.SourceDataset WHERE SourceRunId=%s", (run,))
        assert gzip.decompress(a.fetchone()[0]) == raw
        a.execute(VISIBLE, (key,))
        latest = a.fetchone()
        return dict(session=suffix, captured=captured, inferred=team, after_commit=latest)


def main():
    with connect() as setup:
        c = setup.cursor()
        if scalar(c, "SELECT DB_NAME()") != DB or scalar(c, "SELECT COUNT(*) FROM focus_stage.ClockObservation"):
            raise RuntimeError("Requires a dedicated, fresh synthetic SQL fixture after the timing probes")
        c.execute("ALTER DATABASE [FOCUS_REVIEW_3B9E694] SET ALLOW_SNAPSHOT_ISOLATION ON")
        c.execute("""CREATE USER bench_pub WITHOUT LOGIN;
            ALTER ROLE focus_observation_producer ADD MEMBER bench_pub;
            INSERT focus_stage.ProducerReceipt (Feed,FeedKind,Complete,CertifiedEmpty,CoveredThroughUtc,
            Producer,UpstreamRevision,UpdatedAtUtc) VALUES ('clock_observations','EVENT',1,0,
            '2026-10-26T09:30:00','synthetic','1',SYSUTCDATETIME())""")
    for held in [False, True]:
        receipt = experiment(held)
        print(json.dumps(receipt))
        assert receipt["captured"] == ("1", "PROD-A")
        assert receipt["inferred"] == ("PROD-A" if held else "PROD-B")
        assert receipt["after_commit"] == ("2", "PROD-B")


if __name__ == "__main__":
    main()
