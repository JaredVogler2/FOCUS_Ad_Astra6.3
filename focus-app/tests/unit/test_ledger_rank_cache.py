"""Ranking totals may be reused only for unchanged, committed person-shifts."""

from dataclasses import replace
from unittest.mock import patch

import pytest

from focus.config import load_settings
from focus.engine import ledger
from focus.engine.duty_types import LedgerError, PersonWindow
from focus.engine.ledger import DutyLedger
from focus.policy import load_policy_set
from tests.unit.test_crew_selection import _choose, _cut
from tests.unit.test_ledger_properties import TRAVEL
from tests.unit.test_mixed_duty_insert import seeded, work


def _check(book, person="A", shift="main"):
    window = book.windows[person, shift]
    rows = book.shift_items(person, shift)
    expected = ledger._budget(window, rows, check=False)
    assert book.duty_minutes(person, shift) == expected
    assert book.duty_minutes(person, shift) == expected
    return expected


def test_repeated_mixed_shift_queries_reuse_only_unchanged_rows():
    book = seeded()
    assert not book._rank_minutes
    with patch.object(ledger, "_budget", wraps=ledger._budget) as budget:
        regular = book.duty_minutes("A", "main")
        assert regular == (169, 0)  # 109 work minutes plus four 15-minute transfers.
        assert book.duty_minutes("A", "main") == regular
        assert book.duty_minutes("A", "other") == (0, 0)
        assert book.duty_minutes("missing", "main") == (0, 0)
        assert budget.call_count == 1
    spare = book.plan(*work("maybe", 1, 53, 63))
    with patch.object(ledger, "_budget", wraps=ledger._budget) as budget:
        assert book.duty_minutes("A", "main") == regular
        budget.assert_not_called()
        book.commit(spare)
        assert any(c.kwargs["check"] for c in budget.call_args_list)
    assert _check(book) == (179, 0)
    book.remove("maybe")
    assert _check(book) == regular


def test_nested_rollback_invalidates_both_committed_and_temporary_totals():
    book = seeded()
    initial = _check(book)
    with pytest.raises(RuntimeError, match="outer"), book.transaction():
        book.book(*work("extra", 1, 60, 70))
        added = _check(book)
        assert initial != added
        with pytest.raises(RuntimeError, match="inner"), book.transaction():
            book.remove("job-1")
            assert _check(book) != added
            raise RuntimeError("inner")
        assert _check(book) == added
        raise RuntimeError("outer")
    assert _check(book) == initial


def test_replacing_window_changes_charged_time_and_never_relaxes_booking_checks():
    book = seeded()
    key = "A", "main"
    original = book.windows[key]
    before = _check(book)
    book.windows = {**book.windows, key: replace(original, regular=((30, 140), (160, 410)))}
    assert _check(book) == (before[0] - 5, 0)
    with pytest.raises(LedgerError, match="OUTSIDE_ADMITTED_WINDOW"):
        book.book(*work("later", 1, 390, 400))
    book.windows = {**book.windows, key: replace(original, regular_cap=before[0])}
    assert _check(book) == before
    with pytest.raises(LedgerError, match="REGULAR_CAP"):
        book.book(*work("later", 1, 390, 400))


def test_split_transfer_ot_and_locked_overrun_are_counted_without_proving_feasibility():
    win = PersonWindow("A", "main", "P", ((0, 60),), ((60, 85),), 60, 20)
    book = DutyLedger({("A", "main"): win}, TRAVEL, {"P": 1}, ("WORK", "TRAVEL"))
    book.book("first", ("A",), 1, "main", "P", ((0, 50, False),))
    assert _check(book) == (50, 0)
    book.book("other", ("A",), 2, "main", "P", ((65, 75, True),))
    assert _check(book) == (60, 15)
    book.add_locked("actual", "A", 75, 82, "OTHER", 2, "main", "P")
    assert _check(book) == (60, 22)
    assert any(p.startswith("OT_CAP") for p in book.problems)
    with pytest.raises(LedgerError, match="OT_CAP"):
        book.plan("remaining", ("A",), 2, "main", "P", ((82, 83, True),))
    assert _check(book) == (60, 22)


def test_cache_eviction_and_mutation_do_not_leak_across_shifts(monkeypatch):
    monkeypatch.setattr(ledger, "_RANK_CACHE_LIMIT", 2)
    book = seeded()
    book.book("second", ("A",), 2, "other", "Q", ((0, 5, False),))
    first = _check(book)
    assert _check(book, shift="other") == (5, 0)
    book.remove("second")
    assert set(book._rank_minutes) == {("A", "main")}
    assert _check(book, shift="other") == (0, 0)
    win = PersonWindow("A", "main", "P", ((0, 60),), (), 60, 0)
    people = ("A", "B", "C")
    windows = {(p, "main"): replace(win, person=p) for p in people}
    other = DutyLedger(windows, TRAVEL, {"P": 3}, ("WORK",))
    for i, person in enumerate(people):
        other.book(person, (person,), 1, "main", "P", ((0, 10 + i, False),))
        assert _check(other, person) == (10 + i, 0)
        assert len(other._rank_minutes) <= 2
    assert _check(other) == (10, 0)
    assert _check(book) == first


def test_after_reassignment_crew_preference_tracks_the_new_mixed_shift():
    cut = _cut(load_policy_set(load_settings({})).planning, "ab", cap=2)
    _, book = cut
    for person in "ab":
        book.book(person, (person,), 3, "S1", "T1-S1", ((0, 10, False),))
        book.book(f"move-{person}", (person,), 1, "S1", "T1-S1", ((40, 50, False),))
    request = {"segments": ((120, 130, False),)}
    assert _choose(cut, **request)[0].crew == ("a",)
    book.book("extra", ("a",), 1, "S1", "T1-S1", ((70, 85, False),))
    assert _choose(cut, **request)[0].crew == ("b",)
    book.remove("extra")
    assert _choose(cut, **request)[0].crew == ("a",)
