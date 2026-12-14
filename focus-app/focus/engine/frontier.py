"""Incremental rare-qualification counts for the decoder's current ready work."""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from focus.data.pools import Pool
    from focus.engine.model import EngineContext


@dataclass(slots=True)
class _PoolReserve:
    pool: Pool
    shift_bit: int
    counts: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class _Coverage:
    """Count distinct active masks covering each shift for one team and bundle.

    Bit i in plane j is bit j of shift i's count. One addition or removal
    updates all affected shifts together, with no scan of other masks or
    people. Only a zero crossing can change the set of rare bundles.
    """

    covered: int = 0
    planes: list[int] = field(default_factory=list)

    def change(self, mask, delta):
        remaining = mask
        for i, plane in enumerate(self.planes):
            self.planes[i] = updated = plane ^ remaining
            # Adding carries at prior one bits. Removing borrows at prior zeros.
            remaining &= plane if delta > 0 else updated
            if not remaining:
                break
        if remaining:
            if delta < 0:
                raise AssertionError("READY_MASK_UNDERFLOW")
            self.planes.append(remaining)
        if delta > 0:
            changed = mask & ~self.covered
            self.covered |= mask
        else:
            changed = mask
            for plane in self.planes:
                changed &= ~plane
                if not changed:
                    break
            self.covered ^= changed
        return changed


class ReadyReserve(Mapping[tuple[str, str], int]):
    """Count distinct rare bundles without revisiting the queue after every placement.

    A phase contributes to a pool if the line calendar admits that shift and
    the job floor is no later than its cutoff. Both facts are fixed for the
    snapshot. Equal team, bundle and eligible-shift mask imply interchangeable
    contributions to this preference only. The decoder still places each
    phase individually, with its own predecessor bounds, demand and evidence.
    """

    def __init__(self, ctx: EngineContext):
        self.ctx = ctx
        self._proofs = {}
        self._roles = {}
        self._bundles = []
        shifts = sorted(ctx.shifts.values(), key=lambda s: s.cutoff_instant)
        cutoffs = [s.cutoff_instant for s in shifts]
        self._bits = {s.id: 1 << i for i, s in enumerate(shifts)}
        calendars, ordinals, classes = {}, {}, {}
        for phase in ctx.open_phases:
            requirement = ctx.eligibility.requirements[phase.job]
            if requirement.state == "unknown":
                continue
            for role in phase.role_demands:
                b = role.bundle
                if role.count <= 0 or not b or b.census == "unknown" or role.team is None:
                    continue
                # Equal codes with distinct approved groups are distinct bundles.
                groups = requirement.groups if role.role == "MECHANIC" else ()
                key = (role.role, b.census, b.groups, groups)
                ordinal = ordinals.setdefault(key, len(ordinals))
                if ordinal == len(self._bundles):
                    self._bundles.append(b)
                if phase.line not in calendars:
                    calendars[phase.line] = sum(
                        self._bits[s.id]
                        for s in shifts
                        if ctx.calendar.eligible(phase.line, s).status == "allowed"
                    )
                first = bisect_left(cutoffs, ctx.job_floor(phase.job)[0])
                mask = calendars[phase.line] & (-1 << first)
                group = (role.team, ordinal, mask)
                self._roles[phase.id] = classes.setdefault(group, group)
        self.reset()

    def reset(self):
        # Only static evidence survives cancellation or a new trial decode.
        self._ready = set()
        self._multiplicity = {}
        self._demand = defaultdict(dict)
        self._views = defaultdict(dict)

    def _holders(self, pool, ordinal):
        token = pool.id, ordinal
        if token not in self._proofs:
            if len(self._proofs) >= 32768:
                self._proofs.clear()
            ctx = self.ctx
            shift = ctx.shifts[pool.shift_id]
            window = shift.start, max([shift.end, *(b for _, b in shift.ot_windows)])
            self._proofs[token] = (
                ctx.eligibility.rare_holders(
                    ctx.pool_members(pool.id), self._bundles[ordinal], window, ctx._rare_max
                )
                or ()
            )
        return self._proofs[token]

    def _adjust(self, view, ordinal, delta):
        # Only first / last coverage of this bundle changes any person's rank.
        for person in self._holders(view.pool, ordinal):
            n = view.counts.get(person, 0) + delta
            if n:
                view.counts[person] = n
            else:
                del view.counts[person]

    def update_ready(self, added, removed):
        for ids, delta in ((removed, -1), (added, 1)):
            for ident in ids:
                group = self._roles.get(ident)
                if group is None:
                    if ident not in self.ctx.phases:
                        raise KeyError(ident)
                    continue
                if (ident in self._ready) == (delta > 0):
                    continue
                if delta > 0:
                    self._ready.add(ident)
                else:
                    self._ready.remove(ident)
                team, ordinal, mask = group
                if not mask:
                    continue
                previous = self._multiplicity.get(group, 0)
                current = previous + delta
                if current:
                    self._multiplicity[group] = current
                    if previous:
                        continue
                else:
                    del self._multiplicity[group]
                demand = self._demand[team]
                coverage = demand.get(ordinal)
                if coverage is None:
                    demand[ordinal] = coverage = _Coverage()
                changed = coverage.change(mask, delta)
                if not coverage.covered:
                    del demand[ordinal]
                if changed:
                    for view in self._views.get(team, {}).values():
                        if view.shift_bit & changed:
                            self._adjust(view, ordinal, delta)

    def for_shift(self, shift, phase_ids):
        """Explicit, already filtered frontier for the single-shift crew service."""
        teams = defaultdict(set)
        for ident in phase_ids:
            if ident not in self.ctx.phases:
                raise KeyError(ident)
            if ident in self._roles:
                team, ordinal, _ = self._roles[ident]
                teams[team].add(ordinal)
        for team, ordinals in teams.items():
            pool = self.ctx.pool_for(team, shift)
            if pool is not None:
                counts = Counter()
                for ordinal in ordinals:
                    counts.update(self._holders(pool, ordinal))
                for person, n in counts.items():
                    yield (person, shift.id), n

    def _current(self, pool_id):
        pool = self.ctx.pools[pool_id]
        views = self._views[pool.team]
        view = views.get(pool_id)
        if view is None:
            view = _PoolReserve(pool, self._bits[pool.shift_id])
            for ordinal, coverage in self._demand[pool.team].items():
                if coverage.covered & view.shift_bit:
                    self._adjust(view, ordinal, 1)
            views[pool_id] = view
        return view.counts

    def get(self, key, default=None):
        # Most people hold no scarce bundle. Avoid raising KeyError in that case.
        person, shift_id = key
        pool_id = self.ctx._book.person_pool(person, shift_id)
        if pool_id is None:
            return default
        return self._current(pool_id).get(person, default)

    def __getitem__(self, key):
        count = self.get(key)
        if count is None:
            raise KeyError(key)
        return count

    def __iter__(self):
        for pool in self.ctx.pools.values():
            if self._demand.get(pool.team):
                for person in sorted(self._current(pool.id)):
                    yield person, pool.shift_id

    def __len__(self):
        return sum(1 for _ in self)
