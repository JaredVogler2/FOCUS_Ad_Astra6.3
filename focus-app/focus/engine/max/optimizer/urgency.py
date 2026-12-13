"""Phase ordering hints for economic redispatch. Only the fleet evaluator prices a plan."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping
from heapq import nsmallest
from typing import TYPE_CHECKING

from focus.policy import Policy, PolicyError

if TYPE_CHECKING:
    from focus.contracts.runs import Phase
    from focus.economics.registry import EconomicsRegistry
    from focus.economics.types import WeightRecord
    from focus.engine.model import EngineContext

LONG_WAIT_MINUTES = 480
LONG_WAIT_FOCUS = 40

# round(exp(-i/4) * 10**6), i = 0..58. Pinned integers keep floating-point
# exponentiation out of the ordering path. The policy identifies this table.
COD_DECAY = (
    1000000,
    778801,
    606531,
    472367,
    367879,
    286505,
    223130,
    173774,
    135335,
    105399,
    82085,
    63928,
    49787,
    38774,
    30197,
    23518,
    18316,
    14264,
    11109,
    8652,
    6738,
    5248,
    4087,
    3183,
    2479,
    1930,
    1503,
    1171,
    912,
    710,
    553,
    431,
    335,
    261,
    203,
    158,
    123,
    96,
    75,
    58,
    45,
    35,
    28,
    21,
    17,
    13,
    10,
    8,
    6,
    5,
    4,
    3,
    2,
    2,
    1,
    1,
    1,
    1,
    1,
)


def _step_minutes(policy: Policy) -> int:
    if policy.str("economics.cod_decay_table") != "ROUND_EXP_MINUS_I_OVER_4_MILLIONTHS_I_0_TO_58":
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "economics.cod_decay_table")
    step = policy.int("economics.cod_step_minutes")
    if step <= 0:
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "economics.cod_step_minutes")
    return step


class OpenClock:
    """Index the line's actual open regular windows for repeated backwards queries.

    A physical minute belongs to the line once, even if two shifts overlap.
    Crew limits, protected breaks and overtime are never added as extra time.
    """

    def __init__(self, ctx: EngineContext, line: int):
        self._line = line
        self._tails = ctx.tails
        self._cutoff = ctx.cutoff_minute
        starts, ends, totals = [], [], []
        total = 0
        windows = sorted((a, b) for shift in ctx.line_shifts(line) for a, b in shift.regular_windows)
        for start, end in windows:
            start = max(start, ends[-1] if ends else self._cutoff)
            if start >= end:
                continue
            starts.append(start)
            ends.append(end)
            total += end - start
            totals.append(total)
        self._starts, self._ends, self._totals = starts, ends, totals

    def latest_start(self, phase: Phase, due: int) -> int:
        """Subtract a tail in open time, then recover the corresponding physical UTC minute.

        If the admitted horizon cannot fit the tail, it has no slack. Returning
        the cut in that case is an urgency bound, never permission to place.
        """
        if phase.line != self._line:
            raise ValueError("PHASE_LINE_MISMATCH")
        tail = self._tails[phase.id]
        if type(tail) is not int or tail < 0:
            raise ValueError("INVALID_CPM_TAIL")
        if not tail:
            return due
        last = bisect_right(self._starts, due) - 1
        if last < 0:
            return min(self._cutoff, due)
        before_due = self._totals[last] - max(0, self._ends[last] - due)
        offset = before_due - tail
        if offset < 0:
            return self._cutoff
        # Right bias chooses the next open minute at an exact break boundary.
        window = bisect_right(self._totals, offset)
        return self._ends[window] - (self._totals[window] - offset)


def cost_of_delay(
    ctx: EngineContext,
    registry: EconomicsRegistry,
    seed,
    weights: Mapping[int, WeightRecord],
) -> dict[str, int]:
    """Assign integer priority to open phases with a known positive marginal cost."""
    step = _step_minutes(ctx.policy)
    start_of = getattr(seed, "start_of", None)
    clocks = {}
    result = {}
    for phase in ctx.open_phases:
        line = phase.line
        weight = weights.get(line)
        if weight is None or weight.status != "WEIGHTED":
            continue
        marginal = weight.marginal_cents
        if marginal is None or marginal <= 0:
            continue
        term = registry.economics.get(line)
        if term is None or term.due_minute is None:
            continue
        clock = clocks.get(line)
        if clock is None:
            clocks[line] = clock = OpenClock(ctx, line)
        latest = clock.latest_start(phase, term.due_minute)
        if start_of is None:
            placed = seed.placements.get(phase.id)
            earliest = placed.start if placed is not None else None
        else:
            earliest = start_of(phase)
        if earliest is None:
            earliest = ctx.cutoff_minute
        index = max(0, latest - earliest) // step
        decay = COD_DECAY[index] if index < len(COD_DECAY) else 0
        result[phase.id] = marginal.numerator * decay // marginal.denominator
    return result


def long_waits(decode, focus: int = LONG_WAIT_FOCUS) -> tuple[str, ...]:
    """Rank phase IDs by wait beyond eight hours, then by stable ID for equal waits."""
    candidates = (
        (-minutes, phase) for phase, minutes in decode.waits.items() if minutes > LONG_WAIT_MINUTES
    )
    return tuple(phase for _, phase in nsmallest(focus, candidates))
