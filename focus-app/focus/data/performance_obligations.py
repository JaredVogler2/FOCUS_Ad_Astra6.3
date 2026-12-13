"""Attribution-only reads for team-shifts that do not have a performance row yet.

The caller selects the finalized EXECUTABLE plan of record for each shift. Never
read plan payloads, assignment details, goal units, claims or grade components
to discover the members of a group.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime

from focus.codec import canonical_bytes
from focus.data.command_reads import CommandReads, _instant, _stamp
from focus.data.fixture_store import FixtureStore
from focus.data.performance_store import _exact, _Filter
from focus.data.sql import SqlError


@dataclass(frozen=True, slots=True)
class Missing:
    team: str
    shift_id: str
    production_day: date
    shift_number: int
    superintendent: str | None
    business_unit: str
    deadline: datetime
    owner_known: bool


def _fixture(reader, plans, start, end, number, now):
    store, scope = reader.store, reader.scope_key
    filters = _Filter(scope, start, end, teams=reader.teams, shift_number=number)
    recorded = {
        (r["team"], r["shift_id"])
        for _, r in store.display_history(scope, "membership", start=start, end=end)
        if filters.accepts(r)
    }
    pub = reader._publication
    slot = "publication:" + scope
    absent = defaultdict(dict)

    def consider(pid, row):
        team, sid = row["team"], row["shift_id"]
        if not reader._allowed(team) or (team, sid) in recorded:
            return
        selected = plans.get(sid)
        if not selected or selected[0] != pid:
            return
        # Legacy GoalChoice predates per-team overtime. Withhold at wall end
        # rather than ever display a complete total with one obligation absent.
        end = _instant(row["deadline"]) if row.get("deadline") else selected[2]
        absent[pid][team, sid] = end

    for pid in sorted({p[0] for p in plans.values()}):
        tables = pub["tables"][pid]
        refs = tables["GoalDeadline"] if "GoalDeadline" in tables else tables["GoalChoice"]
        for row in store._records(slot, refs):
            consider(pid, row)

    slot = "observations:" + scope
    projected = store.display_index(slot, scope).get("tables", {})
    for row in store._records(
        slot, projected.get("AddedGoalDeadline", projected.get("empty_goals", ()))
    ):
        if not row.get("ingested_at") or _instant(row["ingested_at"]) <= now:
            consider(row["plan_id"], row)

    for pid, keys in absent.items():
        header = reader.source(pub["plans"][pid]["source_run_id"])
        snapshot = header["snapshot_id"]
        if not snapshot:
            raise SqlError("GOAL_HISTORY_MISMATCH")
        chart = defaultdict(list)
        for row in store.display_rows(scope, snapshot, "SnapshotOrgChartEntry"):
            if reader._allowed(row["Team"]):
                chart[row["Team"]].append(row)
        retained = {r["ShiftId"] for r in store.display_rows(scope, snapshot, "SnapshotShift")}
        for (team, sid), deadline in keys.items():
            at = plans[sid][1]
            owners = [
                r["Superintendent"]
                for r in chart[team]
                if _instant(r["FromUtc"]) <= at and (not r["ToUtc"] or at < _instant(r["ToUtc"]))
            ]
            if len(owners) > 1:
                raise SqlError("GOAL_HISTORY_MISMATCH")
            yield team, sid, deadline, owners[0] if owners else None, sid in retained


def _sql(reader, plans, now):
    table = reader._table
    where, args = _exact("g.ScopeKey", reader.scope_key)
    if reader.teams is not None:
        where += """ AND EXISTS (SELECT 1 FROM OPENJSON(%s) x WHERE x.value=g.Team
                  AND CONVERT(varbinary(160),x.value)=CONVERT(varbinary(160),g.Team))"""
        args += (canonical_bytes(sorted(reader.teams)).decode(),)
    # One plan per shift, passed as a single bound parameter even over 400 days.
    wanted = canonical_bytes(
        [{"plan": pid, "shift": sid} for sid, (pid, _, _) in plans.items()]
    ).decode()
    with reader.store.transaction() as cur:
        cur.execute(
            f"""
            SELECT g.Team,g.ShiftId,COALESCE(g.OvertimeEndUtc,g.WindowEndUtc),
                   o.Superintendent,t.ShiftId
              FROM OPENJSON(%s) WITH (PlanId varchar(80) '$.plan', ShiftId varchar(48) '$.shift') d
              JOIN {table("FrozenGoal")} g ON g.PlanId=d.PlanId AND g.ShiftId=d.ShiftId
               AND CONVERT(varbinary(48),d.ShiftId)=CONVERT(varbinary(48),g.ShiftId)
              JOIN {table("PublishedPlan")} p ON p.PlanId=g.PlanId AND p.Purpose='EXECUTABLE'
               AND CONVERT(varbinary(256),p.ScopeKey)=CONVERT(varbinary(256),g.ScopeKey)
              LEFT JOIN {table("TeamShiftPerformance")} s
                ON s.ScopeKey=g.ScopeKey AND s.Team=g.Team AND s.ShiftId=g.ShiftId
               AND CONVERT(varbinary(256),s.ScopeKey)=CONVERT(varbinary(256),g.ScopeKey)
               AND CONVERT(varbinary(160),s.Team)=CONVERT(varbinary(160),g.Team)
               AND CONVERT(varbinary(48),s.ShiftId)=CONVERT(varbinary(48),g.ShiftId)
              LEFT JOIN {table("SnapshotShift")} t ON t.SnapshotId=p.SnapshotId AND t.ShiftId=g.ShiftId
              LEFT JOIN {table("SnapshotOrgChartEntry")} o ON o.SnapshotId=p.SnapshotId AND o.Team=g.Team
               AND CONVERT(varbinary(160),o.Team)=CONVERT(varbinary(160),g.Team)
               AND o.FromUtc<=g.WindowStartUtc AND (o.ToUtc IS NULL OR g.WindowStartUtc<o.ToUtc)
             WHERE {where} AND s.EvaluationId IS NULL AND
                (g.UnitCount>0 OR EXISTS (SELECT 1 FROM {table("GoalAmendment")} a
                  WHERE a.GoalId=g.GoalId AND a.IngestedAtUtc<=%s
                   AND CONVERT(varbinary(256),a.ScopeKey)=CONVERT(varbinary(256),g.ScopeKey)))""",
            (wanted, *args, _stamp(now)),
        )
        for team, sid, deadline, owner, retained in cur:
            yield team, sid, _instant(deadline), owner, retained == sid


def absent(reader: CommandReads, plans, start, end, number, now):
    """Return missing coordinates only, including open obligations for authorization."""
    if not plans:
        return ()
    rows = (
        _fixture(reader, plans, start, end, number, now)
        if isinstance(reader.store, FixtureStore)
        else _sql(reader, plans, now)
    )
    result = {}
    for team, sid, deadline, owner, known in rows:
        if (team, sid) in result or sid not in plans or not reader._allowed(team):
            raise SqlError("GOAL_HISTORY_MISMATCH")
        _, day, slot = sid.rsplit(":", 2)
        result[team, sid] = Missing(
            team, sid, date.fromisoformat(day), int(slot[1]), owner, reader.scope_key, deadline, known
        )
    return tuple(result[k] for k in sorted(result))


def amendment_revision(store, scope):
    """Direct amendment writes can precede publication of a new observation head."""
    if isinstance(store, FixtureStore):
        return store.display_hint("observations:" + scope).get("sha")
    where, args = _exact("ScopeKey", scope)
    with store.transaction() as cur:
        cur.execute(
            f"SELECT COUNT_BIG(*) FROM {store.resolve('focus.GoalAmendment')} WHERE {where}", args
        )
        return cur.fetchone()[0]
