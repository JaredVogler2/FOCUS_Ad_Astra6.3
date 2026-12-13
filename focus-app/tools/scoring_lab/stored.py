"""Read-only comparison of fixture evaluations and their permanent job outcomes.

Keep one small accumulator per selected current evaluation. Never retain the
individual job stream, and never include team names or source IDs in output.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date
from fractions import Fraction

from focus.codec import canonical_bytes, decode_canonical
from focus.config import load_settings
from focus.contracts.events import OosFact
from focus.data.fixture_access import fixture_store
from focus.data.history_store import TeamShift
from focus.data.performance_store import StoredShift
from focus.data.runtime_store import RuntimeRepositories
from focus.performance import history
from focus.performance import score as canonical
from focus.performance.rollup import period_bounds
from focus.runtime import build_services
from tools.scoring_lab.candidates import SC0, ExtendedComponents, score


@dataclass(frozen=True, slots=True)
class Record:
    stored: StoredShift
    values: ExtendedComponents
    early: Fraction
    charge_tiers_known: bool = True


@dataclass
class _Split:
    totals: Counter = field(default_factory=Counter)
    D: Counter = field(default_factory=Counter)
    Cp: Counter = field(default_factory=Counter)
    oos_tiers: set = field(default_factory=set)
    early: Fraction = Fraction()
    unknown: Fraction = Fraction()
    rows: int = 0

    def add(self, j, raises_expected):
        if j.outcome == "no_plan":
            return
        self.rows += 1
        if j.minutes is None:
            self.totals["unknown"] += 1
            return
        n = j.minutes
        if j.outcome == "unplanned":
            self.totals["U"] += n
            return
        expected = j.origin != "added" or raises_expected
        if j.origin != "added":
            self.totals["B0"] += n
        if expected:
            self.totals["B"] += n
        tier = j.priority_tier or "PLAN"
        if not j.priority_tier:
            self.unknown += n
        if j.out_of_sequence:
            self.oos_tiers.add(tier)
        if j.outcome == "excused" and expected:
            self.totals["E"] += n
            if "DONE_BEFORE_SHIFT" in (j.causes or "").split(","):
                self.early += n
        elif expected:
            self.D[tier] += n
            if j.outcome == "missed" and "NO_REASON_ON_RECORD" in (j.causes or "").split(","):
                self.totals["Q"] += n
                if tier == "MUST":
                    self.totals["Q_M"] += n
        if j.outcome == "done":
            self.Cp[tier] += n
            self.totals["Cp"] += n


def _charges(split, e, policy, evidence):
    # The durable out-of-sequence flag also covers directed work. It cannot
    # identify the charged units by itself if several tiers are involved.
    if not e.components.O:
        return {}
    if len(split.oos_tiers) == 1:
        return {next(iter(split.oos_tiers)): e.components.O}
    data = evidence(e) if evidence else None
    if not data:
        return None
    shift = decode_canonical(canonical_bytes(data["shift"]), TeamShift)
    tiers = {j.unit_id: j.priority_tier or "PLAN" for j in shift.jobs if j.unit_id}
    allocation = Counter()
    seen = set()
    for raw in data["oos"]:
        row = decode_canonical(canonical_bytes(raw), OosFact)
        if row.planned and row.discretionary and row.charged_once and row.unit_id not in seen:
            if row.goal_id != e.goal_id or row.unit_id not in tiers:
                raise ValueError("RETRO_PARITY_FAILED")
            seen.add(row.unit_id)
            allocation[tiers[row.unit_id]] += row.affected_spm * canonical.oos_rate(policy)
    if sum(allocation.values()) != e.components.O:
        raise ValueError("RETRO_PARITY_FAILED")
    return dict(allocation)


def _project(row, split, policy, evidence):
    e = row.evaluation
    c = e.components
    if e.policy_sha != policy.semantic_sha or e.policy_id != policy.policy_id:
        raise ValueError("MIXED_POLICY")
    if e.status != "unknown":
        tolerance = Fraction(split.rows, 1_000_000)
        if split.totals["unknown"] or any(
            getattr(c, k) is None or abs(getattr(c, k) - split.totals[k]) > tolerance
            for k in ("B0", "B", "E", "Cp", "U")
        ):
            raise ValueError("RETRO_PARITY_FAILED")
    charges = _charges(split, e, policy, evidence) if e.status != "unknown" else {}
    available = row.shift.hours_available
    splits = ExtendedComponents.from_components(
        c,
        available=available * 60 if available is not None else None,
        D_tier=dict(split.D),
        Cp_tier=dict(split.Cp),
        O_tier=charges or {},
        S_M=max(Fraction(), split.D["MUST"] - split.Cp["MUST"]),
        Q=split.totals["Q"],
        Q_M=split.totals["Q_M"],
        tier_unknown_spm=split.unknown,
    )
    # NO_PLAN and ALL_EXCUSED are outcomes determined from the totals.
    notes = tuple(r for r in e.status_reasons if r not in ("NO_PLAN", "ALL_EXCUSED"))
    status, result, _ = canonical.score_trace(c, policy, notes)
    if (status, result.score if result else None) != (e.status, e.score):
        raise ValueError("RETRO_PARITY_FAILED")
    if status == "unknown":
        # Coverage, unresolved facts and prior revisions can withhold a
        # result even when all the numerical inputs are present.
        splits = replace(splits, reasons=e.status_reasons or ("COMPONENT_UNKNOWN",))
    baseline = score(splits, SC0, policy)
    if (baseline.status, baseline.rounded) != (e.status, e.score):
        raise ValueError("RETRO_PARITY_FAILED")
    return Record(row, splits, split.early, charges is not None)


def records(rows, jobs, policy, *, evidence=None):
    """Accept private, previously scoped inputs. Refuse mixed revisions and failed parity."""
    selected = {}
    team_shifts = set()
    scopes = set()
    raises_expected = canonical.approved_addition_raises_expected(policy)
    for row in rows:
        ident = row.evaluation.evaluation_id
        pair = row.team, row.shift_id
        scopes.add(row.evaluation.scope_key)
        if len(scopes) > 1:
            raise ValueError("MIXED_SCOPE")
        if ident in selected or pair in team_shifts or row.evaluation.kind != "GOAL":
            raise ValueError("RETRO_PARITY_FAILED")
        team_shifts.add(pair)
        selected[ident] = (row, _Split())
    for entry in jobs:
        if entry.evaluation_id not in selected:
            raise ValueError("RETRO_PARITY_FAILED")
        row, split = selected[entry.evaluation_id]
        if (row.team, row.shift_id) != (entry.team, entry.shift_id):
            raise ValueError("RETRO_PARITY_FAILED")
        split.add(entry.job, raises_expected)
    return tuple(_project(row, split, policy, evidence) for row, split in selected.values())


def dates(parser):
    parser.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    parser.add_argument("--to", dest="end", type=date.fromisoformat, required=True)


def read_store(start, end):
    cfg = load_settings()
    if cfg.mode != "fixture" or cfg.role != "web":
        raise ValueError("FIXTURE_READER_REQUIRED")
    store = fixture_store(cfg)
    if store is None:
        raise ValueError("STORE_UNAVAILABLE")
    services = build_services(cfg, repositories=RuntimeRepositories(store))
    policy = services.policies.grading
    period_bounds("custom", start=start, end=end, policy=policy)
    rows = history.rows(services, start, end)
    if not rows:
        raise ValueError("NO_STORED_EVALUATIONS")
    jobs = history.jobs(services, start, end)
    return records(rows, jobs, policy, evidence=lambda e: history.evidence(services, e)), policy
