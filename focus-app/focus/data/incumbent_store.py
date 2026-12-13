"""Atomic incumbent reads. Only the accepted publication head chooses an artifact."""

from base64 import b64decode
from dataclasses import dataclass

from focus.data.fixture_store import FixtureStore
from focus.data.payloads import decode_gzip
from focus.data.sql_store import SqlStore
from focus.ids import digest_id, require_id

_PURPOSES = ("EXECUTABLE", "FORECAST")


def head_references(store: FixtureStore | SqlStore, scope: str) -> dict[str, str | None]:
    """The source worker reads only three PlanHead columns, never the artifact view."""
    refs: dict[str, str | None] = dict.fromkeys(_PURPOSES)
    if isinstance(store, SqlStore):
        with store.transaction() as cur:
            cur.execute(
                f"SELECT ScopeKey,Purpose,PlanId FROM {store.resolve('focus.PlanHead')} "
                "WHERE ScopeKey=%s",
                (scope,),
            )
            for key, purpose, plan_id in cur.fetchall():
                if key == scope and purpose in refs:
                    refs[purpose] = require_id(plan_id, "PLN")
    else:
        heads = store.get("publication:" + scope).get("heads", {})
        for purpose in refs:
            if purpose in heads:
                refs[purpose] = require_id(heads[purpose]["plan_id"], "PLN")
    return refs


@dataclass(frozen=True, slots=True)
class AcceptedArtifact:
    plan_id: str
    scope: str
    purpose: str
    policy_sha: str | None = None
    policy_id: str | None = None
    raw: bytes | None = None


def accepted_artifact(
    store: FixtureStore | SqlStore, scope: str, purpose: str, *, max_bytes: int
) -> AcceptedArtifact | None:
    """Read the head and its exact accepted bytes from one consistent publication view."""
    if isinstance(store, SqlStore):
        with store.transaction() as cur:
            cur.execute(
                f"SELECT PlanId,ScopeKey,Purpose,PolicySha,PolicyId,StageId,ContentSha,KeyId,"
                f"PayloadGzip FROM {store.resolve('focus.vIncumbentAtHead')} "
                "WHERE ScopeKey=%s AND Purpose=%s",
                (scope, purpose),
            )
            row = cur.fetchone()
        if row is None:
            return None
        plan_id, scope, purpose, policy_sha, policy_id, stage_id, sha, key, compressed = row
    else:
        state = store.get("publication:" + scope)
        head = state.get("heads", {}).get(purpose)
        if head is None:
            return None
        plan_id = head["plan_id"]
        try:
            plan = state["plans"][plan_id]
            scope, purpose = plan["scope"], plan["purpose"]
            stage_id, sha, key = plan["stage_id"], plan["content_sha"], plan["key_id"]
            stage = state["stages"][stage_id]
            if (plan["id"], plan["candidate_id"], purpose, sha) != (
                plan_id,
                stage["candidate"],
                stage["purpose"],
                stage["sha"],
            ):
                raise ValueError("ACCEPTED_STAGE_MISMATCH")
            policy_sha, policy_id = stage["policy"], None
            compressed = b64decode(stage["gzip"], validate=True)
        except (KeyError, TypeError, ValueError):
            return AcceptedArtifact(plan_id, scope, purpose)
    try:
        require_id(stage_id, "STG")
        if plan_id != digest_id("PLN", (stage_id, sha, key)):
            raise ValueError("ACCEPTED_PLAN_MISMATCH")
        raw = decode_gzip(compressed, sha, max_bytes=max_bytes)
    except (TypeError, ValueError):
        return AcceptedArtifact(plan_id, scope, purpose)
    return AcceptedArtifact(plan_id, scope, purpose, policy_sha, policy_id, raw)
