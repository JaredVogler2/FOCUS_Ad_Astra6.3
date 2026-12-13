"""Rework duration evidence, exact estimates and the descriptive clock report.

The producer's active-elapsed episode feed alone calibrates the planner. Raw
clock unions support inspection of the producer's measurements.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache
from math import ceil, comb
from types import MappingProxyType

from focus.codec import content_sha256
from focus.data.duration_clock import (
    ClockRow,
    EpisodeMetrics,
    admit_latest_revisions,
    episode_metrics,
    interval_union,
    revision_rank,
    union_length,
)
from focus.data.snapshot_builder import AdmissionError
from focus.data.source_values import SourceValueError, canonical_value
from focus.data.sourcetime import SourceTimeError, parse_datetime
from focus.ids import digest_id
from focus.policy import Policy, PolicyError
from focus.timebase import as_utc

__all__ = (
    "ClockRow",
    "Comparable",
    "DurationStatistic",
    "Episode",
    "EpisodeMetrics",
    "ExcludedEpisode",
    "GroupKey",
    "admit_episodes",
    "admit_latest_revisions",
    "compute_statistics",
    "continuous_quantile",
    "display_minutes",
    "duration_method",
    "episode_metrics",
    "group_keys",
    "interval_union",
    "quantile_interval",
    "revision_rank",
    "statistic_for",
    "union_length",
)

type GroupKey = tuple[str, str, str | None, str | None, int | None]

_METHOD = (
    "v1. Only verified completed duration episodes supply active elapsed minutes. "
    "The producer unions all owners' intervals using the running maximum and preserves gaps. "
    "Raw clocks support reporting only. Match class, team, model and crew, then approved broader groups. "
    "No source supplies process or job revision for matching. Use the latest visible episode revision, "
    "continuous percentiles, exact binomial ranks for P75, half-even display to six decimal places "
    "and ceiling of the exact selected value for scheduling."
)
_QUANTILES = {
    "P50": Fraction(1, 2),
    "P55": Fraction(11, 20),
    "P75": Fraction(3, 4),
    "P90": Fraction(9, 10),
}


@dataclass(frozen=True, slots=True)
class Comparable:
    rework_class: str
    team: str | None
    model: str | None
    total_mechanics: int | None


@dataclass(frozen=True, slots=True)
class _Offer:
    key: str
    revision: str
    cls: str
    team: str | None
    model: str | None
    crew: int | None
    status: str
    person_effort: Fraction | None
    cycle: Fraction | None
    source: str | None
    observed_at: datetime | None
    ordinal: int
    dataset_id: str


@dataclass(frozen=True, slots=True)
class Episode(_Offer):
    elapsed: Fraction
    completed_at: datetime
    reason: None = None


@dataclass(frozen=True, slots=True)
class ExcludedEpisode(_Offer):
    elapsed: Fraction | None
    completed_at: datetime | None
    reason: str


@dataclass(frozen=True, slots=True)
class DurationStatistic:
    id: str
    policy_id: str
    group_level: str
    cls: str
    team: str | None
    model: str | None
    crew: int | None
    group_key_sha: str
    measurement_basis: str
    raw_count: int
    admitted_count: int
    excluded_count: int
    exclusions: Mapping[str, int]
    mean: Fraction | None
    p50: Fraction | None
    p55: Fraction | None
    p75: Fraction | None
    p90: Fraction | None
    p75_lower: Fraction | None
    p75_upper: Fraction | None
    confidence_level: Fraction
    achieved_coverage: Fraction | None
    sample_start: datetime | None
    sample_end: datetime | None
    sufficient: bool
    stale: bool
    usable: bool
    selected_statistic: str
    selected_minutes: Fraction | None
    scheduled_ticks: int | None
    source_sha: str
    method_sha: str
    method: str

    @property
    def key(self) -> GroupKey:
        return self.group_level, self.cls, self.team, self.model, self.crew


def display_minutes(value: Fraction) -> Decimal:
    """Round the exact rational once, independently of the active Decimal context."""
    scaled = round(value * 1_000_000)  # Fraction implements ties to even.
    digits = Decimal(scaled).as_tuple().digits
    return Decimal((int(value < 0), digits, -6))


def continuous_quantile(ordered: Sequence[Fraction], p: Fraction) -> Fraction:
    """Interpolate an already sorted sample using the SQL PERCENTILE_CONT definition."""
    if not ordered or not 0 <= p <= 1:
        raise ValueError("INVALID_QUANTILE")
    h = (len(ordered) - 1) * p
    lo = int(h)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (h - lo) * (ordered[hi] - ordered[lo])


@lru_cache(maxsize=256)
def _interval_ranks(n: int, p: Fraction, level: Fraction) -> tuple[int, int, Fraction] | None:
    """Exact 1-based ranks. Grow from the center, computing only neighboring binomial weights."""
    a, d = p.numerator, p.denominator
    b = d - a
    total = d**n
    lo = min(max(1, n * a // d), n - 1)
    hi = lo + 1
    # w[k] = C(n,k) * a**k * b**(n-k). Keep w[lo] and w[hi-1] at the edges.
    covered = left = right = comb(n, lo) * a**lo * b ** (n - lo)
    while covered * level.denominator < level.numerator * total:
        down = left * lo * b // ((n - lo + 1) * a) if lo > 1 else -1
        up = right * (n - hi + 1) * a // (hi * b) if hi < n else -1
        if down < 0 and up < 0:
            return None
        if down >= up:
            lo -= 1
            left = down
            covered += down
        else:
            hi += 1
            right = up
            covered += up
    return lo, hi, Fraction(covered, total)


def quantile_interval(
    ordered: Sequence[Fraction], p: Fraction, level: Fraction
) -> tuple[Fraction, Fraction, Fraction] | None:
    """Bounds and achieved coverage, or None when no supported interval reaches the target."""
    n = len(ordered)
    if not 2 <= n <= 5000:
        return None
    if not 0 < p < 1 or not 0 < level < 1:
        raise ValueError("INVALID_QUANTILE_INTERVAL")
    ranks = _interval_ranks(n, p, level)
    if ranks is None:
        return None
    lo, hi, coverage = ranks
    return ordered[lo - 1], ordered[hi - 1], coverage


def _minutes(value: object) -> Fraction | None:
    """Use the same lossless decimal contract as the landing feed."""
    try:
        text = canonical_value("decimal(19,6)", value)
    except SourceValueError:
        return None
    return Fraction(text) if text is not None else None


def _utc(value: object) -> datetime:
    stamp = parse_datetime(value)
    return stamp.replace(tzinfo=UTC) if stamp.tzinfo is None else as_utc(stamp)


def _latest(rows, cutoff):
    """Also accept raw revision lists for replay. Keep each original capture ordinal."""
    latest = {}
    conflicts = set()
    for ordinal, row in enumerate(rows):
        try:
            observed = _utc(row["OBSERVED_AT_UTC"]) if "OBSERVED_AT_UTC" in row else None
        except (SourceTimeError, OverflowError):
            raise AdmissionError(
                "SOURCE_VALUE_INVALID", ("duration_episodes", ordinal, "OBSERVED_AT_UTC")
            ) from None
        if observed is not None and observed > cutoff:
            continue
        key, revision = row.get("EPISODE_KEY"), row.get("SOURCE_REVISION")
        if (
            not isinstance(key, str)
            or not 1 <= len(key) <= 256
            or not isinstance(revision, str)
            or len(revision) > 64
        ):
            raise AdmissionError("SOURCE_VALUE_INVALID", ("duration_episodes", ordinal))
        rank = revision_rank(revision)
        prior = latest.get(key)
        if prior is None or rank > prior[0]:
            latest[key] = rank, ordinal, row, observed
            conflicts.discard(key)
        elif rank == prior[0] and row != prior[2]:
            conflicts.add(key)
    for key in sorted(latest):
        _, ordinal, row, observed = latest[key]
        if key in conflicts:
            raise AdmissionError(
                "SOURCE_VALUE_INVALID", ("duration_episodes", ordinal, "REVISION_CONFLICT")
            )
        yield key, ordinal, row, observed


def admit_episodes(
    rows: Iterable[Mapping[str, object]],
    policy: Policy,
    cutoff: datetime,
    *,
    dataset_id: str = "duration_episodes",
) -> tuple[list[Episode], list[ExcludedEpisode]]:
    """Retain each visible winning revision and the first reason for any exclusion."""
    from focus.data.durations import rework_classes

    admitted, excluded = [], []
    classes = rework_classes(policy)
    for key, ordinal, row, observed in _latest(rows, as_utc(cutoff)):
        cls, status = row.get("REWORK_CLASS"), row.get("STATUS")
        if cls not in classes or not isinstance(status, str) or len(status) > 24:
            raise AdmissionError("SOURCE_VALUE_INVALID", ("duration_episodes", ordinal))
        try:
            team = canonical_value("nvarchar(80)", row.get("TEAM"))
            model = canonical_value("varchar(10)", row.get("MODEL"))
        except SourceValueError:
            raise AdmissionError("SOURCE_VALUE_INVALID", ("duration_episodes", ordinal)) from None
        elapsed = _minutes(row.get("ELAPSED_MINUTES"))
        effort, cycle = _minutes(row.get("PERSON_EFFORT_MINUTES")), _minutes(row.get("CYCLE_MINUTES"))
        crew = row.get("CREW")
        try:
            completed = _utc(row.get("COMPLETED_AT_UTC"))
        except (SourceTimeError, OverflowError):
            completed = None
        fields = {
            "key": key,
            "revision": row["SOURCE_REVISION"],
            "cls": cls,
            "team": team,
            "model": model,
            "crew": crew if type(crew) is int and 1 <= crew <= 32767 else None,
            "status": status,
            "person_effort": effort if effort is not None and effort >= 0 else None,
            "cycle": cycle if cycle is not None and cycle > 0 else None,
            "source": row.get("SOURCE"),
            "observed_at": observed,
            "ordinal": ordinal,
            "dataset_id": dataset_id,
            "elapsed": elapsed,
            "completed_at": completed,
        }
        if elapsed is None:
            reason = "ELAPSED_INVALID"
        elif status != "verified_complete":
            reason = "STATUS_" + status.upper()
        elif elapsed <= 0:
            reason = "ELAPSED_NONPOSITIVE"
        elif completed is None:
            reason = "COMPLETED_AT_MISSING"
        else:
            admitted.append(Episode(**fields))
            continue
        excluded.append(ExcludedEpisode(**fields, reason=reason))
    return admitted, excluded


def group_keys(episode: Episode | ExcludedEpisode) -> tuple[GroupKey, ...]:
    """Each offered episode counts at every group level supported by its known context."""
    cls, team, model, crew = episode.cls, episode.team, episode.model, episode.crew
    keys = []
    if team is not None:
        if model is not None and crew is not None:
            keys.append(("EXACT", cls, team, model, crew))
        keys.append(("CLASS_TEAM", cls, team, None, None))
    keys.append(("CLASS", cls, None, None, None))
    return tuple(keys)


def _source_values(ep: Episode) -> tuple:
    """Hash the admitted values independently of capture order and run identity."""
    return (
        ep.key,
        ep.revision,
        ep.cls,
        ep.team,
        ep.model,
        ep.crew,
        ep.status,
        ep.elapsed,
        ep.person_effort,
        ep.cycle,
        ep.completed_at,
        ep.source,
        ep.observed_at,
    )


def duration_method(policy: Policy) -> tuple[str, int, int, Fraction, str]:
    """Use one method identity for admitted estimates and scenario selections."""
    from focus.data.durations import default_statistic, duration_tick, group_fallback, stale_after_days

    available = policy.seq("duration.available_statistics")
    minimum = policy.int("duration.minimum_fixture_sample")
    confidence = Fraction(policy.decimal("duration.confidence_level"))
    selected, age, tick = default_statistic(policy), stale_after_days(policy), duration_tick(policy)
    if minimum < 1 or age < 0 or not 0 < confidence < 1 or 1000 % confidence.denominator:
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "invalid duration sample, age or confidence")
    if tick != "CEIL_MINUTE" or selected not in available or set(available) != {*_QUANTILES, "MEAN"}:
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "invalid duration statistic or tick")
    method_sha = content_sha256(
        (_METHOD, available, selected, tick, minimum, age, confidence, group_fallback(policy))
    )
    return selected, minimum, age, confidence, method_sha


def compute_statistics(
    episodes: Iterable[Episode],
    excluded: Iterable[ExcludedEpisode],
    policy: Policy,
    cutoff: datetime,
    policy_id: str,
) -> list[DurationStatistic]:
    if policy_id != policy.policy_id:
        raise AdmissionError("POLICY_MISMATCH")
    cutoff = as_utc(cutoff)
    selected, minimum, age, confidence, method_sha = duration_method(policy)
    groups = defaultdict(list)
    reasons = defaultdict(Counter)
    seen = set()
    for ep in sorted(episodes, key=lambda e: e.key):
        if ep.key in seen:
            raise AdmissionError("SOURCE_VALUE_INVALID", ("duration_episodes", ep.ordinal, "DUPLICATE"))
        seen.add(ep.key)
        for key in group_keys(ep):
            groups[key].append(ep)
    for ep in excluded:
        if ep.key in seen:
            raise AdmissionError("SOURCE_VALUE_INVALID", ("duration_episodes", ep.ordinal, "DUPLICATE"))
        seen.add(ep.key)
        for key in group_keys(ep):
            reasons[key][ep.reason] += 1

    result = []
    for key in sorted(groups.keys() | reasons.keys()):
        level, cls, team, model, crew = key
        sample, counts = groups[key], reasons[key]
        n, rejected = len(sample), counts.total()
        xs = sorted(ep.elapsed for ep in sample)
        start = min((ep.completed_at for ep in sample), default=None)
        end = max((ep.completed_at for ep in sample), default=None)
        sufficient = n >= minimum
        stale = end is not None and (cutoff - end).days > age
        usable = sufficient and not stale
        values = {name: continuous_quantile(xs, p) if n else None for name, p in _QUANTILES.items()}
        values["MEAN"] = sum(xs, Fraction()) / n if n else None
        minutes = values[selected]
        interval = quantile_interval(xs, _QUANTILES["P75"], confidence)
        lower, upper, coverage = interval or (None, None, None)
        result.append(
            DurationStatistic(
                id=digest_id("DUR", (policy_id, *key)),
                policy_id=policy_id,
                group_level=level,
                cls=cls,
                team=team,
                model=model,
                crew=crew,
                group_key_sha=content_sha256(key),
                measurement_basis="ELAPSED_ACTIVE",
                raw_count=n + rejected,
                admitted_count=n,
                excluded_count=rejected,
                exclusions=MappingProxyType(dict(sorted(counts.items()))),
                mean=values["MEAN"],
                p50=values["P50"],
                p55=values["P55"],
                p75=values["P75"],
                p90=values["P90"],
                p75_lower=lower,
                p75_upper=upper,
                confidence_level=confidence,
                achieved_coverage=coverage,
                sample_start=start,
                sample_end=end,
                sufficient=sufficient,
                stale=stale,
                usable=usable,
                selected_statistic=selected,
                selected_minutes=minutes,
                scheduled_ticks=ceil(minutes) if usable else None,
                source_sha=content_sha256([_source_values(ep) for ep in sample]),
                method_sha=method_sha,
                method=_METHOD,
            )
        )
    return result


def statistic_for(
    job: Comparable,
    statistics: Mapping[GroupKey, DurationStatistic] | Sequence[DurationStatistic],
    policy: Policy,
) -> DurationStatistic | None:
    """Use an index for fleet lookups. Never broaden beyond the policy's explicit chain."""
    from focus.data.durations import group_fallback

    if not isinstance(statistics, Mapping):
        statistics = {s.key: s for s in statistics}
    cls, team = job.rework_class, job.team
    keys = {
        "EXACT": ("EXACT", cls, team, job.model, job.total_mechanics),
        "CLASS_TEAM": ("CLASS_TEAM", cls, team, None, None),
        "CLASS": ("CLASS", cls, None, None, None),
    }
    for level in ("EXACT", *group_fallback(policy)):
        if level not in keys:
            raise PolicyError("POLICY_VALUE_FORBIDDEN", "invalid duration fallback")
        stat = statistics.get(keys[level])
        if stat is not None:
            if stat.policy_id != policy.policy_id:
                raise AdmissionError("POLICY_MISMATCH")
            if stat.key != keys[level]:
                raise AdmissionError("PROJECTION_KEY_MISMATCH")
            if stat.usable:
                return stat
    return None
