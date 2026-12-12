"""Calendar policy inputs shared with presentation before shift generation."""

from focus.policy import Policy


def site_timezone(policy: Policy) -> str:
    return policy.str("shift.timezone")
