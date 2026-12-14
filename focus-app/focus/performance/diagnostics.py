"""SP-A2 and SP-A3. Descriptive shift facts and pooled minutes, independent of grades."""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from fractions import Fraction

from focus.codec import canonical_bytes, decode_canonical
from focus.contracts.evaluation import Executability, PromiseCoverage, SwapWatch
from focus.contracts.events import DisruptionClaim, ExcusalDecision, OffplanFact, UnitFact
from focus.performance.disruption import effective_claims, effective_decisions
from focus.performance.score import offplan_credit

SWAP_MIN_SHIFTS = 5
SWAP_SHARE = Fraction(5, 100)
SWAP_MUST_SHARE = Fraction(2, 100)
REPEAT_MIN_SHIFTS = 3
REPEAT_DAYS = 14
ALARM_SHARE = Fraction(10, 100)
_ZERO = Fraction(0)


def _ratio(numerator, denominator):
    return numerator / denominator if numerator is not None and denominator else None


def _promises(promised, touched):
    return PromiseCoverage(promised, touched, Fraction(touched, promised) if promised else None)


def promise_coverage(goal, worked_phases):
    """One promise per job in the original team-shift, regardless of amendments or relief."""
    promised, touched = set(), set()
    for unit in goal.units:
        job_id = unit.job.id
        promised.add(job_id)
        if unit.phase in worked_phases:
            touched.add(job_id)
    return _promises(len(promised), len(touched))


def _watch(missed, silent, silent_must, overlap, overlap_must, expected, must, credit):
    return SwapWatch(
        missed,
        silent,
        silent_must,
        overlap,
        overlap_must,
        expected,
        must,
        credit,
        _ratio(overlap, credit),
        _ratio(overlap, expected),
        _ratio(overlap_must, must),
    )


def swap_watch(
    unit_facts: Iterable[UnitFact],
    offplan: Iterable[OffplanFact],
    *,
    tiers: Mapping[str, str | None] | None = None,
) -> SwapWatch | None:
    """Match silent misses to credited off-plan work only within this team-shift."""
    missed = silent = silent_must = expected = must = _ZERO
    tiers = tiers or {}
    for fact in unit_facts:
        if fact.status in ("UNKNOWN", "PENDING"):
            return None
        if fact.status == "DONE_BEFORE_SHIFT" or (fact.status == "MISSED" and fact.approved):
            continue
        minutes = fact.standard_person_minutes
        expected += minutes
        is_must = tiers.get(fact.unit_id) == "MUST"
        if is_must:
            must += minutes
        if fact.status == "MISSED":
            missed += minutes
            if "NO_REASON_ON_RECORD" in fact.reasons:
                silent += minutes
                if is_must:
                    silent_must += minutes
    _, credit = offplan_credit(offplan)
    return _watch(
        missed,
        silent,
        silent_must,
        min(silent, credit) if credit is not None else None,
        min(silent_must, credit) if credit is not None else None,
        expected,
        must,
        credit,
    )


@dataclass(slots=True)
class _SwapTotals:
    count: int = 0
    missing: bool = False
    missed: Fraction = _ZERO
    silent: Fraction = _ZERO
    silent_must: Fraction = _ZERO
    expected: Fraction = _ZERO
    must: Fraction = _ZERO
    credit: Fraction | None = _ZERO
    overlap: Fraction | None = _ZERO
    overlap_must: Fraction | None = _ZERO

    def add(self, item):
        if item is None:
            self.missing = True
            return
        self.count += 1
        self.missed += item.missed_unexcused
        self.silent += item.missed_no_reason
        self.silent_must += item.missed_no_reason_MUST
        self.expected += item.D
        self.must += item.D_MUST
        if self.credit is None or item.Uc is None:
            self.credit = self.overlap = self.overlap_must = None
        else:
            self.credit += item.Uc
            self.overlap += item.possible_swap
            self.overlap_must += item.possible_swap_MUST

    def result(self):
        if self.missing or not self.count:
            return None
        return _watch(
            self.missed,
            self.silent,
            self.silent_must,
            self.overlap,
            self.overlap_must,
            self.expected,
            self.must,
            self.credit,
        )


def pooled_swap(items: Iterable[SwapWatch | None]) -> SwapWatch | None:
    """Sum the per-shift overlaps. Credited work cannot cover a different shift's miss."""
    totals = _SwapTotals()
    for item in items:
        totals.add(item)
    return totals.result()


