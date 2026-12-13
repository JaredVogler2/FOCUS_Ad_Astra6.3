"""Observation projections shared by the disposable SQL replica and fixture journal.

First ingestion belongs to the log, not to the hash of the source evidence.
Batch procedures return conflicting keys. For single-row record procedures, compare
hashes before calling and keep the goal locked through the version check and write.
"""

from __future__ import annotations

from dataclasses import fields, replace
from datetime import UTC, datetime

from focus.codec import canonical_bytes, decode_canonical, strict_loads
from focus.contracts.events import (
    ActualIntervalFact,
    AttendanceEvidenceFact,
    DefectEvidenceFact,
    DisruptionClaim,
    ExcusalDecision,
    GoalAmendmentFact,
    HoldingEvidenceFact,
    LifecycleEvent,
)
from focus.contracts.planning import FrozenGoal
from focus.contracts.sequence import SequenceViolation
from focus.data.fixture_store import FixtureStore
from focus.data.observation_store import EventBatch, ObservationHistory, _event_row, _stamp, _text
from focus.data.payloads import decode_base64
from focus.data.sql import SqlError, decode_payload, encode_payload
from focus.data.sql_store import SqlStore
from focus.ids import digest_id
from focus.money import display_decimal

# Table, key column and canonical wire type. Attendance and qualification changes
# are evidence-only events. They must never appear in a phase's lifecycle.
_TABLES = {
    "events": ("Event", "EventId", LifecycleEvent),
    "intervals": ("ActualInterval", "IntervalId", ActualIntervalFact),
    "defects": ("DefectEvidence", "EvidenceId", DefectEvidenceFact),
    "amendments": ("GoalAmendment", "AmendmentId", GoalAmendmentFact),
    "claims": ("DisruptionClaim", "ClaimId", DisruptionClaim),
    "decisions": ("ExcusalDecision", "DecisionId", ExcusalDecision),
    "violations": ("SequenceViolation", "ViolationId", SequenceViolation),
}
_EVIDENCE = {
    "attendance_evidence": ("attendance", AttendanceEvidenceFact),
    "holding_evidence": ("holdings", HoldingEvidenceFact),
}
_BATCHES = {
    "intervals": "AppendActualIntervals",
    "defects": "AppendDefectEvidence",
    "violations": "AppendSequenceViolations",
}
_AREA = {cls: area for area, (_, _, cls) in _TABLES.items()}
_AREA.update({cls: "events" for _, cls in _EVIDENCE.values()})


def _require(condition, code):
    if not condition:
        raise SqlError(code)


def _sql(store, name):
    return store.resolve("focus." + name)


def _args(scope):
    return (scope, bytearray(scope.encode("utf-16le")))


def _payload(fact):
    clock = "detected_at" if isinstance(fact, SequenceViolation) else "ingested_at"
    return encode_payload({f.name: getattr(fact, f.name) for f in fields(fact) if f.name != clock})


def _decode(cls, identity, raw, digest, stamp):
    body = dict(decode_payload(raw, digest))
    _require(body.get("id") == identity, "OBSERVATION_ID_MISMATCH")
    instant = datetime.fromisoformat(stamp).replace(tzinfo=UTC)
    body["detected_at" if cls is SequenceViolation else "ingested_at"] = instant
    # S04 event logs predate optional feed metadata. Only the exact old field
    # set is upgraded in memory; do not invent fields for a partial record.
    if cls is LifecycleEvent and "source_key" not in body:
        defaults = {
            f.name: f.default
            for f in fields(cls)
            if f.name
            in {
                "source_key",
                "segments",
                "verified_by",
                "directive_sha",
                "evidence_sha",
                "detail",
                "supersedes_key",
                "job",
            }
        }
        if set(body) == {f.name for f in fields(cls)} - defaults.keys():
            body.update(defaults)
    return decode_canonical(canonical_bytes(body), cls)


def _tables_for(select):
    for area in _TABLES:
        if area in select or (area == "events" and ("attendance" in select or "holdings" in select)):
            yield area


