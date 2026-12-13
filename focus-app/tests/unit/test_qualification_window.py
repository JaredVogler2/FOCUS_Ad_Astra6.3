"""Differential qualification checks against exact unfiltered decisions."""

from dataclasses import replace
from datetime import timedelta
from itertools import combinations_with_replacement
from random import Random

import pytest

from focus.config import load_settings
from focus.contracts.runs import EvidenceRef, RequirementBundle
from focus.policy import load_policy_set
from tests.unit.test_crew_selection import _choose, _cut
from tests.unit.test_eligibility import bundle, holding


def _context(rows, members="abcd"):
    policy = load_policy_set(load_settings({})).planning
    return _cut(policy, members=members, holdings=rows)


def _requests():
    a = holding("a", "A", end=120)
    second = timedelta(seconds=1)
    rows = (
        a,
        holding("a", "B", end=70, windows=((21, 35), (50, 60))),
        holding("a", "C", start=21, end=50, revoked=37),
        holding("b", "A", start=10, end=20, ident="left"),
        holding("b", "A", start=20, end=50, ident="right"),
        holding("b", "B", start=0, end=100, revoked=55),
        holding("c", "C", end=None),
        holding("c", "A", end=None),
        holding("c", "B", status="SUSPENDED"),
        replace(
            holding("d", "A", end=120), valid_from=a.valid_from + second, valid_to=a.valid_to + second
        ),
        holding("d", "C", status="UNKNOWN"),
    )
    bundles = (
        bundle(),
        bundle("A"),
        bundle("B"),
        bundle("AB", "C"),
        bundle("A", "BC"),
        bundle("B", "A"),
        bundle("AC", "AB", "BC"),
        bundle("AB", "C", "D"),
        RequirementBundle((), "MECHANIC", 1, "unknown", ()),
        None,
    )
    return rows, bundles


def test_validity_restrictions_never_skip_a_shorter_booking():
    rows, bundles = _requests()
    ctx, _ = _context(rows)
    yes = no = 0
    for request in bundles:
        for person in "abcde":
            for start, end in combinations_with_replacement(
                (0, 1, 10, 19, 20, 21, 35, 37, 50, 55, 60, 70, 120, 121), 2
            ):
                if start == end:
                    continue
                direct = ctx.eligibility.check_bundle(person, request, start, end).status == "allowed"
                yes += direct
                no += not direct
                for window in ((0, 120), (10, 60), (20, 121), (21, 35)):
                    assert ctx.qualifies_within(person, request, window, start, end) == direct
    assert yes and no
    # Two touching A holdings never cover the gap as a single valid credential.
    assert not ctx.qualifies_within("b", bundle("A"), (0, 120), 19, 21)
    assert ctx.qualifies_within("b", bundle("A"), (0, 120), 20, 21)
    with pytest.raises(ValueError, match="INTERVAL_EMPTY_OR_REVERSED"):
        ctx.qualifies_within("a", bundle("A"), (0, 120), 0, 0)


def test_evidence_is_per_job_not_reused_across_proofs():
    ctx, _ = _context((holding("a", "A"),))
    row = EvidenceRef(
        "DS-" + "1" * 64, 1, None, "2" * 64, "3" * 64, "4" * 64, None, "UTC", "RUN-" + "5" * 64
    )
    for person, expected in (("a", True), ("b", False)):
        for ordinal in range(1, 5):
            req = replace(bundle("A"), evidence=(replace(row, ordinal=ordinal),))
            assert ctx.qualifies_within(person, req, (0, 100), 5, 15) == expected
            assert ctx.eligibility.check_bundle(person, req, 5, 15).evidence == req.evidence
    assert len(ctx._qualified) == 2
    # The same role and census with a different alternative must miss the memo.
    assert ctx.qualifies_within("a", bundle("AB"), (0, 100), 5, 15)
    assert not ctx.qualifies_within("a", bundle("B"), (0, 100), 5, 15)
    assert not ctx.qualifies_within("a", bundle("A"), (100, 200), 100, 101)


def test_independent_snapshots_and_rosters():
    req = bundle("A")
    before = _context((holding("a", "A", end=200), holding("b", "A", end=100)), members="ab")
    after = _context(
        (holding("a", "A", end=200), holding("b", "B", end=200), holding("c", "A", end=200)),
        members="bc",
    )
    for cut, accepted, declined in ((before, "b", "c"), (after, "c", "b")):
        args = {"bundle": req, "window": (0, 200)}
        assert _choose(cut, **args, exact_crew=(accepted,))[1] == "EXACT_CREW"
        assert _choose(cut, **args, exact_crew=(declined,))[0] is None
    assert not after[0].qualifies_within("b", req, (0, 200), 10, 25)
    assert before[0].qualifies_within("b", req, (0, 200), 10, 25)


def test_random_same_person_gap_and_alternatives():
    rng = Random(821105)
    _, bundles = _requests()
    for roster in range(6):
        rows = []
        for p in "abcd":
            for cert in "ABC":
                lo = rng.randrange(-10, 100)
                hi = lo + rng.randrange(1, 200)
                gaps = tuple(sorted((t, t + rng.randint(1, 25)) for t in rng.sample(range(200), 3)))
                rows.append(holding(p, cert, lo, hi, windows=gaps))
        cut = _context(tuple(rows))
        for _ in range(300):
            a, b = sorted(rng.sample(range(201), 2))
            req = rng.choice(bundles)
            args = {"bundle": req, "segments": ((a, b, False),), "count": rng.choice((1, 2))}
            direct = _choose(cut, window=None, **args)
            observed = _choose(cut, window=(0, 200), **args)
            assert direct == observed, (roster, a, b)


def test_clearing_bounded_proofs_does_not_keep_a_denial():
    ctx, _ = _context((holding("a", "A", end=200),))
    ctx._qualified.update(dict.fromkeys(range(32768), False))
    assert not ctx.qualifies_within("b", bundle("A"), (0, 200), 10, 20)
    assert len(ctx._qualified) == 1
    assert ctx.qualifies_within("a", bundle("A"), (0, 200), 10, 20)
    assert not ctx.qualifies_within("b", bundle("A"), (0, 200), 10, 20)


def test_window_key_never_equates_bool_or_float_with_a_valid_minute():
    ctx, _ = _context((holding("a", "A"),))
    req = bundle("A")
    assert ctx.qualifies_within("a", req, (0, 100), 10, 20)
    for window in ((False, 100), (0, 100.0)):
        with pytest.raises(ValueError, match="INTERVAL_EMPTY_OR_REVERSED"):
            ctx.qualifies_within("a", req, window, 10, 20)
