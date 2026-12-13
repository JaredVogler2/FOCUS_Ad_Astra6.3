"""A13, A64, A243, A248. Evidence, site dates and revocations for individual holdings."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, decode_canonical
from focus.data.datasets import CaptureResult
from focus.data.holdings import (
    DateParse,
    Holding,
    RevocationWindow,
    build_holdings,
    build_revocations,
    is_holdable,
    map_status,
    parse_cert_date,
    synthetic_holdings,
)
from focus.data.sourcetime import TimezonePolicy
from focus.eligibility import HoldingIndex, Reason
from focus.ids import digest_id
from focus.policy import load_policy
from focus.simulation.pools import build_virtual_support
from focus.timebase import to_minute

FORMS = ("YYYY/MM/DD", "YYYY-MM-DD", "YYYYMMDD")
SITE = "America/New_York"
CUT = datetime(2026, 10, 26, 10, tzinfo=UTC)
RUN = digest_id("RUN", "test-holdings")
PERSON = digest_id("PER", ("BEMS", "001"))
BY_NATIVE = {("BEMS", "001"): PERSON}


@pytest.fixture(scope="module")
def policy():
    return load_policy(Path(__file__).resolve().parents[2], "rebuild-v1")


def cert(start="2026/01/01", expiry="2026/10/27", **fields):
    return {
        "BEMS_ID": "001",
        "CERT_CODE": "A",
        "LAST_CERT_DATE": start,
        "CERT_EXP_DATE": expiry,
        "STATUS": "ACTIVE",
        "SNAPSHOT_TS": "2026-10-26T06:00:00",
        **fields,
    }


@pytest.mark.parametrize(
    "raw, form, problem",
    [
        (None, None, "BLANK"),
        ("", None, "BLANK"),
        (" \t", None, "BLANK"),
        (" 2027/12/31", None, "MALFORMED"),
        ("20270101\n", None, "MALFORMED"),
        ("27/12/2027", None, "MALFORMED"),
        ("２０２７/01/01", None, "MALFORMED"),
        ("2027-1-01", None, "MALFORMED"),
        ("2027/13/45", "SLASH", "OUT_OF_RANGE"),
        ("2026-02-29", "ISO", "OUT_OF_RANGE"),
        ("00001231", "COMPACT", "OUT_OF_RANGE"),
    ],
)
def test_strict_date_problems_preserve_matched_form(raw, form, problem):
    assert parse_cert_date(raw, FORMS, "9999/12/31") == DateParse(None, form, problem, False)
    assert parse_cert_date("20260101", FORMS[:1], None).problem == "MALFORMED"


def test_a13_encodings_agree_and_expiry_inclusive(policy):
    rows = [cert(), cert("2026-01-01", "2026-10-27"), cert("20260101", "20261027")]
    holdings, notes = build_holdings(rows, BY_NATIVE, {}, policy, RUN)
    assert not notes
    assert [h.expiry_form for h in holdings] == ["SLASH", "ISO", "COMPACT"]
    assert [h.id for h in holdings] == [digest_id("HLD", (RUN, i)) for i in range(3)]
    for h in holdings:
        assert h.validity == "BOUNDED" and h.date_timezone == SITE
        assert h.valid_from == datetime(2026, 1, 1, 5, tzinfo=UTC)
        assert h.valid_to == datetime(2026, 10, 28, 4, tzinfo=UTC)
        assert h.raw_start == rows[h.source_ordinal]["LAST_CERT_DATE"]
        assert h.raw_expiry == rows[h.source_ordinal]["CERT_EXP_DATE"]


def test_a243_cert_dates_site_local_under_utc_map(policy):
    capture = CaptureResult("mechanic_certs", "ROWS", (cert(),), receipt={"source_timezone": SITE})
    tz = TimezonePolicy.from_settings({"*": "UTC"}, SITE)
    (h,), notes = build_holdings(capture, BY_NATIVE, {}, policy, RUN, tz=tz)
    assert not notes
    assert h.valid_to == datetime(2026, 10, 28, 4, tzinfo=UTC)
    assert h.evidence.source_clock == datetime(2026, 10, 26, 6, tzinfo=UTC)
    assert h.evidence.source_timezone == "UTC"
    assert h.evidence.source_run_id == RUN and h.evidence.dataset_id == digest_id(
        "DS", (RUN, capture.dataset)
    )
    assert h.evidence.content_sha == capture.content_sha
    assert decode_canonical(canonical_bytes(h), Holding) == h
    index = HoldingIndex((h,))
    s2 = to_minute(datetime(2026, 10, 27, 18, 30, tzinfo=UTC))
    midnight = to_minute(h.valid_to)
    assert index.holds(PERSON, "A", s2, midnight - 60) == (True, Reason.VALID, h.id)
    assert index.holds(PERSON, "A", s2, midnight) == (True, Reason.VALID, h.id)
    assert index.holds(PERSON, "A", s2, midnight + 1)[1] == Reason.EXPIRES_DURING_INTERVAL
    assert index.holds(PERSON, "A", midnight, midnight + 1)[1] == Reason.EXPIRED


def test_a13_unknown_dates_never_unlimited(policy):
    rows = [
        cert(expiry=""),
        cert(expiry="27/12/2027"),
        cert(expiry=" 2027/12/31"),
        cert(expiry="2027/13/45"),
        cert(start=None),
        cert("2026-11-02", "2026-11-01", STATUS="SUSPENDED"),
        cert("", "99991231"),
    ]
    holdings, notes = build_holdings(rows, BY_NATIVE, {}, policy, RUN)
    assert len(holdings) == len(rows) == len(notes)
    assert all(h.validity == "UNKNOWN" and h.valid_from is h.valid_to is None for h in holdings)
    assert [n.code for n in notes] == [
        "HOLDING_EXPIRY_BLANK",
        "HOLDING_EXPIRY_MALFORMED",
        "HOLDING_EXPIRY_MALFORMED",
        "HOLDING_EXPIRY_OUT_OF_RANGE",
        "HOLDING_START_BLANK",
        "HOLDING_RANGE_INVALID",
        "HOLDING_START_BLANK",
    ]
    assert [n.entity_key for n in notes] == [h.id for h in holdings]
    assert holdings[5].start_date == date(2026, 11, 2) and holdings[5].status == "SUSPENDED"
    assert holdings[6].expiry_form == "SENTINEL"


@pytest.mark.parametrize("raw", ["9999/12/31", "9999-12-31", "99991231"])
def test_sentinel_by_value_only_for_expiry(policy, raw):
    assert parse_cert_date(raw, FORMS, None).value == date.max
    (h,), notes = build_holdings([cert(start=raw, expiry=raw)], BY_NATIVE, {}, policy, RUN)
    assert not notes
    assert h.validity == "PERPETUAL" and h.valid_to is None and h.expiry_form == "SENTINEL"
    assert h.valid_from == datetime(9999, 12, 31, 5, tzinfo=UTC)
    assert h.start_form != "SENTINEL"


def test_no_sentinel_cannot_roll_into_year_10000(policy, monkeypatch):
    from focus.data import qualifications

    forms, _, active, inactive = qualifications.holding_policy(policy)
    monkeypatch.setattr(qualifications, "holding_policy", lambda _: (forms, None, active, inactive))
    (h,), (note,) = build_holdings([cert(expiry="9999/12/31")], BY_NATIVE, {}, policy, RUN)
    assert h.validity == "UNKNOWN" and h.valid_from is h.valid_to is None
    assert h.expiry_problem == "UNREPRESENTABLE" and note.code == "HOLDING_EXPIRY_UNREPRESENTABLE"


def test_local_calendar_day_length_and_exact_status(policy):
    rows = [cert(d, d) for d in ("2026/03/08", "2026/11/01", "2026/11/02")]
    holdings, notes = build_holdings(rows, BY_NATIVE, {}, policy, RUN)
    assert not notes
    assert [h.valid_to - h.valid_from for h in holdings] == [timedelta(hours=n) for n in (23, 25, 24)]
    active = ("ACTIVE", "CURRENT", "VALID")
    inactive = ("EXPIRED", "REVOKED", "SUSPENDED", "INACTIVE")
    for raw in (*active, *inactive, None, "active", "ACTIVE ", "", "PENDING"):
        expected = "ACTIVE" if raw in active else raw if raw in inactive else "UNKNOWN"
        assert map_status(raw, active, inactive) == expected
        (h,), _ = build_holdings([cert(STATUS=raw)], BY_NATIVE, {}, policy, RUN)
        assert h.status == expected and h.raw_status == raw


def test_unknown_people_and_blank_codes_do_not_renumber_source_evidence(policy):
    rows = (
        cert(BEMS_ID="1"),
        cert(CERT_CODE=" "),
        cert(),
        cert(CERT_CODE=None),
        cert(CERT_CODE="A "),
        cert(CERT_CODE="A "),
    )
    capture = CaptureResult("mechanic_certs", "ROWS", rows, errors=({"ordinal": 2},))
    holdings, notes = build_holdings(capture, BY_NATIVE, {}, policy, RUN)
    assert [n.code for n in notes] == [
        "HOLDING_PERSON_UNKNOWN",
        "HOLDING_CERT_BLANK",
        "HOLDING_CERT_BLANK",
    ]
    assert [h.cert for h in holdings] == ["A ", "A "]
    assert [h.source_ordinal for h in holdings] == [4, 5]
    assert [h.evidence.ordinal for h in holdings] == [4, 5]
    assert len({h.id for h in holdings}) == 2


def event(key, at, kind="REVOKED", **kw):
    return {
        "BEMS_ID": "001",
        "CERT_CODE": "A",
        "EVENT": kind,
        "OBSERVED_AT_UTC": CUT,
        "EFFECTIVE_AT_UTC": at,
        "EVIDENCE_REF": key,
        "HOLDING_EVENT_KEY": key,
        "SOURCE_REVISION": "1",
        "IS_VOIDED": False,
        **kw,
    }


def test_a13_future_revoked_and_status(policy):
    future = CUT + timedelta(days=3, hours=2, microseconds=1)
    restored = future + timedelta(hours=2)
    later = restored + timedelta(days=1)
    rows = [
        event("old", CUT, "REINSTATED"),
        event("one", future),
        event("repeat", future + timedelta(seconds=1)),
        event("two", restored, "REINSTATED"),
        event("three", later),
        event("unrelated", CUT, CERT_CODE="B"),
    ]
    windows = build_revocations(rows[::-1], BY_NATIVE, cutoff=CUT)
    assert windows[PERSON, "A"] == (
        RevocationWindow(future, restored, "one", "two"),
        RevocationWindow(later, None, "three", None),
    )
    assert windows[PERSON, "B"] == (RevocationWindow(CUT, None, "unrelated", None),)
    holdings, notes = build_holdings(
        [cert(), cert(STATUS="CURRENT"), cert(CERT_CODE="A ")], BY_NATIVE, windows, policy, RUN
    )
    assert not notes and len(holdings) == 3
    for h in holdings[:2]:
        assert h.revoked_at == later
        assert h.revoked_windows == ((future, restored),)
    assert not holdings[2].revoked_windows and holdings[2].revoked_at is None


def test_latest_visible_revision_then_void_and_evidence_order():
    rows = [
        event("v", CUT, SOURCE_REVISION="9"),
        event("v", CUT, SOURCE_REVISION="10", IS_VOIDED=True),
        event("v", CUT, SOURCE_REVISION="11", OBSERVED_AT_UTC=CUT + timedelta(microseconds=1)),
        event("first", CUT, "REINSTATED", EVIDENCE_REF="b"),
        event("last", CUT, EVIDENCE_REF="a"),
        event("ignored", CUT, "unexpected"),
        event("unmatched", CUT, BEMS_ID="1"),
    ]
    notes = []
    assert not build_revocations(rows, BY_NATIVE, cutoff=CUT, notes=notes)
    assert [n.code for n in notes] == ["HOLDING_EVENT_UNKNOWN", "HOLDING_PERSON_UNKNOWN"]
    assert not build_revocations(rows[:3], BY_NATIVE, cutoff=CUT)
    assert build_revocations(rows[:3], BY_NATIVE, cutoff=CUT + timedelta(seconds=1))[PERSON, "A"] == (
        RevocationWindow(CUT, None, "v", None),
    )


def test_latest_suspended_status_blocks_an_older_covering_row_even_with_bad_expiry(policy):
    rows = [cert("2026-03-02", "", STATUS="SUSPENDED"), cert()]
    holdings, _ = build_holdings(rows, BY_NATIVE, {}, policy, RUN)
    assert holdings[0].valid_from is None and holdings[0].start_date == date(2026, 3, 2)
    assert holdings[1].validity == "BOUNDED"
    window = (to_minute(CUT), to_minute(CUT) + 60)
    index = HoldingIndex(holdings)
    assert index.holds(PERSON, "A", *window) == (False, Reason.STATUS_SUSPENDED, None)
    assert index.held_intervals(PERSON, "A", window) == ()


def test_closed_and_open_revocation_boundaries_are_exclusive_and_minute_safe(policy):
    restored = CUT + timedelta(minutes=2, microseconds=1)
    later = CUT + timedelta(minutes=5, microseconds=59)
    windows = build_revocations(
        [event("off", CUT), event("on", restored, "REINSTATED"), event("off2", later)], BY_NATIVE
    )
    holdings, _ = build_holdings([cert()], BY_NATIVE, windows, policy, RUN)
    index = HoldingIndex(holdings)
    cut = to_minute(CUT)
    assert index.held_intervals(PERSON, "A", (cut - 1, cut + 6)) == ((cut - 1, cut), (cut + 3, cut + 5))
    for offset in range(-1, 6):
        allowed = offset in (-1, 3, 4)
        ok, reason, ident = index.holds(PERSON, "A", cut + offset, cut + offset + 1)
        assert ok == allowed
        assert reason == (Reason.VALID if allowed else Reason.REVOKED)
        assert ident == (holdings[0].id if allowed else None)


def test_a64_virtual_holdings_union_forecast_only(policy):
    long_code = "x" * 21
    assert not is_holdable(long_code) and is_holdable("x" * 20)
    support = build_virtual_support(
        {"job": "MHE", "inspect": "TST"},
        {"job": frozenset({"MHE-OP", long_code}), "inspect": frozenset({"TST-1"})},
        CUT.date(),
        date(2026, 11, 1),
        policy,
    )
    holdings = synthetic_holdings(support, RUN, SITE)
    assert len(holdings) == len({h.id for h in holdings}) == 60
    people = {person.id: person for person in support.people}
    for h in holdings:
        person = people[h.person]
        assert person.purpose_scope == "FORECAST_ONLY"
        assert h.cert == {"virtual:MHE": "MHE-OP", "virtual:TST": "TST-1"}[person.namespace]
        assert h.id == digest_id("HLD", (RUN, person.id, h.cert))
        assert h.validity == "BOUNDED" and (h.valid_from, h.valid_to) == support.validity
        assert h.source_ordinal is h.evidence is None
        assert h.applicability == "SYNTHETIC_TEAM_UNION"
        assert h.status == "ACTIVE" and h.raw_status == "SYNTHETIC"
    spoof = replace(support.people[0], synthetic=False, purpose_scope="ANY")
    with pytest.raises(ValueError, match="INVALID_VIRTUAL_SUPPORT"):
        synthetic_holdings(replace(support, people=(spoof,)), RUN, SITE)
