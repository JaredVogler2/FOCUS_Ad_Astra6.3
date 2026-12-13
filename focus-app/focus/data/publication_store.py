"""Publication recovery lookups. Never read a snapshot payload or unscoped plan."""

from base64 import b64decode
from dataclasses import dataclass
from datetime import UTC, datetime

from focus.codec import canonical_bytes, decode_canonical, strict_loads
from focus.contracts.planning import PublishedPlan
from focus.data.fixture_store import FixtureStore
from focus.data.payloads import decode_gzip
from focus.data.sql import SqlError
from focus.ids import digest_id, require_id


@dataclass(frozen=True, slots=True)
class Stage:
    id: str
    key: str
    candidate: str
    purpose: str
    policy_sha: str
    source: str
    namespace: str
    sha: str
    created_at: datetime


def _proof(ok, code):
    if not ok:
        raise SqlError(code)


def find_stage(plans, scope, *, key=None, stage_id=None) -> Stage | None:
    """Read metadata before fetching any compressed bytes, including on recovery."""
    if key is not None:
        stage_id = digest_id("STG", (scope, key))
    require_id(stage_id, "STG")
    store = plans.store
    if isinstance(store, FixtureStore):
        row = store.get("publication:" + scope).get("stages", {}).get(stage_id)
        if row is None:
            return None
        entry = Stage(
            stage_id,
            row["key"],
            row["candidate"],
            row["purpose"],
            row["policy"],
            row["source"],
            row["namespace"],
            row["sha"],
            datetime.fromisoformat(row["created_at"]),
        )
    else:
        with store.transaction() as cur:
            cur.execute(
                f"""SELECT p.StageId,p.IdempotencyKey,p.CandidateId,p.Purpose,p.PolicySha,p.SourceRunId,
                r.Mode,p.ContentSha,p.CreatedAtUtc,p.ScopeKey,r.ScopeKey
                FROM {store.resolve("focus.PlanStage")} p
                JOIN {store.resolve("focus.SourceRun")} r ON r.SourceRunId=p.SourceRunId
                WHERE p.StageId=%s AND p.ScopeKey=%s AND r.ScopeKey=%s AND r.Status='COMPLETE'""",
                (stage_id, scope, scope),
            )
            row = cur.fetchone()
        if row is None or row[-2:] != (scope, scope):
            return None
        entry = Stage(*row[:8], row[8].replace(tzinfo=UTC))
    _proof(
        entry.id == stage_id == digest_id("STG", (scope, entry.key)) and key in (None, entry.key),
        "STAGE_IDEMPOTENCY_CONFLICT",
    )
    return entry


def signer_bytes(plans, scope, stage):
    """Signer has SELECT on PlanStage but cannot invoke the stager procedure."""
    store = plans.store
    if isinstance(store, FixtureStore):
        row = store.get("publication:" + scope).get("stages", {}).get(stage.id)
        _proof(row and row["sha"] == stage.sha, "STAGE_NOT_FOUND")
        compressed = b64decode(row["gzip"], validate=True)
    else:
        with store.transaction() as cur:
            cur.execute(
                f"SELECT ScopeKey,ContentSha,PayloadGzip FROM {store.resolve('focus.PlanStage')} "
                "WHERE StageId=%s AND ScopeKey=%s AND CandidateId=%s AND ContentSha=%s",
                (stage.id, scope, stage.candidate, stage.sha),
            )
            row = cur.fetchone()
        _proof(row and row[:2] == (scope, stage.sha), "STAGE_NOT_FOUND")
        compressed = row[2]
    return decode_gzip(compressed, stage.sha, max_bytes=plans.limit)


