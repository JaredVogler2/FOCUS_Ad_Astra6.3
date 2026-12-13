"""Select deferred jobs eligible for a dispatch boost in the full solve."""

from collections.abc import Mapping

from focus.policy import Policy, PolicyError

RESOURCE_REASONS = (
    "NO_FEASIBLE_PLACEMENT",
    "CREW_",
    "ACTIVATION_CAP",
    "PERSON_OVERLAP",
    "TRAVEL_INFEASIBLE",
    "REGULAR_CAP",
    "OT_CAP",
)


def max_repairs(policy: Policy) -> int:
    limit = policy.int("optimizer.max_repairs")
    if limit < 0:
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "optimizer.max_repairs")
    return limit


def _resource(reason: str) -> bool:
    code, _, detail = reason.partition(":")
    if code == "NO_FEASIBLE_PLACEMENT":
        # Dispatch cannot repair a wrapped structural or safety failure.
        # Only use the first reason code, never a nested reference to a resource.
        cause = detail.strip().partition(":")[0].split(maxsplit=1)
        if cause and cause[0].isupper():
            code = cause[0]
    if code.startswith("CREW_"):
        return code not in {
            "CREW_DEMAND_UNAVAILABLE",
            "CREW_SIZE_MISMATCH",
            "CREW_DUPLICATE_PERSON",
            "CREW_EMPTY",
        }
    return code in RESOURCE_REASONS or code in {
        "NO_FEASIBLE_CREW",
        "TOOL_UNAVAILABLE",
        "WAIT_DUTY_INFEASIBLE",
        "FINISH_FIT",
    }


def repairable_jobs(deferred: Mapping[str, str], phase_job: Mapping[str, str]) -> list[str]:
    """Return stable job IDs once. An inherited predecessor failure is not the resource bottleneck."""
    return sorted(
        {
            phase_job[phase]
            for phase, reason in deferred.items()
            if phase in phase_job and _resource(reason)
        }
    )
