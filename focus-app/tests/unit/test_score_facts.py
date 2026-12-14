"""D-27 vectors in §15, including exact work quantities, unknowns and an approved addition."""

from datetime import UTC, datetime
from decimal import Decimal
from fractions import Fraction

import pytest

from focus.config import load_settings
from focus.contracts.events import OffplanFact, OosFact, UnitFact
from focus.ids import JobKey, PhaseKey, digest_id
from focus.performance import score
from focus.policy import load_policy_set

AT = datetime(2026, 10, 26, 18, 30, tzinfo=UTC)
GOAL = digest_id("GOAL", "demo")
SHIFT = "DEMO:2026-10-26:S1"
PHASE = PhaseKey(JobKey("DEMO", "787", 1001, "EXTRA", None, None, None, None), "WORK", 0)


@pytest.fixture(scope="module")
def policy():
    # Historical D-27 control. Preserve the published 80/20 calibration vectors.
    return load_policy_set(load_settings({"FOCUS_GRADING_POLICY_ID": "grading-demo-v1"})).grading


def unit(key, amount, status="EARNED", **kwargs):
    return UnitFact(GOAL, digest_id("UNIT", (GOAL, key)), status, Fraction(amount), (), **kwargs)


def extra(amount, credited=True, reasons=(), **kwargs):
    minutes = None if amount is None else Fraction(amount)
    return OffplanFact(
        digest_id("EVT", "extra"), PHASE, "X", SHIFT, minutes, reasons, credited, **kwargs
    )


def violation(amount, discretionary=True, charged=True):
    return OosFact(
        digest_id("SQV", "start"),
        PHASE,
        AT,
        GOAL,
        unit("work", amount).unit_id,
        Fraction(amount),
        discretionary,
        charged,
        "SYNTHETIC",
    )


def facts(policy, b, cp, e=0, u=0, *, affected=0, added=0, notes=(), offplan=()):
    assert 0 <= cp + e <= b
    units = []
    if cp:
        units.append(unit("work", cp))
    if e:
        units.append(unit("approved", e, "MISSED", approved=True))
    if b > cp + e:
        units.append(UnitFact(GOAL, digest_id("UNIT", "missed"), "MISSED", Fraction(b - cp - e), notes))
    if added:
        units.append(unit("addition", added, is_added=True))
    offplan = offplan or ((extra(u),) if u else ())
    return score.components(units, offplan, [violation(affected)] if affected else [], policy)


def vectors(policy):
    def c(*args, **kwargs):
        return facts(policy, *args, **kwargs)

    return {
        "V1": (c(200, 200), "100.0"),
        "V2": (c(200, 100), "50.0"),
        "V3": (c(200, 100, u=100), "90.0"),
        "V4": (c(200, 100, u=100, notes=("NO_REASON_ON_RECORD",)), "90.0"),
        "V5": (c(200, 100, u=50), "70.0"),
        "V6": (c(200, 200, u=100), "100.0"),
        "V7": (c(200, 0), "0.0"),
        "V8": (c(200, 0, u=400), "80.0"),
        "V9": (c(200, 100, 100), "100.0"),
        "V10": (c(200, 0, 200), None),
        "V11": (c(0, 0), None),
        "V12": (c(200, 200, affected=200), "90.0"),
        "V13": (score.pooled((c(400, 200), c(100, 100))), "60.0"),
        "V14": (score.pooled((c(200, 200, u=50), c(200, 150))), "97.5"),
        "V15": (c(600, 480, u=240), "96.0"),
        "V16": (c(1000, 720, 100, 80), "87.1"),
        "V17": (c(1000, 720, 100), "80.0"),
        "V18": (c(1000, 800, 100), "88.9"),
        "V19": (c(1000, 720, 100, 80, affected=100), "86.0"),
        "V20": (c(900, 900, u=100), "100.0"),
        "V21": (c(600, 60), "10.0"),
        "V22": (c(2000, 1799), "90.0"),
        "V23": (c(2100, 1800, added=300), "87.5"),
        "V24": (c(200, 100, offplan=(extra(100, False, ("OUT_OF_SEQUENCE_BY_CHOICE",)),)), "50.0"),
        "V25": (c(200, 100, offplan=(extra(100, None, ("OOS_CLASSIFICATION_UNKNOWN",)),)), None),
    }


def test_s14_examples_under_d27(policy):
    table = vectors(policy)
    assert len(table) == 25
    for name, (c, expected) in table.items():
        status, result, grade, reasons = score.status_and_score(c, policy)
        if expected is not None:
            assert status == "demonstration" and str(result) == expected and grade and not reasons, name
        else:
            assert status == ("unknown" if name == "V25" else "neutral") and result is grade is None, (
                name
            )
    assert table["V3"][0] == table["V4"][0]
    assert score.status_and_score(facts(policy, 600, 0, u=60), policy)[1] == Decimal("8.0")


