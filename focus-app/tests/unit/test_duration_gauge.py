"""Exact rework calibration, revisions, censoring and policy-bound lookups."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext
from fractions import Fraction
from math import comb
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.duration_gauge import (
    Comparable,
    Episode,
    ExcludedEpisode,
    admit_episodes,
    compute_statistics,
    continuous_quantile,
    display_minutes,
    group_keys,
    quantile_interval,
    statistic_for,
)
from focus.data.snapshot_builder import AdmissionError
from focus.ids import digest_id
from focus.policy import load_policy

ROOT = Path(__file__).resolve().parents[2]
CUT = datetime(2026, 10, 26, 10, tzinfo=UTC)
NC = Comparable("NC", "PROD-B", "9", 2)


@pytest.fixture(scope="module")
def policy():
    return load_policy(ROOT, "rebuild-v1")


@pytest.fixture(scope="module")
def feed():
    return strict_loads(
        (ROOT / "fixtures/inputs/manufacturing_demo/duration_episodes.json").read_bytes()
    )["rows"]


@pytest.fixture
def nc(feed):
    return [row.copy() for row in feed if row["REWORK_CLASS"] == "NC"]


def stats(rows, policy, *, cutoff=CUT):
    admitted, excluded = admit_episodes(rows, policy, cutoff)
    return compute_statistics(admitted, excluded, policy, cutoff, policy.policy_id)


def test_percentiles_exact_on_fixture(feed, policy):
    groups = stats(feed, policy)
    assert len(groups) == 9
    assert {s.cls for s in groups} == {"NC", "PU", "CI"}
    assert {s.group_level for s in groups} == {"EXACT", "CLASS_TEAM", "CLASS"}
    for s in groups:
        assert s.admitted_count == s.raw_count == 30
        assert s.excluded_count == 0 and not s.exclusions
        assert s.measurement_basis == "ELAPSED_ACTIVE"
        assert s.mean == s.p50 == Fraction("44.5")
        assert (s.p55, s.p75, s.p90) == (Fraction("45.95"), Fraction("51.75"), Fraction("56.1"))
        assert (s.p75_lower, s.p75_upper) == (48, 56)
        assert s.achieved_coverage == Fraction(sum(comb(30, k) * 3**k for k in range(19, 27)), 4**30)
        assert s.achieved_coverage > s.confidence_level == Fraction(9, 10)
        assert s.selected_statistic == "P75" and s.selected_minutes == s.p75
        assert s.scheduled_ticks == 52 and s.sufficient and s.usable and not s.stale
        assert s.id == digest_id("DUR", (policy.policy_id, *s.key))
        assert s.group_key_sha == content_sha256(s.key)
        assert len(s.source_sha) == len(s.method_sha) == 64
        assert s.sample_start < s.sample_end < CUT
        assert "process" in s.method and "revision" in s.method
    assert strict_loads(canonical_bytes(groups))[0]["p75"] == {"num": 207, "den": 4}


def test_scheduled_minutes_are_ceiling_of_elapsed_p75_not_effort(nc, policy):
    for row in nc:
        row.update(PERSON_EFFORT_MINUTES="888", CYCLE_MINUTES="777")
    stat = statistic_for(NC, stats(nc, policy), policy)
    assert stat.group_level == "EXACT" and stat.selected_minutes == Fraction("51.75")
    assert stat.scheduled_ticks == 52
    # P75 lands one quarter of a millionth above 30. Ceiling precedes any display rounding.
    nc.extend(dict(nc[0], EPISODE_KEY=f"extra-{n}") for n in range(2))
    rows = [dict(r, ELAPSED_MINUTES="30.000001" if i >= 24 else "30") for i, r in enumerate(nc)]
    precise = statistic_for(NC, stats(rows, policy), policy)
    assert precise.selected_minutes == Fraction("30.00000025")
    assert display_minutes(precise.selected_minutes) == 30 and precise.scheduled_ticks == 31


def test_reopened_and_unverified_are_censored_not_dropped(nc, policy):
    rows = nc + [dict(nc[0], EPISODE_KEY=s, STATUS=s) for s in ("reopened", "unverified")]
    for s in stats(rows, policy):
        assert (s.raw_count, s.admitted_count, s.excluded_count) == (32, 30, 2)
        assert s.exclusions == {"STATUS_REOPENED": 1, "STATUS_UNVERIFIED": 1}
        assert s.scheduled_ticks == 52
    assert stats(rows, policy)[0].source_sha == stats(nc, policy)[0].source_sha


@pytest.mark.parametrize(
    ("minutes", "status", "reason"),
    [
        ("NaN", "reopened", "ELAPSED_INVALID"),
        ("1/2", "reopened", "ELAPSED_INVALID"),
        (None, "voided", "ELAPSED_INVALID"),
        (True, "verified_complete", "ELAPSED_INVALID"),
        ("0", "reopened", "STATUS_REOPENED"),
        ("-1", "VERIFIED_COMPLETE", "STATUS_VERIFIED_COMPLETE"),
        ("-1", "verified_complete", "ELAPSED_NONPOSITIVE"),
        ("0", "verified_complete", "ELAPSED_NONPOSITIVE"),
        ("1.5", "verified_complete", "COMPLETED_AT_MISSING"),
    ],
)
def test_first_failure_wins_and_empty_groups_remain_visible(nc, policy, minutes, status, reason):
    row = dict(nc[0], ELAPSED_MINUTES=minutes, STATUS=status, COMPLETED_AT_UTC=None)
    admitted, rejected = admit_episodes([row], policy, CUT)
    assert not admitted and isinstance(rejected[0], ExcludedEpisode)
    assert rejected[0].reason == reason and rejected[0].completed_at is None
    groups = stats([row], policy)
    assert len(groups) == 3
    for s in groups:
        assert s.raw_count == s.excluded_count == 1 and s.admitted_count == 0
        assert s.exclusions == {reason: 1}
        assert not s.usable and not s.sufficient
        assert s.mean is s.p50 is s.p55 is s.p75 is s.p90 is s.selected_minutes is None
        assert s.sample_start is s.sample_end is s.scheduled_ticks is None
        assert s.p75_lower is s.p75_upper is s.achieved_coverage is None
        assert s.confidence_level == Fraction(9, 10)
    assert not stats([], policy)


def test_skewed_sample_mean_above_p75_is_legal(nc, policy):
    nc[-1]["ELAPSED_MINUTES"] = "20000.000000"
    s = stats(nc, policy)[0]
    assert s.mean > s.p90 > s.p75
    assert s.usable and s.scheduled_ticks == 52


def test_insufficient_or_stale_cohort_is_unavailable(nc, policy):
    sparse = stats(nc[:-1], policy)
    assert all(not s.sufficient and not s.usable and s.scheduled_ticks is None for s in sparse)
    assert statistic_for(NC, sparse, policy) is None
    newest = stats(nc, policy)[0].sample_end
    boundary = newest + timedelta(days=366)
    assert all(s.usable for s in stats(nc, policy, cutoff=boundary - timedelta.resolution))
    stale = stats(nc, policy, cutoff=boundary)
    assert all(s.sufficient and s.stale and not s.usable and s.scheduled_ticks is None for s in stale)
    assert statistic_for(NC, stale, policy) is None


def test_group_fallback_order(nc, policy):
    # A single usable team and class, with two individually insufficient model groups.
    nc[0]["MODEL"] = "8"
    groups = {s.key: s for s in stats(nc, policy)}
    assert statistic_for(NC, groups, policy).group_level == "CLASS_TEAM"
    assert statistic_for(replace(NC, team="prod-b"), groups, policy).group_level == "CLASS"
    assert statistic_for(replace(NC, team="PROD-B "), groups, policy).group_level == "CLASS"
    assert statistic_for(replace(NC, rework_class="PU"), groups, policy) is None
    key = "duration.group_fallback"

    def chain(*levels):
        return replace(policy, values={**policy.values, key: replace(policy.raw(key), value=levels)})

    assert statistic_for(NC, groups, chain()) is None
    assert statistic_for(NC, groups, chain("CLASS", "CLASS_TEAM")).group_level == "CLASS"
    assert statistic_for(NC, groups, chain("CLASS_TEAM", "CLASS")).group_level == "CLASS_TEAM"


def test_optional_context_determines_group_membership(nc, policy):
    nc[0].update(CREW=0, CYCLE_MINUTES=0, PERSON_EFFORT_MINUTES="-1.0")
    nc[1].update(MODEL=None)
    nc[2].update(TEAM=None)
    admitted, rejected = admit_episodes(nc[:3], policy, CUT)
    assert not rejected
    assert admitted[0].crew is admitted[0].cycle is admitted[0].person_effort is None
    assert [len(group_keys(ep)) for ep in admitted] == [2, 2, 1]
    assert {s.group_level: s.raw_count for s in stats(nc[:3], policy)} == {"CLASS_TEAM": 2, "CLASS": 3}


@pytest.mark.parametrize(
    ("selection", "expected_ticks"),
    [
        ("P50", 45),
        ("P55", 46),
        ("MEAN", 45),
        ("P75", 52),
        ("P90", 57),
    ],
)
def test_statistic_toggle_preserves_prior_statistics(nc, policy, selection, expected_ticks):
    before = stats(nc, policy)
    original_bytes = canonical_bytes(before)
    alternative = policy.with_overrides({"duration.default_statistic": selection})
    after = stats(nc, alternative)
    assert canonical_bytes(before) == original_bytes
    for old, new in zip(before, after, strict=True):
        assert new.id != old.id and new.policy_id != old.policy_id and new.key == old.key
        assert new.source_sha == old.source_sha
        assert new.selected_statistic == selection and new.scheduled_ticks == expected_ticks
        assert new.p75 == old.p75 and old.scheduled_ticks == 52
        assert (new.method_sha == old.method_sha) == (selection == "P75")


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [
        ("0.0000005", "0.000000"),
        ("0.0000015", "0.000002"),
        ("0.0000025", "0.000002"),
        ("-0.0000015", "-0.000002"),
        ("9999999999999.3333345", "9999999999999.333334"),
    ],
)
def test_one_rounding_rule(minutes, expected):
    with localcontext() as context:
        context.prec = 3
        assert str(display_minutes(Fraction(minutes))) == expected
        assert display_minutes(Fraction(1, 3)) == Decimal("0.333333")


@pytest.mark.parametrize("reverse", [False, True])
def test_episode_duplicate_key_counts_once(nc, policy, reverse):
    row = nc[0]
    revisions = [
        dict(row, SOURCE_REVISION=rev, ELAPSED_MINUTES=i + 1)
        for i, rev in enumerate(["B", "1", "02", "2"])
    ]
    if reverse:
        revisions.reverse()
    admitted, rejected = admit_episodes(revisions, policy, CUT, dataset_id="DS-test")
    assert not rejected and len(admitted) == 1 and isinstance(admitted[0], Episode)
    ep = admitted[0]
    assert (ep.revision, ep.elapsed, ep.ordinal, ep.dataset_id) == (
        "2",
        4,
        0 if reverse else 3,
        "DS-test",
    )
    void = dict(row, SOURCE_REVISION="10", STATUS="voided")
    admitted, rejected = admit_episodes([*revisions, void], policy, CUT)
    assert not admitted and len(rejected) == 1 and rejected[0].reason == "STATUS_VOIDED"
    assert rejected[0].revision == "10" and rejected[0].ordinal == 4
    assert all((s.raw_count, s.excluded_count) == (1, 1) for s in stats([*revisions, void], policy))


def test_visibility_uses_observation_time_and_utc(nc, policy):
    first = dict(
        nc[0], OBSERVED_AT_UTC="2026-10-26T06:00:00-04:00", COMPLETED_AT_UTC="2026-10-27T07:00:00"
    )
    later = dict(
        first, SOURCE_REVISION="2", STATUS="voided", OBSERVED_AT_UTC=CUT + timedelta.resolution
    )
    admitted, rejected = admit_episodes([later, first], policy, CUT)
    assert not rejected and admitted[0].ordinal == 1
    assert admitted[0].observed_at == CUT and admitted[0].completed_at == datetime(
        2026, 10, 27, 7, tzinfo=UTC
    )
    assert stats([later, first], policy)[0].sample_end > CUT
    assert (
        admit_episodes([later, first], policy, CUT + timedelta.resolution)[1][0].reason
        == "STATUS_VOIDED"
    )


def test_reject_conflicting_winner_and_impossible_class(nc, policy):
    for bad in [dict(nc[0], ELAPSED_MINUTES="44"), dict(nc[1], REWORK_CLASS="UNKNOWN")]:
        with pytest.raises(AdmissionError, match="SOURCE_VALUE_INVALID"):
            admit_episodes([nc[0], bad], policy, CUT)


def test_source_hash_stable_across_replay_changes_with_winner(nc, policy):
    before = stats(nc, policy)
    assert stats(reversed(nc), policy) == before
    nc[0]["SOURCE_REVISION"] = "2"
    after = stats(nc, policy)
    assert after[0].source_sha != before[0].source_sha and after[0].method_sha == before[0].method_sha


def test_quantile_boundaries_and_interval_limits():
    xs = [Fraction(9), Fraction(22)]
    assert continuous_quantile(xs, Fraction(0)) == 9
    assert continuous_quantile(xs, Fraction(1)) == 22
    assert continuous_quantile(xs[:1], Fraction(1, 2)) == 9
    with pytest.raises(ValueError):
        continuous_quantile([], Fraction(1, 2))
    p, level = Fraction(3, 4), Fraction(9, 10)
    for n in (0, 1, 2, 5001):
        assert quantile_interval(range(n), p, level) is None
    lo, hi, coverage = quantile_interval(range(5000), p, level)
    assert 0 < lo < 3750 < hi < 5000 and level <= coverage < 1


def test_interval_exact_against_full_binomial_weights():
    """Check neighbor recurrence and downward tie-break against direct combinations."""
    for n in range(2, 51):
        for p in (Fraction(1, 4), Fraction(1, 2), Fraction(3, 4), Fraction(9, 10)):
            a, d = p.numerator, p.denominator
            weights = [comb(n, k) * a**k * (d - a) ** (n - k) for k in range(n + 1)]
            for level in (Fraction(1, 3), Fraction(9, 10), Fraction(99, 100)):
                lo = min(max(1, n * a // d), n - 1)
                hi = lo + 1
                while Fraction(sum(weights[lo:hi]), d**n) < level and (lo > 1 or hi < n):
                    if hi == n or lo > 1 and weights[lo - 1] >= weights[hi]:
                        lo -= 1
                    else:
                        hi += 1
                coverage = Fraction(sum(weights[lo:hi]), d**n)
                expected = (lo, hi, coverage) if coverage >= level else None
                assert quantile_interval(range(1, n + 1), p, level) == expected


def test_policy_change_requires_fresh_statistic_index(nc, policy):
    newer = policy.with_overrides({"duration.default_statistic": "P90"})
    with pytest.raises(AdmissionError, match="POLICY_MISMATCH"):
        compute_statistics(*admit_episodes(nc, policy, CUT), newer, CUT, policy.policy_id)
    old = stats(nc, policy)
    with pytest.raises(AdmissionError, match="POLICY_MISMATCH"):
        statistic_for(NC, old, newer)
    with pytest.raises(AdmissionError, match="PROJECTION_KEY_MISMATCH"):
        statistic_for(NC, {("EXACT", "NC", "PROD-B", "9", 2): old[0]}, policy)


def test_duplicate_or_ambiguous_observations_cannot_inflate_samples(nc, policy):
    one = nc[0]
    conflict = dict(one, STATUS="unverified")
    superseding = dict(one, SOURCE_REVISION="2")
    for rows in ([one, conflict, superseding], [superseding, one, conflict]):
        episodes, rejected = admit_episodes(rows, policy, CUT)
        assert len(episodes) == 1 and not rejected and episodes[0].revision == "2"
    with pytest.raises(AdmissionError, match="SOURCE_VALUE_INVALID"):
        compute_statistics(episodes * 30, [], policy, CUT, policy.policy_id)
    for bad in ({"OBSERVED_AT_UTC": "invalid"}, {"TEAM": 123}, {"MODEL": 9}, {"EPISODE_KEY": None}):
        with pytest.raises(AdmissionError, match="SOURCE_VALUE_INVALID"):
            admit_episodes([dict(one, **bad)], policy, CUT)
