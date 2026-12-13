"""Scoped finalized-plan metadata and exact frozen goals for D-26 replay.

Never decompress a plan, snapshot or candidate. The display may have been purged
since finalization. Its manifest, the accepted receipt and frozen goals survive.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime

from focus.codec import canonical_bytes, content_sha256, decode_canonical, strict_loads
from focus.contracts.planning import FrozenGoal, PublishedPlan
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError


@dataclass(frozen=True, slots=True)
class Finalized:
    plan_id: str
    finalized: datetime
    version: int
    source: str
    snapshot: str
    cutoff: datetime
    receipt: dict
    manifest: str
    planning_policy_id: str


def _check(valid):
    if not valid:
        raise SqlError("GOAL_HISTORY_MISMATCH")


def _fixture(store, scope, as_of):
    state = store.get("publication:" + scope)
    goals = defaultdict(list)
    known = {}
    for entry in state.get("history", {}).get("EXECUTABLE", ()):
        at = datetime.fromisoformat(entry["finalized_at"])
        if at > as_of:
            continue
        pid = entry["plan_id"]
        receipt = state["acceptance_receipts"][pid]
        plan = state["plans"][pid]
        _check(
            plan == receipt["plan"]
            and plan["accepted_at"] == entry["accepted_at"]
            and receipt["goals_sha"] == state["goals_sha"][pid]
        )
        artifact = store.get("artifact:" + plan["candidate_id"])
        stage = state["stages"][plan["stage_id"]]
        _check(
            artifact["scope"] == scope
            and stage["candidate"] == plan["candidate_id"]
            and stage["sha"] == plan["content_sha"]
            and stage["purpose"] == "EXECUTABLE"
        )
        source = stage["source"]
        captured = store.get("source:" + source)
        run = captured["run"]
        _check(
            run["scope"] == scope
            and run["id"] == source
            and artifact["fields"]["PolicyId"] == captured["policy_id"]
        )
        known[pid] = Finalized(
            pid,
            at,
            entry["version"],
            source,
            artifact["fields"]["SnapshotId"],
            datetime.fromisoformat(run["cutoff"]),
            receipt,
            state["models"][pid]["manifest"]["sha"],
            captured["policy_id"],
        )
    for gid, body in state.get("goals", {}).items():
        if body["plan_id"] in known and body["units"]:
            goal = decode_canonical(canonical_bytes(body), FrozenGoal)
            _check(goal.id == gid)
            goals[goal.plan_id].append(goal)
    return known, goals


def _sql(store, scope, as_of):
    args = (
        scope,
        bytearray(scope.encode("utf-16le")),
        as_of.replace(tzinfo=None).isoformat(timespec="microseconds"),
    )
    history = store.resolve("focus.PlanHeadHistory")
    where = """h.ScopeKey=%s AND CONVERT(varbinary(max),h.ScopeKey)=%s
          AND h.Purpose='EXECUTABLE' AND h.FinalizedAtUtc<=%s"""
    known = {}
    goals = defaultdict(list)
    with store.transaction() as cur:
        cur.execute(
            f"""
          SELECT h.PlanId,h.FinalizedAtUtc,h.Version,p.SourceRunId,p.SnapshotId,r.CutoffUtc,
                 p.AcceptanceReceipt,m.ManifestSha,p.ScopeKey,r.ScopeKey,p.CandidateId,p.AcceptedAtUtc,h.AcceptedAtUtc,
                 p.PolicyId,r.PolicyId,p.ContentSha,p.ProjectionManifestSha
            FROM {history} h
            JOIN {store.resolve("focus.PublishedPlan")} p ON p.PlanId=h.PlanId AND p.ScopeKey=h.ScopeKey AND p.Purpose=h.Purpose
            JOIN {store.resolve("focus.SourceRun")} r ON r.SourceRunId=p.SourceRunId AND r.ScopeKey=h.ScopeKey
            LEFT JOIN {store.resolve("focus.PlanProjectionManifest")} m ON m.PlanId=p.PlanId
           WHERE {where}""",
            args,
        )
        for (
            pid,
            at,
            version,
            source,
            snapshot,
            cutoff,
            raw,
            manifest,
            owner,
            run_scope,
            candidate,
            accepted,
            head_at,
            policy_id,
            run_policy_id,
            plan_sha,
            projection_sha,
        ) in cur.fetchall():
            receipt = strict_loads(raw)
            _check(
                scope == owner == run_scope
                and receipt["plan"]["candidate_id"] == candidate
                and datetime.fromisoformat(receipt["plan"]["accepted_at"])
                == accepted.replace(tzinfo=UTC)
                and accepted == head_at
                and canonical_bytes(receipt) == raw
                and policy_id == run_policy_id
                and receipt["plan"]["content_sha"] == plan_sha
                and projection_sha == manifest
            )
            known[pid] = Finalized(
                pid,
                at.replace(tzinfo=UTC),
                version,
                source,
                snapshot,
                cutoff.replace(tzinfo=UTC),
                receipt,
                manifest,
                policy_id,
            )
        cur.execute(
            f"""
          SELECT h.PlanId,g.GoalId,g.ScopeKey,g.Team,g.ShiftId,g.MembershipSha,g.UnitCount,g.Payload
            FROM {history} h
            JOIN {store.resolve("focus.FrozenGoal")} g ON g.PlanId=h.PlanId AND g.ScopeKey=h.ScopeKey
           WHERE {where} AND g.UnitCount>0""",
            args,
        )
        while (row := cur.fetchone()) is not None:
            pid, gid, owner, team, shift, membership, n, raw = row
            # A concurrent finalization may have committed since the header query.
            if pid not in known:
                continue
            goal = decode_canonical(raw, FrozenGoal)
            _check(
                (pid, gid, owner, team, shift, membership, n)
                == (
                    goal.plan_id,
                    goal.id,
                    scope,
                    goal.team,
                    goal.shift_id,
                    goal.membership_sha,
                    len(goal.units),
                )
            )
            goals[pid].append(goal)
    return known, goals


def finalized_goals(store, scope, as_of):
    """Validate the signer's ordered membership and acceptance digest.

    A zero-unit goal may be created for an amendment afterwards. Recreate those
    only when the as-known history includes the approved amendment.
    """
    try:
        known, goals = (_fixture if isinstance(store, FixtureStore) else _sql)(store, scope, as_of)
        for pid, record in known.items():
            plan = decode_canonical(canonical_bytes(record.receipt["plan"]), PublishedPlan)
            rows = tuple(sorted(goals[pid], key=lambda g: (g.shift_id, g.team)))
            _check(
                (plan.id, plan.scope, plan.purpose, plan.projection_manifest_sha)
                == (pid, scope, "EXECUTABLE", record.manifest)
                and plan.accepted_at <= record.finalized
                and content_sha256(rows) == record.receipt["goals_sha"]
            )
            for goal in rows:
                _check(content_sha256(tuple(u.id for u in goal.units)) == goal.membership_sha)
            yield record, rows
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise SqlError("GOAL_HISTORY_MISMATCH") from exc