def _sql_history(store, scope, through, since, select, blockers):
    with store.transaction() as cur:
        for area in _tables_for(select):
            table, key, _ = _TABLES[area]
            clock = "DetectedAtUtc" if area == "violations" else "IngestedAtUtc"
            feed = "Feed" if area == "events" else "NULL"
            clause = " AND DedupeKey NOT LIKE 'commitment:%%'" if area == "events" else ""
            if area == "events":
                included = []
                if "events" in select:
                    included.append(
                        "(Feed IS NULL OR Feed NOT IN ('attendance_evidence','holding_evidence'))"
                    )
                if "attendance" in select:
                    included.append("Feed='attendance_evidence'")
                if "holdings" in select:
                    included.append("Feed='holding_evidence'")
                clause += " AND (" + " OR ".join(included) + ")"
            if blockers:
                clause += " AND Feed='reported_observations' AND EventType='REPORTED_BLOCKER' AND Origin='REPORTED'"
            if since:
                clause += f" AND {clock}>%s"
            args = (*_args(scope), through)
            cur.execute(
                f"SELECT {key},{feed},Payload,ContentSha,CONVERT(varchar(27),{clock},126) "
                f"FROM {_sql(store, table)} WHERE ScopeKey=%s AND CONVERT(varbinary(256),ScopeKey)=%s "
                f"AND {clock}<=%s" + clause,
                (*args, since) if since else args,
            )
            for row in cur:
                yield (area, *row)


def _fixture_history(doc, through, since, select, blockers):
    for area in _tables_for(select):
        for identity, row in doc.get(area, {}).items():
            if area == "events" and _EVIDENCE.get(row.get("feed"), ("events",))[0] not in select:
                continue
            if blockers and (row.get("feed"), row.get("event_type"), row.get("origin")) != (
                "reported_observations",
                "REPORTED_BLOCKER",
                "REPORTED",
            ):
                continue
            stamp = row["ingested_at_utc"]
            if stamp <= through and (not since or stamp > since):
                raw = decode_base64(row["payload_b64"], row["content_sha"], max_bytes=2**31 - 1)
                yield (
                    area,
                    row.get("event_id", identity),
                    row.get("feed"),
                    raw,
                    row["content_sha"],
                    stamp,
                )


def history(store, scope, as_of, *, after=None, select=None, blockers=False):
    _text(scope, 128)
    names = {f.name for f in fields(ObservationHistory)}
    select = names if select is None else frozenset(select)
    _require(select <= names, "INVALID_OBSERVATION_AREA")
    through = _stamp(as_of)
    since = _stamp(after) if after is not None else None
    if isinstance(store, SqlStore):
        rows = _sql_history(store, scope, through, since, select, blockers)
    else:
        rows = _fixture_history(store.get("observations:" + scope), through, since, select, blockers)
    data = {}
    for area, identity, feed, raw, sha, stamp in rows:
        _, _, cls = _TABLES[area]
        if area == "events" and feed in _EVIDENCE:
            area, cls = _EVIDENCE[feed]
        if area not in select:
            continue
        record = _decode(cls, identity, raw, sha, stamp)
        data.setdefault(area, []).append(record)
    return ObservationHistory(
        **{
            area: tuple(
                sorted(
                    group,
                    key=lambda fact: (
                        fact.detected_at if area == "violations" else fact.ingested_at,
                        fact.id,
                    ),
                )
            )
            for area, group in data.items()
        }
    )


def _evidence_row(scope, fact):
    attendance = isinstance(fact, AttendanceEvidenceFact)
    feed = "attendance_evidence" if attendance else "holding_evidence"
    key = f"{feed}:{fact.source_key}#"
    _text(key, 256, ascii_only=True)
    _require(fact.id == digest_id("EVT", (scope, key)), "EVENT_ID_MISMATCH")
    payload = _payload(fact)
    # No physical work, team or completion is inferred from a roster or cert.
    recorded = fact.recorded_at if attendance else fact.observed_at
    return {
        "event_id": fact.id,
        "dedupe_key": key,
        "feed": feed,
        "origin": "SOURCE",
        "event_type": feed.upper(),
        "person_id": fact.person.id,
        "verified": False,
        "effective_at_utc": _stamp(recorded if attendance else fact.effective_at),
        "recorded_at_utc": _stamp(recorded),
        "observed_at_utc": _stamp(fact.observed_at),
        "ingested_at_utc": _stamp(fact.ingested_at),
        "source_revision": "",
        "supersedes_event_id": None,
        "content_sha": payload.content_sha,
        "payload_b64": payload.payload_b64,
    }


