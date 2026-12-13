"""SS-01. Never splice adjacent or overlapping holdings into a false full-window pass."""

import itertools
from random import Random

import pytest

from tests.unit.test_eligibility import authority, bundle, holding


@pytest.mark.parametrize("same_code", [True, False])
@pytest.mark.parametrize("start", [4, 6])
def test_touching_and_overlapping_evidence_do_not_combine(same_code, start):
    code = "A" if same_code else "B"
    job = bundle(("A",) if same_code else ("A", "B"))
    e = authority(holding("p", "A", 0, 6, ident="h1"), holding("p", code, start, 10, ident="h2"))
    decision = e.decide_window("p", job, (0, 10))
    assert decision.pieces == ((0, 6), (start, 10))
    assert decision.decision == "QUALIFIED_PART_WINDOW"
    assert e.check_bundle("p", job, 0, 10).status == "denied"
    assert e.check_bundle("p", job, start - 1, 7).status == "denied"
    assert e.evidence("p", job, 0, 6) == ("h1",) and e.evidence("p", job, start, 10) == ("h2",)
    if start < 6:
        assert e.evidence("p", job, start, 6) == ("h1",)


def test_pairwise_intersections_keep_only_containment_maxima():
    job = bundle(("A", "B"), ("C", "D"))
    e = authority(
        holding("p", "A", 0, 7),
        holding("p", "B", 3, 10),
        holding("p", "C", 1, 6),
        holding("p", "D", 5, 9),
    )
    # Both [3,6) and [5,7) have a longer covering witness.
    assert e.bundle_intervals("p", job, (0, 10)) == ((1, 6), (5, 9))
    assert e.check_bundle("p", job, 2, 8).status == "denied"
    assert e.evidence("p", job, 5, 8) == ("p-B", "p-D")


def test_bundle_intervals_exact_against_brute_force():
    """Enumerate all contained bookings without calling coverage or interval code in the oracle."""
    rng = Random(250826)
    for _ in range(2000):
        window = (rng.randint(-2, 2), rng.randint(5, 8))
        job = bundle(*[tuple(rng.sample("ABCD", rng.randint(1, 3))) for _ in range(rng.randint(1, 3))])
        source = []
        rows = []
        for code in "ABCD":
            revoked = rng.choice([None, None, rng.randrange(-2, 10)])
            windows = tuple(
                tuple(sorted(rng.sample(range(-3, 11), 2))) for _ in range(rng.randrange(3))
            )
            for i in range(rng.randrange(4)):
                a, b = sorted(rng.sample(range(-4, 12), 2))
                source.append((code, a, b, revoked, windows))
                rows.append(
                    holding("p", code, a, b, ident=f"{code}-{i}", revoked=revoked, windows=windows)
                )
        e = authority(*rows)
        pieces = e.bundle_intervals("p", job, window)
        assert e.decide_window("p", job, window).pieces == pieces
        assert all(a < c and b < d for (a, b), (c, d) in itertools.pairwise(pieces))
        for start in range(*window):
            for end in range(start + 1, window[1] + 1):
                held = {
                    code
                    for code, a, b, revoked, windows in source
                    if a <= start
                    and end <= b
                    and (revoked is None or end <= revoked)
                    and all(y <= start or end <= x for x, y in windows)
                }
                expected = all(held.intersection(group) for group in job.groups)
                assert any(a <= start and end <= b for a, b in pieces) == expected
                assert (e.check_bundle("p", job, start, end).status == "allowed") == expected
