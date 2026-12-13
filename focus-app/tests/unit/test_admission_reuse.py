"""Exact source-time conversion, ordinal evidence and dependency flags on dense admissions."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from focus.config import load_settings
from focus.data import qualifications
from focus.data.datasets import CaptureResult
from focus.data.readiness import DispositionBook
from focus.data.scope import ScopeConfig, build_census
from focus.data.sourcetime import (
    SourceTimeError,
    SourceTimezonePolicyInvalid,
    TimezonePolicy,
    _text_instant,
)
from focus.ids import digest_id
from focus.policy import load_policy_set
from tests.unit.test_propagation import _apply, _dense, _inventory, _report, _topology
from tests.unit.test_qualifications import _alt, _job, _none, _req

WEST = "America/Los_Angeles"
FOLD = "2026-11-01T01:30:00"
GAP = "2026-03-08 02:15:12.123456"


@pytest.fixture(scope="module")
def policies():
    return load_policy_set(load_settings({}))


def test_text_clock_reuse_counts_each_resolution_for_each_dataset_and_policy():
    first = TimezonePolicy.from_settings({"east": "America/New_York"}, "UTC", WEST)
    second = TimezonePolicy.from_settings(None, "UTC", WEST)
    for policy, dataset in ((first, "a"), (first, "a"), (first, "b"), (second, "a")):
        assert policy.instant(dataset, "when", FOLD) == datetime(2026, 11, 1, 8, 30, tzinfo=UTC)
        assert policy.instant(dataset, "when", GAP) == datetime(2026, 3, 8, 10, tzinfo=UTC)
    assert first.instant("east", "when", FOLD) == datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    assert first.instant("east", "when_UTC", FOLD) == datetime(2026, 11, 1, 1, 30, tzinfo=UTC)
    assert first.instant("east", "WhenUtc", GAP) == datetime(2026, 3, 8, 2, 15, 12, 123456, tzinfo=UTC)
    assert first.instant("b", "when", FOLD + "-08:00") == datetime(2026, 11, 1, 9, 30, tzinfo=UTC)
    assert first.counter.snapshot() == {
        "a": {"SHIFT_FORWARD": 2, "FIRST_OCCURRENCE": 2},
        "b": {"SHIFT_FORWARD": 1, "FIRST_OCCURRENCE": 1},
        "east": {"SHIFT_FORWARD": 0, "FIRST_OCCURRENCE": 1},
    }
    assert second.counter.snapshot() == {"a": {"SHIFT_FORWARD": 1, "FIRST_OCCURRENCE": 1}}


def test_clock_reuse_excludes_driver_values_and_preserves_errors():
    policy = TimezonePolicy.from_settings(None, "UTC")
    zone = ZoneInfo(WEST)
    aware = datetime.fromisoformat(FOLD).replace(tzinfo=zone)
    later = aware.replace(fold=1)
    assert aware == later
    assert policy.instant("driver", "when", later) - policy.instant(
        "driver", "when", aware
    ) == timedelta(hours=1)

    class Driver(datetime):
        __hash__ = None

    assert policy.instant("driver", "when", Driver.fromisoformat(FOLD + "-08:00")) == later.astimezone(
        UTC
    )
    for name in ("first", "second"):
        with pytest.raises(SourceTimeError) as exc:
            policy.instant(name, "when", FOLD)
        assert (exc.value.code, exc.value.entry) == ("SOURCE_TIMEZONE_POLICY_MISSING", name)
        with pytest.raises(SourceTimeError) as exc:
            policy.instant(name, "when", "0001-01-01T00:00:00+01:00")
        assert (exc.value.code, exc.value.entry) == ("BAD_SOURCE_DATETIME", name)
        for bad in (FOLD + ".0000001", GAP + "Z" * 1_000, []):
            with pytest.raises(SourceTimeError) as exc:
                policy.instant(name, "when", bad)
            assert (exc.value.code, exc.value.entry) == ("BAD_SOURCE_DATETIME", None)
    assert not policy.counter.snapshot()


def test_text_clock_cache_is_bounded_and_distinguishes_zone_identity():
    policy = TimezonePolicy.from_settings(None, "UTC", WEST)
    other = replace(policy, fixture_zone=ZoneInfo.no_cache(WEST))
    _text_instant.cache_clear()
    try:
        policy.instant("one", "when", FOLD)
        policy.instant("two", "when", FOLD)
        other.instant("one", "when", FOLD)
        assert _text_instant.cache_info().hits == 1
        assert _text_instant.cache_info().misses == 2
        start = datetime(2026, 7, 1)
        for n in range(4100):
            policy.instant("one", "when_UTC", (start + timedelta(seconds=n)).isoformat())
        assert _text_instant.cache_info().currsize == _text_instant.cache_info().maxsize == 4096
    finally:
        _text_instant.cache_clear()


def test_qualification_clocks_are_per_capture_and_ordinals_are_never_coalesced(policies, monkeypatch):
    master = CaptureResult("master_task_list", "ROWS", (_job("job"), _job("other")))
    census = build_census(master, ScopeConfig("DEMO", "787"), policies.planning)
    requirements = CaptureResult(
        "soi_cert_requirements",
        "ROWS",
        (
            _req("A", REQ_CERT="N"),
            _req("A", SNAPSHOT_TS=FOLD, SOURCE_REVISION=1),
            _req("A", SNAPSHOT_TS=FOLD, SOURCE_REVISION=2),
            _req("B", "other", SNAPSHOT_TS="malformed"),
        ),
        receipt={"source_timezone": WEST},
    )
    alternatives = CaptureResult(
        "requirement_alternatives",
        "ROWS",
        (_alt("A") | {"SNAPSHOT_TS": FOLD}, _alt("C") | {"SNAPSHOT_TS": FOLD}),
        receipt={"source_timezone": "UTC"},
    )
    dropped = CaptureResult(
        "requirement_census",
        "ROWS",
        (_none("outside"), _none(evidence="")),
        receipt={"source_timezone": "not-a-time-zone"},
    )
    tz = TimezonePolicy.from_settings({"requirement_alternatives": "America/New_York"}, "UTC", "UTC")
    run = digest_id("RUN", "admission-reuse")
    called = []
    real = qualifications._clock_policy

    def count(capture, policy):
        called.append(capture.dataset)
        return real(capture, policy)

    monkeypatch.setattr(qualifications, "_clock_policy", count)
    built, _ = qualifications.build_requirements(
        census, requirements, alternatives, dropped, policies.planning, run_id=run, tz=tz
    )
    assert called == [requirements.dataset, alternatives.dataset]
    evidence = built[census.job_index[21, "job"]].bundle.evidence
    assert [(ref.ordinal, ref.revision) for ref in evidence] == [(1, 1), (2, 2), (0, None), (1, None)]
    assert [ref.source_timezone for ref in evidence] == [
        WEST,
        WEST,
        "America/New_York",
        "America/New_York",
    ]
    assert [ref.source_clock.hour for ref in evidence] == [8, 8, 5, 5]
    assert built[census.job_index[21, "other"]].bundle.evidence[0].source_clock is None
    assert tz.counter.snapshot() == {
        dataset: {"SHIFT_FORWARD": 0, "FIRST_OCCURRENCE": 2}
        for dataset in (requirements.dataset, alternatives.dataset)
    }
    active = replace(dropped, rows=(_none(),))
    with pytest.raises(SourceTimezonePolicyInvalid):
        qualifications.build_requirements(census, (), (), active, policies.planning, run_id=run, tz=tz)
    with pytest.raises(IndexError):
        qualifications.evidence_ref(active, 2, run, tz)


def test_live_dependency_flags_match_reference_for_all_barriers_and_partners(policies):
    census, ids = _inventory(policies)
    topology = _topology(
        ids, [(1, 5), (2, 6), (3, 7), (5, 8), (6, 8), (8, 9), (9, 0)], [(4, 5), (7, 8)]
    )
    direct, sparse = DispositionBook(census), DispositionBook(census)
    for book in (direct, sparse):
        for i, barrier in enumerate(("QUARANTINED", "EXCLUDED", "BLOCKED"), 1):
            book.add(ids[i], barrier, "PART_RELEASE_UNKNOWN")
        book.flag_conditional(ids[4], "PART_CONDITIONAL")
        book.flag_executable_only(ids[4], "PART_NOT_RECEIVED")
    _dense(topology, direct)
    _apply(topology, sparse)
    assert _report(sparse) == _report(direct)
    for ident in ids:
        assert sparse.dependency_state(ident) == (
            direct.unschedulable(ident),
            direct.executable_only_any(ident),
            direct.conditional_any(ident),
        )