def _batch_row(scope, fact):
    payload = _payload(fact)
    values = {"content_sha": payload.content_sha, "payload_b64": payload.payload_b64}
    if isinstance(fact, ActualIntervalFact):
        _text(fact.source_key, 160)
        _text(fact.source_revision, 64)
        _require(
            fact.id == digest_id("AIV", (scope, fact.source_key, fact.source_revision)),
            "INTERVAL_ID_MISMATCH",
        )
        values.update(
            interval_id=fact.id,
            source_key=fact.source_key,
            source_revision=fact.source_revision,
            phase_id=fact.work.id,
            person_id=fact.person.id,
            start_utc=_stamp(fact.start),
            end_utc=_stamp(fact.end),
            is_voided=fact.is_voided,
            ingested_at_utc=_stamp(fact.ingested_at),
        )
    elif isinstance(fact, DefectEvidenceFact):
        _require(fact.id == digest_id("DEF", (scope, fact.source_key)), "EVIDENCE_ID_MISMATCH")
        _text(fact.origin_team, 80)
        root = replace(fact.job, native_id=fact.root_soi).id if fact.root_soi else None
        values.update(
            evidence_id=fact.id,
            job_id=fact.job.id,
            root_job_id=root,
            rework_class=fact.rework_class,
            origin_team=fact.origin_team,
            evidence_ref=fact.evidence_sha,
            ingested_at_utc=_stamp(fact.ingested_at),
        )
    else:
        _require(
            fact.id == digest_id("SQV", (scope, fact.phase_id, fact.trigger_kind, fact.trigger_id)),
            "VIOLATION_ID_MISMATCH",
        )
        values.update(
            violation_id=fact.id,
            phase_id=fact.phase_id,
            effective_at_utc=_stamp(fact.effective_at),
            trigger_kind=fact.trigger_kind,
            trigger_source=fact.trigger_source,
            trigger_event_id=fact.trigger_event_id,
            trigger_interval_id=fact.trigger_interval_id,
            is_discretionary=fact.is_discretionary,
            classification=fact.classification,
            graph_snapshot_id=fact.graph_snapshot_id,
            detected_at_utc=_stamp(fact.detected_at),
        )
    return values


def _sql_batch(store, scope, area, facts, rows):
    with store.transaction() as cur:
        if area == "violations":
            # Foreign keys are global IDs. A cross-scope trigger or graph is never valid.
            for column, table, ids in (
                ("EventId", "Event", {f.trigger_event_id for f in facts} - {None}),
                ("IntervalId", "ActualInterval", {f.trigger_interval_id for f in facts} - {None}),
                ("SnapshotId", "Snapshot", {f.graph_snapshot_id for f in facts}),
            ):
                if ids:
                    source = (
                        f"JOIN {_sql(store, 'SourceRun')} s ON s.SourceRunId=t.SourceRunId"
                        if table == "Snapshot"
                        else ""
                    )
                    cur.execute(
                        f"SELECT COUNT_BIG(*) FROM {_sql(store, table)} t JOIN OPENJSON(%s) j "
                        f"ON t.{column}=j.value {source} WHERE ScopeKey=%s AND CONVERT(varbinary(256),ScopeKey)=%s",
                        (canonical_bytes(sorted(ids)).decode(), *_args(scope)),
                    )
                    _require(cur.fetchone() == (len(ids),), "ARTIFACT_LINEAGE_MISMATCH")
        if area == "intervals":
            cur.execute(
                f"SELECT TOP (1) 1 FROM {_sql(store, 'ActualInterval')} t WITH (UPDLOCK,HOLDLOCK) "
                "JOIN OPENJSON(%s) WITH (id varchar(80) '$.interval_id', k nvarchar(160) '$.source_key',"
                "r nvarchar(64) '$.source_revision') d ON d.k=t.SourceKey AND d.r=t.SourceRevision "
                "WHERE t.ScopeKey=%s AND (t.IntervalId<>d.id OR CONVERT(varbinary(256),t.ScopeKey)<>%s)",
                (canonical_bytes(rows).decode(), *_args(scope)),
            )
            _require(cur.fetchone() is None, "SCOPE_MISMATCH")
        cur.execute(
            f"EXEC {_sql(store, 'usp_' + _BATCHES[area])} %s,%s",
            (scope, canonical_bytes(rows).decode()),
        )
        offered, inserted, duplicates, count = cur.fetchone()
        conflicts = []
        if cur.nextset():
            for row in cur:
                identity = digest_id("AIV", (scope, row[0], row[1])) if area == "intervals" else row[0]
                conflicts.append((identity, *row[-2:]))
        _require(
            len(conflicts) == count and offered == inserted + duplicates + count == len(rows),
            "EVENT_COUNT_MISMATCH",
        )
        return EventBatch(offered, inserted, duplicates, tuple(sorted(conflicts)))


