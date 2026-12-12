"""Stage 00 arithmetic only. See SS-01/02 in spec_conflicts/out/adjudications.jsonl.

Intervals are half-open. Each piece belongs to one active holding of one person
after clipping and removing revocations. Only known, required bundles are tested.
The prefix check tests a Boolean only. Evidence IDs and reasons still require
the direct authority. No fleet, search bounds or runtime claims.
"""
from itertools import combinations, product


def check_s3():
    # Minutes from 2026-10-26 23:00 EDT (03:00Z), normal working S3.
    # SS-01: approved A OR B, distinct IDs. Projection includes the OT window.
    pieces = {"A1": (0, 60), "B1": (60, 480)}

    def witnesses(s, e):
        return {key for key, (a, b) in pieces.items() if a <= s and e <= b}

    assert all(witnesses(t, t + 1) for t in range(480))  # merged union covers all
    assert witnesses(30, 60) == {"A1"} and witnesses(60, 90) == {"B1"}
    assert not witnesses(30, 90)
    print("SS-01  Merged coverage 480/480 minutes, no holding covers 23:30–00:30 EDT")

    # SS-02: separate case. Ready 60-minute job, empty ledger, no OT.
    # Two available members, cap one, one seat. Only one member qualifies,
    # from midnight until a known revocation at 01:00. All other checks pass.
    minutes = [*range(15, 180), *range(200, 240), *range(270, 405)]
    starts = minutes[:311]  # open coordinates 0 through 340 - 30 inclusive
    listed = {starts[0], starts[-1]}
    assert len(minutes) == 340 and listed == {15, 375}
    # Consume open minutes only. Coverage spans the entire elapsed interval.
    fits = [(s, minutes[i + 59] + 1) for i, s in enumerate(starts) if i + 60 <= len(minutes)]
    legal = [(s, e) for s, e in fits if 60 <= s and e <= 120]
    assert legal == [(60, 120)] and not any(s in listed for s, _ in legal)
    print(f"SS-02  {len(starts)} valid starts, {len(fits)} fits, only 00:00–01:00 EDT qualifies, listed hits 0")


def check_prefix():
    # (A OR B) AND (C OR D). Each option has zero or one valid piece on [0,4).
    intervals = list(combinations(range(5), 2))
    checks = 0
    for rows in product([None, *intervals], repeat=4):
        groups = [[piece for piece in pair if piece] for pair in (rows[:2], rows[2:])]
        for s in range(4):
            # Latest end among pieces already started, then the limiting AND group.
            limit = min(max((b for a, b in group if a <= s), default=s) for group in groups)
            for e in range(s + 1, 5):
                direct = all(any(a <= s and e <= b for a, b in group) for group in groups)
                assert (e <= limit) == direct, (rows, s, e)
                checks += 1
    assert checks == 11**4 * 10
    print(f"Prefix maximum  {checks} Boolean comparisons, zero differences")


if __name__ == "__main__":
    check_s3()
    check_prefix()
