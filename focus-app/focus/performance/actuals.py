"""Read a single observation cut. Normalize without deciding credit or granting relief."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from typing import get_args

from focus.codec import canonical_chunks, content_sha256, strict_loads
from focus.contracts.events import (
    ActualIntervalFact,
    AttendanceEvidenceFact,
    ClaimFact,
    DecisionFact,
    DefectEvidenceFact,
    FeedReceipt,
    GoalAmendmentFact,
    HoldingEvidenceFact,
    LifecycleEvent,
    ObservationRun,
    WorkRef,
)
from focus.data.datasets import _Invalid, _producer
from focus.data.registry import REGISTRY
from focus.data.sourcetime import parse_datetime
from focus.data.sql import (
    SqlError,
    fetch_batches,
    landing_snapshot_transaction,
    open_source_query,
    revision_sort_key,
    sql_error,
)
from focus.data.sql_store import SqlStore
from focus.ids import JobKey, PersonKey, PhaseKey, PhaseKind, digest_id
from focus.timebase import as_utc


@dataclass(frozen=True, slots=True)
class FeedSpec:
    name: str

    @property
    def columns(self) -> tuple[str, ...]:
        return REGISTRY[self.name].projection

    @property
    def required(self) -> bool:
        return REGISTRY[self.name].required_for_evaluation


# Amendments must precede claims, and claims must precede reviews.
FEEDS = tuple(
    FeedSpec(name)
    for name in (
        "lifecycle_events",
        "actual_intervals",
        "defect_evidence",
        "attendance_evidence",
        "holding_evidence",
        "goal_amendments",
        "disruption_claims",
        "excusal_decisions",
    )
)
_BY_NAME = {s.name: s for s in FEEDS}


def _spec(feed):
    return _BY_NAME[feed if isinstance(feed, str) else feed.name]


@dataclass(frozen=True, slots=True)
class FeedBatch:
    receipt: FeedReceipt
    rows: tuple[dict, ...]

    @property
    def feed(self):
        return self.receipt.feed


@dataclass(frozen=True, slots=True)
class NormalizationContext:
    scope: str
    site: str
    program: str
    as_of: datetime
    namespace: str = "fixture-demo"
    phases: Mapping[tuple[int, str, str, int], PhaseKey | None] | None = None
    event_ids: Mapping[str, str] | None = None


class ObservationError(ValueError):
    """Only a bounded reason code crosses the quarantine boundary, never a row value."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _require(ok, code):
    if not ok:
        raise ObservationError(code)


def _instant(value):
    _require(value is not None, "FIELD_REQUIRED")
    if isinstance(value, str):
        _require("T" in value, "BAD_DATETIME")
    try:
        stamp = parse_datetime(value)
        if stamp.tzinfo is None:
            if isinstance(value, datetime):
                return stamp.replace(tzinfo=UTC)  # Only SQL ...Utc columns yield driver datetimes.
            raise ObservationError("NAIVE_DATETIME")
        return as_utc(stamp)
    except ObservationError:
        raise
    except (TypeError, ValueError, OverflowError):
        raise ObservationError("BAD_DATETIME") from None


def source_identity(feed, row):
    """Safe quarantine identity even if an invalid or overlong key cannot be inserted."""
    spec = REGISTRY[_spec(feed).name]
    key = row.get(spec.key_columns[0])
    rev = row.get(spec.revision_key) if spec.revision_key else ""
    if (
        type(key) is not str
        or not key.strip()
        or "\0" in key
        or len(key.encode("utf-16-le")) > 256
        or type(rev) is not str
        or "\0" in rev
        or len(rev.encode("utf-16-le")) > 128
    ):
        return ("invalid:" + content_sha256(row), "")
    return key, rev


def _failure(feed, code, *, status="FAILED"):
    return FeedBatch(
        FeedReceipt(feed.name, status, False, 0, 0, 0, 0, None, content_sha256(()), code), ()
    )


