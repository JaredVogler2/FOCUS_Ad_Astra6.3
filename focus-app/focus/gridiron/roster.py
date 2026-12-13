"""Consent, team membership and deterministic formation selection."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
from hmac import compare_digest

from focus.codec import content_sha256
from focus.gridiron.contracts import (
    Enrollment,
    Franchise,
    Player,
    PlayerKind,
    PlayerStatus,
    RosterEntry,
)
from focus.gridiron.identity import avatar_alias, avatar_jersey, gridiron_id, membership_receipt
from focus.gridiron.policy import GridironPolicy


@dataclass(frozen=True, slots=True)
class Membership:
    """Ephemeral proof material. Only receipt_sha belongs on an entry."""

    snapshot_id: str
    token: bytes = field(repr=False)
    team: str
    basis: str

    @property
    def receipt_sha(self) -> str:
        return membership_receipt(self.snapshot_id, self.token, self.team, self.basis)


def effective_decision(enrollments: Iterable[Enrollment], at_utc: datetime) -> str | None:
    """Resolve one player and season with the same tie order as usp_AddRosterEntry."""
    if at_utc.utcoffset() is None:
        raise ValueError("INVALID_ENROLLMENT_TIME")
    owner = None
    latest = None
    for item in enrollments:
        key = (item.season_id, item.player_id)
        if owner is not None and owner != key:
            raise ValueError("GRIDIRON_ROSTER_SCOPE")
        owner = key
        if (
            item.decision not in {"OPT_IN", "OPT_OUT"}
            or item.decided_at.utcoffset() is None
            or item.effective_at.utcoffset() is None
            or item.decided_at > item.effective_at
        ):
            raise ValueError("INVALID_ENROLLMENT")
        if item.effective_at <= at_utc:
            order = (item.effective_at, item.decided_at, item.id)
            if latest is None or order > latest[0]:
                latest = (order, item.decision)
            elif order == latest[0] and item.decision != latest[1]:
                raise ValueError("GRIDIRON_IDEMPOTENCY_CONFLICT")
    return latest[1] if latest else None


def can_roster(
    player: Player, franchise: Franchise, membership: Membership | None, enrollment: str | None
) -> str | None:
    if player.league_id != franchise.league_id:
        return "GRIDIRON_ROSTER_SCOPE"
    if player.kind == PlayerKind.AVATAR:
        if membership is not None or player.token is not None:
            return "GRIDIRON_ROSTER_AVATAR_RECEIPT"
        if not player.alias.startswith(franchise.short_name + "-"):
            return "GRIDIRON_ROSTER_SCOPE"
        return None
    if (
        player.kind not in (PlayerKind.SYNTHETIC_PERSON, PlayerKind.ENROLLED_PERSON)
        or not membership
        or not membership.snapshot_id.strip()
        or not isinstance(player.token, bytes)
        or len(player.token) != 32
        or not isinstance(membership.token, bytes)
        or not compare_digest(player.token, membership.token)
        or membership.team != franchise.focus_team
        or not (
            membership.basis == "EFFECTIVE_ASSIGNMENT"
            or (membership.basis == "INFERRED_NOMINAL" and player.kind == PlayerKind.SYNTHETIC_PERSON)
        )
    ):
        return "TEAM_MEMBERSHIP_UNVERIFIED"
    return None if enrollment == "OPT_IN" else "GRIDIRON_NOT_OPTED_IN"


def active_in(entry: RosterEntry, season_id: str, week: int) -> bool:
    return (
        entry.season_id == season_id
        and entry.from_week <= week
        and (entry.through_week is None or week <= entry.through_week)
    )


def validate_entry(
    entry: RosterEntry,
    player: Player,
    franchise: Franchise,
    membership: Membership | None,
    enrollment: str | None,
    existing: Iterable[RosterEntry] = (),
) -> str | None:
    """Check a proposed membership against the season before writing or ending it."""
    if (
        entry.player_id != player.id
        or entry.franchise_id != franchise.id
        or type(entry.from_week) is not int
        or entry.from_week < 1
        or (entry.through_week is not None and entry.through_week < entry.from_week)
        or entry.id != gridiron_id("GRS", entry.season_id, franchise.id, player.id, entry.from_week)
    ):
        return "GRIDIRON_ROSTER_SCOPE"
    for prior in existing:
        if prior.id == entry.id:
            return None if prior == entry else "GRIDIRON_IDEMPOTENCY_CONFLICT"
        if (
            prior.season_id == entry.season_id
            and prior.player_id == entry.player_id
            and (prior.through_week is None or prior.through_week >= entry.from_week)
            and (entry.through_week is None or entry.through_week >= prior.from_week)
        ):
            return "GRIDIRON_ROSTER_OVERLAP"
    if reason := can_roster(player, franchise, membership, enrollment):
        return reason
    if player.kind == PlayerKind.AVATAR:
        if entry.membership_sha is not None:
            return "GRIDIRON_ROSTER_AVATAR_RECEIPT"
        if entry.position != player.position:
            return "GRIDIRON_ROSTER_SCOPE"
    elif entry.membership_sha != membership.receipt_sha:
        return "TEAM_MEMBERSHIP_UNVERIFIED"
    return None


@dataclass(frozen=True, slots=True)
class LineupSlot:
    franchise_id: str
    side: str
    position: str
    slot: int
    player_id: str
    squad_kind: str
    two_way: bool
    fit: Decimal | None
    selection_rank: int


@dataclass(frozen=True, slots=True)
class Lineup:
    franchise_id: str
    squad_kind: str
    slots: tuple[LineupSlot, ...]
    reason: str | None = None


def lineup_sha(home: Lineup, away: Lineup) -> str:
    """P25-16. Replay needs only the retained kickoff rows, home first."""
    return content_sha256(
        [
            row
            for squad in (home, away)
            for row in sorted(squad.slots, key=lambda row: (row.side, row.position, row.slot))
        ]
    )


def formation_slots(policy: GridironPolicy) -> list[tuple[str, str, int]]:
    return sorted(
        (side, position, slot)
        for side, positions in policy.lineup_formation.items()
        for position, count in positions.items()
        for slot in range(1, count + 1)
    )


def avatar_squad(franchise: Franchise, policy: GridironPolicy) -> list[Player]:
    """One permanent avatar per sorted slot. Weeks and seasons do not affect identity."""
    kind = PlayerKind.AVATAR
    return [
        Player(
            gridiron_id("GPL", franchise.league_id, kind, f"{franchise.code}-{ordinal}"),
            franchise.league_id,
            kind,
            avatar_alias(franchise.short_name, position, slot),
            avatar_jersey(position, slot),
            position,
        )
        for ordinal, (_, position, slot) in enumerate(formation_slots(policy), 1)
    ]


def hungarian(cost: list[list[int]]) -> list[int]:
    """Minimum rectangular assignment. Return each row's column, or -1 for unused rows.

    Fit costs can span thousands of bits. The augmenting paths, potentials and
    slacks all stay integer, including during input transposition.
    """
    if not cost:
        return []
    rows, cols = len(cost), len(cost[0])
    if any(len(row) != cols or any(type(v) is not int for v in row) for row in cost):
        raise ValueError("INVALID_ASSIGNMENT_COST")
    if rows > cols:
        assignment = [-1] * rows
        for col, row in enumerate(hungarian([list(values) for values in zip(*cost, strict=True)])):
            assignment[row] = col
        return assignment
    # One-based indices leave column zero free as the augmenting path root.
    row_prices = [0] * (rows + 1)
    col_prices = [0] * (cols + 1)
    matched = [0] * (cols + 1)
    previous = [0] * (cols + 1)
    for source in range(1, rows + 1):
        matched[0] = source
        seen = [False] * (cols + 1)
        slack = [None] * (cols + 1)
        current = 0
        while matched[current]:
            seen[current] = True
            row = matched[current]
            delta = None
            for col in range(1, cols + 1):
                if seen[col]:
                    continue
                reduced = cost[row - 1][col - 1] - row_prices[row] - col_prices[col]
                if slack[col] is None or reduced < slack[col]:
                    slack[col] = reduced
                    previous[col] = current
                if delta is None or slack[col] < delta:
                    delta, following = slack[col], col
            for col in range(cols + 1):
                if seen[col]:
                    row_prices[matched[col]] += delta
                    col_prices[col] -= delta
                else:
                    slack[col] -= delta
            current = following
        while current:
            before = previous[current]
            matched[current] = matched[before]
            current = before
    result = [-1] * rows
    for col, row in enumerate(matched[1:]):
        if row:
            result[row - 1] = col
    return result


def _fit_matrix(fits, players, slots):
    needed = {(player_id, position) for player_id in players for _, position, _ in slots}
    matrix = {}
    for item in fits:
        if item.player_id not in players:
            continue
        key = (item.player_id, item.position)
        if (
            key not in needed
            or key in matrix
            or not isinstance(item.fit, Decimal)
            or not item.fit.is_finite()
            or not 0 <= item.fit <= 100
        ):
            raise ValueError("INVALID_POSITION_FIT")
        tenths = Fraction(item.fit) * 10
        if tenths.denominator != 1:
            raise ValueError("INVALID_POSITION_FIT")
        matrix[key] = int(tenths)
    if matrix.keys() != needed:
        raise ValueError("MISSING_POSITION_FIT")
    return matrix


def _assign(slots, players, matrix):
    # Normal short squad rule: OFFENSE and SPECIAL share a single assignment.
    # With only 11 or 12 people the combined block is impossible. Treat SPECIAL
    # as its own side then, preserving one appearance per player on each side.
    count, size = len(players), len(slots)
    if count >= size:
        groups = [range(size)]
    else:
        offense = [i for i, (side, _, _) in enumerate(slots) if side == "OFFENSE"]
        defense = [i for i, (side, _, _) in enumerate(slots) if side == "DEFENSE"]
        special = [i for i, (side, _, _) in enumerate(slots) if side == "SPECIAL"]
        groups = [offense + special, defense]
        if len(groups[0]) > count:
            groups = [offense, special, defense]
    selected = {}
    scale = 1 << (count * size)
    for group in groups:
        costs = [
            [(1000 - matrix[player, slots[col][1]]) * scale + (1 << (i * size + col)) for col in group]
            for i, player in enumerate(players)
        ]
        for player, local in zip(players, hungarian(costs), strict=True):
            if local != -1:
                selected[group[local]] = player
    if len(selected) != size:
        raise ValueError("INVALID_FORMATION")
    return selected


def select_lineup(franchise, ready_players, fits, policy, *, persons_enabled=True) -> Lineup:
    """Select from the current roster's opted-in ratings for one franchise.

    Pass persons_enabled=False for an avatar-only league. Neither person
    iterator is touched in this case.
    """
    slots = formation_slots(policy)
    players = set()
    if persons_enabled:
        for row in ready_players:
            if row.status != PlayerStatus.READY:
                continue
            if row.franchise_id != franchise.id or row.player_id in players:
                raise ValueError("GRIDIRON_ROSTER_SCOPE")
            players.add(row.player_id)
    ranks = Counter()
    if (
        not persons_enabled
        or len(players) < policy.lineup_min_ready_players
        or (len(players) < len(slots) and policy.lineup_allow_two_way != "WHEN_SHORT")
    ):
        kind = "AVATAR_SQUAD"
        chosen = {}
        for index, player in enumerate(avatar_squad(franchise, policy)):
            chosen[index] = player.id
        matrix = {}
    else:
        kind = "PERSON_SQUAD"
        matrix = _fit_matrix(fits, players, slots)
        chosen = _assign(slots, sorted(players), matrix)
    counts = Counter(chosen.values())
    starters = []
    for index, (side, position, slot) in enumerate(slots):
        ranks[side] += 1
        player_id = chosen[index]
        fit = None
        if kind == "PERSON_SQUAD":
            value = matrix[player_id, position]
            fit = Decimal(f"{value // 10}.{value % 10}")
        starters.append(
            LineupSlot(
                franchise.id,
                side,
                position,
                slot,
                player_id,
                kind,
                counts[player_id] > 1,
                fit,
                ranks[side],
            )
        )
    reason = "LINEUP_FALLBACK_AVATARS" if persons_enabled and kind == "AVATAR_SQUAD" else None
    return Lineup(franchise.id, kind, tuple(starters), reason)
