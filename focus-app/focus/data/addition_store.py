"""Immutable Team Lead assessments written by the authorized dispatch worker."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction

from focus.codec import Record, canonical_bytes, content_sha256, decode_canonical, strict_loads
from focus.data.dispatch_store import _stamp
from focus.data.duration_gauge import display_minutes
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError, bulk_insert
from focus.ids import PhaseKey, digest_id, require_id

_TABLE = "focus.AdditionProposal"


@dataclass(frozen=True, slots=True)
class AdditionAssessment(Record):
    plan_id: str
    goal_id: str | None
    source_run_id: str
    scope: str
    team: str
    shift_id: str
    work: PhaseKey
    standard_person_minutes: Fraction
    effort_basis: str
    assessed_at: datetime
    reasons: tuple[str, ...]
    feasibility_basis: str | None = None
    crew: tuple[str, ...] = ()
    start: datetime | None = None
    end: datetime | None = None
    evidence: tuple[str, ...] = ()

    @property
    def feasible(self):
        return not self.reasons

    @property
    def id(self):
        return digest_id(
            "ADP", (self.plan_id, self.team, self.shift_id, self.phase_id, self.assessed_at)
        )

    @property
    def phase_id(self):
        return self.work.id

    @property
    def job_id(self):
        return self.work.job.id

    @property
    def line(self):
        return self.work.job.line

    @property
    def soi(self):
        return self.work.job.native_id

    @property
    def feasibility_sha(self):
        return content_sha256(self)

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.plan_id, "PLN")
        require_id(self.source_run_id, "RUN")
        if self.goal_id is not None and self.goal_id != digest_id(
            "GOAL", (self.plan_id, self.team, self.shift_id)
        ):
            raise ValueError("GOAL_ID_MISMATCH")
        for person in self.crew:
            require_id(person, "PER")
        if self.feasible:
            if (
                self.feasibility_basis not in ("ASSIGNED_IN_ACCEPTED_PLAN", "QUALIFIED_POOL_HEADROOM")
                or not self.start
                or not self.end
                or not self.assessed_at <= self.start < self.end
                or not self.crew
                or len(set(self.crew)) != len(self.crew)
                or self.standard_person_minutes <= 0
            ):
                raise ValueError("INVALID_ADDITION_ASSESSMENT")
        elif self.crew or self.start or self.end or self.feasibility_basis:
            raise ValueError("INVALID_ADDITION_ASSESSMENT")


def _row(a):
    return {
        "ProposalId": a.id,
        "PlanId": a.plan_id,
        "GoalId": a.goal_id,
        "SourceRunId": a.source_run_id,
        "ScopeKey": a.scope,
        "Team": a.team,
        "ShiftId": a.shift_id,
        "JobId": a.job_id,
        "PhaseId": a.phase_id,
        "LineNumber": a.line,
        "Soi": a.soi,
        "StandardPersonMinutesDisplay": display_minutes(a.standard_person_minutes),
        "Feasible": a.feasible,
        "ReasonCodes": ",".join(a.reasons) or None,
        "AssessedAtUtc": a.assessed_at,
        "Payload": canonical_bytes(a),
    }


def _slot(scope, plan_id, team, shift_id, at):
    return "additions:" + content_sha256((scope, plan_id, team, shift_id, at))


class AdditionStore:
    def __init__(self, store, scope):
        self.store = store
        self.scope = scope

    def read(self, plan_id, team, shift_id, at):
        if isinstance(self.store, FixtureStore):
            state = self.store.get(_slot(self.scope, plan_id, team, shift_id, at))
            rows = {k: canonical_bytes(v) for k, v in state.items()}
        else:
            with self.store.transaction() as cur:
                rows = self._select(cur, plan_id, team, shift_id, at)
        out = []
        for ident, payload in sorted(rows.items()):
            row = decode_canonical(payload, AdditionAssessment)
            if (row.id, row.scope, row.plan_id, row.team, row.shift_id, row.assessed_at) != (
                ident,
                self.scope,
                plan_id,
                team,
                shift_id,
                at,
            ):
                raise SqlError("ADDITION_READBACK_MISMATCH")
            out.append(row)
        return tuple(out)

    def _select(self, cur, plan_id, team, shift_id, at, *, lock=False):
        target = self.store.resolve(_TABLE)
        hint = " WITH (UPDLOCK,HOLDLOCK)" if lock else ""
        cur.execute(
            f"SELECT ProposalId,Payload FROM {target}{hint} WHERE ScopeKey=%s AND PlanId=%s "
            "AND Team=%s AND ShiftId=%s AND AssessedAtUtc=%s",
            (self.scope, plan_id, team, shift_id, _stamp(at)),
        )
        return dict(cur.fetchall())

    def record(self, rows, head, source):
        """Commit one team/shift assessment set with both source and dispatch heads stable."""
        if not rows:
            return
        first = rows[0]
        key = (first.plan_id, first.team, first.shift_id, first.assessed_at)
        expected = {}
        for a in rows:
            if (
                a.scope != self.scope
                or a.source_run_id != source.run_id
                or a.id in expected
                or (a.plan_id, a.team, a.shift_id, a.assessed_at) != key
                or a.standard_person_minutes <= 0
            ):
                raise SqlError("INVALID_ADDITION_ASSESSMENT")
            expected[a.id] = canonical_bytes(a)
        store = self.store
        if isinstance(store, FixtureStore):
            with (
                store.transaction("source-head:" + self.scope) as src,
                store.transaction("publication:" + self.scope) as state,
            ):
                current = src.get("head", {})
                prior = state.get("heads", {}).get("EXECUTABLE", {})
                if (current.get("run_id"), current.get("version")) != (source.run_id, source.version):
                    raise SqlError("SOURCE_HEAD_VERSION_CONFLICT")
                if (prior.get("plan_id"), prior.get("version")) != (head.plan_id, head.version):
                    raise SqlError("PLAN_HEAD_MOVED")
                with store.transaction(_slot(self.scope, *key)) as saved:
                    data = {k: strict_loads(v) for k, v in expected.items()}
                    if saved and canonical_bytes(saved) != canonical_bytes(data):
                        raise SqlError("ADDITION_ID_REUSED_WITH_DIFFERENT_CONTENT")
                    saved.update(data)
            return
        with store.transaction() as cur:
            cur.execute(
                f"SELECT ScopeKey,SourceRunId,Version FROM {store.resolve('focus.SourceHead')} "
                "WITH (HOLDLOCK) WHERE ScopeKey=%s",
                (self.scope,),
            )
            if cur.fetchone() != (self.scope, source.run_id, source.version):
                raise SqlError("SOURCE_HEAD_VERSION_CONFLICT")
            cur.execute(
                f"SELECT ScopeKey,PlanId,Version FROM {store.resolve('focus.PlanHead')} "
                "WITH (HOLDLOCK) WHERE ScopeKey=%s AND Purpose='EXECUTABLE'",
                (self.scope,),
            )
            if cur.fetchone() != (self.scope, head.plan_id, head.version):
                raise SqlError("PLAN_HEAD_MOVED")
            existing = self._select(cur, *key, lock=True)
            if existing:
                if existing != expected:
                    raise SqlError("ADDITION_ID_REUSED_WITH_DIFFERENT_CONTENT")
                return
            bulk_insert(cur, store.catalog, _TABLE, (_row(a) for a in rows))
            if self._select(cur, *key) != expected:
                raise SqlError("ADDITION_READBACK_MISMATCH")
