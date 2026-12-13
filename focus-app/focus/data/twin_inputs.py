"""Narrow, scope-bound inputs to the evaluator's digital twin. No planning payloads."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass

from focus.codec import content_sha256
from focus.data import performance_store
from focus.data.fixture_store import FixtureStore
from focus.data.observation_store import Observations
from focus.data.plan_reads import PlanReads
from focus.data.publication_projections import check_rows
from focus.data.read_models import FixtureReadModels, SqlReadModels
from focus.data.sql import SqlError


@dataclass(frozen=True, slots=True)
class TwinIdentity:
    source_run_id: str
    plan_id: str
    forecast_plan_id: str | None
    policy_id: str
    evaluation_set_sha: str

    @property
    def key(self):
        return content_sha256(
            (
                self.source_run_id,
                self.plan_id,
                self.forecast_plan_id,
                self.policy_id,
                self.evaluation_set_sha,
            )
        )


def evaluation_set(store, scope):
    """Only current team shifts enter the key. Period rollups do not earn a second time."""
    if isinstance(store, FixtureStore):
        return sorted(
            (e["series_key"], e["revision"], e["evidence_sha"])
            for _, r in store.display_history(scope, "evaluations")
            if r["current"]
            for e in (r["value"],)
            if e["kind"] == "GOAL" and e["scope_key"] == scope
        )
    with store.transaction() as cur:
        table = store.resolve("focus.vCurrentEvaluation")
        cur.execute(
            f"SELECT SeriesKey,Revision,EvidenceSha FROM {table} WHERE ScopeKey=%s "
            "AND CONVERT(varbinary(256),ScopeKey)=%s AND Kind='GOAL'",
            (scope, bytearray(scope.encode("utf-16le"))),
        )
        return sorted(tuple(r) for r in cur)


def current_identity(store, scope, binding):
    """A preceding forecast must never be spliced into a newly promoted source."""
    if not binding:
        return None
    if isinstance(store, FixtureStore):
        pub = store.display_publication(scope)
        heads = pub.get("heads", {})
        source = store.get("source-head:" + scope).get("head", {}).get("run_id")
        ids = {
            kind: row["plan_id"]
            for kind, row in heads.items()
            if pub["plans"][row["plan_id"]]["source_run_id"] == source
        }
    else:
        with store.transaction() as cur:
            head = store.resolve("focus.SourceHead")
            plans = store.resolve("focus.PlanHead")
            published = store.resolve("focus.PublishedPlan")
            cur.execute(
                f"""SELECT s.SourceRunId,h.Purpose,p.PlanId FROM {head} s
                JOIN {plans} h ON CONVERT(varbinary(256),h.ScopeKey)=CONVERT(varbinary(256),s.ScopeKey)
                JOIN {published} p ON p.PlanId=h.PlanId AND p.SourceRunId=s.SourceRunId
                  AND p.Purpose=h.Purpose AND CONVERT(varbinary(256),p.ScopeKey)=CONVERT(varbinary(256),s.ScopeKey)
                WHERE s.ScopeKey=%s AND CONVERT(varbinary(256),s.ScopeKey)=%s""",
                (scope, bytearray(scope.encode("utf-16le"))),
            )
            rows = cur.fetchall()
            source = rows[0][0] if rows else None
            ids = {row[1]: row[2] for row in rows}
    if not source or source != binding.source_run_id or ids.get("EXECUTABLE") != binding.plan_id:
        return None
    return TwinIdentity(
        source,
        binding.plan_id,
        ids.get("FORECAST"),
        binding.policy_id,
        content_sha256(evaluation_set(store, scope)),
    )


def inputs(services, scope):
    plans = services.repositories.plans
    reader = (FixtureReadModels if isinstance(plans.store, FixtureStore) else SqlReadModels)(services)
    current = reader.current_head("EXECUTABLE")
    executable = reader.plan_binding(current[0]) if current else None
    identity = current_identity(plans.store, scope, executable)
    if identity is None:
        raise SqlError("TWIN_NO_CURRENT_PLAN")
    forecast = reader.plan_binding(identity.forecast_plan_id) if identity.forecast_plan_id else None
    return identity, executable, forecast


def projected(services, scope, plan):
    if not plan or not plan.verified or plan.policy_id != services.policies.planning.policy_id:
        return False
    expected, actual, ok = check_rows(services.repositories.plans, scope, plan.plan_id)
    return ok and expected == actual == plan.manifest_sha


def census(store, scope, plan):
    with PlanReads(store, scope, plan, None) as rows:
        jobs = {
            r["JobId"]: r
            for r in rows._iter(
                "SnapshotJob",
                "JobId Team LineNumber ControlStation ActualCompleteUtc Disposition FinishPhaseId",
            )
        }
        phases = {
            r["PhaseId"]: r
            for r in rows._iter(
                "SnapshotPhase",
                "PhaseId JobId LineNumber ElapsedMinutes StandardPersonMinutes PhaseKind",
            )
        }
        gates = rows.rows("SnapshotControlStationFact", "LineNumber StationText FactStatus GateDate")
        pools = rows.rows("SnapshotPool", "Team ShiftId UnknownAvailabilityCount IsSynthetic")
        return jobs, phases, gates, pools


@contextmanager
def plan_rows(store, scope, plan):
    """Stream each projection in sequence over a single read-only connection."""
    with PlanReads(store, scope, plan, None) as rows:
        placements = rows._iter(
            "PlanAssignment",
            "AssignmentId JobId PhaseId LineNumber Team ShiftId "
            "ElapsedMinutes StandardPersonMinutesDisplay",
        )
        crew = rows._iter("PlanCrewMember", "AssignmentId PersonId IsSynthetic")
        duty = rows._iter(
            "PlanDuty",
            "AssignmentId PersonId ShiftId ToLine FromLine Kind RegularMinutes OvertimeMinutes",
        )
        dispositions = rows._iter("PlanJobDisposition", "JobId Disposition")
        yield placements, crew, duty, dispositions


def evaluations(store, scope, limit):
    for row in performance_store.iter_rows(store, scope, None, None):
        ev = row.evaluation
        yield ev, performance_store.evidence(store, scope, ev, limit)


def sealed_events(store, scope, at):
    repo = Observations(store)
    run = repo.latest_at(scope, at)
    if not run:
        return ()
    return repo.history(scope, run.as_of, areas=("events",)).events
