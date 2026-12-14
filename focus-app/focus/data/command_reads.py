"""Scope-restricted command lookups over accepted projections and evaluator facts.

All SQL parameters come from bound values. Team and scope comparisons include a
binary test so a permissive database collation cannot widen permission. Fixture
reads consume only the corresponding projections, never the scheduling inputs.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC
from functools import cached_property

from focus.codec import canonical_bytes, decode_canonical
from focus.contracts.events import DisruptionClaim, ExcusalDecision, GoalAmendmentFact, LifecycleEvent
from focus.contracts.planning import FrozenGoal
from focus.data.fixture_store import FixtureStore
from focus.data.payloads import decode_base64
from focus.data.plan_reads import PlanReads
from focus.data.sourcetime import parse_datetime
from focus.data.sql import SqlError
from focus.data.sql_observations import _decode
from focus.data.sql_store import SqlStore
from focus.ids import PersonKey, digest_id
from focus.timebase import as_utc

_FACTS = {
    "claims": ("DisruptionClaim", "ClaimId", DisruptionClaim),
    "decisions": ("ExcusalDecision", "DecisionId", ExcusalDecision),
    "amendments": ("GoalAmendment", "AmendmentId", GoalAmendmentFact),
}


def _instant(value):
    value = parse_datetime(value)
    return as_utc(value) if value.tzinfo else value.replace(tzinfo=UTC)


def _stamp(value):
    return as_utc(value).replace(tzinfo=None).isoformat(timespec="microseconds")


def _exact(column, value):
    return f"{column}=%s AND CONVERT(varbinary(256),{column})=%s", (
        value,
        bytearray(value.encode("utf-16le")),
    )


def _bind(values):
    return ",".join("%s" for _ in values)


@dataclass
class CommandReads:
    """Request-local view. None means an explicitly authorized all-team scope."""

    store: FixtureStore | SqlStore
    scope_key: str
    teams: frozenset[str] | None

    def _table(self, name):
        return self.store.resolve("focus." + name)

    def _allowed(self, team):
        return self.teams is None or team in self.teams

    def reported_blockers(self, start, end, as_of, line=None):
        """Stream one reporting window. Team and route live inside the sealed payload."""
        first, last, cutoff = map(_stamp, (start, end, as_of))

        def from_fixture(rows):
            for row in rows:
                if not first <= row["recorded_at_utc"] < last or row["ingested_at_utc"] > cutoff:
                    continue
                if line is not None and row["line_number"] != line:
                    continue
                sha = row["content_sha"]
                raw = decode_base64(row["payload_b64"], sha, max_bytes=2**31 - 1)
                yield _decode(LifecycleEvent, row["event_id"], raw, sha, row["ingested_at_utc"])

        def from_sql():
            where, args = _exact("ScopeKey", self.scope_key)
            clause = "" if line is None else " AND LineNumber=%s"
            # Recorded <= ingested. The lower bound can use IX_Event_Ingested
            # while still admitting reports a worker ingested after shift end.
            with self.store.transaction() as cur:
                cur.execute(
                    f"""SELECT EventId,Payload,ContentSha,CONVERT(varchar(27),IngestedAtUtc,126)
                        FROM {self._table("Event")}
                        WHERE {where} AND Feed='reported_observations' AND Origin='REPORTED'
                        AND EventType='REPORTED_BLOCKER' AND Verified=0
                        AND RecordedAtUtc>=%s AND RecordedAtUtc<%s
                        AND IngestedAtUtc>=%s AND IngestedAtUtc<=%s{clause}""",
                    (*args, first, last, first, cutoff) + (() if line is None else (line,)),
                )
                for row in cur:
                    yield _decode(LifecycleEvent, *row)

        if isinstance(self.store, FixtureStore):
            rows = self.store.display_blockers(self.scope_key, first, last)
            return from_fixture(rows) if rows is not None else None
        return from_sql()

    def _filter(self, column, team=None):
        if team is not None:
            return _exact(column, team) if self._allowed(team) else ("1=0", ())
        if self.teams is None:
            return "1=1", ()
        if not self.teams:
            return "1=0", ()
        return (
            f"CONVERT(varbinary(256),{column}) IN ({_bind(self.teams)})",
            tuple(bytearray(t.encode("utf-16le")) for t in self.teams),
        )

    @cached_property
    def _publication(self):
        return self.store.display_publication(self.scope_key)

    def source(self, run_id):
        if isinstance(self.store, FixtureStore):
            result = next(iter(self.store.display_rows(self.scope_key, run_id, "SourceRun")), None)
        else:
            where, args = _exact("r.ScopeKey", self.scope_key)
            with self.store.transaction() as cur:
                cur.execute(
                    f"""SELECT r.SourceRunId,r.Status,r.Mode,r.CutoffUtc,r.PolicyId,s.SnapshotId,r.CaptureEndUtc
                        FROM {self._table("SourceRun")} r
                        LEFT JOIN {self._table("Snapshot")} s ON s.SourceRunId=r.SourceRunId
                          AND s.PolicyId=r.PolicyId AND s.Namespace=r.Mode AND s.BaseSnapshotId IS NULL
                        WHERE {where} AND r.SourceRunId=%s""",
                    (*args, run_id),
                )
                row = cur.fetchone()
                if not row or row[0] != run_id:
                    return None
                if cur.fetchone() is not None:
                    raise SqlError("AMBIGUOUS_SNAPSHOT")
                keys = ("id", "status", "mode", "cutoff", "policy_id", "snapshot_id", "capture_end")
                result = dict(zip(keys, row, strict=True))
        if not result or result["id"] != run_id:
            return None
        result["cutoff"] = _instant(result["cutoff"])
        if result.get("capture_end"):
            result["capture_end"] = _instant(result["capture_end"])
        return result

    def finalized(self, as_of, earliest, latest):
        """Bound D-26 history by source cutoff, retaining finalized times and tie-breaks."""
        if isinstance(self.store, FixtureStore):
            pub = self._publication
            for move in pub.get("history", {}).get("EXECUTABLE", ()):
                at = _instant(move["finalized_at"])
                if at > as_of:
                    continue
                plan = move["plan_id"]
                header = self.source(pub["plans"][plan]["source_run_id"])
                if header is None:
                    raise SqlError("GOAL_HISTORY_MISMATCH")
                cutoff = header["cutoff"]
                if earliest <= cutoff < latest:
                    yield plan, at, move["version"], cutoff, header["policy_id"]
            return
        where, args = _exact("h.ScopeKey", self.scope_key)
        with self.store.transaction() as cur:
            cur.execute(
                f"""SELECT h.PlanId,h.FinalizedAtUtc,h.Version,r.CutoffUtc,r.PolicyId
                    FROM {self._table("PlanHeadHistory")} h
                    JOIN {self._table("PublishedPlan")} p ON h.PlanId=p.PlanId
                    JOIN {self._table("SourceRun")} r ON r.SourceRunId=p.SourceRunId
                    WHERE {where} AND h.Purpose='EXECUTABLE'
                    AND CONVERT(varbinary(256),p.ScopeKey)=CONVERT(varbinary(256),h.ScopeKey)
                    AND CONVERT(varbinary(256),r.ScopeKey)=CONVERT(varbinary(256),h.ScopeKey)
                    AND h.FinalizedAtUtc<=%s AND r.CutoffUtc>=%s AND r.CutoffUtc<%s""",
                (*args, _stamp(as_of), _stamp(earliest), _stamp(latest)),
            )
            for plan, at, version, cutoff, policy in cur:
                yield plan, _instant(at), version, _instant(cutoff), policy

    def _goals(self, *, goal_id=None, shift_id=None, team=None, as_of):
        """Decode one specific goal only. Summary lists use team-shift coordinates."""
        if isinstance(self.store, FixtureStore):
            plans = {
                move["plan_id"]
                for move in self._publication.get("history", {}).get("EXECUTABLE", ())
                if _instant(move["finalized_at"]) <= as_of
            }
            if goal_id:
                rows = self.store.display_rows(self.scope_key, goal_id, "FrozenGoal")
            else:
                rows = (
                    dict(row, plan_id=pid)
                    for pid in plans
                    for row in self.store.display_rows(self.scope_key, pid, "GoalChoice")
                )
            # A zero-unit baseline may first appear alongside an amendment.
            empty = (row for _, row in self.store.display_observations(self.scope_key, "empty_goals"))
            for group in (rows, empty):
                for raw in group:
                    pid, label, shift = raw["plan_id"], raw["team"], raw["shift_id"]
                    if pid not in plans or not self._allowed(label):
                        continue
                    if goal_id and raw["id"] == goal_id:
                        yield decode_canonical(canonical_bytes(raw), FrozenGoal)
                    elif not goal_id and shift_id == shift and (team is None or label == team):
                        yield digest_id("GOAL", (pid, label, shift)), label
            return
        where, args = _exact("g.ScopeKey", self.scope_key)
        allowed, team_args = self._filter("g.Team", team)
        test, value = ("g.GoalId", goal_id) if goal_id else ("g.ShiftId", shift_id)
        fields = "g.GoalId,g.Team,g.ShiftId" + (",g.PlanId,g.Payload" if goal_id else "")
        with self.store.transaction() as cur:
            cur.execute(
                f"""SELECT {fields}
                    FROM {self._table("FrozenGoal")} g
                    JOIN {self._table("PlanHeadHistory")} h ON g.PlanId=h.PlanId AND h.Purpose='EXECUTABLE'
                    WHERE {where} AND {allowed} AND {test}=%s AND h.FinalizedAtUtc<=%s
                    AND CONVERT(varbinary(256),h.ScopeKey)=CONVERT(varbinary(256),g.ScopeKey)""",
                (*args, *team_args, value, _stamp(as_of)),
            )
            if goal_id:
                for gid, label, shift, plan, payload in cur:
                    goal = decode_canonical(payload, FrozenGoal)
                    if (gid, label, shift, plan) != (goal.id, goal.team, goal.shift_id, goal.plan_id):
                        raise SqlError("GOAL_HISTORY_MISMATCH")
                    if goal_id == gid:
                        yield goal
            else:
                for gid, label, shift in cur:
                    if shift_id == shift:
                        yield gid, label

    def goal(self, goal_id, as_of):
        for_goal = tuple(self._goals(goal_id=goal_id, as_of=as_of))
        if len(for_goal) > 1:
            raise SqlError("GOAL_HISTORY_MISMATCH")
        return for_goal[0] if for_goal else None

    def _facts(self, area, as_of, *, goals=None, ids=None):
        """A narrow selection of evaluator facts. No free text crosses into the result view."""
        table, key, cls = _FACTS[area]
        selected = tuple(goals if goals is not None else ids)
        if not selected:
            return
        if isinstance(self.store, FixtureStore):
            allowed_goals = {}
            wanted = set(selected)
            for rid, row in self.store.display_observations(self.scope_key, area):
                goal = row["goal_id"]
                if (goal if goals is not None else rid) not in wanted:
                    continue
                if ids is not None:
                    if goal not in allowed_goals:
                        allowed_goals[goal] = bool(self.goal(goal, as_of))
                    if not allowed_goals[goal]:
                        continue
                if _instant(row["ingested_at"]) > as_of:
                    continue
                fact = decode_canonical(canonical_bytes(row), cls)
                if fact.goal_id != goal or fact.id != rid:
                    raise SqlError("GOAL_HISTORY_MISMATCH")
                yield fact
            return
        where, args = _exact("d.ScopeKey", self.scope_key)
        allowed, team_args = self._filter("g.Team")
        target = "d.GoalId" if goals is not None else "d." + key
        with self.store.transaction() as cur:
            cur.execute(
                f"""SELECT d.{key},d.Payload,d.ContentSha,CONVERT(varchar(27),d.IngestedAtUtc,126),d.GoalId
                    FROM {self._table(table)} d
                    JOIN {self._table("FrozenGoal")} g ON g.GoalId=d.GoalId
                    WHERE {where} AND {allowed}
                    AND CONVERT(varbinary(256),g.ScopeKey)=CONVERT(varbinary(256),d.ScopeKey)
                    AND {target} IN ({_bind(selected)}) AND d.IngestedAtUtc<=%s""",
                (*args, *team_args, *selected, _stamp(as_of)),
            )
            for rid, raw, digest, stamp, goal in cur:
                fact = _decode(cls, rid, raw, digest, stamp)
                if fact.goal_id != goal:
                    raise SqlError("GOAL_HISTORY_MISMATCH")
                yield fact

    def amendments(self, goal_id, as_of):
        return sorted(
            self._facts("amendments", as_of, goals=(goal_id,)), key=lambda a: (a.decision_at, a.id)
        )

    def claims(self, ids, as_of):
        return {c.id: c for c in self._facts("claims", as_of, ids=ids)}

    def decision_version(self, goal_id, as_of):
        if isinstance(self.store, FixtureStore):
            return sum(
                row["goal_id"] == goal_id and _instant(row["ingested_at"]) <= as_of
                for _, row in self.store.display_observations(self.scope_key, "decisions")
            )
        where, args = _exact("d.ScopeKey", self.scope_key)
        allowed, team_args = self._filter("g.Team")
        with self.store.transaction() as cur:
            cur.execute(
                f"""SELECT COUNT_BIG(*) FROM {self._table("ExcusalDecision")} d
                    JOIN {self._table("FrozenGoal")} g ON g.GoalId=d.GoalId
                    WHERE {where} AND {allowed} AND d.GoalId=%s AND d.IngestedAtUtc<=%s
                    AND CONVERT(varbinary(256),g.ScopeKey)=CONVERT(varbinary(256),d.ScopeKey)""",
                (*args, *team_args, goal_id, _stamp(as_of)),
            )
            return cur.fetchone()[0]

    def claim_summaries(self, shift_id, team, as_of, *, requester=None):
        if not shift_id or team and not self._allowed(team):
            return []
        groups = {
            gid: {
                "goal_id": gid,
                "team": label,
                "shift_id": shift_id,
                "claims": [],
                "decisions": [],
                "decision_version": 0,
            }
            for gid, label in self._goals(shift_id=shift_id, team=team, as_of=as_of)
        }
        for c in self._facts("claims", as_of, goals=groups):
            groups[c.goal_id]["claims"].append(
                {
                    "claim_id": c.id,
                    "own_claim": c.reported_by == requester if requester else None,
                    "cause": c.cause,
                    "status": c.status,
                    "unit_ids": list(c.units),
                    "reported_at": c.reported_at,
                    "attribution": c.attribution,
                    "supersedes": c.supersedes,
                    "evidence_count": len(c.evidence),
                }
            )
        for d in self._facts("decisions", as_of, goals=groups):
            group = groups[d.goal_id]
            group["decisions"].append(
                {
                    "decision_id": d.id,
                    "decision": d.decision,
                    "review_track": d.review_track,
                    "claim_ids": list(d.claim_ids),
                    "unit_ids": list(d.approved_units),
                    "decided_at": d.decided_at,
                    "supersedes": d.supersedes,
                }
            )
            group["decision_version"] += 1
        for group in groups.values():
            group["claims"].sort(key=lambda c: (c["reported_at"], c["claim_id"]))
            group["decisions"].sort(key=lambda d: (d["decided_at"], d["decision_id"]))
        return sorted(groups.values(), key=lambda g: (g["team"], g["goal_id"]))

    def assignments(self, binding, ids):
        """Only the assignment identities and team-shift coordinates are needed to enqueue."""
        with PlanReads(self.store, self.scope_key, binding, self.teams) as reader:
            rows = reader.rows("PlanAssignment", "AssignmentId Team ShiftId", AssignmentId=ids)
            return {r["AssignmentId"]: (r["Team"], r["ShiftId"]) for r in rows}

    def has_pool(self, binding, team, shift):
        with PlanReads(self.store, self.scope_key, binding, self.teams) as reader:
            return bool(reader.rows("SnapshotPool", "PoolId", Team=team, ShiftId=shift))

    def has_phase(self, binding, phase_id, team):
        with PlanReads(self.store, self.scope_key, binding, self.teams) as reader:
            return self._allowed(team) and any(
                row["DemandTeam"] == team and row["PhaseKind"] != "RELEASE"
                for row in reader.rows(
                    "SnapshotPhase", "DemandTeam PhaseKind", PhaseId=phase_id, DemandTeam=team
                )
            )

    def job_line(self, binding, job_id, phase_id=None, person=None):
        """A mechanic can report only against their own accepted duty."""
        with PlanReads(self.store, self.scope_key, binding, self.teams) as reader:
            jobs = reader.rows("SnapshotJob", "LineNumber", JobId=job_id)
            if not jobs:
                return None
            if phase_id is not None and not any(
                phase["PhaseKind"] != "RELEASE"
                for phase in reader.rows("SnapshotPhase", "PhaseKind", JobId=job_id, PhaseId=phase_id)
            ):
                return None
            if person is not None:
                own_ids = [PersonKey(person, ns).id for ns in ("BEMS", "fixture-demo")]
                assigned = [
                    a["AssignmentId"]
                    for a in reader.rows(
                        "PlanAssignment", "AssignmentId", JobId=job_id, PhaseId=phase_id
                    )
                ]
                if not assigned or not reader.rows(
                    "PlanCrewMember",
                    "AssignmentId",
                    AssignmentId=assigned,
                    PersonId=own_ids,
                    IsSynthetic=False,
                ):
                    return None
            return jobs[0]["LineNumber"]

    def predecessor_by_soi(self, binding, line, soi):
        """Return one exact number on this aircraft, never guess between revisions."""
        if isinstance(self.store, FixtureStore):
            matches = [
                r["JobId"]
                for r in self.store.display_rows(self.scope_key, binding.snapshot_id, "SnapshotJob")
                if r["LineNumber"] == line and r["Soi"] == soi
            ]
        else:
            with self.store.transaction() as cur:
                # SnapshotJob.Soi is varchar. Preserve case, leading zeros and
                # trailing spaces even under a permissive SQL Server collation.
                cur.execute(
                    f"SELECT TOP (2) JobId FROM {self._table('SnapshotJob')} "
                    "WHERE SnapshotId=%s AND LineNumber=%s AND Soi=%s "
                    "AND CONVERT(varbinary(80),CONVERT(nvarchar(40),Soi))=%s",
                    (binding.snapshot_id, line, soi, bytearray(soi.encode("utf-16le"))),
                )
                matches = [row[0] for row in cur.fetchall()]
        return matches[0] if len(matches) == 1 else None

    def predecessor_on_line(self, binding, predecessor, line):
        """A cross-team predecessor may hold the work. Reveal no other team's details."""
        if isinstance(self.store, FixtureStore):
            return any(
                r["JobId"] == predecessor and r["LineNumber"] == line
                for r in self.store.display_rows(self.scope_key, binding.snapshot_id, "SnapshotJob")
            )
        with self.store.transaction() as cur:
            cur.execute(
                f"SELECT 1 FROM {self._table('SnapshotJob')} WHERE SnapshotId=%s AND JobId=%s AND LineNumber=%s",
                (binding.snapshot_id, predecessor, line),
            )
            return cur.fetchone() is not None

    def has_job(self, binding, job_id):
        """The newer-cut fallback applies only to genuinely new work on that aircraft."""
        if isinstance(self.store, FixtureStore):
            return any(
                r["JobId"] == job_id
                for r in self.store.display_rows(self.scope_key, binding.snapshot_id, "SnapshotJob")
            )
        with self.store.transaction() as cur:
            cur.execute(
                f"SELECT 1 FROM {self._table('SnapshotJob')} WHERE SnapshotId=%s AND JobId=%s",
                (binding.snapshot_id, job_id),
            )
            return cur.fetchone() is not None
