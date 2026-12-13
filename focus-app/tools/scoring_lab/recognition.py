"""SP-B2 proposal only. This module has no persistence or award side effects."""

from dataclasses import dataclass
from fractions import Fraction as F

from focus.analytics.points import recognition_value
from tools.scoring_lab.facts import grading


@dataclass(frozen=True, slots=True)
class Recognition:
    key: str
    recovered: F
    xp: F
    correction_applied: F = F()


def capacity_recovered(c, *, team, shift_id, revision, level="b1", previous=None, policy=None):
    if level not in ("none", "b1", "b2") or type(revision) is not int or revision < 1:
        raise ValueError("INVALID_RECOGNITION")
    key = f"capacity:{team}:{shift_id}#r{revision}"
    if previous and previous.key != f"capacity:{team}:{shift_id}#r{revision - 1}":
        raise ValueError("REVISION_MISMATCH")
    recovered = F()
    if not c.reasons and level != "none" and c.Uc is not None:
        recovered = min(c.E_relief, max(F(), c.Uc - (c.D - c.Cp)))
    xp = recognition_value(recovered, None, policy or grading()) if level == "b2" else F()
    return Recognition(key, recovered, xp, min(F(), xp - previous.xp) if previous else F())
