"""Shared limits for CLI configuration and command submission."""

from focus.policy import Policy


def command_budget_allowed(seconds: int | None, policy: Policy) -> bool:
    return seconds is None or (
        type(seconds) is int and 0 < seconds <= policy.int("api.command_budget_max_seconds")
    )
