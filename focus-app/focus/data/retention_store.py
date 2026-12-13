"""Scoped retention receipts and fixture equivalents of the four purge procedures."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from focus.codec import Record, canonical_bytes, decode_canonical, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError
from focus.ids import digest_id, require_id

_DETAIL = ("PlanCrewMember", "PlanAssignment", "PlanDuty", "PlanJobDisposition")


@dataclass(frozen=True, slots=True)
class PurgeReceipt(Record):
    id: str
    kind: str
    procedure: str
    applied: bool
    policy_id: str
    cutoff_utc: datetime
    eligible: int
    deleted: int
    started_at: datetime
    finished_at: datetime
    details: Mapping[str, object]

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.id, "RET")
        require_id(self.policy_id, "POL")
        if (
            not 0 <= self.deleted <= self.eligible
            or (not self.applied and self.deleted)
            or self.finished_at < self.started_at
        ):
            raise SqlError("INVALID_RETENTION_RECEIPT")


def _stamp(raw):
    instant = datetime.fromisoformat(raw)
    return instant if instant.tzinfo else instant.replace(tzinfo=UTC)


def _plans(doc, cutoff, now, grace, apply):
    protected = {h["plan_id"] for h in doc.get("heads", {}).values()}
    protected.update(
        h["previous_plan_id"]
        for rows in doc.get("history", {}).values()
        for h in rows
        if _stamp(h["finalized_at"]) > now - timedelta(minutes=grace)
    )
    eligible = count = 0
    for key, model in doc.get("models", {}).items():
        plan = doc["plans"][key]
        if (
            key in protected
            or _stamp(plan["accepted_at"]) >= cutoff
            or model["manifest"].get("purged_at")
        ):
            continue
        count += 1
        eligible += sum(len(model["rows"].get(name, ())) for name in _DETAIL)
        if apply:
            for name in _DETAIL:
                model["rows"][name] = []
            model["manifest"]["purged_at"] = now.isoformat()
    return eligible, {"plans": count, "rebuild_from": "focus.PlanStage.PayloadGzip"}


def _snapshots(store, scope, index, cutoff, now, apply, identifier):
    count = eligible = 0
    with (
        store.transaction("source-head:" + scope) as head,
        store.transaction("publication:" + scope) as state,
    ):
        current = {item["plan_id"] for item in state.get("heads", {}).values()}
        protected = set()
        for key, plan in state.get("plans", {}).items():
            if key in current or _stamp(plan["accepted_at"]) >= now - timedelta(days=30):
                protected.add(state["stages"][plan["stage_id"]]["source"])
        protected.add(head.get("head", {}).get("run_id"))
        for sid, row in index.get("snapshots", {}).items():
            if row["source"] in protected or _stamp(row["created"]) >= cutoff:
                continue
            require_id(sid, "SNP")
            # The marker and the projection change share one immutable revision.
            # A retry after a crash reuses its counts, even before the overall receipt.
            with store.transaction("artifact:" + sid) as data:
                if (
                    data.get("scope") != scope
                    or data["fields"]["SourceRunId"] != row["source"]
                    or data["fields"]["Namespace"] != "FIXTURE"
                ):
                    raise SqlError("RETENTION_SCOPE_REQUIRED")
                prior = data.get("retention", {})
                if prior and prior["id"] != identifier:
                    continue
                count += 1
                rows = (
                    prior["deleted"] if prior else sum(len(values) for values in data["rows"].values())
                )
                eligible += rows
                if apply:
                    data["retention"] = {"id": identifier, "deleted": rows}
                    data["rows"] = {}
    return eligible, {"snapshots": count, "rebuild_from": "focus.Snapshot.PayloadGzip"}


def _evidence(doc, now, apply):
    referenced = set()
    keep = set()
    for ident, row in doc.get("evaluations", {}).items():
        value = row["value"]
        sha = value["evidence_sha"]
        referenced.add(sha)
        if value["kind"] != "GOAL":
            continue
        if not doc.get("jobs", {}).get(ident):
            keep.add(sha)
            continue
        if "series_key" in value:
            current = doc.get("evaluation_heads", {}).get(value["series_key"], [0, None])[1]
            key = canonical_bytes((value["team"], value["shift_id"])).decode()
            if doc.get("shifts", {}).get(key, {}).get("evaluation_id") != current or not doc.get(
                "jobs", {}
            ).get(current):
                keep.add(sha)
    evidence = doc.get("evidence", {})
    present = referenced & evidence.keys()
    due = {sha for sha in present if _stamp(evidence[sha]["purge_after"]) <= now}
    expired = due - keep
    if apply:
        for sha in expired:
            del evidence[sha]
    return len(expired), {
        "surface": "DETAILS_EXPIRED",
        "without_job_outcomes": len(keep & due),
        "retention_window": len(present - due),
        "shared_scope": 0,
    }


def _twins(doc, cutoff, apply):
    cells = doc.get("cells", {})
    expired = [key for key, row in cells.items() if _stamp(row["built_at"]) < cutoff]
    keep = {row["twin_key"] for row in cells.values() if _stamp(row["built_at"]) >= cutoff}
    builds = doc.get("builds", {})
    empty = [k for k, row in builds.items() if _stamp(row["built_at"]) < cutoff and k not in keep]
    if apply:
        for key in expired:
            del cells[key]
        for key in empty:
            del builds[key]
    return len(expired) + len(empty), {
        "table": "focus.TwinCell",
        "builds": len(empty),
        "cells": len(expired),
    }


def _fixture(store, scope, identifier, policy, kind, proc, days, grace, apply, now):
    slot = {
        "PurgePlanReadModel": "publication:",
        "PurgeSnapshotProjections": "snapshot-index:",
        "PurgeTwinCells": "twin:",
        "PurgeEvaluationEvidence": "history:",
    }[proc]
    with store.transaction(slot + scope) as doc:
        receipts = doc.setdefault("retention_receipts", {})
        if identifier in receipts:
            return decode_canonical(canonical_bytes(receipts[identifier]), PurgeReceipt)
        cutoff = now - timedelta(days=days or 0)
        if proc == "PurgePlanReadModel":
            eligible, details = _plans(doc, cutoff, now, grace, apply)
        elif proc == "PurgeSnapshotProjections":
            eligible, details = _snapshots(store, scope, doc, cutoff, now, apply, identifier)
        elif proc == "PurgeTwinCells":
            eligible, details = _twins(doc, cutoff, apply)
        else:
            eligible, details = _evidence(doc, now, apply)
        receipt = PurgeReceipt(
            identifier,
            kind,
            proc,
            apply,
            policy,
            cutoff,
            eligible,
            eligible if apply else 0,
            now,
            now,
            details,
        )
        receipts[identifier] = strict_loads(canonical_bytes(receipt))
        return receipt


def purge(store, scope, policy, kind, procedure, days, grace, apply, now, key):
    identifier = digest_id("RET", (scope, policy, kind, procedure, days, grace, apply, key))
    if isinstance(store, FixtureStore):
        return _fixture(store, scope, identifier, policy, kind, procedure, days, grace, apply, now)
    # The role cannot select or write the retention ledger. The procedure returns
    # the committed row (or the original receipt for this exact request) itself.
    proc = store.resolve("focus.usp_" + procedure)
    args = [identifier, policy]
    if days is not None:
        args.append(days)
    if grace is not None:
        args.append(grace)
    args.extend([int(apply), "focus-retention"])
    binds = ",".join(["%s"] * len(args))
    with store.transaction() as cur:
        cur.execute(
            f"DECLARE @deleted bigint; EXEC {proc} {binds},@deleted OUTPUT,%s,'FIXTURE'", (*args, scope)
        )
        row = cur.fetchone()
        if not row or row[:4] != (identifier, kind, apply, policy):
            raise SqlError("INVALID_RETENTION_RECEIPT")
        return PurgeReceipt(
            identifier,
            kind,
            procedure,
            apply,
            policy,
            row[4].replace(tzinfo=UTC),
            row[5],
            row[6],
            row[7].replace(tzinfo=UTC),
            row[8].replace(tzinfo=UTC),
            strict_loads(row[9]),
        )
