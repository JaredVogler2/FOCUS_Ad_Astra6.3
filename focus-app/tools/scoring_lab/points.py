"""Illustrative team-shift comparisons. No history, publication, XP or policy writes.

Render the historical grading-demo-v1 control beside the unapproved SP-B3 example.
These frozen cases include the former manual late-kit decision. V2 cannot grant it.
Freeze the same four 100-standard-person-minute units before varying outcomes.
An extra clock minute is deliberately never an input to either formula.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from fractions import Fraction

from focus.contracts.events import OffplanFact, OosFact, UnitFact
from focus.ids import JobKey, PhaseKey, digest_id
from focus.performance import score
from tools.right_work_score import proposal_status, right_work
from tools.scoring_lab.candidates import ExtendedComponents
from tools.scoring_lab.environment import part_b_adopted
from tools.scoring_lab.facts import grading

_GOAL = digest_id("GOAL", "points-demo")
_UNIT = Fraction(100)
_TIERS = ("MUST", "PLAN", "PLAN", "PLAN")
_RATE = Fraction(3, 10)


@dataclass(frozen=True, slots=True)
class _Case:
    key: str
    title: str
    note: str
    missed: int | None = None
    relieved: bool = False
    extra_worked: int = 0
    extra_verified: bool = False
    extra_violation: bool = False
    planned_violation: bool = False
    pending: bool = False


_CASES = (
    _Case("full", "Plan complete", "The team finishes all four planned jobs, including the handoff."),
    _Case(
        "missed",
        "Missed handoff",
        "The team finishes the three ordinary jobs. The handoff is still open and has no approved excuse.",
        missed=0,
    ),
    _Case(
        "swap",
        "Replaced handoff",
        "The team skips the handoff and completes an eligible extra job. The proposal reduces credit for that substitution.",
        missed=0,
        extra_worked=100,
        extra_verified=True,
    ),
    _Case(
        "ordinary",
        "Replaced ordinary job",
        "The team protects the handoff but replaces an ordinary job with eligible extra work. Both rules give the same credit.",
        missed=1,
        extra_worked=100,
        extra_verified=True,
    ),
    _Case(
        "kit",
        "Late kit approved",
        "A reviewer approves the late kit as the reason for missing the handoff. Relief lowers expected work to 300 minutes. The team earns those 300.",
        missed=0,
        relieved=True,
    ),
    _Case(
        "effort",
        "Work in progress",
        "The team misses the handoff and spends 100 minutes on an extra job. Records confirm it remains unfinished, so it earns no output credit.",
        missed=0,
        extra_worked=100,
    ),
    _Case(
        "offsequence",
        "Extra job out of sequence",
        "The team misses the handoff and chooses to start an extra job before its predecessor finishes. The extra completion earns no credit or further charge.",
        missed=0,
        extra_worked=100,
        extra_verified=True,
        extra_violation=True,
    ),
    _Case(
        "sequence",
        "Plan out of sequence",
        "All four jobs finish. The team chose to start one planned job before its predecessor finished. The charge applies once to that job.",
        planned_violation=True,
    ),
    _Case(
        "unknown",
        "Awaiting review",
        "All four jobs finish. The evidence does not establish whether a sequence violation was discretionary. Both scores are withheld.",
        planned_violation=True,
        pending=True,
    ),
)


def _phase(index):
    return PhaseKey(JobKey("DEMO", "787", 1001, f"JOB-{index}", None, None, None, None), "WORK", 0)


def _integer(value):
    if value is None:
        return None
    if value.denominator != 1:
        raise ValueError("NONINTEGER_EXAMPLE")
    return value.numerator


def _points(value):
    return str(score.round_half_up(value, 1))


def _example(case, policy):
    units = [
        UnitFact(
            _GOAL,
            digest_id("UNIT", (_GOAL, i)),
            "MISSED" if i == case.missed else "EARNED",
            _UNIT,
            (),
            approved=i == case.missed and case.relieved,
        )
        for i in range(len(_TIERS))
    ]
    extras = []
    if case.extra_verified:
        extras.append(
            OffplanFact(
                digest_id("EVT", "points-extra"),
                _phase(len(units)),
                "DEMO",
                "DEMO:2026-10-26:S1",
                _UNIT,
                ("OUT_OF_SEQUENCE_BY_CHOICE",) if case.extra_violation else (),
                not case.extra_violation,
            )
        )
    violations = []
    if case.planned_violation:
        violations.append(
            OosFact(
                digest_id("SQV", "points-start"),
                _phase(1),
                datetime(2026, 10, 26, 12, tzinfo=UTC),
                _GOAL,
                units[1].unit_id,
                _UNIT,
                None if case.pending else True,
                not case.pending,
                "UNCLASSIFIED" if case.pending else "STARTED_WITH_KNOWN_INCOMPLETE_PREDECESSOR",
            )
        )
    c = score.components(units, extras, violations, policy)
    shortfall = sum(
        (
            u.standard_person_minutes
            for u, t in zip(units, _TIERS, strict=True)
            if t == "MUST" and u.status == "MISSED" and not u.approved
        ),
        Fraction(),
    )
    status, result, _ = score.score_trace(c, policy)
    shadow = right_work(
        ExtendedComponents.from_components(c, S_M=shortfall),
        policy,
        variant="must-only",
        w_m=_RATE,
    )
    if status != shadow.status:
        raise ValueError("SCORING_STATUS_MISMATCH")
    return {
        "id": case.key,
        "title": case.title,
        "note": case.note,
        "status": status,
        "earned": _integer(c.Cp),
        "excused": _integer(c.E),
        "expected": _integer(c.D),
        "missed_must": _integer(shortfall),
        "extra_worked": case.extra_worked,
        "extra_verified": _integer(c.U),
        "extra_eligible": _integer(c.Uc),
        "affected": _integer(c.oos_affected),
        "attainment_points": _points(100 * score.attainment_weight(policy) * result.A)
        if result
        else None,
        "adherence_points": _points(100 * score.adherence_weight(policy) * result.H)
        if result
        else None,
        "charge_points": _points(100 * c.O / c.D) if result else None,
        "score": str(result.score) if result else None,
        "shadow": str(shadow.rounded) if shadow.rounded is not None else None,
    }


def examples():
    """Return presentation data only. Both scores are calculated offline."""
    policy = grading()
    if (
        score.policy_status(policy) != "DEMONSTRATION"
        or proposal_status(policy) != "NOT_ADOPTED"
        or part_b_adopted(policy)
        or score.score_policy_errors(policy)
    ):
        raise ValueError("EXPECTED_DEMONSTRATION_POLICY")
    return {
        "synthetic": True,
        "approved": False,
        "planned": _integer(len(_TIERS) * _UNIT),
        "must": _integer(_TIERS.count("MUST") * _UNIT),
        "plan": _integer(_TIERS.count("PLAN") * _UNIT),
        "attainment_percent": _integer(score.attainment_weight(policy) * 100),
        "adherence_percent": _integer(score.adherence_weight(policy) * 100),
        "sequence_percent": _integer(score.oos_rate(policy) * 100),
        "proposal_percent": _integer(100 * _RATE),
        "cases": [_example(case, policy) for case in _CASES],
    }


if __name__ == "__main__":
    from focus.codec import canonical_bytes

    print(canonical_bytes(examples()).decode())
