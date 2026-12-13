"""Travel times between consecutive duties in a shift (G17)."""

from __future__ import annotations

from dataclasses import dataclass

from focus.policy import Policy


@dataclass(frozen=True, slots=True)
class TravelPolicy:
    same_aircraft_minutes: int
    changed_aircraft_minutes: int
    unknown_origin_minutes: int | None
    shift_start_origin: str
    allow_during_protected: bool

    def __post_init__(self) -> None:
        if self.shift_start_origin != "MUSTER_AT_FIRST_ASSIGNMENT":
            raise ValueError("unsupported shift start origin")
        if self.allow_during_protected is not False:
            raise ValueError("travel cannot occupy protected windows")
        for n in (self.same_aircraft_minutes, self.changed_aircraft_minutes):
            if type(n) is not int or n < 0:
                raise ValueError("travel minutes must be a nonnegative integer")
        n = self.unknown_origin_minutes
        if n is not None and (type(n) is not int or n < 0):
            raise ValueError("unknown-origin travel must be bounded or unavailable")

    @classmethod
    def from_policy(cls, policy: Policy) -> TravelPolicy:
        bound = policy.values.get("travel.unknown_origin_minutes")
        return cls(
            policy.int("travel.same_aircraft_minutes"),
            policy.int("travel.changed_aircraft_minutes"),
            bound.value if bound else None,
            policy.str("travel.shift_start_origin"),
            policy.bool("travel.allow_during_protected_windows"),
        )

    def minutes(self, origin_line: int | None, origin_known: bool, target_line: int) -> int | None:
        """An unlocated previous duty is distinct from the first assignment of a shift."""
        if not origin_known or origin_line is None:
            return self.unknown_origin_minutes
        return (
            self.same_aircraft_minutes if origin_line == target_line else self.changed_aircraft_minutes
        )