def _fixture_batch(store, scope, area, facts, rows):
    with store.transaction("observations:" + scope) as doc:
        if area == "violations":
            # The per-scope snapshot index is small and keeps this check
            # independent of the size of the original admitted graph.
            known = store.get("snapshot-index:" + scope).get("snapshots", {})
            for sid in {f.graph_snapshot_id for f in facts} - known.keys():
                # A crash after commit may have left the index incomplete.
                _require(
                    store.get("artifact:" + sid).get("scope") == scope, "ARTIFACT_LINEAGE_MISMATCH"
                )
            events = {row["event_id"] for row in doc.get("events", {}).values()}
            for f in facts:
                valid = f.trigger_id in (
                    events if f.trigger_source == "EVENT" else doc.get("intervals", {})
                )
                _require(valid, "ARTIFACT_LINEAGE_MISMATCH")
        entries = doc.setdefault(area, {})
        inserted = duplicates = 0
        conflicts = []
        for fact, row in zip(facts, rows, strict=True):
            if fact.id in entries:
                old = entries[fact.id]["content_sha"]
                if old == row["content_sha"]:
                    duplicates += 1
                else:
                    conflicts.append((fact.id, old, row["content_sha"]))
            else:
                entries[fact.id] = dict(
                    row, ingested_at_utc=row.get("ingested_at_utc", row.get("detected_at_utc"))
                )
                inserted += 1
    return EventBatch(len(facts), inserted, duplicates, tuple(sorted(conflicts)))


def append(repo, scope, facts, goal, expected_version):
    _text(scope, 128)
    facts = tuple(facts)
    if not facts:
        return EventBatch(0, 0, 0, ())
    cls = type(facts[0])
    _require(cls in _AREA and all(type(f) is cls for f in facts), "INVALID_OBSERVATION_TYPE")
    area = _AREA[cls]
    if expected_version is not None:
        _require(
            type(expected_version) is int
            and expected_version >= 0
            and len(facts) == 1
            and area in ("decisions", "amendments"),
            "VERSION_CONFLICT",
        )
    # A producer may repeat the same revision within one page. Let the first
    # occurrence enter the batch, then compare subsequent occurrences to the
    # canonical record which won that write.
    if len({f.id for f in facts}) != len(facts):
        first = {}
        repeated = []
        for fact in facts:
            if fact.id in first:
                repeated.append(fact)
            else:
                first[fact.id] = fact
        results = [append(repo, scope, first.values(), goal, None)]
        results.extend(append(repo, scope, (fact,), goal, None) for fact in repeated)
        return EventBatch(
            len(facts),
            sum(r.inserted for r in results),
            sum(r.duplicates for r in results),
            tuple(sorted(c for r in results for c in r.conflicts)),
        )
    if area == "events":
        if cls is LifecycleEvent:
            rows = [_event_row(scope, f"{f.feed}:{f.source_key}#{f.source_revision}", f) for f in facts]
        else:
            rows = [_evidence_row(scope, f) for f in facts]
        result = repo._append_event_rows(scope, rows)
        ids = {r["dedupe_key"]: r["event_id"] for r in rows}
        return result._replace(
            conflicts=tuple((ids[key], old, new) for key, old, new in result.conflicts)
        )
    if area in _BATCHES:
        rows = [_batch_row(scope, fact) for fact in facts]
        run = _sql_batch if isinstance(repo.store, SqlStore) else _fixture_batch
        return run(repo.store, scope, area, facts, rows)
    return _record(repo.store, scope, area, facts, goal, expected_version)


def _goals_fixture(store, scope, doc):
    state = store.get("publication:" + scope)
    plans = {e["plan_id"] for e in state.get("history", {}).get("EXECUTABLE", ())}

    def lookup(identity):
        data = state.get("goals", {}).get(identity) or doc.get("empty_goals", {}).get(identity)
        return decode_canonical(canonical_bytes(data), FrozenGoal) if data else None

    return lookup, plans


def _lock_goal(store, cur, scope, identity, supplied):
    # The goal row (or gap for an empty team-shift) serializes reviewer commands
    # with feed writes. Check its scope before examining version or prior values.
    cur.execute(
        f"SELECT ScopeKey,Payload FROM {_sql(store, 'FrozenGoal')} WITH (UPDLOCK,HOLDLOCK) WHERE GoalId=%s",
        (identity,),
    )
    row = cur.fetchone()
    if row:
        _require(row[0] == scope, "GOAL_NOT_FOUND")
        goal = decode_canonical(row[1], FrozenGoal)
        _require(goal.id == identity, "GOAL_NOT_FOUND")
    else:
        _require(
            supplied is not None and supplied.id == identity and not supplied.units, "GOAL_NOT_FOUND"
        )
        goal = supplied
    cur.execute(
        f"SELECT ScopeKey FROM {_sql(store, 'PlanHeadHistory')} "
        "WHERE PlanId=%s AND Purpose='EXECUTABLE' AND ScopeKey=%s",
        (goal.plan_id, scope),
    )
    _require(cur.fetchone() == (scope,), "PLAN_NOT_OF_RECORD")
    return goal


