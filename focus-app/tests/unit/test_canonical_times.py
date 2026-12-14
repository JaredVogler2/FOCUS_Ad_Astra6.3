"""Canonical UTC memoization must preserve every byte and the original rejection path."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from hashlib import sha256
from zoneinfo import ZoneInfo

import pytest

from focus import codec, plan_wire


@dataclass(slots=True)
class _Row:
    day: date
    start: datetime
    end: datetime


class _UnhashableClock(tzinfo):
    __hash__ = None

    def __init__(self):
        self.offset = timedelta(hours=-7)

    def utcoffset(self, dt):
        return self.offset


class _SpecialDate(date):
    __hash__ = None

    def isoformat(self):
        return f"custom({super().isoformat()})"


class _SpecialInstant(datetime):
    __hash__ = None

    def isoformat(self, *args, **kwargs):
        return f"custom({super().isoformat(*args, **kwargs)})"


START = datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
END = START + timedelta(hours=1)


def test_utc_minutes_and_dates_are_shared_per_stream_only(monkeypatch):
    calls = []
    row = _Row(START.date(), START, END)
    rows = (row, _Row(START.date(), START.replace(fold=1), END.replace())) * 8
    expected = codec.canonical_bytes(rows)
    normalize = codec._utc_text

    def observed(value):
        calls.append(value)
        return normalize(value)

    monkeypatch.setattr(codec, "_utc_text", observed)
    for i in (1, 2):
        assert b"".join(codec.canonical_chunks(rows, batch=2)) == expected
        assert calls == [START, END] * i


def test_capacity_is_bounded_and_clear_does_not_change_bytes(monkeypatch):
    calls = []
    values = (START, END, START, START.date(), START, END)
    normalize = codec._utc_text
    expected = codec.canonical_bytes(values)

    def observed(value):
        calls.append(value)
        return normalize(value)

    monkeypatch.setattr(codec, "_TIME_LIMIT", 2)
    monkeypatch.setattr(codec, "_utc_text", observed)
    assert b"".join(codec.canonical_chunks(values, batch=1)) == expected
    assert calls == [START, END, START, END]


@pytest.mark.parametrize("batch", (1, 2, 256))
def test_zone_folds_subclasses_microseconds_and_dense_plan_frames(batch, monkeypatch):
    eastern = ZoneInfo("America/New_York")
    early, late = START.astimezone(eastern), END.astimezone(eastern)
    assert early == late and early.fold == 0 and late.fold == 1
    stamps = (
        early,
        late,
        START,
        END,
        START.replace(microsecond=1),
        START.replace(microsecond=1000),
        _SpecialInstant(2026, 11, 1, 5, 30, tzinfo=UTC),
        START.date(),
        _SpecialDate(2026, 11, 1),
        END.astimezone(timezone(timedelta(hours=5, minutes=30))),
        datetime.min.replace(tzinfo=UTC),
        datetime.max.replace(tzinfo=UTC),
    )
    payload = {"receipt": {"candidate_encoding": plan_wire.CANDIDATE}, "rows": stamps * 7}
    raw = codec.canonical_bytes(payload)
    assert b"".join(codec.canonical_chunks(payload, batch)) == raw
    monkeypatch.setattr(plan_wire, "_FRAME_BYTES", 128)
    control = b"".join(plan_wire.unsigned_chunks(payload["receipt"], [raw]))
    assert b"".join(plan_wire.candidate_chunks(payload)) == control
    assert plan_wire.payload_hash(payload) == sha256(control).hexdigest()


def test_caller_clock_is_rechecked_each_time():
    clock = _UnhashableClock()
    stamp = START.replace(tzinfo=clock)

    def changes():
        yield stamp
        clock.offset = timedelta(hours=-8)
        yield stamp

    expected = codec.canonical_bytes((START + timedelta(hours=7), START + timedelta(hours=8)))
    assert b"".join(codec.canonical_chunks(codec._Rows(changes()), batch=1)) == expected


def test_warm_stream_cannot_hide_a_late_naive_time():
    values = (START, END, START, START.replace(tzinfo=None))
    with pytest.raises(codec.NaiveDatetimeError):
        b"".join(codec.canonical_chunks(values, batch=2))
