"""Attribute waits to a different responsible team and defects to their origin."""

from collections import Counter
from fractions import Fraction as F


def blocked_minutes(waits, *, must_phases=None):
    totals = Counter()
    for wait in waits:
        if wait["root_cause"] != "TEAM" or wait["team"] == wait["blocking_team"]:
            continue
        if must_phases is not None and wait["blocking_phase"] not in must_phases:
            continue
        minutes = F(wait["person_minutes"])
        if minutes < 0 or not wait["blocking_team"]:
            raise ValueError("INVALID_WAIT")
        totals[wait["blocking_team"]] += minutes
    return dict(totals)


def rework_imposed(defects):
    totals = Counter()
    for event in defects:
        if event["origin_team"] and event["rework_spm"] is not None:
            totals[event["origin_team"]] += F(event["rework_spm"])
    return dict(totals)


def twin_delta(current, baseline):
    if current is None or baseline is None:
        return None
    return F(current) - F(baseline)
