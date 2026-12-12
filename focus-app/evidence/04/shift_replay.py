"""Storage regression for an intraday shift. No score, scheduling or dispatch.

Exercise the disposable producer and evaluator roles sequentially in a transaction.
This deliberately makes no claim about concurrency, all-feed coverage or durability.
"""

import json
import os
from contextlib import closing
from datetime import datetime

from focus.data.sql import SqlCatalog, SqlConnectionFactory

from .rehearse import ROOT, settings

START = datetime(2026, 10, 26, 10)
PLAN = "PLN-" + "1" * 64
GOAL = "GOAL-" + "1" * 64
EVENTS = "lifecycle_events"
HOLDS = "inspection_holds"


class Replay:
    """Two-part key for the small synthetic event projection, with all revisions retained."""

    def __init__(self, start):
        self.through = start
        self.events = {}

    def collect(self, complete, through, rows):
        if not complete or through is None or through < self.through:
            raise ValueError("Missing or regressing coverage")
        pending = self.events.copy()
        for key, revision, kind, verified, observed in rows:
            value = (kind, verified, observed)
            if pending.setdefault((key, revision), value) != value:
                raise ValueError("Conflicting event revision")
        added = len(pending) - len(self.events)
        self.through, self.events = through, pending
        return added


def _frozen(cur, names):
    cur.execute(
        f"""
        SELECT h.PlanId, h.Version, g.GoalId, g.MembershipSha, g.OriginalPersonMinutesDisplay,
               g.Payload, u.UnitId, u.LineNumber, u.Soi, u.StandardPersonMinutesDisplay
          FROM {names("focus.PlanHead")} h
          JOIN {names("focus.FrozenGoal")} g ON g.PlanId=h.PlanId
          JOIN {names("focus.GoalUnit")} u ON u.GoalId=g.GoalId
         WHERE h.PlanId=%s AND h.Purpose='EXECUTABLE' AND g.GoalId=%s
    """,
        (PLAN, GOAL),
    )
    rows = cur.fetchall()
    if len(rows) != 1 or rows[0][1] != 1 or rows[0][4] != 200 or rows[0][7:9] != (1301, "DEMO-ORDER01"):
        raise RuntimeError("Expected the published SQL smoke goal")
    return rows[0]


def _empty(cur, names):
    for table in ("LifecycleEvent", "ProducerReceipt", "InspectionHold"):
        cur.execute(f"SELECT COUNT_BIG(*) FROM {names('focus_stage.' + table)}")
        if cur.fetchone() != (0,):
            raise RuntimeError("Expected empty isolated landing fixtures")
    cur.execute("SELECT DATABASE_PRINCIPAL_ID('shift_writer'),DATABASE_PRINCIPAL_ID('shift_reader')")
    if cur.fetchone() != (None, None):
        raise RuntimeError("Unexpected shift users")


def _deliver(cur, names, step, event, through):
    # Only the synthetic producer writes landing tables. The application adapter
    # still rejects landing targets. The fixture has no real source connection.
    key, revision, kind, verified, t = event
    cur.execute(
        f"""
        INSERT {names("focus_stage.LifecycleEvent")}
        (SourceEventKey,SourceRevision,SourceSequence,LineNumber,Soi,PhaseKind,PhaseOrdinal,
         EventKind,EffectiveAtUtc,RecordedAtUtc,ObservedAtUtc,Verified,VerifiedBy)
        VALUES (%s,%s,%s,1301,'DEMO-ORDER01','WORK',0,%s,%s,%s,%s,%s,%s)
    """,
        (key, revision, step, kind, t, t, t, verified, "fixture" if verified else None),
    )
    batch = "synthetic-hold" if step == 2 else None
    if batch:
        cur.execute(
            f"""
            INSERT {names("focus_stage.InspectionHold")}
            (BatchId,LineNumber,Soi,HoldSequence,AfterWorkMinutes,InspectorMinutes)
            VALUES (%s,1301,'DEMO-ORDER01',1,30,45)
        """,
            (batch,),
        )
    receipts = names("focus_stage.ProducerReceipt")
    for feed, mode, rows, current in (
        (EVENTS, "EVENT", 1, None),
        (HOLDS, "SNAPSHOT", int(bool(batch)), batch),
    ):
        if step == 1:
            cur.execute(
                f"""
                INSERT {receipts}
                (Feed,FeedKind,Complete,CertifiedEmpty,CurrentBatchId,RowsPublished,CoveredThroughUtc,
                 Producer,UpstreamRevision,UpdatedAtUtc)
                VALUES (%s,%s,1,%s,%s,%s,%s,'synthetic',%s,%s)
            """,
                (feed, mode, int(not rows), current, rows, through, str(step), max(t, through)),
            )
        else:
            cur.execute(
                f"""
                UPDATE {receipts}
                SET CertifiedEmpty=%s,CurrentBatchId=%s,RowsPublished=%s,CoveredThroughUtc=%s,
                    UpstreamRevision=%s,UpdatedAtUtc=%s WHERE Feed=%s
            """,
                (int(not rows), current, rows, through, str(step), max(t, through), feed),
            )