def _prior(store, tx, scope, area, fact):
    if isinstance(store, FixtureStore):
        return tx.get(area, {}).get(fact.id, {}).get("content_sha")
    table, key, _ = _TABLES[area]
    tx.execute(
        f"SELECT ScopeKey,ContentSha FROM {_sql(store, table)} WITH (UPDLOCK,HOLDLOCK) WHERE {key}=%s",
        (fact.id,),
    )
    row = tx.fetchone()
    if row is None:
        return None
    _require(row[0] == scope, "SCOPE_MISMATCH")
    return row[1]


def _related(store, tx, scope, area, identity):
    table, key, cls = _TABLES[area]
    if isinstance(store, FixtureStore):
        for rid, row in tx.get(area, {}).items():
            if row["goal_id"] == identity:
                sha = row["content_sha"]
                raw = decode_base64(row["payload_b64"], sha, max_bytes=2**31 - 1)
                yield _decode(cls, rid, raw, sha, row["ingested_at_utc"])
    else:
        tx.execute(
            f"SELECT {key},Payload,ContentSha,CONVERT(varchar(27),IngestedAtUtc,126) FROM {_sql(store, table)} "
            "WHERE ScopeKey=%s AND CONVERT(varbinary(256),ScopeKey)=%s AND GoalId=%s",
            (*_args(scope), identity),
        )
        for row in tx:
            yield _decode(cls, *row)


def _check_amendment(fact, goal, added):
    _require((fact.team, fact.shift_id) == (goal.team, goal.shift_id), "GOAL_NOT_FOUND")
    _require(fact.decision_at >= goal.window.start, "SHIFT_NOT_STARTED")
    _require(fact.decision_at < goal.window.end, "SHIFT_ENDED")
    _require(all(u.phase != fact.work for u in goal.units), "ALREADY_IN_GOAL")
    _require(all(a.work != fact.work for a in added), "ALREADY_AMENDED")
    unit = fact.unit
    _require(
        unit
        and unit.id == digest_id("UNIT", (goal.id, fact.work.id, "AMENDMENT"))
        and unit.phase == fact.work
        and unit.segment is None
        and unit.tier == "PLAN"
        and unit.tier_reason == "AMENDMENT"
        and unit.standard_person_minutes == fact.standard_person_minutes
        and display_decimal(fact.standard_person_minutes) > 0,
        "INVALID_AMENDMENT_UNIT",
    )
    _require(
        fact.feasibility_basis in ("ASSIGNED_IN_ACCEPTED_PLAN", "QUALIFIED_POOL_HEADROOM", "FEED"),
        "FEASIBILITY_REQUIRED",
    )
    _text(fact.work.job.native_id, 40, ascii_only=True)
    _text(fact.authority, 128)


def _check_claim(fact, goal, claims, origins):
    _require(fact.goal_team in (None, goal.team), "GOAL_NOT_FOUND")
    _require(fact.units and len(fact.units) == len(set(fact.units)), "CLAIM_UNITS_REQUIRED")
    _require(set(fact.units) <= origins.keys(), "UNIT_NOT_IN_GOAL")
    if fact.supersedes:
        _require(any(c.id == fact.supersedes for c in claims), "SUPERSEDED_CLAIM_NOT_FOUND")
        _require(not any(c.supersedes == fact.supersedes for c in claims), "CLAIM_NOT_EFFECTIVE")
    if fact.cause == "SAME_TEAM_PREDECESSOR":
        _require(fact.origin_team in (None, goal.team), "ORIGIN_TEAM_UNEVIDENCED")
    if fact.status == "SUBMITTED":
        if fact.cause in ("SAME_TEAM_PREDECESSOR", "DURATION_OVERRUN"):
            _require(len((fact.notes or "").strip()) >= 10, "NOTES_REQUIRED")
        else:
            _require(fact.evidence, "EVIDENCE_REQUIRED")
        if fact.cause == "CROSS_TEAM_PREDECESSOR":
            _require(fact.origin_team and fact.origin_team != goal.team, "ORIGIN_TEAM_UNEVIDENCED")
    for value, width in (
        (fact.reported_by, 128),
        (fact.origin_team, 80),
        (fact.executing_team, 80),
        (fact.notes, 2000),
    ):
        if value is not None:
            _text(value, width)


