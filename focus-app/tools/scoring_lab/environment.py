"""Synthetic reviewer variants. Relief modifies a private copy, never stored observations."""

import re
from dataclasses import dataclass, replace
from fractions import Fraction as F
from itertools import product

from focus.codec import content_sha256
from tools.scoring_lab.components import extended
from tools.scoring_lab.facts import grading

SAFETY = "QUALITY_OR_SAFETY_STOP"
TOOL = "TOOL_OR_EQUIPMENT_DOWN"
EVIDENCE = {
    SAFETY: {"QA_HOLD", "NCR", "SAFETY_STOP", "ENGINEERING_HOLD"},
    TOOL: {"MAINT", "TOOL_STATUS"},
}


@dataclass(frozen=True, slots=True)
class Options:
    taxonomy: str = "TAX8"
    safety_hold: bool = False
    recognition: str = "none"
    additions_raise: bool = True
    reviewer_error: F = F()

    def __post_init__(self):
        if (
            self.taxonomy not in ("TAX8", "TAX10")
            or self.recognition not in ("none", "b1", "b2")
            or not 0 <= self.reviewer_error <= 1
        ):
            raise ValueError("INVALID_ENVIRONMENT")

    @property
    def name(self):
        status = "hold" if self.safety_hold else "nohold"
        return f"{self.taxonomy}-{status}-{self.recognition}"


def environments():
    return tuple(Options(*p) for p in product(("TAX8", "TAX10"), (False, True), ("none", "b1", "b2")))


def supported(kind, evidence):
    for item in evidence:
        tag, _, ref = item.partition(":")
        if tag in EVIDENCE.get(kind, ()) and re.fullmatch(r"\S{1,256}", ref):
            return True
    return False


def part_b_adopted(policy):
    """Any Part B adoption invalidates the original comparison baseline."""
    return bool(policy.seq("score.sp_part_b_adopted"))


def require_baseline(policy):
    """The registered contrasts assume D-27 before any Part B adoption (OD-21)."""
    if part_b_adopted(policy):
        raise ValueError("SCORING_BASELINE_CHANGED")


def transform(facts, options=Options(), *, decisions=None, seed=0, policy=None, never_claims=False):
    """A submitted stop is not relief. Default simulated review requires evidence."""
    policy = policy or grading()
    require_baseline(policy)
    baseline = extended(facts, policy)
    if baseline.reasons:
        return baseline
    if (
        options.taxonomy == "TAX8"
        and options.additions_raise
        and not options.reviewer_error
        and not never_claims
    ):
        return baseline
    pending = False
    revised = []
    for u in facts.units:
        if never_claims and u.status == "MISSED":
            # TB6 differs only during claim filing. Keep automatic source reasons and
            # never turn a pre-shift completion into a missed unit.
            revised.append(replace(u, relieved=False, claim_causes=()))
            continue
        claimed = u.status == "MISSED" and not u.silent and bool(u.claim_causes)
        if (
            u.status == "MISSED"
            and u.stop_kind in EVIDENCE
            and options.taxonomy == "TAX10"
            and facts.archetype != "TB6"
        ):
            decision = "APPROVED" if decisions is None else decisions.get(u.unit_id, "SUBMITTED")
            if decision not in ("SUBMITTED", "APPROVED", "REJECTED"):
                raise ValueError("INVALID_REVIEW")
            if supported(u.stop_kind, u.evidence):
                claimed = True
                pending |= bool(
                    options.safety_hold and decision == "SUBMITTED" and u.stop_kind == SAFETY
                )
                u = replace(
                    u,
                    relieved=u.relieved or decision == "APPROVED",
                    silent=False,
                    claim_causes=tuple(sorted({*u.claim_causes, u.stop_kind})),
                )
            elif decisions is not None and u.unit_id in decisions:
                raise ValueError("STOP_EVIDENCE_REQUIRED")
        if claimed and options.reviewer_error:
            key = content_sha256((seed, "review", facts.team, facts.shift_id, u.unit_id))
            if F(int(key, 16), 2**256) < options.reviewer_error:
                u = replace(u, relieved=not u.relieved)
        revised.append(u)
    # Only the amendments and changed relief alter the stored D-27 inputs.
    values = dict(facts.stored)
    for before, after in zip(facts.units, revised, strict=True):
        if before.origin == "added" and not options.additions_raise:
            values["B"] -= before.spm
            if before.status == "DONE_BEFORE_SHIFT" or (before.status == "MISSED" and before.relieved):
                values["E"] -= before.spm
        elif before.status == "MISSED":
            values["E"] += (after.relieved - before.relieved) * before.spm
    values["D"] = values["B"] - values["E"]
    return extended(
        replace(facts, units=tuple(revised), stored=values),
        policy,
        check=False,
        additions_raise=options.additions_raise,
        pending=pending,
    )
