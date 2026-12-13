"""Append the operational decision and its repair request under both current heads."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from focus.codec import Record, canonical_bytes, decode_canonical, strict_loads
from focus.contracts.planning import ValidationReceipt
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError
from focus.ids import digest_id, require_id
from focus.timebase import as_utc


@dataclass(frozen=True, slots=True)
class DispatchCheck(Record):
    id: str
    plan_id: str
    assignment_id: str
    shift_id: str
    team: str
    rank: int
    source_run_id: str
    allowed: bool
    reasons: tuple[str, ...]
    checked_at: datetime
    validation_id: str
    repair_request_id: str | None
    # A conflicting VAL identity cannot replace an earlier receipt. Retain the
    # complete fresh finding here instead so an auditor can reproduce the refusal.
    conflicting_receipt: ValidationReceipt | None = None

    @property
    def validation_persisted(self):
        return self.conflicting_receipt is None

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.plan_id, "PLN")
        require_id(self.assignment_id, "ASG")
        require_id(self.source_run_id, "RUN")
        require_id(self.validation_id, "VAL")
        if (
            self.id != digest_id("DCK", (self.plan_id, self.assignment_id, self.checked_at))
            or self.rank < 1
            or not self.team
            or not self.shift_id
            or self.allowed != (not self.reasons)
            or self.repair_request_id != (None if self.allowed else digest_id("RPR", self.id))
            or self.conflicting_receipt is not None
            and (self.allowed or self.conflicting_receipt.id != self.validation_id)
        ):
            raise ValueError("INVALID_DISPATCH_CHECK")


@dataclass(frozen=True, slots=True)
class RepairRequest(Record):
    id: str
    dispatch_check_id: str
    plan_id: str
    assignment_id: str
    reason_code: str
    raised_at: datetime


def repair_request(check: DispatchCheck) -> RepairRequest | None:
    if check.allowed:
        return None
    return RepairRequest(
        check.repair_request_id,
        check.id,
        check.plan_id,
        check.assignment_id,
        check.reasons[0],
        check.checked_at,
    )


def _reason_codes(reasons):
    """The full ordered set is in Payload. Keep whole codes in the short SQL column."""
    if not reasons:
        return None
    codes = ",".join(reasons)
    if len(codes) <= 400:
        return codes
    return codes[:395].rsplit(",", 1)[0] + ",MORE"


def _stamp(at):
    return as_utc(at).replace(tzinfo=None).isoformat(timespec="microseconds")


def _fixture_key(scope, check_id):
    return "dispatch:" + scope + ":" + check_id


class DispatchStore:
    def __init__(self, store, scope: str):
        self.store = store
        self.scope = scope

    def authorize(self, plan_id, assignments, teams):
        """Check every worker target in the projection before decoding the plan."""
        if isinstance(self.store, FixtureStore):
            state = self.store.get("publication:" + self.scope)
            model = state.get("models", {}).get(plan_id, {})
            rows = model.get("rows", {}).get("PlanAssignment", ())
            found = {r["AssignmentId"]: r["Team"] for r in rows if r["AssignmentId"] in assignments}
        else:
            target = self.store.resolve("focus.PlanAssignment")
            heads = self.store.resolve("focus.PlanHead")
            with self.store.transaction() as cur:
                binds = ",".join(["%s"] * len(assignments))
                cur.execute(
                    f"SELECT a.AssignmentId,a.Team,h.ScopeKey FROM {target} a "
                    f"JOIN {heads} h ON a.PlanId=h.PlanId WHERE h.ScopeKey=%s "
                    f"AND h.Purpose='EXECUTABLE' AND a.PlanId=%s AND a.AssignmentId IN ({binds})",
                    (self.scope, plan_id, *assignments),
                )
                found = {k: t for k, t, scope in cur.fetchall() if scope == self.scope}
        if set(found) != set(assignments) or teams is not None and not set(found.values()) <= teams:
            raise SqlError("ASSIGNMENT_NOT_FOUND")
        return found

    def record(self, check: DispatchCheck, plan_version: int, source_version: int):
        repair = repair_request(check)
        if isinstance(self.store, FixtureStore):
            # Hold both heads stable until the single check + repair revision commits.
            with (
                self.store.transaction("source-head:" + self.scope) as source,
                self.store.transaction("publication:" + self.scope) as state,
            ):
                current = source.get("head", {})
                if (current.get("run_id"), current.get("version")) != (
                    check.source_run_id,
                    source_version,
                ):
                    raise SqlError("SOURCE_HEAD_VERSION_CONFLICT")
                prior = state.get("heads", {}).get("EXECUTABLE", {})
                if (prior.get("plan_id"), prior.get("version")) != (check.plan_id, plan_version):
                    raise SqlError("PLAN_HEAD_MOVED")
                with self.store.transaction(_fixture_key(self.scope, check.id)) as doc:
                    expected = strict_loads(canonical_bytes({"check": check, "repair": repair}))
                    if doc and canonical_bytes(doc) != canonical_bytes(expected):
                        raise SqlError("DISPATCH_ID_REUSED_WITH_DIFFERENT_CONTENT")
                    doc.update(expected)
            return
        store = self.store
        checks = store.resolve("focus.DispatchCheck")
        requests = store.resolve("focus.RepairRequest")
        with store.transaction() as cur:
            cur.execute(
                f"SELECT ScopeKey,SourceRunId,Version FROM {store.resolve('focus.SourceHead')} "
                "WITH (HOLDLOCK) WHERE ScopeKey=%s",
                (self.scope,),
            )
            if cur.fetchone() != (self.scope, check.source_run_id, source_version):
                raise SqlError("SOURCE_HEAD_VERSION_CONFLICT")
            cur.execute(
                f"SELECT ScopeKey,PlanId,Version FROM {store.resolve('focus.PlanHead')} "
                "WITH (HOLDLOCK) WHERE ScopeKey=%s AND Purpose='EXECUTABLE'",
                (self.scope,),
            )
            if cur.fetchone() != (self.scope, check.plan_id, plan_version):
                raise SqlError("PLAN_HEAD_MOVED")
            lookup = (
                f"SELECT c.Payload,r.Payload FROM {checks} c WITH (UPDLOCK,HOLDLOCK) "
                f"LEFT JOIN {requests} r ON r.RepairRequestId=%s AND r.DispatchCheckId=c.DispatchCheckId "
                "WHERE c.DispatchCheckId=%s"
            )
            args = (digest_id("RPR", check.id), check.id)
            expected = (canonical_bytes(check), canonical_bytes(repair) if repair else None)
            cur.execute(lookup, args)
            prior = cur.fetchone()
            if prior:
                if prior != expected:
                    raise SqlError("DISPATCH_ID_REUSED_WITH_DIFFERENT_CONTENT")
                return
            cur.execute(
                f"INSERT INTO {checks} (DispatchCheckId,PlanId,AssignmentId,ShiftId,Team,[Rank],"
                "SourceRunId,Allowed,ReasonCodes,CheckedAtUtc,Payload) VALUES "
                "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    check.id,
                    check.plan_id,
                    check.assignment_id,
                    check.shift_id,
                    check.team,
                    check.rank,
                    check.source_run_id,
                    int(check.allowed),
                    _reason_codes(check.reasons),
                    _stamp(check.checked_at),
                    bytearray(expected[0]),
                ),
            )
            if repair:
                cur.execute(
                    f"INSERT INTO {requests} (RepairRequestId,DispatchCheckId,PlanId,AssignmentId,"
                    "ReasonCode,RaisedAtUtc,Payload) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (
                        repair.id,
                        check.id,
                        check.plan_id,
                        check.assignment_id,
                        repair.reason_code,
                        _stamp(check.checked_at),
                        bytearray(expected[1]),
                    ),
                )
            cur.execute(lookup, args)
            if cur.fetchone() != expected:
                raise SqlError("DISPATCH_READBACK_MISMATCH")

    def read(self, check_id: str) -> tuple[DispatchCheck, RepairRequest | None]:
        require_id(check_id, "DCK")
        if isinstance(self.store, FixtureStore):
            doc = self.store.get(_fixture_key(self.scope, check_id))
            if not doc:
                raise SqlError("DISPATCH_NOT_FOUND")
            raw = canonical_bytes(doc["check"])
            request = canonical_bytes(doc["repair"]) if doc["repair"] else None
        else:
            with self.store.transaction() as cur:
                cur.execute(
                    f"SELECT c.Payload,r.Payload,p.ScopeKey FROM {self.store.resolve('focus.DispatchCheck')} c "
                    f"JOIN {self.store.resolve('focus.PublishedPlan')} p ON p.PlanId=c.PlanId "
                    f"LEFT JOIN {self.store.resolve('focus.RepairRequest')} r "
                    "ON r.RepairRequestId=%s AND r.DispatchCheckId=c.DispatchCheckId "
                    "WHERE p.ScopeKey=%s AND c.DispatchCheckId=%s",
                    (digest_id("RPR", check_id), self.scope, check_id),
                )
                row = cur.fetchone()
                if not row or row[2] != self.scope:
                    raise SqlError("DISPATCH_NOT_FOUND")
                raw, request = row[:2]
        check = decode_canonical(raw, DispatchCheck)
        repair = decode_canonical(request, RepairRequest) if request is not None else None
        if check.id != check_id or repair != repair_request(check):
            raise SqlError("DISPATCH_READBACK_MISMATCH")
        return check, repair