def _check_decision(fact, claims, decisions):
    by_id = {c.id: c for c in claims}
    _require(fact.claim_ids and set(fact.claim_ids) <= by_id.keys(), "CLAIMS_ACROSS_GOALS")
    superseded = {c.supersedes for c in claims}
    for key in fact.claim_ids:
        claim = by_id[key]
        _require(fact.authority != claim.reported_by, "SELF_REVIEW")
        _require(claim.status == "SUBMITTED" and key not in superseded, "CLAIM_NOT_EFFECTIVE")
        _require(
            (claim.cause == "PLAN_CHURN") == (fact.review_track == "PLAN_CHURN"),
            "PLAN_CHURN_SEPARATE_REVIEW",
        )
    _require(bool(fact.approved_units) == (fact.decision == "APPROVED"), "APPROVAL_UNITS_INVALID")
    _require(
        len(fact.unit_claims) == len(set(fact.approved_units))
        and {unit for unit, _ in fact.unit_claims} == set(fact.approved_units),
        "UNIT_NOT_IN_REVIEWED_CLAIMS",
    )
    for unit, key in fact.unit_claims:
        _require(key in fact.claim_ids and unit in by_id[key].units, "UNIT_NOT_IN_REVIEWED_CLAIMS")
        if by_id[key].cause in ("PLAN_CHURN", "SAME_TEAM_PREDECESSOR", "DURATION_OVERRUN"):
            _require(fact.is_exception, "EXCEPTION_NOT_FLAGGED")
    _require(not fact.is_exception or fact.decision == "APPROVED", "APPROVAL_UNITS_INVALID")
    _require(
        len((fact.reason or "").strip())
        >= (10 if fact.is_exception or fact.decision == "REJECTED" else 1),
        "REASON_REQUIRED",
    )
    _text(fact.reason, 2000)
    _text(fact.authority, 128)
    if fact.supersedes:
        _require(any(d.id == fact.supersedes for d in decisions), "SUPERSEDED_DECISION_NOT_FOUND")
        _require(
            not any(d.supersedes == fact.supersedes for d in decisions), "DECISION_ALREADY_SUPERSEDED"
        )


def _sql_record(store, cur, scope, fact, goal, origins, payload):
    common = (fact.id, scope, goal.id)
    at = _stamp(fact.ingested_at)
    body = (payload.content_sha, bytearray(payload.raw))
    if isinstance(fact, GoalAmendmentFact):
        proc = "usp_RecordAmendment"
        job = fact.work.job
        args = (
            *common,
            fact.unit.id,
            job.id,
            fact.work.id,
            job.line,
            job.native_id,
            fact.feasibility_basis,
            display_decimal(fact.standard_person_minutes),
            fact.feasibility_sha,
            fact.authority,
            _stamp(fact.decision_at),
            at,
            *body,
        )
        if not goal.units:
            _, day, number = goal.shift_id.rsplit(":", 2)
            args += (
                goal.plan_id,
                goal.team,
                goal.shift_id,
                day,
                int(number[1:]),
                _stamp(goal.window.start),
                _stamp(goal.window.end),
                _stamp(goal.ot_window.end) if goal.ot_window else None,
                goal.membership_sha,
                bytearray(canonical_bytes(goal)),
            )
    elif isinstance(fact, DisruptionClaim):
        proc = "usp_RecordClaim"
        units = [{"unit_id": uid, "origin": origins[uid]} for uid in fact.units]
        args = (
            *common,
            fact.cause,
            fact.status,
            fact.attribution,
            goal.team,
            fact.origin_team,
            fact.executing_team,
            fact.notes,
            len(fact.evidence),
            fact.reported_by,
            _stamp(fact.reported_at),
            at,
            fact.supersedes,
            *body,
            canonical_bytes(units).decode(),
        )
    else:
        proc = "usp_RecordExcusalDecision"
        units = [
            {"unit_id": uid, "claim_id": claim, "origin": origins[uid]}
            for uid, claim in fact.unit_claims
        ]
        args = (
            *common,
            fact.decision,
            fact.review_track,
            fact.authority,
            fact.authority_role,
            int(fact.is_exception),
            fact.reason,
            _stamp(fact.decided_at),
            at,
            fact.supersedes,
            *body,
            canonical_bytes(fact.claim_ids).decode(),
            canonical_bytes(units).decode(),
        )
    cur.execute(f"EXEC {_sql(store, proc)} " + ",".join(["%s"] * len(args)), args)
    _require(cur.fetchone()[0] == 0, "REVISION_CONTENT_CONFLICT")


