"""Duty policy values shared by the pool builder and duty ledger."""

from focus.policy import Policy, PolicyError


def activation_fraction(policy: Policy) -> tuple[int, int]:
    numerator = policy.int("activation.fraction_numerator")
    denominator = policy.int("activation.fraction_denominator")
    if (
        policy.bool("activation.minimum_one_exception")
        or not 0 <= numerator <= denominator
        or not denominator
    ):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "activation")
    return numerator, denominator


def maximum_ot_minutes(policy: Policy) -> int:
    minutes = policy.int("shift.maximum_ot_minutes")
    if not 0 <= minutes <= 60:  # S06 CK_SnapshotPoolMember_Ot
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "shift.maximum_ot_minutes")
    return minutes
