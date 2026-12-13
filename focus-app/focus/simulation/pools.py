"""Forecast support crews (C35). Virtual people never attest real presence."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from types import MappingProxyType
from typing import TYPE_CHECKING

from focus.calendar import site_timezone
from focus.data.workforce import Person, availability_bases
from focus.ids import PersonKey, PoolKey, digest_id
from focus.policy import Policy, PolicyError
from focus.timebase import next_local_midnight, start_of_local_day

if TYPE_CHECKING:
    from focus.data.pools import PoolBook, ShiftLike
    from focus.data.scope import Census


_BASIS = "SYNTHETIC_VIRTUAL_SUPPORT"


@dataclass(frozen=True, slots=True)
class VirtualSupport:
    people: tuple[Person, ...]
    union_codes: Mapping[str, frozenset[str]]
    validity: tuple[datetime, datetime]


def is_synthetic_person(person: Person) -> bool:
    """Any one piece of synthetic evidence suffices, even if other fields disagree."""
    return (
        person.origin == "SYNTHETIC_VIRTUAL"
        or person.synthetic
        or person.namespace.startswith("virtual:")
        or person.key.namespace.startswith("virtual:")
        or person.purpose_scope == "FORECAST_ONLY"
    )


def virtual_teams(policy: Policy) -> tuple[str, ...]:
    teams = policy.seq("support.virtual_teams")
    if len(set(teams)) != len(teams):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "support.virtual_teams")
    return teams


def _identities(policy: Policy):
    count = policy.int("support.virtual_people_per_team_shift")
    if count <= 0:
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "support.virtual_people_per_team_shift")
    for team in virtual_teams(policy):
        namespace = f"virtual:{team}"
        for number in (1, 2, 3):
            for index in range(1, count + 1):
                yield (team, number), PersonKey(f"VIRTUAL-{team}-S{number}-{index:02d}", namespace)


def build_virtual_support(
    job_teams: Mapping[str, str | None],
    required_codes: Mapping[str, frozenset[str]],
    first_day: date,
    last_day: date,
    policy: Policy,
) -> VirtualSupport:
    if first_day > last_day:
        raise ValueError("INVALID_SUPPORT_HORIZON")
    if not policy.bool("support.virtual_cert_union"):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "support.virtual_cert_union")
    unions = {team: set() for team in virtual_teams(policy)}
    # RequirementsView yields only REQUIRED bundle codes. No status or disposition filter.
    for job, codes in required_codes.items():
        team = job_teams.get(job)
        if team in unions:
            unions[team].update(codes)
    people = tuple(
        Person(
            key.id,
            key,
            key.native_id,
            key.namespace,
            "SYNTHETIC_VIRTUAL",
            True,
            "FORECAST_ONLY",
            frozenset({"VIRTUAL"}),
        )
        for _, key in _identities(policy)
    )
    tz = site_timezone(policy)
    return VirtualSupport(
        people,
        MappingProxyType({team: frozenset(codes) for team, codes in unions.items()}),
        (start_of_local_day(first_day, tz), next_local_midnight(last_day, tz)),
    )


def merge_virtual_pools(
    book: PoolBook,
    support: VirtualSupport,
    shifts: Sequence[ShiftLike],
    *,
    run_id: str,
    site: str,
    policy: Policy,
    production_day: date | None = None,
) -> PoolBook:
    """Merge the already projected shifts, preserving real attendance and exclusions.

    The caller supplies the cut's local date for a virtual-only book. A preceding
    night shift may still be open, so the earliest shift date is not a safe proxy.
    """
    from focus.data.pools import PoolBook, PoolMember, make_pool

    if not shifts:
        return book
    people = {person.key: person for person in support.people}
    groups = {}
    for group, key in _identities(policy):
        person = people.pop(key, None)
        if person is None or person.id != key.id or not is_synthetic_person(person):
            raise ValueError("INVALID_VIRTUAL_SUPPORT")
        groups.setdefault(group, []).append(person.id)
    if people or len(support.people) != sum(map(len, groups.values())):
        raise ValueError("INVALID_VIRTUAL_SUPPORT")

    pools = {pool.key: pool for pool in book.pools()}
    if production_day is None:
        production_day = next(
            (pool.key.shift_date for pool in pools.values() if pool.is_production_day), None
        )
    # PoolBook already indexes real people. Allocate rows only for new synthetic memberships.
    additions = []
    teams = virtual_teams(policy)
    forecast = "SYNTHETIC" in availability_bases(policy)[1]
    for shift in shifts:
        if site != shift.site:
            raise ValueError("POOL_SITE_MISMATCH")
        for team in teams:
            key = PoolKey(site, team, shift.start_date, shift.number, run_id)
            pool_id = key.id
            prior = pools.get(key)
            if prior is not None and prior.shift_id != shift.id:
                raise ValueError("POOL_SHIFT_MISMATCH")
            members = (
                {person: book.member(pool_id, person) for person in prior.members} if prior else {}
            )
            for person in groups[team, shift.number]:
                member = PoolMember(
                    person=person,
                    pool_id=pool_id,
                    shift_id=shift.id,
                    availability_id=digest_id("AVL", (pool_id, person)),
                    how="SYNTHETIC",
                    basis="SYNTHETIC",
                    admitted_presence=False,
                    executable=False,
                    forecast=forecast,
                    regular_windows=shift.regular_windows,
                    regular_cap=shift.regular_cap,
                    ot_window=None,
                    ot_cap=0,
                    evidence=_BASIS,
                )
                if person not in members:
                    members[person] = member
                    additions.append(member)
                elif members[person] != member:
                    raise ValueError("POOL_DOUBLE_MEMBERSHIP")
            basis = prior.basis if prior else _BASIS
            if prior and not prior.synthetic:
                basis += "+" + _BASIS
            pools[key] = make_pool(
                key,
                shift.id,
                prior.is_production_day if prior else shift.start_date == production_day,
                tuple(members.values()),
                prior.excluded if prior else (),
                prior.unknown_availability if prior else 0,
                basis,
                True,
                policy,
            )
    return PoolBook(tuple(pools.values()), book.member_rows + tuple(additions))


def support_resource_flags(book: PoolBook, census: Census, policy: Policy) -> list[tuple[str, str]]:
    """A real executable member in any shift of the exact team clears this flag."""
    unavailable = set(virtual_teams(policy))
    for pool in book.pools():
        if pool.team in unavailable and book.members(pool.id, "EXECUTABLE"):
            unavailable.remove(pool.team)
    return sorted(
        (job, "SUPPORT_RESOURCE_UNAVAILABLE")
        for job, facts in census.by_id.items()
        if facts.team in unavailable
    )
