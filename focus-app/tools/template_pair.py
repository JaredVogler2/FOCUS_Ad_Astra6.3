"""A two-cut, in-memory fixture source experiment. Never a stage receipt or an app cache."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from os import getpid
from sys import getsizeof
from threading import get_ident
from types import MappingProxyType

from focus.calendar import ShiftPolicy, local_date_of, shifts_between
from focus.codec import content_sha256
from focus.data import graph_template as graph
from focus.data.registry import REGISTRY
from focus.data.source_values import RowHasher
from focus.timebase import from_minute, to_minute
from tools import order_refresh as orders
from tools.order_delta import _cut, _require

_VERSION = 1
_LIMIT = 32 << 20
_MIN_KEYS = 4096


def _next_cut(at, policy):
    """No fixed UTC offset assumptions at a day or DST boundary."""
    shifts = ShiftPolicy.from_policy(policy)
    lead = policy.int("pipeline.cut_lead_before_shift_minutes")
    start = to_minute(at) + lead
    day = local_date_of(start, shifts)
    local = shifts_between(day, day + timedelta(days=1), shifts, policy.scope)
    if not any(shift.start == start for shift in local):
        return None
    return from_minute(next(shift.start for shift in local if shift.start > start) - lead)


def _ordered(capture):
    spec = REGISTRY[capture.dataset]
    hasher = RowHasher(spec.projection)
    for row in capture.rows:
        hasher.add(row)
    _require(capture.captured and hasher.hexdigest() == capture.content_sha, "DATASET_HASH_MISMATCH")
    return capture.content_sha


def _size(key, template):
    # Charge each referenced scalar in full even when interned across rules.
    # Include the tuple, typed arcs, dictionary resize slack and model/successor keys.
    return (
        256
        + getsizeof(key)
        + sum(map(getsizeof, key))
        + getsizeof(template)
        + sum(getsizeof(arc) + sum(map(getsizeof, arc)) for arc in template)
    )


def _identity(ctx, pnet, proof):
    policy = ctx.policy
    return (
        _VERSION,
        ctx.run.scope,
        proof["generation"],
        proof["revisions"]["pnet_dag"],
        _ordered(pnet),
        pnet.query_sha,
        pnet.schema_sha,
        ctx.admission_revision,
        policy.policy_id,
        policy.revision,
        policy.semantic_sha,
        content_sha256(
            (
                policy.map("edges.relationship_map"),
                policy.map("edges.hard_flag_map"),
                policy.bool("edges.advisory_mandatory"),
                policy.raw("edges.concurrent_mode"),
                policy.raw("edges.nonconcurrent_mode"),
            )
        ),
    )


@dataclass(frozen=True, slots=True)
class _Bundle:
    key: tuple
    proof_sha: str
    expected: datetime
    entries: Mapping[tuple[str, str], tuple[graph._Direct, ...]] = field(repr=False)
    charged_bytes: int


@dataclass(slots=True)
class Counts:
    hits: int = 0
    compiled: int = 0
    fallbacks: int = 0
    entries: int = 0
    charged_bytes: int = 0
    evicted: bool = False


class _Trial:
    def __init__(self, body, base, previous, first, budget, owner):
        self.body, self.base = body, base
        self.previous, self.first = previous, first
        self.budget, self.owner = budget, owner
        self.counts = Counts()
        self.pending = self.run_id = None
        self.accepted = False

    @contextmanager
    def admit(self, ctx):
        body = self.body
        _require(
            self.owner == (getpid(), get_ident())
            and graph._source_trial.get() is self
            and graph._direct_lookup.get() is None
            and self.run_id is None
            and ctx.mode == ctx.run.mode == "FIXTURE"
            and ctx.settings.role == "source"
            and ctx.settings.mode == "fixture"
            and ctx.settings.scope_key == ctx.run.scope == body["scope"]
            and ctx.run.cutoff == ctx.cutoff == _cut(body["cutoff_utc"])
            and orders.FEEDS <= ctx.captures.keys(),
            "TEMPLATE_CUT_MISMATCH",
        )
        self.run_id = ctx.run.id
        master = ctx.captures["master_task_list"]
        _require(
            master.dataset == "master_task_list"
            and len(master.rows) == body["census"]["rows"]
            and _ordered(master) == body["census"]["content_sha"],
            "ORDER_CENSUS_MISMATCH",
        )
        pnet = ctx.captures["pnet_dag"]
        _require(pnet.dataset == "pnet_dag", "TEMPLATE_CUT_MISMATCH")
        if pnet.status != "ROWS" or pnet.errors:
            self.previous = None
            yield
            return
        key = _identity(ctx, pnet, body)
        expected = _next_cut(ctx.cutoff, ctx.policy)
        cache = self.previous
        if cache is not None and (
            key != cache.key or cache.expected != ctx.cutoff or body["prior"] != cache.proof_sha
        ):
            self.previous = cache = None
            self.counts.evicted = True
        pending = {}
        stats = self.counts
        used = _MIN_KEYS + sum(map(getsizeof, key))
        collect = self.first and expected is not None and used <= self.budget
        if self.first and not collect:
            stats.evicted = True

        def compile_direct(soi, arcs, model, rows, mandatory):
            nonlocal used, collect
            _require(
                self.owner == (getpid(), get_ident())
                and rows is pnet.rows
                and mandatory is ctx.policy.bool("edges.advisory_mandatory"),
                "TEMPLATE_CUT_MISMATCH",
            )
            entry = (model, soi)
            if cache is not None and entry in cache.entries:
                stats.hits += 1
                return cache.entries[entry]
            stats.compiled += 1
            direct = graph._direct_template(soi, arcs, model, rows, mandatory)
            if direct is None:
                stats.fallbacks += 1
            elif collect:
                frozen = tuple(direct)
                charge = _size(entry, frozen)
                if used + charge <= self.budget:
                    used += charge
                    pending[entry] = frozen
                else:
                    pending.clear()
                    collect = False
                    stats.evicted = True
            return direct

        token = graph._direct_lookup.set(compile_direct)
        try:
            yield
        finally:
            graph._direct_lookup.reset(token)
        if collect and pending:
            self.pending = _Bundle(key, self.base.proof_sha, expected, MappingProxyType(pending), used)
        if retained := self.pending or cache:
            stats.charged_bytes = retained.charged_bytes
            stats.entries = len(retained.entries)

    def promoted(self, result):
        self.accepted = (
            result.status == "COMPLETE"
            and result.outcome == "PROMOTED"
            and result.head_moved
            and not result.replayed
            and result.run_id == self.run_id
            and result.snapshot_id is not None
        )


class TemplatePair:
    """One private context per pair. A third cut must start cold."""

    def __init__(self, *, budget=16 << 20):
        _require(type(budget) is int and 0 < budget <= _LIMIT, "INVALID_TEMPLATE_BUDGET")
        self.budget = budget
        self._owner = (getpid(), get_ident())
        self._count = 0
        self._bundle = None

    def close(self):
        self._bundle = None
        self._count = 2

    @contextmanager
    def cut(self, root, key, proof, **args):
        """Wrap exactly one initial acquisition. The caller supplies the independent frozen vector."""
        previous, self._bundle = self._bundle, None
        try:
            _require(
                self._owner == (getpid(), get_ident())
                and graph._source_trial.get() is None
                and self._count < 2,
                "TEMPLATE_PAIR_CLOSED",
            )
            self._count += 1
            base, report = orders.refresh(root, key, proof, **args)
            body = orders._authenticate(key, proof)
            if report["mode"] != "changes":
                previous = None
            trial = _Trial(body, base, previous, self._count == 1, self.budget, self._owner)
            del previous
            token = graph._source_trial.set(trial)
            try:
                yield base, report, trial.counts
            finally:
                graph._source_trial.reset(token)
            if not trial.accepted:
                self.close()
            elif self._count == 1:
                self._bundle = trial.pending
        except BaseException:
            self.close()
            raise
