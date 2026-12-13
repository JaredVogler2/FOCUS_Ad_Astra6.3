"""Immutable planning artifacts and ordered publication on the fixture and SQL stores.

The validator and signer supply evidence. Storage never manufactures either.
Acceptance freezes goals. Only finalization makes a projected plan current.
"""

from base64 import b64decode, b64encode
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any, Protocol

from focus.codec import canonical_bytes, content_sha256, decode_canonical, strict_loads
from focus.contracts.planning import FrozenGoal, PublishedPlan, ValidationReceipt
from focus.data import fixture_gzip
from focus.data.fixture_store import FixtureStore
from focus.data.payloads import Payload, decode_gzip, encode_payload
from focus.data.sql import SqlCatalog, SqlError, _converter, bulk_insert
from focus.data.sql_store import SqlStore, require_exact_scope
from focus.ids import digest_id, require_id
from focus.money import display_decimal
from focus.policy import policy_hashes
from focus.runtime import PlanHead
from focus.timebase import as_utc

type Row = Mapping[str, Any]
type Projection = Mapping[str, Sequence[Row]]


class SnapshotRepository(Protocol):
    def put_snapshot(self, scope: str, payload: Payload, fields: Row) -> str: ...
    def read_snapshot(self, scope: str, snapshot_id: str) -> bytes: ...


class PlanRepository(Protocol):
    def candidate_binding(self, scope: str, candidate_id: str) -> tuple[str, str, str]: ...

    def put_candidate(self, scope: str, payload: Payload, fields: Row) -> str: ...
    def read_candidate(self, scope: str, candidate_id: str) -> bytes: ...


class ValidationRepository(Protocol):
    def record_validation(self, scope: str, receipt: ValidationReceipt, now: datetime) -> None: ...
    def validation(self, scope: str, validation_id: str) -> ValidationReceipt: ...


class PublicationRepository(Protocol):
    def stage(
        self,
        scope: str,
        candidate_id: str,
        purpose: str,
        policy_sha: str,
        key: str,
        raw: bytes,
        now: datetime,
    ) -> str: ...
    def read_stage(self, scope: str, stage_id: str) -> bytes: ...
    def accept(
        self,
        plan: PublishedPlan,
        goals: tuple[FrozenGoal, ...] = (),
        *,
        target_shift: tuple[date, int] | None = None,
    ) -> None: ...
    def goal(self, scope: str, goal_id: str) -> FrozenGoal: ...
    def finalize(self, scope: str, plan_id: str, expected_version: int, now: datetime) -> int: ...
    def head(self, scope: str, purpose: str) -> PlanHead | None: ...


class ReadModelRepository(Protocol):
    def write_read_model(
        self, scope: str, plan_id: str, model: Projection, key_id: str, signature: bytes, now: datetime
    ) -> None: ...
    def read_model(self, scope: str, plan_id: str) -> Projection: ...


_SNAPSHOT = {
    "SourceRunId",
    "PolicyId",
    "Namespace",
    "CensusAircraft",
    "CensusJobs",
    "AdmittedJobs",
    "BlockedJobs",
    "QuarantinedJobs",
    "ExcludedJobs",
}
_CANDIDATE = {
    "SnapshotId",
    "PolicyId",
    "Purpose",
    "Mode",
    "AlgorithmVersion",
    "StopReason",
    "SolverStatus",
    "GlobalOptimalityProven",
    "Seed",
    "BudgetSeconds",
    "ElapsedMs",
    "AircraftTotal",
    "CostKnownAircraft",
    "CostUnknownAircraft",
    "NvaMinutes",
    "OvertimeMinutes",
    "CrewChanges",
    "UnplacedForCapacity",
    "DefendedCommitments",
    "ExactCommitments",
    "CostSteering",
}
_OPTIONAL = {
    "Snapshot": ("ProjectionManifestSha",),
    "CandidatePlan": (
        "WorkerRunId",
        "IncumbentPlanId",
        "ControllableCostCentsDisplay",
        "UnavoidableCostCentsDisplay",
    ),
}
_PROJECTION_KEYS = {
    "PlanAssignment": ("AssignmentId",),
    "PlanCrewMember": ("AssignmentId", "PersonId"),
    "PlanDuty": ("PersonId", "DutySeq"),
    "PlanJobDisposition": ("JobId",),
    "PlanAircraftOutcome": ("LineNumber",),
    "CommitmentResult": ("Ordinal",),
}


def _require(ok: bool, code: str):
    if not ok:
        raise SqlError(code)


def _stamp(value: datetime) -> str:
    return as_utc(value).replace(tzinfo=None).isoformat(timespec="microseconds")


def _plain(value):
    return strict_loads(canonical_bytes(value))


def _sql_call(cursor, store: SqlStore, proc: str, params: tuple, *, output: str | None = None):
    target = store.resolve("focus." + proc)
    call = f"EXEC {target} " + ",".join(["%s"] * len(params))
    if output is None:
        cursor.execute(call, params)
        return
    if output not in ("bigint", "bit"):
        raise ValueError("INVALID_OUTPUT_TYPE")
    cursor.execute(f"DECLARE @v {output}; {call}, @v OUTPUT; SELECT @v", params)
    return cursor.fetchone()[0]


@cache
def _projection_columns():
    # Both paths bind the same typed columns. Compile once from the checked schema.
    catalog = SqlCatalog(Path(__file__).resolve().parents[2])
    return {
        name: {
            column.name: (column, _converter(column))
            for column in catalog.bulk_columns("focus." + name)
        }
        for name in _PROJECTION_KEYS
    }


