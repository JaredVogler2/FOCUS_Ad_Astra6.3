"""Atomic delivery observations and evaluation revisions for both stage 04 stores.

The caller supplies a derived delivery decision or a complete evaluation. The
repository persists it and verifies its inputs. It never calculates a score.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Literal, NamedTuple, Protocol

from focus.codec import Record, canonical_bytes, decode_canonical, strict_loads
from focus.contracts.evaluation import Evaluation
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError, decode_payload, encode_payload
from focus.data.sql_store import SqlStore, require_exact_scope
from focus.ids import digest_id, require_id
from focus.money import display_decimal
from focus.policy import policy_hashes
from focus.timebase import as_utc


@dataclass(frozen=True, slots=True)
class DeliveryEvent(Record):
    kind: Literal[
        "COMMITMENT_ESTABLISHED",
        "COMMITMENT_CHANGED",
        "COMMITMENT_BAD_NEWS",
        "COMMITMENT_SAFETY_ALERT",
        "COMMITMENT_COHORT_EXIT",
        "COMMITMENT_COHORT_REENTRY",
    ]
    detail: object


@dataclass(frozen=True, slots=True)
class DeliveryObservation(Record):
    scope: str
    line: int
    plan_id: str
    expected_version: int
    decision: Literal[
        "ESTABLISHED", "HOLD", "PENDING", "CONFIRMED", "BAD_NEWS", "UNKNOWN", "COHORT_EXIT"
    ]
    raw_projection: date | None
    delta_days: int | None
    current: date | None
    original: date | None
    pending: date | None
    confirmations: int
    state: object
    observed_at: datetime
    risk: str | None = None
    alert: str | None = None
    events: tuple[DeliveryEvent, ...] = ()

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.plan_id, "PLN")
        _text(self.scope, 128)
        for msg in (self.risk, self.alert):
            _text(msg, 400)
        if (
            not 0 <= self.expected_version < 2**63 - 1
            or not -(2**31) <= self.line < 2**31
            or (self.delta_days is not None and not -(2**31) <= self.delta_days < 2**31)
            or not 0 <= self.confirmations < 2**31
            or (self.confirmations and not self.pending)
        ):
            raise ValueError("INVALID_DELIVERY_STATE")
        if len({e.kind for e in self.events}) != len(self.events):
            raise ValueError("DUPLICATE_DELIVERY_EVENT")


@dataclass(frozen=True, slots=True)
class JobOutcome(Record):
    soi: str | None
    job_id: str | None
    outcome: Literal["done", "missed", "excused", "open", "unplanned", "no_plan"]
    minutes: Fraction | None
    out_of_sequence: bool
    line_number: int | None = None
    unit_id: str | None = None
    phase_kind: str | None = None
    phase_ordinal: int | None = None
    origin: Literal["planned", "added"] | None = None
    causes: str | None = None
    priority_tier: Literal["MUST", "PLAN", "FILL"] | None = None

    def __post_init__(self):
        Record.__post_init__(self)
        if not (self.soi or self.job_id) or (self.minutes is not None and self.minutes < 0):
            raise ValueError("INVALID_JOB_OUTCOME")
        if self.unit_id is not None:
            require_id(self.unit_id, "UNIT")
            if self.outcome in ("unplanned", "no_plan"):
                raise ValueError("UNPLANNED_UNIT")
        if self.job_id is not None:
            require_id(self.job_id, "JOB")
        for value, width in ((self.soi, 40), (self.phase_kind, 16), (self.causes, 256)):
            _text(value, width, ascii_only=True)


@dataclass(frozen=True, slots=True)
class TeamShift(Record):
    """Attribution, window and permanent job evidence for an existing evaluation."""

    production_day: date
    shift_number: int
    window_start_utc: datetime
    window_end_utc: datetime
    business_unit: str
    superintendent: str | None
    superintendent_note: str | None
    plan_of_record_id: str | None
    plan_finalized_after_shift_start: bool | None
    jobs: tuple[JobOutcome, ...]
    hours_worked: Fraction | None = None
    hours_available: Fraction | None = None
    loss_by_cause: object = None

    def __post_init__(self):
        Record.__post_init__(self)
        if self.shift_number not in (1, 2, 3) or self.window_end_utc <= self.window_start_utc:
            raise ValueError("INVALID_SHIFT")
        if self.plan_of_record_id is not None:
            require_id(self.plan_of_record_id, "PLN")
        if (self.plan_of_record_id is None) != (self.plan_finalized_after_shift_start is None):
            raise ValueError("MISSING_PLAN_STATUS")
        for hours in (self.hours_worked, self.hours_available):
            if hours is not None and hours < 0:
                raise ValueError("INVALID_HOURS")
        _text(self.business_unit, 128)
        _text(self.superintendent, 50)
        _text(self.superintendent_note, 400)


class AppendResult(NamedTuple):
    appended: bool
    evaluation_id: str
    version: int
    row_outcome: str | None
    jobs_inserted: int


class CommitmentRepository(Protocol):
    def delivery_outcomes(
        self, scope: str, purpose: str, plan_id: str, policy_sha: str
    ) -> dict[int, datetime | None]: ...
    def delivery_states(
        self, scope: str, purpose: str, *, line: int | None = None
    ) -> dict[int, tuple[int, object]]: ...
    def delivery_observations(
        self, scope: str, purpose: str, *, plan_id: str | None = None, line: int | None = None
    ) -> list[DeliveryObservation]: ...
    def record_delivery_observation(
        self, observation: DeliveryObservation, *, purpose: str | None = None
    ) -> bool: ...
    def record_delivery_receipt(
        self,
        scope: str,
        plan_id: str,
        count: int,
        detail: object,
        now: datetime,
        *,
        purpose: str | None = None,
    ) -> None: ...
    def delivery_state(self, scope: str, line: int) -> tuple[int, object] | None: ...
    def delivery_receipt(
        self, scope: str, plan_id: str, *, purpose: str | None = None
    ) -> object | None: ...


class EvaluationRepository(Protocol):
    def append_evaluation(
        self,
        evaluation: Evaluation,
        expected_version: int,
        evidence: object,
        retention_days: int,
        now: datetime,
        shift: TeamShift | None = None,
    ) -> AppendResult: ...
    def current_evaluation(self, scope: str, series_key: str) -> tuple[int, Evaluation] | None: ...
    def upsert_team_shift(
        self, evaluation: Evaluation, shift: TeamShift, now: datetime
    ) -> tuple[str, int]: ...


def _text(value: str | None, width: int, *, ascii_only: bool = False) -> None:
    if value is not None and (
        len(value.encode("utf-16le")) > 2 * width
        or "\0" in value
        or (ascii_only and not value.isascii())
    ):
        raise ValueError("INVALID_HISTORY_TEXT")


def _stamp(now: datetime) -> str:
    return as_utc(now).replace(tzinfo=None).isoformat(timespec="microseconds")


def _display(amount: Fraction | None) -> Decimal | None:
    return None if amount is None else display_decimal(amount)


def _events(obs: DeliveryObservation) -> list[dict]:
    result = []
    for event in obs.events:
        key = f"commitment:{obs.line}:{obs.plan_id}:{event.kind}:{obs.expected_version}"
        event_id = digest_id("EVT", (obs.scope, key))
        payload = encode_payload(
            {"event": event, "line": obs.line, "plan": obs.plan_id, "version": obs.expected_version}
        )
        result.append(
            {
                "EventId": event_id,
                "DedupeKey": key,
                "EventType": event.kind,
                "ContentSha": payload.content_sha,
                "PayloadB64": payload.payload_b64,
            }
        )
    return result


def _projection(e: Evaluation, shift: TeamShift, now: datetime) -> tuple[dict, list]:
    if e.kind != "GOAL":
        raise SqlError("ROW_FOR_AGGREGATE", 51808)
    if e.goal_id is not None and shift.plan_of_record_id is None:
        raise SqlError("ROW_EVALUATION_MISMATCH", 51810)
    row = strict_loads(canonical_bytes(shift))
    jobs = row.pop("jobs")
    loss = row.pop("loss_by_cause")
    row.update(
        scope_key=e.scope_key,
        team=e.team,
        shift_id=e.shift_id,
        evaluation_id=e.evaluation_id,
        revision=e.revision,
        goal_id=e.goal_id,
        status=e.status,
        policy_sha=e.policy_sha,
        score=e.score,
        grade=e.grade,
        evaluated_at_utc=_stamp(now),
        window_start_utc=_stamp(shift.window_start_utc),
        window_end_utc=_stamp(shift.window_end_utc),
        components_b64=encode_payload(e.components).payload_b64,
        hours_worked=_display(shift.hours_worked),
        hours_available=_display(shift.hours_available),
        loss_by_cause_b64=encode_payload(loss).payload_b64 if loss is not None else None,
    )
    for key in _COMPONENTS:
        row[key.lower()] = _display(getattr(e.components, key))
    for i, job in enumerate(shift.jobs):
        jobs[i].update(seq=i, minutes=_display(job.minutes))
    return strict_loads(canonical_bytes(row)), strict_loads(canonical_bytes(jobs))


_COMPONENTS = ("B0", "B", "E", "D", "Cp", "U", "Uc", "O")


def _write_row(doc: dict, row: dict, jobs: list) -> tuple[str, int]:
    """Mirror the SQL light-row update and rounding tolerance, never recompute a grade."""
    eval_id = row["evaluation_id"]
    key = canonical_bytes((row["team"], row["shift_id"])).decode()
    rows = doc.setdefault("shifts", {})
    current = rows.get(key)
    if not current:
        outcome = "INSERTED"
    elif current["evaluation_id"] == eval_id:
        outcome = "UNCHANGED"
    elif current["revision"] >= row["revision"]:
        outcome = "STALE_SKIPPED"
    else:
        outcome = "UPDATED"
        for attr in ("superintendent", "superintendent_note", "business_unit"):
            row[attr] = current[attr]
    totals = defaultdict(Fraction)
    for job in jobs:
        if job["minutes"] is not None:
            totals[job["outcome"]] += Fraction(job["minutes"])
    planned = sum(totals[k] for k in ("done", "missed", "excused", "open"))
    for name, minutes in (
        ("b", planned),
        ("cp", totals["done"]),
        ("e", totals["excused"]),
        ("u", totals["unplanned"]),
    ):
        if row[name] is not None and abs(Fraction(row[name]) - minutes) > Fraction(
            len(jobs) + 1, 1_000_000
        ):
            raise SqlError("JOB_RECORD_DOES_NOT_ADD_UP", 51812)
    if outcome in ("INSERTED", "UPDATED"):
        rows[key] = row
    records = doc.setdefault("jobs", {}).setdefault(eval_id, {})
    previous = len(records)
    for job in jobs:
        records.setdefault(str(job["seq"]), job)
    return outcome, len(records) - previous


def _params(args: tuple) -> str:
    return ",".join(["%s"] * len(args))


@dataclass(frozen=True, slots=True)
class _DeliveryIndex:
    """One verified fixture generation. Keep only plan IDs and finalization order."""

    scope: str
    revision: tuple[int, str] | None
    accepted: frozenset[str]
    history: dict[str, tuple[dict, ...]]


class History:
    def __init__(self, store: FixtureStore | SqlStore):
        self.store = store
        self._delivery_index: _DeliveryIndex | None = None

    def _fixture_publications(self, scope, *, full=False):
        # Each observation still verifies the committed bytes, but does not have
        # to parse every assignment, crew, stage and projection in the journal.
        slot = "publication:" + scope
        revision = self.store.revision_id(slot)
        cached = self._delivery_index
        if (
            not full
            and revision is not None
            and cached is not None
            and cached.scope == scope
            and cached.revision == revision
        ):
            return cached, None
        pub = self.store.get(slot)
        index = _DeliveryIndex(
            scope,
            revision,
            frozenset(pub.get("plans", {})),
            {purpose: tuple(rows) for purpose, rows in pub.get("history", {}).items()},
        )
        # A concurrent finalize can replace HEAD between reads. Only memoize
        # the data when it belongs to the same verified revision on both sides.
        if revision is not None and self.store.revision_id(slot) == revision:
            self._delivery_index = index
        return index, pub if full else None

    def delivery_outcomes(
        self, scope: str, purpose: str, plan_id: str, policy_sha: str
    ) -> dict[int, datetime | None]:
        """Read only aircraft finishes from a finalized plan, even after a later head move."""
        require_id(plan_id, "PLN")
        store = self.store
        missing = "DELIVERY_REQUIRES_FINALIZED_PLAN"
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                cur.execute(
                    f"""SELECT h.ScopeKey, p.ScopeKey, p.Purpose, s.PolicySha, c.AircraftTotal,
                        JSON_VALUE(m.RowCountsJson,'$.PlanAircraftOutcome')
                    FROM {store.resolve("focus.PlanHeadHistory")} h
                    JOIN {store.resolve("focus.PublishedPlan")} p ON p.PlanId=h.PlanId
                        AND p.Purpose=h.Purpose AND p.ScopeKey=h.ScopeKey
                    JOIN {store.resolve("focus.PlanStage")} s ON s.StageId=p.StageId
                    JOIN {store.resolve("focus.CandidatePlan")} c ON c.CandidateId=p.CandidateId
                    JOIN {store.resolve("focus.PlanProjectionManifest")} m ON m.PlanId=p.PlanId
                        AND m.ManifestSha=p.ProjectionManifestSha
                    WHERE h.ScopeKey=%s AND h.Purpose=%s AND h.PlanId=%s""",
                    (scope, purpose, plan_id),
                )
                header = cur.fetchone()
                if not header or header[:3] != (scope, scope, purpose):
                    raise SqlError(missing)
                policy, expected, count = header[3:]
                cur.execute(
                    f"SELECT LineNumber, FinishState, FinishUtc "
                    f"FROM {store.resolve('focus.PlanAircraftOutcome')} WHERE PlanId=%s",
                    (plan_id,),
                )
                rows = [
                    (line, status, end.replace(tzinfo=UTC) if end else None)
                    for line, status, end in cur
                ]
        else:
            _, pub = self._fixture_publications(scope, full=True)
            history = pub.get("history", {}).get(purpose, ())
            plan = pub.get("plans", {}).get(plan_id)
            model = pub.get("models", {}).get(plan_id)
            if (
                not plan
                or not model
                or plan["scope"] != scope
                or plan["purpose"] != purpose
                or not any(h["plan_id"] == plan_id for h in history)
                or model["manifest"]["sha"] != plan["projection_manifest_sha"]
            ):
                raise SqlError(missing)
            policy = pub["stages"][plan["stage_id"]]["policy"]
            expected = store.get("artifact:" + plan["candidate_id"])["fields"]["AircraftTotal"]
            count = model["manifest"]["counts"]["PlanAircraftOutcome"]
            rows = [
                (
                    r["LineNumber"],
                    r["FinishState"],
                    as_utc(datetime.fromisoformat(r["FinishUtc"])) if r.get("FinishUtc") else None,
                )
                for r in model["rows"]["PlanAircraftOutcome"]
            ]
        if policy != policy_sha:
            raise SqlError("DELIVERY_POLICY_MISMATCH")
        results = {line: None if status == "UNKNOWN" else finish for line, status, finish in rows}
        if (
            len(results) != expected
            or str(len(rows)) != str(count)
            or len(results) != len(rows)
            or any(end is None and status != "UNKNOWN" for _, status, end in rows)
        ):
            raise SqlError("DELIVERY_OUTCOME_INVENTORY_MISMATCH")
        return results

    def delivery_observations(
        self, scope: str, purpose: str, *, plan_id: str | None = None, line: int | None = None
    ) -> list[DeliveryObservation]:
        """Permanent replay keys and atomic event copies, in publication order."""
        store = self.store
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                cur.execute(
                    f"""SELECT o.Payload FROM {store.resolve("focus.DeliveryCommitmentObservation")} o
                    JOIN {store.resolve("focus.PlanHeadHistory")} h ON h.PlanId=o.AcceptedPlanId
                        AND h.ScopeKey=o.ScopeKey
                    WHERE o.ScopeKey=%s AND CONVERT(varbinary(256),o.ScopeKey)=%s
                        AND h.Purpose=%s AND (%s IS NULL OR o.AcceptedPlanId=%s)
                        AND (%s IS NULL OR o.LineNumber=%s)
                    ORDER BY h.Version,o.LineNumber""",
                    (scope, bytearray(scope.encode("utf-16le")), purpose, plan_id, plan_id, line, line),
                )
                raw = [r[0] for r in cur]
        else:
            index, _ = self._fixture_publications(scope)
            heads = index.history.get(purpose, ())
            observations = store.get("history:" + scope).get("observations", {})
            raw = [
                canonical_bytes(row)
                for head in heads
                if plan_id is None or head["plan_id"] == plan_id
                for _, row in sorted(
                    observations.get(head["plan_id"], {}).items(), key=lambda x: int(x[0])
                )
                if line is None or row["line"] == line
            ]
        return [decode_canonical(payload, DeliveryObservation) for payload in raw]

    def delivery_states(
        self, scope: str, purpose: str, *, line: int | None = None
    ) -> dict[int, tuple[int, object]]:
        """Retain risk and alerts even before the first non-null committed date.

        The procedure records UNKNOWN without creating a DeliveryCommitment
        row. Such lines still have authoritative observation history at version 0.
        """
        store = self.store
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                scope_bytes = bytearray(scope.encode("utf-16le"))
                cur.execute(
                    f"""SELECT c.LineNumber,c.Version,c.StatePayload
                    FROM {store.resolve("focus.DeliveryCommitment")} c
                    JOIN {store.resolve("focus.PlanHeadHistory")} h ON h.PlanId=c.LastAcceptedPlanId
                        AND h.ScopeKey=c.ScopeKey
                    WHERE c.ScopeKey=%s AND CONVERT(varbinary(256),c.ScopeKey)=%s
                        AND h.Purpose=%s AND (%s IS NULL OR c.LineNumber=%s)""",
                    (scope, scope_bytes, purpose, line, line),
                )
                current = {num: (version, strict_loads(payload)) for num, version, payload in cur}
                cur.execute(
                    f"""WITH unknowns AS (
                        SELECT o.LineNumber,o.Payload,
                            ROW_NUMBER() OVER (PARTITION BY o.LineNumber ORDER BY h.Version DESC) AS rn
                        FROM {store.resolve("focus.DeliveryCommitmentObservation")} o
                        JOIN {store.resolve("focus.PlanHeadHistory")} h ON h.PlanId=o.AcceptedPlanId
                            AND h.ScopeKey=o.ScopeKey
                        WHERE o.ScopeKey=%s AND CONVERT(varbinary(256),o.ScopeKey)=%s
                            AND h.Purpose=%s AND o.FromVersion=0 AND o.Decision='UNKNOWN'
                            AND (%s IS NULL OR o.LineNumber=%s)
                    ) SELECT LineNumber,Payload FROM unknowns WHERE rn=1""",
                    (scope, scope_bytes, purpose, line, line),
                )
                for num, payload in cur:
                    if num not in current:
                        current[num] = (0, strict_loads(payload)["state"])
            return current
        doc = store.get("history:" + scope)
        index, _ = self._fixture_publications(scope)
        heads = index.history.get(purpose, ())
        finalized = {h["plan_id"] for h in heads}
        current = {
            int(num): (entry["version"], entry["state"])
            for num, entry in doc.get("deliveries", {}).items()
            if (line is None or int(num) == line) and entry.get("plan_id") in finalized
        }
        for h in reversed(heads):
            for obs in doc.get("observations", {}).get(h["plan_id"], {}).values():
                if obs["decision"] == "UNKNOWN" and (line is None or obs["line"] == line):
                    current.setdefault(obs["line"], (0, obs["state"]))
        return current

    def _lock_delivery(self, scope: str, plan_id: str, cur=None) -> bool:
        """Verify acceptance and serialize the final count with observation inserts.

        Both SQL writes lock the same receipt key range even before a receipt exists.
        Fixture writes make the equivalent check under the history transaction lock.
        """
        if isinstance(self.store, SqlStore):
            plans = self.store.resolve("focus.PublishedPlan")
            receipts = self.store.resolve("focus.DeliveryReceipt")
            cur.execute(
                f"SELECT p.ScopeKey,(SELECT r.ScopeKey FROM {receipts} r WITH (UPDLOCK,HOLDLOCK) "
                "WHERE r.ScopeKey=p.ScopeKey AND r.AcceptedPlanId=p.PlanId) "
                f"FROM {plans} p WHERE p.ScopeKey=%s AND p.PlanId=%s",
                (scope, plan_id),
            )
            row = cur.fetchone()
            if row and row[0] == scope:
                if row[1] is not None and row[1] != scope:
                    raise SqlError("SCOPE_MISMATCH")
                return row[1] is not None
        raise SqlError("COMMITMENT_OBSERVATION_REQUIRES_AN_ACCEPTED_PLAN", 51401)

    def _fixture_delivery_heads(self, scope, purpose, plan_id):
        index, _ = self._fixture_publications(scope)
        if plan_id not in index.accepted:
            raise SqlError("COMMITMENT_OBSERVATION_REQUIRES_AN_ACCEPTED_PLAN", 51401)
        return index.history.get(purpose, ())

    def _delivery_order(self, scope, purpose, plan_id, *, cur=None, doc=None, heads=None) -> None:
        """Do not let an unfinished old plan overwrite observations from a later publication."""
        if purpose is None:
            # The low-level stage 04 protocol also supports isolated procedure tests.
            return
        store = self.store
        if isinstance(store, SqlStore):
            heads = store.resolve("focus.PlanHeadHistory")
            cur.execute(
                f"SELECT Version,ScopeKey FROM {heads} WHERE ScopeKey=%s AND Purpose=%s AND PlanId=%s",
                (scope, purpose, plan_id),
            )
            row = cur.fetchone()
            if not row or row[1] != scope:
                raise SqlError("DELIVERY_REQUIRES_FINALIZED_PLAN")
            cur.execute(
                f"""SELECT TOP (1) 1 FROM {heads} h
                WHERE h.ScopeKey=%s AND h.Purpose=%s AND h.Version>%s AND (
                    EXISTS (SELECT 1 FROM {store.resolve("focus.DeliveryReceipt")} r
                        WHERE r.ScopeKey=h.ScopeKey AND r.AcceptedPlanId=h.PlanId)
                    OR EXISTS (SELECT 1 FROM {store.resolve("focus.DeliveryCommitmentObservation")} o
                        WHERE o.ScopeKey=h.ScopeKey AND o.AcceptedPlanId=h.PlanId))""",
                (scope, purpose, row[0]),
            )
            later = bool(cur.fetchone())
        else:
            version = next((r["version"] for r in heads if r["plan_id"] == plan_id), None)
            if version is None:
                raise SqlError("DELIVERY_REQUIRES_FINALIZED_PLAN")
            later = any(
                h["plan_id"] in doc.get("receipts", {}) or h["plan_id"] in doc.get("observations", {})
                for h in heads
                if h["version"] > version
            )
        if later:
            raise SqlError("DELIVERY_PLAN_SUPERSEDED")

    def record_delivery_observation(
        self, observation: DeliveryObservation, *, purpose: str | None = None
    ) -> bool:
        """True means replayed. Never count the same accepted plan twice."""
        o = observation
        events = _events(o)
        store = self.store
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                sealed = self._lock_delivery(o.scope, o.plan_id, cur)
                if sealed:
                    table = store.resolve("focus.DeliveryCommitmentObservation")
                    cur.execute(
                        f"SELECT Payload FROM {table} WHERE ScopeKey=%s AND LineNumber=%s "
                        "AND AcceptedPlanId=%s AND CONVERT(varbinary(256),ScopeKey)=%s",
                        (o.scope, o.line, o.plan_id, bytearray(o.scope.encode("utf-16le"))),
                    )
                    if cur.fetchone() != (canonical_bytes(o),):
                        raise SqlError("DELIVERY_RECEIPT_SEALED")
                    return True
                self._delivery_order(o.scope, purpose, o.plan_id, cur=cur)
                table = store.resolve("focus.DeliveryCommitment")
                cur.execute(
                    f"SELECT ScopeKey FROM {table} WITH (UPDLOCK,HOLDLOCK) WHERE ScopeKey=%s AND LineNumber=%s",
                    (o.scope, o.line),
                )
                if cur.fetchone() not in (None, (o.scope,)):
                    raise SqlError("SCOPE_MISMATCH")
                args = (
                    o.scope,
                    o.line,
                    o.plan_id,
                    o.expected_version,
                    o.decision,
                    o.raw_projection,
                    o.delta_days,
                    o.risk,
                    o.alert,
                    o.current,
                    o.original,
                    o.pending,
                    o.confirmations,
                    bytearray(canonical_bytes(o.state)),
                    bytearray(canonical_bytes(o)),
                    canonical_bytes(events).decode(),
                    _stamp(o.observed_at),
                )
                proc = store.resolve("focus.usp_RecordDeliveryObservation")
                cur.execute(f"DECLARE @r bit; EXEC {proc} {_params(args)},@r OUTPUT; SELECT @r", args)
                return bool(cur.fetchone()[0])
        with store.transaction("history:" + o.scope) as doc:
            heads = self._fixture_delivery_heads(o.scope, purpose, o.plan_id)
            self._delivery_order(o.scope, purpose, o.plan_id, doc=doc, heads=heads)
            state = doc.setdefault("deliveries", {})
            by_line = doc.setdefault("observations", {}).setdefault(o.plan_id, {})
            line = str(o.line)
            if o.plan_id in doc.get("receipts", {}) and canonical_bytes(
                by_line.get(line)
            ) != canonical_bytes(o):
                raise SqlError("DELIVERY_RECEIPT_SEALED")
            if line in by_line:
                if canonical_bytes(by_line[line]) != canonical_bytes(o):
                    raise SqlError("DELIVERY_OBSERVATION_CONFLICT", 51407)
                return True
            old = state.get(line, {})
            if old.get("version", 0) != o.expected_version:
                raise SqlError("COMMITMENT_VERSION_MOVED", 51420)
            if o.original and old and old["original"] != o.original.isoformat():
                raise SqlError("ORIGINAL_COMMITMENT_DATE_NEVER_CHANGES", 51403)
            by_line[line] = strict_loads(canonical_bytes(o))
            for event in events:
                doc.setdefault("events", {}).setdefault(event["DedupeKey"], event)
            if o.current is not None:
                state[line] = {
                    "version": o.expected_version + 1,
                    "plan_id": o.plan_id,
                    "original": old.get("original", (o.original or o.current).isoformat()),
                    "state": by_line[line]["state"],
                }
            return False

    def delivery_state(self, scope: str, line: int) -> tuple[int, object] | None:
        if isinstance(self.store, SqlStore):
            table = self.store.resolve("focus.DeliveryCommitment")
            with self.store.transaction() as cur:
                cur.execute(
                    f"SELECT Version,StatePayload FROM {table} WHERE ScopeKey=%s AND LineNumber=%s "
                    "AND CONVERT(varbinary(256),ScopeKey)=%s",
                    (scope, line, bytearray(scope.encode("utf-16le"))),
                )
                row = cur.fetchone()
                return (row[0], strict_loads(row[1])) if row else None
        state = self.store.get("history:" + scope).get("deliveries", {}).get(str(line))
        return (state["version"], state["state"]) if state else None

    def record_delivery_receipt(
        self,
        scope: str,
        plan_id: str,
        count: int,
        detail: object,
        now: datetime,
        *,
        purpose: str | None = None,
    ) -> None:
        require_id(plan_id, "PLN")
        _text(scope, 128)
        if type(count) is not int or not 0 <= count < 2**31:
            raise ValueError("INVALID_OBSERVATION_COUNT")
        payload = encode_payload({"plan_id": plan_id, "scope": scope, "count": count, "detail": detail})
        stamp = _stamp(now)
        store = self.store
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                self._lock_delivery(scope, plan_id, cur)
                self._delivery_order(scope, purpose, plan_id, cur=cur)
                proc = store.resolve("focus.usp_RecordDeliveryReceipt")
                cur.execute(
                    f"EXEC {proc} %s,%s,%s,%s,%s,%s",
                    (scope, plan_id, count, payload.content_sha, bytearray(payload.raw), stamp),
                )
            return
        with store.transaction("history:" + scope) as doc:
            heads = self._fixture_delivery_heads(scope, purpose, plan_id)
            receipts = doc.setdefault("receipts", {})
            if plan_id in receipts:
                if receipts[plan_id]["sha"] != payload.content_sha:
                    raise SqlError("DELIVERY_RECEIPT_REPLAYED_WITH_DIFFERENT_CONTENT", 51404)
                return
            self._delivery_order(scope, purpose, plan_id, doc=doc, heads=heads)
            if count != len(doc.get("observations", {}).get(plan_id, {})):
                raise SqlError("DELIVERY_RECEIPT_COUNT_MISMATCH", 51405)
            receipts[plan_id] = {
                "sha": payload.content_sha,
                "value": strict_loads(payload.raw),
                "recorded": stamp,
            }

    def delivery_receipt(
        self, scope: str, plan_id: str, *, purpose: str | None = None
    ) -> object | None:
        require_id(plan_id, "PLN")
        if isinstance(self.store, SqlStore):
            table = self.store.resolve("focus.DeliveryReceipt")
            with self.store.transaction() as cur:
                cur.execute(
                    f"""SELECT r.Payload,r.ContentSha FROM {table} r
                    WHERE r.ScopeKey=%s AND r.AcceptedPlanId=%s AND CONVERT(varbinary(256),r.ScopeKey)=%s
                    AND (%s IS NULL OR EXISTS (SELECT 1 FROM {self.store.resolve("focus.PlanHeadHistory")} h
                        WHERE h.ScopeKey=r.ScopeKey AND h.PlanId=r.AcceptedPlanId AND h.Purpose=%s))""",
                    (scope, plan_id, bytearray(scope.encode("utf-16le")), purpose, purpose),
                )
                row = cur.fetchone()
        else:
            rc = self.store.get("history:" + scope).get("receipts", {}).get(plan_id)
            if rc and purpose is not None:
                index, _ = self._fixture_publications(scope)
                heads = index.history.get(purpose, ())
                if not any(h["plan_id"] == plan_id for h in heads):
                    return None
            row = (canonical_bytes(rc["value"]), rc["sha"]) if rc else None
        return decode_payload(*row) if row else None

    def append_evaluation(
        self,
        evaluation: Evaluation,
        expected_version: int,
        evidence: object,
        retention_days: int,
        now: datetime,
        shift: TeamShift | None = None,
    ) -> AppendResult:
        from focus.data.performance_store import write_names

        e = evaluation
        names = evidence.get("job_names") if isinstance(evidence, dict) and e.kind == "GOAL" else None
        if type(expected_version) is not int or not 0 <= expected_version < 2**63 - 1:
            raise SqlError("INVALID_INTEGER")
        ev = encode_payload(evidence)
        if ev.content_sha != e.evidence_sha:
            raise SqlError("EVIDENCE_SHA_MISMATCH", 51804)
        if type(retention_days) is not int or retention_days < 7:
            raise SqlError("KEEP_DAYS_TOO_SHORT", 51807)
        _text(e.series_key, 160, ascii_only=True)
        _text(e.scope_key, 128)
        _text(e.team, 80)
        _text(e.shift_id, 48, ascii_only=True)
        _text(e.label, 256)
        reasons = ",".join(e.status_reasons) or None
        _text(reasons, 400)
        row, jobs = _projection(e, shift, now) if shift is not None else (None, None)
        payload = encode_payload(e)
        store = self.store
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                self._check_references(e, shift, cur)
                require_exact_scope(
                    cur, store, "focus.EvaluationHead", e.scope_key, series_key=e.series_key
                )
                proc = store.resolve("focus.usp_AppendEvaluation")
                args = (
                    e.scope_key,
                    e.series_key,
                    expected_version,
                    e.evaluation_id,
                    e.kind,
                    e.revision,
                    e.supersedes,
                    e.goal_id,
                    e.team,
                    e.shift_id,
                    _stamp(e.cutoff_utc),
                    _stamp(e.knowledge_time_utc),
                    e.policy_id,
                    e.policy_sha,
                    e.policy_status,
                    e.goal_set_sha,
                    ev.content_sha,
                    bytearray(ev.payload_gzip),
                    retention_days,
                    e.status,
                    e.score,
                    e.grade,
                    *(_display(getattr(e.components, k)) for k in _COMPONENTS),
                    reasons,
                    e.label,
                    payload.content_sha,
                    bytearray(payload.raw),
                    _stamp(now),
                    canonical_bytes(row).decode() if row is not None else None,
                    canonical_bytes(jobs).decode() if jobs is not None else None,
                )
                cur.execute(f"EXEC {proc} {_params(args)}", args)
                result = AppendResult(*cur.fetchone())
                if result.appended:
                    write_names(store, cur, e.scope_key, names, e.knowledge_time_utc)
                return result
        self._check_references(e, shift)
        with store.transaction("history:" + e.scope_key) as doc:
            heads = doc.setdefault("evaluation_heads", {})
            records = doc.setdefault("evaluations", {})
            version, current = heads.get(e.series_key, [0, None])
            if expected_version != version:
                raise SqlError("HEAD_MOVED", 51801)
            if current is not None:
                prior = records[current]["value"]
                if all(
                    prior[k] == getattr(e, k) for k in ("evidence_sha", "policy_sha", "goal_set_sha")
                ):
                    return AppendResult(False, current, version, "UNCHANGED", 0)
            if e.revision != version + 1 or e.supersedes != current:
                raise SqlError("REVISION_SEQUENCE", 51802)
            if e.evaluation_id in records:
                raise SqlError("EVALUATION_ID_CONFLICT", 51805)
            if e.kind == "GOAL" and row is None:
                raise SqlError("ROW_REQUIRED", 51809)
            doc.setdefault("evidence", {}).setdefault(
                e.evidence_sha,
                {
                    "payload": ev.payload_b64,
                    "created": _stamp(now),
                    "purge_after": _stamp(now + timedelta(days=retention_days)),
                },
            )
            records[e.evaluation_id] = {
                "sha": payload.content_sha,
                "value": strict_loads(payload.raw),
                "created": _stamp(now),
            }
            outcome, count = _write_row(doc, row, jobs) if row is not None else (None, 0)
            write_names(store, doc, e.scope_key, names, e.knowledge_time_utc)
            heads[e.series_key] = [version + 1, e.evaluation_id]
            return AppendResult(True, e.evaluation_id, version + 1, outcome, count)

    def _check_references(self, e: Evaluation, shift: TeamShift | None, cur=None):
        if isinstance(self.store, SqlStore):
            name = self.store.resolve
            cur.execute(
                f"SELECT Status, SemanticSha, ContentSha FROM {name('focus.Policy')} WHERE PolicyId=%s AND Purpose='GRADING'",
                (e.policy_id,),
            )
            if cur.fetchone() != (e.policy_status, e.policy_sha, e.policy_id.removeprefix("POL-")):
                raise SqlError("EVALUATION_POLICY_MISMATCH")
            if e.goal_id is None:
                if shift and shift.plan_of_record_id:
                    cur.execute(
                        f"SELECT ScopeKey FROM {name('focus.PlanHeadHistory')} "
                        "WHERE PlanId=%s AND Purpose='EXECUTABLE' AND ScopeKey=%s",
                        (shift.plan_of_record_id, e.scope_key),
                    )
                    if cur.fetchone() != (e.scope_key,):
                        raise SqlError("ROW_EVALUATION_MISMATCH", 51810)
                return
            cur.execute(
                f"SELECT Team,ShiftId,PlanId FROM {name('focus.FrozenGoal')} WHERE ScopeKey=%s AND GoalId=%s "
                "AND CONVERT(varbinary(256),ScopeKey)=%s",
                (e.scope_key, e.goal_id, bytearray(e.scope_key.encode("utf-16le"))),
            )
            goal = cur.fetchone()
        else:
            policy = self.store.get("policies").get("policies", {}).get(e.policy_id)
            if (
                policy is None
                or policy["purpose"] != "GRADING"
                or e.policy_status != "DEMONSTRATION"
                or policy_hashes(policy) != (e.policy_sha, e.policy_id.removeprefix("POL-"))
            ):
                raise SqlError("EVALUATION_POLICY_MISMATCH")
            publication = self.store.get("publication:" + e.scope_key)
            if e.goal_id is None:
                if (
                    shift
                    and shift.plan_of_record_id
                    and not any(
                        h["plan_id"] == shift.plan_of_record_id
                        for h in publication.get("history", {}).get("EXECUTABLE", ())
                    )
                ):
                    raise SqlError("ROW_EVALUATION_MISMATCH", 51810)
                return
            g = publication.get("goals", {}).get(e.goal_id)
            if g is None:
                g = self.store.get("observations:" + e.scope_key).get("empty_goals", {}).get(e.goal_id)
            goal = (g["team"], g["shift_id"], g["plan_id"]) if g else None
        if (
            not goal
            or goal[:2] != (e.team, e.shift_id)
            or (shift and shift.plan_of_record_id != goal[2])
        ):
            raise SqlError("ROW_EVALUATION_MISMATCH", 51810)

    def current_evaluation(self, scope: str, series_key: str) -> tuple[int, Evaluation] | None:
        _text(series_key, 160, ascii_only=True)
        if isinstance(self.store, SqlStore):
            h = self.store.resolve("focus.EvaluationHead")
            e = self.store.resolve("focus.Evaluation")
            with self.store.transaction() as cur:
                cur.execute(
                    f"SELECT h.Version,e.Payload,e.ContentSha FROM {h} h JOIN {e} e "
                    "ON h.EvaluationId=e.EvaluationId AND h.ScopeKey=e.ScopeKey "
                    "AND CONVERT(varbinary(256),e.ScopeKey)=CONVERT(varbinary(256),h.ScopeKey) "
                    "WHERE h.ScopeKey=%s AND h.SeriesKey=%s AND CONVERT(varbinary(256),h.ScopeKey)=%s "
                    "AND CONVERT(varbinary(160),h.SeriesKey)=%s",
                    (
                        scope,
                        series_key,
                        bytearray(scope.encode("utf-16le")),
                        bytearray(series_key.encode("ascii")),
                    ),
                )
                row = cur.fetchone()
        else:
            doc = self.store.get("history:" + scope)
            head = doc.get("evaluation_heads", {}).get(series_key)
            if not head:
                return None
            record = doc["evaluations"][head[1]]
            row = (head[0], canonical_bytes(record["value"]), record["sha"])
        if row is None:
            return None
        result = decode_payload(row[1], row[2], Evaluation)
        if result.scope_key != scope or result.series_key != series_key or row[0] != result.revision:
            raise SqlError("ROW_EVALUATION_MISMATCH", 51810)
        return row[0], result

    def upsert_team_shift(
        self, evaluation: Evaluation, shift: TeamShift, now: datetime
    ) -> tuple[str, int]:
        e = evaluation
        row, jobs = _projection(e, shift, now)
        if isinstance(self.store, SqlStore):
            proc = self.store.resolve("focus.usp_UpsertTeamShiftPerformance")
            table = self.store.resolve("focus.Evaluation")
            with self.store.transaction() as cur:
                self._check_references(e, shift, cur)
                cur.execute(
                    f"SELECT ContentSha FROM {table} WHERE ScopeKey=%s AND EvaluationId=%s "
                    "AND CONVERT(varbinary(256),ScopeKey)=%s",
                    (e.scope_key, e.evaluation_id, bytearray(e.scope_key.encode("utf-16le"))),
                )
                if cur.fetchone() != (encode_payload(e).content_sha,):
                    raise SqlError("ROW_EVALUATION_MISMATCH", 51810)
                cur.execute(
                    f"DECLARE @o varchar(16),@n int; EXEC {proc} %s,%s,@o OUTPUT,@n OUTPUT; SELECT @o,@n",
                    (canonical_bytes(row).decode(), canonical_bytes(jobs).decode()),
                )
                return cur.fetchone()
        self._check_references(e, shift)
        with self.store.transaction("history:" + e.scope_key) as doc:
            if (
                doc.get("evaluations", {}).get(e.evaluation_id, {}).get("sha")
                != encode_payload(e).content_sha
            ):
                raise SqlError("ROW_EVALUATION_MISMATCH", 51810)
            return _write_row(doc, row, jobs)
