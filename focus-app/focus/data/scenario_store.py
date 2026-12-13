"""Isolated scenario snapshots and immutable, scoped comparison receipts."""

from base64 import b64encode
from datetime import UTC

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.timebase import as_utc

_COUNTS = (
    "CensusAircraft",
    "CensusJobs",
    "AdmittedJobs",
    "BlockedJobs",
    "QuarantinedJobs",
    "ExcludedJobs",
)


def register_copy(plans, base, snapshot):
    """The app worker has EXECUTE on one narrow proc, never INSERT on Snapshot."""
    if (
        base.namespace not in ("FIXTURE", "LIVE")
        or snapshot.namespace != "SCENARIO"
        or (snapshot.scope, snapshot.source_run_id, snapshot.policy_id)
        != (base.scope, base.source_run_id, base.policy_id)
        or snapshot.id == base.id
        or len(snapshot.payload.raw) > plans.limit
    ):
        raise SqlError("ARTIFACT_LINEAGE_MISMATCH")
    store = plans.store
    if isinstance(store, SqlStore):
        params = (
            snapshot.id,
            base.id,
            base.policy_id,
            *(snapshot.counts[k] for k in _COUNTS),
            snapshot.content_sha,
            bytearray(snapshot.payload.payload_gzip),
        )
        proc = store.resolve("focus.usp_InsertScenarioSnapshot")
        with store.transaction() as cur:
            cur.execute(f"EXEC {proc} " + ",".join(["%s"] * len(params)), params)
    else:
        fields = {
            **snapshot.counts,
            "Namespace": "SCENARIO",
            "BaseSnapshotId": base.id,
            "SourceRunId": base.source_run_id,
            "PolicyId": base.policy_id,
        }
        with store.transaction("artifact:" + snapshot.id) as state:
            if state:
                if state.get("scope") != base.scope or state.get("fields") != fields:
                    raise SqlError("ARTIFACT_LINEAGE_MISMATCH")
            else:
                state.update(
                    scope=base.scope,
                    fields=fields,
                    gzip=b64encode(snapshot.payload.payload_gzip).decode(),
                )
    if plans.read_snapshot(base.scope, snapshot.id) != snapshot.payload.raw:
        raise SqlError("SNAPSHOT_READBACK_FAILED")


def _stamp(dt):
    return as_utc(dt).isoformat().replace("+00:00", "Z")


def _sql_rows(store, scope, requester, *, allow_all, identifier, worker_run_id):
    conditions = [
        "w.ScopeKey=%s",
        "CONVERT(varbinary(256),w.ScopeKey)=%s",
        "w.Kind='scenario'",
        "w.Role='app'",
        "w.CancelRequestedAtUtc IS NULL",
        "w.Status='completed'" if not worker_run_id else "w.Status IN ('running','completed')",
        "CONVERT(varbinary(256),s.RequestedBy)=CONVERT(varbinary(256),w.RequestedBy)",
        "s.Status IN ('completed','failed')",
        "s.ResultPayload IS NOT NULL",
    ]
    values = [scope, bytearray(scope.encode("utf-16-le"))]
    if not allow_all:
        conditions.append("CONVERT(varbinary(256),s.RequestedBy)=%s")
        values.append(bytearray(requester.encode("utf-16-le")))
    if identifier is not None:
        conditions.append("s.ScenarioId=%s")
        values.append(identifier)
    if worker_run_id:
        conditions.append("s.WorkerRunId=%s")
        values.append(worker_run_id)
    with store.transaction() as cur:
        cur.execute(
            f"""SELECT TOP (100) s.ScenarioId,s.RequestedBy,s.CreatedAtUtc,s.ChangesSha,
                       s.ChangesPayload,s.BaselineCandidateId,s.ScenarioCandidateId,s.ResultPayload,
                       s.WorkerRunId,s.BaseSnapshotId,s.ScenarioSnapshotId
                  FROM {store.resolve("focus.Scenario")} s
                  JOIN {store.resolve("focus.WorkerRun")} w ON w.WorkerRunId=s.WorkerRunId
                 WHERE {" AND ".join(conditions)}
                 ORDER BY s.CreatedAtUtc DESC, s.ScenarioId DESC""",
            tuple(values),
        )
        while (r := cur.fetchone()) is not None:
            yield {
                "scenario_id": r[0],
                "requested_by": r[1],
                "created_at": _stamp(r[2].replace(tzinfo=UTC)),
                "changes_sha": r[3],
                "changes": strict_loads(r[4]),
                "baseline_candidate_id": r[5],
                "scenario_candidate_id": r[6],
                "result": strict_loads(r[7]),
                "worker_run_id": r[8],
                "base_snapshot_id": r[9],
                "scenario_snapshot_id": r[10],
            }