def _rows(plan_id: str, model: Projection):
    require_id(plan_id, "PLN")
    _require(model.keys() <= _PROJECTION_KEYS.keys(), "OBJECT_NOT_ALLOWLISTED")
    rows = {}
    for name, keys in _PROJECTION_KEYS.items():
        group = []
        columns = _projection_columns()[name]
        seen = set()
        for row in model.get(name, ()):
            _require(row.get("PlanId", plan_id) == plan_id, "PROJECTION_PLAN_MISMATCH")
            key = tuple(row.get(k) for k in keys)
            _require(None not in key and key not in seen, "PROJECTION_KEY_INVALID")
            seen.add(key)
            _require(row.keys() <= columns.keys(), "COLUMN_NOT_ALLOWLISTED")
            prepared = {"PlanId": plan_id}
            for field, (column, convert) in columns.items():
                if field == "PlanId":
                    continue
                value = row.get(field)
                if value is None:
                    _require(column.nullable, "REQUIRED_VALUE_MISSING")
                else:
                    checked = convert(value)
                    if column.sql_type.startswith("decimal("):
                        # Match the exact fixed scale returned by SQL Server.
                        scale = int(column.sql_type.split(",")[1][:-1])
                        value = Decimal(checked).quantize(Decimal(1).scaleb(-scale))
                prepared[field] = value
            group.append(prepared)
        rows[name] = sorted(group, key=lambda r: tuple(r[k] for k in keys))
    assignments = {a["AssignmentId"] for a in rows["PlanAssignment"]}
    _require(
        all(c["AssignmentId"] in assignments for c in rows["PlanCrewMember"]),
        "CREW_ASSIGNMENT_NOT_FOUND",
    )
    return rows


def _without_nulls(rows: Projection) -> Projection:
    # The SQL reader fills omitted optional columns with NULL.
    return {
        name: [{k: v for k, v in row.items() if v is not None} for row in group]
        for name, group in rows.items()
    }


def _manifest(rows: Projection) -> str:
    from focus.data.publication_projections import hash_rows

    return hash_rows(rows)


def projection_sha(plan_id: str, model: Projection) -> str:
    """Canonical digest of the six ordered display tables for the signer's manifest."""
    return _manifest(_rows(plan_id, model))


def _goal_rows(plan: PublishedPlan, goals: tuple[FrozenGoal, ...]):
    _require(not goals or plan.purpose == "EXECUTABLE", "GOALS_ARE_FROZEN_ONLY_FROM_EXECUTABLE_PLANS")
    _require(len({g.id for g in goals}) == len(goals), "DUPLICATE_GOAL")

    goal_rows, unit_rows = [], []
    day = number = None
    for goal in goals:
        _require(goal.plan_id == plan.id, "GOAL_PLAN_MISMATCH")
        _, day, shift = goal.shift_id.rsplit(":", 2)
        day = date.fromisoformat(day).isoformat()
        _require(shift in ("S1", "S2", "S3"), "INVALID_SHIFT")
        number = int(shift[1])
        goal_rows.append(
            {
                "GoalId": goal.id,
                "Team": goal.team,
                "ShiftId": goal.shift_id,
                "ShiftDate": day,
                "ShiftNumber": number,
                "WindowStartUtc": _stamp(goal.window.start),
                "WindowEndUtc": _stamp(goal.window.end),
                "OvertimeEndUtc": _stamp(goal.ot_window.end) if goal.ot_window else None,
                "OriginalPersonMinutesDisplay": display_decimal(goal.b0),
                "UnitCount": len(goal.units),
                "MembershipSha": goal.membership_sha,
                "PayloadB64": encode_payload(goal).payload_b64,
            }
        )
        for i, unit in enumerate(goal.units, 1):
            unit_rows.append(
                {
                    "GoalId": goal.id,
                    "UnitSeq": i,
                    "UnitId": unit.id,
                    "JobId": unit.job.id,
                    "PhaseId": unit.phase.id,
                    "PhaseKind": unit.phase.kind,
                    "SegmentOrdinal": unit.segment,
                    "LineNumber": unit.job.line,
                    "Soi": unit.job.native_id,
                    "StandardPersonMinutesDisplay": display_decimal(unit.standard_person_minutes),
                    "GateBasis": unit.gate_basis,
                    "EffectiveGateDate": unit.effective_gate_date,
                    "BehindFactorDisplay": display_decimal(unit.behind_factor)
                    if unit.behind_factor is not None
                    else None,
                    "RecognitionValueDisplay": display_decimal(unit.recognition_value)
                    if unit.recognition_value is not None
                    else None,
                }
            )
    # For legacy ad hoc callers, a multi-shift horizon has no implied target.
    if len({g.shift_id for g in goals}) > 1:
        day = number = None
    return day, number, canonical_bytes(goal_rows).decode(), canonical_bytes(unit_rows).decode()


