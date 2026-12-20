"""Opt-in synthetic measurement of static work shared by one optimizer's passes."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from os import getpid
from threading import get_ident
from types import MappingProxyType
from weakref import WeakKeyDictionary

from focus.ids import digest_id

_current = ContextVar("focus_synthetic_decode_reuse", default=None)
_MAX_FRONTIER = 128 << 20


@dataclass(frozen=True, slots=True)
class _Initial:
    """Ordered immutable pairs, before any phase leaves the heap."""

    satisfied: tuple
    milestones: tuple
    conditional: tuple
    causes: tuple
    remaining: tuple
    blocked_by: tuple
    roots: tuple

    @classmethod
    def capture(cls, decoder, causes, remaining, blocked_by, limit):
        parts = (
            decoder.result.satisfied,
            decoder.result.milestones,
            decoder.conditional,
            causes,
            remaining,
            blocked_by,
        )
        # Charge a tuple, two slots, a possible new count and resize slack per
        # entry. Phase, blocker and milestone IDs refer to existing context data.
        # No speculative copy before the check, even for the all-roots case.
        charge = 4096 + 160 * sum(map(len, parts)) + 16 * len(remaining)
        if charge > limit:
            return None, 0
        return cls(
            *(tuple(part.items()) for part in parts),
            tuple(ident for ident, count in remaining.items() if not count),
        ), charge

    def restore(self, decoder):
        decoder.result.satisfied = dict(self.satisfied)
        decoder.result.milestones = dict(self.milestones)
        decoder.part_floor = dict(self.milestones)
        decoder.conditional = dict(self.conditional)
        return dict(self.causes), dict(self.remaining), dict(self.blocked_by)


class _Readiness:
    """Isolate initial counts from qualification lookup and assignment hashing."""

    def __init__(self, optimizer, trial):
        ctx = optimizer.ctx
        self.scope = self._identity(optimizer)
        self.snapshot = ctx.snapshot
        self.frontier = None
        self.trial = trial

    @staticmethod
    def _identity(optimizer):
        c = optimizer.ctx
        return (
            c,
            c.snapshot,
            c.policy,
            c.purpose,
            c.eligibility,
            c.shifts,
            c.job_phases,
            c.open_phases,
            c.releases,
            c.preds,
            c.partners,
            c._anchors,
            c._placeability,
            c._release_floors,
            optimizer.defense,
            optimizer.committed,
            optimizer.defended,
            optimizer.hints,
            optimizer.decision,
            optimizer.repair,
        )

    def matches(self, optimizer):
        current = self._identity(optimizer)
        return all(a is b for a, b in zip(self.scope, current, strict=True))

    def remember(self, decoder, causes, remaining, blocked_by):
        self.frontier, size = _Initial.capture(decoder, causes, remaining, blocked_by, self.trial.limit)
        self.trial.peak_charge = max(size, self.trial.peak_charge)
        if self.frontier is None:
            self.trial.over_budget += 1


@dataclass(frozen=True, slots=True)
class _Frontier:
    """Facts at the cut, before the first phase leaves the heap."""

    satisfied: MappingProxyType
    milestones: MappingProxyType
    conditional: MappingProxyType
    causes: MappingProxyType
    remaining: MappingProxyType
    blocked_by: MappingProxyType
    roots: tuple[str, ...]

    @classmethod
    def capture(cls, decoder, causes, remaining, blocked_by):
        # IDs, reasons and minutes are immutable. Hold no mutable result or ledger.
        result = decoder.result
        return cls(
            MappingProxyType(result.satisfied.copy()),
            MappingProxyType(result.milestones.copy()),
            MappingProxyType(decoder.conditional.copy()),
            MappingProxyType(causes.copy()),
            MappingProxyType(remaining.copy()),
            MappingProxyType(blocked_by.copy()),
            tuple(ident for ident, count in remaining.items() if not count),
        )

    def restore(self, decoder):
        decoder.result.satisfied = self.satisfied.copy()
        decoder.result.milestones = self.milestones.copy()
        decoder.part_floor = self.milestones.copy()
        decoder.conditional = self.conditional.copy()
        return self.causes.copy(), self.remaining.copy(), self.blocked_by.copy()


class _Static:
    def __init__(self, ctx):
        self.ctx = ctx
        self.snapshot = ctx.snapshot
        self.purpose = ctx.purpose
        self.eligibility = ctx.eligibility
        self.shifts = ctx.shifts
        self.frontier = None
        self.assignment_ids = {}
        self.qualified = {}
        self.applicable = {}
        self.coverage = {}

    def matches(self, ctx):
        return (
            self.ctx is ctx
            and self.snapshot is ctx.snapshot
            and self.purpose == ctx.purpose
            and self.eligibility is ctx.eligibility
            and self.shifts is ctx.shifts
        )

    def assignment_id(self, phase):
        # Snapshot, phase and ordinal fully determine this identifier. No
        # information about the booked time or crew is retained here.
        ident = self.assignment_ids.get(phase)
        if ident is None:
            ident = self.assignment_ids[phase] = digest_id("ASG", (self.snapshot.id, phase, 1))
        return ident

    def remember(self, decoder, causes, remaining, blocked_by):
        self.frontier = _Frontier.capture(decoder, causes, remaining, blocked_by)

    def bind(self, search):
        # Only static, bounded qualification memo tables. Ranks, availability,
        # travel, free intervals, activation limits and bookings stay per pass.
        cache = search._cache
        if cache is not None:
            cache._qualified = self.qualified
            cache._applicable = self.applicable
            cache._coverage = self.coverage


class _Trial:
    def __init__(self, limit=None):
        self.owner = (getpid(), get_ident())
        self.limit = limit
        self.peak_charge = self.over_budget = 0
        self.caches = WeakKeyDictionary()
        self.builds = self.reuses = self.non_fixture = 0

    def receipt(self):
        counts = {"builds": self.builds, "reuses": self.reuses, "non_fixture": self.non_fixture}
        if self.limit is not None:
            counts.update(limit=self.limit, peak_charge=self.peak_charge, over_budget=self.over_budget)
        return counts


def _for_optimizer(optimizer):
    trial = _current.get()
    if trial is None:
        return None
    ctx = optimizer.ctx
    if ctx.snapshot.namespace != "FIXTURE" or trial.owner != (getpid(), get_ident()):
        trial.non_fixture += 1
        trial.caches.pop(optimizer, None)
        return None
    cache = trial.caches.get(optimizer)
    if trial.limit is not None:
        from focus.engine.model import EngineContext

        if type(ctx) is not EngineContext:
            trial.caches.pop(optimizer, None)
            return None
        if cache is None or not cache.matches(optimizer):
            trial.caches[optimizer] = cache = _Readiness(optimizer, trial)
    elif cache is None or not cache.matches(ctx):
        trial.caches[optimizer] = cache = _Static(ctx)
    if cache.frontier is None:
        trial.builds += 1
    else:
        trial.reuses += 1
    return cache


def _one_run(method):
    @wraps(method)
    def run(optimizer):
        trial = _current.get()
        if trial is None:
            return method(optimizer)
        trial.caches.pop(optimizer, None)
        try:
            return method(optimizer)
        finally:
            trial.caches.pop(optimizer, None)

    return run


def _failed(optimizer):
    if trial := _current.get():
        trial.caches.pop(optimizer, None)


@contextmanager
def _install(trial):
    token = _current.set(trial)
    try:
        yield trial
    finally:
        _current.reset(token)
        trial.caches.clear()


def enabled():
    """The previous combined study, including assignment and qualification caches."""
    return _install(_Trial())


def readiness_only(*, limit=64 << 20):
    """Synthetic trial. No policy, environment or operational switch."""
    if type(limit) is not int or not 0 < limit <= _MAX_FRONTIER:
        raise ValueError("INVALID_FRONTIER_BUDGET")
    return _install(_Trial(limit))
