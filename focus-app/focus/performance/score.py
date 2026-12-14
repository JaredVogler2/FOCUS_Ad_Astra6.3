"""Canonical D-27 team scoring. All quantities are exact until the final display step."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from decimal import Decimal
from fractions import Fraction

from focus.calendar import parse_shift_id
from focus.codec import content_sha256
from focus.contracts.evaluation import Components, Evaluation, FormulaResult, Grade, Ratios
from focus.contracts.events import OffplanFact, OosFact, UnitFact
from focus.ids import digest_id
from focus.policy import Policy, PolicyError

_ZERO, _ONE = Fraction(0), Fraction(1)


@dataclass(frozen=True, slots=True)
class Neutral:
    score: None = None
    grade: None = None


NEUTRAL = Neutral()


def _exact(value) -> Fraction:
    if type(value) not in (Fraction, int, Decimal):
        raise TypeError("EXACT_INPUT_REQUIRED")
    return Fraction(value)


def round_half_up(x: Fraction, decimals: int) -> Decimal:
    """Round half away from zero without relying on the ambient decimal context."""
    if type(decimals) is not int or decimals < 0:
        raise ValueError("INVALID_PRECISION")
    x = _exact(x)
    q, r = divmod(abs(x.numerator) * 10**decimals, x.denominator)
    if 2 * r >= x.denominator:
        q += 1
    return Decimal((int(x < 0 and q > 0), Decimal(q).as_tuple().digits, -decimals))


def attainment_weight(policy: Policy) -> Fraction:
    return Fraction(policy.decimal("score.attainment_weight"))


def adherence_weight(policy: Policy) -> Fraction:
    return Fraction(policy.decimal("score.adherence_weight"))


def display_weights(policy: Policy) -> dict[str, Fraction]:
    """Expose the two exact inputs used by the canonical formula to read-only clients."""
    return {
        "attainment_weight": attainment_weight(policy),
        "adherence_weight": adherence_weight(policy),
    }


def charge_basis(policy: Policy) -> str:
    """Only the historical bundle lacks an explicit charge denominator."""
    if "score.oos_denominator" not in policy.values:
        return "D"
    if policy.str("score.oos_denominator") != "PLANNED_BEFORE_RELIEF":
        raise ValueError("SCORE_POLICY_INVALID: oos_denominator")
    return "B"


def oos_rate(policy: Policy) -> Fraction:
    return Fraction(policy.decimal("score.oos_rate"))


def approved_addition_raises_expected(policy: Policy) -> bool:
    return policy.bool("score.approved_addition_raises_expected")


def policy_status(policy: Policy) -> str:
    value = policy.str("score.policy_status")
    ref = policy.raw("score.policy_approval_ref").value
    if value == "OFFICIAL" and isinstance(ref, str) and ref.strip():
        return "OFFICIAL"
    return "DEMONSTRATION"


def label(policy: Policy) -> str:
    return (
        "OFFICIAL"
        if policy_status(policy) == "OFFICIAL"
        else "DEMONSTRATION — not an approved labor grade"
    )


def personal_grade_refusal(policy: Policy) -> str:
    """Team approval never authorizes a personal grade."""
    return (
        "PERSONAL_GRADES_UNAPPROVED"
        if policy.bool("score.personal_grades_enabled")
        else "PERSONAL_GRADES_DISABLED"
    )


def score_policy_errors(policy: Policy) -> list[str]:
    errors = []
    try:
        a, h = attainment_weight(policy), adherence_weight(policy)
        valid = a + h == 1 and min(a, h) >= 0
    except (PolicyError, TypeError, ValueError):
        valid = False
    if not valid:
        errors.append("SCORE_POLICY_INVALID: weights")
    try:
        valid = 0 <= oos_rate(policy) <= 1
    except (PolicyError, TypeError, ValueError):
        valid = False
    if not valid:
        errors.append("SCORE_POLICY_INVALID: oos_rate")
    try:
        bands = policy.seq("score.bands")
        letters = tuple(letter for letter, _ in bands)
        floors = [floor for _, floor in bands]
        valid = (
            letters == ("A", "B", "C", "D")
            and all(type(f) is int and 0 <= f <= 100 for f in floors)
            and floors == sorted(set(floors), reverse=True)
        )
    except (PolicyError, TypeError, ValueError):
        valid = False
    if not valid:
        errors.append("SCORE_POLICY_INVALID: bands")
    if (
        policy.str("score.rounding") != "HALF_UP_ONCE_AFTER_SUMS"
        or policy.int("score.round_decimals") != 1
        or policy.int("score.shift_cap") != 100
    ):
        errors.append("SCORE_POLICY_INVALID: rounding")
    status = policy.str("score.policy_status")
    if status not in ("DEMONSTRATION", "OFFICIAL"):
        errors.append("SCORE_POLICY_INVALID: status")
    if status == "OFFICIAL" and policy_status(policy) != "OFFICIAL":
        errors.append("SCORE_POLICY_UNAPPROVED")
    if policy.bool("score.personal_grades_enabled"):
        errors.append("SCORE_POLICY_INVALID: personal")
    if policy.str("offplan.credit_rule") != "ALL_EXCEPT_OOS_BY_CHOICE":
        errors.append("SCORE_POLICY_INVALID: offplan")
    return errors


def grade_for(score: Decimal, policy: Policy) -> Grade:
    if type(score) is not Decimal:
        raise TypeError("DISPLAY_SCORE_REQUIRED")
    for letter, floor in policy.seq("score.bands"):
        if score >= floor:
            return letter
    return "F"


def offplan_credit(offplan: Iterable[OffplanFact]) -> tuple[Fraction | None, Fraction | None]:
    """Return total and credited extra work, excluding observations with no plan of record."""
    u = uc = _ZERO
    for extra in offplan:
        if extra.no_plan:
            continue
        minutes = extra.standard_person_minutes
        if minutes is None:
            u = None
        elif u is not None:
            u += minutes
        if "OOS_CLASSIFICATION_UNKNOWN" in extra.reasons:
            uc = None
        elif "OUT_OF_SEQUENCE_BY_CHOICE" in extra.reasons:
            continue
        elif minutes is None or extra.credited is None:
            uc = None
        elif uc is not None and extra.credited:
            uc += minutes
    return u, uc


def components(
    unit_facts: Iterable[UnitFact],
    offplan: Iterable[OffplanFact],
    oos: Iterable[OosFact],
    policy: Policy,
) -> Components:
    """Accumulate credited, relieved and extra work once, preserving unknowns."""
    raises = approved_addition_raises_expected(policy)
    b0 = b = e = cp = affected = _ZERO
    pending = False
    unknown = 0
    reasons = []
    for fact in unit_facts:
        minutes = fact.standard_person_minutes
        if not fact.is_added:
            b0 += minutes
        expected = not fact.is_added or raises
        if expected:
            b += minutes
        if fact.status == "EARNED":
            cp += minutes
        elif fact.status == "DONE_BEFORE_SHIFT" or (fact.status == "MISSED" and fact.approved):
            if expected:
                e += minutes
        elif fact.status == "PENDING":
            pending = True
        elif fact.status == "UNKNOWN":
            unknown += 1
    if pending:
        reasons.append("WINDOW_OPEN")
    if unknown:
        reasons.append(f"UNKNOWN_DISPOSITION: {unknown} unit(s)")
    u, uc = offplan_credit(offplan)
    charged = set()
    for violation in oos:
        if not violation.planned:
            continue
        if violation.discretionary is None:
            affected = None
            break
        if violation.discretionary and violation.charged_once and violation.unit_id not in charged:
            affected += violation.affected_spm
            charged.add(violation.unit_id)
    try:
        rate = oos_rate(policy)
        charge = rate * affected if affected is not None and 0 <= rate <= 1 else None
    except (PolicyError, TypeError, ValueError):
        charge = None
    if u is None:
        reasons.append("OFFPLAN_EFFORT_UNKNOWN")
    if uc is None:
        reasons.append("OFFPLAN_OOS_CLASSIFICATION_UNKNOWN")
    if affected is None:
        reasons.append("OOS_CLASSIFICATION_UNKNOWN")
    return Components(b0, b, e, b - e, cp, u, uc, charge, affected, tuple(reasons))


def _plus(total, value):
    if total is None or value is None:
        return None
    return total + value if value else total


@dataclass(slots=True)
class _Pool:
    b0: Fraction = _ZERO
    b: Fraction = _ZERO
    e: Fraction = _ZERO
    d: Fraction = _ZERO
    cp: Fraction = _ZERO
    u: Fraction | None = _ZERO
    uc: Fraction | None = _ZERO
    o: Fraction | None = _ZERO
    affected: Fraction | None = _ZERO
    reasons: set[str] = field(default_factory=set)

    def add(self, c: Components):
        self.b0 += c.B0
        self.b += c.B
        self.e += c.E
        self.d += c.D
        self.cp += c.Cp
        self.u = _plus(self.u, c.U)
        self.uc = _plus(self.uc, c.Uc)
        self.o = _plus(self.o, c.O)
        self.affected = _plus(self.affected, c.oos_affected)
        self.reasons.update(c.reasons)

    def components(self):
        return Components(
            self.b0,
            self.b,
            self.e,
            self.d,
            self.cp,
            self.u,
            self.uc,
            self.o,
            self.affected,
            tuple(sorted(self.reasons)),
        )


def pooled(members: Iterable[Components]) -> Components:
    """One pass, no per-member rounding, capping or imputation."""
    pool = _Pool()
    for c in members:
        pool.add(c)
    return pool.components()


def _known(c: Components) -> bool:
    return None not in (c.U, c.Uc, c.O, c.oos_affected)


def _shares(d, cp, uc):
    return min(_ONE, (cp + uc) / d), min(_ONE, cp / d)


def ratios(c: Components) -> Ratios | None:
    if c.D <= 0 or c.D != c.B - c.E or not _known(c) or c.reasons:
        return None
    return Ratios(*_shares(c.D, c.Cp, c.Uc), min(_ONE, c.oos_affected / c.D))


@dataclass(slots=True)
class _Coverage:
    count: int = 0
    unscored: int = 0
    policy_sha: str | None = None
    mixed: bool = False
    missing: bool = False

    @staticmethod
    def scored(row):
        return row.status in ("demonstration", "official", "neutral")

    def add(self, row: Evaluation):
        if not self.count:
            self.policy_sha = row.policy_sha
        self.count += 1
        self.mixed |= self.policy_sha != row.policy_sha
        self.missing |= not _known(row.components)
        self.unscored += not self.scored(row)

    def reasons(self, policy=None):
        reasons = []
        if self.unscored:
            reasons.append(f"SHIFTS_NOT_SCORED: {self.unscored} of {self.count}")
        if self.mixed:
            reasons.append("MIXED_POLICY")
        if self.missing:
            reasons.append("COMPONENT_UNKNOWN")
        if policy is not None and not self.mixed and self.policy_sha != policy.semantic_sha:
            reasons.append("MIXED_POLICY")
        return tuple(reasons)


def period_reasons(rows) -> tuple[str, ...]:
    coverage = _Coverage()
    for member in rows:
        coverage.add(getattr(member, "evaluation", member))
    return coverage.reasons()


def formula(B, E, Cp, Uc, O, policy: Policy) -> FormulaResult | Neutral:
    """The only score arithmetic. Grades are assigned after rounding."""
    b, e, cp, uc, o = map(_exact, (B, E, Cp, Uc, O))
    d = b - e
    if d <= 0:
        return NEUTRAL
    if min(b, e, cp, uc, o) < 0:
        raise ValueError("NEGATIVE_STANDARD_EFFORT")
    if errors := score_policy_errors(policy):
        raise ValueError(errors[0])
    return _calculate(b, d, cp, uc, o, policy)


def _calculate(b, d, cp, uc, o, policy):
    """The components and policy are already validated at both entry points."""
    a, h = _shares(d, cp, uc)
    base = 100 * (attainment_weight(policy) * a + adherence_weight(policy) * h)
    # An excuse must never increase an existing charge. Only legacy v1 used net demand.
    basis = b if charge_basis(policy) == "B" else d
    final = min(Fraction(policy.int("score.shift_cap")), max(_ZERO, base - 100 * o / basis))
    score = round_half_up(final, policy.int("score.round_decimals"))
    return FormulaResult(a, h, base, final, score, grade_for(score, policy))


def score_trace(c: Components, policy: Policy, coverage_reasons=()):
    """Withhold the grade when evidence or approval is incomplete."""
    reasons = list(c.reasons)
    notes = []
    no_record = False
    for reason in coverage_reasons:
        if reason == "NO_OBLIGATION_PLAN":
            no_record = True
        elif reason.startswith("CLAIMS_PENDING_REVIEW:") or reason == "NO_REASON_ON_RECORD":
            notes.append(reason)
        else:
            reasons.append(reason)
    reasons.extend(score_policy_errors(policy))
    if c.D != c.B - c.E:
        reasons.append("INCONSISTENT_DENOMINATOR")
    if not reasons and not _known(c):
        # A historical row can lack a component introduced after publication.
        reasons.append("OFFPLAN_CREDIT_UNKNOWN" if c.Uc is None else "COMPONENT_UNKNOWN")
    if reasons:
        return "unknown", None, tuple(dict.fromkeys((*reasons, *notes)))
    if no_record:
        if any((c.B0, c.B, c.E, c.Cp, c.U, c.Uc, c.O, c.oos_affected)):
            raise ValueError("NO_OBLIGATION_COMPONENTS")
        return "neutral", None, ("NO_OBLIGATION_PLAN", *notes)
    if not c.B:
        return "neutral", None, ("NO_PLAN", *notes)
    if c.D <= 0:
        return "neutral", None, ("ALL_EXCUSED", *notes)
    result = _calculate(c.B, c.D, c.Cp, c.Uc, c.O, policy)
    return policy_status(policy).lower(), result, tuple(notes)


def status_and_score(c: Components, policy: Policy, coverage_reasons=()):
    status, result, reasons = score_trace(c, policy, coverage_reasons)
    return status, result.score if result else None, result.grade if result else None, reasons


def build_evaluation(
    *,
    scope_key,
    series_key,
    revision,
    supersedes,
    goal_id,
    team,
    shift_id,
    cutoff_utc,
    knowledge_time_utc,
    policy,
    goal_set_sha,
    evidence_sha,
    components,
    coverage_reasons=(),
    kind="GOAL",
) -> Evaluation:
    status, result, reasons = score_trace(components, policy, coverage_reasons)
    return Evaluation(
        evaluation_id=digest_id("EVL", (scope_key, series_key, revision, evidence_sha)),
        scope_key=scope_key,
        series_key=series_key,
        kind=kind,
        revision=revision,
        supersedes=supersedes,
        goal_id=goal_id,
        team=team,
        shift_id=shift_id,
        cutoff_utc=cutoff_utc,
        knowledge_time_utc=knowledge_time_utc,
        policy_id=policy.policy_id,
        policy_sha=policy.semantic_sha,
        policy_status=policy_status(policy),
        goal_set_sha=goal_set_sha,
        evidence_sha=evidence_sha,
        status=status,
        score=result.score if result else None,
        grade=result.grade if result else None,
        components=components,
        result=result,
        status_reasons=reasons,
        label=label(policy),
    )


def aggregate_evidence(evaluations):
    return {"members": sorted(e.evaluation_id for e in evaluations)}


@dataclass(frozen=True, slots=True)
class PeriodResult:
    components: Components
    status: str
    result: FormulaResult | None
    status_reasons: tuple[str, ...]

    @property
    def score(self):
        return self.result.score if self.result else None

    @property
    def grade(self):
        return self.result.grade if self.result else None


@dataclass(frozen=True, slots=True)
class PeriodSummary:
    count: int
    unscored: int
    official: PeriodResult | None
    partial: PeriodResult | None


@dataclass(slots=True)
class _Period:
    pool: _Pool = field(default_factory=_Pool)
    coverage: _Coverage = field(default_factory=_Coverage)

    def copy(self):
        return _Period(replace(self.pool, reasons=self.pool.reasons.copy()), replace(self.coverage))

    def add(self, row: Evaluation):
        self.pool.add(row.components)
        self.coverage.add(row)

    def finish(self, policy):
        if not self.coverage.count:
            return None
        c = self.pool.components()
        return PeriodResult(c, *score_trace(c, policy, self.coverage.reasons(policy)))


def _member_scope(scope, row):
    if scope is not None and scope != row.scope_key:
        raise ValueError("OUT_OF_SCOPE")
    if row.kind != "GOAL":
        raise ValueError("INVALID_AGGREGATE_MEMBER")
    return row.scope_key


class RollupAccumulator:
    """Pool a repository stream of distinct current team-shifts without retaining rows.

    Only open a second pool when a missing grade first requires a partial result.
    Report freezes separately enforce distinct membership and collect receipt hashes.
    """

    __slots__ = ("_all", "_partial", "_policy", "_scope")

    def __init__(self, policy: Policy, *, scope_key=None):
        self._policy = policy
        self._scope = scope_key
        self._all = _Period()
        self._partial = None

    def add(self, member):
        row = getattr(member, "evaluation", member)
        self._scope = _member_scope(self._scope, row)
        if _Coverage.scored(row):
            if self._partial is not None:
                self._partial.add(row)
        elif self._partial is None:
            self._partial = self._all.copy()
        self._all.add(row)

    def finish(self) -> PeriodSummary:
        return PeriodSummary(
            self._all.coverage.count,
            self._all.coverage.unscored,
            self._all.finish(self._policy),
            self._partial.finish(self._policy) if self._partial is not None else None,
        )


def aggregate_with_evidence(
    evaluations: Iterable[Evaluation],
    policy: Policy,
    *,
    series_key=None,
    team=None,
    scope_key=None,
    cutoff_utc=None,
    knowledge_time_utc=None,
) -> tuple[Evaluation, dict]:
    """Retain only identity and digest lists needed for a reproducible freeze."""
    seen = set()
    members = []
    digests = []
    period = _Period()
    scope = scope_key
    first_day = last_day = single_team = latest_cutoff = latest_knowledge = None
    for row in evaluations:
        scope = _member_scope(scope, row)
        key = row.team, row.shift_id
        if key in seen:
            raise ValueError("DUPLICATE_TEAM_SHIFT")
        seen.add(key)
        if series_key is None:
            day = parse_shift_id(row.shift_id)[1]
            if not members:
                first_day = last_day = day
                single_team = row.team
            else:
                first_day, last_day = min(first_day, day), max(last_day, day)
                if row.team != single_team:
                    single_team = None
        latest_cutoff = max(latest_cutoff or row.cutoff_utc, row.cutoff_utc)
        latest_knowledge = max(latest_knowledge or row.knowledge_time_utc, row.knowledge_time_utc)
        digests.append(row.goal_set_sha)
        members.append(row.evaluation_id)
        period.add(row)
    if not members:
        raise ValueError("NO_MEMBERS")
    del seen
    if series_key is None:
        level, key = ("team", single_team) if single_team is not None else ("business_unit", "ALL")
        series_key = f"AGG:{level}:{key}:custom:{first_day}:{last_day}"
    members.sort()
    digests.sort()
    evidence = {"members": members}
    proposal = build_evaluation(
        scope_key=scope,
        series_key=series_key,
        kind="AGGREGATE",
        revision=1,
        supersedes=None,
        goal_id=None,
        team=team,
        shift_id=None,
        cutoff_utc=cutoff_utc or latest_cutoff,
        knowledge_time_utc=knowledge_time_utc or latest_knowledge,
        policy=policy,
        goal_set_sha=content_sha256(digests),
        evidence_sha=content_sha256(evidence),
        components=period.pool.components(),
        coverage_reasons=period.coverage.reasons(policy),
    )
    return proposal, evidence


def aggregate(
    evaluations: Iterable[Evaluation],
    policy: Policy,
    *,
    series_key=None,
    team=None,
    scope_key=None,
    cutoff_utc=None,
    knowledge_time_utc=None,
) -> Evaluation:
    """Create an immutable proposal. A report freeze assigns the next revision."""
    return aggregate_with_evidence(
        evaluations,
        policy,
        series_key=series_key,
        team=team,
        scope_key=scope_key,
        cutoff_utc=cutoff_utc,
        knowledge_time_utc=knowledge_time_utc,
    )[0]


def evaluate_shift(team, shift, as_of, services):
    from focus.performance.evaluation import evaluate_shift as evaluate

    return evaluate(team, shift, as_of, services)


def evaluate_all(services, as_of):
    from focus.performance.evaluation import evaluate_all as evaluate

    return evaluate(services, as_of)


def canonical(team, shift, services):
    from focus.performance.evaluation import canonical as read

    return read(team, shift, services)