def _batch(feed, as_of, receipt, rows, *, fixture):
    """Apply visibility before competing revisions. Malformed absent clocks remain row issues."""
    _require(receipt.get("complete") is True, "RECEIPT_INCOMPLETE")
    empty = receipt.get("certified_empty")
    _require(type(empty) is bool, "DATASET_INVALID")
    watermark = receipt.get("covered_through_utc")
    covered = min(_instant(watermark), as_of) if watermark is not None else None
    visible = []
    revisions = {}
    spec = REGISTRY[feed.name]
    fields = frozenset(feed.columns)
    for row in rows:
        _require(isinstance(row, dict) and row.keys() <= fields, "SCHEMA_DRIFT")
        observed = row.get("OBSERVED_AT_UTC")
        if observed is not None and _instant(observed) > as_of:
            continue
        # SQL already applies the partition and cutoff at the source.
        if fixture and spec.revision_key and observed is not None:
            key, revision = source_identity(feed, row)
            if revision:
                order = revision_sort_key(revision)
                if key not in revisions or revisions[key][0] < order:
                    revisions[key] = (order, [row])
                elif revisions[key][0] == order:
                    revisions[key][1].append(row)
                continue
        visible.append(row)
    for _, latest in revisions.values():
        visible.extend(latest)
    revisions.clear()
    # Preserve voided intervals as history. They retract the effective interval and
    # any resulting charge, but do not erase detection evidence.
    visible.sort(key=lambda row: source_identity(feed, row))
    certified = empty or (bool(rows) if fixture else covered == as_of)
    status = "ROWS" if visible else "CERTIFIED_EMPTY" if certified else "EMPTY_UNCERTIFIED"
    # Avoid a second document-sized allocation when hashing many visible revisions.
    digest = sha256()
    for chunk in canonical_chunks(visible):
        digest.update(chunk)
    return FeedBatch(
        FeedReceipt(feed.name, status, True, len(visible), 0, 0, 0, covered, digest.hexdigest()),
        tuple(visible),
    )


class FixtureObservationReader:
    def __init__(self, directory):
        self.directory = Path(directory)

    def read(self, feed, as_of):
        spec = _spec(feed)
        path = self.directory / (spec.name + ".json")
        try:
            _require(not path.is_symlink() and not self.directory.is_symlink(), "DATASET_INVALID")
            doc = strict_loads(path.read_bytes())
            _require(
                isinstance(doc, dict)
                and doc.get("dataset") == spec.name
                and type(doc.get("schema_version")) is int
                and doc["schema_version"] == 1
                and isinstance(doc.get("rows"), list),
                "DATASET_INVALID",
            )
            _require(doc.get("columns") == list(spec.columns), "SCHEMA_DRIFT")
            receipt = doc.get("receipt")
            _require(
                isinstance(receipt, dict)
                and receipt.get("dataset") == spec.name
                and receipt.get("row_clock_column") is None,
                "DATASET_INVALID",
            )
            _require(not (receipt.get("certified_empty") and doc["rows"]), "DATASET_INVALID")
            return _batch(spec, as_utc(as_of), receipt, doc["rows"], fixture=True)
        except FileNotFoundError:
            return _failure(spec, "DATASET_MISSING")
        except ObservationError as exc:
            return _failure(spec, exc.code)
        except (OSError, TypeError, ValueError):
            return _failure(spec, "DATASET_INVALID")

    def read_all(self, as_of):
        return tuple(self.read(feed, as_of) for feed in FEEDS)


class NotProbedObservationReader:
    """Only for explicitly uninstalled integrations. Missing files are failed reads."""

    def read(self, feed, as_of):
        return _failure(_spec(feed), "NOT_INSTALLED", status="NOT_PROBED")

    def read_all(self, as_of):
        return tuple(self.read(feed, as_of) for feed in FEEDS)