def accepted_plan(plans, scope, plan_id) -> PublishedPlan:
    """Return a scoped acceptance receipt even if the head has not yet moved."""
    require_id(plan_id, "PLN")
    store = plans.store
    missing = "PLAN_NOT_ACCEPTED"
    if isinstance(store, FixtureStore):
        state = store.get("publication:" + scope)
        record = state.get("plans", {}).get(plan_id)
        _proof(record, missing)
        receipt = state.get("acceptance_receipts", {}).get(plan_id, {})
        _proof(
            receipt.get("plan") == record
            and receipt.get("goals_sha") == state.get("goals_sha", {}).get(plan_id)
            and receipt.get("target_shift") == state.get("target_shifts", {}).get(plan_id),
            "ACCEPTANCE_RECEIPT_MISMATCH",
        )
    else:
        with store.transaction() as cur:
            cur.execute(
                f"""SELECT ScopeKey,StageId,CandidateId,ReadbackValidationId,Purpose,ContentSha,
                KeyId,Signature,ProjectionManifestSha,AcceptedBy,AcceptedAtUtc,AcceptanceReceipt
                FROM {store.resolve("focus.PublishedPlan")} WHERE PlanId=%s AND ScopeKey=%s""",
                (plan_id, scope),
            )
            row = cur.fetchone()
        _proof(row and row[0] == scope, missing)
        record = strict_loads(row[-1])["plan"]
    plan = decode_canonical(canonical_bytes(record), PublishedPlan)
    _proof(
        (plan.id, plan.scope) == (plan_id, scope)
        and plan.id == digest_id("PLN", (plan.stage_id, plan.content_sha, plan.key_id)),
        missing,
    )
    if not isinstance(store, FixtureStore):
        _proof(
            row[1:-1]
            == (
                plan.stage_id,
                plan.candidate_id,
                plan.readback_validation_id,
                plan.purpose,
                plan.content_sha,
                plan.key_id,
                b64decode(plan.signature, validate=True),
                plan.projection_manifest_sha,
                plan.accepted_by,
                plan.accepted_at.replace(tzinfo=None),
            ),
            "ACCEPTANCE_RECEIPT_MISMATCH",
        )
    return plan


def accepted_for_stage(plans, scope, stage_id):
    require_id(stage_id, "STG")
    store = plans.store
    if isinstance(store, FixtureStore):
        records = store.get("publication:" + scope).get("plans", {})
        ids = [pid for pid, item in records.items() if item["stage_id"] == stage_id]
    else:
        with store.transaction() as cur:
            cur.execute(
                f"SELECT PlanId,ScopeKey FROM {store.resolve('focus.PublishedPlan')} "
                "WHERE StageId=%s AND ScopeKey=%s",
                (stage_id, scope),
            )
            ids = [pid for pid, saved in cur.fetchall() if saved == scope]
    _proof(len(ids) <= 1, "STAGE_ALREADY_ACCEPTED")
    return accepted_plan(plans, scope, ids[0]) if ids else None


def candidate_worker(plans, scope, candidate_id):
    require_id(candidate_id, "CND")
    store = plans.store
    if isinstance(store, FixtureStore):
        row = store.get("artifact:" + candidate_id)
        _proof(row.get("scope") == scope, "CANDIDATE_NOT_FOUND")
        return row["fields"]["WorkerRunId"]
    with store.transaction() as cur:
        cur.execute(
            f"""SELECT r.ScopeKey,c.WorkerRunId FROM {store.resolve("focus.CandidatePlan")} c
            JOIN {store.resolve("focus.Snapshot")} s ON s.SnapshotId=c.SnapshotId
            JOIN {store.resolve("focus.SourceRun")} r ON r.SourceRunId=s.SourceRunId
            WHERE c.CandidateId=%s AND r.ScopeKey=%s""",
            (candidate_id, scope),
        )
        row = cur.fetchone()
    _proof(row and row[0] == scope, "CANDIDATE_NOT_FOUND")
    return row[1]


def finalization(plans, scope, purpose, plan_id):
    """A historical finalize can be acknowledged but never promoted again."""
    require_id(plan_id, "PLN")
    store = plans.store
    if isinstance(store, FixtureStore):
        rows = store.get("publication:" + scope).get("history", {}).get(purpose, ())
        return next(
            (
                (r["version"], datetime.fromisoformat(r["finalized_at"]))
                for r in rows
                if r["plan_id"] == plan_id
            ),
            None,
        )
    with store.transaction() as cur:
        cur.execute(
            f"SELECT ScopeKey,Purpose,Version,FinalizedAtUtc FROM {store.resolve('focus.PlanHeadHistory')} "
            "WHERE ScopeKey=%s AND Purpose=%s AND PlanId=%s",
            (scope, purpose, plan_id),
        )
        row = cur.fetchone()
    if row and row[:2] == (scope, purpose):
        return row[2], row[3].replace(tzinfo=UTC)
    return None
