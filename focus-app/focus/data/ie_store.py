"""Append-only IE proposals. Only non-sensitive metadata is displayed to users."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from focus.codec import canonical_bytes
from focus.data.fixture_store import FixtureStore
from focus.data.sourcetime import parse_datetime
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.timebase import as_utc


@dataclass(frozen=True, slots=True)
class Proposal:
    scope: str
    job: str
    revision: str
    kind: str
    requested_by: str
    requested_at: datetime
    reason: str
    correction: str

    @property
    def id(self):
        return digest_id("IER", (self.scope, self.job, self.revision, self.requested_at))

    def _fixture(self, store, insert):
        slot = "ie-reviews:" + self.scope
        public = {
            "review_id": self.id,
            "job_id": self.job,
            "standard_revision": self.revision,
            "kind": self.kind,
            "requested_at": as_utc(self.requested_at).isoformat(),
            "affects_issued_goals": False,
        }
        private = {
            "requested_by": self.requested_by,
            "reason": self.reason,
            "proposed_correction": self.correction,
        }

        def present(doc):
            summary = doc.get("reviews", {}).get(self.id)
            details = doc.get("proposals", {}).get(self.id)
            if summary is None and details is None:
                return False
            if summary != public or details != private:
                raise SqlError("IDEMPOTENCY_CONFLICT")
            return True

        if not insert:
            return present(store.get(slot))
        with store.transaction(slot) as doc:
            if not present(doc):
                doc.setdefault("reviews", {})[self.id] = public
                doc.setdefault("proposals", {})[self.id] = private
        return True

    def _sql(self, store, insert):
        table = store.resolve("focus.IEReview")
        payload = canonical_bytes({"reason": self.reason, "proposed_correction": self.correction})
        fields = self.id, self.scope, self.job, self.revision, self.kind, self.requested_by
        stamp = as_utc(self.requested_at).replace(tzinfo=None)
        columns = (
            "IEReviewId,ScopeKey,JobId,StandardRevision,ProposalKind,RequestedBy,"
            "RequestedAtUtc,AffectsIssuedGoals,Payload"
        )
        with store.transaction() as cur:

            def present():
                cur.execute(
                    f"SELECT {columns} FROM {table} WITH (HOLDLOCK) WHERE IEReviewId=%s",
                    (self.id,),
                )
                row = cur.fetchone()
                if row is None:
                    return False
                if row[:6] != fields or parse_datetime(row[6]) != stamp or row[7] or row[8] != payload:
                    raise SqlError("IDEMPOTENCY_CONFLICT")
                return True

            if present():
                return True
            if not insert:
                return False
            cur.execute(
                f"INSERT INTO {table} ({columns}) VALUES (%s,%s,%s,%s,%s,%s,%s,0,%s)",
                (*fields, stamp.isoformat(timespec="microseconds"), bytearray(payload)),
            )
            if not present():
                raise SqlError("IE_REVIEW_READBACK_FAILED")
            return True

    def persist(self, store, *, insert: bool):
        """Exact readback prevents a same-instant collision from replacing a proposal."""
        if isinstance(store, FixtureStore):
            return self._fixture(store, insert)
        return self._sql(store, insert)
