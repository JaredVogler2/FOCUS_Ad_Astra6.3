"""Stage 30 exact reuse, including collisions, source offsets and DST transitions."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from hashlib import sha256
from random import Random
from zoneinfo import ZoneInfo

import pytest

from focus import ids, timebase
from focus.codec import canonical_bytes
from focus.ids import JobKey, PersonKey, PhaseKey, PoolKey, digest_id
from focus.timebase import EPOCH, ceil_minute, from_minute, resolve_local, to_minute


def test_transport_ids_match_canonical_tuples_without_caching_arbitrary_payloads():
    rng = Random(2601027)
    ids._transport_id.cache_clear()
    run = digest_id("RUN", ("fixture",))
    for i in range(128):
        day = date(2026, 1, 1) + timedelta(days=rng.randrange(365))
        job = JobKey("DEMO", "787", i, "A|é ", rng.choice(("", None, "1", "01")), None, day, None)
        keys = (
            ("JOB", job),
            ("PHS", PhaseKey(job, "WORK", rng.randrange(5))),
            ("PER", PersonKey(f"{i:04d}", "fixture-demo")),
            ("POOL", PoolKey("DEMO", f"T{i}", day, rng.randrange(1, 4), run)),
        )
        for prefix, key in keys:
            expected = sha256(canonical_bytes(key.identity_tuple())).hexdigest()
            assert key.id == replace(key).transport_id == f"{prefix}-{expected}"
            assert digest_id("RUN", key) == f"RUN-{expected}"
    assert ids._transport_id.cache_info().hits == 512
    payload = (["a"],)
    original = digest_id("RUN", payload)
    payload[0].append("b")
    assert digest_id("RUN", payload) != original
    assert digest_id("RUN", (True,)) != digest_id("RUN", (1,))


def test_transport_cache_evicts_without_changing_ids():
    ids._transport_id.cache_clear()
    first = PersonKey("0", "fixture-demo")
    original = first.id
    limit = ids._transport_id.cache_info().maxsize
    assert 0 < limit <= 8192
    for i in range(1, limit + 1):
        _ = PersonKey(str(i), "fixture-demo").transport_id
    assert first.id == original
    info = ids._transport_id.cache_info()
    assert (info.currsize, info.hits) == (limit, 0)
    ids._transport_id.cache_clear()


def test_minutes_match_direct_utc_arithmetic_including_repeated_clocks():
    zone = ZoneInfo("America/New_York")
    fold = datetime(2026, 11, 1, 1, 1, 1, tzinfo=zone)
    samples = [fold, fold.replace(fold=1), EPOCH, EPOCH - timedelta.resolution]
    rng = Random(2601027)
    for _ in range(256):
        offset = timezone(timedelta(seconds=rng.randrange(-80000, 80000), microseconds=1234))
        samples.append(
            EPOCH.astimezone(offset) + timedelta(microseconds=rng.randrange(-(10**15), 10**15))
        )
    timebase._utc_minute.cache_clear()
    minute = timedelta(minutes=1)
    for instant in samples:
        normalized = instant.astimezone(UTC)
        floor, remainder = divmod(normalized - EPOCH, minute)
        assert to_minute(instant) == floor
        assert ceil_minute(instant) == floor + bool(remainder)
        assert to_minute(normalized) == floor
        assert from_minute(floor) == EPOCH + floor * minute
    assert timebase._utc_minute.cache_info().hits >= 2 * len(samples)


def test_date_cache_keeps_zone_rules_and_dst_manifest():
    zone = ZoneInfo("America/New_York")
    gap = datetime(2026, 3, 8, 2, 30)
    fold = datetime(2026, 11, 1, 1, 30)
    timebase._cached_local.cache_clear()
    for wall, rule in ((gap, "SHIFT_FORWARD"), (fold, "FIRST_OCCURRENCE")):
        expected = timebase._resolve_clock(wall, zone)
        assert expected[1] == rule
        assert resolve_local(wall, zone) == resolve_local(wall, zone.key) == expected
        assert resolve_local(wall, ZoneInfo.no_cache(zone.key)) == expected
        assert resolve_local(wall, "UTC") == (wall.replace(tzinfo=UTC), None)
    info = timebase._cached_local.cache_info()
    assert (info.hits, info.misses) == (2, 6)


def test_minute_type_checks_apply_before_cache_and_allow_unhashable_datetimes():
    class SourceTimestamp(datetime):
        __hash__ = None

    assert from_minute(1) == EPOCH + timedelta(minutes=1)
    for value in (True, 1.0):
        with pytest.raises(TypeError):
            from_minute(value)
    stamp = SourceTimestamp(1970, 1, 1, 0, 1, 1, tzinfo=UTC)
    assert to_minute(stamp) == 1
    assert ceil_minute(stamp) == 2
    wall = SourceTimestamp(1970, 1, 1, 0, 1, 1)
    assert resolve_local(wall, "UTC") == (stamp, None)
    for memo in (timebase._utc_minute, timebase._minute_start, timebase._cached_local):
        assert 0 < memo.cache_info().maxsize <= 8192
