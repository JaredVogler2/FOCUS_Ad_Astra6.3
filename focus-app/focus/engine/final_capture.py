"""Private, single-use experiment for the unsigned bytes of one validated worker winner."""

from dataclasses import fields
from datetime import UTC, date, datetime
from decimal import Decimal
from fractions import Fraction
from io import BytesIO
from types import MappingProxyType

from focus import plan_wire
from focus.codec import canonical_bytes
from focus.contracts.planning import Assignment, CandidatePlan, CommitmentResult, CrewRole, Duty
from focus.economics.types import Completion, CostSummary, LineCost, WeightRecord
from focus.engine.max.optimizer.orchestrator import SchedulingError, StageMetric
from focus.engine.max.optimizer.planning import ShiftRef
from focus.ids import JobKey, PersonKey, PhaseKey, PoolKey

# Record.__post_init__ permits opaque frozen dataclasses. Frozen alone says
# nothing about nested aliases. Only walk the closed worker projections here.
_FIELDS = {
    cls: tuple(f.name for f in fields(cls))
    for cls in (
        CandidatePlan,
        Assignment,
        CrewRole,
        Duty,
        CommitmentResult,
        JobKey,
        PhaseKey,
        PersonKey,
        PoolKey,
        Completion,
        CostSummary,
        LineCost,
        WeightRecord,
        StageMetric,
        ShiftRef,
    )
    if cls.__dataclass_params__.frozen and "__slots__" in vars(cls)
}
_SCALARS = {str, int, bool, type(None), Decimal, date}
_END = object()
_MAX_REFERENCES = 1 << 24


class _Unsupported(Exception):
    pass


def _walk(value, emit):
    """Pin immutable leaves, container types, sequence boundaries and every record field."""
    cls = type(value)
    if cls in _SCALARS or (cls is datetime and value.tzinfo is UTC):
        emit(value)
    elif cls is Fraction and type(value.numerator) is type(value.denominator) is int:
        emit(cls)
        emit(value.numerator)
        emit(value.denominator)
    elif cls in (tuple, frozenset):
        emit(cls)
        for item in value:
            _walk(item, emit)
        emit(_END)
    elif cls is MappingProxyType:
        emit(cls)
        for key, item in value.items():
            if type(key) is not str:
                raise _Unsupported
            emit(key)
            _walk(item, emit)
        emit(_END)
    elif cls in _FIELDS:
        emit(cls)
        for name in _FIELDS[cls]:
            _walk(getattr(value, name), emit)
    else:
        raise _Unsupported


def _binding(plan, snapshot, purpose):
    return (
        snapshot.id,
        snapshot.content_sha,
        snapshot.source_run_id,
        snapshot.scope,
        snapshot.policy_id,
        snapshot.policy.semantic_sha,
        purpose,
        plan.id,
        plan.sha,
        plan.receipt.get("candidate_encoding"),
    )


class FinalCapture:
    """No wire option, shared storage or cross-worker lifetime. Overflow keeps hashing."""

    def __init__(self, worker, cap):
        if type(cap) is not int or cap <= 0:
            raise ValueError("INVALID_CAPTURE_LIMIT")
        self.worker = (worker.run_id, worker.scope_key)
        self.cap = cap
        self.consumed = False
        self.close()

    def close(self):
        buffer = getattr(self, "buffer", None)
        if buffer is not None:
            buffer.close()
        self.buffer = self.leaves = self.candidate = self.binding = self.digests = self.proof = None
        self.length = 0

    def start(self, plan, snapshot, purpose):
        if self.consumed or self.buffer is not None:
            raise SchedulingError("CAPTURE_ALREADY_USED")
        leaves = []

        def retain(value):
            if len(leaves) >= _MAX_REFERENCES:
                raise _Unsupported
            leaves.append(value)

        try:
            _walk(plan, retain)
        except _Unsupported:
            return None
        self.leaves = leaves
        self.candidate = plan
        self.binding = _binding(plan, snapshot, purpose)
        self.buffer = BytesIO()
        return self

    def write(self, chunk):
        if self.buffer is None:
            return
        if len(chunk) > self.cap - self.length:
            self.close()
            return
        self.length += self.buffer.write(chunk)

    def hashed(self, payload_sha, record_sha):
        if self.buffer is not None:
            self.digests = (payload_sha, record_sha)

    def bind(self, check):
        if not check.valid or check.violations or check.required_skips:
            self.close()
        elif self.buffer is not None:
            if check.kind != "FINAL" or self.digests != (check.plan_sha, check.content_sha):
                self.close()
                raise SchedulingError("CANDIDATE_HASH_MISMATCH")
            self.proof = canonical_bytes(check)

    def _unchanged(self, plan):
        leaves = iter(self.leaves)
        missing = object()

        def match(value):
            if next(leaves, missing) is not value:
                raise _Unsupported

        try:
            _walk(plan, match)
        except _Unsupported:
            return False
        return next(leaves, missing) is missing

    def take(self, worker, plan, check, snapshot, purpose, limit):
        """Use only after the ordinary whole-batch gate. The caller still hashes the bytes."""
        if self.consumed:
            raise SchedulingError("CAPTURE_ALREADY_USED")
        self.consumed = True
        try:
            if self.buffer is None:
                return None
            if (
                self.worker != (worker.run_id, worker.scope_key)
                or plan is not self.candidate
                or self.binding != _binding(plan, snapshot, purpose)
                or self.proof != canonical_bytes(check)
                or self.digests != (plan.sha, check.content_sha)
                or not self._unchanged(plan)
            ):
                raise SchedulingError("CANDIDATE_HASH_MISMATCH")
            raw = self.buffer.getvalue()
            if len(raw) != self.length or self.length > self.cap:
                raise SchedulingError("CANDIDATE_HASH_MISMATCH")
            # A smaller repository cap must retain its original rejection semantics.
            return (*self.digests, next(plan_wire.bounded((raw,), limit)))
        finally:
            self.close()
