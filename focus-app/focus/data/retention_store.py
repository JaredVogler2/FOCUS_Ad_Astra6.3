"""Scoped retention receipts and fixture equivalents of the purge procedures."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from focus.codec import Record, canonical_bytes, decode_canonical, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.ids import digest_id, require_id
from focus.timebase import as_utc

_DETAIL = ("PlanCrewMember", "PlanAssignment", "PlanDuty", "PlanJobDisposition")
_GRIDIRON = {
    "PurgePlayerEvidence": (
        "GRIDIRON_PLAYER_EVIDENCE",
        30,
        "EVIDENCE",
        (
            "PlayerPositionFit",
            "PlayerAttribute",
            "MeasureReceipt",
            "PlayerRating",
        ),
    ),
    "PurgeGameReplays": ("GRIDIRON_REPLAY", 90, "REPLAYS", ("Play",)),
}
_RETENTION_ACTOR = sha256(b"focus-retention").hexdigest()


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


def _gridiron(doc, scope, identifier, proc, days, policy_id, cutoff, now, apply):
    """Match the SQL joins within one fixture transaction. No orphan row is a purge target."""
    _, _, entity, tables = _GRIDIRON[proc]
    leagues = {
        key
        for key, row in doc.get("League", {}).items()
        if row["scope"] == scope and row["mode"] == "FIXTURE"
    }
    seasons = {
        key
        for key, row in doc.get("Season", {}).items()
        if row["league_id"] in leagues
        and (proc != "PurgeGameReplays" or row.get("closed_at_utc") is not None)
    }
    if proc == "PurgeGameReplays":
        bridge, source, parent, target = "Fixture", "GameResult", "fixture_id", "game_result_id"
    else:
        bridge, source, parent, target = "Week", "RatingRun", "week_id", "rating_run_id"
    parents = {key for key, row in doc.get(bridge, {}).items() if row["season_id"] in seasons}
    expired = {
        key
        for key, row in doc.get(source, {}).items()
        if row[parent] in parents and _stamp(row["created_at_utc"]) < cutoff
    }
    counts = {}
    for table in tables:
        rows = doc.get(table, {})
        eligible = [
            key
            for key, row in rows.items()
            if row[target] in expired and (table != "MeasureReceipt" or row["subject_kind"] == "PLAYER")
        ]
        counts[table] = sum(_group_count(rows[key]) for key in eligible)
        if apply:
            for key in eligible:
                del rows[key]
    total = sum(counts.values())
    event = entity + ("_PURGED" if apply else "_PREVIEW")
    # Match SQL Server style 126 for datetime2(6), including whole seconds.
    stamp = now.replace(tzinfo=None).isoformat()
    audit_id = "GAU-" + sha256(f"{event}|{identifier}|{stamp}|{days}".encode("utf-16-le")).hexdigest()
    audits = doc.setdefault("Audit", {})
    if audit_id in audits:
        raise SqlError("INVALID_RETENTION_RECEIPT")
    audits[audit_id] = {
        "scope_key": scope,
        "event_kind": event,
        "actor_subject_hash": _RETENTION_ACTOR,
        "entity_kind": "Retention",
        "entity_id": identifier,
        "request_id": identifier,
        "reason_code": f"ROWS={total if apply else 0}",
        "created_at_utc": now.isoformat(),
    }
    return total, {"gridiron_policy_id": policy_id, "keep_days": days, **counts}


def _checked(receipt, identifier, kind, proc, apply, policy, gridiron_policy_id, days):
    if (receipt.id, receipt.kind, receipt.procedure, receipt.applied, receipt.policy_id) != (
        identifier,
        kind,
        proc,
        apply,
        policy,
    ):
        raise SqlError("INVALID_RETENTION_RECEIPT")
    if proc in _GRIDIRON:
        counts = [receipt.details.get(name) for name in _GRIDIRON[proc][3]]
        if (
            receipt.details.get("gridiron_policy_id") != gridiron_policy_id
            or receipt.details.get("keep_days") != days
            or any(type(n) is not int or n < 0 for n in counts)
            or sum(counts) != receipt.eligible
            or (apply and receipt.deleted != receipt.eligible)
        ):
            raise SqlError("INVALID_RETENTION_RECEIPT")
    return receipt


def _fixture(store, scope, identifier, policy, kind, proc, days, grace, apply, now, gridiron_policy_id):
    slot = {
        "PurgePlanReadModel": "publication:",
        "PurgeSnapshotProjections": "snapshot-index:",
        "PurgeTwinCells": "twin:",
        "PurgeEvaluationEvidence": "history:",
        "PurgePlayerEvidence": "gridiron:",
        "PurgeGameReplays": "gridiron:",
    }[proc]
    with store.transaction(slot + scope) as doc:
        receipts = doc.setdefault("retention_receipts", {})
        if identifier in receipts:
            prior = decode_canonical(canonical_bytes(receipts[identifier]), PurgeReceipt)
            return _checked(prior, identifier, kind, proc, apply, policy, gridiron_policy_id, days)
        cutoff = now - timedelta(days=days or 0)
        if proc == "PurgePlanReadModel":
            eligible, details = _plans(doc, cutoff, now, grace, apply)
        elif proc == "PurgeSnapshotProjections":
            eligible, details = _snapshots(store, scope, doc, cutoff, now, apply, identifier)
        elif proc == "PurgeTwinCells":
            eligible, details = _twins(doc, cutoff, apply)
        elif proc in _GRIDIRON:
            eligible, details = _gridiron(
                doc, scope, identifier, proc, days, gridiron_policy_id, cutoff, now, apply
            )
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


def purge(
    store, scope, policy, kind, procedure, days, grace, apply, now, key, *, gridiron_policy_id=None
):
    gridiron = procedure in _GRIDIRON
    if gridiron:
        expected, minimum, _, _ = _GRIDIRON[procedure]
        if (
            kind != expected
            or type(days) is not int
            or days < minimum
            or type(apply) is not bool
            or grace is not None
        ):
            raise SqlError("INVALID_RETENTION_REQUEST")
        require_id(gridiron_policy_id, "GPO")
        key = (key, gridiron_policy_id)
    elif gridiron_policy_id is not None:
        raise SqlError("INVALID_RETENTION_REQUEST")
    # Preserve earlier procedure identities exactly across upgrades.
    identifier = digest_id("RET", (scope, policy, kind, procedure, days, grace, apply, key))
    if isinstance(store, FixtureStore):
        return _fixture(
            store,
            scope,
            identifier,
            policy,
            kind,
            procedure,
            days,
            grace,
            apply,
            now,
            gridiron_policy_id,
        )
    # The role cannot select or write the retention ledger. The procedure returns
    # the committed row (or the original receipt for this exact request) itself.
    proc = store.resolve(("gridiron.usp_" if gridiron else "focus.usp_") + procedure)
    args = [identifier, policy]
    if days is not None:
        args.append(days)
    if grace is not None:
        args.append(grace)
    args.extend([int(apply), "focus-retention"])
    if gridiron:
        args.extend([now.replace(tzinfo=None).isoformat(timespec="microseconds"), _RETENTION_ACTOR])
    binds = ",".join(["%s"] * len(args))
    output_type = "int" if gridiron else "bigint"
    suffix = ",%s" if gridiron else ""
    tail = (scope, gridiron_policy_id) if gridiron else (scope,)
    with store.transaction() as cur:
        cur.execute(
            f"DECLARE @deleted {output_type}; EXEC {proc} {binds},@deleted OUTPUT,%s,'FIXTURE'{suffix}",
            (*args, *tail),
        )
        row = cur.fetchone()
        if not row or row[:4] != (identifier, kind, apply, policy):
            raise SqlError("INVALID_RETENTION_RECEIPT")
        receipt = PurgeReceipt(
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
        return _checked(receipt, identifier, kind, procedure, apply, policy, gridiron_policy_id, days)


def _group_count(record):
    # A fixture can hold many SQL rows in a compressed group sharing one purge key.
    n = record.get("count", 1)
    if type(n) is not int or n < 1:
        raise SqlError("INVALID_RETENTION_RECEIPT")
    return n


def _erase_fixture(state, scope, pid, request_id, now, actor):
    player = state.get("Player", {}).get(pid)
    league = state.get("League", {}).get(player["league_id"]) if player else None
    if not league or player["id"] != pid or league["scope"] != scope or league["mode"] != "FIXTURE":
        raise SqlError("GRIDIRON_PLAYER_UNKNOWN", 52044)
    if player["kind"] == "AVATAR":
        raise SqlError("GRIDIRON_ERASE_AVATAR", 52045)
    if player["kind"] != "SYNTHETIC_PERSON":
        raise SqlError("DISPOSABLE_REPLICA_REQUIRED")
    event = "EVIDENCE_ERASED"
    audit_id = "GAU-" + sha256(f"{event}|{pid}|{request_id}".encode("utf-16-le")).hexdigest()
    audits = state.setdefault("Audit", {})
    if audit_id in audits:
        raise SqlError("GRIDIRON_ERASE_REQUEST_CONFLICT")
    erased = 0
    for table in _GRIDIRON["PurgePlayerEvidence"][3]:
        records = state.get(table, {})
        for key in tuple(records):
            row = records[key]
            if table == "MeasureReceipt":
                if row["subject_kind"] != "PLAYER" or row["subject_id"] != pid:
                    continue
            elif row["player_id"] != pid:
                continue
            erased += _group_count(row)
            del records[key]
    audits[audit_id] = {
        "scope_key": scope,
        "event_kind": event,
        "actor_subject_hash": actor,
        "entity_kind": "Player",
        "entity_id": pid,
        "request_id": request_id,
        "reason_code": f"ROWS={erased}",
        "created_at_utc": now.isoformat(),
    }
    return erased


def erase_player_evidence(services, player_id, request_id, *, now, actor_subject_hash=None):
    """Single synthetic person only. Football rows and the pseudonymous player survive.

    Server authority is the retention procedure. It takes a database-global PlayerId,
    resolves the scope itself and audits there. No read grants or direct DML are required.
    The file backend removes rows from the current snapshot of a synthetic test store.
    """
    cfg = services.settings
    if cfg.role != "retention":
        raise SqlError("RETENTION_ROLE_REQUIRED")
    scope = cfg.scope_key
    if (
        not scope
        or scope.strip() != scope
        or scope == "*"
        or "\x00" in scope
        or len(scope.encode("utf-16-le")) > 256
    ):
        raise SqlError("RETENTION_SCOPE_REQUIRED")
    now = as_utc(now)
    actor = _RETENTION_ACTOR if actor_subject_hash is None else actor_subject_hash
    if (
        type(player_id) is not str
        or not re.fullmatch("GPL-[0-9a-f]{64}", player_id)
        or type(request_id) is not str
        or not re.fullmatch("[A-Za-z0-9_.:-]{1,80}", request_id)
        or type(actor) is not str
        or not re.fullmatch("[0-9a-f]{64}", actor)
    ):
        raise SqlError("INVALID_RETENTION_REQUEST")
    store = services.repositories.plans.store
    if isinstance(store, FixtureStore):
        if cfg.mode != "fixture" or cfg.sql_configured:
            raise SqlError("DISPOSABLE_REPLICA_REQUIRED")
        with store.transaction("gridiron:" + scope) as state:
            return _erase_fixture(state, scope, player_id, request_id, now, actor)
    if not isinstance(store, SqlStore) or not store.factory.settings.sql_configured:
        raise SqlError("REPOSITORY_UNAVAILABLE")
    for settings in (cfg, store.factory.settings):
        if (
            settings.mode != "fixture"
            or settings.sql_configured
            and (settings.sql_host, settings.sql_port, settings.sql_database)
            != ("127.0.0.1", 16393, "FOCUS_VERIFY")
        ):
            raise SqlError("DISPOSABLE_REPLICA_REQUIRED")
    proc = store.resolve("gridiron.usp_ErasePlayerEvidence")
    try:
        with store.transaction() as cur:
            cur.execute(
                f"DECLARE @n int; EXEC {proc} %s,%s,%s,%s,@n OUTPUT; SELECT @n;",
                (
                    player_id,
                    now.replace(tzinfo=None).isoformat(timespec="microseconds"),
                    actor,
                    request_id,
                ),
            )
            row = cur.fetchone()
            if not row or type(row[0]) is not int or row[0] < 0:
                raise SqlError("INVALID_RETENTION_RECEIPT")
            return row[0]
    except SqlError as exc:
        if exc.number in (2601, 2627):
            raise SqlError("GRIDIRON_ERASE_REQUEST_CONFLICT", exc.number) from None
        raise
