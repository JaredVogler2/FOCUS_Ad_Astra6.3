"""Projection boundary for pool and qualification rows."""

from datetime import datetime, timedelta

from focus.policy import Policy
from focus.timebase import as_utc


def eligibility_projection_end(cutoff: datetime, policy: Policy) -> datetime:
    """Only shifts strictly before this instant have projected qualification decisions."""
    return as_utc(cutoff) + timedelta(days=policy.int("qualifications.projection_horizon_days"))
