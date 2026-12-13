"""D-20. Exact single-aircraft insertion versus a fresh walk and budget replay."""

from dataclasses import replace
from random import Random
from unittest.mock import patch

import pytest

from focus.engine.duty_types import LedgerError, PersonWindow
from focus.engine.ledger import DutyLedger, _fixed
from focus.engine.tools import ToolCalendar
from tests.unit.test_ledger_properties import TRAVEL, _state


class _Replay(DutyLedger):
    def _insert(self, key, additions):
        fixed = [i for i in self.shift_items(*key) if _fixed(i)]
        return self._derive(self.windows[key], fixed + list(additions))


def _setup(ledger_class, same_line_minutes=0):
    windows = {}
    for person in ("a", "b", "c"):
        windows[person, "primary"] = PersonWindow(
            person, "primary", "team", ((0, 80), (100, 235)), ((240, 275),), 170, 22
        )
        windows[person, "next"] = PersonWindow(person, "next", "team2", ((250, 360),), (), 110, 0)
    return ledger_class(
        windows,
        replace(TRAVEL, same_aircraft_minutes=same_line_minutes),
        {"team": 2, "team2": 2},
        ("WORK", "TRAVEL", "WAIT"),
        ToolCalendar({"cart": 1}),
    )


def _invoke(ledger, op, args):
    try:
        return getattr(ledger, op)(*args)
    except LedgerError as failure:
        return "rejected", failure.code, failure.detail


def _check_index(ledger):
    # Reconstruct the complete physical index independently after every change.
    for who in ("a", "b", "c"):
        expected = sorted(
            (r for label in ("primary", "next") for r in ledger.shift_items(who, label)),
            key=lambda r: (r.start, r.end, r.id),
        )
        assert ledger.items(who) == expected
        assert [r.end for r in ledger._timeline.get(who, ())] == sorted(r.end for r in expected)


@pytest.mark.parametrize("same_line_minutes", [0, 5])
def test_random_live_booking_and_removals_match_full_replay(same_line_minutes):
    rng = Random(3033)
    fast, replay = (_setup(cls, same_line_minutes) for cls in (DutyLedger, _Replay))
    outcomes = set()
    for seq in range(500):
        reserved = sorted(fast.bookings())
        if reserved and rng.randrange(5) == 0:
            operation = "remove", (rng.choice(reserved),)
        else:
            shift, pool = rng.choice([("primary", "team")] * 4 + [("next", "team2")])
            line = rng.choice([1] * 8 + [2])
            who = tuple(rng.sample("abc", rng.choice((1, 1, 2))))
            if shift == "primary":
                start = rng.randrange(235)
                minutes = rng.randrange(1, 24)
                spans = ((start, start + minutes, False),)
                if rng.randrange(7) == 0:
                    spans = ((60, 80, False), (100, 110, False))
                elif rng.randrange(8) == 0:
                    spans = ((245, 260, True),)
            else:
                start = rng.randrange(250, 351)
                spans = ((start, start + 10, False),)
            args = (
                f"{seq:04d}",
                who,
                line,
                shift,
                pool,
                spans,
                rng.choice(("WORK", "TOOL", "WAIT")),
                ("cart",) if rng.randrange(3) == 0 else (),
            )
            operation = rng.choice(("book", "book", "plan")), args
        observed = _invoke(fast, *operation)
        assert observed == _invoke(replay, *operation)
        outcomes.add(observed[1] if isinstance(observed, tuple) else operation[0])
        assert _state(fast) == _state(replay)
        _check_index(fast)
    assert {"PERSON_OVERLAP", "ACTIVATION_CAP", "TOOL_UNAVAILABLE", "book", "remove"} <= outcomes


def _task(name, a, b, *, line=1, person="a"):
    return name, (person,), line, "primary", "team", ((a, b, a >= 240),)


def test_prefix_cache_invalidates_on_rollback_remove_and_window_replacement():
    ledgers = [_setup(cls) for cls in (DutyLedger, _Replay)]
    results = []
    for ledger in ledgers:
        ledger.book(*_task("middle", 110, 190))
        ledger.book(*_task("first", 10, 70))
        stale = ledger.plan(*_task("gap", 100, 110))
        before = _state(ledger)
        outcomes = []
        with pytest.raises(RuntimeError), ledger.transaction():
            ledger.book(*_task("later", 190, 220))
            outcomes.append(_invoke(ledger, "commit", (stale,)))
            with pytest.raises(RuntimeError), ledger.transaction():
                ledger.remove("middle")
                ledger.commit(stale)
                ledger.plan(*_task("probe", 110, 150))
                _check_index(ledger)
                raise RuntimeError
            outcomes.append(_invoke(ledger, "commit", (stale,)))
            raise RuntimeError
        assert _state(ledger) == before
        ledger.commit(stale)
        ledger.book(*_task("ot", 240, 260))
        outcomes.append(_invoke(ledger, "plan", _task("over", 260, 269)))
        key = "a", "primary"
        ledger.windows = {
            **ledger.windows,
            key: replace(ledger.windows[key], regular=((0, 60), (100, 235))),
        }
        outcomes.append(_invoke(ledger, "plan", _task("outside", 210, 220)))
        results.append((outcomes, _state(ledger)))
        _check_index(ledger)
    assert results[0] == results[1]
    assert [r[1] for r in results[0][0]] == [
        "REGULAR_CAP",
        "REGULAR_CAP",
        "OT_CAP",
        "OUTSIDE_ADMITTED_WINDOW",
    ]


def test_locks_changed_aircraft_and_nonzero_travel_always_replay():
    for case in ("lock", "nonzero", "changed", "missing", "eligible"):
        ledger = _setup(DutyLedger, int(case == "nonzero"))
        if case == "lock":
            ledger.add_locked("carry", "a", 0, 15, "WORK", 1, "primary", "team")
        elif case == "missing":
            ledger.book("old", ("a",), None, "primary", "team", ((0, 15, False),), "TOOL")
        else:
            ledger.book(*_task("old", 0, 15))
        with patch.object(ledger, "_derive", wraps=ledger._derive) as full:
            for _ in range(4):
                ledger.plan(*_task("next", 43, 65, line=2 if case == "changed" else 1))
        assert full.call_count == (0 if case == "eligible" else 4)