class SqlObservationReader:
    """All eight EVENT receipts and their data are read in one SQL Server SNAPSHOT."""

    def __init__(self, store: SqlStore):
        self.store = store

    def _read(self, conn, feed, as_of):
        spec = REGISTRY[feed.name]
        try:
            receipt = _producer(conn, self.store.catalog, spec)
            # Y02-09. RowsPublished is the size of the latest increment, never the
            # total visible event count. The SQL projection selects latest revisions.
            rows = []
            columns = feed.columns
            with open_source_query(conn, spec, as_of, self.store.catalog) as cursor:
                for batch in fetch_batches(cursor):
                    for row in batch:
                        values = dict(zip(columns, row, strict=True))
                        for col, value in values.items():
                            if isinstance(value, datetime):
                                values[col] = _instant(value).isoformat().replace("+00:00", "Z")
                            elif type(value) is date:
                                values[col] = value.isoformat()
                        rows.append(values)
            return _batch(feed, as_of, receipt, rows, fixture=False)
        except (_Invalid, ObservationError) as exc:
            return _failure(feed, exc.code)
        except Exception as exc:
            if not isinstance(exc, (SqlError, OSError, ValueError)) and type(exc).__module__.split(".")[
                0
            ] not in ("_mssql", "pymssql", "pyodbc"):
                raise
            code = sql_error(exc).code
            return _failure(feed, "SCHEMA_DRIFT" if code == "SCHEMA_DRIFT" else "SOURCE_QUERY_FAILED")

    def _snapshot(self, feeds, as_of):
        with closing(self.store.factory.connect_reader()) as conn, landing_snapshot_transaction(conn):
            return tuple(self._read(conn, feed, as_utc(as_of)) for feed in feeds)

    def read(self, feed, as_of):
        return self._snapshot((_spec(feed),), as_of)[0]

    def read_all(self, as_of):
        return self._snapshot(FEEDS, as_of)


def coverage_reasons(run: ObservationRun | None, deadline: datetime, *, policy=None) -> tuple[str, ...]:
    from focus.performance.disruption import automatic_relief_enabled

    verified = policy is not None and automatic_relief_enabled(policy)
    if run is None:
        return ("OBSERVATIONS_NOT_COLLECTED",)
    cutoff = as_utc(deadline)
    receipts = {r.feed: r for r in run.receipts}
    reasons = []
    for spec in FEEDS:
        if not spec.required or (verified and spec.name in ("disruption_claims", "excusal_decisions")):
            continue
        receipt = receipts.get(spec.name)
        if receipt is None or not receipt.complete or receipt.status not in ("ROWS", "CERTIFIED_EMPTY"):
            reasons.append(
                f"COVERAGE_{spec.name.upper()}_{receipt.status if receipt else 'NOT_PROBED'}"
            )
        elif receipt.covered_through_utc is None or receipt.covered_through_utc < cutoff:
            reasons.append(f"COVERAGE_{spec.name.upper()}_BEHIND")
    return tuple(reasons)


def collect_observations(mode, as_of, *, services, reader=None):
    from focus.performance import collection

    if mode.lower() != services.settings.mode:
        raise SqlError("SCOPE_MISMATCH")
    return collection.collect_observations(services, as_of, reader=reader)


def read_batches(policy, mode, reader, as_of):
    """A missing live producer decision withholds credit without inventing an empty feed."""
    configured = policy.seq("observations.feeds")
    if len(configured) != len(FEEDS) or set(configured) != _BY_NAME.keys():
        raise SqlError("RECEIPTS_INCOMPLETE")
    if mode == "live" and not policy.raw("observations.producers").value:
        return NotProbedObservationReader().read_all(as_of)
    return reader.read_all(as_of)


def freshness(run, now, policy):
    """UI label only. The official coverage test always uses each feed's actual watermark."""
    if run is None:
        return "UNKNOWN"
    max_age = timedelta(hours=policy.int("observations.max_feed_age_hours"))
    return "STALE" if as_utc(now) - run.as_of > max_age else "CURRENT"


def _text(value, width=128, *, optional=False, code="FIELD_REQUIRED"):
    if value is None and optional:
        return None
    _require(value is not None, code)
    _require(type(value) is str, "TYPE_MISMATCH")
    _require(value.strip(), code)
    _require("\0" not in value and len(value.encode("utf-16-le")) <= width * 2, "OUT_OF_RANGE")
    return value


