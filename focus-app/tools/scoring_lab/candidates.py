"""Pure, team-only shadow comparisons (reference 16 §3). No score writes or policy switches."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType

from focus.codec import content_sha256
from focus.performance import score as canonical
from focus.policy import Policy

ZERO = Fraction()
ONE = Fraction(1)
TIER_WEIGHTS = {"MUST": Fraction(2), "PLAN": ONE, "FILL": Fraction(1, 2)}
PARAMS = {"SC1": "wA", "SC2": "w_M", "SC3": "rho_s", "SC4": "rho", "SC5": "k"}
GRID = {
    "SC1": ("0.5", "0.6", "0.7", "0.9"),
    "SC2": ("0.30", "0.40", "0.50"),
    "SC3": ("0", "0.30", "0.50"),
    "SC4": ("0.30", "0.50"),
    "SC5": ("0.5", "1", "2"),
}


def _exact(value):
    if type(value) not in (Fraction, Decimal, int):
        raise TypeError("EXACT_INPUT_REQUIRED")
    return Fraction(value)


@dataclass(frozen=True, slots=True)
class Candidate:
    id: str
    family: str
    params: Mapping[str, Fraction] = field(default_factory=dict)
    description: str = ""

    def __post_init__(self):
        if self.family not in {f"SC{i}" for i in range(10)}:
            raise ValueError("UNKNOWN_CANDIDATE")
        param = PARAMS.get(self.family)
        if set(self.params) != ({param} if param else set()):
            raise ValueError("INCORRECT_PARAMETERS")
        if param:
            rate = _exact(self.params[param])
            if (
                rate < 0
                or (param != "k" and rate > 1)
                or (param == "w_M" and not 0 < rate <= Fraction(4, 5))
            ):
                raise ValueError("INVALID_RATE")
        object.__setattr__(
            self, "params", MappingProxyType({k: _exact(v) for k, v in self.params.items()})
        )

    def sha(self):
        return content_sha256((self.family, self.params))


def candidate(family, rate=None):
    if rate is None:
        return Candidate(family, family)
    if family not in PARAMS:
        raise ValueError("INCORRECT_PARAMETERS")
    value = _exact(rate)
    return Candidate(f"{family}-{value}", family, {PARAMS[family]: value})


SC0 = candidate("SC0")


def candidates():
    """The registered grid. Calibration additionally probes wA=0.8 and 1.0."""
    for i in range(10):
        family = f"SC{i}"
        if family in GRID:
            for rate in GRID[family]:
                yield candidate(family, Fraction(rate))
        else:
            yield candidate(family)


@dataclass(frozen=True, slots=True)
class ExtendedComponents:
    """Exact D-27 inputs with optional allocations for exploratory variants."""

    B0: Fraction
    B: Fraction
    E: Fraction
    D: Fraction
    Cp: Fraction
    U: Fraction | None
    Uc: Fraction | None
    O: Fraction | None
    available: Fraction | None = None
    D_tier: Mapping[str, Fraction] = field(default_factory=dict)
    Cp_tier: Mapping[str, Fraction] = field(default_factory=dict)
    O_tier: Mapping[str, Fraction] = field(default_factory=dict)
    S_M: Fraction = ZERO
    Q: Fraction = ZERO
    Q_M: Fraction = ZERO
    E_relief: Fraction = ZERO
    tier_unknown_spm: Fraction = ZERO
    by_line: Mapping[int, tuple[Fraction, Fraction, Fraction, Fraction]] = field(default_factory=dict)
    reasons: tuple[str, ...] = ()

    @classmethod
    def from_components(cls, c, **splits):
        reasons = c.reasons
        if c.oos_affected is None and not reasons:
            reasons = ("COMPONENT_UNKNOWN",)
        return cls(c.B0, c.B, c.E, c.D, c.Cp, c.U, c.Uc, c.O, reasons=reasons, **splits)


@dataclass(frozen=True, slots=True)
class Environment:
    policy: Policy
    criticality: Mapping[int, Fraction] = field(default_factory=dict)
    flat_tiers: bool = False


@dataclass(frozen=True, slots=True)
class Result:
    status: str
    value: Fraction | None
    rounded: Decimal | None
    unclamped: Fraction | None = None
    oos_charge: Fraction | None = None
    unknown_criticality_lines: int = 0


UNKNOWN = Result("unknown", None, None)
NEUTRAL = Result("neutral", None, None)


def _tier(total, splits):
    """A missing tier is PLAN. Keep the exact payload total despite display precision."""
    return total + sum((TIER_WEIGHTS.get(key, ONE) - 1) * _exact(n) for key, n in splits.items())


def _criticality(c, env, k):
    if not c.by_line:
        return UNKNOWN
    sums = [ZERO] * 4
    totals = [ZERO] * 4
    missing = 0
    for line, values in c.by_line.items():
        if len(values) != 4 or any(_exact(n) < 0 for n in values):
            raise ValueError("INVALID_ALLOCATION")
        level = env.criticality.get(line)
        if level is None:
            missing += 1
            level = ZERO
        if not 0 <= _exact(level) <= 1:
            raise ValueError("INVALID_CRITICALITY")
        weight = 1 + k * _exact(level)
        for i, n in enumerate(values):
            totals[i] += _exact(n)
            sums[i] += weight * _exact(n)
    if totals != [c.D, c.Cp, c.Uc, c.O]:
        return UNKNOWN
    d, cp, uc, o = sums
    if d <= 0:
        return UNKNOWN
    result = canonical.formula(d, ZERO, cp, uc, o, env.policy)
    charge = 100 * o / d
    return Result(
        canonical.policy_status(env.policy).lower(),
        result.final,
        result.score,
        result.base - charge,
        charge,
        missing,
    )


def score(c: ExtendedComponents, cand: Candidate, env: Environment | Policy) -> Result:
    """The shared status gate precedes all arithmetic, including experimental controls."""
    if isinstance(env, Policy):
        env = Environment(env)
    policy = env.policy
    if (
        c.reasons
        or None in (c.B0, c.B, c.E, c.D, c.Cp, c.U, c.Uc, c.O)
        or canonical.score_policy_errors(policy)
    ):
        return UNKNOWN
    b, e, d, cp, u, uc, o = map(_exact, (c.B, c.E, c.D, c.Cp, c.U, c.Uc, c.O))
    if d != b - e:
        raise ValueError("INCONSISTENT_DENOMINATOR")
    if b == 0 or d <= 0:
        return NEUTRAL
    result = canonical.formula(b, e, cp, uc, o, policy)
    family = cand.family
    p = cand.params
    status = canonical.policy_status(policy).lower()
    base = result.base
    # A weight-only comparison must preserve the original policy's OOS denominator.
    charge = 100 * o / (b if canonical.charge_basis(policy) == "B" else d)
    if family == "SC0":
        return Result(status, result.final, result.score, base - charge, charge)
    if family == "SC1":
        base += 100 * (p["wA"] - canonical.attainment_weight(policy)) * (result.A - result.H)
    elif family in ("SC2", "SC3"):
        shortfall = c.S_M if family == "SC2" else c.Q
        if shortfall is None:
            return UNKNOWN
        # Match the specified shortfall first. The divisor remains B even after relief.
        rate = p[PARAMS[family]]
        base -= 100 * (canonical.attainment_weight(policy) - rate) * min(uc, _exact(shortfall)) / b
    elif family == "SC4":
        if not env.flat_tiers:
            d, cp, o = _tier(d, c.D_tier), _tier(cp, c.Cp_tier), _tier(o, c.O_tier)
            if d <= 0:
                return UNKNOWN
            # The registered weighted DEC-33 variant explicitly uses weighted net demand.
            charge = 100 * o / d
        base = 100 * (min(cp, d) + p["rho"] * min(uc, max(ZERO, d - cp))) / d
    elif family == "SC5":
        return _criticality(c, env, p["k"])
    elif family == "SC6":
        base = 100 * result.H
    elif family == "SC7":
        output = cp + u
        old_adherence = cp / output if output else ONE
        base = 70 * min(ONE, output / d) + 30 * old_adherence
    elif family == "SC8":
        if c.available is None or c.available <= 0:
            return UNKNOWN
        base = 100 * min(ONE, (cp + u) / _exact(c.available))
    elif family == "SC9":
        base = 100 * result.A
    raw = base - charge
    value = min(Fraction(100), max(ZERO, raw))
    return Result(status, value, canonical.round_half_up(value, 1), raw, charge)