def test_relief_neutral_and_unknown(policy):
    units = (
        unit("approved", 40, "MISSED", approved=True),
        unit("done", 100, approved=True),
        unit("early", 60, "DONE_BEFORE_SHIFT"),
    )
    c = score.components(units, [], [], policy)
    assert (c.B0, c.B, c.E, c.D, c.Cp) == (200, 200, 100, 100, 100)
    assert score.status_and_score(c, policy) == ("demonstration", Decimal("100.0"), "A", ())
    for minutes, reason in ((0, "NO_PLAN"), (200, "ALL_EXCUSED")):
        neutral = facts(policy, minutes, 0, minutes)
        assert score.status_and_score(neutral, policy) == ("neutral", None, None, (reason,))
        assert score.formula(minutes, minutes, 0, 0, 0, policy) is score.NEUTRAL
        missing = ("COVERAGE_LIFECYCLE_EVENTS_FAILED",)
        assert score.status_and_score(neutral, policy, missing) == ("unknown", None, None, missing)
    rows = [unit("open", 10, "PENDING"), unit("unverified", 20, "UNKNOWN")]
    c = score.components(rows, [], [], policy)
    assert score.status_and_score(c, policy) == (
        "unknown",
        None,
        None,
        ("WINDOW_OPEN", "UNKNOWN_DISPOSITION: 1 unit(s)"),
    )
    c = score.components([], [extra(345, False, no_plan=True)], [], policy)
    assert c == score.pooled([])
    assert score.status_and_score(c, policy, ("NO_OBLIGATION_PLAN",)) == (
        "neutral",
        None,
        None,
        ("NO_OBLIGATION_PLAN",),
    )


def test_oos_charge_is_separate_and_once(policy):
    units = [unit("work", 200)]
    triggered = violation(200)
    c = score.components(units, [], [triggered, triggered], policy)
    assert (c.Cp, c.oos_affected, c.O) == (200, 200, 20)
    assert score.status_and_score(c, policy)[1] == Decimal("90.0")
    off = extra(140, False, ("OUT_OF_SEQUENCE_BY_CHOICE",))
    offtrigger = OosFact(
        digest_id("SQV", "extra"), PHASE, AT, None, None, Fraction(0), True, False, "DIRECTED"
    )
    off_only = score.components(units, [off], [offtrigger], policy)
    assert (off_only.U, off_only.Uc, off_only.O, off_only.Cp) == (140, 0, 0, 200)
    unclassified = score.components(units, [], [violation(200, None, False)], policy)
    assert unclassified.O is unclassified.oos_affected is None
    assert unclassified.reasons == ("OOS_CLASSIFICATION_UNKNOWN",)
    assert score.status_and_score(unclassified, policy)[:3] == ("unknown", None, None)
    assert score.ratios(unclassified) is None


def test_unknown_offplan_credit_keeps_known_measurements(policy):
    from dataclasses import replace

    missing = facts(policy, 200, 100, offplan=(extra(None, None, ("STANDARD_EFFORT_UNKNOWN",)),))
    assert missing.U is missing.Uc is None and "OFFPLAN_EFFORT_UNKNOWN" in missing.reasons
    unknown = vectors(policy)["V25"][0]
    assert unknown.U == 100 and unknown.Uc is None
    assert unknown.reasons == ("OFFPLAN_OOS_CLASSIFICATION_UNKNOWN",)
    pooled = score.pooled(iter((unknown, missing)))
    assert pooled.U is pooled.Uc is None and pooled.Cp == 200 and pooled.O == 0
    legacy = replace(facts(policy, 200, 100), Uc=None)
    assert score.status_and_score(legacy, policy) == (
        "unknown",
        None,
        None,
        ("OFFPLAN_CREDIT_UNKNOWN",),
    )


def test_approved_addition_is_earned_with_the_approved_policy_switch(policy):
    from dataclasses import replace

    name = "score.approved_addition_raises_expected"
    assert score.approved_addition_raises_expected(policy) is True
    current = facts(policy, 2100, 1800, added=300)
    assert (current.B0, current.B, current.Cp) == (2100, 2400, 2100)
    variant = replace(policy, values={**policy.values, name: replace(policy.raw(name), value=False)})
    changed = facts(variant, 2100, 1800, added=300)
    assert (changed.B0, changed.B, changed.Cp) == (2100, 2100, 2100)
    assert score.status_and_score(changed, variant)[1] == 100
    assert score.status_and_score(facts(policy, 2100, 1800, u=300), policy)[1] == Decimal("97.1")