def _whole(value, minimum=0, limit=2**31, code="OUT_OF_RANGE"):
    _require(value is not None, "FIELD_REQUIRED")
    _require(type(value) is int, "TYPE_MISMATCH")
    _require(minimum <= value < limit, code)
    return value


def _flag(value):
    _require(type(value) is bool, "BAD_BOOLEAN")
    return value


def _hash(value, code=None, width=256):
    if value is None and not code:
        return None
    text = _text(value, width, code=code or "FIELD_REQUIRED")
    return sha256(text.encode()).hexdigest()


def _claim_ref(value):
    # Y11-07. Preserve the citation category, never the producer's raw reference.
    if isinstance(value, str) and value.startswith("DEFECT:"):
        return "DEFECT:" + _hash(value.removeprefix("DEFECT:"), "EVIDENCE_REQUIRED")
    return _hash(value, "EVIDENCE_REQUIRED")


def _json(value):
    if type(value) is str:
        try:
            return strict_loads(value)
        except ValueError:
            raise ObservationError("BAD_JSON") from None
    return value


def _list(value, *, optional=False):
    if value is None and optional:
        return ()
    data = _json(value)
    _require(type(data) is list, "BAD_JSON")
    return data


def _ordered(row, col, observed):
    when = _instant(row.get(col))
    _require(when <= observed, "OBSERVED_BEFORE_RECORDED")
    return when


def _common(feed, row, ctx):
    observed = _instant(row.get("OBSERVED_AT_UTC"))
    _require(observed <= ctx.as_of, "OBSERVED_AFTER_CUTOFF")
    spec = REGISTRY[feed]
    key = _text(row.get(spec.key_columns[0]), code="EMPTY_KEY")
    rev = _text(row.get(spec.revision_key), 64, code="EMPTY_KEY") if spec.revision_key else ""
    if feed in ("lifecycle_events", "holding_evidence", "attendance_evidence"):
        _require(key.isascii() and rev.isascii(), "UNVERIFIED_CODEPAGE")
        ident = digest_id("EVT", (ctx.scope, f"{feed}:{key}#{rev}"))
    elif feed == "actual_intervals":
        ident = digest_id("AIV", (ctx.scope, key, rev))
    elif feed in ("defect_evidence", "goal_amendments"):
        ident = digest_id("DEF" if feed == "defect_evidence" else "AMD", (ctx.scope, key))
    else:
        ident = digest_id("CLM" if feed == "disruption_claims" else "DEC", (ctx.scope, key, ""))
    return {"id": ident, "source_key": key, "observed_at": observed, "ingested_at": ctx.as_of}


def _shift(row, ctx):
    day = row.get("SHIFT_DATE")
    if type(day) is str:
        try:
            parsed = date.fromisoformat(day)
        except ValueError:
            raise ObservationError("BAD_DATE") from None
        _require(parsed.isoformat() == day, "BAD_DATE")
        day = parsed
    _require(type(day) is date, "BAD_DATE")
    number = _whole(row.get("SHIFT_NUMBER"), 1, 4, code="BAD_SHIFT")
    return f"{ctx.site}:{day.isoformat()}:S{number}"


def _job(line, soi, ctx):
    _whole(line, 1)
    _text(soi, 40, code="EMPTY_KEY")
    if ctx.phases is not None:
        # The current census indexes every job by either its first WORK or
        # its terminal RELEASE anchor. A removed historical job may survive
        # only in a frozen goal at a later ordinal.
        first = ctx.phases.get((line, soi, "WORK", 0)) or ctx.phases.get((line, soi, "RELEASE", 0))
        if first is None:
            first = next((x for (n, s, _, _), x in ctx.phases.items() if n == line and s == soi), None)
        _require(first is not None, "UNKNOWN_PHASE")
        return first.job
    return JobKey(ctx.site, ctx.program, line, soi, None, None, None, None)


