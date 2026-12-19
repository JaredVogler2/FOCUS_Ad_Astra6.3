"""Opt-in synthetic measurement of static work shared by one optimizer's passes."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from types import MappingProxyType
from weakref import WeakKeyDictionary

from focus.ids import digest_id

_current = ContextVar("focus_synthetic_decode_reuse", default=None)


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

    def bind(self, search):
        # Only static, bounded qualification memo tables. Ranks, availability,
        # travel, free intervals, activation limits and bookings stay per pass.
        cache = search._cache
        if cache is not None:
            cache._qualified = self.qualified
            cache._applicable = self.applicable
            cache._coverage = self.coverage


class _Trial:
    def __init__(self):
        self.caches = WeakKeyDictionary()
        self.builds = self.reuses = self.non_fixture = 0

    def receipt(self):
        return {"builds": self.builds, "reuses": self.reuses, "non_fixture": self.non_fixture}


def _for_optimizer(optimizer):
    trial = _current.get()
    if trial is None:
        return None
    ctx = optimizer.ctx
    if ctx.snapshot.namespace != "FIXTURE":
        trial.non_fixture += 1
        return None
    cache = trial.caches.get(optimizer)
    if cache is None or not cache.matches(ctx):
        trial.caches[optimizer] = cache = _Static(ctx)
    if cache.frontier is None:
        trial.builds += 1
    else:
        trial.reuses += 1
    return cache


@contextmanager
def enabled():
    """No environment, policy or live worker switch. Nested trials start cold."""
    trial = _Trial()
    token = _current.set(trial)
    try:
        yield trial
    finally:
        _current.reset(token)
        trial.caches.clear()