def swap_flags(series: Iterable[SwapWatch | None]) -> tuple[str, ...]:
    """One team's current team-shifts within the selected period."""
    totals = _SwapTotals()
    for item in series:
        totals.add(item)
    return _flags(totals.result(), totals.count)


def _flags(total, count):
    if count < SWAP_MIN_SHIFTS or total is None:
        return ()
    flags = []
    if total.swap_share_of_unplanned is not None and total.swap_share_of_unplanned > SWAP_SHARE:
        flags.append("SWAP_WATCH")
    if total.swap_share_of_MUST is not None and total.swap_share_of_MUST > SWAP_MUST_SHARE:
        flags.append("SWAP_WATCH_MUST")
    return tuple(flags)


def _execution(planned, excused, done, early, causes, owners):
    expected = planned - excused
    return Executability(
        planned,
        excused,
        expected,
        done,
        early,
        causes,
        owners,
        _ratio(done, expected),
        _ratio(expected - done, expected),
        _ratio(excused, planned),
        {key: minutes / planned for key, minutes in causes.items()} if planned else {},
        {key: minutes / planned for key, minutes in owners.items()} if planned else {},
        _ratio(early, planned),
    )


def _origins(claims, decisions):
    submitted = {c.id: c for c in effective_claims(claims) if c.status == "SUBMITTED"}
    origins = defaultdict(set)
    units_by_claim = {}
    for decision in effective_decisions(decisions):
        if decision.decision != "APPROVED":
            continue
        reviewed = set(decision.claim_ids)
        covered = set(decision.approved_units)
        for unit, key in decision.unit_claims:
            claim = submitted.get(key)
            if claim is not None and key not in units_by_claim:
                units_by_claim[key] = frozenset(claim.units)
            if (
                claim is not None
                and key in reviewed
                and unit in covered
                and claim.goal_id == decision.goal_id
                and unit in units_by_claim[key]
                and claim.reported_by != decision.authority
            ):
                origins[claim.goal_id, unit].add((claim.cause, claim.origin_team))
    return origins


def shift_executability(
    unit_facts: Iterable[UnitFact],
    claims: Iterable[DisruptionClaim],
    decisions: Iterable[ExcusalDecision],
    *,
    automatic_links=(),
) -> Executability | None:
    """Count each unit once, preserving unknown or conflicting causal attribution."""
    planned = excused = done = early = _ZERO
    causes = defaultdict(Fraction)
    owners = defaultdict(Fraction)
    if automatic_links:
        claims = tuple(claims)
    origins = _origins(claims, decisions)
    if automatic_links:
        by_id = {c.id: c for c in claims}
        for unit, key in automatic_links:
            claim = by_id[key]
            cause = "WRONG_ETRAC_JOB" if claim.cause == "LATE_PART" else claim.cause
            origins[claim.goal_id, unit].add((cause, claim.origin_team))
    for fact in unit_facts:
        minutes = fact.standard_person_minutes
        planned += minutes
        if fact.status in ("UNKNOWN", "PENDING"):
            return None
        if fact.status == "EARNED":
            done += minutes
        elif fact.status == "DONE_BEFORE_SHIFT":
            early += minutes
            excused += minutes
            causes["DONE_BEFORE_SHIFT"] += minutes
            owners["UNATTRIBUTED"] += minutes
        elif fact.status == "MISSED" and fact.approved:
            excused += minutes
            links = origins.get((fact.goal_id, fact.unit_id), ())
            codes = {cause for cause, _ in links}
            teams = {team for _, team in links}
            cause = codes.pop() if len(codes) == 1 else "MULTIPLE_CAUSES" if codes else "UNKNOWN"
            team = teams.pop() if len(teams) == 1 else None
            causes[cause] += minutes
            owners[team or "UNATTRIBUTED"] += minutes
    return _execution(planned, excused, done, early, causes, owners)


def _read(row, key, schema):
    value = (row.shift.loss_by_cause or {}).get(key)
    if value is None or isinstance(value, schema):
        return value
    # Opaque JSON columns survive evidence expiry and retain exact rational numbers.
    return decode_canonical(canonical_bytes(value), schema)


