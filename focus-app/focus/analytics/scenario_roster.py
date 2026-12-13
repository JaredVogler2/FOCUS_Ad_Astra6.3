"""Forecast-only additions to individual team shifts, preserving the admitted roster."""

from collections import Counter
from dataclasses import replace
from datetime import date
from types import MappingProxyType

from focus.codec import content_sha256
from focus.data.pools import PoolBook, PoolMember, make_pool
from focus.data.qualifications import CensusState
from focus.data.workforce import Person, availability_bases, inspector_team
from focus.ids import PersonKey, digest_id


def _unions(snapshot, teams):
    # Include all required options, even if the job has another blocker. Inspectors
    # can be demanded by another team's job and have their own role requirements.
    codes = {team: set() for team in teams}
    # Stream the requested teams instead of materializing a second job census.
    for job, req in snapshot.sections["qualifications"].requirements.items():
        team = snapshot.census.by_id[job].team
        if team in codes and req.state is CensusState.REQUIRED:
            for group in req.bundle.groups:
                codes[team].update(group)
    inspector = inspector_team(snapshot.policy)
    if inspector in codes:
        for group in snapshot.sections["qualifications"].inspector.groups:
            codes[inspector].update(group)
    return {team: frozenset(values) for team, values in codes.items()}


def extend_roster(snapshot, changes):
    """Reindex once for a batch. Never add to workforce, attendance or overtime."""
    pool_facts = snapshot.sections["pools"]
    groups = Counter()
    for change in changes:
        key = change["team"], date.fromisoformat(change["date"]), change["shift"]
        groups[key] += change["add"]
    policy = snapshot.policy
    if "SYNTHETIC" not in availability_bases(policy)[1]:
        raise ValueError("SYNTHETIC_FORECAST_DISABLED")
    shifts = {(s.start_date, s.number): s for s in snapshot.sections["calendars"].shifts}
    book, support = pool_facts.book, pool_facts.support
    unions = _unions(snapshot, {team for team, _, _ in groups})
    union_codes = dict(support.union_codes)
    pools = {p.id: p for p in book.pools()}
    additions, people = [], []
    for (team, day, number), count in sorted(groups.items()):
        shift = shifts.get((day, number))
        if shift is None or (pool := book.pool_for(team, shift)) is None:
            raise ValueError("NO_SUCH_POOL")
        namespace = team
        # PersonKey's virtual namespace is limited to 32 non-space characters.
        # Never broaden the holdings of an existing virtual support person.
        if len(team) > 24 or " " in team or union_codes.get(team, unions[team]) != unions[team]:
            namespace = "sc-" + content_sha256(("scenario-team", team))[:21]
        if union_codes.setdefault(namespace, unions[team]) != unions[team]:
            raise ValueError("VIRTUAL_NAMESPACE_COLLISION")
        members = [book.member(pool.id, person) for person in pool.members]
        for index in range(count):
            native = "SCENARIO-" + content_sha256((snapshot.id, pool.id, index))[:55]
            key = PersonKey(native, "virtual:" + namespace)
            person = Person(
                key.id,
                key,
                native,
                key.namespace,
                "SYNTHETIC_VIRTUAL",
                True,
                "FORECAST_ONLY",
                frozenset({"VIRTUAL"}),
            )
            people.append(person)
            member = PoolMember(
                person=person.id,
                pool_id=pool.id,
                shift_id=shift.id,
                availability_id=digest_id("AVL", (pool.id, person.id)),
                how="SYNTHETIC",
                basis="SYNTHETIC",
                admitted_presence=False,
                executable=False,
                forecast=True,
                regular_windows=shift.regular_windows,
                regular_cap=shift.regular_cap,
                ot_window=None,
                ot_cap=0,
                evidence="SYNTHETIC_VIRTUAL_SUPPORT",
            )
            additions.append(member)
            members.append(member)
        pools[pool.id] = make_pool(
            pool.key,
            shift.id,
            pool.is_production_day,
            members,
            pool.excluded,
            pool.unknown_availability,
            pool.basis if pool.synthetic else pool.basis + "+SYNTHETIC_VIRTUAL_SUPPORT",
            True,
            policy,
        )
    support = replace(
        support, people=support.people + tuple(people), union_codes=MappingProxyType(union_codes)
    )
    return replace(
        pool_facts,
        book=PoolBook(tuple(pools.values()), book.member_rows + tuple(additions)),
        support=support,
    )