def _record(store, scope, area, facts, supplied, expected_version):
    fixture = isinstance(store, FixtureStore)
    transaction = store.transaction("observations:" + scope) if fixture else store.transaction()
    inserted = duplicates = 0
    conflicts = []
    with transaction as tx:
        if fixture:
            lookup, plans = _goals_fixture(store, scope, tx)
        goals = {}
        related = {}
        unit_origins = {}
        for fact in facts:
            _require(
                fact.ingested_at is not None
                and (fact.observed_at is None or fact.observed_at <= fact.ingested_at),
                "CLOCK_ORDER",
            )
            if area == "amendments":
                expected_id = digest_id("AMD", (scope, fact.source_key))
            else:
                prefix = "CLM" if area == "claims" else "DEC"
                expected_id = digest_id(prefix, (scope, fact.source_key, fact.source_revision))
            _require(fact.source_key and fact.id == expected_id, "OBSERVATION_ID_MISMATCH")
            identity = fact.goal_id
            _require(identity and (supplied is None or supplied.id == identity), "GOAL_NOT_FOUND")
            if identity not in goals:
                if fixture:
                    goal = lookup(identity)
                    if goal is None:
                        _require(
                            area == "amendments" and supplied is not None and not supplied.units,
                            "GOAL_NOT_FOUND",
                        )
                        goal = supplied
                    _require(goal.plan_id in plans, "PLAN_NOT_OF_RECORD")
                else:
                    goal = _lock_goal(
                        store, tx, scope, identity, supplied if area == "amendments" else None
                    )
                goals[identity] = goal
            goal = goals[identity]
            payload = _payload(fact)
            old = _prior(store, tx, scope, area, fact)
            if old is not None:
                if old == payload.content_sha:
                    duplicates += 1
                else:
                    conflicts.append((fact.id, old, payload.content_sha))
                continue
            # Cache only this transaction's participating goals. The goal lock
            # fences all counts, supersession checks and membership projections.
            if identity not in related:
                related[identity] = {
                    group: list(_related(store, tx, scope, group, identity))
                    for group in (
                        ("amendments",)
                        if area == "amendments"
                        else ("amendments", "claims")
                        if area == "claims"
                        else ("amendments", "claims", "decisions")
                    )
                }
            groups = related[identity]
            if expected_version is not None:
                _require(len(groups[area]) == expected_version, "VERSION_CONFLICT")
            if identity not in unit_origins:
                origins = {unit.id: "ORIGINAL" for unit in goal.units}
                origins.update({a.unit.id: "AMENDMENT" for a in groups["amendments"]})
                unit_origins[identity] = origins
            origins = unit_origins[identity]
            if area == "amendments":
                _check_amendment(fact, goal, groups["amendments"])
            elif area == "claims":
                _check_claim(fact, goal, groups["claims"], origins)
            else:
                _check_decision(fact, groups["claims"], groups["decisions"])
            if fixture:
                if not goal.units:
                    tx.setdefault("empty_goals", {})[identity] = strict_loads(canonical_bytes(goal))
                tx.setdefault(area, {})[fact.id] = {
                    "goal_id": identity,
                    "ingested_at_utc": _stamp(fact.ingested_at),
                    "payload_b64": payload.payload_b64,
                    "content_sha": payload.content_sha,
                }
            else:
                _sql_record(store, tx, scope, fact, goal, origins, payload)
            groups[area].append(fact)
            inserted += 1
    return EventBatch(len(facts), inserted, duplicates, tuple(sorted(conflicts)))


def review_queue(store, scope, as_of):
    """The SQL view represents current review state. Historical reads replay only reviews."""
    if isinstance(store, SqlStore) and as_of is None:
        with store.transaction() as cur:
            cur.execute(
                f"SELECT c.ClaimId,c.Payload,c.ContentSha,CONVERT(varchar(27),c.IngestedAtUtc,126) "
                f"FROM {_sql(store, 'vClaimReviewQueue')} q JOIN {_sql(store, 'DisruptionClaim')} c "
                "ON c.ClaimId=q.ClaimId WHERE q.ScopeKey=%s AND CONVERT(varbinary(256),q.ScopeKey)=%s "
                "ORDER BY c.ReportedAtUtc,c.ClaimId",
                _args(scope),
            )
            return tuple(_decode(DisruptionClaim, *row) for row in cur)
    data = history(
        store, scope, as_of or datetime.max.replace(tzinfo=UTC), select=("claims", "decisions")
    )
    changed = {c.supersedes for c in data.claims}
    appealed = {d.supersedes for d in data.decisions}
    reviewed = {
        key
        for d in data.decisions
        if d.id not in appealed and d.decision in ("APPROVED", "REJECTED")
        for key in d.claim_ids
    }
    return tuple(
        sorted(
            (
                claim
                for claim in data.claims
                if claim.status == "SUBMITTED" and claim.id not in changed and claim.id not in reviewed
            ),
            key=lambda c: (c.reported_at, c.id),
        )
    )