@dataclass(slots=True)
class _ExecutionTotals:
    count: int = 0
    missing: bool = False
    planned: Fraction = _ZERO
    excused: Fraction = _ZERO
    done: Fraction = _ZERO
    early: Fraction = _ZERO
    causes: dict = field(default_factory=lambda: defaultdict(Fraction))
    owners: dict = field(default_factory=lambda: defaultdict(Fraction))

    def add(self, item):
        if item is None:
            self.missing = True
            return
        self.count += 1
        self.planned += item.B
        self.excused += item.E
        self.done += item.Cp
        self.early += item.done_before_shift
        for key, minutes in item.loss_by_cause.items():
            self.causes[key] += minutes
        for key, minutes in item.loss_by_causing_team.items():
            self.owners[key] += minutes

    def result(self):
        if self.missing or not self.count:
            return None
        return _execution(self.planned, self.excused, self.done, self.early, self.causes, self.owners)


def executability(rows) -> Executability | None:
    """Pool exact minutes from current StoredShift rows or shift diagnostics."""
    totals = _ExecutionTotals()
    for row in rows:
        totals.add(
            row
            if row is None or isinstance(row, Executability)
            else _read(row, "executability", Executability)
        )
    return totals.result()


def repeat_miss_jobs(job_rows, as_of: date) -> tuple[str, ...]:
    """SOIs needing review in the last 14 production dates, including as_of."""
    first = as_of - timedelta(days=min(as_of.toordinal() - 1, REPEAT_DAYS - 1))
    shifts = defaultdict(set)
    for row in job_rows:
        if not first <= row.production_day <= as_of:
            continue
        job = row.job
        if (
            not job.soi
            or job.outcome != "missed"
            and "DURATION_OVERRUN" not in (job.causes or "").split(",")
        ):
            continue
        seen = shifts[job.soi]
        if len(seen) < REPEAT_MIN_SHIFTS:
            seen.add((row.team, row.shift_id))
    return tuple(sorted(soi for soi, seen in shifts.items() if len(seen) >= REPEAT_MIN_SHIFTS))


def plan_quality_alarm(fleet_series: Iterable[Executability | None]) -> bool:
    """Chronological whole-fleet shifts, including None for gaps and unknowns."""
    prior = False
    for item in fleet_series:
        share = item.unexcused_shortfall_share if item else None
        high = share is not None and share > ALARM_SHARE
        if prior and high:
            return True
        prior = high
    return False


def _fleet_shifts(groups):
    previous = None
    for index in sorted(groups):
        if previous is not None and index != previous + 1:
            yield None
        yield groups[index].result()
        previous = index


def pooled_diagnostics(rows, *, fleet=False, job_rows=None, as_of=None):
    """Fold authorized rows once. Only the whole fleet may request a fleet alarm."""
    teams = defaultdict(_SwapTotals)
    by_shift = defaultdict(_ExecutionTotals)
    promised = touched = 0
    has_promises = missing_promises = False
    # Keep one accumulator per team and per shift, never every decoded team-shift.
    for row in rows:
        teams[row.team].add(_read(row, "swap", SwapWatch))
        index = row.shift.production_day.toordinal() * 3 + row.shift.shift_number if fleet else 0
        by_shift[index].add(_read(row, "executability", Executability))
        has_promises |= "promises" in (row.shift.loss_by_cause or {})
        counts = _read(row, "promises", PromiseCoverage)
        if counts is None:
            missing_promises = True
        else:
            promised += counts.promised
            touched += counts.touched

    period = _SwapTotals()
    by_team = {}
    for team, totals in teams.items():
        item = totals.result()
        period.add(item)
        if flags := _flags(item, totals.count):
            by_team[team] = flags
    watch = period.result()
    if watch is not None:
        watch = replace(
            watch,
            flags=tuple(sorted({flag for flags in by_team.values() for flag in flags})),
            flags_by_team=by_team,
        )
    execution = executability(group.result() for group in by_shift.values())
    if execution is not None:
        execution = replace(
            execution,
            repeat_miss_jobs=repeat_miss_jobs(job_rows, as_of) if job_rows is not None else None,
            plan_quality_alarm=plan_quality_alarm(_fleet_shifts(by_shift)) if fleet else None,
        )
    result = {"swap": watch, "executability": execution}
    if has_promises:
        result["promises"] = None if missing_promises else _promises(promised, touched)
    return result
