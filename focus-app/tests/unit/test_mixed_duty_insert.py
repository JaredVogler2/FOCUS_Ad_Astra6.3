"""Compare mixed shift insertions with complete replay, including rejected probes."""

from dataclasses import replace
from random import Random
from unittest.mock import patch

import pytest

from focus.engine.duty_types import PersonWindow
from focus.engine.ledger import DutyLedger
from tests.unit.test_exact_duty_insert import _invoke, _Replay
from tests.unit.test_ledger_properties import TRAVEL, _state


def ledger(cls, *, walk=0, unknown=15):
    windows = {
        ("A", "main"): PersonWindow("A", "main", "P", ((0, 140), (160, 410)), ((410, 450),), 352, 35),
        ("A", "other"): PersonWindow("A", "other", "Q", ((0, 460),), (), 460, 0),
    }
    travel = replace(TRAVEL, same_aircraft_minutes=walk, unknown_origin_minutes=unknown)
    return cls(windows, travel, {"P": 1, "Q": 1}, ("WORK", "TRAVEL", "WAIT"))


def work(name, line, start, end):
    return name, ("A",), line, "main", "P", ((start, end, start >= 410),)


def seeded(cls=DutyLedger, **kwargs):
    book = ledger(cls, **kwargs)
    for i, (a, b) in enumerate(((25, 45), (105, 125), (198, 220), (285, 310), (358, 380))):
        book.book(*work(f"job-{i}", i % 2 + 1, a, b))
    return book


@pytest.mark.parametrize("walk", [0, 4])
@pytest.mark.parametrize("unknown", [None, 15])
def test_every_minute_with_gaps_breaks_locks_and_other_shifts(walk, unknown):
    fast, slow = (seeded(c, walk=walk, unknown=unknown) for c in (DutyLedger, _Replay))
    for book in (fast, slow):
        book.book("other", ("A",), 7, "other", "Q", ((240, 253, False),))
        book.add_locked("carry", "A", 331, 336, "OTHER", 2, "main", "P")
        book.book(*work("tail", 2, 401, 407))
    for t in range(450):
        for line in (1, 2, 3, None):
            args = work("trial", line, t, t + 8) + (("TOOL" if line is None else "WORK"),)
            assert _invoke(fast, "plan", args) == _invoke(slow, "plan", args)
    assert _state(fast) == _state(slow)


def test_transfer_in_progress_may_move_and_split_work_may_surround_a_duty():
    fast, slow = seeded(), seeded(_Replay)
    assert any(row.kind == "TRAVEL" and row.start == 45 for row in fast.all_items())
    moved = fast.plan(*work("moved", 1, 50, 60))
    assert moved == slow.plan(*work("moved", 1, 50, 60))
    assert any(row.kind == "TRAVEL" and row.start == 60 for row in moved.new_shift_items["A"])
    one_gap = ("break", ("A",), 2, "main", "P", ((126, 139, False), (160, 170, False)))
    assert fast.plan(*one_gap) == slow.plan(*one_gap)
    straddle = ("split", ("A",), 2, "main", "P", ((72, 80, False), (126, 139, False)))
    assert fast.plan(*straddle) == slow.plan(*straddle)


@pytest.mark.parametrize("variant", ["window", "travel", "rollback", "remove", "locked", "overlap"])
def test_invalidation_and_rechecking_all_unchanged_minutes(variant):
    fast, slow = seeded(), seeded(_Replay)
    for book in (fast, slow):
        if variant == "window":
            key = ("A", "main")
            book.windows = {**book.windows, key: replace(book.windows[key], regular_cap=152)}
        elif variant == "travel":
            book.travel = replace(book.travel, changed_aircraft_minutes=25)
        elif variant == "rollback":
            with pytest.raises(RuntimeError), book.transaction():
                book.book(*work("revoked", 2, 65, 78))
                raise RuntimeError
        elif variant == "remove":
            book.remove("job-3")
        elif variant == "locked":
            book.add_locked("locked", "A", 332, 342, "OTHER", 2, "main", "P")
        else:
            # Historical facts cannot be moved. This one hits previously derived travel.
            book.add_locked("bad", "A", 225, 231, "OTHER", 2, "other", "Q")
    with patch.object(fast, "_derive", wraps=fast._derive) as full:
        args = work("probe", 2, 64, 77)
        assert _invoke(fast, "plan", args) == _invoke(slow, "plan", args)
        assert full.call_count == 1
    assert _state(fast) == _state(slow)


@pytest.mark.parametrize("seed", [30, 146, 450])
def test_interleaved_multi_line_replanning(seed):
    rng = Random(seed)
    fast, slow = seeded(), seeded(_Replay)
    for i in range(550):
        booked = sorted(fast.bookings())
        if len(booked) > 5 and rng.randrange(6) == 0:
            op = "remove", (rng.choice(booked),)
        else:
            start = rng.randrange(449)
            op = (
                rng.choice(("plan", "book", "book")),
                work(str(i), rng.randint(1, 3), start, start + rng.randint(1, 14)),
            )
        assert _invoke(fast, *op) == _invoke(slow, *op)
        assert _state(fast) == _state(slow)