def coverage(repo, scope):
    """Usability comes from the sealed producer receipt, not row count."""
    store = repo.store
    if isinstance(store, SqlStore):
        with store.transaction() as cur:
            cur.execute(
                f"SELECT Feed,Usable FROM {_sql(store, 'vObservationCoverage')} "
                "WHERE ScopeKey=%s AND CONVERT(varbinary(256),ScopeKey)=%s",
                _args(scope),
            )
            return dict(cur)
    current = repo.head(scope)
    return (
        {r.feed: r.complete and r.status in ("ROWS", "CERTIFIED_EMPTY") for r in current[1].receipts}
        if current
        else {}
    )


def _queue_sql(store, scope, as_of, limit, *, reports):
    """Count narrow keys, then fetch and verify at most one page of payloads."""
    args = _args(scope)
    exact = "c.ScopeKey=%s AND CONVERT(varbinary(256),c.ScopeKey)=%s"
    if reports:
        table, key, cls = _TABLES["events"]
        eligible = (
            f"SELECT c.EventId AS Id,c.IngestedAtUtc AS SortAt FROM {_sql(store, table)} c "
            f"WHERE {exact} AND c.Feed='reported_observations' AND c.EventType='REPORTED_BLOCKER' "
            "AND c.Origin='REPORTED' AND c.Verified=0 AND c.IngestedAtUtc<=%s"
        )
        args += (_stamp(as_of),)
        order = "SortAt DESC,Id DESC"
    else:
        table, key, cls = _TABLES["claims"]
        order = "SortAt,Id"
        if as_of is None:
            eligible = (
                f"SELECT c.ClaimId AS Id,c.ReportedAtUtc AS SortAt FROM {_sql(store, 'vClaimReviewQueue')} c "
                f"WHERE {exact}"
            )
        else:
            # The current view does not answer historical queries. A late
            # withdrawal or appeal cannot change an earlier queue.
            decisions = _sql(store, "ExcusalDecision")
            claims = _sql(store, table)
            links = _sql(store, "DecisionClaim")
            eligible = f"""
                SELECT c.ClaimId AS Id,c.ReportedAtUtc AS SortAt FROM {claims} c
                WHERE {exact} AND c.Status='SUBMITTED' AND c.IngestedAtUtc<=%s
                AND NOT EXISTS (SELECT 1 FROM {claims} r
                    WHERE r.SupersedesClaimId=c.ClaimId AND r.IngestedAtUtc<=%s)
                AND NOT EXISTS (SELECT 1 FROM {links} l
                    JOIN {decisions} d ON d.DecisionId=l.DecisionId
                    WHERE l.ClaimId=c.ClaimId AND d.IngestedAtUtc<=%s
                      AND d.Decision IN ('APPROVED','REJECTED')
                      AND NOT EXISTS (SELECT 1 FROM {decisions} a
                        WHERE a.SupersedesDecisionId=d.DecisionId AND a.IngestedAtUtc<=%s))
            """
            args += (_stamp(as_of),) * 4
    with store.transaction() as cur:
        cur.execute(
            f"""
            WITH eligible AS ({eligible}), selected AS (
                SELECT TOP (%s) Id,SortAt,COUNT_BIG(*) OVER () AS Found
                FROM eligible ORDER BY {order}
            )
            SELECT q.Id,t.Payload,t.ContentSha,CONVERT(varchar(27),t.IngestedAtUtc,126),q.Found
            FROM selected q JOIN {_sql(store, table)} t ON t.{key}=q.Id
            ORDER BY {order}
        """,
            (*args, limit),
        )
        rows = cur.fetchall()
    items = tuple(_decode(cls, *row[:4]) for row in rows)
    return (items[::-1] if reports else items), (rows[0][4] if rows else 0)


def queue_page(repo, scope, as_of, limit, *, reports):
    _text(scope, 128)
    _require(type(limit) is int and 1 <= limit <= 500, "INVALID_LIMIT")
    if isinstance(repo.store, SqlStore):
        return _queue_sql(repo.store, scope, as_of, limit, reports=reports)
    if reports:
        rows = repo.reports(scope, as_of)
        return rows[-limit:], len(rows)
    rows = repo.review_queue(scope, as_of)
    return rows[:limit], len(rows)