def _rows(store, scope, requester, *, allow_all=False, identifier=None, worker_run_id=None):
    if isinstance(store, SqlStore):
        rows = _sql_rows(
            store,
            scope,
            requester,
            allow_all=allow_all,
            identifier=identifier,
            worker_run_id=worker_run_id,
        )
    else:
        entries = store.get("scenario:" + scope).get("scenarios", {})
        rows = sorted(
            entries.values(),
            key=lambda e: (e["created_at"].removesuffix("Z"), e["scenario_id"]),
            reverse=True,
        )
    for row in rows:
        if not allow_all and row["requested_by"] != requester:
            continue
        if identifier is not None and row["scenario_id"] != identifier:
            continue
        if worker_run_id is not None and row["worker_run_id"] != worker_run_id:
            continue
        if not isinstance(store, SqlStore):
            # A late cancellation may race the final worker acknowledgment. Only
            # finished, uncancelled commands are visible outside recovery.
            pointer = store._pointer_for("worker:" + row["worker_run_id"])
            worker = (pointer[2] or {}) if pointer else {}
            statuses = ("running", "completed") if worker_run_id else ("completed",)
            if (
                worker.get("ScopeKey") != scope
                or worker.get("Kind") != "scenario"
                or worker.get("Role") != "app"
                or worker.get("Status") not in statuses
                or worker.get("CancellationPending") is not False
            ):
                continue
        if content_sha256(row["changes"]) != row["changes_sha"]:
            raise SqlError("SCENARIO_READBACK_FAILED")
        yield row


def read_scenarios(store, scope, requester, identifier, *, allow_all):
    """Return summaries only on the list path. The API masks economic fields on detail."""
    items = []
    for row in _rows(store, scope, requester, allow_all=allow_all, identifier=identifier):
        result = row["result"]
        item = {
            key: row[key]
            for key in (
                "scenario_id",
                "requested_by",
                "created_at",
                "changes_sha",
                "baseline_candidate_id",
                "scenario_candidate_id",
            )
        }
        item.update(
            status=result["status"],
            baseline_valid=result["baseline_valid"],
            scenario_valid=result["scenario_valid"],
            changes_summary=", ".join(c["type"] for c in row["changes"]),
        )
        if identifier is not None:
            item.update(changes=row["changes"], result=result)
        items.append(item)
        if len(items) == 100:
            break
    return items


def prior_result(store, run):
    return next(_rows(store, run.scope_key, run.requested_by, worker_run_id=run.run_id), None)


def save_result(store, run, row, at):
    """Insert only, keyed by the immutable request. Read back before acknowledging."""
    row = strict_loads(
        canonical_bytes(
            {
                **row,
                "requested_by": run.requested_by,
                "worker_run_id": run.run_id,
                "created_at": run.created_at,
            }
        )
    )
    if isinstance(store, SqlStore):
        table = store.resolve("focus.Scenario")
        status = "completed" if row["result"]["status"] == "COMPLETED" else "failed"
        values = (
            row["scenario_id"],
            row["base_snapshot_id"],
            row["scenario_snapshot_id"],
            run.run_id,
            run.requested_by,
            row["changes_sha"],
            bytearray(canonical_bytes(row["changes"])),
            status,
            row["baseline_candidate_id"],
            row["scenario_candidate_id"],
            bytearray(canonical_bytes(row["result"])),
            as_utc(run.created_at).replace(tzinfo=None).isoformat(timespec="microseconds"),
            as_utc(at).replace(tzinfo=None).isoformat(timespec="microseconds"),
        )
        with store.transaction() as cur:
            cur.execute(
                f"SELECT WorkerRunId FROM {table} WITH (UPDLOCK,HOLDLOCK) WHERE ScenarioId=%s",
                (row["scenario_id"],),
            )
            if cur.fetchone() is None:
                cur.execute(
                    f"""INSERT INTO {table}
                    (ScenarioId,BaseSnapshotId,ScenarioSnapshotId,WorkerRunId,RequestedBy,
                     ChangesSha,ChangesPayload,Status,BaselineCandidateId,ScenarioCandidateId,
                     ResultPayload,CreatedAtUtc,CompletedAtUtc)
                     VALUES ({",".join(["%s"] * len(values))})""",
                    values,
                )
    else:
        with store.transaction("scenario:" + run.scope_key) as state:
            state.setdefault("scenarios", {}).setdefault(row["scenario_id"], row)
    persisted = prior_result(store, run)
    if persisted != row:
        raise SqlError("SCENARIO_READBACK_FAILED")
    return persisted