def _phase(line, soi, kind, ordinal, ctx):
    _whole(line, 1)
    _text(soi, 40, code="EMPTY_KEY")
    _require(kind is not None, "PHASE_REQUIRED")
    _require(kind in get_args(PhaseKind), "BAD_PHASE_KIND")
    _require(ordinal is not None, "BAD_ORDINAL")
    _whole(ordinal, code="BAD_ORDINAL")
    if ctx.phases is not None:
        phase = ctx.phases.get((line, soi, kind, ordinal))
        _require(phase is not None, "UNKNOWN_PHASE")
        return phase
    return PhaseKey(_job(line, soi, ctx), kind, ordinal)


def _work(row, ctx):
    return _phase(
        row.get("LINE_NUMBER"), row.get("SOI"), row.get("PHASE_KIND"), row.get("PHASE_ORDINAL"), ctx
    )


def _ref(value, ctx, *, whole=False):
    ref = _json(value)
    keys = {"line", "soi", "kind", "ordinal"}
    _require(
        type(ref) is dict and (ref.keys() == keys or (not whole and ref.keys() == keys | {"segment"})),
        "BAD_JSON",
    )
    phase = _phase(ref["line"], ref["soi"], ref["kind"], ref["ordinal"], ctx)
    return WorkRef(phase, _whole(ref["segment"], code="BAD_SEGMENTS") if "segment" in ref else None)


def _person(row, ctx, *, optional=False):
    key = _text(row.get("PERSON_KEY"), 64, optional=optional, code="EMPTY_KEY")
    return PersonKey(key, ctx.namespace) if key is not None else None


_KINDS = frozenset(
    {
        "STARTED",
        "PROGRESS",
        "COMPLETED",
        "REPORTED_COMPLETION",
        "CANCELLED",
        "DETABBED",
        "TERMINAL_STATUS",
        "REOPENED",
        "VOIDED",
        "CORRECTION",
        "SEQUENCE_VIOLATION",
        "OOS_DISCRETIONARY",
    }
)


def normalize_lifecycle_events(row, ctx):
    base = _common("lifecycle_events", row, ctx)
    kind = _text(row.get("KIND"), 24)
    _require(kind != "DISAPPEARED", "DERIVED_ONLY")
    _require(kind in _KINDS, "BAD_EVENT_KIND")
    recorded = _ordered(row, "RECORDED_AT_UTC", base["observed_at"])
    effective = _instant(row.get("EFFECTIVE_AT_UTC"))
    if kind in ("STARTED", "PROGRESS", "COMPLETED"):
        _require(effective <= recorded, "EFFECTIVE_AFTER_RECORDED")
    verified = _flag(row.get("VERIFIED"))
    _require(kind != "REPORTED_COMPLETION" or not verified, "REPORTED_NOT_VERIFIED")
    verifier = _text(row.get("VERIFIED_BY"), 64, optional=not verified, code="VERIFIER_REQUIRED")
    directive = _hash(row.get("DIRECTIVE_REF"), width=128)
    _require(directive is None or kind == "STARTED", "DIRECTIVE_UNEXPECTED")
    supersedes = _text(row.get("SUPERSEDES_EVENT_KEY"), optional=True)
    if kind in ("VOIDED", "CORRECTION"):
        _require(supersedes is not None, "SUPERSEDES_REQUIRED")
    else:
        _require(supersedes is None, "SUPERSEDES_UNEXPECTED")
    segments = ()
    if kind == "PROGRESS":
        _require(row.get("SEGMENTS") is not None, "SEGMENTS_REQUIRED")
        segments = tuple(_list(row["SEGMENTS"]))
        _require(segments, "SEGMENTS_REQUIRED")
        _require(
            all(type(n) is int and 0 <= n < 2**31 for n in segments)
            and len(set(segments)) == len(segments),
            "BAD_SEGMENTS",
        )
    else:
        _require(row.get("SEGMENTS") is None, "SEGMENTS_UNEXPECTED")
    phase = None
    if row.get("PHASE_KIND") is not None:
        phase = _work(row, ctx)
        job = phase.job
    else:
        _require(kind != "PROGRESS", "PHASE_REQUIRED")
        job = _job(row.get("LINE_NUMBER"), row.get("SOI"), ctx)
    detail = row.get("DETAIL")
    _require(detail is None or type(detail) is str, "TYPE_MISMATCH")
    return LifecycleEvent(
        **base,
        feed="lifecycle_events",
        origin="SOURCE",
        kind=kind,
        work=phase,
        job=job,
        person=_person(row, ctx, optional=True),
        effective_at=effective,
        recorded_at=recorded,
        source_sequence=_whole(row.get("SOURCE_SEQUENCE"), limit=2**63),
        source_revision=row["SOURCE_REVISION"],
        verified=verified,
        supersedes=(ctx.event_ids or {}).get(supersedes) if supersedes else None,
        evidence=(),
        segments=segments,
        verified_by=verifier,
        directive_sha=directive,
        evidence_sha=_hash(row.get("EVIDENCE_REF")),
        detail=detail[:500] if detail else detail,
        supersedes_key=supersedes,
    )