def _replay(cur, names):
    baseline = _frozen(cur, names)
    replay = Replay(START)
    events = names("focus_stage.LifecycleEvent")
    receipts = names("focus_stage.ProducerReceipt")
    holds = names("focus_stage.InspectionHold")
    # A more recent event is visible before an older one. The first receipt
    # only certifies completeness up to 10:30. The 10:37 event arrives next.
    deliveries = [
        (
            ("finish", "1", "REPORTED_COMPLETION", False, START.replace(minute=40)),
            START.replace(minute=30),
        ),
        (("begin", "1", "STARTED", False, START.replace(minute=37)), START.replace(minute=45)),
        (("finish", "2", "COMPLETED", True, START.replace(hour=11)), START.replace(hour=11)),
    ]
    history, added = [], []
    high = None
    for step, (event, through) in enumerate(deliveries, 1):
        cur.execute("EXECUTE AS USER='shift_writer'")
        try:
            _deliver(cur, names, step, event, through)
        finally:
            cur.execute("REVERT")
        cur.execute("EXECUTE AS USER='shift_reader'")
        try:
            cur.execute(
                f"SELECT Complete,CoveredThroughUtc,RowsPublished FROM {receipts} WHERE Feed=%s",
                (EVENTS,),
            )
            complete, certified, expected = cur.fetchone()
            cur.execute(
                f"""
                SELECT SourceEventKey,SourceRevision,EventKind,Verified,ObservedAtUtc
                FROM {events} WHERE ObservedAtUtc >= %s ORDER BY ObservedAtUtc, SourceEventKey, SourceRevision
            """,
                (replay.through,),
            )
            rows = cur.fetchall()
            new = replay.collect(complete, certified, rows)
            if new != expected or replay.collect(complete, certified, rows) != 0:
                raise RuntimeError("Lost or duplicated a delivered event")
            added.append(new)
            if step == 1:
                high = max(row[-1] for row in rows)
            if step == 2:
                cur.execute(f"SELECT COUNT(*) FROM {events} WHERE ObservedAtUtc>%s", (high,))
                if cur.fetchone() != (0,) or ("begin", "1") not in replay.events:
                    raise RuntimeError("Late arrival case changed")
            cur.execute(
                f"""
                SELECT r.Complete, r.CertifiedEmpty, r.RowsPublished, COUNT(h.BatchId)
                FROM {receipts} r LEFT JOIN {holds} h ON h.BatchId=r.CurrentBatchId WHERE r.Feed=%s
                GROUP BY r.Complete,r.CertifiedEmpty,r.RowsPublished
            """,
                (HOLDS,),
            )
            ok, empty, expected, active = cur.fetchone()
            if not ok or expected != active or empty != (active == 0):
                raise RuntimeError("Unexpected inspection coverage")
            history.append(active)
            if _frozen(cur, names) != baseline:
                raise RuntimeError("Accepted goal or plan changed")
        finally:
            cur.execute("REVERT")
    if history != [0, 1, 0] or len(replay.events) != len(deliveries):
        raise RuntimeError("Incomplete history")
    for (key, revision, kind, verified, observed), _ in deliveries:
        if replay.events[key, revision] != (kind, verified, observed):
            raise RuntimeError("Event changed in transit")
    return {
        "synthetic": True,
        "scope": "single-transaction observation storage test only",
        "new_event_revisions": added,
        "additional_on_duplicate_delivery": 0,
        "late_start_found_from_previous_coverage": True,
        "late_start_found_from_latest_timestamp": False,
        "active_inspection_holds": history,
        "frozen_standard_person_minutes": int(baseline[4]),
        "plan_and_goal_unchanged": True,
        "schedule_runs": 0,
        "official_grade": None,
    }


def run(conn, catalog):
    with closing(conn.cursor()) as cur:
        cur.execute("SELECT DB_NAME(), USER_NAME(), @@TRANCOUNT, XACT_STATE()")
        name, user, depth, state = cur.fetchone()
        if name not in {"FOCUS_VERIFY", "FOCUS_REVIEW_3B9E694"} or (user, depth, state) != (
            "dbo",
            1,
            1,
        ):
            raise RuntimeError("Disposable transaction required")
        _empty(cur, catalog.resolve)
        try:
            cur.execute("""
                SET NOCOUNT ON; SET XACT_ABORT ON;
                CREATE USER [shift_writer] WITHOUT LOGIN;
                ALTER ROLE [focus_observation_producer] ADD MEMBER [shift_writer];
                CREATE USER [shift_reader] WITHOUT LOGIN;
                ALTER ROLE [focus_evaluator] ADD MEMBER [shift_reader];
            """)
            result = _replay(cur, catalog.resolve)
        finally:
            conn.rollback()
        _empty(cur, catalog.resolve)
        return {**result, "landing_rows_after_rollback": 0}


if __name__ == "__main__":
    with closing(SqlConnectionFactory(settings(os.environ)).connect()) as conn:
        print(json.dumps(run(conn, SqlCatalog(ROOT)), sort_keys=True, indent=2))
