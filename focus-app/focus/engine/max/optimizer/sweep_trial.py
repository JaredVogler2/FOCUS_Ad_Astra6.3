"""Explicit, fixture-only measurement of candidate_starts. Never imports a wheel."""

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar

from focus.native import PROTOCOL

# The ordinary scheduler pays only a context lookup. No environment or CLI switch.
current = ContextVar("focus_synthetic_start_sweep", default=None)
_FALLBACKS = (
    "unavailable",
    "unsupported_role",
    "unsupported_input",
    "invalid_result",
    "kernel_error",
    "non_fixture",
)


def _valid(answer, first, last, regular):
    """Check the whole wire result before yielding a start or recording a miss."""
    if type(answer) is not tuple or len(answer) != 2:
        return False
    possible, spans = answer
    if type(possible) is not bool or type(spans) is not list or len(spans) > 4096:
        return False
    if not spans:
        return True  # Feasible minutes may all be in protected breaks.
    if not possible:
        return False
    previous, i = first - 1, 0
    for pair in spans:
        if type(pair) is not tuple or len(pair) != 2:
            return False
        a, b = pair
        if type(a) is not int or type(b) is not int or not previous < a < b <= last + 1:
            return False
        # Adjacent regular windows may form one continuous span.
        while i < len(regular) and regular[i][1] <= a:
            i += 1
        if i == len(regular) or a < regular[i][0]:
            return False
        while regular[i][1] < b:
            end = regular[i][1]
            i += 1
            if i == len(regular) or regular[i][0] != end:
                return False
        previous = b
    return True


class _Trial:
    def __init__(self, kernel):
        self.calls = Counter()
        protocol = getattr(kernel, "PROTOCOL", None)
        self._sweep = None
        self.reason = "NATIVE_UNAVAILABLE"
        if kernel is not None:
            if type(protocol) is not int or protocol != PROTOCOL:
                self.reason = "NATIVE_PROTOCOL_MISMATCH"
            elif callable(sweep := getattr(kernel, "candidate_starts", None)):
                self._sweep = sweep
                self.reason = None

    def receipt(self):
        """Report this component only. Scheduler receipts and candidates stay unchanged."""
        used = self.calls["rust"] > 0
        return {
            "scope": "SYNTHETIC_START_SWEEP",
            "requested": "native",
            "available": self._sweep is not None,
            "used": "native" if used else "python",
            "reason": None if used else self.reason or "NO_NATIVE_SWEEP",
            "protocol": PROTOCOL,
            "fallbacks": sum(self.calls[name] for name in _FALLBACKS),
            "calls": dict(self.calls),
        }

    def attempt(
        self, ctx, ledger, phase, shift, people, active, room, first, last, window, cache, free
    ):
        """Use the validated Python roster and windows. None resumes the reference sweep."""
        if getattr(getattr(ctx, "snapshot", None), "namespace", None) != "FIXTURE":
            self.calls["non_fixture"] += 1
            return None
        if self._sweep is None:
            self.calls["unavailable"] += 1
            return None
        role = phase.role_demands[0]
        if len(people) > 1024 or last - first >= 4096:
            self.calls["unsupported_input"] += 1
            return None
        intervals = cache.intervals if cache else ctx.eligibility.bundle_intervals
        members = []
        # Later seats cannot add starts once a simultaneous, activation-safe
        # subset covers every minute up to the qualification end bound. This
        # only shortens the wire input. Crew selection still ranks everyone.
        full = full_active = 0
        stop = min(last + 1, window[1] - phase.elapsed_minutes + 1)
        for person in people:
            held = intervals(person, role.bundle, window)
            if held:
                ranges = (
                    cache.free(person, shift, phase, first, last + 1)
                    if cache
                    else tuple(free(ledger, person, shift, phase, first, last + 1))
                )
                activated = person in active
                members.append((activated, ranges, held))
                if ranges and ranges[0][0] <= first < stop <= ranges[0][1] and held == (window,):
                    full += 1
                    full_active += activated
                    if full >= role.count and full_active + room >= role.count:
                        break
        bounds = first, last, phase.elapsed_minutes, role.count, room
        try:
            answer = self._sweep(bounds, shift.regular_windows, tuple(members))
        except (ArithmeticError, ImportError, OSError, RuntimeError, TypeError, ValueError):
            # Only the optional wheel can fail over. Policy/ledger errors propagate.
            self.calls["kernel_error"] += 1
            return None
        if answer is None:
            self.calls["unsupported_input"] += 1
            return None
        if not _valid(answer, first, last, shift.regular_windows):
            self.calls["invalid_result"] += 1
            return None
        self.calls["rust"] += 1
        return answer


@contextmanager
def enabled(kernel):
    """Scope an explicit synthetic benchmark to this context, including nested use."""
    trial = _Trial(kernel)
    token = current.set(trial)
    try:
        yield trial
    finally:
        current.reset(token)