def normalize_actual_intervals(row, ctx):
    base = _common("actual_intervals", row, ctx)
    start, end = _instant(row.get("START_UTC")), _instant(row.get("END_UTC"))
    _require(start < end, "EMPTY_INTERVAL")
    return ActualIntervalFact(
        **base,
        source_revision=row["SOURCE_REVISION"],
        work=_work(row, ctx),
        person=_person(row, ctx),
        start=start,
        end=end,
        is_voided=_flag(row.get("IS_VOIDED")),
        evidence_sha=_hash(row.get("EVIDENCE_REF")),
    )


def normalize_defect_evidence(row, ctx):
    base = _common("defect_evidence", row, ctx)
    _require(row.get("REWORK_CLASS") in ("NC", "PU", "CI"), "BAD_REWORK_CLASS")
    job = _job(row.get("LINE_NUMBER"), row.get("SOI"), ctx)
    root = _text(row.get("ROOT_SOI"), 40, optional=True)
    if root is not None:
        _job(job.line, root, ctx)
    return DefectEvidenceFact(
        **base,
        job=job,
        root_soi=root,
        rework_class=row["REWORK_CLASS"],
        origin_team=_text(row.get("DEFECT_ORIGIN_TEAM"), 80),
        evidence_sha=_hash(row.get("EVIDENCE_REF"), "ORIGIN_EVIDENCE_REQUIRED"),
    )


def normalize_attendance_evidence(row, ctx):
    base = _common("attendance_evidence", row, ctx)
    reason = row.get("REASON")
    _require(reason is None or type(reason) is str, "TYPE_MISMATCH")
    return AttendanceEvidenceFact(
        **base,
        person=_person(row, ctx),
        shift_id=_shift(row, ctx),
        present=_flag(row.get("PRESENT")),
        reason=reason[:200] if reason else reason,
        recorded_at=_ordered(row, "RECORDED_AT_UTC", base["observed_at"]),
        evidence_sha=_hash(row.get("EVIDENCE_REF"), "ATTENDANCE_EVIDENCE_REQUIRED"),
    )


def normalize_holding_evidence(row, ctx):
    base = _common("holding_evidence", row, ctx)
    _require(row.get("EVENT") in ("REVOKED", "REINSTATED"), "BAD_HOLDING_EVENT")
    return HoldingEvidenceFact(
        **base,
        person=_person(row, ctx),
        cert_code=_text(row.get("CERT_CODE"), 100),
        event=row["EVENT"],
        effective_at=_instant(row.get("EFFECTIVE_AT_UTC")),
        evidence_sha=_hash(row.get("EVIDENCE_REF"), "HOLDING_EVIDENCE_REQUIRED"),
    )


def normalize_goal_amendments(row, ctx):
    base = _common("goal_amendments", row, ctx)
    return GoalAmendmentFact(
        **base,
        team=_text(row.get("TEAM"), 80),
        shift_id=_shift(row, ctx),
        work=_ref(row.get("WORK_REF"), ctx, whole=True).phase,
        standard_person_minutes=Fraction(_whole(row.get("STANDARD_PERSON_MINUTES"), 1)),
        effort_basis=_text(row.get("EFFORT_BASIS"), 400),
        feasibility_sha=_hash(row.get("FEASIBILITY_REF"), "FEASIBILITY_REQUIRED", 400),
        authority=_text(row.get("AUTHORITY")),
        decision_at=_ordered(row, "DECISION_AT_UTC", base["observed_at"]),
        reason=_text(row.get("REASON"), 2000, code="REASON_REQUIRED"),
    )