class Plans:
    def __init__(self, store: FixtureStore | SqlStore, *, max_payload_bytes: int = 512 * 1024 * 1024):
        self.store = store
        self.limit = max_payload_bytes

    def _put(self, scope: str, table: str, payload: Payload, fields: Row) -> str:
        _require(len(payload.raw) <= self.limit, "PAYLOAD_TOO_LARGE")
        snapshot = table == "Snapshot"
        required = _SNAPSHOT if snapshot else _CANDIDATE
        optional = _OPTIONAL[table]
        _require(required <= fields.keys() <= required.union(optional), "INVALID_ARTIFACT_FIELDS")
        fields = {**dict.fromkeys(optional), **fields}
        require_id(fields["PolicyId"], "POL")
        pk = "SnapshotId" if snapshot else "CandidateId"
        identity = ("SNP-" if snapshot else "CND-") + payload.content_sha
        parent_id = fields["SourceRunId" if snapshot else "SnapshotId"]
        require_id(parent_id, "RUN" if snapshot else "SNP")
        conflict = "ARTIFACT_ID_REUSED_WITH_DIFFERENT_CONTENT"
        store = self.store
        if isinstance(store, SqlStore):
            name = "focus." + table
            target = store.resolve(name)
            columns = store.catalog.bulk_columns(name, fields)
            selection = ",".join(col.quoted for col in columns)
            values = tuple(fields[col.name] for col in columns)
            with store.transaction() as cur:
                runs = store.resolve("focus.SourceRun")
                if snapshot:
                    cur.execute(
                        f"SELECT ScopeKey,ManifestPayload FROM {runs} WHERE SourceRunId=%s AND ScopeKey=%s AND PolicyId=%s AND Mode=%s AND Status='COMPLETE'",
                        (parent_id, scope, fields["PolicyId"], fields["Namespace"]),
                    )
                else:
                    snapshots = store.resolve("focus.Snapshot")
                    cur.execute(
                        f"SELECT r.ScopeKey FROM {snapshots} s JOIN {runs} r ON r.SourceRunId=s.SourceRunId WHERE s.SnapshotId=%s AND r.ScopeKey=%s AND s.PolicyId=%s",
                        (parent_id, scope, fields["PolicyId"]),
                    )
                lineage = cur.fetchone()
                _require(lineage is not None and lineage[0] == scope, "ARTIFACT_LINEAGE_MISMATCH")
                if snapshot:
                    # A sealed acquisition must use the atomic snapshot and projection writer.
                    _require(
                        "snapshot" not in strict_loads(lineage[1]), "SNAPSHOT_REQUIRES_PROJECTIONS"
                    )
                cur.execute(
                    f"SELECT {selection},ContentSha,PayloadGzip FROM {target} WITH (UPDLOCK,HOLDLOCK) WHERE {pk}=%s",
                    (identity,),
                )
                prior = cur.fetchone()
                if prior:
                    _require(
                        prior[:-2] == values
                        and prior[-2] == payload.content_sha
                        and decode_gzip(prior[-1], prior[-2], max_bytes=self.limit) == payload.raw,
                        conflict,
                    )
                else:
                    params = (identity, *values, payload.content_sha, bytearray(payload.payload_gzip))
                    placeholders = ",".join(["%s"] * len(params))
                    cur.execute(
                        f"INSERT INTO {target} ({pk},{selection},ContentSha,PayloadGzip) VALUES ({placeholders})",
                        params,
                    )
        else:
            if snapshot:
                parent = store.get("source:" + parent_id)
                run = parent.get("run", {})
                valid = run.get("status") == "COMPLETE" and fields["Namespace"] == run.get("mode")
                parent_scope, policy = run.get("scope"), parent.get("policy_id")
            else:
                parent = store.get("artifact:" + parent_id)
                valid = bool(parent)
                parent_scope, policy = parent.get("scope"), parent.get("fields", {}).get("PolicyId")
            _require(
                valid and parent_scope == scope and policy == fields["PolicyId"],
                "ARTIFACT_LINEAGE_MISMATCH",
            )
            if snapshot:
                _require("snapshot" not in parent["manifest"], "SNAPSHOT_REQUIRES_PROJECTIONS")
            entry = {
                "scope": scope,
                "fields": _plain(fields),
                "gzip": b64encode(payload.payload_gzip).decode(),
            }
            with store.transaction("artifact:" + identity) as state:
                if state:
                    _require(
                        state["scope"] == scope
                        and state["fields"] == entry["fields"]
                        and self._inflate(state, identity[4:]) == payload.raw,
                        conflict,
                    )
                else:
                    state.update(entry)
        return identity

    def _inflate(self, row: Row, digest: str) -> bytes:
        return decode_gzip(b64decode(row["gzip"], validate=True), digest, max_bytes=self.limit)

    def _inflate_snapshot(self, row: Row, digest: str) -> bytes:
        # Candidate and publication records must never direct reads to a snapshot file.
        if isinstance(self.store, FixtureStore) and fixture_gzip.TAG in row:
            return self.store.read_snapshot_gzip(row, digest, self.limit)
        return self._inflate(row, digest)

    def put_snapshot(self, scope: str, payload: Payload, fields: Row) -> str:
        counts = [
            fields.get(key)
            for key in ("AdmittedJobs", "BlockedJobs", "QuarantinedJobs", "ExcludedJobs")
        ]
        _require(
            fields.get("Namespace") in ("LIVE", "FIXTURE")
            and fields.get("CensusAircraft", -1) >= 0
            and all(type(n) is int and n >= 0 for n in counts)
            and sum(counts) == fields.get("CensusJobs"),
            "INVALID_SNAPSHOT_CENSUS",
        )
        return self._put(scope, "Snapshot", payload, fields)

    def put_candidate(self, scope: str, payload: Payload, fields: Row) -> str:
        _require(_CANDIDATE <= fields.keys(), "INVALID_ARTIFACT_FIELDS")
        _require(
            fields["Purpose"] in ("EXECUTABLE", "FORECAST", "SCENARIO")
            and fields["Mode"] in ("FULL_SOLVE", "REPAIR")
            and fields["CostSteering"] in ("full", "partial", "none")
            and fields["StopReason"]
            in ("MOVE_LIMIT", "DEADLINE", "NO_IMPROVING_MOVE", "CANCELLED", "SOLVER_STATUS", "REPAIR")
            and fields["SolverStatus"]
            in ("DISABLED", "UNAVAILABLE", "TIMEOUT", "INVALID", "NO_IMPROVEMENT", "IMPROVED"),
            "INVALID_CANDIDATE",
        )
        _require(
            fields["AircraftTotal"] == fields["CostKnownAircraft"] + fields["CostUnknownAircraft"]
            and fields["DefendedCommitments"] >= fields["ExactCommitments"]
            and all(
                fields[k] >= 0
                for k in (
                    "ExactCommitments",
                    "NvaMinutes",
                    "OvertimeMinutes",
                    "CrewChanges",
                    "UnplacedForCapacity",
                    "CostKnownAircraft",
                    "CostUnknownAircraft",
                )
            ),
            "INVALID_CANDIDATE_COUNTS",
        )
        return self._put(scope, "CandidatePlan", payload, fields)

    def _read(self, scope: str, identity: str, snapshot: bool) -> bytes:
        require_id(identity, "SNP" if snapshot else "CND")
        error = "SNAPSHOT_NOT_FOUND" if snapshot else "CANDIDATE_NOT_FOUND"
        store = self.store
        if isinstance(store, SqlStore):
            runs, snapshots = store.resolve("focus.SourceRun"), store.resolve("focus.Snapshot")
            if snapshot:
                target, pk, join = "s", "SnapshotId", ""
            else:
                target, pk, join = (
                    "c",
                    "CandidateId",
                    f"JOIN {store.resolve('focus.CandidatePlan')} c ON c.SnapshotId=s.SnapshotId",
                )
            with store.transaction() as cur:
                cur.execute(
                    f"SELECT {target}.PayloadGzip,{target}.ContentSha,r.ScopeKey FROM {snapshots} s JOIN {runs} r ON r.SourceRunId=s.SourceRunId {join} WHERE {target}.{pk}=%s AND r.ScopeKey=%s",
                    (identity, scope),
                )
                row = cur.fetchone()
                _require(row is not None and row[2] == scope, error)
                _require(row[1] == identity[4:], "ARTIFACT_SHA_MISMATCH")
                return decode_gzip(row[0], row[1], max_bytes=self.limit)
        row = store.get("artifact:" + identity)
        _require(row.get("scope") == scope, error)
        if snapshot:
            return self._inflate_snapshot(row, identity[4:])
        return self._inflate(row, identity[4:])

    def read_snapshot(self, scope: str, snapshot_id: str) -> bytes:
        return self._read(scope, snapshot_id, True)

    def read_candidate(self, scope: str, candidate_id: str) -> bytes:
        return self._read(scope, candidate_id, False)

    def candidate_binding(self, scope: str, candidate_id: str):
        """Look up scoped snapshot, policy and purpose independently of candidate declarations."""
        require_id(candidate_id, "CND")
        store = self.store
        if isinstance(store, SqlStore):
            candidates = store.resolve("focus.CandidatePlan")
            snapshots = store.resolve("focus.Snapshot")
            runs = store.resolve("focus.SourceRun")
            with store.transaction() as cur:
                cur.execute(
                    f"""SELECT c.SnapshotId,p.SemanticSha,c.Purpose,r.ScopeKey FROM {candidates} c
                    JOIN {store.resolve("focus.Policy")} p ON p.PolicyId=c.PolicyId
                    JOIN {snapshots} s ON s.SnapshotId=c.SnapshotId
                    JOIN {runs} r ON r.SourceRunId=s.SourceRunId
                    WHERE c.CandidateId=%s AND r.ScopeKey=%s""",
                    (candidate_id, scope),
                )
                row = cur.fetchone()
                _require(row is not None and row[3] == scope, "CANDIDATE_NOT_FOUND")
                return row[:3]
        row = store.get("artifact:" + candidate_id)
        _require(row.get("scope") == scope, "CANDIDATE_NOT_FOUND")
        f = row["fields"]
        doc = store.get("policies")["policies"][f["PolicyId"]]
        semantic_sha, content_sha = policy_hashes(doc)
        _require(f["PolicyId"] == "POL-" + content_sha, "ARTIFACT_LINEAGE_MISMATCH")
        return f["SnapshotId"], semantic_sha, f["Purpose"]

    def record_validation(self, scope: str, receipt: ValidationReceipt, now: datetime) -> None:
        snapshot, policy, _ = self.candidate_binding(scope, receipt.candidate_id)
        _require(
            (snapshot[4:], policy, receipt.candidate_id[4:])
            == (receipt.snapshot_sha, receipt.policy_sha, receipt.plan_sha),
            "VALIDATION_LINEAGE_MISMATCH",
        )
        raw = canonical_bytes(receipt)
        stamp = _stamp(now)
        conflict = "VALIDATION_ID_REUSED_WITH_DIFFERENT_CONTENT"
        store = self.store
        if isinstance(store, SqlStore):
            receipts = store.resolve("focus.ValidationReceipt")
            violations = [
                {
                    "Seq": i,
                    "CheckId": v.check,
                    "Code": v.code,
                    "EntityKind": v.entity_kind,
                    "EntityId": v.entity_id,
                    "Detail": v.detail,
                }
                for i, v in enumerate(receipt.violations, 1)
            ]
            coverage = receipt.coverage.values()
            with store.transaction() as cur:
                if receipt.stage_id:
                    cur.execute(
                        f"SELECT CandidateId,ContentSha,ScopeKey FROM {store.resolve('focus.PlanStage')} WHERE StageId=%s AND ScopeKey=%s",
                        (receipt.stage_id, scope),
                    )
                    _require(
                        cur.fetchone() == (receipt.candidate_id, receipt.content_sha, scope),
                        "VALIDATION_STAGE_MISMATCH",
                    )
                cur.execute(
                    f"SELECT ReceiptPayload FROM {receipts} WITH (UPDLOCK,HOLDLOCK) WHERE ValidationId=%s",
                    (receipt.id,),
                )
                prior = cur.fetchone()
                _require(not prior or prior[0] == raw, conflict)
                _sql_call(
                    cur,
                    store,
                    "usp_RecordValidation",
                    (
                        receipt.id,
                        receipt.candidate_id,
                        receipt.stage_id,
                        receipt.kind,
                        receipt.snapshot_sha,
                        receipt.policy_sha,
                        receipt.content_sha,
                        receipt.validator_version,
                        sum(c.status == "CHECKED" for c in coverage),
                        sum(c.status == "VACUOUS" for c in coverage),
                        receipt.required_skips,
                        len(violations),
                        bytearray(raw),
                        canonical_bytes(violations).decode(),
                        stamp,
                    ),
                )
            return
        with store.transaction("publication:" + scope) as state:
            if receipt.stage_id:
                stage = state.get("stages", {}).get(receipt.stage_id, {})
                _require(
                    (stage.get("candidate"), stage.get("sha"))
                    == (receipt.candidate_id, receipt.content_sha),
                    "VALIDATION_STAGE_MISMATCH",
                )
            records = state.setdefault("receipts", {})
            prior = records.setdefault(receipt.id, strict_loads(raw))
            _require(canonical_bytes(prior) == raw, conflict)

    def validation(self, scope: str, validation_id: str) -> ValidationReceipt:
        require_id(validation_id, "VAL")
        store = self.store
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                cur.execute(
                    f"""SELECT v.ReceiptPayload,r.ScopeKey,v.ValidationId,v.CandidateId,v.StageId,v.Kind,
                    v.SnapshotSha,v.PolicySha,v.ContentSha,v.ValidatorVersion,v.RequiredSkips,v.Violations,v.Valid,
                    v.ChecksRun,v.ChecksVacuous FROM {store.resolve("focus.ValidationReceipt")} v
                    JOIN {store.resolve("focus.CandidatePlan")} c ON c.CandidateId=v.CandidateId
                    JOIN {store.resolve("focus.Snapshot")} s ON s.SnapshotId=c.SnapshotId
                    JOIN {store.resolve("focus.SourceRun")} r ON r.SourceRunId=s.SourceRunId
                    WHERE v.ValidationId=%s AND r.ScopeKey=%s""",
                    (validation_id, scope),
                )
                row = cur.fetchone()
                _require(row is not None and row[1] == scope, "VALIDATION_NOT_FOUND")
                proof = decode_canonical(row[0], ValidationReceipt)
                _require(
                    proof.id == validation_id
                    and row[2:]
                    == (
                        proof.id,
                        proof.candidate_id,
                        proof.stage_id,
                        proof.kind,
                        proof.snapshot_sha,
                        proof.policy_sha,
                        proof.content_sha,
                        proof.validator_version,
                        proof.required_skips,
                        len(proof.violations),
                        proof.valid,
                        sum(item.status == "CHECKED" for item in proof.coverage.values()),
                        sum(item.status == "VACUOUS" for item in proof.coverage.values()),
                    ),
                    "VALIDATION_LINEAGE_MISMATCH",
                )
                return proof
        row = store.get("publication:" + scope).get("receipts", {}).get(validation_id)
        _require(row is not None, "VALIDATION_NOT_FOUND")
        proof = decode_canonical(canonical_bytes(row), ValidationReceipt)
        _require(proof.id == validation_id, "VALIDATION_LINEAGE_MISMATCH")
        return proof

    def stage(
        self,
        scope: str,
        candidate_id: str,
        purpose: str,
        policy_sha: str,
        key: str,
        raw: bytes,
        now: datetime,
    ) -> str:
        snapshot_id, policy, candidate_purpose = self.candidate_binding(scope, candidate_id)
        _require(policy == policy_sha, "STAGE_POLICY_MISMATCH")
        _require(
            purpose == candidate_purpose and purpose in ("EXECUTABLE", "FORECAST"),
            "PURPOSE_NOT_PUBLISHABLE",
        )
        _require(key.isascii() and 0 < len(key) <= 128 and key == key.strip(), "INVALID_STAGE_KEY")
        _require(len(raw) <= self.limit, "PAYLOAD_TOO_LARGE")
        stage_id = digest_id("STG", (scope, key))
        payload = Payload(raw)
        stamp = _stamp(now)
        store = self.store
        conflict = "STAGE_IDEMPOTENCY_CONFLICT"
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                replay = _sql_call(
                    cur,
                    store,
                    "usp_StagePlan",
                    (
                        stage_id,
                        candidate_id,
                        scope,
                        purpose,
                        policy_sha,
                        key,
                        payload.content_sha,
                        bytearray(payload.payload_gzip),
                        stamp,
                    ),
                    output="bit",
                )
                if replay:
                    cur.execute(
                        f"SELECT CandidateId,Purpose,PolicySha FROM {store.resolve('focus.PlanStage')} WHERE StageId=%s",
                        (stage_id,),
                    )
                    _require(cur.fetchone() == (candidate_id, purpose, policy_sha), conflict)
            return stage_id
        with store.transaction("publication:" + scope) as state:
            stages = state.setdefault("stages", {})
            if stage_id in stages:
                prior = stages[stage_id]
                _require(
                    prior["sha"] == payload.content_sha and prior["candidate"] == candidate_id, conflict
                )
                return stage_id
            passed = {
                r["kind"]
                for r in state.get("receipts", {}).values()
                if r["valid"]
                and r["candidate_id"] == candidate_id
                and r["content_sha"] == payload.content_sha
            }
            for kind in ("FINAL", "DETACHED"):
                _require(kind in passed, f"NO_VALID_{kind}_VALIDATION_FOR_THESE_BYTES")
            snapshot = store.get("artifact:" + snapshot_id)
            _require(snapshot.get("scope") == scope, "SNAPSHOT_NOT_FOUND")
            stages[stage_id] = {
                "namespace": snapshot["fields"]["Namespace"],
                "source": snapshot["fields"]["SourceRunId"],
                "candidate": candidate_id,
                "purpose": purpose,
                "policy": policy_sha,
                "key": key,
                "sha": payload.content_sha,
                "gzip": b64encode(payload.payload_gzip).decode(),
                "created_at": _plain(now),
            }
        return stage_id

    def read_stage(self, scope: str, stage_id: str) -> bytes:
        require_id(stage_id, "STG")
        store = self.store
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                cur.execute(
                    f"SELECT ScopeKey FROM {store.resolve('focus.PlanStage')} WHERE StageId=%s AND ScopeKey=%s",
                    (stage_id, scope),
                )
                _require(cur.fetchone() == (scope,), "STAGE_NOT_FOUND")
                _sql_call(cur, store, "usp_ReadPlanStage", (stage_id,))
                row = cur.fetchone()
                _require(row is not None and row[3] == scope, "STAGE_NOT_FOUND")
                return decode_gzip(row[7], row[6], max_bytes=self.limit)
        stage = store.get("publication:" + scope).get("stages", {}).get(stage_id)
        _require(stage is not None, "STAGE_NOT_FOUND")
        return self._inflate(stage, stage["sha"])

    def accept(
        self,
        plan: PublishedPlan,
        goals: tuple[FrozenGoal, ...] = (),
        *,
        target_shift: tuple[date, int] | None = None,
    ) -> None:
        _require(
            plan.id == digest_id("PLN", (plan.stage_id, plan.content_sha, plan.key_id)),
            "PLAN_ID_MISMATCH",
        )
        day, number, goal_json, unit_json = _goal_rows(plan, goals)
        if target_shift is not None:
            target, number = target_shift
            _require(
                type(target) is date and type(number) is int and number in (1, 2, 3), "INVALID_SHIFT"
            )
            day = target.isoformat()
        receipt = {"plan": plan, "goals_sha": content_sha256(goals)}
        if target_shift is not None:
            receipt["target_shift"] = target_shift
        signature = b64decode(plan.signature, validate=True)
        _require(len(signature) <= 512 and 0 < len(plan.key_id) <= 64, "INVALID_SIGNATURE")
        conflict = "PLAN_ID_REUSED_WITH_DIFFERENT_CONTENT"
        missing = "NO_STAGE_WITH_EXACTLY_THESE_BYTES"
        store = self.store
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                cur.execute(
                    f"SELECT CandidateId,ScopeKey,Purpose FROM {store.resolve('focus.PlanStage')} WHERE StageId=%s",
                    (plan.stage_id,),
                )
                _require(cur.fetchone() == (plan.candidate_id, plan.scope, plan.purpose), missing)
                raw = canonical_bytes(receipt)
                _sql_call(
                    cur,
                    store,
                    "usp_AcceptPlan",
                    (
                        plan.id,
                        plan.stage_id,
                        plan.readback_validation_id,
                        plan.scope,
                        plan.purpose,
                        plan.content_sha,
                        "FOCUS_PLAN_V1",
                        plan.key_id,
                        bytearray(signature),
                        plan.projection_manifest_sha,
                        plan.accepted_by,
                        bytearray(raw),
                        day,
                        number,
                        goal_json,
                        unit_json,
                        _stamp(plan.accepted_at),
                    ),
                )
                cur.execute(
                    f"SELECT AcceptanceReceipt FROM {store.resolve('focus.PublishedPlan')} WHERE PlanId=%s",
                    (plan.id,),
                )
                _require(cur.fetchone() == (raw,), conflict)
            return
        with store.transaction("publication:" + plan.scope) as state:
            plans = state.setdefault("plans", {})
            digests = state.setdefault("goals_sha", {})
            if plan.id in plans:
                _require(
                    plans[plan.id] == _plain(plan)
                    and state.get("acceptance_receipts", {}).get(plan.id) == _plain(receipt)
                    and digests[plan.id] == receipt["goals_sha"]
                    and state.get("target_shifts", {}).get(plan.id) == _plain(target_shift),
                    conflict,
                )
                return
            stage = state.get("stages", {}).get(plan.stage_id, {})
            _require(
                (stage.get("candidate"), stage.get("purpose"), stage.get("sha"))
                == (plan.candidate_id, plan.purpose, plan.content_sha),
                missing,
            )
            validation = state.get("receipts", {}).get(plan.readback_validation_id, {})
            _require(
                validation.get("valid")
                and validation["stage_id"] == plan.stage_id
                and validation["kind"] == "READBACK"
                and validation["content_sha"] == plan.content_sha,
                "NO_CLEAN_READBACK_VALIDATION_FOR_THESE_BYTES",
            )
            if plan.key_id.startswith("TEST-") and plan.purpose == "EXECUTABLE":
                _require(
                    stage.get("namespace") == "FIXTURE", "TEST_KEY_CANNOT_ACCEPT_LIVE_EXECUTABLE_PLAN"
                )
            _require(
                all(p["stage_id"] != plan.stage_id for p in plans.values()), "STAGE_ALREADY_ACCEPTED"
            )
            plans[plan.id] = _plain(plan)
            state.setdefault("acceptance_receipts", {})[plan.id] = _plain(receipt)
            if target_shift is not None:
                state.setdefault("target_shifts", {})[plan.id] = _plain(target_shift)
            digests[plan.id] = receipt["goals_sha"]
            state.setdefault("goals", {}).update({g.id: _plain(g) for g in goals})

    def goal(self, scope: str, goal_id: str) -> FrozenGoal:
        require_id(goal_id, "GOAL")
        store = self.store
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                cur.execute(
                    f"SELECT Payload,ScopeKey FROM {store.resolve('focus.FrozenGoal')} WHERE GoalId=%s AND ScopeKey=%s",
                    (goal_id, scope),
                )
                row = cur.fetchone()
                _require(row is not None and row[1] == scope, "GOAL_NOT_FOUND")
                return decode_canonical(row[0], FrozenGoal)
        goal = store.get("publication:" + scope).get("goals", {}).get(goal_id)
        _require(goal is not None, "GOAL_NOT_FOUND")
        return decode_canonical(canonical_bytes(goal), FrozenGoal)

    def write_read_model(
        self, scope: str, plan_id: str, model: Projection, key_id: str, signature: bytes, now: datetime
    ) -> None:
        _require(
            type(signature) is bytes and 0 < len(signature) <= 512 and 0 < len(key_id) <= 64,
            "INVALID_SIGNATURE",
        )
        rows = _rows(plan_id, model)
        sha = _manifest(rows)
        counts = {name: len(group) for name, group in rows.items()}
        counts_json = canonical_bytes(counts).decode()
        mismatch = "PROJECTION_MANIFEST_MISSING_OR_MISMATCHED"
        store = self.store
        if isinstance(store, SqlStore):
            target = store.resolve("focus.PlanProjectionManifest")
            with store.transaction() as cur:
                cur.execute(
                    f"SELECT ProjectionManifestSha,ScopeKey FROM {store.resolve('focus.PublishedPlan')} WHERE ScopeKey=%s AND PlanId=%s",
                    (scope, plan_id),
                )
                plan = cur.fetchone()
                _require(plan is not None and plan[1] == scope, "PLAN_NOT_ACCEPTED")
                _require(plan[0] == sha, mismatch)
                cur.execute(
                    f"SELECT ManifestSha,RowCountsJson,KeyId,Signature FROM {target} WITH (UPDLOCK,HOLDLOCK) WHERE PlanId=%s",
                    (plan_id,),
                )
                prior = cur.fetchone()
                if prior:
                    _require(prior == (sha, counts_json, key_id, signature), mismatch)
                    return
                for name, group in rows.items():
                    if group:
                        bulk_insert(
                            cur,
                            store.catalog,
                            "focus." + name,
                            group,
                            columns=group[0].keys(),
                            common_id=plan_id,
                            compressed=len(group) >= 500,
                        )
                cur.execute(
                    f"""INSERT INTO {target} (PlanId,ProjectionVersion,RowCountsJson,ManifestSha,
                    SignatureDomain,KeyId,Signature,WrittenAtUtc)
                    VALUES (%s,1,%s,%s,'FOCUS_DISPLAY_V1',%s,%s,%s)""",
                    (plan_id, counts_json, sha, key_id, bytearray(signature), _stamp(now)),
                )
            return
        with store.transaction("publication:" + scope) as state:
            plan = state.get("plans", {}).get(plan_id)
            _require(plan is not None, "PLAN_NOT_ACCEPTED")
            _require(plan["projection_manifest_sha"] == sha, mismatch)
            manifest = {
                "counts": counts,
                "sha": sha,
                "key_id": key_id,
                "signature": b64encode(signature).decode(),
            }
            models = state.setdefault("models", {})
            if plan_id in models:
                _require(models[plan_id]["manifest"] == manifest, mismatch)
                return
            models[plan_id] = {"manifest": manifest, "rows": _plain(rows), "written_at": _plain(now)}

    def read_model(self, scope: str, plan_id: str) -> Projection:
        """Read normalized rows as JSON values. Never decompress plans for web requests."""
        require_id(plan_id, "PLN")
        store = self.store
        missing = "PROJECTION_MANIFEST_MISSING_OR_MISMATCHED"
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                cur.execute(
                    f"""SELECT p.ProjectionManifestSha,p.ScopeKey FROM {store.resolve("focus.PublishedPlan")} p
                    JOIN {store.resolve("focus.PlanProjectionManifest")} m ON m.PlanId=p.PlanId AND m.ManifestSha=p.ProjectionManifestSha
                    WHERE p.ScopeKey=%s AND p.PlanId=%s""",
                    (scope, plan_id),
                )
                plan = cur.fetchone()
                _require(plan is not None and plan[1] == scope, missing)
                sha = plan[0]
                rows = {}
                for name in _PROJECTION_KEYS:
                    target = "focus." + name
                    columns = store.catalog.bulk_columns(target)
                    selection = ",".join(c.quoted for c in columns)
                    cur.execute(
                        f"SELECT {selection} FROM {store.resolve(target)} WHERE PlanId=%s", (plan_id,)
                    )
                    rows[name] = [
                        {
                            c.name: v.replace(tzinfo=UTC) if isinstance(v, datetime) else v
                            for c, v in zip(columns, row, strict=True)
                            if v is not None
                        }
                        for row in cur
                    ]
                rows = _rows(plan_id, rows)
        else:
            state = store.get("publication:" + scope)
            model = state.get("models", {}).get(plan_id)
            _require(model is not None, missing)
            rows = model["rows"]
            sha = state["plans"][plan_id]["projection_manifest_sha"]
        _require(sha == _manifest(rows), missing)
        return _plain(_without_nulls(rows))

    def finalize(self, scope: str, plan_id: str, expected_version: int, now: datetime) -> int:
        require_id(plan_id, "PLN")
        _require(
            type(expected_version) is int and 0 <= expected_version <= 2**63 - 2, "INVALID_INTEGER"
        )
        store = self.store
        stamp = _stamp(now)
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                cur.execute(
                    f"SELECT AcceptedAtUtc,ScopeKey,Purpose FROM {store.resolve('focus.PublishedPlan')} WHERE ScopeKey=%s AND PlanId=%s",
                    (scope, plan_id),
                )
                row = cur.fetchone()
                _require(row is not None and row[1] == scope, "PLAN_NOT_ACCEPTED")
                require_exact_scope(cur, store, "focus.PlanHead", scope, purpose=row[2])
                _require(row[0].replace(tzinfo=UTC) <= now, "FINALIZED_BEFORE_ACCEPTANCE")
                # The acceptance clock can tie. Once superseded, a plan must not
                # become current again even if its timestamp still compares equal.
                cur.execute(
                    f"""SELECT 1 FROM {store.resolve("focus.PlanHeadHistory")} past
                    JOIN {store.resolve("focus.PlanHead")} h ON h.ScopeKey=past.ScopeKey AND h.Purpose=past.Purpose
                    WHERE past.ScopeKey=%s AND past.Purpose=%s AND past.PlanId=%s
                    AND h.PlanId<>past.PlanId AND h.Version=%s""",
                    (scope, row[2], plan_id, expected_version),
                )
                _require(cur.fetchone() is None, "PLAN_HEAD_ONLY_MOVES_FORWARD_IN_ACCEPTANCE_TIME")
                return _sql_call(
                    cur,
                    store,
                    "usp_FinalizePlanAcceptance",
                    (plan_id, expected_version, stamp),
                    output="bigint",
                )
        with store.transaction("publication:" + scope) as state:
            plan = state.get("plans", {}).get(plan_id)
            _require(plan is not None, "PLAN_NOT_ACCEPTED")
            accepted = datetime.fromisoformat(plan["accepted_at"])
            _require(accepted <= now, "FINALIZED_BEFORE_ACCEPTANCE")
            model = state.get("models", {}).get(plan_id)
            _require(
                model is not None and model["manifest"]["sha"] == plan["projection_manifest_sha"],
                "PROJECTION_MANIFEST_MISSING_OR_MISMATCHED",
            )
            _require(
                model["manifest"]["counts"] == {k: len(model["rows"][k]) for k in _PROJECTION_KEYS},
                "READ_MODEL_ROW_COUNTS_DO_NOT_MATCH_THE_MANIFEST",
            )
            purpose = plan["purpose"]
            heads = state.setdefault("heads", {})
            prior = heads.get(purpose, {})
            if prior.get("plan_id") == plan_id:
                return prior["version"]
            _require(prior.get("version", 0) == expected_version, "PLAN_HEAD_MOVED")
            history = state.setdefault("history", {}).setdefault(purpose, [])
            _require(
                (not prior or datetime.fromisoformat(prior["accepted_at"]) <= accepted)
                and all(entry["plan_id"] != plan_id for entry in history),
                "PLAN_HEAD_ONLY_MOVES_FORWARD_IN_ACCEPTANCE_TIME",
            )
            head = {
                "plan_id": plan_id,
                "version": expected_version + 1,
                "previous_plan_id": prior.get("plan_id"),
                "accepted_at": plan["accepted_at"],
                "finalized_at": _plain(now),
            }
            history.append(head)
            heads[purpose] = head
            return head["version"]

    def head(self, scope: str, purpose: str) -> PlanHead | None:
        """Expose a projected head without claiming cryptographic verification.

        Metadata, row counts and matching digests cannot attest to a signature.
        The independent display verifier must establish that before the web
        can label a plan verified.
        """
        store = self.store
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                cur.execute(
                    f"""SELECT p.PlanId,p.HeadVersion,p.AcceptedAtUtc,p.ScopeKey,p.Purpose
                    FROM {store.resolve("focus.vCurrentPlan")} p
                    JOIN {store.resolve("focus.PlanProjectionManifest")} m
                      ON m.PlanId=p.PlanId AND m.ManifestSha=p.ProjectionManifestSha
                    WHERE p.ScopeKey=%s AND p.Purpose=%s AND m.PurgedAtUtc IS NULL""",
                    (scope, purpose),
                )
                row = cur.fetchone()
                if not row or row[3:] != (scope, purpose):
                    return None
                return PlanHead(row[0], row[1], row[2].replace(tzinfo=UTC), manifest_ok=False)
        state = store.get("publication:" + scope)
        prior = state.get("heads", {}).get(purpose)
        if not prior:
            return None
        plan_id = prior["plan_id"]
        plan = state.get("plans", {}).get(plan_id)
        manifest = state.get("models", {}).get(plan_id, {}).get("manifest")
        if not plan or not manifest or manifest["sha"] != plan["projection_manifest_sha"]:
            return None
        return PlanHead(
            plan_id, prior["version"], datetime.fromisoformat(prior["accepted_at"]), manifest_ok=False
        )