amendment_from_row = normalize_goal_amendments


def normalize_disruption_claims(row, ctx):
    from focus.performance.disruption import TAXONOMY

    base = _common("disruption_claims", row, ctx)
    status = row.get("STATUS")
    _require(status in ("SUBMITTED", "WITHDRAWN"), "BAD_CLAIM_STATUS")
    cause = _text(row.get("CAUSE"), 32)
    _require(cause in TAXONOMY, "BAD_CAUSE")
    refs = tuple(_ref(val, ctx) for val in _list(row.get("WORK_REFS")))
    _require(refs, "UNIT_NOT_IN_GOAL")
    shas = tuple(_claim_ref(v) for v in _list(row.get("EVIDENCE_REFS"), optional=True))
    if status == "SUBMITTED" and cause not in ("SAME_TEAM_PREDECESSOR", "DURATION_OVERRUN"):
        _require(shas, "EVIDENCE_REQUIRED")
    return ClaimFact(
        **base,
        team=_text(row.get("TEAM"), 80),
        shift_id=_shift(row, ctx),
        work_refs=refs,
        cause=cause,
        origin_team=_text(row.get("ORIGIN_TEAM"), 80, optional=True),
        executing_team=_text(row.get("EXECUTING_TEAM"), 80, optional=True),
        evidence_shas=shas,
        notes=_text(row.get("NOTES"), 2000, optional=True),
        status=status,
        reported_by=_text(row.get("REPORTED_BY")),
        reported_at=_ordered(row, "REPORTED_AT_UTC", base["observed_at"]),
        supersedes_key=_text(row.get("SUPERSEDES_CLAIM_KEY"), optional=True),
    )


def normalize_excusal_decisions(row, ctx):
    base = _common("excusal_decisions", row, ctx)
    decision = row.get("DECISION")
    _require(decision in ("APPROVED", "REJECTED", "PENDING"), "BAD_DECISION")
    _require(row.get("AUTHORITY_ROLE") == "excusal_decider", "AUTHORITY_NOT_REVIEWER")
    keys = tuple(_text(val) for val in _list(row.get("CLAIM_KEYS")))
    _require(keys, "CLAIMS_ACROSS_GOALS")
    refs = tuple(_ref(val, ctx) for val in _list(row.get("APPROVED_WORK_REFS"), optional=True))
    _require(bool(refs) == (decision == "APPROVED"), "BAD_DECISION")
    return DecisionFact(
        **base,
        team=_text(row.get("TEAM"), 80),
        shift_id=_shift(row, ctx),
        claim_keys=keys,
        approved_work_refs=refs,
        decision=decision,
        authority=_text(row.get("AUTHORITY")),
        authority_role=row["AUTHORITY_ROLE"],
        decision_at=_ordered(row, "DECISION_AT_UTC", base["observed_at"]),
        reason=_text(row.get("REASON"), 2000, code="REASON_REQUIRED"),
        review_track=_text(row.get("REVIEW_TRACK"), 16, optional=True),
        supersedes_key=_text(row.get("SUPERSEDES_DECISION_KEY"), optional=True),
    )


_NORMALIZERS = {
    "lifecycle_events": normalize_lifecycle_events,
    "actual_intervals": normalize_actual_intervals,
    "defect_evidence": normalize_defect_evidence,
    "attendance_evidence": normalize_attendance_evidence,
    "holding_evidence": normalize_holding_evidence,
    "goal_amendments": normalize_goal_amendments,
    "disruption_claims": normalize_disruption_claims,
    "excusal_decisions": normalize_excusal_decisions,
}


def normalize(feed, row, context):
    return _NORMALIZERS[_spec(feed).name](row, context)
